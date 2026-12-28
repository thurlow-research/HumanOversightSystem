# Prompt Artifact — gates that pass on input they never read (#2747, smaller gaps)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/gates/bash_check.sh`, `scripts/oversight/gates/portability_check.sh`, `scripts/oversight/gates/secret_scan.sh`, `scripts/oversight/lib/changeset.sh`, `tests/oversight/test_gates_unread_input.py` |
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
