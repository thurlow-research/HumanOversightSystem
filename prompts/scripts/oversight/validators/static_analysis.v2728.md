# Prompt Artifact — changed file names as tool arguments (#2728)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/validators/{schema,static_analysis,static_analysis_js,complexity_metrics,ip_check}.py`, `scripts/oversight/run_validators.sh`, `scripts/oversight/gates/type_check.sh`, `scripts/oversight/security_scan_logic.py` (reason text), and their tests |
| **Description** | Stop changed file names being read as command-line options by the tools the validators and the type gate launch (CWE-88) |
| **Date** | 2026-12-23 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected gate and validator files) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2728 (CWE-88): changed file names reach tools as command-line options. Branch
worker-2728-tool-argv-filenames-261223073501-3458651 is checked out, cut from origin/main
700b3727a. Do not switch branches, stash, or check out other refs. Commit nothing.

BACKGROUND, probed by the worker on 2026-12-23 with the oversight venv's tools:
- The gates already refuse any changeset name starting with '-' (lib/changeset.sh, #2097).
  run_validators.sh has no such check, and the validators run standalone too.
- A name like `--zz.py` makes bandit, radon cc and radon mi exit 2. radon's non-zero exit is
  read as "no functions", a clean 0.0. semgrep takes `--output=x.py` or `--config=x.py` as
  options. rn_calculator*.py use parse_known_args, so they silently drop such a file.
- mypy expands `@a.py` as an argument file, even after `--`. type_check.sh on a changed file
  named `@a.py` whose neighbour a.py holds `--version` exits 0 having checked nothing.
- `--` followed by a `./` prefix fixes every tool above, including semgrep 1.179.0.

CODE
1. scripts/oversight/validators/schema.py: add tool_path_args(files) -> list[str]. It returns
   ["--", ...files], with "./" put before any name starting with '-' or '@'. Pure; other names
   unchanged. Short docstring: why both, and #2728.
2. static_analysis.py: use it in the bandit and semgrep calls. Give the `semgrep --version`
   probe timeout=15. A probe timeout returns status "error" (semgrep is present but hung), not
   "not_installed", with a message that says so.
3. static_analysis_js.py: use it, and add timeout=90 (below run_validators' 120 s wrapper). A
   timeout returns an error so the dimension is excluded, like the file's other failures.
4. complexity_metrics.py: use it in both radon calls.
5. ip_check.py: use it in the scancode call. scancode is not installed here, so this one can
   only be tested with a stub; say so in the report. The git calls already use `--`.
6. run_validators.sh: where the FILES loop fills ALL_FILES/PY_FILES/JS_FILES/PKG_JSON_FILES/
   SH_FILES, prefix "./" to a name starting with '-' before anything else uses it (including
   `basename`). Only '-': the validators' own parsers do not expand '@'. Bash 3.2 safe. The
   filelist and golden tests must stay byte-identical for ordinary names.
7. gates/type_check.sh: pass `--` before the mypy files, and prefix "./" to names starting
   with '@'. Check whether flake8, black, isort, eslint, detect-secrets or grep in lint_check.sh
   and secret_scan.sh expand '@file'. Change them only if one does; report what you found.
8. security_scan_logic.py, exemption reason text only (no other change in this file):
   - CVE-2026-132276: "bounded by the 60 s scan timeout, which surfaces as an error, not a
     clean pass" is wrong. Say what happens: the Python scan ends at 60 s and is recorded as
     semgrep_status=error with a checklist warning; the score does not rise.
   - CVE-2026-141598: remove the parenthetical about #2728. HOS's own arguments still pass no
     --include/--exclude, and changed file names now follow `--`.
   Do not touch expiry dates, ids, versions or rulings.

NOT IN SCOPE: whether a semgrep timeout should raise the score or block. Leave that behaviour.

TESTS (each must fail when the line it covers is reverted; no leaked temp files)
- tool_path_args: ordinary, '-', '--', '@', nested ('a/-b.py' unchanged), empty list.
- Per tool, with a file named like an option. Real binary where the venv has it (bandit,
  radon, semgrep, mypy), skipping cleanly where absent; also a stubbed argv assertion for
  bandit, semgrep (Python and JS), radon cc and mi, and scancode.
- The issue's reproduction: `--output=v.js` with the JS validator. The victim file is unchanged
  and the finding in the option-named file is reported. The JS ruleset is local. Do not write a
  test that needs the network: p/django is remote, so stub semgrep for the Python validator.
- Both timeouts.
- run_validators.sh via RUN_VALIDATORS_FILELIST_ONLY: option-shaped names come out prefixed,
  ordinary names unchanged. rn_calculator then scores the file instead of dropping it.
- type_check.sh with `@a.py` holding a type error: the gate fails.
- tests/oversight/test_security_scan_exemptions.py: update the _SEMGREP_CALL_SITES pins to the
  new argv, and add an assertion that each pinned scan call passes files via tool_path_args.
  Do not loosen any other assertion.
Put new tests in the existing file for each area.

RUN: every tests/ file that names a file you changed, in parallel groups, using
scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider; then black, isort, flake8
and mypy as the gates run them on the changed Python files; and bash_check.sh on the changed
shell files. If an existing test fails, report why before changing it.

REPORT to .claudetmp/2728/coder-report.md and in your reply: files changed, the test list with
what each covers, results, anything skipped or stub-only, any deviation from this brief, and
the AGENTS.md self-flag (RISK/CONFIDENCE/BLAST RADIUS). The change is HIGH: it edits protected
gate and validator files.
```

## After the coder's report

- The worker moved the `tool_path_args` and scancode tests into `tests/oversight/test_validators_mocked.py`, to stay within the 15-file limit.
- The coder also fixed lint, format and type errors that were already in the changed files, because the gates scan whole files. Those edits change no behaviour.
- Review round 2 sent the coder three more edits: semgrep runs with `--metrics=off` and `--disable-version-check` (reliability: those network calls take a scan to 105 s on a stalled network), a failed JS scan adds a checklist item (reliability), and `run_validators.sh` refuses a `--diff` value that starts with `-` (security: `git diff --output=<path>` overwrites a file).
- Review round 3 sent one last batch. In `run_validators.sh`: `--step` accepts digits only (security: a crafted file name could run a command), `--` ends option parsing, `--diff` cannot be combined with paths, every refusal writes the CRITICAL summary, and both `git diff` listings use `-z`. In `static_analysis_js.py`: a scan timeout exits 1, so CI and the retry logic see it as a failure. unit-test supplied the tests that pin the `--diff` refusal.
- Review round 4 made four small edits: the `diff_size` file list uses the same `./` spelling, the refusal helper takes its path as an argument, the three `git diff` calls that take a ref end with `--`, and a JS scan timeout prints its reason to stderr. unit-test's second patch makes the `--step` injection test build its own audit record, so it runs in CI.
- Review round 5 (last): a tag name from `git describe` is resolved to a commit ID before it reaches `git diff` (Codex: a tag named `--output=<path>` overwrites that path), a repeated or zero-padded `--step` is refused, and a refusal removes the old summary before writing the new one.
