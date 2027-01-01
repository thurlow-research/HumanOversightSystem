"""The other gates stop when the working copy is not what the selector names (#2747, slice S3).

Drives the real gates in scratch git repos, from a copy of scripts/oversight that holds the
file-list gates and a stand-in ensure_venv.sh pointing at the repo's venv. Where only the
changeset matters, the shared library is sourced and called directly.
"""

from __future__ import annotations

import contextlib
import json
import os
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_OVERSIGHT = _REPO / "scripts" / "oversight"
_VENV_BIN = _OVERSIGHT / ".venv" / "bin"
_PY = str(_VENV_BIN / "python3") if (_VENV_BIN / "python3").exists() else sys.executable
_DS = shutil.which("detect-secrets", path=f"{_VENV_BIN}{os.pathsep}{os.environ.get('PATH', '')}")

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("bash") is None, reason="needs Linux"
)
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can read every file")


def _has(*tools: str):
    missing = [t for t in tools if not (_VENV_BIN / t).exists()]
    return pytest.mark.skipif(bool(missing), reason=f"venv lacks {missing}")


_GATES = ("lint_check", "type_check", "security_scan", "bash_check", "portability_check")
_KEPT = _GATES + ("template_refs_check", "mcp_policy", "secret_scan", "check_suspension")
_SH = "#!/usr/bin/env bash\n"
_STAGED_MSG = "cannot check the staged version of:"
_CHECK_MSG = "cannot check: "
_LOOKUP_MSG = "cannot look up: "
_MARKER = "behind_the_link_marker"
# One lint error and one type error, each carrying the marker.
_BAD_PY = f'import os as {_MARKER}\nx: int = "{_MARKER}"\n'
_PARSE = (
    'source "$1"; shift; f=$1; shift; "$f" "$@" || exit "$HOS_CHANGESET_EXIT"; '
    'hos_changeset_summary t; echo "STATUS $HOS_CHANGESET_STATUS"; '
    'for p in ${HOS_CHANGESET_FILES[@]+"${HOS_CHANGESET_FILES[@]}"}; do echo "FILE $p"; done'
)


# ── Harness ──────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def tool(tmp_path_factory):
    base = tmp_path_factory.mktemp("s3tool")
    dest = base / "scripts" / "oversight"
    skip = shutil.ignore_patterns(".venv", "__pycache__", "validators")
    shutil.copytree(_OVERSIGHT, dest, ignore=skip)
    for gate in (dest / "gates").glob("*.sh"):
        if gate.stem not in _KEPT:
            gate.unlink()
    (dest / "ensure_venv.sh").write_text(
        f'VENV_BIN="{_VENV_BIN}"\nOVERSIGHT_PYTHON="{_PY}"\nexport VENV_BIN OVERSIGHT_PYTHON\n'
    )
    yield dest
    shutil.rmtree(base, ignore_errors=True)


def _env(cwd: Path, **extra: str) -> dict[str, str]:
    drop = ("GIT_", "HOS_", "GATE_", "_HCS")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env.pop("OVERSIGHT_PYTHON", None)
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CEILING_DIRECTORIES=str(next((p for p in cwd.parents if p.name == "s"), cwd)),
        GATE_RETRIES="0",
        MYPY_CACHE_DIR=os.devnull,
    )
    env.update(extra)
    return env


def _bash(cwd: Path, cmd: list[str], **extra: str) -> subprocess.CompletedProcess:
    """Run bash with its own TMPDIR, which must be empty afterwards."""
    with tempfile.TemporaryDirectory() as tmp:
        res = subprocess.run(
            ["bash", *cmd],
            cwd=cwd,
            env=_env(cwd, **{"TMPDIR": tmp, **extra}),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
        )
        left = os.listdir(tmp)
    out, err = (x.decode("utf-8", "replace") for x in (res.stdout, res.stderr))
    assert not left, f"temp files left behind: {left}\n{out}{err}"
    return subprocess.CompletedProcess(res.args, res.returncode, out, err)


def _gate(tool: Path, gate: str, cwd: Path, *args: str, **extra: str):
    script = "run_gates.sh" if gate == "run_gates" else f"gates/{gate}.sh"
    return _bash(cwd, [str(tool / script), *args], **extra)


def _parse(tool: Path, cwd: Path, *args: str, fn: str = "hos_changeset_parse", **extra: str):
    lib = str(tool / "lib" / "changeset.sh")
    return _bash(cwd, ["-c", _PARSE, "_", lib, fn, "t", *args], **extra)


def _files(res) -> list[str]:
    return [x[5:] for x in res.stdout.splitlines() if x.startswith("FILE ")]


def _out(res) -> str:
    return f"exit {res.returncode}\n{res.stdout}{res.stderr}"


def _refused(res, message: str, *names: str, code: int = 3) -> None:
    assert res.returncode == code, _out(res)
    assert message in res.stderr, _out(res)
    line = next(x for x in res.stderr.splitlines() if message in x)
    for name in names:
        assert name in line.split(message, 1)[1], _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)
    assert "NOT CHECKED" not in res.stdout, _out(res)


def _refused_staged(res, *names: str) -> None:
    _refused(res, _STAGED_MSG, *names)
    assert "--diff HEAD" in res.stderr, _out(res)


def _refused_lookup(res, *names: str) -> None:
    _refused(res, _LOOKUP_MSG, *names)
    assert "Give search permission" in res.stderr, _out(res)


def _not_checked(res, *names: str) -> None:
    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED" in res.stdout + res.stderr, _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)
    for name in names:
        assert name in res.stdout + res.stderr, _out(res)


def _git(cwd: Path, *args: str, data: bytes | None = None, check: bool = True) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    cmd += ["-c", "protocol.file.allow=always", *args]
    res = subprocess.run(
        cmd, cwd=cwd, env=_env(cwd), check=check, input=data, capture_output=True, timeout=30
    )
    return res.stdout.decode(errors="replace").strip()


def _put(root: Path, name: str, content: str = _SH) -> str:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode())
    return name


def _add(root: Path, name: str, content: str = _SH) -> str:
    _put(root, name, content)
    _git(root, "--literal-pathspecs", "add", "--", name)
    return name


def _link(root: Path, name: str, target: str, add: bool = True) -> str:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).symlink_to(target)
    if add:
        _git(root, "--literal-pathspecs", "add", "--", name)
    return name


