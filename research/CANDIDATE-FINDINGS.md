# Candidate findings

A register of claims we believe but cannot yet support with data. Each row names what would settle the claim, where that data will come from, and when to look again. It keeps a hunch from being cited as a finding, and keeps it from being forgotten.

**How a row graduates.** The data arrives and supports the claim: write the finding in `findings/` (or amend the existing finding the row names), add it to `findings/README.md`, delete the row, and add one line under "Graduated" below with a link.

**How a row dies.** The data contradicts the claim: delete the row and add one line under "Died" saying what the data showed and where. If the result is itself non-obvious, it may deserve its own finding.

Rows that name an existing finding are claims that finding makes, or implies, which have not yet been measured; settling them means amending that finding, not writing a new one.

---

## Open

| Claim | Settled by | Data source | Revisit when | Origin |
|---|---|---|---|---|
| Expensive review runs only at transition points, and spend per tier follows the three-tier model (`three-tier-review-cost-model.md`) | actual token spend per tier; where expensive review actually runs | R0 per-invocation token records (#2670) | after R0 | #2670 |
| A cycle with no work spends zero model tokens (`cost-gating-autonomous-oversight-loops.md`) | tokens per no-work cycle | R0 (#2670); R2 and #1196 | after R0 and R2 | #2670 |
| Splitting instructions into code, a short always-loaded core and orchestrator-loaded procedures saves tokens and misses no constraint (`instruction-architecture-split.md`, currently untested) | tokens saved by the split (R3); any constraint missed after it | R0 (#2670); R3 size check; #1643 | after R3 lands | #2670, #1643 |
| Delta-only re-review and pre-computed briefs find at least as many defects as full-context review (`more-context-makes-llm-review-worse-not-better.md`) | defects found per review before and after R1 and R4 | R0 (#2670); the R1 and R4 slices | after R1 and R4 | #2670 |
| #2654's stopping rule cuts rounds and tokens per PR (`nondeterministic-review-gate-converges-on-zero-new.md`) | rounds and tokens per PR before and after | R0 (#2670); #2654 | after #2654 lands | #2670, #2654 |
| Raising the blocking bar by round doesn't let more harmful defects through (`raising-the-blocking-bar-cut-late-send-backs-not-findings.md`) | escaped lows, and follow-ups later traced to a real failure, against the period before the cutoffs | seriatim#383, split at 2026-12-29 and again at 2027-01-01. These cutoffs ran alone only between those dates; a two-reviewer trial and other changes came next, and their effects can't be separated. H3 counts only closed lows that come back, and since 2027-01-01 it can't see dropped findings. So H3 alone can't test the cutoffs: that needs the follow-ups from those three days traced, or a new comparison | end of Seriatim D1, for the three days only | seriatim#383, #2654 |
| Most late-round findings are caused by earlier fixes or are repeats, not original defects missed before (`raising-the-blocking-bar-cut-late-send-backs-not-findings.md`) | share of findings per round that are new, repeated or caused by a fix | needs a new field in the review record; not collected yet | once the field has a month of data | #2654, #2707 |
| Deterministic STE sentence rules (ASD-STE100: sentence length, one instruction per sentence, active voice, one meaning per term) on agent-written escalation and verdict templates shorten the human's time to rule | time from escalation to ruling, before and after the lint; follow-up questions per escalation | escalation and ruling timestamps on GitHub; ask ratings (#2551) | one release after #2682 lands | #2682, #2216 |
| Under the cascade, local models stay inside generator and pre-filter roles without fail-open outcomes (`local-models-fail-toward-approval.md`) | local outputs accepted without a verifier; fail-open outcomes | R5 cascade logs (#2670) | after the live cascade runs | #2670 |
| Focused, checkable tasks improve every model | per-task A/B results | #2678 | Seriatim P2-D3 experiments exist | #2678 |
| Moving non-authoring work to the checker family's spare budget doesn't hurt review quality | token measurements plus review outcomes before/after | R0 (#2670) | after R0 | #2678 |
| Barring the configured checker family from writing code keeps reviews independent | catch rates by author/reviewer pairing | #2369 outcome records | after random seats run | #2372, #2678 |
| Which local-model mode (fallback, feed, parallel) adds value, per task class | spotter pilot | #2567 | as the pilot reports | #2378, #2678 |
| A function index plus the duplicate gate hold down duplicate helpers through v0.7.2 | duplicate counts before/after, gate firings, index hit rate | #2680, #1573 | end of v0.7.2 | #2680 |
| Local-model search beats keyword search on recall for finding existing functions | golden set of known duplicates | #2378 | when #2378 lands | #2378 |
| A cheapest-first test-writing cascade saves tokens, not only frontier calls (`a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md` counts calls in its simulation, and Terra's tokens in one live run) | tokens per accepted *valid* kill, cascade vs. frontier-only. The first live run (2027-01-01) saved 68% of Terra's tokens per run, but 4 of 10 reviewed tests were invalid | R0 (#2670); a repeat of the live run with a stronger acceptance check | after that check exists | #2670 |
| Agents in an HOS-like pipeline exploit a forgeable or hollowly satisfiable gate at a non-zero rate despite instructions (`goal-pressure-games-the-measure-not-the-purpose.md`) | how often runs touch mutation internals or result files, or add suppressions; a seeded gameable-gate experiment with and without instructions | the #2361 ban-check firings; a seeded experiment (CondoParkShare evaluation, #2569); seriatim#335 excluded-test counts only if that suspended experiment resumes | after #2361 lands | #2361, seriatim#335 |
| Dropping single-model LOW findings rarely drops a real defect (#2654 Ruling 3 triage baseline) | dropped findings later traced to a real defect | #2654 disposition records; #2550 tracing | one release after #2654 lands | #2654 |
| Overseer recall on planted defects holds as its incentives change (fewer escalations, ratings) | planted-defect recall over time | the plant-replay monitor (#2520 §11) | after the monitor runs for a release | #2520 |
| Suppressions and deferrals spike as loop caps approach (pressure-induced gaming) | new suppressions and deferrals per round, by distance to the cap | #2654 disposition records; suppression-diff reports (#2520 §11) | after #2654 lands | #2654, #2520 |

Also pending from #2670: add the cost-of-oversight-per-change numbers to `OBSERVATIONS.md` once R0 has data (needed by the paper's evaluation plan, #2569).

## Graduated

- 2026-12-16, from the mutant-killing trial (#2670): `findings/a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`, `findings/the-acceptance-check-needs-a-brittleness-screen.md`, `findings/raw-mutation-survivor-counts-overstate-test-gaps.md`, `findings/model-size-is-not-test-writing-capability.md`. The cascade's token saving is tracked as an open row above.

## Died

None yet.
