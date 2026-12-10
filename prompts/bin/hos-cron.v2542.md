# Prompt Artifact — bin/hos-cron (#2542 slice S1: osr-not-installed, no silent skip)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/pr_review_cli.py` + `bootstrap/pr_review.sh` header + `tests/automation/test_pr_review_wrapper.py` + `tests/automation/test_pr_review_resolution.py` (delta 10); `bin/hos-cron` (`_audit` fallback writer, three-file OSR runner check, `osr-not-installed` state file + WARN + audit event, `reason=not-installed` block line, reap-not-installed WARN + event), `bootstrap/overseer-cron-prompt.md`, `scripts/automation/lib/cycle_log.py` (docstring), `docs/CRON-SETUP.md`, `tests/automation/test_hos_cron_osr_not_installed.py`, `tests/automation/test_hos_cron.py`, `tests/automation/test_hos_cron_isolated_python.py`; `.claude/agents/overseer.md` authored by the top-level worker session |
| **Description** | Consumer installs lacking the overseer second-review runner no longer skip the phase silently: durable record (fallback audit writer + state file + WARN), per-PR `reason=not-installed` block, overseer routes MEDIUM+/unknown tier to a human (#2542 S1, REQ-3) |
| **Date** | 2026-12-08 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surfaces `bin/**`, `bootstrap/**`, `.claude/agents/**`; changes overseer merge governance) |
| **Human review status** | Pending — protected-surface CODEOWNERS approval at merge; ADR-2542 AD-2 LOW-tier path needs human approval |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Implement docs/v0.7.0/TD-2542-S1-osr-not-installed.md (slice S1 of #2542, as approved
by the architect with AD-2a..AD-2c in docs/v0.7.0/ADR-2542-consumer-install-completeness.md
§9) on the current branch. Do NOT switch branches, stash, checkout, reset or rebase.

