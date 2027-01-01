#!/usr/bin/env bash
# run_gates.sh — central gate runner (SPEC-375 / REQ-GATE-NN-16).
#
# Runs every gate script in scripts/oversight/gates/ against the changed files,
# records a JSON result record per gate in .claudetmp/oversight/validators/gate-results.json,
# and exits 0 only when all non-suspended gates pass.
#
# Usage:
#   ./scripts/oversight/run_gates.sh [file ...]
#   ./scripts/oversight/run_gates.sh --all
#   ./scripts/oversight/run_gates.sh --diff <ref>     (e.g. origin/main, or a
#                                                       "base...head" range)
#   ./scripts/oversight/run_gates.sh --step <n>       (step N's recorded
#                                                       commit range)
#   ./scripts/oversight/run_gates.sh --staged
#   ./scripts/oversight/run_gates.sh --help
#
# Selectors are mutually exclusive (--all/--diff/--staged/explicit paths
# cannot be combined with each other); --step may accompany another selector
# as metadata only. See scripts/oversight/lib/changeset.sh for the full
# grammar (#1759) — this runner and every file-list gate under gates/ share
# one argument parser and one changeset-resolution library, so a selector
# means the same thing everywhere it is accepted.
#
# secret_scan.sh is the exception to the forwarded file list: it gets the
# runner's original arguments and makes its own list (#2747), so it also reads
# git objects and links that the list for the other gates leaves out.
#
# The other gates read the working copy, so the runner stops before any gate
# (exit 3) if that is not what the selector names (#2747): with --staged when a
# staged file differs on disk; and, with any selector that makes a list, when a
# path can't be looked up or may not be handed to a tool. --step and ranges check
# today's working copy.
#
# The changeset resolves to exactly one of three distinguishable states:
#   1. no selector at all       -> each gate falls back to its own
#                                  full-project scan (#976's contract).
#   2. a selector resolving to
#      zero files                -> every other gate SKIPs / NOT CHECKs; this is
#                                    reported as "GATE NOT RUN", never as a
#                                    pass (secret_scan can still fail the run).
#   3. resolution failed         -> nothing runs; the runner exits non-zero
#                                    before any gate is invoked.
#
# Exit codes:
#   0   every gate ran clean, or nothing was checked (see case 2 above)
#   1   one or more non-suspended gates failed
#   2   usage error — the argv was malformed; nothing ran
#   3   resolution error — the changeset could not be determined; nothing ran
#
# Output:
#   .claudetmp/oversight/validators/gate-results.json
#       Array of objects: {"gate","exit_code","suspended","script","ts",
#                           "changeset_mode","files_forwarded","outcome"}
#       (secret_scan: files_forwarded null, outcome "self-resolved")
#       A resolution failure (exit 2/3) writes `[]`, which
#       gate_compliance.load_gate_results/pr_readiness._check_gates already
#       treat as "no evidence" -> COMPLIANCE FAIL, so a bad changeset
#       fail-closes downstream rather than leaving a stale prior result.
#
# Each gate's own suspension check (check_suspension.sh) is authoritative for
# that gate's exit code; this script additionally queries suspension_manager.py
# to populate the 'suspended' field in the result record so the oversight-evaluator
# can distinguish suspended-but-failed from genuinely-failed.
#
# Part of the deterministic gate non-override invariant (DECISIONS.md §D-SPEC-375).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATES_DIR="$SCRIPT_DIR/gates"
OUT_DIR=".claudetmp/oversight/validators"
OUT_FILE="$OUT_DIR/gate-results.json"
SUSPENSION_MANAGER="$SCRIPT_DIR/suspension_manager.py"

# shellcheck source=scripts/oversight/lib/detect_stack.sh
source "$SCRIPT_DIR/lib/detect_stack.sh"
# shellcheck source=scripts/oversight/lib/changeset.sh
source "$SCRIPT_DIR/lib/changeset.sh"

# Resolve python — prefer the oversight venv if present.
PYTHON=""
if [[ -x "$SCRIPT_DIR/.venv/bin/python" ]]; then
    PYTHON="$SCRIPT_DIR/.venv/bin/python"
