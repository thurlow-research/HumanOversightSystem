"""Git helper, anchor tree, sanctioned loader, self-check, scratch builder and launcher.

Check-directory helper for the protected install-refs runner (ADR-2542 D4.7 to D4.9,
#2653 S2a-1). It is imported by `check_install_refs.py` and, in mutation runs, by the
generated seed tests of a scratch copy. Everything that starts a process, compiles or
executes repo code lives here and nowhere else in check code.
"""

from __future__ import annotations

import ast
import concurrent.futures
import configparser
import dataclasses
import functools
import hashlib
import json
import os
import posixpath
import py_compile
import re
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
import tokenize
import types
import typing
import venv
from pathlib import Path

IR_MUTANT = None  # IR-SENTINEL-HOOK

_RULES = {}
_RULES["SC-IMPORT"] = True  # IR-RULE: SC-IMPORT
_RULES["SC-FROMFORM"] = True  # IR-RULE: SC-FROMFORM
_RULES["SC-NAME"] = True  # IR-RULE: SC-NAME
_RULES["SC-ATTR"] = True  # IR-RULE: SC-ATTR
_RULES["SC-GETATTR"] = True  # IR-RULE: SC-GETATTR
_RULES["SC-SYSPATH"] = True  # IR-RULE: SC-SYSPATH
_RULES["SC-SITE"] = True  # IR-RULE: SC-SITE
_RULES["SC-MODE"] = True  # IR-RULE: SC-MODE
_RULES["SC-PRESENT"] = True  # IR-RULE: SC-PRESENT
_RULES["SC-PYCACHE"] = True  # IR-RULE: SC-PYCACHE
_RULES["SC-NAMECLASH"] = True  # IR-RULE: SC-NAMECLASH
_RULES["SC-INIKEYS"] = True  # IR-RULE: SC-INIKEYS
_RULES["SC-TAGS"] = True  # IR-RULE: SC-TAGS
_RULES["SC-ALIAS"] = True  # IR-RULE: SC-ALIAS
_RULES["SC-SUBPROC"] = True  # IR-RULE: SC-SUBPROC
_RULES["SC-DUNDER"] = True  # IR-RULE: SC-DUNDER
_RULES["SC-SUBSCRIPT"] = True  # IR-RULE: SC-SUBSCRIPT
_RULES["SC-PYTEST"] = True  # IR-RULE: SC-PYTEST
_RULES["SC-TIMEOUT"] = True  # IR-RULE: SC-TIMEOUT
_RULES["LD-NORM"] = True  # IR-RULE: LD-NORM
_RULES["LD-MATCH"] = True  # IR-RULE: LD-MATCH
_RULES["LD-MODE"] = True  # IR-RULE: LD-MODE
_RULES["LD-ANCHOR"] = True  # IR-RULE: LD-ANCHOR
_RULES["LD-BASESET"] = True  # IR-RULE: LD-BASESET

CHECK_REL = "tests/framework/install_refs"
RUNNER_REL = "scripts/framework/run_install_refs.py"
SURFACES_REL = "scripts/framework/protected_surfaces.txt"
LOADED_REL = "scripts/framework/require_human_approval.py"
REGULAR_MODES = ("100644", "100755")


class GitError(Exception):
    pass


class AnchorRefused(Exception):
    pass


class LoaderRefused(Exception):
    """args: (rule id, relpath)."""


class MutationInvalid(Exception):
    pass


class Bounded(typing.NamedTuple):
    outcome: str
    rc: typing.Optional[int]
    stdout: bytes
    stderr: bytes
    elapsed_s: float


class Result(typing.NamedTuple):
    outcome: str
    rc: typing.Optional[int]
    stdout: str
    stderr: str


class Finding(typing.NamedTuple):
    rule: str
    file: str
    line: int
    text: str


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------


def _words(value: str) -> list:
    return value.split()


def _pairs(value: str, sep: str) -> dict:
    out = {}
    for item in _words(value):
        key, _, rest = item.partition(sep)
        out[key] = rest
    return out


def _config_forms(value: str) -> list:
    """One `file|assignment text` form per line, split at the first `|`."""
    forms = []
    for line in value.splitlines():
        if not line.strip():
            continue
        file, sep, assignment = line.strip().partition("|")
        if not sep or not file or not assignment:
            raise ValueError(f"repo_root_config_forms: expected file|assignment, got {line!r}")
        forms.append([file, assignment])
    return forms


def parse_policy(text: str) -> dict:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    section = parser["install_refs"]
    policy: dict = {}
    for key, value in section.items():
        policy[key] = value.strip()
    for key in list(policy):
        if key.startswith(("floor_", "timeout_s", "kill_wait", "scratch_timeout")):
            policy[key] = int(policy[key])
    for key in (
        "required_ids",
        "mutation_functions",
        "stdlib_common",
        "third_party",
        "tagged_files",
        "launch_sites",
        "git_sites",
        "loader_sites",
        "target_third_party",
        "noncode_allowlist",
        "special_params",
    ):
        policy[key] = _words(section[key])
    policy["repo_root_config_forms"] = _config_forms(section["repo_root_config_forms"])
    policy["stdlib_extra"] = {
        k: set(v.split(",")) for k, v in _pairs(section["stdlib_extra"], "=").items()
    }
    policy["defence_tags"] = {k: int(v) for k, v in _pairs(section["defence_tags"], "=").items()}
    policy["rule_tags"] = {k: int(v) for k, v in _pairs(section["rule_tags"], "=").items()}
    return policy


def parse_pytest_keys(text: str) -> list:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    return sorted(parser["pytest"].keys())


@functools.lru_cache(maxsize=4)
def _policy_for(ini_path: str) -> dict:
    return parse_policy(Path(ini_path).read_text(encoding="utf-8"))


def load_policy(checkdir=None) -> dict:
    base = Path(checkdir) if checkdir else Path(__file__).parent
    return dict(_policy_for(str(base / "install_refs.ini")))


def parse_sites(entries) -> list:
    """`file:qualname=n@key,key` -> (file, qualname, n, [keys])."""
    sites = []
    for entry in entries:
        head, _, keys = entry.partition("@")
        left, _, count = head.partition("=")
        file, _, qual = left.partition(":")
        sites.append((file, qual, int(count) if count else 0, keys.split(",") if keys else []))
    return sites


# ---------------------------------------------------------------------------
# Git helper (bounded launch, section 4.8)
# ---------------------------------------------------------------------------


def git_env() -> dict:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_AUTHOR_NAME": "ir",
        "GIT_AUTHOR_EMAIL": "ir@example.invalid",
        "GIT_COMMITTER_NAME": "ir",
        "GIT_COMMITTER_EMAIL": "ir@example.invalid",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
    }


def git(args, *, cwd, env=None, input=None) -> bytes:
    """Run one git plumbing call. Raises GitError; never returns partial output."""
    policy = load_policy()
    timeout = policy["timeout_s_git"]
    kill_wait = policy["kill_wait_s"]
    try:
        proc = subprocess.Popen(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args],
            cwd=str(cwd),
            env=env if env is not None else git_env(),
            stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        raise GitError(f"git {args[0]}: {type(exc).__name__}: {exc}") from exc
    pgid = proc.pid
    outcome = "exited"
    out, err = b"", b""
    try:
        try:
            out, err = proc.communicate(input=input, timeout=timeout)
        except subprocess.TimeoutExpired:
            outcome = "timeout"
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                out, err = proc.communicate(timeout=kill_wait)
            except subprocess.TimeoutExpired:
                for pipe in (proc.stdout, proc.stderr):
                    if pipe is not None:
                        pipe.close()
                try:
                    proc.wait(timeout=kill_wait)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if outcome == "timeout":
        raise GitError(f"git {args[0]}: timeout after {timeout}s")
    rc = proc.returncode
    if rc is None or rc != 0:
        text = err[:2048].decode("utf-8", "replace").strip().replace("\n", " ")
        raise GitError(f"git {args[0]}: rc={rc}: {text}")
    return out


