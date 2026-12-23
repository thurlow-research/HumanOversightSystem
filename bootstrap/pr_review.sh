#!/usr/bin/env bash
# bootstrap/pr_review.sh — L3 wrapper for the PR-review verdict primitive (#1657)
#
# Wraps get_app_token.sh: mint a short-lived App installation token -> invoke
# scripts/automation/pr_review_cli.py (L2) -> revoke the token. One script
# invocation, no loops or substitution at the call site — see CLAUDE.md
# "Shell usage under the sandbox" for why that matters on Worker/Overseer (an
# unallowlistable command is denied outright, with nobody present to answer
# a prompt — not hung).
#
# Usage (the subcommand is a positional keyword from a closed enum — it
# carries no content, so the argv shape is fixed end to end):
#   bash bootstrap/pr_review.sh submit-verdict    --app <worker|overseer|human> --pr <N> \
#                                                 --event <approve|comment> --tier <SAFE|LOW|MEDIUM|HIGH|CRITICAL> \
#                                                 --body-file <path> [--repo <owner/repo>] \
#                                                 [--disposition <AUTO_MERGE|HUMAN_REQUIRED|PROPOSE_ONLY>] \
#                                                 [--expected-action <APPROVE|REQUEST_CHANGES|DECIDE|DO_NOT_MERGE|NO_ACTION|OTHER>] \
#                                                 [--expected-head <40-hex lowercase SHA>]
#   bash bootstrap/pr_review.sh request-reviewer  --app <worker|overseer|human> --pr <N> \
#                                                 --tier <SAFE|LOW|MEDIUM|HIGH|CRITICAL> \
#                                                 [--reviewer <login>] [--repo <owner/repo>] \
#                                                 [--disposition <HUMAN_REQUIRED|PROPOSE_ONLY>]
#   bash bootstrap/pr_review.sh stamp-status      --app <worker|overseer|human> --pr <N> \
#                                                 [--repo <owner/repo>]
#
# --disposition is REQUIRED for --app overseer on both subcommands and refused
# for the other apps (#2174); --expected-action is required with a
# HUMAN_REQUIRED or PROPOSE_ONLY disposition. --expected-head is required with
# --event approve or --expected-action APPROVE (#2601). This script passes argv
# through and never parses any of these flags (pr_review_cli.py owns them).
#
# --app accepts both `--app overseer` and `--app=overseer` forms.
#
# --body-file only, never inline --body <text> — same rationale as
# post_comment.sh / post_review_thread.sh: review bodies are markdown,
# routinely contain newlines/quotes, and inline text is exactly the
# unallowlistable $(...)/heredoc shell pattern this script exists to
# eliminate. It is also the only safe way to post file-derived content: a
# raw `gh api --field body=@path` silently posts the literal string "@path"
# instead of the file's contents (#752/#1155).
#
# Every disposition the overseer reaches posts exactly one verdict review
# via `submit-verdict` — never a conversation comment
# (bootstrap/post_comment.sh) and never REQUEST_CHANGES (ADR-1657 AD-2:
# rejected at argument-parsing time by pr_review_cli.py; a bot
# CHANGES_REQUESTED above OVERSEER_CEILING has no autonomous clearing actor.
# Use bootstrap/post_review_thread.sh for a blocking, resolvable finding
# instead).
#
# Exit codes (owned entirely by pr_review_cli.py — see its module docstring
# and docs/v0.7.0/TECHNICAL-DESIGN-1657-overseer-review-objects.md §4.0; this
# script never computes one of its own):
#   0 — the requested mutation was performed, or was a verified no-op (skipped: true)
#   1 — operational failure (auth, API error, malformed data, missing config,
#       an unevaluable input)
#   2 — usage error (unknown subcommand/flag, missing required flag, invalid
#       enum value, unreadable --body-file)
#   3 — refusal: the request was well-formed but this wrapper is not
#       permitted to perform it (above-ceiling approve, self-authored
#       approve, no qualifying reviewer trigger). A first-class, expected
#       outcome — never treat a refusal as a bug in the caller.
#
# stdout is exactly one JSON object, always — it is pr_review_cli.py's,
# passed through byte-for-byte. Never suppress this script's stderr (#1523).
#
# Named ARCH-3a deviation (ADR-1357 AMENDMENT-1 §4, AD-7 of ADR-1657): this
# script may refuse from bash, before ever invoking L2, when
# HOS_COMMENT_FORMAT_MODE=enforce and a submit-verdict body fails the #1270
# executive-summary format contract. Reimplementing that contract in Python
# would fork a validator whose entire purpose is that the write paths cannot
# drift apart — one bash implementation with a third caller is the lesser
# evil. This invocation is byte-identical in shape to post_comment.sh:79-86
# and post_review_thread.sh:103-112.
#
# The record schema is owned by pr_review_cli.py alone. This script must
# never grow a JSON literal, a printf/echo to stdout, or any re-derivation
# of a field — adding an envelope field is a change to that module only,
# never to this one.
#
# Requires: bootstrap/get_app_token.sh, bootstrap/revoke_app_token.sh,
# bootstrap/lib/comment_format_check.sh, python3.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$SCRIPT_DIR/.."

