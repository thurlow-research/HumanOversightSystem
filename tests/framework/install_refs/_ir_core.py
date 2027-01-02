"""Reference extractor for the install-completeness check (#2653 S2a-2).

Reads one shell, Python or agent-prose file through an anchor tree and reports every
reference to another repository file, plus the two checks on the human-written exception
entries (`dynamic:` and `withheld:`). The one rule is ADR-2542 11.1: any doubt is drift.
Design: `docs/v0.7.0/TD-2542-S2a-2-reference-extractor.md`; section numbers below are its.

The module is pure. It reads only through the tree it is given, starts no process, opens
no file and never runs the text it reads. Every lookahead of the shell lexer is bounded,
and input that exceeds a bound becomes an unparsable region (drift), never silence.
"""

from __future__ import annotations

import ast
import dataclasses
import functools
import hashlib
import json
import posixpath
import re
import sys

IR_MUTANT = None  # IR-SENTINEL-HOOK

# Detection rules (section 8.8). A rule that is off behaves as if it did not exist.
_RULES = {}
_RULES["T1"] = True  # IR-RULE: T1
_RULES["T1-TOP"] = True  # IR-RULE: T1-TOP
_RULES["T2"] = True  # IR-RULE: T2
_RULES["T3"] = True  # IR-RULE: T3
_RULES["T3-FILE"] = True  # IR-RULE: T3-FILE
_RULES["T3-ANCHOR"] = True  # IR-RULE: T3-ANCHOR
_RULES["T3-CTOR"] = True  # IR-RULE: T3-CTOR
_RULES["T4"] = True  # IR-RULE: T4
_RULES["T5"] = True  # IR-RULE: T5
_RULES["T6"] = True  # IR-RULE: T6
_RULES["DEVNULL"] = True  # IR-RULE: DEVNULL
_RULES["OPAQUE"] = True  # IR-RULE: OPAQUE
_RULES["STR-CODE"] = True  # IR-RULE: STR-CODE
_RULES["GLOB"] = True  # IR-RULE: GLOB
_RULES["WHOLEWORD"] = True  # IR-RULE: WHOLEWORD
_RULES["P1"] = True  # IR-RULE: P1
_RULES["P2"] = True  # IR-RULE: P2
_RULES["P2B"] = True  # IR-RULE: P2B
_RULES["P2B-SAFE"] = True  # IR-RULE: P2B-SAFE
_RULES["ESCAPE"] = True  # IR-RULE: ESCAPE
_RULES["DANGLING"] = True  # IR-RULE: DANGLING
_RULES["VAL-PROV"] = True  # IR-RULE: VAL-PROV
_RULES["ROOT-SD"] = True  # IR-RULE: ROOT-SD
_RULES["ROOT-RR"] = True  # IR-RULE: ROOT-RR
_RULES["ROOT-RR-CONF"] = True  # IR-RULE: ROOT-RR-CONF
_RULES["ROOT-DERIVED"] = True  # IR-RULE: ROOT-DERIVED
_RULES["ROOT-SRCLIB"] = True  # IR-RULE: ROOT-SRCLIB
_RULES["E-MOD"] = True  # IR-RULE: E-MOD
_RULES["E-MOD-SIB"] = True  # IR-RULE: E-MOD-SIB
_RULES["MOD-UNKNOWN"] = True  # IR-RULE: MOD-UNKNOWN
_RULES["E-MOD-M"] = True  # IR-RULE: E-MOD-M
_RULES["E-MOD-IMPORTLIB"] = True  # IR-RULE: E-MOD-IMPORTLIB
_RULES["E-REL"] = True  # IR-RULE: E-REL
_RULES["E-PKG"] = True  # IR-RULE: E-PKG
_RULES["E-ANC"] = True  # IR-RULE: E-ANC
_RULES["P3-ANCHOR"] = True  # IR-RULE: P3-ANCHOR
_RULES["HEREDOC"] = True  # IR-RULE: HEREDOC
_RULES["MLSTRING"] = True  # IR-RULE: MLSTRING
_RULES["TRAILCOMMENT"] = True  # IR-RULE: TRAILCOMMENT
_RULES["UNPARSE"] = True  # IR-RULE: UNPARSE
_RULES["DOCSKIP"] = True  # IR-RULE: DOCSKIP
_RULES["DYN-COUNT"] = True  # IR-RULE: DYN-COUNT
_RULES["DYN-VAR"] = True  # IR-RULE: DYN-VAR
_RULES["DYN-STALE"] = True  # IR-RULE: DYN-STALE
_RULES["WH-SET"] = True  # IR-RULE: WH-SET
_RULES["WH-OPEN"] = True  # IR-RULE: WH-OPEN
_RULES["PROSE-S0"] = True  # IR-RULE: PROSE-S0
_RULES["PROSE-S1"] = True  # IR-RULE: PROSE-S1
_RULES["PROSE-RR"] = True  # IR-RULE: PROSE-RR
_RULES["PROSE-S2B"] = True  # IR-RULE: PROSE-S2B
_RULES["PROSE-S3"] = True  # IR-RULE: PROSE-S3

REGULAR_MODES = ("100644", "100755")
DYNAMIC_FILE = "scripts/framework/install_refs_dynamic.txt"
MANIFEST_FILE = "scripts/framework/framework_consumer_files.txt"
_CODE_ROOTS = ("bootstrap", "scripts", "bin")

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_NAME_RE = re.compile(_NAME)
_OPTION_PREFIX = re.compile(r"(?:" + _NAME + r"|--[A-Za-z][A-Za-z0-9-]*)=")
# Plain characters (section 8.2.4).
_PLAIN = re.compile(r"[A-Za-z0-9_.@%+/-]*")
_MODULE_ROOTS = r"(?:scripts|bin|bootstrap|tests)"
_T4_HEAD = r"(?:\b|(?<=m))" + _MODULE_ROOTS + r"\."
_T4 = re.compile(_T4_HEAD + r"[A-Za-z_\0]")
_T4_RAW = re.compile(_T4_HEAD + r"[A-Za-z_$`]")
_DOTTED = re.compile(_MODULE_ROOTS + r"(?:\." + _NAME + r")+")
_T2 = re.compile(r"\0[A-Za-z0-9_.@%+-]*/")
_T2_LISTED = re.compile(r"\0[A-Za-z0-9_.@%+-]*[,}]")
_OPEN_BRACE = re.compile(r"(?<!\$)\{")
# `(?=(\w*))\1` takes the whole name at once, so a long name cannot backtrack.
_T2_RAW = re.compile(r"(?:\$(?:[A-Za-z_](?=(\w*))\1|[0-9@*#?$!_-])|[})`])[\"'A-Za-z0-9_.@%+-]*/")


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
    if not (_CACHE and _CACHE[0].tree is tree):
        _CACHE[:] = [_Index(tree)]
    return _CACHE[0]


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
# Shell lexer (section 8.2.1)
# ---------------------------------------------------------------------------

_BLANKS = " \t"
_OPERATORS = ";&|()<>\n"
_BRACE_STOPS = _BLANKS + _OPERATORS + "`"
_QUOTED = {"'": re.compile("'[^']*'"), '"': re.compile(r'"(?:[^"\\]|\\.)*"', re.S)}
_QUOTED_SPAN = re.compile("|".join(p.pattern for p in _QUOTED.values()), re.S)
_SHELL_QUOTING = re.compile(r"[\"'\\]")
_EXPANSIONS = ("var", "special", "brace", "cmd", "procsub", "arith")
_RESERVED = frozenset("! if then elif else while until do {".split())
_REDIRECT = re.compile(r"(?:>>|>&|<&|>\||<>|[<>])")
_CONTROL = re.compile(r"(?:;;&|;;|;&|&&|\|\||\|&|[;|&])")
_SPECIAL_BODY = re.compile(r"[0-9]+|[@*#?$!-]")
_ASSIGN_OPEN = re.compile(_NAME + r"\+?=")
_INK = re.compile(r"\S")
_TOKEN = re.compile(r"\S+")
_MAX_DEPTH = 64  # nested expansions; deeper input is an unparsable region


class _Unlexable(Exception):
    """An unterminated construct, or one that exceeds a lexer bound."""


@dataclasses.dataclass
class _Part:
    kind: str
    text: str = ""  # literal text, or the raw source of the part
    body: str = ""
    commands: tuple = ()


class _Word:
    """One word as a list of parts. `start` and `end` are offsets into the source."""

    def __init__(self, start: int) -> None:
        self.start = start
        self.end = start
        self.parts: list = []
        self.redirect = False
        self.compound = False
        self.command: _Command | None = None
        self.arg_index = -1
        self._pending: list = []

    def add(self, text: str) -> None:
        self._pending.append(text)

    def _flush(self) -> None:
        if self._pending:
            self.parts.append(_Part("lit", "".join(self._pending)))
            self._pending = []

    def add_part(self, part: _Part) -> None:
        self._flush()
        self.parts.append(part)

    def close(self, end: int) -> None:
        self._flush()
        self.end = self.bound_end = end  # `bound_end` takes in the `(...)` of an array
        if len(self.parts) > 1:
            self.parts = [p for p in self.parts if p.kind != "lit" or p.text]

    @functools.cached_property
    def value(self) -> str:
        """Literal text after quote removal, with NUL for each part that is not literal."""
        return "".join(
            p.text if p.kind in ("lit", "glob", "brace_alt") else "\0" for p in self.parts
        )

    @functools.cached_property
    def literal(self) -> bool:
        return all(p.kind == "lit" for p in self.parts)

    @functools.cached_property
    def unexpanded(self) -> bool:
        """The word has no expansion part."""
        return not any(p.kind in _EXPANSIONS for p in self.parts)


class _Command:
    """A simple command. `args` are the words that are not redirection targets."""

    def __init__(self, text_mode: bool, array: bool, depth: int) -> None:
        self.words: list = []
        self.args: list = []
        self.text_mode = text_mode
        self.array = array
        self.depth = depth  # command-substitution nesting
        self.end = ""  # the operator that ended it
        self.only_reserved = True

    def append(self, word: _Word) -> None:
        word.command = self
        self.words.append(word)
        if not word.redirect:
            word.arg_index = len(self.args)
            self.args.append(word)