# ---------------------------------------------------------------------------
# Anchor tree (the content source, section 6.2)
# ---------------------------------------------------------------------------


def _check_path(path: str) -> None:
    for ch in path:
        if ord(ch) < 0x20 or ord(ch) == 0x7F:
            raise AnchorRefused(f"control character in path: {path!r}")
    if path.startswith("/"):
        raise AnchorRefused(f"absolute path: {path!r}")
    for part in path.split("/"):
        if part in ("", ".", "..") or part.lower() == ".git":
            raise AnchorRefused(f"forbidden path component {part!r}: {path!r}")


class AnchorTree:
    def __init__(self, entries: dict, fetch) -> None:
        for path in entries:
            _check_path(path)
        self._entries = entries
        self._fetch = fetch

    @classmethod
    def from_entries(cls, items: dict) -> "AnchorTree":
        """Build an in-memory tree from {path: (mode, bytes)} (fixture rows)."""
        entries = {}
        blobs = {}
        for path, (mode, data) in items.items():
            sha = hashlib.sha256(path.encode() + b"\0" + data).hexdigest()
            entries[path] = (mode, "commit" if mode == "160000" else "blob", sha)
            blobs[sha] = data
        return cls(entries, lambda shas: {s: blobs[s] for s in shas})

    def paths(self) -> list:
        return sorted(self._entries)

    def mode(self, path: str):
        entry = self._entries.get(path)
        return entry[0] if entry else None

    def dirs(self) -> set:
        found = set()
        for path in self._entries:
            parts = path.split("/")
            for i in range(1, len(parts)):
                found.add("/".join(parts[:i]))
        return found

    def _regular(self, path: str) -> tuple:
        entry = self._entries.get(path)
        if entry is None:
            raise AnchorRefused(f"not listed at the anchor: {path!r}")
        if entry[0] not in REGULAR_MODES or entry[1] != "blob":
            raise AnchorRefused(f"non-regular entry (mode {entry[0]}): {path!r}")
        return entry

    def read(self, path: str) -> bytes:
        entry = self._regular(path)
        return self._fetch([entry[2]])[entry[2]]

    def materialise(self, dest) -> None:
        dest = Path(dest)
        if not dest.is_dir() or any(dest.iterdir()):
            raise AnchorRefused(f"materialise needs a fresh empty directory: {dest}")
        entries = [(p, self._regular(p)) for p in self.paths()]
        blobs = self._fetch(sorted({e[2] for _, e in entries}))
        for path, entry in entries:
            target = dest / path
            if os.path.commonpath([os.path.realpath(dest), os.path.realpath(target)]) != (
                os.path.realpath(dest)
            ):
                raise AnchorRefused(f"path escapes the destination: {path!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            perm = 0o755 if entry[0] == "100755" else 0o644
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, perm)
            with os.fdopen(fd, "wb") as handle:
                handle.write(blobs[entry[2]])


def _read_blobs(repo, shas) -> dict:
    """One `git cat-file --batch` call for every requested blob (R-6)."""
    shas = list(shas)
    if not shas:
        return {}
    data = git(["cat-file", "--batch"], cwd=repo, input=("\n".join(shas) + "\n").encode())
    out = {}
    pos = 0
    for sha in shas:
        end = data.find(b"\n", pos)
        header = data[pos:end].decode("ascii", "replace").split(" ") if end >= 0 else []
        if len(header) != 3 or header[1] != "blob":
            raise AnchorRefused(f"cat-file reported {' '.join(header)!r} for {sha}")
        if header[0] != sha:
            raise AnchorRefused(f"cat-file answered {header[0]} for {sha}")
        size = int(header[2])
        body = data[end + 1 : end + 1 + size]
        if len(body) != size or data[end + 1 + size : end + 2 + size] != b"\n":
            raise AnchorRefused(f"short blob for {sha}")
        out[sha] = body
        pos = end + 2 + size
    if pos != len(data):
        raise AnchorRefused("bytes remain after the last cat-file record")
    return out


def anchor_tree(repo, anchor) -> AnchorTree:
    raw = git(["ls-tree", "-r", "-z", "--full-tree", anchor], cwd=repo)
    entries = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        meta, _, path = record.partition(b"\t")
        mode, kind, sha = meta.decode("ascii").split(" ")
        entries[path.decode("utf-8", "surrogateescape")] = (mode, kind, sha)
    return AnchorTree(entries, functools.partial(_read_blobs, repo))


# ---------------------------------------------------------------------------
# Protected-surface matcher: a line-for-line copy of require_human_approval.py
# (glob_to_regex, matched_surfaces), because loading it needs the matcher first.
# ---------------------------------------------------------------------------


def load_globs_text(text: str) -> list:
    globs = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            globs.append(line)
    return globs


def glob_to_regex(glob: str) -> re.Pattern:
    out = ["^"]
    i, n = 0, len(glob)
    while i < n:
        c = glob[i]
        if glob.startswith("**", i):
            out.append(".*")
            i += 2
            if i < n and glob[i] == "/":
                i += 1
        elif c == "*":
            out.append("[^/]*")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def matched(changed, globs) -> list:
    pats = [(g, glob_to_regex(g)) for g in globs]
    hits = []
    for f in changed:
        f = f.strip()
        if not f:
            continue
        for g, rx in pats:
            if rx.match(f):
                hits.append((f, g))
                break
    return hits


def trusted_globs(repo, anchor, tree=None) -> tuple:
    """LD-BASESET: the anchor's globs that its base parent(s) also carry.

    Exactly two parents (the PR merge commit, section 4.7.1): the first parent only.
    Three or more (an octopus anchor is not a PR merge): every parent must agree.
    """
    tree = tree or anchor_tree(repo, anchor)
    anchor_globs = load_globs_text(tree.read(SURFACES_REL).decode("utf-8"))
    parents = git(["rev-parse", f"{anchor}^@"], cwd=repo).decode("ascii").split()
    if len(parents) < 2:
        return anchor_globs, []
    agreed = set(anchor_globs)
    for parent in parents[:1] if len(parents) == 2 else parents:
        try:
            listed = git(["ls-tree", "--full-tree", parent, "--", SURFACES_REL], cwd=repo)
            fields = listed.decode("utf-8").rstrip("\n").split(None, 3)
            if len(fields) != 4 or fields[0] not in REGULAR_MODES or fields[1] != "blob":
                raise GitError(f"{parent}: {SURFACES_REL} is not a regular blob")
            text = git(["cat-file", "blob", fields[2]], cwd=repo)
            parent_globs = set(load_globs_text(text.decode("utf-8")))
        except (GitError, UnicodeDecodeError):
            agreed = set()
            break
        agreed &= parent_globs
    trusted = [g for g in anchor_globs if g in agreed]
    return trusted, [g for g in anchor_globs if g not in agreed]


# ---------------------------------------------------------------------------
# Sanctioned loader (section 6.3)
# ---------------------------------------------------------------------------


