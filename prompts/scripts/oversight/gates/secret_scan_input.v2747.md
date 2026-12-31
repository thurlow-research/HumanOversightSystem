# Prompt Artifact — the secret scan must read what its selector names (#2747 part 2, slice S2)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/gates/secret_scan_input.py`, `scripts/oversight/gates/secret_scan.sh`, `scripts/oversight/secret_scan_logic.py`, `scripts/oversight/lib/changeset.sh`, `scripts/oversight/run_gates.sh`, `docs/OVERSIGHT-RUNBOOK.md`, `tests/oversight/test_secret_scan_input.py`, `tests/oversight/test_scan_gates_empty_args.py`, `tests/oversight/test_run_gates_artifact.py` |
| **Description** | The secret scan copies the bytes its selector names, scans them twice, and fails on anything it could not read. |
| **Date** | 2026-12-31 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected gate files) |
| **Human review status** | Pending |

---

## Prompt

The architect first ruled on seven open points (see "Architect rulings" at the end). Then the worker (top-level
session) dispatched the `coder` (files 1 to 7) and `unit-test` (files 8 to 10) subagents with this brief. The brief calls
the design "revision 7": at that time the S1 corrections and the S2 rulings were in the document. Both were taken out
again, because design changes go in their own PR. The document is unchanged here.

```
Issue #2747 part 2, slice S2 (secret scan). Branch worker-2747-secret-scan-input-s2-261231012001-3847941 is checked
out at origin/main db6cc985dc, plus revision 7 of the design (uncommitted). Tier HIGH: protected gate files.
Do not commit, switch branches, stash, or use git checkout/restore/reset. No GitHub writes. Never call a vendor CLI
(agy, codex, claude). Do not touch .claude/agents/**, prompts/**, .github/**, or the design document.

SPEC: docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md, revision 7: section 2.3, the first half of 2.4, section 4 (S2
row), section 5 (S2 tests), and the coder obligations in section 7. Read them first; they are exact, follow them.
Build S2 only. The rule: input the gate did not read is a failure or NOT CHECKED, never a pass. Default to failure.
Smallest change that does it. Refuse input rather than hide or rewrite it. All shell must parse and run on bash 3.2.
Python must run on 3.9 (no backslash inside an f-string expression), standard library only, run with -I.

The earlier attempt is commit 32881e43f. Read it with git show and copy only what section 2.3 says to keep.

FILES (nobody edits a file outside their own list)
coder:
1. scripts/oversight/gates/secret_scan_input.py (new): the collector, step 1.
   - One helper for every git call. Bytes throughout; os.fsencode/fsdecode at the edges.
   - Open a working copy without following its last part and without blocking (O_NOFOLLOW, O_NONBLOCK), then check the
     type on the open file, so a file swapped for a pipe or a link cannot hang the gate or be followed.
   - For links: line feeds and carriage returns become spaces before the NUL step; then check both copies for pragma:.
   - Every name printed has its control characters replaced by "?".
2. scripts/oversight/gates/secret_scan.sh: collect, scan twice, report; the _RC/_finish trap block of section 2.3 on
   every way out; the fallback without detect-secrets; messages and exit codes of the table. Correct the header.
   Never print a matching line.
3. scripts/oversight/secret_scan_logic.py: filter --inputs <dir>. The stdin form stays unchanged.
4. scripts/oversight/lib/changeset.sh: hos_changeset_selector, sharing one parser with hos_changeset_parse. It tests -L
   as well as -e. List it in the header's public surface. hos_changeset_parse behaves exactly as before.
   Usage text: a range or --step checks the end state only, and --diff <ref> lists only what git reports.
5. scripts/oversight/run_gates.sh: secret_scan gets "$@"; files_forwarded null and outcome self-resolved; the last
   line for an empty list as in section 2.4. Correct the header.
6. docs/OVERSIGHT-RUNBOOK.md: the changes in behaviour users will notice, short.
7. SCRIPTS-INDEX.md: regenerate with scripts/framework/regen_all.sh.
unit-test:
8. tests/oversight/test_secret_scan_input.py (new): every row of the S2 table in section 5.
9. tests/oversight/test_scan_gates_empty_args.py: only the tests that expect a folder argument to be scanned or a link
   to a folder to be left out.
10. tests/oversight/test_run_gates_artifact.py: only the secret_scan record.

NOT IN S2, do not add: staged-differs or anything else for the other gates with --staged (S3), the allowlist change and
the exceptions file (S4), reading every commit of a range (#2757), the "secrets"/"secret_scan" suspension name mismatch.

These must pass UNCHANGED: test_gate_arg_grammar.py, test_run_gates_changeset.py, test_gate_diff_parity.py,
test_secret_scan_validator_artifact.py, test_oversight_gates_workflow.py, test_shell_gates_input.py (tests/oversight).
Tools: scripts/oversight/.venv/bin/python -m pytest -q; black and flake8 at line length 100. Build fake keys at run
time so our own scan does not flag the file. Scratch goes in mktemp -d and is removed. When probing the process
environment use env -i and fake values: this session holds real tokens. At most 4 processes at once, each with its own
TMPDIR and HOS_TMP_DIR; keep every command under about two minutes. Finish everything before you reply.
```

