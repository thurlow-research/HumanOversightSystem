"""Reference extractor for the install-completeness check (#2653 S2a-2), part 1 of 3.

Reads one Python or agent-prose file through an anchor tree and reports every reference to
another repository file. Shell follows in part 2, and the two checks on the human-written
exception entries (`dynamic:` and `withheld:`) in part 3. The one rule is ADR-2542 11.1: any
doubt is drift. Design: `docs/v0.7.0/TD-2542-S2a-2-reference-extractor.md`; section numbers
below are its.

The module is pure. It reads only through the tree it is given, starts no process, opens
no file and never runs the text it reads.
"""

from __future__ import annotations

import ast
import dataclasses
import posixpath
import re
import sys

IR_MUTANT = None  # IR-SENTINEL-HOOK

# Detection rules (section 8.8). A rule that is off behaves as if it did not exist.
_RULES = {}
_RULES["T1"] = True  # IR-RULE: T1
_RULES["T1-TOP"] = True  # IR-RULE: T1-TOP
_RULES["T3"] = True  # IR-RULE: T3
_RULES["T3-FILE"] = True  # IR-RULE: T3-FILE
_RULES["T3-ANCHOR"] = True  # IR-RULE: T3-ANCHOR
_RULES["T3-CTOR"] = True  # IR-RULE: T3-CTOR
_RULES["T5"] = True  # IR-RULE: T5
_RULES["T6"] = True  # IR-RULE: T6
_RULES["DEVNULL"] = True  # IR-RULE: DEVNULL
_RULES["WHOLEWORD"] = True  # IR-RULE: WHOLEWORD
_RULES["P1"] = True  # IR-RULE: P1
_RULES["ESCAPE"] = True  # IR-RULE: ESCAPE
_RULES["DANGLING"] = True  # IR-RULE: DANGLING
_RULES["E-MOD"] = True  # IR-RULE: E-MOD
_RULES["E-MOD-SIB"] = True  # IR-RULE: E-MOD-SIB
_RULES["MOD-UNKNOWN"] = True  # IR-RULE: MOD-UNKNOWN
_RULES["E-MOD-IMPORTLIB"] = True  # IR-RULE: E-MOD-IMPORTLIB
_RULES["E-REL"] = True  # IR-RULE: E-REL
_RULES["E-PKG"] = True  # IR-RULE: E-PKG
_RULES["E-ANC"] = True  # IR-RULE: E-ANC
_RULES["P3-ANCHOR"] = True  # IR-RULE: P3-ANCHOR
_RULES["UNPARSE"] = True  # IR-RULE: UNPARSE
_RULES["DOCSKIP"] = True  # IR-RULE: DOCSKIP
_RULES["PROSE-S0"] = True  # IR-RULE: PROSE-S0
_RULES["PROSE-S1"] = True  # IR-RULE: PROSE-S1
_RULES["PROSE-RR"] = True  # IR-RULE: PROSE-RR
_RULES["PROSE-S2B"] = True  # IR-RULE: PROSE-S2B
_RULES["PROSE-S3"] = True  # IR-RULE: PROSE-S3

REGULAR_MODES = ("100644", "100755")
_CODE_ROOTS = ("bootstrap", "scripts", "bin")

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_OPTION_PREFIX = re.compile(r"(?:" + _NAME + r"|--[A-Za-z][A-Za-z0-9-]*)=")
# Plain characters (section 8.2.4).
_PLAIN = re.compile(r"[A-Za-z0-9_.@%+/-]*")
_MODULE_ROOTS = r"(?:scripts|bin|bootstrap|tests)"
_T4_HEAD = r"(?:\b|(?<=m))" + _MODULE_ROOTS + r"\."
_T4 = re.compile(_T4_HEAD + r"[A-Za-z_\0]")
_DOTTED = re.compile(_MODULE_ROOTS + r"(?:\." + _NAME + r")+")


# ---------------------------------------------------------------------------
# Results (section 8.1)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Occurrence:
    """One reported reference, or one failure."""

    file: str
    line: int
    col: int
    text: str
    outcome: str  # "edge" | "no_node" | "drift"
    rule: str  # the positive rule, or the drift reason
    nodes: tuple = ()
    var: str = ""  # section 8.5
    detail: str = ""  # section 8.6


@dataclasses.dataclass(frozen=True)
class Scan:
    """The occurrences of one file and, for shell, its bindings (section 8.2.6)."""

    occurrences: tuple
    bindings: tuple = ()


def _edge(rule: str, nodes) -> tuple[str, str, tuple]:
    return ("edge", rule, tuple(nodes))


def _no_node(rule: str) -> tuple[str, str, tuple]:
    return ("no_node", rule, ())


def _drift(reason: str) -> tuple[str, str, tuple]:
    return ("drift", reason, ())


def _in_order(occurrences: list) -> tuple:
    """Sort by line and column. The sort is stable, so an enclosing expression stays first."""
    return tuple(sorted(occurrences, key=lambda o: (o.line, o.col)))


class _Lines:
    """Line and column of a character offset, without rescanning the text."""

    def __init__(self, text: str) -> None:
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, pos: int) -> int:
        low, high = 0, len(self.starts)
        while high - low > 1:
            mid = (low + high) // 2
            if self.starts[mid] <= pos:
                low = mid
            else:
                high = mid
        return low + 1

    def col(self, pos: int) -> int:
        return pos - self.starts[self.line(pos) - 1] + 1


# ---------------------------------------------------------------------------
# Tree index and triggers (sections 8.1 and 8.2.3)
# ---------------------------------------------------------------------------


def _alternation(names) -> re.Pattern:
    if not names:
        return re.compile("(?!)")
    return re.compile("(?:" + "|".join(map(re.escape, sorted(names))) + ")/")


