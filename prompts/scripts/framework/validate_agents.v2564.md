# Prompt Artifact — vendor credential scrub follow-ups (#2564 S1: items 1, 2, 4)

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/validate_agents.sh`, `scripts/framework/validate_scripts.sh` (route agy/codex through `vendor_invoke()`), `scripts/automation/lib/overseer_second_review.py` (`_detail_token` maps `env_scrub_failed`), `docs/v0.7.0/TD-2357-S1a-overseer-second-review-runner.md` (§5.5 mapping row), `tests/` (static direct-launch sweep + mapping test + caller tests) |
| **Description** | #2429 S2 made `vendor_invoke()` launch agy/codex with credential names scrubbed from the environment. Two framework scripts still launch the vendors directly with the full environment (item 1); no static guard stops new direct launches (item 2); a scrub refusal surfaces as the misleading `vendor-error:<v>` (item 4). Items 3, 7 and 8 are policy follow-ups left for a later slice; items 5 and 6 (macOS/BSD, Bash 3.2) are out of scope because HOS is Linux-only (#2541). |
| **Date** | 2026-12-10 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surface `scripts/framework/**`; credential-exposure fix) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2564, slice S1 = items 1, 2 and 4 ONLY. Branch
worker-2564-vendor-scrub-direct-launches-261210002001-940233 is already checked out (cut from
origin/main). Read the issue: `bash bootstrap/query_issues.sh --app worker --issue 2564 --full`.
Read the header of scripts/oversight/lib/vendor_invoke.sh first (usage, base forms, the
CREDENTIAL SCRUB section, and the VENDOR_INVOKE_* result variables).

CONTEXT. vendor_invoke() (scripts/oversight/lib/vendor_invoke.sh) is the one launch primitive
for agy/codex: prompt on stdin (never argv, #1683), per-vendor byte ceiling, and since #2429 S2
it launches the vendor as `env -u <credential names> ...` so GH_TOKEN etc. are never inherited.
Its header says "Every vendor CLI call in this repo must go through here".

ITEM 1 — route the direct launches through vendor_invoke():
  * scripts/framework/validate_agents.sh ~line 311: `run_capped ... agy --add-dir "$tmpdir" -p "<prompt>"`
  * scripts/framework/validate_agents.sh ~line 391: `run_capped ... sh -c 'exec codex exec < "$1"' _ "$tmpfile"`
  * scripts/framework/validate_scripts.sh ~lines 220-221: agy `--sandbox -p "$prompt"`, codex `exec` on stdin.
  Source vendor_invoke.sh, write the prompt to a vendor_invoke_tmpfile, and call
  `vendor_invoke <vendor> <timeout> <prompt_file> <stdout_file> <lens flags>`. Keep each caller's
  lens flags (agy `--add-dir "$tmpdir"`, `--sandbox`) as extra args; drop `-p` (vendor_invoke's
  verified agy form is stdin with no -p — see its header). Preserve each caller's existing
  observable behaviour: timeout value, the "timed out -> recorded as error, continuing" and
  "invocation failed" JSON results, codex's CODEX_MAX_INPUT_CHARS pre-check, the output-size cap
  that run_capped currently gives (check what run_capped does and keep an equivalent bound on the
  stdout that is read back), skip flags, and exit codes. Map vendor_invoke's failure class/detail
  onto the existing timeout vs failure branches (detail `timeout` -> the timeout branch).
  Do NOT touch any `claude` invocation in validate_scripts.sh (it is a recorded #1756/W4c exemption
  for a different primitive). Do NOT change vendor_invoke.sh itself unless strictly necessary; if
  you think it is, stop and say why.

ITEM 2 — static guard. Add a test (put it next to tests/framework/test_vendor_argv_sweep.py and
follow its style; read it first) that scans tracked shell and Python sources (bin/, bootstrap/,
scripts/, and anything else test_vendor_argv_sweep.py already scans) and FAILS on any exec of
`agy` or `codex` outside scripts/oversight/lib/vendor_invoke.sh. Allowed: `--version` probes in
scripts/oversight/smoke_test.sh and bootstrap/setup_clis.sh, `command -v agy/codex` and
`which` availability checks, comments, strings in echo/printf/log messages, JSON keys, and
--skip-agy/--skip-codex flag parsing. Keep the allowlist explicit (path + reason) and small, so a
new direct launch is caught rather than allowlisted by a broad pattern. Include a self-test that
proves the sweep fires on a synthetic `agy --sandbox < file` and `codex exec` line and on the old
validate_agents/validate_scripts shapes. If the sweep finds launches other than the three sites
above (e.g. in run_panel.sh, run_red_team.sh, review_self.sh, reverify_self.sh), DO NOT silently
allowlist them: list them in your report with file:line, and route them through vendor_invoke()
too only if the change is the same mechanical shape; otherwise report and stop.

ITEM 4 — scripts/automation/lib/overseer_second_review.py `_detail_token` (~line 873): add
`env_scrub_failed` to the details that map to `vendor-unavailable:<vendor>` (the vendor could not
be launched; this keeps the closed result vocabulary of TD-2357-S1a §5.6 unchanged — do NOT add a
new reason token). Update the matching mapping-table row in
docs/v0.7.0/TD-2357-S1a-overseer-second-review-runner.md §5.5 (the `binary_not_found`,
`not_executable`, `exec_failed` row). Add `env_scrub_failed` to the parametrized mapping test in
tests/automation/test_overseer_second_review.py (~line 2714).

TESTS. Add behavioural tests for the rerouted callers: with a fake `agy`/`codex` on PATH that
dumps its environment and stdin, assert that GH_TOKEN (and another scrubbed name) is ABSENT from
the vendor's environment, that the prompt arrived on stdin and NOT in argv, and that the timeout
and failure paths still produce the existing error JSON. Look at tests/oversight/test_vendor_invoke_env_scrub.py
for an existing fake-vendor harness to reuse. Tests must clean up their own temp files (the
suite enforces zero leaked temp entries).

CONSTRAINTS.
  * Run `bash scripts/framework/run_tests_inner_loop.sh > .claudetmp/2564-inner.log 2>&1` (one
    command, no chaining) and read the log; it must pass. Then
    `bash scripts/oversight/run_gates.sh --diff origin/main` after committing.
  * Use single Bash commands (no && chains, no pipes into tail); redirect long output to
    .claudetmp/ and Read it.
  * Commit (do not push) with this trailer block, one contiguous block at the end:
      Prompt-Artifact: prompts/scripts/framework/validate_agents.v2564.md
      AI-Model: claude-opus-5-5
      AI-Risk: HIGH
      Supervised-by: ScottThurlow
  * Do not edit .claude/agents/**, CLAUDE.md, AGENTS.md or contract/**.
  * Self-flag per AGENTS.md (RISK / CONFIDENCE / BLAST RADIUS) in your final report, and list
    every file changed.
```

## Bounce fix (PR #2623, F1/F2)

Two overseer second-review findings bounced PR #2623; both fixed in one follow-up commit.

F1 (agy, high) — `tests/framework/test_vendor_direct_launch_sweep.py`. The sweep blanked every
quoted string before matching, so a launch inside a double-quoted command substitution
(`result="$(codex exec < "$f")"`, backticks inside double quotes) was a false negative, and the
quote regex wrongly treated backslash as an escape inside single quotes. Replaced the regex blanking
with a small quote-aware scanner (`_blank_strings`, `_skip_single`, `_skip_double`, `_skip_paren`):
single quotes have no escapes, double quotes honour backslash, and `$( ... )` / backtick
substitutions found inside double quotes are extracted and scanned recursively as commands. Single-quoted
text stays inert apart from the existing `sh -c '...'` handling. Unterminated quotes are left unblanked
(conservative). New must-fire and must-not-fire cases pin both directions; the real-repo sweep found no
new direct launch.

F2 (codex, high, CWE-78) — `scripts/oversight/lib/vendor_invoke.sh`. `_vendor_invoke_install_trap`
interpolated the TMPDIR-derived path inside double quotes into trap source text, so a TMPDIR containing
`$(cmd)` or backticks ran `cmd` when the trap fired. The path stays baked at install time (deferring
expansion is deliberately rejected) but is now `%q`-quoted: `cleanup="rm -rf -- ${q}"`. Regression
tests in `tests/oversight/test_vendor_invoke_env_scrub.py` use hostile TMPDIR directory names (command
substitution and backtick forms), assert no canary is created, the temp dir is removed and exit is 0,
and that a pre-existing EXIT trap still runs alongside the cleanup.

## Bounce fix 2 (PR #2624, F1)

Finding 7523a41d6e59-F1 (agy, high) — `tests/framework/test_vendor_direct_launch_sweep.py`. The
`_ASSIGN` alternative in `_SHELL_LAUNCH` anchored `^` with no trailing `\s*` and omitted the keywords,
`!`, backtick, `$(` and case-arm `)` that `_START` accepts, so an indented assignment-prefixed launch
(`    GH_TOKEN=foo agy --sandbox < "$f"`) or one after a keyword (`then FOO=1 agy --sandbox`) bypassed
the guard. Change: `_ASSIGN` is now only the optional prefix group `(?:[A-Za-z_]\w*=\S*\s+)*` and is
applied after `_START` (`(?:{_START}{_ASSIGN}|{_WRAP})`), so an assignment prefix is accepted at every
command position. KNOWN STATIC LIMIT updated: an assignment value with a backslash-escaped
space (`FOO=a\ b agy`) is not matched (scope not expanded). Quoted values with spaces
(`FOO="a b" agy`, `FOO='a b' codex exec`) ARE matched, because string contents are blanked first;
an earlier draft of this note wrongly listed them as a limit and they are now pinned in must_fire.

New must-fire cases: indented `GH_TOKEN=foo agy` and tab-indented `FOO=1 codex exec`, indented
multi-assignment, `then`/`do`/`elif`/`else`/`while`/`until`/`time`/`coproc` followed by an assignment
launch, `if ! FOO=1 agy`, `! FOO=1 agy`, backtick `x=`FOO=1 codex exec < f``, `x=$( FOO=1 agy -p hi)`,
and case arm `x) FOO=1 agy -p x ;;`. New must-not-fire guards: `    REVIEWER=agy`,
`  x=1 echo agy is down`, `then FOO=agy`, `    VENDOR=codex; echo done`.

Refinement found by the real-repo sweep: a first cut with `\S*` as the assignment value made
`CODEX_OUT=$(sample_invoke_failure_json codex ...)` (scripts/run_redteam_sample.sh) a false positive,
because the value swallowed the opening `$(`. The value pattern is now `(?:[^\s(`]|\$\([^)]*\))*`
(a closed `$(...)` is allowed, an unclosed one or a backtick is not). Extra pins: `FOO=$(date) agy -p x`
must fire; `CODEX_OUT=$(helper codex "...")` and ``OUT=`helper agy -p x` `` must not. No allowlist entries added.
