"""Consumer install/upgrade smoke test, required by ``cut_release.sh`` step 2b (#2137).

Design: docs/v0.7.0/TD-2137-S1-install-upgrade-smoke.md (architect-approved).

Three install-driven fixtures (fresh ``--local`` install, a real ``git archive
v0.6.0`` -> current upgrade, and a dirty role dir) each do all their subprocess
work once and return a frozen record. Tests assert on the record only, so none
reads the filesystem after the fixture's tree has been deleted (the tree is
removed to stay inside the session temp budget, tests/tmp_hygiene.py).

The "first cycle" is the installed ``bin/hos-cron``'s own temp-root block,
extracted between two comment anchors and run with ``_audit`` stubbed.

Every child gets an isolated HOME and an explicit HOS_TMP_REGISTRY_FILE: the
resolver derives home from the passwd entry, not $HOME (TD R-3).
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import regions

from tests.conftest import load_module_from_path
from tests.tmp_hygiene import child_env

ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = ROOT / "bootstrap" / "hos_install.sh"
THIS_FILE = Path(__file__).resolve()

V060_TAG = "v0.6.0"
V060_COMMIT = "7b1220e48cfe53cc014c94da8b41c5cb91eee2e2"  # pragma: allowlist secret
LOCAL_RELEASE = "LOCAL (unvalidated working copy)"
PROJECT_AGENT = "code-reviewer"
PROJECT_SENTINEL = b"SMOKE-2137 consumer PROJECT body: must survive the upgrade.\n"
CRON_BLOCK_START = "# ── Per-role disk temp dir (#2054"
CRON_BLOCK_END = "# ── Low-space trigger"
CUT_STEP_START = "# ── Consumer install/upgrade smoke test (#2137)"
CUT_STEP_END = "# ── Validation gate"
RESOLVE_CALL = 'hos_tmp_root.py" resolve --repo "$REPO_ROOT" --role "$ROLE" --create'
S4A_PENDING = pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="#2100 S4a (install-time tmp-root registration) is not on main; "
    "remove this marker when S4a lands — TD-2137-S1 §5.4",
)
ROLES = {"worker": "Worker", "overseer": "Overseer", "human": "Human", "local": "Local"}
_REMEDY_RE = re.compile(r"python3 (\S+) mark --repo (\S+) --role (\S+) --reviewed")
_TMP_ROOT_LINE_RE = re.compile(r"^\s*(?:export\s+)?HOS_TMP_ROOT=")

_counter = {"n": 0}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def expected_role_dir(target: Path, role_dir_name: str) -> Path:
    joined = os.path.join(os.path.realpath(target), "../.tmp")
    return Path(os.path.normpath(joined)) / role_dir_name


def _env(base: Path) -> dict[str, str]:
    env = {
        "HOME": str(base / "home"),
        "PATH": os.environ["PATH"],
        "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOS_TMP_REGISTRY_FILE": str(base / "home" / ".local/state/hos/tmp-roots.json"),
    }
    out = child_env(env)
    assert out is not None
    return out


def _run(cmd, base: Path, *, timeout: int, env_extra=None, cwd=None):
    env = _env(base)
    env.update(env_extra or {})
    return subprocess.run(
        [str(c) for c in cmd],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        cwd=cwd,
    )


def _git(base: Path, repo: Path, *args: str) -> subprocess.CompletedProcess:
    proc = _run(["git", "-C", repo, *args], base, timeout=120)
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"
    return proc


def _git_init(target: Path, base: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    _git(base, target, "init", "-q")
    _git(base, target, "config", "user.email", "smoke@example.invalid")
    _git(base, target, "config", "user.name", "smoke")
    _git(base, target, "commit", "-q", "--allow-empty", "-m", "init")


def _layout(base: Path) -> Path:
    (base / "home" / ".config" / "hos").mkdir(parents=True)
    (base / "home" / ".local" / "state" / "hos").mkdir(parents=True)
    (base / "home" / ".config" / "hos" / "projects.conf").write_text(
        f"smoke_config_dir={base / 'home' / '.config' / 'hos'}\n"
        f"smoke_worker_root={base / 'proj' / 'Worker'}\n",
        encoding="utf-8",
    )
    (base / "inherited-tmp").mkdir(mode=0o700)
    return base / "proj" / "Worker"


def _install(installer: Path, target: Path, base: Path) -> subprocess.CompletedProcess:
    return _run(
        ["bash", installer, "--local", target, "--no-pack", "--skip-clis", "--no-pr"],
        base,
        timeout=300,
    )


def _lstat_tuple(path: Path):
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return (
        stat.S_ISLNK(info.st_mode),
        stat.S_ISDIR(info.st_mode),
        info.st_mode & 0o777,
        info.st_uid,
        info.st_dev,
        info.st_ino,
    )


def _snapshot(target: Path, base: Path) -> dict:
    cfg = target / "scripts" / "framework" / "config.sh"
    lines = []
    if cfg.is_file():
        lines = [
            ln for ln in cfg.read_text(encoding="utf-8").splitlines() if _TMP_ROOT_LINE_RE.match(ln)
        ]
    role_dirs = {r: _lstat_tuple(expected_role_dir(target, r)) for r in ROLES.values()}
    marker_exists = {
        r: (expected_role_dir(target, r) / ".hos-tmp-root").exists() for r in ROLES.values()
    }
    reg_path = base / "home" / ".local/state/hos/tmp-roots.json"
    registry = None
    reg_mode = None
    if reg_path.is_file():
        registry = json.loads(reg_path.read_text(encoding="utf-8"))
        reg_mode = reg_path.stat().st_mode & 0o777
    return {
        "config_tmp_root_lines": lines,
        "role_dirs": role_dirs,
        "marker_exists": marker_exists,
        "registry": registry,
        "registry_mode": reg_mode,
        "realpath_target": os.path.realpath(target),
        "target": str(target),
    }


@dataclass(frozen=True)
class CronResult:
    rc: int
    out: str
    err: str
    result: dict = field(default_factory=dict)


def _run_cron_block(target: Path, base: Path, role: str) -> CronResult:
    lines = (target / "bin" / "hos-cron").read_text(encoding="utf-8").splitlines(keepends=True)
    starts = [i for i, ln in enumerate(lines) if ln.startswith(CRON_BLOCK_START)]
    ends = [i for i, ln in enumerate(lines) if ln.startswith(CRON_BLOCK_END)]
    drift = "launcher drift: bin/hos-cron temp-root anchors changed — update TD-2137-S1 §3.1"
    if len(starts) != 1 or len(ends) != 1 or ends[0] <= starts[0]:
        pytest.fail(drift, pytrace=False)
    block = "".join(lines[starts[0] : ends[0]])
    if RESOLVE_CALL not in block:
        pytest.fail(drift, pytrace=False)
    _counter["n"] += 1
    harness = base / f"harness-{role}-{_counter['n']}.sh"
    prelude = (
        "set -euo pipefail\n"
        "_audit() { printf 'AUDIT %s\\n' \"$*\"; }\n"
        'LOG_PREFIX="[smoke-2137]"\n'
        'REPO_ROOT="$1"\n'
        'ROLE="$2"\n'
    )
    epilogue = "".join(
        f"printf 'RESULT {v}=%s\\n' \"${{{v}:-}}\"\n"
        for v in ("TMPDIR", "CLAUDE_CODE_TMPDIR", "HOS_TMP_DIR")
    )
    harness.write_text(prelude + block + epilogue, encoding="utf-8")
    proc = _run(
        ["bash", harness, target, role],
        base,
        timeout=60,
        env_extra={"TMPDIR": str(base / "inherited-tmp")},
    )
    result = {}
    for ln in proc.stdout.splitlines():
        m = re.match(r"^RESULT (\w+)=(.*)$", ln)
        if m:
            result[m.group(1)] = m.group(2)
    return CronResult(proc.returncode, proc.stdout, proc.stderr, result)


def _resolve(target: Path, base: Path, role: str) -> subprocess.CompletedProcess:
    return _run(
        [
            "python3", "-I", target / "bootstrap/lib/hos_tmp_root.py",
            "resolve", "--repo", target, "--role", role, "--create",
        ],
        base,
        timeout=60,
    )  # fmt: skip


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_facts(target: Path) -> dict:
    cron = target / "bin" / "hos-cron"
    return {
        "resolver_sha": _sha256(target / "bootstrap/lib/hos_tmp_root.py"),
        "cron_sha": _sha256(cron),
        "cron_executable": os.access(cron, os.X_OK),
    }


def _first_cycle(target: Path, base: Path) -> dict:
    cron = {r: _run_cron_block(target, base, r) for r in ("worker", "overseer")}
    direct = {r: _resolve(target, base, r) for r in ("human", "local")}
    return {"cron": cron, "direct": direct, "final": _snapshot(target, base)}


def _cycle_fields(target: Path, base: Path, installed_ok: bool) -> dict:
    # A failed install must surface as the installer's own exit and tail, not as a
    # secondary failure from running the launcher against a half-installed tree.
    if not installed_ok:
        return {"cron": None, "direct": None, "final": None}
    return _first_cycle(target, base)


def _with_first_cycle(
    data: dict, target: Path, base: Path, installed_ok: bool, cycle=_cycle_fields
) -> dict:
    # clone_tmp_exists is read after the cycle: the launcher and the resolver are what
    # could wrongly create <clone>/.tmp, so recording it earlier would hide that.
    data.update(cycle(target, base, installed_ok))
    data["clone_tmp_exists"] = (target / ".tmp").exists()
    return data


def _parse_if_installed(agent: Path, installed_ok: bool):
    # A failed upgrade must report the installer's exit and tail, not a parse error.
    return regions.parse(agent.read_bytes()) if installed_ok else None


def _need(rec: "Record", key: str, tail_key: str):
    value = rec.data[key]
    if value is None:
        pytest.fail(
            f"{key!r} unavailable because the install/upgrade failed: {rec.data[tail_key]}",
            pytrace=False,
        )
    return value


@dataclass(frozen=True)
class Record:
    target: Path
    base: Path
    data: dict


def _tail(proc: subprocess.CompletedProcess) -> str:
    return (proc.stdout + proc.stderr)[-1500:]


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #


def _guarded(tmp_path_factory, name, build):
    base = tmp_path_factory.mktemp(name)
    try:
        rec = build(base)
    except BaseException:
        shutil.rmtree(base, ignore_errors=True)
        raise
    try:
        yield rec
    finally:
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture(scope="module")
def fresh_run(tmp_path_factory):
    def build(base: Path) -> Record:
        target = _layout(base)
        _git_init(target, base)
        install = _install(INSTALL_SH, target, base)
        data = {
            "install": install,
            "install_tail": _tail(install),
            "release": (
                (target / ".hos-release").read_text(encoding="utf-8").strip()
                if (target / ".hos-release").is_file()
                else None
            ),
            "facts": _file_facts(target) if install.returncode == 0 else None,
            "after_install": _snapshot(target, base),
        }
        _with_first_cycle(data, target, base, install.returncode == 0)
        return Record(target, base, data)

    yield from _guarded(tmp_path_factory, "fresh", build)


@pytest.fixture(scope="module")
def upgrade_run(tmp_path_factory):
    def build(base: Path) -> Record:
        probe = subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/tags/{V060_TAG}^{{commit}}",
            ],
            capture_output=True,
            text=True,
        )
        if probe.returncode != 0 or probe.stdout.strip() != V060_COMMIT:
            pytest.fail(
                f"{V060_TAG} tag absent or moved in {ROOT} (shallow clone? run: git fetch --tags)"
                " — the release smoke gate cannot run without it",
                pytrace=False,
            )
        target = _layout(base)
        src = base / "src-v060"
        src.mkdir()
        archive = subprocess.Popen(
            ["git", "-C", str(ROOT), "archive", "--format=tar", V060_TAG],
            stdout=subprocess.PIPE,
        )
        untar = subprocess.run(
            ["tar", "-x", "-C", str(src)], stdin=archive.stdout, capture_output=True
        )
        assert archive.stdout is not None
        archive.stdout.close()
        archive_rc = archive.wait()
        assert archive_rc == 0 and untar.returncode == 0, f"v0.6.0 extract failed: {untar.stderr!r}"
        _git_init(src, base)
        _git(base, src, "add", "-A")
        _git(base, src, "commit", "-q", "-m", V060_TAG)

        _git_init(target, base)
        old = _install(src / "bootstrap/hos_install.sh", target, base)
        (target / ".hos-release").write_text(V060_TAG + "\n", encoding="utf-8")

        agent = target / ".claude" / "agents" / f"{PROJECT_AGENT}.md"
        lines = agent.read_text(encoding="utf-8").splitlines(keepends=True)
        s = [i for i, ln in enumerate(lines) if ln.strip() == "<!-- HOS:PROJECT:START -->"]
        e = [i for i, ln in enumerate(lines) if ln.strip() == "<!-- HOS:PROJECT:END -->"]
        if len(s) != 1 or len(e) != 1 or e[0] <= s[0]:
            pytest.fail(
                f"{PROJECT_AGENT}.md PROJECT markers not exactly one pair",
                pytrace=False,
            )
        injected = lines[: s[0] + 1] + [PROJECT_SENTINEL.decode()] + lines[e[0] :]
        agent.write_text("".join(injected), encoding="utf-8")
        before = regions.parse(agent.read_bytes())
        shape = {
            "old_rc": old.returncode,
            "old_tail": _tail(old),
            "resolver_present": (target / "bootstrap/lib/hos_tmp_root.py").exists(),
            "config_tmp_root_lines": _snapshot(target, base)["config_tmp_root_lines"],
        }
        _git(base, target, "add", "-A")
        _git(base, target, "commit", "-q", "-m", "consumer edits")
        shutil.rmtree(src)

        new = _install(INSTALL_SH, target, base)
        after_install = _snapshot(target, base)
        after = _parse_if_installed(agent, new.returncode == 0)
        source = regions.parse((ROOT / ".claude/agents" / f"{PROJECT_AGENT}.md").read_bytes())
        data = {
            "shape": shape,
            "new": new,
            "new_tail": _tail(new),
            "release": (
                (target / ".hos-release").read_text(encoding="utf-8").strip()
                if (target / ".hos-release").is_file()
                else None
            ),
            "project_before": _region_body(before, "PROJECT"),
            "project_after": None if after is None else _region_body(after, "PROJECT"),
            "core_v060_sha": _region_sha(before, "CORE"),
            "core_after_sha": None if after is None else _region_sha(after, "CORE"),
            "core_source_sha": _region_sha(source, "CORE"),
            "facts": _file_facts(target) if new.returncode == 0 else None,
            "after_install": after_install,
        }
        data.update(_cycle_fields(target, base, new.returncode == 0))
        return Record(target, base, data)

    yield from _guarded(tmp_path_factory, "upgrade", build)


@pytest.fixture(scope="module")
def negative_run(tmp_path_factory):
    def build(base: Path) -> Record:
        target = _layout(base)
        tmp_root = base / "proj" / ".tmp"
        tmp_root.mkdir(parents=True, mode=0o700)
        worker = tmp_root / "Worker"
        worker.mkdir()
        worker.chmod(0o755)
        notes = worker / "notes.txt"
        notes_text = "consumer notes, not HOS temp\n"
        notes.write_text(notes_text, encoding="utf-8")
        ino = os.lstat(worker).st_ino
        _git_init(target, base)
        install = _install(INSTALL_SH, target, base)

        def with_notes(snap: dict) -> dict:
            snap["notes_present"] = notes.is_file()
            snap["notes_text"] = notes.read_text(encoding="utf-8") if notes.is_file() else None
            return snap

        after_install = with_notes(_snapshot(target, base))
        release_exists = (target / ".hos-release").exists()
        refusal = _resolve(target, base, "worker")
        after_refusal = with_notes(_snapshot(target, base))
        cron_blocked = _run_cron_block(target, base, "worker")
        match = _REMEDY_RE.search(refusal.stderr)
        remedy = after_remedy = cron_after = None
        groups = None
        if match:
            groups = match.groups()
            remedy = _run(
                [
                    "python3",
                    groups[0],
                    "mark",
                    "--repo",
                    groups[1],
                    "--role",
                    groups[2],
                    "--reviewed",
                ],
                base,
                timeout=60,
            )
            after_remedy = with_notes(_snapshot(target, base))
            cron_after = _run_cron_block(target, base, "worker")
        data = {
            "install": install,
            "install_text": install.stdout + install.stderr,
            "release_exists": release_exists,
            "worker_ino": ino,
            "notes_text": notes_text,
            "after_install": after_install,
            "refusal": refusal,
            "after_refusal": after_refusal,
            "cron_blocked": cron_blocked,
            "remedy_groups": groups,
            "remedy": remedy,
            "after_remedy": after_remedy,
            "cron_after": cron_after,
        }
        return Record(target, base, data)

    yield from _guarded(tmp_path_factory, "negative", build)


def _region_body(parsed, region_id: str) -> bytes:
    for reg in parsed.regions:
        if reg.id == region_id:
            return reg.body
    raise AssertionError(f"region {region_id} not found in {[r.id for r in parsed.regions]}")


def _region_sha(parsed, region_id: str) -> str:
    return regions.region_sha(_region_body(parsed, region_id))


# --------------------------------------------------------------------------- #
# shared asserts
# --------------------------------------------------------------------------- #


def _assert_role_dir_ok(snap: dict, role_dir: str) -> None:
    info = snap["role_dirs"][role_dir]
    assert info is not None, f"{role_dir} role dir missing"
    is_link, is_dir, mode, uid, _dev, _ino = info
    assert is_dir and not is_link, f"{role_dir} is not a plain directory: {info}"
    assert mode == 0o700, f"{role_dir} mode {oct(mode)}"
    assert uid == os.getuid()
    assert snap["marker_exists"][role_dir], f"{role_dir} has no .hos-tmp-root marker"


def _registry_entries(snap: dict, role_dir: str) -> list:
    reg = snap["registry"]
    if reg is None:
        return []
    return (
        [
            e
            for e in reg["entries"]
            if e.get("repo") == snap["realpath_target"] and e.get("role") == role_dir
        ]
        if reg.get("version") == 1
        else []
    )


def _assert_registry_ok(snap: dict, role_dir: str) -> None:
    assert snap["registry"] is not None, "registry file absent"
    assert snap["registry_mode"] == 0o600, f"registry mode {oct(snap['registry_mode'])}"
    assert snap["registry"]["version"] == 1
    entries = _registry_entries(snap, role_dir)
    assert len(entries) == 1, f"registry entries for {role_dir}: {entries}"
    info = snap["role_dirs"][role_dir]
    assert info is not None
    expected = os.path.realpath(expected_role_dir(Path(snap["target"]), role_dir))
    entry = entries[0]
    assert entry["path"] == expected
    assert (entry["st_dev"], entry["st_ino"]) == (info[4], info[5])


def _assert_cron_clean(rec: Record, cron: CronResult, role: str) -> None:
    expected = str(expected_role_dir(rec.target, ROLES[role]))
    both = cron.out + cron.err
    assert cron.rc == 0, both
    assert "cycle-tmp-root-" not in both, both
    assert "HOS tmp root unusable" not in both, both
    r = cron.result
    assert r.get("TMPDIR") == r.get("CLAUDE_CODE_TMPDIR") == r.get("HOS_TMP_DIR") == expected, both
    assert r["TMPDIR"] != str(rec.base / "inherited-tmp")


def _assert_first_cycle(rec: Record, tail_key: str) -> None:
    final = _need(rec, "final", tail_key)
    cron = _need(rec, "cron", tail_key)
    direct = _need(rec, "direct", tail_key)
    for role in ("worker", "overseer"):
        _assert_cron_clean(rec, cron[role], role)
        _assert_role_dir_ok(final, ROLES[role])
    for role in ("human", "local"):
        proc = direct[role]
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == str(expected_role_dir(rec.target, ROLES[role]))
        assert proc.stderr == ""
        _assert_role_dir_ok(final, ROLES[role])
    for role_dir in ROLES.values():
        _assert_registry_ok(final, role_dir)


def _assert_installed_bytes(rec: Record, tail_key: str) -> None:
    facts = _need(rec, "facts", tail_key)
    assert facts["resolver_sha"] == _sha256(ROOT / "bootstrap/lib/hos_tmp_root.py")
    assert facts["cron_sha"] == _sha256(ROOT / "bin/hos-cron")
    assert facts["cron_executable"]


# --------------------------------------------------------------------------- #
# live tests
# --------------------------------------------------------------------------- #


@pytest.mark.slow
def test_f1_fresh_install_succeeds(fresh_run):
    d = fresh_run.data
    assert d["install"].returncode == 0, d["install_tail"]
    assert d["release"] == LOCAL_RELEASE


@pytest.mark.slow
def test_f2_fresh_install_bytes_match_source(fresh_run):
    _assert_installed_bytes(fresh_run, "install_tail")


@pytest.mark.slow
@pytest.mark.parametrize("role", ["worker", "overseer"])
def test_f3_fresh_cron_block_clean(fresh_run, role):
    cron = _need(fresh_run, "cron", "install_tail")
    _assert_cron_clean(fresh_run, cron[role], role)
    _assert_role_dir_ok(_need(fresh_run, "final", "install_tail"), ROLES[role])


@pytest.mark.slow
@pytest.mark.parametrize("role", ["human", "local"])
def test_f4_fresh_direct_resolve(fresh_run, role):
    proc = _need(fresh_run, "direct", "install_tail")[role]
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == str(expected_role_dir(fresh_run.target, ROLES[role]))
    assert proc.stderr == ""
    _assert_role_dir_ok(_need(fresh_run, "final", "install_tail"), ROLES[role])


@pytest.mark.slow
def test_f5_fresh_registry_ok(fresh_run):
    final = _need(fresh_run, "final", "install_tail")
    for role_dir in ROLES.values():
        _assert_registry_ok(final, role_dir)


@pytest.mark.slow
def test_f6_no_tmp_root_inside_clone(fresh_run):
    assert not fresh_run.data["clone_tmp_exists"]


@pytest.mark.slow
def test_u0_upgrade_fixture_shape(upgrade_run):
    d = upgrade_run.data
    assert d["shape"]["old_rc"] == 0, d["shape"]["old_tail"]
    assert not d["shape"]["resolver_present"]
    assert d["shape"]["config_tmp_root_lines"] == []
    assert (
        d["core_v060_sha"] != d["core_source_sha"]
    ), f"{PROJECT_AGENT} CORE did not change since v0.6.0; pick another PROJECT_AGENT"


@pytest.mark.slow
def test_u1_upgrade_succeeds(upgrade_run):
    d = upgrade_run.data
    assert d["new"].returncode == 0, d["new_tail"]
    assert d["release"] == LOCAL_RELEASE


@pytest.mark.slow
def test_u2_project_region_preserved(upgrade_run):
    d = upgrade_run.data
    project_after = _need(upgrade_run, "project_after", "new_tail")
    assert project_after == d["project_before"]
    assert PROJECT_SENTINEL in project_after


@pytest.mark.slow
def test_u3_core_region_refreshed(upgrade_run):
    d = upgrade_run.data
    assert _need(upgrade_run, "core_after_sha", "new_tail") == d["core_source_sha"]


@pytest.mark.slow
def test_u4_upgrade_bytes_match_source(upgrade_run):
    _assert_installed_bytes(upgrade_run, "new_tail")


@pytest.mark.slow
def test_u5_upgrade_first_cycle(upgrade_run):
    _assert_first_cycle(upgrade_run, "new_tail")


@pytest.mark.slow
def test_n1_install_leaves_foreign_dir(negative_run):
    d = negative_run.data
    info = d["after_install"]["role_dirs"]["Worker"]
    assert info is not None
    is_link, is_dir, mode, _uid, _dev, ino = info
    assert is_dir and not is_link and mode == 0o755 and ino == d["worker_ino"]
    assert d["after_install"]["notes_present"]
    assert d["after_install"]["notes_text"] == d["notes_text"]


@pytest.mark.slow
def test_n2_resolver_refuses_foreign_dir(negative_run):
    d = negative_run.data
    ref = d["refusal"]
    target = negative_run.target
    assert ref.returncode == 3, ref.stderr
    assert ref.stdout == ""
    assert len(ref.stderr.splitlines()) == 1, ref.stderr
    assert ref.stderr.startswith("hos_tmp_root: refusing to adopt or chmod ")
    assert "'notes.txt'" in ref.stderr
    assert d["remedy_groups"] is not None, ref.stderr
    assert d["remedy_groups"] == (
        str(target / "bootstrap/lib/hos_tmp_root.py"),
        str(target),
        "worker",
    )


@pytest.mark.slow
def test_n3_refusal_changes_nothing(negative_run):
    snap = negative_run.data["after_refusal"]
    assert snap["role_dirs"]["Worker"][2] == 0o755
    assert snap["notes_present"]
    assert _registry_entries(snap, "Worker") == []


@pytest.mark.slow
def test_n4_cron_block_is_loud_and_does_not_export(negative_run):
    d = negative_run.data
    cron = d["cron_blocked"]
    audit = [
        ln
        for ln in cron.out.splitlines()
        if (
            ln.startswith("AUDIT cycle-tmp-root-fallback ")
            or ln.startswith("AUDIT cycle-tmp-root-refused ")
        )
        and "--reviewed" in ln
    ]
    assert audit, cron.out
    assert cron.result.get("TMPDIR") != str(expected_role_dir(negative_run.target, "Worker"))
    # The fallback is loud and leaves the inherited temp location untouched: no variable
    # is exported on failure (an exported wrong dir would still differ from the role dir).
    both = cron.out + cron.err
    # Fallback-only: a launcher that refuses instead (#2100 S2) may exit before the epilogue.
    if any(ln.startswith("AUDIT cycle-tmp-root-fallback ") for ln in cron.out.splitlines()):
        assert "WARN: HOS tmp root unusable (" in both and "TMPDIR left as-is" in both, both
    # Whichever audit name the launcher uses, a refusal must not export any temp variable.
    # If the block exited before the epilogue there is no result and nothing was exported.
    if cron.result:
        assert cron.result.get("TMPDIR") == str(negative_run.base / "inherited-tmp"), both
        assert cron.result.get("CLAUDE_CODE_TMPDIR") == "", both
        assert cron.result.get("HOS_TMP_DIR") == "", both


@pytest.mark.slow
def test_n5_printed_remedy_works(negative_run):
    d = negative_run.data
    assert d["remedy"] is not None
    assert d["remedy"].returncode == 0, d["remedy"].stderr
    assert d["remedy"].stdout.strip() == str(expected_role_dir(negative_run.target, "Worker"))
    snap = d["after_remedy"]
    assert snap["role_dirs"]["Worker"][2] == 0o700
    assert snap["notes_present"]
    _assert_registry_ok(snap, "Worker")
    _assert_cron_clean(negative_run, d["cron_after"], "worker")


# --------------------------------------------------------------------------- #
# strict expected failures: #2100 S4a
# --------------------------------------------------------------------------- #


def _assert_s4a_install_state(snap: dict) -> None:
    lines = snap["config_tmp_root_lines"]
    assert len(lines) == 1, lines
    value = lines[0].split("=", 1)[1].strip().strip("\"'")
    assert value == "../.tmp", lines
    for role_dir, info in snap["role_dirs"].items():
        assert info is not None, f"{role_dir} not created by install"
        assert not info[0] and info[1] and info[2] == 0o700, f"{role_dir}: {info}"
    for role_dir in ROLES.values():
        assert _registry_entries(snap, role_dir), f"{role_dir} not registered by install"


@pytest.mark.slow
@S4A_PENDING
def test_x1_fresh_install_registers_role_dirs(fresh_run):
    _assert_s4a_install_state(fresh_run.data["after_install"])


@pytest.mark.slow
@S4A_PENDING
def test_x2_upgrade_registers_role_dirs(upgrade_run):
    _assert_s4a_install_state(upgrade_run.data["after_install"])


@pytest.mark.slow
@S4A_PENDING
def test_x3_dirty_role_dir_fails_install(negative_run):
    d = negative_run.data
    assert d["install"].returncode != 0
    for needle in ("notes.txt", "mark --repo", "--reviewed"):
        assert needle in d["install_text"], needle
    assert not d["release_exists"]


# --------------------------------------------------------------------------- #
# static tests (inner loop)
# --------------------------------------------------------------------------- #


def _cut_text() -> str:
    return (ROOT / "scripts/framework/cut_release.sh").read_text(encoding="utf-8")


def _cut_step(text: str) -> str:
    start = text.index(CUT_STEP_START)
    return text[start : text.index(CUT_STEP_END, start)]


def test_f6_records_clone_tmp_created_during_first_cycle(tmp_path):
    def fake_cycle(target, base, installed_ok):
        (target / ".tmp").mkdir()
        return {"cron": None, "direct": None, "final": None}

    data = _with_first_cycle({}, tmp_path, tmp_path, True, cycle=fake_cycle)
    assert data["clone_tmp_exists"] is True


def test_failed_upgrade_reports_installer_tail():
    rec = Record(Path("."), Path("."), {"project_after": None, "new_tail": "INSTALLER-BOOM"})
    with pytest.raises(pytest.fail.Exception, match="INSTALLER-BOOM"):
        _need(rec, "project_after", "new_tail")


def test_failed_upgrade_skips_parse_of_missing_agent(tmp_path):
    assert _parse_if_installed(tmp_path / "absent.md", False) is None
    with pytest.raises(FileNotFoundError):
        _parse_if_installed(tmp_path / "absent.md", True)


@pytest.mark.parametrize(
    "test_fn", ["test_u2_project_region_preserved", "test_u3_core_region_refreshed"]
)
def test_u2_u3_report_new_tail_when_upgrade_failed(test_fn):
    rec = Record(
        Path("."),
        Path("."),
        {
            "project_after": None,
            "core_after_sha": None,
            "project_before": b"x",
            "core_source_sha": "s",
            "new_tail": "UPGRADE-BOOM",
            "install_tail": "FRESH-INSTALL-TAIL",
        },
    )
    with pytest.raises(pytest.fail.Exception, match="UPGRADE-BOOM") as exc:
        globals()[test_fn](rec)
    assert "FRESH-INSTALL-TAIL" not in str(exc.value)


def test_ts1_cut_release_step_ordering_and_no_bypass():
    text = _cut_text()
    assert text.count(CUT_STEP_START) == 1
    start = text.index(CUT_STEP_START)
    for later in (
        'hdr "3. Validation gate"',
        "if $SKIP_VALIDATION; then",
        'hdr "4. Publish',
    ):
        assert start < text.index(later), later
    assert text.index(CUT_STEP_END) > start
    step = _cut_step(text)
    for token in (
        "SKIP_VALIDATION",
        "HOS_ALLOW_UNVALIDATED",
        "ALLOW_DIRTY",
        "ALLOW_BRANCH",
    ):
        assert token not in step, f"step 2b must not be gated by {token}"


def test_ts2b_step_reads_no_ambient_environment():
    """No env-conditional bypass: step 2b may expand only DRY_RUN, PYBIN and its own locals."""
    step = _cut_step(_cut_text())
    names = set(re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", step))
    assert names <= {"DRY_RUN", "PYBIN", "_smoke_module", "_smoke_rc"}, sorted(names)


_STUB = (
    "#!/usr/bin/env bash\n"
    'printf "%s\\n" "$@" > "$STUB_RECORD"\n'
    'printf "PYTEST_ADDOPTS=%s\\n" "${PYTEST_ADDOPTS-<unset>}" >> "$STUB_RECORD"\n'
    'printf "PYTEST_PLUGINS=%s\\n" "${PYTEST_PLUGINS-<unset>}" >> "$STUB_RECORD"\n'
    'exit "${STUB_RC:-0}"\n'
)
_PRELUDE = (
    "ok() { printf '%s\\n' \"$*\"; }\n"
    "info() { printf '%s\\n' \"$*\"; }\n"
    "warn() { printf '%s\\n' \"$*\"; }\n"
    "err() { printf '%s\\n' \"$*\"; }\n"
    "hdr() { printf '%s\\n' \"$*\"; }\n"
    "set -euo pipefail\n"
    'DRY_RUN="$1"\n'
    'PYBIN="$2"\n'
    'cd "$3"\n'
)


def _run_step(tmp_path: Path, dry: str, rc: int):
    script = tmp_path / "step.sh"
    script.write_text(_PRELUDE + _cut_step(_cut_text()), encoding="utf-8")
    stub = tmp_path / "pybin.sh"
    stub.write_text(_STUB, encoding="utf-8")
    stub.chmod(0o755)
    record = tmp_path / "record.txt"
    env = {
        "PATH": os.environ["PATH"],
        "PYTEST_ADDOPTS": "-m 'not slow'",
        "PYTEST_PLUGINS": "bogus",
        "STUB_RECORD": str(record),
        "STUB_RC": str(rc),
    }
    proc = subprocess.run(
        ["bash", str(script), dry, str(stub), str(tmp_path)],
        capture_output=True,
        text=True,
        env=child_env(env),
        timeout=60,
    )
    return proc, record


def test_ts2_step_behaviour(tmp_path):
    proc, record = _run_step(tmp_path, "false", 0)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "smoke test passed" in proc.stdout
    assert record.read_text(encoding="utf-8").splitlines() == [
        "-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=", "-rfEsxX",
        "tests/framework/test_release_install_smoke.py",
        "PYTEST_ADDOPTS=<unset>",
        "PYTEST_PLUGINS=<unset>",
    ]  # fmt: skip
    record.unlink()

    proc, _ = _run_step(tmp_path, "false", 1)
    assert proc.returncode == 1
    assert "FAILED (exit 1)" in proc.stdout and "does not bypass" in proc.stdout

    proc, _ = _run_step(tmp_path, "false", 5)
    assert proc.returncode == 1

    record.unlink(missing_ok=True)
    proc, record = _run_step(tmp_path, "true", 0)
    assert proc.returncode == 0
    assert "[dry] would run:" in proc.stdout
    assert (
        "-p no:cacheprovider -o addopts= -rfEsxX tests/framework/test_release_install_smoke.py"
        in proc.stdout
    )
    assert "tests/framework/test_release_install_smoke.py" in proc.stdout
    assert not record.exists()


def _step_pytest_flags() -> list[str]:
    """The pytest flags step 2b passes, parsed from the script so the test cannot drift."""
    live = next(
        ln for ln in _cut_step(_cut_text()).splitlines() if ln.lstrip().startswith("env -u")
    )
    after = live.split("-m pytest", 1)[1].split('"$_smoke_module"', 1)[0]
    return shlex.split(after)


def _collect_slow_under_config_addopts(tmp_path: Path, flags: list[str]) -> list[str]:
    ini = tmp_path / "pytest.ini"
    ini.write_text(
        '[pytest]\naddopts = -m "not slow"\nmarkers =\n    slow: slow\n    integration: integration\n',
        encoding="utf-8",
    )
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "PYTEST_ADDOPTS": "-m 'not slow'",
    }
    proc = subprocess.run(
        ["env", "-u", "PYTEST_ADDOPTS", "-u", "PYTEST_PLUGINS",
         sys.executable, "-m", "pytest", *flags, "-c", str(ini), "--rootdir", str(ROOT),
         "--collect-only", "-q", str(THIS_FILE)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=child_env(env),
        cwd=ROOT,
        timeout=120,
    )  # fmt: skip
    assert proc.returncode in (0, 5), proc.stdout + proc.stderr
    return [ln for ln in proc.stdout.splitlines() if "::test_" in ln]


def test_ts7_step_flags_collect_slow_tests_despite_config_addopts(tmp_path):
    """A config-level addopts -m "not slow" must not deselect the install tests (bounce F1)."""
    flags = _step_pytest_flags()
    assert "addopts=" in flags, flags
    src = THIS_FILE.read_text(encoding="utf-8")
    slow_names = re.findall(r"@pytest\.mark\.slow\n(?:@.*\n)*def (test_\w+)", src)
    assert {"test_f1_fresh_install_succeeds", "test_u1_upgrade_succeeds"} <= set(slow_names)

    got = {
        ln.split("::")[1].split("[")[0]
        for ln in _collect_slow_under_config_addopts(tmp_path, flags)
    }
    assert set(slow_names) <= got, sorted(set(slow_names) - got)

    # negative control: without -o addopts= the same config deselects every slow test
    bare = [f for f in flags if f not in ("-o", "addopts=")]
    assert bare != flags
    deselected = {
        ln.split("::")[1].split("[")[0] for ln in _collect_slow_under_config_addopts(tmp_path, bare)
    }
    assert not (set(slow_names) & deselected), sorted(set(slow_names) & deselected)


def test_ts3_module_has_no_skips_and_at_most_one_strict_xfail():
    src = THIS_FILE.read_text(encoding="utf-8")
    for needle in (
        "pytest." + "skip",
        "mark." + "skip",
        "skip" + "if",
        "import" + "orskip",
        "pytest." + "xfail(",
    ):
        assert needle not in src, needle
    marker = "mark." + "xfail"
    # S4A_PENDING is removed when #2100 S4a lands, so zero occurrences is valid.
    assert src.count(marker) <= 1
    if src.count(marker) == 1:
        line = next(ln for ln in src.splitlines() if marker in ln)
        assert line.startswith("S4A_PENDING = "), line
        idx = src.index(line)
        snippet = src[idx : idx + 200]
        assert "strict=True" in snippet and "raises=AssertionError" in snippet


def _cron_lines():
    return (ROOT / "bin/hos-cron").read_text(encoding="utf-8").splitlines()


def test_ts4_cron_anchors_present():
    lines = _cron_lines()
    starts = [i for i, ln in enumerate(lines) if ln.startswith(CRON_BLOCK_START)]
    ends = [i for i, ln in enumerate(lines) if ln.startswith(CRON_BLOCK_END)]
    assert len(starts) == 1 and len(ends) == 1 and starts[0] < ends[0]
    assert RESOLVE_CALL in "\n".join(lines[starts[0] : ends[0]])


def test_ts5_s4a_tripwire():
    resolver = (ROOT / "bootstrap/lib/hos_tmp_root.py").read_text(encoding="utf-8")
    installer = INSTALL_SH.read_text(encoding="utf-8")
    which = None
    if re.search(r"add_parser\(\s*[\"']status[\"']", resolver):
        which = "hos_tmp_root.py has a status subcommand"
    elif "hos_tmp_root" in installer:
        which = "hos_install.sh references hos_tmp_root"
    if which:
        pytest.fail(
            f"#2100 S4a has landed ({which}): remove S4A_PENDING from X-1..X-3 and delete "
            "this tripwire (TD-2137-S1 §5.4)"
        )


def test_ts6_roles_match_resolver():
    mod = load_module_from_path("hos_tmp_root_smoke", ROOT / "bootstrap/lib/hos_tmp_root.py")
    assert ROLES == mod.ROLE_DIRS
