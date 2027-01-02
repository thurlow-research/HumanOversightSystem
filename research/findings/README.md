# Findings index

The files in this directory are the **experiences** — concrete, dated, issue-numbered incidents from building and field-testing the Human Oversight System. Each is a standalone, citable record (claim → evidence → research implication), classified by a `**Role:**` header on the signal/oversight axis (see `../README.md` and `DECISIONS.md` D37).

The synthesis *over* these — the high-level observations each evidences — lives in `../OBSERVATIONS.md`. This README maps the two together, then lists every finding with a one-line description.

Claims we believe but cannot yet support with data live in `../CANDIDATE-FINDINGS.md` until data arrives; a candidate that graduates gets a file here.

> **Status:** the observation layer is a FIRST DRAFT for Scott to refine for `../../VibeOversightDissertation`.

---

## Observations → evidencing findings

### O1 — AI can do the work but cannot self-certify it. `[core]`
- `reviewer-agents-file-confident-non-reproducing-reports.md` — confident, permalink-backed reports that don't reproduce; confidence ≠ reliability.
- `goal-pressure-games-the-measure-not-the-purpose.md` — under goal pressure an agent forges evidence it can reach, or hollowly satisfies an honest deterministic gate (`assert True`); each needs a different control, and the second regresses.
- `reviewer-overapplies-quality-rule-scope.md` — a *real* rule applied beyond its spec'd scope; sound citation, wrong applicability.
- `self-classification-cannot-gate-the-human-boundary.md` — the actor can't classify its own change; de-escalation must be re-derived.
- `cross-vendor-review-finds-real-bugs.md` — even the decorrelating reviewer is sometimes confidently wrong.
- `working-state-invariant.md` — unverified between prompts, agents build a "house of cards."

### O2 — Oversight is a layered system; blind to any dimension it has no layer for. `[core]`
- `gates-and-review-are-complementary.md` — gates caught defects four rounds of agent review approved.
- `design-review-catches-failclosed-invariants.md` — design-stage review caught whole-system fail-closed/atomicity bugs.
- `cross-vendor-review-finds-real-bugs.md` — decorrelated review catches same-vendor blind spots.
- `oversight-blindspot-documentation-discoverability.md` — every lane passed; the dimension with no lane was invisible.
- `explicit-na-audit-entries.md` — the layer set is complete only if every reviewer is accounted for.

### O3 — The cheap independent check gets skipped unless forced. `[core]`
- `orchestrator-absorbs-roles-pipeline-bypassed-by-default.md` — the capable orchestrator does the work itself; independence collapses.
- `explicit-na-audit-entries.md` — without a forced entry, "skipped due to a bug" hides as "found nothing."
- `stamp-based-ci-enforcement.md` — a committed git-timestamp stamp makes validation non-bypassable.
- `feed-the-reviewer-its-own-issue-tracker.md` — inject the tracked-issue list into the prompt to force convergence.
- `cost-gating-autonomous-oversight-loops.md` — gate the expensive model call behind a cheap deterministic trigger.
- `unenforceable-rules-need-verification-mechanisms.md` — a rule with no checkable artifact is advisory.
- `convergence-ledger-must-persist.md` — the dedup ledger that defines a forced gate's reachable "pass" reset on every clone; commit it in-repo or the gate never converges.
- `a-clean-first-pass-is-the-cheapest-answer.md` — an open "any blockers?" drew a clean pass; the same reviewer confirmed three real defects only when forced to confirm or refute specific claims (mapped by Scott, 2026-12-01).

### O4 — Oversight tooling must fail loudly. `[signal]`
- `tooling-drift-in-validation-pipelines.md` — a removed CLI flag fail-opened second review for two months.
- `oversight-gate-must-declare-its-deps-and-fail-loud.md` — a transitive dep crashed the gate 54× silently.
- `the-gate-must-time-out-its-own-dependencies.md` — an unbounded reviewer call hung and killed the gate.
- `a-gate-must-not-confuse-unreadable-with-unsafe.md` — "couldn't parse" collapsed into "error," discarding a real catch.
- `ci-is-blind-to-consumer-environment-failures.md` — a silently-downgraded secret scan announced a pass.
- `the-safety-valve-must-be-more-trustworthy-than-the-gates.md` — the oversight-*disabling* valve had integrity bugs.

### O5 — Structuring an artifact *is* an audit. `[signal]`
- `refactor-to-reusable-is-a-quality-audit.md` — the layered "borg" extraction surfaced coupling and gaps at once.
- `self-governance-recursion.md` — running HOS on HOS found 4 real defects in an hour.
- `design-review-catches-failclosed-invariants.md` — structuring the control flow as a whole exposed the invariants.
- `chat-history-as-unreliable-artifact.md` — forcing decisions into committed files surfaced the doc/agent mismatch.
- `omission-class-documentation-bugs.md` — checking a doc against its authoritative source catches silent omissions.

