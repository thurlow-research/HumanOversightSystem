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
# recorded; the caller writes its report section from it. The lane name must match
# ^[a-z0-9][a-z0-9_-]{0,31}$. Each chunk's output also stays in
# `<manifest dir>/<chunk_id>.<lane>.out` (artifacts are namespaced by lane, because the
# manifest and results file are shared across lanes).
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

# _chunked_review_blank <text> — true when the text is empty or only whitespace.
_chunked_review_blank() {
    [[ -z "${1//[[:space:]]/}" ]]
}

# _chunked_review_write_failed — a local write failed: that is a harness fault, never a review.
_chunked_review_write_failed() {
    VENDOR_INVOKE_CLASS="harness"
    VENDOR_INVOKE_DETAIL="output_write_failed"
    _chunked_review_failure_outcome
}

# _chunked_review_publish <src> <dest> — move a finished private file into place. rename(2)
# replaces a symlink planted at <dest> instead of following it, and a directory is refused.
# The temp lives beside <dest> so the rename stays on one filesystem. os.replace is used rather
# than mv because mv moves INTO a symlink that points at a directory, and mv -T is GNU-only.
_chunked_review_publish() {
    local src="$1" dest="$2" tmp
    if [[ -d "$dest" && ! -L "$dest" ]]; then
        return 1
    fi
    tmp=$(mktemp "$dest.XXXXXX") || return 1
    if cat "$src" > "$tmp" && [[ "$(wc -c < "$tmp")" -eq "$(wc -c < "$src")" ]] \
        && python3 -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "$tmp" "$dest"; then
        return 0
    fi
    rm -f "$tmp"
    return 1
}

# _chunked_review_put <content> <file> — write text to a private file, checking the write
# (errexit is suppressed in the callers, so a failed redirect would otherwise go unseen).
_chunked_review_put() {
    printf '%s' "$1" > "$2" && [[ "$(wc -c < "$2")" -eq "$(printf '%s' "$1" | wc -c)" ]]
}

