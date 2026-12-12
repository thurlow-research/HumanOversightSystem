#!/usr/bin/env python3
"""select_work_candidates.py — the deterministic, author-trust-gated
work-selection entry point (S2 of #1540, fix path for #1539).

Protected surface. AD-3's single entry point: query + trust + authorization +
ordering. This is the ONLY way work candidates are produced — both
`bin/hos-cron`'s pre-computed context block and `bootstrap/worker-cron-prompt.md`
Step 2's fallback invoke this exact command (§2.4, §2.5 of
docs/v0.7.0/TECHNICAL-DESIGN-1540-S1-S2-intake-trust-gate.md, revision 8).

It never writes to GitHub — no labels, no comments, no state, no cache, no
resume cursor (FR7/AD-4: every cycle re-derives from live state).

Exit codes (§2.2, AM-32):
  0 = a determination the gate can STATE the extent of, with at least one
      candidate emitted OR with `complete=yes`.
  3 = DEGRADED. `complete=no` AND stdout EMPTY. The gate ran, could not
      finish looking, and is saying so rather than claiming an empty queue.
      NOT an error, NOT fail-closed.
  2 = fail closed. stdout EMPTY. Exactly one `select_work_candidates: <token>`
      line on stderr (plus a remediation line for the four F1/F2/F3/F4 rows).

The algorithm's order is part of the contract (§2.3, AM-19/AM-29):
  A args -> B config (incl. LAZY tier resolution) -> C list (PAGINATED)
  D1 drop PR records (free) -> D2 drop EXCLUDED_LABELS; report PARKED_LABEL (free)
  D2b drop native-blocked / parent records; set aside unreadable-summary records (free)
  D3 requester_verdict (free) -> D4 trusted -> eligible, zero cost (free)
  D-rank: rank the WHOLE set (free) -- precedes D5, never move it below
  D5: walk the ranked list; pay per untrusted record (events query)
  E: sort the admitted set into emission order -> F: report

Two orders, deliberately different (AM-29, TP-1):
  WALK  = (stage, rank, number DESC)  -- a reachability decision, total by
          construction (issue numbers are unique; no tie-break needed).
  EMIT  = (stage, rank, number ASC)   -- #901's documented FIFO-within-band.

`stage` is the "already started" key (#2155, #2629): 0 = the issue's NEWEST
local `worker-<N>-*` attempt branch is live and its content is not yet on
origin/main (merging it into origin/main would change the tree, or conflict -- a
content test, so squash, rebase and cherry-pick landings all count as landed),
1 = a TECHNICAL-DESIGN for N is merged on origin/main (an ADR alone leaves a
spec still to write), 2 = neither. "Newest" is ranked by the creation stamp in
the name suffix (-YYMMDDHHMMSS-<n>); a missing, unparseable or future-dated
(over 300 s ahead) stamp ranks below every valid one, ties go to the later
activity time, then the greatest refname. Only the newest attempt is judged: if
it is stale or landed the issue is not stage 0, with no fallback to an older
branch (old unlanded attempts are kept on purpose by readopt reap-orphans and
must not jump the queue). "Live" means activity within `DEFAULT_GRACE_DAYS`
(strictly: exactly the grace is stale), where activity is the later of the
committer date and the last reflog update, each ignored when over 300 s in the
future; no usable time means stale. Deliberate deviation from #2629's "or has
an open PR" condition (architect ruling, option (b)): no GitHub read is added,
because a worker-authored open PR already blocks new work through the New-work
directive, and the one case lost -- a stale-branch issue with an open PR --
falls back to plain priority order, which is the pre-#2155 behaviour. Stage 0
and the ignored attempts are reported on stderr as `INFO started` and
`INFO started-ignored` lines (stdout is unchanged). Stage ordering sorts BEFORE
priority so started work finishes before new work begins, and it leads the WALK
order so the max-candidates clamp cannot drop a started low-priority issue. It
costs zero API requests (local git against `_REPO_ROOT` only) and is fail-safe:
if git cannot answer, every candidate is stage 2 and one WARN line is emitted --
it only reorders, never drops a candidate or changes an exit code.

Every bounded list fetch in this module issues ONE `gh api` invocation PER
PAGE, with `page=` and `per_page=100` literally in the endpoint's query
string -- never `--paginate` (which on gh 2.45.0 fetches every page with no
cap and cannot be stopped by a request-budget stop test) and never `-f`/`-F`
(which silently switches the request method to POST). A page shorter than
100 raw items ends the history (§1.4's per-page fetch rule, revision 8 /
RP5-1). No `--repo-root` flag exists (AD-13): the repo root is derived from
this file's own location, never from a caller-supplied path.

The authorizing act (FR29(b), AR-9 — the consumer-facing statement this
shipped module carries so a consumer receiving the gate is not left to guess
what it does). Applying the `needs-ai` label (or whatever `--label` names) to
an issue, from your own GitHub account, STARTS AUTONOMOUS WORK ON THAT
ISSUE. This INCLUDES issues you did not author and whose content you do not
control — the gate never treats an issue's body or its labels as evidence of
who filed it. The act does NOT make the issue's author trusted, and it does
NOT make the issue's body trustworthy: the gate never reads an issue's body,
and requester trust and live authorization are evaluated independently of
one another. Two preconditions this gate requires and neither is shipped nor
generated by an installer: (1) `.github/CODEOWNERS` must name at least one
INDIVIDUAL human GitHub handle — a file naming only `org/team` patterns
confers no authorization authority and the gate refuses to run rather than
silently authorize nothing forever; (2) `scripts/framework/machine-accounts.env`
must exist, naming `BOT_WORKER_USERNAME`, `BOT_OVERSEER_USERNAME`,
`BOT_HUMAN_USERNAME` and `COPILOT_BOT_LOGIN` — its absence stops work
selection entirely. A CLI-only operator with no browser session is not
stranded: the authorizing act may be performed with a personal-access-token
`gh` invocation under your own login (`gh issue edit <n> --add-label
needs-ai`, after removing it first if it is already present, since a
re-applied label produces no new event to verify).

Native GitHub issue dependencies and sub-issues gate selection (ADR-1644
AD-C4). An issue with an OPEN blocking dependency (`blocked by`) is not
selected, and neither is an issue that has sub-issues; both cost no request,
because both are read from the list record. An issue whose blockers are all
CLOSED is not excluded for free: the paid satisfaction check (#2173, thin
T3.3) runs when the walk reaches it. A closed blocker is satisfied iff it
closed as `completed` AND the closure is attributable to a merge onto
origin/main or to an individual human CODEOWNER; otherwise the issue stays
excluded `blocker-closed-unverified`. The check's requests count against the
budget, and running out of budget is DEGRADED, never a pass. A blocker from
another repository is never satisfied. If the host does
not return these summaries, selection reports DEGRADED (exit 3) rather than
assume "not blocked". On such a host (for example, a GitHub
Enterprise Server version without issue dependencies), this happens **on
every run**, and no new issue work is selected until the host returns them.
An issue that has sub-issues stays unselected even after all of them close.
To make it selectable, close it or remove its sub-issue links.
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import subprocess
import sys
import time
import urllib.parse
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Optional, Sequence

from scripts.framework.branch_grace import DEFAULT_GRACE_DAYS, newest_activity, parse_attempt_stamp
from scripts.framework.requester_trust import (
    COLLABORATOR_PAGE_BOUND,
    RequesterVerdict,
    codeowners_humans,
    fetch_collaborators,
    is_bot_reviewer,
    load_bot_accounts,
    load_trusted_apps,
    load_trusted_requesters,
    load_trusted_set,
    machine_accounts_file_absent,
    requester_verdict,
    verify_codeowner_actor,
)

# ---------------------------------------------------------------------------
# Module constants (§2.2.1, §5 — NOT flags, deliberately: AD-13)
# ---------------------------------------------------------------------------

EXCLUDED_LABELS = ("needs-human",)  # the ADR-1604 AD-5 exclusion landing site
# #2124: "deliberately not selected, no human action pending". Excluded like
# EXCLUDED_LABELS, but reported (reason == label) instead of silently dropped.
PARKED_LABEL = "parked"
LIST_PAGE_BOUND = 5  # 500 records (AM-22 / AF-8)
EVENTS_PAGE_BOUND = 10  # 1000 events (AM-5)
BLOCKER_PAGE_BOUND = 1  # 100 blockers of one issue (#2173); more is unevaluated

# AD-C4's native-blocker / parent exclusions, in precedence order. The
# literals are ADR-binding.
NATIVE_EXCLUSION_REASONS = (
    "blocked-by-open-issue",
    "blocker-closed-unverified",
    "untracked-parent",
)
UNEVALUATED_EDGE_SUMMARY = "edge-summary-unreadable"  # the unevaluated sub-reason token
CLOSED_BLOCKER_QUERY_FAILED = "closed-blocker-query-failed"  # aggregate WARN token (#2403)
_EXCLUDED_LIST_BOUND = 20  # same bound as the ALL-CANDIDATES-GATED issue list

_DEFAULT_MAX_CANDIDATES = 5
_DEFAULT_MAX_API_REQUESTS = 100

_PRIORITY_NAMES = ("critical", "high", "medium", "low")
_PRIORITY_LABELS = tuple(f"priority:{name}" for name in _PRIORITY_NAMES)

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

# The repo root is derived from this file's own location — never from a flag
# (AD-13). Module-level so tests can monkeypatch it to a throwaway tree.
_REPO_ROOT = Path(__file__).resolve().parents[2]

_GH_SUBPROCESS_TIMEOUT_SECONDS = 30
_GIT_SUBPROCESS_TIMEOUT_SECONDS = 10

# Stage keys for the "already started" signal (#2155): lower sorts first.
_STAGE_BRANCH = 0  # built work waiting to land
_STAGE_DESIGN = 1  # design merged, code not finished
_STAGE_NONE = 2
_STAGE_NAMES = {_STAGE_BRANCH: "branch", _STAGE_DESIGN: "design"}


# ---------------------------------------------------------------------------
# Argument parsing (§2.2 — EXACTLY FIVE FLAGS)
# ---------------------------------------------------------------------------


def _positive_int(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a positive integer (an unsubstituted "
            "@@MILESTONE_NUMBER@@ must fail closed, never be coerced)"
        )
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"{value!r} is not a positive integer")
    return parsed


def _repo_slug(value: str) -> str:
    if not _REPO_RE.match(value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a valid owner/repo slug")
    return value


# security SHOULD_FIX (b): `--label` is embedded unescaped into the `gh api`
# querystring (`&labels={label}`) at both bounded-fetch call sites. Reject the
# characters that would let a value inject additional query parameters or
# otherwise corrupt the endpoint, for consistency with `--repo`/`--milestone`'s
# strict validation above.
_LABEL_FORBIDDEN_CHARS = frozenset("&?#=")


def _label_name(value: str) -> str:
    if value != value.strip() or not value:
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a valid label (empty, or leading/trailing whitespace)"
        )
    if any(ch in _LABEL_FORBIDDEN_CHARS for ch in value) or any(ord(ch) < 0x20 for ch in value):
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a valid label ('&', '?', '#', '=' and control "
            "characters are not allowed — they could inject additional query "
            "parameters into the `gh api` endpoint string)"
        )
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="select_work_candidates",
        description="Query + trust + authorization + ordering. The only way "
        "work candidates are produced (AD-3).",
    )
    parser.add_argument("--repo", required=True, type=_repo_slug)
    parser.add_argument("--milestone", required=True, type=_positive_int)
    parser.add_argument("--label", default="needs-ai", type=_label_name)
    parser.add_argument("--max-candidates", type=int, default=_DEFAULT_MAX_CANDIDATES)
    parser.add_argument("--max-api-requests", type=int, default=_DEFAULT_MAX_API_REQUESTS)
    return parser


# ---------------------------------------------------------------------------
# The per-cycle API request budget (§2.2.1's counter)
# ---------------------------------------------------------------------------


class _Budget:
    """`api_requests <= effective_ceiling` holds by construction: the stop
    test runs BEFORE every request, and the counter increments AFTER a
    request returns, successfully or not (§2.2.1)."""

    def __init__(self, ceiling: int):
        self.ceiling = ceiling
        self.spent = 0

    def refuse(self) -> bool:
        return self.spent >= self.ceiling

    def record(self) -> None:
        self.spent += 1


# ---------------------------------------------------------------------------
# The per-page fetch rule (§1.4, revision 8 / RP5-1) — shared by Step C's
# issue list and D5.2's events fetch.
# ---------------------------------------------------------------------------


class _GhFailure(Exception):
    """One page's `gh api` invocation could not be parsed."""


