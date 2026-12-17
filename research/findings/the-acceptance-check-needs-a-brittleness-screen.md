# Finding: The Acceptance Check Needs a Brittleness Screen — a Kill Alone Is Not Proof of a Good Test

**Role:** oversight-mechanism. "Passes on the original, fails on the mutant" is necessary for a generated test, not sufficient. A model can satisfy it with a test that asserts on wording, patches private names, feeds inputs the code can never receive, or recomputes the expected value with the code's own formula. A deterministic brittleness screen removes some of these; a hand check showed it misses whole classes. Until the screen covers them, generated-test kill counts are upper bounds.

**Evidence strength:** one trial; a hand-check sample of 10 kills (seeded, round-robin over models). Indicative, not a rate.

**First observed:** 2026-12-16, mutant-killing trial round 2 (human-proxy research for #2670). Follow-ups filed from it: seriatim#324 and seriatim#325.

---

## The trial

30 behavioural surviving mutants of Seriatim's node package, 8 models, up to 3 attempts each. A kill had to pass 3 times on the original, fail on the mutant, and pass a **deterministic brittleness screen**: no `match=` or prose-literal asserts, no patches of private names, no `__new__`, no stubs that raise under a None check. A flagged kill counted as `kill-brittle`, not a kill.

## Results

**The screen earns its keep.** On round 1's answers it flagged all 3 brittle or false kills and none of the 3 sound ones. In round 2 it rejected, for example, 5 of gpt-oss:120b's batch-2 answers for asserting exact messages or patching private names.

**It does not catch everything.** Hand check of 10 kills that the screen had passed:

| Verdict | Count | Example |
|---|---|---|
| sound | 6 | a temp file is created in the output's directory, as the docstring promises |
| weak | 2 | stubs a value and recomputes the expected result with the code's own formula; asserts a private attribute's type, not behaviour |
| contrived but valid | 1 | zeroes `os.O_NOFOLLOW` to switch off the first defence and reach the second |
| invalid | 1 | Hydrogen passed a tuple holding the mutant's sentinel to `shared_name`, a `str`-typed function; no real input can reach that path |

The classes the screen misses:
- **inputs outside the type contract** (the invalid kill; a type check such as mypy on the test would catch it);
- **oracles that recompute the code's own formula** (a rule that expected values be literals would catch most);
- **asserts on private state**;
- **patches to module or platform constants**.

The hand check found 1 invalid and 2 weak kills of 10, plus 1 contrived but valid. Treat the trial's kill counts as upper bounds. A sample of 10 is too small to estimate a rate of invalid or weak kills.

## Limits

- One repository, 30 mutants, one round, and a single hand-check sample of 10 judged by one reviewer.
- The screen was calibrated on round 1's 6 kills only.
- "Weak" and "contrived" are judgments; the invalid case is the only one a deterministic check would settle outright.

## Implications for HOS

1. **The acceptance check is part of the oversight, not plumbing.** Any cheap-tier generator accepted by a verifier (`a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`) is only as safe as that verifier. A kill test plus a brittleness screen is the minimum for the v0.7.2 mutation gate (#2670 R5).
2. **Extend the screen with the missed classes** where code can decide: type-check the test against the code's signatures, and require literal expected values. Leave the rest to a reviewer, and report kill counts as upper bounds until then.
3. **Sample-check the verifier itself.** A periodic hand or second-model read of accepted outputs is how a screen's blind spots get found; this one found four classes in ten samples.

## Related findings

- `a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`: the cascade this check underwrites
- `gate-on-computed-signal-not-self-reported-verdict.md`: compute the verdict; here, compute more of it
- `an-outside-contribution-implements-the-examples-not-the-class.md`: satisfying the letter of a check without its intent
- `a-quality-target-no-code-executes-decays-silently.md`: the mutation target this gate enforces
- `local-models-fail-toward-approval.md`: the spec-grounded filter local suites already needed
