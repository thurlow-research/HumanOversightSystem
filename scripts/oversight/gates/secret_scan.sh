#!/usr/bin/env bash
# secret_scan.sh — hardcoded secret detection gate (blocking).
#
# Uses detect-secrets to find potential credentials, API keys, tokens, and
# other secrets that should never be committed. Three steps (#2747,
# docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md section 2.3):
#   1. collect: secret_scan_input.py copies the bytes the selector names (git
#      objects, working copies, link targets). It alone decides what is scanned.
#   2. scan twice: the normal pass, and a plain-text pass for keys with a known
#      format, which covers the files the normal pass skips without saying so
#      and ignores allowlist comments.
#   3. report: secret_scan_logic.py. A matching line is never printed. Only an
#      entry in contract/secret-scan-exceptions.txt excuses a finding of the
#      plain-text pass (section 2.5); the grep fallback ignores the list.
# Without detect-secrets, grep patterns are run over the same copies.
#
# Exit 0 = no secrets found, or NOT CHECKED (nothing to scan). Exit 1 =
# potential secrets detected, or something was refused or not scanned.
# Exit 2 = bad arguments. Exit 3 = the changeset could not be resolved.
#
# Usage: ./secret_scan.sh file.py [file2.py ...]
#        ./secret_scan.sh --diff <ref> | --step <n> | --staged | --all | --help
#
# Argument grammar shared with run_gates.sh and the other file-list gates —
# see scripts/oversight/lib/changeset.sh (#1759). --staged scans every staged
# object, with no extension filter. A range or --step checks the end state only.

set -euo pipefail

# The folder below holds copies of secrets, so it goes on every way out. The
# EXIT trap sets the exit code, which is 1 unless _finish chose another: a plain
# end, an unbound variable or a `set -e` failure can never look like a pass.
# Every deliberate way out uses _finish, never inside a subshell.
_TMP_CLEANUP=()
_RC=1
_cleanup_tmp() {
    if [[ ${#_TMP_CLEANUP[@]} -gt 0 ]]; then rm -rf "${_TMP_CLEANUP[@]}" || _RC=1; fi
    exit "$_RC"
}
_finish() { _RC="$1"; exit "$1"; }
trap _cleanup_tmp EXIT
trap '_finish 129' HUP
trap '_finish 130' INT
trap '_finish 143' TERM


_GATES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/oversight/gates/check_suspension.sh
source "$_GATES_DIR/check_suspension.sh"
is_suspended "secrets" && { print_suspended "secrets"; _finish 0; }

# detect-secrets and PyYAML live in the oversight venv, not on the bare PATH.
# Without this, `command -v detect-secrets` fails on a clean machine and the gate
# silently downgrades to the weak grep fallback. (HOS#102)
# shellcheck source=scripts/oversight/ensure_venv.sh
source "$_GATES_DIR/../ensure_venv.sh"
# shellcheck source=scripts/oversight/lib/changeset.sh
source "$_GATES_DIR/../lib/changeset.sh"

hos_changeset_selector secret_scan ${1+"$@"} || _finish "$HOS_CHANGESET_EXIT"
hos_changeset_summary secret_scan

# The runner's "nothing to check" token. Every other selector takes "nothing to
# scan" from what the collector found.
if [[ "$HOS_CHANGESET_MODE" == "empty-changeset" ]]; then
    hos_changeset_not_checked secret_scan
    _finish 0
fi

_unread_message() {
    echo "GATE FAIL: the secret scan could not be read — see the error above."
    echo "           That input was not scanned; this is a failure to check, not a clean result."
}
_found_message() {
    echo "GATE FAIL: potential secrets detected — review and remove before commit"
}
# _abort <message>: a step did not run, so nothing can be reported as clean.
_abort() {
    echo "$1"
    echo ""
    _unread_message
    _finish 1
}

GATE_TIMEOUT="${GATE_TIMEOUT:-60}"
GATE_RETRIES="${GATE_RETRIES:-2}"
# Checked before any use: both reach arithmetic, which would run a command
# hidden in the value. The value is not printed.
for _name in GATE_TIMEOUT GATE_RETRIES; do
    if [[ ! "${!_name}" =~ ^[0123456789]{1,6}$ ]]; then
        echo "GATE FAIL: $_name must be a whole number with one to six digits; nothing was scanned"
        _finish 1
    fi
done
GATE_TIMEOUT=$((10#$GATE_TIMEOUT))
GATE_RETRIES=$((10#$GATE_RETRIES))
PARSE_PY="${OVERSIGHT_PYTHON:-python3}"
SCAN_FILTER="$_GATES_DIR/../secret_scan_logic.py"

# FOUND and UNREAD both fail the gate; the last lines say which it was.
FOUND=0
UNREAD=0

# ── Step 1: collect ──────────────────────────────────────────────────────────
_DIR=$(mktemp -d "${TMPDIR:-/tmp}/secret_scan_XXXXXX") \
    || _abort "GATE FAIL: could not make a temporary folder in ${TMPDIR:-/tmp}"
_TMP_CLEANUP+=("$_DIR")

# INV-SELECTOR: switch on the selector, never on the file count (#1759).
case "$HOS_CHANGESET_MODE" in
    staged)
        COLLECT_ARGS=(--staged)
        ;;
    diff|step)
        COLLECT_ARGS=("--diff=$HOS_CHANGESET_REF")
        ;;
    explicit)
        COLLECT_ARGS=(--paths-from "$_DIR/paths")
        printf '%s\0' "${HOS_CHANGESET_FILES[@]}" > "$_DIR/paths"
        ;;
    all|none)
        if [[ "$HOS_CHANGESET_MODE" == "none" ]]; then
            # A no-op pass is indistinguishable from a real pass, so no selector
            # means the whole project. (#976, #1571)
            echo "secret_scan: no files specified — defaulting to full project scan"
        fi
        echo "secret_scan: a project scan reads only links and .py .txt .yaml .yml .json .env .cfg .ini .sh files"
        COLLECT_ARGS=(--paths-from "$_DIR/paths")
        # A folder that cannot be listed is never skipped.
        _LIST_FAILED="GATE FAIL: could not list every file (see the error above). Make the folder readable, move it out of the checkout, or pass the changed files or --diff."
        # Through a file, so that a failure of find is seen. -prune, so that
        # find never enters a folder that is left out.
        find . -type d \( -path ./.venv -o -path ./scripts/oversight/.venv -o -path ./.git \) -prune \
            -o -type f \( -name "*.py" -o -name "*.txt" -o -name "*.yaml" -o -name "*.yml" \
               -o -name "*.json" -o -name "*.env" -o -name "*.cfg" -o -name "*.ini" \
               -o -name "*.sh" \) -print0 > "$_DIR/paths" \
            || _abort "$_LIST_FAILED"
        find . -type d \( -path ./.venv -o -path ./scripts/oversight/.venv -o -path ./.git \
            -o -path ./node_modules \) -prune -o -type l -print0 >> "$_DIR/paths" \
            || _abort "$_LIST_FAILED"
        ;;
    *)
        _abort "secret_scan: unknown selector '$HOS_CHANGESET_MODE'"
        ;;
esac

rc=0
with_timeout "$GATE_TIMEOUT" "$PARSE_PY" -I "$_GATES_DIR/secret_scan_input.py" \
    --out "$_DIR" "${COLLECT_ARGS[@]}" || rc=$?
case "$rc" in
    0) ;;
    1) UNREAD=1 ;;
    124) _abort "secret_scan: collecting the input timed out after ${GATE_TIMEOUT} s — raise GATE_TIMEOUT" ;;
    *) _abort "secret_scan: collecting the input did not complete (status $rc)" ;;
