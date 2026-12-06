# Prompt Artifact — scripts/oversight/lib/vendor_invoke.sh (#2429 S2: vendor CLIs never receive the App token)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/lib/vendor_invoke.sh` (credential scrub of the agy/codex launch environment), `tests/oversight/` (env-seam tests) |
| **Description** | #2429 item 4 (ScottThurlow ruled A, 2026-11-24). `bin/hos-cron` runs the overseer's second review unsandboxed. `overseer_second_review.py` spawns `scripts/run_second_review.sh` with the full role environment, including `GH_TOKEN`, so agy and codex, and anything they run, hold the App token outside the sandbox. Every agy/codex call in the repo goes through `vendor_invoke()` (ADR-1683 D-1/D-2). Scrubbing credential variables at that one seam covers run_second_review, run_panel, run_red_team, review_self, reverify_self, chunked review and the validate_* scripts. Items 1 and 3 landed in S1 (PR #2561); item 2 (untracked `*.py` in the trusted-checkout check) is a later slice. |
| **Date** | 2026-12-06 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (security fix on the unsandboxed second-review path) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2429 slice S2 (item 4 ONLY): "The vendor CLIs never receive the App token".
Branch worker-2429-vendor-env-scrub-261206080502-1449528 is already checked out, cut from origin/main.
Read the issue for context: bash bootstrap/query_issues.sh --app worker --issue 2429 --full

PROBLEM. bin/hos-cron runs the overseer's second review unsandboxed while holding the role's GitHub
App token (GH_TOKEN). scripts/automation/lib/overseer_second_review.py spawns
scripts/run_second_review.sh with env=None (it inherits everything). That script launches agy and
codex through vendor_invoke() in scripts/oversight/lib/vendor_invoke.sh, so the vendor CLIs, and
anything they run (agy is agentic), get GH_TOKEN. Every agy/codex call in the repo goes through
vendor_invoke() (ADR-1683 D-1/D-2; tests/framework/test_vendor_argv_sweep.py enforces this), so
that function is the single seam to fix.

FIX:
1. In vendor_invoke(), launch the vendor binary with credential variables removed from ITS
   environment only. The caller's shell environment must be unchanged afterwards (callers such as
   run_second_review.sh may still need GH_TOKEN for their own non-vendor steps). Use
   `env -u NAME ...` (or an equivalent child-only mechanism) inserted between with_timeout and the
   base command. Compute the names at call time from the exported environment (`compgen -e`), so a
   variable exported after the library was sourced is still scrubbed. Do not use eval.
2. Scrub policy. Remove every exported variable whose name (uppercased for matching):
   - contains TOKEN (GH_TOKEN, GITHUB_TOKEN, GH_ENTERPRISE_TOKEN, CLAUDE_CODE_OAUTH_TOKEN,
     ANTHROPIC_AUTH_TOKEN, ...);
   - contains SECRET, PASSWORD, PASSWD, or PEM (HOS_WORKER_PEM, HOS_OVERSEER_PEM, HOS_HUMAN_PEM,
     PEM_PATH, ...);
   - starts with ANTHROPIC_ or GITHUB_ or GH_;
   - ends with _KEY (which covers _API_KEY) or _CREDENTIALS, EXCEPT this exact vendor-auth allowlist, which agy
     and codex may legitimately use to authenticate themselves and which must pass through:
     OPENAI_API_KEY, CODEX_API_KEY, GEMINI_API_KEY, GOOGLE_API_KEY, GOOGLE_APPLICATION_CREDENTIALS.
   Keep the policy in ONE place: a single function, e.g. `_vendor_invoke_scrub_names`, that prints
   or fills an array of names to remove. Document it in the file header next to the other D-rules,
   citing #2429 item 4 and the ruling (ScottThurlow, 2026-11-24, A). Do not scrub PATH, HOME,
   TMPDIR, XDG_*, LANG/LC_*, or the vendor's own config variables.