class _Index:
    """What the rules ask about a tree. Refuses a non-regular entry (C-28)."""

    def __init__(self, tree) -> None:
        paths = tree.paths()
        for path in paths:
            if tree.mode(path) not in REGULAR_MODES:
                raise ValueError(f"non-regular entry: {path!r}")
        self.tree = tree
        self.files = frozenset(paths)
        self.dirs = frozenset(tree.dirs()) | {"."}
        self.top = frozenset(p.split("/")[0] for p in self.files if "/" in p)
        below = {d.rsplit("/", 1)[-1] for d in self.dirs if d.split("/")[0] in _CODE_ROOTS}
        self.code_dirs = frozenset(below | (self.top & set(_CODE_ROOTS)))
        self.other_dirs = self.top - self.code_dirs
        self.t1 = _alternation(self.code_dirs)
        self.t1_top = _alternation(self.other_dirs)
        self.script_names = frozenset(
            p.rsplit("/", 1)[-1]
            for p in self.files
            if p.split("/")[0] in _CODE_ROOTS and "/" in p and p.endswith((".sh", ".py"))
        ) - {"__init__.py"}

    def is_dir_name(self, text: str) -> bool:
        """`text` is in D, as far as the T1 rules that are on cover it."""
        return bool(
            (_RULES["T1"] and text in self.code_dirs)
            or (_RULES["T1-TOP"] and text in self.other_dirs)
        )

    def has_t1(self, text: str) -> bool:
        return bool(
            (_RULES["T1"] and self.t1.search(text))
            or (_RULES["T1-TOP"] and self.t1_top.search(text))
        )

    def first_t1(self, text: str):
        """Offset of the first `<d>/` in `text`, or None."""
        found = []
        if _RULES["T1"]:
            found.append(self.t1.search(text))
        if _RULES["T1-TOP"]:
            found.append(self.t1_top.search(text))
        return min((m.start() for m in found if m), default=None)

    def has_t6(self, text: str) -> bool:
        """The last segment of `text` is the name of a tracked script (T6)."""
        prefix = _OPTION_PREFIX.match(text)
        rest = text[prefix.end() :] if prefix else text
        return _RULES["T6"] and rest.rsplit("/", 1)[-1] in self.script_names

    def node(self, path: str, kind: str = "file") -> str:
        prefix = {"file": "", "pkg": "pkg:", "anc": "anc:"}[kind]
        return prefix + path + ("" if path in self.files else "?")


_CACHE: list = []


def _index(tree) -> _Index:
    held = _CACHE[:1]
    index = held[0] if held and held[0].tree is tree else _Index(tree)
    _CACHE[:] = [index]
    return index


# ---------------------------------------------------------------------------
# Placing a path (sections 8.2.4 steps 8 and "placing")
# ---------------------------------------------------------------------------


def _first_segment(value: str) -> str:
    return (value[2:] if value.startswith("./") else value).split("/")[0]


def _place(index: _Index, policy, path: str, plain_text: str, tag: str) -> tuple:
    """Decide a normalised path under the tag `p1`, `p2` or `p3`."""
    if _RULES["ESCAPE"] and (path == ".." or path.startswith(("../", "/"))):
        return _drift("escapes")
    if path in index.files:
        return _edge(tag, [index.node(path)])
    if path in index.dirs:
        return _no_node(tag)
    if path.split("/")[0] in policy["noncode_allowlist"] and _PLAIN.fullmatch(plain_text):
        return _no_node(tag)
    if _RULES["DANGLING"]:
        return _drift(tag + "-unresolved")
    return _edge(tag, [index.node(path)])


def _p1(index: _Index, policy, value: str) -> tuple:
    """A fully literal path candidate (WHOLEWORD, then P1)."""
    if _first_segment(value) not in index.top:
        if _RULES["WHOLEWORD"]:
            return _drift("partial-word")
        start = index.first_t1(value)
        value = value if start is None else value[start:]
    if not _RULES["P1"]:
        return _drift("unclassified")
    return _place(index, policy, posixpath.normpath(value), value, "p1")


# ---------------------------------------------------------------------------
# Modules (section 8.3.2)
# ---------------------------------------------------------------------------


def _resolve_module(index: _Index, name: str, base: str = ""):
    """(nodes as (kind, path), package directory or None), or (None, None)."""
    prefix = base + "/" if base else ""
    parts = name.split(".")
    stem = prefix + "/".join(parts)
    package = None
    if _RULES["E-PKG"] and stem + "/__init__.py" in index.files:
        nodes, package = [("pkg", stem + "/__init__.py")], stem
    elif stem + ".py" in index.files:
        nodes = [("file", stem + ".py")]
    elif _RULES["E-PKG"] and stem in index.dirs:
        nodes, package = [("pkg", stem + "/__init__.py")], stem
    else:
        return None, None
    if _RULES["E-ANC"]:
        for depth in range(1, len(parts)):
            nodes.append(("anc", prefix + "/".join(parts[:depth]) + "/__init__.py"))
    return nodes, package


def _module_nodes(index: _Index, nodes: list) -> tuple:
    """Node strings, sorted by path. A path that is both `pkg:` and `anc:` is `pkg:`."""
    kinds: dict = {}
    for kind, path in nodes:
        if kinds.get(path, "anc") == "anc":
            kinds[path] = kind
    return tuple(index.node(path, kinds[path]) for path in sorted(kinds))


def _run_module(index: _Index, name: str) -> tuple:
    """A module that `-m` runs: a package also needs a tracked `__main__.py`."""
    nodes, package = _resolve_module(index, name)
    if nodes is None:
        return _drift("module-unresolved")
    if package:
        if package + "/__main__.py" not in index.files:
            return _drift("module-unresolved")
        nodes.append(("file", package + "/__main__.py"))
    return _edge("module", _module_nodes(index, nodes))


# ---------------------------------------------------------------------------
# Python (section 8.3)
# ---------------------------------------------------------------------------