def _brace_alternations(text: str) -> dict:
    """{offset of `{`: offset after its `}`} for every brace list, in one pass."""
    ends: dict = {}
    stack: list = []
    for pos, char in enumerate(text):
        if char in _BRACE_STOPS:
            stack.clear()
        elif char == "{":
            stack.append([pos, False])
        elif stack and char == "}":
            start, is_list = stack.pop()
            if is_list:
                ends[start] = pos + 1
        elif stack and (char == "," or (char == "." and text.startswith("..", pos))):
            stack[-1][1] = True
    return ends


def _code_braces(text: str, start: int) -> dict:
    """{offset of `{`: offset after its `}` or None} for `start` and each brace opened in it.

    For a `{` in code, where a quoted or escaped character neither ends the list nor counts.
    """
    ends: dict = {}
    stack: list = []
    pos = start
    while pos < len(text):
        char = text[pos]
        if char == "\\":
            pos += 1
        elif char in "'\"":
            quoted = _QUOTED[char].match(text, pos)
            if not quoted:
                break
            span = quoted.group()
            if char == '"' and ("$" in span or "`" in span) and set(span) & set(_BRACE_STOPS):
                break  # not a list, so the lexer reads what the quotes hold
            pos = quoted.end() - 1
        elif char in _BRACE_STOPS:
            break
        elif char == "{":
            stack.append([pos, False])
        elif char == "}":
            opened, is_list = stack.pop()
            ends[opened] = pos + 1 if is_list else None
            if not stack:
                return ends
        elif char == "," or (char == "." and text.startswith("..", pos)):
            stack[-1][1] = True
        pos += 1
    ends.update((opened, None) for opened, _ in stack)
    return ends


