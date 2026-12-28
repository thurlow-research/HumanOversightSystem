# Prompt Artifact — gates that pass on input they never read (#2747, smaller gaps)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/gates/bash_check.sh`, `scripts/oversight/gates/bash_check_scan.py`, `scripts/oversight/gates/portability_check.sh`, `scripts/oversight/gates/secret_scan.sh`, `scripts/oversight/lib/changeset.sh`, `scripts/oversight/run_gates.sh`, `scripts/oversight/secret_scan_logic.py`, `tests/oversight/test_gates_unread_input.py`, `docs/OVERSIGHT-RUNBOOK.md` |
| **Description** | Three gates printed GATE PASS on lines, files or link text they had skipped, dropped or could not read. They now check that input, fail, or say NOT CHECKED. |
| **Date** | 2026-12-28 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected gate files) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2747, "smaller gaps": three gate scripts print GATE PASS on input they never read. Branch
worker-2747-gates-unread-input-261228115001-2356901 is checked out, cut from origin/main 119397a3c.
Do not switch branches, stash or commit. Do not touch .claude/agents/**, prompts/** or .github/**.
Tier HIGH: protected gate files. Out of scope: running gates from the base commit (the design comes
later), the workflows, run_validators.sh, protected_surfaces.txt.

RULE: in a gate, input that was not read is a failure or is reported as NOT CHECKED, never a pass.
Make the smallest change that does this. bash 3.2 safe. All cases below were reproduced with
.claudetmp/2747b/repro.sh <repo-root>; run it before and after.

CODE
1. scripts/oversight/gates/bash_check.sh, the inline scanner:
   - Delete the multi-line double-quote tracking (in_dquote). One odd quote ('a 5" pipe' in a comment,
     or tr -d '"') makes it skip every line up to the next odd quote. Check those lines instead.
   - To avoid flagging prose: a mapfile/readarray hit needs the word to end as a shell word (followed by
     whitespace, end of line or one of ; ) & | < >), and ${x^^} / ${x,,} must not follow a backslash.
     Line 195 of scripts/framework/validate_scripts.sh is the one place in this repo that needs it.
   - A heredoc must not start from: <<< here-strings, a << inside (( )), or a << in a comment.
     Accept <<\EOF as well.
   - Fail safe on a false start: if the marker never closes, or the skipped text holds another heredoc
     start with the same marker, check the lines that were skipped. .claudetmp/2747b/proto.py shows the
     idea (its amb list is only for debugging).
   - Replace "except Exception: pass": a file that cannot be read is its own finding that names the file.
     A directory named x.sh stays skipped, as today.
   - Correct the comments that describe the old behaviour. The findings over git ls-files '*.sh' must
     stay the same as today's (sync_apps_env.sh and gen_scripts_index.sh only).
2. scripts/oversight/gates/portability_check.sh: a file that cannot be read fails the gate and is named.
   Directories stay skipped.
3. scripts/oversight/lib/changeset.sh, _hcs_apply_rex: record candidates that are links with no target
   (-L and not -e) in a new array HOS_CHANGESET_BROKEN_LINKS. Reset it with the other globals and document
   it there. Change nothing else: such a path is still classified and dropped as today, so other gates see
   no difference.
4. scripts/oversight/gates/secret_scan.sh:
   a. Link text. git stores a link's target as its content, and nothing scans it. Collect every link: from
      HOS_CHANGESET_FILES (-L), from HOS_CHANGESET_BROKEN_LINKS, and for all/unscoped from find -type l
      with the excludes the file listing uses, plus node_modules. The --staged suffix filter does not apply
      to links. Write the targets (readlink, newlines turned into spaces), one per line, to a file in a
      mktemp -d folder, and scan it with the same tool, timeout and retry. Run detect-secrets with that
      folder as its cwd: it silently drops a path outside its cwd. On a finding, say which link it is by
      path. Never print the target. A changeset with only broken links has STATUS=empty, so do this
      before that case returns; it must not end in a pass without the scan.
   b. Directories. When any argument is a directory, detect-secrets keeps only names that plain
      `git ls-files` prints unquoted, so a non-ASCII file beside a directory is dropped. Scan the files and
      the directories in separate calls, and give the calls git core.quotePath=false through
      GIT_CONFIG_COUNT/KEY/VALUE, added after any entries already in the environment. The current
      left-out rule for links and empty directories stays. This also covers a non-empty submodule folder.
   c. A list that is only stamp files prints NOT CHECKED and then GATE PASS. It must stop at NOT CHECKED
      with exit 0, in the fallback branch too.
   d. A regular file that cannot be read fails the gate and is named.
   e. Fallback grep: exit 2 or higher from grep fails the gate instead of being hidden. Put -- before
      the paths. It scans the link text too.
   Keep one function for "run detect-secrets on this list and filter the result", used by all calls. If any
   call finds something or cannot be read, the gate fails, and the last lines must still tell "found" from
   "could not be read" as they do now. Keep HOS_DETECT_SECRETS_BIN and the exit 2 usage message.
5. docs/SHELL-PORTABILITY.md: only if a sentence there is now wrong.

TESTS: new file tests/oversight/test_gates_unread_input.py, driving the real gates in scratch git repos.
Reuse the helpers of tests/oversight/test_scan_gates_empty_args.py by import if that is clean. One test
for each behaviour above, each failing when the line it covers is reverted. Include:
- a link to a file, to a directory, broken, broken as the only change, and by --diff, --staged and --all;
  a clean link still passes; the secret never appears in the output.
- a non-ASCII secret file beside an ordinary directory; a non-ASCII secret file inside a directory; a
  folder that git records as a submodule and that is not empty.
- heredoc bodies with mapfile are still not flagged; code after the real end marker is.
- unreadable files: skip as root, like the existing tests.
- the fallback branch needs detect-secrets missing. Find a cheap way without touching the real venv.
- other gates given a broken link behave as before.
Update existing tests only where they pin the old text, and do not weaken them. Build fake secrets at run
time. Do reversion checks in a copy from mktemp -d and remove it after.

RUN (independent files in parallel, at most 4 at once, each with its own TMPDIR and HOS_TMP_DIR):
the new file, test_scan_gates_empty_args.py, test_gate_arg_grammar.py, test_gate_diff_parity.py,
test_oversight_gates_workflow.py, test_secret_scan_validator_artifact.py (all in tests/oversight), with
scripts/oversight/.venv/bin/python -m pytest -q -p no:cacheprovider. Then shellcheck on the changed
scripts, and black, isort, flake8 and mypy on the changed Python as the gates run them.

REPORT in .claudetmp/2747b/coder-report.md and in your reply: files changed, tests and what each covers,
reversion results, before and after of repro.sh, anything skipped, any deviation, and the AGENTS.md
self-flag (RISK/CONFIDENCE/BLAST RADIUS). Finish everything before you reply.
```

## Prompt, round 2

The worker had reproduced one more case of the same kind and sent the same `coder` this addition:

```
Round 2, one addition to your uncommitted work. Same rules as .claudetmp/2747b/coder-brief.md.

PROBLEM (reproduced): detect-secrets silently skips a whole file that is not valid UTF-8. A secret in a.py
plus one Latin-1 byte in a comment gives GATE PASS.

FIX in scripts/oversight/gates/secret_scan.sh, detect-secrets branch only, for the plain files:
- Find the plain files that do not decode as UTF-8 with ONE python3 -I call for the whole list (names in and
  out NUL-delimited; a decoder that streams, not a full read of a large file). If that call fails, the gate
  fails as "could not be read".
- Not UTF-8 and no NUL byte: copy it into the folder the link scan uses, with every non-ASCII byte turned
  into a space (same tr as the links, but keep \n and \r), under a name with a number and the original
  suffix, and scan it in the same call as the link text. Report a finding under the original path and line.
- Not UTF-8 and it holds a NUL byte (binary): print that it is not text and was not scanned. This does not
  fail the gate. If nothing else was scanned, the result is NOT CHECKED, not GATE PASS.
- Files inside a directory argument are not covered. Say so in one comment line.
Rename the link folder variables if they no longer fit. Keep it small.

TESTS in tests/oversight/test_gates_unread_input.py: the Latin-1 file with a secret fails and names the
original path and line, without printing the secret; a clean Latin-1 file passes; a binary file is reported
and does not hide a secret beside it; a binary file alone is NOT CHECKED; reversion check for each.
Also add the two reversion checks you skipped: -- before the grep paths, and the directory exception in
portability_check.sh. Run the same six test files, black, isort, flake8 and mypy. Append to
.claudetmp/2747b/coder-report.md and write the word done to .claudetmp/2747b/r2.done as the last step.
```

## Prompt, round 3

After the first review round, the worker sent the same `coder` these fixes:

```
Round 3. Your work is committed at bb37df776 on the current branch. Same rules as coder-brief.md (commit
nothing; do not touch prompts/**, .claude/agents/**, .github/**). Reviewer entries with reproductions:
.claudetmp/signoffs/step2747-gates-{code-review,security,reliability,test-unit}.md. Fix what is listed here
and nothing else. Prefer removing code.

1. bash_check.sh: on bash 3.2 the $(python3 - <<'PYSCAN') block no longer closes, because the regex leaves a
   quote unpaired. Move the scanner to scripts/oversight/gates/bash_check_scan.py (that folder is protected;
   check that run_gates.sh does not pick it up as a gate) and start it with python3 -I. Do the same for
   nothing else. While moving it:
   a. Blank complete quoted strings on a line before looking for a comment or a heredoc start, but keep the
      quotes of a marker (<<'EOF'). Then `echo "a <<done"` starts nothing, `grep -c " #" <<EOF` does, and
      x="$(cat <<EOF still does.
   b. A marker starts with a letter or _ and may hold letters, digits, _ . and -.
   c. mapfile/readarray may also be followed by a backquote or a quote character.
   d. ${x^^} is literal only after an ODD number of backslashes.
2. run_gates.sh does not forward broken links, so secret_scan never sees them locally. In _hcs_apply_rex a
   broken link is on disk: record it, count it as dropped with its own short message, and do NOT send it to
   the missing-path classifier. Then run_gates.sh forwards HOS_CHANGESET_FILES plus
   HOS_CHANGESET_BROKEN_LINKS, also when the links are the only change. Other gates must still end as they do
   today for such a path (dropped, or NOT CHECKED when nothing is left).
3. secret_scan.sh:
   a. Links hide each other: detect-secrets reads link-targets.txt as one document (INI parsing, and
      "pragma: allowlist nextline secret"). Start every line with "link ". Test both shapes from security F1.
   b. A link is only ever scanned as link text. Take links out of the file list altogether, so the gate no
      longer reads what they point to. This should shrink the "left out" code.
   c. Remove the GIT_CONFIG / quotePath part: one non-UTF-8 name in the repo makes it fail. Keep the separate
      call for directories, and print one line saying that untracked, unreadable and non-ASCII names inside a
      directory may not be scanned. A directory argument that cannot itself be read fails the gate.
   d. Remove the "binary" class, which lets a PR dodge the scan by adding a NUL byte. Copy every non-UTF-8 file
      with NUL bytes DELETED and bytes above 127 turned into spaces; UTF-16 text then becomes readable. Keep
      the original suffix, so detect-secrets still skips images. First measure false findings: run the gate on
      at least 60 real binaries from this machine (pdf, gz, woff/ttf, so, sqlite, pyc, zip, copied into a
      scratch repo). If common types give false findings, keep the binary class and tell me the numbers.
   e. The copy's suffix keeps only letters, digits and _. Control characters in any printed name become "?".
   f. Fallback grep: add -a, so a NUL byte does not hide a match.
   g. Delete the dead ERRORS=0 / SCAN_STATUS=0 initialisers. HOS_DETECT_SECRETS_BIN may be a relative path:
      make it absolute before the cd.
4. All three gates, --all: the exit status of find is lost, so an unreadable folder still ends in GATE PASS.
   List into a mktemp file, fail the gate when find fails, remove the file.
5. Tests: apply .claudetmp/2747b/unit-test-kill.patch where it still fits the code, and add a test for each
   item above. The shell suite is slow: keep the new file under 35 s serial by sharing scratch repos or
   combining cases where one run can check several things.

RUN: the same six files plus the run_gates tests, in parallel; black, isort, flake8, mypy; reversion checks for
the round 3 lines only, at most 4 at once, a few minutes in total. Append to coder-report.md, then write
.claudetmp/2747b/r3.done as the last step.
```

## Prompt, round 4

```
Round 4, small. Your work is committed at 76e0e2829. Commit nothing; same rules as before.
1. bash_check.sh, portability_check.sh, secret_scan.sh, the --all listing: find still enters folders that
   -not -path leaves out, and its errors are now fatal, so an unreadable folder inside node_modules, .git or
   .venv fails the gate. Use -prune for the same folders each gate leaves out today. The set of listed files
   must not change: compare the lists before and after in this clone.
2. secret_scan.sh: a failing ls is read as "empty directory" and the folder is left out with GATE PASS. Leave
   a folder out only when ls succeeds and prints nothing.
3. bash_check_scan.py: y="$(cat <<"EOF" is missed as a heredoc start, so its body is checked. Fix it only if
   it is a one-line change to the pattern; else leave it.
4. Apply .claudetmp/2747b/unit-test-kill-r2.patch if it exists.
One test per item, each failing on revert. Run the test files you touch and the run_gates tests, black, isort,
flake8, mypy. Append a few lines to coder-report.md, then write .claudetmp/2747b/r4.done as the last step.
```

## Prompt, round 5

```
Round 5, small, from the outside vendors' review. Your work is committed at 24dc277ea. Commit nothing; same
rules as before. Findings: .claudetmp/second-review/step2747-gates-20261228T134216.md.
1. secret_scan.sh, link text (Codex high, reproduced): "pragma: allowlist secret" inside a target hides the
   secret. Reproduced with the target "a: b: <key> # pragma: allowlist secret", and with the two links
   "<key> # pragma: allowlist secret" and "[". Scan the link file in its own _scan_list call with
   --disable-filter detect_secrets.filters.allowlist.is_line_allowlisted. The copies of non-UTF-8 files keep
   the filter, as ordinary files do. Correct the comment about the "link " prefix: it stops INI parsing.
2. All three gates, --all (agy high, reproduced): a file name with a newline is split into names that do not
   exist, and the gate passes. Use -print0 and read -d ''. In secret_scan.sh, a listed path that is neither a
   file nor a directory counts as UNREAD.
3. bash_check_scan.py: take out the four lookbehinds from round 4 and their test. Three reviewers and agy
   showed that they can hide code; the false finding they removed is the smaller problem.
4. secret_scan.sh, fallback grep (Codex medium): it prints the whole matching line, so the secret lands in the
   log. Print only the file name and the pattern (grep -l). Update tests that pin the old text.
5. secret_scan.sh: readlink -- "$l".
6. test_gates_unread_input.py near line 805: the "dependency_audit: NOT CHECKED" assertion sits outside its
   loop, so the first run is never checked. Fix it.
Do not change run_gates.sh: names that begin with "-" are already refused with exit 3.
Tests for 1, 2 and 4, each failing on revert. Run the test files you touch and the run_gates tests, black,
isort, flake8, mypy. Append a few lines to coder-report.md, then write .claudetmp/2747b/r5.done last.
```

## Prompt, round 6

```
Round 6, small and last. Your work is committed at 49ffdb6b6. Commit nothing; same rules as before. Sources:
.claudetmp/second-review/step2747-gates-20261228T135258.md and F8/F9 in step2747-gates-security.md.
1. secret_scan.sh, link text: one link can still mask another. Write ONE stand-in file per link, not one line
   per link, and add two flags to that call: --no-verify, and
   --disable-filter detect_secrets.filters.heuristic.is_indirect_reference (keep the allowlist one). Keep the
   "link " prefix. Name the stand-ins so that a finding maps back to its link, and simplify the mapping if you
   can. Tests: the two F8 pairs, the AWS shape of F9 with the check stubbed or by asserting --no-verify in the
   arguments (no test may reach the network), and ordinary targets that still pass.
2. bash_check_scan.py: a comment also starts after ; & | ( ) < or >, as in `true;# <<EOF`. A shift inside nested
   parentheses, x=$(( (1 + (2 + 3)) << SHIFT )), is not a heredoc: from the first "((" on, count the brackets
   still open and treat two or more as arithmetic.
3. bash_check.sh: when the scanner exits non-zero, print GATE FAIL with the reason and exit 1.
4. bash_check.sh, bash_check_scan.py and portability_check.sh: control characters in a printed file name become
   "?", as in secret_scan.sh. A name with a newline must not start a new line in the log.
5. Apply .claudetmp/2747b/unit-test-kill-r4.patch, adjusted where needed.
Tests for 1 to 4, each failing on revert. Run the test files you touch and the run_gates tests, black, isort,
flake8, mypy. Append a few lines to coder-report.md, then write .claudetmp/2747b/r6.done last.
```

## Prompt, round 7

The overseer bounced PR #2754 on two high findings. The worker sent `coder` this brief:

```
Round 7: fix the two high findings from the overseer's bounce of PR #2754, and nothing else. Branch
worker-2747-gates-unread-input-r2-261228152002-2288229 is checked out at 1524a9f50 (your round 6 work). Do not
switch branches, stash or commit. Do not touch prompts/**, .claude/agents/** or .github/**. Tier HIGH: protected
gate files. bash 3.2 safe.

1. scripts/oversight/gates/bash_check_scan.py, QUOTED. In `read x <<<"a <<EOF"` the "keep" branch takes the last
   two < of the here-string for a heredoc operator, so the string is not blanked and later lines are skipped.
   Guard it: (?P<keep>(?<!<)<<(?!<)-?\s*(?:'[^']*'|"[^"]*")|\\.)
   Tests, added to the existing parametrised lists: the double-quoted and the single-quoted here-string, each
   followed by a mapfile line and a line with only EOF, are reported; a heredoc with a quoted marker (both quote
   kinds) still has its body skipped.

2. scripts/oversight/lib/changeset.sh, the staged branch of hos_changeset_parse. --staged takes its paths from the
   index, but every gate reads the working copy, so a file that was staged with a key and then cleaned passes. When
   a staged path's working copy differs from its staged version, end with _hcs_fatal and exit code 3. Name every
   such path (control characters shown as "?") and say to stage or stash the change. Doing it here covers
   secret_scan.sh --staged and run_gates.sh --staged in one place, and the other gates too.
   - Compare only the candidate paths (the ACMRT list), before the existence filter drops any of them:
       git --literal-pathspecs diff --name-only -z --no-renames --ignore-submodules=dirty -- <candidates>
     Keep every flag. Without --no-renames, a staged file deleted from the working copy can be listed under
     another file's name. .claudetmp/2747b/probe-staged.sh shows the cases.
   - Skip the call when there are no candidates: with no path it compares the whole tree.
   - If git fails, that is also an exit 3. A list that could not be read is never "no differences". Do not lose
     git's exit status, and do not read NUL-delimited output through $( ).
   - --diff and --step do not change. An unstaged change in a file that is not staged does not matter.
   Update the --staged line and the exit code lines in hos_changeset_usage, the header of run_gates.sh, and any
   comment that is now wrong. docs/OVERSIGHT-RUNBOOK.md near line 343 mentions secret_scan.sh --staged: add one
   short sentence there on the new failure.
   Tests, through the real gates in scratch repos, for BOTH secret_scan.sh --staged and run_gates.sh --staged (see
   how the existing run_gates tests copy it): a link and an ordinary file, each staged with a key and then
   cleaned, fail and are named, and the key is not printed; a staged file deleted from the working copy fails; the
   same with an unrelated `git add -N` copy of its content, which is the --no-renames case; a staged file with no
   later change passes, also when another tracked file has an unstaged change; a staged deletion alone still ends
   as it does today; a git failure in the comparison fails. Share repos to keep it quick.

LEAVE ALONE, they are recorded on #2747: heredoc text inside a quote that spans lines, `mapfile\` before a line
break, directory arguments, `$( ((a=1)) )` with a shift, files_forwarded, temporary names in suppressed findings.

RUN in the foreground: tests/oversight/test_gates_unread_input.py, test_scan_gates_empty_args.py,
test_gate_arg_grammar.py, test_gate_diff_parity.py, test_run_gates_changeset.py and test_run_gates_artifact.py, at
most 4 at once, each with its own TMPDIR and HOS_TMP_DIR, with scripts/oversight/.venv/bin/python -m pytest -q
-p no:cacheprovider. Then shellcheck on the changed scripts; black, isort, flake8 and mypy on the changed Python
as the gates run them. Reversion checks in a copy from mktemp -d (remove it after): the regex guard, the whole
staged check, --no-renames, the git-failure branch. Each must make a test fail.

REPORT: append to .claudetmp/2747b/coder-report.md and reply briefly with files changed, tests, reversion results,
deviations, anything skipped, and the AGENTS.md self-flag (RISK/CONFIDENCE/BLAST RADIUS). Finish before you reply.
```

## Prompt, round 8

After the reviews of round 7:

```
Round 8, tiny. Your round 7 work is committed at 9deffe535. Commit nothing; same rules as before.
1. scripts/oversight/lib/changeset.sh, _hcs_require_staged_unchanged: add -c diff.autoRefreshIndex=true to the new
   git call. With that setting off, a staged file that was only touched is refused although nothing differs.
   One test, failing on revert, for a touched file with the setting off in the scratch repo.
2. Apply .claudetmp/2747b/unit-test-kill-r7.patch (it applies cleanly).
Change nothing else. Run tests/oversight/test_gates_unread_input.py in the foreground, then black, isort, flake8 and
mypy on it and shellcheck on changeset.sh. Append a few lines to coder-report.md. As the very last step write
.claudetmp/2747b/r8.done.
```
