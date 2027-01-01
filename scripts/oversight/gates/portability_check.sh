#!/usr/bin/env bash
# portability_check.sh — flag machine-specific absolute paths in source (blocking).
#
# Catches hardcoded developer home-directory paths embedded in source or config
# files — paths that silently break on any host other than the original author's.
#
# Matches:
#   /Users/<name>/...       macOS home dirs
#   /home/<name>/...        Linux home dirs (excludes /home/runner — CI is OK)
#   C:/Users/<name>/...     Windows home dirs (shown with forward slashes to avoid self-match)
#
# Scans Python, shell, TOML, ini, cfg files — broader than the portability_check.py
# validator (which scores risk) — this gate is the blocking Phase-1 check.
#
# Exit 0 = no machine-specific paths found. Exit 1 = found, or a path could not
# be checked. A folder that is not empty and not a submodule is refused. Empty
# folders, links to folders and submodules are left out by name.
#
# With --all or no selector, links named *.py, *.sh, *.toml, *.cfg or *.ini and
# every .venv folder and the top-level .git and node_modules are not read. A path
# given as an argument or in a diff that is or passes through a link is checked
# only if it ends at a file tracked in this repository, and is a finding otherwise.
#
# Usage: ./portability_check.sh file.py [file2.py ...]
#        ./portability_check.sh --diff <ref> | --step <n> | --staged | --all | --help
#
# Argument grammar shared with run_gates.sh and the other file-list gates —
# see scripts/oversight/lib/changeset.sh (#1759). Note the extension filter
# below applies only to the --all/no-selector full-project enumeration; an
# explicit/diff/step/staged changeset is scanned as-is, any extension
# (pre-existing asymmetry, kept — see the design's §11).

set -euo pipefail

_GATES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/oversight/gates/check_suspension.sh
source "$_GATES_DIR/check_suspension.sh"
is_suspended "portability" && { print_suspended "portability"; exit 0; }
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
    portability_check "$@" || exit $HOS_CHANGESET_EXIT
hos_changeset_summary portability_check

FILES=()
# INV-SELECTOR: switch on STATUS, never on ${#FILES[@]} (#1759).
case "$HOS_CHANGESET_STATUS" in
    empty)
        hos_changeset_not_checked portability_check
        exit $PASS
        ;;
    all|unscoped)
        # bash 3.2 (macOS default) has no `mapfile` — use a portable read loop.
        FILES=()
        # Through a file, so that a failure of find is seen.
        _list=$(mktemp "${TMPDIR:-/tmp}/portability_XXXXXX")
        # -prune, so that find never enters a folder that is left out.
        if ! find . -type d \( -path "*/.venv" -o -path ./.git -o -path ./node_modules \) -prune \
            -o -type f \( -name '*.py' -o -name '*.sh' -o -name '*.toml' -o -name '*.cfg' -o -name '*.ini' \) \
            -print0 > "$_list"; then
            echo "GATE FAIL: could not list every file — see the error above"
            rm -f "$_list"
            exit $FAIL
        fi
        while IFS= read -r -d '' _f; do
            [[ -n "$_f" ]] && FILES+=("$_f")
        done < "$_list"
        rm -f "$_list"
        ;;
    ok)
        FILES=("${HOS_CHANGESET_FILES[@]}")
        ;;
esac

if [[ ${#FILES[@]} -eq 0 ]]; then
    echo "portability_check: no files to check"
    exit $PASS
fi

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
        echo "portability_check: left out (${why}): $(_show "$f")"
        LEFT_OUT=$((LEFT_OUT + 1))
    fi
done

if [[ $LEFT_OUT -gt 0 && ${#READABLE[@]} -eq 0 && ${#REFUSED[@]} -eq 0 ]]; then
    hos_changeset_not_checked portability_check
    exit $PASS
fi

echo "=== portability check (machine-specific absolute paths) ==="

# /home/runner is excluded — GitHub Actions / standard CI runner paths are portable.
# Portable check via Python — grep -nEHP is not portable (BSD lacks -P, GNU treats -E/-P
# as conflicting, macOS always exits non-zero, silently passing this gate). CWE-697 fix.
# -I: never import from the repo being scanned (a planted re.py) (#2734).
# With no file, the script reads nothing and prints an empty line.
HITS=$(python3 -I - ${READABLE[@]+"${READABLE[@]}"} << 'PYEOF'
import re, sys
PAT = re.compile(
    r'/Users/[A-Za-z0-9._-]+/'
    r'|/home/(?!runner/)[A-Za-z0-9._-]+/'
    r'|[A-Za-z]:\\Users\\'
)
def printable(text, keep=""):
    # Text from the PR: a control character could start a line or erase a finding.
    return "".join(c if c.isprintable() or c in keep else "?" for c in text)

sys.stdout.reconfigure(errors='replace')
found = []
for p in sys.argv[1:]:
    name = printable(p)
    try:
        for i, line in enumerate(open(p, encoding='utf-8', errors='replace', newline='\n'), 1):
            # UTF-16 text, or a NUL inside a path, must not hide the path.
            line = line.replace('\0', '')
            if PAT.search(line):
                text = printable(line.rstrip(), keep='\t')
                found.append(f"{name}:{i}: {text}")
    except OSError as exc:
        found.append(f"{name}: cannot read this file ({exc.strerror}), so it was not checked")
print('\n'.join(found))
PYEOF
) || { echo "GATE FAIL: portability check script error (Python unavailable?)"; exit $FAIL; }

if [[ -n "$HITS" || ${#REFUSED[@]} -gt 0 ]]; then
    echo "GATE FAIL: machine-specific absolute path(s) found, or a path could not be checked"
    echo ""
    for msg in ${REFUSED[@]+"${REFUSED[@]}"}; do
        echo "$msg"
    done
    if [[ -n "$HITS" ]]; then
        echo "$HITS"
        echo ""
        echo "Use BASE_DIR / Path(__file__).parent / env vars instead of hardcoded home paths."
    fi
    exit $FAIL
fi

echo "GATE PASS: no machine-specific paths found"
exit $PASS
