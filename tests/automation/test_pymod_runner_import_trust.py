"""#2429 S3 (CWE-427): a privileged hos-cron Python process never resolves an import from an
untracked or untrusted location (design: docs/v0.7.0/TD-2429-S3-tracked-only-imports.md).

Three layers, none of which names a module to protect:

- S-1..S-3: a harness runs real entry points through bin/lib/pymod_runner.py and asserts the
  import machinery's state (sys.path, meta_path, loaded modules) from the inside.
- S-4: a finder/hook property table over a committed fake root, each row planting something
  untracked (or tracked-but-tampered) and requiring refusal with a sentinel that must not run.
- D-1/D-2: the real `scripts/` tree is run through the runner and every lookup and code read is
  checked against the tracked set; every name that was looked up and not found is then planted
  as untracked files and the run repeated, which must change nothing.

The runner installs a permanent audit hook, so every run is a subprocess.
"""

from __future__ import annotations

import glob
import inspect
import json
import marshal
import os
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import Any, cast

import pytest

from scripts.automation.lib import overseer_second_review as osr
from scripts.automation.lib import untracked_code
from tests.automation.test_hos_cron_isolated_python import (
    _GIT_CLEAN_ENV,
    _anchor,
    _commit,
    _git,
    _init_repo,
)

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "bin" / "lib" / "pymod_runner.py"
HOS_CRON = REPO / "bin" / "hos-cron"
UNTRACKED_CODE = REPO / "scripts" / "automation" / "lib" / "untracked_code.py"

SENTINEL = "import os\nopen(os.environ['HOS_MARK'], 'a').write('x')\nprint('planted-ran')\n"

_PROBE = """\
import importlib, sys
try:
    m = importlib.import_module(sys.argv[1])
except BaseException as e:
    print("ERR", type(e).__name__, str(e)[:200])
else:
    print("OK", getattr(m, "VALUE", None), getattr(m, "__file__", None))
"""

_BYNAME = """\
import importlib.util, sys
name = sys.argv[2]
try:
    spec = importlib.util.spec_from_file_location(name, sys.argv[1])
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
except BaseException as e:
    print("ERR", type(e).__name__, str(e)[:200])
else:
    print("OK")
print("in_modules", name in sys.modules)
"""

_OPENER = """\
import json, os, sys
res = {}
for label, fn in (
    ("open_r", lambda p: open(p).close()),
    ("open_rb", lambda p: open(p, "rb").close()),
    ("open_a", lambda p: open(p, "a").close()),
    ("os_open", lambda p: os.close(os.open(p, os.O_RDONLY))),
):
    for p in sys.argv[1:]:
        try:
            fn(p)
            res[label + ":" + os.path.basename(p)] = "ok"
        except BaseException as e:
            res[label + ":" + os.path.basename(p)] = type(e).__name__
print(json.dumps(res))
"""

_PASSTHROUGH = """\
import json, os, subprocess, sys
res = {"listdir": len(os.listdir(sys.argv[1])) > 0}
res["subprocess"] = subprocess.run(["true"], check=False).returncode
fd = os.open(sys.argv[2], os.O_RDONLY)
with open(fd, "rb") as fh:
    res["fd_open"] = len(fh.read()) > 0
print(json.dumps(res))
"""

_BOOM = """\
import os, sys
for label, fn in (
    ("open_boom", lambda: open(os.path.join(sys.argv[1], "BOOM.py")).close()),
    ("open_plain", lambda: open(os.path.join(sys.argv[1], "absent_plain.txt")).close()),
    ("listdir_boom", lambda: os.listdir(os.path.join(sys.argv[1], "BOOM"))),
):
    try:
        fn()
        print(label, "ok")
    except BaseException as e:
        print(label, type(e).__name__)
"""

_ROOTPATH_PROBE = """\
import importlib, sys
sys.path.insert(0, sys.argv[2])  # what the tracked CLIs do with the repo root
try:
    m = importlib.import_module(sys.argv[1])
except BaseException as e:
    print("ERR", type(e).__name__)
else:
    print("OK", getattr(m, "__file__", None))
"""

_DLOPENER = """\
import ctypes, pathlib, sys
res = {}
for arg in sys.argv[1:]:
    path = arg[5:] if arg.startswith("PATH:") else arg
    try:
        ctypes.CDLL(pathlib.Path(path) if arg.startswith("PATH:") else path)
        res[arg] = "ok"
    except BaseException as e:
        res[arg] = type(e).__name__
print(__import__("json").dumps(res))
"""

_MARK = "import os\nopen(os.environ['HOS_MARK'], 'a').write('x')\n"

