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

The architect first ruled on seven open points and corrected the design document (revision 7). Then the worker
(top-level session) dispatched the `coder` (files 1 to 7) and `unit-test` (files 8 to 10) subagents with this brief:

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
