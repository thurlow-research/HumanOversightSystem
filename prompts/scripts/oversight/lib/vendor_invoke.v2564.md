# Prompt Artifact — scripts/oversight/lib/vendor_invoke.sh (#2564 S2: scrub-policy extension and names-only listing)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/lib/vendor_invoke.sh` (credential-scrub policy and listing), `tests/oversight/test_vendor_invoke_env_scrub.py` |
| **Description** | #2564 items 3, 7, 8 and 9 (S2). Items 1, 2 and 4 landed in S1 (PR #2625); items 5 and 6 are out of scope while HOS is Linux-only (#2541). Policy ruled by the architect in ADR-1683 §6 (D-8 to D-11, 2026-12-10), which only adds scrub names and refusal paths to ScottThurlow's 2026-11-24 ruling A. |
| **Date** | 2026-12-10 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (credential handling on the unsandboxed second-review path) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2564 slice S2 (items 3, 7, 8, 9). Branch
worker-2564-vendor-scrub-s2-names-only-policy-261210233501-1101980 is checked out, cut from
origin/main. Do not switch branches, stash, or checkout other refs.

Read first:
- bash bootstrap/query_issues.sh --app worker --issue 2564 --full
- docs/v0.7.0/ADR-1683-vendor-invocation-stdin.md §6 (D-8..D-11) — the binding ruling. Implement
  exactly what it says; if anything in it is wrong or unimplementable, STOP and report rather than
  deviating.
- scripts/oversight/lib/vendor_invoke.sh (header ~66-106; _VENDOR_INVOKE_CORE_SCRUB;
  _vendor_invoke_is_core; _vendor_invoke_matches_pattern; _vendor_invoke_scrub_names[_impl]).
- tests/oversight/test_vendor_invoke_env_scrub.py (harness style to reuse).

Implement:
1. D-8: add GIT_CONFIG_COUNT, GIT_CONFIG_PARAMETERS, GIT_ASKPASS, SSH_ASKPASS, SSH_AUTH_SOCK to
   _VENDOR_INVOKE_CORE_SCRUB (exact). Add case-insensitive step-3 patterns GIT_CONFIG_KEY_*,
   GIT_CONFIG_VALUE_*. Do NOT scrub GIT_CONFIG_GLOBAL / GIT_CONFIG_SYSTEM / GIT_CONFIG_NOSYSTEM.
2. D-10: add step-3 patterns *_ACCESS_KEY_ID, *_PAT, *DATABASE_URL, NPM_CONFIG_* names that
   contain _AUTH, and BASH_FUNC_*. No blanket *_URL, no blanket NPM_CONFIG_*. Allowlist unchanged.
3. D-9: names-only listing. Replace the `env -0 > "$listing"` write with exactly
   `env -0 2>/dev/null | LC_ALL=C sed -z -e '/=/!Q 3' -e 's/=.*//' > "$listing"`, capture
   PIPESTATUS into a local array on the very next statement, refuse (return 1, file removed) if
   either status is non-zero, the file is missing/empty, any name is empty, or the last record is
   unterminated. The listing file must never contain a value byte. Keep 0600-in-0700 and removal
   on every path. Watch `set -e`/`pipefail` interactions with callers that source this library.
4. Update the header policy text (~66-106) so it matches the new policy and listing exactly, citing
   #2564 S2 / ADR-1683 D-8..D-10.
5. D-11 tests in tests/oversight/test_vendor_invoke_env_scrub.py (tmp_path only; zero leaked temp):
   - every new scrubbed name reaches no vendor (name or sentinel value), including lowercase
     variants for the pattern names and a BASH_FUNC_x%% exported function;
   - GIT_CONFIG_GLOBAL, HTTPS_PROXY, NPM_CONFIG_CACHE and all five allowlist names DO reach the
     vendor unchanged;
   - nocasematch restore pins: caller OFF stays OFF after vendor_invoke and after a direct
     _vendor_invoke_scrub_names; _vendor_invoke_is_core called directly is exact/case-sensitive
     under caller nocasematch ON and OFF and restores it;
   - D-9 refusals (env_scrub_failed, vendor never started): env failure, sed failure, an entry
     with no '=', an empty name, an unterminated record (use PATH-shimmed fake env/sed as needed);
   - the listing never holds a value byte: a multi-line value containing a non-UTF-8 byte, run
     under a UTF-8 locale; capture the listing (e.g. shim rm or inspect via a hook) and assert no
     sentinel bytes.
6. Run: scripts/oversight/.venv/bin/python -m pytest tests/oversight/test_vendor_invoke_env_scrub.py
   tests/oversight/test_second_review_vendor_invoke.py tests/framework/test_vendor_argv_sweep.py
   tests/framework/test_vendor_direct_launch_sweep.py -q, plus shellcheck on vendor_invoke.sh.
7. Commit (do not push) with this trailer block, one contiguous block after a blank line:
   Prompt-Artifact: prompts/scripts/oversight/lib/vendor_invoke.v2564.md
   AI-Model: claude-opus-5-5
   AI-Risk: HIGH
   Supervised-by: ScottThurlow
   Self-flag per AGENTS.md in your report.

Out of scope: bin/lib/git-credentials.sh, validate_agents.sh/validate_scripts.sh (#2622),
overseer_second_review.py, macOS/Bash 3.2 (items 5, 6).
```
