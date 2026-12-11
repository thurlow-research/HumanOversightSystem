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

### r2 (2026-12-11) — batched reviewer findings at fa14f6087

The worker dispatched `coder` with this brief after code-review, security, reliability and
unit-test (round 1) all approved with non-blocking findings:

```
Step 2616 r2. Same branch, add ONE new commit on top of fa14f6087 (do not amend or squash; same
trailer block as before). No branch switching, stash or reset. git add only the files you change
(never `git add scripts tests` — untracked validation stamps live there).

1. Unit-test gaps: add .claudetmp/unit-test-2616-proposed.py verbatim as
   tests/oversight/test_vendor_invoke_codex_pin_gaps.py (fix only what is needed to make it pass
   on the code after items 2-6; report any change you make to it).
2. Header-scoped parsing (security L2, reliability note 2): in _vendor_invoke_parse_served, when
   the raw stderr contains a line that is exactly `--------`, only lines before the SECOND such
   line are header candidates (codex 0.177.0 echoes the prompt after it). With no separator lines
   (stubs), scan as today. Trim trailing spaces/tabs from a captured value before the charset check
   (code-review NIT). The model_rejected match must require the phrase on a line that starts with
   `ERROR:` (real form: `ERROR: The '<m>' model is not supported when using Codex with a ChatGPT
   account.`), or the token model_not_found anywhere outside the header-echo region — keep it
   simple: a line beginning `ERROR:` containing `model is not supported` or `model_not_found`.
3. Detail-specific summaries (reliability note 1) in second_review_failure_json, next to
   prompt_too_large: model_config_invalid -> name HOS_CODEX_MODEL / HOS_CODEX_EFFORT and say the
   run never launched; model_rejected -> the configured model was refused by codex; check the
   codex CLI version (`codex --version`; 0.160.0 cannot reach gpt-6.2-sol) and HOS_CODEX_MODEL;
   never re-run on another model; model_mismatch -> codex reported serving a different
   model/effort than requested; the review is not trusted.
4. Comment accuracy (code-review SHOULD_FIX): the append_codex_model_advisory comment must say
   what the code does — the advisory is written for every codex run including runs refused
   before launch, where requested/served are empty. Do not record the raw invalid config value.
5. Header comment (security I1): replace any claim that ~/.codex/config.toml is "never read" with
   the truth: -m and -c override config.toml's model and reasoning effort; other codex config
   (CODEX_HOME, model_provider, base_url) still applies and is not pinned by this change. The
   header reports what the CLI requested, not a server-side guarantee.
6. Tests for 2 and 3 (prompt-echo lookalike after the second separator is ignored; trailing
   space trimmed; ERROR:-anchored rejection; an echoed "model is not supported" line without
   ERROR: on an rc!=0 run is vendor_nonzero_exit; each new summary text). No new external
   commands in vendor_invoke.sh.

Then: focused tests, bash scripts/oversight/run_gates.sh --diff origin/main, and the full
bash scripts/framework/run_tests_inner_loop.sh (long timeout, or background + poll a log under
.claudetmp/). Report changes, SHA, counts, deviations.
```

### r3 (2026-12-11) — unit-test round 2 survivors at 13f0eb1ce (test-only)

```
Step 2616 r3, test-only. ONE new commit on top of 13f0eb1ce (same trailer block, AI-Risk HIGH).
Append the three tests in .claudetmp/unit-test-2616-r2-proposed.py verbatim to
tests/oversight/test_vendor_invoke_codex_pin_gaps.py (they kill M07, M08, N04c). Add a comment in
that file recording mutant N10 (removing the `[[ -n "$m" && -n "$e" ]] && break` early exit in
_vendor_invoke_parse_served) as equivalent: the -z first-match guards already prevent overwrite.
No production code changes. black/isort the file, run the focused pin tests and
bash scripts/oversight/run_gates.sh --diff origin/main. git add only the test file and this artifact.
```

### r4 (2026-12-11) — overseer bounce F1 of PR #2632 (codex CWE-20)