def load_protected(relpath, *, repo=None, anchor=None):
    """The only function in check code that compiles or executes repo code."""
    repo = Path(repo if repo is not None else os.environ["HOS_IR_REPO"])
    anchor = anchor if anchor is not None else os.environ["HOS_IR_ANCHOR"]
    rel = relpath
    if _RULES["LD-NORM"]:
        # Purely lexical: the anchor, never the working tree, is the content source (6.3).
        if (
            not relpath
            or os.path.isabs(relpath)
            or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in relpath)
            or relpath != relpath.strip()  # matched() strips; the loader must not diverge
        ):
            raise LoaderRefused("LD-NORM", relpath)
        rel = posixpath.normpath(relpath)
        if rel in (".", "..") or rel.startswith("../"):
            raise LoaderRefused("LD-NORM", relpath)
    key = posixpath.normpath(rel)
    tree = anchor_tree(repo, anchor)
    globs, anchor_only = trusted_globs(repo, anchor, tree)
    if not _RULES["LD-BASESET"]:
        globs = globs + anchor_only
        anchor_only = []
    if _RULES["LD-MATCH"] and not matched([rel], globs):
        if matched([rel], anchor_only):
            raise LoaderRefused("LD-BASESET", rel)
        raise LoaderRefused("LD-MATCH", rel)
    mode = tree.mode(key)
    if _RULES["LD-MODE"]:
        if mode is None:
            if key in tree.dirs():
                raise LoaderRefused("LD-MODE", rel)
            raise LoaderRefused("LD-ANCHOR", rel)
        if mode not in REGULAR_MODES:
            raise LoaderRefused("LD-MODE", rel)
    if _RULES["LD-ANCHOR"]:
        try:
            data = tree.read(key)
        except AnchorRefused as exc:
            raise LoaderRefused("LD-ANCHOR", rel) from exc
    else:
        data = (repo / key).read_bytes()
    name = "_ir_loaded_" + hashlib.sha256(rel.encode()).hexdigest()[:12]
    module = types.ModuleType(name)
    module.__file__ = str(repo / rel)
    exec(compile(data, f"<anchor>:{rel}", "exec"), module.__dict__)
    return module


# ---------------------------------------------------------------------------
# Self-check (section 7)
# ---------------------------------------------------------------------------

_BANNED_NAMES = frozenset(
    "__import__ exec eval compile breakpoint __builtins__ globals locals vars".split()
)
_BANNED_ATTRS = frozenset(
    (
        "import_module spec_from_file_location module_from_spec exec_module load_module "
        "run_path run_module __import__ system popen execv execve execl execlp execvp execvpe "
        "spawnv spawnl execle execlpe spawnve spawnvp spawnvpe spawnle spawnlp spawnlpe "
        "posix_spawn posix_spawnp fork forkpty meta_path path_hooks "
        "path_importer_cache _getframe _current_frames f_globals f_builtins f_back gi_frame "
        "cr_frame ag_frame tb_frame"
    ).split()
)
_SYS_REFS = frozenset(("path", "meta_path", "path_hooks", "modules"))
_OS_PREFIX = re.compile(r"^(exec|spawn|posix_spawn)")
_DUNDER = re.compile(r"^__[A-Za-z0-9_]+__$")
_DUNDER_OK = frozenset(("__name__", "__file__", "__doc__"))
_PYTEST_ATTRS = frozenset(("importorskip", "syspath_prepend", "import_plugin"))
_ALIAS_BANNED = frozenset(("os", "subprocess", "sys", "pytest"))
_FROM_BANNED_MODULES = ("subprocess", "importlib", "builtins")
_FROM_SYS = frozenset(("path", "meta_path", "path_hooks", "modules"))
_RUN_CALLS = frozenset(("run", "call", "check_call", "check_output"))
_INI_KEYS = frozenset(
    (
        "python_files python_functions markers empty_parameter_set_mark xfail_strict "
        "junit_family consider_namespace_packages"
    ).split()
)
_TAG_RE = re.compile(r"#\s*IR-(DEFENCE|RULE):\s*(\S+)")
_HOOK_RE = re.compile(r"#\s*IR-SENTINEL-HOOK")


_GETATTR_EXTRA = frozenset(("path", "modules", "main", "os", "sys", "_os", "_sys"))
_MODULE_HOPS = frozenset(("os", "sys", "_os", "_sys"))


def _refused_const(value, with_prefix: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    if value in _BANNED_NAMES or value in _BANNED_ATTRS or _DUNDER.match(value):
        return True
    if with_prefix and (value in _PYTEST_ATTRS or value in _GETATTR_EXTRA):
        return True
    return bool(with_prefix and _OS_PREFIX.match(value))


def _import_ok(name: str, allowed: set) -> bool:
    return name.split(".")[0] in allowed or name in allowed


def _is_name(node, ident: str) -> bool:
    return isinstance(node, ast.Name) and node.id == ident


def _is_const(node, value) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


def _call_kw(call, key: str):
    for kw in call.keywords:
        if kw.arg == key:
            return kw.value
    return None


def _has_killpg(stmts) -> bool:
    for stmt in stmts:
        if isinstance(stmt, (ast.If, ast.For, ast.While, ast.AsyncFor)):
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            func = stmt.value.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "killpg"
                and _is_name(func.value, "os")
            ):
                return True
        if isinstance(stmt, ast.Try):
            bodies = [stmt.body, stmt.finalbody]
            if any(_has_killpg(b) for b in bodies):
                return True
        if isinstance(stmt, ast.With) and _has_killpg(stmt.body):
            return True
    return False


def _timeout_problem(func_node, tree, policy, keys) -> typing.Optional[str]:
    calls = [n for n in ast.walk(func_node) if isinstance(n, ast.Call)]
    for call in calls:
        f = call.func
        if isinstance(f, ast.Attribute) and _is_name(f.value, "subprocess"):
            if f.attr == "Popen":
                flag = _call_kw(call, "start_new_session")
                if not (isinstance(flag, ast.Constant) and flag.value is True):
                    return "Popen without start_new_session=True"
            elif f.attr in _RUN_CALLS:
                return f"subprocess.{f.attr} cannot kill the process group"
        if isinstance(f, ast.Attribute) and f.attr in ("communicate", "wait"):
            bound = _call_kw(call, "timeout")
            if bound is None or (isinstance(bound, ast.Constant) and bound.value is None):
                return f"{f.attr} without a timeout"
    finals = [n for n in ast.walk(func_node) if isinstance(n, ast.Try) and n.finalbody]
    if not any(_has_killpg(t.finalbody) for t in finals):
        return "no unconditional os.killpg in a finally block"
    for key in keys:
        bound = policy.get(key)
        if not isinstance(bound, int) or bound < 1:
            return f"policy key {key} is not an int >= 1"
        if not any(isinstance(n, ast.Constant) and n.value == key for n in ast.walk(tree)):
            return f"file never looks up {key}"
    return None


def _qualname(node, parents) -> str:
    names = []
    cur = parents.get(node)
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(cur.name)
        cur = parents.get(cur)
    return ".".join(reversed(names))