RED="\033[31m"; YELLOW="\033[33m"; RESET="\033[0m"
err()  { echo -e "  ${RED}✘${RESET}  $*" >&2; exit 1; }
warn() { echo -e "  ${YELLOW}⚠${RESET}  $*" >&2; }
# Usage errors get exit 2, matching pr_review_cli.py's own exit-2 usage-error
# class (TD-1657 §4.0/§4.6 step 2: this --body precheck exists purely as a
# friendlier message than argparse's own "unrecognized arguments" rejection
# would give — L2's argparse would reject an unknown --body flag as exit 2
# regardless, so this bash-level shortcut must not diverge to exit 1).
err_usage() { echo -e "  ${RED}✘${RESET}  $*" >&2; exit 2; }

# shellcheck source=lib/comment_format_check.sh
source "$SCRIPT_DIR/lib/comment_format_check.sh"

# ── Reject inline --body up front, whatever subcommand this is (#1155 class,
# same message post_comment.sh / post_review_thread.sh use). Matches both
# `--body <text>` and `--body=<text>` — the split form alone missed the
# `=` form, which argparse would otherwise reject only as a generic unknown
# flag (also verify-then-fix, #1657 PR-1 review round 4) ─────────────────
for _arg in "$@"; do
    if [[ "$_arg" == "--body" || "$_arg" == "--body="* ]]; then
        err_usage "--body is not supported — write the body to a file and pass --body-file <path>. Inline text with newlines/quotes is exactly the unallowlistable shell pattern this script exists to eliminate."
    fi
done
unset _arg

# ── Extract, do not validate (ARCH-3a) ──────────────────────────────────────
# Read the three values needed to decide whether to mint a token and
# whether to run the format check: the subcommand token, --app, and
# --body-file. This step emits no JSON, prints no usage text (beyond the
# --body rejection above), and rejects nothing else. An absent or
# unrecognised subcommand/app/body-file simply means the corresponding step
# below is skipped — control still reaches pr_review_cli.py, where argparse
# alone produces the single canonical exit-2 envelope. Python is the sole
# author of the record schema (see header); adding a field there must never
# require editing this script.

SUBCOMMAND=""
if [[ $# -gt 0 && "${1:0:1}" != "-" ]]; then
    SUBCOMMAND="$1"
fi

APP_ROLE=""
BODY_FILE=""
_prev_arg=""
for _arg in "$@"; do
    case "$_arg" in
        --app=*)       APP_ROLE="${_arg#--app=}" ;;
        --body-file=*) BODY_FILE="${_arg#--body-file=}" ;;
    esac
    if [[ "$_prev_arg" == "--app" ]]; then APP_ROLE="$_arg"; fi
    if [[ "$_prev_arg" == "--body-file" ]]; then BODY_FILE="$_arg"; fi
    _prev_arg="$_arg"
done
unset _prev_arg _arg

MINT_TOKEN=false
case "$SUBCOMMAND" in
    submit-verdict|request-reviewer|stamp-status)
        case "$APP_ROLE" in
            worker|overseer|human) MINT_TOKEN=true ;;
        esac
        ;;
esac