## Round 2 brief

After the first round of internal and outside reviews.

```
Issue #2747 slice S2, round 2. Same branch, head ecbf2a6a1 plus uncommitted work of others (design document, tests).
Shared rules: .claudetmp/2747s2/brief.txt. Edit ONLY the files named here. Smallest change; add nothing else.

1. scripts/oversight/gates/secret_scan_input.py
   a. add(): keep the text as given (architect ruling). After the link line-break step:
          given = data.replace(b"\r\0\n", b"\r\n")
          data = given.translate(_CLEAN)
      then the copies as now, and before the pragma: check:
          if data != given and <given decodes strictly as UTF-8>: copies.append(("u", given))
      Write the Nu copy to typed/ only. One comment: cleaning can turn the first letter of a password, or a YAML key,
      into spaces; this copy keeps what main finds.
   b. objects(): a submodule that was left out counts as handled, so --diff <ref> with its folder deleted does not also
      refuse it (code review, agy).
   c. --paths-from: a non-empty list that does not end in NUL is a Failed.
   d. the last except names the exception type, so a MemoryError has a message.
   e. mypy: clean, as scripts/oversight/gates/type_check.sh runs it. No type: ignore if an assert or annotation does it.
2. scripts/oversight/secret_scan_logic.py: copy names N, Ns and Nu; mypy clean. path_re: \Z in place of $.
3. scripts/oversight/gates/secret_scan.sh
   a. _run_detect_secrets sets PYTHONUTF8=1 for detect-secrets, in its subshell (architect ruling).
   b. filter and largest run with -I in place of PYTHONSAFEPATH=1, as the collector does.
   c. If nothing was collected but something was refused, scan nothing and go to the final failure block.
   d. Status 124 (or 137) from the collector or a pass: say "timed out after <N> s" and name GATE_TIMEOUT.
   e. If mktemp fails: a GATE FAIL line that names ${TMPDIR:-/tmp}.
   f. When the --all file list fails: the message says what to do (make the folder readable, move it out of the checkout,
      or pass the changed files or --diff). Never skip the folder.
4. docs/OVERSIGHT-RUNBOOK.md: one line for 3f; and --all reads files that are on disk, so a staged file deleted from disk
   is only seen by --staged.
5. Not in this slice: background-and-wait for signals, retries after a time-out, the UUID filter, the \x27 in the grep
   patterns, staged-only files with --all. They go into a follow-up issue.

CHECK, side by side: the three changed test files (tests/oversight/test_secret_scan_input.py, test_scan_gates_empty_args.py,
test_run_gates_artifact.py) and the six unchanged ones named in brief.txt; three a.yaml cases of
test_non_ascii_text_does_not_hide_a_secret repeat a YAML key, which is a mistake in the test: the unit-test agent fixes it,
not you. bash 3.2 parse of secret_scan.sh; python:3.9-slim compile of both .py files; black, flake8, mypy;
scripts/framework/regen_all.sh --check. Reply in under 200 words, with self-flags.
```

## Round 3 brief

After the second round. The coder did items 1 to 6, the unit-test agent items a to f.

