# Technical design: the release panel makes its own inputs (#2735)

**Status:** revision 9: revision 8 with one text correction, under the human-proxy's decision of 2026-12-29 14:05Z on PR #2761. It corrects the run folder's parents, git's graft hint and two contracts that were only named (#2752 items 46 to 48), and names items 49 and 50. Approved by the architect, 2026-12-29.
**Scope:** Design 1, the release run: slices S1 and S2. Design 2 is #2760: PR mode and what the panel trusts (slices S0, S0b, S3 and S4, and the required limits for #2752 item 6).
**Trigger:** design review after two overseer bounces (#2209 ruling, 2026-12-26): PR #2753 at `d69d61dc6` and PR #2759 at `3afc8df88`.
**Question:** "What in our design should we reconsider?"
**Redesign count:** 1 of 2, inherited by both designs.
**Amends:** ADR-1340 AD-1, AD-3, AD-4 and AD-6, and TECHNICAL-DESIGN-1340 (section 8).
**Order:** S1, then S2. Code starts after this design PR has merged.
**Numbering:** decisions and slices keep the numbers of revision 6. The missing ones (D3, D8, D9, S0, S0b, S3, S4) belong to #2760.

**Safe to land before Design 2:** nothing on `main` gets worse (section 6).

## What this design does not fix

- **The panel's own code and exclusion list (high: Codex, `security-reviewer` and the architect; CWE-345, CWE-427).** Until #2760 is built, a merged PR that no human approved can still change the panel's scripts, its validators and its exclusion list. A list that names itself and another file hides both from the reviewers, and `--verify` still says PASS. Fresh clones don't help, because the change is in the candidate.
- **Validators can change the parts (same finding).** They run after the parts are written and before the parts are read. An edited validator could change the parts, or the script that writes the verdict.
- **Panel code merged before S0** had only the normal review. High (Codex), medium (architect). In revision 6, S0 came first. Now S1 and S2 are themselves such code, so ScottThurlow's acceptance (section 6, point 5) covers them too.
- **The release run can still load an unrelated step's context file.** `run_panel.sh` searches `.claudetmp/oversight` in both modes, takes the highest step number and follows links. A fresh clone has no such file unless a merged PR force-added one. That file could then steer the reviewers (CWE-345), or link to a local file that goes to the vendors (CWE-59). Both are rated high. S3 (#2760) removes the search.
- **A PASS after an empty or lost review** (#2752 items 1, 2 and 5, high). Item 2 includes this case: if the findings of one part are longer than one `jq` argument may be (128 KiB on Linux), or are not a list, `run_panel.sh` drops them without a word, keeps the earlier ones and still counts the part as completed.
- **The reviewer CLIs are unrestricted** (#2752 item 6). They run as the operator's account. Item 6 is high in both modes. One part of it is that they can read local files, which the panel may then post (CWE-200): high (Codex); architect: medium in release mode, high in PR mode.
- **PR mode keeps its open highs.** Section 5 lists them.

**Warning, in force now: don't run the PR panel on a PR from someone you don't trust.** It stays for as long as any reviewer in the panel can read a login or settings file with a token, unless ScottThurlow rules otherwise (#2760).

**So these two slices don't make a real release panel ready.** Section 6 lists everything that must land first.

## 1. Answer: redesign

### Why it bounced

| Bounce | Finding | What the previous round had done |
|---|---|---|
| #2753, F1 (high) | The PR-mode context file is tested for links, then opened again by path. | Added link tests to a file found by searching the checkout. |
| #2759, F1 (high) | The release diff is checked, then opened again by path to be split. The run folder's parent can be a link. | Added a second program that checked the diff file, then compared it byte for byte. |
| Both, F2 | The PR body itself reported open Codex highs. | Followed the rulings, which said to open the PR with the highs disclosed. |

### Shared cause

**The panel picks up its inputs from places in the checkout that it does not control, then adds checks to decide whether to trust them.** Each check left a way around it, and the next review found it. PR mode and release mode are also separate problems that shared one PR of about 2,100 added lines.

### The new rule for the release run

1. **Make an input instead of finding it.** One process makes, checks and splits the release diff in memory.
2. **Keep the run folder where no branch can put anything.** That is `.git/hos/panel/`: git refuses any path under `.git` in a commit.

## 2. Threat model

| Who | What they can do | Position in the release run |
|---|---|---|
| **Author of merged code in the release range** | Choose file names, attributes, `.gitmodules` and content in the diff. | **In scope** for hiding changes from the reviewers. |
| **The same author, changing the panel itself** | Change the panel's scripts or its exclusion list. | **Open,** #2760. |
| **Another account on the machine** | Create files in shared folders such as `/tmp`. | **In scope.** The release run folder isn't there. |
| **Leftovers of an earlier run** | Leave a stale verdict. | **In scope** (a fault, not an attacker). |
| **The operator's own account, or anyone who can write to the clone** | Edit `scripts/run_panel.sh`, git's object store, `PATH` or the vendor CLIs. | **Out of scope.** No check inside the script can hold against someone who can edit the script. |
| **A reviewer CLI steered by text in the diff** | Runs as the operator's account, so it has the powers in the row above. | **Open,** #2752 item 6. |

The "can edit the script" argument is used in two places only, and never to skip something cheap: files inside the run folder are opened by path after they are written, and `GIT_INDEX_FILE`, `GIT_DIR` and `TMPDIR` come from the operator's own shell.

## 3. Decisions

**D1. One process prepares the release input.** A new subcommand derives the range, makes the patch, checks it and splits it. The bytes it checks are the bytes it splits: they are one value in memory. It replaces the separate `chunk-diff` run in release mode, and the `patch` and `check-diff` subcommands that `3afc8df88` added. The byte comparison is dropped, because it only existed to check a file passed between two programs.

**D2. The release run folder lives in `<git-common-dir>/hos/panel/release/`.** `git rev-parse --path-format=absolute --git-common-dir` names the first part, also from a linked worktree. Without `--path-format=absolute` git may answer `.git` or `../.git`, which breaks after a change of folder. HOS already keeps branch ownership records in `<git-common-dir>/hos/` for the same reason. PR mode's files stay in `.ai-local/panel` until S4 (#2760).

- **Parents:** `hos`, `hos/panel` and `hos/panel/release` under the git folder, in that order. Other HOS tools also create `hos`, so it may already exist with any mode. The runner finishes each level before it starts the next, because someone who can write to a folder can replace what is in it:
  1. Create it if it is missing, with `mkdir -p` for that one level, under `umask 077`. The umask applies to this command only.
  2. Stop if it is a link, isn't a folder, or doesn't belong to the operator (`-L`, `-d` and `-O` in bash).
  3. Take write permission away from everyone else with `chmod go-w`, and go on. Stop if that fails.
- **Name:** then `mktemp -d` in the last one, `<head_sha>-<ts>.XXXXXX`. Mode 700 comes from `mktemp`, whatever the umask.
- **Failure:** if `git rev-parse`, a step above, `mktemp` or the write of `range.json` into the new folder fails, the runner stops with `run-dir-failed`, before the panel starts.
- **No archive step.** The run folder stays where it was made.
- **Release mode keeps no state.** It turns sampling off, so it needs neither the salt nor the log. The adversary pass always runs in release mode, so sampling had no effect there. ADR-1340 AD-6 allowed it but didn't require it. The `sqc` field keeps its shape, with `sampled` false and `rate` 0.
- **Cost:** the folders hold the full diff and the raw reviewer output. They pile up until someone deletes them, as today. `git clean` no longer removes them.
- **Killed run:** TERM to the runner alone leaves the panel running to its end, as on `main`. It pays for the calls but posts nothing and writes only in its own folder and the advisory notes. Ctrl-C stops both. NIT, open, #2752 item 41.

**Still in the checkout, and still open:** the validators' `summary.json` (#2735 item 3), the exclusion list and the files that the validators and `ip_check.py` read (#2752 items 9 and 14), and the advisory notes in `.claudetmp/panel/`. The notes are only written, never read back by the panel. A link left there could send them to another file (low, #2752 item 40).

**The validators also write through links** (CWE-59, medium, exists today, #2752 item 45). A merged PR can force-add a link under `.claudetmp/oversight/validators/`. The validators then overwrite the file it points to, with the operator's rights, even in a fresh clone. These slices don't change that. It is not on the list in section 6.

**D4. Release mode and PR mode ship as separate slices**, each with its own reviews.

**D5. No diff hash in the verdict.** #2752 item 12 suggests one. The verdict already records what decides the content: the two commits, the exclusion list and the code at `head_sha`. The exact bytes also depend on the git version and on local settings: `diff.algorithm` alone changes the hash. A hash compared by `--verify` would therefore fail in another clone without any fault. The hash of the split input stays in `chunk-manifest.json` in the run folder.

**D6. A failed `compose` is never read as a result.** Keep the check from `3afc8df88`: go on only if the exit code is 0 and `result` is `PASS`, or the code is 6 and `result` is present and not `PASS`. Present means a non-empty value: `jq -r` prints `null` for a missing key, and that doesn't count. Everything else is `compose-failed`, also a verdict file that is missing, empty or not JSON. A failing `jq` must lead to that reason, not end the script through `set -e`. This covers a crash after a partial write: Python then exits 1, although the file may already say PASS. A panel that exits non-zero but wrote its artifact still gives a posted FAIL, as today. A run that stops without posting leaves an earlier posted verdict for the same commit in force, and `--verify` can still accept it. That is today's behaviour.

**D7. The runner sets the working directory.** `run_release_panel.sh` changes to the repository root right after it has read its arguments, in both modes (execute and `--verify`). The "run from the root" refusal of `3afc8df88` is then not needed.

## 4. Interfaces

### `release_panel_logic.py prepare`

`prepare --base <sha> --head <sha> --exclusions <file> --cap <bytes> --out-dir <dir> [--cwd <dir>]`

1. Derive the range with `derive_range`. Refuse if it is not `OK`, or if it differs from `--base` and `--head`.
2. Make the patch with `release_patch` (options below). They include `--text`, so git never writes "Binary files differ" in place of a change; step 3 then refuses real binary content.
3. Refuse an empty patch, paths that don't match the reviewed list, a number of distinct `diff --git` lines that differs from the number of reviewed paths, NUL bytes and text that isn't UTF-8. "Distinct" matters: git prints two sections with the same such line for a file that changes type.
4. Split the same bytes with `panel_logic.chunk_diff`, imported and not copied. Also refuse if `reviewed-files.txt`, `pr.diff` or anything named `chunks` already exists in `--out-dir`, so parts from an earlier run are never reused.
5. Only then create the folder `chunks` and write `reviewed-files.txt`, `pr.diff`, `chunks/chunk-NNN.diff` and `chunks/chunk-manifest.json`, in today's formats, with the manifest last. The code that writes `chunks` is the write loop of `_run_chunk_diff` in `panel_logic.py`, moved into a function that both commands call. `chunk-diff` itself behaves as before. `prepare` must create `chunks` itself, because the `mkdir -p` in the frozen span runs later. That line stays and then does nothing.

Exit 0 means that everything is written. Every other exit means "refused" and stops the caller, with the reason on stderr. Callers must not read a meaning into the number. A failed write is such an exit. It can leave files behind, but the panel stops, and the next run gets a new folder.

**Who still reads `pr.diff`:** only the added-line count, the triage prompt and the size message. The reviewers get the parts. The validators get the names from `reviewed-files.txt` as arguments, as today.

**Which git calls read the real objects:** all of them in `release_panel_logic.py`, because of what `run_git` adds (next part). That covers `derive-range`, `prepare` and `--verify`. `compose` calls no git. The runner's own `git rev-parse` only names a folder. The validators and `ip_check.py` get the two variables but still use the commit-graph file (#2752 item 15, low).

### Two contracts that S2 must keep

**The git options.** `run_git` runs `git -c core.commitGraph=false <arguments>` with `GIT_NO_REPLACE_OBJECTS=1` and `GIT_GRAFT_FILE=/dev/null` in the environment. It captures stderr, and returns the patch exactly as git wrote it.

| Function | Arguments |
|---|---|
| `changed_files`, whole range | `diff -z --name-only --no-renames --ignore-submodules=none --no-relative <base> <head> --` |
| `changed_files`, for given paths | `--literal-pathspecs`, then the same, then the paths. An empty list of paths gives an empty result without calling git. |
| `release_patch` | `-c advice.graftFileDeprecated=false --literal-pathspecs diff --no-renames --text --no-ext-diff --no-textconv --ignore-submodules=none --submodule=short --no-color --src-prefix=a/ --dst-prefix=b/ --unified=3 <base> <head> -- <reviewed paths>`. An empty list is refused. |

Base and head are two arguments, never `base...head`. A git exit code other than 0 is a refusal, never "no changes".

**The file-name check in `compose`.** `files_reviewed` in `panel-release.json` must equal the `reviewed` list in `range.json`: the same names in the same order, not only the same count. A missing list doesn't match either. Otherwise the result is `FAIL` with `verdict_reason` `coverage-mismatch`, and exit code 6. The first match decides:

1. the range has no content: `NO-CONTENT`, without a reason;
2. the panel's exit code isn't 0: `FAIL`, `panel-exit-nonzero`;
3. the names differ, or their number isn't files in range minus files excluded: `FAIL`, `coverage-mismatch`;
4. `FAIL` with `chunk-shortfall`, then `tier1-undispositioned`, then `arbiter-salvaged`;
5. otherwise `PASS`.

Only `PASS` exits 0; every other result exits 6. `main` already does all this; S2 must not weaken it.

### `run_panel.sh`

| Mode | Slice | Change |
|---|---|---|
| Release | S1 | `PANEL_RUN_DIR` is required and must be an existing folder; without it the panel stops. Sampling is off. |
| Release | S2 | `panel_fetch_diff` calls `prepare`, and fills `REVIEWED` and `CHANGED_FILES` from `reviewed-files.txt`. The second `derive-range` call and its comparison in shell go away. The file list reaches `jq` with `--rawfile`. |
| Both | S2 | The `chunk-diff` line becomes a call to `panel_chunk_diff`. PR mode runs the same command as today. Release mode requires `chunks/chunk-manifest.json` and stops without it. |
| Both | S2 | Exports `GIT_NO_REPLACE_OBJECTS=1` and `GIT_GRAFT_FILE=/dev/null/none` before the first `git` call. They reach the validators (release mode only) and `ip_check.py` (both modes); the reviewer CLIs inherit them too. ADR-1340 (d7) allows this change to PR mode. The path must be one that can't exist, not `/dev/null` as at `3afc8df88`: git prints a deprecation hint whenever it can open the graft file. When it can't, it uses no grafts and prints nothing, so no process that inherits the variable shows the hint because of it. |

**PR mode changes in no other way.** It keeps its folder, ledger, salt, sampling, context search and command line.

**Argument length:** no new risk, but two old limits stay. `agy` and `codex` get their prompts through stdin. The triage and arbiter prompts still go to `claude` as one argument, which Linux limits to 128 KiB.

- **Triage** sends the whole file list plus up to 60,000 bytes of diff. A list of about 70 KB therefore stops the run at triage, before any reviewer is paid for. Today's list has 795 files and 36 KB, so it fits.
- **The arbiter** gets all findings. Many findings can stop the run there, or while they are collected, after the reviewers have been paid for.

Either way there is no verdict. #2752 item 6 moves both prompts to stdin.

### `run_release_panel.sh`

- Creates the run folder after the range is derived and exports its absolute path as `PANEL_RUN_DIR`. The panel prints the path, as today.
- `compose` needs no new argument: `run.run_dir` is the run folder itself.
- Exit codes keep their numbers. Exit 5 gains two reasons: `run-dir-failed` and `compose-failed`. The `run-dir-exists` reason of `3afc8df88` is not added. A refusal by `prepare` still ends as `panel-artifact-missing`, with the real reason above it (#2752 item 16 stays open).
- Prints the remedy for `NO_TAG` as it does for `SHALLOW`, in both modes (S1).

## 5. What happens to each finding

Severity is as reported; where the architect disagrees, both ratings stand. "Moot" means that the mechanism with the problem is gone. "Fixed" means at the end of the named slice.

**Limit of every "Moot" and "Fixed" below that concerns files in the run folder:** after the split, the parts and the later files are still opened by path. A reviewer CLI steered by the diff (#2752 item 6) and an edited validator (item 43) run as the operator's account, so they can still rewrite them. Both stay open until those items land.

### Bounces

| Finding | Severity | Result |
|---|---|---|
| #2753 F1: context file checked, then reopened (CWE-367) | High | **Goes to #2760** |
| #2753 F2, cause: a patch that keeps its headers but loses lines passes (CWE-345) | High | **Moot** for check and split, S2; see the limit above |
| #2759 F1: diff checked at line 391, reopened at line 606 (CWE-367) | High | **Moot** for check and split, S2; see the limit above |
| #2759 F1: the run folder's parent can be a link or be replaced | High | Release run: **fixed**, S1, for anything a branch can hold, and for other accounts that can't write to the git folder itself (`.git`): D2 makes every folder between it and the run folder safe, also one that already exists (#2752 item 46). An account that can write to `.git` can write to the clone, which section 2 puts out of scope. The same holds for the runner opening the verdict and body again by path. The operator's own account is out of scope; see also the limit above. PR mode: goes to #2760. |
| Both F2: a PR opened with its own review unresolved | n/a | Process, see section 6 |

### #2735 gap list

| Items | Result |
|---|---|
| 7, 9, 12, 13 | **Fixed**, S2, reusing the code and tests from `3afc8df88` |
| 11: long file list | **Half fixed**, S2. The verdict write takes the list as a file. Triage still stops on a list of about 70 KB (section 4); #2752 item 6 removes that limit. |
| 10: binary files | **Half fixed**, S2. Changes are no longer lost without a word: `main` drops NUL bytes and counts the file as reviewed. But any binary or non-UTF-8 file still stops the release, now before the reviews and by name. The file with NUL bytes that `main` lets through is refused too. The way out is an entry in the exclusion list, which needs the owner's approval only once S0 (#2760) has landed. Until then, whoever opens a PR with such an entry puts `needs-human` on it, and it waits for ScottThurlow's approval. No tool enforces that. Naming binaries to the reviewers instead is **still open** (low; no such file is tracked today). |
| 2, 3, 4, 5, 6, the open part of 8, and `.gitattributes` hiding lines from the size count | **Still open** on #2735, unchanged |

### #2752 items

| Item | Severity | Result |
|---|---|---|
| 1, 2, 5 | High | **Still open. All three must land before the first real release panel,** because each can turn a must-fix into a PASS. |
| 4 (a must-fix from one reviewer still gives PASS) | Medium | **Still open, and needs a ruling by ScottThurlow** before the first real release panel |
| 6 (reviewer CLIs start in the repository) | Medium, now high in both modes | **Still open.** Must land before the first real release panel. Its specification is in #2760; building it stays on #2752. |
| 3, 7, 8, 11, 13 | Medium | **Still open** |
| 9, 14 (exclusion list, scripts and files read from the working tree) | Medium / Low | **Still open.** A fresh clone avoids both in release runs. PR-mode part of 14: see the last table. |
| 10, 15, 16, 20, 22 | Low | **Still open** |
| 12 (diff swapped; verdict not tied to the bytes) | High (Codex) | **Moot** for a swap between check and split, S2; see the limit above. No hash (D5). |
| 19, the PR title line; 21, the shallow file added late | Medium; Low | **Still open** |
| 24 (crashed verdict step accepted) | High (Codex) | **Fixed**, S1 |
| 25 (`.ai-local` link moves the run folder), 31 (gap between the folder check and its creation), 42 (two runs in the same second share a folder) | Low; Medium (agy); Low (agy) | **Moot** in the release run, S1. PR mode: goes to #2760. |
| 26 (old text in TECHNICAL-DESIGN-1340) | Low | **Fixed** by this document and the pointer in section 8 |
| 30 (`compose` copies the file named in `summary_body_path`) | Not rated | **Fixed**, S1: planting that file needs the operator's account, which a steered reviewer CLI has (item 6), or a change to code the panel runs (item 43). See the limit above. |
| 32 (planted pipe) | NIT | **Moot**, S1 |
| 40, 41 (advisory notes; TERM to the runner) | Low; NIT | **Still open** (D2) |
| 45 (validators write through a force-added link, CWE-59) | Medium | **Still open** (D2) |

### Design reviews

These points on revisions 3 to 5 are **fixed** in the text above: relative git folder, binary diffs not mentioned, when the runner changes folder (medium, agy); the two exports in PR mode (SHOULD_FIX to NIT); exit codes of `prepare` (low, agy).

### Findings that go to #2760

All of these are **still open** until the slices of #2760 land. "Affects a release run" marks the ones that Design 1 leaves open there.

| Finding | Severity as reported | Affects a release run |
|---|---|---|
| #2752 item 43: the candidate supplies its own exclusion list and the code the panel runs (CWE-345, CWE-427) | High (Codex, `security-reviewer`, architect) | **Yes** |
| Panel code merged before S0 | High (Codex), medium (architect) | **Yes** |
| Routes for loading code: `scripts/__init__.py`, `.npmrc`, `scripts/automation/lib`, a root `requirements*.txt` (CWE-345, CWE-427) | High (`security-reviewer`) | **Yes** |
| A link named `node_modules` gets past S0's pattern | High (`security-reviewer`) | **Yes** |
| #2735, first ruling `2735 A`: the context file is a link to a local file (CWE-59) | High | **Yes** |
| #2752 item 17, also #2753 F1 (context race, CWE-367) | High (Codex) | **Yes**, but needs write access to the clone |
| #2752 item 18 (PR commits an ordinary context file) | Medium, later high | **Yes** |
| #2752 item 28 (`GIT_INDEX_FILE`), item 29 (leftover submodule at `.claudetmp/oversight`) | Item 28: high (Codex), NIT (two internal reviewers). Item 29: SHOULD_FIX | Not from a fresh clone |
| #2752 item 39: a leftover submodule runs as code (CWE-427). The part about other HOS tools stays on #2752 | High (Codex), medium (architect) | Not from a fresh clone |
| #2752 item 38, and the specification of item 6: reviewers can read local files (CWE-200) | High (Codex); architect: medium in release mode, high in PR mode | **Yes** |
| A CLI that can't switch off its MCP servers may still run | High (agy) | **Yes** |
| #2752 item 37: links in PR mode's run folder lose part of the diff (CWE-59) | High | No |
| #2759 F1 and #2752 items 25, 31 and 42, PR-mode part | High; Low; Medium (agy); Low (agy) | No |
| #2752 item 34 (PR ledger can be committed, CWE-345) | NIT, now high | No |
| #2752 item 44: the review chain runs validators in the PR's checkout (CWE-829) | High (Codex) | No |
| #2752 item 14, PR-mode part: `ipcheck` doesn't read the PR's version | Medium | No |
| #2752 item 19, the found file name; item 21, the committed salt | Medium; Low | Item 19: yes. Item 21: not after S1 |
| #2752 items 23 and 27 (test gaps in the context reader) | Test gap | No |
| #2752 items 33, 35 and 36 (context folder check, order and messages) | NIT; Low; NIT | Item 35: yes |
| S0's three npm names also ship to projects that install HOS | SHOULD_FIX (architect) | No |
| agy on revision 6: standard-module names in `scripts/`; `origin/main` hardcoded; `--context` and the trusted checkout | Medium, each | First one: yes |
| agy on revision 6: `ensure_venv.sh` without `-I` | High (agy) | **Rejected** by the ruling: line 192 already runs `python3 -I -m venv` |
| agy on revision 6: the proof and `--no-diff-only`; architect: (d7) doesn't list two audit log changes; `security-reviewer`: `__pycache__` in the trace | Low; NIT; Low | No |
| Points already answered in text that moved: proof with dummy secrets; trusted checkout and ESC-2; D17; worktree commands; `-I` with `-m`; S0 and the waiting questions; PR summary change missing from the ADR; item 6 "out of scope"; path rule of `--context`; `run_review_chain.sh` interface | Medium to NIT | n/a |

## 6. Slices

Each slice starts from fresh `main`. Nothing at `3afc8df88` is merged as it stands. Sub-issues inherit a redesign count of 1.

| Order | Slice | Reuse from `3afc8df88` | Leave behind |
|---|---|---|---|
| **S1** | Release run folder, no sampling, `compose` exit check, working directory. `run_release_panel.sh`, a few lines of `run_panel.sh`, tests. About 5 files. | The `compose` check (exit code against `result`) and its tests; the printed remedy for `NO_TAG`. New, #2752 item 50: exit 1 with a message when `git` is missing or the runner's clone isn't a git repository, in both modes, before the range is derived | `run-dir-exists`; `mkdir -m 700` in both scripts |
| **S2** | `prepare`. `release_panel_logic.py`, `panel_logic.py` (the shared write function only), `run_panel.sh`, tests. About 8 files. | `run_git`, `changed_files`, `release_patch` with all its options (also `--no-color`), the path and section checks, the text checks, the two exports (with the new graft path, section 4), `--rawfile`, and their tests, also for a swapped file name (#2735 item 13), a long file list, a file that becomes a folder and a file that changes type. New, #2752 item 49: the "already exists" check in step 4 of `prepare` also sees a broken link (`os.path.lexists`), with a test | `patch` and `check-diff`; the second patch and byte comparison; the run-from-root refusal |

Leave everything about the context file at `3afc8df88` to #2760. S2 needs S1.

**Nothing on `main` gets worse:**

- After S1 the diff is still opened twice, but in a folder no branch can reach.
- After S2, files with NUL bytes stop a release that `main` would let through. That is stricter, and intended.
- Every gap listed under "What this design does not fix" exists today.
- Nothing calls the release panel automatically. It has never run for a real release.

### Before the first real release panel

All of this must be in place. The list is binding in ADR-1340 AD-1; the split doesn't shorten it. The out-of-band run that AD-9 asks for counts as the first real release panel. So does a `--dry-run` with the real reviewer CLIs: it posts nothing, but it starts them.

1. **#2735:** slices S1 and S2.
2. **#2760:** slices S0, S0b and S3. S0b's trace is repeated after S3. S4 is not needed.
3. **#2752:** items 1, 2, 5 and 6.
4. **Two rulings by ScottThurlow, and any code they call for:** #2752 item 4, and whether a reviewer program may run although it can read login and settings files.
5. **His acceptance of the remainders:** panel code merged before S0 (S1 and S2 included), with the S0 PR; routes that the trace can't show, with the S0b PR.
6. **His answer to ADR-1340 ESC-2:** the panel's length and cost, who runs it and in which clone. 957 parts mean 2,871 calls at HIGH, one after another.
7. **The panel runs from a fresh clone whose `HEAD` is the candidate.** A reused clone can hold a leftover submodule that runs as code, or an old context file. This is the architect's technical condition. ScottThurlow confirms or changes it with point 6.

**What differs next time:**

- Each PR covers one mode and one mechanism.
- No PR opens with an open Codex high, unless that high needs the operator's own account and section 2 rules it out. The PR body then cites section 2. The overseer may still bounce it, and the worker answers with `/hos dispute` and the same reason.
- If a finding can only be answered by another check on a file from the checkout, stop and return to this design.

## 7. Tests

Every test marked **(R)** must fail when the fix is reverted. No test may start a real vendor CLI. `TMPDIR` points inside the test folder.

**S1**
- **(R)** `compose` writes a PASS and then crashes: exit 5, `compose-failed`, nothing printed from the file, nothing posted.
- **(R)** Exit code and `result` disagree, in both directions: the same.
- **(R)** `compose` exits 6 and the verdict file is missing, empty, not JSON or has no `result`: the same.
- **(R)** On a fresh clone, and with `.ai-local` as a link to another folder, a MEDIUM release run finishes and creates nothing in `.ai-local` or behind the link.
- **(R)** With umask 0, the parents that the runner creates have mode 700.
- **(R)** Each of the three parents in turn already exists with mode 777: the run finishes, and no one else can write to any of them.
- **(R)** Each of the three in turn is a link to another folder: `run-dir-failed`, the panel never starts, and nothing is created behind the link.
- `git` is missing, or the clone isn't a git repository: exit 1 with a message, in both modes.
- The run folder lies under `.git/hos/panel/release`, has mode 700 with umask 0, and is still there after PASS, FAIL and a crash. `mkdir`, `chmod`, `mktemp` or the write of `range.json` fails: `run-dir-failed`, and the panel never starts. **(R)** Called from a subfolder, a release run finishes. Called from a linked worktree: right working directory, and `PANEL_RUN_DIR` and `run.run_dir` are the same absolute path. `--verify` works from a subfolder too. Release mode without `PANEL_RUN_DIR` stops. PR mode keeps its folder name.

**S2**
- **(R)** `pr.diff` is changed after `panel_fetch_diff` returns: the parts sent to the reviewers still hold the original line. This fails if release mode goes back to splitting the file.
- **(R)** One test each for a hidden submodule change, a replaced object, a graft, a forged commit-graph, `color.diff=always`, NUL bytes and text that isn't UTF-8. A text file marked `binary` in `.gitattributes` is shown in full.
- **(R)** A file that became a folder with an excluded file in it, and a section count that doesn't match, are refused.
- **(R)** A file that became a link passes, and both of its sections are in the parts. This fails if step 3 counts all sections instead of the distinct ones.
- **(R)** In both modes, `git log` in a process started by the panel prints no hint on stderr. This fails with `GIT_GRAFT_FILE=/dev/null`.
- **(R)** A reviewed list longer than 128 KiB reaches `panel-release.json` complete. The test runs only the block of `run_panel.sh` that writes the verdict input, as at `3afc8df88`. A whole run would stop at triage wherever `claude` is installed.
- `compose` gives `FAIL` and `coverage-mismatch` for a list with the right count but one wrong name, and for the right names in another order. Release mode without a manifest stops before any reviewer. One test for each reason to refuse in `prepare`, also an empty patch, a file that can't be split, and an existing `chunks` folder: exit code not 0, a reason on stderr, nothing written. **(R)** Writing the second part fails: exit code not 0, no manifest, and the panel starts no reviewer. This fails if the manifest is written first. On one fixture, `prepare` writes the same parts as `chunk-diff`. PR mode's command line is unchanged. In both modes `ip_check.py` starts with the two git variables set. HEAD or the tag moved after the pin: refused.

## 8. Amendments

Written with this design, so that no code slice carries a design change:

- **ADR-1340 AD-1, carve-out (d):** splitting by mode (S2), the release run folder (S1), the two exports in both modes (S2), the threat model, and what must land before the first real release panel.
- **ADR-1340 AD-3:** names the open gap. **AD-4 and AD-6:** `run.run_dir` names the new run folder, no field is added; no sampling in release mode.
- **TECHNICAL-DESIGN-1340:** "superseded in part" pointers in sections 1.2, 1.8, 2.2, 2.5, 3.1, 3.2, 3.4, 3.5 and 3.7.

**Sign-offs.** The #1340 sign-offs stand for the engine, the verdict contract and `--verify`. Sign-offs written for `3afc8df88` do not carry over; every slice needs its own.

**Startup gap.** Yes. #1340 should have said who may touch the panel's inputs. No code already merged is accepted on the strength of the rules that changed here.

## 9. What was checked

Run on 2026-12-29 with git 2.53.0 and bash 5.3.9 in a scratch folder, using the scripts at `3afc8df88` and a throwaway `prepare`.

| Question | Result |
|---|---|
| Does a swap between check and split get through at `3afc8df88`? | **Yes:** both steps exit 0 and the parts lack the removed line. With `prepare` the parts keep it. |
| Same output from `prepare` on a real range? | Yes. `v0.6.0` to the current `main`: 793 files, 22 MB, 957 parts, byte-identical to the three-step route. 0.7 s against 1.0 s. |
| Can a branch put anything in `<git-common-dir>/hos/panel/`? Does it last? | No: git refuses `.git` and `.GIT` paths and a submodule name with `..`. It survives `git clean -xdff`, is the same from a linked worktree, and its `mktemp` folder has mode 700 with umask 0. |
| Can the exclusion list hide itself? | Yes, reproduced for revision 5. The posted comment shows the patterns, but no names of hidden files. |

**Checked for revision 7 by reading `main`:** the context search in `run_panel.sh` has no mode check. The validators run in release mode only, after `panel_fetch_diff` and before the parts are used. None of `run_panel.sh`, `run_release_panel.sh`, `panel_logic.py`, `release_panel_logic.py` and the exclusion list is in `protected_surfaces.txt`.

**Only read, not run:** the vendor calls, the threat from another account, macOS and bash 3.2, and an edited validator that changes the parts (from the order of the calls).

**Checked for revision 8:** in `bash`, `jq` with a findings argument over 128 KiB, or one that is not a list, fails and the old list is kept; a write to a linked `<name>.json` follows the link, and the clean-up before it skips links; git 2.53 prints the graft hint, and `advice.graftFileDeprecated=false` stops it. By reading: the triage and arbiter calls, and the order of the runner's steps.

**Checked for revision 9,** in scratch folders with git 2.53:

- Under `umask 077`, `mkdir -p` leaves an existing folder's mode as it is. A trial of the steps in D2 gave the three parents mode 700 when they were new and 755 when they were 777 before. It stopped at a link at each level, at a broken link and at a plain file.
- With a real graft file in the repository, `GIT_GRAFT_FILE=/dev/null/none` hid the graft and printed nothing in `log`, `diff`, `rev-list`, `merge-base`, `blame`, `describe`, `fsck`, `gc` and `commit-graph write`. `/dev/null` hid it too, but printed the hint.
- A file that became a link gives two sections with the same `diff --git` line, and `chunk_diff` keeps both.
- By reading: the git options and the order of reasons, at `3afc8df88`; `compose_verdict` is the same there and on `main`.

Not tried: a folder that belongs to another account, a swap by such an account, other git versions, and macOS.

## 10. Rulings

- **No conflict with a ruling by ScottThurlow was found** in the issue text supplied for this review.
- **The split** follows the human-proxy's ruling `2735 A` of 2026-12-29 12:04Z.
- **One decision by the human-proxy is replaced here:** the byte comparison, made under #2654 ruling 3. Another, leaving the second read of the diff to #2752, was withdrawn by the human-proxy on PR #2759 (2026-12-29 11:04Z). That comment asks to fix the second read unless a redesign makes it moot; this one does. What it says about the context file goes to #2760, and so does the "git tracks it" refusal.

## Human Review Required

RISK: HIGH. This is the input to a release gate.
CONFIDENCE: HIGH for S1 and S2.
CHANGE CLASS: additive.

- **For ScottThurlow to know: release run folders move.** They hold the full diff and the raw reviewer output, and will be in `.git/hos/panel/release/`. `git clean` no longer removes them, and nothing deletes them automatically. Delete old ones by hand.
- **S1 and S2 ask ScottThurlow nothing** beyond the normal approval of this PR. It carries the ADR-1340 amendment, with one exception to architect ruling C6: PR mode also gets the two git exports (d7). Revision 6 tied that exception to the owner's approval of the S2 code PR. The architect dropped that: C6 is his own ruling, the exports only make git show the real objects, and cause no new output (section 4).
- **No tool forces his approval here.** Neither the ADR nor the files that S1 and S2 change are protected surfaces today.
- **Later questions, none of which blocks S1 or S2:** approving S0, S0b, S3 and S4, the remainders, and the login and settings files (all #2760), #2752 item 4, and the panel's length and cost (ESC-2).
