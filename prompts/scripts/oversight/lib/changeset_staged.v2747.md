# Prompt Artifact — the other gates stop when the working copy isn't what the selector names (#2747 part 2, slice S3)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/lib/changeset.sh`, `scripts/oversight/changeset_logic.py`, `scripts/oversight/gates/secret_scan_input.py`, `scripts/oversight/gates/bash_check.sh`, `scripts/oversight/gates/portability_check.sh`, `scripts/oversight/gates/security_scan.sh`, `scripts/oversight/run_gates.sh`, `docs/OVERSIGHT-RUNBOOK.md`, `tests/oversight/test_staged_matches_worktree.py` |
| **Description** | `--staged` compares the working copy with the staged bytes. Every tracked path must be possible to look up. One rule decides which paths a tool may be handed. |
| **Date** | 2027-01-01 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected gate files) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) proposed seven rulings on points that the merged design left open. The architect changed
two, rejected two, accepted three and added eight. The worker then dispatched the `coder` (files 1 to 7) and `unit-test`
(file 8) subagents with this brief. The design document is not changed in this slice.

```
Issue #2747 part 2, slice S3 (the other gates stop when the working copy isn't what the selector names).
Branch worker-2747-staged-compare-s3-270101003501-2317437, checked out at origin/main 1cbfed3b3cfef7c21c43ddcac1cb3eadefa6965a. Tier HIGH: protected gate files.
Do not commit, switch branches, stash, or use git checkout/restore/reset in the repo. No GitHub writes. Never call a
vendor CLI (agy, codex, claude). Do not touch .claude/agents/**, prompts/**, .github/**, or the design document.

SPEC: docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md (revision 7): section 2.4 "For the other gates (S3)" to its end,
the --diff argument table in 2.3, section 4 (S3 row and the must-pass-unchanged list), section 5 "S3" (tests), section 3
gaps 18, 19, 21. Read them first; they are exact, follow them. Build S3 only.
The rule: input the gate did not read is a failure or NOT CHECKED, never a pass. Default to failure. Smallest change
that does it. Refuse input rather than hide or rewrite it. All shell must parse and run on bash 3.2 (set -u is on: guard
empty arrays; use ${1+"$@"}). Python must run on 3.9, standard library only, run with `python3 -I`.

NOTES THAT GO WITH THE DESIGN (from #2747; binding, each needs a test)
N1. Submodule walk in staged-differs: "missing" is only ENOENT. A file or a link in the way is different. So is any other
    error (no search permission, a link loop).
N2. A submodule typed `./pkg.py` or `pkg.py/`: compare without the leading ./ and the final slash, so it is left out too.
N3. A submodule that isn't checked out is an empty folder: leave it out and name it as well.
N4. lstat follows a link if the path ends in a slash: remove the final slash before the lookup (keep "/" itself).
N7 (as changed by R1 and R3). Links with --diff, --step and typed paths: ask hos_changeset_path_kind about links too. skip-dir-link: leave it out and
    name it. refuse-link: exit 3 and name it. A link to a tracked file is still checked. Tests for lint_check.sh,
    type_check.sh, security_scan.sh with --diff, --step and a typed path: a link pkg.py to a folder outside and to one
    inside the checkout (left out, named, nothing behind it read or printed); a link to a file outside (exit 3, none of its
    text printed); a link to a tracked file (still checked).
N8. Control characters in a broken link's name are replaced by "?", as in every other new message.

RULINGS (architect, final; replace R1 to R7 of the proposal)

R1. CHANGED. One rule decides every path that is on disk, for every selector that makes a list, in hos_changeset_parse.
    A readable regular file whose path crosses no link stays (shell tests only: -f, -r, _hcs_crosses_link). For every other
    path, ask hos_changeset_path_kind:
      file                                             stays
      skip-submodule, skip-empty-dir, skip-dir-link    left out, with one line on stdout:
                                                       `<label>: left out (submodule|empty folder|link to a folder): <path>`
      anything else, also an unknown or empty answer   refused: exit 3, all such paths named on stderr
    Left-out paths are not counted as "not on disk". If nothing else is left, STATUS=empty. Refusal message, control
    characters replaced by "?": `cannot check: <paths>. Each is a folder, can't be read, or is reached through a link that
    does not end at a tracked file. Pass the files themselves.`
    Ask with leading "./" and final slashes removed (repeatedly; "/" stays "/", and a path that would become empty is ".").
    The list keeps the caller's spelling. Any other odd spelling of a submodule (a//b, d/../sub, absolute) is refused.
R2. REJECTED, no special rule. A folder reached through a linked parent gets path_kind's normal answer, so it is normally
    refuse-dir and refused by R1. Leaving it out would turn today's exit 1 of the shell gates into exit 0.
    hos_changeset_path_kind does not change.
R3. CHANGED. The second public function is
      hos_changeset_parse_keep "<kinds>" <label> [arg ...]
    It equals hos_changeset_parse, except that paths of the listed kinds stay in the list, for a gate that reports them as
    findings itself. Every public function sets the internal variable explicitly, so the environment can't. Callers:
      bash_check.sh, portability_check.sh: "refuse-link refuse-dir refuse-unreadable"
      security_scan.sh: "skip-empty-dir skip-dir-link"
    The last one is needed: test_scan_gates_empty_args.py (must pass unchanged) requires exit 1 and "bandit scanned 0 of 2
    file(s) given" for a typed empty folder and a typed link to a folder. bandit does not enter them, and the gate names
    them and fails. So N7 for security_scan.sh run alone is: link to a folder = exit 1, named, nothing behind it read or
    printed. Checked-out submodules are still left out
    there; one that is not checked out is an empty folder, so exit 1 if its name ends in .py (fails today too). Through run_gates.sh, which uses the strict function, the link is left out.
R4. REJECTED. refuse-dir and refuse-unreadable are refused by R1 for lint, types, security, templates, mcp_policy and the
    runner. Tested today: `lint_check.sh src` with a lint error inside prints SKIP and exits 0; a typed folder x.py that
    holds a link to a file outside gets text of that file printed; template_refs_check.sh skips an unreadable file silently;
    a pipe would hang. Only the shell gates keep these kinds, and report them with exit 1 as today.
R5. ACCEPTED, as worded in R1: no process per ordinary file.
R6. ACCEPTED. The shell calls `changeset_logic.py diff-argument -- <arg>`; any status but 0 is exit 3, with the message of
    Failed on stderr. Only for --diff, not --step, and after the first listing has succeeded.
R7. ACCEPTED. Recognise a broken link by [[ -L ]] with [[ ! -e ]] on the path itself. It is not in DROPPED.

ADDED RULES
A1. Run the three new commands with plain `python3 -I`, not $OVERSIGHT_PYTHON (the gates set that to the venv, and a test
    replaces it by a stub that always exits 0). Load lib/git_depth.py and gates/secret_scan_input.py only in the commands
    that use them. `unreachable` without --index needs neither file and no git: test_type_check_py_filter.py copies
    changeset_logic.py without both, and typed paths also work outside a repository.
A2. Order in hos_changeset_parse: names that begin with "-" (as today); then, for --staged, staged-differs; for the others
    the lookup (unreachable); then R1 for what exists, and the classifier for what doesn't. No path may leave the list
    without a printed line or an exit 3.
A3. A helper's answer counts only if it is complete. Status 0 with output, status 1 without output, output that doesn't end
    in NUL, and any other status are exit 3. The same goes for a git listing that doesn't end in NUL (unless it is empty), a
    temporary file that can't be created, written or opened again, and every mktemp in the library, old ones included.
A4. An empty typed path ("") is exit 3 in hos_changeset_parse and _keep. Today it vanishes: no line, no count.
A5. Classifier: treat every status except 0 and 1, and status 1 without a `fabricated` line, like status 2 today (every
    missing path is undecidable, and named). A crash in Python is status 1 with no output, and the paths vanish silently.
A6. Each gate parses the list again that the runner hands it. So R1 holds there too; no gate may rely on the runner for it.
A7. File list: add gates/security_scan.sh (the one call, and its header if needed). Tests: also R1 for each refused kind in
    lint_check.sh, type_check.sh, security_scan.sh, template_refs_check.sh and run_gates.sh; A3 to A5.
A8. Stated limits for the PR body, no code: tools read their own settings, and mypy follows imports, from the working copy,
    also with --staged (an unstaged .flake8 or mypy.ini can change the result); tsc reads the whole project; flake8 skips
    its default excludes (.tox, .eggs) also for named files; an absolute path outside the current folder is tested for a link
    in its last part only (#2770, point 1); a file outside the checkout that someone types directly is read.

DEPARTURES FROM THE DESIGN, for the S3 PR body and the prompt artifact (no edit of the design document now)
1. Four more files: secret_scan_input.py (move only), and bash_check.sh, portability_check.sh and security_scan.sh
   (one call each). 2. Links to folders and empty folders are left out too, not only submodules. 3. New exit 3 in the
   lint, type, security, template and MCP gates and the runner for folders, unreadable paths, pipes and links that don't end
   at a tracked file; with the runner these no longer reach secret_scan in the same run. 4. N7 for security_scan.sh (R3).

FILES (nobody edits a file outside their own list)
coder:
1. scripts/oversight/lib/changeset.sh   2. scripts/oversight/changeset_logic.py (also its header: three new commands)
3. scripts/oversight/gates/secret_scan_input.py (R6 only)   4. gates/bash_check.sh, gates/portability_check.sh and
gates/security_scan.sh (R3 only: the one call, and the header where it is no longer true)   5. scripts/oversight/run_gates.sh (header only)
6. docs/OVERSIGHT-RUNBOOK.md: replace the line "Until a later change, the other gates still read the working copy with
--staged" by the new rules, short, for a user.   7. SCRIPTS-INDEX.md only if scripts/framework/regen_all.sh changes it.
Usage text in the library: --staged refuses a working copy that differs; --step and ranges check today's working copy in
these gates; X^! of a merge is refused.
unit-test:
8. tests/oversight/test_staged_matches_worktree.py (new): every row of the S3 table in section 5, and N1 to N8, R1 to R7, A1 to A7.

NOT IN S3: allowlist comments and the exceptions file (S4); --all and no selector (section 3 says so); #2757; #2770; the
other points of #2772; run_validators.sh.

These must pass UNCHANGED (tests/oversight): test_gate_arg_grammar.py, test_run_gates_changeset.py, test_gate_diff_parity.py,
test_secret_scan_validator_artifact.py, test_oversight_gates_workflow.py, test_shell_gates_input.py,
test_scan_gates_empty_args.py, test_secret_scan_input.py.
Tools: scripts/oversight/.venv/bin/python -m pytest -q; black and flake8 at line length 100; shellcheck. bash 3.2 parse:
docker run --rm -i bash:3.2 bash -n < file. Build fake keys at run time. Scratch goes in mktemp -d and is removed (test
temp files too: the suite fails on leaks). Environment probes only with env -i and fake values: this session holds real
tokens. At most 4 processes at once, each with its own TMPDIR and HOS_TMP_DIR; every command under about two minutes.
Finish everything before you reply.
```

