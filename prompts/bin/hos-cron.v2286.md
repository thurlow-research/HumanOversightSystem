# Prompt Artifact — bin/hos-cron (#2286 slice 2: worker reap-orphans cron wiring)

| Field | Value |
|---|---|
| **Generated file** | `bin/hos-cron` (shared `_branch_reap_orphans` function, worker + overseer call sites, `cmd=reap-landed` field), `tests/automation/test_hos_cron.py` (O1, W1-W16), `docs/CRON-SETUP.md` |
| **Description** | Wire `readopt.py reap-orphans` (local + remote, `--max-deletions 25`, 6 h stamp, 300 s bound, default `on`) into the worker cron cycle by extracting the overseer #2287 block into a shared role-parameterized function (#2286 slice 2, child of #2285) |
| **Date** | 2026-12-01 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surface `bin/hos-cron`; enables unattended remote branch deletion) |
| **Human review status** | Pending — human ruling "A" on #2286 (2026-11-30) authorized the cron wiring with a 25-deletion bound; protected-surface approval at merge |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Implement §11 ("Slice 2: cron wiring", including the architect's binding edits B1-B6 in
§11.6) of docs/v0.7.0/TECHNICAL-DESIGN-2286-reap-orphans.md on the current branch. Do NOT
switch branches, stash, checkout, reset or rebase.

Scope: bin/hos-cron (extract the overseer #2287 reap-orphans block into one shared
_branch_reap_orphans function with a fixed substitution list; add the worker call site after
reap-landed: mode env HOS_WORKER_BRANCH_REAP -> <project>_worker_branch_reap -> default on,
6 h stamp, 300 s bound, reap-orphans local+remote --max-deletions 25; worker-only
remote_skipped=1 WARN + audit (B1); variable scoping per B2; cmd=reap-landed field on the
reap-landed aborted event), tests/automation/test_hos_cron.py (O1 full-line overseer test
committed and passing BEFORE the move, then W1-W16), docs/CRON-SETUP.md. Do not edit
.claude/agents/** (the top-level session authors worker.md). Tests clean up their own temp.
Commit with "Part of #2286".
```

Reference: TD-2286 §11 (decisions S2-1..S2-9, files table, test table) and §11.6 architect
binding edits B1-B6; precedent TD-2287 §6 and the existing overseer block.