3. Never print any variable's VALUE anywhere (logs, stderr, VENDOR_INVOKE_STDERR). Names are fine
   but not required. If you log, log only a count of the scrubbed names.
4. The existing VENDOR_INVOKE_* output contract, the rc classification (126/127/124/arg-parse and
   the rest), the stdin-only contract, the argv-content guard, the ceiling check and the
   binary_not_found check (command -v on the real binary name) must not change. Watch rc 127: if
   env cannot find the binary it exits 127, which must still classify as exec_failed (it already
   does). If tests/framework/test_vendor_argv_sweep.py or other tests pin the exact launch line
   shape, update them minimally and say so.
5. Tests (new file, e.g. tests/oversight/test_vendor_invoke_env_scrub.py, reusing the harness style
   of tests/oversight/test_second_review_vendor_invoke.py for sourcing the library and putting fake
   agy/codex on PATH):
   a. A fake agy and a fake codex that write their full environment (`env -0` or `env`) to a file.
      Export GH_TOKEN, GITHUB_TOKEN, CLAUDE_CODE_OAUTH_TOKEN, ANTHROPIC_API_KEY, HOS_WORKER_PEM,
      SOME_SERVICE_KEY, MY_SECRET, and a lowercase-named gh_token, with sentinel values. Assert
      none of their names or sentinel values reach the vendor.
   b. Assert that OPENAI_API_KEY, GEMINI_API_KEY, GOOGLE_APPLICATION_CREDENTIALS, PATH, HOME, and an
      unrelated variable such as HOS_CYCLE_ID DO reach the vendor unchanged.
   c. Assert the caller's shell still has GH_TOKEN with its original value after vendor_invoke
      returns, and that the variable is still exported.
   d. A variable exported AFTER sourcing the library is still scrubbed.
   e. Seam test (issue item 4, "a test asserting that no token variable reaches the vendor
      argv/env seam"): run scripts/run_second_review.sh end to end in its existing test harness
      (see tests/oversight/test_second_review_vendor_invoke.py) with GH_TOKEN exported and fake
      vendors, and assert the vendor never saw it.
   f. Sentinel values must not appear in VENDOR_INVOKE_STDERR or the function's stderr.
   Use tmp_path; the suite enforces zero leaked temp entries.
6. Out of scope (do NOT change): bin/hos-cron, overseer_second_review.py, the `claude -p` arms in
   run_panel.sh (claude goes through invoke_agent.sh, ADR-1643), and #2429 item 2. If you find an
   agy/codex launch that does NOT go through vendor_invoke(), STOP and report it rather than
   patching it ad hoc.
7. Run `bash scripts/framework/run_tests_inner_loop.sh` (the full suite must stay green) and
   `bash scripts/oversight/run_gates.sh` on your changed files. Fix shellcheck/black findings.

CONSTRAINTS: change only scripts/oversight/lib/vendor_invoke.sh, tests, and (if a doc states the
exact old launch line and is now wrong) that doc line. Never use git stash, git checkout, git
reset, or git push. Commit on this branch with this exact contiguous trailer block at the end of
each commit message (no blank lines inside it):
Prompt-Artifact: prompts/scripts/oversight/lib/vendor_invoke.v2429.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

Self-flag per AGENTS.md (RISK / CONFIDENCE / BLAST RADIUS) in your final reply, and list the
scrub policy as implemented plus every test added.
```

## Revisions (worker follow-up instructions to the coder)

1. **Gate fixes (`fbc8b4c03`).** `run_gates.sh --diff` failed bash_check (`${name^^}` is Bash 4+), secret_scan (test sentinels) and type_check (`dict | None` return). Instruction: uppercase with one awk pass that emits `UPPER<TAB>original`, use `${arr[@]+"${arr[@]}"}` guards for empty arrays under `set -u` on Bash < 4.4, add `# pragma: allowlist secret` to the sentinel lines, and narrow the type properly (no `type: ignore`).
2. **Fail closed (`dcf697914`).** Risk-assessor finding: a failing `compgen -e` or awk inside a process substitution yields an empty list and fails OPEN. Instruction: always pass a fixed readonly core set (`GH_TOKEN GITHUB_TOKEN GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN HOS_WORKER_PEM HOS_OVERSEER_PEM HOS_HUMAN_PEM`) to `env -u`. Capture each stage with `$(...)`. If a stage fails or the line counts differ, refuse with class `harness`, detail `env_scrub_failed`, and never launch. Add tests with a fake awk (exit 1, or empty output) and a core-set test. The new detail value is documented. Callers treat DETAIL as free-form, which was verified.
3. **Code-review suggestions (`a1433eced`).** Run awk under `LC_ALL=C` (to avoid tr_TR dotless-i problems), match the vendor-auth allowlist on the original case-sensitive name, and add a test for sourcing the library twice (readonly guard).
4. **Revision 4 (cross-vendor second review, request_changes).** codex HIGH (CWE-200): environment entries whose names are not valid bash identifiers (e.g. `OTHER-TOKEN`) are passed to children by bash but are absent from `compgen -e`, so they bypassed the `env -u` denylist. Instruction: build the vendor environment instead of subtracting from it: `env -i NAME=value ...` for every `compgen -e` variable that passes the unchanged policy (core set, patterns, case-sensitive vendor-auth allowlist), values via `${!name}`, no eval; the core set can never appear in the keep list even if the pattern pass is subverted. Fail closed (`env_scrub_failed`) on empty or failed `compgen -e`/awk, empty names/pairs, count mismatch, or ANY malformed pair line (also fixes agy HIGH and agy MEDIUM). Document that values travel in env argv and the 128 KiB MAX_ARG_STRLEN residual (loud rc 126/127). Tests: end-to-end `OTHER-TOKEN` test; ordinary vars (including values with spaces, `=`, newline, `*`) arrive exactly; malformed-pair test inverted to assert refusal; portable (non-`env -0`) per-vendor dumps; seam test asserts at least one vendor ran and every dump excludes all sentinels.
5. **Revision 5 (security delta r2, CWE-214).** `timeout` stays alive as the parent for the whole vendor run, so `env -i NAME=value` put every kept value (OPENAI_API_KEY etc.) in a world-readable `/proc/<pid>/cmdline`. Instruction: argv carries credential NAMES only. Launch `env -u N ...` (core set always included); build the name list from the FULL inherited environment (`env -0` to a temp file, NUL-parsed, so non-identifier names like `OTHER-TOKEN` are classified); classify with ONE policy function (exact allowlist keep, exact core scrub, then case-insensitive patterns via `nocasematch` saved/restored under `LC_ALL=C`); drop awk, pair parsing and count checks. Fail closed (`env_scrub_failed`) if `env -0` fails or is unsupported, the listing is empty, or any entry lacks `=` or has an empty name. Tests: /proc argv scan for every sentinel value; OTHER-TOKEN scrubbed and `weird.name` kept; `env -0` failure and malformed-listing refusals via a PATH `env` stub; core exact-match, once-only, reset, refusal-message and extra-argv survivors; core set scrubbed even if the pattern arm is subverted; tr_TR locale test.
6. **Revision 6 (second review + unit-test survivors, final code-review round).** An unterminated trailing `env -0` record (newline-framed or truncated output) now refuses (`env_scrub_failed`): the loop is `while IFS= read -r -d '' entry`, and a non-empty remainder after it refuses. The allowlist and core comparisons are unconditionally case-sensitive even if the caller enabled `nocasematch` (saved, disabled and restored in a wrapper around `_vendor_invoke_scrub_names_impl`; `is_core` does its own). Tests: unterminated/newline-framed/partial-then-failure listings refuse; caller `nocasematch` cannot keep `openai_api_key` and stays enabled afterwards; `FOO_TOKEN` with `=` in its value is scrubbed; a `*` entry is not listed; no `vi.*` listing file remains; the /proc argv scan is deadline-bound, scoped to the child process tree, asserts a clean exit, and a no-op `.replace` was removed.
