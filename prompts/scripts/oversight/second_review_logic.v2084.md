# Prompt Artifact — second_review_logic.py / validation_logic.py / pr_readiness.py (v2084, S1)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/second_review_logic.py`, `scripts/oversight/validation_logic.py`, `scripts/automation/lib/pr_readiness.py`, `tests/oversight/test_second_review_logic.py`, `tests/oversight/test_validation_logic.py`, `tests/automation/test_pr_readiness.py`, `docs/OVERSIGHT-RUNBOOK.md` |
| **Description** | #2084 S1. Adds one shared function, `effective_verdict`, plus the `effective` CLI. It gives a ledger-aware effective verdict: it passes only when 0 blocking (critical/high/blocking) findings remain undispositioned, and `error`/`skipped`/`pending`/`unparseable`/unknown headers stay fail-closed. `compute_verdict` is split into a set-based core with unchanged output. REQ-W-08 uses the function with the step's own ledger. The step-own report glob is fixed. |
| **Design** | `docs/v0.7.0/ADR-2084-ledger-aware-second-review-verdict.md`; `docs/v0.7.0/TD-2084-S1-effective-verdict-req-w08.md` (architect APPROVED 2026-12-02) |
| **Date** | 2026-12-02 |
| **Model** | claude-opus-5-5 (orchestrating worker and `coder` subagent) |
| **Risk level** | HIGH (diff-size floor expected; `.py` gate logic) |
| **Human review status** | ⬜ Pending |

---

## Prompt

Worker → `coder` subagent brief:

```
Implement slice S1 of GitHub issue #2084 in the HOS repo (cwd <Worker clone root>,
branch worker-2084-ledger-aware-second-review-verdict-261202032001-2477243, already checked out —
do NOT switch branches, stash, checkout other refs, or reset).

The design is fully specified and architect-approved. Implement exactly:
  docs/v0.7.0/TD-2084-S1-effective-verdict-req-w08.md  (§1–§4 code, §5 tests, §8 doc currency,
  including the "Architect review" edits at its end: the §4.2 OSError wrap and test 42b, and the
  notes for code review on J3 and fence-aware duplicate counting)
against the ADR docs/v0.7.0/ADR-2084-ledger-aware-second-review-verdict.md (AD-1, AD-2, AD-5).

Scope: only the files in TD §7 (except the prompt artifact, which already exists). Do not touch
S2a/S2b surfaces (overseer_second_review.py, pr_review_cli.py, .claude/agents/**, bootstrap/**),
SPEC-317, or #2073's range check. Existing compute_verdict tests must pass UNCHANGED (TD §5.1); the
only existing fixture you may change is the one TD §5.3 names.

Reuse from the read-only local branch worker-2073-req-w08-range-and-ledger-verdict-261013113501-3346549
only what the TD says (the module loader from 4fcb3b65a, the glob fix from 1d5bbda84); do not
check that branch out — use `git show <sha>:<path>`.

Run: scripts/oversight/.venv/bin/python -m pytest tests/oversight/test_second_review_logic.py
tests/oversight/test_validation_logic.py tests/automation/test_pr_readiness.py -q ; then
scripts/oversight/.venv/bin/black on changed .py files; then bash scripts/oversight/run_gates.sh.

Commit in small logical commits, each message ending with this exact contiguous trailer block
(no blank line inside it):
Prompt-Artifact: prompts/scripts/oversight/second_review_logic.v2084.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

Self-flag per AGENTS.md (RISK/CONFIDENCE/BLAST RADIUS) in your final report, list commits, test
counts, gate results, and any point where you deviated from the TD and why.
```

---

## Design amendment note (bounce 1 of PR #2504, ruling `2084 A`, 2026-12-03)

The Description above ("`compute_verdict` is split into a set-based core with unchanged output") is narrowed by TD-2084-S1 §F2. The core now fails closed on any finding whose severity is missing, not a string, or not in `validation_logic.SEVERITIES` after strip/lower. Each such block gets one `synthetic:malformed-severity` NEW blocking finding, which is never ledger-silenced. Output is unchanged for inputs whose findings all carry a valid severity. The worker appends the re-entry coder brief below this note.
