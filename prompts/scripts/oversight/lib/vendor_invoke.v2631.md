# Prompt Artifact — scripts/oversight/lib/vendor_invoke.sh (#2631 S1: codex pin hardening)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/lib/vendor_invoke.sh` (codex config/served-value validation, nocasematch isolation, model_rejected regex, NUL handling, stderr-tail sanitising), tests under `tests/oversight/` |
| **Description** | #2631 slice S1: the self-contained `vendor_invoke.sh` items from the #2616 second-review follow-ups — item 2 (credential-shaped model values, CWE-532), item 3 + addendum CWE-178 (`nocasematch` leaking into the pin checks), item 4 (`[[:space:]]` spanning newlines), item 6 (NUL bytes dropped before the served-header parse, CWE-158), item 7 (malformed header values reaching the stderr tail, CWE-532). Out of scope, for later slices: item 1 (cached-approval record key; needs a TD-2357/ADR-2542 schema decision), item 5 and the r9/r11 reroute-from-echo variants (need the prompt-echo boundary), item 8 (advisory sidecar in `run_second_review.sh`), and the human-proxy nits. |
| **Date** | 2026-12-12 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (vendor launch primitive used by every second review, panel and red-team run) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2631 slice S1. Branch worker-2631-codex-pin-hardening-s1-261212083501-1152982 is checked
out, cut from origin/main. Do not switch branches, stash, or check out other refs; for an old copy
of a file use `git show <rev>:<path> > /tmp/claude/<name>`.

Read first:
- bash bootstrap/query_issues.sh --app worker --issue 2631 --full and
  bash bootstrap/query_issues.sh --app worker --comments 2631 (items 1-8 plus addenda).
- scripts/oversight/lib/vendor_invoke.sh (whole file; header, _vendor_invoke_process_stderr ~315,
  the nocasematch save/restore pattern in _vendor_invoke_is_core / _vendor_invoke_scrub_names,
  _vendor_invoke_codex_config_valid ~455, _vendor_invoke_parse_served ~502, vendor_invoke ~600).
- tests/oversight/test_vendor_invoke_codex_pin.py and test_vendor_invoke_codex_pin_gaps.py (fixture
  and stub conventions to reuse).

Scope — ONLY these items, all in vendor_invoke.sh:

A. Item 2 (CWE-532): a model value that is credential-shaped is invalid. Define the credential
   pattern list ONCE (the same patterns _vendor_invoke_process_stderr redacts: gh[pousr]_...,
   github_pat_..., sk-..., AKIA..., the JWT-shaped ey... form) and use that single definition both
   for the redaction and for the new check, so the two cannot drift. Apply the check inside the
   model branch of _vendor_invoke_codex_config_valid, so that (a) a credential-shaped
   HOS_CODEX_MODEL is refused before launch with model_config_invalid (existing class/detail/
   message; the message must NOT echo the value), and (b) a credential-shaped served model or
   reroute target becomes the `<invalid>` sentinel (mismatch). The advisory in run_second_review.sh
   and the model_mismatch stderr line then never carry it; do not edit run_second_review.sh.
B. Item 3 + CWE-178: every [[ =~ ]], [[ == ]] and [[ != ]] comparison, and every `case`, on the
   codex pin path must be case-sensitive whatever the caller's `nocasematch` is, with the caller's
   state restored on every return path. Reuse the existing save/clear/restore pattern (wrapper +
   _impl, as _vendor_invoke_scrub_names does). Cover vendor_invoke itself (one wrapper around the
   whole function is acceptable), _vendor_invoke_codex_config_valid and _vendor_invoke_parse_served
   (both can be called directly). _vendor_invoke_matches_pattern deliberately enables nocasematch
   and must keep working.
C. Item 4: the model_rejected condition uses [[:blank:]]+ instead of [[:space:]]+ so it cannot span
   a line break.
D. Item 6 (CWE-158): command substitution drops NUL bytes. Before the served-header parse, detect
   whether the codex stderr file contains a NUL byte; if it does, the served model and effort are
   both `<invalid>` and the mismatch flag is set (fail closed). Read raw_stderr without bash's
   "ignored null byte" warning. Use only external commands the library already uses (tr, wc, od,
   tail, sed, grep, cat, mktemp) — a new command breaks the stub-PATH binary lists in several
   test harnesses. agy behaviour is unchanged.
E. Item 7 (CWE-532, pre-existing): VENDOR_INVOKE_STDERR must not carry a malformed model / effort
   header value on any exit path (nonzero exit, empty_output, model_rejected, ...). For codex only,
   before the tail is joined into one line, replace the value of any `model:` / `reasoning effort:`
   key line (same key detection as the parser) whose value fails validation with `<invalid>`.
   Valid values stay as they are. agy tails are unchanged.

Constraints:
- Bash builtins plus already-used commands only; LC_ALL=C where byte semantics matter.
- Never copy a raw invalid value anywhere (globals, stderr, tail).
- Update the header comments for every changed behaviour (they are the spec readers use).
- Tests: add tests/oversight/test_vendor_invoke_codex_pin_hardening.py covering each item's
  acceptance from the issue: token-shaped HOS_CODEX_MODEL refused and absent from all output;
  token-shaped served model/reroute -> <invalid> + model_mismatch; HOS_CODEX_EFFORT=High and a
  case-variant served model under `shopt -s nocasematch` both rejected, and the caller's
  nocasematch state restored (on and off); a two-line `ERROR:` fixture (`model` / `is not
  supported` split across lines) -> vendor_nonzero_exit; NUL-in-model and NUL-in-effort fixtures
  -> model_mismatch; nonzero-exit and empty-stdout fixtures with a malformed header value whose
  raw text is absent from VENDOR_INVOKE_STDERR. Existing tests must still pass.
- Run: python3 -m pytest tests/oversight/test_vendor_invoke_codex_pin*.py
  tests/oversight/test_vendor_invoke_env_scrub.py tests/oversight/test_second_review_vendor_invoke.py
  tests/framework/test_vendor_argv_sweep.py -q, plus shellcheck on vendor_invoke.sh.
- Commit (do not push) with this trailer block, one contiguous block after a blank line:
    Prompt-Artifact: prompts/scripts/oversight/lib/vendor_invoke.v2631.md
    AI-Model: claude-opus-5-5
    AI-Risk: HIGH
    Supervised-by: ScottThurlow
- End with the AGENTS.md self-flag (RISK / CONFIDENCE / BLAST RADIUS).
```

## Iterations

(Appended as review rounds occur.)
