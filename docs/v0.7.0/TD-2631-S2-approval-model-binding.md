# TD-2631-S2 — Bind second-review records to the Codex model pin

| Field | Value |
|---|---|
| Issue | #2631 item 1 (Codex medium, CWE-863), slice S2. S1 (`6c95caabe`, vendor_invoke hardening) is merged. |
| ADR | `docs/v0.7.0/ADR-2357-overseer-second-review.md`: record schema v1, "Key", "What is reusable", and G1c base pin (line 253). |
| Predecessor TDs | `TD-2357-S1a` (runner, record), `TD-2357-S1b` (§7.2 record consistency, §8.2 G1c), `TD-2357-S1c`. |
| Pin source | #2616 MODEL PIN block, `scripts/oversight/lib/vendor_invoke.sh:63-95`; defaults `:200-202`; resolution and validation `:858-876`, `:610-620`. |
| Status | **APPROVED**: architect iteration 4 is the final round; AR1-AR12 are applied inline. History: iteration 1, architect **APPROVED WITH CHANGES** (2026-12-14, AR1-AR6 in §7, applied inline and marked *(AR n)*); D7 (second-review findings F1 and F2 on `e86e3dd03`), architect **APPROVED WITH CHANGES** (2026-12-14, iteration 3, AR7-AR9 in §8, applied inline); D8 (final second-review findings H1, M1, L1, L2 on the implemented `9b21afe44`), architect **APPROVED WITH CHANGES** (2026-12-14, iteration 4, AR10-AR12 in §9, applied inline). ScottThurlow ruled A on #2631 (2026-12-14T17:40Z): S2 ships as designed, and items 33 (already-posted overseer approvals survive a pin rollover, slice S3) and 34 (the pin resolver inherits the caller's `HOS_CODEX_*` env, follow-up) are out of S2's scope. |
| Change classification | **additive**. Two new record fields in schema v1, one new public bash function, one new optional `Deps` field and one new keyword on `load_record`/`find_records`. No result-line, marker, audit-event or CLI change. Not **structural**, so no human escalation is needed before writing. |

```
RISK: HIGH
CONFIDENCE: MEDIUM-HIGH
BLAST RADIUS: the overseer second-review cache (R9 reuse, the pending-stuck reuse) and
  the G1c approval gate in pr_review_cli (an approve can now be refused for a stale pin);
  every codex launch through vendor_invoke.sh (pin resolution refactored, behaviour kept).
```

## Human Review Required

