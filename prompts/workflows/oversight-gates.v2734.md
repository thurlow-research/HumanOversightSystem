# Prompt Artifact — gate jobs that pass unscanned (#2734)

| Field | Value |
|---|---|
| **Generated file** | `.github/workflows/oversight-gates.yml`, `.github/workflows/oversight-validators.yml`, `scripts/oversight/gates/portability_check.sh`, `scripts/oversight/gates/bash_check.sh`, `scripts/oversight/gates/check_suspension.sh`, `scripts/oversight/gates/secret_scan.sh`, `scripts/oversight/run_gates.sh`, `scripts/oversight/ensure_venv.sh`, and their tests |
| **Description** | List a PR's changed files so that a crafted file name, a tag, a planted module or a failed `git diff` cannot leave a gate job green with nothing scanned |
| **Date** | 2026-12-26 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected workflow files) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief.

```
Issue #2734 (security, CWE-693/CWE-88): the blocking gate jobs in oversight-gates.yml can pass without
scanning anything. Branch worker-2734-gates-range-name-unscanned-* is checked out, cut from origin/main
44e5436fd. Do not switch branches, stash, or check out other refs. Commit nothing. Do not touch
.claude/agents/**, docs/** or prompts/**. Tier HIGH: protected workflow files.

BACKGROUND
- A PR file named like the revision range makes `git diff --name-only <range>` fail as ambiguous. The
  jobs read it through `mapfile < <(git diff ...)`, which hides the failure: empty list, green job.
- The --depth=1 fetch can remove the merge base after the base branch moves, with the same result.
- A tag named `origin/main` at the PR head is preferred over the remote branch: empty diff, green job.
- A PR file named `--help` makes a gate print its usage and exit 0 (the workflow half of #2230; the
  parser half stays there, so do not edit scripts/oversight/lib/changeset.sh or any gate script).
- oversight-validators.yml already has the fix (#2730). Copy it; do not design a new one.

CODE
1. .github/workflows/oversight-gates.yml, all seven file-scoped jobs (secret-scan, lint, type-check,
   bash-check, portability, template-refs, security-scan):
   - `git fetch origin "$GITHUB_BASE_REF"` without --depth=1.
   - List into a mktemp file with
     git diff -z --name-only --diff-filter=d "refs/remotes/origin/$GITHUB_BASE_REF...HEAD" --
     Print a "FAILED  git diff could not list the changed files ..." line and exit 1 when it fails.
     Then mapfile -d '' -t FILES from that file, and remove it.
   - Prefix "./" to names starting with '-' (the loop from oversight-validators.yml). security-scan
     keeps its existing FILES=("${FILES[@]/#/./}") line and comments instead of the loop. Prefix only
     the '-' names elsewhere: secret_scan.sh matches on unprefixed paths.
   - Deletions are excluded because a deleted "./-x" would be classed as fabricated (exit 3).
   - Keep the listing block identical in all seven jobs, with one short comment saying why.
   - Update the header comment only where it is now wrong. Touch nothing else.
2. .github/workflows/oversight-validators.yml, every place that prints a validator's stderr, including
   the plain `cat "$err"` in the diff-size job's success path. The runner trims leading spaces before
   it looks for "::", reads "##[" anywhere in a line, and also ends a line at a carriage return, so the
   current indent protects nothing. Define ONE sed script in the workflow-level env (next to
   RESULT_CHECK, with a comment) that turns each \r into a new quoted line, breaks up "##[", and starts
   every line with visible non-space text such as "    | ". Use it in all those places. Correct the
   RESULT_CHECK comment that says nothing else printed is covered.
3. Same file, RESULT_CHECK: when raw_value.unresolved_dependency_count is an int above 0 (not a bool),
   print a WARNING line giving the count and saying those dependencies could not be checked against the
   registry. It must not fail the job. Names are not printed.

TESTS (each must fail when the line it covers is reverted; no network; no leaked temp files)
- New tests/oversight/test_oversight_gates_workflow.py: run each job's last step from the parsed YAML in
  a temp repo, with stub gate scripts that record their argv and exit with a chosen code. Follow the
  harness in test_oversight_validators_workflow.py; import its helpers if that is clean. Cover, for all
  seven jobs: a file named like the old range and like the new range; a failing git diff exits 1 and
  never calls the gate; the base moved after a clone from file:// still finds the merge base; a tag named
  origin/<base> at HEAD; names --help, -h, -x.py and a non-ASCII name arrive as paths; a deletion-only
  change skips with exit 0; a deleted file is not passed; an ordinary path arrives unprefixed (prefixed
  in security-scan); the gate's non-zero exit fails the job; the listing block is identical in all jobs.
  Take the job list from the YAML (every job whose script runs git diff) and assert it is those seven.
  One test runs the REAL secret_scan.sh through its job, in a tree with a file named like the range, and
  sees a planted secret fail. Build the fake secret at run time so our own scan does not flag the file.
- tests/oversight/test_scan_gates_empty_args.py: update the assertions that pin the old listing text. Do
  not weaken them.
- tests/oversight/test_oversight_validators_workflow.py: for every job, a failing validator whose stderr
  holds "::error::x", "a\r::error::x" and "x ##[add-mask]y" puts no line on stdout that the runner would
  read as a command (split on \r as well as \n, then strip); diff-size also in its success path. The
  unresolved count: a warning at 2; none at 0, true or a string; the exit code is unchanged.
- The whole suite is close to a 30-minute CI limit (#2741): keep the new tests cheap, and parametrize
  over jobs only where the job matters.
Do reversion checks in a copy made with mktemp -d, never in the working tree. Remove the copy after.

RUN (independent files in parallel, at most 4 processes, each with its own TMPDIR and HOS_TMP_DIR):
the three test files above and tests/framework/test_oversight_agents_static_ci_wiring.py, with
scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider; then black, isort, flake8 and mypy
as the gates run them on the changed Python files.

REPORT in .claudetmp/2734/coder-report.md and in your reply: files changed, tests and what each covers,
reversion results, anything skipped, any deviation, and the AGENTS.md self-flag
(RISK/CONFIDENCE/BLAST RADIUS).
```

