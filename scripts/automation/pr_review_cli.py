#!/usr/bin/env python3
"""
pr_review_cli.py — L2 PR-review write primitive (#1657).

Three subcommands:

1. `submit-verdict` posts exactly one review object (APPROVE or COMMENT, never
REQUEST_CHANGES, ADR-1657 AD-2) recording the overseer's verdict on a PR. It
stamps every overseer verdict that authorizes with the Codex pin (TD-2631-S3 D8).
On a `comment` verdict with a non-merge disposition it appends the head-bound
interim sign-off marker that require_overseer_approval.py reads (#2174), and it
writes an audit record per GitHub write. `--expected-head` binds the verdict to
the head the caller reviewed; it is required with `--event approve` or
`--expected-action APPROVE`, and a mismatch is refused (exit 3,
`expected_head_mismatch`) before anything is posted (#2601).
2. `request-reviewer` requests the CODEOWNERS human as a required reviewer, on
the three conditions ADR-1657 AD-3 pins (above-ceiling tier, CRITICAL tier, or a
protected-surface / CODEOWNERS-human-owned path), or, per ADR-1657-AMENDMENT-1
AM-1 and #2174, whenever the caller passes `--disposition
HUMAN_REQUIRED|PROPOSE_ONLY`.
3. `stamp-status` is read-only: it reports whether the overseer's latest
authorizing verdict on the head carries a current Codex pin stamp (D11).

The overseer must pass `--disposition` on both write subcommands (D-0);
`AUTO_MERGE` is accepted only by `submit-verdict`, so the merge path can never
summon a human.

This module decides the review event and the reviewer trigger itself (it is
the sole author of both, per ADR-1357-AMENDMENT-1 FC-2 — slice 4 calls this
primitive rather than re-deriving its guards). It performs no recompute of
`decide_merge_authority`'s own disposition and merges nothing.

Contract: docs/v0.7.0/TECHNICAL-DESIGN-1657-overseer-review-objects.md §4,
binding conditions in docs/v0.7.0/ADR-1657-overseer-review-objects.md §3.
Invoked exclusively through `bootstrap/pr_review.sh` (L3), which mints the
app token, invokes this module, and passes stdout/exit-code through
verbatim (mirrors ARCH-3a for #1357 — this module is the record schema's
sole author).

Importing this module performs no I/O, no config read, no `gh` call, and no
token mint — the only module-level work is the sys.path bootstrap below,
which makes the CLI cwd-immune (mirrors merge_authority_cli.py:33-38).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import NoReturn

# Import bootstrap: insert this CLI's own repo root at sys.path[0] before
# importing scripts.automation.lib.* so imports resolve regardless of cwd.
_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT_STR = str(_DEFAULT_REPO_ROOT)
if _REPO_ROOT_STR not in sys.path:
    sys.path.insert(0, _REPO_ROOT_STR)

from scripts.automation.lib import github, merge_authority, merge_config  # noqa: E402

SCHEMA_VERSION = 1

SUBCOMMANDS = ("submit-verdict", "request-reviewer", "stamp-status")

_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_PR_RE = re.compile(r"^[0-9]+$")
_VALID_TIERS = ("SAFE", "LOW", "MEDIUM", "HIGH", "CRITICAL")
_NON_MERGE_DISPOSITIONS = ("HUMAN_REQUIRED", "PROPOSE_ONLY")
_VERDICT_DISPOSITIONS = ("AUTO_MERGE",) + _NON_MERGE_DISPOSITIONS
# The checks the overseer's own record must clear before it may approve, with the lowest tier at
# which each applies (ADR-2357 AD-9; later slices add rows without changing the gate's shape).
REQUIRED_OVERSEER_CHECKS = {"second-review": "MEDIUM"}
_EXPECTED_ACTIONS = (
    "APPROVE",
    "REQUEST_CHANGES",
    "DECIDE",
    "DO_NOT_MERGE",
    "NO_ACTION",
    "OTHER",
)


# ---------------------------------------------------------------------------
# Secret redaction for exception text embedded in the envelope (Finding 2,
# #1657 codex adversarial-security second review, CWE-200). Every exception
# this module stringifies into an `error`/`not_verified` field is printed to
# stdout and lands in a committed audit record — a prior review round added
# only an invariant *comment* asserting no code path embeds a secret in an
# exception message; codex correctly pointed out a comment is not
# enforcement. This scrubs the shapes that matter for this module's call
# graph (github.py/subprocess errors): the live GH_TOKEN/GITHUB_TOKEN value
# if present in the environment, Authorization/Bearer header patterns, and
# GitHub installation/PAT-shaped token prefixes.
#
# _AUTH_HEADER_RE redacts the *entire remainder of the line* once an
# Authorization header marker is seen, rather than attempting to identify
# exactly where the credential value starts and ends. This is deliberate
# over-redaction, and it costs some adjacent diagnostic text on the header's
# own line (e.g. a same-line "Accept" header sitting after it in a dict
# repr). That cost is accepted explicitly: this is the third consecutive
# round in which a precise value-boundary match leaked a credential —
# round 3 (agy and codex independently) found a "Bearer"-only optional
# group left non-Bearer schemes ("Authorization: token abc123") in
# plaintext; the following fix scoped the value to end at a quote/comma/
# brace, which then round-4 (codex) found left Python bytes/raw-bytes repr
# prefixes (`b'Bearer ...'`, `rb'...'`) unmatched for any scheme other than
# "Bearer" (the standalone-Bearer layer below only saved the Bearer case by
# accident). Each precise fix revealed a new repr shape the previous one
# didn't anticipate. Redacting to end-of-line closes that class of leak for
# good: it matches the header name in either a plain "Authorization: ..."
# form or a Python dict-repr key ("'Authorization': ...") and discards
# everything after it up to the next newline (or end of string, if the
# marker's line has none — which in a single-line dict/JSON repr also
# swallows the closing brace). A newline is still respected as a boundary,
# so diagnostic text on a *following* line survives untouched.
# ---------------------------------------------------------------------------

_AUTH_HEADER_RE = re.compile(r"(?i)([\"']?\bauthorization\b[\"']?\s*[:=]\s*)(.*)")
_BEARER_ONLY_RE = re.compile(r"(?i)\bbearer\s+\S+")
_GH_TOKEN_SHAPE_RE = re.compile(
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{8,}\b|\bgithub_pat_[A-Za-z0-9_]{8,}\b"
)
_TOKEN_ENV_VARS = ("GH_TOKEN", "GITHUB_TOKEN")


def _scrub_secrets(text: str) -> str:
    """Redact secret-shaped substrings from free-form text before it is
    embedded into the JSON envelope. Order matters: the literal-env-value
    replace runs first since it is the exact live secret, not a shape
    heuristic; the Authorization-header pattern then redacts the rest of
    the line following any Authorization marker, regardless of scheme or
    repr shape (str/bytes/raw-bytes, quoted or not), so nothing after it on
    that line can leak; the standalone-Bearer pattern then catches any
    remaining "Bearer <token>" occurrence not attached to an Authorization
    header; the GitHub token-shape pattern catches any remaining
    installation/PAT-shaped token regardless of context.
    """
    if not text:
        return text
    scrubbed = text
    for env_var in _TOKEN_ENV_VARS:
        token = os.environ.get(env_var, "").strip()
        if token:
            scrubbed = scrubbed.replace(token, "[REDACTED]")
    scrubbed = _AUTH_HEADER_RE.sub(lambda m: f"{m.group(1)}[REDACTED]", scrubbed)
    scrubbed = _BEARER_ONLY_RE.sub("Bearer [REDACTED]", scrubbed)
    scrubbed = _GH_TOKEN_SHAPE_RE.sub("[REDACTED]", scrubbed)
    return scrubbed


def _scrub_exc(exc: BaseException) -> str:
    """`str(exc)`, scrubbed via `_scrub_secrets`. Every f-string in this
    module that interpolates an exception's text into an `error` or
    `not_verified` envelope field must go through this — never `str(exc)`
    directly — so a future github.py/subprocess error that happens to embed
    a token cannot publish it into stdout or the committed audit trail. Keeps
    the exception's own message (scrubbed) rather than dropping it, so the
    envelope stays diagnosable; callers that also want the exception's class
    name compose it themselves (e.g. `f"unhandled {type(exc).__name__}: "
    f"{_scrub_exc(exc)}"`).
    """
    return _scrub_secrets(str(exc))


# ---------------------------------------------------------------------------
# argv-level type validators — usage errors (exit 2), never a decision.
# ---------------------------------------------------------------------------


def _repo_type(value: str) -> str:
    if not _REPO_SLUG_RE.match(value):
        raise argparse.ArgumentTypeError(f"--repo must match owner/repo, got: {value!r}")
    return value


def _pr_type(value: str) -> int:
    if not _PR_RE.match(value):
        raise argparse.ArgumentTypeError(f"--pr must be a positive integer, got: {value!r}")
    return int(value)


def _tier_type(value: str) -> str:
    up = value.upper()
    if up not in _VALID_TIERS:
        # A typo must be loud, not merely conservative (ADR-1657 §4.1) — an
        # unrecognised tier is a usage error, never silently coerced to
        # CRITICAL the way require_tier_ceiling.tier_to_int's own fail-safe
        # default would.
        raise argparse.ArgumentTypeError(f"--tier must be one of {_VALID_TIERS}, got: {value!r}")
    return up


def _head_sha_type(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise argparse.ArgumentTypeError(
            f"--expected-head must be a full 40-character lowercase hex SHA, got: {value!r}"
        )
    return value


def _event_type(value: str) -> str:
    if value == "request_changes":
        raise argparse.ArgumentTypeError(
            "--event request_changes is not supported — REQUEST_CHANGES is excluded "
            "from this primitive's event enum (ADR-1657 AD-2: a bot CHANGES_REQUESTED "
            "has no autonomous clearing actor above OVERSEER_CEILING). Use "
            "bootstrap/post_review_thread.sh for a blocking, resolvable finding instead."
        )
    if value not in ("approve", "comment"):
        raise argparse.ArgumentTypeError(f"--event must be 'approve' or 'comment', got: {value!r}")
    return value


# ---------------------------------------------------------------------------
# The envelope and the single-producer argparse error path.
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _envelope(
    *,
    subcommand: str | None = None,
    repo: str | None = None,
    repo_root: str | None = None,
    pr: int | None = None,
    config_source: str | None = None,
    app_role: str | None = None,
    error: str | None = None,
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "subcommand": subcommand,
        "computed_at": _now_iso(),
        "repo": repo,
        "repo_root": repo_root,
        "pr": pr,
        "config_source": config_source,
        "app_role": app_role,
        "not_verified": [],
        "error": error,
    }


class _UsageExit(Exception):
    """Raised by _EnvelopeArgumentParser.error() instead of calling
    sys.exit, so main() stays the sole owner of process-exit decisions."""

    def __init__(self, code: int):
        super().__init__(f"usage error, exit {code}")
        self.code = code


class _EnvelopeArgumentParser(argparse.ArgumentParser):
    """An ArgumentParser whose error() emits the envelope on stdout (stdout
    is exactly one JSON object, always — including on a usage error) and
    the human-readable usage text on stderr, then raises _UsageExit(2)
    rather than calling sys.exit directly.

    `add_subparsers()` propagates this class to every subparser it creates
    (`kwargs.setdefault('parser_class', type(self))`), so an error at the
    subcommand level uses the same envelope-producing error().
    """

    def error(self, message: str) -> NoReturn:
        record = _envelope(error=f"usage: {message}")
        print(json.dumps(record))
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        raise _UsageExit(2)


def _build_parser() -> _EnvelopeArgumentParser:
    """Build the argv contract (§4.1). --tier is required on both
    write subcommands, uniformly (stamp-status takes none). The one identity-keyed exception is --disposition
    (required for --app overseer, refused otherwise: ADR-1657-AM1 AM-6). Help is disabled
    everywhere so an unrecognised -h/--help is a plain usage error (exit 2
    via error()) rather than argparse's own sys.exit(0) help path, keeping
    main() the sole exit-code author.
    """
    parser = _EnvelopeArgumentParser(prog="pr_review_cli.py", add_help=False)
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    common = _EnvelopeArgumentParser(add_help=False)
    common.add_argument("--app", required=True, choices=("worker", "overseer", "human"))
    common.add_argument("--repo", type=_repo_type, default=None)
    common.add_argument("--pr", type=_pr_type, required=True)
    common.add_argument("--tier", type=_tier_type, required=True)

    submit_p = subparsers.add_parser("submit-verdict", parents=[common], add_help=False)
    submit_p.add_argument("--event", type=_event_type, required=True)
    submit_p.add_argument("--body-file", required=True)
    submit_p.add_argument("--disposition", choices=_VERDICT_DISPOSITIONS, default=None)
    submit_p.add_argument("--expected-action", choices=_EXPECTED_ACTIONS, default=None)
    submit_p.add_argument("--expected-head", type=_head_sha_type, default=None)

    request_p = subparsers.add_parser("request-reviewer", parents=[common], add_help=False)
    request_p.add_argument("--reviewer", default=None)
    request_p.add_argument("--disposition", choices=_NON_MERGE_DISPOSITIONS, default=None)

    status_p = subparsers.add_parser("stamp-status", add_help=False)
    status_p.add_argument("--app", required=True, choices=("worker", "overseer", "human"))
    status_p.add_argument("--repo", type=_repo_type, default=None)
    status_p.add_argument("--pr", type=_pr_type, required=True)

    return parser


# ---------------------------------------------------------------------------
# Handler plumbing
# ---------------------------------------------------------------------------


@dataclass
class _Context:
    repo_root: Path
    config: merge_config.MergeConfig
    app_role: str


@dataclass
class _Outcome:
    payload: dict
    exit_code: int
    error: str | None = None
    not_verified: list[str] = field(default_factory=list)
    repo: str | None = None
    pr: int | None = None


@dataclass
class _Preamble:
    """Shared read state both subcommands need (§4.2)."""

    repo: str
    owner: str
    repo_name: str
    bot_login: str
    pr_obj: dict
    head_sha: str
    author_login: str
    requested_reviewers: list[str]
    reviews: list[dict]
    not_verified: list[str]


def _resolve_repo_or_fail(
    args: argparse.Namespace, ctx: _Context
) -> tuple[str, str, str] | _Outcome:
    """Resolve owner/repo, or return a ready-to-emit exit-1/exit-3 _Outcome.

    An explicit --repo is a formatting convenience only, never an
    authorization boundary (MUST_FIX 2, #1657 PR-1 review round 4):
    `merge_config.resolve_repo_slug` only regex-validates the slug shape and
    returns it verbatim, and this primitive performs state-changing GitHub
    writes with an App installation token that may have multi-repo access.
    So an explicit --repo that does not match the slug resolved from this
    checkout's own `origin` remote is refused (exit 3) before any GitHub
    call is made — never after, since a wrong-repo PR fetch would itself be
    the cross-repo leak this guard exists to prevent. This check lives here,
    not in merge_config.resolve_repo_slug, because merge_config is shared
    with the read-only merge_authority_cli and must not change behaviour for
    it.
    """
    try:
        repo = merge_config.resolve_repo_slug(ctx.repo_root, explicit=args.repo)
    except merge_config.ConfigError as exc:
        return _Outcome(payload={}, exit_code=1, error=_scrub_exc(exc))

    if args.repo is not None:
        try:
            origin_repo = merge_config.resolve_repo_slug(ctx.repo_root, explicit=None)
        except merge_config.ConfigError as exc:
            return _Outcome(
                payload={},
                exit_code=1,
                error=(
                    f"--repo could not be verified against the local checkout's "
                    f"origin remote: {_scrub_exc(exc)}"
                ),
            )
        if repo.lower() != origin_repo.lower():
            return _Outcome(
                payload={"refused": True, "refusal_reason": "repo_scope_mismatch"},
                exit_code=3,
                repo=repo,
            )
        # One spelling: record, raise and lock lookups are case-sensitive (CWE-178).
        repo = origin_repo

    owner, repo_name = repo.split("/", 1)
    return repo, owner, repo_name


def _resolve_preamble(args: argparse.Namespace, ctx: _Context) -> _Preamble | _Outcome:
    """§4.2 steps 3-6: resolve repo, HOS_BOT_LOGIN, the PR object, and the
    reviews list. Identical for both subcommands."""
    resolved = _resolve_repo_or_fail(args, ctx)
    if isinstance(resolved, _Outcome):
        return resolved
    repo, owner, repo_name = resolved

    bot_login = os.environ.get("HOS_BOT_LOGIN", "").strip()
    if not bot_login:
        mint_failed = os.environ.get("HOS_PR_REVIEW_TOKEN_MINT_FAILED", "").strip() == "1"
        if mint_failed:
            # pr_review.sh sets this when get_app_token.sh itself exited
            # non-zero — GH_TOKEN and HOS_BOT_LOGIN are exported together by
            # that one script, so a mint failure and a genuine configuration
            # problem are otherwise indistinguishable from here (SHOULD_FIX
            # F, #1657 PR-1 review round 2): a transient auth failure must
            # not be reported as if the environment were misconfigured, since
            # that masks "retry next cycle" behind "your config is broken".
            error = (
                "GitHub App token mint failed (bootstrap/get_app_token.sh "
                "exited non-zero) — HOS_BOT_LOGIN was never set as a result. "
                "This is a mint failure, not a configuration problem; it will "
                "very likely succeed on the next cycle"
            )
        else:
            error = (
                "HOS_BOT_LOGIN is unset or empty in the environment — the acting "
                "bot's identity is load-bearing for the self-authored and "
                "already-approved guards and must never be inferred (GitHub App "
                "installation tokens return an error on GET /user)"
            )
        return _Outcome(
            payload={},
            exit_code=1,
            error=error,
            repo=repo,
            pr=args.pr,
        )

    try:
        pr_obj = github.get_pull(owner, repo_name, args.pr)
    except github.GitHubError as exc:
        return _Outcome(
            payload={},
            exit_code=1,
            error=f"failed to fetch PR #{args.pr}: {_scrub_exc(exc)}",
            repo=repo,
            pr=args.pr,
        )
    if pr_obj is None:
        return _Outcome(
            payload={},
            exit_code=1,
            error=f"PR #{args.pr} not found",
            repo=repo,
            pr=args.pr,
        )

    not_verified: list[str] = []
    head_sha = (pr_obj.get("head") or {}).get("sha")
    if not head_sha:
        return _Outcome(
            payload={},
            exit_code=1,
            error=f"PR #{args.pr} has no usable head.sha",
            not_verified=["commit_id: PR object had no usable head.sha"],
            repo=repo,
            pr=args.pr,
        )

    author_login = (pr_obj.get("user") or {}).get("login", "")
    requested_reviewers = [
        r.get("login", "") for r in (pr_obj.get("requested_reviewers") or []) if r.get("login")
    ]

    try:
        reviews = github.list_pull_reviews(owner, repo_name, args.pr)
    except github.GitHubError as exc:
        return _Outcome(
            payload={},
            exit_code=1,
            error=f"failed to fetch reviews: {_scrub_exc(exc)}",
            repo=repo,
            pr=args.pr,
        )

    review_comments_count = pr_obj.get("review_comments")
    if not reviews and isinstance(review_comments_count, int) and review_comments_count > 0:
        not_verified.append(
            f"reviews: list_pull_reviews returned empty but PR reports "
            f"review_comments={review_comments_count} — possible inconsistent read"
        )

    return _Preamble(
        repo=repo,
        owner=owner,
        repo_name=repo_name,
        bot_login=bot_login,
        pr_obj=pr_obj,
        head_sha=head_sha,
        author_login=author_login,
        requested_reviewers=requested_reviewers,
        reviews=reviews,
        not_verified=not_verified,
    )


def _load_require_tier_ceiling():
    """Load require_tier_ceiling.py by file path (scripts/framework is not
    an importable package — TD-VF-4). Same idiom as
    merge_config._load_require_tier_ceiling and
    require_overseer_approval.py:48-55; do not re-implement tier ordering
    (ADR-1657 §4.3)."""
    path = Path(__file__).resolve().parents[1] / "framework" / "require_tier_ceiling.py"
    spec = importlib.util.spec_from_file_location("hos_require_tier_ceiling_pr_review", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_require_overseer_approval():
    """Load require_overseer_approval.py by file path — the single source of
    the interim sign-off marker grammar (#2174), so the writer here and the
    gate that reads it cannot drift."""
    path = Path(__file__).resolve().parents[1] / "framework" / "require_overseer_approval.py"
    spec = importlib.util.spec_from_file_location("hos_require_overseer_approval_pr_review", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_audit(event: dict, ctx: _Context) -> tuple[str | None, str | None]:
    """Write one audit record; (repo-relative path, None) or (None, scrubbed
    failure text). Never raises: the GitHub write has already landed, so a
    failed audit write must not turn into an exit 1 that halts the overseer
    and loses the record permanently (the idempotency guards would skip the
    write next cycle). audit_log is imported here so importing this module
    stays I/O-free."""
    try:
        from scripts.oversight.lib import audit_log

        relpath = audit_log.write_event(event, root=str(ctx.repo_root))
    except Exception as exc:  # noqa: BLE001 — see docstring
        failure = f"audit write failed: {_scrub_exc(exc)}"
        print(f"pr_review_cli: {failure}", file=sys.stderr)
        return None, failure
    return os.path.join("audit", "log", relpath), None


def _disposition_usage_error(args: argparse.Namespace, ctx: _Context) -> _Outcome | None:
    """D-0: --disposition is mandatory for --app overseer (a silent omission
    would recreate #1668: nobody summoned, gate red)."""
    if ctx.app_role == "overseer" and args.disposition is None:
        return _Outcome(
            payload={},
            exit_code=2,
            error="--disposition is required for --app overseer",
        )
    return None


def _disposition_identity_refusal(
    args: argparse.Namespace, ctx: _Context, pre: _Preamble, base: dict
) -> _Outcome | None:
    """D-1: a disposition marks a sign-off only the overseer identity may make."""
    if args.disposition is None:
        return None
    if ctx.app_role == "overseer" and pre.bot_login.lower() == ctx.config.overseer_handle.lower():
        return None
    return _Outcome(
        payload={
            **base,
            "refused": True,
            "refusal_reason": "disposition_requires_overseer_identity",
        },
        exit_code=3,
        not_verified=pre.not_verified,
        repo=pre.repo,
        pr=args.pr,
    )


_SIGNOFF_SENTENCE_APPROVE = (
    "Overseer interim sign-off (#2174): this review does not approve the PR. "
    "The merge now waits only on a designated human's approval of commit `{sha12}`; "
    "the overseer merges it on its next cycle after that approval, once checks are "
    "green and every review thread is resolved."
)
_SIGNOFF_SENTENCE_AGAINST = (
    "Overseer interim sign-off (#2174): this review does not approve the PR, and "
    "the overseer recommends against merging it as it stands (see above). The "
    "overseer's required check no longer blocks. A designated human who approves "
    "commit `{sha12}`, after resolving the overseer's open review threads, "
    "overrides this recommendation and makes the PR mergeable."
)
_SIGNOFF_SENTENCE_DECIDE = (
    "Overseer interim sign-off (#2174): this review does not approve the PR. "
    "The overseer's recommendation is stated above, and the decision is yours. "
    "The overseer's required check no longer blocks. A designated human who "
    "approves commit `{sha12}`, after resolving the overseer's open review "
    "threads, makes the PR mergeable."
)
_SIGNOFF_SENTENCE_NEUTRAL = (
    "Overseer interim sign-off (#2174): this review does not approve the PR; "
    "what the overseer asks of you is stated above. The overseer's required "
    "check no longer blocks. A designated human who approves commit `{sha12}`, "
    "after resolving the overseer's open review threads, makes the PR mergeable."
)
# Explicit per-action table (#2245): an action with no entry raises KeyError
# rather than falling back to a sentence that could contradict the review.
_SIGNOFF_SENTENCES = {
    "APPROVE": _SIGNOFF_SENTENCE_APPROVE,
    "REQUEST_CHANGES": _SIGNOFF_SENTENCE_AGAINST,
    "DO_NOT_MERGE": _SIGNOFF_SENTENCE_AGAINST,
    "DECIDE": _SIGNOFF_SENTENCE_DECIDE,
    "OTHER": _SIGNOFF_SENTENCE_NEUTRAL,
}


def _with_interim_signoff(body: str, disposition: str, action: str, head_sha: str) -> str:
    """Effective body for a non-merge `comment` verdict: the agent's body, the
    action-dependent visible sentence, then the machine-readable marker."""
    roa = _load_require_overseer_approval()
    template = _SIGNOFF_SENTENCES[action]
    sentence = template.format(sha12=head_sha[:12])
    marker = roa.render_interim_marker(disposition, action, head_sha)
    return body.rstrip("\n") + "\n\n" + sentence + "\n\n" + marker + "\n"


def _load_codeowners_module():
    """Load scripts/oversight/codeowners.py by file path (it is not an
    importable package). Same idiom as
    merge_authority_cli.py._load_codeowners_module — the canonical
    CODEOWNERS module for this side of the trust boundary (ADR-1657 AD-4).
    Loaded lazily, only from inside a handler, so importing this CLI stays
    side-effect-free."""
    path = Path(__file__).resolve().parents[1] / "oversight" / "codeowners.py"
    spec = importlib.util.spec_from_file_location("hos_oversight_codeowners_pr_review", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# submit-verdict
# ---------------------------------------------------------------------------


# submit_pull_review itself is called with retries=0 — it is a
# non-idempotent POST with no idempotency key, so this module, not
# github.py's generic retry loop, decides how to recover from an ambiguous
# failure. It does not retry the POST in-process (#1657 PR-1 review round
# 3, MUST_FIX): GET /pulls/{n}/reviews publishes no read-after-write
# guarantee relative to the write that just failed, so a single recheck
# that comes back empty cannot distinguish "the write never landed" from
# "it landed but this GET hasn't caught up yet" — retrying in that second
# case would create a genuine duplicate, which is exactly the failure this
# recovery exists to prevent. The safe recovery for that residual case is
# the next cron cycle's fresh preamble read (G3/G4 dedup correctly once any
# lag has resolved), not a bounded retry here.


def _find_matching_review(
    owner: str,
    repo_name: str,
    pr_number: int,
    bot_login: str,
    head_sha: str,
    expected_state: str,
    body_text: str,
) -> dict | None:
    """Re-fetch reviews and look for the one this exact write would have
    created, for ambiguous-POST recovery. Returns the review dict or None.
    May itself raise github.GitHubError — callers must handle it (the
    recheck is a real network call and can fail too).

    Must compare `body` as well as (bot_login, commit_id, state) (#1657
    PR-1 review round 3, MUST_FIX): G4 deliberately permits multiple
    distinct COMMENT reviews on the same head SHA across cycles — its own
    comparison is byte-identical and never suppresses a body that differs
    by so much as a character. Without the body check here, a prior
    cycle's stale-content review (same bot, same head, same state) is
    indistinguishable from the write that just failed, and this function
    would report success for a write that never landed.
    """
    for review in github.list_pull_reviews(owner, repo_name, pr_number):
        reviewer_login = (review.get("user") or {}).get("login", "")
        if (
            reviewer_login.lower() == bot_login.lower()
            and review.get("commit_id") == head_sha
            and review.get("state") == expected_state
            and review.get("body", "") == body_text
        ):
            return review
    return None


def _verdict_payload_base(
    event: str, tier: str, ceiling: str, pr_author: str, disposition: str | None
) -> dict:
    return {
        "disposition": disposition,
        "marker_appended": False,
        "posted": False,
        "skipped": False,
        "skip_reason": None,
        "refused": False,
        "refusal_reason": None,
        "event_requested": event,
        "review_id": None,
        "review_state": None,
        "review_url": None,
        "commit_id": None,
        "tier": tier,
        "overseer_ceiling": ceiling,
        "pr_author": pr_author,
        "body_bytes": None,
        "pin_stamp": None,
        "prior_stamp_status": None,
    }


def _load_osr():
    """The overseer second-review module, imported at call time (#2357). Every submit-verdict
    calls it, because the check marker goes on comment verdicts as well as approvals; the
    import is deferred so importing this CLI stays free of the vendor-report parsers."""
    from scripts.automation.lib import overseer_second_review

    return overseer_second_review


def _base_tip(pre: _Preamble) -> str | None:
    return (pre.pr_obj.get("base") or {}).get("sha")


def _marker_record(osr, ctx: _Context, pre: _Preamble, pr: int) -> dict | None:
    """The record the AD-4 marker describes when G1c did not accept one (TD 10.2)."""
    return osr.marker_record(
        ctx.repo_root, repo=pre.repo, pr=pr, head_sha=pre.head_sha, base_tip=_base_tip(pre)
    )


def _body_has_marker(body_text: str, roa, osr) -> bool:
    """True when the body opens the interim sign-off marker on a line, or names the check marker
    or the pin stamp anywhere (NFKC-normalized, case-folded)."""
    if any(line.lstrip().startswith(roa.MARKER_PREFIX) for line in body_text.splitlines()):
        return True
    normalized = unicodedata.normalize("NFKC", body_text).casefold()
    needle = osr.CHECK_MARKER_PREFIX.removeprefix("<!-- ")
    return needle in normalized or roa.PIN_STAMP_NEEDLE in normalized


# ---------------------------------------------------------------------------
# The Codex pin stamp (#2631 S3, TD-2631-S3 D8/D9)
# ---------------------------------------------------------------------------

_EVENT_STAMP_UNAVAILABLE = "overseer-pin-stamp-unavailable"
# The deferring reasons, and the name each takes when a head is stuck (D8 item 7).
_STUCK_REASONS = {"lock_timeout": "lock_stuck", "not_approved": "not_approved_stuck"}


class _StampUnavailable(ValueError):
    """No stamp can be written; `reason` is hold_record, no_record, vendor_shortfall,
    not_approved or invalid_record."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _pin_stamp_for(
    record: dict | None, head_sha: str, tier: str, *, interim: bool, roa, osr
) -> str:
    """The stamp line `record` supports at `tier` (D8 rules a-c). Reads no environment and
    resolves no pin: the record's own values are what ran."""
    if record is not None and record.get("status") != "final":
        raise _StampUnavailable("hold_record")
    if record is None and not interim:
        raise _StampUnavailable("no_record")
    needed = osr.vendors_list(osr.required_vendorset(tier))
    if record is None:
        if needed:
            raise _StampUnavailable("no_record")
        return roa.render_pin_stamp(head_sha, None)
    ran = record.get("vendors_run")
    if not isinstance(ran, (list, tuple)) or not all(isinstance(v, str) for v in ran):
        raise _StampUnavailable("invalid_record")
    if any(vendor not in ran for vendor in needed):
        raise _StampUnavailable("vendor_shortfall")
    if not osr.record_approves(record, osr.required_vendorset(tier)):
        raise _StampUnavailable("not_approved")
    codex = None
    if "codex" in ran:
        codex = (record.get("codex_model"), record.get("codex_effort"))
    try:
        return roa.render_pin_stamp(head_sha, codex)
    except ValueError:
        raise _StampUnavailable("invalid_record") from None


def _stuck_reason(
    ctx: _Context, pre: _Preamble, pr: int, current: str, osr
) -> tuple[str, str | None]:
    """(`current`, or its _stuck name, and any audit read failure). `current` is lock_timeout or
    not_approved. Counts the newest unbroken run of refusals of either reason for this head; a
    failed read counts as none (D8 item 7, SR4-T1)."""
    count = 0
    failure = None
    try:
        from scripts.oversight.lib import audit_log

        for line in audit_log.read_stream(str(ctx.repo_root)):
            rec = json.loads(line)
            if (rec.get("repo"), rec.get("pr"), rec.get("head_sha")) != (
                pre.repo,
                pr,
                pre.head_sha,
            ):
                continue
            event = rec.get("event")
            if event == _EVENT_STAMP_UNAVAILABLE and rec.get("reason") in _STUCK_REASONS:
                count += 1
            elif event in (_EVENT_STAMP_UNAVAILABLE, "overseer-interim-signoff"):
                count = 0
    except Exception as exc:  # noqa: BLE001 — the refusal never depends on this read
        count = 0
        failure = f"audit read failed: {_scrub_exc(exc)}"
        print(f"pr_review_cli: {failure}", file=sys.stderr)
    reason = _STUCK_REASONS[current] if count + 1 >= osr.PENDING_STUCK_AT else current
    return reason, failure


def _refuse_pin_stamp(
    args: argparse.Namespace,
    ctx: _Context,
    pre: _Preamble,
    reason: str,
    tier: str | None,
    record: dict | None,
    read_failure: str | None,
) -> _Outcome:
    """Exit 1, nothing posted, one audit event. A failed audit write changes neither."""
    not_verified = list(pre.not_verified)
    if read_failure:
        not_verified.append(read_failure)
    vendors_run = record.get("vendors_run") if record is not None else None
    audit_record, failure = _write_audit(
        {
            "event": _EVENT_STAMP_UNAVAILABLE,
            "pr": args.pr,
            "repo": pre.repo,
            "head_sha": pre.head_sha,
            "head12": pre.head_sha[:12],
            "reason": reason,
            "event_requested": args.event,
            "expected_action": args.expected_action,
            "tier": tier,
            "vendors_run": vendors_run,
            "actor": pre.bot_login,
            "timestamp": _now_iso(),
        },
        ctx,
    )
    if failure:
        not_verified.append(failure)
    return _Outcome(
        payload={"audit_record": audit_record},
        exit_code=1,
        error=(
            f"pin_stamp_unavailable: {reason}: could not build the Codex pin stamp; "
            "refusing to post an unstamped authorizing verdict"
        ),
        not_verified=not_verified,
        repo=pre.repo,
        pr=args.pr,
    )


def _build_pin_stamp(
    args: argparse.Namespace,
    ctx: _Context,
    pre: _Preamble,
    gate,
    roa,
    osr,
) -> tuple[str, dict | None] | _Outcome:
    """The stamp line for an authorizing overseer verdict and the record it was built from, or
    the refusal (D8 items 1-7)."""
    interim = args.event != "approve"
    tier = None
    record = None
    read_failure = None
    try:
        if interim:
            state = osr.stamp_tier(
                ctx.repo_root,
                repo=pre.repo,
                pr=args.pr,
                head_sha=pre.head_sha,
                base_tip=_base_tip(pre),
                argv_tier=args.tier,
            )
            tier = state.tier
            if state.invalid:
                raise _StampUnavailable("invalid_record")
            record = state.record
        elif gate is None or gate.record is None:
            raise _StampUnavailable("no_record")
        else:
            record = gate.record
            tier = gate.diag["required_tier"]
        line = _pin_stamp_for(record, pre.head_sha, tier, interim=interim, roa=roa, osr=osr)
        return line, record
    except _StampUnavailable as exc:
        reason = exc.reason
        if reason == "not_approved":  # SR4-T1: bounded, like a lock timeout
            reason, read_failure = _stuck_reason(ctx, pre, args.pr, reason, osr)
    except osr.KeyedLockTimeout:
        reason, read_failure = _stuck_reason(ctx, pre, args.pr, "lock_timeout", osr)
    except osr.KeyedLockUnavailable:
        reason = "lock_unavailable"
    except OSError:
        reason = "io_error"
    except ValueError:
        reason = "base_unpinned"
    return _refuse_pin_stamp(args, ctx, pre, reason, tier, record, read_failure)


def _pin_stamp_value(stamp_line: str, roa) -> str:
    codex = roa.parse_pin_stamp(stamp_line).codex
    return "none" if codex is None else f"{codex[0]}/{codex[1]}"


def _prior_stamp_status(body: object, stamp_line: str | None, roa) -> str:
    """How an earlier verdict's stamp differs from the new one (D8 item 10). Compares stamps
    only, so it is never pin_unavailable."""
    old = roa.parse_pin_stamp(body)
    new = roa.parse_pin_stamp(stamp_line)
    if isinstance(old, str):
        return old
    if old.head != new.head:
        return "head_mismatch"
    if (old.codex is None) != (new.codex is None):
        return "mismatch"
    return "stale"


def _record_signoff(
    payload: dict,
    not_verified: list[str],
    args: argparse.Namespace,
    ctx: _Context,
    pre: _Preamble,
    action: str | None,
) -> None:
    """Audit a posted non-merge verdict (on either event: an approve is itself
    the sign-off and requirement 5 still needs it recorded). Mutates payload
    and not_verified in place; sets audit_record on every posted verdict."""
    if args.disposition not in _NON_MERGE_DISPOSITIONS:
        payload["audit_record"] = None
        return
    record, failure = _write_audit(
        {
            "event": "overseer-interim-signoff",
            "pr": args.pr,
            "repo": pre.repo,
            "head_sha": pre.head_sha,
            "disposition": args.disposition,
            "expected_action": action,
            "event_requested": args.event,
            "review_id": payload.get("review_id"),
            "review_state": payload.get("review_state"),
            "marker_appended": payload.get("marker_appended"),
            "pin_stamp": payload.get("pin_stamp"),
            "prior_stamp_status": payload.get("prior_stamp_status"),
            "actor": pre.bot_login,
            "timestamp": _now_iso(),
        },
        ctx,
    )
    payload["audit_record"] = record
    if failure:
        not_verified.append(failure)


def _cmd_submit_verdict(args: argparse.Namespace, ctx: _Context) -> _Outcome:
    usage_error = _disposition_usage_error(args, ctx)
    if usage_error is not None:
        return usage_error

    # D-0b — an approval must name the head the caller proved (#2601).
    if (args.expected_action == "APPROVE" or args.event == "approve") and (
        args.expected_head is None
    ):
        return _Outcome(
            payload={},
            exit_code=2,
            error="--expected-head is required with --event approve or --expected-action APPROVE",
        )

    pre = _resolve_preamble(args, ctx)
    if isinstance(pre, _Outcome):
        return pre

    ceiling_name = ctx.config.overseer_ceiling.name
    base = _verdict_payload_base(
        args.event, args.tier, ceiling_name, pre.author_login, args.disposition
    )

    # H-0 — the single fetched head must be the one the caller reviewed; checked
    # before every other gate, skip and write so nothing attaches to another head.
    if args.expected_head is not None and pre.head_sha != args.expected_head:
        return _Outcome(
            payload={
                **base,
                "refused": True,
                "refusal_reason": "expected_head_mismatch",
                "commit_id": pre.head_sha,
                "expected_head": args.expected_head,
            },
            exit_code=3,
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )
    require_tier_ceiling = _load_require_tier_ceiling()

    # D-1 — a disposition is only valid from the overseer identity.
    refusal = _disposition_identity_refusal(args, ctx, pre, {**base, "commit_id": pre.head_sha})
    if refusal is not None:
        return refusal

    # D-2 — the disposition must be consistent with the event (a disposition
    # bug, so halt rather than silently post the wrong thing).
    if (args.disposition == "AUTO_MERGE" and args.event != "approve") or (
        args.disposition == "PROPOSE_ONLY" and args.event != "comment"
    ):
        return _Outcome(
            payload={
                **base,
                "refused": True,
                "refusal_reason": "disposition_event_mismatch",
                "commit_id": pre.head_sha,
            },
            exit_code=3,
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # D-3 — the expected action must match the disposition.
    non_merge = args.disposition in _NON_MERGE_DISPOSITIONS
    action = args.expected_action
    if non_merge and action in (None, "NO_ACTION"):
        d3_error = (
            f"--expected-action (not NO_ACTION) is required with --disposition {args.disposition}"
        )
    elif args.disposition == "PROPOSE_ONLY" and action != "APPROVE":
        d3_error = "--disposition PROPOSE_ONLY requires --expected-action APPROVE"
    elif args.disposition == "AUTO_MERGE" and action not in (None, "NO_ACTION"):
        d3_error = "--disposition AUTO_MERGE accepts no --expected-action other than NO_ACTION"
    else:
        d3_error = None
    if d3_error is not None:
        return _Outcome(
            payload={},
            exit_code=2,
            error=d3_error,
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # G0 — --app never authorizes an approve on its own (MUST_FIX 1, #1657
    # PR-1 review round 4). Elsewhere ctx.app_role/args.app is only ever
    # echoed into the envelope and no gate below reads it, so without this
    # check `--app worker --event approve` on a PR the worker did not author
    # would clear G1/G2 and post a real APPROVE review under the wrong
    # identity. Only the overseer app may ever request approve; non-approve
    # events (comment) are unaffected for every app role.
    if args.event == "approve" and ctx.app_role != "overseer":
        payload = {
            **base,
            "refused": True,
            "refusal_reason": "approve_requires_overseer_identity",
            "commit_id": pre.head_sha,
        }
        return _Outcome(
            payload=payload,
            exit_code=3,
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # G0b — --app alone is caller-supplied argv, trivially spoofable (Finding
    # 1, #1657 codex adversarial-security second review, CWE-863): G0 above
    # only proves the caller *claimed* --app overseer, not that it is. Cross-
    # check against the acting identity `pre.bot_login` resolved from
    # HOS_BOT_LOGIN (available here because _resolve_preamble already ran)
    # against the configured overseer handle. This is defence-in-depth, not
    # a cryptographic binding — HOS_BOT_LOGIN is itself environment-supplied,
    # so a caller that controls both --app and the environment defeats this
    # too. The authoritative protection is that GitHub attributes the posted
    # review to whoever owns the App installation token used for the POST,
    # and scripts/framework/require_overseer_approval.py checks that
    # attributed login before treating the review as a real approval — this
    # gate only narrows the window in which a mismatched identity can reach
    # the POST at all. Kept as a distinct refusal_reason from G0's (rather
    # than folded into it) so the audit envelope can tell "wrong --app" apart
    # from "right --app, wrong actual identity".
    if args.event == "approve" and pre.bot_login.lower() != ctx.config.overseer_handle.lower():
        payload = {
            **base,
            "refused": True,
            "refusal_reason": "approve_requires_overseer_identity_match",
            "commit_id": pre.head_sha,
        }
        return _Outcome(
            payload=payload,
            exit_code=3,
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # G1 — never approve above OVERSEER_CEILING (mechanises overseer.md:54:
    # require_tier_ceiling.py fails any PR the overseer approved above its
    # ceiling, so an approval there is never recoverable by the caller).
    if args.event == "approve" and require_tier_ceiling.tier_exceeds_ceiling(
        args.tier, ceiling_name
    ):
        payload = {
            **base,
            "refused": True,
            "refusal_reason": "above_ceiling_approve",
            "commit_id": pre.head_sha,
        }
        return _Outcome(
            payload=payload,
            exit_code=3,
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # G2 — never approve a PR this overseer App itself authored (mechanises
    # overseer.md:53).
    if args.event == "approve" and pre.author_login.lower() == pre.bot_login.lower():
        payload = {
            **base,
            "refused": True,
            "refusal_reason": "self_authored",
            "commit_id": pre.head_sha,
        }
        return _Outcome(
            payload=payload,
            exit_code=3,
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # G1c — never approve a head the overseer's own second review has not cleared (#2357, AD-9).
    # The record, the raise file and the head all live in this clone, so a refusal here is
    # mechanical: a missing, unverifiable or non-approving record can never become an approval.
    osr = _load_osr()
    gate = None
    if args.event == "approve" and osr.CHECK in REQUIRED_OVERSEER_CHECKS:
        gate = osr.approval_gate(
            ctx.repo_root,
            repo=pre.repo,
            pr=args.pr,
            head_sha=pre.head_sha,
            base_tip=_base_tip(pre),
            argv_tier=args.tier,
        )
        if not gate.ok:
            payload = {
                **base,
                "refused": True,
                "refusal_reason": gate.reason,
                "commit_id": pre.head_sha,
                "second_review": gate.diag,
            }
            return _Outcome(
                payload=payload,
                exit_code=3,
                not_verified=pre.not_verified,
                repo=pre.repo,
                pr=args.pr,
            )

    # The pin stamp (#2631 S3 D8). An approve needs it here, because G3 compares it; an
    # interim APPROVE builds it at the check-marker step. Only the overseer's verdicts are
    # read by anything, so no other role is stamped.
    roa = _load_require_overseer_approval()
    stamp_line = None
    if args.event == "approve" and ctx.app_role == "overseer":
        stamp = _build_pin_stamp(args, ctx, pre, gate, roa, osr)
        if isinstance(stamp, _Outcome):
            return stamp
        stamp_line, _ = stamp
        base["pin_stamp"] = _pin_stamp_value(stamp_line, roa)

    # G3 — the overseer's latest verdict on this exact head already approves it with the same
    # stamp: skip, no POST. The same selection as G6 and R7; an older match never suppresses.
    if args.event == "approve":
        verdict = roa.latest_overseer_verdict_on_head(
            pre.reviews, ctx.config.overseer_handle, pre.head_sha
        )
        if verdict is not None and str(verdict.get("state", "")).upper() == "APPROVED":
            if roa.parse_pin_stamp(verdict["body"]) == roa.parse_pin_stamp(stamp_line):
                payload = {
                    **base,
                    "skipped": True,
                    "skip_reason": "already_approved_on_head",
                    "review_id": verdict.get("id"),
                    "review_state": verdict.get("state"),
                    "review_url": verdict.get("html_url"),
                    "commit_id": pre.head_sha,
                }
                return _Outcome(
                    payload=payload,
                    exit_code=0,
                    not_verified=pre.not_verified,
                    repo=pre.repo,
                    pr=args.pr,
                )
            base["prior_stamp_status"] = _prior_stamp_status(verdict["body"], stamp_line, roa)

    # Read and validate the body file. Logically this is G5 ("body file
    # absent, unreadable, or empty"), evaluated here — ahead of G4 — because
    # G4's byte-identical comparison needs the body's content; G5 is a
    # precondition of evaluating G4, not a later, independent check.
    try:
        body_text = Path(args.body_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        # UnicodeDecodeError is a ValueError subclass, not an OSError — a
        # body file with invalid UTF-8 bytes must still exit 2 per G5's
        # table, not fall through to main()'s generic exit-1 catch-all.
        return _Outcome(
            payload={},
            exit_code=2,
            error=f"--body-file unreadable: {_scrub_exc(exc)}",
            repo=pre.repo,
            pr=args.pr,
        )
    if not body_text.strip():
        return _Outcome(
            payload={},
            exit_code=2,
            error=f"--body-file is empty: {args.body_file}",
            repo=pre.repo,
            pr=args.pr,
        )

    # D-4 — defence in depth: the agent never writes a marker; this wrapper appends them. A line
    # that opens the interim sign-off marker is refused on every disposition (a mere mention of
    # it mid-line is fine). Any mention of the check marker's name is refused, anywhere in the
    # body, after NFKC normalization and case-folding (#2357 AR27). The pin stamp's name too.
    if _body_has_marker(body_text, roa, osr):
        return _Outcome(
            payload={},
            exit_code=2,
            error="body_contains_marker: the body must not contain a sign-off or check marker",
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # D-5 — keeps G6's key honest: the human-visible text and the key agree.
    if non_merge and f"Expected action: **{action.replace('_', ' ')}**" not in body_text:
        return _Outcome(
            payload={},
            exit_code=2,
            error=(
                "expected_action_not_in_body: the body must contain "
                f"'Expected action: **{action.replace('_', ' ')}**'"
            ),
            not_verified=pre.not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # Effective body: for a non-merge `comment` verdict, append the visible
    # sentence and marker. Everything below (G4, G6, the POST, recovery) uses
    # this, not the file's bytes. An `approve` is never marked: it already
    # passes require-overseer-approval and "does not approve" would be false.
    marker_appended = non_merge and args.event == "comment"
    if marker_appended:
        body_text = _with_interim_signoff(body_text, args.disposition, action, pre.head_sha)

    # The overseer's check marker (#2357 AD-4, #2358): code appends it, never the model. It is
    # added after the interim sign-off so that marker's own parser is unaffected.
    check_marker = None
    if ctx.app_role == "overseer":
        if marker_appended and action == "APPROVE":
            # The check marker names the record the stamp was built from (SR2-T1).
            stamp = _build_pin_stamp(args, ctx, pre, gate, roa, osr)
            if isinstance(stamp, _Outcome):
                return stamp
            stamp_line, record = stamp
            base["pin_stamp"] = _pin_stamp_value(stamp_line, roa)
        else:
            record = gate.record if gate is not None else _marker_record(osr, ctx, pre, args.pr)
        # Order: agent body, interim sentence and marker, stamp, check marker (final line).
        if stamp_line is not None:
            body_text = body_text.rstrip("\n") + "\n\n" + stamp_line + "\n"
        try:
            check_marker = osr.check_marker(pr=args.pr, head_sha=pre.head_sha, record=record)
        except ValueError:
            return _Outcome(
                payload={},
                exit_code=1,
                error=(
                    "check_marker_unavailable: could not build the check marker; "
                    "refusing to post an unmarked verdict"
                ),
                not_verified=pre.not_verified,
                repo=pre.repo,
                pr=args.pr,
            )
        body_text = body_text.rstrip("\n") + "\n\n" + check_marker + "\n"

    # G4 — an identical COMMENT verdict already posted on this exact head:
    # skip, no POST. Narrow by design (byte-identical body, same head SHA):
    # it never suppresses an approval and never suppresses a body that
    # differs by so much as a character, so it cannot hide new information.
    # Unmarked verdicts only: a marked interim sign-off is revoked by any later
    # overseer verdict on the head (the gate reads only the latest verdict), so
    # a historical byte-identical sign-off must not suppress a re-sign-off.
    # For marked verdicts G6 alone decides, against the LATEST verdict.
    if args.event == "comment" and not marker_appended:
        for review in pre.reviews:
            reviewer_login = (review.get("user") or {}).get("login", "")
            if (
                review.get("state") == "COMMENTED"
                and reviewer_login.lower() == pre.bot_login.lower()
                and review.get("commit_id") == pre.head_sha
                and review.get("body", "") == body_text
            ):
                payload = {
                    **base,
                    "skipped": True,
                    "skip_reason": "identical_comment_verdict_on_head",
                    "review_id": review.get("id"),
                    "review_state": review.get("state"),
                    "review_url": review.get("html_url"),
                    "commit_id": pre.head_sha,
                }
                return _Outcome(
                    payload=payload,
                    exit_code=0,
                    not_verified=pre.not_verified,
                    repo=pre.repo,
                    pr=args.pr,
                )

    # G6 — the interim sign-off for this (head, expected action) already
    # stands: skip, no POST. Keyed on the action, not the disposition or the
    # narrative (ADR-1657-AM1 AM-3): #761 flips PROPOSE_ONLY to HUMAN_REQUIRED
    # on the overseer's own reviewer request, which is not new information.
    if marker_appended:
        verdict = roa.latest_overseer_verdict_on_head(
            pre.reviews, ctx.config.overseer_handle, pre.head_sha
        )
        signoff = roa.valid_interim_signoff(verdict, pre.head_sha) if verdict else None
        same_action = signoff is not None and signoff[1] == action
        # An APPROVE sign-off stands only with the same stamp (D8 item 9).
        same_stamp = action != "APPROVE" or (
            same_action and roa.parse_pin_stamp(verdict["body"]) == roa.parse_pin_stamp(stamp_line)
        )
        if same_action and not same_stamp:
            base["prior_stamp_status"] = _prior_stamp_status(verdict["body"], stamp_line, roa)
        if same_action and same_stamp:
            payload = {
                **base,
                "skipped": True,
                "skip_reason": "interim_signoff_on_head",
                "review_id": verdict.get("id"),
                "review_state": verdict.get("state"),
                "review_url": verdict.get("html_url"),
                "commit_id": pre.head_sha,
            }
            return _Outcome(
                payload=payload,
                exit_code=0,
                not_verified=pre.not_verified,
                repo=pre.repo,
                pr=args.pr,
            )

    gh_event = "APPROVE" if args.event == "approve" else "COMMENT"
    expected_state = "APPROVED" if args.event == "approve" else "COMMENTED"

    not_verified = list(pre.not_verified)
    try:
        result = github.submit_pull_review(
            pre.owner, pre.repo_name, args.pr, gh_event, body_text, pre.head_sha
        )
    except github.GitHubError as exc:
        status = getattr(exc, "status_code", None)
        if status == 422:
            return _Outcome(
                payload={},
                exit_code=1,
                error=(
                    f"commit_id {pre.head_sha} is stale (422) — the worker likely "
                    f"pushed between the read and this write: {_scrub_exc(exc)}"
                ),
                repo=pre.repo,
                pr=args.pr,
            )
        if status is not None and status < 500:
            # A definite client-side rejection: GitHub processed the
            # request and refused it, so no review object was created —
            # not ambiguous.
            return _Outcome(
                payload={},
                exit_code=1,
                error=f"failed to submit review: {_scrub_exc(exc)}",
                repo=pre.repo,
                pr=args.pr,
            )
        # Ambiguous failure (no parseable status, a timeout, or a 5xx —
        # submit_pull_review is called with retries=0 specifically so this
        # module decides deliberately, never github.py's generic retry
        # loop): the POST may have already reached GitHub and created a
        # review despite the failed response. Recheck once — deliberately
        # not in a retry loop, see the comment above _find_matching_review.
        try:
            existing = _find_matching_review(
                pre.owner,
                pre.repo_name,
                args.pr,
                pre.bot_login,
                pre.head_sha,
                expected_state,
                body_text,
            )
        except github.GitHubError as recheck_exc:
            return _Outcome(
                payload={},
                exit_code=1,
                error=(
                    f"failed to submit review ({_scrub_exc(exc)}) and the post-failure "
                    f"recheck also failed: {_scrub_exc(recheck_exc)}"
                ),
                not_verified=not_verified,
                repo=pre.repo,
                pr=args.pr,
            )
        if existing is not None:
            payload = {
                **base,
                "posted": True,
                "review_id": existing.get("id"),
                "review_state": existing.get("state"),
                "review_url": existing.get("html_url"),
                "commit_id": existing.get("commit_id"),
                "body_bytes": len(body_text.encode("utf-8")),
                "marker_appended": marker_appended,
                "check_marker": check_marker,
            }
            if gate is not None:
                payload["second_review"] = gate.diag
            not_verified.append(
                f"review posted despite an ambiguous submit_pull_review response: {_scrub_exc(exc)}"
            )
            _record_signoff(payload, not_verified, args, ctx, pre, action)
            return _Outcome(
                payload=payload,
                exit_code=0,
                not_verified=not_verified,
                repo=pre.repo,
                pr=args.pr,
            )
        # The recheck came back empty: this write's outcome is genuinely
        # indeterminate from here. Do not retry in-process (see the comment
        # above _find_matching_review) — report failure and let the next
        # cron cycle's fresh preamble read reconcile via G3/G4.
        return _Outcome(
            payload={},
            exit_code=1,
            error=(
                f"failed to submit review, and the post-failure recheck found "
                f"no matching review — outcome indeterminate, not retrying "
                f"in-process; the next cron cycle's preamble read will "
                f"reconcile via G3/G4: {_scrub_exc(exc)}"
            ),
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # Read-back verification: a verdict that did not land as requested must
    # never report success.
    result_state = result.get("state")
    result_body = result.get("body") or ""
    if result_state != expected_state:
        return _Outcome(
            payload={},
            exit_code=1,
            error=(
                f"review posted but read-back state was {result_state!r}, "
                f"expected {expected_state!r}"
            ),
            repo=pre.repo,
            pr=args.pr,
        )
    if result_body.startswith("@/"):
        return _Outcome(
            payload={},
            exit_code=1,
            error=(
                "review posted but read-back body starts with '@/' — an @path "
                "literal was stored instead of file content (#752)"
            ),
            repo=pre.repo,
            pr=args.pr,
        )

    payload = {
        **base,
        "posted": True,
        "review_id": result.get("id"),
        "review_state": result_state,
        "review_url": result.get("html_url"),
        "commit_id": result.get("commit_id"),
        "body_bytes": len(body_text.encode("utf-8")),
        "marker_appended": marker_appended,
        "check_marker": check_marker,
    }
    if gate is not None:
        payload["second_review"] = gate.diag
    _record_signoff(payload, not_verified, args, ctx, pre, action)
    return _Outcome(
        payload=payload,
        exit_code=0,
        not_verified=not_verified,
        repo=pre.repo,
        pr=args.pr,
    )


# ---------------------------------------------------------------------------
# request-reviewer
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TriggerResult:
    above_ceiling: bool
    critical_tier: bool
    protected_surface: bool
    triggered: bool
    non_merge_disposition: bool = False


def evaluate_reviewer_trigger(
    tier: str,
    ceiling: str,
    changed_files: list[str],
    repo_root,
    disposition: str | None = None,
) -> TriggerResult:
    """Pure predicate implementing the human-reviewer trigger scoping.
    ADR-1657 AD-3 is superseded for non-merge dispositions by the #1936
    ruling and #2174 (ADR-1657-AMENDMENT-1 AM-1); with no disposition the
    scoping is unchanged. No I/O beyond touches_protected_surface's own
    surfaces-file read.

    `critical_tier` is kept as its own term even though it is currently
    implied by `above_ceiling` (ceiling is HIGH): the ruling names the
    CRITICAL path separately, and `machine-accounts.env` permits the
    ceiling to be re-tuned — folding the terms together would let a future
    ceiling change silently drop the CRITICAL trigger.
    """
    require_tier_ceiling = _load_require_tier_ceiling()
    above_ceiling = require_tier_ceiling.tier_exceeds_ceiling(tier, ceiling)
    critical_tier = tier.upper() == "CRITICAL"
    protected_surface = merge_authority.touches_protected_surface(changed_files, str(repo_root))
    non_merge_disposition = disposition in _NON_MERGE_DISPOSITIONS
    triggered = above_ceiling or critical_tier or protected_surface or non_merge_disposition
    return TriggerResult(
        above_ceiling=above_ceiling,
        critical_tier=critical_tier,
        protected_surface=protected_surface,
        triggered=triggered,
        non_merge_disposition=non_merge_disposition,
    )


def _reviewer_payload_base(
    trigger: TriggerResult, changed_file_count: int, head_sha: str, disposition: str | None
) -> dict:
    return {
        "disposition": disposition,
        "requested": False,
        "skipped": False,
        "skip_reason": None,
        "refused": False,
        "refusal_reason": None,
        "resolved_reviewer": None,
        "resolution_source": None,
        "codeowners_owners": [],
        "codeowners_team_owners": [],
        "trigger": {
            "above_ceiling": trigger.above_ceiling,
            "critical_tier": trigger.critical_tier,
            "protected_surface": trigger.protected_surface,
            "non_merge_disposition": trigger.non_merge_disposition,
        },
        "matched_protected_paths": [],
        "changed_file_count": changed_file_count,
        "head_sha": head_sha,
    }


def _cmd_request_reviewer(args: argparse.Namespace, ctx: _Context) -> _Outcome:
    usage_error = _disposition_usage_error(args, ctx)
    if usage_error is not None:
        return usage_error

    pre = _resolve_preamble(args, ctx)
    if isinstance(pre, _Outcome):
        return pre

    refusal = _disposition_identity_refusal(args, ctx, pre, {})
    if refusal is not None:
        return refusal

    try:
        files = github.list_pull_files(pre.owner, pre.repo_name, args.pr)
    except github.GitHubError as exc:
        return _Outcome(
            payload={},
            exit_code=1,
            error=f"failed to fetch changed files: {_scrub_exc(exc)}",
            repo=pre.repo,
            pr=args.pr,
        )
    changed_files = [f["filename"] for f in files if f.get("filename")]

    trigger = evaluate_reviewer_trigger(
        args.tier,
        ctx.config.overseer_ceiling.name,
        changed_files,
        ctx.repo_root,
        args.disposition,
    )
    base = _reviewer_payload_base(trigger, len(changed_files), pre.head_sha, args.disposition)

    if not trigger.triggered:
        # Step 4 — fail-closed on an unevaluable trigger: a false "not
        # triggered" from an empty file list would silently skip a human
        # gate, so this is an operational failure (exit 1), never the
        # scoping refusal (exit 3).
        if not changed_files:
            return _Outcome(
                payload={},
                exit_code=1,
                error=(
                    "0 changed files reported — the protected-surface trigger "
                    "could not be evaluated"
                ),
                not_verified=pre.not_verified,
                repo=pre.repo,
                pr=args.pr,
            )

        # Step 3 — the ruling's scoping implemented as a mechanism (ARCH-3:
        # the refusal payload also carries codeowners_human_owned, purely
        # observational — never escalated to a trigger).
        codeowners_module = _load_codeowners_module()
        codeowners_human_owned = None
        not_verified = list(pre.not_verified)
        try:
            required, _matched, _reason = codeowners_module.check_pr_files(
                changed_files, ctx.repo_root, set(ctx.config.bot_accounts)
            )
            codeowners_human_owned = required
        except Exception as exc:  # noqa: BLE001 — observational only, never fatal
            not_verified.append(f"codeowners_human_owned: check_pr_files raised: {_scrub_exc(exc)}")

        payload = {
            **base,
            "refused": True,
            "refusal_reason": "no_qualifying_trigger",
            "codeowners_human_owned": codeowners_human_owned,
        }
        return _Outcome(
            payload=payload,
            exit_code=3,
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # Step 5 — resolve the reviewer.
    not_verified = list(pre.not_verified)
    if args.reviewer:
        login = args.reviewer.strip()
        # Strip a leading '@' (SHOULD_FIX 5, #1657 PR-1 review round 4):
        # left un-stripped, the bot-account and PR-author self-request
        # checks below compare against un-prefixed logins and both miss,
        # and GitHub itself 422s a "@login" reviewer request. Same idiom as
        # scripts/oversight/codeowners.py's owner-normalisation.
        login = login[1:] if login.startswith("@") else login
        source = "explicit-flag"
        codeowners_owners: list[str] = []
        codeowners_team_owners: list[str] = []
    else:
        # Deliberately unguarded here (unlike check_pr_files above, whose
        # try/except is observational per ARCH-3): a raised exception —
        # e.g. an undecodable CODEOWNERS file — falls through to main()'s
        # catch-all, which still emits exactly one JSON envelope (exit 1).
        codeowners_module = _load_codeowners_module()
        resolution = codeowners_module.resolve_human_reviewer(
            changed_files,
            ctx.repo_root,
            set(ctx.config.bot_accounts),
            ctx.config.human_reviewer,
        )
        login = (resolution.login or "").strip()
        source = resolution.source
        codeowners_owners = resolution.codeowners_owners
        codeowners_team_owners = resolution.codeowners_team_owners
        if resolution.note:
            not_verified.append(f"resolver note: {resolution.note}")

    # Step 7's fail-closed terminal checks, applied to whichever login came
    # out of resolution above OR an explicit --reviewer (§4.5: --reviewer
    # skips steps 1-6 only, never step 7).
    if not login:
        return _Outcome(
            payload={},
            exit_code=1,
            error=(
                "resolved reviewer login is empty — machine-accounts.env's "
                "HUMAN_REVIEWER must not be skipped (fail-closed if absent)"
            ),
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )
    bot_accounts_lower = {b.lower() for b in ctx.config.bot_accounts}
    if login.lower() in bot_accounts_lower or login.lower().endswith("[bot]"):
        return _Outcome(
            payload={},
            exit_code=1,
            error=(
                f"resolved reviewer {login!r} is a bot account — requesting a bot "
                "as 'the human reviewer' would look like a satisfied gate and be none"
            ),
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )
    if login.lower() == pre.author_login.lower():
        if args.disposition is not None:
            # On a PR the human authored they are already the named actor;
            # halting here would stall the overseer every cycle (#2174).
            return _Outcome(
                payload={
                    **base,
                    "skipped": True,
                    "skip_reason": "reviewer_is_pr_author",
                    "resolved_reviewer": login,
                    "resolution_source": source,
                    "codeowners_owners": codeowners_owners,
                    "codeowners_team_owners": codeowners_team_owners,
                },
                exit_code=0,
                not_verified=not_verified,
                repo=pre.repo,
                pr=args.pr,
            )
        return _Outcome(
            payload={},
            exit_code=1,
            error=(
                f"resolved reviewer {login!r} is the PR author — GitHub would "
                "422 this request anyway"
            ),
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    # Step 6 — idempotency, and I2, the livelock guard. I2 is not an
    # optimisation: decide_merge_authority returns HUMAN_REQUIRED on an
    # outstanding request from human_reviewer before it ever checks for a
    # human approval, so re-requesting a reviewer who has already reviewed
    # this exact head re-adds them to requested_reviewers and flips an
    # approved PR back to HUMAN_REQUIRED every cycle, forever, with the
    # approval sitting on the PR unread.
    requested_lower = {r.lower() for r in pre.requested_reviewers}
    if login.lower() in requested_lower:
        payload = {
            **base,
            "skipped": True,
            "skip_reason": "already_requested",
            "resolved_reviewer": login,
            "resolution_source": source,
            "codeowners_owners": codeowners_owners,
            "codeowners_team_owners": codeowners_team_owners,
        }
        return _Outcome(
            payload=payload,
            exit_code=0,
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    for review in pre.reviews:
        reviewer_login = (review.get("user") or {}).get("login", "")
        if reviewer_login.lower() == login.lower() and review.get("commit_id") == pre.head_sha:
            payload = {
                **base,
                "skipped": True,
                "skip_reason": "already_reviewed_head",
                "resolved_reviewer": login,
                "resolution_source": source,
                "codeowners_owners": codeowners_owners,
                "codeowners_team_owners": codeowners_team_owners,
            }
            return _Outcome(
                payload=payload,
                exit_code=0,
                not_verified=not_verified,
                repo=pre.repo,
                pr=args.pr,
            )

    # Step 7 (of §4.4) — the write.
    try:
        github.request_reviewers(pre.owner, pre.repo_name, args.pr, [login])
    except github.GitHubError as exc:
        status = getattr(exc, "status_code", None)
        return _Outcome(
            payload={
                "resolved_reviewer": login,
                "resolution_source": source,
                "codeowners_owners": codeowners_owners,
                "codeowners_team_owners": codeowners_team_owners,
            },
            exit_code=1,
            error=f"failed to request reviewer {login!r} (status={status}): {_scrub_exc(exc)}",
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )
    except ValueError as exc:
        return _Outcome(
            payload={},
            exit_code=1,
            error=_scrub_exc(exc),
            not_verified=not_verified,
            repo=pre.repo,
            pr=args.pr,
        )

    matched_protected_paths = [
        f
        for f in changed_files
        if merge_authority.touches_protected_surface([f], str(ctx.repo_root))
    ]

    payload = {
        **base,
        "requested": True,
        "resolved_reviewer": login,
        "resolution_source": source,
        "codeowners_owners": codeowners_owners,
        "codeowners_team_owners": codeowners_team_owners,
        "matched_protected_paths": matched_protected_paths,
    }
    record, failure = _write_audit(
        {
            "event": "overseer-reviewer-requested",
            "pr": args.pr,
            "repo": pre.repo,
            "head_sha": pre.head_sha,
            "disposition": args.disposition,
            "reviewer": login,
            "resolution_source": source,
            "trigger": base["trigger"],
            "actor": pre.bot_login,
            "timestamp": _now_iso(),
        },
        ctx,
    )
    payload["audit_record"] = record
    if failure:
        not_verified.append(failure)
    return _Outcome(
        payload=payload,
        exit_code=0,
        not_verified=not_verified,
        repo=pre.repo,
        pr=args.pr,
    )


# ---------------------------------------------------------------------------
# stamp-status
# ---------------------------------------------------------------------------


def _cmd_stamp_status(args: argparse.Namespace, ctx: _Context) -> _Outcome:
    """Does the overseer's latest authorizing verdict on the head carry a current stamp?
    Strictly read-only: no post, label or audit write (TD-2631-S3 D11 item 1)."""
    pre = _resolve_preamble(args, ctx)
    if isinstance(pre, _Outcome):
        return pre

    roa = _load_require_overseer_approval()
    verdict = roa.latest_overseer_verdict_on_head(
        pre.reviews, ctx.config.overseer_handle, pre.head_sha
    )
    payload = {
        "stamp_status": "no_verdict",
        "head_sha": pre.head_sha,
        "review_id": None,
        "stamp_pin": None,
        "local_pin": None,
    }
    if verdict is not None:
        payload["review_id"] = verdict.get("id")
        signoff = roa.valid_interim_signoff(verdict, pre.head_sha)
        approved = str(verdict.get("state", "")).upper() == "APPROVED"
        if not (approved or (signoff is not None and signoff[1] == "APPROVE")):
            payload["stamp_status"] = "not_authorizing"
        else:
            osr = _load_osr()
            local = osr.resolve_codex_pin(osr._MODULE_TOOLS_ROOT)
            payload["stamp_status"] = roa.check_pin_stamp(
                verdict["body"], pre.head_sha, lambda: local
            )
            stamp = roa.parse_pin_stamp(verdict["body"])
            if not isinstance(stamp, str):
                payload["stamp_pin"] = "none" if stamp.codex is None else "/".join(stamp.codex)
            payload["local_pin"] = None if local is None else "/".join(local)
    return _Outcome(
        payload=payload,
        exit_code=0,
        not_verified=pre.not_verified,
        repo=pre.repo,
        pr=args.pr,
    )


_HANDLERS = {
    "submit-verdict": _cmd_submit_verdict,
    "request-reviewer": _cmd_request_reviewer,
    "stamp-status": _cmd_stamp_status,
}


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None, *, repo_root: str | Path | None = None) -> int:
    """Parse argv, dispatch to one subcommand handler, print exactly one
    JSON record, and return the exit code. Never calls sys.exit itself.

    `repo_root` is a keyword-only, test-only injection point — `argparse`
    never defines it and the `__main__` block never populates it from
    `sys.argv`, so it is unreachable from any command line.
    """
    resolved_root = Path(repo_root).resolve() if repo_root is not None else _DEFAULT_REPO_ROOT

    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except _UsageExit as exc:
        return exc.code

    subcommand: str = args.subcommand

    try:
        config = merge_config.resolve_config(resolved_root)
    except merge_config.ConfigError as exc:
        record = _envelope(
            subcommand=subcommand,
            repo_root=str(resolved_root),
            pr=args.pr,
            app_role=args.app,
            error=_scrub_exc(exc),
        )
        print(json.dumps(record))
        return 1

    ctx = _Context(repo_root=resolved_root, config=config, app_role=args.app)
    try:
        outcome = _HANDLERS[subcommand](args, ctx)
    except Exception as exc:  # noqa: BLE001 — catch-all guarantees the
        # envelope invariant ("stdout is exactly one JSON object, always")
        # against any exception a handler doesn't itself catch, mirroring
        # the merge_config.ConfigError handling above. Handlers that need a
        # specific, narrower exit code (e.g. G5's exit 2 for an unreadable
        # --body-file) catch that exception at the call site so it never
        # reaches here.
        #
        # Finding 2 (#1657 codex adversarial-security second review,
        # CWE-200): a prior round (SHOULD_FIX H) relied on an invariant
        # comment alone — "no code path may raise an exception embedding
        # GH_TOKEN" — which is not enforcement. `_scrub_exc` below redacts
        # the shapes that matter (the live GH_TOKEN/GITHUB_TOKEN values, any
        # Authorization header value whatever its scheme, standalone Bearer
        # values, and GitHub token-shaped prefixes) so this boundary no
        # longer depends on every future github.py/subprocess error message
        # staying clean by convention.
        record = _envelope(
            subcommand=subcommand,
            repo_root=str(resolved_root),
            pr=args.pr,
            config_source=config.config_source,
            app_role=args.app,
            error=f"unhandled {type(exc).__name__}: {_scrub_exc(exc)}",
        )
        print(json.dumps(record))
        return 1

    record = _envelope(
        subcommand=subcommand,
        repo=outcome.repo,
        repo_root=str(resolved_root),
        pr=args.pr,
        config_source=config.config_source,
        app_role=args.app,
        error=outcome.error,
    )
    record["not_verified"] = outcome.not_verified
    record.update(outcome.payload)
    print(json.dumps(record))
    return outcome.exit_code


if __name__ == "__main__":
    sys.exit(main())
