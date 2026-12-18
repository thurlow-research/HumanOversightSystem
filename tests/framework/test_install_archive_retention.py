r"""Regression guards for --prune archive retention in hos_install.sh — #2674 (CWE-22).

The old retention line parsed ``ls -dt`` output line by line and fed each line to
``rm -rf``. GNU ls prints names literally when piped, so a directory named
``removed-in-x<NEWLINE>sentinel`` split into two lines and the second became an
``rm -rf`` operand resolved against the caller's cwd. ``_hos_archive_retention`` now
enumerates with os.scandir and removes only real direct-child ``removed-in-*`` dirs.

The tests extract the real function text from the installer (no mirrored copy).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

INSTALLER = Path(__file__).resolve().parents[2] / "bootstrap" / "hos_install.sh"
EVIL = "removed-in-x\nsentinel"  # a name cannot contain "/", so the 2nd line is cwd-relative

# DOCUMENTS THE BUG (#2674): the pre-fix pipeline, kept only to prove the layout used
# below really deletes data outside the archive with the old code.
OLD_PIPELINE = (
    'ls -dt "$1"/removed-in-* 2>/dev/null | tail -n +3 '
    '| while IFS= read -r _old; do rm -rf "$_old"; done'
)


def _function_text() -> str:
    src = INSTALLER.read_text()
    m = re.search(r"^_hos_archive_retention\(\) \{.*?^\}$", src, re.S | re.M)
    assert m, "_hos_archive_retention not found at column 0 in hos_install.sh"
    return m.group(0)


def _run_retention(root, cwd, keep=2):
    return subprocess.run(
        [
            "bash",
            "-c",
            _function_text() + '; _hos_archive_retention "$1" "$2"',
            "_",
            str(root),
            str(keep),
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def _mkset(root: Path, name: str, mtime: int) -> Path:
    d = root / name
    d.mkdir()
    (d / "f.txt").write_text("x")
    os.utime(d, (mtime, mtime))
    return d


@pytest.fixture
def layout(tmp_path):
    """tmp/work/target/.hos-archive; cwd tmp/work/cwd holds the sentinel the old code deleted."""
    arch = tmp_path / "work" / "target" / ".hos-archive"
    arch.mkdir(parents=True)
    cwd = tmp_path / "work" / "cwd"
    cwd.mkdir()
    sentinel = cwd / "sentinel"
    sentinel.mkdir()
    (sentinel / "keep.txt").write_text("precious")
    return arch, cwd, sentinel


def _build_evil(arch: Path):
    _mkset(arch, "removed-in-v1", 1000)
    _mkset(arch, "removed-in-v2", 2000)
    _mkset(arch, "removed-in-v3", 3000)
    _mkset(arch, EVIL, 500)  # oldest: falls past the retention cut in the old code


def test_old_pipeline_deletes_sentinel_documents_bug(layout):
    if subprocess.run(["ls", "--version"], capture_output=True).returncode != 0:
        pytest.skip("needs GNU ls to reproduce the bug")
    arch, cwd, sentinel = layout
    _build_evil(arch)
    subprocess.run(["bash", "-c", OLD_PIPELINE, "_", str(arch)], cwd=cwd, check=True)
    assert not sentinel.exists(), "layout does not reproduce the #2674 bug"


def test_regression_sentinel_survives(layout):
    arch, cwd, sentinel = layout
    _build_evil(arch)
    r = _run_retention(arch, cwd)
    assert r.returncode == 0, r.stderr
    assert (sentinel / "keep.txt").read_text() == "precious"
    assert sorted(p.name for p in arch.iterdir()) == ["removed-in-v2", "removed-in-v3"]


def test_keeps_two_newest_of_four(tmp_path):
    for i in range(1, 5):
        _mkset(tmp_path, f"removed-in-v{i}", i * 1000)
    assert _run_retention(tmp_path, tmp_path).returncode == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["removed-in-v3", "removed-in-v4"]


@pytest.mark.parametrize("count", [0, 1, 2])
def test_two_or_fewer_sets_untouched(tmp_path, count):
    for i in range(count):
        _mkset(tmp_path, f"removed-in-v{i}", 1000 + i)
    assert _run_retention(tmp_path, tmp_path).returncode == 0
    assert len(list(tmp_path.iterdir())) == count


def test_symlinks_files_and_other_names_untouched(tmp_path):
    arch = tmp_path / "arch"
    arch.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    (external / "data.txt").write_text("data")
    for i in range(1, 4):
        _mkset(arch, f"removed-in-v{i}", i * 1000)
    link = arch / "removed-in-link"
    link.symlink_to(external)
    os.utime(link, (1, 1), follow_symlinks=False)
    rfile = arch / "removed-in-file"
    rfile.write_text("f")
    os.utime(rfile, (1, 1))
    (arch / "DO-NOT-USE.md").write_text("m")
    (arch / "other-dir").mkdir()
    os.utime(arch / "other-dir", (1, 1))

    assert _run_retention(arch, tmp_path).returncode == 0
    assert link.is_symlink()
    assert (external / "data.txt").read_text() == "data"
    assert rfile.read_text() == "f"
    assert (arch / "DO-NOT-USE.md").exists()
    assert (arch / "other-dir").is_dir()
    assert not (arch / "removed-in-v1").exists()
    assert (arch / "removed-in-v2").exists() and (arch / "removed-in-v3").exists()


def test_symlinked_archive_root_is_not_followed(tmp_path):
    target = tmp_path / "real"
    target.mkdir()
    for i in range(1, 5):
        _mkset(target, f"removed-in-v{i}", i * 1000)
    root = tmp_path / ".hos-archive"
    root.symlink_to(target)
    r = _run_retention(root, tmp_path)
    assert r.returncode == 0
    assert len(list(target.iterdir())) == 4


@pytest.mark.parametrize("suffix", ["/", "//"])
def test_symlinked_root_with_trailing_slash_not_followed(tmp_path, suffix):
    target = tmp_path / "real"
    target.mkdir()
    for i in range(1, 5):
        _mkset(target, f"removed-in-v{i}", i * 1000)
    root = tmp_path / ".hos-archive"
    root.symlink_to(target)
    r = _run_retention(str(root) + suffix, tmp_path)
    assert r.returncode == 0
    assert len(list(target.iterdir())) == 4


def test_empty_root_deletes_nothing(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    for i in range(1, 5):
        _mkset(work, f"removed-in-v{i}", i * 1000)
    assert _run_retention("", work).returncode == 0
    assert len(list(work.iterdir())) == 4


@pytest.mark.parametrize("keep", ["-1", "abc"])
def test_invalid_keep_deletes_nothing_and_fails(tmp_path, keep):
    for i in range(1, 5):
        _mkset(tmp_path, f"removed-in-v{i}", i * 1000)
    r = _run_retention(tmp_path, tmp_path, keep=keep)
    assert r.returncode == 2
    assert len(list(tmp_path.iterdir())) == 4


def test_static_guard_per_entry_lstat_is_guarded():
    # No portable way to make is_dir/stat raise mid-scan from another process
    # (entry vanishing is a race), so assert the guard is present in the source.
    text = _function_text()
    assert re.search(r"try:\s+if entry\.is_dir\(follow_symlinks=False\):", text)
    assert "except OSError" in text.split("for entry in it:")[1].split("sets.sort")[0]


def test_missing_root_exits_zero(tmp_path):
    assert _run_retention(tmp_path / "nope", tmp_path).returncode == 0


def test_static_guard_installer_uses_function():
    src = INSTALLER.read_text()
    assert 'ls -dt "$_arch_root"/removed-in-*' not in src
    assert '_hos_archive_retention "$_arch_root" 2' in src
    assert "python3 -I -" in _function_text()


def test_planted_shutil_in_cwd_is_not_imported(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    marker = tmp_path / "marker"
    (cwd / "shutil.py").write_text(f"open({str(marker)!r}, 'w').write('pwned')\n")
    arch = tmp_path / "arch"
    arch.mkdir()
    for i in range(1, 5):
        _mkset(arch, f"removed-in-v{i}", i * 1000)
    assert _run_retention(arch, cwd).returncode == 0
    assert not marker.exists()
    assert sorted(p.name for p in arch.iterdir()) == ["removed-in-v3", "removed-in-v4"]


def test_prefix_is_exactly_removed_in_dash(tmp_path):
    for i in range(1, 4):
        _mkset(tmp_path, f"removed-in-v{i}", i * 1000)
    near = _mkset(tmp_path, "removed-other", 1)
    assert _run_retention(tmp_path, tmp_path).returncode == 0
    assert near.is_dir()
    assert not (tmp_path / "removed-in-v1").exists()


def test_newer_symlink_does_not_consume_a_keep_slot(tmp_path):
    external = tmp_path / "external"
    external.mkdir()
    arch = tmp_path / "arch"
    arch.mkdir()
    for i in range(1, 4):
        _mkset(arch, f"removed-in-v{i}", i * 1000)
    link = arch / "removed-in-link"
    link.symlink_to(external)
    os.utime(link, (9000, 9000), follow_symlinks=False)
    assert _run_retention(arch, tmp_path).returncode == 0
    assert link.is_symlink()
    assert sorted(p.name for p in arch.iterdir()) == [
        "removed-in-link",
        "removed-in-v2",
        "removed-in-v3",
    ]


def test_equal_mtime_ties_break_by_name_ascending(tmp_path):
    names = [f"removed-in-{c}" for c in "hdfbgace"]
    for n in names:
        _mkset(tmp_path, n, 5000)
    assert _run_retention(tmp_path, tmp_path).returncode == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["removed-in-a", "removed-in-b"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permission bits")
def test_unremovable_set_warns_with_ascii_name_and_continues(tmp_path):
    bad = _mkset(tmp_path, EVIL, 100)
    inner = bad / "locked"
    inner.mkdir()
    (inner / "g.txt").write_text("x")
    inner.chmod(0o500)
    os.utime(bad, (100, 100))
    _mkset(tmp_path, "removed-in-v2", 200)
    _mkset(tmp_path, "removed-in-v3", 300)
    _mkset(tmp_path, "removed-in-v4", 50)
    try:
        r = _run_retention(tmp_path, tmp_path)
    finally:
        inner.chmod(0o700)
    assert r.returncode == 0
    assert "could not remove" in r.stderr
    assert ascii(EVIL) in r.stderr
    assert "\nsentinel" not in r.stderr
    assert not (tmp_path / "removed-in-v4").exists()
    assert (tmp_path / "removed-in-v2").exists() and (tmp_path / "removed-in-v3").exists()


def test_call_site_failure_is_nonfatal_warn():
    src = INSTALLER.read_text()
    assert '_hos_archive_retention "$_arch_root" 2 || warn "archive retention failed' in src


def test_keep_zero_is_valid_and_removes_every_set(tmp_path):
    for i in range(1, 4):
        _mkset(tmp_path, f"removed-in-v{i}", i * 1000)
    keepme = _mkset(tmp_path, "other-dir", 1)
    r = _run_retention(tmp_path, tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == [keepme.name]


def test_static_guard_per_entry_skip_is_reported_with_ascii_name():
    scan = _function_text().split("for entry in it:")[1].split("sets.sort")[0]
    assert "skipped %s: %s" in scan
    assert "ascii(entry.name)" in scan


def test_set_with_symlink_to_outside_dir_removes_link_not_target(tmp_path):
    arch = tmp_path / "arch"
    arch.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "sentinel.txt").write_text("precious")
    old = _mkset(arch, "removed-in-v1", 1000)
    (old / "dirlink").symlink_to(outside, target_is_directory=True)
    (old / "filelink").symlink_to(outside / "sentinel.txt")
    os.utime(old, (1000, 1000))
    _mkset(arch, "removed-in-v2", 2000)
    _mkset(arch, "removed-in-v3", 3000)
    r = _run_retention(arch, tmp_path)
    assert r.returncode == 0, r.stderr
    assert not old.exists()
    assert (outside / "sentinel.txt").read_text() == "precious"
    assert sorted(p.name for p in arch.iterdir()) == ["removed-in-v2", "removed-in-v3"]


def test_nested_set_is_fully_removed(tmp_path):
    old = _mkset(tmp_path, "removed-in-v1", 1000)
    deep = old / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (deep / "x.txt").write_text("x")
    (old / "a" / "y.txt").write_text("y")
    (old / "a" / "empty").mkdir()
    os.utime(old, (1000, 1000))
    _mkset(tmp_path, "removed-in-v2", 2000)
    _mkset(tmp_path, "removed-in-v3", 3000)
    r = _run_retention(tmp_path, tmp_path)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["removed-in-v2", "removed-in-v3"]


def test_static_guard_deletion_is_fd_anchored():
    # A swap between check and delete cannot be injected deterministically across the
    # bash/python boundary (no sleep-based test by design), so guard the construction.
    text = _function_text()
    for needle in ("O_NOFOLLOW", "dir_fd="):
        assert needle in text, needle
    assert "os.fwalk" not in text
    assert "shutil" not in _python_body()
    # The set and nested opens share dir_flags; the root open spells O_NONBLOCK itself.
    assert "O_NONBLOCK" in text
    assert len(re.findall(r"os\.open\(", _python_body())) == 3
    assert _python_body().count("dir_flags") >= 3
    assert "shutil.rmtree(" not in text
    assert "os.path.join(root" not in text
    assert "os.path.islink" not in text
    assert "os.scandir(root_fd)" in text
    assert "os.scandir(dfd)" in text


def test_fifo_named_like_a_set_never_blocks_retention(tmp_path):
    _mkset(tmp_path, "removed-in-v1", 1000)
    os.mkfifo(tmp_path / "removed-in-fifo")
    r = subprocess.run(
        [
            "bash",
            "-c",
            _function_text() + '; _hos_archive_retention "$1" 0',
            "_",
            str(tmp_path),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["removed-in-fifo"]


def _python_body() -> str:
    m = re.search(r"<<'PYEOF'\n(.*?)\nPYEOF\n", _function_text() + "\n", re.S)
    assert m, "python heredoc not found"
    return m.group(1)


def _run_body_with_prelude(prelude: str, root, keep=2):
    code = prelude + "\nimport sys\nexec(compile(sys.argv.pop(1), 'retention', 'exec'))\n"
    return subprocess.run(
        ["python3", "-I", "-c", code, _python_body(), str(root), str(keep)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_archive_root_that_is_a_regular_file_is_skipped_cleanly(tmp_path):
    f = tmp_path / "not-a-dir"
    f.write_text("x")
    r = _run_retention(f, tmp_path)
    assert r.returncode == 0, r.stderr
    assert "skipped" in r.stderr
    assert "Traceback" not in r.stderr
    assert f.read_text() == "x"


def test_filesystem_root_is_not_treated_as_empty_root(tmp_path):
    # "/" must keep its separator (rstrip would empty it); an absurd keep guarantees nothing is removed.
    r = _run_retention("/", tmp_path, keep=10**9)
    assert r.returncode == 0, r.stderr
    assert "root is empty" not in r.stderr


def test_missing_dir_fd_support_skips_with_exit_zero_and_deletes_nothing(tmp_path):
    _mkset(tmp_path, "removed-in-v1", 1000)
    _mkset(tmp_path, "removed-in-v2", 2000)
    r = _run_body_with_prelude("import os\nos.supports_fd.discard(os.scandir)", tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert "dir_fd support is unavailable" in r.stderr
    assert len(list(tmp_path.iterdir())) == 2


def test_each_required_dir_fd_primitive_is_checked(tmp_path):
    _mkset(tmp_path, "removed-in-v1", 1000)
    for fn in ("open", "unlink", "rmdir"):
        r = _run_body_with_prelude(
            f"import os\nos.supports_dir_fd.discard(os.{fn})", tmp_path, keep=0
        )
        assert r.returncode == 0, (fn, r.stderr)
        assert "dir_fd support is unavailable" in r.stderr, fn
        assert (tmp_path / "removed-in-v1").exists(), fn


def test_static_guard_set_open_is_nofollow_and_directory_only():
    # The set open races with a swap that cannot be injected deterministically; pin the flags.
    text = _function_text()
    m = re.search(r"dir_flags = (.*)", text)
    assert m, "dir_flags not found"
    for flag in ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK", "O_RDONLY"):
        assert f"os.{flag}" in m.group(1), flag
    assert "os.open(name, dir_flags, dir_fd=root_fd)" in text
    assert "os.open(child_name, dir_flags, dir_fd=dfd)" in text


def test_set_fd_is_closed_so_many_sets_do_not_exhaust_descriptors(tmp_path):
    for i in range(40):
        _mkset(tmp_path, f"removed-in-v{i:02d}", 1000 + i)
    r = subprocess.run(
        [
            "bash",
            "-c",
            "ulimit -n 30; " + _function_text() + '; _hos_archive_retention "$1" 0',
            "_",
            str(tmp_path),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert list(tmp_path.iterdir()) == [], r.stderr


_SWAP_PRELUDE = """
import os
_real_open = os.open
_done = []
def _open(path, flags, mode=0o777, *, dir_fd=None):
    if dir_fd is not None and path == {trigger!r} and not _done:
        _done.append(1)
        {action}
    return _real_open(path, flags, mode, dir_fd=dir_fd)