# One harness, run as `python3 -I harness.py <runner> <out.json> <mode> <root> <anchor> <module> ...`.
_HARNESS = r"""
import importlib.machinery, importlib.util, json, os, sys, sysconfig

runner_path, out_path, mode = sys.argv[1:4]
top = sys.argv[6].partition(".")[0]  # the runner rewrites sys.argv
spec = importlib.util.spec_from_file_location("pymod_runner_h", runner_path)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
root = os.path.realpath(sys.argv[4])
rootp = root + "/"
suffixes = tuple(importlib.machinery.all_suffixes()) + (".pyc", ".pyo")
rec = {"opens": [], "import_files": [], "lookups": []}
snap = {"rec": rec}
realpath, fsdecode, fspath = os.path.realpath, os.fsdecode, os.fspath


def rec_hook(event, args):
    try:
        if event == "open" and not isinstance(args[0], int):
            p = realpath(fsdecode(fspath(args[0])))
            if p.startswith(rootp) and p.endswith(suffixes):
                rec["opens"].append(p[len(rootp):])
        elif event == "import" and isinstance(args[1], str):
            p = realpath(args[1])
            if p.startswith(rootp):
                rec["import_files"].append(p[len(rootp):])
    except Exception:
        pass


class Recorder:
    def find_spec(self, name, path=None, target=None):
        rec["lookups"].append(name)
        return None


real_run = r.runpy.run_module


def wrapped(module, **kw):
    snap["meta_path"] = [
        {
            "type": type(f).__name__,
            "file": getattr(sys.modules.get(type(f).__module__), "__file__", None),
        }
        for f in sys.meta_path
    ]
    snap["sys_path"] = list(sys.path)
    snap["prefixes"] = [sys.prefix, sys.base_prefix]
    snap["stdlib_roots"] = sorted(
        {sysconfig.get_path(n) for n in ("stdlib", "platstdlib", "purelib", "platlib")}
        | {sys.base_prefix, sys.prefix}
    )
    snap["cwd"] = os.getcwd()
    sys.meta_path.insert(0, Recorder())
    # Added after the runner's hook, so it sees only the events that hook let through.
    sys.addaudithook(rec_hook)
    try:
        return real_run(module, **kw)
    finally:
        mods = []
        for name, m in list(sys.modules.items()):
            f = getattr(m, "__file__", None)
            if isinstance(f, str) and realpath(f).startswith(rootp):
                path = getattr(m, "__path__", None)
                mods.append(
                    {
                        "name": name,
                        "file": realpath(f)[len(rootp):],
                        "loader": type(getattr(m, "__loader__", None)).__name__,
                        "path": None if path is None else list(path),
                    }
                )
        snap["modules"] = mods
        snap["all_modules"] = sorted(sys.modules)
        snap["top_packages"] = {
            n: (None if getattr(m, "__path__", None) is None else list(m.__path__))
            for n, m in list(sys.modules.items())
            if n == top or n.startswith(top + ".")
        }


if mode == "boom":
    real_rp = os.path.realpath

    def boom_rp(p, *a, **k):
        if "BOOM" in os.fspath(p):
            raise RuntimeError("boom")
        return real_rp(p, *a, **k)

    os.path.realpath = boom_rp
    rc = r.main(sys.argv[4:])
else:
    r.runpy.run_module = wrapped
    rc = 0
    try:
        rc = r.main(sys.argv[4:])
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        with open(out_path, "w") as fh:
            json.dump(snap, fh)
sys.exit(rc)
"""


def _env(tmp: Path, **extra) -> dict:
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "HOS_MARK": str(tmp / "mark")}
    env.update(extra)
    return env


def _run_runner(root: Path, module: str, *args: str, anchor=None, env=None, python=None, cwd=None):
    anchor = _anchor(root) if anchor is None else anchor
    return subprocess.run(
        [python or sys.executable, "-I", str(RUNNER), str(root), anchor, module, *args],
        cwd=cwd or root,
        env=env if env is not None else _env(root.parent),
        capture_output=True,
        text=True,
        timeout=120,
    )


def _run_harness(tmp: Path, root: Path, module: str, *args: str, mode="snapshot", anchor=None):
    harness = tmp / "harness.py"
    harness.write_text(_HARNESS)
    out = tmp / f"snap-{len(list(tmp.glob('snap-*.json')))}.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(harness),
            str(RUNNER),
            str(out),
            mode,
            str(root),
            _anchor(root) if anchor is None else anchor,
            module,
            *args,
        ],
        cwd=root,
        env=_env(tmp),
        capture_output=True,
        text=True,
        timeout=180,
    )
    snap = json.loads(out.read_text()) if out.exists() else None
    return proc, snap


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _first_line(proc) -> str:
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, proc.stdout + proc.stderr
    return lines[0]


@pytest.fixture
def croot(tmp_path):
    """A committed fake root: tracked probes, a tracked module, a tracked package, and data."""
    root = tmp_path / "root"
    _write(root, "pkg/__init__.py", "")
    _write(root, "pkg/probe.py", _PROBE)
    _write(root, "pkg/byname.py", _BYNAME)
    _write(root, "pkg/opener.py", _OPENER)
    _write(root, "pkg/passthrough.py", _PASSTHROUGH)
    _write(root, "pkg/boom.py", _BOOM)
    _write(root, "pkg/rootprobe.py", _ROOTPATH_PROBE)
    _write(root, "pkg/dlopener.py", _DLOPENER)
    _write(root, "pkg/mark.py", _MARK)
    _write(root, "pkg/tracked_mod.py", "VALUE = 'tracked'\n")
    _write(root, "pkg/CaseMod.py", "VALUE = 'tracked'\n")
    _write(root, "pkg/cached.py", "VALUE = 'tracked'\n")
    _write(root, "pkg/link_target.py", "VALUE = 'tracked'\n")
    _write(root, "pkg/real/__init__.py", "")
    _write(root, "pkg/real/x.py", "VALUE = 'tracked'\n")
    _write(root, "data.json", "{}\n")
    (root / "pkg" / "link_tracked.py").symlink_to("link_target.py")
    _init_repo(root)
    _commit(root)
    return root


def _mark(root: Path) -> Path:
    return root.parent / "mark"


def _expect_refused(root: Path, name: str, **kw):
    proc = _run_runner(root, "pkg.probe", name, **kw)
    line = _first_line(proc)
    assert line.startswith("ERR "), proc.stdout + proc.stderr
    assert not _mark(root).exists(), "an untracked file ran with the runner's credentials"
    return line


