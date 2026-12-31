# Prompt Artifact — shell gates must not pass on input they did not read (#2747 part 2, slice S1)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/gates/bash_check.sh`, `scripts/oversight/gates/bash_check_scan.py`, `scripts/oversight/gates/portability_check.sh`, `scripts/oversight/lib/changeset.sh`, `scripts/framework/validate_scripts.sh`, `docs/SHELL-PORTABILITY.md`, `tests/oversight/test_shell_gates_input.py` |
| **Description** | The two shell gates sort their arguments by kind, refuse what they cannot read, and check every line except comments. |
| **Date** | 2026-12-29 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected gate files) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2747 part 2, slice S1. Branch worker-2747-shell-gates-input-s1-261229193502-1632494 is checked
out at origin/main 12aa4093d. Do not commit, switch branches, stash, or use git checkout/restore on files.
Do not touch .claude/agents/**, prompts/**, .github/**, scripts/oversight/gates/secret_scan.sh or
run_gates.sh. Tier HIGH: these are protected gate files.

SPEC: docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md, sections 2.1, 2.2, 4 (S1 row) and 5 (S1 tests).
Read them first. Build S1 only. The rule: input a gate did not read is a failure or is reported as
NOT CHECKED, never a pass. Make the smallest change that does it. All shell must parse on bash 3.2.

The earlier attempt is branch worker-2747-gates-unread-input-r2-261228152002-2288229. Read it with
git show and copy ONLY what the design says to keep. Never merge or cherry-pick it.

CODE
1. scripts/oversight/lib/changeset.sh: add hos_changeset_path_kind <path> and list it in the header's
   public surface. Nothing else in that file changes. It prints one word and returns 0:
     file            readable regular file, or a link to one
     skip-empty-dir, skip-dir-link, skip-submodule     the three "leave out" rows
     refuse-dir      any other folder
     refuse-unreadable     everything else (pipe, socket, device, broken link, unreadable file, folder
                     that cannot be listed)
   Never open the path to find out. A folder that cannot be listed must not look empty, and neither may
   a folder whose only entry has a name made of line breaks. The submodule test is the exact git command
   in the design; compare the whole output line, and anything unexpected means refuse-dir.
2. scripts/oversight/gates/bash_check_scan.py (new), as section 2.1 describes. Use main's UPPER/LOWER
   patterns. Read bytes, delete NULs, split on b"\n" only, decode as UTF-8 with errors="replace". In every
   printed name and printed source line, replace characters that are not printable with "?" (keep tabs in
   source lines): a lone carriage return would start a new line in the CI log. A file it cannot read is a
   finding on stdout with exit 0. It has no heredoc or string logic at all.
3. scripts/oversight/gates/bash_check.sh:
   - Sort all arguments with hos_changeset_path_kind before the suffix filter and before opening anything.
     Each refusal is a finding: the gate names it, still checks the other files, and exits 1. Folder
     message: "is a directory; pass its files, or use --all".
   - Name each path left out. If every argument was left out, print the NOT CHECKED line and exit 0 with
     no GATE PASS. If something was refused, the gate must exit 1 even when no .sh file remains.
   - The GATE PASS line counts only files that were read. Drop the silent "[[ -f ]] || continue".
   - Use the scanner file; a non-zero exit fails the gate. Use a NUL-separated find list in a temp file
     and fail if find fails. Remove temp files with the trap block that secret_scan.sh uses.
   - Print the design's new line after the findings. Update the header, including what the check does
     not find.
4. scripts/oversight/gates/portability_check.sh: r2's version plus the same sorting, the same left-out and
   refused behaviour, and the same trap block. r2's "except IsADirectoryError: pass" must not come back.
5. scripts/framework/validate_scripts.sh line 195: reword so it holds none of the patterns but still names
   the banned idioms in words. Prompt text only.
6. docs/SHELL-PORTABILITY.md: say that heredoc text and strings are checked too and what to do about a hit
   that is only text; list what the check does not find (from the design).
7. SCRIPTS-INDEX.md: regenerate with scripts/framework/gen_scripts_index.sh.

NOT IN S1, do not add: the --staged comparison, link-text scanning, anything for secret_scan. The
changeset library still drops a broken link given as an argument before these gates see it; leave that.

CHECK before you report: parse all four shell files with "docker run --rm -i bash:3.2 bash -n < file";
run the scanner on every tracked .sh file (only scripts/framework/gen_scripts_index.sh and
sync_apps_env.sh may be reported); run tests/oversight/test_gate_arg_grammar.py,
test_run_gates_changeset.py, test_gate_diff_parity.py, test_scan_gates_empty_args.py and
test_oversight_gates_workflow.py unchanged with scripts/oversight/.venv/bin/python -m pytest, plus black
and flake8 on the new .py file. Do not write tests; the unit-test agent does that.
Report: files changed, any place where the design was unclear and what you chose, and your self-flags
(RISK / CONFIDENCE / BLAST RADIUS).
```

## Tests and recovery

- `tests/oversight/test_shell_gates_input.py` was written by the `unit-test` subagent from section 5 (S1 table) of the design. Its brief was not kept: the machine restarted on 2026-12-29 before that cycle finished.
- On 2026-12-30 a new worker cycle adopted the branch, merged `main`, added the saved test file unchanged and ran the full review chain from the start. No review from the earlier cycle was reused.

## Round 2 brief

After the architect's ruling on the risk brief and the first code review, the worker sent the `coder` subagent this brief:

```
Issue #2747 part 2, slice S1, round 2. The branch worker-2747-shell-gates-input-s1-261230033501-2144605 is checked out
at ebf392158. Do not commit, switch branches, stash, or use git checkout/restore/reset. Edit ONLY the files named here.
Never call a vendor CLI (agy, codex, claude). Smallest change; add nothing else. Shell must parse and run on bash 3.2.

1. scripts/oversight/gates/bash_check_scan.py (architect ruling)
   - A "#" line is exempt only if the previous physical line does not end in an odd number of backslashes. Count on the
     bytes, after NULs are deleted: keep the previous `raw` line in main(), compute
     continued = (len(prev) - len(prev.rstrip(b"\\"))) % 2 == 1, pass it to check_line, which then skips the comment
     exemption. No special case when the previous line is a comment.
   - Add `from __future__ import annotations`, so Python 3.9 can still run the gate.
   - Correct the docstring ("Every line is checked except a comment line").
2. scripts/oversight/gates/portability_check.sh (architect ruling)
   - First statement in the `for i, line` loop: line = line.replace('\0', '')   with a short comment why (UTF-16, and a
     NUL inside a path). Do not refuse files that hold a NUL.
3. Both gate scripts: remove the EXIT trap (code-review F1). On bash 3.2 with set -u, an unbound variable makes the
   shell exit 0 when an EXIT trap is set, so an internal error would look like a pass. The temporary file lives only
   from mktemp to the end of the read loop, so:
   - delete it explicitly after the read loop and before the "could not list every file" exit;
   - keep the three signal traps, each of which cleans up and then exits 129, 130 or 143;
   - correct the comment above the block, and say there why there is no EXIT trap. Drop _TMP_CLEANUP if one variable
     is simpler; it must be set before the traps so that set -u cannot fail in them.
   Do not touch secret_scan.sh, which has the same block; that is recorded for slice S2.
4. Text, in the bash_check.sh header and docs/SHELL-PORTABILITY.md:
   - the exemption as in item 1;
   - "every line of every .sh file" becomes: every line of every .sh file it is given or finds;
   - replace the "#"-line miss with: code on a "#" line inside a heredoc, or inside a string or expansion that spans
     lines;
   - add to the misses: ${x^} and ${x,}; declare with -A after another option (declare -g -A); mapfile or readarray
     directly after an expansion ($1mapfile); .bash files and scripts without an extension; with --all or no selector,
     links named *.sh and the folders .git, .venv and node_modules (a link given as an argument or in a diff is
     checked). Say the last one in the portability_check.sh header too, for its own file types.
   The header is itself scanned: keep every such line a "#" line and run the scanner on both gate files.
5. tests/oversight/test_shell_gates_input.py, in the existing style:
   - reported on the right line: `echo a\` then `#; mapfile -t x </dev/null`; the same with a line holding only `\` in
     between; the same with a NUL between the backslash and the line feed;
   - not reported: `echo a\\` (two backslashes) then the same "#" line; `# usage \` then `#   --flag`;
   - portability: a UTF-16 file with a home path on line 2 (exit 1, named, line 2); a NUL inside the home path
     (exit 1); a file with NULs and no path (passes). Build the paths at run time (_HOME).
   - neither gate sets an EXIT trap (read the script text; say why in one comment).
   Update the module docstring or helpers only if a test needs it.

CHECK, side by side where independent, keeping each command near a minute:
- docker run --rm -i bash:3.2 bash -n < each gate file;
- a copy of each gate with an unbound variable added after the traps exits non-zero under bash:3.2 (mount a scratch
  copy; the image has no git or python, so put the fault early enough to be reached);
- the scanner on every tracked .sh file reports only bootstrap/sync_apps_env.sh and
  scripts/framework/gen_scripts_index.sh;
- scripts/oversight/.venv/bin/python -m pytest -q on test_shell_gates_input.py, test_gate_arg_grammar.py,
  test_run_gates_changeset.py, test_gate_diff_parity.py, test_scan_gates_empty_args.py and
  test_oversight_gates_workflow.py in tests/oversight (at most 3 processes at once, each with its own TMPDIR);
- undo item 1, item 2 and one cleanup in a scratch copy and check that a test fails for each;
- black and flake8 (line length 100) on the two .py files; bash scripts/framework/regen_all.sh --check.
Report briefly: files changed, choices you made, results, self-flags (RISK / CONFIDENCE / BLAST RADIUS).
```

## Round 3 brief

After the round 2 reviews. The patch it names holds only tests, written by the `unit-test` subagent to kill surviving mutants.

```
Issue #2747 part 2, slice S1, round 3 (last small batch before the outside review). Head 740c1b89f. Do not commit, switch
branches, stash, or use git checkout/restore/reset. Edit only the files named. Never call a vendor CLI. Nothing else.
1. git apply .claudetmp/2747s1/unit-tests-r2.patch   (tests only, from the unit-test agent).
2. scripts/oversight/gates/portability_check.sh: a printed source line goes through the same filter as the name, keeping
   tabs, as printable() in bash_check_scan.py does: an escape code in a PR's file could erase the finding in a
   terminal. Mask only what is printed; the search still reads the unmasked line.
3. Misses, in the bash_check.sh header and docs/SHELL-PORTABILITY.md: a name in a brace expansion ({mapfile,-t,a});
   an upper-case suffix (.SH), next to .bash and scripts without an extension.
4. tests/oversight/test_shell_gates_input.py: a home path on a line with an escape code and a carriage return is
   reported by portability_check with "?" in their place and no raw control character in stdout; the EXIT-trap test
   also catches `trap ... 0`.
CHECK side by side: bash:3.2 bash -n on both gates (docker run --rm -i bash:3.2 bash -n < file); pytest on
test_shell_gates_input.py; the scanner on both gate files reports nothing; black and flake8 (100) on the test file.
Reply in under 150 words.
```

The worker then corrected one line itself: the coder had put a backslash inside an f-string expression, which Python before 3.12 cannot parse.

## Round 4 brief

After the outside review. The link rule is an architect ruling and departs from section 2.1 of the design.

```
Issue #2747 part 2, slice S1, round 4: findings of the outside review. Head a4e0d9cf9. Do not commit, switch branches,
stash, or use git checkout/restore/reset. Edit only the files named. Never call a vendor CLI. Add nothing else. All shell
must run on bash 3.2; embedded Python must parse on 3.9 (no backslash inside an f-string expression).

1. scripts/oversight/lib/changeset.sh (architect ruling, exact code): a link is checked only if the file it finally
   ends at is in this repository's index. Add the two helpers above hos_changeset_path_kind:

# True if the path is a link, or passes through one. An absolute path outside
# the current folder comes from the caller, so only its last part is looked at.
_hcs_crosses_link() {
    local rest="${1#"$PWD"/}"
    [[ -L "$1" ]] && return 0
    [[ "$rest" == /* ]] && return 1
    while [[ "$rest" == */* ]]; do
        rest="${rest%/*}"
        [[ -L "$rest" ]] && return 0
    done
    return 1
}

