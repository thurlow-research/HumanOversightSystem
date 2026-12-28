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
# Exit 0 = no machine-specific paths found. Exit 1 = found, or a file could not
# be read.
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

hos_changeset_parse portability_check "$@" || exit $HOS_CHANGESET_EXIT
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
            rm -f "$_list"
            echo "GATE FAIL: could not list every file — see the error above"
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

echo "=== portability check (machine-specific absolute paths) ==="

# /home/runner is excluded — GitHub Actions / standard CI runner paths are portable.
# Portable check via Python — grep -nEHP is not portable (BSD lacks -P, GNU treats -E/-P
# as conflicting, macOS always exits non-zero, silently passing this gate). CWE-697 fix.
# -I: never import from the repo being scanned (a planted re.py) (#2734).
HITS=$(python3 -I - "${FILES[@]}" << 'PYEOF'
import re, sys
PAT = re.compile(
    r'/Users/[A-Za-z0-9._-]+/'
    r'|/home/(?!runner/)[A-Za-z0-9._-]+/'
    r'|[A-Za-z]:\\Users\\'
)
found = []
for p in sys.argv[1:]:
    # The name as printed: a control character in it must not start a new line.
    name = "".join(c if c.isprintable() else "?" for c in p)
    try:
        for i, line in enumerate(open(p, errors='replace'), 1):
            if PAT.search(line):
                found.append(f"{name}:{i}: {line.rstrip()}")
    except IsADirectoryError:
        pass
    except OSError as exc:
        found.append(f"{name}: cannot read this file ({exc.strerror}), so it was not checked")
print('\n'.join(found))
PYEOF
) || { echo "GATE FAIL: portability check script error (Python unavailable?)"; exit $FAIL; }

if [[ -n "$HITS" ]]; then
    echo "GATE FAIL: machine-specific absolute path(s) found, or a file could not be read"
    echo ""
    echo "$HITS"
    echo ""
    echo "Use BASE_DIR / Path(__file__).parent / env vars instead of hardcoded home paths."
    exit $FAIL
fi

echo "GATE PASS: no machine-specific paths found"
exit $PASS
