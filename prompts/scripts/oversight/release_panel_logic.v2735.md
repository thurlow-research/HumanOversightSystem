# Prompt Artifact — release panel: show every changed path, or refuse (#2735)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/release_panel_logic.py`, `scripts/run_panel.sh`, and their tests |
| **Description** | Stop the release panel from counting a change as reviewed when the reviewers did not see it: hidden submodule changes, NUL and non-UTF-8 content, and excluded files under a path that became a directory |
| **Date** | 2026-12-28 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (release gate) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2735 (follow-up to #2730): the release panel can leave changes out of what the reviewers
see while its verdict counts them as reviewed. The branch worker-2735-release-panel-submodule-binary-*
is checked out, cut from origin/main 88ec231ef. Do not switch branches, stash, or check out other
refs. Commit nothing. Tier HIGH: this is a release gate.

Change ONLY these files: scripts/oversight/release_panel_logic.py, scripts/run_panel.sh,
tests/oversight/test_release_panel_logic.py, tests/oversight/test_release_panel_shell.py.
scripts/oversight/run_validators.sh is off limits: open PR #2749 changes it.
Make the smallest change that does the job. In a gate, refuse input; never delete or rewrite it.
If something needs a redesign, stop and report.

BACKGROUND (worker, 2026-12-28; each reproduced in a scratch repo with git 2.53)
- `ignore = all` in a committed .gitmodules hides a changed submodule pointer from `git diff` and
  from `git diff-tree`, so from both the file list and the patch.
- diff.submodule=log in local config replaces the submodule patch with a one-line summary that has
  no "diff --git" header. color.diff=always colours the patch, so the added-line count is 0.
- When file `foo` becomes a directory, the pathspec `foo` also matches foo/<everything>, so files on
  the exclusion list reach the reviewers and the verdict does not list them.
- The shell drops NUL bytes at $(cat "$2") in build_review_prompt, and the file still counts as
  reviewed. `codex exec` refuses input that is not UTF-8, but only after other reviews have run.
- files_reviewed goes to jq as one argument; Linux allows 128 KiB for one argument.

CODE
1. release_panel_logic.changed_files: add --ignore-submodules=none. Say why in the docstring. The
   docstring also claims "Byte-identical semantics to run_review_chain.sh:135". That is false (that
   script passes neither --no-renames nor this flag): correct it.
2. run_panel.sh, panel_fetch_diff, release branch: add --ignore-submodules=none --submodule=short
   --no-color to the `git diff`. Check `git help config` for other diff.* settings that could remove
   or rewrite changed lines or the "diff --git" headers in this patch (diff.noprefix,
   diff.mnemonicPrefix, diff.wordRegex, diff.orderFile, ...). Pin only those that change what a
   reviewer sees or break chunk-diff, and report what you checked for each.
3. New subcommand `check-diff` in release_panel_logic.py, called once by panel_fetch_diff after
   the existing empty-file check and before anything reaches a reviewer. All logic in Python; the
   shell only launches it and dies on a non-zero exit. It refuses when
   a. the paths in the patch are not exactly the reviewed list. Get the patch's paths by asking git
      for the names with the same range, flags and literal pathspecs (extend changed_files with an
      optional path list, through run_git), not by parsing patch text. Name the paths that differ.
   b. the diff file holds a NUL byte or is not valid UTF-8. Read bytes. Name every offending file by
      its "diff --git" header line. Content lines in a patch always start with '+', '-', ' ' or '\',
      so a line starting with "diff --git " is always a header.
   Print the reason on stderr with names through ascii(), so a name cannot emit terminal escapes.
   For (b) the message says what to do: the file cannot be shown to the text reviewers; convert it to
   UTF-8 text, or add its path to scripts/oversight/release_panel_exclusions.txt in a reviewed
   change, which the verdict then discloses. The second route also covers a file that was binary at
   the last tag. Do NOT describe a binary to the reviewers and count it as reviewed.
   A git failure or an unreadable file is a refusal too, never a pass.
   The reviewed list must come from reviewed-files.txt or range_json, not from argv.
4. run_panel.sh, end of release mode: pass files_reviewed to jq through a file, not an argument.
   $RUN_DIR/reviewed-files.txt already exists. panel-release.json must keep the same content.

Leave PR mode unchanged.

TESTS (each must fail when the line it covers is reverted; no network; no leaked temp files)
- Submodule: a repo with `ignore = all` committed and a moved pointer (git update-index --cacheinfo
  160000,<sha>,<path>; no clone needed). The path is in derive_range's reviewed list and pr.diff has
  both "Subproject commit" lines. Repeat with diff.submodule=log and diff.ignoreSubmodules=all.
- color.diff=always: no escape byte in pr.diff, and the added-line count expression works.
- file replaced by a directory that holds an excluded file: refused, and the message names it.
  The same change with nothing excluded passes.
- NUL in otherwise valid UTF-8; Latin-1 text; a binary file whose content is only on the deleted
  side; a non-ASCII UTF-8 file, which must pass. With one good and one bad file, only the bad one is
  named. A file with a line that starts "+diff --git" or "diff --git" in its content is attributed
  to the right file.
- test_release_diff_of_a_binary_file_passes_through_chunk_diff pins the old behaviour. Turn it into
  the refusal, but keep a chunk-diff check on raw bytes (feed chunk-diff the bytes directly).
- files_reviewed over 128 KiB: the JSON is written and equals the reviewed list. Run the real lines
  from the script, not a copy of them.
- Add unit-test's case from the issue: ["a.py", "c.py"] with id "swapped-file" in
  test_the_panel_must_report_exactly_the_reviewed_list.
- The existing test in test_release_panel_logic.py that creates a file whose name is not UTF-8 fails
  on macOS: skip it only where the filesystem refuses the name.

RUN: every tests/ file that names a file you changed, at most 4 processes, each with its own TMPDIR
and HOS_TMP_DIR, using scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider; black,
isort, flake8 and mypy as the gates run them; scripts/oversight/gates/bash_check.sh on the shell file.
Do the reversion checks in a copy of the repo, not in place. If an existing test fails, report why
before changing it. Never call a real vendor CLI.

REPORT to .claudetmp/2735/coder-report.md and in your reply: files changed, the tests and what each
covers, results, anything skipped, any deviation, what you found for item 2, and the AGENTS.md
self-flag (RISK/CONFIDENCE/BLAST RADIUS).
```

## After the coder's report

- The worker accepted one addition: `--no-relative` in `changed_files`. With `diff.relative=true`, a run from a subdirectory silently lost every changed file outside it.
- The worker chose refusal over the issue's suggestion for item 10 (name a binary in the prompt). Naming a file the reviewers cannot read, and counting it as reviewed, would be a false claim. The way past the refusal is a reviewed change to `release_panel_exclusions.txt`, which the verdict discloses.
- Left out: the shared validator summary path (issue item 3), because open PR #2749 changes `run_validators.sh`; and the triage prompt, which is still one command argument.
