# Prompt Artifact — #2631 S3b-1: Codex pin stamp writer and `stamp-status`

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/pr_review_cli.py`, `scripts/framework/require_overseer_approval.py`, `scripts/automation/lib/overseer_second_review.py`, `bootstrap/pr_review.sh`, `tests/framework/test_require_overseer_approval.py`, `tests/automation/test_pr_review_wrapper.py`, `tests/automation/test_pr_review_resolution.py` (coder); `tests/automation/test_overseer_second_review.py` (allowlist entries), `.claude/agents/overseer.md`, `bootstrap/overseer-cron-prompt.md`, `docs/AGENTS.md` (top-level worker session) |
| **Description** | `submit-verdict` stamps every authorizing overseer verdict with the head and Codex pin behind its second review, and refuses what it cannot stamp. `stamp-status` reports a posted verdict's stamp against the current pin. No merge gate reads the stamp yet (S3b-2). |
| **Date** | 2026-12-23 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (ADR-2357 S3-7; protected surfaces `scripts/framework/**`, `bootstrap/**`, `.claude/agents/**`, the second-review chain) |
| **Human review status** | Pending: protected-surface CODEOWNERS approval at merge |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2631 slice S3b-1 (the stamp WRITER). Branch
worker-2631-s3b1-stamp-writer-261223023501-1853466 is checked out, cut from origin/main
1f3372f8b. Do not switch branches, stash, or check out other refs. Commit nothing; the
worker commits.

SPEC (binding): docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md. Read §4 (D6),
§5.1 (the S3b-1 file list and checklist only), D8, D9, D11 (WITHOUT trusted_pin and
pin_lag), §5.2, and §5.3 (rows marked S3b-1, and the "Existing tests that change" and
Harness paragraphs). Background: docs/v0.7.0/ADR-2357-overseer-second-review.md, sections
"#2631 S3" and "S3b fold amendment". If the TD and the code disagree, or the TD is
ambiguous, stop and report it rather than choosing.

YOUR FILES (7, no others):
1. scripts/framework/require_overseer_approval.py: D6 only. Do not touch main() or the
   CI predicate (that is S3b-2). parse_codex_pin_conf and its constants already exist.
2. scripts/automation/pr_review_cli.py: D8, D9, D11 item 1 for S3b-1.
3. scripts/automation/lib/overseer_second_review.py: public stamp_tier, private
   _gate_tier, with approval_gate calling _gate_tier (one computation, no behaviour change).
4. bootstrap/pr_review.sh: D11 item 2 only.
5. tests/framework/test_require_overseer_approval.py: B1-B10, B53.
6. tests/automation/test_pr_review_wrapper.py: B23, B24, B26-B33, B45, B47, B51, B67,
   plus the S3b-1 updates to existing tests and the Harness copies in §5.3.
7. tests/automation/test_pr_review_resolution.py: B25, B43, B46, B52, B54-B56, plus the
   S3b-1 updates in §5.3.

The worker is writing .claude/agents/overseer.md, bootstrap/overseer-cron-prompt.md, the
docs and the prompt artifact at the same time. Do not edit those. B67 asserts on the two
.md files; write it from D11 item 3 (the literal stamp-status command and "STAMP-SKIP:"
inside each file's reuse section) and expect it to pass once the worker's edits are in.

OUT OF SCOPE (S3b-2, blocked on #2721): D7, D10, D13, trusted_pin, pin_lag, github.py,
approval_merge.py, overseer_merge_cli.py. No merge gate reads a stamp in this slice.

RULES
- The vendor-per-tier rule comes only from osr.required_vendorset / vendors_list.
- A record that ran codex is never stamped codex=none. An unstampable authorizing verdict
  is refused with nothing posted. The refusal never depends on the audit read or write.
- Do not weaken or delete an existing test beyond the changes §5.3 names. If another
  existing test fails, report it with the reason before changing it.
- Each test must fail when the behaviour it names is reverted.
- Tests leave no temp files (tests/conftest.py enforces zero leaks).
- Keep comments short; cite the TD item, do not restate it.

RUN BEFORE REPORTING
- scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider on the three test
  files, plus every other tests/ file that references pr_review_cli, pr_review.sh,
  approval_gate or require_overseer_approval (grep for them).
- black, isort, flake8 and mypy as the repo's gates run them, on the changed files.

REPORT: files changed, a per-ID table of the B tests, any existing test changed that §5.3
does not name, any deviation from the TD, test results, and the AGENTS.md self-flag
(RISK/CONFIDENCE/BLAST RADIUS).
```

## Governance text (top-level worker session)

CLAUDE.md #1347 reserves agent-definition edits for the top-level session. The text comes from TD-2631-S3 D11 item 3:

- `overseer.md`: the `stamp-status` reuse condition, checked last, with `STAMP-SKIP`; a "Codex pin stamp" bullet in step 4a with the handling of each `pin_stamp_unavailable` reason; the step 6 exception to halt-on-failure; the "Never ask for approval without it" sentence.
- `overseer-cron-prompt.md`: the same reuse condition and failed-read exception.
- `docs/AGENTS.md`: a short description of the stamp and `stamp-status`. This file is not in the TD's S3b-1 list; readiness check REQ-W-11 requires a `docs/` change whenever an agent definition changes.
- `tests/automation/test_overseer_second_review.py`: `test_d7_u1` allowlists the callers of `_record_floor_tiers`. TD D8 item 1 makes `stamp_tier` a caller, so it joins the list. The TD's file list does not name this file.

## After review

- unit-test added cases for code-review's findings and for mutation survivors.
- The coder made one fix for a Codex HIGH (CWE-178): after the scope check, `--repo` takes the origin's spelling, because record, raise and lock lookups are case-sensitive. Two tests cover it.
- Second review, SR2-T1 / SR2-T1a (CWE-367): `stamp_tier` returns the tier, the record and an invalid-file flag from one locked snapshot, so a review that finishes while it waits for the lock is the one stamped and marked. A record file at or above the needed vendor set that cannot be read refuses the stamp. Tests B68-B71.
- Two test additions: a mixed-case origin spelling in the wrapper tests, and B10 now compares the shipped conf with the resolved pin instead of a hardcoded one.
- `overseer.md` (top-level session): the `body_contains_marker` paragraph now also names the `hos:overseer-pin` stamp, and step 4a says how an `invalid_record` refusal clears.
- TD-2631-S3 (D8, D9, tests B68-B71) and ADR-2357 were amended for SR2-T1 by technical-design and the architect.
- unit-test added five more cases after the review of that round.
- Final second review, SR3-T1 (CWE-863): an interim APPROVE's record must also pass G1c's verdict and finding test (`osr.record_approves`, refusal `not_approved`). Tests B72-B74.
- `overseer.md` and `overseer-cron-prompt.md` (top-level session) got the architect's SR3-T1 wording: `not_approved` handling, and `stamp-status` reuse matched on `head_sha` and `review_id`.
- SR4-T1 (after the design amendments merged in #2740): the `coder` got this brief: "Generalise the lock-timeout helper to take the current reason, `lock_timeout` or `not_approved`. The run it counts is of either reason in any mix; every other kept record ends it, the two stuck reasons included. At `PENDING_STUCK_AT` the current reason picks `lock_stuck` or `not_approved_stuck`. Call it for `not_approved` on both the interim and the approve path. TD line 471 and B75 are the rule where line 470 differs. Add B75; B74 also requires `not_approved_stuck`."
- `overseer.md` step 4a (top-level session) got TD D11 item 3's SR4-T1 text: the bound on both reasons, the `not_approved_stuck` escalation sentence, and fixing a wrong directory mode before `needs-human` is removed.