- **Iteration 3 (D8).** This closes a second path to the F1 floor erasure: the pending counter's pre-classification branch could overwrite a stale `agy+codex` final with a tierless hold (H1). It also covers two test gaps (M1, L1) and resolver timing under `head_lock` (L2). It is additive, not structural. Inner sign-offs on `9b21afe44` are orphaned for `_count_pending_locked`, `_count_pending` and `_run` only (D8.6). There is no new human question.
- **Iteration 2 (D7).** This corrects a CWE-863 regression that S2 introduced in the G1c tier floor (F1), plus a write-side ADR mismatch (F2). It is additive, not structural. The implemented code's inner sign-offs are orphaned for the touched functions (D7.7). There is no new human question. AD-C and AD-D are for the architect.
- **No open human question.** The fix direction is the issue's own. The one ADR-adjacent point (adding fields to schema v1 instead of a bump) is in §6 for the architect.
- **For the CODEOWNER at merge.** After deploy, every stored `final` record in which Codex ran is a cache miss once. Each open HIGH/CRITICAL PR with such a record that the overseer phase re-evaluates gets one fresh agy+codex review on its next overseer cycle. A PR whose overseer approval is already posted keeps that approval until slice S3 (#2631 item 33, ruling A). That is the intended cost of the fix.

All line numbers are against `origin/main` `6c95caabe`.

---

## 1. Problem

`_review_and_record` (`scripts/automation/lib/overseer_second_review.py:1463-1475`) and G1c `approval_gate` (`:1728-1813`) accept a record keyed only on `(repo, pr, head_sha, base_sha, vendorset)` (`_record_path` `:233`, `load_record` `:446-510`). Two kinds of `final approve` record therefore still satisfy the overseer authority gate for an unchanged head:

- one written before the #2616 pin existed, when the Codex CLI chose its own model;
- one written under a weaker `HOS_CODEX_MODEL` or `HOS_CODEX_EFFORT`.

## 2. Decisions

### D1. Single source of the effective pin: a new bash function, not Python constants

The defaults exist only as `_VENDOR_INVOKE_DEFAULT_CODEX_MODEL` and `_VENDOR_INVOKE_DEFAULT_CODEX_EFFORT` (`vendor_invoke.sh:201-202`). The `${VAR-default}` rule (an exported empty value is refused, not defaulted) and the credential-shape check (`_vendor_invoke_is_credential`, which uses the stderr-redaction pattern list) exist only in bash. Python must not copy any of them (CLAUDE.md "use the code"). The `vendor_invoke_max_bytes` precedent (`:240-243`) is the model to follow.

**vendor_invoke.sh changes. These are the only bash changes, and they are strictly necessary.**

1. Add `_vendor_invoke_resolve_codex_pin`. It sets two globals, `_VENDOR_INVOKE_PIN_MODEL` and `_VENDOR_INVOKE_PIN_EFFORT` (initialised to `""` at file scope next to `_VENDOR_INVOKE_CEILING`), from `${HOS_CODEX_MODEL-$_VENDOR_INVOKE_DEFAULT_CODEX_MODEL}` and `${HOS_CODEX_EFFORT-$_VENDOR_INVOKE_DEFAULT_CODEX_EFFORT}`, and **always returns 0**. *(AR1: it resolves only. It does not validate. Validation stays a separate call to the existing `_vendor_invoke_codex_config_valid`, so the launch branch's validation and refusal code is not touched.)* It sets globals rather than printing, so the values survive in the caller's shell. This follows the `_vendor_invoke_resolve_ceiling` / `vendor_invoke_max_bytes` precedent exactly.
2. *(AR1, binding.)* In the `codex)` branch of `_vendor_invoke_impl` (`:858-876`), the diff is **exactly** the two `local cfg_model=` / `local cfg_effort=` lines, replaced by a call to `_vendor_invoke_resolve_codex_pin` followed by `local cfg_model="$_VENDOR_INVOKE_PIN_MODEL" cfg_effort="$_VENDOR_INVOKE_PIN_EFFORT"`. Every other line of the branch stays as it is: the `_vendor_invoke_codex_config_valid` call, `cfg_rc`/`cfg_var`, the refusal message, `model_config_invalid`, `VENDOR_INVOKE_MODEL/EFFORT` and the argv. A reviewer finding on any other line of that branch is out of S2 scope and is filed, not fixed here.
3. Add the public function `vendor_invoke_codex_pin`. It is `_vendor_invoke_resolve_codex_pin`, then `_vendor_invoke_codex_config_valid "$_VENDOR_INVOKE_PIN_MODEL" "$_VENDOR_INVOKE_PIN_EFFORT"`, then the print.
   - **Valid pin:** print exactly one line, `<model> <effort>`, a single space between them, and return 0. The model charset excludes spaces, so the split is unambiguous.
   - **Invalid pin:** print nothing on stdout or stderr and return 1. It never echoes the value, because the value may be credential-shaped.
   - It honours the existing `nocasematch` isolation, because it validates through `_vendor_invoke_codex_config_valid`.
   - **Known residual.** Sourcing `vendor_invoke.sh` creates its per-process temp dir at source time (`_vendor_invoke_init_tmpdir`). The EXIT trap removes it. A resolver subprocess killed by the 30 s timeout (SIGKILL) leaks one empty mode-0700 directory under `$TMPDIR`, which the 24 h reaper removes. That is accepted, and the source-time init is not changed.

### D2. Python resolver

Add the following to `overseer_second_review.py`:

```
class CodexPin(NamedTuple): model: str; effort: str
def resolve_codex_pin(tools_root: Path) -> Optional[CodexPin]
```

- **How it runs:** `bash -c 'source "$1" && vendor_invoke_codex_pin' osr-pin <tools_root>/scripts/oversight/lib/vendor_invoke.sh`.
  - It inherits the environment (`env=None`), which is the same environment `_review_and_record` passes to `run_second_review.sh` (`ctx.run` with `env=None`, `:1506-1523`).
  - It sets `stdin=DEVNULL` and a 30 s timeout, and captures output.
- **Return value:** a `CodexPin` only when all of the following hold:
  - rc is 0;
  - stdout is exactly one line, with a trailing newline;
  - the line splits on one space into two parts;
  - the model matches `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`;
  - the effort matches `^[a-z]{1,32}$`.
  
  This re-validation is a defensive check on the IPC reply. The credential check stays in bash only.
- **Failure:** any other outcome (non-zero rc, timeout, `OSError`, malformed output) returns `None`. `None` means "no codex-bound record is valid now". On failure the resolver logs only `codex pin unresolved (<rc|timeout|malformed>)`. It never logs stdout or stderr.
- **Root used by default:** `_MODULE_TOOLS_ROOT = Path(__file__).resolve().parents[3]`. In production this equals `repo_root` and `Config.tools_root` (`default_config` `:202`). Tests with a temporary `repo_root` still resolve against the real script.

**Why the current environment and not the report's advisory.** Reuse must compare the record with what a fresh run would request **now**, so the comparison needs the live resolution. At write time the live resolution is also what the run requested. The runner inherits the same environment and the same `tools_root` script. vendor_invoke fails a served/requested difference as `model_mismatch`, which `_detail_token` maps to `vendor-error:codex` (`:885-890`), so a run whose served-model header contradicts the pin never yields codex in `vendors_run`. The record therefore binds the pin as requested and not contradicted by that header, not the model actually served: a model or effort the header does not report is recorded as "unreported" and accepted as a ruled residual (`vendor_invoke.sh:81`, `:635`), and `CODEX_HOME`, `model_provider` and `base_url` are not pinned (`:71-72`).

> *Correction (AR2, architect).* As drafted, that guarantee was **false**. `run_second_review.sh` sources `vendor_invoke.sh` at `:72`, then sources `scripts/framework/config.sh` at `:513`, then launches codex. vendor_invoke reads `${HOS_CODEX_MODEL-…}` at launch, so an assignment to `HOS_CODEX_MODEL` or `HOS_CODEX_EFFORT` in `config.sh` (exported or not) changes the pin the run requests. The Python resolver sources only `vendor_invoke.sh` and never sees that assignment. The record would then bind the default pin to a review produced under `config.sh`'s pin. If `config.sh` later reverts, the stale record would match again. That is the CWE-863 case this slice exists to close. HOS's own `config.sh` sets neither variable today, but `config.sh` is consumer-editable. See D2a for the fix.

### D2a. The authority run's pin comes only from the process environment *(AR2, binding)*

Under `--authority` only, `run_second_review.sh` records the set or unset state and the value of `HOS_CODEX_MODEL` and `HOS_CODEX_EFFORT` immediately before `source scripts/framework/config.sh` (`:513`). Immediately after that line it restores them exactly:

- a variable that was unset is `unset`;
- a variable that was set gets its original value back, and keeps its original export state.

If either variable was changed, the runner writes one fixed line to stderr: `run_second_review: --authority ignores HOS_CODEX_MODEL/HOS_CODEX_EFFORT set by config.sh (#2631 S2)`. The line never prints a value. Non-authority (worker) mode is unchanged.

*Residual (out of scope).* AR2 protects against `config.sh` setting the documented `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT` knobs. `config.sh` is trusted in-process shell: a `config.sh` that redefines functions (for example `_vendor_invoke_resolve_codex_pin`) or private globals (for example `_VENDOR_INVOKE_DEFAULT_CODEX_MODEL`/`_EFFORT`) is out of scope, because no in-process check can bind against code that can redefine the check itself. That case is controlled by the protected-surface gate (`scripts/framework/config.sh` falls under the `scripts/framework/**` glob in `scripts/framework/protected_surfaces.txt`, so a change to it requires human approval), not by this slice.

After this, the pin an authority run requests is, by construction, the pin that `vendor_invoke_codex_pin` resolves from the same inherited environment, which is the pin that D5 writes. The pin sources the binding recognises are then exactly the ones the MODEL PIN block names: the `vendor_invoke.sh` defaults and the process environment. When #2372 adds a per-agent settings file, it must change `_vendor_invoke_resolve_codex_pin` and nothing else. Launch and binding then move together. That is the reason D1 keeps one shared resolver.

The pin is not cross-checked against the `## [ADVISORY] Codex model (#2616)` block (`run_second_review.sh:1149-1162`). That block sits in the report body next to vendor text. Parsing it would add a vendor-text trust surface for no gain over the identical-environment guarantee. This is out of scope.

### D3. Record schema: two new fields in v1, no `SCHEMA` bump

New record keys, always written: `codex_model`, `codex_effort`. They hold `str` or `null`.

A schema bump is rejected for two reasons:

- `SCHEMA` (`:47`) is shared with the result line (`RESULT_KEYS`/`_result` `:1119`), the pending counter (`:1253`) and the raise file (`_raise_valid` `:520-530`). A bump changes the result-line schema that callers read.
- A bump makes every existing raise file invalid. `read_raise` then reports `raise_invalid`, and the gate floors the tier at `HIGH` (`:1771`). That is a spurious fail-closed tier raise, and it also hits agy-only and `not-required` records that need no binding.

`load_record` has no closed key set, so older readers ignore the new keys. The other record consumers are `find_records`, `marker_record`, `mark_hold_label`, `check_marker` (`:1838-1910`), `merge_authority_cli._route` (`merge_authority_cli.py:1186`), `pr_review_cli` (`:726`, `:960`, `:1077`), and `_audit`. None of them enumerate record keys. `RESULT_KEYS`, the AD-4 marker grammar, `_DIAG_KEYS` and the audit event are **unchanged**.

### D4. When the binding applies

A record is **codex-bound** if and only if `rec["status"] == "final"` and `"codex" in rec["vendors_run"]`.

`load_record` gains `codex_pin`, a keyword-only argument whose default is the sentinel `_RESOLVE`. The default means "call `resolve_codex_pin(_MODULE_TOOLS_ROOT)` once". A caller can never skip the check by omitting the argument: that is the fail-closed default.

The new check runs after `_record_consistent` and before `return rec`. For a codex-bound record, `load_record` returns `None` unless all of the following hold:

- `codex_pin is not None`;
- `type(rec.get("codex_model")) is str` and it equals `codex_pin.model`;
- `type(rec.get("codex_effort")) is str` and it equals `codex_pin.effort`.

Because only exact equality with a validated pin is accepted, a malformed stored value can never match. A legacy record, which lacks both keys, is therefore `None`. `None` is the existing "treat as absent" result, so it is a **clean cache miss and never a hold or a refusal by corruption**. The fresh review that follows replaces the file atomically at the same path, as ADR-2357 "Key" already specifies for a base mismatch.

The binding does **not** apply in these cases. Their `codex_*` keys are not read, so legacy files stay valid:

| Record | Why the binding does not apply |
|---|---|
| vendorset `none` (`not-required`) | No vendor ran. |
| vendorset `agy` | Codex is never in `vendors_run`. |
| `final request_changes` from `agy+codex` with `vendors_run == ["agy"]` (codex failed) | The Codex model contributed nothing, and the record authorizes nothing. |
| `hold` records | They never satisfy G1c (`_gate_refusal` requires `final`, `:1823`). The only reusable hold is `binary-unreviewed`, which does not depend on the model. `mark_hold_label` must keep seeing a hold after a pin change. |

### D5. Write side

`_write_record` gains a `codex_pin: Optional[CodexPin]` keyword.

- **`status == "final"` and codex in `vendors_run`:** it writes `codex_model = codex_pin.model` and `codex_effort = codex_pin.effort`. *(Corrected in D7.5, F2: iteration 1 omitted the `final` condition, contradicting ADR-2357 amendment AD-2 and AD-B.)*
- **Otherwise (every hold, and every final without codex):** it writes `null` for both.

In `_review_and_record`, if `"codex" in outcome.vendors_run` and the pin is `None`, the outcome is replaced by `_pending("review-failed")` before any record is written. That vocabulary is already counted (`PENDING_COUNTED` `:125`). This cannot normally happen: an invalid pin makes vendor_invoke refuse codex. The rule guarantees that an invalid or credential-shaped value, or a missing one, is never written as a binding.

### D6. Where the pin is resolved

| Caller | Pin |
|---|---|
| `_run` / `_review_and_record` / the pending-stuck reuse (`:1299-1320`) | New `_Ctx` method `codex_pin()`. It calls `ctx.deps.resolve_codex_pin(ctx.config.tools_root)` on the first use and caches the result for that ctx. The cache includes `None`. Every `load_record` call and the `_write_record` call in one run use that one value. |
| `approval_gate` | `resolve_codex_pin(_MODULE_TOOLS_ROOT)` once, before taking the lock. A stale pin makes the record absent **for authorization**, so the gate returns `second_review_record_missing`. If a lower vendorset has a final record, the gate returns `second_review_tier_raise` instead, as for the base pin (ADR-2357 line 253). *(Superseded in part by D7.2, F1: the record's tier still counts toward the floor.)* |
| `find_records` (and so `marker_record`) | New keyword `codex_pin=_RESOLVE`, resolved once per call and passed to each `load_record`. |
| `mark_hold_label` *(AR3)* | Passes `codex_pin=None` explicitly. It keeps only holds, and holds are unbound (D4), so the result is identical. Passing `None` avoids starting a resolver subprocess while `head_lock` is held. A test pins this: the counting fake from A14 records zero calls. |

`Deps` gains `resolve_codex_pin: Callable[[Path], Optional[CodexPin]] = resolve_codex_pin`, the last field, with that default. `default_deps()` sets it explicitly.

**Residual (accepted, fail closed).** If the process that runs `pr_review.sh` has a different `HOS_CODEX_*` environment from the overseer phase, G1c refuses an approve that the phase considered valid. The fix is a consistent environment. The refusal is never an approval.

*(AR4: what is observable.)* The refusal reason is `second_review_record_missing`. `overseer.md` handles it by not approving, changing no label and re-evaluating next cycle. The phase keeps reusing the record that is valid in its own environment, so under persistent skew the PR stalls without an actor label until someone notices. That is a stall, never an authorization. In cron the phase and the model's Bash both inherit the `hos-cron` process environment, and nothing between them sets `HOS_CODEX_*`. The realistic case is an interactive overseer session started with a different shell environment, where the human sees the exit-3 refusal directly. The residual is accepted on that basis. S2 adds no new refusal reason or diagnostic key: that would change `overseer.md` and `_DIAG_KEYS`, which are out of scope.

### D7. Second-review findings (iteration 2)

Source: the full-range cross-vendor second review `.claudetmp/second-review/step2631-S2-20261214T091716.md`. The worker verified both findings against the code. D7 covers F1 and F2 only. Line numbers in D7 are against `e86e3dd03` (the implemented S2), not `6c95caabe`.

```
RISK: HIGH
CONFIDENCE: MEDIUM-HIGH
BLAST RADIUS: G1c approval_gate tier floor; the phase's tier (two lift sites); load_record's
  pin-check switch; _write_record's codex_* fields on holds. No result-line, marker, diag-key,
  audit-event, refusal-reason or CLI change.
Change classification: additive (contract correction). D7.2 restores the pre-S2 floor; it does
  not loosen anything relative to main.
```

**F1 (codex, CWE-863, introduced by S2).** `approval_gate` (`:1831-1918`) builds `found` from pin-bound `load_record` calls and then takes the tier floor from `found`'s record tiers (`record_tiers`, `:1877`). A stale-pin `agy+codex` record is therefore dropped from the floor as well as from authorization. Example: one head has a valid `agy` MEDIUM `approve` and an `agy+codex` HIGH record (an `approve` or a `request_changes`, for instance written during a transient classifier failure). After a pin rollover and with no raise file, an approve requested at MEDIUM passes on the `agy` record. Before S2, the HIGH record held the floor at HIGH. S2 must never make the gate weaker than main, so this is a defect in D6's gate row, not a residual.

**F2 (agy, spec adherence).** `_write_record` (`:1328-1329`) writes non-null `codex_model`/`codex_effort` on a `hold` in which codex ran. ADR-2357 amendment AD-2 and AD-B say they are non-null exactly when `status == "final"` and codex is in `vendors_run`. D5 as drafted said only "codex in `vendors_run`", so the code followed a TD that contradicted the ADR. D5 is corrected in place.

#### D7.1 `load_record`: an explicit unbound mode for the floor only

- Add a second module-private sentinel next to `_RESOLVE` (`:211`): `_UNBOUND: Any = object()`, with a comment saying it is for tier-floor reads only and never authorizes anything.
  - It is **not** `None`. `None` keeps its D4 meaning: "pin unresolved, so every codex-bound record is invalid".
  - The default stays `_RESOLVE`. Omitting the argument still binds.
- *(AR7: the `_codex_binding_ok` extraction is withdrawn. D7.2 no longer derives the bound set from unbound records, so nothing needs the shared predicate, and the D4 check at `:568-578` stays as written.)*
- The tail of `load_record` (`:568-578`) gains one first branch: if `codex_pin is _UNBOUND`, return `rec`. There is no resolution and no pin check; every other check above, `_record_consistent` included, has already run. The existing `_RESOLVE`/`None`/pin logic below it is unchanged.
- `find_records` raises `ValueError("codex_pin=_UNBOUND is not allowed")` when passed `_UNBOUND`. It feeds `marker_record` and the held-label path, so an unbound read there would be a display or reuse decision.
- `_Ctx.codex_pin()` is unchanged. It returns only what `deps.resolve_codex_pin` returns, never `_UNBOUND`.
- *(AR7, binding.)* Add `_record_floor_tiers(repo_root, *, repo, pr, head_sha, base_sha) -> list[tuple[str, Optional[str]]]`. For each vendorset in `VENDORSETS` order it calls `load_record(..., base_sha=base_sha, vendorset=vs, codex_pin=_UNBOUND)` and, for each non-`None` result, appends `(vs, rec["tier"])`. It returns **only** these pairs, never a record dict, so an unbound record object never leaves it. `tier` may be `None` (a `pending-stuck` hold); callers filter. It does private-file reads only and the caller must hold `head_lock`.

**The only places allowed to reference `_UNBOUND`** are its definition, `load_record`, the `find_records` guard and `_record_floor_tiers` *(AR7)*. *(Extended in D8.1 item 4: `_tiered_record_exists` is also allowed, and is referenced only by `_count_pending_locked`; U1(a), as updated in D8.5, pins the extended list.)* `approval_gate` and `_refresh_record_floor_locked` call `_record_floor_tiers` and never name `_UNBOUND`. Test U1 pins this list. No other module may import it.

#### D7.2 The gate: floor from unbound records, authorization from bound records only

*(Revised by AR7.)* Inside the existing `head_lock` block in `approval_gate`, with nothing else moving:

1. `found` is built exactly as on `e86e3dd03` (`:1857-1872`): bound `load_record` calls with the pre-resolved `codex_pin`. **No line of that comprehension changes.** `codex_pin` is still resolved once, before the lock (A14 is unchanged).
2. In the same `with` block, add `floor_pairs = _record_floor_tiers(repo_root, repo=repo, pr=pr, head_sha=head_sha, base_sha=base)`. A legacy or stale-pin record is still subject to every structural and same-head/same-base check. Only the pin check is skipped. Both reads are under one `head_lock`, and every record writer (`_review_and_record`, `_count_pending_locked`, `mark_hold_label`) writes only under that lock, so the two reads see the same files. A bound record is always also structurally valid, so `floor_pairs` covers `found`.
3. **Floor.** `record_tiers = [t for _, t in floor_pairs if t is not None]`. `raise_floor`, `stored`, `tier`, `needed` and `stored_floor` (the raise-write decision) are otherwise computed as today. The floor is therefore `max(argv, raise floor, every structurally valid same-head/same-base record tier)`, which is the pre-S2 floor.
4. **Authorization** uses bound records only: `rec = found.get(needed)` and `_gate_refusal(found, needed, rec)`. These are unchanged expressions. The gate holds no unbound record object, so no edit to these lines can reach one.
5. **Diag.** The keys are unchanged. `tier_sources["records"]` becomes `[{"vendors": vs, "tier": t} for vs, t in floor_pairs]` (the floor's inputs, `None` tiers included exactly as today, so a reader can see why the floor is HIGH). `record_path` and the `_DIAG_RECORD_FIELDS` values come from `rec`, which is bound, so a stale record never appears as the gate's record. When no record is stale, `floor_pairs` equals today's list item for item and every diag value is byte-identical to today's (`test_pr_review_resolution.py:1137` is unchanged).

For F1's example the result is: the floor is HIGH, `needed` is `agy+codex`, `found` has no `agy+codex` record, and a lower final exists. The gate refuses with `second_review_tier_raise`, which is the same reason and the same `overseer.md` handling as any other floor raise.

#### D7.3 The phase lifts its tier to the stored-record floor

Without this, the gate demands HIGH while the phase keeps computing MEDIUM from the classifier plus raise (`_refresh_raise_locked`, `:1355`). The phase keeps reusing the valid `agy` record and never refreshes the stale HIGH review, so the PR stalls permanently.

- Add `_refresh_record_floor_locked(ctx: _Ctx) -> None`, next to `_refresh_raise_locked`:
  - Return without change if `ctx.head`, `ctx.base` or `ctx.tier` is `None`.
  - *(AR7)* Call `_record_floor_tiers(ctx.root, repo=ctx.slug, pr=ctx.pr, head_sha=ctx.head, base_sha=ctx.base)` and collect the non-`None` tiers. The helper is the single floor source shared with the gate.
  - Let `candidate` be the highest by `TIERS.index`. If there is none, or it is `<=` `ctx.tier`, return. It **never lowers**, exactly like `_refresh_raise_locked`. (`_record_consistent` guarantees every non-`None` stored tier is in `TIERS`, so `TIERS.index` cannot raise.)
  - Otherwise set `ctx.tier = candidate` and `ctx.vendorset = required_vendorset(candidate)`. If `ctx.tier_sources` is not `None`, set `ctx.tier_sources["record_floor"] = candidate`. *(AR8: the key is `record_floor`, not `records`, because the gate diag already uses `tier_sources["records"]` for a list of `{vendors, tier}`; one name must not carry two shapes.)* That key is added only when a lift happens, so records and results without a lift are unchanged.
- **Call sites.** Call it immediately after **each** existing `_refresh_raise_locked(ctx)` call, inside the same guard *(AR9)*:
  - `_run` (`:1730`), before `_review_and_record`;
  - the unlocked branch of `_count_pending` (`:1440`), inside the existing `if ctx.vendorset is not None:` block, before `_count_pending_locked`. In production this branch is reached with a known tier only from `_run`'s `KeyedLockUnavailable` handler (`lock-unavailable`), where `ctx.base` is set. The `lock_held=True` path needs no call: it is reached only from inside `_run`'s locked block, after the `_run` lift.

  Both lifts are monotone, so their order does not matter. Raise-then-records is specified for determinism.
- **Lock and I/O.** It runs under the same `head_lock` the caller already holds. It does private-file reads only: at most three record reads bounded by `RECORD_MAX_BYTES`, plus the existing findings-shape check for a `request_changes` record. The gate already does the same reads under the same lock. It starts **no resolver subprocess** (`_UNBOUND` skips resolution) and makes no write. It needs no new timeout and no new lock.
- **Effect on F1's case.** The phase lifts to HIGH. `_review_and_record`'s bound `load_record` at `agy+codex` misses the stale record, so a fresh HIGH review runs with `--tier HIGH`. The result atomically replaces the stale file at the same path with the current pin. The next gate call finds a bound HIGH record, and there is no stall.

#### D7.4 Reuse path and pending counter: no change

- `_review_and_record`'s reuse (`:1562-1572`) and `_count_pending_locked`'s stuck reuse and collision reads (`:1391-1418`) stay **bound** through `ctx.codex_pin()`. They now see the lifted `ctx.vendorset` because of the D7.3 call sites. No line in them changes. *(Superseded in part by D8.1: the `vendorset is None` collision read in `_count_pending_locked` becomes the unbound `_tiered_record_exists` check.)*
- In the stuck case with a stale HIGH record, the existing A11 behaviour now applies at the lifted vendorset. The stale record is not reused, and a `pending-stuck` hold is written at `agy+codex` with `tier` HIGH. That hold keeps the floor at HIGH and authorizes nothing.
- `_read_counter`/`_clear_counter`, the held-label path (`find_records`, bound), `marker_record` and `mark_hold_label` (`codex_pin=None`) are unchanged.

#### D7.5 F2 fix

In `_write_record`, both fields become `codex_pin.<field> if status == "final" and codex_pin is not None and "codex" in vendors_run else None`. Nothing else changes. D5's `review-failed` guard in `_review_and_record` (`:1623-1624`) stays as it is; narrowing it is out of scope.

#### D7.6 Tests (round 1, in `tests/automation/test_overseer_second_review.py`)

Fixtures: the harness fake resolver returns the current pin `m2`. A "stale HIGH" record is an `agy+codex`, tier HIGH record, same head and same base, written with `codex_model = m1`. Each gate test runs once with a stale **`approve`** and once with a stale **`request_changes`** (`vendors_run == ["agy", "codex"]`, valid findings file), and once with a **legacy** HIGH record (no `codex_*` keys). There is no raise file unless a test says otherwise.

| ID | Test |
|---|---|
| G1 | Gate. A valid `agy` MEDIUM `approve` plus a stale HIGH, `argv_tier="MEDIUM"`. Asserts: `ok is False`; `reason == "second_review_tier_raise"`; `diag["required_tier"] == "HIGH"`; `diag["required_vendors"] == "agy+codex"`; `diag["record_path"] is None` and `diag["verdict"] is None`; `{"vendors": "agy+codex", "tier": "HIGH"}` in `diag["tier_sources"]["records"]`; `raise_written is False`. This is the F1 reproduction: on `e86e3dd03` it returns `ok is True`. |
| G2 | Gate. A stale HIGH `approve` only, `argv_tier="HIGH"`. Asserts: `ok is False`; `reason == "second_review_record_missing"`; `required_tier == "HIGH"`; the diag record fields are `None`; `raise_written is False`, because the stored floor already equals argv. This proves the unbound record feeds the floor but never authorizes. |
| G3 | Gate control. The same fixtures as G1 and G2, but the HIGH record carries `m2`. G1 gives `ok is True` with `rec` as the `agy+codex` record, and G2 gives `ok is True`. When nothing is stale, `diag` equals the pre-D7 diag. |
| P1 | Phase. The G1 fixtures, the classifier at MEDIUM, no raise. `run()` calls the runner exactly once, with `--tier HIGH`. The result has `tier == "HIGH"`, `vendors == "agy+codex"` and `reused: false`. The new `agy+codex` record has `codex_model == "m2"` and `tier_sources["record_floor"] == "HIGH"` *(AR8)*. Then `approval_gate(argv_tier="MEDIUM")` with the same pin gives `ok is True` (no stall, end to end). |
| P2 | Phase never lowers. A valid `agy` MEDIUM record, the classifier at HIGH: the tier stays HIGH and `tier_sources` has no `"record_floor"` key. A bound valid HIGH `approve` with the classifier at MEDIUM: the result has `reused: true`, the tier is HIGH, and the runner and worktree are each called zero times. |
| P3 | Phase, second call site. `_stuck_ctx(h, vendorset="agy", tier="MEDIUM")` with the G1 fixtures, the counter at `PENDING_STUCK_AT - 1`, and `_pend(ctx, "fetch-failed")` (unlocked path). The result is a `pending-stuck` hold at `agy+codex` with tier HIGH, **not** a reused `agy` approve. Removing the D7.3 call at `:1440` makes this fail. |
| P4 | `_refresh_record_floor_locked` on a ctx with a counting fake resolver and a stale HIGH record: zero resolver calls and no file written (directory listing unchanged). |
| U1 | Unbound isolation *(AR7)*. (a) An AST scan of `overseer_second_review.py`: every `Name` node `_UNBOUND` lies inside the module-level assignment, `load_record`, `find_records` or `_record_floor_tiers`, and nowhere else (in particular not in `approval_gate` or `_refresh_record_floor_locked`). Every `Name` node `_record_floor_tiers` outside its own definition lies inside `approval_gate` or `_refresh_record_floor_locked`. A grep over `scripts/` finds `_UNBOUND` in no other file. (b) `find_records(..., codex_pin=_UNBOUND)` raises `ValueError`. (c) For a stale HIGH record, `load_record` with `codex_pin=_UNBOUND` returns it. With the default, with `None`, and with `m2`, it returns `None`. This pins that the default still binds. (d) `_record_floor_tiers` on a stale HIGH record returns `[("agy+codex", "HIGH")]`, and no element is a `dict`. An AST check of its return shape is not required; the annotation plus (d) suffice. |
| W1 | F2. `_write_record(status="hold", verdict="hold", reason="binary-unreviewed", vendors_run=("agy", "codex"), codex_pin=CodexPin("m2", "high"), ...)` persists `codex_model is None and codex_effort is None`. Run a phase variant too: a faked `classify_run` hold outcome with codex in `vendors_run` gives a hold record with null fields. The control, a `final` with codex (A1), stays non-null. |

**Mutation note.** These are the mutants the tests must kill:

| Mutant | Killed by |
|---|---|
| The gate floor read from `found` instead of `floor_pairs` *(AR7)* | G1, G2 |
| `_record_floor_tiers` called with the bound pin instead of `_UNBOUND` | G1, G2, P1, U1(d) |
| `load_record` skipping the pin check for `_RESOLVE` or `None` instead of only `_UNBOUND` | U1(c), A13 |
| The `find_records` guard removed | U1(b) |
| Either D7.3 call site removed | P1 (`_run`), P3 (`_count_pending`) |
| The lift comparison inverted so it lowers | P2 |
| The `status == "final"` condition dropped from D7.5 | W1 |

*(AR7.)* The iteration-2 equivalent mutant `_gate_refusal(structural, ...)` no longer exists: the gate holds no unbound record dict. The HIGH bar of at least 75% applies to the delta.

#### D7.7 Startup-gap recovery and affected sign-offs

*Should this have been settled in the initial design?* **Yes.** D6's gate row in iteration 1 specified "a stale pin makes the record absent" without separating the floor from authorization, and D5 contradicted the ADR's `final` condition. The worker should open, or annotate under #2631, a `startup-artifact-gap` note citing D7.

Affected sign-offs: every inner-loop sign-off on `e86e3dd03` (code-reviewer, security-reviewer, reliability-reviewer, unit-test, risk-assessor) approved `approval_gate`, `load_record`, `_write_record` and the `_run`/`_count_pending` lift sites against the old contract. They are **orphaned for those functions** and must re-review the D7 delta. Their approvals of D1-D2a (`vendor_invoke.sh`, `run_second_review.sh`, the resolver) are untouched by D7 and **stand**. The full-range second review must be re-run on the final head.

### D8. Final second-review findings (iteration 3)

Source: the final full-range second review `.claudetmp/second-review/step2631-S2-20261214T095022.md`. Codex errored at runtime, and agy returned `request_changes`. The worker verified all four findings against the code. D8 covers H1, M1, L1 and L2 only. Line numbers in D8 are against `9b21afe44`.

```
RISK: HIGH
CONFIDENCE: MEDIUM-HIGH
BLAST RADIUS: _count_pending_locked's pre-classification (vendorset None) collision check;
  one new private bool helper; the resolver call moves out of head_lock in _run and the
  unlocked _count_pending. No result-line, marker, diag-key, audit-event, refusal-reason,
  record-field or CLI change. approval_gate, load_record, _write_record,
  _record_floor_tiers and _refresh_record_floor_locked do not change.
Change classification: additive (contract correction). The H1 fix restores the
  pre-S2 behaviour: no final record at the target is overwritten by a tierless hold.
  (AR10) It also closes the pre-existing case on main where a tier-carrying hold at the
  target was overwritten by a tierless hold. Both changes only tighten the floor.
```

#### D8.1 H1: the pre-classification collision check ignores the pin

**Defect (confirmed).** `_count_pending_locked` (`:1433-1492`) handles `ctx.vendorset is None` in its `else:` branch. That case covers the counted pendings raised before classification: `fetch-failed` and `base-unresolved` in `_run`, before `:1785`. The branch's collision read (`:1472-1479`) is a **bound** `load_record` at `target = "agy+codex"` with `codex_pin=ctx.codex_pin()`. Three kinds of `agy+codex` final read as "no collision" there: one bound to a stale pin, a legacy one, and any codex-bound final when the pin is unresolved (`None`). For each of them the branch falls through to `_write_record(status="hold", reason="pending-stuck", vendorset="agy+codex")` with `ctx.tier is None`. That replaces the final with a hold whose `tier` is `null`. `_record_floor_tiers` then returns `("agy+codex", None)`, and both floor readers filter that pair out (D7.2 step 3, D7.3). With the G1 fixture (a valid `agy` MEDIUM `approve` plus a stale `agy+codex` HIGH record), `approval_gate(argv_tier="MEDIUM")` afterwards floors at MEDIUM, finds the `agy` approve, and returns `ok is True`. That re-opens F1. Before S2 the read had no pin, so it found the final and returned without writing.

**Fix.**

1. *(Revised by AR10.)* Add `_tiered_record_exists(repo_root, *, repo, pr, head_sha, vendorset) -> bool` next to `_record_floor_tiers`. Its body is a single call, `load_record(repo_root, repo=repo, pr=pr, head_sha=head_sha, vendorset=vendorset, codex_pin=_UNBOUND)`, with no `base_sha`. It returns `rec is not None and rec["tier"] is not None`, a `bool` only, so no record object leaves it (AR7). Like `_record_floor_tiers`, it reads private files only, starts no resolver subprocess, and its caller must hold `head_lock`.
   - *Why the predicate is `tier is not None` (AR10).* `_record_consistent` (`:471-480`) admits `tier is None` only for `status == "hold"` with `reason == "pending-stuck"`. Every structurally valid `final` therefore carries a tier, so the predicate covers every final that the draft's `status == "final"` covered (H1). It also covers a tier-carrying non-final hold (for example a `vendor-unavailable:agy` hold at `agy+codex`, tier HIGH). On `main`, such a hold is replaced by a tierless hold, and the floor drops from HIGH. In words: **a tierless pending-stuck hold may replace only an absent record or another tierless pending-stuck hold.**
   - *Why there is no `base_sha` (AR11).* In production the `vendorset is None` branch is reached only before `_run` sets `ctx.base` (`fetch-failed`, `base-unresolved`). The base is therefore always unknown there, so an any-base read is the only read available, not merely the current behaviour. A tier-carrying record at a different base is kept rather than overwritten. It does not floor the current base (both floor readers pass `base_sha`), and the first classified run overwrites it through the `vendorset is not None` branch or a fresh review, exactly as before.
2. In `_count_pending_locked`, replace the `if vendorset is None:` guard, the bound `collision = load_record(...)` read and its `collision is not None and collision["status"] == "final"` test (`:1471-1480`) with the single condition `if vendorset is None and _tiered_record_exists(ctx.root, repo=ctx.slug, pr=ctx.pr, head_sha=ctx.head, vendorset=target):`. The body is unchanged. It returns the existing tierless hold **result**, `_result(ctx, verdict="hold", status="hold", reason="pending-stuck", tier=None, vendors=None)`. It writes **no** record, does not clear the counter, and emits no audit event. That is exactly what happens today for a bound final. No other line of the function changes. In particular, the `vendorset is not None` branch, its bound `existing` read (`:1454-1468`) and the fall-through `_write_record` call stay as they are.
3. **Result in that case:** the caller receives `verdict=hold, status=hold, reason=pending-stuck, tier=null, vendors=null`, the same closed result as for a bound collision today. The stored record keeps its bytes: a final (stale, legacy, or unbound because the pin is unresolved), or *(AR10)* a tier-carrying hold. Its tier therefore keeps flooring both the gate (D7.2) and the next phase run (D7.3). Once classification succeeds, the phase lifts to that tier, the bound read misses, and a fresh review replaces the record. That is the D7.3 fixed point. *(AR10.)* When the kept record is a hold, the held-label path (`find_records`, which does not bind holds) still finds a hold for the head. It reports the stored hold's reason instead of `pending-stuck`. Both are holds that route to a human, and `overseer.md` handles both through the same HUMAN_REQUIRED path.
4. **AR7 list.** The places allowed to reference `_UNBOUND` become: its definition, `load_record`, the `find_records` guard, `_record_floor_tiers` and `_tiered_record_exists`. `_tiered_record_exists` is referenced only by `_count_pending_locked`. U1(a) is updated to match (D8.5).

**The `vendorset is not None` branch is safe as built. No change.** Production reaches it only with `ctx.tier` set (`ctx.vendorset` is derived from it at `:1790`, and both lifts set the pair together) and with `ctx.base` set (`:1785` precedes `:1790`). On both of its call paths, `_refresh_record_floor_locked` has already run under the **same** `head_lock`:

- `lock_held=True` is reached only from `_review_and_record`, inside `_run`'s locked block, after the lift at `:1795`;
- the unlocked path performs the lift at `:1504`, inside its own `with` block.

The lift reads the same `(head, base)` records with the pin ignored, so `ctx.tier` is at least the tier of any structurally valid record at `ctx.vendorset` for that base. When the bound `existing` read misses a stale final, the hold written over it carries `tier = ctx.tier`, which is at least the stale tier. The floor after the write is therefore never lower than before, and neither record authorizes anything. A record at the same path with a different base is not in the floor, because the floor binds `base_sha`. It is overwritten exactly as before S2. The defensive sub-case `vendorset is not None and base is None` (the `else:` with a non-`None` vendorset) is unreachable in production and is not changed. D8.5 pins the safe branch by extending P3.

#### D8.2 L2: prime the pin before taking `head_lock`

**Defect (confirmed).** `ctx.codex_pin()` is resolved lazily on first use. In `_run`, the first use is `_review_and_record`'s bound read (`:1626-1634`), inside `head_lock` (`:1793`). In the unlocked `_count_pending` (`:1501`), it is `_count_pending_locked`'s bound read. Both spawn the bash resolver (30 s timeout) while the lock is held. That is contrary to AR3's rule that no resolver subprocess runs under `head_lock`.

**Fix.** Resolve it once, before the lock, at exactly the two places where the locked section will call `ctx.codex_pin()`:

1. `_run`: immediately before the `try:` that encloses `with head_lock(...)` (`:1792`), after `ctx.vendorset` is set, call `ctx.codex_pin()` **unconditionally** and discard the result. Every path through that lock reaches `_review_and_record`, whose first statement reads with the pin.
2. `_count_pending` (unlocked branch): immediately before its `try:` (`:1500`), `if ctx.vendorset is not None: ctx.codex_pin()`. After D8.1 the `vendorset is None` branch never calls `ctx.codex_pin()`. The `vendorset is not None` branch always does, for every vendorset, because the argument is evaluated before `load_record` decides whether the record is codex-bound. The condition is therefore `vendorset is not None`, **not** "vendorset includes codex". Keying on codex would leave the `agy` case resolving under the lock. A lift inside the lock can only change one non-`None` vendorset to another, so the prime still covers it.

`_Ctx.codex_pin()` is unchanged. It caches, including `None`, so the in-lock calls become cache hits, and D6's "resolved once per run" holds: A14's counts are unchanged. The held-label `find_records` call (`:1763`), `approval_gate` (already pre-lock) and `mark_hold_label` (`codex_pin=None`) are unchanged. No in-lock code adds an assertion. The L2 tests pin the invariant.

#### D8.3 M1: U1 also covers `load_record`'s default

U1(c) covered `codex_pin=_UNBOUND`, `None` and an explicit pin, but never the omitted argument (`_RESOLVE`), which resolves through the module-level `resolve_codex_pin(_MODULE_TOOLS_ROOT)` and not through `Deps`. U1 gains part (e) (D8.5). It is a test-only change.

#### D8.4 L1: W1's phase-level variant

D7.6 W1 required a phase variant, a faked `classify_run` hold outcome with codex in `vendors_run`, and only the `_write_record` unit form was built. W1 gains part (b) (D8.5). It is a test-only change.

#### D8.5 Tests (round 1, in `tests/automation/test_overseer_second_review.py`)

The fixtures are the D7.6 ones. `_stale_high(h, kind)` builds the G1 fixture, with `kind` in `_STALE_KINDS` (`approve`, `request_changes`, `legacy`), the harness pin `PIN2`, and `_gate` as defined. "Under lock" means: the test monkeypatches `osr.head_lock` with a wrapper context manager that increments a depth counter around the real `head_lock`, and the harness resolver records that depth on each call.

| ID | Test |
|---|---|
| H1a | **The agy regression (phase level).** `_stale_high(h, kind)` for each kind. Record the `agy+codex` file's bytes. Set the harness so that the head object is missing and the fetch fails (the `h.objects, h.worktree_rc = "missing", 3` setting used by the counter test near `:915`). Then call `h.run()` `PENDING_STUCK_AT` times. Every run is pre-classification, so `ctx.vendorset is None`. The last result has `verdict == "hold"`, `reason == "pending-stuck"`, `tier is None` and `vendors is None`. The `agy+codex` file's bytes are unchanged. One more `h.run()` leaves them unchanged as well. Then `_gate(h, monkeypatch, "MEDIUM")` gives `ok is False`, `reason == "second_review_tier_raise"`, and `diag["required_tier"] == "HIGH"`. On `9b21afe44` the file is replaced by a tierless hold and the gate returns `ok is True`. |
| H1b | **Unresolved pin (unit level).** Write a current-pin HIGH `approve` with `_high_codex_review(h, pin=PIN1)`. Create `ctx = _stuck_ctx(h, base=None, vendorset=None, tier=None)` with the harness pin set to `None`. Drive `osr._count_pending(ctx, "fetch-failed", lock_held=False)` `PENDING_STUCK_AT` times. The last call returns the tierless `pending-stuck` hold result, the file's bytes are unchanged, the counter file still holds `PENDING_STUCK_AT` (it is not cleared), and `_record_floor_tiers(..., base_sha=MB)` contains `("agy+codex", "HIGH")`. |
| H1c | *(Revised by AR10.)* **Control: a tierless pending-stuck hold is still overwritten.** Make an `agy+codex` `pending-stuck` hold with `tier` null (the record the `vendorset is None` branch itself writes; produce it by driving H1b's ctx to `PENDING_STUCK_AT` once with no record present). Reset the counter to `PENDING_STUCK_AT - 1` and drive one more call with the harness pin `PIN2`. That call takes the write path: the counter file is cleared, which `_write_record` does and the collision return does not, and `h.record("agy+codex")["reason"] == "pending-stuck"` with `tier is None`. The existing D7 N1 (no record, so it writes) stays unchanged and still passes. |
| H1d | *(AR10)* **A tier-carrying hold is kept.** Write an `agy+codex` hold that is structurally valid, not final, `reason == "vendor-unavailable:agy"`, `tier == "HIGH"`, same head and base `MB`, next to a valid `agy` MEDIUM `approve` (the G1 shape with a hold in place of the stale final). Record the hold's bytes. Drive H1b's ctx (harness pin `PIN2`) to `PENDING_STUCK_AT`. The last call returns the tierless `pending-stuck` hold result, the hold's bytes are unchanged, the counter is not cleared, `_record_floor_tiers(..., base_sha=MB)` contains `("agy+codex", "HIGH")`, and `_gate(h, monkeypatch, "MEDIUM")` gives `ok is False` with `diag["required_tier"] == "HIGH"`. On `9b21afe44`, and on `main`, the hold is replaced by a tierless hold and the gate floors at MEDIUM. |
| P3 (extended) | The `vendorset is not None` branch's safety (D8.1). After D7 P3's third call, additionally assert that `h.record("agy+codex")["tier"] == "HIGH"`, that `_record_floor_tiers(..., base_sha=MB)` contains `("agy+codex", "HIGH")`, and that `_gate(h, monkeypatch, "MEDIUM")` gives `ok is False` with `diag["required_tier"] == "HIGH"`. A11 additionally asserts `h.record("agy+codex")["tier"] == "HIGH"`. |
| L2a | `_run` prime. With the head-lock depth wrapper, `_stale_high(h, "approve")` and then one `h.run()` (a fresh HIGH review, as in P1): exactly one resolver call, at depth 0. The A4 path (a reused record) gives one call, also at depth 0. |
| L2b | `_count_pending` prime. `_stuck_ctx(h, vendorset="agy", tier="MEDIUM")` with a fresh `_Ctx` (pin not yet resolved) and the G1 fixture. Drive the unlocked `_count_pending(..., "lock-unavailable", lock_held=False)` to `PENDING_STUCK_AT`. Every resolver call is at depth 0, and there is exactly one in total. |
| L2c | No resolution without a vendorset. H1b's setup with the harness pin `PIN2` and a counting resolver: there are zero resolver calls over all `PENDING_STUCK_AT` calls. |
| U1 (updated) | (a) The allowed `_UNBOUND` users add `_tiered_record_exists`. Every `Name` node `_tiered_record_exists` outside its own definition lies inside `_count_pending_locked`. (e) *(M1)* `_stale_high(h, "approve")`, `kw` as in (c), no `codex_pin` argument. Monkeypatch `osr.resolve_codex_pin` with a counting fake that records its argument. With the fake returning `PIN2`, `osr.load_record(h.root, **kw) is None`. With it returning `PIN1`, the result is the record, with `codex_model == "m1"`. Each call invokes the fake exactly once, with `osr._MODULE_TOOLS_ROOT`. |
| W1 (b) | *(L1)* Phase level. `h.set_tier("HIGH")`, `h.pin = PIN2`. Monkeypatch `osr.classify_run` to return `osr._hold("binary-unreviewed", vendors_run=["agy", "codex"], files_reviewed=1, binary_files=1)`. `h.run()` gives `verdict == "hold"` and `reason == "binary-unreviewed"`. `h.record("agy+codex")` has `status == "hold"`, `vendors_run == ["agy", "codex"]`, `codex_model is None` and `codex_effort is None`. The control (A1, a final with codex) stays non-null. |

**Mutation note.** These are the mutants the tests must kill:

| Mutant | Killed by |
|---|---|
| `_tiered_record_exists` reads bound (`_RESOLVE`, `None` or `ctx.codex_pin()`) instead of `_UNBOUND` | H1a, H1b |
| The collision test reverted to the bound `load_record` read | H1a, H1b |
| `_tiered_record_exists` drops the `tier is not None` test, so any valid record counts *(AR10)* | H1c |
| `_tiered_record_exists` narrowed back to `status == "final"` *(AR10)* | H1d |
| `_tiered_record_exists` inverted, or the collision `if` negated | D7 N1, H1a |
| The collision branch writes the hold anyway (body replaced by a fall-through) | H1a, H1b |
| `_run`'s prime removed | L2a |
| `_count_pending`'s prime removed | L2b |
| `_count_pending`'s prime made unconditional, or its condition inverted | L2c (and L2b if inverted) |
| `load_record` treats `_RESOLVE` as `_UNBOUND`, or skips resolution for the default | U1(e) (`PIN2` case) |
| `load_record` resolves the default but never matches | U1(e) (`PIN1` case) |
| The D7.5 `status == "final"` condition dropped | W1(a), W1(b) |

The HIGH bar of at least 75% applies to the delta. `_tiered_record_exists`'s missing `base_sha` (any-base semantics, carried over unchanged from the current collision read; AR11) is not mutation-tested: a mutant can only pass `ctx.base`, which is `None` in every production call of that branch, so the mutant is equivalent.

#### D8.6 Startup-gap recovery and affected sign-offs

*Should this have been settled in the initial design?* **Yes, in D7.** D7.4 declared the pending counter "no change" and reasoned only about the lifted-vendorset stuck path. It missed that the `vendorset is None` collision read was also bound, so the D7.2 floor could still be erased through it. The worker should annotate the D7 `startup-artifact-gap` note under #2631 to cite D8.1.

Affected sign-offs on `9b21afe44`:

- The code-reviewer, security-reviewer, reliability-reviewer, unit-test and risk-assessor sign-offs approved `_count_pending_locked`, `_count_pending` and `_run` against D7.4's "no change" contract and AR3's unenforced pre-lock rule. They are **orphaned for those three functions** and must re-review the D8 delta.
- Their approvals of `approval_gate`, `load_record`, `_write_record`, `_record_floor_tiers`, `_refresh_record_floor_locked` and D1-D2a are untouched by D8 and **stand**.
- M1 and L1 are test-only and change no contract. The unit-test sign-off covers them with the re-review.
- The architect's D7 approval of D7.4 ("no line changes") is superseded for the `vendorset is None` branch only.
- *(AR10.)* The tier-carrying-hold case predates S2. It is a gap in the TD-2357-S1b pending-counter design, which protected only finals. The TD-2357-S1b sign-offs on `_count_pending_locked` stand for what they reviewed, which is the behaviour on `main`. AR10 changes the same condition that D8.1 already rewrites, so it orphans no sign-off beyond the three functions above. The worker should note it on the same `startup-artifact-gap` annotation under #2631, citing ADR-2357 AD-9 (the floor) and TD-2357-S1b (the counter).
- The full-range second review must be re-run on the final head, with Codex actually running. The `095022` run's Codex runtime error means that run does not satisfy the HIGH two-vendor requirement on its own.

## 3. Files to change

| File | Change |
|---|---|
| `scripts/oversight/lib/vendor_invoke.sh` | D1: add `_vendor_invoke_resolve_codex_pin` and `vendor_invoke_codex_pin`. In the `codex)` branch, replace only the two `local cfg_*=` lines (AR1). Update the MODEL PIN comment block to name the new public function. |
| `scripts/run_second_review.sh` *(AR2)* | D2a only: under `--authority`, save `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT` around `source scripts/framework/config.sh` and restore them afterwards. No other change. |
| `tests/oversight/test_vendor_invoke_codex_pin_gaps.py` or a new `tests/automation/test_run_second_review_pin_isolation.py` *(AR2)* | Test C1. |
| `docs/v0.7.0/ADR-2357-overseer-second-review.md` | The architect's amendment (already written, 2026-12-14). The S2 code PR removes the amendment's opening "designed and approved, not yet implemented" status paragraph and makes no other ADR change. |
| `scripts/automation/lib/overseer_second_review.py` | D2-D8: D2-D6; D7 (the unbound floor read, the floor lift sites, the F2 hold fields); D8 (the floor-preserving pending-stuck write, the pin primed before `head_lock`). |
| `tests/automation/test_overseer_second_review.py` | §4, plus the D7.6 and D8.5 test tables. Update the harness so `Deps` carries a fake `resolve_codex_pin`, by default `CodexPin("gpt-6.2-sol", "high")`. Update any hand-built `agy+codex` final fixture to carry the fields. |
| `tests/oversight/test_vendor_invoke_codex_pin.py` | §4 B-tests. |
| `tests/automation/test_osr_phase.py`, `test_pr_review_*.py`, `test_merge_authority_cli.py` | Only if a fixture there hand-builds an `agy+codex` final record. Add the two fields, valued from the real resolver. No assertion changes. |
| `SCRIPTS-INDEX.md` | Regenerate (`scripts/framework/regen_all.sh`) if the new public function changes it. |

**Must NOT change:**

- #2631 items 5, 8, 20 and 26-32;
- `run_second_review.sh` apart from the D2a save and restore (AR2), `second_review_logic.py`, and the `model_rejected`/`model_mismatch` mapping;
- any line of the `codex)` launch branch in `vendor_invoke.sh` apart from the two `local cfg_*=` lines (AR1);
- `SCHEMA`, `RESULT_KEYS`, `_DIAG_KEYS`/`_DIAG_RECORD_FIELDS`, the marker grammar, the audit event, and the record filename or key;
- the defaults' values, and any codex launch argv or refusal text.

A "review-policy version" field is **not** added. No policy-version concept exists to bind to, so the field would be unverifiable.

## 4. Tests

**Phase tests (A), in `tests/automation/test_overseer_second_review.py`.** Each one uses the harness and an `agy+codex` HIGH head unless it says otherwise.

| ID | Test |
|---|---|
| A1 | A final `approve` record written with pin `(m1, high)`, then a run with the fake resolver returning `(m2, high)`. The runner is called once, the result has `reused: false`, and the new record has `codex_model == "m2"`. |
| A2 | The same as A1 but with the effort changed (`high` to `medium`). It is not reused. |
| A3 | A legacy `final approve` record: a valid record minus `codex_model`/`codex_effort`. `load_record` returns `None`. The run does a fresh review, the result has `reused: false`, and the file is replaced and now carries both fields. No hold and no pending. |
| A4 | Same pin: `reused: true`, zero runner and zero worktree calls. |
| A5 | A `final request_changes` record with codex in `vendors_run` and a changed pin. It is not reused. |
| A6 | MEDIUM (vendorset `agy`): a legacy `approve` record without the fields is reused, both under a changed pin and when the resolver returns `None`. |
| A7 | LOW (vendorset `none`): the `not-required` record is reused when the resolver returns `None`. |
| A8 | Mixed `request_changes` (`vendors_run == ["agy"]`) is written with `codex_model is None`. It is reused after a pin change. |
| A9 | The resolver returns `None`. A codex-bound `approve` is not reused. If the faked outcome has codex in `vendors_run`, the result is `pending reason=review-failed` and no record file is written or changed. |
| A10 | Stored values `codex_model` as `123`, `""`, `"M1 "`, `None`, and `codex_effort` as `"HIGH"`, each on an otherwise-matching record. Every one is a miss. |
| A11 | Pending-stuck reuse (`_stuck_ctx`): a stale-pin final is not reused, and the hold is written. |
| A12 | `mark_hold_label` returns 0 on an `agy+codex` hold record whose `codex_*` keys are null, under any pin. |
| A13 | `approval_gate`, with `resolve_codex_pin` monkeypatched: a stale-pin `approve` gives `ok is False, reason == "second_review_record_missing"`, and the same pin gives `ok is True`. |
| A14 | The resolver is called at most once per `run()`. Assert on a counting fake. |

**Resolver and bash tests (B).** B1-B4 are in `test_overseer_second_review.py`, run against the real `vendor_invoke.sh` with env set by monkeypatch. B5-B6 are in `tests/oversight/test_vendor_invoke_codex_pin.py`.

| ID | Test |
|---|---|
| B1 | Unset env: `resolve_codex_pin` equals the two `_VENDOR_INVOKE_DEFAULT_CODEX_*` values parsed from `vendor_invoke.sh`. Do not hard-code them in the test. |
| B2 | `HOS_CODEX_MODEL=foo-1.2`, `HOS_CODEX_EFFORT=low` gives `CodexPin("foo-1.2", "low")`. |
| B3 | Each of the following gives `None`, and the value appears in neither captured stdout nor stderr: an exported empty model; model `"a b"`; effort `"High"`; a credential-shaped model taken from a pattern in `_vendor_invoke_cred_patterns`. |
| B4 | A missing script (bogus `tools_root`) gives `None`, with no exception. |
| B5 | `vendor_invoke_codex_pin`: valid input prints exactly one `<m> <e>` line and returns 0. Invalid input prints nothing and returns 1. Run it with `shopt -s nocasematch` set by the caller. That state is preserved, and an upper-case effort is still invalid. |
| B6 | The existing pin tests still pass unchanged. That proves the refactored launch path is byte-identical. |
| B7 *(AR1)* | Same-source check: for each B2/B3 environment, the `(model, effort)` that `vendor_invoke codex` passes to a stub `codex` on `PATH` (argv `-m`, `-c model_reasoning_effort=`) equals `vendor_invoke_codex_pin`'s output. When the pin is invalid, the launch is refused as `model_config_invalid` and `vendor_invoke_codex_pin` returns 1. |
| C1 *(AR2)* | In a temp checkout whose `scripts/framework/config.sh` assigns and exports `HOS_CODEX_MODEL=weak-1` and `HOS_CODEX_EFFORT=low`, run `run_second_review.sh --authority` with a stub `codex`. (a) With both variables unset in the caller, the stub receives the defaults, and the fixed stderr line appears without either value. (b) With `HOS_CODEX_MODEL=foo-1.2` set by the caller, the stub receives `foo-1.2`. (c) In non-authority mode, the stub receives `weak-1`, which is today's behaviour and is unchanged. If a full authority run is impractical in the harness, the coder may put the save and restore in a small named function and test that function directly. A structural test must then also pin that the function's save and restore calls are the lines immediately before and after the `source scripts/framework/config.sh` line. |

**Mutation.** For a HIGH tier the bar is a score of at least 75% (human ruling of 2026-11-20). Write the A and B tests in round 1, per the HIGH-tier practice.

## 5. Risk tier

Expect **HIGH**: it is the merge-authority gate (CWE-863), and the change touches the codex launch path. The risk-assessor may raise it, but nothing here touches a protected surface or the human gate. The required reviewers are those for HIGH, plus a second review with agy and codex.

## 6. Architect decisions requested

1. **AD-A (schema v1 extension).** ADR-2357 lists the v1 record fields. Recommendation: amend that list with `codex_model, codex_effort` as optional-null fields, and record the D4 binding rule under "What is reusable". The alternative, a v2 bump, is rejected per D3 because of the shared `SCHEMA` constant and the spurious raise-file `HIGH` floor. Please confirm, or direct a correction note in the ADR instead.
2. **AD-B (holds unbound).** D4 exempts `hold` records from the binding. Recommended: yes, because holds never authorize anything, and binding them would hide holds from `mark_hold_label` after a pin change.
3. **AD-C (iteration 2, D7.2/D7.3): a stale codex-bound record is absent for reuse and authorization, but its tier still floors.** ADR-2357's amendment ("What is reusable") says such a record "is treated as absent, by the same rule as a base mismatch". D7 narrows that: it is absent for reuse and for G1c's verdict, but its tier still counts toward G1c's floor and the phase's tier, under the never-lowers rule. Please amend the ADR sentence. The TD does not edit the ADR.
4. **AD-D (iteration 2, D7.3 side effect).** The phase now also lifts to the tier of a **valid** stored record. Before, with a valid HIGH record and the classifier now at MEDIUM, the phase wrote a fresh `agy` MEDIUM review and G1c accepted the HIGH record. Now the phase reuses the HIGH record (P2). The gate outcome is the same, and there are fewer vendor calls. Recommended: accept, since it is the phase honouring the floor the gate already enforces. The alternative, lifting only on stale records, would let the phase and gate diverge again.

## 7. Architect review (2026-12-14, iteration 1): APPROVED WITH CHANGES

**AD-A: approved, as an amendment to v1.** The v2 bump is rejected for the reasons D3 gives. `SCHEMA` is one constant shared by records, result lines, the pending counter and raise files. A bump would invalidate every raise file and floor every PR at HIGH through `raise_invalid`, which is a fail-closed side effect unrelated to the defect. Adding fields does not weaken anything, for three reasons:

- `load_record` validates no closed key set;
- the binding demands exact equality with a freshly validated pin, so a legacy record, which has no keys, is a miss;
- rolling the code back only restores today's unbound behaviour, never something weaker.

The amendment is written in ADR-2357 ("Amendment (#2631 S2, architect 2026-12-14)"). The coder does not edit the ADR.

**AD-B: approved.** A hold never satisfies G1c (`_gate_refusal` requires `final`). The one reusable hold, `binary-unreviewed`, keeps `needs-human` on the PR and authorizes nothing. If holds were bound, a pin change would hide them from `mark_hold_label` and from the held-label path (`:1596-1602`), and the phase would re-review a PR that a human is holding. Holds are written with null `codex_*` keys, and those keys are never read.

**Fail-closed semantics: confirmed, after AR2.** The `_RESOLVE` default means no reader can skip the check by omission. An unresolved pin (`None`) invalidates every codex-bound record and refuses to write one (D5 `review-failed`). A legacy or malformed record falls through the existing "treat as absent" path, which means a fresh review. It never produces a hold, a pending or a refusal by corruption. The `pr_review.sh` environment-skew residual can only cause a refusal, so it is accepted (AR4). The one hole was write-side: the draft bound the pin that Python resolved, not the pin the run requested, and those differ when `config.sh` sets `HOS_CODEX_*` (AR2).

| # | Change | Status |
|---|---|---|
| AR1 | Scope ruling on `vendor_invoke.sh`. Shared private resolver, resolve-only. The launch-branch diff is limited to the two `local cfg_*=` lines. The public function validates through the existing validator. Test B7 added. | Applied (D1, §3, §4) |
| AR2 | Under `--authority`, `config.sh` may not change the codex pin (D2a). One small change to `run_second_review.sh`. Test C1 added. | Applied (D2, D2a, §3, §4) |
| AR3 | `mark_hold_label` passes `codex_pin=None`, so no resolver subprocess runs under `head_lock`. | Applied (D6) |
| AR4 | The skew residual's observable outcome is stated (a stall without a label, never an authorization) and accepted. | Applied (D6) |
| AR5 | The file count is now about 8-10, still within the 15-file limit. If the coder finds more fixtures under §3's last row, split by moving the `test_pr_review_*`/`test_merge_authority_cli` fixture updates into the same PR as a second commit, not a second slice. The binding must land atomically with its readers. | Direction |
| AR6 | The risk tier stays HIGH. `run_second_review.sh` is not a protected surface, so no CODEOWNER gate is added. The HIGH reviewer set (security, reliability, agy+codex second review) applies. Codex mediums on lines outside AR1/AR2 scope are filed against #2631, not fixed in S2. | Direction |

## 8. Architect review (2026-12-14, iteration 3, D7): APPROVED WITH CHANGES

**F1 diagnosis: correct.** On `e86e3dd03`, `approval_gate` derives `record_tiers` (`:1877`) from the bound `found`, so a stale-pin `agy+codex` record leaves the floor as well as the verdict. Before S2 the same record held the floor at HIGH. S2 must never make G1c weaker than `main`, so this is a defect, not a residual. The fix direction (floor from structurally valid records, verdict from bound records only) is right.

**F2 diagnosis: correct.** The ADR said `final` and the TD did not. The code followed the TD. D7.5 is the one-condition fix.

**AD-C: approved.** A stale codex-bound record is absent for reuse, for `find_records`/`marker_record` and for G1c's verdict. Its tier still counts toward G1c's floor and the phase's tier. This is the base-mismatch rule's real meaning: the record is not evidence that *this pin reviewed this head*. It **is** evidence that *this head was once judged to need that tier*. The pin carries no information about the tier. The ADR-2357 amendment is corrected (the "What is reusable" sentence, the AD-9 bullet and the startup-gap bullet).

**AD-D: approved.** The phase lifts to any structurally valid stored tier and never lowers. This removes a pre-S2 latent divergence as well: with a valid HIGH `request_changes` and the classifier now at MEDIUM, the old phase wrote a fresh `agy` approve that G1c could never accept (its floor was HIGH), so the PR stalled. The phase now reuses the HIGH `request_changes` and the overseer requests changes. That is the correct outcome. **This is not a product-boundary change.** What may merge is unchanged, because G1c already enforced this floor before S2. The only visible change is that the marker's `tier=`/`vendors=` for such a head reads HIGH instead of MEDIUM, which matches what the gate requires. Vendor calls go down, not up. No PM or human clearance is needed.

**Loop analysis (requested): no new loop.** The lift is `max` over the tiers of records keyed to the same `(head, base)`. The fresh review it triggers runs at the lifted vendorset and writes `tier = ctx.tier`, which is the lifted tier, at the same path. On the next cycle the floor is unchanged and the bound read hits, so this is a fixed point after one review. A repeat HIGH review needs the bound read to miss on every cycle. The only ways that can happen already exist on `e86e3dd03` and are bounded there: per-cycle pin skew (A1, by design), an unresolved pin (`review-failed`, bounded by the pending counter and then a `pending-stuck` hold), or a failed write. The classifier disagreeing with the stored tier cannot cause a repeat, because the classifier result is only an input to `max`. The ratchet effect (one transient `floor-error` HIGH makes the head HIGH until the next push) is the pre-S2 G1c behaviour and ends with a new head. A record at a different base does not lift, because the floor read passes `base_sha`.

**Phase helper under the caller's lock: approved.** The reads are bounded (at most three files at `RECORD_MAX_BYTES` plus one findings-shape read each) and start no subprocess, because `_UNBOUND` skips resolution. They make no write. The gate already does the same reads under the same lock. AR3's rule (no resolver subprocess under `head_lock`) is kept.

**`_UNBOUND` containment: necessary, not sufficient as drafted. AR7 makes it structural.** The iteration-2 gate builds a `structural` dict of unbound records and filters it into `found` in the same function. The guarantee that no authorization reads an unbound record then rests on G2 killing `rec = structural.get(needed)` and on U1's name scan. Neither scan catches a future edit that passes `structural` (or a value derived from it) into the verdict path under another name. The sentinel scan constrains where `_UNBOUND` is *named*, not where unbound *records flow*.

| # | Change | Status |
|---|---|---|
| AR7 | Unbound reads are confined to one private helper, `_record_floor_tiers`, which returns `(vendorset, tier)` pairs and never a record. `approval_gate` keeps its bound `found` comprehension unchanged and calls the helper for the floor in the same lock. `_refresh_record_floor_locked` calls the same helper, so the gate and phase floors have one source. `_UNBOUND` is named only in its definition, `load_record`, the `find_records` guard and the helper. The `_codex_binding_ok` extraction and the single-read derivation are withdrawn. The equivalent mutant disappears. U1 and the mutation table are updated. With this, no authorization path *can* hold an unbound record, because none ever leaves the helper. The cost is up to three extra private-file reads under a lock the gate already holds. | Applied (D7.1, D7.2, D7.3, D7.6) |
| AR8 | The phase's lift marker is `tier_sources["record_floor"]`, not `["records"]`. The gate diag already uses `records` for a list of `{vendors, tier}`. P1 and P2 are updated. | Applied (D7.3, D7.6) |
| AR9 | The `_count_pending` call site sits inside the existing `if ctx.vendorset is not None:` guard. The `lock_held=True` path needs no call, and the reason is stated. | Applied (D7.3) |

**D7.7 affected sign-offs: confirmed, with one addition.** The architect's own iteration-1 and iteration-2 register entries approved D6's gate row and the ADR's "treated as absent" sentence. Those two decisions are superseded by this iteration. The rest of AR1-AR6 stands. The ADR amendment's startup-gap bullet ("No sign-off is invalidated") is corrected to say that the S2 inner-loop sign-offs are orphaned for the D7-touched functions.

## 9. Architect review (2026-12-14, iteration 4, D8): APPROVED WITH CHANGES

**H1 diagnosis: correct.** On `9b21afe44` the `vendorset is None` collision read passes `codex_pin=ctx.codex_pin()`. A stale-pin final, a legacy final, or any codex-bound final when the pin is unresolved therefore reads as absent, and the fall-through writes a hold with `tier = None` at the same path. `_record_floor_tiers` yields `("agy+codex", None)`, both floor readers filter it out, and G1c floors at MEDIUM again. That re-opens F1 through a writer instead of a reader. D7's floor rule was stated for the readers only. The invariant that actually matters is about writers: **no write may replace a structurally valid record's tier at `(head, base)` with a lower or null tier.** D8.1 enforces it on the one path that broke it.

**Q1 (any-base): confirmed, with the reason corrected (AR11).** It is not only "the current behaviour". In production, `vendorset is None` implies `ctx.base is None`, because `_run` reaches the counted pends `fetch-failed` and `base-unresolved` before it sets `ctx.base` (`:1786`), and `lock-unavailable` always carries a vendorset. No base exists to bind. Keeping a different-base tier-carrying record instead of writing a tierless hold costs nothing: it does not floor the current base, and the first classified run overwrites it. The mutant that passes `ctx.base` is equivalent, as D8.5 states.

**Q2 (tier-carrying non-final hold): widen in S2 (AR10).** The defect is real and predates S2. `_record_consistent` lets a hold carry a tier, the floor counts it, and the `final`-only check lets a tierless hold replace it. I rule to fix it here, for three reasons:
- **It is the same line.** D8.1 already rewrites this condition and the helper's predicate. Fixing only finals would ship a predicate known to be one clause short of the invariant stated above.
- **AR6's file-don't-fix rule does not apply.** That rule covers lines *outside* S2's scope. After D8 this line is in scope.
- **The fix only tightens.** The predicate becomes `tier is not None`. `_record_consistent` makes "final" a strict subset of "carries a tier", so H1's protection is unchanged. The only new effect is that a tier-carrying hold is kept, and with it the tier that G1c already counted before the write. It authorizes nothing. It only stops one write from erasing that tier.

The helper is renamed `_tiered_record_exists` and still returns only a `bool` (AR7). The predicate is stated once, in words, in D8.1: a tierless pending-stuck hold may replace only an absent record or another tierless pending-stuck hold.

H1c is rewritten as a tierless-hold control, because the A12 `vendor-unavailable:agy` hold it used carries a tier and would now be kept. H1d is added, and the mutation table gains the narrow-back mutant.

**Product-boundary check: none.** What may merge is narrowed to the floor G1c already defines, and the result line is unchanged. The one visible difference is that, for a head held this way, the held-label path reports the stored hold's reason instead of `pending-stuck`. Both route to HUMAN_REQUIRED through the same `overseer.md` path (`:423`). No timing, cost, retention, topology or operational change. No PM or human clearance is needed.

**Q3 (L2 prime): confirmed.** After D8.1, the only in-lock `ctx.codex_pin()` call in `_count_pending_locked` is the `existing` read in the `vendorset is not None` branch. The fall-through `_write_record` calls pass no pin (the parameter defaults to `None`), so L2c's zero-call assertion holds. The in-lock lift is `max`-monotone and never takes a non-`None` vendorset back to `None`, so priming on `vendorset is not None` before the lock covers every in-lock call. Keying the prime on "vendorset includes codex" would be wrong, for the reason D8.2 gives. In `_run` the unconditional prime is right: `ctx.vendorset` is always set at that point. When a held label is present, the `find_records` call (`:1763`) has already resolved the pin outside any lock, so the prime is a cache hit. Two consequences are accepted. In the defensive unreachable sub-case (`vendorset` set, `base` None) the prime resolves a pin that is never used. And a resolver timeout before the lock now delays lock acquisition instead of holding the lock. That second one is the point of L2.

**The `vendorset is not None` branch: confirmed safe as built (AR12, no change).** Both callers run `_refresh_record_floor_locked` under the **same** `head_lock` before `_count_pending_locked`: `_run`'s locked block (`:1793-1796`) for `lock_held=True`, and `_count_pending`'s own `with` block for the unlocked path. The lift reads every structurally valid record at `(ctx.head, ctx.base)` with the pin ignored and sets `ctx.tier` to at least their maximum. When the bound `existing` read misses a stale final or a non-deterministic hold at `ctx.vendorset`, the `_write_record` fall-through writes `tier = ctx.tier`, which is at least the replaced record's tier. A record at the same path with a different base is outside the floor, so overwriting it cannot lower the floor. No other vendorset's file is written. The writer invariant above therefore holds on this branch by construction. Its safety depends on the lift and the write sharing one lock acquisition, which D7.3 and AR9 already pin. A future edit that moves `_count_pending_locked` out of that `with` block would break it. The extended P3 and A11 assertions catch that.

| # | Change | Status |
|---|---|---|
| AR10 | The collision predicate is widened from "a final exists" to "a record carrying a tier exists" (`rec["tier"] is not None`). The helper is renamed `_tiered_record_exists` and returns only a `bool`. H1c is rewritten as a tierless control, H1d is added, the mutation table is updated, and D8.6 notes the pre-S2 origin. | Applied (D8 header, D8.1, D8.5, D8.6) |
| AR11 | Any-base is confirmed. The justification is that the base is always unknown on this branch in production. | Applied (D8.1, D8.5) |
| AR12 | The L2 prime condition (`vendorset is not None` in `_count_pending`, unconditional in `_run`) and the `vendorset is not None` branch's safety are confirmed. No change. | Direction |

**D8.6 affected sign-offs: confirmed.** The orphaned set is unchanged by AR10, because it is the same function. The architect's iteration-3 approval of D7.4 is superseded for the `vendorset is None` branch only. AR1-AR9 otherwise stand. The final full-range second review must be re-run on the post-D8 head with Codex actually running. The `095022` run cannot count as the HIGH two-vendor review.