os.open = _open
os.supports_dir_fd.add(_open)
"""


def test_set_swapped_for_decoy_after_scan_is_skipped(tmp_path):
    arch = tmp_path / "arch"
    arch.mkdir()
    _mkset(arch, "removed-in-v1", 1000)
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "sentinel.txt").write_text("precious")
    action = (
        f"os.rename({str(arch / 'removed-in-v1')!r}, {str(tmp_path / 'away')!r}); "
        f"os.rename({str(decoy)!r}, {str(arch / 'removed-in-v1')!r})"
    )
    prelude = _SWAP_PRELUDE.format(trigger="removed-in-v1", action=action)
    r = _run_body_with_prelude(prelude, arch, keep=0)
    assert r.returncode == 0, r.stderr
    assert "changed since scan" in r.stderr
    assert "'removed-in-v1'" in r.stderr
    assert (arch / "removed-in-v1" / "sentinel.txt").read_text() == "precious"
    assert (tmp_path / "away" / "f.txt").exists()


def test_nested_dir_swapped_for_fifo_does_not_hang(tmp_path):
    arch = tmp_path / "arch"
    arch.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "sentinel.txt").write_text("precious")
    s = _mkset(arch, "removed-in-v1", 1000)
    (s / "sub").mkdir()
    action = f"os.rmdir({str(s / 'sub')!r}); os.mkfifo({str(s / 'sub')!r})"
    prelude = _SWAP_PRELUDE.format(trigger="sub", action=action)
    r = _run_body_with_prelude(prelude, arch, keep=0)
    assert r.returncode == 0, r.stderr
    assert "could not remove" in r.stderr
    assert (outside / "sentinel.txt").read_text() == "precious"
    assert (s / "sub").exists()


def test_pythonpath_sitecustomize_is_not_run(tmp_path):
    hook = tmp_path / "hook"
    hook.mkdir()
    marker = tmp_path / "marker"
    (hook / "sitecustomize.py").write_text(f"open({str(marker)!r}, 'w').write('pwned')\n")
    arch = tmp_path / "arch"
    arch.mkdir()
    for i in range(1, 5):
        _mkset(arch, f"removed-in-v{i}", i * 1000)
    r = subprocess.run(
        [
            "bash",
            "-c",
            _function_text() + '; _hos_archive_retention "$1" 2',
            "_",
            str(arch),
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(hook)},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert not marker.exists()
    assert sorted(p.name for p in arch.iterdir()) == ["removed-in-v3", "removed-in-v4"]


def test_nested_dir_swapped_for_decoy_directory_is_not_cleared(tmp_path):
    arch = tmp_path / "arch"
    arch.mkdir()
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "sentinel.txt").write_text("precious")
    s = _mkset(arch, "removed-in-v1", 1000)
    (s / "sub").mkdir()
    action = (
        f"os.rename({str(s / 'sub')!r}, {str(tmp_path / 'away')!r}); "
        f"os.rename({str(decoy)!r}, {str(s / 'sub')!r})"
    )
    prelude = _SWAP_PRELUDE.format(trigger="sub", action=action)
    r = _run_body_with_prelude(prelude, arch, keep=0)
    assert r.returncode == 0, r.stderr
    assert "directory changed during removal" in r.stderr
    assert (s / "sub" / "sentinel.txt").read_text() == "precious"


_DEV_PRELUDE = """
import os, types
_real_fstat = os.fstat
_calls = []
def _fstat(fd):
    r = _real_fstat(fd)
    _calls.append(1)
    if len(_calls) > {skip}:
        return types.SimpleNamespace(st_dev=r.st_dev + 1, st_ino=r.st_ino)
    return r