_CONSTRUCTORS = frozenset(("Path", "PurePath", "PosixPath", "PurePosixPath"))
_PATH_METHODS = (
    "resolve",
    "absolute",
    "joinpath",
    "with_name",
    "with_suffix",
    "with_stem",
    "expanduser",
    # These keep the path they are called on.
    "as_posix",
    "relative_to",
    "with_segments",
    "readlink",
    "strip",
    "rstrip",
    "lstrip",
    "removesuffix",
    "removeprefix",
    "replace",
    "format",
    "format_map",
)
_TAINT_CALLS = _CONSTRUCTORS | {"str", "fspath", "abspath", "realpath", "dirname"}
_TAINT_CALLS |= {"join", "normpath", "format", "format_map"}
_TAINT_CALLS |= {"relpath", "normcase", "expanduser", "expandvars", "fsdecode", "fsencode"}
_LISTING_METHODS = ("glob", "rglob", "iterdir", "with_name", "with_suffix", "with_stem", "walk")
# These list the directory they are given.
_DIRECTORY_CALLS = ("listdir", "scandir", "walk", "fwalk", "glob", "iglob")
_IMPORT_CALLS = ("import_module", "__import__")
# A `}` or a `%` field directly before a `/`. Every repeat is possessive, and the mapping key is
# bounded: a key that is nested or longer than the bound counts as a field with a `/`.
_FIELD_SLASH = re.compile(
    r"\}/"
    r"|%(?:\([^()]{0,256}+\))?+[-#0 +]*+[\d*]*+(?:\.[\d*]++)?+(?:[hlL](?=[a-zA-Z]))?+[a-zA-Z]/"
    r"|%\([^()]{0,256}+[^)]"
)
_HARMLESS = (ast.Compare, ast.Lambda, ast.comprehension)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_T5_LITERAL = re.compile(_T4_HEAD + r"(?:$|[A-Za-z_])")
_T5_FORMAT = re.compile(_T4_HEAD + r"[%{]")
_T5_TAIL = re.compile(_T4_HEAD + "$")
_MODULE_NAME = re.compile(_NAME + r"(?:\." + _NAME + r")*")


def _literal(node):
    """The value of a `str` constant, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _text(node):
    """As `_literal`, and a `bytes` constant too: for T3 and the directory taint."""
    if isinstance(node, ast.Constant) and isinstance(node.value, bytes):
        return node.value.decode("utf-8", "surrogateescape")
    return _literal(node)


def _call_name(node) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _is_method(node, names) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in names
    )


def _is_str_call(node) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "str"
        and len(node.args) == 1
        and not node.keywords
    )


def _unwrap_str(node):
    while _is_str_call(node):
        node = node.args[0]
    return node


def _is_constructor(node) -> bool:
    if not isinstance(node, ast.Call) or node.keywords:
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id in _CONSTRUCTORS
    return (
        isinstance(func, ast.Attribute)
        and func.attr in _CONSTRUCTORS
        and isinstance(func.value, ast.Name)
        and func.value.id == "pathlib"
    )


def _is_os_path(node, names) -> bool:
    """A literal `os.path.<name>(...)` call, name in `names`."""
    if not _is_method(node, names) or node.keywords:
        return False
    module = node.func.value
    return (
        isinstance(module, ast.Attribute)
        and module.attr == "path"
        and isinstance(module.value, ast.Name)
        and module.value.id == "os"
    )


def _is_parents_item(node) -> bool:
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "parents"
    )


def _is_file_name(node) -> bool:
    return isinstance(node, ast.Name) and node.id == "__file__"


def _join_of(node):
    """(base, segments) of a join in any spelling, else None."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return node.left, [node.right]
    if _is_method(node, ("joinpath",)):
        return node.func.value, list(node.args)
    if _is_constructor(node) and (
        any(isinstance(a, ast.Starred) for a in node.args)
        or (len(node.args) > 1 and _literal(node.args[0]) is None)
    ):
        return node.args[0], list(node.args[1:])
    if not isinstance(node, ast.Call) or not node.args or _call_name(node) != "join":
        return None
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, (ast.Constant, ast.JoinedStr)):
        return None
    if isinstance(func, ast.Name) or len(node.args) > 1 or _is_os_path(node, ("join",)):
        return node.args[0], list(node.args[1:])
    return None


def _is_path_shape(node) -> bool:
    return bool(
        _is_str_call(node)
        or _join_of(node)
        or _is_constructor(node)
        or _is_os_path(node, ("abspath", "realpath", "dirname"))
        or _is_method(node, ("resolve",))
        or (isinstance(node, ast.Attribute) and node.attr == "parent")
        or _is_parents_item(node)
    )


@dataclasses.dataclass
class _Chain:
    """A path expression, flattened from the outside in."""

    segments: list = dataclasses.field(default_factory=list)  # joined segments
    arguments: list = dataclasses.field(default_factory=list)  # constructor arguments
    extras: list = dataclasses.field(default_factory=list)  # parts the chain steps over
    base: object = None
    reaches_file: bool = False
    joins: int = 0
    tainted: bool = False


def _target_keys(target) -> set:
    """The names and attributes that a binding target binds."""
    keys = set()
    for node in ast.walk(target):
        if isinstance(node, ast.Name):
            keys.add(node.id)
        elif isinstance(node, ast.Attribute):
            keys.add("." + node.attr)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            keys.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            keys.add(node.rest)
    return keys - {"self"}


def _defaults(arguments) -> list:
    """(parameter name, default) pairs."""
    positional = arguments.posonlyargs + arguments.args
    with_default = positional[len(positional) - len(arguments.defaults) :]
    pairs = list(zip(with_default, arguments.defaults))
    pairs += [(a, d) for a, d in zip(arguments.kwonlyargs, arguments.kw_defaults) if d]
    return [(a.arg, d) for a, d in pairs]