def _commit(root: Path, message: str = "c") -> str:
    _git(root, "commit", "-q", "--allow-empty", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _submodule(root: Path, name: str, **files: str) -> str:
    sub = root / name
    sub.mkdir(parents=True)
    _git(sub, "init", "-q")
    for stem, content in (files or {"f": "x\n"}).items():
        _add(sub, f"{stem}.py", content)
    _commit(sub)
    _git(root, "add", name)
    return name


def _new_repo(root: Path, *init: str) -> Path:
    root.mkdir(parents=True)
    _git(root, "init", "-q", *init)
    _add(root, "ok.sh")
    _commit(root, "base")
    return root


def _discard(base: Path) -> None:
    for folder, folders, _ in os.walk(base):
        for name in folders:
            if not os.path.islink(path := os.path.join(folder, name)):
                os.chmod(path, 0o700)
    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def repo(tmp_path: Path):
    yield _new_repo(tmp_path / "s" / "repo")
    _discard(tmp_path / "s")


def _step(tool: Path, root: Path, step: int, sha: str) -> None:
    event = json.dumps({"event": "step-head", "step": step, "head_sha": sha}, separators=(",", ":"))
    script = 'source "$1" && audit_write_event "$2" "$3"'
    lib = str(tool / "lib" / "audit_log.sh")
    res = _bash(root, ["-c", script, "_", lib, event, str(root)])
    assert res.returncode == 0, _out(res)


def _commit_as_step(tool: Path, root: Path) -> tuple[str, ...]:
    """Commit what is staged as step 2 and return the selector for it."""
    _step(tool, root, 1, _git(root, "rev-parse", "HEAD"))
    _step(tool, root, 2, _commit(root))
    return ("--step", "2")


# ── --staged: the comparison cannot be misled ────────────────────────────────


def _changed(root):
    _add(root, "a.sh", _SH + "echo 1\n")
    _put(root, "a.sh", _SH + "echo 2\n")
    return "a.sh"


def _relinked(root):
    _add(root, "t1.sh")
    _add(root, "t2.sh")
    _commit(root)
    _link(root, "l.sh", "t1.sh")
    (root / "l.sh").unlink()
    (root / "l.sh").symlink_to("t2.sh")
    return "l.sh"


def _deleted(root):
    _add(root, "a.sh")
    (root / "a.sh").unlink()
    return "a.sh"


def _flagged(flag):
    def setup(root):
        _add(root, "a.sh", _SH + "echo 1\n")
        _git(root, "update-index", flag, "a.sh")
        _put(root, "a.sh", _SH + "echo 2\n")
        return "a.sh"

    return setup


def _filtered(root):
    _git(root, "config", "filter.x.clean", "sed s/worktree/staged/")
    _put(root, ".git/info/attributes", "a.sh filter=x\n")
    _add(root, "a.sh", _SH + "echo worktree\n")
    return "a.sh"


def _became_link(root):
    _add(root, "t.sh")
    _commit(root)
    _add(root, "a.sh")
    (root / "a.sh").unlink()
    (root / "a.sh").symlink_to("t.sh")
    return "a.sh"


def _parent_linked(root):
    _add(root, "d/a.sh")
    (root / "d").rename(root / "e")
    (root / "d").symlink_to("e")
    return "d/a.sh"


def _converted(root):
    _put(root, ".git/info/attributes", "a.sh eol=crlf\n")
    _add(root, "a.sh")
    _commit(root)
    _add(root, "a.sh", _SH + "echo 1\n")
    (root / "a.sh").unlink()
    _git(root, "checkout-index", "-f", "a.sh")
    assert b"\r\n" in (root / "a.sh").read_bytes()
    return "a.sh"


def _conflict(root):
    _git(root, "checkout", "-q", "-b", "side")
    _add(root, "ok.sh", _SH + "echo side\n")
    _commit(root)
    _git(root, "checkout", "-q", "-")
    _add(root, "ok.sh", _SH + "echo main\n")
    _commit(root)
    _git(root, "merge", "side", check=False)
    return "ok.sh"


_MISLED = {
    "file": _changed,
    "link": _relinked,
    "deleted": _deleted,
    "assume-unchanged": _flagged("--assume-unchanged"),
    "skip-worktree": _flagged("--skip-worktree"),
    "clean-filter": _filtered,
    "file-to-link": _became_link,
    "linked-parent": _parent_linked,
    "eol-crlf": _converted,
    "conflict": _conflict,
}


@pytest.mark.parametrize("case", _MISLED)
@pytest.mark.parametrize("gate", ["run_gates", "bash_check", "portability_check"])
def test_staged_is_refused_when_the_working_copy_differs(tool, repo, gate, case):
    name = _MISLED[case](repo)
    if gate == "portability_check":
        _git(repo, "config", "diff.relative", "true")

    _refused_staged(_gate(tool, gate, repo, "--staged"), name)


@pytest.mark.parametrize("case", _MISLED)
def test_selector_for_the_secret_scan_does_not_compare(tool, repo, case):
    _MISLED[case](repo)

    res = _parse(tool, repo, "--staged", fn="hos_changeset_selector")

    assert res.returncode == 0, _out(res)
    assert _STAGED_MSG not in res.stderr, _out(res)


@pytest.mark.skipif(not _DS, reason="needs detect-secrets")
@pytest.mark.parametrize("case", ["file", "linked-parent"])
def test_secret_scan_alone_still_scans(tool, repo, case):
    _MISLED[case](repo)

    res = _gate(tool, "secret_scan", repo, "--staged")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS: no secrets" in res.stdout, _out(res)


# ── --staged: submodules ─────────────────────────────────────────────────────


def _sub_gone(root):
    shutil.rmtree(root / "d" / "sub")


def _sub_parents_gone(root):
    shutil.rmtree(root / "d")


def _sub_file(root):
    _sub_gone(root)
    _put(root, "d/sub")


def _sub_link(root):
    _sub_gone(root)
    (root / "d" / "sub").symlink_to("..")


def _sub_parent_file(root):
    _sub_parents_gone(root)
    _put(root, "d")


def _sub_parent_link(root):
    (root / "d").rename(root / "e")
    (root / "d").symlink_to("e")


def _sub_parent_loop(root):
    _sub_parents_gone(root)
    (root / "d").symlink_to("d")


def _sub_parent_locked(root):
    (root / "d").chmod(0)


def _sub_not_checked_out(root):
    _sub_gone(root)
    (root / "d" / "sub").mkdir()


@pytest.mark.parametrize(
    "how",
    [
        _sub_file,
        _sub_link,
        _sub_parent_file,
        _sub_parent_link,
        _sub_parent_loop,
        pytest.param(_sub_parent_locked, marks=not_root),
    ],
)
def test_staged_submodule_with_something_in_the_way_is_refused(tool, repo, how):
    _submodule(repo, "d/sub")
    how(repo)

    _refused_staged(_parse(tool, repo, "--staged"), "d/sub")


@pytest.mark.parametrize("how", [None, _sub_gone, _sub_parents_gone, _sub_not_checked_out])
def test_staged_submodule_that_is_absent_or_in_place_is_no_refusal(tool, repo, how):
    _submodule(repo, "d/sub")
    if how:
        how(repo)

    res = _parse(tool, repo, "--staged")

    assert res.returncode == 0, _out(res)
    assert _files(res) == [], _out(res)


# ── --staged: links ──────────────────────────────────────────────────────────


def _linked_repo(root, target="d/a.sh", link="l.sh"):
    _add(root, "d/a.sh")
    _add(root, "a.sh")
    _commit(root)
    return _link(root, link, target)


def _t_changed(root):
    _put(root, "d/a.sh", _SH + "echo 2\n")


def _t_deleted(root):
    (root / "d" / "a.sh").unlink()


def _t_folder(root):
    _t_deleted(root)
    (root / "d" / "a.sh").mkdir()


def _t_pipe(root):
    _t_deleted(root)
    os.mkfifo(root / "d" / "a.sh")


def _t_uncached(root):
    _git(root, "rm", "-q", "--cached", "d/a.sh")


@pytest.mark.parametrize("how", [_t_changed, _t_deleted, _t_folder, _t_pipe, _t_uncached])
def test_staged_link_with_a_differing_target_is_refused(tool, repo, how):
    _linked_repo(repo)
    how(repo)

    _refused_staged(_parse(tool, repo, "--staged"), "l.sh")


def test_staged_file_replaced_by_a_pipe_is_refused_without_waiting(tool, repo):
    _add(repo, "a.sh")
    (repo / "a.sh").unlink()
    os.mkfifo(repo / "a.sh")
    lib = str(tool / "lib" / "changeset.sh")
    # timeout(1) ends the whole process group, so a hang fails here and leaves nothing behind.
    run = ["-c", 'exec timeout 30 bash -c "$@"', "_", _PARSE, "_", lib]

    _refused_staged(_bash(repo, [*run, "hos_changeset_parse", "t", "--staged"]), "a.sh")


@pytest.mark.parametrize("linked", [False, True], ids=["file", "link-target"])
def test_staged_file_grown_huge_is_refused_without_being_held_in_memory(tool, repo, linked):
    if linked:
        _linked_repo(repo)
        name, grown = b"l.sh", repo / "d" / "a.sh"
    else:
        _add(repo, "a.sh")
        name, grown = b"a.sh", repo / "a.sh"
    os.truncate(grown, 3 << 30)  # sparse

    def limit():
        resource.setrlimit(resource.RLIMIT_AS, (1 << 29, 1 << 29))

    res = subprocess.run(
        [sys.executable, "-I", str(tool / "changeset_logic.py"), "staged-differs"],
        cwd=repo,
        env=_env(repo),
        capture_output=True,
        timeout=30,
        preexec_fn=limit,
    )

    assert (res.returncode, res.stdout) == (1, name + b"\0"), res.stderr


def test_staged_link_to_an_untracked_file_is_refused(tool, repo):
    _put(repo, "u.sh")
    _link(repo, "l.sh", "u.sh")

    _refused_staged(_parse(tool, repo, "--staged"), "l.sh")


@pytest.mark.parametrize("how", ["file", "gone"])
def test_staged_link_is_not_shortened_past_a_missing_folder(tool, repo, how):
    _linked_repo(repo, "d/../a.sh")
    shutil.rmtree(repo / "d")
    if how == "file":
        _put(repo, "d")

    _refused_staged(_parse(tool, repo, "--staged"), "l.sh")


def _blob(root: Path, content: str) -> str:
    return _git(root, "hash-object", "-w", "--stdin", data=content.encode())


def test_staged_link_through_a_folder_that_is_a_link_in_the_index(tool, repo):
    _git(repo, "update-index", "--add", "--cacheinfo", f"120000,{_blob(repo, 'e')},d")
    _commit(repo)
    _put(repo, "d/a.sh")
    _link(repo, "l.sh", "d/a.sh")

    _refused_staged(_parse(tool, repo, "--staged"), "l.sh")


def test_staged_link_through_a_folder_that_is_a_link_on_disk(tool, repo):
    _linked_repo(repo)
    (repo / "d").rename(repo / "e")
    (repo / "d").symlink_to("e")

    _refused_staged(_parse(tool, repo, "--staged"), "l.sh")


def test_staged_link_through_a_folder_with_a_conflicted_entry(tool, repo):
    _linked_repo(repo)
    oid = _blob(repo, "x\n")
    info = "".join(f"100644 {oid} {stage}\td\n" for stage in (1, 2))
    _git(repo, "update-index", "--index-info", data=info.encode())

    _refused_staged(_parse(tool, repo, "--staged"), "l.sh")


def _index_link_disk_file(root):
    """`mid` is a link in the index and a file with the same bytes on disk."""
    _git(root, "update-index", "--add", "--cacheinfo", f"120000,{_blob(root, 'a.sh')},mid")
    _commit(root)
    _put(root, "mid", "a.sh")


_BAD_TARGETS = {
    "absolute": lambda r: str(r / "a.sh"),
    # read as a relative path this would be the tracked a.sh
    "absolute-like-tracked": lambda r: "/a.sh",
    "outside": lambda r: (_put(r.parent, "out.sh"), "../out.sh")[1],
    "submodule": lambda r: (_submodule(r, "sub"), "sub/f.py")[1],
    "second-link": lambda r: (_link(r, "mid", "a.sh"), "mid")[1],
    "folder": lambda r: "d",
    "broken": lambda r: "nowhere",
    "slash": lambda r: "a.sh/",
    "slash-dot": lambda r: "a.sh/.",
    "itself": lambda r: "l.sh",
    # `u` is on disk only
    "untracked-dotdot": lambda r: ((r / "u").mkdir(), "u/../a.sh")[1],
    "index-link-disk-file": lambda r: (_index_link_disk_file(r), "mid")[1],
    "above-the-top": lambda r: "../repo/a.sh",
}


@pytest.mark.parametrize("case", _BAD_TARGETS)
def test_staged_link_is_refused_although_index_and_disk_agree(tool, repo, case):
    _add(repo, "d/a.sh")
    _add(repo, "a.sh")
    _commit(repo)
    _link(repo, "l.sh", _BAD_TARGETS[case](repo))

    _refused_staged(_parse(tool, repo, "--staged"), "l.sh")


def test_staged_link_to_a_folder_named_like_a_module_is_refused(tool, repo):
    _add(repo, "d/a.py", "x = 1\n")
    _link(repo, "pkg.py", "d")

    _refused_staged(_parse(tool, repo, "--staged"), "pkg.py")


# ── --staged: no false refusal ───────────────────────────────────────────────


def _ok_link(target, link="l.sh"):
    def setup(root):
        _linked_repo(root, target, link)
        return [link]

    return setup


def _ok_plain(root):
    _add(root, "a.sh")
    return ["a.sh"]


def _ok_touched(root):
    _add(root, "a.sh")
    os.utime(root / "a.sh", (1, 1))
    return ["a.sh"]


def _ok_unstaged_elsewhere(root):
    _add(root, "a.sh")
    _put(root, "ok.sh", _SH + "echo 2\n")
    return ["a.sh"]


def _ok_staged_deletion(root):
    _git(root, "rm", "-q", "ok.sh")
    return []


def _ok_new_crlf(root):
    _put(root, ".git/info/attributes", "a.sh eol=crlf\n")
    _add(root, "a.sh")
    return ["a.sh"]


_FINE = {
    "link": _ok_link("a.sh"),
    "link-from-subfolder": _ok_link("../a.sh", "sub/l.sh"),
    "link-dotdot": _ok_link("d/../a.sh"),
    "link-dot-and-empty": _ok_link("./d//a.sh"),
    "no-later-change": _ok_plain,
    "touched": _ok_touched,
    "unstaged-elsewhere": _ok_unstaged_elsewhere,
    "staged-deletion": _ok_staged_deletion,
    "new-crlf-file": _ok_new_crlf,
}


@pytest.mark.parametrize("case", _FINE)
def test_staged_is_no_refusal_when_nothing_differs(tool, repo, case):
    expected = _FINE[case](repo)

    res = _parse(tool, repo, "--staged")

    assert res.returncode == 0, _out(res)
    assert _files(res) == expected, _out(res)


def test_staged_runner_passes_on_an_unchanged_change(tool, repo):
    _add(repo, "a.sh")

    res = _gate(tool, "run_gates", repo, "--staged")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS: all non-suspended gates passed" in res.stdout, _out(res)


def test_staged_in_a_sha256_repository(tool, tmp_path):
    root = _new_repo(tmp_path / "s" / "repo", "--object-format=sha256")
    _add(root, "a.sh")
    _link(root, "l.sh", "ok.sh")

    res = _parse(tool, root, "--staged")
    assert res.returncode == 0 and _files(res) == ["a.sh", "l.sh"], _out(res)

    _put(root, "a.sh", _SH + "echo 2\n")
    _refused_staged(_parse(tool, root, "--staged"), "a.sh")


def test_option_shaped_name_is_refused_before_the_comparison(tool, repo):
    _add(repo, "-x.sh")
    (repo / "-x.sh").unlink()

    res = _parse(tool, repo, "--staged")

    _refused(res, "begins with '-'")
    assert _STAGED_MSG not in res.stderr, _out(res)


# ── Paths that cannot be looked up ───────────────────────────────────────────


def _locked_committed(tool, root):
    _add(root, "d/a.sh")
    _commit(root)
    _put(root, "d/a.sh", _SH + "echo 2\n")
    return ("--diff", "HEAD")


def _locked_staged_new(tool, root):
    _add(root, "d/a.sh")
    return ("--diff", "HEAD")


def _locked_after_ref(tool, root):
    _add(root, "d/a.sh")
    _commit(root)
    return ("--diff", "HEAD~1")


def _locked_rename(tool, root):
    _add(root, "d/a.sh", _SH + "echo a fairly long and unique line\n")
    _commit(root)
    _add(root, "e/a.sh", _SH + "echo a fairly long and unique line\n")
    return ("--diff", "HEAD")


def _locked_range(tool, root):
    _add(root, "d/a.sh")
    _commit(root)
    return ("--diff", "HEAD~1..HEAD")


def _locked_step(tool, root):
    _add(root, "d/a.sh")
    return _commit_as_step(tool, root)


def _locked_untouched(tool, root):
    _add(root, "d/a.sh")
    _commit(root)
    _add(root, "b.sh")
    return ("--diff", "HEAD")


def _locked_uncached(tool, root):
    _add(root, "d/a.sh")
    _commit(root)
    _git(root, "rm", "-q", "--cached", "d/a.sh")
    return ("--diff", "HEAD")


def _locked_uncached_copy(tool, root):
    args = _locked_uncached(tool, root)
    _add(root, "clean.sh")  # identical, so git would pair the two as a rename
    return args


def _locked_untouched_step(tool, root):
    _add(root, "d/a.sh")
    _commit(root)
    _add(root, "b.sh")
    return _commit_as_step(tool, root)


# These use --diff HEAD, so a clean file staged beside them is in the list too.
_LOCKED_BESIDE = [
    _locked_committed,
    _locked_staged_new,
    _locked_rename,
    _locked_untouched,
    _locked_uncached,
]
_LOCKED = [
    _locked_committed,
    _locked_staged_new,
    _locked_after_ref,
    _locked_rename,
    _locked_range,
    _locked_step,
    _locked_untouched,
    _locked_uncached,
    _locked_uncached_copy,
    _locked_untouched_step,
]


@not_root
@pytest.mark.parametrize(
    "setup,beside",
    [(s, False) for s in _LOCKED] + [(s, True) for s in _LOCKED_BESIDE],
)
def test_folder_without_search_permission_stops_every_run(tool, repo, setup, beside):
    args = setup(tool, repo)
    if beside:  # its own content, so git does not pair it with a removed file
        _add(repo, "clean.sh", _SH + "echo nothing like the other file\n" * 5)
    (repo / "d").chmod(0)

    for gate in ("bash_check", "run_gates", "secret_scan"):
        _refused_lookup(_gate(tool, gate, repo, *args), "d/a.sh")


@not_root
def test_typed_path_in_a_locked_folder(tool, repo):
    _add(repo, "d/a.sh")
    (repo / "d").chmod(0)

    for gate in ("bash_check", "portability_check", "run_gates"):
        _refused_lookup(_gate(tool, gate, repo, "d/a.sh"), "d/a.sh")
    if _DS:
        res = _gate(tool, "secret_scan", repo, "d/a.sh")
        assert res.returncode == 1, _out(res)
        assert "d/a.sh" in res.stdout and "GATE PASS" not in res.stdout, _out(res)


def test_tracked_folder_replaced_by_a_link_to_itself(tool, repo):
    args = _locked_committed(tool, repo)
    shutil.rmtree(repo / "d")
    (repo / "d").symlink_to("d")

    _refused_lookup(_parse(tool, repo, *args), "d/a.sh")


@pytest.mark.parametrize("how", ["file", "broken-link"])
def test_tracked_folder_replaced_counts_its_files_as_deleted(tool, repo, how):
    args = _locked_committed(tool, repo)
    shutil.rmtree(repo / "d")
    if how == "file":
        _put(repo, "d")
    else:
        (repo / "d").symlink_to("nowhere")

    res = _parse(tool, repo, *args)

    assert res.returncode == 0, _out(res)
    assert _files(res) == [] and _LOOKUP_MSG not in res.stderr, _out(res)


def _into_locked(root):
    _put(root, "locked/f")
    _link(root, "l.sh", "locked/f")
    (root / "locked").chmod(0)


@not_root
def test_changed_link_into_a_locked_folder(tool, repo):
    _into_locked(repo)

    _refused_lookup(_gate(tool, "bash_check", repo, "--diff", "HEAD"), "l.sh")
    res = _parse(tool, repo, "--diff", "HEAD", fn="hos_changeset_selector")
    assert res.returncode == 0 and _files(res) == ["l.sh"], _out(res)


@not_root
def test_unchanged_link_into_a_locked_folder_is_not_followed(tool, repo):
    _into_locked(repo)
    _commit(repo)
    _add(repo, "b.sh")

    res = _parse(tool, repo, "--diff", "HEAD")

    assert res.returncode == 0 and _files(res) == ["b.sh"], _out(res)


def _unreachable(root: Path, script: Path, *args: str, data: bytes, **extra: str):
    return subprocess.run(
        [sys.executable, "-I", str(script), "unreachable", *args],
        cwd=root,
        env=_env(root, **extra),
        input=data,
        capture_output=True,
        timeout=30,
    )


@not_root
def test_final_slash_does_not_make_the_lookup_follow_a_link(repo):
    _into_locked(repo)
    script = _OVERSIGHT / "changeset_logic.py"

    res = _unreachable(repo, script, "--no-follow", data=b"l.sh/\0")

    assert (res.returncode, res.stdout) == (0, b""), res.stderr
    assert _unreachable(repo, script, data=b"l.sh/\0").returncode == 1


def test_lookup_of_typed_paths_needs_no_other_file_and_no_git(repo, tmp_path):
    alone = tmp_path / "s" / "alone" / "changeset_logic.py"
    alone.parent.mkdir()
    shutil.copy(_OVERSIGHT / "changeset_logic.py", alone)
    (repo / "loop").symlink_to("loop")

    res = _unreachable(repo, alone, data=b"ok.sh\0gone\0/\0", PATH="/nonexistent")
    assert (res.returncode, res.stdout) == (0, b""), res.stderr
    res = _unreachable(repo, alone, data=b"ok.sh\0loop/x\0", PATH="/nonexistent")
    assert (res.returncode, res.stdout) == (1, b"loop/x\0"), res.stderr


@pytest.mark.parametrize(
    "data,status,out",
    [(b"ok.sh", 2, b""), (b"ok.sh\0x", 2, b""), (b"\0", 1, b"\0")],
    ids=["no-nul", "cut-short", "empty-path"],
)
def test_lookup_of_a_malformed_list(repo, data, status, out):
    res = _unreachable(repo, _OVERSIGHT / "changeset_logic.py", data=data)

    assert (res.returncode, res.stdout) == (status, out), res.stderr


# ── Which --diff arguments ───────────────────────────────────────────────────


def _merged(root: Path) -> None:
    _git(root, "checkout", "-q", "-b", "side")
    _add(root, "side.sh")
    _commit(root, "on-side")
    _git(root, "checkout", "-q", "-")
    _add(root, "main.sh")
    _commit(root, "on-main")
    _git(root, "merge", "-q", "--no-ff", "-m", "merge", "side")


@pytest.mark.parametrize("ref", ["HEAD^!", "HEAD^@"])
def test_diff_of_a_merge_without_a_parent_is_refused(tool, repo, ref):
    _merged(repo)

    for gate in ("run_gates", "bash_check"):
        res = _gate(tool, gate, repo, "--diff", ref)
        assert res.returncode == 3 and "GATE PASS" not in res.stdout, _out(res)
        assert "NOT CHECKED" not in res.stdout and res.stderr.strip(), _out(res)
    # The secret scan checks a merge's diff itself, so the selector lets it through.
    res = _parse(tool, repo, "--diff", ref, fn="hos_changeset_selector")
    assert res.returncode == 0 and "cannot use" not in res.stderr, _out(res)


@pytest.mark.parametrize("clone", [False, True], ids=["first-commit", "depth-1"])
@pytest.mark.parametrize("ref", ["HEAD^!", "HEAD^@"])
def test_diff_of_a_commit_without_a_parent_here_is_refused(tool, repo, ref, clone):
    root = repo
    if clone:
        _add(repo, "a.sh")
        _commit(repo)
        root = repo.parent / "shallow"
        _git(repo.parent, "clone", "-q", "--depth", "1", f"file://{repo}", str(root))

    for gate in ("run_gates", "bash_check"):
        res = _gate(tool, gate, root, "--diff", ref)
        assert res.returncode == 3 and "GATE PASS" not in res.stdout, _out(res)
        assert "NOT CHECKED" not in res.stdout, _out(res)


@pytest.mark.parametrize(
    "ref", ["HEAD", ":/on-side", "HEAD^-", "HEAD^-2", "HEAD~1..HEAD", "HEAD~1...HEAD"]
)
def test_diff_arguments_that_still_work(tool, repo, ref):
    _merged(repo)

    res = _parse(tool, repo, "--diff", ref)

    assert res.returncode == 0, _out(res)


def test_bad_ref_keeps_its_message(tool, repo):
    _refused(_gate(tool, "bash_check", repo, "--diff", "no-such-ref"), "cannot resolve")


def test_option_as_a_diff_argument_writes_nothing(tool, repo):
    res = _gate(tool, "bash_check", repo, "--diff", "--output=x")

    assert res.returncode == 2, _out(res)
    assert not (repo / "x").exists()


# ── Something fails ──────────────────────────────────────────────────────────


def _stub(folder: Path, name: str, body: str) -> str:
    """A PATH with a stand-in for `name`; $real is the program it stands in for."""
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\nreal='{shutil.which(name)}'\n{body}\n")
    (folder / name).chmod(0o755)
    return f"{folder}{os.pathsep}{os.environ['PATH']}"


_ANSWER = (
    'for a in "$@"; do [ "$a" = "$T_CMD" ] && '
    '{ printf "$T_OUT"; exit "$T_RC"; }; done\nexec "$real" "$@"'
)
_BAD_ANSWERS = [(0, "x\\0"), (1, ""), (1, "x"), (0, "x"), (2, ""), (3, ""), (137, "")]


@pytest.mark.parametrize("rc,out", _BAD_ANSWERS)
@pytest.mark.parametrize(
    "cmd,args", [("staged-differs", ("--staged",)), ("unreachable", ("a.sh",))]
)
def test_incomplete_helper_answer_is_exit_3(tool, repo, tmp_path, cmd, args, rc, out):
    _add(repo, "a.sh")
    path = _stub(tmp_path / "s" / "bin", "python3", _ANSWER)

    res = _gate(tool, "bash_check", repo, *args, PATH=path, T_CMD=cmd, T_RC=str(rc), T_OUT=out)

    assert res.returncode == 3, _out(res)
    assert "GATE PASS" not in res.stdout and "NOT CHECKED" not in res.stdout, _out(res)


def test_helper_answer_that_cannot_be_opened_is_exit_3(tool, repo, tmp_path):
    _changed(repo)
    # The stand-in removes the file its answer goes to, then reports success.
    body = (
        'for a in "$@"; do [ "$a" = staged-differs ] && '
        '{ rm -f "$(readlink /proc/$$/fd/1)"; exit 0; }; done\nexec "$real" "$@"'
    )
    path = _stub(tmp_path / "s" / "bin", "python3", body)

    res = _gate(tool, "bash_check", repo, "--staged", PATH=path)

    assert res.returncode == 3, _out(res)
    assert "could not compare the staged version" in res.stderr, _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)


