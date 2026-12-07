# Finding: When the Human Oversees Summaries, the Summary Is the Oversight Surface, and It Needs Its Own Review

**Role:** oversight-mechanism. As AI review scales, the human approver stops reading code and reads summaries instead: the overseer's review body, a proxy's "Ready" comment, a PR's "Human Review Required" list. The human's decision is then only as good as the summary. An error in it is an oversight failure even when every code review below it was right. Yet the pipeline reviews code from several angles and reviews summaries from none. The proposed response is a summary-critique stage with four steps:
- deterministic fidelity checks;
- a local-model "naive reader" comprehension test, judged by code;
- a cross-vendor critique;
- a frontier-model adversarial final pass.

Status: a design proposal plus a pilot and local-model benchmark in progress. **Untested.**

**First raised:** 2026-12-06, by the human (ScottThurlow): "With the approach we are taking, human is operating at a more conceptual level than reviewing code most of the time. This means the summaries are critical. Should we consider adding multi model critique of the summaries? Opportunity for local models to participate meaningfully in that panel?" He chose to file it as a v0.7.2 design input, pilot it now, add a frontier adversarial final step, and benchmark the local models (gpt-oss and the larger coding models). Issue #2567, a sub-issue of #1643; kickoff note on #2520.

---

## The problem

HOS deliberately moves the human up a level. Agents write, review and test code. The overseer decides what may merge up to a ceiling, and the human approves only what is above it or touches a protected surface. In practice the human approves from GitHub, often on a phone, from a few paragraphs of text. Those paragraphs carry the whole decision:
- what is asked;
- which head;
- what risk is being accepted;
- what was not verified.

This shifts where oversight can fail. Each layer below the summary has its own reviewers. The summary itself, the one artifact the human actually reads, has none. Its failures are also silent: a summary that omits a residual looks exactly like a summary of a change that has none.

**Instances in this system:**
- **A buried signal (#1710).** The right signal was present but buried mid-text, and was missed (`buried-disclosure-fails-like-no-disclosure.md`).
- **A disclosure that didn't change the outcome (#2323).** The PR body disclosed that the required reviewers had not run. The overseer's summary still recommended approval. The human caught it only by reading the worker's own sign-off register.
- **An LLM summary hiding a scanner failure.** An LLM synthesis layer turned a deterministic scanner failure into a plausible "this is fine" (`llm-reviewer-can-mask-deterministic-scanner-failures.md`).
- **Richer explanations raising reliance.** Richer AI explanations may raise human over-reliance rather than lower it (`richer-ai-explanations-may-increase-overreliance-not-reduce-it.md`). A fluent summary is persuasive whether or not it is faithful.

## Four failure kinds

1. **Fidelity:**
   - a wrong head SHA;
   - a check state that differs from the API;
   - a claim that no source supports.
2. **Omission:**
   - a residual, an unrun step, or a reviewer's dissent that the sources hold and the summary drops.
3. **Overclaiming:**
   - "verified" where the source says the worker reported it (`gate-on-computed-signal-not-self-reported-verdict.md`);
   - "no findings" where findings were ledgered or suppressed.
4. **Salience:**
   - the decision and the accepted risk are present but not where a skimming reader will see them.

## The proposed stage

1. **Fidelity, by code.** Check every factual claim that has a structured source of truth: the head SHA, check states, open threads, the residuals ledger, and the provenance of every "verified". This is cheap, deterministic, and never a model's call (`llms-belong-inside-deterministic-orchestration.md`).
2. **A naive reader, played by a local model.** The model sees only the summary and answers fixed questions:
   - What am I asked to do?
   - Which head?
   - What risk am I accepting?
   - What was not verified?
   - What happens if I do nothing?

   Code compares its answers with the structured truth. A wrong answer means "a skim can mislead", and the summary is revised. The model never gives a verdict. This gives local models a role they can play: earlier evidence rules them out as judges (`local-models-fail-toward-approval.md`), but a comprehension test turns their output into an input that code checks. A weaker reader may even be the better instrument, because the summary has to survive a skim.
3. **Cross-vendor critique.** codex or agy see the summary and its sources, framed as failures: "assume this summary misleads the approver: how?"
4. **A frontier adversarial final pass,** from a different model family than the summary's author. It asks what a motivated reader would still get wrong, and what a wrong approval built on this summary would look like.

Every finding is a claim to verify. No stage may suppress a finding. An unfixable finding becomes a line at the top of the summary.

## How it will be tested

**A local-model benchmark** (pilot, 2026-12-06):
- **The corpus:** real summaries from this repo with hand-written truth, plus copies each carrying one planted defect from the four kinds above.
- **The models:** every local coding model of 24B or more and gpt-oss:120b, with codex as the commercial reference.
- **The measures:**
  - per-question accuracy on clean summaries (false alarms);
  - detection of planted defects;
  - did-not-finish;
  - wall time;
  - error direction.

  Error direction is reported separately, because local models' errors have flipped with prompt framing.

The results will be added to this finding. Adoption in the v0.7.2 overseer depends on them.

## Implications for research

1. **Raising the human's level of abstraction moves the oversight surface rather than removing it.** Studies of scalable oversight should treat the human-facing summary as a first-class artifact. Measure whether it is faithful, complete and correctly ordered, not only whether the code beneath it was reviewed.
2. **Summary errors are a distinct, silent failure class.** An omission is indistinguishable from absence. The defence is a check against structured sources, not reader vigilance.
3. **Comprehension testing gives weaker models a sound role.** "Would a reader get the decision right from this text?" is checkable by code, unlike "is this code safe?". This extends the proposer-not-judge pattern from test generation to communication.
4. **Human attention is the scarcest resource** (#2216, C1). A summary review stage is a cost paid by machines to protect the one resource the system cannot scale.

**Evidence strength:** design reasoning plus four documented instances (#1710, #2323, the masked scanner failure, the over-reliance literature). The benchmark is the first measurement.

## Related findings

- `buried-disclosure-fails-like-no-disclosure.md`: the position effect for human readers
- `llm-reviewer-can-mask-deterministic-scanner-failures.md`: a synthesis layer hides a failure
- `richer-ai-explanations-may-increase-overreliance-not-reduce-it.md`: fluency raises reliance
- `gate-on-computed-signal-not-self-reported-verdict.md`: self-reported "verified" is not verified
- `local-models-fail-toward-approval.md`: why local models are readers, not judges
- `llms-belong-inside-deterministic-orchestration.md`: code decides, models generate
- `the-ratchet-counts-human-attention-as-free.md`: human attention as a cost
- `instruction-architecture-split.md`: the same day's design pass for the agents that write these summaries