Supersedes item 3's "a value failing the same charset check ... is recorded as unreported" and
item 4b's sentinel comparison.

```
Fix bounce 64edb4afc590-F1. The mismatch guard used the string `unreported` as the missing-value
sentinel, but the parser also accepted `unreported` as a valid reported value, so a header saying
`model: unreported` passed. Same root cause: a header line that IS present but whose value fails
_vendor_invoke_codex_config_valid also collapsed to `unreported` and was accepted.
Required: keep a separate "reported" flag per field (model, effort), set when the header-scoped
regex matched a line. Mismatch = (field reported AND (value invalid OR value != requested)) for
either field. Not reported at all -> still accepted, recorded `unreported` (security L1 residual,
unchanged). A reported-but-invalid value becomes the fixed sentinel `<invalid>` (cannot pass the
model charset); the raw value is never copied to a global, stderr or the advisory.
HOS_CODEX_MODEL=unreported with served `model: unreported` is a match. Update the MODEL PIN and
_vendor_invoke_parse_served comments. Bash builtins only; LC_ALL=C; nocasematch untouched (#2631).
Tests: served unreported model/effort -> model_mismatch; reported-but-invalid model/effort ->
model_mismatch with no raw echo; requested unreported + served unreported -> ok; absent header ->
ok/unreported. One commit, AI-Risk HIGH trailer block.
```

### r5 (2026-12-11) — codex second-review CWE-20 empty field

```
Codex finding (medium, ~line 481): both header regexes required at least one character after the
field separator, so an explicitly empty field (a header line exactly `model:` or `model: `, or
`reasoning effort:` / `reasoning effort: `) left its seen flag unset and took the permissive
unreported path.
Required: detect each field key independently of its value, then validate the captured value even
when empty. Regex form: key followed by end of line, or by blanks then anything. `model:` followed
immediately by a non-blank character, and `models: x`, are NOT the key (unchanged). A detected key
with an empty or blank value sets the seen flag, becomes the <invalid> sentinel and forces
model_mismatch. Keep first-wins, separator scoping, CR stripping, trailing-blank trim, LC_ALL=C,
builtins only; nocasematch untouched (#2631). Update the _vendor_invoke_parse_served doc comment and
the MODEL PIN header comment.
Tests (tests/oversight/test_vendor_invoke_codex_pin_gaps.py): `model:`, `model: `, `reasoning
effort:`, `reasoning effort: ` -> model_mismatch, served <invalid>; genuinely absent fields ->
ok/unreported. They must fail against the pre-change code.
One commit (code, tests, artifact), AI-Risk HIGH trailer block, no closing keywords.
```

### r6 (2026-12-11) — human ruling: model:x is a reported value

```
Human ruling (ScottThurlow via human-proxy, #2616): a header line `model:x` (no blank after the
colon) counts as a reported value, not as absent, because a mismatch then fails closed.
Required: a line starting with exactly `model:` (followed by anything, including nothing) is the
model key; capture the remainder, strip leading blanks, then the existing trailing-blank trim and
validation apply. `model:x` -> reported `x` (mismatch if it differs from the pin); `model:` /
`model: ` stay reported, <invalid>, mismatch. Same for `reasoning effort:` (`reasoning effort:high`
-> reported `high`). `models: x`, `model : x`, ` model: x` and `Model: x` are still NOT the key;
nocasematch untouched (#2631). Keep first-wins, `--------` scoping, CR stripping, LC_ALL=C, bash
builtins only, and never copy an invalid raw value (the <invalid> sentinel). Update the
_vendor_invoke_parse_served doc comment and the MODEL PIN comment.
Tests: `model:<pin>` + pinned effort -> ok; `model:other-model` -> model_mismatch; `reasoning
effort:low` with pin high -> model_mismatch; `models: x` / ` model: x` -> unreported/ok. The old
"model:x is absent" test is rewritten to the new behaviour. New mismatch tests must fail against
the r5 code. One commit, AI-Risk HIGH trailer block, no closing keywords.
```