# --------------------------------------------------------------------------------------------
# S-4: finder and hook property table
# --------------------------------------------------------------------------------------------
class TestFinderRefusals:
    def test_control_a_tracked_module_imports(self, croot):
        proc = _run_runner(croot, "pkg.probe", "pkg.tracked_mod")
        assert _first_line(proc) == f"OK tracked {croot}/pkg/tracked_mod.py"

    def test_untracked_module(self, croot):
        _write(croot, "pkg/plant1.py", SENTINEL)
        assert "ModuleNotFoundError" in _expect_refused(croot, "pkg.plant1")

    def test_untracked_package_next_to_a_tracked_module_loses(self, croot):
        _write(croot, "pkg/tracked_mod/__init__.py", SENTINEL)
        proc = _run_runner(croot, "pkg.probe", "pkg.tracked_mod")
        assert _first_line(proc) == f"OK tracked {croot}/pkg/tracked_mod.py"
        assert not _mark(croot).exists()

    def test_untracked_package_that_shadows_nothing(self, croot):
        _write(croot, "pkg/newpkg/__init__.py", SENTINEL)
        _write(croot, "pkg/newpkg/sub.py", SENTINEL)
        _expect_refused(croot, "pkg.newpkg")
        _expect_refused(croot, "pkg.newpkg.sub")

    def test_untracked_namespace_directory(self, croot):
        _write(croot, "pkg/nsdir/inner.py", SENTINEL)
        _expect_refused(croot, "pkg.nsdir")
        _expect_refused(croot, "pkg.nsdir.inner")

    def test_file_staged_but_not_committed(self, croot):
        _write(croot, "pkg/staged.py", SENTINEL)
        _git(croot, "add", "pkg/staged.py")
        _expect_refused(croot, "pkg.staged")

    def test_file_committed_on_top_of_the_anchor_is_refused_and_the_control_runs(self, croot):
        anchor = _anchor(croot)
        _write(croot, "pkg/newer.py", SENTINEL)
        _commit(croot, "pkg/newer.py")
        _expect_refused(croot, "pkg.newer", anchor=anchor)
        # Control: with HEAD as the anchor the same file is tracked, so it runs (the test has teeth).
        proc = _run_runner(croot, "pkg.probe", "pkg.newer", anchor=_anchor(croot))
        assert "planted-ran" in proc.stdout and _mark(croot).exists()

    def test_tracked_symlink_to_a_tracked_target(self, croot):
        assert "OK" not in _expect_refused(croot, "pkg.link_tracked")

    def test_tracked_symlink_to_an_untracked_target(self, croot):
        _write(croot, "pkg/untracked_target.py", SENTINEL)
        (croot / "pkg" / "link_untracked.py").symlink_to("untracked_target.py")
        _commit(croot, "pkg/link_untracked.py")
        _expect_refused(croot, "pkg.link_untracked")
        _expect_refused(croot, "pkg.untracked_target")

    def test_tracked_file_swapped_for_a_symlink_to_another_tracked_file(self, croot):
        """Both ends are tracked .py files, so only the finder's own path check refuses it."""
        victim = croot / "pkg" / "tracked_mod.py"
        victim.unlink()
        victim.symlink_to("link_target.py")
        _expect_refused(croot, "pkg.tracked_mod")

    def test_symlinked_parent_directory(self, croot):
        (croot / "pkg" / "real").rename(croot / "pkg" / "real_orig")
        _write(croot, "evil/__init__.py", SENTINEL)
        _write(croot, "evil/x.py", SENTINEL)
        (croot / "pkg" / "real").symlink_to("../evil")
        _expect_refused(croot, "pkg.real.x")

    def test_sourceless_pyc(self, croot):
        import py_compile

        src = _write(croot, "pkg/gone_src.py", SENTINEL)
        py_compile.compile(str(src), cfile=str(croot / "pkg" / "gone.pyc"))
        src.unlink()
        _expect_refused(croot, "pkg.gone")

    def test_extension_file_is_never_a_module(self, croot):
        ext = _some_extension()
        shutil.copy(ext, croot / "pkg" / "ext_plant.so")
        _expect_refused(croot, "pkg.ext_plant")

    def test_case_variant_name_does_not_resolve(self, croot):
        if (croot / "pkg" / "casemod.py").exists():
            pytest.skip("case-insensitive filesystem")
        (croot / "pkg" / "casemod.py").write_text(SENTINEL)
        _expect_refused(croot, "pkg.casemod")

    def test_poisoned_bytecode_cache_is_not_read(self, croot, tmp_path):
        src = croot / "pkg" / "cached.py"
        st = src.stat()
        code = compile(SENTINEL, str(src), "exec")
        import importlib.util

        pyc = Path(importlib.util.cache_from_source(str(src)))
        pyc.parent.mkdir(parents=True, exist_ok=True)
        header = (
            importlib.util.MAGIC_NUMBER
            + (0).to_bytes(4, "little")
            + (int(st.st_mtime) & 0xFFFFFFFF).to_bytes(4, "little")
            + (st.st_size & 0xFFFFFFFF).to_bytes(4, "little")
        )
        pyc.write_bytes(header + marshal.dumps(code))
        proc = _run_runner(croot, "pkg.probe", "pkg.cached")
        assert _first_line(proc) == f"OK tracked {croot}/pkg/cached.py"
        assert not _mark(croot).exists()
        # Control: a default import of the same tree accepts the poisoned cache.
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                f"import sys; sys.path.insert(0, {str(croot)!r}); import pkg.cached",
            ],
            env=_env(tmp_path),
            check=True,
            capture_output=True,
        )
        assert _mark(
            croot
        ).exists(), "the poisoned .pyc did not work as a plant; the test is vacuous"


def _some_extension() -> Path:
    dyn = Path(sysconfig.get_path("platstdlib")) / "lib-dynload"
    exts = sorted(dyn.glob("*.so"))
    if not exts:
        pytest.skip("no lib-dynload extension on this interpreter")
    return next((e for e in exts if e.name.startswith("_bz2")), exts[0])


def _any_shared_object() -> Path:
    """Any loadable shared object: the refusal tests never need it to be a python extension."""
    found = sorted(
        p
        for pattern in (
            "/usr/lib/python3*/lib-dynload/*.so",
            "/lib/*-linux-gnu/libm.so.6",
            "/usr/lib/*-linux-gnu/libm.so.6",
            "/lib*/libm.so.6",
            "/usr/lib*/libm.so.6",
            "/usr/lib/libSystem.B.dylib",
        )
        for p in map(Path, glob.glob(pattern))
    )
    if not found:
        pytest.skip("no shared object found on this host")
    return found[0]


