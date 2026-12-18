"""Tests for scripts/framework/run_tests_inner_loop.sh's opt-in --failure-log
flag (#1903).

Builds a minimal sandboxed repo layout (real run_tests_inner_loop.sh, a stub
regen_all.sh, and a stub python/pytest) so these tests never recurse into the
real inner-loop suite. Mirrors the sandboxing technique in
test_regen_all.py: an isolated temp directory, nothing here touches the real
repo. The log file itself is created in the REAL, literal /tmp (by design —
see the script's own comments), so every test tracks exactly what path it
created (via the `INNER_LOOP_LOG=` marker, or a before/after glob delta for
the no-leftover assertions) and removes it in a `finally`, never leaving
stray `/tmp/hos-inner-loop-*` files behind.
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from tests.tmp_hygiene import child_env

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "framework" / "run_tests_inner_loop.sh"

_LOG_GLOB = "/tmp/hos-inner-loop-*"
_LOG_RE = re.compile(r"^/tmp/hos-inner-loop-\d{8}T\d{6}Z-[0-9a-f]{7,40}-[A-Za-z0-9]+$")


def _write_exec(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


def _build_repo(tmp_path: Path) -> Path:
    """A minimal repo: real run_tests_inner_loop.sh + stub regen_all.sh + stub
    venv python (acting as `python -m pytest ...`), initialized as a git repo
    so `git rev-parse --short HEAD` in the script resolves to a real sha."""
    repo = tmp_path / "repo"
    fw = repo / "scripts" / "framework"
    fw.mkdir(parents=True)
    shutil.copy(SCRIPT, fw / "run_tests_inner_loop.sh")
    (fw / "run_tests_inner_loop.sh").chmod(0o755)

    _write_exec(
        fw / "regen_all.sh",
        "#!/usr/bin/env bash\n" 'echo "regen-stub-stdout"\n' 'exit "${REGEN_STUB_EXIT:-0}"\n',
    )
    _write_exec(
        repo / "scripts" / "oversight" / ".venv" / "bin" / "python",
        "#!/usr/bin/env bash\n"
        'echo "pytest-stub-stdout args=$*"\n'
        'echo "pytest-stub-stderr" >&2\n'
        'exit "${PYTEST_STUB_EXIT:-0}"\n',
    )

    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.email=test@test.local", "-c", "user.name=test", "add", "-A"],
        cwd=repo,
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=test@test.local",
            "-c",
            "user.name=test",
            "commit",
            "-q",
            "-m",
            "sandbox baseline",
        ],
        cwd=repo,
        check=True,
    )
    return repo


def _short_sha(repo: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _run(repo: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    # #2054: the resolver's trust registry must never be written in the real home.
    full_env = {
        "PATH": "/usr/bin:/bin",
        "HOS_TMP_REGISTRY_FILE": str(repo.parent / "reg-state" / "hos" / "tmp-roots.json"),
    }
    if env:
        full_env.update(env)
    return subprocess.run(
        ["bash", str(repo / "scripts" / "framework" / "run_tests_inner_loop.sh"), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=child_env(full_env),
    )


def _existing_logs() -> set:
    return set(glob.glob(_LOG_GLOB))


def test_no_flag_creates_no_log(tmp_path):
    repo = _build_repo(tmp_path)
    before = _existing_logs()
    try:
        result = _run(repo, "-q")
        assert result.returncode == 0, result.stdout + result.stderr
        assert _existing_logs() - before == set(), "no --failure-log → no log file, ever"
        assert "INNER_LOOP_LOG=" not in result.stdout
    finally:
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_no_flag_failure_creates_no_log(tmp_path):
    """Byte-for-byte unchanged default behaviour extends to the failure path too."""
    repo = _build_repo(tmp_path)
    before = _existing_logs()
    try:
        result = _run(repo, "-q", env={"PYTEST_STUB_EXIT": "1"})
        assert result.returncode == 1, result.stdout + result.stderr
        assert _existing_logs() - before == set()
        assert "INNER_LOOP_LOG=" not in result.stdout
    finally:
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_flag_pass_leaves_no_log(tmp_path):
    repo = _build_repo(tmp_path)
    before = _existing_logs()
    try:
        result = _run(repo, "--failure-log", "-q")
        assert result.returncode == 0, result.stdout + result.stderr
        assert _existing_logs() - before == set(), "passing run must delete its own log"
        assert "INNER_LOOP_LOG=" not in result.stdout
        # console output must still show the real run, unaffected by teeing
        assert "pytest-stub-stdout" in result.stdout
    finally:
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_flag_failure_exit1_keeps_one_log_with_full_output(tmp_path):
    repo = _build_repo(tmp_path)
    sha = _short_sha(repo)
    before = _existing_logs()
    created = []
    try:
        result = _run(repo, "-q", "--failure-log", env={"PYTEST_STUB_EXIT": "1"})
        assert result.returncode == 1, result.stdout + result.stderr

        marker_lines = [ln for ln in result.stdout.splitlines() if ln.startswith("INNER_LOOP_LOG=")]
        assert len(marker_lines) == 1, result.stdout
        log_path = marker_lines[0].split("=", 1)[1]
        created.append(log_path)

        assert _LOG_RE.match(log_path), log_path
        assert f"-{sha}-" in log_path
        assert _existing_logs() - before == {log_path}, "exactly one log must be kept"

        content = Path(log_path).read_text()
        assert "pytest-stub-stdout" in content
        assert "pytest-stub-stderr" in content
        assert "regen-stub-stdout" in content

        # console must show the same content (tee, not silent capture)
        assert "pytest-stub-stdout" in result.stdout
        assert "pytest-stub-stderr" in result.stdout
    finally:
        for p in created:
            Path(p).unlink(missing_ok=True)
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_flag_failure_exit2_preserves_exit_code_and_logs(tmp_path):
    """A non-assertion failure (e.g. pytest exit 2, collection error) must
    preserve that exact exit code — callers classify exit 1 vs other nonzero
    differently — and still capture a log."""
    repo = _build_repo(tmp_path)
    before = _existing_logs()
    created = []
    try:
        result = _run(repo, "-q", "--failure-log", env={"PYTEST_STUB_EXIT": "2"})
        assert result.returncode == 2, result.stdout + result.stderr

        marker_lines = [ln for ln in result.stdout.splitlines() if ln.startswith("INNER_LOOP_LOG=")]
        assert len(marker_lines) == 1, result.stdout
        log_path = marker_lines[0].split("=", 1)[1]
        created.append(log_path)
        assert Path(log_path).exists()
        assert "pytest-stub-stdout" in Path(log_path).read_text()
    finally:
        for p in created:
            Path(p).unlink(missing_ok=True)
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_flag_regen_failure_preserves_exit_code_without_running_pytest(tmp_path):
    """If regen_all.sh itself fails, pytest must never run (matches the
    no-flag behaviour under `set -e`) and the exit code is regen_all.sh's."""
    repo = _build_repo(tmp_path)
    before = _existing_logs()
    created = []
    try:
        result = _run(repo, "-q", "--failure-log", env={"REGEN_STUB_EXIT": "3"})
        assert result.returncode == 3, result.stdout + result.stderr
        assert "pytest-stub-stdout" not in result.stdout

        marker_lines = [ln for ln in result.stdout.splitlines() if ln.startswith("INNER_LOOP_LOG=")]
        assert len(marker_lines) == 1, result.stdout
        log_path = marker_lines[0].split("=", 1)[1]
        created.append(log_path)
        content = Path(log_path).read_text()
        assert "regen-stub-stdout" in content
        assert "pytest-stub-stdout" not in content
    finally:
        for p in created:
            Path(p).unlink(missing_ok=True)
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_flag_is_stripped_before_reaching_pytest(tmp_path):
    """--failure-log must never be forwarded as a pytest arg, regardless of
    where in argv it appears."""
    repo = _build_repo(tmp_path)
    before = _existing_logs()
    try:
        result = _run(repo, "-q", "--failure-log", "-x")
        assert result.returncode == 0, result.stdout + result.stderr
        args_lines = [
            ln for ln in result.stdout.splitlines() if ln.startswith("pytest-stub-stdout args=")
        ]
        assert len(args_lines) == 1, result.stdout
        assert "--failure-log" not in args_lines[0]
        assert "-q" in args_lines[0]
        assert "-x" in args_lines[0]
    finally:
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_help_documents_failure_log(tmp_path):
    repo = _build_repo(tmp_path)
    result = _run(repo, "--help")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "--failure-log" in result.stdout


