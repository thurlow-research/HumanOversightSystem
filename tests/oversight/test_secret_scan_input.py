"""The secret scan fails, or says NOT CHECKED, on input it did not read (#2747, slice S2).

Drives the real secret_scan.sh and run_gates.sh with real detect-secrets in scratch git
repos. The scripts run from a copy of scripts/oversight that holds only this gate and a
stand-in ensure_venv.sh pointing at the repo's venv.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_OVERSIGHT = _REPO / "scripts" / "oversight"
_VENV_BIN = _OVERSIGHT / ".venv" / "bin"
_DS_PATH = f"{_VENV_BIN}{os.pathsep}{os.environ.get('PATH', '')}"
_DS = shutil.which("detect-secrets", path=_DS_PATH) or ""  # "" skips the module
_PY = str(_VENV_BIN / "python3") if (_VENV_BIN / "python3").exists() else sys.executable

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not _DS, reason="needs Linux and detect-secrets"
)
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can read every file")

# Built at run time so that our own scan does not flag this file.
_AWS = "AKIA" + "Z7QF3MXN5RTPLK2W"
_GITLAB = "glpat-" + "Ab3dEf6hIj9kLm2nOp5q"
_ARTIFACTORY = "AKC" + "p5Xw9Qz2Lm7Rt4Vn8Ys1"
_WORD = "hunter2" + "Zq9xLm4"
_RANDOM = "q8Zr2LmXv7Tn4Kp" + "Wc9Bd3HjF6sYg1Ae5"  # no keyword, no known format
_KEYS = (_AWS, _GITLAB, _ARTIFACTORY, _WORD, _RANDOM)
_KEY_LINE = f'k = "{_AWS}"\n'
_PASSWORD_LINE = f'password = "{_WORD}"\n'  # only the normal pass can find this
_CLEAN = "x = 1\n"
_FOUND = "GATE FAIL: potential secrets detected"
_UNREAD = "could not be read"


# ── Harness ──────────────────────────────────────────────────────────────────


def _copy_tool(dest: Path) -> Path:
    tool = dest / "scripts" / "oversight"
    skip = shutil.ignore_patterns(".venv", "__pycache__", "validators")
    shutil.copytree(_OVERSIGHT, tool, ignore=skip)
    for gate in (tool / "gates").glob("*.sh"):
        if gate.name not in ("secret_scan.sh", "check_suspension.sh"):
            gate.unlink()
    (tool / "ensure_venv.sh").write_text(
        f'VENV_BIN="${{T_VENV_BIN-{Path(_DS).parent}}}"\n'
        f'OVERSIGHT_PYTHON="{_PY}"\n'
        "export VENV_BIN OVERSIGHT_PYTHON\n"
    )
    return tool


@pytest.fixture(scope="module")
def tool(tmp_path_factory):
    return _copy_tool(tmp_path_factory.mktemp("tool"))


def _env(cwd: Path, **extra: str) -> dict[str, str]:
    drop = ("GIT_", "HOS_", "GATE_")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CEILING_DIRECTORIES=str(next((p for p in cwd.parents if p.name == "repo"), cwd).parent),
        GATE_RETRIES="0",
    )
    env.update(extra)
    return env


def _git(cwd: Path, *args: str, data: bytes | None = None, check: bool = True) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
    res = subprocess.run(
        cmd, cwd=cwd, env=_env(cwd), check=check, input=data, capture_output=True, timeout=60
    )
    return res.stdout.decode(errors="replace").strip()


def _put(root: Path, name: str, content: str | bytes) -> str:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return name


def _add(root: Path, name: str, content: str | bytes) -> str:
    _put(root, name, content)
    _git(root, "--literal-pathspecs", "add", "--", name)
    return name


def _commit(root: Path, message: str = "c") -> str:
    _git(root, "commit", "-q", "--allow-empty", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _new_repo(root: Path, *init: str) -> Path:
    root.mkdir(parents=True)
    _git(root, "init", "-q", *init)
    _add(root, "ok.py", _CLEAN)
    _commit(root, "base")
    return root


def _discard(base: Path) -> None:
    """Remove a scratch tree now: the suite has a size budget."""
    for folder, folders, _ in os.walk(base):
        for name in folders:
            if not os.path.islink(path := os.path.join(folder, name)):
                os.chmod(path, 0o700)
    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def repo(tmp_path: Path):
    yield _new_repo(tmp_path / "s" / "repo")
    _discard(tmp_path / "s")


def _run(
    tool: Path, cwd: Path, *args: str, script: str = "gates/secret_scan.sh", preexec=None, **extra
) -> subprocess.CompletedProcess:
    """Run a gate with its own TMPDIR, which must be empty afterwards."""
    with tempfile.TemporaryDirectory() as tmp:
        res = subprocess.run(
            ["bash", str(tool / script), *args],
            cwd=cwd,
            env=_env(cwd, **{"TMPDIR": tmp, **extra}),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=90,
            preexec_fn=preexec,
        )
        left = os.listdir(tmp)
    out, err = (x.decode("utf-8", errors="replace") for x in (res.stdout, res.stderr))
    for key in _KEYS:
        assert key not in out + err, "a planted key was printed"
    assert left == [], f"left in TMPDIR: {left}\n{out}{err}"
    return subprocess.CompletedProcess(res.args, res.returncode, out, err)


def _runner(tool: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return _run(tool, cwd, *args, script="run_gates.sh")


def _out(res: subprocess.CompletedProcess) -> str:
    return res.stdout + res.stderr


def _fails(res: subprocess.CompletedProcess, *named: str) -> None:
    assert res.returncode == 1, _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)
    assert "NOT CHECKED" not in res.stdout, _out(res)
    for name in named:
        assert name in res.stdout, _out(res)


def _passes(res: subprocess.CompletedProcess, count: int | None = None) -> None:
    assert res.returncode == 0, _out(res)
    want = "GATE PASS: no secrets detected" + (f" in {count} input(s)" if count else "")
    assert want in res.stdout, _out(res)


def _not_checked(res: subprocess.CompletedProcess) -> None:
    assert res.returncode == 0, _out(res)
    assert "secret_scan: NOT CHECKED — " in res.stdout, _out(res)
    assert "GATE PASS" not in res.stdout


def _hits(res: subprocess.CompletedProcess, name: str, source: str = "", line: int = 1) -> int:
    """How many findings are reported for this input and line, per detector type."""
    where = name + (f" ({source})" if source else "")
    pattern = rf"^\s*{re.escape(where)}:{line} — (.+)$"
    types = re.findall(pattern, res.stdout, re.MULTILINE)
    assert len(types) == len(set(types)), _out(res)  # a duplicate finding
    return len(types)


def _found(res, name: str, source: str = "", line: int = 1) -> None:
    _fails(res, _FOUND)
    assert _hits(res, name, source, line), f"{name} ({source}):{line}\n{_out(res)}"


def _stub(folder: Path, name: str, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"#!/usr/bin/env bash\n{body}\n")
    path.chmod(0o755)
    return path


def _on_path(folder: Path) -> str:
    return f"{folder}{os.pathsep}{os.environ['PATH']}"


def _git_stub(folder: Path, when: str, then: str) -> str:
    """A PATH on which `git` does `then` if its arguments contain `when`."""
    real = shutil.which("git")
    _stub(folder, "git", f'case " $* " in *" {when} "*) {then} ;; esac\nexec "{real}" "$@"')
    return _on_path(folder)


def _ds_stub(folder: Path, which: str, then: str) -> str:
    """A detect-secrets that does `then` for the pass over `which` (typed, raw or *)."""
    body = f'for last; do :; done\ncase "$last" in {which}) {then} ;; esac\nexec "{_DS}" "$@"'
    return str(_stub(folder, "detect-secrets", body))


def _silencing_ds(folder: Path, which: str) -> str:
    """Real detect-secrets, but the `which` pass reports only its marker."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "detect-secrets"
    path.write_text(
        f"""#!{_PY}
import json, subprocess, sys
res = subprocess.run([{_DS!r}, *sys.argv[1:]], capture_output=True)
out = json.loads(res.stdout)
if sys.argv[-1] == {which!r}:
    out["results"] = {{k: v for k, v in out["results"].items() if k.endswith("marker.txt")}}
print(json.dumps(out))
sys.exit(res.returncode)
"""
    )
    path.chmod(0o755)
    return str(path)


# ── Staged text is not the working copy ──────────────────────────────────────


def _stage_then(root: Path, how: str) -> str:
    """Stage a key, then make the working copy differ. Returns the finding's source."""
    if how == "link-changed":
        (root / how).symlink_to(f"no/{_AWS}")
        _git(root, "add", how)
        (root / how).unlink()
        (root / how).symlink_to("no/plain")
        return "link target in git"
    _add(root, how, _KEY_LINE)
    if how in ("assume-unchanged", "skip-worktree"):
        _git(root, "update-index", f"--{how}", how)
    if how == "deleted":
        (root / how).unlink()
    else:
        _put(root, how, _CLEAN)
    if how == "clean-filter":  # git now reports the clean working copy as unchanged
        _put(root.parent, "staged-text", _KEY_LINE)
        _put(root, ".git/info/attributes", f"{how} filter=hide\n")
        _git(root, "config", "filter.hide.clean", f"cat '{root.parent / 'staged-text'}'")
        assert _git(root, "diff", "--name-only", "--", how) == ""
    return "git object"


_STAGED = ["changed", "link-changed", "assume-unchanged", "skip-worktree", "deleted"]
_STAGED += ["clean-filter"]


@pytest.fixture(scope="module")
def staged_run(tool, tmp_path_factory):
    root = _new_repo(tmp_path_factory.mktemp("staged") / "repo")
    sources = {how: _stage_then(root, how) for how in _STAGED}
    return _run(tool, root, "--staged"), sources


@pytest.mark.parametrize("how", _STAGED)
def test_staged_key_is_found_whatever_the_working_copy_says(staged_run, how):
    res, sources = staged_run

    _found(res, how, sources[how])


@pytest.mark.parametrize("how", _STAGED)
def test_runner_fails_on_a_staged_key(tool, repo, how):
    _stage_then(repo, how)

    res = _runner(tool, repo, "--staged")

    assert res.returncode != 0, _out(res)
    assert "GATE PASS" not in res.stdout, _out(res)


def test_staged_passes_when_only_the_working_copy_has_a_key(tool, repo):
    _add(repo, "a.py", "x = 2\n")
    _put(repo, "a.py", _KEY_LINE)

    _passes(_run(tool, repo, "--staged"), 1)


def test_staged_rename_is_scanned(tool, repo):
    _add(repo, "a.py", _KEY_LINE)
    _commit(repo)
    _git(repo, "mv", "a.py", "b.py")

    _found(_run(tool, repo, "--staged"), "b.py", "git object")


def test_staged_merge_conflict_is_refused(tool, repo):
    _refused(repo, "conflict")

    _fails(_run(tool, repo, "--staged"), "cannot scan bad: merge conflict", _UNREAD)


def test_staged_in_a_sha256_repository(tool, tmp_path):
    root = _new_repo(tmp_path / "s256", "--object-format=sha256")
    _add(root, "a.py", _KEY_LINE)
    _put(root, "a.py", _CLEAN)

    _found(_run(tool, root, "--staged"), "a.py", "git object")