```
Issue #2747 slice S2, round 3. Head f7e955df3. Shared rules: .claudetmp/2747s2/brief.txt. Rulings 22 to 26 in
.claudetmp/2747s2/rulings.md decide items 1 to 3. Smallest change; add nothing else.

CODER edits only these:
1. scripts/oversight/gates/secret_scan_input.py, collect_diff, before raw_diff, in this order (each refusal is Failed):
   - arg starts with "-":            '<arg>' is an option, not a revision
   - ids = git("rev-parse", "--revs-only", arg, "--").split(); N = ids that start with ^, P = the rest
   - P = 0 and N = 0:                keep "names no revision"
   - arg ends with "^!" and N = 0:   '<arg>' names a commit without a parent in this clone. Fetch more history, or name
                                     both ends, for example A..B
   - accept only (P=1, N=0), (P=1, N=1), (P=2, N>=1); else: '<arg>' does not name one comparison. For a merge, name one
     parent, for example X^1..X
   - also_worktree = N == 0. Keep the strict record pattern as a second guard. One comment: a combined diff leaves out
     every path that equals one parent, so an empty list would not mean "nothing changed".
2. add(): write the Nu copy to raw/ too (drop the condition). secret_scan.sh: the fallback accepts N, Ns and Nu names.
3. scripts/oversight/gates/secret_scan.sh, directly after the two default assignments: GATE_TIMEOUT and GATE_RETRIES must
   match ^[0-9]{1,6}$, else print "GATE FAIL: <name> must be a whole number with one to six digits; nothing was scanned"
   (never the value) and _finish 1; then read both in base 10. Before any other use, also in with_timeout.
4. secret_scan.sh: only status 124 means "timed out"; 137 goes to the "did not complete" messages.
5. scripts/oversight/secret_scan_logic.py: the two asserts on sys.stdout become "if isinstance(...)".
6. docs/OVERSIGHT-RUNBOOK.md: the --all line becomes: --all does not see a staged file that was deleted from disk; use
   --staged. Add one line: --diff refuses a merge given as X^!; name one parent, X^1..X.

UNIT-TEST edits only tests/oversight/test_secret_scan_input.py:
a. for 1: HEAD^! on a clean merge (each side changes its own file, the key comes in with the merged side), on a first
   commit and in a depth-1 clone; HEAD^@ of a merge; --branches=x given to the collector: fail, no NOT CHECKED. HEAD^-2 and
   a criss-cross A...B: the key is found.
b. for 2: an .svg with a non-ASCII URL password; the fallback with a non-ASCII file.
c. for 3: 5m, an injection value (check that its command did not run) for both variables: fail, the value is not
   printed; 010 is accepted as 10.
d. for 4: a scanner killed by SIGKILL is not called a time-out.
e. summary.json with U+2028 or U+0085 before the line after head_sha, a 40-hex secret on that line: reported.
f. round 2 leftovers: in test_bad_git_output_is_a_failure stage _CLEAN * 4, not a key; in
   test_staged_path_is_read_when_disk_no_longer_shows_it also assert "cannot scan" is not in stdout; the fallback finds
   "PRIVATE_" + "KEY" alone in upper case; a link whose text is a keyword, " =", a line feed and a quoted word is found.
   Fix the wrong comment at in-call.py in _SKIPPED.
Keep the file near 100 seconds.

CHECK: coder: the nine test files of brief.txt; bash 3.2 parse and a short run of item 3 there; python:3.9-slim compile;
black, flake8, mypy; regen_all.sh --check. unit-test: the file on the coder's code; black, flake8, mypy, the gate itself.
Reply in under 150 words.
```

## Round 4 brief

After the third round. One coder did all of it.

