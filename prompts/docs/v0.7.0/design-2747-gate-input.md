# Prompt Artifact: #2747 part 2, redesign of what the gates read

| Field | Value |
|---|---|
| **Changed files** | `docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md` (new) |
| **Description** | Design review after two overseer bounces (PRs #2754 and #2756). Answer: redesign, in four code slices (S4 needs a human decision on its own PR) |
| **Date** | 2026-12-28 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (design for a blocking security gate; documents only in this PR) |
| **Human review status** | PR approval pending |

## Provenance

The 2026-12-26 ruling on #2209 sends a slice with two overseer bounces to the design crew before any more code. The human-proxy confirmed this for PR #2756 on 2026-12-28. The question is fixed by the ruling: "What in our design should we reconsider?"

## Prompts

1. **`technical-design`.** Answer the question from the bounce findings, the gap list on #2747 and the rulings. Explain why the bounces happened and whether they share a cause. Choose redesign or keep. Prefer the smallest design that removes the bug class. A gate may refuse input it can't handle; it must never silently pass it. Measure claims in a scratch folder. Cover each gate's behaviour, interfaces and exit codes, a table of every finding and gap, PR slices, tests, and conflicts with rulings. The base-commit step stays separate.
2. **`architect`.** Approve the design, or say what must change. Don't trust its measurements. Try to find input that still passes unread in every mode. Check bash 3.2, the effect on consumers, whether each slice is safe to merge alone, and conflicts with rulings, `DECISIONS.md` and ADRs. Correct the document directly.
3. **Worker.** Record in section 6 that the human-proxy withdrew "Don't rebuild the scan around the index" on #2756.
4. **`code-reviewer`, `security-reviewer`, `reliability-reviewer`, round 1.** Review the design as the contract a coder will build from. Can a gate built from it still pass on unread input? Result: three CONDITIONAL verdicts.
5. **`architect`, round 2.** Rule on all 13 points in one pass, by class and not by example, and test each answer. Result: revision 2, approved.
6. **The three reviewers, round 2.** Check that revision 2 answers their findings. Result: all approved.
7. **agy and Codex, full range.** Result: request_changes, ten distinct points.
8. **`architect`, round 3.** Verify and rule on all ten points in one pass. For the finding on `allowlist` comments, measure the cost of ignoring them, and either adopt a fix with a protected way out or put the decision to the human. Result: revision 3, approved, with slice S4 and one question for the human.
9. **The three reviewers, round 3.** Result: code review approved; security and reliability asked for clearer rules for the S4 exceptions file, and for the human's decision to be made where approval is enforced.
10. **`architect`, round 4.** Apply those points only. Result: revision 4, approved.
11. **The three reviewers, round 4,** on revision 4: all approved. **agy and Codex** on revision 4: request_changes, ten points, two of them high.
12. **`architect`, round 5,** the last one. Verify and rule on each point, with one general rule where possible and no wider scope. Result: revision 5, approved. Keys that are added and removed inside a range stay open, as an older limit with its own follow-up issue. The worker's stop line: after one more outside review, open points are disclosed in the PR and not patched.
13. **`architect`, round 6.** The human-proxy sent PR #2758 back on 2026-12-28 for four corrections and allowed one more round for them. Correct only these: decide from git's index what a staged link points to (agy's high); keep the source when removing duplicate findings; treat anything but a regular file at the exceptions path as an error; say in the status line that two decisions are left. Test the link rule in a scratch folder. Result: revision 6, approved.
14. **The three reviewers, round 6,** on revision 6, then one more agy and Codex run. New medium or low points go to #2747 for their slice. A high is disclosed in the PR and left to the overseer.
