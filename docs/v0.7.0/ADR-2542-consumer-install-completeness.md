# ADR-2542: Consumer install completeness

**Status:** Accepted for S1. ESC-1 must be answered by a human before S2 merges. ARCH-ESC-2 is a notice and does not block anything.
**Date:** 2026-12-08. **Author:** architect (autonomous worker cycle, no human present).
**Input:** `docs/v0.7.0/REQUIREMENTS-2542-consumer-install-completeness.md` (pm-agent). Tree read at `d839f7c6e`.
**Binds:** `technical-design`, `coder`, `code-reviewer` and the reviewers for every #2542 slice.

---

## 1. Findings: confirmed, corrected, added

| # | Ruling |
|---|---|
| F1-F4, F6-F12 | **Confirmed** against the tree. F4's skip is at `bin/hos-cron:2839-2845`. |
| F5 | **Confirmed, and it is wider than stated.** `_audit()` (`bin/hos-cron:499-509`) runs `scripts.automation.lib.cycle_log` through the isolated runner `bin/lib/pymod_runner.py`. The runner serves only files that are **tracked at the `origin/main` anchor** and exits 78 on anything else. `2>/dev/null \|\| true` then swallows that exit. A consumer therefore loses audit events in two cases: the file is absent, or it is present on disk but not yet committed to the consumer's `main`. The second case is the normal state between an upgrade and its merge. A durable record cannot depend on any repo file. |
| F13 (new) | **A consumer overseer stalls silently today. It does not approve.** `overseer.md:416` treats "no block at all" as `pending`, and `:428` ends handling for a pending PR. So a consumer overseer never approves a PR, and it never escalates one either. A PR at any tier sits with no signal. REQ-3 is needed to make that stall visible. It is not needed to stop unreviewed approvals. |
| F14 (new) | `_osr_apply_label` (`hos-cron:2630`) applies `needs-human` through `bootstrap/edit_issue.sh`, which is not shipped (F9). Until S2 ships it, a consumer cannot apply the label from either the launcher or the model. S1 must not count on the label landing (see §5). |
| F15 (new) | `scripts/oversight/lib/audit_log.py` ships through the `scripts/oversight/` rsync and has a stdlib-only `write [root]` CLI that reads its event from stdin. It is the writer `cycle_log` itself delegates to, so it produces identical records. |
| F16 (new) | `protected_surfaces.txt` **ships to consumers** (it is in `framework_consumer_files.txt`). It is the **only** list read by `require_human_approval.py` and `gen_codeowners.sh`. Consumers cannot extend it: the upgrade overwrites it with an unconditional `cp`. Any protection ESC-1 adds therefore applies to the HOS repo and to every consumer at once. |
| F17 (new) | `scripts/__init__.py` and `scripts/automation{,/lib}/__init__.py` exist. The runner tolerates namespace directories, but plain `python3 -m` callers in the wrappers expect normal packages, so the `__init__.py` files must ship as well (REQ-1.1). |
| F18 (new) | `_OSR_LINE_RE` (`hos-cron:2585`) already accepts `reason=not-installed`, so the block validator does not change. |

## 2. AD-1: Durable `osr-not-installed` record (REQ-3.1, 3.2, 3.6)

Three layers, each independent of the layer before it:

1. **`_audit` fallback writer, for every event.** If `scripts/automation/lib/cycle_log.py` is absent, or the runner refuses it, `_audit` writes the event through the isolated runner with `scripts.oversight.lib.audit_log write "$REPO_ROOT"`. The record has the fields `cycle_log` writes: `event`, `role`, `timestamp`, plus the kv pairs. Build the JSON with `python3 -I -c` and `json.dumps` over argv: stdlib only, no repo import, and no hand-rolled JSON in bash. If both writers fail, keep the existing one-time `WARN: audit event … dropped` line, and widen it to cover a refusal of either writer. This fixes F5 for all events, not only the new one.
2. **State-dir record, which depends on no repo file.** Path: `$_HOS_DIR/osr-not-installed/$PROJECT`, with the directory at mode 700. Write the file atomically (tmp then `mv`) as key=value lines: `first_seen=`, `last_seen=`, `count=`, `cycle_id=`, `missing=<comma list>`, `prs=<#N list>`. The record describes the **current condition**: rewrite it on every affected cycle, and delete it on the first cycle in which the runner is complete. The audit event (layer 1) carries the history. This mirrors `_OSR_STATE/phase-aborts`.
3. **WARN on stderr**, which is the cron log: `WARN: osr phase NOT INSTALLED — missing <files>; N actionable PR(s) will be routed to a human`. It replaces the current informational line.

