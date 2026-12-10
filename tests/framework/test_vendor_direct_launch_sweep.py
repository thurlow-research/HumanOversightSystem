"""#2564 item 2 — static guard: no direct launch of `agy` or `codex` outside
`scripts/oversight/lib/vendor_invoke.sh`.

`vendor_invoke()` launches the vendors with credential names scrubbed from their
environment (#2429 S2), prompt on stdin, and a byte ceiling. A script that execs
`agy`/`codex` itself inherits the full environment (GH_TOKEN, the App PEM paths) and
skips the ceiling. `test_vendor_argv_sweep.py` catches the content-into-argv bug
class only; this catches ANY direct launch, so a new one fails here rather than
being found later.

Allowed without an entry: comments, `--version` probes, `command -v`/`which`
availability checks, message text inside quotes, JSON keys and string comparisons
(none of these is a command-position launch). Double-quoted command substitutions
(`"$(codex exec < "$f")"`, backticks inside double quotes) ARE command position and are
scanned; single-quoted text is inert apart from a `sh -c '...'` script. Everything else must be routed
through `vendor_invoke` or appear in `_ALLOWLIST` with a reason. The allowlist is
asserted for equality so a stale entry fails too.

KNOWN STATIC LIMIT: a launch through variable indirection (`"$AGY_BIN" ...`,
`$cmd ...`) is invisible to a line-based text scan and is not caught here. Also not
caught: `eval "agy ..."`-style indirection, an absolute-path launch (`/usr/bin/agy ...`),
and a quoted or escaped command name (`"agy" ...`, `\\agy ...`, `a"g"y ...`). The scan is
line-based, so a line that closes a string opened on a previous line can desync quote
pairing (e.g. `world" ; agy -p x ; echo "foo`) and hide a launch. An assignment prefix
whose value has a backslash-escaped space (`FOO=a\\ b agy ...`) is likewise not matched.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SCAN_DIRS = ("bin", "bootstrap", "scripts")
_EXCLUDED_PARTS = {".git", ".venv", "__pycache__", "node_modules"}
_PRIMITIVE = "scripts/oversight/lib/vendor_invoke.sh"

# Command position: start of line, a command-substitution/grouping opener, a
# separator, a case-arm `)`, or a keyword that introduces a command.
_START = r"(?:^|\$\(|[|&;`({!)]|\b(?:if|elif|while|until|then|do|else|time|coproc)\s)\s*"
# A wrapper that execs its argument list (the old validate_agents/validate_scripts
# shapes: `run_capped ... agy`, `sh -c 'exec codex exec'`).
_WRAP = r"\b(?:timeout|gtimeout|with_timeout|run_capped|env|nohup|exec|xargs|sudo|command|stdbuf)\b[^|&;#]*?\s"
# The vendor word must be followed by something a command takes (end of line, a
# flag, `exec`, a redirect/pipe/continuation, an expansion or a quote) — prose such
# as "(agy at 0.30" is not a launch.
# `VAR=value agy ...` — an assignment prefix does not change command position, so it
# is allowed after ANY `_START` (indent, keyword, `!`, backtick, `$(`, case-arm `)`).
# The value may not run into an unclosed `$(`/backtick (that is a command substitution
# whose words are arguments, e.g. `OUT=$(helper codex x)`), only a closed `$(...)`.
_ASSIGN = r"(?:[A-Za-z_]\w*=(?:[^\s(`]|\$\([^)]*\))*\s+)*"
_SHELL_LAUNCH = re.compile(
    rf"(?:{_START}{_ASSIGN}|{_WRAP})(?:agy|codex)(?=\s*$|\s+(?:-|exec\b|login\b|[<>|&;$\"'\\]))"
)
# String contents are message/JSON text, not commands — except the script handed
# to `sh -c '...'` (the old codex launch hid there, see _DASH_C) and command
# substitutions inside double quotes, both scanned on their own (see _blank_strings).
# A `bash -c "..."` / `sh -c '...'` script is code. POSIX single quotes have no
# escapes; double quotes honour backslash.
_DASH_C = re.compile(r"\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c\s+(?:\"((?:\\.|[^\"\\])*)\"|'([^']*)')")
_TRAILING_COMMENT = re.compile(r"\s#\s.*$")
_PY_LAUNCH = re.compile(
    r"(?:subprocess\.\w+|Popen|check_output|check_call|execv?p?)\(\s*\[\s*[\"'](?:agy|codex)[\"']"
)
# Availability probes: `agy --version`, `command -v agy`, `which agy`.
_VERSION_PROBE = re.compile(
    r"\b(?:agy|codex)\s+--version\b|\bcommand\s+-[vV]\s+(?:agy|codex)\b|\bwhich\s+(?:agy|codex)\b"
)

_SMOKE_REASON = (
    "machine-bootstrap smoke test run interactively by the operator: fixed literal "
    "prompt, no attacker-influenceable input, runs before vendor_invoke's "
    "preconditions are guaranteed; not a role session (#2564 AD-16.8 note; "
    "distinct from the §6.5 invoke_agent exemption)"
)

# (path, substring of the line, reason). Small and explicit on purpose.
_ALLOWLIST = (
    (
        "bootstrap/setup_clis.sh",
        'codex exec "Reply with exactly: OK"',
        _SMOKE_REASON,
    ),
    (
        "bootstrap/setup_clis.sh",
        'agy -p "Reply with exactly: OK"',
        _SMOKE_REASON,
    ),
    (
        "bootstrap/setup_clis.sh",
        "codex login",
        "vendor self-auth (login, login status): must reach the vendor's own credential store, "
        "so it cannot run under a scrubbed environment",
    ),
    (
        "bootstrap/setup_clis.sh",
        "agy || true",
        "interactive vendor self-auth (device-code): must reach the vendor's own credential store, "
        "so it cannot run under a scrubbed environment",
    ),
)


def _files():
    for d in _SCAN_DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.is_dir() or any(p in _EXCLUDED_PARTS for p in path.parts):
                continue
            if path.suffix in (".sh", ".py") or path.suffix == "":
                yield path


def _skip_single(s: str, i: int) -> int:
    """Index just past the single-quoted string opening at s[i] (no escapes)."""
    j = s.find("'", i + 1)
    return len(s) if j < 0 else j + 1


def _skip_backtick(s: str, k: int, limit: int = -1) -> int:
    """Index of the backtick closing the substitution opened at s[k]; -1 when
    unterminated (before `limit`, default end of s). Backslash escapes the next char,
    and quotes inside the body nest as in a fresh shell context."""
    limit = len(s) if limit < 0 else limit
    k += 1
    while k < limit:
        c = s[k]
        if c == "\\":
            k += 2
        elif c == "'":
            k = _skip_single(s, k)
        elif c == '"':
            k = _skip_double(s, k)
            if k < 0:
                return -1
        elif c == "`":
            return k
        else:
            k += 1
    return -1


def _skip_double(s: str, i: int) -> int:
    """Index just past the double-quoted string opening at s[i]; -1 when unterminated.
    Honours backslash and steps over nested `$( ... )` and backtick substitutions so a
    `"` inside one does not end the string."""
    k = i + 1
    while k < len(s):
        if s[k] == "\\":
            k += 2
        elif s.startswith("$(", k):
            end = _skip_paren(s, k + 2)
            if end >= len(s):
                return -1
            k = end + 1
        elif s[k] == "`":
            end = _skip_backtick(s, k)
            if end < 0:
                return -1
            k = end + 1
        elif s[k] == '"':
            return k + 1
        else:
            k += 1
    return -1


def _skip_paren(s: str, k: int) -> int:
    """Index of the `)` closing a `$(` whose body starts at s[k] (balanced, quote- and
    backtick-aware); len(s) when unterminated."""
    depth = 1
    while k < len(s):
        c = s[k]
        if c == "'":
            k = _skip_single(s, k)
            continue
        if c == '"':
            k = _skip_double(s, k)
            if k < 0:
                return len(s)
            continue
        if c == "`":
            k = _skip_backtick(s, k)
            if k < 0:
                return len(s)
            k += 1
            continue
        if c == "\\":
            k += 2
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return k
        k += 1
    return len(s)


def _blank_strings(s: str, payloads: list) -> str:
    """Return `s` with quoted strings emptied to "" and append to `payloads` every
    `$( ... )` / backtick command substitution found inside a double-quoted string
    (those run as commands even though they sit in quotes). Single-quoted text is
    inert. An unterminated quote (a multi-line string) is left as-is so a launch in
    it is still seen — the conservative direction for a security guard."""
    out = []
    i = 0
    bare_dollar = False  # the previous char is an unescaped `$`
    while i < len(s):
        c = s[i]
        was_dollar, bare_dollar = bare_dollar, False
        if c == "\\":
            out.append(s[i : i + 2])
            i += 2
        elif c == "'" and was_dollar:
            # ANSI-C `$'...'`: backslash escapes, so `\'` does not close it.
            j = i + 1
            while j < len(s) and s[j] != "'":
                j += 2 if s[j] == "\\" else 1
            if j >= len(s):
                out.append(s[i:])
                break
            out.append('""')
            i = j + 1
        elif c == "'":
            if s.find("'", i + 1) < 0:
                out.append(s[i:])
                break
            out.append('""')
            i = _skip_single(s, i)
        elif c == '"':
            j = _skip_double(s, i)
            if j < 0:
                out.append(s[i:])
                break
            k = i + 1
            while k < j - 1:
                if s[k] == "\\":
                    k += 2
                elif s.startswith("$(", k):
                    end = _skip_paren(s, k + 2)
                    payloads.append(s[k + 2 : end])
                    k = end + 1
                elif s[k] == "`":
                    end = _skip_backtick(s, k, j - 1)
                    payloads.append(s[k + 1 : end])
                    k = end + 1
                else:
                    k += 1
            out.append('""')
            i = j
        else:
            bare_dollar = c == "$" and not was_dollar  # `$$` is the PID
            out.append(c)
            i += 1
    return "".join(out)


def _shell_launch_in(text: str) -> bool:
    payloads: list = []
    blanked = _blank_strings(text, payloads)
    if _SHELL_LAUNCH.search(_TRAILING_COMMENT.sub("", blanked)):
        return True
    return any(_shell_launch_in(p) for p in payloads)


def _is_launch(line: str, is_python: bool) -> bool:
    if line.strip().startswith("#"):
        return False
    if is_python:
        return bool(_PY_LAUNCH.search(line))
    line = _VERSION_PROBE.sub("", line)
    if _shell_launch_in(line):
        return True
    return any(_shell_launch_in(m.group(1) or m.group(2) or "") for m in _DASH_C.finditer(line))


def _scan_text(text: str, is_python: bool):
    for lineno, line in enumerate(text.splitlines(), start=1):
        if _is_launch(line, is_python):
            yield lineno, line


def _all_hits():
    hits = []
    for path in _files():
        rel = str(path.relative_to(ROOT))
        if rel == _PRIMITIVE:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for lineno, line in _scan_text(text, path.suffix == ".py"):
            hits.append((rel, lineno, line.strip()))
    return hits


def _allowed(rel: str, line: str):
    return [e for e in _ALLOWLIST if e[0] == rel and e[1] in line]


def test_no_direct_agy_or_codex_launch_outside_vendor_invoke():
    offenders = [f"{rel}:{n}: {line}" for rel, n, line in _all_hits() if not _allowed(rel, line)]
    assert not offenders, (
        "direct agy/codex launch(es) outside vendor_invoke (#2564): "
        f"{offenders}. Route the call through vendor_invoke() in "
        f"{_PRIMITIVE} so credential names are scrubbed from the vendor's "
        "environment, or add a justified entry to _ALLOWLIST."
    )


def test_allowlist_has_no_stale_entries():
    hits = _all_hits()
    stale = [
        e for e in _ALLOWLIST if not any(rel == e[0] and e[1] in line for rel, _, line in hits)
    ]
    assert not stale, f"allowlist entries that no longer match any launch (remove them): {stale}"


def test_the_sweep_fires_on_direct_launch_shapes():
    """Guard the guard: pin that the scan catches the shapes it exists to catch."""
    must_fire = [
        "agy --sandbox < file",
        'agy --sandbox < "$f" > out',
        "codex exec",
        'result=$(codex exec < "$f")',
        # the pre-#2564 validate_agents.sh / validate_scripts.sh shapes
        'run_capped "$AI_REVIEW_TIMEOUT" "$outfile" agy --add-dir "$tmpdir" -p \\',
        'run_capped "$AI_REVIEW_TIMEOUT" "$outfile" sh -c \'exec codex exec < "$1"\' _ "$tmpfile" || rc=$?',
        'agy)   run_capped "$AI_REVIEW_TIMEOUT" "$out" agy --sandbox -p "$prompt" || rc=$? ;;',
        'codex) printf \'%s\' "$prompt" | run_capped "$AI_REVIEW_TIMEOUT" "$out" codex exec || rc=$? ;;',
        "if ! agy --sandbox; then",
        "timeout 60 codex exec",
        "env FOO=1 agy",
        # piped stdin, separator-chained and wrapper/prefix forms
        "printf '%s' \"$p\" | agy --sandbox",
        'echo x; agy -p "hi"',
        'echo "$p" | codex exec',
        "command agy --sandbox < f",
        "stdbuf -oL agy --sandbox",
        "stdbuf -o0 -e0 codex exec < f",
        "FOO=1 BAR=2 agy --sandbox < f",
        'x=$(GH_TOKEN=y codex exec < "$f")',
        # launches inside a double-/single-quoted shell -c script
        'bash -c "agy --sandbox < $f"',
        'sh -c "codex exec < $f"',
        "bash -lc 'agy --sandbox < f'",
        # command substitution inside double quotes still runs (#2564 bounce F1)
        'result="$(codex exec < "$f")"',
        'out="$(agy --sandbox < file)"',
        'x="`codex exec < f`"',
        'echo "$(GH_TOKEN=y agy -p hi)"',
        # second review: backtick bodies in double quotes nest their own quotes
        "echo \"a `echo '\"'`\" && codex exec < f && echo 'done'",
        'echo "start; agy -p hi\\"',
        'echo "start; agy -p hi $(echo "',
        # ANSI-C quoting: `\'` does not close $'...'
        "echo $'\\''; agy -p x; echo $'\\''",
        "echo $'\\'' && codex exec < f && echo '$'",
        # an unterminated $'...' stays scanned (multi-line string, conservative)
        "echo $'abc; agy -p x",
        # an escaped `\$` is not a `$'` opener: `'\'` is a plain single-quoted string
        "echo \\$'\\'; agy -p x; echo 'x'",
        # `$$` is the PID: its second `$` is not an ANSI-C opener
        "echo $$'\\'; agy -p x; echo '",
        # case-arm command position, elif and coproc
        "x) agy --sandbox < f ;;",
        "*) codex exec < f ;;",
        "elif agy -p x; then",
        "coproc agy -p x",
        # an assignment prefix after ANY command position (PR #2624 bounce F1)
        '    GH_TOKEN=foo agy --sandbox < "$f"',
        '\tFOO=1 codex exec < "$f"',
        "    FOO=1 BAR=2 agy --sandbox < f",
        "then FOO=1 agy --sandbox",
        "do GH_TOKEN=x codex exec < f",
        "elif FOO=1 agy -p x; then",
        "else FOO=1 codex exec",
        "while FOO=1 agy -p x; do",
        "until FOO=1 codex exec; do",
        "time FOO=1 agy -p x",
        "coproc FOO=1 codex exec",
        "if ! FOO=1 agy --sandbox; then",
        "! FOO=1 agy -p x",
        "x=`FOO=1 codex exec < f`",
        "x=$( FOO=1 agy -p hi)",
        "x) FOO=1 agy -p x ;;",
        "FOO=$(date) agy -p x",
        'FOO="a b" agy -p x',
        "FOO='a b' codex exec",
        # assignment-name / value / separator shapes (mutant pins, PR #2624 bounce F1)
        "x=1 agy -p x",
        "_FOO=1 agy -p x",
        "A=1 codex exec",
        "FOO= agy -p x",
        "FOO=1\tagy -p x",
        "FOO=a$(date)b agy -p x",
        "FOO=a$()b agy -p x",
        "FOO=${v:-)} agy -p x",
    ]
    for line in must_fire:
        assert _is_launch(line, False), f"sweep no longer catches {line!r}"
    assert _is_launch('subprocess.run(["agy", "--sandbox"], input=p)', True)
    assert _is_launch("subprocess.Popen(['codex', 'exec'])", True)


def test_the_sweep_ignores_non_launches():
    """And must not false-positive on the legitimate forms."""
    must_not_fire = [
        'vendor_invoke agy "$AI_REVIEW_TIMEOUT" "$prompt_file" "$stdout_file" --add-dir "$d"',
        'if vendor_invoke codex "$T" "$p" "$o"; then',
        "command -v agy &>/dev/null && AGY_AVAILABLE=true || true",
        "command -v codex >/dev/null 2>&1",
        "which agy",
        'check "agy"     false agy --version',
        'skip "agy present ($(agy --version 2>/dev/null | head -1))"',
        '    echo "ERROR: score is MEDIUM+ (agy required) but agy is unavailable" >&2',
        "# agy --sandbox is documented here",
        '[[ "$REVIEWER" == "agy" ]] && x=1',
        "        --skip-agy)     SKIP_AGY=true;    shift ;;",
        "        agy|codex) continue ;;",
        'REVIEWER="agy"   # agy | codex',
        'result=\'{"reviewer":"agy","error":"agy invocation failed"}\'',
        # quoted prose inside a substitution, and mixed quoting, are inert
        "echo \"$(printf 'agy is down')\"",
        "echo 'it'\"'\"'s agy'",
        'echo "a `printf "agy is down"` b"',
        'echo "a `printf "x"` b"',
        "echo \"a `printf 'agy is down'` b\"",
        # case arms and prose stay inert
        "x) echo agy is down ;;",
        "(agy at 0.30)",
        'echo "(agy at 0.30)"',
        "echo $'it\\'s agy; agy -p x'",
        # assignments that merely mention a vendor word are not launches
        "    REVIEWER=agy",
        "  x=1 echo agy is down",
        "then FOO=agy",
        "    VENDOR=codex; echo done",
        'CODEX_OUT=$(sample_invoke_failure_json codex "${sha:0:8}")',
        "OUT=`helper agy -p x`",
        "FOO=1 echo agy -p x",
        "foo:bar agy -p x",
    ]
    for line in must_not_fire:
        assert not _is_launch(line, False), f"sweep false-positives on {line!r}"
    assert not _is_launch('return ["agy"]', True)
    assert not _is_launch('VENDORSETS = ("none", "agy", "agy+codex")', True)


def test_scanner_helpers_pin_quote_and_paren_boundaries():
    """Unit pins for the string scanner itself (mutation-hardening, #2564 bounce delta)."""
    # single quotes: no escapes, index lands just past the closing quote
    assert _skip_single("'ab' c", 0) == 4
    assert _skip_single("'a\\' b'", 0) == 4
    assert _skip_single("'open", 0) == len("'open")
    # double quotes: backslash escapes, and a nested $( ) hides its inner quotes
    assert _skip_double('"a\\"b" t', 0) == len('"a\\"b"')
    nested = '"$(echo "a")"'
    assert _skip_double(nested + " tail", 0) == len(nested)
    # backtick bodies nest quotes; an escaped backtick is literal
    bt = '"a `echo \'"\'` b"'
    assert _skip_double(bt + " tail", 0) == len(bt)
    assert _skip_double('"a \\`b" t', 0) == len('"a \\`b"')
    # unterminated -> -1 (plain, escaped final quote, open $( , open backtick)
    assert _skip_double('"open', 0) == -1
    assert _skip_double('"open\\"', 0) == -1
    assert _skip_double('"open $(echo "', 0) == -1
    assert _skip_double('"open `echo', 0) == -1
    # backtick body scanner: closing index, nested quotes, escapes, bound, unterminated
    assert _skip_backtick("`ab` c", 0) == 3
    assert _skip_backtick("`a'`'b` c", 0) == 6
    assert _skip_backtick('`a" "b` c', 0) == 6
    assert _skip_backtick("`a\\`b` c", 0) == 5
    assert _skip_backtick("`ab` c", 0, 3) == -1
    assert _skip_backtick("`ab", 0) == -1
    assert _skip_backtick('`a"b', 0) == -1
    # a backtick inside a nested double quote does not close the outer substitution
    assert _skip_backtick('`a "`x`" b` c', 0) == 10
    # $( ) body scanner: balanced, quote-aware, len(s) when unterminated
    assert _skip_paren("echo a) tail", 0) == 6
    assert _skip_paren("a (b) c) d", 0) == 7
    assert _skip_paren("echo ')' x) y", 0) == 10
    assert _skip_paren('echo ")" x) y', 0) == 10
    assert _skip_paren("echo a", 0) == len("echo a")
    assert _skip_paren("echo `)` x) y", 0) == 10
    assert _skip_paren('echo "', 0) == len('echo "')
    assert _skip_paren("echo `a", 0) == len("echo `a")


def test_blank_strings_extracts_payloads_and_blanks_text():
    payloads: list = []
    assert _blank_strings("echo 'agy -p x' \"codex exec\"", payloads) == 'echo "" ""'
    assert payloads == []
    payloads = []
    assert _blank_strings('x="$(a (b) c)" y', payloads) == 'x="" y'
    assert payloads == ["a (b) c"]
    payloads = []
    assert _blank_strings('x="`b c`" y', payloads) == 'x="" y'
    assert payloads == ["b c"]
    # an unterminated quote is left as-is (conservative for a security guard)
    assert _blank_strings("echo 'x; agy -p y", []) == "echo 'x; agy -p y"
    assert _blank_strings('echo "x; agy -p y', []) == 'echo "x; agy -p y'


def test_sweep_scanner_edge_shapes():
    # unterminated (multi-line) quotes still expose a launch on the line
    assert _is_launch('echo "start; agy -p hi', False)
    assert _is_launch("echo 'start; agy -p hi", False)
    # an escaped quote outside a string does not open one
    assert _is_launch("echo \\'; agy -p x; echo \\'", False)
    # unterminated backtick inside a closed double string runs to the closing quote
    assert _is_launch('x="`codex exec"', False)
    # quoted text is inert, and a closed backtick does not leak its tail as a command
    assert not _is_launch("echo 'x; agy -p y'", False)
    assert not _is_launch('echo "x; agy -p y"', False)
    assert not _is_launch('echo "`date` agy -p hi"', False)