```
Issue #2747 slice S2, round 4, the last small one. Head e0c09950e. Shared rules: .claudetmp/2747s2/brief.txt. You also edit
the test file this time. Smallest change; add nothing else.
1. scripts/oversight/gates/secret_scan.sh
   a. The number check lists its digits: ^[0123456789]{1,6}$. In a UTF-8 locale [0-9] also matches characters such as the
      superscript two; the arithmetic then fails and the gate printed GATE PASS with nothing scanned (security review).
   b. Close the class behind it: the last block passed by default. SCANNED=0 before step 2; set it to 1 only as the last
      statement of the detect-secrets branch (after the report's case) and of the fallback branch (after the loop). In the
      last block, SCANNED not 1 counts as UNREAD=1. An error that makes bash drop a whole block can then never pass.
   c. hos_changeset_selector secret_scan ${1+"$@"}, as run_gates.sh does.
2. scripts/oversight/lib/changeset.sh, _hcs_apply_selector: for c in ${1+"$@"}; do. (agy said both crash on bash 3.2 with
   set -u; they don't, tested on 3.2.57. The guarded form is the convention here.)
3. scripts/oversight/gates/secret_scan_input.py, read_index: output that does not end in NUL, or holds an empty record, is a
   Failed (agy, low), as in raw_diff.
4. tests/oversight/test_secret_scan_input.py
   a. add the superscript two (written as an escape) for both variables to the test of bad limits, with LC_ALL=en_US.UTF-8
      if that locale exists here (else C.UTF-8);
   b. 1b on its own: a copy of the gate in which the number check is removed and GATE_RETRIES is the superscript two
      (or a run_with_retry that fails with an arithmetic error): exit 1, no GATE PASS;
   c. a file in node_modules/locked, with locked unreadable (chmod 0), --all: "could not list every file", @not_root;
   d. ls-files output cut in the middle of the last path: fails.
CHECK: the nine test files of brief.txt; undo 1a, 1b and 3 once each in a scratch copy, a test must fail; bash 3.2 parse;
black, flake8, mypy; scripts/framework/regen_all.sh --check; the gate itself on the staged change. No commit.
Reply in under 120 words.
```

## Round 6: sent back by the human-proxy, one small fix

Order: https://github.com/thurlow-research/HumanOversightSystem/pull/2773 (comment of 2026-12-31T05:05:20Z, option B).

```
Issue #2747 slice S2, PR #2773. Make exactly this change and nothing else.
1. scripts/oversight/gates/secret_scan_input.py, Collector.add: also write the "u" copy when the input holds a NUL and is
   valid UTF-8: if data != given or b"\0" in given. Correct the comment above it.
2. tests/oversight/test_secret_scan_input.py: a key with a NUL directly after pragma: (and one directly before it) fails
   the gate, and the file is named once. The test must fail without the fix.
CHECK: the whole test file; black, flake8, mypy; the new test without the fix in a scratch copy. No commit.
```

## Architect rulings

These depart from revision 6 of the design, or add to it. The document gets them in a PR of its own.

The rulings below apply to S2. The design document gets them, and the four corrections made in S1, in a PR of its own.

### Collecting and scanning (design section 2.3)

1. **NUL copies.** An input with NULs gets two cleaned copies. Copy `N` deletes a single NUL and replaces a run of two or more with one space. Copy `Ns` replaces every NUL with a space.
2. **Mixed NULs stay open** (Codex: medium; ours: low). Not found: UTF-32 text, a key with two or more NULs in a row inside it, and a few mixes for keys that need a word boundary. `main` doesn't find them either.
3. **UTF-16 line ends.** Carriage return, NUL, line feed becomes carriage return, line feed. Otherwise the line numbers of the two copies differ and a finding is reported twice.
4. **EXIT trap.** This gate keeps one, unlike the shell gates, because its folder holds copies of secrets. The trap sets the exit code, which is 1 unless the gate chose another with `_finish`. No `exit` stands outside the trap block.
5. **Time limit.** Each pass gets `GATE_TIMEOUT` plus 20 s for each whole MiB, rounded down. An input under 1 MiB gets no extra time.
6. **Submodules.** Only the new mode in the diff, or the mode in the index, makes an entry a submodule. A file or link that has replaced a submodule is scanned.
7. **Path of an input.** It is relative to the top of the repository, with the parent folder resolved. Outside the repository it is the path as given, without `./`. The stamp rule, the known-benign rule and the output all use it.
8. **Stamps.** Only a regular file whose path matches `scripts/framework/validation-stamps/[^/]+\.stamp` in full counts as a stamp. The plain-text pass still scans it.
9. **Source of a link.** If a link's working copy and git copy are the same, it is scanned once and reported as `link target`.
10. **`pragma:` in a link.** The check covers every copy of the link's text, not only the first.
11. **Links in a parent folder.** Only the last part of a path is never followed. A file behind a linked parent folder is read and scanned, also outside the checkout. Codex rates this medium (CWE-59). It is accepted: the gate prints only the name, line number and kind of finding, never the content, and refusing or skipping the file would leave it unscanned.