# ── Ranges and --diff <ref> ──────────────────────────────────────────────────


def _step_event(tool: Path, root: Path, step: int, sha: str) -> None:
    script = 'source "$1" && audit_write_event "$2" "$3"'
    event = json.dumps({"event": "step-head", "step": step, "head_sha": sha}, separators=(",", ":"))
    lib = str(tool / "lib" / "audit_log.sh")
    cmd = ["bash", "-c", script, "_", lib, event, str(root)]
    subprocess.run(cmd, env=_env(root), check=True, capture_output=True, timeout=30)


@pytest.mark.parametrize("args", [("HEAD~1...HEAD",), ("HEAD^!",), ("HEAD^-",), ("step",)])
def test_range_reads_the_commit_not_the_working_copy(tool, repo, args):
    base = _git(repo, "rev-parse", "HEAD")
    _add(repo, "a.py", _KEY_LINE)
    head = _commit(repo)
    _put(repo, "a.py", _CLEAN)
    if args == ("step",):
        _step_event(tool, repo, 1, base)
        _step_event(tool, repo, 2, head)

    res = _run(tool, repo, *(("--step", "2") if args == ("step",) else ("--diff", *args)))

    _found(res, "a.py", "git object")


def test_range_ignores_a_key_only_in_the_working_copy(tool, repo):
    _add(repo, "a.py", "x = 2\n")
    _commit(repo)
    _put(repo, "a.py", _KEY_LINE)

    _passes(_run(tool, repo, "--diff", "HEAD~1..HEAD"), 1)


def test_combined_diff_of_a_merge_is_refused(tool, repo):
    _git(repo, "checkout", "-q", "-b", "side")
    _add(repo, "ok.py", _KEY_LINE)
    _commit(repo)
    _git(repo, "checkout", "-q", "-")
    _add(repo, "ok.py", "x = 3\n")
    _commit(repo)
    _git(repo, "merge", "side", check=False)
    _add(repo, "ok.py", _KEY_LINE + "x = 3\n")
    _commit(repo, "merge")

    _fails(_run(tool, repo, "--diff", "HEAD^!"))


def test_parents_of_a_first_commit_are_no_pass(tool, repo):
    _fails(_run(tool, repo, "--diff", "HEAD^@"))


def _merged(root: Path, mine: str, theirs: str) -> None:
    """A clean merge: the first parent adds main.py, the merged side adds side.py."""
    _git(root, "checkout", "-q", "-b", "side")
    _add(root, "side.py", theirs)
    _commit(root)
    _git(root, "checkout", "-q", "-")
    _add(root, "main.py", mine)
    _commit(root)
    _git(root, "merge", "-q", "--no-ff", "-m", "merge", "side")


@pytest.mark.parametrize("ref", ["HEAD^!", "HEAD^@"])
def test_merge_without_a_named_parent_is_refused(tool, repo, ref):
    _merged(repo, _CLEAN, _KEY_LINE)

    _fails(_run(tool, repo, "--diff", ref), "does not name one comparison", "X^1..X")


@pytest.mark.parametrize("clone", [False, True], ids=["first-commit", "depth-1"])
def test_commit_without_a_parent_here_is_refused(tool, repo, clone):
    root = repo
    if clone:
        _add(repo, "a.py", _KEY_LINE)
        _commit(repo)
        root = repo.parent / "shallow"
        _git(repo.parent, "clone", "-q", "--depth", "1", f"file://{repo}", str(root))

    _fails(_run(tool, root, "--diff", "HEAD^!"), "names a commit without a parent")


def test_option_given_as_a_revision_is_refused(tool, repo, tmp_path):
    res = _collect(tool, repo, tmp_path / "out", "--diff=--branches=x")

    assert res.returncode == 2, res.stdout
    assert b"is an option, not a revision" in res.stdout, res.stdout
    assert b"NOT CHECKED" not in res.stdout


def test_second_parent_exclusion_is_accepted(tool, repo):
    _merged(repo, _KEY_LINE, _CLEAN)

    _found(_run(tool, repo, "--diff", "HEAD^-2"), "main.py", "git object")


def test_range_with_two_merge_bases_is_accepted(tool, repo):
    """a and b each merge the other's first commit (criss-cross)."""
    heads = {}
    for branch in ("a", "b"):
        _git(repo, "checkout", "-q", "-b", branch, "HEAD" if branch == "a" else "a~1")
        _add(repo, f"{branch}1.py", _CLEAN)
        heads[branch] = _commit(repo)
    for branch, other in (("a", "b"), ("b", "a")):
        _git(repo, "checkout", "-q", branch)
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge", heads[other])
    _add(repo, "key.py", _KEY_LINE)
    _commit(repo)
    assert len(_git(repo, "merge-base", "--all", "a", "b").split()) == 2

    _found(_run(tool, repo, "--diff", "a...b"), "key.py", "git object")


@pytest.mark.parametrize("ref", ["HEAD", ":/base", "HEAD^@"])
def test_diff_ref_reads_the_working_copy(tool, repo, ref):
    _add(repo, "ok.py", "x = 2\n")
    _commit(repo, "second")
    _put(repo, "ok.py", _KEY_LINE)

    _found(_run(tool, repo, "--diff", ref), "ok.py")


@pytest.mark.parametrize("how", ["assume-unchanged", "cleaned", "deleted"])
def test_diff_ref_reads_the_staged_change(tool, repo, how):
    _add(repo, "ok.py", _KEY_LINE)
    if how == "assume-unchanged":
        _git(repo, "update-index", "--assume-unchanged", "ok.py")
    if how == "deleted":
        (repo / "ok.py").unlink()
    else:
        _put(repo, "ok.py", _CLEAN)

    _found(_run(tool, repo, "--diff", "HEAD"), "ok.py", "git object")


# ── Path forms, explicit paths, outside git ──────────────────────────────────


def _encoded_repo(root: Path) -> None:
    """d/a.txt: UTF-32 on disk, which no pass can read; UTF-8 in the index."""
    _put(root, ".git/info/attributes", "*.txt working-tree-encoding=UTF-32\n")
    _add(root, "d/a.txt", _KEY_LINE.encode("utf-32"))


@pytest.mark.parametrize(
    "path, sub",
    [("./d/a.txt", ""), ("d/../d/a.txt", ""), ("$TOP/d/a.txt", ""), ("a.txt", "d")],
    ids=["dot", "dotdot", "absolute", "subfolder"],
)
def test_every_path_form_reads_the_index_entry(tool, repo, path, sub):
    _encoded_repo(repo)

    res = _run(tool, repo / sub, path.replace("$TOP", str(repo)))

    _found(res, "d/a.txt", "git object")


def test_working_tree_encoding_with_staged(tool, repo):
    _encoded_repo(repo)

    _found(_run(tool, repo, "--staged"), "d/a.txt", "git object")


@pytest.mark.parametrize("parent", ["gone", "a-link", "a-file"])
def test_staged_path_is_read_when_disk_no_longer_shows_it(tool, repo, parent):
    _add(repo, "d/a.py", _KEY_LINE)
    shutil.rmtree(repo / "d")
    if parent == "a-link":
        _put(repo, "other/a.py", _CLEAN)
        (repo / "d").symlink_to("other")
    elif parent == "a-file":
        _put(repo, "d", _CLEAN)

    res = _run(tool, repo, "d/a.py")

    _found(res, "d/a.py", "git object")
    assert "cannot scan" not in res.stdout, _out(res)


def test_path_through_a_linked_folder_reads_the_index_entry(tool, repo):
    _add(repo, "d/a.py", _KEY_LINE)
    _put(repo, "d/a.py", _CLEAN)
    (repo / "alias").symlink_to("d")

    _found(_run(tool, repo, "alias/a.py"), "d/a.py", "git object")


def test_path_neither_on_disk_nor_in_the_index_is_left_out(tool, repo):
    _git(repo, "rm", "-q", "ok.py")

    alone = _run(tool, repo, "ok.py")
    beside = _run(tool, repo, "ok.py", _put(repo, "b.py", _CLEAN))

    _not_checked(alone)
    assert "left out ok.py: neither on disk nor in the index" in alone.stdout
    _passes(beside, 1)
    assert "ok.py" in beside.stdout


def test_outside_a_repository_the_working_copy_is_scanned(tool, tmp_path):
    (tmp_path / "plain").mkdir()
    _put(tmp_path / "plain", "a.py", _KEY_LINE)

    res = _run(tool, tmp_path / "plain", "a.py")

    _found(res, "a.py")
    assert re.search(r"(?i)git repositor|outside (a )?git", res.stdout), _out(res)


@pytest.mark.parametrize("broken", ["empty-dot-git", "git-dir"])
def test_git_that_cannot_open_a_repository_is_a_failure(tool, tmp_path, broken):
    root = tmp_path / "plain"
    root.mkdir()
    _put(root, "a.py", _CLEAN)
    extra = {"GIT_DIR": str(tmp_path / "nowhere")} if broken == "git-dir" else {}
    if broken == "empty-dot-git":
        (root / ".git").mkdir()

    _fails(_run(tool, root, "a.py", **extra))


# ── Encodings and skipped file types ─────────────────────────────────────────


def _le(text: str) -> bytes:
    return text.encode("utf-16-le")


def _be(text: str) -> bytes:
    return text.encode("utf-16-be")


_NUL = "\0"
_LONG = "long-line.py"
_ENCODED: dict[str, tuple[bytes, list[int]]] = {
    "latin1.py": (f'k = "é {_AWS}"\n'.encode("latin-1"), [1]),
    "utf16le.py": (b"\xff\xfe" + _le(_KEY_LINE), [1]),
    "utf16be.py": (b"\xfe\xff" + _be(_KEY_LINE), [1]),
    "nul-inside.py": (f'k = "{_AWS[:8]}\0{_AWS[8:]}"\n'.encode(), [1]),
    "cr.py": (f"a = 1\rb = 2\r{_KEY_LINE}".encode(), [3]),
    _LONG: (b"a = 1 " * 900_000 + _KEY_LINE.encode(), [1]),
    "between-le.py": (_le(f"ab{_NUL}{_GITLAB}{_NUL}cd\n"), [1]),
    "between-be.py": (_be(f"ab{_NUL}{_GITLAB}{_NUL}cd\n"), [1]),
    "both.py": (f"a\0{_GITLAB}\0b\n".encode() + _le(f"{_AWS}\n"), [1, 2]),
}
for _label, _mark in (("nul", b"\0"), ("control", b"\x01"), ("accent", "é".encode("latin-1"))):
    for _kind, _key in (("gitlab", _GITLAB), ("artifactory", _ARTIFACTORY)):
        _ENCODED[f"{_label}-{_kind}.py"] = (b"k " + _mark + _key.encode() + b"\n", [1])
        _ENCODED[f"{_label}-after-{_kind}.py"] = (b"k " + _key.encode() + _mark + b"\n", [1])


@pytest.fixture(scope="module")
def encoded_runs(tool, tmp_path_factory):
    """One run with both passes, and one with each pass alone."""
    base = tmp_path_factory.mktemp("encoded")
    root = _new_repo(base / "repo")
    for name, (content, _) in _ENCODED.items():
        _put(root, name, content)
    runs = {"both": _run(tool, root, *_ENCODED)}
    short = [n for n in _ENCODED if n != _LONG]  # seconds per pass: once is enough
    for alone, silenced in (("typed", "raw"), ("raw", "typed")):
        ds = _silencing_ds(base / silenced, silenced)
        runs[alone] = _run(tool, root, *short, HOS_DETECT_SECRETS_BIN=ds)
    _discard(root)
    return runs


