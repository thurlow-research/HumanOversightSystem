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

## Re-entry after the bounce of PR #2736

The overseer's second review found two high gaps in the release panel. The human-proxy ruled that both are fixed here, and that nothing else is added. The worker sent the `coder` this brief:

```
Issue #2730, re-entry after bounce #1 of PR #2736. Branch worker-2730-validator-callers-rebounce-*
is checked out at 0c2f32db3. Do not switch branches, stash, or check out other refs. Commit nothing.
Do not touch .claude/agents/**, docs/** or prompts/** (the worker edits those). Tier HIGH: protected
files. Human-proxy ruling: fix exactly these two findings, nothing else. The PR is at its 15-file
limit, so change ONLY the four files named below. If a fix needs a redesign, stop and report.

CODE
F2 (CWE-693). scripts/run_panel.sh, panel_fetch_diff, release branch: the `git diff` honours the
   repository's .gitattributes, so `*.py -diff` leaves reviewers with "Binary files differ". Add
   --text --no-ext-diff --no-textconv, and say why in the comment above it. Check that chunk-diff in
   scripts/oversight/panel_logic.py copes with raw non-UTF-8 and NUL bytes, which --text can now
   emit for a real binary file. If it does not, report that; do not edit panel_logic.py.
F3 (CWE-367). The release range is derived twice (run_release_panel.sh, then panel_fetch_diff).
   a. panel_fetch_diff, release branch: after derive-range, die when the derived base_sha or head_sha
      differs from BASE_SHA or HEAD_SHA. Name both ranges in the message.
   b. scripts/oversight/release_panel_logic.py, compose_verdict: result FAIL, reason
      "coverage-mismatch" (the existing slug, so no contract change), when the panel's files_reviewed
      is not exactly the range's reviewed list. A missing or non-list value also fails. Keep the
      existing clause order otherwise; NO-CONTENT and panel-exit-nonzero still come first.
   verify_verdict is unchanged.

TESTS (tests/oversight/test_release_panel_shell.py and test_release_panel_logic.py only; each must
fail when the line it covers is reverted; no network; no leaked temp files)
- F2: a committed .gitattributes with `*.py -diff`: the changed source lines are in pr.diff and
  "Binary files" is not. A diff.external command and a textconv driver set in the temp repo's config
  do not alter the diff. A real binary file in the range passes through the real chunk-diff.
- F3a: HEAD moved after BASE_SHA/HEAD_SHA were pinned: refused, and no pr.diff. The same for a moved
  tag. Both comparisons need their own killing test.
- F3b: a missing file, an extra file, files_reviewed absent, and a string value each FAIL with
  coverage-mismatch; an equal list passes. A mismatch with panel exit 1 still says
  panel-exit-nonzero. Existing fixtures need files_reviewed: give the helpers the range's own list,
  and do not weaken an assertion.
Do reversion checks in a copy made with mktemp -d, never in the working tree.

RUN: every tests/ file that names run_panel.sh or release_panel_logic.py, at most 4 processes at once,
with scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider; black, isort, flake8 and
mypy as the gates run them on the changed Python files; bash_check.sh on run_panel.sh.

REPORT in .claudetmp/2730/coder-report-r6.md and in your reply: files changed, tests and what each
covers, reversion results, anything skipped, any deviation, and the AGENTS.md self-flag
(RISK/CONFIDENCE/BLAST RADIUS).
```
