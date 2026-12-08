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