class _Lexer:
    """A state machine over character offsets."""

    def __init__(self, src: str, lines: _Lines) -> None:
        self.src = src
        self.lines = lines
        self.commands: list = []
        self.regions: list = []  # (start, end) of text that could not be lexed
        self.nesting = 0
        self._first_ink: dict = {}  # line start -> offset of its first non-blank character
        self._code_ends: dict = {}  # offset of `{` in code -> offset after its `}`
        # Total lookahead allowed, so repeated rescans cannot grow quadratically.
        self.budget = 16 * len(src) + 4096

    def run(self) -> None:
        self.block(0, len(self.src), None, False, 0)

    @functools.cached_property
    def brace_ends(self) -> dict:
        return _brace_alternations(self.src)

    def brace_end(self, pos: int, text_mode: bool):
        """The offset after the brace list at `pos`, or None. Text mode drops quotes."""
        if text_mode:
            return self.brace_ends.get(pos)
        if pos not in self._code_ends:
            self._code_ends.update(_code_braces(self.src, pos))
        return self._code_ends[pos]

    def spend(self, count: int) -> None:
        self.budget -= count
        if self.budget < 0:
            raise _Unlexable()

    def find(self, char: str, start: int, end: int) -> int:
        found = self.src.find(char, start, end)
        self.spend((end if found < 0 else found) - start)
        return found

    def line_start(self, pos: int) -> int:
        return self.lines.starts[self.lines.line(pos) - 1]

    def line_end(self, pos: int, end: int) -> int:
        number = self.lines.line(pos)
        if number < len(self.lines.starts):
            return min(self.lines.starts[number] - 1, end)
        return end

    def has_text_before(self, pos: int) -> bool:
        """Something other than white space stands before `pos` on its line."""
        start = self.line_start(pos)
        if start not in self._first_ink:
            match = _INK.search(self.src, start)
            self._first_ink[start] = match.start() if match else len(self.src)
        return self._first_ink[start] < pos

    def new_command(self, target, text_mode: bool, array: bool, depth: int) -> _Command:
        command = _Command(text_mode, array, depth)
        self.commands.append(command)
        if target is not None:
            target.append(command)
        return command

    def comment(self, pos: int, end: int, depth: int) -> int:
        """Skip a comment. A trailing one is read in text mode."""
        stop = self.line_end(pos, end)
        if self.has_text_before(pos) and _RULES["TRAILCOMMENT"]:
            self.text_line(pos, stop, True, depth)
        return stop

    def block(self, pos, end, closer, text_mode, depth, collect=None) -> int:
        """Lex commands in [pos, end). `closer` is None or `)`. Returns the next offset."""
        state = _BlockState(self.new_command(collect, text_mode, False, depth))
        while True:
            while pos < end and (self.src[pos] in _BLANKS or self.src.startswith("\\\n", pos)):
                pos += 2 if self.src[pos] == "\\" else 1
            if pos >= end:
                if closer:
                    raise _Unlexable()
                if state.heredocs:
                    if depth:
                        raise _Unlexable()
                    self.regions.append((state.heredocs[0][0], end))
                return pos
            mark = len(self.commands)
            start = state.heredocs[0][0] if state.heredocs and self.src[pos] == "\n" else pos
            try:
                pos, closed = self._step(state, pos, end, closer, text_mode, depth, collect)
            except _Unlexable:
                if depth:
                    raise
                del self.commands[mark:]
                self.regions.append((start, end))
                return end
            if closed:
                return pos

    def _step(self, state, pos, end, closer, text_mode, depth, collect) -> tuple:
        """Lex one token. Returns (next offset, whether the closer was reached)."""
        src = self.src
        char = src[pos]

        def next_command(operator: str) -> None:
            state.command.end = operator
            state.command = self.new_command(collect, text_mode, False, depth)

        if char == "\n":
            pos += 1
            for pending in state.heredocs:
                pos = self.heredoc(pending, pos, end, depth)
            state.heredocs = []
            next_command("\n")
            return pos, False
        if char == "#":
            return self.comment(pos, end, depth), False
        if char == "&" and src.startswith(">", pos + 1):
            state.redirect = True
            return pos + (3 if src.startswith(">", pos + 2) else 2), False
        if char in "<>" and not src.startswith("(", pos + 1):
            state.redirect = True
            if src.startswith("<<<", pos):
                return pos + 3, False
            if src.startswith("<<", pos):
                state.redirect = False
                pending, pos = self.heredoc_start(pos, end)
                state.heredocs.append(pending)
                return pos, False
            match = _REDIRECT.match(src, pos)
            return match.end() if match else pos + 1, False
        if char == ")":
            if state.parens:
                state.parens -= 1
            elif not state.cases and closer == ")":
                return pos + 1, True
            next_command(")")
            return pos + 1, False
        if char == "(" and not (src.startswith("((", pos) and self.arith(pos, end) is not None):
            state.parens += 1
            next_command("(")
            return pos + 1, False
        if char in ";|&":
            match = _CONTROL.match(src, pos)
            operator = match.group() if match else char
            next_command(operator)
            return pos + len(operator), False
        return self._command_word(state, pos, end, depth), False

    def _command_word(self, state, pos, end, depth) -> int:
        src = self.src
        word, stop = self.word(pos, end, False, True, depth)
        raw = src[pos:stop]
        # A file descriptor before a redirection is not a word.
        if stop < end and src[stop] in "<>" and raw.isdigit() and not src.startswith("(", stop + 1):
            return stop
        word.redirect, state.redirect = state.redirect, False
        command = state.command
        first_words = command.only_reserved
        command.only_reserved = first_words and word.value in _RESERVED
        command.append(word)
        if stop < end and src[stop] == "(" and _ASSIGN_OPEN.fullmatch(raw):
            word.compound = True
            stop = word.bound_end = self.array(stop + 1, end, depth)
        if raw == "case" and first_words:
            state.cases += 1
        if raw == "esac" and state.cases and first_words:
            state.cases -= 1
        return stop

    def array(self, pos, end, depth) -> int:
        """The elements of `NAME=(...)`."""
        src = self.src
        command = self.new_command(None, False, True, depth)
        while True:
            while pos < end and (src[pos] in _BLANKS + "\n" or src.startswith("\\\n", pos)):
                pos += 2 if src[pos] == "\\" else 1
            if pos >= end:
                raise _Unlexable()
            char = src[pos]
            if char == ")":
                return pos + 1
            if char == "#":
                pos = self.comment(pos, end, depth)
            elif char in _OPERATORS and not (char in "<>" and src.startswith("(", pos + 1)):
                pos += 1
            else:
                word, pos = self.word(pos, end, False, True, depth)
                command.append(word)

    def heredoc_start(self, pos, end) -> tuple:
        """Read `<<[-]DELIM`. Returns ((start, delimiter, dash, quoted), next offset)."""
        src = self.src
        start = pos
        pos += 2
        dash = src.startswith("-", pos)
        pos += 1 if dash else 0
        while pos < end and src[pos] in _BLANKS:
            pos += 1
        stop = pos
        while stop < end and src[stop] not in _BLANKS + _OPERATORS:
            if src[stop] in "'\"":
                close = self.find(src[stop], stop + 1, len(src))
                if close < 0 or close >= end:
                    raise _Unlexable()  # the delimiter is unknown, so is the body's end
                stop = close
            elif src[stop] == "\\":
                stop += 1
            stop += 1
        raw = src[pos:stop]
        if not raw:  # `<<''` has a delimiter, the empty one
            raise _Unlexable()
        quoted = any(c in raw for c in "'\"\\")
        return (start, re.sub(r"['\"\\]", "", raw), dash, quoted), stop

    def heredoc(self, pending, pos, end, depth) -> int:
        """Read one heredoc body in text mode. Returns the offset after its delimiter."""
        _, delimiter, dash, quoted = pending
        while pos < end:
            stop = self.line_end(pos, end)
            line = self.src[pos:stop]
            if (line.lstrip("\t") if dash else line) == delimiter:
                return min(stop + 1, end)
            if _RULES["HEREDOC"]:
                self.text_line(pos, stop, not quoted, depth)
            pos = stop + 1
        raise _Unlexable()

    def text_line(self, pos, stop, live, depth) -> None:
        """Lex one line in text mode: quotes are dropped and `#` is ordinary."""
        src = self.src
        command = self.new_command(None, True, False, depth)
        while pos < stop:
            if src[pos] in _BLANKS:
                pos += 1
                continue
            procsub = live and src[pos] in "<>" and src.startswith("(", pos + 1)
            if src[pos] in _OPERATORS and not procsub:
                pos += 1
                command = self.new_command(None, True, False, depth)
                continue
            mark = len(self.commands)
            start = pos
            try:
                word, pos = self.word(pos, stop, True, live, max(depth, 1))
            except _Unlexable:
                del self.commands[mark:]
                self.regions.append((start, stop))
                return
            if word.parts:
                command.append(word)

    def arith(self, pos, end):
        """`pos` is at `((`. Returns the offset after the matching `))`, or None."""
        src = self.src
        level, cursor = 0, pos
        while cursor < end:
            char = src[cursor]
            if char == "\\":
                cursor += 2
                continue
            self.spend(1)
            if char in "'\"":
                cursor = self.find(char, cursor + 1, end)
                if cursor < 0:
                    return None
            elif char == "(":
                level += 1
            elif char == ")":
                level -= 1
                if level == 1:  # only `))` closes arithmetic; else these are subshells
                    return cursor + 2 if src.startswith(")", cursor + 1, end) else None
            cursor += 1
        return None

    def word(self, pos, end, text_mode, live, depth) -> tuple:
        """Lex one word from `pos`. `live` says whether expansions apply."""
        src = self.src
        word = _Word(pos)
        while pos < end:
            char = src[pos]
            if char in _BLANKS:
                break
            procsub = char in "<>" and live and src.startswith("(", pos + 1)
            arithmetic = pos == word.start and src.startswith("((", pos) and not text_mode
            if char in _OPERATORS and not procsub and not arithmetic:
                break
            if char == "(":
                stop = self.arith(pos, end)
                if stop is None:
                    raise _Unlexable()
                word.add_part(_Part("arith", src[pos:stop], src[pos + 2 : stop - 2]))
                pos = stop
            elif char in "<>":
                pos = self.substitution(word, "procsub", pos, end, text_mode, depth)
            elif char == "\\":
                pos = self.escape(word, pos, end, text_mode and not live)
            elif char in "'\"" and text_mode:
                pos += 1
            elif char == "'":
                close = self.find("'", pos + 1, end)
                if close < 0:
                    raise _Unlexable()
                word.add(self.multiline(src[pos + 1 : close]))
                pos = close + 1
            elif char == '"':
                pos = self.double_quoted(word, pos + 1, end, depth, text_mode)
            else:
                pos = self.bare(word, pos, end, text_mode, live, depth)
        word.close(pos)
        return word, pos

    def bare(self, word, pos, end, text_mode, live, depth) -> int:
        """One unquoted character, expansion, glob or brace list."""
        char = self.src[pos]
        if char in "$`" and live:
            stop = self.expansion(word, pos, end, depth, text_mode, False)
            if stop is not None:
                return stop
        if char in "*?[":
            word.add_part(_Part("glob", char))
            return pos + 1
        if char == "{":
            stop = self.brace_end(pos, text_mode)
            if stop is not None and stop <= end:
                word.add_part(_Part("brace_alt", self.src[pos:stop]))
                return stop
        word.add(char)
        return pos + 1

    def escape(self, word, pos, end, quoted_text) -> int:
        if quoted_text:
            word.add("\\")
            return pos + 1
        if pos + 1 >= end:
            return pos + 1
        if self.src[pos + 1] != "\n":
            word.add(self.src[pos + 1])
        return pos + 2

    def multiline(self, text: str) -> str:
        """MLSTRING off skips the `#` lines of a quoted string."""
        if _RULES["MLSTRING"] or "\n" not in text:
            return text
        first, *rest = text.split("\n")
        return "\n".join([first] + [line for line in rest if not line.lstrip().startswith("#")])

    def double_quoted(self, word, pos, end, depth, text_mode) -> int:
        src = self.src
        word.add("")
        while pos < end:
            char = src[pos]
            if char == '"':
                return pos + 1
            if char == "\\" and pos + 1 < end and src[pos + 1] in '$`"\\\n':
                if src[pos + 1] != "\n":
                    word.add(src[pos + 1])
                pos += 2
                continue
            if char in "$`":
                stop = self.expansion(word, pos, end, depth, text_mode, True)
                if stop is not None:
                    pos = stop
                    continue
            if char == "\n" and not _RULES["MLSTRING"]:
                stop = src.find("\n", pos + 1, end)
                if stop >= 0 and src[pos + 1 : stop].lstrip().startswith("#"):
                    pos = stop
                    continue
            word.add(char)
            pos += 1
        raise _Unlexable()

    def expansion(self, word, pos, end, depth, text_mode, quoted):
        """Lex `$...` or a backtick. Returns the next offset, or None for a plain `$`."""
        self.nesting += 1
        if self.nesting > _MAX_DEPTH:
            self.nesting -= 1
            raise _Unlexable()
        try:
            if self.src[pos] == "`":
                return self.backticks(word, pos, end, text_mode, depth)
            return self.dollar(word, pos, end, depth, text_mode, quoted)
        finally:
            self.nesting -= 1

    def backticks(self, word, pos, end, text_mode, depth) -> int:
        src = self.src
        close = pos + 1
        while close < end and src[close] != "`":
            close += 2 if src[close] == "\\" else 1
        if close >= end:
            raise _Unlexable()
        self.spend(close - pos)
        commands: list = []
        self.block(pos + 1, close, None, text_mode, depth + 1, commands)
        part = _Part("cmd", src[pos : close + 1], src[pos + 1 : close], tuple(commands))
        word.add_part(part)
        return close + 1

    def substitution(self, word, kind, pos, end, text_mode, depth) -> int:
        """`$(...)`, `<(...)` or `>(...)`: the body is lexed as commands."""
        self.nesting += 1
        try:
            if self.nesting > _MAX_DEPTH:
                raise _Unlexable()
            commands: list = []
            stop = self.block(pos + 2, end, ")", text_mode, depth + 1, commands)
        finally:
            self.nesting -= 1
        part = _Part(kind, self.src[pos:stop], self.src[pos + 2 : stop - 1], tuple(commands))
        word.add_part(part)
        return stop

    def dollar(self, word, pos, end, depth, text_mode, quoted):
        src = self.src
        following = src[pos + 1 : pos + 2]
        if following == "(":
            stop = self.arith(pos + 1, end) if src.startswith("((", pos + 1) else None
            if stop is not None:
                word.add_part(_Part("arith", src[pos:stop], src[pos + 3 : stop - 2]))
                return stop
            return self.substitution(word, "cmd", pos, end, text_mode, depth)
        if following == "[":
            return self.old_arithmetic(word, pos, end)
        if following == "{":
            return self.braced(word, pos, end, text_mode, quoted)
        if following == "'" and not quoted:
            return self.ansi(word, pos, end)
        if following == '"' and not quoted:
            return self.double_quoted(word, pos + 2, end, depth, text_mode)
        match = _NAME_RE.match(src, pos + 1, end)
        if match:
            word.add_part(_Part("var", src[pos : match.end()], match.group()))
            return match.end()
        if following and following in "0123456789@*#?$!-":
            word.add_part(_Part("special", src[pos : pos + 2], following))
            return pos + 2
        return None

    def old_arithmetic(self, word, pos, end) -> int:
        """`$[...]`."""
        cursor, level = pos + 2, 1
        while cursor < end and level:
            level += (self.src[cursor] == "[") - (self.src[cursor] == "]")
            cursor += 1
        self.spend(cursor - pos)
        if level:
            raise _Unlexable()
        word.add_part(_Part("arith", self.src[pos:cursor], self.src[pos + 2 : cursor - 1]))
        return cursor

    def ansi(self, word, pos, end) -> int:
        cursor = pos + 2
        while cursor < end and self.src[cursor] != "'":
            cursor += 2 if self.src[cursor] == "\\" else 1
        if cursor >= end:
            raise _Unlexable()
        self.spend(cursor - pos)
        word.add_part(_Part("ansi", self.src[pos : cursor + 1], self.src[pos + 2 : cursor]))
        return cursor + 1

    def braced(self, word, pos, end, text_mode, quoted) -> int:
        """`${...}`. The body is kept raw."""
        src = self.src
        cursor, level = pos + 2, 1
        while level:
            if cursor >= end:
                raise _Unlexable()
            self.spend(1)
            char = src[cursor]
            if char == "\\":
                cursor += 2
                continue
            if (char == "'" and not quoted) or char == '"':
                cursor = self.skip_quoted(cursor, end)
                continue
            if char == "$" and src.startswith("(", cursor + 1):
                cursor = self.skip_expansion(cursor, end, text_mode, quoted)
                continue
            if char == "{" and src[cursor - 1] == "$":
                level += 1
            elif char == "}":
                level -= 1
            cursor += 1
        body = src[pos + 2 : cursor - 1]
        if _NAME_RE.fullmatch(body):
            kind = "var"
        elif _SPECIAL_BODY.fullmatch(body):
            kind = "special"
        else:
            kind = "brace"
        word.add_part(_Part(kind, src[pos:cursor], body))
        return cursor

    def skip_quoted(self, pos, end) -> int:
        if self.src[pos] == "'":
            close = self.find("'", pos + 1, end)
            if close < 0:
                raise _Unlexable()
            return close + 1
        mark = len(self.commands)
        stop = self.double_quoted(_Word(pos), pos + 1, end, 1, False)
        del self.commands[mark:]
        return stop

    def skip_expansion(self, pos, end, text_mode, quoted) -> int:
        """Pass over `$(...)` inside `${...}`; its commands are not kept."""
        mark = len(self.commands)
        stop = self.expansion(_Word(pos), pos, end, 1, text_mode, quoted)
        del self.commands[mark:]
        return stop


@dataclasses.dataclass
class _BlockState:
    command: _Command
    parens: int = 0
    cases: int = 0
    redirect: bool = False
    heredocs: list = dataclasses.field(default_factory=list)


# ---------------------------------------------------------------------------
# Shell: command families, known values and roots (sections 8.2.4 to 8.2.7)
# ---------------------------------------------------------------------------

