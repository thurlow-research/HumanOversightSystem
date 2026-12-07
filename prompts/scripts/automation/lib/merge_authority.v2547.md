# Prompt artifact — #2547 (scope the same-head bounce dedupe to the PR)

- **Issue:** #2547 (overseer silently re-bounces a replacement PR at the same head)
- **Source files:** `scripts/automation/lib/merge_authority.py`, `scripts/automation/merge_authority_cli.py`, `tests/automation/test_bounce_gate.py`, `tests/automation/test_merge_authority_cli.py` (and/or `tests/automation/test_route_pr.py`)
- **Design:** `docs/v0.7.0/TECHNICAL-DESIGN-2209-s1-route-bounce.md` TD-D9, amended for #2547 in the same branch
- **Model:** claude-opus-5-5 (worker, autonomous cycle worker-hos-261207125001-3550768)
- **Date:** 2026-12-07
- **Risk tier:** HIGH (merge-authority bounce logic; precedent #2227 artifact)
- **Human review status:** none yet; CODEOWNER review applies at merge.

## Prompt (as dispatched to `coder`)

Fix issue #2547. `record_pr_bounce` in `scripts/automation/lib/merge_authority.py` dedupes on
`(cid, head_sha)` only, through `bounced_on_head(cid, head_sha)`. When the worker opens a
replacement PR B at the same head as an already-bounced PR A, every finding identity is already
recorded (for A), so `nothing_new` is true and the TD-D9 repair path runs for B: it labels B
`needs-ai` and converts it to draft with no bounce comment and no `pr-bounced` audit event.
`_latest_bounce_time` and the CLI's `_prior_on_head` (used by `route` rule 6c and by `bounce`)
have the same PR-blind scoping.

Required design (stop and report if any part is impossible as stated):

1. **`bounced_on_head`** gains a keyword-only `pr_number: Optional[int] = None`. When given, an
   event whose `pr` field is an `int` (not `bool`) different from `pr_number` is skipped. An event
   with no int `pr` field (legacy) still counts, as today. `None` keeps today's behavior exactly.
   The decision lives in ONE private predicate, `_event_applies_to_pr(event, pr_number) -> bool`,
   used by both `bounced_on_head` and `_latest_bounce_time`; neither restates the rule inline
   (TD-D9, architect item 4).
2. **`_latest_bounce_time`** gains the same optional `pr_number` filter, with the same legacy rule.
   `_repair_bounce_finalize_unlocked` passes its own `pr_number`, so `T` is the time of the latest
   bounce posted on **this** PR.
3. **`record_pr_bounce`**, inside the bounce lock:
   - The dedupe (`prior_identities` / legacy key set, `nothing_new`) uses
     `bounced_on_head(cid, head_sha, repo_root=..., pr_number=pr_number)`. So a different PR at the
     same `(cid, head)` gets a fresh bounce: comment posted, `pr-bounced` event written (with
     `pr: <B>`), then label + draft finalize, subject to the cap as today.
   - Finding-id allocation (`next_finding_index`) keeps using the **unfiltered** prior on the head,
     so ids `<head12>-F<k>` stay unique per head across PRs.
   - The same-PR path (all identities already bounced on this PR at this head) is unchanged: TD-D9
     repair, `skipped=True`.
4. **CLI (`merge_authority_cli.py`)**: `_prior_on_head` takes the PR number and passes
   `pr_number=` to `bounced_on_head`; both callers (`route` around line 1367 and `bounce` around
   line 1670) pass the PR being evaluated. So `route_pr` rule 6c (NOOP + repair-finalize) only
   fires when the findings were already bounced on this same PR at this head; a replacement PR at
   that head reaches rule 6d/6e instead.
5. **Tests** (hermetic, no network, temp only through pytest `tmp_path`; the suite enforces zero
   leaked temp entries):
   Name each test with its TD test ID (docs/v0.7.0/TECHNICAL-DESIGN-2209-s1-route-bounce.md):
   - **T-BG-11** (acceptance): a prior `pr-bounced` event for PR A at `(cid, head)`, then
     `record_pr_bounce` for PR B at the same `(cid, head)` with the same findings: PR B gets one
     posted comment and one new `pr-bounced` event with `pr == B`, `skipped` is False, and no
     repair-only path ran. The new finding ids do not collide with A's.
   - **T-BG-12**: same-PR repeat still skips and repairs exactly as today (T-BG-3 / T-BG-5 stay
     green unchanged).
   - **T-BG-13**: a legacy prior event with no `pr` field (and one with a `bool` `pr`) still
     dedupes for any PR.
   - **T-BG-14**: `_latest_bounce_time(pr_number=A)` ignores B's later event; with `None` it
     returns B's.
   - **T-BG-15** (cap): replacement PR B at an exhausted budget → `at_cap=True`, nothing posted or
     written.
   - **T-CLI-11**: `route` on PR B whose findings were bounced on PR A at the same head is not rule
     6c and carries no `repair-finalize` (reaches 6e BOUNCE); at an exhausted budget it reaches 6d
     ESCALATE `bounce-cap`.
   - **T-CLI-12**: `bounce` on PR B posts and writes an event with `pr == B` instead of returning
     `same-head`.

Rules:
- Edit only `scripts/automation/lib/merge_authority.py`, `scripts/automation/merge_authority_cli.py`
  and tests under `tests/automation/`. If you need any other file, stop and ask. Do not edit
  `.claude/agents/**`, the contract, docs, or SCRIPTS-INDEX.md.
- Never run `git stash`, `git checkout` or `git reset`.
- Commit with the trailer block given in the dispatch (one contiguous trailer block).
- Self-flag per AGENTS.md (RISK / CONFIDENCE / BLAST RADIUS).
- Run `scripts/oversight/.venv/bin/python -m pytest tests/automation -q` and make it pass, then run
  `bash scripts/framework/run_tests_inner_loop.sh` and report the result.
