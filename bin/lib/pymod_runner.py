#!/usr/bin/env python3
"""Isolated module runner for bin/hos-cron (#2429, CWE-427).

bin/hos-cron runs Python UNSANDBOXED while holding the role's App token, and a sandboxed
model session can write untracked files anywhere in the clone. This runner resolves every
repo import from files tracked at a verified commit, and nowhere else.

Usage (always as `python3 -I <this file> ...`; -I keeps this file's directory and the cwd
off sys.path and ignores PYTHON* variables, so nothing next to this file is importable and
this file therefore uses the stdlib only):

    pymod_runner.py <repo_root> <anchor_sha> <module> [args...]
    pymod_runner.py <repo_root> <anchor_sha> --self-check

The anchor is the commit hos-cron resolved for origin/main. The tracked set T is the regular
files in that commit's tree. Three controls enforce "stdlib, site-packages or tracked":

  1. an audit hook refuses to open, import or dlopen any code file under the repo root that is
     not a tracked .py, judged by both the lexical and the real path so a symlink in either
     direction is refused (this also covers by-path loads, extension modules and every .pyc read);
  2. a meta-path finder at the END of sys.meta_path serves the run package (and only it) from
     T, with a source-only loader and empty package __path__ (so no default PathFinder search
     can ever reach a repo directory);
  3. bytecode writing is off.

Every refusal exits 78 (EX_CONFIG) with `hos-pymod: REFUSED: <reason>` on stderr and never
falls back to untracked resolution.
"""

import importlib.machinery
import os
import re
import runpy
import subprocess
import sys

EX_CONFIG = 78
_ANCHOR_RE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_REGULAR_MODES = ("100644", "100755")
_GIT_TIMEOUT = 60


class _Refused(Exception):
    """A fail-closed condition; the message is the reason printed to stderr."""


def _under(path, root, rootp):
    return path == root or path.startswith(rootp)


def _check_interpreter(root, rootp):
    cwd = os.getcwd()
    candidates = [sys.prefix, sys.base_prefix] + [p if p else cwd for p in sys.path]
    for entry in candidates:
        if isinstance(entry, str) and _under(os.path.realpath(entry), root, rootp):
            raise _Refused("interpreter under repo root")


