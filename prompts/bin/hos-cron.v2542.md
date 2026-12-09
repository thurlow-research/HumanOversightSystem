# Prompt Artifact — bin/hos-cron (#2542 slice S1: osr-not-installed, no silent skip)

| Field | Value |
|---|---|
| **Generated file** | `bin/hos-cron` (`_audit` fallback writer, three-file OSR runner check, `osr-not-installed` state file + WARN + audit event, `reason=not-installed` block line, reap-not-installed WARN + event), `bootstrap/overseer-cron-prompt.md`, `scripts/automation/lib/cycle_log.py` (docstring), `docs/CRON-SETUP.md`, `tests/automation/test_hos_cron_osr_not_installed.py`, `tests/automation/test_hos_cron.py`, `tests/automation/test_hos_cron_isolated_python.py`; `.claude/agents/overseer.md` authored by the top-level worker session |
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
Follow-up filed per AD-2b: #2586 (cycle_log hard-coded role).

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