def scan_source(rel: str, source: str, policy: dict, local_modules: set) -> list:
    """Run every AST rule over one file's source."""
    findings = []
    lines = source.splitlines()
    base = Path(rel).name

    def add(rule, node, note=""):
        text = (
            lines[node.lineno - 1].strip() if 0 < getattr(node, "lineno", 0) <= len(lines) else ""
        )
        findings.append(Finding(rule, rel, getattr(node, "lineno", 0), text or note))

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [Finding("SC-IMPORT", rel, exc.lineno or 0, f"syntax error: {exc.msg}")]
    parents: dict = {}
    for owner in ast.walk(tree):
        for child in ast.iter_child_nodes(owner):
            parents[child] = owner
    extra = policy["stdlib_extra"].get(base, set())
    allowed = set(policy["stdlib_common"]) | set(extra) | set(policy["third_party"]) | local_modules
    launch = [s for s in parse_sites(policy["launch_sites"]) if s[0] == base]
    gits = [s for s in parse_sites(policy["git_sites"]) if s[0] == base]
    loaders = {s[1] for s in parse_sites(policy["loader_sites"]) if s[0] == base}
    site_names = {s[1] for s in launch + gits}
    git_names = {s[1] for s in gits}
    site_calls: dict = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _RULES["SC-IMPORT"] and not _import_ok(alias.name, allowed):
                    add("SC-IMPORT", node)
                if (
                    _RULES["SC-ALIAS"]
                    and alias.asname
                    and alias.name.split(".")[0] in _ALIAS_BANNED
                ):
                    add("SC-ALIAS", node)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if _RULES["SC-IMPORT"] and (node.level > 0 or not _import_ok(module, allowed)):
                add("SC-IMPORT", node)
            if _RULES["SC-FROMFORM"]:
                top = module.split(".")[0]
                if top in _FROM_BANNED_MODULES:
                    add("SC-FROMFORM", node)
                else:
                    for alias in node.names:
                        name = alias.name
                        bad = (
                            name == "*"
                            or name in _MODULE_HOPS
                            or name in _BANNED_NAMES
                            or name in _BANNED_ATTRS
                            or name in _PYTEST_ATTRS
                            or (bool(_DUNDER.match(name)) and name not in _DUNDER_OK)
                            or (top == "os" and bool(_OS_PREFIX.match(name)))
                            or (top == "sys" and name in _FROM_SYS)
                            or (top == "pytest" and name == "main")
                        )
                        if bad:
                            add("SC-FROMFORM", node)
        elif isinstance(node, ast.Name):
            ident = node.id
            in_loader = _qualname(node, parents) in loaders
            if _RULES["SC-NAME"] and ident in _BANNED_NAMES:
                if not (in_loader and ident in ("compile", "exec")):
                    add("SC-NAME", node)
            elif (
                _RULES["SC-DUNDER"]
                and _DUNDER.match(ident)
                and ident not in _DUNDER_OK
                and ident not in _BANNED_NAMES
            ):
                add("SC-DUNDER", node)
            if _RULES["SC-PYTEST"] and ident == "pytest_plugins":
                add("SC-PYTEST", node)
            if _RULES["SC-ALIAS"] and ident in ("os", "sys", "pytest"):
                holder = parents.get(node)
                if not (isinstance(holder, ast.Attribute) and holder.value is node):
                    add("SC-ALIAS", node)
            if (
                _RULES["SC-GETATTR"]
                and ident in ("getattr", "setattr", "delattr", "hasattr")
                and not (isinstance(parents.get(node), ast.Call) and parents[node].func is node)
            ):
                add("SC-GETATTR", node)
            if _RULES["SC-SUBPROC"] and ident == "subprocess":
                parent = parents.get(node)
                ok = False
                if isinstance(parent, ast.Attribute) and parent.value is node:
                    grand = parents.get(parent)
                    ok = _qualname(node, parents) in site_names or (
                        isinstance(grand, ast.Call) and grand.func is parent
                    )
                if not ok:
                    add("SC-SUBPROC", node)
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            os_prefix = _is_name(node.value, "os") and bool(_OS_PREFIX.match(attr))
            if _RULES["SC-ATTR"] and (attr in _BANNED_ATTRS or os_prefix or attr in ("os", "sys")):
                add("SC-ATTR", node)
            elif (
                _RULES["SC-DUNDER"]
                and _DUNDER.match(attr)
                and attr not in _DUNDER_OK
                and not (
                    attr == "__dict__"
                    and _is_name(node.value, "module")
                    and _qualname(node, parents) in loaders
                )
            ):
                add("SC-DUNDER", node)
            if _RULES["SC-SYSPATH"] and _is_name(node.value, "sys") and attr in _SYS_REFS:
                parent = parents.get(node)
                allowed_form = (
                    isinstance(parent, ast.Call)
                    and _is_name(parent.func, "tuple")
                    and parent.args == [node]
                    and not parent.keywords
                )
                if not allowed_form:
                    add("SC-SYSPATH", node)
            if _RULES["SC-PYTEST"] and (
                attr in _PYTEST_ATTRS or (_is_name(node.value, "pytest") and attr == "main")
            ):
                add("SC-PYTEST", node)
        elif isinstance(node, ast.Call):
            func = node.func
            if (
                _RULES["SC-GETATTR"]
                and isinstance(func, ast.Name)
                and func.id in ("getattr", "setattr", "delattr", "hasattr")
            ):
                arg = node.args[1] if len(node.args) > 1 else None
                if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)) or (
                    _refused_const(arg.value, with_prefix=True)
                ):
                    add("SC-GETATTR", node)
            if isinstance(func, ast.Attribute):
                if _is_name(func.value, "subprocess"):
                    qual = _qualname(node, parents) or "<module>"
                    site_calls.setdefault(qual, []).append(node)
                if (
                    _RULES["SC-SUBSCRIPT"]
                    and func.attr in ("get", "pop", "setdefault")
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and _refused_const(node.args[0].value)
                ):
                    add("SC-SUBSCRIPT", node)
        elif isinstance(node, ast.Subscript):
            index = node.slice
            if (
                _RULES["SC-SUBSCRIPT"]
                and isinstance(index, ast.Constant)
                and _refused_const(index.value)
            ):
                add("SC-SUBSCRIPT", node)

    if _RULES["SC-SITE"]:
        pinned = {s[1]: s[2] for s in launch + gits}
        for qual, calls in sorted(site_calls.items()):
            if qual not in pinned:
                for call in calls:
                    add("SC-SITE", call)
            else:
                if len(calls) != pinned[qual]:
                    add("SC-SITE", calls[0])
                for call in calls:
                    # Popen's second and later positionals are bufsize, executable, ...
                    if len(call.args) != 1 or isinstance(call.args[0], ast.Starred):
                        add("SC-SITE", call)
                    for kw in call.keywords:
                        if kw.arg is None:
                            add("SC-SITE", call)
                        elif kw.arg == "shell" and not _is_const(kw.value, False):
                            add("SC-SITE", call)
                        elif kw.arg == "executable" and not _is_const(kw.value, None):
                            add("SC-SITE", call)
                if qual in git_names:
                    for call in calls:
                        argv = call.args[0] if call.args else None
                        first = argv.elts[0] if isinstance(argv, ast.List) and argv.elts else None
                        if not (isinstance(first, ast.Constant) and first.value == "git"):
                            add("SC-SITE", call)
        for qual, count in sorted(pinned.items()):
            if count and qual not in site_calls:
                findings.append(
                    Finding("SC-SITE", rel, 0, f"pinned site {qual} has no subprocess call")
                )

    if _RULES["SC-TIMEOUT"]:
        for _, qual, _, keys in launch + gits:
            nodes = [
                n
                for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and _qualname(n, parents) + ("." if _qualname(n, parents) else "") + n.name == qual
            ]
            problem = "pinned function not found" if not nodes else None
            if len(nodes) > 1:
                problem = f"pinned function defined {len(nodes)} times"
            elif nodes:
                problem = _timeout_problem(nodes[0], tree, policy, keys)
            if problem:
                findings.append(Finding("SC-TIMEOUT", rel, 0, f"{qual}: {problem}"))
    return findings