esac

COUNT=""
MIB=""
read -r COUNT MIB < "$_DIR/totals" || _abort "secret_scan: the collector wrote no totals"
[[ "$COUNT" =~ ^[0-9]+$ && "$MIB" =~ ^[0-9]+$ ]] \
    || _abort "secret_scan: the collector's totals cannot be read"

if [[ $COUNT -eq 0 && $UNREAD -eq 0 ]]; then
    echo "secret_scan: NOT CHECKED — nothing to scan from ${HOS_CHANGESET_SOURCE}; nothing was scanned"
    _finish 0
fi

# Resolve detect-secrets: prefer the oversight venv, fall back to PATH.
# HOS_DETECT_SECRETS_BIN (Ruling H) overrides the resolution below — off by
# default, inert in the real pipeline, present only so a test can point this
# gate at a stub binary.
DETECT_SECRETS=""
if [[ -n "${HOS_DETECT_SECRETS_BIN:-}" ]]; then
    DETECT_SECRETS="$HOS_DETECT_SECRETS_BIN"
elif [[ -x "$VENV_BIN/detect-secrets" ]]; then
    DETECT_SECRETS="$VENV_BIN/detect-secrets"
elif command -v detect-secrets &>/dev/null; then
    DETECT_SECRETS="$(command -v detect-secrets)"
fi
# A relative path would be lost by the cd before a scan.
case "$DETECT_SECRETS" in
    /*) ;;
    */*) DETECT_SECRETS="$PWD/$DETECT_SECRETS" ;;
esac

# A block that bash drops after an error must not pass: each branch below sets
# SCANNED=1 as its last statement.
SCANNED=0

# ── Step 2: scan twice ───────────────────────────────────────────────────────
# The limit grows with the input: the plain-text pass reads large files too.
LIMIT=0
if [[ "$GATE_TIMEOUT" -gt 0 ]]; then LIMIT=$((GATE_TIMEOUT + 20 * MIB)); fi

