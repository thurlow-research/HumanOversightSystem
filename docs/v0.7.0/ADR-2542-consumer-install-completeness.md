# ADR-2542: Consumer install completeness

**Status:** Accepted for S1 (AD-1, AD-2, AD-6 S1 scope). AD-3 to AD-5 were withdrawn to the S2 design chain #2593 per human ruling C (2026-12-08, §4, §10). The S2 decisions are re-decided in §11 (#2593, 2026-12-11), which is **Proposed** until the S2 design PR is approved. **ESC-1 has a relayed answer: A** (2026-12-11, human-proxy relay on #2593 applying ScottThurlow's 2026-12-08 direction; §11.5). The proxy is a bot and does not count as human approval, so this is not yet human risk acceptance. `docs/v0.7.0/**` is not protected. The first human gate that sees A is S2a, which edits `scripts/framework/**`. **#2593 stays open, and S2b and every later shipping slice stay blocked, until ScottThurlow explicitly accepts A and its residual from his own account** (§11.5 "Enforcing the block"). Silence, a merged design PR or a bare S2a approval does not count. ScottThurlow may instead overrule A. ARCH-ESC-2 stays a notice and does not block anything.
**Date:** 2026-12-08. **Author:** architect (autonomous worker cycle, no human present).
**Input:** `docs/v0.7.0/REQUIREMENTS-2542-consumer-install-completeness.md` (pm-agent). Tree read at `d839f7c6e`.
**Binds:** `technical-design`, `coder`, `code-reviewer` and the reviewers for every #2542 slice.

---

## 1. Findings: confirmed, corrected, added