# True if the path, with every link followed, is a file in this repository's
# index. Any failure (no python3, no git, no repository) is false.
_hcs_ends_at_tracked() {
    python3 -I -c 'import os, sys
os.execvp("git", ["git", "--literal-pathspecs", "ls-files", "--error-unmatch", "--", os.path.realpath(sys.argv[1])])' "$1" >/dev/null 2>&1
}

   In hos_changeset_path_kind, a readable regular file that crosses a link and does not end at a tracked file prints
   refuse-link; otherwise file. Update the comment table.
2. Both gates: a new arm before *) :
   refuse-link) REFUSED+=("$(_show "$f"): is or passes through a link that does not end at a file tracked in this repository, so it was not checked") ;;
   and one sentence in each header and in docs/SHELL-PORTABILITY.md.
3. scripts/oversight/gates/portability_check.sh, embedded Python: open with encoding='utf-8', and
   sys.stdout.reconfigure(errors='replace') first, as bash_check_scan.py does, so a non-UTF-8 locale cannot crash it.
4. scripts/oversight/gates/bash_check.sh, final message: "$ERRORS problem(s) found, or path(s) not checked" in place of a
   count of paths, because one path can have two findings.
5. tests/oversight/test_shell_gates_input.py:
   - test_path_kind: link-file now adds its target to git. As file: a chain, an absolute link to a tracked file, a
     tracked file through a linked parent, a target with a line break in its name, a target named we[i]rd*. As
     refuse-link: a link to an outside file, a chain to outside, /proc/self/environ, .git/config, an ignored file, an
     untracked file, a file in a submodule, a linked parent to outside (relative and as $PWD/...), a link outside any
     repository, a python3 stub that exits 127.
   - both gates: x.sh links to an outside file that holds a marker, mapfile and a home path: exit 1, the message with
     the name, the marker nowhere in stdout or stderr, no GATE PASS; as an explicit path and with --diff, and once
     beside a normal file whose own finding is still reported.
   - the /proc/self/mem test is split: portability_check gets /proc/self/mem itself (exit 1); bash_check_scan.py is run
     directly on it (same line, exit 0); x.sh -> /proc/self/mem joins the refused links.
   - portability_check with a finding on a line holding a non-ASCII character reports it when stdout is not UTF-8.
