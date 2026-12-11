# ADR-1683 — Vendor CLI invocation moves to stdin; one bash launch primitive for agy/codex

**Status:** ACCEPTED (binding)
**Date:** 2026-09-15
**Issue:** #1683 (`priority:critical`) — instance of the class owned by #1364 (`priority:high`)
**Type:** bounded architect triage for a bug fix. This is a ruling document, not a full ADR.
**Binds:** `coder`, `code-reviewer`, `unit-test` for the #1683 PR.

---

## 1. Context

The bug is diagnosed in #1683 and is not re-litigated here. In one line:
`scripts/run_second_review.sh:595,601` pass the assembled agy prompt as a single argv
element; Linux caps one argv element at `MAX_ARG_STRLEN` = 131,072 bytes; on #1643's W1
slice the prompt was ~174,483 bytes, so `execve` returned `E2BIG` before agy started, and
`2>/dev/null` turned a one-line kernel error into the generic `"agy invocation failed"`.
The gate fails *closed*, so nothing merged on a false pass — but the mandatory cross-vendor
correctness review at MEDIUM+ is disabled on any large diff, with a misleading diagnosis.

Three facts discovered during triage change the shape of the fix from what #1683's scope
implies, and they are the reason this ruling reaches the conclusions it does:

1. **`scripts/oversight/` is installed to consumers by wholesale rsync**
   (`bootstrap/hos_install.sh`, the `scripts/oversight/` section), and `.hos-manifest`
   enumerates it with `find scripts/oversight -type f` (`enumerate_framework_files`).
   A new file under `scripts/oversight/lib/` is therefore shipped *and* manifest-tracked
   with **no installer change at all**. This removes the single strongest argument against
   a shared helper.
2. **A sanctioned shared bash invocation library already exists**:
   `scripts/oversight/run_with_retry.sh` (sourced, provides `with_timeout`, already used by
   `run_validators.sh` and the gates). ADR-1643 AD-5.3 already names it as the destination
   for the remaining `agy`/`codex` timeout wrapping. A new helper must *source* it, not add
   a third timeout implementation.
3. **ADR-1643's invocation primitive is `claude`-only.** Its argv contract
   (`TECHNICAL-DESIGN-1643` §3.5) is `claude --print --agent … --settings …`; AD-16's
   standing rule is *"nothing else in the repository invokes `claude --agent` directly."*
   It has no agy/codex path and no agent concept for them. A bash helper for agy/codex is
   therefore **not** a competing primitive — see D-7.

**Product-boundary checkpoint (my CORE obligation):** none of the decisions below alter
user-visible product behavior, the cost model (the D-3 digest *reduces* token cost),
deployment topology, data retention (the new failure detail lands only in gitignored
`.claudetmp/`), or operational obligations. No PM/human clearance gate is required before
these bind.

---

## 2. Decisions

### D-1 (Q-A) — One shared helper, created now at `scripts/oversight/lib/vendor_invoke.sh`; only `run_second_review.sh` migrates in this PR.

**Ruling.** The coder creates `scripts/oversight/lib/vendor_invoke.sh` and migrates
`run_second_review.sh` — and nothing else — onto it in this PR. Every other site listed in
§3 stays with #1364 and migrates onto the *same* helper there. No second implementation of
this logic is ever written.

**Installer impact: none.** `scripts/oversight/` is rsynced wholesale and manifest-enumerated
by `find`, so the new file ships and is tracked automatically. The coder must **not** add a
line to `scripts/framework/framework_consumer_files.txt` (that file is explicitly for
non-`scripts/oversight/` consumer files; adding it there would double-track the path in the
manifest). No `bootstrap/hos_install.sh` change is in scope, and none is needed as a child
issue either.

**Rationale.** The usual objection to extracting a library during a critical hotfix is that
it adds a shipped surface and an installer change; here it adds neither, because the shipped
home already exists. The remaining objection — designing an abstraction against one caller —
is answered by specifying the API in D-2 against the *full ten-site survey*, which I have and
#1364's future author would otherwise have to redo. The alternative (per-site fix now,
extract later) is how ten divergent copies of an invocation form get written: there are
already three variants of the agy flag string in the tree. D41's "one invocation site" is
satisfied from the first commit, and #1364 becomes a mechanical migration rather than a
redesign.

### D-2 — The helper's contract, bound here so #1364's migrations need no redesign.

```
source "$(dirname "${BASH_SOURCE[0]}")/oversight/lib/vendor_invoke.sh"   # from scripts/*.sh

vendor_invoke <vendor> <timeout_sec> <prompt_file> <stdout_file> [extra argv...]
```