_SHELLS = ("bash", "sh", "dash", "zsh", "ksh", "su", "runuser")
_PYTHON_NAME = re.compile(r"python(3(\.[0-9]+)?)?")
_LETTER_OPTION = re.compile(r"-[A-Za-z]*")
_SIGNED_OPTION = re.compile(r"[-+][A-Za-z]*")
_GLUED_CODE = re.compile(r"-[A-VYZa-ln-z]*c.", re.S)
_SPLIT_STRING = re.compile(r"-[A-Za-z]*S|--split-string")
_GLUED_OPTION = re.compile(r"-[A-Za-z]*c")
_DECLARERS = ("local", "readonly", "export", "declare")
_NAME_BUILTINS = ("declare", "typeset", "local", "export", "readonly")
# Options of these builtins that take a value, which is then not a name operand.
_VALUE_OPTIONS = {"read": "dinNptu", "mapfile": "dnOsuCc", "readarray": "dnOsuCc"}
_VALUE_OPTION_RE = {
    name: re.compile("-[A-Za-z]*[" + letters + "]") for name, letters in _VALUE_OPTIONS.items()
}
_NAME_VALUE_OPTION = {"printf": "-v", "wait": "-p"}
_BASH_ASSIGNED = frozenset(
    "_ REPLY OPTARG OPTIND OPTERR MAPFILE COPROC PIPESTATUS FUNCNAME LINENO RANDOM SRANDOM "
    "SECONDS EPOCHSECONDS EPOCHREALTIME PWD OLDPWD SHLVL HOSTNAME UID EUID PPID IFS HOME "
    "GROUPS HISTCMD".split()
)
_IDENTIFIER = re.compile(r"(?<![A-Za-z0-9_$])(?<!\$\{)" + _NAME)
_MENTION = re.compile("(" + _NAME + r")(?:$|\+?=|\[)")
_FD_BRACES = re.compile(r"\{(" + _NAME + r")\}")
_OPTION_NAME = re.compile(r"-[A-Za-z]\w+")
_MAX_OPTION = 256  # a longer option word cannot be listed name by name
_BODY_PARAMETER = re.compile("^[#!]?(" + _NAME + ")")
_ASSIGN_DEFAULT = re.compile(r"(\[[^]]*\])?:?=")
_LEADING_PARAMETER = re.compile(r"!?(?:" + _NAME + r"|[0-9]+|[@*#?$!-])")
_DIRNAME_SOURCE = re.compile(r'dirname\s+"\$\{BASH_SOURCE\[0\]\}"')
_DIRNAME_ZERO = re.compile(r'dirname\s+"\$0"')
_GIT_TOPLEVEL = re.compile(r"\s*git\s+rev-parse\s+--show-toplevel(\s+2>\s*/dev/null)?\s*")
_CD_PREFIX = re.compile(r"\s*cd\s+")
_CD_SUFFIX = re.compile(r"(\s+2>\s*/dev/null)?\s*&&\s*")
_SAFE_VALUE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_PIECES = re.compile(r"\$\{|[\s;&|()<>}]+")
_QUOTES = re.compile("[\"'`]")
_MAX_ROOT_CHAIN = 64
# A substitution or a word in a `${...}` or arithmetic body that can run a string or a file.
_RUNS = re.compile(r"\$\(|`|[<>]\(")
_RUNNER_PIECES = re.compile(r"[\s\"'`{};&|()<>]+")
_BODY_NAME = re.compile(r"\$\{(!?)(" + _NAME + ")")
_LISTED_BODY = re.compile(r"\$\[|\$\{(?!" + _NAME + r"\})")
_ELEMENT_OPTION = re.compile(r"-[vp](" + _NAME + r")\[")


def _strip_operators(body: str) -> str:
    """Blank the leading parameter and operator of a `${...}` body and of each inner `${`."""
    starts = [0] + [m.end() for m in re.finditer(r"\$\{", body)]
    kept, done, bracket = [], 0, -1
    for start in starts:
        prefix = max(start - 2, 0)  # the `${` in front, if any
        if prefix < done:
            continue
        match = _LEADING_PARAMETER.match(body, start)
        if not match:
            continue
        stop = match.end()
        if body.startswith("[", stop):
            if bracket < stop:
                bracket = body.find("]", stop)
                bracket = len(body) if bracket < 0 else bracket
            if bracket < len(body):
                stop = bracket + 1
        stop += 1 if body.startswith(":", stop) else 0
        if stop < len(body) and body[stop] in "-+=?":
            kept += [body[done:prefix], " "]
            done = stop + 1
    kept.append(body[done:])
    return "".join(kept)


def _has_letter(word: str, letters: str, pattern: re.Pattern = _LETTER_OPTION) -> bool:
    """`word` is an option made of letters, one of which is in `letters`."""
    return bool(pattern.fullmatch(word)) and any(c in letters for c in word[1:])


def _next_index(words: list, test) -> list:
    """result[i] is the first index >= i whose word passes `test`, or None."""
    result: list = [None] * (len(words) + 1)
    for index in range(len(words) - 1, -1, -1):
        result[index] = index if test(words[index]) else result[index + 1]
    return result


def _code_operand(args: list, option: int) -> list:
    """The arguments up to the first that is neither an option word nor the value of one."""
    takes_value = _has_letter(args[option].value, "oO", _SIGNED_OPTION)
    cursor = option + 1
    while cursor < len(args):
        value = args[cursor].value
        parts = args[cursor].parts
        # `-x"$o"` is an option word: only its first part has to be literal.
        if not (takes_value or (parts[:1] and parts[0].kind == "lit" and value[:1] in ("-", "+"))):
            break
        takes_value = not takes_value and _has_letter(value, "oO", _SIGNED_OPTION)
        cursor += 1
    return args[option + 1 : cursor + 1]


def _hides(part: _Part) -> bool:
    """A hiding part: its text is not the text the shell runs. Line and tab escapes are data."""
    if part.kind == "ansi":
        return not any(escape in part.body for escape in ("\\n", "\\r", "\\t"))
    return part.kind == "brace_alt"


def _has_hiding(word: _Word) -> bool:
    return any(map(_hides, word.parts))


def _hidden_option(word: _Word) -> bool:
    """A word that may be a code option: it starts hidden, or with `-` and hides the rest."""
    if not word.parts:
        return False
    first = word.parts[0]
    dashed = first.kind == "lit" and first.text.startswith("-")
    return _hides(first) or (dashed and _has_hiding(word))


def _runner(base: str) -> bool:
    """A command whose first operand is a program it reads."""
    return base in _SHELLS or bool(_PYTHON_NAME.fullmatch(base))


def _program(value: str) -> bool:
    """`.`, `source`, a shell or Python: a command that reads the file it is given."""
    base = posixpath.basename(value)
    return base in (".", "source") or _runner(base)


def _plain_substitution(part: _Part) -> bool:
    """`$(...)` on one line with no blank just inside, the only spelling a root may take."""
    return part.text.startswith("$(") and "\n" not in part.body and part.body == part.body.strip()


def _runs_in_body(body: str) -> bool:
    """A `${...}` or arithmetic body with a substitution that names something that runs code."""
    if not _RUNS.search(body):
        return False
    for piece in _RUNNER_PIECES.split(body):
        base = posixpath.basename(piece)
        if base in ("eval", "trap", "source", ".", "env") or _runner(base):
            return True
        if _GLUED_OPTION.match(piece):
            return True
    return False


def _code_strings(command: _Command) -> tuple:
    """(words that are code strings, words that are code operands), section 8.2.4."""
    args = command.args
    values = [w.value for w in args]
    shell_option = _next_index(values, lambda v: _has_letter(v, "c") or bool(_GLUED_CODE.match(v)))
    python_option = _next_index(
        values,
        lambda v: (v.endswith("c") and bool(_LETTER_OPTION.fullmatch(v)))
        or bool(_GLUED_CODE.match(v)),
    )
    split_option = _next_index(values, lambda v: bool(_SPLIT_STRING.match(v)))
    hidden_option = _next_index(args, _hidden_option)
    assigns = not command.array  # still among the `NAME=` words before the command word
    for index, value in enumerate(values):
        literal = args[index].literal
        assigns = assigns and (value in _RESERVED or bool(_ASSIGN_OPEN.match(value)))
        if assigns and not literal:
            continue
        base = posixpath.basename(value) if literal else ""
        if literal and value == "eval":
            rest = set(args[index + 1 :])
            return rest, rest
        if literal and value == "trap":
            operand = index + 1 + (values[index + 1 : index + 2] == ["--"])
            return set(args[index + 1 :]), set(args[operand : operand + 1])
        python = bool(_PYTHON_NAME.fullmatch(base))
        runs = _runner(base) or base == "env" or not literal
        hidden = hidden_option[index + 1] if runs else None
        if hidden is not None:
            real = split_option if base == "env" else shell_option if not python else python_option
            option = real[index + 1]
            if option is None:
                return set(args[hidden:]), {args[hidden]}
            if hidden <= option:
                if base == "env":
                    real_ones = args[option : option + 2]
                else:
                    real_ones = _code_operand(args, option)
                return set(args[hidden:]), {args[hidden], *real_ones}
        if base in _SHELLS or python or not literal:
            # A shell accepts `-c` inside a cluster; Python and `"$PY"` want it last.
            shell = base in _SHELLS
            option = (shell_option if shell else python_option)[index + 1]
            if option is not None:
                flag = values[option]
                exact = _has_letter(flag, "c") and (shell or flag.endswith("c"))
                if not exact:
                    operands = {args[option]}
                    if not literal and _has_letter(flag, "c"):  # the word may be a shell
                        operands.update(_code_operand(args, option))
                    return set(args[option:]), operands
                return set(args[option + 1 :]), set(_code_operand(args, option))
        if base == "env":
            option = split_option[index + 1]
            if option is not None:
                return set(args[option:]), set(args[option : option + 2])
    return set(), set()


def _assignment(word: _Word):
    """(name, value parts) of a `NAME=value` word, or None."""
    if word.compound or not word.parts or word.parts[0].kind != "lit":
        return None
    match = re.match("(" + _NAME + ")=", word.parts[0].text)
    if not match:
        return None
    rest = word.parts[0].text[match.end() :]
    head = [_Part("lit", rest)] if rest else []
    return match.group(1), head + word.parts[1:]