Scope: bin/hos-cron, bootstrap/overseer-cron-prompt.md, scripts/automation/lib/cycle_log.py
(docstring only), docs/CRON-SETUP.md, tests/automation/test_hos_cron_osr_not_installed.py
(new: NI-01..NI-12, AF-01..AF-06, RP-01..RP-05), tests/automation/test_hos_cron.py and
tests/automation/test_hos_cron_isolated_python.py (only the updates the TD lists). Do not
edit .claude/agents/** — the top-level session authors overseer.md §4.1 itself; NI-10's
overseer.md assertions may fail until it does. Tests clean up their own temp under
$TMPDIR. Commit with "Part of #2542" and the trailer block:
  Prompt-Artifact: prompts/bin/hos-cron.v2542.md
  AI-Model: claude-opus-5-5
  AI-Risk: HIGH
  Supervised-by: ScottThurlow
```

Reference: REQUIREMENTS-2542 REQ-3; ADR-2542 AD-1, AD-2, §9 (AD-2a..2c); TD-2542-S1 §3-§8, §10.
Follow-up filed per TD-ESC-2: #2586 (cycle_log hard-coded role).

## Re-adoption (#2601, 2026-12-09)

Brought the S1 code (built at 21b4a1b35) into line with TD-2542-S1 post-approval deltas 3-7.
Did not edit `.claude/agents/**` (the worker session authored overseer.md step 4a).

- bin/hos-cron: `_audit` fallback builder rejects `event` in both forms and runs `cd && ...`
  (deltas 2-3, already present); the state-record `count` regex is `^(0|[1-9][0-9]{0,8})$` and
  first_seen/count are kept only as a pair (3, 3a); the atomic write fails first on a directory at
  the record path, removes the temp name before writing, removes it again on failure, and the WARN
  ends "; left unchanged"; `date` failure falls back to `unknown` (6). The removal of a cleared
  record only WARNs on failure (6).
- bootstrap/overseer-cron-prompt.md: Step 1 carries §4.2 Edit 1 and Edit 2 verbatim, copied from
  the TD (including the delta-4 skipped-held ordering, delta-5 head/raise text, delta-6
  default-branch and quote rules, delta-7 API sources).
- Carried review items: a `cycle-osr-not-installed-cleared` event when the record is removed (a
  recovery signal); a one-time WARN when the fallback audit writer is used instead of cycle_log
  (a record field would break byte parity with cycle_log, TD AF-03); each fallback pipeline stage
  runs under timeout/gtimeout (30s) when present, a timeout counting as writer failure;
  `cycle-branch-reap-not-installed` carries `project` and `cycle_id`; `site` stays singular because
  the TD fixes the name, and its comma-list value is documented in cycle_log.py and hos-cron;
  CRON-SETUP troubleshooting rows for the reap and audit WARNs, plus the fallback WARN.
- After overseer bounce ad86f71eb6d0-F1, TD delta 8 changed the not-installed WARN to end "have no
  second review this cycle" (the launcher routes nothing); the code, test and CRON-SETUP row follow it.
- Tests: NI-07 pair rule (08/09/007/unknown), NI-10/10b static and captured-stdin needles with
  absence checks and ordering, NI-11 `head=-`, NI-13/14/15, AF-03 both rejection forms against both
  writers, AF-07/08 timeout, and the cleared-event, fallback-signal and reap-field assertions.


---

## Delta 10 (2026-12-09, overseer bounce 25bf3453f64e-F1, #2601)

The overseer's codex second review of PR #2606 found that the not-installed LOW proof was not bound to the head the verdict is posted on (CWE-367). technical-design wrote TD-2542-S1 post-approval delta 10 (§4.4), and the architect approved it with ADR-2542 AD-2d, widening the mandatory binding to every `--event approve` as well as `--expected-action APPROVE`. The worker (top-level session) applied the §4.1/§4.2 governance text to `.claude/agents/overseer.md` and `bootstrap/overseer-cron-prompt.md` itself, then dispatched:

```
coder: Implement exactly TD §4.4 items 1-7 — scripts/automation/pr_review_cli.py:
`--expected-head` argparse validator (re.fullmatch [0-9a-f]{40}, exit 2); D-0b pre-network
check (exit 2 when --event approve or --expected-action APPROVE lacks --expected-head); H-0
check right after _resolve_preamble/_verdict_payload_base, before D-1 and every other
gate/skip/write, exit 3 refusal_reason expected_head_mismatch with commit_id and
expected_head in the payload; no second head read; read args.expected_head directly;
module docstring sentence. bootstrap/pr_review.sh: header comment only. Fix existing tests
(test_pr_review_wrapper.py helper + APPROVE argv, test_pr_review_resolution.py
_make_submit_args, the NI mg_tier needle) without adding files (15-file cap).

unit-test: Write EH-01..EH-08 (TD §8.3) and NI-10c (§8.1); mutate D-0b, H-0 and the
validator and confirm each mutant is killed; revert all mutants.
```

Residual R1 (CLI-side LOW-tier recomputation, "G1d") is filed as #2607. The architect's merge-`sha` follow-up was filed as #2608; its merge-`sha` part was later folded in as delta 10c (below).

### Deltas 10b-10e (2026-12-09, same cycle)

Each was specified by technical-design in TD-2542-S1, approved by the architect (ADR-2542 §10 2026-12-09 amendment), applied to `.claude/agents/overseer.md` / `bootstrap/overseer-cron-prompt.md` by the worker (top-level session), and pinned by unit-test (NI-10c/NI-10d needles, each proven by revert):

- **10b** (code-reviewer SHOULD_FIX): the step 6 AUTO_MERGE bullet and "Ordering within step 6, and halt-on-failure" name `expected_head_mismatch` beside G1c as exceptions to "exit 3 = halt".
- **10c** (codex second review, CWE-367): both AUTO_MERGE merge sites send `{"merge_method":"squash","sha":"<head_sha>"}` with the `--expected-head` value; a 409 means re-evaluate next cycle. This resolves the merge-`sha` part of #2608.
- **10d** (agy second review, three findings): a step 6 not-installed fallback routes a failed LOW not-installed approval to the MEDIUM-or-above bullet instead of the G1c/halt/never-re-post rules; the not-installed MEDIUM-or-above and `hold` verdicts (Expected action `OTHER`) omit `--expected-head` (residual R3); step 6b batch merge uses the 10c binding.
- **10e** (agy second review + security NIT, final batch): the fallback covers any failing `bootstrap/pr_review.sh` call (`request-reviewer` too); the LOW bullet and cron Step 1 except the fallback verdict from the binding; the fallback's override is scoped to failure handling. Test fixes: valid 40-hex heads in direct `_cmd_submit_verdict` calls, harness default no longer overrides an explicit head choice, bounds-checked flag reader, and EH-01 non-approving mismatch cases.

Deferred with architect acceptance: codex's base-retarget finding (CWE-367; approval and merge bind the head but not the base ref/tip; pre-existing for every merge decision) as #2609.

## Code PR after the ruling C split (#2601, 2026-12-10)

ScottThurlow ruled C on #2601 ("split into docs PR and code PR"). Docs PR #2610 landed ADR-2542 AD-2d and TD-2542-S1 deltas 7-10e verbatim from `ef547197c`. On #2610 thread 1 the human then ruled A: base-ref/base-tip binding stays deferred to #2609, and S1 binds to the head only.

This code PR re-adopts `ef547197c` (`create_branch.sh --from`) and merges `origin/main` (`76b818b11`) in cleanly. The code is unchanged from that reviewed head. The ADR and TD appear in this PR only for the architect's binding corrections from #2610 thread 3. Those corrections were authored by the architect (ADR) and technical-design (TD) on the worker's brief: "apply the binding items (a)-(d) minimally; change nothing else".
- (a) ADR §8 now lists `test_hos_cron_isolated_python.py` (row 7a) and this artifact (row 14). Rows 8-9 name `TD-2542-S1-osr-not-installed.md` and record that they landed in #2610.
- (b) The stale TD §9 "code PR also carries" sentence now describes the split.
- (c) The "only" wording for `test_pr_review_resolution.py` in ADR row 12 and TD §9 file 15 now matches the delta 10e test edits.
- (d) The G1d follow-up is cited as #2607 in ADR §10 and TD residual R1 / ruling (b).

The range (9 adopted commits, the merge and the corrections) was squashed tree-identically to one commit to meet the 10-commit PR limit and to give the merge commit trailers. The full review chain re-runs on the squashed head.

After the squash, unit-test (full verification round, 46 mutants) found one surviving mutant: H-0 moved after D-1. It added `test_eh_09_h0_precedes_every_disposition_and_approval_gate_after_it` (helper `_eh_gate_args`, cases d1/d2/d3/g0/g1) to `tests/automation/test_pr_review_wrapper.py`. That test is the only non-provenance change beyond `ef547197c` plus the corrections. It is test-only, matches TD-2542-S1 §4.4 item 3 ("before D-1 and every other gate"), and was folded into the single commit.

## Split 3: the not-installed fallback (#2601, 2026-12-10)

The overseer bounced code PR #2613 (head `f7c38fded`) because its 197 KB diff was over the 180 KB second-review ceiling. Under ScottThurlow's standing #2119 ruling (split, never chunk), it was split three ways. Split 1 (docs) merged as #2617. Split 2 (delta 10: `pr_review_cli.py`, the `pr_review.sh` header, the two `test_pr_review_*` files and the AD-2d call sites in `overseer.md`) merged as #2620.

Split 3 is everything else from `f7c38fded`, with no changes: `bin/hos-cron`, `cycle_log.py`, `overseer-cron-prompt.md`, `docs/CRON-SETUP.md`, the three `test_hos_cron*` files, this artifact, and the `overseer.md` AD-2/2a-2c text. Split 3 was cut from `origin/main` at `68a0aace8`. Each file was checked out from `f7c38fded`, since main had not touched any of them after their merge base. For `overseer.md`, a three-way merge (base `76b818b11`, ours = main, theirs = `f7c38fded`) produced three conflicts. Every one was a `reason=not-installed` addition that split 2 had left out, and resolving all three to theirs gives a file byte-identical to `f7c38fded`'s. No code was written this cycle. The delta-10 rows in this artifact's header describe code that is already on main. The full HIGH review chain re-runs on this branch.
