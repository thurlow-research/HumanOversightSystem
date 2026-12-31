# Prompt Artifact: #2747 part 2, redesign of what the gates read

| Field | Value |
|---|---|
| **Changed files** | `docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md` (new in PR #2758, revision 7 on 2026-12-31) |
| **Description** | Design review after two overseer bounces (PRs #2754 and #2756). Answer: redesign, in four code slices (S4 needs a human decision on its own PR) |
| **Date** | 2026-12-28, 2026-12-31 (revision 7) |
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

## Revision 7, 2026-12-31

After S1 (PR #2771) and S2 (PR #2773) merged. The document is brought in line with the merged code, and the open points for S3 and S4 are settled here, so that their code PRs need no design edit. Model: claude-opus-5-6. Risk: HIGH. The edit of an approved design needs ScottThurlow's authorization.

15. **`architect`, round 7,** with this brief:

```
Issue #2747 part 2. Write revision 7 of docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md. You are the architect; you own this text.
Branch worker-2747-gate-input-design-rev7-261231172001-3695438 is checked out at origin/main 85ef6d5a45. Slices S1 and S2 are
merged (S2: PR #2773). Documents only: edit only that one file. No commit, no branch switch, no stash, no git checkout of files,
no GitHub writes, no vendor CLI (agy, codex, claude).

GOAL: the document says what S1 and S2 really do, and S3 and S4 can be built from it without a design edit in their code PRs.
Design edits go in their own PR (ruling on #2119), and each edit of this document needs ScottThurlow's authorization, so ask once.

SOURCES
1. .claudetmp/2747s2/keep-td-rev7-full.md: your earlier full revision 7 (four S1 corrections and rulings 1 to 11). Start from it
   (cp), then correct it. It predates rulings 12 to 26 and the merge.
2. prompts/scripts/oversight/gates/secret_scan_input.v2747.md, "Architect rulings": all 26, final wording.
3. The merged code: scripts/oversight/gates/{secret_scan.sh,secret_scan_input.py,bash_check.sh,bash_check_scan.py,
   portability_check.sh}, scripts/oversight/{secret_scan_logic.py,run_gates.sh,lib/changeset.sh}. Where text and code differ, the
   text follows the code, or you list the difference as an open point. Check each claim you write against the code.
4. Open points: `bash bootstrap/query_issues.sh --app worker --issue 2772 --full` and `--comments 2772`; the same for 2770; and
   `--comments 2747` (S3 points 8 to 10 and "S3, one more point", the human-proxy decision of 2026-12-28T22:04Z, the S1 lists).

CONTENT
a. S1 and S2 as merged, including the tables of section 5 where a rule changed. Name #2770 and #2772 for what is open.
b. S3: the corrected staged-link rule as decided on 2026-12-28 (every part before the last must be a folder, in the index and on
   disk; a regular file there means exit 3; links that are absolute, leave the repository or enter a submodule are refused;
   the message names --diff HEAD; the test row with d/../a.sh and d replaced by a file). Rule on links to folders (the lint and
   type gates can read them), on eol=crlf, on a file in a folder without search permission, on a broken link that is dropped as
   deleted, and on whether S3 or #2772 makes changeset.sh refuse X^! and X^@ (point 5 of #2772).
c. S4: the exact format of an exception line (id, one space, path as git prints it with -z, split at the first space). Check
   section 2.5 against the merged collector: the copies N, Ns and Nu, the stamp rule (#2772 point 21), and that nothing in the
   text assumes code that isn't there. Allowlist comments remain ScottThurlow's decision, on the S4 code PR.
d. Status line, "Human Review Required" and section 7 (a round 7 entry). The decision on keys added and removed inside a range was
   made when ScottThurlow approved PR #2773; it stays open work in #2757.

RULES
- Smallest text that does it. No new mechanism unless a listed point needs one; prefer refusing input to handling it.
- Do not weaken a rule that is approved. If a change loosens anything against revision 6 or against main, list it in section 7
  with the reason, so the human sees it.
- When you write a rule about a path, state the type of every part. When you write "anything else", test it against each case.
- Probe git and bash behaviour in a scratch repo (mktemp -d, removed after) rather than from memory. env -i and fake values only
  if you look at an environment. Commands under two minutes.
- Plain English, short sentences, in the document's own style.

REPLY in under 350 words: the rulings you made for b and c, each loosening, anything the merged code gets wrong, and open points.
```

16. **`code-reviewer`, `security-reviewer`, `reliability-reviewer`,** on revision 7: does the text match the merged code, can a coder build S3 and S4 from it without guessing, and can a gate built from it still pass on input it did not read? Then agy and Codex on the full range.

    Result of the first pass: the three reviewers each asked for one correction (a new file in a folder without search permission is missing from the list that is looked up); agy asked for changes, one high (a link loop above a file counted as "deleted"); Codex approved.
17. **`architect`, round 8.** Rule on all points in one pass, by class: which paths does the selector name that no list contains, and which lookup errors really mean that a file isn't there? Adopt the smallest text, or reject with a reason in section 7. Result: approved; the lookup covers the whole index, and only "no such file" and "not a folder" count as absent.
18. **The three reviewers, round 2,** on the correction and on the whole range, then agy and Codex again. Result: all three approved; agy and Codex asked for changes, with mediums and lows only.
19. **`architect`, round 9,** the last one. Small corrections only, no new mechanism: one rule for submodules and their parent folders; do the lint and type gates read a submodule named `pkg.py` (test it with the real gates, and choose the smallest consistent answer); NUL and carriage return in comments of the exceptions list, and paths that aren't UTF-8. Result: approved. The gates do read such a submodule, so the shared list leaves submodules out and names them.
20. **The three reviewers, round 3,** on these corrections, and one last run of agy and Codex on the full range. What they still raise is disclosed in the PR.
