# TD-2631-S3 — Bind posted overseer approvals to the Codex pin

| Field | Value |
|---|---|
| Issue | #2631 item 33 (Codex HIGH, CWE-863), plus items 34-39. Slices S3a-0, S3a, S3b-1, S3b-2, S3c. S1 (`6c95caabe`) and S2 (`8deae58db`) are merged. |
| ADR | `docs/v0.7.0/ADR-2357-overseer-second-review.md`, amendment "#2631 S3" (S3-1 to S3-9, `aee4108d4`). |
| Predecessor TDs | `TD-2631-S2-approval-model-binding.md` (D1, D2, D2a, D2b, D6, D9), `TECHNICAL-DESIGN-2174-overseer-interim-signoff.md`, TD-2213 (R7), `TD-2357-S1b` / `TD-2357-S1c` (G1c, AD-4 marker). |
| Status | **Iteration 5b (final).** Architect iteration 5 (`a1b6f0319`) **APPROVED**, AC29-AC30 folded verbatim. Review rounds 2-4 folded; every ID is tagged inline and indexed in §11. No design re-opened. Ruling 2631 A (2026-12-19): agy H1, H2 fixed, no design change. Ruling 2631 B: OSR-B1..B3 (raised at `1262fd362`) fixed at `cee2f12db`; architect r6 **APPROVED**. S3-8 ruled (ScottThurlow, 2026-12-19, PR #2706): items 1-3 accepted, item 4 (A). This TD binds `coder` *(CR-N16)*. S3a code-PR obligations (#2631, rulings B/C) are folded inline. S3a merged (#2711, `5e1830523`); S3a-0 merged (#2718, `47074426f`). **S3b obligations folded 2026-12-22** (§11); ops-reviewer re-reviews the fold before S3b-1 is coded (the S3-OPS gate). Architect S3b-fold round 1: APPROVED WITH CONDITIONS (AF1-AF17); S3b split into S3b-1 and S3b-2. Round 2: APPROVED WITH CONDITIONS (AF18-AF20). **S3b fold iteration 2 (2026-12-22):** AF18-AF20 and design-review round 1 (code-review `CR1-*`, security `SEC1-*`, reliability `REL1-*`, ops `OPS1-*`) folded; §11 indexes them. Architect S3b-fold round 3: APPROVED WITH CONDITIONS (AF21-AF24), folded verbatim. **S3b fold iteration 3 (2026-12-22):** second review 1 at `b9aed69a3` (agy `SR1-A1..A6`, Codex `SR1-C1..C3`) and the round-2 wording NITs folded; the architect makes the matching ADR edits. |
| Amendments | **SR2-T1 (2026-12-25):** D8 and D9 read the interim record and the tier in one locked snapshot (S3b-1 second review); architect: APPROVED with one correction, SR2-T1a (which invalid files refuse). **SR3-T1 (2026-12-25, architect):** an interim APPROVE's record must also pass G1c's verdict and finding test (`not_approved`), brought forward from S1d; `stamp-status` reuse names the review it covers (final S3b-1 second review). **SR4-T1 (2026-12-25, architect):** repeated `not_approved` refusals are bounded (`not_approved_stuck`); the rest is wording and residuals (review of this amendment). |
| Change classification | **additive**, relative to ADR-2357's S3 amendment. The one structural decision (a protected pin file, and a stamp-and-verify predicate on the required check) is the ADR's own, and the human decides it at S3-8. This TD adds no new product decision. The S3b fold is also **additive**: D13 adds records and one PR comment, never an authority input. Q1-Q6 (§8) are ruled. The product consequences became ADR S3-8 items 3 and 4 (AC3, AC9). |
| Line numbers | §3 and §6: against `aee4108d4`. §1, §4, §5 (S3b-1, S3b-2): re-read at `47074426f`. |

```
RISK: HIGH
CONFIDENCE: MEDIUM
BLAST RADIUS: the require-overseer-approval required check (every PR into main and
  release/v*); approval_merge R7 and overseer_merge_cli (merge on human approval); pr_review_cli submit-verdict
  (G3, G6, body assembly, D-4); the overseer second-review runner, G1c and the pin
  resolver; vendor_invoke.sh's codex defaults (every codex launch, worker and authority);
  run_second_review.sh --authority; one new workflow holding `actions: write`.
```

## Human Review Required

- **S3-8 ruled (ScottThurlow, 2026-12-19, PR #2706).** Items 1-3 accepted:
  - (1) Rolling the authority Codex pin becomes a CODEOWNER-approved PR to `scripts/framework/codex-pin.conf`; `HOS_CODEX_*` no longer steer authority runs. The file protects the declared pin only; the code around it is protected only as item 4 decides.
  - (2) At S3b-2's deploy and each rollover, open PRs relying on an overseer approval go red until the overseer re-posts a stamped verdict. **Incomplete as accepted:** a PR carrying `needs-human` does not recover by itself. ADR S3-8 item 5 asks ScottThurlow to clear the manual step in §7 before S3b-2 is coded.
- **Consumers.** HOS-owned (S3-8 item 3). The conf is as protected as the consumer makes `scripts/framework/**`. *(AC3, AC9)*
- **S3-8 item 4 ruled (A).** S3a-0 protects the second-review chain, plus `run_with_retry.sh` and `audit_log.sh` (SR-B-H2): §3.1 rows 13-14, Contingency. *(AC9)*
- **Reruns run the old gate script (Q1, (B)+(C)).** A PR whose last gate event predates S3b-2 keeps the old predicate until a fresh event; S3c's straggler report names it and §7 step 0 removes it (AC1, R5).
- **Operator obligation (AC1):** §7 step 0.

## 1. Problem

After S2 a record is bound to the Codex pin, but nothing binds an approval **already posted on GitHub**. Readers trusting a posted overseer verdict with no pin check: the required check (`require_overseer_approval.overseer_has_approved`, `:135`), R7 (`approval_merge.py:429-440`), and the wrapper's G3/G6 (`pr_review_cli.py:984-1010`, `:1128-1151`).

The list (ADR S3-3) is exhaustive for authority readers. *(AC17)* `bin/hos-cron` (~`:1559`) counts APPROVED reviews only to route a PR to `awaiting-merge`: it authorizes nothing (a stale approval causes at most a stall), is out of S3, and is listed in the R2 follow-up (AC7).

So an approval under a retired pin keeps authorizing (item 33), and the pin comes from the caller's environment (item 34). The ADR's fix:
**S3a** one protected pin file for every authority context, no environment override (surrounding code protected only under S3-8 item 4 (A), AC9); **S3b-1** a stamp on every authorizing verdict; **S3b-2** its verification by every reader; **S3c** reruns of stale check runs on a pin change.

## 2. Slice map

| Slice | ADR | Items closed | Depends on | Protected surfaces touched |
|---|---|---|---|---|
| S3a-0 | S3-8 item 4 (A) | none (protection) | none; lands before or after S3a | `scripts/framework/**`, `.github/CODEOWNERS` |
| S3a | S3-2 (source), S3-6 | 34, 35, 36, 37, 38, 39 | none | `scripts/framework/**` |
| S3b-1 | S3-1, S3-3 (G3/G6 and `stamp-status`) | none | S3a merged | `scripts/framework/**`, `bootstrap/**`, `.claude/agents/**`, `docs/AGENTS.md`, `pr_review_cli.py`, `overseer_second_review.py` |
| S3b-2 | S3-3 (CI, R7 and merge), S3-4 | 33 (with S3c for check runs already green) | S3b-1 merged; ADR S3-8 item 5 cleared | `scripts/framework/**`, `.claude/agents/**`, `pr_review_cli.py` |
| S3c | S3-5 | 33 (the stale-green half), bounded per Q1 ruling (AC1) | S3b-2 merged | `.github/workflows/**`, `scripts/framework/**` |

All are **HIGH** (ADR S3-7). None auto-merges. S3b-2 and S3c cannot share a PR: 18 files, over the 15-file limit. Counts *(CR-N17)*: S3a-0 merged at 5 files (rows 13-14, two ratchet tests, prompt artifact); S3a merged at 12 (prompt artifact included; this TD went to #2715); S3b-1 12, S3b-2 11 (§5.1); S3c 7. All are at or under 15.

## 3. Slice S3a — the pin source and items 34-39

### 3.1 Files (S3a merged at 12: row 10 dropped, `tests/framework/test_self_review_scripts_1828.py` added, rows 13-14 to S3a-0) *(AC4: rows 11-12; AC9: rows 13-14)*

| # | File | Change |
|---|---|---|
| 1 | `scripts/framework/codex-pin.conf` | **A.** The pin data file (D1). |
| 2 | `scripts/oversight/lib/vendor_invoke.sh` | M. Defaults come from the conf (D2). Hard-coded `_VENDOR_INVOKE_DEFAULT_CODEX_*` values are removed. |
| 3 | `scripts/run_second_review.sh` | M. Item 34: `--authority` unsets `HOS_CODEX_*` (D4). The S2 D2a save/restore is removed. `:72` sources `vendor_invoke.sh` through builtins (D2 item 7, SEC-Sc). `<out-dir>/codex-pin.json` (D5 item 3, OSR-B2). |
| 4 | `scripts/automation/lib/overseer_second_review.py` | M. Items 35-39 (D3, D5). |
| 5 | `scripts/framework/framework_consumer_files.txt` | M. Ships the conf to consumers. |
| 6 | `tests/oversight/test_vendor_invoke_codex_pin.py` | M. Conf reader, item 34: A1-A20, A35, A38-A41, A44. *(CR-N7, SEC-Sf, OSR-B2)* |
| 7 | `tests/automation/test_overseer_second_review.py` | M. Items 35-39: A21-A32, A34, A36, A37, A42, A43. *(CR-N7, OSR-B2, OSR-B3)* |
| 8 | `tests/oversight/test_codex_pin_conf_bash.py` | **A.** Conf grammar corpus, bash side (A33). The parity test (row 12) reuses its corpus. |
| 9 | `prompts/scripts/oversight/lib/vendor_invoke.v2631s3a.md` | A. Prompt artifact. |
| 10 | `docs/v0.7.0/ADR-2357-overseer-second-review.md` | Dropped (file budget). |
| 11 | `scripts/framework/require_overseer_approval.py` | M. **Parser only:** `CODEX_PIN_CONF_MAX_BYTES`, `CODEX_PIN_CONF_REL` and `parse_codex_pin_conf` (D6). No gate behaviour changes in S3a. *(AC4)* |
| 12 | `tests/framework/test_codex_pin_conf_parity.py` | **A.** B40-B41 (§5.3), now in S3a. *(AC4)* |
| 13 | `scripts/framework/protected_surfaces.txt` | M. Adds `scripts/oversight/lib/vendor_invoke.sh`, `scripts/run_second_review.sh`, `scripts/automation/lib/overseer_second_review.py`, `scripts/automation/pr_review_cli.py`, `scripts/oversight/run_with_retry.sh` and `scripts/oversight/lib/audit_log.sh` *(SR-B-H2)*. **S3a-0 PR**, item 4 ruled (A). *(AC9)* |
| 14 | `.github/CODEOWNERS` | M. Regenerated via `scripts/framework/regen_all.sh`. **S3a-0 PR**, item 4 ruled (A). *(AC9)* |

**S3a checklist.** Every item must hold before the S3a PR opens.
- D1-D5 are implemented, including:
  - D3 item 5's cross-check *(AC4)*, with the `O_NONBLOCK`/`S_ISREG` open *(AC14)*;
  - D2 item 1's builtin path *(AC18)*, `CDPATH`-proof, and item 7's runner idiom *(SEC-Sc)*;
  - D4's test replacement *(AC22)*;
  - D5's in-lock re-parse, pre-fetch check and runner-pin record *(AC14, AC21, OSR-B2)*;
  - D3's absolute interpreter and fixed `PATH` *(OSR-B3)*.
- Rows 13-14 are not in S3a; they ship in S3a-0 (Contingency) *(AC9)*.
- Tests A1-A44 and B40-B41 pass.
- Prompt artifact written before the risk-assessor runs.

**Contingency.** A test sourcing a copied `vendor_invoke.sh` without the conf now gets empty defaults (`model_config_invalid`). Before coding, the coder greps `tests/` for copies of `vendor_invoke.sh` and `scripts/oversight/lib`; each gains a conf fixture or sets `HOS_CODEX_*` (worker mode). If `tests/framework/install_refs/**` snapshots the consumer ship-set, it is regenerated with `scripts/framework/regen_all.sh` (+1 or 2 files). *(CR-N6)* **Re-sliced (applied).** Protecting `scripts/run_second_review.sh` trips two ratchet tests (`tests/automation/test_dimension_registry_data.py` t5_63 exemption, `tests/framework/test_require_human_approval.py` near-misses), taking S3a to 16. So rows 13-14 plus those two test updates are the separate PR **S3a-0 (protection)**; it lands before or after S3a, neither depends on the other. As merged: S3a-0 5 files, S3a 12 (§2).

### D1. `codex-pin.conf`: content and grammar (one grammar, two parsers)

**Initial content**, exactly (today's defaults, `vendor_invoke.sh:204-205`, so S3a's deploy is not a rollover):

```
# Authority Codex pin (#2616 ruling; #2631 S3). Protected: scripts/framework/**.
# Parsed as data, never sourced. Grammar: TD-2631-S3 D1. Changing a value is a
# pin rollover: every codex-bound approval stops counting until re-reviewed.
model=gpt-6.2-sol
effort=high
```

**Grammar.** Valid only if every rule holds; otherwise invalid as a whole, with no partial result or default.

1. Size: 1 to 4096 bytes (`CODEX_PIN_CONF_MAX_BYTES = 4096`).
2. Every byte is `\t`, `\n` or 0x20-0x7E (no CR, NUL or non-ASCII).
3. The last byte is `\n`; lines are the text before it, split on `\n`.
4. Each line is exactly one of these:
   - empty;
   - a **comment**: the first byte is `#`;
   - a **model line**, which fullmatches `model=(?P<v>[A-Za-z0-9][A-Za-z0-9._:-]{0,127})`;
   - an **effort line**, which fullmatches `effort=(?P<v>[a-z]{1,32})`.

   Anything else (blanks around, `model = x`, `MODEL=x`, unknown keys) is invalid.
5. Exactly one model line and one effort line.

The value patterns are the #2616 charset (`vendor_invoke.sh` MODEL PIN, and the Python `_PIN_MODEL_RE`/`_PIN_EFFORT_RE` at `overseer_second_review.py:168-169`). The credential-shape check is **not** grammar: it stays bash-only in `_vendor_invoke_codex_config_valid` (S2 D1, ADR S3-2). Such a value is grammar-valid; bash refuses it as a pin and CI accepts a value no stamp can name (D7). Both fail closed.

**The parsers.**
Bash (D2) is the overseer-side reader. Python (`require_overseer_approval.parse_codex_pin_conf`, S3a) is CI's reader (S3b-2) and the resolver's cross-check (D3 item 5). *(AC4)* Both implement the rules exactly; B40 runs both over A33's `CORPUS`.

### D2. `vendor_invoke.sh`: the defaults come from the conf

Interfaces (bash; the names are binding):

```
_VENDOR_INVOKE_CODEX_PIN_CONF   # path; definition in item 1 below (AC5)
_VENDOR_INVOKE_PIN_CONF_STATUS  # ok | missing | invalid ; set at source time
_vendor_invoke_load_codex_pin_conf   # sets _VENDOR_INVOKE_DEFAULT_CODEX_MODEL/_EFFORT and _STATUS; returns 0 always
```

1. **Path.** *(AC18, superseding AC5's idiom)* `_VENDOR_INVOKE_CODEX_PIN_CONF` is set at source time with builtins only:
   ```
   _vi_d="${BASH_SOURCE[0]}"
   [[ "$_vi_d" == */* ]] && _vi_d="${_vi_d%/*}" || _vi_d=.
   _vi_d="${_vi_d:-/}"
   [[ "$_vi_d" == /* ]] || _vi_d="./$_vi_d"
   ```
   then *(SEC-Sf)* `_vi_r="$(CDPATH='' builtin cd -P -- "$_vi_d/../.." && builtin pwd -P)" || _vi_r=""`, and `_VENDOR_INVOKE_CODEX_PIN_CONF="$_vi_r/framework/codex-pin.conf"` only `if [[ -n "$_vi_r" ]]`, else `""`. `builtin` bypasses any `cd`/`pwd` function, including one exported into the runner's environment *(SEC-r4-N1)*, and no `PATH` lookup occurs. Hardening only (an exported `builtin` function is R10's class). A failed `cd` therefore leaves the path empty (status `missing`), never `/framework/codex-pin.conf`, and the `||` keeps `errexit` from aborting the source. `_vi_d` and `_vi_r` are unset afterwards.
   - *(CR-N10)* These lines sit between the markers `# --- D2 conf path` and `# --- end D2 conf path`, so A38, A39 and A41 extract and run them in isolation, as the D2a tests extracted their block.
   - *(SEC-Sc)* `CDPATH` applies only to a relative operand not starting with `./` or `../`; the `./` prefix and the one-command `CDPATH=''` each close it, so `cd` also prints nothing into the substitution. `--` stops a leading `-` being an option. Neither the caller's `PATH` nor its `CDPATH` chooses the conf.

   **When.** Once at source time, where the default constants are today (`:203-205`). They keep their names (`_vendor_invoke_resolve_codex_pin`, `:616-620`, is unchanged), start as `""`, and are assigned only from a valid conf. A missing, unreadable, symlinked or invalid conf leaves both `""`, which `_vendor_invoke_codex_config_valid` refuses. Fail closed.
2. **How it reads.** Bash builtins only (no subprocess, as `vendor_invoke_max_bytes` does), under `local LC_ALL=C` and inside `_vendor_invoke_nocase_isolated`.
   - The path must be a regular non-symlink file (`[[ -f p && ! -L p ]]`), else `missing`.
   - `IFS= read -r -d '' _c < "$p"` returns 0 only on a NUL delimiter, so 0 means `invalid`; non-zero at EOF is normal, with `_c` the whole file. Under `errexit` it sits inside an `if` or `||`.
   - Then apply D1 rules 1-5 to `_c`: `${#_c}` for the byte count under `LC_ALL=C`; one `[[ =~ ]]` for the byte class; a split on `\n`; `[[ =~ ]]` for each line pattern.
3. **When the pin cannot be printed.** On a failed validation `vendor_invoke_codex_pin` (`:626-630`) returns **3** when `_VENDOR_INVOKE_PIN_CONF_STATUS != ok`, else **1**, printing nothing. The resolver's token is the exit status (S2 D9.3), so `codex pin unresolved (3)` names a conf fault; no token is added.
4. **The launch branch.** One change in the `codex)` branch (`:887-892`): when the conf status is not `ok` and the failing variable is unset, `cfg_var` names `scripts/framework/codex-pin.conf` instead of `HOS_CODEX_*`. No value is printed; the rest is unchanged (S2 AR1).
5. **MODEL PIN header** (`:63-100`): the defaults live in the protected conf; `HOS_CODEX_*` override them in worker runs only; authority runs ignore them (D4).
6. **Worker mode is unchanged.** `${HOS_CODEX_MODEL-default}` honours the environment, including the empty-value refusal.
7. **The runner's `source` (`run_second_review.sh:72`).** *(SEC-Sc)* It replaces `$(dirname "${BASH_SOURCE[0]}")` with the item 1 idiom's first three lines (variable `_rsr_d`, no `cd` needed) and sources `"$_rsr_d/oversight/lib/vendor_invoke.sh"`, then unsets `_rsr_d`. A `dirname` shim then cannot pick which `vendor_invoke.sh`, and so which conf path, an authority run loads. *(CR-N11, SEC-NIT-N3)* Everything else in the runner stays `PATH`/`CDPATH`-trusted, including the rest of the source chain (`vendor_invoke.sh:188` → `run_with_retry.sh`, `run_with_retry.sh:52` → `audit_log.sh`): residual §9 R10, not closed by S3a.

D2b (S2) carries over with "the conf on disk" for "the defaults": the runner captures the conf at `:72`, the resolver in its own subprocess; a change between them is the same fail-closed residual (§9 R1).

### D3. Python resolver: scrubbed environment (items 37, 36, 38)

`resolve_codex_pin(tools_root: Path) -> Optional[CodexPin]` keeps its signature, return contract, failure tokens and timeout (S2 D2, D9.3). Changes:

1. **argv (item 37).** `[_PIN_BASH, "--noprofile", "--norc", "-c", _PIN_RESOLVER_SCRIPT, "osr-pin", str(script)]`, with `_PIN_BASH = "/bin/bash"` *(OSR-B3)*: absolute, so no `PATH` search; root-owned on every supported host. No fallback: if absent, `Popen` raises `OSError`, giving `None`/`malformed`.
2. **env (items 37 and 34).** An explicit mapping, never `None`, built by a new pure helper:
   ```
   _PIN_ENV_PATH = "/usr/bin:/bin"          # OSR-B3: fixed, never the caller's
   _PIN_ENV_PASSTHROUGH = ("TMPDIR",)
   def _pin_env(parent: Mapping[str, str]) -> dict[str, str]
   ```
   - It returns `{"LC_ALL": "C", "PATH": _PIN_ENV_PATH}` plus `TMPDIR` when present in `parent`. No other key is copied, dropping the caller's `PATH`, `BASH_ENV`, `ENV`, `SHELLOPTS`, `BASHOPTS` and `HOS_CODEX_*`.
   - `TMPDIR` is kept: sourcing `vendor_invoke.sh` creates its temp dir there (S2 D1 residual). The fixed `PATH` also fixes the `dirname` the sourced chain finds *(OSR-B3)*.
3. **Pipe closure (item 36).** **Every** path (success, timeout, `OSError`/`ValueError` from `communicate`, any exception) closes `proc.stdout`/`proc.stderr` and reaps the child: `with proc:` or one equivalent `try/finally`, the timeout branch inside it.
4. **Kill suppression (item 38).** Every `os.killpg(proc.pid, SIGKILL)` suppresses `(ProcessLookupError, PermissionError)`. After a `PermissionError`, `proc.kill()` (suppressing `ProcessLookupError`) still kills the direct child, then the reap. The result stays `None` with the existing token.
5. **Cross-check.** `resolve_codex_pin` also reads `<tools_root>/scripts/framework/codex-pin.conf` itself (`os.open` with `O_NOFOLLOW`, at most 4096 bytes, strict ASCII; opened `O_RDONLY|O_NOFOLLOW|O_NONBLOCK`, then `fstat` must give `S_ISREG`, else the read fails, AC14) and parses it with `require_overseer_approval.parse_codex_pin_conf`. It returns a pin only when the bash reply equals that parse exactly. A mismatch, a read failure or a `None` parse returns `None` with token `malformed`. The bash call stays the validator (S2 D1), and Python never re-implements the credential check. *(AC4)*
   - **Why.** Defence in depth now that item 1 fixes the interpreter *(OSR-B3)*: a forged reply must also equal the protected file's parse.
   - **How.** One helper, `_read_pin_conf(tools_root: Path) -> Optional[tuple[str, str]]`, serves item 5 and D5 item 1: read at most 4097 bytes (so > 4096 is refused), strict `.decode("ascii")`. Import `from scripts.framework import require_overseer_approval as roa` (as `approval_merge.py:29`).

### D4. `run_second_review.sh --authority`: unset, never restore (item 34)

Replaces S2 D2a steps 1-5 (`_pin_save`, `_pin_assign`, `_pin_verify`, `_pin_restore`, the save call, `:539-604`); `_pin_attr` (`:523-532`) is kept. Under `--authority` only, right after `source scripts/framework/config.sh`:

1. **Attribute check (S2 step 2 kept).** For each of `HOS_CODEX_MODEL` and `HOS_CODEX_EFFORT`: if `_pin_attr` succeeds and the token is neither `-x` nor `--`, call `_pin_clear_fail`, before any `unset` (a readonly variable would otherwise exit via `errexit`, outside `authority_fail`).
2. **Note.** If either is set (`${VAR+x}`), from the caller or `config.sh`, set `_pin_changed=1`.
3. **Clear.** `unset HOS_CODEX_MODEL HOS_CODEX_EFFORT || _pin_clear_fail`.
4. **Verify.** `_pin_attr` must return 1 (undeclared) for each, else `_pin_clear_fail`.
5. **Notice.** When `_pin_changed=1`, write one fixed stderr line: `run_second_review: --authority ignores HOS_CODEX_MODEL/HOS_CODEX_EFFORT; the pin comes from scripts/framework/codex-pin.conf (#2631 S3)`.

`_pin_clear_fail` writes `run_second_review: --authority could not clear HOS_CODEX_MODEL/HOS_CODEX_EFFORT (#2631 S3)`, then calls `authority_fail review-inconsistent`. No line prints a value; worker mode runs none of this. A function or global that `config.sh` redefines stays out of scope (S2 D2a residual; protected only under item 4 (A), AC9).

*(AC22)* The `test_d2a_*` tests (`test_vendor_invoke_codex_pin.py:365-500`) are deleted and replaced by A18-A20. `_pin_save`, `_pin_assign`, `_pin_verify`, `_pin_restore` and `_pin_restore_fail` are removed. The new block keeps a `# --- D4 mainline` extraction marker.
- **Range note.** At `63b39df1a` the section runs `:365` to about `:556`, including `test_d2a_non_authority_run_lets_config_sh_set_the_pin` (`:507`) and `test_c1d_*`/`test_c1e_*` (`:543`, `:550`); all are deleted. Coverage moves to A16 (non-authority) and A20 (readonly).

**Result.** An authority run launches with the conf's pin by construction; the resolver (D3) and G1c (D5.1) read the same conf with no `HOS_CODEX_*`, so phase, runner, G1c and stamp name the conf pin, and CI reads the same file at main's tip.

### D5. Items 35 and 39 in `overseer_second_review.py`

1. **Item 35 (G1c).** *(AC14)* The resolver subprocess stays **before** `head_lock` (S2 AR3/D8.2). Inside the lock, before `read_raise`, G1c re-reads the conf in-process (`_read_pin_conf`: `O_RDONLY|O_NOFOLLOW|O_NONBLOCK`, `fstat` must give `S_ISREG`) and requires the parse to equal the primed pin, else it refuses `second_review_record_unverifiable`.
   - Why: `approval_gate`'s `lock_timeout` is 10 s with no override at `pr_review_cli.py:960`; a 30 s subprocess under the lock would fail concurrent G1c calls and the pending counter.
   - A primed pin of `None` skips the re-parse (existing `None` handling).
2. **Item 39 (`_review_and_record`).** *(AC21)* Place the check immediately after the `cache_only` return (`:1683-1684`), before `_ensure_private_dir`/`_fetch_head`. Insert: `if "codex" in vendors_list(ctx.vendorset) and ctx.codex_pin() is None: return _pend(ctx, "review-failed", lock_held=True)`.
   - A cache hit (primed before the lock). The post-run check (`:1722-1724`) is replaced by item 3. No vendor launch, no run directory. *(CR-N4: the stale "before `run_dir.mkdir`" sentence is deleted.)*
3. **The record carries the runner's pin.** *(OSR-B2)* Today `_write_record` gets the **primed** pin (`:1755`).
   - **Runner.** Under `--authority` `CODEX_MODEL_FILE` is `$OUT_DIR/codex-pin.json`, not a tmpfile (`:1316`; refused with `_auth_usage` if it exists). Content unchanged: `requested_model`/`requested_effort`, the launch values.
   - **Reader.** New `_runner_codex_pin(run_dir) -> Optional[CodexPin]`: read through a path-taking helper shared with `_read_pin_conf` (same open flags, ≤ 4096 bytes, ASCII) *(CR-S1/S2)*; a JSON object with `vendor == "codex"` and both values fullmatching `_PIN_*_RE`; else `None`.
   - **Check** (replaces `:1722-1724`). When `"codex" in outcome.vendors_run`: runner pin `None`, primed pin `None`, or runner ≠ primed gives one stderr line `codex pin mismatch (<reason>): runner pin differs from primed pin; no record written`, then `_pending("review-failed")`. No record. Otherwise `_write_record(codex_pin=<runner pin>)`.
   - *(SR-B-M1)* `"codex"` not in `outcome.vendors_run` (agy-only): `_write_record(codex_pin=None)`; the runner-pin check does not apply. Tested.
   - *(OPS-O1, SEC-N4)* `<reason>` is one token, `missing|invalid|primed-none|differs`; never pin values. A43(b)/(c) assert it.
   - *(SEC-N2)* The runner's refuse-if-exists is `[[ -e f || -L f ]]`; the file is written atomically (`mktemp` beside the target, then `mv -f`), and the writer calls `/bin/mktemp`, `/bin/mv` and `/bin/rm` by fixed absolute path, failing closed when one is not executable, so neither the inherited `PATH` nor a same-named shell function chooses the tool (CWE-426).
   - *(SEC-N3)* The whole file is ≤ 4096 bytes; `served_*` are bounded or omitted.
   - *(REL-R1)* Under `--authority` the file is written without `python3` (`printf` of `_PIN_*_RE`-validated values), or the runner fails before any vendor launch. A43 adds a `python3`-absent case.

### 3.2 S3a telemetry and audit

No new audit event, result-line key, diag key or refusal reason. New stderr: D4's notice and failure lines, D5 item 3's mismatch line. New run-dir file: `codex-pin.json` *(OSR-B2)*. A conf fault surfaces as resolver token `3` (D2 item 3) and G1c diag `codex_pin = "unresolved"`.

### 3.3 S3a test catalogue

Every test names its catalogue ID in its docstring. Fixtures:
- **F-CONF(text).** A fake tools root containing `scripts/oversight/lib/vendor_invoke.sh`, which is a **copy of the real file**, and `scripts/framework/codex-pin.conf` with the given bytes.
- **F-ENV.** The parent environment with `HOS_CODEX_MODEL=evil-model`, `HOS_CODEX_EFFORT=low` and `BASH_ENV=<script that writes a sentinel file and echoes "x y">`.

`tests/oversight/test_vendor_invoke_codex_pin.py` and `test_codex_pin_conf_bash.py`:

| ID | Asserts |
|---|---|
| A1 | The shipped conf, bytes exact, yields `gpt-6.2-sol high` through `vendor_invoke_codex_pin` with `HOS_CODEX_*` unset. |
| A2 | Static grep: no literal `gpt-6.2-sol` or `high` assigned to `_VENDOR_INVOKE_DEFAULT_CODEX_*`. |
| A3 | Missing conf: status `missing`, `vendor_invoke_codex_pin` rc 3, no output on either stream. |
| A4 | Symlinked conf, even one pointing at a valid file: status `missing`, rc 3. |
| A5 | Conf with a NUL after the final `\n`: `invalid`, rc 3. |
| A6 | Conf of 4097 bytes, otherwise valid: `invalid`. A 4096-byte one: valid. This is the boundary. |
| A7 | Conf without the final `\n`: `invalid`. |
| A8 | CRLF line endings: `invalid`. |
| A9 | Non-ASCII byte in a comment: `invalid`. |
| A10 | Two model lines (equal values): `invalid`. Zero effort lines: `invalid`. |
| A11 | `model = x`, ` model=x`, `model=x ` and `MODEL=x` each: `invalid`. |
| A12 | Unknown key `foo=bar`: `invalid`. |
| A13 | Model of 128 characters: valid. 129: `invalid`. Effort of 32: valid. 33: `invalid`. Effort `High`: `invalid`. |
| A14 | A model line whose value is credential-shaped (`ghp_` + 36 alphanumerics): grammar-valid (status `ok`). `vendor_invoke_codex_pin` rc 1, no output. |
| A15 | Under `shopt -s nocasematch` in the caller, A13's `High` is still `invalid` and the caller's `nocasematch` is restored. |
| A16 | Worker mode: conf valid and `HOS_CODEX_MODEL=m2` set: the codex launch argv carries `-m m2`. The env still overrides outside authority. |
| A17 | Conf invalid and `HOS_CODEX_MODEL` unset: the launch refusal names `scripts/framework/codex-pin.conf`, never a value, and the class stays `harness`/`model_config_invalid`. |
| A18 | Authority run: caller env `HOS_CODEX_MODEL=evil-model`. The stub codex receives `-m gpt-6.2-sol`, and the notice line is on stderr exactly once. |
| A19 | Authority run: `config.sh` sets and exports `HOS_CODEX_EFFORT=low`. The stub receives `high`, plus the notice. |
| A20 | Authority run: `config.sh` declares `readonly HOS_CODEX_MODEL=x`, or `declare -i`, or `declare -n`. Report `verdict: error`, `reason: review-inconsistent`, the failure line on stderr, no vendor starts (parametrized per attribute). |

`tests/automation/test_overseer_second_review.py`:

| ID | Asserts |
|---|---|
| A21 | `_pin_env({...})` with F-ENV plus `PATH=/evil`/`TMPDIR`/`HOME`: returns exactly `{"LC_ALL","PATH","TMPDIR"}` keys, and `PATH == "/usr/bin:/bin"`. *(OSR-B3)* |
| A22 | `_pin_env({})`: `PATH == "/usr/bin:/bin"`, no `TMPDIR` key. *(OSR-B3)* |
| A23 | `resolve_codex_pin(F-CONF(valid))` under F-ENV: returns `CodexPin("gpt-6.2-sol","high")`, and the `BASH_ENV` sentinel file does **not** exist (item 37). |
| A24 | A real-bash spy (the fake `vendor_invoke_codex_pin` prints `$HOS_CODEX_MODEL\|$BASH_ENV\|$SHELLOPTS`, each `${X-unset}`, as one token): the reply shows all three unset. |
| A25 | argv captured by a `Popen` monkeypatch contains `--noprofile` and `--norc` before `-c`. |
| A26 | `communicate` raises `OSError` (monkeypatched): result `None`, token `malformed`, and both pipe objects' `.closed` is True (item 36). |
| A27 | `os.killpg` raises `PermissionError` on the timeout path: result `None`, token `timeout`, `proc.kill` called, and no exception escapes (item 38). |
| A28 | The same as A27 on the `OSError` path. |
| A29 | *(AC14)* G1c ordering (item 35). Fake `head_lock`, fake resolver and a conf-read spy log to one list: the resolver once, **before** `lock-enter`; the re-parse between `lock-enter` and `read_raise`; a `subprocess.Popen` spy records zero calls inside the lock. |
| A30 | *(CR-N1)* G1c lock timeout: refusal `second_review_record_unverifiable`. The resolver was called exactly once, before the lock. No in-lock re-parse ran (the conf-read spy records zero calls). `diag["codex_pin"]` holds the pre-lock resolution (`"ok"` for a valid conf). |
| A31 | *(AC21)* Item 39. vendorset `agy+codex`, the resolver returns `None`. `_review_and_record` returns pending `review-failed` with no fetch (`_fetch_head` spy: zero calls), no runner call (`run_cmd` records no `run_second_review.sh`), and no per-run directory. |
| A32 | Item 39 negative. vendorset `agy`, the resolver returns `None`. The runner **is** called (no pin needed). |
| A33 | (`test_codex_pin_conf_bash.py`) A module-level `CORPUS` of ≥ 25 `(name, raw_bytes, expected)` cases (`expected` a `(model, effort)` or `None`) covering A3-A14, each run through the bash loader. B40 imports it; no fixture file. |
| A34 | *(AC4)* (`test_overseer_second_review.py`) F-CONF(valid) with `_PIN_BASH` monkeypatched to a fake printing `evil-model high` *(OSR-B3)*, a symlinked conf, a 4097-byte conf: each `None`/`malformed`. S2 D9's `_fake_tools_root` tests gain a conf where they expect a pin. |
| A35 | *(AC5, kept by AC18)* (`test_vendor_invoke_codex_pin.py`) From a cwd outside the repo, `source` `vendor_invoke.sh` by a **relative** path (e.g. `../repo/scripts/oversight/lib/vendor_invoke.sh`): status `ok`, pin `gpt-6.2-sol high`. |
| A36 | *(AC14)* The conf changes from P to P2 between the prime and the lock (the fake `head_lock` rewrites it on enter): G1c refuses `second_review_record_unverifiable`. |
| A37 | *(AC14)* A FIFO at the conf path: both the D3 item 5 read and G1c's in-lock read fail within 1 s, without blocking. The resolver gives `None`/`malformed`, and G1c refuses. |
| A38 | *(AC18, CR-N10)* Harness H-PATH: the D2 conf-path block, extracted by its markers into `<root>/scripts/oversight/lib/conf_path.sh` and sourced under `set -euo pipefail` (never all of `vendor_invoke.sh`). With a `dirname` shim first on `PATH` (prints `/evil`, writes a sentinel): `_VENDOR_INVOKE_CODEX_PIN_CONF` is `realpath(<root>)/scripts/framework/codex-pin.conf` (`pwd -P`; CR-N18) and the sentinel does not exist. |
| A39 | *(SEC-Sc, CR-N10)* H-PATH with `CDPATH=<decoy>` exported, `<decoy>` holding `scripts/oversight/lib/` and `scripts/framework/codex-pin.conf`. Sourced from `<root>` by the relative path `scripts/oversight/lib/conf_path.sh` (no `./`): the path is under `<root>`, never `<decoy>`, and sourcing writes nothing to stdout. |
| A40 | *(SEC-Sc)* Static: in `run_second_review.sh`, no `dirname` appears before the `source` of `vendor_invoke.sh`, and that line sources `"$_rsr_d/oversight/lib/vendor_invoke.sh"`. A static test suffices: the later `dirname` uses are out of scope (D2 item 7). |
| A41 | *(SEC-Sf, SEC-r4-N1)* H-PATH with a harness function `builtin() { [[ $1 == cd ]] && return 1; command builtin "$@"; }`: sourcing under `set -euo pipefail` does not exit, `_VENDOR_INVOKE_CODEX_PIN_CONF` is `""`, and the full loader then reports `missing` for an empty path. |
| A42 | *(OSR-B3)* A `Popen` spy: `argv[0] == "/bin/bash"` and `env["PATH"] == "/usr/bin:/bin"`. A sentinel-writing `bash` shim first on the caller's `PATH`: the conf pin, no sentinel. `_PIN_BASH` missing: `None`/`malformed`. |
| A43 | *(OSR-B2)* Stub runner, vendorset `agy+codex`, primed P. (a) `codex-pin.json` holds P: the record's `codex_model`/`codex_effort` are P and `_write_record` receives `_runner_codex_pin`'s object (spy, `is`). (b) It holds P2: pending `review-failed`, the mismatch line once on stderr, `_write_record` not called, no record file. (c) As (b): file missing, symlink, bad JSON, `vendor != "codex"`, bad value, 4097 bytes. |
| A44 | *(OSR-B2)* (`test_vendor_invoke_codex_pin.py`) Authority run with the stub codex: `<out-dir>/codex-pin.json` has `requested_model` `gpt-6.2-sol`, `requested_effort` `high`; a pre-existing one gives `_auth_usage`. Worker mode writes none. |

## 4. Shared definitions (in `scripts/framework/require_overseer_approval.py`)

*(AC4)* `CODEX_PIN_CONF_MAX_BYTES`, `CODEX_PIN_CONF_REL` and `parse_codex_pin_conf` land in **S3a**, the rest of D6 in S3b-1. ADR S3-1 puts these here (protected). CI loads the file as a plain script, so it imports nothing from `scripts/automation`. A pin is a `tuple[str, str]` `(model, effort)`; `CodexPin` (a `NamedTuple`) compares equal to one.

### D6. Stamp grammar, renderer, parser, predicate

```
PIN_STAMP_PREFIX = "<!-- hos:overseer-pin"
PIN_STAMP_NEEDLE = "hos:overseer-pin"
PIN_STAMP_RE = re.compile(
    r"<!-- hos:overseer-pin v=1 head=(?P<head>[0-9a-f]{40}) "
    r"codex=(?:(?P<none>none)|(?P<model>(?!none/)[A-Za-z0-9][A-Za-z0-9._:-]{0,127})/(?P<effort>[a-z]{1,32})) -->"   # S3-SR-M1
)
STAMP_STATUSES = ("ok", "unstamped", "duplicate", "malformed", "head_mismatch", "stale", "pin_unavailable")

class PinStamp(NamedTuple): head: str; codex: tuple[str, str] | None   # None == codex=none

def render_pin_stamp(head: str, codex: tuple[str, str] | None) -> str
def parse_pin_stamp(body: object) -> PinStamp | str          # str is a STAMP_STATUSES failure
def check_pin_stamp(body: object, head: str,
                    get_pin: Callable[[], tuple[str, str] | None]) -> str   # one of STAMP_STATUSES
def parse_codex_pin_conf(text: str) -> tuple[str, str] | None             # D1, Python side
```

**Rendering.** `render_pin_stamp`, the one writer of the line, raises `ValueError` unless `head` fullmatches `[0-9a-f]{40}` and a non-`None` `codex` is a tuple of exactly two `str` fullmatching the D1 value patterns, the first not equal to `none` *(S3-SR-M1: a conf saying `model=none` parses, but can never be stamped; the writer refuses)*. It returns `f"{PIN_STAMP_PREFIX} v=1 head={head} codex={'none' if codex is None else codex[0] + '/' + codex[1]} -->"`.
Every rendered line fullmatches `PIN_STAMP_RE` (B1).

**Parsing (`parse_pin_stamp`).** All failures fail closed.
1. A non-`str` body returns `"unstamped"`.
2. Replace `"\r\n"` with `"\n"`, then split on `"\n"`.
3. **Candidate lines** are the lines whose `unicodedata.normalize("NFKC", line).casefold()` contains `PIN_STAMP_NEEDLE`. Zero gives `"unstamped"`; two or more give `"duplicate"`, even if only one is well-formed.
4. The single candidate must `PIN_STAMP_RE.fullmatch` the raw line (no surrounding blanks, no NFKC lookalikes), else `"malformed"`.
5. Return `PinStamp(head, None if none else (model, effort))`.

Use `fullmatch` with no `^`/`$` (S2 D9.2), and ASCII classes only.

**Checking (`check_pin_stamp`).**
1. Parse; a failure status is returned as is. 2. `stamp.head != head`: `"head_mismatch"`. 3. `stamp.codex is None`: `"ok"`, `get_pin` **not called**. 4. Else `pin = get_pin()`: `None` gives `"pin_unavailable"`, `tuple(pin) == stamp.codex` gives `"ok"`, anything else `"stale"`.

`get_pin` is called at most once per check; callers cache across calls.

**Why count needle lines.** ADR S3-1: exactly one stamp line; counting only well-formed lines would pass a valid line beside a malformed one. The writer emits one (D-4, D8 item 5).

**Conf parser (`parse_codex_pin_conf`).** It implements D1 exactly on a `str`. The caller has already decoded the bytes as strict ASCII. It returns `(model, effort)`, or `None` for an invalid conf. It never raises on any `str` input.

## 5. Slices S3b-1 (writer) and S3b-2 (readers)

### 5.1 Files: S3b-1 (12), then S3b-2 (11)

**S3b-1 (writer).**
1. `scripts/framework/require_overseer_approval.py` (D6 only)
2. `scripts/automation/pr_review_cli.py` (D8, D9, D11 without `trusted_pin` and `pin_lag`)
3. `scripts/automation/lib/overseer_second_review.py` (`stamp_tier`, `StampState`, `_gate_tier`, `_select_marker_record`, `_invalid_record_present`, `record_approves`)
4. `bootstrap/pr_review.sh` (D11 item 2)
5. `.claude/agents/overseer.md` (D11 item 3)
6. `tests/framework/test_require_overseer_approval.py`: B1-B10, B53
7. `tests/automation/test_pr_review_wrapper.py`: B23, B24, B26-B33, B45, B47, B51, B67, B74, and the §5.3 updates
8. `tests/automation/test_pr_review_resolution.py`: B25, B43, B46, B52, B54-B56, B68-B73, B75, and the §5.3 updates
9. `prompts/scripts/automation/pr_review_cli.v2631s3b1.md`
10. `bootstrap/overseer-cron-prompt.md` (D11 item 3, the same reuse condition)
11. `tests/automation/test_overseer_second_review.py` (`test_d7_u1` allowlists, §5.3)
12. `docs/AGENTS.md` (the stamp and `stamp-status`, for readers; rows 11 and 12 were added during coding)

**S3b-2 (readers).** Depends on S3b-1 merged and ADR S3-8 item 5 cleared.
1. `scripts/framework/require_overseer_approval.py` (D7)
2. `scripts/automation/lib/approval_merge.py` (D10, D13)
3. `scripts/automation/lib/github.py` (AC29; D10's `deadline`; D13's `post_comment` `retries`)
4. `scripts/automation/overseer_merge_cli.py` (D10 item 6, D13)
5. `scripts/automation/pr_review_cli.py` (D11 `trusted_pin`, `pin_lag`)
6. `.claude/agents/overseer.md` (D13 item 6)
7. `tests/framework/test_require_overseer_approval.py`: B11-B22, B44, B48 (CI half), B63, B66
8. `tests/automation/test_approval_merge.py`: B34-B39, B42, B48 (R7 half), B49, B50, B58, B59
9. `tests/automation/test_overseer_merge_cli.py`: B57, B60-B62
10. `tests/automation/test_pr_review_wrapper.py`: B64, and B33's update (§5.3)
11. `prompts/scripts/framework/require_overseer_approval.v2631s3b2.md`

This TD and the ADR amendment land first, in their own docs-only PR. So do amendments SR2-T1, SR3-T1 and SR4-T1 to both, before the S3b-1 PR. **Budget rule, per slice:** at most 15 files, 10 commits, and `git diff origin/main...HEAD | wc -c` below 160,000, measured before any review runs. If a count would be exceeded, move work to its own PR; never drop a test or an obligation.

**S3b-1 checklist.** Every item must hold before the S3b-1 PR opens.
- ops-reviewer has re-reviewed the whole fold (S3b-1 and S3b-2), before coding.
- D6, D8, D9 and D11 (without `trusted_pin` and `pin_lag`) are implemented, including:
  - D8 item 1's `stamp_tier` *(AC2, AC11)*;
  - D8's role scope *(AC20)*;
  - D8's tier coverage, error scope, refusal audit, and `lock_stuck` and `not_approved_stuck` bound *(SR-C-H1, S3-SR-M2, SR-B-L1, S3-OPS-N3, REL1-S1, SR4-T1)*;
  - D11's `stamp-status` wiring, and the `overseer.md` and cron-prompt text *(AC16, AC23, AC24, AF23)*.
- The slice's listed tests pass. B29 is three cases *(AC2)*.
- *(AC7)* The R2 follow-up issue (§9 R2) is filed as #2720 and linked in the S3b-1 PR body. It cross-links SR-C-H1.
- *(AC8)* The ADR-1935 classification follow-up is superseded by S3-8 item 4. *(AC9)*
- The PR body lists SR-C-H1.

**S3b-2 checklist.** Every item must hold before the S3b-2 PR opens, except where it says "before merge".
- ADR S3-8 item 5 is cleared by ScottThurlow before coding.
- D7, D10, D13 and D11's `trusted_pin` and `pin_lag` are implemented, including:
  - D10's tip-read pin *(AC10)*, read at the resolved tip sha *(SEC-Sd)* with the capped Retry-After *(REL-S5)* and the 90 s deadline *(REL1-S3)*;
  - D7's retry *(AC15)*, pin values and `::error::` line *(S3-OPS-S1, S3-OPS-N1)*;
  - D10 item 6's pin re-read *(SR-B-H1)* and 180 s pin age limit *(SR1-C3)*;
  - D13's stall records *(S3-OPS-M1)*.
- The slice's listed tests pass.
- The PR body carries the §7 step 0 operator obligation *(AC1)*, §7's held-PR step, SR-B-H1/H2 and R12.
- Before merge, every open PR relying on an overseer verdict shows `stamp-status` `ok`, or is listed in the PR body as accepted red.

**Between S3b-1 and S3b-2.** No merge gate reads a stamp, so the gates behave as today and item 33 stays open. The overseer does behave differently: it re-posts unstamped verdicts and refuses what it cannot stamp. D11's skip on `pin_unavailable` or a failed call leaves a verdict that still authorizes, so it is not a stall and D13 is not needed yet. The `v=1` grammar is frozen once S3b-1 merges. Use the interval to re-stamp held PRs (§7).

### D7. CI: `require_overseer_approval.py main()` (ADR S3-3 rows 1 and 2)

**New and changed functions:**

```
CODEX_PIN_CONF_REL = "scripts/framework/codex-pin.conf"
def _gh_api_include(path: str) -> tuple[int, str]   # CR-N3: (status, body); 0 on a timeout or no status
                                                     # line, -1 when gh is missing; never raises or exits
class PinRead(NamedTuple): pin: tuple[str, str] | None; failure: str   # "", "transient (retries exhausted)" or "permanent"
def read_trusted_pin(repo: str) -> PinRead                               # S3-OPS-N1
def trusted_pin_from_contents(reply: object) -> tuple[str, str] | None   # AC10: shared with R7
def overseer_approvals_on_head(reviews: list[dict], overseer_login: str, head_sha: str) -> list[dict]
def stamped_approval_status(reviews, overseer_login, head_sha, get_pin) -> tuple[str, dict | None]   # (status, deciding review)
def stale_detail(body: object, pin: tuple[str, str]) -> str              # S3-OPS-S1
```

`overseer_has_approved` is **removed** (only `main()` calls it); `require_tier_ceiling.py`'s same-named function is unchanged (ADR S3-3).

**`read_trusted_pin(repo)`.** Every failure returns `pin=None` and its `failure` class, with one fixed stderr line naming the step, never any content.
1. `_gh_api_include(f"repos/{repo}/contents/{CODEX_PIN_CONF_REL}")`, which runs `["gh", "api", "--include", path]` with `check=False` and the existing `GH_SUBPROCESS_TIMEOUT_SECONDS`. `_gh` is unchanged. *(CR-N3)*
   - **No `ref`**: the contents API resolves an omitted `ref` to the default branch's live tip. `repo` is `--repo` or `GITHUB_REPOSITORY` (the workflow passes no `--repo`). The path is a constant; no PR, event or environment value reaches the request.
2. *(CR-N3)* **Split.** Partition stdout on the first `"\r\n\r\n"` (else `"\n\n"`), as `rerun_gate_checks._gh_api` does. The header block's first line must match `HTTP/\S+\s+(\d{3})` (the status), else the status is 0; headers are otherwise unused. On 200, `json.loads` the body and call `trusted_pin_from_contents(reply)`, the one implementation of steps 3-5, shared with R7 (AC10). Any other status goes to item 6. Nothing of the status line, headers or body is logged: stderr names the step and status code only.
3. The reply must be a JSON object with `type == "file"`, `path == CODEX_PIN_CONF_REL`, `encoding == "base64"`, an integer `size` with `1 <= size <= 4096`, and a `str` `content`.
4. `base64.b64decode(content.replace("\n", ""), validate=True)` must succeed, and its length must equal `size`.
5. Decode with `.decode("ascii")` (strict), then `parse_codex_pin_conf`.
6. **Retry.** *(AC15)* Up to 3 attempts, sleeping 2 s and then 4 s, only on a `gh` timeout, a 5xx, a 429 or a rate-limit 403. A 404 or any parse fault is not retried. The stderr line says `transient (retries exhausted)` or `permanent`. `_gh_api_include` maps `subprocess.TimeoutExpired` to status 0 (transient) and `FileNotFoundError` to -1 (permanent), so neither escapes.
   - Classification uses item 2's status: 0, 5xx and 429 are transient. A 403 is transient only when its body contains `rate limit` (case-insensitive). The sleep goes through a module-level `_sleep` that tests patch.

The default-branch tip serves every base, `release/v*` included (ADR S3-2). *(AC26)*

**Auth.** The step already exports `GH_TOKEN: ${{ github.token }}`, and the workflow already grants `contents: read`. No workflow change is needed in S3b-2.

**`overseer_approvals_on_head`** returns the reviews with `state` `APPROVED` (upper-cased), `user.login` equal to the overseer login case-insensitively, `user.type == "Bot"` (new, stricter, as `latest_overseer_verdict_on_head`), and `commit_id == head_sha`.

**`stamped_approval_status`.**
`check_pin_stamp(r["body"], head, get_pin)` on each candidate. Any `"ok"` returns `"ok"` (today's "any APPROVED" set semantics). No candidates returns `"no_approval"`. Otherwise the highest-precedence status present: `pin_unavailable`, `stale`, `head_mismatch`, `duplicate`, `malformed`, `unstamped`, with the newest review (`(submitted_at, id)`) that has it.

**`stale_detail`** *(S3-OPS-S1)* returns `: stamp codex=<m/e>, trusted pin <m/e>`. Both values have passed the D1 patterns, so they are safe to print; the pin is public config. No other part of a body is ever printed.

**`main()` order.**
1. Resolve `repo`, the env and the overseer login (unchanged), then `reviews`.
2. **`head = resolve_head(...)` moves here**, before any approval test (ADR S3-3); an `int` is returned as is.
3. `get_pin`: a closure calling `read_trusted_pin(repo)` at most once, caching the `PinRead` and returning its `pin`.
4. `s, r = stamped_approval_status(...)`.
   - `"ok"` prints `✔ require-overseer-approval: <login> approved commit <sha12>; the approval carries a valid pin stamp — gate satisfied.` and returns 0. *(AC26)*
   - `"pin_unavailable"` prints, on stdout, `::error::require-overseer-approval: could not read the trusted Codex pin (scripts/framework/codex-pin.conf on the default branch): <failure>; failing closed.` and returns **2**. For `transient` it adds ` Re-run this check once GitHub responds.` One helper serves this and item 8. *(S3-OPS-N1)*
   - Anything else continues to the interim path, keeping `s` for the message.
5. `verdict = latest_overseer_verdict_on_head(...)`. If it is `None`, use today's message and return 1.
6. If `verdict` is APPROVED and `s` is a stamp failure, return 1 with: `✘ require-overseer-approval: The overseer's approval of commit <sha12> does not carry a current Codex pin stamp (<s>). The overseer re-reviews and re-posts on its next cycle; if this PR carries needs-human, it does not do so until that label is removed.` For `stale`, `<s>` is `stale` plus `stale_detail(r["body"], pin)`: `r` is item 4's deciding review, which can be older than `verdict`, and `pin` is the cached one. *(SR1-A6; S3-OPS-S1; §7 for the label)* (Today it would reach the misleading "is not a sign-off".)
7. `signoff = valid_interim_signoff(...)`. If it is `None`, use today's message and return 1.
8. **New.** If `signoff[1] == "APPROVE"`, run `t = check_pin_stamp(verdict["body"], head, get_pin)`.
   - `"pin_unavailable"` returns 2.
   - Any other non-`"ok"` value returns 1, with `✘ require-overseer-approval: The overseer's sign-off on commit <sha12> does not carry a current Codex pin stamp (<t>).` and the same closing sentence as item 6; for `stale`, the detail is `stale_detail(verdict["body"], pin)`. *(SR1-A6)*
   - Other actions are unchanged (ADR S3-3 row 2).
9. The rest of the path (code owners, designated humans, human approvals) is unchanged.

**Consequence.** A `codex=none` approval passes with no API read; a pin-read failure is fatal only when no stamp passed without the pin (the ADR's "exits 2 for a `codex=` stamp that names a model").

### D8. Writer: `pr_review_cli.py submit-verdict` (ADR S3-1 "Writer")

New helper (module-level, pure):

```
class _StampUnavailable(ValueError): reason: str     # hold_record | no_record | vendor_shortfall | not_approved | invalid_record
def _pin_stamp_for(record: dict | None, head_sha: str, tier: str, *, interim: bool, roa, osr) -> str   # raises _StampUnavailable
```

1. **Stamp source.** *(AC2)* For an interim APPROVE, `tier` is `osr.stamp_tier(...).tier`; `stamp_tier` is a new public function in `overseer_second_review.py`. Its `tier` is exactly G1c's verdict-test tier, `max(argv --tier, current raise via read_raise, _record_floor_tiers)` (an invalid raise counts as HIGH), factored out of `approval_gate` so one computation serves both. It reads under `head_lock` with G1c's 10 s timeout; a lock or IO failure raises (`pin_stamp_unavailable`). *(AC11)* For `approve`, `tier` is `gate.diag["required_tier"]`, the tier G1c just accepted the record at, so rule (c)'s coverage test always holds there. *(CR-N5, SR-C-H1)*
   - **Signature.** `stamp_tier(repo_root: Path, *, repo: str, pr: int, head_sha: str, base_tip: Optional[str], argv_tier: str, lock_timeout: float = 10.0) -> StampState`, with `class StampState(NamedTuple): tier: str; record: Optional[dict]; invalid: bool`. *(SR2-T1; the earlier design returned the tier alone)*
   - **One snapshot.** *(SR2-T1, CWE-367)* `tier`, `record` and `invalid` come from one `head_lock` section, so a hold or a newer record published while the call waits for the lock is the one returned. In order:
     1. Before the lock: `base = pinned_base(...)`, then `codex_pin = resolve_codex_pin(_MODULE_TOOLS_ROOT)`. No subprocess runs under the lock (D5 item 1).
     2. Under the lock: if `codex_pin` is not `None` and `_read_pin_conf(_MODULE_TOOLS_ROOT) != codex_pin`, set `codex_pin = None`. Every codex-bound record is then a clean miss, and its floor still counts, so the result is a refusal and never `codex=none`.
     3. Read the raise and the floors as before; `record = _select_marker_record(find_records(..., codex_pin=codex_pin), base)`; `tier = _gate_tier(...)`; `invalid = _invalid_record_present(..., needed=required_vendorset(tier))`.
   - **`_select_marker_record(records: Sequence[dict], base: Optional[str]) -> Optional[dict]`** is `marker_record`'s selection loop, factored out. `marker_record` calls it and keeps its signature, lock-free read and best-effort `None`.
   - **`_invalid_record_present(repo_root: Path, *, repo: str, pr: int, head_sha: str, needed: str) -> bool`** tells a failed read from an absent record, because `load_record` returns `None` for both. True when the records directory exists (or its `lstat` fails with anything but `FileNotFoundError`) and `_private_dir_ok` is False, or when, for any vendor set **at or above `needed`** in `VENDORSETS` order, `_read_json_dict(<record path>, RECORD_MAX_BYTES, private=True)` is not `_ABSENT` and `load_record(..., codex_pin=_UNBOUND)`, with no `base_sha`, is `None`. A valid record on another base or under a retired pin is not invalid. It returns a bool only, like `_tiered_record_exists`, and the caller holds the lock.
     - **Why only at or above `needed`.** *(SR2-T1a)* A lower set can never cover the tier, and G1c ignores it too. A review run rewrites only the file of the set it needs, so refusing on a bad lower file (for example one left behind by a tier raise) would block the head for good.
     - **How a refusal clears.** It is audited and escalated (`overseer.md` step 4a, `needs-human`), never silent. A bad file at `needed` is rewritten by the next review run once the human removes the label. A bad file above `needed` may hide a higher tier floor, so no run clears it: it needs a new head, or an operator who inspects and removes the file. A non-private directory needs an operator to fix its mode **before** `needs-human` is removed. *(SR4-T1)* Otherwise, at MEDIUM or above, the next review run cannot write its record and stays `pending` (`state-write-failed`), which is not counted and never escalates. That gap predates this slice and is a follow-up issue, not S3b-1 work. Records written before S2 (no pin fields) are valid here. A future `SCHEMA` bump must say what happens to records on open heads.
   - **Locking.** `head_lock` is not re-entrant: a second acquisition in the same process waits, then times out. Nothing called under it here takes it.
   - **Shared code.** `approval_gate` calls the same private `_gate_tier(argv, raised, raise_invalid, floor_pairs) -> str` on the values it already reads under its lock.
   - **Errors.** An unpinnable base raises `ValueError`; a lock or IO failure raises `KeyedLockTimeout`, `KeyedLockUnavailable` or `OSError`. Item 7 handles all four. *(SR-B-L1)*
   - **Tier names.** `tier` is a member of `osr.TIERS`: argv `SAFE` is mapped to `LOW` first, as `approval_gate` does (`:2109`).
   - **Where `tier` matters.** *(CR-N9, revised by ruling 2631 C: SR-C-H1, S3-SR-M2)* For every record, `None` or final. `needed = osr.vendors_list(osr.required_vendorset(tier))`. That pair is the existing single source of the vendor-per-tier rule (`second_review_logic.select_reviewers`, also G1c's); never restate the rule here.

   **`_pin_stamp_for` rules, in order:** *(CR-N5: now a list of their own)*
   - (a) A record that is not `final` (a hold) raises `hold_record`: a hold never backs an APPROVE.
   - (b) `record is None` raises `no_record`, except for an interim APPROVE (`interim=True`) whose `needed` is empty (LOW), which is stamped `codex=none`. That keeps step 4a's `reason=not-installed` LOW path working (`overseer.md:417`, `:432`). For `approve` (`interim=False`), `None` always raises.
   - (c) *(SR-C-H1)* For a final record: `ran = record.get("vendors_run")` must be a `list` or `tuple` whose items are all `str`, else raise `invalid_record`, before any other test here *(SR1-A5)*. If any vendor in `needed` is missing from `ran`, raise `vendor_shortfall`. So a final agy-only record after a same-head raise to HIGH is refused, never stamped `codex=none`. *(SR3-T1)* Then, if `osr.record_approves(record, osr.required_vendorset(tier))` is False, raise `not_approved`, before anything is rendered. Otherwise, if `"codex"` is in `ran`, `codex = (record.get("codex_model"), record.get("codex_effort"))`; `render_pin_stamp` validates the pair (a missing field is `None`), and its `ValueError` becomes `invalid_record` (refused, never `codex=none`). Only when `"codex"` is not in `ran` is `codex = None`. A record that ran codex is never stamped `codex=none`. *(AF20)* Return `roa.render_pin_stamp(head_sha, codex)`, **never** reading the environment or calling the resolver. The record's values are the current pin: G1c and `find_records` accept a codex-bound record only when bound to the pin just resolved (S2 D4).
   **`record_approves(rec: dict, needed: str) -> bool`** *(SR3-T1, CWE-863)*, new and public in `overseer_second_review.py`, is the part of `_gate_refusal` after its `rec is None` branch, factored out: `status` is `final`; at `needed == "none"` the verdict is `not-required`; otherwise the verdict is `approve`, `unresolved_findings` and `binary_files` are 0, and `vendors_run == vendors_list(needed)`. `_gate_refusal` calls it and returns `second_review_not_approved` when it is False, so G1c's behaviour and reasons do not change. Rule (c) is its only other caller; never restate the test. Rule (c) applies it to `approve` too, where G1c has already passed the same record at the same tier. Rules (a) and (b) are unchanged: a hold is `hold_record`, and the LOW no-record case never reaches it.
   - *(SR4-T1)* Rule (c) accepts a `tuple` and `record_approves` compares with a `list`. No change is needed: records are parsed from JSON, so `vendors_run` is always a `list`, and a tuple could only be refused.
   - *(SR4-T1)* ADR-2084 S2b's `approve-deferred` verdict fails this test, so its interim APPROVE would be refused `not_approved`. S2b must amend this contract in its own PR, without letting G1c accept that verdict for `approve`.
2. **`needs_stamp`:** `args.event == "approve"`, or `marker_appended and action == "APPROVE"`. Nothing else is stamped.
3. **Which record.** For `approve`, `gate.record` (G1c accepted it, so it is final; item 4a covers `None`). For an interim APPROVE, `state.record` from the one `state = osr.stamp_tier(...)` call, under D9's rules *(AC2, SR2-T1)*; `stamp_tier` is called only here, and `_marker_record` is not called on this path. Every other overseer verdict still uses `_marker_record`, unchanged. If `state.invalid`, raise `_StampUnavailable("invalid_record")` before `_pin_stamp_for`: a failed read never becomes `codex=none`, and an older valid record never stands in for an unreadable one at or above the needed vendor set.
4. **Where.** For `approve`, right after G1c (`:982`), **before G3** (G3 needs it). For an interim APPROVE, at the check-marker step (`:1075-1078`). `_build_pin_stamp(args, ctx, pre, gate, roa, osr) -> tuple[str, Optional[dict]] | _Outcome` returns the stamp line **and the record it was built from** (`gate.record` for `approve`), and that same record goes to `osr.check_marker`. The caller reads no record before this call. *(SR2-T1)* `roa` is loaded once, before the G3 stamp; the load at `:1040` moves up.
4a. **Scope.** *(AC20)* Stamping, `_pin_stamp_for` and `pin_stamp_unavailable` apply only when `ctx.app_role == "overseer"`; other roles' approvals count for no reader and stay unstamped. An overseer `approve` with `gate is None` or `gate.record is None` refuses `pin_stamp_unavailable`, never `AttributeError`.
5. **D-4 extension.** `_body_has_marker` also returns True when `PIN_STAMP_NEEDLE in unicodedata.normalize("NFKC", body_text).casefold()`, anywhere in the body (the AR27 rule). The error string is unchanged.
6. **Body order:** agent body; interim sentence and marker (when `marker_appended`); **the stamp line** (when `needs_stamp`); the AD-4 check marker, still the final line. Blocks are joined by `"\n\n"`. `_with_interim_signoff` is unchanged; the stamp follows its return value.
7. **Refusal.** One handler wraps both `osr.stamp_tier(...)` and `_pin_stamp_for(...)`. It catches `_StampUnavailable`, then `osr.KeyedLockTimeout`, `osr.KeyedLockUnavailable`, `OSError` and `ValueError`, most specific first *(SR-B-L1)*, and nothing is posted. Outcome: exit **1**, `payload={"audit_record": <path or null>}`, `error="pin_stamp_unavailable: <reason>: could not build the Codex pin stamp; refusing to post an unstamped authorizing verdict"`. `<reason>` is the `_StampUnavailable` reason, or `base_unpinned` (any `ValueError` from `stamp_tier`; argparse already limits `--tier`, so in practice the base), `lock_timeout`, `lock_stuck`, `not_approved_stuck`, `lock_unavailable`, `io_error`. D11 item 3 gives the handling, by reason.
   - **`lock_stuck`.** *(REL1-S1)* On `KeyedLockTimeout`, a new private helper in `pr_review_cli.py` counts the prior consecutive timeouts. It walks `audit_log.read_stream(<ctx.repo_root>)` (chronological), keeps records whose `repo`, `pr` and `head_sha` match and whose `event` is `overseer-pin-stamp-unavailable` or `overseer-interim-signoff`, and counts back from the newest while the record is the former with `reason` `lock_timeout`. Any other kept record ends the run, `lock_stuck` included, so a PR a human releases gets a fresh count. When that count + 1 reaches `osr.PENDING_STUCK_AT` (3), the reason is `lock_stuck`, else `lock_timeout`. If the read raises, the count is 0 and the failure goes to `not_verified`: the refusal, its audit event and exit 1 never depend on the read. No `approval_merge` import.
   - **`not_approved_stuck`.** *(SR4-T1)* The same helper also runs when rule (c) raises `not_approved`, and the run it counts is of either reason, in any mix: `lock_timeout` and `not_approved` both extend it, and any other kept record ends it, `lock_stuck` and `not_approved_stuck` included. At `PENDING_STUCK_AT` the current refusal picks the name: `lock_stuck` for a timeout, `not_approved_stuck` for `not_approved`. So neither reason, nor the two alternating, can defer a head for good. The audit event carries the final reason, with `tier` and `vendors_run` as for `not_approved`; no new event or key.
   - **Audit.** *(S3-OPS-N3)* Unlike `check_marker_unavailable`, it also emits `overseer-pin-stamp-unavailable` through `_write_audit`: `pr`, `repo`, `head_sha`, `head12`, `reason`, `event_requested`, `expected_action`, `tier` (the effective one, or `null`), `vendors_run` (from the selected record: `state.record` or `gate.record`; `null` when there is none, when `state.invalid`, or when `stamp_tier` raised), `actor`, `timestamp`. A failed audit write goes to `not_verified`; the exit code stays 1.
   - Item 4a's `approve` refusal uses reason `no_record` and the same handler.
8. **G3 (`:984-1010`).** *(R-A H2)* The one review compared is `roa.latest_overseer_verdict_on_head(pre.reviews, ctx.config.overseer_handle, pre.head_sha)` (`require_overseer_approval.py:221-249`, max by `(submitted_at, id)`): the call R7 reads (`approval_merge.py:430`) and G6 already uses (`pr_review_cli.py:1133`). Skip only when that verdict exists, its state is `APPROVED`, and `roa.parse_pin_stamp(verdict["body"]) == roa.parse_pin_stamp(stamp_line)` (same head, same `codex`); otherwise post. An older matching APPROVED never suppresses a post when the latest verdict differs (an A→B→A rollover, or several same-head approvals after migration), so G3 cannot skip on a verdict R7 does not read. Stricter than the ADR's "passes the stamp test against the current pin": an existing `codex=none` approval no longer suppresses a codex-bound one after a raise (§9 R2). A tightening, recorded here. The skip payload is unchanged.
9. **G6 (`:1128-1151`).** Already selects by `latest_overseer_verdict_on_head`, the same selection as item 8 *(R-A H2)*. When `action == "APPROVE"`, the skip additionally requires `roa.parse_pin_stamp(verdict["body"]) == roa.parse_pin_stamp(stamp_line)`. Other actions are unchanged.
10. **Payload (additive).**
    - `pin_stamp`: the rendered `codex=` value (`"none"` or `"<model>/<effort>"`) on a posted or skipped stamped verdict, else `null`.
    - `prior_stamp_status`: `null` when G3 or G6 skips, and when there was nothing to compare. Otherwise, when the verdict items 8 and 9 select (the latest, never an older one; *R-A H2*) is one G3 or G6 would have skipped before S3b-1, it is that verdict's status against the new stamp: `unstamped`, `duplicate`, `malformed` or `head_mismatch` as `check_pin_stamp` gives them; `stale` when both stamps name a model and the pins differ; `mismatch` when exactly one is `codex=none`. **Never `pin_unavailable`** *(S3-SR-L1, SR-B-M2)*: a new `codex=none` record replacing a model-stamped verdict is `mismatch`.
    - The `overseer-interim-signoff` audit event gains `pin_stamp` and `prior_stamp_status`; tests pinning its key set are updated in the same PR.

### D9. The interim APPROVE stamp source until S1d (#2428)

Until S1d (ADR AR30) merges, an interim APPROVE stamp's record is `stamp_tier(...).record`, chosen by `marker_record`'s rule under the same lock as the tier *(SR2-T1)*: the newest pin-valid record for the head on G1c's pinned base, or a tierless hold.
> **Record and tier rules for an interim APPROVE stamp.**
> - If the records directory is not private, or a record file for the head at or above the vendor set `tier` requires is present but unreadable or invalid, refuse with `pin_stamp_unavailable` (`invalid_record`). A bad file for a lower set is ignored, as in G1c. *(SR2-T1, SR2-T1a)*
> - If the record is a hold, refuse with `pin_stamp_unavailable` (a hold never backs an APPROVE).
> - `tier` is `stamp_tier(...).tier` (`max(--tier, raise, record floors)`), never `--tier` alone. *(SR-B-L2)*
> - If the record is `None`: at MEDIUM or above, refuse with `pin_stamp_unavailable`; below MEDIUM, stamp `codex=none`. This keeps step 4a's `reason=not-installed` LOW path working.
> - A final record that did not run every vendor `tier` requires (HIGH and above: `codex`) is refused with `pin_stamp_unavailable`. *(SR-C-H1)*
> - A final record that covers the tier, passes `record_approves` and is not codex-bound is stamped `codex=none`. *(SR4-T1)*
> - A final record that covers the tier but does not pass G1c's verdict and finding test (`record_approves`) is refused with `pin_stamp_unavailable` (`not_approved`). *(SR3-T1)*
>
> *Corrected 2026-12-25 (SR3-T1):* this list used to leave the record's verdict and finding counts to S1d. No path loses anything. Step 4a posts Expected action `APPROVE` only on an `approve` or `not-required` OSR line, or a `reason=not-installed` line proven LOW (no record). A `request_changes` result bounces, or goes to the human as `OTHER`, disputed and ruled-on findings included. S1d (#2428) still owns G1c's exit 3 reasons, the raise on a shortfall, `request-reviewer` on PROPOSE_ONLY, and the write protection of the records.

*(AC2, Q2.)* A `codex=none` stamp is unaffected by a rollover (no codex result backs it). When S1d lands, its accepted record becomes the source.

### D10. R7: `approval_merge.py` (ADR S3-3 row 3)

1. **Snapshot.** `ApprovalMergeSnapshot` gains one last field, `codex_pin: Optional[tuple[str, str]] = None`. `ApprovalMergeDecision` gains `codex_pin` (default `None`): the pin R7 matched, set only for a model stamp.
2. *(AC10)* **`fetch_snapshot`** gains the keyword-only argument `resolve_pin`. Its default reads `scripts/framework/codex-pin.conf` at the **default-branch tip through the GitHub contents API**, as CI does: same path constant, same `type`/`path`/`encoding`/`size`/base64 checks, same `roa.parse_codex_pin_conf`. It goes through `scripts/automation/lib/github.py`'s retry/backoff read (with the REL-S5 cap below), never the local working tree.

   A failed read stores `None` (R7: `_und(7, "missing:codex_pin")`). Validation is `roa.trusted_pin_from_contents`, shared with `read_trusted_pin`, so the readers cannot drift.
   - **Call.** *(SEC-Sd)* First `github.get_branch(owner, repo, default_branch)`, which reads `git/ref/heads/<branch>` and so names a branch, never a tag. Its `object.sha` must fullmatch `[0-9a-f]{40}`. Then `github.get_contents(owner, repo, roa.CODEX_PIN_CONF_REL, ref=<that sha>)`. A tag that shares the branch's name therefore cannot choose the pin. AC10's intent (the live default-branch tip, the object CI's ref-less read returns) is unchanged. A `None` ref, a non-40-hex `object.sha` or any raise stores `None`, and `get_contents` is not called.
   - **Bounded wait.** *(AC29, replacing the REL-S5 global cap)*
     > `github._run_gh` gains a keyword-only `max_retry_after: Optional[float] = None`. `None` keeps today's behaviour exactly, for every existing caller. When it is set, the Retry-After sleep is `min(retry_after, max_retry_after)`, and a non-finite or negative Retry-After counts as absent. `get_branch` and `get_contents` pass it through as a keyword. Only R7's default `resolve_pin` passes `max_retry_after=60`.
     >
     > A capped retry that is still rate-limited raises `RateLimitError`, which fails closed (`_und(7, "missing:codex_pin")`).
     - *(REL-N6)* The 60 is `approval_merge.PIN_READ_MAX_RETRY_AFTER_SECONDS = 60`, commented "same value as `rerun_gate_checks.RATE_LIMIT_SLEEP_CAP_SECONDS` (AC12(b)); that plain script cannot import this module". That constant carries the reverse comment.
     - *(CR-N15)* `get_ref` (`github.py:307`), which `get_branch` wraps, also forwards `max_retry_after`.
     - **Total deadline.** *(REL1-S3, replacing REL-N8's 10-11 min bound)* `read_tip_pin` finishes within `PIN_READ_DEADLINE_SECONDS = 90` across both calls, or returns `None`. It computes one `deadline = time.monotonic() + 90` and passes it to both. `_run_gh`, `get_ref`, `get_branch` and `get_contents` gain the keyword-only `deadline: Optional[float] = None`; `None` keeps today's behaviour. Because `_run_gh` blocks in only three places, it enforces the deadline at each:
       - **Attempt:** none starts at or after the deadline (`GitHubError`), and `subprocess.run` gets `timeout=min(30, remaining)`.
       - **Sleep:** a backoff or Retry-After sleep that would reach the deadline is not taken; the loop raises the error it raises when retries run out.
       - **401:** no token re-mint (it alone may take 90 s). The command's earlier reads have already re-minted an expired token. Raises the existing `GitHubError(status_code=401)`.
     - No thread or signal is used. R7's other reads keep today's waits.
   - `GitHubError` and `RateLimitError` store `None`. Type: `resolve_pin: Optional[Callable[[], Optional[tuple[str, str]]]] = None`. It runs once, **immediately before the gate read** (`:276`), after the mergeability polls. The default is the public `read_tip_pin(owner, repo, default_branch) -> Optional[tuple[str, str]]`, which D11 and item 6 also call and which never raises.
3. **R7 (`:429-440`).** After the existing `verdict_kind` check, run `status = roa.check_pin_stamp(verdict["body"], head, lambda: snapshot.codex_pin)`.
   - `"pin_unavailable"` returns `_und(7, "missing:codex_pin", head)`.
   - Any other non-`"ok"` value returns `_ne(7, f"pin_stamp_{status}", head)`. The new reasons are `pin_stamp_unstamped`, `pin_stamp_duplicate`, `pin_stamp_malformed`, `pin_stamp_head_mismatch` and `pin_stamp_stale`.
   - `NOT_ELIGIBLE` continues to the normal chain (ADR S3-4). The early-stop snapshot never reaches R7.
4. **`to_dict`** is unchanged (the new decision field is not in it); the reason carries the status.
5. *(AC25)* CI uses set semantics (any stamp-`ok` overseer APPROVED on the head), R7 the latest verdict. Intentional; both fail closed.
6. *(SR-B-H1, CWE-367)* **The merge is bound to the pin R7 matched.** `overseer_merge_cli._Merger._preflight` runs just before the PUT. **First**, and only when `decision.codex_pin is not None`, it calls `am.read_tip_pin(...)` again; its existing PR-state and activity re-reads follow and stay last. The pin read can take up to 90 s, so running it last would widen the `hos-halt`, label and base window. A `None`, or a pin different from `decision.codex_pin`, takes the existing `MERGE_ABORTED_STATE_CHANGED` path with reason `the trusted Codex pin changed or could not be re-read`: no PUT, no failure record, re-evaluated next cycle (then `pin_stamp_stale`). A `codex=none` stamp needs no re-read.
   - **Age limit.** *(SR1-C3)* Immediately before that pin read, `_preflight` takes `t = time.monotonic()`. Its last step, after every other re-read and with only the PUT to follow, aborts the same way when `time.monotonic() - t > MERGE_PIN_MAX_AGE_SECONDS` (180, in `overseer_merge_cli.py`), with reason `the trusted Codex pin was read more than 180 s ago`. The later re-reads page and back off without a cap, so without this the pin's age at the PUT has no bound. What remains is R12.

### D11. Keeping the "reuse the record" path honest: `stamp-status`

`overseer.md`'s "Unchanged head awaiting the human: reuse the record" path (`:496-524`) posts nothing while its conditions hold, so after a rollover or S3b-1's deploy an unstamped or stale interim APPROVE would never be re-posted (G6 never runs; the model cannot compare a stamp with the pin). So:

1. **New read-only subcommand.** `pr_review_cli.py stamp-status --app overseer --pr <N> [--repo o/r]`, with its own parser (no `--tier`, no body).
   - It runs `_resolve_preamble`, takes `roa.latest_overseer_verdict_on_head(pre.reviews, overseer_handle, pre.head_sha)`, and classifies it:
     - `no_verdict` when there is none;
     - `not_authorizing` when it is neither APPROVED nor a valid interim sign-off with action APPROVE;
     - otherwise `roa.check_pin_stamp(body, head, lambda: local)`, with `local = osr.resolve_codex_pin(osr._MODULE_TOOLS_ROOT)`, resolved once, only after a verdict is classified as authorizing.
   - *(S3-OPS-S1)* **S3b-1** reads no tip pin. Its payload is `{"stamp_status": <one of STAMP_STATUSES, or no_verdict / not_authorizing>, "head_sha", "review_id", "stamp_pin", "local_pin"}`, with no `trusted_pin` or `pin_lag` key.
   - **S3b-2** adds those two keys. When the stamp names a model it also reads `am.read_tip_pin(...)` (`approval_merge` imported inside the handler), with the default branch from the PR object's `base.repo.default_branch`. That read is reporting only: it never changes `stamp_status` or the exit code. A missing or non-`str` `default_branch` (or a missing or non-dict parent), or any import or read error, gives `trusted_pin` `null` and `pin_lag` `null`, still exit 0. *(SR1-A4)*
   - A pin is `"<model>/<effort>"`, `"none"` (`stamp_pin` only) or `null` (unreadable or not read). `pin_lag` is `true` when `local_pin` and `trusted_pin` are both known and differ, `false` when equal, else `null`. So `ok` with `pin_lag: true` reads "the overseer thinks it is fine, CI will call it stale".
   - Exit 0 whenever a status was computed; preamble failures keep their codes. *(S3-OPS-N2)* It stays strictly read-only: it never posts, labels or writes audit. A skip writes no audit record. Only a skip on a verdict CI would refuse is recorded, by D13 from S3b-2 on. *(OPS1-F5)*
   - *(AC24)* It registers in `_HANDLERS` with envelope `subcommand: "stamp-status"`, through `main()`'s generic context.
2. **`bootstrap/pr_review.sh`.** Add `stamp-status` to the token-minting `case` (`:142-148`) and the header usage. Nothing else.
3. **`overseer.md`.** One condition is added to the reuse list. "If `recorded`'s body carries `Expected action: **APPROVE**`, run `bash bootstrap/pr_review.sh stamp-status --app overseer --pr <n>`. The condition holds when it exits 0 with `stamp_status` `ok`, `head_sha` equal to this head and `review_id` equal to the reused review's `id`. Evaluate it **last**, only when every other reuse condition holds, so a `pin_unavailable` or failed call never skips a PR that would otherwise be reviewed; if another condition fails, review in full. On `pin_unavailable`, or a failed call, skip the PR this cycle, posting nothing: this is the one failed read that does not mean a full review. Log one stdout line `STAMP-SKIP: PR #<n> head <sha8> — <pin_unavailable|call_failed>` and name it in the cycle report. On any other result, end the reuse." *(AC16, REL1-S2, OPS1-F3)* `bootstrap/overseer-cron-prompt.md` restates the reuse list, so it carries the same condition. *(AF23)* It gains this last bullet: "- Checked last, only when every condition above holds: if that review's expected action is `APPROVE`, `bash bootstrap/pr_review.sh stamp-status --app overseer --pr <n>` exits 0 with `stamp_status` `ok`, `head_sha` equal to this head and `review_id` equal to the reused review's `id`. On `pin_unavailable` or a failed call, skip the PR this cycle, post nothing, log `STAMP-SKIP: PR #<n> head <sha8> — <pin_unavailable|call_failed>` instead of the `LENS-REUSE` line, and name it in the cycle report. On any other result, review in full." Its sentence "Any failed read, or any condition not holding, means a full review" becomes "Except for that `stamp-status` skip, any failed read, or any condition not holding, means a full review". Also: "Never quote stamp or marker text (`hos:overseer-pin`, `hos-overseer-check`, `hos:overseer-interim-signoff`) in a verdict body; paraphrase it, because the wrapper refuses those strings." *(AC23)*

   Step 4a gains the handling of `pin_stamp_unavailable`, by its reason. Never retry it in the same cycle.
   - `vendor_shortfall`: take step 4a's `second review tier shortfall` path (Expected action `OTHER`).
   - `lock_timeout`: post nothing, change no label, re-evaluate next cycle, as for a G1c refusal. A label would hold the PR for a human over a transient fault.
   - `not_approved` *(SR3-T1)*: the same as `lock_timeout`. The record changed after this cycle's OSR line was written; the next cycle's line reports the record's verdict and step 4a acts on it. Never re-post as another action to get past it. *(SR4-T1)* The wrapper bounds both reasons: the third such refusal in a row on a head comes back as `lock_stuck` or `not_approved_stuck`.
   - Any other reason, `lock_stuck` and `not_approved_stuck` included: `check_marker_unavailable`'s handling (escalate, `needs-human`). *(SR4-T1)* For `not_approved_stuck`, also say in the escalation: "The stored second review does not approve this head, although this cycle's OSR line did."

   The step 6 paragraph beginning "If `submit-verdict` exits 1 or 2" gains: "The one exception is an exit 1 whose `error` begins `pin_stamp_unavailable:`. Handle it by reason, as step 4a says; do not halt the cycle, and record no disposition for the refused call. For a PR continuing under step 4a's `reason=not-installed` LOW rule, the not-installed fallback applies instead." *(CR1-M5, REL1-N1)*

   In step 4a's "Never ask for approval without it" rule, the last sentence becomes: "The wrapper refuses an interim `APPROVE` (`pin_stamp_unavailable`) whose record lacks a vendor the tier requires, or does not pass G1c's verdict and finding test. That does not replace this rule: with no record below MEDIUM, only this rule applies." *(SR-C-H1, SR3-T1)*

   *(SR3-T1)* Both quoted reuse conditions compare `head_sha` and `review_id`. A mismatch is a full review, not a skip, so a lasting mismatch cannot stall the PR; `--expected-head` refuses that review's authorizing verdict if the head moved. In step 4a, `invalid_record` clears as D8 item 1 says: "It clears with a new review run only when the bad file is for the vendor set this tier needs. Otherwise it needs a new head, or an operator to inspect and remove that file or fix the directory's mode. You never repair it yourself." *(SR4-T1)* It also says: "If the directory's mode is wrong, ask the human to fix it before removing `needs-human`; otherwise later reviews stay `pending` with no escalation."

Ruled accepted. ADR S3-3 gains the `stamp-status` row (S3 review iteration 1). *(AC6)*

### D13. Stall records (S3-OPS-M1)

**Where, and why there.** In `overseer_merge_cli._run_with_config`, right after the decision, when the outcome is `NOT_ELIGIBLE` or `UNDETERMINABLE` (`DEFER` still writes nothing, ADR-2213 AD-7). **On `MERGE`, only the clearing half runs** *(SR1-A1)*: a re-stamped PR that a human has already approved goes straight from a stall to `MERGE`, and its streak must close. It runs after `_Merger.merge()` returns, whatever that result is, so it cannot delay the PUT. It calls `stall_streak(snapshot.audit_events, ..., action=None)` and writes one `-cleared` event if `open`. It classifies nothing (R7 has just passed the stamp), resolves no pin and never comments; `stamp_stall` is `null`. Its own `try` sends any failure to `not_verified` only: the outcome, exit code and merge never change. `overseer.md` step 1a and the cron prompt make this command the literal first call for **every** actionable PR, every cycle, before any path that can end the PR's handling: `skipped-held`, a pending second review, the CI deferral, the lens reuse, a skip on `stamp-status`. The snapshot already holds the reviews, the trusted pin and this PR's audit events. So the detector is code, needs no new model call and no new state file, and D11 stays read-only. The read-only twin (`approval-merge`) records nothing.

**The rule.** A PR is stalled when the overseer's posted authorizing verdict on the current head is one CI would refuse, or when its state could not be read. That covers `stamp-status` `pin_unavailable`, a failed call and the R4 lag. If `stamp-status` alone fails while the posted stamp is good, nothing needs re-posting and there is no stall.

```
# approval_merge.py (pure, except read_tip_pin)
EVENT_STAMP_STALL = "overseer-stamp-stall"; EVENT_STAMP_CLEARED = "overseer-stamp-stall-cleared"
class StampStall(NamedTuple): reason: str; stamp_pin: str | None; verdict_id: int | None
class StallStreak(NamedTuple): count: int; escalated: bool; same_cycle: bool; open: bool; reason: str | None
def classify_stamp_stall(snapshot, config, local_pin: tuple[str, str] | None) -> StampStall | None
def stall_action(reason: str, held: bool | None) -> str                  # "relabel" | "sync" | "check"
def stall_streak(audit_events, repo: str, head: str | None, action: str | None, cycle_id: str | None) -> StallStreak
```

1. **`classify_stamp_stall`.** Take the verdict R7 reads; not authorizing (R7's `verdict_kind` rule) gives `None`. Then `status = roa.check_pin_stamp(body, head, lambda: snapshot.codex_pin)`. `ok` gives `None`: CI accepts the verdict, so nothing is stalled. Only when `status` is `pin_unavailable` or `stale` *(SR1-A2)*, first match wins: `trusted_pin_unavailable` (`snapshot.codex_pin` is `None`), `local_pin_unavailable` (`local_pin` is `None`), `clone_lag` (`local_pin` differs from `snapshot.codex_pin`). Otherwise `stamp_<status>`; so `head_mismatch`, decided without the pin, is always `stamp_head_mismatch`. **`clone_lag` is the R4 detector**: it puts the local pin next to the pin CI trusts.
2. **Inputs.** `local_pin` is `osr.resolve_codex_pin(osr._MODULE_TOOLS_ROOT)`, called only when the stamp names a model. A `SnapshotReadError` whose `what` is `pull`, `repo` or `reviews` (the reads `stamp-status` also needs) gives reason `read:<what>`, and the PR's events come from `am.read_audit_events`. *(CR1-S3)* `SnapshotReadError` gains `pull: Optional[dict] = None`; `fetch_snapshot` sets it on every error raised after its first PR read. With it (always for `repo` and `reviews`), the head (`null` unless 40-hex), `held` and the `hos-halt` exclusion come from that PR object, with no further read. Without it (the first `pull` read failed), the head and `held` are `null` and `hos-halt` cannot be checked, so the stall is recorded. The pins and `verdict_id` are `null` on every `read:*`. Nothing is recorded for an early-stop snapshot (closed, merged, draft) or a PR carrying `hos-halt` (a deliberate hold). Any other `what` records nothing. `osr` is imported inside the recorder's own `try`, so an import failure cannot break the merge command.
3. **`stall_streak`.** *(REL1-M2, OPS1-F1, CR1-S1, SEC1-N2)* Read the newest `overseer-stamp-stall` or `-cleared` event (the last in `read_audit_events` order) for the PR whose `repo` also equals this one. Each reason has one **action**, the one item 5's comment asks for: `relabel` (`held` and a `stamp_*` reason), `sync` (`clone_lag`, `local_pin_unavailable`), `check` (anything else). The count is that event's `consecutive` + 1 when it is a stall with the same `action` whose `head_sha` equals the current one or either is `null`; else 1, not `escalated`. So a change of action starts a new streak, which gets its own comment at its third cycle. A `consecutive` that is not a positive `int` counts as 0. The audit log is the counter: `_AUDIT_EVENTS` gains the two names. Fields:
   - `same_cycle`: the event is a stall with an equal, non-null `cycle_id`, whatever its action. This cycle is already recorded: write and post nothing; `count` and `escalated` are that event's.
   - `escalated`: the event continues this streak and has `escalated: true`. `count` is then that event's own `consecutive`, because no event is written.
   - `count`: otherwise, the value this cycle's event carries.
   - `open`: the event is a stall, of any head or action. `reason` is its reason, else `null`. When the PR is not stalled the caller passes `action=None` and uses only `open`, `reason` and `count` (that event's `consecutive`) for `-cleared`.
4. **Event `overseer-stamp-stall`,** one per stalled PR per cycle **until the streak is `escalated`, then none**, so a held PR normally writes three per action, not one every cycle for days: `repo`, `pr`, `head_sha`, `head12`, `reason`, `action`, `consecutive`, `held` (the PR carries `needs-human`), `verdict_id`, `stamp_pin`, `local_pin`, `trusted_pin`, `escalated`, `actor`, `cycle_id`, `timestamp`. When a PR with an open streak is no longer stalled, one `overseer-stamp-stall-cleared` (`consecutive`, last `reason`) closes it.
5. **Escalation at N = `osr.PENDING_STUCK_AT` (3) cycles,** the existing stuck bound. When `consecutive >= 3` and the streak is not yet `escalated`, post **at most one** PR comment, then write the event with `escalated: true`, which is sticky for the streak. After that, only `-cleared` or a new action's streak can follow. The payload still reports the stall every cycle, with the escalated event's count. The comment's last line is `<!-- hos:stall-notice head=<40-hex or none> action=<action> pin=<trusted pin m/e or none> -->`. It is not stamp or marker text. **Before posting**, look for that exact line in a comment by the overseer login with `user.type == "Bot"`, using a fresh `github.list_issue_comments(..., max_pages=10)`, never `snapshot.issue_comments`: with `max_pages`, a partial read raises, and so counts as unreadable. If it is there, post nothing and write the event with `escalated: true`. If the comments cannot be read, post nothing and leave `false`. The post is `github.post_comment(..., retries=0)`; `post_comment` gains that keyword, with a default that keeps today's behaviour. A failed post leaves `false`, and the next cycle looks for the line again before retrying. So a failed event write or a lost POST reply never posts a second comment. *(REL1-M1)*
   - **`post_comment`.** `retries` is keyword-only, defaults to `_run_gh`'s own (`3`), and goes to the POST and its read-back. The four existing callers (`overseer_merge_cli.py` twice, `merge_authority.py` twice) do not pass it, so they do not change. With `retries=0` nothing sleeps, so the post takes at most two 30 s calls, plus a token re-mint after a 401.
   - **The marker line** matches after trailing whitespace and CR are stripped. It contains none of the strings the existing detectors look for: `hos:overseer-pin` (stamp and D-4), `hos-overseer-check` (D-4, AD-4), `<!-- hos:overseer-interim-signoff`, `hos:merge-on-human-approval-failed` (R12), `<!-- hos-bounce`, `<!-- hos-escalation`. The stamp and sign-off parsers read reviews, not comments.

   The comment has the executive-summary shape of `_failure_comment`: the reason, the count, the three pins, and the action. First, by reason: *(AF18)*
   - `clone_lag` or `local_pin_unavailable`: the operator syncs or repairs the overseer's checkout (§7 step 3).
   - `trusted_pin_unavailable` or `read:*`: the operator checks the overseer's cycle log and GitHub's status.
   - `stamp_*`, not `held`: the operator checks the overseer's cycle log for why it has not re-posted.
   - `stamp_*`, `held`: no first step; the text below is the action.

   Then, whenever `held` is true and the reason is neither `read:*` nor `trusted_pin_unavailable`, this fixed text. (Those two do not show that the stamp is bad, so they never ask for the label's removal. *(SR1-A3)*) A held PR still needs it after the first step, and the `relabel` streak's own comment would come only three cycles later:

   "While `needs-human` is on this PR, the overseer does not re-review it, so this check stays red even after you approve. If the label is there only because the PR is waiting for a human approval, remove it once, after any step above is done. The overseer then reviews this commit again in full, which may change its verdict, and puts the label back if a human is still needed. An existing human approval of this commit still counts, so the PR can then merge on it without asking again. If the PR is held for any other reason, such as a failed merge, a second-review hold, another escalation or a person's request to hold it, leave the label on."

   The code does not decide which kind of hold it is; the human does.

   **No label is applied, deliberately.** `needs-human` makes the second-review phase skip the PR (`skipped-held`), which would prevent the very re-post that clears the stall. The comment names no `@login` and no stamp or marker text.
6. **Never a gate.** The recorder changes no outcome and no exit code. Everything in it is caught; a failed write or post goes to `not_verified` and stderr. The non-`MERGE` return in `_run_with_config` passes no `not_verified` today; it must. The payload gains `stamp_stall`: `null`, or `{reason, consecutive, escalated, held, stamp_pin, local_pin, trusted_pin}`. `overseer.md` step 1a gains one sentence: "When `stamp_stall` is not null, name its `reason` and `consecutive` in this cycle's report and continue as `outcome` says; the command has already recorded it, and has commented if it was due." The module docstring's "only on MERGE" sentence is corrected.

### 5.2 S3b-1 and S3b-2 telemetry and audit

- **CI** (S3b-2)**.** Fixed stdout/stderr lines per D7; exit 2 is an `::error::`. CI writes no audit log.
- **New audit events.** `overseer-stamp-stall`, `overseer-stamp-stall-cleared` (D13, S3b-2), `overseer-pin-stamp-unavailable` (D8 item 7, S3b-1).
- **Wrapper** (S3b-1)**.** `pin_stamp` and `prior_stamp_status` in the envelope and on `overseer-interim-signoff`. The refusal `pin_stamp_unavailable`. `overseer.md`'s `STAMP-SKIP` stdout line.
- **R7** (S3b-2)**.** Five new `NOT_ELIGIBLE` reasons and one `UNDETERMINABLE` reason. They flow into the existing `merge-on-human-approval-*` payload's `decision.reason`.

### 5.3 S3b-1 and S3b-2 test catalogue

§5.1 gives each ID's slice; B40-B41 landed in S3a. Existing tests that change:
- `test_pr_review_resolution.py` (S3b-1): an interim APPROVE with no covering record, a hold or an unpinnable base is now refused. *(CR1-M1)*
  - `mk_02`, `mk_03b` (its `comment` dict), `mk_12` and `g1c_16` switch to `disposition="HUMAN_REQUIRED", expected_action="OTHER"`, which is never stamped.
  - `mk_03` and `mk_11` do the same; their assertions about the check marker are unchanged.
  - `mk_04` keeps APPROVE and first calls `kit.write("agy")`.
- `test_pr_review_wrapper.py` (S3b-1):
  - `test_w18_ambiguous_post_response_recovers_without_duplicate_post`: the rebuilt recheck body gains the stamp block before the check marker. `AMBIGUOUS_SUBMIT_GH_STUB`'s PR object has no `base`, which would refuse all three `test_w18_*` cases as `base_unpinned`; it gains `base.sha`, as `GH_STUB` has.
  - `test_w_idem_2`, `_4`, `_7` and `test_eh_06b`: the prior sign-off body gains the matching stamp.
  - `test_eh_06a`: the prior APPROVED review's body gains the matching stamp (it already has `user.type: "Bot"` and `submitted_at`).
- `test_overseer_second_review.py` (S3b-1): `test_d7_u1`'s allowlists gain `stamp_tier` (a caller of `_record_floor_tiers`) and `_invalid_record_present` (a user of `_UNBOUND`). *(SR2-T1)*
- `test_require_overseer_approval.py` (S3b-2): *(CR1-S4, SR-B-L3)*
  - the `overseer_has_approved` tests (`:65-91`) are replaced by B13;
  - `test_main_exits_0_when_overseer_approved` and `test_main_uses_github_repository_env_when_repo_flag_absent`: the review gains `user.type: "Bot"`, `commit_id: HEAD` and an `S(HEAD, None)` body;
  - the `_ovs` helper appends `S(head, None)` when `marker=True`. That covers every interim test that expects 0, 2 or a human-approval message (`g_hr_1`, `g_merge_1`, `g_desig_*`, `g_cfg_*`, `g_head_*`, `eligible_*`, the code-owner error cases). `test_g_po_1_propose_only_passes` builds its own marker and appends the stamp itself. The `g_621_*`, `g_forge_*`, `g_revoke_1` and `g_dismiss_1` results do not change.
- `test_pr_review_wrapper.py` (S3b-2): B33 now asserts that `trusted_pin` and `pin_lag` are present, and `null`: `GH_STUB`'s PR object has no `base.repo`. *(SR1-A4)*
- `test_approval_merge.py` (S3b-2): `overseer_marker_body` gains `S(HEAD, None)`, so the replay fixtures stay authorizing; `test_replay_7_unmarked_overseer_approval` sets its own body and appends the same stamp.
- `test_overseer_merge_cli.py` (S3b-2): `World` must stub `get_branch` and `get_contents`, because the default `resolve_pin` calls them. Its reviews come from `make_reviews()`, so with that stamp no existing case is a stall, and `test_cli_nowrite_defer_not_eligible_undeterminable` and `test_cli_idem_2_unapproved_reruns_write_nothing` keep `writes == []`.
- `test_github.py` and `test_route_pr.py` need no change: the new keywords have today's defaults.

Fixtures: **F-REV(state, login, type, commit, body, submitted_at, id)** a review dict; **S(head, codex)** `render_pin_stamp(head, codex)`; **H**, **H2** distinct 40-hex heads; **P** `("gpt-6.2-sol", "high")`, **P2** `("gpt-7", "high")`; **GP(v)** a `get_pin` returning `v` and counting calls.

`test_pr_review_wrapper.py`'s `Harness` (S3b-1) also copies `scripts/oversight/lib/vendor_invoke.sh`, `scripts/oversight/run_with_retry.sh`, `scripts/oversight/lib/audit_log.sh` and `scripts/framework/codex-pin.conf`. Without them the CLI resolves no pin. B33's `pin_unavailable` case removes the copied conf. S3b-2 also copies `scripts/automation/lib/approval_merge.py` and anything it imports that is not yet copied (B64). *(CR1-M2)*

`tests/framework/test_require_overseer_approval.py` (B1-B10 in S3b-1, B11-B22 in S3b-2):

| ID | Asserts |
|---|---|
| B1 | `render_pin_stamp(H, P)` and `(H, None)` both fullmatch `PIN_STAMP_RE`, and their exact strings are pinned. |
| B2 | `render_pin_stamp` raises `ValueError` for each: a 39-hex head; an upper-case head; model `a b`; model `a/b`; effort `High`; a 129-char model; model `none` *(S3-SR-M1)*; `codex=("m",)`; `codex=["m","e"]` (a list, not a tuple); `codex=("m", 1)`. |
| B3 | parse: body without a stamp is `unstamped`; `None` and `123` are `unstamped`. |
| B4 | parse: two identical valid stamps is `duplicate`. One valid plus one `<!-- HOS:Overseer-Pin junk -->` is `duplicate`. One valid plus the needle mid-line in prose is `duplicate`. |
| B5 | parse: a stamp with a trailing space, a leading space, `v=2`, `codex=none/x`, `codex=m/`, or a full-width `ｈos:overseer-pin` (NFKC → needle) is `malformed`. |
| B6 | parse: a CRLF body with one valid stamp parses. A lone `\r` at the line end is `malformed`. |
| B7 | check: H2 stamp checked against H is `head_mismatch`, and `get_pin` is never called. |
| B8 | check: `codex=none` is `ok`, and `GP(None)` is called 0 times. |
| B9 | check: P stamp with `GP(P)` is `ok`; with `GP(P2)` is `stale`; with `GP(None)` is `pin_unavailable`. Each calls `get_pin` exactly once. |
| B10 | `parse_codex_pin_conf` on the shipped conf is P. Every A3-A14 invalid case is `None`. It never raises on 200 random ASCII strings (seeded). |
| B11 | `read_trusted_pin`: the `subprocess.run` stub asserts the exact argv `["gh","api","--include","repos/o/r/contents/scripts/framework/codex-pin.conf"]`, with no `ref` and no `-f`. A reply of `HTTP/2.0 200 OK\r\n<headers>\r\n\r\n<valid JSON>` returns P. Stderr carries no header or body text. *(CR-N3)* |
| B12 | `read_trusted_pin` returns `pin=None` for each: a 404; an unparseable status line; non-JSON; `type:"symlink"`; `path` differing; `encoding:"none"`; `size` 0, 4097, or a `str`; bad base64; a decoded length ≠ `size`; non-ASCII content; an invalid conf; *(AC15)* `TimeoutExpired` or `FileNotFoundError` from `gh` (neither escapes). Each: one stderr line, no content. A 404: one call, `failure` `permanent`. |
| B13 | `overseer_approvals_on_head` excludes: another login; `type` missing or `"User"`; `commit_id` H2; state COMMENTED. It includes upper/lower-case login variants. |
| B14 | main: a stamped P approval on H with conf P exits 0. |
| B15 | main: a stamped P approval with conf P2 exits 1, and stderr names `stale`. |
| B16 | main: an unstamped (legacy) approval exits 1, and the message names `unstamped` (migration, S3-4). |
| B17 | main: a `codex=none` approval with the contents read failing exits 0, and the contents API is **not** called. |
| B18 | main: a P-stamped approval with the contents read failing exits 2. |
| B19 | main: two approvals on H, one stale and one current, exit 0. One stale plus one `codex=none` exits 0. |
| B20 | main: an approval on H2 never counts; an event head ≠ live head exits 1 even with a valid approval (`resolve_head` first). |
| B21 | main, interim APPROVE plus a human approval: stale 1, current 0, unstamped 1, pin read failure with a model stamp 2. |
| B22 | main, interim path: action DECIDE, no stamp, plus a human approval exits 0 (unchanged). |

`tests/automation/test_pr_review_wrapper.py`, S3b-1 (real `pr_review.sh` → real CLI, stubbed `gh`/osr as the file already does; B25 is in `test_pr_review_resolution.py`):

| ID | Asserts |
|---|---|
| B23 | approve posts a body whose last three blocks are agent text, `S(H, P)` from G1c's record, and the check marker (final line); `parse_check_marker` still parses it. |
| B24 | approve with an accepted `agy`-only record (MEDIUM) stamps `codex=none`. |
| B25 | *(file `test_pr_review_resolution.py`, CR1-M3)* approve with a record whose `codex_model` is not a str: exit 1, `pin_stamp_unavailable: invalid_record`, **no POST**, no `codex=none`. *(SR1-A5)* The same for no `codex_effort` key, no `vendors_run` key, and `vendors_run` `None`, `"codex"` or `["codex", 1]`. `osr.approval_gate` is monkeypatched to return `ok` with this record and `diag["required_tier"]` `HIGH`. |
| B26 | G3: an existing APPROVED on H carrying `S(H,P)`, record P: skip `already_approved_on_head`, `prior_stamp_status` null. |
| B27 | G3: an existing APPROVED on H unstamped, or stamped P2, or stamped `none` while the record is P: **posts**, with `prior_stamp_status` `unstamped` / `stale` / `mismatch` respectively. |
| B28 | interim APPROVE (PROPOSE_ONLY) posts the order agent text, sentence, interim marker, stamp, check marker. `valid_interim_signoff` still parses it. |
| B29 | *(AC2)* Three cases, interim APPROVE. (a) No record at `--tier MEDIUM`: refused, `pin_stamp_unavailable`, no POST. (b) No record at `--tier LOW`: stamped `codex=none` and posted. (c) A hold record at `--tier LOW`: refused, `pin_stamp_unavailable`, no POST. Reasons `no_record`, none, `hold_record`. |
| B30 | G6: the latest interim APPROVE on H with the same stamp skips. With an unstamped or different stamp, it posts. Interim REQUEST_CHANGES with no stamp still skips (unchanged). |
| B31 | interim REQUEST_CHANGES, DECIDE and OTHER bodies carry **no** stamp line. |
| B32 | D-4: an agent body containing `hos:overseer-pin`, or `HOS:OVERSEER-PIN`, or the full-width form, mid-line: exit 2 `body_contains_marker`. |
| B33 | `stamp-status`: each of `no_verdict`, `not_authorizing`, `ok`, `stale`, `unstamped`, `pin_unavailable` (resolver `None`) yields that `stamp_status`, exit 0, with `stamp_pin` and `local_pin` asserted, no `trusted_pin` or `pin_lag` key (until S3b-2), no POST and no audit file. |

`tests/automation/test_approval_merge.py`, S3b-2:

| ID | Asserts |
|---|---|
| B34 | R7: APPROVED latest verdict with `S(H,P)` and snapshot pin P passes R7 (decision proceeds to R8). |
| B35 | R7: the same with pin P2 gives `NOT_ELIGIBLE`, rule 7, `pin_stamp_stale`. |
| B36 | R7: unstamped gives `pin_stamp_unstamped`. A duplicate stamp gives `pin_stamp_duplicate`. |
| B37 | R7: a model stamp with snapshot pin `None` gives `UNDETERMINABLE`, rule 7, `missing:codex_pin`. A `codex=none` stamp with pin `None` passes R7. |
| B38 | R7: interim `action=APPROVE` marker verdicts take the same four outcomes as B34-B37. |
| B39 | `fetch_snapshot(..., resolve_pin=GP(P))` stores P (GP called once). *(AC10, SEC-Sd)* The default calls `github.get_branch(owner, repo, default_branch)`, then `github.get_contents` with `roa.CODEX_PIN_CONF_REL` and `ref=<object.sha>`, then `roa.trusted_pin_from_contents`. A raised `GitHubError` stores `None`. An `open` spy records no conf path. |

`tests/framework/test_codex_pin_conf_parity.py` (**lands in S3a**, AC4; the IDs are kept):

| ID | Asserts |
|---|---|
| B40 | For every A33 case, `parse_codex_pin_conf` and the bash loader agree (both `None` or the same pair). The bash side reads `_VENDOR_INVOKE_DEFAULT_CODEX_*`, **not** `vendor_invoke_codex_pin`, keeping the credential check out. |
| B41 | Credential-shaped case: Python returns the value, `vendor_invoke_codex_pin` rc 1. The divergence is pinned as intended (D1). |

Added by AC9-AC27 and round 2:

| ID | Slice | File | Asserts |
|---|---|---|---|
| B42 | S3b-2 | `test_approval_merge.py` | *(AC10)* The local conf is P and the tip conf, via the stubbed `get_contents`, is P2. R7 on a P-stamped APPROVED gives `NOT_ELIGIBLE`, rule 7, `pin_stamp_stale`. |
| B43 | S3b-1 | `test_pr_review_resolution.py` | *(AC11)* Interim APPROVE with `--tier LOW`, a HIGH raise file present and no record: refused, `pin_stamp_unavailable`, no POST. Unit half: `stamp_tier(...).tier` equals `approval_gate`'s `diag["required_tier"]` across argv/raise/floor permutations; an invalid raise gives HIGH; a lock timeout raises. |
| B44 | S3b-2 | `test_require_overseer_approval.py` | *(AC15)* `read_trusted_pin`: 5xx, 5xx, success gives P with `_sleep` 2 then 4; 429 then success gives P; three 5xx give `None`, `transient (retries exhausted)`. |
| B45 | S3b-1 | `test_pr_review_wrapper.py` | *(AC20)* `--app worker`: an approve is still refused by G0 (exit 3, `approve_requires_overseer_identity`, unchanged), not by the stamp; a comment posts unstamped. |
| B46 | S3b-1 | `test_pr_review_resolution.py` | *(AC20, CR1-M3)* Overseer approve where `gate.record is None`: exit 1, `pin_stamp_unavailable`, no POST, no `AttributeError`. `osr.approval_gate` is monkeypatched to return `ok` with `record=None` and `diag["required_tier"]` `HIGH`. |
| B47 | S3b-1 | `test_pr_review_wrapper.py` | *(AC24)* `stamp-status --tier LOW` and `stamp-status --event approve`: exit 2 usage envelope. A valid call's envelope has `subcommand: "stamp-status"`. |
| B48 | S3b-2 | `test_require_overseer_approval.py`, `test_approval_merge.py` | *(AC25)* An older stamp-`ok` overseer APPROVED, plus a newer unstamped APPROVED verdict on H: CI exits 0, and R7 gives `pin_stamp_unstamped`. |
| B49 | S3b-2 | `test_approval_merge.py` | *(SEC-Sd)* Default `resolve_pin`: `get_branch` gives `object.sha` T; `get_contents` gets `ref=T`, never the branch name. `get_branch` `None`, or `object.sha` `"main"`: `None` stored, no `get_contents`, R7 on a P stamp `UNDETERMINABLE` `missing:codex_pin`. |
| B50 | S3b-2 | `test_approval_merge.py` | *(REL-S5, AC29, REL1-S3)* A `subprocess.run` stub answers every call with 429; the patched `time.sleep` advances the patched `time.monotonic`. (a) The default `resolve_pin` with `Retry-After: 3600`: exactly one sleep, of 60 (a second would pass the deadline), `RateLimitError`, `get_contents` not called, the snapshot stores `None`, R7 gives `UNDETERMINABLE` `missing:codex_pin`. (b) *(AC29)* A default caller (`github.get_ref`, no kwarg) with `Retry-After: 3600`: the sleep is 3600, uncapped as before. (c) With `max_retry_after=60`, `nan` and `-5` sleep the backoff value. (d) *(REL-N7)* `Retry-After: 0` and no Retry-After header sleep the backoff value, with and without `max_retry_after`. (e) *(REL1-S3)* `gh` hanging on every call (each attempt advances the clock by its `timeout`): `read_tip_pin` returns `None`, the clock advances at most 90 s in all, no `timeout` exceeds the time left. A 401 under a deadline: `None`, `_remint_token` not called. (f) With no `deadline`, every `timeout` is 30. |
| B51 | S3b-1 | `test_pr_review_wrapper.py` | *(R-A H2)* Overseer approve, record P, on H: an older APPROVED carrying `S(H,P)` plus a newer APPROVED carrying `S(H,P2)` (A→B→A): **posts**, `prior_stamp_status` `stale`. Newer APPROVED `S(H,P)` over an older `S(H,P2)`: skips. |

Added by the S3b fold (rulings 2631 B and C, S3-OPS-*). Files: **R** `test_pr_review_resolution.py`, **W** `test_pr_review_wrapper.py`, **C** `test_require_overseer_approval.py`, **A** `test_approval_merge.py`, **M** `test_overseer_merge_cli.py`.

| ID | Slice | File | Asserts |
|---|---|---|---|
| B52 | S3b-1 | R | *(SR-C-H1, S3-SR-M2)* Interim APPROVE, final agy-only record. (a) A HIGH raise on the same head, `--tier MEDIUM`: exit 1, `pin_stamp_unavailable: vendor_shortfall`, no POST, no `codex=none` anywhere. (b) No raise, `--tier HIGH`: the same. (c) `--tier MEDIUM`, no raise: posts `S(H, None)`. (d) A `not-required` record at `--tier MEDIUM`: `vendor_shortfall`. (e) An `agy+codex` record at HIGH: posts `S(H, P)`. Patching `second_review_logic.select_reviewers` changes the result: the rule is not restated. |
| B53 | S3b-1 | C | *(S3-SR-M1)* `codex=none/x` and `codex=none/high` are `malformed`; `codex=none` and `codex=nonesuch/high` parse. |
| B54 | S3b-1 | R | *(S3-SR-L1, SR-B-M2)* A model-stamped verdict on H and a new `codex=none` record: **posts**, `prior_stamp_status` `mismatch` (never `pin_unavailable`). A G3 skip and a G6 skip: `null`. |
| B55 | S3b-1 | R | *(SR-B-L1)* `stamp_tier` raising `KeyedLockTimeout`, `KeyedLockUnavailable`, `OSError`, and an unpinnable base: each exit 1, its reason token, no POST, no unhandled exception. *(REL1-S1)* `KeyedLockTimeout` in three successive runs on one head: `lock_timeout`, `lock_timeout`, `lock_stuck`; a fourth is `lock_timeout` again. An `overseer-interim-signoff` between them restarts the count; timeouts on another head, PR or repo are not counted. `audit_log.read_stream` raising: `lock_timeout`, exit 1, the event still written, the failure in `not_verified`. |
| B56 | S3b-1 | R | *(S3-OPS-N3)* A refusal writes exactly one `overseer-pin-stamp-unavailable` event with D8 item 7's keys, and `audit_record` names it. With the audit write failing: still exit 1, `audit_record` `null`, the failure in `not_verified`. |
| B57 | S3b-2 | M | *(SR-B-H1)* P-stamped verdict, snapshot pin P, all rules pass. The pre-PUT read gives (a) P2, (b) `None`: `MERGE_ABORTED_STATE_CHANGED`, `merge_pull` never called, no failure event. (c) P again: merges. (d) A `codex=none` verdict: merges with no second pin read. (e) `hos-halt` applied while the pin is being re-read: aborted, no PUT. (f) *(SR1-C3)* The patched `time.monotonic` advances 181 s during the comment re-read: `MERGE_ABORTED_STATE_CHANGED`, `merge_pull` never called, no failure event. At 180 s: merges. At 181 s with `codex=none`: merges. |
| B58 | S3b-2 | A | *(S3-OPS-M1)* `classify_stamp_stall`: stamp P, trusted P2, local P is `clone_lag`; stamp P2, trusted P2, local P is `None`; stamp P, trusted P, local `None` is `None`; trusted `None` is `trusted_pin_unavailable`; stamp P, trusted P2, local `None` is `local_pin_unavailable`; stamp P, trusted and local P2 is `stamp_stale`; no stamp is `stamp_unstamped`; `codex=none` with both pins `None`, stamp P with all three equal, and a non-authorizing verdict are `None`. *(SR1-A2)* A P stamp for H2 is `stamp_head_mismatch` with trusted `None`, with local `None`, and with trusted P2 and local P. |
| B59 | S3b-2 | A | *(S3-OPS-M1, REL1-M2, SEC1-N2)* `stall_streak`: none gives 1; a stall with `consecutive` 2 gives 3; after `-cleared`, or another head, 1; another action on the same head gives 1 with `escalated` false; an event for another `repo` is ignored; a `null` head on either side continues; the same `cycle_id` is not counted twice; `consecutive` `"2"`, `true` or -1 restarts at 1; `escalated` is carried and keeps the event's `consecutive`; `action=None` returns the open stall's `reason` and `consecutive`. `stall_action` for each reason, `held` true, false and `null`. |
| B60 | S3b-2 | M | *(S3-OPS-M1)* Three cycles with an unstamped sign-off and `needs-human`: three events (`consecutive` 1, 2, 3; `head12`; `held: true`), one comment, at the third, containing AF18's fixed held text, including "leave the label on". The same with `clone_lag`: the comment has the checkout step and then the held text. Not held: the held text is absent. *(AF19)* A fourth posts none. The fourth cycle writes no event. No label call in any cycle. A stamped verdict then writes one `-cleared`. (b) The comment posts and the `escalated` event write fails for three further cycles: exactly one comment in total. (c) `post_comment` raises after the comment landed: the next cycle posts none and writes `escalated: true`. (d) The POST is attempted once per cycle, and a 429 with `Retry-After: 3600` causes no sleep. (e) *(REL1-M2, OPS1-F1)* Three `clone_lag` cycles, then three `stamp_stale` cycles on the same head with `needs-human`: two comments, the second naming the label removal; a seventh cycle writes and posts nothing. (f) The marker line by another login, or by the overseer login with type `User`, does not suppress the post. (g) `_body_has_marker` and `parse_pin_stamp` find nothing in the comment. (h) A default `post_comment` call reaches `_run_gh` with `retries` 3. (i) *(SR1-A1)* An open streak, then a stamped verdict and a human approval: `MERGED`, exit 0, one `-cleared`, written after `merge_pull`; no comment by the recorder. The same with a pre-PUT abort: one `-cleared`. With no open streak: none. With the `-cleared` write or `stall_streak` raising: still `MERGED`, exit 0, the failure in `not_verified`. (j) *(SR1-A3)* `trusted_pin_unavailable`, held, third cycle: the comment has its first step and no held text. |
| B61 | S3b-2 | M | *(S3-OPS-M1)* `get_pull` raising in three cycles: events `read:pull`, `head_sha` `null`, `held` `null`, `consecutive` 1-3. *(CR1-S3)* `list_pull_reviews` raising: `read:reviews` with the PR's head and `held`; with `hos-halt` on it, no event. Comments unreadable, or a partial listing (`ListTruncatedError`), at the third cycle: no post, `escalated: false`. A closed PR and an `hos-halt` PR: no event. `read:files`: no event. A `DEFER` outcome: no event. A failed comment leaves `escalated: false`, and the next cycle looks for the line, then retries. |
| B62 | S3b-2 | M | *(S3-OPS-M1)* The audit write failing, or the recorder raising: `outcome` and exit code as without it, one JSON line, the failure in `not_verified`. |
| B63 | S3b-2 | C | *(S3-OPS-S1)* A stale approval and a stale interim sign-off: the line contains `stamp codex=gpt-6.2-sol/high, trusted pin gpt-7/high` and no other body text. *(SR1-A6)* An older stale approval under a newer unstamped one: exit 1 with the same detail, from the older body. |
| B64 | S3b-2 | W | *(S3-OPS-S1, S3-OPS-N2)* `stamp-status` with stamp and local pin P and tip P2: `ok`, the three pins, `pin_lag: true`. Tip read failing, `approval_merge` failing to import, or `default_branch` absent or `7` *(SR1-A4)*: `trusted_pin` and `pin_lag` `null`, status and exit unchanged. No POST and no audit file in any case. |
| B66 | S3b-2 | C | *(S3-OPS-N1)* Exit 2 prints one stdout line that starts `::error::` and contains `permanent` (404) or `transient (retries exhausted)` (three 5xx), on both the approval and the interim path. |
| B67 | S3b-1 | W | *(AF23)* `.claude/agents/overseer.md` and `bootstrap/overseer-cron-prompt.md` each contain the literal `stamp-status` command and `STAMP-SKIP:` inside their reuse section. |
| B68 | S3b-1 | R | *(SR2-T1)* Published while `stamp_tier` waits: `osr.head_lock` is wrapped so that the write lands before the real lock is taken. Interim APPROVE at `--tier MEDIUM` over a final agy record. (a) A newer hold (`agy+codex`, tier HIGH): exit 1, `hold_record`, no POST. (b) A newer final `agy+codex` record: posts `S(H, P)`, and the check marker names that same record (`tier=HIGH vendors=agy+codex`). (c) `osr.marker_record` patched to raise: an interim APPROVE still posts, so it is never called there. |
| B69 | S3b-1 | R | *(SR2-T1)* The read under the lock fails, interim APPROVE at `--tier LOW`. The head's record file is bad JSON, is mode 0644, or fails `load_record`; or the records directory is mode 0755: each exit 1, `invalid_record`, no POST, no `codex=none`, audit `tier` set and `vendors_run` `null`. The same with a valid final record of a lower vendor set (`none`) beside a bad `agy` file; a higher one raises the tier, and then SR2-T1a decides *(SR4-T1)*. A bad file for another head, or no records directory: posts `S(H, None)`. *(SR2-T1a)* At `--tier HIGH`, a valid final `agy+codex` record beside a bad `agy` or `none` file: posts `S(H, P)`. At `--tier MEDIUM`, a valid final `agy` record beside a bad `agy+codex` file: `invalid_record`, no POST. |
| B70 | S3b-1 | R | *(SR2-T1)* Final `agy+codex` record, conf changed while `stamp_tier` waits: `no_record`, no POST. The pin resolver and `pinned_base` are never called while the lock is held. |
| B71 | S3b-1 | R | *(SR2-T1)* Unchanged paths. An interim `OTHER` with a bad record file posts with check marker `verdict=none` and never calls `stamp_tier`. An `approve` builds the stamp and the check marker from `gate.record` and calls neither `stamp_tier` nor `marker_record`. |
| B72 | S3b-1 | R | *(SR3-T1)* Interim APPROVE. (a) A valid final `request_changes` record from every needed vendor, at MEDIUM (agy) and at HIGH (agy+codex): exit 1, `pin_stamp_unavailable: not_approved`, no POST, one audit event with that reason and the record's `vendors_run`. (b) B68's wrapper: an agy `approve` record, and a newer `agy+codex` `request_changes` record published while `stamp_tier` waits: `not_approved`, no POST. (c) An interim `OTHER` over the record in (a) still posts, with check marker `verdict=request_changes`. (d) No record at LOW, and a `not-required` record at LOW: still post `S(H, None)`. |
| B73 | S3b-1 | R | *(SR3-T1)* One test, not two. `osr.record_approves` patched to return False refuses both an `approve` (G1c, exit 3, `second_review_not_approved`) and an interim APPROVE (`not_approved`) over a good record. Unit: False for a hold, `request_changes`, `unresolved_findings` 1, `binary_files` 1, `vendors_run` short of `needed`, `approve` at `none`, and `not-required` at `agy`; True for a good record at each vendor set. |
| B74 | S3b-1 | W | *(SR3-T1)* Inside their reuse section, `overseer.md` and `overseer-cron-prompt.md` each name `head_sha` and `review_id` next to the `stamp-status` command. `overseer.md` step 4a names `not_approved` and `not_approved_stuck` *(SR4-T1)*. |
| B75 | S3b-1 | R | *(SR4-T1)* B72 (a)'s refusal in four successive runs on one head: `not_approved`, `not_approved`, `not_approved_stuck`, `not_approved`; each exit 1, no POST, one audit event with that reason and the record's `vendors_run`. Mixed: timeout, `not_approved`, timeout gives `lock_stuck` third; `not_approved`, timeout, `not_approved` gives `not_approved_stuck` third. A `vendor_shortfall` refusal or a posted interim sign-off between them restarts the count. `audit_log.read_stream` raising: `not_approved`, the failure in `not_verified`. |

**Pending, S3c only:** S3-OPS-S3, S3-OPS-S4, S3-OPS-S5, S3-SR-M3 to S3-SR-M6, OPS-O3, ARCH-O2.


## 6. Slice S3c — re-evaluate on rollover

### 6.1 Files (7, of which 3 are tests)

| # | File | Change |
|---|---|---|
| 1 | `.github/workflows/rerun-overseer-gate-on-pin-change.yml` | A. D12. |
| 2 | `scripts/framework/rerun_gate_checks.py` | M. `--open-prs` mode and `--straggler-report` (D12, AC1, AC12, AC13, AC28, SEC-Sb, REL-N4). |
| 3 | `scripts/framework/framework_consumer_files.txt` | M. Ships the workflow. |
| 4 | `tests/framework/test_rerun_gate_checks.py` | M. C1-C12, C17-C29 (C25's fixture inline in the test). |
| 5 | `tests/framework/test_gate_checkout_pinned_base.py` | M. The `actions: write` containment set becomes exactly `{rerun-gate-checks.yml, rerun-overseer-gate-on-pin-change.yml}`, plus C13-C15. |
| 6 | `tests/framework/test_branch_protection_contexts.py` | M. C16. |
| 7 | `prompts/scripts/framework/rerun_gate_checks.v2631s3c.md` | A. Prompt artifact. |

### D12. Workflow and dispatcher mode

**Workflow** (binding shape):

```
name: Rerun overseer gate on Codex pin change
on:
  push:
    branches: [main]
    paths:
      - scripts/framework/codex-pin.conf
      - scripts/framework/require_overseer_approval.py
      - .github/workflows/rerun-overseer-gate-on-pin-change.yml   # AC13: S3c's own merge runs the first sweep
  workflow_dispatch:
concurrency: { group: rerun-overseer-gate-on-pin-change, cancel-in-progress: false }
permissions: { contents: read, actions: write, pull-requests: read, checks: read }   # OSR-B1
jobs:
  rerun-overseer-gate-on-pin-change:
    name: rerun-overseer-gate-on-pin-change
    if: github.ref == format('refs/heads/{0}', github.event.repository.default_branch)
    runs-on: ubuntu-latest
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4
        with: { ref: "${{ github.sha }}", persist-credentials: false }
      - name: sweep
        timeout-minutes: 35                                   # AC12(d)
        env: { GH_TOKEN: "${{ github.token }}", GITHUB_REPOSITORY: "${{ github.repository }}" }
        run: |
          set -euo pipefail
          python3 scripts/framework/rerun_gate_checks.py --open-prs --gate require-overseer-approval
      - name: straggler report
        if: always()                                          # AC12(d)
        timeout-minutes: 15                                   # AC12(d)
        env: { GH_TOKEN: "${{ github.token }}", GITHUB_REPOSITORY: "${{ github.repository }}" }
        run: |
          set -euo pipefail
          python3 scripts/framework/rerun_gate_checks.py --straggler-report --gate require-overseer-approval
```

**Straggler report.** *(AC1, AC13; SEC-Sb, REL-N4)* For each listed PR, establish the base its latest gate run checked out (below), then read the blob SHA of `scripts/framework/require_overseer_approval.py` at that base and at `GITHUB_SHA` (`repos/{repo}/contents/<path>?ref=<sha>`, the reply's `sha`). Two counts: **stale** (both reads succeed, SHAs differ: "verified stale") and **unverified** (a read fails, the base cannot be established, or the breaker stopped before the PR: "not verified current"). Exit **1** when either is non-zero; the summary prints both.

- **Warnings.** Stale: `::warning::PR #<N>'s overseer gate ran the gate script from base <base12>, which differs from main's; push or close and reopen it to evaluate it under the current gate`. Unverified: `::warning::PR #<N>'s overseer gate script could not be verified current (<reason>); push or close and reopen it to be sure`, `<reason>` one of `run_unresolved`, `base_unverifiable`, `blob_read_failed`.
- **The base.** *(SEC-Sb)* Find the workflow run behind the PR head's newest `gate` check run (`list_gate_check_runs`, `check_suite.id`, `actions/runs?check_suite_id=`, `resolve_workflow_run_id`'s path guard). The base is the `base.sha` of that run's `pull_requests[]` entry whose `number` is the PR. The run's top-level `head_sha` is **not** used: what it names for a `pull_request_target` run is not established, and a PR-head value would read a PR-author-controlled copy. `base_unverifiable` when zero or several entries match, `base.sha` is not 40-hex, or it equals the PR's listed `head.sha`. No blob is ever read at the PR head.
  - **Evidence first.** *(AC30; closes SEC-Se)*
    > Before coding, the coder captures one real `pull_request_target` gate run (`actions/runs/<id>`) for an open same-repo PR **whose base branch has advanced since that run**, redacted to the fields used, as C25's fixture. The precondition holds only if that run's `pull_requests[]` entry for the PR has a 40-hex `base.sha` that equals the base commit the run checked out. That commit is the `ref:` that the run's "Checkout (TRUSTED base …)" step logged (`actions/jobs/<id>/logs`, read once by hand), and it is **not** the base branch's current tip.
    >
    > If the field is absent, or equals the current tip rather than the checked-out commit, stop. Escalate to technical-design and the architect, with the captured object. The straggler report then has no designed base source. Do not substitute the run's top-level `head_sha`.
- **Breaker.** *(REL-N4)* AC12(b) reused: same retryable classification, capped sleep and `BREAKER_LIMIT`. A trip prints `::error::`, stops, and counts every unchecked PR unverified (in the summary, not warned singly). The 15-min step timeout is its deadline.
- **CLI.** `--straggler-report` requires `--gate`, is exclusive with `--open-prs` and the review-mode flags, and never POSTs. `GITHUB_SHA` must be 40-hex and pass item 5's check *(AC28)*. Exit 0 only for a complete, untruncated listing with both counts zero; 1 (any stale or unverified, `list_open_prs` returned `truncated=True` (a failed or truncated listing, item 3), or the breaker tripped); 2 (usage, or AC28). A truncated listing prints `::error::` and the summary says so. Same rule as `--open-prs` item 5(c). *(R-A H1)*
- **No required check (AC13).** One blocking the conf PR is rejected as disproportionate: the window is one-time and the conf PR is CODEOWNER-gated. §7 step 0 is the rule; a red straggler step on main is its signal.

Each choice, with its reason:

- **A separate file** (Q4): the dispatcher reads `github.event.pull_request.*` and has a fork guard, which push/dispatch events lack. The `actions: write` containment test widens by one file. **Permissions** are the dispatcher's plus `checks: read` *(OSR-B1)*: the sweep and the straggler base both call `list_gate_check_runs`.
- **Checkout `github.sha`, `persist-credentials: false`** (#972 pattern). The `if:` guard is not a control against a branch writer, whose own workflow copy carries its own `if:`; that capability exists for any writer (AC19). Item 5's ancestry check *(AC28, replacing AC19's tip equality)* makes the checked-out script a merged main revision.
  - An unrelated push to main between trigger and start does not stop the sweep (AC28).
  - *(REL-N5)* If a step still fails (exit 1, or 2 on a failed compare), the red job on main is the signal; no later run is assumed to cover it. The operator re-runs by `workflow_dispatch` (§7).
- **`workflow_dispatch`, no inputs.** The operator's "re-evaluate all" button. No caller value reaches the script.
- **`cancel-in-progress: false`** (#795/#1299). At most one pending run per group; each run re-reads every open PR.
- **Not a required check.** Its name is distinct from every gate context (C16).

**`rerun_gate_checks.py` changes.**

```
OPEN_PR_PAGE_LIMIT = 2                     # AC12(d): 200 PRs; more is truncation (exit 1)
SWEEP_DEADLINE_SECONDS = 1800              # AC12(a)
BREAKER_LIMIT = 3                          # AC12(b)
RATE_LIMIT_SLEEP_CAP_SECONDS = 60          # AC12(b); same value as approval_merge.PIN_READ_MAX_RETRY_AFTER_SECONDS (REL-N6)
def base_is_protected(ref: str) -> bool    # AC26: ref == "main", or startswith "release/v" with no further "/"
def _gh_api_full(path: str, *, method: str = "GET") -> tuple[int, Any, dict[str, str]]   # status, payload, lower-cased headers
def list_open_prs(repo: str) -> tuple[list[tuple[int, str]], bool]   # ((number, head_sha), truncated)
def default_branch_contains(repo: str, sha: str) -> bool             # AC28: compare identical/ahead
def process_open_prs(repo: str, gates: frozenset[str], *, dry_run: bool = False,
                     deadline: float | None = None) -> SweepResult    # prs, attempted, succeeded, unprocessed, tripped, truncated
def process_pull_request(repo, pr, head_sha, *, dry_run=False, gates: frozenset[str] = GATE_NAMES)
def straggler_report(repo: str, gate: str, current_sha: str) -> StragglerResult   # stale, unverified, tripped (REL-N4), truncated (R-A H1)
```

1. **`process_pull_request`** gains `gates`, filtering `list_gate_check_runs` (`name in gates`) and `fallback_gate_runs_for_pr` (`path in {GATE_WORKFLOWS[g] for g in gates}`). The default is today's behaviour.
2. **`_gh_api`** becomes a wrapper that drops `_gh_api_full`'s headers; review-mode callers are unchanged.
3. **`list_open_prs`** pages `repos/{repo}/pulls?state=open&per_page=100&page=N`, stopping on a short page or at `OPEN_PR_PAGE_LIMIT` (`truncated=True`). It keeps a PR only when `base_is_protected(base.ref)`, `head.repo.full_name == repo` (fork rule), `number` is an `int` and `head.sha` is 40-hex. A non-200 page stops with `::error::` and `truncated=True`.
4. **`process_open_prs`** *(AC12)* calls `process_pull_request(..., gates=gates)` per PR (moved-head abort reused) and writes one summary table `| PR | head | reruns attempted | succeeded |`.
   - **(a) Deadline.** Monotonic, 30 min; on expiry stop and print the unprocessed PR numbers.
   - **(b) Circuit breaker.** Stop after 3 consecutive 403, 429 or status-0 results. A 429, or a 403 whose body names a rate limit, is retryable: sleep for `Retry-After`, or until `x-ratelimit-reset`, capped at 60 s. *(SEC-NIT-N2)* The reset wait (`reset − now`) is clamped to 0..60; a non-integer reset or a non-finite or negative Retry-After counts as absent. Other 403s are not retried. `_gh_api_full` therefore returns the response headers it needs. *(CR-N8)* The review-event dispatcher's retries are otherwise unchanged.
5. **`main()`.**
   - **Flags.** New: `--open-prs`, `--straggler-report`, `--gate` (choices `GATE_NAMES`, required by both). `--pr`, `--head-sha`, `--event-action` stop being argparse-required; `main()` requires all three without a new mode and refuses any of them with one (exit 2).
   - **(c) Exit status.** `--open-prs` exits 1 when attempted ≠ succeeded, the listing failed or was truncated, the deadline hit or the breaker tripped. Review mode keeps exit 0. *(AC12)*
   - **(AC28, replaces the AC19 tip check)** `--open-prs` and `--straggler-report` exit 2 unless `GITHUB_SHA` is the default-branch tip or an ancestor of it. The check is `GET /repos/{repo}/compare/{GITHUB_SHA}...{default_branch}` with `status` `identical` or `ahead`, read through `_gh_api` with AC12's retry rules. Any other status (`behind`, `diverged`) or a failed read exits 2 before any POST. This keeps the branch-writer guard, since a branch-only commit is never an ancestor of the tip, and an unrelated push to main no longer cancels a sweep. The checked-out script is then a merged main revision, and the pin is read live (D7) regardless.
     - **Implementation.** `default_branch_contains` reads `repos/{repo}` for `default_branch`, then the compare. A 429 or rate-limit 403 is retried with AC12(b)'s capped sleep, at most 3 attempts. *(CR-N13)* AC28's "through `_gh_api`" means this layer: the call is `_gh_api_full`, which `_gh_api` wraps (item 2), because the retry needs `Retry-After` (architect iteration 5, ruling 1). Any other non-200, a missing `status` or a non-40-hex `GITHUB_SHA` is a failed read.
6. **The S3-5 property.** For an event raised after S3b-2, the rerun's old-`base.sha` copy of `require_overseer_approval.py` reads the pin live from the tip (D7), so a rerun after a conf push uses the new pin. The `require_overseer_approval.py` path trigger stays: it is the event on which the straggler report names PRs still running a pre-change script (Q1, AC1).

### 6.2 S3c telemetry

- **Output.** Step summary (with stale/unverified counts); `::warning::` per failed rerun (existing) and per straggler; `::error::` on truncation, a failed listing, the deadline or the breaker.
- **Status.** Sweep red on any partial result (AC12(c)); straggler step red on any stale or unverified PR, a truncated or failed listing, or a breaker trip (AC13, REL-N4, R-A H1); either exits 2 on a failed AC28 check. A red job on main is the signal (REL-N5). After an outage, `workflow_dispatch` (§7).
- **Audit.** None (CI cannot write the audit log).

### 6.3 S3c test catalogue (`_gh_api_full` monkeypatched; `_sleep` and the monotonic clock patched)

| ID | Asserts |
|---|---|
| C1 | `base_is_protected`: `main`, `release/v1.2` and `release/v` are True. `mainline`, `feature/x`, `release-v1`, `release/x` and `release/v1/x` are False. *(AC26)* |
| C2 | *(AC26)* The workflow `branches` list is exactly `main`, `release/v*`. On a sample set (`main`, `release/v2`, `release/v2/hotfix`, `release/x`, `mains`), `base_is_protected` agrees with GitHub's glob semantics, where `*` does not cross `/`. |
| C3 | `list_open_prs`: 100 + 50 give 150 PRs, not truncated. Two full pages (200) hit `OPEN_PR_PAGE_LIMIT` = 2: `truncated=True`, page 3 never requested. |
| C4 | A non-200 on page 2 returns page 1's PRs with `truncated=True`. |
| C5 | `list_open_prs` drops: a fork head repo; base `feature/x`; a `head.sha` that is not 40-hex; a non-int number. |
| C6 | `process_pull_request(..., gates={"require-overseer-approval"})` reruns only that gate's run when all three are present. |
| C7 | The same filter applies in the PR-scoped fallback path. |
| C8 | Default `gates` reruns all three (regression). |
| C9 | `process_open_prs`: a PR whose head moved between listing and POST is not rerun. |
| C10 | Usage. `--open-prs` without `--gate` gives 2. `--open-prs --pr 5` gives 2. `--open-prs --straggler-report` gives 2. No mode and no `--pr` gives 2. |
| C11 | `--open-prs --gate require-overseer-approval --dry-run`, with the AC28 compare stubbed `identical`, makes zero POSTs. |
| C12 | Review mode unchanged (exit 0 on a failed rerun). |
| C13 | New workflow: triggers are exactly `push` (branches `main`, the three paths) and `workflow_dispatch`, with no `pull_request*` trigger. |
| C14 | New workflow: checkout `ref` `${{ github.sha }}`, `persist-credentials` YAML `false`; straggler step `if: always()`; step timeouts 35 and 15; no `continue-on-error`. |
| C15 | New workflow: `concurrency.cancel-in-progress` is `false`, and the permissions mapping is exactly `{contents: read, actions: write, pull-requests: read, checks: read}` (four keys, those values). *(OSR-B1)* |
| C16 | `rerun-overseer-gate-on-pin-change` is not a required context, and it is not in `setup_branch_protection.sh`'s list. |
| C17 | *(AC13, SEC-Sb)* Stale: the blob SHAs differ at the run's `pull_requests[]` base and at `GITHUB_SHA`. Exactly one stale `::warning::` naming `PR #<N>` and the base's first 12 characters, zero POSTs, summary stale 1 / unverified 0, exit 1. |
| C18 | *(AC13)* Equal blob SHAs for every PR: no warning, exit 0. |
| C19 | *(AC13, REL-N4)* A non-200 blob read at either ref, a reply without `sha`, and an unresolvable workflow run each give one unverified warning with its `<reason>`. Stale stays 0. The exit is 1. |
| C20 | *(AC12)* Deadline after PR 2 of 4: PRs 3-4 printed unprocessed, not POSTed, exit 1. |
| C21 | *(AC12)* Three consecutive non-rate-limit 403 or status-0 results trip the breaker (`::error::`, exit 1); a success resets the count. |
| C22 | *(AC12)* A 429 with `Retry-After: 5`, then success: `_sleep(5)` is called and the rerun succeeds. `Retry-After: 600` sleeps 60 (the cap). A rate-limit 403 with `x-ratelimit-reset` uses the reset, capped at 60. *(SEC-NIT-N2)* A reset in the past sleeps 0; one an hour ahead sleeps 60. |
| C23 | *(AC12)* A partial sweep or truncated listing: exit 1 (`--open-prs`); review mode 0. |
| C24 | *(AC28)* Three cases: a branch-only SHA (`diverged`) exits 2 with zero POSTs; an ancestor SHA (`ahead`) proceeds; a failed compare exits 2. |
| C25 | *(SEC-Sb)* The captured run fixture, with run `head_sha` = PR head H and `pull_requests[]` base B. Blob reads happen at B and `GITHUB_SHA` only, never at H. Blob at B equal to current while the blob at H differs: no warning, exit 0. |
| C26 | *(SEC-Sb)* `base_unverifiable`, one unverified warning each, no blob read at the PR head, exit 1: `pull_requests` empty; no entry for the number; two entries; `base.sha` not 40-hex; `base.sha` equal to the PR's `head.sha`. |
| C27 | *(REL-N4)* Straggler step: three consecutive non-rate-limit 403s trip the breaker: `::error::`, the remaining PRs counted unverified in the summary, exit 1. A 429 with `Retry-After: 600` sleeps 60. |
| C28 | *(AC28)* `--straggler-report` with a `diverged` `GITHUB_SHA` exits 2 before any PR or blob read. `behind` also exits 2 in both modes. |
| C29 | *(R-A H1)* `--straggler-report`, every blob read equal: two full pages (`truncated=True`) exit 1 with `::error::`; a non-200 on page 1 (empty list, `truncated=True`) exits 1, not 0. |

**S3c checklist.** Every item must hold before the S3c PR opens.
- D12 is implemented, including:
  - the blob-based straggler step *(AC1, AC13)*;
  - the deadline, breaker, exit status and limits *(AC12)*;
  - the ancestry check *(AC28, replacing AC19)*;
  - the straggler base source and breaker *(SEC-Sb, REL-N4)*;
  - the exact base semantics *(AC26)*.
- Tests C1-C29 pass. C25's fixture is a captured real run object (SEC-Sb).
- The PR body restates §7 step 0 for the operator *(AC1)*.

## 7. Migration and rollover (ADR S3-4), as built

| Moment | Required check | R7 | Overseer |
|---|---|---|---|
| S3a deploy | Unchanged. The pin value is identical. | Unchanged | Same pin from the conf. Records stay valid, no re-review. |
| S3b-1 deploy | Unchanged | Unchanged | PRs that are not held are re-posted stamped on the next cycle, with no vendor run. |
| S3b-2 deploy | A PR whose **next** gate evaluation runs the S3b-2 script: unstamped approvals fail (1). Older-event PRs keep the old predicate on reruns (R5; step 0 clears them). | `NOT_ELIGIBLE pin_stamp_unstamped`, continues. | Not held: the next cycle's G3/G6 re-post stamped (no vendor run); `stamp-status` ends the reuse path (D11). Carrying `needs-human`: see "Held PRs". |
| Pin rollover (after S3c) | S3c reruns every open PR's overseer gate. Codex stamps go `stale` (1); `codex=none` stays green. | `pin_stamp_stale` (AC10) | Synced clone, PR not held: records miss (S2), one fresh agy+codex review, re-post with the new stamp. Held: see "Held PRs". Lagging clone: R4 (a stall, recorded by D13). |

**Held PRs** *(found in the S3b fold)*. The second-review phase skips a PR carrying `needs-human` (`overseer_second_review._run`, ADR-2357 AD-1), and `overseer.md` step 4a then ends its handling. `HUMAN_REQUIRED` PRs, which include every protected-surface PR, carry that label while they wait (only the CRITICAL-tier path applies none). So the overseer does **not** re-post on them, at S3b-2's deploy or after a rollover: they stay red and R7 refuses.

A held PR qualifies only when all of these are true:

- Its latest overseer verdict on the head is authorizing, and its stamp fails: `stamp-status` says `unstamped`, `stale`, `malformed`, `duplicate` or `head_mismatch`, not `not_authorizing` or `no_verdict`.
- The newest `labeled` event for `needs-human` has the overseer App as actor.
- No failed merge is recorded for this head, by R12's own evidence: the audit log, or a marker comment by the overseer App. Anyone else's comment does not count. *(SR1-C1, SR1-C2)*
- It is waiting only for a human approval. No person has asked to hold it, and no second-review hold, bounce-cap or other escalation is open. The operator reads this from the PR, because the overseer App also applies the label for its own holds.

For each qualifying PR the operator removes `needs-human` once, before S3b-2 merges and after each rollover's checkout sync. The label stays on every other held PR, including any with `hos-halt`. Removing it there releases a real hold, and after a failed merge a designated human's removal also permits a new attempt (R12 of the merge rules). *(SEC1-M1, AF21)*

**How** *(OPS1-F4, CR1-S5)*. Find them with the PR filter `is:pr is:open label:needs-human`. For each, in the overseer's checkout, run in turn:

```
bash bootstrap/pr_review.sh stamp-status --app overseer --pr <n>
gh api --paginate "repos/{owner}/{repo}/issues/<n>/events?per_page=100" --jq '.[] | select(.event == "labeled" and .label.name == "needs-human") | .created_at + " " + .actor.login'
python3 -c 'import sys
from scripts.automation.lib import approval_merge as am, github, merge_config as mc
n = int(sys.argv[1]); slug = mc.resolve_repo_slug(".").split("/")
head = github.get_pull(*slug, n)["head"]["sha"]
snap = am.ApprovalMergeSnapshot(n, {}, None, issue_events=(), audit_events=am.read_audit_events(".", n),
    issue_comments=tuple(github.list_issue_comments(*slug, n, max_pages=40)))
found = am._failure_evidence_decision(snap, mc.resolve_config("."), frozenset(), head)
print(head, found.reason if found else "no failed merge")' <n>
```

The first gives the status and `head_sha`. The last line of the second must name the overseer App (`BOT_OVERSEER_USERNAME` in `machine-accounts.env`). The third is read-only and runs R12's own function, with every label removal ignored. It must exit 0 and print the first command's `head_sha` followed by `no failed merge`; anything else, an error included, means the PR does not qualify. It needs the overseer's checkout, where the audit records of its merges are. Existing tests `test_r12_failure_evidence_in_audit` and `test_r12_failure_marker_comment` pin that evidence, including that another user's copy of the marker is ignored. *(SR1-C1, SR1-C2)* Then read the PR's conversation for the fourth test. On `pin_unavailable`, or `pin_lag: true` (reported from S3b-2 on), repair or sync the overseer's checkout first and run it again. Done when each qualifying PR reports `ok` or has merged.

If no human has approved the head, the overseer then reviews the PR in full, which may change its verdict, posts a stamped one and re-applies the label if a human is still needed. If a human has already approved the head: before S3b-2 is live, step 1a can merge the PR in the next cycle with no re-review; once S3b-2 is live, R7 refuses until a stamped verdict is posted, and the PR can then merge on the existing approval. D13 comments on the PR at the third stalled cycle. ADR S3-4 is corrected (S3b fold amendment, 2026-12-22).

**Rolling the pin** (in the conf header and the S3b-2 PR body):

0. **Before merging the first `codex-pin.conf` change after S3b-2,** run the workflow by `workflow_dispatch`. Close and reopen every PR it names. Do not merge the conf change while any named PR remains open. *(AC1)*
1. Open a PR changing `codex-pin.conf` (CODEOWNER-gated). 2. Merge it; S3c fires. 3. Sync the overseer's trusted checkout; the next cycle re-reviews and re-stamps. Then remove `needs-human` from the held PRs that qualify (Held PRs, above).

**Reconstructing a rollover** *(S3-OPS-S2)*. When: `git log -- scripts/framework/codex-pin.conf` on main. Which PRs: the stamp on each overseer review, and the `overseer-interim-signoff` events whose `prior_stamp_status` is `stale`, with their new `pin_stamp`. PRs not yet re-evaluated appear in `overseer-stamp-stall`.

After a GitHub outage, run the sweep by `workflow_dispatch` *(AC15)*. The worker's `HOS_CODEX_*` remain for non-authority runs.

## 8. Questions for the architect (all ruled; AC27 collapsed)

Q1 (reruns run the old gate script): (B)+(C), in D12's straggler report and §7 step 0 (AC1, AC13). Q2 (interim stamp source): D9 and `stamp_tier` (AC2, AC11). Q3 (consumers): HOS-owned, S3-8 item 3 (AC3, AC9). Q4 (new workflow file): accepted. Q5 (`stamp-status`): accepted, ADR S3-3 row (AC6). Q6: `head_lock` part revised by AC14 (D5 item 1); protection part superseded by S3-8 item 4 (AC8, AC9).

## 9. Residuals (accepted, fail closed unless stated)

- **R1 (D2b, carried; narrowed by OSR-B2).** A conf change between the pin prime and the runner's `source` now gives no record (D5 item 3, a stall), never a mislabelled one, so A→B→A (R6) cannot revalidate a B run. Remaining: the pin is the runner's `requested_*` claim; a lying runner is R7's class.
- **R2 (`codex=none` after a tier raise on the same head).** A MEDIUM `codex=none` approval stays valid in CI after a same-head raise to HIGH; CI does not know the tier. D8's strict G3 adds a codex-stamped approval, but the earlier one still counts ("any APPROVED"). The writer half is closed: after a raise, no new `codex=none` APPROVE can be posted from an agy-only record *(SR-C-H1, D8 rule (c))*. What stays open is the verdict posted **before** the raise. A raise written after `stamp_tier` reads and before the POST is the same case, *(SEC1-N1)* and so is a hold or a newer record published after `stamp_tier` releases the head lock (for `approve`, after G1c does). The lock is not held across the POST *(SR2-T1)*. That includes a blocking record at the **same** tier, not only a raise; it belongs in #2720's scope too *(SR4-T1)*. Pre-S3 and pin-independent; ruled a follow-up. Filed as **#2720**, "Overseer retracts its approval when a same-head tier raise outgrows the approval's stamp" (also listing `bin/hos-cron`'s APPROVED count, AC17) and linked in the S3b-1 PR body. *(AC7; on the S3b-1 checklist, §5.1)*
- **R3 (forks).** S3c skips fork-headed PRs (the dispatcher's rule); their greens can go stale after a rollover. This repo uses branch PRs.
- **R4 (overseer clone lag).** G1c, the writer and `stamp-status` read the local checkout. A lagging tree can only produce a stamp CI and R7 refuse: a stall, recorded and escalated by D13 as `clone_lag`. *(AC10, S3-OPS-M1)*
- **R5 (bounded by AC1).** A PR whose last gate event predates S3b-2 keeps the old predicate until a fresh event; harmless until the first rollover, and §7 step 0 removes it first.
- **R6 (pin A→B→A).** A pin rolled A→B→A revalidates A-stamped approvals on the same head. This is intended. *(AC26)*
- **R7 (S3-8 item 4 (B) only; moot, item 4 ruled (A)).** Under (B) the AD-9 residual applies: a merged change to the unprotected chain can forge a stamp, as it can forge G1c's verdict today. The control is the overseer's review plus that PR's HIGH second review. *(AC9)*
- **R8 (`stamp_tier` trusts `--tier`; AD-9 note).** *(SEC-NIT-N1)* With no raise file and no record floors for the head, `stamp_tier` returns the overseer's own `--tier`. At LOW with no record file for the head, or only valid ones on another base, that gives a `codex=none` interim APPROVE stamp (the `reason=not-installed` path). This is AD-9's existing trust in the overseer's argv, not a new one, and a designated human's approval is still required on that path. Recorded here; the ADR is not edited.
- **R9 (AC28 compare by name).** The compare names `{default_branch}` as AC28 specifies. A same-named tag could at most let a writer's own commit pass, a capability every writer already has (D12 checkout bullet). *(CR-N12)* Code-review and security both suggested comparing against the resolved tip sha; the architect accepted the name as this residual (iteration 5, ruling 2). Coder-optional tightening with the same semantics: `{GITHUB_SHA}...{tip_sha}`, `tip_sha` from `get_branch`'s `object.sha` (40-hex).
- **R10 (runner source chain trusts `PATH`/`CDPATH`).** *(CR-N11, SEC-NIT-N3)* Beyond D2 items 1 and 7, `vendor_invoke.sh:188` → `run_with_retry.sh` and `run_with_retry.sh:52` → `audit_log.sh` still use `dirname` and `cd`, so the caller's `PATH`/`CDPATH` can choose code that runs before the conf loader. Such a caller can already shim `codex`. The resolver's environment is scrubbed (D3); the runner's is not. *(OSR-B3)* D3 is now closed against `PATH`; R10 for the runner is unchanged. *(ARCH-O3, SEC-N1, done in S3a)* The phase's own `bash` launches (authority runner, review_worktree, `--cleanup`) use `_PIN_BASH` and the inherited env minus `BASH_ENV`, `ENV`, `SHELLOPTS`, `BASHOPTS`, `CDPATH` and every `BASH_FUNC_*` exported-function variable (CWE-94). Remaining: the runner's vendor executables and its source chain (`vendor_invoke.sh` → `run_with_retry.sh` → `audit_log.sh`) still resolve through the inherited `PATH` (Codex HIGH CWE-426, step 2631-S3a second review, `filed:#2631`); closed by AR26's call-site provenance follow-up. S3a-0 protects the chain files (§3.1 row 13, SR-B-H2), narrowing R10.
- **R11 (FHS host).** *(REL-R2)* D3 assumes `/bin/bash` and GNU `sed -z`. Elsewhere `Popen` of the fixed `_PIN_BASH` (`/bin/bash`) raises `OSError`; that path emits the fixed stderr line `pin resolver: interpreter unavailable` *(OPS-O2)* and returns `None`. A42 asserts it.

- **R12 (CWE-367, rollover window; accepted, narrowed by SR-B-H1).** GitHub's merge PUT pins only the head sha, so it cannot be conditioned on the conf. A rollover landing between D10 item 6's re-read and the PUT is not seen. That window is at most 180 s *(SR1-C3)*. One exception: a PUT that GitHub answers with 401 is re-sent once after a token re-mint, which adds at most 120 s (one 30 s call, one 90 s re-mint). The result equals merging just before the rollover, and it needs a human approval of that head either way. The overseer's AUTO_MERGE path has the same window after G1c. §7 step 0 closes the older-event half procedurally.
- **R13 (stall recorder scope).** D13 runs only for PRs `bin/hos-cron` lists as actionable, so a conflicting or draft PR is not counted. An overseer that never runs, or a merge command that dies before its handler, records nothing here; cycle-level monitoring owns that. If the audit store cannot be written, the count cannot advance: the failure shows on stderr and in `not_verified` every cycle. A persistent read failure outside `pull`, `repo` and `reviews` is reported only as `UNDETERMINABLE read:<what>` in the cycle report. *(Added by round 1:)*
  - A reason that alternates between two actions more often than every third cycle never escalates; it shows only in the cycle report. *(REL1-M2)*
  - A later stall with the same head, action and trusted pin finds the earlier comment and posts none; its events are still written. With `head=none pin=none` that covers any later first-read outage on the PR.
  - The counter trusts committed `audit/log` records for this `repo` and PR. A merged, forged `escalated: true` record could silence the comment and later events, never change a merge outcome. *(SEC1-N2)*
  - The command's other reads keep their uncapped waits. If the overseer's Bash call times out first, nothing merges, but no JSON and no stall record appear. *(REL1-S3)*
- **R14 (transient errnos in `pin_stamp_unavailable`).** *(REL1-N2)* A transient `lock_unavailable` or `io_error` (`ENOSPC`, `EMFILE`) applies `needs-human` at once. `overseer.md` cannot tell it apart, because the refusal carries no errno. Fails closed to a human. Later fix: `KeyedLockUnavailable.classification` already separates the two. An audit store that cannot be read or written never reaches `lock_stuck`: each cycle refuses with `lock_timeout`, shown only in `not_verified`. The same holds for `not_approved_stuck` *(SR4-T1)*.
- **R15 (git origin lookup, CWE-15).** *(SR4-T1)* The wrapper takes the repository from `git remote get-url origin` (and checks `--repo` against it), which honours the caller's git configuration (`GIT_*` variables, `url.*.insteadOf`). A caller who controls that could point `stamp-status` at another repository the App can read. A PR author does not control the overseer's environment or clone, `stamp-status` is read-only, and the other subcommands already use this lookup. Accepted.

## 10. Startup-gap recovery and affected sign-offs

**Should this have been settled in the initial technical design?** No. The pin (#2616) post-dates TD-2357-S1b and TD-2174; S2 deferred item 33 on record (ruling A, 2026-12-14). AC9-AC28 and the round-2 findings correct an unbuilt TD. No `startup-artifact-gap` issue. *(S3b fold)* The held-PR gap (§7) **should** have been caught in S3-4: the phase's held skip predates it. No S3b-1 or S3b-2 code exists, so no built work is orphaned; the worker records it on #2631.

**Affected sign-offs:**
- **Superseded by S3a** (its own HIGH chain, ADR S3-9): S2's sign-offs on the D2a restore (`run_second_review.sh:511-604`) and `resolve_codex_pin`'s inherited environment.
- **Stand:** TD-2174's G6 (S3b-1) and TD-2213's R7 (S3b-2) (each adds a conjunct for authorizing verdicts only; B22, B30, B31); TD-2357-S1b/S1c on G1c and the AD-4 marker (B23).
- **Superseded.** The round-1 design sign-offs (`63b39df1a`) were superseded by round 2 (`df90a5900`). Round 2's are superseded in turn by any round 3 on this head: CR-N1..N9, SEC-Sa..Sd and REL-S5 change the contract. No code exists, so no built work is orphaned.
- **S3b fold (additive).** S3a and S3a-0 sign-offs stand: no line they reviewed changes contract. TD-2213's sign-offs stand for the decision and the merge; `overseer_merge_cli.py` now also writes on a `NOT_ELIGIBLE` or `UNDETERMINABLE` outcome (D13) and has two more abort reasons (D10 item 6), both reviewed fresh in S3b-2. The design sign-offs on D6-D11 need re-review for the folded text only. Iteration 2 also changes D13, §7 and D10's bound: ops, security, reliability and code-review confirm their own round-1 findings. Iteration 3 changes D7 item 6, D8 rule (c), D10 item 6, D11 item 1, D13 items 1 and 5 and its MERGE clearing, and §7's third test; those sign-offs need a delta check on that text only.
- **SR2-T1 (S3b-1, additive).** D8 items 1 and 3 should have required one snapshot from the start: a gap in this TD, found before S3b-1 merged. S3b-1's code-review, security, reliability and unit-test sign-offs covering `stamp_tier`, `_build_pin_stamp` and the interim APPROVE path need a delta re-review. Sign-offs on D6, D11, G1c, G3 and `approve` stand: their contract is unchanged. The ADR's S3-1 wording (`stamp_tier` "returns exactly the tier") now describes its `tier` field; the architect confirmed this and noted it at ADR C2 (this TD's AC2) and AC11. No authority change, so no human ruling: the amendment only adds refusals.
- **SR3-T1 (S3b-1, additive).** Brings one conjunct of AR30's record test forward from S1d, as ruling 2631 C did for vendor coverage. It adds a refusal and no authority, and no recorded human ruling defers it, so no new human ruling is needed. Delta re-review: code-review, security, reliability and unit-test on `record_approves`, `_gate_refusal`, `_pin_stamp_for` and the changed `overseer.md` and cron-prompt text. G1c's contract is unchanged, so its other sign-offs stand.
- **SR4-T1 (S3b-1, additive).** Bounds SR3-T1's retry: a gap in this TD, found before S3b-1 merged. It only adds an escalation to a human, so no new human ruling is needed. Delta re-review: code-review, reliability, ops and unit-test on the count helper, its caller and the `overseer.md` step 4a text.
- **TD-2357-S1d (#2428, unmerged).** Its draft moves the raise file and stops `approval_gate` calling `read_raise`, which `stamp_tier` shares, and it does not mention `stamp_tier` or `record_approves`. Whichever of S1d and S3b-1 lands second must reconcile the two and keep one tier computation and one record test. *(SR4-T1)*

## 11. Review traceability (AC27: compressed)

Architect: 1 `33df16364` (AC1-AC8), 2 `932c708c1`, 3 `f415d2235` (AC9-AC27), 4 `dcce1d3f3` (AC28), 5 `a1b6f0319` (APPROVED; AC29-AC30), 6 `cee2f12db` (APPROVED; OSR-B1..B3), S3b fold rounds 1 (AF1-AF17), 2 (AF18-AF20) and 3 (AF21-AF24). Design review rounds 2 (`df90a5900`), 3 (`6b5a5dbf4`) and 4 (`962ae6b80`): `.claudetmp/signoffs/step2631-S3-design-*-r{2,3,4}.md`. S3b fold review round 1 (`a6ee6675e`) and 2 (`b9aed69a3`, no MUST_FIX or SHOULD_FIX): `step2631-S3b-design-*.md`. Second review 1: `.claudetmp/second-review/step2631-S3b-design-20261222T095639.md`.

| ID | Where it landed |
|---|---|
| AC1 | D12 straggler; §7 step 0; §8 Q1; §9 R5; Human Review; checklists |
| AC2 | D8 items 1, 3; D9 rules; B29 |
| AC3 | Human Review consumer bullet; §8 Q3 |
| AC4 | D3 item 5; D1 parsers; §4; §3.1 rows 11-12; A34 |
| AC5 | D2 item 1 (superseded by AC18); A35 |
| AC6 | D11 closing line; §8 Q5 |
| AC7 | §9 R2 (#2720); S3b-1 checklist |
| AC8 | §8 Q6; S3b-1 checklist (superseded by AC9) |
| AC9 | Human Review; §1; §2; §3.1 rows 13-14; S3a, S3b-1 checklists; §8 Q6; §9 R7 |
| AC10 | D7 `trusted_pin_from_contents`; D10 item 2; §7; §9 R4; B39, B42 |
| AC11 | D8 items 1, 3; §5.1 S3b-1 rows 3, 8; B43 |
| AC12 | D12 step timeouts, `if: always()`, items 2, 4, 5; §6.2; C3, C20-C23 |
| AC13 | D12 straggler, `push.paths`, rejected required check; C17-C19 |
| AC14 | D5 item 1; D3 item 5 open flags; A29, A36, A37 |
| AC15 | D7 item 6; §7 outage line; B12, B44 |
| AC16, AC23 | D11 item 3 |
| AC17 | §1; §9 R2 |
| AC18 | D2 item 1; A35, A38 |
| AC19 | Superseded by AC28 (checkout bullet keeps its `if:` note) |
| AC20 | D8 item 4a; B45, B46 |
| AC21 | D5 item 2; A31 |
| AC22 | D4 |
| AC24 | D11 item 1; B47 |
| AC25 | D10 item 5; B48 |
| AC26 | §9 R6; `base_is_protected`; C1, C2; D7 |
| AC27 | §8, §11 collapsed. The ≤ 85 KB target predates the S3b fold and no longer holds *(CR1-N3)* |
| AC28 | D12 checkout bullet, item 5 (verbatim), `default_branch_contains`, `straggler_report`; §6.2; C24, C28; §9 R9 |
| CR-N1..N9 | A30; = AC28; D7 `_gh_api_include`, B11-B12; D5; D8 item 1 (N5, N9); §3.1 contingency; §3.1 rows 6-7; D12 item 4(b) |
| SEC-Sa..Sd | = AC28; D12 "The base", C17, C25, C26; D2 items 1, 7, A39, A40; D10 `get_branch`, B39, B49 |
| SEC-NIT-N1 | §9 R8 |
| REL-S5 | Narrowed by AC29 |
| AC29 | §5.1 S3b-2 row 3; D10 item 2 "Bounded wait" (verbatim); B50 (b) |
| AC30 | D12 "Evidence first" (verbatim) |
| CR-N10..N14, SEC-NIT-N3 | D2 markers, A38-A39; D2 item 7, R10; R9; D12 item 5 note; §2 (18) |
| SEC-Se | = AC30 |
| SEC-Sf | D2 item 1 `_vi_r`; A41 |
| SEC-NIT-N2 | D12 4(b) clamp; C22 |
| REL-N6 | D10 item 2; D12 constants |
| REL-N7 | B50 (d) |
| CR-N15..N18 | §5.1 S3b-2 row 3 and D10 (`get_ref`); Status; §2 label; A38 `realpath` |
| SEC-r4-N1 | D2 item 1 `builtin`; A41 |
| SEC-r4-N2, REL-N8 | D10 item 2 (bound now 90 s, REL1-S3) |
| REL-N4 | D12 straggler, breaker; C19, C27 |
| REL-N5 | D12 checkout; §6.2 |
| OSR-B1 | D12 `permissions`, "A separate file" bullet; C15 |
| OSR-B2 | D5 item 3; §3.1 rows 3, 6, 7; §3.2; §9 R1; A43, A44 |
| OSR-B3 | D3 items 1, 2, 5; §9 R10; A21, A22, A34, A42 |
| R-A H1 | D12 `--straggler-report` CLI, `straggler_report`; §6.2; C29 |
| R-A H2 | D8 items 8, 9, 10 (`prior_stamp_status`); B51 |
| S3a obligations (#2631, ruling B) | Status; Human Review; §3.1 rows 10, 13; D5 item 3 (CR-S1/S2, SR-B-M1, OPS-O1, SEC-N2..N4, REL-R1); §9 R10 (ARCH-O3, SEC-N1, SR-B-H2), R11 (REL-R2, OPS-O2); §5.1 S3b-1 rows 6-7, S3b-2 rows 7, 10 (SR-B-L3) |
| SR-C-H1, S3-SR-M2 | D8 items 1, 3, rule (c); D9; D11 item 3; §9 R2; B52 |
| S3-SR-M1 | D6; B2, B53 (B5 unchanged) |
| S3-SR-L1, SR-B-M2 | D8 item 10; B54 |
| SR-B-L1, SR-B-L2 | D8 items 1, 7, B55; D9, B43 |
| SR-B-H1 | D10 items 1, 6; §9 R12; B57 |
| S3-OPS-M1 | D13 items 1-6; §7 Held PRs; §9 R4, R13; B58-B62 |
| S3-OPS-S1 | D7 `stale_detail`, items 6, 8; D11 item 1; B63, B64 |
| S3-OPS-S2 | §7 Reconstructing a rollover; D8 item 10; ADR S3b fold amendment |
| S3-OPS-N1, N2, N3 | D7 `PinRead`, item 4, B66; D11 item 1, B64; D8 item 7, B56 |
| AF18, AF19 | D13 item 5 comment text (rationale adjusted for per-action streaks); B60 |
| AF20, CR1-M4, SEC1-S1 | D8 rule (c); B25 |
| AF21 | §7 Held PRs, How, what follows a removal |
| AF22 | D13 item 5 fixed held text; B60 |
| AF23 | §2 counts; §5.1 S3b-1 rows 7, 10, checklist; D11 item 3; B67; R15 closed |
| AF24 | D13 item 5 `post_comment`; §5.1 S3b-2 row 3; B60 (d), (h) |
| CR1-M1, M2, M3 | §5.3 existing tests, `Harness`; §5.1 S3b-1 rows 7-8, B25, B46 |
| CR1-M5, REL1-N1 | D11 item 3, step 6 exception |
| CR1-M6, CR1-N1, OPS1-F5 | D11 item 1; B33 |
| CR1-S1, SEC1-N2 | D13 `StallStreak`, item 3, R13; B59 |
| CR1-S2, REL1-M1, OPS1-F2 | D13 item 5 (look before posting, not write-first); B60 (b)-(d) |
| CR1-S3 | D13 item 2 (`SnapshotReadError.pull`); B61 |
| CR1-S4 | §5.3 existing tests, S3b-2 |
| CR1-S5, SEC1-M1, OPS1-F4 | §7 Held PRs |
| CR1-S6, S7, S8 | ADR (architect); §10 already says D6-D11 |
| CR1-N2 | D8 item 7 `base_unpinned` |
| SEC1-N1 | §9 R2 |
| REL1-M2, OPS1-F1 | D13 items 3-5 (per-action streaks); R13; B59, B60 (e) |
| REL1-S1 | D8 item 7 `lock_stuck`; D11 item 3; B55 |
| REL1-S2, OPS1-F3 | D11 item 3 (evaluated last, `STAMP-SKIP`); cron prompt, B67 |
| REL1-S3 | D10 item 2 deadline, item 6; §9 R13; B50 |
| REL1-N2 | §9 R14 |
| SR1-A1 | D13 "Where"; B60 (i) |
| SR1-A2 | D13 item 1; B58 |
| SR1-A3 | D13 item 5; B60 (j) |
| SR1-A4 | D11 item 1; §5.3 B33 update; B64 |
| SR1-A5 | D8 rule (c); B25 |
| SR1-A6 | D7 items 6, 8; B63 |
| SR1-C1, SR1-C2 | §7 Held PRs, third test and command |
| SR1-C3 | D10 item 6; §9 R12; B57 (f) |
| SR2-T1 (S3b-1 second review: Codex CWE-367, agy medium) | D8 items 1, 3, 4, 7; D9; §9 R2, R8; §5.1 S3b-1 rows 3, 8, 11, 12; B68-B71 |
| SR3-T1 (final S3b-1 second review: Codex CWE-863, CWE-367) | D8 item 1 rule (c), `record_approves`; D9; D11 item 3; §5.1 S3b-1 rows 3, 7, 8; §10; B72-B74 |
| SR4-T1 (review of the SR2-T1 and SR3-T1 amendment: agy, code-review, security, reliability, ops) | D8 items 1, 7; D9; D11 item 3; §5.1 row 8; §9 R2, R14, R15; §10; B69, B74, B75 |
| Same review, agy (G3 role guard, `verdict["body"]`) | No change: G0 refuses every non-overseer `approve` first (B45), and `latest_overseer_verdict_on_head` returns only reviews with a non-empty body |
| Round-2 NITs | B25, B46, B55; D13 item 5 `max_pages`, B61; §9 R14 |
