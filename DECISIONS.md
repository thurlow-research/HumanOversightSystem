# Decision Log — the History of the System

A running, dated record of the design decisions behind this oversight system and *why* they were made. This is the committed, versioned counterpart to the session memory — "the history of the system." It complements [`METHODOLOGY.md`](METHODOLOGY.md) (what the system *is*) by recording *how and why we got here*.

> Convention: newest sections at the bottom. Each decision notes the rationale, and a status where relevant: **✅ implemented**, 🔧 **designed/planned**.

---

## 2026-05-28 — Foundations

### D1. Purpose: scale human oversight of vibe coding
The system exists to make AI-code oversight **scale**: route human attention by risk rather than reviewing everything or trusting blindly. Mechanism: checks and balances across multiple, independent AIs, escalating to a human as risk rises.

### D2. VibeOversightDissertation is the master; apps are learning vehicles
This repo is the **system** and its single source of truth. Real apps (`tutelare`, `bt-parkshare`) are both deliverables *and* sandboxes that exercise the methodology; lessons learned here inform the system. Tooling is proven in an app context, then promoted into this repo. The apps own their own history; **this repo owns the history of the system.**

### D3. Two layers of oversight
- **Layer 1 — self-flagging (single agent)** ✅: the author AI flags its own work per [`AGENTS.md`](AGENTS.md) (risk tier, human-review flags, confidence, hallucination warnings, blast radius).
- **Layer 2 — independent review (multiple agents)** 🔧: cross-vendor reviewers check the author's work, scaled by risk, ending in a human gate. Rationale: an AI is poor at catching its *own* class of mistakes — independence decorrelates errors.

### D4. The AIs and why cross-vendor
- Claude (subscription): Opus = author; Haiku = triage/cheap review; Sonnet = arbiter.
- OpenAI (ChatGPT) via `codex`: independent reviewer / adversary at high risk.
- Google (Gemini) via `agy` (Antigravity): independent cross-vendor reviewer + breadth lens.
- GitHub Copilot (free): supplemental native PR review at medium risk and up.

Rule: **Opus authors, so Opus never reviews its own output.** At the highest risk the *independent* votes must be cross-vendor; same-vendor Claude tiers assist but don't count as the independent check.

### D5. Subscriptions, not API → the panel runs locally
Claude / ChatGPT / Gemini are **app/CLI subscriptions, not API keys.** To use the quota we pay for, each reviewer runs through its subscription-authenticated CLI. Those CLIs auth interactively (browser OAuth on the local machine), which CI can't hold — so the cross-vendor panel runs from a **local** command and posts findings to the PR, while CI handles deterministic gates + Copilot. Rejected: paying metered API to run the panel in CI (double-pays the subscriptions).

### D6. Risk model and the scrutiny dial
Risk levels LOW / MEDIUM / HIGH / CRITICAL (per `AGENTS.md`) set how much scrutiny a change gets (self-flag/spot-check → cross-vendor reviewer + Copilot → security lens + line-by-line → adversary + blast radius + mandatory human). A **deterministic floor** (path globs, dep-manifest changes, diff size, coverage) the author can *raise* but can only *lower* with a second agent's or the human's concurrence.

### D7. Pipeline ordering — cheap and deterministic first
prompt → author + self-flag → capture prompt artifact (MEDIUM+) → commit w/ provenance trailers → PR → cheap deterministic gates → triage → expensive gates (risk-gated) → AI panel (local, posts to PR) → arbiter → human gate (conversation-resolution enforced) → merge → archive. Rationale: never spend an expensive reviewer on something a linter would reject.

### D8. Prompts as source code
Prompts = the "C source", generated code = the "compiled artifact"; the prompt should regenerate the code. Unlike a normal build, **both** are committed/versioned (the analogy governs provenance, not VCS policy). 🔧 A finer-grained append-only **raw** turn log + regenerable **summaries** + a **watermark** (resumable across sessions) is designed, not built.

### D9. Bootstrap scope — oversight tooling only
The bootstrap installs only what the oversight system needs (agent CLIs, their Node runtime, `gh`) — never project frameworks/libraries. Those stay with each project's own setup. Keeps the bootstrap portable and repo-independent.

### D10. Two distinct bootstraps
- `setup_oversight.sh` ✅ — bootstraps the protocol **into a repo** (AGENTS.md, CODEOWNERS, PR template, permissions, capture/audit, branch protection).
- `setup_clis.sh` ✅ — repo-**independent machine** bootstrap of the agent CLIs (install/auth/smoke/doctor). "Drop it in any repo, run it, it just works."

### D11. Antigravity migration
Google is retiring the Gemini CLI (consumer shutoff **2026-06-18**) in favor of the Antigravity CLI (`agy`). `setup_clis.sh` installs `agy` via Google's official installer (native Go binary, no Node). Auth is a **device-code flow** (`agy` has no `auth` subcommand; first interactive run triggers Google Sign-In); `-p/--print` verified for headless smoke.

### D12. PR policy — comments must be resolved to merge
`required_review_thread_resolution` enabled on protected `main` (in addition to ≥1 approval). This is what turns panel findings into review threads a human must address before merge — the human-attention routing mechanism.

### D13. Worked example — correct escalation on `curl | bash`
The agent tried to run the `agy` installer (`curl … | bash`); the repo's own `.claude/settings.json` policy **blocked** it and escalated to the human, who reviewed the (checksum-verified, user-scoped, no-sudo) installer and decided: **trust the vendor, keep autoupdate on for security patches.** A clean demonstration of a deterministic gate routing a genuine trust decision to a human, with the AI informing — not replacing — the call.

### D14. History/memory split
Oversight-**system** history lives with this repo (its session memory + this `DECISIONS.md`); **app** repos keep only app/user memory. Rationale: session memory is keyed by working directory, so the system's design history must live where the system is developed, for continuity.

---

## 2026-05-28 — Multi-agent panel design resolved

### D15. The panel (`run_panel.sh`) — four design decisions locked

The cross-vendor review panel (Layer 2, pipeline steps 7–10) is now specified. Four open questions resolved:

- **D15a — Diff handling: whole-diff, cap→chunk.** Send the whole PR diff to each reviewer by default; if it exceeds a token cap, split by file into chunks, review per-chunk, and merge findings. Keeps cross-file context in the common case; degrades gracefully on large PRs. Rejected: per-file-always (burns quota, loses whole-diff context) and changed-hunks-only (too little context for correctness review).
- **D15b — PR posting: a thread per finding + an arbiter summary.** Every finding becomes its **own line-level review thread**; the arbiter also posts one **summary comment** per run. Rationale: the panel is **adversarial**, so a finding isn't "done" when posted — it's done when the **author responds and the thread resolves**. A summary-only comment makes the author's responses untraceable; line-level threads (under `required_review_thread_resolution` on `main`, D12) force each finding to be addressed before merge. Noise is a non-issue because the panel only runs at **MEDIUM+** — LOW changes never reach it. This *supersedes* the earlier lean (summary always + threads only at HIGH/CRITICAL).
- **D15c — Trigger: manual first, hook later.** Ship as a manual local command (`./scripts/run_panel.sh [PR#]`); add an automatic trigger (git hook / `gh` alias / post-push) once the flow is proven. Lets us iterate without surprise CLI spend.
- **D15d — Findings I/O: best-effort JSON now, retry if flaky.** Ask each reviewer for a JSON findings schema and parse best-effort (tolerate prose wrapping); add re-prompt-on-parse-failure only if it proves unreliable in practice.