### Round 2

```
Issue #2734, round 2, on top of commit cf15f7870. Same rules as round 1 (commit nothing; no stash or
checkout; reversion checks only in a mktemp -d copy). This lifts the ban on gate scripts for the two
files named here. Two gaps of the same class, both reproduced:

CODE
1. scripts/oversight/gates/portability_check.sh:72 and bash_check.sh:125 run `python3 - ...`, which
   imports from the repo root. A PR that adds re.py containing `raise SystemExit(0)` turns a real finding
   into GATE PASS. Use `python3 -I - ...` in both, with a short comment. Nothing else in those files.
2. oversight-gates.yml: with -z, a file name holding a newline reaches the gates raw, and a gate that
   prints it can start a runner command in the job log. Pipe the output (stdout and stderr) of the gate
   call in the seven file-scoped jobs through the same sed script as QUOTE_STDERR in
   oversight-validators.yml, defined once in this workflow's top-level env as QUOTE_OUTPUT. The gate's
   exit status must still decide the job (pipefail is already set). Keep the literal text
   `security_scan.sh "${FILES[@]}"` that an existing test pins.

TESTS (each must fail when its line is reverted)
- Real portability_check.sh and bash_check.sh each still report a real finding when the repo root holds a
  re.py that exits 0. Put them beside those gates' existing tests, or in the new workflow test file.
- For all seven jobs: a stub gate that prints "::error::x", "a\r::error::x" and "x ##[add-mask]y" to both
  stdout and stderr puts no line on stdout or stderr that the runner would read as a command, and its
  exit status still fails the job. Extend the existing exit-status test rather than adding another run.
- The sed script is the same text in both workflows.

RUN: the four test files from round 1 plus every tests/ file that names portability_check.sh or
bash_check.sh, in parallel (at most 4 processes, own TMPDIR and HOS_TMP_DIR each); black, isort, flake8
and mypy on changed Python files; bash_check.sh and shellcheck (if installed) on the two gate scripts.
REPORT: append a "Round 2" section to .claudetmp/2734/coder-report.md, and reply with a short summary
including the AGENTS.md self-flag.
```

### Round 3