@pytest.mark.parametrize("args", [("--diff", "HEAD"), ("--staged",), ("a.sh",)])
def test_helper_that_cannot_run_is_said_so(tool, repo, tmp_path, args):
    _add(repo, "a.sh")
    path = _stub(tmp_path / "s" / "bin", "python3", "exit 127")

    res = _parse(tool, repo, *args, PATH=path)

    assert res.returncode == 3, _out(res)
    assert "Check that python3 and git run" in res.stderr and "127" in res.stderr, _out(res)
    assert "cannot use" not in res.stderr, _out(res)


@pytest.mark.parametrize("count", [20, 23])
def test_long_list_of_names_is_cut_after_twenty(tool, repo, count):
    names = [f"dir{n:02d}" for n in range(count)]
    for name in names:
        _put(repo, f"{name}/f")

    res = _parse(tool, repo, *names)

    _refused(res, _CHECK_MSG, *names[:20])
    assert ("and 3 more" in res.stderr) == (count == 23), _out(res)
    assert ("more" in res.stderr.split("Each is")[0]) == (count == 23), _out(res)
    assert not any(n in res.stderr for n in names[20:]), _out(res)


@pytest.mark.parametrize(
    "cmd,rc", [("unreachable", 2), ("diff-argument", 1), ("diff-argument", 2), ("diff-argument", 9)]
)
def test_failing_helper_with_diff_is_exit_3(tool, repo, tmp_path, cmd, rc):
    _add(repo, "a.sh")
    path = _stub(tmp_path / "s" / "bin", "python3", _ANSWER)

    res = _gate(
        tool, "bash_check", repo, "--diff", "HEAD", PATH=path, T_CMD=cmd, T_RC=str(rc), T_OUT=""
    )

    assert res.returncode == 3 and "GATE PASS" not in res.stdout, _out(res)
    if cmd == "unreachable":
        assert "could not check whether every path can be looked up" in res.stderr, _out(res)