def _name_expands(value: str, declarer: bool) -> bool:
    """A name operand with an expansion in it (section 8.2.6 (b))."""
    name = re.split(r"\+?=|\[", value, maxsplit=1)[0] if declarer else value.split("=", 1)[0]
    return "\0" in name


class _ShellFile:
    """One shell file: its words, its assignments and mentions, and its decisions."""

    def __init__(self, index: _Index, path: str, policy, libraries) -> None:
        self.index, self.path, self.policy, self.libraries = index, path, policy, libraries
        src = index.tree.read(path).decode("utf-8", "surrogateescape")
        self.nul = "\0" in src and _RULES["UNPARSE"]
        self.src = "" if self.nul else src
        self.lines = _Lines(self.src)
        self.lexer = _Lexer(self.src, self.lines)
        self.lexer.run()
        self.assigned: dict = {}  # name -> [(value parts, raw word)]
        self.mentioned: set = set()
        self.all_unknown = bool(self.lexer.regions) or self.nul
        self.bindings: list = []  # (name, line, raw text)
        self._bound: set = set()
        self._raw: dict = {}
        self._roots: dict = {}
        self._safe: dict = {}
        self._chain: set = set()
        self._command_words: dict = {}
        self._firsts: dict = {}
        self._programs: dict = {}
        self.decided: dict = {}
        if self.nul:
            self.bindings.append(("*", 1, "<file>"))
        for start, end in self.lexer.regions:
            token = _TOKEN.search(self.src, start, end)
            if token:
                self.bindings.append(("*", self.lines.line(start), token.group()))
        for command in self.lexer.commands:
            if command.text_mode:
                for word in command.words:
                    self.body_mentions(word)
            else:
                self.read_command(command)

    # -- bindings -----------------------------------------------------------

    def raw(self, word: _Word) -> str:
        """The source text of a word, shared between its bindings."""
        if word not in self._raw:
            self._raw[word] = self.src[word.start : word.end]
        return self._raw[word]

    def bind(self, name: str, word: _Word) -> None:
        if (name, word.start) not in self._bound:
            self._bound.add((name, word.start))
            # A `var` entry must quote an array's elements too.
            text = self.src[word.start : word.bound_end] if word.compound else self.raw(word)
            self.bindings.append((name, self.lines.line(word.start), text))

    def mention(self, name: str, word: _Word) -> None:
        self.mentioned.add(name)
        self.bind(name, word)

    def mention_identifiers(self, text: str, word: _Word) -> None:
        for name in _IDENTIFIER.findall(text):
            self.mention(name, word)

    def disqualify(self, word: _Word) -> None:
        """A whole-file disqualifier: every name becomes unknown."""
        self.all_unknown = True
        self.bind("*", word)

    def assign(self, name: str, value: list, word: _Word) -> None:
        self.assigned.setdefault(name, []).append((value, self.raw(word)))
        self.bind(name, word)

    def body_mentions(self, word: _Word) -> None:
        """Mentions inside `brace` and `arith` bodies, which the shell evaluates anywhere."""
        for part in word.parts:
            if part.kind == "brace":
                lead = _BODY_PARAMETER.match(part.body)
                rest = part.body[lead.end() :] if lead else part.body
                if lead and _ASSIGN_DEFAULT.match(rest):
                    self.mention(lead.group(1), word)
                self.mention_identifiers(rest, word)
                self.body_assignments("${" + part.body, word)
            elif part.kind == "brace_alt" and _LISTED_BODY.search(part.text):
                self.mention_identifiers(part.text, word)
                self.body_assignments(part.text, word)
            elif part.kind == "arith":
                self.mention_identifiers(part.body, word)
                self.body_assignments(part.body, word)

    def body_assignments(self, body: str, word: _Word) -> None:
        """`${NAME:=...}` at any depth sets NAME; `${!NAME:=...}` sets a name we cannot read."""
        bracket = -1  # the next `]`, kept so that unclosed subscripts stay linear
        for match in _BODY_NAME.finditer(body):
            indirect, name = match.groups()
            stop = match.end()
            if body.startswith("[", stop):
                if bracket < stop:
                    bracket = body.find("]", stop)
                    bracket = len(body) if bracket < 0 else bracket
                stop = bracket + 1
            if body.startswith(("=", ":="), stop):
                if indirect:
                    self.disqualify(word)
                self.mention(name, word)

    def after_reserved(self, args: list) -> int:
        """The index of the first argument that is not a reserved word."""
        first = 0
        while first < len(args) and args[first].value in _RESERVED:
            if self.raw(args[first]) != args[first].value:
                break
            first += 1
        return first

    def first_real(self, command: _Command) -> int:
        """The index of the command word: after reserved and `NAME=` words."""
        if command not in self._firsts:
            args = command.args
            first = self.after_reserved(args)
            while first < len(args) and _ASSIGN_OPEN.match(self.raw(args[first])):
                first += 1
            self._firsts[command] = first
        return self._firsts[command]

    def reads_program(self, command: _Command) -> bool:
        """The command may run `.`, `source`, a shell or Python."""
        if command not in self._programs:
            args = command.args
            first = self.first_real(command)
            self._programs[command] = (first < len(args) and not args[first].literal) or any(
                w.literal and _program(w.value) for w in args
            )
        return self._programs[command]

    def input_target(self, word: _Word) -> bool:
        """`word` follows a `<`."""
        pos = word.start - 1
        while pos >= 0 and self.src[pos] in _BLANKS:
            pos -= 1
        return self.src[pos : pos + 1] == "<" and self.src[pos - 1 : pos] != "<"

    def hidden_command(self, command: _Command):
        """The command word when it has a hiding part, no glob, and no expansion unless
        it has a brace list too, else None.

        The glob condition leaves the regexes of `[[ ... ]]` alone.
        """
        if command not in self._command_words:
            args = command.args
            first = self.first_real(command)
            word = args[first] if first < len(args) and not command.array else None
            if word is not None and not (
                (word.unexpanded or any(p.kind == "brace_alt" for p in word.parts))
                and _has_hiding(word)
                and not any(p.kind == "glob" for p in word.parts)
            ):
                word = None
            self._command_words[command] = word
        return self._command_words[command]

    def read_assignments(self, command: _Command) -> set:
        """Record assignments. Returns the words that are not mentions."""
        done: set = set()
        rest = command.args[self.after_reserved(command.args) :]
        if not rest:
            return done
        if all(_assignment(w) and _ASSIGN_OPEN.match(self.raw(w)) for w in rest):
            for word in rest:
                found = _assignment(word)
                if found:
                    self.assign(found[0], found[1], word)
                    done.add(word)
        elif rest[0].literal and rest[0].value in _DECLARERS:
            options = [w.value for w in rest[1:] if w.value and w.value[0] in "-+"]
            simple = all(re.fullmatch("-[rxg]+", option) for option in options)
            keeps_value = rest[0].value in ("export", "readonly") and not options
            for word in rest[1:]:
                found = _assignment(word)
                if found and simple:
                    self.assign(found[0], found[1], word)
                    done.add(word)
                elif keeps_value and word.literal and _NAME_RE.fullmatch(word.value):
                    done.add(word)
        return done

    def word_mentions(self, word: _Word, is_code: bool) -> None:
        value = word.value
        match = _MENTION.match(value)
        if match:
            self.mention(match.group(1), word)
            if value[match.end() - 1 : match.end()] == "[":
                self.mention_identifiers(value[match.end() :].split("]", 1)[0], word)
        match = _FD_BRACES.fullmatch(value)
        if match:
            self.mention(match.group(1), word)
        if _OPTION_NAME.fullmatch(value):
            if len(value) > _MAX_OPTION:
                self.disqualify(word)
            for start in range(max(2, len(value) - _MAX_OPTION), len(value)):
                if _NAME_RE.fullmatch(value, start):
                    self.mention(value[start:], word)
        element = (
            value.startswith("[") and word.command is not None and word.command.array
        )  # `([NAME]=x)`
        if is_code or element:
            self.mention_identifiers(value, word)
        match = _ELEMENT_OPTION.match(value)
        if match:
            self.mention(match.group(1), word)

    def read_command(self, command: _Command) -> None:
        done = set() if command.array else self.read_assignments(command)
        code, _ = _code_strings(command)
        for word in command.words:
            self.body_mentions(word)
            if word not in done:
                self.word_mentions(word, word in code)
        args = command.args
        values = [w.value for w in args]
        if "let" in values:
            for word in args[values.index("let") + 1 :]:
                self.mention_identifiers(word.value, word)
        self.read_disqualifiers(command)

    def read_disqualifiers(self, command: _Command) -> None:
        """Builtins anywhere in the command that can set any name (section 8.2.6 (b)).

        One pass from the right, so a command with many such words stays linear.
        """
        args = command.args
        count = len(args)
        values = [w.value for w in args]
        # In a name operand a brace list, an ANSI string, `*` and `?` expand too.
        names = [
            "".join(p.text if p.kind == "lit" or p.text == "[" else "\0" for p in w.parts)
            for w in args
        ]
        expands = _next_index(args, lambda w: not w.literal)
        nameref = _next_index(values, lambda v: _has_letter(v, "n"))
        declared = _next_index(names, lambda v: _name_expands(v, True))
        operand = {}
        for builtin, pattern in _VALUE_OPTION_RE.items():
            operand[builtin] = _next_index(
                list(range(count)),
                lambda m, p=pattern: _name_expands(names[m], False)
                and not (m and p.fullmatch(values[m - 1])),
            )
        value_of = {}
        for builtin, option in _NAME_VALUE_OPTION.items():
            value_of[builtin] = (
                _next_index(
                    list(range(count)),
                    lambda m, o=option: m > 0
                    and bool(re.fullmatch(o if o == "-v" else "-[fn]*p", values[m - 1]))
                    and _name_expands(names[m], False),
                ),
                _next_index(
                    list(range(count)),
                    lambda m, o=option: bool(
                        re.match(o + "." if o == "-v" else "-[fn]*p.", values[m], re.S)
                    )
                    and _name_expands(names[m], False),
                ),
            )
        bracketed = _next_index(
            args,
            lambda w: w.value[:1] in ("-", "+")
            and not _ELEMENT_OPTION.match(w.value)  # `-vT[0]` names T
            and any(p.kind == "glob" and p.text == "[" for p in w.parts),
        )
        setters = {*_NAME_BUILTINS, *_VALUE_OPTIONS, *_NAME_VALUE_OPTION, "getopts"}
        hits = []
        for i in range(count - 1, -1, -1):
            name = values[i]
            if name in setters and bracketed[i + 1] is not None:
                hits.append(i)
            if name in ("eval", "trap") and command.depth == 0 and expands[i + 1] is not None:
                hits.append(i)
            if name in ("declare", "typeset", "local") and nameref[i + 1] is not None:
                hits.append(i)
            if name in _NAME_BUILTINS:
                found = declared[i + 1] is not None
            elif name in _VALUE_OPTIONS:
                # The word right after the builtin is never the value of an option.
                found = i + 1 < count and _name_expands(names[i + 1], False)
                found = found and not _VALUE_OPTION_RE[name].fullmatch(values[i + 1])
                found = found or (i + 2 < count and operand[name][i + 2] is not None)
            elif name == "getopts":
                at = i + 2 + (values[i + 1 : i + 2] == ["--"])
                found = at < count and _name_expands(names[at], False)
            elif name in _NAME_VALUE_OPTION:
                separate, attached = value_of[name]
                found = attached[i + 1] is not None
                found = found or (i + 2 < count and separate[i + 2] is not None)
                found = found or (i + 1 < count and _has_hiding(args[i + 1]))
            else:
                continue
            if found:
                hits.append(i)
        for i in reversed(hits):
            self.disqualify(args[i])
        hidden = self.hidden_command(command)
        if hidden is not None:
            self.disqualify(hidden)

    # -- roots --------------------------------------------------------------

    def known(self, name: str) -> bool:
        if not self.assigned.get(name):
            return False
        if not _RULES["VAL-PROV"]:
            return True
        return not (
            self.all_unknown
            or name.startswith("BASH_")
            or name in _BASH_ASSIGNED
            or name in self.mentioned
        )

    def root_of_name(self, name: str):
        """The path of `$name` when it is a root (ROOT-RR, ROOT-DERIVED), else None."""
        if name in self._roots:
            return self._roots[name]
        if name in self._chain or len(self._chain) >= _MAX_ROOT_CHAIN:
            return None
        repo_root = name == "REPO_ROOT"
        if not _RULES["ROOT-RR" if repo_root else "ROOT-DERIVED"] or not self.known(name):
            return None
        self._chain.add(name)
        found = set()
        for value, raw in self.assigned[name]:
            found.add(
                "." if repo_root and self.is_repo_root(value, raw) else self.root_value(value)
            )
        self._chain.discard(name)
        result = found.pop() if len(found) == 1 else None
        if repo_root and result != ".":
            result = None
        self._roots[name] = result
        return result

    def is_repo_root(self, value: list, raw: str) -> bool:
        """`git rev-parse --show-toplevel`, or a pinned configuration form."""
        forms = {tuple(form) for form in self.policy["repo_root_config_forms"]}
        if (self.path, raw) in forms:
            return True
        if not _RULES["ROOT-RR-CONF"] and any(raw == text for _, text in forms):
            return True
        return (
            len(value) == 1
            and value[0].kind == "cmd"
            and _plain_substitution(value[0])
            and bool(_GIT_TOPLEVEL.fullmatch(value[0].body))
        )

    def root_value(self, parts: list):
        """A root form followed by nothing, or by literal text that starts with `/`."""
        head = self.root_head(parts[0]) if parts else None
        if head is None or any(p.kind != "lit" for p in parts[1:]):
            return None
        suffix = "".join(p.text for p in parts[1:])
        if suffix and not suffix.startswith("/"):
            return None
        return posixpath.normpath(head + suffix)

    def root_head(self, part: _Part):
        if part.kind == "var":
            return self.root_of_name(part.body)
        if part.kind != "cmd" or not _plain_substitution(part):
            return None
        body = part.body
        directory = posixpath.dirname(self.path) or "."
        if _DIRNAME_SOURCE.fullmatch(body):
            return directory if _RULES["ROOT-SD"] else None
        if _DIRNAME_ZERO.fullmatch(body):
            sourced = _RULES["ROOT-SRCLIB"] and self.path in self.libraries
            return directory if _RULES["ROOT-SD"] and not sourced else None
        return self.cd_wrapper(part)

    def cd_wrapper(self, part: _Part):
        """`$(cd "<root value>" && pwd)`."""
        commands = [c for c in part.commands if c.words]
        if len(commands) != 2 or commands[0].end != "&&":
            return None
        change, print_dir = commands
        args = change.args
        redirects = len(change.words) - len(args)
        tail = [w.value for w in print_dir.words]
        if tail not in (["pwd"], ["pwd", "-P"], ["pwd", "-L"]):
            return None
        if len(args) != 2 or args[0].value != "cd" or redirects > 1:
            return None
        before = self.src[args[0].start : args[1].start]
        after = self.src[args[1].end : print_dir.words[0].start]
        if _CD_PREFIX.fullmatch(before) and _CD_SUFFIX.fullmatch(after):
            return self.root_value(args[1].parts)
        return None

    # -- deciding a word (section 8.2.4) ------------------------------------

    def triggers(self, word: _Word) -> tuple:
        """(the word's text as the triggers read it, T1, T2, T4)."""
        pieces = []
        raw_t2 = False
        for part in word.parts:
            if part.kind == "lit":
                pieces.append(part.text)
            elif part.kind == "ansi":
                pieces.append(part.body)
            elif part.kind == "glob":
                pieces.append("" if _RULES["GLOB"] else part.text)
            elif part.kind == "brace_alt":
                text = part.text
                if _RULES["GLOB"]:
                    text = _SHELL_QUOTING.sub("", text)
                    text = text.replace("{", "").replace(",", "/").replace("}", "/")
                pieces.append(text)
                raw_t2 = raw_t2 or bool(_T2_RAW.search(part.text))
            else:
                pieces.append("\0")
        text = "".join(pieces)
        t2 = _RULES["T2"] and bool(raw_t2 or _T2.search(text))
        t4 = _RULES["T4"] and bool(_T4.search(text))
        return text, self.index.has_t1(text), t2, t4

    def listed_t2(self, word: _Word, text: str) -> bool:
        """T2 through a brace list, where `,` and `}` read as `/`. STR-CODE does not use it."""
        for part in word.parts:
            if part.kind == "brace_alt" and _RULES["GLOB"]:
                items = _SHELL_QUOTING.sub("", part.text).replace("{", "")
                if _RULES["T2"] and _T2_RAW.search(items.replace(",", "/").replace("}", "/")):
                    return True
        # A list that holds a substitution is lexed as plain text around it.
        if not (_RULES["T2"] and _T2_LISTED.search(text)):
            return False
        return bool(_OPEN_BRACE.search(_QUOTED_SPAN.sub("", self.raw(word))))

    def raw_triggers(self, body: str) -> bool:
        """T1, T1-TOP, raw T2 or raw T4 in a raw body or token."""
        return bool(
            self.index.has_t1(body)
            or (_RULES["T2"] and _T2_RAW.search(body))
            or (_RULES["T4"] and _T4_RAW.search(body))
        )

    def piece_is_script(self, text: str) -> bool:
        return any(self.index.has_t6(p) for p in _PIECES.split(_QUOTES.sub("", text)))

    def opaque(self, word: _Word) -> bool:
        for part in word.parts:
            if part.kind == "brace_alt" and _LISTED_BODY.search(part.text):
                return True
            if part.kind not in ("brace", "arith"):
                continue
            for body in (part.body, _SHELL_QUOTING.sub("", part.body)):
                if self.raw_triggers(body) or _runs_in_body(body):
                    return True
                if (part.kind == "brace" or _RUNS.search(body)) and self.piece_is_script(
                    _strip_operators(body)
                ):
                    return True
        return False

    def candidate(self, word: _Word) -> list:
        """The parts without one leading `NAME=` or `--option=`."""
        parts = word.parts
        if parts and parts[0].kind == "lit":
            match = _OPTION_PREFIX.match(parts[0].text)
            if match:
                rest = parts[0].text[match.end() :]
                return ([_Part("lit", rest)] if rest else []) + parts[1:]
        return parts

    def string_code(self, word: _Word, trigger, is_operand: bool) -> bool:
        """STR-CODE: `word` is a code string that cannot be read."""
        text, t1, t2, t4 = trigger
        shown = text.replace("/dev/null", "").replace("\0", "$")
        if not word.literal:
            return not (t1 or t2 or t4) and (is_operand or "/" in shown)
        # The whole word, `NAME=` included, has to be the path.
        if _PLAIN.fullmatch(word.value) and _first_segment(word.value) in self.index.top:
            return False
        return t1 or t4 or (("$" in shown or "`" in shown) and "/" in shown)

    def decide(self, word: _Word, is_code: bool, is_operand: bool):
        """The outcome tuple of a word, or None when it is no occurrence."""
        trigger = self.triggers(word)
        text, t1, t2, t4 = trigger
        if _RULES["OPAQUE"] and self.opaque(word):
            return _drift("opaque-body")
        if _RULES["STR-CODE"] and is_code and self.string_code(word, trigger, is_operand):
            return _drift("string-code")
        if not (t1 or t2 or t4 or self.listed_t2(word, text)):
            if _RULES["GLOB"] and self.unread_program(word):
                return _drift("glob")
            named = word.unexpanded and self.index.has_t6(text)
            if named or (is_code and self.piece_is_script(text)):
                return _drift("bare-name")
            return None
        if _RULES["DEVNULL"] and word.literal and word.value == "/dev/null":
            return _no_node("dev-null")
        if t4 and not (t1 or t2):
            return self.module_word(word)
        return self.path_word(word)

    def unread_program(self, word: _Word) -> bool:
        """A hidden command word, or a hidden file name where a program is read."""
        command = word.command
        if command is None or command.text_mode or command.array or not word.unexpanded:
            return False
        if word is self.hidden_command(command):
            return True
        hides = any(p.kind in ("glob", "brace_alt", "ansi") for p in word.parts)
        if word.arg_index < 0:
            return hides and self.input_target(word) and self.reads_program(command)
        if word.value.startswith(("-", "+")) or not hides:
            return False
        before = word.arg_index - 1
        while before >= 0 and command.args[before].value.startswith(("-", "+")):
            before -= 1
        if before < 0:
            return False
        if not command.args[before].literal:
            # `"$PY" x*.py`: a command word with an expansion may name a shell or Python.
            return before == self.first_real(command)
        return _program(command.args[before].value)

    def module_word(self, word: _Word) -> tuple:
        """E-MOD-M: a dotted name directly after `-m`."""
        if (
            _RULES["E-MOD-M"]
            and word.literal
            and _DOTTED.fullmatch(word.value)
            and word.arg_index > 0
            and word.command is not None
        ):
            before = word.command.args[word.arg_index - 1]
            pymod = len(before.parts) == 1 and before.parts[0].kind == "brace"
            if (before.literal and before.value == "-m") or (
                pymod and before.parts[0].body == "_HOS_PYMOD[@]"
            ):
                return _run_module(self.index, word.value)
        return _drift("module-token")

    def path_word(self, word: _Word) -> tuple:
        """Steps 6 to 10: glob, P1, P2 and P2B."""
        globbed = any(p.kind in ("glob", "brace_alt") for p in word.parts)
        if _RULES["GLOB"] and globbed:
            return _drift("glob")
        parts = self.candidate(word)
        if globbed:
            parts = _as_literal(parts)
        if not parts:
            return _drift("unclassified")
        if len(parts) == 1 and parts[0].kind == "lit":
            return _p1(self.index, self.policy, parts[0].text)
        if _RULES["P2"] and parts[0].kind in ("var", "cmd"):
            head = self.root_head(parts[0])
            if head is not None:
                suffix = parts[1:]
                if all(p.kind == "lit" for p in suffix):
                    tail = "".join(p.text for p in suffix)
                    if tail.startswith("/"):
                        path = posixpath.normpath(head + tail)
                        return _place(self.index, self.policy, path, tail, "p2")
                elif suffix[0].kind == "lit":
                    return self.p2b(head, suffix)
        return _drift("unclassified")

    def p2b(self, head: str, suffix: list) -> tuple:
        """A run-time file under an allowlisted directory of the repository root."""
        prefix = suffix[0].text
        literals = [p.text for p in suffix if p.kind == "lit"]
        read_empty = "".join(p.text if p.kind == "lit" else "" for p in suffix).split("/")
        segments = "".join(p.text if p.kind == "lit" else "\0" for p in suffix).split("/")
        contained = (
            head == "."
            and not any(p.kind == "ansi" for p in suffix)
            and len(prefix) > 2
            and prefix.startswith("/")
            and prefix.endswith("/")
            and prefix.split("/")[1] in self.policy["noncode_allowlist"]
            and not any(s in (".", "..") for s in segments + read_empty)
            and all(_PLAIN.fullmatch(text) for text in literals)
        )
        if not (_RULES["P2B"] and contained):
            return _drift("p2b")
        if _RULES["P2B-SAFE"] and not all(self.segment_safe(p) for p in suffix if p.kind != "lit"):
            return _drift("p2b-safe")
        return _no_node("p2b")

    def segment_safe(self, part: _Part) -> bool:
        """Section 8.2.7: the expansion cannot add a `/` or name a parent directory."""
        if part.kind not in ("var", "special"):
            return False
        name = part.body
        if name in self.policy["special_params"]:
            usable = name == "$" or not self.all_unknown
            return usable and name not in self.assigned and name not in self.mentioned
        if part.kind != "var" or not self.known(name):
            return False
        if name not in self._safe:
            self._safe[name] = all(
                all(p.kind == "lit" for p in value)
                and bool(_SAFE_VALUE.fullmatch("".join(p.text for p in value)))
                for value, _ in self.assigned[name]
            )
        return self._safe[name]

    def entry_name(self, word: _Word) -> str:
        """The name a `var` entry of `dynamic:` may clear (section 8.5)."""
        parts = self.candidate(word)
        plain_start = (
            len(parts) > 1
            and parts[0].kind == "var"
            and parts[1].kind == "lit"
            and parts[1].text.startswith("/")
        )
        if not plain_start or sum(p.kind != "lit" for p in parts) != 1:
            return ""
        if not all(_PLAIN.fullmatch(p.text) for p in parts if p.kind == "lit"):
            return ""
        segments = "".join(p.text if p.kind == "lit" else "$" for p in parts).split("/")
        return "" if "." in segments or ".." in segments else parts[0].body

    def region_occurrences(self, start: int, end: int) -> list:
        """An unparsable region: its tokens that look like references, or its first token."""
        tokens = list(_TOKEN.finditer(self.src, start, end))
        hits = [
            t
            for t in tokens
            if self.raw_triggers(t.group()) or self.index.has_t6(_QUOTES.sub("", t.group()))
        ]
        return [
            self.occurrence(t.start(), t.group(), _drift("unparsable")) for t in hits or tokens[:1]
        ]

    def occurrence(
        self, pos: int, text: str, outcome: tuple[str, str, tuple], var: str = ""
    ) -> Occurrence:
        return Occurrence(
            self.path, self.lines.line(pos), self.lines.col(pos), text, *outcome, var=var
        )

    def scan(self) -> Scan:
        found = []
        if self.nul:
            found.append(Occurrence(self.path, 1, 1, "<file>", *_drift("unparsable")))
        for command in self.lexer.commands:
            code, operands = (set(), set()) if command.text_mode else _code_strings(command)
            for word in command.words:
                outcome = self.decide(word, word in code, word in operands)
                self.decided[word] = outcome
                if outcome:
                    var = self.entry_name(word) if outcome == _drift("unclassified") else ""
                    found.append(self.occurrence(word.start, self.raw(word), outcome, var))
        if _RULES["UNPARSE"]:
            for start, end in self.lexer.regions:
                found.extend(self.region_occurrences(start, end))
        return Scan(_in_order(found), tuple(self.bindings))


