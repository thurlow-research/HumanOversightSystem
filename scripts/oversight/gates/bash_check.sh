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
#      The only text exempt is a line whose first non-blank character is "#"
#      (e.g. "no mapfile — bash 3.2" is a portability note), and only if the
#      line before it does not end in an odd number of backslashes. Heredoc text,
#      strings and trailing comments are checked like any other line.
#      The scanner is bash_check_scan.py.
#
# This is a line check, not a parser. It does NOT find: local -A, typeset -A,
# declare with -A after another option (declare -g -A), "cmd; declare -A", a
# name split across lines, ${1^^}, ${a[@]^^}, ${x^}, ${x,}, mapfile or readarray
# directly after an expansion ($1mapfile), a name in a brace expansion
# ({mapfile,-t,a}), or code on a "#" line inside a heredoc, or inside a string or
# expansion that spans lines. It does not check .bash files, files with an
# upper-case suffix (.SH) or scripts without an extension. With --all or no
# selector it also does not read links named *.sh, the top-level folders .git,
# .venv and node_modules, or scripts/oversight/.venv. A path given as an argument
# or in a diff that is or passes through a link is checked only if it ends at a
# file tracked in this repository, and is a finding otherwise.
#
# A path that cannot be read, or a folder that is not empty and not a submodule,
# is a finding. Empty folders, links to folders and submodules are left out by
# name.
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

# The --all file list is deleted after it is read, and by these traps on a
# signal. There is no EXIT trap: on bash 3.2 with set -u, an unbound variable
# makes the shell exit 0 when one is set, so an internal error would look like a
# pass. _list is set first so that set -u cannot fail in a trap.
_list=""
trap 'rm -f "$_list"; exit 129' HUP
trap 'rm -f "$_list"; exit 130' INT
trap 'rm -f "$_list"; exit 143' TERM

# A name from the PR, safe to print: control characters become "?".
_show() { printf '%s' "${1//[[:cntrl:]]/?}"; }

# Paths this gate reports as findings itself stay in the list.
hos_changeset_parse_keep "refuse-link refuse-dir refuse-unreadable" \
    bash_check "$@" || exit $HOS_CHANGESET_EXIT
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
        # Through a file, so that a failure of find is seen.
        _list=$(mktemp "${TMPDIR:-/tmp}/bash_check_XXXXXX")
        # -prune, so that find never enters a folder that is left out.
        if ! find . -type d \( -path ./.git -o -path ./.venv \
            -o -path ./scripts/oversight/.venv -o -path ./node_modules \) -prune \
            -o -type f -name '*.sh' -print0 > "$_list"; then
            echo "GATE FAIL: could not list every file — see the error above"
            rm -f "$_list"
            exit $FAIL
        fi
        while IFS= read -r -d '' _f; do
            [[ -n "$_f" ]] && FILES+=("$_f")
        done < "$_list"
        rm -f "$_list"
        PROJECT_WIDE=true
        ;;
    ok)
        FILES=("${HOS_CHANGESET_FILES[@]}")
        ;;
esac

# Sort every path before anything filters or opens it. What is not a readable
# file is left out or refused by name, never passed over (#2747).
READABLE=()
REFUSED=()
LEFT_OUT=0
for f in ${FILES[@]+"${FILES[@]}"}; do
    why=""
    case "$(hos_changeset_path_kind "$f")" in
        file) READABLE+=("$f") ;;
        skip-empty-dir) why="empty folder" ;;
        skip-dir-link) why="link to a folder" ;;
        skip-submodule) why="submodule" ;;
        refuse-dir) REFUSED+=("$(_show "$f"): is a directory; pass its files, or use --all") ;;
        refuse-link) REFUSED+=("$(_show "$f"): is or passes through a link that does not end at a file tracked in this repository, so it was not checked") ;;
        *) REFUSED+=("$(_show "$f"): cannot read this path, so it was not checked") ;;
    esac
    if [[ -n "$why" ]]; then
        echo "bash_check: left out (${why}): $(_show "$f")"
        LEFT_OUT=$((LEFT_OUT + 1))
    fi
done

if [[ $LEFT_OUT -gt 0 && ${#READABLE[@]} -eq 0 && ${#REFUSED[@]} -eq 0 ]]; then
    hos_changeset_not_checked bash_check
    exit $PASS
fi

# Filter to *.sh — FILES may include non-.sh paths in explicit/diff/step/staged
# mode (run_gates.sh forwards the whole changeset to every gate).
SH_FILES=()
for f in ${READABLE[@]+"${READABLE[@]}"}; do
    [[ "${f##*.}" == "sh" ]] && SH_FILES+=("$f")
done

if [[ ${#SH_FILES[@]} -eq 0 && ${#REFUSED[@]} -eq 0 ]]; then
    if $PROJECT_WIDE; then
        echo "bash_check: no .sh files to check"
    else
        hos_changeset_skip_kind bash_check ".sh" 0
    fi
    exit $PASS
fi

echo "=== bash portability check (shebang + Bash-3.2 safety) ==="

ERRORS=${#REFUSED[@]}
SHEBANG_FAILS=()
UNSAFE_HITS=()

for f in ${SH_FILES[@]+"${SH_FILES[@]}"}; do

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
            SHEBANG_FAILS+=("$(_show "$f"): non-bash shebang: $(_show "$first_line")")
            ERRORS=$((ERRORS + 1))
            ;;
        "")
            # empty first line or empty file — no shebang
            SHEBANG_FAILS+=("$(_show "$f"): no shebang (use #!/usr/bin/env bash or # shellcheck shell=bash for sourced scripts)")
            ERRORS=$((ERRORS + 1))
            ;;
        *)
            # comment or other non-shebang first line (no #!/) — warn
            SHEBANG_FAILS+=("$(_show "$f"): no shebang on line 1 (use #!/usr/bin/env bash or # shellcheck shell=bash for sourced scripts)")
            ERRORS=$((ERRORS + 1))
            ;;
    esac

    # ── 2. Bash-3.2 unsafe-construct check ───────────────────────────────────
    # Python gives reliable regex and line numbers (grep -nP is not available
    # on BSD). -I: never import from the repo being scanned (#2734).
    rc=0
    hits=$(python3 -I "$_GATES_DIR/bash_check_scan.py" "$f") || rc=$?
    if [[ $rc -ne 0 ]]; then
        echo "GATE FAIL: bash_check_scan.py exited ${rc} on $(_show "$f") — see the error above"
        exit $FAIL
    fi
    if [[ -n "$hits" ]]; then
        UNSAFE_HITS+=("$hits")
        ERRORS=$((ERRORS + 1))
    fi
done

if [[ ${#REFUSED[@]} -gt 0 ]]; then
    echo ""
    echo "NOT CHECKED:"
    for msg in "${REFUSED[@]}"; do
        echo "  $msg"
    done
fi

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
    echo "Text in heredocs and strings is checked too. If a hit is only text, reword it or move the embedded code to its own file."
    echo "See docs/SHELL-PORTABILITY.md for portable replacements."
fi

echo ""
if [[ $ERRORS -gt 0 ]]; then
    echo "GATE FAIL: $ERRORS problem(s) found, or path(s) not checked"
    exit $FAIL
else
    echo "GATE PASS: ${#SH_FILES[@]} shell script(s) use bash shebang and Bash-3.2-safe constructs"
    exit $PASS
fi