# DS_LAST_RC tells "detect-secrets rejected its arguments" (exit 2 — a usage
# error) apart from genuine flakiness (AC-4 defence-in-depth, Ruling H).
_run_detect_secrets() {
    DS_LAST_RC=0
    # PYTHONUTF8: the copies are read as UTF-8 whatever the locale says.
    (cd "$_DIR" && export PYTHONUTF8=1 && with_timeout "$LIMIT" "$DETECT_SECRETS" scan --all-files --no-verify "${DS_ARGS[@]}") \
        > "$_DIR/$DS_OUT" 2>/dev/null || DS_LAST_RC=$?
    return $DS_LAST_RC
}

# _scan_pass <result file> <detect-secrets argument> ...
_scan_pass() {
    DS_OUT="$1"; shift
    DS_ARGS=("$@")
    DS_LAST_RC=0
    if ! run_with_retry "detect-secrets" "$GATE_RETRIES" "true" _run_detect_secrets; then
        "$PARSE_PY" -I "$SCAN_FILTER" largest --inputs "$_DIR" || true
        if [[ "$DS_LAST_RC" -eq 124 ]]; then
            _abort "GATE FAIL: detect-secrets timed out after ${LIMIT} s — raise GATE_TIMEOUT"
        fi
        if [[ "$DS_LAST_RC" -eq 2 ]]; then
            _abort "GATE FAIL: detect-secrets rejected its arguments (exit 2 — a usage error, not tool flakiness). Nothing was scanned; do not retry."
        fi
        _abort "GATE FAIL: detect-secrets did not complete after retries"
    fi
}

if [[ $COUNT -eq 0 ]]; then
    : # Everything was refused: there is nothing to scan.
elif [[ -n "$DETECT_SECRETS" ]]; then
    echo "=== detect-secrets ==="
    _scan_pass typed.json typed
    # Known key formats only, with nothing skipped by name, content or comment.
    _scan_pass raw.json \
        --disable-plugin Base64HighEntropyString --disable-plugin HexHighEntropyString \
        --disable-plugin KeywordDetector \
        --disable-filter detect_secrets.filters.heuristic.is_indirect_reference \
        --disable-filter detect_secrets.filters.allowlist.is_line_allowlisted raw

    # ── Step 3: report ───────────────────────────────────────────────────────
    # From the caller's folder: the head_sha rule asks git about the commit.
    rc=0
    "$PARSE_PY" -I "$SCAN_FILTER" filter --inputs "$_DIR" || rc=$?
    case "$rc" in
        0) ;;
        1) FOUND=1 ;;
        *) UNREAD=1 ;;
    esac
    SCANNED=1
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
    NAMES=()
    while IFS= read -r line; do NAMES+=("$line"); done < "$_DIR/names.txt"
    # The inputs already reported, as " 0 3 ".
    SEEN=" "
    for pattern in "${PATTERNS[@]}"; do
        # grep: 0 = match, 1 = none, 2 or more = something could not be read.
        # Names only: a matching line would put the secret in the log.
        rc=0
        (cd "$_DIR" && grep -rlaiE -e "$pattern" raw) > "$_DIR/hits" || rc=$?
        if [[ $rc -ge 2 ]]; then UNREAD=1; fi
        while IFS= read -r hit; do
            if [[ "$hit" == "raw/marker.txt" ]]; then continue; fi
            if [[ ! "$hit" =~ ^raw/([0-9]+)[su]?\.txt$ ]]; then UNREAD=1; continue; fi
            n="${BASH_REMATCH[1]}"
            if [[ "$n" -ge "$COUNT" ]]; then UNREAD=1; continue; fi
            case "$SEEN" in *" $n "*) continue ;; esac
            SEEN="${SEEN}${n} "
            echo "POTENTIAL SECRET: ${NAMES[$n]} matches ${pattern}"
            FOUND=1
        done < "$_DIR/hits"
    done
    if [[ $FOUND -eq 0 && $UNREAD -eq 0 ]]; then
        echo "OK (fallback patterns — install detect-secrets for full coverage)"
    fi
    SCANNED=1
fi

echo ""
if [[ "$SCANNED" != 1 ]]; then UNREAD=1; fi
if [[ $UNREAD -ne 0 || $FOUND -ne 0 ]]; then
    # "Could not be read" is not "a secret was found". Saying only "potential
    # secrets detected" would send someone hunting for a credential that was
    # never reported, and — worse — implies the input WAS scanned.
    if [[ $UNREAD -ne 0 ]]; then _unread_message; fi
    if [[ $FOUND -ne 0 ]]; then _found_message; fi
    _finish 1
fi
echo "GATE PASS: no secrets detected in ${COUNT} input(s)"
_finish 0