def _run_gh(endpoint: str) -> Any:
    """Issue exactly ONE `gh api <endpoint>` GET and return parsed JSON.

    Shells out directly with `subprocess.run`, following the precedent
    already set in this directory by `require_human_approval.py`'s
    `reviews_from_gh` / `require_human_approval.py:_fetch_reviews` (§2.2's
    "GitHub access" note) — this module does NOT import
    `scripts/automation/lib/github.py`'s `_run_gh`, which sits on an
    unprotected surface (§1.1)."""
    try:
        result = subprocess.run(
            ["gh", "api", endpoint],
            capture_output=True,
            text=True,
            check=False,
            timeout=_GH_SUBPROCESS_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise _GhFailure(str(exc)) from exc
    if result.returncode != 0:
        raise _GhFailure(result.stderr.strip())
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise _GhFailure(str(exc)) from exc


@dataclass
class _FetchOutcome:
    records: list
    state: str  # "COMPLETE" | "BOUND-REACHED" | "REFUSED" | "FAILED"
    error: str = ""


def _fetch_pages(
    endpoint_for_page: Callable[[int], str], page_bound: int, budget: _Budget
) -> _FetchOutcome:
    """Fetch pages 1..page_bound, one `gh api` invocation each, per §1.4's
    per-page fetch rule. Before every page: (a) the page-bound range below
    already enforces the page bound; (b) the request ceiling's stop test.
    A page with fewer than 100 raw items ends the history (COMPLETE)."""
    collected: list = []
    for page in range(1, page_bound + 1):
        if budget.refuse():
            return _FetchOutcome(collected, "REFUSED")
        try:
            batch = _run_gh(endpoint_for_page(page))
        except _GhFailure as exc:
            budget.record()
            return _FetchOutcome(collected, "FAILED", str(exc))
        budget.record()
        if not isinstance(batch, list):
            return _FetchOutcome(collected, "FAILED", "non-list response")
        collected.extend(batch)
        if len(batch) < 100:
            return _FetchOutcome(collected, "COMPLETE")
    return _FetchOutcome(collected, "BOUND-REACHED")


# ---------------------------------------------------------------------------
# Step B — configuration (all fail-closed except tier resolution, AM-31)
# ---------------------------------------------------------------------------


class _ConfigFailure(Exception):
    def __init__(self, token: str, remediation: str):
        super().__init__(token, remediation)
        self.token = token
        self.remediation = remediation


@dataclass
class _Configuration:
    trusted_set: Any
    codeowners: set
    bots: set
    tier_degraded: bool
    tier_count: int
    collaborator_bound_reached: bool


def _load_configuration(repo_root: str, repo: str, budget: _Budget) -> _Configuration:
    """Step B, in order (§2.3): bots, codeowners, apps, roster, then the
    LAZY, conditional collaborator fetch (H3, §1.3.2). Raises
    `_ConfigFailure` for every fail-closed row; tier resolution never raises
    (AM-31: a degraded tier resolution can only shrink the trusted set)."""
    # B1 — bots.
    bots = load_bot_accounts(repo_root)
    if not bots:
        if machine_accounts_file_absent(repo_root):
            raise _ConfigFailure(
                "machine-accounts-file-absent",
                "this file is required by the work-selection gate, is not "
                "shipped by HOS and is not produced by the installer; create "
                "it with BOT_WORKER_USERNAME, BOT_OVERSEER_USERNAME, "
                "BOT_HUMAN_USERNAME and COPILOT_BOT_LOGIN",
            )
        raise _ConfigFailure(
            "bot-accounts-empty",
            "no bot accounts resolved; the gate cannot distinguish a bot "
            "from a human and refuses to run",
        )

    # B2 — CODEOWNERS. Three distinct facts, three distinct tokens (AM-34).
    codeowners_path = Path(repo_root) / ".github" / "CODEOWNERS"
    if not codeowners_path.is_file():
        raise _ConfigFailure(
            "codeowners-file-absent",
            "create `.github/CODEOWNERS` naming at least one individual "
            "GitHub user who may authorize work",
        )
    try:
        codeowners = codeowners_humans(repo_root)
    except OSError as exc:
        raise _ConfigFailure(
            "codeowners-unreadable",
            "the file exists but could not be read; check permissions",
        ) from exc
    if not codeowners:
        raise _ConfigFailure(
            "codeowners-no-individual-human",
            "this file names no individual `@user` handle (team handles, "
            "emails and bare names do not confer authorization authority). "
            "Add at least one individual user handle.",
        )

    # B3 — apps.
    apps = load_trusted_apps(repo_root)
    if not apps:
        if machine_accounts_file_absent(repo_root):
            raise _ConfigFailure(
                "machine-accounts-file-absent",
                "this file is required by the work-selection gate, is not "
                "shipped by HOS and is not produced by the installer; create "
                "it with BOT_WORKER_USERNAME, BOT_OVERSEER_USERNAME, "
                "BOT_HUMAN_USERNAME and COPILOT_BOT_LOGIN",
            )
        raise _ConfigFailure("trusted-apps-empty", "no HOS App identities resolved")

    # B4 — roster.
    try:
        policy = load_trusted_requesters(repo_root)
    except OSError as exc:
        raise _ConfigFailure("roster-unreadable", "") from exc

    # B5 — LAZY, conditional collaborator fetch (H3). Zero cost when no tier
    # is listed. Any failure is completeness-affecting, never security
    # (AM-31): it can only ever SHRINK the trusted set.
    collaborators = None
    tier_degraded = False
    collaborator_bound_reached = False
    if policy.tiers:
        before = budget.spent
        collaborators, _ = fetch_collaborators(repo, budget.refuse, budget.record)
        delta = budget.spent - before
        if collaborators is None:
            # A ceiling refusal (ANY page, including the first) is quiet by
            # construction (fetch_collaborators never prints). A genuine
            # transport/parse failure is not. `fetch_collaborators`'s
            # contract does not expose which case fired directly, so this
            # is inferred: `delta == 0` is unambiguous (page 1 itself was
            # refused before any request); `delta > 0` with the ceiling now
            # exhausted is read as "the ceiling caused this" too. The one
            # imprecision this leaves — a genuine failure landing on the
            # exact request that also exhausts the ceiling — fails toward
            # silence on a completeness-only signal, never toward a security
            # claim, which is the same class of accepted imprecision §1.4
            # rule 4(a) states for the events-fetch clamp.
            if delta == 0 or budget.refuse():
                pass
            else:
                tier_degraded = True
        elif delta == 3 and len(collaborators) == 300:
            # COLLABORATOR_PAGE_BOUND (3) pages, all full (300 collaborators
            # returned) — the exact-multiple imprecision §1.4 rule 4(a)
            # accepts elsewhere: indistinguishable from a repo with exactly
            # 300 collaborators, and it fails safe (an under-resolved tier
            # only shrinks who is trusted).
            collaborator_bound_reached = True

    trusted_set = load_trusted_set(repo_root, collaborators=collaborators)
    return _Configuration(
        trusted_set=trusted_set,
        codeowners=codeowners,
        bots=bots,
        tier_degraded=tier_degraded,
        tier_count=len(policy.tiers),
        collaborator_bound_reached=collaborator_bound_reached,
    )


# ---------------------------------------------------------------------------
# Step D1/D2 — free filters
# ---------------------------------------------------------------------------


def _label_names(record: dict) -> set:
    return {label.get("name") for label in (record.get("labels") or []) if isinstance(label, dict)}


@dataclass(frozen=True)
class _NativeVerdict:
    outcome: str  # "clear" | "excluded" | "unreadable" | "check"
    # excluded: a NATIVE_EXCLUSION_REASONS literal (or PARKED_LABEL); unreadable: the limb;
    # check: the literal the record gets if the paid closed-blocker check fails; clear: ""
    reason: str


@dataclass
class _FreeFilterResult:
    kept: list  # survived D1, D2 and D2b, in input order: ranked and walked
    unreadable: list  # [(number, limb)] in input order: unevaluated, never walked
    excluded: list  # [(number, reason)] in input order: dropped, reported
    closed_blocker_check: set = field(default_factory=set)  # numbers in `kept` owing the paid check


def _nonneg_int(container: Any, key: str) -> Optional[int]:
    """The value iff `container` is a dict, `key` is present, and the value is
    an int (not a bool) >= 0; otherwise None."""
    if not isinstance(container, dict) or key not in container:
        return None
    value = container[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _dependency_counts(record: dict) -> Optional[tuple[int, int]]:
    """(blocked_by, total_blocked_by) from `issue_dependencies_summary`, or
    None when the summary is absent, not a dict, has a bad field, or is
    internally inconsistent (blocked_by > total_blocked_by). `blocking` and
    `total_blocking` do not bear on whether THIS record may run and are not
    read."""
    summary = record.get("issue_dependencies_summary")
    blocked_by = _nonneg_int(summary, "blocked_by")
    total_blocked_by = _nonneg_int(summary, "total_blocked_by")
    if blocked_by is None or total_blocked_by is None or blocked_by > total_blocked_by:
        return None
    return blocked_by, total_blocked_by


def _sub_issue_total(record: dict) -> Optional[int]:
    """`sub_issues_summary.total`, or None under the same rules. `completed`
    and `percent_completed` are not read."""
    return _nonneg_int(record.get("sub_issues_summary"), "total")


def _native_verdict(record: dict) -> _NativeVerdict:
    """D2b's pure predicate (ADR-1644 AD-C4). Reads exactly two keys of a list
    record. The rule order is part of the contract: an exclusion wins over an
    unreadable limb (excluding is always safe), so DEGRADED is kept for records
    whose selectability is genuinely unknown. An open blocker or a parent is
    free and final. Closed blockers alone (0 open, total_blocked_by > 0) are
    NOT final: they yield "check", owing the paid satisfaction check (#2173)
    in the walk -- and only once both summaries are readable."""
    deps = _dependency_counts(record)
    subs = _sub_issue_total(record)
    if deps is not None and deps[0] > 0:
        return _NativeVerdict("excluded", NATIVE_EXCLUSION_REASONS[0])
    if subs is not None and subs > 0:
        return _NativeVerdict("excluded", NATIVE_EXCLUSION_REASONS[2])
    if deps is None or subs is None:
        if deps is None and subs is None:
            return _NativeVerdict("unreadable", "both")
        return _NativeVerdict("unreadable", "dependencies" if deps is None else "sub-issues")
    if deps[1] > deps[0]:
        return _NativeVerdict("check", NATIVE_EXCLUSION_REASONS[1])
    return _NativeVerdict("clear", "")


def _apply_free_filters(raw_records: list) -> _FreeFilterResult:
    """D1 (drop pull_request records), D2 (drop EXCLUDED_LABELS; report
    PARKED_LABEL, #2124: needs-human wins when both are present) and D2b
    (native blockers / parents), applied BEFORE ranking so the ranked set and
    the eligible universe are drawn from the same population (§2.3 D5.1 limb
    (c)). D2b must follow D1: PR records carry `None` summaries on the live
    list endpoint and would otherwise all read as unreadable."""
    result = _FreeFilterResult(kept=[], unreadable=[], excluded=[])
    for record in raw_records:
        if not isinstance(record, dict):
            continue
        if record.get("pull_request"):
            continue
        labels = _label_names(record)
        if labels & set(EXCLUDED_LABELS):
            continue
        if PARKED_LABEL in labels:
            result.excluded.append((record.get("number"), PARKED_LABEL))
            continue
        verdict = _native_verdict(record)
        if verdict.outcome == "excluded":
            result.excluded.append((record.get("number"), verdict.reason))
        elif verdict.outcome == "unreadable":
            result.unreadable.append((record.get("number"), verdict.reason))
        elif verdict.outcome == "check":
            result.kept.append(record)
            result.closed_blocker_check.add(record.get("number"))
        else:
            result.kept.append(record)
    return result


def _rank(record: dict) -> int:
    names = _label_names(record)
    for rank, label in enumerate(_PRIORITY_LABELS):
        if label in names:
            return rank
    return 3


# security SHOULD_FIX (a): an issue's title is untrusted content (R-1 — CODEOWNER
# authorization does not vet body/title content) that reaches stdout verbatim,
# which bin/hos-cron feeds into worker-LLM prompt context. Collapse CR/LF and
# other control characters to a single space at the point a candidate is built,
# so a title cannot inject a fabricated `#N [priority] ...` candidate line.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _sanitize_title(title: str) -> str:
    return _CONTROL_CHARS_RE.sub(" ", title).strip()


# #2403 (CWE-117): a gh/GraphQL failure reason is external text that reaches the
# stderr WARN lines bin/hos-cron feeds to worker context. It is stripped of ANSI
# CSI sequences, control characters, quote/backslash (so the quoted field cannot
# close early or fabricate key=value fields) and token-shaped strings, then capped.
_ANSI_CSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_TOKEN_RE = re.compile(r"gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+")
# ASCII + C1 controls (incl. 8-bit CSI \x9b), NEL, line/paragraph separators.
_REASON_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u0085\u2028\u2029]+")
_FAILURE_REASON_MAX_CHARS = 160
_REASON_TRUNCATION_MARKER = "..."
_REASON_UNAVAILABLE = "unavailable"


def _sanitize_failure_reason(text: str) -> str:
    cleaned = _ANSI_CSI_RE.sub("", text)
    cleaned = _REASON_CONTROL_RE.sub(" ", cleaned)
    cleaned = cleaned.replace('"', "'").replace("\\", "/")
    cleaned = _TOKEN_RE.sub("[REDACTED]", cleaned).strip()
    if len(cleaned) > _FAILURE_REASON_MAX_CHARS:
        keep = _FAILURE_REASON_MAX_CHARS - len(_REASON_TRUNCATION_MARKER)
        cleaned = cleaned[:keep].rstrip() + _REASON_TRUNCATION_MARKER
    return cleaned


@dataclass
class _Candidate:
    number: int
    title: str
    rank: int
    verdict: RequesterVerdict
    record: dict
    stage: int = _STAGE_NONE


# ---------------------------------------------------------------------------
# The "already started" signal (#2155) — free: local git only, no API requests
# ---------------------------------------------------------------------------

_BRANCH_RE = re.compile(r"^worker-([0-9]+)-")  # bootstrap/create_branch.sh naming
_ATTEMPT_SKEW_SECONDS = 300  # a time further ahead of `now` than this is forged or skewed
_IGNORED_NAMES_CAP = 10  # the started-ignored line names at most this many branches
_SAFE_BRANCH_NAME_RE = re.compile(r"[A-Za-z0-9._/@+-]+")  # same set as readopt _SAFE_NAME_RE
# Legacy low-numbered docs (e.g. TECHNICAL-DESIGN-63) can collide with old issue
# numbers; harmless unless that issue is open and needs-ai.
_DESIGN_DOC_RE = re.compile(r"^TECHNICAL-DESIGN-([0-9]+(?:-[0-9]+)*)(?=[-._]|$)")


class _GitFailure(Exception):
    """A local git query could not be answered."""


def _git_rc(repo_root: str, *args: str, ok_codes: Sequence[int] = (0,)) -> tuple:
    """(returncode, stdout) of a git command; a return code outside `ok_codes` is
    a failure. Output that does not decode is a failure too: it is a git answer
    this selector cannot read, never an exception for the caller."""
    try:
        result = subprocess.run(
            ["git", "-C", repo_root, *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=_GIT_SUBPROCESS_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as exc:
        raise _GitFailure(str(exc)) from exc
    if result.returncode not in ok_codes:
        raise _GitFailure(result.stderr.strip())
    return result.returncode, result.stdout


def _git(repo_root: str, *args: str, ok_codes: Sequence[int] = (0,)) -> str:
    """stdout of a git command; a return code outside `ok_codes` is a failure."""
    return _git_rc(repo_root, *args, ok_codes=ok_codes)[1]


def _branch_has_unlanded_work(repo_root: str, commit: str, main_oid: str, main_tree: str) -> bool:
    """True iff merging `commit` into `main_oid` (both OIDs, not mutable refs:
    CWE-367) would conflict or change the tree. Content-level, so it is
    merge-mode agnostic: a branch whose changes are already on main (squash,
    rebase, cherry-pick or merge) merges to main's tree exactly. Exit 0/1 are
    answers; anything else is a failure."""
    code, out = _git_rc(repo_root, "merge-tree", "--write-tree", main_oid, commit, ok_codes=(0, 1))
    # Exit 1 is a conflict. A modify/delete conflict can still print main's own
    # tree as the result, so the tree comparison is only meaningful on exit 0.
    if code == 1:
        return True
    lines = out.splitlines()
    return not lines or lines[0].strip() != main_tree


def _design_numbers(doc_paths: Sequence[str]) -> set:
    """Issue numbers named by the leading numeric components of a
    TECHNICAL-DESIGN doc basename (`TECHNICAL-DESIGN-1660-1662-x.md` names both
    1660 and 1662). ADR and REQUIREMENTS docs do not count: the next step after
    them is still a spec."""
    found: set = set()
    for path in doc_paths:
        match = _DESIGN_DOC_RE.match(path.rsplit("/", 1)[-1])
        if match:
            found.update(int(part) for part in match.group(1).split("-"))
    return found


@dataclass(frozen=True)
class _Attempt:
    name: str
    refname: str
    name_stamp: Optional[int]  # creation stamp from the name suffix; None ranks last
    committed: Optional[int]
    oid: str  # the commit whose committer date was read; merge-tree judges this one


def _reflog_time(repo_root: str, refname: str, oid: str) -> Optional[int]:
    """Last reflog update of a local branch, or None. A failed call is a missing
    time, never a `_GitFailure` (an expired reflog must not blind the signal).
    Bound to the commit judged, not the mutable ref: the time counts only when the
    newest reflog entry names `oid`, so a ref that moved after enumeration yields
    None (CWE-367). `--` keeps a worktree file named like the ref from making the
    call ambiguous."""
    try:
        out = _git(repo_root, "log", "-g", "-1", "--date=unix", "--format=%H %gd", refname, "--")
    except _GitFailure:
        return None
    match = re.fullmatch(r"([0-9a-f]+) .*@\{(\d+)\}", out.strip())
    if not match or match.group(1) != oid:
        return None
    return int(match.group(2))


def _safe_branch_name(name: str) -> str:
    """CWE-117: a branch name is external text that reaches worker context."""
    return name if _SAFE_BRANCH_NAME_RE.fullmatch(name) else "<unsafe-name>"


def _started_stages(
    repo_root: str, numbers: Sequence[int], now: Optional[int] = None
) -> Optional[dict]:
    """{issue number: _STAGE_BRANCH | _STAGE_DESIGN} for started issues, or None
    when git cannot answer (the caller then treats every candidate as unstarted).
    Always run against `_REPO_ROOT`, never a caller-supplied path (AD-13).

    Only the NEWEST local `worker-<N>-*` attempt of an issue is judged (#2629):
    it is stage 0 iff it is fresh (activity within `DEFAULT_GRACE_DAYS`) and holds
    content not on origin/main. `now` is epoch seconds, injectable for tests."""
    wanted = set(numbers)
    now = int(time.time()) if now is None else now
    try:
        # Resolved once: every later read uses this OID, so a fetch that moves
        # origin/main mid-run cannot make the tree, merge base and docs disagree.
        main_oid = _git(
            repo_root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}"
        ).strip()
        main_tree = _git(
            repo_root, "rev-parse", "--verify", "--quiet", f"{main_oid}^{{tree}}"
        ).strip()
        heads = _git(
            repo_root,
            "for-each-ref",
            "--format=%(refname)\t%(committerdate:unix)\t%(objectname)",
            "refs/heads/worker-*",
        )
        attempts: dict = {}
        # LF only: str.splitlines() also breaks on U+2028 etc., which git allows
        # in ref names (CWE-436). Tabs cannot occur in a ref name.
        for line in heads.split("\n"):
            fields = line.split("\t")
            if len(fields) != 3 or not fields[0].startswith("refs/heads/") or not fields[2]:
                continue
            refname, committed, oid = fields
            name = refname.removeprefix("refs/heads/")
            match = _BRANCH_RE.match(name)
            if not match or int(match.group(1)) not in wanted:
                continue
            stamp = parse_attempt_stamp(name)
            if stamp is not None and stamp > now + _ATTEMPT_SKEW_SECONDS:
                stamp = None
            attempts.setdefault(int(match.group(1)), []).append(
                _Attempt(name, refname, stamp, int(committed) if committed.isdigit() else None, oid)
            )

        stages: dict = {}
        started_lines: list = []
        ignored: list = []  # branch names, in report order
        counts = {"stale": 0, "superseded": 0, "landed": 0}
        for number in sorted(attempts):
            group = attempts[number]
            top = max((a.name_stamp is not None, a.name_stamp or 0) for a in group)
            contenders = [a for a in group if (a.name_stamp is not None, a.name_stamp or 0) == top]
            ranked = []
            for a in contenders:
                activity = newest_activity(
                    [a.committed, _reflog_time(repo_root, a.refname, a.oid)],
                    now,
                    skew=_ATTEMPT_SKEW_SECONDS,
                )
                ranked.append((-1 if activity is None else activity, a.refname, a, activity))
            _, _, newest, activity = max(ranked, key=lambda r: (r[0], r[1]))
            older = sorted(a.name for a in group if a is not newest)
            counts["superseded"] += len(older)
            ignored.extend(older)
            if activity is None or now - activity >= DEFAULT_GRACE_DAYS * 86400:
                counts["stale"] += 1
                ignored.append(newest.name)
            elif _branch_has_unlanded_work(repo_root, newest.oid, main_oid, main_tree):
                stages[number] = _STAGE_BRANCH
                started_lines.append(
                    f"INFO started issue=#{number} branch={_safe_branch_name(newest.name)} "
                    f"age_days={max(0, now - activity) // 86400}"
                )
            else:
                counts["landed"] += 1
                ignored.append(newest.name)
        docs = _git(repo_root, "ls-tree", "-r", "--name-only", main_oid, "--", "docs")
        for number in _design_numbers(docs.splitlines()) & wanted:
            stages.setdefault(number, _STAGE_DESIGN)
    except _GitFailure:
        return None
    for line in started_lines:
        _emit(line)
    if ignored:
        shown = ",".join(_safe_branch_name(n) for n in ignored[:_IGNORED_NAMES_CAP])
        more = len(ignored) - _IGNORED_NAMES_CAP
        _emit(
            f"INFO started-ignored n={len(ignored)} stale={counts['stale']} "
            f"superseded={counts['superseded']} landed={counts['landed']} "
            f"branches={shown}" + (f"(+{more} more)" if more > 0 else "")
        )
    return stages


# ---------------------------------------------------------------------------
# Step D5 — the ranked walk
# ---------------------------------------------------------------------------


@dataclass
class _WalkResult:
    eligible: list = field(default_factory=list)  # _Candidate, in ADMISSION order
    authorized: dict = field(default_factory=dict)  # issue number -> actor login
    gated_reasons: Counter = field(default_factory=Counter)
    gated_issue_numbers: list = field(default_factory=list)
    query_failed_issues: list = field(default_factory=list)
    closed_blocker_failed: set = field(default_factory=set)  # subset of query_failed_issues
    closed_blocker_reasons: dict = field(default_factory=dict)  # issue -> first sanitised reason
    closed_blocker_checked: int = 0  # candidates whose closed-blocker check ran to a verdict
    unevaluated_sufficient: int = 0
    unevaluated_cost_ceiling: int = 0
    cost_ceiling_named_issue: Optional[int] = None
    stopped: bool = False
    warn_lines: list = field(default_factory=list)
    excluded: list = field(default_factory=list)  # [(number, reason)]: closed-blocker check failed


# ---------------------------------------------------------------------------
# The closed-blocker satisfaction check (#2173, thin T3.3; ADR-1644 AD-C14 ESC-3(a))
# ---------------------------------------------------------------------------

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_DEFAULT_BRANCH_REF = "refs/remotes/origin/main"  # same ref _started_stages uses


def _is_default_branch_ancestor(repo_root: str, sha: Any) -> Optional[bool]:
    """Tri-state, free (local git): True iff `sha` is an ancestor of origin/main,
    False iff it is not (or is malformed: not attributable), None (UNKNOWN) when
    git cannot answer -- unknown object, missing ref, timeout. `merge-base A B`
    prints A exactly when A is an ancestor of B; exit 0/1 are answers, any other
    exit (128: unknown object / missing ref) is a `_GitFailure`. (`_git` returns
    stdout only, so this is `merge-base`, not `merge-base --is-ancestor`.)"""
    if not isinstance(sha, str) or not _SHA_RE.match(sha.lower()):
        return False
    try:
        out = _git(repo_root, "merge-base", sha.lower(), _DEFAULT_BRANCH_REF, ok_codes=(0, 1))
    except _GitFailure:
        return None
    return out.strip() == sha.lower()


_UNKNOWN = "unknown"  # blocker_closure_satisfied: undetermined (git/GraphQL could not answer)
_FAILED = object()  # per-walk cache marker: this blocker's evidence could not be fetched/decided

# One default-branch name, derived from the single ref constant above (no second
# literal): the GraphQL closer's `baseRefName` must equal it.
_DEFAULT_BRANCH_NAME = _DEFAULT_BRANCH_REF.rsplit("/", 1)[-1]

# The closer lookup (#2173 ruling, C0-probed 2026-11-03). A module-level literal:
# owner, name and number reach `gh` ONLY as separate variable arguments, never
# interpolated into this text.
_CLOSER_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!){"
    "repository(owner:$owner,name:$name){"
    "issue(number:$number){"
    "timelineItems(itemTypes:[CLOSED_EVENT], last:1){"
    "nodes{ ... on ClosedEvent{ createdAt stateReason "
    "closer{ __typename "
    "... on PullRequest{ number merged mergedAt baseRefName "
    "baseRepository{ nameWithOwner } mergeCommit{ oid } } "
    "... on Commit{ oid } } } } } } } }"
)


class _BudgetRefused(Exception):
    """The request ceiling stopped the closer lookup: the record is REFUSED
    (degraded), never UNKNOWN and never a determined "no"."""


def _run_graphql(owner: str, name: str, number: int) -> Any:
    """Issue exactly ONE `gh api graphql` call and return the parsed JSON.
    `owner` and `name` go as raw-string variables (`-f`: no `@file` or type
    coercion), `number` as a typed `Int` (`-F`); the query is never built from
    them."""
    try:
        result = subprocess.run(
            [
                "gh",
                "api",
                "graphql",
                "-f",
                f"query={_CLOSER_QUERY}",
                "-f",
                f"owner={owner}",
                "-f",
                f"name={name}",
                "-F",
                f"number={number}",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=_GH_SUBPROCESS_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        # str(exc) embeds the full argv, query text included: fixed text only (#2403).
        raise _GhFailure(f"timed out after {_GH_SUBPROCESS_TIMEOUT_SECONDS}s") from exc
    except OSError as exc:
        raise _GhFailure(exc.strerror or type(exc).__name__) from exc
    if result.returncode != 0:
        raise _GhFailure(result.stderr.strip() or f"exit {result.returncode}, no stderr")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise _GhFailure(str(exc)) from exc


def _graphql_error_reason(payload: dict) -> str:
    errors = payload.get("errors")
    first = errors[0] if isinstance(errors, list) and errors else None
    message = first.get("message") if isinstance(first, dict) else None
    return f"graphql: {message if isinstance(message, str) and message else 'error'}"


def _fetch_closer_node(
    repo: str, number: int, budget: _Budget, failure: Optional[list] = None
) -> Optional[dict]:
    """The last `ClosedEvent` node of issue `number`, or None (UNKNOWN) on any
    transport/shape failure. Exactly one request: the stop test runs first
    (`_BudgetRefused`), the counter increments after the call, success or not.
    UNKNOWN covers: non-zero exit, timeout, non-JSON, a non-empty `errors`, a
    missing/non-dict `data.repository.issue`, `nodes` not a one-item list.
    When `failure` is given, the sanitised reason is appended to it (#2403)."""

    def _fail(reason: str) -> None:
        if failure is not None:
            failure.append(_sanitize_failure_reason(reason))

    owner, sep, name = repo.partition("/")
    if not sep or not owner or not name:
        _fail("shape: invalid repo")
        return None
    if budget.refuse():
        raise _BudgetRefused
    try:
        payload = _run_graphql(owner, name, number)
    except _GhFailure as exc:
        budget.record()
        _fail(f"gh: {exc}")
        return None
    budget.record()
    if not isinstance(payload, dict):
        _fail("shape: unexpected response")
        return None
    if payload.get("errors"):
        _fail(_graphql_error_reason(payload))
        return None
    data = payload.get("data")
    repository = data.get("repository") if isinstance(data, dict) else None
    issue = repository.get("issue") if isinstance(repository, dict) else None
    items = issue.get("timelineItems") if isinstance(issue, dict) else None
    nodes = items.get("nodes") if isinstance(items, dict) else None
    if not isinstance(nodes, list) or len(nodes) != 1 or not isinstance(nodes[0], dict):
        _fail("shape: unexpected response")
        return None
    return nodes[0]


def _closer_attribution(
    node: dict, rest_closed_at: Any, repo: str, is_ancestor: Callable[[str], Optional[bool]]
) -> Optional[str]:
    """Merge attribution from GitHub's recorded cause, `ClosedEvent.closer`:
    "merge", None (determined: not a default-branch merge) or `_UNKNOWN`.
    The node must be the very closure the REST events show (equal `createdAt`);
    a mismatch is a race with a reopen/re-close, so undetermined. No actor
    check: the closer is the cause, and a bot merger is legitimate."""
    if not rest_closed_at or node.get("createdAt") != rest_closed_at:
        return _UNKNOWN
    closer = node.get("closer")
    if closer is None:
        return None
    if not isinstance(closer, dict):
        return _UNKNOWN
    typename = closer.get("__typename")
    if typename == "PullRequest":
        base_repo = closer.get("baseRepository")
        base_repo = base_repo if isinstance(base_repo, dict) else {}
        name_with_owner = base_repo.get("nameWithOwner")
        merge_commit = closer.get("mergeCommit")
        sha = merge_commit.get("oid") if isinstance(merge_commit, dict) else None
        if (
            closer.get("merged") is not True
            or closer.get("baseRefName") != _DEFAULT_BRANCH_NAME
            or not isinstance(name_with_owner, str)
            or name_with_owner.lower() != repo.lower()
        ):
            return None
    elif typename == "Commit":
        sha = closer.get("oid")
    else:
        return None
    answer = is_ancestor(sha) if isinstance(sha, str) else False
    if answer is None:
        return _UNKNOWN
    return "merge" if answer else None


# GitHub stamps the issue's `closed_at` and the `closed` timeline event up to a
# second apart (live probe 2026-11-03: #1666, #2194, #1236, #2117 differ by 1s;
# #1532, #2196, #2147 are equal; the event is never earlier). Exact equality
# would FAIL most real closures, so the binding allows a small bounded skew.
_CLOSURE_SKEW_SECONDS = 2


def _utc_seconds(stamp: Any) -> Optional[float]:
    """Epoch seconds of a UTC ISO-8601 `...Z` timestamp, or None if unparseable."""
    if not isinstance(stamp, str):
        return None
    try:
        parsed = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc).timestamp()


def _closure_bound(event_at: Any, closed_at: Any) -> bool:
    """True iff the `closed` event is the listed closure: 0 <= event - closed_at
    <= `_CLOSURE_SKEW_SECONDS`. Unparseable either side or outside the window is False."""
    event_s, listed_s = _utc_seconds(event_at), _utc_seconds(closed_at)
    if event_s is None or listed_s is None:
        return False
    return 0 <= event_s - listed_s <= _CLOSURE_SKEW_SECONDS


def blocker_closure_satisfied(
    events: Any,
    codeowners_set: set,
    bots: set,
    is_ancestor: Callable[[str], Optional[bool]],
    closer_lookup: Callable[[], Optional[dict]],
    repo: str,
    closed_at: str,
) -> Optional[str]:
    """Whether a blocker's closure satisfies a `blocked_by` edge, over an
    ALREADY-FETCHED events list (no network inside the predicate: the one paid
    lookup is the injected `closer_lookup`). Returns "merge", "codeowner", None
    (unsatisfied) or `_UNKNOWN` (undetermined, never a pass and never an
    exclusion). The caller has already required state=closed and
    state_reason=completed. Judged on the LAST `closed` event (an issue can be
    reopened and closed again). `closed_at` is the closure the `blocked_by`
    listing reported: the last `closed` event must be that closure (equal
    `created_at`), else the evidence is for a different closure and the answer
    is `_UNKNOWN`. Cheapest evidence first:
      1. that event's non-null `commit_id` (GitHub's recorded cause: a closing
         keyword in a commit pushed to the default branch) that is an ancestor
         of the default branch -> "merge"; with a commit present the closure
         is decided on it alone;
      2. the closer is an individual human CODEOWNER, not a bot -> "codeowner";
      3. otherwise (no commit on the event) ONE `closer_lookup()` of GraphQL
         `ClosedEvent.closer`: a PR merged into the default branch of THIS
         repo whose merge commit is an ancestor of it, or such a commit -> "merge".
    A matching timestamp or a `referenced` event is never attribution. The
    lookup returns the node dict or None (UNKNOWN); it may raise
    `_BudgetRefused`, which the caller maps to REFUSED."""
    if not isinstance(events, list):
        return None
    closed = [e for e in events if isinstance(e, dict) and e.get("event") == "closed"]
    if not closed:
        return None
    last = closed[-1]
    if not _closure_bound(last.get("created_at"), closed_at):
        return _UNKNOWN  # the events describe a different closure than the one listed
    if any(
        isinstance(e, dict) and e.get("event") == "reopened"
        for e in events[events.index(last) + 1 :]
    ):
        return _UNKNOWN  # reopened after that closure: it is not the current one
    commit = last.get("commit_id")
    ancestry = is_ancestor(commit) if commit else False
    if ancestry is True:
        return "merge"
    actor = last.get("actor")
    actor = actor if isinstance(actor, dict) else {}
    login = actor.get("login") or ""
    if (
        login
        and not is_bot_reviewer(login, actor.get("type", ""), bots)
        and login.lower() in codeowners_set
    ):
        return "codeowner"
    if commit:
        return _UNKNOWN if ancestry is None else None
    node = closer_lookup()
    if node is None:
        return _UNKNOWN
    return _closer_attribution(node, last.get("created_at"), repo, is_ancestor)


def _same_repo(repository_url: Any, repo: str) -> bool:
    """True iff a blocker's `repository_url` ends in exactly `/repos/{repo}`
    (case-insensitive; host-agnostic so GHES works). `blocked_by` can return
    issues of OTHER repositories, whose events this check must never judge by
    bare issue number. Missing or malformed is False."""
    if not isinstance(repository_url, str):
        return False
    return repository_url.lower().rstrip("/").endswith(f"/repos/{repo.lower()}") and (
        repository_url.lower().rstrip("/").count("/repos/") == 1
    )


@dataclass
class _ClosedBlockerCheck:
    state: str  # "SATISFIED" | "UNSATISFIED" | "FAILED" | "REFUSED"
    satisfied_by: list = field(default_factory=list)  # [(blocker number, "merge"|"codeowner")]
    fetched: bool = False  # at least one request was spent on this record
    reason: Optional[str] = None  # FAILED only: first sanitised closer-lookup failure (#2403)


def _check_closed_blockers(
    cand: "_Candidate",
    repo: str,
    repo_root: str,
    codeowners: set,
    bots: set,
    budget: _Budget,
    verdicts: dict,
    failure_reasons: Optional[dict] = None,
) -> _ClosedBlockerCheck:
    """The paid check: every request counts against `budget`. REFUSED / FAILED /
    a truncated fetch are never a pass and never an exclusion. `verdicts`
    caches determined answers per (blocker number, closed_at) so a closure shared
    by several dependents is paid for once and a re-closed blocker is re-judged.
    `failure_reasons` (owned by the walk) maps a failed closure key to the first
    sanitised closer-lookup reason, so a cached FAILED verdict keeps its reason."""
    spent_before = budget.spent
    reasons = failure_reasons if failure_reasons is not None else {}

    def _result(
        state: str, by: Optional[list] = None, reason: Optional[str] = None
    ) -> _ClosedBlockerCheck:
        return _ClosedBlockerCheck(state, by or [], budget.spent > spent_before, reason)

    def _blockers_endpoint(page: int) -> str:
        return f"repos/{repo}/issues/{cand.number}/dependencies/blocked_by?per_page=100&page={page}"

    listed = _fetch_pages(_blockers_endpoint, BLOCKER_PAGE_BOUND, budget)
    if listed.state in ("FAILED", "REFUSED"):
        return _result(listed.state)
    blockers = listed.records
    # Validate before anything else: a record we cannot read is never dropped
    # (that would judge a list we cannot fully see), and an unvalidated `number`
    # must not reach the events path or the cache key. `bool` is an `int`.
    if any(
        not isinstance(b, dict)
        or not isinstance(b.get("number"), int)
        or isinstance(b.get("number"), bool)
        or b["number"] <= 0
        for b in blockers
    ):
        return _result("FAILED")
    # Decide the free rejections first: an unsatisfiable blocker settles the
    # record as excluded without paying for any events.
    for blocker in blockers:
        if (
            not _same_repo(blocker.get("repository_url"), repo)
            or blocker.get("state") != "closed"
            or blocker.get("state_reason") != "completed"
        ):
            return _result("UNSATISFIED")
    # The closure being judged is identified by `closed_at`; without it a cached
    # verdict could not be tied to one closure (reopen + re-close mid-walk).
    if any(not isinstance(b.get("closed_at"), str) or not b["closed_at"] for b in blockers):
        return _result("FAILED")
    if listed.state == "BOUND-REACHED" or not blockers:
        return _result("FAILED")  # cannot see every blocker / nothing to judge: unevaluated
    by: list = []
    for blocker in blockers:
        number = blocker.get("number")
        closed_at = blocker["closed_at"]
        key = (number, closed_at)  # one verdict per CLOSURE, not per issue number
        if verdicts.get(key) is _FAILED:
            return _result("FAILED", reason=reasons.get(key))  # failed this walk: no re-fetch
        if key not in verdicts:

            def _events_endpoint(page: int, num: Any = number) -> str:
                return f"repos/{repo}/issues/{num}/events?per_page=100&page={page}"

            fetched = _fetch_pages(_events_endpoint, EVENTS_PAGE_BOUND, budget)
            if fetched.state == "REFUSED":
                return _result("REFUSED")
            if fetched.state != "COMPLETE":
                # FAILED, or BOUND-REACHED (the last `closed` event may lie beyond the bound).
                verdicts[key] = _FAILED
                return _result("FAILED")
            closer_failure: list = []
            try:
                verdict = blocker_closure_satisfied(
                    fetched.records,
                    codeowners,
                    bots,
                    lambda sha: _is_default_branch_ancestor(repo_root, sha),
                    functools.partial(_fetch_closer_node, repo, number, budget, closer_failure),
                    repo,
                    closed_at,
                )
            except _BudgetRefused:
                return _result("REFUSED")
            verdicts[key] = _FAILED if verdict == _UNKNOWN else verdict
            if verdict == _UNKNOWN:
                if closer_failure:
                    reasons[key] = closer_failure[0]
                return _result("FAILED", reason=reasons.get(key))
        if verdicts[key] is None:
            return _result("UNSATISFIED")
        by.append((number, verdicts[key]))
    return _result("SATISFIED", by)


def _walk(
    walk_order: list,
    repo: str,
    label: str,
    codeowners: set,
    bots: set,
    budget: _Budget,
    max_candidates: int,
    closed_blocker_check: frozenset = frozenset(),
    repo_root: Optional[str] = None,
) -> _WalkResult:
    result = _WalkResult()
    repo_root = repo_root if repo_root is not None else str(_REPO_ROOT)
    blocker_verdicts: dict = {}
    blocker_failure_reasons: dict = {}
    i = 0
    n = len(walk_order)
    while i < n:
        cand = walk_order[i]
        if len(result.eligible) >= max_candidates:
            result.unevaluated_sufficient += n - i
            result.stopped = True
            return result
        if cand.number in closed_blocker_check:
            # Paid, and BEFORE the trust test: an unsatisfied record is excluded,
            # never counted as gated (#2173).
            check = _check_closed_blockers(
                cand,
                repo,
                repo_root,
                codeowners,
                bots,
                budget,
                blocker_verdicts,
                blocker_failure_reasons,
            )
            if check.state == "REFUSED":
                # Same cost-ceiling tail as D5's refused events fetch.
                if check.fetched:
                    result.cost_ceiling_named_issue = cand.number
                result.unevaluated_cost_ceiling += n - i
                result.stopped = True
                return result
            result.closed_blocker_checked += 1
            if check.state == "FAILED":
                result.query_failed_issues.append(cand.number)
                result.closed_blocker_failed.add(cand.number)
                if check.reason:
                    result.closed_blocker_reasons[cand.number] = check.reason
                i += 1
                continue
            if check.state == "UNSATISFIED":
                result.excluded.append((cand.number, NATIVE_EXCLUSION_REASONS[1]))
                i += 1
                continue
            for blocker, how in check.satisfied_by:
                result.warn_lines.append(
                    f"blocker-satisfied issue=#{cand.number} blocker=#{blocker} by={how}"
                )
        if cand.verdict.trusted:
            result.eligible.append(cand)
            i += 1
            continue

        def _events_endpoint(page: int, num: int = cand.number) -> str:
            return f"repos/{repo}/issues/{num}/events?per_page=100&page={page}"

        # No pre-check of `budget.refuse()` here: `_fetch_pages`'s own rule
        # 3(b) stop test runs before page 1 exactly as it runs before every
        # later page, so calling it unconditionally is equivalent and costs
        # no extra `gh` invocation when the ceiling is already exhausted
        # (its internal stop test short-circuits before any request).
        outcome = _fetch_pages(_events_endpoint, EVENTS_PAGE_BOUND, budget)
        if outcome.state == "FAILED":
            result.query_failed_issues.append(cand.number)
            i += 1
            continue
        actor = verify_codeowner_actor(outcome.records, codeowners, bots, label)
        if outcome.state == "REFUSED":
            if actor is not None:
                result.eligible.append(cand)
                result.authorized[cand.number] = actor
                i += 1
                continue
            # The ceiling stop (§2.3 D5.1 / §1.4 rule 4). This record and
            # everything after it are unevaluated:cost-ceiling, and the walk
            # ends COMPLETELY here — but the record is named on its own line
            # ONLY for a genuine bite: at least one full events page was
            # already fetched for it (`outcome.records` non-empty) before
            # the next page was refused with no match (§1.2 pt 7's "one
            # exception to 'cost-ceiling is only a count'"). When `L = 0`
            # (no events page was ever requested for this record — the
            # ceiling was already exhausted at the candidate boundary),
            # rule 4(a) is explicit: "the record is part of the unreached
            # tail," and it is NOT named — it is counted like every other
            # record in the tail, no differently.
            if outcome.records:
                result.cost_ceiling_named_issue = cand.number
            result.unevaluated_cost_ceiling += n - i
            result.stopped = True
            return result
        # COMPLETE or BOUND-REACHED: a determination.
        if actor is not None:
            result.eligible.append(cand)
            result.authorized[cand.number] = actor
        else:
            if outcome.state == "BOUND-REACHED":
                result.warn_lines.append(f"WARN events-page-bound-reached issue=#{cand.number}")
            result.gated_reasons["no-codeowner-actor"] += 1
            result.gated_issue_numbers.append(cand.number)
        i += 1
    return result


# ---------------------------------------------------------------------------
# Step F — the stderr report
# ---------------------------------------------------------------------------


def _emit(*parts: str) -> None:
    print("select_work_candidates: " + " ".join(parts), file=sys.stderr)


def _report_and_exit(
    repo: str,
    milestone: int,
    scanned: int,
    eligible: list,
    gated_reasons: Counter,
    gated_issue_numbers: list,
    authorized: dict,
    unevaluated_sufficient: int,
    unevaluated_cost_ceiling: int,
    cost_ceiling_named_issue: Optional[int],
    query_failed_issues: list,
    list_truncated: bool,
    tier_degraded: bool,
    tier_count: int,
    collaborator_bound_reached: bool,
    api_requests: int,
    walk_warn_lines: list,
    ceiling_refused_at_list: bool = False,
    edge_summary_unreadable: Sequence[tuple] = (),  # [(number, limb)]
    excluded: Sequence[tuple] = (),  # [(number, reason)]
    closed_blocker_failed: Collection[int] = (),  # subset of query_failed_issues
    closed_blocker_reasons: Optional[Mapping[int, str]] = None,  # issue -> sanitised reason
    closed_blocker_checked: int = 0,
) -> int:
    gated_count = sum(gated_reasons.values())
    evaluated = len(eligible) + gated_count
    unevaluated = (
        unevaluated_sufficient
        + unevaluated_cost_ceiling
        + len(query_failed_issues)
        + len(edge_summary_unreadable)
    )
    # A Step C page refused by the request ceiling is, on its own, a bound
    # that truncated the candidate set (§2.3 Step C's REFUSED state;
    # revision 8) — complete=no even when nothing was fetched at all
    # (N=0 at --max-api-requests 0). This is forced independently of the
    # unevaluated/list-truncated/tier-degraded computation below, which
    # would otherwise read an empty, unreached set as trivially complete.
    # F36 (ops MUST_FIX): a collaborator-page-bound-truncated tier resolution
    # can only ever SHRINK the trusted set (AM-31), so it is completeness-
    # affecting exactly like the other rows here, never security-affecting.
    complete = (
        unevaluated == 0
        and not list_truncated
        and not tier_degraded
        and not ceiling_refused_at_list
        and not collaborator_bound_reached
    )

    for line in walk_warn_lines:
        _emit(line)

    if unevaluated > 0 or list_truncated:
        _emit(
            f"UNEVALUATED {unevaluated} of {scanned} records were not evaluated:",
            f"unevaluated:sufficient={unevaluated_sufficient}",
            f"unevaluated:cost-ceiling={unevaluated_cost_ceiling}",
            f"unevaluated:query-failed={len(query_failed_issues)}",
            f"unevaluated:list-truncated={'yes' if list_truncated else 'no'}",
            f"unevaluated:{UNEVALUATED_EDGE_SUMMARY}={len(edge_summary_unreadable)}",
        )
    reasons = closed_blocker_reasons or {}
    for issue in query_failed_issues:
        suffix = ""
        if issue in closed_blocker_failed:
            suffix = " check=closed-blocker"
            reason = reasons.get(issue)
            if reason:
                suffix += f' reason="{reason}"'
        _emit(f"WARN unevaluated:query-failed issue=#{issue}{suffix}")
    for issue, limb in edge_summary_unreadable[:_EXCLUDED_LIST_BOUND]:
        _emit(f"WARN unevaluated:{UNEVALUATED_EDGE_SUMMARY} issue=#{issue} limb={limb}")
    unreadable_more = len(edge_summary_unreadable) - _EXCLUDED_LIST_BOUND
    if unreadable_more > 0:
        _emit(f"WARN unevaluated:{UNEVALUATED_EDGE_SUMMARY} (+{unreadable_more} more)")
    if edge_summary_unreadable and len(edge_summary_unreadable) == scanned:
        _emit(
            f"WARN {UNEVALUATED_EDGE_SUMMARY}-on-every-record n={scanned} —",
            "the GitHub host may not return issue dependency / sub-issue",
            "summaries on the list endpoint; selection cannot determine",
            'blocked-ness (DEGRADED, not "no work")',
        )
    # "Every": the closed-blocker check ran to a verdict (not ceiling-refused) for
    # `closed_blocker_checked` candidates and FAILED for all of them (and for at
    # least one) -- selection cannot judge closed blockers at all (#2403).
    if closed_blocker_failed and len(closed_blocker_failed) == closed_blocker_checked:
        first = next((reasons[i] for i in query_failed_issues if i in reasons), _REASON_UNAVAILABLE)
        _emit(
            f"WARN {CLOSED_BLOCKER_QUERY_FAILED}-on-every-record",
            f'n={len(closed_blocker_failed)} reason="{first}" —',
            "selection cannot determine closed-blocker satisfaction",
            '(DEGRADED, not "no work")',
        )
    if cost_ceiling_named_issue is not None:
        _emit(f"unevaluated:cost-ceiling issue=#{cost_ceiling_named_issue}")
        _emit(f"budget-clamped-events-fetch issue=#{cost_ceiling_named_issue}")

    for issue, actor in sorted(authorized.items()):
        _emit(f"AUTHORIZED issue=#{issue} actor={actor} via=labeled")

    if list_truncated:
        _emit(
            f"WARN candidate-list-truncated pages={LIST_PAGE_BOUND} —",
            "at least",
            f"{LIST_PAGE_BOUND * 100} records matched; the total is UNKNOWN",
        )
    if tier_degraded:
        _emit(f"WARN tier-resolution-failed tiers={tier_count}")
    if collaborator_bound_reached:
        _emit(f"WARN collaborator-page-bound-reached pages={COLLABORATOR_PAGE_BOUND}")

    if excluded:
        by_reason = Counter(reason for _, reason in excluded)
        reason_counts = " ".join(f"{r}={by_reason[r]}" for r in NATIVE_EXCLUSION_REASONS)
        if by_reason[PARKED_LABEL]:  # absent when 0: the native literal line stays byte-stable
            reason_counts += f" {PARKED_LABEL}={by_reason[PARKED_LABEL]}"
        _emit(
            f"EXCLUDED {len(excluded)} in-milestone issues are not actionable",
            f"(not counted in scanned): {reason_counts}",
        )
        excluded_str = " ".join(f"#{n}({r})" for n, r in excluded[:_EXCLUDED_LIST_BOUND])
        excluded_more = len(excluded) - _EXCLUDED_LIST_BOUND
        if excluded_more > 0:
            excluded_str += f" (+{excluded_more} more)"
        _emit(f"EXCLUDED issues: {excluded_str}")
        closed_unverified = [n for n, r in excluded if r == NATIVE_EXCLUSION_REASONS[1]]
        for issue in closed_unverified[:_EXCLUDED_LIST_BOUND]:
            _emit(
                f"WARN blocker-closed-unverified issue=#{issue} —",
                "no closed blocker is satisfied by a merge to the default branch or",
                "a CODEOWNER close; a CODEOWNER may remove the dependency edge if",
                "the blocker is satisfied",
            )

    if not eligible and gated_count > 0:
        _emit(
            f"ALL-CANDIDATES-GATED {gated_count} of {scanned} in-milestone",
            "issues are held for human authorization",
        )
        reasons_str = " ".join(f"{tok}={cnt}" for tok, cnt in sorted(gated_reasons.items()))
        _emit(f"ALL-CANDIDATES-GATED reasons: {reasons_str}")
        shown = gated_issue_numbers[:20]
        more = len(gated_issue_numbers) - len(shown)
        issues_str = " ".join(f"#{n}" for n in shown)
        if more > 0:
            issues_str += f" (+{more} more)"
        _emit(f"ALL-CANDIDATES-GATED issues: {issues_str}")
        if not complete:
            _emit(
                f"ALL-CANDIDATES-GATED INCOMPLETE — {unevaluated} further",
                "records were not evaluated (see UNEVALUATED above); this",
                "count is a FLOOR",
            )

    _emit(
        f"repo={repo}",
        f"milestone={milestone}",
        f"scanned={scanned}",
        f"evaluated={evaluated}",
        f"eligible={len(eligible)}",
        f"authorized={len(authorized)}",
        f"gated={gated_count}",
        f"unevaluated={unevaluated}",
        f"api_requests={api_requests}",
        f"complete={'yes' if complete else 'no'}",
    )

    if complete is False and not eligible:
        return 3
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: Optional[list] = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse's own usage-error exit is 2, which is consistent: a
        # malformed invocation is a fail-closed condition (§2.2).
        return exc.code if isinstance(exc.code, int) else 2

    effective_max_candidates = min(_DEFAULT_MAX_CANDIDATES, max(1, args.max_candidates))
    effective_max_api_requests = min(_DEFAULT_MAX_API_REQUESTS, max(0, args.max_api_requests))

    repo_root = str(_REPO_ROOT)
    budget = _Budget(effective_max_api_requests)

    try:
        config = _load_configuration(repo_root, args.repo, budget)
    except _ConfigFailure as exc:
        _emit(exc.token)
        if exc.remediation:
            _emit(exc.remediation)
        return 2
    except Exception:  # noqa: BLE001 — Step B's own catch-all (§2.3 Step B item 7)
        _emit("config-error")
        return 2

    # Step C — the paginated list query. `--label` is URL-encoded before
    # embedding: a space is a legal GitHub label character (e.g. "needs ai")
    # that `_label_name` does not and must not reject, but an unencoded space
    # produces a malformed querystring (cross-vendor second review, agy).
    encoded_label = urllib.parse.quote(args.label, safe="")

    def list_endpoint(page: int) -> str:
        return (
            f"repos/{args.repo}/issues?state=open&milestone={args.milestone}"
            f"&labels={encoded_label}&per_page=100&page={page}"
        )

    outcome = _fetch_pages(list_endpoint, LIST_PAGE_BOUND, budget)
    if outcome.state == "FAILED":
        _emit("list-query-failed")
        return 2

    filtered = _apply_free_filters(outcome.records)
    candidates_raw = filtered.kept
    scanned = len(candidates_raw) + len(filtered.unreadable)
    list_truncated = outcome.state == "BOUND-REACHED"
    ceiling_refused_at_list = outcome.state == "REFUSED"

    if ceiling_refused_at_list:
        # "The gate does not walk a partial list." Nothing is admitted.
        # Every fetched-and-filtered record counts as unevaluated:cost-ceiling
        # (§2.3 Step C REFUSED state). No WARN — the ceiling is routine. D2b
        # is free and already ran (§2.5): only `kept` records are
        # cost-ceiling; unreadable ones are their own named reason.
        return _report_and_exit(
            repo=args.repo,
            milestone=args.milestone,
            scanned=scanned,
            eligible=[],
            gated_reasons=Counter(),
            gated_issue_numbers=[],
            authorized={},
            unevaluated_sufficient=0,
            unevaluated_cost_ceiling=len(candidates_raw),
            cost_ceiling_named_issue=None,
            query_failed_issues=[],
            list_truncated=False,
            tier_degraded=config.tier_degraded,
            tier_count=config.tier_count,
            collaborator_bound_reached=config.collaborator_bound_reached,
            api_requests=budget.spent,
            walk_warn_lines=[],
            ceiling_refused_at_list=True,
            edge_summary_unreadable=filtered.unreadable,
            excluded=filtered.excluded,
        )

    # D3/D4/D-rank — free, computed over the whole (post-D1/D2) set.
    candidate_states = [
        _Candidate(
            number=r.get("number"),
            title=_sanitize_title(r.get("title") or ""),
            rank=_rank(r),
            verdict=requester_verdict(r, config.trusted_set),
            record=r,
        )
        for r in candidates_raw
    ]
    stages = _started_stages(repo_root, [c.number for c in candidate_states])
    if stages is None:
        _emit("WARN started-signal-unavailable")
    else:
        for c in candidate_states:
            c.stage = stages.get(c.number, _STAGE_NONE)
    walk_order = sorted(candidate_states, key=lambda c: (c.stage, c.rank, -c.number))

    walk_result = _walk(
        walk_order,
        repo=args.repo,
        label=args.label,
        codeowners=config.codeowners,
        bots=config.bots,
        budget=budget,
        max_candidates=effective_max_candidates,
        closed_blocker_check=frozenset(filtered.closed_blocker_check),
        repo_root=repo_root,
    )
    # Closed-blocker exclusions decided in the walk were counted in `scanned`
    # (they were kept for the walk); like D2b exclusions they are reported as
    # excluded and not counted in scanned, so the counting identities hold.
    all_excluded = [*filtered.excluded, *walk_result.excluded]
    scanned -= len(walk_result.excluded)

    emit_order = sorted(walk_result.eligible, key=lambda c: (c.stage, c.rank, c.number))
    for c in emit_order:
        marker = f" [started:{_STAGE_NAMES[c.stage]}]" if c.stage in _STAGE_NAMES else ""
        print(f"#{c.number} [{_PRIORITY_NAMES[c.rank]}]{marker} {c.title}")
    _emit(
        f"STARTED branch={sum(c.stage == _STAGE_BRANCH for c in emit_order)}",
        f"design={sum(c.stage == _STAGE_DESIGN for c in emit_order)}",
    )

    return _report_and_exit(
        repo=args.repo,
        milestone=args.milestone,
        scanned=scanned,
        eligible=walk_result.eligible,
        gated_reasons=walk_result.gated_reasons,
        gated_issue_numbers=walk_result.gated_issue_numbers,
        authorized=walk_result.authorized,
        unevaluated_sufficient=walk_result.unevaluated_sufficient,
        unevaluated_cost_ceiling=walk_result.unevaluated_cost_ceiling,
        cost_ceiling_named_issue=walk_result.cost_ceiling_named_issue,
        query_failed_issues=walk_result.query_failed_issues,
        list_truncated=list_truncated,
        tier_degraded=config.tier_degraded,
        tier_count=config.tier_count,
        collaborator_bound_reached=config.collaborator_bound_reached,
        api_requests=budget.spent,
        walk_warn_lines=walk_result.warn_lines,
        edge_summary_unreadable=filtered.unreadable,
        excluded=all_excluded,
        closed_blocker_failed=walk_result.closed_blocker_failed,
        closed_blocker_reasons=walk_result.closed_blocker_reasons,
        closed_blocker_checked=walk_result.closed_blocker_checked,
    )


if __name__ == "__main__":  # pragma: no cover - CLI entry, exercised via subprocess only
    sys.exit(main())