def _as_literal(parts: list) -> list:
    """With GLOB off, `glob` and `brace_alt` text is literal text."""
    chunks: list = []
    for part in parts:
        if part.kind in ("lit", "glob", "brace_alt"):
            if not chunks or not isinstance(chunks[-1], list):
                chunks.append([])
            chunks[-1].append(part.text)
        else:
            chunks.append(part)
    return [_Part("lit", "".join(c)) if isinstance(c, list) else c for c in chunks]


def scan_shell(tree, path: str, policy, libraries: frozenset) -> Scan:
    """Every reference of one shell file (section 8.2)."""
    return _ShellFile(_index(tree), path, policy, libraries).scan()


def sourced_libraries(tree, shell_paths, policy) -> frozenset:
    """The files that another shell file sources, where `$0` names the caller (section 8.1)."""
    index = _index(tree)
    libraries: set = set()
    for path in shell_paths:
        shell = _ShellFile(index, path, policy, frozenset())
        occurrences = shell.scan().occurrences
        edges = {node for o in occurrences if o.outcome == "edge" for node in o.nodes}
        unresolved = False
        for command in shell.lexer.commands:
            if command.text_mode:
                continue
            args = command.args
            first = shell.first_real(command)
            for position, word in enumerate(args):
                if not (word.literal and word.value in ("source", ".")):
                    continue
                operand = position + 1
                if operand < len(args) and args[operand].value == "--":
                    operand += 1
                outcome = shell.decided.get(args[operand]) if operand < len(args) else None
                if outcome and outcome[0] == "edge":
                    libraries.update(outcome[2])
                elif position == first or word.value == "source":
                    unresolved = True
        if unresolved:
            libraries |= edges
    return frozenset(libraries & set(shell_paths))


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
_TAINT_CALLS |= {"join", "normpath"}
_TAINT_CALLS |= {"relpath", "normcase", "expanduser", "expandvars", "fsdecode", "fsencode"}
_LISTING_METHODS = ("glob", "rglob", "iterdir", "with_name", "with_suffix", "with_stem")
_IMPORT_CALLS = ("import_module", "__import__")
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
    if _is_constructor(node) and len(node.args) > 1 and _literal(node.args[0]) is None:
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
    tainted_base: bool = False