```
Issue #2734, round 3, on top of commit 39efe4c7f. Same rules as before (commit nothing; no stash or
checkout; reversion checks only in a mktemp -d copy). Code review found more planted-module paths of the
same class. Reproduced: a PR that adds scripts/oversight/argparse.py containing `raise SystemExit(0)`
makes every gate print GATE SUSPENDED and exit 0.

CODE
1. scripts/oversight/gates/check_suspension.sh, both "$_SUSP_PY" "$_SUSP_MGR" calls, and the same call in
   scripts/oversight/run_gates.sh:132: add -I. suspension_manager.py loads its siblings through importlib
   and may put the repo root on sys.path; check that --is-suspended and --emit-audit give the same
   results with -I, including for a gate that really is suspended.
2. scripts/oversight/ensure_venv.sh: add -I to `python3 -m venv` (line 191) and to the
   "$OVERSIGHT_PYTHON" -c "import radon, ..." check (line 254).
3. .github/workflows/oversight-gates.yml: `sed -u` in the seven gate calls, so a job that is cancelled or
   times out still shows the gate's last lines.
One short comment per file at most. If -I breaks a call, stop and report instead of working around it.

TESTS (each must fail when its line is reverted)
- A planted scripts/oversight/argparse.py that exits 0 does not suspend a gate, through is_suspended and
  through run_gates.sh; the same tree with a real suspension still suspends, and still writes the audit
  event. Copy the files the scripts need into a temp repo; never write into the working tree.
- A planted venv.py and a planted radon.py in the current directory are not imported by ensure_venv.sh.
  Use the stubs in tests/automation/test_ensure_venv.py; build no real venv and use no network.
- sed -u: extend an existing assertion; do not add a timing test.

RUN: every tests/ file that names check_suspension, ensure_venv, suspension_manager, run_gates.sh or
oversight-gates.yml, in parallel (at most 6 processes, own TMPDIR and HOS_TMP_DIR each; split
test_hos_cron.py by class if it is in the list); black, isort, flake8 and mypy on changed Python files;
bash_check.sh on the changed shell scripts.
REPORT: append a "Round 3" section to .claudetmp/2734/coder-report.md, and reply with a short summary
including the AGENTS.md self-flag.
```

### Round 4

```
Issue #2734, round 4, on top of commit 48e25123b. Same rules as before (commit nothing; no stash or
checkout; reversion checks only in a mktemp -d copy). Findings from the parallel reviewers, all
reproduced by them:

CODE
1. Both workflows, every job: add a step named "Remove committed build products" directly after
   "Checkout PR head", with
     rm -rf scripts/oversight/.venv
     find . -name '*.pyc' -delete
   Reason, as one short comment (in full once per workflow, not in every job): a PR can force-add bytecode
   or a virtualenv, which Python and ensure_venv.sh would use instead of the source (a planted
   lib/__pycache__/audit_log.*.pyc made every gate report itself suspended). The step is the same text in
   all jobs. The repo tracks neither kind of file.
2. scripts/oversight/gates/secret_scan.sh: leave directories (a symlink to one, or a submodule) out of the
   list given to the scanners. One directory argument makes detect-secrets filter all arguments against
   `git ls-files`, whose quoting drops non-ASCII names, so a secret in "é.py" passes. If only directories
   were given, the gate must say so and pass, as it does for other lists with nothing to scan; read the
   code around PRE_STAMP_COUNT for the existing wording.
3. .github/workflows/oversight-validators.yml, diff-size success path: drop `|| true` after
   `sed "$QUOTE_STDERR" "$err"`, so a failure is not silent.
4. Apply .claudetmp/2734/unit-test-kill.patch (git apply).

TESTS (each must fail when its line is reverted)
- In every job of both workflows the cleanup step comes straight after the checkout step and before any
  other step that runs code, with identical text. Run it once in a temp repo that has a committed .venv, a
  __pycache__/x.cpython-312.pyc, a loose .pyc, and a .pyc that is a symlink to a tracked .py file: all are
  gone, and that .py file is still there.
- One end-to-end test: a temp copy of the needed scripts plus an unchecked-hash .pyc for lib/audit_log.py
  that exits 0, built with py_compile at run time for the running interpreter, suspends a gate before the
  cleanup and no longer does after it. test_suspension_planted_module.py has the harness.
- Real secret_scan.sh: "é.py" with a secret (built at run time) plus a symlink to a directory fails; a list
  holding only that symlink passes with the message.

RUN: every tests/ file that names secret_scan.sh, oversight-gates.yml, oversight-validators.yml or
check_suspension, in parallel (at most 6 processes, own TMPDIR and HOS_TMP_DIR each); black, isort, flake8
and mypy on changed Python files; bash_check.sh and secret_scan.sh on the changed files.
REPORT: append a "Round 4" section to .claudetmp/2734/coder-report.md, and reply with a short summary
including the AGENTS.md self-flag.
```

### Round 5