@pytest.mark.parametrize(
    "name, alone",
    [(n, a) for n in _ENCODED for a in ("both", "typed", "raw") if a == "both" or n != _LONG],
)
def test_encoded_key_is_found(encoded_runs, name, alone):
    for line in _ENCODED[name][1]:
        _found(encoded_runs[alone], name, line=line)


_SKIPPED = {
    "a.svg": _KEY_LINE,
    "a.lock": _KEY_LINE,
    "package-lock.json": _KEY_LINE,
    "a.bin": _KEY_LINE,
    "swagger-a.py": _KEY_LINE,
    "a.ini": f"[s]\n; {_AWS}\n",
    "a.yaml": f"a: 1\n# {_AWS}\n",
    "in-call.py": f'k = get("{_AWS}")\n',  # the normal pass drops a call's argument
}


@pytest.fixture(scope="module")
def skipped_run(tool, tmp_path_factory):
    root = _new_repo(tmp_path_factory.mktemp("skipped") / "repo")
    for name, content in _SKIPPED.items():
        _put(root, name, content)
    _put(root, "typed-only.py", _PASSWORD_LINE)
    return _run(tool, root, *_SKIPPED, "typed-only.py")


@pytest.mark.parametrize("name", list(_SKIPPED))
def test_key_in_a_file_the_normal_pass_skips_is_found(skipped_run, name):
    _found(skipped_run, name, line=2 if _SKIPPED[name].count("\n") == 2 else 1)


def test_password_that_only_the_normal_pass_knows_is_found(skipped_run):
    _found(skipped_run, "typed-only.py")


def test_non_ascii_url_password_in_a_skipped_file_is_found(tool, repo):
    password = _WORD[:4] + "é" + _WORD[4:]
    _put(repo, "a.svg", f"<a href='https://user:{password}@example.invalid/'/>\n")

    res = _run(tool, repo, "a.svg")

    _found(res, "a.svg")
    assert password not in _out(res)


def test_lock_file_hashes_are_not_reported(tool, repo):
    digests = {f"p{i}": hashlib.sha512(bytes([i])).hexdigest() for i in range(5)}
    body = {k: {"integrity": f"sha512-{v}", "resolved": v[:40]} for k, v in digests.items()}
    _put(repo, "package-lock.json", json.dumps(body, indent=2))

    _passes(_run(tool, repo, "package-lock.json"), 1)


def _accented() -> list[str]:
    """Passwords with a non-ASCII letter: first, in the middle and last."""
    return ["é" + _WORD, "ü" + _WORD, _WORD[:4] + "é" + _WORD[4:], _WORD + "é"]


