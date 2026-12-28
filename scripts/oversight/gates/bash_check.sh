#!/usr/bin/env bash
# bash_check.sh — shell-portability invariant gate (blocking).
#
# Enforces two invariants for every *.sh file in the framework:
#
#   1. SHEBANG — must be #!/usr/bin/env bash or #!/bin/bash.
#      #!/bin/sh is rejected (POSIX sh, not bash). A leading
#      "# shellcheck shell=bash" with no shebang is allowed for
#      scripts intended to be sourced rather than executed.
#
#   2. BASH-3.2 UNSAFE — rejects known constructs that run on
#      Bash 4+ only and silently misbehave on macOS's default
#      Bash 3.2:
#        declare -A        associative arrays (Bash 4+)
#        mapfile           built-in (Bash 4+)
#        readarray         alias for mapfile (Bash 4+)
#        ${var^^}          case-upper (Bash 4+)
#        ${var,,}          case-lower (Bash 4+)
#      Comment lines that *mention* these constructs are exempt
#      (e.g. "no mapfile — bash 3.2" is a portability note), and so are
#      heredoc bodies. mapfile/readarray must end as a shell word, and
#      ${var^^} / ${var,,} after a backslash is literal text.
#
# A file that cannot be read is a finding, never a pass.
#
# Exit 0 = all checks pass. Exit 1 = one or more findings.
#
# Usage: ./bash_check.sh file.sh [file2.sh ...]
#        ./bash_check.sh --diff <ref> | --step <n> | --staged | --all | --help
#
# Argument grammar shared with run_gates.sh and the other file-list gates —
# see scripts/oversight/lib/changeset.sh (#1759).

set -euo pipefail

_GATES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/oversight/gates/check_suspension.sh
source "$_GATES_DIR/check_suspension.sh"
is_suspended "bash_check" && { print_suspended "bash_check"; exit 0; }
# shellcheck source=scripts/oversight/lib/changeset.sh
source "$_GATES_DIR/../lib/changeset.sh"

PASS=0
FAIL=1

hos_changeset_parse bash_check "$@" || exit $HOS_CHANGESET_EXIT
hos_changeset_summary bash_check

FILES=()
PROJECT_WIDE=false
# INV-SELECTOR: switch on STATUS, never on ${#FILES[@]} (#1759).
case "$HOS_CHANGESET_STATUS" in
    empty)
        hos_changeset_not_checked bash_check
        exit $PASS
        ;;
    all|unscoped)
        FILES=()
        while IFS= read -r _f; do
            [[ -n "$_f" ]] && FILES+=("$_f")
        done < <(find . -type f -name '*.sh' \
            -not -path "./.git/*" \
            -not -path "./.venv/*" \
            -not -path "./scripts/oversight/.venv/*" \
            -not -path "./node_modules/*")
        PROJECT_WIDE=true
        ;;
    ok)
        FILES=("${HOS_CHANGESET_FILES[@]}")
        ;;
esac

# Filter to *.sh — FILES may include non-.sh paths in explicit/diff/step/staged
# mode (run_gates.sh forwards the whole changeset to every gate).
SH_FILES=()
for f in ${FILES[@]+"${FILES[@]}"}; do
    [[ "${f##*.}" == "sh" ]] && SH_FILES+=("$f")
done