**Reviewer roster by risk (Opus is author → never reviews; refined by D18):** MEDIUM → 1 cross-vendor reviewer = **`agy`** (Antigravity's large context + breadth lens; conserves scarce OpenAI subscription quota), lens: correctness. HIGH → `agy` (correctness) + `codex` (security) + `codex` (adversary/red-team), line-by-line. CRITICAL → same roster + blast-radius required + mandatory human gate. **Triage** = deterministic floor ∪ author `AI-Risk` trailer, confirmed/raised by **Haiku**; **arbiter** = **Sonnet** (synthesizes; not itself the independent check).

### D16. Copilot is the always-on baseline floor — on *every* PR (incl. LOW)

We want an AI code review on **all** PRs, not just MEDIUM+. The right tool for that floor is **GitHub Copilot**, not a Claude model:

- **Copilot reviews every PR automatically, in CI, for free of our subscription quotas.** It runs GitHub-native (repo ruleset / auto-request), so it covers even LOW changes that the local cross-vendor panel deliberately skips — without us driving it from `run_panel.sh` or spending Claude/ChatGPT/Gemini subscription quota. This *supersedes* the earlier "Copilot = supplemental, MEDIUM+ only" framing (D4): Copilot is now the **floor**, the cross-vendor panel is the **escalation**.
- **Why not Sonnet as the everyday reviewer?** Reaffirming D4: Opus is the author, so **no Claude model can be the independent check** — same-vendor review correlates errors. Sonnet stays **arbiter-only** (synthesizes the cross-vendor reviews; never casts one). The independent votes remain `agy` / `codex`.
- **Plan/cost (pilot):** **Copilot Pro at $10/mo** includes automatic code review on all PRs (Pro or Pro+ required; in an enabled repo Copilot reviews PRs regardless of author license). The metered constraint — not the $10 — is the premium-request quota: from **2026-06-01** each review costs a **13× multiplier** (~13 premium requests) and consumes GitHub Actions minutes, so Pro's ~300/mo allowance ≈ **~20+ PR reviews/month** (ample for a solo pilot; Pro+ at $39/mo if it ever exceeds that). Sources: GitHub Copilot docs/pricing + the 2026-04-27 changelog.

Net stack: **Copilot (all PRs, free-in-quota floor) → cross-vendor panel agy→codex→adversary (MEDIUM/HIGH/CRITICAL escalation) → Sonnet arbiter (synthesis) → human gate.**

### D17. Random red-team audit of lower-tier PRs (Statistical Quality Control)

In *addition* to the 100% adversary pass at CRITICAL, a **random sample of LOWER-tier PRs** (LOW/MEDIUM) gets an adversarial red-team pass. This operationalizes the SQC construct AGENTS.md already names ("CRITICAL gets 100% review, LOW gets spot-checked") — until now asserted but not enforced. Why it earns its place:

- **Audits the auto-pass lane.** The chief failure of risk-stratified review is a genuinely risky change *mis-triaged* low that then slips through on light scrutiny. Random deep review of low tiers catches — and *measures* — that tier leakage.
- **Produces an escaped-defect-rate metric.** Sampling the "we chose not to scrutinize" population yields an empirical estimate of surviving defects — the number that tells us whether the tier thresholds are calibrated. A dissertation finding, not just a feature.
- **Deters risk under-declaration.** If LOW is not a guaranteed free pass, the author AI can't reliably dodge scrutiny by under-calling risk.

**Selection — salted deterministic hash:** `selected ⇔ SHA256(head_sha + secret REPO_SALT) mod 100 < tier_rate`. Reproducible (an auditor holding the salt can prove a PR was/wasn't sampled — fits the provenance ethos) and non-gameable (salt is secret, so an author can't grind commit hashes to dodge it). Rejected: plain unsalted hash (author-computable → gameable) and pure per-run randomness (no auditable record). Salt lives in gitignored `.ai-local/sample.salt`; every decision is appended to `.ai-local/panel/sample-log.jsonl` (the SQC ledger / metric denominator).

**Rates:** production target **LOW 5% / MEDIUM 15%**. For the **pilot**, elevated to **LOW 25% / MEDIUM 50%** so the audit actually fires at low PR volume and we can observe the mechanism work end-to-end; dial back to 5/15 once proven (env-overridable via `OVERSIGHT_SAMPLE_LOW`/`OVERSIGHT_SAMPLE_MED`; `--no-sample` disables). Honest caveat: at pilot volume this is more deterrent + audit than a statistically powered estimate — the escape rate gains power as PR volume accumulates.

A sampled PR adds the `codex:adversary` lens and is transparently labelled in the PR summary ("🎲 Selected for random red-team audit"). Implemented in `run_panel.sh`.

### D18. Red-team is always-on at HIGH+ (not CRITICAL-only)

The initial roster (D15) gave the adversary/red-team pass only at CRITICAL — leaving **HIGH with correctness + security but no agent actively trying to break it.** That conflated scrutiny *volume* (HIGH already has two reviewers) with the *adversarial lens* specifically, and HIGH is exactly the tier defined by auth / input-handling / persistence / external-APIs — where adversarial thinking pays off most. Fixed: **the adversary pass now runs at HIGH and CRITICAL unconditionally.** This yields a clean monotonic ladder:

- **Red-team is _guaranteed_ at HIGH+** (always-on `codex:adversary`).
- **Red-team is _probabilistic_ below** (the D17 SQC sample at LOW/MEDIUM).

CRITICAL is no longer distinguished by *whether* a red-team runs (HIGH has one too) but by **blast-radius required + mandatory human approval**. Cost: one extra `codex` call per HIGH PR — acceptable, as HIGH is comparatively rare and the adversarial lens is highest-value there.

## 2026-06-02 — IP/provenance as a fourth risk axis

### D19. IP/provenance is a first-class panel agent (`ipcheck`), orthogonal to the risk tier

Vibe coding carries an **intellectual-property** risk the panel didn't cover: an LLM can emit code that is a verbatim/near-verbatim lift of copyrighted training data, drag copyleft (GPL/AGPL) or unknown-license code into a proprietary tree, or strip the attribution permissive licenses require. Crucially this is **invisible to every existing lens** — correctness/security/maintainability all read the code for *defects*, and IP-tainted code can be perfectly correct and secure. The cleaner and more idiomatic the output, the *more* likely it was regurgitated rather than synthesized — so good-looking code is a weak signal in the wrong direction.

**Decision:** add an **IP/provenance agent** to the panel as a peer reviewer (lens `ip`). Design choices locked:

- **A LOCAL built-in agent, not a vendor CLI.** Dispatched through `call_model` as `ipcheck`, backed by a function (`ip_agent`) we own — so its brain can grow without re-wiring the panel. It emits the same `{"findings":[...]}` schema every reviewer uses, flowing through the existing arbiter → thread machinery for free.
- **Runs on every panel invocation** (MEDIUM+, and LOW when sampled). IP exposure is *orthogonal* to the security/correctness tier, so it isn't gated by it. (Future: extend to LOW too, which the panel currently exits before reaching — noted, not yet built.)
- **Ships as a deliberate placeholder (`IP_STUB=1`).** v0 performs no analysis and returns a clean verdict — "start stupid, says it's ok." To prevent false assurance, a no-op clean result is **explicitly flagged in the panel summary as NOT an IP clearance.** A stub that quietly looks like a green light would be worse than no agent.
- **Growth path (function-local, interface stable):** (1) deterministic license gate on changed dependency manifests + vendored files (copyleft/unknown → tier1/tier2); (2) attribution check for copied permissive-licensed code; (3) similarity/LLM regurgitation lens. Flip `IP_STUB=0` once a real step lands to drop the caveat.
- **The pipeline surfaces IP exposure; it does not adjudicate it.** Like security risk, an ELEVATED finding routes to a human — and specifically to *counsel*. This is not legal advice. The **prompt-as-source artifact (D8) doubles as clean-room counter-evidence**: code regenerable from a spec that never said "copy library X" is documentary provenance.

### Still open / pending
- **IP agent Level 3** 🔧 — regurgitation lens via ai-gen-code-search (D20); activate once API access obtained.
- **Raw archive + watermark** 🔧 — the append-only turn log + regenerable summaries (D8).
- **`risk_tier_resolver.py`** 🔧 — deterministic script that validates final risk tier vs. coder declaration and manifest baseline; enforces "never lowers" invariant mechanically (D22).
- Windows support in `setup_clis.sh`.

---

## 2026-06-11 — HOS Framework Bootstrap

### D20. IP agent activation — Levels 1 and 2 now functional; Level 3 architecture clarified

`IP_STUB=0` is now the default. `scripts/oversight/validators/ip_check.py` implements:
- **Level 1 ✅**: dependency license gate. Uses ScanCode Toolkit (full text comparison against license database) when installed; falls back to PyPI/npm API. ScanCode is auto-installed by `install.sh` with platform-aware system deps (libmagic).
- **Level 2 ✅**: prompt clean-room verification. Reads captured prompt artifacts (`Prompt-Artifact:` git trailers → `prompts/` directory). Flags attribution triggers ("based on", "copy from"); notes clean-room signals (spec-only sourcing).
- **Level 3 🔧**: regurgitation stub. ai-gen-code-search (AboutCode) is **not** a standalone pip install — it requires deploying PurlDB + MatchCode + ScanCode.io as a service stack. A hosted evaluation system exists; research API access requested via hello@aboutcode.org. The stub is an explicit placeholder with `integration_active: False`.

ScanCode is the right tool for Level 1; ai-gen-code-search is the right tool for Level 3 because it uses LSH to match against a FOSS code index — the open, auditable instantiation of the oversight control point this research studies.

### D21. Prompt artifact integration as a first-class risk dimension

Prompt artifacts (DECISIONS.md D8) are now integrated into the validation pipeline at three points:

1. **Evaluator compliance** (Phase 1): MEDIUM+ commits must have `Prompt-Artifact:` git trailers. Missing trailers → COMPLIANCE WARN; missing referenced file → COMPLIANCE FAIL.
2. **Panel context / authoring intent** (oversight-orchestrator): `step{N}-panel-context.md` now includes an "Authoring Intent" section — what the code was *asked* to build. Panel reviewers use this to check intent vs. implementation independently.
3. **Risk-assessor Phase 2**: `prompt_audit_risk.py` scores prompt ambiguity (question density, hedging language, TBDs, process signals) and fidelity surface (code/prompt ratio, unmentioned functions). `prompt-fidelity` subagent (semantic) runs at MEDIUM+.

Rationale: the prompt is the "C source" (D8); the generated code is the compiled artifact. Auditing the prompt for ambiguity and comparing it to the code for fidelity are the two dimensions no existing static analysis tool covers for AI-generated code.

### D22. Panel context / handoff split — independence invariant enforced in code

The oversight-orchestrator now writes two distinct files:
- `step{N}-panel-context.md` — structural risk signals only (RN scores, probe targets, spec sections, authoring intent). No internal reviewer findings.
- `step{N}-handoff.md` — full picture for the human/PR: internal review summary, second review findings, human authorization notes.

`run_panel.sh` loads ONLY `panel-context.md`. Falling back to `handoff.md` is explicitly blocked (was previously a warning; now fails closed with a message). The section label in the reviewer prompt is "## Structural Panel Context" — not "handoff" — to prevent psychological anchoring.

Rationale: if cross-vendor reviewers see what the internal team found and resolved, they anchor to it and lose their independence value. The whole point of cross-vendor review is decorrelated judgment.

### D23. Audit trail design — current branch, dual format

The committed audit trail (`audit/`) lives on the **current branch** rather than a separate audit branch. Evidence about code travels with the code through git history. Two complementary formats:
- `oversight-log.jsonl` — append-only, one JSON event per line, machine-queryable via `jq`. Never too large at project scale (~50KB for a full 11-step build).
- `YYYY-MM-DD-step-{N}-{name}-{TIER}.md` — timestamped human-readable per-step summaries. Browsable by `ls`; tier in filename for instant visual scan.

Research value: the JSONL is the longitudinal empirical substrate for the dissertation — escaped-defect rate, sign-off patterns, risk tier accuracy, human escalation frequency.

### D24. Self-review tooling — cross-vendor validation of the framework itself

`review_self.sh` and `reverify_self.sh` implement a two-vendor review loop:
- `review_self.sh --reviewer agy|codex` — sends the full HOS context bundle (~37k tokens) to agy or codex for independent review
- `reverify_self.sh --reviewer agy|codex` — sends a targeted diff + original findings + rebuttals (~5k tokens) for re-verification

The framework was reviewed by both agy and codex before the initial PR, with findings iterated to resolution. This is the methodology applied to itself: cross-vendor, independent, decorrelated review of the oversight system that performs cross-vendor review.

Token cost for two full rounds: agy ~4% of $20/month; codex ~45% of $20/month reserve. Worth noting the codex reserve is meaningfully consumed by self-review and should be budgeted as a one-time framework cost.

### D29. Gate suspension for brownfield onboarding — human-only manifest, per-reviewer granularity (2026-06-12)

When HOS is applied to an existing codebase, all gates fail simultaneously. A blanket bypass would defeat the governance purpose; no bypass would make HOS unusable for brownfield adoption. The resolution: a bounded, human-authorized suspension with a re-enable-one-at-a-time discipline.

Key decisions:
- **Human-only manifest** (`contract/gate-suspension.md`) — same flag-file pattern as human-authorization files. Agents cannot create or modify it. Creating it without authorization is a protocol violation.
- **Per-reviewer granularity** — suspend exactly the reviewers that fail, not all reviewers. This matches how remediation actually works: you fix one domain, re-enable that reviewer, move to the next.
- **Committed to git** — the suspension file is in version control. The git log shows exactly when each gate was suspended, when it was re-enabled, and who authorized it.
- **Invariant: re-enabled gates stay on** — once a reviewer is re-enabled, it must not be re-suspended. Any failure after re-enablement is a regression that must be fixed, not bypassed.
- **Same names as role_mappings** — gate script names (`lint`, `security`, etc.) match the step-manifest `required_signoffs` role keys where applicable, so one suspension entry covers both the script gate and the sign-off gate for the same domain.

Rationale: the mechanism's value is not just that it unblocks brownfield projects — it's that it creates a forcing function for systematic debt elimination. Each re-enable records that a domain is clean. The re-enable log becomes an audit trail of remediation progress.

### D25. Observability review follows the ux-designer / ui-reviewer pattern — separate spec authorship from spec enforcement (2026-06-12)

Two new agents added: `ops-designer` (spec author) and `ops-reviewer` (spec enforcer). This mirrors the ux-designer / ui-reviewer pattern exactly:

| Concern | Spec author | Spec validator | Per-PR enforcer | Spec artifact |
|---|---|---|---|---|
| UX / interaction | `ux-designer` | `pm-agent` | `ui-reviewer`, `a11y-reviewer` | `UX-DESIGN-READINESS.md` |
| Observability | `ops-designer` | `architect` | `ops-reviewer` | `TELEMETRY-SPEC.md` |

Rationale: a human architect confirms observability coverage is adequate at the architectural level — trust boundaries instrumented, critical paths observable — but does not author the granular event taxonomy, metric naming conventions, or dashboard specifications. That level of detail belongs to dedicated observability expertise.

Both agents are optional — N/A for projects without background jobs, external integrations, or multi-service architecture.

### D26. AI disclosure enforcement — from rule-in-prose to template + constraint (2026-06-12)

The AI PR disclosure requirement (`[AI: agent-name]` title prefix + `## 🤖 AI-Submitted Pull Request` block) was defined in `oversight-orchestrator.md` but violated in practice: CondoParkShare's Claude submitted PRs without it. Root cause: the rule existed only in the orchestrator agent file and was invisible to other PR-creation paths.

Fix: three-layer enforcement — PR template (visible at PR creation point), `docs/AGENTS.md` universal rule, `oversight-orchestrator.md` non-negotiable constraint.

Rationale: rules that are not mechanically surfaced to the agents that must follow them will be missed. The template is the mechanism — any agent opening a PR via `gh pr create` will encounter it.

### D27. Install-time placeholder substitution — perl for cross-platform in-place edit (2026-06-12)

Agent files contain `{SPEC_FILE}`, `{DESIGN_PACK_DIR}`, and `{PROJECT_NAME}` placeholders. `install.sh` now substitutes them after copying agent files using `perl -i`, chosen over `sed -i` because `sed -i` has different syntax on macOS vs. Linux. Substitution only touches files containing at least one placeholder (grep check before perl), making it safe to run idempotently.

### D28. Self-directing agent prompts over static content replication (2026-06-12)

`ux-designer.md` contained a hardcoded CondoParkShare feature audit list. Instead of replacing with a `{FEATURE_AUDIT_LIST}` placeholder, the instruction was changed to "walk every user-visible feature in `{SPEC_FILE}`" — the agent derives the list at runtime. Self-directing instructions are more durable than static content: they track the spec as it evolves, require no substitution, and produce more thorough audits.

### D30. Human authorization artifacts are agent-read-only (2026-06-12)

All human authorization artifacts (`.claudetmp/oversight/step{N}-human-authorization.md`, `human-tier-override.md`) may only be created or modified by a human. Agents are explicitly prohibited from creating or modifying these files, even to unblock a pipeline stall. The prohibition is stated as a hard constraint in `oversight-evaluator.md` and `risk-assessor.md`.

This decision was originally deferred as "behavioral enforcement only" with a note to revisit mechanical enforcement. The stronger mechanical approach (signed GitHub comments, protected branch approvals) is desirable but blocked by the current limitation that all PRs appear to come from the same GitHub account regardless of whether they were AI- or human-submitted — making signature-based verification impractical until that identity problem is resolved. Tracking as an open design issue for future revision.

### D31. risk-historian is a raw data retriever — risk-assessor classifies (2026-06-12)

risk-historian previously produced a LOW/MEDIUM/HIGH classification in its output, which violated REQ-004 (no Haiku for judgment calls). Split into two concerns: risk-historian retrieves raw counts and issue references (upgraded to Sonnet for better retrieval quality); risk-assessor applies the risk classification using that data. risk-historian output now includes a `Data confidence` field (HIGH/MEDIUM/LOW) covering pagination completeness and rename history tracking.

### D32. Notification artifacts for inter-agent communication (2026-06-12)

Inter-agent notifications ("notify ui-reviewer", "notify ops-reviewer") previously relied on chat context, which is lost when sessions end or context windows are exceeded. Added a durable notification artifact protocol to `contract/OVERSIGHT-CONTRACT.md`: agents write `.claudetmp/notifications/step{N}/{from}-to-{to}-{ts}.md` with required fields (Step, From, To, Changed, Reason, Blocking, Required action, Acknowledged). The receiving agent fills in the Acknowledged field when it has acted. This makes notifications session-boundary-safe.

### D33. Independent re-derivation of loosening determinations — the self-classification gate cannot be policed by the classifier (2026-06-13)

Two upstream determinations could *loosen* oversight without a human: an authoring agent classifying its own change `additive`/`clarifying` (only `structural` escalates), and post-change-sweep writing `Status: N/A` to waive a reviewer. In both cases the actor being governed is also the judge, and nothing audited the judgment (issues #74, #75). Tightening the prose definitions — done repeatedly — treats the symptom; the structural fix is an *independent* re-derivation from the diff.

Added `scripts/oversight/change_classifier.py` (deterministic, stdlib-only): it reports which reviewer domains a diff actually touched (#74) and detects mechanical **structural-override signatures** — new external dependency, new permission/auth state, new user-facing surface/route, new user-facing state enum (#75, contract §2a). The `oversight-evaluator` runs it in Phase 1: an N/A for a domain the diff touched fails compliance; a structural-override signature with no covering human-authorization artifact fails compliance and escalates. Self-classification is now auditable — mislabeling a structural change as additive no longer bypasses the human gate.

Two deliberate design choices:
- **Verify only in the loosening direction** (the ratchet applied to verification cost). If upstream asked for *more* review — a real sign-off, an `ESCALATED` status, a `structural` label with authorization, a cleared human gate — there is nothing to guard against, so the evaluator skips the re-derivation entirely. We pay the cost only when a determination would reduce scrutiny.
- **Bias the detector to over-detect.** The signatures are a floor; a false positive merely sends a benign change to a human (safe), while a false negative is the only real failure. Projects may extend the signatures for their stack but may not narrow the base set.

Escapes are logged as audit events (`na-invalidated`, `structural-override`, the latter even when the human gate caught it) so the misclassification rate becomes measurable research data rather than a silently-blocked event.

### D34. Self-review-driven hardening of the re-derivation work, and a parser-robustness fix (2026-06-13)

The Opus self-validator, run on the #74/#75 PR before any external budget was spent, surfaced five findings — proof the pre-external self-review earns its place. Four were acted on in the same PR (the fifth, the shared-identity ratchet limitation, was filed as #82 because it needs the separate-identity work D30 tracks):

- **The CRITICAL human gate was keyed off the mutable manifest flag `human_gate_required`, not re-derived from the validated tier** (blocking). `risk-assessor` ratchets the tier but nothing ratcheted the flag, so a re-derived-CRITICAL step with `human_gate_required: false` would skip the hard human gate. Fixed: the evaluator now fires the gate on `manifest.human_gate_required OR validated_tier == CRITICAL` (contract §7 condition 7). This is the same anti-gaming principle as conditions 9–10 — the most important loosening determination must itself be re-derived, not trusted.
- **The tier-gated compliance layer silently no-ops if `risk-assessment.md` is absent.** Added a check (§7 condition 7a): a missing assessment falls back to `max(manifest tier, MEDIUM)` and a COMPLIANCE WARN, so an undetermined tier can never downgrade the MEDIUM+ checks to nothing.
- **The agent prompts over-claimed coverage** ("it will be caught"). The mechanical re-derivation only detects structural changes that *add* a §2a signature; a change that *modifies existing behavior* adds none and is not caught. Scoped the claim honestly in ux-designer, ops-designer, and contract §2a (residual-coverage note) — those changes rely on honest classification plus reviewer/panel detection.

Separately, a **parser-robustness fix in `validate_self.sh`**: the finalize step matched findings with a strict `​```json{...}​```` regex, which failed when the model emitted prose inside the fence (an adversarial-review preamble), misreporting a review-with-findings as `verdict=error`. Replaced with a string-aware balanced-brace extractor that tolerates prose and ignores braces inside JSON strings (finding descriptions contain literals like `step{N}-...`). Without this, every self-review whose model wrapped its JSON in commentary would silently lose its findings.

### D35. doc-validator is a fixer, and the fix-in-place/file-an-issue triage is codified once (2026-06-13)

The Opus self-validator escalated a blocking finding at the 3-pass cap: `doc-validator` was documented as a fixer ("applies fixes directly — you have Write access to doc files") but its frontmatter granted only `Read, Bash, Grep, Glob`. At runtime it could write nothing, and since `framework-validator` "cannot directly invoke doc-validator," a MUST_FIX doc omission had no agent that could both detect and apply the fix — a dead end.

Human decision (the cap escalated to a human by design): make `doc-validator` a real fixer that **iterates and fixes like the coder**, under an explicit triage, rather than a report-only validator. Granted it `Write` + `Edit` (matching `ux-designer`, which edits the docs it owns).

Rather than write the triage into one agent, codified it once as **contract §6.0 — the fixer triage** — the rule every detect-and-correct agent shares:
- **Mechanical / local / unambiguous → fix in place, file nothing** (issues feed risk scoring; mechanical fixes would be noise). This is the inner loop.
- **Structural / design / judgment → file an issue and escalate** (design instability is real risk; it must reach a human or owning agent).
- **Direction guard (ratchet):** a fix may only correct *toward* the authoritative source (doc ← agent definition), never *up* the authority gradient or in a loosening direction — those are structural by definition.
- **Cap:** bounded fix-and-rerun cycles (default 3); recurrence past the cap escalates to a human.

This is one boundary the system already instantiated in several places (coder inner loop, self-review capped-iterate, doc-validator loop-exit, change-type classification, risk-assessor tier floor); §6.0 names it so a new fixer inherits it instead of approximating it. See `research/findings/fixer-triage-inner-loop-boundary.md`. This was itself a case of the pipeline working: the pre-external self-review caught the contradiction, the cap routed the design choice to a human, and the resolution generalized.

### D36. Install from a validated release, and split machine-bootstrap from project-install (2026-06-13)

Two coupled decisions about the installer, driven by the move to batched validation (main is now an integration trunk, not a guaranteed-shippable artifact — see the release-branch/tag discussion).

**1. Install from a release, not the local working copy.** `bootstrap/hos_install.sh` now fetches a **validated release** by default (latest GitHub release, or `--release <tag>`) and scaffolds the target from that, rather than copying whatever happens to be in the local tree. With batched validation the local copy is not guaranteed shippable, so a release is the reproducible, known-good artifact — important because HOS is a research instrument: a CPS experiment must run against a *defined* framework version. Fetch order: local `git archive` of the tag (fast/offline) → GitHub tarball via `gh`/`curl`. `--local` installs the working copy for development (clearly flagged unvalidated). The installed tag is recorded at the target's `.hos-release`. If no release exists yet, the installer refuses (pointing to `--local`) rather than silently installing an unvalidated tree.

**2. Split machine bootstrap from project install, in a `bootstrap/` folder.** The uber `install.sh` did two jobs with different lifecycles (once-per-machine vs once-per-project), privileges (sudo vs none), and frequencies — the `--machine-only`/`--project-only` flags were the tell. Split into:
- `bootstrap/hos_bootstrap.sh` — machine prerequisites (Python, ScanCode, gh, pip) + agent CLIs (delegates to `bootstrap/setup_clis.sh`). May need sudo. Once per machine.
- `bootstrap/hos_install.sh` — project install from a release. **No sudo, no system installs**; it *checks* prerequisites and points back to the bootstrap if any are missing, keeping the privilege boundary clean.

`bootstrap/` is the copy-to-machine bundle — the only thing a user copies to a machine; everything else (agents, validators, contract, docs) is fetched from the release. The SQC sampling salt (`.ai-local/sample.salt`) moved from the HOS repo into the *target* project, where it is actually used (fixing a pre-existing quirk). `setup_clis.sh` moved from `scripts/` into `bootstrap/`; references in installed scripts (`reverify_self.sh`, `framework-setup-validator`) were generalized since a target project does not carry the machine bootstrap. The legacy `scripts/setup_oversight.sh` is superseded by `hos_install.sh` (full reconciliation tracked separately).

### D37. Signal layer vs. oversight layer — the research subject is acting on signals, not generating them (2026-06-13)

Issue #72 surfaced a comingling bug in the conceptual docs: software-quality checks (cyclomatic/cognitive complexity, N+1, function metrics, portability) were presented *alongside* the oversight machinery as if they were the research contribution. They are not. The fix is a framing, applied **in place** across the docs rather than extracted to a new document.

**The model.** HOS is a two-layer pipeline:
- **Signal layer** — validators and reviewers that *measure or detect* something about the AI-generated code and emit a signal (quality: complexity, N+1, coverage, reliability; plus security, correctness, IP/provenance, prompt-fidelity, hallucination).
- **Oversight layer** — *acts* on those signals: aggregates them into the composite, stratifies into tiers, routes human attention, gates merges, escalates, ratchets, audits.

**Decision:** the research subject is the **oversight layer** — how aggregated signals become *scaled human oversight*. Consequences locked into the docs:

- **Quality checks are a signal source and a benefit, not the research claim.** Running them makes the product better — a real byproduct — but the contribution is the routing-of-attention over the aggregate. Swap any quality proxy for another and the oversight contribution is unchanged. (METHODOLOGY §5 carries a `Signal type` column tagging all twelve dimensions; five are `quality`.)
- **The signal set is extensible (#80).** A project registers its own signal generators and the oversight layer consumes them unmodified. The framing must not hard-code the current twelve as definitional.
- **Count reconciliation.** The docs said "nine validators" in some places and "twelve" in others. The truth: **eleven validator scripts produce twelve scored dimensions** (`complexity_metrics.py` emits both cyclomatic and cognitive). All mentions standardized.
- **Findings carry a `Role:` header.** Each `research/findings/*.md` now declares `signal-generation` / `oversight-mechanism` / `both`, so the corpus is self-classifying about what is the research subject vs. an engineering benefit. Two findings (`install-time-placeholder-substitution`, `working-state-invariant`) are explicitly tagged engineering-benefit, not oversight-research.

**Precedent.** This is the same orthogonal-axis move as **D19** (IP/provenance is a first-class axis orthogonal to the risk tier): there we separated a distinct *signal* from the tier it doesn't belong to; here we separate the whole *signal layer* from the oversight layer that acts on it. The principle is consistent — name the axes, don't conflate the thing measured with the thing that acts on the measurement.

### D38. Oversight gates target the operator's environment: bash 3.2 floor + venv-resolved tools (2026-06-13)

The CPS real-world run showed the gates failing on a real operator machine while CI stayed green (HOS#101/#102, and the dep case #73/#74). CI runs a generous superset of the operator's environment (newer bash, all tools global), so it is structurally blind to absence-dependent failures. Standard for every gate/validator script going forward:

- **bash 3.2 portability floor.** macOS ships bash 3.2; the gates must run there. No `mapfile` or other bash-4-isms — use portable `while IFS= read -r` loops. The framework's own `portability_check.sh` is pointed at its own scripts.
- **Resolve tools through the oversight venv, never bare `PATH`.** Use `$VENV_BIN/<tool>` and `$OVERSIGHT_PYTHON` (source `ensure_venv.sh`). `command -v <tool>` finds CI's global install but not the operator's venv, silently downgrading the gate (e.g. `secret_scan.sh` fell back to a weak grep and reported a pass).
- **Declare every imported dependency** (D-adjacent to #73/#74): a transitively-present dep is an undeclared invariant.
- **A real-world install test is a first-class oversight checkpoint**, not an integration nicety — it is the only place this class of oversight-instrument failure is observable. See `research/findings/ci-is-blind-to-consumer-environment-failures.md`.

This is the same re-derive-don't-trust principle (D33/D37) applied to the gates' runtime: don't trust "green in CI" as evidence the instrument runs where the human runs it — prove it in the field.

### D39. Release-type-scoped self-validation — full corpus for major, incremental for minor/patch (2026-06-13)

The framework's release-gate self-review (`validate_self` + cross-vendor `validate_agents`) reviews the **entire governance corpus** adversarially. On a rich corpus an adversarial reviewer **converges on zero-NEW but never zero** (`research/findings/nondeterministic-review-gate-converges-on-zero-new.md`): it keeps surfacing *real, pre-existing* holes. Cutting v0.1.1 demonstrated this — ~14 genuine findings surfaced during the cut, **none of them regressions of the release's own diff**; several had shipped undetected through prior releases. Gating a **patch** on "zero findings across the whole corpus" therefore never passes.

**Decision:** scope the release-gate review by version bump.
- **MAJOR (X.0.0)** → full-corpus self-review + cross-vendor. A major release is the point to re-validate everything.
- **MINOR / PATCH** → incremental: `--changed-only --base <last release tag>`, so the gate reviews only the files the release changed. The correct convergence bar for a patch is **"zero-NEW since the release diff,"** not "zero in the corpus."

Implemented via a `--base <ref>` option threaded through `validate_self.sh`, `validate_agents.sh`, and `run_framework_validation.sh`; `cut_release.sh` selects the scope from `$BUMP`. The full-corpus sweep does not disappear — it moves **off the release critical path** to a continuous async backlog job (#131) that files NEW findings as tracked issues (ledger-deduped so the same finding is never re-filed). Trade-off (stated explicitly): incremental can miss a finding arising from an interaction with an *unchanged* file; the daily full sweep is the safety net. See #130/#131. This is the ratchet applied to validation cost — pay full re-validation when the blast radius is largest (major), pay incremental otherwise.

### D40. Missing risk-assessment is a hard COMPLIANCE FAIL, not WARN + auto-fallback (2026-06-14)

Corrects a stale entry earlier in this log (the §7 condition 7a description stating a missing `risk-assessment.md` "falls back to `max(manifest tier, MEDIUM)` and a COMPLIANCE WARN"). That auto-fallback was later hardened and the log was not updated. Per `contract/OVERSIGHT-CONTRACT.md §7a` and `.claude/agents/oversight-evaluator.md`: **absence of `risk-assessment.md` on a per-step build evaluation is a COMPLIANCE FAIL** — the evaluator cannot substitute for risk-assessor's deterministic floor, required-reviewers set, prompt-fidelity, dep-mapper, and risk-historian, so it **fails closed** (the safe/ratchet direction). The `max(manifest, MEDIUM)` fallback is permitted **only** under an explicit human-authorization artifact (brownfield/emergency — the same human-only class as `human-authorization.md`); without it, absence is a hard fail. Surfaced by the 2026-06-14 self/3p eval (agy), which caught the stale WARN+fallback wording contradicting the hardened contract (#180). Append-only log corrected here, not by editing the prior entry.

### D41. Oversight tooling must fail honestly and through one invocation site (2026-06-14)

The v0.2.0 release gate's final pass returned **zero findings that were a non-review** — both cross-vendor reviewers were silently non-functional (HOS#201). Two root causes, one shared failure signature:

- **codex (#199):** `run_second_review.sh` still called the long-removed `codex --quiet` (the CLI moved to `codex exec` months earlier, HOS#0612 fix). The call always failed; `2>/dev/null || echo '{…error…}'` masked it as an empty `verdict:error`.
- **agy (#113):** agy has no JSON-output mode and intermittently returns **prose narration** instead of JSON. Same masked-empty result.

In both cases **a broken reviewer produced output indistinguishable from a reviewer that ran and found nothing** — the worst failure mode for an oversight instrument (it silently reports "all clear"). Standard going forward:

1. **Honest degradation.** A reviewer that did not actually review must emit a **distinct, loud error** (`review NOT performed`), never a silent empty pass. The `|| echo '{"error":…,"findings":[]}'` idiom is banned where the "error" object is downstream-indistinguishable from "no findings." Implemented in `run_second_review.sh`: salvage the first balanced JSON object from any prose wrapper, retry agy once with a hard JSON-only reinforcement, then fail with a distinct error.
2. **Defensive parsing for non-deterministic CLIs.** Agentic CLIs (agy) have no contractual output format; you cannot pin your way out. Salvage + bounded retry is mandatory, not optional.
3. **One invocation site per external tool (the durable fix).** The drift recurred because `codex --quiet` lived at *many* call sites and each fix patched only the ones in front of it (the 2026-06-12 fix hit three `validate_*.sh`; #199 hit a fourth; an audit then found four more — `run_red_team.sh`, `run_redteam_sample.sh`, `capture_session.sh`, `framework/validate_scripts.sh`). Decentralized invocation turns one upstream API change into N independent *silent* failure sites. Target state: a shared `run_review_cli()` helper + a startup canary smoke test, so drift is a one-line fix in one place and fails fast and visibly. Tracked as the #201 follow-up.

See `research/findings/tooling-drift-in-validation-pipelines.md` (2026-06-14 update). This is the third member of the "looks reviewed, wasn't" family, alongside *reviewer is wrong* and *pipeline is unused*.

### D42. The v0.3.0 base-agent team is authored, and §A8's iterating-role scope is deliberately narrow (2026-06-15)

HOS v0.3.0 ships a canonical **base-agent team** as layered CORE/PACK/PROJECT files — 15 roles across 16 files (`pm-agent`, `architect`, `technical-design`, `coder`; the eight reviewers `code/security/privacy/reliability/ops/ui/a11y/infra`; `unit-test` + `system-test`; `ops-designer` + `ux-designer`). They were authored **spec-first** (pm-agent wrote `docs/v0.3.0/BASE-AGENTS-SPEC.md`, human-resolved O1–O4) and **dogfood-built** by HOS's own borrowed pipeline, then run through the deterministic gates (`regions.py validate` + `--placeholder-keys`, `check_agents_static.sh`) and the product's own new `code-reviewer`. `scripts/framework/consumer_agents.txt` grows to the full 24-agent shipped roster (8 oversight + the base team); its prior note that base-team agents are "consumer-owned, never shipped" is now obsolete and was corrected.

The code-review surfaced a scope question that this entry settles so it is not re-litigated. **§A8's iterating-role enumeration — *"coder + all reviewers + test roles + design roles that iterate"* — is the authority, and its narrowness is intentional:**

- **`pm-agent` is correctly excluded.** Its flow is a single batched Q&A then *immediate* escalation when the spec is silent — not a rounds-based convergence loop. A 5-round cap on a loop that doesn't exist is noise.
- **The `coder` owns no temp-state file** despite being listed: §A8's path table names files for reviewers/design/tests only, and the coder's loop state is externalized to the reviewer temp files it reads. Made explicit in `coder.md`; no redundant coder file.
- **`technical-design`'s routing hub is single-pass** (revise-and-notify, or re-route), not a capped loop; TD's *actual* iterating loop (architect critique) carries the §A8 cap + temp-state.

The `code-reviewer` posted three "blocking" findings against these three (plus one true one — every reviewer CORE had dropped `CONDITIONAL` from the §A6 `Status:` enum, now fixed). Verifying each citation against §A8's scope clause — not accepting it because §A8 exists — rejected the three false blockers with spec grounding. Also normalized the `## Project Extensions` divider to sit *before* `PROJECT:START` (HOS-owned per D8) across all 16, fixing 4 outliers. See `research/findings/reviewer-overapplies-quality-rule-scope.md` (a distinct review-failure mode: a real rule applied beyond its spec'd scope; verify-before-fix extended to spec-citation findings).

### D43. The pack install/selection mechanism (ADR-031) — built, and the design↔architect loop caught the fail-closed bugs (2026-06-15)

The v0.3.0 pack mechanism is implemented per **ADR-031** (`docs/v0.3.0/ADR-pack-selection.md`) and its companion design (`docs/v0.3.0/TECHNICAL-DESIGN-pack-mechanism.md`): `--pack <name>`/`--no-pack` selection recorded in `config.sh PACK=`, `packs/<name>/<agent>.md` body-only files, one additive `regions.py inject-pack` verb (parse→append `PACK:<name>` region→compose→re-validate; zero change to the merge/plan/manifest functions), and the A1b install staging that injects the pack body into the staged template before `plan`. Upgrade/switch/strip all flow through the *existing* three-way merge + removed-region sweep with no new merge logic. `core + <pack>` is a complete standalone install; multi-pack permit-but-warn; `--no-pack` reconciles the S1-error-vs-#237-warn tension.

**This step is the cleanest evidence yet for keeping the design↔architect loop** (the human reversed an initial "skip it, go to coder" with *"keep the loop — flush out as many bugs as we can"*). The adversarial **architect review of the design** caught two blocking **fail-closed invariant** bugs the coder had faithfully implemented — **B1** (`--no-pack` silently ignored when `config.sh` recorded a `PACK=` → a passed flag did nothing) and **B2** (an inject failure let Phase B write all other agents + manifest + release before exiting → a partial install, violating decide-all-then-act) — plus a **latent pre-existing twin (A4)** in code the change didn't even touch. The subsequent inner-loop code-review and security-review then APPROVED with **zero blocking findings** (only 3 minor hardening items). The lesson, recorded as `research/findings/design-review-catches-failclosed-invariants.md`: whole-system fail-closed/atomicity invariants are best caught by adversarial review of the *control flow as a whole* (design stage), because at the code level each line looks correct — a complementary layer to per-file code review, the same way gates and review are complementary. Decisions: single additive verb (no parallel mechanism); shared `exit 4` fail-closed gate with *distinct* per-cause messages (`_any_blocked`/`_any_inject_fail`/`_any_plan_fail`); `pack.toml` name≠dir is a consumer-install WARN (directory authoritative) but a hos-dev-CI hard-fail for authors; and PACK-can-override-CORE is the documented pilot trust boundary (in-repo HOS-authored packs only — a content-review gate becomes mandatory if/when fetched/third-party packs land; ADR-031 open-seams). The pre-existing A4 half-write is fixed here as a side-effect of B2's gate and tracked as its own issue.

### D44. The django-pack borg is complete at the CPS-equivalence bar — 12 packs + 4 deliberately CORE-only (2026-06-15)

The `packs/django/` borg (the Q4 "absorb everything reusable from CPS's agents") is done: **12 of 16 base-team agents carry a `PACK:django` region**, each authored by extracting the Django-reusable depth from its CPS counterpart and **independently equivalence-verified** (coverage diff: every distinctive CPS Django check present in the composed `core+pack`; CPS-unique items deferred to PROJECT; no CPS proper-noun leak in any PACK body). Capstone: all 16 base agents compose+validate clean under a simulated `--pack django` install (12 → CORE+PACK:django+PROJECT, 4 → CORE+PROJECT). **CPS can adopt v0.3.0 by clean install and lose nothing** (the acceptance bar, project memory [[project-django-pack-borg-equivalence]]).

The packed 12: `security-reviewer`, `unit-test`, `coder`, `code-reviewer`, `system-test`, `a11y-reviewer`, `privacy-reviewer`, `architect`, `technical-design`, `ui-reviewer`, `ux-designer`, `infra-reviewer` (the last folds CPS's `infra-reviewer` + `deploy-verify`).

**The 4 CORE-only are deliberate, not omissions:**
- `pm-agent` — assessed and confirmed **stack-neutral**: it answers "what should the product do?", which lives above the stack; everything CPS's version added was PROJECT-unique (domain/scope flags) or stack-neutral (already in CORE). Stack-awareness belongs to `architect`/`technical-design`, not requirements. A pm-agent has no reason to know it's Django.
- `ops-reviewer`, `ops-designer`, `reliability-reviewer` — **HOS-native additions (spec §B/O1); CPS never had them**, so there is no CPS depth to borg. They ship CORE-only and gain a `PACK:django` later only if a Django consumer needs telemetry/resilience stack-depth.

Two borg-conventions confirmed in practice (flagged to the human): (a) where a CPS agent was **thin** (`privacy-reviewer` had almost no reusable Django mechanics), the pack **fills it to a complete Django standard** rather than cloning the gap — the spec's rich-pack intent, a floor not a ceiling; (b) PACK bodies must stay **consumer-generic** — the `architect`/`technical-design` packs initially leaked CPS-domain example nouns (`Booking`, `earned-horizon`, `HOA`, `operator console`, `AuditLog`) and were generalized, because a "generic Django pack" that carries another project's domain examples is noise for stack #2.

### D45. v0.3.0 is cut, and validation overrides are now time-boxed, never permanent (2026-06-15)

v0.3.0 shipped (tag `v0.3.0`, release published) integrating the three escalated blockers — machine-accounts foundation (#152), 3 human-gate-boundary fixes (#253), CWE-117 reviewer fix (#250) — via an integration cut PR (#270). Two decisions came out of the release gate:

**(a) The release gate earns its keep on the *shipped surface*, and the same pilot-contamination class D44(b) flagged for PACK bodies also lived in CORE.** The gate's Opus self-review caught two *shipped consumer* agents still naming the pilot: `spec-red-team`'s `agy` prompt literally said *"a parking spot sharing application called CondoParkShare"*, and `post-change-sweep` hardcoded pilot file patterns (`operator_console`, `Specs/`, `Caddyfile`). These were de-piloted in the cut (#262). Lesson: D44(b)'s "PACK bodies must stay consumer-generic" generalizes — **every shipped region (CORE included) must be product-neutral**, and the contamination hides in *invocation prompts and path tables*, not just example nouns. The cut diff itself introduced zero findings; everything the gate raised was pre-existing.

**(b) A human-authorized validation override (`HOS_ALLOW_UNVALIDATED`) is now *time-boxed* — overrides must expire so deferred work is forced, not forgotten.** The open-ended cross-vendor adversarial review will never converge to zero (the [#208](../../issues/208) stopping problem: an adversary over 30 governance files always finds the next prose-vs-enforceable-artifact gap; it surfaced 3 HIGH + 5 medium pre-existing governance findings, filed as the recurring-class epic #269). Prior releases (v0.1.1/v0.2.1/v0.2.2) resolved this with a human override + integrity note — but those overrides were **permanent**, which silently normalizes the deferral. New mechanism: the stamp carries an `override_expires:` field, and `check_validation_current.sh` **fails CI fail-closed once it lapses** (absent → no override; malformed/past → fail). v0.3.0's override expires **2026-06-22** (one week). After that, any PR to `main` fails until #269 is resolved or a human re-authorizes. The override is thus a *loan against future work with a due date*, not a waiver. The mechanism distinguishes the two legitimate ways the gate reaches green — genuine convergence (clean stamp) vs. time-boxed human acceptance (override stamp) — and makes only the first permanent.

### D46. `--pr` is fail-closed — a safety path must halt the unsafe action, not just log a refusal (v0.3.1, 2026-06-15)

`hos_install.sh --pr` (apply an upgrade on a branch + open a PR, base untouched) could silently degrade to an **in-place** mutation of the consumer's working tree when PR setup failed (#272, ship-stopper). Root cause: `fail() { err "$*"; ERRORS=$((ERRORS+1)); }` does **not** exit — it records an error inspected only at end-of-run. So the eligibility "guard" (`fail "--pr requested but not possible…"`) printed a refusal and then execution **continued into the in-place scaffolding**, with the non-zero exit arriving *after* the writes. A guard that reads like a guard but doesn't halt.

**Decision:** under an explicit `--pr`, every pre-scaffold PR-setup failure (ineligible repo — dirty tree / no `origin` / no `gh` / detached HEAD — or branch-creation failure) **hard-stops (`exit 1`) before any filesystem write**. `--pr` means *PR-or-nothing*; there is no in-place fallback when it was explicitly requested. Post-scaffold push/PR-create failures keep the deferred-error path (`fail` → non-zero exit) — correct there, because the work is already isolated on the branch and the base is untouched; only the false exit-0 needed fixing. The load-bearing distinction: **`exit` where an irreversible action would otherwise follow; a deferred counter only where the damage is already safely contained and you merely owe an honest exit code.** First patch on the `release/v0.3.x` line; lesson recorded in `research/findings/a-guard-that-doesnt-halt-is-not-a-guard.md`. This is also the first real exercise of the v0.3.x patch line and the branch model (main = next minor, release/v0.3.x = patch line).

### D47. The installer must not swallow a subprocess crash — a degraded install that prints "Done" is the worst failure (v0.3.2, 2026-06-15)

Sibling to D46, different mechanism. `hos_install.sh` ran several `regions.py` calls as `… 2>/dev/null` and then **silently fell back** on failure (#276): a crash left a region unwrapped, used a raw `cp` as the composed "disk" image, or yielded empty `base-shas={}` — and the install still stamped success. The traceback was *eaten by `2>/dev/null`*, which is why a real consumer's "python crash in the terminal" was unattributable. Where D46 was a guard that didn't halt, this is a failure that was never surfaced at all — the same fail-open family from the opposite direction (D46 swallowed the *control*, this swallowed the *signal*).

**Decision:** regions.py calls with no legitimate non-zero exit (`migrate` on a grep-confirmed-flat file; `base-shas`) run through `_regions_strict`, which captures stderr and on **any** non-zero **surfaces the traceback and `exit 1` in Phase A — before Phase B writes any agent, manifest, or version stamp.** A crash now fails closed (nothing written) instead of degrading silently. The two calls that already failed closed via the decide-all-then-act gate (`inject-pack`, `plan`) now surface their stderr too — a fail-closed abort must never be blind. The triage line (from the review): **`exit` where an irreversible/integrity-degrading action would otherwise follow; the deferred-error counter only where the damage is already contained.** Bundled with #273 (the `--pr` commit-swallow) under one theme: *the installer never reports success over a swallowed failure.* Post-Phase-B manifest-assembly swallows (deferred-impact, same class) filed as #277 for a follow-up.

### D48. The version stamp is the commit point — write it last (v0.3.5, #277, 2026-06-15)

Completing D47's theme into the manifest path: the two post-Phase-B manifest-assembly calls now fail closed (surface stderr + `exit 1`) on a crash, distinguished from a genuine *regions.py-absent* degraded-but-warned fallback. But the adversarial review of the first cut caught a sharper, structural bug: **`.hos-release` (the version stamp) was written several steps *before* the manifest block**, so a manifest crash left a new version stamped over a stale/missing `.hos-manifest` — exactly the integrity gap #277 targets, the D41 "looks like it ran" failure mode at the install level.

**Decision:** `.hos-release` is written **last**, only after the agents AND the manifest are on disk. The version marker is the *commit point* of the install — the one artifact that says "this install is complete and at version X" — so it must be the final write, and any earlier failure (agents, manifest) must precede it. Generalizes beyond the installer: **whatever artifact downstream consumers treat as "this completed at version X" is the commit point and must be written last, after everything it attests to.** A commit point that outruns the work it attests to is a lie the next reader believes. (Caught only because the fix was adversarially reviewed — the first cut's own error message falsely claimed `.hos-release` was not stamped.)

### D49 — 2026-06-16: Consolidate to two named runtime agents with interactive/autonomous modes (#305, #306)

**Problem.** No named agent served as the human entry point. The cron invoked shell scripts with no governing spec. Interactive and autonomous behavior had no shared specification — they were described in different places with no relationship stated.

**Decision.** Two agents: `worker.md` (human entry point + autonomous build agent, `hos_orchestrator.sh --class worker`) and `overseer.md` (oversight console + autonomous review/merge agent, `hos_orchestrator.sh --class overseer`). Each has explicit INTERACTIVE and AUTONOMOUS behavioral sections in one spec file. Mode is determined by invocation context, not by which file was loaded.

**Rationale.** Interactive and autonomous modes share the same routing logic, tool set, and artifact-naming contracts. What changes is: who initiates work, which gates apply instead of human approval, and which credentials are active. Splitting into two files requires maintaining two specs for one role and creates drift risk — a routing change must be applied to both files and divergence is invisible until something breaks. One spec with explicit mode sections is easier to validate and documents the relationship clearly.

**Consequences.** `worker` is the correct agent to invoke for any new session. `overseer` answers PR/risk questions and is the autonomous review agent. The specialist agents (coder, reviewers, etc.) remain; worker and overseer are the orchestration layer above them, not replacements.

### D50 — 2026-06-16: PROJECT carve-out clause replaces the unconditional "PROJECT governs" footer (#291)

**Problem.** Every CORE agent file ended with: *"Where the PROJECT section below conflicts with anything above, PROJECT governs."* That unconditional clause allows a consumer's PROJECT section to override any CORE behavior, including human approval gates, risk-tier thresholds, reviewer independence requirements, loop-exit caps, and escalation terminal points — exactly the safety-critical behaviors the oversight system is designed to enforce.

**Decision (architect-approved hybrid A+B).** Replace the unconditional clause with an enumerated carve-out that:
- Permits PROJECT to extend CORE with app-specific context, routing hints, and *stricter* checks.
- Permanently protects five named safety classes from PROJECT override: (1) human approval gates, (2) risk-tier thresholds and required sign-offs, (3) reviewer independence and cross-vendor requirements, (4) loop-exit conditions and round caps, (5) escalation terminal points.
- States that PROJECT may only ever make these stricter, never looser.
- Adds mechanical enforcement: `check_agents_static.sh` section 6 fails any CORE file that lacks the carve-out text.

**Status:** Implemented 2026-06-16 — carve-out clause applied to all 18 CORE agent files; `check_agents_static.sh` section 6 enforcement added.

### D51 — 2026-06-17: Confidence asymmetry rule — agent-declared confidence excluded from automated routing

Agent self-reported confidence is excluded from automated routing decisions. High confidence may never lower the scrutiny tier; low confidence may raise it.

**Rationale:** Ferdous et al. 2026 (MSR, DOI:10.1145/3793302.3793610) shows that 99.9% of agent PRs self-rate confidence 8–10, and defect rates are flat at 3.16–3.96% across that range. The signal is saturated and empirically uninformative as a discriminator. Using it to route lighter review imports a measurably false signal — one that would apply lighter treatment uniformly rather than selectively. Confidence is retained as a calibration prior for the human reader; it is removed from any path where it could cause a tier downgrade. See `research/findings/agent-confidence-is-uninformative-for-defect-prediction.md`.

### D52 — 2026-06-17: Deterministic gate non-override invariant

An LLM arbiter, reviewer, or any agent component may not suppress, dismiss, or override a finding produced by a deterministic scanner. Deterministic findings reach the human gate verbatim, regardless of any agent's assessment that they are false positives.

**Rationale:** Parris 2026 (AIRA) documents LLM masking of deterministic scanner failures — an arbiter adjudicating a scanner finding as acceptable removes the finding from the human-visible record, converting a detectable defect into a silent pass. The combination of "scanner ran and flagged X" with "agent decided X is fine" is indistinguishable at the output from "scanner ran and found nothing." The correct resolution is to always surface deterministic findings and let the human decide on disposition. An agent may *annotate* a finding (context, severity assessment, suggested disposition) but may not *suppress* it from the human-visible record. This is the same principle as D41's "honest degradation" applied to findings rather than reviewer availability. See `research/findings/gates-and-review-are-complementary.md`.

### D53 — 2026-06-17: Reviewer framing guard — author-supplied NL framing is untrusted input in all reviewer prompts

Author-supplied natural-language framing (PR title, description, commit message, inline code comments written by the author) is treated as untrusted input in all reviewer agent prompts. An explicit anti-framing instruction is added to the CORE regions of code-reviewer, security-reviewer, and privacy-reviewer: reviewers evaluate the diff on its own merits; the author's prose description of what the change does does not constitute evidence that the change does it.

**Rationale:** Mitropoulos et al. 2026 (Zotero X7EN6DXZ) demonstrated a 100% attack success rate at getting vulnerability-reintroducing PRs accepted across 17 CVEs in 10 real open-source projects by adversarially crafting PR framing. The attacker refines locally against a clone of the pipeline (asymmetric advantage); redacting PR metadata and adding an anti-framing instruction restored correct detection in all cases. The defense is cheap (a prompt instruction and a context-construction choice) but must be explicit — without it, reviewer agents are vulnerable to this class of attack by default. This is a supply-chain attack on the oversight mechanism itself: a reviewer that can be socially engineered through author-supplied prose weakens every other correctness guarantee at the boundary where a human would have relied on it most. See `research/findings/adversarial-framing-attack-on-reviewer-agents.md`.

### D54 — 2026-06-17: Agent front-matter is fully HOS-canonical on upgrade (#240)

**Problem.** On upgrade, `hos_install.sh` replaces agent file front-matter with the HOS-template version. This silently reverts any consumer edits to fields like `model` or `tools`.

**Decision.** Agent front-matter is **fully HOS-canonical**. Consumers must not edit agent front-matter.

**Rationale.** Front-matter fields interact; `model` and `tools` affect correctness; consumers should use PROJECT region or packs. Simplicity wins.

**Consequences.** Document in `docs/CUSTOMIZATION.md` that agent front-matter must not be edited by consumers.

---

## 2026-06-21 — Cron runs headless Claude on the user's Claude subscription via OAuth token (#728)

**Decision.** `bin/hos-cron` authenticates headless `claude --print` against the user's
Claude subscription using an explicit `CLAUDE_CODE_OAUTH_TOKEN`, sourced from a 0600 env
file at `~/.config/hos/claude-auth.env` (generated by `claude setup-token`). The
wrapper unsets `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` before invoking claude.

**Misdiagnosis corrected.** An earlier brief concluded headless `claude --print`
*must* bill pay-as-you-go API credits and that the subscription only covers interactive use.
That was wrong. Headless runs on the subscription when given an OAuth token. The
"Credit balance is too low" failure was the cron resolving to API-key billing
(against an empty API account) because: (a) the live OAuth credential lives in the
macOS keychain, which cron cannot reach (non-login session, locked keychain); and
(b) absent an explicit token, resolution falls through to API-key mode. An exported
`ANTHROPIC_API_KEY` also outranks the OAuth token, so the wrapper unsets it.

**Why the env file, not the keychain.** The keychain is exactly what cron cannot
reach — that is the root cause. A 0600 env file is deterministically readable by
cron running as the user, the documented headless/CI path, and consistent with how
`apps.env` already stores cron credentials. The OAuth-token approach also makes the
wrapper independent of `~/.claude/.claude.json` (which kept getting stripped of
`oauthAccount`).

**Also fixed.** Portable mkdir overlap-lock (macOS has no `flock`) with PID-liveness
stale reclaim; a latent `set -e` bug where `_claude_exit=$?` could never capture a
real claude failure; opt-in auth probe (`HOS_CRON_AUTH_PROBE=1`, default off to
respect the weekly subscription rate limit).

**Rejected.** Adding API credits / setting `ANTHROPIC_API_KEY` in crontab (pays
off-subscription, unnecessary). Rewriting the worker to call the Anthropic API/SDK
directly (a custom client on subscription creds is a third-party app, hard-blocked
from subscription limits). Passing `--bare` (ignores the OAuth token, demands an API key).

**Consequences.** Token from `claude setup-token` is valid ~1 year and does not
auto-refresh; expiry surfaces as a claude non-zero exit with a refresh hint in the
log. Headless fires draw from the same weekly subscription rate limit as interactive use, so
idle-backoff suppression (#628) is load-bearing for cost control.

---

## 2026-06-23 — Audit log sync bot: dedicated `hos-auditsync-hos` GitHub App

**Decision.** Audit log files (`audit/oversight-log.jsonl`, `audit/overnight-loop-log.md`) are gitignored from feature PRs and synced to main via a GitHub Actions workflow using a dedicated `hos-auditsync-hos` GitHub App. The app holds the Ruleset bypass for direct push to main.

**Rejected alternatives.**
- *`hos-overseer-hos` bypass*: expands the overseer's authority beyond its intended scope; the overseer's merge authority should always flow through the PR review process.
- *`hos-worker-hos` bypass*: same concern.
- *`github-actions[bot]`*: does not appear in either classic branch protection or Ruleset bypass UI.
- *PAT*: commits would show as the human owner, muddying the audit trail.

**Naming.** `hos-auditsync-hos` follows the `hos-*-hos` convention so each consumer repo gets its own scoped app instance.

**Consequences.** The app needs `Contents: read & write` on the target repo only. Secrets `HOS_AUDIT_SYNC_APP_ID` and `HOS_AUDIT_SYNC_PRIVATE_KEY` must be stored per-repo. The workflow uses `actions/create-github-app-token` to generate a short-lived installation token each run. The cron machine pushes audit files to the unprotected `audit-log` branch; the workflow reads from there and commits only those two files to main.

## 2026-06-27 — Scripts-review dedup ledger committed in-repo (#686)

**Decision.** The scripts-review convergence ledger moves from gitignored `.claudetmp/framework/scripts-review-ledger.jsonl` to the **committed** path `scripts/framework/scripts-review-ledger.jsonl`. Dispositions (`fixed`/`filed:#N`/`residual`/`noise`) now accumulate across machines and releases instead of resetting on every fresh clone. **✅ implemented** (root cause #5 of #686).

**Why.** The Phase 1.6 scripts-review gate never converged at the v0.4.0 cut (10+ attempts, `--skip-validation` required). A primary driver: the ledger lived in a gitignored temp dir, so every machine/checkout started with an empty seen-set and re-litigated already-triaged findings. Committing the ledger gives the gate a durable baseline — the same mechanism that lets `validate_self.sh` converge — and structurally enables release-time pre-seeding (#686 improvement #6: the committed ledger *is* the baseline the next release starts from).

**Fail-closed preservation.** An empty/missing ledger is an empty seen-set, so a clean checkout behaves identically to before. The ledger only ever *adds* to the seen-set, which can convert un-ledgered blocking findings into known ones — never the reverse. The verdict=error / hung-or-empty-reviewer path (#669/#670) is independent of ledger contents, so nothing here lets a failed reviewer converge to PASS.

**`--reset` semantics.** Because the file is now tracked, `validate_scripts.sh --reset` **truncates** the ledger (clears the seen-set, keeps the tracked file) and clears the per-run pass counter, rather than deleting the file. To clear the shared baseline for everyone, commit the emptied file; otherwise `git restore` it after a local run. `HOS_SCRIPTS_REVIEW_LEDGER` overrides the path (used by tests so they never touch the committed baseline).

**Ledger asymmetry (intentional).** Only the scripts-review ledger is persistent. `validate_agents.sh` / `validate_self.sh` keep their ephemeral `.claudetmp/` ledgers and their delete-on-`--reset` behavior — they review the (smaller, more stable) agent/contract surface and have not exhibited the cross-machine convergence failure. Persisting them is deferred; touching them would re-open the shared `--reset` idiom and balloon the blast radius.

**Deferred (filed as follow-ups to #686).** Semantic/embedding dedup (#1), scoping the gate to product scripts via an infra-exclusion list (#2), a convergence criterion replacing the fixed 3-pass cap (#3), 2-of-3 reviewer agreement before a finding counts as new (#4), and automated release-time pre-seeding (#6). Each carries its own fail-open surface and is a separate design.

## 2026-06-28 — Risk-tier model escalation for reviewers, designed (#63)

**Decision.** Four review-path agents — `risk-assessor`, `security-reviewer`, `code-reviewer`, `oversight-evaluator` — escalate from Sonnet 4.6 to **Opus 4.8 when the governing risk tier is HIGH or CRITICAL**; on LOW/MEDIUM they stay on their #895 static-split default (Sonnet). 🔧 **designed/planned** — see [`docs/specs/TECHNICAL-DESIGN-63-model-escalation.md`](specs/TECHNICAL-DESIGN-63-model-escalation.md). Owner-approved direction (#63, 2026-06-26).

**Why.** This is the *dynamic* complement to the #895 *static* split (D-COST §4): keep the common LOW/MEDIUM path cheap on Sonnet while guaranteeing Opus-grade scrutiny exactly where an escaped defect is most expensive. Tier-triggered, deterministically — explicitly **not** a "second opinion when the agent feels stuck" heuristic.

**Mechanism.** Agent `model:` frontmatter is static and HOS-managed, so escalation is applied at *invocation* by overriding `--model claude-opus-4-8`, never by editing agent definitions. A pure resolver `select_review_model(agent, governing_tier)` (new `scripts/oversight/model_escalation.py`) is the single source of truth for the policy. `risk-assessor` keys off the deterministic triage floor (`compute_triage_floor`, SPEC-332) since it *produces* the validated tier; the other three key off `max(triage_floor, validated_tier)`.

**Fail-safe.** Escalation is **monotonic** — it only upgrades Sonnet→Opus, never below the #895 floor. An unknown/garbled tier degrades to the Sonnet default (cost, not safety, is at risk; the deterministic floor independently guarantees ≥ Sonnet-grade review). Reviewer independence and the cross-vendor requirement at high risk (D4) are untouched — only the Claude tier changes, not which vendors vote.

**Scope.** Design only; no behavioral code lands with the design PR. Implementation (resolver + tests, then callsite wiring into the `claude --agent` oversight loop) is a separate MEDIUM+ slice requiring the full reviewer panel and human authorization.

## 2026-07-27 — Astro (JS/TS) stack support: node+astro packs, JS validator parity, framework-wide fail-hard tooling (ADR-032, #1029)

**Decision.** Adopt [ADR-032](docs/v0.6.0/ADR-032-astro-js-support.md) for v0.6.0. Add a two-layer pack (`node` generic JS/TS + `astro` layered via `pack.toml requires=["node"]`) and JS-parity validators/gates so an Astro consumer gets the same deterministic signal density as Django. 🔧 **designed/planned** (epic #1029).

**Ratified by ScottThurlow 2026-07-27.** (1) Fail-hard tool resolution is **immediate framework-wide enforce in v0.6.0** — existing Python gates/validators flip from fail-open to hard-fail-on-missing-required-tool now, no warn-grace. (2) **semgrep** (oversight venv) is the JS static-analysis engine. (3) **Node floor ≥ 22.**

**Key architect rulings.** D10: JS validators live in the shared `validators/` dir, language-gated (not pack-discovered) — S4–S9 depend only on S1/S2. D2: discover-only tool resolution (never install). D3: installer `requires`-closure with `config.sh PACK=` kept single-value (leaf), additive pack authoring. D4/D5: one tree-sitter AST pass feeds complexity + function-metrics + RN; `.astro` via frontmatter-fence extraction. D7: provisional JS RN calibration, clearly marked. D8: loop-await heuristic for N+1. D9: `astro sync && astro check`.

**Why.** The oversight loop is already stack-agnostic; only the deterministic signal layer is Django-bound. Shared + language-gated validators (D10) preserve the stable schema/weights (AC-2 byte-identical Python, AC-3 unchanged WEIGHTS) while reaching 11–12/12 dimensions on all-JS changesets (AC-1). Accelerated ahead of Quality (now v0.7.0) to unblock the tutelare.ai website build.

## 2026-07-27 — Mixed-changeset dimensions are double-counted in the composite (accepted, #1034)

**Decision.** `run_validators.sh` routes JS/TS/Astro files to a parallel `JS_FILES` lane whose validators write to distinct `<dimension>_js.json` outfiles (S1 of epic #1029). The aggregator is deliberately left unchanged: it globs `*.json` and averages every envelope it finds. On a **mixed** Python+JS changeset a shared dimension therefore contributes **twice** — once from the Python validator, once from its `_js` counterpart — so the *realized* weighting of that dimension is double its `WEIGHTS` entry. This is **accepted** (ADR-032 §4), not a defect to work around in S1. ✅ implemented (S1, #1034).

**Why.** The alternatives are worse. Merging the two envelopes into one dimension needs a per-dimension combine rule (max? weighted-by-file-count?) that has no principled answer and would silently discard the language-specific evidence; renormalizing weights at aggregation time would make the composite depend on changeset composition, breaking the fixed-weights contract (AC-3) that every historical score was computed under. Distinct filenames keep each validator's evidence intact and the aggregator dumb.

**Bounded blast radius.** Single-language changesets — the overwhelmingly common case, and every Python changeset that exists today — are unaffected: only one lane produces output, so the composite is byte-identical (AC-2, guarded by `tests/oversight/test_run_validators_byte_identical.py`, which pins both the composite fingerprint and the per-validator argv against a golden captured from pre-S1 `main`). The skew applies only to genuinely mixed diffs, and it skews toward *over*-weighting a dimension that two languages both flagged — a fail-safe direction for a risk score.

**Open measurement (S20).** The overseer's PR-#1031 carry-in requires this be **measured, not merely revisited if it looks distorted**: S20's Tutelare dogfood field report must record actual mixed-diff composite behavior against the single-language baseline. If the realized skew changes tiers in practice, the combine rule gets reopened with data in hand.

## 2026-07-28 — Installer `pack.toml requires`-closure (ADR-032 D3, #1036, S3)

**Decision.** `bootstrap/hos_install.sh` gains a new R2c step (between R2 and R2b) that expands the operator-selected pack(s) to their transitive `requires` closure — DFS post-order (dependencies before the pack that needs them), deduped, cycle → hard error with nothing written. `config.sh PACK=` keeps recording the operator-selected **leaf only** (single-value, per ADR-031); the closure is re-derived from that leaf on every install and upgrade, never persisted as a multi-value list. The R4 untested-multi-pack WARN is gated on the leaf count the operator actually selected, not the expanded closure size — a single leaf's closure expanding to >1 pack (e.g. `astro` pulling in `node`) is intended layering, not untested multi-pack composition. ✅ implemented (S3, #1036).

**Why.** The Astro pack (`requires = ["node"]`) is the first pack that needs a dependency, and it must never be installed without the `node` layer it builds on. Parsing is a single-line `requires = ["a","b"]` array via grep/sed — no TOML library, bash 3.2 safe. **Pack-authoring rule:** `requires` must be a single-line array; multi-line TOML array syntax is not parsed (to be documented in S19).

**Scope.** Installer only (`packs/node`/`packs/astro` bodies are S13–S18); PACK regions compose alphabetically regardless of closure order, so pack bodies must be authored additively.

**Related.** `prompt_ambiguity` is un-gated in the same slice (S1.4) — it scores the prompt artifact and prompt/code proportions, not language syntax, so it runs on `PY_FILES ∪ JS_FILES`. It is one dimension over the union, so it is *not* subject to the double-count above. `portability` stays Python-gated until S19 (it is genuinely stack-specific).

## 2026-07-30 — RN calculator JS/TS sibling, provisional calibration (ADR-032 D7, #1064, S8)

**Decision.** `rn_calculator_js.py` implements Dai et al. Risk Number for JS/TS/JSX/TSX/Astro via a tree-sitter walk over the same `_FUNCTION_TYPES` set as `complexity_metrics_js.py`/`function_metrics_js.py`. It reuses the Python sibling's nesting-increment coefficient table verbatim (duplicated, not imported — consistent with the existing `_js` sibling convention of full independence). `raw_value["calibration"]` is unconditionally set to `"provisional-js-reuses-python-weights"` so the flag reaches the risk-assessor's inspection brief without inspecting source, per D7. dimension="risk_number", weight=`WEIGHTS["risk_number"]` (0.18) — unchanged from the Python dimension. ✅ implemented (S8, #1029).

**Why.** No JS-specific defect-regression data exists yet to calibrate nesting increments independently, and #1064 explicitly rules out silently applying Python-calibrated weights as if equally validated. Shipping with an always-visible provisional flag lets the dimension contribute real signal now (better than N/A) while making the calibration gap impossible to miss downstream.

**Depth-tracking simplification (documented limitation).** The Python AST visitor recurses only into a flow-break node's *body*, keeping its condition/test expression at the enclosing nesting depth, and treats `elif`/trailing `else` as siblings rather than an extra nesting level. The JS visitor instead recurses into all of a flow-break node's children uniformly — the same style already used by `complexity_metrics_js.py`'s decision-point counter and `function_metrics_js.py`'s max-nesting walker. This slightly over-counts depth for conditions containing nested control flow (rare) and for `else if` chains. Acceptable for a provisional heuristic; a precise per-field walk can be added alongside JS recalibration if the over-count proves material.

**Follow-up.** Recalibrate `_NESTING_TABLE` from JS defect data once available (tracked by the open D7 follow-up in ADR-032); until then `calibration` stays `"provisional-js-reuses-python-weights"`.

## 2026-07-30 — Advisory PACK-conflict detection: `regions.py check-pack-conflicts` (#1081 Option 3)

**Decision.** Add `detect_pack_conflicts()` (pure function) and a new `check-pack-conflicts` CLI subcommand (exit `5` on findings, distinct from the fail-closed `EXIT_INVALID=2`) to `scripts/oversight/validators/regions.py`. It flags when one PACK region body for an agent contains an explicit negation directive ("do not use X" / "don't use X" / "never use X") while another PACK region body for the *same agent* contains an explicit affirmative recommendation of the same term ("use X" / "prefer X" / "target X"). Advisory only — never fail-closed, and not yet wired into `hos_install.sh` (installer wiring is a separate, smaller follow-up). ✅ implemented.

**Why.** ADR-032 D3 requires PACK bodies to compose additively and never contradict each other, but that is prose discipline enforced only by human review — exactly the "unenforceable rule" smell `research/findings/unenforceable-rules-need-verification-mechanisms.md` warns about, and the concern #1081 raised at ADR-level ("should dependent packs inherit/override their base, or stay additive-only?"). #1081's own recommendation sequences the response: #1080 (ordering, already merged) first, then Option 3 (make contradictions *detectable*) now, with the harder Option 2 (structural inheritance/override) deferred to an ADR-level decision via #1078's design-chain panel — prose-override semantics are genuinely ill-defined and that redesign should not be settled in an issue thread.

**Precision over recall (deliberate).** A broader co-occurrence heuristic (flag any two PACK bodies merely mentioning the same tool/library term) was tried first and rejected: run against the real `packs/node/unit-test.md` + `packs/astro/unit-test.md` bodies, it false-positives immediately — PACK:node presents both jest and vitest as acceptable ("do not assume one over the other"), while PACK:astro recommends vitest specifically for Container-API tests, which is additive depth, not contradiction. Shipping a check that cries wolf on the framework's own correctly-authored packs would erode trust in the signal faster than it builds it. The negation-vs-recommendation heuristic that shipped instead has low recall (misses implicit/soft contradictions, matching the issue's own "will have false negatives" expectation) but verified-zero false positives against every real `pack.toml requires`-closure shipped today (only `astro→node`) — see the dogfood guard in `tests/framework/test_regions.py`.

**Scope.** Detection only; not wired into `hos_install.sh`'s PACK-injection path (`R2c`/`_cmd_inject_pack` at hos_install.sh:1448–1466) — that installer surface is heavily invariant-specified (D1–D8) and touching it deserves its own reviewed slice rather than riding along here. Tracked as a small follow-up. `#1081` stays open: Option 3 landing here does not answer the ADR-level inherit-vs-additive question the issue title asks — that remains explicitly deferred to `#1078`.

## 2026-08-03 — Policy #314 recorded retroactively: prefer Python for logic, shell for launch (#1174)

**Decision.** Ratified as issue #314 (opened 2026-06-16, closed 2026-06-17): pipeline-critical logic embedded in shell is extracted into Python modules specifically so it can be unit-tested — shell stays the launcher, not the logic container. Quoted verbatim across SPEC-331 through SPEC-338 and SPEC-376, but never recorded in this file. ✅ implemented — delivered across `second_review_logic.py`, `validation_logic.py`, `release_logic.py`, `agents_static_logic.py`, `prompt_audit_logic.py`, `panel_logic.py`, `suspension_manager.py`, and the `scripts/automation/lib/` extraction.

**Why.** CLAUDE.md describes this file as "the history of the system," but the repo's most-cited engineering policy had zero hits here — an agent that reads DECISIONS.md but not the SPEC corpus would never find it. Recorded now because #1174 (below) surfaced the gap while auditing whether the policy's stated goal, testability, was actually being enforced.

**Related.** #1174, immediately below — the delivered extraction landed outside `pyproject.toml`'s coverage/mutation measured surface, so the testability this policy bought was not being measured.

## 2026-08-03 — Widen coverage/mutation measured surface to match #314's delivered extraction (#1174)

**Decision.** `[tool.coverage.run] source` and `[tool.mutmut] source_paths` widened from `scripts/oversight/validators` + `scripts/oversight/token_tracker` to all of `scripts/oversight/` (listed file-by-file for mutmut, whose directory walk has no venv-exclusion mechanism) and `scripts/automation/lib/` — the modules #314's extraction actually produced. `run_tests.sh`'s hardcoded `--cov=` flags updated to match, since they duplicated the old narrow list independently of `pyproject.toml` and would otherwise have silently kept measuring the old surface. ✅ implemented.

**Why.** #314's modules had unit tests but were invisible to `fail_under` and to mutmut — coverage could regress to zero on `merge_authority.py` (the module that decides what may auto-merge) without any gate noticing. The extraction bought testability in principle and nothing in metrics until the measurement surface caught up.

**Baseline, not aspiration.** The widened surface measured 79.16% on first run (`signoff_gate.py` at 20%, `token_tracker.py` at 0%, `suspension_manager.py` at 63%, alongside many modules already at 85–100%). `fail_under` is set to **79** — the honest floor of what is actually covered today — landed as a commit separate from the widening so the real starting point is visible in PR history rather than folded into the config change. This is the coverage-regime application of the Ratchet Principle: the floor may rise as gaps close, never fall without a recorded decision.

**Scope.** Measurement only — no test-writing to close the newly-visible gaps in this PR. Item 4 of #1174's scope ("any shell-scoped gate must cover `bin/*`, not just `*.sh`") is the same failure class in the shellcheck regime; it is tracked separately as #1245, not folded in here.

## 2026-08-03 — Agent docs must not gate behavior on another issue's state (#1217)

**Decision.** Agent instruction files (`.claude/agents/*.md`, `bootstrap/*.md`) must not phrase a rule as "disabled/suspended until #N ships" or otherwise make the rule's current truth depend on the reader independently checking another issue's status. State the rule as it holds *today*, verifiable against the code the instruction references, and cite the originating issue only as historical provenance ("shipped 2026-06-28, #552"), never as a live condition. ✅ adopted.

**Why.** #1217 found `overseer.md`'s validation-stamp note still reading "DISABLED until v0.5.0 (#552)" over a month after #552 shipped and made the condition false — the overseer has no mechanism to re-check a closed issue's state, so a "until X ships" clause silently becomes a permanent, wrong instruction the moment X ships. This is not a one-off wording slip: any prose condition gated on external state has the same failure mode, because nothing fires when the state changes. The fix is structural, not a one-time correction — write instructions so their truth is self-contained and checkable from the file plus the code, not from institutional memory of which issues have closed.

**Scope.** Documentation convention, not tooling. No automated enforcement is added here (that would be its own detector, analogous to `check-pack-conflicts` above, and is not warranted by a single instance). Reviewers (framework-validator, doc-validator, human review) are the enforcement mechanism going forward.

## 2026-08-04 — `security_relevant` derived from a surface file, not a caller-supplied bool (#1253)

**Decision.** `decide_merge_authority()` (`scripts/automation/lib/merge_authority.py`) derives `security_relevant` internally via `_touches_security_surface()`, which reads `scripts/framework/security_surfaces.txt` — the same mechanism, glob syntax, and fail-closed-on-read-error contract as `_touches_protected_surface()` / `protected_surfaces.txt`. The `security_relevant` parameter is kept as an explicit override and OR'd with the derived result, rather than removed. A `security_surfaces.txt` that does not exist is not itself treated as relevant (mirrors the protected-surface behavior); its own path is covered by `protected_surfaces.txt`, so tampering with or deleting it is independently caught by that check. ✅ implemented.

**Why.** `decide_merge_authority()` had taken `security_relevant: bool = False` since it was written, correctly gating on it once — but no real caller ever passed it. The only caller was the overseer agent building the call from `overseer.md` §5's prose parameter list, which never mentioned `security_relevant`. So the matrix row forcing `HUMAN_REQUIRED` and the hard limit "never approve a security-relevant change without human sign-off" were both silently unenforced from the day they were written; three unit tests covered the branch, all passing `security_relevant=True` explicitly, green forever regardless of production behavior. Diagnosed and the fix direction decided in `research/sessions/2026-08-04-controls-that-never-fire.md` ("Both, sequenced. `security_surfaces.txt` now, derived inside `decide_merge_authority()` rather than passed — a control that depends on a caller remembering an input is how this broke").

**Scope.** `security_surfaces.txt` currently lists `scripts/automation/lib/**` (the merge-authority decision logic itself) plus generic auth/authn/authz/session/credentials/secrets/crypto path globs, mirroring the taxonomy already established in `change_classifier.py`'s "auth/session path" HIGH tier-floor rule. Static-analysis-derived triggers (bandit findings, etc.) are explicitly deferred behind #1266 and #1170 — not addressed here.

## 2026-08-05 — D53's anti-framing instruction extended to all ten peer-review lanes (#1132)

**Decision.** The `DO NOT WEIGHT AUTHOR FRAMING` instruction (D53) now appears in the CORE region of all ten peer-review lanes: `code-reviewer`, `security-reviewer`, `privacy-reviewer`, `reliability-reviewer`, `ops-reviewer`, `ui-reviewer`, `a11y-reviewer`, `infra-reviewer`, `unit-test`, `system-test`. Wording is adapted per lane to name what "correct" means in that domain (resilient, observable, design-pack-conformant, accessible, sufficiently tested, etc.) but the instruction and its `PROJECT may NEVER override` carve-out are otherwise identical. `scripts/framework/check_agents_static.sh` gained a new section (8) that fails the static check if any of the ten lane files loses the instruction. ✅ implemented.

**Why.** ADR-033 §1a named this gap and deferred it ("file it, do not fix it here"), citing three lanes — `code-reviewer`, `security-reviewer`, `privacy-reviewer` — as already having the instruction. That premise was stale by the time this issue was picked up: a 2026-06-17 refactor (commit `5faae17`, adding the diff-centric review-input block to ten reviewer files) silently deleted the anti-framing block from `code-reviewer.md` and `privacy-reviewer.md` in the same diff, with no check to catch the loss. `security-reviewer.md` lost its copy in the same commit but regained a differently-worded version on 2026-07-28 (#1040, security-specific). So at the start of this work only **one** of the three lanes ADR-033 named actually had the instruction. This is exactly the failure D53 exists to prevent, instantiated against D53's own implementation: an unenforced prose guarantee degraded silently under an unrelated refactor. The new static-check section closes that gap the same way section 6 already does for the CORE carve-out clause.

**Scope.** `unit-test` and `system-test` are peer-review lanes in the sense ADR-033 uses (same-model-family review of the coder's diff-derived work) but have no diff-centric review-input block to anchor next to, since they primarily read the spec/technical design rather than a diff; the instruction there guards against deriving test scope/assertions from author framing instead. `prompt-fidelity`, `risk-historian`, and the oversight-layer agents are not in the peer-review set (they are independent-review or infrastructure roles) and are out of scope.

## 2026-08-05 — D41's "agy has no JSON-output mode" premise is stale; `--output-format json` requested, salvage kept (#1133)

**Decision.** `run_second_review.sh`'s `run_agy_review()` now passes `--output-format json` on both the initial and the reinforcement retry invocation of agy. The salvage-first-balanced-JSON-object + single hard-reinforcement-retry logic D41 established is unchanged and still runs on the result — the new flag narrows how often salvage is needed, it does not replace it. `spec-red-team.md`'s agy invocation, which had no `--sandbox`, now carries it too, matching the rationale already documented at the `run_second_review.sh` call site (agy is agentic and has run pytest / created files mid-review without it). ✅ implemented.

**Why.** D41 (2026-06-14) recorded, correctly at the time, that "agy has no JSON-output mode." `agy --help` on the installed CLI (verified 2026-07-31) now exposes `--output-format json` and `--json-schema`. D41's text above is left as-is — it is an accurate record of the 2026-06-14 diagnosis and the append-only convention (CLAUDE.md) means corrections land as a new entry, not an edit to the old one. Readers of D41 should treat its "no JSON-output mode" clause as historical, current state is this entry.

**Why keep the fallback.** The flag's behavior under real failure conditions (agy times out mid-response, still narrates despite the flag, or emits a wrapper envelope salvage hasn't seen) is unexercised in production. D41's generalization #2 — "agentic CLIs have no contractual output format; you cannot pin your way out" — still holds for a flag that's new to this deployment. Dropping the defensive parsing on the strength of a `--help` line would be exactly the un-verified trust D41 was written to prevent.

**Scope.** Basis: `docs/v0.6.0/TECHNICAL-DESIGN-033-dual-lens-spec-review-gate.md` §0 TD-VF-5 / ISSUE-6, filed during the ADR-033 design session. Narrow: the flag addition and the `--sandbox` reconciliation on the one call site that lacked it. No change to `salvage_review_json()`, the codex path, or the retry/error-classification structure D41 established.

## 2026-08-05 — Remove the cron idle backoff; retain wakeup handoff (#1196)

**Decision.** `bin/hos-cron`'s `HOS_IDLE_INTERVAL`-gated idle backoff — the branch that skipped a cycle (exit 0, no `claude` launch) when the last successful run was under 1800s old — is removed, along with the env var and its `docs/CRON-SETUP.md`/`docs/specs/UNATTENDED-WORKER-OPERATOR-GUIDE.md` references. Every cron fire now runs the cycle, subject to the pre-existing provable-emptiness pre-filters (overseer: no actionable open PRs; worker: all own open PRs awaiting human merge) that already skipped the `claude` launch independent of the backoff. `_LAST_RUN_FILE` is still written and its age still logged (`"<n>s since last run"`), now purely informational. The cross-role wakeup mechanism (`$_HOS_DIR/wakeup/<role>-<project>`, dropped on every successful cycle and on self-detected new work) is **kept**, not removed. ✅ implemented.

**Why.** The backoff was added under a suspected GitHub-throttling incident later traced to a different cause (#1196), so it was solving a problem that did not exist, at a real latency cost: a genuinely idle system (no wakeup pending) could sit up to 30 minutes before the worker looked at new `needs-ai` work. That cost is real but narrower than it first reads — `research/findings/wrong-rationale-outlives-wrong-conclusions.md` flags "removing the idle backoff eliminates a 30-minute latency on all work" as a **falsified** claim from the same investigation: the cross-role wakeup ping-pong (worker signals overseer on every cycle completion and vice versa, plus a self-wakeup when new work was found) already bypassed the backoff whenever work was actively flowing. The backoff only ever bit at **cold start** — a genuinely idle queue with no wakeup in flight. Removing it bounds that cold-start latency to one cron interval instead of up to 30 minutes; it does not speed up any cycle that was already being driven by a wakeup.

**Wakeup disposition (explicit open question in #1196).** Considered removing wakeup as dead code, since its original purpose — bypassing the backoff — no longer exists once every fire runs regardless. Rejected: (1) it still hands off faster than waiting for each role's own next scheduled fire, relevant if a fire is delayed by lock contention or a future cadence change; (2) the `cycle-wakeup` audit event remains a low-cost trace of worker↔overseer coordination; (3) removing it would touch the self-wakeup-more-work GitHub-query logic and its dedicated test suite for no behavioral gain, well beyond "remove the idle backoff only." Kept as-is; the code comment at the wakeup block in `bin/hos-cron` records this.

**Cost, not fully measured.** `scripts/oversight/token_tracker.py` instruments external-CLI (agy/codex) review-event usage, not cron-triggered `claude` session frequency, so there is no existing before/after instrumentation for this change. What can be stated without new instrumentation: during active work the change is a no-op (wakeup already bypassed the backoff), so the burn increase is confined to genuinely idle stretches. The overseer's actionable-PR pre-filter already makes idle overseer fires cheap (no `claude` launch). The worker has no equivalent full-emptiness pre-filter — Step 0 triage and Step 2 candidate-picking require judgment the shell can't pre-decide — so a long idle stretch now costs a worker turn roughly every 5 minutes instead of every 30. The "no work" fast path #1196 offers as a fallback (skip `claude` when the pre-computed context block shows a genuinely empty queue) is not implemented here; left for a follow-up if observed burn warrants it.

**Out of scope.** `research/findings/safety-serialization-makes-the-human-the-rate-limiter.md` (same investigation) identifies a larger, independent throughput constraint — the worker cannot start new work while it holds any open PR, so effective throughput is capped by human merge cadence regardless of cron cadence. That is tracked as #1198 and is not touched here.

**Scope.** `bin/hos-cron`, `docs/CRON-SETUP.md`, `docs/COST-MANAGEMENT.md`, `docs/specs/UNATTENDED-WORKER-OPERATOR-GUIDE.md`, `tests/automation/test_hos_cron.py`.

## 2026-08-05 — Two Opus-self-review gaps in overseer.md's merge-authority prose closed (#1250, #1251)

**Decision.** `overseer.md` §"Loop-start precheck — between-cycle merged PRs (#582)" now runs the same idempotency precheck on the human-authorized-merge branch that the bot-merge branch already had: grep `audit/oversight-log.jsonl` for an existing `"event":"human-authorized-merge"` line with `"pr":<n>` before appending, mirroring the bot-merge branch's #849 precheck exactly. ✅ implemented (#1250).

Separately, §5 "Apply the merge-authority matrix" now documents that `decide_merge_authority()`'s `head_sha` parameter (`pr.head.sha`, already read off the PR object in step 3) must be passed on **every** call — not just for #761's `prior_overseer_decision` path, which already documented this, but for the #589 protected-surface bypass, the security-relevant check, and the universal #757 assertion, all three of which resolve human approval through the same shared `_find_human_approval(reviews, human_reviewer, head_sha)` helper in `merge_authority.py`. ✅ implemented (#1251).

**Why (#1250).** Identical rolling-2-hour-window exposure to the bot-merge branch's #849 class: a merged PR stays selectable across multiple overseer cycles, so without a precheck the human-authorized-merge branch re-appends a duplicate audit line on every cycle for up to 2 hours. The bot-merge branch was patched for this; the human-authorized-merge branch, added in the same section at the same time, was not.

**Why (#1251).** `_find_human_approval()`'s SHA-freshness filtering (`review.commit_id != head_sha` → rejected) only activates when the caller passes a non-`None` `head_sha` — the parameter defaults to `None`, which disables filtering entirely. `overseer.md` documented `head_sha` only in the #761 prose ("a qualifying human approval on the current head SHA has been recorded since that prior comment") and never instructed extracting `pr.head.sha` or passing it into the `decide_merge_authority()` call itself. Read literally, the doc as written before this fix would leave the #589, security-relevant, and #757 approval checks unfiltered by SHA — a stale approval from an earlier commit would satisfy any of them, contingent entirely on `dismiss_stale_reviews_on_push` staying enabled with no explicit check or documented dependency. The fix is prose-only: `merge_authority.py` already implements the check correctly end-to-end once `head_sha` is supplied (verified by reading `decide_merge_authority()` and `_find_human_approval()` directly); no code change was needed, only closing the gap between what the function supports and what the doc instructed the overseer to pass.

**Scope.** `.claude/agents/overseer.md` only. No change to `scripts/automation/lib/merge_authority.py` — its `head_sha` plumbing was already correct; the issue was in the doc that drives what the overseer's live tool calls actually pass. `dismiss_stale_reviews_on_push` remains a documented second, independent line of defense (already load-bearing for §6b's batch-merge serialization) — not a substitute for the explicit `head_sha` check.

## 2026-08-09 — Worker PR-concurrency: serialization retained, Stage 0 visibility shipped (#1198)

**Decision.** The worker continues to hold at most one open PR at a time — `NEW WORK: BLOCKED` while any PR it authored is open, regardless of that PR's review state. `bin/hos-cron` is the single decision authority for this rule (previously restated independently in three places — the launcher, `worker-cron-prompt.md`, and `.claude/agents/worker.md`, one of which had already drifted, describing the merge authority as "the overseer" when it is almost always a human). It computes the routing once per cycle and emits an explicit `NEW WORK: ALLOWED` / `NEW WORK: BLOCKED` directive into the pre-computed cycle context block; the prompt and `worker.md` read and obey it instead of re-deriving the same API calls, falling back to the strictest rule (any open PR blocks) only if the directive line itself is absent. Six concrete changes shipped under this decision ("Stage 0"): (1) a one-time PR comment notifies the human when the worker is blocked specifically on a merge, deduped via a marker comment so it fires once per block, not every cron cycle; (2) an audit event now fires on the previously-invisible "PR open, unreviewed, Claude launches, nothing to do" case; (3) a fully-blocked cycle (`awaiting-merge`) no longer exits before Claude launches — Step 0 triage still runs; (4) the three-way policy restatement is consolidated to the directive described above; (5) `CLAUDE.md`'s stale-base guidance is corrected — #1162 is closed and enforced mechanically in `submit_pr.sh`, and the manual diff check now uses three-dot notation (`origin/main...<branch>`), which doesn't fire spuriously on a merely-behind branch; (6) `submit_pr.sh` now emits an audit event when its #1162 merge-from-base guard actually fires, previously only a `warn()`. ✅ implemented.

**Why.** The architect's decision memo (issue #1198, 2026-08-03) found the constraint is real but bursty and is worker *latency*, not merge *rate* — 83 `cycle-skip reason=awaiting-merge` events over 18 days concentrated almost entirely in one ~7.5-hour stretch, against a human merge rate of 12–18 PRs/day. Because the shape is latency, not throughput, the highest-yield fix is making the block visible (notification) rather than raising concurrency. Two independent branch-protection facts argue against concurrency directly: `required_status_checks.strict` is `false` (a second PR can merge while behind `main`, against a combined state that never existed), and `dismiss_stale_reviews: true` combined with protected-surface human-approval requirements means carrying a second approved PR risks having a human's approval dismissed when its sibling merges — parallelization can *increase* the human's workload while purporting to reduce dependence on them. `OVERSEER_CEILING` is already at its documented maximum (`HIGH`) and doesn't touch this, since the block comes from the tier-independent protected-surface rule, not the risk tier.

**Stage 1 (N=2 concurrency for approved-awaiting-merge PRs) is explicitly deferred, not adopted here** — split out to **#1313** (v0.8.0), gated on field evidence the #1162 guard fires in practice, `required_status_checks.strict: true`, and closing the force-push bypass in `worker-cron-prompt.md`'s conflict-resolution path (still direct-pushes, bypassing `submit_pr.sh`'s guard entirely) — none of which are addressed by this entry.

**Scope.** `bin/hos-cron`, `bootstrap/worker-cron-prompt.md`, `.claude/agents/worker.md`, `bootstrap/submit_pr.sh`, `CLAUDE.md`, `tests/automation/test_hos_cron.py`, `tests/automation/test_submit_pr.py`. Ratified by human comment on #1198 (2026-08-09); full architect memo and ratification text are on that issue. The `#1195` operator-dashboard acceptance criterion is not addressed here — the dashboard doesn't exist yet to reflect this outcome into.

## 2026-08-15 — Clone sandbox config generation: pure-function generator, values sidecar, and a 2026-08-15 never-overwrite ruling (#1221)

**Decision.** `scripts/framework/gen_sandbox_config.py` (new, stdlib-only Python, no `.sh` wrapper) turns the tracked `contract/sandbox-policy.template.json` into a clone's `.claude/settings.local.json`, and separately checks a clone's live policy for divergence from a fresh generation. It exits with one of **seven distinct codes**: `0` OK (written, or an existing usable file left untouched), `1` `--check`-only divergence, `2` usage error, `3` unsupported role (`--role worker`/`--role overseer` refused, naming #1146 — only `human` is generatable), `4` an existing live file is present but unparseable/empty/unreadable (generate only — nothing written, nothing clobbered), `5` hard failure (surviving `__NAME__` placeholder, malformed template, corrupt values sidecar, or any unexpected internal error), `6` `--check`-only "not enrolled" (no values sidecar — this clone's policy was never generated). Distinguishing `6` from `1` matters operationally: "you have drifted" and "you were never enrolled" call for different next actions, and folding them into one code would make the `bootstrap/validate_setup.sh` hook's message selection depend on parsing prose instead of an integer.

**The values sidecar is what makes `--check` reproducible without flags.** `--check`, as invoked from `validate_setup.sh`'s opt-in `--role` hook, has no way to supply the two placeholders with no derivable default (`__HANDOFF_DIR__`, `__CLAUDE_PROJECT_STATE__`) — there is no source of truth for either anywhere in this repo. Generation therefore writes a machine-local, untracked, non-agent-editable sidecar (`.claude/hos-sandbox.values`, `KEY=VALUE`, denied in the template's `permissions.deny` in three spellings for the same reason `bin/**` is) recording the values used, so a later `--check` can reconstruct the same substitution with only `--role` and `--clone-dir` — both of which `validate_setup.sh` already has.

**Generate mode never reads the sidecar — this is the least obvious piece.** It would be the natural design (the sidecar exists, why not use it at generate time too), and it is deliberately wrong: reading any in-clone state at generate time makes the output a function of untracked local state, which is the identical class of mistake as reading the live file to union its denies (rejected for the same reason — see below). The cost is that the operator re-supplies `--handoff-dir`/`--claude-project-state` on every regeneration; the generator mitigates this by printing the exact, copy-pasteable regenerate command on every run. The benefit is a crisp, testable invariant: generate mode opens exactly one file for reading, the template — and the values sidecar is written only *after* the policy file, so a sidecar never describes a generation that did not land.

**The template reconciliation (three `bin/**` deny spellings, six force-push deny spellings, three values-sidecar deny spellings) is a one-time, human-reviewed edit to the tracked template, not runtime behavior.** The generator does not read the live file to compute a union at generate time — doing so would make the currency check unable to ever report a hand-added live deny as divergence (generate would absorb it into the "expected" output on the very next run), which is a check that can only pass. The redundant deny spellings exist because Claude Code's permission-glob matching of relative-vs-absolute and single-vs-double-slash is unverified (`docs/SANDBOX-POLICY.md` §4 item 7); the redundancy costs zero capability and may be pruned once #1146 verifies the matcher.

**2026-08-15 never-overwrite ruling (supersedes the original FR-7 design; #1389).** A human ruled, mid-implementation, that `generate` must never modify an existing `settings.local.json` under any circumstance — the original design (refuse-without-`--force`, backup-then-overwrite-with-`--force`) is removed in full, `--force` no longer exists as a flag, and exit code `4`'s meaning is repurposed from "refused to overwrite" to "an existing file is present but unusable." Generate mode now classifies a present live file into exactly one of three states before deciding anything: **ABSENT** (write it — the only case that writes), **USABLE** (any present file that parses to a JSON object, regardless of content or age — left completely untouched, byte- and mtime-identical, with a read-only advisory printed listing only the managed entries the file is missing, never its extras), or **UNUSABLE** (empty/whitespace-only/invalid-JSON/non-object/unreadable/a-directory — reported loudly with the exact path, reason, and a copy-pasteable `mv <live> <live>.bak-<UTC>` remedy, but never touched by the tool itself). This directly answers #1389 (a Human clone with a `settings.local.json` that is not a usable generated config): the old single "exists → refuse" path could not distinguish a legitimately hand-customized file from a corrupt one, so it could not have produced correct behavior under any flag setting for that case. Removing `--force` also closes a link in the #1183 escalation chain named at design time (ADR-1221 AD-7): an agent that edits the tracked template can no longer regenerate its way past a live policy in one step — it would first have to delete or corrupt the live file, a far louder act that the template's own self-modification denies already cover. ✅ implemented.

**Scope.** `scripts/framework/gen_sandbox_config.py` (new), `contract/sandbox-policy.template.json` (deny-only reconciliation), `.gitignore` (two entries: the values sidecar, and the `.bak-*` naming convention the tool now only *instructs* the operator to use), `bootstrap/validate_setup.sh` (opt-in `--role` argument; default-skip; `bin/hos-worker`/`bin/hos-overseer`/`bin/hos-cron`/`hos_setup_partner.sh` untouched), `bin/hos-human` (one argument, `--role human`), `docs/SANDBOX-POLICY.md`, `tests/framework/test_gen_sandbox_config.py`, `tests/framework/fixtures/sandbox/` (synthetic, path-templated — not a capture of any real machine's file). Full design chain: `docs/v0.6.0/SPEC-1221-…md` (pm-agent), `docs/v0.6.0/ADR-1221-…md` (architect, ACCEPTED — GO), `docs/v0.6.0/TECHNICAL-DESIGN-1221-…md` (technical-design), `docs/v0.6.0/ADDENDUM-1221-…md` (technical-design, records the 2026-08-15 ruling in place of editing the superseded sections). Not addressed here: applying any policy to `worker`/`overseer`, any `bin/` migration, `settings.json` generation, wiring the generator into `hos_install.sh` or `hos_setup_partner.sh` — all routed to #1146 or left deferred to a human exactly as the design chain recorded.

**Note on `docs/v0.6.0/ADR-038-human-clone-sync.md` AD-19/ESC-E.** That ADR's negative-test language ("no path … writes any clone's `settings.local.json`") was written for **P6a** — *editing* an already-present live file (removing two advisory rules) with no PR/reviewer in the loop, escalated to the human at ESC-E for exactly that reason. This generator only ever writes an **absent** file and, per the never-overwrite ruling above, permanently refuses to touch a present one — a different action than P6a governs, ruled on separately and later. AD-19 is not superseded by this work and needs no correction: read for the action it actually names, it already permits what this generator does. Recorded here so a future reader of AD-19/ESC-E doesn't re-derive the P6a-only reading from scratch or mistake this generator for the write path AD-19 was scoped to close (raised in architect review on #1221, 2026-08-15).

## 2026-08-16 — Sandbox config: install wiring, sidecar-only enrollment, and E-2 resolved (#1221)

**Decision — three pieces landed together, closing #1221's remaining scope.**

1. **`hos_install.sh` now invokes the generator at install time** (`--role human` only), resolving `__HOS_ROOT__`/`__CONFIG_DIR__`/`__HANDOFF_DIR__` via a new pure-function library `bootstrap/lib/sandbox_paths.sh`. A fresh install produces `.claude/settings.local.json` without a manual follow-up step; an already-present file is still never overwritten (2026-08-15 ruling holds), and a generation failure degrades to a warning so the rest of install still completes. ✅ implemented (2026-08-16, prior cycle).

2. **Enrollment for hand-maintained clones writes only the values sidecar.** A present, parseable `settings.local.json` with no `.claude/hos-sandbox.values` yet is "hand-maintained, never enrolled" (`--check` returns `EXIT_NOT_ENROLLED`, code `6`, forever). `generate`'s `USABLE` branch now distinguishes this from the already-enrolled case: if the sidecar is absent, it writes *only* the sidecar, adopting the existing live file as this clone's baseline — `settings.local.json` itself is still never touched, so the never-overwrite ruling is unaffected. If the sidecar already exists, the branch is a true no-op, unchanged from before. This was explicitly *not* a live design question ("adopt vs. review-then-write") — the never-overwrite ruling already forecloses ever writing over a present file, review step or not, so the only compliant design is sidecar-only. ✅ implemented.

3. **E-2 resolved: a missing policy hard-blocks; a divergent one still only warns.** `docs/v0.6.0/SPEC-1221-…md`'s E-2 ("should a stale sandbox config block session start?") was deferred at design time pending install wiring existing at all. With (1) landed, the human ruled on the missing/divergent distinction directly: *divergent* (a policy exists and differs from the template) is unchanged — warn only, since it may be a deliberate hand-edit the never-overwrite ruling protects. *Missing* (`--check` returns `6`, no sidecar) is a different failure class — an absent security control, not a degraded one — and is promoted to a hard block in `bootstrap/validate_setup.sh`, scoped to sandboxed roles only (`human`, today the only role that opts in via `--role`; `worker`/`overseer` run under `bypassPermissions` and never pass `--role`, so they cannot reach this branch). A check that could not run at all (generator missing, unexpected exit) remains warn-only with an explicit UNKNOWN status — a block must never be inferred from an inconclusive check. `sandbox_config_check()` in `validate_setup.sh` now returns a distinct code (`2`) for the missing case so the caller's block decision doesn't depend on parsing stderr prose, matching the rationale already used for `--check`'s own exit-code separation of `6` from `1`. ✅ implemented.

**Why.** Both (2) and (3) closed the same class of gap this project keeps reproducing — a signal that exists but nothing acts on it (`validate_self.sh` PASS with no reviewer run, #1362; both static-analysis validators scoring a failed semgrep clean, #1369; 353/353 overseer cycles silently discarding `permissions.allow`). Before this entry, `EXIT_NOT_ENROLLED` was already computed correctly by the generator and already printed by `validate_setup.sh` — it just never changed the preflight's exit code, so an operator on a hand-maintained clone saw a note on every session start and nothing else, indefinitely. (2) gives that operator a one-command, zero-risk way to enroll (never touches their file); (3) makes the absence of enrollment load-bearing instead of advisory.

**Scope.** `scripts/framework/gen_sandbox_config.py` (`USABLE` branch split), `bootstrap/validate_setup.sh` (`sandbox_config_check()` return-code split; caller hard-blocks on `2` for `human`), `bin/hos-human` (comment only — behavior already routes through `validate_setup.sh`'s exit code), `docs/SANDBOX-POLICY.md` (status block), `tests/framework/test_gen_sandbox_config.py`. Not addressed here: extending either the generator or the block to `worker`/`overseer` (#1146, v0.7.2 — those roles aren't sandboxed yet, so promoting their check would block on a control that isn't load-bearing), `settings.json` generation (E-1, still deferred).

## 2026-08-31 — Model-provider abstraction: slot-is-code / occupant-is-config, code-enforced cross-vendor credit (ADR-035, #1476/#1477)

**Decision.** Adopt [ADR-035](docs/v0.7.2/ADR-035-provider-abstraction.md) ([#1477](https://github.com/thurlow-research/HumanOversightSystem/issues/1477)) for v0.7.2. Every HOS model invocation resolves through one seam; model *occupancy* is declared in `config/models.yaml`; the *orchestration* stays in code. 🔧 **designed/planned** — see [`docs/specs/TECHNICAL-DESIGN-1476-provider-abstraction.md`](specs/TECHNICAL-DESIGN-1476-provider-abstraction.md) (schema FROZEN, may proceed to a coder). **Supersedes ADR-034 D-E** (which scoped the seam to the local lane only); ADR-034's D-A, D-B, D-C, D-D, D-F(→V4) and D-G are inherited unchanged.

**Owner ruling (2026-08-31), and the organizing principle.** *"The slot is code; the occupant is config"* — with the stated goal of *"the orchestration of the SDLC being totally in code so that models can't take shortcuts,"* and the constraint that *"if invoked deterministically today, it needs to remain deterministic."* Code owns which slots exist, their fire-tiers, the cross-vendor constraint, fail-closed behavior, corroboration counting, and sequencing. Config owns only **which vendor/model occupies each seat** (an ordered candidate list) and **which machine the inference host is**. This is the logical endpoint of a direction already recorded — D-COST §2 (orchestration out of agents, into cron/shell), D7 (cheap and deterministic first), D33 (deterministic re-derivation) — not a new departure; model *selection* was the last place policy and identity were still tangled.

**Why.** Twelve files invoke a model CLI directly (plus four that carry vendor knowledge without invoking). That is the **D41** failure class — the `codex --quiet` invalid invocation replicated across eight sites, each silently reporting "reviewed, no findings" when codex never ran. A registry with one implementation per backend makes that class structurally impossible, and converts prose into validated data: D-COST §4's tiering table, #63's escalation, and the #1455 fallback ladder all become config.

**D-H — cross-vendor credit is code-enforced, structurally.** Cross-vendor-ness is a property of the **code-owned slot definition**, never a config field. Both config mechanisms considered — `counts_for_cross_vendor` (provider attribute) and `requires_cross_vendor` (per-binding boolean) — are **deleted**; no config value grants, describes, or subtracts credit. A code-pinned `CROSS_VENDOR_ALLOWLIST = {google, openai}` (anthropic excluded — Opus authors, so no Claude model is an independent check, **D4**) has no config path to widen it. Validation rejects, at install and in CI, a roster seating a non-allowlisted vendor in *any* candidate position of a cross-vendor slot. Runtime credit is computed from the **served** provenance, never the declared primary: if a backup served a non-counting occupant, credit evaporates and the slot fails closed on the existing non-zero-exit path. This is the **one-directional clamp** already proven at HOS#985 (`.env` thresholds readable but only downward-clampable), applied to occupancy — and it closes the **D49** hazard that config could weaken the cross-vendor requirement.

**D-I — capability classes.** Exactly `{agent, completion, embedding}`, each a code property of the slot. Cross-vendor is an **orthogonal independence constraint**, not a capability class — modelling it as a class was the enabling error behind the original A1 defect, since an implementer would validate a shape field and believe the requirement met. Deterministic built-ins (`ipcheck`, scanners) are **not** occupants and stay outside the registry (**D52**). Two slots **may** share a vendor under different lenses — the live HIGH roster is `agy:correctness, codex:security, codex:adversary` — with independence enforced at the corroboration layer against served provenance (`count_corroboration` already collapses same-vendor-multi-lens to one). A cross-slot distinctness rule was proposed and **rejected**: it adds no decorrelation value and would invalidate a working configuration.

**D-J — behavior-preserving refactor first.** Landing #1 ships the registry with a default `config/models.yaml` reproducing **today's exact invocations** at all 12 direct sites (byte-identical characterization bar) plus 4 knowledge-only sites (resolved-knowledge-equals-today bar); 7 of the 12 are consumer-shipped, 5 (`framework/validate_*.sh`) are dev-pack-scoped, and their *slot definitions* travel with the pack so a consumer tree never orphans on tools it does not run. New capability lands separately. **pm-agent and the architect reached this independently** — the abstraction, unlike the local lane, is *not* default-off, so a refactor of the invocation surface is itself a prime place to silently introduce an invalid invocation.

**D-DET — determinism is preserved.** The registry resolves *identity* only; it has no "should this fire?" entry point. Selection floors stay in code. Discovery-driven winner variance (arriving with #1455) is confined to identity, never dispatch, and is fully recorded in the provenance `selection` block — replayable, not opaque.

**Gates.** pm-agent PROCEED-WITH-CONDITIONS (product boundary; the economic condition closed when the owner ruled power cost N/A); architect APPROVE-WITH-CHANGES with the bounded changes absorbed; privacy-reviewer **APPROVED** (three implementation recommendations for #1455, none blocking). Annotated `startup-artifact-gap`: the abstraction arguably belonged in ADR-034, but no code was built against D-E — a decision for a path never built, so all prior sign-offs stand and nothing is orphaned.

**Scope.** Design only; no behavioral code lands with this entry. Implementation follows the §12 migration order — characterization + D-DET tests **before any reroute**, the cross-vendor credit path **before any occupant swap**.

## 2026-09-01 — Worktree hygiene: opt-in pre-baseline debris sweep, quarantine-then-verify-then-revert (ADR-1415, #1415)

**Decision.** Adopt [ADR-1415](docs/v0.7.0/ADR-1415-worktree-hygiene.md) (#1415). `bin/hos-cron` gains `_worktree_hygiene()`, an **opt-in** (`<project>_worktree_hygiene=preserve`; default `off`), **worker-only** pre-baseline sweep that copies every uncommitted path (untracked files + a binary patch of tracked-file edits) to a timestamped quarantine directory, verifies the copy byte-for-byte, and only then reverts the tree to `HEAD` — never deleting anything before it is safely copied elsewhere and confirmed intact. It runs before the `#1044` return-to-main check and the `#1393` ff-only guard, both of which a dirty tree defeats. The cycle-start broken-state escalation issue is now annotated with whether the tree was verified clean before the baseline still failed (genuine breakage) or hygiene itself failed (the red baseline may be leftover debris, not a regression) — the escalation body stays byte-identical to the pre-#1415 text when hygiene is disabled. ✅ implemented.

**Why opt-in, not default-on.** Not generic caution — a concrete incident. The same day this issue was worked, an earlier, less careful in-progress draft of this exact mechanism ran live (enabled via a one-off env var for testing) and reverted three tracked files — `DECISIONS.md`, `bin/hos-cron`, `tests/automation/test_hos_cron.py` — straight to `HEAD` with **no patch saved first**. Those files held what was, by the audit record's file list, a more complete implementation of this same feature (code, a test suite, and its own decision-log entry). None of it was recoverable: no patch existed, and the content was never committed, so no git object held it either — the mechanism destroyed a more complete version of itself under live test, with no safety net. Full incident record and the exact audit JSON are in ADR-1415 §4. This implementation's verify-before-remove step exists specifically because that draft lacked one; the default stays `off` until an operator has read that history and opted in deliberately.

**Scope.** `bin/hos-cron`, `tests/automation/test_hos_cron.py`, `docs/v0.7.0/ADR-1415-worktree-hygiene.md`. Not addressed: bounding retry cost on repeated identical baseline failures, or reaping stranded zero-commit local branches — both are `#1415` acceptance criteria of a different shape (loop backoff; branch lifecycle) than worktree contents, and are tracked in **#1498** rather than bundled into this PR's `bin/**` diff.

## 2026-09-02 — Baseline retry backoff and stranded zero-commit branch reap (#1498)

**Decision.** `bin/hos-cron` gains the two mechanisms #1415 deferred, both **worker-only, always on, no config**. (1) **Baseline retry backoff.** On a red cycle-start baseline, the exact fingerprint of the failure — `HEAD` SHA + a content-aware hash of the worktree (tracked-file byte content via `git diff HEAD`, plus every untracked file's path *and* raw content — not just `git status --porcelain`'s path+status-letter output, which would collide across two different crashed cycles that leave dirty state on the same filename(s) with different actual content) + the exit code — is recorded at `$_HOS_DIR/baseline-red/${ROLE}-${PROJECT}`. Before the next cycle pays for the ~2–3 min `run_tests_inner_loop.sh` invocation, it compares the current fingerprint against the recorded one; an exact match skips the subprocess call entirely and reuses the recorded exit code, which then flows unchanged into the existing halt-vs-repair-mode classification, attempt counting, and dedup'd issue filing — none of that downstream logic was touched, so repair mode's bounded-attempt behavior is identical whether the suite actually ran or the exit code was reused from cache. Any change to `HEAD` or the worktree invalidates the cache and the suite runs fresh; a green baseline clears the recorded state so a later, unrelated failure is never compared against a stale pre-fix record. (2) **Stranded zero-commit branch reap.** Every worker cycle, after the `#1044` return-to-main check and before the `#996` stray-commit guard, walks the branch-ownership record store (`bootstrap/lib/branch_ownership.sh`, `#967` ADR-037) and deletes any local branch that is exactly zero commits ahead of `main` — skipping the currently checked-out branch and any branch with commits (left alone entirely; could be legitimate in-progress or awaiting-review work). A record pointing at a branch that no longer exists locally just has its stale `.rec` file removed. Both deletion paths — pruning a missing-branch record and deleting a zero-commit branch — are gated by the same `_BO_REAP_GRACE_SECS=300` age check against the ownership record's mtime: a branch created by a concurrently-overlapping cycle (`#1265`) has its record land inside `#1044`'s HEAD-reset window without yet having a commit, and would otherwise read as reapable before its owning cycle gets a chance to commit; a record younger than the grace window is left untouched on both paths for a later cycle to re-check. Guarded for the library's absence (an older/foreign target project degrades to a silent no-op) and best-effort throughout — a `find`/`git`/`rm` failure is hygiene, never fatal to the cycle. ✅ implemented.

**Why.** Both mechanisms trace to the same incident (`#1413`): a worker cycle died mid-work leaving an untracked file that failed the cycle-start baseline identically for 4 consecutive cycles (~40 min) before a human noticed, and left 8 stale zero-commit local branches behind from repeated dead cycles on the same issue that nothing ever cleaned up. Re-running an unchanged ~2–3 min suite to reach the identical "still red" conclusion burns cycle time for zero new information — the backoff detects the repeat and stops paying for it while leaving the fail-closed halt-and-escalate behavior for a genuine, non-repeating failure completely unchanged (a single fingerprint mismatch — HEAD *or* worktree — always re-runs). The branch reap closes the other half: nothing in the existing git-sync flow ever removed a dead cycle's stub branch, since `#1044`'s return-to-main check explicitly scoped local branch cleanup out, and a periodic sweep (every worker cycle) is simpler and more robust than trying to tie reaping to "the next cycle that happens to touch the same issue number" — the dead branch may never be touched again.

**Scope.** `bin/hos-cron`, `tests/automation/test_hos_cron.py`. Does not touch the `#1415` worktree-hygiene mechanism itself, and adds no general-purpose branch-cleanup feature beyond the zero-commit case described above (a branch with any commits, even a single stale one, is out of scope by `#1498`'s own acceptance criteria).

## 2026-09-05 — Diverged-main fail-closed skip escalates after N consecutive occurrences (#1510)

**Decision.** The `#996` guard in `bin/hos-cron` (detects local `main` diverged from `origin/main` and fail-closes the cycle) is unchanged in its detection logic. What it does when the condition *persists* is new: a per-role, per-project counter at `$_HOS_DIR/main-diverged/${ROLE}-${PROJECT}` tracks consecutive cycles the guard has fired; once it reaches `HOS_DIVERGED_MAIN_MAX_ATTEMPTS` (default 3), the launcher files a `needs-human,priority:critical` issue (title-prefix dedup, fail-closed on a dedup-query error exactly like `#849`) and keeps skipping — the worker cannot resolve a diverged main itself, so there is no repair-and-retry path like `#1496`'s baseline mode, only escalation. The counter resets the moment the guard passes again, so a transient one-cycle blip (e.g. a session mid-push) never escalates. Runs for both `worker` and `overseer` — the guard itself is role-agnostic and the incident that motivated this was found on the overseer's clone. ✅ implemented.

**Why.** Measured 2026-09-03/05: the overseer's clone hit this guard on a single stray local commit (an audit-log write left by a killed session) and skipped **every cycle for ~42 hours** (122 occurrences of the identical log line) with an actionable PR (`#1509`) sitting unreviewed the entire time. Nothing paged a human; the stall was found by chance during an unrelated status check. The `#996` detection was already correct — this closes the gap in what happens once detection fires repeatedly with no recovery path, the same "signal exists, nothing acts on it" class of gap recorded for `sandbox_config_check` (`EXIT_NOT_ENROLLED`, 2026-08-16 entry above) and `validate_self.sh` (`#1362`).

**Scope.** `bin/hos-cron`, `tests/automation/test_hos_cron.py`. Deliberately does not add an auto-close-on-recovery step (unlike `#1496`'s baseline-green auto-close) — recovering from a diverged main is itself a manual git-state fix, so the human already has to look at the repo directly; adding a per-cycle dedup-and-close API call to every single green cycle for both roles, forever, to save that one manual `gh issue close`, was judged not worth the added API load. Does not extend the same escalation shape to the neighboring `local_main_ff_only_failed` guard (`#1393`) — `#1510`'s report and repro were specific to `local_main_diverged`; the sibling guard can get the same treatment later if it's shown to have the same silent-loop failure mode in practice.

## 2026-09-05 — Renumber ADR-035 (provider-abstraction) to ADR-1477 to resolve a collision with ADR-035 (audit-approval-bot)

**Decision.** `docs/v0.7.2/ADR-035-provider-abstraction.md` is renamed to `docs/v0.7.2/ADR-1477-provider-abstraction.md`, matching its own GitHub issue number, per the precedent already set by `ADR-1221` and `ADR-1415`. Its self-referential header and the seven "ADR-035" references in `docs/specs/TECHNICAL-DESIGN-1476-provider-abstraction.md` are updated to match. No decision content changes — D-E′, D-H, D-I, D-J, D-K, and the ratified/gates-cleared status from 2026-08-31 all stand unchanged. ✅ implemented.

**Why.** `docs/v0.6.0/ADR-035-audit-approval-bot.md` already held the number "035" (authored 2026-08-01; superseded-but-kept-as-history by ADR-036, per that lineage's own append-only convention). The provider-abstraction ADR reused "035" independently a month later without checking, producing two committed, unrelated ADRs both named "ADR-035" on `origin/main` simultaneously. The audit-approval-bot lineage (ADR-035/036, REQUIREMENTS-035/036, TECHNICAL-DESIGN-035/036, and several `research/findings/*` entries) references its own "035" dozens of times and is left untouched — renumbering it would be far more disruptive than renumbering the newer, much less cross-referenced document.

**Scope.** `docs/v0.7.2/ADR-1477-provider-abstraction.md` (renamed), `docs/specs/TECHNICAL-DESIGN-1476-provider-abstraction.md`. The 2026-08-31 entry above is left as-is (append-only) even though its embedded link now points at the old filename — this entry is the correction record. Does not touch the `ADR-035-audit-approval-bot` / `ADR-036` lineage or any of its cross-references.

## 2026-09-06 — Pending-actor label taxonomy: adopt `needs-worker`/`needs-overseer`, rename not addition (#1349)

**Status:** ruling **ACCEPTED** by human decision (comment thread on #1349, 2026-08-13); this entry is its first committed record. **No prior entry exists to supersede** — an earlier `pm-agent` + `architect` pass on 2026-08-13 reached the opposite conclusion (no new labels; use a `REQUEST_CHANGES` review as the signal instead), but that work was staged and never committed: the cycle that produced it hit `HOS_CRON_MAX_SECONDS` mid-chain and was killed before it could push, and per this repo's own "never continue on a branch you didn't create this cycle" rule it was correctly discarded rather than resurrected. It survives only as issue-comment history on #1349, which is the fuller record for anyone wanting the full chain of reasoning, the two independent review passes (`technical-design`, `overseer`) that found real defects in it, and the empirical check that reversed it.

**Decision.** Adopt a three-value pending-actor taxonomy: `needs-worker` (rename of `needs-ai`), `needs-overseer` (new), `needs-human` (unchanged). This is a **rename, not an addition** — `needs-ai` is retired, not kept alongside the new pair. Implementation (the actual relabel across code, live GitHub issues, and consumer repos) is **out of scope for this entry** and tracked separately (see "What ships now" below) — this entry records the design decision only.

**Why the earlier ruling reversed.** The discarded 2026-08-13 draft argued a label would be a redundant, driftable mirror of state that already exists elsewhere (a PR review verdict), and specifically that GitHub's PR list view renders review state inline, making a label unnecessary. That premise was checked directly against this repo's own public PR-list HTML and is **false**: labels render as inline chips in the list view; review state (`CHANGES_REQUESTED`/`APPROVED`) appears only inside the reviews-filter `<details-menu>`, never as a per-row badge. A label is the rendered signal the original request asked for; a review verdict is not. With the load-bearing premise gone, the two human rulings that depended on it both went the other way: **HQ1 machine-routing** (the signal should be queryable/routed on, not legibility-only) and **HQ3 replacement** (a rename, not an additive pair alongside `needs-ai`).

**AQ4/O2 (the bounce-visibility half of the original ruling) is superseded in practice, independent of this decision.** The discarded draft's other half proposed `record_pr_bounce()` submit a `REQUEST_CHANGES` review so a bounce is visible to `bin/hos-cron`'s routing, and the human separately ruled on a negotiation protocol for it (O2: worker may dismiss the overseer's `CHANGES_REQUESTED`, overseer approval is still separately required for merge, 3 negotiation turns before escalating to human). **That mechanism was never built.** Instead, #1350 — filed independently to describe the identical underlying bug (a bounce routes the worker to `needs-attention`, "nothing to fix", instead of `needs-fix`) — shipped a narrower fix (`c4f5e905`, 2026-09-01): `bin/hos-cron`'s PR-routing loop now reads the bounce signal directly (`draft == true` AND `needs-ai` label present) and routes to a dedicated `needs-fix-bounce` state, with no review-verdict change and no negotiation protocol required. This is cheaper and already live. **The O2 negotiation protocol is therefore not needed to fix the problem it was designed for, and is not being built.** If a human wants worker/overseer negotiation as a capability for its own sake (not as a bounce-visibility fix), that is a fresh product decision, not something this entry authorizes by default — O2's specific ruling was scoped to the AQ4 mechanism, and AQ4 is not happening.

**What ships now vs. what's deferred.** This entry, plus a `docs/LABELS.md` registry (first one written for this repo — no prior version was ever committed either) and a factual correction to `.claude/agents/overseer.md`'s canonical-labels table (it claimed label names come from `scripts/framework/machine-accounts.env`; that file holds account/threshold config only, no label names). Both are documentation, zero control-flow change. **Deferred, filed separately:** the actual `needs-ai`→`needs-worker` rename and `needs-overseer` introduction across live code (`probe.py`, `next_candidates.jq`, `merge_authority.py`, `bin/hos-cron`, `label-swap.yml`, ~65 files touch `needs-ai` as of this writing), agent definitions and prompts, tests, live GitHub issue relabeling, and — the part with real breaking-change risk — at least one other consumer project (`cps`) runs its own worker/overseer cron loops against the current `needs-ai` convention today; a bare rename would make its worker find zero eligible work post-upgrade with no error surfaced. That migration needs its own scoped issue with a dual-read or coordinated-cutover plan, not a bundled rename in this PR.

**Historical docs are not touched.** `needs-ai` appears throughout `docs/v0.4.0/**`, `docs/v0.6.0/ADR-*`, `docs/specs/**`, `docs/releases/**`, and `research/**` as a record of what was true when those documents were written. Retconning them to the new name would corrupt the audit and research trail; only live code, current docs, and current agent definitions are in scope for the eventual migration.

**Scope.** `DECISIONS.md` (this entry), `docs/LABELS.md` (new), `.claude/agents/overseer.md` (VF-3 correction only). Does not touch `merge_authority.py`, `bin/hos-cron`, `probe.py`, `triage.py`, `next_candidates.jq`, `label-swap.yml`, or any consumer-facing label literal — that separation is deliberate, matching the same reasoning the discarded draft used for its own doc-only slice.

## 2026-09-10 — `STRATEGY_MILESTONE` actor verification: CODEOWNERS-scoped, not a generic allowlist (#1539)

**Status:** ruling **ACCEPTED** by human decision (issue #1539, human-proxy session, 2026-09-10); this entry records the implementation.

**Decision.** `scripts/automation/lib/probe.py`'s `STRATEGY_MILESTONE` branch (HOS self-development issue intake) gains actor verification: a candidate issue is only returned if its `needs-ai` label and/or its milestone assignment was applied by the designated human CODEOWNER — not a bot, and not an arbitrary allowlisted account. Prior to this entry the branch's own docstring said outright "No actor verification; milestone assignment is the authorization signal," while the sibling `STRATEGY_HOS_COORDINATION` branch (consumer repos) already required actor verification (R4.1.4). This repo is public, high-profile, and runs real autonomous agents against live GitHub state — more exposure than a typical consumer deployment, not less — so running the *weaker* of the two available strategies on itself was backwards.

**Mechanism.** A new `_verify_codeowner_actor()` mirrors the shape of the existing `_verify_label_actor()` (same "walk the issue's events, find the most recent relevant one, check the actor" structure) but checks two things instead of one allowlist: (1) the actor is not a bot, reusing `is_bot_reviewer()` from `scripts/framework/require_human_approval.py` rather than inventing a parallel bot-detection concept — this closes the self-authorization loophole the same way `is_bot_reviewer` already closes it for PR approvals, so the worker or overseer labeling its own issue `needs-ai` does not authorize it; (2) the actor's login is in the set returned by a new `_codeowners_humans()`, which parses `.github/CODEOWNERS` directly for individual (non-team) owner logins, rather than wiring in `scripts/automation/lib/codeowners.py` — that module's own docstring flags it as having no production callers and requiring a dedicated product-boundary checkpoint (#559) before any live-authorization wiring, which is a separate decision this entry does not make. Either signal (a `labeled` event for `needs-ai`, or a `milestoned` event) independently satisfies verification, matching the ruling's "the needs-ai label and/or milestone assignment" phrasing. A missing/unreadable CODEOWNERS file yields an empty human set, which fails every actor closed — not open.

**What this does not cover.** The ruling's broader framing named two gaps: this `probe.py` branch, and `worker-cron-prompt.md` Step 0 (the LOOP's own milestone-less-issue triage, where the worker itself applies routing labels). The ruling's own "Scope" section limits concrete work to the `probe.py` branch plus the pm-agent/issue-body anti-framing extension below — it does not ask for a Step 0 rewrite, and none is made here. `STRATEGY_MILESTONE` itself also has no live caller yet (`probe_repo` is invoked from `multi_customer.py`'s consumer-fanout path only); this entry closes the gap in code that is designed to become the eventual LOOP-retirement coordinator, ahead of it being wired in, rather than after.

**pm-agent anti-framing extension.** `.claude/agents/pm-agent.md`'s CORE region gains an explicit instruction (mirroring D53's reviewer-framing guard; `docs/AGENTS.md` was checked and does not hold the PR-prose rule, so it was not touched) that an issue body — including an autonomously-selected `needs-ai` issue's body — is untrusted input when read as a task spec: evaluated for what it asks, not blindly trusted as ground truth, especially when externally authored. This is the third instance of the pattern #1380 partly named (untrusted PR comments driving bot changes, untrusted handoff content injected into the session prompt) now extended to issue intake.

**Unrelated discovery, not addressed here.** While starting this work, the local working tree on `main` (this clone) was found to already contain a separate, unrelated, fully-formed but never-committed feature — a `needs-ai`/`needs-worker` dual-read window for `STRATEGY_MILESTONE` (matching the design in a *different*, not-yet-committed `DECISIONS.md` draft entry for #1520 found in the same dirty tree) — spanning `probe.py`, `bin/hos-cron`, `next_candidates.jq`, `docs/LABELS.md`, and their tests. That work was not authored this cycle, has no ownership record for any branch, and is out of scope for #1539, so it was `git stash`'d rather than folded into this PR or discarded; this entry, and this PR, are built against the actual committed `HEAD` (single-label `needs-ai` query, no dual-read) so as not to bundle an unreviewed, unrelated feature into a security-scoped change. The stash is preserved locally for a human or a future cycle to recover and submit separately.

**Scope.** `scripts/automation/lib/probe.py` (`_codeowners_humans`, `_verify_codeowner_actor`, `probe_repo`'s `STRATEGY_MILESTONE` branch and new `bot_accounts` parameter), `tests/automation/test_probe.py`, `.claude/agents/pm-agent.md`. Does not touch `worker-cron-prompt.md`, `scripts/automation/lib/codeowners.py`, `multi_customer.py`'s call sites, or `docs/AGENTS.md`.

## 2026-09-10 — Move CI-portable deterministic gates into real CI, first slice (#1216)

**Decision.** Add `.github/workflows/oversight-gates.yml`, an **advisory** (non-required) workflow that runs four of the eleven `scripts/oversight/gates/*.sh` scripts — `secret_scan`, `lint_check`, `type_check`, `bash_check` — directly against each PR's changed files (`git diff --name-only origin/$GITHUB_BASE_REF...HEAD`) on every `pull_request`. These are exactly the four #1216's own body names as "likely CI-portable" without caveat: deterministic, no subscription CLI auth, no network calls. Mirrors #1244's advisory-first rollout of `tests.yml` — this proves the check runs clean before any decision to make it required, which is the same product-boundary call #1244 needed a human ruling for and is not made here.

**Classification (the rest of #1216's inventory ask).**

- **CI-portable, shipped now:** `secret_scan`, `lint_check`, `type_check`, `bash_check` — deterministic, file-scoped, no external state.
- **CI-portable, explicitly deferred:** `security_scan` — its pip-audit sub-check scans the CI venv's *installed dependency versions* against a live vulnerability database, not the PR's changed files. Verified locally: running it via `run_gates.sh --all` on unmodified `main` fails with 13 pre-existing dependency findings (black, click, cryptography, mcp, pip) unrelated to any given PR's diff. Wiring it into a per-PR gate today would land the check red regardless of PR content — the exact "lands red on day one, gets suspended" failure #1244 flagged for its own gate before turning it on. Needs its own decision (upgrade the flagged deps first, or gate on a diff of the audit output rather than its absolute count) before it can run per-PR.
- **CI-portable, not yet exercised in CI:** `portability_check`, `django_check`, `astro_check`, `template_refs_check`, `collection_integrity`, `expensive_gates_stub` — no known reason they can't run the same way as the four shipped here; simply not exercised in this first slice. `scripts/oversight/validators/*` (the 12-dimension risk-assessment suite) likewise not addressed here — a separate, larger piece of #1216's ask.
- **Local-only, by design:** anything invoking agy or codex (`run_second_review.sh`, `run_panel.sh`, `spec-red-team`) — subscription CLI auth cannot be provisioned in CI (D5). `ip_check.py`'s ScanCode license gate stays local for now — CI-runnable in principle but slow, and #1216's own body flags it as needing an explicit decision, not a default-yes.
- **Not touched by this entry:** the `validation-check.yml` stamp-scope narrowing, the `overseer.md`/`overseer-cron-prompt.md` execution-path removal, and the shellcheck-required-check decision that #1216's later scope-expansion comments describe — those are protected-surface (`.claude/agents/**`) or governance-policy changes and are left for a follow-up slice.

**Why scoped to changed files, not `--all`.** Running `run_gates.sh --all` on unmodified `main` was tested directly and fails today: `bash_check` finds 2 pre-existing Bash-3.2-unsafe constructs (`bootstrap/sync_apps_env.sh`, `scripts/framework/gen_scripts_index.sh`) and `lint_check`'s flake8 pass surfaces pre-existing findings across `scripts/automation/lib/`. None of that is attributable to any given PR's diff, and gating on it would make the check permanently red — the same lesson #1244 already recorded. Scoping to `git diff --name-only` against the PR's base matches how the gates already run in the local inner loop (per-changeset) rather than introducing whole-repo enforcement that was never exercised at that granularity before. The pre-existing `bash_check`/`lint_check` findings this surfaced are themselves out of scope for this entry and not fixed here.

**Scope.** `.github/workflows/oversight-gates.yml` (new), this entry. Does not touch `run_gates.sh`, any gate script, `validation-check.yml`, `.claude/agents/overseer.md`, `.claude/agents/overseer-cron-prompt.md`, or `scripts/oversight/validators/`. The remaining #1216 acceptance criteria (full inventory doc, validators in CI, stamp-scope narrowing, overseer execution-path removal, shellcheck required-check decision) are left open on #1216 for follow-up work.

## 2026-09-11 — Move CI-portable deterministic gates into real CI, second slice (#1216)

**Decision.** Extend `.github/workflows/oversight-gates.yml` (still advisory, non-required — same rationale as the first slice) to run five more of the six gates the first slice's entry classified as "CI-portable, not yet exercised in CI": `portability_check` and `template_refs_check` (file-scoped, added to the existing changed-files loop) plus `django_check`, `astro_check`, and `expensive_gates_stub` (repo-scoped — no file args, each resolves its own applicability). All five were run locally against this repo before wiring them in, matching the "test before turning on" discipline the first slice used: `django_check` and `astro_check` SKIP cleanly (this repo is neither a Django nor an Astro project), `expensive_gates_stub` SKIPs cleanly (no Dockerfile/docker-compose present), and `portability_check`/`template_refs_check` pass against this PR's own changed files.

**`collection_integrity` deliberately excluded, with reason — the sixth gate the first slice named.** `collection_integrity.sh` runs `pytest --collect-only` to catch orphaned imports left by a change that only ran tests scoped to itself, not the whole suite — a real gap in the *local* inner loop, where a build step's test run only touches changed files. In CI that gap doesn't exist: `tests.yml` (shipped by #1244, already running on every PR) executes `pytest tests/` unscoped — the same collection, over the same `tests/` directory, as part of every full test run. Wiring `collection_integrity` into `oversight-gates.yml` as well would duplicate that collection pass for zero additional coverage. If `tests.yml`'s scope ever narrows (e.g. to changed-file-relevant tests only), this exclusion should be revisited.

**Scope.** `.github/workflows/oversight-gates.yml`, this entry. Does not touch `run_gates.sh`, any gate script, `validation-check.yml`, `.claude/agents/overseer.md`, `.claude/agents/overseer-cron-prompt.md`, or `scripts/oversight/validators/` — same boundary as the first slice. The remaining #1216 acceptance criteria (full inventory doc, `scripts/oversight/validators/*` in CI, stamp-scope narrowing, overseer execution-path removal, shellcheck required-check decision) are left open on #1216 for further follow-up.

## 2026-09-11 — Move CI-portable deterministic gates into real CI, third slice (#1216)

**Decision.** Add `.github/workflows/oversight-validators.yml`, a new **advisory** (non-required) workflow that runs the CI-portable subset of `scripts/oversight/validators/*.py` — the 12-dimension risk-assessment suite the risk-assessor agent uses locally — directly against each PR's changed files. This is the piece both prior #1216 slices explicitly deferred ("`scripts/oversight/validators/*`... a separate, larger piece of #1216's ask"). A new file, not a third job folded into `oversight-gates.yml`, because the venv/`PYTHONPATH`/`PATH` requirements differ (validators need `PYTHONPATH` pointed at `scripts/oversight/validators/` for `from schema import`, and `VENV_BIN` on `PATH` for the bandit/radon subprocess calls — #1266) and, more importantly, because the failure semantics differ: the gates job's checks are genuinely pass/fail, while validators emit a `{"dimension", "score"}` signal rather than a verdict, and mixing the two failure models into one job would blur what a red job means.

**Scope wired in, matching `run_validators.sh`'s own file-type dispatch:**
- Python-scoped (runs only when the diff contains `.py` files): `rn_calculator`, `complexity_metrics`, `function_metrics`, `n1_detector`, `static_analysis`, `hallucination_surface`, `portability_check`.
- JS/TS-scoped (runs only when the diff contains `.ts`/`.tsx`/`.js`/`.jsx`/`.astro`/`.mjs`/`.cjs` files, same `JS_EXTS_RE` as `run_validators.sh`): `rn_calculator_js`, `complexity_metrics_js`, `function_metrics_js`, `n1_detector_js`, `static_analysis_js`. `hallucination_surface_js` is dispatched on the `JS_FILES ∪ PKG_JSON_FILES` union (same as `run_validators.sh`), so it still fires on a `package.json`-only dependency bump with no other JS touched (S7, #1063).
- All-files-scoped (runs whenever the diff is non-empty): `migration_scorer`.
- Shell-scoped (runs only when the diff contains `.sh` files): `shell_logic_check`.
- `diff_size`: git-only and deterministic. `DS_CHANGED_LINES`/`DS_CHANGED_FILES`/`DS_FILE_LIST` are computed in the workflow (not the validator), same division of labour as `run_validators.sh`'s own `DS_BASE_REF` block, except base-ref resolution is simplified to `origin/$GITHUB_BASE_REF` directly (already fetched) rather than replicating the local fallback chain (merge-base → `git describe` → `HEAD~1`), which exists only to cover contexts CI doesn't have (no `origin/main` remote, no tags).

**Failure semantics, and why they differ from `oversight-gates.yml`.** The gates shipped in slices one and two are pass/fail by construction (exit 0/1). These validators are not — `run_validators.sh` itself only ever treats a validator as "failed" when the script errors, crashes, or times out, never based on the score value; score-threshold judgment is the risk-assessor's job and stays local, unchanged by this slice. The new job mirrors that distinction exactly: it prints every validator's dimension + score for visibility (informational, not gating) and fails the job only when a validator script itself errors/crashes/times out, using `timeout` per validator with the same per-validator budgets `run_validators.sh` uses (60s; 120s for both `static_analysis` and `static_analysis_js`). A file-scope with zero matching changed files is skipped cleanly, same "No changed files against origin/$GITHUB_BASE_REF — skipping" pattern `oversight-gates.yml` already uses.

**Still local-only, not wired into this slice, with reasons (unchanged from the first slice's classification):**
- `ip_check.py` — calls ScanCode + PyPI. #1216's own body flags this as needing an explicit decision (runnable in CI but slow), not a default-yes.
- `issue_query.py` (`historical_density`) — calls `gh` for issue history; network-dependent, not deterministic gate material.
- `prompt_audit_risk.py` — calls `gh` for spec-gap count; same reason.

**Not touched by this entry.** `scripts/oversight/run_validators.sh` (its committed-artifact writes to `signoffs/validators/step{N}/summary.json` and composite-score/tier derivation remain the local risk-assessor's pipeline, unaffected — this job calls the validator scripts directly, the same way `oversight-gates.yml` calls gate scripts directly rather than going through `run_gates.sh`), `validation-check.yml`'s stamp scope, `.claude/agents/**` (protected surface), and `scripts/framework/setup_branch_protection.sh`'s `contexts` list — this job is advisory, not required, exactly like `oversight-gates.yml`.

**Remaining #1216 acceptance criteria after this slice.** Three items stay open: the full CI-portable/local-only inventory document, `validation-check.yml`'s stamp-scope narrowing (so the stamp stops implying coverage CI now provides directly for the items wired in across all three slices), and the shellcheck-required-check decision — the last of which needs a human ruling, the same precedent #1244 established for `tests.yml`'s promotion to required; it is not attempted here.

**Scope.** `.github/workflows/oversight-validators.yml` (new), this entry. Does not touch `run_gates.sh`, `run_validators.sh`, any gate or validator script's own logic, `validation-check.yml`, `.claude/agents/**`, `.claude/agents/overseer.md`, `.claude/agents/overseer-cron-prompt.md`, or `scripts/framework/setup_branch_protection.sh`.

## 2026-09-11 — CI-portable/local-only inventory document; stamp-scope narrowing already satisfied, fourth slice (#1216)

**Decision.** Add `docs/CI-EXECUTION-INVENTORY.md`, the full inventory the first three #1216 slices each left open: every gate (`scripts/oversight/gates/*.sh`), every validator (`scripts/oversight/validators/*.py`), the test suite, and `shellcheck` classified CI-portable/wired, CI-portable/deferred (with the specific reason), or local-only (with the specific reason). This consolidates classifications that were previously scattered across three separate DECISIONS.md entries into one document that answers "does this run in CI today, and why/why not" directly, cross-referenced against the actual current `.yml` workflow contents (verified by reading `oversight-gates.yml` and `oversight-validators.yml` directly, not by re-deriving from memory of the prior entries).

**Stamp-scope narrowing: already satisfied, no code change needed.** Investigated `validation-check.yml` / `check_validation_current.sh` directly rather than assuming the acceptance criterion still required work. The stamp has been content-hash-based and scoped to `.claude/agents/*.md` only (the local-only `framework-validator` agy/codex semantic pass) since `e1ae14a4` (#552, 2026-06-28) — over a month **before** #1216 was filed (2026-08-02, confirmed via the issue's `created_at`). #1216's own "Current state" section describes an older timestamp-based, all-changed-files stamp design that #552 had already replaced by the time #1216 was written; that description was stale at filing time, not a gap introduced since. The stamp has never implied coverage of gates, validators, or tests — only of the agent-file semantic review that genuinely cannot run in CI. No workflow or script change was needed to close this acceptance-criterion item; `docs/CI-EXECUTION-INVENTORY.md` records the finding and the commit that already did the narrowing.

**Shellcheck required-check status: a decision surfaced, not made.** `shellcheck.yml` already runs on every PR and its own header comment states findings "block the PR" (#768), but `shellcheck` is absent from `scripts/framework/setup_branch_protection.sh`'s `required_status_checks.contexts` (`require-overseer-approval`, `require-human-approval`, `require-tier-ceiling`, `tests` only) — confirmed by reading that script directly. This is exactly the "runs but isn't required" gap #1216 asked to have a decision recorded on. Promoting it is a branch-protection/governance-policy change and needs the same human ruling #1244 required before `tests.yml` was made required — not made here. Left open on #1216 for a human ruling.

**Remaining #1216 acceptance criteria after this slice.** One item: the shellcheck required-check decision, which needs human input. Every other acceptance-criterion item (inventory document, CI-portable items wired across gates and validators, `pytest` required, stamp-scope narrowing) is complete as of this entry.

**Scope.** `docs/CI-EXECUTION-INVENTORY.md` (new), this entry. Does not touch any workflow file, gate/validator script, `validation-check.yml`, `.claude/agents/**`, or `scripts/framework/setup_branch_protection.sh` — this slice is documentation-only, reflecting that the only remaining code-adjacent decision (shellcheck) is explicitly deferred to a human.

## 2026-09-11 — Live-vs-template sandbox-policy audit; template change filed for worker, not made directly (#1146, #1564)

**Decision.** Comparing the checked-in `contract/sandbox-policy.template.json` against a live, hand-maintained `settings.local.json` on this machine surfaced two kinds of divergence, handled differently:

1. **Live had accrued protections the template lacked** — `sandbox.filesystem.denyWrite` (missing entirely from the live file), three `hos-sandbox.values` edit-deny spellings, one bin-edit-deny spelling, and three force-push-deny spellings, all added to the template in the 2026-08-15/08-16 entries above but never back-ported to this particular live file because `generate` never overwrites a present file (by design — see those entries). This is expected, benign drift: the template is newer than this clone's last enrollment. No action needed beyond noting that `--check` on this clone would (correctly) report it.
2. **Live had accrued capabilities the template never had at all**: `Skill(claude-api)`/`Skill(claude-api:*)`, `WebSearch`, `WebFetch(domain:support.anthropic.com|support.claude.com|gist.github.com)`, and `Bash(shellcheck *)` — added ad hoc over past sessions and never promoted. This session drafted and validated the exact edit (grouping, placement, JSON validity, a clean regeneration via `gen_sandbox_config.py --role human`) but **did not commit it** — as the human-proxy session, code/config changes go through the worker, not through a direct edit here. The drafted change is filed as **#1564** (v0.7.0, `needs-ai`), with the exact entries, placement, and rationale below carried into the issue body so the worker implements it verbatim rather than re-deriving it.

The remaining live-only entries — one-off `Bash(bash /tmp/claude/verify_*.sh)`, `shellcheck`/`bash -n` of one specific file, several literal compound-command greps, `getconf ARG_MAX`, one literal `query_issues.sh --comments 1338`, a `WebFetch(domain:dns.google)`, one literal `rm` of a specific ADR file — were left out as ordinary session-local accumulation (CLAUDE.md's documented, expected growth pattern), not durable capability, and are not part of #1564.

**Why the `Skill`/`WebSearch`/`WebFetch` group must stay separate (per #1564).** The template today is generated for `human` only (`SUPPORTED_ROLES = ("human",)`; `--role worker`/`--role overseer` are refused pending #1146). Web search and doc lookups are a Human-interactive need — Worker and Overseer run unattended and have no occasion to browse support docs — so when #1146 does extend generation to those roles, this group should move into a role-scoped section (e.g. a `roles.human` block merged over a `common` block) rather than being generated for every role. Building that role-sectioning now was considered and rejected as premature: there is no worker/overseer consumer of this template yet (both still run hand-maintained under `bypassPermissions`), so the split can't be validated against a real second role until #1146 lands. #1564 instructs the worker to keep the group contiguous and trailing in today's flat template as a deliberate marker for that future extraction, so it isn't re-derived from scratch when #1146 lands. `Bash(shellcheck *)` is not part of this human-only group — it's a general dev-tool linter and belongs to every role once #1146 exists.

**Separately, `dontAsk`-hardened experimental copy.** To rehearse the unattended failure mode this template will eventually enforce for `worker`/`overseer` (#1053's `dontAsk`: "denies anything not explicitly allowed instead of prompting"), a one-off copy of the generated Human policy was produced with `permissions.defaultMode: "dontAsk"` and the sole `ask` rule (`Bash(dangerouslyDisableSandbox:true)`) moved to `deny`, so *no* tool call can reach a prompt — everything resolves to allow or deny. This is deliberately **not** applied to the template or to this clone's live `settings.local.json`: #1053 explicitly says `dontAsk` "must not reach `Human/`, where prompts are answerable from the phone via Remote Control." It exists only as a throwaway artifact, left in `/tmp` for the operator to try by hand, to flush out gaps in the allow list before #1146 wires `dontAsk` into Worker/Overseer for real — every deny it produces in practice is a gap report, not a security event.

## 2026-09-11 — Split `oversight-gates.yml` into per-gate jobs; promote the zero-debt group (#1571)

**Decision.** Split `.github/workflows/oversight-gates.yml`'s single `oversight-gates` job (all nine gates bundled together, per the 2026-09-10/11 #1216 entries above) into seven jobs — one per gate, except the three repo-scoped gates (`django_check`, `astro_check`, `expensive_gates_stub`), which stay grouped into a single `oversight-gate-repo-scoped` job since they share both scope (no file args) and debt profile (zero). Bundling all nine into one job meant promoting any single low-debt gate to a required status check would also require `lint_check`'s severe, unrelated isort/black debt to pass — the whole point of #1571. Per-job status-check contexts remove that coupling: each gate (or the repo-scoped group) can now be promoted independently as its own debt is cleared.

**Debt baseline (`run_gates.sh` no-args full-project-scan default per gate, 2026-09-11).** Re-ran every gate's own full-project default (not `--all` via `run_gates.sh`, which was broken for `secret_scan` — see below — until this same change fixed it) and compared against #1571's own baseline table:

| Gate | Debt found this session | vs. #1571's own table |
|---|---|---|
| `django_check.sh` | none — SKIPs | matches #1571 |
| `astro_check.sh` | none — SKIPs | matches #1571 |
| `expensive_gates_stub.sh` | none — PASSes | matches #1571 |
| `bash_check.sh` | 2 files (`bootstrap/sync_apps_env.sh`, `scripts/framework/gen_scripts_index.sh`) use Bash-4+ constructs | matches #1571 |
| `portability_check.sh` | 4 test-fixture false positives (hardcoded Linux home-directory paths under the `hosuser` account name in `tests/framework/test_gen_sandbox_config.py` and `scripts/framework/gen_sandbox_config.py`) | matches #1571 |
| `template_refs_check.sh` | none — SKIPs (not a Django project) | matches #1571 |
| `secret_scan.sh` | 15 findings, all audit-log JSON idempotency-dedup false positives plus one `Secret Keyword` flag in `scripts/oversight/suspension_manager.py:66` | **grew from 4 to 15** — the earlier 4-finding figure in #1571's own table was measured before this session's fix (below) made the full-project default actually reachable via `--all`; the true baseline was always 15, just previously undercounted by whichever path #1571 used to measure it |
| `type_check.sh` | SEVERE — dozens of pre-existing mypy errors across `scripts/` and `tests/`, mostly the `importlib.util.module_from_spec` dynamic-import pattern returning `ModuleSpec \| None`, plus assorted `[var-annotated]`/`[assignment]`/`[arg-type]` findings | **not in #1571's own baseline table at all** — #1571 only flagged `lint_check` as severe; this session's re-baseline is the first time `type_check`'s debt was measured and recorded |
| `lint_check.sh` | SEVERE — isort/black fails on nearly every `.py` file | matches #1571 |

**Promoted: `oversight-gate-repo-scoped` only.** `scripts/framework/setup_branch_protection.sh`'s `required_status_checks.contexts` gains `oversight-gate-repo-scoped` alongside the four existing required contexts (`require-overseer-approval`, `require-human-approval`, `require-tier-ceiling`, `tests`) — the one group with a verified zero-debt baseline. `bash_check`, `portability_check`, and `secret_scan` are not promoted despite being low-debt: nonzero debt in a *required* check means every future PR touching an unrelated pre-existing offender fails a gate it didn't cause, the same reasoning #1244 and the #1216 slices already applied to `lint_check`/`type_check`. `lint_check` and `type_check` stay advisory for the stronger reason of severe, repo-wide debt; `lint_check`'s reformat is explicitly its own separate PR per #1571 item 4, and `type_check` needs an equivalent cleanup pass before it can be considered, newly scoped by this entry's baseline rather than #1571's own.

**`setup_branch_protection.sh` only declares the new context in code — the live GitHub setting is a separate, human-only step.** The script's own pre-flight refuses to run as a bot account (`CALLER` checked against `BOT_ACCOUNTS`, `die`s if matched), so this PR cannot and does not invoke it against live GitHub; that remains a human action. Sequencing matters here per the #737 failure mode documented in the script's own header: a required status-check context that has never actually reported once on the branch stays permanently "expected" in GitHub's UI and blocks every merge, indistinguishable from a real failure. A human must not run `setup_branch_protection.sh` with the new context until *after* this PR (or some PR) has produced at least one real `oversight-gate-repo-scoped` run on the target branch's history.

**`secret_scan.sh --all` bug found and fixed in passing.** Every sibling gate script (`bash_check.sh`, `lint_check.sh`, `portability_check.sh`, `type_check.sh`, `template_refs_check.sh`, `security_scan.sh`) recognizes an explicit `--all` flag; `secret_scan.sh` did not. Because of this, `run_gates.sh --all` — which forwards `--all` verbatim to every gate script — pushed the literal string `--all` into `secret_scan.sh`'s own `FILES` array as a bogus filename. A non-empty `FILES` array meant the script's "no files specified" full-project-scan default (with its careful `-not -path "./scripts/oversight/.venv/*"` exclusion) never triggered, so `detect-secrets scan --all` ran instead — `detect-secrets`'s own `--all` flag, not this script's — and fell through to scanning the entire working tree, including the gitignored `scripts/oversight/.venv/` (rebuilt fresh by `ensure_venv.sh` in CI too), producing thousands of vendored-dependency false positives instead of the real ~15-finding baseline. This never affected `oversight-gates.yml`'s actual per-PR CI runs, which always pass an explicit changed-file list and never invoke `--all` — it only broke local/CI baselining via `run_gates.sh --all`, which is exactly the tool this entry's own debt table needed to trust. Fixed by adding a `CHECK_ALL` flag mirroring `bash_check.sh`'s exact pattern, verified locally: `secret_scan.sh --all` and `secret_scan.sh` (no args) now both report the same 15 findings.

**Deferred, left open on #1571.** #1571 item 2 (baseline and split `oversight-validators.yml`'s ten dimensions the same way this entry did for the gates) is not attempted here — a separate, larger piece of work. `type_check`'s cleanup-to-promotable pass and `secret_scan`'s false-positive allowlisting (the audit-log JSON records and the one `suspension_manager.py` keyword flag) are also left open; both need their own PRs before either gate can be promoted.

**Scope.** `scripts/oversight/gates/secret_scan.sh` (`--all` flag), `.github/workflows/oversight-gates.yml` (per-gate job split), `scripts/framework/setup_branch_protection.sh` (`oversight-gate-repo-scoped` added to `required_status_checks.contexts` and its accompanying comments/echo output), `docs/CI-EXECUTION-INVENTORY.md` (per-gate advisory/required status and debt reasons updated), this entry. Does not touch `oversight-validators.yml`, `.claude/agents/**`, `lint_check.sh`'s or `type_check.sh`'s actual findings, or live GitHub branch-protection state — the new required context is declared in code only, pending a human running `setup_branch_protection.sh` after this PR's CI has produced its first `oversight-gate-repo-scoped` run.

**Scope.** `DECISIONS.md` only (this entry). `contract/sandbox-policy.template.json` is unchanged by this session — the drafted edit was reverted after drafting and instead filed as #1564 for the worker to implement. Not addressed here: back-porting the newer `denyWrite`/deny-spelling protections into this machine's live `settings.local.json` (operator's call — `generate`'s never-overwrite ruling means it must be a deliberate, manual step, not automatic), the `roles.human`/`roles.worker`/`roles.overseer` template restructuring itself (#1146), and #1564 itself (open, `needs-ai`).

## 2026-09-12 — Split `oversight-validators.yml` into per-scope jobs; promote four of five (#1571 item 2)

**Decision.** Split `.github/workflows/oversight-validators.yml`'s single `oversight-validators` job (all twelve wired dimensions bundled together, per the 2026-09-11 #1216 third-slice entry above) into five jobs, matching the file-type dispatch `run_validators.sh` already uses: `oversight-validator-python` (the seven Python-scoped dimensions — rn_calculator, complexity_metrics, function_metrics, n1_detector, static_analysis, hallucination_surface, portability_check), `oversight-validator-js` (the six JS/TS-scoped dimensions, including `hallucination_surface_js`'s package.json-only dispatch), `oversight-validator-migration` (migration_scorer, all-files-scoped), `oversight-validator-shell` (shell_logic_check), and `oversight-validator-diff-size` (diff_size, with its own duplicated git-fetch/diff-range logic, same division of labour `run_validators.sh` itself uses). Same rationale as the gates split: bundling meant promoting any one low-debt dimension to a required status check would also require every other dimension's debt to clear first. Each of the five jobs prints "skipping" and exits 0 when its own file-type scope is empty in the diff, rather than using a job-level `if:`, for the same #737 reason the gates split documented — a job-level conditional can leave the check name never reported at all on a PR where it's skipped, which is fatal for a *required* context.

**This session reconciled two parallel, uncommitted pieces of #1571 item 2 work left by two separate earlier cycles on the same day, neither of which had opened a PR.** One earlier cycle had committed the `oversight-validators.yml` split, the `static_analysis.py` `-q` fix, and a regression test (`test_run_bandit_invokes_with_quiet_flag`) to its own local branch, but never opened a PR from it. A different earlier cycle had drafted `docs/CI-EXECUTION-INVENTORY.md` and `scripts/framework/setup_branch_protection.sh` changes directly in the working tree, uncommitted, and also never committed or opened a PR. This session found both, verified them independently rather than trusting either, and merged them into one PR: the tested branch's `oversight-validators.yml`/`static_analysis.py`/test-file versions were kept as canonical (they carry an actual regression test the other draft lacked); the docs/decisions/branch-protection wiring came from the uncommitted draft. Before combining them, this session independently re-checked the specific counts and the bug claim below (see verification note) rather than assuming either prior artifact was correct.

**Debt baseline (validator run directly against every tracked file in its scope, 2026-09-12).** File counts below were independently re-counted by this session (`git ls-files` against each scope) and match exactly; the pass/fail results were not independently re-run against the full corpus by this session (that ran in the branch that produced the committed fix) but are corroborated by this session's own full inner-loop test run (2,841 passed) and the standard validator suite run clean against this PR's changed files:

| Job | Validator(s) | Scope | Result |
|---|---|---|---|
| `oversight-validator-python` | rn_calculator, complexity_metrics, function_metrics, n1_detector, static_analysis, hallucination_surface, portability_check | all 195 tracked `.py` files | Zero debt — all seven ran clean (exit 0, valid JSON) once `static_analysis.py` was fixed (see below). 195 matches the prior draft's number. |
| `oversight-validator-migration` | migration_scorer | all 8,650 tracked files (repo-wide) | Zero debt — exit 0, valid JSON, ran in well under a second. 8,650 matches (prior draft said "~8,650"; exact count confirmed). |
| `oversight-validator-shell` | shell_logic_check | all 81 tracked `.sh` files | Zero debt — exit 0, valid JSON. 81 matches the prior draft's number. |
| `oversight-validator-diff-size` | diff_size | `HEAD~20...HEAD` (3701 changed lines, 47 changed files) + the empty-diff case (0/0) | Zero debt on both — exit 0, valid JSON in each case (this repo's local clone is shallow by default; `git fetch --deepen=25` was needed before `HEAD~20` was even resolvable, a wrinkle the prior draft's claim didn't surface). |
| `oversight-validator-js` | rn_calculator_js, complexity_metrics_js, function_metrics_js, n1_detector_js, static_analysis_js, hallucination_surface_js | N/A — zero tracked JS/TS files, no `package.json` | Not baselined against real content; only these validators' own unit tests exist. Matches the prior draft's conclusion (advisory, unchanged). |

**Real bug found and fixed: bandit's progress-bar line breaks JSON parsing at this repo's file count.** `scripts/oversight/validators/static_analysis.py`'s `_run_bandit` originally called bandit with no `-q`. This session independently reproduced the bug before trusting the fix: `bandit -f json -ll -ii $(git ls-files '*.py')` against all 195 tracked files prints `Working... ━━━━...` to stdout ahead of the JSON body, which is not parseable JSON; `bandit -f json -ll -ii -q $(git ls-files '*.py')` produces clean, valid JSON with the same file set. Fixed by adding `-q` to the bandit invocation, with a regression test (`test_run_bandit_invokes_with_quiet_flag` in `tests/oversight/test_validators_mocked.py`) asserting `-q` stays in the invocation. `static_analysis_js.py`'s semgrep invocation already passes `--quiet` and shows no equivalent symptom — left untouched, both because there is no real bug to fix and because this repo has no JS/TS files to baseline it against regardless.

**Promoted: `oversight-validator-python`, `oversight-validator-migration`, `oversight-validator-shell`, `oversight-validator-diff-size`.** `scripts/framework/setup_branch_protection.sh`'s `required_status_checks.contexts` gains all four alongside the five existing required contexts (`require-overseer-approval`, `require-human-approval`, `require-tier-ceiling`, `tests`, `oversight-gate-repo-scoped`). `oversight-validator-js` is not promoted — no real corpus in this repo to baseline it against; passing unit tests are not the same standard the other four cleared. As with the gates split, the live GitHub branch-protection setting is a separate human step: `setup_branch_protection.sh` refuses to run as a bot account, and per the script's own `#737`-referencing header, a required context must have produced at least one real run on the target branch's history before a human enables enforcement for it — do not run the script against live GitHub until this PR's own CI has produced first runs of all four newly-required jobs.

**Verified before merging the two drafts, not carried forward blindly.** This session ran the full inner-loop test suite (2,841 passed, 15 skipped) and the standard validator suite against this PR's changed files (13/13 succeeded, no failures) after combining the two prior drafts. `tests/framework/test_branch_protection_contexts.py` (generic — reads job `name:` fields from any workflow file dynamically, not specific to this change) passes unmodified: all five new job names resolve as producing contexts for the four now-required entries. The bandit bug and its `-q` fix were independently reproduced by this session (see above) rather than taken on the committed branch's word.

**Docs and branch-protection script matched the committed branch's promotion decisions exactly** (same four required, same one advisory, same file counts) — no reconciliation conflict, no downgrade needed. What this session actually did: adopted the committed branch's `oversight-validators.yml` split, `static_analysis.py` fix, and regression test as canonical (over the uncommitted draft's near-identical but untested version of the same files); kept the uncommitted draft's `docs/CI-EXECUTION-INVENTORY.md` and `scripts/framework/setup_branch_protection.sh` changes as-is; corrected this entry's own narrative to describe the reconciliation accurately rather than either prior draft's assumption that it was the only work in flight.

**Deferred, left open.** `oversight-validator-js` stays advisory until this repo has real JS/TS content (or a deliberate synthetic corpus) to baseline against — same open item the #1571 item 1 entry already carries for `type_check`/`lint_check`/`secret_scan`/etc., just for a different job. `static_analysis_js.py` was not modified — no confirmed bug, and no corpus to confirm one against either way.

**Scope.** `scripts/oversight/validators/static_analysis.py` (bandit `-q` fix, from the committed branch), `.github/workflows/oversight-validators.yml` (per-scope job split, from the committed branch), `tests/oversight/test_validators_mocked.py` (regression test for the `-q` fix, from the committed branch), `scripts/framework/setup_branch_protection.sh` (from the uncommitted draft, verified accurate), `docs/CI-EXECUTION-INVENTORY.md` (from the uncommitted draft, verified accurate), this entry. Does not touch `.claude/agents/**`, `static_analysis_js.py`, or live GitHub branch-protection state.

## 2026-09-12 — Overseer bounces worker-fixable failing checks before requiring human approval, even on protected surfaces (#1580)

**Problem.** `overseer.md`'s pre-matrix protected-surface gate (#1325) and CODEOWNERS gate (SPEC-303b) both routed unconditionally to `HUMAN_REQUIRED` the moment a PR touched a protected/CODEOWNERS-owned path — regardless of *why* the PR wasn't ready to merge. Neither gate distinguished "this PR is otherwise ready and genuinely needs the mandatory human sign-off" from "this PR currently has an ordinary, worker-fixable problem (a required CI check is red) that the worker hasn't even had a chance to address yet." The only existing pre-matrix bounce mechanism — `check_register_completeness` (step 4a, #1125) — covers sign-off-register procedural gaps only; it has no concept of "required status checks are failing on this head." A protected-surface PR with a red `oversight-gates` run and no register gap had no path back to the worker at all; it went straight to `needs-human`, indistinguishable in the gate's own logic from a PR that was fully clean and merely awaiting sign-off. Traced from a human-filed report citing PR #1568 sitting stuck for hours; investigation found #1568's specific block was actually a correct CODEOWNERS gate on a genuinely human-owned path with an externally-blocked fix (#1572/#1581), but the underlying routing gap #1580 describes is real and independent of that specific PR's outcome.

**Decision.** Added a new pre-matrix step, 4c (`merge_authority.py:check_required_content_checks`), that runs before both the CODEOWNERS gate and the protected-surface gate, on every cycle: it reads the live `required_status_checks.contexts` from branch protection, fetches check-runs for the PR's head SHA, and — if any required *content* check (`oversight-gate-*`, `oversight-validator-*`, `tests`, …) has a failing conclusion (`failure`/`timed_out`/`cancelled`/`action_required`) — bounces the PR back to the worker via the existing `record_pr_bounce()` (reason_category `COMPLIANCE_FAILURE`), the same mechanism 4a already uses, subject to the same `bounce_count(cid) < 2` cap before escalating to human. Deliberately excludes three checks from consideration: `require-human-approval`, `require-overseer-approval`, `require-tier-ceiling` — these encode *who* must approve, not the PR's content, and a worker push cannot make them pass by itself; treating them as bounce conditions would create an unbreakable bounce loop. This directly implements the issue's own framing: protected-surface/CODEOWNERS status still gates the **final** merge approval (unchanged, correct, not touched by this change) — it is no longer also the thing that skips the worker's chance to fix an ordinary red check first.

**Why not fold this into `decide_merge_authority()` itself.** 4a/4b are already standalone pre-matrix functions the overseer calls directly, not parameters threaded through the matrix function — this follows the same shape rather than widening `decide_merge_authority()`'s already-large parameter list, and keeps the new check testable in isolation the same way `check_register_completeness` is.

**Verified before merging.** New tests (`tests/automation/test_required_checks_gate.py`) cover: no branch protection configured, no required contexts, only meta-gate checks required (no bounce), a required content check failing (bounces, correct reason_category/summary), passing checks (no bounce), a required check with no check-run yet (not a bounce — it just hasn't run), a meta-gate check failing alongside a genuine content-check failure (only the content check is reported), and the `timed_out`/`cancelled`/`skipped`/`neutral` conclusion boundaries. Also added `list_check_runs_for_ref` to `scripts/automation/lib/github.py` (paginated `GET .../commits/{ref}/check-runs`, same shape as the existing `list_issue_comments`), with its own pagination/404 tests. Full inner-loop suite (2855 passed, 15 skipped) and the standard validator suite (12/12 succeeded, composite MEDIUM) both ran clean against this change.

**Scope.** `.claude/agents/overseer.md` (new step 4c; cross-reference notes added to the CODEOWNERS and protected-surface gate sections), `scripts/automation/lib/merge_authority.py` (`check_required_content_checks`, `RequiredChecksResult`), `scripts/automation/lib/github.py` (`list_check_runs_for_ref`), `tests/automation/test_required_checks_gate.py` (new), `tests/automation/test_github.py` (check-runs tests), this entry. Does not touch `decide_merge_authority()`'s signature, the CODEOWNERS/protected-surface gates' own final-approval behavior, or `bootstrap/overseer-cron-prompt.md` (already generic — "run the full review chain").

## 2026-09-12 — #1265's "nested hos-cron processes" is a benign ps/bash artifact, not a lock failure

**What was observed.** #1265 reported two same-role `hos-cron` processes for `(worker, hos)` alive at once, one nested directly as a child of the other: `bash bin/hos-cron --role worker --project hos` (started 05:30:01) parenting a second process with the IDENTICAL command line (started 05:32:38), itself parenting `timeout 1800 claude --print ...` → `claude --print ...`. The issue's own acceptance criteria anticipated this outcome as one valid resolution: "or, if nesting is legitimate, the lock's documented guarantee is corrected to match reality."

**Root cause.** `bin/hos-cron`'s `_build_prompt | _run_claude` invocation is a pipeline whose right-hand side, `_run_claude`, is a **shell function**, not an external binary. Bash forks a subshell to run that pipeline stage; since no `execve()` happens for a shell-function pipeline stage, the forked subshell retains the exact same argv/cmdline as the parent script in `ps`/`pstree` output. It looks like a second, independent `bin/hos-cron --role worker --project hos` invocation nested under the first, when it is actually the same process's own continuation — still holding the same overlap lock, which is acquired exactly once, earlier in the script, and never re-acquired by this subshell. The ~2m37s gap between the two reported start times is simply the wall-clock time the top-level script spent on Step 0/0.5/1/2 work (triage, PR checks, candidate selection, `gh api` calls) before reaching the pipeline line — `ps`'s `lstart` reflects each process's own fork time, not when the top-level script began.

**How this was verified.** Two independent checks, not just one: (1) an isolated `/tmp` reproduction — `f1() { sleep 0.2; echo x; }; f2() { sleep 5; cat >/dev/null; }; f1 | f2` run in the background, then `ps -eo pid,ppid,cmd`, showing two processes with the identical `bash /tmp/t.sh` cmdline, one PPID of the other; and (2) a live on-host observation during an actual running cron cycle — `ps -eo pid,ppid,pgid,sid,lstart,cmd` on this machine showed the exact same shape in real time: a top-level `bash bin/hos-cron --role worker --project hos` with a child bearing the identical cmdline, itself parenting `timeout 1800 claude --print ...` → `claude --print ...`.

**The existing real-concurrency test was correctly proving something else; its comment was corrected, not its behavior.** `tests/automation/test_hos_cron.py`'s `TestOverlapLock.test_real_concurrent_invocations_only_one_proceeds` races two genuinely independent `hos-cron` processes (separate `subprocess.Popen` calls, not a pipe) against the same lock via real, concurrent `mkdir` calls, and confirms the second correctly backs off. That test remains valid — it's real defense-in-depth coverage of #1002-style lock contention — but its comment block claimed to reproduce #1265's own observation, which it does not: a 2m37s gap and direct parent→child ancestry with no second cron entry point is not what a `mkdir`-race produces. The comment now attributes the test to genuine independent-process contention only and points at the new test below for the actual #1265 shape.

**New test pins the benign shape.** `TestOverlapLock.test_pipeline_subshell_shows_nested_argv_child_benign_1265` runs the real `bin/hos-cron` with a blocking claude stub (same `started`/`release` marker-file pattern as the test above) and, once blocked inside claude, inspects `/proc` to confirm a process exists whose PPID is the top-level process's own PID and whose `cmdline` is byte-for-byte identical to the parent's own launch argv — pinning the exact #1265 shape as expected and benign, so a future host observation of it is not re-investigated as a lock bug.

**The overlap lock was never actually violated.** No behavior change was made to `bin/hos-cron`'s lock acquisition, pipeline structure, or any other logic — this is a documentation/test-only correction. A concise comment was added directly above the `_build_prompt | _run_claude` invocation in `bin/hos-cron` explaining the shell-function-pipeline-subshell mechanism for future readers who encounter the same `ps` shape.

**Branch-reaper comments corrected too.** Three pre-existing comments in `bin/hos-cron`'s branch-reaper section (the stranded zero-commit branch/record cleanup, #1498) cited `#1265` itself as proof that "two same-role cron processes can overlap on the same REPO_ROOT" — directly contradicting this entry's own finding. That protection is still needed (a stale-lock reclaim under `#1002` genuinely can leave two same-role processes alive at once), so the code and grace-window logic are unchanged; only the citation was wrong. Re-pointed all three to `#1002`, with an explicit note distinguishing it from `#1265`'s benign pipeline-subshell artifact.

**Scope.** `bin/hos-cron` (comment only, above the `_build_prompt | _run_claude` pipeline, plus the three corrected `#1265`→`#1002` citations in the branch-reaper section — no logic changed anywhere in this file), `tests/automation/test_hos_cron.py` (corrected comment on the existing real-concurrency test; new test pinning the benign nested-argv shape), this entry. Does not touch `.claude/agents/**` or the overlap lock's acquisition code.


## 2026-09-14 — Retire SPEC-328's out-of-scope-commit register check; guarantee re-homed, not silently dropped (#1594, #1615, #1619, #1626)

**Decision.** `overseer.md`'s step 4b (SPEC-328, "out-of-scope commit flag check") read
`.claudetmp/signoffs/step{N}-register.md` to detect a reviewer-flagged scope-creep
commit before merge. That path is gitignored and has never been committed in this
repo — the same structural defect independently found in #1594's release-gate register
check (#1619) and generalized here: **this repo is retiring stamp/attestation-based
gating** (#1216, #1340, #1536) in favor of checks overseer executes itself against
durably committed state, not artifacts a worker session self-reports.

Unlike #1594's release-gate check (a dormant no-op that had never fired and lost
nothing on removal), SPEC-328 encoded a real, distinct guarantee — a reviewer flagging
scope creep *before* approving, which is not covered by the existing head-SHA-freshness
/ `dismiss_stale_reviews` mechanisms (those catch a commit added *after* approval, not
one bundled in and approved-with-caveat). Per the standing rule that a guarantee lost to
a broken mechanism must be re-homed or explicitly accepted as a reduction, never
silently dropped: step 4b is removed now, and its guarantee is re-homed to **#1626**
(a new overseer-executed check comparing a PR's diff against its originating issue and
spec chain — reading durably committed artifacts, sidestepping the register problem
entirely rather than relocating it). Between this removal and #1626 landing, this
guarantee is a **known, accepted gap** — not a silent one.

**Why removal now rather than waiting for #1626.** The mechanism has, on the evidence
available, never actually fired in production (same unreachable-path defect as #1594),
so removal changes no real behavior — it removes a false sense of coverage, which is a
net improvement on its own, independent of when the replacement lands.

**Scope.** `.claude/agents/overseer.md` (step 4b removed; step 4a's pointer updated to
name the retirement and the re-homing target). Not addressed here: #1626 itself (open,
`needs-human`, pending architect scoping of the check's exact mechanism);
`prompt-fidelity`'s separate `NYI` status (worker-side, complementary, not a
substitute — see #1626's body for the distinction).

## 2026-09-14 — The release panel: an edge-parameterised mode on the panel engine, verified by recomputation rather than trusted (#1340, PR 1 of ADR-1340)

**Problem.** The panel core (`run_panel.sh`) had never executed in this repository
(E3/E4 — `run_review_chain.sh` skips it entirely without `--pr`, and `worker.md`'s R2
invokes it the same way), while the release gate's currently-required "diff since last
tag" suite (`run_validators.sh`) was checking for step artifacts this repo never
produces at release time. The one genuinely independent, cross-vendor review mechanism
this system has was sitting idle exactly where a release gate needed it most.

**Decision.** Retire-and-rehome (siblings #1622–#1625, #1621): this PR delivers the
REQ-A execution capability — a release-scoped mode on the existing panel engine — with
the REQ-B guarantees split to the sibling issues and `overseer.md`'s own release-gate
section (REQ-B7/B8) deferred until those land. Mechanically, the panel engine
(chunking → fan-out → arbiter → salvage → corroboration ranking → tier render) is
**not forked, copied, or branched** — `run_panel.sh` gains one flag,
`--release-range <base_sha>..<head_sha>`, and its five PR-bound edges (diff/file-list,
identity/run-dir, risk floor, emission, verdict) are lifted into mode-dispatched shell
functions, each carrying a comment naming both callers. A new thin entry point,
`scripts/run_release_panel.sh`, owns exactly four things and no review logic: range
derivation, the verdict contract, `--verify`, and delegation to
`run_panel.sh --release-range`.

**Rejected alternative: a per-PR panel backfill.** The panel has never run per-PR
either, so a backfill would land findings on already-merged, already-closed PRs that
nothing gates — the review would be theatre, not oversight. The release-scoped mode
reviews a live, not-yet-cut release, which is the one place a fresh panel finding can
still change the outcome.

**What it does.** The release panel reviews `<last-tag>..HEAD` minus a committed
exclusion list (`scripts/oversight/release_panel_exclusions.txt`, hashed into the
verdict — widening the list invalidates every prior verdict), with the full
cross-vendor roster (`agy:correctness`, `codex:adversary` unconditionally,
`codex:security` at HIGH+, `ipcheck:ip`) floored at MEDIUM regardless of the
deterministic/validator signal, and fails closed on any missing or failed required
reviewer. It posts exactly one issue comment to the release-request issue — a
markdown summary plus a machine-readable, schema-versioned JSON verdict in a marked
fenced block — never PR review threads (there is no PR diff to anchor to). A range
that cannot be derived safely (a shallow clone, no tag reachable from HEAD) is a
**refusal**, not a degraded pass; a range that resolves to zero reviewable files is
`NO-CONTENT`, never `PASS`. At R2 the gate is enforced by `--verify`, which **never
runs the panel and never calls a vendor CLI** — it recomputes the head SHA, re-derives
the base SHA, re-hashes the exclusion file, and recomputes the post-exclusion file
digest, comparing each against the posted claim rather than trusting it. Reading the
posted verdict goes through a new `bootstrap/query_issues.sh --comments-json` mode
(one jq-escaped JSON object per comment) rather than the existing `--comments` text
stream, because that stream interpolates comment bodies verbatim into an
author-attributed delimiter format any commenter can forge — on the text stream a
passing verdict was forgeable by an unprivileged outsider, a full bypass of the gate,
not a residual risk. This PR (AD-9 PR 1) is deliberately inert: nothing in the
repository invokes the new suite yet, so a latent defect in the never-executed engine
cannot block a release. A second PR arms `worker.md`'s R2 after a real, out-of-band
execution has produced a verdict `--verify` accepts.

**Scope and residual gaps.** `.claude/agents/overseer.md`'s release-gate section is
untouched (blocked on #1622–#1625). #1621 (consumer-side impact) is open. Cost
visibility is a recorded gap, not an invented tracker: `token_tracker.py` has zero
panel coverage, and REQ-A12's conditional resolves to "no" rather than being closed by
building one. `--verify`'s recomputation closes the identity-forgery bypass above.
It also closes a second, narrower forgery vector a HIGH-severity security review
found in the same PR before merge: `select_verdict`'s newest-wins tie-break
originally read the self-reported `completed_at` field out of the untrusted verdict
JSON itself, rather than the comment's own GitHub-authenticated `created_at` (already
threaded through by `extract_verdicts` but unused for this purpose) — and nothing
rejected a comment carrying more than one `VERDICT_MARKER`. Together, attacker-
controlled text landing in the same bot-authored comment as the genuine verdict (e.g.
reviewer-findings prose that echoes attacker-planted diff/code-comment content — this
suite's own stated prompt-injection threat model) could plant a second, forged
marker+fenced-JSON block with a future `completed_at` that won selection over the real
one, passing all ten `verify_verdict` checks since six of the ten validate only
internal self-consistency, not real re-execution. The fix: the tie-break now compares
`created_at`, never a field read out of the payload; and any comment containing more
than one marker is refused outright — the whole comment yields zero candidates, never
a best-effort pick among them. One irreducible residue remains, stated in corrected
terms rather than the first draft's overstated one: an actor holding the worker bot
token could hand-craft a verdict block
consistent with the current repository state, because the reviewer outputs themselves
(`arbiter.json`, `findings.raw.json`) are machine-local and never cross the clone
boundary — `--verify` can confirm an artifact was posted under the worker App identity
and is internally consistent with the repository, not that the underlying reviews
actually ran. That residue is bounded by token custody and by the cost of reproducing
the digests, not by "identity" alone. Separately, and independent of whether this PR
ever landed: the worker's clone is shallow, so the **currently-required** R2 row
labelled "diff since last tag" (`run_validators.sh`) does not measure a one-commit
range as first suspected, but an **empty** one — `git merge-base HEAD origin/main`
succeeds and wins ahead of the tag-based fallback, so the diff-size dimension scores
zero changed lines on a merged HEAD. That defect predates and is independent of #1340;
the release panel refuses outright in the same clone rather than inheriting either
degeneracy (AD-2's shallow-clone refusal, exit 2 — the path that fires in this clone
today, by design).

**Scope.** `scripts/oversight/release_panel_logic.py` (new — range derivation,
exclusions, verdict compose/verify; pure logic + one injectable `git` seam),
`scripts/run_release_panel.sh` (new — thin entry point), `scripts/run_panel.sh`
(modified — five edges + two additive engine carve-outs, mode-dispatched;
engine control flow unforked), `scripts/oversight/release_panel_exclusions.txt`
(new), `bootstrap/query_issues.sh` (additive `--comments-json` mode; the existing
`--comments` text mode and its callers are unchanged), `SCRIPTS-INDEX.md`
(regenerated), `METHODOLOGY.md` (pipeline-diagram line), this entry. Does not touch
`.claude/agents/worker.md`, `.claude/agents/overseer.md`, `token_tracker.py`, or the
shallow-clone remediation (tracked separately) — and nothing in the repository calls
the new suite yet.

## 2026-09-21 — `run_gates.sh` gains a real argument grammar; the seven file-list gates
adopt it; a missing path is classified, not guessed (#1759)

`run_gates.sh --diff <ref>` never parsed `--diff` — `GATE_ARGS=("$@")` forwarded every
argument verbatim to each gate script, so `--diff` and its ref reached, e.g.,
`gates/lint_check.sh` as two positional tokens: bogus filenames appended to `FILES`.
Five of the seven file-list gates read that as an empty changeset and silently
defaulted or SKIPped (`GATE PASS`/SKIP having scanned zero files); the two security
gates (`secret_scan`, `security_scan`) instead handed the literal strings to
`detect-secrets`/`bandit`, which reject them (`exit 2`) — read by `run_with_retry` as
tool flakiness (`GATE FAIL: … did not complete after retries`), a misleading failure
mode for a usage error. This is the second time verbatim argv forwarding produced a
wrong answer from the same mechanism (`DECISIONS.md`'s 2026-09-11 `--all` entry was the
first) — the fix is a shared grammar, not a third point patch.

**The fix.** A new sourced library, `scripts/oversight/lib/changeset.sh`, owns one
argument grammar (`--diff <ref>`, `--step <n>`, `--staged`, `--all`, `--help`, explicit
paths — mutually exclusive selectors) for `run_gates.sh` and all seven file-list gates
(`lint_check`, `type_check`, `portability_check`, `secret_scan`, `security_scan`,
`bash_check`, `template_refs_check`). It resolves a selector to a candidate list,
filters to paths that exist, and — the load-bearing piece — never infers scope intent
from an empty file count (`HOS_CHANGESET_STATUS` is the sole authority: `unscoped` |
`all` | `ok` | `empty`, so "no selector was given" and "a selector resolved to zero
files" stay distinguishable, preserving #976's full-project-scan default without
letting `--diff origin/main` on a clean tree silently degrade into one). A resolution
failure is fail-closed: exit 2 (usage) or 3 (resolution), nothing runs, and
`run_gates.sh` overwrites `gate-results.json` with `[]` rather than leaving a stale
prior result for `pr_readiness._check_gates` to read as a false green.

**The missing-path classifier.** A caller-supplied path that is not on disk is
classified, not uniformly dropped: `deleted` (git tracks or has tracked it — drop,
case-2-eligible), `fabricated` (git has never heard of it, explicit mode only — fatal,
immediately, without waiting for the whole set to empty), or `shallow`/`undecidable`
(history is truncated or git could not be asked — degraded drop, never fatal). The
decision lives in `scripts/oversight/changeset_logic.py` (Python, not shell — a
four-state decision over three fallback tiers is exactly what `shell_logic_check.py`
scores as risk), resolving via a ref-tree lookup when a ref is known (depth-independent,
correct even in a shallow clone) or via index → history → depth-check in explicit mode.
This closes a regression an earlier iteration of the design surfaced and fixed before
shipping: a deletion-only changeset (e.g. removing a stale doc) must resolve as case 2
(nothing to check), not as case 3 (resolution failed) — treating "every path is missing"
as automatically fatal would have turned every deletion-only PR in six CI jobs red for
a reason unrelated to the change. The shallow-clone detector
(`scripts/oversight/lib/git_depth.py`) is extracted, not duplicated, from
`secret_scan_logic.py`'s `GitShaVerifier._is_shallow` (#1754) — one detector, two
callers.

**Scope.** New: `scripts/oversight/lib/changeset.sh`, `scripts/oversight/changeset_logic.py`,
`scripts/oversight/lib/git_depth.py`. Modified: `scripts/oversight/run_gates.sh` (parses
the shared grammar; `gate-results.json` gains additive `changeset_mode` /
`files_forwarded` / `outcome` fields); the seven file-list gates under
`scripts/oversight/gates/**` (a protected surface — human approval is required on this
PR regardless of computed risk tier); `scripts/oversight/secret_scan_logic.py` (its
shallow-clone check now delegates to the shared detector); one existing test assertion
(`test_type_check_py_filter.py`) whose old wording — "no Python files found in
project" — was itself a symptom of the bug (a false claim about the *project* when only
the *changeset* had none). Does not touch `.github/workflows/oversight-gates.yml` (CI
still computes its own file lists and calls gates directly — unaffected in behavior for
every existing shape, and now gets the missing-path classification for free without a
workflow edit), `run_validators.sh` (`--step`'s stale "reads changed files from git"
header is a separate, documented divergence — not fixed here), `pr_readiness.py`, or
diff-hunk scoping (issue item 5, filed separately as #1791 along with a genuine,
pre-existing `portability_check` finding in `CLAUDE.md` that `--diff` now makes visible
but this slice deliberately does not touch, to avoid dragging a protected surface into
an unrelated PR).

## 2026-10-07 — Vendor prompt consumption guard: per-vendor ceiling + consumption check, refuse-and-escalate (#1718)

agy was measured silently truncating an oversized prompt (a 793 KB prompt reached the model as ≈68k input tokens, sentinels absent) while reporting `status: SUCCESS`; `VENDOR_INVOKE_BYTES` measured bytes written, not consumed. Two defences, both fail-closed, shipped together:

- **Per-vendor byte ceiling inside `vendor_invoke`**, checked before `command -v` and launch: **agy 180,000 B** (#1718: observed ceiling ≈270 KB / ≈68k tokens; 180,000 stays under it at a dense 3.0 B/token) and **codex 1,048,576 B** (#1384, `CODEX_MAX_INPUT_CHARS`: codex's `turn/start` rejects longer input loudly; bytes ≥ characters so this never admits a prompt codex would reject). The codex ceiling is a deterministic-classification bound, **not** a truncation bound — below it codex consumption is recorded `unverified`, never `verified`. A 180,000 B codex ceiling was rejected (AR-1): it would deterministically break working codex lanes. Refusal is class `harness`, detail `prompt_too_large`, and the binary is never launched. New helper `vendor_invoke_max_bytes` is the single implementation; new global `VENDOR_INVOKE_MAX_BYTES`.
- **Lower-only env overrides** (`VENDOR_INVOKE_MAX_BYTES_AGY` / `_CODEX`; `SECOND_REVIEW_MAX_BYTES_PER_TOKEN` in [2.0, 6.0]), the #985 precedent: a larger or malformed value is ignored with a stderr warning, and a refusal names the env var when it lowered the ceiling. Raising a ceiling requires editing the reviewed constant, backed by evidence.
- **Consumption check** (`second_review_logic.py consumption`, pure `assess_consumption`, decision logic in Python per #314): bytes sent ÷ tokens consumed over **6.0 B/token** → `not_consumed` → `run_agy_review` replaces the review with a `vendor`/`prompt_not_consumed` failure record (consumption numbers embedded; no retry). Because it is unmeasured whether agy's `input_tokens` includes `cache_read_tokens`, the ratio is computed both with and without it: `not_consumed` only when both readings are over the threshold, `verified` only when both are under, disagreement → `unverified`/`cache_semantics_unmeasured`; `num_turns > 1` → `unverified`/`multi_turn` unless already `not_consumed`; malformed usage → `invalid_usage` (fails closed).
- **Missing usage is `unverified`, not a failure** (codex and the agy prose path have never carried usage), and is recorded as a visible `## [ADVISORY] Prompt consumption unverified (#1718)` block in a plain (non-json) fence with none of the keys verdict/findings/attacks/error, so it is verdict-inert (AR-5).
- **Policy: refuse and escalate, no chunking** in this slice (F1). The `prompt_too_large` summary deliberately does not advise `--files` / sub-range `--diff` narrowing: the evaluator requires `reviewed_range` to equal the step's register range (AR-2).
- **Accepted, visible break (human product-boundary clearance AR-9 required before merge):** release gate Phases 3 and 4 (`validate_docs.sh`, `validate_spec_compliance.sh`; ≈660/730 KB to agy) will refuse on the agy lane and block `cut_release.sh` until F1 covers them; up to ≈8% of MEDIUM+ steps will fail the pre-PR second review closed and need a human; `review_self.sh` / `reverify_self.sh` refuse on agy (codex still works). `validate_agents.sh` / `validate_scripts.sh` bypass `vendor_invoke` and keep the exposure (F5). No exemption was added to `vendor_invoke`: a per-caller bypass would recreate #1718 where it is known to be live.

## 2026-10-06 — `security_scan` gets time-boxed, visible advisory exemptions; PyJWT gets a floor (#1776)

`security_scan.sh` ran pip-audit against the oversight venv and blocked on any reported
advisory, so it was permanently red (DECISIONS.md:787 had recorded that as accepted debt).
After the 2026-10-03 consolidation, two advisories remain that HOS cannot clear by an
ordinary bump. Two human rulings on #1776 govern the shape: 2026-10-02 (time-boxed,
individually-justified, visible exemptions in the #1754 shape; anything new fails closed)
and 2026-10-03 ("Human authorizing timebox approach" for black; PyJWT by floor plus up to one
exemption). Technical design: `docs/v0.7.0/TECHNICAL-DESIGN-1776-security-scan-exemptions.md`.

**The records** (in `scripts/oversight/security_scan_logic.py`, all expiring 2027-01-31):
black `PYSEC-2026-2120` (fixed_in 26.3.0) and `PYSEC-2026-2121` (fixed_in 26.3.1), tracked in
#1961 (the black 26 upgrade and 117-file reformat, blocked by the deliberate `black<25` pin
of #103). **Two records, not three:** the PyJWT `PYSEC-2026-4146` record was dropped at
implementation (architect ruling, design doc section 15 B1). OSV gives that advisory
`introduced 2.11.0, last_affected 2.13.0` (affects 2.11.0-2.13.0 only); pip-audit's empty
`fix_versions` at 2.13.0 reflects a `last_affected` bound, not "no fix exists". The new
`pyjwt>=2.15.0` floor in `requirements.txt` clears all 13 PyJWT advisories, so the record could
never change an outcome and its "no fixed release" justification was false. Shipping zero
PyJWT exemptions is narrower than the "up to one" the human authorized. Keying is canonical package name + advisory id + version bound + expiry; any other
id on black or PyJWT, and any other package, still fails the gate.

**The no-fix key.** A record with `fixed_in=None` applies only while the deduplicated
advisory's `fix_versions` is empty. When any source reports a fix the record goes inert and
the gate says `FIX NOW AVAILABLE`. No shipped record uses this key; it is kept
(reviewed, fails closed) and covered by tests through a test-only record. No upper version
bound; expiry is the time box.

**Parse rule (B2).** `fix_versions` is decision-bearing: missing, or present but not a list
of strings, makes the advisory malformed (`UNATTRIBUTABLE`, kept, never exempted, named by its
id). Coercing it to "no fix" would let a corrupted record satisfy the no-fix key. `[]` stays
valid; `aliases` stays lenient because it is display-only.

**Scope (H2 default, pending human confirmation).** The roster is active only in the HOS
source repository (`.hos-release` absent and `bootstrap/hos_install.sh` present); any
ambiguity means an empty roster, i.e. the previous behaviour. An installed consumer's gate
stays red on black until a consumer-owned roster exists. **Expiry (H3 default, pending human
confirmation):** 2027-01-31, `EXPIRING SOON` from 14 days out, and a dated test (TC-X5) turns
the required `tests` check red from 2027-02-01 — a deliberate forcing function. #1961 is
`priority:low`, so black will likely need a renewal decision in January.

**Side effects.** The floor forces semgrep 1.178.0 -> 1.179.0 (1.178.0 pins `pyjwt~=2.13.0`;
the pin is the only metadata difference). Fail-opens removed: bandit's `|| echo "0"` and
pip-audit's `|| echo "0"` are gone; an unreadable audit is exit 2; pip-audit not completing
or bandit/pip-audit not being installed is still non-blocking but is named in the closing
`GATE PASS` line.

**Protected surface.** `scripts/oversight/security_scan_logic.py` and
`scripts/oversight/secret_scan_logic.py` are added as two exact entries (not a
`scripts/oversight/*_logic.py` glob: ADR-1935, accepted 2026-10-05, classifies
`scripts/oversight/` per file and rules `prompt_audit_logic.py` and `retry_rescue_logic.py`
unprotected). ADR-1935 §3.5/§4 is amended with the new module. This is a small, deliberate
increase in human-approval load ahead of ADR-1935's ESC-1.

**Amendment 2026-10-20 (mcp).** The roster is now three records (black x2, mcp x1). Human
ruling (Option M, #1776): mcp 1.29.0 CVE-2026-59951 is exempted on the same 2027-01-31 timebox,
tracked in #2120. Rationale: the flaw is a Streamable HTTP MCP *server* leaking session state;
HOS never serves MCP, and mcp reaches the venv only as a hard pin of semgrep (`mcp==1.29.0`, also
in the latest 1.181.0), so no fixed combination is installable. The ruling's wording "HOS does not
import mcp" was checked and corrected: semgrep's CLI imports mcp modules on every invocation, so
the record states the accurate premise (HOS never imports mcp directly and never starts an MCP
server) and tests PR4/PR5 enforce it. Design doc section 17.

## 2026-10-20 — "Mandatory and deterministic, never advisory" governs diff-scoped checks; environment and external-input checks are scheduled, reported, and pause-and-alert (#1605 D-5)

**The scope refinement.** The principle that a check is mandatory and deterministic, and never
advisory, applies to **diff-scoped** checks: checks whose verdict is a property of the change
under review and that reproduce offline (lint, types, bandit-HIGH, secrets). It does not fit
**environment** and **external-input** checks, whose verdict depends on the state of the world
rather than on the diff, and which change with no commit at all. pip-audit is one: a new
advisory published upstream changes its answer without anyone changing anything. Making such
a check block every PR punishes changes for news they did not cause, or else teaches people
to ignore it. Demoting it to "advisory" makes it silent. Neither is acceptable.

**The rule for that class.** It runs on a schedule, reports to a single tracking surface, and
**pauses and alerts** when either of these is true:

- it finds something not covered by a current, time-boxed exemption;
- it cannot run. A missing tool, a mismatched environment, exhausted retries, unparseable output, an invalid roster and a stale schedule all count, and each yields `NOT_RUN` with a named cause.

It is never a silent skip, and never a pass inferred from a failure. The pause holds new build
work only, so docs and design work continues. It clears on a clean run. The alert never gates
the pause: if the alert cannot be delivered, the pause still stands and every held cycle says
so.

**First instance: the scheduled pip-audit run for #1605**, by human ruling D-5 (2026-10-20,
relayed on #1605). Design: ADR-1605 §2b (AD-15..AD-23) and REQUIREMENTS-1605 §2F
(AC-32..AC-43).

- The `dependency-audit.yml` workflow measures, and decides with #1776's `security_scan_logic.py` roster (the same module, not a copy).
- An install-free `outcome` job publishes one strict record.
- A host-side consumer called from `bin/hos-cron` reads that record through `lib/github.py`. It sets or clears a hold under `~/.hos/build-hold/<project>/`, which is the directory #2123's breaker will share, and calls #2125's `notify_human.sh`.

The ship vehicle (Q-D5-1) and five other questions are pending the human.

**Not yet general, and not yet enforced.** This entry records the refinement and its first
instance only. The general rule is #2132 (v0.7.1: the per-change status of environment checks
in the local `run_gates.sh`, including the local `dependency_audit.sh` half, which D-5 leaves
unchanged) and #2127 (v0.7.10). Until those land, no other check is bound by it. The local
pip-audit gate keeps its current blocking behaviour (ADR-1605 AD-6).

## 2026-10-15 — Validation stamps retired; CI runs the agent static checks directly (#2053, Option A)

Human ruling on #2053 (Option A, confirmed 2026-10-15): the committed validation stamps are retired. A stamp attests that a local run happened, which the overseer or CI can perform itself; and the phase1 stamp (`phase1-<HASH>.stamp`, keyed on all `.claude/agents/*.md` content) churned on every agent-file PR. The old "Validation stamps current" CI job (`validation-check.yml` -> `check_validation_current.sh`) only verified that such a file existed.

`check_agents_static.sh`'s nine deterministic checks are nonetheless governance guards — including the #291 PROJECT carve-out clause, the D53 anti-framing instruction, and #1366 dated model IDs — and must not lose pre-merge coverage. So the stamp check is replaced by `.github/workflows/agent-static-check.yml` ("Agent static checks"), which runs `bash scripts/framework/check_agents_static.sh` on the PR head. It is **non-required for now** (not in `setup_branch_protection.sh` contexts; not read by `merge_authority.py`'s required-content check) and HOS-internal (not shipped to consumers). `check_agents_static.sh` no longer writes the phase1 stamp.

#1536 stays open, narrowed to the AI-validation half (#1643 W7).

**Scope of this slice (1 of N).** New workflow; deleted `validation-check.yml` and `check_validation_current.sh`; stamp-writing block removed from `check_agents_static.sh`; `framework_consumer_files.txt` no longer ships `validation-check.yml`; docs and tests updated. The rest of the retirement lands in follow-up slices: the committed `*.stamp` files and `validation-stamps/README.md`, the `all-phases`/phase 2-4 stamp writers, `cut_release.sh` (`HOS_ALLOW_UNVALIDATED`), and remaining doc references.

## 2026-10-21 — Split `security_scan.sh` into a file-scoped bandit gate and a repo-scoped dependency gate; bandit's verdict comes from the file it wrote (#1605)

**The split.** There are now two gates, not one gate with a flag. `security_scan.sh` is
bandit-only, file-scoped and offline (suspension key `security`). `dependency_audit.sh` is
the pip-audit lane, repo-scoped and network-dependent (suspension key `dependencies`).
`run_gates.sh` discovers gates by file, so a flag would have left one code path in which the
two halves stay fused, and the network half is what kept the bandit half out of CI. The
`run_gates.sh` runner is untouched.

**The fail-open defect and its trigger.** The old gate parsed bandit's **stdout**. Bandit
decorates stdout with a progress bar once a scan exceeds about a second, and the unparseable
stream was read as zero findings. The trigger is **duration, not file count**, so the same PR
could pass on a fast runner and fail open on a slow or loaded one. A shared CI runner is the
slow, loaded case. The fix is bandit's `-o`: the verdict is derived only from the JSON file it
writes, and stdout goes to `/dev/null`. Scrubbing stdout was rejected because correctness would
then depend on an undocumented, TTY-, width- and locale-sensitive rendering. Every attempt
truncates the file first, so a timeout-killed attempt's leftover cannot be read as the next
attempt's result. A file name that begins with `-` cannot become an option, because the file
list follows `--`.

**A second silent negative.** A file bandit could not parse used to be counted as
scanned-and-clean. The changeset is now filtered to Python first, a non-empty `errors` list is
`GATE FAIL`, and the green line names the count of files bandit actually scanned. A
project-wide scan that finds no Python file is `NOT CHECKED`, never a pass. A missing bandit
prints `SKIP` and exits 0 with no pass line at all. This tightens #1776's rule that a pass
line must name what did not run: a pass line is no longer reachable from that branch.

**The baseline, with its measurement channel.** 0 HIGH findings over 219 tracked `.py` files,
measured 2026-09-22 through `-o`, not stdout. The channel is part of the claim, because a bare
"zero debt" would be indistinguishable from a fail-open reading.

**Wired, not promoted.** The new `oversight-gate-security-scan` job in `oversight-gates.yml`
is advisory. Promotion to a required check is a control change that deserves its own visible
human decision (F-1). In CI the job asserts that bandit is present, so a partial venv build
cannot give a green job that scanned nothing, and it lists changed files NUL-delimited, so a
non-ASCII `.py` name is not silently skipped as non-Python.

**The dependency gate keeps main's lane (AD-6, AD-22).** The pip-audit lane moved byte for
byte from `security_scan.sh`, with #1776's exemption roster. It stays **blocking on findings**
locally; suspension is the only sanctioned loosening, with a record, a review-by date and
`--census` visibility. The exit semantics are those #1776 shipped: an uncovered advisory, an
unparseable completed scan or an undecidable roster is `GATE FAIL`; an execution failure after
retries (timeout, network) is `NOT CHECKED`, named in the `GATE PASS` line, and non-blocking.
The pass line reads `no blocking dependency vulnerabilities`, so two gates never print the same
pass line. The earlier design's `GATE NOT RUN` vocabulary and `-o` capture for pip-audit were
dropped for main's lane.

**TD-1 as reversed by AD-2a.** AD-2 first ruled that `dependency_audit.sh` runs
unconditionally, even on an empty changeset. The pinned invariant TC-A2 (#1759), that a run
which checked nothing must exit 0, required the opposite. The invariant was upheld, not
narrowed: the gate honours only the literal `--empty-changeset` token (`NOT CHECKED`, exit 0,
no network call) and still ignores every path argument. The near-miss is the instructive part:
the original ruling measured how often the newly red surface would fire and did not check
whether an existing test already forbade it from firing.

**The label and the tracking issue (AD-12a, AD-12b), recorded prospectively.** The scheduled
report's tracking issue is authenticated by the `dependency-audit` label **and** a first-line
marker, because the marker alone is a public constant and forgeable. Creation verifies that the
label stuck and fails red otherwise. This adds one repo label and the rule "do not hand-remove
it". The registry row is deferred to #1812 item 12 and author pinning to #1812 item 5. The
human approved the label on 2026-10-20; **the code that applies it ships in Part 3, not in
this change.**

**Scope.** This entry covers Part 2 of #1605 only. The scheduled workflow, the report module
and the pause-and-alert path (Part 3) are specified in the 2026-10-20 D-5 entry above and are
not restated here. Files: `security_scan.sh`, `dependency_audit.sh` (new),
`oversight-gates.yml`, the three test files that pin the gates, SPEC-375, the runbook, the CI
execution inventory, this file and the regenerated `SCRIPTS-INDEX.md`. Surfaces touched:
`scripts/oversight/gates/**` and `.github/workflows/**` (protected, so merge needs human
approval) and a security gate's verdict path. Deliberately unchanged: `run_gates.sh`,
`setup_branch_protection.sh`, `static_analysis.py`, `AUTO_CHECKABLE_GATES`, and
`docs/LABELS.md`.

## 2026-11-01 — The overseer merges on a designated human's approval; the human no longer presses Merge (#2213 S1b)

**Decision.** When a designated human approves a PR's current head, the overseer merges it on
its next cycle. The human's approval is the whole human act; there is no merge click and no
admin bypass. S1a (PR #2234) shipped the decision and the merge command, `bootstrap/overseer_merge.sh
on-human-approval`, with nothing calling them. S1b wires them in: `overseer.md` step 1a and the
cron prompt's Step 1 run that command first for every actionable PR, and the loop-start
precheck asks `merge_authority.sh merge-provenance` before treating a bot merge as a violation.

**Why one command, run first.** The previous rule, step 6's HUMAN_REQUIRED (CRITICAL tier)
item (3), told the agent to "merge immediately" once the human approved. That was an
instruction, not a check: nothing re-read the head, the labels, the hold comments, the threads
or the live gate at the moment of the merge, and nothing recorded why the bot merged, so the
next cycle's precheck filed the merge as a process-gap. Item (3) is deleted. The command
recomputes every rule (ADR-2213 AD-3) in the same invocation that merges, pins the head SHA,
and writes a write-ahead audit record. Running it before the review chain means an approved,
unchanged head that is waiting on checks returns `DEFER` and gets no new verdict every cycle
(AF-5).

**The expected action stays `APPROVE`.** After a human approval on the head, and after a failed
merge on that head, the overseer's verdict keeps `APPROVE`. Switching to `OTHER` to ask the
human to remove the label would remove the marked sign-off that rule 7 needs, and the PR could
then never merge. The overseer's own label and its own pending reviewer request are derived
markers, not reasons.

**What `needs-human` means on a PR (AD-11).** Once the overseer applies it, it means "the
overseer is waiting for you", and the merge proceeds over it. It is no longer a hold. A
`needs-human` that anyone else applied still blocks. A human holds a PR with `hos-halt`, a #902
comment, `CHANGES_REQUESTED`, or by not approving. The human-proxy relays a hold with `hos-halt`,
never with a comment alone. Applying the label holds only when it creates a new `labeled`
event by someone other than the overseer: GitHub emits no event when the label is already
present, so re-applying the overseer's own label is a silent no-op (security review of S1b).
`docs/LABELS.md` records this.

**Recorded so a later reader does not reopen them.** The ADR-2213 follow-up "add the new
command to the overseer allowlist" needs no change: cron sessions run under
`bypassPermissions` with no `--allowedTools` (`bin/hos-cron`), so there is no per-command
allowlist to extend. The binding S1b merge precondition from TD-2213 §10 item 6 is not met by
this change itself: before it merges, one `merge_authority.sh approval-merge --app overseer`
run on an open PR must show `gate_evaluated_as` equal to the overseer login,
`gate.autonomous_capable true` and `current_user_can_bypass "never"` for every id in
`gate.evidence`. The worker cannot produce that run, because it needs the overseer's token.
S1b merges under the old flow: the human merges it.

## 2026-11-28 — Oversized cross-vendor review input is planned by one primitive and verified fail-closed; S1a ships it with no caller (#2014 S1a)

`vendor_invoke` refuses any agy prompt over 180,000 B (#1718), and no caller could split its
input, so Phases 3 and 4 of the release validators and any large second-review diff were
refused outright. #2014 slice S1a adds the missing primitive. It wires **no caller**, so merging
it changes no behaviour. S1b (the release validators, protected) and S2 (`run_second_review.sh`)
are separate slices, gated as TD-2014 §13 sets out.

**What shipped.** `scripts/oversight/chunk_logic.py` (stdlib Python, #314) plans chunks, records
results and verifies a run. `scripts/oversight/lib/chunked_review.sh` is the one sequential
launch loop. It owns the salvage, single prose retry and #1718 consumption body that
`run_second_review.sh` holds today, and it exports `chunked_review_reserve_bytes`. The reinforce
suffix lives only there (AR-8c). Neither file is a protected surface.

**Rulings applied (TD-2014 §13).** The planner measures each rendered prompt file in bytes and
asserts it is at most `max_bytes - reserve_bytes`, so no chunk can reach `vendor_invoke`
oversized. Markers carry a per-run nonce (AR-4). Grid axes are packed first-fit-decreasing and
the reference-bin capacity is searched for the smallest chunk count, then fewest reference bins,
then the larger capacity (AR-3). The preamble lists the run's unit inventory minus the chunk's
units (AR-7). A diff is canonicalised by stripping trailing newlines before hashing and
planning, so a one-chunk run is byte-identical to today's prompt (AR-5). `record-result` hashes
the planned prompt file itself, and the prose retry writes a separate file, so the recorded
hash never drifts (AR-8). `panel_logic`'s three private parsing helpers are imported read-only
and pinned by a test (AR-1).

**Fail-closed rules a later reader should not weaken.** `verify-run` passes only when every
manifest chunk has exactly one record, outcome `ok` (or `unparseable` for the two callers whose
output may be prose), and the planned prompt hash. A missing, duplicated, refused, failed,
unconsumed, hash-mismatched or stray record fails the run, and a crash exits 2, never 0. The
lane loop stops at the first chunk its lane does not accept, and the chunks it never launched
then show as `missing`. `unconsumed` is never retried. The planner exits 3 for an oversize unit,
pair or fixed context, and 4 over the chunk cap. It never truncates or samples.

**Additions beyond the TD text, so a later reader can find them.**
- `P_max` is found by an upward fixed point from "nothing splits": the unit budget is computed
  with outline space reserved only for the candidate set, the units that budget would split are
  added, and this repeats until stable. Candidates only grow, so it terminates, and the final
  split set is a subset of the candidates. Reserving outlines for every multi-section `.md` up
  front would reject inputs where nothing needs splitting.
- `verify-run` also fails on an `unknown` list: a record for a chunk id the manifest does not
  hold means the loop ran against a different plan. It also fails an `ok` record whose
  `consumption_status` is `not_consumed`, as a cross-check on the lane loop.
- `list-chunks` prints `<id><TAB><prompt path>` so the shell never parses the manifest JSON.
- `--on-chunk FN` runs after each recorded result so the caller can write its report section. A
  failing or missing callback fails the lane even on the last chunk, where `verify-run` alone
  would see a complete record set.
- `--units` files must be regular files. A symlink is refused (it could ship an unintended target
  to a vendor) and so is a FIFO or directory (a FIFO would hang the plan). The open uses
  `O_NOFOLLOW|O_NONBLOCK` and re-checks with `fstat`, so the check cannot be raced.
- The lane loop sends the vendor a private snapshot of each planned prompt, after
  `chunk_logic.py verify-prompt` has matched it to the manifest hash, and builds any retry from
  that snapshot. `record-result` still hashes the planned file, so a file replaced after planning
  fails the gate as a hash mismatch.
- Per-chunk artifacts are named `<chunk_id>.<lane>.out|meta.json|consumption.json`, because the
  manifest and results file are shared across lanes. A lane name must match
  `^[a-z0-9][a-z0-9_-]{0,31}$`. Each artifact is built in a private temp file and renamed into
  place, which replaces a planted symlink instead of following it. A failed write is a harness
  `failed` chunk (`output_write_failed`), never an `ok` one.
- `verify-run` accepts an `ok` or `unparseable` record only if its `consumption_status` is
  `verified` or `unverified` (an allowlist; codex records are `unverified`). Whitespace-only
  vendor output of any kind is `failed` with detail `empty_output`.

**Two TD points resolved in code, recorded here.** (1) A unit's size counts its rendered header
line plus a newline, not `len(header) + len(content)` as §4.3 words it, because the header is
written as a line. Units from `--units` also get a trailing newline when the file lacks one, so a
header never runs onto the previous file. Diff sections are never padded. (2) A run that fits in
one chunk is detected before any budget is held back for a preamble, so the common path is not
pushed into two chunks by space it would never use (D7). `--max-chunks` takes the reviewed cap and
`--max-chunks-override` takes the raw env value, so the lower-only rule lives in Python
(`resolve_max_chunks`), not in the shell.