CHECK, side by side, each command near a minute, at most 3 processes, scratch only from mktemp -d:
- pytest on test_shell_gates_input.py, test_gate_arg_grammar.py, test_run_gates_changeset.py, test_gate_diff_parity.py,
  test_scan_gates_empty_args.py and test_oversight_gates_workflow.py in tests/oversight (scripts/oversight/.venv);
- hos_changeset_path_kind under docker bash:3.2 (no git or python in the image: stub them in PATH) for a plain file, a
  link whose stub lookup succeeds, one whose lookup fails, and a linked parent; bash -n on all three files;
- the embedded Python on docker python:3.9-slim; black and flake8 (100) on the test file;
- in a scratch copy: undo each branch of the two helpers, the new arm and item 3, one at a time; a test must fail each time.
Reply in under 200 words, with anything that did not behave as written here.
```

## Round 5 brief

After the second outside review and the security re-check of the link rule.

```
Issue #2747 part 2, slice S1, round 5: the last code round. Head dbfbd9a45. Do not commit, switch branches, stash, or
use git checkout/restore/reset. Edit only the two files named. Never call a vendor CLI. Add nothing else. Shell must run
on bash 3.2; embedded Python must parse on 3.9.
1. scripts/oversight/lib/changeset.sh
   a. _hcs_ends_at_tracked. Past the path length limit os.path.realpath and the kernel can disagree, so a PR can make
      realpath name a tracked decoy while the gate opens another file (security review, high). And a git pathspec also
      matches entries below it, so success alone does not show that the file itself is in the index (Codex, medium).
      Replace the body, keeping >/dev/null 2>&1 and python3 -I:
import os, subprocess, sys
path = sys.argv[1]
real = os.path.realpath(path)
cmd = ["git", "--literal-pathspecs", "ls-files", "-z", "--", real]
out = subprocess.run(cmd, stdout=subprocess.PIPE, check=True).stdout
names = {os.path.normpath(os.path.join(os.getcwdb(), n)) for n in out.split(b"\0") if n}
sys.exit(not (os.path.samefile(path, real) and os.fsencode(real) in names))
      Say in the comment, in one or two lines, why samefile and the exact name are needed.
   b. hos_changeset_path_kind: hold the tab in a local variable and use it in the two places that spell $'\t'. No change in
      behaviour: bash 3.2.57 reads the present form correctly, but one reviewer keeps misreading it.
2. tests/oversight/test_shell_gates_input.py
   - The long-path attack: nested long folders with short links to them, an x.sh link whose text passes the limit for
     realpath but not for the kernel, and a tracked decoy where realpath ends. First show that it is accepted on the
     present code; then expect refuse-link. Aim the link at a file made by the test, not at /proc.
   - A link to an untracked file whose path still has tracked entries below it in the index: refuse-link.
   - The three tests of the unit-test agent: a link two folders up (p -> ../out, path p/d/f): refuse-link; a
     sitecustomize.py in the repo with PYTHONPATH set to it, and a link to an outside file: refuse-link; a refused link
     named x<ESC>.sh in both gates: exit 1 and no ESC in stdout.