```
Issue #2734, round 5, on top of commit 3eebfb73b. Same rules as before (commit nothing; no stash or
checkout; reversion checks only in a mktemp -d copy). It corrects two mistakes in the round 4 brief.

CODE
1. Both workflows, every job: replace the "Remove committed build products" step with "Refuse committed
   build products", in the same place, identical in all jobs. Deleting hid files from the scan: a text
   file named creds.pyc holding a key passed.
     tracked="$(git ls-files -- '*.pyc' '*.so' '*.pyd' scripts/oversight/.venv)"
     if [[ -n "$tracked" ]]; then
       echo "::error::This PR tracks compiled Python (.pyc, .so, .pyd) or scripts/oversight/.venv, which would run instead of the reviewed source (#2734)."
       exit 1
     fi
   Start it with `set -euo pipefail`, so a failing git ls-files fails the job. Print no file names. Update
   the once-per-workflow comment: on a fresh checkout only tracked files can be there, and Python loads
   them in place of the .py file.
2. scripts/oversight/gates/secret_scan.sh: an ordinary directory argument used to be scanned and must
   still be. For a directory that is not a symlink, add the files under it to the list (NUL-delimited
   find -type f, pruning .git and .venv; bash 3.2 safe). Leave out a symlink to a directory, and a
   directory with no files (a submodule that is not checked out). Whenever something was left out, print
   one line with the count, also when other files are scanned. Keep the NOT CHECKED exit when nothing is
   left. Update the comment.
3. Apply .claudetmp/2734/unit-test-kill-r2.patch if it still fits; otherwise make the same change by hand.

TESTS (each must fail when its line is reverted)
- Replace the round 4 cleanup tests. The step is identical in all jobs of both workflows, directly after
  checkout. Run once per case in a temp repo: a tracked .pyc, a .so in a subdirectory, a .pyd, a file
  under scripts/oversight/.venv, and a tracked symlink named scripts/oversight/.venv each exit 1 with the
  error line; a clean repo, and a repo with an UNtracked .pyc, exit 0; outside a git repo it fails.
- End to end: keep the planted .pyc test (it does suspend the gate), and assert that the step refuses that
  same tree.
- secret_scan.sh: a secret in a file under a directory argument fails, alone, beside a clean file, and when
  the file name is not ASCII; a mixed list with a directory symlink scans the rest and prints the count.

RUN: every tests/ file that names secret_scan.sh, oversight-gates.yml, oversight-validators.yml or
check_suspension, in parallel (at most 6 processes, own TMPDIR and HOS_TMP_DIR each); black, isort, flake8
and mypy on changed Python files; bash_check.sh and secret_scan.sh on the changed files.
REPORT: append a "Round 5" section to .claudetmp/2734/coder-report.md, and reply with a short summary
including the AGENTS.md self-flag.
```

### Round 6

```
Issue #2734, round 6, on top of commit 23cf735cd. Same rules as before (commit nothing; no stash or
checkout; reversion checks only in a mktemp -d copy). The second review found defects in the directory
expansion that round 5 asked for. It is more than this change needs, so take it out again.

CODE
1. scripts/oversight/gates/secret_scan.sh: remove the expansion (the find, the temp file, the
   trailing-slash loop, the name guards). Start from the version on origin/main and add only this: in the
   existing filter loop, leave out a path that is a symlink to a directory, or an empty directory (a
   submodule that is not checked out), and count it. Those are the only directories a git file list gives
   CI. An ordinary directory argument goes to the scanners exactly as on origin/main. Keep the one-line
   notice with the count, and the NOT CHECKED exit when nothing is left. A directory that cannot be read
   is not empty. Keep the comment short: why such a path is left out, and that an ordinary directory
   still reaches detect-secrets.
2. Both workflows, "Refuse committed build products" in every job: also refuse when
   scripts/oversight/.venv exists or is a symlink on disk (-e or -L), for a PR that turns scripts/ or
   scripts/oversight into a link to a tree with a tracked venv. Keep the text identical in all jobs.

TESTS (each must fail when its line is reverted)
- secret_scan.sh: drop the tests of the expansion. Keep or add: "é.py" with a secret next to a directory
  link fails, and next to an empty directory fails; a list of only those two passes with NOT CHECKED and
  the count 2; a mixed list prints the count; a secret under an ordinary directory argument still fails,
  alone and next to a clean file; the same for a file in a nested .venv, tracked in git, as on
  origin/main.
- The refusal step: scripts/oversight as a tracked symlink to a directory that holds a tracked .venv.

RUN: every tests/ file that names secret_scan.sh, oversight-gates.yml or oversight-validators.yml, in
parallel (at most 6 processes, own TMPDIR and HOS_TMP_DIR each); black, isort, flake8 and mypy on changed
Python files; bash_check.sh and secret_scan.sh on the changed files.
REPORT: append a "Round 6" section to .claudetmp/2734/coder-report.md, and reply with a short summary
including the AGENTS.md self-flag.
```
