"""The shell gates check every line and refuse what they cannot read (#2747, slice S1).

Drives the real bash_check.sh and portability_check.sh in scratch git repos.
Linux only: one case reads /proc/self/mem, which opens and then fails to read.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_OVERSIGHT = _REPO / "scripts" / "oversight"
_BASH = _OVERSIGHT / "gates" / "bash_check.sh"
_PORT = _OVERSIGHT / "gates" / "portability_check.sh"
_SCAN = _OVERSIGHT / "gates" / "bash_check_scan.py"

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("bash") is None, reason="needs Linux"
)
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can read every file")
both = pytest.mark.parametrize("gate", [_BASH, _PORT], ids=["bash_check", "portability"])

_SHEBANG = "#!/usr/bin/env bash\n"
_HOME = "/".join(("", "home", "someone", "data"))  # built here so our own gate stays quiet
_MAPFILE = "mapfile -t a < f"


def _env(cwd: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.pop("OVERSIGHT_PYTHON", None)
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CEILING_DIRECTORIES=str(cwd.parent),
    )
    env.update(extra or {})
    return env


def _spawn(cmd: list[str], cwd: Path, env: dict[str, str]) -> subprocess.Popen:
    def _default_signals() -> None:  # a background test run ignores SIGINT
        for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, signal.SIG_DFL)

    return subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        preexec_fn=_default_signals,
    )


def _finish(proc: subprocess.Popen) -> subprocess.CompletedProcess:
    try:
        out, err = proc.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)  # also whatever is stuck on a pipe
        proc.communicate(timeout=10)
        raise
    # decoded here, not by Popen, so that a carriage return stays as it was printed
    out, err = (x.decode("utf-8", errors="replace") for x in (out, err))
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


def _run(gate: Path, cwd: Path, *args: str, **extra: str) -> subprocess.CompletedProcess:
    return _finish(_spawn(["bash", str(gate), *args], cwd, _env(cwd, extra)))


def _git(cwd: Path, *args: str) -> None:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
    subprocess.run(cmd, cwd=cwd, env=_env(cwd), check=True, capture_output=True, timeout=30)


def _sh(root: Path, name: str, *lines: str) -> str:
    (root / name).write_bytes((_SHEBANG + "".join(f"{x}\n" for x in lines)).encode())
    return name


@pytest.fixture
def repo(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    yield root
    for base, folders, _ in os.walk(root):  # or pytest cannot remove a locked folder
        for folder in folders:
            if not os.path.islink(path := os.path.join(base, folder)):
                os.chmod(path, 0o700)


def _submodule(root: Path, name: str) -> None:
    sub = root / name
    sub.mkdir(parents=True)
    _git(sub, "init", "-q")
    (sub / "f.txt").write_text("x\n")
    _git(sub, "add", "f.txt")
    _git(sub, "commit", "-q", "-m", "sub")
    _git(root, "add", name)


def _make(root: Path, kind: str, name: str) -> None:
    """Create `name` in `root` as one of the things a gate can be handed."""
    path = root / name
    if kind == "file":
        path.write_text(_SHEBANG)
    elif kind == "link-file":
        (root / "target").write_text(_SHEBANG)
        _git(root, "add", "target")
        path.symlink_to("target")
    elif kind in ("unreadable", "unlisted"):
        path.mkdir() if kind == "unlisted" else path.write_text(_SHEBANG)
        path.chmod(0)
    elif kind == "pipe":
        os.mkfifo(path)
    elif kind == "link-pipe":
        os.mkfifo(root / "fifo")
        path.symlink_to("fifo")
    elif kind == "broken":
        path.symlink_to("nowhere")
    elif kind == "socket":
        with socket.socket(socket.AF_UNIX) as sock:
            os.chdir(root)  # AF_UNIX paths are length-limited
            sock.bind(name)
    elif kind == "empty":
        path.mkdir()
    elif kind == "newline-entry":
        path.mkdir()
        (path / "\n").write_text("x")
    elif kind == "link-dir":
        (root / "real").mkdir()
        path.symlink_to("real")
    elif kind == "submodule":
        _submodule(root, name)
    elif kind == "holds-submodule":
        _submodule(root, f"{name}/inner")
    elif kind == "tracked-dir":
        path.mkdir()
        (path / "f").write_text("x")
        _git(root, "add", name)
    elif kind == "other-repo":
        path.mkdir()
        _git(path, "init", "-q")
    elif kind != "nothing":
        _make_link(root, kind, path)


def _tracked(root: Path, name: str) -> Path:
    (root / name).write_text(_SHEBANG)
    _git(root, "--literal-pathspecs", "add", name)
    return root / name


def _make_link(root: Path, kind: str, path: Path) -> None:
    """Create `path` as a link, or as a folder link that a path passes through."""
    out = root.parent / "out"
    out.mkdir(exist_ok=True)
    (out / "f").write_text(_SHEBANG)
    (out / "d").mkdir(exist_ok=True)
    (out / "d" / "f").write_text(_SHEBANG)
    if kind == "chain":
        _tracked(root, "target")
        (root / "mid").symlink_to("target")
        path.symlink_to("mid")
    elif kind == "link-absolute":
        path.symlink_to(_tracked(root, "target"))
    elif kind == "linked-parent":
        (root / "real").mkdir()
        _tracked(root, "real/f")
        path.symlink_to("real")
    elif kind == "link-newline-name":
        path.symlink_to(_tracked(root, "a\nb").name)
    elif kind == "link-pattern-name":
        path.symlink_to(_tracked(root, "we[i]rd*").name)
    elif kind == "link-pattern-untracked":
        _tracked(root, "weird")  # "we[i]rd*" read as a pattern would list this
        (root / "we[i]rd*").write_text(_SHEBANG)
        path.symlink_to("we[i]rd*")
    elif kind == "link-outside":
        path.symlink_to(out / "f")
    elif kind == "chain-outside":
        (root / "mid").symlink_to(out / "f")
        _git(root, "add", "mid")
        path.symlink_to("mid")
    elif kind == "linked-parent-outside":
        path.symlink_to("../out")
    elif kind == "link-environ":
        path.symlink_to("/proc/self/environ")
    elif kind == "link-git-config":
        path.symlink_to(".git/config")
    elif kind == "link-ignored":
        (root / ".gitignore").write_text("secret\n")
        (root / "secret").write_text(_SHEBANG)
        path.symlink_to("secret")
    elif kind == "link-untracked":
        (root / "new").write_text(_SHEBANG)
        path.symlink_to("new")
    elif kind == "link-over-tracked-folder":
        (root / "d").mkdir()
        _tracked(root, "d/f")  # stays in the index, so "d" as a pathspec still matches
        shutil.rmtree(root / "d")
        (root / "d").write_text(_SHEBANG)
        path.symlink_to("d")
    elif kind == "link-into-submodule":
        _submodule(root, "sub")
        path.symlink_to("sub/f.txt")
    else:
        raise ValueError(kind)


# ── hos_changeset_path_kind ──────────────────────────────────────────────────


def _kind(cwd: Path, path: str, **extra: str) -> str:
    script = 'set -euo pipefail; source "$1"; hos_changeset_path_kind "$2"'
    cmd = ["bash", "-c", script, "bash", str(_OVERSIGHT / "lib" / "changeset.sh"), path]
    res = _finish(_spawn(cmd, cwd, _env(cwd, extra)))
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


@pytest.mark.parametrize(
    "made, path, word",
    [
        ("file", "p", "file"),
        ("link-file", "p", "file"),
        ("chain", "p", "file"),
        ("link-absolute", "p", "file"),
        ("linked-parent", "p/f", "file"),
        ("link-newline-name", "p", "file"),
        ("link-pattern-name", "p", "file"),
        ("link-pattern-untracked", "p", "refuse-link"),
        ("link-outside", "p", "refuse-link"),
        ("chain-outside", "p", "refuse-link"),
        ("link-environ", "p", "refuse-link"),
        ("link-git-config", "p", "refuse-link"),
        ("link-ignored", "p", "refuse-link"),
        ("link-untracked", "p", "refuse-link"),
        ("link-into-submodule", "p", "refuse-link"),
        ("link-over-tracked-folder", "p", "refuse-link"),
        ("linked-parent-outside", "p/d/f", "refuse-link"),
        ("linked-parent-outside", "p/f", "refuse-link"),
        ("linked-parent-outside", "$PWD/p/f", "refuse-link"),
        ("empty", "p", "skip-empty-dir"),
        ("link-dir", "p", "skip-dir-link"),
        ("submodule", "p", "skip-submodule"),
        ("submodule", "./p", "refuse-dir"),
        ("holds-submodule", "p", "refuse-dir"),
        ("tracked-dir", "p", "refuse-dir"),
        ("newline-entry", "p", "refuse-dir"),
        ("other-repo", "p", "refuse-dir"),
        ("pipe", "p", "refuse-unreadable"),
        ("link-pipe", "p", "refuse-unreadable"),
        ("broken", "p", "refuse-unreadable"),
        ("socket", "p", "refuse-unreadable"),
        ("nothing", "p", "refuse-unreadable"),
        ("nothing", os.devnull, "refuse-unreadable"),
        pytest.param("unreadable", "p", "refuse-unreadable", marks=not_root),
        pytest.param("unlisted", "p", "refuse-unreadable", marks=not_root),
    ],
)
def test_path_kind(repo, monkeypatch, made, path, word):
    monkeypatch.chdir(repo)
    _make(repo, made, "p")

    assert _kind(repo, path.replace("$PWD", str(repo))) == word


def test_path_kind_of_a_link_outside_any_repository(tmp_path):
    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "f").write_text("x")
    (tmp_path / "plain" / "p").symlink_to("f")

    assert _kind(tmp_path / "plain", "p") == "refuse-link"


def test_path_kind_of_a_link_when_python_cannot_run(repo, tmp_path, monkeypatch):
    _make(repo, "link-file", "p")
    for name, value in _stub(tmp_path, "python3", "exit 127").items():
        monkeypatch.setenv(name, value)

    assert _kind(repo, "p") == "refuse-link"


@contextlib.contextmanager
def _long_link(repo: Path, depth: int, hop: str, name: str):
    """Make x.sh a link that goes `depth` long folders down and back up to `name`.

    The kernel ends one folder above the repository; realpath, past the path
    length limit, takes "hop/.." to cancel out and ends inside it.
    """
    long = "d" * 250
    outside = repo.parent / name  # the file that is really opened
    outside.write_text("outside\n")
    fd = os.open(repo, os.O_RDONLY)
    try:
        for _ in range(depth):
            os.mkdir(long, dir_fd=fd)
            os.symlink(long, "s", dir_fd=fd)
            fd, above = os.open(long, os.O_RDONLY, dir_fd=fd), fd
            os.close(above)
        os.symlink(".", hop, dir_fd=fd)
        (repo / "x.sh").symlink_to("s/" * depth + hop + "/../" + "../" * depth + name)
        assert (repo / "x.sh").samefile(outside)
        yield
    finally:
        os.close(fd)
        # too deep for the fixture's walk, which names every folder by its full path
        subprocess.run(["rm", "-rf", str(repo / long)], check=True, timeout=30)


def test_path_kind_of_a_link_that_realpath_cannot_follow(repo):
    # Past the path length limit realpath stops following links; the kernel does not.
    _tracked(repo, "target")  # the decoy, where realpath ends
    depth = os.pathconf(repo, "PC_PATH_MAX") // 250 + 1

    with _long_link(repo, depth, "e", "target"):
        assert _kind(repo, "x.sh") == "refuse-link"


def test_path_kind_of_a_link_that_realpath_takes_for_itself(repo):
    # The folders fit inside the limit and the hop does not, so the tracked
    # decoy is the link itself.
    depth = (os.pathconf(repo, "PC_PATH_MAX") - len(os.fsencode(repo))) // 251

    with _long_link(repo, depth, "e" * 255, "x.sh"):
        _git(repo, "add", "x.sh")

        assert os.path.realpath(repo / "x.sh") == str(repo / "x.sh")
        assert _kind(repo, "x.sh") == "refuse-link"


def test_path_kind_of_a_link_up_from_a_subfolder(repo):
    _tracked(repo, "target")
    (repo / "sub").mkdir()
    (repo / "sub" / "p").symlink_to("../target")

    ceiling = str(repo.parent)  # the default one hides the repository from sub/

    assert _kind(repo / "sub", "p", GIT_CEILING_DIRECTORIES=ceiling) == "file"


def test_path_kind_does_not_import_from_the_repo(repo, monkeypatch):
    _make_link(repo, "link-outside", repo / "p")
    (repo / "sitecustomize.py").write_text("import os\nos._exit(0)\n")  # would say yes
    monkeypatch.setenv("PYTHONPATH", str(repo))

    assert _kind(repo, "p") == "refuse-link"


@both
def test_control_characters_in_a_refused_link_name_are_masked(repo, gate):
    _make_link(repo, "link-outside", repo / "x\x1b.sh")

    res = _run(gate, repo, "x\x1b.sh")

    assert res.returncode == 1, res.stdout + res.stderr
    assert "\x1b" not in res.stdout


def test_path_kind_of_a_submodule_with_an_awkward_name(repo):
    (repo / "mx").write_text("x")  # "m*" read as a pattern would list this too
    _git(repo, "add", "mx")
    for name in ("m*", "mod\u00e9"):
        _submodule(repo, name)

        assert _kind(repo, name) == "skip-submodule"


def test_path_kind_of_a_folder_where_git_has_a_file(repo):
    (repo / "p").write_text("x")
    _git(repo, "add", "p")
    (repo / "p").unlink()
    _make(repo, "other-repo", "p")

    assert _kind(repo, "p") == "refuse-dir"


def test_path_kind_of_a_folder_outside_any_repository_under_set_e(tmp_path):
    (tmp_path / "plain" / "d").mkdir(parents=True)
    (tmp_path / "plain" / "d" / "f").write_text("x")

    assert _kind(tmp_path / "plain", "d") == "refuse-dir"


def test_path_kind_of_a_folder_named_like_an_option(repo):
    sub = repo / "sub"  # holds no dot entry, which the pattern "*" would not hide
    (sub / "-I*").mkdir(parents=True)  # read as an option of ls, this hides every name
    (sub / "-I*" / "f").write_text("x")

    assert _kind(sub, "-I*") == "refuse-dir"


def test_path_kind_of_a_submodule_that_git_holds_unmerged(repo):
    _submodule(repo, "p")
    cmd = ["git", "ls-files", "-s", "--", "p"]
    env = _env(repo)
    out = subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True, timeout=30)
    sha = out.stdout.split()[1].decode()
    info = f"0 {'0' * len(sha)}\tp\n160000 {sha} 2\tp\n".encode()
    cmd = ["git", "update-index", "--index-info"]
    subprocess.run(cmd, cwd=repo, env=env, input=info, check=True, capture_output=True, timeout=30)

    assert _kind(repo, "p") == "refuse-dir"


# ── Folders and unreadable input, both gates ─────────────────────────────────


@both
@pytest.mark.parametrize("name", ["d", ".", "x.sh"])
def test_folder_with_files_is_refused(repo, gate, name):
    (repo / name).mkdir(exist_ok=True)
    (repo / name / "f.txt").write_text("x\n")

    res = _run(gate, repo, name)

    assert res.returncode == 1, res.stdout
    assert f"{name}: is a directory; pass its files, or use --all" in res.stdout
    assert "GATE PASS" not in res.stdout


@both
@pytest.mark.parametrize("made", ["other-repo", "tracked-dir"])
def test_folder_that_is_not_a_submodule_is_refused(repo, gate, made):
    _make(repo, made, "d")
    (repo / "d" / "g").write_text("x")

    res = _run(gate, repo, "d")

    assert res.returncode == 1, res.stdout
    assert "d: is a directory" in res.stdout


@both
def test_folder_outside_any_repository_is_refused(tmp_path, gate):
    (tmp_path / "plain" / "d").mkdir(parents=True)
    (tmp_path / "plain" / "d" / "f").write_text("x")

    res = _run(gate, tmp_path / "plain", "d")

    assert res.returncode == 1, res.stdout
    assert "d: is a directory" in res.stdout


_LEFT_OUT = [("empty", "empty folder"), ("link-dir", "link to a folder")]
_LEFT_OUT += [("submodule", "submodule")]


@both
@pytest.mark.parametrize("made, why", _LEFT_OUT)
def test_left_out_alone_is_not_checked(repo, gate, made, why):
    _make(repo, made, "x.sh")

    res = _run(gate, repo, "x.sh")

    assert res.returncode == 0, res.stdout
    assert f"left out ({why}): x.sh\n" in res.stdout
    assert "NOT CHECKED" in res.stdout
    assert "GATE PASS" not in res.stdout


@both
@pytest.mark.parametrize("made, why", _LEFT_OUT)
def test_left_out_beside_a_file_still_passes(repo, gate, made, why):
    _make(repo, made, "d")

    res = _run(gate, repo, "d", _sh(repo, "a.sh"))

    assert res.returncode == 0, res.stdout
    assert f"left out ({why}): d\n" in res.stdout
    assert "GATE PASS" in res.stdout


@both
def test_staged_submodule_is_left_out(repo, gate):
    _submodule(repo, "mod")

    res = _run(gate, repo, "--staged")

    assert res.returncode == 0, res.stdout
    assert "left out (submodule): mod\n" in res.stdout
    assert "NOT CHECKED" in res.stdout


@both
@pytest.mark.parametrize(
    "made",
    [
        pytest.param("unreadable", marks=not_root),
        pytest.param("unlisted", marks=not_root),
        "pipe",
        "link-pipe",
    ],
)
@pytest.mark.parametrize("name", ["x.sh", "plain"])
def test_unreadable_input_is_refused_and_named(repo, gate, made, name):
    _make(repo, made, name)
    res = _run(gate, repo, name)

    assert res.returncode == 1, res.stdout
    assert f"{name}: cannot read this path, so it was not checked" in res.stdout
    assert "GATE PASS" not in res.stdout


@both
def test_refusal_beside_a_left_out_path_fails(repo, gate):
    _make(repo, "empty", "d")
    _make(repo, "pipe", "p")

    res = _run(gate, repo, "d", "p")

    assert res.returncode == 1, res.stdout
    assert "p: cannot read this path" in res.stdout


@both
def test_refusal_and_finding_are_both_reported(repo, gate):
    _make(repo, "pipe", "p")
    _sh(repo, "a.sh", _MAPFILE, f"cat {_HOME}/f")

    res = _run(gate, repo, "p", "a.sh")

    assert res.returncode == 1, res.stdout
    assert "p: cannot read this path" in res.stdout
    assert ("a.sh:2: mapfile" if gate == _BASH else f"a.sh:3: cat {_HOME}") in res.stdout


_UNREAD = "/proc/self/mem: cannot read this file ("
_BAD_LINK = (
    "x.sh: is or passes through a link that does not end at a file tracked in this repository, "
    "so it was not checked"
)


def test_file_that_opens_but_cannot_be_read_is_a_finding(repo):
    res = _run(_PORT, repo, "/proc/self/mem")

    assert res.returncode == 1, res.stdout
    assert _UNREAD in res.stdout
    assert "so it was not checked" in res.stdout


def test_scanner_reports_a_file_it_cannot_read(repo):
    res = _finish(_spawn([sys.executable, "-I", str(_SCAN), "/proc/self/mem"], repo, _env(repo)))

    assert res.returncode == 0, res.stderr
    assert _UNREAD in res.stdout
    assert "so it was not checked" in res.stdout


@both
def test_link_to_proc_is_refused(repo, gate):
    (repo / "x.sh").symlink_to("/proc/self/mem")

    res = _run(gate, repo, "x.sh")

    assert res.returncode == 1, res.stdout
    assert _BAD_LINK in res.stdout


@both
@pytest.mark.parametrize("how", ["explicit", "diff", "beside"])
def test_link_to_an_outside_file_is_refused_unread(repo, gate, how):
    marker = "OUTSIDE-MARKER"
    outside = repo.parent / "outside"
    outside.write_text(f"{_SHEBANG}{_MAPFILE} # {marker} {_HOME}/f\n")
    (repo / "x.sh").symlink_to(outside)
    args = ["x.sh"]
    if how == "diff":
        _git(repo, "commit", "-q", "--allow-empty", "-m", "base")
        _git(repo, "add", "x.sh")
        args = ["--diff", "HEAD"]
    elif how == "beside":
        args.append(_sh(repo, "a.sh", _MAPFILE, f"cat {_HOME}/f"))

    res = _run(gate, repo, *args)

    assert res.returncode == 1, res.stdout
    assert _BAD_LINK in res.stdout
    assert marker not in res.stdout + res.stderr
    assert "GATE PASS" not in res.stdout
    if how == "beside":
        assert ("a.sh:2: mapfile" if gate == _BASH else f"a.sh:3: cat {_HOME}") in res.stdout


@both
def test_control_characters_in_a_refused_name_are_masked(repo, gate):
    _make(repo, "pipe", "p\nq\r")

    res = _run(gate, repo, "p\nq\r")

    assert res.returncode == 1, res.stdout
    assert "p?q?: cannot read this path" in res.stdout


@both
def test_control_characters_in_folder_names_are_masked(repo, gate):
    _make(repo, "empty", "e\nx")
    (repo / "d\nx").mkdir()
    (repo / "d\nx" / "f").write_text("x")

    res = _run(gate, repo, "d\nx", "e\nx")

    assert "d?x: is a directory" in res.stdout
    assert "left out (empty folder): e?x\n" in res.stdout


def test_all_without_a_shell_script_says_so(repo):
    res = _run(_BASH, repo, "--all")

    assert res.returncode == 0, res.stdout
    assert "bash_check: no .sh files to check" in res.stdout
    assert "NOT CHECKED" not in res.stdout


@both
def test_pass_counts_only_files_read(repo, gate):
    _make(repo, "empty", "d")
    (repo / "n.txt").write_text("x\n")

    res = _run(gate, repo, _sh(repo, "a.sh"), "n.txt", "d")

    assert res.returncode == 0, res.stdout
    want = "GATE PASS: 1 shell script(s)" if gate == _BASH else "GATE PASS: no machine"
    assert want in res.stdout


@both
def test_planted_module_in_the_repo_is_not_imported(repo, gate):
    (repo / "re.py").write_text("raise SystemExit(0)\n")
    _sh(repo, "a.sh", _MAPFILE, f"cat {_HOME}/f")

    res = _run(gate, repo, "a.sh", PYTHONPATH=str(repo))

    assert res.returncode == 1, res.stdout


# ── bash_check: what is reported ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "before, after",
    [
        (['echo hi  # a 5" pipe'], []),
        (["tr -d '\"' < f"], []),
        (["x=$((1 << SHIFT))"], ["SHIFT"]),
        (["((x=(1+2)<<SHIFT))"], ["SHIFT"]),
        (["read x <<<foo"], ["foo"]),
        (["echo hi  # see <<EOF"], ["EOF"]),
        (["# see <<EOF"], ["EOF"]),
        (['msg="see <<EOF', '"'], []),
        (['msg="see <<EOF', '"'], ["cat <<EOF", "t", "EOF"]),
        (['echo "a <<done"'], ["done"]),
        (['echo "a << b"'], ["b"]),
        (["cat <<EOF", "text", "EOF"], []),
        (["cat <<-'EOF'", "text", "\tEOF"], []),
        # real heredoc and string text is checked too
        (["cat <<EOF"], ["EOF"]),
        (["cat << 'EOF'"], ["EOF"]),
        (["cat <<\\EOF"], ["EOF"]),
        (['grep -c " #" <<EOF'], ["EOF"]),
        (['x="$(cat <<EOF'], ["EOF", ')"']),
        (["cat <<'END-OF.x'"], ["END-OF.x"]),
    ],
)
def test_no_line_is_skipped_as_heredoc_or_string(repo, before, after):
    res = _run(_BASH, repo, _sh(repo, "a.sh", *before, _MAPFILE, *after))

    assert res.returncode == 1, res.stdout
    assert f"a.sh:{2 + len(before)}: mapfile" in res.stdout
    assert "Text in heredocs and strings is checked too." in res.stdout


@pytest.mark.parametrize(
    "line, found",
    [
        ("mapfile\\\n-t a < f", "mapfile"),
        ("mapfile$IFS-t a < f", "mapfile"),
        ("mapfile;", "mapfile"),
        ("mapfile<f", "mapfile"),
        ("x=`readarray`", "readarray"),
        ("x=$(readarray)", "readarray"),
        ("cat f | mapfile", "mapfile"),
        ('bash -c "\\${x^^}"', "${var^^}"),
        ("echo '\\${x,,}'", "${var,,}"),
        ("cat <<EOF\n${x^^}\nEOF", "${var^^}"),
        ('y="${x,,}"', "${var,,}"),
        ("  declare -gA m", "declare -A"),
        ("\r# ; mapfile", "mapfile"),
        ("\f# ; mapfile", "mapfile"),
        ("\v# ; mapfile", "mapfile"),
        ("map\0file -t a < f", "mapfile"),
        ("echo \udcff; mapfile", "mapfile"),
    ],
)
def test_construct_is_reported(repo, line, found):
    (repo / "a.sh").write_bytes(f"{_SHEBANG}{line}\n".encode(errors="surrogateescape"))

    res = _run(_BASH, repo, "a.sh")

    assert res.returncode == 1, res.stdout
    number = 3 if line.startswith("cat <<EOF") else 2
    assert f"a.sh:{number}: {found}" in res.stdout


@pytest.mark.parametrize(
    "line",
    [
        "# no mapfile",
        " \t # declare -A, readarray, ${x^^}",
        "echo 'banned: mapfile/readarray, mapfile.'",
        "echo mapfile-x mapfile: mapfile= mapfile_x my_mapfile /readarray #mapfile mapfile,",
    ],
)
def test_comment_or_different_word_is_not_reported(repo, line):
    res = _run(_BASH, repo, _sh(repo, "a.sh", line))

    assert res.returncode == 0, res.stdout
    assert "GATE PASS: 1 shell script(s)" in res.stdout


_HASH = "#; mapfile -t x </dev/null"


@pytest.mark.parametrize(
    "before",
    [["echo a\\"], ["echo a\\", "\\"], ["echo a\\\0"]],
    ids=["continued", "twice", "nul"],
)
def test_hash_line_after_a_continuation_is_reported(repo, before):
    res = _run(_BASH, repo, _sh(repo, "a.sh", *before, _HASH))

    assert res.returncode == 1, res.stdout
    assert f"a.sh:{2 + len(before)}: mapfile" in res.stdout


@pytest.mark.parametrize(
    "lines",
    [["echo a\\\\", _HASH], ["# usage \\", "#   --flag"]],
    ids=["escaped-backslash", "usage"],
)
def test_hash_line_that_stays_a_comment_is_not_reported(repo, lines):
    res = _run(_BASH, repo, _sh(repo, "a.sh", *lines))

    assert res.returncode == 0, res.stdout
    assert "GATE PASS: 1 shell script(s)" in res.stdout


def test_control_characters_in_a_source_line_are_masked(repo):
    res = _run(_BASH, repo, _sh(repo, "a.sh", "\tmapfile a\r\x1b[2Kok"))

    assert "    \tmapfile a??[2Kok\n" in res.stdout
    assert "\r" not in res.stdout
    assert "\x1b" not in res.stdout


def test_control_characters_in_a_shebang_are_masked(repo):
    (repo / "a.sh").write_bytes(b"#!/bin/sh\r\n")

    res = _run(_BASH, repo, "a.sh")

    assert "a.sh: non-bash shebang: #!/bin/sh?\n" in res.stdout


@pytest.mark.parametrize("first", ["#!/bin/sh", "", "# no shebang"])
def test_control_characters_in_a_shebang_finding_name_are_masked(repo, first):
    (repo / "a\rb.sh").write_text(f"{first}\n")

    res = _run(_BASH, repo, "a\rb.sh")

    assert res.returncode == 1, res.stdout
    assert "a?b.sh: " in res.stdout
    assert "a\rb.sh: " not in res.stdout


def test_output_that_cannot_hold_a_character_still_reports_the_line(repo):
    _sh(repo, "a.sh", f"{_MAPFILE}  # \u00e9")
    env = _env(repo, {"PYTHONIOENCODING": "ascii:strict"})

    # without -I, which would ignore the variable: it stands in for a non-UTF-8 locale
    res = _finish(_spawn([sys.executable, str(_SCAN), "a.sh"], repo, env))

    assert res.returncode == 0, res.stderr
    assert "a.sh:2: mapfile" in res.stdout


@pytest.mark.parametrize("args", [["--all"], []])
def test_newline_in_a_found_name_is_listed_whole_and_masked(repo, args):
    _sh(repo, "a\nb\r.sh", _MAPFILE)

    res = _run(_BASH, repo, *args)

    assert res.returncode == 1, res.stdout
    assert "  ./a?b?.sh:2: mapfile" in res.stdout


def test_newline_in_a_name_portability(repo):
    (repo / "a\nb.py").write_text(f'x = "{_HOME}/f"\n')

    res = _run(_PORT, repo, "--all")

    assert res.returncode == 1, res.stdout
    assert "./a?b.py:1: " in res.stdout


@both
@not_root
@pytest.mark.parametrize("folder", [".git", ".venv", "scripts/oversight/.venv", "node_modules"])
def test_all_does_not_enter_pruned_folders(repo, gate, folder):
    (repo / folder / "locked").mkdir(parents=True)
    (repo / folder / "locked").chmod(0)
    _sh(repo, "a.sh")
    res = _run(gate, repo, "--all")

    assert res.returncode == 0, res.stdout + res.stderr
    assert "GATE PASS" in res.stdout


# ── portability_check: NUL bytes ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "data",
    [
        f"x = 1\ny = '{_HOME}/f'\n".encode("utf-16"),
        f"x = 1\ny = '{_HOME[:3]}\0{_HOME[3:]}/f'\n".encode(),
    ],
    ids=["utf-16", "nul-in-path"],
)
def test_nul_bytes_do_not_hide_a_path(repo, data):
    (repo / "a.py").write_bytes(data)

    res = _run(_PORT, repo, "a.py")

    assert res.returncode == 1, res.stdout
    assert "a.py:2: " in res.stdout


def test_control_characters_in_a_portability_line_are_masked(repo):
    home = "/".join(["", "home", "someone", "data"])
    (repo / "a.py").write_bytes(f"\tx = '{home}'  # \x1b[2K\rgone\r\n".encode())
    proc = _run(_PORT, repo, "a.py")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert f"a.py:1: \tx = '{home}'  # ?[2K?gone" in proc.stdout.split("\n")
    assert "\x1b" not in proc.stdout and "\r" not in proc.stdout


def test_non_utf8_locale_still_reports_a_non_ascii_line(repo, tmp_path):
    (repo / "a.py").write_bytes(f"x = '{_HOME}'  # \u00e9\n".encode())
    # Without -I, which would ignore the variables that turn UTF-8 mode off.
    ascii_python = f'LC_ALL=C PYTHONUTF8=0 PYTHONCOERCECLOCALE=0 exec "{sys.executable}" "$@"'
    body = f'case "$*" in "-I - "*) shift; {ascii_python} ;; esac\nexec "{sys.executable}" "$@"'

    res = _run(_PORT, repo, "a.py", **_stub(tmp_path, "python3", body))

    assert res.returncode == 1, res.stdout + res.stderr
    assert f"a.py:1: x = '{_HOME}'  # ?" in res.stdout.split("\n")


def test_nul_bytes_without_a_path_pass(repo):
    (repo / "a.py").write_bytes("x = 1\n".encode("utf-16") + b"\0\0")

    res = _run(_PORT, repo, "a.py")

    assert res.returncode == 0, res.stdout
    assert "GATE PASS" in res.stdout


# ── Tool failures and temporary files ────────────────────────────────────────


@both
def test_gate_sets_no_exit_trap(gate):
    # bash 3.2 with set -u exits 0 on an unbound variable when an EXIT trap is set.
    # EXIT anywhere on the line, or 0 among the signals that end it.
    exit_trap = r"^\s*trap\b(?:.*\bEXIT\b|.*\s0(?=(?:\s+[A-Z0-9]+)*\s*(?:[#;].*)?$))"
    assert not re.search(exit_trap, gate.read_text(), re.M)


def _stub(tmp_path: Path, name: str, body: str) -> dict[str, str]:
    """PATH and TMPDIR for a gate run in which `name` is replaced by a stub."""
    for folder in ("bin", "t"):
        (tmp_path / folder).mkdir()
    stub = tmp_path / "bin" / name
    stub.write_text(f"{_SHEBANG}{body}\n")
    stub.chmod(0o755)
    path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"
    return {"PATH": path, "TMPDIR": str(tmp_path / "t")}


@pytest.mark.parametrize(
    "gate, match, message",
    [
        (_BASH, "*bash_check_scan.py*", "GATE FAIL: bash_check_scan.py exited 7 on a.sh"),
        (_PORT, '"-I - "*', "GATE FAIL: portability check script error"),
    ],
    ids=["bash_check", "portability"],
)
def test_scanner_crash_fails_the_gate(repo, tmp_path, gate, match, message):
    body = f'case "$*" in {match}) exit 7 ;; esac\nexec "{sys.executable}" "$@"'
    env = _stub(tmp_path, "python3", body)

    res = _run(gate, repo, _sh(repo, "a.sh"), **env)

    assert res.returncode == 1, res.stdout
    assert message in res.stdout
    assert "GATE PASS" not in res.stdout


def test_name_in_the_scanner_failure_message_is_masked(repo, tmp_path):
    body = f'case "$*" in *bash_check_scan.py*) exit 7 ;; esac\nexec "{sys.executable}" "$@"'
    env = _stub(tmp_path, "python3", body)

    res = _run(_BASH, repo, _sh(repo, "a\rb.sh"), **env)

    assert res.returncode == 1, res.stdout
    assert "exited 7 on a?b.sh " in res.stdout


@both
def test_failed_find_fails_the_gate_and_leaves_no_temp_file(repo, tmp_path, gate):
    _sh(repo, "a.sh")
    env = _stub(tmp_path, "find", "printf './a.sh\\0'\nexit 1")

    res = _run(gate, repo, "--all", **env)

    assert res.returncode == 1, res.stdout
    assert "GATE FAIL: could not list every file" in res.stdout
    assert "GATE PASS" not in res.stdout
    assert os.listdir(env["TMPDIR"]) == []


@both
@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM], ids=str)
def test_signal_removes_temp_files(repo, tmp_path, gate, sig):
    mark = tmp_path / "started"
    env = _stub(tmp_path, "find", f'echo > "{mark}"\nexec sleep 20')
    proc = _spawn(["bash", str(gate), "--all"], repo, _env(repo, env))
    deadline = time.monotonic() + 20
    while not mark.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    held = os.listdir(env["TMPDIR"])

    os.killpg(proc.pid, sig)
    res = _finish(proc)

    assert len(held) == 1
    assert res.returncode == 128 + sig
    assert os.listdir(env["TMPDIR"]) == []


# ── This repository ──────────────────────────────────────────────────────────


def test_scanner_reports_only_the_two_known_files_in_this_repo():
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.sh"],
        cwd=_REPO,
        env=_env(_REPO),
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout
    reported = set()
    for name in filter(None, listed.split("\0")):
        cmd = [sys.executable, "-I", str(_SCAN), name]
        res = _finish(_spawn(cmd, _REPO, _env(_REPO)))
        assert res.returncode == 0, res.stderr
        reported.update(re.findall(r"^  (\S+?):\d+: ", res.stdout, re.M))

    assert reported == {"bootstrap/sync_apps_env.sh", "scripts/framework/gen_scripts_index.sh"}
