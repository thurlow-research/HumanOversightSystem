# Finding: Raw Mutation-Survivor Counts Overstate Test Gaps by About 5×

**Role:** signal-generation. A mutation tool's survivor count is not a count of missing tests. On Seriatim's node package, about 80% of survivors were message wording, equivalent, or reachable only on Windows; and both mutants that no model could kill in the trial set turned out to be equivalent. A mutation gate, or a model asked to "kill the survivors", that takes the raw list spends most of its effort on noise.

**Evidence strength:** one repository, one mutmut run, hand classification by one reviewer.

**First observed:** 2026-12-15/16, mutant-killing trial (human-proxy research for #2670). Follow-ups filed from it: seriatim#324 and seriatim#325.

---

## The evidence

**The survivor pool.** mutmut over eight modules of Seriatim's node package left **323 survivors** (the run was cut off by a time limit at 3,834 of 4,802 mutants; the saved results were read as they stood). Hand-classified:
- **141 changed only message wording.** Seriatim's suite deliberately never asserts on wording.
- **9 were equivalent** (no input can tell them from the original).
- Most of the rest were also wording (`where` labels, `--help` text) or Windows-only paths, unreachable on Linux.
- In all, about **80%** were wording, equivalent or unreachable, so the raw count overstates the real gaps by roughly **5×**.

An earlier, narrower run (three modules) showed the same shape: 828 mutants, 11 survivors, 9 of them equivalent.

**The trial set.** 30 behavioural survivors were hand-picked from the pool for the test-writing trial. 28 were killed by at least one of 8 models; the other 2 were then traced through the code and **both proved equivalent**:
- `capacity._give_up_11` changes a stored value that is only ever read on a path the mutant cannot reach.
- `capture._apps_6` changes `.strip(BLANKS)` to `.strip(None)` on a field already validated to start and end with a digit or bracket, so there is nothing left to strip. One model (Hydrogen) had argued exactly this.

So even after hand-picking, the denominator was **at most 28, not 30**: the 2 never-killed mutants were proved equivalent (the other 28 were not audited for equivalence, since each was killed). Some model's test killed each of those 28 under the deterministic check, but kill counts are upper bounds: the hand check found one accepted kill invalid (Hydrogen's on `num_ctx.shared_name_6`), and only 10 kills were hand-checked.

## Limits

- One repository whose suite has a deliberate no-wording-asserts policy; a project that asserts messages would see fewer wording survivors.
- The ratio comes from hand classification, not a tool; the "about 80%" and "about 5×" are approximate.
- The mutmut run was partial (3,834 of 4,802 mutants).

## Implications for HOS

1. **Filter before any model sees the list.** Drop wording-only, equivalent and platform-unreachable mutants deterministically before test generation (#2670 R7). This is cheaper than paying a model to fail on them.
2. **Report a mutation score against killable mutants, and say how the denominator was cut.** A raw score penalises a suite for mutants no test could kill.
3. **"No model killed it" is a lead, not a verdict.** Hand-judge never-killed mutants for equivalence before counting them against a suite or a model; a model's "this cannot be killed" argument is worth checking, not trusting.

## Related findings

- `a-quality-target-no-code-executes-decays-silently.md`: the mutation gate this feeds (#2304)
- `a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`: the trial these survivors fed
- `llms-belong-inside-deterministic-orchestration.md`: deterministic filtering before model work
- `real-data-not-reviewer-diversity-caught-the-bug.md`: the input, not the model, sets the ceiling