- `<vendor>` ∈ `{agy, codex}`. The helper owns the **base command and the stdin contract**;
  the caller owns lens flags. The base forms — the single place in the repo where they live:
  - `agy`   → `agy` with `< "$prompt_file"` (no `-p` — see the verification note below;
    corrected post-implementation from this ADR's original `agy -p` draft)
  - `codex` → `codex exec` with `< "$prompt_file"`
- **No prompt content ever reaches argv through this function.** Enforced, not merely
  intended: the helper **rejects any `extra argv` element longer than 4,096 bytes**, failing
  with `VENDOR_INVOKE_DETAIL=argv_content_detected`, `CLASS=harness`, and a loud stderr line.
  This is #1364's "runtime guard" implemented at the one choke point, and it is strictly
  better than a prompt-size check: it makes *reintroducing* the bug through this path
  impossible rather than merely detectable.
- Timeout via `with_timeout` from `run_with_retry.sh` (source it; do **not** add a third
  timeout implementation — ADR-1643 AD-5.3). `run_second_review.sh` passes
  `${SECOND_REVIEW_VENDOR_TIMEOUT:-900}`. 900s is deliberately well above agy's own
  `--print-timeout` default of 5m, so the wrapper catches only a genuine hang and does not
  newly truncate legitimate long reviews.
- Returns 0 **iff** the child exited 0 *and* stdout is non-empty. Always sets, on every call:

  | Variable | Values |
  |---|---|
  | `VENDOR_INVOKE_RC` | raw child exit status |
  | `VENDOR_INVOKE_CLASS` | `ok` \| `harness` \| `vendor` |
  | `VENDOR_INVOKE_DETAIL` | `ok` \| `binary_not_found` \| `not_executable` \| `exec_failed` \| `argv_content_detected` \| `vendor_nonzero_exit` \| `timeout` \| `empty_output` \| `arg_parse_failed` |
  | `VENDOR_INVOKE_STDERR` | redacted, single-line, ≤500-byte tail (D-5) |
  | `VENDOR_INVOKE_BYTES` | byte size of `<prompt_file>` |

- Classification rule (exact): `command -v <vendor>` fails → `harness`/`binary_not_found`
  (before any launch). rc 126 → `harness`/`not_executable`. rc 127 → `harness`/`exec_failed`.
  rc 124 → `vendor`/`timeout`. **rc 2 with EMPTY stdout AND stderr matching a narrow
  usage/flag-error signature** (`flag needs an argument`, `flag provided but not defined`,
  `^Usage of `) → `harness`/`arg_parse_failed` (post-implementation addition — see the
  correction note immediately below; this rule is checked before the next one). rc ≠ 0
  otherwise → `vendor`/`vendor_nonzero_exit`. rc 0 with empty stdout → `vendor`/`empty_output`.

**Post-implementation correction (2026-09-15) — the agy flag form, verified empirically as
this D-2 instructed.** Probed against the installed build before the PR opened:
`agy --version` → **1.2.3** (this ADR's original text assumed #1683's recorded 1.1.28; the
installed build had moved on). `agy --sandbox --output-format json -p < prompt_file` →
**rc=2, empty stdout**, stderr `flag needs an argument: -p` — on 1.2.3, `-p` unconditionally
requires a value and there is no bare form. `agy --sandbox --output-format json < prompt_file`
(no `-p` at all) → **rc=0**, well-formed JSON envelope, same shape as the pre-#1683
`-p "$prompt"` invocation (non-TTY stdin alone triggers print mode, as #1683 had already
verified via `echo … | agy`). The verified fallback this D-2 anticipated — **drop `-p`
entirely** — is therefore what shipped; the base-forms table above and
`vendor_invoke.sh`'s own header comment record this verification. This probe result is
also what motivated the `arg_parse_failed` classification rule added above: the ADR's
original literal rule (`rc ≠ 0 otherwise → vendor`) would have classified agy 1.2.3's `-p`
rejection as a *vendor* failure — sending an operator to check agy's auth/quota — when it
is unambiguously a harness defect (wrong flags shipped in this repo). Getting either of
these wrong would replace a silent `E2BIG` with a silent (or misdiagnosed) arg-parse
failure, which is the same class of defect this ADR exists to remove — so both were
verified and handled, not assumed.

### D-3 (Q-C) — `VALIDATOR_SUMMARY` is replaced by a derived digest. The full document does not belong in the prompt.

**Ruling.** `run_second_review.sh` no longer interpolates
`.claudetmp/oversight/validators/summary.json` verbatim. It interpolates a digest produced by
a new subcommand on the module that already owns this script's Python logic:

```
python3 scripts/oversight/second_review_logic.py digest-validators --file <summary.json>
```

The digest is built in three deterministic tiers, each announced, never by byte-slicing JSON
(the prompt must never contain a truncated JSON object):

| Tier | Content | Measured size on the W1 slice |
|---|---|---|
| 1 | top-level `composite_score`, `tier`, `validator_count`, `successful_validators`; per result: `dimension`, `score`, `weight`, `tier_floor`, `error`, `raw_value`, and the integer counts `evidence_count`, `finding_count`, `checklist_count` | **7,938 B** (from 53,665 B) |
| 2 | tier 1 minus `raw_value` | **2,963 B** |
| 3 | top-level scalars plus a `dimension: score` list only | < 1 KB |

Tier 1 is used unless it exceeds **16,384 bytes**, then tier 2, then tier 3. The emitted
object always carries `"_digest_tier": 1|2|3` and `"_digest_note"` naming what was dropped, so
the reviewer model and any human reading the artifact see the degradation. Every degradation
below tier 1 also prints one line to the script's stderr:
`run_second_review: validator digest degraded to tier N (full summary NNNNN B > 16384 B cap)`.
Silence is not acceptable and is not permitted here.

**Rationale, and it is not primarily about bytes.** What gets dropped at tier 1 is `evidence`,
`findings`, and `checklist_items` — arrays of `file:line:message` pointers. Those are precisely
the **anchoring** content, and passing them contradicts the independence rule stated in this
script's own header (*"Do NOT pass internal reviewer findings to these reviewers. Independence
is the value"*). The prompt currently labels the block *"NOT internal reviewer findings"* —
that label is a tell that someone already worried about this; the digest makes the label
*true*. What is kept — composite score, per-dimension scores and weights, aggregate
`raw_value` stats — is the actual risk context, and is the only part of it with any bearing on
a correctness+spec-adherence lens. An 85% size reduction is a welcome side effect, not the
justification. Since stdin removes the `E2BIG` constraint, nothing here is load-bearing for
correctness of the fix; it is load-bearing for review *quality*.

**`DIFF_CONTENT` is never truncated.** The diff is the review's subject; silently shortening it
would destroy the review to protect a byte budget. If a diff is genuinely too large for the
model, agy now returns a real error, and D-4 reports it as `vendor`/`vendor_nonzero_exit` with
the vendor's own message — which is exactly the non-silent outcome #1364 asks for.

**Telemetry must follow.** `run_second_review.sh:778` estimates `PROMPT_CHARS` from
`${#VALIDATOR_SUMMARY}`. It must use the digest's length instead. Misleading token telemetry is
one of the things that wasted diagnosis time in #1683; leaving it stale would reintroduce that.

### D-4 — Failure taxonomy: `harness` vs `vendor`, expressed in ADR-1643 AD-6's vocabulary.

**Today** (both causes collapse into one string):

```json
{"reviewer":"agy","error":"agy invocation failed","findings":[],"verdict":"error"}
```

**Required shape.** Two examples, one per class:

```json
{
  "reviewer": "agy",
  "lens": "correctness+spec",
  "verdict": "error",
  "findings": [],
  "outcome": "invocation_failed",
  "outcome_detail": "binary_not_found",
  "failure_class": "harness",
  "exit_code": 127,
  "prompt_bytes": 174483,
  "stderr_tail": "",
  "error": "agy could not be invoked (binary_not_found) — no independent judgment was produced",
  "summary": "Harness defect: fix the invocation, do not simply re-run."
}
```

```json
{
  "reviewer": "agy",
  "lens": "correctness+spec",
  "verdict": "error",
  "findings": [],
  "outcome": "invocation_failed",
  "outcome_detail": "vendor_nonzero_exit",
  "failure_class": "vendor",
  "exit_code": 3,
  "prompt_bytes": 174483,
  "stderr_tail": "auth: credentials expired; run `agy login`",
  "error": "agy ran and failed (vendor_nonzero_exit, rc=3) — no independent judgment was produced",
  "summary": "Vendor-side failure: resolve the vendor condition and re-run."
}
```

- `outcome` and `outcome_detail` are **ADR-1643 AD-6's** field names and AD-6's rule
  (`invocation_failed ⟹ verdict:"error"`, always) is honoured verbatim. Inventing a parallel
  vocabulary for the same concept in the same milestone would be a self-inflicted divergence.
  `failure_class` is the one-word operational answer AD-6 does not carry: *who fixes this*.
- The codex path gets the identical shape with `"reviewer":"codex"`.
- **Nothing breaks.** `second_review_logic.py:_aggregate_full` keys on
  `data.get("verdict") == "error" or data.get("error")`, both of which are preserved; additive
  fields are ignored. I grepped `tests/` and `.claude/agents/` — **nothing** matches on the
  literal `"agy invocation failed"` (`validate_self.sh:264` greps only its own
  `"claude invocation failed"`, in a different file, untouched here).
- **Both still fail closed.** `verdict:"error"` propagates to the aggregate, and the existing
  `FINAL_VERDICT == "error"` guard exits 1. `create_finding_issues` iterates `findings[]`, which
  is `[]` on both, so no GitHub write occurs on a failure record.
- The `unparseable` path (vendor responded with prose) is **unchanged**. That is a real review,
  not a failure, and must not be pulled into this taxonomy.

### D-5 — stderr is captured, redacted, bounded, and never silently discarded.

- The helper redirects child stderr to its own temp file — never to the terminal raw, never to
  `/dev/null`.
- On failure it derives `VENDOR_INVOKE_STDERR` as: **last 10 lines** → collapse all whitespace
  runs to single spaces → redact → truncate to **500 bytes** with a trailing `…`.
- Redaction, applied before truncation (order matters — truncating first can split a token into
  something the patterns no longer match): `gh[pousr]_[A-Za-z0-9]{20,}`,
  `github_pat_[A-Za-z0-9_]{20,}`, `sk-[A-Za-z0-9_-]{20,}`, `AKIA[0-9A-Z]{16}`,
  `ey[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.` (JWT), `[Bb]earer +[A-Za-z0-9._-]{12,}`, each
  → `[REDACTED]`; and `$HOME` → `~`.
- Destination: the `stderr_tail` field of the failure record in `$OUTFILE`
  (`.claudetmp/second-review/`, gitignored), **plus one line to the script's own stderr** so an
  operator watching the run sees the real cause immediately. That line is what would have saved
  the hour #1683 describes.
- **#1679 boundary.** `oversight-orchestrator` composes `handoff.md` from these artifacts, so a
  tail *could* travel toward a public surface. Redacting at the source means that even if it
  does, it is already scrubbed and ≤500 bytes — strictly better than today, where the
  alternative under consideration (raw stderr) would have made #1679 worse. Redaction at the
  *publication* boundary remains #1679's; this ADR neither solves nor worsens it. The coder must
  not add `stderr_tail` to any PR-comment or issue-body composition.

### D-6 — Temp-file hygiene via a chained trap, covering the failure paths.

The codex path's `rm -f "$tmpfile"` runs only on the success path and leaks otherwise (#1683
scope item 1). Bound:

- The helper creates all temp files under one per-process directory,
  `${TMPDIR:-/tmp}/hos_vendor_invoke.$$`.
- On **first** use it installs a cleanup trap on `EXIT INT TERM` that removes that directory.
  It must **chain**, not clobber: read any existing handler with `trap -p EXIT` and compose.
  (`run_second_review.sh`, `run_panel.sh`, and `run_red_team.sh` currently set no trap — I
  checked — but the helper is shared and must not assume that of its future callers.)
- The guard is idempotent: re-sourcing the helper, or calling it twice, installs one trap.
- `run_second_review.sh`'s own `mktemp` in the codex path is deleted; the helper owns it now.

### D-7 — Two invocation primitives, disjoint vendor sets. This is deliberate.

`claude` invocations go through ADR-1643's `bootstrap/invoke_agent.sh` /
`scripts/automation/agent_invoke_cli.py`, which carry agent resolution, posture files, and
`--settings` — concepts agy and codex do not have. agy/codex invocations go through
`vendor_invoke.sh`. Neither may grow a path into the other's vendor set. The coder puts a
one-sentence comment stating this boundary, and citing this ADR and ADR-1643 AD-16, at the top
of `vendor_invoke.sh`. Whether the two should eventually converge is a real question; it is not
this PR's, and it is not #1364's either — it belongs with whoever owns the primitive after
#1643 W4 lands.