os.fstat = _fstat
"""


def test_set_with_changed_device_but_same_inode_is_skipped(tmp_path):
    _mkset(tmp_path, "removed-in-v1", 1000)
    r = _run_body_with_prelude(_DEV_PRELUDE.format(skip=0), tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert "changed since scan" in r.stderr
    assert (tmp_path / "removed-in-v1" / "f.txt").exists()


def test_nested_dir_with_changed_device_but_same_inode_is_not_cleared(tmp_path):
    s = _mkset(tmp_path, "removed-in-v1", 1000)
    (s / "sub").mkdir()
    (s / "sub" / "g.txt").write_text("x")
    r = _run_body_with_prelude(_DEV_PRELUDE.format(skip=1), tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert "directory changed during removal" in r.stderr
    assert (s / "sub" / "g.txt").exists()


def test_child_fd_is_closed_so_many_subdirs_do_not_exhaust_descriptors(tmp_path):
    s = _mkset(tmp_path, "removed-in-v1", 1000)
    for i in range(40):
        (s / f"sub{i:02d}").mkdir()
    r = subprocess.run(
        [
            "bash",
            "-c",
            "ulimit -n 30; " + _function_text() + '; _hos_archive_retention "$1" 0',
            "_",
            str(tmp_path),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert list(tmp_path.iterdir()) == [], r.stderr


def test_pathologically_deep_set_is_reported_not_crashed(tmp_path):
    s = _mkset(tmp_path, "removed-in-v1", 1000)
    os.makedirs(s / "/".join(["d"] * 150))
    _mkset(tmp_path, "removed-in-v0", 500)
    prelude = "import sys\nsys.setrecursionlimit(80)\n"
    r = _run_body_with_prelude(prelude, tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert "Traceback" not in r.stderr
    assert "could not remove 'removed-in-v1'" in r.stderr
    assert not (tmp_path / "removed-in-v0").exists()


_SCAN_PRELUDE = """
import os, types
_real_scandir = os.scandir
_done = []
class _Scan:
    def __init__(self, target):
        self._it = _real_scandir(target)
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self._it.close()
    def __iter__(self):
        for e in self._it:
            yield self._wrap(e)
        if {trigger!r} in _seen and not _done:
            _done.append(1)
            {action}
    def _wrap(self, e):
        _seen.add(e.name)
        if e.name != {devname!r}:
            return e
        class _E:
            name = e.name
            is_dir = staticmethod(e.is_dir)
            @staticmethod
            def stat(follow_symlinks=True):
                r = e.stat(follow_symlinks=follow_symlinks)
                return types.SimpleNamespace(
                    st_dev=r.st_dev + {devshift}, st_ino=r.st_ino, st_mtime=r.st_mtime)
        return _E