class TestHookRefusals:
    def _byname(self, root, path, name="hosplant"):
        proc = _run_runner(root, "pkg.byname", str(path), name)
        return proc.stdout

    def test_by_path_load_of_an_untracked_py(self, croot):
        plant = _write(croot, "pkg/plant_by_path.py", SENTINEL)
        out = self._byname(croot, plant)
        assert "ERR PermissionError" in out and "in_modules False" in out
        assert not _mark(croot).exists()

    def test_by_path_load_of_a_tracked_py_works(self, croot):
        out = self._byname(croot, croot / "pkg" / "tracked_mod.py")
        assert "OK" in out

    def test_by_path_load_of_an_untracked_extension_is_an_import_error(self, croot):
        plant = croot / "pkg" / "plant_ext.so"
        shutil.copy(_some_extension(), plant)
        out = self._byname(croot, plant, name="_bz2")
        assert "ERR ImportError" in out and "hos-pymod: refused" in out, out
        assert "in_modules False" in out

    def test_open_is_mode_agnostic_and_limited_to_code_suffixes(self, croot):
        plant = _write(croot, "pkg/plant_open.py", "x = 1\n")
        note = _write(croot, "pkg/note.json", "{}\n")
        proc = _run_runner(croot, "pkg.opener", str(plant), str(note), str(croot / "data.json"))
        res = json.loads(_first_line(proc))
        for label in ("open_r", "open_rb", "open_a", "os_open"):
            assert res[f"{label}:plant_open.py"] == "PermissionError", res
            assert res[f"{label}:note.json"] == "ok", res
            assert res[f"{label}:data.json"] == "ok", res

    def test_untracked_pyc_and_so_opens_are_refused(self, croot):
        pyc = _write(croot, "pkg/stray.pyc", "x")
        so = _write(croot, "pkg/stray.so", "x")
        proc = _run_runner(croot, "pkg.opener", str(pyc), str(so))
        res = json.loads(_first_line(proc))
        assert set(res.values()) == {"PermissionError"}, res

    def test_a_tracked_py_may_be_read(self, croot):
        proc = _run_runner(croot, "pkg.opener", str(croot / "pkg" / "tracked_mod.py"))
        res = json.loads(_first_line(proc))
        assert res["open_r:tracked_mod.py"] == "ok" and res["open_rb:tracked_mod.py"] == "ok"

    def test_other_events_and_int_fds_pass_through(self, croot):
        proc = _run_runner(croot, "pkg.passthrough", str(croot), str(croot / "data.json"))
        assert json.loads(_first_line(proc)) == {"listdir": True, "subprocess": 0, "fd_open": True}

    # -- symlinks under the root (security MF-1): the lexical path is what python opens ----------
    def _outside(self, croot, name="outside"):
        out = croot.parent / name
        out.mkdir()
        return out

    def test_a_symlinked_directory_to_outside_is_not_importable_by_name(self, croot):
        outside = self._outside(croot)
        _write(outside, "csv/__init__.py", SENTINEL)
        (croot / "csv").symlink_to(outside / "csv", target_is_directory=True)
        proc = _run_runner(croot, "pkg.rootprobe", "csv", str(croot))
        assert _first_line(proc).startswith("ERR "), proc.stdout + proc.stderr
        assert not _mark(croot).exists(), "a symlinked package ran with the runner's credentials"

    def test_a_symlinked_py_to_outside_is_not_importable_by_name(self, croot):
        outside = self._outside(croot)
        _write(outside, "x.py", SENTINEL)
        (croot / "msvcrt.py").symlink_to(outside / "x.py")
        proc = _run_runner(croot, "pkg.rootprobe", "msvcrt", str(croot))
        assert _first_line(proc).startswith("ERR "), proc.stdout + proc.stderr
        assert not _mark(croot).exists()

    def test_a_symlinked_py_to_outside_is_refused_by_path_and_by_open(self, croot):
        outside = self._outside(croot)
        target = _write(outside, "x.py", SENTINEL)
        link = croot / "pkg" / "linked.py"
        link.symlink_to(target)
        assert "ERR PermissionError" in self._byname(croot, link)
        res = json.loads(_first_line(_run_runner(croot, "pkg.opener", str(link))))
        assert set(res.values()) == {"PermissionError"}, res
        assert not _mark(croot).exists()

    def test_a_symlinked_so_to_outside_is_an_import_error_and_a_refused_open(self, croot):
        outside = self._outside(croot)
        real = outside / "ext.so"
        shutil.copy(_any_shared_object(), real)
        link = croot / "pkg" / "linked_ext.so"
        link.symlink_to(real)
        out = self._byname(croot, link, name="_bz2")
        assert "ERR ImportError" in out and "in_modules False" in out, out
        res = json.loads(_first_line(_run_runner(croot, "pkg.opener", str(link))))
        assert set(res.values()) == {"PermissionError"}, res

    def test_a_symlink_outside_the_root_pointing_in_is_refused(self, croot, tmp_path):
        link = tmp_path / "into_root.py"
        link.symlink_to(croot / "pkg" / "tracked_mod.py")  # the real file is tracked
        res = json.loads(_first_line(_run_runner(croot, "pkg.opener", str(link))))
        assert set(res.values()) == {"PermissionError"}, res

    def test_a_relative_path_through_a_symlinked_directory_is_refused(self, croot):
        outside = self._outside(croot)
        _write(outside, "d/x.py", SENTINEL)
        (croot / "linkdir").symlink_to(outside / "d", target_is_directory=True)
        res = json.loads(_first_line(_run_runner(croot, "pkg.opener", "linkdir/x.py")))
        assert set(res.values()) == {"PermissionError"}, res

    # -- ctypes.dlopen (security SF-4) -----------------------------------------------------------
    def test_dlopen_under_the_root_is_refused_lexically_and_really(self, croot, tmp_path):
        ext = _any_shared_object()
        outside = self._outside(croot)
        shutil.copy(ext, outside / "ok.so")
        shutil.copy(ext, croot / "plant.so")
        (croot / "link.so").symlink_to(outside / "ok.so")
        (tmp_path / "into.so").symlink_to(croot / "plant.so")
        paths = [
            str(croot / "plant.so"),
            str(croot / "link.so"),
            str(tmp_path / "into.so"),
            "PATH:" + str(croot / "plant.so"),  # an os.PathLike must not slip past the hook
            "./plant.so",  # relative to the cwd (the root); a bare soname is searched by the loader
        ]
        res = json.loads(
            _first_line(_run_runner(croot, "pkg.dlopener", *paths, str(outside / "ok.so")))
        )
        assert [res[x] for x in paths] == ["PermissionError"] * len(paths), res
        assert res[str(outside / "ok.so")] == "ok", res

    def test_an_internal_failure_on_a_targeted_event_is_a_refusal_and_only_there(self, croot):
        proc, _ = _run_harness(croot.parent, croot, "pkg.boom", str(croot), mode="boom")
        out = dict(ln.split(" ", 1) for ln in proc.stdout.splitlines())
        assert out["open_boom"] == "PermissionError", proc.stdout + proc.stderr
        assert out["open_plain"] == "FileNotFoundError"
        assert out["listdir_boom"] == "FileNotFoundError"  # a non-targeted event never raises


