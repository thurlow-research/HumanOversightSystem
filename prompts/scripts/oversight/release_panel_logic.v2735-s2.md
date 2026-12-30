# Prompt Artifact — release panel: one process makes, checks and splits the diff (#2735, slice S2)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/release_panel_logic.py`, `scripts/oversight/panel_logic.py`, `scripts/run_panel.sh`, `tests/oversight/test_release_panel_logic.py`, `tests/oversight/test_release_panel_shell.py` |
| **Description** | Slice S2 of `docs/v0.7.0/TECHNICAL-DESIGN-2735-panel-inputs.md`: a new `prepare` subcommand derives the range, makes the patch, checks it and splits the same bytes; git reads the real objects; the file list reaches `jq` as a file |
| **Date** | 2026-12-30 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (release gate) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Build slice S2 of docs/v0.7.0/TECHNICAL-DESIGN-2735-panel-inputs.md (merged in PR #2761). The
branch worker-2735-release-panel-prepare-261230053502-14603 is checked out, cut from origin/main
dba64dd0b, which contains S1. Do not switch branches, stash, or check out other refs. Commit
nothing. Tier HIGH: this is a release gate.

Read first: that design (all of it; S2 is D1, D5, section 4 "prepare", "Two contracts that S2 must
keep" and the S2 rows of "run_panel.sh", section 6 row S2, section 7 "S2"), and ADR-1340 AD-1
carve-outs (c) and (d) in docs/v0.7.0/ADR-1340-release-panel.md. The design decides. If the code
cannot follow it, stop and report; do not redesign.

Reuse code and tests from commit 3afc8df88594cb8d60ee1cf96bd56cbfc1963497 (git show <sha>:<path>):
run_git, changed_files with `paths`, release_patch, _unshowable_sections, the checks of check_diff
and their messages, --rawfile, and the tests for them. NOT: the patch and check-diff subcommands,
the second patch and byte comparison, the run-from-root refusal, read-context and everything about
the context file, run-dir-exists, mkdir -m 700, and any older line that S1 has since changed
(imports, sampling, run folder).

Change ONLY: scripts/oversight/release_panel_logic.py, scripts/oversight/panel_logic.py,
scripts/run_panel.sh, and their tests under tests/oversight/. No document edits. Make the smallest
change that does the job. Nothing from #2760.

release_panel_logic.py
1. run_git, changed_files and release_patch exactly as in the options table of section 4, with
   three recorded corrections (#2752):
   - item 52: GIT_GRAFT_FILE=/dev/null/none in run_git too, the same value as in run_panel.sh;
   - item 53: keep the surrogateescape decoding and the unstripped output for the patch, so its
     bytes are git's bytes; test with CRLF, trailing blank lines and invalid UTF-8;
   - item 54: --no-relative in release_patch as well, with a test from a subfolder with
     diff.relative=true.
2. New subcommand prepare, as specified (steps 1 to 5). Import chunk_diff and the new write
   function through the already verified `scripts` package (scripts.oversight.panel_logic), so that
   the check above the existing import covers it. No copy of the splitter.
   - Keep the present meaning of the refusals: a range that is refused says why; HEAD or the tag
     moved after the pin says that the derived range differs from the pinned range, with both.
   - Every refusal: exit code not 0, a reason on stderr that starts with "release-panel: prepare:",
     no traceback, and nothing written. That includes a missing exclusion list, a bad --cap, an
     --out-dir that is not a folder, UnsplittableError and an OSError.
   - The "already exists" check uses os.path.lexists, for reviewed-files.txt, pr.diff and chunks
     (item 49). Do it before anything is written.
   - The bytes that are checked are the bytes that are split and written: one value in memory.
   - The manifest is written last.
3. compose_verdict already compares the file list by name and order. Do not change it.

panel_logic.py
4. Move the write loop of _run_chunk_diff into one function that both commands call. chunk-diff
   behaves exactly as before: messages, exit codes, clean-up.

run_panel.sh
5. Export GIT_NO_REPLACE_OBJECTS=1 and GIT_GRAFT_FILE=/dev/null/none in both modes, before the
   first command that can start git (gh does too).
6. panel_fetch_diff, release branch: one call of prepare with the pinned range, the exclusion list,
   $CAP and $RUN_DIR; `|| die`. Then fill REVIEWED and CHANGED_FILES from reviewed-files.txt. The
   derive-range call, its comparison in shell and the direct git diff go away. Keep the #1340 C5
   reason in the comment, shortened. An empty list still dies.
7. panel_chunk_diff, defined outside the frozen span (before the "Chunk the diff if it exceeds the
   cap" anchor), called at the place of the present chunk-diff line. PR mode: the present command
   with its present die, byte for byte. Release mode: die if chunks/chunk-manifest.json is missing.
   Nothing else inside the span changes.
8. The verdict write passes the file list with --rawfile from reviewed-files.txt.
9. Correct every comment that the change makes untrue, and no others.

Tests
10. Every S2 test in section 7. Each one marked (R) must fail when its fix is reverted: prove it in
    a scratch copy under mktemp -d, never in this tree, and report the result per test. Existing
    tests that ran the old release branch move to the new behaviour; do not drop a case. The test
    that let a binary file through becomes a refusal, and the raw-bytes test of chunk-diff stays.
    No test may start a real vendor CLI or reach the network. TMPDIR points inside the test folder.
    Prefer parametrized tests over copies. Keep each test fast; report the slowest.

Then run the test files that name these scripts (git grep -l under tests/), with
scripts/oversight/.venv/bin/python -m pytest, and bash -n on run_panel.sh.

Report: what changed per file with line numbers, the self-flag block from AGENTS.md
(RISK / CONFIDENCE / BLAST RADIUS / CHANGE CLASS), the reversion result for each (R) test, anything
in the design you could not follow, and anything you noticed and left alone.
```

## Changes after the first draft

1. The first build was committed as it came back from the coder.
2. After the first review round, in which every lane approved, `unit-test` wrote tests for the six mutants that survived. The worker then dispatched `coder` with one batch of small fixes (shortened):

```
Change ONLY release_panel_logic.py and the two release panel test files. Apply unit-test's patch.
1. A refusal never has an empty reason: use the exception's class name.
2. prepare refuses an empty --out-dir.
3. run_git removes GIT_DIFF_OPTS, which overrides --unified=3.
4. When git fails with nothing on stderr, the reason names git's exit code.
5. The chunks folder is created before the try block, so the clean-up deletes only own files.
6. A refused range also prints its remedy.
7. Show a refused file name without doubled backslashes, if that takes one simple line.
8. Correct four untrue comments.
One test for each of 1 to 6, which fails when its fix is reverted.
```
3. The second review (agy and Codex) of that version led to one more brief for `coder` (shortened):

```
Change ONLY release_panel_logic.py and its test file.
1. prepare resolves the repository root with git rev-parse --show-toplevel and works from there,
   so that it also works from a subfolder. Outside a work tree it refuses with git's reason.
2. prepare creates reviewed-files.txt and pr.diff exclusively (mode "xb"), and its clean-up
   removes only files that this call created.
3. Correct the module docstring: compose writes files too.
Tests for 1 and 2, each of which fails when its fix is reverted.
```

Two high findings of Codex about the parts being changed after the split got no fix: the design
lists them as open (sections 1 and 5) and says not to answer them with another check (section 6).
