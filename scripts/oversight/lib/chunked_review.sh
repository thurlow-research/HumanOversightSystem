#!/usr/bin/env bash
# chunked_review.sh — the one launch loop for chunked cross-vendor review (#2014, slice S1a).
#
# Sourced library, NOT an executable entry point. Design: docs/v0.7.0/TECHNICAL-DESIGN-2014-
# chunked-vendor-review.md §6, §8.3, §13 (AR-5, AR-8, AR-9). It adds NO decision logic: planning,
# result recording and the coverage gate all live in scripts/oversight/chunk_logic.py (#314), and
# the per-chunk salvage/consumption checks are second_review_logic.py's `salvage` and
# `consumption` subcommands. This file only launches vendors, in order, one chunk at a time.
#
# It owns the body that run_second_review.sh's run_agy_review has today — salvage, ONE prose
# retry, then the #1718 consumption check — in one implementation. S1a adds it; no caller is
# wired yet (S2 makes run_second_review.sh call it and deletes its copy).
#
# Usage (after `source .../lib/chunked_review.sh`):
#
#   reserve=$(chunked_review_reserve_bytes)        # pass as `chunk_logic.py plan --reserve-bytes`
#   chunked_review_run_lane --vendor agy --lane agy --manifest "$dir/chunk-manifest.json" \
#       --results "$dir/results.jsonl" --timeout 900 [--allow-unparseable] \
#       [--on-chunk my_fn] [--input "$dir/input.diff"] [-- extra vendor flags (codex only)]
#
# `my_fn <chunk_id> <outcome> <review_file> <consumption_file>` runs after each chunk's result is
# recorded; the caller writes its report section from it. Each chunk's output also stays in
# `<manifest dir>/<chunk_id>.out`.
#
# Contract of chunked_review_run_lane:
#   - chunks run SEQUENTIALLY (shared agy quota; deterministic order);
#   - the loop stops at the first chunk whose outcome the lane does not accept (fail fast: the
#     run has already failed, D6) — the chunks never launched are reported `missing` by the gate;
#   - the planned `chunk-NNN.prompt` is never written. The prose retry goes to a separate file
#     (AR-8), because the recorded prompt hash must stay the planned bytes;
#   - an `unconsumed` chunk is NEVER retried (truncation is deterministic, #1718 §6);
#   - on return, `chunk_logic.py verify-run` has decided pass or fail. Return 0 only on pass.
#     On failure VENDOR_INVOKE_CLASS=harness / VENDOR_INVOKE_DETAIL=chunk_coverage_failed and
#     CHUNKED_REVIEW_VERIFY_JSON holds the gate's one JSON line (§6.3).
#
# Globals set (public output contract, read by the sourcing caller): CHUNKED_REVIEW_OUTCOME,
# CHUNKED_REVIEW_CONSUMPTION_STATUS, CHUNKED_REVIEW_VERIFY_JSON, and vendor_invoke's own
# VENDOR_INVOKE_CLASS / VENDOR_INVOKE_DETAIL (reset by a consumption or coverage failure).

# shellcheck disable=SC2034
# Scoped to the whole file for the same reason as vendor_invoke.sh: the globals above are this
# library's output contract and shellcheck cannot follow a `source` into the consumer.

_CHUNKED_REVIEW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_CHUNKED_REVIEW_LOGIC="$_CHUNKED_REVIEW_DIR/../chunk_logic.py"
_CHUNKED_REVIEW_REVIEW_LOGIC="$_CHUNKED_REVIEW_DIR/../second_review_logic.py"

if ! declare -F vendor_invoke >/dev/null; then
    # shellcheck source=scripts/oversight/lib/vendor_invoke.sh
    source "$_CHUNKED_REVIEW_DIR/vendor_invoke.sh"
fi

# The prose-retry suffix. It lives here and nowhere else (AR-8c); its byte length is what a
# caller reserves in the plan so a retried chunk still fits under the vendor ceiling.
CHUNKED_REVIEW_REINFORCE_SUFFIX=$'\n\nCRITICAL OUTPUT REQUIREMENT: Your ENTIRE response must be a single JSON object and nothing else — no prose, no explanation, no markdown code fences. Start with { and end with }. Do not narrate tool use or your reasoning.'

CHUNKED_REVIEW_OUTCOME=""
CHUNKED_REVIEW_CONSUMPTION_STATUS=""
CHUNKED_REVIEW_VERIFY_JSON=""

# chunked_review_reserve_bytes — print the byte length of the reinforce suffix.
chunked_review_reserve_bytes() {
    printf '%s' "$CHUNKED_REVIEW_REINFORCE_SUFFIX" | wc -c | tr -d '[:space:]'
    printf '\n'
}