# --------------------------------------------------------------------------------------------
# Fail-closed (exit 78) and --self-check
# --------------------------------------------------------------------------------------------
class TestFailClosed:
    def _assert_refused(self, proc, root, reason=None):
        assert proc.returncode == 78, proc.stdout + proc.stderr
        assert "hos-pymod: REFUSED:" in proc.stderr
        if reason:
            assert reason in proc.stderr
        assert not _mark(root).exists(), "the module ran despite the refusal"

    def test_self_check_passes_on_a_committed_root(self, croot):
        proc = _run_runner(croot, "--self-check")
        assert proc.returncode == 0, proc.stderr

    @pytest.mark.parametrize(
        "anchor",
        ["", "xyz", "g" * 40, "a" * 39, "A" * 40, "a" * 40 + "\n", "0" * 40, "0" * 64],
    )
    def test_bad_or_unknown_anchor(self, croot, anchor):
        self._assert_refused(_run_runner(croot, "pkg.mark", anchor=anchor), croot)

    def test_self_check_refuses_a_bad_anchor_too(self, croot):
        assert _run_runner(croot, "--self-check", anchor="nothex").returncode == 78

    def test_no_git_on_path(self, croot):
        proc = _run_runner(croot, "pkg.mark", env=_env(croot.parent, PATH="/nonexistent"))
        self._assert_refused(proc, croot)

    def test_a_directory_that_is_not_a_repository(self, tmp_path):
        plain = tmp_path / "plain"
        _write(plain, "pkg/__init__.py", "")
        _write(plain, "pkg/mark.py", _MARK)
        probe = subprocess.run(
            ["git", "-C", str(plain), "rev-parse"], env=_GIT_CLEAN_ENV, capture_output=True
        )
        if probe.returncode == 0:
            pytest.skip("the temp dir sits inside a git repository")
        self._assert_refused(_run_runner(plain, "pkg.mark", anchor="1" * 40), plain)

    def test_interpreter_under_the_repo_root(self, croot):
        subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", str(croot / "venv")],
            check=True,
            capture_output=True,
        )
        proc = _run_runner(croot, "--self-check", python=str(croot / "venv" / "bin" / "python"))
        self._assert_refused(proc, croot, "interpreter under repo root")

    def test_replace_refs_do_not_substitute_the_tree(self, croot):
        """--no-replace-objects: a refs/replace entry for the anchor must not change T."""
        anchor = _anchor(croot)
        _write(croot, "pkg/via_replace.py", SENTINEL)
        _git(croot, "add", "-f", "-A")
        tree = _git(croot, "write-tree")
        evil = _git(croot, "commit-tree", tree, "-m", "evil")
        _git(croot, "replace", anchor, evil)
        _expect_refused(croot, "pkg.via_replace", anchor=anchor)

    def test_git_env_does_not_redirect_the_tracked_set(self, croot, tmp_path):
        other = tmp_path / "other"
        _write(other, "pkg/__init__.py", "")
        _write(other, "pkg/mark.py", _MARK)
        _init_repo(other)
        _commit(other)
        env = _env(tmp_path, GIT_DIR=str(other / ".git"))
        proc = _run_runner(croot, "pkg.probe", "pkg.mark", env=env)
        assert _first_line(proc).startswith("OK"), proc.stdout + proc.stderr


# --------------------------------------------------------------------------------------------
# S-1..S-3 and D-1/D-2: the real scripts/ tree through the runner
# --------------------------------------------------------------------------------------------
ENTRY_POINTS = [
    ("scripts.automation.lib.cycle_log", ["cycle-s3-probe", "k=v"]),
    ("scripts.automation.in_progress", ["--help"]),
    ("scripts.framework.select_work_candidates", ["--help"]),
    ("scripts.automation.readopt", ["--help"]),
    ("scripts.automation.lib.overseer_second_review", ["--help"]),
    ("scripts.automation.lib.untracked_code", ["{root}"]),
]


def _tracked_files(root: Path) -> set[str]:
    return set(_git(root, "ls-files").splitlines())


@pytest.fixture(scope="module")
def scripts_repo(tmp_path_factory):
    """`git archive HEAD scripts` committed into a fresh repository (the tracked tree)."""
    tmp = tmp_path_factory.mktemp("s3dyn")
    root = tmp / "root"
    root.mkdir()
    blob = subprocess.run(
        ["git", "-C", str(REPO), "archive", "--format=tar", "HEAD", "scripts"],
        env=_GIT_CLEAN_ENV,
        check=True,
        capture_output=True,
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(root)], input=blob, check=True)
    (root / "audit").mkdir()
    _init_repo(root)
    _commit(root, "scripts")
    return tmp, root


def _run_entry(tmp, root, module, args, tag):
    work = tmp / tag
    work.mkdir(exist_ok=True)
    proc, snap = _run_harness(
        work, root, module, *(str(root) if a == "{root}" else a for a in args)
    )
    assert snap is not None, proc.stdout + proc.stderr
    assert proc.returncode == 0, f"{module}: {proc.stdout}\n{proc.stderr}"
    return snap


@pytest.mark.parametrize("module,args", ENTRY_POINTS, ids=[m for m, _ in ENTRY_POINTS])
class TestEntryPointInvariants:
    def test_s1_s2_s3_and_d1(self, scripts_repo, module, args):
        tmp, root = scripts_repo
        snap = _run_entry(tmp, root, module, args, f"inv-{module}")
        rootp = os.path.realpath(root) + "/"
        tracked = _tracked_files(root)

        # S-1: nothing on sys.path or in the prefixes is under the root or the cwd; everything
        # sits under the interpreter's own stdlib / site locations.
        cwd = os.path.realpath(snap["cwd"])
        allowed = [os.path.realpath(p) for p in snap["stdlib_roots"]]
        for entry in snap["sys_path"] + snap["prefixes"]:
            real = os.path.realpath(entry)
            assert not (real + "/").startswith(rootp), entry
            assert real != cwd and not real.startswith(cwd + "/"), entry
            assert any(real == a or real.startswith(a + "/") for a in allowed), entry

        # S-2: the tracked finder is last and appears once; no other finder lives under the root.
        kinds = [f["type"] for f in snap["meta_path"]]
        assert kinds[-1] == "TrackedRootFinder" and kinds.count("TrackedRootFinder") == 1, kinds
        for f in snap["meta_path"]:
            if f["file"]:
                assert not (os.path.realpath(f["file"]) + "/").startswith(rootp) or f["type"] in (
                    "TrackedRootFinder",
                ), f

        # S-3: every loaded module under the root is tracked and loaded by the source-only
        # loaders; every package under the run package has an empty __path__.
        assert snap["modules"], "the run loaded nothing from the root"
        for m in snap["modules"]:
            assert m["file"] in tracked, m
            assert m["loader"] in ("TrackedSourceLoader", "_NamespaceLoader"), m
        for name, path in snap["top_packages"].items():
            assert path in (None, []), (name, path)

        # D-1: every code-suffix open and every import filename under the root is a tracked .py.
        for rel in snap["rec"]["opens"] + snap["rec"]["import_files"]:
            assert rel.endswith(".py") and rel in tracked, rel


