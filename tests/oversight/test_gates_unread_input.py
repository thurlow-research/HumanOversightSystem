"""A gate must not report a pass on input it never read (#2747).

Drives the real bash_check.sh, portability_check.sh and secret_scan.sh in
scratch git repos.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.oversight.test_scan_gates_empty_args import _DETECT_SECRETS, _GATES, _REPO, _SECRET, _run

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash unavailable")

needs_detect_secrets = pytest.mark.skipif(
    not _DETECT_SECRETS, reason="detect-secrets not installed"
)
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can read every file")

_BASH_CHECK = _GATES / "bash_check.sh"
_PORTABILITY = _GATES / "portability_check.sh"

# Built at run time so that our own scan does not flag this file.
_KEY = "AKIA" + "Z7QF3MXN5RTPLK2W"
_SECRET_LINE = f'k = "{_KEY}"\n'
_FOUND = "GATE FAIL: potential secrets detected"
_UNREAD = "GATE FAIL: the secret scan could not be read"
_STAMP = "scripts/framework/validation-stamps/a.stamp"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    (root / "ok.py").write_text("x = 1\n")
    _git(root, "add", "ok.py")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _out(res: subprocess.CompletedProcess) -> str:
    return res.stdout + res.stderr


# ── bash_check.sh ────────────────────────────────────────────────────────────


def _bash_check(root: Path, *lines: str) -> subprocess.CompletedProcess:
    (root / "a.sh").write_text("\n".join(("#!/usr/bin/env bash", *lines)) + "\n")
    return _run(_BASH_CHECK, root, "a.sh")


# Where a closing marker follows, it is there so that a false heredoc start
# would close normally and hide the line between.
@pytest.mark.parametrize(
    "lines",
    [
        ['echo hi  # a 5" pipe', "mapfile -t a < f"],
        ["tr -d '\"' < f", "mapfile -t a < f"],
        ["x=$((1 << SHIFT))", "mapfile -t a < f", "SHIFT"],
        ["((x=(1+2)<<SHIFT))", "mapfile -t a < f", "SHIFT"],
        ["read x <<<foo", "mapfile -t a < f", "foo"],
        ["echo hi  # see <<EOF", "mapfile -t a < f", "EOF"],
        ["# see <<EOF", "mapfile -t a < f", "EOF"],
        ['echo "<<EOF"', "mapfile -t a < f"],
        ['echo "<<EOF"', "mapfile -t a < f", "cat <<EOF", "text", "EOF"],
        ["cat <<EOF", "text", "EOF", "mapfile -t a < f"],
        ["cat <<-'EOF'", "text", "\tEOF", "mapfile -t a < f"],
        ["mapfile;"],
        ["mapfile<f"],
        ["x=$(readarray)"],
    ],
)
def test_bash_check_reads_the_line(repo, lines):
    res = _bash_check(repo, *lines)

    number = 2 + next(i for i, line in enumerate(lines) if "mapfile" in line or "readarray" in line)
    assert res.returncode == 1, _out(res)
    assert f"a.sh:{number}: " in res.stdout


@pytest.mark.parametrize(
    "lines",
    [
        ["cat <<EOF", "mapfile -t a", "EOF"],
        ["cat << 'EOF'", "mapfile -t a", "EOF"],
        ["cat <<\\EOF", "mapfile -t a", "EOF"],
        ["echo 'banned: mapfile/readarray, mapfile.'"],
        ["echo 'banned: \\${x^^} and \\${x,,}'"],
    ],
)
def test_bash_check_does_not_flag_text(repo, lines):
    res = _bash_check(repo, *lines)

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


@not_root
def test_bash_check_names_a_file_it_cannot_read(repo):
    (repo / "a.sh").write_text("#!/usr/bin/env bash\n")
    (repo / "a.sh").chmod(0)

    res = _run(_BASH_CHECK, repo, "a.sh")

    assert res.returncode == 1, _out(res)
    assert "a.sh: cannot read this file" in res.stdout


def test_bash_check_skips_a_directory_named_like_a_script(repo):
    (repo / "d.sh").mkdir()

    res = _run(_BASH_CHECK, repo, "d.sh")

    assert res.returncode == 0, _out(res)


# ── portability_check.sh ─────────────────────────────────────────────────────


@not_root
def test_portability_check_names_a_file_it_cannot_read(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "a.py").chmod(0)

    res = _run(_PORTABILITY, repo, "a.py")

    assert res.returncode == 1, _out(res)
    assert "a.py: cannot read this file" in res.stdout
    assert "GATE PASS" not in res.stdout


def test_portability_check_skips_a_directory(repo):
    (repo / "d.py").mkdir()

    res = _run(_PORTABILITY, repo, "d.py", "ok.py")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


# ── secret_scan.sh: link targets ─────────────────────────────────────────────


def _links(root: Path, kind: str, secret: bool) -> str:
    """Make one link of `kind` whose target text holds the key if `secret`."""
    name = _KEY if secret else "plain"
    if kind == "file":
        (root / name).write_text("x\n")
        target = name
    elif kind == "dir":
        (root / name).mkdir()
        (root / name / "f").write_text("x\n")
        target = name
    else:
        target = f"no/{name}"
    (root / "lnk").symlink_to(target)
    return "lnk"


def _select(root: Path, mode: str, link: str) -> list[str]:
    _git(root, "add", "-A")
    if mode == "explicit":
        return [link]
    if mode == "diff":
        _git(root, "commit", "-q", "-m", "links")
        return ["--diff", "HEAD~1"]
    return [f"--{mode}"]


@needs_detect_secrets
@pytest.mark.parametrize("mode", ["explicit", "diff", "staged", "all"])
@pytest.mark.parametrize("kind", ["file", "dir", "broken"])
def test_a_secret_in_a_link_target_fails(repo, kind, mode):
    link = _links(repo, kind, secret=True)

    res = _run(_SECRET, repo, *_select(repo, mode, link))

    assert res.returncode == 1, _out(res)
    assert _FOUND in res.stdout
    assert f"link {'./' if mode == 'all' else ''}lnk" in res.stdout
    assert _KEY not in _out(res)


@needs_detect_secrets
@pytest.mark.parametrize("mode", ["explicit", "diff", "staged", "all"])
@pytest.mark.parametrize("kind", ["file", "dir", "broken"])
def test_a_clean_link_passes(repo, kind, mode):
    link = _links(repo, kind, secret=False)

    res = _run(_SECRET, repo, *_select(repo, mode, link))

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


@needs_detect_secrets
def test_a_broken_link_as_the_only_change_is_scanned(repo):
    link = _links(repo, "broken", secret=True)

    res = _run(_SECRET, repo, *_select(repo, "diff", link))

    assert "changeset = 0 file(s)" in res.stdout
    assert res.returncode == 1, _out(res)
    assert "target of link lnk" in res.stdout


@needs_detect_secrets
@pytest.mark.parametrize("first", [b"a\nb\rc", b"caf\xc3\xa9", b"\xff"])
def test_an_odd_first_target_does_not_hide_or_misname_the_next(repo, first):
    os.symlink(first, os.fsencode(repo / "a"))
    (repo / "b").symlink_to(f"no/{_KEY}")
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, "a", "b")

    assert res.returncode == 1, _out(res)
    assert "target of link b " in res.stdout
    assert _KEY not in _out(res)


@needs_detect_secrets
def test_all_leaves_out_links_under_node_modules(repo):
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "lnk").symlink_to(f"no/{_KEY}")

    res = _run(_SECRET, repo, "--all")

    assert res.returncode == 0, _out(res)


@pytest.mark.parametrize("gate", [_BASH_CHECK, _PORTABILITY])
def test_other_gates_still_report_a_broken_link_as_not_checked(repo, gate):
    (repo / "lnk.sh").symlink_to("nowhere")
    _git(repo, "add", "-A")

    res = _run(gate, repo, "lnk.sh")

    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED" in res.stdout
    assert "changeset = 0 file(s)" in res.stdout


# ── secret_scan.sh: directories ──────────────────────────────────────────────


@needs_detect_secrets
@pytest.mark.parametrize("name", ["caf\u00e9.py", 'q"k.py'])
def test_a_secret_file_beside_a_directory_fails(repo, name):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("x = 1\n")
    (repo / name).write_text(_SECRET_LINE)
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, name, "pkg")

    assert res.returncode == 1, _out(res)
    assert _FOUND in res.stdout


@needs_detect_secrets
def test_a_non_ascii_secret_file_inside_a_directory_fails(repo):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "caf\u00e9.py").write_text(_SECRET_LINE)
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, "pkg")

    assert res.returncode == 1, _out(res)
    assert _FOUND in res.stdout


@needs_detect_secrets
def test_a_secret_file_beside_a_submodule_folder_fails(repo):
    sub = repo / "mod"
    sub.mkdir()
    _git(sub, "init", "-q")
    (sub / "f.py").write_text("x = 1\n")
    _git(sub, "add", "-A")
    _git(sub, "commit", "-q", "-m", "sub")
    (repo / 'q"\u00e9.py').write_text(_SECRET_LINE)
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, 'q"\u00e9.py', "mod")

    assert res.returncode == 1, _out(res)
    assert _FOUND in res.stdout


def _stub(tmp_path: Path, body: str) -> dict[str, str]:
    stub = tmp_path / "stub.sh"
    stub.write_text("#!/usr/bin/env bash\n" + body)
    stub.chmod(0o755)
    return {"HOS_DETECT_SECRETS_BIN": str(stub)}


def test_the_git_setting_is_added_after_those_in_the_environment(repo, tmp_path):
    record = tmp_path / "config.txt"
    env = _stub(
        tmp_path,
        f'git config --get-regexp "^(core.quotepath|hos.mark)$" > "{record}"\n'
        "echo '{\"results\": {}}'\n",
    )
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="hos.mark", GIT_CONFIG_VALUE_0="kept")

    res = _run(_SECRET, repo, "ok.py", env_extra=env)

    assert res.returncode == 0, _out(res)
    assert record.read_text().splitlines() == ["hos.mark kept", "core.quotepath false"]


def test_a_finding_is_still_reported_when_a_later_call_does_not_complete(repo, tmp_path):
    (repo / "lnk").symlink_to("nowhere")
    _git(repo, "add", "-A")
    env = _stub(
        tmp_path,
        'if [[ "$2" == link-targets.txt ]]; then\n'
        '  echo \'{"results": {"link-targets.txt": [{"line_number": 1, "type": "T"}]}}\'\n'
        "else\n  exit 1\nfi\n",
    )

    res = _run(_SECRET, repo, "lnk", "ok.py", env_extra=env)

    assert res.returncode == 1, _out(res)
    assert "did not complete after retries" in res.stdout
    assert res.stdout.rstrip().splitlines()[-1].startswith(_FOUND)


# ── secret_scan.sh: unreadable and stamp-only input ──────────────────────────


@not_root
def test_an_unreadable_file_fails_and_is_named(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "a.py").chmod(0)

    res = _run(_SECRET, repo, "a.py")

    assert res.returncode == 1, _out(res)
    assert "cannot read a.py" in res.stdout
    assert _UNREAD in res.stdout
    assert _FOUND not in res.stdout
    assert "GATE PASS" not in res.stdout


@needs_detect_secrets
@not_root
def test_found_and_unreadable_are_both_reported(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "a.py").chmod(0)
    (repo / "b.py").write_text(_SECRET_LINE)

    res = _run(_SECRET, repo, "a.py", "b.py")

    assert res.returncode == 1, _out(res)
    assert _UNREAD in res.stdout
    assert _FOUND in res.stdout


def _stamp(repo: Path) -> None:
    (repo / _STAMP).parent.mkdir(parents=True)
    (repo / _STAMP).write_text("x\n")


def test_a_stamp_only_list_is_not_checked_and_not_a_pass(repo):
    _stamp(repo)

    res = _run(_SECRET, repo, _STAMP)

    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED — all 1 supplied file(s) are stamp-exempt" in res.stdout
    assert "GATE PASS" not in res.stdout


# ── secret_scan.sh: files that are not valid UTF-8 ───────────────────────────


# One Latin-1 byte, in a comment.
_LATIN1 = b"# caf\xe9\n"
_BINARY = b"\x00\xff" + _SECRET_LINE.encode()


@needs_detect_secrets
@pytest.mark.parametrize("name", ["a.py", ".env", "noext"])
def test_a_secret_in_a_latin_1_file_fails_under_its_own_name(repo, name):
    (repo / "d").mkdir()
    (repo / "d" / name).write_bytes(_LATIN1 + b"\r\n" + _SECRET_LINE.encode())

    res = _run(_SECRET, repo, f"d/{name}")

    assert res.returncode == 1, _out(res)
    assert f"  d/{name}:3 " in res.stdout
    assert _FOUND in res.stdout
    assert _KEY not in _out(res)


@needs_detect_secrets
def test_a_clean_latin_1_file_passes(repo):
    (repo / "a.py").write_bytes(_LATIN1)

    res = _run(_SECRET, repo, "a.py")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


@needs_detect_secrets
def test_a_binary_file_is_reported_and_hides_nothing(repo):
    (repo / "bin.dat").write_bytes(_BINARY)
    (repo / "a.py").write_text(_SECRET_LINE)

    res = _run(_SECRET, repo, "bin.dat", "a.py")

    assert res.returncode == 1, _out(res)
    assert "bin.dat is not text, so it was not scanned" in res.stdout
    assert "  a.py:1 " in res.stdout


def test_a_binary_file_alone_is_not_checked(repo):
    (repo / "bin.dat").write_bytes(_BINARY)

    res = _run(_SECRET, repo, "bin.dat")

    assert res.returncode == 0, _out(res)
    assert "bin.dat is not text, so it was not scanned" in res.stdout
    assert "NOT CHECKED" in res.stdout
    assert "GATE PASS" not in res.stdout


def test_a_failed_encoding_check_fails_the_gate(repo, tmp_path):
    gate = _gate_copy(tmp_path, '[[ "$3" == *incrementaldecoder* ]] && exit 1\n')
    env = _stub(tmp_path, "echo '{\"results\": {}}'\n")

    res = _run(gate, repo, "ok.py", env_extra={**env, "HOME": str(tmp_path)})

    assert res.returncode == 1, _out(res)
    assert "cannot check which files are UTF-8 text" in res.stdout
    assert _UNREAD in res.stdout


# ── secret_scan.sh: the fallback grep (detect-secrets not installed) ─────────


def _gate_copy(tmp_path: Path, python_body: str) -> Path:
    """A copy of the secret gate whose venv python is a stand-in."""
    copy = tmp_path / "gatecopy" / "scripts" / "oversight"
    shutil.copytree(
        _REPO / "scripts" / "oversight",
        copy,
        ignore=shutil.ignore_patterns(".venv", "__pycache__"),
    )
    python = copy / ".venv" / "bin" / "python3"
    python.parent.mkdir(parents=True)
    # The venv smoke test imports packages this stand-in does not have.
    python.write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$3" == "import radon"* ]] && exit 0\n'
        f'{python_body}exec "{sys.executable}" "$@"\n'
    )
    python.chmod(0o755)
    return copy / "gates" / "secret_scan.sh"


@pytest.fixture
def fallback(tmp_path: Path):
    """Run a copy of the gate whose venv has no detect-secrets."""
    gate = _gate_copy(tmp_path, "")
    path = os.pathsep.join(
        d
        for d in os.environ["PATH"].split(os.pathsep)
        if not os.path.exists(os.path.join(d, "detect-secrets"))
    )
    env = {"PATH": path, "HOME": str(tmp_path), "HOS_DETECT_SECRETS_BIN": ""}

    def run(root: Path, *args: str, first_on_path: str = ""):
        extra = {**env}
        if first_on_path:
            extra["PATH"] = first_on_path + os.pathsep + path
        res = _run(gate, root, *args, env_extra=extra)
        assert "fallback secret grep" in res.stdout or "NOT CHECKED" in res.stdout, _out(res)
        return res

    return run


def test_fallback_grep_takes_no_path_as_an_option(repo, fallback, tmp_path):
    # The gate refuses a path that begins with "-", so only the arguments that
    # grep receives can show the "--".
    record = tmp_path / "grep.txt"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "grep").write_text(
        "#!/usr/bin/env bash\n"
        f'[[ "$1" == *niE ]] && printf \'%s %s\\n\' "$1" "$3" >> "{record}"\n'
        f'exec "{shutil.which("grep")}" "$@"\n'
    )
    (stubs / "grep").chmod(0o755)
    (repo / "lnk").symlink_to("ok.py")
    _git(repo, "add", "-A")

    res = fallback(repo, "ok.py", "lnk", first_on_path=str(stubs))

    assert res.returncode == 0, _out(res)
    assert set(record.read_text().splitlines()) == {"-rniE --", "-niE --"}


def test_fallback_stamp_only_is_not_a_pass(repo, fallback):
    _stamp(repo)

    res = fallback(repo, _STAMP)

    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED" in res.stdout
    assert "GATE PASS" not in res.stdout


def test_fallback_scans_link_text_without_printing_it(repo, fallback):
    (repo / "lnk").symlink_to("no/AWS_SECRET-marker")
    _git(repo, "add", "-A")

    res = fallback(repo, "lnk")

    assert res.returncode == 1, _out(res)
    assert "in the target of link lnk" in res.stdout
    assert "marker" not in _out(res)
    assert _FOUND in res.stdout


@not_root
def test_fallback_grep_error_fails_the_gate(repo, fallback):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("x = 1\n")
    (repo / "pkg" / "a.py").chmod(0)

    res = fallback(repo, "pkg")

    assert res.returncode == 1, _out(res)
    assert _UNREAD in res.stdout
    assert _FOUND not in res.stdout
    assert "GATE PASS" not in res.stdout


def test_fallback_clean_file_passes(repo, fallback):
    res = fallback(repo, "ok.py")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout
