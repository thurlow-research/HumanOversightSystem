# Prompt Artifact — #2631 S3a-0: protect the second-review chain (protected_surfaces.txt + CODEOWNERS + two ratchet tests)

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/protected_surfaces.txt`, `.github/CODEOWNERS` (regenerated), `tests/automation/test_dimension_registry_data.py`, `tests/framework/test_require_human_approval.py` |
| **Description** | #2631 slice S3a-0 per `docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md` §3.1 rows 13-14 and the Contingency paragraph ("Re-sliced (applied)"): ScottThurlow's S3-8 item 4 ruling (A) plus SR-B-H2 — protect `scripts/oversight/lib/vendor_invoke.sh`, `scripts/run_second_review.sh`, `scripts/automation/lib/overseer_second_review.py`, `scripts/automation/pr_review_cli.py`, `scripts/oversight/run_with_retry.sh`, `scripts/oversight/lib/audit_log.sh`; regenerate CODEOWNERS; update the two ratchet tests the protection trips (t5_63 exemption deleted per its own TD-D42 instruction; `run_second_review.sh` removed from the near-miss list). |
| **Date** | 2026-12-21 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (ADR S3-7; protected surfaces — `scripts/framework/**`, `.github/CODEOWNERS`) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2631 slice S3a-0 (protection precursor). Branch
worker-2631-s3a0-protect-chain-261221033502-3268913 is checked out, cut from origin/main
5e1830523. Do not switch branches, stash, or check out other refs. Commit nothing — the
worker commits.

SPEC (binding): docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md §3.1 rows 13-14 and
the "Contingency" / "Re-sliced (applied)" paragraph (S3a-0 = exactly 4 files).

1. Apply the saved precursor patch verbatim:
   git apply .claudetmp/2631-s3a/protection-precursor.patch
   (adds the six chain paths with a rationale comment to
   scripts/framework/protected_surfaces.txt, and the matching CODEOWNERS lines).
2. Regenerate generated artifacts with `bash scripts/framework/regen_all.sh`, then
   `bash scripts/framework/regen_all.sh --check` must pass. CODEOWNERS must equal the
   generator's output (if it differs from the patch's hand lines, the generator wins).
   If regen_all changes any file other than .github/CODEOWNERS, stop and report it.
3. tests/automation/test_dimension_registry_data.py,
   test_t5_63_gate_tools_are_protected_and_only_run_second_review_is_not: the ratchet
   comment (TD-D42) says "fails once ... protects run_second_review.sh. Then delete the
   exemption; do not weaken this to a subset check." Make the assertion
   `set(tools) - protected == set()` (every core tool protected), rename the test to
   reflect that, and replace the ratchet comment with one citing #2631 S3a-0. Do not
   weaken to a subset check.
4. tests/framework/test_require_human_approval.py, test_near_misses_do_not_match:
   remove "scripts/run_second_review.sh" from the near-miss list, and add it (plus the
   other five newly protected chain paths) to the positive "should be protected" list
   in the same file. Keep near-miss coverage: add a lookalike that must still NOT match
   (e.g. "scripts/run_second_review.sh.bak" or "scripts/oversight/lib/vendor_invoke_x.sh"),
   choosing one that the anchored glob matcher genuinely rejects.
5. Run: scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider
   tests/automation/test_dimension_registry_data.py tests/framework/test_require_human_approval.py
   and grep tests/ for any other test asserting these six paths are NOT protected or
   counting protected_surfaces entries; report (do not fix beyond the 4-file budget —
   report if a 5th file would be needed).

Report: files changed, diff summary, test results, self-flag (RISK/CONFIDENCE/BLAST RADIUS)
per AGENTS.md.
```

Commit trailers: `Prompt-Artifact: prompts/scripts/framework/protected_surfaces.v2631s3a0.md`,
`AI-Model: claude-opus-5-5`, `AI-Risk: HIGH`, `Supervised-by: ScottThurlow`.