# _chunked_review_salvage <raw_text> <metadata_file|""> — print the salvaged review JSON and
# return 0, or print nothing and return 1. A metadata file always gets the envelope metadata
# (`{}` when there was none), including when raw is empty, so a stale file is never read later.
_chunked_review_salvage() {
    local raw="$1" metadata_file="${2:-}" tmp
    tmp=$(vendor_invoke_tmpfile)
    printf '%s' "$raw" > "$tmp"
    if [[ -n "$metadata_file" ]]; then
        python3 "$_CHUNKED_REVIEW_REVIEW_LOGIC" salvage --file "$tmp" --metadata-file "$metadata_file"
    else
        python3 "$_CHUNKED_REVIEW_REVIEW_LOGIC" salvage --file "$tmp"
    fi
}

# _chunked_review_failure_outcome — map the last vendor_invoke failure to a chunk outcome.
_chunked_review_failure_outcome() {
    # vendor_invoke accepts any non-empty stdout, so whitespace-only output reaches here with
    # class ok: an answer with no content is a vendor failure, never an unparseable review.
    if [[ "${VENDOR_INVOKE_CLASS:-}" == "ok" ]]; then
        VENDOR_INVOKE_CLASS="vendor"
        VENDOR_INVOKE_DETAIL="empty_output"
    fi
    if [[ "${VENDOR_INVOKE_DETAIL:-}" == "prompt_too_large" ]]; then
        CHUNKED_REVIEW_OUTCOME="refused"
    else
        CHUNKED_REVIEW_OUTCOME="failed"
    fi
}

# _chunked_review_check_consumption <metadata_file> <consumption_file> — the #1718 check on the
# LAST vendor_invoke attempt. Returns 0 (verified/unverified; status stored) or 1 with the outcome
# set: `unconsumed` for a real not_consumed/invalid_usage verdict, `consumption_check_failed` when
# the checker itself crashed. A not_consumed result REPLACES any salvaged review. Never retried.
_chunked_review_check_consumption() {
    local metadata_file="$1" consumption_file="$2"
    if ! python3 "$_CHUNKED_REVIEW_REVIEW_LOGIC" consumption \
        --prompt-bytes "$VENDOR_INVOKE_BYTES" --metadata-file "$metadata_file" \
        --max-bytes-per-token "${SECOND_REVIEW_MAX_BYTES_PER_TOKEN:-}" > "$consumption_file"; then
        if python3 -c 'import json, sys; assert json.load(open(sys.argv[1]))["status"]' \
            "$consumption_file" >/dev/null 2>&1; then
            VENDOR_INVOKE_CLASS="vendor"
            VENDOR_INVOKE_DETAIL="prompt_not_consumed"
            CHUNKED_REVIEW_OUTCOME="unconsumed"
            CHUNKED_REVIEW_CONSUMPTION_STATUS=$(python3 -c \
                'import json, sys; print(json.load(open(sys.argv[1]))["status"])' \
                "$consumption_file" 2>/dev/null) || CHUNKED_REVIEW_CONSUMPTION_STATUS=""
        else
            VENDOR_INVOKE_CLASS="harness"
            VENDOR_INVOKE_DETAIL="consumption_check_failed"
            CHUNKED_REVIEW_OUTCOME="consumption_check_failed"
        fi
        return 1
    fi
    CHUNKED_REVIEW_CONSUMPTION_STATUS=$(python3 -c \
        'import json, sys; print(json.load(open(sys.argv[1])).get("status", ""))' \
        "$consumption_file" 2>/dev/null) || CHUNKED_REVIEW_CONSUMPTION_STATUS=""
    return 0
}