def test_tee_failure_keeps_no_log_and_preserves_exit_code(tmp_path):
    """If `tee` itself fails (e.g. disk full), PIPESTATUS[0] alone isn't
    enough — a tee failure must not be reported as a successfully kept log
    (which could be empty/truncated). The suite's own exit code is still
    preserved either way; only the logging half degrades. Simulated with a
    `tee` stub that drains stdin (so the upstream pytest stub never sees
    SIGPIPE, matching how a real disk-full tee behaves) then fails."""
    repo = _build_repo(tmp_path)
    fake_bin = tmp_path / "fakebin"
    _write_exec(fake_bin / "tee", "#!/usr/bin/env bash\ncat > /dev/null\nexit 1\n")
    before = _existing_logs()
    try:
        result = _run(
            repo,
            "-q",
            "--failure-log",
            env={"PYTEST_STUB_EXIT": "1", "PATH": f"{fake_bin}:/usr/bin:/bin"},
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "tee failed" in result.stderr
        assert "INNER_LOOP_LOG=" not in result.stdout
        assert _existing_logs() - before == set(), "a failed tee must never leave a kept log"
    finally:
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


def test_mktemp_failure_degrades_to_unlogged_run(tmp_path, monkeypatch):
    """If mktemp can't create the log (e.g. /tmp unwritable in some exotic
    environment), the run must still complete and exit with the real code —
    never fail the run because logging failed. Simulated here by shadowing
    `mktemp` on PATH with a stub that always fails."""
    repo = _build_repo(tmp_path)
    fake_bin = tmp_path / "fakebin"
    _write_exec(fake_bin / "mktemp", "#!/usr/bin/env bash\nexit 1\n")
    before = _existing_logs()
    try:
        result = _run(
            repo,
            "-q",
            "--failure-log",
            env={"PYTEST_STUB_EXIT": "1", "PATH": f"{fake_bin}:/usr/bin:/bin"},
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "mktemp failed" in result.stderr
        assert "INNER_LOOP_LOG=" not in result.stdout
        assert _existing_logs() - before == set()
    finally:
        for p in _existing_logs() - before:
            Path(p).unlink(missing_ok=True)


# ── #2054 S2a (TD section 2A.3, L3): the run's TMPDIR, four ordered branches ──

_RESOLVER = ROOT / "bootstrap" / "lib" / "hos_tmp_root.py"


def _build_tmpdir_repo(tmp_path: Path, resolver: str = "real") -> Path:
    """_build_repo, with a pytest stub that reports its TMPDIR, and the resolver
    copied in ("real"), made to fail ("failing"), or left out ("absent")."""
    repo = _build_repo(tmp_path)
    _write_exec(
        repo / "scripts" / "oversight" / ".venv" / "bin" / "python",
        '#!/usr/bin/env bash\necho "TMPDIR_SEEN=${TMPDIR-UNSET}"\nexit 0\n',
    )
    lib = repo / "bootstrap" / "lib"
    if resolver == "real":
        lib.mkdir(parents=True)
        shutil.copy(_RESOLVER, lib / "hos_tmp_root.py")
    elif resolver == "failing":
        _write_exec(
            lib / "hos_tmp_root.py",
            "#!/usr/bin/env python3\nimport sys\n"
            "sys.stderr.write('hos_tmp_root: stubbed failure\\n')\nsys.exit(3)\n",
        )
    return repo


def _seen(result: subprocess.CompletedProcess) -> str:
    lines = [ln for ln in result.stdout.splitlines() if ln.startswith("TMPDIR_SEEN=")]
    assert len(lines) == 1, result.stdout + result.stderr
    return lines[0].split("=", 1)[1]


def test_l3_1_a_launcher_chosen_dir_wins_over_an_inherited_tmpdir(tmp_path):
    repo = _build_tmpdir_repo(tmp_path)
    chosen = tmp_path / "chosen"
    chosen.mkdir(mode=0o700)
    other = tmp_path / "other"
    other.mkdir()
    result = _run(repo, env={"HOS_TMP_DIR": str(chosen), "TMPDIR": str(other)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _seen(result) == str(chosen)
    assert not (tmp_path / ".tmp").exists(), "branch 1 must not create the local dir"


def test_l3_2_the_local_role_dir_beats_an_inherited_claude_tmpdir(tmp_path):
    repo = _build_tmpdir_repo(tmp_path)
    inherited = tmp_path / "tmp" / "claude"  # what a sandboxed ad-hoc session carries
    inherited.mkdir(parents=True)
    result = _run(repo, env={"TMPDIR": str(inherited)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _seen(result) == str(tmp_path / ".tmp" / "Local")
    assert (tmp_path / ".tmp" / "Local").is_dir()
    assert "WARN" not in result.stderr


def test_l3_2b_an_unusable_hos_tmp_dir_falls_through_to_the_local_dir(tmp_path):
    repo = _build_tmpdir_repo(tmp_path)
    result = _run(repo, env={"HOS_TMP_DIR": str(tmp_path / "missing"), "TMPDIR": ""})
    assert _seen(result) == str(tmp_path / ".tmp" / "Local")


def test_l3_3_a_failing_resolver_keeps_the_inherited_tmpdir_and_warns(tmp_path):
    repo = _build_tmpdir_repo(tmp_path, resolver="failing")
    inherited = tmp_path / "inherited"
    inherited.mkdir()
    result = _run(repo, env={"TMPDIR": str(inherited)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _seen(result) == str(inherited)
    warns = [ln for ln in result.stderr.splitlines() if "WARN" in ln]
    assert len(warns) == 1 and "stubbed failure" in warns[0], result.stderr
    assert str(inherited) in warns[0]


def test_l3_4_nothing_usable_leaves_tmpdir_unset_and_warns(tmp_path):
    repo = _build_tmpdir_repo(tmp_path, resolver="absent")
    result = _run(repo, env={"TMPDIR": ""})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _seen(result) == "UNSET"
    warns = [ln for ln in result.stderr.splitlines() if "WARN" in ln]
    assert len(warns) == 1 and "using /tmp" in warns[0], result.stderr


def test_l3_5_an_inherited_tmpdir_inside_the_clone_is_skipped(tmp_path):
    repo = _build_tmpdir_repo(tmp_path, resolver="failing")
    inside = repo / ".claudetmp" / "x"
    inside.mkdir(parents=True)
    result = _run(repo, env={"TMPDIR": str(inside)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _seen(result) == "UNSET", "a TMPDIR under the clone must not be kept"
    warns = [ln for ln in result.stderr.splitlines() if "WARN" in ln]
    assert len(warns) == 1 and "inside this clone" in warns[0], result.stderr


def test_l3_6_a_symlinked_clone_path_is_still_recognised_as_inside(tmp_path):
    repo = _build_tmpdir_repo(tmp_path, resolver="failing")
    inside = repo / "sub"
    inside.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(inside)
    result = _run(repo, env={"TMPDIR": str(alias)})
    assert _seen(result) == "UNSET"


def test_l3_7_an_open_hos_tmp_dir_is_rejected_and_the_local_dir_is_used(tmp_path):
    repo = _build_tmpdir_repo(tmp_path)
    open_dir = tmp_path / "open"
    open_dir.mkdir(mode=0o755)
    open_dir.chmod(0o755)
    result = _run(repo, env={"HOS_TMP_DIR": str(open_dir), "TMPDIR": ""})
    assert _seen(result) == str(tmp_path / ".tmp" / "Local")
    warns = [ln for ln in result.stderr.splitlines() if "ignoring HOS_TMP_DIR" in ln]
    assert len(warns) == 1 and "0700" in warns[0], result.stderr


def test_l3_8_a_symlinked_or_in_clone_hos_tmp_dir_is_rejected(tmp_path):
    repo = _build_tmpdir_repo(tmp_path)
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(real)
    inside = repo / ".claudetmp"
    inside.mkdir(mode=0o700)
    for bad in (link, inside):
        result = _run(repo, env={"HOS_TMP_DIR": str(bad), "TMPDIR": ""})
        assert _seen(result) == str(tmp_path / ".tmp" / "Local"), bad
        assert "ignoring HOS_TMP_DIR" in result.stderr, bad


# ───────────── Pre-run temp reaper call (#2054, TD 8.1, test C1) ─────────────
def _build_reaper_repo(tmp_path: Path, reaper_rc: int = 0) -> tuple[Path, Path]:
    """_build_repo plus a bootstrap/tmp_reaper.py stub. The stub venv python tells a
    reaper call (argv starts with -I) from a pytest call, and logs the former."""
    repo = _build_repo(tmp_path)
    calls = tmp_path / "reaper-calls.log"
    _write_exec(
        repo / "scripts" / "oversight" / ".venv" / "bin" / "python",
        "#!/usr/bin/env bash\n"
        'if [[ "$1" == "-I" ]]; then\n'
        f'  echo "$*" >> "{calls}"\n'
        '  echo "REAPER-STUB-STDOUT"\n'
        f"  exit {reaper_rc}\n"
        "fi\n"
        'echo "pytest-stub-stdout args=$*"\n'
        "exit 0\n",
    )
    (repo / "bootstrap" / "lib").mkdir(parents=True)
    shutil.copy(_RESOLVER, repo / "bootstrap" / "lib" / "hos_tmp_root.py")
    (repo / "bootstrap" / "tmp_reaper.py").write_text("# stub\n")
    return repo, calls


def test_c1_the_reaper_runs_first_with_no_scratch_and_both_roots(tmp_path):
    repo, calls = _build_reaper_repo(tmp_path)
    chosen = tmp_path / "chosen"
    chosen.mkdir(mode=0o700)
    result = _run(repo, "-q", env={"HOS_TMP_DIR": str(chosen)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls.read_text().splitlines() == [
        f"-I {repo}/bootstrap/tmp_reaper.py --summary-only --no-scratch --max-seconds 20 "
        f"--root {chosen} --root /tmp"
    ]
    out = result.stdout
    assert (
        out.index("REAPER-STUB-STDOUT") < out.index("regen-stub-stdout") < out.index("pytest-stub")
    )


def test_c1_a_failing_reaper_never_changes_the_exit_code(tmp_path):
    repo, calls = _build_reaper_repo(tmp_path, reaper_rc=1)
    result = _run(repo, "-q", env={"HOS_TMP_DIR": str(tmp_path)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "tmp_reaper failed (rc=1)" in result.stderr and "pytest-stub-stdout" in result.stdout
    failing = _run(repo, "-q", env={"HOS_TMP_DIR": str(tmp_path), "REGEN_STUB_EXIT": "3"})
    assert failing.returncode == 3, "the suite's own exit code is unchanged"


def test_c1_without_the_reaper_file_nothing_is_called(tmp_path):
    repo, calls = _build_reaper_repo(tmp_path)
    (repo / "bootstrap" / "tmp_reaper.py").unlink()
    result = _run(repo, "-q", env={"HOS_TMP_DIR": str(tmp_path)})
    assert result.returncode == 0 and not calls.exists()


def test_c1_help_names_the_reaper(tmp_path):
    repo, _ = _build_reaper_repo(tmp_path)
    assert "tmp_reaper.py" in _run(repo, "--help").stdout


# ---------------------------------------------------------------------------
# #2653 S2a-1: the advisory install-refs wiring and its per-run `$IR_PY` (TD-2542-S2a-1
# section 4.7.2/4.7.3). The real script runs against stubs for `$PYTHON`, its venv, pip,
# `timeout`, `stat`, `mktemp` and the runner, so these cases never provision a venv or
# touch the network. Every case is host independent: `stat` reports every directory
# above tmp_path as root-owned 0755, and tmp_path and everything under it is chmod 0700.
# ---------------------------------------------------------------------------

import contextlib  # noqa: E402
import signal  # noqa: E402
import stat as stat_mod  # noqa: E402
import time  # noqa: E402

import pytest  # noqa: E402

_VALID_REQ = (
    "exceptiongroup==1.2.2 \\\n"
    "    --hash=sha256:" + "a" * 64 + "\n"
    "pytest==9.1.1 \\\n"
    "    --hash=sha256:" + "b" * 64 + " \\\n"
    "    --hash=sha256:" + "c" * 64 + "\n"
)
_MISMATCH = "ERROR: THESE PACKAGES DO NOT MATCH THE HASHES FROM THE REQUIREMENTS FILE."
_SKIP = "install-refs check: check interpreter not provisioned"
_UNTRUSTED = "install-refs check: TMPDIR not a trusted per-user root"
_REAL_STAT = "/usr/bin/stat"
_REAL_PY = "/usr/bin/python3"

_STUB_VENV_PY = r"""#!/usr/bin/env bash
echo "venv-python $*" >> "$STUB_LOG"
if [[ "$1 $2" == "-I -m" && "$3" == "pip" && "$4" == "install" ]]; then
  [[ -n "${PIP_STUB_STDERR:-}" ]] && echo "$PIP_STUB_STDERR" >&2
  exit "${PIP_STUB_RC:-0}"
fi
if [[ "$1 $2" == "-I -m" && "$3" == "pip" && "$4" == "uninstall" ]]; then exit "${UNINSTALL_STUB_RC:-0}"; fi
if [[ "$1 $2" == "-I -m" && "$3" == "pip" ]]; then exit 0; fi
if [[ "$1 $2" == "-I -c" ]]; then exit "${PROBE_STUB_RC:-0}"; fi
if [[ "$1 $2" == "-I -B" ]]; then
  echo "runner-ran" >> "$STUB_LOG"
  exit "${RUNNER_STUB_EXIT:-0}"
fi
exit 0
"""

_STUB_PYTHON = r"""#!/usr/bin/env bash
echo "python $*" >> "$STUB_LOG"
if [[ "$1 $2" == "-I -c" && "$3" == *listxattr* ]]; then
  if [[ -n "${STUB_REAL_ACL:-}" ]]; then exec REAL_PY "$@"; fi
  [[ -n "${ACL_STUB_DIR:-}" ]] && echo "$ACL_STUB_DIR"
  exit "${ACL_STUB_RC:-0}"
fi
if [[ "$1 $2" == "-I -c" ]]; then exit "${VERSION_STUB_RC:-0}"; fi
if [[ "$1 $2 $3" == "-I -m venv" ]]; then
  [[ -n "${VENV_STUB_RC:-}" ]] && exit "$VENV_STUB_RC"
  mkdir -p "$4/bin"
  cp "$VENV_STUB" "$4/bin/python"
  chmod 0755 "$4/bin/python"
  exit 0
fi
echo "pytest-stub-stdout args=$*"
exit "${PYTEST_STUB_EXIT:-0}"
"""


def _chmod_tree(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        if path.is_dir() and not path.is_symlink():
            path.chmod(0o700)


def _build_ir_repo(tmp_path: Path, requirements: bytes | str = _VALID_REQ) -> tuple:
    repo = _build_repo(tmp_path)
    fw = repo / "scripts" / "framework"
    (fw / "run_install_refs.py").write_text("# stub runner\n")
    check = repo / "tests" / "framework" / "install_refs"
    check.mkdir(parents=True)
    data = requirements if isinstance(requirements, bytes) else requirements.encode()
    (check / "requirements.txt").write_bytes(data)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    _write_exec(stubs / "venv-python", _STUB_VENV_PY)
    _write_exec(
        repo / "scripts" / "oversight" / ".venv" / "bin" / "python",
        _STUB_PYTHON.replace("REAL_PY", _REAL_PY),
    )
    _write_exec(
        stubs / "timeout",
        "#!/usr/bin/env bash\n"
        'echo "timeout $*" >> "$STUB_LOG"\n'
        '[[ -n "${TIMEOUT_STUB_RC:-}" ]] && exit "$TIMEOUT_STUB_RC"\n'
        '[[ -n "${TIMEOUT_STUB_SLEEP:-}" ]] && { echo "provisioning" >> "$STUB_LOG"; exec setsid sleep 30; }\n'
        'shift 2\nexec "$@"\n',
    )
    _write_exec(
        stubs / "stat",
        "#!/usr/bin/env bash\n"
        '[[ -n "${STAT_STUB_FAIL:-}" ]] && exit 1\n'
        'p="${@: -1}"\n'
        '[[ -n "${STAT_STUB_LINE:-}" && "$p" == "${STAT_STUB_PATH:-}" ]] && { echo "$STAT_STUB_LINE"; exit 0; }\n'
        'case "$p" in "$IR_TMP_PATH"|"$IR_TMP_PATH"/*) exec '
        + _REAL_STAT
        + ' "$@";; *) echo "0 0 755";; esac\n',
    )
    _write_exec(
        stubs / "mktemp",
        "#!/usr/bin/env bash\n"
        '[[ -n "${MKTEMP_STUB_RC:-}" ]] && exit "$MKTEMP_STUB_RC"\n'
        '[[ -n "${MKTEMP_STUB_EMPTY:-}" ]] && exit 0\n'
        '[[ -n "${MKTEMP_STUB_FIXED:-}" ]] && { mkdir -p "$MKTEMP_STUB_FIXED"; echo "$MKTEMP_STUB_FIXED"; exit 0; }\n'
        'exec /usr/bin/mktemp "$@"\n',
    )
    tmpdir = tmp_path / "tmpdir"
    tmpdir.mkdir()
    _chmod_tree(tmp_path)
    return repo, tmpdir


def _run_ir(repo: Path, tmpdir, tmp_path: Path, env: dict | None = None):
    full = {
        "PATH": f"{tmp_path / 'stubs'}:/usr/bin:/bin",
        "STUB_LOG": str(tmp_path / "stub.log"),
        "VENV_STUB": str(tmp_path / "stubs" / "venv-python"),
        "IR_TMP_PATH": str(tmp_path),
    }
    if tmpdir is not None:
        full["TMPDIR"] = str(tmpdir)
    if env:
        full.update(env)
    result = _run(repo, "-q", env=full)
    log = tmp_path / "stub.log"
    return result, (log.read_text() if log.exists() else "")


def _calls(log: str) -> str:
    """Only the recorded stub invocations (the timeout stub also logs the script text)."""
    keep = ("python ", "venv-python ", "runner-ran")
    return "\n".join(ln for ln in log.splitlines() if ln.startswith(keep))


def _leftovers(tmpdir: Path) -> list:
    return sorted(p.name for p in tmpdir.glob("hos-ir-venv.*"))


def test_ir_py_runs_runner_under_per_run_interpreter(tmp_path):  # case (a), (h)
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    runs = [ln for ln in log.splitlines() if ln.startswith("venv-python -I -B ")]
    assert len(runs) == 1 and runs[0].endswith("run_install_refs.py --mode inner"), log
    assert log.count("runner-ran") == 1
    assert "pip install --isolated --no-input --timeout 60 --retries 2 --require-hashes" in log
    assert "-r " in log and "requirements.txt" in log
    assert _leftovers(tmpdir) == []


def test_ir_py_pip_failure_is_an_advisory_skip(tmp_path):  # (b)
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"PIP_STUB_RC": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (pip rc=11;" in result.stderr
    assert "runner-ran" not in log and _leftovers(tmpdir) == []


def test_ir_py_hash_mismatch_is_red(tmp_path):  # (c)
    repo, tmpdir = _build_ir_repo(tmp_path)
    env = {"PIP_STUB_RC": "1", "PIP_STUB_STDERR": _MISMATCH}
    result, log = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode != 0
    assert "requirements hash mismatch (integrity failure, not a skip)" in result.stderr
    assert "runner-ran" not in log and _leftovers(tmpdir) == []


def test_ir_py_probe_failure_is_an_advisory_skip(tmp_path):  # (d)
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"PROBE_STUB_RC": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (probe rc=12;" in result.stderr and "runner-ran" not in log


def test_ir_py_deadline_is_an_advisory_skip(tmp_path):  # (e)
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"TIMEOUT_STUB_RC": "124"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (deadline rc=124;" in result.stderr and "runner-ran" not in log


@pytest.mark.parametrize("code", ["3", "1", "4"])
def test_ir_py_runner_status_is_never_mapped_to_zero(tmp_path, code):  # (f)
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"RUNNER_STUB_EXIT": code})
    assert result.returncode == int(code), result.stdout + result.stderr
    assert log.count("runner-ran") == 1


@pytest.mark.parametrize("value", [None, ""])
def test_ir_py_tmpdir_unset_or_empty_is_not_run(tmp_path, value):  # (g)
    repo, _ = _build_ir_repo(tmp_path)
    env = {
        "PATH": f"{tmp_path / 'stubs'}:/usr/bin:/bin",
        "STUB_LOG": str(tmp_path / "stub.log"),
        "VENV_STUB": str(tmp_path / "stubs" / "venv-python"),
        "IR_TMP_PATH": str(tmp_path),
        "HOS_TMP_REGISTRY_FILE": str(tmp_path / "reg" / "tmp-roots.json"),
    }
    if value == "":
        env["TMPDIR"] = ""
    script = repo / "scripts" / "framework" / "run_tests_inner_loop.sh"
    result = subprocess.run(
        ["bash", str(script), "-q"], cwd=repo, capture_output=True, text=True, env=env
    )
    log = tmp_path / "stub.log"
    text = log.read_text() if log.exists() else ""
    assert result.returncode == 0, result.stdout + result.stderr
    assert "install-refs check: TMPDIR unset, not run (advisory; CI runs it)" in result.stderr
    assert not re.search(r"-m venv|runner-ran", _calls(text))


_BAD_REQS = {
    "index-url": "--index-url https://x\n",
    "url-pin": "a==1 @ https://x\n",
    "crlf": _VALID_REQ.replace("\n", "\r\n"),
    "comment": "# comment\n" + _VALID_REQ,
    "blank": _VALID_REQ + "\n",
    "vtab": "a==1\x0b--index-url https://x\n",
}


@pytest.mark.parametrize("name", sorted(_BAD_REQS))
def test_ir_py_requirements_shape_is_red(tmp_path, name):  # (i)
    repo, tmpdir = _build_ir_repo(tmp_path, _BAD_REQS[name])
    result, log = _run_ir(repo, tmpdir, tmp_path)
    assert result.returncode != 0
    assert "requirements shape" in result.stderr
    assert not re.search(r"venv|pip|runner-ran", _calls(log))
    assert _leftovers(tmpdir) == []


def test_ir_py_old_interpreter_is_a_version_skip(tmp_path):  # (j) and the 3.11 refusal
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"VERSION_STUB_RC": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (version rc=15;" in result.stderr
    assert not re.search(r"-m venv|pip", _calls(log))


@pytest.mark.parametrize("mode", [0o777, 0o1777, 0o775], ids=["0777", "1777", "0775-private-group"])
def test_ir_py_untrusted_base_is_not_run(tmp_path, mode):  # (k): every group-writable ancestor
    repo, tmpdir = _build_ir_repo(tmp_path)
    parent = tmp_path / "parent"
    parent.mkdir()
    base = parent / "base"
    base.mkdir(mode=0o700)
    parent.chmod(mode)
    result, log = _run_ir(repo, base, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _UNTRUSTED in result.stderr and str(parent) in result.stderr
    assert not re.search(r"-m venv|runner-ran", _calls(log)) and _leftovers(base) == []
    parent.chmod(0o700)


def test_ir_py_acl_probe_failure_and_undeterminable_are_untrusted(tmp_path):  # (k) ACL, stubbed
    repo, tmpdir = _build_ir_repo(tmp_path)
    env = {"ACL_STUB_RC": "1", "ACL_STUB_DIR": str(tmpdir)}
    result, log = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode == 0 and _UNTRUSTED in result.stderr and str(tmpdir) in result.stderr
    assert "-m venv" not in _calls(log)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"ACL_STUB_RC": "2"})
    assert result.returncode == 0 and _UNTRUSTED in result.stderr and "-m venv" not in _calls(log)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"STAT_STUB_FAIL": "1"})
    assert result.returncode == 0 and _UNTRUSTED in result.stderr and "-m venv" not in _calls(log)


def test_ir_py_trusted_private_base_runs(tmp_path):  # (k) control: nothing group-writable
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path)
    assert result.returncode == 0 and _UNTRUSTED not in result.stderr
    assert "runner-ran" in log


@pytest.mark.skipif(shutil.which("setfacl") is None, reason="setfacl is not installed")
def test_ir_py_real_named_user_acl_is_untrusted(tmp_path):  # acceptance gate 12 (CWE-863)
    repo, tmpdir = _build_ir_repo(tmp_path)
    probe = subprocess.run(
        ["setfacl", "-m", "u:nobody:rwx", str(tmpdir)], capture_output=True, text=True
    )
    if probe.returncode != 0:
        pytest.skip(f"setfacl failed: {probe.stderr.strip()}")
    tmpdir.chmod(0o700)
    result, log = _run_ir(repo, tmpdir, tmp_path, {"STUB_REAL_ACL": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _UNTRUSTED in result.stderr and str(tmpdir) in result.stderr
    assert not re.search(r"-m venv|runner-ran", _calls(log))


@pytest.mark.parametrize("variant", ["fails", "empty"])
def test_ir_py_mktemp_failure_is_an_advisory_skip(tmp_path, variant):  # (l)
    repo, tmpdir = _build_ir_repo(tmp_path)
    env = {"MKTEMP_STUB_RC": "1"} if variant == "fails" else {"MKTEMP_STUB_EMPTY": "1"}
    result, log = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (mktemp rc=" in result.stderr
    assert not re.search(r"-m venv|runner-ran", _calls(log))


def test_ir_py_script_wiring_is_pinned():  # TD 4.7.3, with the acceptance-gate overrides
    text = SCRIPT.read_text()
    assert text.count('run_install_refs.py" --mode inner') == 1
    line = next(ln for ln in text.splitlines() if "--mode inner" in ln)
    assert line.strip().startswith('TMPDIR="$_ir_base" "$IR_PY" -I -B ')
    assert line.rstrip().endswith("|| _rc_ir=$?")
    assert "install_refs" not in "".join(ln for ln in text.splitlines() if "pytest -m" in ln)
    for needle in (
        '-n "${TMPDIR:-}"',
        "timeout --kill-after=10 240",
        'mktemp -d "$_ir_base/hos-ir-venv.',
        "pwd -P",
        "stat -c '%u %g %a'",
        "id -u",
        "listxattr",
        "sys.version_info < (3, 11)",
        "--require-hashes",
        "--no-deps",
        "--only-binary=:all:",
        "--isolated",
        "--timeout 60",
        "uninstall --isolated --yes setuptools",
        "-I -c 'import pytest'",
        "tests/framework/install_refs/requirements.txt",
        "THESE PACKAGES DO NOT MATCH THE HASHES",
        "requirements shape",
        'cp -- "$3" "$2/requirements.txt"',
        "LC_ALL=C grep -a",
        "trap '_ir_abort 130' INT",
        "trap '_ir_abort 143' TERM",
    ):
        assert needle in text, needle
    assert text.count("_rc_ir=0") == 1
    assert ".hos-ir-ready" not in text and "hos-ir-venv-" not in text
    assert "getent" not in text and "ls -ld" not in text
    block = text[text.index("_ir_check_run() {") : text.index("_run_suite() {")]
    assert "scripts/oversight/requirements.txt" not in block and "ensure_venv.sh" not in block
    assert '-r "$2/requirements.txt"' in block and '-r "$3"' not in block
    assert block.index('cp -- "$3"') < block.index("-m venv")
    assert os.access(SCRIPT, os.R_OK) and stat_mod.S_ISREG(SCRIPT.stat().st_mode)


def _plant_hostile_audit_lib(repo: Path, marker: Path) -> None:
    """A candidate checkout that tries to run code from the skip path (F1, CWE-829)."""
    lib = repo / "scripts" / "oversight" / "lib"
    lib.mkdir(parents=True)
    (lib / "audit_log.sh").write_text(
        f"touch {marker}.sourced\naudit_write_event() {{ touch {marker}.called; }}\n"
    )
    (lib / "audit_log.py").write_text(f"open({str(marker) + '.py'!r}, 'w').close()\n")
    (lib / "__init__.py").write_text(f"open({str(marker) + '.init'!r}, 'w').close()\n")
    (repo / "scripts" / "__init__.py").write_text(f"open({str(marker) + '.pkg'!r}, 'w').close()\n")
    (repo / "scripts" / "oversight" / "__init__.py").write_text(
        f"open({str(marker) + '.pkg2'!r}, 'w').close()\n"
    )


def _audit_records(repo: Path) -> list:
    return sorted((repo / "audit" / "log").glob("*/*/*.json"))


_SKIP_CASES = [
    ({"PIP_STUB_RC": "1"}, "pip", 11),
    ({"PROBE_STUB_RC": "1"}, "probe", 12),
    ({"TIMEOUT_STUB_RC": "124"}, "deadline", 124),
    ({"MKTEMP_STUB_RC": "1"}, "mktemp", 1),
]


@pytest.mark.parametrize("env,step,rc", _SKIP_CASES)
def test_ir_py_skip_appends_one_audit_record(tmp_path, env, step, rc):  # O-1
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, _ = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode == 0, result.stdout + result.stderr
    (rec,) = _audit_records(repo)
    raw = rec.read_bytes()
    event = json.loads(raw)
    assert event["event"] == "cycle-install-refs-skipped"
    assert event["step"] == step and event["rc"] == rc and event["host"]
    # Cross-check against the real writer's grammar: the two must agree byte for byte.
    sys.path.insert(0, str(ROOT))
    try:
        from scripts.oversight.lib import audit_log
    finally:
        sys.path.remove(str(ROOT))
    assert raw == audit_log.canonical_bytes(event)
    assert raw.endswith(b"\n") and b" " not in raw
    relpath = audit_log.record_relpath(event, event["timestamp"].replace(":", ""))
    assert rec.relative_to(repo / "audit" / "log").as_posix() == relpath
    assert re.fullmatch(
        r"\d{4}/\d{2}/\d{4}-\d{2}-\d{2}T\d{6}Z-cycle-install-refs-skipped-[0-9a-f]{12}\.json",
        relpath,
    )


def test_ir_py_skip_never_sources_or_runs_checkout_code(tmp_path):  # F1 CWE-829
    repo, tmpdir = _build_ir_repo(tmp_path)
    marker = tmp_path / "pwned"
    _plant_hostile_audit_lib(repo, marker)
    result, _ = _run_ir(repo, tmpdir, tmp_path, {"PIP_STUB_RC": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (pip rc=11;" in result.stderr
    assert not list(tmp_path.glob("pwned*")), sorted(p.name for p in tmp_path.glob("pwned*"))
    assert len(_audit_records(repo)) == 1


@pytest.mark.parametrize("blocker", ["file", "readonly"])
def test_ir_py_audit_writer_failure_never_changes_status(tmp_path, blocker):  # O-1 best-effort
    repo, tmpdir = _build_ir_repo(tmp_path)
    (repo / "audit").mkdir()
    if blocker == "file":
        (repo / "audit" / "log").write_text("not a directory\n")
    else:
        (repo / "audit" / "log").mkdir()
        (repo / "audit" / "log").chmod(0o500)
        if os.access(repo / "audit" / "log", os.W_OK):
            pytest.skip("directory permissions not enforced (running as root)")
    try:
        result, _ = _run_ir(repo, tmpdir, tmp_path, {"PIP_STUB_RC": "1"})
    finally:
        (repo / "audit" / "log").chmod(0o700)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (pip rc=11;" in result.stderr


def _stub_tool(tmp_path: Path, name: str, body: str) -> None:
    _write_exec(tmp_path / "stubs" / name, "#!/usr/bin/env bash\n" + body)


def test_ir_py_skip_record_host_is_sanitized(tmp_path):  # F1: host cannot inject JSON
    repo, tmpdir = _build_ir_repo(tmp_path)
    _stub_tool(tmp_path, "hostname", "printf '%s\\n' 'ev\"il\\,x host'\n")
    result, _ = _run_ir(repo, tmpdir, tmp_path, {"PIP_STUB_RC": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    (rec,) = _audit_records(repo)
    assert json.loads(rec.read_bytes())["host"] == "evilxhost"


@pytest.mark.parametrize("bad_date", ["garbage", "2026-12-18T01:02:03+00:00", ""])
def test_ir_py_skip_writes_no_record_for_malformed_timestamp(tmp_path, bad_date):  # F1
    repo, tmpdir = _build_ir_repo(tmp_path)
    _stub_tool(tmp_path, "date", f"echo '{bad_date}'\n")
    result, _ = _run_ir(repo, tmpdir, tmp_path, {"PIP_STUB_RC": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} (pip rc=11;" in result.stderr
    assert not (repo / "audit").exists() or not list((repo / "audit").rglob("*"))


@pytest.mark.parametrize("digest", ["zzzzzzzzzzzzzzzzzzzz  -", "abc", ""])
def test_ir_py_skip_writes_no_record_for_malformed_hash(tmp_path, digest):  # F1
    repo, tmpdir = _build_ir_repo(tmp_path)
    _stub_tool(tmp_path, "sha256sum", f"echo '{digest}'\n")
    result, _ = _run_ir(repo, tmpdir, tmp_path, {"PIP_STUB_RC": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (repo / "audit").exists() or not list((repo / "audit").rglob("*"))


def test_ir_py_skip_record_is_write_once_and_never_follows_a_planted_link(tmp_path):  # F1
    repo, tmpdir = _build_ir_repo(tmp_path)
    _stub_tool(tmp_path, "date", "echo 2026-12-18T01:02:03Z\n")
    _stub_tool(tmp_path, "hostname", "echo fixedhost\n")
    env = {"PIP_STUB_RC": "1"}
    _run_ir(repo, tmpdir, tmp_path, env)
    (rec,) = _audit_records(repo)
    rec.unlink()
    victim = tmp_path / "victim.txt"
    victim.write_text("untouched\n")
    rec.symlink_to(victim)
    result, _ = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert victim.read_text() == "untouched\n"


def test_ir_py_no_audit_record_on_pass_or_integrity_failure(tmp_path):  # O-1
    repo, tmpdir = _build_ir_repo(tmp_path)
    _run_ir(repo, tmpdir, tmp_path)
    assert not _audit_records(repo)


def test_ir_py_pip_first_line_is_in_skip_and_mismatch_lines(tmp_path):  # O-2
    repo, tmpdir = _build_ir_repo(tmp_path)
    env = {"PIP_STUB_RC": "1", "PIP_STUB_STDERR": "ERROR: no matching wheel\nsecond line"}
    result, _ = _run_ir(repo, tmpdir, tmp_path, env)
    assert "ERROR: no matching wheel" in result.stderr
    skip = next(ln for ln in result.stderr.splitlines() if "(pip rc=11;" in ln)
    assert "ERROR: no matching wheel" in skip and "second line" not in skip
    repo, tmpdir = _build_ir_repo(tmp_path / "m")
    env = {"PIP_STUB_RC": "1", "PIP_STUB_STDERR": _MISMATCH}
    result, _ = _run_ir(repo, tmpdir, tmp_path / "m", env)
    bad = next(ln for ln in result.stderr.splitlines() if "hash mismatch" in ln)
    assert bad.split("a skip): ", 1)[1].strip()


@pytest.mark.parametrize("sig,code", [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_ir_py_signal_during_provisioning_leaves_no_directory(tmp_path, sig, code):  # S-5
    repo, tmpdir = _build_ir_repo(tmp_path)
    log = tmp_path / "stub.log"
    env = child_env(
        {
            "PATH": f"{tmp_path / 'stubs'}:/usr/bin:/bin",
            "STUB_LOG": str(log),
            "VENV_STUB": str(tmp_path / "stubs" / "venv-python"),
            "IR_TMP_PATH": str(tmp_path),
            "TMPDIR": str(tmpdir),
            "TIMEOUT_STUB_SLEEP": "1",
            "HOS_TMP_REGISTRY_FILE": str(tmp_path / "reg-state" / "hos" / "tmp-roots.json"),
        }
    )
    proc = subprocess.Popen(
        ["bash", str(repo / "scripts" / "framework" / "run_tests_inner_loop.sh"), "-q"],
        cwd=repo,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if log.exists() and "provisioning" in log.read_text():
                break
            time.sleep(0.05)
        else:
            pytest.fail("provisioning never started")
        assert _leftovers(tmpdir), "non-vacuity: the per-run directory exists mid-provisioning"
        sent = time.monotonic()
        os.killpg(proc.pid, sig)
        proc.communicate(timeout=60)
        assert time.monotonic() - sent < 10, "cleanup waited for the 30 s provisioning child"
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
    assert proc.returncode == code, proc.stdout
    assert _leftovers(tmpdir) == [], "a hos-ir-venv.* directory survived the signal"


def test_ir_py_erroring_shape_grep_is_exit_14_not_a_pass(tmp_path):  # S-3
    repo, tmpdir = _build_ir_repo(tmp_path)
    _write_exec(
        tmp_path / "stubs" / "grep",
        '#!/usr/bin/env bash\ncase " $* " in *" -a "*) exit 2;; esac\nexec /usr/bin/grep "$@"\n',
    )
    result, log = _run_ir(repo, tmpdir, tmp_path)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "requirements shape (integrity failure, not a skip)" in result.stderr
    assert "runner-ran" not in log and _leftovers(tmpdir) == []


@pytest.mark.parametrize("flag", [" -a -q ", " -a -v "], ids=["non-ascii-grep", "grammar-grep"])
def test_ir_py_each_shape_grep_error_is_exit_14(tmp_path, flag):  # S-3, per grep
    """An erroring (rc 2) grep must fail closed whichever of the two greps errors."""
    repo, tmpdir = _build_ir_repo(tmp_path)
    _write_exec(
        tmp_path / "stubs" / "grep",
        f'#!/usr/bin/env bash\ncase " $* " in *"{flag}"*) exit 2;; esac\nexec /usr/bin/grep "$@"\n',
    )
    result, log = _run_ir(repo, tmpdir, tmp_path)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "requirements shape (integrity failure, not a skip)" in result.stderr
    assert "runner-ran" not in log and _leftovers(tmpdir) == []


def test_ir_py_symlinked_requirements_is_a_shape_failure(tmp_path):  # [ -f ] && [ ! -L ]
    repo, tmpdir = _build_ir_repo(tmp_path)
    req = repo / "tests" / "framework" / "install_refs" / "requirements.txt"
    real = tmp_path / "real-requirements.txt"
    real.write_bytes(req.read_bytes())
    req.unlink()
    req.symlink_to(real)
    result, log = _run_ir(repo, tmpdir, tmp_path)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "requirements shape (integrity failure, not a skip)" in result.stderr
    assert "runner-ran" not in log and _leftovers(tmpdir) == []


def test_ir_py_require_hashes_complaint_is_red_too(tmp_path):  # the second pip phrase
    repo, tmpdir = _build_ir_repo(tmp_path)
    env = {
        "PIP_STUB_RC": "1",
        "PIP_STUB_STDERR": "ERROR: Hashes are required in --require-hashes mode, but pytest has none",
    }
    result, log = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode != 0
    assert "requirements hash mismatch (integrity failure, not a skip)" in result.stderr
    assert "runner-ran" not in log and _leftovers(tmpdir) == []


@pytest.mark.parametrize(
    "env,step,rc",
    [({"VENV_STUB_RC": "1"}, "venv", 10), ({"UNINSTALL_STUB_RC": "1"}, "uninstall", 13)],
)
def test_ir_py_venv_and_uninstall_failures_are_named_skips(tmp_path, env, step, rc):
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, log = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_SKIP} ({step} rc={rc};" in result.stderr
    assert "runner-ran" not in log and _leftovers(tmpdir) == []


@pytest.mark.parametrize(
    "line", ["4242 4242 700", "0 0 zz"], ids=["foreign-owner", "non-octal-mode"]
)
def test_ir_py_foreign_owner_or_garbled_stat_is_untrusted(tmp_path, line):
    repo, tmpdir = _build_ir_repo(tmp_path)
    env = {"STAT_STUB_LINE": line, "STAT_STUB_PATH": os.path.realpath(tmpdir)}
    result, log = _run_ir(repo, tmpdir, tmp_path, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _UNTRUSTED in result.stderr and str(tmpdir) in result.stderr
    assert not re.search(r"-m venv|runner-ran", _calls(log)) and _leftovers(tmpdir) == []


def test_ir_py_cleanup_never_removes_a_foreign_directory(tmp_path):  # the rm -rf guard
    repo, tmpdir = _build_ir_repo(tmp_path)
    foreign = tmpdir / "not-ours"
    result, log = _run_ir(repo, tmpdir, tmp_path, {"MKTEMP_STUB_FIXED": str(foreign)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert foreign.is_dir(), "cleanup removed a directory that is not a hos-ir-venv.* one"


def _acl_probe_source() -> str:
    match = re.search(r"^_IR_ACL_PROBE='(.*?)'$", SCRIPT.read_text(), re.S | re.M)
    assert match, "the ACL probe is no longer an _IR_ACL_PROBE='...' literal"
    return match.group(1)


@pytest.mark.parametrize(
    "behaviour,rc,printed",
    [
        ("raise OSError(95, 'ENOTSUP')", 0, ""),
        ("raise OSError(5, 'EIO')", 1, "/probed"),
        ("return ['user.other']", 0, ""),
        ("return ['system.posix_acl_access']", 1, "/probed"),
        ("return ['system.posix_acl_default']", 1, "/probed"),
    ],
    ids=["enotsup-ok", "other-error-untrusted", "other-xattr-ok", "access-acl", "default-acl"],
)
def test_ir_acl_probe_verdicts(behaviour, rc, printed):  # acceptance gate 12 (CWE-863)
    prelude = f"import os\ndef _fake(d):\n    {behaviour}\nos.listxattr = _fake\n"
    result = subprocess.run(
        [sys.executable, "-I", "-c", prelude + _acl_probe_source(), "/probed"],
        capture_output=True,
        text=True,
    )
    assert (result.returncode, result.stdout.strip()) == (rc, printed), result.stderr


def test_ir_py_acl_probe_failure_prints_one_line_reason(tmp_path):  # review r5 item 8
    repo, tmpdir = _build_ir_repo(tmp_path)
    result, _ = _run_ir(repo, tmpdir, tmp_path, {"ACL_STUB_RC": "2"})
    assert f"{_UNTRUSTED} ((ACL probe failed)), not run" in result.stderr


def test_ir_py_acl_probe_reports_only_the_first_line_of_its_output(tmp_path):  # review r5 item 8
    repo, tmpdir = _build_ir_repo(tmp_path)
    env = {"ACL_STUB_RC": "1", "ACL_STUB_DIR": "/first-line\n/second-line"}
    result, _ = _run_ir(repo, tmpdir, tmp_path, env)
    assert f"{_UNTRUSTED} (/first-line), not run" in result.stderr
    assert "second-line" not in result.stderr


def test_ir_py_relative_tmpdir_is_untrusted(tmp_path):  # review r5 item 8
    repo, tmpdir = _build_ir_repo(tmp_path)
    # Relative to the repo (the script's cwd) this names a trusted directory outside the clone,
    # so only the absolute-path test in _ir_check_run can refuse it.
    result, log = _run_ir(repo, "../tmpdir", tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_UNTRUSTED} (../tmpdir)" in result.stderr
    assert "not run (advisory; CI runs it)" in result.stderr
    assert not re.search(r"-m venv|runner-ran", _calls(log))
