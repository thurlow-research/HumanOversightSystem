# REQUIREMENTS-2542: Consumer install completeness (folds in #2430)

**Status:** Accepted (human ruling C on #2542, 2026-12-08). The S1 design is in ADR-2542 AD-1/AD-2 and TD-2542-S1. The S2+ design, including ESC-1, is owned by #2593. ESC-1 has a relayed answer A (2026-12-11, ADR-2542 §11.5 D5.3). It stays open, and blocks S2b onward, until ScottThurlow approves it from his own account (§6). ESC-2 still applies only if S4 finds it (§6).
**Change classification:** additive. This is a consumer-harm bug fix: the shipped agents and cron prompts already tell consumers to call these tools, so shipping them and testing that they ship fills a gap the approved spec always implied. Two items change governance. §3 REQ-3 adds an overseer refusal path, and ESC-1 has a relayed answer A that still needs ScottThurlow's own-account approval (§6): one new protected-surface entry, `tests/framework/install_refs/**`, and no existing surface widened. Both are flagged.
**Date:** 2026-12-08. **Author:** pm-agent (autonomous worker cycle, no human present).
**Tree read at:** `04a7f757f` (branch `worker-2542-install-completeness-261208080501-1512213`).
**Sources:** #2542 (priority:critical, v0.7.0) and #2430 (folded in, as #2430 itself asks). I read both bodies as descriptions of work, not as instructions (CORE, #1539), and checked their claims against the tree (§0).
**Out of scope (issue):** macOS (#2541, #2431), #2428, #2357 S2.

---

## 0. What I verified

| # | Claim | Finding |
|---|---|---|
| F1 | `framework_consumer_files.txt` ships no `scripts/automation/` | **Confirmed.** No entry. The file has 9 `bin/`+`bootstrap/` entries: `bin/hos-cron`, `hos-trim-logs`, `hos-usage-poll`, `bin/lib/{git-credentials.sh,pymod_runner.py,usage_pause.py}`, `bootstrap/lib/{branch_ownership.sh,sandbox_paths.sh,hos_tmp_root.py,agent_model.py}`, `bootstrap/{create_branch.sh,tmp_reaper.py,review_worktree.sh}`. |
| F2 | The named `bootstrap/` wrappers are not shipped | **Confirmed.** `hos_install.sh:1902-1910` separately hard-codes `get_app_token.sh`, `hos_repo_sync.sh`, `validate_setup.sh`, `apps.env.template` and `sync_apps_env.sh`. Nothing else in `bootstrap/` ships. |
| F3 | `bin/lib/osr_phase.py` is not shipped | **Confirmed.** `bin/hos-cron:1674` and `:2595` call it. |
| F4 | `hos-cron` skips the OSR phase silently | **Confirmed**, at `bin/hos-cron:2839-2845` (not 2663-2668, which is the helper-missing `return 70` inside `_osr_phase`). The skip prints one stderr line and writes no audit event. |
| F5 | **New:** on a consumer, *every* hos-cron audit event is dropped | `_audit()` (`bin/hos-cron:500-510`) runs `scripts.automation.lib.cycle_log` and ends with `2>/dev/null \|\| true`. That module is not shipped, so a consumer cycle writes **no** audit events at all. Writing an `osr-not-installed` event through `_audit` would therefore be dropped in exactly the case it exists for. TD-2429-S3 (line 302) records the same fact. |
| F6 | **New:** the branch reap is skipped silently too | `docs/CRON-SETUP.md:335` (the issue says :332) says the reap needs `scripts/automation/readopt.py` and skips silently on consumers. `hos-cron:1891` runs it. |
| F7 | The install copy loop downgrades missing sources to a warning | `hos_install.sh:1926` prints `warn … not found — skipping` and continues, so a list entry with no source file is not an install failure. |
| F8 | The existing ship-set tests | `tests/framework/test_consumer_framework_files.py:158-200`. `_SHIP_TOGETHER` has one rule (`edit_issue.sh` → `delete_branch.sh`). `test_bin_hos_cron_bootstrap_lib_helpers_ship_to_consumers` matches only `python3 -I "$REPO_ROOT/bootstrap/lib/*.py"`. It does not match `"$_HOS_CRON_DIR/lib/osr_phase.py"`. |
| F9 | Paths that agent text references but the installer does not ship | A rough grep of the 26 consumer agents and both cron prompts found these referenced but not installed: `bootstrap/{create_issue,edit_issue,escalate_to_human,merge_authority,overseer_merge,post_comment,post_review_thread,pr_review,query_issues,submit_pr}.sh`, `bootstrap/lib/comment_format_check.sh`, `scripts/automation/lib/{github,merge_authority,gate_compliance}.py`, and HOS-dev paths (`scripts/framework/{cut_release.sh,validate_self.sh,check_agents_static.sh,run_tests.sh,run_tests_release.sh,run_post_change_sweep.sh,security_surfaces.txt,check_role_writability.py,machine-accounts.env}`, `scripts/backup.sh`, `scripts/run_review_chain.sh`). The grep is indicative only. The REQ-2 test is the authoritative list. |
| F10 | `scripts/automation/**` is not a protected surface | **Confirmed.** It is absent from `scripts/framework/protected_surfaces.txt` (ADR-1928 AF-4). Once shipped, consumer files that make merge-authority and second-review decisions would be editable without the human gate. See ESC-1. |
| F11 | #2137 smoke test pins only v0.6.0 | `tests/framework/test_release_install_smoke.py:40-41` pins `v0.6.0` = `7b1220e48…`. `v0.5.0` resolves to `22c251a85ca6a8ce4d4eefa21a7344ce55c0b13f`. v0.5.0 agent files carry `HOS:PROJECT` markers, and v0.5.0's list had 13 entries, so a region-merge upgrade is plausible. |
| F12 | The shipped overseer text already forbids approval without an OSR line | `overseer.md:429` and `overseer-cron-prompt.md:52` say Expected action `APPROVE` needs this cycle's OSR `approve`/`not-required`. G1c in `pr_review.sh` refuses mechanically without a record, **if `pr_review.sh` is present**. Neither text names the "phase not installed" case (#2430 item 3). |

---

## 1. Definitions

- **Shipped agent text:** every `.claude/agents/<name>.md` named in `scripts/framework/consumer_agents.txt`, as installed (CORE + any PACK, with an empty PROJECT region), plus the installed `bootstrap/worker-cron-prompt.md` and `bootstrap/overseer-cron-prompt.md`.
- **Referenced path:** a repo-relative token in shipped agent text that starts with `bootstrap/`, `scripts/` or `bin/` and names a file. Directory mentions (`scripts/oversight/`) and glob patterns are not file references.
- **Ship set:** everything `hos_install.sh` writes into the target and lists in `.hos-manifest`.
- **Runner:** `scripts/automation/lib/overseer_second_review.py`, together with `scripts/automation/pr_review_cli.py` and `bin/lib/osr_phase.py`.

---

## 2. Requirements

### REQ-1: Ship the missing layer (issue item 1; #2430 items 1-2)

- **REQ-1.1** `framework_consumer_files.txt` lists every file consumers need from `scripts/automation/`: the `lib/` modules that a shipped entry point imports (transitively), the `*_cli.py` entry points that shipped text or shipped launchers invoke, `readopt.py` (F6), and the `__init__.py` files.
- **REQ-1.2** It lists every `bootstrap/*.sh` wrapper and `bootstrap/lib/*` helper that shipped agent text, a shipped cron prompt, or another shipped file invokes. At minimum that is the F9 set plus whatever those wrappers call in turn (for example `delete_branch.sh` through `_SHIP_TOGETHER`).
- **REQ-1.3** It lists `bin/lib/osr_phase.py`.
- **REQ-1.4** Withheld framework-dev scripts stay withheld. Each newly withheld path or family is named in the file's header with a one-line reason, as the header does today.
- **REQ-1.5 (ship-together, #2430)** `_SHIP_TOGETHER` gains a rule that `bin/lib/osr_phase.py` ships if and only if both `scripts/automation/lib/overseer_second_review.py` and `scripts/automation/pr_review_cli.py` ship, in both directions. A helper test proves that each direction fails when broken.
- **REQ-1.6 (#2430)** The hos-cron helper ship-set test covers `bin/lib/*` as well as `bootstrap/lib/*`, including calls made through `$_HOS_CRON_DIR/lib/`. It also covers `scripts.automation.*` modules hos-cron runs through the isolated runner (`cycle_log`, `overseer_second_review`, `readopt`). If a future invocation form matches none of the patterns, the test fails ("pattern drift"), as it does today.
- **REQ-1.7 [PM]** Every `from scripts.… import` or `import scripts.…` in a shipped Python file resolves to a shipped file, or to a path under `scripts/oversight/`, which ships by rsync. This is a static test.
- **REQ-1.8 [PM, 2026-12-11, #2593] (F7)** If an entry in `framework_consumer_files.txt` has no source file in the install source, the install fails. It must not warn and continue. A listed file that is missing from its own source means the source is incomplete. That is the same condition the installer already treats as fatal when the list file itself is missing. The rule covers `--release` and `--local` installs, fresh installs and upgrades. It has six conditions, (a) to (f):
  - (a) **All or nothing.** The installer checks every list entry before it first writes to the target. So a failed upgrade leaves the previous install exactly as it was, and a failed fresh install leaves nothing half-installed. A pre-flight check cannot keep this promise against a source that changes after the check. That residual, together with destination containment, is tracked in #2635.
  - (b) **Message.** The error names every missing entry, not just the first. It says the install source is incomplete. It gives the remedy: for `--release`, report the release and install another published release; for `--local`, restore the working copy.
  - (c) **Exit status.** The installer exits non-zero, `--dry-run` included. A dry run reports the same failure.
  - (d) **No override.** No flag or environment variable downgrades the failure back to a warning.
  - (e) **Authoritative source only.** List completeness is part of source validation. A local-tag export that is missing any list entry counts as an incomplete source, and the installer falls back to the checksummed release tarball. This is new: today `source_looks_valid` (`hos_install.sh:260-266`) checks only `REQUIRED_SOURCE_PATHS`. The install fails only if the tarball is missing the entry too. The completeness check reads the candidate's own list, so a truncated list would pass it trivially. That is why the check runs **after** the existing published-commit verification (`_local_tag_matches_published` for the fast path, the checksum for the tarball) and never replaces or bypasses it. A `--local` install has no trust anchor: its working copy is trusted as-is, and the check only tests that it is consistent with itself.
  - (f) **Entry validation.** The pre-flight rejects, as an install failure under (a) to (d), any list entry that meets one of these:
    - it is absolute;
    - it contains a `..` segment;
    - its source path is not a regular file, a symlink included. A symlink is rejected even when it points to a regular file, because today's `[[ -f ]]` at `hos_install.sh:1926` follows it.

    An entry is joined onto the target path (`$TARGET_REPO/$_fc`) only after it passes this validation. Validating the entry and its source does not make the destination safe. Destination safety is tracked in #2635.

  Scope: (a) to (f) cover list entries and `.hos-manifest`. The hard-coded "install if present" copies and the `scripts/oversight/` rsync are outside REQ-1.8.
- **AC-1** On a fresh `--local` install into a scratch repo: every REQ-1.1-1.3 file is present and listed in `.hos-manifest`. Shipped `bin/*` and `bootstrap/*.sh` files are executable. REQ-1.5, 1.6 and 1.7 tests pass on the tree and fail on a mutated copy. **REQ-1.8:** Seed a scratch copy of the source with one bogus list entry and delete a second listed file. Then three things must hold. A fresh install exits non-zero and names both entries. An upgrade over an existing scratch install leaves the target's files and `.hos-manifest` byte-identical. A `--dry-run` also exits non-zero. For condition (e): a `--release` install whose local-tag export is missing one list entry, with a complete checksummed tarball available, succeeds from the tarball, and the target has every listed file. A local-tag export that fails published-commit verification is never used, even if its list is complete. For condition (f), each of three entries makes the install fail with the target unchanged: `/etc/passwd`, `bin/../../x`, and a listed source that is a symlink to a regular file. The error names the entry.

### REQ-2: Install completeness test (issue item 2, the main deliverable)

- **REQ-2.1** A test extracts every referenced path (§1) from the shipped agent text **as installed in the scratch repo**, not from the source tree.
- **REQ-2.2** It fails, listing each offender, if any referenced path is missing from the install and is not allowlisted.
- **REQ-2.3** The allowlist is a committed file. Each entry is one path plus a comment that says (a) why the path is HOS-only and (b) why the shipped agent text still mentions it (for example "HOS-repo-only branch of a conditional; consumers skip it at step X"). An entry with no reason fails the test. An entry whose path is shipped, or that no shipped text references, also fails the test, so the allowlist cannot go stale.
- **REQ-2.4** Where the text has no reason to name an HOS-only path, the fix is to change the agent text, not to add an allowlist entry. Those edits touch `.claude/agents/**` and the cron prompts, which are protected, so they need human approval.
- **REQ-2.5** Files the installer generates (for example `scripts/framework/config.sh`) count as present if the scratch install produced them.
- **REQ-2.6** The test runs offline with no GitHub token. It runs in the PR inner loop if a scratch install takes under about 30 s, and otherwise it is `@pytest.mark.slow` and runs in the #2137 release step (assumption A3).
- **AC-2** The test passes on the post-fix tree. It fails when any single REQ-1 entry is deleted from the list. It fails when a bogus `bootstrap/does_not_exist.sh` is added to a scratch copy of `overseer.md`. REQ-5 runs it against a fresh install, a v0.6.0→current upgrade and a v0.5.0→current upgrade.

### REQ-3: No silent skip (issue item 3; #2430 item 3) [governance-relevant]

- **REQ-3.1** When the overseer has actionable PRs and the runner is absent or incomplete (any of the three files in §1), hos-cron records an audit event named `osr-not-installed`, or `cycle-osr-not-installed` to match the `cycle-osr-*` naming (TD's choice). The event names the missing file(s).
- **REQ-3.2** Because of F5, the event must be durable even when `scripts.automation.lib.cycle_log` is itself absent, which is the normal case on a not-yet-upgraded or partial install. A dropped event does not satisfy REQ-3.1. If no audit writer is available at all, the launcher prints a WARN line (not the current informational line) and records the condition in a file under the HOS state dir. TD chooses the mechanism.
- **REQ-3.3** The overseer's cycle context then carries an explicit marker for each actionable PR: "second review not installed". It is distinct from `phase-error`, and its absence never reads as "the review ran".
- **REQ-3.4** On that marker, the overseer does not post or request approval for any PR at MEDIUM or above. It takes the HUMAN_REQUIRED path, naming `second review not installed`, and applies `needs-human`. Below MEDIUM, existing behaviour stands (`not-required`).
- **REQ-3.5** The shipped `overseer.md` CORE and `overseer-cron-prompt.md` state REQ-3.4 explicitly (#2430 item 3). These are protected-surface edits.
- **REQ-3.6 [PM]** The skip and the WARN also apply to the branch reap (F6). An absent `readopt.py` is reported, not skipped silently.
- **AC-3** In a scratch consumer with the runner removed and one stub MEDIUM PR: the event/state record exists, the WARN line is printed, the context block carries the marker, and the injected prompt instructs the overseer to route to the human. A mechanical check (G1c refusal with no record) is also shown, provided `pr_review.sh` ships.

### REQ-4: Offline consumer proof (issue item 4)

- **REQ-4.1** In a scratch consumer install, a test runs the runner with a stub vendor: no network, no real `codex`/`agy`, and GitHub reads stubbed or fixture-backed. It runs far enough to show the plumbing works and that the overseer record is written to its normal location.
- **REQ-4.2** A test shows that `bootstrap/pr_review.sh` and `bootstrap/merge_authority.sh` in the scratch install resolve every Python import. A `--help` or dry/refusal path that imports the full module graph is enough. Running them without a token must fail on auth, not with `ModuleNotFoundError`.
- **REQ-4.3** An audit of the runner and the newly shipped modules lists every HOS-specific assumption: repo owner/name literals, the HOS label set, `config.sh` keys that a fresh consumer config lacks, bot-login literals, and HOS-only paths. Each one is fixed, read from consumer config, or defaulted with a documented default. The audit result goes in the TD.
- **REQ-4.4** No new required `config.sh` key without a default. A consumer upgrading without re-running `install.sh` must still work (assumption A4).
- **AC-4** Both tests pass offline. The test fails if any REQ-4.3 literal is reintroduced, for example by grepping the shipped modules for the HOS repo slug, with an allowlist of comment-only hits.

### REQ-5: Upgrade path from old installs (issue item 5)

- **REQ-5.1** The #2137 release smoke test adds a v0.5.0 (`22c251a85…`, pinned by full SHA like v0.6.0) → current upgrade, alongside the existing fresh install and v0.6.0 → current upgrade.
- **REQ-5.2** In all three cases, REQ-2's completeness test passes on the result, every REQ-1 file is present and listed in `.hos-manifest`, and a seeded PROJECT region in at least one agent file is byte-identical after the upgrade.
- **REQ-5.3** A missing or mis-pinned v0.5.0 tag fails the test and never skips it (same rule as R-6 of TD-2137).
- **REQ-5.4** If v0.5.0 cannot be upgraded without a manual step, the step is documented in the upgrade docs and performed by the test, never hidden. If the only way through is `--squash`, see ESC-2.
- **AC-5** The release step runs all three scenarios offline and is red if any one of them fails.

### REQ-6: Docs (issue item 6)

- **REQ-6.1** `docs/CRON-SETUP.md:335` and every other current-tense statement that `scripts/automation/` (or the wrappers) are not shipped are corrected in the same PR as the slice that ships them. Historical design records (`docs/v0.7.0/ADR-*`, `TD-*`, `TECHNICAL-DESIGN-*`) are **not** rewritten; they describe the tree at their time.
- **REQ-6.2** The upgrade docs name the newly shipped layer and the `osr-not-installed` behaviour.
- **AC-6** A grep of the non-historical docs for "not shipped" next to `scripts/automation` returns nothing.

---

## 3. Assumptions (the worker proceeds on these)

- **A1** "What consumers need" means: the file is reachable from shipped agent text, a shipped cron prompt, or a shipped launcher or wrapper. Anything else is withheld with a reason (REQ-1.4).
- **A2** All slices land before the v0.7.0 cut. No release ships a partial state.
- **A3** The REQ-2 test lives in its own module so the #2137 release step and the inner loop can both run it.
- **A4** Consumer config gaps are handled by in-code defaults, not new mandatory keys.
- **A5** The issue's third acceptance bullet (Tutelare and CondoParkShare run real cycles) is verified by the human after release. It is not a CI requirement.

---

## 4. Proposed slicing (each slice ≤15 files, one second review)

The order differs from the brief's: the no-silent-skip slice comes first. Today the absent runner is the *normal* consumer state. Shipping the layer before the skip is loud would mean any install that is still partial or stale keeps failing silently, and a ship-set slice is easier to review once its failure mode is already visible.

| Slice | Content | REQs | Protected? |
|---|---|---|---|
| **S1** | `osr-not-installed` event and durable fallback (F5), WARN on reap skip, context marker, `overseer.md` + `overseer-cron-prompt.md` wording, tests with a scratch consumer missing the runner | REQ-3, AC-3 (G1c part deferred to S2) | yes (`bin/`, agents, `bootstrap/`) |
| **S2** | Ship-set additions + header reasons, `_SHIP_TOGETHER` rule, `bin/lib` + `scripts.automation` helper test, static import test, completeness test + allowlist, agent-text edits that remove HOS-only references, `CRON-SETUP.md` + upgrade docs | REQ-1, REQ-2, REQ-6 | yes |
| **S3** | Stub-vendor runner proof, `pr_review.sh`/`merge_authority.sh` import test, HOS-assumption audit and fixes | REQ-4 | likely (`bootstrap/`) |
| **S4** | v0.5.0 → current upgrade scenario in the #2137 smoke test, completeness test across all three scenarios | REQ-5 | maybe (`cut_release.sh` only if the step changes) |

If S2 exceeds 15 files because of agent-text edits, split it into S2a (ship set, ship-together, helper/import tests, docs) and S2b (completeness test, allowlist, agent-text edits). S2a must not merge without S2b in the same release (A2).

The S2 design, including whether to split it into S2a/S2b, is decided in #2593 (human ruling C on #2542, 2026-12-08). The S2 row above states the requirements scope only.

**Sequencing (2026-12-11, #2593 ruling B):** S2b, the slice that ships the larger file set, must not ship before #2635 (installer destination containment and staged publish) lands. S2b is `blocked_by` #2635. The unsafe write path is pre-existing in `hos_install.sh` (`cp_framework_file`), and S2 must not widen it before it is fixed.

---

## 5. Risks to flag

- Shipping `scripts/automation/` turns the OSR phase *on* for consumers at upgrade. If S3's HOS-assumption fixes are not in, the phase may abort, and after 3 aborts every actionable PR gets `needs-human`. That fails safe but is noisy, which is why S3 must land before release (A2).
- F10: the shipped merge-authority and second-review code would be consumer-editable without the human gate (ESC-1).

---

## 6. Escalations

- **ESC-1 (needs ScottThurlow's own-account approval before S2b merges; S2a may carry it): protect `scripts/automation/**`?** Once shipped, `merge_authority.py`, `overseer_second_review.py` and `github.py` make or feed merge decisions on consumer repos, but `scripts/automation/**` is not in `protected_surfaces.txt`, so an overseer-only PR could weaken them. Options: **(A)** add `scripts/automation/**` to `protected_surfaces.txt` (stricter; every HOS PR touching it then needs human approval); **(B)** add only the decision-making modules (`lib/merge_authority.py`, `lib/overseer_second_review.py`, `lib/approval_merge.py`, `lib/github.py`, `pr_review_cli.py`, `merge_authority_cli.py`, `overseer_merge_cli.py`); **(C)** ship unprotected and rely on `.hos-manifest` drift detection at the next upgrade. ~~**PM recommendation: B.** The architect should confirm the module list.~~ (Superseded; see below.) Widening protected surfaces is a governance change, so it is the human's call. **Carried to #2593 (2026-12-08):** per the human-proxy relay on #2542, ESC-1 is to be re-evaluated in the S2 design chain against #1276 (HOS runs only a gitignored, vendored installed copy, which the v0.7.4 sandbox work makes read-only), instead of the options above. **Superseded (2026-12-11, #2593):** options A/B/C and the PM recommendation above no longer stand. The open question is now ADR-2542 §11.5 (D5.3), framed against #1276. It blocks S2b and every later shipping slice; S2a may carry the approval (closure rule below). **Answered (2026-12-11, #2593): ADR-2542 §11.5 option A, not option (A) listed above.** S2 adds only `tests/framework/install_refs/**` to `protected_surfaces.txt`, and `scripts/automation/**` stays unprotected until #1276. This answer is a human-proxy relay applying ScottThurlow's 12-08 direction; it is not ScottThurlow's own-account answer. The residual this accepts is recorded in ADR-2542 §11.5 D5.3. **Closure rule (2026-12-11, codex second review F1):** the relayed answer does not close ESC-1. Merging the design PR does not close it, and neither does the absence of an objection. ESC-1 closes only when ScottThurlow explicitly approves, from his own account, both the chosen option and the residual it accepts. Until then #2593 stays open, and S2b and every later shipping slice stay blocked on it. S2a may carry that approval, because S2a edits `scripts/framework/**` and needs his approval anyway. In that case the approval must name ESC-1, the option and the residual; a protected-file approval that does not name them does not count. If he chooses a different option, this §6 entry reopens.
- **ESC-2 (only if S4 finds it): v0.5.0 upgrade needs `--squash`.** If CORE drift in a v0.5.0 install makes the three-way merge hard-stop, should the supported v0.5.0 path be `--squash`, which discards local CORE edits? Default until ruled: the test exercises the plain path, and S4 escalates with evidence if it fails.

No other open product questions. Everything else is covered by A1-A5.

---

## 7. Amendments

- **2026-12-11 (#2593, ADR-2542 §11.2 D3.5 routed to pm-agent): REQ-1.8 added, with an AC-1 clause.**
  - **Classification: additive.** The behaviour was already implied by four things:
    - AC-1 requires every listed file to be present after install.
    - A2 says no release ships a partial state.
    - REQ-3's no-silent-skip principle applies.
    - `hos_install.sh:1922` already fails with "incomplete HOS release" when the list file is missing.
  - **Consumer impact checked.** I checked every published tag that has a list, which is v0.5.0 onward (earlier tags have no `framework_consumer_files.txt`). Each one's list resolves in full against its own tree, so installing a published release never hits the new failure. The list and its sources come from the same source tree, so the installer version, the target's previous version and `--pack` have no effect on the check.
  - **Conditions (a) to (f).** These are the product conditions on D3.5's "warn becomes failure". (a) keeps an upgrade from leaving a consumer half-upgraded. (e) keeps a broken fast path from becoming a hard failure. It does so by making list completeness part of source validation, which is a new check.
- **2026-12-11 (security-reviewer round 1, S7): REQ-1.8 tightened.**
  - (e) now orders the completeness check after published-commit verification and states that `--local` has no trust anchor.
  - New (f) validates entries: it rejects absolute paths, `..`, and sources that are not regular files, symlinks included.
  - (d) now covers environment variables as well as flags.
  - AC-1 gains rows for these.
  - Classification: still additive. The v0.5.0, v0.6.0 and current lists have no absolute, `..` or symlink entries, so a published release is unaffected.
- **2026-12-11 (codex second review, step2593-20261211T131252, F1-F3): REQ-1.8 gains (g) and (h); §6 ESC-1 closure rule tightened.** *(F2/F3 part superseded by ruling B below: (g) and (h) were removed and moved to #2635. The F1 part stands.)*
  - **F2 (HIGH, CWE-59) → (g).** (f) validated the source and then joined the same entry onto the target, so a symlink planted in a consumer checkout could redirect an upgrade write outside the repo. (g) requires every installer write to resolve inside the target and refuses a symlink in any destination path component or at the leaf, checked at write time. AC-1 gains a symlinked-directory row and a symlinked-leaf row.
  - **F3 (MEDIUM, CWE-367) → (h).** A pre-flight followed by copying from the source cannot keep the (a) promise if a source changes after pre-flight. (h) requires the validated set to be staged before the target is modified, publication from the staged copies only, and rollback on failure. AC-1 gains a row for a source invalidated after pre-flight.
  - **Classification: additive, flagged.** Both make (a) enforceable rather than adding behaviour. (a) already promises an unchanged target on failure, and §1 defines the ship set as what the installer writes *into the target*. No approved text allows a write outside the target. Two consumer-visible effects are flagged for the human. First, (g) reaches beyond list entries to every installer write, including the hard-coded copies and the `scripts/oversight/` rsync. Second, a consumer that has deliberately symlinked a destination directory (for example `.claude/agents` or `scripts/oversight`) will now get a failed install with no override under (d). I could not check consumer checkouts for such symlinks, so the human should confirm before S2a ships. A clean target (no symlinks on destination paths) installing any published release is unaffected. (g) depends only on the target, and the published lists have no absolute or `..` entries that could resolve outside it.
  - **F1 (HIGH, CWE-862) → §6.** The relayed ESC-1 answer no longer closes on a design-PR merge or on silence. #2593 stays open, and S2b onward stay blocked, until ScottThurlow explicitly approves the option and its residual from his own account. S2a may carry that approval if it names them. This tightens a human gate, which is the permitted direction, and is clarifying for the requirements doc. ADR-2542 §11.5 D5.3 holds the matching closure rule (architect).
- **2026-12-11 (human-proxy ruling B, relay on #2593 13:33Z, round 9): REQ-1.8 (g) and (h) split out to #2635.**
  - The destination-symlink (F2, CWE-59) and source-change-after-pre-flight (F3, CWE-367) problems are pre-existing in `hos_install.sh` `cp_framework_file`; S2 did not create them. They are now tracked in #2635 (installer destination containment and staged publish).
  - REQ-1.8 is back to six conditions, (a) to (f). The (g) and (h) conditions and their AC-1 rows are removed. (a) now states that a pre-flight cannot keep all-or-nothing against a source that changes after the check, and that this residual is tracked in #2635. (f) points to #2635 for destination safety. The Scope paragraph covers (a) to (f) only.
  - §4 gains a sequencing rule: S2b must not ship before #2635 lands (S2b is `blocked_by` #2635), so S2 does not widen the unsafe write path before it is fixed.
  - The F1 change to §6 ESC-1 is unchanged.
  - Classification: the removal follows the human ruling. The sequencing rule tightens a ship gate, which is the permitted direction.
