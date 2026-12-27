# Prompt Artifact — tests job time limit (#2741)

| Field | Value |
|---|---|
| **Generated file** | `.github/workflows/tests.yml` |
| **Description** | Raise the required `tests` job's time limit from 30 to 45 minutes, so that a passing run is not cancelled |
| **Date** | 2026-12-27 |
| **Model** | claude-opus-5-6 |
| **Risk level** | MEDIUM (protected workflow file) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief.

```
Issue #2741: the required `tests` CI job hits its 30-minute limit and cancels passing runs. Do not
switch branches, stash, commit, or run the full test suite.

The fix is already decided: change only `.github/workflows/tests.yml`.
- In job `tests`, set `timeout-minutes` from 30 to 45.
- Directly above it, add a short comment (about 5 lines, plain English, wrapped like the file's other
  comments) that cites #2741 and gives the measurements behind the number:
  - Measured 2026-12-20 to 2026-12-27: completed runs took 21 to 30 minutes.
  - Four job runs on two PRs were cancelled at the old 30-minute limit, with no test failure in their logs.
  - The slow runs were slower evenly from start to end (about 1.4 times a fast run), which points to
    runner speed, not a hang.
  - A limit is kept so that a hung run still stops.

Change nothing else: not the job name, steps, triggers, coverage gate, tests or docs. Do not split the
suite. Do not add a test that pins the constant.

Check: the YAML parses, `git diff` touches only that file, and
`tests/framework/test_branch_protection_contexts.py` passes. Tier: MEDIUM at least.
```

## Source of the decision

The human-proxy comment on #2741 dated 2026-12-27T13:06:40Z set the value (45), kept the change in a PR
of its own, and moved the suite split to a separate v0.7.2 issue.

## Source of the measurements

Run and job times come from the GitHub Actions API for `tests.yml`. The 1.4 ratio comes from comparing
the times at which the logs of the cancelled jobs and of the 22-minute run on `aa24dafa5` reached the
same percentages.