def test_s1_companion_prefix_check_is_pinned(scripts_repo):
    """The interpreter-under-root refusal itself is exercised in TestFailClosed."""
    assert "interpreter under repo root" in RUNNER.read_text()


class TestAbsentNamePlants:
    """D-2: every name that was looked up and not found is planted untracked; nothing changes."""

    # untracked_code is itself the plant detector: it exits 1 on any plant by design, so a run
    # with plants is not comparable to the clean run. Its invariants are covered above.
    @pytest.mark.parametrize(
        "module,args",
        [e for e in ENTRY_POINTS if e[0] != "scripts.automation.lib.untracked_code"],
        ids=[m for m, _ in ENTRY_POINTS if m != "scripts.automation.lib.untracked_code"],
    )
    def test_planting_every_absent_name_changes_nothing(self, scripts_repo, module, args):
        tmp, root = scripts_repo
        tag = f"d2-{module}"
        first = _run_entry(tmp, root, module, args, tag + "-a")
        absent = sorted(
            n
            for n in set(first["rec"]["lookups"])
            if n not in set(first["all_modules"])
            and re.fullmatch(r"[A-Za-z_][\w]*(\.[A-Za-z_]\w*)*", n)
        )
        assert absent, "the run attempted no absent lookups; the check would be vacuous"

        marks = tmp / f"marks-{tag}"
        marks.mkdir()
        sentinel = f"import os\nopen(os.path.join({str(marks)!r}, __name__.replace('.', '_')), 'a').write('x')\n"
        tracked_dirs = sorted(
            {str(Path(f).parent) for f in _tracked_files(root) if f.endswith(".py")}
        )
        planted: list[Path] = []
        made_dirs: list[Path] = []

        def plant(rel_dir: str, name: str) -> None:
            base = root / rel_dir
            for target in (base / f"{name}.py", base / name / "__init__.py"):
                if not target.exists() and not target.parent.is_file():
                    missing = []
                    d = target.parent
                    while not d.exists():
                        missing.append(d)
                        d = d.parent
                    target.parent.mkdir(parents=True, exist_ok=True)
                    made_dirs.extend(missing)
                    target.write_text(sentinel)
                    planted.append(target)

        try:
            for name in absent:
                if "." not in name:
                    plant(".", name)
                    for d in tracked_dirs:
                        plant(d, name)
                else:
                    parent, _, leaf = name.rpartition(".")
                    plant(parent.replace(".", "/"), leaf)
            second = _run_entry(tmp, root, module, args, tag + "-b")
        finally:
            for target in planted:
                target.unlink(missing_ok=True)
            for d in sorted(set(made_dirs), key=lambda p: len(p.parts), reverse=True):
                try:
                    d.rmdir()
                except OSError:
                    pass
        assert not list(marks.iterdir()), [p.name for p in marks.iterdir()]
        assert second["all_modules"] == first["all_modules"]


# --------------------------------------------------------------------------------------------
# T-1..T-5: trusted-checkout defence in depth
# --------------------------------------------------------------------------------------------
@pytest.fixture
def main_clone(tmp_path):
    """A clean checkout on main, level with origin/main, with one tracked package."""
    root = tmp_path / "clone"
    _write(root, "scripts/automation/lib/__init__.py", "")
    _write(root, "scripts/automation/lib/untracked_code.py", UNTRACKED_CODE.read_text())
    _write(root, "bootstrap/keep.sh", "#!/bin/sh\n")
    _init_repo(root)
    _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    _commit(root)
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return root


class _StubCtx:
    """The `ctx.git` seam of overseer_second_review._trusted_checkout, over a real repository."""

    def __init__(self, root: Path, fail_ls_files: bool = False):
        self.root = root
        self.fail = fail_ls_files
        self.calls: list[tuple[str, ...]] = []

    def git(self, *args: str):
        self.calls.append(args)
        if self.fail and "ls-files" in args:
            return osr.CmdResult(128, "", "fatal")
        p = subprocess.run(
            ["git", "-C", str(self.root), *args],
            env=_GIT_CLEAN_ENV,
            capture_output=True,
            text=True,
        )
        return osr.CmdResult(p.returncode, p.stdout, p.stderr)


def _bash_trust_block() -> str:
    """The trusted-checkout lines of bin/hos-cron's _osr_phase, verbatim."""
    text = HOS_CRON.read_text()
    anchor = '    _b="$(git -C "$REPO_ROOT" symbolic-ref --short HEAD'
    assert text.count(anchor) == 1
    start = text.index(anchor)
    end = text.index("\n    fi\n  fi\n", start) + len("\n    fi\n")  # not the enclosing `fi`
    block = text[start:end]
    assert (
        '_synth="untrusted-checkout"' in block and "scripts.automation.lib.untracked_code" in block
    )
    return block


def _run_bash_trust_block(
    root: Path, path_prefix: Path | None = None, runner_ok: bool = True
) -> subprocess.CompletedProcess:
    """Run the real block against `root` the way the phase does: through the isolated runner."""
    script = (
        "set -euo pipefail\n"
        f"REPO_ROOT={shlex.quote(str(root))}\n"
        'LOG_PREFIX=t ROLE=overseer PROJECT=p _synth="" _OSR_TB=timeout\n'
        f"_HOS_PYMOD=(python3 -I {shlex.quote(str(RUNNER))} {shlex.quote(str(root))} "
        f"{_anchor(root) if runner_ok else 'bad'})\n"
        '_audit() { echo "AUDIT $*"; }\n'
        f"{_bash_trust_block()}"
        'printf "synth=%s\\n" "$_synth"\n'
    )
    env = _env(root.parent)
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}:{env['PATH']}"
    return subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=120
    )


