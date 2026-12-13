# Prompt Artifact — scripts/oversight/lib/vendor_invoke.sh (#2631 S1: codex pin hardening)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/lib/vendor_invoke.sh` (codex config/served-value validation, nocasematch isolation, model_rejected regex, NUL handling, stderr-tail sanitising), tests under `tests/oversight/` |
| **Description** | #2631 slice S1: the self-contained `vendor_invoke.sh` items from the #2616 second-review follow-ups — item 2 (credential-shaped model values, CWE-532), item 3 + addendum CWE-178 (`nocasematch` leaking into the pin checks), item 4 (`[[:space:]]` spanning newlines), item 6 (NUL bytes dropped before the served-header parse, CWE-158), item 7 (malformed header values reaching the stderr tail, CWE-532), and, folded in under ruling C, items 9 (SGR-split credentials on reroute lines / ESC bytes in the tail, CWE-532) and 10 (codex stderr byte cap, CWE-770; raised to 16 MiB in r8 under ruling A), plus, under ruling B (r7), the fail-closed `stderr_incomplete` detail for an incomplete codex stderr capture (reader killed at the reap deadline, capture write failure, no trusted reader pid; CWE-754/252) and item 18 (the shared reroute-target out-variable is function-scoped and non-exported, CWE-532). Out of scope, for later slices: item 1 (cached-approval record key; needs a TD-2357/ADR-2542 schema decision), item 5 and the r9/r11 reroute-from-echo variants (need the prompt-echo boundary), item 8 (advisory sidecar in `run_second_review.sh`), and the human-proxy nits. |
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

### Round 6 (ruling C, items 9+10)

Brief, verbatim:

> Issue #2631 slice S1, round 6 (the ONE extra code-review round ScottThurlow granted under ruling C,
> #2631 comment 18:46Z / PR #2649 18:44Z). Branch worker-2631-codex-pin-s1-ruling-c-261212185001-3575508
> is checked out (head 94591560f). Do not switch branches, stash, or check out other refs; for an old
> copy of a file use `git show <rev>:<path> > /tmp/claude/<name>`.
>
> Scope: fold #2631 items 9 and 10 into S1. Nothing else. Read them in
> .claudetmp/2631-comments.txt (addendum at 09:43Z) and the overseer bounce F1 on PR #2649.
>
> Item 9 (CWE-532): a credential split by SGR escapes on a `model rerouted: a -> X` line survives the
> tail redaction, and ESC bytes on a valid key line survive into the tail. Fix in
> _vendor_invoke_sanitize_header_lines (scripts/oversight/lib/vendor_invoke.sh ~360), codex path only:
>   a) emit the SGR-stripped text of EVERY line (not the raw line), so the later redaction in
>      _vendor_invoke_process_stderr sees rejoined tokens; a line over _VENDOR_INVOKE_SGR_CAP stays
>      replaced whole by `<invalid>` as today;
>   b) a `model rerouted:` line: validate the reroute target exactly the way _vendor_invoke_parse_served
>      does (same extraction, same _VENDOR_INVOKE_REROUTE_MAX length bound, same
>      _vendor_invoke_codex_config_valid / credential check — reuse the parser's helper, do not
>      re-implement it; factor a shared helper if needed), and print the target as `<invalid>` when it
>      fails; in `force` (NUL) mode every reroute target is `<invalid>`. Keep cost linear.
> Item 10 (CWE-770): codex stderr has no byte cap, and the S1 snapshot (`tail -c +1` ~line 872) copies
> it unbounded after the timeout. Fix, codex path only (agy launch and read stay byte-for-byte as now):
>   a) cap the stderr written to disk DURING capture at a new constant _VENDOR_INVOKE_STDERR_CAP
>      (1 MiB), e.g. by piping the vendor's stderr through `head -c $((CAP+1))` into the file while
>      keeping the vendor's own exit status in VENDOR_INVOKE_RC (PIPESTATUS, not the pipeline status),
>      and keeping stdout handling and with_timeout semantics unchanged;
>   b) bound the snapshot copy the same way (`head -c $((CAP+1))`, not `tail -c +1`);
>   c) overflow (more than CAP bytes seen) fails closed: served model/effort `<invalid>`, mismatch set,
>      and a distinct, documented detail/marker so the operator can tell overflow from a vendor fault;
>      choose the minimal shape consistent with how stderr_nul already fails closed. Document any
>      residual (e.g. a vendor killed by SIGPIPE after the cap) in the header comment.
> Tests: add to tests/oversight/test_vendor_invoke_codex_pin_hardening.py, reusing its stub
> conventions: an SGR-split credential on a reroute line is absent from VENDOR_INVOKE_STDERR; ESC bytes
> on a valid key line are absent; an invalid reroute target prints `<invalid>`, a valid one is kept;
> stderr over the cap fails closed with the overflow marker and the on-disk file never exceeds CAP+1;
> stderr exactly at the cap is accepted; vendor rc is preserved through the capture pipe (e.g. rc 2
> arg-parse and rc 124 still classify as before); agy unchanged. Existing tests must still pass.
> Run: python3 -m pytest tests/oversight/test_vendor_invoke_codex_pin*.py
>   tests/oversight/test_vendor_invoke_env_scrub.py tests/oversight/test_second_review_vendor_invoke.py
>   tests/framework/test_vendor_argv_sweep.py -q, plus shellcheck on vendor_invoke.sh.
> Also add a "## Iterations" entry "Round 6 (ruling C, items 9+10)" to
> prompts/scripts/oversight/lib/vendor_invoke.v2631.md quoting this brief verbatim (the worker has
> saved it at /tmp/claude/2631-r6-brief.md), and update the artifact's Description line to say items 9
> and 10 are now in S1.
> Commit (do not push) ONE commit, subject `fix(#2631): cap codex stderr and redact SGR-split reroute
> targets (S1, ruling C)`, with one contiguous trailer block after a blank line:
>     Prompt-Artifact: prompts/scripts/oversight/lib/vendor_invoke.v2631.md
>     AI-Model: claude-opus-5-5
>     AI-Risk: HIGH
>     Supervised-by: ScottThurlow
> Do not use closing keywords (closes/fixes/resolves #N) in the message.
> End with the AGENTS.md self-flag (RISK / CONFIDENCE / BLAST RADIUS).


### Round 7 (ruling B, stderr_incomplete + item 18)

Brief, verbatim:

> #2631 S1, round 7 (ruling B, ScottThurlow 2026-12-13T08:57Z: lift the code-review, security and
> unit-test caps for ONE more round; fold in the HIGH fix plus item 18; items 19-22 stay leftovers).
> Tier HIGH. Branch worker-2631-codex-pin-s1-b-261213183501-4136070 (already checked out; head is a
> merge of origin/main into 8ae289538). Codex path of scripts/oversight/lib/vendor_invoke.sh only;
> the agy launch and read stay byte-for-byte unchanged.
>
> HIGH (both second-review vendors, report .claudetmp/second-review/step2631-20261213T083840.md):
> partial codex stderr can pass the model pin with no failure state.
>   1) Reader deadline (CWE-754): the reap loop (~lines 922-940) kills a reader still alive after
>      _VENDOR_INVOKE_STDERR_REAP_POLLS and then "uses whatever the bounded file holds". A
>      descendant holding stderr open can push a late `model rerouted:` line past the deadline and
>      the earlier matching header is accepted.
>   2) Capture write failure (CWE-252/754): the exit status of `head -c CAP+1 > "$stderr_file"`
>      inside the process substitution (~line 915) is discarded; ENOSPC/EDQUOT leaves the file
>      empty or truncated, the parser returns `unreported`, and the call ends class=ok.
> Fix (small, local, fail closed):
>   a) The reader writes a capture-complete marker (a separate mktemp file in
>      $_VENDOR_INVOKE_TMPDIR created before launch, removed on every path afterwards) ONLY when
>      `head` exits 0, before the drain. Capture is complete only if the marker exists after the
>      bounded wait. Record when the reap loop had to kill the reader. Marker absent, reader killed,
>      or no trusted reader pid (bash < 4.4 path: rd empty, so no wait) => stderr incomplete.
>      Exception: when head read CAP+1 bytes (overflow) the existing stderr_overflow classification
>      keeps precedence (overflow already fails closed); a reader killed only during the drain after
>      a complete under-cap head cannot happen (head reaching EOF means the drain sees EOF) — say so
>      in a comment only if true.
>   b) Incomplete stderr fails closed exactly the way NUL/overflow already do: served model/effort
>      `<invalid>`, mismatch set; on the rc==0 / non-empty-stdout path the result is class vendor,
>      a NEW distinct detail `stderr_incomplete` (documented in the detail list in the
>      vendor_invoke header comment, next to stderr_overflow), with an operator message; on other
>      codex exit paths mark VENDOR_INVOKE_STDERR the same way overflow is marked (a
>      `[stderr_incomplete] ` prefix), keeping the existing precedence rc 126/127/124/arg-parse/
>      model_rejected/nonzero/empty_output > stderr_overflow > stderr_incomplete > model_mismatch.
>   c) Update the header comment (~lines 778-787): the current text "a reader still alive then ...
>      is killed and the bounded file as written so far is used, which is NOT an overflow" becomes
>      the fail-closed behaviour; the residual "bytes a killed reader had not yet written are lost"
>      is now a failure, not silent. Note that on bash < 4.4 every codex call now fails closed as
>      stderr_incomplete (the repo is Linux/bash 5 only) — or, if you find a cleaner equivalent,
>      explain it.
> Item 18 (CWE-532, Codex medium): _vendor_invoke_reroute_target (~664-672) assigns the RAW
>   target to the global _VENDOR_INVOKE_RR_TARGET before validation; if a caller's environment had
>   exported that name, the value keeps its export attribute and reaches child processes. Fix: make
>   the variable non-exported/function-scoped for its callers (e.g. each caller declares
>   `local _VENDOR_INVOKE_RR_TARGET=""` before calling, or a nameref/printf -v out-parameter), for
>   BOTH callers (_vendor_invoke_parse_served_impl ~711 and the sanitizer ~396). Keep the single
>   shared extraction.
> Do NOT fix items 19-22 (non-SGR controls, /proc reap redesign, 500-byte prefix overrun, tr LC_ALL);
> they stay leftovers. Do NOT weaken any existing refusal (NUL, overflow, SGR cap, reroute
> validation, credential checks, the pre-`$!` guard, the bounded snapshot).
> Tests: add to tests/oversight/test_vendor_invoke_codex_pin_hardening.py, reusing its stub
> conventions: (i) a stub whose descendant holds stderr open past the reap deadline and then writes
> a late `model rerouted:` line => class vendor, detail stderr_incomplete, served `<invalid>`, never
> ok; (ii) a capture write failure (e.g. stderr_file made unwritable / a failing head shim on PATH,
> whichever the existing stub conventions support deterministically) => stderr_incomplete; (iii) a
> normal stub still ends ok and leaves no marker/temp files behind; (iv) overflow still reports
> stderr_overflow, not stderr_incomplete; (v) a non-zero rc with incomplete stderr keeps its rc
> detail and carries the `[stderr_incomplete] ` prefix; (vi) item 18: with
> _VENDOR_INVOKE_RR_TARGET exported in the caller's environment, a child launched after parsing a
> reroute line does not see the raw target (and the caller's global is unchanged). Keep tests fast
> (shrink REAP_POLLS via the existing override convention if there is one).
> Run: python3 -m pytest tests/oversight/test_vendor_invoke_codex_pin*.py
>   tests/oversight/test_vendor_invoke_env_scrub.py tests/oversight/test_second_review_vendor_invoke.py
>   tests/framework/test_vendor_argv_sweep.py -q, plus shellcheck on vendor_invoke.sh. Grep tests/
>   for any stub-PATH required-binaries list (_REQUIRED_BINS) if you introduce a new external
>   command.
> Also add a "## Iterations" entry "Round 7 (ruling B, stderr_incomplete + item 18)" to
> prompts/scripts/oversight/lib/vendor_invoke.v2631.md quoting this brief verbatim (saved at
> /tmp/claude/2631-r7-brief.md), and update the artifact's Description line to mention the
> stderr_incomplete fail-closed and item 18.
> Commit (do not push) ONE commit, subject `fix(#2631): fail closed on incomplete codex stderr
> capture; scope the reroute target (S1, ruling B)`, body noting it replaces bounced PR #2649, with
> one contiguous trailer block after a blank line:
>     Prompt-Artifact: prompts/scripts/oversight/lib/vendor_invoke.v2631.md
>     AI-Model: claude-opus-5-5
>     AI-Risk: HIGH
>     Supervised-by: ScottThurlow
> Do not use closing keywords (closes/fixes/resolves #N) in the message. Never run git stash,
> git checkout, or git reset. End with the AGENTS.md self-flag (RISK / CONFIDENCE / BLAST RADIUS).

### Round 8 (ruling A, 16 MiB stderr cap + agy lows)

Brief, verbatim:

> #2631 S1 round 8 — ScottThurlow ruling A (2026-12-13T19:36Z on #2631). Branch
> worker-2631-codex-pin-s1-a-261213195001-1071195 (head da650329f, already on origin/main 932d7f264).
> Do NOT redesign anything; this is a three-item, local change in scripts/oversight/lib/vendor_invoke.sh.
>
> Why: S1's final two-vendor second review (report .claudetmp/second-review/step2631-20261213T192555.md)
> ran this branch's vendor_invoke.sh; codex exited 0 on a 102 KB prompt but wrote > 1 MiB of stderr, so
> the item-10 cap (_VENDOR_INVOKE_STDERR_CAP=1048576, ~line 658) failed it closed as stderr_overflow and
> its review was discarded. The 1 MiB cap is too low for real codex runs.
>
> 1. Raise _VENDOR_INVOKE_STDERR_CAP to 16777216 (16 MiB). Keep the CWE-770 bound and every existing
>    fail-closed behaviour (overflow beyond the cap still -> stderr_overflow). Update every comment and
>    doc string that says "1 MiB" for this cap (e.g. ~657, ~776) to 16 MiB. Do NOT touch
>    _VENDOR_INVOKE_DEFAULT_MAX_BYTES_CODEX (~198) - that is a different limit.
> 2. agy low 1: `rd=$!` (~937) -> `rd="${!:-}"` so an unset `$!` under `set -u` (bash < 4.4) cannot
>    abort; the existing digit/pre_bg guard then clears it (=> stderr_incomplete, fail closed).
> 3. agy low 2: when the codex stderr is already untrusted (stderr_nul=1, which covers NUL, overflow and
>    incomplete; ~1013-1025), do NOT call _vendor_invoke_parse_served on raw_stderr (it would line-parse
>    up to the cap for nothing). The observable result must be identical to today: served model and
>    effort `<invalid>`, _VENDOR_INVOKE_SERVED_MISMATCH=1, same class/detail/rc/tail and prefixes. Check
>    whether parse_served resets or sets any other state the later code reads (and set that explicitly
>    in the skipped branch if so).
>
> Tests (tests/oversight/test_vendor_invoke_codex_pin_hardening.py):
> - The tests currently use CAP = 1048576 and write up to 3*CAP bytes. At 16 MiB that would blow the
>   suite's 64 MiB per-session temp budget (tests/conftest.py TMP_HYGIENE) and slow the suite. So the
>   existing cap tests must override the cap in the snippet AFTER `source` (same convention as
>   _SHORT_REAP / _VENDOR_INVOKE_STDERR_REAP_POLLS) to a small test value (e.g. 65536), with the Python
>   CAP constant matching that test value. Do not add an env-var override to production code.
> - Add one test pinning the production value: sourcing vendor_invoke.sh yields
>   _VENDOR_INVOKE_STDERR_CAP == 16777216 (and the overflow message names that number) - without
>   writing 16 MiB.
> - Test for item 2 if deterministic (e.g. a prelude that makes `$!` unset under set -u is not possible
>   on bash >= 4.4; if no deterministic test exists, say so and pin the source text instead).
> - Test for item 3: with a NUL/overflow stderr that also contains a valid model header, the served
>   model is `<invalid>` and parse_served is not called (e.g. shadow _vendor_invoke_parse_served in the
>   snippet after sourcing with a function that touches a marker file; assert no marker), plus a normal
>   stub still calls it and ends ok.
> Run: python3 -m pytest tests/oversight/test_vendor_invoke_codex_pin*.py
>   tests/oversight/test_vendor_invoke_env_scrub.py tests/oversight/test_second_review_vendor_invoke.py
>   tests/framework/test_vendor_argv_sweep.py -q, plus shellcheck on vendor_invoke.sh.
>
> Also add a "## Iterations" entry "Round 8 (ruling A, 16 MiB stderr cap + agy lows)" to
> prompts/scripts/oversight/lib/vendor_invoke.v2631.md quoting this brief verbatim (saved at
> /tmp/claude/2631-r8-brief.md), and update the artifact's Description line to mention the 16 MiB cap.
>
> Then SQUASH the branch into ONE commit on origin/main (932d7f264): use `git reset --soft 932d7f264`
> followed by a single `git commit` (this soft reset is the ONLY reset allowed; it keeps the tree).
> Subject: `fix(#2631): harden the Codex pin path in vendor_invoke; cap codex stderr at 16 MiB, fail
> closed on incomplete capture (S1, rulings C + B + A)`. Body: summarise S1 items 2, 3, 4, 6, 7, 9, 10,
> 18, the stderr_incomplete fail-closed, and the round-8 change; note it replaces bounced PR #2649.
> One contiguous trailer block after a blank line, nothing after it:
>     Prompt-Artifact: prompts/scripts/oversight/lib/vendor_invoke.v2631.md
>     AI-Model: claude-opus-5-5
>     AI-Risk: HIGH
>     Supervised-by: ScottThurlow
> Do not use closing keywords (closes/fixes/resolves #N) anywhere in the message. Do not push. Never run
> git stash or git checkout. End with the AGENTS.md self-flag (RISK / CONFIDENCE / BLAST RADIUS).

## Ruling B round (items 24, 19, 25)

Human ruling B (ScottThurlow, 2026-12-13 22:02Z): one narrow extra round, code-review / security /
unit-test caps lifted for exactly that round. Scope is exactly three items; item 20 (the /proc
PID-reuse reap redesign) is out of scope and is a later slice.

- Item 24 (CWE-532): on every codex exit path where stderr_over or stderr_incomplete is set,
  VENDOR_INVOKE_STDERR is a fixed diagnostic with no vendor-derived text (the vendor tail is not
  even built); rc and class/detail stay visible; classification is unchanged and may still read
  the raw capture.
- Item 19 (CWE-117/150): _vendor_invoke_process_stderr replaces every remaining control byte
  (C0 and DEL, LC_ALL=C) with a visible `?` (never a backslash escape) after the whitespace
  collapse and AFTER redaction, so redaction sees exactly today's text; still before truncation.
  The `ok/info/warn/err` helpers in review_self.sh and capture_session.sh print the message as a
  `printf %s` argument so literal backslash escapes in vendor text are never interpreted.
- Item 25: the reap reads the reader's children with `IFS=' ' read -r -a` and iterates the array,
  so a caller's non-space IFS cannot hide the children from the kill.
