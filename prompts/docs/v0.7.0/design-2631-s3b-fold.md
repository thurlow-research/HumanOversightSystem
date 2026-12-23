# Prompt Artifact — #2631 S3b fold (TD-2631-S3, ADR-2357 S3b fold amendment)

| Field | Value |
|---|---|
| **Changed files** | `docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md`, `docs/v0.7.0/ADR-2357-overseer-second-review.md` (section "S3b fold amendment (architect, 2026-12-22)" and a pointer in S3-4) |
| **Description** | Folds the ruled S3b obligations into the merged S3 design before S3b is coded, and splits S3b into S3b-1 (writer) and S3b-2 (readers) |
| **Date** | 2026-12-22 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (design for the required merge-authority check; docs only in this PR) |
| **Human review status** | PR approval pending. ADR S3-8 item 5 needs ScottThurlow's clearance before S3b-2 is coded. S3b-1 does not depend on it |

## Provenance

Worker cycle `worker-hos-261222090502-173486` cut the branch from `origin/main` (`47074426f`) with
`bootstrap/create_branch.sh`. Two rulings require the fold before S3b is coded: the ops gate
(#2631, S3-OPS obligations, 2026-12-19) and ruling 2631 C (SR-C-H1, 2026-12-19).

## Prompts

1. **`technical-design`, fold.** Fold each ruled obligation into the TD as a contract plus a test
   row, tagged with its ID: SR-C-H1, S3-SR-M1, S3-SR-M2, S3-SR-L1, SR-B-H1, SR-B-M2, SR-B-L1,
   SR-B-L2, S3-OPS-M1, S3-OPS-S1, S3-OPS-S2, S3-OPS-N1 to N3. S3c-only obligations stay pending.
   Limits: 15 files, 10 commits, and a diff small enough for one unchunked second review. Report
   anything that needs an architect or human ruling instead of thinning it.
2. **`architect`, round 1.** Rule on held PRs, the merge-time pin re-read and stall recorder, the
   ADR wording, and a proposed writer/reader split. Edit the ADR only, and give exact TD changes.
   Result: APPROVED WITH CONDITIONS, AF1-AF17. Split accepted.
3. **`technical-design`, apply.** Apply AF1-AF17 verbatim, record follow-up #2720, and remove text
   the split makes stale. No new design decisions.
4. **Reviews, round 1.** code-review, security, reliability and ops reviewed `a6ee6675e`. All four
   returned CONDITIONAL.
5. **`technical-design`, round-1 findings.** Apply every finding. The worker settled the overlaps:
   the D13 streak is keyed by operator action (reliability M2), repeat comments are stopped by a
   marker line looked up before posting (reliability M1), and the comment text is the architect's
   (AF18).
6. **`architect`, rounds 2 and 3.** AF18-AF24. The ADR's held-PR rule gained four qualifying tests,
   and the overseer cron prompt joined S3b-1 so its reuse rule cannot drift from `overseer.md`.
7. **Delta reviews.** All four lanes approved `b9aed69a3`.
8. **Cross-vendor second review of `b9aed69a3`** (agy and Codex): nine medium or low findings.
   `technical-design` and `architect` applied all nine in one pass, followed by a last delta review.
   The worker's stop line: later medium or low findings go to the ledger, not to another round.

## Open human question

ADR S3-8 item 5: a PR carrying `needs-human` is not re-stamped automatically, so an operator must
remove the label from each qualifying PR before S3b-2 merges and after each pin rollover.
