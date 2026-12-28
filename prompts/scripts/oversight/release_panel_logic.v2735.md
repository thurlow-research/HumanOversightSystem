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

## Round 2

Four internal reviewers approved round 1 and reported gaps. The worker sent the small ones, outside the part of `run_panel.sh` that ADR-1340 freezes, back in one batch. The rest are in #2752.

```
Issue #2735, round 2: one batch from review round 1. Branch as before, at fcba7a4fc. Same rules as
.claudetmp/2735/coder-brief.md: the same four files only, commit nothing, no other refs, smallest change.
Never edit run_panel.sh between the "# ── Chunk the diff if it exceeds the cap" block and tier render
(ADR-1340 AD-1 freezes it).

CODE
1. release_panel_logic.check_diff: also look at the patch itself. Refuse when the number of DISTINCT
   lines starting "diff --git " differs from the number of reviewed paths. With --no-renames each path has
   exactly one distinct header (a file that becomes a symlink prints its header twice). Correct the
   docstring and the shell comment so that they say what is checked.
2. The refusal messages, so an operator can act on them:
   a. A path in the patch but not in the list: the listed path used to be a file and is now a directory
      (or the reverse) with excluded files under it. Remedy: rename the directory, or cut the range at a
      newer tag. Excluding the former file's own path also clears it, but then nobody reviews its
      deletion; say so. Check all remedies you print in a scratch repo.
   b. NUL or not UTF-8: converting the file helps only if it was already UTF-8 text at the last tag.
      Otherwise the ways out are a newer tag, or the exclusion list, which removes every later change to
      that path from review until the entry is deleted.
   Keep each to a few plain sentences.
3. derive_range: refuse when the clone has replace refs (git for-each-ref refs/replace) or a grafts file
   (git rev-parse --git-path info/grafts), because git then shows substitute content under the real commit
   ID. Follow the pattern of the other internal conditions that map onto NO_TAG, right after the SHALLOW
   check (a shallow clone keeps its own reason). A failing git call refuses. Remedy: git replace -d <ref>,
   or remove the grafts file. This covers --verify too.
4. run_panel.sh, the block that loads step*-panel-context.md (outside the frozen span): do not load it in
   release mode. It describes one PR step, so in a release run it is stale guidance, and a PR could add one.
   Print one info line. Follow the file's convention of a comment that names both modes. In PR mode keep the
   behaviour, and run that python with -I so that a glob.py in the repo root is not imported.

TESTS
- Apply .claudetmp/2735/unit-test-kill.patch (4 tests). Item 1 changes what some tests may pass as the
  patch: build real patches where needed, without weakening what they pin.
- Item 1: a patch that lacks one listed path's section is refused although the name lists agree (a replace
  ref does this; or feed check_diff a shortened patch). A file that becomes a symlink passes.
- Item 2: assert the remedy text only where a wrong word would mislead (new tag, exclusion cost).
- Item 3: a replace ref; a grafts file; a failing git call; a normal repo passes; shallow keeps its reason.
- Item 4: extract the block as the other shell tests extract functions. Release mode ignores an existing
  step9-panel-context.md, PR mode loads it, and a planted glob.py is not run in PR mode.
Each must fail when its line is reverted. Do the reversion checks in a copy, in parallel (at most 4 processes,
each with its own TMPDIR and HOS_TMP_DIR), and keep each command near a minute.

RUN and REPORT as in the first brief; append the report to .claudetmp/2735/coder-report.md under "Round 2".
```

