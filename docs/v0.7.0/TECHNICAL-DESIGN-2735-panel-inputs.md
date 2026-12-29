# Technical design: the panel makes its own inputs (#2735)

**Status:** revision 6, approved by the architect, 2026-12-29. In round 4, `code-reviewer` approved revision 5; `security-reviewer`, `reliability-reviewer` and the architecture sign-off were CONDITIONAL. Revision 6 answers round 4 and has not been reviewed yet.
**Trigger:** design review after two overseer bounces (#2209 ruling, 2026-12-26): PR #2753 at `d69d61dc6` and PR #2759 at `3afc8df88`.
**Question:** "What in our design should we reconsider?"
**Redesign count for this slice:** 1 of 2.
**Changes:** behaviour, four command interfaces, where files are kept, which files need the owner's approval, and slice scope. Section 5 names the bounce findings it answers.
**Amends:** ADR-1340 AD-1, AD-3, AD-4 and AD-6, and TECHNICAL-DESIGN-1340 (section 8).
**Out of scope:** how reviewer replies are parsed, merged and arbitrated (#2752 items 1 to 5). Item 6, the limits for the reviewer CLIs, is specified in ADR-1340 (d5) and built as its own slice.

## 1. Answer: redesign

### Why it bounced

| Bounce | Finding | What the previous round had done |
|---|---|---|
| #2753, F1 (high) | The PR-mode context file is tested for links, then opened again by path. | Added link tests to a file found by searching the checkout. |
| #2759, F1 (high) | The release diff is checked, then opened again by path to be split. The run folder's parent can be a link. | Added a second program that checked the diff file, then compared it byte for byte. |
| Both, F2 | The PR body itself reported open Codex highs. | Followed the rulings, which said to open the PR with the highs disclosed. |

### Shared cause

**The panel picks up its inputs from places in the checkout that it does not control, then adds checks to decide whether to trust them.** Each check left a way around it, and the next review found it. The context file got a link test, then a safer reader, then a "git tracks it" test; the release diff got a header count, then a byte comparison. Two things made it worse. PR mode and release mode are separate problems that shared one PR of about 2,100 added lines. And a PR that opens with a Codex high is certain to be bounced at HIGH, whatever its other merits.

### The new rule

1. **Make an input instead of finding it.** One process makes, checks and splits the release diff in memory.
2. **Ask for what can't be made.** The context file is named by the caller. The panel never searches for one.
3. **Keep the panel's own files where no branch can put anything.** That is `.git/hos/panel/`: git refuses any path under `.git` in a commit. It holds for run files and for state kept between runs, in both modes.
4. **Run the panel from code the PR author doesn't control.** No check inside a script helps if the script is theirs.

## 2. Threat model

| Who | What they can do | Position |
|---|---|---|
| **PR author** | Put any file, link or submodule in a branch. The operator may have left files behind from it. | **In scope**, if the panel runs from a trusted checkout (D8). If the PR's branch is checked out, its author controls `run_panel.sh` itself, and nothing in this design helps. |
| **Author of merged code in the release range** | Choose file names, attributes, `.gitmodules` and content in the diff. Change the panel's scripts or its exclusion list. | **In scope** for hiding changes from the reviewers. Changes to the panel itself need the owner's approval before they are merged (D9). |
| **Another account on the machine** | Create files in shared folders such as `/tmp`. | **In scope.** The panel keeps none of its run files there. |
| **Leftovers of an earlier run** | Leave a stale verdict. | **In scope** (a fault, not an attacker). |
| **The operator's own account, or anyone who can write to the clone** | Edit `scripts/run_panel.sh`, git's object store, `PATH` or the vendor CLIs. | **Out of scope.** No check inside the script can hold against someone who can edit the script. |
| **A reviewer CLI steered by text in the diff** | Runs as the operator's account, so it has the powers in the row above. All three CLIs are exposed. | **In scope, but solved by #2752 item 6, not by these slices.** |

**Item 6 is required in both modes, and high in both.** PR mode is more exposed than release mode, because any PR author can write the text. ADR-1340 (d5) lists what must hold. Today, in `run_panel.sh`:

| CLI | Start options today | Required |
|---|---|---|
| `agy` | No `--sandbox`. `run_second_review.sh` uses it because `agy` once changed files during a review (HOS#113). | `--sandbox` |
| `codex` | No `--sandbox`, so the operator's own configuration decides | `--sandbox read-only` |
| `claude` (triage reads the diff, the arbiter reads findings) | Starts in the repository, whose `.claude/settings.json` allows `git *` and `gh pr`. It keeps the GitHub token, loads the operator's MCP servers, and has no time limit. | No tools, no MCP servers, no settings or instruction files; the same token removal and time limit as the other two |

**Reading local files is part of item 6** (CWE-200; Codex: **high**, architect: medium in release mode, high in PR mode). A read-only sandbox can still read the disk. A steered reviewer could quote a local file in a finding, and the panel posts findings. Merged code can carry such text too. (d5) therefore requires proof with planted dummy secrets, and a CLI that fails it doesn't run. A model that merely declines to answer proves nothing, so the proof needs a control that does return a secret and a record of the denied read. **What stays:** a CLI has to read its own login file, and its settings file may hold a token too.

**Warning, in force now: don't run the PR panel on a PR from someone you don't trust.** Item 6 alone doesn't end it. It stays for as long as any reviewer in the panel can read a login or settings file with a token, unless ScottThurlow rules otherwise (section 10).

The "can edit the script" argument is used in two places only, and never to skip something cheap: files inside the run folder are opened by path after they are written, and `GIT_INDEX_FILE`, `GIT_DIR` and `TMPDIR` come from the operator's own shell.

## 3. Decisions

**D1. One process prepares the release input.** A new subcommand derives the range, makes the patch, checks it and splits it. The bytes it checks are the bytes it splits: they are one value in memory. It replaces the `patch` and `check-diff` subcommands and the separate `chunk-diff` run in release mode. The byte comparison is dropped, because it only existed to check a file passed between two programs.

**D2. All panel files live in `<git-common-dir>/hos/panel/`.** This is the "state folder". `git rev-parse --path-format=absolute --git-common-dir` names it, also from a linked worktree. Without `--path-format=absolute` git may answer `.git` or `../.git`, which breaks after a change of folder. HOS already keeps branch ownership records in `<git-common-dir>/hos/` for the same reason.

| What | Where | Slice |
|---|---|---|
| Release run folder | `mktemp -d` in `release/`, named `<head_sha>-<ts>.XXXXXX` | S1 |
| PR run folder | `mktemp -d` in the state folder, named `pr<N>-<ts>.XXXXXX` | S4 |
| PR ledger, sample log, sampling salt | the state folder | S4 |

- **No archive step.** The run folder stays where it was made. Mode 700 comes from `mktemp`, whatever the umask.
- **Release mode keeps no state.** It turns sampling off, so it needs neither the salt nor the log. The adversary pass always runs in release mode, so sampling had no effect there. ADR-1340 AD-6 allowed it but didn't require it.
- **Old files are not taken over** from `.ai-local`, because a PR may have put them there. An old ledger's findings are posted again until someone records them again: noise, not a gap. The panel makes a new salt. `OVERSIGHT_SAMPLE_SALT` still wins.
- **Cost:** folders grow until someone deletes them, as today. `git clean` no longer removes them.
- **Killed run:** TERM to the runner alone leaves the panel running to its end, as on `main`. It pays for the calls but posts nothing and writes only in its own folder. Ctrl-C stops both. NIT, open, to be recorded on #2752.

**Still in the checkout, and still open:** the validators' `summary.json` (#2735 item 3), the exclusion list and the files that the validators and `ip_check.py` read (#2752 items 9 and 14), and the advisory notes in `.claudetmp/panel/`. The notes are only written, never read back by the panel. A link left there could send them to another file (low, to be recorded on #2752).

**D3. No context file unless the caller names one.** The search through `.claudetmp/oversight` is removed. PR mode takes `--context <file>`. `oversight-orchestrator`, which has just written the file, prints the command with that flag.

- **The search is also wrong today.** It picks the highest step number among all files present. In this clone that is a file for step 2747, out of 129, whichever PR is under review.
- **Links are refused,** as ruling `2735 A` requires. The last three parts of the path must be exactly `.claudetmp`, `oversight` and one file name that matches `step*-panel-context.md`. The path is split at `/` before it is matched, so `*` never covers a `/` and `foo.claudetmp` is refused. The reader opens the folder above (`.` if the path has no more parts), then those three parts one after another without following a link, and reads a regular file from the handle it opened. This is the reader from `3afc8df88` without its search. The name pattern also refuses a handoff file, so D22 still holds.
- **No tracked-file test.** It guarded against a file the panel found by itself. **Residual:** a caller can name an ordinary file that a PR committed. That needs a person to choose it and a checkout that breaks D8. The panel prints the path with `printf %q`.

**D4. Release mode and PR mode ship as separate slices**, each with its own reviews.

**D5. No diff hash in the verdict.** #2752 item 12 suggests one. The verdict already records what decides the content: the two commits, the exclusion list and the code at `head_sha`. The exact bytes also depend on the git version and on local settings: `diff.algorithm` alone changes the hash. A hash compared by `--verify` would therefore fail in another clone without any fault. The hash of the split input stays in `chunk-manifest.json` in the run folder.

**D6. A failed `compose` is never read as a result.** Keep the check from `3afc8df88`: the exit code and the `result` field must agree. This covers a crash after a partial write.

**D7. The runner sets the working directory.** `run_release_panel.sh` changes to the repository root right after it has read its arguments, in both modes. The "run from the root" refusal is then not needed.

**D8. The panel runs from a trusted checkout.** `hos-review-pr.md` already forbids running HOS tools from a PR worktree (#2287). The runbook and `run_review_chain.sh --pr` do the opposite: they work with the PR's branch checked out.

- **PR mode:** run it from a new linked worktree of the default branch (command in section 4). A fresh clone also works, but its ledger, salt and sample log are lost when it is deleted, so use a worktree if they must be kept. Never check out a PR's branch in it. Keep it beside the clone, because the temp folder is emptied after 24 hours, and remove it when the PR is closed.
- **Release mode:** run it from a fresh clone whose `HEAD` is the candidate.
- **Why not the everyday clone:** git leaves ignored files and submodule folders behind when it switches back to the default branch. A leftover submodule named `json`, in `scripts/oversight/` or at the root, then runs as code when a panel script imports `json` (CWE-427; Codex: **high**, architect: medium, because someone must first fill in a PR's submodules). Reproduced in a reused clone. In a new worktree of the same clone it is gone. The state folder is shared between worktrees, but no code is loaded from it.
- **What a linked worktree still shares with the everyday clone:** git's `config`, `hooks/` and `info/` (and the objects and branches). A hook there does run when the worktree is made (reproduced). No branch can write to these, only the operator's account, which is out of scope (section 2). A fresh clone shares none of them.
- **Fits #2287:** that rule forbids running tools from a PR's worktree. This one holds the default branch. S3 says so in `hos-review-pr.md`, and removes what leads people to the PR's branch: the PR number becomes required, because guessing it only works on that branch. `run_review_chain.sh --pr` prints the panel command instead of starting the panel.
- **This is a rule for the operator, not a check.** The PR author could edit a check inside `run_panel.sh`, so none is added. It takes effect when ScottThurlow approves the S3 code PR. It narrows the "in which clone" part of ADR-1340 ESC-2; who runs the release panel and what it may cost stay open there.
- **Still open:** the leftover submodule in every other HOS tool that runs from a reused clone (same two ratings, to be recorded on #2752). It doesn't block a release panel.
- **Cost in PR mode, reproduced:** `ip_check.py` reads files from disk. From the default branch it returns a clean result for a file that the PR adds. S3 therefore prints in the panel summary that `ipcheck` did not read the PR's version. The same check still runs as a validator before the PR opens. **Medium**, open under #2752 item 14.

**D9. The rule: the panel loads code and configuration from this repository only from places where the owner approves every change.** Today that isn't so. A merged PR that no human approved could change any "No" row below. **The table is not complete.** Every review round found another entry, so S0b tests the rule with a trace instead of trusting a list.

| What a release run uses from the repository | Owner approves today? |
|---|---|
| Exclusion list, `run_release_panel.sh`, `run_panel.sh`, `panel_logic.py`, `release_panel_logic.py` | No |
| 19 validators (`ip_check.py` is one), the semgrep rules, `lib/detect_stack.sh`; in PR mode also `validation_logic.py` | No |
| A new Python file named like a standard module, in `scripts/oversight/`, in `scripts/` or at the root; `scripts/__init__.py`, loaded by the script that writes the verdict | No |
| `.npmrc`, `package.json` and `node_modules/` at the root, read by the `npx` check for JavaScript tools | No (none exists today) |
| `requirements*.txt` at the root or in `requirements/`: in a fresh clone the validators first build their Python environment and install these with `pip`, which can run code | No (none exists today) |
| `scripts/automation/lib/`, only if the tool check itself is suspended with an `until-closed` condition | No (no such suspension today) |
| `run_validators.sh`, `schema.py`, `ensure_venv.sh`, `run_with_retry.sh`, `vendor_invoke.sh`, the audit log helpers, `gates/`, `scripts/framework/`, `bootstrap/` | Yes |

**Effect** (CWE-345, CWE-427; **high** for Codex, `security-reviewer` and the architect). A list that names itself and a changed file hides both, and verdict and `--verify` say PASS (reproduced). The validators run after the parts are written and before they are read, so an edited one could change the parts, or the script that writes the verdict.

- **S0 protects the places:** `scripts/oversight/**`, `scripts/run_panel.sh`, `scripts/run_release_panel.sh`, `.npmrc`, `package.json` and `node_modules/**` go into `protected_surfaces.txt`. A folder rule also covers new files; a list of names doesn't. No code is added. The last three can't be avoided by starting elsewhere, because `npx` looks for the project's own tools.
- **S0b stops loading from the other known places:** no Python that a panel run starts looks in the repository root. Inline Python (`-`, `-c`) starts with `-I` in `run_panel.sh`, `run_validators.sh`, `lib/audit_log.sh` and `bootstrap/get_app_token.sh`, which runs with the login token at hand. `PYTHONSAFEPATH`, used in `run_validators.sh` today, does nothing before Python 3.11, and HOS allows 3.10. `release_panel_logic.py` appends the folder `scripts/framework` to its path instead of inserting the root, and imports `require_human_approval` by that name; `scripts/__init__.py` is then not loaded. `run_panel.sh` sets the existing switch `HOS_SKIP_PROJECT_REQUIREMENTS=1` for the validators.
- **The audit log is started by path:** `python3 -I "$repo/scripts/oversight/lib/audit_log.py" write` (or `read`). `-I` together with `-m scripts.oversight.lib.audit_log` fails with `ModuleNotFoundError`. It is the only `-m` call of a repository module in a panel run; `-I -m venv` in `ensure_venv.sh` works. `run_with_retry.sh` hides a failed audit write today. It now prints a warning to stderr and goes on. `run_panel.sh` keeps the validators' stderr in `errors.log` and repeats that warning.
- **`until-closed`:** nothing loads `scripts/automation/lib/` unless `contract/gate-suspension.md`, a protected file, suspends `tools` with `until-closed`. An S0 test refuses such a line; a date still works.
- **S0b's acceptance is a recorded trace.** Run the panel with stub reviewer CLIs in a fresh clone under `strace -f -e trace=openat,execve`: release run, `--verify`, PR mode, and one retry. The reviewed change touches one test folder only, so every other repository file that is opened is code or configuration. Attempts to open a missing file count too. A `tsconfig.json` is in place and `tools` isn't suspended, so that the `npx` check runs. **Each file must be protected or listed in the PR as an accepted residual with its reason.** Known residuals: `.gitattributes` (section 5) and `.mailmap`, which git reads as data. The S0b PR records the list; it is repeated after S3, before the first real release panel. **What a trace can't show:** paths that weren't taken (another stack, tool or error), files looked for only by listing a folder or testing whether a name exists (`requirements*.txt` was found by reading the code), other platforms, and the vendor CLIs' own configuration (item 6).
- **Cost for the owner:** in 90 days, 153 of 323 merges to `main` touched a protected file. S0 adds 17, about 6 a month. Protecting only the files that run today would add 8, but would let a new file in; revision 4's five files would add 1. The three npm names add none.
- **S0 takes up questions that already wait for ScottThurlow.** ADR-1935 ESC-1 asks him to accept more approvals, and no answer was found. #1935 was moved out of v0.7.0 on his instruction (2026-10-25). #2716 asks him whether to protect `second_review_logic.py` and `validation_logic.py`. S0 brings part of this forward and goes further: ADR-1935 would leave 8 files in `scripts/oversight/` unprotected. Approving S0 answers ESC-1 for S0's files only, and #2716 for those two files. If he approves it, #1935 must keep the folder rule; if not, nothing here binds #1935.
- **Not chosen:** `-I` alone, because it doesn't stop an edited validator; making the parts after the validators, because code that has run as the operator can change anything later; the last tag's list, because `v0.6.0` has none.
- **What this doesn't give.** The approval is a person reading a diff, not a proof. `claude` still loads the hooks in `.claude/settings.json` until #2752 item 6 lands. Code merged before S0 had only the normal review: **still open** (Codex's high; architect: medium) until the owner approves the S0 PR. That PR lists every commit since `v0.6.0` to the files in the "No" rows, and shows that the exclusion patterns still equal ADR-1340 AD-3 and that no file has a standard module's name (true today).

## 4. Interfaces

### `release_panel_logic.py prepare`

`prepare --base <sha> --head <sha> --exclusions <file> --cap <bytes> --out-dir <dir> [--cwd <dir>]`

1. Derive the range with `derive_range`. Refuse if it is not `OK`, or if it differs from `--base` and `--head`.
2. Make the patch with `release_patch` (options as at `3afc8df88`). They include `--text`, so git never writes "Binary files differ" in place of a change; step 3 then refuses real binary content.
3. Refuse an empty patch, paths that don't match the reviewed list, a section count that doesn't match, NUL bytes and text that isn't UTF-8.
4. Split the same bytes with `panel_logic.chunk_diff`, imported and not copied. Also refuse if any of the output files below already exists, so parts from an earlier run are never reused.
5. Only then write `reviewed-files.txt`, `pr.diff`, `chunks/chunk-NNN.diff` and `chunks/chunk-manifest.json`, in today's formats, with the manifest last.

Exit 0 means that everything is written. Every other exit means "refused" and stops the caller, with the reason on stderr. Callers must not read a meaning into the number. Files may be left behind after a crash, but without a manifest nothing uses them.

### `run_panel.sh`

| Mode | Slice | Change |
|---|---|---|
| Release | S1 | `PANEL_RUN_DIR` is required and must be an existing folder; without it the panel stops. Sampling is off. |
| Release | S2 | `panel_fetch_diff` calls `prepare`, and fills `REVIEWED` and `CHANGED_FILES` from `reviewed-files.txt`. The second `derive-range` call and its comparison in shell go away. |
| Both | S2 | The `chunk-diff` line becomes a call to `panel_chunk_diff`. PR mode runs the same command as today. Release mode requires `chunks/chunk-manifest.json` and stops without it. |
| Both | S0b | The three inline Python scripts start with `python3 -I -` (D9). In release mode the validators get `HOS_SKIP_PROJECT_REQUIREMENTS=1`, and their stderr goes to `errors.log`. |
| Both | S2 | Exports `GIT_NO_REPLACE_OBJECTS=1` and `GIT_GRAFT_FILE=/dev/null`, from `3afc8df88`, for the validators and `ip_check.py`. PR mode changes too; ADR-1340 (d7) allows it. |
| PR | S3 | New `--context <file>` (D3). Any refusal or failed read stops the panel. With no flag, the panel says that no context was given and goes on. With `--release-range` it is a usage error. |
| PR | S3 | The PR number is required, also with `--record` and `--reset`. The summary comment says that `ipcheck` did not read the PR's version of the files. |
| PR | S4 | Run folder, ledger, salt and sample log move to the state folder. `--record` and `--reset` keep their form. |

No new argument-length risk: the file list reaches `jq` with `--rawfile`, and `agy` and `codex` prompts go through stdin. The triage and arbiter prompts still go to `claude` as one argument, which Linux limits to 128 KiB. A large release can pass that limit after all the reviewers have been paid for; the run then stops without a verdict. Item 6 moves those prompts to stdin.

### `run_release_panel.sh`

- Creates the run folder after the range is derived and exports its absolute path as `PANEL_RUN_DIR`. It prints the path, as today.
- `compose` needs no new argument: `run.run_dir` is the run folder itself.
- Exit codes keep their numbers. Exit 5 gains two reasons: `run-dir-failed` and `compose-failed`. `run-dir-exists` is not added. A refusal by `prepare` still ends as `panel-artifact-missing`, with the real reason above it (#2752 item 16 stays open).

### `run_review_chain.sh --pr <N>` (S3)

Validators and second review run as today. Step 3 then prints one command, joined with `&&` so that a failed step stops the rest. `<root>` is the absolute path from `git rev-parse --show-toplevel`, and paths are printed with `printf %q`: `cd <root> && git fetch origin && git worktree add --detach <root>/../panel-pr<N> origin/main && cd <root>/../panel-pr<N> && bash scripts/run_panel.sh <N>`.
If the folder exists, `git worktree add` fails and no panel starts. For a second round on the same PR it therefore also prints: `cd <root>/../panel-pr<N> && git fetch origin && git checkout --detach origin/main && bash scripts/run_panel.sh <N>`. That is only for a worktree made by the first command, in which no PR branch was checked out; otherwise remove the folder and start again. A last line says to add `--context <absolute path>` if there is a context file. It starts nothing and writes no "panel done" marker. The exit code is 0 if the earlier steps passed. `--dry-run` prints the same.

## 5. What happens to each finding

Severity is as reported; where the architect disagrees, both ratings stand. "Moot" means that the mechanism with the problem is gone. "Fixed" means at the end of the named slice.

### Bounces and open highs

| Finding | Severity | Result |
|---|---|---|
| #2753 F1: context file checked, then reopened (CWE-367) | High | **Fixed**, S3: opened once, read from that handle |
| #2753 F2, cause: a patch that keeps its headers but loses lines passes (CWE-345) | High | **Moot**, S2 |
| #2759 F1: diff checked at line 391, reopened at line 606 (CWE-367) | High | **Moot**, S2 |
| #2759 F1: the run folder's parent can be a link or be replaced | High | **Fixed** for other accounts and for anything a branch can hold, S1 (release) and S4 (PR). The same holds for the runner opening the verdict and body again by path (S1). The operator's own account is out of scope. |
| #2735, first ruling `2735 A`: the context file is a link to a local file, which then goes to the vendors (CWE-59) | High | **Fixed**, S3: links are refused (D3) |
| Both F2: a PR opened with its own review unresolved | n/a | Process, see section 6 |
| `GIT_INDEX_FILE` hides a tracked context file (CWE-345), item 28; leftover submodule at `.claudetmp/oversight` (CWE-345), item 29 | Item 28: high (Codex). Item 29: SHOULD_FIX | **Moot**, S3 |

### #2735 gap list

| Items | Result |
|---|---|
| 7, 9, 11, 12, 13 | **Fixed**, S2, reusing the code and tests from `3afc8df88` |
| 10: binary files | **Half fixed**, S2. Changes are no longer lost without a word: `main` drops NUL bytes and counts the file as reviewed. But any binary or non-UTF-8 file still stops the release, now before the reviews and by name. The file with NUL bytes that `main` lets through is refused too. The way out is an exclusion that the owner approves (S0). Naming binaries to the reviewers instead is **still open** (low; no such file is tracked today). |
| 2, 3, 4, 5, 6, the open part of 8, and `.gitattributes` hiding lines from the size count | **Still open**, unchanged |

### #2752 items

| Item | Severity | Result |
|---|---|---|
| 1, 2, 5 | High | **Still open. All three must land before the first real release panel,** because each can turn a must-fix into a PASS. |
| 4 (a must-fix from one reviewer still gives PASS) | Medium | **Still open, and needs a ruling by ScottThurlow** before the first real release panel (section 10) |
| 3, 7, 8, 11, 13 | Medium | **Still open** |
| 9, 14 (exclusion list, scripts and files read from the working tree) | Medium / Low | **Still open.** A fresh clone (D8) avoids both in release runs. In PR mode, 14 is now medium for `ipcheck` (D8). |
| 6 (reviewer CLIs start in the repository) | Medium, now high in both modes | **Still open.** Must land before the first real release panel (section 2). |
| 10, 15, 16, 20, 22 | Low | **Still open** |
| 21 (shallow file added late; committed salt) | Low | Salt: **fixed**, S4. Shallow file: **still open**. |
| 12 (diff swapped; verdict not tied to the bytes) | High (Codex) | **Moot** for the swap (S2). No hash (D5). |
| 17 (context race) | High (Codex) | **Fixed**, S3 |
| 18 (PR commits an ordinary context file) | Medium, later high | **Fixed**, S3: never loaded by itself. Residual in D3. |
| 19 (control codes in printed names) | Medium | **Moot** for the found file name, S3. The PR title line is **still open**. |
| 23, 27 (test gaps in the context reader) | Test gap | **Fixed**, S3: the reader comes back, so both tests are needed |
| 24 (crashed verdict step accepted) | High (Codex) | **Fixed**, S1 |
| 25 (`.ai-local` link moves the run folder) | Low | **Moot**, S1 (release) and S4 (PR) |
| 26 (old text in TECHNICAL-DESIGN-1340) | Low | **Fixed** by this document and the pointer in section 8 |
| 30 (`compose` copies the file named in `summary_body_path`) | Not rated | **Fixed**, S1: planting that file needs the operator's account |
| 31 (gap between the folder check and its creation) | Medium (agy) | **Moot**, S1 and S4 |
| 32 (planted pipe), 33, 35, 36 (context folder check, order and messages) | NIT / NIT / Low / NIT | **Moot**, S1 (32) and S3 |
| 34 (PR ledger can be committed) | NIT, now **high** (CWE-345): it silences must-fix threads and the exit code | **Fixed**, S4 |

### Design reviews

All findings on revision 2 were answered in revision 3. One stays **open**: the panel runs on after TERM to the runner (NIT, D2). Outside review of revision 3:

| Finding | Severity | Result |
|---|---|---|
| The candidate supplies its own exclusion list (CWE-345), and other code the panel runs (CWE-345, CWE-427) | High (Codex, `security-reviewer`, architect) | **Fixed only for the routes named in D9 and those the trace shows,** for changes merged after S0 and S0b. Routes that a trace can't show: **still open, high**, until ScottThurlow accepts the remainder with the S0b PR. Code merged before S0: **still open**, high (Codex), medium (architect), until he accepts it with the S0 PR. Both come before the first real release panel. |
| A leftover submodule runs as code (CWE-427) | High (Codex), medium (architect) | **Fixed** for the panel by D8, S3, if the operator follows it. **Still open** for other tools, same two ratings. |
| Reviewers can read local files and their findings are posted (CWE-200) | High (Codex); architect: medium in release mode, high in PR mode | **Still open** until #2752 item 6; must land before the first real release panel. Login and settings files need a ruling (section 10). |
| Relative git folder; binary diffs not mentioned; PR summary change missing from the ADR; when the runner changes folder | Medium (agy) | **Fixed** in the text. The binary point was only unclear: `--text` was already required. The runner already used absolute paths, so an early start in a subfolder didn't fail; changing folder at the start is simpler. |
| Round 3 on revision 4: dummy-secret proof can pass by accident; trusted checkout settles part of ESC-2; two exports in PR mode; D17; worktree commands | SHOULD_FIX to NIT | **Fixed** in the text (section 2, D8, section 4, S4, ADR-1340 (d5) to (d7)) |
| Round 4 on revision 5: `scripts/__init__.py`, `.npmrc` and `scripts/automation/lib` missing from D9 (CWE-345, CWE-427) | High (`security-reviewer`) | The three routes and a fourth (`requirements*.txt`, found by the architect): **still open** until S0 and S0b land. Unknown routes: the first row of this table. |
| Round 4: `-I` with `-m` stops the audit log; S0 doesn't name the waiting questions | Medium; SHOULD_FIX | **Fixed** in the text (D9, "Human Review Required") |
| Exit codes of `prepare`; item 6 "out of scope"; path rule of `--context`; `run_review_chain.sh` interface | Low (agy) | **Fixed** in the text |

## 6. Slices

Each slice starts from fresh `main`. Nothing at `3afc8df88` is merged as it stands. Sub-issues inherit a redesign count of 1.

| Order | Slice | Reuse from `3afc8df88` | Leave behind |
|---|---|---|---|
| **S0** | The six entries of D9 in `protected_surfaces.txt`, `CODEOWNERS` regenerated, the same entries in `docs/AGENT-IDENTITY.md` section 9.0, and tests that list a validator as unprotected. The PR shows what D9 asks for. About 5 files. | Nothing | n/a |
| **S0b** | Repository root off Python's path, no project requirements, visible audit failures (D9): the four shell scripts, `run_with_retry.sh`, `release_panel_logic.py`, tests. About 8 files. The PR contains the trace. | Nothing | n/a |
| **S1** | Release run folder, no sampling, `compose` exit check, working directory. `run_release_panel.sh`, a few lines of `run_panel.sh`, tests. About 5 files. | The `compose` check (exit code against `result`) and its tests; the printed remedy for `NO_TAG` | `run-dir-exists`; `mkdir -m 700` in both scripts |
| **S2** | `prepare`. `release_panel_logic.py`, `run_panel.sh`, tests. About 7 files. | `run_git`, `changed_files`, `release_patch` with all its options (also `--no-color`), the path and section checks, the text checks, the two exports, `--rawfile`, and their tests, also for a swapped file name (#2735 item 13), a long file list and a file that becomes a folder | `patch` and `check-diff`; the second patch and byte comparison; the run-from-root refusal |
| **S3** | `--context`, required PR number, trusted checkout. `run_panel.sh`, `panel_logic.py`, `run_review_chain.sh`, `oversight-orchestrator.md` and `hos-review-pr.md` (written by the worker session), the `[PR#]` in the closing text of `bootstrap/hos_install.sh` (now `<PR#>`), runbook, METHODOLOGY, `DECISIONS.md`, tests. About 12 files. | `read-context` from the point where it opens the folders, with its tests for links, pipes and swaps; the rule that release mode loads no context | Its search and its tracked-file test |
| **S4** | PR mode's files move to the state folder. Path lines of `run_panel.sh`, runbook, pointers in SPEC-78, a `DECISIONS.md` entry (D17 places the salt in `.ai-local/sample.salt`), tests. About 6 files. | Nothing | n/a |

S0 goes first, so that the owner approves every later change to the panel. S0b needs only S0. S2 needs S1, and S4 needs S1's folder. S3 stands alone. **#2752 item 6 is its own slice and should come right after S0:** of the gaps a PR author can reach today it goes furthest, because it leads to the operator's account. It touches none of the same lines.

**Between slices** nothing on `main` gets worse. Until S0 and S0b, merged files outside the protected places can still run inside the panel. After S1 the diff is still opened twice, but in a folder no branch can reach. Until S3, a release run can still pick up an unrelated step's context file. Until S3, PR mode still searches for a context file and follows a link there, and the runbook doesn't mention D8. Until S4, the two highs in PR mode stay open in the code. All of this is so today. From S3 to S4, PR mode's output and ledger lie in the panel's own worktree, so keep it while the PR is open. The installer still makes `.ai-local/panel` and a salt that nothing reads after S4; harmless, to be removed with #2635.

**First real release panel:** only after S0, S0b, S1, S2, S3 and #2752 items 1, 2, 5 and 6, and the two rulings in section 10. It runs from a fresh clone. S4 is not needed for it.

**What differs next time:**

- Each PR covers one mode and one mechanism.
- No PR opens with an open Codex high, unless that high needs the operator's own account and section 2 rules it out. The PR body then cites section 2. The overseer may still bounce it, and the worker answers with `/hos dispute` and the same reason.
- If a finding can only be answered by another check on a file from the checkout, stop and return to this design.

## 7. Tests

Every test marked **(R)** must fail when the fix is reverted. No test may start a real vendor CLI. `TMPDIR` points inside the test folder.

**S0**
- **(R)** A change to each file that S0 protects, and a new `scripts/oversight/json.py`, needs the owner's approval. So do `.npmrc`, `package.json` and a file in `node_modules/`. `CODEOWNERS` is current. `contract/gate-suspension.md` has no `tools` suspension with `until-closed`.

**S0b**
- **(R)** One planted file per route (`glob.py`, `json.py` and `hashlib.py` at the root, `scripts/framework.py`, `scripts/__init__.py`): a run with stub CLIs, one retried, loads none of them, in both modes, in `compose`, in `--verify` and when a token is made. The retry is still logged. No inline Python in the four shell scripts starts without `-I`.
- **(R)** A planted root `requirements.txt` is not installed when the panel builds the Python environment (stub `pip`). **(R)** The audit write fails: the run goes on, and the panel prints the warning. The trace (D9) is recorded in the PR and is not a repository test, because `strace` exists only on Linux.

**S1**
- **(R)** `compose` writes a PASS and then crashes: exit 5, `compose-failed`, nothing printed from the file, nothing posted.
- **(R)** Exit code and `result` disagree, in both directions: the same.
- **(R)** On a fresh clone, and with `.ai-local` as a link to another folder, a MEDIUM release run finishes and creates nothing in `.ai-local` or behind the link.
- The run folder lies under `.git/hos/panel/release`, has mode 700 with umask 0, and is still there after PASS, FAIL and a crash. `mktemp` fails: `run-dir-failed`, and the panel never starts. Called from a subfolder, and from a linked worktree: right working directory, and `PANEL_RUN_DIR` and `run.run_dir` are the same absolute path. `--verify` works from a subfolder too. Release mode without `PANEL_RUN_DIR` stops. PR mode keeps its folder name.

**S2**
- **(R)** `pr.diff` is changed after `panel_fetch_diff` returns: the parts sent to the reviewers still hold the original line. This fails if release mode goes back to splitting the file.
- **(R)** One test each for a hidden submodule change, a replaced object, a graft, a forged commit-graph, `color.diff=always`, NUL bytes and text that isn't UTF-8. A text file marked `binary` in `.gitattributes` is shown in full.
- **(R)** A file that became a folder with an excluded file in it, and a section count that doesn't match, are refused.
- **(R)** A reviewed list longer than 128 KiB reaches `panel-release.json` complete.
- `compose` fails a list with the right count but one wrong name. Release mode without a manifest stops before any reviewer. Any refusal writes nothing. An existing manifest is refused. On one fixture, `prepare` writes the same parts as `chunk-diff`. PR mode's command line is unchanged. HEAD or the tag moved after the pin: refused.

**S3**
- **(R)** A context file is committed on the PR branch and no flag is given: its text is in no prompt. Repeat with a leftover submodule folder.
- **(R)** `--context` with a link to a file outside the clone, a link to a file inside it, and a linked `.claudetmp` or `oversight` folder: each refused, and no reviewer starts. A pipe is refused without waiting. The link cases also run with `--dry-run`, and an unexpected exit from the reader stops the panel (#2752 items 23 and 27).
- With the flag, exactly that file is used, even when a higher step exists. Refused: a handoff file name, a missing file, `foo.claudetmp/oversight/step1-panel-context.md`, `.claudetmp/oversight/step1/x-panel-context.md`, and `--context` in release mode. A path that starts with `.claudetmp/` works.
- Without a PR number the panel stops, also when the current branch has a PR. `run_review_chain.sh --pr` prints both commands with absolute paths, also from a subfolder, exits 0, starts no panel and writes no marker. If the fetch fails or the folder exists, the first printed command starts no panel.
- **(R)** A clone holds a leftover submodule `json` in `scripts/oversight` and at the root. The panel, started from a new worktree made with the printed commands, doesn't run it.
- The command in `oversight-orchestrator.md` names the file it has just written, with its absolute path. The PR summary says what `ipcheck` did not read.

**S4**
- **(R)** A committed ledger in `.ai-local/panel` silences nothing: the thread is posted and the exit code is 3. Repeat with a leftover submodule folder there.
- **(R)** `.ai-local` is a link, and `.ai-local/panel` is full of planted run folders with links for the parts: every part reaches the reviewer unchanged, and nothing is written behind the links.
- `--record`, then a second run, still silences that finding. `--reset` removes it. This also works from a linked worktree. A fresh clone makes its own salt and log. A salt in `.ai-local` is ignored.

## 8. Amendments

Written with this approval, so that no code slice carries a design change:

- **ADR-1340 AD-1, carve-out (d):** splitting by mode (S2), `--context` and the PR number (S3), the state folder (S1, S4), required limits for the CLIs and proof that they can't read local files (#2752 item 6), trusted checkout (S3), the two exports in PR mode (S2), Python without the repository root (S0b; the trace is in AD-3), the threat model, and what must land before the first real release panel.
- **ADR-1340 AD-3:** the owner approves changes to the list, the panel's scripts, all of `scripts/oversight/` and three npm names (S0); S0b tests the rule with a trace. **AD-4 and AD-6:** `run.run_dir` names the run folder in the state folder, no field is added; no sampling in release mode.
- **TECHNICAL-DESIGN-1340:** "superseded in part" pointers in sections 1.8, 2.2, 2.5, 3.0, 3.1, 3.2, 3.4, 3.5, 3.6 and 3.7.

**Sign-offs.** The #1340 sign-offs stand for the engine, the verdict contract and `--verify`. Sign-offs written for `3afc8df88` do not carry over; every slice needs its own.

**Startup gap.** Yes. #1340 should have said who may touch the panel's inputs, and should not have kept a context search built for another purpose. No code already merged is accepted on the strength of the rules that changed here.

## 9. What was checked

Run on 2026-12-29 with git 2.53.0 and bash 5.3.9 in a scratch folder, using the scripts at `3afc8df88` and a throwaway `prepare`.

| Question | Result |
|---|---|
| Does a swap between check and split get through today? | **Yes:** both steps exit 0 and the parts lack the removed line. With `prepare` the parts keep it. |
| Same output from `prepare` on a real range? | Yes. `v0.6.0` to the current `main`: 793 files, 22 MB, 957 parts, byte-identical to the three-step route. 0.7 s against 1.0 s. |
| State folder: can a branch put anything there? Does it last? | No: git refuses `.git` and `.GIT` paths and a submodule name with `..`. It survives `git clean -xdff`, is the same from a linked worktree, and its `mktemp` folder has mode 700 with umask 0. |
| Do links in PR mode's `chunks` folder lose text on `main`? | Yes. With two links to one file, the first part's text is gone and the exit code is 0. |
| Does a leftover submodule named `json` run as code? | In a reused clone yes, from `scripts/oversight` and from the root. In a new worktree of that clone, no. |
| Exclusion list, and modules planted at `dc940f6a6` (D9)? | The list can hide itself; the comment shows the patterns, but no names of hidden files. A module at the root runs through `python3 -`, `python3 -c` and `audit_log.sh`, and `scripts/framework.py` through `release_panel_logic.py`. With S0b's change none of them runs. |
| Trace of a full stub run at `d15666b98` (Linux, strace)? | It works: 23 s, and it shows `scripts/__init__.py`, `scripts/automation/lib`, `.npmrc` and the missing `package.json`. With S0b's edits, release and PR mode finish with six planted files in place and load none of them; `--verify` and token minting were not traced. What is left unprotected: the npm names (S0), `.gitattributes`, and `.mailmap` (git looks for it; names only). For the audit log, `-I -m` fails; by path a retry is logged. A merged `package.json` that names `tsc` runs its own script, and with `script-shell` in `.npmrc` that program runs instead. A root `requirements.txt` reaches `pip install` (stub), and the switch stops it. |
| Owner's cost, and the printed worktree commands? | Cost: counted per merge on `main`, 2026-09-30 to 2026-12-29 (last 30 days: 6 of 97). Commands: in a throwaway repository they work from a subfolder; with an existing folder the first stops and the second updates the worktree. |
| Does the reader in D3 refuse links? `ip_check.py` for a file that isn't on disk? | Yes: file outside, file inside, both folders, a pipe. `ip_check.py`: score 0, no findings, exit 0. |

**Only read, not run:** the vendor calls, the threat from another account, macOS and bash 3.2, and an edited validator that changes the parts (from the order of the calls). The restriction flags were checked in each CLI's `--help` only; their effect is for item 6 to prove. The 957 parts would mean 2,871 reviewer calls at HIGH; that cost is not part of this design.

## 10. Rulings

- **No conflict with a ruling by ScottThurlow was found** in the issue text supplied for this review.
- **Two decisions by the human-proxy are replaced.** They were made under #2654 ruling 3: the byte comparison and the "git tracks it" refusal. A third, leaving the second read of the diff to #2752, was withdrawn by the human-proxy on PR #2759 (2026-12-29 11:04Z). That comment also asks to fix the second read, `GIT_INDEX_FILE` and the leftover submodule, unless a redesign makes them moot; this one does. The findings are answered in section 5. The ruling to refuse links and the hardened reader both stay.
- **Two rulings are needed from ScottThurlow. They block no slice, only the first real release panel.**
  1. **#2752 item 4.** If one reviewer reports a must-fix (`tier1`) and no other reviewer reports it, does the release fail? Today it passes: ADR-1340 counts only findings that two reviewers share. **Recommendation: fail.** The cost is that one false alarm stops a release until someone deals with it, and release mode has no way to do that yet.
  2. **Login and settings files (#2752 item 6).** Each reviewer program needs its own login file, and its settings file may hold a token too. Hostile text in the reviewed code might get the reviewer to put that login or token into a finding, which the panel posts on GitHub. If tests show that a reviewer can read none of your other files but can still read these, may it run (a) in release panels, which review merged code only, and (b) in PR panels on a PR from someone you don't trust? **Recommendation: (a) yes, (b) no.** The warning in section 2 stays until you say otherwise. The question falls away for a CLI whose reviewer can't read any file with a token.

## Human Review Required

RISK: HIGH. This is the input to a release gate.
CONFIDENCE: HIGH for S0, S0b, S1 and S2, MEDIUM for S3 and S4.
CHANGE CLASS: S0, S0b, S1 and S2 additive; S3 and S4 structural, because they change a public command and where files are kept.

- **S0, at its code PR:** from then on every PR that changes `scripts/oversight/` or the two panel scripts needs ScottThurlow's approval: about 6 more PRs a month. Approving the PR accepts that, and the panel code merged before it (D9). **It also takes up questions you already have:** it answers ADR-1935 ESC-1 for these files only, brings that part of #1935 back into v0.7.0 although you deferred #1935, and settles #2716 for `second_review_logic.py` and `validation_logic.py`. If you approve, #1935 must later keep the whole folder protected. If you refuse, those questions stay as they are and the finding stays open. **Recommendation: approve.** Protecting only the files that run today costs about 3 a month, but lets a new file in.
- **S0b, at its code PR:** the trace shows every repository file that the panel loaded in the test runs. It can't show a route that no test run took (D9). Accept that remainder, rated high, before the first real release panel? **Recommendation: accept, if the trace lists no unexplained file.**
- **S3, at its code PR:** the panel no longer finds a context file by itself, the PR number is required, `run_review_chain.sh --pr` no longer starts the panel, and the panel runs from a trusted checkout: a new worktree of `main` for a PR, a fresh clone for a release (D8, narrows ESC-2). Approve or refuse these changes. The PR body must state them. `pm-agent` confirms them before S3 is coded.
- **S4, at its code PR:** PR mode's output and ledger move from `.ai-local/panel` to `.git/hos/panel`, and old ledgers are not taken over. Same procedure.
- **Before the first real release panel:** the two rulings in section 10, and the panel's length and cost. 957 parts mean 2,871 calls, one after another. ADR-1340 ESC-2 covers the second question, and who runs it.