def test_helpers_run_with_plain_python_not_the_oversight_one(tool, repo, tmp_path):
    _changed(repo)

    stub = tmp_path / "s" / "py"  # through the library: a gate would read "suspended" from it
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)

    res = _parse(tool, repo, "--staged", OVERSIGHT_PYTHON=str(stub))

    _refused_staged(res, "a.sh")


_GIT_FAILS = {
    "first-listing": ('*" --name-only "*', "exit 128", "--diff"),
    "second-listing": ('*" --diff-filter=ACMRT "*', "exit 128", "--diff"),
    "first-cut-short": ('*" --name-only "*', "printf a.sh; exit 0", "--diff"),
    "second-cut-short": ('*" --diff-filter=ACMRT "*', "printf a.sh; exit 0", "--diff"),
    "ls-files-diff": ('*" ls-files -s -z "*', "exit 128", "--diff"),
    "ls-files-staged": ('*" ls-files -s -z "*', "exit 128", "--staged"),
    "ls-files-cut-short": ('*" ls-files -s -z "*', "printf 1; exit 0", "--staged"),
    "diff-raw": ('*" --raw "*', "exit 128", "--staged"),
}


@pytest.mark.parametrize("case", _GIT_FAILS)
def test_failing_git_call_is_exit_3(tool, repo, tmp_path, case):
    pattern, action, selector = _GIT_FAILS[case]
    _add(repo, "a.sh")
    body = f'case " $* " in {pattern}) {action} ;; esac\nexec "$real" "$@"'
    path = _stub(tmp_path / "s" / "bin", "git", body)
    args = (selector, "HEAD") if selector == "--diff" else (selector,)

    res = _gate(tool, "bash_check", repo, *args, PATH=path)

    assert res.returncode == 3, _out(res)
    assert "GATE PASS" not in res.stdout and "NOT CHECKED" not in res.stdout, _out(res)


