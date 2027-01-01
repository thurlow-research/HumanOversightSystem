# Finding: Raising the blocking bar cut late send-backs, not findings

**Role:** oversight-mechanism — a stopping rule for repeated LLM review of one PR

**First observed:** 2026-12-13 (Seriatim PR #276, 17 review rounds). Measured 2026-12-29 over 81 PRs.

**Evidence strength:** observational. One project, one primary reviewer family, and a rule change that was not randomized. Whether quality held is **not yet known** (see "What this does not show").

---

## The finding

When an LLM reviews a PR, the author fixes the findings, and the LLM reviews again, a later round is about as likely to report something as an earlier one. Some PRs get a clean review early and finish. For the others, more rounds under the same bar did not make a clean review more likely, and a few PRs went on for many rounds.

What changed the late rounds in our data was the **bar**, not the reviewer. From round 6, a finding could block only if the first reviewer rated it high and a second model family agreed. Late send-backs fell from 24 of 28 reviews to 1 of 33, while the reviewer kept reporting as much as before. The remaining findings were filed as follow-up issues instead of being fixed in the PR.

So in these late rounds, whether a PR was sent back depended on the **decision rule** more than on the reviewer. `nondeterministic-review-gate-converges-on-zero-new.md` showed this for repeated runs over a whole corpus at release time. This finding is the per-PR version, where the material also changes between rounds because of the fixes.

## The convergence problem, measured

Source: the Seriatim overseer's review log, 2026-12-10 to 2026-12-29 08:58Z. It holds 345 reviews of 81 PRs, with 1,090 findings. A finding still open from an earlier round is counted again in each round.

**Through round 5, nearly every verified finding that the PR introduced blocked it.** Under that fixed bar:

| Round | Reviews | Reviews with a finding | Sent back | Findings per review |
|---|---|---|---|---|
| 1 | 81 | 83% | 83% | 3.28 |
| 2 | 66 | 86% | 83% | 2.97 |
| 3 | 54 | 81% | 81% | 3.02 |
| 4 | 45 | 87% | 84% | 3.18 |
| 5 | 38 | 82% | 82% | 3.03 |

The send-back rate is flat across five rounds. Later rounds contain only the PRs that had not finished, which could hide progress, so the same PRs were also followed over time. For the 38 PRs that reached round 5, findings per review fell from 4.92 to 4.16, 3.89, 3.61 and 3.03. That is real but slow: after four rounds of fixes, 31 of the 38 were still sent back.

**Many PRs still finished early.** For 40 of the 81 PRs, the last review in the log came within five rounds, found nothing, and approved the PR or recommended it to the maintainer. 32 PRs went to a sixth round or later.

**Most send-backs had no high finding.** Of all 260 send-backs, 223 (86%) contained none, by the reviewer's own first rating.

## The effect of raising the bar

On 2026-12-13, after PR #276 passed 14 rounds, the maintainer added the round-6 rule. Each finding the reviewer rates high goes to a second model family, and it blocks only if that model also rates it high or critical. If the second model can't be reached, a verified high still blocks. The rule covers findings only: a failed required check still blocks a PR in any round. Rounds 4 and 5 did not change, so they serve as a rough comparison:

| | Reviews (PRs) | Sent back | Findings per review |
|---|---|---|---|
| Rounds 4–5, before the rule | 13 (7) | 85% | 2.38 |
| Rounds 4–5, after | 70 (38) | 83% | 3.24 |
| Round 6+, before the rule | 28 (5) | 86% | 2.64 |
| Round 6+, after | 33 (28) | 3% | 4.03 |

- **Most of the fall follows from the rule itself,** because the rule removes most of the grounds for a send-back. The number alone proves nothing about quality.
- **The one late send-back was not caused by a finding.** In round 6 of Seriatim PR #321 (2026-12-16), a required CI check was red because a container image could not be pulled (seriatim#327). The reviewer sent the PR back for that. It also asked for the CI results in the PR body, and filed its other minor finding as a follow-up. Neither finding was high, so there was nothing for the second model to confirm. Once the check passed on a re-run, the same commit was approved.
- **The informative number is the last column.** The reviewer did not become satisfied. 32 of the 33 late reviews still reported findings. Only the consequence of a finding changed.
- **The confirming model never agreed that a finding was high.** The first reviewer rated 7 late findings high, and the second family downgraded all 7. Either the first reviewer over-rates late findings or the second under-rates them. This data cannot say which.
- **Not every PR then finished unaided.** 7 of the 33 reviews ended in an escalation. For the 28 PRs, the last verdict in the log is 21 approved, 4 recommended to the maintainer, and 3 escalated. The log records verdicts, not merges.

## Why the loop does not settle

These are explanations, not measurements. The log does not record whether a finding was new, a repeat, or caused by an earlier fix.

1. **An LLM reviewer samples.** Each run draws a different subset of the real, mostly small defects (`nondeterministic-review-gate-converges-on-zero-new.md`).
2. **Fixes add material to review.** A fix that adds a guard gives the next round a new guard to question. On Seriatim PR #276, each round found new, real problems one layer deeper in the same area (#2614, entry 46).
3. **Re-review tends to reopen the whole change** unless it is limited to the fix diff.
4. **Follow-ups restart the loop elsewhere.** Filing a finding and then working on it at once moves the loop from the PR to the backlog. In one Seriatim slice, 38 new follow-ups were filed over 37 merged PRs, about one per PR (seriatim#383). We did not count how many were closed in that time, so this does not show whether the backlog grew or shrank.

## The rule we moved to

The bar rises with the round, so early rounds are strict while fixes are cheap and context is fresh, and later rounds must justify their cost:

| Round | What sends the PR back |
|---|---|
| 1 | Medium and above |
| 2 | High and above, plus a medium that can fail in the unsafe direction |
| 3–5 | High and above |
| 6+ | High and above, only if a second model family confirms it |

It is meant to be used together with these parts:

- **Everything below the bar is filed, never dropped**, and is batched by severity instead of being worked at once. This is the answer to cause 4.
- **A severity floor.** A defect that can fail in the unsafe direction (a false "safe" or "done", data loss, exposure, silently dropped work) is never rated low.
- **Only defects the PR introduced can block it.**
- **Recurring trouble in one area means redesign or split,** not another patch. This is the answer to cause 2.
- **Severity is never raised to get past the bar.** Independent sampling of ratings checks for this.

Applied to the recorded findings of the 95 Seriatim send-backs between 2026-12-19 and 2026-12-29, these cutoffs remove the recorded grounds for blocking from 51 (seriatim#383, amendment of 2026-12-29). This is an estimate, not a count of send-backs avoided: under the new cutoffs, the later rounds would have been different too.

## What the literature says

This was a targeted search on 2026-12-29 (the project's review library, alphaXiv and Semantic Scholar), not a systematic one. **We found no study of a blocking bar that rises by round.** The closest work supports the parts of the rule separately.

**Supports limiting rounds:**

- Shukla et al. 2025 ([10.1109/ISTAS65609.2025.11269659](https://doi.org/10.1109/ISTAS65609.2025.11269659)) had GPT-4o repeatedly "improve" code that started out secure. Vulnerabilities per sample averaged 2.1 in the first iterations and 6.2 in iterations 8–10. The authors recommend at most three consecutive LLM-only iterations before a human review. The prompts were open-ended improvement requests, not fixes for specific findings.
- Kiecker et al. 2026 ([arXiv 2607.05197](https://arxiv.org/abs/2607.05197)) found that the first three or four repair steps bring most of the gain, with almost none after five to seven. The feedback came from tests and compilers, not from review.
- Porter et al. 1995 ([10.1145/222124.222144](https://doi.org/10.1145/222124.222144)) studied human inspection by 11 professional developers. Repairing defects between inspection sessions did not raise the detection rate, and it sometimes lengthened the process greatly. The results are preliminary: 34 of 64 planned inspections were complete.
- Biffl et al. 2001 ([10.1109/ICSE.2001.919090](https://doi.org/10.1109/ICSE.2001.919090)) had 31 student teams inspect a requirements document twice. The second inspection found far less (21% of the defects, against 46%) and its net gain was much smaller. **It still paid for itself for most teams**, so this supports expecting less from later rounds, not skipping them. The cost model assumes that fixes add no new defects.
- J. Huang et al. 2024 ([arXiv 2310.01798](https://arxiv.org/abs/2310.01798)) found that self-correction without outside feedback made reasoning worse. Using the correct answer to decide when to stop made the same loop improve. The tasks were math and question answering, not code.

**Supports not trusting a late finding just because it was reported:**

- Jin and Chen 2026 ([10.1007/s10515-026-00638-5](https://doi.org/10.1007/s10515-026-00638-5)) found that LLMs often judge correct code to be non-compliant or defective. For most models, prompts that asked for explanations and corrections made this worse. **This also limits our rule:** 87.2% of the reasons given for false rejections were logic, requirement, boundary or misread-specification claims, not style or performance nitpicks. False findings can therefore look severe, and a higher bar alone may not remove them. That is a reason to keep the independent confirmation, not only the severity cutoff. The study used small Python functions.
- Wang-Lin et al. 2026 ([arXiv 2609.10123](https://arxiv.org/abs/2609.10123)) found that models keep "finding" bugs in bug-free code, and that review-and-fix loops can cycle without end. They used small models on competitive programming tasks.

**Closest to a stop based on severity:**

- Moreira 2026 ([arXiv 2604.16399](https://arxiv.org/abs/2604.16399)) gives the closest rule. Its design-critique loop stops when a version changes by less than 15%, no critical finding is left, and every important finding is resolved or explicitly deferred with a reason. The bar is fixed, not rising, and it covers designs, not PRs. The author calls the thresholds personal calibrations (N=1) that still need testing.
- Zhang et al. 2026 ([arXiv 2609.03943](https://arxiv.org/abs/2609.03943)) stop when no high-consequence concern is unresolved. Revising the existing concerns gave less overcritique (8.1%) than generating the review again (17.3%). This was review of papers, not code.

**Evidence against stopping too early:**

- SWE-Review 2026 ([arXiv 2607.06065](https://arxiv.org/abs/2607.06065)) found that review-and-revise rounds did raise the share of issues resolved, mostly by round 3. This fits a rule that keeps early rounds strict, and it argues against one that skips them.

Compared with this work, the rule here adds a bar that rises in steps, instead of a fixed bar or a fixed number of rounds. We found no outside evidence for that step. Filing what falls below the bar resembles Moreira's explicit deferral, which is also untested.

## What this does not show

- **That quality held.** Raising the bar trades known, tracked defects for finishing. Whether those defects later cause harm is open. Hypothesis H3 of the pre-registered experiment on seriatim#383, to be read out at the end of its deliverable D1, covers part of it: it counts closed low findings that come back as medium or higher. **H3 alone can't test the cutoffs for rounds 1 to 5.** They ran alone only from 2026-12-29 to 2027-01-01. Then a two-reviewer trial replaced them for the reviews it covers, and other changes meant to cut rounds started the same day, so their effects can't be separated. Since then, some findings are also dropped without an issue, and H3's count can't see those. The data must be split at both dates, and a real test needs the follow-ups from those three days traced, or a new comparison. This file reports only the data from before the 2026-12-29 change and tests none of the registered hypotheses.
- **That the full rising bar works.** Only its round-6 step has been observed. The cutoffs for rounds 1 to 5 took effect on 2026-12-29, and ran alone for about three days.
- **That the round-6 rule alone explains how these PRs ended.** The change was not randomized, and the log shows review verdicts, not why each PR finished.
- **That it generalizes.** Before the round-6 rule, the late rounds came from only 5 PRs, and 11 of those 28 reviews were of one PR. The project, the PR limit and the mix of work changed during the period too.

## Implications

- **For practice:** set the stopping rule before the first review. Under "fix everything, then re-review", 32 of these 81 PRs were still in review after five rounds.
- **For evaluating AI reviewers:** the number of findings in a late round says little about whether a PR is ready. Report severity, whether each finding is new, repeated or caused by a fix, and what the finding led to.
- **For oversight:** this LLM reviewer still reported findings in 32 of 33 late reviews. Any pragmatism about late findings had to be written into the rule, where it can be inspected and audited.
- **The rising bar loosens oversight on purpose.** Under `ratchet-principle.md` only a human may make that change. Here the maintainer set each cutoff.

## Provenance

- Rule changes: round-6 rule, 2026-12-13 (#2614, entry 46); follow-up handling by severity, 2026-12-19 (seriatim#381); cutoffs by round, 2026-12-29 (seriatim#383 amendment). On 2027-01-01, a two-reviewer trial replaced these cutoffs for the reviews it covers (seriatim#383, amendment of 2027-01-01); no data from it is used here. HOS adoption is planned in #2654 and #2707.
- Data: the Seriatim overseer's `spotter-hits.jsonl`, split for the round-6 comparison at the first review recorded under the new rule (2026-12-13 23:20Z). The log is local and not published. Five early rows had no round number, so their round was derived from review order.
- Related: `nondeterministic-review-gate-converges-on-zero-new.md`, `operationalizing-a-nondeterministic-reviewer-as-a-gate.md` (its "accept" step is the same trade), `delete-the-conditional-rather-than-conditioning-it-better.md`, `ratchet-principle.md`.