---

## 3. (Q-B) Work list — file by file

### In scope for the #1683 PR (6 files; limits are ≤15 files / ≤10 commits)

| File | Change |
|---|---|
| `scripts/oversight/lib/vendor_invoke.sh` | **NEW.** D-2 contract; sources `run_with_retry.sh` for `with_timeout`; D-5 stderr handling; D-6 trap; D-7 boundary comment; the empirically-verified agy form. |
| `scripts/run_second_review.sh` | Migrate **both** agy calls (`~595`, `~601`) and the codex call (`~674-686`) onto `vendor_invoke`. Emit D-4 records. Drop the local `mktemp`/`rm -f`. Replace `${VALIDATOR_SUMMARY}` in the prompt with the D-3 digest. Fix the `PROMPT_CHARS` estimate at `~778` to use the digest length. Update the stale comment block at `~585-591`. |
| `scripts/oversight/second_review_logic.py` | **NEW subcommand** `digest-validators --file <path>` implementing D-3's three tiers. Pure function + thin CLI; no file I/O in the tier logic. |
| `tests/oversight/test_second_review_vendor_invoke.py` | **NEW.** §4 shell-level tests. |
| `tests/oversight/test_second_review_logic.py` | Add unit tests for `digest-validators` (tier selection at the 16,384 B boundary, `_digest_tier` present, no `evidence`/`findings`/`checklist_items` keys survive, output is valid JSON at every tier). |
| `docs/v0.7.0/ADR-1683-vendor-invocation-stdin.md` | This file. |

