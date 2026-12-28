# Technical design: gates must not pass on input they did not read (#2747, part 2)

**Status:** revision 1, approved by the architect with corrections (section 7).
**Trigger:** design review after two overseer bounces (#2209 ruling, 2026-12-26): PR #2754 at `1524a9f50` and PR #2756 at `32881e43f` ("r2" below).
**Question:** "What in our design should we reconsider?"
**Redesign count for this slice:** 1 of 2.
**Out of scope:** running the gates and validators from the base commit. That is a separate design on #2747.

---

## 1. Answer: redesign

There was no design document before this one. Each round fixed the cases a reviewer had named, and the next round found more cases of the same two kinds.

### Why it bounced

| Bounce | Secret scan | `bash_check` |
|---|---|---|
| #2754 | The gate read the working copy, not the staged text. | A here-string was taken for a heredoc. |
| #2756 | The fix asked `git diff` whether the two are the same. Git can be told not to say. | Two more ordinary lines were taken for a heredoc (reviewed as high, not in the bounce text). |

### Common cause

**The gate decided what to read, or what to skip, by inferring it.** If the inference was wrong, the text was skipped and the gate still passed.

- **Secret scan:** it scanned the working copy and inferred that this is what git holds. Links, encodings, folders and stale copies each needed their own patch.
- **`bash_check`:** it inferred from regular expressions where heredoc text begins and ends. That is a parsing problem, so there is always another line that fools it.

### The new rule

1. **Read the bytes that the selector names.** If git names an object, read that object.
2. **Skip nothing on a guess.** The only text left unread is a comment line in `bash_check` (section 2.1).
3. **Refuse what can't be read, and name it.** Never pass it.

### What was measured

All of this was run on 2026-12-28 with git 2.53.0 and detect-secrets 1.5.0, in scratch folders.

| Question | Result |
|---|---|
| False findings in this repo if `bash_check` skips no heredoc or string text | **1** in 95 `.sh` files (26,816 lines): prompt text in `scripts/framework/validate_scripts.sh:195`, which S1 rewords. The other 4 lines it reports are real, in 2 files that already fail `--all` on `main`. This assumes that the scanner has its own `.py` file; left inside the gate, it reports its own 3 patterns. `packs/` has no `.sh` files. |
| The same on 928 different `.sh` files from this machine (system scripts and other projects) | No false findings, apart from copies of the gate itself and one of our own test probes. |
| Is heredoc text always harmless text? | **No.** `${x^^}` in a heredoc with an unquoted marker is expanded. Bash 3.2 prints `bad substitution` and carries on with exit 0. `main` and r2 both skip it. |
| Do the lines behind F1 and gaps 12 and 22-27 still hide `mapfile`? | No. All are caught when nothing is skipped. |
| Is a real shell parser available? | Not to consumers. `shellcheck` is on GitHub's Linux runners, but it isn't an HOS requirement and isn't on this machine. `shfmt` and `bashlex` aren't installed. `bash -n` doesn't help: these constructs fail when run, not when parsed. |
| Does reading by git object id find a key that was staged and then hidden? | Yes: 7 of 7. Cases: changed link, changed file, `assume-unchanged`, `skip-worktree`, deleted from disk, `working-tree-encoding`, non-ASCII name. r2's comparison noticed 3 of the first 6; it was not tried on the seventh. |
| Which files does detect-secrets skip without saying so? | By name: `.svg`, `.css`, `.map`, `.lock`, `.sum`, `.bin` and more, lock files, and any path containing `swagger`. By content: files that aren't UTF-8, comments in INI files, **and comments on their own line in YAML files** (new finding). |
| Can one extra plain-text pass close all of those? | Yes. It found the key in all 17 sample files. It added **0** findings over the normal pass on this repo's 9,183 files, and 0 on 1,560 images, archives, style sheets and lock files. |
| Does an empty detect-secrets result prove that it read something? | **No.** Given a folder that doesn't exist, it prints an empty result and exits 0. The marker files in section 2.3 cover this. |
| Cost | Normal pass: 16 s for 9,183 files. Plain-text pass: 13 s. |
| Large files | 14 MB of random bytes: 16 s in the plain-text pass, 61 s in the normal pass. |
| Does replacing non-ASCII bytes with spaces lose findings? | No difference on this repo's 1,256 files outside `audit/log`. |
| Who calls `--staged`? | Nothing in this repo. The runbook mentions it for people. |

---

## 2. Design

### 2.1 `bash_check`

**Behaviour**

- Check every line of every `.sh` file for the same constructs as today.
- **Only one exemption stays:** a line whose first non-blank character is `#`.
- Heredoc text, strings and trailing comments are checked like any other line.
- A file that can't be opened or read is a finding.
- A directory argument is left out and named, whatever its name is. If nothing else is left, print `NOT CHECKED` and exit 0, without `GATE PASS`. The pass line counts only files that were read.

**The scanner:** `scripts/oversight/gates/bash_check_scan.py`, run as `python3 -I bash_check_scan.py <file>`. It has to be a separate file, or the gate would report its own patterns.

- Keep from r2: `UNSAFE_DECL_A`, `check_line`, and the printable file name.
- `UNSAFE_UPPER` and `UNSAFE_LOWER`: use `main`'s patterns. r2 skipped `\${x^^}`, but `bash -c "\${x^^}"` runs it, and `main` catches it.
- `UNSAFE_MAPFILE`: `(?<![#\w/])(?:mapfile|readarray)(?![\w/.,:=-])`. It lists the characters that make it a different word, not the ones that end it. r2's list missed `mapfile\` before a line break and `mapfile$IFS-t`, which runs.
- **Split lines as bash does.** Read bytes, delete NULs, split on line feeds only, then decode as UTF-8 with `errors="replace"`. A comment line starts with spaces or tabs and then `#`; no other blank counts. Otherwise a carriage return or form feed before a `#` hides code that bash runs (both tested).
- Refuse anything that is neither a regular file nor a directory, before opening it. Opening a pipe would hang.
- **Drop everything about heredocs:** `HEREDOC_START`, `COMMENT_START`, `QUOTED`, `blank_strings`, `heredoc_marker`, and the `end`/`unchecked` loop. The main loop becomes: read a line, check it, print it.

**Exit codes:** the scanner exits 0 when it ran, with findings on stdout. Any other exit makes the gate fail. The gate exits 0, 1, 2 or 3, as today.

**New line after the findings:**

```
Text in heredocs and strings is checked too. If a hit is only text, reword it or move the embedded code to its own file.
```

**Known cost:** a script that embeds another language, or prints help that uses `mapfile` as a separate word, can get a false finding. It fails loudly and the message says what to do. We add no ignore marker. If consumers need one, that is a new request.

**What stays unproven:** this is a line check, not a parser. It doesn't find `local -A`, `typeset -A`, `cmd; declare -A`, a name split across lines, `${1^^}`, `${a[@]^^}`, or code on a `#` line inside a heredoc or a string that spans lines. `main` misses these too. Say so in the script header and in `docs/SHELL-PORTABILITY.md`.

### 2.2 `portability_check`

Keep r2's version, with these changes:

- A directory argument is named and counted as left out. If every argument is a directory, print `NOT CHECKED` and exit 0. r2 passed silently.
- Remove temporary files with the same `trap` block that `secret_scan.sh` uses. Do the same in `bash_check.sh`.

### 2.3 `secret_scan`

The gate has three steps: **collect**, **scan twice**, **report**.

#### Step 1: collect

A new file, `scripts/oversight/gates/secret_scan_input.py`, is the only code that decides what bytes are scanned. The `gates/**` rule already protects it. It uses the standard library only.

```
python3 -I secret_scan_input.py --out <dir> --diff-args <arg> [<arg>]   # --staged, --diff, --step
python3 -I secret_scan_input.py --out <dir> --paths-from <file>         # NUL-separated; explicit, --all
```

**Which bytes**

| Selector | List | Bytes |
|---|---|---|
| `--staged` | `git diff --cached --raw` | the git object |
| `--step`, `--diff A..B`, `--diff A...B` | `git diff --raw <range>` | the git object |
| `--diff <ref>` (no `..` in it) | `git diff --raw <ref>` | each listed path is read like an explicit path. Don't use the id: git prints an object id for a changed file marked `assume-unchanged` (tested) |
| explicit paths, `--all`, no selector | the paths given | the working copy, **and** the index entry for that path if its bytes differ. If only one of them exists, that one |

- The full command is `git diff --raw -z --no-abbrev --no-renames --diff-filter=d <args> --`. Mode, object id and path come from this one call, so nothing can change in between.
- **Check every record against one strict pattern**, and exit 2 on anything else. `--diff HEAD^!` on a merge prints records that start with `::` and hold several ids. Ids have 40 or 64 digits.
- Read objects with `git cat-file --batch`. It applies no filter and no encoding. It prints `missing` with exit 0, so accept only a reply with the same id and type `blob`.
- Set `GIT_NO_REPLACE_OBJECTS=1` for every git call. A local `git replace` otherwise swaps the content (tested).
- For explicit paths, read the index once with `git ls-files -s -z --full-name :/`. Compare real paths relative to the top of the repository (resolve the parent folder, not the last part), so that `./a`, `d/../a`, absolute paths and runs from a subfolder all match. This is what catches `working-tree-encoding` in CI, which passes paths. CI needs no change.
- Outside a git repository, scan the working copy only, and print one line that says so. "Outside" means that `git rev-parse` fails **and** there is no `.git` in the current folder or above it, and no `GIT_DIR`. In every other case a git failure is exit 2. A repository owned by someone else also makes `git rev-parse` fail with 128.
- Pass the environment to git unchanged. A pre-commit hook depends on `GIT_INDEX_FILE`.

**What to do with each kind of entry**

| Entry | Action |
|---|---|
| Regular file | Scan its bytes. |
| Link, also a broken one | Scan the target text. Never follow it. In that text, replace line feeds and carriage returns with spaces. |
| Link whose text contains `pragma:` | **Refuse.** Otherwise the text could switch off its own scan. |
| Submodule (mode `160000` in the diff or the index) | Leave out and name it. Its content belongs to another repository. |
| Empty directory | Leave out and name it. |
| Any other directory | **Refuse:** `is a directory; pass its files, or use --all`. |
| Merge conflict (status `U`, or an index entry whose stage isn't 0) | **Refuse.** |
| Unreadable file, missing object, socket, pipe | **Refuse.** |

**What it writes in `<dir>`**

For input number `N`, first delete NUL bytes and replace every byte from `0x80` up with a space. Do this for all inputs, with no encoding test.

| File | Content | Purpose |
|---|---|---|
| `typed/N<suffix>` | the cleaned bytes | detect-secrets' normal pass |
| `raw/N.txt` | `x ` and then the cleaned bytes | the plain-text pass. The `x ` stops INI parsing and keeps line numbers |
| `typed/marker.txt`, `raw/marker.txt` | a made-up AWS key id, built at run time | proof that each pass read its folder |
| `inputs.json` | for each `N`: path, source (`working copy`, `git object`, `link`), size | reporting |
| `names.txt` | the printable name for each `N`, one per line | the shell fallback |

- The suffix is the one `os.path.splitext` gives for the last part of the name, if it matches `\.[A-Za-z0-9_]{1,16}$`. Otherwise there is none. A link always gets `.txt`.
- Give `package-lock.json`, `packages.lock.json`, `Brewfile.lock.json`, `Package.resolved` and `Cartfile.resolved` the suffix `.lock`. The normal pass then skips them, as it does today. Their hashes would otherwise be reported.
- A validation stamp (`scripts/framework/validation-stamps/*.stamp`) gets no `typed` copy. It is scanned in the plain-text pass. Today it isn't scanned at all.
- Names from the PR are never used as file names. This removes problems with `-`, quotes, line breaks and paths outside the current folder.

**Exit codes:** 0 = everything was collected. 1 = something was refused; each is printed, and the rest is still written. 2 = it could not run. The gate fails on 1 and 2.

#### Step 2: scan twice

Both runs use `<dir>` as the current folder, and pass a folder instead of a file list. So there is no limit on the number of files.

```
detect-secrets scan --all-files --no-verify typed
detect-secrets scan --all-files --no-verify \
  --disable-plugin Base64HighEntropyString --disable-plugin HexHighEntropyString \
  --disable-plugin KeywordDetector \
  --disable-filter detect_secrets.filters.heuristic.is_indirect_reference raw
```

- The second run looks only for keys with a known format. It covers everything the first one skips.
- `--no-verify` applies to both. The gate no longer sends possible keys to AWS, and a revoked key is still reported.
- Keep `run_with_retry`, the timeout, `HOS_DETECT_SECRETS_BIN` and the "exit 2 is a usage error" message. If a run doesn't complete, also print the three largest inputs from `inputs.json`.

**Without detect-secrets:** run the existing `grep` patterns with `grep -rlaiE` over `raw/`, and print names from `names.txt`. It never prints the matching line. A `grep` exit of 2 or more fails the gate.

#### Step 3: report

Extend `scripts/oversight/secret_scan_logic.py`:

```
secret_scan_logic.py filter --inputs <dir>     # reads <dir>/typed.json, <dir>/raw.json and <dir>/inputs.json
secret_scan_logic.py filter                    # stdin, unchanged
```

- Translate each copy back to its real path before the known-benign rules run. Those rules read the text from `typed/N`, not from the working copy.
- Report the same path, line and type once.
- Name the source for anything but a working copy: `a.txt (git object):3`, `link (link target):1`.
- A result for an unknown `N` is a failure (exit 2), never dropped.
- Each pass must report its marker file. If one doesn't, exit 2. The marker is then left out of the report and the counts.
- Run this step from the caller's folder, not from `<dir>`: the `head_sha` rule asks git about the commit.
- Exit codes stay 0, 1 and 2.

#### Messages and exit codes

| Case | Last line | Exit |
|---|---|---|
| Clean | `GATE PASS: no secrets detected in N input(s)` | 0 |
| Nothing to scan | `secret_scan: NOT CHECKED — <reason>` | 0 |
| Secret found | `GATE FAIL: potential secrets detected — review and remove before commit` | 1 |
| Something refused or not scanned | r2's `could not be read` text; both messages if both apply | 1 |
| Bad arguments, or git can't resolve the selector | as today | 2, 3 |

#### Changes in behaviour that users will notice

- `--staged` no longer drops files by extension. This is follow-up D1 of the #1759 design. It is needed here, because the runner now passes `--staged` through.
- A folder argument is refused.
- Paths containing `swagger` are now scanned.

#### Kept, changed and dropped from r2

- **Keep:** `_show`, `_list_failed`, the two pruned `find` calls for `--all` (they now write one NUL-separated list), and the messages.
- **Drop:** `LINKS`, `PLAIN_FILES`, `DIRS`, `COPY_*`, `_ENCODING_PY`, `_copy_non_utf8_files`, `_scan_list`'s name rewriting, the folder call, the `--staged` extension filter, and the use of `HOS_CHANGESET_BROKEN_LINKS`.

### 2.4 `lib/changeset.sh` and `run_gates.sh`

**For the secret scan**

- Add `hos_changeset_selector <label> [arg ...]`. It has the same grammar, messages and exit codes as `hos_changeset_parse`. For `--staged`, `--diff` and `--step` it checks the arguments and the repository, sets `MODE` and `REF`, sets `STATUS=ok`, and lists no files. For explicit paths it applies the usual missing-path rules, but keeps broken links in `HOS_CHANGESET_FILES`. Both functions must share one parser.
- Only `secret_scan.sh` calls it. It takes "nothing to scan" from the number of collected inputs.
- `run_gates.sh` passes `secret_scan` the original arguments (`"$@"`) instead of a file list. Other gates get what they get today.
- In `gate-results.json`, `secret_scan`'s record has `files_forwarded: null` and `outcome: "self-resolved"`. Nothing in the repo reads either field.
- The runner's last line for an empty list becomes `GATE NOT RUN: <source> resolved to 0 scannable files for the other gates; secret_scan made its own list, see above`.
- Drop r2's `HOS_CHANGESET_BROKEN_LINKS` and `LINK_SCAN_ARGS`.

**For the other gates with `--staged`**

They run tools on real files, so they keep reading the working copy. Refuse if it isn't what is staged, but compare the bytes ourselves instead of asking git.

- Add `changeset_logic.py staged-differs`. It reads `git diff --cached --raw -z --no-abbrev --no-renames --diff-filter=d`, and hashes the raw bytes of each working copy (or the link's target) as a git blob. Use sha1 for a 40-digit id and sha256 for a 64-digit id. Skip submodules. A missing file, a different kind of entry or a merge conflict counts as different.
- Output: the paths that differ, NUL-separated. Exit 0 = none, 1 = some, 2 = could not compare.
- `hos_changeset_parse` calls it for `--staged`, before missing files are dropped. For 1 or 2 it ends with exit 3. This replaces the `git diff` inside r2's `_hcs_require_staged_unchanged`.
- Message: `the working copy differs from the staged version of: <paths>. Stage or stash the change, or use --diff HEAD to check the working copy.`
- Git LFS files and files with converted line endings always differ. They are refused, and the message gives the way out.
- Also stop ignoring a failure of the second file listing in `_hcs_resolve_via_diff` (`|| true`). It becomes exit 3.

`--step` and `--diff A..B` keep checking today's working copy in these gates. A later step may have changed the same file, so refusing would break normal use. Say so in the usage text.

---

## 3. Every finding and gap

### Bounce findings

| Finding | Result |
|---|---|
| #2754 F1, quoted here-string (high) | **Moot.** No heredoc detection. |
| #2754 F2, `--staged` reads the working copy (high) | **Moot** for the secret scan, which reads git objects (S2). **Fixed** for the other gates (S3). |
| #2754 F3, F4, vendor reviews not approving | Process findings. New reviews are needed on each new PR. |
| #2756 F1, `assume-unchanged` hides a change (high) | **Moot** for the secret scan (S2). **Fixed** for the other gates (S3). |
| #2756 F2, F3, vendor reviews not approving | As above. |

### Gaps on #2747

| # | Gap | Result |
|---|---|---|
| 1 | `--staged` reads the working tree | Moot in S2, fixed in S3 |
| 2 | Comments in INI-like files (and YAML) | Fixed in S2 for keys with a known format. **Open, low:** passwords and random strings in such comments |
| 3 | AWS keys are checked online | Fixed in S2 |
| 4 | File types skipped by name | Fixed in S2 for keys with a known format. **Open, low:** passwords and random strings in them |
| 5 | Folder argument partly scanned | Fixed in S2: refused |
| 6 | Paths outside the current folder dropped | Moot in S2 |
| 7 | Large binary files fail | Mostly fixed in S2: known binary types skip the slow pass, and the message names the largest inputs. **Open, low:** about 14 MB of another type can still time out and fail |
| 8 | `--all` stops with exit 126 | Moot in S2 for this gate |
| 9 | The fallback doesn't read UTF-16 | Moot in S2 |
| 10 | `timeout` has no `--kill-after` | **Open, low.** The job limit applies |
| 11 | Temporary names in hidden findings | Fixed in S2 |
| 12 | Lines read as a heredoc start | Moot in S1 |
| 13 | Heredoc text checked as code | **Now intended.** It can cause a false failure, never a false pass |
| 14 | `files_forwarded` leaves out links | Moot in S2 |
| 15 | "GATE NOT RUN" for a links-only change | Fixed in S2 |
| 16 | `portability_check` ignores link text and folders | Folders fixed in S1. **Open, low:** link text |
| 17 | Temporary files left after a kill | Fixed in S1. SIGKILL still leaves them; the reaper removes them |
| 18 | Git told not to report a change | Moot in S2, fixed in S3 |
| 19 | File changes between comparison and scan | Moot in S2. **Open, low** for the other gates with `--staged`; only the person running them can cause it |
| 20 | `working-tree-encoding` hides a key | Fixed in S2, also in CI. **Open, low:** `bash_check` and `portability_check` still read the checked-out text |
| 21 | A failed second listing is ignored | Moot in S2 for the secret scan, fixed in S3 |
| 22-26 | More lines read as a heredoc start | Moot in S1 |
| 27 | `mapfile\` and a line break | Fixed in S1 |

### Also open

- **`--all` in the secret scan reads only nine file types, and links (medium, older).** A key in a `.md` or `.js` file is found when that file is in a diff, but not by `--all`. Print the limit. Widening it needs its own count of false findings.
- **`--diff <ref>` lists only what git reports** (low). A working copy marked `assume-unchanged` isn't listed if its index entry equals `<ref>`. A key that was staged and then cleaned on disk isn't listed either. Use `--staged` for what will be committed. Say so in the usage text.
- **An explicit path that is missing on disk** is left out and named, even if it is still staged (low). `--staged` reads it.
- **`--step` and ranges in the other gates** read the working copy (low, section 2.4).
- **Encoded or compressed content is not decoded** (low). This holds for any text scanner.
- **`allowlist` comments in ordinary files** still hide a key. That is detect-secrets' normal opt-out, and it shows in the diff. On line 1, the `nextline` form no longer works.
- The base-commit work, and every other item on #2747, stays open.

---

## 4. PR slices

This document merges first, in a PR of its own. Then the slices land in this order. Each is a separate PR from fresh `main`, stays on #2747, and says "part of" instead of closing it. Expected tier is **HIGH** for all three, because they change protected gate files. The risk assessor confirms it.

| Slice | Content | Files |
|---|---|---|
| **S1** | Sections 2.1 and 2.2 | `gates/bash_check.sh`, `gates/bash_check_scan.py` (new), `gates/portability_check.sh`, `docs/SHELL-PORTABILITY.md`, `SCRIPTS-INDEX.md`, `tests/oversight/test_shell_gates_input.py` (new), one reworded line in `scripts/framework/validate_scripts.sh`, prompt artifact: **8** |
| **S2** | Section 2.3 and the first half of 2.4 | `gates/secret_scan.sh`, `gates/secret_scan_input.py` (new), `secret_scan_logic.py`, `lib/changeset.sh`, `run_gates.sh`, `docs/OVERSIGHT-RUNBOOK.md`, `SCRIPTS-INDEX.md`, `tests/oversight/test_secret_scan_input.py` (new), `test_scan_gates_empty_args.py`, `test_run_gates_artifact.py`, prompt artifact: **11** |
| **S3** | Second half of 2.4 | `lib/changeset.sh`, `changeset_logic.py`, `run_gates.sh` (header), `docs/OVERSIGHT-RUNBOOK.md`, `tests/oversight/test_staged_matches_worktree.py` (new), prompt artifact: **6** |

- Sign-off files are not counted.
- S1 doesn't depend on S2 or S3. S3 comes after S2, because both change `changeset.sh`.
- Start each slice from `main`, and copy from `32881e43f` only what section 2 says to keep. Don't rebase the old branch.
- Until S3 lands, the other gates with `--staged` behave as they do on `main`. The S2 PR body must say so.
- All shell code must parse on bash 3.2. Check with `docker run --rm -i bash:3.2 bash -n`.

---

## 5. Tests

Use real gates in scratch repositories. Build test keys at run time, so that our own scan doesn't flag the test files. Reuse r2's tests where the behaviour stays.

### S1

| Bug class | Cases |
|---|---|
| Later code hidden by a false heredoc | One test, one parameter per line from #2754 F1 and gaps 12 and 22-26, plus r2's list. Each is followed by `mapfile` and the marker line. All must be reported, with the right line number. |
| Real heredoc text | `mapfile` and `${x^^}` in a body: reported. r2's tests that expected a skip are reversed. |
| Word end | `mapfile\` and a line break, `mapfile$IFS-t`, `bash -c "\${x^^}"`: reported. `mapfile/readarray` in text: not reported. |
| Comment lines | `# no mapfile`: not reported. A carriage return or form feed before `# ; mapfile`, and a NUL inside `mapfile`: reported. |
| Unread input | Unreadable file, pipe named `x.sh` (with a time limit): exit 1 and named, both gates. Scanner crash: exit 1. A failed `find`: exit 1. |
| Folders | Only folders: `NOT CHECKED`, no `GATE PASS`, both gates. |
| No false findings here | The scanner over this repo's `.sh` files reports only the two known files. |

### S2

| Bug class | Cases |
|---|---|
| Staged text isn't the working copy | Key staged, then: file changed, link changed, `assume-unchanged`, `skip-worktree`, deleted from disk, clean filter in the user's git settings. All must fail, for `secret_scan.sh --staged` **and** `run_gates.sh --staged`. |
| The reverse | Clean text staged, key only in the working copy: `--staged` passes. |
| Range isn't the working copy | Key in the commit, working copy cleaned: `--diff A...B` and `--step` fail. |
| `--diff <ref>` | Staged change marked `assume-unchanged`, key only in the working copy: fails. `--diff HEAD^!` on a merge: exit 1, no pass. |
| Path forms | `working-tree-encoding` file given as `./a`, `d/../a`, an absolute path, and from a subfolder: all fail. |
| Object ids | `--staged` in a sha256 repository. |
| Outside git | No repository: scanned, with the notice. `git rev-parse` fails but `.git` exists: exit 1. |
| Encoding | `working-tree-encoding` with explicit paths and with `--staged`; Latin-1; UTF-16; a NUL inside a key. All fail and name the file. |
| `git replace` | A replaced object doesn't hide the key. |
| Links | To a file, to a folder, broken; explicit, `--diff`, `--staged`, `--all`. A target with `pragma:` is refused. A link as the only change is scanned by `run_gates.sh`. |
| Skipped by detect-secrets | `.svg`, `.lock`, `package-lock.json`, `.bin`, a `swagger` name, an INI comment, a YAML comment: all fail. A clean `package-lock.json` with real-looking hashes passes. |
| Refusals | Folder, merge conflict, unreadable file, pipe, missing object: exit 1 and named. A refusal next to a finding prints both. |
| Submodule | A non-empty submodule folder beside a key in a non-ASCII name: left out, and the key is found. |
| Names | Line break, quote, leading `-`, two files with the same name in different folders: right name in the output, no control characters. |
| Known-benign rule | The `head_sha` exemption still works through `--inputs`, and reads the scanned copy. The hidden finding shows the real path. |
| Stamps | A clean stamp passes. A stamp with a key fails. |
| Tool failures | git fails, detect-secrets exits 2, times out, prints bad JSON, or returns an empty result with exit 0 (no marker); the collector crashes: exit 1. |
| Network | Both runs get `--no-verify`. |
| Many files | `--all` with a list longer than the argument limit completes. |
| Fallback | Same unread-input cases without detect-secrets. A `grep` error fails. The matching line is never printed. |

In `test_scan_gates_empty_args.py`, change only the tests that expect a folder argument to be scanned, or a link to a folder to be left out. In `test_run_gates_artifact.py`, change the `secret_scan` record.

### S3

| Bug class | Cases |
|---|---|
| Comparison misled | File, link, deleted file, `assume-unchanged`, `skip-worktree`, clean filter, file replaced by a link, merge conflict: exit 3 and named, for `run_gates.sh`, `bash_check.sh` and `portability_check.sh`. |
| No false refusal | No later change; file only touched; an unstaged change in a file that isn't staged; a staged deletion; a submodule. |
| Hash format | A repository with sha256 object ids. |
| git fails | Exit 3 for the comparison and for the second listing. |

For each slice, undo each guard in a copy and check that a test fails. Do this in the first review round.

---

## 6. Rulings and earlier decisions

**No conflict with a ruling by the maintainer was found.** Four earlier decisions come close:

1. **"Don't rebuild the scan around the index"** (human-proxy, #2754, 2026-12-28). **Withdrawn** by the human-proxy on #2756 (2026-12-28, 18:05Z): "I withdraw that limit." The other half of that note is met: "It must hold for `secret_scan.sh --staged` and for `run_gates.sh --staged`."
2. **Ruling C of the #1759 design** kept the `--staged` extension filter: it "is **not** removed here". That was for that slice. Its follow-up list (D1) recommends removing the filter.
3. **High security findings always block** (2026-12-18 amendment on #2654, as quoted in PR #2756). This design needs no exception for the findings listed here.
4. **The base-commit design is the next step on #2747** (human-proxy, 2026-12-27). This design doesn't replace or delay that decision. It changes what the gates read, not where their code comes from.

This is a behaviour change to gate contracts, so it counts as **structural**. The #2209 ruling sends a design review to the architect with "No `needs-human`, no reviewer request and no wait". The human still approves each PR, because the files are protected.

---

RISK: HIGH. The design changes what a blocking security gate reads.
CONFIDENCE: HIGH for the git and detect-secrets behaviour, which was tested. MEDIUM for consumer projects: the false-finding count comes from one machine.
BLAST RADIUS: three gates, the runner, the shared file-list library, and every project that installs HOS.

## Human Review Required

- **Folder arguments and heredoc text can now fail a run that used to pass.** Both fail with a message that says what to do.
- **A gate that no longer checks keys online reports revoked keys too.** This repo showed no new findings.

---

## 7. Architect review

**Verdict: APPROVED**, 2026-12-28, for this revision, including the corrections below. No human decision is needed beyond the normal approval of protected files at merge.

**Is it a design change under the #2209 ruling?** Yes. It changes what the gates read and refuse, a runner interface and the scope, and section 3 names the bounce findings it addresses. The bounce count and the design reviews used go back to 0; this is redesign 1 of 2.

**What I checked.** I built the collector and both passes in a scratch folder. They found every planted key in 16 inputs (skipped types, INI and YAML comments, UTF-16, a NUL inside the key, links, odd names, `working-tree-encoding`), also after files were hidden from git. On this repo's 9,183 files the second pass added nothing. I also ran the git commands on sha256, submodule, merge conflict and intent-to-add cases, and the `bash_check` cases on bash 3.2 and 5. I did not repeat the 14 MB timings or the 928-file count.

**What I changed**

| Hole or problem | Correction |
|---|---|
| detect-secrets exits 0 with an empty result for a folder it can't find, so a pass proved nothing | Marker files (2.3) |
| `--diff <ref>` trusted git's object id, which `assume-unchanged` makes wrong | Read the listed paths like explicit ones |
| Combined diff records; path forms that miss the index; an "outside git" test that also matched a repository git refuses to open | Strict parsing, real paths, stricter test |
| Bash code hidden behind a carriage return or form feed; `mapfile$IFS-t`; `\${x^^}`. The last two were worse than `main` | Split lines as bash does; `main`'s patterns |
| "0 false findings" was measured with r2's escape rule | It is 1, and S1 rewords that line |

**Slices.** Each is safe to merge alone. S1 keeps every `main` finding except words such as `mapfile/x` and `mapfile-x`, which aren't the builtin. After S2, the other gates still read the working copy with `--staged`, as they do on `main`.

**Rulings.** No conflict with a recorded ruling by the maintainer, `DECISIONS.md` or an ADR. Nothing recorded covers `--no-verify`. Section 6 reads the two earlier decisions correctly.

**Obligations for the coder**

1. A gate prints `GATE PASS` only if every step ran, both markers were found, and nothing was refused. Default to failure.
2. Write the tests in section 5 first, and undo each guard once to see a test fail.
3. In S1, compare the new scanner with `main`'s on this repo's `.sh` files, and explain every line that only one of them reports.
4. State the open items of section 3 in the PR bodies. Don't add fixes for them.
5. If a review finds another way to pass unread input, stop and bring it to the architect instead of patching it.