CHECK, side by side, each command near a minute, at most 3 processes, scratch only from mktemp -d and removed after:
- pytest on test_shell_gates_input.py, test_gate_arg_grammar.py, test_run_gates_changeset.py, test_gate_diff_parity.py and
  test_scan_gates_empty_args.py in tests/oversight (scripts/oversight/.venv);
- docker bash:3.2: bash -n on changeset.sh, and the submodule branch with a stub git; the Python body on docker
  python:3.9-slim at least compiles; black and flake8 (100) on the test file;
- drop samefile, the exact name, and -I, one at a time in a scratch copy; a test must fail each time.
Then attack the helper yourself for a few minutes: any PR-made tree where it accepts a path whose opened file is not the
tracked file. Reply in under 200 words, including any such case.
```

## Round 6 brief

After the security re-check of round 5.

```
Issue #2747 part 2, slice S1, round 6: one security fix. Head 3c2fe6174. Do not commit, switch branches, stash, or use
git checkout/restore/reset. Edit only the two files named. Never call a vendor CLI. Add nothing else.
1. scripts/oversight/lib/changeset.sh, _hcs_ends_at_tracked: the tracked decoy can be the link itself. x.sh is a link
   whose text is s/ x15 + <e x250>/../ + ../ x15 + x.sh; realpath overflows and returns the repo's own x.sh, which is
   tracked, and samefile(x.sh, x.sh) is true, while the kernel opens ../x.sh. Replace
       os.path.samefile(path, real)
   with
       os.path.samestat(os.stat(path), os.lstat(real))
   and make the comment say it: the file opened must be the one at that name, and that name must not be a link.
2. tests/oversight/test_shell_gates_input.py: that self-referential case (accepted on the present code, then
   refuse-link), reusing the long-path test's helper; and, from a subfolder, a link ../target to a tracked file: file
   (kills the mutant that drops normpath).
CHECK side by side: pytest on tests/oversight/test_shell_gates_input.py and test_gate_arg_grammar.py; the Python body
compiles on docker python:3.9-slim; bash -n on docker bash:3.2; black and flake8 (100); in a scratch copy, putting back
samefile and dropping normpath each fail a test. Reply in under 120 words.
```