The codex path in the same file is migrated **even though it is already stdin-safe**: leaving
two invocation idioms in one file is how the agy path drifted in the first place, and it is
where D-6's leak lives.

### Deferred to #1364 — nine sites, all migrating onto the same helper

| File:line | Invocation | Shipped to consumers? |
|---|---|---|
| `scripts/run_red_team.sh:358` | `agy -p "$AGY_PROMPT"` | **yes** |
| `scripts/run_panel.sh:148` | `agy -p "$prompt"` | **yes** |
| `scripts/review_self.sh:248` | `agy -p "$PROMPT"` | **yes** |
| `scripts/reverify_self.sh:263` | `agy -p "$PROMPT"` | **yes** |
| `scripts/run_redteam_sample.sh:169` | `agy -p "$AGY_PROMPT"` | no (HOS-internal) |
| `scripts/capture_session.sh:168` | `agy -p "$PROMPT"` | no (HOS-internal) |
| `scripts/framework/validate_spec_compliance.sh:211` | `agy -p "$(cat "$tmpfile")"` | no — explicitly excluded by `framework_consumer_files.txt` |
| `scripts/framework/validate_docs.sh:191` | `agy -p "$(cat "$tmpfile")"` | no — same |
| `scripts/framework/validate_scripts.sh:183` | `run_capped … agy --sandbox -p "$prompt"` | no — same |

I verified each of these still reads as listed, and verified the shipped/not-shipped column
against `bootstrap/hos_install.sh`'s copy loop (`run_panel.sh run_second_review.sh
run_red_team.sh review_self.sh reverify_self.sh capture_prompt.sh prompt_audit.sh`) and
`scripts/framework/framework_consumer_files.txt` (which names `validate_*.sh` under
*"Internal HOS-dev tooling (must stay OUT of consumer installs)"*).

Notes the worker **must record on #1364** when this PR lands:

- The shared helper now exists at `scripts/oversight/lib/vendor_invoke.sh` with the D-2
  contract; #1364 is a **mechanical migration onto it**, not a design exercise. Each migration
  is: delete the local invocation, call `vendor_invoke`, map `VENDOR_INVOKE_CLASS`/`DETAIL`
  into that script's own error-JSON shape (which differs per script — `run_red_team.sh` uses
  `exploitable_findings`, `run_panel.sh` uses `die`, `validate_scripts.sh` distinguishes a
  required Opus lane from optional 3P lanes; the helper deliberately does not own these).
- `validate_spec_compliance.sh:211` and `validate_docs.sh:191` write a tmpfile and then `cat`
  it straight back into argv. Those two are near-one-line migrations and the most obviously
  armed of the nine.
- `run_panel.sh` chunks its input, so it may be under the cap *today*. #1364 must **measure**
  each site's realistic maximum as the repo grows, not assume the chunking is sufficient.
- `run_capped` in `validate_scripts.sh` and `validate_agents.sh`: ADR-1643 W4 deletes
  `validate_scripts.sh`'s copy; ADR-1643 §9.4 (ESC-D) moved `validate_agents.sh`'s to a
  follow-up. #1364's migration must not race that — coordinate, do not duplicate.
- **Flag for the human:** nine armed sites remain after this PR, in a class now confirmed live
  in production. Whether #1364 moves from `priority:high` to `priority:critical` is a
  prioritisation call for the human, not for me to make unilaterally.

---

## 4. Test requirements

All tests are **hermetic**: no test may require agy or codex to be installed or authenticated.
Follow the established stub pattern in `tests/oversight/test_red_team_fail_closed.py` and
`tests/oversight/test_second_review_request_changes_gate.py` — write an executable stub named
`agy` into a tmp `bin/`, prepend it to `PATH`, and drive the real script as a subprocess with
`cwd=tmp_path`.

**The headline regression test (required by #1683's acceptance).** The key property that makes
this testable without a vendor CLI: `E2BIG` is raised by the kernel at `execve`, *independently
of what the target binary is*. A `#!/bin/sh` stub is therefore just as unable to be launched
with a 174 KB argv element as the real agy. The test fails before the fix and passes after.

