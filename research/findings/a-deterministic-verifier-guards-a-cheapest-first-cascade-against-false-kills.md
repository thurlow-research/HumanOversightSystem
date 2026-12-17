# Finding: A Deterministic Verifier Guards a Cheapest-First Cascade Against False Kills, Not Against Invalid Tests

**Role:** oversight-mechanism. When code decides whether a model's output is acceptable, the cheap models can go first and the expensive model only gets the work they failed. The verifier makes this safe against **false kills of the original**: a test that fails or flakes on the original code is never accepted, whichever tier wrote it. It does **not** make the cascade safe against invalid or brittle tests. A cheap tier's invalid test that passes the verifier is accepted, and the mutant never reaches the strong tier. Guarding against those needs the brittleness screen plus a type check (`the-acceptance-check-needs-a-brittleness-screen.md`). In the mutant-killing trial, a local → cloud → Sonnet cascade accepted as many kills as Sonnet alone, plus one, with about one seventh of the Claude calls.

**Evidence strength:** one trial, one repository, 30 mutants, one round. The cascade was **simulated** from recorded attempts, not run live. It counts calls, not tokens.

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
2. **A tier that adds no kills only adds cost.** Inserting Haiku before Sonnet added Claude calls and no kills in every cascade measured.
3. **What the verifier guarantees, and what it does not.** A weak tier's output that fails or flakes on the original, or does not fail on the mutant, is rejected and escalated; it is never accepted on the model's word. For that class of bad output, the worst a cheap tier can do is waste its own call. A test that passes the verifier but is invalid (an input outside the type contract) or brittle is a different case: it is accepted, the mutant stops at the cheap tier, and the strong tier never sees it. The cascade is therefore only as safe as the acceptance check, which needs the brittleness screen plus a type check. Lowering the tier of a *judgment* step has no floor at all, which is why the same pattern does not apply to review verdicts (`local-models-fail-toward-approval.md`).

## Limits

- One repository, one module family, 30 mutants, one round. One round gives no measure of run-to-run variance, so small differences in kill counts are unmeasured rather than known to be noise; read the counts as observed, not as rankings.
- Simulated from recorded attempts; the live cascade waits on Seriatim's coding harness (#2670 comment, 2026-12-16).
- Calls, not tokens. Local and Hydrogen costs are ignored. R0 on #2670 has to confirm the saving in tokens.
- Sonnet and Haiku had no repository access (their scores are floors). Hydrogen's file confinement was by instruction only (its score is an upper bound).
- The verifier is only as good as its acceptance check, and the hand check showed the screen misses some weak tests (`the-acceptance-check-needs-a-brittleness-screen.md`). The cascade inherits that gap: one invalid Hydrogen kill from the hand-check sample is among the cascade's 28 accepted kills, so its valid coverage is at most 27 of 28.

## Implications for HOS

1. **Route by verifiability, not by importance alone.** Where a deterministic verifier exists (tests, gates, a parser), try the cheapest tier first and escalate only on a verified failure, passing the last attempt and its error up. Ruled for v0.7.2 as the default cascade local → Hydrogen → Sonnet (#2670 R5); model-per-task routing is #2678.
2. **No cascade without a verifier.** Verdicts and findings stay on the strong tier; a cheap tier never produces one.
3. **Measure each tier's marginal kills.** A tier earns its place only if it adds results the next tier would not get more cheaply.

## Related findings

- `llms-belong-inside-deterministic-orchestration.md`: the general principle; this is its cost case
- `local-models-fail-toward-approval.md`: proposer, never judge
- `cost-gating-autonomous-oversight-loops.md`: gate the expensive call behind a cheap deterministic one
- `the-acceptance-check-needs-a-brittleness-screen.md`: the limit of the verifier this relies on
- `model-size-is-not-test-writing-capability.md`: the per-model results behind the tiers