def test_git_failing_without_a_message_says_so(tool, repo, tmp_path):
    body = 'case " $* " in *" --name-only "*) exit 128 ;; esac\nexec "$real" "$@"'
    path = _stub(tmp_path / "s" / "bin", "git", body)

    res = _parse(tool, repo, "--diff", "HEAD", PATH=path)

    _refused(res, "cannot resolve 'HEAD': ")
    assert "git failed (exit 128). Check that the temporary folder has space." in res.stderr


@pytest.mark.parametrize("answer", ["exit 1", "echo /nonexistent/x; exit 0"])
@pytest.mark.parametrize("args", [("--diff", "HEAD"), ("--staged",), ("a.sh",)])
def test_temporary_file_that_cannot_be_made_or_written_is_exit_3(
    tool, repo, tmp_path, args, answer
):
    """Fail the 1st mktemp, then the 2nd, and so on until a run makes no such call."""
    _add(repo, "a.sh")
    count = tmp_path / "s" / "count"
    body = (
        f'n=$(cat "{count}" 2>/dev/null || echo 0); n=$((n + 1)); echo $n > "{count}"\n'
        f'[ "$n" = "$T_NTH" ] && {{ {answer}; }}\nexec "$real" "$@"'
    )
    path = _stub(tmp_path / "s" / "bin", "mktemp", body)
    for nth in range(1, 10):
        count.unlink(missing_ok=True)
        res = _parse(tool, repo, *args, PATH=path, T_NTH=str(nth))
        if int(count.read_text()) < nth:
            break
        assert res.returncode == 3, f"mktemp {nth}: {_out(res)}"
    assert nth > 1, "the run made no temporary file"


