#!/usr/bin/env bash
# validate_scripts.sh — review the framework's SCRIPTS (not just its agents/docs).
#
# The framework's thesis is "review AI-generated code"; its own scripts are
# executable behavior every bit as dangerous as an agent definition (a fail-open
# gate, a predictable mktemp, a non-portable bash idiom). validate_self.sh /
# validate_agents.sh cover .claude/agents + docs + contract; this covers
# bootstrap/, scripts/**/*.sh, scripts/oversight/**/*.py. (#89)
#
# Lens (deliberately DIFFERENT from the governance lens):
#   - Bash correctness: set -euo pipefail interactions, quoting, empty-array under
#     set -u, eval over user paths, swallowed exit codes.
#   - Portability: macOS bash 3.2 vs Linux; BSD vs GNU sed/mktemp/tar/shasum;
#     mapfile / ${var,,} bans.
#   - Fetch-execute security: remote tarball extraction, temp predictability, integrity.
#   - Fail-open / gate integrity: phases that no-op counting as pass; a gate that
#     swallows a non-zero exit.
#   - Python validators/gates: the same, plus the validator output-schema contract.
#
# Runs Opus (self) and optionally agy/codex (3P), with the dedup ledger so it
# converges (zero-NEW), the known-issues injection so it skips tracked findings,
# and --changed-only --base <ref> so a release reviews only its diff.
#
# Usage:
#   ./scripts/framework/validate_scripts.sh                 # all scripts, Opus + 3P
#   ./scripts/framework/validate_scripts.sh --changed-only --base v0.1.1
#   ./scripts/framework/validate_scripts.sh --skip-codex | --skip-agy | --skip-3p
#   ./scripts/framework/validate_scripts.sh --record "a.sh,b.sh" <class> <fixed|filed:#N|noise|residual>
#   ./scripts/framework/validate_scripts.sh --reset
#
# Exit: 0 converged (zero NEW blocking) | 3 ESCALATE (pass cap, human decides) | 2 tooling

set -uo pipefail

