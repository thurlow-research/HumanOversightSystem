# Prompt Artifact: #2735, redesign of where the release panel gets its inputs

| Field | Value |
|---|---|
| **Changed files** | `docs/v0.7.0/TECHNICAL-DESIGN-2735-panel-inputs.md` (new), `docs/v0.7.0/ADR-1340-release-panel.md` (AD-1 carve-out (d), AD-3, AD-4, AD-6), `docs/v0.7.0/TECHNICAL-DESIGN-1340-release-panel.md` (pointers) |
| **Description** | Design review after two overseer bounces (PRs #2753 and #2759). Answer: redesign. This PR holds Design 1, the release run, in two code slices (S1, S2). Design 2 is #2760 |
| **Date** | 2026-12-29 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (design for the input of a release gate; documents only in this PR) |
| **Human review status** | PR approval pending |

## Provenance

The 2026-12-26 ruling on #2209 sends a slice with two overseer bounces to the design crew before any more code. The human-proxy's decision on #2735 (2026-12-28 12:04Z) repeats this for the slice, and the human-proxy confirmed it on PR #2759 (2026-12-29 11:04Z). The question is fixed by the ruling: "What in our design should we reconsider?"

## Prompts

1. **`technical-design`.** Answer the question from the two bounces, the rulings and the gap lists on #2735 and #2752. Redesign and keep are both allowed; decide on the evidence. Weigh the open Codex highs (the diff opened again by path, `GIT_INDEX_FILE`), the leftover submodule finding, the ADR-1340 AD-1 freeze, and whether PR mode and release mode belong in one slice. State an honest threat model. Prefer removing a mechanism to adding checks around it. Give the decisions, interfaces, a table of every finding with its severity unchanged, slices, tests that fail when the fix is reverted, the exact ADR amendment, and anything that needs a human. No code; prototypes in a scratch folder only.
2. **`architect`.** Form your own view first and try to break the proposal. Decide: the threat model when a reviewer CLI steered by the diff runs as the operator; whether the context file is named or dropped; no diff hash in the verdict; whether carve-out (d) is narrow enough; whether S3 needs a human ruling now; slice order. Check the temp folder against the temp reaper, moves across filesystems, and killed runs. If approved, correct the document directly and write the ADR amendments. Result: revision 2, approved with changes.
3. **`code-reviewer`, `security-reviewer`, `reliability-reviewer`, round 1.** Review the design as the contract a coder builds from. Can a panel built from it still count an unseen change as reviewed, or pass a PR author's text off as guidance? Can a failure read as a PASS? Result: three CONDITIONAL verdicts.
4. **`architect`, round 2.** Rule on every point in one pass, by class: files kept in the checkout in both modes, who runs the panel and from which checkout, links to the context file, required limits for the CLIs, what blocks a first real release panel, the archive step, missing tests. Verify each point first. Prefer removing a mechanism over adding checks. Result: revision 3, approved. Panel files move to git's own folder and the archive step is gone.
5. **Worker.** Record the human-proxy's decision of 11:04Z in section 10.
6. **The three reviewers, round 2,** on revision 3. Result: approved.
7. **Outside review (`agy`, Codex)** of revision 3. Result: request_changes, three highs from Codex.
8. **`architect`, round 3.** Verify each point and rule on all of them in one pass. Decide who approves the exclusion list, whether a new worktree removes leftover submodules, and what proof is needed that reviewers can't read local files. Keep both ratings where the architect disagrees with a vendor. No wider scope. Result: revision 4, approved.
9. **The three reviewers, round 3, with the architecture sign-off,** on revision 4. Result: two approved (`code-reviewer`, `reliability-reviewer`), two CONDITIONAL (`security-reviewer`, architecture).
10. **`architect`, round 4.** Correct only the points raised in entry 9, after verifying each. Give one rule for all code the panel runs, with its cost in approvals, and don't claim more than it gives. Widen nothing else. Result: revision 5, approved by the architect.
11. **The three reviewers, round 4, with the architecture sign-off,** on revision 5. Result: one approved (`code-reviewer`), three CONDITIONAL (`security-reviewer`, `reliability-reviewer`, architecture).
12. **`architect`, round 5, the last round.** Make small, exact corrections only. Verify the missed places the panel loads code from. A hand-made list doesn't converge, so make the rule testable with a trace, and say what a trace can't show. Name an audit log call that works. Say which of ScottThurlow's waiting questions S0 takes up. Don't claim more than the slices give. Result: revision 6, approved by the architect.
13. **Outside review (`agy`, Codex)** of revision 6. Result: request_changes. All open points were in the part about PR mode and what the panel trusts. The review cap was reached, and the human-proxy decided `2735 A` (2026-12-29 12:04Z): split the design, with one more round for Design 1.
14. **`technical-design`, the split.** Keep slices S1 and S2 and only the amendments they need. Design 1 must stand alone, say plainly what it doesn't fix, and keep the full list of what must land before the first real release panel. Move every other finding to #2760 with its severity unchanged, and lose none. Check each rule against the code. No new mechanism. Result: revision 7.
15. **`architect`, approval of the split.** Can a coder build S1 and S2 from this alone? Is the list complete and the same in the ADR and the design? Was a finding or a binding rule lost? Would each (R) test fail without its fix? Correct directly, with the smallest exact change. Result: revision 7, approved with corrections.
16. **`code-reviewer`, `security-reviewer`, `reliability-reviewer` and a separate `architect` instance,** on revision 7. Could a coder build it? Can a run count an unseen change as reviewed, or read a failure as a PASS? Are the open gaps, the severities and the binding list true? Result: four CONDITIONAL verdicts, corrections to the text only.
17. **`architect`, corrections.** Verify each point against the code and apply them in one pass, with the smallest exact text and no new mechanism. Result: revision 8, approved by the architect.
18. **Outside review (`agy`, Codex)** of revision 8. Result: findings on the run folder's parents, git's graft hint and two contracts that were only named. The overseer rated the first one high, and the human-proxy sent PR #2761 back for one text-only correction (2026-12-29 14:05Z).
19. **`architect`, text correction.** Fix the three points and name the two low ones in the slices; change nothing else. Make the parents of the run folder safe from the top level down, also when they already exist. Make the claim about the hint true for every process that inherits the variable, or drop it. Write out the git options and the name check from the code. Then search both documents for sentences the changes make false. Result: revision 9, approved by the architect.