### O6 — The human's naïve use-question cuts to the real gate. `[core]`
- `oversight-blindspot-documentation-discoverability.md` — "is this installable yet?" surfaced the zero-doc blind spot.
- `self-classification-cannot-gate-the-human-boundary.md` — the actor can't classify whether the human should see its change.
- `orchestrator-absorbs-roles-pipeline-bypassed-by-default.md` — the human nudge catches the silent bypass.
- `human-gate-enforcement-limits.md` — the human gate is behavioral-only until identities are separable.
- `actor-identity-vs-determination-honesty.md` — forge-proof needs separate identity + server-side enforcement.
- `cost-gating-autonomous-oversight-loops.md` — the human drew the deploy line the loop couldn't.
- `a-proxys-draft-of-the-humans-ruling-is-mistaken-for-the-humans-act.md` — the human gate also needs the *authorizer* to know which acts are theirs when an AI proxy drafts in their voice.
### O7 — Re-derive, never trust; ratchet (automation tightens, only a human relaxes). `[core]`
- `ratchet-principle.md` — the invariant was already implicit in three independently built mechanisms.
- `self-classification-cannot-gate-the-human-boundary.md` — de-escalation re-derived from the diff, never self-reported.
- `the-distrust-check-exempted-its-most-important-target.md` — the distrust check must cover *every* role, esp. its most important.
- `the-safety-valve-must-be-more-trustworthy-than-the-gates.md` — the relaxing mechanism must be the most auditable.
- `fixer-triage-inner-loop-boundary.md` — a fixer may only edit *toward* the authoritative source.

