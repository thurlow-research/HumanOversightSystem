# Technical design: gates must not pass on input they did not read (#2747, part 2)

**Status:** revision 7, approved by the architect (section 7). S1 (PR #2771) and S2 (PR #2773) have merged; sections 2.1 to 2.3 and the first half of 2.4 describe what they do. S3 and S4 are still to be built. One decision is left for the human: allowlist comments, on the S4 code PR (section 2.5). What S1 and S2 leave open is in #2770 and #2772.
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
4. **Check what the scanner will read.** Every check on content runs on the cleaned text, never only on the original bytes.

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
| Large files | 14 MB of random bytes: 16 s in the plain-text pass, 61 s in the normal pass. Time depends on the number of lines: 9 s per MiB for lines of 5 characters, 55 s for empty lines. One very long line is not slow. |
| Does replacing non-ASCII bytes with spaces lose findings? | No difference on this repo's 1,256 files outside `audit/log`. |
| Who calls `--staged`? | Nothing in this repo. The runbook mentions it for people. |

---

## 2. Design

### 2.1 `bash_check` (S1, merged)

**Behaviour**

- Check every line of every `.sh` file for the same constructs as today.
- **Only one exemption stays:** a line whose first non-blank character is `#`. If the line before it ends in an odd number of backslashes, it is code, not a comment, and is checked.
- Heredoc text, strings and trailing comments are checked like any other line.
- A file that can't be opened or read is a finding.
- The pass line counts only files that were read.

**What is not a file.** Both shell gates (this one and `portability_check`) sort their arguments **before** they open anything or filter by suffix. They share one new function in `lib/changeset.sh`, `hos_changeset_path_kind <path>`:

| Argument | Action |
|---|---|
| Readable regular file that is not reached through a link | Check it. |
| Readable regular file that is a link, or whose path passes through one | Check it if the file it ends at is in this repository's index. Otherwise **refuse**: these gates print matching lines, so a link could show a file from outside the repository. Known limit: for an absolute path outside the current folder, only the last part is tested for being a link (#2770, point 1). Only someone who types such a path is affected. |
| Empty folder; link to a folder; submodule | Leave out and name it. If every argument is left out, print `NOT CHECKED` and exit 0, without `GATE PASS`. |
| Any other folder | **Refuse:** `is a directory; pass its files, or use --all`. |
| Anything else: pipe, socket, device, broken link, unreadable file, folder that can't be listed | **Refuse.** Opening a pipe would hang. The shared list leaves out a broken link before the gate sees it (section 2.4). |

A folder counts as a submodule only if `git --literal-pathspecs -c core.quotePath=false ls-files -s -- <folder>` succeeds and prints exactly that path with mode `160000`. So other repositories, and every folder outside a git repository, are refused. An odd spelling such as `./sub` is refused too, which is safe. The three "leave out" cases are normal in a changeset, and git tracks none of our files under those paths. A folder with our own files is different: the runner reports exit 0 as a pass, so it must be refused. Each refusal is a finding; the gate checks the other files and exits 1.

**The scanner:** `scripts/oversight/gates/bash_check_scan.py`, run as `python3 -I bash_check_scan.py <file>`. It has to be a separate file, or the gate would report its own patterns.

- Keep from r2: `UNSAFE_DECL_A`, `check_line`, and the printable file name.
- `UNSAFE_UPPER` and `UNSAFE_LOWER`: use `main`'s patterns. r2 skipped `\${x^^}`, but `bash -c "\${x^^}"` runs it, and `main` catches it.
- `UNSAFE_MAPFILE`: `(?<![#\w/])(?:mapfile|readarray)(?![\w/.,:=-])`. It lists the characters that make it a different word, not the ones that end it. r2's list missed `mapfile\` before a line break and `mapfile$IFS-t`, which runs.
- **Split lines as bash does.** Read bytes, delete NULs, split on line feeds only, then decode as UTF-8 with `errors="replace"`. A comment line starts with spaces or tabs and then `#`; no other blank counts, and the line before it must not end in an odd number of backslashes. Otherwise a carriage return or form feed before a `#` hides code that bash runs (both tested).
- **Drop everything about heredocs:** `HEREDOC_START`, `COMMENT_START`, `QUOTED`, `blank_strings`, `heredoc_marker`, and the `end`/`unchecked` loop. The main loop becomes: read a line, check it, print it.

**In `bash_check.sh`,** keep from r2: `_show`, the `find` that writes a NUL-separated list and fails the gate if `find` fails, and the check of the scanner's exit status. Drop the line `[[ -f "$f" ]] || continue`, which skips silently.

**Exit codes:** the scanner exits 0 when it ran, with findings on stdout. Any other exit makes the gate fail. The gate exits 0, 1, 2 or 3, as today.

**New line after the findings:**

```
Text in heredocs and strings is checked too. If a hit is only text, reword it or move the embedded code to its own file.
```

**Known cost:** a script that embeds another language, or prints help that uses `mapfile` as a separate word, can get a false finding. It fails loudly and the message says what to do. We add no ignore marker. If consumers need one, that is a new request.

**What stays unproven:** this is a line check, not a parser. It doesn't find `local -A`, `typeset -A`, `cmd; declare -A`, a name split across lines, `${1^^}`, `${a[@]^^}`, or code on a `#` line inside a heredoc or a string that spans lines. Nor does it find `$1mapfile` or `{mapfile,-t,a}`. The script header and `docs/SHELL-PORTABILITY.md` list these. #2770 holds what else S1 leaves open.

### 2.2 `portability_check` (S1, merged)

r2's version, with these changes:

- Sort the arguments as in section 2.1. r2 ignored folders silently and hung on a pipe.
- Delete NULs from each line before matching, so that UTF-16 text or a NUL inside a path hides nothing.
- **No EXIT trap,** here and in `bash_check.sh`. On bash 3.2 with `set -u`, an unbound variable makes the shell exit 0 if an EXIT trap is set, so an internal error would look like a pass. The only temporary file is the `--all` list. The gate deletes it after reading it, and in the traps for HUP, INT and TERM. An unexpected `set -e` exit can leave it; it holds only names.

### 2.3 `secret_scan` (S2, merged)

The gate has three steps: **collect**, **scan twice**, **report**.

#### Step 1: collect

A new file, `scripts/oversight/gates/secret_scan_input.py`, is the only code that decides what bytes are scanned. The `gates/**` rule already protects it. It uses the standard library only.

```
python3 -I secret_scan_input.py --out <dir> --staged
python3 -I secret_scan_input.py --out <dir> --diff <ref or range>       # --diff, --step
python3 -I secret_scan_input.py --out <dir> --paths-from <file>         # NUL-separated; explicit, --all
```

`<dir>` holds copies of secrets. The gate makes it with `mktemp -d` and adds it to the cleanup list **before** it starts the collector.

It must be gone after every way out, so this gate keeps an EXIT trap, unlike the shell gates (section 2.2). The trap itself sets the exit code, which is 1 unless the gate chose another:

```
_TMP_CLEANUP=()
_RC=1
_cleanup_tmp() {
    if [[ ${#_TMP_CLEANUP[@]} -gt 0 ]]; then rm -rf "${_TMP_CLEANUP[@]}" || _RC=1; fi
    exit "$_RC"
}
_finish() { _RC="$1"; exit "$1"; }
trap _cleanup_tmp EXIT
trap '_finish 129' HUP
trap '_finish 130' INT
trap '_finish 143' TERM
```

**Every deliberate exit uses `_finish <code>`,** also for a suspended gate, `--help` and bad arguments, and never inside a subshell. A plain `exit 0`, an unbound variable, a `set -e` exit or the end of the script gives 1 (tested on bash 3.2 and 5.2).

**Which bytes**

| Selector | List | Bytes |
|---|---|---|
| `--staged` | `git diff --cached --raw` | the git object |
| `--diff`, `--step` | `git diff --raw <arg>` | the git object. If the id is all zeros, the content is only in the working copy: read that |
| `--diff` with one revision, **also** | `git diff --cached --raw <arg>` | the git object, **and** the working copy of every path in either list. An id alone isn't enough: git prints one for a changed file marked `assume-unchanged` (tested). If the working copy doesn't exist, skip it only if an object was read for that path; otherwise refuse |
| explicit paths, `--all`, no selector | the paths given | the working copy, **and** the index entry for that path. If only one of them exists, that one. If neither does, leave the path out and name it. (The selector has already refused a path that git never knew) |

- Where both copies of a path are read, scan one if kind and bytes are the same, and call it the working copy (for a link, `link target`).
- **Which `--diff` arguments are accepted.** Don't look for `..`: `HEAD^!` and `HEAD^-` are ranges too. Count the ids that `git rev-parse --revs-only <arg> --` prints: P without `^`, N with it.

  | Case, checked in this order | Action |
  |---|---|
  | The argument begins with `-` | Exit 2. It is an option, not a revision |
  | No id at all (`HEAD^@` on a first commit) | Exit 2 |
  | It ends in `^!` and N is 0 | Exit 2. The commit has no parent in this clone, so git would compare with the working copy and the commit itself wouldn't be read |
  | P=1, N=0 | One revision: git compares with the working copy |
  | P=1, N=1, or P=2 with N of 1 or more (`A...B`) | A range |
  | Anything else, such as `X^!` or `X^@` of a merge | Exit 2: name one parent, for example `X^1..X`. A combined diff leaves out every path that equals one parent, so an empty list wouldn't mean "nothing changed" |
- **A range is a check of its end state,** also for `--step`. A key that was added and then removed inside the range stays in history and isn't found (tested; `main` is the same). This doesn't break rule 1: a diff names the content at its two ends, and we read all of that. The usage text must say it.
- The full command is `git diff [--cached] --raw -z --no-abbrev --no-renames --no-relative --diff-filter=d <args> --`. Mode, object id and path come from this one call, so the list and the ids can't disagree.
- **Check every record against one strict pattern**, and exit 2 on anything else, such as the `::` records of a combined diff. Ids have 40 or 64 digits. Output from `git ls-files` that is cut short is exit 2 too, and so is a list of paths that doesn't end in NUL. With `--staged`, an id of all zeros is refused.
- Read objects with `git cat-file --batch`. It applies no filter and no encoding. Write the ids to a file and use it as standard input, so that writing and reading can't block each other. For each id, `<id> missing` refuses that entry, and the rest is still read. Otherwise accept only a reply with the same id and type `blob`, then exactly the announced number of bytes and a line feed. After the last one, require the end of the output and exit 0. Anything else is exit 2. A missing object exits 0, and a damaged one ends early (both tested).
- **Make every git call through one helper.** It sets `GIT_NO_REPLACE_OBJECTS=1` and `GIT_GRAFT_FILE=/dev/null`, and passes `-c core.fsmonitor=false`. Local replacements, grafts and a wrong file monitor otherwise change the content or the list (tested). Any non-zero exit is exit 2, except in the "outside a repository" test below and, from S4, in the test for a first commit (section 2.5). The `git diff` calls in `changeset.sh` and in `staged-differs` (S3) use the same settings and `--no-relative`.
- **Paths from git are relative to the top.** Resolve them against `git rev-parse --show-toplevel`. The gates already refuse `--diff`, `--step` and `--staged` from a subfolder (exit 3); keep that. `diff.relative` drops files only in a subfolder (tested), so `--no-relative` is a second guard.
- No call that builds the list uses a path pattern, so `GIT_LITERAL_PATHSPECS` and the like have no effect. Settings for colour, renames, quoting, external diff tools and submodules didn't change the output (tested).
- For explicit paths, read the whole index once with `git -C <top> ls-files -s -z`. Look each path up in two forms, relative to the top: with its parent folder resolved, and as text only. So `./a`, `d/../a`, absolute paths and runs from a subfolder all match, also if a parent folder was replaced by a link. If the forms name two entries, read both. This is what catches `working-tree-encoding` in CI, which passes paths. CI needs no change.
- **The path of an input** is relative to the top of the repository: as git writes it for an object, and with the parent folder resolved for a working copy. If that lies outside the repository, or there is none, use the path as given, without a leading `./`. The stamp rule, the known-benign rules and the output all use this path, so `./a`, absolute paths and `--all` behave alike.
- Outside a git repository, scan the working copy only, and print one line that says so. "Outside" means that `git rev-parse` fails **and** there is no `.git` in the current folder or above it, and no `GIT_DIR`. In every other case a git failure is exit 2. A repository owned by someone else also makes `git rev-parse` fail with 128.
- Pass the rest of the environment to git unchanged. A pre-commit hook depends on `GIT_INDEX_FILE`.
- Run the collector under `with_timeout "$GATE_TIMEOUT"`, without a retry. It gets no extra time for large inputs, unlike the two scans. In a partial clone, git may fetch.

**What to do with each kind of entry**

| Entry | Action |
|---|---|
| Regular file | Scan its bytes. |
| Link, also a broken one | Scan the target text. Never follow it. This is about the last part of the path only: a link in a parent folder is followed, and the file behind it is scanned, also outside the repository, because this gate never prints what it reads. In the target text, replace line feeds and carriage returns with spaces. |
| Link whose cleaned text contains `pragma:`, in any case | **Refuse,** from the working copy and from a git object. Otherwise the text could switch off its own scan. A link in git can hold a NUL inside that word (tested), so check every cleaned copy. |
| Submodule: a folder on disk or a git object, where the **new** mode in the diff, or the mode in the index, is `160000` | Leave out and name it. Its content belongs to another repository. If a file or a link has replaced it, scan that: the old mode doesn't count, and neither does the index for what is on disk. |
| Empty directory | Leave out and name it. |
| Any other directory | **Refuse:** `is a directory; pass its files, or use --all`. |
| Merge conflict (status `U`, or an index entry whose stage isn't 0) | **Refuse.** |
| Unreadable file, missing object, socket, pipe | **Refuse.** |

**What it writes in `<dir>`**

For all inputs, with no encoding test, replace every byte except tab, line feed, carriage return, NUL and printable ASCII with a space. Then change each carriage return, NUL, line feed to carriage return, line feed. Otherwise a UTF-16 line end would count as two lines in the second copy (tested).

Then deal with the NULs. An input without NULs gets one cleaned copy, `N`. An input with NULs gets two, `N` and `Ns`. A third copy, `Nu`, keeps the original text. Every copy goes to both folders and is scanned:

| Copy | NULs | Covers |
|---|---|---|
| `N` | delete a single one; replace a run of two or more with one space | UTF-16, also with U+0000 between strings, which gives a run of three; one NUL inside a key |
| `Ns` | replace each one with a space | ASCII text with NULs between strings, also when the file holds UTF-16 too |
| `Nu` | keep them. This copy isn't cleaned; only the line ends are changed as above. Written only if the input is valid UTF-8, and either cleaning changed it or it holds a NUL | what cleaning hides: a password that begins with `é`, a YAML file with a non-ASCII key, a NUL right after `pragma:` that makes an allowlist comment invalid |

Tested with GitLab, AWS and Artifactory keys in both byte orders. Artifactory needs the space, because its keys are found only at a word boundary. Neither rule touches a line feed or a carriage return beyond the change above, so line numbers are the same in every copy. What this leaves open is in section 3. Everything else is read the same way by both passes: detect-secrets splits lines at line feeds and carriage returns only.

| File | Content | Purpose |
|---|---|---|
| `typed/N<suffix>` | a copy of input `N`; `Ns` and `Nu` have files of their own | detect-secrets' normal pass |
| `raw/N.txt` | `x ` and then the same copy | the plain-text pass. The `x ` stops INI parsing and keeps line numbers |
| `typed/marker.txt`, `raw/marker.txt` | a made-up AWS key id, built at run time | proof that each pass read its folder |
| `inputs.json` | for each `N`: path, source (`working copy`, `git object`, `link target`, `link target in git`), size; from S4 also `excused` | reporting |
| `names.txt` | the printable name for each `N`, with its source as in step 3, one per line | the shell fallback |
| `totals` | the number of inputs, and the size of the larger folder in whole MiB, rounded **down** | "nothing to scan" and the time limit |

- The suffix is the one `os.path.splitext` gives for the last part of the name, if it matches `\.[A-Za-z0-9_]{1,16}$`. Otherwise there is none. A link always gets `.txt`.
- Give `package-lock.json`, `packages.lock.json`, `Brewfile.lock.json`, `Package.resolved` and `Cartfile.resolved` the suffix `.lock`. The normal pass then skips them, as it does today. Their hashes would otherwise be reported.
- A validation stamp gets no `typed` copy: a regular file whose path, relative to the top, matches `scripts/framework/validation-stamps/[^/]+\.stamp` in full. It is scanned in the plain-text pass. Before S2 it wasn't scanned at all, except if someone typed it with a leading `./`: then it got the normal pass. The plain-text pass is enough for such a file (ruling on #2772, point 21). It is a generated list of hashes, and the normal pass would report them.
- Names from the PR are never used as file names. This removes problems with `-`, quotes, line breaks and paths outside the current folder.

**Exit codes:** 0 = everything was collected. 1 = something was refused; each is printed, and the rest is still written. 2 = it could not run. **The gate fails on every status except 0**, also on a timeout (124) or a signal (137). `NOT CHECKED` needs exit 0 and a total of 0. The same holds for each helper: a status that isn't listed is a failure. If everything was refused, nothing is scanned and the gate fails. As a last guard, the gate passes only if a flag was set after both scans and the report ran.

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
- Both runs get `PYTHONUTF8=1`. Under another locale, detect-secrets can skip a file without saying so.
- `--no-verify` applies to both. The gate no longer sends possible keys to AWS, and a revoked key is still reported.
- Keep `run_with_retry`, `HOS_DETECT_SECRETS_BIN` (made absolute, as in r2, because the current folder changes) and the "exit 2 is a usage error" message.
- The time limit for each pass is `GATE_TIMEOUT` plus 20 s per MiB in `totals`, so an input under 1 MiB gets no extra time. `GATE_TIMEOUT=0` still means no limit. `GATE_TIMEOUT` and `GATE_RETRIES` must have one to six digits and are read in base 10; anything else fails the gate, because both reach shell arithmetic. A fixed limit would newly fail large images and archives, which the plain-text pass reads and today's gate skips.
- If a run doesn't complete, also print the three largest inputs from `inputs.json`.

**Without detect-secrets:** run the existing `grep` patterns with `grep -rlaiE` over `raw/`, and print names from `names.txt`. `N.txt`, `Ns.txt` and `Nu.txt` all stand for line `N`; report it once. Ignore `marker.txt`. Any other name fails the gate, and so does a `grep` exit of 2 or more, which is also what a missing folder gives. It never prints the matching line.

#### Step 3: report

Extend `scripts/oversight/secret_scan_logic.py`:

```
secret_scan_logic.py filter --inputs <dir>     # reads <dir>/typed.json, <dir>/raw.json and <dir>/inputs.json
secret_scan_logic.py filter                    # stdin, unchanged
```

- Run the known-benign rules once **for each copy**, with its real path and its own text from `<dir>`, without the `x ` that was added to a `raw` copy. Only then remove duplicates: report the same path, source, line and type once, and report it if any copy keeps it. So the two passes and all copies of one input give one finding, but a key in both the git object and the working copy is reported for both. Two copies of one path can differ, and the text of one must not excuse the other (tested).
- Name the source for anything but a working copy: `a.txt (git object):3`, `link (link target):1`, `link (link target in git):1`.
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
- A folder argument is refused, unless it is empty or a submodule.
- A large input gets more time instead of failing at 60 s, so a run can take longer.
- Paths containing `swagger` are now scanned.

### 2.4 `lib/changeset.sh` and `run_gates.sh`

**For the secret scan (S2, merged)**

- Add `hos_changeset_selector <label> [arg ...]`. It has the same grammar, messages and exit codes as `hos_changeset_parse`. Both functions must share one parser.
  - For `--staged`, `--diff` and `--step` it runs today's `git diff --name-only` calls. So it resolves the ref or range: a bad one gives exit 3, git's message on stderr and nothing on stdout. It sets `MODE`, `REF` and `STATUS=ok`, and `HOS_CHANGESET_FILES` to the listed names. It drops nothing that is missing on disk.
  - For explicit paths it still ends with exit 3 for a path that is neither on disk nor known to git. It keeps every other path, also if it is missing on disk, and prints no "excluded" line. A broken link is on disk: test with `-L` as well as `-e` before asking git.
  - It doesn't refuse a name from git that begins with `-`, because no name reaches a tool. `run_gates.sh` still refuses one for the whole run (exit 3), as today.
  - `--empty-changeset` still gives `STATUS=empty`, `NOT CHECKED` and exit 0, without the collector.
  - The summary line stays `changeset = N file(s) from <source>`. The names from git serve only for that count; the collector makes its own list.
- Only `secret_scan.sh` calls it. Except for `--empty-changeset`, it takes "nothing to scan" from `totals`.
- `run_gates.sh` passes `secret_scan` the original arguments (`"$@"`) instead of a file list. Other gates get what they get today.
- In `gate-results.json`, `secret_scan`'s record has `files_forwarded: null` and `outcome: "self-resolved"`. Nothing in the repo reads either field.
- A failure of `secret_scan` always fails the run, unless the runner sees it as suspended, as today: exit 1 and `GATE FAIL`, also if the list for the other gates is empty. Only if no gate failed, the last line for an empty list becomes `GATE NOT RUN: <source> resolved to 0 scannable files for the other gates; secret_scan made its own list, see above`.

**For the other gates (S3)**

They run tools on real files, so they keep reading the working copy. S3 makes them stop when that isn't what the selector names.

**With `--staged`: refuse if the working copy isn't what is staged.** Compare the bytes ourselves instead of asking git.

- Add `changeset_logic.py staged-differs`, run with `python3 -I`. It loads `gates/secret_scan_input.py` by its path, as it already loads `git_depth.py`, and uses that file's `raw_diff` and `read_index`. So the list, the git settings and the strict patterns are the collector's.
- **A staged path is unchanged only if all of this holds.** Everything else counts as different.
  - It isn't a merge conflict, and git names an object for it.
  - On disk, every part before the last is a folder. A link to a folder isn't one. Submodules have a rule of their own, below.
  - On disk, the last part is of the same kind as in the index: a regular file, or a link. Read it without following it and without waiting for a pipe, as the collector does.
  - Its raw bytes, or the link's text, hashed as a git blob, give the id in the index. Use sha1 for a 40-digit id and sha256 for a 64-digit id.
  - If it is a link, it also passes the next test.
- **Staged links.** The gates follow a link and read its target (tested), so the link's text isn't enough. Start at the top of the repository and take the parts of the link's own folder, then the parts of its target, one at a time. Do this once in the index and once on disk. Both walks must go through:
  - **Every part before the last must be a folder,** in the index and on disk. In the index, a folder is a path with entries below it and no entry of its own, in any stage. On disk, it is a real folder, not a link to one. A regular file there means different (exit 3).
  - **The last part must be a regular file:** in the index one entry without a conflict, with mode `100644` or `100755`; on disk a regular file whose bytes match that entry.
  - `..` goes up one folder. Above the top, the walk fails. `.` and an empty part stay where they are, and are parts too. So `a.sh/` and `a.sh/.` fail: `a.sh` isn't the last part.
  - An absolute target fails.
  - Don't shorten `d/../a` to `a` first: if `d` is missing on disk, or is a file there, the link is broken there.
- **There are no exceptions for links.** A link that is absolute, leaves the repository, enters a submodule, passes through a second link, ends at a folder, or is broken is refused, even if the index and the disk agree. Links to folders: revision 6 said that no gate reads them, which is wrong. For a link named `pkg.py`, flake8 and mypy check the files in the folder (tested), and none of those is compared. Broken links: there is no staged file to check.
- **Submodules:** only the new mode in the diff counts. For mode `160000`, take the parts of the path one at a time on disk. Each part that exists must be a real folder, the last one too; a file or a link counts as different. At the first missing part, stop: the submodule is unchanged. The content isn't compared, so the gates must not read it (see "With every selector that makes a list").
- **Line endings, Git LFS and `working-tree-encoding`.** The rule compares with the staged bytes, not with a clean checkout. A file that git converted on checkout differs and is refused. With `eol=crlf`, a new file that still has plain line feeds on disk equals its staged version and isn't refused, although a clean checkout would have other line ends (tested). That is right: the gates then read exactly what is staged.
- Output: the paths that differ, NUL-separated. Exit 0 = none, 1 = some, 2 = could not compare. Any other status counts as 2.
- **How the shell calls a helper,** here and for `unreachable` below: send its output to a temporary file, keep the exit status with `|| rc=$?`, test it, then read the file and delete it. `$( )` drops NULs, `<( )` loses the status, and `set -e` is off, because the gates call the parser with `||` or `if !`. If `mktemp` fails, that is exit 3.
- `hos_changeset_parse` calls it for `--staged`, before missing files are dropped. Any status but 0 ends with exit 3. So `run_gates.sh --staged` stops there, before any gate runs. `hos_changeset_selector` doesn't call it: `secret_scan.sh --staged` alone still scans.
- Message, with control characters in names replaced by `?`: `cannot check the staged version of: <paths>. The working copy differs, or a link does not lead to an unchanged tracked file. Stage or stash the change, or use --diff HEAD to check the working copy (before the first commit, pass the paths).`

**With `--diff`, `--step` and explicit paths**

- **A path that can't be looked up isn't "deleted".** If a folder has no search permission, `[[ -e ]]` is false for the files in it. Git reports them as deleted, or, for a file that is new since `<ref>`, doesn't list them at all. So `--diff HEAD` can give `NOT CHECKED` and exit 0 today, in the secret scan too (tested). No list from `git diff` is complete here, and rename detection can hide a deleted path as well. So don't work out which paths are missing: **look up every path in the index.**
  - Add `changeset_logic.py unreachable [--index] [--no-follow]`, run with `python3 -I`. It reads NUL-separated paths. With `--index` it also takes every path from `read_index`. It prints the paths whose lookup is uncertain, with the output and exit codes of `staged-differs`. Any status but 0 ends with exit 3. This repository has 9,195 tracked paths; looking them up takes 0.02 s.
  - **The lookup** first asks for the path itself, without following its last part:

    | Answer | Meaning |
    |---|---|
    | Found | It is there |
    | "No such file", or "not a folder" (a file stands where a folder should be) | It isn't there. No tool could open it, so nothing is hidden |
    | Anything else, such as "permission denied", or "too many links" from a loop above it | **Uncertain** |

    If it is there and is a link, follow it, unless `--no-follow` is given or the path came only from the index. "No such file", "not a folder" and "too many links" then mean a broken link. Any other error is uncertain.
  - Two callers. `_hcs_resolve_via_diff`, for `--diff` and `--step`, passes `--index` and the first listing, which also names paths that are no longer in the index. With `hos_changeset_selector` it adds `--no-follow`, because the secret scan never follows a link. `hos_changeset_parse` passes all explicit paths, without `--index`: typed paths are the whole list. The secret scan's collector already refuses such a path.
  - So a tracked folder that can't be searched stops these runs even if the change doesn't touch it, and `secret_scan.sh` with a range or `--step` stops too, although it reads only git objects. Such a checkout is broken, and one rule is safer than working out who reads what.
  - Message, with control characters replaced by `?`: `cannot look up: <paths>. Give search permission on the folder, or remove the link.` For a failure of the helper: `could not check whether every path can be looked up`.
- **A broken link** is still left out by `hos_changeset_parse`, but not as "deleted". Its message is `broken link, nothing to check behind it, excluded: <path>`. It replaces the message for every answer of the classifier except `fabricated`, and the hint about a shallow clone isn't printed for it. The classifier runs as before, so a path that git never knew is still exit 3. If nothing else is in the list, the gates print `NOT CHECKED`. Link text stays gap 16. `hos_changeset_selector` keeps broken links, and the secret scan reads their text.
- **`--diff` with `X^!` or `X^@`** (point 5 of #2772) is fixed in S3, because S3 changes the same function. After the first listing has succeeded, `hos_changeset_parse` applies the table in section 2.3 to a `--diff` argument, with the same git settings, and ends with exit 3 where the table says exit 2. So a bad ref keeps today's message. An argument that begins with `-` never gets that far: the parser already refuses it before any git call (exit 2, tested). `hos_changeset_selector` doesn't do this: the collector has its own check, and its tests stay as they are.
- **A failure of the second listing** in `_hcs_resolve_via_diff` is ignored today (`|| true`). It becomes exit 3.

**With every selector that makes a list**

- **Submodules are left out by `hos_changeset_parse`.** Today flake8, black and mypy check the folder of a submodule named `pkg.py`, whatever revision is checked out there, also with `--staged` (tested). For each folder in the list, ask `hos_changeset_path_kind`. If the answer is `skip-submodule`, drop the path and print `<label>: left out (submodule): <path>` on stdout, with control characters replaced by `?`, as the shell gates do now. It doesn't count as "not on disk". If nothing else is left, the status is `empty` and the gates print `NOT CHECKED`. The content belongs to another repository, as in sections 2.1 and 2.3.

`--step` and `--diff A..B` keep checking today's working copy in these gates. A later step may have changed the same file, so refusing would break normal use. Say so in the usage text. The runbook line "the other gates still read the working copy with `--staged`" is replaced by the new rule.

### 2.5 Allowlist comments (slice S4, a decision for the human)

**The finding (Codex: high, CWE-807; ours: medium).** A PR can add a key and, on the same line, `# pragma: allowlist secret`. Both passes then skip that line. `main` does the same, and the comment is visible in the diff. But the 2026-12-18 amendment on #2654 says that high security findings always block. Leaving this as it is would be an exception, and only the human can grant one.

**Recommendation: adopt S4.** The plain-text pass ignores these comments, with one more option: `--disable-filter detect_secrets.filters.allowlist.is_line_allowlisted`. The normal pass keeps them. So a comment can still excuse a password or a random string, but not a key with a known format. This also closes points 16 and 18 of #2772 for such keys, where a NUL lets a comment hide one (tested).

**The way out** is `contract/secret-scan-exceptions.txt`. `contract/**` is already protected here and in consumer projects, so each entry needs a human's approval. An entry excuses the plain-text findings of an input with exactly that path and that id. Any edit ends it. The file doesn't exist until someone needs an entry.

- **The format.** The file is read as bytes, and only a line feed ends a line. An entry is the id, one space, and the path: `^([0-9a-f]{40}|[0-9a-f]{64}) (.+)$`. Split at the first space, so a path can hold spaces. The path is the one git prints with `-z`: relative to the top, without quotes or escapes, and without a leading `./`. An empty line and a line that starts with `#` are ignored. Any other line can't be parsed. A NUL anywhere, or a carriage return at the end of any line, also of a comment, means that the file can't be parsed. A path with a line feed can't be listed.
- **The id** is a git blob id in the repository's own format, which `git rev-parse --show-object-format` prints. An answer other than `sha1` or `sha256` is exit 2, and an id of the other length can't be parsed. Once the file is staged, `git ls-files -s -- <file>` prints the id. `git hash-object --no-filters <file>` prints the one of a working copy. If the working copy and the staged copy differ, each needs its own entry.
- **The collector does the matching,** in `add`, which has the original bytes before any cleaning. It compares the id of those bytes and the path, and records `excused` in `inputs.json`. The path is the one that goes into `inputs.json`, but compared as bytes, before it is decoded. So a path that isn't UTF-8 works too. The flag belongs to the input, so it covers all its copies: `N`, `Ns` and `Nu`. The report only reads it. No path is read again.
- **What an entry doesn't excuse:** a finding of the normal pass. If that pass reads the file and knows the key's format too, the line also needs an `allowlist` comment. The report prints each excused finding. If a plain-text finding stays, the failure message names the exceptions file and the line format, and says that the entry must be staged or committed and that the comment may be needed as well. What can't hold a comment has no way out for such a key: a `.json` file, and the text of a link, where `pragma:` is refused. That fails today too.
- **Without detect-secrets** the `grep` patterns ignore the list, so an entry excuses nothing there.
- **Where the list is read from:** the regular file of that name at the top of the repository, from the index for `--staged` and otherwise from the checked-out `HEAD`. Never from the working copy or the current folder. Nothing in git at that path, no commit yet, or no repository means no exceptions, which can only add findings. "No commit yet" means that `git rev-parse --verify --quiet 'HEAD^{commit}'` exits 1; any other status except 0 is exit 2. Anything there that isn't a regular file (mode `100644` or `100755`) is exit 2: a link, a submodule, a folder or, in the index, a merge conflict. Git lists no entry for a folder itself, so look through the whole list (`git ls-files -s -z`, or `git ls-tree -r -z --full-tree HEAD`) for entries below the path too. A line that can't be parsed, a missing object or a git failure is also exit 2.
- **Trying an entry locally:** stage the file and the entry, and run `secret_scan.sh --staged`. For the other selectors, commit the entry first. An entry that is only on disk has no effect, and the failure message says so.
- **What this does not stop:** a PR can add its own entry, and the scan in CI then passes. The human approval that `contract/**` needs is what stops the merge. A key that was already pushed is exposed in any case and must be revoked. Reading the list from the base commit would close this (Codex: medium; ours: low). It belongs to the base-commit work on #2747, because the PR can change the code that reads the list as well.

| | |
|---|---|
| Measured here | 27 files mention the comment. The change gives **5 new findings in 5 test files**, all fake (measured again with S2's collector on 2026-12-31). S4 rewrites them to build the value at run time, so no entry is needed. Ignoring the comments in the normal pass too would give 37 in 22 files, mostly hashes and test strings. |
| For | One comment no longer hides a real key. Few false findings. No exception to the ruling for keys with a known format. |
| Against | Consumer projects with fake keys, tokens or private keys in fixtures get a failure when such a file is in a changeset, and need an approved entry. |
| Risk that stays | A comment still hides a password or random string from a contributor's own PR. Someone who means harm can also split or encode a key. |

**What the human decides, and where.** The decision is made on the **S4 code PR**. Its files are protected, so it can't merge without the human's approval. Approving it accepts the change and the first remaining risk. `keep allowlist comments` there drops S4, as an exception to the amendment. Merging this design is not an answer, because `docs/v0.7.0` isn't protected. Until the decision, the finding is open at Codex's high. S3 doesn't wait for it.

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
| 5 | Folder argument partly scanned | Fixed in S2: refused. The shell gates refuse it from S1 |
| 6 | Paths outside the current folder dropped | Moot in S2 |
| 7 | Large files fail | Fixed in S2 for the sizes measured: the time limit grows with the size, and the message names the largest inputs. **Open, low:** about 2 MiB or more of empty lines can still time out and fail |
| 8 | `--all` stops with exit 126 | Moot in S2 for this gate |
| 9 | The fallback doesn't read UTF-16 | Moot in S2 |
| 10 | `timeout` has no `--kill-after` | **Open, low.** The job limit applies |
| 11 | Temporary names in hidden findings | Fixed in S2 |
| 12 | Lines read as a heredoc start | Moot in S1 |
| 13 | Heredoc text checked as code | **Now intended.** It can cause a false failure, never a false pass |
| 14 | `files_forwarded` leaves out links | Moot in S2 |
| 15 | "GATE NOT RUN" for a links-only change | Fixed in S2 |
| 16 | `portability_check` ignores link text and folders | Folders and pipes fixed in S1. **Open, low:** link text, also of a broken link |
| 17 | Temporary files left after a kill | Fixed in S1. SIGKILL still leaves them; the reaper removes them |
| 18 | Git told not to report a change | Moot in S2, fixed in S3 |
| 19 | File changes between comparison and scan | Moot in S2. **Open, low** for the other gates with `--staged`; Codex rates it medium. It needs a process that can write to the user's checkout, which could also change the gate itself, and CI doesn't use `--staged`. Scanning a snapshot isn't cheap: lint, type and security tools need the project's settings, imports and paths around the file |
| 20 | `working-tree-encoding` hides a key | Fixed in S2, also in CI. **Open, low:** `bash_check` and `portability_check` still read the checked-out text |
| 21 | A failed second listing is ignored | Moot in S2 for the secret scan, fixed in S3 |
| 22-26 | More lines read as a heredoc start | Moot in S1 |
| 27 | `mapfile\` and a line break | Fixed in S1 |

### Also open

#2770 (S1) and #2772 (S2) hold the smaller points that the reviews of those slices left open. S3 fixes point 5 of #2772, and S4 fixes its points 16 and 18 for keys with a known format. No slice takes the others.

- **`--all` in the secret scan reads only nine file types, and links (medium, older).** A key in a `.md` or `.js` file is found when that file is in a diff, but not by `--all`. Print the limit. Widening it needs its own count of false findings.
- **A range or `--step` doesn't see a key that was added and removed inside it** (Codex: high; ours: medium). `main` had the same limit before S2, and CI passes file names. ScottThurlow accepted it for S2 by approving PR #2773, which stated it. It stays open work in #2757.
- **`--diff <ref>` lists only what git reports** (low). A changed working copy isn't listed if git was told not to look at it (`assume-unchanged`, `core.ignoreStat`) and its index entry equals `<ref>`. Say so in the usage text.
- **A password that begins with a non-ASCII letter,** in a file that isn't valid UTF-8 (low, #2772).
- **`--all` and no selector** (low). S3 doesn't add the lookup there. The secret scan, `bash_check` and `portability_check` fail if they can't list a folder; the lint, type, security and template gates ignore that.
- **A missing path with a line break in its name** (low). The classifier takes one path per line, so the message shows two odd names. The path is still left out or refused, never passed over.
- **UTF-16 text in which a non-Latin character touches a key** (low). For example, hiragana directly before an Artifactory key: the character leaves a letter or digit beside the key. A space or quote between them is enough to find it.
- **Unusual mixes of NULs** (Codex: medium; ours: low). Not found: UTF-32 text; a key with two or more NULs in a row inside it; and, for keys found only at a word boundary, a key with a NUL inside it and another beside it, or a UTF-16 key one NUL after ASCII text. No fixed set of copies covers every mix, and refusing such files would refuse ordinary images and archives. `main` doesn't find these either. Apart from UTF-32, someone has to build the mix on purpose, or a binary file has to hold it by chance.
- **`--step` and ranges in the other gates** read the working copy (low, section 2.4).
- **Encoded or compressed content is not decoded** (low). This holds for any text scanner.
- **`allowlist` comments** (Codex: high; ours: medium). They hide a key from both passes until S4, and a password or random string after it. See section 2.5. In the plain-text pass, the `nextline` form already has no effect on line 1, because of the `x ` in front. After S4, that pass ignores both forms on every line.
- The base-commit work, and every other item on #2747, stays open.

---

## 4. PR slices

This document changes only in PRs of its own. The slices land in this order. Each is a separate PR from fresh `main`, stays on #2747, and says "part of" instead of closing it. Expected tier is **HIGH** for all of them, because they change protected gate files. The risk assessor confirms it.

| Slice | Content | Files |
|---|---|---|
| **S1** (merged, #2771) | Sections 2.1 and 2.2 | `gates/bash_check.sh`, `gates/bash_check_scan.py` (new), `gates/portability_check.sh`, `lib/changeset.sh` (one new function), `docs/SHELL-PORTABILITY.md`, `SCRIPTS-INDEX.md`, `tests/oversight/test_shell_gates_input.py` (new), one reworded line in `scripts/framework/validate_scripts.sh`, prompt artifact: **9** |
| **S2** (merged, #2773) | Section 2.3 and the first half of 2.4 | `gates/secret_scan.sh`, `gates/secret_scan_input.py` (new), `secret_scan_logic.py`, `lib/changeset.sh`, `run_gates.sh`, `docs/OVERSIGHT-RUNBOOK.md`, `SCRIPTS-INDEX.md`, `tests/oversight/test_secret_scan_input.py` (new), `test_scan_gates_empty_args.py`, `test_run_gates_artifact.py`, prompt artifact: **11** |
| **S3** | Second half of 2.4 ("For the other gates") | `lib/changeset.sh`, `changeset_logic.py`, `run_gates.sh` (header), `docs/OVERSIGHT-RUNBOOK.md`, `tests/oversight/test_staged_matches_worktree.py` (new), prompt artifact: **6** |
| **S4** | Section 2.5. The human decides on this PR | `gates/secret_scan.sh`, `gates/secret_scan_input.py`, `secret_scan_logic.py`, `docs/OVERSIGHT-RUNBOOK.md`, `tests/oversight/test_secret_scan_input.py`, the 5 test files with a fake key, prompt artifact: **11** |

- Sign-off files are not counted.
- S3 and S4 don't depend on each other. Land S4 soon, because its finding stays open at Codex's high until then.
- Start each slice from `main`. Nothing more is taken from the old branches.
- Until S3 lands, the other gates with `--staged` behave as they did before S1.
- The S3 PR body must list the links that `--staged` now refuses (section 2.4) and the new exit 3 for paths that can't be looked up, because projects that install HOS get both.
- These existing tests must pass **unchanged** in S3: `test_gate_arg_grammar.py` (its summary line and bad-ref cases fix what the selector prints), `test_run_gates_changeset.py`, `test_gate_diff_parity.py`, `test_secret_scan_validator_artifact.py`, `test_oversight_gates_workflow.py`, `test_shell_gates_input.py`, `test_scan_gates_empty_args.py` and `test_secret_scan_input.py`. S4 changes some of them. The installer copies all of `scripts/oversight/`, so the new files need no list entry.
- All shell code must parse on bash 3.2. Check with `docker run --rm -i bash:3.2 bash -n`.

---

## 5. Tests

Use real gates in scratch repositories. Build test keys at run time, so that our own scan doesn't flag the test files. The tables for S1 and S2 describe tests that have merged.

### S1

| Bug class | Cases |
|---|---|
| Later code hidden by a false heredoc | One test, one parameter per line from #2754 F1 and gaps 12 and 22-26, plus r2's list. Each is followed by `mapfile` and the marker line. All must be reported, with the right line number. |
| Real heredoc text | `mapfile` and `${x^^}` in a body: reported. r2's tests that expected a skip are reversed. |
| Word end | `mapfile\` and a line break, `mapfile$IFS-t`, `bash -c "\${x^^}"`: reported. `mapfile/readarray` in text: not reported. |
| Comment lines | `# no mapfile`: not reported. A `#` line after a line that ends in one backslash: reported; after two: not. A carriage return or form feed before `# ; mapfile`, and a NUL inside `mapfile`: reported. |
| Unread input | Unreadable file, folder that can't be listed, pipe named `x.sh`, link to a pipe (with a time limit): exit 1 and named, both gates. Scanner crash: exit 1. A failed `find`: exit 1. |
| Folders | Both gates. Ordinary folder, `.` and a folder named `x.sh`: exit 1 and named. Empty folder, submodule and link to a folder: left out and named; alone, `NOT CHECKED` and no `GATE PASS`. Another repository that isn't a submodule, and a folder outside any repository: exit 1. |
| Links | Both gates. A link, or a path through a linked folder, that ends at a tracked file: checked. One that ends at an untracked file or outside the repository: exit 1 and named, and its content isn't printed. |
| NULs | `portability_check`: a path in UTF-16 text and one with a NUL inside: reported. |
| Internal error | An error in a gate on bash 3.2 never gives exit 0. |
| No false findings here | The scanner over this repo's `.sh` files reports only the two known files. |

### S2

| Bug class | Cases |
|---|---|
| Staged text isn't the working copy | Key staged, then: file changed, link changed, `assume-unchanged`, `skip-worktree`, deleted from disk, clean filter in the user's git settings. All must fail, for `secret_scan.sh --staged` **and** `run_gates.sh --staged`. For the runner, check only for a non-zero exit and no `GATE PASS`: S3 changes the exit from 1 to 3. |
| The reverse | Clean text staged, key only in the working copy: `--staged` passes. |
| Range isn't the working copy | Key in the commit, working copy cleaned: `--diff A...B` and `--step` fail. |
| Ranges without `..` | Key in the commit, working copy cleaned: `--diff 'HEAD^!'` and `--diff 'HEAD^-'` fail. `HEAD^!` and `HEAD^@` on a merge, `HEAD^!` and `HEAD^@` on a first commit, `HEAD^!` in a clone of depth 1, and an option such as `--branches=x`: exit 1, no pass. `HEAD^-2` and `A...B` with two merge bases are read. |
| `--diff <ref>` | Fails for a key that is only in the working copy (also for `:/text` and `HEAD^@`), one in a staged change marked `assume-unchanged`, and one that was staged and then cleaned or deleted on disk. |
| Path forms | `working-tree-encoding` file given as `./a`, `d/../a`, an absolute path, and from a subfolder: all fail. A path that is staged but missing on disk, or whose parent was replaced by a link: fails. A path that is neither: left out and named. |
| Object ids | `--staged` in a sha256 repository. |
| Outside git | No repository: scanned, with the notice. `git rev-parse` fails but `.git` exists: exit 1. |
| Encoding | `working-tree-encoding` with explicit paths and with `--staged`; Latin-1; UTF-16; a NUL inside a key; a NUL, control byte or `é` directly beside a GitLab or Artifactory key; a UTF-16 key between U+0000 characters, in both byte orders; a file with both an ASCII key between NULs and a UTF-16 key; lone carriage returns; one 5 MB line; a password that begins with `é`; a YAML file with a non-ASCII key; a NUL right before or after `pragma:` in a comment. All fail and name the file, in both passes where the type allows. |
| Git settings | None of these hides a key: `git replace`, a graft, a file monitor that reports nothing, `GIT_LITERAL_PATHSPECS=1`, `color.ui=always`. With `diff.relative=true`, the collector and the shared listing, called from a subfolder, still list a file outside it; the gate itself gives exit 3 there. |
| Git output | A damaged object, a short reply, a list of paths or of index entries that is cut short, and 1,000 large objects: refused, and no hang. |
| Links | To a file, to a folder, broken; explicit, `--diff`, `--staged`, `--all`. A target with `pragma:` or `PRAGMA:` is refused, from disk and from git, also with a NUL inside the word. An explicit file behind a linked folder is scanned, also outside the repository. A link whose two copies are the same is reported once, as `link target`. A link and a file with the same bytes are both scanned. A link with a key as the only change: `run_gates.sh` exits 1 and ends with `GATE FAIL`, not `GATE NOT RUN`. |
| Skipped by detect-secrets | `.svg`, `.lock`, `package-lock.json`, `.bin`, a `swagger` name, an INI comment, a YAML comment: all fail. A clean `package-lock.json` with real-looking hashes passes. |
| Refusals | Folder, merge conflict, unreadable file, pipe, missing object: exit 1 and named. A refusal next to a finding prints both, also for a missing object. |
| Submodule | A non-empty submodule folder beside a key in a non-ASCII name: left out, and the key is found. A submodule replaced by a file or by a link with a key, staged and only on disk: fails. |
| Names | Line break, quote, leading `-`, two files with the same name in different folders: right name in the output, no control characters. |
| Known-benign rule | The `head_sha` exemption still works through `--inputs`, and reads the scanned copy. The hidden finding shows the real path. If the index copy qualifies and the working copy holds another value on that line, it fails; also the other way round. A rule sees line 1 of a `raw` copy without the `x `. |
| Duplicates | A file whose staged and working copies differ but hold the same key on the same line, and a link whose two targets do: reported once for each source, also by the fallback. One input that holds a NUL and a key that both passes find: reported once. The same after UTF-16 line ends (CR LF) in a file whose ASCII key both copies show: once, with the right line number. |
| Stamps | A clean stamp passes, also as `./...`, as an absolute path and with `--all`. A stamp with a key fails. |
| Tool failures | git fails, detect-secrets exits 2, times out, prints bad JSON, or returns an empty result with exit 0 (no marker); the collector crashes, is killed or times out: exit 1, never `NOT CHECKED`. `<dir>` is gone after each of these and after SIGTERM. |
| Way out | On bash 3.2 (`docker run --rm -i bash:3.2`), with the trap block taken from the gate: an unbound variable, a `set -e` failure, a plain `exit 0` and the end of the script all give 1, `_finish 0`, `2` and `3` give their code, and the folder is gone each time. In the gate, no `exit` stands outside the trap block. |
| Time limit | A stub that needs longer than `GATE_TIMEOUT` passes when the input is large and fails when it is under 1 MiB. `5m`, a hidden command and a superscript digit in `GATE_TIMEOUT` or `GATE_RETRIES` fail and aren't printed; `010` means 10. |
| Network | Both runs get `--no-verify`. |
| Many files | `--all` with a list longer than the argument limit completes. |
| Fallback | Same unread-input cases without detect-secrets. A clean run passes. A hit in `Ns.txt` or `Nu.txt` names the right file, once. A `grep` error fails. The matching line is never printed. |

### S3

| Bug class | Cases |
|---|---|
| Comparison misled | File, link, deleted file, `assume-unchanged`, `skip-worktree`, clean filter, file replaced by a link, a parent folder replaced by a link to a folder with the same files, a submodule replaced by a file or a link, a submodule below a linked folder, a file that git converted on checkout (`eol=crlf`), merge conflict: exit 3 and named, also with `diff.relative=true`, for `run_gates.sh`, `bash_check.sh` and `portability_check.sh`. The message names `--diff HEAD`. |
| Staged links: the two sides differ | Target changed on disk, deleted on disk only, replaced on disk by a folder, untracked, or removed from the index only: exit 3. `d/../a.sh` with the tracked folder `d` **replaced on disk by a file**, and with `d` deleted on disk only: exit 3. A folder on the way that is a link, in the index only and on disk only: exit 3. A folder that also has a conflicted entry of its own in the index: exit 3. |
| Staged links: refused although the two sides agree | Absolute; outside the repository; in a submodule; a second link; a folder, also one named `pkg.py`; broken; `a.sh/` and `a.sh/.`; a link to itself: exit 3. |
| No false refusal | A link to an unchanged tracked file, also from a subfolder and through `d/../a.sh`; no later change; file only touched; an unstaged change in a file that isn't staged; a staged deletion; a submodule, also without its folder or the folders above it; a new `eol=crlf` file with plain line feeds: no exit 3. |
| Secret scan | `secret_scan.sh --staged` alone still scans in each case above. |
| Paths that can't be looked up | In a folder without search permission, for a shell gate, for `run_gates.sh` **and** for `secret_scan.sh`, alone and beside a clean change: a committed file with `--diff HEAD`; a staged new file with `--diff HEAD`; a file committed after `<ref>` with `--diff <ref>`; a committed file whose copy in another folder is staged, so that git sees a rename; a file with `--diff A..B` and `--step`; a file that the change doesn't touch. All exit 3 and named, never `NOT CHECKED`. As an explicit path: exit 3 in the shell gates, exit 1 in the secret scan. |
| Lookup answers | A tracked folder replaced by a link to itself: exit 3. Replaced by a file or by a broken link: its files count as deleted. A changed link into a folder without search permission that holds no tracked files: exit 3 in the shell gates, scanned by `secret_scan.sh`. The same link, tracked but not changed: no refusal. |
| Submodule named `pkg.py` | With a type error and a lint error inside, for the runner, `lint_check.sh`, `type_check.sh` and `security_scan.sh`, with `--staged`, `--diff` and as an explicit path: left out and named, and nothing inside is read; alone, `NOT CHECKED`. Beside a file with a lint error: that error is still reported. |
| Broken link | With `--diff` (new, so that the classifier says `undecidable`), and as an explicit path that git knows, also in a shallow clone: left out as a broken link, not as deleted; alone, `NOT CHECKED`. A link to itself: the same. A path that git never knew: exit 3. `secret_scan.sh` still reads the text. |
| Which `--diff` arguments | `X^!` and `X^@` of a merge, `X^!` of a first commit and in a clone of depth 1: exit 3 for the runner and the shell gates. `HEAD`, `:/text`, `X^-`, `A..B` and `A...B` still work. A bad ref keeps its message. `--diff --output=x`: exit 2, and no file `x`. |
| Hash format | A repository with sha256 object ids. |
| Something fails | The second listing, `git diff --raw`, `git ls-files`, `mktemp`, or either new helper (crash, unknown status): exit 3. |

### S4

| Bug class | Cases |
|---|---|
| Comment excuses a key | Known-format key with the comment on its line or the line before, working copy and staged: fails. The same with `nextline` on line 2 or later and a NUL in its line end, and with a NUL inside the comment in a file that isn't valid UTF-8. A random string with the comment: passes. |
| Exceptions: match | Matching id and path, in a file that the normal pass skips or with the comment on the line: passes, and the finding is printed; also in a file with NULs or `é`, for a path with spaces, for a path that isn't UTF-8, as `./a` and with `--all`, and in a sha256 repository. No list, or no commit yet: no exceptions. |
| Exceptions: no match | One changed byte, another path, or a password in the normal pass: fails. The normal pass finds the key too and there is no comment: fails, and the message names both the list and the comment; with the comment, it passes. Working copy listed, different staged copy: fails. Entry only on disk, or in a subfolder: no effect. Entry staged: counts for `--staged` only. Without detect-secrets: fails. |
| Exceptions: bad list | Two spaces after the id (the path then begins with a space): no match. An id with capital letters, too short, or of the other format; a NUL or a carriage return at the end of a line, also in a comment; a line with only spaces: exit 1. The list is a link, a folder or a submodule, in the index and in `HEAD`: exit 1. Merge conflict in the list, in the index: exit 1. |

For each slice, undo each guard in a copy and check that a test fails. Do this in the first review round.

---

## 6. Rulings and earlier decisions

**No conflict with a ruling by the maintainer was found.** Four earlier decisions come close:

1. **"Don't rebuild the scan around the index"** (human-proxy, #2754, 2026-12-28). **Withdrawn** by the human-proxy on #2756 (2026-12-28, 18:05Z): "I withdraw that limit." The other half of that note is met: "It must hold for `secret_scan.sh --staged` and for `run_gates.sh --staged`."
2. **Ruling C of the #1759 design** kept the `--staged` extension filter: it "is **not** removed here". That was for that slice. Its follow-up list (D1) recommends removing the filter.
3. **High security findings always block** (2026-12-18 amendment on #2654, as quoted in PR #2756). The human decides on the S4 PR (section 2.5): with S4, one remainder needs acceptance; without it, the whole finding does. Until then it is open. Keys removed inside a range are the second one. ScottThurlow accepted that by approving PR #2773, and #2757 tracks it.
4. **The base-commit design is the next step on #2747** (human-proxy, 2026-12-27). This design doesn't replace or delay that decision. It changes what the gates read, not where their code comes from.

This is a behaviour change to gate contracts, so it counts as **structural**. The #2209 ruling sends a design review to the architect with "No `needs-human`, no reviewer request and no wait". The human still approves each code PR, because the files are protected. An edit of this document after its first merge goes in a PR of its own (ruling on #2119) and needs ScottThurlow's authorization.

---

RISK: HIGH. The design changes what a blocking security gate reads.
CONFIDENCE: HIGH for the git and detect-secrets behaviour, which was tested. MEDIUM for consumer projects: the false-finding count comes from one machine.
BLAST RADIUS: three gates, the runner, the shared file-list library, and every project that installs HOS.

## Human Review Required

- **Allowlist comments (section 2.5): decide on the S4 code PR, not here.** Approving that PR accepts S4 and its remaining risk. `keep allowlist comments` there drops it, as an exception to the amendment on #2654. Merging this design decides nothing.
- **This revision needs ScottThurlow's authorization,** because it edits an approved design. S3 and S4 are then built from it as it stands.
- **`--staged` will refuse more links (section 2.4).** Only a link that leads straight to an unchanged tracked file is accepted. The human-proxy accepted this on 2026-12-28 for links that are absolute, leave the repository or enter a submodule. Links to folders and broken links are new here. The way out is `--diff HEAD`.
- **`--diff` and `--step` will fail if a tracked folder can't be searched (section 2.4),** even if the change doesn't touch it.
- **What this revision loosens** is listed in section 7, round 7.
- **Folder arguments and heredoc text can now fail a run that used to pass.** Both fail with a message that says what to do.
- **A gate that no longer checks keys online reports revoked keys too.** This repo showed no new findings.

---

## 7. Architect review

**Verdict: APPROVED**, 2026-12-28, for revision 1, including the corrections below. Round 2 is at the end. No human decision is needed beyond the normal approval of protected files at merge.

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

### Round 2, 2026-12-28

**Verdict: APPROVED**, with the changes of this round in the text above. Code review, security and reliability had found 12 gaps, and the risk assessor asked one question. I reproduced the claims about git, NUL bytes, known-benign rules, folders and time limits in a scratch folder. This is still redesign 1 of 2.

| # | Ruling |
|---|---|
| 1 | Accepted. Every object that git names is read. `git rev-parse` decides only whether to read the working copy too |
| 2 | Accepted: second copy for inputs with a NUL. Other control bytes now become spaces too. One UTF-16 case stays open, low |
| 3 | Accepted: rules run per copy, then duplicates are removed |
| 4 | Accepted: no path patterns, and one helper for all git calls |
| 5, 6, 7, 9 | Accepted |
| 8 | The time limit grows with the size. Row 7 is corrected |
| 10 | Accepted, but the grammar test stays as it is: the selector must satisfy it |
| 11 | Accepted, with one shared function for both shell gates |
| 12 | A path that is staged but missing on disk is scanned |
| 13 | An ordinary folder is refused, as in S2. Empty folders, links to folders and submodules give `NOT CHECKED`: they are normal in a changeset, and git tracks none of our files under them |

### Round 3, 2026-12-28

**Verdict: APPROVED**, for revision 3, with one decision for the human (point 10). The outside review (agy, Codex) raised ten points. I tested or checked each one. This is still redesign 1 of 2.

| # | Ruling |
|---|---|
| 1 | Accepted as a second guard. Not reachable today: the gates refuse these selectors from a subfolder. Our claim that relative paths had no effect was tested only from the top; corrected |
| 2 | Half right. The marker doesn't match the fallback's patterns, so there was no false failure. `Ns` did need a rule |
| 3, 6, 8 | Accepted. For 6, today's runner already behaves this way; now it is written down |
| 4 | Accepted for safety. The stated reason is wrong: detect-secrets matches the comment only in lower case |
| 5 | Accepted. No effect today, because no rule applies to the plain-text pass |
| 7 | Accepted: only a submodule in the index counts |
| 9 | Stays open, low, with the reason in row 19 |
| 10 | S4 recommended. The human decides on the S4 PR (section 2.5) |

### Round 4, 2026-12-28

**Verdict: APPROVED**, for revision 4. All four points on S4 are accepted: the human decides on the protected S4 PR, not by merging this design.
The exceptions list is read from git, and entries match the recorded id of the original bytes. Staging an entry is enough to try it locally.

### Round 5, 2026-12-28

**Verdict: APPROVED**, for revision 5. It was meant to be the last round for this document (see round 6). The two outside reviews of revision 4 raised points of these kinds:

| Point | Ruling |
|---|---|
| NUL inside `pragma:` | Accepted, as general rule 4 |
| Keys removed inside a range | Not a breach of rule 1. Stated, open, follow-up on #2747. The human decides on the S2 PR |
| Exceptions list | Simplified: the collector matches, the report reads a flag |
| S2 against S3, folders, missing objects, equal copies | Accepted and clarified |
| Staged links to scripts | Accepted: the target must match its index entry. Its exception for broken links and folders was wrong; replaced in round 6 |
| A PR's own exception passes CI | Open, low. Belongs to the base-commit work |

### Round 6, 2026-12-28

**Verdict: APPROVED**, for revision 6. The send-back on PR #2758 allowed this one round, for four corrections. It corrects the current design, so this is still redesign 1 of 2.

| Point | Ruling |
|---|---|
| Staged links (high) | Accepted. "Broken" and "folder" were decided from disk, so a deleted target hid a link that works in the commit. The index and the disk must now agree, and "different" is the default. Tested in scratch repositories against a clean checkout of the index, with named and random cases: no link was let through that reads differently there |
| Duplicate findings | Accepted: the source is part of the key. A link's text in git now has its own source name, or its two copies would still merge |
| Exceptions file | Accepted: only a regular file is read. A folder shows up through the entries below it |
| Status line | Corrected: two decisions for the human |

### Round 7, 2026-12-31

**Verdict: APPROVED**, for revision 7. It corrects the current design, so this is still redesign 1 of 2. It brings the document in line with S1 and S2 as merged, and settles what S3 and S4 left open. I checked the text against the code at `85ef6d5a45` and tried the new cases in scratch repositories.

| Point | Ruling |
|---|---|
| Four changes made in S1 | Recorded: links must end at a tracked file, and a `#` line after a backslash is code (2.1); no EXIT trap, and NULs removed, in `portability_check` (2.2) |
| 26 rulings for S2 | Recorded in 2.3, 2.4 and 3. The full list is in `prompts/scripts/oversight/gates/secret_scan_input.v2747.md` |
| A file where a folder should be (agy: high) | Accepted, as decided on 2026-12-28: every part before the last must be a folder, in the index and on disk |
| Links to folders, and broken links, with `--staged` | Refused. One rule without exceptions is shorter and safer than two exceptions |
| Line endings | The comparison is with the staged bytes, so a file with `eol=crlf` that wasn't converted yet is accepted. The sentence in revision 6 was wrong; listed as looser below |
| A folder without search permission | Exit 3 with `--diff`, `--step`, `--staged` and explicit paths. With `--diff HEAD` git calls its files deleted, and the merged secret scan misses them too. Method replaced in round 8 |
| A broken link with the other selectors | Still left out, but named for what it is |
| `X^!` and `X^@` in the shared list | Fixed in S3, not in a PR for #2772 |
| Exceptions list | Exact format; what an entry doesn't excuse; one flag for all copies of an input |
| Stamps typed with `./` | The plain-text pass is enough |

**What is looser than before.** Everything else in this revision, rounds 7 to 9, is equal or stricter.

| Change | Against | Reason |
|---|---|---|
| Copy `N` turns a run of NULs into a space instead of deleting it. A key with two or more NULs in a row inside it is no longer found | Revision 6 | It finds UTF-16 keys between U+0000 characters. `main` before S2 found neither. Merged in S2 |
| An unexpected exit of a shell gate can leave the `--all` list, which holds only names | Revision 6 | An EXIT trap can turn an internal error into a pass on bash 3.2. Merged in S1 |
| `{mapfile,-t,a}` and `${x/axb/mapfile}` are no longer reported | `main` before S1 | The word pattern of 2.1. Merged in S1, listed in #2770 |
| A stamp typed with a leading `./` gets no normal pass | `main` before S2 | See 2.3. Merged in S2 |
| Without detect-secrets, the files of a changed submodule aren't searched | `main` before S2 | They belong to another repository, and the gate names the submodule. Merged in S2, #2772 point 22 |
| A file with converted line endings isn't always refused: with `eol=crlf`, one that still has plain line feeds is accepted | The text of revision 6, not its rule | The gates read exactly the staged bytes (2.4). S3 |
| A failure of `secret_scan` doesn't fail the run if the runner sees that gate as suspended | Revision 6 | `main` was the same. Only a human can suspend a gate. Merged in S2 |
| The lint and type gates no longer check the files of a submodule named like `pkg.py`, and `security_scan` no longer fails on one | `main` | The files belong to another repository, and their revision may not be the one in the change. The path is named. S3 |

### Round 8, 2026-12-31

**Verdict: APPROVED**, with the changes of this round in the text above. Code review, security, reliability and agy raised points on revision 7; Codex approved. Still redesign 1 of 2.

| Point | Ruling |
|---|---|
| `unreachable` missed new files and renames (three reviewers: medium to high) | Accepted, reproduced. The helper no longer depends on what `git diff` lists: it looks up every path in the index. The other lists were checked too. `staged-differs` has no such gap, because `git diff --cached` never looks at the disk and runs with `--no-renames`. Explicit paths are all handed over. The deletion count is only a message and stays as it is |
| A link loop above a file (agy: high) | Accepted. Only "no such file" and "not a folder" mean that a path isn't there. The collector already works this way |
| Looser points that were missing; broken-link message; "every selector"; first commit; conflict in `HEAD` | Accepted |
| An empty file added with `git add -N` as a link's target | Rejected. The link is accepted only if the file is empty on disk too, so no text goes unchecked |
| A test for a converted file | Accepted |
| `python3 -I`; the limit of `--all` | Accepted. The limit is stated in section 3, not fixed: it needs changes in four more gates |
| Temporary file and status, messages and ways out, the collector's time limit | Accepted |
| Absolute path outside the current folder (agy: medium) | Stated as a known limit with #2770. Not listed as looser: revision 6 and `main` checked every link to a readable file |
| Leading `-` (agy: medium) | No change of order: the parser refuses it before any git call. Stated, with a test |
| A folder with an entry of its own; submodules; broken links and the selector; `nextline` | Accepted |
| Ranges with `hos_changeset_selector` (agy: low) | Kept as a refusal, now stated and tested |

### Round 9, 2026-12-31

**Verdict: APPROVED**, with small corrections in the text above. All three reviewers approve, and no high is left. Still redesign 1 of 2.

| Point | Ruling |
|---|---|
| Submodules and their parent folders | Accepted: one rule, part by part |
| Tools that read a submodule named `pkg.py` (Codex: medium) | Accepted, reproduced. The shared list leaves submodules out and names them |
| Exceptions list: NUL and carriage return in comments, paths that aren't UTF-8 | Accepted |
| "Lookup answers" test | Accepted: the folder holds no tracked files |
| A file that changes after the comparison; a PR's own exception (Codex: medium) | No change. Stated in gap 19 and in 2.5 |