### Changes after the first review of S2

12. **Non-ASCII text (a regression, fixed).** Cleaning turned `é` at the start of a password into spaces, and the keyword detector then ignored the value. It also broke YAML files with a non-ASCII key or a byte order mark, which hid unquoted random strings. If cleaning changed the input and the input is valid UTF-8, the normal pass now also scans a third copy, `Nu`, with the original bytes. The cleaned copies stay, so nothing found before is lost. `Nu` is also written when the input holds a NUL: removing a NUL directly after `pragma:` made an invalid allowlist comment valid and hid a key that `main` finds (found by the overseer in PR #2773, fixed there). The plain comment stays open until slice S4.
13. **UTF-8 is fixed for detect-secrets.** Both passes run with `PYTHONUTF8=1`. Under another locale, detect-secrets can skip a file that it can't decode, without saying so.
14. **Open, low:** a password that begins with a non-ASCII letter, in a file that is not valid UTF-8 (Latin-1, UTF-16, or one bad byte). `main` skips such files completely; now every other secret in them is found.
15. **Filters that drop a known key by its value (medium, follow-up; `main` is the same).** npm tokens and passwords in URLs are dropped if they contain a UUID or no ASCII letter. Passwords in URLs are also dropped if they are part of a simple sequence such as `abcdef`, or have the form `<...>` or `{...}`.
16. **`--all` and no selector (Codex: medium, follow-up; `main` is the same).** The list comes from `find`, so a staged file that is missing on disk isn't scanned. `--staged` scans it.
17. **Signals and time-outs (low, follow-up; `main` retries too).** Bash runs its trap only when the running command ends. After SIGTERM and then SIGKILL, the folder with the copies stays in `TMPDIR` until the reaper removes it. A time-out is retried, so a pass can take up to three times its limit.

### Selector and runner (design section 2.4)

18. **Broken links** count as being on disk: the selector tests `-L` as well as `-e` before it asks git.
19. **Names that begin with `-`.** The selector accepts them from git, because no name reaches a tool. `run_gates.sh` still refuses them for the whole run, with exit 3.
20. **`--empty-changeset`** still gives `NOT CHECKED` and exit 0, without the collector. Every other selector takes "nothing to scan" from the collector's total.
21. **A suspended gate.** A failure of the secret scan always fails the run, unless the runner sees the gate as suspended, as today.

### Changes after the second review of S2

22. **Which `--diff` arguments are accepted.** The collector decides from `git rev-parse --revs-only <arg> --`, before the diff. P is the number of ids without `^`, N the number with it. It accepts P=1, N=0 (compared with the working copy), P=1, N=1, and P=2 with N of 1 or more (`A...B`). Everything else is exit 2, also `X^@` of a merge and `X^!` of a merge. The `::` record check stays as a second guard.
23. **Two more refusals before the count is used.** An argument that begins with `-` is an option, not a revision. An argument that ends in `^!` with N=0 names a first commit, or a commit whose parents a shallow clone lacks: git then compares with the working copy, so the commit itself was never read and the gate said `NOT CHECKED`.
24. **`changeset.sh` (medium, follow-up).** Its own list has the same gap for the other gates. This gate doesn't use that list, and it fails the run for these arguments, so S2 leaves the library alone.
25. **`Nu` goes to both folders.** The plain-text pass scans the original UTF-8 text too, so a URL password with a non-ASCII letter is found in files that the normal pass skips. The fallback accepts `Nu` names. The report already removes duplicates.
26. **`GATE_TIMEOUT` and `GATE_RETRIES`** must be one to six digits, read as base 10. Anything else, such as `5m`, fails the gate with exit 1. Unset or empty still means the default, and `GATE_TIMEOUT=0` still means no limit. `security_scan.sh`, `dependency_audit.sh` and `with_timeout` have the same gap (follow-up).