@pytest.mark.parametrize(
    "rc,out",
    [(0, ""), (0, "deleted\\tgone.sh\\n"), (1, ""), (1, "deleted\\tgone.sh\\n")]
    + [(2, ""), (3, ""), (139, "")],
)
def test_failing_classifier_leaves_no_path_unnamed(tool, repo, tmp_path, rc, out):
    _add(repo, "a.sh")
    stub = tmp_path / "s" / "classifier"
    stub.write_text(f"#!/bin/sh\nprintf '{out}'\nexit {rc}\n")
    stub.chmod(0o755)

    res = _parse(tool, repo, "a.sh", "gone.sh", "gone2.sh", OVERSIGHT_PYTHON=str(stub))

    assert res.returncode == 0 and _files(res) == ["a.sh"], _out(res)
    assert "undecidable" in res.stderr, _out(res)
    assert "gone.sh" in res.stderr and "gone2.sh" in res.stderr, _out(res)


@pytest.mark.parametrize("args", [("",), ("ok.sh", "")], ids=["alone", "beside"])
def test_empty_typed_path_is_exit_3(tool, repo, args):
    lib = str(tool / "lib" / "changeset.sh")
    keep = ["-c", _PARSE, "_", lib, "hos_changeset_parse_keep", "refuse-dir", "t", *args]

    for res in (_parse(tool, repo, *args), _bash(repo, keep)):
        assert res.returncode == 3 and _files(res) == [], _out(res)
    res = _gate(tool, "bash_check", repo, *args)
    assert res.returncode == 3 and "GATE PASS" not in res.stdout, _out(res)


# ── One rule for every path that is on disk ──────────────────────────────────


def _make(root: Path, kind: str) -> str:
    """Create something that no gate can check, and return its name."""
    name = "x.py"
    path = root / name
    if kind == "folder":
        _add(root, f"{name}/inner.py", _BAD_PY)
    elif kind in ("unreadable", "unlisted"):
        path.mkdir() if kind == "unlisted" else path.write_text(_BAD_PY)
        path.chmod(0)
    elif kind == "pipe":
        os.mkfifo(path)
    elif kind == "socket":
        with socket.socket(socket.AF_UNIX) as sock, contextlib.chdir(root):
            sock.bind(name)
    elif kind == "link-outside":
        path.symlink_to(root.parent / _put(root.parent, "out.py", _BAD_PY))
    elif kind == "link-untracked":
        path.symlink_to(_put(root, "u.py", _BAD_PY))
    else:  # a folder reached through a linked parent (R2)
        _add(root, "real/sub/f.py", _BAD_PY)
        (root / "lnk").symlink_to("real")
        return "lnk/sub"
    return name


_UNCHECKABLE = [
    "folder",
    pytest.param("unreadable", marks=not_root),
    pytest.param("unlisted", marks=not_root),
    "pipe",
    "socket",
    "link-outside",
    "link-untracked",
    "linked-parent-folder",
]
_STRICT = ["lint_check", "type_check", "security_scan", "template_refs_check", "run_gates"]


@pytest.mark.parametrize("kind", _UNCHECKABLE)
@pytest.mark.parametrize("gate", _STRICT + ["mcp_policy"])
def test_typed_path_that_cannot_be_checked_is_exit_3(tool, repo, gate, kind):
    _put(repo, "manage.py", "")
    name = _make(repo, kind)

    res = _gate(tool, gate, repo, name)

    _refused(res, _CHECK_MSG, name)
    assert "Pass the files themselves." in res.stderr, _out(res)
    assert _MARKER not in res.stdout + res.stderr, _out(res)


def test_every_refused_path_is_named_with_control_characters_replaced(tool, repo):
    _put(repo, "a\tb/f.py")
    _put(repo, "other/f.py")

    res = _gate(tool, "lint_check", repo, "a\tb", "ok.sh", "other")

    _refused(res, _CHECK_MSG, "a?b", "other")
    assert "\t" not in res.stderr, _out(res)