_seen = set()
os.scandir = lambda t: _Scan(t)
os.supports_fd.add(os.scandir)
"""


def _scan_prelude(trigger="", action="pass", devname="", devshift=0):
    return _SCAN_PRELUDE.format(trigger=trigger, action=action, devname=devname, devshift=devshift)


def test_child_swapped_between_scan_and_open_is_refused(tmp_path):
    # Identity is captured while scanning, so a swap after the listing (before the open)
    # is caught; a lazily-taken lstat would adopt the decoy's identity and clear it.
    arch = tmp_path / "arch"
    arch.mkdir()
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "sentinel.txt").write_text("precious")
    s = _mkset(arch, "removed-in-v1", 1000)
    (s / "sub").mkdir()
    action = (
        f"os.rename({str(s / 'sub')!r}, {str(tmp_path / 'away')!r}); "
        f"os.rename({str(decoy)!r}, {str(s / 'sub')!r})"
    )
    r = _run_body_with_prelude(_scan_prelude(trigger="sub", action=action), arch, keep=0)
    assert r.returncode == 0, r.stderr
    assert "directory changed during removal" in r.stderr
    assert (s / "sub" / "sentinel.txt").read_text() == "precious"


def test_root_open_is_nonblocking(tmp_path):
    prelude = """
import os, sys
_real_open = os.open
def _open(path, flags, mode=0o777, *, dir_fd=None):
    if dir_fd is None:
        print("ROOTFLAGS=%d" % flags, file=sys.stderr)
    return _real_open(path, flags, mode, dir_fd=dir_fd)