def _target_keys(target) -> set:
    """The names and attributes that a binding target binds."""
    keys = set()
    for node in ast.walk(target):
        if isinstance(node, ast.Name):
            keys.add(node.id)
        elif isinstance(node, ast.Attribute):
            keys.add("." + node.attr)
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

    def value_bindings(self) -> list:
        """(keys bound, value) pairs that can carry taint."""
        bindings = []
        for node in ast.walk(self.module):
            if isinstance(node, ast.Assign):
                pairs = [(node.targets, node.value)]  # one record for `a = b = value`
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value:
                pairs = [([node.target], node.value)]
            elif isinstance(node, ast.AugAssign):
                pairs = [([node.target], node.value)]
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                pairs = [([node.target], node.iter)]
            elif isinstance(node, ast.withitem) and node.optional_vars:
                pairs = [([node.optional_vars], node.context_expr)]
            else:
                pairs = []
            for targets, value in pairs:
                keys = set().union(*map(_target_keys, targets))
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
            if not fresh or not (self.tainted(value) or self.names_directory(value)):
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

    def tainted(self, node) -> bool:
        """May hold a path to this repository (an over-estimate)."""
        if isinstance(node, ast.Name):
            return node.id == "__file__" or node.id in self.tainted_keys
        if isinstance(node, ast.Attribute):
            return "." + node.attr in self.tainted_keys or (
                node.attr in ("parent", "parents") and self.tainted(node.value)
            )
        if isinstance(node, ast.Subscript):
            return self.tainted(node.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return self.tainted(node.left) or self.tainted(node.right)
        if isinstance(node, ast.IfExp):
            return self.tainted(node.body) or self.tainted(node.orelse)
        if isinstance(node, ast.BoolOp):
            return any(self.tainted(v) for v in node.values)
        holders = (
            ast.JoinedStr,
            ast.FormattedValue,
            ast.Tuple,
            ast.Starred,
            ast.NamedExpr,
            ast.List,
            ast.Set,
            ast.Dict,
            ast.ListComp,
            ast.SetComp,
            ast.DictComp,
            ast.GeneratorExp,
        )
        if isinstance(node, holders):
            return any(self.tainted(c) for c in ast.iter_child_nodes(node))
        if not isinstance(node, ast.Call):
            return False
        func = node.func
        if isinstance(func, ast.Name) and func.id in self.tainted_keys:
            return True
        if isinstance(func, ast.Attribute):
            if "." + func.attr in self.tainted_keys:
                return True
            if func.attr in _PATH_METHODS and self.tainted(func.value):
                return True
        arguments = node.args + [k.value for k in node.keywords]
        return _call_name(node) in _TAINT_CALLS and any(map(self.tainted, arguments))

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
                chain.tainted_base = self.tainted(node)
                break
        chain.segments = [s for group in reversed(segments) for s in group]
        return chain

    def names_code(self, node) -> bool:
        value = _text(node)
        return value is not None and (self.index.is_dir_name(value) or self.index.has_t1(value))

    def triggered(self, chain: _Chain) -> bool:
        base = [] if chain.base is None else [chain.base]
        anchored = chain.reaches_file or chain.tainted_base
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
            and not chain.tainted_base
            and not chain.reaches_file
        )
        segments = [_literal(s) for s in chain.segments]
        if unknown_base and len(segments) == 1 and segments[0] and _join_of(_unwrap_str(node)):
            outcome = _p1(self.index, self.policy, segments[0])
            if outcome[0] == "edge":
                return outcome
        if chain.reaches_file:
            return _drift("file-unconsumed")
        return _drift("p3-nonliteral" if chain.tainted_base else "unanchored")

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
        if name is not None and _DOTTED.fullmatch(name):
            return False
        if name is not None and _RULES["E-MOD-IMPORTLIB"] and _MODULE_NAME.fullmatch(name):
            outcome = self.classify_module(name, [])
        else:
            outcome = _drift("module-token")
        if outcome:
            self.add(node, outcome)
        self.visit(node.func)
        for argument in node.args[1:]:
            self.visit(argument)
        for keyword in node.keywords:
            if node.args or keyword.arg != "name":
                self.visit(keyword.value)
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
                    and self.tainted(value.value)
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

    def visit_operation(self, node) -> None:
        """T3-FILE and T3-ANCHOR outside a path expression, then the children."""
        if isinstance(node, ast.Attribute) and node.attr == "__file__" and _RULES["T3-FILE"]:
            self.add(node, _drift("file-unconsumed"))
        if _RULES["T3-ANCHOR"]:
            added = isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
            grown = isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add)
            if (added and self.tainted(node.left)) or (grown and self.tainted(node.target)):
                self.add(node, _drift("p3-nonliteral"))
            elif (
                _is_method(node, _LISTING_METHODS)
                and self.tainted(node.func.value)
                and not self.only_anchor(node.func.value)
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
# `dynamic:` entries (section 8.5)
# ---------------------------------------------------------------------------

_ORDINAL = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)")
_ENTRY_ACTION = re.compile(r"(expands-to|not-code)=(.*)")