# chunked_review_agy_chunk <prompt_file> <timeout_sec> <review_out> <metadata_file> <consumption_file>
# One agy chunk: launch, salvage, ONE retry if agy answered in prose, then the #1718 consumption
# check on the last attempt. Sets CHUNKED_REVIEW_OUTCOME and CHUNKED_REVIEW_CONSUMPTION_STATUS.
# Writes the review text to <review_out>: the salvaged JSON for `ok`, the raw prose for
# `unparseable`, nothing for a failed or unconsumed chunk. Returns 0 only for `ok`.
chunked_review_agy_chunk() {
    local prompt_file="$1" timeout_sec="$2" review_out="$3" metadata_file="$4" consumption_file="$5"
    local stdout_file raw clean retry_file
    CHUNKED_REVIEW_OUTCOME=""
    CHUNKED_REVIEW_CONSUMPTION_STATUS=""
    : > "$review_out"
    stdout_file=$(vendor_invoke_tmpfile)

    # --sandbox: a review must never write to the tree (HOS#113). STDIN, not argv (#1683).
    if vendor_invoke agy "$timeout_sec" "$prompt_file" "$stdout_file" --sandbox --output-format json; then
        raw=$(cat "$stdout_file")
    else
        raw=""
    fi
    clean=$(_chunked_review_salvage "$raw" "$metadata_file") || clean=""

    if [[ -z "$raw" ]]; then
        _chunked_review_failure_outcome
        return 1
    fi
    # #1718: check consumption on THIS attempt before anything else, so a truncated prompt is
    # never retried (a larger prompt would only be truncated again) and its prose is never kept.
    _chunked_review_check_consumption "$metadata_file" "$consumption_file" || return 1

    # Retry only when agy answered with something that did not parse (prose). A failed
    # invocation will not be fixed by asking more firmly. The retry is checked again below.
    if [[ -z "$clean" ]]; then
        retry_file=$(vendor_invoke_tmpfile)
        cat "$prompt_file" > "$retry_file"
        printf '%s' "$CHUNKED_REVIEW_REINFORCE_SUFFIX" >> "$retry_file"
        if vendor_invoke agy "$timeout_sec" "$retry_file" "$stdout_file" --sandbox --output-format json; then
            raw=$(cat "$stdout_file")
        else
            raw=""
        fi
        clean=$(_chunked_review_salvage "$raw" "$metadata_file") || clean=""
        if [[ -z "$raw" ]]; then
            _chunked_review_failure_outcome
            return 1
        fi
        _chunked_review_check_consumption "$metadata_file" "$consumption_file" || return 1
    fi

    if [[ -n "$clean" ]]; then
        printf '%s\n' "$clean" > "$review_out"
        CHUNKED_REVIEW_OUTCOME="ok"
        return 0
    fi
    # Responded, but no JSON could be salvaged even after the retry: preserve the prose.
    printf '%s\n' "$raw" > "$review_out"
    CHUNKED_REVIEW_OUTCOME="unparseable"
    return 1
}

# chunked_review_codex_chunk <prompt_file> <timeout_sec> <review_out> [vendor flags...]
# One codex chunk. Codex has no usage envelope (#1718 D6), so a consumed chunk is recorded
# `unverified`, never `verified`. No retry (matches run_codex_review today).
chunked_review_codex_chunk() {
    local prompt_file="$1" timeout_sec="$2" review_out="$3"
    shift 3
    local stdout_file raw clean
    CHUNKED_REVIEW_OUTCOME=""
    CHUNKED_REVIEW_CONSUMPTION_STATUS=""
    : > "$review_out"
    stdout_file=$(vendor_invoke_tmpfile)
    if ! vendor_invoke codex "$timeout_sec" "$prompt_file" "$stdout_file" "$@"; then
        _chunked_review_failure_outcome
        return 1
    fi
    raw=$(cat "$stdout_file")
    if [[ -z "$raw" ]]; then
        _chunked_review_failure_outcome
        return 1
    fi
    CHUNKED_REVIEW_CONSUMPTION_STATUS="unverified"
    clean=$(_chunked_review_salvage "$raw" "") || clean=""
    if [[ -n "$clean" ]]; then
        printf '%s\n' "$clean" > "$review_out"
        CHUNKED_REVIEW_OUTCOME="ok"
        return 0
    fi
    printf '%s\n' "$raw" > "$review_out"
    CHUNKED_REVIEW_OUTCOME="unparseable"
    return 1
}

_chunked_review_coverage_failure() {
    VENDOR_INVOKE_CLASS="harness"
    VENDOR_INVOKE_DETAIL="chunk_coverage_failed"
}

# chunked_review_run_lane --vendor agy|codex --lane L --manifest M --results R --timeout S
#     [--allow-unparseable] [--on-chunk FN] [--input FILE] [-- vendor flags for codex]
chunked_review_run_lane() {
    # Per-chunk .out/.meta.json/.consumption.json hold review text: create them 0600, and put the
    # caller's umask back on every return path.
    local old_umask rc=0
    old_umask=$(umask)
    umask 077
    _chunked_review_run_lane "$@" || rc=$?
    umask "$old_umask"
    return "$rc"
}