| # | Ruling |
|---|---|
| F1-F4, F6-F12 | **Confirmed** against the tree. F4's skip is at `bin/hos-cron:2839-2845`. The consequences of F1-F3 and F7-F10 (shipping, the install-failure change, the ship-set tests and protection) belong to S2 (#2593). |
| F5 | **Confirmed, and it is wider than stated.** `_audit()` (`bin/hos-cron:499-509`) runs `scripts.automation.lib.cycle_log` through the isolated runner `bin/lib/pymod_runner.py`. The runner serves only files that are **tracked at the `origin/main` anchor** and exits 78 on anything else. `2>/dev/null \|\| true` then swallows that exit. A consumer therefore loses audit events in two cases: the file is absent, or it is present on disk but not yet committed to the consumer's `main`. The second case is the normal state between an upgrade and its merge. A durable record cannot depend on any repo file. |
| F13 (new) | **A consumer overseer stalls silently today. It does not approve.** `overseer.md:416` treats "no block at all" as `pending`, and `:428` ends handling for a pending PR. So a consumer overseer never approves a PR, and it never escalates one either. A PR at any tier sits with no signal. REQ-3 is needed to make that stall visible. It is not needed to stop unreviewed approvals. |
| F14 (new) | `_osr_apply_label` (`hos-cron:2630`) applies `needs-human` through `bootstrap/edit_issue.sh`, which is not shipped (F9). Until S2 ships it (S2, #2593), a consumer cannot apply the label from either the launcher or the model. S1 must not count on the label landing (see §3, AD-2). |
| F15 (new) | `scripts/oversight/lib/audit_log.py` ships through the `scripts/oversight/` rsync and has a stdlib-only `write [root]` CLI that reads its event from stdin. It is the writer `cycle_log` itself delegates to, so it produces identical records. |
| F16 (new) | `protected_surfaces.txt` **ships to consumers** (it is in `framework_consumer_files.txt`). It is the **only** list read by `require_human_approval.py` and `gen_codeowners.sh`. Consumers cannot extend it: the upgrade overwrites it with an unconditional `cp`. Any protection ESC-1 adds therefore applies to the HOS repo and to every consumer at once (S2, #2593). |
| F17 (new) | `scripts/__init__.py` and `scripts/automation{,/lib}/__init__.py` exist. The runner tolerates namespace directories, but plain `python3 -m` callers in the wrappers expect normal packages, so the `__init__.py` files must ship as well (REQ-1.1; S2, #2593). |
| F18 (new) | `_OSR_LINE_RE` (`hos-cron:2585`) already accepts `reason=not-installed`, so the block validator does not change. |

## 2. AD-1: Durable `osr-not-installed` record (REQ-3.1, 3.2, 3.6)

Three layers, each independent of the layer before it:

1. **`_audit` fallback writer, for every event.** If `scripts/automation/lib/cycle_log.py` is absent, or the runner refuses it, `_audit` writes the event through the isolated runner with `scripts.oversight.lib.audit_log write "$REPO_ROOT"`. The record has the fields `cycle_log` writes: `event`, `role`, `timestamp`, plus the kv pairs. Build the JSON with `python3 -I -c` and `json.dumps` over argv: stdlib only, no repo import, and no hand-rolled JSON in bash. If both writers fail, keep the existing one-time `WARN: audit event … dropped` line, and widen it to cover a refusal of either writer. This fixes F5 for all events, not only the new one.
2. **State-dir record, which depends on no repo file.** Path: `$_HOS_DIR/osr-not-installed/$PROJECT`, with the directory at mode 700. Write the file atomically (tmp then `mv`) as key=value lines: `first_seen=`, `last_seen=`, `count=`, `cycle_id=`, `missing=<comma list>`, `prs=<#N list>`. The record describes the **current condition**: rewrite it on every affected cycle, and delete it on the first cycle in which the runner is complete. The audit event (layer 1) carries the history. This mirrors `_OSR_STATE/phase-aborts`.
3. **WARN on stderr**, which is the cron log: `WARN: osr phase NOT INSTALLED — missing <files>; N actionable PR(s) have no second review this cycle`. It replaces the current informational line.

**Event names:** `cycle-osr-not-installed` (`missing=… prs=…`) and `cycle-branch-reap-not-installed` (`role=… site=…`). Both follow the `cycle-*` naming. The reap case (F6) uses layers 1 and 3 only. It fires once per cycle, and only when a reap site would otherwise have run, meaning its mode is not `off`. No state file is needed, because a skipped reap does not block any PR.

**Runner completeness check:** all three files must be present (`scripts/automation/lib/overseer_second_review.py`, `scripts/automation/pr_review_cli.py`, `bin/lib/osr_phase.py`). Today only the first is checked. Presence on disk is enough to decide **not-installed**. A file that is present but untracked keeps its current route: the runner refuses it, which becomes a phase-error, and three phase-errors apply `needs-human`. That route is already loud.

## 3. AD-2: Context marker and overseer rule (REQ-3.3-3.5)

- When the runner is not installed, hos-cron renders the block in **pure bash**, as `_osr_phase_error_block` does today: one line per actionable PR with `verdict=pending reason=not-installed`, everything else `-`, and `label=-`. Parametrise the existing function by reason. Do not add a second renderer. It must not call `osr_phase.py`, which is one of the files that may be missing.
- `overseer.md` (CORE, near :416) and `overseer-cron-prompt.md` gain one rule. `reason=not-installed` means the second review is **not installed**, which is distinct from `phase-error`. At MEDIUM or above, the overseer takes the HUMAN_REQUIRED path with the reason `second review not installed`, applies `needs-human` and never approves. **If the tier cannot be established, treat it as MEDIUM or above (fail closed).** Below MEDIUM, the PR follows the `not-required` path.
- **Correctness condition for the LOW branch.** For a consumer, this branch is a **loosening relative to today**, where no block means pending and nothing is approved (F13). It is allowed only where the tier comes from the same source the runner's tier computation reads. The TD must name that source and cite it. The model's own reading of the diff is not enough. If `pr_review.sh`'s G1c refuses a LOW approval without an OSR record, that mechanical refusal stands, and the text must not tell the model to work around it.
- If `needs-human` cannot be applied (F14), the HUMAN_REQUIRED verdict must say so in its executive summary. The state record and WARN from AD-1 remain the operator's signal.

## 4. AD-3 to AD-5: withdrawn to the S2 design chain (#2593)

AD-3 (ship-set mechanism, REQ-1), AD-4 (completeness test, REQ-2) and AD-5 (ESC-1, protecting `scripts/automation/**`) are **not part of this ADR's accepted scope**. They were withdrawn by human ruling C on #2542 (2026-12-08) after they reached the architect's round cap (§10). Sections 5 and 6 are retired, and the later sections keep their numbers.

- **History.** The last full text, at round 8, is in commit `d7249ccff`. It is a **non-binding starting point** for S2 and not an accepted decision.
- **Owner.** The S2 design chain, #2593, owns the ship set (REQ-1), the completeness test (REQ-2) and ESC-1, with spec-gap #2590 folded in. The withdrawn text's conditions on S2 (the follow-up issue for unprotected code run with the overseer token before S2 merges, and the `.hos-manifest` follow-up for the hard-coded `bootstrap/` block) are #2593's to keep or revise, and they no longer bind from this ADR. #2593 carries the three second-review findings left open against `d7249ccff`, and the two code-reviewer SHOULD_FIX items, unresolved.
- **ESC-1** is to be re-evaluated in #2593 against #1276 (a vendored, gitignored installed copy, made read-only by the v0.7.4 sandbox work), not decided as a choice between the round-8 options.
- **Superseded by §11 (2026-12-11).** The S2 chain re-decided AD-3 to AD-5 and AD-6's S2 slicing in §11. This section stays as the withdrawal record.
- **S1 does not depend on them.** Checked against `TD-2542-S1-osr-not-installed.md` (including delta 5) and §8. The TD cites only F13, F14, AD-2, AD-2a and §8/§9 of this ADR. It names no ship-set entry, extractor, allowlist, closure test or protected-surface change. §8 already places `framework_consumer_files.txt`, ESC-1 and REQ-1 and REQ-2 out of S1.

## 7. ARCH-ESC-2 (notice only, non-blocking)

AD-1's general fallback means consumer cycles start writing per-entry records under the consumer's `audit/log/` from S1 onward. Before, they wrote none. This is the surface the shipped contract already describes, and S2 would create it anyway by shipping `cycle_log`. REQ-3.1 (PM) already requires a consumer audit event. The architect classifies this as **no new retention surface** and proceeds. It is recorded here so the human sees it. If the human objects, the fallback narrows to the two `*-not-installed` events with no other change.

## 8. AD-6: Slicing

The PM's order is confirmed: S1 makes the failure loud, S2 ships the set and adds the completeness tests and docs, S3 adds the offline proof and the HOS-assumption audit, and S4 adds the v0.5.0 upgrade. Each slice is at most 15 files, and A2 holds: no release cut between S2 and S3. The design of S2 and later slices, including whether S2 splits into S2a and S2b, is owned by the S2 design chain #2593 (§4). Any split stays under the same A2 condition. S2 also absorbs the G1c part of AC-3 once `pr_review.sh` ships.

### S1 scope (exact)

| # | File | Change |
|---|---|---|
| 1 | `bin/hos-cron` | AD-1 layer 1: `_audit` fallback writer. Three-file runner check at :2839. AD-1 layers 2-3 for OSR. `_osr_phase_error_block` takes a reason, and renders `not-installed` with no helper. Reap-skip WARN and event at the three guarded `readopt.py` sites (:2036, :2081, :2092), only where the mode is not `off`. Clear the state record when the runner is complete. |
| 2 | `.claude/agents/overseer.md` | AD-2 rule beside :416, including fail-closed on unknown tier and the "label could not be applied" disclosure (protected). |
| 3 | `bootstrap/overseer-cron-prompt.md` | Same rule, worded to match (protected). |
| 4 | `scripts/automation/lib/cycle_log.py` | Docstring event list only: add the two new events. |
| 5 | `docs/CRON-SETUP.md` | :335: "skips silently" becomes the WARN and event behaviour. Add the `osr-not-installed` state record to the state-dir description. |
| 6 | `tests/automation/test_hos_cron_osr_not_installed.py` (new) | Scratch consumer clone with each of the three runner files removed in turn, one stub actionable MEDIUM PR. Asserts: the event is written through the fallback writer when `cycle_log.py` is absent; the state record exists, has mode 700 on the directory, is rewritten and then cleared; the WARN line is printed; the block carries `reason=not-installed` and passes `_osr_block_valid`; the injected prompt text contains the route-to-human rule. Also covers the reap-skip WARN and event, the `off` mode producing nothing, and the both-writers-fail case emitting the one-time drop WARN. |
| 7 | existing `tests/automation/test_hos_cron.py` / `test_osr_phase.py` | Only where they pin the old skip line or the `phase-error`-only renderer. |
| 7a | `tests/automation/test_hos_cron_isolated_python.py` | Only where it pins `_audit`'s old silent stderr: the both-writers-fail case now prints the one-time drop WARN (AD-1 layer 1). |
| 8-9 | `docs/v0.7.0/TD-2542-S1-osr-not-installed.md`, this ADR | Design records. These landed in docs PR #2610 (ruling C split); the architect's binding corrections to them land in their own docs PR, ahead of the code. The code lands as two PRs: the delta-10 PR, then the not-installed fallback PR. Each leaves main working with its own tests. |
| 10 | `scripts/automation/pr_review_cli.py` | AD-2d only: `submit-verdict --expected-head`, D-0b and H-0 (§10, 2026-12-09). No other gate changes. |
| 11 | `tests/automation/test_pr_review_wrapper.py` | AD-2d cases (TD-2542-S1 §8.3, EH-01 to EH-08) and the argv updates the new flag needs. |
| 12 | `tests/automation/test_pr_review_resolution.py` | AD-2d test updates only (TD-2542-S1 §8.2, deltas 10 and 10e): `_make_submit_args` and the kit's `submit` carry `expected_head` (direct `_make_submit_args` callers pass a well-formed head), the `SUBMIT_HEAD` constant and the fixture head that matches it, `test_g1c_15` renamed and reworked so H-0 passes before G1c is reached, and the new `test_g1c_15c` for `pinned_base` on a non-SHA head. |
| 13 | `bootstrap/pr_review.sh` | Header comment only: the new flag in the usage block. No code change. |
| 14 | `prompts/bin/hos-cron.v2542.md` | Prompt artifact for the S1 code changes. |

**Out of S1:** any `framework_consumer_files.txt` change, G1c itself and any change to it, CLI-side recomputation of the second-review tier (TD-2542-S1 residual R1, "G1d"), shipping `pr_review.sh` to consumers, ESC-1, and all of REQ-1, 2, 4, 5 and 6 except the CRON-SETUP sentence that S1's own behaviour change makes false.

## 9. Rulings on TD-2542-S1 (2026-12-08): refines AD-2

The S1 TD record is `docs/v0.7.0/TD-2542-S1-osr-not-installed.md`, not `TD-2542-S1.md`.

- **AD-2a: held PRs (TD-ESC-1). Approved.** A PR in `_HOS_HELD_PRS` renders `verdict=skipped-held reason=not-installed`. This is the mapping `osr_phase.py render` already applies (`:701`), and the meaning `overseer.md:418` already gives `skipped-held` (post nothing, change no label). It stops a HUMAN_REQUIRED re-post every cycle. The reason field still says `not-installed`, so the marker is not lost. If a human removes the label without completing the install, the next cycle routes the PR again. That is correct.
- **AD-2b: tier source for the LOW branch.** The source is the runner's `compute_tier` inputs, `max(classifier tier_floor, AI-Risk trailers over merge-base..head, raise)`. The overseer must evaluate them **from the main checkout** (`tools_root`), never from the PR head. Otherwise a PR could edit `change_classifier.py` and declare itself LOW. Any raise file present means MEDIUM or above. Any error or absent input also means MEDIUM or above.
- **AD-2c: refused approval falls through.** On the LOW branch, if `pr_review.sh` is absent, fails, or refuses the approval (G1c or any other gate), that head is handled as MEDIUM or above for the cycle, with no retry. Without this rule the LOW branch could loop silently. That loop is the same failure REQ-3 exists to remove.
- **AD-2d: verdicts are bound to the head the overseer checked (2026-12-09, §10).** Every `submit-verdict` call with `--event approve` or `--expected-action APPROVE` must name the head it checked as `--expected-head <40-hex lowercase SHA>`. A missing or malformed value is a usage error (exit 2) raised before any GitHub read. If the PR's fetched head differs, the CLI refuses with exit 3 and `refusal_reason` `expected_head_mismatch` before every other gate, skip and write, and posts and writes nothing. Otherwise the review's `commit_id`, the interim sign-off and the check marker all name that head, and the CLI reads the head only once. For other verdicts the flag is optional and is checked the same way when given. `overseer.md` passes the head its step 4a checks matched (the OSR line's `head`, or the `<H>` a not-installed LOW proof used), never a head re-read at posting time. Refines AD-2c: `expected_head_mismatch` does **not** fall through to MEDIUM or above. The head moved, so the PR is re-evaluated from step 4a next cycle with nothing posted and no label changed. Why approval reviews are included: G1c ties an approval to *a* valid record for the fetched head, not to the head the other checks ran on, so returning the PR to an earlier head that has a valid record would pass G1c. Still model-performed (stays in S2, #2593): the LOW proof itself (R1), and the rule that the overseer passes the checked head rather than a re-read one (R2).
- **TD-ESC-2. Approved.** Record parity with `cycle_log`'s hard-coded `role: "worker"` is correct for S1, and the new events pass `role=$ROLE` explicitly. Condition: the worker files a follow-up issue to fix `cycle_log`'s role field (and the fallback with it) before the S1 PR opens, and links it from the PR.
- **TD-ESC-3. Approved.** A consumer worker without `readopt.py` has lost real function (`reap-landed`), so a WARN on every non-idle cycle is accurate, not noise. It ends when S2 ships `readopt.py`, and A2 means no release ships that gap. Treating `HOS_BRANCH_COUNTS=0` as branch-counts' `off` is correct.

## 10. Amendments

- **2026-12-08 (round 9, human ruling C on #2542): AD-3 to AD-5 withdrawn to the S2 design chain #2593.**
  - **Split.** After round 8, the architect's round cap, further second review still found open defects in AD-3 to AD-5. The worker escalated, and the human ruled C: land REQUIREMENTS, this ADR's AD-1 and AD-2, and TD-2542-S1 (with delta 5) now, and move AD-3 to AD-6's S2 design, ESC-1 included, into its own chain with #2590. This ADR now accepts AD-1, AD-2, AD-6's S1 scope and the §9 rulings. §4 records the withdrawal, and §5 and §6 are retired. This round is the ruling's implementation, not a sixth design round. Nothing in AD-1, AD-2, §7 or §9 changed.
  - **History.** Rounds 1 to 8 (the AD-4 extractor fixes, the declared ship set, the default-deny scan and its invariant, the ESC-1 options and the closure-check protection) amended only AD-3 to AD-5. Their full text, and the amendment bullets that recorded them, are in commit `d7249ccff`. None of those bullets amended AD-1, AD-2 or the TD-2542-S1 deltas, so none is kept here.
  - **Open findings.** The three second-review findings left open against `d7249ccff` were carried to #2593 **unresolved**, not rejected. The two code-reviewer SHOULD_FIX items went with them.
  - **Startup-gap / affected sign-offs.** TD-2542-S1 (including delta 5) and the local S1 code on `worker-2542-install-completeness-261208080501-1512213` never used AD-3 to AD-5. So their sign-offs stand, subject to the delta 3 to 5 re-review that TD-2542-S1 already records. The earlier architecture approvals of §4 to §6 (rounds 3 to 8) lapse with the withdrawn text. Nothing has been built against it. ESC-1 was never answered, so no human decision is superseded.
- **2026-12-09 (#2601 bounce, overseer finding `ad86f71eb6d0-F1`; ops-reviewer SHOULD_FIX on #2601): AD-1 layer 3 WARN wording only.** The text changed from "N actionable PR(s) will be routed to a human" to "N actionable PR(s) have no second review this cycle". The old text promised routing the launcher never performs: `bin/hos-cron` applies no label at this point, the overseer applies `needs-human` only to MEDIUM-or-above PRs under AD-2, LOW PRs may proceed under AD-2b/AD-2c, and held PRs are already held (AD-2a). The decision is unchanged: layer 3 is still a WARN on stderr that replaces the informational line. TD-2542-S1 delta 8 carries the same text. No other decision changed.
- **2026-12-09 (#2601 bounce 2, overseer codex finding `25bf3453f64e-F1`, HIGH, CWE-367): AD-2d added; S1 scope widened by four files.** The not-installed LOW path proved head H, but `submit-verdict` posted on whatever head it fetched, so an Expected action `APPROVE` verdict and its interim sign-off could land on a later, unproven head. AD-2d closes this by binding the verdict to a named head (TD-2542-S1 delta 10, §4.4). The architect widened the TD's draft from `--expected-action APPROVE` to every `--event approve` as well, for the flip-back reason recorded in AD-2d. §8 gains files 10 to 13. G1c itself, and any CLI-side tier recomputation (R1, "G1d"), stay out of S1 and go to S2 (#2593): G1d is a new merge-governance gate for every no-record APPROVE comment, and it cannot run in two of the three not-installed configurations. The worker files the G1d issue into #2593 (filed as #2607) and cites it in the PR body before the fix head is pushed. Product-boundary check: AD-2d is purely narrowing. A moved head now gets no verdict that cycle and is re-evaluated next cycle, so no new approval path or failure mode opens to users. It changes no cost, retention or operational surface, and `pr_review.sh` does not ship to consumers until S2 (F14). The PR is protected-surface and human-approved, and TD-2542-S1's Human Review Required section asks the human to confirm the scope. Startup-gap: yes, because the binding belonged with delta 5's 40-hex `<H>`. Affected sign-offs: as recorded in TD-2542-S1 delta 10. PR #2606's sign-offs stand only for files delta 10 does not touch. The overseer text, the cron prompt, NI-10c and the four new files need a full re-review and a second review against the finding. AD-1, AD-2, AD-2a, AD-2b, AD-2c (apart from the refinement above), TD-ESC-2 and TD-ESC-3 are unchanged. **AD-2d extension (delta 10c, codex finding at `3bb30844f`, CWE-367, #2608 merge-`sha` part):** the step 6 AUTO_MERGE merge `PUT` sends `"sha"` equal to the head passed as `--expected-head` that cycle, never re-read, so it merges only the head the approval names (step 1a's `merge_pull` already does). A 409 is treated as a moved head, exactly like `expected_head_mismatch`: no merge, no retry, nothing posted, no label, re-evaluate next cycle. Other merge failures keep comment plus `needs-human`. Narrowing only (it can stop a merge, never cause one); no product-boundary change. #2608's `commit_id` and recovery-wording items stay open. **AD-2c/AD-2d clarification (delta 10d, agy findings at `8b7cae812`):** (i) AD-2c governs every step 6 rule for a not-installed LOW PR: any failure of a `bootstrap/pr_review.sh` call (`request-reviewer` or `submit-verdict`, delta 10e) other than `expected_head_mismatch`, a G1c refusal included, falls through to the MEDIUM-or-above routing, overriding step 6's G1c "re-evaluate next cycle" and halt rules for that PR. Without this, G1c (which always refuses when no runner exists) would loop the PR forever. The fallback verdict never falls back again. (ii) Under AD-2d's "optional for other verdicts" clause, the not-installed MEDIUM-or-above verdict and the `hold` verdict omit `--expected-head`: both are `--event comment` with Expected action `OTHER`, both follow `needs-human`, and a binding refusal would leave a held PR with no verdict saying why. Residual R3: such a verdict can land on a head the overseer did not check and carry the neutral interim sign-off for that head; it makes no claim about any head's code, step 1a cannot merge on it (rule 7 needs `action=APPROVE`), and a designated human's approval of that exact head remains the control. Relative to `main` this is no loosening. (iii) Step 6b's batch merge uses the delta-10c `sha` binding and 409 rule. No product-boundary change: (i) only enforces the human routing AD-2c already decided, and (ii) and (iii) open no new approval or merge path. **Deferred to #2609 (codex finding at `8a2c1accd`, CWE-367):** binding the approval and merge to the assessed base ref/tip is out of S1, because no approval or merge on `main` was ever base-bound and AD-2's `base.ref` precondition only narrows (a PR not on the default branch at check time is routed to a human), so the residual window, a retarget after the check, is the same one every existing approval path already has and step 1a's post-merge `MERGED_BASE_MISMATCH` check still detects it.
- **2026-12-11 (#2593, S2 design chain, round 1): §11 added. AD-3 to AD-5 and AD-6's S2 slicing are re-decided.**
  - **What changed against `d7249ccff`.**
    - The ADR no longer specifies a tokenizer grammar in prose. One normative invariant binds: default-deny, so any doubt is drift (§11.1). The grammar is pinned by a fixture catalogue in the S2 TD, which slice S2a owns (§11.6).
    - The A'/B' closure-protection test is withdrawn. ESC-1 is re-framed against #1276 (§11.5).
    - The check's own integrity is decided separately from ESC-1 (§11.4). The codex CWE-427 finding is answered there.
    - The two agy findings are answered in §11.2 (P2b `..`) and §11.4 (mutation-test validity). The two code-reviewer SHOULD_FIX items are answered in §11.3 and §11.4. The #2590 items are confirmed or retired in §11.7.
  - **Startup gap.** No. AD-3 to AD-5 were raised in the initial review and withdrawn by ruling C. They were not missed.
  - **Affected sign-offs.** Nothing has been built against AD-3 to AD-5, so no sign-off is orphaned. The S1 sign-offs (§4, §10 round 9) stand. The PM's ESC-1 recommendation B in REQUIREMENTS-2542 §6 is superseded by the question in §11.5, and REQUIREMENTS-2542 §6 now points here.
  - **Product-boundary checkpoint.** Two items were routed:
    - ESC-1 goes to the human (§11.5). It covers governance, the residual security risk and the review burden. Open at round 1. **Answered A on 2026-12-11** (see the ESC-1 round note at the end of this section).
    - F7, the switch from an install warning to an install failure (§11.2, D3.5), went to `pm-agent`, because it changes a failure mode the user can observe. **Cleared conditionally, 2026-12-11.** pm-agent added REQ-1.8 with conditions (a) to (e) and an AC-1 clause, later extended to (f). D3.5 now adopts them and specifies the check as a pre-flight over every list entry, run before the installer's first write to the target, rather than a change inside the copy loop.

    Everything else in §11 only makes tests stricter, **except D3.5**, which changes installer behaviour and is the F7 item above.
  - **Code-review round 1 (CHANGES_REQUESTED), fixed in the same round.**
    - M1: D3.5(e) wrongly said the existing source validation already falls back on a missing list entry. `source_looks_valid` checks only `REQUIRED_SOURCE_PATHS`. S2b now must make list completeness part of source validation, and two test rows are added.
    - S1: D4.8's third-party allowlist moves into the protected check directory.
    - S2: D4.7 scrubs `PYTEST_*` from the environment and extends m3 to cover it.
    - S3: D4.7 names the required CI job as the authoritative gate; the local inner loop is advisory.
    - S4: §11.6 "Landing" keeps ESC-1's merge block explicit for S2a.
    - N1: D3.6 defines its two rules inline.
    - N3: the fixture rows stay in the ADR, but only as mandatory seeds that record each finding's evidence. The full catalogue is the TD's.
  - **Security review round 1 at `f540bf192` (CHANGES_REQUESTED), all fixed in round 4.**
    - M1: D4.8 forbids `scripts.*` package imports in check code. A sanctioned loader resolves paths with `realpath`, matches the resolved path, and refuses symlinks.
    - M2: dynamic-import, `exec` and `sys.path` primitives are banned in check code, as distinct from the extractor parsing them in target files. Files must have regular git modes.
    - M3: the D3.6 no-node rule is now an enumerated non-code allowlist, and literal references to any tracked file are edges.
    - M4: binding S2a conditions on the CI job: hash-pinned provisioning, always runs, a human re-run of `setup_branch_protection.sh`, and context-test coverage.
    - M5: m1-m6 are paired controls, and the floor lives in the runner.
    - S1: ESC-1 adds option B2 and states the A loop. The recommendation moves to B2, and §11.4's scope is stated per answer.
    - S2: the human may override D5.1.
    - S3: C5 and the interim exposure are recorded.
    - S4: the merge block is enforced by `blocked_by` edges and `needs-human`.
    - S5: an allowlisted environment, a pinned interpreter path, `-B` and `pycache_prefix`.
    - S6: `dynamic:` entries are keyed by ordinal with a pinned count, and their paths are edges. `withheld:` lines allow no open globs.
    - NIT: the hard-coded copies are added to the D3.2 follow-up.
    - Nothing was rejected.
    - D3.5 now mirrors pm-agent's REQ-1.8 update:
      - (d) adds "or environment variable";
      - (e) checks completeness only after the published-commit verification, never in place of it, and `--local` has no trust anchor;
      - a new (f) validates entries (no absolute paths, no `..`, regular files only, no symlinks).

      The AC-1 rows are mirrored too.
  - **Code-review round 3 (CHANGES_REQUESTED) and security round 2 (APPROVED with residuals), round 5.**
    - M1: D4.8 now enumerates exactly three launch exemptions: the runner's single interpreter launch, mutation tests through one launch function, and the resolved and matched `hos_install.sh` call.
    - S1: #2593 stays open until ESC-1 is answered, and the design PR carries no closing keyword.
    - N1: REQUIREMENTS condition counts are corrected.
    - N2: D3.5 is excluded from "only makes tests stricter".
    - N4: the matcher is cited as `matched_surfaces` (`:79`).
    - N3 (proportionality): not taken. Each constraint in §11.4 records a finding and its reason, and the mechanics stay with the TD.
    - The five security residuals are carried to the S2a and S2b TDs in §11.8.
  - **Round 6 (code-review round 4 M1, security round 3 note).**
    - D4.7's branch-protection condition now matches §11.8 item 3: S2a merges, a human runs the setup script, S2b and S2c are blocked until the context is confirmed, and the S2b PR body records it.
    - §11.8 item 2 now also covers D4.8 exemption 3, and requires the scratch install to run offline with no credentials.
    - Product boundary: B2 is a new ESC-1 option, so it goes to the human through D5.3 and binds nothing until answered. It changes no runtime behaviour, cost or retention surface.
  - **Round 7 (ESC-1 answered A, 2026-12-11).**
    - The human-proxy relayed the answer on #2593 (09:33Z). It follows ScottThurlow's 2026-12-08 direction on #2542 (comment 7527421811): re-evaluate ESC-1 against #1276, do not widen protected surfaces PR by PR. §11.5 D5.3 records the decision, its rationale and the residual it accepts.
    - A is the option as posed: S2a adds only `tests/framework/install_refs/**`. `scripts/automation/**` stays unprotected until #1276.
    - Edited to match: the Status line, §11.4 (scope stated for A), §11.5 (the block and its closure), §11.6 (S2a row and "Landing") and §11.7 item 3. D5.1, D5.2, C1 to C5, AD-3 and AD-4 are unchanged.
    - The recommendation was B2. The human-side answer is A, and this ADR adopts it. B2's reasoning stays in §11.5 as history, so the overrule path is visible.
    - Startup gap: no. ESC-1 was raised at round 1 and asked at round 4. This round records the answer. Affected sign-offs: nothing has been built against §11, so none is orphaned. The code-review, security and pm-agent approvals of §11 were given with ESC-1 open and every option described, so they stand. The architect's CONDITIONAL (on ESC-1 only) becomes APPROVED **for the design text only**: it confirms that §11 is consistent with the A answer. It is not human acceptance of A's residual. That acceptance comes only from ScottThurlow's own approval: on the design PR if he gives one, and at the latest on S2a.
    - Security advisories L1 to L3 on `fd757bad5` (APPROVED, low): D5.3 now names what B2 would have closed, describes the "no per-PR widening" reading as the proxy's, states that consumers newly acquire the loop, and cites the installer's overwrite behaviour. The block status no longer reads as settled human risk acceptance, and the design PR body must quote D5.3's residual paragraph.
  - **Round 8 (Codex second review at `6a3ea78ad`, request_changes, HIGH tier, Codex-only under ruling D).** All three findings are accepted. Nothing was rejected.
    - **F1 (HIGH, CWE-862).** Round 7 let #2593 close after the design PR merged with no overrule, so silence could clear the gate. It now stays open until ScottThurlow explicitly accepts ESC-1 A and its residual from his own account. §11.5 "Enforcing the block" defines what counts as acceptance and adds an S2a carve-out: S2a has no edge, is held by its own protected-surface approval, and may carry the acceptance. S2b, S2c and any split keep their edges, and the overseer checks the acceptance link's author before merging S2b. Edited: the Status line, §11.5 ("Enforcing the block", its Status bullet, the D5.3 heading and the Source bullet) and §11.6 "Landing". The round 7 note above is history and is superseded on this point.
    - **F2 (HIGH, CWE-59). Superseded by round 9.** D3.5 adds (g), destination containment at write time, and §11.8 adds item 6. The gap is pre-existing in `cp_framework_file`. S2b closes it.
    - **F3 (MEDIUM, CWE-367). Superseded by round 9.** D3.5 adds (h), staged publish with rollback, and §11.8 adds item 7. The §11.6 S2b row now cites REQ-1.8 (a) to (h).
    - **Product boundary (superseded by round 9).** (g) and (h) add install failure modes a user can observe: a symlinked destination now fails the install, and a source change mid-install fails it with a rollback. They went to `pm-agent`, who is adding REQ-1.8 (g) and (h) in parallel. D3.5 adopts them on the same terms as (a) to (f). F1 tightens a human gate and changes no runtime behaviour.
    - **Startup gap (the F2/F3 part is superseded by round 9).** F1: no. It corrects round 7's own wording. F2 and F3: yes, in part. Destination safety and atomicity belonged with REQ-1.8 when D3.5 was first written in round 1. Nothing has been built against D3.5, so no code sign-off is orphaned. The round 1 to 7 approvals of D3.5 and §11.8 (code-review, security-reviewer, pm-agent) were given without (g) and (h), so those sections need re-review at the round 8 head. The other §11 approvals stand.
    - Product boundary: the answer is the human-side decision D5.3 asked for. It adds no runtime behaviour, cost or retention surface beyond what A already described.
  - **Round 9 (2026-12-11, human-proxy ruling B on #2593, 13:33Z).** Round 8's review was not green: code-review raised a MUST_FIX on the scope of (g), and security was CONDITIONAL with four mediums. The ruling avoids another design round.
    - **Dropped: D3.5 (g) and (h), and round 8's §11.8 items 6 and 7.** The write-path gap is pre-existing in `cp_framework_file` and the other upgrade writes. It is wider than S2, and fixing it here would run this chain further past its round caps. F2 and F3 are filed as #2635 (v0.7.0, priority:high). D3.5 now adopts REQ-1.8 (a) to (f). Its Mechanism bullet names the after-pre-flight source change as a residual tracked in #2635.
    - **Binding condition: S2 must not widen the gap.** New §11.8 item 6: the S2b slice issue is `blocked_by` #2635 when it is filed, because S2b ships the larger file set through the same write paths. The §11.6 S2b row says so.
    - **F1 is kept as written.** §11.5 "Enforcing the block" is unchanged.
    - **F1 security mediums bound, not redesigned.** New §11.8 item 7 makes them S2b TD obligations for the acceptance check: check content as well as author, refuse an edited or stale acceptance, and identify ScottThurlow positively (login, `user.type` User, numeric id).
    - **Product boundary.** Dropping (g) and (h) removes the round-8 failure modes from S2, so no new user-visible behaviour remains to clear. #2635 carries them to `pm-agent` again. The `blocked_by` edge delays S2b; the ruling accepts that.
    - **Startup gap and sign-offs.** Nothing has been built against D3.5 or §11.8. The round-8 re-review of D3.5 and §11.8 is replaced by a review of the round-9 text. The other §11 approvals stand.
  - **Round 10 (2026-12-11, human-proxy ruling B on #2593, 15:03Z).** The final Codex-only second review raised N1 and N2. Both were verified against the code.
    - **N1 (HIGH, CWE-829).** The authoritative tier's installer executes `scripts/oversight/validators/regions.py` from `HOS_SOURCE`, which is unprotected, so a PR could run its own code inside the check.
    - **N2 (MEDIUM, CWE-1287).** D3.3's pinned match count misses a one-for-one swap.
    - **Not fixed here.** Both are filed as #2636 (v0.7.0, priority:high). The ruling avoids another design round. New §11.8 item 8 binds them on the S2a TD, and the S2a issue is `blocked_by` #2636. Edited: §11.8 (intro and item 8), the §11.6 S2a row and "Landing", and one pointer sentence each in D3.3, D4.8 exemption 3 and §11.8 item 2. No other decision changes.
    - **Product boundary.** None. There is no runtime behaviour change, only sequencing. If the S2a TD picks N1 option 1, that widens ESC-1 = A's scope and needs a fresh human ruling (§11.8 item 8).
    - **Startup gap and sign-offs.** Nothing has been built against §11. Only the round-10 text needs a confirmation review. The other §11 approvals stand.
  - **Round 11 (2026-12-11, human-proxy ruling B on #2593, 18:28Z).** The final Codex second review raised R1 to R5 on §11.8's slice merge gates.
    - **Not fixed here.** R1 (CWE-829) is appended to #2636. R2 to R5 (CWE-345, CWE-862, CWE-841, CWE-754) are filed as #2637 (v0.7.0, priority:high). R3 is a different gap from round 8's F1: F1 added the acceptance gate, and R3 is about which slices must re-check it. So it is filed, not deduplicated. Edited: §11.8 (intro and item 9) only. No other decision changes.
    - **Product boundary.** None. Only sequencing changes: every shipping slice now waits on #2637.
    - **Startup gap and sign-offs.** Nothing has been built against §11. Only the item-9 text needs a one-shot code-review check. The other approvals stand.
- **2026-12-15 (#2653, S2a TD round 1, architect): two human rulings recorded, and the seven inconsistencies that TD-2542-S2a §18 reports are resolved.** No §11 decision is reversed. Where this bullet conflicts with earlier §11 text, this bullet governs, and only on the point it names.
  - **Recorded, not decided here.**
    - (i) ScottThurlow accepted ESC-1 = A and the D5.3 residual, including the round-11 C2 addendum, from his own account on #2593 (2026-12-11T20:18:32Z). #2593 was closed by hand on 2026-12-13 with a link to that acceptance. The pending-acceptance wording in the Status line and in §11.5 "Status" is superseded. Each S2b and S2c PR still links the acceptance, and §11.8 item 7 and #2637 R3 still apply to them.
    - (ii) Ruling A on #2653 (ScottThurlow, 2026-12-13T08:57:59Z): S2a has no `blocked_by` edge to #2636 or #2637. Their S2a-bound items are **S2a PR acceptance gates** (TD-2542-S2a §13), and the overseer and the human check them on the PR. The R4/C3 "fix on `main`" evidence applies to kind-(a) prerequisites, meaning fixes to pre-existing code that must land first (S2b's #2635), and to #2637's own gates for S2b and S2c. It does not apply to design obligations that a slice's own TD and tests discharge. The edge text in the §11.6 S2a row, in "Landing" and in §11.8 items 8 and 9 is superseded **for S2a only**. The S2b and S2c edges are unchanged.
  - **§11.1 seed source.** The seeds are the fixture cases in `d7249ccff` §4 **and** §5.
  - **D3.6 seed `$REPO_ROOT/.claudetmp/$ID/x`.** This is no node only when every expansion in the suffix is segment-safe (#2637 C4, TD-2542-S2a §8.2.7). Otherwise it is drift. This moves the seed toward drift under §11.1.
  - **D4.7 paired controls.**
    - "The defence for that case" means the minimal set of defences each of which stops the plant on its own. The mutant disables that whole set.
    - Every defence also has at least one case in which it is the only defence disabled.
    - The plant is identical in the intact leg and the mutant leg.
  - **D4.8 exemption 2 (#2637 L-1).**
    - New text: the one launch function in the check directory starts the pinned interpreter on the scratch copy of the runner, with `-I -B`, a fresh `pycache_prefix` and the D4.7 allowlisted environment. It may instead start a venv built from the pinned interpreter inside the scratch directory.
    - The production runner gains no argument, mode or variable that runs another script or disables a defence.
    - Exemption 1 is unchanged. There are still exactly three exemptions, and each is pinned by location.
  - **§11.6 "fixtures only".** This means no extraction, closure or completeness run over the real declared ship set. The D4.8 self-import test still runs over the real check directory and runner, and the D4.9 matcher still runs over the real `protected_surfaces.txt`. Both are required.
  - **§11.8 item 8 N1 boundary (TD-ESC-1): option 2, as R1 constrains it.**
    - The protected installer and its protected dependencies run from the anchor.
    - Unprotected files the installer executes are sha256-pinned in the protected check directory.
    - Python runs through an `-I` shim.
    - A static execution closure refuses any executed file that is unpinned, unprotected or unresolved.
    - This adds no `protected_surfaces.txt` entry beyond `tests/framework/install_refs/**`, so it stays within ESC-1 = A.
    - **Cost.** A change to a pinned dependency needs a human-approved pin bump before the authoritative tier passes. Measured: 0 changes to `regions.py` or `brownfield.py` in about 350 `main` merges since 2026-09-15. The S2c PR body reports this burden.
    - **Network.** Item 2's "no network access" has no fallback: S2c's authoritative tier fails closed when isolation is unavailable.
  - **Slicing.** S2a splits now into S2a-1 (runner, protection, wiring, self-import and loader) and S2a-2 (extractor, catalogue grammar rows, N1/N2/C4), under §11.6's "any split". Neither half ships anything. S2b and S2c wait for S2a-2 and for the §11.8 item 3 confirmation. **Design records (2026-12-15 split, under the standing ruling on #2119, option A, applied by the human-proxy decision on #2653 at 18:04Z):** the S2a-1 design is `docs/v0.7.0/TD-2542-S2a-1-completeness-check.md`. TD-2542-S2a-2 follows in a separate design PR. The original combined TD-2542-S2a (`docs/v0.7.0/TD-2542-S2a-completeness-check.md`) stays at commit `6798c6ab2`, and the "TD-2542-S2a §n" references in this bullet are to that text. Its S2a-1 material moves to TD-2542-S2a-1 with unchanged section numbers. Its S2a-2 material (§8 to §10, and the S2a-2 rows and conditions in the other sections) moves to TD-2542-S2a-2. TD-2542-S2a-1 adds conditions C-25 to C-30, records the architect's ruling TD-Q-17 = B (a `.pth`-free check interpreter for the local inner loop, provisioned per run after design-PR review round 2), and records the Codex second-review residuals under D5.3.
  - **Startup gap.**
    - (i) and (ii): no. They are human rulings made after the review.
    - Exemption 2: yes. L-1 is a defect in the round-5 text. Nothing has been built against it, so no sign-off is orphaned.
    - The other §11 approvals stand.
  - **Product boundary.** Nothing new. The split adds a second protected-surface human approval to the S2a chain. Both halves were already human-gated, and together they carry the same content as one S2a PR.
- **2027-01-01 (#2653, architect): S2a-2 splits again, under §11.6's "any split".** S2a-2 is the pure reference extractor (shell, Python, prose, `dynamic:`, `withheld:`). S2a-3 is exec-position edges, the execution closure and `run_trusted_install` (#2636 N1 and R1), designed in TD-2542-S2a-3 in its own cycle. S2b waits for S2a-2, and S2c for S2a-3; the §11.8 item 3 confirmation still applies to both. #2590 closes with S2a-2. #2653 closes with S2a-3, and #2636 keeps its hold until then. In the 2026-12-15 "Slicing" bullet and in TD-2542-S2a-1 (§3.2, §3.3, §13 G-8, §15 and the TD-2542-S2a-2 deferrals), "S2a-2" means S2a-3 wherever the text concerns exec edges, §9, conditions C-18 to C-22, closing #2653, or the holds on #2636 and #2637. No §11 decision changes.

## 11. S2 decisions (#2593)

**Scope.** This section covers REQ-1 (ship set), REQ-2 (completeness test) and REQ-6 (docs), plus ESC-1. It is a high-level spec under #2155 spec proportionality. It states direction, constraints, interfaces and the decisions that are costly to reverse. The S2 TD (`docs/v0.7.0/TD-2542-S2-*.md`, one document, delta sections per slice) owns the grammar, the fixture catalogue, the file names and the measurements.

**Starting point.** The last full prose text is in `d7249ccff` §4-§6. It is history and does not bind. Where §11 does not restate a rule from it, the TD may keep that rule, change it or drop it, subject to the monotonicity rule in §11.1.

### 11.1 The normative invariant (binds S2a-S2c)

**Default-deny. Any doubt is drift.** Every occurrence of a possible repo-path or module reference in a root has exactly one of three outcomes:
1. It is consumed as an **edge**, which yields nodes.
2. It is consumed with **no node**, through a narrow, enumerated positive rule.
3. It is **pattern drift**, which fails the test and names the `file:line` and the text.

Nothing is silently dropped.

Uncertainty never resolves to "no node". That covers a construct the tokenizer cannot parse, an expansion it cannot classify, a word that is only partly a path, a glob or brace, a result that leaves the repo, and a `..` the rule cannot normalise. Any of these that contains a trigger is drift.

Drift is cleared only by a protected `dynamic:` entry. There are two kinds:
- an **occurrence entry**, keyed by `(file, exact text, ordinal)` and pinning the number of occurrences of that text in the file. It declares either the paths the occurrence expands to or that it is not code. Declared paths are consumed as **edges**, so the ship rule and every node check apply to them exactly as they apply to a resolved edge.
- a **variable entry**, which declares that a name is not a path, quotes the name's assignments in that file, and is invalidated when those assignments change.

The test fails any `dynamic:` entry whose text, ordinal, pinned occurrence count, name or quoted assignments no longer match. So one entry never silently clears a second, newly added occurrence of the same text.

**Grammar by fixtures, not prose.** The ADR does not define:
- the tokenizer: word splitting, quote removal, heredoc and multi-line string tracking, assignment forms, or the trigger set;
- the classified-root rules;
- the prose extractor's stages.

The S2 TD defines them as a **fixture catalogue**:
- **One row per form.** Each row is an input snippet, its host file kind and location, and the expected outcome (edge plus nodes, no node, or drift).
- **One mutation test per detection rule** (§11.4).
- **Table-driven.** The catalogue is data in a small number of files, not one file per fixture, so that it fits the 15-file slice cap.

An implementation is correct if it passes the catalogue and the invariant. A form that the catalogue does not cover is drift by default. So a missed case fails loud, and is not a silent hole.

**Seed and monotonicity.** Every fixture case listed in `d7249ccff` §5 (rounds 1-8) seeds the catalogue, together with the mandatory cases in §11.2 and §11.7.
- The TD may move a seed's expected outcome toward drift (edge or no-node becomes drift) by recording why.
- Moving one away from drift (drift becomes no node or edge) needs architect approval in the TD critique round.

This rule is what stops the catalogue from loosening silently.

### 11.2 AD-3: Ship-set mechanism (REQ-1)

- **D3.1 Explicit per-file list.**
  - `framework_consumer_files.txt` lists each shipped file individually.
  - There is no directory or glob mechanism. This keeps `.hos-manifest` and `--prune` exact, and keeps framework-dev modules withheld (A1).
  - New `bootstrap/` files go in the list, never into new hard-coded installer lines.
- **D3.2 One declared ship set, implemented once.**
  - The extractor module (§11.4 location) exposes the declared ship set. It is the union of:
    - the list;
    - the tracked `scripts/oversight/` rsync set;
    - the installer's hard-coded copies;
    - the shipped agent files;
    - the installer-generated files.
  - The hard-coded and generated items are module constants. A fast test pins them against `hos_install.sh`, and the authoritative tier (§11.3) asserts that each one exists after a scratch install.
  - Condition, kept from `d7249ccff` and widened (security-reviewer NIT): if S2 does not move the hard-coded `bootstrap/` block into the list, the worker files one follow-up before S2b merges. It covers two gaps:
    - those files are missing from `.hos-manifest`;
    - they are outside REQ-1.8's missing-file pre-flight, because they are "install if present" copies.

    Moving them into the list fixes both.
- **D3.3 Exhaustive withheld partition.**
  - `# withheld: <path-or-glob> — <reason>` lines go in the list file. **No open globs.** A `withheld:` line names one file, or a glob with a pinned match count (for example `(n=4)`), and the test fails when the count changes. So a new file can never be withheld silently by an existing glob. A count alone does not catch a one-for-one swap; see §11.8 item 8 (#2636).
  - A test proves that every tracked file under `scripts/automation/` and `bootstrap/` is in exactly one of four places:
    - listed;
    - withheld;
    - in the hard-coded block;
    - the template of a generated file.
  - The test reads the same constants as D3.2.
- **D3.4 Closure is checked by a test, not generated at install.**
  - **Code roots** are every executable file in the declared ship set: `*.py`, `*.sh` and the extensionless `bin/` files.
  - **Edges** are:
    - module edges, including function-local, `-m`, `${_HOS_PYMOD[@]}` and `importlib` string loads, relative imports, package targets and ancestor packages;
    - Python path edges, including `Path(__file__)`-anchored joins, `spec_from_file_location`, `runpy` and subprocess script arguments;
    - shell path edges, meaning a literal repo path or a classified root plus a literal suffix.
  - **Ship rule.** Every node that exists as a file must be in the declared ship set or be named in the REQ-2 allowlist.
    - An ancestor-package or package-target `__init__.py` that does not exist is skipped for shipping, because there is nothing to ship.
    - One that exists must ship. This is F17.
  - **Prose roots** (the shipped agent text and cron prompts) are handled by AD-4. A file they reference that ships is a code root here in its own right.
- **D3.5 A missing list source is an install failure (F7).**
  - **Mechanism: a pre-flight, not a change inside the copy loop.** S2b adds a check that runs over **every** `framework_consumer_files.txt` entry before the installer's first write to the target. Any missing entry stops the install there. The copy loop's `warn … skipping` (`hos_install.sh:1926`) must not stay a way to continue past a missing list entry. Once the pre-flight passes, a missing source at copy time is a failure, not a skip. The pre-flight alone does not give all-or-nothing against a source that changes after pre-flight. That residual is pre-existing and is tracked in #2635 (round 9), not closed here.
  - **Adopts REQ-1.8 (a) to (f)** (pm-agent, 2026-12-11), all of them binding. Round 8 added (g) and (h). Round 9 (ruling B) dropped them and moved them to #2635:
    - (a) The check is all or nothing and runs before the first write. A failed upgrade leaves the previous install and its `.hos-manifest` byte-identical, and a failed fresh install writes nothing.
    - (b) It reports **every** missing entry, says the install source is incomplete, and gives the remedy for `--release` and for `--local`.
    - (c) It exits non-zero, `--dry-run` included.
    - (d) No flag **or environment variable** downgrades the failure to a warning.
    - (e) It checks the **final authoritative source**. Today's source validation does **not** do this. `source_looks_valid` (`hos_install.sh:260-266`) checks only `REQUIRED_SOURCE_PATHS` and never reads `framework_consumer_files.txt`. So a local-tag export that is missing a list entry passes validation, and the tarball fallback never fires.
      - S2b must make list completeness part of source validation in one of two ways. The TD picks which:
        - extend `source_looks_valid` with every list entry, read from the candidate source's own list;
        - run the pre-flight inside `resolve_hos_source` against each candidate.
      - Either way, an incomplete fast-path candidate must trigger the existing fallback to the checksummed release tarball. The install fails only if the last candidate, the tarball, is also incomplete.
      - **Order: provenance first, completeness second.** The completeness check reads the candidate's own list, so a truncated list would pass it trivially. It therefore runs only **after** the existing published-commit verification (`_local_tag_matches_published` for the fast path, the checksum for the tarball), and it never replaces, weakens or short-circuits that verification. A fast-path candidate that fails verification is never used, however complete its list is.
      - **`--local` has no trust anchor.** Its working copy is trusted as it is, and the check only tests that the copy is consistent with itself. `--local` has no fallback, so an incomplete working copy fails directly.
      - Required test rows:
        - a local-tag export that is missing one entry, with a complete tarball: the install succeeds from the tarball;
        - the same, with the tarball also missing the entry: the install fails under (a) to (d);
        - a local-tag export that fails published-commit verification but has a complete list: it is never used.
    - (f) **Entry validation.** The pre-flight rejects, as an install failure under (a) to (d), any list entry that meets one of these:
      - it is absolute;
      - it has a `..` segment;
      - its source path is not a regular file. A symlink is rejected even when it points to a regular file, because today's `[[ -f ]]` (`hos_install.sh:1926`) follows symlinks.

      An entry is joined onto the target path only after it passes. Required test rows: `/etc/passwd`, `bin/../../x`, and a listed source that is a symlink to a regular file. Each fails with the target unchanged, and the error names the entry.
  - **Scope.** (a) to (f) cover list entries only. The installer's hard-coded "install if present" copies are outside REQ-1.8 and D3.5.
  - **Write-path safety is out of scope (round 9).** Destination containment and staged publish for `cp_framework_file` and the other upgrade writes are tracked in #2635. That gap is pre-existing. S2b must not widen it before #2635 lands (§11.8 item 6).
  - **Tests.** REQ-1.8's AC-1 clause binds the S2b test. That is one bogus entry plus one deleted listed file, run three ways: as a fresh install, as an upgrade (the target stays byte-identical) and as `--dry-run`. It also includes the (e) and (f) rows above.
- **D3.6 Mandatory catalogue cases (agy MEDIUM, item 2).** A suffix after a classified root that contains `..` **anywhere** is drift unless the whole suffix is literal. That is the "literal-suffix" rule. A classified root followed by a suffix with no expansion, glob or brace is normalised lexically, and then:
    - a result outside the repo is drift;
    - a result that names a tracked file **anywhere** in the repo is an edge, and the ship rule applies (`.claude/agents/`, `.github/`, `contract/` and `templates/` files ship too, so they are not exempt);
    - a tracked directory or the repo root is consumed with no node;
    - a result whose first segment is in the non-code allowlist (below) is consumed with no node;
    - anything else is drift. That includes `..` in the literal prefix before the first expansion.
  - So `$REPO_ROOT/a/../$SCRIPT` is drift, and so is `$REPO_ROOT/.claudetmp/../$X`.
  - A non-literal suffix, meaning one that contains an expansion after the root, may be consumed with no node only if both of these hold. Otherwise it is drift. This is the "non-literal-suffix, no-node" rule.
    - no `..` and no `.` segment appears anywhere in it;
    - its first segment is complete, literal and in the **non-code allowlist**.
  - **Non-code allowlist (security-reviewer M3: an enumerated allowlist, not a denylist of code directories).** The allowlist starts as `.claudetmp`, `.tmp`, `.ai-local`, `audit` and `.git`. These are runtime or state directories that never hold a shipped file. Every other first segment is drift, including `.claude`, `.github`, `contract`, `templates` and `prompts`. The list lives in the check directory. Adding to it moves outcomes away from drift, so under the §11.1 monotonicity rule it needs architect approval in the TD.
  - Mandatory seed rows (evidence for the finding; the TD's catalogue extends them):
    - `$REPO_ROOT/a/../$SCRIPT`, `${REPO_ROOT}/a/../$SCRIPT` and `$REPO_ROOT/./$SCRIPT`: all drift;
    - `$REPO_ROOT/.claudetmp/$ID/x`: no node;
    - `$REPO_ROOT/.claude/agents/$NAME.md` and `$REPO_ROOT/templates/$X`: drift (first segment not in the allowlist);
    - `$REPO_ROOT/contract/OVERSIGHT-CONTRACT.md`: edge.

### 11.3 AD-4: Completeness test (REQ-2)

- **D4.1 Two tiers in one module (A3).**
  - **Fast tier.** It reads the source agent text, with the PROJECT region stripped, and the cron prompts. It resolves each reference against the declared ship set. It runs in the inner loop and takes under about 2 s.
  - **Authoritative tier (`slow`).** It runs a scratch `--local` install and extracts from the installed text, which is REQ-2.1 exactly. It runs in the release step. S4 runs it for all three install scenarios.
- **D4.2 The prose extractor follows the same invariant.** An agent-text token it cannot classify is drift, never dropped. Its stages are fixture-pinned in the same catalogue. This is the round 1-5 case list in `d7249ccff` §5, under the §11.1 seed rule.
- **D4.3 Two allowlist files.**
  - **REQ-2 allowlist.** `scripts/framework/install_completeness_allowlist.txt`. It is already protected under `scripts/framework/**`, and a `withheld:` line withholds it. It keeps exactly the PM's REQ-2.3 format and staleness rules.
  - **`dynamic:` entries.** They go in a **separate** protected file under `scripts/framework/`. The TD names it.
  - Reason: a `dynamic:` entry is not a path, so mixing the two kinds would break REQ-2.3's "one path plus a reason" contract.
  - Both files are read only through the extractor module.
- **D4.4 SHOULD_FIX (item 5): both REQ-2 tiers sit under the protected runner.**
  - Both tiers live in the check directory (§11.4) and are invoked only through the protected runner.
  - The inner loop and the release step both call the runner. Neither calls pytest on those paths directly.
  - The release step's call is a slow-tier invocation of the same runner, not a second entry point. The collected-count floor (D4.7) is declared per mode: the inner-loop mode counts the fast tier and the fixture tests, and the slow mode counts the authoritative tier as well.
- **D4.5 Measured allowlist size before approval.**
  - The S2 TD measures drift occurrences across the real declared ship set and the resulting count of `dynamic:` entries, split into occurrence entries and variable entries.
  - The S2b PR reports that count before the human approves it. It is the size of the protected allowlist the human is accepting.
  - The round-7 estimate (214 variable pairs) is history only.

### 11.4 Integrity of the check itself (independent of ESC-1)

The rules in this section bind under every ESC-1 answer, but what they buy depends on that answer:
- **Under A, B and B2** the check directory is protected, so these rules make the check an **integrity** control. Neither a PR nor a planted file can fake or weaken it without a human.
- **Under C** the directory is unprotected, so the same rules protect only against **accidents and planted files**, for example a stray `pytest.py` or a hostile environment. An overseer-approved PR can still weaken the check. C does not claim integrity.

**ESC-1 was answered A (§11.5).** So the integrity case applies:
- The check directory, `tests/framework/install_refs/**`, gets its own `protected_surfaces.txt` entry in S2a.
- The runner is under `scripts/framework/**`, which is already protected.
- The REQ-2 allowlist and the `dynamic:` file are under `scripts/framework/`, also already protected (D4.3).
- The required CI job's workflow is under `.github/workflows/**`, also already protected.

What A does **not** cover: the integrity holds for the check, not for what it checks. The check confirms an install is complete. It does not stop an overseer-only PR from changing `scripts/automation/**` code that the check finds and ships. That is the residual named in §11.5.

A gate that a planted file can fake is worthless, whatever it guards.

- **D4.6 One check directory.**
  - The extractor, the closure test, both REQ-2 tiers, the self-import test (D4.8), the fixture catalogue and the mutation tests all live under `tests/framework/install_refs/`.
  - The runner lives under `scripts/framework/`, which is already protected.
  - The directory is not shipped.
- **D4.7 Trusted, isolated runner (codex HIGH, CWE-427, item 1).** The runner must not run `python -m pytest` with the checkout on the import path. Constraints:
  - **Trusted interpreter, at a pinned path (S5).** The runner invokes the interpreter by an absolute path that it resolves itself, never through `PATH`. Neither the interpreter nor its site-packages can be written by checking out a PR. They either lie outside the working tree, or under an untracked venv path for which `git ls-files -- <prefix>` returns nothing.
    - The runner checks this and fails closed.
    - This matters because the current oversight venv is `scripts/oversight/.venv`, inside the tree. It is untracked today, but a PR could add tracked files under it.
  - **Isolated mode (`-I`), `-B`, and a fresh bytecode cache.** `-I` keeps cwd, the script directory and every `PYTHON*` variable off `sys.path`, and it also disables the user site directory. A repo-root `pytest.py`, or any repo-root module named like a stdlib or third-party module, therefore shadows nothing. `-B` stops bytecode writes. In addition, the runner points `-X pycache_prefix=` at a fresh, empty temp directory, so a planted `__pycache__/*.pyc` beside a protected source file is never read. The check directory contains no tracked `__pycache__`.
  - **No unprotected directory on `sys.path` after pytest starts.** pytest's default `prepend` import mode inserts the first ancestor of a test file that has no `__init__.py`. `tests/__init__.py` exists and `tests/framework/__init__.py` does not, so an `install_refs/__init__.py` would put unprotected `tests/framework/` on `sys.path`. The runner must use an import mode, or a package layout, that inserts nothing outside the check directory. The TD picks which.
  - **Config and plugin isolation.**
    - An explicit config file inside the check directory (`-c`).
    - `--noconftest`.
    - Plugin autoloading disabled, with any needed plugins enabled explicitly.
    - No cache provider.
    - **Allowlisted environment (S5, replaces round 3's `PYTEST_*` scrub).** `-I` ignores only `PYTHON*` variables. pytest still reads `PYTEST_ADDOPTS`, `PYTEST_PLUGINS` and the rest, and the loader and shell read `LD_*`, `BASH_ENV` and `ENV`. So the runner starts the interpreter from an **empty** environment (`env -i`) plus an explicit allowlist it defines: a fixed `PATH`, `HOME`, `TMPDIR`, locale, and the runner's own `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`. Nothing else is inherited.
    - This defeats `pytest.ini`, `pyproject.toml` `addopts`, `conftest.py` deselection and environment injection.
  - **Collected-count floor, held by the runner (M5).** The floor for each mode is a constant in the protected runner, or in a file in the check directory that the runner reads. It is never read from configuration the PR head controls outside those two places. The runner fails if fewer tests are collected, or if any collected test is skipped or deselected.
  - **Wiring, and which run is authoritative.** The **required-check CI job** (a protected workflow under `.github/workflows/**`, run on a fresh checkout of the PR head) is the authoritative gate.
    - The local inner-loop run through `run_tests_inner_loop.sh` is **advisory**. It runs in a clone where a model session can write untracked files anywhere. `bin/lib/pymod_runner.py`'s header gives that same reason for refusing untracked code. So a local pass is not evidence a reviewer or the overseer may rely on in place of the CI check.
    - Both invoke the same protected runner. A PR that edits the runner or the check directory runs its own version in CI. That result is untrustworthy, so the human gate on those paths is the control for such a PR. Under the A answer, that gate is the `scripts/framework/**` entry for the runner and the S2a `tests/framework/install_refs/**` entry for the check directory.
    - **Binding S2a conditions on the CI job (M4):**
      - **Provisioning.** The job provisions the interpreter and pytest from a protected, hash-pinned source: a requirements file with `--require-hashes` inside the check directory, or a pinned action version in the protected workflow. It never uses the checkout's `scripts/oversight/requirements.txt` or `ensure_venv.sh`'s project-requirements step. This is the same reason `tests.yml` records for #1380.
      - **Always runs.** The job has no `paths:` filter, no `if:` skip and no `continue-on-error`. A required context that never reports blocks every PR.
      - **Branch protection (order as in §11.8 item 3).** S2a merges with the new job. A human then runs `scripts/framework/setup_branch_protection.sh` to make the new context required. S2b and S2c stay blocked until the context is confirmed required on `main`, and the S2b PR body records that confirmation. No bot can change branch protection.
      - **Test coverage.** `tests/framework/test_branch_protection_contexts.py` covers the new context, so the context list and branch protection cannot drift apart silently.
  - **Mutation tests, each a paired control (M5).** Every case runs twice against a scratch copy that has a seeded unprotected or missing dependency:
    - **Intact run.** The intact runner fails on the seed.
    - **Mutant run.** The same run, with the hostile plant **and** with the defence for that case disabled in a copy of the runner, passes or skips.

    The test asserts both outcomes, and that the intact run's failure names the seed (the intended reason), not some other error. A case whose mutant run also fails is invalid and fails the suite, as in D4.9.
    - (m1) A repo-root `pytest.py` that exits 0 (defence: `-I`).
    - (m2) A module named like each stdlib and third-party module the check imports, plus `sitecustomize.py` and `usercustomize.py`, planted at the repo root and in `tests/framework/` (defences: `-I` and the import mode).
    - (m3) A hostile `pytest.ini`, `tests/conftest.py`, `pyproject.toml` `addopts`, `PYTEST_ADDOPTS` (deselect, or `-p` a planted plugin) and `PYTEST_PLUGINS` (defences: `-c`, `--noconftest` and the allowlisted environment). Separate cases pin `-c` itself, and pin `PYTEST_DISABLE_PLUGIN_AUTOLOAD` against a planted entry-point plugin.
    - (m4) A tracked file under the venv prefix (defence: the trusted-interpreter check; the intact runner refuses).
    - (m5) A lowered collected-count floor, or deselection of one protected test (defence: the floor).
    - (m6) A planted `__pycache__/*.pyc` for a check module (defence: `pycache_prefix`).
  - **Condition.** `run_tests_inner_loop.sh` runs the **whole** suite as `"$PYTHON" -m pytest` from the repo root, so it has the same exposure for every other test. That is wider than #2542. The worker files a follow-up issue before S2a merges and links it from the S2a PR.
- **D4.8 SHOULD_FIX (item 4): protected code imports only protected code.**
  - Every module in the check directory and the runner imports only these:
    - the stdlib;
    - third-party packages named in an explicit allowlist that lives **inside the protected check directory**. The self-import test reads that allowlist, not `scripts/oversight/requirements.txt`, which is unprotected. A new third-party import therefore needs a protected edit;
    - modules inside the check directory itself;
    - protected repo modules, loaded **only by path** through one sanctioned loader in the check directory (below).
  - **No package imports of repo code (M1).** Check code must not `import scripts.…`, `bin.…` or `bootstrap.…`. A package import executes every ancestor `__init__.py`, and `scripts/__init__.py` is unprotected even though `scripts/framework/**` is protected. So `import scripts.framework.x` would run unprotected code.
  - **The sanctioned loader.** It is the only place in the check directory and runner allowed to load repo code. Before loading a repo-relative path it must do all of the following, and it refuses otherwise:
    - resolve the path with `realpath` and require the result to stay inside the repo root;
    - match the **resolved, repo-relative** path against `protected_surfaces.txt`. The matcher (`matched_surfaces`, `require_human_approval.py:79`, built on `glob_to_regex` at `:53-76`) does no normalisation, so it must never see a raw path; `scripts/framework/../oversight/x.py` would otherwise match `scripts/framework/**`;
    - require a git mode of `100644` or `100755` at the anchor revision, so a tracked symlink (`120000`) is refused;
    - load the file under a private module name, so that no ancestor package is executed.
  - **Banned primitives (M2).** Outside the sanctioned loader, check code and the runner must not **call** any of these:
    - `importlib.import_module`, `__import__`, `importlib.util`, `spec_from_file_location`, `runpy`;
    - `exec`, `eval`, `compile`;
    - any mutation of `sys.path` or `sys.meta_path`;
    - `subprocess` or `os.exec*` that starts a Python interpreter, or that runs any repo path not resolved and matched as above.

    **Enumerated exemptions (code-review round 3, M1).** There are exactly three. The self-import test allowlists each one by its location, and any other launch is banned:
    1. **The runner's interpreter launch.** The protected runner has a single launch site that starts the pinned interpreter (D4.7). It is the only place where an interpreter is started.
    2. **Mutation tests.** They run scratch copies of the runner or the extractor only through one launch function in the check directory. That function calls the runner's launch path with the scratch copy as an argument. It does not start an interpreter itself, and the scratch copy lives in a temp directory outside the repo.
    3. **The authoritative tier's install call.** It runs `bootstrap/hos_install.sh --local` through one function in the check directory. Before launching, the function does three things:
       - resolves the script path with `realpath` against the repo root;
       - matches the resolved path through `matched_surfaces`, where `bootstrap/**` is protected;
       - checks that the git mode is a regular file.

       It then runs the script with `bash` at an absolute path, using the allowlisted environment from D4.7. No other repo script is launched. This does not cover code the installer executes from `HOS_SOURCE`; see §11.8 item 8 (#2636).

    The extractor **parsing** these names as text or AST patterns in **target** files is its job and is allowed. The ban covers calls made by check code itself. The self-import test tells the two apart by AST context: a call node in check code is banned, and a string or pattern constant is not.
  - So the fast tier must not import `scripts/oversight/validators/regions.py`, which is unprotected. It carries its own region parser in the check directory, or loads a protected one through the sanctioned loader. The TD decides which.
  - **Self-import test.** It scans every file in the check directory, and the runner, using `ast`. It fails on any other repo import, any banned call, or any check-directory file whose git mode is not a regular file.
  - **Mutation tests**, each a paired control in the D4.9 sense:
    - an import of an unprotected repo module;
    - a `scripts.framework.*` package import, which runs the unprotected `scripts/__init__.py`;
    - a loader call with `scripts/framework/../oversight/x.py`;
    - a tracked symlink inside the check directory that points at an unprotected file;
    - an `importlib.import_module` call and a `sys.path.insert` call in check code.
- **D4.9 Mutation tests must be valid (agy MEDIUM, item 3).** Each mutation test does three things:
  - disables exactly one detection rule (a trigger, an edge kind or a positive rule) in a copy of the extractor;
  - seeds a dependency that **only that rule** detects, for example a `$SCRIPT_DIR/x.sh` shell path for the shell expansion trigger, or an `import scripts.x` for the module edge rule;
  - asserts a **paired control**: the intact extractor reports the seed, and the mutant does not.

  If the mutant still reports the seed, the test fails as invalid. This is the defect in the old test (a), which disabled T2 but seeded a Python import. The catalogue has one such test per detection rule.

  ESC-1 answer A places the check directory under protection, so each mutation test also asserts that the matcher in `require_human_approval.py` flags the changed extractor path.

### 11.5 AD-5: ESC-1, re-evaluated against #1276

**Facts that bind the analysis:**
- #1276 (vendored, gitignored installed copy) is an open `needs-human` epic in milestone v0.7.4. Its design questions Q1 to Q5 are still open.
- The v0.7.4 sandbox work, which makes that copy read-only, is not built.
- S2 must land before the v0.7.0 cut (A2).
- So for v0.7.0 to v0.7.3, nothing from #1276 is in force.
- Today the privileged runner `bin/lib/pymod_runner.py` serves code that is **tracked at `origin/main`**. That is the opposite trust anchor from #1276's.

**D5.1 Architect ruling (technical, final): the end-state control for ESC-1 is the provenance of the executing copy (#1276), not path-protection of a static closure. The A'/B' closure-protection test is withdrawn and is not part of S2.**

Reasons:
1. **It needs a perfect extractor.** Path-protecting a closure only works if the static shell and Python extractor is adversarially complete. Eight prose rounds show that this is the part that does not converge. Provenance does not depend on the extractor at all.
2. **It would gate the check too.** The round-8 two-PR argument shows that a closure boundary must also protect its own checker. A' also gated about 14% of HOS merges in the measured window. #1276 instead puts the trust decision at the install or refresh step. For releases that step is already human-gated, because releases are always human-approved (NG3b) and `docs/releases/**` is protected. Condition C1 keeps it that way for non-release refreshes.
3. **It is stronger for consumers.** No consumer PR can change a gitignored, read-only installed copy at all. That is stronger than a CODEOWNERS gate.

**The human may override D5.1.** D5.1 is the architect's technical ruling, but the posture it sets is a governance choice. The human may reinstate a closure-protection boundary (the withdrawn A' or B'). That reopens the withdrawn `d7249ccff` §6 design, with its round cap reset. This ADR does not recommend it: it would make the non-converging extractor a security boundary again.

As a result, the S2 closure (D3.4) is a **completeness** check. Its default-deny invariant guards against a silently incomplete install. It is not an integrity boundary.

**D5.2 Conditions under which #1276 closes ESC-1.** These bind #1276's design. If any condition fails, ESC-1 reopens. The worker posts them on #1276 and links that comment from the S2a PR.
- **C1. Refresh is human-gated.** The executing copy changes only through a human-initiated install of a validated release, or of a ref a human names. There is no automated refresh from `main`. The planned repurposing of #1201 and #1202 as "refresh installed copy from main" must be human-triggered or release-only. Otherwise an overseer-merged change becomes live privileged code with no human gate.
- **C2. Privileged code runs only from the installed copy.** hos-cron, the shipped wrappers and the privileged Python runner resolve code only from the installed copy, at its recorded SHA.
  - The `pymod_runner` trust anchor moves from "tracked at `origin/main`" to "inside the installed copy".
  - Any fallback to the checkout fails closed.
  - This also covers the round-8 residual: unprotected validators run while the process holds the overseer token. So no separate credential-scoping issue is needed.
- **C3. The copy is read-only in sessions.** The installed copy is read-only to every agent session and cron cycle (the v0.7.4 sandbox). Only the installer, running outside a session, may write it.
- **C4. Imports are isolated.** Every privileged Python run uses `-I`, so neither the checkout nor the cwd can shadow the installed modules. `pymod_runner` already does this.
- **C5. Privileged shell and git are hardened against the checkout (S3).** Privileged shell and git commands run against a checkout that the PR and the model session can write. Some of that state can execute code:
  - `.git/config`, which is untracked and writable by a session: `core.fsmonitor`, `core.hooksPath`, `core.sshCommand` and filter or diff drivers;
  - `.gitattributes`, which is tracked and PR-writable, and names filter and diff drivers.

  Privileged processes must therefore run from an environment allowlist: a fixed `PATH`, with `BASH_ENV`, `ENV`, `LD_*` and inherited `GIT_*` removed. Every privileged git call must neutralise repo-config execution hooks, either with `-c core.fsmonitor= -c core.hooksPath=/dev/null` and no filter drivers, or with `GIT_CONFIG_NOSYSTEM` plus a config the installer controls. #1276 TD names the exact mechanism.
  - **Interim exposure, recorded.** Until #1276 lands, the launcher runs git in the working clone with the clone's own `.git/config`, and `pymod_runner.py` strips only `GIT_*`. A session that can write `.git/config` can therefore run code in a later privileged git call. This is pre-existing and not created by S2. It is recorded as residual risk for ESC-1, not fixed in S2.

**Enforcing the block (S4; S2a carve-out added in round 8).** The block is mechanical, not prose. The worker applies a `blocked_by` edge from every S2 slice issue **that ships to consumers** (S2b, S2c, and any split of them) to #2593, where ESC-1 is asked, through `bootstrap/edit_issue_edges.sh`. It adds `needs-human` to #2593 until the human's explicit acceptance (below) is given. Each slice PR body cites the ESC-1 answer and links the acceptance. The overseer must not merge a slice PR whose issue still has an open edge to #2593.
- **S2a has no edge to #2593 (round 8, Codex F1).** S2a ships nothing to consumers and only adds a protection. It is held instead by its own protected-surface human-approval gate, because it edits `scripts/framework/protected_surfaces.txt`. Its PR body asks ScottThurlow to accept ESC-1 explicitly, quoting D5.3's "Residual A accepts" paragraph. If his S2a approval does not contain that acceptance, S2a may still merge, but #2593 stays open and S2b stays blocked.
- **What counts as acceptance (round 8, Codex F1).** A comment or review body from ScottThurlow's **own account** (not any `BOT_ACCOUNTS` identity, and not a relay) on #2593, the design PR or the S2a PR. It must name the ESC-1 option (A) and accept the D5.3 residual. A bare `/approve`, a PR approval with no such statement, a merged design PR, or no overrule are **not** acceptance.
- **#2593 stays open until that acceptance exists (code-review round 3, S1; tightened in round 8).** The S2 design PR must **not** close #2593: the worker opens it with no closing keyword. If #2593 closed when the design merged, the `blocked_by` edges would clear and the block would disappear. #2593 is closed by hand only after the acceptance exists, with a closing comment that links it. The S2b PR body repeats the link. Before merging S2b, the overseer checks that the link resolves to a comment or review authored by ScottThurlow's own account. If it does not, the overseer routes the PR to `needs-human` and does not merge.
- **Status (2026-12-11).** A relayed answer (A) is recorded in D5.3 below. It came from the human-proxy, which is a bot and not a human approver, so it is not settled human risk acceptance. The block stays in force as written:
  - `docs/v0.7.0/**` is not a protected surface, so the design PR needs no human approval. The first human gate that is certain to see A is S2a, because S2a edits `scripts/framework/protected_surfaces.txt`.
  - The design PR carries no closing keyword. Its body must **quote D5.3's "Residual A accepts" paragraph in full**, so that ScottThurlow sees the residual before #2593 is closed.
  - #2593 closes by hand only after ScottThurlow's explicit own-account acceptance exists, as defined above. A design merge with no overrule does not close it (round 8 replaced that rule).
  - If ScottThurlow overrules, #2593 stays open until the revised answer is recorded here.
  - Each slice PR body cites "ESC-1 = A (relayed)" and links D5.3. A becomes human-accepted only when the explicit acceptance exists. Approving S2a as a protected-surface PR is not enough by itself.

**D5.3 DECIDED: A (relayed 2026-12-11; human acceptance pending).** What remained was a decision about risk acceptance and review burden for the window before #1276 lands. That is a product and policy call, not a technical one, so it went to the human.

- **Source.** Relayed by the human-proxy on #2593 (2026-12-11, 09:33Z). It applies ScottThurlow's 2026-12-08 direction, relayed on #2542 (comment 7527421811): ESC-1 is addressed by #1276, the vendored install, so re-evaluate it against #1276 and do not widen protected surfaces PR by PR. The proxy's relay is not ScottThurlow's own-account answer. A binds S2 only once he explicitly accepts it and its residual from his own account ("Enforcing the block", above). Until then, S2a may merge with its own protected-surface approval, but S2b and every later shipping slice stay blocked. He may instead overrule A. Before S2b merges, an overrule costs only a small edit.
- **Rationale.**
  - #1276 removes the risk at its source. HOS will run only a gitignored, read-only installed copy, so a PR cannot change the code that reviews later PRs (D5.1, under C1 to C5).
  - B and B2 are per-PR widening of protected surfaces. The 12-08 direction said to re-evaluate against #1276 and not to widen protected surfaces PR by PR. Treating that as excluding B and B2 is the **proxy's reading** of the direction. ScottThurlow made no stated ruling on B2, which was not yet an option on 12-08.
  - **What is given up.** B2 would have closed the **direct** self-authorisation loop over the decision modules (§11.5 B2 list) for about 5% of merges (5 of 111, measured at `04a7f757f`). It is not taken.
  - A keeps `scripts/automation/**` where it is today: unprotected until #1276. **In the HOS repo** it adds no new exposure and gates no existing path's merges on the human. For consumers it does add exposure (see the residual below). The one new entry, `tests/framework/install_refs/**`, is a new directory that touched no past merge.
- **What A means for S2.**
  - S2a adds exactly one `protected_surfaces.txt` entry, `tests/framework/install_refs/**`, and regenerates CODEOWNERS with `gen_codeowners.sh`.
  - No `scripts/automation/` entry is added in any slice.
  - Under F16 the new entry applies to every consumer too. It covers a directory that is not shipped, so consumers see no change.
- **Residual A accepts (named).** Until #1276 lands, consumers who receive `scripts/automation/**` through S2 **newly acquire** the self-authorisation loop that HOS has today. This is new exposure for them, not parity with what they had before: today `scripts/automation/**` does not ship.
  - **The loop.** An overseer-only PR in the consumer repo can change `merge_authority.py`, `approval_merge.py` or `overseer_second_review.py`. The overseer then runs the changed decision code on later PRs with no human seeing it. The same holds for the rest of the newly shipped privileged closure (`change_classifier.py`, `run_second_review.sh`).
  - **C5 exposure.** Consumers already receive `bin/hos-cron` and `bin/lib/pymod_runner.py`, so the launcher's git calls against a session-writable `.git/config` predate S2. S2 extends that exposure to the privileged `scripts/automation/**` code the launcher now runs.
  - **Upgrade behaviour (limits duration, not effect).** The installer copies each `framework_consumer_files.txt` entry with `cp_framework_file` (`bootstrap/hos_install.sh:619-630`, called at `:1923-1927`), an unconditional `cp` with no drift check. The drift hard-stop (`:1360-1362`) covers only agent CORE/PACK regions. So a consumer's local change to a listed file is overwritten **if and when** the consumer runs an upgrade and adopts it, without warning. Until then the change keeps acting. Nothing forces an upgrade.
  - **Closed by #1276**, under D5.2 conditions C1 to C5. If any condition fails, ESC-1 reopens.
- **Cheap to undo.** An overrule to B or B2 is one paragraph here plus one `protected_surfaces.txt` edit in S2a (B2's entries land no later than S2b). Nothing built under A has to be reverted.

The question as it was put to the human is kept below as the record of what was asked.

> **ESC-1 (as asked; answered A, 2026-12-11).** ESC-1's end state is #1276's pinned, read-only installed copy (D5.1, under conditions C1 to C5). Until #1276 lands (milestone v0.7.4), how should S2 handle the newly shipped `scripts/automation/**` layer? Reply A, B, B2 or C. (You may also override D5.1 and reinstate closure protection, as stated above.)
>
> - **A.** Accept the interim gap. S2 adds **only** `tests/framework/install_refs/**` to `protected_surfaces.txt`. That entry protects the completeness check itself (§11.4), sits in a new directory, and touched no past merge. `scripts/automation/**` stays unprotected until #1276, as it is in the HOS repo today (recorded in ADR-1928 AF-4).
>   - Exposure in the HOS repo is unchanged by S2. That exposure includes a **self-authorisation loop**: an overseer-only PR can change `merge_authority.py`, `approval_merge.py` or `overseer_second_review.py`, and the overseer then runs the changed decision code on later PRs with no human ever seeing it.
>   - Consumers gain the same class of exposure they already have for every other unprotected shipped file (`scripts/oversight/**`, `scripts/run_second_review.sh`), and the next upgrade overwrites it.
> - **B.** As A, plus a temporary `scripts/automation/**` entry in `protected_surfaces.txt` until #1276 lands. Removing it later is itself a human-approved PR.
>   - Cost: 9 of 111 merges (8%) newly gated in the 2026-11-01 to 2026-12-08 window. This was measured at `04a7f757f` (`d7249ccff` §6) and has not been re-measured.
>   - It is a partial mitigation, not a boundary. The privileged closure outside `scripts/automation/` (for example `change_classifier.py` and `run_second_review.sh`) stays as open as it is today.
>   - Under F16 the entry also applies to every consumer.
> - **B2 (architect recommends, round 4).** As A, plus a temporary entry in `protected_surfaces.txt` for each of these until #1276 lands:
>   - the PM's decision-module list plus `merge_config.py`: `scripts/automation/lib/{merge_authority,overseer_second_review,approval_merge,github,merge_config}.py` and `scripts/automation/{pr_review_cli,merge_authority_cli,overseer_merge_cli}.py`;
>   - the package `__init__.py` paths on their import chains: `scripts/__init__.py`, `scripts/automation/__init__.py`, `scripts/automation/lib/__init__.py`, and the absent `scripts/oversight/__init__.py` and `scripts/oversight/lib/__init__.py`.
>
>   Details:
>   - Cost: 5 of 111 merges (5%) newly gated in the same window, for the module list (`d7249ccff` §6, measured at `04a7f757f`). The `__init__.py` paths were **not measured**. The two absent ones were touched by no merge in that window.
>   - It closes the **direct** self-authorisation loop for the decision logic at the lowest measured cost. It is still not a closure boundary: `change_classifier.py`, `run_second_review.sh` and the other closure files stay as open as they are today.
>   - Under F16 the entries also apply to every consumer.
>   - Removing them when #1276 lands is a human-approved PR.
> - **C.** No `protected_surfaces.txt` change in S2 at all. The check directory stays unprotected too. The runner isolation in D4.7 and the import rule in D4.8 still apply, but a PR that weakens the extractor needs only overseer approval.

Unless the human overrides D5.1, the ruling and conditions C1 to C5 stand. The answer decides only what S2 adds to `protected_surfaces.txt`.

**Why the recommendation moved from A to B2 (round 4).** Security review showed that A's description left out the self-authorisation loop over the merge-decision code. B2 closes that loop for 5% of merges. A is still a legitimate choice if the human accepts the loop until #1276. The human-side answer did accept it (D5.3). This paragraph is kept as history and as the overrule path.

- Under **A**, **B** or **B2**, S2a adds the entries and regenerates CODEOWNERS with `gen_codeowners.sh`. Under B or B2, the `scripts/automation/` entries land no later than S2b, which is the slice that ships the layer. **Answered A:** S2a adds only `tests/framework/install_refs/**`.
- Under **C**, D4.9's matcher assertion is dropped. Not taken: under A, D4.9's matcher assertion stays.

### 11.6 AD-6: Slicing for S2 onward

The order S1 → S2 → S3 → S4 stands, and so does A2: no release cut until S4 lands. S2 splits into three slices, merged in this order. Each slice has at most 15 files.

| Slice | Content | Owns |
|---|---|---|
| **S2a: check infrastructure** | Protected runner (D4.7). The extractor module in `tests/framework/install_refs/`. The **fixture catalogue** and every mutation test (D4.7, D4.8, D4.9). The self-import test. Runner wiring into the PR-required path. The ESC-1 `protected_surfaces.txt` entry (answer A: `tests/framework/install_refs/**` only) and the regenerated CODEOWNERS. Tests run against fixtures only, not the real tree. Ships nothing to consumers. The S2a issue is `blocked_by` #2636 (installer dependency trust boundary and pinned `withheld:` match sets, §11.8 item 8). | **The S2 TD, including the full fixture catalogue and the grammar it pins.** S2b and S2c add only delta sections. |
| **S2b: ship set** | `framework_consumer_files.txt` additions with `withheld:` lines (REQ-1.1 to 1.4). `_SHIP_TOGETHER` (REQ-1.5). Helper and import tests (REQ-1.6, 1.7). The real-tree closure test (D3.4) and partition test (D3.3). The `dynamic:` entries file, with its measured size reported (D4.5). The F7 install-failure pre-flight (D3.5, per REQ-1.8 (a) to (f) and its AC-1 clause). REQ-6 docs (`CRON-SETUP.md`, upgrade docs). The S2b issue is `blocked_by` #2635 (destination containment and staged publish), because S2b ships the larger file set through the same write paths (§11.8 item 6). | The real-tree measurement. |
| **S2c: completeness** | Both REQ-2 tiers (D4.1, D4.4). The REQ-2 allowlist (D4.3). Agent-text and cron-prompt edits that remove HOS-only references (REQ-2.4, protected). | REQ-2's AC-2 mutations. |

- **S2c split.** If S2c's agent-text edits push it over 15 files, it splits into S2c-1 (tiers and allowlist with the current references allowlisted) and S2c-2 (text edits that retire those entries). The TD measures the count first.
- **Landing.** S2a is independent of S2b and S2c: it changes no consumer behaviour and can merge before them. Like every S2 slice, it **cannot merge until ESC-1 is answered** (§11.5, D5.3), because ESC-1 decides its `protected_surfaces.txt` entries. ESC-1 has a relayed answer A, so S2a's entry is `tests/framework/install_refs/**` alone. S2a has no edge to #2593. It does carry a `blocked_by` edge to #2636 (§11.8 item 8). It is held by its protected-surface human approval, and it is where ScottThurlow's explicit ESC-1 acceptance may be given. S2b, S2c and any split of them keep their `blocked_by` edges to #2593 until that acceptance exists (§11.5, "Enforcing the block"). S2b and S2c must both land before the v0.7.0 cut (A2).
- **S3** also takes AC-3's mechanical G1c demonstration, because it shares REQ-4.2's scratch-install harness and needs `pr_review.sh` shipped by S2b.
- **Out of S2a-c:** G1d (#2607), AD-2d residuals R1 and R2, and base binding (#2609). Each is tracked in its own issue and neither blocks nor is blocked by these slices.

### 11.7 #2590 items: confirmation

| #2590 item | Disposition |
|---|---|
| 1. `$REPO_ROOT` shell edges | **Covered.** `REPO_ROOT` is a classified root, but only in a file that assigns it, from `git rev-parse --show-toplevel`, from configuration (`bin/hos-cron`) or from a classified root that normalises to the repo root. An unassigned use, any `${REPO_ROOT<op>…}` form and any unclassified name are drift (§11.1). Mandatory seed rows: `$REPO_ROOT/bootstrap/lib/agent_model.py` and `${REPO_ROOT}/…` in an assigning file (edge); bare `"$REPO_ROOT"` (no node); `${REPO_ROOT:-.}/x` (drift); `$REPO_ROOT/x` in a non-assigning file (drift). |
| 2a. Relative imports | **Covered, resolved and not drift.** They resolve against the importing file's package. Over-depth, or a relative import in a file outside a `scripts/` package, is drift. Mandatory seed rows: `from . import x`, `from .mod import y`, `from .. import z` (edges plus ancestor nodes), and over-depth (drift). |
| 2b. Direct package import | **Covered.** A package target yields its own `<pkg>/__init__.py` node whether or not the file exists, and so does every ancestor. Under D3.4 a node for an absent file is skipped for shipping. A node for an existing file must ship (F17). Mandatory seed rows: `import scripts.oversight` and `import scripts.oversight.lib` (package node, file absent), and `from scripts.oversight import lib`. |
| 3. A' root wording | **Retired.** D5.1 withdrew A'. The completeness closure's roots are every executable file in the declared ship set (D3.4), so there is no protected-set count to reconcile. ESC-1 options B and B2 would have been a fixed glob or a fixed file list, not a closure. ESC-1 was answered A (§11.5), so S2 adds neither. |

The S2 TD cites these rows, and #2590 closes when S2a's catalogue contains them.

### 11.8 Carried to the S2a and S2b TDs (security round 2 residuals)

Security review round 2 approved this ADR with five residuals (items 1 to 5). Round 9 (ruling B) added items 6 and 7. They replace round 8's items 6 and 7, which moved to #2635. Round 10 (ruling B) added item 8. Round 11 (ruling B) added item 9. Each one is a **binding requirement on the named TD**. The TD critique round checks each item, and the item is not met until the TD addresses it with a test.

1. **S2a, D4.8 ban coverage.** The ban must cover references to the banned primitives as well as calls: aliases (`f = importlib.import_module`), `getattr(builtins, "exec")`, and `from importlib import …` or `import runpy` outside the sanctioned loader. Importing `importlib`, `runpy` or `builtins` anywhere in check code outside the loader is itself banned.
2. **S2a, loader content source.** The loader checks the git mode at the anchor revision but would load working-tree content. It must either read the file's content from the anchor revision (`git show <anchor>:<path>`), or refuse unless that path is clean (no difference from the anchor). The TD picks which. The same rule applies to D4.8 exemption 3: the `bootstrap/hos_install.sh --local` call either uses the anchor's content or refuses unless that script is clean. The scratch install runs in D4.7's allowlisted environment, with no network access and no `gh` or GitHub credentials. This does not cover code the installer executes from `HOS_SOURCE`; see §11.8 item 8 (#2636).
3. **S2a then S2b, branch-protection ordering.** First, S2a merges with the new CI job. Then a human runs `scripts/framework/setup_branch_protection.sh`. S2b and S2c stay blocked until the new context is confirmed as a required check on `main`, and the S2b PR body records that confirmation. This extends M4's S2a condition. The context cannot be required before the job exists on `main`.
4. **S2b, REQ-1.8 (f) hardening.**
   - The entry check must reject a path with a symlink in **any** component, not only the last. Alternatively, it requires the entry's `realpath` to stay inside the source root.
   - It must validate the **exact string** used in the source and target joins. Today `hos_install.sh:1924` re-interprets each entry through `echo … | xargs`, which strips quotes and backslashes, so the string that was validated could differ from the one used. S2b drops that re-interpretation or validates its output.
5. **S2b, D3.5 (e) provenance.** The unchecksummed GitHub-archive fallback (`hos_install.sh:340`, "falling back to unverified GitHub archive") is **not** verified provenance under D3.5 (e). The completeness check may run on such a source, but it does not make the source verified. The TD keeps that source's existing unverified status visible, and it must not present a completeness pass as provenance.
6. **S2b, blocked by #2635 (round 9, ruling B).** S2 must not widen the write-path gap before it is fixed. When the S2b slice issue is filed, the worker gives it a `blocked_by` edge to #2635 through `bootstrap/edit_issue_edges.sh`. The reason is that S2b ships the larger file set through the same unsafe write paths (`cp_framework_file`, `hos_install.sh:619-630`). The overseer must not merge S2b while that edge is open. Removing the edge before #2635 is closed needs a human instruction.
7. **S2b, the acceptance check (round 8 security mediums on F1).** The overseer's check of the ESC-1 acceptance link (§11.5, "#2593 stays open until that acceptance exists") must meet three conditions. The TD tests each one.
   - **Content, not only author.** The check verifies that the linked comment or review names ESC-1 option A and accepts the D5.3 residual. A matching author with other content fails.
   - **No edited or stale acceptance.** The check refuses a comment that was edited after it was posted (for example `updated_at` differs from `created_at`), or it pins the accepted text by a hash or SHA anchor. It also fails if D5.3's residual paragraph has changed since the acceptance. The TD picks the mechanism.
   - **Positive identity.** The author must be the login `ScottThurlow`, with `user.type` `User` and the expected numeric user id. "Not a `BOT_ACCOUNTS` identity" alone is not enough.
8. **S2a, blocked by #2636 (round 10, ruling B).** The final Codex second review raised two findings on the check itself. They are not fixed in this ADR. #2636 tracks both, and the S2a TD binds them.
   - **N1 (HIGH, CWE-829): installer dependencies are unprotected.** D4.8 exemption 3 runs `bootstrap/hos_install.sh --local`, which is protected. The installer then executes `scripts/oversight/validators/regions.py` from `HOS_SOURCE` (`hos_install.sh:1366`, called at `:1455`, `:1526` and `:1597`), and that file is not in `protected_surfaces.txt`. A PR that edits only `regions.py` runs its own code inside the check, and could turn a failing check green. Item 2's anchor rule does not help, because the anchor is the PR's own tree. The S2a TD picks the trust boundary from two options. Option 1 protects every file the installer executes, directly or transitively. That widens the protected-surface scope of ESC-1 = A, so it needs a fresh human ruling first. Option 2 runs the installer and its dependencies from the base branch's tree, not the PR's. Its cost is less coverage of installer changes. Test: a mutation control where a PR-tree `regions.py` stub creates the missing files must not turn a failing authoritative tier green.
   - **N2 (MEDIUM, CWE-1287): a pinned count misses a swap.** D3.3 pins only a `withheld:` glob's match count. A one-for-one swap keeps the count, so a new file is withheld silently. The S2a TD pins the sorted match set instead. Test: a fixture where a one-for-one swap fails.
   - **The edge.** When the S2a slice issue is filed, the worker gives it a `blocked_by` edge to #2636 through `bootstrap/edit_issue_edges.sh`. The overseer must not merge S2a while that edge is open. Removing the edge before #2636 is closed needs a human instruction.
9. **S2a, S2b and S2c, blocked by #2637 (round 11, ruling B).** The final Codex second review found five gaps in this section's slice gates. They are not fixed in this ADR. Items 6, 7 and 8 stand as written; #2636 and #2637 extend them.
   - **R1 (HIGH, CWE-829), to #2636.** It extends item 8's N1. Option 2 must name a protected or pinned execution set, because the base tree alone has no human-reviewed provenance.
   - **R2 (HIGH, CWE-345), to #2637.** Item 7's hash-pin alternative must also prove that ScottThurlow wrote the pinned revision.
   - **R3 (HIGH, CWE-862), to #2637.** Item 7's acceptance check (content, identity, freshness) must run for every shipping slice, not only S2b. That includes S2c and any split that ships files.
   - **R4 (HIGH, CWE-841), to #2637.** A closed `blocked_by` edge to #2635 or #2636 does not prove the fix and its regression tests are on `main`. The gate must check that evidence.
   - **R5 (MEDIUM, CWE-754), to #2637.** D3.4's ship rule covers only targets that exist as a file. A deleted helper with its list entry still present must fail, not leave a dangling edge.
   - **The edge.** When each is filed, S2a, S2b, S2c and any split of them that ships files each get a `blocked_by` edge to #2637 through `bootstrap/edit_issue_edges.sh`. The overseer must not merge any of them while that edge is open. Removing the edge before #2637 is closed needs a human instruction. The slice TDs design these gates, each with a test.
