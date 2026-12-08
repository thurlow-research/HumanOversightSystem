# TD-2542-S1: No silent skip when the second-review runner is not installed

**Status:** Draft for architect review. **Date:** 2026-12-08. **Author:** technical-design (autonomous worker cycle, no human present).
**Inputs (binding):** `docs/v0.7.0/REQUIREMENTS-2542-consumer-install-completeness.md` (REQ-3, AC-3) and `docs/v0.7.0/ADR-2542-consumer-install-completeness.md` (AD-1, AD-2, "S1 scope (exact)"). The ADR's S1 table names this record `TD-2542-S1.md`. This file is that record.
**Change classification:** additive (design record for an ADR-approved slice). It specifies edits to protected surfaces (`bin/**`, `bootstrap/**`, `.claude/agents/**`), and one rule is a governance change (§4.3). Both go through the human-approval gate.
**Line numbers** were verified against the branch tree on 2026-12-08. The coder re-anchors them on the text quoted here, because they drift.

---

## 1. Scope and non-goals

S1 makes an incomplete second-review runner, and an absent `readopt.py`, **loud and durable**. It ships no files to consumers. G1c (AC-3's mechanical part), `framework_consumer_files.txt`, ESC-1 and REQ-1/2/4/5/6 are out of scope, except the `docs/CRON-SETUP.md` sentences that S1's own behaviour makes false (ADR §8).

## 2. `_audit` fallback writer (AD-1 layer 1)

**Today** (`bin/hos-cron:500-510`): if `_HOS_PYMOD_OK != 1`, it prints a one-time `WARN: audit event <e> dropped (isolated runner refused)` and returns. Otherwise it runs `(cd "$REPO_ROOT" && "${_HOS_PYMOD[@]}" scripts.automation.lib.cycle_log "$event" "$@") 2>/dev/null || true`. `_HOS_PYMOD` is `python3 -I <bin>/lib/pymod_runner.py "$REPO_ROOT" "$_HOS_PYMOD_ANCHOR"` (`:423`). The runner exits 78 on a refusal and 1 on an import error (`pymod_runner.py:265-281`, runpy). Today both are swallowed.

**Writer reused:** `scripts/oversight/lib/audit_log.py` CLI `write [root] [--ts TS]` reads one JSON object from stdin, writes it write-once under `<root>/audit/log/<YYYY>/<MM>/`, prints the relpath on stdout, and returns 0 (`audit_log.py:206-235`). It is stdlib-only. Verified: it runs through the isolated runner as `scripts.oversight.lib.audit_log` from a namespace `scripts/oversight/` (`scripts/oversight/__init__.py` does not exist, and the runner serves namespace dirs, `pymod_runner.py:241`).

**Record shape to mirror** (`cycle_log.py:62-92`): `{"event": <argv1>, "role": "worker", "timestamp": "%Y-%m-%dT%H:%M:%SZ" (UTC now), **kv}`. For each later argv, `k=v` splits on the first `=`, and `v` becomes `int(v)` when `int()` accepts it, else the string. A token with no `=` becomes `{token: true}`. The kv pairs are applied after the defaults, so `role=`/`timestamp=` override them. `cycle_log` hard-codes `role: "worker"`, and the fallback mirrors that byte for byte (see TD-ESC-2).

**New `_audit` contract.** It stays one self-contained function. The tests lift it verbatim with the regex `^_audit\(\) \{\n.*?^\}\n` (`test_hos_cron_isolated_python.py:384-388`, `test_pymod_runner_unit.py:966`), so it calls no new helper function. Also, **no line of the embedded Python may start with `}`**.

1. `_HOS_PYMOD_OK != 1`: unchanged (same WARN text, same once-per-anchor flag, return 0). The fallback also needs the runner, so it is not attempted. `test_pymod_runner_unit.py:981` pins this text.
2. **Primary.** If `[[ -f "$REPO_ROOT/scripts/automation/lib/cycle_log.py" ]]`, run the existing invocation with stdout and stderr to `/dev/null`. On rc 0, return 0. If the file is absent, skip straight to step 3, so there is no doomed runner call.
3. **Fallback.** In a subshell: `set -o pipefail`, then the single and-list `cd "$REPO_ROOT" && python3 -I -c '<GEN>' "$event" "$@" | "${_HOS_PYMOD[@]}" scripts.oversight.lib.audit_log write "$REPO_ROOT"`, with stdout and stderr to `/dev/null`. The `&&` is required, not a `;` or a separate line: the fallback runs inside an `if` condition, where `set -e` is ignored, so a `cd` on its own line would fail and fall through to the pipeline. With `&&`, a `cd` failure short-circuits, the subshell's status is non-zero, and it counts as writer failure (step 4). stdout must be discarded, because `write` prints a relpath and `_audit` output must never reach the cycle log or a `$(...)` caller. On rc 0, return 0.
4. **Both failed:** if `_HOS_PYMOD_DROP_WARNED != 1`, print `$LOG_PREFIX WARN: audit event $event dropped (no audit writer succeeded)` to stderr and set the flag. Always return 0.

`<GEN>` is a single-quoted literal using only stdlib `json`, `sys` and `datetime`. It contains no `'`, and no line starts with `}`. It builds the dict exactly as above. It exits non-zero, writing nothing to stdout, on an empty argv, and on **any** argument after argv1 whose key is `event`, in both forms: a `k=v` token whose part before the first `=` is exactly `event` (for example `event=x`, `event=`), and a bare token with no `=` that is exactly `event` (which would otherwise become `{"event": true}`). `cycle_log` fails on both (`TypeError`), so the two writers agree on what fails and neither writes a record. It writes `json.dumps(d)` to stdout. The canonical serialization is `audit_log`'s job, so the bytes on disk are identical to a `cycle_log` record with the same timestamp. `-I` keeps the cwd off `sys.path`, so a planted `json.py` in the clone is never imported. The static guard `test_every_python_invocation_in_hos_cron_is_isolated` accepts `python3 -I -c`.

**Failure handling.** Every step is guarded with `if … then` or `|| true` so `set -euo pipefail` (`:127`) can never end the cycle. A `cd` failure, a refusal (78), a missing module (1) or a malformed event all mean "this writer failed".

**Known residuals** (documented, not fixed): (a) if `cycle_log.py` is on disk but untracked at the anchor, each event costs two runner calls (two `git ls-tree`); (b) if `cycle_log` exits non-zero *after* its write, the fallback writes a second record with a later timestamp. `write_event` writes last, so this needs an interpreter-teardown failure, and a duplicate is louder, not quieter. ARCH-ESC-2 (ADR §7) applies: consumer cycles start writing `audit/log/` records from S1.

## 3. OSR not-installed path (AD-1 layers 2-3, AD-2 renderer)

### 3.1 Completeness check: replaces `bin/hos-cron:2839-2845`

Today: `if overseer && actionable; then if -f overseer_second_review.py; then _osr_run; else echo "... osr phase skipped: ... is absent" >&2; fi; fi`.

New, for `ROLE == overseer` (the whole block stays overseer-only):
- Build `_osr_missing` as a comma list in this **fixed order**. Presence uses `-f`. A tracked-or-not judgement is deliberately not made here (ADR AD-1 "Runner completeness check").
  1. `scripts/automation/lib/overseer_second_review.py` (checked under `$REPO_ROOT`)
  2. `scripts/automation/pr_review_cli.py` (checked under `$REPO_ROOT`)
  3. `bin/lib/osr_phase.py`, checked at **`$_HOS_CRON_DIR/lib/osr_phase.py`**, which is what `_osr_py`/`_osr_phase` execute (`:2595`, `:2662`). It is reported under its repo-relative name.
- `_osr_missing` empty → `rm -f` the state record (§3.3). Then, if `_HOS_ACTIONABLE_PRS` is non-empty, call `_osr_run` (unchanged).
- `_osr_missing` non-empty and `_HOS_ACTIONABLE_PRS` non-empty → call `_osr_not_installed "$_osr_missing"` (§3.2). Do **not** call `_osr_run`, `_osr_py`, `_osr_apply_label` or `_hos_refresh_token`. Do **not** read or write `$_OSR_STATE/phase-aborts`: not-installed is not an abort, and must not escalate into the three-strike labelling, whose label call needs `bootstrap/edit_issue.sh` (F14).
- Idle overseer cycles exit at `:1691` before this point. The record is therefore cleared by the first *non-idle* cycle after the install is completed. That is acceptable, because the record describes the condition as of the last cycle that had PRs.

### 3.2 `_osr_not_installed <missing>`: new function, defined after `_osr_block_valid` (`:2611-2625`)

1. `prs` = the valid `#N` tokens of `_HOS_ACTIONABLE_PRS` (same `^#([1-9][0-9]{0,6})$` filter), joined with `,` (e.g. `#101,#102`). `n` = their count.
2. **WARN** on stderr, exact text: `$LOG_PREFIX WARN: osr phase NOT INSTALLED — missing <missing>; <n> actionable PR(s) will be routed to a human`. It replaces the old informational line.
3. **Audit:** `_audit cycle-osr-not-installed "role=$ROLE" "project=$PROJECT" "cycle_id=$HOS_CYCLE_ID" "missing=<missing>" "prs=<prs>"`.
4. **State record** (§3.3). A failure there prints `$LOG_PREFIX WARN: could not write the osr-not-installed record <path>` to stderr and continues.
5. `_OSR_BLOCK_TEXT="$(_osr_phase_error_block not-installed)"`.

### 3.3 State record (AD-1 layer 2)

- **Path:** `$_HOS_DIR/osr-not-installed/$_project_safe`. `_HOS_DIR` is `:258` (`${HOS_STATE_DIR:-$HOME/.hos}`). `_project_safe` is `:479` (PROJECT with `[^A-Za-z0-9._-]` mapped to `-`). It equals `$PROJECT` for every name that resolves in `projects.conf`, and it cannot create a sub-path. The docs call it `osr-not-installed/<project>`.
- **Directory:** `mkdir -p` then `chmod 700`, as `_OSR_STATE` does (`:2679`).
- **Prior values:** read the file only if it is a regular file and not a symlink (`-f && ! -L`), line by line with `IFS='=' read -r k v`. Never `source` it. The prior pair (`first_seen`, `count`) is kept **only as a pair**: only when both keys are present, `first_seen` matches `^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$` and `count` matches `^(0|[1-9][0-9]{0,8})$`. If either is missing or fails its regex, both reset together to `first_seen=now`, `count=0`. Never keep one while resetting the other. The `count` regex is the chosen fix, not `$((10#…))`: it rejects leading zeros (`08`, `09`, `007`), which `$((prior+1))` would otherwise read as octal (an arithmetic error for `08`/`09`, a wrong value for `007`). Because a kept `count` is always canonical decimal, `count=<prior+1>` is computed as plain `$((prior + 1))`. A leading-zero `count` therefore fails the pair check, and `first_seen` and `count` both reset, as NI-07 asserts. (A count of 999999999 becomes 1000000000, which the next cycle resets; that is accepted.)
- **Content:** exactly six lines in this order: `first_seen=<ts>`, `last_seen=<now>`, `count=<prior+1>`, `cycle_id=$HOS_CYCLE_ID`, `missing=<missing>`, `prs=<prs>`. Timestamps come from `date -u +%Y-%m-%dT%H:%M:%SZ`.
- **Atomic write:** `( umask 077; printf … > "<path>.tmp" )` then `mv -f "<path>.tmp" "<path>"` (file mode 600). `mv` replaces a symlink at `<path>` itself, never its target.
- **Removal:** `rm -f <path>` on the first overseer cycle that reaches §3.1 with the runner complete. The directory stays.
- Every step is set-e-safe (`if ! { …; } 2>/dev/null; then WARN; fi`). The record never aborts the cycle.

### 3.4 Renderer, parametrised (AD-2)

`_osr_phase_error_block` (`:2599-2607`) takes `$1 = reason`, default `phase-error`. With no argument, or with `phase-error`, the output is **byte-identical** to today, which is pinned by `test_hos_cron.py:8038-8076`. With `not-installed`:
- a PR **not** in `_HOS_HELD_PRS`: `OSR pr=#N head=- base=- tier=- vendors=- verdict=pending reason=not-installed findings_file=- reused=false persisted=- count=- last_reason=- label=-`
- a PR **in** `_HOS_HELD_PRS` (it already carries `needs-human`/`hos-halt`): the same line with `verdict=skipped-held`. This is the same mapping `osr_phase.py render` applies to held PRs (`osr_phase.py:700-701`). It stops the overseer re-posting each cycle once it has labelled the PR (TD-ESC-1).

The renderer still calls no helper. Any other `$1` value is a programming error: render it as `phase-error`. `_OSR_LINE_RE` (`:2585`, `reason=[a-z0-9:-]{1,64}`) accepts both lines unchanged (ADR F18). The block reaches the prompt through the existing `:3064-3068` path. The header comment at `:2574-2584` gains one sentence describing the not-installed path.

## 4. Agent text (AD-2): protected, CORE region

### 4.1 `.claude/agents/overseer.md` (CORE, inside `HOS:CORE` `:27-1266`), step 4a OSR list (`:415-436`)

Insert one bullet **immediately after** the "No block at all…" bullet (`:416`). Leave `:416` unchanged: `test_merge_authority_cli.py:2638` needs `verdict=pending reason=phase-error`, and `:2652` forbids "or `reason=phase-error`:**". Exact text:

> - **`reason=not-installed`:** the second review is **not installed** in this project (`hos-cron` found its runner incomplete and logged `cycle-osr-not-installed`). This is not `phase-error`, and it never means a review ran. No review ran, so the line carries `head=-`: match it to the PR by `pr` alone. With `verdict=skipped-held`, post nothing and change no label. With `verdict=pending`, establish the PR's tier only from the inputs the runner's own tier computation reads, never from your reading of the diff. `<H>` is the PR's current head commit, written as the full 40-character lowercase hexadecimal SHA (for example the PR's `head.sha`, or `git rev-parse` of it), never abbreviated; it cannot come from the line, which carries `head=-`. If `<H>` is not exactly 40 lowercase hexadecimal characters, the PR is not LOW: treat it as MEDIUM or above. `<B>` is the merge base of the PR's base-branch tip and `<H>`. Run every command below from the **main checkout** (the repo root, the runner's `tools_root`). Never run them from the PR-head review worktree or with any file the PR changes: a PR can edit `change_classifier.py`. (a) `python3 scripts/oversight/change_classifier.py --tier-floor --base <B> --head <H>` exits 0 and prints JSON whose `tier_floor` field is exactly `LOW`. (b) `git log --format=%B <B>..<H>` carries at least one line that starts with `AI-Risk:` (case-insensitive, optional spaces or tabs, then a tier word), and the highest such tier is `LOW`. (c) No file matching `pr<N>-*-raise.json` (a raise on any head of this PR) exists in `.claudetmp/overseer-authority/second-review/records/` in the main checkout (list the directory only; never write to it). An absent `records/` directory means no such file exists; any other error listing it fails (c). The PR is LOW only if (a), (b) and (c) all hold. If any of them fails, errors, is unparseable or cannot be run, treat the PR as MEDIUM or above (fail closed).
>   - **MEDIUM or above, or tier not established:** never approve, and never post Expected action `APPROVE`. Apply `needs-human` (`bash bootstrap/edit_issue.sh --number <N> --add-label needs-human --app overseer`) before sub-step (1), as for `hold`, under the same exception to step 6's label-last order. Then take step 6's HUMAN_REQUIRED (other reasons) path for this head with `--event comment` and `--expected-action OTHER`, naming `second review not installed`. If the label could not be applied (for example `bootstrap/edit_issue.sh` is absent or fails), the verdict's executive summary says `needs-human could not be applied: <reason>`. If this head already carries a verdict naming `second review not installed`, post nothing new, but still apply `needs-human` if the PR lacks it (the call is idempotent); if that call fails again, record the failure in this cycle's report rather than posting a new verdict.
>   - **LOW (all of (a)-(c) hold):** continue as for `not-required`, and cite in the verdict the classifier's `tier_floor` output and each `AI-Risk:` trailer with its commit. Every other step still applies. G1c still refuses an approval that has no record. Never work around that refusal. If `bootstrap/pr_review.sh` is absent, fails, or refuses the approval (G1c or any other gate) for this head, do not retry it this cycle. Handle the head under the MEDIUM-or-above bullet instead.