def _tracked_set(root, anchor):
    """POSIX relative paths of the regular files in the anchor commit's tree."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    argv = ["git", "--no-replace-objects", "ls-tree", "-r", "-z", "--full-tree", anchor]
    try:
        proc = subprocess.run(
            argv,
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise _Refused(f"tracked set unavailable ({type(exc).__name__})") from None
    if proc.returncode != 0:
        raise _Refused(f"tracked set unavailable (git ls-tree rc={proc.returncode})")
    tracked = set()
    for record in proc.stdout.split(b"\0"):
        if not record:
            continue
        meta, sep, path = record.partition(b"\t")
        fields = meta.split(b" ")
        if not sep or len(fields) != 3:
            raise _Refused("tracked set unparseable")
        if fields[0].decode("ascii", "replace") in _REGULAR_MODES and fields[1] == b"blob":
            tracked.add(os.fsdecode(path))
    return tracked


def _tracked_dirs(py_files):
    """Every proper parent directory of a tracked .py file."""
    dirs = set()
    for rel in py_files:
        parent = rel.rpartition("/")[0]
        while parent and parent not in dirs:
            dirs.add(parent)
            parent = parent.rpartition("/")[0]
    return frozenset(dirs)


def _install_audit_hook(root, rootp, tracked_py):
    """Refuse untracked code under root. Everything the hook uses is bound here."""
    suffixes = tuple(importlib.machinery.all_suffixes()) + (".pyc", ".pyo")
    fspath, fsdecode = os.fspath, os.fsdecode
    realpath, normpath = os.path.realpath, os.path.normpath
    getcwd, isabs, join = os.getcwd, os.path.isabs, os.path.join
    start = len(rootp)

    def hook(event, args):
        if event != "open" and event != "import" and event != "ctypes.dlopen":
            return
        refuse = False
        try:
            if event == "open":
                target = args[0]
                if isinstance(target, int):
                    return
                path = fspath(target)
                if isinstance(path, bytes):
                    path = fsdecode(path)
            elif event == "import":
                path = args[1]
                if path is None:
                    return  # CPython passes None when the import has no filename
                path = fspath(path)
                if isinstance(path, bytes):
                    path = fsdecode(path)
                if not isinstance(path, str):
                    raise TypeError("import filename")
            else:
                path = args[0]
                if path is None:
                    return  # dlopen(NULL): the main program
                path = fspath(path)
                if isinstance(path, bytes):
                    path = fsdecode(path)
                if not isinstance(path, str):
                    raise TypeError("dlopen target")
                if "/" not in path:
                    return  # a bare soname the loader searches for itself
            absolute = path if isabs(path) else join(getcwd(), path)
            # Both views matter: a symlink under root that points outside it has a real path
            # outside root but is still the name python opens, and one outside root that points
            # in has a real path inside it.
            lexical = normpath(absolute)
            real = realpath(absolute)
            lexical_in = lexical.startswith(rootp)
            real_in = real.startswith(rootp)
            if lexical_in or real_in:
                if event == "ctypes.dlopen":
                    refuse = True
                elif event == "import" or lexical.endswith(suffixes) or real.endswith(suffixes):
                    # Either view with a code suffix counts: a non-code name inside root that
                    # links to code outside it can still be loaded by an explicit loader.
                    refuse = not (
                        lexical == real
                        and lexical.endswith(".py")
                        and lexical[start:] in tracked_py
                    )
        except Exception:
            refuse = True
        if refuse:
            if event == "import":
                raise ImportError("hos-pymod: refused untracked code under the repo root")
            raise PermissionError("hos-pymod: refused untracked code under the repo root")

    try:
        sys.addaudithook(hook)
    except Exception as exc:
        raise _Refused(f"audit hook not installed ({type(exc).__name__})") from None


class TrackedSourceLoader(importlib.machinery.SourceFileLoader):
    """Compiles the source file; never consults or writes a bytecode cache."""

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        return self.source_to_code(self.get_data(path), path)


class _NamespaceLoader:
    """No-op loader for a tracked directory with no tracked __init__.py."""

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        return None

    def is_package(self, fullname):
        return True


class TrackedRootFinder:
    """Serves the run package and its submodules from the tracked set only."""

    def __init__(self, root, top, tracked_py, tracked_dirs):
        self._root = root
        self._top = top
        self._py = tracked_py
        self._dirs = tracked_dirs
        self._package_paths = []

    def _on_disk(self, rel, want_dir):
        full = self._root + "/" + rel
        check = os.path.isdir if want_dir else os.path.isfile
        return check(full) and os.path.realpath(full) == full

    def find_spec(self, name, path=None, target=None):
        top = self._top
        if not top:
            return None
        if name == top:
            if path is not None:
                return None
        elif name.startswith(top + "."):
            if not any(path is owned for owned in self._package_paths):
                return None
        else:
            return None
        rel = name.replace(".", "/")
        init = rel + "/__init__.py"
        if init in self._py:
            if not self._on_disk(init, False):
                return None  # tracked but replaced on disk: never degrade to a namespace package
            return self._package_spec(
                name, TrackedSourceLoader(name, self._root + "/" + init), init
            )
        if name != top:
            mod = rel + ".py"
            if mod in self._py and self._on_disk(mod, False):
                spec = importlib.machinery.ModuleSpec(
                    name,
                    TrackedSourceLoader(name, self._root + "/" + mod),
                    origin=self._root + "/" + mod,
                )
                spec.has_location = True
                return spec
        if rel in self._dirs and self._on_disk(rel, True):
            return self._package_spec(name, _NamespaceLoader(), None)
        return None

    def _package_spec(self, name, loader, init):
        origin = self._root + "/" + init if init else None
        spec = importlib.machinery.ModuleSpec(name, loader, origin=origin, is_package=True)
        spec.has_location = origin is not None
        self._package_paths.append(spec.submodule_search_locations)
        return spec


def _prepare(repo_root, anchor):
    root = os.path.realpath(repo_root)
    rootp = root + "/"
    _check_interpreter(root, rootp)
    if _ANCHOR_RE.fullmatch(anchor or "") is None:
        raise _Refused("anchor missing or malformed")
    tracked = _tracked_set(root, anchor)
    tracked_py = frozenset(p for p in tracked if p.endswith(".py"))
    sys.dont_write_bytecode = True
    _install_audit_hook(root, rootp, tracked_py)
    return root, tracked_py


def main(argv):
    if len(argv) < 3:
        sys.stderr.write("hos-pymod: REFUSED: usage: <repo_root> <anchor> <module> [args...]\n")
        return EX_CONFIG
    repo_root, anchor, module = argv[0], argv[1], argv[2]
    try:
        root, tracked_py = _prepare(repo_root, anchor)
    except _Refused as exc:
        sys.stderr.write(f"hos-pymod: REFUSED: {exc}\n")
        return EX_CONFIG
    if module == "--self-check":
        return 0
    top = module.partition(".")[0]
    sys.meta_path.append(TrackedRootFinder(root, top, tracked_py, _tracked_dirs(tracked_py)))
    sys.argv[1:] = argv[3:]
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