elif command -v python3 &>/dev/null; then
    PYTHON="python3"
else
    echo "run_gates: ERROR: python not found — run: ./bootstrap/hos_bootstrap.sh" >&2
    exit 1
fi

# ── Changeset resolution (#1759) ───────────────────────────────────────────────
# One argument grammar, shared with every file-list gate (lib/changeset.sh).
# A resolution failure writes an empty gate-results.json (see header) before
# exiting, so a stale prior run's evidence can never be mistaken for this run's.
if ! hos_changeset_parse run_gates "$@"; then
    if [[ "$HOS_CHANGESET_EXIT" -eq 0 ]]; then
        # --help: usage already printed to stdout. No artifact written.
        exit 0
    fi
    mkdir -p "$OUT_DIR"
    printf '[]' > "$OUT_FILE"
    exit "$HOS_CHANGESET_EXIT"
fi

hos_changeset_summary run_gates

# Build the argv every gate receives. INV-SELECTOR: this switches on
# HOS_CHANGESET_STATUS only — never on ${#HOS_CHANGESET_FILES[@]} — so cases 1
# and 2 (both an empty file array) stay distinguishable to every gate.
GATE_ARGS=()
case "$HOS_CHANGESET_STATUS" in
    unscoped) GATE_ARGS=() ;;
    all)      GATE_ARGS=("--all") ;;
    ok)       GATE_ARGS=(${HOS_CHANGESET_FILES[@]+"${HOS_CHANGESET_FILES[@]}"}) ;;
    empty)    GATE_ARGS=("--empty-changeset") ;;
esac

# ── Testability seam (mirrors RUN_VALIDATORS_FILELIST_ONLY, #981) ─────────────
# Emits the resolved changeset and forwarded argv, then exits before the
# (network/tool-dependent) preflight and before any gate runs — so tests can
# pin resolution deterministically without external tooling.
if [[ -n "${RUN_GATES_RESOLVE_ONLY:-}" ]]; then
    printf 'MODE\t%s\n' "$HOS_CHANGESET_MODE"
    printf 'STATUS\t%s\n' "$HOS_CHANGESET_STATUS"
    printf 'SOURCE\t%s\n' "$HOS_CHANGESET_SOURCE"
    for _f in ${HOS_CHANGESET_FILES[@]+"${HOS_CHANGESET_FILES[@]}"}; do
        printf 'FILE\t%s\n' "$_f"
    done
    for _tok in ${GATE_ARGS[@]+"${GATE_ARGS[@]}"}; do
        printf 'FORWARD\t%s\n' "$_tok"
    done
    exit 0
fi

# ── Helpers ───────────────────────────────────────────────────────────────────
_ts() {
    date -u +"%Y-%m-%dT%H:%M:%SZ" 2>/dev/null || date +"%Y-%m-%dT%H:%M:%SZ"
}

_is_suspended() {
    local gate="$1"
    # -I: a module planted beside the manager must not answer for it (#2734).
    "$PYTHON" -I "$SUSPENSION_MANAGER" --is-suspended "$gate" &>/dev/null
    return $?
}