**Event names:** `cycle-osr-not-installed` (`missing=… prs=…`) and `cycle-branch-reap-not-installed` (`role=… site=…`). Both follow the `cycle-*` naming. The reap case (F6) uses layers 1 and 3 only. It fires once per cycle, and only when a reap site would otherwise have run, meaning its mode is not `off`. No state file is needed, because a skipped reap does not block any PR.

**Runner completeness check:** all three files must be present (`scripts/automation/lib/overseer_second_review.py`, `scripts/automation/pr_review_cli.py`, `bin/lib/osr_phase.py`). Today only the first is checked. Presence on disk is enough to decide **not-installed**. A file that is present but untracked keeps its current route: the runner refuses it, which becomes a phase-error, and three phase-errors apply `needs-human`. That route is already loud.

## 3. AD-2: Context marker and overseer rule (REQ-3.3-3.5)

- When the runner is not installed, hos-cron renders the block in **pure bash**, as `_osr_phase_error_block` does today: one line per actionable PR with `verdict=pending reason=not-installed`, everything else `-`, and `label=-`. Parametrise the existing function by reason. Do not add a second renderer. It must not call `osr_phase.py`, which is one of the files that may be missing.
- `overseer.md` (CORE, near :416) and `overseer-cron-prompt.md` gain one rule. `reason=not-installed` means the second review is **not installed**, which is distinct from `phase-error`. At MEDIUM or above, the overseer takes the HUMAN_REQUIRED path with the reason `second review not installed`, applies `needs-human` and never approves. **If the tier cannot be established, treat it as MEDIUM or above (fail closed).** Below MEDIUM, the PR follows the `not-required` path.
- **Correctness condition for the LOW branch.** For a consumer, this branch is a **loosening relative to today**, where no block means pending and nothing is approved (F13). It is allowed only where the tier comes from the same source the runner's tier computation reads. The TD must name that source and cite it. The model's own reading of the diff is not enough. If `pr_review.sh`'s G1c refuses a LOW approval without an OSR record, that mechanical refusal stands, and the text must not tell the model to work around it.
- If `needs-human` cannot be applied (F14), the HUMAN_REQUIRED verdict must say so in its executive summary. The state record and WARN from AD-1 remain the operator's signal.

## 4. AD-3: Ship-set mechanism (REQ-1)

- **List each file individually in `framework_consumer_files.txt`. No directory or glob mechanism.** Reasons: (a) the installer copy loop and `enumerate_framework_files` (`hos_install.sh:2305`) both already read this one list, so `.hos-manifest` follows with no installer change; (b) a glob would ship framework-dev modules such as `dimension_*`, `self_review_source`, `multi_customer` and `observability`, which A1 withholds; (c) the prune logic (`--prune`) needs an exact per-file inventory.
- **The closure is checked by a test, not generated at install time.** Roots are every file the list ships: `bin/*`, `bootstrap/*.sh`, and `*.py`, together with shipped agent text and cron prompts. Edges are:
  - `from scripts.X import` and `import scripts.X`, with each imported name resolved to a module where it is one;
  - `-m scripts.X`, `scripts.X` passed as an argument to `${_HOS_PYMOD[@]}`, and `importlib` string or by-path loads;
  - `$SCRIPT_DIR/…`, `$_HOS_CRON_DIR/lib/…`, and literal `bootstrap/…`, `scripts/…` and `bin/…` paths in shell.

  Every node must be shipped, be under `scripts/oversight/` (rsync), or be named in the REQ-2 allowlist. The test fails with a "pattern drift" error on any `scripts.` or `$SCRIPT_DIR` token it cannot classify.
