# Technical design: the panel makes its own inputs (#2735)

**Status:** approved by the architect, 2026-12-29, revision 2 (revision 1 was the proposal).
**Trigger:** design review after two overseer bounces (#2209 ruling, 2026-12-26): PR #2753 at `d69d61dc6` and PR #2759 at `3afc8df88`.
**Question:** "What in our design should we reconsider?"
**Redesign count for this slice:** 1 of 2.
**Changes:** behaviour, two command interfaces and slice scope. Section 5 names the bounce findings it answers.
**Amends:** ADR-1340 AD-1 and AD-4, and TECHNICAL-DESIGN-1340 (section 8).
**Out of scope:** how reviewer replies are parsed, merged and arbitrated (#2752 items 1 to 6).

## 1. Answer: redesign

### Why it bounced

| Bounce | Finding | What the previous round had done |
|---|---|---|
| #2753, F1 (high) | The PR-mode context file is tested for links, then opened again by path. | Added link tests to a file found by searching the checkout. |
| #2759, F1 (high) | The release diff is checked, then opened again by path to be split. The run folder's parent can be a link. | Added a second program that checked the diff file, then compared it byte for byte. |
| Both, F2 | The PR body itself reported open Codex highs. | Followed the rulings, which said to open the PR with the highs disclosed. |

### Shared cause

**The panel picks up its inputs from places in the checkout that it does not control, then adds checks to decide whether to trust them.** Each check left a way around it, and the next review found it:

- **Context file:** link test, then a reader that follows no link, then a "git tracks it" test, then `GIT_INDEX_FILE` and a leftover submodule folder.
- **Release diff:** header count, then byte comparison, and the file is still opened again afterwards.
- **Run folder:** "does the name exist", then mode 700, then links in the parent.

Two things made it worse. PR mode and release mode are separate problems that shared one PR of about 2,100 added lines. And a PR that opens with a Codex high is certain to be bounced at HIGH, whatever its other merits.

### The new rule

1. **Make an input instead of finding it.** One process makes, checks and splits the release diff in memory.
2. **Ask for what can't be made.** The context file is named by the caller. The panel never searches for one.
3. **Work in a folder nobody else could have prepared.** Release runs use a new `mktemp -d` folder. The checkout only receives a copy at the end, and nothing reads that copy back.

## 2. Threat model

| Who | What they can do | Position |
|---|---|---|
| **PR author** | Put any file, link or submodule in a branch. The operator may have that branch checked out, or have left files behind from it. | **In scope.** |
| **Author of merged code in the release range** | Choose file names, attributes, `.gitmodules` and content in the diff. | **In scope** for hiding changes from the reviewers. Their code can also change the panel scripts, but reviewers see that. |
| **Another account on the machine** | Create files in shared folders such as `/tmp`. | **In scope.** |
| **Leftovers of an earlier run** | Leave a stale verdict. | **In scope** (a fault, not an attacker). |
| **The operator's own account, or anyone who can write to the clone** | Edit `scripts/run_panel.sh`, git's object store, `PATH` or the vendor CLIs. | **Out of scope.** No check inside the script can hold against someone who can edit the script. |
| **A reviewer CLI steered by text in the diff** | Runs as the operator's account, so it has the powers in the row above. All three CLIs are exposed; see below. | **In scope, but solved by #2752 item 6, not by these slices.** Item 6 must land before the first real release panel. |

**Why item 6 can't wait.** The argument for the operator's account covers a person. It doesn't cover a CLI that reads hostile text. Today, in `run_panel.sh`:

| CLI | Start options today | Needed |
|---|---|---|
| `agy` | No `--sandbox`. `run_second_review.sh` uses it because `agy` once changed files during a review (HOS#113). | `--sandbox` |
| `codex` | No `--sandbox`, so the operator's own configuration decides | `--sandbox read-only` |
| `claude` (triage reads the diff, the arbiter reads findings) | Starts in the repository, whose `.claude/settings.json` allows `git *` and `gh pr`. It also keeps the GitHub token, which `vendor_invoke` removes for the other two. | No tools (`--tools ""`) |

All three also start in an empty folder outside the repository, so its instruction files don't load (`codex` then needs `--skip-git-repo-check`). For release runs item 6 is rated high, not medium.

The "can edit the script" argument is used in two places only, and never to skip something cheap:

- **Files inside the private run folder** (split parts, verdict, comment body) are opened by path after they are written. Only the operator's account can reach them.
- **`GIT_INDEX_FILE`, `TMPDIR` and similar variables** come from the operator's own shell.

**The parent of the private folder** must be sticky, like `/tmp`, or writable by the operator only, like the HOS temp folder. Otherwise another account could rename the folder. Both defaults meet this.

On this machine the clone, the script and `.ai-local/panel/release` have the same owner, group and write permission, so writing to one means writing to all.

## 3. Decisions

**D1. One process prepares the release input.** A new subcommand derives the range, makes the patch, checks it and splits it. The bytes it checks are the bytes it splits: they are one value in memory. It replaces the `patch` and `check-diff` subcommands and the separate `chunk-diff` run in release mode. The byte comparison is dropped, because it only existed to check a file passed between two programs.

**D2. Release runs use a private folder from `mktemp -d`.** `run_release_panel.sh` creates it under `${TMPDIR:-/tmp}`. The name can't be predicted, the mode is 700 whatever the umask, and no path from the repository is part of it. The "already exists" test, the parent link tests and the mode setting are not needed. The path is made absolute, because `TMPDIR` can be relative. On exit the folder moves to `.ai-local/panel/release/<head_sha>-<ts>`, because the raw output must outlive the temp cleaner. Nothing reads the copy back.

- **Temp cleaner:** safe for a run of more than 24 hours. `tmp_reaper.py` judges the whole folder by its newest entry, and each reviewer call writes a file there. Only a run that is silent for 24 hours could lose it, and `agy` and `codex` calls stop after 15 minutes.
- **Move:** from `/tmp` it is a copy, then a delete. From `../.tmp/<RoleDir>` it is a rename. Both keep mode 700.
- **Killed run:** after TERM the folder is still archived, and the panel stops at its next write. After KILL it stays in the temp folder until the cleaner removes it. Neither posts a verdict.

**D3. No context file unless the caller names one.** The search through `.claudetmp/oversight` is removed. PR mode takes `--context <file>`. `oversight-orchestrator`, which has just written the file, prints the command with that flag.

- **The search is also wrong today.** It picks the highest step number among all files present. In this clone that is a file for step 2747, out of 129, whichever PR is under review.
- **D22 still holds.** The panel accepts only a name matching `step*-panel-context.md`, so a handoff file with internal findings is refused.
- **No tracked-file or link test.** They guarded against a file the panel found by itself. **Residual:** if a caller names a file that the PR committed and nobody regenerated, the reviewers see that text. The orchestrator writes the file before it prints the command. The panel prints the path it was given with `printf %q`, so the operator can see it. Accepted: a person has to choose the file.
- **Considered: removing the context.** It would remove the residual too, but drops a documented input (D22, the contract, METHODOLOGY). Not needed to answer the findings.

**D4. Release mode and PR mode ship as separate slices**, each with its own reviews.

**D5. No diff hash in the verdict.** #2752 item 12 suggests one. The verdict already records what decides the content: the two commits, the exclusion list and the code at `head_sha`. The exact bytes also depend on the git version and on local settings: `diff.algorithm` alone changes the hash. A hash compared by `--verify` would therefore fail in another clone without any fault. The hash of the split input stays in `chunk-manifest.json`, which is archived.

**D6. A failed `compose` is never read as a result.** Keep the check from `3afc8df88`: the exit code and the `result` field must agree. This covers a crash after a partial write.

**D7. The runner sets the working directory.** `run_release_panel.sh` changes to the repository root before it starts the panel. The "run from the root" refusal is then not needed.

## 4. Interfaces

### `release_panel_logic.py prepare`

`prepare --base <sha> --head <sha> --exclusions <file> --cap <bytes> --out-dir <dir> [--cwd <dir>]`

1. Derive the range with `derive_range`. Refuse if it is not `OK`, or if it differs from `--base` and `--head`.
2. Make the patch with `release_patch` (options as at `3afc8df88`).
3. Refuse an empty patch, paths that don't match the reviewed list, a section count that doesn't match, NUL bytes and text that isn't UTF-8.
4. Split the same bytes with `panel_logic.chunk_diff`, imported and not copied.
   Also refuse if any of the output files below already exists, so parts from an earlier run are never reused.
5. Only then write `reviewed-files.txt`, `pr.diff`, `chunks/chunk-NNN.diff` and `chunks/chunk-manifest.json`, in today's formats, with the manifest last.

| Exit | Meaning |
|---|---|
| 0 | Everything written |
| 1 | Refused; reasons on stderr, nothing written |
| 3 | The diff can't be split under the cap |
| other | Fault; the caller stops |

### `run_panel.sh`

| Mode | Change |
|---|---|
| Release | `PANEL_RUN_DIR` is required and must be an existing folder; without it the panel stops. The panel creates no release folder of its own. |
| Release | `panel_fetch_diff` calls `prepare`, and fills `REVIEWED` and `CHANGED_FILES` from `reviewed-files.txt`. The second `derive-range` call and its comparison in shell go away. |
| Both | The `chunk-diff` line becomes a call to `panel_chunk_diff`. PR mode runs the same command as today. Release mode requires `chunks/chunk-manifest.json` and stops without it. |
| PR | New `--context <file>`. The file is read once. A wrong name pattern, a missing file or a failed read stops the panel. With no flag, the panel says that no context was given and goes on. |
| Release | `--context` with `--release-range` is a usage error. |

In PR mode the run folder stays as it is on `main`. The exports `GIT_NO_REPLACE_OBJECTS=1` and `GIT_GRAFT_FILE=/dev/null` stay, for the validators and `ip_check.py`.

No new argument-length risk: the file list reaches `jq` with `--rawfile`, and `agy` and `codex` prompts go through stdin. The triage and arbiter prompts still go to `claude` as one argument, which Linux limits to 128 KiB. The arbiter prompt holds every finding, so a large release can pass the limit. The run then stops without a verdict after all the reviewers have been paid for. `prepare` doesn't change this; it belongs with #2752 item 2.

### `run_release_panel.sh`

- Creates the private folder after the range is derived, exports it as `PANEL_RUN_DIR`, and passes `compose` the archive path as the `run.run_dir` to record.
- An `EXIT` trap moves the folder to the archive, including after a failure, so `errors.log` survives. If the move fails, or the target exists, it warns on stderr with the folder's path and keeps the exit code.
- Exit codes keep their numbers. Exit 5 gains two reasons: `run-dir-failed` and `compose-failed`. `run-dir-exists` is not added.
- The archive step prints the final path on stderr, because messages during the run name the temporary path. The last line of stdout stays as it is. It tests for an existing target first: plain `mv` would put the folder inside it.
- A refusal by `prepare` still ends as `panel-artifact-missing`, with the real reason above it (#2752 item 16 stays open).

## 5. What happens to each finding

Severity is as reported. "Moot" means that the mechanism with the problem is gone. "Fixed" means at the end of the named slice.

### Bounces and open highs

| Finding | Severity | Result |
|---|---|---|
| #2753 F1: context file checked, then reopened (CWE-367) | High | **Moot**, S3 |
| #2753 F2, cause: a patch that keeps its headers but loses lines passes (CWE-345) | High | **Moot**, S2 |
| #2759 F1: diff checked at line 391, reopened at line 606 (CWE-367) | High | **Moot**, S2 |
| #2759 F1: the run folder's parent can be a link or be replaced | High | **Fixed** for other accounts and committed links, S1. The operator's own account is out of scope. |
| #2759 F1: the runner reopens the verdict and body by path | High | **Fixed** for other accounts, S1. Out of scope for the operator's own account. |
| Both F2: a PR opened with its own review unresolved | n/a | Process, see section 6 |
| `GIT_INDEX_FILE` hides a tracked context file (CWE-345), item 28 | High (Codex) | **Moot**, S3 |
| Leftover submodule at `.claudetmp/oversight` (CWE-345), item 29 | SHOULD_FIX | **Moot**, S3 |

### #2735 gap list

| Items | Result |
|---|---|
| 7, 9, 10, 11, 12, 13 | **Fixed**, S2, reusing the code and tests from `3afc8df88` |
| 2, 3, 4, 5, 6, the open part of 8, and `.gitattributes` hiding lines from the size count | **Still open**, unchanged |

### #2752 items

| Item | Severity | Result |
|---|---|---|
| 1, 2 / 5 | High | **Still open.** Items 1 and 2 must land before the first real release panel. Item 2 also has to cover the arbiter prompt (section 4). |
| 3, 4, 7, 8, 9, 13 | Medium | **Still open** |
| 6 (reviewer CLIs start in the repository) | Medium, now high for release runs | **Still open.** Must land before the first real release panel (section 2). |
| 11 (diff not marked as untrusted) | Medium | **Still open** |
| 10, 14, 15, 16, 20, 21, 22 | Low | **Still open** |
| 12 (diff swapped; verdict not tied to the bytes) | High (Codex) | **Moot** for the swap (S2). No hash (D5). |
| 17 (context race) | High (Codex) | **Moot**, S3 |
| 18 (PR commits an ordinary context file) | Medium, later high | **Fixed**, S3: never loaded by itself. Residual in D3. |
| 19 (control codes in printed names) | Medium | **Moot** for the found file name, S3. The PR title line is **still open**. |
| 23, 27 (test gaps in the context reader) | Test gap | **Moot**, S3: that code is not merged |
| 24 (crashed verdict step accepted) | High (Codex) | **Fixed**, S1 |
| 25 (`.ai-local` link moves the run folder) | Low | **Fixed** for live files, S1. The final archive still follows the link and is never read back. |
| 26 (old text in TECHNICAL-DESIGN-1340) | Low | **Fixed** by this document and the pointer in section 8 |
| 30 (`compose` copies the file named in `summary_body_path`) | Not rated | **Fixed**, S1: planting that file needs the operator's account |
| 31 (gap between the folder check and its creation) | Medium (agy) | **Moot**, S1 |
| 32 (planted pipe hangs the runner) | NIT | **Moot**, S1 |
| 33, 35, 36 (context folder check, order and messages) | NIT / Low / NIT | **Moot**, S3 |
| 34 (PR ledger can be committed) | NIT | **Still open.** Same class in PR mode: state read from the checkout. Move it out of the checkout; don't add a check. |

## 6. Slices

Each slice starts from fresh `main`. Nothing at `3afc8df88` is merged as it stands. Sub-issues inherit a redesign count of 1.

| Order | Slice | Reuse from `3afc8df88` | Leave behind |
|---|---|---|---|
| **S1** | Private run folder, archive, `compose` exit check, working directory. `run_release_panel.sh`, the run-folder lines of `run_panel.sh`, `release_panel_logic.py` (`compose`), tests. About 6 files. | The `compose` check and its tests; the printed remedy for `NO_TAG` | `run-dir-exists`; `mkdir -m 700` in both scripts |
| **S2** | `prepare`. `release_panel_logic.py`, `run_panel.sh`, tests. About 7 files. | `run_git`, `changed_files`, `release_patch`, the content checks, the `--rawfile` change, and the submodule, graft, commit-graph and encoding tests | `patch` and `check-diff`; the second patch and byte comparison; the run-from-root refusal |
| **S3** | `--context`. `run_panel.sh`, `run_review_chain.sh` (passes the flag on), `oversight-orchestrator.md` and `hos-review-pr.md` (written by the worker session), runbook, METHODOLOGY, `DECISIONS.md`, tests. About 11 files. | The rule that release mode loads no context | `read-context` and its tests |

S1 comes first so that S2's files are already in a private folder. S3 depends on neither.

**Between slices** nothing on `main` gets worse. After S1 the diff is still opened twice, but in a private folder. Until S3, a release run can still pick up an unrelated step's context file, as it does today.

**First real release panel:** only after S1, S2, S3 and #2752 items 1, 2 and 6.

**What differs next time:**

- Each PR covers one mode and one mechanism.
- No PR opens with an open Codex high, unless that high needs the operator's own account and section 2 rules it out. The PR body then cites section 2. The overseer may still bounce it, and the worker answers with `/hos dispute` and the same reason.
- If a finding can only be answered by another check on a file from the checkout, stop and return to this design.

## 7. Tests

The test marked **(R)** in each slice must fail when the fix is reverted. No test may start a real vendor CLI. `TMPDIR` points inside the test folder.

**S1**
- **(R)** `compose` writes a PASS and then crashes: exit 5, `compose-failed`, nothing printed from the file, nothing posted.
- **(R)** `.ai-local` is a link to another folder: while the panel runs, its folder has mode 700, lies under `TMPDIR`, and nothing exists behind the link.
- `mktemp` fails: `run-dir-failed`, and the panel never starts.
- The folder is archived after PASS, FAIL and a crash. A failed archive changes neither the exit code nor the last line.
- `TMPDIR` is relative, and the archive target already exists: both handled as in D2 and section 4.
- Called from a subfolder, the panel starts in the repository root. Release mode without `PANEL_RUN_DIR` stops. PR mode keeps its folder name.

**S2**
- **(R)** `pr.diff` is changed after `panel_fetch_diff` returns: the parts sent to the reviewers still hold the original line. This fails if release mode goes back to splitting the file.
- **(R)** One test each for a hidden submodule change, a replaced object, a graft, a forged commit-graph, NUL bytes and text that isn't UTF-8.
- Release mode without a manifest stops before any reviewer.
- Any refusal writes nothing. A `chunk-manifest.json` that is already there is refused.
- On one fixture, `prepare` writes the same parts as `chunk-diff`. PR mode's command line is unchanged.
- HEAD or the tag moved after the pin: refused.

**S3**
- **(R)** A context file is committed on the PR branch and no flag is given: its text is in no prompt. Repeat with a leftover submodule folder.
- With the flag, exactly that file is used, even when a higher step exists.
- A handoff file name, a missing file and `--context` in release mode are each refused.
- `run_review_chain.sh` passes `--context` on, and never searches for a file itself.
- The command in `oversight-orchestrator.md` names the file it has just written.

## 8. Amendments

Written with this approval, so that no code slice carries a design change:

- **ADR-1340 AD-1, carve-out (d):** the splitting step depends on the mode (S2), `--context` (S3), `PANEL_RUN_DIR` required in release mode (S1), restricted CLIs (#2752 item 6), the threat model, and what must land before the first real release panel.
- **ADR-1340 AD-4:** `run.run_dir` names the archive. No field is added.
- **TECHNICAL-DESIGN-1340:** "superseded in part" pointers in sections 1.8, 2.2, 2.5, 3.0, 3.1, 3.2, 3.5 and 3.7.

**Sign-offs.** The #1340 sign-offs stand for the engine, the verdict contract and `--verify`. Sign-offs written for `3afc8df88` do not carry over; every slice needs its own.

**Startup gap.** Yes. #1340 should have said who may touch the panel's inputs, and should not have kept a context search built for another purpose. No code already merged is accepted on the strength of the rules that changed here.

## 9. What was checked

Run on 2026-12-29 with git 2.53.0 and bash 5.3.9 in a scratch folder, using the scripts at `3afc8df88` and a throwaway `prepare`.

| Question | Result |
|---|---|
| Does a swap between check and split get through today? | **Yes.** With one added line removed after `check-diff`, both steps exit 0 and the parts lack the line. |
| Does it with `prepare`? | No. The parts keep the line. |
| Does `prepare` give the same output on a real range? | Yes. `v0.6.0` to the current `main`: 793 files, 22 MB, 957 parts, byte-identical to the three-step route. 0.7 s against 1.0 s. |
| Do the context findings reproduce? | Yes. A committed file loads with `GIT_INDEX_FILE` set to a missing file, and a leftover submodule folder loads. |
| Does the runner's exit code survive the archive step? | Yes: with exit 6, with a failed move, and after a TERM signal. |

The architect repeated the split (793 files, 957 parts), the TERM case and the move, and ran `tmp_reaper.py` with a shifted clock: a folder written to within 24 hours is kept, and an idle one is removed.

**Only read, not run:** the vendor calls and their restriction flags, the threat from another account, macOS and bash 3.2. The 957 parts would mean 2,871 reviewer calls at HIGH; that cost is not part of this design.

## 10. Rulings

- **No conflict with a ruling by ScottThurlow was found** in the issue text supplied for this review.
- **Four decisions by the human-proxy are replaced.** They were made under #2654 ruling 3: the hardened context reader, the byte comparison, the "git tracks it" refusal, and leaving the second read of the diff to #2752. The findings behind them are answered in section 5.
- **No human ruling is needed now.** S3 changes a command that users type, so it takes effect only when the owner approves its code PR, which protected files require anyway. The PR body must state the change: without `--context`, the panel runs with no context. `pm-agent` confirms it before S3 is coded. S1 and S2 don't wait for that.

## Human Review Required

RISK: HIGH. This is the input to a release gate.
CONFIDENCE: HIGH for S1 and S2, MEDIUM for S3.
CHANGE CLASS: S1 and S2 additive; S3 structural, because it changes a public command.

- **S3, at its code PR:** the panel no longer finds a context file by itself. Approve or refuse that change of command.
- **Before the first real release panel:** its length and cost. 957 parts mean 2,871 calls, one after another. ADR-1340 ESC-2 covers this question.
