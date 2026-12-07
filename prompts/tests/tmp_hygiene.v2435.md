# Prompt Artifact — tests/tmp_hygiene.py (#2435)

| Field | Value |
|---|---|
| **Generated file** | `tests/tmp_hygiene.py` (+ `tests/framework/test_tmp_hygiene_plugin.py`, `CLAUDE.md`, `docs/SANDBOX-POLICY.md`) |
| **Description** | #2435: raise the pytest tmp-hygiene session budget from 50 MiB to 64 MiB as temporary insurance until #2436 lands |
| **Date** | 2026-12-07 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM. The real change is a one-constant edit. MEDIUM comes from whole-file validator scoring and the classifier floor for test-code files. |
| **Human review status** | ⬜ Pending |

---

## Prompt

The prompt the worker sent to the `coder` subagent. It is verbatim except that the boilerplate is summarized: branch name, no-push/no-stash rules, the commit-message trailer block and the self-flag request.

```
Implement issue #2435 (bug fix). Maintainer ruling (2026-11-21): raise the pytest
tmp-hygiene session budget from 50 MiB to 64 MiB as temporary insurance until #2436
(six-fixture cleanup, v0.7.2) restores 50 MiB. Change NOTHING else in the plugin
(leak check etc. untouched).

Exact edits:
1. tests/tmp_hygiene.py line 38: BUDGET_BYTES = 50 * 1024 * 1024 -> 64 * 1024 * 1024,
   with a short comment above it: temporary insurance per #2435; #2436 restores 50 MiB.
2. tests/framework/test_tmp_hygiene_plugin.py: update the tests that pin the 50 MiB value:
   - line ~227 assert f"budget_bytes={50 * 1024 * 1024}" in out -> 64.
   - the test_T3_resolve_budget parametrize rows: rows like ("50", True) / ("51", False)
     encode the ceiling. Make the boundary rows reflect the new 64 ceiling (e.g. ("64", True),
     ("65", False)), keeping a valid sub-ceiling value like 50 if useful. Read the whole
     parametrize list and the 2 MiB blob test to judge whether any other value depends on
     the ceiling.
   - grep the file for any other literal 50 tied to the budget.
3. Doc currency: replace "50 MiB budget per session" with "64 MiB budget per session" in
   CLAUDE.md (line ~376), adding short wording that #2435 raised it temporarily and #2436
   restores it. Update docs/SANDBOX-POLICY.md line ~219 the same way. Do NOT edit
   docs/v0.7.0/TECHNICAL-DESIGN-* files (historical design records).
4. grep the repo (excluding docs/v0.7.0/, audit/, prompts/) for other places stating the
   50 MiB hygiene budget as current fact and report them; update only ones that state the
   current budget value.
Then run the plugin test file and make it pass. One commit.
```

## Outcome

The coder made exactly edits 1–3, in commit `4d1f1d367`. Edit 4 found no other place that states the budget as current fact.
