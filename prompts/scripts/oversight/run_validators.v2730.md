# Prompt Artifact — `--` before changed file names (#2730)

| Field | Value |
|---|---|
| **Generated file** | `scripts/run_panel.sh`, `scripts/run_review_chain.sh`, `scripts/oversight/lib/step_range.sh`, `scripts/oversight/run_validators.sh`, `.github/workflows/oversight-validators.yml`, and their tests |
| **Description** | Pass changed file names as paths, never options, at the remaining `run_validators.sh` callers (CWE-88), and report failed scans as failed |
| **Date** | 2026-12-24 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected validator and workflow files) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief. The worker itself edited `.claude/agents/risk-assessor.md` and `docs/OVERSIGHT-RUNBOOK.md`.

```
Issue #2730 (follow-up to #2728, CWE-88): changed file names still reach some scripts as
command-line options. The branch worker-2730-* is checked out, cut from origin/main d6ed2612b.
Do not switch branches, stash, or check out other refs. Commit nothing. Do not touch
.claude/agents/** or docs/** (the worker edits those). Tier HIGH: protected files.

BACKGROUND (worker, 2026-12-24)
- run_validators.sh accepts `--` ("everything after this is a path"), refuses bad arguments
  with exit 2 plus a CRITICAL summary, and prefixes "./" to names starting with '-'.
- Its callers do not pass `--` yet. Files named `--step` and `3` choose the step and where the
  result is written; a file named `--diff` makes the whole run refuse.

CODE
1. scripts/run_panel.sh, panel_risk_floor, release branch: pass `--` before "${REVIEWED[@]}".
   Capture the exit code. Exit 2 means the validators refused their arguments: set
   VALIDATOR_TIER=CRITICAL with a warning that says so, whether or not a summary was written.
   Any other failure stays "unavailable", as now. PR mode is unchanged.
2. scripts/run_review_chain.sh: pass `--` after any --step and before the files. In
   autodetect_files, read `git diff -z --name-only` with a NUL loop (bash 3.2: no mapfile -d,
   no NULs in variables), keep the empty-range warning and the count message, and still die if
   git diff itself fails (a failed diff must not read as an empty one).
3. scripts/oversight/lib/step_range.sh, get_step_range: a step that does not match
   ^(0|[1-9][0-9]*)$ prints nothing and returns 0, the same as "no event for this step",
   before any arithmetic or grep. State that in the function comment. Step names such as
   2631-S3b-1 are legal in run_second_review.sh and have no recorded range, so this keeps their
   result. Do NOT edit run_second_review.sh: this guard covers its --step path; prove it by test.
4. scripts/oversight/run_validators.sh:
   a. When a validator exhausts its retries, keep its own output if that parses as a JSON object
      with a non-empty "error"; otherwise write the generic record as now. The dimension must
      stay excluded from the composite. A timeout mid-write must not leave partial JSON.
   b. diff_size base: `git describe` prints <name>-N-g<sha> for a renamed annotated tag, and
      rev-parse resolves that text to HEAD, so the change looks empty. Require the tag ref to
      exist (git show-ref --verify --quiet "refs/tags/<tag>") before resolving it, else fall
      through to HEAD~1. Same fix in run_review_chain.sh's tag lookup, using its fallback.
5. .github/workflows/oversight-validators.yml:
   a. Every changed-file listing uses `git diff -z --name-only` with `mapfile -d ''`, and names
      starting with '-' get a "./" prefix before use (before basename and [[ -f ]]).
   b. run_val (both copies, kept identical) reports FAILED and sets RC=1 when the validator
      exits 0 but its JSON has a non-empty "error", or is not a JSON object. Print the error on
      one line, escaped (repr/json), after our own text, so a file name inside it cannot start a
      workflow command. Apply the same check to the migration, shell and diff_size jobs.
   c. static_analysis.py records a failed semgrep run as raw_value.semgrep_error without
      failing, because semgrep is an optional extra signal there. Print that as a WARNING line;
      do not fail the job.
   d. Update the header comment where it describes failure semantics.
   The Python jobs are required checks: list in the report every case that passed before and
   fails now.

TESTS (each must fail when the line it covers is reverted; no network; no leaked temp files)
- Start with the test patch in .claudetmp/2730/issue-patch.diff; it targets
  tests/oversight/test_run_validators_diff_filelist.py.
- For each caller, use files named `--step`, `3`, `--diff`, `-x.py` and one non-ASCII name.
  `--step` with `3` must not create signoffs/validators/step3/summary.json.
- run_panel release branch: exit 2 gives CRITICAL, exit 1 gives unavailable, exit 0 gives the
  summary tier, and the argv has `--`. Look for an existing harness first; otherwise run the
  function extracted from the script with stubs. Never call a real vendor CLI.
- run_review_chain.sh: run it in a temp repo with a stub run_validators.sh that records argv.
  Include a failing git diff.
- get_step_range: 'a[$(touch x)]', '08', '', '2631-S3b-1', and the valid steps. Also run
  run_second_review.sh --step with the injection string: nothing executes.
- run_validators.sh: own JSON kept on exhausted retries, generic record otherwise, and the
  renamed annotated tag.
- Workflow: parse the YAML, take each job's `run:` script and execute it in a temp repo with
  stub ensure_venv.sh and validators. Cover the names above, an "error" result, a partial JS
  scan (non-empty semgrep `errors`, through the real static_analysis_js.py with a stub semgrep),
  and the semgrep_error WARNING. Assert the two run_val copies are identical.
Put tests in the existing file for the area where one exists. At most 5 test files in total.

RUN: every tests/ file that names a file you changed, at most 4 processes at once, using
scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider; black, isort, flake8 and
mypy as the gates run them on the changed Python files; bash_check.sh on the changed shell files.
If an existing test fails, report why before changing it.

REPORT to .claudetmp/2730/coder-report.md and in your reply: files changed, the tests and what
each covers, results, anything skipped, any deviation from this brief, and the AGENTS.md
self-flag (RISK/CONFIDENCE/BLAST RADIUS).
```

## After the coder's report

- The worker asked for one change: `RESULT_CHECK` is defined once in the workflow-level `env`, not once per job.
- The migration job now passes only files that still exist. Without that, a PR that only deletes files would newly fail a required check.
- Review round 1 (all lanes approved) sent one batch: unit-test's patch that kills 20 surviving mutants, `##[` escaped in printed errors, `PYTHONSAFEPATH=1` on three score lines, the exit code in the panel's warning, and corrected usage text.
- The second review (Codex HIGH, CWE-252) found that a file named like the revision range makes `git diff` fail, and the workflow jobs then passed without scanning. All five jobs now pass `--` and fail when the diff fails. Three agy lows and unit-test's second patch went into the same commit. `oversight-gates.yml` has the same pattern: #2734.
- The next full second review (agy and Codex) led to one more batch: the release panel uses a fresh CRITICAL result on exit 1, matches file names literally and lists them with `-z`; the workflow's inline Python runs with `-I` and names the base branch in full; `run_validators.sh` sets `GIT_LITERAL_PATHSPECS`; `run_review_chain.sh` quotes its command previews; the runbook collects names in an array.
- The last batch (review round 5 of 5): `--no-renames` and `--` in the release file list, a refusal when that `git diff` fails or a name holds a line break, only CRITICAL adopted on exit 1, full names for `origin/main`, and a stricter result check in the workflow. Older gaps the second review raised went to #2734, #2735 and #2335.
