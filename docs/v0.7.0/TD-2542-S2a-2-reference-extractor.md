# TD-2542-S2a-2: The reference extractor (`_ir_core.py`) and its fixture catalogue

**Status:** Draft; the architect's changes and the final text edits are applied. **Date:** 2027-01-01. **Author:** technical-design (autonomous worker cycle).
**Issue:** #2653, slice S2a-2 of #2542. **Tree read at:** `a1f2c12b5`.
**Binding inputs:** `docs/v0.7.0/ADR-2542-consumer-install-completeness.md` §10 and §11 (the 2027-01-01 bullet of §10 sets this slice's scope), and `docs/v0.7.0/TD-2542-S2a-1-completeness-check.md`, whose code is on `main`. The ADR wins over this document. Where this document and merged code differ on something S2a-1 built, the merged code wins.
**Section numbers** follow the combined S2a design at `6798c6ab2`, so gaps are deliberate. This document states every S2a-2 rule in full. Nothing in the combined text adds to it.

## 1. Purpose, scope and non-goals

The installer ships a fixed list of files. S2b will check that every file a shipped script refers to also ships. To do that, it needs a function that reads one source file and reports every reference to another repository file. S2a-2 builds that function for shell, Python and agent prose, with two small checks for the human-written exception files (`dynamic:` and `withheld:`).

**The one rule: any doubt is drift.** A form that looks like a reference and is not fully understood is reported as `drift`. It is never dropped and never guessed (ADR §11.1).

**In scope:** `_ir_core.py`, its policy keys, its catalogue rows, and one mutation test for each detection rule.

**Out of scope:**
- the real-tree closure, the ship rule, the partition of the file list, and the real `dynamic:` and `withheld:` entries (S2b);
- the completeness tiers and the agent-text closure (S2c);
- exec-position edges, the execution closure and `run_trusted_install` (S2a-3, designed in TD-2542-S2a-3). S2a-2 contains no stub, reserved field or unused policy key for them.

Nothing in this slice ships to consumers.

## 2. Verified anchors

The coder re-anchors on the quoted text. Line numbers are at `a1f2c12b5`.

| Anchor | Text | Used in |
|---|---|---|
| `bin/hos-cron:192` | `REPO_ROOT="$(_conf_val ${ROLE}_root)"` | §5.2, §8.2.5 |
| `bin/hos-cron:199` | `export HOS_CONFIG_DIR REPO_ROOT` | §8.2.6 |
| `bin/hos-cron:420` | `if [[ "$_v" == GIT_* ]]; then unset "$_v"; fi` | §8.2.6 |
| `bin/hos-cron:574` | `python3 -I "$REPO_ROOT/bootstrap/lib/agent_model.py" resolve` | SH-10 |
| `_ir_exec.py`, `class AnchorTree` | `paths()` is a sorted list that includes non-regular entries; `dirs()` is a set without `.`; `from_entries({path: (mode, bytes)})` builds a tree in memory | §8.1, §10.1 |
| `_ir_exec.py`, `parse_policy`, `mutate`, `detector_seed_source`, `seed_context`, `detect_token` | they know only `_ir_exec.py` rules today | §3, §11 |
| `check_install_refs.py`, `test_every_group_nonempty` | pins the groups `selfcheck` and `loader` | §10.7 |
| `install_refs.ini` | `floor_inner = 153`, `floor_ci = 206`, `floor_slow = 206` | §5.2 |

The tree has no `__main__.py`, no relative import, and only `100644` and `100755` entries.

## 3. Files (6), and what ships

| # | File | Change |
|---|---|---|
| 1 | `tests/framework/install_refs/_ir_core.py` | new: the extractor (§8) |
| 2 | `tests/framework/install_refs/install_refs.ini` | the §5.2 keys, floors, `required_ids`, `tagged_files`, `rule_tags` |
| 3 | `tests/framework/install_refs/catalogue.toml` | fixture tree, fixture policy, the §10 rows, the §11.4 mutation rows |
| 4 | `tests/framework/install_refs/_ir_exec.py` | `parse_policy` reads the new keys; the detector harness runs `_ir_core` seeds (§11.1) |
| 5 | `tests/framework/install_refs/check_install_refs.py` | the §10.7 tests; `_ir_core.py` in the scratch helpers |
| 6 | `prompts/tests/framework/install_refs/_ir_core.v2653.md` | new: prompt artifact |

Files 1 to 5 are protected by `tests/framework/install_refs/**`. No file ships, so `framework_consumer_files.txt` and `hos_install.sh` stay unchanged. `SCRIPTS-INDEX.md` stays unchanged too, because nothing is added under `scripts/`.

**`_ir_core.py` is pure.** It reads only through the tree it is given. It contains no subprocess call, no file access, no git, and no `compile`, `exec` or `importlib` use. It imports only `stdlib_common` modules and never imports `_ir_exec`. The S2a-1 self-check enforces this: the file gets no `stdlib_extra` entry and no launch site. The self-check also refuses a subscript or `.get` with a banned name, so the code compares against the string `import_module` with `==` or `in` only. There is no dunder carve-out for `super().__init__`.

## 5. Policy

### 5.2 `install_refs.ini`

| Key | Value | Parsed as |
|---|---|---|
| `target_third_party` | present and empty. S2b fills it from a measurement | words |
| `noncode_allowlist` | `.claudetmp .tmp .ai-local audit .git` | words |
| `repo_root_config_forms` | `bin/hos-cron\|REPO_ROOT="$(_conf_val ${ROLE}_root)"` | one form per **line**, split at the first `\|` into `(file, assignment text)`, because the text contains a space |
| `special_params` | `$ BASHPID RANDOM SECONDS EPOCHSECONDS` | words |
| `tagged_files` | adds `tests/framework/install_refs/_ir_core.py` | words |
| `rule_tags` | adds each §8.8 ID with count 1 | pairs |
| `floor_inner`, `floor_ci`, `floor_slow` | the exact collected counts. Expected from this design: inner 478, ci and slow 582 | integers |
| `required_ids` | adds every §10.7 test, every `test_catalogue[…]` row that §13 cites, and every new `test_mutation[…]` row | words |

Adding a word to any of the first four keys moves outcomes away from drift, so it needs architect approval. `mutation_functions`, `launch_sites` and `stdlib_extra` do not change. The policy that reaches `_ir_core` is the plain mapping that `parse_policy` returns.

## 8. The extractor: `_ir_core.py`

### 8.1 Interface

```python
class Occurrence:   # frozen dataclass
    file: str; line: int; col: int; text: str
    outcome: str    # "edge" | "no_node" | "drift"
    rule: str       # the positive rule, or the drift reason
    nodes: tuple    # node strings; empty unless outcome is "edge"
    var: str        # see §8.5; "" when not applicable
    detail: str     # the withheld set (§8.6); "" otherwise

class Scan:         # frozen dataclass
    occurrences: tuple   # sorted by line, then column
    bindings: tuple      # shell only: (name, line, raw text), see §8.2.6; empty for Python

scan_shell(tree, path, policy, libraries: frozenset) -> Scan
sourced_libraries(tree, shell_paths, policy) -> frozenset
scan_python(tree, path, policy) -> Scan
scan_prose(tree, path) -> Scan
strip_project(text) -> tuple[str, list]           # the text, and (line, text) failures
check_dynamic(tree, text, scans: dict) -> tuple[list, dict]   # failures, and the cleared scans
check_withheld(tree, lines, glob_to_regex) -> list
run_case(case, fixture, tree_factory, glob_to_regex) -> list   # §10.1
```

- **Failures are occurrences.** A failed `dynamic:` entry, `withheld:` line or prose region is a `drift` occurrence, so a caller has one thing to check.
- **`text`, `line` and `col`.** `line` is 1-based, and `col` is 1 plus the offset in the line (for Python, the offset that `ast` gives). Both are the start of the thing that the table names, and at equal positions the enclosing expression comes before the one inside it. Otherwise source order holds, as for two words of one constant.

  | Occurrence | `text` |
  |---|---|
  | shell word | its raw source, quotes included |
  | word of a Python constant | the word. `line` and `col` are those of the constant, also when the word is on a later line of it |
  | `bare-name` of a Python constant | the value of the constant |
  | Python expression, `import_module` call, f-string | its source segment; for a call, the whole call |
  | `p3-nonliteral` outside a path expression | the whole call (`H.glob("*.py")`), or the whole `+` expression |
  | `import` | `import <name>`, one occurrence for each name; for `from`, the whole statement |
  | Python file that does not parse, shell or prose file with a NUL byte | `<file>` |
  | prose token | the token as captured, before stage 2, without `./` or a root prefix |
  | failed marker, `dynamic:` entry or `withheld:` line | the whole line, with `col` 1 |
- **`file`** is the scanned path. For a failure of `check_dynamic` it is the constant `scripts/framework/install_refs_dynamic.txt`, and for a failure of `check_withheld` the constant `scripts/framework/framework_consumer_files.txt`.
- **Report form of a drift:** `pattern drift: <file>:<line>: <text> (<rule>)`, and the `detail` after it when there is one.
- **Nodes** are strings. A bare path is a file. `pkg:<path>` is the `__init__.py` of an imported package, and `anc:<path>` is the `__init__.py` of a package above the target. A path that is both is `pkg:`. A `?` at the end means that the tree does not contain the file. Nodes are sorted by path.
- **Non-regular entries (C-28).** Every function that takes a tree first refuses it, by raising `ValueError` with the path, if any entry has a mode other than `100644` or `100755`. It never skips one. An index of the tree may be cached. The cache holds the tree object itself, not its `id()`.
- **Decoding and failures.** Shell and prose files are decoded as UTF-8 with `surrogateescape`. One that contains a NUL byte is one drift `unparsable` (UNPARSE), with the text `<file>` at line 1, and nothing else in it is scanned. `ast.parse` gets the bytes; `SyntaxError`, `ValueError` and `RecursionError` from it are UNPARSE. No other exception is caught, so any other failure fails the test.
- **`TOP`** is the set of first segments of all tracked paths that have a directory. **`D`** is `TOP` plus the name of every directory below `bootstrap/`, `scripts/` or `bin/`. Both are computed from the tree, never listed by hand.

**Which files are sourced libraries.** `$0` names the caller in a sourced file, so `scan_shell` must know which files are sourced. `sourced_libraries` looks at code only, not at text mode (§8.2.1), and answers that in one pass, with no circularity. It scans each path with an **empty** library set. There `$0` resolves in every file, so this pass finds at least as many edges as any later pass. A file is a library when an edge to it comes directly after the word `source` or `.` (redirections are ignored, and one `--` may stand between). If the operand of `source`, or of `.` as the first word of a command, is not an edge, then every shell file that the same file has an edge to is a library. The result is limited to `shell_paths`. An extra library can only turn an edge into drift.

### 8.2 Shell

#### 8.2.1 Lexer

The lexer is a hand-written state machine over character offsets. It does not use `shlex`, which cannot represent expansions. A word is a list of parts:

| Part | Source |
|---|---|
| `lit` | literal text after quote removal |
| `var` | `$NAME`, `${NAME}` |
| `special` | `$$ $? $! $# $@ $* $- $0`…`$9`, with or without braces |
| `brace` | any other `${…}`. The body is kept raw |
| `cmd` | `$(…)` and backticks. The body is also lexed as commands |
| `procsub` | unquoted `<(…)` and `>(…)`. The body is also lexed as commands |
| `arith` | `$((…))`, `((…))`, `$[…]`. The body is kept raw |
| `ansi` | `$'…'`. The body is kept raw |
| `glob` | unquoted `*`, `?`, `[` |
| `brace_alt` | unquoted `{a,b}` or `{1..3}`. Kept raw |

The **expansion parts** are `var`, `special`, `brace`, `cmd`, `procsub` and `arith`.

- **Words and commands.** Words end at unquoted blanks, newlines and operators (`; & | ( ) < >` and their combinations). A backslash-newline joins lines. Empty `lit` parts are dropped from a word with more than one part, so `"$X"/y` and `$X/y` have the same parts. Operators other than redirections end a simple command.
- **Redirection targets** are words and can be occurrences. They are not arguments, and they never count as "the word before".
- **`case` patterns.** The `)` that ends a pattern does not close an enclosing `$(…)`.
- **Arrays.** In `NAME=(…)` the elements are words, but none is an assignment.
- **Full-line comments** outside quotes and heredocs yield nothing.
- **Multi-line quoted strings** are one word. A `#` line inside one is text.
- **Text mode** applies to heredoc bodies and to trailing comments (`cmd # …`). Each line is lexed on its own. Quote characters are dropped, blanks and operators separate words, and `#` is ordinary. Expansions are live, except under a quoted delimiter (`<<'EOF'`). Words in text mode can be occurrences, but a whole word there is neither an assignment nor a mention (§8.2.6). A piece that cannot be lexed is an unparsable region that ends at its line.
- **Unparsable region.** An unterminated quote, substitution, brace or heredoc makes a region from the start of the word that contains it to the end of the file. Every blank-separated token in the region whose raw text has a T1, T1-TOP, raw T2, T4 or T6 form (§8.2.3; quotes removed for T6) is drift `unparsable`. A region with no such token is one drift `unparsable`, with its first token as `text`. Every name in the file becomes unknown (§8.2.6).

#### 8.2.3 Triggers

A word is an occurrence if at least one trigger fires. Words inside `cmd` and `procsub` bodies are tested on their own as well.

| ID | Fires on |
|---|---|
| T1, T1-TOP | the text `<d>/` anywhere in the word, for `d` in `D`. T1 covers `bootstrap`, `scripts`, `bin` and every directory name below them. T1-TOP covers the rest of `TOP`. `lit` and `ansi` text counts. `glob` text reads as empty. In `brace_alt` text, `{` reads as empty, and `,` and `}` read as `/` |
| T2 | an expansion part followed by `/`, with nothing or only plain characters other than `/` between them, in the same text. So `"${D}_old/x"` fires, a `glob` between them reads as empty, and `"$X"{/a,/b}` fires |
| T4 | `(?:\b\|(?<=m))(scripts\|bin\|bootstrap\|tests)\.` in the same text, followed by a letter, `_` or an expansion part. The `m` case sees `-mscripts.x` |
| T6 | a word with no expansion part whose text, after one leading `NAME=` or `--option=`, has as its last `/` segment the name of a tracked `.sh` or `.py` file below `bootstrap/`, `scripts/` or `bin/`. `__init__.py` does not count. T6 only ever gives drift |

For a raw body or token, the **raw T2 form** is `$NAME`, a one-character parameter, or one of `` } ) ` ``, then any number of quotes and plain characters other than `/`, then `/`. The **raw T4 form** is the T4 pattern followed by a letter, `_`, `$` or a backtick.

#### 8.2.4 Deciding an occurrence

The steps run in order, and the first that gives an outcome decides. Every path through them ends in an outcome, so precedence is total.

1. **OPAQUE.** A `brace` or `arith` part whose raw body has a T1, T1-TOP, raw T2 or raw T4 form → drift `opaque-body`. So does a `brace` body in which a piece meets T6, as in `${HOOK:-./x.sh}`. First the leading parameter (an optional `!`, then a name, digits or a special parameter, with an optional subscript) and its operator (`-`, `=`, `+` or `?`, with an optional `:` before it) are removed, at the start of the body and after each `${` in it. **Pieces** are what remains between blanks, `${`, `}` and the operators `; & | ( ) < >`, with quotes removed. This step also sees a word that no trigger fires on.
2. **STR-CODE.** The word is a code string, as defined below.
   - A word with no expansion part → drift `string-code` if it has a T1, T1-TOP or T4 trigger, or if, with `/dev/null` removed, it contains `$` or a backtick and also a `/`. The exception is a word that is wholly a P1 path: plain characters, first segment in `TOP`.
   - A word with an expansion part that T1, T1-TOP, T2 and T4 do not fire on → drift `string-code` if it is the **code operand**, as defined below, or if, with `/dev/null` removed, it contains a `/`.
   - Otherwise continue.
3. **No other trigger.** T6 fires, or the word is a code string and one of its pieces meets T6 (`bash -c 'cd lib && ./x.sh --a'`) → drift `bare-name`. Otherwise → no occurrence.
4. **DEVNULL.** The word is fully literal and its value is exactly `/dev/null` → no node (rule `dev-null`). `X=/dev/null`, `--log=/dev/null` and a longer word are not covered. A code string was decided in step 2 and is not covered either.
5. **T4 fired, and none of T1, T1-TOP and T2 did.** T6 may have fired too. E-MOD-M: the word is wholly a dotted name, and the argument before it is `-m` or the lone expansion `${_HOS_PYMOD[@]}` → resolve it as a module (§8.3.2, rule `module`). A package target also needs a tracked `<pkg>/__main__.py`, which becomes a node. Without it → drift `module-unresolved`. Any other T4 word → drift `module-token`.
6. **GLOB.** The word has a `glob` or `brace_alt` part → drift `glob`.
7. Remove one leading `NAME=` or `--option=`. What remains is the candidate.
8. **P1**, for a fully literal candidate. WHOLEWORD: after an optional `./`, the first segment must be in `TOP`, else → drift `partial-word`. Then place it (below) with rule `p1`.
9. **P2**, for a candidate that starts with a `var` or `cmd` part that is a known root (§8.2.5).
   - The rest is literal and starts with `/` → join it to the root, and place the result with rule `p2`.
   - The rest is literal and does not start with `/` → drift `unclassified`.
   - The rest starts with literal text and contains an expansion or an `ansi` part → **P2B**: no node (rule `p2b`) only if the root is the repository root; every part of the rest is `lit` or an expansion part, so an `ansi` part is refused; the text before the first expansion starts and ends with `/`; the first segment is in `noncode_allowlist`; no segment is `.` or `..`, also when each expansion in it is read as empty; and the literal text has plain characters only. Otherwise → drift `p2b`. Then **P2B-SAFE**: every expansion must be segment-safe (§8.2.7), else → drift `p2b-safe`.
   - The rest starts with an expansion → drift `unclassified`.
10. Anything else → drift `unclassified`.

**Plain characters** are `[A-Za-z0-9_.@%+/-]`.

**Placing a path** under the tag `p1`, `p2` or `p3`. The path is first normalised with `normpath`, for every tag. The plain-character test of step 4 reads the text before that.
1. ESCAPE: it is `..`, starts with `../`, or is absolute → drift `escapes`;
2. a tracked file → edge;
3. a tracked directory, or `.` → no node;
4. the first segment is in `noncode_allowlist` and the literal text has plain characters only → no node;
5. DANGLING: anything else → drift `<tag>-unresolved` (`p1-unresolved`, `p2-unresolved`, `p3-unresolved`). So a reference to a deleted file is drift.

**Code strings.** In a simple command, the first of these forms decides which words are code strings. The code operand is the one that the shell or Python certainly runs.

| Family word | Code strings | Code operand |
|---|---|---|
| `eval` | every later argument | every later argument |
| `trap` | every later argument | the first argument after an optional `--` |
| a shell: the basename is `bash`, `sh`, `dash`, `zsh`, `ksh`, `su` or `runuser` | every argument after the first option word that matches `-[A-Za-z]*c[A-Za-z]*` | every argument up to and including the first that is neither an option word (it starts with a literal `-` or `+`) nor the value of one. An option word of letters with an `o` or `O` takes the next argument as its value (`-o pipefail`) |
| Python: the basename is `python`, `python3` or `python3.<n>` | every argument after the first option word that matches `-[A-Za-z]*c` | as for a shell |
| any word with an expansion (`"$PY" -c`) | every argument after the first option word that matches `-[A-Za-z]*c` | as for a shell |
| a shell, Python or a word with an expansion, with code glued to the option (`-c"$X"`: letters other than `m`, `W` and `X`, then `c`, then more text) | the option word and every later argument | the option word |
| `env` | the `-…S` or `--split-string` option word and every later argument | the option word and the next argument |

The family word may stand anywhere in the command. So no list of command prefixes is needed, and a wrong match only adds drift.

#### 8.2.5 Roots

A **root value** is a root form followed by nothing, or by literal text that starts with `/`. Its path is normalised. The root forms are:

| ID | Form | Path |
|---|---|---|
| ROOT-SD | `$(dirname "${BASH_SOURCE[0]}")` and `$(dirname "$0")`, in exactly this spelling | the file's directory |
| ROOT-SRCLIB | the `$0` form in a file of `libraries` | not a root |
| (wrapper) | `$(cd "<root value>" && pwd)`, with optional `-P` or `-L` after `pwd`, and optional `2>/dev/null` after the `cd` argument | that value |
| ROOT-RR | `$REPO_ROOT`, when its value is known (§8.2.6) and **every** assignment is `$(git rev-parse --show-toplevel)` (optional `2>/dev/null`), a pinned configuration form, or a root value whose path is `.` | `.` |
| ROOT-RR-CONF | the configuration form counts only when both the file and the raw assignment text match `repo_root_config_forms` | `.` |
| ROOT-DERIVED | any other `$NAME`, `SCRIPT_DIR` included, when its value is known and every assignment is a root value with the same path | that path |

A cycle, a conflict, an operated expansion (`${REPO_ROOT:-.}`) and an unassigned name are not roots.

#### 8.2.6 Known values (`VAL-PROV`)

**Assignments** are found in code, not in text mode:
- each word of a command that consists only of `NAME=value` words, after any of the unquoted reserved words `! if then elif else while until do {`;
- each `NAME=value` operand of `local`, `readonly`, `export` or `declare`, when every option word matches `-[rxg]+`.

They are file-scoped. Order, functions and subshells are ignored.

**A name is known** only if it has at least one assignment and none of the following holds.
- **(a) It is mentioned anywhere else.** In text mode, only `arith` bodies and `brace` bodies count, because the shell evaluates them there. A mention is:
  - a word whose leading literal text, up to the first `=`, `+=` or `[`, is exactly the name. What follows may hold an expansion. This covers `T+="$X"`, `T[0]="$X"`, `T=(…)`, `declare -i T="$X"`, and the prefix form `T="$X" cmd`. Without such an operator the whole word must be literal: `read T`, `for T in`, `unset T`;
  - an option word that is a dash, at least one letter, and then the name (`-vT`), and the word `{T}`;
  - an identifier in an `arith` body, in a subscript, or in an argument of `let`;
  - `${T=…}` and `${T:=…}`, and any identifier in a `brace` body that does not directly follow `$` or `${`;
  - an identifier in a code string (§8.2.4).

  One exemption: a bare `NAME` operand of `export` or `readonly`, in a command with no option word, is not a mention, because it does not change the value. `bin/hos-cron:199` needs this.
- **(b) The file has a whole-file disqualifier.** Then every name in the file is unknown. The builtin may stand anywhere in the simple command (`command eval "$c"`):
  - an unparsable region;
  - a nameref: an option with `n` on `declare`, `typeset` or `local`;
  - a name operand with an expansion on `declare`, `typeset`, `local`, `export`, `readonly`, `read`, `mapfile`, `readarray`, `getopts` (second operand), `printf -v` or `wait -p`. The argument of an option that takes a value is not a name operand: `-d -i -n -N -p -t -u` for `read`, and `-d -n -O -s -u -C -c` for `mapfile` and `readarray`. For `printf -v` and `wait -p`, only the value of that option is the name operand, attached or as the next word. For the first five, only an expansion in the name itself counts, before the first `=`, `+=` or `[`. `unset "$v"` is not in this list: it can only empty a name, and an empty name cannot point at another repository file. `bin/hos-cron:420` needs this. A literal `unset T` stays a mention under (a);
  - `eval` or `trap` with an argument that has an expansion, outside every `$(…)`. Inside one, it cannot change the file's own variables.
- **(c) It starts with `BASH_` or is in the constant `BASH_ASSIGNED`:** `_ REPLY OPTARG OPTIND OPTERR MAPFILE COPROC PIPESTATUS FUNCNAME LINENO RANDOM SRANDOM SECONDS EPOCHSECONDS EPOCHREALTIME PWD OLDPWD SHLVL HOSTNAME UID EUID PPID IFS HOME GROUPS HISTCMD`.

`Scan.bindings` lists every assignment and every mention under (a), with the line and the raw text of the word that holds it. It has one entry for each word and name. For each disqualifier under (b) it also has an entry with the name `*`. Its text is the command word, or the first token of an unparsable region. An option word such as `-rvW` gives an entry for each name that it ends in (`vW` and `W`).

#### 8.2.7 Segment-safe expansions

An expansion in a P2B suffix is segment-safe if it is one of these:
- a `var` or `special` named in `special_params`, when the file neither assigns nor mentions it, and has no whole-file disqualifier (§8.2.6 (b)). A disqualifier does not affect `$$`. These expand to digits or to nothing;
- a known `var` whose every assignment is fully literal and matches `[A-Za-z0-9_][A-Za-z0-9_.-]*`.

### 8.3 Python

#### 8.3.1 Parsing

The file is parsed with `ast.parse`. If that fails → one drift `unparsable` for the file, at the parser's error line if it gives a positive one, otherwise at line 1 (UNPARSE). Comments yield nothing. Docstrings yield nothing (DOCSKIP). A docstring is the first statement of a module, class or function, when it is a `str` constant.

#### 8.3.2 Modules

Every `import` at any depth is an occurrence, unless step 3 places it outside the repository. The first component `a` of an absolute name decides, in order:

1. **E-MOD-SIB.** `a.py` or the directory `a` is tracked in the importing file's own directory → resolve under that directory, rule `script-dir`. This comes first because a script's own directory is first on `sys.path`, so a sibling shadows even the standard library.
2. **E-MOD.** `a` is in `TOP` → resolve from the repository root, rule `module`.
3. `a` is in `sys.stdlib_module_names` or `target_third_party` → no occurrence.
4. **MOD-UNKNOWN** → drift `module-unknown`.

**Resolving** `a.b.c` under a base directory:
- a tracked `a/b/c/__init__.py` → a `pkg:` node (E-PKG);
- else a tracked `a/b/c.py` → a file node;
- else a tracked directory `a/b/c` → an absent `pkg:` node (E-PKG);
- else → drift `module-unresolved`.

Each package above the target adds an `anc:` node, present or absent (E-ANC).

**`from M import n`** resolves M. If M is a package, each `n` that resolves as a submodule adds its node. Any other `n` must occur as a word in M's tracked `__init__.py`, or that file must contain `import *`. Otherwise, and for `from M import *` on a package, → drift `module-unresolved`.

**E-REL.** A relative import resolves, with rule `relative`, only in a file below `scripts/` whose directory has a tracked `__init__.py`. Each dot after the first goes up one directory. An import that reaches or passes the repository root, and any other relative import → drift `relative`.

**Module names in strings.**
- **T5** fires on a whitespace-delimited word of a non-docstring constant when neither T1 nor T1-TOP fires on that word and the word has the T4 pattern followed by a letter, `_`, `%` or `{`. It also fires on a last word that ends in the T4 pattern, when the constant is concatenated or formatted as in §8.3.3. **E-MOD-IMPORTLIB:** when the constant is wholly a dotted name below `scripts`, `bin`, `bootstrap` or `tests`, it resolves if it is the first argument of a call named `import_module` or `__import__` (steps 1 to 4 above), or the list or tuple element directly after `"-m"` (as in §8.2.4 step 5). Every other T5 word → drift `module-token`.
- A call named `import_module` or `__import__` whose first argument is another constant name goes through steps 1 to 4. With a non-constant first argument → drift `module-token`.

#### 8.3.3 Paths

**Constants.** T1 (and T1-TOP) fires on each whitespace-delimited word of a non-docstring `str` or `bytes` constant. If the constant is an operand of `+` or `%`, or the receiver of `.format`, `.format_map` or `.join` → drift `nonliteral`. A word that is exactly `/dev/null` → no node (`dev-null`). Otherwise one leading `NAME=` or `--option=` is removed, and the word is decided as in §8.2.4 step 8 (P1). If none of T1, T1-TOP and T5 fires and the whole constant meets T6 → drift `bare-name`, with the constant's value as `text`. A literal inside a path expression that gave an occurrence is already decided.

**f-strings.** The literal pieces of an f-string are not constants. One drift `nonliteral` if a literal piece has a T1 or T1-TOP text, a T4 text, or ends in `scripts.`, `bin.`, `bootstrap.` or `tests.`. Otherwise drift `p3-nonliteral` if a tainted value is directly followed by `/`. Otherwise drift `bare-name` if the text, with each value read as an expansion, ends in `/<name>` for a name that T6 knows.

**Path expressions.** A path expression is the largest chain of these forms, and it gives at most one occurrence:
- a constructor `Path`, `PurePath`, `PosixPath` or `PurePosixPath`, bare or on `pathlib`;
- `.resolve()`, `.parent`, `.parents[…]`, and a `str(…)` wrapper;
- `os.path.abspath`, `os.path.realpath`, `os.path.dirname`;
- a join: `/`, `.joinpath(…)`, a call named `join` in any spelling, or a constructor with two or more arguments whose first is not a literal (`Path(ROOT, "x.py")`). The receiver of `join` must not be a string constant.

| ID | Fires on a path expression that |
|---|---|
| T3-FILE | reaches `__file__`. It also fires on `__file__` anywhere else, and on any attribute `.__file__`. An attribute such as `mod.__file__` does not count as reaching `__file__` |
| T3-ANCHOR | has a join whose base is `__file__`, a root name or a tainted value. It also fires on every `tainted + …`, and on `.glob`, `.rglob`, `.iterdir`, `.with_name`, `.with_suffix` or `.with_stem` of a tainted value, unless that value is itself a path expression that reaches `__file__` and has no join. In `Path(__file__).parent.glob(…)` the anchor is the one drift, `file-unconsumed`. After a join, the call or the `+` is drift `p3-nonliteral`, and the joined path keeps its own outcome (PY-75) |
| T3 | has a join with a base or segment that is a `str` constant and is in `D` or contains `<d>/` |
| T3-CTOR | has a constructor with such a literal argument |

**Anchors (P3-ANCHOR).** An anchor is exactly one of these forms:
- a constructor applied to `__file__`, then optionally `.resolve()`, then any number of `.parent` and `.parents[<integer>]`. The integer is a literal, 0 or more, and not a bool. Any other index is not an anchor;
- `os.path.abspath(__file__)` or `os.path.realpath(__file__)`, and `os.path.dirname(…)` around either, around `__file__`, or around another such `dirname`. Only the literal chains `os.path.<name>` on the name `os` count. `posixpath`, aliases and imported names stay drift.

A **root name** is a module-level name that the whole file binds exactly once, to an anchor. Imports, parameters, `del`, `except … as`, `global` and `match` captures count as bindings. It may stand for the anchor as the base of a join, and only there: `ROOT.parent / "x"` is drift.

**Tainted** values are an over-estimate of "may hold a path to this repository":
- `__file__`, and every name or attribute that is ever bound to a tainted value, or to a literal that names a tracked directory. Parameter defaults and function return values count as bindings. The set is a fixpoint over the file;
- `.parent`, `.parents[…]`, the methods `.resolve`, `.absolute`, `.expanduser`, `.joinpath`, `.with_name`, `.with_suffix` and `.with_stem`, path constructors, `str`, `os.fspath`, the `os.path` functions `abspath`, `realpath`, `dirname`, `join` and `normpath`, `/`, `+`, conditional expressions and `or`/`and` of a tainted value.

**Deciding a path expression**, in order:
1. An anchor or root name, then one or more joins whose segments are all literal, and nothing after them → place the normalised path, tag `p3`. An absolute segment → drift `escapes`. `str(…)` may surround the anchor, the root name or any join. A `.parent`, `.parents[…]`, `.resolve()` or `dirname` after a join is not this form.
2. An anchor with no join → no node (`p3`). But → drift `file-unconsumed` when it is wrapped in `str(…)`, or when the expression is the base of another attribute, an operand of a binary operator, an f-string value, or an argument of `.format`.
3. A constructor whose arguments and joined segments are all literal, with nothing but `str(…)` after them → P1 on the joined path.
4. A base that is not literal, not tainted and does not reach `__file__`, joined to exactly one literal segment that P1 makes an edge, with nothing but `str(…)` after the join → that edge.
5. Otherwise → drift: `file-unconsumed` if it reaches `__file__`, `p3-nonliteral` if its base is tainted, `unanchored` in every other case.

A path expression that no trigger fires on gives no occurrence. So a root name used with no join, such as `str(ROOT)`, gives nothing: its binding is already an occurrence.

The non-literal parts of the expression are then visited on their own. T3-FILE outside a path expression → drift `file-unconsumed`. T3-ANCHOR outside one → drift `p3-nonliteral`.

### 8.4 Prose

`scan_prose` reads agent files and cron prompts. Only S2c calls it on real files. It sees only `bootstrap/`, `scripts/` and `bin/` tokens. An unterminated project region, and a token it cannot classify, is drift.

- **Stage 0 (PROSE-S0), `strip_project`.** It blanks the lines from `<!-- HOS:PROJECT:START -->` to `<!-- HOS:PROJECT:END -->`, both included, and keeps the line count. Each marker must be alone on its line and appear exactly once, in that order, or both must be absent. Any other use of `HOS:PROJECT:` → one drift `project-region` at the first marker, and the text is scanned unstripped.
- **Stage 1 (PROSE-S1), capture.** The pattern is ``(?<![\w./$-])(?:\./)?((?:bootstrap|scripts|bin)/[^\s`'"()\[\]>,;:|—–?!]*)``. PROSE-RR also captures a token directly after `$REPO_ROOT/` or `${REPO_ROOT}/`.
- **Stage 2, normalise.** (a) Strip trailing dots. (b) PROSE-S2B: if the token ends in one or more `*` after a character that is neither `*` nor `/`, strip the stars and then trailing dots. If the character before the whole match, a root prefix included, is `*`, this was emphasis, and the stripped token goes to stage 3. Otherwise → drift if stage 3 would keep the stripped token, and discard if not.
- **Stage 3 (PROSE-S3), classify**, in order:
  1. the token ends in `/`, or contains `*`, `<`, `{`, `}`, `…` or `$` → discard;
  2. it does not match `(bootstrap|scripts|bin)/[A-Za-z0-9_./-]*[A-Za-z0-9_]` → drift;
  3. a tracked directory → discard;
  4. the last segment has a dot after its first character → keep;
  5. it starts with `bin/` → keep;
  6. otherwise → drift.

A kept token is an edge with rule `prose`. Its file node may be absent (`?`), and S2c must fail on an absent one. Drift has the rule `prose`.

### 8.5 `dynamic:` entries

S2b creates `scripts/framework/install_refs_dynamic.txt`. Blank lines and lines that start with `#` are ignored. Every other line has five TAB-separated fields:

| Kind | Fields 2 to 5 |
|---|---|
| `occ` | file; `<ordinal>/<count>`; JSON string of the exact occurrence text; `expands-to=<p1>,<p2>,…` or `not-code=<reason>` |
| `var` | file; `NAME`; JSON list of the exact binding texts; `not-code=<reason>` |

`scans` maps each scanned file to its `Scan`. The checks run in this order, and each failure is one drift at the entry's line. A failed entry clears nothing.

1. `dyn-shape`: a malformed field; a file that is not in `scans`; a `var` entry on a `.py` file; an ordinal or count that is not a positive decimal integer; an empty reason; an `expands-to` path that is not a tracked file; or a repeat of an earlier entry's key (kind, file, and the text with its ordinal, or the name).
2. **DYN-COUNT** `dyn-count`, for `occ`: the number of drift occurrences with that text in the file is not exactly `<count>`, or the ordinal is above it. The count and the ordinal refer to the drift occurrences as scanned, before any entry is applied. Occurrences with rule `unparsable` are not counted, so no entry can clear them. A new occurrence of the same text therefore breaks the entry.
3. **DYN-VAR** `dyn-var`, for `var`: `bindings` has an entry named `*`, or the sorted texts of NAME in `bindings` differ from the sorted list.
4. **DYN-STALE** `dyn-stale`: the entry clears no occurrence.

All `occ` entries are applied before any `var` entry. An `occ` entry turns its occurrence into an edge to the `expands-to` files, or into no node. A `var` entry turns every remaining occurrence whose `var` field is NAME into no node. Both set the rule `dynamic`.

The `var` field is set only on an `unclassified` drift whose candidate **starts** with the plain expansion of one name, directly followed by literal text that starts with `/`, with no other expansion, plain characters only, and no `.` or `..` segment.

### 8.6 `withheld:` lines

S2b adds these comment lines to `framework_consumer_files.txt`:
- `# withheld: <path> — <reason>`, where the path has no `*` and is a tracked file;
- `# withheld: <glob> (n=<N>; sha256=<64 hex digits>) — <reason>`.

The caller passes `_ir_exec.glob_to_regex`. The matches are the sorted tracked files that the glob matches. The digest is the SHA-256 of the matches joined by newlines, with one newline at the end, encoded as UTF-8 with `surrogateescape`.
- **WH-OPEN** `withheld-shape`: a comment line that begins with `withheld` and has neither form. That includes a glob with no pin, a count with no digest, a malformed digest, and an empty reason.
- **WH-SET** `withheld-set`: the path is not tracked, the count or digest differs, or the glob matches nothing, whatever the pin says (`n=0` is a well-formed pin). `detail` then gives `n`, the digest and the full list of matches, so a human sees which file came or went.

### 8.8 Detection-rule IDs (51)

Each ID has one line in `_ir_core.py`: `_RULES["<ID>"] = True  # IR-RULE: <ID>`. The module also has `IR_MUTANT = None  # IR-SENTINEL-HOOK`.

- **Triggers:** T1, T1-TOP, T2, T3, T3-FILE, T3-ANCHOR, T3-CTOR, T4, T5, T6
- **Shell words and paths:** DEVNULL, OPAQUE, STR-CODE, GLOB, WHOLEWORD, P1, P2, P2B, P2B-SAFE, ESCAPE, DANGLING, VAL-PROV
- **Roots:** ROOT-SD, ROOT-RR, ROOT-RR-CONF, ROOT-DERIVED, ROOT-SRCLIB
- **Modules:** E-MOD, E-MOD-SIB, MOD-UNKNOWN, E-MOD-M, E-MOD-IMPORTLIB, E-REL, E-PKG, E-ANC
- **Python paths:** P3-ANCHOR
- **Source regions:** HEREDOC, MLSTRING, TRAILCOMMENT, UNPARSE, DOCSKIP
- **Exceptions:** DYN-COUNT, DYN-VAR, DYN-STALE, WH-SET, WH-OPEN
- **Prose:** PROSE-S0, PROSE-S1, PROSE-RR, PROSE-S2B, PROSE-S3

**When an ID is off**, the code behaves as if the rule did not exist, and the occurrence carries on through the documented order:
- a trigger does not fire;
- a positive, resolving or root rule does not match, and the next step decides;
- a refusing rule (ESCAPE, GLOB, WHOLEWORD, DANGLING, P2B-SAFE, OPAQUE, STR-CODE, MOD-UNKNOWN, ROOT-RR-CONF, ROOT-SRCLIB, VAL-PROV, the DYN and WH rules, PROSE-S0, PROSE-S2B, PROSE-S3) does not refuse;
- HEREDOC, TRAILCOMMENT and UNPARSE produce nothing for their region. MLSTRING skips `#` lines inside quoted strings. DOCSKIP scans docstrings.

Seven cases need a fixed meaning. GLOB off reads `glob` and `brace_alt` text as literal. WHOLEWORD off takes the path from the first `<d>/` text in the word. DANGLING off gives an edge to the absent file. ROOT-RR-CONF off accepts the form in any file. VAL-PROV off treats every name with an assignment as known. P2B off refuses the no-node outcome (drift `p2b`). PROSE-S0 off strips from the first marker to the end of the file when the markers are wrong, and reports nothing.

## 10. Fixture catalogue

### 10.1 Format

New top-level tables in `catalogue.toml`:
- `[fixture_tree]`: path → content, the tree FT below;
- `[fixture_preambles]`: name → line;
- `[fixture_policy]`: the §5.2 extractor keys with the same values in the shape that `parse_policy` returns (lists of words, and `[file, text]` pairs for `repo_root_config_forms`), except `target_third_party = ["yaml"]`. A row may not override it.

A `[[case]]` row in the new groups `shell`, `python`, `prose`, `dynamic` and `withheld` has `id`, `group`, `host`, `preamble`, `snippet`, `expect` and `seed`, except that a `withheld` row has no `host`, `preamble` or `snippet`. Optional keys are `extra_files` and `removed_files` (changes to FT), `dynamic` (the text of the entry file) and `lines` (the `withheld:` lines). The host file holds the preamble lines, then the snippet, then a newline.

`expect` lists **every** occurrence in order, each as `{line, text, outcome, rule, nodes}`. An empty list means that nothing is reported. The test compares the whole list, so a dropped or added occurrence fails. In the `dynamic` group the entry failures come first, then the host's occurrences after clearing.

`_ir_core.run_case` builds the tree through `tree_factory` (`AnchorTree.from_entries`), computes the library set over the shell files of the **built** tree (FT with the row's changes and host; a `withheld` row has no host, and `run_case` writes none), runs the group's entry point and returns that form. `test_catalogue` and the mutation seeds both call it, so there is one definition of a row's result. A shell file is a `.sh` file, or a file below `bin/` with no dot in its name. The `fixture` argument is a mapping with the keys `tree`, `preambles` and `policy`, which hold the three tables. `run_case` passes its `policy` to the entry point.

**FT.** Empty files unless stated:
- `bin/`: `hos-cron`, `hos-suspend`, `x`, `lib/pymod_runner.py`
- `bootstrap/`: `x.sh` (content: `source "$(dirname "$0")/lib/lib.sh"`), `y.sh`, `pr_review.sh`, `lib/agent_model.py`, `lib/lib.sh`, `lib/x.sh`
- `scripts/`: `__init__.py`, `a.py`, `x.py`, `x.sh`, `z.py`
- `scripts/framework/`: `foo.sh`, `x.sh`, `data.env`, `gates/g.sh`
- `scripts/oversight/`: `x.py`, `gates/a.sh`, `lib/y.py`, `validators/x.py`, `validators/regions.py`
- `scripts/automation/`: `__init__.py`, `lib/__init__.py`, `lib/github.py`, `lib/cycle_log.py`
- `scripts/pkg/`: `__init__.py`, `m.py`, `mod.py`, `x.py`
- `contract/OVERSIGHT-CONTRACT.md`, `templates/T.md`, `.claude/agents/a.md`, `.github/workflows/w.yml`, `tests/x.py`

So `bootstrap/lib/lib.sh` is a sourced library, and `scripts/oversight/` has no `__init__.py`.

**Preambles:**
- `SD`: `SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"`
- `RR`: `REPO_ROOT="$(git rev-parse --show-toplevel)"`
- `HC`: `_HOS_CRON_DIR="$(dirname "${BASH_SOURCE[0]}")"`

**Reading the tables.** `⏎` is a newline in the snippet, `·` is a TAB and `␀` is a NUL (`\u0000` in the TOML). Outcomes are separated by `;`, in order. `drift` and `no node` carry the rule in brackets, and so does an edge before its nodes. `nothing` is an empty `expect`. The coder writes `line` and `text` from the snippet. The seed column names the source of a mandatory row: `§11.2` and `§11.7` are ADR sections, `r1` to `r8` are the review rounds in `d7249ccff`, and an empty cell is a row of this design.

### 10.2 Shell rows

The host is `scripts/framework/h.sh` unless the row names another.

| id | host, preamble | snippet | outcome | seed |
|---|---|---|---|---|
| SH-01 | RR | `$REPO_ROOT/a/../$SCRIPT` | drift (p2b) | §11.2 |
| SH-02 | RR | `${REPO_ROOT}/a/../$SCRIPT` | drift (p2b) | §11.2 |
| SH-03 | RR | `$REPO_ROOT/./$SCRIPT` | drift (p2b) | §11.2 |
| SH-04 | RR | `$REPO_ROOT/.claudetmp/$ID/x` | drift (p2b-safe) | §11.2 |
| SH-04b | RR | `ID=run1 ⏎ $REPO_ROOT/.claudetmp/$ID/x` | no node (p2b) | §11.2 |
| SH-05 | RR | `$REPO_ROOT/.claude/agents/$NAME.md` | drift (p2b) | §11.2 |
| SH-06 | RR | `$REPO_ROOT/templates/$X` | drift (p2b) | §11.2 |
| SH-07 | RR | `$REPO_ROOT/contract/OVERSIGHT-CONTRACT.md` | edge (p2) `contract/OVERSIGHT-CONTRACT.md` | §11.2 |
| SH-09 | RR | `ID="a/../../bin" ⏎ $REPO_ROOT/.claudetmp/$ID/x` | drift (p2b-safe) |  |
| SH-09b | RR | `ID="$(date +%s)" ⏎ $REPO_ROOT/.claudetmp/$ID/x` | drift (p2b-safe) |  |
| SH-09c | RR | `$REPO_ROOT/.claudetmp/$$/x` | no node (p2b) |  |
| SH-10 | RR | `python3 -I "$REPO_ROOT/bootstrap/lib/agent_model.py" resolve` | edge (p2) `bootstrap/lib/agent_model.py` | §11.7 |
| SH-11 | RR | `"${REPO_ROOT}/bootstrap/lib/agent_model.py"` | edge (p2) `bootstrap/lib/agent_model.py` | §11.7 |
| SH-12 | RR | `cd "$REPO_ROOT"` | nothing | §11.7 |
| SH-12b | RR | `ls "$REPO_ROOT/"` | no node (p2) |  |
| SH-13 | RR | `${REPO_ROOT:-.}/x` | drift (unclassified) | §11.7 |
| SH-14 |  | `$REPO_ROOT/x` | drift (unclassified) | §11.7 |
| SH-14b | `bin/hos-cron` | `REPO_ROOT="$(_conf_val ${ROLE}_root)" ⏎ "$REPO_ROOT/bootstrap/lib/agent_model.py"` | edge (p2) `bootstrap/lib/agent_model.py` | §11.7 |
| SH-14c | `bin/other` | `REPO_ROOT="$(_conf_val ${ROLE}_root)" ⏎ "$REPO_ROOT/bootstrap/lib/agent_model.py"` | drift (unclassified) | §11.7 |
| SH-14d | SD | `REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)" ⏎ $REPO_ROOT/bin/hos-cron` | no node (p2); edge (p2) `bin/hos-cron` | §11.7 |
| SH-14e | SD | `REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)" ⏎ $REPO_ROOT/bin/hos-cron` | no node (p2); drift (unclassified) | §11.7 |
| SH-15 | RR | `$REPO_ROOT/scripts/a.py ${REPO_ROOT}/scripts/a.py` | edge (p2) `scripts/a.py` ×2 | r5 |
| SH-16 | RR | `$REPO_ROOT/.claudetmp/x` | no node (p2) | r5 |
| SH-17 | RR | `$REPO_ROOT/$x` | drift (p2b) | r5 |
| SH-18 | RR | `$REPO_ROOT/bootstrap/${ROLE}.md` | drift (p2b) | r5 |
| SH-19 | RR | `$ROOT/bin/x` | drift (unclassified) | r5 |
| SH-20 | SD | `$SCRIPT_DIR/x.sh` | edge (p2) `scripts/framework/x.sh` | r6 |
| SH-21 | SD | `${SCRIPT_DIR}/x.sh` | edge (p2) `scripts/framework/x.sh` | r6 |
| SH-22 | SD | `${SCRIPT_DIR}/data.env` | edge (p2) `scripts/framework/data.env` | r6 |
| SH-23 | `bin/h`, HC | `$_HOS_CRON_DIR/hos-suspend` | edge (p2) `bin/hos-suspend` | r6 |
| SH-24 | `bin/h`, HC | `${_HOS_CRON_DIR}/hos-suspend` | edge (p2) `bin/hos-suspend` | r6 |
| SH-25 | `bootstrap/h.sh` | `$(dirname "$0")/lib/../y.sh` | edge (p2) `bootstrap/y.sh` | r6 |
| SH-26 | SD | `GATES_DIR="$SCRIPT_DIR/gates" ⏎ $GATES_DIR/g.sh` | no node (p2); edge (p2) `scripts/framework/gates/g.sh` | r6 |
| SH-27 | `bin/h`, HC | `$_HOS_CRON_DIR/..` | no node (p2) | r6 |
| SH-28 | `bootstrap/h.sh` | `$(dirname "$0")/../contract/x.md` | drift (p2-unresolved) | r6 |
| SH-28b | `bootstrap/h.sh` | `$(dirname "$0")/../contract/OVERSIGHT-CONTRACT.md` | edge (p2) `contract/OVERSIGHT-CONTRACT.md` |  |
| SH-29 | SD | `$SCRIPT_DIR/../../../x` | drift (escapes) | r6 |
| SH-30 |  | `SCRIPT_DIR="$HOME" ⏎ $SCRIPT_DIR/x` | drift (unclassified) | r6 |
| SH-31 |  | `$HOME/x ${TMPDIR}/x repos/$REPO_SLUG/pulls` | drift (unclassified) ×3 | r6 |
| SH-32 | SD | `A="$B/x" ⏎ B="$A/y" ⏎ $A/z` | drift (unclassified) ×3 | r6 |
| SH-34a | `bin/h`, HC | `"$(cd "$_HOS_CRON_DIR" && pwd -P)/lib/pymod_runner.py"` | edge (p2) `bin/lib/pymod_runner.py` | r7 |
| SH-34b | `bin/h`, HC | `"$(cd "$_HOS_CRON_DIR" && pwd)/lib/pymod_runner.py"` | edge (p2) `bin/lib/pymod_runner.py` | r7 |
| SH-34c | `bin/h`, HC | `"$(cd "$_HOS_CRON_DIR" && pwd -L)/lib/pymod_runner.py"` | edge (p2) `bin/lib/pymod_runner.py` | r7 |
| SH-34d | `bin/h`, HC | `"$(cd "$_HOS_CRON_DIR" 2>/dev/null && pwd)/lib/pymod_runner.py"` | edge (p2) `bin/lib/pymod_runner.py` | r7 |
| SH-35 | `bootstrap/lib/lib.sh` | `$(dirname "${BASH_SOURCE[0]}")/x.sh` | edge (p2) `bootstrap/lib/x.sh` | r7 |
| SH-36 | SD | `X="$SCRIPT_DIR" ⏎ $X/x.sh` | edge (p2) `scripts/framework/x.sh` | r7 |
| SH-38 |  | `  # see $FOO/bin/x` | nothing | r7 |
| SH-39 | `bin/h`, HC | `$_HOS_CRON_DIR/../$SCRIPT` | drift (p2b) | r7 |
| SH-40 | `bin/h`, HC | `$_HOS_CRON_DIR/hos-cron$SUFFIX` | drift (p2b) | r7 |
| SH-41 | RR | `$REPO_ROOT/.claudetmp/$ID/../../bin/x` | drift (p2b) | r7 |
| SH-42 | RR | `$REPO_ROOT/bootstrap/${ROLE}-cron-prompt.md` | drift (p2b) | r7 |
| SH-43 | RR SD | `${REPO_ROOT:-.}/scripts/x.py ${SCRIPT_DIR%/}/lib/y.sh` | drift (unclassified) ×2 | r7 |
| SH-44 |  | `$SCRIPT_DIR/x.sh $_HOS_CRON_DIR/x $REPO_ROOT/scripts/x.py` | drift (unclassified) ×3 | r7 |
| SH-45 | SD | `$SCRIPT_DIR/*.sh $SCRIPT_DIR/{a,b}.sh` | drift (glob) ×2 | r7 |
| SH-46 |  | `bash scripts/oversight/gates/*.sh` | drift (glob) | r7 |
| SH-47 | `bootstrap/lib/lib.sh` | `$(dirname "$0")/x.sh` | drift (unclassified) | r7 |
| SH-48 |  | `../bin/x tests/framework/scripts/x.sh` | drift (partial-word); drift (p1-unresolved) | r7 |
| SH-49 |  | `cd "$X" && ./lib/x.sh ⏎ $(cd "$(git rev-parse --show-toplevel)" && pwd)/bin/x` | drift (partial-word); drift (unclassified) | r7 |
| SH-50 |  | `cmd # $FOO/bin/x` | drift (unclassified) | r7 |
| SH-51 | SD | `"$SCRIPT_DIR/x.sh` | drift (unparsable) | r7 |
| SH-52 | SD | `"$SCRIPT_DIR"/x.sh "${SCRIPT_DIR}"/x.sh` | edge (p2) `scripts/framework/x.sh` ×2 | r8 |
| SH-53 |  | `CMD=scripts/x.sh ⏎ run --file=bin/x` | edge (p1) `scripts/x.sh`; edge (p1) `bin/x` | r8 |
| SH-54 |  | `echo "unterminated` | drift (unparsable) | r8 |
| SH-55 | RR | `"$REPO_ROOT"/requirements*.txt` | drift (glob) | r8 |
| SH-56 | `bin/h`, HC RR | `$_HOS_CRON_DIR/../../$SCRIPT $REPO_ROOT/boot$REST/x.sh $REPO_ROOT/{scripts,bin}/x.sh` | drift (p2b) ×2; drift (glob) | r8 |
| SH-57 |  | `x/bin/y pre-scripts/x.sh` | drift (partial-word) ×2 | r8 |
| SH-58 |  | `cat <<EOF ⏎ # $FOO/bin/x ⏎ EOF` | drift (unclassified) | r8 |
| SH-58b |  | `echo " ⏎ # $FOO/bin/x ⏎ "` | drift (unclassified) | r8 |
| SH-59 |  | `echo "$( ⏎ $FOO/bin/x` | drift (unparsable) | r8 |
| SH-61 | `bin/h` | `"${_HOS_PYMOD[@]}" scripts.automation.lib.cycle_log ev` | edge (module) `anc:scripts/__init__.py`, `anc:scripts/automation/__init__.py`, `anc:scripts/automation/lib/__init__.py`, `scripts/automation/lib/cycle_log.py` |  |
| SH-62 |  | `python3 -I -m scripts.x` | edge (module) `anc:scripts/__init__.py`, `scripts/x.py` |  |
| SH-63 |  | `echo scripts.x` | drift (module-token) |  |
| SH-64 |  | `python3 - <<'EOF' ⏎ import scripts.x ⏎ EOF` | drift (module-token) |  |
| SH-65 |  | `$'scripts/x.sh'` | drift (unclassified) |  |
| SH-66 |  | `echo $(( 1 + $(ls bin/) ))` | drift (opaque-body) |  |
| SH-67a | SD | `local A="$SCRIPT_DIR" ⏎ $A/x.sh` | edge (p2) `scripts/framework/x.sh` |  |
| SH-67b | SD | `readonly A="$SCRIPT_DIR" ⏎ $A/x.sh` | edge (p2) `scripts/framework/x.sh` |  |
| SH-67c | SD | `export A="$SCRIPT_DIR" ⏎ $A/x.sh` | edge (p2) `scripts/framework/x.sh` |  |
| SH-67d | SD | `declare -r A="$SCRIPT_DIR" ⏎ $A/x.sh` | edge (p2) `scripts/framework/x.sh` |  |
| SH-67e | SD | `A="$SCRIPT_DIR" ⏎ $A/x.sh` | edge (p2) `scripts/framework/x.sh` |  |
| SH-68 | SD | `A="$SCRIPT_DIR" ⏎ read A ⏎ $A/x.sh` | drift (unclassified) |  |
| SH-68b | SD | `A="$SCRIPT_DIR" ⏎ for A in x; do $A/x.sh; done` | drift (unclassified) |  |
| SH-69 | SD | `cat <<EOF ⏎ $SCRIPT_DIR/x.sh ⏎ EOF` | edge (p2) `scripts/framework/x.sh` |  |
| SH-70 | SD | `$SCRIPT_DIR/missing.sh` | drift (p2-unresolved) |  |
| SH-71 |  | `bin/missing` | drift (p1-unresolved) |  |
| SH-72 |  | `cat bin/lib` | no node (p1) |  |
| SH-73 |  | `cat contract/OVERSIGHT-CONTRACT.md` | edge (p1) `contract/OVERSIGHT-CONTRACT.md` |  |
| SH-74 |  | `cp templates/T.md "$T"` | edge (p1) `templates/T.md` |  |
| SH-75 |  | `CFG=.claude/agents/a.md ⏎ run --wf=.github/workflows/w.yml` | edge (p1) `.claude/agents/a.md`; edge (p1) `.github/workflows/w.yml` |  |
| SH-76 |  | `python3 -I tests/x.py` | edge (p1) `tests/x.py` |  |
| SH-77 |  | `cat contract/missing.md ⏎ ls templates/` | drift (p1-unresolved); no node (p1) |  |
| SH-78 |  | `x/contract/OVERSIGHT-CONTRACT.md ../templates/T.md` | drift (partial-word) ×2 |  |
| SH-79 | SD | `cat {scripts,bin}/x.sh $SCRIPT_DIR*/x.sh` | drift (glob) ×2 |  |
| SH-80 | SD | `bash -c '"$SCRIPT_DIR/x.sh"'` | drift (string-code) |  |
| SH-80b |  | `trap 'rm -rf "$TMPD/x"' EXIT ⏎ eval 'scripts/x.sh --a' ⏎ env -S 'bash scripts/x.sh' ⏎ python3 -c 'import scripts.x' ⏎ "$PY" -c 'open("$H/x")'` | drift (string-code) ×5 |  |
| SH-80c |  | `bash -c "cd '$D'/x"` | drift (string-code) |  |
| SH-80d |  | `bash -c scripts/x.sh ⏎ bash -c 'echo "$X" 2>/dev/null'` | edge (p1) `scripts/x.sh` |  |
| SH-81 | RR | `L="${HOS_SCRIPTS_REVIEW_LEDGER:-$REPO_ROOT/scripts/x.sh}"` | drift (opaque-body) |  |
| SH-81b |  | `echo $(( $N/2 )) ${X##*/}` | drift (opaque-body) |  |
| SH-82 | RR | `T="$REPO_ROOT/scripts" ⏎ getopts ab T ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82b | RR | `T="$REPO_ROOT/scripts" ⏎ printf -vT x ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82c | RR | `T="$REPO_ROOT/scripts" ⏎ exec {T}>f ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82d | RR | `T="$REPO_ROOT/scripts" ⏎ (( T = 1 )) ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82e | RR | `T="$REPO_ROOT/scripts" ⏎ : "${T:=x}" ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82f | RR | `T="$REPO_ROOT/scripts" ⏎ T=(y) ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82g | RR | `T="$REPO_ROOT/scripts" ⏎ A[T=1]=y ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82h | RR | `T="$REPO_ROOT/scripts" ⏎ T=x cmd ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82i | RR | `T="$REPO_ROOT/scripts" ⏎ A=(T=x) ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82j | RR | `T="$REPO_ROOT/scripts" ⏎ declare -i T=1 ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82k | RR | `T="$REPO_ROOT/scripts" ⏎ eval 'cd /; T=x' ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-83 | RR | `T="$REPO_ROOT/scripts" ⏎ printf -v "$n" x ⏎ "$T/x.sh"` | drift (unclassified) ×2 |  |
| SH-83b | RR | `T="$REPO_ROOT/scripts" ⏎ declare -n r=T ⏎ "$T/x.sh"` | drift (unclassified) ×2 |  |
| SH-83c | RR | `T="$REPO_ROOT/scripts" ⏎ eval "$c" ⏎ "$T/x.sh"` | drift (unclassified); drift (string-code); drift (unclassified) |  |
| SH-83d | RR | `T="$REPO_ROOT/scripts" ⏎ V="$(eval "$c")" ⏎ "$T/x.sh"` | no node (p2); drift (string-code); edge (p2) `scripts/x.sh` |  |
| SH-83e | RR | `T="$REPO_ROOT/scripts" ⏎ read -r -p "$q" V ⏎ "$T/x.sh"` | no node (p2); edge (p2) `scripts/x.sh` |  |
| SH-84 | RR | `export REPO_ROOT ⏎ $REPO_ROOT/scripts/x.sh` | edge (p2) `scripts/x.sh` |  |
| SH-84b | RR | `declare REPO_ROOT ⏎ $REPO_ROOT/scripts/x.sh` | drift (unclassified) |  |
| SH-84c | RR | `export -n REPO_ROOT ⏎ $REPO_ROOT/scripts/x.sh` | drift (unclassified) |  |
| SH-85 | RR | `$REPO_ROOT/.claudetmp/$RANDOM/x` | no node (p2b) |  |
| SH-85b | RR | `unset RANDOM ⏎ $REPO_ROOT/.claudetmp/$RANDOM/x` | drift (p2b-safe) |  |
| SH-86 | SD | `$SCRIPT_DIR/audit/$$` | drift (p2b) |  |
| SH-86b | RR | `"$REPO_ROOT/.claudetmp/a scripts/x.sh"` | drift (p2-unresolved) |  |
| SH-86c | SD | `$SCRIPT_DIR.bak/gates/g.sh` | drift (unclassified) |  |
| SH-87 | SD | `cat <<EOF ⏎ source '$SCRIPT_DIR/x.sh' ⏎ EOF` | edge (p2) `scripts/framework/x.sh` |  |
| SH-87b | SD | `cat <<'EOF' ⏎ $SCRIPT_DIR/x.sh ⏎ EOF` | drift (bare-name) |  |
| SH-88 |  | `cmd # don't ⏎ bash scripts/x.sh` | edge (p1) `scripts/x.sh` |  |
| SH-89 |  | `python3 -mscripts.x ⏎ python3 -m scripts.pkg` | drift (module-token); drift (module-unresolved) |  |
| SH-89b |  | `python3 -m scripts.pkg` + `scripts/pkg/__main__.py` | edge (module) `anc:scripts/__init__.py`, `pkg:scripts/pkg/__init__.py`, `scripts/pkg/__main__.py` |  |
| SH-90 | `scripts/framework/x.sh` | `$(dirname "$0")/foo.sh` + `scripts/framework/u.sh` (`L="$(dirname "$0")/x.sh" ⏎ source "$L"`) | drift (unclassified) |  |
| SH-91 |  | `V="$(case $1 in a) cat bin/x;; esac)"` | edge (p1) `bin/x` |  |
| SH-92 | RR | `if true; then T="$REPO_ROOT/scripts"; fi ⏎ "$T/x.sh"` | no node (p2); edge (p2) `scripts/x.sh` |  |
| SH-93 | RR | `T="$REPO_ROOT/scripts" ⏎ T="$REPO_ROOT/bin" ⏎ "$T/x.sh"` | no node (p2) ×2; drift (unclassified) |  |
| SH-82l | RR | `T="$REPO_ROOT/scripts" ⏎ T+=x ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82m | RR | `T="$REPO_ROOT/scripts" ⏎ T[0]=y ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-82n | RR | `T="$REPO_ROOT/scripts" ⏎ cat <<EOF ⏎ ${T:=x} ⏎ EOF ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-84d | RR | `readonly REPO_ROOT ⏎ $REPO_ROOT/scripts/x.sh` | edge (p2) `scripts/x.sh` |  |
| SH-98 |  | `$(dirname $0)/x.sh` | drift (unclassified) |  |
| SH-94 |  | `` diff <(cat bin/x) y ⏎ V=`cat bin/x` `` | edge (p1) `bin/x` ×2 |  |
| SH-95 |  | `REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" ⏎ $REPO_ROOT/bin/x` | edge (p2) `bin/x` |  |
| SH-96 |  | `./bin/x` | edge (p1) `bin/x` |  |
| SH-97 |  | `cat audit/log/new.json` + `audit/keep` | no node (p1) |  |
| SH-83f | RR | `T="$REPO_ROOT/scripts" ⏎ unset "$v" ⏎ "$T/x.sh"` | no node (p2); edge (p2) `scripts/x.sh` |  |
| SH-83g | RR | `T="$REPO_ROOT/scripts" ⏎ unset T ⏎ "$T/x.sh"` | no node (p2); drift (unclassified) |  |
| SH-83h | RR | `T="$REPO_ROOT/scripts" ⏎ trap "$c" EXIT ⏎ "$T/x.sh"` | drift (unclassified); drift (string-code); drift (unclassified) |  |
| SH-86d | RR | `$REPO_ROOT/.claudetmp/$RANDOM../x` | drift (p2b) |  |
| SH-90b | `scripts/framework/x.sh` | `$(dirname "$0")/foo.sh` + `scripts/framework/u.sh` (`bash "$(dirname "$0")/x.sh" # source it`) | edge (p2) `scripts/framework/foo.sh` |  |
| SH-99 |  | `cmd >/dev/null 2>"/dev/null" <x/dev/null` + `scripts/dev/d.sh` | no node (dev-null) ×2; drift (partial-word) |  |
| SH-99b |  | `L=/dev/null ⏎ run --log=/dev/null /dev/null/x` + `scripts/dev/d.sh` | drift (partial-word) ×3 |  |
| SH-100 |  | `bash x.sh ⏎ ./x.sh ../x.sh F=x.sh` | drift (bare-name) ×4 |  |
| SH-100b |  | `echo 'run x.sh now' __init__.py new.sh` | nothing |  |
| SH-101 |  | `cat audit/../scripts/x.sh audit/../../o` + `audit/keep` | edge (p1) `scripts/x.sh`; drift (escapes) |  |
| SH-102 |  | `eval "$c" ⏎ trap -- "$c" INT ⏎ bash -c "$c" _ "$d" ⏎ bash -c -e "$c"` | drift (string-code) ×4 |  |
| SH-102b |  | `trap - "$s" ⏎ trap -p "$s" ⏎ trap 'exit 1' INT ⏎ bash -c 'exit' "$d"` | nothing |  |
| SH-102c |  | `bash -cx 'cd "$H"; . "$H"/y' ⏎ bash -xc "$c" ⏎ python3 -c"$c" ⏎ env -S "$c"` | drift (string-code) ×4 |  |
| SH-103 |  | `python3 -m scripts.$MOD` | drift (module-token) |  |
| SH-104 |  | `"$X"{/a,/b}.sh` | drift (glob) |  |
| SH-105 |  | `echo "contract/T.md x.sh` | drift (unparsable) ×2 |  |
| SH-105b |  | `echo "${X:-contract/a}"` | drift (opaque-body) |  |
| SH-83i | RR | `T="$REPO_ROOT/scripts" ⏎ command eval "$c" ⏎ "$T/x.sh"` | drift (unclassified); drift (string-code); drift (unclassified) |  |
| SH-83j | RR | `T="$REPO_ROOT/scripts" ⏎ builtin printf -v "$n" x ⏎ "$T/x.sh"` | drift (unclassified) ×2 |  |
| SH-83k | RR | `T="$REPO_ROOT/scripts" ⏎ declare "A[$i]=x" B="$y" ⏎ "$T/x.sh"` | no node (p2); edge (p2) `scripts/x.sh` |  |
| SH-85c |  | `eval "$c" ⏎ $(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/.claudetmp/$RANDOM/x ⏎ $(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/.claudetmp/$$/x` | drift (string-code); drift (p2b-safe); no node (p2); no node (p2b); no node (p2) |  |
| SH-85d | RR | `$REPO_ROOT/.claudetmp/$'x'/$RANDOM` | drift (p2b) |  |
| SH-102d |  | `bash -c -o pipefail "$c" ⏎ bash -co pipefail "$c" ⏎ bash -c -eo pipefail "$c" ⏎ "$PY" -Ic"$c"` | drift (string-code) ×4 |  |
| SH-102e |  | `su -c "$c" bob ⏎ runuser -u bob -c "$c"` | drift (string-code) ×2 |  |
| SH-105c |  | `echo "${HOOK:-./x.sh}" "${HOOK:-x.sh}" "${HOOK:-bash 'x.sh'}" ${f%.sh}` | drift (opaque-body) ×3 |  |
| SH-105d |  | `bash -c 'cd lib && ./x.sh --a' ⏎ eval "bash x.sh" ⏎ bash -c 'echo ok'` | drift (bare-name) ×2 |  |
| SH-105e |  | `echo "${HOOK:=x.sh}" "${1:-x.sh}" "${A[0]:+x.sh}" "${A:-${B:-x.sh}}"` | drift (opaque-body) ×4 |  |
| SH-106 |  | `echo "${D}_old/x.sh" ${D}_old/data.env "${X:-${D}_old/a}"` | drift (unclassified) ×2; drift (opaque-body) |  |
| SH-107 |  | `echo ␀ ⏎ bash scripts/x.sh` | drift (unparsable) |  |

### 10.3 Python rows

The host is `scripts/a.py` unless the row names another.

| id | host | snippet | outcome | seed |
|---|---|---|---|---|
| PY-01 | `scripts/pkg/m.py` | `from . import x` | edge (relative) `anc:scripts/__init__.py`, `pkg:scripts/pkg/__init__.py`, `scripts/pkg/x.py` | §11.7 |
| PY-02 | `scripts/pkg/m.py` | `from .mod import y` | edge (relative) `anc:scripts/__init__.py`, `anc:scripts/pkg/__init__.py`, `scripts/pkg/mod.py` | §11.7 |
| PY-03 | `scripts/pkg/m.py` | `from .. import z` | edge (relative) `pkg:scripts/__init__.py`, `scripts/z.py` | §11.7 |
| PY-04 | `scripts/pkg/m.py` | `from ... import q` | drift (relative) | §11.7 |
| PY-05 | `tests/x.py` | `from . import y` | drift (relative) | §11.7 |
| PY-06 |  | `import scripts.oversight` | edge (module) `anc:scripts/__init__.py`, `pkg:scripts/oversight/__init__.py?` | §11.7 |
| PY-07 |  | `import scripts.oversight.lib` | edge (module) `anc:scripts/__init__.py`, `anc:scripts/oversight/__init__.py?`, `pkg:scripts/oversight/lib/__init__.py?` | §11.7 |
| PY-08 |  | `from scripts.oversight import lib` | edge (module) `anc:scripts/__init__.py`, `pkg:scripts/oversight/__init__.py?`, `pkg:scripts/oversight/lib/__init__.py?` | §11.7 |
| PY-09 | `scripts/automation/lib/h.py` | `spec_from_file_location("n", Path(__file__).parents[2] / "oversight" / "x.py")` | edge (p3) `scripts/oversight/x.py` | r5 |
| PY-10 |  | `"""uses $FOO/scripts/x.py"""` | nothing | r7 |
| PY-11 |  | `f"{root}/scripts/x.py"` | drift (nonliteral) | r7 |
| PY-12 |  | `def f(base): ⏎     return base / "lib" / "x.py"` | drift (unanchored) | r7 |
| PY-13 |  | `def f(): ⏎     import scripts.automation.lib.github` | edge (module) `anc:scripts/__init__.py`, `anc:scripts/automation/__init__.py`, `anc:scripts/automation/lib/__init__.py`, `scripts/automation/lib/github.py` |  |
| PY-14 |  | `importlib.import_module("scripts.x")` | edge (module) `anc:scripts/__init__.py`, `scripts/x.py` |  |
| PY-15 | `scripts/pkg/m.py` | `spec_from_file_location("n", Path(__file__).parent / "mod.py")` | edge (p3) `scripts/pkg/mod.py` |  |
| PY-16 | `scripts/pkg/m.py` | `runpy.run_path(str(Path(__file__).parent / "x.py"))` | edge (p3) `scripts/pkg/x.py` |  |
| PY-17 |  | `subprocess.run(["bash", "scripts/x.sh"])` | edge (p1) `scripts/x.sh` |  |
| PY-18 |  | `tools_root / "scripts/x.sh"` | edge (p1) `scripts/x.sh` |  |
| PY-19 | `scripts/pkg/m.py` | `ROOT = Path(__file__).resolve().parents[2] ⏎ sys.path.insert(0, str(ROOT))` | no node (p3) |  |
| PY-20 | `scripts/pkg/m.py` | `ROOT = Path(__file__).parents[1] ⏎ ROOT / "x.py"` | no node (p3); edge (p3) `scripts/x.py` |  |
| PY-21 |  | `log("see scripts/x.py")` | edge (p1) `scripts/x.py` |  |
| PY-22 |  | `"" or "x/scripts/y"` | drift (partial-word) |  |
| PY-23 |  | `f("scripts/x.py"` | drift (unparsable) |  |
| PY-24 |  | `subprocess.run([sys.executable, "-m", "scripts.x"])` | edge (module) `anc:scripts/__init__.py`, `scripts/x.py` |  |
| PY-25 |  | `import json` | nothing |  |
| PY-26 |  | `import scripts.nonexistent` | drift (module-unresolved) |  |
| PY-27 |  | `__import__("scripts.x")` | edge (module) `anc:scripts/__init__.py`, `scripts/x.py` |  |
| PY-28 |  | `M = "scripts.x"` | drift (module-token) |  |
| PY-29 |  | `import yaml` | nothing |  |
| PY-30 |  | `import ir_unknown_mod` | drift (module-unknown) |  |
| PY-31 |  | `from ir_unknown_mod import f` | drift (module-unknown) |  |
| PY-32 | `scripts/oversight/validators/h.py` | `import x` | edge (script-dir) `scripts/oversight/validators/x.py` |  |
| PY-33 | `scripts/oversight/h.py` | `import gates` | edge (script-dir) `pkg:scripts/oversight/gates/__init__.py?` |  |
| PY-34 | `scripts/oversight/validators/h.py` | `import json` + `scripts/oversight/validators/json.py` | edge (script-dir) `scripts/oversight/validators/json.py` |  |
| PY-35 |  | `import os.path ⏎ from __future__ import annotations` | nothing |  |
| PY-36 |  | `open("contract/OVERSIGHT-CONTRACT.md")` | edge (p1) `contract/OVERSIGHT-CONTRACT.md` |  |
| PY-37 |  | `X = "templates/missing.md"` | drift (p1-unresolved) |  |
| PY-38 |  | `CI = ".github/workflows/w.yml"` | edge (p1) `.github/workflows/w.yml` |  |
| PY-39 | `scripts/pkg/m.py` | `os.path.join(os.path.dirname(os.path.abspath(__file__)), "x.py")` | edge (p3) `scripts/pkg/x.py` |  |
| PY-40 | `scripts/pkg/m.py` | `print(__file__)` | drift (file-unconsumed) |  |
| PY-41 |  | `Path("scripts", "x.py")` | edge (p1) `scripts/x.py` |  |
| PY-42 |  | `PurePosixPath("bin") / "x"` | edge (p1) `bin/x` |  |
| PY-43 | `scripts/pkg/m.py` | `ROOT = Path(__file__).parent ⏎ def f(n): return ROOT / n` | no node (p3); drift (p3-nonliteral) |  |
| PY-44 | `scripts/pkg/m.py` | `Path(__file__).parent / "missing.py"` | drift (p3-unresolved) |  |
| PY-44b | `scripts/pkg/m.py` | `Path(__file__).parents[9] / "x.py"` | drift (escapes) |  |
| PY-45 | `scripts/pkg/m.py` | `Path(__file__).name` | drift (file-unconsumed) |  |
| PY-46 | `scripts/pkg/m.py` | `from os.path import dirname ⏎ dirname(__file__) ⏎ import os.path as p ⏎ p.dirname(__file__) ⏎ import posixpath ⏎ posixpath.dirname(__file__)` | drift (file-unconsumed) ×3 |  |
| PY-47 |  | `X = b"scripts/x.py"` | edge (p1) `scripts/x.py` |  |
| PY-48 |  | `"scripts/" + n ⏎ "bin/%s" % n ⏎ "bin/{}".format(n)` | drift (nonliteral) ×3 |  |
| PY-49 | `scripts/pkg/m.py` | `def f(): ⏎     here = Path(__file__).parent ⏎     return here / "x.py"` | no node (p3); drift (p3-nonliteral) |  |
| PY-50 |  | `G = Path(__file__).parent / "framework" ⏎ G / "foo.sh" ⏎ ROOT = Path(__file__).parent ⏎ ROOT.parent / "bin/x"` | no node (p3); drift (p3-nonliteral); no node (p3); drift (p3-nonliteral) |  |
| PY-51 | `scripts/pkg/m.py` | `H = Path(__file__).parent ⏎ f"{H}/x.py" ⏎ H.glob("*.py") ⏎ str(H) + "/x.py"` | no node (p3); drift (p3-nonliteral) ×3; drift (bare-name) |  |
| PY-52 |  | `Path(mod.__file__).parent / "x.py"` | drift (file-unconsumed); drift (bare-name) |  |
| PY-53 |  | `D = "scripts/framework" ⏎ os.path.join(D, "foo.sh")` | no node (p1); drift (p3-nonliteral) |  |
| PY-54 | `scripts/oversight/validators/h.py` | `importlib.import_module(name) ⏎ importlib.import_module("x") ⏎ importlib.import_module("json")` | drift (module-token); edge (script-dir) `scripts/oversight/validators/x.py` |  |
| PY-55 |  | `from scripts.oversight import gone ⏎ from scripts.pkg import * ⏎ from scripts.pkg import gone` | drift (module-unresolved) ×3 |  |
| PY-55b |  | `from scripts.pkg import VERSION` + `scripts/pkg/__init__.py` (`VERSION = 1`) | edge (module) `anc:scripts/__init__.py`, `pkg:scripts/pkg/__init__.py` |  |
| PY-56 |  | `run("python3 -m scripts.x;") ⏎ f"scripts.{x}"` | drift (module-token); drift (nonliteral) |  |
| PY-57 |  | `import scripts.x` + `scripts/x/__init__.py` | edge (module) `anc:scripts/__init__.py`, `pkg:scripts/x/__init__.py` |  |
| PY-58 |  | `root / "scripts/framework" ⏎ root / "scripts" / "x.py"` | drift (unanchored) ×2 |  |
| PY-59 |  | `os.path.join("scripts", "x.py") ⏎ D = "scripts" ⏎ os.path.join(D, "x.py")` | drift (unanchored); drift (p3-nonliteral) |  |
| PY-60 | `scripts/pkg/m.py` | `from .nope import x` | drift (module-unresolved) |  |
| PY-61 |  | `open("/dev/null") ⏎ run("x/dev/null")` + `scripts/dev/d.sh` | no node (dev-null); drift (partial-word) |  |
| PY-62 |  | `_load("gates", "a.sh") ⏎ base / "x.py" ⏎ f"{d}/x.py" ⏎ print("run x.py now")` | drift (bare-name) ×3 |  |
| PY-63 |  | `"scripts." + n ⏎ "scripts.%s" % n ⏎ "scripts.{}".format(n)` | drift (module-token) ×3 |  |
| PY-64 |  | `X = "scripts/oversight/tests.py"` + `scripts/oversight/tests.py` | edge (p1) `scripts/oversight/tests.py` |  |
| PY-65 |  | `(Path(__file__).parent / "pkg" / "m.py").parent ⏎ Path("scripts/x.py").parent ⏎ os.path.dirname(os.path.join(os.path.dirname(__file__), "x.py")) ⏎ (base / "scripts/x.py").parent` | drift (file-unconsumed); drift (unanchored); drift (file-unconsumed); drift (unanchored) |  |
| PY-66 |  | `ROOT = Path(__file__).parent ⏎ Path(ROOT, "x.py") ⏎ Path(ROOT, n)` | no node (p3); edge (p3) `scripts/x.py`; drift (p3-nonliteral) |  |
| PY-67 |  | `H = Path(__file__).parent ⏎ "%s/x.py" % H ⏎ "{}/x.py".format(H) ⏎ H /= "x.py" ⏎ H.with_stem("y")` | no node (p3); drift (bare-name) ×3; drift (p3-nonliteral) |  |
| PY-68 |  | `sys.path.insert(0, str(Path(__file__).resolve().parents[1]))` | drift (file-unconsumed) |  |
| PY-69 |  | `run("""a ⏎ scripts/x.py""")` | edge (p1) `scripts/x.py` |  |
| PY-70 |  | `R = Path(__file__).parent ⏎ match z: ⏎     case R: pass ⏎ R / "x.py"` | no node (p3); drift (p3-nonliteral) |  |
| PY-71 |  | `Path(__file__).parents[-1] / "x.py" ⏎ Path(__file__).parents[True] / "x.py"` | drift (file-unconsumed) ×2 |  |
| PY-72 |  | `X = "tests.py"` + `scripts/oversight/tests.py` | drift (module-token) |  |
| PY-73 | `scripts/pkg/m.py` | `Path(__file__).parent.glob("*.sh") ⏎ H = Path(__file__).parents[1] ⏎ (H / "pkg").glob("*") ⏎ os.path.join(str(H), "x.py")` | drift (file-unconsumed); no node (p3); drift (p3-nonliteral); no node (p3); edge (p3) `scripts/x.py` |  |
| PY-74 |  | `f"contract/{name}.md"` | drift (nonliteral) |  |
| PY-75 |  | `(Path(__file__).parent / "pkg").glob("*.py") ⏎ (Path(__file__).parent / "pkg").with_name(dyn)` | drift (p3-nonliteral); no node (p3); drift (p3-nonliteral); no node (p3) |  |

### 10.4 Prose rows

The host is `bootstrap/worker-cron-prompt.md`. START and END stand for the two project markers.

| id | text | outcome | seed |
|---|---|---|---|
| PR-00a | `START ⏎ bin/x ⏎ END` | nothing |  |
| PR-00b | `START ⏎ bin/x` | drift (project-region); edge (prose) `bin/x` |  |
| PR-00c | `END ⏎ START` | drift (project-region) |  |
| PR-00d | `START ⏎ START ⏎ END` | drift (project-region) |  |
| PR-00e | `START x ⏎ END` | drift (project-region) |  |
| PR-01 | `run bin/hos-cron.` | edge (prose) `bin/hos-cron` | r1 |
| PR-02 | `` `bin/hos-cron` `` | edge (prose) `bin/hos-cron` | r1 |
| PR-03 | `bin/hos-cron:2839` | edge (prose) `bin/hos-cron` | r1 |
| PR-04 | `[x](scripts/a/b.py)` | edge (prose) `scripts/a/b.py?` | r1 |
| PR-05 | `./bootstrap/pr_review.sh` | edge (prose) `bootstrap/pr_review.sh` | r2 |
| PR-06 | `**bootstrap/pr_review.sh**` | edge (prose) `bootstrap/pr_review.sh` | r2 |
| PR-07 | `*scripts/foo.py*` | edge (prose) `scripts/foo.py?` | r2 |
| PR-08 | `**./bootstrap/x.sh**` | edge (prose) `bootstrap/x.sh` | r2 |
| PR-09 | `bin/hos-newtool` | edge (prose) `bin/hos-newtool?` | r3 |
| PR-10 | `$REPO_ROOT/bootstrap/x.sh` | edge (prose) `bootstrap/x.sh` | r5 |
| PR-11 | `${REPO_ROOT}/bin/hos-cron` | edge (prose) `bin/hos-cron` | r5 |
| PR-12 | `**$REPO_ROOT/bootstrap/x.sh**` | edge (prose) `bootstrap/x.sh` | r5 |
| PR-13 | `bin/lib/` | nothing | r1 |
| PR-14 | `bin/hos-*` | nothing | r1 |
| PR-15 | `bin/hos-{cron,trim}` | nothing | r1 |
| PR-16 | `bin/<role>` | nothing | r1 |
| PR-17 | `scripts/...` | nothing | r1 |
| PR-18 | `scripts/oversight/**` | nothing | r2 |
| PR-19 | `**scripts/oversight/**` | nothing | r2 |
| PR-20 | `scripts/oversight` | nothing | r3 |
| PR-21 | `bin/lib` | nothing | r3 |
| PR-22 | `**scripts/oversight**` | nothing | r3 |
| PR-23 | `**bin/lib**` | nothing | r3 |
| PR-24 | `scripts/foo*` | nothing | r3 |
| PR-25 | `scripts/oversight*` | nothing | r3 |
| PR-26 | `$REPO_ROOT/bootstrap/${ROLE}.md` | nothing | r5 |
| PR-27 | `$SCRIPT_DIR/bin/x` | nothing | r1 |
| PR-28 | `https://github.com/o/r/blob/main/bin/x` | nothing | r1 |
| PR-29 | `../bin/x` | nothing | r2 |
| PR-30 | `a/./bin/x` | nothing | r2 |
| PR-31 | `$ROOT/bin/x` | nothing | r5 |
| PR-32 | `bin/x=y` | drift (prose) | r1 |
| PR-33 | `bin/hos*` | drift (prose) | r2 |
| PR-34 | `scripts/foo.py*` | drift (prose) | r2 |
| PR-35 | `**run bin/hos-cron**` | drift (prose) | r2 |
| PR-36 | `scripts/foo` | drift (prose) | r3 |
| PR-37 | `bootstrap/get_app_token` | drift (prose) | r3 |
| PR-38 | `**scripts/foo**` | drift (prose) | r3 |
| PR-39 | `bin/x ␀` | drift (unparsable) |  |

### 10.5 `dynamic:` and `withheld:` rows

The `dynamic:` host is `scripts/framework/h.sh`, written `H` in the entries.

| id | host text | entries | outcome |
|---|---|---|---|
| DY-01 | `$HOME/x` | `occ · H · 1/1 · "$HOME/x" · not-code=user file` | no node (dynamic) |
| DY-02 | `$X/y` | `occ · H · 1/1 · "$X/y" · expands-to=bootstrap/x.sh` | edge (dynamic) `bootstrap/x.sh` |
| DY-03 | `$HOME/x ⏎ $HOME/x` | `occ · H · 1/1 · "$HOME/x" · not-code=user file` | drift (dyn-count); drift (unclassified) ×2 |
| DY-04 | `$HOME/x` | `occ · H · 2/1 · "$HOME/x" · not-code=user file` | drift (dyn-count); drift (unclassified) |
| DY-05 | `$HOME/y` | `occ · H · 1/1 · "$HOME/x" · not-code=user file` | drift (dyn-count); drift (unclassified) |
| DY-06 | `HOME=/h ⏎ $HOME/x` | `var · H · HOME · [] · not-code=user home` | drift (dyn-var); drift (unclassified) |
| DY-07 | `W=/h ⏎ $W/x ${W}/y` | `var · H · W · ["W=/h"] · not-code=work area` | no node (dynamic) ×2 |
| DY-08 | `$HOME/x` | `occ · H · 1/1 · "$HOME/x" · not-code=` | drift (dyn-shape); drift (unclassified) |
| DY-09 | `$HOME/x` | `occ · H · 1/1 · "$HOME/x" · expands-to=../x` | drift (dyn-shape); drift (unclassified) |
| DY-10 | `echo ok` | `var · H · HOME · [] · not-code=user home` | drift (dyn-stale) |
| DY-11 | `$HOME/x` | `occ · H · 1/1 · "$HOME/x" · not-code=a ⏎ occ · H · 1/1 · "$HOME/x" · not-code=b` | drift (dyn-shape); no node (dynamic) |
| DY-12 | `W=/h ⏎ read W ⏎ $W/x` | `var · H · W · ["W=/h"] · not-code=work area` | drift (dyn-var); drift (unclassified) |
| DY-13 | `$HOME/x` | `occ · scripts/gone.sh · 1/1 · "$HOME/x" · not-code=a ⏎ occ H 1/1` | drift (dyn-shape) ×2; drift (unclassified) |
| DY-14 | `$W/$V/x` | `var · H · W · [] · not-code=work area` | drift (dyn-stale); drift (unclassified) |
| DY-15 | `"$HOME/x` | `occ · H · 1/1 · "\"$HOME/x" · not-code=a` | drift (dyn-count); drift (unparsable) |
| DY-16 | `W=/h ⏎ $W/../x` | `var · H · W · ["W=/h"] · not-code=work area` | drift (dyn-stale); drift (unclassified) |
| DY-17 | `$W/a ⏎ $W/a` | `occ · H · 1/2 · "$W/a" · not-code=work area ⏎ occ · H · 2/2 · "$W/a" · expands-to=bootstrap/x.sh` | no node (dynamic); edge (dynamic) `bootstrap/x.sh` |
| DY-18 | `W=/h ⏎ scripts/$W/x.sh` | `var · H · W · ["W=/h"] · not-code=work area` | drift (dyn-stale); drift (unclassified) |
| DY-19 | `W=/h ⏎ eval "$c" ⏎ $W/x` | `var · H · W · ["W=/h"] · not-code=work area` | drift (dyn-var); drift (string-code); drift (unclassified) |

A `withheld:` row has no `host`, `preamble` or `snippet`. In these rows, `G` is `scripts/framework/*.sh`. In FT it matches `scripts/framework/foo.sh` and `scripts/framework/x.sh`. `PIN` is `(n=2; sha256=<digest of those two>)`, which the coder writes out in full. `PIN0` is the same form with `n=0` and the digest of no match, that is, of a single newline.

| id | line | outcome |
|---|---|---|
| WH-01 | `# withheld: scripts/x.sh — dev only` | nothing |
| WH-02 | `# withheld: scripts/gone.sh — dev only` | drift (withheld-set) |
| WH-03 | `# withheld: G PIN — dev only` | nothing |
| WH-04 | `# withheld: G PIN — dev only` + `scripts/framework/new.sh` − `scripts/framework/foo.sh` | drift (withheld-set) |
| WH-05 | `# withheld: G PIN — dev only` + `scripts/framework/new.sh` | drift (withheld-set) |
| WH-06 | `# withheld: G PIN — dev only` − `scripts/framework/foo.sh` | drift (withheld-set) |
| WH-07 | `# withheld: G — dev only` | drift (withheld-shape) |
| WH-08 | `# withheld: G (n=2) — dev only` | drift (withheld-shape) |
| WH-09 | `# withheld: G (n=2; sha256=12ab) — dev only` | drift (withheld-shape) |
| WH-10 | `# withheld: scripts/x.sh — ` | drift (withheld-shape) |
| WH-11 | `# withheld: scripts/none/*.sh PIN0 — dev only` | drift (withheld-set) |

### 10.7 Tests

All are in `check_install_refs.py`.

| Test | Asserts |
|---|---|
| `test_catalogue[<id>]` | the row's `expect` equals the `run_case` result |
| `test_catalogue_seed_coverage` | a pinned list of every row with a non-empty seed column is present with its seed. Deleting one fails |
| `test_core_policy_keys` | the real ini parses to the §5.2 values, and `repo_root_config_forms` keeps its space and splits at the first `\|`. `[fixture_policy]` differs only in `target_third_party` |
| `test_extractor_refuses_a_non_regular_entry` | every function that takes a tree raises on one with a `120000` or `160000` entry, and the message names the path |
| `test_withheld_failure_lists_the_set` | for WH-04, `detail` holds the count, the digest and both current paths |
| `test_every_group_nonempty` (edit) | the group set is the two S2a-1 groups plus the five above |
| `test_mutation_rule_bijection` (unchanged) | every `rule_tags` ID has exactly one detector row |
| `test_catalogue_ids_unique` (unchanged) | |

### 10.8 Outcomes that differ from the approved combined design

Every seed of ADR §11.2 and §11.7 and of `d7249ccff` §4 and §5 is a row above. This table lists each outcome that differs from the combined design at `6798c6ab2`, or from its seed.

| Change | Direction | Authority |
|---|---|---|
| `unset` with an expansion does not make the file's names unknown (SH-83f) | **looser** | architect, TD-Q-1 |
| The exact word `/dev/null` is no node (SH-99, PY-61) | **looser** | architect, TD-Q-2 |
| A bare `export NAME` or `readonly NAME` is not a mention (SH-84, SH-84d) | **looser** | architect, 2027-01-01 (R5) |
| SH-04: no node needs a segment-safe `ID`. SH-28: an untracked target. SH-70, SH-71: an untracked code path. SH-14c: the configuration form in another file | drift | carried from the combined design |
| T6: a bare script file name (SH-87b, SH-100, PY-51, PY-52, PY-62) | drift | architect |
| A region that cannot be lexed is always drift (SH-54, an r8 seed that was nothing) | drift | architect |
| `trap` with an expansion makes the file's names unknown (SH-83h) | drift | architect |
| A code operand with an expansion is drift without a `/` (SH-102 to SH-102e, SH-83c, SH-83d) | drift | this design |
| An `ansi` part after a known root (SH-85d), and `.glob` or a like call after a join (PY-75) | drift | this design |
| A module prefix followed by an expansion or a format (SH-103, PY-63) | drift | this design |
| T2 reads through a glob or a brace list (SH-79, SH-104) | drift | this design |
| A step after a join, and `str(…)` of a bare anchor (PY-65, PY-68) | drift | this design |
| A constructor with several arguments is a join of them, so `Path(ROOT, "x.py")` is an edge (PY-66). `Path(base, "scripts/x.py")` on an unknown base is an edge too, as `base / "scripts/x.py"` is (PY-18) | **looser** | architect, round 2 |
| T2 also fires with plain text between the expansion and the `/` (SH-106) | drift | architect, round 2 |
| T6 inside an operated `${…}` and inside a code string (SH-105c to SH-105e) | drift | this design |
| A whole-file disqualifier also makes `RANDOM` and the like unsafe (SH-85c) | drift | this design |
| A shell or prose file with a NUL byte (SH-107, PR-39) | drift | this design |
| OPAQUE: a reference in an operated `${…}` or an arithmetic body (SH-81) | drift | R3 |
| STR-CODE replaces re-lexing of string code (SH-80 to SH-80d) | drift | R1 |
| A module argument needs only `-m` before it (SH-62) | more edges | R2 |
| A library is any edge after `source` or `.`, with the §8.1 fallback (SH-90) | drift | R2, and this design |
| A value is known only without other mentions (SH-82 to SH-83c) | drift | R4, C-5 (b) |
| `-mscripts.x`, and `-m <package>` without `__main__.py` (SH-89) | drift | this design |
| P2B needs the repository root (SH-86), and allowlisted paths need plain characters (SH-86b) | drift | this design |
| An unterminated quote makes every name in the file unknown | drift | this design |
| A Python file that does not parse is one drift, with or without a trigger (PY-23) | drift | this design |
| `bytes` constants, concatenation, `%` and `.format` (PY-47, PY-48) | more edges, drift | this design |
| T5 reads each word of a constant, not only whole constants (PY-56) | drift | this design |
| Tainted values widen T3-ANCHOR (PY-49 to PY-51, PY-53). `.__file__` of another module (PY-52) | drift | this design |
| `import_module` with a non-constant or other name (PY-54) | drift, more edges | this design |
| A missing name in `from M import n`, and `import *` from a package (PY-55) | drift | this design |
| A package wins over a module of the same name, as in Python (PY-57) | a truer edge | this design |
| `dynamic:`: duplicates, and a `var` suffix with `.` or `..` (DY-11, DY-16), a `var` name that is not the start of the path (DY-18), and a file whose bindings cannot be listed (DY-19) | drift | this design |

During code review, a fix that only adds drift is the coder's to make, with a catalogue row. A fix that adds or widens a positive rule goes to the architect. This applies to any silently dropped or wrongly cleared reference (C-9).

## 11. Mutation tests

The launch mechanism, the marker-directory rule, the scratch floors and the helper-only copy are TD-2542-S2a-1 §11.1 and §11.2. They bind every row here unchanged.

### 11.1 Harness changes

- `_ir_core.py` joins `_ir_exec.py` in the scratch helpers, in `_scratch_spec`, `_legs_for_runner` and `_detector_spec`.
- The mutated module, and the form of the expected values, follow the file whose source holds the rule's `# IR-RULE:` tag, never an ID prefix. The other module is copied unchanged.
- For an `_ir_core` row, the seed source imports `_ir_core` and calls `run_case`. `detector_seed_source` embeds the `fixture` mapping as a JSON string, as it does with `SKELETON` today, and passes `AnchorTree.from_entries` and `glob_to_regex`. A failure prints `_ir_core.IR_MUTANT`.
- One function `outcome_text(value)` in `_ir_exec.py` gives a token unchanged, and a list as canonical JSON (`json.dumps(…, sort_keys=True, separators=(",", ":"))`). The seed compares `outcome_text` of both sides and prints it after `got=`. The needle of `_mutation_detector` is `got=` plus `outcome_text(row["expect_mutant"])`, not the Python `repr`.
- `_ctx` and `seed_context` gain `core_src`, the anchor text of `_ir_core.py`. `run_selfcheck_variant` writes it into its scratch tree whenever `real_tags` is set. Without it, SC-30 would also report a missing tagged file and wrong rule counts.
- `expect_intact` and `expect_mutant` of such a row are lists in `expect` form. The empty list means absent. Every S2a-1 row stays as it is: detector rows with a tag in `_ir_exec.py` keep their tokens, and runner rows, `M-L1` included, have no tag and keep their `intact` and `mutant` tables.
- `select` keeps only the occurrences whose `text` equals it, before the comparison.
- The matcher assertion names the mutated file's real path.
- All seeds still share one intact run.

A mutant whose result equals the intact result fails as `INVALID MUTATION`. If a measured mutant differs from the table below but still differs from the intact result, the coder records it in the PR body.

### 11.4 Detector rows (51)

Each row's ID is `M-` plus the rule ID. "inline" means that the seed is an inline case with the default host. A text in brackets after the seed is the row's `select`.

| rule | seed | intact | with the rule off |
|---|---|---|---|
| T6 | inline `bash x.sh` | drift (bare-name) | absent |
| DEVNULL | SH-99 [`/dev/null`] | no node (dev-null) | drift (partial-word) |
| T1 | inline `bash scripts/x.sh` | edge (p1) `scripts/x.sh` | drift (bare-name) |
| T1-TOP | SH-73 | edge (p1) `contract/OVERSIGHT-CONTRACT.md` | absent |
| T2 | SH-20 | edge (p2) `scripts/framework/x.sh` | absent |
| T3 | PY-12 | drift (unanchored) | drift (bare-name) |
| T3-FILE | PY-40 | drift (file-unconsumed) | absent |
| T3-ANCHOR | PY-20 [`ROOT / "x.py"`] | edge (p3) `scripts/x.py` | absent |
| T3-CTOR | PY-42 | edge (p1) `bin/x` | absent |
| T4 | SH-63 | drift (module-token) | absent |
| T5 | PY-28 | drift (module-token) | absent |
| OPAQUE | SH-81 | drift (opaque-body) | absent |
| STR-CODE | SH-80 | drift (string-code) | drift (bare-name) |
| P1 | inline `CMD=scripts/x.sh` | edge (p1) `scripts/x.sh` | drift (unclassified) |
| P2 | SH-22 | edge (p2) `scripts/framework/data.env` | drift (unclassified) |
| P2B | SH-04b | no node (p2b) | drift (p2b) |
| P2B-SAFE | SH-09 | drift (p2b-safe) | no node (p2b) |
| P3-ANCHOR | PY-15 | edge (p3) `scripts/pkg/mod.py` | drift (file-unconsumed) |
| E-MOD | PY-13 | edge (module) `anc:scripts/__init__.py`, `anc:scripts/automation/__init__.py`, `anc:scripts/automation/lib/__init__.py`, `scripts/automation/lib/github.py` | drift (module-unknown) |
| E-MOD-SIB | PY-34 | edge (script-dir) `scripts/oversight/validators/json.py` | absent |
| MOD-UNKNOWN | PY-30 | drift (module-unknown) | absent |
| E-MOD-M | SH-62 | edge (module) `anc:scripts/__init__.py`, `scripts/x.py` | drift (module-token) |
| E-MOD-IMPORTLIB | PY-14 | edge (module) `anc:scripts/__init__.py`, `scripts/x.py` | drift (module-token) |
| E-REL | PY-02 | edge (relative) `anc:scripts/__init__.py`, `anc:scripts/pkg/__init__.py`, `scripts/pkg/mod.py` | drift (relative) |
| E-PKG | PY-06 | edge (module) `anc:scripts/__init__.py`, `pkg:scripts/oversight/__init__.py?` | drift (module-unresolved) |
| E-ANC | PY-13 | edge (module) `anc:scripts/__init__.py`, `anc:scripts/automation/__init__.py`, `anc:scripts/automation/lib/__init__.py`, `scripts/automation/lib/github.py` | edge (module) `scripts/automation/lib/github.py` |
| ROOT-SD | SH-25 | edge (p2) `bootstrap/y.sh` | drift (unclassified) |
| ROOT-RR | SH-10 | edge (p2) `bootstrap/lib/agent_model.py` | drift (unclassified) |
| ROOT-RR-CONF | SH-14c | drift (unclassified) | edge (p2) `bootstrap/lib/agent_model.py` |
| ROOT-DERIVED | SH-26 [`$GATES_DIR/g.sh`] | edge (p2) `scripts/framework/gates/g.sh` | drift (unclassified) |
| ROOT-SRCLIB | SH-47 | drift (unclassified) | edge (p2) `bootstrap/lib/x.sh` |
| VAL-PROV | SH-82 [`"$T/x.sh"`] | drift (unclassified) | edge (p2) `scripts/x.sh` |
| WHOLEWORD | inline `x/bin/x` | drift (partial-word) | edge (p1) `bin/x` |
| ESCAPE | SH-29 | drift (escapes) | drift (p2-unresolved) |
| GLOB | SH-45 | drift (glob) ×2 | drift (p2-unresolved) ×2 |
| HEREDOC | SH-58 | drift (unclassified) | absent |
| MLSTRING | SH-58b | drift (unclassified) | absent |
| TRAILCOMMENT | SH-50 | drift (unclassified) | absent |
| UNPARSE | SH-51 | drift (unparsable) | absent |
| DOCSKIP | PY-10 | absent | drift (partial-word) |
| DANGLING | SH-70 | drift (p2-unresolved) | edge (p2) `scripts/framework/missing.sh?` |
| DYN-COUNT | DY-03 | drift (dyn-count); drift (unclassified) ×2 | no node (dynamic); drift (unclassified) |
| DYN-VAR | DY-06 | drift (dyn-var); drift (unclassified) | no node (dynamic) |
| DYN-STALE | DY-10 | drift (dyn-stale) | absent |
| WH-SET | WH-04 | drift (withheld-set) | absent |
| WH-OPEN | WH-07 | drift (withheld-shape) | absent |
| PROSE-S0 | PR-00b | drift (project-region); edge (prose) `bin/x` | absent |
| PROSE-S1 | inline `` `bin/hos-cron` `` | edge (prose) `bin/hos-cron` | absent |
| PROSE-RR | PR-10 | edge (prose) `bootstrap/x.sh` | absent |
| PROSE-S2B | PR-34 | drift (prose) | edge (prose) `scripts/foo.py?` |
| PROSE-S3 | PR-36 | drift (prose) | edge (prose) `scripts/foo?` |

## 13. Acceptance gates of the S2a-2 code PR

The evidence is the `install-refs-check` job log on the PR head: one `install-refs: TEST <node-id> passed` line for each ID that a gate names, and the `install-refs: PASS` line. `C` stands for `check_install_refs.py::test_catalogue`, and `M` for `check_install_refs.py::test_mutation`. A range includes lettered rows.

| Gate | Check | Evidence |
|---|---|---|
| G-1 | `install-refs-check` is green | the context and the PASS line |
| G-4 | #2636 N2: pinned `withheld:` sets | `C[WH-01]` to `C[WH-11]`; `M[M-WH-SET]`, `M[M-WH-OPEN]` |
| G-6 | #2637 L-1, shown again | `M[M-L1]`; `test_selfcheck_real_tree`; `test_selfcheck_rows[SC-14]`, `[SC-14b]`, `[SC-14c]`, `[SC-34]`; `test_d_self_refuses_unisolated` |
| G-7 | #2637 C4: containment proven, or drift | `C[SH-04]`, `C[SH-04b]`, `C[SH-09]`, `C[SH-09b]`, `C[SH-09c]`; `M[M-P2B-SAFE]` |
| G-8 | the holds | the PR body shows the live `blocked_by` edges of #2636 and #2637 to #2653, and that the PR carries no closing keyword for #2653, #2636 or #2637 |
| G-11 | #2590: the ADR §11.7 seeds | `test_catalogue_seed_coverage`; `C[SH-10]` to `C[SH-14e]`; `C[PY-01]` to `C[PY-08]` |
| G-12 | #2593: no `..` in a P2B suffix, and a mutation (a) that can be satisfied | `C[SH-01]`, `C[SH-02]`, `C[SH-03]`, `C[SH-41]`, `C[SH-56]`; `M[M-P2B]`, `M[M-T2]` |
| G-13 | ESC-1 = A | the PR body links ScottThurlow's acceptance on #2593 (2026-12-11T20:18:32Z) again |
| G-16 | nothing ships | the diff is the §3 list |
| G-17 | the floor is exact | `tests=<n> floor=<n>` with equal values in the `ci` log; `test_required_ids_collected` |
| G-19 | `required_ids` covers this table | the PR body shows the expansion, and `required=<r>` equals its length |
| G-20 | wall time | the PR body quotes the `ci` and the local `inner` `wall_s`. A `ci` value above 600 goes to the architect before merge |
| G-21 | launches stay bounded | `test_selfcheck_real_tree` and `M[M-SC-TIMEOUT]` |

## 14. Traceability

| Obligation | Rule | Tests |
|---|---|---|
| ADR §11.1, doubt is drift | §8.2.4, §8.3.3 (total order) | every `test_catalogue` and `test_mutation` row |
| ADR §11.2 D3.6 and its seeds | §8.2.4 P2, P2B, placing | SH-01 to SH-07 |
| ADR §11.4 D4.2, prose | §8.4 | PR rows; M-PROSE-* |
| ADR §11.4 D4.9, one mutation per rule | §8.8, §11.4 | `test_mutation_rule_bijection` |
| ADR §11.7, #2590 items 1, 2a, 2b | §8.2.5, §8.3.2 | SH-10 to SH-14e, PY-01 to PY-08 |
| ADR §11.8 item 8, #2636 N2 | §8.6 | WH rows |
| #2637 C4 | §8.2.7 | SH-04, SH-04b, SH-09 to SH-09c, SH-85, SH-85b |
| #2637 R5, extractor part | placing step 5; §8.3.2 | SH-70, SH-71, SH-77, PY-26, PY-37, PY-44; M-DANGLING |
| C-2 (`required_ids`), MF-2 | §5.2 | `test_required_ids_collected`; G-17, G-19 |
| C-5 (a), (b) as restated by R4 and R5; C-20's binding part | §8.2.6 | SH-68, SH-68b, SH-82 to SH-84d, DY-19; M-VAL-PROV |
| C-5 (g), C-9 | §10.8 | the §10.8 table; the PR body |
| C-10 (modes and floors), C-27 and the S2a-1 §11.1 rules | §5.2, §11 | G-17, G-20 |
| C-12, C-23, C-24 | §3 | `test_selfcheck_real_tree` |
| C-28 | §8.1 | `test_extractor_refuses_a_non_regular_entry` |
| MF-4, process substitution | §8.2.1 | SH-94 |
| MF-5, unknown imports | §8.3.2 | PY-29 to PY-35; M-E-MOD-SIB, M-MOD-UNKNOWN |
| MF-6, every tracked directory | §8.1 `TOP` | SH-73 to SH-78, PY-36 to PY-38; M-T1-TOP |
| MF-7 and the narrow `os.path` form | §8.3.3 | PY-15, PY-39 to PY-46; M-T3* |
| MF-11, CR-4 to CR-6 | §8.8, §11 | `test_mutation_rule_bijection`; §11.4 |
| MF-12, reserved words before an assignment | §8.2.6 | SH-92 |
| The architect's rulings of rounds 1 and 2 (T2, T6, DEVNULL, `unset`, `trap`, `var` entries, normalised P1) | §8.2.3 to §8.2.6, §8.3.3, §8.5 | SH-54, SH-83f to SH-83h, SH-86d, SH-99 to SH-101, SH-106, PY-61, PY-66, PY-62, DY-18, DY-19; M-T6, M-DEVNULL |
| R1, R2, R3 | §8.2.4 | SH-80 to SH-81b, SH-102 to SH-102e, SH-105b to SH-105e, SH-61, SH-62; M-STR-CODE, M-OPAQUE, M-E-MOD-M |
| TD-ESC-3, TD-ESC-5, MF-1 | §1, §3 | G-16 |

## 15. After the merge

- The S2a-2 code PR ends #2590. The worker adds a comment that links the G-11 rows.
- #2653 stays open until S2a-3. #2636 keeps `needs-human` and its edge. Its items N-3 and N2 can be marked done. In #2637, items L-1, C4 and the extractor part of R5 can be marked done.
- After confirming the live edges, the worker asks on #2637: *"May #2637's `blocked_by` edge to #2653 be removed, since S2a-2 delivered every #2637 item S2a owed?"* The edge stands until a human answers.
- S2b may start when S2a-2 has merged and the branch-protection confirmation of ADR §11.8 item 3 exists.

## 16. Hand-over

**To S2a-3.** It adds `is_exec` and `grammar` to the results of `exec_edges` only. The `expect` form of every row here stays as it is. It also owns every exec rule, the trusted install, and the exec clauses for `dynamic:` entries.

**To S2b.**
- Choose the grammar for each code root: `.py` is Python, `.sh` is shell. A file below `bin/` with no extension is shell, or Python if its first line names Python. Fail on any other kind.
- Call `sourced_libraries` over all shell roots, then add every shell file that an `expands-to` names, then scan.
- Write the `dynamic:` file and the `withheld:` lines. Use no count-only pins. Fill `target_third_party` from a measurement, for the architect's approval.
- The architect measured about 41 `var` and 433 `occ` entries on the ship set at `a1f2c12b5`, 116 of the single occurrences in `bin/hos-cron`. On the whole tree, the code-operand rule of §8.2.4 adds 17 occurrences to that, T6 inside `${…}` and code strings adds 4, and T2 with plain text before the slash adds 2. Before writing the file, report the count by rule. Reduce it first by source changes. Any further positive rule comes to the architect with a proof that it is exact. An `unparsable` drift has no exception: fix the file.
- Keep the entry file at `scripts/framework/install_refs_dynamic.txt`. `protected_surfaces.txt` covers `scripts/framework/**`, so every change to an entry needs a human approval. That is the control on a wrong `not-code` claim.
- **Obligation on the S2b PR:** for a name whose value comes from outside the file (`read NAME`, `NAME="$1"`, the environment), the reason of its `var` entry says why the value is never a path in this repository. The pin on the bindings does not show the source.
- Skip an absent `pkg:` or `anc:` node. Fail on a present one that does not ship.
- Put installer tests (D3.5, REQ-1.8) in `tests/framework/`, not in the check directory. No installer launch site exists there until S2a-3.

**To S2c.** Use `scan_prose`, and fail on every absent node. Wait for S2a-3 and S2b.

## 17. Conditions, rulings and open questions

The side of each condition follows the architect ruling of 2027-01-01. S2a-2 carries the §14 rows. S2a-1 has delivered C-11, C-25, C-26, C-29 and C-30. S2a-3 carries C-1, C-3, C-4, C-5 (c) to (f), C-6, C-7, C-13, C-14, C-16 and C-18 to C-22. S2c carries C-8, C-15 and C-17. The duty in TD-2542-S2a-1 §3.2 to carry C-18 to C-22 verbatim passes to TD-2542-S2a-3. Their text is in the combined design at `6798c6ab2`.

**Resolved questions** (architect, round 1, 2027-01-01):
- **TD-Q-1: yes.** `unset` with an expansion is not a whole-file disqualifier (§8.2.6).
- **TD-Q-2: yes.** The exact word `/dev/null` is no node (§8.2.4 step 4, §8.3.3).
- **TD-Q-3: drift stays.** A root name is bound to a bare anchor only, and no derived form counts (PY-49, PY-50). In the ship set the looser rule would remove one drift.

## 18. Known limits

These forms give no occurrence. Each was checked against the rules above, and none is hidden by a passing test.
- Text under a quoted heredoc delimiter, and single-quoted text outside a code string, is seen only through T1, T1-TOP, T4 and T6. T6 sees it only when the text ends in the name of a tracked script. So `'$SCRIPT_DIR/data.env'` stored in a variable gives nothing where it is stored. The same holds for a quoted heredoc or here-string that feeds a shell or Python: it is scanned as text, not as code. So does an escaped `\$`.
- A path built from pieces with no trigger, such as `"$A$B"` or `"/".join(["scripts", "data.json"])`.
- A bare directory or package name with no `/` or `.`: `cd scripts`, `-m scripts`, `import scripts` in shell text, `cwd="scripts"`.
- `"__file__"` as a string, and anchors that come from another module or from a container.
- A join onto an unknown Python base when no literal part is in `D`, such as `base / "data.json"`. A tainted value in `%`, `.format` or `/=` is seen only when the text ends in a script name.
- A word whose expansion has no `/` after it and whose literal text has no known directory, such as `"$NAME.sh"` or `"./$NAME.sh"`. A script name glued to an expansion with no slash (`"${D}x.sh"`, `f"{d}x.py"`) is the same case.
- A file name with no directory, when it is not a `.sh` or `.py` name, has no extension, or stands inside a longer text. So `run("bash x.sh", shell=True)` in Python gives nothing: messages and usage text make a test of each word useless there. The same holds for a script name that no tracked file has (`./gone.sh`).
- A command string for a program that is not in the table of §8.2.4, such as `ssh host "$c"`, and the long form `su --command "$c"`.
- A reference to a directory gives no node, so the files in it are not reported.
- A glob that hides the directory name itself, such as `scr*/data.env`.
- T4, T5 and the prose capture know only their fixed directory names.
- Assignments have no order or scope. An assignment on a branch that is not taken, and a value inherited from the environment, are not seen. Files that a script sources are not followed for values.
- A file that is sourced only through a variable, by a script that has no edge to it, is not in the library set. `$0` keeps resolving there.
- A `var` entry also clears later uses of the same name while its bindings are unchanged, and a binding such as `read NAME` does not show where the value comes from. ADR §11.1 defines the entry this way. The control is the human approval of the entry file (§16).
- Prose behind another root (`$ROOT/bin/x`, `<clone>/scripts/x.sh`, `../scripts/x.sh`) is not captured. The seed PR-31 requires the first.

## Human Review Required

RISK: HIGH. The extractor decides which missing files the completeness check can see. A reference that it drops silently would let an incomplete install pass. The code is in a protected directory and runs under a required check.
CONFIDENCE: MEDIUM. Every catalogue row and every mutation row was derived by following the rules in order, and precedence is total. Three things are less certain:
- the shell lexer is hand-written, and real scripts may use a form that no row covers. The failure mode is an `unparsable` or `unclassified` drift, or a §18 limit;
- the amount of real-tree drift is large before exceptions. S2b measures it and reduces it (§16);
- 51 new mutant runs raise the `ci` wall time. G-20 reports it.

BLAST RADIUS: no consumer file changes. S2b, S2c and S2a-3 build on these interfaces and on the `expect` form.

Change classification: **additive**. No code exists against the combined S2a-2 text, so no sign-off is orphaned. **Startup gap: no.**

Please look closely at §8.2.6 (which values are trusted), §10.8 (the four looser rows) and §18 (what the extractor does not see).