class _PythonFile:
    """One parsed Python file."""

    def __init__(self, index: _Index, path: str, policy, data: bytes, module: ast.Module):
        self.index, self.path, self.policy, self.module = index, path, policy, module
        self.directory = posixpath.dirname(path)
        self.found: list = []
        self.encoded = data.decode("utf-8-sig", "replace").encode("utf-8")
        self.line_starts = [0] + [m.end() for m in re.finditer(rb"\r\n|\r|\n", self.encoded)]
        self.parents: dict = {}
        self.previous: dict = {}  # list or tuple element -> the element before it
        self.docstrings: set = set()
        self.roots: dict = {}  # root name -> anchor path
        self.tainted_keys: set = set()
        self.file_keys: set = set()  # names and attributes bound to a file
        self._init_words: dict = {}
        for node in ast.walk(module):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
            if isinstance(node, (ast.List, ast.Tuple)):
                self.previous.update(zip(node.elts[1:], node.elts))
            if isinstance(node, (ast.Module, ast.ClassDef) + _FUNCTIONS) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and _literal(first.value) is not None:
                    self.docstrings.add(first.value)
        self.find_roots()
        self.spread_taint()

    # -- names --------------------------------------------------------------

    def binding_counts(self) -> dict:
        counts: dict = {}
        for node in ast.walk(self.module):
            names: list = []
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                names = [node.id]
            elif isinstance(node, ast.arg):
                names = [node.arg]
            elif isinstance(node, _FUNCTIONS + (ast.ClassDef,)):
                names = [node.name]
            elif isinstance(node, ast.alias):
                names = [(node.asname or node.name).split(".")[0]]
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                names = node.names
            elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
                names = [node.name] if node.name else []
            elif isinstance(node, ast.MatchMapping):
                names = [node.rest] if node.rest else []
            for name in names:
                counts[name] = counts.get(name, 0) + 1
        return counts

    def find_roots(self) -> None:
        """Module-level names that the file binds exactly once, to an anchor."""
        if not _RULES["P3-ANCHOR"]:
            return
        counts = self.binding_counts()
        for node in self.module.body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign) and node.value:
                targets = [node.target]
            else:
                continue
            names = [t.id for t in targets if isinstance(t, ast.Name) and counts.get(t.id) == 1]
            anchor = self.anchor(node.value) if names else None
            if anchor is not None:
                self.roots.update(dict.fromkeys(names, anchor))

    def class_level(self) -> set:
        """The nodes that run in a class body, so that a name they bind is an attribute too."""
        queue: list = [
            s for n in ast.walk(self.module) if isinstance(n, ast.ClassDef) for s in n.body
        ]
        found = set()
        for node in queue:  # grows while it is walked
            if not isinstance(node, _FUNCTIONS + (ast.Lambda, ast.ClassDef)):
                found.add(node)
                queue.extend(ast.iter_child_nodes(node))
        return found

    def value_bindings(self) -> list:
        """(keys bound, value) pairs that can carry taint."""
        bindings = []
        in_class = self.class_level()
        for node in ast.walk(self.module):
            pairs: list
            if isinstance(node, ast.Assign):
                pairs = [(node.targets, node.value)]  # one record for `a = b = value`
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value:
                pairs = [([node.target], node.value)]
            elif isinstance(node, ast.AugAssign):
                pairs = [([node.target], node.value)]
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                pairs = [([node.target], node.iter)]
            elif isinstance(node, ast.Match):
                pairs = [([c.pattern for c in node.cases], node.subject)]
            elif isinstance(node, ast.withitem) and node.optional_vars:
                pairs = [([node.optional_vars], node.context_expr)]
            else:
                pairs = []
            for targets, value in pairs:
                keys = set().union(*map(_target_keys, targets))
                if node in in_class:
                    keys |= {"." + k.lstrip(".") for k in keys}
                if isinstance(value, ast.Lambda):
                    # A lambda taints its name both as a name and as an attribute.
                    keys |= {k.lstrip(".") for k in keys} | {"." + k.lstrip(".") for k in keys}
                    while isinstance(value, ast.Lambda):
                        value = value.body
                bindings.append((keys, value))
            if isinstance(node, _FUNCTIONS + (ast.Lambda,)):
                bindings += [({name}, default) for name, default in _defaults(node.args)]
            if isinstance(node, _FUNCTIONS):
                keys = {node.name, "." + node.name}
                results = (ast.Return, ast.Yield, ast.YieldFrom)
                bindings += [
                    (keys, r.value) for r in ast.walk(node) if isinstance(r, results) and r.value
                ]
        return bindings

    def spread_taint(self) -> None:
        """The fixpoint of tainted names and attributes, by worklist."""
        bindings = self.value_bindings()
        self.file_keys = set().union(*(k for k, v in bindings if self.names_file(v)))
        readers: dict = {}
        for number, (_, value) in enumerate(bindings):
            for node in ast.walk(value):
                if isinstance(node, ast.Name):
                    readers.setdefault(node.id, set()).add(number)
                elif isinstance(node, ast.Attribute):
                    readers.setdefault("." + node.attr, set()).add(number)
        queue = list(range(len(bindings)))
        waiting = set(queue)
        for number in queue:  # grows while it is walked
            waiting.discard(number)
            keys, value = bindings[number]
            fresh = keys - self.tainted_keys
            if not fresh or not self.tainted(value, "bound"):
                continue
            for key in sorted(fresh):
                self.tainted_keys.add(key)
                for reader in sorted(readers.get(key, ())):
                    if reader not in waiting:
                        waiting.add(reader)
                        queue.append(reader)

    def names_directory(self, node) -> bool:
        """A literal that names a tracked directory."""
        value = self.constructed(node)
        if value is None and _text(node) not in (None, "", "."):
            value = _text(node)
        if value is None and _is_os_path(node, ("join",)) and node.args:
            parts = [_text(a) for a in node.args]
            value = None if None in parts else posixpath.join(*parts)
        return (
            value is not None
            and posixpath.normpath(value) in self.index.dirs
            and _first_segment(value) in self.index.top
        )

    def names_file(self, node) -> bool:
        """A tracked file: written out, or a name or attribute bound to one."""
        if isinstance(node, ast.Name):
            return node.id in self.file_keys
        if isinstance(node, ast.Attribute):
            return "." + node.attr in self.file_keys
        value = self.constructed(node) or _text(node)
        return value is not None and posixpath.normpath(value) in self.index.files

    def from_file(self, node) -> bool:
        """`.parent`, `.parents[k]`, `dirname` or a `with_*` method of a tracked file."""
        if _is_parents_item(node):
            return self.names_file(node.value.value)
        if isinstance(node, ast.Attribute) and node.attr in ("parent", "parents"):
            return self.names_file(node.value)
        if _is_method(node, ("with_name", "with_suffix", "with_stem")):
            return self.names_file(node.func.value)
        if isinstance(node, ast.Call) and _call_name(node) == "dirname" and node.args:
            return self.names_file(node.args[0])
        return False

    def tainted(self, node, inline: str = "") -> bool:
        """May hold a path to this repository (an over-estimate).

        With `inline`, a tracked directory written in the expression counts too. In the
        "bound" form, used for bindings, a bare string as an element or operand does not count.
        """
        if inline and (self.names_directory(node) or self.from_file(node)):
            return True
        if isinstance(node, ast.Name):
            return node.id == "__file__" or node.id in self.tainted_keys
        if isinstance(node, ast.Attribute):
            return "." + node.attr in self.tainted_keys or (
                node.attr in ("parent", "parents") and self.tainted(node.value, inline)
            )
        if isinstance(node, ast.Subscript):
            return self.tainted(node.value, inline)
        if isinstance(node, ast.IfExp):
            return self.tainted(node.body, inline) or self.tainted(node.orelse, inline)
        if isinstance(node, _HARMLESS):
            return False
        if not isinstance(node, ast.Call):
            children = ast.iter_child_nodes(node)
            if inline == "bound":
                children = (c for c in children if not isinstance(c, ast.Constant))
            return any(self.tainted(c, inline) for c in children)
        func = node.func
        if isinstance(func, ast.Name) and func.id in self.tainted_keys:
            return True
        if isinstance(func, ast.Attribute):
            if "." + func.attr in self.tainted_keys:
                return True
            if func.attr in _PATH_METHODS and self.tainted(func.value, inline):
                return True
        arguments = node.args + [k.value for k in node.keywords]
        return _call_name(node) in _TAINT_CALLS and any(self.tainted(a, inline) for a in arguments)

    def holds_path(self, node) -> bool:
        """Tainted, or built from a tracked directory written inline."""
        return self.tainted(node, "all")

    # -- path values --------------------------------------------------------

    def anchor(self, node):
        """The path of an anchor expression (P3-ANCHOR), else None."""
        if _is_constructor(node) and len(node.args) == 1 and _is_file_name(node.args[0]):
            return self.path
        if _is_method(node, ("resolve",)) and not node.args and not node.keywords:
            inner = node.func.value
            applied = _is_constructor(inner) and len(inner.args) == 1
            return self.path if applied and _is_file_name(inner.args[0]) else None
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            base = self.anchor(node.value)
            return None if base is None else posixpath.normpath(base + "/..")
        if _is_parents_item(node):
            number = node.slice
            if not (isinstance(number, ast.Constant) and type(number.value) is int):
                return None
            base = self.anchor(node.value.value)
            if base is None or number.value < 0:
                return None
            return posixpath.normpath(base + "/.." * min(number.value + 1, len(self.path) + 1))
        if _is_os_path(node, ("abspath", "realpath")) and len(node.args) == 1:
            return self.path if _is_file_name(node.args[0]) else None
        if _is_os_path(node, ("dirname",)) and len(node.args) == 1:
            argument = node.args[0]
            if _is_file_name(argument):
                return posixpath.dirname(self.path) or "."
            if not _is_os_path(argument, ("abspath", "realpath", "dirname")):
                return None
            base = self.anchor(argument)
            return None if base is None else posixpath.normpath(base + "/..")
        return None

    def anchored_path(self, node):
        """An anchor or root name, then joins of literals only, else None."""
        if not _RULES["P3-ANCHOR"]:
            return None
        if _is_str_call(node):
            return self.anchored_path(node.args[0])
        if isinstance(node, ast.Name):
            return self.roots.get(node.id)
        anchor = self.anchor(node)
        if anchor is not None:
            return anchor
        join = _join_of(node)
        if not join:
            return None
        if isinstance(node, ast.Call):
            # Of the calls, only joinpath, a constructor and os.path.join anchor.
            if node.keywords or not (
                _is_method(node, ("joinpath",))
                or _is_constructor(node)
                or _is_os_path(node, ("join",))
            ):
                return None
        base = self.anchored_path(join[0])
        segments = [_literal(s) for s in join[1]]
        if base is None or None in segments:
            return None
        if any(s.startswith("/") for s in segments):
            return "/"
        return posixpath.normpath("/".join([base] + segments))

    def constructed(self, node):
        """The value of a constructor and joins whose parts are all literal, else None."""
        if _is_str_call(node):
            return self.constructed(node.args[0])
        if _is_constructor(node) and node.args:
            parts = [_literal(a) for a in node.args]
            return None if None in parts else posixpath.join(*parts)
        divides = isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
        if divides or _is_method(node, ("joinpath",)):
            base, segments = _join_of(node)
            head = self.constructed(base)
            parts = [_literal(s) for s in segments]
            if head is None or None in parts:
                return None
            return posixpath.join(head, *parts)
        return None

    # -- occurrences --------------------------------------------------------

    def segment(self, node) -> str:
        start = self.line_starts[node.lineno - 1] + node.col_offset
        end = self.line_starts[node.end_lineno - 1] + node.end_col_offset
        return self.encoded[start:end].decode("utf-8", "replace")

    def add(self, node, outcome: tuple, text=None) -> None:
        text = self.segment(node) if text is None else text
        occurrence = Occurrence(self.path, node.lineno, node.col_offset + 1, text, *outcome)
        self.found.append(occurrence)

    def flatten(self, node) -> _Chain:
        chain = _Chain()
        segments: list = []  # innermost join last
        while True:
            chain.tainted |= bool(chain.joins) and self.from_file(node)
            if _is_file_name(node):
                chain.reaches_file = True
                break
            if _is_str_call(node):
                node = node.args[0]
                continue
            join = _join_of(node)
            if join:
                chain.joins += 1
                segments.append(join[1])
                if isinstance(node, ast.Call):
                    chain.extras += [k.value for k in node.keywords]
                    if _call_name(node) == "join" and isinstance(node.func, ast.Attribute):
                        chain.extras.append(node.func.value)
                node = join[0]
                continue
            if _is_constructor(node) and node.args:
                if len(node.args) == 1 and _literal(node.args[0]) is None:
                    node = node.args[0]
                    continue
                chain.arguments = list(node.args)
                break
            if _is_os_path(node, ("abspath", "realpath", "dirname")) and len(node.args) == 1:
                node = node.args[0]
            elif _is_method(node, ("resolve",)):
                chain.extras += node.args + [k.value for k in node.keywords]
                node = node.func.value
            elif isinstance(node, ast.Attribute) and node.attr == "parent":
                node = node.value
            elif _is_parents_item(node):
                chain.extras.append(node.slice)
                node = node.value.value
            else:
                chain.base = node
                chain.tainted |= not isinstance(node, ast.Constant) and self.holds_path(node)
                break
        chain.segments = [s for group in reversed(segments) for s in group]
        chain.joins += len(chain.arguments) > 1
        parts = [x for x in chain.segments + chain.arguments if not isinstance(x, ast.Constant)]
        chain.tainted = chain.tainted or any(map(self.holds_path, parts))
        return chain

    def names_code(self, node) -> bool:
        value = _text(node)
        return value is not None and (self.index.is_dir_name(value) or self.index.has_t1(value))

    def triggered(self, chain: _Chain) -> bool:
        base = [] if chain.base is None else [chain.base]
        anchored = chain.reaches_file or chain.tainted
        return bool(
            (_RULES["T3-FILE"] and chain.reaches_file)
            or (_RULES["T3-ANCHOR"] and chain.joins and anchored)
            or (_RULES["T3"] and chain.joins and any(map(self.names_code, chain.segments + base)))
            or (_RULES["T3-CTOR"] and any(map(self.names_code, chain.arguments)))
        )

    def bare_anchor_consumed(self, node) -> bool:
        """An anchor with no join that something builds on."""
        parent = self.parents.get(node)
        if isinstance(parent, (ast.Attribute, ast.FormattedValue, ast.BinOp)):
            return True
        if isinstance(parent, ast.keyword):  # `.format(p=...)` is an argument too
            node, parent = parent, self.parents.get(parent)
        if not (isinstance(parent, ast.Call) and _is_method(parent, ("format",))):
            return False
        return node in parent.args + parent.keywords

    def path_outcome(self, node, chain: _Chain) -> tuple:
        """Section 8.3.3, "Deciding a path expression"."""
        anchored = self.anchored_path(node)
        if anchored is not None:
            if chain.joins:
                return _place(self.index, self.policy, anchored, anchored, "p3")
            if self.bare_anchor_consumed(node) or _is_str_call(node):
                return _drift("file-unconsumed")
            return _no_node("p3")
        value = self.constructed(node)
        if value is not None:
            return _p1(self.index, self.policy, value)
        unknown_base = (
            chain.base is not None
            and _literal(chain.base) is None
            and not chain.tainted
            and not chain.reaches_file
        )
        segments = [_literal(s) for s in chain.segments]
        if unknown_base and len(segments) == 1 and segments[0] and _join_of(_unwrap_str(node)):
            outcome = _p1(self.index, self.policy, segments[0])
            if outcome[0] == "edge":
                return outcome
        if chain.reaches_file:
            return _drift("file-unconsumed")
        return _drift("p3-nonliteral" if chain.tainted else "unanchored")

    def path_expression(self, node) -> bool:
        """Report a path expression. False when no trigger fires on it."""
        chain = self.flatten(node)
        if not self.triggered(chain):
            return False
        self.add(node, self.path_outcome(node, chain))
        rest = [x for x in chain.segments + chain.arguments if _literal(x) is None]
        if chain.base is not None and _literal(chain.base) is None:
            rest.append(chain.base)
        for child in [x for x in rest if not isinstance(x, ast.Name)] + chain.extras:
            if _is_file_name(child) or not isinstance(child, ast.Name):
                self.visit(child)
        return True

    # -- modules ------------------------------------------------------------

    def classify_module(self, name: str, names: list):
        """The outcome of an absolute import, or None when it is outside the repository."""
        head = name.split(".")[0]
        prefix = self.directory + "/" if self.directory else ""
        if _RULES["E-MOD-SIB"] and (
            prefix + head + ".py" in self.index.files or prefix + head in self.index.dirs
        ):
            # Static text cannot tell a script run from a `-m` run.
            if self.directory and (head in self.index.top or head + ".py" in self.index.files):
                return _drift("module-ambiguous")
            return self.named_module(name, self.directory, names, "script-dir")
        if _RULES["E-MOD"] and head in self.index.top:
            return self.named_module(name, "", names, "module")
        external = head in sys.stdlib_module_names or head in self.policy["target_third_party"]
        if external and head + ".py" not in self.index.files:  # a root file would shadow it
            return None
        return _drift("module-unknown") if _RULES["MOD-UNKNOWN"] else None

    def init_words(self, path: str) -> tuple:
        """(words of a tracked `__init__.py`, whether it has `import *`)."""
        if path not in self._init_words:
            text = self.index.tree.read(path).decode("utf-8", "surrogateescape")
            star = bool(re.search(r"import\s*\*", text))
            self._init_words[path] = (frozenset(re.findall(r"\w+", text)), star)
        return self._init_words[path]

    def named_module(self, name: str, base: str, names: list, rule: str) -> tuple:
        nodes, package = _resolve_module(self.index, name, base)
        if nodes is None:
            return _drift("module-unresolved")
        for member in names if package else ():
            if member != "*":
                found, _ = _resolve_module(self.index, member, package)
                if found:
                    nodes += found
                    continue
            init = package + "/__init__.py"
            if member == "*" or init not in self.index.files:
                return _drift("module-unresolved")
            words, star = self.init_words(init)
            if member not in words and not star:
                return _drift("module-unresolved")
        return _edge(rule, _module_nodes(self.index, nodes))

    def import_statement(self, node) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                outcome = self.classify_module(alias.name, [])
                if outcome:
                    self.add(node, outcome, "import " + alias.name)
            return
        names = [a.name for a in node.names]
        if node.level:
            self.add(node, self.relative_import(node, names))
            return
        outcome = self.classify_module(node.module or "", names)
        if outcome:
            self.add(node, outcome)

    def relative_import(self, node, names: list) -> tuple:
        """E-REL: only below `scripts/`, and never up to the repository root."""
        inside = self.path.startswith("scripts/")
        if not (_RULES["E-REL"] and inside and self.directory + "/__init__.py" in self.index.files):
            return _drift("relative")
        parts = self.directory.split("/")
        keep = len(parts) - (node.level - 1)
        if keep <= 0:
            return _drift("relative")
        target = parts[:keep] + (node.module.split(".") if node.module else [])
        return self.named_module(".".join(target), "", names, "relative")

    def import_call(self, node) -> bool:
        """`import_module` or `__import__` of anything but a dotted repository name.

        False hands the node back: its dotted constant is decided as a string (T5).
        """
        keywords = [k.value for k in node.keywords if k.arg == "name"]
        arguments = node.args or keywords
        name = _literal(arguments[0]) if arguments else None
        alone = len(node.args) + len(node.keywords) == 1
        if name is not None and alone and _DOTTED.fullmatch(name):
            return False
        known = name if name is not None and alone and _MODULE_NAME.fullmatch(name) else None
        if known is not None and _RULES["E-MOD-IMPORTLIB"]:
            outcome = self.classify_module(known, [])
        else:
            outcome = _drift("module-token")
        if outcome:
            self.add(node, outcome)
        self.visit(node.func)
        for argument in node.args + [k.value for k in node.keywords]:
            if name is None or argument is not arguments[0]:
                self.visit(argument)
        return True

    # -- strings ------------------------------------------------------------

    def module_string(self, node, word: str) -> tuple:
        """E-MOD-IMPORTLIB: a constant that is wholly a dotted repository name."""
        parent = self.parents.get(node)
        if isinstance(parent, ast.Call) and parent.args and parent.args[0] is node:
            if _call_name(parent) in _IMPORT_CALLS:
                return self.classify_module(word, []) or _drift("module-token")
        elif node in self.previous and _literal(self.previous[node]) == "-m":
            return _run_module(self.index, word)
        return _drift("module-token")

    def constant_word(self, node, value: str, word: str, composed: bool):
        """(outcome of one word of a constant or None, whether T5 fired)."""
        if self.index.has_t1(word):
            if composed:
                return _drift("nonliteral"), False
            if word == "/dev/null" and _RULES["DEVNULL"]:
                return _no_node("dev-null"), False
            prefix = _OPTION_PREFIX.match(word)
            path = word[prefix.end() :] if prefix else word
            return _p1(self.index, self.policy, path), False
        if not _RULES["T5"]:
            return None, False
        tail = composed and value.endswith(word) and _T5_TAIL.search(word)
        if not (_T4.search(word) or _T5_FORMAT.search(word) or tail):
            return None, False
        whole = word == value and _DOTTED.fullmatch(word) and not composed
        if _RULES["E-MOD-IMPORTLIB"] and whole:
            return self.module_string(node, word), True
        return _drift("module-token"), True

    def constant(self, node) -> None:
        value = node.value
        if isinstance(value, bytes):
            value = value.decode("utf-8", "surrogateescape")
        parent = self.parents.get(node)
        composed = (
            isinstance(parent, ast.BinOp) and isinstance(parent.op, (ast.Add, ast.Mod))
        ) or (isinstance(parent, ast.AugAssign) and isinstance(parent.op, ast.Add))
        composed = composed or (
            isinstance(parent, ast.Attribute) and parent.attr in ("format", "join", "format_map")
        )
        module_word = False
        for word in value.split():
            outcome, fired = self.constant_word(node, value, word, composed)
            module_word = module_word or fired
            if outcome == _drift("module-ambiguous") and isinstance(parent, ast.Call):
                # Reported like the other ambiguous forms: as the whole statement or call.
                self.add(parent, outcome)
            elif outcome:
                self.add(node, outcome, word)
        if not module_word and not self.index.has_t1(value) and self.index.has_t6(value):
            self.add(node, _drift("bare-name"), value)

    def formatted_outcome(self, node):
        """The one drift of an f-string, or None."""
        literals = [v.value for v in node.values if isinstance(v, ast.Constant)]
        if any(
            self.index.has_t1(text) or (_RULES["T5"] and _T5_LITERAL.search(text))
            for text in literals
        ):
            return _drift("nonliteral")
        if _RULES["T3-ANCHOR"]:
            for value, after in zip(node.values, node.values[1:]):
                if (
                    isinstance(value, ast.FormattedValue)
                    and isinstance(after, ast.Constant)
                    and after.value.startswith("/")
                    and self.holds_path(value.value)
                ):
                    return _drift("p3-nonliteral")
        shown = "".join(v.value if isinstance(v, ast.Constant) else "\0" for v in node.values)
        named = "/" in shown and shown.rsplit("/", 1)[-1] in self.index.script_names
        return _drift("bare-name") if _RULES["T6"] and named else None

    def formatted_string(self, node) -> None:
        outcome = self.formatted_outcome(node)
        if outcome:
            self.add(node, outcome)
        for value in node.values:
            if isinstance(value, ast.FormattedValue):
                self.visit(value.value)
                if value.format_spec:
                    self.visit(value.format_spec)

    # -- traversal ----------------------------------------------------------

    def only_anchor(self, node) -> bool:
        """A path expression that reaches `__file__` and has no join."""
        if not _is_path_shape(node):
            return False
        chain = self.flatten(node)
        return chain.reaches_file and not chain.joins

    def composed_path(self, node) -> bool:
        """A `%`, `.format` or `.join` that may put a `/` after a tainted value."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            template, values = node.left, [node.right]
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Mod):
            template, values = node.target, [node.value]
        elif _is_method(node, ("format", "format_map", "join")):
            template = node.func.value
            values = node.args + [k.value for k in node.keywords]
        else:
            return False
        text = _text(template)
        if _is_method(node, ("join",)):
            slash = text is None or "/" in text
        else:
            slash = text is None or bool(_FIELD_SLASH.search(text))
        return slash and any(map(self.holds_path, values))

    def visit_operation(self, node) -> None:
        """T3-FILE and T3-ANCHOR outside a path expression, then the children."""
        if isinstance(node, ast.Attribute) and node.attr == "__file__" and _RULES["T3-FILE"]:
            self.add(node, _drift("file-unconsumed"))
        if _RULES["T3-ANCHOR"]:
            added = isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
            grown = isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Add, ast.Div))
            if (added and self.holds_path(node.left)) or (grown and self.holds_path(node.target)):
                self.add(node, _drift("p3-nonliteral"))
            elif self.composed_path(node):
                self.add(node, _drift("p3-nonliteral"))
            elif (
                _is_method(node, _LISTING_METHODS)
                and (self.holds_path(node.func.value) or self.from_file(node))
                and not self.only_anchor(node.func.value)
            ):
                self.add(node, _drift("p3-nonliteral"))
            elif (
                isinstance(node, ast.Call)
                and _call_name(node) in _DIRECTORY_CALLS
                and any(map(self.holds_path, node.args + [k.value for k in node.keywords]))
            ):
                self.add(node, _drift("p3-nonliteral"))
        for child in ast.iter_child_nodes(node):
            self.visit(child)

    def visit(self, node) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            self.import_statement(node)
        elif _is_path_shape(node) and self.path_expression(node):
            return
        elif _is_file_name(node) and _RULES["T3-FILE"]:
            self.add(node, _drift("file-unconsumed"))
        elif isinstance(node, ast.JoinedStr):
            self.formatted_string(node)
        elif (
            isinstance(node, ast.Call)
            and _call_name(node) in _IMPORT_CALLS
            and self.import_call(node)
        ):
            return
        elif isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            if not (node in self.docstrings and _RULES["DOCSKIP"]):
                self.constant(node)
        else:
            self.visit_operation(node)


def scan_python(tree, path: str, policy) -> Scan:
    """Every reference of one Python file (section 8.3)."""
    index = _index(tree)
    data = tree.read(path)
    try:
        module = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError) as error:
        if not _RULES["UNPARSE"]:
            return Scan(())
        line = error.lineno if isinstance(error, SyntaxError) else None
        line = line if line and line > 0 else 1
        return Scan((Occurrence(path, line, 1, "<file>", *_drift("unparsable")),))
    source = _PythonFile(index, path, policy, data, module)
    source.visit(module)
    return Scan(_in_order(source.found))


# ---------------------------------------------------------------------------
# Prose (section 8.4)
# ---------------------------------------------------------------------------

_MARKER_START = "<!-- HOS:PROJECT:START -->"
_MARKER_END = "<!-- HOS:PROJECT:END -->"
_PROSE_TARGET = r"((?:bootstrap|scripts|bin)/[^\s`'\"()\[\]>,;:|—–?!]*)"
_CAPTURE = re.compile(r"(?<![\w./$-])(?:\./)?" + _PROSE_TARGET)
_CAPTURE_ROOTED = re.compile(
    r"(?:(?<![\w./$-])(?:\./)?|(?<=\$REPO_ROOT/)|(?<=\$\{REPO_ROOT\}/))" + _PROSE_TARGET
)
_SHAPE = re.compile(r"(?:bootstrap|scripts|bin)/[A-Za-z0-9_./-]*[A-Za-z0-9_]")
_ROOT_PREFIXES = ("$REPO_ROOT/", "${REPO_ROOT}/")


def strip_project(text: str) -> tuple:
    """Blank the project region. Returns (text, [(line, text) of failed markers])."""
    lines = text.split("\n")
    markers = [(i, line) for i, line in enumerate(lines) if "HOS:PROJECT:" in line]
    if not markers:
        return text, []
    well_formed = [line for _, line in markers] == [_MARKER_START, _MARKER_END]
    if well_formed:
        first, last = markers[0][0], markers[1][0]
    elif _RULES["PROSE-S0"]:
        return text, [(markers[0][0] + 1, markers[0][1])]
    else:
        first, last = markers[0][0], len(lines) - 1
    lines[first : last + 1] = [""] * (last + 1 - first)
    return "\n".join(lines), []


def _classify_token(index: _Index, token: str) -> str:
    """Stage 3: "keep", "discard" or "drift"."""
    if token.endswith("/") or any(c in token for c in "*<{}…$"):
        return "discard"
    if _RULES["PROSE-S3"] and not _SHAPE.fullmatch(token):
        return "drift"
    if {"", ".", ".."} & set(token.split("/")):
        return "drift"
    if token in index.dirs:
        return "discard"
    if "." in token.rsplit("/", 1)[-1][1:] or token.startswith("bin/"):
        return "keep"
    return "drift" if _RULES["PROSE-S3"] else "keep"


def _prose_token(index: _Index, text: str, match: re.Match) -> tuple:
    """Stage 2: (normalised token, its class)."""
    token = match.group(1).rstrip(".")
    base = token.rstrip("*")
    if base == token or not base or base.endswith("/"):
        return token, _classify_token(index, token)
    base = base.rstrip(".")
    if not _RULES["PROSE-S2B"]:
        return base, _classify_token(index, base)
    start = match.start()
    for prefix in _ROOT_PREFIXES:
        if text.endswith(prefix, 0, start):
            start -= len(prefix)
    if text.endswith("*", 0, start):  # emphasis
        return base, _classify_token(index, base)
    return base, "drift" if _classify_token(index, base) == "keep" else "discard"


def scan_prose(tree, path: str) -> Scan:
    """The `bootstrap/`, `scripts/` and `bin/` tokens of an agent file or prompt."""
    index = _index(tree)
    data = tree.read(path)
    if b"\0" in data and _RULES["UNPARSE"]:
        return Scan((Occurrence(path, 1, 1, "<file>", *_drift("unparsable")),))
    text, failures = strip_project(data.decode("utf-8", "surrogateescape"))
    found = [
        Occurrence(path, line, 1, marker, *_drift("project-region")) for line, marker in failures
    ]
    if _RULES["PROSE-S1"]:
        lines = _Lines(text)
        pattern = _CAPTURE_ROOTED if _RULES["PROSE-RR"] else _CAPTURE
        for match in pattern.finditer(text):
            token, kind = _prose_token(index, text, match)
            if kind == "discard":
                continue
            outcome = _edge("prose", [index.node(token)]) if kind == "keep" else _drift("prose")
            position = match.start(1)
            line, col = lines.line(position), lines.col(position)
            found.append(Occurrence(path, line, col, match.group(1), *outcome))
    return Scan(_in_order(found))


# ---------------------------------------------------------------------------
# Catalogue rows (section 10.1)
# ---------------------------------------------------------------------------


def _case_tree(case, fixture, tree_factory):
    """The fixture tree with the row's changes and its host file."""
    files = dict(fixture["tree"])
    files.update(case.get("extra_files", {}))
    for path in case.get("removed_files", ()):
        del files[path]
    if "host" in case:
        lines = [fixture["preambles"][name] for name in case.get("preamble", ())]
        files[case["host"]] = "\n".join(lines + [case["snippet"]]) + "\n"
    return tree_factory(
        {p: ("100644", text.encode("utf-8", "surrogateescape")) for p, text in files.items()}
    )


def _case_occurrences(case, tree, policy, glob_to_regex) -> list:
    group = case["group"]
    host = case.get("host")
    if group == "python":
        return list(scan_python(tree, host, policy).occurrences)
    if group == "prose":
        return list(scan_prose(tree, host).occurrences)
    raise ValueError(f"unknown group: {group!r}")


def run_case(case, fixture, tree_factory, glob_to_regex) -> list:
    """The result of one catalogue row, in the `expect` form."""
    tree = _case_tree(case, fixture, tree_factory)
    occurrences = _case_occurrences(case, tree, fixture["policy"], glob_to_regex)
    return [
        {
            "line": o.line,
            "text": o.text,
            "outcome": o.outcome,
            "rule": o.rule,
            "nodes": list(o.nodes),
        }
        for o in occurrences
    ]