The worker then tried the two remedies the coder had not run (exclude the former file's path, and a newer tag) in a scratch repo. Both cleared the refusal.

## Round 3

Three reviewers found that `run_release_panel.sh` never printed the new remedies. The coder's brief:

```
Issue #2735, round 3: one small fix from review round 2. Branch as before, at 7a8c1c2d8. Same rules as
.claudetmp/2735/coder-brief.md, but the files are: scripts/run_release_panel.sh,
scripts/oversight/release_panel_logic.py, tests/oversight/test_release_panel_logic.py,
tests/oversight/test_release_panel_shell.py. Commit nothing. Change nothing else.

1. run_release_panel.sh, both NO_TAG branches (execute and verify): print the remediation when there is one,
   the way the SHALLOW branch does. Three reviewers found that the new replace-ref and grafts remedies are
   set but never shown. err uses `echo -e`: a ref name reaches it now, so make sure that no escape in a ref
   name is expanded (derive_range already doubles backslashes for file names; git refuses control characters
   and backslashes in ref names, so check whether anything is needed and say what you found).
2. release_panel_logic._history_override: print `git update-ref -d refs/replace/<name>`, because
   `git replace -d` fails for a ref that is not named by an object ID.
3. check_diff, the NUL/UTF-8 message: add that the exclusion list is meant for generated, appended or
   archival files, so any other file needs a maintainer's decision first. Keep it to one short sentence.

TESTS: run run_release_panel.sh for real in a temp repo with a replace ref, in both modes: exit 3, the reason and
the remedy are both printed, and running the printed command clears the refusal. The existing newline-name
refusal now prints its remedy too: assert that once. Add the one-case test for more file sections than
reviewed paths (the header check must be `!=`, not `<`). Each must fail when its line is reverted.

RUN and REPORT as before, appended to .claudetmp/2735/coder-report.md under "Round 3".
```

The coder also quotes the ref name in the printed command (`shlex.quote`), because git accepts `;` and `$` in ref names.

## Round 4

The second review (Codex, high, CWE-15 and CWE-367) showed that the replace-ref refusal could be avoided, and four reviewers that its printed remedy could delete a branch. The worker replaced the refusal with git's own switch. The coder's brief:

```
Issue #2735, round 4: the second review's findings. Branch as before, at bb453c5a0. Same rules as
.claudetmp/2735/coder-brief.md; files: scripts/run_release_panel.sh (only if needed), scripts/run_panel.sh,
scripts/oversight/release_panel_logic.py, tests/oversight/test_release_panel_logic.py,
tests/oversight/test_release_panel_shell.py. Commit nothing. Smallest change. Do not touch the frozen span.

BACKGROUND (worker; checked in a scratch repo with git 2.53)
- Codex, high (CWE-15, CWE-367): the replace-ref refusal looks only at refs/replace. GIT_REPLACE_REF_BASE moves
  that namespace, and a ref created after the check is missed. In both cases git shows substitute content.
- GIT_NO_REPLACE_OBJECTS=1 makes git show the real content in both cases, also for a replaced commit. This hides
  nothing: the reviewers see what the commit really holds.
- The refusal's printed remedy deletes a branch when the replace ref is a symbolic ref.

CODE
1. Drop the replace-ref half of _history_override, with its remedy, shlex.quote and import. Keep the grafts half
   (grafts change which tag is reachable; `git rev-parse --git-path info/grafts` already follows GIT_GRAFT_FILE).
   Rename or simplify the function to match what is left.
2. Instead, every git call in release mode ignores replacement objects: set GIT_NO_REPLACE_OBJECTS=1 in the
   environment that run_git gives its subprocess, and export it in run_panel.sh's release branch before the first
   git call there, so that the validators and ip_check started later inherit it. Check whether
   run_release_panel.sh itself calls git; if it does, cover that too. PR mode is unchanged.
3. panel_fetch_diff, release branch: die unless the working directory is the repository root
   (git rev-parse --show-prefix prints nothing there; a failing call dies too). All paths in release mode are
   relative to the root, and git reads pathspecs relative to the working directory. Say so in the message.
   This answers agy's two findings about subdirectories.
4. changed_files: `paths=[]` returns [] instead of every change. Keep check_diff's own empty-list refusal.

TESTS
- Replace ref on a blob and on the head commit, a ref under another namespace with GIT_REPLACE_REF_BASE set, and a
  ref created after the range was pinned: pr.diff holds the real content, and derive_range gives the real list and
  is not refused. Remove the tests that pinned the refusal and its remedy. Keep the remediation tests for the
  newline name and for grafts, including one run of the real run_release_panel.sh that prints a remedy in each mode.
- GIT_GRAFT_FILE pointing at a file: refused.
- From a subdirectory: refused with that message. `paths=[]` returns [].
Each must fail when its line is reverted.

RUN and REPORT as before, appended to .claudetmp/2735/coder-report.md under "Round 4".
```

## Round 5

Codex's remaining high (CWE-367) was a grafts file planted after the check. The same approach as round 4 closes it, and two reviewers' forged commit-graph. The coder's brief:

```
Issue #2735, round 5, the last one: Codex's remaining high and two reviewer NITs. Branch as before, at a0640a00a.
Same rules as .claudetmp/2735/coder-brief.md; files: scripts/run_panel.sh,
scripts/oversight/release_panel_logic.py, tests/oversight/test_release_panel_logic.py,
tests/oversight/test_release_panel_shell.py. Commit nothing. Smallest change. Do not touch the frozen span.

BACKGROUND (worker; checked in a scratch repo with git 2.53)
- Codex, high (CWE-367): a grafts file created after _grafts_refusal has looked, and before `git describe`, still
  changes which tag is found. GIT_GRAFT_FILE=/dev/null makes git ignore grafts, and overrides a caller's value.
- Two reviewers: git trusts .git/objects/info/commit-graph, and a forged one makes `git diff` show another tree under
  the real commit ID. `git -c core.commitGraph=false` shows the real one.
- The repository-root check passes inside .git, where --show-prefix prints nothing too.

CODE
1. release_panel_logic: remove _grafts_refusal and its use. run_git sets GIT_GRAFT_FILE to os.devnull beside
   GIT_NO_REPLACE_OBJECTS, and runs git with core.commitGraph=false. One comment for all three: git must read the real
   commits, whatever the clone's local state says.
2. run_panel.sh, release branch of panel_fetch_diff: export GIT_GRAFT_FILE=/dev/null beside the existing export, and
   run the release `git diff` with -c core.commitGraph=false. Update the comment.
3. The root check also requires `git rev-parse --is-inside-work-tree` to print true. Keep it readable.
4. Wrap the over-long docstring line in changed_files ("so an empty `paths` selects none...").
Keep the remediation lines in run_release_panel.sh: the newline-name refusal uses them.

TESTS
- A grafts file in the clone, and GIT_GRAFT_FILE set by the caller, both leading to a nearer unrelated tag: derive_range
  still finds the real tag and list. Replace the refusal tests for grafts with these. The real run_release_panel.sh keeps
  one remedy test per mode, through the newline name.
- A forged commit-graph (replace the HEAD tree ID inside the file by the tag's tree ID, then fix the trailing SHA-1):
  derive_range gives the real list and pr.diff the real content.
- Inside .git: refused.
Each must fail when its line is reverted.

RUN and REPORT as before, appended to .claudetmp/2735/coder-report.md under "Round 5".
```

The worker also asked the coder to keep git's grafts deprecation hint away from the operator.

## Round 6

The one extra round the human-proxy allowed (ruling `2735 A` on #2735): the Bandit line, and Codex's high about a symlinked context file (CWE-59). The coder's brief:

```
Issue #2735, round 6: the one extra round the human-proxy allowed (ruling `2735 A`). Two fixes and nothing else.
Branch: the one checked out now, at 37b014f9d. Same rules as .claudetmp/2735/coder-brief.md.
Files: scripts/run_panel.sh, tests/oversight/test_release_panel_logic.py, tests/oversight/test_release_panel_shell.py.
Commit nothing. Smallest change. Do not touch the frozen span.

CODE
1. tests/oversight/test_release_panel_logic.py, _forge_commit_graph: hashlib.sha1(body, usedforsecurity=False). The
   checksum is part of git's file format. Do not exclude the file or lower the gate.
2. scripts/run_panel.sh, PR branch of the panel-context block (HANDOFF_FILE): when a context file was found, die if
   .claudetmp, .claudetmp/oversight or the file itself is a symlink (-L), before the -f test and before anything reads
   it, also with --dry-run. The message names the path that is the link and says to replace it with a real file or
   folder. Reason for the comment: a PR can commit a link, and the panel would send the linked file to the outside
   vendors. A link that stays inside the clone is refused too, because it could name a local settings file or a
   handoff file. Release mode is unchanged: it never loads the file.

TESTS (test_release_panel_shell.py, through _load_context; extend it as little as possible)
- The context file is a link to a file outside the clone: refused, and the linked text is not in the output.
- The context file is a link to a file inside the clone: the same.
- .claudetmp/oversight is a link to a folder, and .claudetmp is a link to a folder: refused, one case each.
- A dangling link: refused, not reported as "no context".
- The existing test that a regular file loads must still pass.
Each refusal test must fail when its own path is removed from the check.

RUN: the two release panel test files; scripts/oversight/gates lint, type, portability and bash checks on the three
files; bandit on test_release_panel_logic.py through the security gate. REPORT: append to
.claudetmp/2735/coder-report.md under "Round 6": what changed, results, reversions tried, deviations, self-flag.
```
