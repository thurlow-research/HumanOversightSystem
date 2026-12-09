# Prompt Artifact — release numbering rule and priority levels (#2537)

| Field | Value |
|---|---|
| **Generated file** | `docs/planning/README.md` (+ `docs/LABELS.md`, `bootstrap/worker-cron-prompt.md`) |
| **Description** | #2537: odd releases hold only bugs in released versions; define `priority:*` levels and the queue-jump test; fix the v0.7.x theme table to the open milestones; point LABELS.md and the worker prompt at the new section. |
| **Date** | 2026-12-09 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (worker-declared, `bootstrap/**` is a protected surface; risk-assessor may raise) |
| **Human review status** | ⬜ Pending |

---

## Worker design decisions (bind the coder)

1. **Docs and prompt text only.** No code, no tests, no relabeling of issues, and no file renames. `docs/planning/v0.7.4.md` keeps its filename even though its theme is now v0.7.6. The table row links to it.
2. **Theme table = the open milestones, by exact title and milestone number**, from `bootstrap/query_issues.sh --list-milestones` on 2026-12-09: v0.7.0 — Quality (#2), v0.7.1 — Stabilization (#11), v0.7.2 — Deterministic Orchestration (#20), v0.7.4 — Sandboxing & Isolation (#12), v0.7.6 — Testability (#18), v0.7.8 — Design-Chain Panel (ADR-033) (#13), v0.7.10 — Governance Enforceability (#14), v0.7.12 — Tooling, Identity & Validators (#15), v0.7.14 — Docs, Drift & Observability (#16), v0.7.16 — Model Provider Abstraction & Local Inference (#19). For the two themes that have no existing description (v0.7.2, v0.7.16), write a short scope phrase taken from the title only. Do not invent scope.
3. **Renumbering note.** Keep the 2026-08-03 note as history. Add a short note giving the old→new mapping for the later shift. Date it only if `git log` on README.md shows when it happened; otherwise leave the date out.
4. **The v0.6.1 track is not touched here.** The stale release numbers in `worker-cron-prompt.md`'s TRIAGE RULE and Step 0 item 1 belong to #1988. Change only the priority wording, and only where the old text would contradict the new section.

## Prompt

Dispatched by the autonomous worker to the `coder` subagent (exact text below).

```
Implement HOS issue #2537 (docs and prompt text only) in the Worker clone at the current working directory, on branch worker-2537-planning-priority-levels-261209065001-1695850. It is already checked out. Do not create or switch branches, and do not git stash, checkout or reset.

Read first: the issue spec below (it is binding), docs/planning/README.md (whole file), docs/planning/v0.7.0.md principle 6, docs/LABELS.md (priority:* row, line ~51), bootstrap/worker-cron-prompt.md (TRIAGE RULE line ~29, Step 0 items 1-2 lines ~39-40), and the worker design decisions in prompts/docs/planning/README.v2537.md (they bind you).

ISSUE #2537 SPEC (binding):
Change 1, in docs/planning/README.md near the top of "The v0.7.x line", add a short "Release numbering rule" section:
- Even-numbered releases (v0.7.0, v0.7.2, ...) carry planned work. Each has a theme, and deferred work goes to the even release whose theme fits it best.
- Odd-numbered releases (v0.7.1, v0.7.3, ...) are reserved for bugs found in a released version. They hold fixes for bugs reported after the preceding even release ships, and nothing else: no deferred work, no follow-ups from unreleased work, no new capability. Until that even release ships, its odd successor stays empty.
- Once a release is frozen, a new follow-up goes to its theme release unless it blocks an issue kept in the frozen release (#2119, 2026-12-04).
Replace the existing "Numbering convention" sentence (line ~20) so it does not conflict, e.g. by pointing to the new section. Correct the theme table to the open milestones listed in decision 2 of the artifact, linking each to https://github.com/thurlow-research/HumanOversightSystem/milestone/<number>. Remove or correct any line in "Triage criteria" that sends deferred or follow-up work to an odd release or to the frozen v0.7.0. That includes the v0.7.0 row's "general governance/security/accuracy gaps" text and the v0.7.1 row's "follow-ups it surfaces". Leave v0.7.0.md principle 6 as is, or add a link to the new section.

Change 2: add a "Priority levels" section inside the Triage criteria of docs/planning/README.md, stating in so many words:
- priority:critical: severe impact that must jump the queue. Only when waiting for normal ordering would cause severe harm: the pipeline is halted or merging is blocked (for example, a red inner-loop baseline, per worker Step 0.7, or every PR unable to merge); a security exposure open now; data loss or corruption; a shipped consumer install broken or silently missing a control. A critical issue is worked now, in the release being built or its open bug-fix release. It is never deferred to a later theme release and never parked.
  - The test: "If this waited for normal priority order in its release, would that cause severe harm?" If no, it is not critical.
  - Severity of the topic alone (security, governance, "the overseer is wrong") does not make an issue critical. Urgency does.
- priority:high: important work done early in its release, with no queue jump.
- priority:medium: normal planned work. This is the default for a well-specified issue.
- priority:low: nice to have, done if time allows. An unlabeled issue is treated as low.
- Deferring an issue drops critical. When a critical issue moves to a later release or is parked, relabel it high at most, with a one-line note saying why it could wait.
- Only the release in progress and the next planned release carry priorities (ScottThurlow, 2026-12-05). Issues in later releases have no priority:* label. They are retriaged when their release starts. Triage must not add a priority to an issue in a later release.
- Priority confers no privilege. It orders the worker's selection only, and never affects merge authority, risk tier or any gate.
Rewrite Triage criteria rule 1 ("priority:critical always routes to the active release track", the v0.6.1 wording) and the "Decision rule" paragraph (line ~80) so that a critical issue goes to the release being built now. A bug in a shipped release goes to that release's odd bug-fix successor instead. Non-bug work must never route into an odd release. Keep the v0.6.1 row's description of the v0.6.0 bug class, but remove its "also takes any priority:critical bug ... regardless of theme" clause if it conflicts.

Change 3: in docs/LABELS.md, make the priority:* row point to the new Priority levels section (relative link with anchor) and keep its existing ordering text. In bootstrap/worker-cron-prompt.md Step 0 item 2, add a one-line pointer to the section, naming the queue-jump test and the rule that later releases carry no priority. In the TRIAGE RULE line and Step 0 item 1, change only the priority:critical routing wording, and only if it contradicts the new section. Do not change release numbers there (that is #1988).

Style: plain English, short sentences, no new jargon. Keep edits minimal outside the new sections.

Then:
- grep tests/ for literal strings you removed or changed from bootstrap/worker-cron-prompt.md, docs/LABELS.md and docs/planning/README.md (some tests anchor on prompt text). Run every matching test with scripts/oversight/.venv/bin/python -m pytest <files> -q and fix any break by adjusting your wording, not the test.
- Run: bash scripts/oversight/run_gates.sh --diff origin/main  (must be GATE PASS).
- Commit as ONE commit with message:
  docs(#2537): release numbering rule and priority levels; fix the v0.7.x theme table

  <2-4 line body>

  Prompt-Artifact: prompts/docs/planning/README.v2537.md
  AI-Model: claude-opus-5-5
  AI-Risk: MEDIUM
  Supervised-by: ScottThurlow
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  (The trailers must form one contiguous block with no blank lines inside it.) Include prompts/docs/planning/README.v2537.md in the commit. Never use a closing keyword (closes/fixes/resolves #N) anywhere.
Report: files changed, test files run and results, gate result, commit SHA.
```

## Round 2 prompt (review fixes)

Code-review round 1 (head `3ef5144fc`) raised 2 SHOULD_FIX and 2 NIT, with no MUST_FIX. Prompt-fidelity returned minor DRIFT. Dispatched to the `coder` subagent (exact text below).

```
Apply round-2 review fixes for HOS issue #2537 on the checked-out branch worker-2537-planning-priority-levels-261209065001-1695850 in the current working directory. Do not create or switch branches, and do not git stash, checkout, reset or amend. Make a NEW commit on top of 3ef5144fc.

1. SHOULD_FIX, docs/planning/README.md, the v0.7.0 row of the "Take if..." triage table (currently "Frozen. Takes only a follow-up that blocks an issue already kept in v0.7.0 (#2119). ..."). It conflicts with precedence rule 1 and with docs/planning/v0.7.0.md principle 7. Rewrite it to say that v0.7.0 is frozen and takes only (a) a critical bug or security finding in v0.7.0's own code (v0.7.0.md principle 7, consistent with rule 1 and Priority levels) or (b) a follow-up that blocks an issue already kept in v0.7.0 (#2119). Everything else goes to the even release whose theme fits it.
2. SHOULD_FIX, docs/planning/README.md, the 2026-08-03 renumbering table (its "Now" column is stale after the second shift). Relabel that column so it is clearly the numbering as of 2026-08-03 (e.g. "Became (2026-08-03)"), and add one short sentence pointing to the next table for the current numbers. Do not change the mappings themselves.
3. NIT, docs/planning/README.md precedence rule 1: add a short pointer saying the release being built now is the worker's active milestone, set in projects.conf (see the "Active milestone config" section below, linked by anchor).
4. NIT, bootstrap/worker-cron-prompt.md Step 0 item 2: name the queue-jump test explicitly, e.g. 'critical only if it passes the queue-jump test ("if this waited for normal priority order in its release, would that cause severe harm?")'. Keep it on one line and change nothing else in that file.

Plain English, short sentences, minimal edits. Then run: scripts/oversight/.venv/bin/python -m pytest tests/framework/test_cron_prompt_validator_scope.py tests/automation/test_hos_cron.py -q, and bash scripts/oversight/run_gates.sh --diff origin/main (must be GATE PASS). Commit as ONE new commit:
  docs(#2537): review round 2 (critical admission to frozen v0.7.0, renumber-note labels, queue-jump pointer)

  Prompt-Artifact: prompts/docs/planning/README.v2537.md
  AI-Model: claude-opus-5-5
  AI-Risk: MEDIUM
  Supervised-by: ScottThurlow
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
(The trailers form one contiguous block.) Include the modified prompts/docs/planning/README.v2537.md in the commit. No closing keywords. Report the files changed, test and gate results, and the commit SHA.
```
