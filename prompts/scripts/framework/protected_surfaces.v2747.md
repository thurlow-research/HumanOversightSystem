# Prompt Artifact — #2747 interim step: protect the gate code and stop the validators' startup hook

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/protected_surfaces.txt`, `.github/CODEOWNERS` (regenerated), `docs/AGENT-IDENTITY.md`, `.github/workflows/oversight-validators.yml`, `scripts/oversight/run_validators.sh`, `tests/framework/test_require_human_approval.py`, `tests/oversight/test_oversight_validators_workflow.py`, `tests/oversight/test_run_validators_diff_filelist.py` |
| **Description** | #2747 items 1 and 2: seven files that decide a PR's own gate results now need a human code owner's approval. A `sitecustomize.py` in the validators folder no longer runs before the validators. The full fix (gates run from the base commit) is still open on #2747. |
| **Date** | 2026-12-27 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected surfaces, CI gate behaviour) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2747, interim step only (items 1 and 2 of its table, plus the startup hook in the
validators folder). Ruling: human-proxy comment on #2734, 2026-12-26 08:08Z ("add the files
in items 1 and 2 to protected_surfaces.txt, and cover the startup file in the validators
folder"). Branch worker-2747-protect-gate-code-interim-261227050501-2211460 is checked out.
Do not switch branches, stash, commit, or touch any other file. The worker commits.

1. scripts/framework/protected_surfaces.txt: add one commented block with exactly these
   seven exact paths (no globs):
     scripts/oversight/suspension_manager.py
     scripts/oversight/lib/audit_log.py
     scripts/oversight/ensure_venv.sh
     scripts/oversight/requirements.txt
     scripts/oversight/run_gates.sh
     scripts/oversight/lib/changeset.sh
     scripts/oversight/lib/resolve_node_tool.sh
   The comment says what they decide (whether a gate is suspended, which tools run, which
   files are checked) and cites #2747. Do NOT add step_range.sh, detect_stack.sh,
   changeset_logic.py or validators/**: those were not authorised (#2716, #1935).
2. Regenerate CODEOWNERS: bash scripts/framework/gen_codeowners.sh @ScottThurlow
   Then bash scripts/framework/regen_all.sh --check must pass.
3. docs/AGENT-IDENTITY.md section 9.0: the path block is a copy of the list. Add the seven
   paths. It also lacks the six second-review chain paths from #2631 S3a-0; add those too.
   Change nothing else in that file.
4. .github/workflows/oversight-validators.yml: delete the five
   `export PYTHONPATH="$VALIDATORS_DIR..."` lines. Each validator is started as
   `python <dir>/x.py`, so Python already puts that folder first on sys.path, but only after
   `site` has run. With the export, a sitecustomize.py or usercustomize.py planted in the
   folder ran before every validator. Correct the header comment near line 76 that says
   PYTHONPATH must be set, and say briefly why it must not be.
5. scripts/oversight/run_validators.sh, _validator_unit: same fix. Drop the PYTHONPATH prefix
   and correct the comment above it. Keep with_timeout and everything else as it is.
6. Tests:
   - tests/framework/test_require_human_approval.py: the seven paths in
     test_protected_exact_files_match. Add near misses that must not match, for example
     scripts/oversight/requirements.txt.bak and scripts/oversight/lib/changeset_x.sh.
   - tests/oversight/test_oversight_validators_workflow.py: for every job in _STUBS, plant
     sitecustomize.py and usercustomize.py beside the stub validators. Each writes a marker
     file. Assert that rc is 0, that the validators ran, and that no marker exists. Make sure
     the test fails with the export put back; report that you checked. The test interpreter
     may be a venv, where usercustomize is not loaded, so do not claim more than you saw.
   - the same check for run_validators.sh, in tests/oversight/test_run_validators_diff_filelist.py,
     using its existing helpers. Prove it fails on the old line too.
   - Do not reformat lines you do not change.

Do not add a refusal step, a -I bootstrap, or any other mechanism. Smallest change only.

Run (independent runs may go in parallel; give each its own TMPDIR and HOS_TMP_DIR):
  scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider
    tests/framework/test_require_human_approval.py tests/framework/test_codeowners_current.py
    tests/framework/test_regen_all.py tests/automation/test_dimension_registry_data.py
    tests/oversight/test_oversight_validators_workflow.py tests/oversight/test_oversight_gates_workflow.py
    tests/oversight/test_run_validators_*.py tests/oversight/test_validators_integration.py
    tests/oversight/test_security_scan_exemptions.py tests/oversight/test_mcp_policy.py
Also grep tests/ for anything that asserts one of the seven paths is unprotected.

Report: files changed, test results, the two mutation checks, and the self-flag
(RISK/CONFIDENCE/BLAST RADIUS) per AGENTS.md.
```
