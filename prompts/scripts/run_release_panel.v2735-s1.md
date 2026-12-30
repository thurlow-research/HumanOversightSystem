# Prompt Artifact — release panel: safe run folder and no unread verdict (#2735, slice S1)

| Field | Value |
|---|---|
| **Generated file** | `scripts/run_release_panel.sh`, `scripts/run_panel.sh`, `tests/oversight/test_release_panel_shell.py`, `scripts/oversight/release_panel_logic.py`, `bootstrap/get_app_token.sh`, `tests/automation/test_get_app_token_identity.py` |
| **Description** | Slice S1 of `docs/v0.7.0/TECHNICAL-DESIGN-2735-panel-inputs.md`: the release run folder moves to the git folder, release mode takes no sample, a failed `compose` is never read as a verdict, and the runner sets its own working directory. After review: Python files planted in the checkout are not loaded in three places on the path of a release run |
| **Date** | 2026-12-29 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (release gate) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Build slice S1 of docs/v0.7.0/TECHNICAL-DESIGN-2735-panel-inputs.md (merged in PR #2761). The
branch worker-2735-release-run-folder-261229182001-19024 is checked out, cut from origin/main
12aa4093d. Do not switch branches, stash, or check out other refs. Commit nothing.
Tier HIGH: this is a release gate.

Read first: that design (all of it; S1 is D2, D6, D7, section 4 "run_panel.sh" row S1 and
"run_release_panel.sh", section 6 row S1, section 7 "S1"), and ADR-1340 AD-1 carve-out (d), AD-4
and AD-6 in docs/v0.7.0/ADR-1340-release-panel.md. The design decides. If the code cannot follow
it, stop and report; do not redesign.

Change ONLY: scripts/run_release_panel.sh, scripts/run_panel.sh,
tests/oversight/test_release_panel_shell.py. Change release_panel_logic.py only if the NO_TAG
remedy (item 6) cannot be printed without it, and say so. No document edits.
Make the smallest change that does the job. Do not start any part of S2 (no prepare subcommand, no
git exports, no change to panel_fetch_diff or to the frozen span) and nothing from #2760.

run_release_panel.sh
1. Change to the repository root right after the arguments are read, in both modes (D7).
2. Item 50 of #2752: exit 1 with a message when git is missing or the runner's own clone is not a
   git repository, in both modes, before the range is derived.
3. Run folder (D2), after the range is derived: the common git folder from
   `git rev-parse --path-format=absolute --git-common-dir`; then hos, hos/panel and
   hos/panel/release, each level finished before the next one starts: create if missing with
   mkdir -p for that one level under umask 077 (for that command only), refuse a link, a
   non-folder or a folder the operator does not own (-L, -d, -O), chmod go-w. Then
   `mktemp -d` with the template <head_sha>-<ts>.XXXXXX. Then write range.json.
   Any failure, the write of range.json included: a message, reason run-dir-failed, exit 5, and
   run_panel.sh is never started. No failure may leave through set -e without that reason.
4. Export the absolute path as PANEL_RUN_DIR, as today.
5. compose (D6): go on only for exit 0 with result PASS, or exit 6 with a non-empty result that is
   not PASS. Everything else, a verdict file that is missing, empty, not JSON or has no result
   included, is compose-failed: exit 5, nothing printed from the files, nothing posted. A failing
   jq must lead to that reason and not end the script through set -e. The check and its tests exist
   at commit 3afc8df88 (git show 3afc8df88:<path>); reuse them, but not run-dir-exists or
   mkdir -m 700.
6. Print the remedy for NO_TAG as for SHALLOW, in both modes.
7. Update the exit-code text in the header: exit 5 gains run-dir-failed and compose-failed. Numbers
   stay. --help prints a fixed line range of the header: keep that range right.

run_panel.sh
8. Release mode: PANEL_RUN_DIR is required and must be an existing folder; otherwise die with a
   clear message. PR mode keeps its folder name and its mkdir -p, byte for byte.
9. Release mode takes no sample: no salt, no sample log, whatever flags were passed. The sqc field
   of panel-release.json keeps its shape with sampled false and rate 0. PR mode does not change.
   Correct any comment that the change makes untrue.

Tests (tests/oversight/test_release_panel_shell.py)
10. Every S1 test in section 7. Each one marked (R) must fail when its fix is reverted: prove it by
    reverting in a scratch copy under mktemp -d, never in this tree, and report the result per test.
    No test may start a real vendor CLI (put stubs first on PATH, also for claude, agy, codex, gh)
    or reach the network. TMPDIR points inside the test folder. The tests must pass when the suite
    runs as any user except root, and with any umask.
    Prefer parametrized tests over copies. Keep each test fast; report the slowest.

Then run that test file, tests/oversight/test_release_panel_logic.py and test_panel_logic.py with
scripts/oversight/.venv/bin/python, bash -n and shellcheck on both scripts, and
scripts/oversight/run_gates.sh on the changed files if it can run on uncommitted ones.

Report: what changed per file with line numbers, the self-flag block from AGENTS.md
(RISK / CONFIDENCE / BLAST RADIUS / CHANGE CLASS), the reversion result for each (R) test, anything
in the design you could not follow, and anything you noticed and left alone.
```

## Changes after the first draft

1. The first build was committed as it came back from the coder.
2. After the first review round, two agents each made one change:
   - `coder`: "Drop `2>&1` at line 112, so git's own message (for example dubious ownership) reaches stderr. Change nothing else."
   - `unit-test`: "Add your three proposed tests (a run-folder step that works but reports failure, a `jq` read that fails for each verdict field, PR mode still takes and logs its sample). In the old-git case, assert that `git 2.31` is in stderr. Keep the module docstring true." They kill the ten mutants that the first tests let through.
3. After the overseer's review of PR #2763, ruling B (comment of 2026-12-29T22:16:56Z on that PR) asked for one more fix. The worker dispatched `coder` with this brief (shortened):

```
Fix finding sr-codex-638644f3 (CWE-427): python3 -c puts the working directory first on the import
path, so a json.py at the repository root is loaded by bootstrap/get_app_token.sh while it handles
the App token. Change ONLY that script and tests/automation/test_get_app_token_identity.py.
- Run all five inline Python calls with python3 -I -c. One short comment. No new checks.
- Plant a json.py and an os.py in the working directory that record being loaded. The run must
  succeed with the right exports and no record. If os.py is never loaded by the first call even
  without -I, add a case that tells the difference.
- The tests must fail when -I is dropped from any single call. Prove it in a scratch copy.
- The normal path with stubbed responses must assert GH_TOKEN and the expiry. No real key or token.
```

The same ruling leaves the context-file search in `run_panel.sh` (sr-codex-76138da5) to slice S3 of #2760.
4. The reviews of that fix found the same fault in two more places. Ruling `2763 A` (comment of 2026-12-29T23:09:16Z on #2735) asked for both fixes here. The worker dispatched `coder` with this brief (shortened):

```
Fix two places where a planted Python file is loaded (CWE-427). Change ONLY scripts/run_panel.sh,
scripts/oversight/release_panel_logic.py and tests/oversight/test_release_panel_shell.py.
1. run_panel.sh, about line 391: start the inline Python with python3 -I -. What it searches for
   and accepts stays the same. Leave lines 814 and 853 alone (PR mode, owned by #2760).
2. release_panel_logic.py, about line 47: sys.path.append instead of insert(0, ...). The import of
   scripts.framework.require_human_approval must still find this repository's copy. If another
   installed package named scripts would now win, stop with a clear error and a non-zero exit, and
   do not use that package. Cover a package without scripts.framework too: no bare traceback.
3. Tests: a planted glob.py and re.py in a release run; a planted shutil.py for derive-range and
   verify, with real copies of the files; another scripts package, with and without the matcher.
   Each must fail when its fix is reverted. Prove it in a scratch copy.
```