def _trusted_py(root: Path) -> bool:
    return osr._trusted_checkout(cast(Any, _StubCtx(root)))


def _trusted_bash(root: Path) -> bool:
    proc = _run_bash_trust_block(root)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip() == "synth="


@pytest.mark.parametrize("trusted", [_trusted_py, _trusted_bash], ids=["python", "bash"])
class TestTrustedCheckoutUntrackedCode:
    def test_t1_untracked_data_and_dot_directory_files_are_trusted(self, main_clone, trusted):
        _write(main_clone, "audit/log/2026/12/x.json", "{}")
        _write(main_clone, ".claudetmp/x.py", "x = 1\n")
        _write(main_clone, "scripts/__pycache__/m.cpython-314.pyc", "x")
        assert trusted(main_clone)

    def test_t2_untracked_code_in_a_tracked_package_is_untrusted(self, main_clone, trusted):
        _write(main_clone, "scripts/automation/lib/foo.py", "x = 1\n")
        assert not trusted(main_clone)

    def test_t3_untracked_package_or_root_stdlib_shadow_is_untrusted(self, main_clone, trusted):
        _write(main_clone, "bootstrap/x/__init__.py", "")
        assert not trusted(main_clone)

    def test_t3_a_root_stdlib_shadow_is_untrusted(self, main_clone, trusted):
        _write(main_clone, "json.py", "x = 1\n")
        assert not trusted(main_clone)

    def test_a_gitignored_plant_is_still_a_plant(self, main_clone, trusted):
        _write(main_clone, ".gitignore", "ignored_plant.py\n")
        _commit(main_clone, ".gitignore")
        _git(main_clone, "update-ref", "refs/remotes/origin/main", "HEAD")
        _write(main_clone, "ignored_plant.py", "x = 1\n")
        assert not trusted(main_clone)

    def test_untracked_extension_and_bytecode_files_are_untrusted(self, main_clone, trusted):
        _write(main_clone, "scripts/m.so", "x")
        assert not trusted(main_clone)

    # -- security MF-2 / MF-3: shapes `ls-files --others` alone does not show --------------------
    def test_a_nested_git_repo_holding_a_package_is_untrusted(self, main_clone, trusted):
        plant = main_clone / "scripts" / "oversight" / "json"
        _write(main_clone, "scripts/oversight/json/__init__.py", "x = 1\n")
        subprocess.run(["git", "init", "-q", str(plant)], check=True, env=_GIT_CLEAN_ENV)
        assert not trusted(main_clone)

    def test_a_nested_git_repo_deeper_in_an_untracked_directory_is_untrusted(
        self, main_clone, trusted
    ):
        deep = main_clone / "docs" / "vendor" / "pkg"
        _write(main_clone, "docs/vendor/pkg/data.txt", "x")
        subprocess.run(["git", "init", "-q", str(deep)], check=True, env=_GIT_CLEAN_ENV)
        assert not trusted(main_clone)

    def test_an_untracked_symlink_to_a_directory_outside_the_clone_is_untrusted(
        self, main_clone, trusted, tmp_path
    ):
        outside = tmp_path / "outside" / "csv"
        _write(outside, "__init__.py", "x = 1\n")
        (main_clone / "scripts" / "csv").symlink_to(outside, target_is_directory=True)
        assert not trusted(main_clone)

    def test_an_untracked_symlink_into_a_dot_directory_is_untrusted(self, main_clone, trusted):
        _write(main_clone, ".hidden/csv/__init__.py", "x = 1\n")
        (main_clone / "scripts" / "csv").symlink_to("../.hidden/csv", target_is_directory=True)
        assert not trusted(main_clone)

    def test_an_untracked_symlink_to_a_file_is_untrusted(self, main_clone, trusted, tmp_path):
        _write(tmp_path, "outside/x.txt", "x")
        (main_clone / "notes.txt").symlink_to(tmp_path / "outside" / "x.txt")
        assert not trusted(main_clone)

    def test_a_symlink_nested_in_an_untracked_directory_is_untrusted(self, main_clone, trusted):
        _write(main_clone, "newdir/deep/a.txt", "x")
        (main_clone / "newdir" / "deep" / "link").symlink_to("/tmp")
        assert not trusted(main_clone)

    def test_untracked_audit_json_and_signoff_notes_stay_trusted(self, main_clone, trusted):
        for i in range(50):
            _write(main_clone, f"audit/log/2026/12/ev-{i}.json", "{}")
        _write(main_clone, "signoffs/validators/risk-assessment.md", "x")
        _write(main_clone, "signoffs/validators/step1/a.md", "x")
        assert trusted(main_clone)

    def test_a_code_file_nested_in_a_wholly_untracked_directory_is_untrusted(
        self, main_clone, trusted
    ):
        _write(main_clone, "brand_new/a/b/mod.py", "x = 1\n")
        assert not trusted(main_clone)

    @pytest.mark.parametrize("suffix", [".pyd", ".pyz", ".pth", ".pyo"])
    def test_every_code_suffix_is_flagged(self, main_clone, trusted, suffix):
        _write(main_clone, f"scripts/m{suffix}", "x")
        assert not trusted(main_clone)

    def test_a_tracked_file_is_not_flagged(self, main_clone, trusted):
        assert trusted(main_clone)


def test_t1_python_check_passes_the_fsmonitor_override_and_t4_failure_is_untrusted(main_clone):
    ctx = _StubCtx(main_clone)
    assert osr._trusted_checkout(cast(Any, ctx))
    ls = [c for c in ctx.calls if "ls-files" in c]
    assert len(ls) == 1 and ls[0][:2] == ("-c", "core.fsmonitor=false"), ctx.calls
    assert not osr._trusted_checkout(cast(Any, _StubCtx(main_clone, fail_ls_files=True)))


def test_t4_a_non_repository_is_untrusted_in_the_bash_phase(tmp_path):
    not_a_repo = tmp_path / "plain"
    _write(not_a_repo, "scripts/automation/lib/untracked_code.py", UNTRACKED_CODE.read_text())
    _init_repo(not_a_repo)
    _commit(not_a_repo)
    proc = _run_bash_trust_block(not_a_repo)  # no main branch and no origin/main
    assert "synth=untrusted-checkout" in proc.stdout, proc.stdout + proc.stderr