1. `test_oversized_prompt_reaches_the_reviewer_on_stdin`
   - Write `target.py` of **≥ 200,000 bytes** into `tmp_path` (not a git repo, so the script's
     `--files` cat-fallback makes it `DIFF_CONTENT`).
   - Stub `agy` as: read all of stdin; if the byte count is `> 131072`, print a clean
     `verdict: approve` review JSON; otherwise print nothing.
   - Run `bash scripts/run_second_review.sh --files target.py --step 3 --tier MEDIUM --score 0.5`.
   - Assert: exit 0; the artifact under `.claudetmp/second-review/` contains
     `verdict: approve`; and — the literal acceptance criterion — the artifact contains **no**
     `invocation failed` and no `"outcome": "invocation_failed"`.

2. `test_argv_still_carries_no_prompt_content` — the stub records `"$#"` and the length of the
   longest argument to a side file; assert the longest argv element is < 4,096 bytes. This pins
   the property directly rather than inferring it from a size threshold, so it keeps holding if
   the cap ever changes.

3. `test_vendor_nonzero_exit_is_classified_vendor` — stub exits 3 and writes a recognisable
   line to stderr. Assert the record carries `failure_class: vendor`,
   `outcome_detail: vendor_nonzero_exit`, `exit_code: 3`, a `stderr_tail` containing that line,
   and that the script exits **1** (fail closed).

4. `test_missing_binary_is_classified_harness` — no `agy` on a minimal `PATH`. Assert
   `failure_class: harness` (this may resolve via the script's existing `AGY_AVAILABLE`
   pre-check rather than the helper; either is acceptable, but the test must pin that it is
   *not* reported as a vendor failure).

5. `test_stderr_tail_is_redacted_and_bounded` — stub writes `ghp_` + 30 chars and 200 lines of
   noise to stderr. Assert `stderr_tail` is ≤ 500 bytes, is a single line, and contains neither
   the token nor the literal `ghp_`.

6. `test_no_temp_files_leak_on_failure` — point `TMPDIR` at a tmp dir, run the failing case
   (test 3), assert the directory is empty afterwards.

7. Digest unit tests in `tests/oversight/test_second_review_logic.py` per §3's row — including
   one fixture that forces tier 2 and one that forces tier 3, asserting `_digest_tier` and the
   stderr degradation line.

---

## 5. Explicitly out of scope

- **The other nine argv sites** — #1364 (§3). This PR fixes one site and builds the shared
  mechanism the rest migrate onto; it does not migrate them.
- **The mechanical/lint check that would catch a reintroduction** — #1364's "durable
  prevention". D-2's 4,096-byte argv guard covers the helper's own callers at runtime; it does
  not cover a site that bypasses the helper. That is exactly what the mechanical check is for,
  and it belongs with the sweep that has the full site inventory.
- **#1281 (`run_second_review.sh` skips a step with no audit-log range and reports "passed")** —
  a genuinely independent second reason this gate can be hollow. Do not touch it here; #1364's
  acceptance already requires verifying both.
- **#1679's redaction-at-publication boundary** — D-5 redacts at the source and does not make
  #1679 worse; it does not close it.
- **`create_finding_issues`' inline `gh issue create --title/--body`** (`~443-451`). It violates
  the repo's `--body-file`-only convention and is a (small, bounded) content-into-argv site of
  the same family. Not fixed here — the worker files it as a separate issue referencing #1364
  and `CLAUDE.md` §"Shell usage under the sandbox" item 6.
- **Any change to ADR-1643's `claude` primitive, to `bootstrap/hos_install.sh`, or to
  `framework_consumer_files.txt`** — see D-1 and D-7.
- **Any change to the `$OUTFILE` machine-readable header fields.** Prompt size is surfaced via
  the reviewer JSON block's `prompt_bytes` and via stderr. Adding a new top-level header line
  would touch a contract the evaluator and `panel_logic` readers depend on, for no benefit this
  fix requires.

---

## 6. Amendment (2026-12-10) — #2564 S2: credential-scrub policy extension and names-only listing