# YAML that stops parsing once its non-ASCII bytes are turned into spaces.
_MARKED_YAML = {
    "emoji.yaml": f"\N{GRINNING FACE}: {_RANDOM}\nb: 1\n",
    "bom.yaml": f"\ufeffa: {_RANDOM}\nb: 1\n",
}
# Python would otherwise read the copies as UTF-8 even in the C locale.
_ASCII_LOCALE = {"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}


@pytest.fixture(scope="module")
def accented_run(tool, tmp_path_factory):
    """One run, in a locale that is not UTF-8."""
    root = _new_repo(tmp_path_factory.mktemp("accented") / "repo")
    word = "pass" + "word"
    values = [*_accented(), _WORD]
    notes = ["", "", "", "", "  # contrase\u00f1a"]
    py = [f'{word} = "{v}"{n}\n' for v, n in zip(values, notes)]
    yaml = [f'{word}_{i}: "{v}"{n}\n' for i, (v, n) in enumerate(zip(values, notes))]
    for name, lines in (("a.py", py), ("a.yaml", yaml)):
        _put(root, name, "".join(lines) + f"# é{_GITLAB}\n")
    for name, content in _MARKED_YAML.items():
        _put(root, name, content)
    return _run(tool, root, "a.py", "a.yaml", *_MARKED_YAML, **_ASCII_LOCALE)


@pytest.mark.parametrize(
    "line", [1, 2, 3, 4, 5, 6], ids=["e-first", "u-first", "mid", "end", "neighbour", "key"]
)
@pytest.mark.parametrize("name", ["a.py", "a.yaml"])
def test_non_ascii_text_does_not_hide_a_secret(accented_run, name, line):
    _found(accented_run, name, line=line)


@pytest.mark.parametrize("name", list(_MARKED_YAML))
def test_non_ascii_bytes_do_not_break_yaml_parsing(accented_run, name):
    _found(accented_run, name)


# Split so that our own scan does not skip a line of this file.
_ALLOW = "allow" + "list secret"


@pytest.mark.parametrize(
    "comment", ["# pragma:\0" + _ALLOW, "#\0pragma: " + _ALLOW], ids=["after-colon", "after-hash"]
)
def test_nul_does_not_make_an_allowlist_comment(tool, repo, comment):
    # The plain-text pass finds the AWS key anyway; the password needs the copy as given.
    _put(repo, "a.py", f'k = "{_AWS}"  {comment}\n{_PASSWORD_LINE.rstrip()}  {comment}\n')

    res = _run(tool, repo, "a.py")

    _found(res, "a.py")
    _found(res, "a.py", line=2)
    assert res.stdout.count("a.py:1 — ") == 1, _out(res)


# ── Git settings and git output ──────────────────────────────────────────────


def test_replaced_object_does_not_hide_a_key(tool, repo):
    _add(repo, "a.py", _KEY_LINE)
    key = _git(repo, "rev-parse", ":a.py")
    clean = _git(repo, "hash-object", "-w", "--stdin", data=_CLEAN.encode())
    _git(repo, "replace", key, clean)
    assert _git(repo, "cat-file", "blob", key) == _CLEAN.strip()

    _found(_run(tool, repo, "--staged"), "a.py", "git object")


def test_graft_does_not_hide_a_key(tool, repo):
    base = _git(repo, "rev-parse", "HEAD")
    _add(repo, "a.py", _KEY_LINE)
    keyed = _commit(repo)
    other = _git(repo, "commit-tree", f"{base}^{{tree}}", "-p", base, "-m", "other")
    _put(repo, ".git/info/grafts", f"{other} {keyed}\n")
    assert _git(repo, "diff", "--name-only", f"{other}...{keyed}") == ""

    _found(_run(tool, repo, "--diff", f"{other}...{keyed}"), "a.py", "git object")
    listed = _select(tool, repo, "--diff", f"{other}...{keyed}")
    assert "a.py" in listed.stdout.split(), listed.stderr


def test_file_monitor_does_not_hide_a_key(tool, repo):
    hook = _stub(repo / ".git", "monitor", "printf 'token\\0'")
    _git(repo, "config", "core.fsmonitor", str(hook))
    _git(repo, "status")
    _git(repo, "status")
    _put(repo, "ok.py", _KEY_LINE)
    assert _git(repo, "diff", "--name-only", "HEAD") == "", "the monitor was not believed"

    _found(_run(tool, repo, "--diff", "HEAD"), "ok.py")
    listed = _select(tool, repo, "--diff", "HEAD")
    assert "ok.py" in listed.stdout.split(), listed.stderr


@pytest.mark.parametrize("setting", ["literal-pathspecs", "color"])
def test_git_setting_does_not_hide_a_key(tool, repo, setting):
    _add(repo, "a.py", _KEY_LINE)
    extra = {}
    if setting == "color":
        _git(repo, "config", "color.ui", "always")
    else:
        extra = {"GIT_LITERAL_PATHSPECS": "1"}

    _found(_run(tool, repo, "--staged", **extra), "a.py", "git object")


def _collect(tool: Path, cwd: Path, out: Path, *args: str) -> subprocess.CompletedProcess:
    cmd = [_PY, "-I", str(tool / "gates" / "secret_scan_input.py"), "--out", str(out), *args]
    out.mkdir(exist_ok=True)
    return subprocess.run(cmd, cwd=cwd, env=_env(cwd), capture_output=True, timeout=45)


def test_relative_diffs_still_list_files_outside_the_folder(tool, repo, tmp_path):
    _add(repo, "top.py", _CLEAN)
    _add(repo, "sub/in.py", _CLEAN)
    _git(repo, "config", "diff.relative", "true")

    res = _collect(tool, repo / "sub", tmp_path / "out", "--staged")
    script = (
        'source "$1"; _hcs_git_preconditions() { return 0; }\n'
        "hos_changeset_selector t --staged || exit 9\n"
        "printf '%s\\n' \"${HOS_CHANGESET_FILES[@]}\""
    )
    cmd = ["bash", "-c", script, "_", str(tool / "lib" / "changeset.sh")]
    listed = subprocess.run(
        cmd, cwd=repo / "sub", env=_env(repo), capture_output=True, text=True, timeout=30
    )

    assert res.returncode == 0, res.stderr
    assert "top.py" in (tmp_path / "out" / "names.txt").read_text()
    assert sorted(listed.stdout.split()) == ["sub/in.py", "top.py"], listed.stderr
    assert _run(tool, repo / "sub", "--staged").returncode == 3


# What `git` does instead: {git} is the real call.
_BAD_GIT = {
    "short-header": ("cat-file", "{git} | head -c 30; exit 0"),
    "short-body": ("cat-file", "{git} | head -c 55; exit 0"),
    "failed-after-all": ("cat-file", "{git}; exit 1"),
    "diff-junk": ("--raw", "{git}; printf junk; exit 0"),
    "index-junk": ("ls-files", "{git}; printf 'junk\\0'; exit 0"),
    "index-cut": ("ls-files", "{git} | head -c -3; exit 0"),
}


@pytest.mark.parametrize("broken", ["damaged", *_BAD_GIT])
def test_bad_git_output_is_a_failure(tool, repo, tmp_path, broken):
    _add(repo, "a.py", _CLEAN * 4)  # no key: only the bad output can fail the gate
    extra = {}
    if broken == "damaged":
        sha = _git(repo, "rev-parse", ":a.py")
        path = repo / ".git" / "objects" / sha[:2] / sha[2:]
        path.chmod(0o600)
        path.write_bytes(path.read_bytes()[:12])
    else:
        when, then = _BAD_GIT[broken]
        real = f'"{shutil.which("git")}" "$@"'
        extra = {"PATH": _git_stub(tmp_path / "bin", when, then.replace("{git}", real))}

    _fails(_run(tool, repo, "--staged", **extra))


def test_path_list_cut_short_is_not_collected(tool, repo, tmp_path):
    paths = tmp_path / "list"
    paths.write_bytes(b"ok.py\0ok.py")

    res = _collect(tool, repo, tmp_path / "out", "--paths-from", str(paths))

    assert res.returncode == 2, res.stdout


def test_many_large_objects_do_not_hang_the_collector(tool, repo, tmp_path):
    sha = _git(repo, "hash-object", "-w", "--stdin", data=b"a = 1\n" * 1000)
    info = "".join(f"100644 {sha}\tf{i:04}.py\n" for i in range(1000))
    _git(repo, "update-index", "--index-info", data=info.encode())

    res = _collect(tool, repo, tmp_path / "out", "--staged")
    count = len((tmp_path / "out" / "names.txt").read_text().splitlines())
    _discard(tmp_path / "out")

    assert res.returncode == 0, res.stderr
    assert count == 1000


def test_many_files_with_all(tool, repo):
    names = [f"{'n' * 200}{i:04}.txt" for i in range(700)]
    for name in names:
        (repo / name).write_bytes(b"")
    _put(repo, names[-1], _KEY_LINE)
    for left_out in (".venv", "scripts/oversight/.venv"):
        _put(repo, f"{left_out}/dep.py", _KEY_LINE)

    def _small_argument_limit():  # ARG_MAX is a quarter of the stack limit
        resource.setrlimit(resource.RLIMIT_STACK, (512 * 1024, 512 * 1024))

    with pytest.raises(OSError):  # the list does not fit on one command line
        subprocess.run(["true", *names], preexec_fn=_small_argument_limit, check=False)

    res = _run(tool, repo, "--all", preexec=_small_argument_limit)

    _found(res, names[-1])
    assert ".venv/" not in res.stdout, _out(res)


# ── Links ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", ["explicit", "diff", "staged", "all"])
@pytest.mark.parametrize("kind", ["file", "folder", "broken"])
def test_key_in_a_link_target_is_found(tool, repo, kind, mode):
    target = f"no/{_AWS}" if kind == "broken" else _AWS
    if kind == "file":
        _add(repo, _AWS, _CLEAN)
        _commit(repo)
    elif kind == "folder":
        _add(repo, f"{_AWS}/f", _CLEAN)
        _commit(repo)
    (repo / "lnk").symlink_to(target)
    _git(repo, "add", "lnk")
    args = {"explicit": ["lnk"], "diff": ["--diff", "HEAD"]}.get(mode, [f"--{mode}"])

    res = _run(tool, repo, *args)

    source = "link target in git" if mode == "staged" else "link target"
    _found(res, "lnk", source)


@pytest.mark.parametrize(
    "target, where",
    [
        ("x pragma: allowlist secret", "disk"),
        ("x PRAGMA: allowlist secret", "disk"),
        ("x pragma: allowlist secret", "git"),
        ("x PRAGMA: allowlist secret", "git"),
        ("x pra\0gma: allowlist secret", "git"),
        ("x épragma: allowlist secret", "disk"),
        ("x épragma: allowlist secret", "git"),
    ],
)
def test_link_that_could_switch_off_its_scan_is_refused(tool, repo, target, where):
    if where == "disk":
        (repo / "lnk").symlink_to(f"{_AWS} # {target}")
        res = _run(tool, repo, "lnk")
    else:
        blob = f"{_AWS} # {target}".encode()
        sha = _git(repo, "hash-object", "-w", "--stdin", data=blob)
        _git(repo, "update-index", "--add", "--cacheinfo", f"120000,{sha},lnk")
        res = _run(tool, repo, "--staged")

    _fails(res, "cannot scan lnk: the link target holds 'pragma:'", _UNREAD)


def test_link_text_split_by_a_line_feed_is_found(tool, repo):
    (repo / "lnk").symlink_to("pass" + f'word =\n"{_WORD}"')

    _found(_run(tool, repo, "lnk"), "lnk", "link target")


def test_file_behind_a_linked_folder_outside_the_repository_is_scanned(tool, repo):
    _put(repo.parent, "out/a.py", _KEY_LINE)
    (repo / "d").symlink_to("../out")

    # outside the repository, the path is used as given
    _found(_run(tool, repo, "./d/a.py"), "d/a.py")


def test_link_and_file_with_the_same_bytes_are_both_scanned(tool, repo):
    (repo / "lnk").symlink_to(_AWS)
    _put(repo, "f.py", _AWS)

    res = _run(tool, repo, "lnk", "f.py")

    _found(res, "lnk", "link target")
    _found(res, "f.py")


def test_runner_fails_when_a_link_is_the_only_change(tool, repo):
    (repo / "lnk").symlink_to(f"no/{_AWS}")
    _git(repo, "add", "lnk")
    _commit(repo)

    res = _runner(tool, repo, "--diff", "HEAD~1")

    _fails(res, "lnk")
    assert res.stdout.rstrip().splitlines()[-1].startswith("GATE FAIL"), _out(res)
    assert "GATE NOT RUN" not in res.stdout


# ── Refusals, submodules, names ──────────────────────────────────────────────


def _lose_object(root: Path, name: str) -> None:
    sha = _git(root, "rev-parse", f":{name}")
    (root / ".git" / "objects" / sha[:2] / sha[2:]).unlink()


def _refused(root: Path, kind: str) -> list[str]:
    """Make `bad` something the gate must refuse; returns the arguments that select it."""
    bad = root / "bad"
    if kind == "folder":
        _put(root, "bad/f", _CLEAN)
    elif kind == "conflict":
        sha = _git(root, "hash-object", "-w", "--stdin", data=b"y\n")
        info = f"100644 {sha} 2\tbad\n100644 {sha} 3\tbad\n"
        _git(root, "update-index", "--index-info", data=info.encode())
        _put(root, "bad", _CLEAN)
    elif kind == "unreadable":
        _put(root, "bad", _CLEAN)
        bad.chmod(0)
    elif kind == "pipe":
        os.mkfifo(bad)
    elif kind == "missing-object":
        _add(root, "bad", "y = 1\n")
        _lose_object(root, "bad")
        return ["--staged"]
    return ["bad"]


_REFUSED = ["folder", "conflict", pytest.param("unreadable", marks=not_root), "pipe"]
_REFUSED += ["missing-object"]
_REASON = {
    "folder": "is a directory; pass its files, or use --all",
    "conflict": "merge conflict",
    "unreadable": "cannot be read (Permission denied)",
    "pipe": "not a regular file, so it was not read",
    "missing-object": "is missing",
}


@pytest.mark.parametrize("kind", _REFUSED)
def test_refused_input_fails_and_is_named(tool, repo, kind):
    res = _run(tool, repo, *_refused(repo, kind))

    _fails(res, "cannot scan bad: ", _REASON[kind], _UNREAD)


def test_refused_name_is_printed_without_control_characters(tool, repo):
    os.mkfifo(repo / "p\x1bq")

    res = _run(tool, repo, "p\x1bq")

    _fails(res, "cannot scan p?q: ", _UNREAD)
    assert "\x1b" not in res.stdout


def test_no_scan_and_no_ok_line_when_every_input_is_refused(tool, repo, tmp_path):
    log = tmp_path / "ran"
    ds = _ds_stub(tmp_path / "bin", "*", f'echo ran >> "{log}"')

    res = _run(tool, repo, *_refused(repo, "folder"), HOS_DETECT_SECRETS_BIN=ds)

    _fails(res, "bad", _UNREAD)
    assert not log.exists(), "detect-secrets ran over no input"
    assert not [x for x in res.stdout.splitlines() if x.startswith("OK")], _out(res)


@pytest.mark.parametrize("kind", ["folder", "pipe", "missing-object"])
def test_refusal_and_finding_are_both_reported(tool, repo, kind):
    _add(repo, "a.py", _KEY_LINE)
    args = _refused(repo, kind)

    res = _run(tool, repo, *args, *([] if args == ["--staged"] else ["a.py"]))

    _found(res, "a.py", "git object" if args == ["--staged"] else "")
    _fails(res, "bad", _UNREAD)


@pytest.mark.parametrize("kind", ["empty-folder", "submodule"])
def test_left_out_path_is_named_and_alone_is_not_checked(tool, repo, kind):
    if kind == "submodule":
        _new_repo(repo / "mod")
        _git(repo, "add", "mod")
    else:
        (repo / "mod").mkdir()

    res = _run(tool, repo, "mod")

    _not_checked(res)
    reason = "submodule" if kind == "submodule" else "empty directory"
    assert f"left out mod: {reason}" in res.stdout, _out(res)


def test_moved_submodule_without_its_folder_is_left_out(tool, repo):
    _new_repo(repo / "mod")
    _git(repo, "add", "mod")
    _commit(repo)
    _commit(repo / "mod", "next")
    _git(repo, "add", "mod")
    _discard(repo / "mod")

    res = _run(tool, repo, "--diff", "HEAD")

    _not_checked(res)
    assert "left out mod: submodule" in res.stdout, _out(res)
    assert "cannot scan" not in res.stdout, _out(res)


def test_submodule_does_not_hide_a_key_in_a_non_ascii_name(tool, repo):
    _new_repo(repo / "mod")
    _git(repo, "add", "mod")
    _add(repo, "é.py", _KEY_LINE)

    res = _run(tool, repo, "é.py", "mod")

    _found(res, "é.py")
    assert "mod" in res.stdout


@pytest.mark.parametrize("where", ["staged", "disk"])
@pytest.mark.parametrize("by", ["file", "link"])
def test_what_replaced_a_submodule_is_scanned(tool, repo, by, where):
    _new_repo(repo / "mod")
    _git(repo, "add", "mod")
    _commit(repo)
    _discard(repo / "mod")
    if by == "file":
        _put(repo, "mod", _KEY_LINE)
    else:
        (repo / "mod").symlink_to(f"no/{_AWS}")
    if where == "staged":
        _git(repo, "add", "mod")

    res = _run(tool, repo, "--staged" if where == "staged" else "mod")

    source = "" if by == "file" else "link target"
    if where == "staged":
        source = "git object" if by == "file" else "link target in git"
        source = "" if _hits(res, "mod") else source
    _found(res, "mod", source)


_ODD = {"a\nb.py": "a?b.py", "c\r\x1bd.py": "c??d.py", "\"q'.py": "\"q'.py", "-x.py": "-x.py"}
_ODD |= {"d1/s.py": "d1/s.py", "d2/s.py": "d2/s.py"}


@pytest.fixture(scope="module")
def odd_run(tool, tmp_path_factory):
    root = _new_repo(tmp_path_factory.mktemp("odd") / "repo")
    for name in _ODD:
        _add(root, name, _KEY_LINE)
    return _run(tool, root, "--staged")


@pytest.mark.parametrize("name", list(_ODD))
def test_odd_name_is_reported_safely(odd_run, name):
    _found(odd_run, _ODD[name], "git object")
    assert "\x1b" not in odd_run.stdout and "\r" not in odd_run.stdout


# ── Duplicates ───────────────────────────────────────────────────────────────

# Three lines: two UTF-16 ones ending CR LF, then an ASCII key that both copies show.
_CRLF = _le("one\r\ntwo\r\n") + f"{_AWS}\r\n".encode()


def _two_copies(root: Path) -> None:
    _add(root, "a.py", _KEY_LINE)
    _put(root, "a.py", _KEY_LINE + _CLEAN)
    (root / "lnk").symlink_to(f"no/{_AWS}/1")
    _git(root, "add", "lnk")
    (root / "lnk").unlink()
    (root / "lnk").symlink_to(f"no/{_AWS}/2")
    _put(root, "crlf.py", _CRLF)


def test_each_source_is_reported_once(tool, repo):
    _two_copies(repo)

    res = _run(tool, repo, "a.py", "lnk", "crlf.py")

    for name, source in [("a.py", ""), ("a.py", "git object")]:
        _found(res, name, source)
    _found(res, "lnk", "link target")
    _found(res, "lnk", "link target in git")
    _found(res, "crlf.py", line=3)
    assert len(re.findall(r"crlf\.py:", res.stdout)) == _hits(res, "crlf.py", line=3)


# ── The known-benign rule, and validation stamps ─────────────────────────────

_SUMMARY = "signoffs/validators/step1/summary.json"


def _summary(sha: str) -> str:
    return f'{{\n  "head_sha": "{sha}"\n}}\n'


@pytest.mark.parametrize("path", [_SUMMARY, f"./{_SUMMARY}"])
def test_head_sha_exemption_shows_the_real_path(tool, repo, path):
    _put(repo, _SUMMARY, _summary(_git(repo, "rev-parse", "HEAD")))

    res = _run(tool, repo, path)

    _passes(res, 1)
    assert f"    {_SUMMARY}:2 — " in res.stdout


@pytest.mark.parametrize("exempt", ["index", "disk"])
def test_one_copy_does_not_excuse_the_other(tool, repo, exempt):
    good, other = _summary(_git(repo, "rev-parse", "HEAD")), _summary(
        "0123456789abcdef" * 2 + "0" * 8
    )
    _add(repo, _SUMMARY, good if exempt == "index" else other)
    _put(repo, _SUMMARY, other if exempt == "index" else good)

    res = _run(tool, repo, _SUMMARY)

    _found(res, _SUMMARY, "" if exempt == "index" else "git object", line=2)


@pytest.mark.parametrize("separator", ["\u2028", "\u0085"], ids=["u2028", "u0085"])
def test_line_separator_does_not_move_the_head_sha_exemption(tool, repo, separator):
    sha = _git(repo, "rev-parse", "HEAD")
    secret = "0123456789abcdef" * 2 + "0" * 8
    body = f'{{\n  "note": "a{separator}b",\n  "head_sha": "{sha}",\n  "k": "{secret}"\n}}\n'
    _put(repo, _SUMMARY, body)

    _found(_run(tool, repo, _SUMMARY), _SUMMARY, line=4)


_STAMP = "scripts/framework/validation-stamps/phase1-a.stamp"


@pytest.mark.parametrize("args", [(_STAMP,), (f"./{_STAMP}",), ("$TOP/" + _STAMP,), ("--all",)])
def test_clean_stamp_passes(tool, repo, args):
    _add(repo, _STAMP, f"fingerprint: {hashlib.sha256(b'x').hexdigest()}\n")

    _passes(_run(tool, repo, *[a.replace("$TOP", str(repo)) for a in args]))


def test_stamp_with_a_key_fails(tool, repo):
    _put(repo, _STAMP, _KEY_LINE)

    _found(_run(tool, repo, _STAMP), _STAMP)


@pytest.fixture
def collected(tool, repo, tmp_path):
    """A <dir> as the collector makes it, to hand to `filter --inputs` with made-up results."""
    _put(repo, _SUMMARY, _summary(_git(repo, "rev-parse", "HEAD")))
    out = tmp_path / "out"
    res = _collect(tool, repo, out, "--paths-from", _nul_list(tmp_path, _SUMMARY))
    assert res.returncode == 0, res.stderr

    def _filter(typed: dict, raw: dict, markers: bool = True) -> subprocess.CompletedProcess:
        for name, results in (("typed", typed), ("raw", raw)):
            entry = [{"type": "AWS Access Key", "line_number": 1}]
            marked = {f"{name}/marker.txt": entry} if markers else {}
            (out / f"{name}.json").write_text(json.dumps({"results": {**results, **marked}}))
        cmd = [_PY, "-I", str(tool / "secret_scan_logic.py"), "filter", "--inputs", str(out)]
        return subprocess.run(
            cmd, cwd=repo, env=_env(repo), capture_output=True, text=True, timeout=30
        )

    yield out, _filter


def _nul_list(folder: Path, *names: str) -> str:
    path = folder / "list"
    path.write_bytes(b"".join(os.fsencode(n) + b"\0" for n in names))
    return str(path)


def test_rule_reads_a_raw_copy_without_its_prefix(collected):
    out, run_filter = collected
    (raw_copy,) = [p.name for p in (out / "raw").iterdir() if p.name != "marker.txt"]
    finding = [{"type": "Hex High Entropy String", "line_number": 2}]

    res = run_filter({}, {f"raw/{raw_copy}": finding})

    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize("fault", ["unknown-input", "no-marker"])
def test_results_that_cannot_be_placed_are_a_failure(collected, fault):
    _, run_filter = collected
    finding = [{"type": "AWS Access Key", "line_number": 1}]
    unknown = {"typed/999.json": finding} if fault == "unknown-input" else {}

    res = run_filter(unknown, {}, markers=fault != "no-marker")

    assert res.returncode == 2, res.stdout + res.stderr


# ── The selector, the runner, the gate's exit codes ──────────────────────────


def _select(tool: Path, root: Path, *args: str) -> subprocess.CompletedProcess:
    script = (
        'source "$1"; shift; hos_changeset_selector t "$@" || exit "$HOS_CHANGESET_EXIT"\n'
        'echo "$HOS_CHANGESET_STATUS"; printf "%s\\n" "${HOS_CHANGESET_FILES[@]}"'
    )
    cmd = ["bash", "-c", script, "_", str(tool / "lib" / "changeset.sh"), *args]
    return subprocess.run(cmd, cwd=root, env=_env(root), capture_output=True, text=True, timeout=30)


def test_selector_keeps_what_is_missing_and_broken_links(tool, repo):
    (repo / "broken").symlink_to("nowhere")
    (repo / "ok.py").unlink()

    res = _select(tool, repo, "ok.py", "broken")

    assert res.stdout.split() == ["ok", "ok.py", "broken"], res.stderr
    assert "excluded" not in res.stderr


@pytest.mark.parametrize("args", [("never-known",), ("--diff", "nosuchref")])
def test_selector_refuses_what_git_cannot_resolve(tool, repo, args):
    res = _select(tool, repo, *args)

    assert res.returncode == 3, res.stdout + res.stderr
    assert res.stdout == ""


@pytest.mark.parametrize(
    "args, code",
    [(("--help",), 0), (("--bogus",), 2), (("--diff", "nosuchref"), 3)],
)
def test_deliberate_exits_keep_their_codes(tool, repo, args, code):
    res = _run(tool, repo, *args)

    assert res.returncode == code, _out(res)
    assert "GATE PASS" not in res.stdout


def test_suspended_gate_exits_zero(tool, repo):
    _put(repo, "contract/gate-suspension.md", "SUSPENDED: secrets\nAuthorized by: t\n")

    res = _run(tool, repo, "ok.py")

    assert res.returncode == 0, _out(res)
    assert "GATE SUSPENDED: secrets" in res.stdout


@pytest.mark.parametrize("args", [("--empty-changeset",), ("--diff", "HEAD")])
def test_nothing_to_scan_is_not_checked(tool, repo, args):
    _not_checked(_run(tool, repo, *args))


def test_runner_says_secret_scan_made_its_own_list(tool, repo):
    _git(repo, "rm", "-q", "ok.py")

    res = _runner(tool, repo, "--diff", "HEAD")

    assert res.returncode == 0, _out(res)
    last = res.stdout.rstrip().splitlines()[-1]
    assert last == (
        "GATE NOT RUN: --diff HEAD resolved to 0 scannable files for the other gates; "
        "secret_scan made its own list, see above"
    )
    results = repo / ".claudetmp" / "oversight" / "validators" / "gate-results.json"
    (record,) = json.loads(results.read_text())
    assert record["files_forwarded"] is None and record["outcome"] == "self-resolved", record


# ── Tool failures and time limits ────────────────────────────────────────────


@pytest.mark.parametrize("which", ["typed", "raw"])
@pytest.mark.parametrize(
    "then",
    ["exit 2", "exit 1", "echo '{not json'; exit 0", "echo '{\"results\": {}}'; exit 0"],
    ids=["usage", "crash", "bad-json", "no-marker"],
)
def test_each_pass_can_fail_the_gate(tool, repo, tmp_path, which, then):
    log = tmp_path / "dir"
    ds = _ds_stub(tmp_path / "bin", which, f'pwd > "{log}"; {then}')

    res = _run(tool, repo, "ok.py", HOS_DETECT_SECRETS_BIN=ds)

    _fails(res)
    assert not Path(log.read_text().strip()).exists()


def test_pass_that_times_out_names_the_input(tool, repo, tmp_path):
    ds = _ds_stub(tmp_path / "bin", "raw", "sleep 20")

    res = _run(tool, repo, "ok.py", HOS_DETECT_SECRETS_BIN=ds, GATE_TIMEOUT="2")

    _fails(res, "ok.py", "timed out", "GATE_TIMEOUT")


_LOCALES = subprocess.run(["locale", "-a"], capture_output=True, text=True, check=False).stdout
_UTF8_LOCALE = "en_US.UTF-8" if "en_US.utf8" in _LOCALES.split() else "C.UTF-8"


@pytest.mark.parametrize("name", ["GATE_TIMEOUT", "GATE_RETRIES"])
@pytest.mark.parametrize(
    "value",
    ["5m", "x[$(touch {marker})]", "1234567", "\u00b2"],
    ids=["unit", "command", "too-long", "superscript"],
)
def test_limit_that_is_not_a_small_number_fails(tool, repo, tmp_path, name, value):
    marker = tmp_path / "ran"
    value = value.replace("{marker}", str(marker))

    res = _run(tool, repo, "ok.py", LC_ALL=_UTF8_LOCALE, **{name: value})

    _fails(res, f"GATE FAIL: {name} must be a whole number", "nothing was scanned")
    assert value not in _out(res)
    assert not marker.exists(), "the command in the value ran"


def test_a_dropped_block_cannot_pass(tool, repo, tmp_path):
    broken = _copy_tool(tmp_path / "tool")
    gate = broken / "gates" / "secret_scan.sh"
    check = "for _name in GATE_TIMEOUT GATE_RETRIES; do"
    text = gate.read_text()
    assert check in text
    gate.write_text(text.replace(check, "for _name in; do"))

    res = _run(broken, repo, "ok.py", LC_ALL=_UTF8_LOCALE, GATE_RETRIES="\u00b2")

    _fails(res, _UNREAD)


def test_limits_with_a_leading_zero_are_read_in_base_10(tool, repo, tmp_path):
    log = tmp_path / "limits"
    real = shutil.which("timeout")
    _stub(tmp_path / "bin", "timeout", f'echo "$1" >> "{log}"\nexec "{real}" "$@"')

    # 010 is 8 when read as octal, and 08 is not an octal number at all.
    path = _on_path(tmp_path / "bin")
    res = _run(tool, repo, "ok.py", PATH=path, GATE_TIMEOUT="010", GATE_RETRIES="08")

    _passes(res, 1)
    assert log.read_text().split() == ["10", "10", "10"]


def test_killed_scanner_is_not_called_a_time_out(tool, repo, tmp_path):
    ds = _ds_stub(tmp_path / "bin", "raw", "kill -9 $$")

    res = _run(tool, repo, "ok.py", HOS_DETECT_SECRETS_BIN=ds)

    _fails(res, "detect-secrets did not complete")
    assert "timed out" not in res.stdout, _out(res)


@pytest.mark.parametrize("size, passes", [(1_200_000, True), (900_000, False)])
def test_large_input_gets_more_time(tool, repo, tmp_path, size, passes):
    _put(repo, "big.py", "a" * size + "\n")
    ds = _ds_stub(tmp_path / "bin", "raw", "sleep 3")

    res = _run(tool, repo, "big.py", HOS_DETECT_SECRETS_BIN=ds, GATE_TIMEOUT="2")

    _passes(res, 1) if passes else _fails(res, "big.py")


def test_both_passes_get_no_verify(tool, repo, tmp_path):
    log = tmp_path / "args"
    ds = _ds_stub(tmp_path / "bin", "*", f'echo "$*" >> "{log}"')

    _passes(_run(tool, repo, "ok.py", HOS_DETECT_SECRETS_BIN=ds), 1)

    calls = log.read_text().splitlines()
    assert sorted(c.split()[-1] for c in calls) == ["raw", "typed"]
    assert all("--no-verify" in c.split() for c in calls), calls


def test_relative_detect_secrets_path_still_runs(tool, repo):
    _ds_stub(repo / "bin", "*", ":")
    _put(repo, "a.py", _KEY_LINE)

    stub = "bin/detect-secrets"
    _found(_run(tool, repo, "a.py", HOS_DETECT_SECRETS_BIN=stub), "a.py")


@pytest.mark.parametrize("when", ["--raw", "cat-file", "--name-only", "ls-files"])
def test_git_failure_is_a_failure(tool, repo, tmp_path, when):
    _add(repo, "a.py", _CLEAN)
    path = _git_stub(tmp_path / "bin", when, "exit 1")
    args = ["a.py"] if when == "ls-files" else ["--staged"]

    res = _run(tool, repo, *args, PATH=path)

    assert res.returncode == (3 if when == "--name-only" else 1), _out(res)
    assert "GATE PASS" not in res.stdout and "NOT CHECKED" not in res.stdout


@pytest.mark.parametrize(
    "helper, body",
    [
        ("gates/secret_scan_input.py", "raise RuntimeError('crash')"),
        ("gates/secret_scan_input.py", "import os; os.kill(os.getpid(), 9)"),
        ("gates/secret_scan_input.py", "import time; time.sleep(20)"),
        ("gates/secret_scan_input.py", "raise SystemExit(3)"),
        ("secret_scan_logic.py", "raise SystemExit(3)"),
        (
            "gates/secret_scan_input.py",
            "import pathlib, sys\n"
            "out = sys.argv[sys.argv.index('--out') + 1]\n"
            "pathlib.Path(out, 'totals').write_text('0 0\\n')\n"
            "raise SystemExit(3)",
        ),
    ],
    ids=["crash", "killed", "timeout", "collector-status", "report-status", "status-and-totals"],
)
def test_failing_helper_fails_the_gate(tool, repo, tmp_path, helper, body):
    broken = _copy_tool(tmp_path / "tool")
    (broken / helper).write_text(body + "\n")

    res = _run(broken, repo, "ok.py", GATE_TIMEOUT="2")

    _fails(res)
    if "sleep" in body:
        assert "timed out" in res.stdout and "GATE_TIMEOUT" in res.stdout, _out(res)
    if "kill" in body:
        assert "did not complete" in res.stdout and "timed out" not in res.stdout, _out(res)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_signal_removes_the_copies(tool, repo, tmp_path, sig):
    log = tmp_path / "dir"
    ds = _ds_stub(tmp_path / "bin", "*", f'pwd > "{log}.part"; mv "{log}.part" "{log}"; sleep 30')
    tmp = tmp_path / "tmp"
    tmp.mkdir()

    def _default_signals() -> None:  # a background test run ignores SIGINT
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        signal.signal(signal.SIGHUP, signal.SIG_DFL)

    proc = subprocess.Popen(
        ["bash", str(tool / "gates" / "secret_scan.sh"), "ok.py"],
        cwd=repo,
        env=_env(repo, TMPDIR=str(tmp), HOS_DETECT_SECRETS_BIN=ds, GATE_TIMEOUT="0"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        preexec_fn=_default_signals,
    )
    try:
        deadline = time.monotonic() + 20
        while not log.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        copies = Path(log.read_text().strip())
        assert copies.is_dir()
        os.killpg(proc.pid, sig)
        code = proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)

    assert code == 128 + sig
    assert not copies.exists() and os.listdir(tmp) == []


# ── The way out ──────────────────────────────────────────────────────────────


def _trap_block() -> tuple[str, str]:
    """The gate's trap block, and the gate without it."""
    text = (_OVERSIGHT / "gates" / "secret_scan.sh").read_text()
    start = text.index("_TMP_CLEANUP=()")
    last = "trap '_finish 143' TERM\n"
    end = text.index(last) + len(last)
    return text[start:end], text[:start] + text[end:]


@pytest.mark.parametrize(
    "ending, code",
    [
        ('echo "$unbound"', 1),
        ("false", 1),
        ("exit 0", 1),
        (":", 1),
        ("_finish 0", 0),
        ("_finish 2", 2),
        ("_finish 3", 3),
    ],
)
def test_trap_block_fails_unless_the_gate_chose(tmp_path, ending, code):
    copies = tmp_path / "copies"
    copies.mkdir()
    script = f'set -euo pipefail\n{_trap_block()[0]}_TMP_CLEANUP+=("$1")\n{ending}\n'

    res = subprocess.run(["bash", "-c", script, "_", str(copies)], capture_output=True, timeout=30)

    assert res.returncode == code, res.stderr
    assert not copies.exists()


def test_no_exit_outside_the_trap_block():
    code = [x for x in _trap_block()[1].splitlines() if not x.lstrip().startswith("#")]
    command = re.compile(r"(?:^|;|&&|\|\||\{|\bthen\b|\belse\b|\bdo\b|[^(]\))\s*exit\b")

    assert [x for x in code if command.search(x)] == []


def test_refused_temporary_folder_fails(tool, repo, tmp_path):
    missing = str(tmp_path / "no-such-folder")

    res = _run(tool, repo, "ok.py", TMPDIR=missing)

    _fails(res, "GATE FAIL", missing)


@not_root
def test_folder_that_cannot_be_listed_says_what_to_do(tool, repo):
    _put(repo, "locked/a.py", _CLEAN)
    (repo / "locked").chmod(0)

    res = _run(tool, repo, "--all")

    _fails(res, "could not list every file", "readable", "--diff")


@not_root
def test_folder_in_node_modules_that_cannot_be_listed_fails(tool, repo):
    _put(repo, "node_modules/locked/a.py", _CLEAN)
    (repo / "node_modules" / "locked").chmod(0)

    res = _run(tool, repo, "--all")

    _fails(res, "could not list every file")


# ── Without detect-secrets ───────────────────────────────────────────────────


@pytest.fixture(scope="module")
def fallback(tmp_path_factory):
    """Environment in which detect-secrets is not to be found."""
    empty = tmp_path_factory.mktemp("no-ds")
    parts = os.environ["PATH"].split(os.pathsep)
    path = os.pathsep.join(p for p in parts if not (Path(p) / "detect-secrets").exists())
    return {"T_VENV_BIN": str(empty), "PATH": path}


def _lines_naming(res: subprocess.CompletedProcess, name: str) -> list[str]:
    return [x for x in res.stdout.splitlines() if name in x]


def test_fallback_passes_clean_input(tool, repo, fallback):
    res = _run(tool, repo, "ok.py", **fallback)

    assert "fallback" in res.stdout, _out(res)
    _passes(res, 1)


def test_fallback_names_each_hit_once_without_the_line(tool, repo, fallback):
    marker = "matching-line-marker"
    _put(repo, "ns-only.py", f'pass{"word"}="a\0b\0c" # {marker}\n')
    _put(repo, "n-only.py", f"priv\0ate_key # {marker}\n")
    _put(repo, "plain.py", f"private_key # {marker}\n")
    _put(repo, "two.py", f"private_key # {marker}\n")
    _git(repo, "add", "two.py")
    _put(repo, "two.py", f"private_key = 2 # {marker}\n")
    _put(repo, "both.py", f"{'private_key'.upper()} {'aws_secret'.upper()} # {marker}\n")
    _put(repo, "upper.py", "PRIVATE_" + "KEY\n")
    names = ["ns-only.py", "n-only.py", "plain.py", "both.py", "upper.py"]

    res = _run(tool, repo, *names, "two.py", **fallback)

    _fails(res, _FOUND)
    for name in names:
        assert len(_lines_naming(res, name)) == 1, _out(res)
    assert len(_lines_naming(res, "two.py (git object)")) == 1, _out(res)
    assert len(_lines_naming(res, "two.py")) == 2, _out(res)
    assert marker not in _out(res)


def test_fallback_places_a_hit_in_a_non_ascii_file(tool, repo, fallback):
    _put(repo, "accent.py", "é private_key\n")

    res = _run(tool, repo, "accent.py", **fallback)

    _fails(res, _FOUND)
    assert _UNREAD not in res.stdout, _out(res)
    assert len(_lines_naming(res, "accent.py")) == 1, _out(res)


@pytest.mark.parametrize("kind", _REFUSED)
def test_fallback_refused_input_fails(tool, repo, fallback, kind):
    res = _run(tool, repo, *_refused(repo, kind), **fallback)

    _fails(res, "bad", _UNREAD)


@pytest.mark.parametrize(
    "then",
    ["exit 2", "echo raw/stray.bin; exit 0", "echo raw/999.txt; exit 0"],
    ids=["grep-error", "unknown-name", "unknown-number"],
)
def test_fallback_grep_that_cannot_be_trusted_fails(tool, repo, tmp_path, fallback, then):
    grep = shutil.which("grep")
    _stub(tmp_path / "bin", "grep", f'case " $* " in *raw*) {then} ;; esac\nexec "{grep}" "$@"')
    path = f"{tmp_path / 'bin'}{os.pathsep}{fallback['PATH']}"

    _fails(_run(tool, repo, "ok.py", T_VENV_BIN=fallback["T_VENV_BIN"], PATH=path))


# ── Allowlist comments and the exceptions list (#2747, slice S4) ─────────────

_LIST = "contract/secret-scan-exceptions.txt"
_OK_COMMENT = "# pragma: " + _ALLOW
_NEXT_COMMENT = "# pragma: allow" + "list nextline secret"
_EXCUSED_KEY = f'k = "{_AWS}"  {_OK_COMMENT}\n'
_URL_LINE = f'u = "https://user:{_WORD}@host.example.test/x"  {_OK_COMMENT}\n'
_NOT_EXCUSED = "An allowlist comment does not excuse a key with a known format."
# name: (content, line of the key)
_COMMENTED = {
    "same.py": (_EXCUSED_KEY, 1),
    "before.py": (f'{_NEXT_COMMENT}\nk = "{_AWS}"\n', 2),
    "nl-nul.py": (f'x = 1\n{_NEXT_COMMENT}\0\nk = "{_AWS}"\n', 3),
    "inside.py": (
        b"# \xff\n" + _EXCUSED_KEY.encode().replace(b"pragma: allow", b"pragma: allow\0"),
        2,
    ),
    "url.py": (_URL_LINE, 1),
}


@pytest.fixture(scope="module")
def commented_runs(tool, tmp_path_factory):
    root = _new_repo(tmp_path_factory.mktemp("commented") / "repo")
    for name, (content, _) in _COMMENTED.items():
        _add(root, f"s-{name}", content)
        _put(root, name, content)
    _put(root, "random.py", f'x = "{_RANDOM}"  {_OK_COMMENT}\n')
    staged = _run(tool, root, "--staged")
    return staged, _run(tool, root, *_COMMENTED, "random.py")


@pytest.mark.parametrize("name", _COMMENTED)
def test_comment_does_not_excuse_a_known_format(commented_runs, name):
    staged, working = commented_runs
    line = _COMMENTED[name][1]

    _found(staged, f"s-{name}", "git object", line)
    _found(working, name, line=line)
    assert "random.py" not in working.stdout, _out(working)
    assert _NOT_EXCUSED in working.stdout, _out(working)


def test_detect_secrets_without_the_new_option_is_not_a_pass(tool, repo, tmp_path):
    """A renamed or mistyped filter name is accepted silently; the marker has to show it."""
    drop = (
        'args=(); for a; do case "$a" in *is_line_allowlisted) unset "args[${#args[@]}-1]" ;; '
        '*) args+=("$a") ;; esac; done\n'
        f'exec "{_DS}" "${{args[@]}}"'
    )
    ds = _stub(tmp_path / "bin", "detect-secrets", drop)

    res = _run(tool, repo, "ok.py", HOS_DETECT_SECRETS_BIN=str(ds))

    _fails(res, "the raw pass did not report its marker file")


def _id(root: Path, content: str | bytes) -> str:
    data = content.encode() if isinstance(content, str) else content
    return _git(root, "hash-object", "--no-filters", "--stdin", data=data)


def _entry(root: Path, name: str, content: str | bytes, gap: str = " ") -> bytes:
    return _id(root, content).encode() + gap.encode() + os.fsencode(name) + b"\n"


def _excused_rows(res: subprocess.CompletedProcess) -> list[str]:
    head = rf"^  (\d+) finding\(s\) excused by {re.escape(_LIST)}:\n((?:    .+\n)+)"
    match = re.search(head, res.stdout, re.MULTILINE)
    if not match:
        return []
    rows = [row.strip().split(" — ")[0] for row in match.group(2).splitlines()]
    assert len(rows) == int(match.group(1)), _out(res)
    return rows


def _kept_rows(res: subprocess.CompletedProcess) -> list[str]:
    match = re.search(r"potential secret\(s\) detected:\n((?:  \S.* — .+\n)+)", res.stdout)
    return [row.strip().split(" — ")[0] for row in match.group(1).splitlines()] if match else []


_NON_UTF8 = os.fsdecode(b"n\xff.py")
_LISTED = {
    "skipped.svg": f"<a>{_AWS}</a>\n",  # the normal pass does not read it
    "comment.py": _EXCUSED_KEY,
    "nul.py": f'é = "a\0\0b"\n{_EXCUSED_KEY}',
    "with two  spaces.py": _EXCUSED_KEY,
    _NON_UTF8: _EXCUSED_KEY,
}
_LISTED_ROWS = {
    "skipped.svg:1",
    "comment.py:1",
    "nul.py:2",
    "with two  spaces.py:1",
    "n?.py:1",
}


def _listing_repo(root: Path, files: dict, *init: str) -> Path:
    """Commit the files, then a list that names each of them."""
    _new_repo(root, *init)
    for name, content in files.items():
        _add(root, name, content)
    _commit(root)
    entries = b"".join(_entry(root, name, content) for name, content in files.items())
    # Comments, empty lines, a duplicate, an unused entry, no final line feed.
    unused = _entry(root, "gone.py", "gone\n")
    _add(root, _LIST, b"# why\n\n" + entries + entries + unused.rstrip(b"\n"))
    _git(root, "update-index", "--chmod=+x", _LIST)
    _commit(root, "list")
    return root


@pytest.fixture(scope="module")
def listed_runs(tool, tmp_path_factory):
    root = _listing_repo(tmp_path_factory.mktemp("listed") / "repo", _LISTED)
    return {
        "explicit": _run(tool, root, *(f"./{name}" for name in _LISTED)),
        "all": _run(tool, root, "--all"),
        "range": _run(tool, root, "--diff", "HEAD~2..HEAD"),
    }


@pytest.mark.parametrize("how", ["explicit", "all", "range"])
def test_listed_key_passes_and_is_printed(listed_runs, how):
    res = listed_runs[how]
    source = " (git object)" if how == "range" else ""
    rows = {row.replace(":", f"{source}:") for row in _LISTED_ROWS}
    if how == "all":
        rows.remove("skipped.svg:1")  # --all does not list that file type

    assert res.returncode == 0, _out(res)
    assert set(_excused_rows(res)) == rows, _out(res)
    assert f"OK: no secrets detected ({len(rows)} excused)" in res.stdout, _out(res)
    assert res.stdout.index("excused by") < res.stdout.index("OK: no secrets"), _out(res)
    assert _NOT_EXCUSED not in res.stdout, _out(res)


def test_listed_key_passes_in_a_sha256_repository(tool, tmp_path):
    files = {"a.py": _EXCUSED_KEY}
    root = _listing_repo(tmp_path / "s256", files, "--object-format=sha256")

    res = _run(tool, root, "a.py")

    _passes(res, None)
    assert _excused_rows(res) == ["a.py:1"], _out(res)


def test_entry_excuses_only_those_bytes_at_that_path_in_the_plain_pass(tool, repo):
    password = _PASSWORD_LINE + _EXCUSED_KEY
    bare = f'k = "{_AWS}"\n'  # both passes know it, and there is no comment
    listed = {
        "byte.py": _EXCUSED_KEY,
        "path.py": _EXCUSED_KEY,
        "pw.py": password,
        "bare.py": bare,
        "two.py": _EXCUSED_KEY,
    }
    entries = b"".join(_entry(repo, name, content) for name, content in listed.items())
    entries += _entry(repo, "gap.py", _EXCUSED_KEY, gap="  ")
    _add(repo, _LIST, entries)
    _commit(repo)
    _put(repo, "byte.py", _EXCUSED_KEY + "\n")
    _put(repo, "other.py", _EXCUSED_KEY)  # the bytes of path.py
    _put(repo, "gap.py", _EXCUSED_KEY)
    _put(repo, "pw.py", password)
    _put(repo, "bare.py", bare)
    _add(repo, "two.py", _EXCUSED_KEY + "# staged\n")
    _put(repo, "two.py", _EXCUSED_KEY)  # listed; the staged copy is not

    res = _run(tool, repo, "byte.py", "other.py", "gap.py", "pw.py", "bare.py", "two.py")

    _fails(res, _FOUND, _NOT_EXCUSED, _LIST, "pragma: " + _ALLOW, "<git blob id>")
    _fails(res, "An entry covers the whole file, also a key that is not listed above, so read")
    assert set(_kept_rows(res)) == {
        "byte.py:1",
        "other.py:1",
        "gap.py:1",
        "pw.py:1",  # the password: the normal pass
        "bare.py:1",  # the key: the normal pass
        "two.py (git object):1",
    }, _out(res)
    # bare.py:1 is the same row in both passes: it is kept, not listed as excused.
    assert set(_excused_rows(res)) == {"pw.py:2", "two.py:1"}, _out(res)


def test_staged_entry_counts_for_staged_only(tool, repo):
    _add(repo, "a.py", _EXCUSED_KEY)
    _put(repo, _LIST, _entry(repo, "a.py", _EXCUSED_KEY))

    disk_only = _run(tool, repo, "--staged")
    _git(repo, "add", _LIST)
    staged = _run(tool, repo, "--staged")
    other = _run(tool, repo, "a.py")

    _found(disk_only, "a.py", "git object")
    assert _excused_rows(staged) == ["a.py (git object):1"], _out(staged)
    _passes(staged, None)
    _found(other, "a.py")


def test_without_detect_secrets_an_entry_excuses_nothing(tool, repo, fallback):
    content = f'private_key = "{_AWS}"  {_OK_COMMENT}\n'
    _add(repo, _LIST, _entry(repo, "a.py", content))
    _add(repo, "a.py", content)
    _commit(repo)

    res = _run(tool, repo, "a.py", **fallback)

    _fails(res, _FOUND, "a.py")


def _flags(tool: Path, cwd: Path, *args: str) -> tuple[int, str, dict]:
    """Run the collector alone: its status, its messages, and `excused` for each input."""
    with tempfile.TemporaryDirectory() as out:
        res = _collect(tool, cwd, Path(out), *args)
        made = Path(out) / "inputs.json"
        inputs = json.loads(made.read_text()) if made.exists() else []
    flags = {f"{e['path']} ({e['source']})": e["excused"] for e in inputs}
    said = res.stdout.decode(errors="replace")
    assert _AWS not in said + res.stderr.decode(errors="replace")
    return res.returncode, said, flags


def _paths(folder: Path, *names: str) -> tuple[str, str]:
    return "--paths-from", _nul_list(folder, *names)


def test_file_outside_the_repository_is_never_excused(tool, repo, tmp_path):
    _add(repo, _LIST, _entry(repo, "link/f.py", _EXCUSED_KEY))
    _commit(repo)
    _put(repo, "link/f.py", _EXCUSED_KEY)
    _put(repo.parent, "outside/f.py", _EXCUSED_KEY)
    (repo / "sub").mkdir()
    (repo / "sub" / "link").symlink_to(repo.parent / "outside")
    inside, outside = "../link/f.py", "link/f.py"  # both are reported as link/f.py

    def _excused(*names: str) -> list[bool]:
        return list(_flags(tool, repo / "sub", *_paths(tmp_path, *names))[2].values())

    assert _excused(inside) == [True]
    assert _excused(outside) == [False]
    assert _excused(inside, outside) == [False]
    assert _excused(outside, inside) == [False]


def test_link_shares_an_entry_but_not_a_pragma(tool, repo, tmp_path):
    target = f"no/{_AWS}\nx"  # the id is that of the text before line feeds are replaced
    refused = f"no/pragma:{_AWS}"
    (repo / "lnk").symlink_to(target)
    (repo / "bad").symlink_to(refused)
    _add(repo, _LIST, _entry(repo, "lnk", target) + _entry(repo, "bad", refused))
    _commit(repo)

    code, said, flags = _flags(tool, repo, *_paths(tmp_path, "lnk", "bad"))

    assert (code, flags) == (1, {"lnk (link target)": True}), said
    assert "cannot scan bad: the link target holds 'pragma:'" in said


def test_list_is_read_from_head_or_the_index_at_the_top_only(tool, repo, tmp_path):
    entry = _entry(repo, "a.py", _EXCUSED_KEY)
    _add(repo, "a.py", _EXCUSED_KEY)
    _add(repo, f"sub/{_LIST}", entry)
    first = _commit(repo)
    _put(repo, _LIST, entry)  # on disk only
    args = _paths(tmp_path, "a.py")
    assert _flags(tool, repo, *args)[2] == {"a.py (working copy)": False}
    assert _flags(tool, repo / "sub", *_paths(tmp_path, "../a.py"))[2] == {
        "a.py (working copy)": False
    }

    _git(repo, "add", _LIST)
    _commit(repo, "list")

    # A range that ends before the list was added still uses the list of HEAD.
    assert _flags(tool, repo, f"--diff=HEAD~2..{first}")[2]["a.py (git object)"] is True


def test_no_commit_and_no_repository_mean_no_exceptions(tool, tmp_path):
    root = tmp_path / "unborn"
    root.mkdir()
    _git(root, "init", "-q")
    _add(root, "a.py", _EXCUSED_KEY)
    _add(root, _LIST, _entry(root, "a.py", _EXCUSED_KEY))
    plain = tmp_path / "plain"
    _put(plain, "a.py", _EXCUSED_KEY)
    _put(plain, _LIST, _entry(root, "a.py", _EXCUSED_KEY))
    args = _paths(tmp_path, "a.py")

    for folder in (root, plain):
        code, said, flags = _flags(tool, folder, *args)
        assert (code, flags) == (0, {"a.py (working copy)": False}), said
    assert _flags(tool, root, "--staged")[2]["a.py (git object)"] is True


_HEX = "0" * 40
_BAD_LINES = {
    "capitals": f"{'A' * 40} a.py\n",
    "short": f"{'0' * 39} a.py\n",
    "other-format": f"{'0' * 64} a.py\n",
    "no-path": f"{_HEX} \n",
    "no-space": f"{_HEX}\ta.py\n",
    "only-spaces": "   \n",
    "byte-order-mark": f"\ufeff{_HEX} a.py\n",
    "key": f"{_AWS}\n",  # a line of the list is never printed
    "cr": f"{_HEX} a.py\r\n",
    "cr-comment": "# note\r\n",
    "cr-empty": "\r\n",
    "nul": f"{_HEX} a\0.py\n",
    "nul-comment": "# no\0te\n",
}


def test_bad_line_in_the_list_stops_the_collector(tool, repo, tmp_path):
    args = _paths(tmp_path, "ok.py")
    for case, line in _BAD_LINES.items():
        _add(repo, _LIST, "# first\n" + line)

        code, said, _ = _flags(tool, repo, "--staged")

        what = "holds a NUL" if "nul" in case else "line 2 cannot be read; it must be"
        assert code == 2 and f"{_LIST} in the index" in said and what in said, (case, said)
    _commit(repo)
    code, said, _ = _flags(tool, repo, *args)
    assert code == 2 and f"{_LIST} in HEAD holds a NUL" in said, said


def _list_as(root: Path, kind: str) -> None:
    """Put something that is not a regular file at the list's path."""
    path = root / _LIST
    path.parent.mkdir(exist_ok=True)
    if kind == "link":
        path.symlink_to("../ok.py")  # a clean target
        _git(root, "add", _LIST)
    elif kind == "folder":
        _add(root, f"{_LIST}/x", "# x\n")
    elif kind == "submodule":
        head = _git(root, "rev-parse", "HEAD")
        _git(root, "update-index", "--add", "--cacheinfo", f"160000,{head},{_LIST}")
    else:
        oid = _git(root, "hash-object", "-w", "--stdin", data=b"# x\n")
        lines = "".join(f"100644 {oid} {stage}\t{_LIST}\n" for stage in (1, 2, 3))
        _git(root, "update-index", "--index-info", data=lines.encode())


@pytest.mark.parametrize("kind", ["link", "folder", "submodule", "conflict"])
def test_list_that_is_not_a_regular_file_stops_the_collector(tool, repo, tmp_path, kind):
    _list_as(repo, kind)
    want = "is not a regular file, or has a merge conflict"

    code, said, _ = _flags(tool, repo, "--staged")

    assert code == 2 and f"{_LIST} in the index {want}" in said, said
    if kind != "conflict":
        _git(repo, "commit", "-q", "-m", kind)
        code, said, _ = _flags(tool, repo, *_paths(tmp_path, "ok.py"))
        assert code == 2 and f"{_LIST} in HEAD {want}" in said, said


@pytest.mark.parametrize("how", ["clean", "nothing-to-scan", "no-detect-secrets"])
def test_bad_list_fails_the_gate(tool, repo, fallback, how):
    _add(repo, _LIST, "not an entry\n")
    _commit(repo)
    extra = fallback if how == "no-detect-secrets" else {}

    res = _run(tool, repo, *(["ok.py"] if how != "nothing-to-scan" else ["--staged"]), **extra)

    _fails(res, "line 1 cannot be read", "did not complete (status 2)")


@pytest.mark.parametrize(
    "when, then, want",
    [
        ("HEAD^{commit}", "exit 128", "rev-parse"),
        ("ls-tree", "exit 1", "ls-tree"),
        ("ls-tree", "printf x; exit 0", "ls-tree"),
        ("ls-tree", r"printf 'x\0'; exit 0", "ls-tree"),
        ("cat-file blob", "exit 128", f"{_LIST} in HEAD cannot be read: git cat-file"),
        (
            "--show-object-format",
            "echo --show-object-format; exit 0",
            "known object format; update git",
        ),
        ("--show-object-format", "exit 129", "rev-parse"),
    ],
    ids=["head", "ls-tree", "cut-short", "bad-record", "blob", "odd-format", "no-format"],
)
def test_git_failure_while_reading_the_list(tool, repo, tmp_path, when, then, want):
    _add(repo, _LIST, "# empty\n")
    _commit(repo)
    real = shutil.which("git")
    stub = f'case " $* " in *" {when}"*) {then} ;; esac\nexec "{real}" "$@"'
    _stub(tmp_path / "bin", "git", stub)
    args = _paths(tmp_path, "ok.py")
    with tempfile.TemporaryDirectory() as out:
        cmd = [_PY, "-I", str(tool / "gates" / "secret_scan_input.py"), "--out", out, *args]
        env = _env(repo, PATH=_on_path(tmp_path / "bin"))
        res = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=45)

    assert res.returncode == 2 and want in res.stdout, res.stdout + res.stderr


