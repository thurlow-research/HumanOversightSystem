# Prompt Artifact — scripts/framework/run_install_refs.py (#2653 S2a-1: completeness-check infrastructure, code half)

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/run_install_refs.py` (protected runner), `tests/framework/install_refs/{install_refs.ini,requirements.txt,catalogue.toml,_ir_exec.py,check_install_refs.py}`, `.github/workflows/install-refs.yml`, edits to `scripts/framework/hos_required_contexts.txt`, `scripts/framework/protected_surfaces.txt`, `scripts/framework/run_tests_inner_loop.sh`, `tests/framework/test_branch_protection_contexts.py`, `tests/framework/test_run_tests_inner_loop.py`, regenerated `.github/CODEOWNERS` and `SCRIPTS-INDEX.md` |
| **Description** | #2653 slice S2a-1 (code half of #2542 S2a): the protected install-refs runner, its check directory, CI and inner-loop wiring, the self-import test and the sanctioned loader, exactly as designed in `docs/v0.7.0/TD-2542-S2a-1-completeness-check.md` (merged via #2679, ScottThurlow ruling A 2026-12-16T22:18Z), with S2a-1 code-PR acceptance gates (obligations) 12 to 17 recorded on #2653 overriding the TD text where they differ. |
| **Date** | 2026-12-17 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surfaces: `scripts/framework/**`, `.github/workflows/**`, CODEOWNERS; new required CI context) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2653, slice S2a-1 CODE (the design is merged; this is the implementation). Branch
worker-2653-s2a1-code-261217025001-1979866 is checked out, cut from origin/main 723414fa0.
Do not switch branches, stash, reset, rebase, or check out other refs; for an old copy of a
file use `git show <rev>:<path> > /tmp/claude/<name>`. Work in the repo root.

BINDING DESIGN (read all of it before writing code):
- docs/v0.7.0/TD-2542-S2a-1-completeness-check.md, every section. §17 conditions (C-2, C-10..C-12,
  C-23..C-30, TD-Q-17 = B, review amendments) govern where they differ from the body.
- docs/v0.7.0/ADR-2542-consumer-install-completeness.md §10 (2026-12-15 amendment bullet) and §11.
Implement exactly the §3.1 file list (15 files; file 14, the prompt artifact, already exists and
is written by the worker: do not edit it). Nothing from §3.2 (S2a-2): no _ir_core.py, no
run_trusted_install, no extractor, no grammar/N1/N2/C4 rows. Do NOT touch
framework_consumer_files.txt, hos_install.sh, any docs/ file, or the TD/ADR (the #2119 standing
ruling forbids design-doc edits in a code PR; TD text corrections go to S2a-2).

ACCEPTANCE GATES THAT OVERRIDE THE TD TEXT (ruling A + proxy relays on #2653, 2026-12-16/17).
Implement these in code and tests even where the TD body says otherwise:
 12 (CWE-863) C-30 (5) ACL probe: do NOT use the `ls -ld` / `ls --version` probe. Query each
    directory from / to _ir_base with an ACL-aware call that distinguishes "no ACL" from "cannot
    tell", e.g. `"$PYTHON" -I -c` with os.listxattr per directory: presence of
    system.posix_acl_access or system.posix_acl_default => untrusted; any OSError other than
    ENOTSUP/EOPNOTSUPP => untrusted (fail closed). Add a test against a REAL named-user ACL that
    runs wherever `setfacl` exists (skip with a reason otherwise), plus stubbed cases.
 13 (CWE-367) The runner itself checks its own TMPDIR base (the trusted-base predicate: every dir
    from / to realpath(TMPDIR) owned by the current uid or root, not group- or other-writable,
    no extended ACL) in EVERY mode, not only when started by the inner-loop wrapper. Failure is
    REFUSED [D-TMP] (exit 3). Note CI: confirm the workflow's step-4 TMPDIR (R-7, under
    runner.temp) satisfies it, and make the workflow create it 0700 if needed.
 17 (CWE-367) C-30 rejects EVERY group-writable ancestor outright (no NSS/getent membership
    exemption; limbs (1)-(4) are not implemented) and takes the existing advisory skip. Add a
    regression case: a 0775 ancestor whose group NSS lists as private is untrusted.
 14 agy SC-FROMFORM: `from sys import path` / `from sys import _getframe` / `from pytest import
    main` (and equivalents for every banned attribute) must be refused like the attribute form.
 15 agy SC-GETATTR: string constants naming dunders and exec*/banned attributes passed to
    getattr/setattr/hasattr/delattr must be refused.
 16 agy LD-BASESET: an octopus (multi-parent) anchor must not be treated as one-parent; refuse or
    handle every parent per the TD's base-set rule (agreement of ALL parents), with a test row.
