# Prompt Artifact — New work directive never instructs closing an unlabeled draft (#2634)

| Field | Value |
|---|---|
| **Generated file** | `bin/hos-cron` (+ `docs/CRON-SETUP.md`, `tests/automation/test_hos_cron.py`; `.claude/agents/worker.md` authored directly by the worker session per CLAUDE.md "Agent-definition edits") |
| **Description** | #2634: the #2351 "abandoned draft" directive told the worker to close any draft with neither `needs-ai` nor `needs-human`, which also matches a draft a human ruling keeps open for a hand-merge (PR #2633, 2026-12-11). Keep the #2351 predicate and exclusion unchanged; remove the close instruction from the directive and narrow worker.md "Re-entry after a bounce" step 6. |
| **Date** | 2026-12-18 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (worker-declared; architect expects MEDIUM: protected surfaces `bin/**` and `.claude/agents/**`, directive text only, no predicate or API change) |
| **Human review status** | ⬜ Pending |

---

## Architect ruling (binds the coder)

The issue's options were all rejected:
- **A (require `needs-human`)** conflicts with ADR-2213 AD-11, because a proxy-applied `needs-human` blocks `overseer_merge.sh on-human-approval`.
- **B (new label)** fails the same way, to a single label removal, and needs an admin to create the label.
- **C (marker/relay lookup)** would not have caught #2633, whose escalation had already been answered, and adds an API read per draft per cycle.

**Ruling:** the cycle cannot tell a human-held draft from an abandoned one without fuzzy reads, so it does not try. Both stay excluded from the in-flight count, and new work stays ALLOWED, as #2351 intended. The directive stops telling the worker to close them. The predicate, the exclusion, the audit event name `cycle-pr-abandoned-draft` and the stdout log line are all unchanged, and nothing in the fail-closed `unknown` path changes. Accepted residual: a genuinely abandoned draft that re-entry did not close now lingers until a human acts. It does not block work and is audited every cycle.

## Worker-authored change (not coder)

`.claude/agents/worker.md`, "Re-entry after a bounce" step 6. The sentence "Never leave a worker PR with neither `needs-ai` nor `needs-human` and no reviewer action pending — if no actor label applies, close it." becomes: "Close only a PR whose abandonment you are recording in this cycle. Never close a PR that a human ruling or human-proxy relay keeps open (for example "keep #N open", or a pending hand-merge), whatever its labels, and never close one on the strength of the cycle's New work directive alone (#2634)." The backstop sentence becomes: "`bin/hos-cron` excludes such a draft from the in-flight count but never instructs closing it."

## Prompt

Dispatched by the autonomous worker to the `coder` subagent (exact text below).

```
Implement HOS issue #2634 in the Worker clone root (current directory) on branch worker-2634-human-held-draft-261218200501-2437352 (already checked out — do not create or switch branches; never git stash or git checkout other refs). The worker has already edited .claude/agents/worker.md (step 6 of "Re-entry after a bounce") in the working tree — leave that file exactly as it is, but include it in your commit. Read prompts/bin/hos-cron.v2634.md first: the architect ruling there binds you.

Problem: bin/hos-cron's New work directive (around lines 3164-3173) prints, for a draft worker PR with neither `needs-ai` nor `needs-human`, "...abandoned drafts #N ... Close them per .claude/agents/worker.md "Re-entry after a bounce" step 6." That also matches a draft a human ruling keeps open awaiting a hand-merge; closing deletes its head branch.

Changes (exactly these; do NOT change the predicate at ~1511-1525, the exclusion at ~1568-1581, the audit event name, or the stdout log line "is an abandoned draft (no needs-ai / needs-human)"):
1. bin/hos-cron ~3166-3170: replace the printf format string with exactly
   'Reason: the only open worker PR(s) are unlabeled drafts #%s (draft, neither `needs-ai` nor `needs-human`) — excluded from the in-flight count (#2351). This is NOT an instruction to close them: a draft may be held open by a human ruling (e.g. awaiting a hand-merge). Do not close, push to, or relabel them on the strength of this directive; close one only under .claude/agents/worker.md "Re-entry after a bounce" step 6, in the cycle that escalates or replaces it.\n'
   keeping the same argument expression, and update the comment above it (currently "the worker must see that a draft was deliberately ignored (and should close it)") to say the worker must see the draft was excluded, and that the directive never instructs closing it because it may be human-held (#2634).
2. docs/CRON-SETUP.md line ~391, the `cycle-pr-abandoned-draft` row: replace "the repeat each cycle is the signal to close it (`.claude/agents/worker.md` "Re-entry after a bounce" step 6)" with "the repeat each cycle makes a draft left open visible to the human; it is not a close instruction — the draft may be human-held (#2634)".
3. tests/automation/test_hos_cron.py, following the fixture style of the existing #2351 tests (~6680-6760):
   a. Edit test_context_block_abandoned_draft_does_not_block_new_work: assert "unlabeled drafts #856" in context (replacing the "abandoned drafts #856" assertion), "NOT an instruction to close" in context, and "Close them per" not in context. Keep the stdout "abandoned draft" assertion (log line unchanged).
   b. New test_context_block_human_held_draft_never_told_to_close (#2634 replay of PR #2633): single draft PR, labels empty, no approvals, no CHANGES_REQUESTED, mergeable clean → assert "NEW WORK: ALLOWED", no context line contains both "#856" and "Close them", and "Do not close" in context.
   c. New test_context_block_abandoned_draft_with_unreadable_sibling_never_says_close: two draft PRs (856, 857), labels empty, #857's detail read fails → assert BLOCKED with routing unknown and "Close them" not in context. (If an existing test already covers the unknown routing for this exact setup, extend it with the "Close them" absence assertion instead of duplicating.)
   d. New doc-text test (in test_hos_cron.py): read .claude/agents/worker.md, assert it contains "never close one on the strength of the cycle's New work directive alone" and does NOT contain "if no actor label\n   applies, close it" nor the single-line form "if no actor label applies, close it" (normalise whitespace before checking).
   Every new/edited assertion must fail if the bin/hos-cron / worker.md change is reverted — verify that by temporarily reverting and running the tests, then restore.
   test_context_block_draft_with_needs_human_still_blocks must remain unchanged and passing.
4. Run: scripts/oversight/.venv/bin/python -m pytest tests/automation/test_hos_cron.py -q -k "draft or worker_md" and then the full file; both must pass.
5. Commit once (all four files plus nothing else) with message
   "[AI: hos-worker-hos[bot]] fix(#2634): directive never instructs closing an unlabeled draft (may be human-held)"
   and this exact single contiguous trailer block after one blank line (no blank lines inside it):
   Prompt-Artifact: prompts/bin/hos-cron.v2634.md
   AI-Model: claude-opus-5-5
   AI-Risk: MEDIUM
   Supervised-by: ScottThurlow
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Also include prompts/bin/hos-cron.v2634.md (already written by the worker) in the commit.
Self-flag per AGENTS.md (RISK/CONFIDENCE/BLAST RADIUS) in your reply, and list the commit SHA.
```
