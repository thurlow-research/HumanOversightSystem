# ADR-2542: Consumer install completeness

**Status:** Accepted for S1 (AD-1, AD-2, AD-6 S1 scope). AD-3 to AD-5 were withdrawn to the S2 design chain #2593 per human ruling C (2026-12-08, §4, §10). ESC-1 moves with them. ARCH-ESC-2 stays a notice and does not block anything.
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
| 8-9 | `docs/v0.7.0/TD-2542-S1.md`, this ADR | Design records. |

**Out of S1:** any `framework_consumer_files.txt` change, `pr_review.sh`/G1c, ESC-1, and all of REQ-1, 2, 4, 5 and 6 except the CRON-SETUP sentence that S1's own behaviour change makes false.

## 9. Rulings on TD-2542-S1 (2026-12-08): refines AD-2

The S1 TD record is `docs/v0.7.0/TD-2542-S1-osr-not-installed.md`, not `TD-2542-S1.md`.

- **AD-2a: held PRs (TD-ESC-1). Approved.** A PR in `_HOS_HELD_PRS` renders `verdict=skipped-held reason=not-installed`. This is the mapping `osr_phase.py render` already applies (`:701`), and the meaning `overseer.md:418` already gives `skipped-held` (post nothing, change no label). It stops a HUMAN_REQUIRED re-post every cycle. The reason field still says `not-installed`, so the marker is not lost. If a human removes the label without completing the install, the next cycle routes the PR again. That is correct.
- **AD-2b: tier source for the LOW branch.** The source is the runner's `compute_tier` inputs, `max(classifier tier_floor, AI-Risk trailers over merge-base..head, raise)`. The overseer must evaluate them **from the main checkout** (`tools_root`), never from the PR head. Otherwise a PR could edit `change_classifier.py` and declare itself LOW. Any raise file present means MEDIUM or above. Any error or absent input also means MEDIUM or above.
- **AD-2c: refused approval falls through.** On the LOW branch, if `pr_review.sh` is absent, fails, or refuses the approval (G1c or any other gate), that head is handled as MEDIUM or above for the cycle, with no retry. Without this rule the LOW branch could loop silently. That loop is the same failure REQ-3 exists to remove.
- **TD-ESC-2. Approved.** Record parity with `cycle_log`'s hard-coded `role: "worker"` is correct for S1, and the new events pass `role=$ROLE` explicitly. Condition: the worker files a follow-up issue to fix `cycle_log`'s role field (and the fallback with it) before the S1 PR opens, and links it from the PR.
- **TD-ESC-3. Approved.** A consumer worker without `readopt.py` has lost real function (`reap-landed`), so a WARN on every non-idle cycle is accurate, not noise. It ends when S2 ships `readopt.py`, and A2 means no release ships that gap. Treating `HOS_BRANCH_COUNTS=0` as branch-counts' `off` is correct.

## 10. Amendments

- **2026-12-08 (round 9, human ruling C on #2542): AD-3 to AD-5 withdrawn to the S2 design chain #2593.**
  - **Split.** After round 8, the architect's round cap, further second review still found open defects in AD-3 to AD-5. The worker escalated, and the human ruled C: land REQUIREMENTS, this ADR's AD-1 and AD-2, and TD-2542-S1 (with delta 5) now, and move AD-3 to AD-6's S2 design, ESC-1 included, into its own chain with #2590. This ADR now accepts AD-1, AD-2, AD-6's S1 scope and the §9 rulings. §4 records the withdrawal, and §5 and §6 are retired. This round is the ruling's implementation, not a sixth design round. Nothing in AD-1, AD-2, §7 or §9 changed.
  - **History.** Rounds 1 to 8 (the AD-4 extractor fixes, the declared ship set, the default-deny scan and its invariant, the ESC-1 options and the closure-check protection) amended only AD-3 to AD-5. Their full text, and the amendment bullets that recorded them, are in commit `d7249ccff`. None of those bullets amended AD-1, AD-2 or the TD-2542-S1 deltas, so none is kept here.
  - **Open findings.** The three second-review findings left open against `d7249ccff` were carried to #2593 **unresolved**, not rejected. The two code-reviewer SHOULD_FIX items went with them.
  - **Startup-gap / affected sign-offs.** TD-2542-S1 (including delta 5) and the local S1 code on `worker-2542-install-completeness-261208080501-1512213` never used AD-3 to AD-5. So their sign-offs stand, subject to the delta 3 to 5 re-review that TD-2542-S1 already records. The earlier architecture approvals of §4 to §6 (rounds 3 to 8) lapse with the withdrawn text. Nothing has been built against it. ESC-1 was never answered, so no human decision is superseded.
- **2026-12-09 (#2601 bounce, overseer finding `ad86f71eb6d0-F1`; ops-reviewer SHOULD_FIX on #2601): AD-1 layer 3 WARN wording only.** The text changed from "N actionable PR(s) will be routed to a human" to "N actionable PR(s) have no second review this cycle". The old text promised routing the launcher never performs: `bin/hos-cron` applies no label at this point, the overseer applies `needs-human` only to MEDIUM-or-above PRs under AD-2, LOW PRs may proceed under AD-2b/AD-2c, and held PRs are already held (AD-2a). The decision is unchanged: layer 3 is still a WARN on stderr that replaces the informational line. TD-2542-S1 delta 8 carries the same text. No other decision changed.