def test_unknown_answer_of_path_kind_is_refused(tool, repo):
    _put(repo, "d/f")
    lib = str(tool / "lib" / "changeset.sh")
    for answer in ("echo surprise", "true"):
        script = f'source "$1"; hos_changeset_path_kind() {{ {answer}; }}; shift; ' + (
            'hos_changeset_parse t d || exit "$HOS_CHANGESET_EXIT"'
        )
        _refused(_bash(repo, ["-c", script, "_", lib]), _CHECK_MSG, "d")


def test_parse_keep_keeps_only_the_listed_kinds_whatever_the_environment(tool, repo):
    _put(repo, "d/f")
    (repo / "empty").mkdir()
    lib = str(tool / "lib" / "changeset.sh")
    keep = ["-c", _PARSE, "_", lib, "hos_changeset_parse_keep", "refuse-dir skip-empty-dir", "t"]

    res = _bash(repo, [*keep, "d", "empty"])
    assert res.returncode == 0 and _files(res) == ["d", "empty"], _out(res)

    kinds = "refuse-dir refuse-unreadable refuse-link skip-empty-dir"
    names = ("_HCS_KEEP", "_HCS_KEEP_KINDS", "HCS_KEEP", "HOS_CHANGESET_KEEP")
    res = _parse(tool, repo, "d", **{n: kinds for n in names})
    _refused(res, _CHECK_MSG, "d")


@pytest.mark.parametrize("spelling", ["pkg.py", "./pkg.py", "pkg.py/", ".//./pkg.py//"])
def test_submodule_is_left_out_in_its_plain_spellings(tool, repo, spelling):
    _submodule(repo, "pkg.py")

    res = _parse(tool, repo, spelling, "ok.sh")

    assert res.returncode == 0 and _files(res) == ["ok.sh"], _out(res)
    assert f"t: left out (submodule): {spelling}" in res.stdout, _out(res)
    assert "not on disk" not in res.stdout, _out(res)


@pytest.mark.parametrize("spelling", ["d/../d/sub", "d//sub", "ABS"])
def test_other_spellings_of_a_submodule_are_refused(tool, repo, spelling):
    _submodule(repo, "d/sub")
    spelling = str(repo / "d" / "sub") if spelling == "ABS" else spelling

    _refused(_parse(tool, repo, spelling), _CHECK_MSG, spelling)


@pytest.mark.parametrize("gate", ["lint_check", "type_check", "run_gates"])
def test_submodule_that_is_not_checked_out_is_left_out_and_named(tool, repo, gate):
    _submodule(repo, "pkg.py")
    shutil.rmtree(repo / "pkg.py")
    (repo / "pkg.py").mkdir()

    res = _gate(tool, gate, repo, "pkg.py")

    assert res.returncode == 0 and "left out (empty folder): pkg.py" in res.stdout, _out(res)
    assert "NOT CHECKED" in res.stdout or "GATE NOT RUN" in res.stdout, _out(res)


def _select(tool, root: Path, how: str, name: str) -> tuple[str, ...]:
    return {"staged": ("--staged",), "diff": ("--diff", "HEAD"), "typed": (name,)}[how]


@pytest.mark.parametrize("how", ["staged", "diff", "typed"])
@pytest.mark.parametrize("gate", ["run_gates", "lint_check", "type_check", "security_scan"])
def test_submodule_named_like_a_module_is_left_out_and_not_read(tool, repo, gate, how):
    _submodule(repo, "pkg.py", inner=_BAD_PY)

    res = _gate(tool, gate, repo, *_select(tool, repo, how, "pkg.py"))

    assert res.returncode == 0, _out(res)
    assert "left out (submodule): pkg.py" in res.stdout, _out(res)
    assert "NOT CHECKED" in res.stdout or "GATE NOT RUN" in res.stdout, _out(res)
    assert "GATE PASS: all non" not in res.stdout, _out(res)
    assert _MARKER not in res.stdout + res.stderr, _out(res)


@_has("flake8")
@pytest.mark.parametrize("how", ["staged", "diff", "typed"])
def test_error_beside_a_submodule_is_still_reported(tool, repo, how):
    _submodule(repo, "pkg.py", inner=_BAD_PY)
    _add(repo, "beside.py", "import os\n")
    args = _select(tool, repo, how, "pkg.py")
    if how == "typed":
        args += ("beside.py",)

    res = _gate(tool, "lint_check", repo, *args)

    assert res.returncode == 1, _out(res)
    assert "beside.py:1" in res.stdout and _MARKER not in res.stdout, _out(res)


# ── Links, for the lint, type and security gates ─────────────────────────────


def _changeset(tool, root: Path, how: str, *names: str) -> tuple[str, ...]:
    """The selector for names that are staged now."""
    if how == "step":
        return _commit_as_step(tool, root)
    return ("--diff", "HEAD") if how == "diff" else names


def _folder_links(root: Path) -> None:
    _put(root.parent, "out/f.py", _BAD_PY)
    _add(root, "inside/f.py", _BAD_PY)
    _commit(root)
    _link(root, "pkg.py", "../out")
    _link(root, "in.py", "inside")


@pytest.mark.parametrize("how", ["diff", "step", "typed"])
@pytest.mark.parametrize("gate", ["lint_check", "type_check", "security_scan"])
def test_link_to_a_folder_is_left_out_and_nothing_behind_it_is_read(tool, repo, gate, how):
    _folder_links(repo)
    args = _changeset(tool, repo, how, "pkg.py", "in.py")

    res = _gate(tool, gate, repo, *args)

    assert _MARKER not in res.stdout + res.stderr, _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)
    assert "pkg.py" in res.stdout and "in.py" in res.stdout, _out(res)
    if gate == "security_scan" and (_VENV_BIN / "bandit").exists():  # R3
        assert res.returncode == 1 and "bandit scanned 0 of 2" in res.stdout, _out(res)
    elif gate != "security_scan":
        assert "left out (link to a folder): pkg.py" in res.stdout, _out(res)
        _not_checked(res)


def test_runner_leaves_a_link_to_a_folder_out_of_the_security_scan(tool, repo):
    _folder_links(repo)

    res = _gate(tool, "run_gates", repo, "pkg.py", "in.py")

    assert res.returncode == 0 and "GATE NOT RUN" in res.stdout, _out(res)
    assert "run_gates: left out (link to a folder): pkg.py" in res.stdout, _out(res)
    assert _MARKER not in res.stdout + res.stderr, _out(res)


def test_security_scan_names_the_other_folders_it_leaves_out(tool, repo):
    (repo / "hollow").mkdir()
    _put(repo, "d/f")
    (repo / "way").symlink_to("d")

    res = _gate(tool, "security_scan", repo, "hollow", "way/")

    assert res.returncode == 0, _out(res)
    assert "security_scan: left out (empty folder): hollow" in res.stdout, _out(res)
    assert "security_scan: left out (link to a folder): way/" in res.stdout, _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)


@pytest.mark.parametrize("how", ["diff", "step", "typed"])
@pytest.mark.parametrize("gate", ["lint_check", "type_check", "security_scan"])
def test_link_to_a_file_outside_is_exit_3_and_prints_none_of_it(tool, repo, gate, how):
    _put(repo.parent, "out.py", _BAD_PY)
    _link(repo, "pkg.py", "../out.py")

    res = _gate(tool, gate, repo, *_changeset(tool, repo, how, "pkg.py"))

    _refused(res, _CHECK_MSG, "pkg.py")
    assert _MARKER not in res.stdout + res.stderr, _out(res)