**Scope and standing.** This extends the `vendor_invoke.sh` credential scrub that ScottThurlow
ruled A on 2026-11-24 (#2429 item 4). Every change below **only adds** names to the scrub set or
tightens the fail-closed listing. Nothing is removed from the scrub set, the core set or the
fail-closed list. The vendor-auth allowlist (`OPENAI_API_KEY`, `CODEX_API_KEY`, `GEMINI_API_KEY`,
`GOOGLE_API_KEY`, `GOOGLE_APPLICATION_CREDENTIALS`) is unchanged and is still checked first. None
of the new patterns matches an allowlisted name. HOS is Linux-only (#2541), so GNU `env`/`sed`
are assumed. #2564 items 5 and 6 are out of scope. No item here needs a human decision. Prior
sign-offs stand: PR #2625 (S1) did not touch the policy. S1 refused every input this amendment
refuses. The first draft of D-9 would have reversed one S1 refusal: an unterminated final record
with an empty name, such as `A=1\0=leak`. S2 architecture review iteration 1 caught that, and the
corrected D-9 below refuses it again. As corrected, this amendment reverses no built refusal.

### D-8 — Git credential-helper and askpass inheritance (#2564 item 3): SCRUB
agy and codex review read-only. They need no env-injected git config, askpass program or agent
socket.
- **Core set (exact, always passed to `env -u`)**: add `GIT_CONFIG_COUNT`, `GIT_CONFIG_PARAMETERS`,
  `GIT_ASKPASS`, `SSH_ASKPASS`. Unsetting `GIT_CONFIG_COUNT` unconditionally disables the
  `bin/lib/git-credentials.sh` helper even if the listing were to miss a pair.
- **Pattern (step 3, case-insensitive)**: add the prefixes `GIT_CONFIG_KEY_*` and
  `GIT_CONFIG_VALUE_*`. The whole triple goes, not COUNT alone, so no orphaned helper command
  string reaches the vendor's environment.
- **Do NOT scrub `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` or `GIT_CONFIG_NOSYSTEM`.** They redirect
  config *files* and hold no credential. HOS uses them to *narrow* config (`run_second_review.sh`
  ~403 sets `GIT_CONFIG_GLOBAL=/dev/null`). Unsetting them would fall back to `~/.gitconfig` and
  the system config, which can only widen what git sees.
- Accepted residual: a helper set in the host's own on-disk git config stays visible to the
  vendor, exactly as it was before HOS. The scrub's threat model is the HOS role credential in
  the environment, not the operator's keychain.
- Accepted residual (config-file pointers): `GIT_CONFIG_GLOBAL`, `XDG_CONFIG_HOME` and similar
  names are kept. They hold paths, not credentials. If one points at a file that holds a
  credential (e.g. `gh`'s `hosts.yml` under `XDG_CONFIG_HOME`), the vendor can still read it.
  Whether it can read that file is a filesystem-sandbox question. The env scrub removes values
  from the environment and does not control file access, so this is out of its scope.

### D-9 — Names-only listing (#2564 item 7): the temp file never holds a value
Replace `env -0 > "$listing"` with exactly:
`env -0 2>/dev/null | LC_ALL=C sed -z -e '/=/!Q 3' -e 's/=.*/=/' > "$listing"`.
Verified on GNU sed 4.9.
- **Corrected 2026-12-11 (S2 architecture review, iteration 2).** The first draft used
  `s/=.*//`. That form turns the unterminated final record `=leak` in `A=1\0=leak` into zero
  bytes. The listing then still ends with the NUL after `A`, and the post-loop remainder is
  empty. Neither the remainder check nor a last-byte check could see the missing terminator, so
  the scrub accepted input that S1 refused. Keeping the `=` (`s/=.*/=/`) means every record
  writes at least one byte, so a missing terminator is always visible. The `=` is a constant
  written by sed and carries no value byte. The reader strips exactly one trailing `=`
  (`name="${name%=}"`). Because sed replaces everything from the *first* `=`, the stripped name
  never contains `=`.
- **`LC_ALL=C` is mandatory, not stylistic.** Under a UTF-8 locale `.` does not match an invalid
  byte, so `s/=.*/=/` leaves value bytes in the file (verified: `A=x\xffy` → `A=\xffy`). Under C,
  `.` matches every byte, including newline, so multi-line `BASH_FUNC_*` bodies strip cleanly.
- **Fail closed (refuse, `harness`/`env_scrub_failed`)** when any of these holds:
  `PIPESTATUS[0] != 0` (env failed, or SIGPIPE after sed quit); `PIPESTATUS[1] != 0`; the file
  is empty or missing; the file's last byte is not NUL (read with `tail -c 1 | od -An -tx1`,
  where any tail/od failure yields a non-`00` string and refuses); a read name is empty after the
  trailing `=` is stripped; or a non-empty unterminated record remains after the read loop.
  Capture PIPESTATUS **into a local array on the very next statement**. With `=` kept, the
  last-byte check and the remainder check each catch an unterminated final record on their own.
  Both are required as defence in depth, and neither may be removed on the grounds that the
  other covers it.
- **Replacing the malformed-entry check.** The loop can no longer test for `=`, so sed enforces
  it: `/=/!Q 3` exits 3 without printing on any record lacking `=` (an empty record included),
  and the pipeline status check refuses that. The loop keeps the empty-name refusal (`=value`
  becomes `=`, then the empty name). The terminated-record rule now rests on the two checks
  above. sed `-z` preserves a missing trailing NUL (verified), and the kept `=` guarantees that
  an unterminated record is never zero bytes long.
- The file is still 0600 in the 0700 helper dir and is still deleted on every path.
- A host whose `sed` lacks GNU `-z` or `Q <exit-code>` (BSD sed, busybox sed) refuses every
  vendor launch. This is accepted. The helper fails closed and never launches with an unscrubbed
  environment. That matches the existing `env -0` rule and ADR-1643 AD-16.8(b) under Linux-only
  (#2541).

### D-10 — Pattern-set additions (#2564 item 8)
All matching below is case-insensitive in step 3, unless listed under core.
- `AWS_ACCESS_KEY_ID`: **yes**, as suffix `*_ACCESS_KEY_ID`. It is half of a cloud credential
  pair. `AWS_SECRET_ACCESS_KEY` (`*_KEY`) and `AWS_SESSION_TOKEN` (`*TOKEN*`) are already covered.
- `SSH_AUTH_SOCK`: **yes**, core (exact). It grants signing with the operator's keys, i.e. push
  access, and agy is agentic. No read-only review needs it.
- `*_PAT`: **yes**, suffix `*_PAT`. Personal access tokens. False-positive cost is negligible.
- `DATABASE_URL`: **yes**, as suffix `*DATABASE_URL`, which conventionally embeds a password.
  General `*_URL` is **no**: proxy and endpoint URLs (`HTTPS_PROXY`, vendor base URLs) are needed
  for the vendor to reach its API at all. **Operator obligation:** `HTTPS_PROXY`, `HTTP_PROXY`,
  `ALL_PROXY` and their lowercase forms are passed to the vendor unchanged. Operators must not
  put credentials in them (in the URL's user-info part). A credential there reaches the vendor.
  This is an accepted residual, documented here and not detected.
- `NPM_CONFIG_*`: **narrow yes**. Scrub names that start with `NPM_CONFIG_` and contain `_AUTH`
  after that prefix (glob `NPM_CONFIG_*_AUTH*`, case-insensitive; e.g. `NPM_CONFIG__AUTH`,
  `npm_config_//host/:_auth…`). The match is a substring, so a non-credential name such as
  `npm_config_foo_authx` is also scrubbed. That over-scrub is accepted. `npm_config_auth_type`
  is kept, because its only `_AUTH` is the prefix's own trailing underscore, and auth-type holds
  no credential. `_authToken` and `_password` were already
  matched by `*TOKEN*` and `*PASSWORD*`. Scrubbing every `NPM_CONFIG_*` is **no**: prefix, cache
  and registry settings can matter to npm-launched vendor shims.
- `BASH_FUNC_*`: **yes**, prefix `BASH_FUNC_*`. Exported functions are code injected into every
  bash the agentic vendor spawns. They can shadow `git`/`gh` and can embed credentials. No vendor
  needs them. `env -u 'BASH_FUNC_f%%'` is valid on GNU env.

### D-11 — Test pins (#2564 item 9): in scope, test-only
Add the two mutation-survivor pins:
- caller `nocasematch` OFF is restored OFF after both `vendor_invoke` and a direct
  `_vendor_invoke_scrub_names`;
- `_vendor_invoke_is_core` called directly stays exact and case-sensitive with the caller's
  `nocasematch` both ON and OFF, and restores that state.

Also add positive and negative tests for every D-8/D-10 name. These include a lowercase variant
for each step-3 pattern, `GIT_CONFIG_GLOBAL` kept, `HTTPS_PROXY` kept, `NPM_CONFIG_CACHE` kept,
and all five allowlist names kept. Add D-9 refusal tests for: no `=`, an empty name, an
unterminated record, an unterminated final record with an empty name (`A=1\0=leak`), an env
failure, and a sed failure. Add one test that the listing never
contains a value byte, using a multi-line value with a non-UTF-8 byte.

The coder updates the `vendor_invoke.sh` header policy text (lines ~66-102) to match D-8 to D-10.