Also carry these SHOULD_FIX items: a unit test for the 3.11 [D-INTERP] refusal; a guard so
`rm -rf` never runs on an empty "$_ir_dir"; INT and TERM in the chained EXIT trap; O-1..O-3
skip-line telemetry; `[ -f ] && [ ! -L ]` on the manifest before `cp`. (The SHOULD_FIX "case (k)
rows for C-30 limbs (3)/(4)" is superseded by obligation 17: test that those cases are now
untrusted.)

EVIDENCE THE PR MUST BE ABLE TO SHOW (TD §13 gates for S2a-1: G-1, G-2, G-5, G-6, G-9, G-10,
G-12, G-17, G-19..G-22): every node ID those gates cite must exist, pass, and be in
install_refs.ini required_ids (C-2, range rule §5.2), and floor_ci must equal the collected
count in ci mode. Add the obligation 12-17 tests to required_ids too where they live under the
runner. Run the runner yourself in ci mode and inner mode and report the exact
`install-refs: PASS ... tests=<n> floor=<n> required=<r> ... wall_s=...` lines.

If the TD is ambiguous, internally contradictory, or wrong against the code, STOP on that point
and report the question with line numbers rather than guessing; implement everything else.

Conventions: Python is black-formatted (pyproject line length), stdlib only in protected code
except the TD's allowlist; bash follows bootstrap/setup_clis.sh conventions. Temp via
tempfile/mktemp only, never hard-coded /tmp; tests must leave no temp behind (tests/conftest.py
enforces it). Use scripts/oversight/.venv/bin/python. Run the touched test files and
scripts/framework/test_*-style suites you edited with
`scripts/oversight/.venv/bin/python -m pytest <files> -q`, then
`bash scripts/oversight/run_gates.sh --diff origin/main...HEAD` after committing, and fix every
finding. Regenerate CODEOWNERS and SCRIPTS-INDEX.md with scripts/framework/regen_all.sh.
hos_required_contexts.txt + test_branch_protection_contexts.py must stay consistent.

Commit as you go (WIP commits are fine, at most 8; the worker squashes later). `git add` only
the files you changed. Every commit message ends with this exact trailer block as ONE
contiguous block (no blank lines inside it):

Prompt-Artifact: prompts/scripts/framework/run_install_refs.v2653.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

End with your self-flag (RISK / CONFIDENCE / BLAST RADIUS per AGENTS.md), the commit SHAs, the
files changed, the runner PASS lines (ci and inner), the test summary, the gate result, and a
numbered list of any TD questions or deviations (each with TD line numbers).
```

## Iterations

Recorded in the sign-off register `.claudetmp/signoffs/step2653-S2a1-register.md`.

## Bounce 1 (PR #2693): D-TMP on the hosted runner

The required CI job `install-refs-check` failed on the ubuntu-latest hosted runner with exit 3:
`install-refs: REFUSED [D-TMP] TMPDIR is not a trusted per-user base: /home (extended ACL)`
(TMPDIR was `/home/runner/work/_temp/ir-tmp`). `/home` is root-owned and carries an ACL, and the
old workflow step only ran `chmod go-w` on runner-owned ancestors, so it could not fix it.

Fix (workflow provisioning only): replace that step with
`sudo install -d -o "$(id -u)" -g "$(id -g)" -m 0700 /ir-tmp` and set the runner step's
`TMPDIR: /ir-tmp`, so the ancestry is `/` and `/ir-tmp` only. Drop the old `ir-tmp` line from the
provisioning step. Constraint: NO D-* predicate in `scripts/framework/run_install_refs.py` is
changed or made configurable; no option, variable or file disables a defence. Tests in
`tests/framework/test_branch_protection_contexts.py` pin the workflow shape and replay the real
`trusted_base_failure` against both the hosted-runner tree and the new path.

## F1 bounce-2 fix (CWE-829)

Codex HIGH: `_ir_audit_skip()` in `scripts/framework/run_tests_inner_loop.sh` sourced
`scripts/oversight/lib/audit_log.sh` (which runs `python3 -m scripts.oversight.lib.audit_log`) from the
checkout. That path is not a protected surface, so a candidate checkout controlled code executed by the
protected install-refs skip path.

Human-proxy ruling: keep O-1 (one best-effort record per advisory skip; never changes `_rc_ir` or the
exit status; output discarded) but write the record inline, with PATH tools only (`date`, `sha256sum`,
`mkdir`, `printf`, `tr`, `cut`), sourcing or executing nothing under `$REPO_ROOT`. The inline writer
reproduces the `audit_log.py` grammar: compact sorted-key JSON plus one newline, path
`audit/log/<YYYY>/<MM>/<ts>-cycle-install-refs-skipped-<sha256[:12]>.json` with a colon-free `<ts>`,
exclusive create (`noclobber`), silent skip when the timestamp or hash is empty. `rc` is validated as
digits (else 0) and `step` is reduced to `[a-z0-9-]`. Tests plant a hostile `audit_log.sh` / package
`__init__.py` and assert nothing runs, cross-check bytes and path against the real
`scripts.oversight.lib.audit_log` functions from the test process, and cover write failure.