# ── Comment-format check (submit-verdict only) — named ARCH-3a deviation ───
# Unconditional #1155 @path-literal guard, then the mode-gated (advisory by
# default) #1270 executive-summary contract — byte-identical usage to
# post_comment.sh:79-86 and post_review_thread.sh:103-112. A missing or
# unreadable --body-file is not decided here: it surfaces as
# pr_review_cli.py's own G5 (exit 2) or argparse's exit-2 usage error.
#
# That "not decided here" claim only holds if this block does not itself
# run the format check against an absent/unreadable file (also
# verify-then-fix, #1657 PR-1 review round 4): hos_cfc_check_overseer_format
# reads the file via `cat ... 2>/dev/null`, so a missing file reads as an
# empty body, which the check reports as "missing the leading **Executive
# summary:** heading" rather than as a missing-file condition — in
# HOS_COMMENT_FORMAT_MODE=enforce with --app overseer that misreport would
# `err` (exit 1, no JSON), pre-empting G5's exit-2 envelope with the wrong
# reason. Gate on file existence/readability first, exactly the condition
# G5 itself checks, so the two never disagree about which of them owns it.
if [[ "$SUBCOMMAND" == "submit-verdict" && -n "$BODY_FILE" && -r "$BODY_FILE" ]]; then
    hos_cfc_check_at_path_literal "$BODY_FILE" || err "$HOS_CFC_REASON"
    hos_cfc_enforce_overseer_format "$BODY_FILE" "$APP_ROLE" warn \
        || err "comment format violation (#1270): $HOS_CFC_REASON"
fi

# ── Mint (only for a recognised network invocation) and register revocation ─
# Revocation of a token THIS script minted is a forced side effect of exiting,
# regardless of the child's exit code. A GH_TOKEN inherited from the caller
# (e.g. the cron cycle's own installation token) is not ours to revoke: on a
# non-minting invocation or a failed mint it would otherwise be killed
# mid-cycle (#2117). _MINT_ATTEMPTED (set once the mint path starts) gates
# the revoke call below.
TOKEN_FILE=""
_HOS_PR_REVIEW_REVOKED=0
_MINT_ATTEMPTED=0
_GH_CONFIG_TMP=""

revoke_token() {
    # Idempotency guard (SHOULD_FIX 6, #1657 PR-1 review round 4): both the
    # signal trap below and the EXIT trap that follows it can reach this
    # function for the same process, and revoke_app_token.sh's own
    # idempotency is no substitute — this guard is what keeps the trap
    # firing exactly once instead of twice.
    if [[ "$_HOS_PR_REVIEW_REVOKED" == "1" ]]; then
        return
    fi
    _HOS_PR_REVIEW_REVOKED=1
    if [[ -n "$TOKEN_FILE" ]]; then
        rm -f "$TOKEN_FILE"
    fi
    if [[ -n "$_GH_CONFIG_TMP" ]]; then
        rm -rf "$_GH_CONFIG_TMP"
    fi
    # bootstrap/revoke_app_token.sh (#1191) — never inline the DELETE curl
    # here: it has no timeout (a network stall inside this EXIT trap would
    # block process exit indefinitely, after pr_review_cli.py already
    # succeeded and printed its envelope, burning a whole unattended cron
    # cycle — MUST_FIX B, #1657 PR-1 review round 2); revoke_app_token.sh
    # bounds the call with --connect-timeout/--max-time. It reads
    # GH_TOKEN from the inherited environment, is idempotent on an absent
    # token, and always exits 0 (fail-open with a warning — the token
    # expires naturally within the hour either way). Only called once the
    # mint path has started (#2117): it revokes whatever GH_TOKEN it
    # inherits, and an inherited one belongs to the caller.
    if [[ "$_MINT_ATTEMPTED" == "1" ]]; then
        bash "$SCRIPT_DIR/revoke_app_token.sh"
    fi
}