os.open = _open
os.supports_dir_fd.add(_open)
"""
    r = _run_body_with_prelude(prelude, tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    m = re.search(r"ROOTFLAGS=(\d+)", r.stderr)
    assert m, r.stderr
    assert int(m.group(1)) & os.O_NONBLOCK


def test_child_directory_on_another_device_is_refused_not_removed(tmp_path):
    s = _mkset(tmp_path, "removed-in-v1", 1000)
    (s / "sub").mkdir()
    (s / "sub" / "g.txt").write_text("x")
    r = _run_body_with_prelude(_scan_prelude(devname="sub", devshift=1), tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert "could not remove 'removed-in-v1'" in r.stderr
    assert "mount point" in r.stderr
    assert (s / "sub" / "g.txt").exists()


def test_surplus_set_on_another_device_is_refused_not_removed(tmp_path):
    _mkset(tmp_path, "removed-in-v1", 1000)
    _mkset(tmp_path, "removed-in-v0", 500)
    r = _run_body_with_prelude(_scan_prelude(devname="removed-in-v1", devshift=1), tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert "could not remove 'removed-in-v1'" in r.stderr
    assert "mount point" in r.stderr
    assert (tmp_path / "removed-in-v1" / "f.txt").exists()
    assert not (tmp_path / "removed-in-v0").exists()


def test_scan_time_stat_failure_aborts_set_before_any_deletion(tmp_path):
    # A child whose lstat fails during the scan (it vanished or was swapped) must fail the
    # whole set closed: nothing in the set is removed, rather than clearing the siblings.
    s = _mkset(tmp_path, "removed-in-v1", 1000)
    (s / "sub").mkdir()
    (s / "sub" / "g.txt").write_text("x")
    (s / "sibling.txt").write_text("keep")
    prelude = """
import os
_real_scandir = os.scandir
class _Scan:
    def __init__(self, target):
        self._it = _real_scandir(target)
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self._it.close()
    def __iter__(self):
        for e in self._it:
            yield _wrap(e)
def _wrap(e):
    if e.name != "sub":
        return e
    class _E:
        name = e.name
        is_dir = staticmethod(e.is_dir)
        @staticmethod
        def stat(follow_symlinks=True):
            raise FileNotFoundError("vanished")
    return _E
os.scandir = lambda t: _Scan(t)
os.supports_fd.add(os.scandir)
"""
    r = _run_body_with_prelude(prelude, tmp_path, keep=0)
    assert r.returncode == 0, r.stderr
    assert "could not remove 'removed-in-v1'" in r.stderr
    assert (s / "sibling.txt").read_text() == "keep"
    assert (s / "sub" / "g.txt").exists()