Edit two existing bullets. Each is given as its full new text; everything not shown as changed stays byte-identical.
- `:428` ("**Only `approve` or `not-required` continues.**") is replaced in full by:

  > - **Only `approve` or `not-required`, or a `reason=not-installed` line proven LOW under the rule above, continues.** Every other result ends this PR's handling for the cycle once its action above is done. That includes no block, `phase-error`, a missing line, and a line whose `head` is not the head under review. A `reason=not-installed` line is the one exception to the head match: it carries `head=-`, because no review ran, and is matched to the PR by `pr` alone. Run no other step 4a check, and none of step 4c, step 4d, the pre-matrix gates, step 5 or step 6. If a later step restarts the PR on a new head, start again here: the new head has no OSR line yet, so it is `pending`.

  Changes against today: the bold lead sentence gains ", or a `reason=not-installed` line proven LOW under the rule above,"; one sentence ("A `reason=not-installed` line is the one exception…by `pr` alone.") is inserted after "…not the head under review."; the rest is unchanged.
- `:429` ("**Never ask for approval without it.**…"): insert, immediately before its final sentence ("G1c does not check a `comment` verdict…"), the sentence: "A `reason=not-installed` line, matched by `pr` alone, counts as a `not-required` line whose `vendors` covers the tier only for a PR proven LOW under the rule above; for any other PR it never permits `APPROVE`."