# _chunked_review_build_retry <snapshot> <dest> — the planned bytes plus the reinforce suffix, in
# a file of its own (the planned prompt is never rewritten, AR-8). Every write is checked and the
# result must be exactly planned + reserve bytes.
_chunked_review_build_retry() {
    local snapshot="$1" dest="$2"
    cat "$snapshot" > "$dest" || return 1
    printf '%s' "$CHUNKED_REVIEW_REINFORCE_SUFFIX" >> "$dest" || return 1
    [[ "$(wc -c < "$dest")" -eq $(($(wc -c < "$snapshot") + $(chunked_review_reserve_bytes))) ]]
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
# The status is cleared first, so a failed check never leaves an earlier attempt's value behind.
_chunked_review_check_consumption() {
    local metadata_file="$1" consumption_file="$2"
    CHUNKED_REVIEW_CONSUMPTION_STATUS=""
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
    # Exit 0 is trusted only with a well-formed verdict: an empty, malformed or out-of-allowlist
    # status is a failed check, never a pass.
    CHUNKED_REVIEW_CONSUMPTION_STATUS=$(python3 -c \
        'import json, sys; print(json.load(open(sys.argv[1])).get("status", ""))' \
        "$consumption_file" 2>/dev/null) || CHUNKED_REVIEW_CONSUMPTION_STATUS=""
    if [[ "$CHUNKED_REVIEW_CONSUMPTION_STATUS" != "verified" \
        && "$CHUNKED_REVIEW_CONSUMPTION_STATUS" != "unverified" ]]; then
        CHUNKED_REVIEW_CONSUMPTION_STATUS=""
        VENDOR_INVOKE_CLASS="harness"
        VENDOR_INVOKE_DETAIL="consumption_check_failed"
        CHUNKED_REVIEW_OUTCOME="consumption_check_failed"
        return 1
    fi
    return 0
}

# _chunked_review_agy_attempts <prompt_file> <timeout_sec> <review_out> <metadata_file> <consumption_file>
# The agy body, writing only to the (private) paths it is given. See chunked_review_agy_chunk.
_chunked_review_agy_attempts() {
    local prompt_file="$1" timeout_sec="$2" review_out="$3" metadata_file="$4" consumption_file="$5"
    local stdout_file raw clean retry_file
    stdout_file=$(vendor_invoke_tmpfile)

    # --sandbox: a review must never write to the tree (HOS#113). STDIN, not argv (#1683).
    if vendor_invoke agy "$timeout_sec" "$prompt_file" "$stdout_file" --sandbox --output-format json; then
        raw=$(cat "$stdout_file")
    else
        raw=""
    fi
    _chunked_review_blank "$raw" && raw=""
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
        CHUNKED_REVIEW_CONSUMPTION_STATUS=""  # attempt 1's status must not describe attempt 2
        # Nor may attempt 1's files: a retry that fails before it is salvaged/checked would
        # otherwise publish them for a chunk whose final state came from attempt 2.
        if ! _chunked_review_put '{}' "$metadata_file" || ! _chunked_review_put '{}' "$consumption_file"; then
            # Best effort: whatever the failed reset left, it must not be attempt 1's verdict.
            : > "$metadata_file"
            : > "$consumption_file"
            _chunked_review_write_failed
            return 1
        fi
        retry_file=$(vendor_invoke_tmpfile)
        if ! _chunked_review_build_retry "$prompt_file" "$retry_file"; then
            _chunked_review_write_failed
            return 1
        fi
        if vendor_invoke agy "$timeout_sec" "$retry_file" "$stdout_file" --sandbox --output-format json; then
            raw=$(cat "$stdout_file")
        else
            raw=""
        fi
        _chunked_review_blank "$raw" && raw=""
        clean=$(_chunked_review_salvage "$raw" "$metadata_file") || clean=""
        if [[ -z "$raw" ]]; then
            _chunked_review_failure_outcome
            return 1
        fi
        _chunked_review_check_consumption "$metadata_file" "$consumption_file" || return 1
    fi

    if [[ -n "$clean" ]]; then
        if ! _chunked_review_put "$clean"$'\n' "$review_out"; then
            _chunked_review_write_failed
            return 1
        fi
        CHUNKED_REVIEW_OUTCOME="ok"
        return 0
    fi
    # Responded, but no JSON could be salvaged even after the retry: preserve the prose.
    if ! _chunked_review_put "$raw"$'\n' "$review_out"; then
        _chunked_review_write_failed
        return 1
    fi
    CHUNKED_REVIEW_OUTCOME="unparseable"
    return 1
}

# _chunked_review_publish_all <src dest>... — publish private files; any
# failure turns the chunk into a harness `failed` (never leave `ok` with a missing artifact).
_chunked_review_publish_all() {
    while (($# >= 2)); do
        if ! _chunked_review_publish "$1" "$2"; then
            _chunked_review_write_failed
            return 1
        fi
        shift 2
    done
}

# chunked_review_agy_chunk <prompt_file> <timeout_sec> <review_out> <metadata_file> <consumption_file>
# One agy chunk: launch, consumption check, salvage, ONE retry if agy answered in prose (checked
# again), per #1718. Sets CHUNKED_REVIEW_OUTCOME and CHUNKED_REVIEW_CONSUMPTION_STATUS. Writes the
# review text to <review_out>: the salvaged JSON for `ok`, the raw prose for `unparseable`,
# nothing for a failed or unconsumed chunk. Returns 0 only for `ok`.
#
# Every artifact is built in a private temp file and renamed into place at the end, so a symlink
# planted at a predictable output path is replaced, never followed.
chunked_review_agy_chunk() {
    local prompt_file="$1" timeout_sec="$2" review_out="$3" metadata_file="$4" consumption_file="$5"
    local t_review t_meta t_cons rc=0
    CHUNKED_REVIEW_OUTCOME=""
    CHUNKED_REVIEW_CONSUMPTION_STATUS=""
    t_review=$(vendor_invoke_tmpfile)
    t_meta=$(vendor_invoke_tmpfile)
    t_cons=$(vendor_invoke_tmpfile)
    # Every failure path publishes `{}` for a never-consumed chunk, not a 0-byte file.
    if ! _chunked_review_put '{}' "$t_meta" || ! _chunked_review_put '{}' "$t_cons"; then
        _chunked_review_write_failed
        return 1
    fi
    _chunked_review_agy_attempts "$prompt_file" "$timeout_sec" "$t_review" "$t_meta" "$t_cons" || rc=$?
    _chunked_review_publish_all "$t_review" "$review_out" "$t_meta" "$metadata_file" \
        "$t_cons" "$consumption_file" || return 1
    return "$rc"
}

# chunked_review_codex_chunk <prompt_file> <timeout_sec> <review_out> [vendor flags...]
# One codex chunk. Codex has no usage envelope (#1718 D6), so a consumed chunk is recorded
# `unverified`, never `verified`. No retry (matches run_codex_review today).
chunked_review_codex_chunk() {
    local prompt_file="$1" timeout_sec="$2" review_out="$3"
    shift 3
    local stdout_file raw clean t_review
    CHUNKED_REVIEW_OUTCOME=""
    CHUNKED_REVIEW_CONSUMPTION_STATUS=""
    t_review=$(vendor_invoke_tmpfile)
    stdout_file=$(vendor_invoke_tmpfile)
    if ! vendor_invoke codex "$timeout_sec" "$prompt_file" "$stdout_file" "$@"; then
        _chunked_review_failure_outcome
        _chunked_review_publish_all "$t_review" "$review_out" || return 1
        return 1
    fi
    raw=$(cat "$stdout_file")
    if _chunked_review_blank "$raw"; then
        _chunked_review_failure_outcome
        _chunked_review_publish_all "$t_review" "$review_out" || return 1
        return 1
    fi
    CHUNKED_REVIEW_CONSUMPTION_STATUS="unverified"
    clean=$(_chunked_review_salvage "$raw" "") || clean=""
    local rc=0
    if [[ -n "$clean" ]]; then
        _chunked_review_put "$clean"$'\n' "$t_review" || rc=1
        CHUNKED_REVIEW_OUTCOME="ok"
    else
        _chunked_review_put "$raw"$'\n' "$t_review" || rc=1
        CHUNKED_REVIEW_OUTCOME="unparseable"
    fi
    if ((rc != 0)); then
        _chunked_review_write_failed
        _chunked_review_publish_all "$t_review" "$review_out" || return 1
        return 1
    fi
    _chunked_review_publish_all "$t_review" "$review_out" || return 1
    [[ "$CHUNKED_REVIEW_OUTCOME" == "ok" ]]
}

_chunked_review_coverage_failure() {
    VENDOR_INVOKE_CLASS="harness"
    VENDOR_INVOKE_DETAIL="chunk_coverage_failed"
}

# chunked_review_run_lane --vendor agy|codex --lane L --manifest M --results R --timeout S
#     [--allow-unparseable] [--on-chunk FN] [--input FILE] [-- vendor flags for codex]
chunked_review_run_lane() {
    # Per-chunk artifacts hold review text: create them 0600, and put the caller's umask back
    # on every return path.
    local _crl_old_umask _crl_rc=0
    _crl_old_umask=$(umask)
    umask 077
    _chunked_review_run_lane "$@" || _crl_rc=$?
    umask "$_crl_old_umask"
    return "$_crl_rc"
}

_chunked_review_run_lane() {
    local _crl_vendor="" _crl_lane="" _crl_manifest="" _crl_results="" _crl_timeout_sec="" _crl_on_chunk="" _crl_input=""
    local _crl_allow=0
    local _crl_extra=()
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
            --vendor) _crl_vendor="${2:-}"; shift 2 ;;
            --lane) _crl_lane="${2:-}"; shift 2 ;;
            --manifest) _crl_manifest="${2:-}"; shift 2 ;;
            --results) _crl_results="${2:-}"; shift 2 ;;
            --timeout) _crl_timeout_sec="${2:-}"; shift 2 ;;
            --on-chunk) _crl_on_chunk="${2:-}"; shift 2 ;;
            --input) _crl_input="${2:-}"; shift 2 ;;
            --allow-unparseable) _crl_allow=1; shift ;;
            --) shift; _crl_extra=("$@"); break ;;
            *) echo "chunked_review_run_lane: unknown argument: $1" >&2; _chunked_review_coverage_failure; return 1 ;;
        esac
    done
    if [[ -z "$_crl_manifest" || -z "$_crl_results" || ! "$_crl_timeout_sec" =~ ^[1-9][0-9]*$ ]] \
        || [[ ! "$_crl_lane" =~ ^[a-z0-9][a-z0-9_-]{0,31}$ ]] \
        || [[ "$_crl_vendor" != "agy" && "$_crl_vendor" != "codex" ]]; then
        echo "chunked_review_run_lane: --vendor agy|codex, --lane ([a-z0-9][a-z0-9_-]{0,31}), --manifest, --results, --timeout (a positive integer; 0 would mean no timeout) are required" >&2
        _chunked_review_coverage_failure
        return 1
    fi

    if [[ "$_crl_vendor" == "agy" ]] && ((${#_crl_extra[@]} > 0)); then
        echo "chunked_review_run_lane: vendor flags after -- are only passed to codex; agy takes none" >&2
        _chunked_review_coverage_failure
        return 1
    fi

    local _crl_listing _crl_dir _crl_cid _crl_prompt _crl_out _crl_meta _crl_cons _crl_detail _crl_snapshot _crl_t_out _crl_t_cons _crl_t_meta
    local _crl_loop_failed=0
    if ! _crl_listing=$(python3 "$_CHUNKED_REVIEW_LOGIC" list-chunks --manifest "$_crl_manifest"); then
        _chunked_review_coverage_failure
        return 1
    fi
    _crl_dir="$(cd "$(dirname "$_crl_manifest")" && pwd)"

    # fd 3, so a callback or vendor stub that reads stdin cannot consume the chunk listing.
    while IFS=$'\t' read -r _crl_cid _crl_prompt <&3; do
        [[ -n "$_crl_cid" ]] || continue
        _crl_out="$_crl_dir/$_crl_cid.$_crl_lane.out"
        _crl_meta="$_crl_dir/$_crl_cid.$_crl_lane.meta.json"
        _crl_cons="$_crl_dir/$_crl_cid.$_crl_lane.consumption.json"

        # One private snapshot of the planned prompt, hashed against the manifest, is what the
        # vendor receives (and what any retry is built from): the bytes reviewed are then the
        # bytes planned even if the planned file is replaced after this point.
        _crl_snapshot=$(vendor_invoke_tmpfile)
        if cp "$_crl_prompt" "$_crl_snapshot" \
            && python3 "$_CHUNKED_REVIEW_LOGIC" verify-prompt --manifest "$_crl_manifest" \
                --chunk-id "$_crl_cid" --file "$_crl_snapshot"; then
            if [[ "$_crl_vendor" == "agy" ]]; then
                chunked_review_agy_chunk "$_crl_snapshot" "$_crl_timeout_sec" "$_crl_out" "$_crl_meta" "$_crl_cons" || true
            else
                chunked_review_codex_chunk "$_crl_snapshot" "$_crl_timeout_sec" "$_crl_out" ${_crl_extra[@]+"${_crl_extra[@]}"} || true
                _crl_t_cons=$(vendor_invoke_tmpfile)
                _chunked_review_put '{}' "$_crl_t_cons" \
                    && _chunked_review_publish "$_crl_t_cons" "$_crl_cons" || _chunked_review_write_failed
            fi
        else
            # Publish an empty review and `{}` metadata/consumption, as a never-consumed chunk does,
            # so the callback never sees a stale or absent file. A publish failure is not allowed
            # to mask the coverage failure, so the outcome is re-asserted afterwards.
            # Stale files from an earlier run are removed first (rm -f: a file or symlink, never a
            # directory's contents), so a failed write or publish leaves them absent, not stale.
            rm -f "$_crl_out" "$_crl_cons"
            if [[ "$_crl_vendor" == "agy" ]]; then
                rm -f "$_crl_meta"
            fi
            _crl_t_out=$(vendor_invoke_tmpfile)
            _crl_t_cons=$(vendor_invoke_tmpfile)
            _crl_t_meta=$(vendor_invoke_tmpfile)
            if _chunked_review_put "" "$_crl_t_out" && _chunked_review_put '{}' "$_crl_t_cons" \
                && _chunked_review_put '{}' "$_crl_t_meta"; then
                _chunked_review_publish_all "$_crl_t_out" "$_crl_out" "$_crl_t_cons" "$_crl_cons" || true
                if [[ "$_crl_vendor" == "agy" ]]; then
                    _chunked_review_publish "$_crl_t_meta" "$_crl_meta" || true
                fi
            fi
            _chunked_review_coverage_failure
            CHUNKED_REVIEW_OUTCOME="failed"
            CHUNKED_REVIEW_CONSUMPTION_STATUS=""
        fi
        case "$CHUNKED_REVIEW_OUTCOME" in
            ok|unparseable) _crl_detail="$CHUNKED_REVIEW_OUTCOME" ;;
            *) _crl_detail="${VENDOR_INVOKE_DETAIL:-$CHUNKED_REVIEW_OUTCOME}" ;;
        esac
        # Hashes the PLANNED file (AR-8): it must equal the snapshot, or verify-run flags it.
        if ! python3 "$_CHUNKED_REVIEW_LOGIC" record-result --results "$_crl_results" --chunk-id "$_crl_cid" \
            --lane "$_crl_lane" --vendor "$_crl_vendor" --outcome "$CHUNKED_REVIEW_OUTCOME" --detail "$_crl_detail" \
            --prompt-file "$_crl_prompt" --consumption-status "$CHUNKED_REVIEW_CONSUMPTION_STATUS"; then
            _crl_loop_failed=1
            break
        fi
        # A failed callback (rc 127 for a missing one included) fails the lane even on the last
        # chunk, where verify-run would otherwise see a complete record set.
        if [[ -n "$_crl_on_chunk" ]] && ! "$_crl_on_chunk" "$_crl_cid" "$CHUNKED_REVIEW_OUTCOME" "$_crl_out" "$_crl_cons"; then
            _crl_loop_failed=1
            break
        fi
        if [[ "$CHUNKED_REVIEW_OUTCOME" != "ok" ]] \
            && { [[ "$CHUNKED_REVIEW_OUTCOME" != "unparseable" ]] || ((_crl_allow == 0)); }; then
            break
        fi
    done 3<<< "$_crl_listing"

    local _crl_verify=(verify-run --manifest "$_crl_manifest" --results "$_crl_results" --lane "$_crl_lane")
    ((_crl_allow == 1)) && _crl_verify+=(--allow-unparseable)
    [[ -n "$_crl_input" ]] && _crl_verify+=(--input "$_crl_input")
    local _crl_rc=0
    CHUNKED_REVIEW_VERIFY_JSON=$(python3 "$_CHUNKED_REVIEW_LOGIC" "${_crl_verify[@]}") || _crl_rc=$?
    if ((_crl_rc != 0 || _crl_loop_failed == 1)); then
        _chunked_review_coverage_failure
        return 1
    fi
    return 0
}