_escape_json_string() {
    # Minimal JSON string escaping for the script path field.
    printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

# ── Setup output directory ────────────────────────────────────────────────────
mkdir -p "$OUT_DIR"

# Tool preflight (D1, ADR-032): a depended-on-but-missing consumer tool hard-fails
# before any gate runs, rather than each gate silently SKIPping it individually.
# No-op outside a JS/Astro project (AC-4); structured stderr already emitted on
# failure by tool_preflight_or_fail.
if ! tool_preflight_or_fail; then
    echo "run_gates: tool preflight failed — see stderr above" >&2
    exit 1
fi

# Collect gate scripts — sorted for determinism.
# Note: sort -z (null-terminated) is not available on macOS BSD sort.
# Gate script names never contain whitespace, so newline-delimited sort is safe.
GATE_SCRIPTS=()
while IFS= read -r f; do
    [[ -n "$f" ]] && GATE_SCRIPTS+=("$f")
done < <(find "$GATES_DIR" -maxdepth 1 -name "*.sh" -not -name "check_suspension.sh" | sort)

if [[ ${#GATE_SCRIPTS[@]} -eq 0 ]]; then
    echo "run_gates: no gate scripts found in $GATES_DIR" >&2
    printf '[]' > "$OUT_FILE"
    exit 0
fi

echo "=== Gate runner: ${#GATE_SCRIPTS[@]} gate(s) ==="
echo "Output: $OUT_FILE"
echo ""

# files_forwarded is null for none/all (no changeset file count applies);
# otherwise the count of files actually resolved (0 for an empty changeset).
case "$HOS_CHANGESET_MODE" in
    none|all) FILES_FORWARDED_JSON="null" ;;
    *)        FILES_FORWARDED_JSON="${#HOS_CHANGESET_FILES[@]}" ;;
esac

case "$HOS_CHANGESET_STATUS" in
    ok)     GATE_OUTCOME="checked" ;;
    empty)  GATE_OUTCOME="not-checked" ;;
    *)      GATE_OUTCOME="$HOS_CHANGESET_STATUS" ;;
esac

# ── Run gates ─────────────────────────────────────────────────────────────────
RESULTS_JSON="["
FIRST=1
OVERALL_RC=0

for script in "${GATE_SCRIPTS[@]}"; do
    gate_name="$(basename "$script" .sh)"
    ts="$(_ts)"

    # Check suspension status before running so we can record it accurately.
    suspended=false
    if _is_suspended "$gate_name"; then
        suspended=true
    fi

    # Run the gate; capture exit code without aborting the runner.
    gate_rc=0
    files_forwarded="$FILES_FORWARDED_JSON"
    outcome="$GATE_OUTCOME"
    if [[ "$gate_name" == "secret_scan" ]]; then
        files_forwarded="null"
        outcome="self-resolved"
        bash "$script" ${1+"$@"} || gate_rc=$?
    else
        bash "$script" ${GATE_ARGS[@]+"${GATE_ARGS[@]}"} || gate_rc=$?
    fi

    # A failed non-suspended gate causes the overall runner to fail.
    if [[ $gate_rc -ne 0 && "$suspended" == "false" ]]; then
        OVERALL_RC=1
        printf '  FAIL (exit %d): %s\n' "$gate_rc" "$gate_name"
    elif [[ $gate_rc -ne 0 && "$suspended" == "true" ]]; then
        printf '  SKIP (suspended): %s\n' "$gate_name"
    else
        printf '  PASS: %s\n' "$gate_name"
    fi

    escaped_script="$(_escape_json_string "$script")"
    record=$(printf '{"gate":"%s","exit_code":%d,"suspended":%s,"script":"%s","ts":"%s","changeset_mode":"%s","files_forwarded":%s,"outcome":"%s"}' \
        "$gate_name" "$gate_rc" "$suspended" "$escaped_script" "$ts" \
        "$HOS_CHANGESET_MODE" "$files_forwarded" "$outcome")

    if [[ $FIRST -eq 1 ]]; then
        RESULTS_JSON="${RESULTS_JSON}${record}"
        FIRST=0
    else
        RESULTS_JSON="${RESULTS_JSON},${record}"
    fi
done

RESULTS_JSON="${RESULTS_JSON}]"

# Write the JSON array — one element per gate, order matches execution order.
printf '%s\n' "$RESULTS_JSON" > "$OUT_FILE"

echo ""
if [[ $OVERALL_RC -eq 0 ]]; then
    if [[ "$HOS_CHANGESET_STATUS" == "empty" ]]; then
        # Case 2 (TD-D8): a legitimately empty changeset is exit 0 but is
        # explicitly not a pass — "GATE PASS" must never appear here.
        echo "GATE NOT RUN: ${HOS_CHANGESET_SOURCE} resolved to 0 scannable files for the other gates; secret_scan made its own list, see above"
    else
        echo "GATE PASS: all non-suspended gates passed"
    fi
else
    echo "GATE FAIL: one or more non-suspended gates failed — see above"
fi

exit $OVERALL_RC