def test_both_phases_call_the_one_shared_implementation():
    text = HOS_CRON.read_text()
    assert "scripts.automation.lib.untracked_code" in _bash_trust_block()
    assert 'git -C "$REPO_ROOT" -c core.fsmonitor=false ls-files' not in text
    assert osr.untracked_code.check is not None
    assert not hasattr(osr, "_UNTRACKED_CODE_GIT_ARGS")
    assert "untracked_code.check(" in inspect.getsource(osr._untracked_code_clean)
    assert untracked_code.GIT_ARGS[:2] == ("-c", "core.fsmonitor=false")
    assert "--exclude-standard" not in untracked_code.GIT_ARGS


def test_t5_a_poisoned_pycache_is_ignored_under_pythonpycacheprefix(tmp_path):
    root = tmp_path / "tree"
    _write(root, "scripts/s.py", "import helper\n")
    helper = _write(root, "scripts/helper.py", "print('tracked')\n")
    _init_repo(root)
    _commit(root)
    st = helper.stat()
    import importlib.util

    pyc = Path(importlib.util.cache_from_source(str(helper)))
    pyc.parent.mkdir(parents=True, exist_ok=True)
    header = (
        importlib.util.MAGIC_NUMBER
        + (0).to_bytes(4, "little")
        + (int(st.st_mtime) & 0xFFFFFFFF).to_bytes(4, "little")
        + (st.st_size & 0xFFFFFFFF).to_bytes(4, "little")
    )
    mark = tmp_path / "mark"
    sentinel = f"open({str(mark)!r}, 'w').write('x')\nprint('planted-ran')"
    pyc.write_bytes(header + marshal.dumps(compile(sentinel, str(helper), "exec")))
    base_env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}

    control = subprocess.run(
        [sys.executable, str(root / "scripts" / "s.py")],
        env=base_env,
        capture_output=True,
        text=True,
    )
    assert "planted-ran" in control.stdout and mark.exists(), "the plant does not work; vacuous"
    mark.unlink()

    prefix = tmp_path / "pycache"
    prefix.mkdir(mode=0o700)
    guarded = subprocess.run(
        [sys.executable, str(root / "scripts" / "s.py")],
        env={**base_env, "PYTHONPYCACHEPREFIX": str(prefix)},
        capture_output=True,
        text=True,
    )
    assert guarded.stdout.strip() == "tracked", guarded.stdout + guarded.stderr
    assert not mark.exists()


# --------------------------------------------------------------------------------------------
# Static: bin/hos-cron wiring
# --------------------------------------------------------------------------------------------
def _function_body(text: str, name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.M | re.S)
    assert m, name
    return m.group(0)


class TestHosCronWiring:
    text = HOS_CRON.read_text()

    def test_set_e_guards_on_the_anchor_assignment_and_the_self_check(self):
        body = _function_body(self.text, "_hos_pymod_set_anchor")
        assert re.search(r'_HOS_PYMOD_ANCHOR="\$\(.*?\n  \)" \|\| _HOS_PYMOD_ANCHOR=""', body, re.S)
        assert '"${_HOS_PYMOD[@]}" --self-check && _sc=0 || _sc=$?' in body

    def test_the_anchor_strips_git_env_and_ignores_replace_objects(self):
        body = _function_body(self.text, "_hos_pymod_set_anchor")
        assert "GIT_*" in body and "unset" in body
        assert (
            "--no-replace-objects rev-parse --verify --quiet 'refs/remotes/origin/main^{commit}'"
            in body
        )

    def test_anchor_is_set_before_first_use_and_again_after_the_fetch_before_the_session(self):
        lines = self.text.splitlines()
        calls = [i for i, ln in enumerate(lines) if ln == "_hos_pymod_set_anchor"]
        assert len(calls) == 2, calls
        uses = [
            i
            for i, ln in enumerate(lines)
            if '"${_HOS_PYMOD' in ln and "scripts." in ln and not ln.lstrip().startswith("#")
        ]
        assert uses and calls[0] < min(uses)
        fetch = next(
            i
            for i, ln in enumerate(lines)
            if ln.startswith('git -C "$REPO_ROOT" fetch origin --prune')
        )
        launch = next(i for i, ln in enumerate(lines) if ln.startswith("_claude_cmd=("))
        assert fetch < calls[1] < launch

    def test_runner_path_is_absolute_and_arrays_carry_root_and_anchor(self):
        assert (
            '_HOS_PYMOD_RUNNER="$(cd "$_HOS_CRON_DIR" && pwd -P)/lib/pymod_runner.py"' in self.text
        )
        assert (
            '_HOS_PYMOD=(python3 -I "$_HOS_PYMOD_RUNNER" "$REPO_ROOT" "$_HOS_PYMOD_ANCHOR")'
            in self.text
        )
        assert (
            '_HOS_PYMOD_U=(python3 -I -u "$_HOS_PYMOD_RUNNER" "$REPO_ROOT" "$_HOS_PYMOD_ANCHOR")'
            in self.text
        )
        assert "_HOS_PYMOD_PROG" not in self.text

    def test_missing_runner_gets_its_own_warning(self):
        body = _function_body(self.text, "_hos_pymod_set_anchor")
        assert "isolated runner missing at" in body and "isolated runner refused (rc=" in body

    def test_t5_static_osr_run_creates_a_0700_pycache_dir_and_exports_the_prefix_in_the_phase(self):
        body = _function_body(self.text, "_osr_run")
        assert re.search(
            r'elif ! mkdir -m 700 "\$_OSR_SCRATCH/pycache" 2>/dev/null; then\n'
            r'\s+echo "[^\n]*pycache directory could not be created[^\n]*" >&2\n'
            r"\s+_osr_rc=75\n\s+else",
            body,
        )
        assert (
            '( set -euo pipefail; export PYTHONPYCACHEPREFIX="$_OSR_SCRATCH/pycache"; _osr_phase )'
            in body
        )

    def test_the_runner_is_in_the_consumer_install_list(self):
        listed = (REPO / "scripts/framework/framework_consumer_files.txt").read_text().splitlines()
        assert "bin/lib/pymod_runner.py" in listed