## Before the first review: control characters

```
Every remaining message in scripts/oversight/lib/changeset.sh that prints a path or an argument goes through _hcs_show.
Text for names without control characters stays the same. Add one parametrised test. Rewrap one header paragraph.
```

## Decided by the coder

A classifier answer with status 0 but fewer lines than missing paths counts as "could not run", so that no path leaves the
list silently (an addition to ruling A5).

## Round 2: fixes from the first review

```
1. changeset_logic.py: compare a file in pieces, never whole in memory. An empty path is uncertain.
2. lib/changeset.sh: name at most 20 paths, then "and N more". Say what to do when a helper can't run.
3. security_scan.sh: name a folder that is not *.py and is left out.
4. docs/OVERSIGHT-RUNBOOK.md: which selectors look up every tracked path; exit 3 for a refused link with --staged; files
   that git converts on checkout.
5. lib/changeset.sh, _hcs_git_diff: --no-renames. A rename hid the old path of a file that was removed from the index, so
   the lookup never saw it.
6. tests: the surviving mutants of round 1, and each of the points above.
```

## Round 3: a path typed with a final slash, and small points

```
1. lib/changeset.sh: a path that exists only without its final slash is refused (exit 3). A broken link typed with one is
   still named as a broken link; changeset_logic.py classify asks git without the slash.
2. changeset_logic.py: read a staged link's text once.
3. lib/changeset.sh: cut the "never tracked" list too; say what to do when git fails without a message.
4. docs/OVERSIGHT-RUNBOOK.md: with --staged, everything that is refused is exit 3.
```
