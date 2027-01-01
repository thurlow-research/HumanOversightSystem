# Finding: Model Size Is Not Test-Writing Capability

**Role:** signal (model selection). In a test-writing trial with a deterministic verdict, kills did not track parameter count. The largest local model did no better than one about a sixth of its size, and how a model fails (tests that don't even pass on the original code) mattered more than how big it is. Models for a task should be chosen by measured results on that task.

**Evidence strength:** one trial, one repository, 30 mutants, one round. One round gives no measure of run-to-run variance, so a difference of one or two kills cannot rank two models.

**First observed:** 2026-12-16, mutant-killing trial round 2 (human-proxy research for #2670). Follow-ups filed from it: seriatim#324 and seriatim#325. Extends the size result in `local-models-fail-toward-approval.md` from review verdicts to test generation.

---

## The trial

30 behavioural surviving mutants of Seriatim's node package; each model writes a pytest test per mutant, up to 3 attempts with the previous error fed back. A test kills only if it passes 3 times on the original, fails on the mutant, and passes a brittleness screen. No model judges.

## Results

| Model | Kills (of 30) | 1st try | 2nd | 3rd |
|---|---|---|---|---|
| Sonnet | **27** | 21 | 4 | 2 |
| Hydrogen (Gemini, via agy) | **25** | 23 | 1 | 1 |
| Haiku | 19 | 11 | 6 | 2 |
| gpt-oss:20b | 14 | 6 | 5 | 3 |
| gpt-oss:120b | 13 | 5 | 2 | 6 |
| qwen4:35b-a3b | 12 | 2 | 6 | 4 |
| qwen3.8:27b | 5 | 3 | 2 | 0 |
| qwen3-coder:30b | 3 | 1 | 1 | 1 |

Two of the 30 were later proved equivalent, so the killable denominator is 28 (Sonnet 27/28, Hydrogen 25/28).

1. **Bigger was not better.** gpt-oss:120b killed 13, gpt-oss:20b 14. The 120b model also needed more retries (6 of its 13 kills on the third attempt) and far more memory, which blocks other work on shared hardware.
   **Similar scores did not mean the same kills.** The two models shared only 8. gpt-oss:20b killed 6 that gpt-oss:120b missed, and gpt-oss:120b killed 5 that gpt-oss:20b missed, so together they killed 19 of the 28 killable mutants. The larger model is a poor replacement for the smaller one, but a useful second attempt.
2. **Among local models, a 30B coding model was last.** qwen3-coder:30b killed 3; gpt-oss:20b, the smallest local model by total parameters, was best.
3. **The usual local failure is a test that fails on the original code**, not a test that is too weak: 13 of gpt-oss:20b's 16 misses and 14 of qwen4's 18. In round 1 these were mostly missing imports and wrong signatures or attributes.
4. **First-try quality is its own measure.** Hydrogen got 23 kills on the first attempt, more than Sonnet's 21, though fewer in total.
5. **Retries help some models and not others.** qwen4 got 10 of its 12 kills on attempt 2 or 3; the qwen3 models often returned the identical answer at temperature 0, so their retries were wasted.

## Limits

- One repository, one module family, 30 mutants, one round.
- Sonnet and Haiku had no repository access (their scores are floors); Hydrogen's file confinement was by instruction only (an upper bound).
- Kill counts are upper bounds: a hand check of 10 kills found 1 invalid and 2 weak (`the-acceptance-check-needs-a-brittleness-screen.md`). The sample is too small to give a rate.
- Local models ran at temperature 0, one configuration each.

## Implications for HOS

1. **Pick a model per task by measured results, not by size or tier name.** Do not pin the largest local model by default (#2670 R5); model-per-task routing, with A/B comparison by config, is #2678.
2. **Choose a second tier by what it adds, not by its own score.** gpt-oss:120b scored one kill lower than gpt-oss:20b and still added 5 behind it. The pattern chosen on 2026-12-30 uses both, but it is not adopted (`a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`).
3. **A retry must change something** (sampling or the instruction), or it repeats the same answer.
4. **Measure the failure mode, not just the score.** A model whose tests don't run on the original code needs better context (signatures, imports, fixtures), not a bigger model.

## Related findings

- `local-models-fail-toward-approval.md`: size bought nothing on review verdicts either
- `a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`: how these results become cascade tiers
- `the-acceptance-check-needs-a-brittleness-screen.md`: why the counts are upper bounds
- `raw-mutation-survivor-counts-overstate-test-gaps.md`: the denominator