def test_object_format_is_not_asked_without_a_list(tool, repo, tmp_path):
    path = _git_stub(tmp_path / "bin", "--show-object-format", "exit 129")

    _passes(_run(tool, repo, "ok.py", PATH=path), 1)


# The report alone, on a made-up <dir>: which rows are excused, and the way out.


def _report_of(tool: Path, folder: Path, excused: list, typed: dict, raw: dict):
    """`typed` and `raw` map an input number to the lines that the pass reported."""
    folder.mkdir()
    inputs = []
    for number, flag in enumerate(excused):
        entry = {"path": f"f{number}.py", "source": "working copy", "size": 1}
        inputs.append(entry if flag is None else {**entry, "excused": flag})
    (folder / "inputs.json").write_text(json.dumps(inputs))
    for scan, found in (("typed", typed), ("raw", raw)):
        (folder / scan).mkdir()
        results = {f"{scan}/marker.txt": [{"type": "T", "line_number": 1}]}
        suffix, front = (".py", "") if scan == "typed" else (".txt", "x ")
        for number, lines in found.items():
            (folder / scan / f"{number}{suffix}").write_text(front + "v\nv\n")
            results[f"{scan}/{number}{suffix}"] = [{"type": "T", "line_number": n} for n in lines]
        (folder / f"{scan}.json").write_text(json.dumps({"results": results}))
    cmd = [_PY, "-I", str(tool / "secret_scan_logic.py"), "filter", "--inputs", str(folder)]
    return subprocess.run(
        cmd, cwd=folder, env=_env(folder), capture_output=True, text=True, timeout=30
    )