@dataclasses.dataclass(frozen=True)
class _Entry:
    line: int
    text: str
    kind: str  # "occ" | "var"
    path: str
    selector: str  # the occurrence text, or the name
    ordinal: int = 0
    count: int = 0
    bindings: tuple = ()
    expands: tuple = ()


def _parse_entry(index: _Index, number: int, line: str):
    """A well-formed entry, or None."""
    fields = line.split("\t")
    if len(fields) != 5 or fields[0] not in ("occ", "var"):
        return None
    kind, path, which, quoted, action = fields
    match = _ENTRY_ACTION.fullmatch(action)
    if not match or not match.group(2).strip():
        return None
    verb, value = match.groups()
    if kind == "var" and verb != "not-code":
        return None
    expands = tuple(value.split(",")) if verb == "expands-to" else ()
    if any(target not in index.files for target in expands):
        return None
    try:
        decoded = json.loads(quoted)
        ordinal = _ORDINAL.fullmatch(which)
        position, count = (int(ordinal.group(1)), int(ordinal.group(2))) if ordinal else (0, 0)
    except ValueError:
        return None
    if kind == "occ":
        if not isinstance(decoded, str) or not position:
            return None
        return _Entry(number, line, kind, path, decoded, position, count, expands=expands)
    if not isinstance(decoded, list) or not all(isinstance(x, str) for x in decoded):
        return None
    if not _NAME_RE.fullmatch(which):
        return None
    return _Entry(number, line, kind, path, which, bindings=tuple(decoded))


def _read_entries(index: _Index, text: str, scans: dict, fail) -> list:
    entries = []
    seen: set = set()
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.startswith("#"):
            continue
        entry = _parse_entry(index, number, line)
        if entry is None or entry.path not in scans:
            fail(number, line, "dyn-shape")
            continue
        key = (entry.kind, entry.path, entry.selector, entry.ordinal)
        if (entry.kind == "var" and entry.path.endswith(".py")) or key in seen:
            fail(number, line, "dyn-shape")
            continue
        seen.add(key)
        entries.append(entry)
    return entries


def _apply_occurrence(index: _Index, entry: _Entry, original: tuple, cleared: list, fail) -> None:
    hits = [
        number
        for number, o in enumerate(original)
        if o.outcome == "drift" and o.text == entry.selector and o.rule != "unparsable"
    ]
    if _RULES["DYN-COUNT"] and (len(hits) != entry.count or entry.ordinal > entry.count):
        fail(entry.line, entry.text, "dyn-count")
        return
    if entry.ordinal > len(hits):
        if _RULES["DYN-STALE"]:
            fail(entry.line, entry.text, "dyn-stale")
        return
    number = hits[entry.ordinal - 1]
    cleared[number] = dataclasses.replace(
        original[number],
        outcome="edge" if entry.expands else "no_node",
        rule="dynamic",
        nodes=tuple(index.node(target) for target in sorted(set(entry.expands))),
    )


def _apply_name(entry: _Entry, bindings: tuple, cleared: list, fail) -> None:
    texts = sorted(text for name, _, text in bindings if name == entry.selector)
    unlisted = any(name == "*" for name, _, _ in bindings)
    if _RULES["DYN-VAR"] and (unlisted or texts != sorted(entry.bindings)):
        fail(entry.line, entry.text, "dyn-var")
        return
    count = 0
    for number, o in enumerate(cleared):
        if o.outcome == "drift" and o.rule == "unclassified" and o.var == entry.selector:
            cleared[number] = dataclasses.replace(o, outcome="no_node", rule="dynamic")
            count += 1
    if not count and _RULES["DYN-STALE"]:
        fail(entry.line, entry.text, "dyn-stale")


def check_dynamic(tree, text: str, scans: dict) -> tuple:
    """Apply the entry file to `scans`. Returns (failures, cleared scans)."""
    index = _index(tree)
    failures: list = []

    def fail(number: int, line: str, reason: str) -> None:
        failures.append(Occurrence(DYNAMIC_FILE, number, 1, line, *_drift(reason)))

    entries = _read_entries(index, text, scans, fail)
    cleared = {path: list(scan.occurrences) for path, scan in scans.items()}
    for entry in sorted(entries, key=lambda e: e.kind == "var"):
        if entry.kind == "occ":
            original = scans[entry.path].occurrences
            _apply_occurrence(index, entry, original, cleared[entry.path], fail)
        else:
            _apply_name(entry, scans[entry.path].bindings, cleared[entry.path], fail)
    result = {
        path: dataclasses.replace(scan, occurrences=tuple(cleared[path]))
        for path, scan in scans.items()
    }
    return failures, result


# ---------------------------------------------------------------------------
# `withheld:` lines (section 8.6)
# ---------------------------------------------------------------------------

_WITHHELD_COMMENT = re.compile(r"\s*#\s*withheld\b")
_WITHHELD = re.compile(
    r"# withheld: (\S+)(?: \(n=(0|[1-9][0-9]*); sha256=([0-9a-f]{64})\))? — (\S.*)"
)


def _digest(paths: list) -> str:
    return hashlib.sha256(("\n".join(paths) + "\n").encode("utf-8", "surrogateescape")).hexdigest()


def check_withheld(tree, lines, glob_to_regex) -> list:
    """The failed `withheld:` lines. `detail` of a changed set lists what it matches now."""
    index = _index(tree)
    failures = []
    for number, line in enumerate(lines, 1):
        if not _WITHHELD_COMMENT.match(line):
            continue
        match = _WITHHELD.fullmatch(line)
        if not match or ("*" in match.group(1)) != bool(match.group(2)):
            if _RULES["WH-OPEN"]:
                outcome = _drift("withheld-shape")
                failures.append(Occurrence(MANIFEST_FILE, number, 1, line, *outcome))
            continue
        target, count, digest, _ = match.groups()
        pattern = glob_to_regex(target)
        matches = sorted(p for p in index.files if pattern.match(p))
        if count:
            unchanged = bool(matches) and str(len(matches)) == count and _digest(matches) == digest
        else:
            unchanged = matches == [target]
        if not unchanged and _RULES["WH-SET"]:
            detail = f"n={len(matches)} sha256={_digest(matches)} {' '.join(matches)}"
            outcome = _drift("withheld-set")
            failures.append(Occurrence(MANIFEST_FILE, number, 1, line, *outcome, detail=detail))
    return failures


# ---------------------------------------------------------------------------
# Catalogue rows (section 10.1)
# ---------------------------------------------------------------------------


def _is_shell_file(path: str) -> bool:
    return path.endswith(".sh") or (path.startswith("bin/") and "." not in path.rsplit("/", 1)[-1])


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
    if group == "withheld":
        return check_withheld(tree, case["lines"], glob_to_regex)
    host = case["host"]
    if group == "python":
        return list(scan_python(tree, host, policy).occurrences)
    if group == "prose":
        return list(scan_prose(tree, host).occurrences)
    if group not in ("shell", "dynamic"):
        raise ValueError(f"unknown group: {group!r}")
    shell_paths = [p for p in tree.paths() if _is_shell_file(p)]
    scan = scan_shell(tree, host, policy, sourced_libraries(tree, shell_paths, policy))
    if group == "shell":
        return list(scan.occurrences)
    failures, cleared = check_dynamic(tree, case["dynamic"], {host: scan})
    return list(failures) + list(cleared[host].occurrences)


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
