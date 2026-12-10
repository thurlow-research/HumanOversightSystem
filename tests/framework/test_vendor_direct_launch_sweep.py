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
(none of these is a command-position launch). Everything else must be routed
through `vendor_invoke` or appear in `_ALLOWLIST` with a reason. The allowlist is
asserted for equality so a stale entry fails too.

KNOWN STATIC LIMIT: a launch through variable indirection (`"$AGY_BIN" ...`,
`$cmd ...`) is invisible to a line-based text scan and is not caught here.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SCAN_DIRS = ("bin", "bootstrap", "scripts")
_EXCLUDED_PARTS = {".git", ".venv", "__pycache__", "node_modules"}
_PRIMITIVE = "scripts/oversight/lib/vendor_invoke.sh"

# Command position: start of line, a command-substitution/grouping opener, a
# separator, or a keyword that introduces a command.
_START = r"(?:^|\$\(|[|&;`({!]|\b(?:if|while|until|then|do|else|time)\s)\s*"
# A wrapper that execs its argument list (the old validate_agents/validate_scripts
# shapes: `run_capped ... agy`, `sh -c 'exec codex exec'`).
_WRAP = r"\b(?:timeout|gtimeout|with_timeout|run_capped|env|nohup|exec|xargs|sudo|command|stdbuf)\b[^|&;#]*?\s"
# The vendor word must be followed by something a command takes (end of line, a
# flag, `exec`, a redirect/pipe/continuation, an expansion or a quote) — prose such
# as "(agy at 0.30" is not a launch.
# `VAR=value agy ...` — an assignment prefix does not change command position.
_ASSIGN = r"(?:^|[|&;({]\s*)(?:[A-Za-z_]\w*=\S*\s+)+"
_SHELL_LAUNCH = re.compile(
    rf"(?:{_START}|{_WRAP}|{_ASSIGN})(?:agy|codex)(?=\s*$|\s+(?:-|exec\b|login\b|[<>|&;$\"'\\]))"
)
# String contents are message/JSON text, not commands — except the script handed
# to `sh -c '...'`, which is exactly where the old codex launch hid (see _DASH_C).
_QUOTED = re.compile(r"([\"'])(?:\\.|(?!\1).)*\1")
# A `bash -c "..."` / `sh -c '...'` script is code, so it is scanned on its own.
_DASH_C = re.compile(r"\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c\s+([\"'])((?:\\.|(?!\1).)*)\1")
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


def _is_launch(line: str, is_python: bool) -> bool:
    if line.strip().startswith("#"):
        return False
    if is_python:
        return bool(_PY_LAUNCH.search(line))
    line = _VERSION_PROBE.sub("", line)
    payloads = [m.group(2) for m in _DASH_C.finditer(line)]
    stripped = _TRAILING_COMMENT.sub("", _QUOTED.sub('""', line))
    if _SHELL_LAUNCH.search(stripped):
        return True
    return any(_SHELL_LAUNCH.search(_QUOTED.sub('""', p)) for p in payloads)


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
    ]
    for line in must_not_fire:
        assert not _is_launch(line, False), f"sweep false-positives on {line!r}"
    assert not _is_launch('return ["agy"]', True)
    assert not _is_launch('VENDORSETS = ("none", "agy", "agy+codex")', True)