# A cron-imposed SIGTERM (or an operator SIGINT) kills this script without
# ever running an EXIT trap on its own — EXIT only fires on a normal return
# or an explicit `exit`, not on death-by-signal — which would leave the
# minted installation token live until its natural expiry (SHOULD_FIX 6,
# #1657 PR-1 review round 4). Route INT/TERM through the same revoke_token,
# then re-raise the signal against the default disposition (after clearing
# our own traps, so the re-raise cannot re-enter this handler) rather than
# calling `exit` with a made-up code, so the parent still observes the
# conventional 128+signal exit status.
_on_signal() {
    local sig="$1"
    revoke_token
    trap - EXIT INT TERM
    kill -s "$sig" "$$"
}
trap revoke_token EXIT
trap '_on_signal INT' INT
trap '_on_signal TERM' TERM

if $MINT_TOKEN; then
    # Scrub inherited credentials before the mint (#2117; same binding fix as
    # TD-1520-S1 §7.1 step 3a): a failed mint must never proceed under the
    # caller's identity. Non-minting invocations skip this and keep the
    # inherited environment, which the CLI then sees untouched. The scrub also
    # clears an ambient HOS_PR_REVIEW_TOKEN_MINT_FAILED so a stale value
    # cannot pick the wrong error wording (#1657 PR-1 review round 3, NIT).
    unset GH_TOKEN GITHUB_TOKEN HOS_BOT_LOGIN HOS_EXPECTED_BOT_LOGIN HOS_PR_REVIEW_TOKEN_MINT_FAILED
    # Set before the mint, not after it: a signal landing between the mint
    # and a later assignment (or a `source` failing partway under set -e)
    # would otherwise skip revoking a live token. After the scrub above any
    # GH_TOKEN can only be one this script minted, and on a failed mint it
    # stays empty, where revoke_app_token.sh is a documented no-op ("No
    # GH_TOKEN set — nothing to revoke", exit 0). Gating on "the mint path
    # ran" closes the window without ever touching an inherited token.
    _MINT_ATTEMPTED=1
    TOKEN_FILE="$(mktemp)"
    if bash "$SCRIPT_DIR/get_app_token.sh" --app "$APP_ROLE" > "$TOKEN_FILE"; then
        # shellcheck source=/dev/null
        source "$TOKEN_FILE"
    else
        # A mint failure is an operational condition, not something bash
        # decides the outcome of (ARCH-3a). Proceed without a token:
        # pr_review_cli.py's own GitHub fetch will then fail and it alone
        # emits the exit-1 envelope naming the cause, so "stdout is exactly
        # one JSON object, always" still holds on this path.
        #
        # HOS_PR_REVIEW_TOKEN_MINT_FAILED tells L2 the root cause: without
        # it, a mint failure surfaces downstream only as "HOS_BOT_LOGIN is
        # unset" (both HOS_BOT_LOGIN and GH_TOKEN come from the same failed
        # mint), which reads as a config problem and masks a transient auth
        # failure that would very likely succeed on the next cron cycle
        # (SHOULD_FIX F, #1657 PR-1 review round 2).
        export HOS_PR_REVIEW_TOKEN_MINT_FAILED=1
        # Warn first: under set -e a mktemp failure below would otherwise abort
        # before the operator learns the mint failed.
        echo "pr_review.sh: warning: failed to mint ${APP_ROLE} token — proceeding without credentials (inherited identity scrubbed)" >&2
        # Neutralise gh's fallback to the host's stored login
        # (~/.config/gh/hosts.yml): after the scrub above and a failed mint
        # that would silently run under an unintended identity (#2117). An
        # empty GH_CONFIG_DIR leaves gh with no stored auth, so the fetch
        # fails and the CLI alone emits the exit-1 envelope.
        _GH_CONFIG_TMP="$(mktemp -d)"
        export GH_CONFIG_DIR="$_GH_CONFIG_TMP"
    fi
    rm -f "$TOKEN_FILE"
    TOKEN_FILE=""
fi

# ── Invoke, passing argv through verbatim and unreordered ──────────────────
# No jq, no capture, no reformatting of the child's stdout — it passes
# straight through so the JSON-envelope contract holds byte-for-byte.
# Stderr is not redirected either.
set +e
python3 "$REPO_ROOT/scripts/automation/pr_review_cli.py" "$@"
RC=$?
set -e

# ── Exit with the child's code unmodified; revoke_token fires via the trap ─
exit "$RC"
