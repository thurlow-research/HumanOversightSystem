# Finding: A Deterministic Verifier Guards a Cheapest-First Cascade Against False Kills, Not Against Invalid Tests

**Role:** oversight-mechanism. When code decides whether a model's output is acceptable, the cheap models can go first and the expensive model only gets the work they failed. The verifier makes this safe against **false kills of the original**: a test that fails or flakes on the original code is never accepted, whichever tier wrote it. It does **not** make the cascade safe against invalid or brittle tests. A cheap tier's invalid test that passes the verifier is accepted, and the mutant never reaches the strong tier. Guarding against those needs the brittleness screen plus a type check (`the-acceptance-check-needs-a-brittleness-screen.md`). In the mutant-killing trial, a local → cloud → Sonnet cascade accepted as many kills as Sonnet alone, plus one, with about one seventh of the Claude calls.

**Evidence strength:** one trial, one repository, 30 mutants, one round. The cascade was **simulated** from recorded attempts, and it counts calls, not tokens. The chain chosen on 2026-12-30 was later run live once, on 40 functions of another repository, with tokens counted (see the update of 2027-01-01).

**First observed:** 2026-12-16, mutant-killing trial round 2 (human-proxy research for #2670). Follow-ups filed from it: seriatim#324 and seriatim#325.

---

## The trial

- **Task:** write a pytest test that kills one surviving mutant of Seriatim's node package. 30 behavioural survivors, 8 models, one call at a time, up to 3 attempts per mutant with the previous error fed back.
- **Verdict, by code only:** a test kills a mutant only if it passes 3 times on the original code, fails on the mutant, and a deterministic brittleness screen is clean. No model judges anything.
- **Cascade simulation:** for each mutant, take the first tier whose recorded attempts produced a kill; count the Claude (Haiku and Sonnet) calls spent on the way.

## Results

| Cascade | Kills | Claude calls | Claude calls per kill |
|---|---|---|---|
| Sonnet alone | 27 | 44 | 1.63 |
| Haiku alone | 19 | 62 | 3.26 |
| gpt-oss:20b → Sonnet | 27 | 26 | 0.96 |
| gpt-oss:20b → Haiku → Sonnet | 27 | 54 | 2.00 |
| qwen4 → Haiku → Sonnet | 27 | 63 | 2.33 |
| **gpt-oss:20b → Hydrogen → Sonnet** | **28** | **6** | **0.21** |
| gpt-oss:20b → Hydrogen → Haiku → Sonnet | 28 | 12 | 0.43 |

1. **The cheapest-first cascade matched Sonnet's accepted-kill count at a fraction of the Claude calls.** It had 28 kills accepted by the verifier, against Sonnet alone's 27, with 6 Claude calls against 44. Two of the 30 mutants were later proved equivalent (see `raw-mutation-survivor-counts-overstate-test-gaps.md`), so the cascade accepted one kill for each of the 28 non-equivalent mutants. At least one of those kills is known invalid: the hand check found that Hydrogen's `num_ctx.shared_name_6` kill passes an input outside the type contract, and that is the kill this cascade accepts for that mutant. Valid coverage is therefore at most 27 of 28. All 6 Claude calls went to Sonnet on the two equivalent mutants, which no tier can kill; Sonnet added no kills. The one-kill difference from Sonnet alone is a single observation in a single round, and this finding rests nothing on it.
2. **A tier that adds no kills is worth keeping only if it saves more than it costs.** The Haiku tier did not: inserting Haiku before Sonnet added Claude calls and no kills in every cascade measured.
3. **What the verifier guarantees, and what it does not.** A weak tier's output that fails or flakes on the original, or does not fail on the mutant, is rejected and escalated; it is never accepted on the model's word. For that class of bad output, the worst a cheap tier can do is waste its own call. A test that passes the verifier but is invalid (an input outside the type contract) or brittle is a different case: it is accepted, the mutant stops at the cheap tier, and the strong tier never sees it. The cascade is therefore only as safe as the acceptance check, which needs the brittleness screen plus a type check. Lowering the tier of a *judgment* step has no floor at all, which is why the same pattern does not apply to review verdicts (`local-models-fail-toward-approval.md`).

## Update 2026-12-30: the chosen pattern, and what the data says about it

ScottThurlow chose the production pattern for killing mutants on 2026-12-30: **gpt-oss:20b → gpt-oss:120b → Terra** (`gpt-6.1-terra`, through Codex). It was meant to replace the earlier default of local → Hydrogen → Sonnet for this task. It was chosen but is **not adopted**: its first live run failed the pass mark for invalid tests (see the update of 2027-01-01). Terra joined the trial on 2026-12-17, after the table above was made.

The same simulation, over the 28 killable mutants (the two equivalent ones are left out, so these call counts are lower than those in the table above):

| Cascade | Accepted kills | gpt-oss:20b calls | gpt-oss:120b calls | Hydrogen calls | Terra calls |
|---|---|---|---|---|---|
| Terra alone | 28 | – | – | – | 32 |
| gpt-oss:20b → Terra | 28 | 67 | – | – | 16 |
| **gpt-oss:20b → gpt-oss:120b → Terra** | **28** | 67 | 40 | – | **10** |
| gpt-oss:20b → Hydrogen → Terra | 28 | 67 | – | 17 | 0 |
| gpt-oss:20b → gpt-oss:120b, no Terra | 19 | 67 | 40 | – | – |

1. **The local tiers save frontier calls; they add no kills.** Terra alone was accepted on all 28. The two local tiers took 19 of them (14, then 5), which cut Terra's calls from 32 to 10.
2. **The second local tier has a smaller return than the first.** gpt-oss:20b saved 16 Terra calls for 67 local ones. gpt-oss:120b saved 6 more for 40. Whether that is worth it depends on local compute being cheap or idle, not on coverage.
3. **The local tiers can overlap in time.** Each mutant is independent, so gpt-oss:120b on one machine can take each mutant that gpt-oss:20b has failed while gpt-oss:20b, on another, starts the next. In the replay, this changes neither kills nor calls, because the recorded attempts are fixed. A live run may differ: it passes the last attempt and its error to the next tier (Implication 1), which the replay did not do. The overlap should shorten the run, but the time saved has not been measured.
4. **The hardest mutants all reach the last tier, and that is where the accepted kills are weakest.** Reading Terra's flagged answers found that its `num_ctx.shared_name_6` kill is invalid (input outside the type contract). Its `state._move_windows_3` and `capacity.get_9` kills are contrived. All three are among the 9 that the local tiers leave for Terra. Valid coverage is therefore at most 27 of 28, and at most 25 if those two contrived tests are also refused.
5. **Terra also "killed" a mutant that cannot be killed, and the checks accepted it.** `capture._apps_6` is one of the two equivalent mutants left out of the table. Terra's test replaced a constant of the module under test (`BLANKS`), so it tested changed code. The verifier and the brittleness screen both passed it. A live run does not know which mutants are equivalent, so it would count this test as a kill. Over all 30 mutants, the chosen chain has 29 tests accepted with 16 Terra calls, and Terra alone has 29 with 38. At most 27 of the 29 are valid. This invalid test came from the tier with the most accepted kills, so a stronger model does not replace the acceptance check. The check needs a rule against rebinding the module's constants (#2670).
6. **A Hydrogen middle tier had the same accepted kills.** gpt-oss:20b → Hydrogen → Terra had 28 accepted with 17 Hydrogen calls and no Terra calls. Its valid coverage is also at most 27, because Hydrogen's `num_ctx.shared_name_6` kill is invalid too. Compared with it, the chosen chain makes fewer cloud calls (10 against 17) and 40 more local ones. Hydrogen's score is also an upper bound (see Limits). The recorded decision (#2670, 2026-12-30) does not say why gpt-oss:120b was preferred to Hydrogen, and the accepted-kill counts do not separate the two.

**What this does not show.** In this trial, the chain is simulated from recorded attempts (the live run is in the next section). A follow-up experiment (seriatim#335) was built to run it on a larger sample. It was suspended before it made any model call, so it adds no evidence. The pattern was chosen on this one trial, and the trial cannot say which frontier model is best: Terra and Sonnet differ by one kill.

## Update 2027-01-01: the first live run, and why the pattern isn't adopted yet

The chosen chain was run live on 40 functions of another repository (273 mutants), against two identical runs of Terra alone. The pass marks were set before the run.

| Run | Accepted kills | Terra calls | Terra tokens (input + output) | Invalid tests in the blind review |
|---|---|---|---|---|
| gpt-oss:20b → gpt-oss:120b → Terra | 260 (95%) | 23 | 372,469 | 4 of 10 |
| Terra alone, first run | 245 (90%) | 74 | 1,161,239 | 6 of 10 |
| Terra alone, second run | 244 (89%) | 74 | 1,159,563 | 2 of 10 |

1. **The saving holds live, and in tokens.** The chain used 68% fewer Terra tokens than the average of the two Terra runs. The local models made 230 of its 260 accepted kills.
2. **The accepted kills are not all good tests.** A blind review of 10 accepted tests per run found 4, 6 and 2 invalid ones. The mark was at most 10% for the chain, so it failed, and by the rule set beforehand the local models are not adopted.
3. **The problem is not specific to the local models.** The two Terra runs average the same 40%. The samples are small, and the two identical Terra runs differ by 4 in 10, so this can't rank the runs.
4. **What limits the cascade is the acceptance check,** as point 5 of the previous section says. A higher kill count doesn't show better tests: a model that must kill a mutant can write a test that nobody would want. The next step is a stronger check, and letting a model answer that a mutant isn't worth a test. Neither has been tried.

## Limits

- The simulation covers one repository, one module family, 30 mutants and one round. The live run covers 273 mutants in one other repository: one run of the chain and two of Terra alone. One round gives no measure of run-to-run variance, so small differences in kill counts are unmeasured rather than known to be noise; read the counts as observed, not as rankings.
- Simulated from recorded attempts, except for the one live run of 2027-01-01. The older cascades have not been run live.
- The simulation counts calls, not tokens. The live run counted Terra's tokens, for the chosen chain and for Terra alone. The token saving of the older cascades is still not confirmed (R0 on #2670). Local and Hydrogen costs are ignored in both.
- Sonnet and Haiku had no repository access (their scores are floors). Hydrogen's file confinement was by instruction only (its score is an upper bound).
- The verifier is only as good as its acceptance check, and the hand check showed the screen misses some weak tests (`the-acceptance-check-needs-a-brittleness-screen.md`). The cascade inherits that gap: one invalid Hydrogen kill from the hand-check sample is among the 28 accepted kills of the older gpt-oss:20b → Hydrogen → Sonnet cascade, so its valid coverage is at most 27 of 28.

## Implications for HOS

1. **Route by verifiability, not by importance alone.** Where a deterministic verifier exists (tests, gates, a parser), try the cheapest tier first and escalate only on a verified failure, passing the last attempt and its error up. The v0.7.2 default cascade was ruled as local → Hydrogen → Sonnet on 2026-12-16 (#2670 R5); for killing mutants, gpt-oss:20b → gpt-oss:120b → Terra was chosen to replace it on 2026-12-30, but is not adopted, because its live run on 2027-01-01 failed the pass mark for invalid tests. Which cascade to use for this task is open until the acceptance check is stronger. Model-per-task routing is #2678.
2. **No cascade without a verifier.** Verdicts and findings stay on the strong tier; a cheap tier never produces one.
3. **Measure each tier's marginal kills.** A tier earns its place only if it adds results the next tier would not get more cheaply.

## Related findings

- `llms-belong-inside-deterministic-orchestration.md`: the general principle; this is its cost case
- `local-models-fail-toward-approval.md`: proposer, never judge
- `cost-gating-autonomous-oversight-loops.md`: gate the expensive call behind a cheap deterministic one
- `the-acceptance-check-needs-a-brittleness-screen.md`: the limit of the verifier this relies on
- `model-size-is-not-test-writing-capability.md`: the per-model results behind the tiers