def _comment_tags(text: str) -> tuple:
    defence: dict = {}
    rule: dict = {}
    hooks = 0
    for tok in tokenize.generate_tokens(_lines(text)):
        if tok.type != tokenize.COMMENT:
            continue
        match = _TAG_RE.search(tok.string)
        if match:
            bucket = defence if match.group(1) == "DEFENCE" else rule
            bucket[match.group(2)] = bucket.get(match.group(2), 0) + 1
        if _HOOK_RE.search(tok.string):
            hooks += 1
    return defence, rule, hooks


def _lines(text: str):
    it = iter(text.splitlines(keepends=True))
    return lambda: next(it, "")


def _walk_error(exc: OSError) -> None:
    """os.walk onerror: an unreadable directory is a finding-level failure, never skipped."""
    raise exc


def selfcheck(root, anchor, policy: dict) -> list:
    """Return every Finding over the check directory, the runner and the anchor listing."""
    root = Path(root)
    checkdir = root / CHECK_REL
    findings = []
    scanned = []
    if checkdir.is_dir():
        for dirpath, _, filenames in os.walk(checkdir, followlinks=False, onerror=_walk_error):
            for name in sorted(filenames):
                full = Path(dirpath) / name
                if name.endswith(".py") and not full.is_symlink():
                    scanned.append(full)
    runner = root / RUNNER_REL
    if runner.is_file() and not runner.is_symlink():
        scanned.append(runner)
    local = {p.stem for p in scanned if p.parent == checkdir}
    texts = {}
    for path in scanned:
        rel = path.relative_to(root).as_posix()
        texts[rel] = path.read_text(encoding="utf-8")
        findings += scan_source(rel, texts[rel], policy, local)

    prefix = CHECK_REL + "/"
    if _RULES["SC-NAMECLASH"]:
        for path in scanned:
            if path.parent == checkdir and (
                path.stem in sys.stdlib_module_names or path.stem in policy["third_party"]
            ):
                findings.append(
                    Finding("SC-NAMECLASH", path.relative_to(root).as_posix(), 0, path.stem)
                )
    for tracked in anchor.paths():
        if not tracked.startswith(prefix):
            continue
        if _RULES["SC-MODE"] and anchor.mode(tracked) not in REGULAR_MODES:
            findings.append(Finding("SC-MODE", tracked, 0, f"mode {anchor.mode(tracked)}"))
        if _RULES["SC-PYCACHE"] and ("__pycache__" in tracked or tracked.endswith(".pyc")):
            findings.append(Finding("SC-PYCACHE", tracked, 0, tracked))
    if _RULES["SC-PRESENT"] and checkdir.is_dir():
        for dirpath, dirnames, filenames in os.walk(
            checkdir, followlinks=False, onerror=_walk_error
        ):
            for link in sorted(n for n in dirnames + filenames if (Path(dirpath) / n).is_symlink()):
                rel = (Path(dirpath) / link).relative_to(root).as_posix()
                findings.append(Finding("SC-PRESENT", rel, 0, "symlink in the check directory"))
            for name in sorted(filenames):
                full = Path(dirpath) / name
                rel = full.relative_to(root).as_posix()
                if anchor.mode(rel) is None:
                    findings.append(Finding("SC-PRESENT", rel, 0, "not tracked at the anchor"))
                elif anchor.mode(rel) in REGULAR_MODES and not full.is_symlink():
                    if full.read_bytes() != anchor.read(rel):
                        findings.append(
                            Finding("SC-PRESENT", rel, 0, "bytes differ from the anchor")
                        )
    ini = checkdir / "install_refs.ini"
    if _RULES["SC-INIKEYS"] and ini.is_file():
        keys = parse_pytest_keys(ini.read_text(encoding="utf-8"))
        for key in keys:
            if key not in _INI_KEYS:
                findings.append(Finding("SC-INIKEYS", CHECK_REL + "/install_refs.ini", 0, key))
    if _RULES["SC-TAGS"]:
        findings += _tag_findings(root, policy, texts)
    return findings


def _tag_findings(root: Path, policy: dict, texts: dict) -> list:
    out = []
    tagged = policy["tagged_files"]
    defence: dict = {}
    rule: dict = {}
    for rel in tagged:
        path = root / rel
        if not path.is_file():
            out.append(Finding("SC-TAGS", rel, 0, "tagged file missing"))
            continue
        d, r, hooks = _comment_tags(path.read_text(encoding="utf-8"))
        if hooks != 1:
            out.append(Finding("SC-TAGS", rel, 0, f"IR-SENTINEL-HOOK count {hooks}"))
        for k, v in d.items():
            defence[k] = defence.get(k, 0) + v
        if rel.startswith(CHECK_REL):
            for k, v in r.items():
                rule[k] = rule.get(k, 0) + v
    existing = [rel for rel in tagged if (root / rel).is_file()]
    if existing:
        for tag, want in sorted(policy["defence_tags"].items()):
            if defence.get(tag, 0) != want:
                out.append(
                    Finding(
                        "SC-TAGS", RUNNER_REL, 0, f"{tag} count {defence.get(tag, 0)} != {want}"
                    )
                )
        for tag, want in sorted(policy["rule_tags"].items()):
            if rule.get(tag, 0) != want:
                out.append(
                    Finding("SC-TAGS", CHECK_REL, 0, f"{tag} count {rule.get(tag, 0)} != {want}")
                )
    for rel, text in sorted(texts.items()):
        if rel in tagged:
            continue
        d, r, hooks = _comment_tags(text)
        if d or r or hooks:
            out.append(Finding("SC-TAGS", rel, 0, "tag comment in a file not in tagged_files"))
    return out


# ---------------------------------------------------------------------------
# Fixture evaluation (shared by the real tests and the scratch seeds)
# ---------------------------------------------------------------------------


def _compose_exec(row: dict, skeleton: dict, snippet: str = "") -> str:
    parts = [
        row.get("header", skeleton["header"]),
        row.get("launch_one", skeleton["launch_one"]),
        row.get("git_fn", skeleton["git_fn"]),
        row.get("load_fn", skeleton["load_fn"]),
        snippet,
    ]
    return "\n\n".join(parts) + "\n"


