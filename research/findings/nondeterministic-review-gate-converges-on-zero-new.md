# A non-deterministic reviewer cannot be a binary gate — it converges on zero-NEW, never zero

**Role:** oversight-mechanism — defining "pass" for a non-deterministic gate

## The finding

When the validator in a release gate is a large language model, "the gate passed" cannot mean "the reviewer found nothing." Run an LLM reviewer over the same ~20 governance files repeatedly and it returns a *different* set of findings each pass — and on a rich enough corpus it will essentially always surface at least one real, non-trivial issue. Cutting the first `v0.1.0` release made this concrete: the self-review found a genuine governance finding on **every pass** (a self-reported tier floor, a dropped human-review section, a frontmatter/instruction tool mismatch, …) — all real, none a regression, a new one each time. A gate defined as "block until zero findings" would **never** let a release through.

## Why it matters for scalable oversight

The whole appeal of an automated review gate is a clean pass/fail signal a human can trust without re-reading everything. But a non-deterministic reviewer doesn't produce a stable signal — so the gate's *definition of pass* has to change, or the gate is unusable (it either never passes, or you disable it, which is worse). The only coherent bar is:

> **Pass = zero NEW findings** — every finding the reviewer surfaces is one already *dispositioned* (fixed, or filed as a tracked issue). Convergence is on "nothing un-accounted-for," not "nothing found."

This makes "passed the gate" mean something honest and stable: *not* "the reviewer is satisfied there are no issues" (it never will be), but "**no issue exists that a human hasn't already decided what to do about.**" That is exactly the property a human overseer needs — the queue of un-triaged risk is empty — and it is achievable, whereas zero-findings is not.

## The mechanism (and its cost)

- A **dedup ledger**: fingerprint each finding by `(files, finding-class)`; the verdict keys on findings *not* in the ledger. Disposition a finding (fix it, or file an issue and record `filed:#N`) and it stops gating. Convergence = a pass with zero un-ledgered findings.
- A **hard pass cap with human escalation**: because the reviewer is non-deterministic, "keep re-running until zero-new" must be bounded — at the cap, a human decides, automation never loops forever (the ratchet).
- **Cost honesty:** convergence is real work — each pass surfaces items to fix-or-file. On the first release this exposed a backlog of pre-existing, non-regression governance items. The right move was to **disposition them (fix the mechanical ones, file the design ones) and ship the beta with the queue tracked**, not to grind to a mythical zero or to disable the gate. "Zero-new, everything-tracked" *is* the passing state.

## The trap it avoids

Two failure modes sit on either side:
- **Gate-never-passes** → the team disables the gate (or `--skip-validation`s every release), and now there's no gate at all — the worst outcome, dressed as rigor.
- **Gate-passes-on-noise** → if you dedup too aggressively or treat findings as noise, a real new issue gets silently absorbed. The direction guard: a finding may be marked "seen" only after it's *dispositioned* (fixed/filed), never merely because it resembles a prior one.

Between them, "zero-new-tracked" is the narrow, honest target: the reviewer keeps surfacing things, and the gate passes exactly when none of them is a surprise.

## Update, 2026-12-06: two runs of one vendor disagreed on the same head

**What happened.** On #2558 (#2429 S1, head `066692045`), the worker's pre-PR second review ran codex over the full range and approved it with no findings. The overseer's own second review then ran codex on the same head and returned a high CWE-427 finding. A planted `msvcrt.py` would load, because `subprocess` tries that import on Linux and the repo root was on `sys.path`. The finding was real, and the PR was bounced and re-entered as #2559.

**What it suggests.** One clean run doesn't guarantee that another run of the same vendor will also pass. That may be a per-PR analogue of the release-gate observation above. Here, though, the two runs differed in role, prompt and context as well as in sampling, and none of those were controlled.

**An informal analogy, not a measurement.** People using coding agents commonly run a task several times and keep the best output. Repeated review is only a loose analogue. The union of several runs yields at least as many findings as any one run, but it also accumulates false positives and validation cost. Whether extra runs pay for themselves is an empirical question.

**The response, planned for v0.7.2** (#2357 amendment, 2026-12-06):
- Extra review runs are configured: `SECOND_REVIEW_EXTRA_RUNS_MIN_TIER` (default `HIGH`) and `SECOND_REVIEW_MAX_RUNS` (default 3 per vendor). The defaults are a starting guess.
- Sampling stops on diminishing returns. Run 2 always happens at or above the tier, and run 3 only if run 2 adds a new validated blocker or high finding beyond run 1. This is a stopping rule for repeated sampling of one unchanged head. It is not this finding's zero-new pass criterion, which counts findings as seen only once they are fixed or filed.
- #2369's outcome records log the run number, so each extra run's yield can be measured and the defaults tuned.

**Evidence strength:** one confounded incident. It shows that two runs can disagree, not how often.

## Update, 2026-12-29: the per-PR version

The same non-convergence was measured across review rounds of single PRs, where the material changes between rounds. See `raising-the-blocking-bar-cut-late-send-backs-not-findings.md`: the send-back rate was flat over five rounds. After a rule raised the blocking bar at round 6, late send-backs fell from 24 of 28 reviews to 1 of 33, while findings per review did not fall.

## Provenance

Observed 2026-06-13 cutting `v0.1.0`: the self-review returned a real, distinct governance finding on every pass; the release was cut on "zero-new, all-tracked" (findings fixed or filed as #94/#95 and the post-deployment governance queue) rather than zero-findings. Mechanism delivered earlier for self-review (`validate_self.sh` ledger) and framework-external review (`validate_agents.sh` ledger, issue #78). Related: `ratchet-principle.md` (the cap + human escalation), `self-classification-cannot-gate-the-human-boundary.md` (disposition-not-resemblance as the dedup rule).
