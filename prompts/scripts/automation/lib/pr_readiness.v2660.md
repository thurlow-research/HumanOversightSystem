# Prompt Artifact — scripts/automation/lib/pr_readiness.py (#2660: REQ-W-01 inner-loop timeout cap)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/lib/pr_readiness.py` (REQ-W-01 `_check_inner_loop_tests` only), `tests/automation/test_pr_readiness.py` |
| **Description** | #2660: REQ-W-01 runs `run_tests_inner_loop.sh` under a hard-coded 900 s cap. The suite now takes ~14:45 wall time, so a passing suite fails W-01 as "failed to execute (timeout/OS error)". Fix: configurable cap with a larger default, a timeout reported distinctly from an OS error (elapsed + cap), and process-group cleanup on timeout so pytest grandchildren do not outlive the check. Out of scope: reusing a head-pinned inner-loop result (issue's optional third bullet). |
| **Date** | 2026-12-15 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (`.py` classifier floor; pre-PR readiness gate) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2660 (bug fix, no TD). Branch worker-2660-readiness-inner-loop-timeout-261215103502-538794 is
checked out, cut from origin/main. Do not switch branches, stash, reset, or check out other refs.

Problem: scripts/automation/lib/pr_readiness.py `_check_inner_loop_tests` (REQ-W-01, ~line 360)
runs `bash scripts/framework/run_tests_inner_loop.sh` via `_run(..., timeout=900)`. The suite now
takes ~885 s, so a green suite fails W-01 with "inner-loop test run failed to execute
(timeout/OS error)" — a message that reads like a broken suite.

Change, REQ-W-01 only (leave the shared `_run` helper and its other callers untouched):

1. Cap: read env `HOS_PR_READINESS_INNER_LOOP_TIMEOUT` (integer seconds). Unset or empty ->
   default 1800 (module constant, e.g. `_INNER_LOOP_TIMEOUT_DEFAULT = 1800`). Valid range
   60..7200 inclusive; parse with `re.fullmatch(r"[0-9]+", value)` (no sign, no whitespace, no
   trailing newline) before int(). Anything else FAILS W-01 closed with a message naming the
   variable and the allowed range; do not echo more than the first 32 chars of the bad value,
   and strip non-printable characters from what you echo. Never silently fall back to the
   default on an invalid value.
2. Process handling: run the script with subprocess.Popen(..., start_new_session=True,
   stdout/stderr captured, text=True) and communicate(timeout=cap). On TimeoutExpired: SIGTERM
   the process group (os.killpg), wait up to 10 s, then SIGKILL the group; suppress
   ProcessLookupError and PermissionError on the kills; drain/close pipes (a bounded
   communicate after the kill) so no FD leaks. Follow the existing pattern in
   scripts/automation/lib/overseer_second_review.py resolve_codex_pin (~line 190).
3. Messages (distinct, all W-01 failures):
   - timeout: "inner-loop tests timed out after <elapsed>s (cap <cap>s; raise
     HOS_PR_READINESS_INNER_LOOP_TIMEOUT if the suite has outgrown it)" plus the last 15 lines
     of any captured output;
   - OSError at launch: "inner-loop test run failed to start: <ExcClass>: <msg>";
   - the existing nonzero-exit and uncommitted self-heal paths are unchanged.
   Use time.monotonic() for elapsed.
4. Document the variable, default and range in the module docstring (and the CLI --help epilog
   if the module has one).

Tests (tests/automation/test_pr_readiness.py, near the existing
test_check_inner_loop_tests_* test ~line 662, reuse its git_repo fixture / stub-script approach):
- default cap 1800 used when unset and when empty;
- valid override honoured (assert the cap passed to communicate, via a fake/monkeypatch);
- each invalid form fails closed with the variable named: "abc", "-5", "59", "7201", " 900",
  "900\n", "1e3", and a long value is truncated to 32 chars in the message;
- a real stub script that sleeps longer than a tiny monkeypatched cap (patch the module-level
  bounds/constant for the test, never sleep minutes) yields the timeout message with the cap,
  and its child process (spawn a background `sleep` in the stub and record its PID to a file) is
  gone afterwards;
- OSError at launch yields the "failed to start" message;
- existing W-01 tests still pass.
Temp files via pytest tmp_path only.

Commit with exactly one contiguous trailer block at the end (no blank line inside it):
Prompt-Artifact: prompts/scripts/automation/lib/pr_readiness.v2660.md
AI-Model: claude-opus-5-5
AI-Risk: MEDIUM
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Include this artifact file in the same commit. Conventional title:
"fix(#2660): configurable REQ-W-01 inner-loop cap, distinct timeout reporting".

Run: scripts/oversight/.venv/bin/python -m pytest tests/automation/test_pr_readiness.py -q, then
black --check on the touched .py files. Report files changed, test counts, and the commit SHA. If
anything in this brief conflicts with the code, STOP and report rather than guessing.
```

## Round 2 (review fixes)

- Cap parsing: a length guard (at most 4 digits, the width of the 7200 maximum) runs before `int()`, so an all-digit value over Python's int-string limit fails closed with the normal message instead of raising `ValueError`. Test uses `"9" * 5000`.
- Interrupt cleanup: the SIGTERM, bounded wait, SIGKILL group teardown is one helper (`_terminate_group`), used on timeout and by an `except BaseException` path around `communicate()` that tears the group down and re-raises. No SIGTERM handler is installed; a code comment records the accepted gap (plain SIGTERM to the parent orphans the child, as with the previous `subprocess.run`; #1146). Test: a fake `communicate` raising `KeyboardInterrupt`.
- Test robustness: the child-gone check also accepts a zombie (`/proc/<pid>/stat` state `Z`).
- Nit: a comment in the drain-timeout branch notes that out/err keep the earlier partial output.

## Round 3 (second-review fixes)

- Popen uses `encoding="utf-8", errors="replace"`, so non-UTF-8 test output cannot raise `UnicodeDecodeError` in either `communicate()`.
- `_terminate_group`: SIGTERM the group, observe the leader's exit with `os.waitid(... WNOWAIT)` without reaping (so the pgid cannot be reused before the final group signal), then SIGKILL in a `finally`, then a bounded reap. Falls back to a plain bounded wait where `WNOWAIT` is unavailable. The interrupt path also closes the pipes before re-raising.
- A SIGTERM handler raising `SystemExit(128 + SIGTERM)` is installed for the duration of the run (main thread only) and restored in a `finally`, so group-wide signals to this process trigger the teardown. The "accepted gap" comment is replaced; the remaining gap is SIGKILL of this process.
- Test fixes: the timeout tail test no longer asserts the exact elapsed seconds; the `/proc` zombie check keeps polling on read errors.