### r7 (2026-12-11) — security M1 (LC_ALL=C in the served-header parser) + unit-test r5 survivors

```
Security M1 (medium, CWE-20): _vendor_invoke_parse_served did not pin LC_ALL=C, unlike
_vendor_invoke_codex_config_valid and the scrub helper. Under a UTF-8 locale `.` in
`^model:(.*)$` skips an invalid multibyte byte, so a header `model:\xff` failed to match, was
treated as absent (unreported) and accepted. Required: declare `local LC_ALL=C` at the top of
the function so the key match and the value validation use byte semantics; a header value with
an invalid byte is then reported-and-invalid (<invalid>, model_mismatch). Update the function
doc comment to say so. Same for `reasoning effort:`.
Tests (tests/oversight/test_vendor_invoke_codex_pin_gaps.py): run the parse with LC_ALL set to
C.UTF-8 and en_US.UTF-8 for headers `model:\xff`, `model: \xffabc`, `reasoning effort:\xff`,
`reasoning effort: \xffabc` -> model_mismatch, served <invalid>. They must fail against
ccd435c36. Also append the unit-test round 5 killing tests: lookalike `reasoningeffort:` /
`reasoning  effort:` are not the key; several leading blanks/tabs are all stripped; a leading
\v or \f is not stripped (-> <invalid>, model_mismatch).
One commit, AI-Risk HIGH trailer block, no closing keywords.
```

### r8 (2026-12-11) — human-proxy bounce of PR #2633 (2026-12-11T11:13Z): reroute notices + ANSI labels

```
Two required changes to _vendor_invoke_parse_served.
1. A server-side model reroute is accepted as a pass today. Codex CLI 0.177.0 can print
`model rerouted: <from> -> <to>` on stderr later in the turn (after the header's second
`--------` separator). Scan the WHOLE stderr (after SGR stripping and trailing-CR strip) for a
line that STARTS with `model rerouted:`; any such line is a mismatch (fail closed, even if <to>
equals the pin). SERVED_MODEL = text after the last ` -> `, blank-trimmed, checked with
_vendor_invoke_codex_config_valid; the fixed `<invalid>` sentinel when invalid or unparsable; the
raw value is never copied anywhere. Header scoping for `model:` / `reasoning effort:` is
unchanged (prompt-echo lines after the second separator are still not header fields); the
reroute scan never breaks early. Keep `local LC_ALL=C` first, first-wins for header fields.
2. Hardening: strip ANSI SGR escapes (ESC [ digits/; m) from each line in pure bash (no
per-line subprocess) before matching, for header labels and values and the reroute scan, so a
coloured on-pin value passes and a coloured off-pin value is a mismatch. Codex launch unchanged.
Tests (tests/oversight/test_vendor_invoke_codex_pin_gaps.py): reroute after the header -> mismatch,
SERVED_MODEL == target; invalid target -> <invalid>, raw not echoed; reroute before the second
separator; `model rerouted:` not at line start -> no false fail; coloured off-pin labels ->
model_mismatch; coloured on-pin labels -> ok; coloured reroute -> mismatch.
One commit, AI-Risk HIGH trailer block, no closing keywords.
```

### r9 (2026-12-11) — security-reviewer M1 + reliability-reviewer finding + unit-test round 7 proposals