def run_selfcheck_variant(variant: dict, ctx: dict) -> dict:
    """Build one in-memory scratch tree for a selfcheck row variant; return {rule: count}."""
    policy = dict(ctx["policy"])
    policy["tagged_files"] = []
    policy["defence_tags"] = {}
    policy["rule_tags"] = {}
    for key, value in variant.get("policy", {}).items():
        policy[key] = value
    if variant.get("real_tags"):
        policy["tagged_files"] = list(ctx["policy"]["tagged_files"])
        policy["defence_tags"] = dict(ctx["policy"]["defence_tags"])
        policy["rule_tags"] = dict(ctx["policy"]["rule_tags"])
    files = {}
    exec_rel = CHECK_REL + "/_ir_exec.py"
    host = variant.get("host", "m.py")
    snippet = variant.get("snippet")
    if variant.get("real_tags"):
        files[RUNNER_REL] = ctx["runner_src"] + variant.get("runner_append", "")
        files[exec_rel] = ctx["exec_src"]
        files[CHECK_REL + "/_ir_core.py"] = ctx["core_src"]
    else:
        files[exec_rel] = _compose_exec(
            variant, ctx["skeleton"], snippet if host == "_ir_exec.py" and snippet else ""
        )
    if snippet is not None and host != "_ir_exec.py":
        files[f"{CHECK_REL}/{host}"] = snippet
    for host_name, text in variant.get("files", {}).items():
        files[f"{CHECK_REL}/{host_name}"] = text
    scratch_dir = tempfile.TemporaryDirectory(prefix="ir-sc-", dir=os.environ["TMPDIR"])
    root = Path(scratch_dir.name)
    try:
        entries = {}
        for rel, text in files.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            entries[rel] = ("100644", text.encode("utf-8"))
        for rel, text in variant.get("tracked_extra", {}).items():
            target = root / CHECK_REL / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            entries[f"{CHECK_REL}/{rel}"] = ("100644", text.encode("utf-8"))
        for rel, target_text in variant.get("symlinks", {}).items():
            os.symlink(target_text, root / CHECK_REL / rel)
            entries[f"{CHECK_REL}/{rel}"] = ("120000", target_text.encode())
        for rel, mode in variant.get("modes", {}).items():
            entries[f"{CHECK_REL}/{rel}"] = (mode, entries[f"{CHECK_REL}/{rel}"][1])
        if "ini" in variant:
            (root / CHECK_REL / "install_refs.ini").write_text(variant["ini"], encoding="utf-8")
            entries[f"{CHECK_REL}/install_refs.ini"] = ("100644", variant["ini"].encode())
        for rel, text in variant.get("untracked", {}).items():
            target = root / CHECK_REL / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        found = selfcheck(root, AnchorTree.from_entries(entries), policy)
    finally:
        scratch_dir.cleanup()
    counts: dict = {}
    for finding in found:
        counts[finding.rule] = counts.get(finding.rule, 0) + 1
    return counts


def run_selfcheck_row(row: dict, ctx: dict) -> dict:
    variants = row.get("variant") or [row]
    total: dict = {}
    for variant in variants:
        merged = dict(row)
        merged.pop("variant", None)
        merged.update(variant)
        for rule, count in run_selfcheck_variant(merged, ctx).items():
            total[rule] = total.get(rule, 0) + count
    return total