### 4.2 `bootstrap/overseer-cron-prompt.md` (Step 1, `:52`)

Two edits to the one Step 1 paragraph at `:52` (verified against origin/main).

**Edit 1, step-1 carve-out (replace in place).** The sentence

> Only `approve` or `not-required` for the head under review lets a PR go on to step 4d, the matrix and step 6; every other result ends that PR's handling for the cycle, and Expected action `APPROVE` is never posted without one.

becomes

> Only `approve` or `not-required` for the head under review, or a `reason=not-installed` line for a PR proven LOW under `overseer.md` step 4a, lets a PR go on to step 4d, the matrix and step 6; a `reason=not-installed` line carries `head=-` and is matched to the PR by `pr` alone, not by head. Every other result ends that PR's handling for the cycle, and Expected action `APPROVE` is never posted without one.

**Edit 2 (append).** At the end of the same paragraph, after Edit 1's last sentence ("…and Expected action `APPROVE` is never posted without one."), append the text below. Its sentences are in check order: the `verdict=skipped-held` rule comes first and ends handling before any tier is established. This matches §4.1, where the skipped-held sentence precedes the `verdict=pending` tier rule.

> A `reason=not-installed` line means the second review is not installed in this project, which is not `phase-error`, and it never means a review ran. Check its `verdict` first. With `verdict=skipped-held`, post nothing and change no label: the PR already carries `needs-human` or `hos-halt`, and its handling ends for the cycle. With `verdict=pending`, establish the tier only from the sources `overseer.md` step 4a names (the change classifier's `tier_floor`, the `AI-Risk:` trailers and any raise record for the PR on any head), each read from the main checkout, with the head given as its full 40-character lowercase hexadecimal SHA, never abbreviated. At MEDIUM or above, or whenever the tier cannot be established from those sources, route the PR to a human: apply `needs-human`, take HUMAN_REQUIRED naming `second review not installed`, write `needs-human could not be applied: <reason>` in the verdict's executive summary if the label could not be applied, and never post `APPROVE`. If this head already carries a verdict naming `second review not installed`, post nothing new, but still apply `needs-human` if the PR lacks it. Only a `verdict=pending` line for a PR proven LOW from those sources continues as `not-required`. If `bootstrap/pr_review.sh` is absent, fails or refuses that approval, do not retry it this cycle; handle the PR as MEDIUM or above instead.

Edit 2 restates §4.1 and adds no rule of its own. Each sentence maps to a §4.1 sentence: the skipped-held rule; the tier sources pinned to the main checkout; the MEDIUM-or-above bullet, including its executive-summary wording and de-duplication; and the LOW bullet's fall-through when `pr_review.sh` is absent, fails or refuses. If §4.1 and Edit 2 ever disagree, §4.1 (`overseer.md`) governs, because Step 1 defers to it ("follow `overseer.md` step 4a").

### 4.3 Governance note (for the human reviewer)

The LOW branch is a **loosening relative to today** for consumers (ADR F13: no block means pending and no approval). AD-2 allows it only from a named tier source. The tier source this TD names and cites is the runner's `compute_tier` (`overseer_second_review.py:583-638`): `max(classifier floor, declared AI-Risk trailers, raise)`, where any undeterminable input counts as HIGH. The classifier's `SAFE` is not in `TIERS` (`:63`), so it defaults to HIGH, which (a) mirrors. The base is the merge base (`:1606-1610`). The runner reads the classifier from `tools_root`, which is the main checkout (`:158`, `:202`, `:596`), and reads the raise record from the main checkout's `STATE_SUBDIR` (`:50`, `:221-242`). The trailer pattern is `_AI_RISK_RE` (`:103`). §4.1 pins all three, so the model's inputs are the runner's inputs, and a PR cannot lower its own tier by editing the classifier. §4.1 is stricter than `compute_tier` in one place: any raise file for the PR counts as MEDIUM or above, valid or not and on any head, so the model never has to validate a raise record or match its head. The runner writes raise records only through `write_raise` → `_raise_path` (`:241-242`, `pr{pr}-{head}-raise.json`), and `write_raise` rejects any head that is not 40 lowercase hex characters (`_HEX40`, `:98`, checked at `:543`), so the `<H>` in (a) and (b) must be that same full form. Until S2 ships `pr_review.sh` and `edit_issue.sh`, a consumer overseer can neither post this verdict nor apply the label (F14). There, §3's WARN, state record and audit event are the operator's only signal.

## 5. Branch-reap not-installed (REQ-3.6; AD-1 layers 1 and 3 only)

Initialise `_RNI_SITES=""` just before the `#2126 (D-8)` comment (`:2031`). Add an `elif` to each of the three guarded sites. "Mode not `off`" means the resolved value is `dry-run` or `on`. An invalid value counts as `off`, as `_branch_reap_orphans` treats it (`:1855-1863`).

| Site | Today | Add when `readopt.py` is absent |
|---|---|---|
| worker, `:2036` | `reap-landed` (no mode, always runs), then `_branch_reap_orphans worker "${_rb_cfg:-on}"` (`:2069-2070`) | `reap-landed` always. Add `reap-orphans` if `${HOS_WORKER_BRANCH_REAP:-$(_conf_val worker_branch_reap)}` (default `on`) is `dry-run`/`on`. |
| overseer, `:2081` | `_branch_reap_orphans overseer "${_rb_cfg:-dry-run}"` | `reap-orphans` if `${HOS_OVERSEER_BRANCH_REAP:-$(_conf_val overseer_branch_reap)}` (default `dry-run`) is `dry-run`/`on` |
| both, `:2091-2093` | `branch-counts` when `HOS_BRANCH_COUNTS != 0` | `branch-counts` when `HOS_BRANCH_COUNTS != 0` (that is its "mode") |

The 24 h/6 h stamps are ignored: no stamp exists while `readopt.py` is absent. After the branch-counts block (`:2139`), and once per cycle, if `_RNI_SITES` is non-empty:
- stderr: `$LOG_PREFIX WARN: branch reap NOT INSTALLED — scripts/automation/readopt.py is absent; skipped: <sites> (role=<role>)`
- `_audit cycle-branch-reap-not-installed "role=$ROLE" "site=<sites>"`, where `<sites>` is a comma list in the order `reap-landed,reap-orphans,branch-counts`.

No state file. The sites themselves are unchanged when `readopt.py` is present. Note that a worker without `readopt.py` always warns, because `reap-landed` has no off switch (TD-ESC-3).

## 6. `scripts/automation/lib/cycle_log.py`: docstring only

Add to the `Events:` list (`:14-24`), matching the existing style:
- `cycle-osr-not-installed  logged by bin/hos-cron (shell-level); role project cycle_id missing=<comma list> prs=<#N,...> (#2542)`
- `cycle-branch-reap-not-installed logged by bin/hos-cron (shell-level); role site=<comma list> (#2542)`

No code change.

## 7. `docs/CRON-SETUP.md`

- `:335` sentence 3 ("In a consumer project hos-cron skips the overseer reap silently, with no log line or audit event.") becomes: "If `readopt.py` is absent and the mode is not `off`, hos-cron skips the reap, logs `WARN: branch reap NOT INSTALLED …` and writes a `cycle-branch-reap-not-installed` audit event (#2542)." Keep the paragraph's engine command unchanged (pinned by `test_hos_cron.py:4520-4532`), and do not write `HOS_OVERSEER_BRANCH_REAP=on` in it.
- `:413-414` "…so a consumer's worker skips it silently." becomes "…so a consumer's worker skips it, with the same WARN and event."
- §7 Troubleshooting table, new row: `WARN: osr phase NOT INSTALLED — missing …` | the second-review runner is incomplete (any of the three files) | Complete the install (upgrade). Until then every MEDIUM+ PR is routed to a human. The current condition is in `<state dir>/osr-not-installed/<project>` (`first_seen`, `last_seen`, `count`, `missing`, `prs`). The first non-idle overseer cycle with a complete runner deletes it, and the `cycle-osr-not-installed` audit events keep the history.

## 8. Test plan

### 8.1 New: `tests/automation/test_hos_cron_osr_not_installed.py`

It reuses `from tests.automation.test_hos_cron import CronEnv, _osr_line, _write_exec, _OSR_EDIT_ISSUE_STUB` (precedent: `test_in_progress.py:10`). It defines its own `cron` fixture, never imports test classes, and uses the real launcher and the real helper. Fixture: `install_cycle_log()`, the stub `edit_issue.sh`, `git_init_synced_main()`, and a captured claude stdin, as in the `osr` fixture (`test_hos_cron.py:7760-7790`). The three runner files are present or absent per case. `osr_phase.py`-absent cases use `cron.copy_launcher(...)`, whose `lib/` has no `osr_phase.py` (`:682-692`). Each case runs one or two overseer cycles with `HOS_TEST_OPEN_PR_NUMS="101"` (MEDIUM stub PR) unless stated.

| ID | Case | Asserts |
|---|---|---|
| NI-01..03 | Each runner file absent in turn | exact WARN line with `missing=` that one file; block `[header, pending not-installed line, ---]`; the block passes `_osr_block_valid` (lifted, as `test_hos_cron.py` lifts functions); the fake runner is never called; no `edit_issue.sh` call; no `phase-aborts` file; claude ran |
| NI-04 | All three absent | `missing` lists all three in §3.1 order |
| NI-05 | Event | exactly one `cycle-osr-not-installed` record with `missing`, `prs="#101"`, `cycle_id`, `role` |
| NI-06 | State lifecycle | cycle 1: dir mode 700, file mode 600, six keys, `count=1`, `first_seen == last_seen`. Cycle 2: `count=2`, `first_seen` unchanged. Then make the runner complete, cycle 3: file gone, normal block |
| NI-07 | Malformed/symlinked prior record, including a leading-zero `count` (`count=08`, `count=09`, `count=007`) | reset to `count=1` with `first_seen` reset; the cycle does not abort (no arithmetic error on stderr); a symlink's target is untouched |
| NI-08 | Unwritable state (`osr-not-installed` is a regular file) | "could not write" WARN; rc unchanged; claude ran; event still written |
| NI-09 | Held PR (`HOS_TEST_PR_LABELS=needs-human`) | `verdict=skipped-held reason=not-installed` |
| NI-10 | Prompt | captured stdin contains the block and the §4.2 sentence (`reason=not-installed`, `second review not installed`). Static: `overseer.md` CORE contains §4.1's needles (including `main checkout` and the do-not-retry fall-through to the MEDIUM-or-above bullet), the head-format needles "the full 40-character lowercase hexadecimal SHA" and "If `<H>` is not exactly 40 lowercase hexadecimal characters, the PR is not LOW", and the raise-glob needle "No file matching `pr<N>-*-raise.json` (a raise on any head of this PR)", and no longer contains today's "`pr<N>-<H>-raise.json`"; `bootstrap/overseer-cron-prompt.md` Step 1 and the captured stdin contain "any raise record for the PR on any head" and "full 40-character lowercase hexadecimal SHA, never abbreviated"; and the old `osr phase skipped` text is absent from `bin/hos-cron`. Head-match carve-out, static (needles are copied verbatim, backticks included, from §4.1/§4.2): `overseer.md` CORE contains the new `:428` bold lead sentence and its inserted exception sentence, and no longer contains today's `:428` bold lead ("Only … `not-required` continues."); the "Never ask for approval" bullet contains §4.1's inserted `:429` sentence; `bootstrap/overseer-cron-prompt.md` Step 1 contains §4.2 Edit 1's new sentence, and no longer contains today's "…for the head under review lets a PR go on to step 4d…" sentence. The captured stdin (prompt) also contains the Edit 1 sentence. Skipped-held carve-out, static and in captured stdin (needles verbatim from §4.2 Edit 2): Step 1 contains "With `verdict=skipped-held`, post nothing and change no label" and "Only a `verdict=pending` line for a PR proven LOW", and the skipped-held needle's offset is lower than both the "With `verdict=pending`, establish the tier" needle and the "route the PR to a human" needle (checked first) |
| NI-11 | Renderer | `_osr_phase_error_block` with no argument equals today's bytes; `not-installed` lines match `_OSR_LINE_RE` |
| NI-12 | Worker role | no OSR WARN, no event, no state file |
| AF-01 | `_audit` fallback, `cycle_log.py` absent, `audit_log.py` tracked | NI-05's record exists; `cycle-start` lands too |
| AF-02 | `cycle_log.py` on disk but untracked at the anchor | exactly one record per event (written by the fallback) |
| AF-03 | Field parity (lifted `_audit`, as `test_hos_cron_isolated_python.py:409-436`) | for argv `e pr=42 note=hello 'quoted=a b' flag role=overseer`, the fallback record equals `cycle_log`'s, apart from `timestamp`. Rejection, both forms: for argv `e pr=42 event=x` and for argv `e pr=42 event`, `<GEN>` exits non-zero with empty stdout, `cycle_log` also fails, no record is written by either writer, and `_audit` still returns 0 with the `dropped (no audit writer succeeded)` WARN |
| AF-04 | Planted `json.py` in the root, fallback path | the marker is not created |
| AF-05 | Both writers fail (neither tracked) | one `dropped (no audit writer succeeded)` WARN per anchor; `_audit` rc 0 under `set -euo pipefail` |
| AF-06 | `write`'s stdout | `_audit` prints nothing on stdout |
| RP-01 | Worker, no `readopt.py`, defaults | WARN + event `site=reap-landed,reap-orphans,branch-counts` |
| RP-02 | Worker, `worker_branch_reap=off`, `HOS_BRANCH_COUNTS=0` | `site=reap-landed` |
| RP-03 | Overseer, `HOS_OVERSEER_BRANCH_REAP=off`, `HOS_BRANCH_COUNTS=0` | no reap WARN, no `cycle-branch-reap-not-installed` record |
| RP-04 | Overseer default / invalid mode `bogus` | `site=reap-orphans,branch-counts` / `site=branch-counts` |
| RP-05 | `readopt.py` present (stub) | no not-installed WARN or event |

Filter audit records by their `event` field: `audit_records("cycle-branch-reap")` also globs the `-not-installed` files (precedent `:4577`).

### 8.2 Existing tests to update (grep done)

- `tests/automation/test_hos_cron.py`, `osr` fixture (`:7760`): also write a stub `scripts/automation/pr_review_cli.py` before `git_init_synced_main()`, or every phase test becomes not-installed.
- `tests/automation/test_hos_cron.py::test_t_cr_03_an_absent_module_skips_the_phase_with_a_reason` (`:7848-7854`) pins `osr phase skipped` and "no block". Rewrite it to the not-installed WARN and block, or delete it in favour of NI-01.
- `tests/automation/test_hos_cron_isolated_python.py::test_audit_swallows_failure` (`:438-443`) asserts `stderr == ""`. It now expects exactly one `WARN: audit event cycle-e2e-probe dropped (no audit writer succeeded)` line, rc 0, and no record.
- Checked unchanged: `test_pymod_runner_unit.py:966-985` (refused path), `test_merge_authority_cli.py:2627-2655` (§4.1 keeps its needles), `test_hos_cron.py:2476` (`cycle-branch-counts` glob), `:4520`, `:5325`, `:5447` (doc and ship-set tripwires), `test_osr_phase.py` (helper only).
- Run all of `tests/automation/test_hos_cron*.py`. Any other overseer-role test with actionable PRs and no runner now gets a block and a WARN, and must be updated only where it pins their absence.

## 9. Files (8, cap 15)

1. `bin/hos-cron` 2. `.claude/agents/overseer.md` 3. `bootstrap/overseer-cron-prompt.md` 4. `scripts/automation/lib/cycle_log.py` 5. `docs/CRON-SETUP.md` 6. `tests/automation/test_hos_cron_osr_not_installed.py` (new) 7. `tests/automation/test_hos_cron.py` 8. `tests/automation/test_hos_cron_isolated_python.py`. The design records (this TD and the ADR) are already committed separately.

**Expected tier: HIGH.** `bin/**`, `bootstrap/**` and `.claude/agents/**` are protected surfaces (`protected_surfaces.txt:16,26,27`), and the overseer rule changes merge governance. The authoritative tier is `change_classifier.py --tier-floor`. If it says CRITICAL, CRITICAL governs. Required: the HIGH reviewer set incl. security and reliability, agy+codex second review, and CODEOWNERS human approval.

## 10. Escalations and open points

- **TD-ESC-1 (architect, refinement of AD-2):** held PRs render `skipped-held reason=not-installed` instead of `pending`, to stop a HUMAN_REQUIRED re-post every cycle. The not-installed marker is kept.
- **TD-ESC-2 (architect, notice):** `cycle_log` hard-codes `role: "worker"` for every event, overseer ones included. The fallback mirrors it for record parity. The two new events pass `role=$ROLE` explicitly. A follow-up should fix `cycle_log` itself (out of S1).
- **TD-ESC-3 (architect, notice):** `reap-landed` has no mode, so a worker without `readopt.py` warns every non-idle cycle. `HOS_BRANCH_COUNTS=0` is treated as branch-counts' `off`.
- **Architect rulings (2026-12-08, recorded in ADR-2542 §9):**
  - TD-ESC-1 **APPROVED**.
  - TD-ESC-2 **APPROVED**, on condition that the worker files the `cycle_log` role follow-up issue before the S1 PR opens.
  - TD-ESC-3 **APPROVED**.
  - The architect made three edits to this TD directly. Tier inputs are pinned to the main checkout and to `_AI_RISK_RE` semantics. A refused, absent or failing `pr_review.sh` on the LOW branch now falls through to the MEDIUM-or-above handling. NI-10 gains the matching needles.
- **Human (governance):** §4.1's LOW branch is the loosening AD-2 accepts. It is protected-surface text and needs human approval on the PR.
- **Post-approval delta (worker, 2026-12-08, reliability-reviewer SHOULD_FIX):** §4.1's de-duplication sentence ("post nothing new") could stop a later cycle from retrying a `needs-human` apply that failed the first time. It now says the idempotent label apply is still attempted on every cycle; only the verdict post is skipped. This narrows the rule (more fail-closed); it adds no approval path. TD-ESC-2's follow-up is filed as #2586.
- **Post-approval delta 2 (worker, 2026-12-08, second review agy findings):** the not-installed line is rendered with `head=-`, so §4.1 now says to match it by `pr` alone, and the existing "Only … continues" bullet exempts it from the head-under-review match. Without this the LOW branch was unreachable (fail-closed, but contradictory). `overseer-cron-prompt.md` step 1 gets the same carve-out; `_audit`'s fallback builder also rejects a bare `event` token, matching `cycle_log`'s failure.
- **Post-approval delta 3 (worker, 2026-12-08, design-docs PR second review):** four defects, each verified against the text, fixed in this TD only.
  - (HIGH) §4.1 and §4.2 did not carry delta 2. §4.1 now gives the full replacement text for `overseer.md` `:428` ("Only … continues"), exempting a `reason=not-installed` line from the head-under-review match (matched by `pr` alone, `head=-`), and an exact sentence for `:429`. §4.2 now specifies an in-place Step 1 carve-out edit to `bootstrap/overseer-cron-prompt.md` `:52` ("Only `approve` or `not-required` for the head under review lets a PR go on…", verified on origin/main) in addition to the append. NI-10 gains static needles for both files, the absence of the old sentences, and the carve-out in the captured prompt. The carve-out only makes the already-approved LOW branch reachable; it adds no approval path beyond it, and MEDIUM-or-above handling is unchanged.
  - (MEDIUM) §2 `<GEN>` now exits non-zero on any argument after argv1 whose key is `event`, in both forms (`event=…` and a bare `event`). AF-03 covers both.
  - (MEDIUM) §2 step 3 now runs `cd "$REPO_ROOT" && python3 -I -c '<GEN>' … | …` as one and-list, so a `cd` failure short-circuits and counts as writer failure (`set -e` is ignored inside an `if` condition).
  - (LOW) §3.3 `count` regex is now `^(0|[1-9][0-9]{0,8})$` (chosen over `10#` forcing), so a leading-zero value can never reach `$((prior + 1))` as octal. It resets as before; NI-07 adds `08`/`09`/`007` cases with unchanged reset semantics.
  - Delta 3a (round 2 second review, agy LOW): §3.3 now states that the prior `first_seen` and `count` are kept only as a pair (both present and both matching their regexes), and otherwise both reset together, matching what NI-07 already asserts.
  - Classification: clarifying (no new behaviour beyond deltas 1 and 2). Startup-gap check: yes, these belonged in the initial TD. Affected sign-offs: the S1 code was already built and opened as PR #2587 (head `21b4a1b35`), which was bounced only so these design docs could ship separately; it is held on local branch `worker-2542-install-completeness-261208080501-1512213` and will be re-adopted after this docs PR merges. That code predates delta 3, so every sign-off recorded against `21b4a1b35` is an orphaned approval for the delta-3 changes. The re-adopted S1 code PR must bring `bin/hos-cron` (the §2 `<GEN>` `event` rejection in both forms, the §2 step 3 `cd … &&` chain, the §3.3 `count` regex), `.claude/agents/overseer.md` (§4.1 `:428`/`:429` text), `bootstrap/overseer-cron-prompt.md` (§4.2 Edit 1) and the tests (NI-07, NI-10, AF-03) into line with delta 3, and then be re-reviewed against it by the full required reviewer set and second review. The architect's S1 design approval stands, and the architect is notified of the §4.1/§4.2 text.
- **Post-approval delta 4 (2026-12-08, overseer bounce of #2588; agy second review, MEDIUM):** §4.2 Edit 2, the text appended to `bootstrap/overseer-cron-prompt.md` Step 1, omitted the `verdict=skipped-held` carve-out. Verified against the text: it routed every `reason=not-installed` line at MEDIUM or above, or of unknown tier, to `needs-human` and HUMAN_REQUIRED. That contradicts AD-2a (ADR-2542 §9), TD-ESC-1, §3.4 and §4.1, and it would have re-posted on held PRs every cycle. Step 1 (`:52`) has no skipped-held text of its own to fall back on.
  - Edit 2 is rewritten in check order. First it reads the `verdict`. `skipped-held` posts nothing, changes no label and ends handling. Only `verdict=pending` reaches the tier rule. It also now restates three §4.1 points it was missing: the tier sources are read from the main checkout; a head that already has the verdict is de-duplicated while the label apply is still retried; and the LOW branch falls through to MEDIUM or above when `pr_review.sh` is absent, fails or refuses. Its label-failure wording now matches §4.1's executive-summary text. Edit 2's placement is now unambiguous: at the end of the paragraph, after Edit 1's last sentence, since Edit 1 had made the "sentence edited above" two sentences. A precedence note says §4.1 governs if the two texts ever disagree.
  - Other §4.1/§4.2 disagreements found in the scan: the three omissions above, all fixed. Edit 1 is unchanged. It admits only a line "proven LOW under `overseer.md` step 4a", and step 4a tiers only `verdict=pending` lines, so a skipped-held line can never continue. Edit 1's NI-10 needles are therefore unchanged.
  - NI-10 gains static and captured-stdin needles for the skipped-held sentence and the `verdict=pending` LOW sentence, plus an ordering assertion that the skipped-held needle comes before the pending tier rule and the human-routing sentence. NI-09 is unchanged and still matches: it asserts the §3.4 rendering (`verdict=skipped-held reason=not-installed`), which delta 4 does not touch.
  - Classification: clarifying. It brings the cron-prompt text into line with the already-approved AD-2a and §4.1, and adds no new behaviour or approval path. It narrows Edit 2, so the result is more fail-closed. Startup-gap check: yes. This belonged in the initial TD and should have been carried in delta 3's §4.2 rewrite. Affected sign-offs: the S1 code on local branch `worker-2542-install-completeness-261208080501-1512213` (`21b4a1b35`) predates delta 4. Every sign-off recorded against it is an orphaned approval for `bootstrap/overseer-cron-prompt.md` Step 1 and NI-10. When re-adopted, that code must apply §4.2 Edit 2 as rewritten here and the new NI-10 needles, in addition to delta 3, and then be re-reviewed by the full required reviewer set and second review. `bin/hos-cron`, `.claude/agents/overseer.md` and the other tests are unaffected by delta 4. The architect's S1 design approval stands, and the architect is notified of the Edit 2 text.
- **Post-approval delta 5 (2026-12-08, overseer bounce 2 of #2591; agy second review, MEDIUM):** §4.1's LOW-tier check (c) named the file `pr<N>-<H>-raise.json` but left `<H>`'s format unspecified. The not-installed line carries `head=-`, so `<H>` cannot come from the line. Verified against the code: the runner writes raise records only through `write_raise` → `_raise_path` (`scripts/automation/lib/overseer_second_review.py:241-242`, `pr{pr}-{head}-raise.json`), and `write_raise` rejects any head that is not 40 lowercase hex characters (`_HEX40`, `:98`, checked at `:543`). An overseer that used an abbreviated SHA would find no raise file and could treat a raised PR as LOW. That is fail-open.
  - §4.1 now defines `<H>` as the PR's current head commit, written as the full 40-character lowercase hexadecimal SHA (from the PR's `head.sha` or `git rev-parse`), never abbreviated and never taken from the line. If `<H>` is not in that form, the PR is not LOW and is treated as MEDIUM or above. `<H>` still feeds (a) and (b).
  - Check (c) no longer depends on `<H>`. Any file matching `pr<N>-*-raise.json` in the main checkout's `records/` directory (a raise on any head of the PR) makes the PR MEDIUM or above. An absent directory means no raise exists; any other listing error fails (c). This was chosen over an exact-name check because it is simpler and stays fail-closed even if the head is mis-resolved. It is stricter than `compute_tier`, which reads only the current head's raise; §4.3 records the difference.
  - §4.2 Edit 2 carries the same definitions ("any raise record for the PR on any head"; the head as the full 40-character SHA). Its precedence note is unchanged. NI-10 gains static needles in `overseer.md` CORE and needles in Step 1 and the captured stdin, plus the absence of the old `pr<N>-<H>-raise.json` text.
  - Classification: clarifying and narrowing. It is more fail-closed and adds no new approval path: a PR can only lose the LOW branch, never gain it. Startup-gap check: yes. The head format belonged in the initial §4.1, because the line had carried `head=-` since delta 2. Affected sign-offs: the S1 code on local branch `worker-2542-install-completeness-261208080501-1512213` (`21b4a1b35`) predates delta 5. Every sign-off recorded against it is an orphaned approval for the `.claude/agents/overseer.md` step 4a not-installed bullet, `bootstrap/overseer-cron-prompt.md` Step 1 Edit 2 and NI-10. When re-adopted, that code must apply the new §4.1 text, §4.2 Edit 2 and the NI-10 needles, in addition to deltas 3 and 4, and then be re-reviewed by the full required reviewer set and second review. `bin/hos-cron` and the other tests are unaffected by delta 5. The architect's S1 design approval stands, and the architect is notified of the §4.1 and Edit 2 text.