```
Security M1 (medium, CWE-407/400) and the reliability finding (same issue): the SGR-strip
loop in _vendor_invoke_parse_served removed one escape per iteration with a regex match plus a
whole-line substitution, O(n^2) on a line with many ESC[...m sequences. Since r8 the parse scans
the echoed prompt (untrusted PR diff / file content) and runs AFTER with_timeout, so it is
unbounded (20,000 sequences on one 80 KB line took 8.3 s). Make the cost linear/bounded with no
new fail-open path:
- Only strip/match lines that can matter: header-region lines (before the second `--------`)
  and lines containing `rerouted` (linear glob test). Other post-header lines are skipped.
- Cap the strip at 32 iterations. If escapes remain, fail CLOSED: any header line sets the
  mismatch flag (no raw text copied); a post-header `rerouted` line is a reroute with served
  model `<invalid>`. Never accept on cap exhaustion. Document the rule in the comment block.
- Everything else identical: LC_ALL=C first, CR stripped before SGR, header scoping and
  first-wins, anchored reroute match, target after the last ` -> `, charset check, `<invalid>`
  sentinel, no raw copy.
Implementation note found while timing a 1 MiB line: `${line%$'\r'}` was itself super-linear
(4.3 s on 1 MiB); replaced by a glob test plus substring removal of one trailing CR.
Tests (tests/oversight/test_vendor_invoke_codex_pin_gaps.py): append the unit-test r8 proposals
verbatim (12 tests); add 50,000-escape post-header line (ok, <5 s); same density with a
`rerouted` line (model_mismatch, <5 s); header line beyond the cap (mismatch) and at the cap
(still read); post-header `rerouted` not at line start (no false fail). Large stderr goes
through a STUB_STDERR_FILE stub hook (env vars are capped at 128 KiB).
One commit, AI-Risk HIGH trailer block, no closing keywords.
```

### r10 (2026-12-11) — unit-test round 8 (test-only)

Unit-test round 8 added 16 mutant-killer tests (the 33-escape cap boundary, per-line counter
resets, skip-glob specificity, all-trailing-CR). Test-only; no behaviour change to
scripts/oversight/lib/vendor_invoke.sh.

### r11 (2026-12-11) — human-proxy substitute review send-back (PR #2633, 13:07Z, head 00f7846d8)

```
Two required fixes, both verified by the human-proxy by sourcing vendor_invoke.sh at 00f7846d8:

1. Reroute-target extraction is quadratic (CWE-407). `rr="${line##* -> }"` runs on any post-header
   line starting with `model rerouted:`; the echoed prompt is untrusted and the parse runs after
   with_timeout. 128,000 bytes after `model rerouted: a -> ` took 7.2 s (x4 per doubling).
   Fix: extraction must be linear. A reroute line longer than a small fixed bound (512 bytes) is a
   reroute with served model `<invalid>` and is NOT expanded; otherwise take the text after the
   last ` -> ` (bounded line, so any expansion is cheap). Mismatch is still always set.
   Test: a 1 MiB `model rerouted: a -> xxxx...` line after an on-pin header finishes within a
   stated bound (same style as the r9 timing tests) and gives model_mismatch / <invalid>.

2. Colour escapes can still produce a false pass.
   (a) Colon-form SGR (`\e[38:2::255:0:0m`) is not matched by `\e\[[0-9;]*m`, so a coloured
       `model:` label reads as unreported and is accepted. Fix: SGR parameter class `[0-9;:]*`.
   (b) An escape inside the word `rerouted` after the header (`model rerout\e[31med\e[0m: a -> x`)
       skips the `*rerouted*` pre-check. Fix at the source: launch codex with NO_COLOR=1 and with
       FORCE_COLOR and CLICOLOR_FORCE removed from its environment (codex only; env -u / NAME=VAL
       on the existing `env` invocation; agy unchanged). Update the residual note in the comment
       block accordingly (the source no longer colours; the parser still fails closed on what it
       can see).
   Tests: each of the two inputs above gives model_mismatch [for (b), assert the launch env
   instead if the parser alone cannot see it — the stub must record its env: NO_COLOR=1 present,
   FORCE_COLOR/CLICOLOR_FORCE absent even when set in the caller's env]; a test asserting the
   codex launch environment; agy launch env unchanged.
Everything else identical: LC_ALL=C, CR strip, SGR cap 32 with fail-closed, header scoping,
first-wins, anchored reroute match, charset check, `<invalid>` sentinel, no raw copy.
Not in scope: NUL bytes (#2631 item 6), structured output channel (follow-up), L1/L2 (#2631).
One commit, AI-Risk HIGH trailer block, no closing keywords.
```