@pytest.mark.parametrize(
    "excused, typed, raw, kept, shown, way_out",
    [
        ([True], {}, {0: [1]}, [], ["f0.py:1"], False),
        ([True], {0: [1]}, {0: [1]}, ["f0.py:1"], [], True),  # the same row in both
        ([True], {0: [2]}, {0: [1]}, ["f0.py:2"], ["f0.py:1"], True),
        ([True], {0: [1]}, {}, ["f0.py:1"], [], False),  # never for the normal pass
        ([False], {}, {0: [1]}, ["f0.py:1"], [], True),
        ([False], {0: [1]}, {}, ["f0.py:1"], [], False),
        ([True, False], {1: [1]}, {0: [1]}, ["f1.py:1"], ["f0.py:1"], False),
    ],
    ids=["excused", "same-row", "other-row", "typed-only", "raw", "typed-unlisted", "two-inputs"],
)
def test_report_of_excused_findings(tool, tmp_path, excused, typed, raw, kept, shown, way_out):
    res = _report_of(tool, tmp_path / "d", excused, typed, raw)

    assert res.returncode == (1 if kept else 0), res.stdout + res.stderr
    assert _kept_rows(res) == kept, res.stdout
    assert _excused_rows(res) == shown, res.stdout
    assert (_NOT_EXCUSED in res.stdout) is way_out, res.stdout
    if shown and kept:
        assert res.stdout.index("excused by") < res.stdout.index("GATE FAIL"), res.stdout
    if way_out:
        assert res.stdout.index(f"{kept[0]} — T") < res.stdout.index(_NOT_EXCUSED), res.stdout