@pytest.mark.parametrize("how", ["diff", "step", "typed"])
@pytest.mark.parametrize(
    "gate",
    [
        pytest.param("lint_check", marks=_has("flake8")),
        pytest.param("type_check", marks=_has("mypy")),
        pytest.param("security_scan", marks=_has("bandit")),
    ],
)
def test_link_to_a_tracked_file_is_still_checked(tool, repo, gate, how):
    if gate == "type_check" and how != "typed":
        pytest.skip("mypy is slow; the selectors are covered by the other two gates")
    bad = {"security_scan": "import os\nos.system('x')\nimport hashlib\nhashlib.md5(b'x')\n"}
    _add(repo, "target.py", bad.get(gate, _BAD_PY))
    _commit(repo)
    _link(repo, "pkg.py", "target.py")

    res = _gate(tool, gate, repo, *_changeset(tool, repo, how, "pkg.py"))

    assert res.returncode == 1 and "GATE FAIL" in res.stdout, _out(res)
    assert "pkg.py" in res.stdout and "left out" not in res.stdout, _out(res)


# ── A typed final slash ──────────────────────────────────────────────────────


@pytest.mark.parametrize("clone", [False, True], ids=["full", "shallow"])
@pytest.mark.parametrize("gate", ["lint_check", "bash_check", "run_gates"])
@pytest.mark.parametrize("kind", ["file", "link-inside", "link-outside"])
def test_file_typed_with_a_final_slash_is_exit_3(tool, repo, kind, gate, clone):
    out = _put(repo.parent, "out", _BAD_PY)
    for name in ("x.py", "x.sh"):
        if kind == "file":
            _add(repo, name, _BAD_PY)
        elif kind == "link-inside":
            _add(repo, f"target_{name}", _BAD_PY)
            _link(repo, name, f"target_{name}")
        else:
            _link(repo, name, f"../{out}")
    _commit(repo)
    root = repo
    if clone:
        root = repo.parent / "shallow"
        _git(repo.parent, "clone", "-q", "--depth", "1", f"file://{repo}", str(root))

    res = _gate(tool, gate, root, "x.py/", "x.sh/")

    _refused(res, _CHECK_MSG, "x.py/", "x.sh/")
    assert _MARKER not in res.stdout + res.stderr, _out(res)


# ── Broken links ─────────────────────────────────────────────────────────────


def _broken_message(res, name: str) -> None:
    text = res.stdout + res.stderr
    assert f"broken link, nothing to check behind it, excluded: {name}" in text, _out(res)
    assert "deleted), excluded" not in text, _out(res)
    assert "unshallow" not in text and "truncated" not in text, _out(res)


@pytest.mark.parametrize("target", ["nowhere", "l.sh"], ids=["broken", "itself"])
@pytest.mark.parametrize(
    "how", ["diff-new", "diff-old", "typed", "slash", "shallow", "shallow-slash", "step"]
)
def test_broken_link_is_left_out_as_a_broken_link(tool, repo, tmp_path, how, target):
    _link(repo, "l.sh", target)
    root, args = repo, ("l.sh",)
    if how == "diff-new":  # not in HEAD, so the classifier says undecidable
        args = ("--diff", "HEAD")
    elif how == "step":
        args = _commit_as_step(tool, repo)
    elif how != "typed":
        _commit(repo)
        if how == "diff-old":
            args = ("--diff", "HEAD~1")
        elif how.startswith("shallow"):
            root = repo.parent / "shallow"
            _git(repo.parent, "clone", "-q", "--depth", "1", f"file://{repo}", str(root))
    if how.endswith("slash"):
        args = ("l.sh/",)

    res = _gate(tool, "bash_check", root, *args)

    _broken_message(res, "l.sh/" if how.endswith("slash") else "l.sh")
    _not_checked(res)


def test_broken_link_git_never_knew_is_exit_3(tool, repo):
    (repo / "l.sh").symlink_to("nowhere")

    res = _gate(tool, "bash_check", repo, "l.sh")

    assert res.returncode == 3 and "never tracked" in res.stderr, _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)


def test_control_characters_in_a_broken_links_name_are_replaced(tool, repo):
    _link(repo, "a\x1bb.sh", "nowhere")

    res = _gate(tool, "bash_check", repo, "--diff", "HEAD")

    _broken_message(res, "a?b.sh")
    assert "\x1b" not in res.stdout + res.stderr, _out(res)


def test_selector_keeps_a_broken_link(tool, repo):
    _link(repo, "l.sh", "nowhere")

    res = _parse(tool, repo, "--diff", "HEAD", fn="hos_changeset_selector")

    assert res.returncode == 0 and _files(res) == ["l.sh"], _out(res)
    assert "broken link" not in res.stderr, _out(res)


@pytest.mark.skipif(not _DS, reason="needs detect-secrets")
@pytest.mark.parametrize("how", ["diff", "typed"])
def test_secret_scan_reads_the_text_of_a_broken_link(tool, repo, how):
    _link(repo, "l.sh", "AKIA" + "QWERTYUIOPASDFGH")  # built here: no key in this file

    res = _gate(tool, "secret_scan", repo, *_select(tool, repo, how, "l.sh"))

    assert res.returncode == 1 and "potential secrets detected" in res.stdout, _out(res)


# ── Printed paths and arguments carry no control characters ──────────────────

_ESC = "\x1b"


def _typed_unknown(root):
    return (f"no{_ESC}such.sh",)


def _dash_name(root):
    _add(root, f"-a{_ESC}.sh")
    return ("--staged",)


def _bad_ref(root):
    return ("--diff", f"no{_ESC}ref")


def _source_line(root):
    _commit(root, f"mark{_ESC}er")
    return ("--diff", f":/mark{_ESC}er")


@pytest.mark.parametrize(
    "setup,code,shown",
    [
        (_typed_unknown, 3, "not on disk: no?such.sh"),
        (_dash_name, 3, "path '-a?.sh' begins with"),
        (_bad_ref, 3, "cannot resolve 'no?ref'"),
        (_source_line, 0, "from --diff :/mark?er"),
    ],
)
def test_printed_input_is_masked(tool, repo, setup, code, shown):
    res = _parse(tool, repo, *setup(repo))
    assert res.returncode == code, _out(res)
    assert shown in res.stdout + res.stderr, _out(res)
    assert _ESC not in res.stdout + res.stderr, _out(res)


def test_deleted_path_is_masked(tool, repo, tmp_path):
    # git quotes a control character, so the real classifier never answers
    # "deleted" for such a name. A stand-in gives that answer.
    stub = tmp_path / "classifier"
    stub.write_text("#!/bin/sh\nwhile read -r p; do printf 'deleted\\t%s\\n' \"$p\"; done\n")
    stub.chmod(0o755)
    res = _parse(tool, repo, f"gone{_ESC}.sh", OVERSIGHT_PYTHON=str(stub))
    assert res.returncode == 0, _out(res)
    assert "(deleted), excluded: gone?.sh" in res.stderr, _out(res)
    assert _ESC not in res.stdout + res.stderr, _out(res)
