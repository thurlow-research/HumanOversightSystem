# Prompt Artifact — scripts/oversight/lib/vendor_invoke.sh (#2616: pin the Codex model and reasoning effort)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/lib/vendor_invoke.sh` (codex base command, model pin, served-model record, model-rejection classification), `scripts/run_second_review.sh` (codex model advisory block), `scripts/automation/lib/overseer_second_review.py` (`_detail_token` mapping), tests under `tests/oversight/` |
| **Description** | #2616 minimal fix, as scoped by ScottThurlow's rulings on the issue (2026-12-10 "Pin. ABSOLUTELY!"; 2026-12-11 ~02:10Z: default `gpt-6.2-sol`, effort `high`, one setting with env override, fail loudly, never fall back to the CLI default). The per-agent settings file (#2372) later becomes the source of these values. agy pinning is out of scope for this fix. |
| **Date** | 2026-12-11 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (vendor launch primitive used by every second review, panel and red-team run) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2616 (critical): HOS never pins the Codex model or reasoning effort. Branch
worker-2616-pin-codex-model-effort-261211032001-3622743 is checked out, cut from origin/main.
Do not switch branches, stash, or check out other refs.

Read first:
- bash bootstrap/query_issues.sh --app worker --issue 2616 --full, and
  bash bootstrap/query_issues.sh --app worker --comments 2616 (the rulings; the LAST comments win:
  default model gpt-6.2-sol, effort high).
- scripts/oversight/lib/vendor_invoke.sh (whole file; vendor_invoke() is the only agy/codex launch
  site in the repo, enforced by tests/framework/test_vendor_direct_launch_sweep.py or similar).
- scripts/run_second_review.sh run_codex_review() (~983-1098) and the section assembly (~1100-1195),
  including append_consumption_advisory and the AGY_CONSUMPTION_FILE pattern (run_codex_review runs
  in a $(...) subshell, so it must hand data out through a file whose path is chosen outside).
- scripts/automation/lib/overseer_second_review.py _detail_token (~873).

Verified codex 0.177.0 behaviour on this host (2026-12-11, worker):
- `codex exec -m gpt-6.2-sol -c model_reasoning_effort=high` with the prompt on stdin: rc 0. Its
  STDERR carries a session header with the lines `model: gpt-6.2-sol` and `reasoning effort: high`
  (exact form "<key>: <value>", one per line, between two `--------` lines).
- With an unknown model: rc 1, stdout empty, stderr contains
  `ERROR: The 'gpt-nonexistent-model' model is not supported when using Codex with a ChatGPT account.`
  (The issue also quotes a 400 `model_not_found` form from older CLIs.)

Implement:
1. Pin. In vendor_invoke.sh the codex base command becomes
   `codex exec -m <model> -c model_reasoning_effort=<effort>` on EVERY codex launch. Values:
   model = HOS_CODEX_MODEL if set, else the in-code default gpt-6.2-sol; effort = HOS_CODEX_EFFORT
   if set, else high. Use the `${VAR-default}` form so an exported-but-EMPTY value is not replaced
   by the default. Define the two defaults as named constants in ONE place, documented in the
   header as the single source until #2372's per-agent settings file takes over. Never read
   ~/.codex/config.toml; never omit the flags.
2. Fail closed on bad config. Before launching (the binary is never started), validate: model
   non-empty, <=128 bytes, matches ^[A-Za-z0-9][A-Za-z0-9._:-]*$; effort non-empty, <=32 bytes,
   matches ^[a-z]+$ (do not hardcode the level list; the server validates levels). On failure:
   class harness, detail model_config_invalid, a clear stderr line naming the variable, return 1.
   Use bash [[ =~ ]] only — add NO new external commands (several test harnesses build stub PATHs
   from fixed binary lists; a new command breaks them, see #2564 S2).
3. Record what ran. vendor_invoke sets four new public globals on every call:
   VENDOR_INVOKE_MODEL / VENDOR_INVOKE_EFFORT (requested; "" for agy) and
   VENDOR_INVOKE_SERVED_MODEL / VENDOR_INVOKE_SERVED_EFFORT (parsed from the RAW stderr header with
   bash regex: first `^model: (.+)$` and `^reasoning effort: (.+)$` lines; a value failing the same
   charset check, or absent, is recorded as "unreported"; "" for agy). Document them in the
   header's output-contract list and the function comment.
4. Fail loudly, never accept a substitute.
   a. rc != 0 and the raw stderr says the model is not supported / model_not_found -> class vendor,
      detail model_rejected (checked before the generic vendor_nonzero_exit branch, after timeout
      and arg_parse_failed). The redacted stderr tail must still carry the server's message.
   b. rc == 0 with output, but a served value was parsed and differs from the requested one ->
      class vendor, detail model_mismatch, return 1 (a silent substitute is a failure). An
      "unreported" served value is NOT a failure (stub binaries and future header changes), but
      it is recorded as such.
5. Second-review record. In run_second_review.sh, every codex run (worker and authority mode,
   fallback and reserve, success and failure) appends a verdict-inert advisory block after the
   codex section, following append_consumption_advisory's rules exactly: heading
   `## [ADVISORY] Codex model (#2616)`, a PLAIN ``` fence (never ```json), one JSON object with
   keys vendor, requested_model, requested_effort, served_model, served_effort, and NEVER the keys
   verdict/findings/attacks/error. Hand the values out of the run_codex_review subshell through a
   vendor_invoke_tmpfile whose path is created before the call (as AGY_CONSUMPTION_FILE is). Build
   the JSON with python3 json.dumps (values come from stderr), not string concatenation.
6. Overseer mapping. In overseer_second_review.py _detail_token, model_config_invalid maps to
   vendor-unavailable:<vendor>; model_rejected and model_mismatch map to a new token
   vendor-model:<vendor>. Check every consumer of these tokens (grep "vendor-unavailable" and
   "vendor-error" across scripts/ and tests/) and confirm a new token is handled fail-closed; if
   any consumer whitelists tokens, map both to vendor-error:<vendor> instead and say so.
7. Tests (pytest, reuse the existing stub-binary harness style in tests/oversight/):
   - the launched codex argv carries `-m gpt-6.2-sol -c model_reasoning_effort=high` by default,
     and the env overrides when set; agy argv is unchanged;
   - empty / malformed HOS_CODEX_MODEL or HOS_CODEX_EFFORT refuses with model_config_invalid and
     the stub is never executed;
   - served header parsed into the globals; mismatch -> model_mismatch, rc 1; absent header ->
     "unreported" and still ok;
   - a stub printing the 0.177.0 rejection line and exiting 1 -> model_rejected, stderr tail keeps
     the message;
   - the second-review advisory block appears with the right values and no verdict keys, and the
     aggregate verdict is unchanged by it;
   - _detail_token mappings.
   Any existing test that asserts the exact codex argv must be updated, not deleted.
8. Header comment in vendor_invoke.sh: a "MODEL PIN (#2616)" paragraph stating the default, the
   env overrides, the fail-closed rules, and that #2372 later becomes the source.

Commit trailers on every commit (one contiguous trailer block, no blank line inside it):
Prompt-Artifact: prompts/scripts/oversight/lib/vendor_invoke.v2616.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow

Then run: the focused tests; bash scripts/oversight/run_gates.sh --diff origin/main; and the full
bash scripts/framework/run_tests_inner_loop.sh (all must pass; report counts). Report what you
changed, every deviation from this brief, and any consumer of the detail tokens you found.
```

## Revisions

(none yet)