_chunked_review_run_lane() {
    local vendor="" lane="" manifest="" results="" timeout_sec="" on_chunk="" input=""
    local allow=0
    local extra=()
    CHUNKED_REVIEW_OUTCOME=""
    CHUNKED_REVIEW_CONSUMPTION_STATUS=""
    CHUNKED_REVIEW_VERIFY_JSON=""
    while (($# > 0)); do
        case "$1" in
            --vendor|--lane|--manifest|--results|--timeout|--on-chunk|--input)
                if (($# < 2)); then
                    echo "chunked_review_run_lane: $1 needs a value" >&2
                    _chunked_review_coverage_failure
                    return 1
                fi
                ;;
        esac
        case "$1" in
            --vendor) vendor="${2:-}"; shift 2 ;;
            --lane) lane="${2:-}"; shift 2 ;;
            --manifest) manifest="${2:-}"; shift 2 ;;
            --results) results="${2:-}"; shift 2 ;;
            --timeout) timeout_sec="${2:-}"; shift 2 ;;
            --on-chunk) on_chunk="${2:-}"; shift 2 ;;
            --input) input="${2:-}"; shift 2 ;;
            --allow-unparseable) allow=1; shift ;;
            --) shift; extra=("$@"); break ;;
            *) echo "chunked_review_run_lane: unknown argument: $1" >&2; _chunked_review_coverage_failure; return 1 ;;
        esac
    done
    if [[ -z "$lane" || -z "$manifest" || -z "$results" || ! "$timeout_sec" =~ ^[1-9][0-9]*$ ]] \
        || [[ "$vendor" != "agy" && "$vendor" != "codex" ]]; then
        echo "chunked_review_run_lane: --vendor agy|codex, --lane, --manifest, --results, --timeout (a positive integer; 0 would mean no timeout) are required" >&2
        _chunked_review_coverage_failure
        return 1
    fi

    local listing dir cid prompt out meta cons detail
    local loop_failed=0
    if ! listing=$(python3 "$_CHUNKED_REVIEW_LOGIC" list-chunks --manifest "$manifest"); then
        _chunked_review_coverage_failure
        return 1
    fi
    dir="$(cd "$(dirname "$manifest")" && pwd)"

    # fd 3, so a callback or vendor stub that reads stdin cannot consume the chunk listing.
    while IFS=$'\t' read -r cid prompt <&3; do
        [[ -n "$cid" ]] || continue
        out="$dir/$cid.out"
        meta="$dir/$cid.meta.json"
        cons="$dir/$cid.consumption.json"
        if [[ "$vendor" == "agy" ]]; then
            chunked_review_agy_chunk "$prompt" "$timeout_sec" "$out" "$meta" "$cons" || true
        else
            chunked_review_codex_chunk "$prompt" "$timeout_sec" "$out" ${extra[@]+"${extra[@]}"} || true
            printf '{}\n' > "$cons"
        fi
        case "$CHUNKED_REVIEW_OUTCOME" in
            ok|unparseable) detail="$CHUNKED_REVIEW_OUTCOME" ;;
            *) detail="${VENDOR_INVOKE_DETAIL:-$CHUNKED_REVIEW_OUTCOME}" ;;
        esac
        if ! python3 "$_CHUNKED_REVIEW_LOGIC" record-result --results "$results" --chunk-id "$cid" \
            --lane "$lane" --vendor "$vendor" --outcome "$CHUNKED_REVIEW_OUTCOME" --detail "$detail" \
            --prompt-file "$prompt" --consumption-status "$CHUNKED_REVIEW_CONSUMPTION_STATUS"; then
            loop_failed=1
            break
        fi
        # A failed callback (rc 127 for a missing one included) fails the lane even on the last
        # chunk, where verify-run would otherwise see a complete record set.
        if [[ -n "$on_chunk" ]] && ! "$on_chunk" "$cid" "$CHUNKED_REVIEW_OUTCOME" "$out" "$cons"; then
            loop_failed=1
            break
        fi
        if [[ "$CHUNKED_REVIEW_OUTCOME" != "ok" ]] \
            && { [[ "$CHUNKED_REVIEW_OUTCOME" != "unparseable" ]] || ((allow == 0)); }; then
            break
        fi
    done 3<<< "$listing"

    local verify=(verify-run --manifest "$manifest" --results "$results" --lane "$lane")
    ((allow == 1)) && verify+=(--allow-unparseable)
    [[ -n "$input" ]] && verify+=(--input "$input")
    local rc=0
    CHUNKED_REVIEW_VERIFY_JSON=$(python3 "$_CHUNKED_REVIEW_LOGIC" "${verify[@]}") || rc=$?
    if ((rc != 0 || loop_failed == 1)); then
        _chunked_review_coverage_failure
        return 1
    fi
    return 0
}
