# Prompt artifact — suspension_manager.py `--verified-suspension-status` (#2393)

| | |
|---|---|
| **Source files** | `scripts/oversight/suspension_manager.py`, `tests/oversight/test_suspension_verified.py` (coder); `.claude/agents/oversight-evaluator.md`, `docs/OVERSIGHT-RUNBOOK.md` (governance text, authored by the worker session, not the coder, per #1347) |
| **Worker-authored governance behaviour** | The evaluator role waiver and Condition 12 predicate 2 call `--verified-suspension-status` and accept only exit 0. Condition 12 runs that command for `security`/`privacy` itself (added 2026-11-24 after code review). On a stale-ref `unknown`, the evaluator runs `git fetch origin` once and re-runs, and a second `unknown` means not suspended. That only applies the reader's existing DETAIL hint and fails closed. |
| **Issue** | #2393 (follow-up of #2214; codex second review, CWE-863, `.claude/agents/oversight-evaluator.md:94`) |
| **Design** | Issue #2393 "Proposed fix" + this brief (bug fix, no separate TD) |
| **Model** | claude-opus-5-5 (worker session dispatching the `coder` subagent) |
| **Date** | 2026-11-20 |
| **Risk tier (declared)** | HIGH |
| **Human review** | required — protected surfaces (`.claude/agents/**`, oversight gate code) |

## Problem

`oversight-evaluator.md` waives a required sign-off role when the **working-tree**
`contract/gate-suspension.md` has `SUSPENDED: {role}` and
`suspension_manager.py --suspension-status {role}` exits 0. Neither check compares
the line to the default branch, so a branch can add `SUSPENDED: security-reviewer`
and have its own sign-off waived. #2214 added a verified default-branch reader
(`read_default_branch_suspension`, D-16 / AM-2) but uses it only for `suspended:`
dep-mapper resolutions.

`--suspension-status` must stay as it is: TD-2214 D-6 / T-F9 pin that it makes no
ls-remote call, and dep-mapper.md and the orchestrator use it for `EXPIRES=` /
`UNTIL_CLOSED=` values. So the fix is a **new mode**.

## Prompt given to the coder

Implement a verified role-suspension status in `scripts/oversight/suspension_manager.py`.

1. **Helper** `_gate_lines(text: str, gate: str) -> list[str]`: the stripped lines from
   `_candidate_lines(text)` (outside HTML comments) that match `_SUSPENDED_LOOSE_RE` with
   `group("gate") == gate`, in file order. Do not reuse `_gate_line_counts` for this.

2. **Pure function** `verified_suspension_status(gate, worktree_text, read_main, today=None,
   issue_state=None, repo_root=None) -> dict`. It returns the same dict shape as
   `suspension_status` (`status, gate, expires, until_closed, detail`) plus `sha`
   (the verified default-branch SHA, or None). `read_main` is a zero-argument callable
   returning the `read_default_branch_suspension` dict. Rules, in order:
   - `wt = _gate_lines(worktree_text or "", gate)`. If `wt` is empty → `absent`
     ("no SUSPENDED line for gate"), and **`read_main` is not called** (no network when
     nothing is claimed; a branch that *removes* a suspension only tightens).
   - Call `read_main()`. If it raises, or returns a non-dict, or `error` is not None →
     `unknown`, with detail = the reader's error (or the exception type name). Fail closed.
   - `main = _gate_lines(main_text or "", gate)`, where `main_text` is the reader's `text`
     (None means the file is absent on the default branch).
   - If `main != wt` → new status `unverified` (`STATUS_UNVERIFIED = "unverified"`, exit
     code **6**). Detail: `"added on this branch (not on origin/<branch>)"` when `main` is
     empty, otherwise `"edited on this branch (differs from origin/<branch>)"`.
   - Otherwise → return `suspension_status(main_text, gate, today, issue_state, repo_root)`
     (evaluated on the **default-branch** text), with `sha` added. Its own
     expired/malformed/unknown/active rules apply unchanged.
   Add `"unverified": 6` to `_STATUS_EXIT`. Do not change `suspension_status`,
   `cmd_suspension_status`, `cmd_is_suspended` or `read_default_branch_suspension`.

3. **CLI** `--verified-suspension-status GATE` → `cmd_verified_suspension_status(gate)`.
   It reads the fixed `SUSPENSION_FILE` from the cwd with `read_exact_text` (ignores
   `--suspension-file`), passes `lambda: read_default_branch_suspension()` as `read_main`,
   prints `STATUS=`, `GATE=`, `EXPIRES=`, `UNTIL_CLOSED=`, `VERIFIED_SHA=`, `DETAIL=` (one
   per line, same formatting as `cmd_suspension_status`), and returns
   `_STATUS_EXIT[status]`. No flag may override the clock, the issue state, the file path
   or the ls-remote. Dispatch it in `main()` next to `--suspension-status`. Update the
   module docstring's lever list and the argparse help to document the new mode and
   exit 6.

4. **Tests** — new file `tests/oversight/test_suspension_verified.py`, in-process calls
   with a fixed `today`, stubbed `issue_state`, and a stub `read_main`; no network, no
   writes outside `tmp_path`. Load the module the same way
   `tests/oversight/test_suspension_timebox.py` does. Cover at least:
   - a line added on the branch only (main has no file / no line) → `unverified`, exit 6;
   - a line edited on the branch (e.g. `expires:` extended) → `unverified`;
   - a line identical on both → `active`; and expired on main → `expired`;
   - the reader returning `error` (ls-remote failure) → `unknown`; the reader raising →
     `unknown`;
   - worktree has no line → `absent` and `read_main` not called (spy), including when
     main has the line;
   - a different role's line edited on the branch does not affect this role;
   - lines inside an HTML comment are ignored on both sides;
   - CLI: `--verified-suspension-status` with a monkeypatched
     `read_default_branch_suspension` prints all six keys and returns the mapped exit
     code; it ignores `--suspension-file`.

Do NOT edit `.claude/agents/*.md`, `contract/**`, or `docs/**` — the worker session
authors those. Do not commit, stash, switch branches, file issues, or edit labels.
Run each check as one plain command (no `&&`, pipes or `cd`), redirecting output to
`.claudetmp/coder-2393-*.log` and reading the log with Read:
- `scripts/oversight/.venv/bin/python -m pytest tests/oversight/test_suspension_verified.py tests/oversight/test_suspension_timebox.py tests/oversight/test_suspension_manager.py -q`
- `scripts/oversight/.venv/bin/black --check scripts/oversight/suspension_manager.py tests/oversight/test_suspension_verified.py`
- `scripts/oversight/.venv/bin/ruff check scripts/oversight/suspension_manager.py tests/oversight/test_suspension_verified.py`

Self-flag per AGENTS.md (RISK / CONFIDENCE / BLAST RADIUS) at the end.

Commit trailers the worker will use:
```
Prompt-Artifact: prompts/scripts/oversight/suspension_manager.v2393.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
```

## Bounce re-entry (2026-12-08, PR #2584 bounce #1)

Author: the worker session directly. `.claude/agents/*.md` is a governance artifact
(CLAUDE.md, #1347), so `coder` was not dispatched.

Instruction the worker acted on (overseer bounce finding `6100fa4ed67f-F1`, agy):
Condition 12 in `.claude/agents/oversight-evaluator.md` is an escalation predicate that
evaluates `security` and `privacy` even when neither is in `required_signoffs`. Applying
the Phase 1 waiver rule there ("only exit 0 counts as suspended") fails open on `unknown`
(exit 5) or `unverified` (exit 6) for a role outside `required_signoffs`.

Change:
- Predicate 2 goes back to plain line presence, as it is on main. Condition 12 fires
  whenever a `SUSPENDED: security|privacy` line exists, whether or not it verifies.
- A new "Verification step (#2393)" runs `--verified-suspension-status` for each role,
  with the same single-fetch retry as the Phase 1 check (partly covers #2453 item 1).
  - Exit 0 → the role continues to the CRITICAL guard and the Step A/B authorization
    branches, as before.
  - Any other exit → the line waives nothing. That role's APPROVED or CONDITIONAL register
    sign-off is then required whether or not the role is in `required_signoffs`.
    Otherwise → COMPLIANCE FAIL.

Finding `6100fa4ed67f-F2` (codex, CWE-863, the branch-controlled verifier) is disputed on
PR #2584. It is the recorded deferral #2452 and is not changed here.

### Round 2 (same cycle): worker second review, agy, `.claudetmp/second-review/step2393-20261208T064220.md`

- Exit 1 (`STATUS=absent`): predicate 2 can match a commented-out line or prose.
  - The verification step now gives exit 1 its own branch: not suspended, and Condition 12
    places no requirement on the role.
  - The sign-off requirement now applies only to exits 3, 4, 5 and 6, and to any exit code
    not listed.
- CRITICAL guard: the verification step no longer refers to it.
  - The step now says it runs on HIGH-tier steps only.
  - It also says the CRITICAL guard applies to every CRITICAL step, independently of this
    step.
- Mixed roles (from the risk-assessor brief): each role is classified on its own, so one
  role's outcome never ends or excuses the other's check.
- Exit 1 counts as `absent` only when the command printed a `STATUS=absent` line. A bare
  exit 1, such as an uncaught Python exception, is treated like exits 3–6 (round-2
  code-review suggestion). The "prose" example was also dropped (round-2 security note):
  a prose line that starts with `SUSPENDED:` still counts as a directive.
