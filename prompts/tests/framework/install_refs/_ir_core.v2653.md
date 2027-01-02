# Prompt Artifact — tests/framework/install_refs/_ir_core.py (#2653 S2a-2, part 1 of 3)

| Field | Value |
|---|---|
| **Generated file** | `tests/framework/install_refs/_ir_core.py` |
| **Description** | #2653 slice S2a-2 of #2542, part 1 of 3: the shared part, the Python and agent-prose extractors and `run_case` for `python` and `prose`, with their catalogue rows and harness. Shell follows in part 2, the `dynamic:` and `withheld:` checks in part 3. Most of the text moves from the unmerged commit cf421c6a4d. |
| **Date** | 2027-01-02 |
| **Model** | claude-sonnet-5-6 (`coder` agent) |
| **Risk level** | HIGH (protected surface: `tests/framework/install_refs/**`; decides what the completeness check can see) |
| **Human review status** | Pending |

---

## Prompt

Summary of the `coder` brief:

```
Issue #2653 slice S2a-2, part 1 of 3 (PR A: shared part, Python, prose, harness).
Binding: the architect ruling on the S2a-2 split and on #2779 points 2, 3 and 4, and
docs/v0.7.0/TD-2542-S2a-2-reference-extractor.md (not edited).
Source: commit cf421c6a4d. Move the old text, do not rewrite it, so that parts 2 and 3
are pure additions. Take only what the ruling gives to part 1.
Apply #2779 point 8 (the index cache is read once) and points 2, 3 and 4 as ruled, with a
`%` field pattern that is linear on hostile text and never answers "no slash" because a
bound was hit.
Add the _ir_exec.py diff, the part-1 share of check_install_refs.py, install_refs.ini and
catalogue.toml (interim mutation seeds, exact floors), and new rows from PY-246 for points
2, 3 and 4 that also kill the obvious mutants.
Verify through run_case, each rule off, a differential scan against the old module, the
protected runner in a scratch clone, flake8, mypy and bandit. Self-flag RISK: HIGH.
```

## Iterations

The prompts and results of the earlier rounds on the unsplit slice are in the record of
cf421c6a4d. Review of this part is recorded in its sign-off register.

Round 2 (review fix batch, drift-only): a tracked directory written inline counts at the
T3-ANCHOR sinks, a class-body name is also an attribute key, and `walk`, `listdir` and
`scandir` count as listings. Rows PY-259 to PY-269 and PR-46, and one test, were added.
Round 3: one taint walk for inline directories, starred constructor arguments, more directory calls; PY-270 to PY-273.