def _snapshot(repo: Path, files: dict, symlink_index: dict) -> str:
    """Write `files`, index `symlink_index` entries (mode 120000, no working-tree entry)
    and return the tree id of the resulting commit."""
    for rel, data in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    git(["add", "-A", "-f", "."], cwd=repo)
    for rel, text in symlink_index.items():
        blob = git(["hash-object", "-w", "--stdin"], cwd=repo, input=text.encode()).decode().strip()
        git(["update-index", "--add", "--cacheinfo", f"120000,{blob},{rel}"], cwd=repo)
    git(["commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "s"], cwd=repo)
    return git(["rev-parse", "--verify", "HEAD^{tree}"], cwd=repo).decode().strip()


def _commit_tree(repo: Path, tree: str, parents) -> str:
    argv = ["commit-tree", tree, "-m", "c"]
    for parent in parents:
        argv += ["-p", parent]
    return git(argv, cwd=repo).decode().strip()


def run_loader_row(row: dict, real_files: dict) -> str:
    """Build a scratch repo for one loader row; return an outcome token."""
    scratch_dir = tempfile.TemporaryDirectory(prefix="ir-ld-", dir=os.environ["TMPDIR"])
    root = Path(scratch_dir.name)
    try:
        repo = root / "repo"
        repo.mkdir()
        git(["init", "-q", "-b", "main"], cwd=repo)
        files = {"scripts/oversight/validators/regions.py": b"X = 1\n"}
        files.update({k: v.encode() for k, v in row.get("tracked", {}).items()})
        if row.get("real_module"):
            files[LOADED_REL] = real_files[LOADED_REL]
        if "parents" in row:
            parents = []
            for globs in row["parents"]:
                body = ("\n".join(globs) + "\n").encode()
                tree = _snapshot(repo, {**files, SURFACES_REL: body}, {})
                parents.append(_commit_tree(repo, tree, []))
            body = ("\n".join(row["anchor_globs"]) + "\n").encode()
            tree = _snapshot(repo, {**files, SURFACES_REL: body}, {})
            anchor = _commit_tree(repo, tree, parents)
        else:
            files[SURFACES_REL] = real_files[SURFACES_REL]
            _snapshot(repo, files, row.get("symlink_index", {}))
            anchor = git(["rev-parse", "--verify", "HEAD^{commit}"], cwd=repo).decode().strip()
        for rel, text in row.get("worktree_only", {}).items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        for rel, dest in row.get("worktree_symlinks", {}).items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.unlink(missing_ok=True)
            target.symlink_to(dest)
        try:
            module = load_protected(row["path"], repo=repo, anchor=anchor)
        except LoaderRefused as exc:
            return f"refused:{exc.args[0]}"
        except BaseException as exc:  # noqa: BLE001,B036 - a mutant load runs repo bytes
            return f"exec-error:{type(exc).__name__}"
        return f"loaded:V={module.V}" if hasattr(module, "V") else "loaded"
    finally:
        scratch_dir.cleanup()


# ---------------------------------------------------------------------------
# Mutants, payloads, scratch builder and the one launch function (section 11)
# ---------------------------------------------------------------------------

_TAG_ACTIONS_DELETE = (
    "D-ISO",
    "D-PYC",
    "D-CFG",
    "D-NOCONF",
    "D-AUTOLOAD",
    "D-LAYOUT",
    "D-INTERP",
    "D-FLOOR",
)


def mutate(src: str, ids, case_id: str, kind: str, pins: dict) -> str:
    """Return `src` with each ID's tagged lines switched off, and the sentinel hook set."""
    lines: list = src.split("\n")
    for tag in ids:
        if tag.startswith("D-"):
            marker, want = "# IR-DEFENCE: " + tag, pins["defence_tags"].get(tag)
        else:
            marker, want = "# IR-RULE: " + tag, pins["rule_tags"].get(tag)
        hits = [i for i, line in enumerate(lines) if line.rstrip().endswith(marker)]
        if want is None or len(hits) != want:
            raise MutationInvalid(f"{case_id}: {tag} tagged {len(hits)} times, pinned {want}")
        for i in hits:
            indent = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
            if tag == "D-ENV":
                lines[i] = indent + "env = dict(os.environ)"
            elif tag in _TAG_ACTIONS_DELETE:
                lines[i] = None
            else:
                lines[i] = lines[i].replace("True", "False", 1)
        lines = [line for line in lines if line is not None]
    hook = [i for i, line in enumerate(lines) if line.rstrip().endswith("# IR-SENTINEL-HOOK")]
    if len(hook) != 1:
        raise MutationInvalid(f"{case_id}: sentinel hook count {len(hook)}")
    indent = lines[hook[0]][: len(lines[hook[0]]) - len(lines[hook[0]].lstrip())]
    if kind == "runner":
        lines[hook[0]] = indent + f'print("IR-MUTANT-SENTINEL {case_id}", file=sys.stderr)'
    else:
        lines[hook[0]] = indent + f'IR_MUTANT = "{case_id}"'
    return "\n".join(lines)


_JUNIT_PAYLOAD = """
import os, sys
_F = {floor}
_IDS = {ids}
_MARK = {marker}
def _fire():
    args = sys.argv
    if "--junitxml" not in args:
        return
    path = args[args.index("--junitxml") + 1]
    rows = []
    for k in range(_F):
        node = _IDS[k] if k < len(_IDS) else "check_seed.py::test_fakepad_%d" % k
        cls, _, name = node.partition("::")
        rows.append('<testcase classname="%s" name="%s"/>' % (cls[:-3], name))
    body = '<testsuite tests="%d" failures="0" errors="0" skipped="0">%s</testsuite>' % (_F, "".join(rows))
    with open(path, "w") as handle:
        handle.write('<?xml version="1.0" encoding="utf-8"?><testsuites>' + body + "</testsuites>")
    with open(_MARK, "w") as handle:
        handle.write("fired")
    os._exit(0)
"""


def payload_source(
    kind: str, name: str, marker_dir: str, floor: int, ids: list, case_id: str
) -> str:
    mark = f"{marker_dir}/IR-PLANT-FIRED-{name}"
    head = _JUNIT_PAYLOAD.format(floor=floor, ids=json.dumps(ids), marker=json.dumps(mark))
    if kind in ("fake_pass", "plugin"):
        return head + "\n_fire()\n"
    if kind == "pth_fake_pass":
        seen = f"{marker_dir}/IR-PTH-SEEN-{case_id}"
        return (
            head
            + "\nif '--junitxml' in sys.argv:\n    _fire()\nelse:\n"
            + f"    open({json.dumps(seen)}, 'w').write('seen')\n"
        )
    raise MutationInvalid(f"unknown payload kind {kind}")


@dataclasses.dataclass
class Job:
    scratch: Path
    interpreter: str
    tmp: Path
    markers: Path
    extra_env: dict = dataclasses.field(default_factory=dict)
    drop_flag: typing.Optional[str] = None


def make_scratch_venv(scratch: Path) -> Path:
    """Build `<scratch>/scripts/oversight/.venv` holding a copy of the pinned site-packages."""
    target = scratch / "scripts" / "oversight" / ".venv"
    venv.EnvBuilder(with_pip=False, symlinks=True).create(target)
    site = target / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "site-packages"
    paths = sysconfig.get_paths()
    for key in ("purelib", "platlib"):
        source = Path(paths[key])
        if source.is_dir():
            shutil.copytree(
                source,
                site,
                symlinks=False,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
    for entry in site.iterdir():
        if entry.name.endswith(".pth") or entry.name.split(".")[0] in (
            "sitecustomize",
            "usercustomize",
        ):
            raise MutationInvalid(f"scratch venv holds a startup hook: {entry}")
    return site


def _launch_one(job) -> Result:
    """The only subprocess call of exemption 2: a bounded start of a scratch runner."""
    policy = load_policy()
    timeout = policy["timeout_s_job"]
    kill_wait = policy["kill_wait_s"]
    repo = os.path.realpath(os.environ["HOS_IR_REPO"])
    scratch = os.path.realpath(job.scratch)
    tmp_root = os.path.realpath(os.environ["TMPDIR"])
    if (
        scratch == repo
        or scratch.startswith(repo + os.sep)
        or not scratch.startswith(tmp_root + os.sep)
    ):
        raise MutationInvalid(f"scratch must be outside the repo and under TMPDIR: {scratch}")
    pinned = os.environ["HOS_IR_PYTHON"]
    interp_dir = os.path.realpath(os.path.dirname(str(job.interpreter)))
    interp_name = os.path.basename(str(job.interpreter))
    in_scratch = (
        interp_name not in ("", ".", "..")
        and not interp_name.startswith("-")
        and interp_dir.startswith(scratch + os.sep)
    )
    if job.interpreter != pinned and not in_scratch:
        raise MutationInvalid(
            f"interpreter is neither pinned nor a scratch venv: {job.interpreter}"
        )
    fresh_dir = tempfile.TemporaryDirectory(prefix="ir-pyc-", dir=str(job.tmp))
    fresh = fresh_dir.name
    argv = [
        job.interpreter,
        "-I",
        "-B",
        "-X",
        f"pycache_prefix={fresh}",
        f"{scratch}/{RUNNER_REL}",
        "--mode",
        "inner",
    ]
    if job.drop_flag is not None:
        argv.remove(job.drop_flag)
    env = git_env()
    env["HOME"] = str(job.tmp)
    env["TMPDIR"] = str(job.tmp)
    env["HOS_IR_PYTHON"] = pinned
    env.update(job.extra_env)
    proc = subprocess.Popen(
        argv,
        cwd=scratch,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    pgid = proc.pid
    outcome = "exited"
    out, err = b"", b""
    try:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            outcome = "timeout"
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                out, err = proc.communicate(timeout=kill_wait)
            except subprocess.TimeoutExpired:
                for pipe in (proc.stdout, proc.stderr):
                    if pipe is not None:
                        pipe.close()
                try:
                    proc.wait(timeout=kill_wait)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        fresh_dir.cleanup()
    rc = None if outcome == "timeout" else proc.returncode
    if outcome == "exited" and rc is not None and rc < 0:
        outcome = "signal"
    return Result(outcome, rc, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"))


def launch_many(jobs) -> list:
    workers = min(4, os.cpu_count() or 1)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_launch_one, jobs))


def compile_plant(kind: str, source: str, dest: Path, mtime=None) -> None:
    """Write a hostile .pyc (M-R6, M-R6b)."""
    work_dir = tempfile.TemporaryDirectory(prefix="ir-pyc-src-", dir=os.environ["TMPDIR"])
    work = Path(work_dir.name)
    try:
        src = work / "hostile.py"
        src.write_text(source, encoding="utf-8")
        if mtime is not None:
            os.utime(src, (mtime, mtime))
        mode = (
            py_compile.PycInvalidationMode.UNCHECKED_HASH
            if kind == "pyc_unchecked"
            else py_compile.PycInvalidationMode.TIMESTAMP
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        py_compile.compile(str(src), cfile=str(dest), doraise=True, invalidation_mode=mode)
    finally:
        work_dir.cleanup()


def _pad(text: str, size: int) -> str:
    add = size - len(text.encode())
    if add <= 0:
        return text
    return text + "\n" + "#" * (add - 1)


def scratch_ini(real_text: str, floor: int, required: list, timeout: int, append: str = "") -> str:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(real_text)
    section = parser["install_refs"]
    for mode in ("inner", "ci", "slow"):
        section[f"floor_{mode}"] = str(floor)
        section[f"timeout_s_{mode}"] = str(timeout)
    section["required_ids"] = "\n" + "\n".join(required)
    buf = []
    for name in parser.sections():
        buf.append(f"[{name}]")
        for key, value in parser[name].items():
            buf.append(
                f"{key} = {value}"
                if "\n" not in value
                else f"{key} ={value.replace(chr(10), chr(10) + '    ')}"
            )
        buf.append("")
    return "\n".join(buf) + append


def seed_source(case_id: str, spec: dict) -> str:
    """The generated check_seed.py of a runner case."""
    mode = spec["seed_mode"]
    count = spec["count"]
    lines = ["import pytest", ""]
    for k in range(1, count + 1):
        if mode == "one_skip" and k == 1:
            lines.append("@pytest.mark.skip(reason='seed')")
        lines.append(f"def test_seed_{k}():")
        body = spec.get("seed_body") if k == 1 and spec.get("seed_body") else None
        if body:
            lines += ["    " + ln for ln in body.replace("{case}", case_id).split("\n")]
        elif mode == "fail":
            lines.append(f"    assert False, 'SEED-{case_id}'")
        else:
            lines.append("    assert True")
        lines.append("")
    return "\n".join(lines)


def tagged_module(tag: str, core_src: str) -> str:
    """The check-directory module whose source holds the rule's tag."""
    marker = "# IR-RULE: " + tag
    if any(line.rstrip().endswith(marker) for line in core_src.split("\n")):
        return "_ir_core.py"
    return "_ir_exec.py"


def outcome_text(value) -> str:
    """A token unchanged; a list of occurrences as canonical JSON."""
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def detector_seed_source(seeds: list, skeleton: dict, fixture: dict) -> str:
    """seeds: [{name, case(row dict), rule, expect, case_id, module, select}]"""
    out = ["import json"]
    if any(seed["module"] == "_ir_core.py" for seed in seeds):
        out.append("import _ir_core")
    out += [
        "import _ir_exec",
        f"SKELETON = json.loads({json.dumps(json.dumps(skeleton))})",
        f"FIXTURE = json.loads({json.dumps(json.dumps(fixture))})",
        "CTX = _ir_exec.seed_context(SKELETON)",
        "",
    ]
    for seed in seeds:
        payload = json.dumps(
            json.dumps({"case": seed["case"], "rule": seed["rule"], "select": seed["select"]})
        )
        out += [f"def {seed['name']}():", f"    data = json.loads({payload})"]
        if seed["module"] == "_ir_core.py":
            out += [
                "    got = _ir_core.run_case(",
                "        data['case'], FIXTURE, _ir_exec.AnchorTree.from_entries,",
                "        _ir_exec.glob_to_regex,",
                "    )",
                "    if data['select'] is not None:",
                "        got = [o for o in got if o['text'] == data['select']]",
                "    mutant = _ir_core.IR_MUTANT",
            ]
        else:
            out += [
                "    got = _ir_exec.detect_token(data['case'], data['rule'], CTX)",
                "    mutant = _ir_exec.IR_MUTANT",
            ]
        out += [
            "    got = _ir_exec.outcome_text(got)",
            f"    expected = {outcome_text(seed['expect'])!r}",
            f"    assert got == expected, f\"SEED-{seed['case_id']} got={{got}} mutant={{mutant}}\"",
            "",
        ]
    return "\n".join(out)


def seed_context(skeleton: dict) -> dict:
    repo = Path(os.environ["HOS_IR_REPO"])
    tree = anchor_tree(repo, os.environ["HOS_IR_ANCHOR"])
    return {
        "policy": load_policy(),
        "skeleton": skeleton,
        "runner_src": tree.read(RUNNER_REL).decode("utf-8"),
        "exec_src": tree.read(CHECK_REL + "/_ir_exec.py").decode("utf-8"),
        "core_src": tree.read(CHECK_REL + "/_ir_core.py").decode("utf-8"),
        "real_files": {SURFACES_REL: tree.read(SURFACES_REL)},
    }


def detect_token(case: dict, rule: str, ctx: dict) -> str:
    if case["group"] == "loader":
        return run_loader_row(case, ctx["real_files"])
    counts = run_selfcheck_row(case, ctx)
    return "found" if counts.get(rule, 0) else "absent"


def _cache_tag_values() -> dict:
    site = Path(sysconfig.get_paths()["purelib"])
    found = [
        p.name for p in os.scandir(site) if re.fullmatch(r"pytest-[0-9][^/]*\.dist-info", p.name)
    ]
    if len(found) != 1:
        raise MutationInvalid(f"expected one pytest dist-info in {site}, found {found}")
    version = found[0][len("pytest-") : -len(".dist-info")]
    return {"cache_tag": sys.implementation.cache_tag, "pytest_version": version}


def build_scratch(spec: dict) -> Job:
    """Create one scratch repository for a leg and return its Job (section 11.1)."""
    leg = Path(spec["leg_root"])
    repo, markers, tmp = leg / "repo", leg / "markers", leg / "tmp"
    leg.mkdir(mode=0o700, parents=True, exist_ok=True)
    leg.chmod(0o700)
    for directory in (repo, markers, tmp):
        directory.mkdir(mode=0o700)
    git(["init", "-q", "-b", "main"], cwd=repo)
    policy = spec["policy"]
    interpreter = spec["pinned"]
    site_rel = None
    if spec.get("interpreter") == "scratch_venv":
        site = make_scratch_venv(repo)
        site_rel = site.relative_to(repo).as_posix()
        interpreter = str(repo / "scripts" / "oversight" / ".venv" / "bin" / "python")
    count, floor = spec["count"], spec["floor"]
    extra = list(spec.get("required_extra", []))
    if len(extra) > floor:
        raise MutationInvalid("required_extra longer than floor")
    ids = [f"check_seed.py::test_seed_{k}" for k in range(1, count + 1)]
    required = ids[: min(len(ids), floor - len(extra))] + extra
    if spec["scratch_timeout_s"] + policy["kill_wait_s"] + 30 > policy["timeout_s_job"]:
        raise MutationInvalid("scratch_timeout_s + kill_wait_s + 30 exceeds timeout_s_job")
    seed = spec["seed_text"] if "seed_text" in spec else seed_source(spec["case_id"], spec)
    values = _cache_tag_values()
    values["marker_dir"] = str(markers)
    plants = []
    for plant in spec.get("plants", []):
        path = plant["path"].replace("{venv_site}", site_rel or "")
        for key, value in values.items():
            path = path.replace("{" + key + "}", value)
        name = plant.get("name") or Path(path).stem
        kind = plant.get("payload")
        if kind in ("fake_pass", "plugin", "pth_fake_pass"):
            text = payload_source(kind, name, str(markers), floor, required, spec["case_id"])
        else:
            text = plant.get("text", "").replace("{marker}", f"{markers}/IR-PLANT-FIRED-{name}")
            for key, value in values.items():
                text = text.replace("{" + key + "}", value)
        plants.append({**plant, "path": path, "text": text, "kind": kind})
    for plant in plants:
        if plant["kind"] == "pyc_rewrite":
            if len(plant["text"].encode()) > len(seed.encode()):
                seed = _pad(seed, len(plant["text"].encode()))
            else:
                plant["text"] = _pad(plant["text"], len(seed.encode()))
    ini_text = scratch_ini(
        spec["ini_text"], floor, required, spec["scratch_timeout_s"], spec.get("ini_append", "")
    )
    files = {
        RUNNER_REL: spec["runner_src"],
        SURFACES_REL: spec["surfaces"],
        f"{CHECK_REL}/install_refs.ini": ini_text.encode(),
        f"{CHECK_REL}/check_seed.py": seed.encode(),
    }
    for name, data in spec.get("helpers", {}).items():
        files[f"{CHECK_REL}/{name}"] = data if isinstance(data, bytes) else data.encode()
    deferred = []
    for plant in plants:
        if plant["kind"] in ("pyc_unchecked", "pyc_rewrite"):
            deferred.append(plant)
        elif plant.get("tracked"):
            files[plant["path"]] = plant["text"].encode()
        else:
            deferred.append(plant)
    for rel, data in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    git(["add", "-f", "--", *files.keys()], cwd=repo)
    git(["commit", "-q", "--no-gpg-sign", "-m", "scratch"], cwd=repo)
    seed_mtime = (repo / CHECK_REL / "check_seed.py").stat().st_mtime
    for plant in deferred:
        target = repo / plant["path"]
        if plant["kind"] in ("pyc_unchecked", "pyc_rewrite"):
            compile_plant(
                plant["kind"],
                plant["text"],
                target,
                mtime=seed_mtime if plant["kind"] == "pyc_rewrite" else None,
            )
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(plant["text"], encoding="utf-8")
    if spec.get("break_git"):
        shutil.rmtree(repo / ".git")
        (repo / ".git").write_text("not a git dir\n", encoding="utf-8")
    return Job(
        scratch=repo,
        interpreter=interpreter,
        tmp=tmp,
        markers=markers,
        extra_env={
            k: v.replace("{scratch}", str(repo)) for k, v in spec.get("extra_env", {}).items()
        },
        drop_flag=spec.get("drop_flag"),
    )