if [[ ${#SH_FILES[@]} -eq 0 ]]; then
    if $PROJECT_WIDE; then
        echo "bash_check: no .sh files to check"
    else
        hos_changeset_skip_kind bash_check ".sh" 0
    fi
    exit $PASS
fi

echo "=== bash portability check (shebang + Bash-3.2 safety) ==="

ERRORS=0
SHEBANG_FAILS=()
UNSAFE_HITS=()

for f in "${SH_FILES[@]}"; do
    [[ -f "$f" ]] || continue

    # ── 1. Shebang check ──────────────────────────────────────────────────────
    first_line="$(head -1 "$f" 2>/dev/null || true)"
    case "$first_line" in
        "#!/usr/bin/env bash"|"#!/bin/bash")
            # correct shebang — ok
            ;;
        "# shellcheck shell=bash")
            # sourced-only script with shellcheck directive — ok
            ;;
        "#!/"*)
            # some other shebang (#!/bin/sh, #!/usr/bin/env zsh, etc.)
            SHEBANG_FAILS+=("$f: non-bash shebang: $first_line")
            ERRORS=$((ERRORS + 1))
            ;;
        "")
            # empty first line or empty file — no shebang
            SHEBANG_FAILS+=("$f: no shebang (use #!/usr/bin/env bash or # shellcheck shell=bash for sourced scripts)")
            ERRORS=$((ERRORS + 1))
            ;;
        *)
            # comment or other non-shebang first line (no #!/) — warn
            SHEBANG_FAILS+=("$f: no shebang on line 1 (use #!/usr/bin/env bash or # shellcheck shell=bash for sourced scripts)")
            ERRORS=$((ERRORS + 1))
            ;;
    esac

    # ── 2. Bash-3.2 unsafe-construct check ───────────────────────────────────
    # Use Python for reliable regex + line-number reporting (portable; grep -nP
    # is not available on BSD without GNU grep).
    # The scanner strips heredoc content so patterns in bash heredocs (e.g.
    # Python strings inside << 'PYEOF' blocks) are not flagged as bash constructs.
    # -I: never import from the repo being scanned (a planted re.py) (#2734).
    hits=$(python3 -I - "$f" << 'PYSCAN'
import re, sys
path = sys.argv[1]

# Bash-4+-only constructs — name and description.
UNSAFE_DECL_A  = re.compile(r'^\s*declare\s+-[a-zA-Z]*A[a-zA-Z]*\b')
# The word must end as a shell word does, so prose such as mapfile/readarray is not a hit.
UNSAFE_MAPFILE = re.compile(r'(?<![#\w])(?:mapfile|readarray)(?=\s|$|[;)&|<>])')
UNSAFE_UPPER   = re.compile(r'(?<!\\)\$\{[a-zA-Z_][a-zA-Z0-9_]*\^\^')
UNSAFE_LOWER   = re.compile(r'(?<!\\)\$\{[a-zA-Z_][a-zA-Z0-9_]*,,')

# Heredoc open: << or <<- , an optional backslash or quote, then the marker.
# A here-string, with three < signs, is not one.
HEREDOC_START  = re.compile(r'''(?<!<)<<(?!<)-?\s*\\?['"]?([A-Za-z_][A-Za-z0-9_]*)''')
COMMENT_START  = re.compile(r'(^|\s)#')

def check_line(line):
    stripped = line.lstrip()
    if stripped.startswith('#'):
        return None  # comment — skip
    if UNSAFE_DECL_A.search(line):
        return 'declare -A (associative arrays require Bash 4+; use sorted lists or file-based lookup)'
    m = UNSAFE_MAPFILE.search(line)
    if m:
        kw = m.group()
        return f'{kw} (Bash 4+; use portable read loop)'
    if UNSAFE_UPPER.search(line):
        return '${var^^} case-upper (Bash 4+; use tr or awk)'
    if UNSAFE_LOWER.search(line):
        return '${var,,} case-lower (Bash 4+; use tr or awk)'
    return None

def heredoc_marker(line):
    # The closing marker of a heredoc that starts on this line, or None.
    m = HEREDOC_START.search(line)
    if not m:
        return None
    before = line[:m.start()]
    # Not a heredoc: a shift inside arithmetic, or text in a trailing comment.
    if before.rfind('((') > before.rfind('))') or COMMENT_START.search(before):
        return None
    return m.group(1)

try:
    lines = [raw.rstrip() for raw in open(path, errors='replace')]
except OSError as exc:
    print(f'  {path}: cannot read this file ({exc.strerror}), so it was not checked')
    sys.exit(0)

found = []

def check(first, last):
    for index in range(first, last):
        msg = check_line(lines[index])
        if msg:
            found.append(f'  {path}:{index + 1}: {msg}')
            found.append(f'    {lines[index]}')

# Heredoc bodies are skipped. The start may be false, for example << inside a
# string, so skipped lines are checked after all when the marker never closes
# or when another start with the same marker turns up among them.
end = None
unchecked = 0
for i, line in enumerate(lines):
    if end is None:
        check(i, i + 1)
        end = heredoc_marker(line)
        unchecked = i + 1
    elif line.strip() == end:
        end = None
    else:
        m = HEREDOC_START.search(line)
        if m and m.group(1) == end:
            check(unchecked, i + 1)
            unchecked = i + 1
if end is not None:
    check(unchecked, len(lines))
print('\n'.join(found))
PYSCAN
)
    if [[ -n "$hits" ]]; then
        UNSAFE_HITS+=("$hits")
        ERRORS=$((ERRORS + 1))
    fi
done

if [[ ${#SHEBANG_FAILS[@]} -gt 0 ]]; then
    echo ""
    echo "SHEBANG FINDINGS:"
    for msg in "${SHEBANG_FAILS[@]}"; do
        echo "  $msg"
    done
fi

if [[ ${#UNSAFE_HITS[@]} -gt 0 ]]; then
    echo ""
    echo "BASH-3.2 UNSAFE CONSTRUCTS:"
    for hit in "${UNSAFE_HITS[@]}"; do
        echo "$hit"
    done
    echo ""
    echo "See docs/SHELL-PORTABILITY.md for portable replacements."
fi

echo ""
if [[ $ERRORS -gt 0 ]]; then
    echo "GATE FAIL: $ERRORS file(s) with portability issue(s)"
    exit $FAIL
else
    echo "GATE PASS: ${#SH_FILES[@]} shell script(s) use bash shebang and Bash-3.2-safe constructs"
    exit $PASS
fi