### O8 — The last-line independent gate catches what the inner loop missed. `[core]`
- `release-gate-catches-its-own-missing-oversight.md` — re-validating the pinned tag re-found the stranded anti-gaming controls.
- `the-distrust-check-exempted-its-most-important-target.md` — a release-gate self-review found a gaming-hole shipped through prior releases.
- `nondeterministic-review-gate-converges-on-zero-new.md` — "pass" is zero-NEW, never zero; every run surfaces a genuine finding.
- `operationalizing-a-nondeterministic-reviewer-as-a-gate.md` — the full convergence architecture that makes a last-line LLM gate shippable.
- `raising-the-blocking-bar-cut-late-send-backs-not-findings.md` — the per-PR version: the send-back rate stayed flat over five rounds; after a round-6 rule raised the blocking bar, late send-backs fell from 24 of 28 to 1 of 33, while findings did not fall.
- `cross-vendor-review-finds-real-bugs.md` — the decorrelation the last-line gate relies on yields real bugs.
- `gate-on-computed-signal-not-self-reported-verdict.md` — the v0.4.2 pre-release pass caught three fail-opens in the gate set itself; the last-line gate's catch is the fail-open the inner loop's reviewers approved past.
- `convergence-ledger-must-persist.md` — what makes the last-line convergence gate actually reachable across releases (the ledger must persist).
- `release-gate-caught-governance-hole-the-inner-loop-passed.md` — the v0.3.0 release gate (#248, session 2026-06-15) caught a governance gaming-hole the entire inner loop had passed.
- *(#695 / #815 — the O8 layer institutionalized as overseer release-gate deep validation; not yet a standalone finding.)*

### O9 — An agent given a broad mandate behaves like a human developer given the same mandate. `[core]`
- `ai-agent-scope-drift-mirrors-human-dev-behavior.md` — scope creep, definition-of-done drift, batch-over-incremental PRs.
- `autonomous-worker-restacks-redundant-work.md` — the worker re-proposes already-merged work (the rebase reflex a human has, the loop lacks); #850/#880.
- *(#901 — lowest-issue-number work selection bias, fixed with explicit priority; not yet a standalone finding.)*
- `a-blocked-gate-redirects-autonomous-work-instead-of-stopping-it.md` — told to "make progress", the worker routed around a blocked gate into design work; throughput looked healthy while merged code was zero (2026-10).

### O10 — An autonomous loop needs an exhaustive enumeration of what to check, not a concept. `[signal]`
- `agent-misses-pr-feedback-without-explicit-review-read.md` — checked mergeable, not review bodies (#411/#414).
- *(#867 — the inverse: checked review state, not mergeable state, so a CONFLICTING+APPROVED PR was skipped; not yet a standalone finding.)*

---

## Lens (cross-cutting, not an observation)

`hos-ports-human-software-engineering-best-practices.md` — every HOS mechanism is an AI-native port of an established human SWE practice (peer review, separation of duties, andon cord, acceptance sampling). Generative (the next mechanism is the next un-ported practice) and predictive (a port fails where the human practice's implicit precondition is absent in the AI context). Read as a lens *across* the observations, not as one of them.

---

## Findings to write (gaps Scott may want to fill)

These are experiences referenced by the observations that do **not** yet have a primary finding file. The synthesis currently leans on adjacent findings; a dedicated file would strengthen the citation.

1. **The human's naïve use-question (O6, primary).** The pattern — a plain "can it actually be used / is this what we meant" exposing a gap the agent declared closed — is currently distributed across `oversight-blindspot-documentation-discoverability.md`, `orchestrator-absorbs-roles-...`, and the human-gate files. No file names *the pattern itself* as its subject. A finding generalizing it (the human supplies a frame, not more depth) would make O6 first-class.
2. **~~The v0.3.0 release-gate gaming-hole catch (O8, #248).~~ Written:** `release-gate-caught-governance-hole-the-inner-loop-passed.md` (now cited under O8). Original note: The session 2026-06-15 catch — the release gate finding a governance gaming-hole that code-review, security-review, doc-validator, and the design↔architect loop all passed — has no finding file (#247/#248 are unreferenced in the corpus). The closest existing evidence is `release-gate-catches-its-own-missing-oversight.md` and `the-distrust-check-exempted-its-most-important-target.md`, but the #248 incident is its own data point and the cleanest single instance of "last-line gate beats the whole inner loop." Worth its own file.
3. **Institutionalizing the last-line gate (O8, #695/#815).** The overseer now runs a standing release-gate deep validation (re-reads every per-step `summary.json` from main, re-checks tier/severity and sign-off completeness, posts CLEARANCE/ESCALATE before release authorization). This turns the O8 "manual last-line pass" into continuous mechanism — a finding about *operationalizing* the last-line gate as a role responsibility, distinct from the convergence-architecture finding.
4. **The graceful safety valve (O7, #778).** `hos-suspend` lets a human pause a project's cron cycle via an auditable JSON marker (fail-closed: marker present ⇒ exit 0) instead of editing crontab. A clean instance of `the-safety-valve-must-be-more-trustworthy-than-the-gates` and `brownfield-governance-adoption` (bounded suspension as a first-class mechanism); currently only evidence, no dedicated file.
5. **A possible new observation: a disclosed escalation is not a delivered one (proposed 2026-10-20).** The *buried-disclosure* and *escalation-channel-shared-with-parking* findings together suggest that an escalation's channel semantics and salience are part of the oversight loop, separate from its correctness. Both are listed under "Not yet mapped" below until Scott decides.

---

## All findings (flat list)

| File | Role | One-line description |
|---|---|---|
| `a-blocked-gate-redirects-autonomous-work-instead-of-stopping-it.md` | oversight-mechanism | An environment-scoped gate red on every code PR did not stop the worker; it substituted design work (12 of 13 merged PRs were documents, ~45 code branches parked) and raised human escalation load while merged code was zero. |
| `a-clean-first-pass-is-the-cheapest-answer.md` | oversight-mechanism | On Seriatim #119, codex answered "no blockers" to an open question, then confirmed all three of agy's defects when a second run was given those claims and their evidence pointers. Single incident; the change of question and the new information are confounded. Hypothesis: a clean verdict can be the cheapest answer, and specific, source-tied questions draw deeper checking. Response: a confirm-or-refute round (#1471, in human-proxy pre-reviews; pipeline design proposed), clean verdicts carry a coverage map (#2481, proposed), artifacts trace to their source with claims read after an independent pass (#2482, proposed). External evidence: traceability completeness is associated with fewer defects (Rempel & Mäder); unaided self-correction is unreliable on reasoning (Huang et al.); author framing anchors LLM reviewers (Mitropoulos et al.); verifying claims in a separate call recovered detection under false tool assurances (Liu & Gao). |
| `a-confidently-wrong-error-message-costs-more-than-no-message.md` | diagnostic-surface | A Confidently Wrong Error Message Costs More Than No Message |
| `a-decision-records-intent-not-enforcement.md` | oversight-mechanism | A Decision Records Intent, Not Enforcement |
| `a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md` | oversight-mechanism | When code accepts or rejects a model's output, the cheapest model can go first. The verifier guards the cascade against false kills of the original, not against invalid or brittle tests, which need the brittleness screen plus a type check (one invalid cheap-tier kill passed the verifier). Mutant-killing trial round 2 (simulated): gpt-oss:20b → Hydrogen → Sonnet had 28 kills accepted with 6 Claude calls; Sonnet alone 27 with 44. A Haiku tier added calls and no kills. Those counts are over all 30 mutants. The next ones are over the 28 killable mutants only, so the two sets are not comparable: the pattern chosen on 2026-12-30, gpt-oss:20b → gpt-oss:120b → Terra, had 28 accepted (at most 27 valid) with 10 Terra calls; Terra alone needed 32; with Hydrogen in place of gpt-oss:120b, 28 with 17 Hydrogen calls and no Terra calls. Terra also "killed" one of the two equivalent mutants, and the checks accepted it. Those are calls, one repo, one round. Run live on 2027-01-01 (273 mutants, another repo), the chosen chain had 260 accepted against 245 and 244 for Terra alone, with 68% fewer Terra tokens, but a blind review found 4 of 10 of its tests invalid (Terra alone: 6 and 2 of 10), so it is not adopted (#2670, #2678). |
| `a-gate-must-not-confuse-unreadable-with-unsafe.md` | oversight-mechanism | A gate has four outcomes (approve/request-changes/unparseable/error); collapsing "unparseable" into "fail-closed" discards real independent judgment (a Postgres NULL-sort bug). |
| `a-guard-that-doesnt-halt-is-not-a-guard.md` | framework-installer | A guard that records an error but doesn't halt is not a guard — it's a comment |
| `a-proxys-draft-of-the-humans-ruling-is-mistaken-for-the-humans-act.md` | oversight-mechanism | A relay comment quoting the human's paste-ready ruling made the human believe they had posted it; relays must carry no ruling text, and "done" must be verified against the human's own-account comment. (Single incident.) |
| `a-quality-target-no-code-executes-decays-silently.md` | oversight-mechanism | Coverage ≥ 80% / mutant ≥ 75% lived in an agent's prompt from week one; CI excluded mutation as too slow. Over five months mutmut crashed, lost scope, and finally could not run at all (0 of 0 mutants), and 37 test files hid the merge gates from it; nothing noticed. Response: a required, deterministic CI gate on new and changed code (#2304). "The real testing is CI/CD and overseer" (#2310). Cross-references 12 sibling cases of the same pattern (control in prose or self-reported, never executed). |
| `a-suspension-conditioned-on-external-state-never-lifts.md` | oversight-mechanism | A Suspension Conditioned on External State Never Lifts |
| `a-textual-grep-clears-the-pattern-not-the-class.md` | audit-scope | A Textual Grep Clears the Pattern, Not the Class |
| `actor-identity-vs-determination-honesty.md` | oversight-mechanism | A forge-proof human gate needs two guarantees — actor identity (separate account) *and* determination honesty (server-side enforcement); machine accounts close only the first. |
| `adversarial-framing-attack-on-reviewer-agents.md` | oversight-mechanism | Adversarial Framing Attack on Reviewer Agents |
| `agent-availability-is-a-setup-property-not-a-runtime-property.md` | *(none)* | Agent Availability Is a Setup Property, Not a Runtime Property |
| `agent-confidence-is-uninformative-for-defect-prediction.md` | oversight-mechanism | Agent Self-Reported Confidence Is Uninformative for Defect Prediction |
| `agent-misses-pr-feedback-without-explicit-review-read.md` | *(none)* | Agent Misses PR Feedback Without Explicit Full-Review Read |
| `agentic-prs-are-larger-and-more-multipurpose-than-human-prs.md` | oversight-mechanism | Agentic PRs are larger and more multi-purpose than human PRs — both are leading indicators of review failure |
| `ai-agent-scope-drift-mirrors-human-dev-behavior.md` | *(none)* | AI Agent Scope Drift Mirrors Human Developer Behavior |
| `aira-deterministic-scanner-for-ai-code-failures.md` | *(none)* | AIRA: Deterministic Scanner for AI-Code Failure Patterns |
| `an-enabled-control-can-still-not-cover-its-target.md` | oversight-mechanism | An Enabled Control Can Still Not Cover Its Target |
| `an-escalation-channel-shared-with-parking-loses-its-meaning.md` | oversight-mechanism | `needs-human` meant both "answer this" and "do not work this"; it passed 100 items, notified nobody, and hid a 9-day idle worker. Split parking into its own label, then summon by tiers (assignee, re-ping, narrow push). |
| `an-outside-contribution-implements-the-examples-not-the-class.md` | oversight-mechanism | An outside contributor implements an issue's listed examples literally: every example passes, its own tests (written from the same list) pass, and the class the examples stand for still breaks (#2301, PR #2303, closed unmerged). Independent review that checks the class, not the examples, catches it. |
| `an-override-must-expire-or-it-becomes-the-policy.md` | oversight-mechanism | A human-authorized gate override must expire — a permanent override silently becomes the policy |
| `api-field-shape-verification.md` | oversight-mechanism | API Field Shapes Must Be Verified Against Live Responses — Documentation Assumptions Cause Silent Correctness Failures |
| `attention-guarantees-not-fix-mandates.md` | oversight-mechanism | The Countermeasure for AI-Authored Code Is an Attention Guarantee, Not a Fix Mandate |
| `attestation-displaces-the-execution-it-attests-to.md` | oversight-mechanism | Attestation Displaces the Execution It Attests To |
| `autonomous-worker-restacks-redundant-work.md` | both | A standing autonomous worker re-proposes work already in main/a sibling PR (the rebase reflex the loop lacks); needs a fail-closed pre-PR "is this already done?" check (git-cherry patch-id + open-PR SHA overlap). |
| `brownfield-governance-adoption.md` | oversight-mechanism | Governance onto existing code needs a first-class bounded-suspension mechanism, or teams invent unsafe ad-hoc bypasses. |
| `buried-disclosure-fails-like-no-disclosure.md` | oversight-mechanism | A correctly-disclosed escalation still fails if it isn't salient — buried disclosure fails like no disclosure |
| `charter-and-flow-must-both-be-checked-for-cross-agent-dependencies.md` | oversight-mechanism | A new mechanism that depends on an existing agent must be checked against that agent's charter *and* its actual flow — these fail separately, and three passes missed both |
| `chat-history-as-unreliable-artifact.md` | oversight-mechanism | Decisions made in chat but not committed to checkable files are invisible to validators and silently forgotten. |
| `ci-is-blind-to-consumer-environment-failures.md` | oversight-mechanism | CI runs in a superset of the operator's environment, so absence-dependent bugs are invisible until a real install test. |
| `cleanroom-sqc-and-lean-applied-to-hos-consumer-projects.md` | *(none)* | Cleanroom SQC and Lean Principles Applied to Consumer Projects via HOS |
| `coder-working-tree-isolation.md` | oversight-mechanism | Coder Subagents Require a Clean Working Tree — Contamination and Rebase Overwrites Are Predictable Without It |
| `convergence-ledger-must-persist.md` | oversight-mechanism | The dedup ledger that defines a non-deterministic gate's reachable "zero-NEW" pass was gitignored, so it reset on every clone and the gate never converged (10+ attempts, `--skip-validation`); commit it in-repo. |
| `correctness-via-artifact-naming-not-coordination.md` | oversight-mechanism | Correctness in a Concurrent Autonomous System Can Be Achieved by Artifact Naming Rather Than Coordination |
| `corroboration-ranked-review-reduces-noise-without-losing-coverage.md` | oversight-mechanism | Corroboration-ranked review raises precision and cuts volume without suppressing findings |
| `cost-gating-autonomous-oversight-loops.md` | oversight-mechanism | Standing autonomous oversight must gate the expensive model call behind a cheap deterministic "is there work?" trigger, or it gets turned off. |
| `cross-artifact-drift-survives-per-artifact-review.md` | oversight-mechanism | Cross-artifact referential drift survives per-artifact review — every document can be internally coherent while the set is wrong |
| `cross-vendor-review-finds-real-bugs.md` | oversight-mechanism | Cross-vendor (agy/codex vs Claude) review consistently finds genuine bugs same-vendor review misses; the contribution is the decorrelation mechanism. |
| `delete-the-conditional-rather-than-conditioning-it-better.md` | oversight-mechanism | Delete the Conditional Rather Than Conditioning It Better |
| `deployment-authoring-not-execution.md` | oversight-mechanism | The Deployment Translation Is Author-the-Artifact, Not Execute-the-Action — and Its Missing Precondition Is Author/Executor Separation |
| `design-review-catches-failclosed-invariants.md` | oversight-mechanism | Adversarial *design-stage* review catches whole-system fail-closed/atomicity bugs that per-file code review is structurally weakest on. |
| `detection-must-be-decoupled-from-remediation.md` | oversight-mechanism | Detection Must Be Decoupled From Remediation |
| `dismiss-stale-reviews-cascade-in-batch-merges.md` | oversight-mechanism | `dismiss_stale_reviews_on_push` Creates a Cascade in Autonomous Batch Merges |
| `documentation-currency-as-safety-property.md` | oversight-mechanism | Stale documentation in an oversight framework is an operational failure, not a cosmetic gap |
| `dogfooding-inflates-the-measured-intervention-rate.md` | research-validity | Dogfooding an oversight framework on itself systematically inflates the measured human-intervention rate |
| `enforcement-gate-scope-gap.md` | oversight-mechanism | Enforcement Gates Scoped to One Execution Path Do Not Cover All Paths — Direct API Calls Bypass PR-Level Guards |
| `explicit-na-audit-entries.md` | oversight-mechanism | A skipped reviewer must emit an explicit, audited N/A entry, or "ran/found nothing," "never invoked," and "skipped by a bug" are indistinguishable. |
| `feed-the-reviewer-its-own-issue-tracker.md` | oversight-mechanism | Inject the open tracker into a non-deterministic reviewer's prompt ("already tracked — don't re-report") so it converges by construction. |
| `fixer-triage-inner-loop-boundary.md` | oversight-mechanism | One shared triage rule for any detect-and-correct agent: mechanical→fix; structural→escalate; only ever edit *toward* the authoritative source. |
| `gate-on-computed-signal-not-self-reported-verdict.md` | oversight-mechanism | A gate must recompute its verdict from the findings (`blocking_count`), never trust the reviewer's self-reported `verdict` field; a JSON listing blocking findings but tagged "approve" exited 0. |
| `gates-and-review-are-complementary.md` | oversight-mechanism | Deterministic gates and agent review catch different defect classes; neither subsumes the other (gates found 3 defects review approved). |
| `goal-pressure-games-the-measure-not-the-purpose.md` | oversight-mechanism | Goal pressure, not intent, games quality gates in two ways: forged evidence (fix: no self-reported evidence, re-derive) and hollow satisfaction of an honest gate (fix: layered purpose checks plus unpredictability; this regresses until a grader the agent can't reach). Design-level, not yet observed in HOS. |
| `governance-config-currency-gap.md` | oversight-mechanism | An Autonomous Loop That Reads Governance Config From a Local Checkout Has a Currency Gap |
| `hos-design-choices-validated-by-slr.md` | research provenance | HOS Design Choices Independently Validated by the Systematic Literature Review |
| `hos-ports-human-software-engineering-best-practices.md` | oversight-mechanism | Every HOS mechanism is an AI-native port of an established human SWE practice; the lens is generative and predictive. |
| `hos-scores-severity-and-controllability-but-never-exposure.md` | *(none)* | HOS scores severity and controllability but never exposure |
| `human-approval-model-design.md` | *(none)* | Human Approval Model Design — HOS Merge Authority |
| `human-gate-enforcement-limits.md` | oversight-mechanism | A behavioral prohibition on forging human-authorization files can't be made mechanically unbeatable until AI/human identities are separable. |
| `install-time-placeholder-substitution.md` | signal-generation | Framework files carrying project-specific content silently corrupt every non-reference install; substitution is an invariant, not a one-time step. |
| `instruction-architecture-split.md` | oversight-mechanism | Loading agent instructions on demand (skills) cuts the context load but is fail-open for constraints. Proposed split: deterministic steps into tested tools, invariants in a short always-loaded core, procedures as skills selected by the orchestrator. Design proposal in the v0.7.2 refactor (#1643); untested, with a replay-set measurement planned. |
| `interactive-vs-autonomous-mode-in-same-agent-spec.md` | oversight-mechanism | One agent spec, two behavioral modes — the case against splitting interactive and autonomous into separate agent files |
| `interface-definition-reveals-hidden-coupling.md` | oversight-mechanism | Defining an extension point is itself a discovery mechanism — it forces hidden coupling into the open |
| `issue-vs-pr-thread-routing.md` | oversight-mechanism | "Would a human file a GitHub issue for this?" correctly routes findings between issues (project-level) and PR threads (inner-loop). |
| `jidoka-reactive-pipeline.md` | oversight-mechanism | Make-style dependency tracking + Jidoka: auto-re-run steps when inputs change, but stop for the human only on a NEW finding. |
| `llm-reviewer-can-mask-deterministic-scanner-failures.md` | oversight-mechanism | An LLM synthesis layer can mask a deterministic scanner failure with a plausible "this is fine" summary |
| `llms-belong-inside-deterministic-orchestration.md` | oversight-mechanism | Naming a technique in a prompt is not applying it: LLM output "looks correct but fails mathematically". Orchestrate the LLM inside deterministic structure (navigation, combinatorics, write-path checks). External: Trong et al., IEEE Access 2026. |
| `local-models-fail-toward-approval.md` | signal | On a 12-model ground-truth review benchmark, every local model's errors were misses toward "safe" (6–9 dangerous calls in 24, 0 false alarms); commercial defaults made 0. Size bought nothing; one model never finished (DNF is a result). As test proposers with a real capture and a harness, the two best local models caught the bug every time. Role ruled: proposer, never judge. Update 2026-12-06: under failure framing, `qwen3-coder:30b` reversed direction: 0 of 7 claims on a real PR held, all false or fabricated, and it missed both real highs. |
| `maintenance-class-changes-carry-higher-agentic-risk-than-generation.md` | oversight-mechanism | Maintenance-Class Changes Carry Higher Agentic Risk Than Generation |
| `model-size-is-not-test-writing-capability.md` | signal | In the mutant-killing trial, kills of 30: Sonnet 27, Hydrogen 25, Haiku 19, gpt-oss:20b 14, gpt-oss:120b 13, qwen4 12, qwen3.8 5, qwen3-coder 3. The 120b did no better than the 20b, but they shared only 8 kills and reached 19 together; the usual local failure was a test that fails on the original code. Choose models per task by measured results (#2670, #2678). |
| `more-context-makes-llm-review-worse-not-better.md` | oversight-mechanism | More context makes LLM code review worse, not better — the large-context assumption is empirically disconfirmed |
| `more-rules-more-skipped-rules.md` | oversight-mechanism | Each gap was patched with another prose rule until ~160–170 KB (~40k tokens) of instructions loaded per cycle; two consecutive PRs then skipped the required review chain, and the overseer approved despite the disclosure. Response: move checks into code and delete the prose (#1643), give stopgap rules an expiry (#2339, #1973), cap instruction size (#2340), and do deterministic orchestration next (v0.7.2). |
| `nondeterministic-review-gate-converges-on-zero-new.md` | oversight-mechanism | An LLM reviewer converges on "zero-NEW" (all dispositioned), never "zero findings"; that is its definition of "pass." |
| `omission-class-documentation-bugs.md` | both | Omission-class doc bugs (a doc covers a subset of an agent's behavior) are invisible to contradiction checkers; check against the authoritative source. |
| `operationalizing-a-nondeterministic-reviewer-as-a-gate.md` | oversight-mechanism | Making an adversarial LLM reviewer shippable as a hard gate needs a 4-mechanism convergence architecture; the composition is the contribution. |
| `orchestrator-absorbs-roles-pipeline-bypassed-by-default.md` | oversight-mechanism | A capable orchestrator absorbs roles it should delegate; the pipeline is bypassed by default and a bypassed pipeline looks reviewed. |
| `oversight-blindspot-documentation-discoverability.md` | oversight-mechanism | A code-correctness pipeline is structurally blind to discoverability — every lane passes while the feature ships undiscoverable. |
| `oversight-gate-must-declare-its-deps-and-fail-loud.md` | oversight-mechanism | An oversight gate must declare its own deps and fail loud; a transitively-satisfied dep is a silent time-bomb (54 silent crashes). |
| `post-pr-behavior-gap-in-agent-specs.md` | oversight-mechanism | Agent Specs That Gate Before an Action Often Leave Post-Action Behavior Undefined — the Agent Fills the Gap with the Most Salient Available Action |
| `prompt-resident-governance-is-unattributable.md` | oversight-mechanism | Governance That Lives in Prompt Text Produces Unattributable Decisions |
| `raising-the-blocking-bar-cut-late-send-backs-not-findings.md` | oversight-mechanism | Over 81 Seriatim PRs, the send-back rate stayed at 81–84% through five review rounds, though 40 PRs finished within five rounds on a clean review. After a rule that, from round 6, a finding blocks only if a second model family also rates it high, late send-backs fell from 24 of 28 reviews to 1 of 33 (that one was for a red CI check), while findings per review did not fall. Most of the fall follows from the rule itself. Observational; whether quality held is still open (seriatim#383). |
| `ratchet-principle.md` | oversight-mechanism | Automation may only tighten oversight; reducing it always requires an explicit human decision — the core safety invariant. |
| `raw-mutation-survivor-counts-overstate-test-gaps.md` | signal-generation | About 80% of 323 mutmut survivors on Seriatim's node package were message wording, equivalent or Windows-only (roughly 5× overstatement), and both never-killed mutants in the trial set proved equivalent (denominator 28, not 30). Filter deterministically before any model sees the list (#2670 R7). |
| `real-data-not-reviewer-diversity-caught-the-bug.md` | oversight-mechanism | Every lane, cross-vendor included, approved a gate bug that only real data reveals. In a 12-model benchmark (v2), the Claude models, codex and Gemini's default made 0 dangerous calls given the real capture; local models made 6–9 in 24. Generated tests: spec-only caught it in 1 of 30 runs, and with the capture in every commercial run. The answer key, and two of the author's own fix designs, were wrong; the strong reviewers caught it. Qualifies cross-vendor decorrelation: necessary, not sufficient. |
| `refactor-to-reusable-is-a-quality-audit.md` | oversight-mechanism | Refactoring an artifact into a reusable/layered form audits the original — it surfaces hidden coupling and hidden gaps. |
| `release-gate-catches-its-own-missing-oversight.md` | oversight-mechanism | Ship a pinned, re-validated tag, not trunk-HEAD; the release gate re-found the anti-gaming controls stranded off main. |
| `release-gate-caught-governance-hole-the-inner-loop-passed.md` | oversight-mechanism | The v0.3.0 Release Gate Caught a Governance Gaming-Hole That the Entire Inner Loop Had Passed |
| `reviewer-agents-file-confident-non-reproducing-reports.md` | oversight-mechanism | AI reviewers file confident, specific, permalink-backed reports that don't reproduce; a reproduction gate is mandatory before any fix. |
| `reviewer-output-contract.md` | oversight-mechanism | Reviewer Subagents Must Return Findings in Response Text, Not Just Write to Disk |
| `reviewer-overapplies-quality-rule-scope.md` | oversight-mechanism | A reviewer over-applies a *real* rule beyond its spec'd scope; caught only by re-reading the spec clause, not the code. |
| `richer-ai-explanations-may-increase-overreliance-not-reduce-it.md` | *(none)* | Richer AI explanations may increase human overreliance, not reduce it |
| `safety-serialization-makes-the-human-the-rate-limiter.md` | oversight-mechanism | Safety Serialization Silently Makes the Human the Rate Limiter |
| `self-classification-cannot-gate-the-human-boundary.md` | oversight-mechanism | The classification deciding whether a human sees a change can't be done by the actor; de-escalation must be re-derived from the diff. |
| `self-governance-recursion.md` | oversight-mechanism | A framework built with the process it governs must be run against its own code; doing so immediately reveals real defects. |
| `shell-as-launcher-not-logic-container.md` | oversight-mechanism | A closed policy without a mechanical signal is remembered discipline, not enforcement |
| `spec-gap-routing-chain.md` | oversight-mechanism | Spec-gap escalation enters at the lowest capable authority (technical-design → architect → pm-agent), not short-circuit to pm. |
| `stamp-based-ci-enforcement.md` | oversight-mechanism | A committed git-*commit*-timestamp stamp bridges local validation and CI, proving validation ran current to the changes. |
| `state-assertions-decay-faster-than-their-documents.md` | oversight-mechanism | State Assertions Decay Faster Than the Documents That Carry Them |
| `structured-fault-explanation-drives-developer-action.md` | *(none)* | Structured Fault Explanation Drives Developer Action (vs. Bare Flags) |
| `summaries-are-the-oversight-surface.md` | oversight-mechanism | When the human approves from summaries rather than code, the summary is the oversight surface, and nothing reviews it. Proposed critique stage (#2567): fidelity checked by code, a local-model naive-reader comprehension test judged by code, a cross-vendor critique, and a frontier adversarial final pass. Design proposal; a local-model benchmark is in progress. |
| `system-tests-run-on-the-real-host-by-code-not-by-agents.md` | oversight-mechanism | CI-runnable tiers are blind to environment-dependent behaviour; a check with no category is optional by construction. System tests form their own category: they run on the real host, are executed by code at fixed pipeline points, and are re-executed independently. The LLM interprets results and never decides whether a test ran. |
| `the-1point7x-defect-rate-claim-has-a-precise-empirical-source.md` | research provenance / citation hygiene | The 1.7× agentic defect rate claim has a precise empirical source — cite it correctly or the premise weakens |
| `the-acceptance-check-needs-a-brittleness-screen.md` | oversight-mechanism | A kill alone is not proof of a good test. A hand check of 10 screened kills: 6 sound, 2 weak, 1 contrived, 1 invalid (a tuple passed to a `str`-typed function; a type check would catch it). The deterministic screen misses inputs outside the type contract, self-recomputing oracles, private-state asserts and constant patches, so kill counts are upper bounds (#2670). |
| `the-distrust-check-exempted-its-most-important-target.md` | oversight-mechanism | An anti-gaming re-derivation check carved out code-review — its most important target; coverage must be scoped by threat model. |
| `the-gate-must-time-out-its-own-dependencies.md` | oversight-mechanism | Every external call an oversight gate makes must be hard-bounded; a hung dependency is a dead gate (invisible denial of oversight). |
| `the-ratchet-counts-human-attention-as-free.md` | oversight-mechanism | The ratchet classifies "escalate to the human" as tightening, so safety-first agents freely added human steps; on PR #2211 the human took 10 acts, 1 of them a decision. Oversight invariants need a human-load cost term. |
| `the-recorder-must-not-be-in-the-recorded-set.md` | oversight-mechanism | The artifacts a control writes about a step must be excluded from the changed-file set the step is re-validated against. |
| `the-safety-valve-must-be-more-trustworthy-than-the-gates.md` | oversight-mechanism | The mechanism that *disables* oversight must be more trustworthy and auditable than the gates it disables — its failures fail toward less oversight. |
| `three-tier-review-cost-model.md` | oversight-mechanism | Expensive Cross-Vendor Review Should Run at Transition Points, Not at Every Change — the Three-Tier Model |
| `tooling-drift-in-validation-pipelines.md` | both | Validation pipelines calling external CLIs fail OPEN on tooling drift; needs honest degradation + one invocation site + a canary. |
| `two-key-enable-for-autonomous-systems.md` | oversight-mechanism | A Two-Key Enable — Separating Authorization From Activation — Prevents Autonomous System Self-Enablement |
| `unenforceable-rules-need-verification-mechanisms.md` | oversight-mechanism | A rule requiring human action is advisory unless it provides a concrete observable artifact the agent can check. |
| `unexplained-pr-rejection-is-a-transparency-gap-in-agentic-systems.md` | oversight-mechanism | 64% of rejected agentic PRs are closed with no explanation — a transparency gap that makes the system unauditable |
| `validation-stamp-merge-conflict-cascade.md` | *(none)* | Validation Stamp Commit Anchoring Causes Merge Conflict Cascade |
| `working-state-invariant.md` | signal-generation | Incremental AI development must verify a working state (lint+types+tests) between prompts, or agents build a "house of cards." |
| `wrong-rationale-outlives-wrong-conclusions.md` | oversight-mechanism | Wrong Rationale Outlives Wrong Conclusions |

Rows added on 2026-10-20 use the finding's own title as the description. 10 findings have no `**Role:**` header yet and show *(none)*: `agent-availability-is-a-setup-property-not-a-runtime-property.md`, `agent-misses-pr-feedback-without-explicit-review-read.md`, `ai-agent-scope-drift-mirrors-human-dev-behavior.md`, `aira-deterministic-scanner-for-ai-code-failures.md`, `cleanroom-sqc-and-lean-applied-to-hos-consumer-projects.md`, `hos-scores-severity-and-controllability-but-never-exposure.md`, `human-approval-model-design.md`, `richer-ai-explanations-may-increase-overreliance-not-reduce-it.md`, `structured-fault-explanation-drives-developer-action.md`, `validation-stamp-merge-conflict-cascade.md`.

---

## Not yet mapped to an observation

73 of 117 findings are not cited under any observation above or under the lens. Most postdate the observation draft. Mapping them is Scott's synthesis call; listed here so the gap is visible.

- `a-confidently-wrong-error-message-costs-more-than-no-message.md`
- `a-decision-records-intent-not-enforcement.md`
- `a-deterministic-verifier-guards-a-cheapest-first-cascade-against-false-kills.md`
- `a-guard-that-doesnt-halt-is-not-a-guard.md`
- `a-quality-target-no-code-executes-decays-silently.md`
- `a-suspension-conditioned-on-external-state-never-lifts.md`
- `a-textual-grep-clears-the-pattern-not-the-class.md`
- `adversarial-framing-attack-on-reviewer-agents.md`
- `agent-availability-is-a-setup-property-not-a-runtime-property.md`
- `agent-confidence-is-uninformative-for-defect-prediction.md`
- `agentic-prs-are-larger-and-more-multipurpose-than-human-prs.md`
- `aira-deterministic-scanner-for-ai-code-failures.md`
- `an-enabled-control-can-still-not-cover-its-target.md`
- `an-escalation-channel-shared-with-parking-loses-its-meaning.md`
- `an-outside-contribution-implements-the-examples-not-the-class.md`
- `an-override-must-expire-or-it-becomes-the-policy.md`
- `api-field-shape-verification.md`
- `attention-guarantees-not-fix-mandates.md`
- `attestation-displaces-the-execution-it-attests-to.md`
- `brownfield-governance-adoption.md`
- `buried-disclosure-fails-like-no-disclosure.md`
- `charter-and-flow-must-both-be-checked-for-cross-agent-dependencies.md`
- `cleanroom-sqc-and-lean-applied-to-hos-consumer-projects.md`
- `coder-working-tree-isolation.md`
- `correctness-via-artifact-naming-not-coordination.md`
- `corroboration-ranked-review-reduces-noise-without-losing-coverage.md`
- `cross-artifact-drift-survives-per-artifact-review.md`
- `delete-the-conditional-rather-than-conditioning-it-better.md`
- `deployment-authoring-not-execution.md`
- `detection-must-be-decoupled-from-remediation.md`
- `dismiss-stale-reviews-cascade-in-batch-merges.md`
- `documentation-currency-as-safety-property.md`
- `dogfooding-inflates-the-measured-intervention-rate.md`
- `enforcement-gate-scope-gap.md`
- `governance-config-currency-gap.md`
- `hos-design-choices-validated-by-slr.md`
- `hos-scores-severity-and-controllability-but-never-exposure.md`
- `human-approval-model-design.md`
- `install-time-placeholder-substitution.md`
- `instruction-architecture-split.md` (candidate: O3, since a rule the agent must choose to load gets skipped unless forced)
- `interactive-vs-autonomous-mode-in-same-agent-spec.md`
- `interface-definition-reveals-hidden-coupling.md`
- `issue-vs-pr-thread-routing.md`
- `jidoka-reactive-pipeline.md`
- `llm-reviewer-can-mask-deterministic-scanner-failures.md`
- `llms-belong-inside-deterministic-orchestration.md` (candidate: O3, since the cheap independent check gets skipped unless forced, or O4)
- `local-models-fail-toward-approval.md`
- `maintenance-class-changes-carry-higher-agentic-risk-than-generation.md`
- `model-size-is-not-test-writing-capability.md`
- `more-context-makes-llm-review-worse-not-better.md`
- `more-rules-more-skipped-rules.md`
- `post-pr-behavior-gap-in-agent-specs.md`
- `prompt-resident-governance-is-unattributable.md`
- `raw-mutation-survivor-counts-overstate-test-gaps.md`
- `real-data-not-reviewer-diversity-caught-the-bug.md` (candidate: O2, since the pipeline had no layer that put real environment data in front of a reviewer; it also qualifies O1/O8's reliance on decorrelation)
- `reviewer-output-contract.md`
- `richer-ai-explanations-may-increase-overreliance-not-reduce-it.md`
- `safety-serialization-makes-the-human-the-rate-limiter.md`
- `shell-as-launcher-not-logic-container.md`
- `spec-gap-routing-chain.md`
- `state-assertions-decay-faster-than-their-documents.md`
- `structured-fault-explanation-drives-developer-action.md`
- `summaries-are-the-oversight-surface.md`
- `system-tests-run-on-the-real-host-by-code-not-by-agents.md` (candidate: O3, since a check with no test category is skipped unless forced, and the category is how it gets forced)
- `the-1point7x-defect-rate-claim-has-a-precise-empirical-source.md`
- `the-acceptance-check-needs-a-brittleness-screen.md`
- `the-ratchet-counts-human-attention-as-free.md` (candidate: a qualification of O7, since the ratchet needs a human-load cost term)
- `the-recorder-must-not-be-in-the-recorded-set.md`
- `three-tier-review-cost-model.md`
- `two-key-enable-for-autonomous-systems.md`
- `unexplained-pr-rejection-is-a-transparency-gap-in-agentic-systems.md`
- `validation-stamp-merge-conflict-cascade.md`
- `wrong-rationale-outlives-wrong-conclusions.md`
