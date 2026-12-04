# Prompt Artifact — scripts/framework/cut_release.sh (#2137 S1 install/upgrade smoke release gate)

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/cut_release.sh` (new blocking step 2b), `tests/framework/test_release_install_smoke.py` (new), plus the README/doc sentence named in the TD |
| **Description** | Deterministic, offline consumer install/upgrade smoke test (fresh `--local` install, real v0.6.0 → current upgrade, first-cycle temp-root step, negative dirty-role-dir case) run as a blocking release-gate step before tagging (#2137 S1) |
| **Date** | 2026-12-04 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surface `scripts/framework/cut_release.sh`) |
| **Human review status** | Pending |

---

## Spec

`docs/v0.7.0/TD-2137-S1-install-upgrade-smoke.md` (technical-design draft `880ff1e45`, architect-approved with changes `c9dcccb19`). Binding human rulings: the two 2026-12-04 human-proxy comments on #2137 (edge to #2100 removed; do not hold v0.7.0 for #2100 S4a). Probe evidence: #2137 comment 7410628213.

## Prompt

The worker (top-level session) dispatched the `coder` subagent with the brief below.

```
Implement docs/v0.7.0/TD-2137-S1-install-upgrade-smoke.md exactly (architect-approved at
c9dcccb19; the architect's §0.1 decisions on Q-1..Q-3 and the (a)-(e) changes are binding).
Branch: worker-2137-install-upgrade-smoke-261204113501-2415860 (checked out). Do NOT switch
branches, stash, checkout, reset or rebase. Touch only the files the TD lists.

Key points (the TD is authoritative where this summary is shorter):
- New tests/framework/test_release_install_smoke.py: fresh --local install, real
  `git archive v0.6.0` → current upgrade with PROJECT-region preservation, first-cycle
  temp-root block copied from the installed bin/hos-cron between its section anchors, the
  negative dirty-role-dir case at the resolver/launcher layer, strict xfail (raises=AssertionError)
  for the three #2100 S4a-dependent asserts, the S4a tripwire, static asserts on the
  cut_release.sh step. Isolated HOME + HOS_TMP_REGISTRY_FILE for every child; every fixture
  tree deleted after use (tests/conftest.py zero-leak + 50 MiB budget).
- scripts/framework/cut_release.sh: new blocking step 2b before "3. Validation gate";
  non-zero → exit 1; --dry-run prints only; not gated by --skip-validation or any other flag;
  PYTEST_ADDOPTS and PYTEST_PLUGINS cleared.
- No change to bin/hos-cron or bootstrap/.

Then run: bash scripts/framework/run_tests_inner_loop.sh, and the new module including slow
tests: scripts/oversight/.venv/bin/python -m pytest tests/framework/test_release_install_smoke.py -m "slow or not slow".
Also bash scripts/oversight/run_gates.sh on the changed files. Commit with ONE contiguous
trailer block after a blank line, no closing keywords:
Prompt-Artifact: prompts/scripts/framework/cut_release.v2137.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Self-flag per AGENTS.md (RISK/CONFIDENCE/BLAST RADIUS) in the report.
```