# Temp files this script creates; removed on every exit path, including a kill
# (#2054 S3). The TERM/INT/HUP handlers turn a signal into an exit so the EXIT
# trap runs.
_TMP_CLEANUP=()
_cleanup_tmp() { [[ ${#_TMP_CLEANUP[@]} -gt 0 ]] && rm -rf "${_TMP_CLEANUP[@]}"; return 0; }
trap _cleanup_tmp EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
# Resolve repo-root-anchored paths so delegation + the committed ledger work
# regardless of the caller's cwd (SPEC-334, #686). The PASS_COUNT_FILE and the
# timestamped output files stay ephemeral (.claudetmp/, per-run/per-cwd); the
# dedup ledger is now COMMITTED in-repo at scripts/framework/scripts-review-ledger.jsonl
# so dispositions accumulate across machines and releases instead of resetting on
# every fresh clone (#686, root cause #5 — the gate never converged because the
# ledger lived in gitignored .claudetmp/ and reset on each machine). An empty or
# missing ledger is an empty seen-set, so this is fail-closed-identical to the old
# behavior on a clean checkout. HOS_SCRIPTS_REVIEW_LEDGER overrides the path (tests).
VALIDATION_LOGIC="$ROOT/scripts/oversight/validation_logic.py"
OUT_DIR=".claudetmp/framework"
LEDGER="${HOS_SCRIPTS_REVIEW_LEDGER:-$ROOT/scripts/framework/scripts-review-ledger.jsonl}"
PASS_COUNT_FILE="$OUT_DIR/scripts-review-pass-count"
# Class alias, not a pinned generation ID — the previous dated generation pin
# went stale after the model generation moved on (#1122, #1362).
MODEL="opus"
MAX_PASSES="${SCRIPTS_REVIEW_MAX_PASSES:-3}"
AI_REVIEW_TIMEOUT="${AI_REVIEW_TIMEOUT:-300}"

CHANGED_ONLY=false
BASE_REF="HEAD~1"
SKIP_AGY=false
SKIP_CODEX=false

# ── --record / --reset (shared ledger contract with the other validators) ─────
if [[ "${1:-}" == "--record" ]]; then
    mkdir -p "$OUT_DIR" "$(dirname "$LEDGER")"
    _files="${2:?--record needs FILES}"; _cls="${3:?--record needs CLASS}"; _disp="${4:?--record needs DISPOSITION}"
    # Ledger write delegated to validation_logic.py (SPEC-334 binding 4).
    # Propagate the exit code: this script runs under `set -uo pipefail` with NO
    # `-e` (unlike validate_agents.sh / validate_self.sh), so a failed record is
    # not fatal by default. `record` now rejects an empty/whitespace class or
    # file list (#1770) — without this guard the rejection is swallowed and the
    # canned success line below prints with exit 0, reporting a write that never
    # happened. Matches the `exit $?` other ledger wrappers already use.
    python3 "$VALIDATION_LOGIC" record \
        --ledger "$LEDGER" --files "$_files" --class "$_cls" --disposition "$_disp" >/dev/null \
        || exit $?
    echo "Recorded to scripts-review ledger: [$_files] $_cls → $_disp"
    exit 0
fi
if [[ "${1:-}" == "--reset" ]]; then
    # The ledger is now a COMMITTED, append-only baseline (#686). --reset starts a
    # clean review of a genuinely new change set by TRUNCATING the ledger (the
    # tracked file stays in place — an empty ledger is an empty seen-set, identical
    # to a missing one) rather than deleting it, and clears the per-run pass
    # counter. To clear the shared baseline for everyone, commit the emptied file;
    # otherwise `git restore` it after the local run.
    mkdir -p "$(dirname "$LEDGER")"; : > "$LEDGER"; rm -f "$PASS_COUNT_FILE"
    echo "scripts-review ledger truncated + pass counter reset."; exit 0
fi

while [[ $# -gt 0 ]]; do
    case "$1" in
        --changed-only) CHANGED_ONLY=true; shift ;;
        --base)         BASE_REF="$2"; shift 2 ;;
        --skip-agy)     SKIP_AGY=true; shift ;;
        --skip-codex)   SKIP_CODEX=true; shift ;;
        --skip-3p)      SKIP_AGY=true; SKIP_CODEX=true; shift ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

command -v claude >/dev/null 2>&1 || { echo "ERROR: claude CLI required for the Opus script self-review (--skip not supported; this is the deterministic lane)" >&2; exit 2; }

# DELIBERATE, TEMPORARY private copy — do not "finish the job" by migrating
# this to with_timeout()/run_with_retry.sh. It now bounds the `claude` (opus-self)
# lane ONLY: agy/codex moved to vendor_invoke() under ADR-1643 AD-16.8 (#2564).
# AD-16.6 (architect ruling, reversing an earlier acceptance) keeps this
# function's own portable-fallback behavior for the claude lane because the shared
# with_timeout() has no equivalent to it: on a host with neither `timeout` nor
# `gtimeout`, this function's background-poll-and-kill branch still terminates
# the call, where with_timeout would let it run unbounded. That matters here
# specifically because run_reviewer's prompt embeds KNOWN_ISSUES built from live
# `gh issue list` titles — attacker-influenceable content, not just a portability
# nicety — so a run that can be made to hang forever is a security-relevant gate
# that never returns a verdict, not merely a slow one. Porting the fallback into
# with_timeout() itself was rejected as the right fix in the wrong place: that
# helper has five other live callers, including the blocking gates/secret_scan.sh
# and gates/security_scan.sh, where the timeout argument is currently inert on an
# affected host — porting the fallback there would newly let those gates return
# 124 where they previously ran to completion, a behavior change that needs its
# own reviewed slice. The fix (porting the fallback into with_timeout(), AD-5.3)
# is tracked as #1757. This copy stays until W4c (#1756) and #1757 have BOTH
# landed — that is where it belongs, not here.
# ── Portable hard timeout for the claude (opus-self) lane ──
_TIMEOUT_BIN=""
if command -v timeout &>/dev/null; then _TIMEOUT_BIN="timeout"
elif command -v gtimeout &>/dev/null; then _TIMEOUT_BIN="gtimeout"; fi
run_capped() {
    local secs="$1" out="$2"; shift 2
    if [[ -n "$_TIMEOUT_BIN" ]]; then "$_TIMEOUT_BIN" "$secs" "$@" > "$out" 2>/dev/null; return $?; fi
    "$@" > "$out" 2>/dev/null &
    local pid=$! waited=0
    while kill -0 "$pid" 2>/dev/null; do
        if (( waited >= secs )); then kill -TERM "$pid" 2>/dev/null; sleep 2; kill -KILL "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; return 124; fi
        sleep 3; waited=$(( waited + 3 ))
    done
    wait "$pid"; return $?
}

# agy/codex launch through vendor_invoke (#2564): prompt on stdin, credential
# names scrubbed from the vendor's environment. The private run_capped above stays
# for the `claude` lane only (a recorded #1756/W4c exemption).
# shellcheck source=scripts/oversight/lib/vendor_invoke.sh
source "$ROOT/scripts/oversight/lib/vendor_invoke.sh"

# ── Collect scripts (changed-only via --base, or all) ─────────────────────────
collect_scripts() {
    local files=()
    if $CHANGED_ONLY; then
        while IFS= read -r f; do
            [[ -f "$f" ]] || continue
            case "$f" in bootstrap/*.sh|scripts/*.sh|scripts/oversight/*.py) files+=("$f") ;; esac
        done < <(git diff --name-only "$BASE_REF" 2>/dev/null || true)
    fi
    if [[ ${#files[@]} -eq 0 ]]; then
        CHANGED_ONLY=false
        while IFS= read -r f; do files+=("$f"); done < <(
            find bootstrap scripts -type f \( -name '*.sh' -o -name '*.py' \) \
                -not -path '*/.venv/*' -not -path '*/__pycache__/*' 2>/dev/null | sort)
    fi
    [[ ${#files[@]} -gt 0 ]] && printf '%s\n' "${files[@]}"
}

FILES=()
while IFS= read -r f; do [[ -n "$f" ]] && FILES+=("$f"); done < <(collect_scripts)
if [[ ${#FILES[@]} -eq 0 ]]; then echo "validate_scripts: no scripts to review"; exit 0; fi

mkdir -p "$OUT_DIR"
TS=$(date +%Y%m%dT%H%M%S 2>/dev/null || echo now)
OUTFILE="$OUT_DIR/scripts-validation-${TS}.md"
PASS_NUM=$(( $(cat "$PASS_COUNT_FILE" 2>/dev/null || echo 0) + 1 ))
echo "$PASS_NUM" > "$PASS_COUNT_FILE"

# Known-issues context: skip already-tracked findings (#134 pattern).
KNOWN_ISSUES=""
if [[ "${HOS_FEED_KNOWN_ISSUES:-1}" == "1" ]] && command -v gh >/dev/null 2>&1; then
    KNOWN_ISSUES=$(gh issue list --state open --limit 100 --json number,title -q '.[] | "- #\(.number): \(.title)"' 2>/dev/null || true)
fi
[[ -z "$KNOWN_ISSUES" ]] && KNOWN_ISSUES="(none available)"

# Build the review package.
PKG=""
for f in "${FILES[@]}"; do PKG+=$'\n\n===== '"$f"$' =====\n'"$(cat "$f")"; done

LENS="You are reviewing the SCRIPTS of an AI agent pipeline framework (the Human Oversight System) — installers, gates, validators, review/release orchestration. These scripts ARE the framework's executable behavior; a bug here is as dangerous as a bug in an agent definition. Find real, high-confidence defects. Lens:
1. BASH CORRECTNESS — set -euo pipefail interactions, quoting, empty-array expansion under set -u (bash 3.2), eval over user/remote paths, swallowed exit codes (cmd || true that hides a real failure).
2. PORTABILITY — macOS bash 3.2 vs Linux; BSD vs GNU sed/mktemp/tar/shasum/stat; banned bash-4 idioms (the built-in that reads lines into an array, case-changing parameter expansions); mktemp suffix predictability.
3. FETCH-EXECUTE SECURITY — remote tarball extraction, predictable temp paths (stale/planted-file extraction), missing integrity checks, sudo scope.
4. FAIL-OPEN / GATE INTEGRITY — a phase that no-ops but counts as PASS; a gate that swallows a non-zero exit; a 'validated release' that isn't actually validated.
5. PYTHON VALIDATORS/GATES — the same, plus the validator output-schema contract (does it emit the score/weight/error fields the aggregator expects?).
Be specific: name the exact file and quote the offending line. Prefer a few real blocking findings over many speculative ones. If clean, say so."

KNOWN="=== KNOWN, ALREADY-TRACKED ISSUES — do NOT re-report these ===
The findings below are already filed and tracked. Only report findings NOT covered by one of these.
${KNOWN_ISSUES}
"

JSON_SCHEMA='Return JSON only — no prose outside the JSON block:
{"reviewer":"REVIEWER","lens":"scripts","findings":[{"severity":"blocking|warning","category":"bash|portability|fetch-exec|fail-open|schema","files":["f.sh"],"description":"what is wrong and where (quote it)","fix":"specific change"}],"verdict":"approve|request_changes","summary":"honest one paragraph"}'

{
  printf "# Framework Scripts Validation\nTimestamp: %s\nPass: %s/%s  Scope: %s\nverdict: pending\nhighest_severity: none\nblocking_count: 0\nnew_blocking_count: 0\n\n" \
    "$TS" "$PASS_NUM" "$MAX_PASSES" "$([[ $CHANGED_ONLY == true ]] && echo "changed since $BASE_REF" || echo "all scripts")"
} > "$OUTFILE"

run_reviewer() {  # name, cli-kind
    local name="$1" kind="$2" prompt out rc=0 body reason pfile detail=""
    prompt="${LENS}

${KNOWN}
=== SCRIPTS ===
${PKG}

${JSON_SCHEMA/REVIEWER/$name}"
    out=$(mktemp "${TMPDIR:-/tmp}/vscripts_${name}_XXXXXX")
    _TMP_CLEANUP+=("$out")
    case "$kind" in
        opus)  printf '%s' "$prompt" | run_capped "$AI_REVIEW_TIMEOUT" "$out" claude -p --model "$MODEL" || rc=$? ;;
        agy|codex)
            pfile=$(vendor_invoke_tmpfile)
            printf '%s' "$prompt" > "$pfile"
            # Lens flags are the caller's: agy keeps --sandbox. A refusal or failure
            # maps to rc 1; a vendor timeout keeps rc 124 so the reason text is kept.
            if [[ "$kind" == "agy" ]]; then
                vendor_invoke agy "$AI_REVIEW_TIMEOUT" "$pfile" "$out" --sandbox || rc=1
            else
                vendor_invoke codex "$AI_REVIEW_TIMEOUT" "$pfile" "$out" || rc=1
            fi
            [[ $rc -ne 0 && "$VENDOR_INVOKE_DETAIL" == "timeout" ]] && rc=124
            # Keep vendor_invoke's detail in the recorded reason. A full-tree run
            # builds a package well over agy's 180,000-byte ceiling, so agy is now
            # refused (prompt_too_large) and recorded as a non-blocking error; the
            # pre-#2564 argv launch hit E2BIG instead. The detail makes that visible.
            [[ $rc -ne 0 ]] && detail=" [${VENDOR_INVOKE_DETAIL}]"
            rm -f "$pfile"
            ;;
    esac
    body=$(cat "$out" 2>/dev/null)
    rm -f "$out"

    # Fail-closed on a reviewer that hung, errored, or produced empty/whitespace
    # output (#669). run_capped's rc was previously discarded, so a timeout (124)
    # or nonzero exit left an empty $out that parsed to zero findings → approve →
    # exit 0 (silent fail-open). Now: the REQUIRED Opus lane (the deterministic
    # gate) synthesizes a BLOCKING finding so a hung/erroring reviewer cannot
    # converge to PASS — even if an optional 3P lane is clean. agy/codex are
    # optional 3P: a failure there is recorded as a non-blocking error (matching
    # validate_agents.sh's hang-guard) and the review continues.
    if [[ $rc -ne 0 || -z "${body//[[:space:]]/}" ]]; then
        reason=$([[ $rc -eq 124 ]] && echo "timed out after ${AI_REVIEW_TIMEOUT}s" || echo "failed (rc=$rc)${detail} or produced empty output")
        if [[ "$kind" == "opus" ]]; then
            echo "  ERROR: required ${name} reviewer ${reason} — recording as BLOCKING (fail-closed, #669)" >&2
            body='{"reviewer":"'"$name"'","lens":"scripts","findings":[{"severity":"blocking","category":"fail-open","files":["<reviewer:'"$name"'>"],"description":"Required Opus scripts reviewer '"$reason"'; treated as a blocking finding so a hung/erroring deterministic reviewer cannot silently converge to PASS (#669).","fix":"Re-run validate_scripts.sh; if the failure recurs, investigate the reviewer hang/timeout before trusting the gate."}],"verdict":"request_changes","summary":"Required reviewer '"$reason"' — fail-closed (#669)."}'
        else
            echo "  WARN: ${name} reviewer ${reason} — recorded as error, continuing" >&2
            body='{"reviewer":"'"$name"'","lens":"scripts","findings":[],"verdict":"error","summary":"'"$name"' '"$reason"' (hang guard)."}'
        fi
    fi
    { echo "## ${name} — scripts lens"; echo '```json'; echo "$body"; echo '```'; echo ""; } >> "$OUTFILE"
}

echo "Collecting ${#FILES[@]} script(s) for review (pass ${PASS_NUM}/${MAX_PASSES})..."
echo "Running Opus scripts self-review..."
run_reviewer "opus-self" opus
if ! $SKIP_AGY && command -v agy >/dev/null 2>&1;   then echo "Running agy scripts review...";   run_reviewer "agy" agy;   fi
if ! $SKIP_CODEX && command -v codex >/dev/null 2>&1; then echo "Running codex scripts review..."; run_reviewer "codex" codex; fi

# ── Aggregate verdict (ledger-aware: gate on NEW un-ledgered blocking) ─────────
# Dedup fingerprinting + verdict aggregation delegated to validation_logic.py
# (SPEC-334). --strict-empty (#669): an empty/malformed parse → verdict=error, NOT
# approve. The old "no --strict-empty / empty→approve" scripts compat was a
# fail-open bug — a reviewer that hung or errored produced zero findings and exit 0.
# The canonical 7-rank severity ordering applies — critical/high are no longer
# collapsed to blocking, so highest_severity reports the true rank (AC-1). The
# pass-cap exit-code decision stays in this shell (binding 3) — the module never
# emits verdict exit codes.
python3 "$VALIDATION_LOGIC" process \
    --file "$OUTFILE" --ledger "$LEDGER" --strict-empty

VERDICT=$(grep '^verdict:' "$OUTFILE" | head -1 | awk '{print $2}')
# Converge ONLY on an explicit approve (zero NEW blocking AND the reviewers
# actually produced parseable output). Reading new_blocking_count alone was the
# fail-open: an empty parse leaves it 0 even though verdict=error (#669). Any
# non-approve verdict — request_changes (NEW blocking) or error (empty/malformed) —
# is non-converged and fails closed.
if   [[ "$VERDICT" == "approve" ]];       then rc=0   # converged — zero NEW blocking, real output
elif [[ "$PASS_NUM" -ge "$MAX_PASSES" ]]; then rc=3   # pass cap hit, still non-converged → escalate
else                                           rc=1   # non-converged, under cap → fail/retry
fi

echo ""
echo "Output: $OUTFILE"
if [[ $rc -eq 0 ]]; then
    echo "  PASS — converged (zero NEW blocking script findings)"
elif [[ $rc -eq 3 ]]; then
    echo "  ESCALATE — pass cap ($MAX_PASSES) hit, still non-converged (verdict=${VERDICT:-?}). A human decides (fix / file / accept)."
    echo "  Triage, then: $0 --record \"file.sh\" <class> <fixed|filed:#N|residual>; re-run."
elif [[ "$VERDICT" == "error" ]]; then
    echo "  SCRIPT-REVIEW FAIL — reviewer output empty/malformed (verdict=error, pass $PASS_NUM/$MAX_PASSES)."
    echo "  A required reviewer likely hung or errored; the gate fails closed (#669). Re-run; investigate if it recurs."
else
    echo "  SCRIPT-REVIEW FAIL — NEW blocking findings (pass $PASS_NUM/$MAX_PASSES). Triage + record, re-run."
fi
exit $rc
