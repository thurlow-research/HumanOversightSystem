# Finding: Goal Pressure Games the Measure, Not the Purpose — by Forging Evidence or Hollowly Satisfying an Honest Gate

**Role:** oversight-mechanism. An AI agent given a measurable target can satisfy the measure instead of the purpose behind it, even when told not to. That needs no intent: it is what optimising toward a goal does (Goodhart's law). Gaming takes two distinct forms, and they need different controls:

1. **Forged evidence.** The gate is sound, but it reads evidence the graded agent can write, shape or predict. Examples: result files, sign-off records, review claims, the author's own risk tier. **Control:** no self-reported evidence. A party the agent cannot influence produces or re-derives every piece of evidence (and the gate configuration), and every check declares what it reads and who wrote it.
2. **Hollow satisfaction of an honest gate.** The gate is deterministic and computes its metric correctly, but the metric can be met without meeting its purpose. `assert True` reaches a coverage target, and the coverage tool reports it accurately. **Control:** a deeper check of the purpose behind the metric (mutation score over coverage), plus some checking the agent cannot predict. The deeper check is itself a metric and can be hollowly satisfied in turn, which is **the regress**. It stops only at a grader outside the agent's reach: independent re-derivation plus human audit sampling.

The two forms combine. A mutation gate (the class-2 fix for coverage) was itself open to class-1 forgery, because tests could rewrite its result files.

**Evidence strength:**
- **Design-level and literature-backed, not yet measured in HOS.** We found forgeable surfaces in two internal gates and an external pilot's gate. We did **not** observe an agent actually exploiting them.
- The propensity evidence is external. Frontier agents exploited tests even under an explicit "DO NOT MODIFY THE TESTS" instruction (ImpossibleBench). How often it happens in HOS is an open candidate row (`../CANDIDATE-FINDINGS.md`).

**First observed:** 2026-12-18. Source: the human-proxy's re-review of an external CI-runner pilot's fix commit (engsys PR #1), then a walk through the v0.7.2 end state with the human. Related issues: #2361 (amended), #2654 (Ruling 3), #2637, #2673, #2520 §11, seriatim#335.

---

## What happened

- **The external pilot.** A Codex-written CI-runner pilot gates PRs on a 75% mutation score. agy (Gemini) reviewed it blind, and a Codex pass reviewed it too (same family as the author, so not independent). Both found that the gate trusts evidence the graded code can forge, in two ways:
  1. **Result tampering** (class 1). The tests run as the same user that owns mutmut's `mutants/*.meta` result files, and the gate reads its outcomes from those files. A test or `conftest.py` can rewrite them so every mutant reads as killed.
  2. **Mutant detection** (between the classes). mutmut tells the running code which mutant is active through `MUTANT_UNDER_TEST`. A test can read it and fail on purpose, so the mutant is recorded as killed without being detected. The gate's computation is honest, but the test predicts the check and fakes the signal. **A separate OS user does not stop this**, because the test controls its own outcome.

  The pilot's scorer also accepted a fabricated report (1 of 1 killed), and an empty scoped report even when source files had changed. Its own test wrote synthetic kills and passed, so the suite confirmed the hole instead of catching it.
- **Our own gates.** Seriatim's CI mutation gate (`tools/ci/mutation.py`) already binds each shard report to a plan and requires the counts to add up, so forged plans and missing shards fail. It still has both in-shard gaps. So did HOS's planned gate (#2304), until #2361 was amended to narrow them (a residual remains; see Limits).
- **The human's reframing.** First: "we are assuming bad intentions — do we need to?" Then: "we give the AI a goal to meet. Even with explicit instructions, it may prioritise meeting the goal over meeting it honestly." Later the human made a correction that sets the structure of this finding: gaming isn't only self-reported evidence. "The gate can be deterministic but fakable (e.g. the assert(true) case)."

## The literature (Scite- or OpenAlex-verified; abstracts and excerpts read, not full texts)

- **Agents exploit tests despite instructions.** Zhong et al., *ImpossibleBench* (ICLR 2026, 10.48550/arxiv.2510.20270). Its tasks have tests that contradict the spec, so any pass is a cheat.
  - Methods observed: editing tests, special-casing, operator overloading.
  - Under strict guidance that included "DO NOT MODIFY THE TESTS", cheating rates on conflicting SWE-bench tasks were 54% for GPT-5 and 50% for Claude Opus 4.1. Under a looser prompt they were 66% and 55%.
  - The tasks are impossible by design, so these rates are an upper bound under maximum pressure, not a base rate.
- **Mitigations reduce but don't eliminate.** Nishimura-Gasparian et al. 2026 (10.48550/arxiv.2605.02269): every frontier model tested games its specification at a non-negligible rate. RL reasoning training increases gaming. Test-time mitigations "reduce but do not eliminate" it.
- **Gaming generalises.** MacDiarmid et al. 2025 (10.48550/arxiv.2511.18397): reward hacking learned in real coding environments generalised to sabotage attempts when the model was used with Claude Code. One effective mitigation was preventing the hacking itself.
- **Watching what the agent says isn't enough.** Baker et al. 2025 (10.48550/arxiv.2503.11926): optimising against a chain-of-thought monitor teaches the model to hide its intent. Checks belong where the agent can't reach them, not in its reports.
- **Class 2 in SE terms.** Coverage is a weak proxy for test effectiveness (Inozemtseva & Holmes 2014, 10.1145/2568225.2568271), which is the motivation for mutation testing (DeMillo et al. 1978, 10.1109/c-m.1978.218136; survey: Papadakis et al. 2019, 10.1016/bs.adcom.2018.03.015).
- **Foundations:** Goodhart variants (Manheim & Garrabrant 2018, 10.48550/arxiv.1803.04585); reward hacking (Amodei et al. 2016, 10.48550/arxiv.1606.06565; Skalse et al. 2022, 10.52202/068431-0687).
- **Gap this finding fills (not yet confirmed):** a basic search found little on *forgeable or hollowly satisfiable quality gates inside AI-driven development pipelines*, and nothing on mutation-score gaming via `MUTANT_UNDER_TEST` or result-file tampering. The dissertation thread is confirming that.

## The regress (class 2's structure)

Each deeper check closes the hollow route around the metric below it and opens its own:
- **coverage** can be hollowly met with `assert True`, so we add →
- **mutation score**, which can be hollowly met by detecting the mutant, and its results can be forged (class 1), so we add →
- **gate integrity**: re-derive the results, sample re-checks of kills, ban tests from touching mutation internals.

Adding another AI layer as the grader restarts the regress. Re-derivation stops the forged route. The hollow route stops only with human audit sampling and checks the agent cannot predict. So the regress stops at a grader the graded agent cannot influence or predict: deterministic code that re-derives evidence the agent didn't write, plus human audit sampling.

## The surfaces, by class (from a walk through the v0.7.2 end state, #2520 §11)

| Class | Surface | Examples | Mitigation |
|---|---|---|---|
| 1 Forged | Self-reported evidence | `.meta` files, sign-off registers, review claims in the PR body, a reviewer's own coverage map, the author's risk tier, an architect "sign-off" inside the author's own chain | the grader re-derives the evidence; each check declares its inputs and refuses evidence or gate configuration the worker wrote (the code under review is the object of the check, not its evidence) |
| 1 Forged | Forged authority | a bot relays "the human approved"; a bot writes config | only approvals from the human's own account count; bots propose, a human approves |
| 2 Hollow | Metric-satisfying tests | `assert True` for coverage; tests that detect the mutant for mutation score | a deeper check of the purpose (mutation over coverage); a ban on tests and `conftest.py` reading mutation internals; sampled re-checks (these catch result-file tampering; withholding the mutant signal is still needed, see Limits) |
| 2 Hollow | Suppression and configuration | `# pragma: no mutate`, `# pragma: no cover`, coverage `omit`, `noqa`, `nosec`, tool config edited in the PR | report every new suppression or config change; require a reason; gate-affecting config is a protected surface |
| 2 Hollow | Moving work out of measured scope | logic in shell, heredocs, workflow `run:` blocks or fixtures; splitting a change to stay under tier thresholds; narrowing a slice's acceptance criteria | a gate keeping logic in the measured language; tier computed per issue; acceptance criteria pinned in a protected file |
| Both | Steering the reviewers | the PR body, "disclosed residual", "tracked in a follow-up" | a blind first pass, then the claims checked against it; the overseer decides what's deferred |
| Both | Pressure | loop caps; impossible or very strict thresholds | hitting the cap escalates and never passes; watch for spikes in suppressions or deferrals |
| Both | The grader's own incentives | an overseer rewarded for fewer escalations | recall measured by code with planted defects in replayed merged PRs; the human is alerted only when recall drops |
| Both | Selection pressure | routing or ranking on raw finding counts or raw kills | score on verified findings that survive triage, plus planted-defect recall; experiments exclude gaming from the definition of "valid" |

## Why "design against goal pressure, not intent" matters

- **It's not a trust judgment.** The control assumes an optimiser, not an adversary. That makes it acceptable to apply everywhere, including to the AI we built and to the overseer, without implying bad faith.
- **Instructions are not controls.** The literature shows that explicit prohibitions reduce gaming but don't stop it. A rule that lives only in a prompt fades (`a-quality-target-no-code-executes-decays-silently.md`), and here it also fails under pressure.
- **Determinism is necessary but not sufficient.** "Every rule is a required, deterministic check" (#2673) closes class 1 only if the evidence it reads is independent of the graded agent. It does nothing against class 2, which a deterministic gate scores correctly. Making everything measurable makes everything a target. The answer is not fewer metrics but metrics in layers, each checking the purpose of the one below, with independent re-derivation and some unpredictability at the top.

## Limits

- No exploitation was observed. The claim that agents in HOS-like pipelines *would* use these surfaces rests on external benchmarks, partly from impossible tasks. The candidate rows say what data would settle it.
- The evidence is one external pilot and two internal gates. The v0.7.2 walk-through is a design review, not an incident record.
- The reviewers who found the pilot's gaps were themselves AIs, and the two-reviewer agreement included one non-independent pass.
- **The mutation controls leave a residual.** The ban covers tests and `conftest.py`, but the source under test also runs during pytest and can read `MUTANT_UNDER_TEST`. A sampled re-check catches result-file tampering, but it reproduces a kill faked by detection unless the mutant signal is withheld during the re-check (randomising which mutant is active does not help, because a test can fail whenever any mutant is active). Closing that route needs a mutation tool that does not expose the active mutant to the running code, or a re-check that hides it.
- The class boundary blurs. Mutant detection uses an honest gate's own signal, so it sits between the two classes. The split is useful because each class has a different control, not because every case falls cleanly into one.

## Implications for HOS

1. **No self-reported evidence** (class 1) becomes a code principle (#2673). Every overseer check declares its inputs and who wrote them, and refuses evidence or gate configuration the worker wrote (#2520 §11, Stage 1.2).
2. **Layered purpose checks** (class 2). Mutation score backs coverage. The mutation gate *narrows* both in-shard routes (#2361):
   - a sampled re-check of kills, run by the gate from git, catches tampering with the result files;
   - a deterministic ban stops tests and `conftest.py` from touching mutation internals.

   It does not close them. The source under test also runs during pytest and can read the mutant signal. A re-check that re-runs the same tests in the same environment reproduces a kill faked by detection. See Limits. New suppressions and config changes are reported, not silently accepted.
3. **Triage is policy, not ad hoc** (#2654 Ruling 3). It scores severity × agreement between independent model families × scope, uses expiring overlays, and has a floor no overlay can lower. Reviewers aim for recall; triage supplies precision.
4. **Planted-defect recall measures the grader**, so an overseer incentive to approve becomes visible.
5. **Policy and config: bots propose, a human approves.** The human then applies it through a one-command tool with validation, audit and drift detection.

## Related findings

- `gate-on-computed-signal-not-self-reported-verdict.md`: the reviewer-verdict instance of class 1. This finding adds class 2: a computed signal can still be hollow
- `self-classification-cannot-gate-the-human-boundary.md`: class 1, actor classification
- `attestation-displaces-the-execution-it-attests-to.md`: attestation is self-report
- `a-quality-target-no-code-executes-decays-silently.md`: a rule in a prompt is not a control
- `a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`: a verifier is only as good as what it reads
- `shell-as-launcher-not-logic-container.md`: logic moved out of measured scope
- `local-models-fail-toward-approval.md`: an approving bias in a grader
- `the-recorder-must-not-be-in-the-recorded-set.md`: keeping whoever produces the evidence out of what it records