@pytest.mark.parametrize("flag", [None, "false", 0], ids=["missing", "text", "number"])
def test_report_refuses_an_input_without_a_true_or_false_flag(tool, tmp_path, flag):
    res = _report_of(tool, tmp_path / "d", [False, flag], {}, {})  # no finding needs it

    assert res.returncode == 2, res.stdout + res.stderr
    assert "GATE FAIL: could not use the scan results" in res.stdout, res.stdout


def test_ok_line_counts_suppressed_before_excused(collected):
    out, run_filter = collected
    inputs = json.loads((out / "inputs.json").read_text())
    (out / "inputs.json").write_text(json.dumps(inputs + [{**inputs[0], "excused": True}]))
    (out / "raw" / "1.txt").write_text("x v\n")
    (raw_copy,) = [p.name for p in (out / "raw").iterdir() if p.name.startswith("0.")]

    res = run_filter(
        {},
        {
            f"raw/{raw_copy}": [{"type": "Hex High Entropy String", "line_number": 2}],
            "raw/1.txt": [{"type": "AWS Access Key", "line_number": 1}],
        },
    )

    assert "OK: no secrets detected (1 suppressed, 1 excused)" in res.stdout, res.stdout


def test_stage_zero_entry_beside_a_conflict_entry_is_refused(tool):
    path = tool / "gates" / "secret_scan_input.py"
    module: dict = {"__name__": "collector"}
    exec(compile(path.read_bytes(), str(path), "exec"), module)
    index = {_LIST.encode(): [("100644", _HEX, 0), ("100644", _HEX, 2)]}

    with pytest.raises(module["Failed"], match="or has a merge conflict"):
        module["read_exceptions"](index, True)


@pytest.mark.parametrize("scan", ["raw", "typed"])
def test_missing_marker_names_the_allowlist_filter_for_the_plain_pass(tool, tmp_path, scan):
    folder = tmp_path / "d"
    _report_of(tool, folder, [False], {}, {})
    (folder / f"{scan}.json").write_text('{"results": {}}')
    cmd = [_PY, "-I", str(tool / "secret_scan_logic.py"), "filter", "--inputs", str(folder)]

    res = subprocess.run(
        cmd, cwd=folder, env=_env(folder), capture_output=True, text=True, timeout=30
    )

    assert res.returncode == 2, res.stdout + res.stderr
    assert f"the {scan} pass did not report its marker file" in res.stdout, res.stdout
    assert ("allowlist filter may still be on" in res.stdout) is (scan == "raw"), res.stdout
