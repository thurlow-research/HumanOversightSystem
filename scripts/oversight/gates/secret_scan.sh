#!/usr/bin/env bash
# secret_scan.sh — hardcoded secret detection gate (blocking).
#
# Uses detect-secrets to find potential credentials, API keys, tokens, and
# other secrets that should never be committed. Checks both staged files and
# the provided file list.
#
# Exit 0 = no secrets found, or NOT CHECKED (nothing to scan). Exit 1 =
# potential secrets detected, or some input could not be read.
#
# git stores a symlink's target as its content, so a link is scanned as that
# text. What it points to is not read through the link.
#
# Usage: ./secret_scan.sh file.py [file2.py ...]
#        ./secret_scan.sh --diff <ref> | --step <n> | --staged | --all | --help
#
# Argument grammar shared with run_gates.sh and the other file-list gates —
# see scripts/oversight/lib/changeset.sh (#1759). This gate's own --staged
# mode (invoked directly, not runner-mediated) still applies its local
# 9-extension filter below — Ruling C, deferred divergence recorded as D1 in
# the design: the runner's own --staged resolves the full staged list with no
# filter, so `run_gates.sh --staged` and `secret_scan.sh --staged` can
# legitimately scan different sets until that follow-up lands.

set -euo pipefail

# Temp files this script creates; removed on every exit path, including a kill
# (#2054 S3). The TERM/INT/HUP handlers turn a signal into an exit so the EXIT
# trap runs.
_TMP_CLEANUP=()
_cleanup_tmp() { [[ ${#_TMP_CLEANUP[@]} -gt 0 ]] && rm -rf "${_TMP_CLEANUP[@]}"; return 0; }
trap _cleanup_tmp EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM


_GATES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/oversight/gates/check_suspension.sh
source "$_GATES_DIR/check_suspension.sh"
is_suspended "secrets" && { print_suspended "secrets"; exit 0; }

# detect-secrets and PyYAML live in the oversight venv, not on the bare PATH.
# Without this, `command -v detect-secrets` fails on a clean machine and the gate
# silently downgrades to the weak grep fallback. (HOS#102)
# shellcheck source=scripts/oversight/ensure_venv.sh
source "$_GATES_DIR/../ensure_venv.sh"
# shellcheck source=scripts/oversight/lib/changeset.sh
source "$_GATES_DIR/../lib/changeset.sh"

hos_changeset_parse secret_scan "$@" || exit $HOS_CHANGESET_EXIT
hos_changeset_summary secret_scan

# A name from the PR, safe to print: control characters become "?".
_show() { printf '%s' "${1//[[:cntrl:]]/?}"; }

_list_failed() {
    echo "GATE FAIL: could not list every file — see the error above"
    exit 1
}

FILES=()
LINKS=()
# INV-SELECTOR: switch on STATUS, never on ${#FILES[@]} (#1759).
case "$HOS_CHANGESET_STATUS" in
    empty)
        # A changeset of broken links only is "empty", but has link text to scan.
        if [[ ${#HOS_CHANGESET_BROKEN_LINKS[@]} -eq 0 ]]; then
            hos_changeset_not_checked secret_scan
            exit 0
        fi
        LINKS=("${HOS_CHANGESET_BROKEN_LINKS[@]}")
        ;;
    all|unscoped)
        if [[ "$HOS_CHANGESET_STATUS" == "unscoped" ]]; then
            # No files specified (or --all) and --staged not set: default to
            # scanning the whole project rather than printing "No files to
            # scan" and recording GATE PASS — a no-op pass is indistinguishable
            # from a real pass, so hardcoded secrets would go undetected yet
            # the gate would exit 0. Mirrors lint_check.sh. The extension set
            # matches the --staged filter below. (#976, #1571)
            echo "secret_scan: no files specified — defaulting to full project scan"
        fi
        FILES=()
        # Through a file, so that a failure of find is seen.
        _list=$(mktemp "${TMPDIR:-/tmp}/secret_scan_XXXXXX")
        _TMP_CLEANUP+=("$_list")
        # -prune, so that find never enters a folder that is left out.
        find . -type d \( -path ./.venv -o -path ./scripts/oversight/.venv -o -path ./.git \) -prune \
            -o -type f \( -name "*.py" -o -name "*.txt" -o -name "*.yaml" -o -name "*.yml" \
               -o -name "*.json" -o -name "*.env" -o -name "*.cfg" -o -name "*.ini" \
               -o -name "*.sh" \) -print0 > "$_list" || _list_failed
        while IFS= read -r -d '' line; do FILES+=("$line"); done < "$_list"
        find . -type d \( -path ./.venv -o -path ./scripts/oversight/.venv -o -path ./.git \
            -o -path ./node_modules \) -prune -o -type l -print0 > "$_list" || _list_failed
        while IFS= read -r -d '' line; do LINKS+=("$line"); done < "$_list"
        rm -f "$_list"
        ;;
    ok)
        # A link leaves the file list here, before the --staged suffix filter.
        for f in "${HOS_CHANGESET_FILES[@]}"; do
            if [[ -L "$f" ]]; then LINKS+=("$f"); else FILES+=("$f"); fi
        done
        LINKS+=(${HOS_CHANGESET_BROKEN_LINKS[@]+"${HOS_CHANGESET_BROKEN_LINKS[@]}"})
        if [[ "$HOS_CHANGESET_MODE" == "staged" ]]; then
            # Ruling C: this gate's own --staged extension filter, preserved.
            STAGED_FILTERED=()
            for f in ${FILES[@]+"${FILES[@]}"}; do
                case "$f" in
                    *.py|*.txt|*.yaml|*.yml|*.json|*.env|*.cfg|*.ini|*.sh)
                        STAGED_FILTERED+=("$f") ;;
                esac
            done
            FILES=(${STAGED_FILTERED[@]+"${STAGED_FILTERED[@]}"})
        fi
        ;;
esac

# ── Known-benign high-entropy shapes: one policy, two mechanisms ────────────
#
# Some committed artifacts carry hex fingerprints BY DESIGN, and detect-secrets
# reports every one as a Hex High Entropy String. Both cases below are the same
# policy — "a fingerprint the pipeline itself writes and verifies is not a
# secret" — and the mechanism differs only by how much coverage the exemption
# costs.
#
#   1. WHOLE-FILE SKIP (#1572) — scripts/framework/validation-stamps/*.stamp.
#      A stamp is a handful of short, fixed fields built around a 64-hex
#      content fingerprint (verified by check_validation_current.sh). Skipping
#      the file forgoes almost no coverage, so the cheap mechanism is
#      proportionate. Skipped regardless of how it arrived (explicit CI args,
#      --staged, or the full-project default), since CI passes changed files
#      explicitly and bypasses the extension filters above.
#
#   2. FINDING-LEVEL SUPPRESSION (#1754) — signoffs/validators/*/summary.json.
#      This artifact is REQUIRED (overseer.md step 3b fail-closes to
#      HUMAN_REQUIRED without it) and its 40-hex `head_sha` is checked against
#      the artifact commit's parent — so the gate was failing on a file the
#      pipeline demands, and had been for as long as one has been on `main`.
#      A whole-file skip is NOT proportionate here: the artifact runs to ~2,000
#      lines and quotes file paths and code evidence from the changeset, which
#      is exactly where a real credential could land. So the file stays in the
#      scan and only the specific benign finding is dropped — see
#      scripts/oversight/secret_scan_logic.py, which requires the path, the
#      detector type AND the flagged line's shape to match before suppressing,
#      and prints every suppression it makes.
PRE_STAMP_COUNT=${#FILES[@]}
FILTERED_FILES=()
# An empty directory (a submodule that is not checked out) is left out and
# counted: given one, detect-secrets can drop non-ASCII names (#2734).
DIR_COUNT=0
# FOUND and UNREAD both fail the gate; the last lines say which it was.
FOUND=0
UNREAD=0
PLAIN_FILES=()
DIRS=()
if [[ ${#FILES[@]} -gt 0 ]]; then
    for f in "${FILES[@]}"; do
        if [[ "$f" == scripts/framework/validation-stamps/*.stamp ]]; then
            continue
        fi
        names=""
        if [[ ( ! -f "$f" && ! -d "$f" ) || ( -f "$f" && ! -r "$f" ) || ( -d "$f" && ! ( -r "$f" && -x "$f" ) ) ]] \
            || { [[ -d "$f" ]] && ! names=$(ls -qA -- "$f"); }; then
            echo "secret_scan: cannot read $(_show "$f"), so it was not scanned"
            UNREAD=1
            continue
        fi
        if [[ -d "$f" ]]; then
            if [[ -z "$names" ]]; then
                DIR_COUNT=$((DIR_COUNT + 1))
                continue
            fi
            DIRS+=("$f")
        else
            PLAIN_FILES+=("$f")
        fi
        FILTERED_FILES+=("$f")
    done
fi
FILES=("${FILTERED_FILES[@]+"${FILTERED_FILES[@]}"}")

# Why there is nothing to report a pass on, or empty.
NOT_CHECKED=""
if [[ ${#FILES[@]} -eq 0 && ${#LINKS[@]} -eq 0 ]]; then
    if [[ $DIR_COUNT -gt 0 ]]; then
        NOT_CHECKED="no scannable file(s): ${DIR_COUNT} supplied path(s) are empty directories; nothing was scanned"
    elif [[ "$PRE_STAMP_COUNT" -gt 0 ]]; then
        NOT_CHECKED="all ${PRE_STAMP_COUNT} supplied file(s) are stamp-exempt; nothing was scanned"
    else
        NOT_CHECKED="no scannable file(s) resolved; nothing was scanned"
    fi
elif [[ $DIR_COUNT -gt 0 ]]; then
    echo "secret_scan: left out ${DIR_COUNT} supplied path(s): empty directories"
fi

# Stand-ins for what detect-secrets cannot read in place go in a folder of
# their own: link targets (one file per link) and, below, non-UTF-8 files.
COPY_DIR=""
_make_copy_dir() {
    [[ -z "$COPY_DIR" ]] || return 0
    COPY_DIR=$(mktemp -d "${TMPDIR:-/tmp}/detect_secrets_copies_XXXXXX")
    _TMP_CLEANUP+=("$COPY_DIR")
}
LINK_STANDINS=()
if [[ ${#LINKS[@]} -gt 0 ]]; then
    _make_copy_dir
    for l in "${LINKS[@]}"; do
        if ! target=$(readlink -- "$l"); then
            echo "secret_scan: cannot read the link $(_show "$l"), so it was not scanned"
            UNREAD=1
            target=""
        fi
        # A file for each link, so that no target changes how another is read.
        # The prefix stops INI parsing. detect-secrets silently skips a file
        # that is not valid text.
        standin="link-${#LINK_STANDINS[@]}.txt"
        LINK_STANDINS+=("$standin")
        printf 'link %s\n' "$target" | LC_ALL=C tr '\r\200-\377' ' ' > "$COPY_DIR/$standin"
    done
fi

GATE_TIMEOUT="${GATE_TIMEOUT:-60}"
GATE_RETRIES="${GATE_RETRIES:-2}"

# Resolve detect-secrets: prefer the oversight venv, fall back to PATH. Same for
# the JSON-parsing interpreter ($OVERSIGHT_PYTHON has stdlib json; bare python3
# may not exist or may be PEP-668-empty). (HOS#102)
# HOS_DETECT_SECRETS_BIN (Ruling H) overrides the resolution below — off by
# default, inert in the real pipeline, present only so a test can point this
# gate at a stub binary and pin the AC-4 defence-in-depth branch below.
DETECT_SECRETS=""
if [[ -n "${HOS_DETECT_SECRETS_BIN:-}" ]]; then
    DETECT_SECRETS="$HOS_DETECT_SECRETS_BIN"
elif [[ -x "$VENV_BIN/detect-secrets" ]]; then
    DETECT_SECRETS="$VENV_BIN/detect-secrets"
elif command -v detect-secrets &>/dev/null; then
    DETECT_SECRETS="$(command -v detect-secrets)"
fi
# A relative path would be lost by the cd before a stand-in scan.
case "$DETECT_SECRETS" in
    /*) ;;
    */*) DETECT_SECRETS="$PWD/$DETECT_SECRETS" ;;
esac
PARSE_PY="${OVERSIGHT_PYTHON:-python3}"

_found_message() {
    echo "GATE FAIL: potential secrets detected — review and remove before commit"
}

# _scan_list <directory to run in> <path> ...
# Runs detect-secrets on the list and filters the result. Sets FOUND or UNREAD;
# exits the gate if detect-secrets itself does not complete.
_scan_list() {
    DS_CWD="$1"; shift
    DS_PATHS=("$@")
    DS_TMP=$(mktemp "${TMPDIR:-/tmp}/detect_secrets_XXXXXX")
    _TMP_CLEANUP+=("$DS_TMP")
    # DS_LAST_RC records the most recent attempt's exit code so a
    # retry-exhaustion failure can tell "detect-secrets rejected its
    # arguments" (exit 2 — a usage error) apart from genuine flakiness
    # (AC-4 defence-in-depth, Ruling H). Bad argv can no longer reach the
    # tool at all now that C1 resolves the changeset first (AC-4 primary);
    # this branch exists so a broken $HOS_DETECT_SECRETS_BIN still reads
    # correctly rather than as a retry-exhaustion mystery.
    DS_LAST_RC=0
    if ! run_with_retry "detect-secrets" "$GATE_RETRIES" "true" _run_detect_secrets; then
        if [[ "$DS_LAST_RC" -eq 2 ]]; then
            echo "GATE FAIL: detect-secrets rejected its arguments (exit 2 — a usage error, not tool flakiness). Nothing was scanned; do not retry."
        else
            echo "GATE FAIL: detect-secrets did not complete after retries"
        fi
        rm -f "$DS_TMP"
        if [[ $FOUND -ne 0 ]]; then _found_message; fi
        exit 1
    fi
    BASELINE=$(cat "$DS_TMP"); rm -f "$DS_TMP"
    # Counting, reporting and known-benign-shape suppression live in a named,
    # unit-testable module (#314 policy: logic in Python, shell for launch).
    # The shell still decides pass/fail, from the module's exit status.
    #
    # Exit 2 = the scan output could not be parsed. That used to be
    # `|| echo "0"` — an unreadable scan counted zero secrets and the gate
    # PASSED, the same report-success-having-checked-nothing shape #1750 and
    # #1759 are about. It is now a gate failure.
    SCAN_FILTER="$_GATES_DIR/../secret_scan_logic.py"
    SCAN_STATUS=0
    REPORT=$(echo "$BASELINE" | PYTHONSAFEPATH=1 "$PARSE_PY" "$SCAN_FILTER" filter) || SCAN_STATUS=$?
    while IFS= read -r line; do
        # A finding on a stand-in is reported under what it stands for.
        if [[ "$DS_CWD" != "." ]]; then
            if [[ "$line" =~ ^\ \ link-([0-9]+)\.txt:[0-9]+(\ .*)$ ]]; then
                line="  target of link $(_show "${LINKS[${BASH_REMATCH[1]}]}")${BASH_REMATCH[2]}"
            elif [[ "$line" =~ ^\ \ ([0-9]+)(\.[A-Za-z0-9_]+)?:([0-9]+)(\ .*)$ ]]; then
                line="  $(_show "${COPY_SOURCES[${BASH_REMATCH[1]}]}"):${BASH_REMATCH[3]}${BASH_REMATCH[4]}"
            fi
        fi
        printf '%s\n' "$line"
    done <<< "$REPORT"
    case "$SCAN_STATUS" in
        0) ;;
        1) FOUND=1 ;;
        *) UNREAD=1 ;;
    esac
}

# Reads NUL-delimited names; writes a kind and the name for each, NUL-delimited:
# u = scan in place, t = scan a copy (not UTF-8, or holds a NUL byte).
_ENCODING_PY='
import codecs, os, sys
for name in sys.stdin.buffer.read().split(b"\0")[:-1]:
    kind = b"u"
    if os.path.isfile(name):
        decoder = codecs.getincrementaldecoder("utf-8")()
        with open(name, "rb") as handle:
            while kind == b"u":
                chunk = handle.read(65536)
                try:
                    decoder.decode(chunk, not chunk)
                except UnicodeDecodeError:
                    kind = b"t"
                if b"\0" in chunk:
                    kind = b"t"
                if not chunk:
                    break
    sys.stdout.buffer.write(kind + b"\0" + name + b"\0")
'

# detect-secrets silently skips a file that is not valid UTF-8, and a NUL byte
# hides a match. Takes such files out of PLAIN_FILES and scans a copy with the
# NULs deleted (so UTF-16 reads as text) and other high bytes blanked. The copy
# keeps the suffix, so detect-secrets still skips images and the like.
# Files inside a directory argument are not covered.
_copy_non_utf8_files() {
    [[ ${#PLAIN_FILES[@]} -gt 0 ]] || return 0
    local kinds kind f base copy
    local in_place=()
    kinds=$(mktemp "${TMPDIR:-/tmp}/detect_secrets_XXXXXX")
    _TMP_CLEANUP+=("$kinds")
    if ! printf '%s\0' "${PLAIN_FILES[@]}" | "$PARSE_PY" -I -c "$_ENCODING_PY" > "$kinds"; then
        echo "secret_scan: cannot check which files are UTF-8 text"
        UNREAD=1
        return 0
    fi
    while IFS= read -r -d '' kind && IFS= read -r -d '' f; do
        if [[ "$kind" == u ]]; then
            in_place+=("$f")
            continue
        fi
        _make_copy_dir
        base=${f##*/}
        copy=${#COPY_SOURCES[@]}
        if [[ "$base" =~ \.([A-Za-z0-9_]+)$ ]]; then copy="${copy}.${BASH_REMATCH[1]}"; fi
        if ! LC_ALL=C tr -d '\000' < "$f" | LC_ALL=C tr '\200-\377' ' ' > "$COPY_DIR/$copy"; then
            echo "secret_scan: cannot copy $(_show "$f"), so it was not scanned"
            UNREAD=1
            continue
        fi
        COPY_SOURCES+=("$f")
        COPY_ARGS+=("$copy")
    done < "$kinds"
    PLAIN_FILES=(${in_place[@]+"${in_place[@]}"})
}

_run_detect_secrets() {
    (cd "$DS_CWD" && with_timeout "$GATE_TIMEOUT" "$DETECT_SECRETS" scan "${DS_PATHS[@]}") > "$DS_TMP" 2>/dev/null
    DS_LAST_RC=$?
    return $DS_LAST_RC
}

if [[ -n "$DETECT_SECRETS" ]]; then
    echo "=== detect-secrets ==="
    COPY_ARGS=()
    COPY_SOURCES=()
    _copy_non_utf8_files
    # It also drops a path outside its cwd, so stand-ins are scanned in their folder.
    # A link target is not code: no allowlist pragma counts in it, no value is
    # an indirect reference, and nothing is verified (a rejected key is dropped).
    if [[ ${#LINKS[@]} -gt 0 ]]; then
        _scan_list "$COPY_DIR" --no-verify \
            --disable-filter detect_secrets.filters.allowlist.is_line_allowlisted \
            --disable-filter detect_secrets.filters.heuristic.is_indirect_reference \
            "${LINK_STANDINS[@]}"
    fi
    if [[ ${#COPY_ARGS[@]} -gt 0 ]]; then _scan_list "$COPY_DIR" "${COPY_ARGS[@]}"; fi
    if [[ ${#PLAIN_FILES[@]} -gt 0 ]]; then _scan_list . "${PLAIN_FILES[@]}"; fi
    # Given a directory, detect-secrets keeps only the names that git ls-files
    # prints unquoted, for every path in the call. So directories get their own.
    if [[ ${#DIRS[@]} -gt 0 ]]; then
        echo "secret_scan: untracked, unreadable and non-ASCII names inside a directory may not be scanned"
        _scan_list . "${DIRS[@]}"
    fi
else
    # Fallback: grep for common secret patterns
    echo "=== fallback secret grep (detect-secrets not installed) ==="
    PATTERNS=(
        'password\s*=\s*["\x27][^"\x27]{4,}'
        'api_key\s*=\s*["\x27][^"\x27]{8,}'
        'secret\s*=\s*["\x27][^"\x27]{8,}'
        'token\s*=\s*["\x27][^"\x27]{8,}'
        'AWS_SECRET'
        'private_key'
    )
    HITS=$(mktemp "${TMPDIR:-/tmp}/secret_scan_XXXXXX")
    _TMP_CLEANUP+=("$HITS")
    for pattern in "${PATTERNS[@]}"; do
        # grep: 0 = match, 1 = none, 2 or more = something could not be read.
        if [[ ${#FILES[@]} -gt 0 ]]; then
            rc=0
            # Names only: a matching line would put the secret in the log.
            grep --null -raliE "$pattern" -- "${FILES[@]}" > "$HITS" || rc=$?
            if [[ $rc -ge 2 ]]; then UNREAD=1; fi
            while IFS= read -r -d '' f; do
                echo "POTENTIAL SECRET: $(_show "$f") matches ${pattern}"
                FOUND=1
            done < "$HITS"
        fi
        if [[ ${#LINKS[@]} -gt 0 ]]; then
            rc=0
            (cd "$COPY_DIR" && grep --null -aliE "$pattern" -- "${LINK_STANDINS[@]}") > "$HITS" || rc=$?
            if [[ $rc -ge 2 ]]; then UNREAD=1; fi
            # Name the link; never print its target.
            while IFS= read -r -d '' f; do
                n=${f#link-}
                echo "POTENTIAL SECRET: in the target of link $(_show "${LINKS[${n%.txt}]}")"
                FOUND=1
            done < "$HITS"
        fi
    done
    if [[ $FOUND -eq 0 && $UNREAD -eq 0 && -z "$NOT_CHECKED" ]]; then
        echo "OK (fallback patterns — install detect-secrets for full coverage)"
    fi
fi
ERRORS=$((FOUND + UNREAD))

echo ""
if [[ $ERRORS -gt 0 ]]; then
    if [[ $UNREAD -ne 0 ]]; then
        # "Could not be read" is not "a secret was found". Saying only
        # "potential secrets detected" would send someone hunting for a
        # credential that was never reported, and — worse — implies the input
        # WAS scanned. The specific cause is printed above.
        echo "GATE FAIL: the secret scan could not be read — see the error above."
        echo "           That input was not scanned; this is a failure to check, not a clean result."
    fi
    if [[ $FOUND -ne 0 ]]; then _found_message; fi
    exit 1
elif [[ -n "$NOT_CHECKED" ]]; then
    echo "secret_scan: NOT CHECKED — ${NOT_CHECKED}"
    exit 0
else
    echo "GATE PASS: no secrets detected"
    exit 0
fi