- **Withheld files are recorded in a machine-readable form.** Add a section to `framework_consumer_files.txt` with lines of the form `# withheld: <path-or-glob> — <reason>`. The test enforces an **exhaustive partition**: every tracked file under `scripts/automation/` and `bootstrap/` is either listed, matched by a `withheld:` line, or installed by the hard-coded `bootstrap/` block (`hos_install.sh:1902-1910`). A new file that is in none of these fails the test, so the withheld set cannot drift silently.
- **A missing list source becomes an install failure (F7).** S2 changes the `warn … skipping` at `hos_install.sh:1926` to `fail`. The list and its sources come from the same release, so a missing source means a broken release.
- New `bootstrap/` files go in the list, never into new hard-coded installer lines. Moving the five existing hard-coded files into the list is optional and out of scope.

## 5. AD-4: Completeness test (REQ-2)

- **A shared extractor module**, `tests/framework/_install_refs.py`, is used by the closure test (AD-3) and both completeness tiers. It works in three stages (amended 2026-12-08, see §10):
  1. **Capture the whole delimiter-bounded token.** Regex: ``(?<![\w./$-])(?:\./)?((?:bootstrap|scripts|bin)/[^\s`'"()\[\]>,;:|—–?!]*)``. The token is group 1. The optional `./` is matched but is not part of the token, so `./bootstrap/x.sh` yields `bootstrap/x.sh` (amended 2026-12-08, round 2). The token runs until whitespace or one of `` ` ' " ( ) [ ] > , ; : | — – ? ! ``. The characters `*`, `<`, `{`, `}`, `…`, `$` and a trailing `/` are **inside** the token, so stage 3 can see them. The lookbehind applies at the start of the whole match, including any `./`. It drops `$SCRIPT_DIR/…`, `../bin/…`, sub-paths such as `tests/framework/scripts/…` and `a/./bin/…`, and URL tails (`github.com/…/bin/x`). A leading Markdown emphasis run (`*` or `**`) is not in the lookbehind class, so `**bootstrap/x.sh**` still matches at `b`.
  2. **Normalise.** In this order:
     - (a) Strip trailing `.` characters. This handles sentence-final full stops and a `...` ellipsis.
     - (b) **Trailing `*` run (round 2).** This applies only if the token ends in a run of one or more `*` and the character before that run is neither `/` nor `*`. Let `cand` be the token with that run removed and then trailing `.` characters stripped again.
       - If the source character immediately before the whole match (before any `./`) is `*`, the run is closing Markdown emphasis. The token becomes `cand`, and it continues to stage 3.
       - Otherwise, the meaning is ambiguous (a glob, or emphasis that opened earlier in the sentence). If `cand` would be kept under stage 3, the token is a **pattern drift** failure. Never keep it and never drop it silently. If `cand` would not be kept (for example `bin/hos-` from `bin/hos-*`), discard it as a glob.

     A `*` run directly after `/` (`scripts/oversight/**`) is left alone, so stage 3 discards it. Nothing else is stripped.
  3. **Classify. Each token gets exactly one outcome:**
     - **Discard** (directory, glob or template mention) if it ends in `/` or contains any of `*`, `<`, `{`, `}`, `…`, `$`.
     - **Keep** if it fully matches (`re.fullmatch`) `(?:bootstrap|scripts|bin)/[A-Za-z0-9_.\-/]*[A-Za-z0-9_]`.
     - **Otherwise, fail** with a "pattern drift" error naming the token and its source `file:line`. Never drop such a token silently. A silent drop is a false negative that would hide a missing file.

  A kept token whose last segment has no extension counts as a file only under `bin/`. **The extractor's unit tests must pin these cases:** `bin/lib/` (discard), `bin/hos-*` (discard), `bin/hos-{cron,trim}` (discard), `bin/<role>` (discard), `scripts/...` (discard), `run bin/hos-cron.` (keep `bin/hos-cron`), `` `bin/hos-cron` `` (keep), `bin/hos-cron:2839` (keep `bin/hos-cron`), `[x](scripts/a/b.py)` (keep `scripts/a/b.py`), `$SCRIPT_DIR/bin/x` (no token), `https://github.com/o/r/blob/main/bin/x` (no token), `bin/x=y` (pattern drift). Round 2 adds: `./bootstrap/pr_review.sh` (keep `bootstrap/pr_review.sh`), `../bin/x` (no token), `a/./bin/x` (no token), `**bootstrap/pr_review.sh**` (keep `bootstrap/pr_review.sh`), `*scripts/foo.py*` (keep `scripts/foo.py`), `**./bootstrap/x.sh**` (keep `bootstrap/x.sh`), `scripts/oversight/**` (discard), `**scripts/oversight/**` (discard), `bin/hos*` (pattern drift), `scripts/foo.py*` (pattern drift), `**run bin/hos-cron**` (pattern drift).
- **Two tiers, both in one module (A3):**
  - **Fast (inner loop, not `slow`).** Reads the source agent text with the PROJECT region stripped (using `regions.py`), plus the cron prompts. Resolves each reference against the *declared* ship set: the list, plus `scripts/oversight/**`, plus the hard-coded installer files and installer-generated files. It does not run an install and takes under 2 s.
  - **Authoritative (`@pytest.mark.slow`).** Satisfies REQ-2.1 exactly. It runs a scratch `--local` install from a module-scoped fixture, then extracts from the files as installed. It runs in the release step, and S4 runs it inside the #2137 smoke for all three scenarios. Install-driven tests are `slow` by convention (`test_pack_install.py`, `test_install_registry_data.py`). One scratch install takes about 5 s, but the inner loop must stay fast.
- **Allowlist:** `scripts/framework/install_completeness_allowlist.txt`. It sits under `scripts/framework/**`, which is protected, so adding an entry, and with it silencing the gate, needs human approval. That is intended. It is withheld from consumers by a `withheld:` line. Format: one entry per line, `<path>  # hos-only: <why> | referenced: <why the shipped text still names it>`. The test fails an entry if either part is empty, if the path ships, or if no shipped text references it (REQ-2.3).

## 6. AD-5: ESC-1, protecting `scripts/automation/**`

**This needs a human.** F16 means any option changes governance in the HOS repo as well as for every consumer. `scripts/automation/` received 47 commits since 2026-11-01, so option A would route a large share of HOS worker PRs to human approval. That is an operational burden, which is the human's call.

**Recommended default: B.** The architect confirms the PM's module list with two corrections. Add `lib/merge_config.py`, which supplies the tier thresholds `merge_authority` imports. Add `lib/codeowners.py` if the TD confirms that a merge-path module imports it. Leave out `lib/github.py`: it is transport, every automation module imports it, and protecting it alone captures most of option A's PR volume for little control gain. Its integrity is covered by the S3 audit and by the decision modules that call it. C is rejected, because manifest drift detection runs only at the next upgrade and does not block a merge.

**S1 does not depend on ESC-1.** S2 may be **built and reviewed** with ESC-1 open, but must not merge until it is answered. If the answer is A or B, S2 adds the globs to `protected_surfaces.txt` and regenerates CODEOWNERS with `gen_codeowners.sh`.

## 7. ARCH-ESC-2 (notice only, non-blocking)

AD-1's general fallback means consumer cycles start writing per-entry records under the consumer's `audit/log/` from S1 onward. Before, they wrote none. This is the surface the shipped contract already describes, and S2 would create it anyway by shipping `cycle_log`. REQ-3.1 (PM) already requires a consumer audit event. The architect classifies this as **no new retention surface** and proceeds. It is recorded here so the human sees it. If the human objects, the fallback narrows to the two `*-not-installed` events with no other change.

## 8. AD-6: Slicing

The PM's order is confirmed: S1 makes the failure loud, S2 ships the set and adds the completeness tests and docs, S3 adds the offline proof and the HOS-assumption audit, and S4 adds the v0.5.0 upgrade. Each slice is at most 15 files, and A2 holds: no release cut between S2 and S3. The S2a/S2b split is pre-authorised under the same A2 condition. S2 also absorbs the G1c part of AC-3 once `pr_review.sh` ships.

### S1 scope (exact)

| # | File | Change |
|---|---|---|
| 1 | `bin/hos-cron` | AD-1 layer 1: `_audit` fallback writer. Three-file runner check at :2839. AD-1 layers 2-3 for OSR. `_osr_phase_error_block` takes a reason, and renders `not-installed` with no helper. Reap-skip WARN and event at the three guarded `readopt.py` sites (:2036, :2081, :2092), only where the mode is not `off`. Clear the state record when the runner is complete. |
| 2 | `.claude/agents/overseer.md` | AD-2 rule beside :416, including fail-closed on unknown tier and the "label could not be applied" disclosure (protected). |
| 3 | `bootstrap/overseer-cron-prompt.md` | Same rule, worded to match (protected). |
| 4 | `scripts/automation/lib/cycle_log.py` | Docstring event list only: add the two new events. |
| 5 | `docs/CRON-SETUP.md` | :335: "skips silently" becomes the WARN and event behaviour. Add the `osr-not-installed` state record to the state-dir description. |
| 6 | `tests/automation/test_hos_cron_osr_not_installed.py` (new) | Scratch consumer clone with each of the three runner files removed in turn, one stub actionable MEDIUM PR. Asserts: the event is written through the fallback writer when `cycle_log.py` is absent; the state record exists, has mode 700 on the directory, is rewritten and then cleared; the WARN line is printed; the block carries `reason=not-installed` and passes `_osr_block_valid`; the injected prompt text contains the route-to-human rule. Also covers the reap-skip WARN and event, the `off` mode producing nothing, and the both-writers-fail case emitting the one-time drop WARN. |
| 7 | existing `tests/automation/test_hos_cron.py` / `test_osr_phase.py` | Only where they pin the old skip line or the `phase-error`-only renderer. |
| 8-9 | `docs/v0.7.0/TD-2542-S1.md`, this ADR | Design records. |

**Out of S1:** any `framework_consumer_files.txt` change, `pr_review.sh`/G1c, ESC-1, and all of REQ-1, 2, 4, 5 and 6 except the CRON-SETUP sentence that S1's own behaviour change makes false.

## 9. Rulings on TD-2542-S1 (2026-12-08): refines AD-2

The S1 TD record is `docs/v0.7.0/TD-2542-S1-osr-not-installed.md`, not `TD-2542-S1.md`.

- **AD-2a: held PRs (TD-ESC-1). Approved.** A PR in `_HOS_HELD_PRS` renders `verdict=skipped-held reason=not-installed`. This is the mapping `osr_phase.py render` already applies (`:701`), and the meaning `overseer.md:418` already gives `skipped-held` (post nothing, change no label). It stops a HUMAN_REQUIRED re-post every cycle. The reason field still says `not-installed`, so the marker is not lost. If a human removes the label without completing the install, the next cycle routes the PR again. That is correct.
- **AD-2b: tier source for the LOW branch.** The source is the runner's `compute_tier` inputs, `max(classifier tier_floor, AI-Risk trailers over merge-base..head, raise)`. The overseer must evaluate them **from the main checkout** (`tools_root`), never from the PR head. Otherwise a PR could edit `change_classifier.py` and declare itself LOW. Any raise file present means MEDIUM or above. Any error or absent input also means MEDIUM or above.
- **AD-2c: refused approval falls through.** On the LOW branch, if `pr_review.sh` is absent, fails, or refuses the approval (G1c or any other gate), that head is handled as MEDIUM or above for the cycle, with no retry. Without this rule the LOW branch could loop silently. That loop is the same failure REQ-3 exists to remove.
- **TD-ESC-2. Approved.** Record parity with `cycle_log`'s hard-coded `role: "worker"` is correct for S1, and the new events pass `role=$ROLE` explicitly. Condition: the worker files a follow-up issue to fix `cycle_log`'s role field (and the fallback with it) before the S1 PR opens, and links it from the PR.
- **TD-ESC-3. Approved.** A consumer worker without `readopt.py` has lost real function (`reap-landed`), so a WARN on every non-idle cycle is accurate, not noise. It ends when S2 ships `readopt.py`, and A2 means no release ships that gap. Treating `HOS_BRANCH_COUNTS=0` as branch-counts' `off` is correct.

## 10. Amendments

- **2026-12-08: AD-4 extractor, from the cross-vendor second review of the design-docs PR (agy, HIGH, verified by the worker).** **Defect:** the original single regex, `(?<![\w./$-])((?:bootstrap|scripts|bin)/[A-Za-z0-9_.\-/]*[A-Za-z0-9_])`, had to end on `[A-Za-z0-9_]`, so every match stopped before a trailing `/` or a glob or template metacharacter. `bin/lib/` was extracted as `bin/lib`, and both `bin/hos-*` and `bin/hos-{cron,trim}` as `bin/hos`. The discard rule could never fire, and directory, glob and template mentions became false-positive file paths that REQ-2 would fail on. **Change:** AD-4 now captures the whole delimiter-bounded token first and then classifies it (discard, keep or pattern drift). The old regex survives only as the `fullmatch` validator in the keep step. **Rejected alternative:** a negative lookahead after the final character. With `(?![/*<{…\w.-])`, backtracking leaves no match at all for `run bin/hos-cron.`, so a sentence-final path silently disappears (a false negative that hides a missing file). Removing `.` and `-` from the lookahead fixes that but brings the defect back: `bin/hos-*` matches `bin/hos` again. Both behaviours were confirmed by test, and no lookahead variant avoids both. **Startup-gap / affected sign-offs:** this was caught in the ADR's own design PR, before anything was built against AD-4. The extractor is S2 work, and TD-2542-S1 neither uses nor restates the regex. No design or code sign-off is orphaned, and existing sign-offs stand. Only the ADR's review on this PR must re-check §5.
- **2026-12-08 (round 2): AD-4 extractor, from round 2 of the design-docs PR's second review (agy, MEDIUM, verified by the worker) against the ADR at `2b1200d04`.** Both defects broke AD-4's own rule that no token may disappear silently.
  - **Defect 1:** the lookbehind rejected the `/` of a leading `./`, so `./scripts/capture_prompt.sh` and `./bootstrap/x.sh` produced no token at all (a silent false negative). **Change:** stage 1 now allows an optional `./` before the prefix, outside the captured group, and the lookbehind applies before it. `../bin/x` and `a/./bin/x` still produce no token.
  - **Defect 2:** `*` was inside the token, so un-backticked emphasis (`**bootstrap/pr_review.sh**`, `*scripts/foo.py*`) kept its closing `*` run and was discarded as a glob (a silent drop). **Change:** stage 2(b) handles a trailing `*` run that is not directly after `/`.
    - When the match is immediately preceded by `*`, the run is emphasis and is stripped.
    - Otherwise the token is pattern drift if what remains would be kept, and a glob discard if it would not.
    - `scripts/oversight/**` stays a discard.

    The coordinator offered two options: strip every trailing `*` run that does not follow `/`, or make any trailing `*` after an extension pattern drift. Neither was taken alone. Stripping alone would turn the glob `bin/hos*` into a false file `bin/hos`. The drift rule alone would still silently discard emphasis around a `bin/` file, which has no extension (`**run bin/hos-cron**`). The adopted rule strips the closing `*` only when the emphasis is balanced. In every other case where the path could be valid, it fails loudly; the author backticks the path to clear it. All pinned cases were confirmed by test.
  - **Startup-gap / affected sign-offs:** as in the first bullet. Nothing has been built against AD-4, and TD-2542-S1 does not restate it, so only the ADR's review on this PR re-checks §5.
