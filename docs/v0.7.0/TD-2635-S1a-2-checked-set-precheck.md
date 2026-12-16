# TD-2635-S1a-2 — Checked-set precheck

| Field | Value |
|---|---|
| Issue | #2635, slice S1a (ADR-2635 §8). S1b, S2 and S3 follow. |
| ADR | `docs/v0.7.0/ADR-2635-installer-write-containment.md` (round 10, ruling B2; Round 11 and Round 11b, 2026-12-15; Round 12, 2026-12-15, ruling A; Round 13, 2026-12-15, #2654 ruling 3). The TD relies on AD-1 (the contained read only), AD-3, AD-4, AD-6, AD-8 (the in-target `.git` test only), AD-9, AD-11, §5 Group II, the §8 S1a row, Round 11 R11-1 to R11-7, Round 11b R11b-1 to R11b-4, and Round 12 R12-1 to R12-5 (R12-5 and conditions C1 to C4 from the Round 12 architect verification), and Round 13 R13-1 and R13-3 (R13-2 binds S1a-1; R13-4 records a dispute). Round 11 rules on this TD's iteration-1 escalations E1 to E7; Round 11b rules on the design-PR review (PM-1, PM-2, REL-3, SEC-1); Round 12 records the ADR-level parts of the iteration-6 fixes (§10). |
| Requirements | `docs/v0.7.0/REQUIREMENTS-2635-installer-write-containment.md`: REQ-1.1, REQ-1.3 to REQ-1.5 and REQ-1.8 under A1 (AD-11), REQ-1.9, REQ-2.9 (the lock). |
| Other inputs | The #2635 issue-ledger obligations (ledger items 1, 2, 5 and 7; #2659-bounce F1, F2 and F3; #2662 codex F6), all mapped in §6. |
| Line anchors | Every bare `:N` is `bootstrap/hos_install.sh` at `8deae58db`. Other files are named. The ADR's line numbers were taken at `fc43468c7`. §2 D3 re-anchors every one that S1a uses. |
| Status | **Iteration 8: the one fix round of #2654 ruling 3 for the overseer's second review of PR #2675 (ADR-2635 Round 13). D8's `b`-ancestor merging is amended (R13-1; architect verified (Round 13 architect verification, C5 to C7), applied verbatim in iteration 8b), and D11 gets byte-locale `requires` parsing and a membership test before bash reads any `pack.toml` (R13-3). The change log is §10, "Iteration 8 change log".** Iteration 7b: text-only fixes from the delta reviews of iterations 6 and 7 at `e690d91a4` (code-review, security and reliability APPROVED; pm-agent CHANGES_REQUIRED on MF-1 and MF-2). No mechanism and no ADR rule changes; items that would change one are listed in §10, "Iteration 7b change log", as deferred.** Iteration 7: applies, verbatim, conditions C1 to C4 of the architect's round 6 (cap-lifted under ruling "2635 A"; CONDITIONAL; ADR-2635 "Round 12 architect verification", committed in `285a8aa05`), including R12-5. That was the last architect round; the code-review delta lane confirms verbatim application. The change log is §10, "Iteration 7 change log".** Iteration 6: ruling A (ScottThurlow, 2026-12-15T17:32Z), one cap-lifted design round to fix the 11 findings of the full-range second review at `bdc115398` (`.claudetmp/second-review/step2635-S1a-20261215T101523.md`); its change log is §10. Iteration 5 was text-only fixes from the delta review of iteration 4 (architect approved iteration 4, round 5). The delta reviewers on `dc4555839` raised two MUSTs (code-review: the D1 `BASH_SOURCE` guard output; pm-agent: the README time-limit wording) and advisory NITs, all applied here as text with no design-rule change. History: iteration 3 was approved in architect round 3 (`.claudetmp/design/architect-2635-S1a-r3.md`; register `.claudetmp/signoffs/step2635-S1a-register.md`). The design-PR reviewer round at `b548e3815` (`.claudetmp/design/2635-S1a-review-round1-findings.md`) led to ADR Round 11b and the round-4 directions (`.claudetmp/design/architect-2635-S1a-r4.md`), applied as iteration 4. |
| Change classification | **additive**. S1a is split into S1a-1 and S1a-2 under ADR R11-1. |
| Split | Split from TD-2635-S1a iteration 7b at `4c5bb4151` under ruling "2635 D" (#2635, 2026-12-15T19:30Z); text moved verbatim, no design change. This file is part S1a-2; sibling file: `docs/v0.7.0/TD-2635-S1a-1-root-pin-lock-git-hygiene.md`. Decisions D1 to D7 are in `docs/v0.7.0/TD-2635-S1a-1-root-pin-lock-git-hygiene.md`; D8 to D13 are in `docs/v0.7.0/TD-2635-S1a-2-checked-set-precheck.md`. Section and decision numbers are unchanged. §11 is the split log. |

```
RISK: HIGH (this TD; the code PRs are expected HIGH, or CRITICAL, per §8)
CONFIDENCE: HIGH on the lock, the contained read, the git hygiene and the bundle layout
  (R11-1); MEDIUM on how complete the checked-set mapping in D8.6 is (the static test
  enforces it, the differential test is S1b's)
BLAST RADIUS: every consumer install and upgrade (bootstrap/hos_install.sh and the new
  bootstrap/install_txn.py, both protected surfaces); the release asset set
  (scripts/framework/cut_release.sh), bootstrap/README.md and the consumer download
  instructions
```

## Human Review Required

- **No open escalation.** ADR Round 11 (R11-1 to R11-7) rules on E1 to E7. Round 11b (R11b-1 to R11b-4) rules on PM-1, PM-2, REL-3 and SEC-1. §9 records each one as resolved.
- **Iteration 6 (ruling A) was verified by the architect in round 6** (ADR-2635 "Round 12 architect verification"; conditions C1 to C4 applied in iteration 7): R12-1 to R12-5, which amend AD-3 (root, pin, source ordering), R11-1/R11b-2 (a second paired bundle file), AD-5 step (i) (the `--pr` push and PR target) and the D8 `b`-ancestor typing (R12-5). Item 5 deliberately departs from the suggested direction ("fast path only after pin and gitcheck"); the reason is in D3 step 2 and R12-2.
- **Iteration 8 (#2654 ruling 3):** R13-1: architect verified (Round 13 architect verification, C5 to C7). That was the single architect pass for S1a-2. ADR R13-4 records a dispute (`GIT_CONFIG_GLOBAL` and `GIT_CONFIG_SYSTEM` stay inherited) for the overseer to weigh. If the overseer rejects it, the human decides.
- **The slice is split** (§0) under R11-1. The release packaging adds four files and pushes S1a past the 10-file code-PR limit.
- **Group II ESC items** (§7) are listed with their defaults. That now includes ESC-3(p), the bundle file consumers download, and ESC-3(q), the git environment, prompt and time-limit changes, both delivered by S1a-1. The human is not asked here. Each part's code PR cannot merge until the items it delivers are cleared.

---

## 0. Slice split and file budget

The ADR's S1a has 10 files. The TD ships in its own design PR, so the code PR as the ADR plans it has 9. The release packaging (R11-1) adds `cut_release.sh` and three consumer docs, which makes 13. S1a is therefore split along self-contained lines, as R11-1 approves. This table supersedes the ADR §8 S1a file list. Each part leaves `main` working and releasable, and carries its own tests.

| Part | Delivers | Files (code PR) |
|---|---|---|
| **S1a-1: pin, lock, contained read, git hygiene, bundle packaging** | AD-3 steps 1 to 9 and 11 to 12 (§2 D3). `install_txn.py` `lock`, `read` and `gitcheck`. The `BASH_SOURCE` precondition and the `_TXN_SHA256` pairing (R11b-2, R11b-4). `_tgit`, `_tgh`, `_sgit` and `_ngh`, with the env scrub, hooks, timeouts and the terminal timeout mode. The `CDPATH` hygiene. Exit 8. Exit 6 on the `.hos-release` read. The bundle NOTICE. The release asset, the download loops and the `bootstrap/README.md` bundle row (R11-1, CR-1). Iteration 6: the `_SBP_SHA256` helper pairing (R12-3), lossless path capture and the newline refusal (R12-1), the source-git gate (R12-2), the `--pr` `--repo` binding and create-only push (R12-4), the `.git` special-type rule (D6). | `bootstrap/install_txn.py` (new); `bootstrap/hos_install.sh`; `bootstrap/README.md`; `scripts/framework/cut_release.sh`; `README.md`; `docs/QUICKSTART.md`; `docs/SETUP.md`; `tests/framework/test_install_txn_unit.py` (new); `tests/framework/test_install_containment.py` (new); the prompt artifact. **10 files, no spare slot.** If the coder finds a §5 existing-test edit necessary, `bootstrap/README.md` moves to S1a-2, which has spare slots, and the S1a-1 PR body says so. |
| **S1a-2: checked-set precheck** | AD-3 step 10. `install_txn.py check` (and the updated `_TXN_SHA256`): the declaration, expected types, the source-side walk, `.hos-manifest` validation, the pack closure. The bash pack-name move and the closure equality assertion. The brownfield `<ts>`. `python3 -I` everywhere, and the `:976-977` rewrite. AC-1. Iteration 6: the c7 `.gitkeep` gating, the a2 validation and source walk, and the collected exit 6 on the `.hos-manifest` and `config.sh` reads. | `bootstrap/install_txn.py`; `bootstrap/hos_install.sh`; `tests/framework/test_install_txn_unit.py`; `tests/framework/test_install_containment.py`; `tests/framework/test_install_checked_set_static.py` (new); `docs/CUSTOMIZATION.md`; the prompt artifact. **7 files.** Up to 2 spare slots, only for §5 existing-test edits, so at most 9. |

- **Dependency.** S1a-2 depends on S1a-1. Both PRs touch `bootstrap/**` and need human approval (protected surface).
- **S1a-1 claims no checked-set containment.** Neither its PR body nor the README text it adds may claim it. That guarantee, and ESC-2(2a), clear with S1a-2. S1a-1's README text covers only the bundle file and same-release download, exit 8, exit 6 at `.hos-release`, the D4 NOTICE and the D7 environment note (D15).

---

## 1. Scope

S1a delivers check-time containment under A1 (AD-11). Before the first target write, the installer refuses any link, special file or wrongly-typed entry in the checked set. Bash still writes in place. S1a does **not** claim:

- write-time containment (S1b);
- containment of the checkout's own copies of `scripts/framework/install.sh` and `gen_sandbox_config.py` (D15, #2659-bounce F2);
- anything for the no-rsync `cp -R` fallback beyond today's behaviour (ledger item 3, S1b);
- any transaction property (S1b to S3).

The category-3 static rule moves to S1b (R11-2). S1a keeps the repoint marker and the rule "no `TARGET_REPO` above it".

---

## 2. Decisions

### D8. The checked-set declaration (AD-4), expected types (F3), computability

**Expected types.**

| Code | Meaning |
|---|---|
| **F** | regular file |
| **D** | directory |
| **A** | regular file or directory |
| **E** | directory, enumerated whole and recursively; every entry at any depth must be a regular file or a directory |

Absent is always acceptable. Every ancestor of an entry is implicitly **D**. Exception (ADR R12-5, as amended by R13-1 and its architect verification, C5): in the walk of a **`b`-only entry**, every ancestor is an **A-ancestor**, whatever type is declared at that ancestor. A `b`-only entry is a merged entry whose every contributor is a `b` row. An entry that a non-`b` row also declares is walked as a non-`b` entry, and its ancestors are D, as before. An example is an a2 file that the prior `.hos-manifest` also lists, such as `bootstrap/lib/hos_tmp_root.py`. A regular file there means the `b` entries below it are absent: no finding, and the walk stops on that branch, because `-e` at `:2371` is false through `ENOTDIR`. A directory is walked as usual. A symlink or special entry is still exit 6 (AD-6), because `-e` follows a link. In merging, an ancestor implied by a `b` entry contributes **A**, never D. A declared entry contributes its own type, and an ancestor of any other entry contributes D, as before. The stricter type wins. So a path declared F, A, D or E keeps that type. It is checked against that type by its own entry, or by the walk of a non-`b` entry below it. A path that is only an ancestor of `b` entries stays A. Findings for one path are de-duplicated (D8 refusal semantics). (Iteration 7, ADR C4; iteration 8, ADR R13-1.)

**Typing rule (R11-4, binding).**

- A path is typed **F** or **D** only if some installer site writes it, copies onto it, reads it or enumerates it.
- A path that every site only tests for existence is typed **A**. S1a must not refuse a layout that installs cleanly today without going through that path.
- **How the rule is applied** (the architect reviews this reading):
  - A site counts toward F or D only if it can act on a **present** entry of the wrong type.
  - A site guarded by `-f`, `is_file()` or `-d` on the same path cannot act on the other type. For that type, the path is only tested for existence.
  - A site that runs only when the path, or one of its ancestors, is absent never meets a present entry.
  - A refers only to F versus D. A link or a special entry is still exit 6 at every entry, of every type (AD-6).

**Flags.** `check` receives these from bash:

| Flag | Meaning |
|---|---|
| `--source` | `HOS_SOURCE` |
| `--role` | `worker`, `overseer` or `human`; repeatable |
| `--pack` | repeatable, in `_packs` order |
| `--no-pack` | |
| `--brownfield` | |
| `--brownfield-ts <ts>` | must match `^[0-9]{8}-[0-9]{6}$` |
| `--scaffold-pack <slug>` | |
| `--stdin-tty` | passed only when `[[ -t 0 ]]` |
| `--no-config` | passed only when `HOS_NO_CONFIG=1` |

The module never reads environment variables or the tty itself. Every element below is computable from these flags, the source tree, and the contained reads of `.hos-manifest`, `config.sh` and consumer `pack.toml`.

| # | Entry | Type | Condition |
|---|---|---|---|
| a1 | `.claude/agents/` | E | always. It covers every `.claude/agents/<name>.md`, so the module does not parse `consumer_agents.txt`. |
| a2 | each `framework_consumer_files.txt` entry `X` whose `<source>/X` is a regular file, **decided only after `X` passes validation and the D10 source walk** (iteration 6) | F | the source list exists. The list is parsed as at `:1923-1925`: cut at the first `#`, then trim; empty results are skipped. Then, for **every** parsed entry, in file order, before any entry joins a2 (agy D8 a2): (1) an entry that still contains whitespace, a quote or a backslash is exit 1, so the bash and Python parsers can never diverge; (2) `valid_rel_path(X)` (D9) must hold, else exit 1, `ERROR: invalid path in framework_consumer_files.txt: <escaped entry>; refusing. Nothing was changed.` (this catches `..`, a leading `/`, empty and `.` components, and `.git`); (3) the D10 per-entry source walk of `<source>/X`; (4) only an entry whose walk ends at a present **regular file** joins a2. An absent entry, or one whose source is a directory, is skipped, as bash's `-f` test skips it today. |
| a3 | the source enumeration of `scripts/oversight/` | F per file, D per directory | prune any entry named `.venv` or `__pycache__` at any depth; skip `*.pyc` (as rsync does, `:1883`). Also `scripts/oversight/validators/` and `scripts/oversight/gates/` (D) (`:1872-1873`). |
| a4 | `scripts/`; `scripts/<s>` for the 7 runner scripts of `:1858-1860` | D; F | always |
| a5 | `bootstrap/`; the 5 files of `:1902-1910` | D; F | always |
| a6 | `bootstrap/worker-cron-prompt.md` / `bootstrap/overseer-cron-prompt.md` | F | role worker / role overseer |
| a7 | `AGENTS.md`, `METHODOLOGY.md` | F | always |
| a8 | `contract/`; `contract/OVERSIGHT-CONTRACT.md`, `contract/step-manifest.yaml` | D; F | always |
| a9 | `.github/`; `.github/CODEOWNERS`, `.github/pull_request_template.md` | D; F | always |
| a10 | `bin/`; `bin/hos-human` | D; F | role human |
| b | each validated `.hos-manifest` path (D9) | A | the manifest exists |
| c1 | `.gitignore`, `.gitattributes`, `CLAUDE.md`; `CLAUDE.human.generated.md` | F | always; the last only for role human |
| c2 | `.claude/`; `.claude/settings.json`; `.claude/settings.local.json`; `.claude/hos-sandbox.values` | D; F; **A**; F | always; the last two only for role human |
| c3 | `scripts/framework/`; `scripts/framework/config.sh` | D; F | always |
| c4 | `.ai-local/`, `.ai-local/panel`; `.ai-local/sample.salt` | D; F | always |
| c5 | `.claudetmp/`; `.claudetmp/brownfield-<ts>-report.txt` | D; F | `--brownfield` (D12) |
| c6 | `prompts/`; `prompts/README.md` | D; **A** | always |
| c7 | `audit/`; `audit/oversight-log.jsonl`; `audit/escalations/`, `audit/panel-runs/`, `audit/README.md`; `audit/escalations/.gitkeep`, `audit/panel-runs/.gitkeep` | D; F; **A**; **A** | always, except the two `.gitkeep` entries. **`audit/escalations/.gitkeep` is declared only if `lstat` (through the D2 walk) shows `audit/escalations` is a directory, and `audit/panel-runs/.gitkeep` only if `audit/panel-runs` is** (iteration 6, agy D8 c7). The gate matters because every ancestor of an entry is implicitly D: an unconditional `.gitkeep` would make its parent D again and undo the R11-4 downgrade (a regular file at `audit/escalations`, which installs cleanly today under GD3, would be exit 6). If the parent is absent or a regular file, the `.gitkeep` cannot exist below it and is not declared. If the parent is a link or special entry, that is already the parent's own exit-6 finding (A still refuses links and specials, AD-6). This is the d5 pattern for `packs/<p>`. |
| c8 | `contract/resolved-packs.txt` | F | always |
| c9 | `.hos-manifest`, `.hos-release` | F | always |
| d1 | `.hos-stale/`, `.hos-archive/`, `contract/dimensions/` | E | always |
| d2 | `.hos-brownfield/` | E | `--brownfield` |
| d3 | `packs/<slug>/` | E | `--scaffold-pack <slug>`, and the slug matches `^[a-z][a-z0-9-]*$`. An invalid slug adds no entry; bash `:1081` exits 2 as today. |
| d4 | `packs/` | E | `--brownfield`, no `--scaffold-pack`, and `--stdin-tty`. This covers the interactive slug prompt, ledger items 2 and 5 (D12). |
| d5 | `packs/` (D), and for each closure pack `p`, `packs/<p>`: A; if it is a directory, E | | the closure is non-empty (D11) |
| e1 | `scripts/framework/install.sh` (**A**, the tool itself, **S1a only**). If its `lstat` shows a regular file, also: `.claude/agents/` (a1), `docs/`, `docs/pm/`, `docs/architecture/`, `docs/design/`, `scripts/framework/`, `.claudetmp/`, `.claudetmp/framework/`, `audit/` (D); the 7 `chmod +x` targets of `scripts/framework/install.sh:384-391` (**A**); `bootstrap/lib/` (D) and `bootstrap/lib/hos_tmp_root.py` (**A**; F by merge with a2) | | `--stdin-tty`, no `--no-config`, and `<source>/scripts/framework/placeholders.manifest` exists. "Placeholders remain" (`:1722`) cannot be computed at this point, so the condition widens to "may run" (AD-4 computability rule). |
| e2 | `.claude/`, `.claude/settings.local.json`, `.claude/hos-sandbox.values` (c2). **S1a only**, because the target-first lookup at `:1803` still exists: `scripts/framework/gen_sandbox_config.py`, `contract/sandbox-policy.template.json`, `bootstrap/lib/hos_tmp_root.py` (**A**; the last is F by merge with a2) | | role human, and `.claude/settings.local.json` is absent (`lstat`) |

**Typing re-derivation (R11-4).** Every F and D row (a2 to a10, c1 to c8, e1, e2) was traced against its D8.6 sites at `8deae58db`.

**Downgraded to A.** Each row names the guard that justifies it, and the exact anchor string T2 pins (ADR R11-4, "Guarded sites": a downgrade holds only while its guard exists).

| Entry | Why every site only tests existence of a present entry | Pinned guard: file, and anchor string (`8deae58db`) |
|---|---|---|
| c2 `.claude/settings.local.json` | `:1797` is `-e` only. The file is written only by the generator, and only when it is absent. | GD1. `bootstrap/hos_install.sh`: `elif [[ -e "$_sandbox_live" ]]; then` |
| c6 `prompts/README.md` | written only inside `if [[ ! -d prompts ]]` (`:2253-2256`), so only when its parent is absent | GD2. `bootstrap/hos_install.sh`: `if [[ ! -d "$TARGET_REPO/prompts" ]]; then` |
| c7 `audit/escalations/`, `audit/panel-runs/`, their `.gitkeep` files, `audit/README.md` | written only inside `if [[ ! -d audit ]]` (`:2216-2229`). The else branch only skips. The `.gitkeep` entries are declared only under a directory parent (c7 row), so they never re-type their parents. | GD3. `bootstrap/hos_install.sh`: `if [[ ! -d "$TARGET_REPO/audit" ]]; then` |
| e1 `scripts/framework/install.sh` | `:1735` runs it only when `-f` holds; `install.sh:393` chmods it only when `-f` holds | GD4. `bootstrap/hos_install.sh`: `elif [[ -f "$_install_tool" && -t 0 ]]; then`. Also GD5. |
| e1, the 7 `chmod +x` targets | `install.sh:393`: `[[ -f "$script" ]] && chmod +x` | GD5. `scripts/framework/install.sh`: `[[ -f "$script" ]] && chmod +x "$script"` |
| e1 and e2 `bootstrap/lib/hos_tmp_root.py` | `install.sh:260` uses `-f`; `gen_sandbox_config.py:136` uses `is_file()`. It stays F by merge whenever a2 lists it (`framework_consumer_files.txt:45`). | GD6. `scripts/framework/install.sh`: `if [[ -n "$_cand" && -f "$_cand" ]]; then`. GD7. `scripts/framework/gen_sandbox_config.py`: `or not path.is_file():` |
| e2 `scripts/framework/gen_sandbox_config.py`, `contract/sandbox-policy.template.json` | `:1803-1804` selects the target copy only when both pass `-f`. Otherwise it falls back to the HOS source. | GD8. `bootstrap/hos_install.sh`: `if [[ -f "$_d/scripts/framework/gen_sandbox_config.py" && -f "$_d/contract/sandbox-policy.template.json" ]]; then` |
| `b` ancestors (implicit) | every `b` site acts only on `_orphans`, filled only after `-e` holds | GD9. `bootstrap/hos_install.sh`: `[[ -n "$_p" && -e "$TARGET_REPO/$_p" ]] && _orphans+=("$_p")` |

- **The anchors GD1 to GD9 are T2 test data.** T2 checks that each one is present, as an exact substring, in the named file. A missing anchor fails with: `guard <GDn> for <entry> is gone from <file>; re-type <entry> under ADR R11-4 (F or D unless every site only tests existence) and update D8 and this anchor`.
- **When S1a edits a guarded line, the anchor moves with it.** S1a-2's `-I` edits do not touch any guard line. The `CDPATH` edits do not touch any guard line either.
- `scripts/framework/install.sh` and `gen_sandbox_config.py` are on the "Must not change" list, so GD5 to GD7 cost S1a nothing. They protect S1b, which does change `install.sh`.

**Kept F or D:**

- **F, because a site writes, copies onto or reads it whatever is there.**
  - a2, a5, a7, a8 `OVERSIGHT-CONTRACT.md` and a9: `cp_framework_file` copies onto them. A directory there would receive the file inside it.
  - a3, a4 and a10: rsync, `cp` or `cp_framework_file`.
  - a6: written by `_subst_prompt`.
  - a8 `contract/step-manifest.yaml`: `! -f` is true for a directory, so `cp_file` would copy into it.
  - c1: `.gitignore` and `.gitattributes` go through `ensure_line`; `CLAUDE.md` is read and written; `CLAUDE.human.generated.md` is a `cp` target.
  - c2 `.claude/settings.json`: `-f` false leads to a copy. c2 `.claude/hos-sandbox.values` is written by the generator.
  - c3 `config.sh`: read and written.
  - c4 `.ai-local/sample.salt`: `-f` false leads to a write.
  - c5, c8 and c9: written. c9 is also read.
  - c7 `audit/oversight-log.jsonl`: appended at `:2423` and `:2469` whenever `audit/` exists.
- **D, because `mkdir -p` or a copy goes into it.** Every directory entry of a3 to a10 and c2 to c7, and the e1 `install.sh` Step 1 directories.

C2's golden table, the T2 rows and the T2 guard anchors (GD1 to GD9) follow this result.

**Notes on the declaration.**

- **Merging.** When the same path appears with two types, the stricter one wins: F, D or E beats A, and E beats D. If F and D conflict, that is an internal error, exit 1. No entry above causes such a conflict. A `b` entry cannot cause one, because its implied ancestors contribute A (R13-1).
- **Role defaults** follow `:135-137`. Bash passes the resolved roles.
- **The tool itself in e1 and e2** is checked only so the run never reads or executes a tool through a link (REQ-1.5). It does not make the tool's content trustworthy (D15).
- **Refusal semantics and exit precedence (AD-6, R11-4).** These are the phases, in order:
  1. the D9 manifest validation;
  2. the D11 seed-name validation;
  3. the D11 closure walk. This phase interleaves contained target reads, which can give exit 6, with `requires` name validation, which gives exit 1;
  4. the D10 source-side walk, including the a2 entry validation and per-entry walk (D8 a2);
  5. the target walk of the merged declaration, visiting every entry in sorted order.

  The rules are:
  - **An exit-1 condition stops the run immediately.**
  - **Exit-6 findings are collected,** one D14 line per offending path, de-duplicated by path.
  - **The phase reads of `.hos-manifest` (phase 1) and `scripts/framework/config.sh` (phase 2) are no exception** (iteration 6, agy D9/D11). If the D2 read of either refuses (exit 6: a link or special leaf, a link or non-directory ancestor, a directory where the file should be), the finding is **collected, not raised**. It is the same path as the c9 (`.hos-manifest`) or c3 (`config.sh`) entry, so the phase-5 target walk's finding for that path is de-duplicated into it: one line. For the rest of the run the file is treated as **empty** for its phase: phase 1 validates no lines and adds no b entries; phase 2 finds no `PACK=` seed. The later phases still run, so a later exit-1 condition (an invalid seed name from `--pack`, an invalid `requires` name, a source link) still prints the collected lines first and then exits 1, and a run with no exit-1 condition lists every refusal and exits 6. A read that fails with exit 1 (an I/O error, "target changed", too large) stops the run as before.
  - **A refused pack is not followed.** If `packs/<p>` or `packs/<p>/pack.toml` is refused, the module does not read its `requires`, so nothing is learned about its dependencies.
  - **If an exit-1 condition follows collected exit-6 findings,** the module prints the collected lines first, then the exit-1 line, and exits **1**.
  - **If the run completes with findings,** it prints them all and exits 6. Otherwise it exits 0.
  - So exit 6 always means "every refusal is listed", and exit 1 means "stopped at the first fatal condition, after listing any refusals found before it".
- **Dry run.** `check` runs identically on a dry run (REQ-1.8). One residual is pre-existing: in release mode, a dry run uses the local tree as `HOS_SOURCE` (`:405-408`), so the D10 source-side walk of a dry run checks the local tree, not the release.

**D8.6 Mapping for the static test (T2).** Every `"$TARGET_REPO/<suffix>"` expression in the script, including those reached through a resolved assignment, must map to an entry above. The test carries this table as reviewed data. An expression not in the table fails the test. A table row whose entry the module does not produce, for the flags in the row, also fails.

| Expression (`8deae58db`) | Entry |
|---|---|
| `GITIGNORE` `:745` | c1 |
| `$TARGET_REPO/.ai-local/panel` `:775`, `SALT_FILE` `:776` | c4 |
| `$TARGET_REPO/.claude/agents` `:789`, `:1720`; `_agents_d` `:902`, `:940`; `dst` `:1479`, `:1658` (`${agent}`) | a1 |
| `_subst_config` `:825` | c3 |
| `$TARGET_REPO/.hos-manifest` `:901`, `_PRIOR_MANIFEST` `:1367`, `_manifest_file` `:2317` | c9 |
| `_report_dir` `:925`, `_report_file` `:926` | c5 |
| `_brownfield_dir` `:927` | d2 |
| `$TARGET_REPO/packs/${_slug}/` `:1103` | d3 or d4 |
| `$TARGET_REPO/packs/$_n` `:1117-1119` | d5 |
| `_install_tool` `:1729` | e1 |
| `SETTINGS_DST` `:1754` | c2 |
| `_sandbox_live` `:1794` | c2, e2 |
| `$_d/scripts/framework/gen_sandbox_config.py`, `$_d/contract/sandbox-policy.template.json` with `_d` = the target (`:1803-1804`) | e2 |
| `$TARGET_REPO/scripts` `:1852`, `…/scripts/$script` `:1863` | a4 |
| `$TARGET_REPO/scripts/oversight…` `:1872-1873`, `:1885`, `:1887`, `:1890` | a3 |
| `$TARGET_REPO/bootstrap…` `:1901-1910` | a5 |
| `$TARGET_REPO/$_fc` `:1927`, `:1931` | a2 |
| cron prompt destinations `:1978`, `:1985` | a6 |
| `AGENTS.md` `:1998`, `METHODOLOGY.md` `:2002` | a7 |
| `_CLAUDE_MD` `:2012`, `:2056`; `_gen_dst` `:2076` | c1 |
| `$TARGET_REPO/bin…` `:2109-2115` | a10 |
| `$TARGET_REPO/contract…` `:2122-2136` | a8 |
| `$TARGET_REPO/$_rk_dst` `:2160-2167`; `$TARGET_REPO/$_rk_dir`/pack-*.yaml `:2174` | d1 (`contract/dimensions/`) |
| `contract/resolved-packs.txt` `:2199-2201` | c8 |
| `_GITATTRIBUTES` `:2208` | c1 |
| `$TARGET_REPO/audit…` `:2216-2229`, `:2423`, `:2469` | c7 |
| `$TARGET_REPO/.github…` `:2246-2248` | a9 |
| `$TARGET_REPO/prompts…` `:2253-2256` | c6 |
| `$TARGET_REPO/$_p` `:2371`, `:2418`, `:2457`, `:2465` | b |
| `_stale_root` `:2413`, `_arch_root` and `_arch_dir` `:2451` | d1 |
| `$TARGET_REPO/.hos-release` `:2508`, `:2510` | c9 |
| message-only occurrences (`:2136`, `:2240`, `:2588`, `:2615-2644`, …) | the entry their path names; `bin/hos-cron` and `bin/hos-trim-logs` are a2 |

- **The bare root passed to a subprocess writer** maps to that writer's declared write set: `brownfield.py scaffold-pack "$TARGET_REPO"` (`:1097`) maps to d3 or d4; `install.sh --target` (`:1738`) maps to e1; `gen_sandbox_config.py --clone-dir` (`:1833`) maps to e2.
- **Other bare `$TARGET_REPO` occurrences** are categories 2 and 3. In S1a they are not checked (R11-2).
- **Assignment resolution (CR-S5).** The test treats `NAME="$TARGET_REPO/…"`, `NAME="${TARGET_REPO}/…"` and `local NAME="…"` (with or without quotes) as derived from the root. Chains such as `NAME="$DERIVED/…"` resolve transitively. Function scoping is ignored: a name assigned in two places must map in both.
- **Enumeration rule (SEC-S6).**
  - Every `find`, `ls`, `grep -r`/`-rL`/`-rq`, glob operand (`"$X"/*…`) or `for … in "$X"/…` whose operand resolves to a target directory must resolve to an E entry, or to a path inside one.
  - Two documented exemptions, each pinned by an anchor string in the test:
    - **X1**, the names-only "available (consumer)" listing at `:1265` and `:1307`. `packs/` is verified as an ancestor by d5 before the listing can run, and only names are printed. S1b moves this listing into the module (AD-4(d2)).
    - **X2**, the no-rsync fallback `find` at `:1891`. That is ledger item 3, owned by S1b. Enumerating the consumer's `scripts/oversight/.venv`, which holds symlinks, would refuse every run.

### D9. `.hos-manifest` validation and the path helper (AD-4(b), SEC-R2-4, ESC-3(n))

- **`valid_rel_path(p: bytes) -> bool`** is a module function, reused by S2 for journal paths. A path is rejected if any of these holds:
  - it is empty;
  - it starts with `/`;
  - it contains NUL;
  - after splitting on `/`, any component is empty (this catches `a//b` and a trailing `/`), `.` or `..`;
  - any component, after repeatedly stripping trailing `.` and ` ` characters and then case-folding, equals `.git`. This rejects `.git`, `.GIT`, `.git.`, `.git `, `.Git. .` and `a/.git/b`, but accepts `.gitignore` and `.github/x`.
- **Manifest lines.**
  - `check` reads `.hos-manifest` with the D2 read. A link is exit 6, **collected** under the D8 refusal semantics: the manifest is then treated as empty, and later phases run (iteration 6).
  - Each line is taken without its trailing newline. Lines that are exactly empty are skipped.
  - The path of every other line is the text before the first TAB, which is `cut -f1` semantics. A line that begins with TAB therefore has an empty column 1. It is an empty path, so it now gives exit 1 (the D9 empty-path rule), where bash's orphan logic used to take it as an empty path silently.
  - Comment lines are **not** exempt. A `#` line is validated like any path. `# hos-manifest-schema: 2` passes as a single component, but `#x/../../y` is rejected. This matters because bash's orphan logic (`:2370-2374`) treats column 1 of every line as a path.
  - The first invalid entry is exit 1 (D14). Valid paths join the checked set as `b` (A).
- **Scope.** Whether a listed path is really a framework file is out of scope (#2655). That includes the second review's codex CWE-862 finding (a tracked manifest claiming an ignored directory under `.claude/agents/`, which the stale-agent move could archive and stage); it is ledgered to **#2655** and not changed here.

### D10. Source-side walk (AD-6, REQ-1.9)

`check` `lstat`-walks the source side of every entry in the ship set (a), before the target walk. The walk is path-based, because the source is trusted (A3): a component of `HOS_SOURCE` itself may be a link, but nothing below it may be.

- **What is walked.**
  - `<source>/.claude/agents/`, whole. This is a superset of `consumer_agents.txt`.
  - **Every parsed `framework_consumer_files.txt` entry, after its `valid_rel_path` check, and before deciding whether it joins a2** (iteration 6, agy D8 a2). The walk `lstat`s each component of `<source>/X` below `HOS_SOURCE` in turn:
    - `ENOENT` at any component: the entry is absent. Skip it (not in a2, not an error), as bash's `-f` test skips it.
    - A regular file at an intermediate component: nothing can exist below it. The entry is absent; skip it, as `-f` (which gets `ENOTDIR`) does.
    - A symlink at any component, the leaf included: exit 1, the symlink text below.
    - A FIFO, socket or device at any component, the leaf included: exit 1, the `<kind>` text below. It is never opened.
    - A directory at the leaf: not a regular file, so not in a2 (bash's `-f` skips it today); not an error.
    - A regular file at the leaf: the entry joins a2.
    - Why every entry and not only a2's: if a2 were filtered first (by `S_ISREG`, after `lstat`), a symlink at `<source>/X` would be dropped from a2 and so from this walk, while bash's `[[ -f ]]`, which follows links, would still copy through it.
  - The a3 enumeration, with the same pruning.
  - Each a4 runner script, from `scripts/<s>` or the `templates/<s>` fallback (`:1861-1862`).
  - The a5, a7, a8 and a9 sources.
  - `contract/step-manifest.template.yaml`, `.claude/settings.json`, `templates/CLAUDE.human.md`, `bin/hos-human`, the two cron-prompt templates and `audit/README.md`.
  - The three list files that bash reads: `consumer_agents.txt`, `framework_consumer_files.txt` and `placeholders.manifest`.
  - For every closure pack resolved to the HOS source (D11), `<source>/packs/<p>/` whole.
- **Order.** The closure phase (D11) runs first, so it applies these same rules to the source paths it touches (`packs`, `packs/<p>`, `packs/<p>/pack.toml`) before it uses them. D10 then walks every closure pack whole.
- **Refusals.**
  - A symlink at any component below `HOS_SOURCE`, or at the leaf, is exit 1: `ERROR: HOS source contains a symlink at <rel>; refusing. Nothing was changed.`
  - Any other non-regular, non-directory entry is exit 1, `HOS source has a <kind> at <rel>; refusing`.
  - A missing optional source file (`METHODOLOGY.md`, the bootstrap extras) is not an error. The bash paths that copy those files already tolerate their absence.

### D11. Pack names and the active closure (AD-4(d2), codex CWE-61, ledger item 1)

**Bash.**

1. At the entry of `_pack_closure_visit` (`:1253`), immediately after `local _p="$1"`, add today's R2b test and message (`:1292-1294`, exit 1). Remove the R2b loop at `:1286-1296`.
2. After the R3 loop (`:1302-1322`), assert that the ordered list `"${_resolved_packs[*]-}"` equals `_TXN_CLOSURE`, the space-joined stdout of `check`. A mismatch is exit 1, to stderr: `ERROR: internal error: pack closure mismatch (installer: <a>; precheck: <b>).` Unlike other messages, it does not say "Nothing was changed", because in S1a it runs after in-place writes.
   - **Membership before any read (iteration 8, ADR R13-3, codex CWE-61).** In `_pack_closure_visit`, after `_resolve_pack_dir` succeeds and before `_pack_requires` runs, bash tests `_pack_closure_contains "$_p" $_TXN_CLOSURE`. The names are already validated, so word splitting is safe. If the pack is not a member, the run exits 1 with the message above, with `<a>` = `_p`.
   - **Why it is needed.** Bash therefore reads no `pack.toml`, at R2c or at R3, of a pack the precheck did not check. This holds even if some parse difference remains, for example a NUL byte, which makes `grep` treat the file as binary. Such a difference can only produce this exit 1. The cycle and unknown-pack exits come before the test, so their messages are unchanged. `_resolve_pack_dir` only tests `-d` and reads no file content.
   - **`LC_ALL=C` (iteration 8, R13-3).** `_pack_requires` runs its `grep` and its `sed` with an `LC_ALL=C` prefix. `[[:space:]]` is then exactly the six bytes of the Python class below, whatever the operator's locale.
3. The unknown-pack and cycle messages and exits (`:1257-1267`, `:1304-1309`) are unchanged. The listing stays (exemption X1).

**Python (`check`).**

- **Seeds.** Each `--pack` in order. If there is none and no `--no-pack`, the `PACK=` value of `config.sh`, read through the D2 read (an exit-6 refusal of that read is collected and the file is treated as empty, so there is no seed; D8 refusal semantics, iteration 6) and mirroring `:1186-1187`: the first line matching `^PACK=`, the text after the first `=`, then one leading `"` and one trailing `"` removed. An empty value means no seed.
- **Names first.** Every seed, and every `requires` token, is checked against `^[a-z0-9][a-z0-9-]*$` **before any lookup**. An invalid name is exit 1, with the bash R2b text to stderr. No filesystem call uses an unvalidated name.
- **Resolution.** Mirrors `_resolve_pack_dir` (`:1115-1124`):
  - `os.stat("packs/<p>", follow_symlinks=False)` through the D2 walk from the root;
  - a directory is a consumer pack: enumerate it (E), then read `packs/<p>/pack.toml` through the D2 read, missing allowed;
  - absent or a regular file: look for the HOS-shipped pack under the D10 rules **before any use of a source path** (AD-6):
    - `lstat` each component of `<source>/packs/<p>/pack.toml` below `HOS_SOURCE` in turn (`packs`, `packs/<p>`, `packs/<p>/pack.toml`);
    - a symlink, or any entry that is neither a regular file nor a directory, is D10's exit 1 at that point, and the D8 precedence rule applies (collected exit-6 lines print first);
    - `packs` or `packs/<p>` absent, or present as a regular file, means the pack is unknown (next bullet), as `[[ -d ]]` gives today;
    - `packs/<p>` a directory means the pack is HOS-shipped. If `pack.toml` is absent, it has no `requires`;
    - `pack.toml` is opened only if its `lstat` shows a regular file. The open is path-based, because the source is trusted (A3), with `O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_NOCTTY|O_CLOEXEC`. Then `fstat` must show `S_ISREG` with the same `(st_dev, st_ino)`, or exit 1, "HOS source changed during install". Then clear `O_NONBLOCK` and read once (as D2 step 4, path-based);
    - **that pack's `requires` are followed too (ledger item 1).** Without this, a consumer link reached only through an HOS-shipped pack would escape the check;
    - D10 still walks the whole closure pack afterwards;
  - otherwise the pack is unknown: mark the closure incomplete and stop on this branch;
  - a link or special entry at `packs/<p>`, or a refused `packs/<p>/pack.toml`, is an exit-6 finding. It is collected, and the pack is **not followed**: its `requires` are not read, and it is treated as a leaf of the closure. The D8 precedence rule then applies. A later exit-1 condition, such as an invalid `requires` name reached through another pack, prints the collected lines and exits 1.
- **`requires` parsing.** This is byte-for-byte the rule of `_pack_requires` (`:1131-1144`) under its `LC_ALL=C` prefix (iteration 8). Python works on bytes, splits lines on `\n` only, and "whitespace" below means these six bytes only:
  - the first line matching `^[ \t\n\r\f\v]*requires[ \t\n\r\f\v]*=`;
  - drop everything through the first `[`;
  - drop everything from the first `]`;
  - split on `,`;
  - from each token, in this order: strip leading whitespace, strip trailing whitespace, remove one leading `"`, one trailing `"`, one leading `'` and one trailing `'`;
  - keep the non-empty tokens.

  Unit test C7 proves parity against the bash function itself.
- **Walk.** DFS post-order, with a seen set and a stack, exactly as `_pack_closure_visit` does. A cycle marks the closure incomplete. It is not an exit, because bash reports cycles with today's text.
- **Output.** Exit 0 with the closure on stdout, or the partial order when the closure is incomplete. The partial order lists every pack the walk resolved. An unknown pack is left out, but a pack that requires one is still listed (iteration 8, R13-3), so the membership test never fires before today's unknown-pack exit. Bash's equality assertion only runs when bash's own walk succeeds, and in that case both walks are complete. On exit 1 or exit 6, stdout is empty.

### D12. Brownfield timestamp and scaffold destinations (r8 agy medium; ledger items 2 and 5)

- **Timestamp.** Immediately before `_txn check`, `$BROWNFIELD && _BF_TS="$(date +%Y%m%d-%H%M%S)"`. In `_brownfield_migrate`, `:924` becomes `local _ts="$_BF_TS"`. `check` receives `--brownfield-ts "$_BF_TS"`, so the exact report path is entry c5.
- **Scaffold destinations.**
  - The `--scaffold-pack` slug is covered by d3.
  - The interactive slug comes from the prompt at `:994-998`. It cannot be known in advance, so the declaration widens to the enclosing directory: `packs/` joins as E (d4) whenever that prompt can run (AD-4 computability rule).
  - A `packs/` link, or any link under `packs/`, is therefore refused before any write. That closes ledger item 5, the interactive scaffold writing through an unchecked `packs/` link at `:1097`.
  - The cost is that on an interactive `--brownfield` run, a link anywhere under `packs/` refuses the run. That is acceptable for a one-time migration.

### D13. Python invocation hygiene (AD-3, codex CWE-94, ledger item 7)

- **Every** `python3` invocation in `hos_install.sh` gets `-I` as its first argument. That covers the `-c` and `-`/stdin forms (`:477`, `:560`, `:561`, `:782`, `:976`, `:977`, `:1022`, `:1045`, `:1606`, `:1662`, `:1668`, `:1683`, `:1759`, `:1960`, `:2338`) and the script-path forms (`:970`, `:1040`, `:1097`, `:1455`, `:1457`, `:1526`, `:1545`, `:1597`, `:1833`).
- **Ledger item 7 is decided for S1a (S1a-2).**
  - All four script helpers use only the standard library and import no sibling modules. This was verified for `brownfield.py` and `regions.py`. `gen_sandbox_config.py` loads `hos_tmp_root.py` by its own file path (`gen_sandbox_config.py:122-139`). The `:2338` program inserts its own path. So `-I` changes no behaviour.
  - S1a already edits the same lines, and the static rule lives in S1a's test.
  - Deferring it would leave an inherited `PYTHONPATH` able to inject code into the operator-run helpers for the whole S1a window.
- **`:976-977` rewrite.** Both counters become fixed, single-quoted programs that read the path from `sys.argv[1]`:

  ```
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(len(d.get("project_custom",[])+d.get("mixed",[])))' "$_json_out"
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(len(d.get("stock_core",[])))' "$_json_out"
  ```

  The `2>/dev/null || echo 0` tails are unchanged.

### D14. Messages (AD-9)

All new messages go to stderr. Paths are relative to the root (D1).

- **Exit 6, link or special.** The AD-9 template: `ERROR: refusing to install — <rel> is a <symlink|FIFO|socket|character device|block device>[ (parent of <rel2>)]. HOS never writes or reads through links or special files in the target. Replace it with a real file or directory and re-run. Nothing was changed.`
- **Exit 6, wrong type (F3; R11-4).**
  - `ERROR: refusing to install — <rel> is a directory, but HOS manages a regular file there. Move it aside and re-run. Nothing was changed.`
  - `ERROR: refusing to install — <rel> is a regular file, but HOS needs a directory there[ (parent of <rel2>)]. Move it aside and re-run. Nothing was changed.`
- **Exit 1.**
  - Invalid manifest path: `ERROR: invalid path in .hos-manifest: <escaped entry>. HOS only manages relative paths inside the repository. Fix or remove that line and re-run. Nothing was changed.`
  - **(iteration 6)** Invalid `framework_consumer_files.txt` entry (D8 a2): `ERROR: invalid path in framework_consumer_files.txt: <escaped entry>; refusing. Nothing was changed.`
  - The others are given in D1, D5, D6, D10 and D11.

"Nothing was changed" is true for every S1a refusal, because each one comes before the first target write. The D11 mismatch is the exception and does not say it.

### D15. What S1a does not contain (#2659-bounce F2), and the consumer docs

**F2 decision: state the gap. Do not bring AD-7's trusted-tool selection forward.**

- Running the HOS-source `install.sh` in S1a, without S1b's `--tool-root` and `--no-validate` (AD-7), would **widen** exposure. It would run on every interactive run, and it would still execute the target's `hos_tmp_root.py` and `check_agents_static.sh`.
- Those flags change `scripts/framework/install.sh`, which is outside S1a's budget.
- Switching only the sandbox generator is a one-line change, but it is ESC-3(h), which is cleared for S1b. Splitting that clearance across two slices gains little.

So in S1a both tools still run from the checkout when today's conditions hold (`:1735`, `:1803`). The checked set covers their write sets and the tool files themselves (e1, e2), but **not what their code does**. The S1a-2 PR body and the docs say so plainly.

**Consumer docs.**

| Part | File | It must say |
|---|---|---|
| S1a-2 | `docs/CUSTOMIZATION.md`, "Keeping up with framework updates" (after the code block at `:356-368`) | **Re-download every bootstrap file together, from the same release, using the full download loop** (PM-3, REQ-2.12). The S1a guarantee **as delivered** (AD-11): before writing anything, the installer refuses (exit 6, nothing changed) a symlink, FIFO, socket, device or wrongly-typed entry at any path in its checked list, at any parent of one, or inside a directory it manages whole, and says how to fix it; `--dry-run` reports the same refusal. The check happens before the writes, not at each write, which assumes nothing else modifies the checkout while the installer runs (ESC-2(2a)). In a shared checkout, other users with write access are outside that guarantee until the next installer slice. The F2 gap: until the next slice, `scripts/framework/install.sh` (interactive runs, when your repo has that file) and `scripts/framework/gen_sandbox_config.py` (`--human`, when your checkout has it) run from your checkout, and the containment check does not cover what they do. To skip both, leave `HOS_HANDOFF_DIR` unset, and either run non-interactively or set `HOS_NO_CONFIG=1` (PM-5/SEC-2: a set `HOS_HANDOFF_DIR` runs the generator without a terminal, `:1813-1814`). **What S1a does not check, until the next installer slice** (SEC-3): the no-rsync `cp -R` fallback; what the bare-root subprocess writers do beyond their declared write sets; and `install.sh` executing the checkout's `bootstrap/lib/hos_tmp_root.py` and `scripts/framework/check_agents_static.sh`. Also: invalid `.hos-manifest` lines and invalid pack names refuse with exit 1; a link in an active consumer pack refuses with exit 6. No later slice's guarantee is claimed. |

---

## 3. Files to change

| File | Part | Change |
|---|---|---|
| `bootstrap/install_txn.py` (new) | 1, 2 | D1, D2, D5, D6 (`gitcheck`) in part 1; D8 to D11 (`check`) in part 2. No `PROTOCOL` constant and no `--protocol` argument (R11b-2). One file, standard library only, no sibling imports. It needs no execute bit, because it is always run as `python3 -I`. |
| `bootstrap/hos_install.sh` | 1, 2 | Part 1: the `BASH_SOURCE` precondition before `:63` and `_TXN_SHA256` with the step-4 digest check (D1); the D1 `CDPATH` hygiene at every `cd`; D3 steps 1 to 9, 11 and 12; D4; D5; D6; D7. Iteration 6, part 1: the newline checks and `_abs_dir` (D1, D3 step 1); `_sha256_file`, `_SBP_SHA256`, the removal of the `:74` source and the step-4(e) load (D1); the source-git gate and `-C "$HOS_REPO_ROOT"` at `:280-281` (D3 step 2); `exec 9<"$_TARGET_ARG"` (D3 step 5); `_PR_REPO`, the `_tgh` `GH_REPO`/`GH_HOST` unset and `--repo`, the PR URL check, and the create-only push with fresh-name retry (D7). `bootstrap/lib/sandbox_paths.sh` itself is **not** changed. Part 2: `_TXN_SHA256` updated to the part-2 module; step 10; D11 (bash); D12; D13. Iteration 8, part 1: the private helper copy (S1a-1 D1, ADR R13-2). Iteration 8, part 2: the `LC_ALL=C` prefix on the `grep` and `sed` in `_pack_requires`, and the `_TXN_CLOSURE` membership test in `_pack_closure_visit` (D11, ADR R13-3). |
| `bootstrap/README.md` | 1 (moves to 2 if S1a-1 needs a §5 slot) | CR-1: a bundle-table row (`:9-14`) for `install_txn.py`: scope **project**, "the installer's containment module; downloaded and run beside `hos_install.sh`, never on its own", run by `hos_install.sh`, no sudo. |
| `docs/CUSTOMIZATION.md` | 2 | D15 |
| `tests/framework/test_install_txn_unit.py` (new) | 1, 2 | §4 U and C |
| `tests/framework/test_install_containment.py` (new) | 1, 2 | §4 L, R, G, H, B, S (part 1); AC-1 and the rest (part 2) |
| `tests/framework/test_install_checked_set_static.py` (new) | 2 | §4 T |
| prompt artifact | 1, 2 | one per code PR |

**Must not change:**

- `scripts/framework/install.sh`;
- `gen_sandbox_config.py`;
- the target-first lookup at `:1803`;
- `framework_consumer_files.txt` (`bootstrap/install_txn.py` is not a consumer file);
- the `--pr` hook behaviour of add, commit, push, checkout-back and `branch -D`;
- the `:1937` dead fallback (AD-4);
- any category-3 string (R11-2);
- the region merge;
- the text of any existing message, apart from the D3 `TARGET_ROOT` renames, the D7 `gh pr create` addition and the D7 "push failed" clause (iteration 7b) (the D7 manual-recovery messages substitute `_rb` for `PR_BRANCH`; their text is unchanged);
- `bootstrap/lib/sandbox_paths.sh` (its digest is pinned by `_SBP_SHA256`).

---

## 4. Tests

All tests are Linux-only and use `HOS_NO_CONFIG=1` and `stdin=DEVNULL` unless they say otherwise.

- **Snapshot** means the paths, types, bytes, modes and set of directories under the target, excluding `.git/`, plus the current branch and `git for-each-ref`.
- **Sentinel** means a file or directory outside the target. Its bytes and mode are compared before and after.
- Any test that needs a modified HOS source copies the **tracked working-tree files** (`git ls-files -z`), not `git archive HEAD`, so it tests uncommitted code.

### Part 2

**Unit tests, `test_install_txn_unit.py`.**

| ID | Test |
|---|---|
| C1 | `valid_rel_path` against the D9 table, valid and invalid cases. |
| C2 | The declaration, for these flag sets: worker and overseer; human; `--brownfield --brownfield-ts …`; with `--stdin-tty` and with `--scaffold-pack x`; `--stdin-tty` with and without `--no-config`, with and without the target `install.sh`. Each result equals a golden table derived from D8. **Iteration 6:** each flag set is run twice, with `audit/escalations` and `audit/panel-runs` absent and present as directories; the golden table holds the two c7 `.gitkeep` entries only in the second case. |
| C3 | Types: a directory at an F entry gives 6; `.claude/agents` as a file gives 6; a b entry accepts a file and a directory; **a downgraded A row accepts a directory** (`prompts/README.md` as a directory, under an existing `prompts/`, gives 0; with role human, `.claude/settings.local.json` as a directory gives 0), and a link at the same A row still gives 6. **Iteration 6 (agy D8 c7):** `audit/` a directory and `audit/escalations` a regular file gives 0 (the `.gitkeep` is not declared, so its parent is not re-typed D); the same for `audit/panel-runs`; `audit/escalations` a directory holding a directory named `.gitkeep` gives 0 (A); `audit/escalations` a symlink gives 6, naming `audit/escalations`, with no `(parent of …)` line for the `.gitkeep`. **Iteration 7 (ADR R12-5, C4):** `.hos-manifest` lists `old/dir/x.md`, and `old` is a regular file: exit 0. The same, with `old` a symlink to a directory: exit 6, naming `old`. `.hos-manifest` lists `.claude/agents/x.md`, and `.claude/agents` is a regular file: exit 6 (a1 E wins). **Iteration 8 (ADR R13-1):** `.hos-manifest` lists `AGENTS.md/x`, and `AGENTS.md` is a regular file: exit 0, with no internal error. `.hos-manifest` lists `audit/escalations/x`, `audit/` is a directory, and `audit/escalations` is a regular file: exit 0. `.hos-manifest` lists `prompts/README.md/x`, `prompts/` is a directory, and `prompts/README.md` is a symlink to a directory: exit 6, with exactly one line, naming `prompts/README.md`. **Iteration 8b (ADR Round 13 architect verification, C7):** `.hos-manifest` lists `bootstrap/lib/hos_tmp_root.py`, which is also an a2 entry. `bootstrap/` is a directory, `bootstrap/lib` is a regular file, and the run has no `--stdin-tty`, so e1 is not declared. Expected: exit 6, naming `bootstrap/lib`. The entry is not `b`-only, so its ancestors are D. |
| C4 | Enumeration: a link at `.claude/agents/sub/x` gives 6; a FIFO under `.hos-archive/` gives 6; an injected device under `contract/dimensions/` gives 6. |
| C5 | Source walk: a link in source `scripts/oversight/validators/` gives 1; a link under source `scripts/oversight/.venv/` is ignored; `__pycache__` and `*.pyc` are pruned; a link at source `scripts` gives 1; a link inside an HOS-shipped closure pack gives 1. **Closure-phase source reads (D11):** a source `packs/<p>/pack.toml` that is a symlink (to a valid `pack.toml` elsewhere) gives 1, and the open spy shows it was never opened; a source `packs/<p>/pack.toml` that is a FIFO gives 1 within 5 s, and the open spy shows it was never opened. **`framework_consumer_files.txt` entries (iteration 6, agy D8 a2), each in a source copy:** an entry whose source is a symlink to a regular file gives 1 with the symlink text (it is not silently dropped from a2); an entry whose source has a symlinked **ancestor** (`bin` linked to a directory, entry `bin/hos-cron`) gives 1; an entry whose source is a FIFO gives 1 within 5 s and is never opened; entries `../x`, `/etc/passwd`, `a//b` and `.git/config` each give 1 with the invalid-entry text, and a spy shows no `lstat` of the source path; an absent entry, an entry under a regular-file ancestor, and an entry whose source is a directory are each skipped with exit 0, and none of them is in the a2 golden set; a regular-file entry is in a2. |
| C6 | Manifest: an invalid line gives 1 with the escaped entry; a line beginning with TAB gives 1 (empty column 1); blank lines are skipped; `# hos-manifest-schema: 2` is valid; `#x/../../y` gives 1; a manifest link gives 6. |
| C7 | `requires` parity. For a table of `pack.toml` texts (quoted, single-quoted, padded, CRLF, `[]`, no brackets, two `requires` lines, `requires=`), the Python output equals the output of the bash `_pack_requires` function. The test extracts that function from `hos_install.sh`, from `^_pack_requires\(\) \{` to the next `^\}`, and runs it in `bash`. **Iteration 8 (ADR R13-3):** the table adds U+00A0 and U+2003 (as UTF-8 bytes) before `requires`, around `=`, and inside and around a token. The bash function runs with `LC_ALL=C.UTF-8` in its environment, and its output must equal Python's. Without the pin, GNU grep in that locale counts U+2003 as `[[:space:]]`, so this case fails if the pin is removed. If `C.UTF-8` is not available on the host, these rows are skipped with a reason. |
| C8 | Closure order equals bash's for a chain and a diamond. A cycle or an unknown pack gives an incomplete closure and exit 0. The HOS-shipped fallback (seed `astro`, which requires `node` in the HOS source) reaches `node`, and a consumer `packs/node` link then gives 6 (ledger item 1). |
| C9 | Seed `../x`, or a `requires` entry `../x`, gives 1, and a spy shows no `stat` or `open` call on any path containing `../x`. |
| C10 | **Exit precedence (D8, D11).** Seeds `a b`. Consumer `packs/a` is a symlink to a directory whose `pack.toml` requires `c`. Consumer `packs/b/pack.toml` requires `../x`. Expected: stderr holds the `packs/a` exit-6 line first, then the invalid-name line; the exit code is 1; stdout is empty; the spy shows `packs/a/pack.toml` was never opened and `c` was never looked up. The reversed-seed variant (`b a`) gives 1 with only the invalid-name line, because the exit-1 condition comes first. **Phase reads (iteration 6, agy D9/D11):** (i) `.hos-manifest` is a symlink and `--pack ../x` is given: stderr holds the `.hos-manifest` exit-6 line, then the invalid-name line; exit 1. (ii) `scripts/framework/config.sh` is a symlink, with no `--pack` and no `--no-pack`: the run completes, stderr holds exactly **one** `scripts/framework/config.sh` line (the phase-2 finding and the c3 target-walk finding de-duplicated) and any other planted findings; exit 6; stdout empty. (iii) `.hos-manifest` is a directory and a source `scripts/oversight/validators/` entry is a symlink: the `.hos-manifest` line, then the D10 symlink line; exit 1. (iv) `.hos-manifest` is a symlink, with no other fault: exactly one `.hos-manifest` line; exit 6. |

**AC-1 matrix, `test_install_containment.py`.** Each row plants the link, special file or wrong type shown. Each expects exit 6, the message naming the path, unchanged sentinels and an unchanged snapshot.

| Writer class | Plants |
|---|---|
| A (helpers) | `AGENTS.md` linked to a sentinel file; `contract` linked to a sentinel directory (a parent below the root); `.gitignore` linked to a sentinel |
| B (before the Phase A gate) | `.ai-local` linked to a directory; `scripts/framework/config.sh` linked; with `--brownfield`, `.hos-brownfield` linked |
| C (agent merge) | `.claude/agents/risk-assessor.md` linked |
| D (consumer merges) | `.claude/settings.json`, `CLAUDE.md`, `.gitattributes` linked; with `--human`, `.claude/hos-sandbox.values` linked |
| E (shipped files) | `scripts/oversight` linked to a directory (a parent); `bootstrap/get_app_token.sh`, `.github/CODEOWNERS`, `bin/hos-cron` linked; `contract/dimensions` linked |
| F (orphans) | `.hos-stale` linked; with `--prune`, `.hos-archive` linked |
| G (stamps) | `.hos-manifest` linked; `.hos-release` (covered by R1) |
| H (subprocess writers) | the e1 and e2 write sets in C2 at unit level (a tty cannot be driven from the suite) |
| Special entries | a FIFO at `.gitignore` gives 6 within 60 s; a socket at `CLAUDE.md` gives 6 |
| Wrong type (F3) | a directory at `AGENTS.md` gives 6 |

Further rows:

| ID | Test |
|---|---|
| P1 | **`--pr`.** A link at an agent file, with an eligible target (local bare origin, stub `gh`): exit 6, no new local branch, the bare origin's refs unchanged, and the sentinel's bytes appear nowhere in the target (REQ-1.5). |
| DRY | `--dry-run` with a planted link gives exit 6 (REQ-1.8). |
| M1 | A `.hos-manifest` line `../escape` gives exit 1 with nothing written (ESC-3(n)). |
| SRC1 | A modified source copy with a link in `scripts/oversight/validators/` gives exit 1, and its `--dry-run` also gives 1 (AD-6). |
| K1 | Flagless upgrade. `config.sh PACK="localpack"`, with a consumer `packs/localpack/x.md` linked: 6. With `localpack` requiring `dep` and a consumer `packs/dep` linked: 6. `PACK="../x"`: 1, nothing written. A `requires` entry `../x`: 1, nothing written. |
| BF1 | `--brownfield` on a fixture whose agent filename contains `'`, `;` and `)`, chosen so that the old `:976` interpolation would create a sentinel. The sentinel does not exist after the run (AD-3). |

**Static tests, `test_install_checked_set_static.py`.**

| ID | Test |
|---|---|
| T1 | A quote-aware scanner over logical lines (backslash continuations joined; `$(…)` inside double quotes treated as code) finds every `python3` at command position. Command position is after the line start, `;`, `|`, `||`, `&&`, `(`, `$(`, `!`, `if`, `then`, `elif`, `do`, `else`, or after `NAME=value` prefixes. Each such call must have `-I` as its first argument. A `-c` program must be a single-quoted literal, or a double-quoted string with no `$` and no backtick. Every `<<` (but not `<<<`) on a logical line that invokes `python3` must use a quoted delimiter; this covers bare `python3 <<`. The scanner is also run over a synthetic script containing one violation of each kind, and must flag all of them, so the test cannot pass vacuously. It must find at least the D13 sites, the D1 digest program (`_sha256_file`) and the D3 step-2 source-git gate program (iteration 6). |
| T2 | D8.6: assignment resolution, and every expression mapped to an entry the module produces. **Guard anchors (R11-4, strengthened per SEC-4):** for each of GD1 to GD8 (and GD9, below) in the D8 downgrade table: the anchor matches **exactly once** in its named file, on a line that is not a comment (first non-blank character not `#`). For the `hos_install.sh` anchors (GD1 to GD4, GD8), each guarded site named below lies inside the anchor's `if`/`elif` … `fi` chain. The chain is found by a keyword-depth count over command-position `if` and `fi`, skipping heredoc bodies and comments. GD2, GD3, GD4 and GD8: the site lies in the anchor's own branch, before the next `elif`/`else`/`fi` at the same depth. GD1: the sites lie in a later branch of the same chain, because the GD1 branch is the skip branch. Sites: GD1 `"$_sb_gen" --role human --clone-dir`; GD2 `cat > "$TARGET_REPO/prompts/README.md"`; GD3 `touch "$TARGET_REPO/audit/escalations/.gitkeep"`, `touch "$TARGET_REPO/audit/panel-runs/.gitkeep"`, `"$TARGET_REPO/audit/README.md"`; GD4 `bash "$_install_tool" --target`; GD8 `_sb_gen="$_d/scripts/framework/gen_sandbox_config.py"`. GD5 to GD7 are in files S1a must not change, so exact-once and non-comment suffice. **(Iteration 7, ADR C4.)** GD9 is checked as exactly-once and non-comment. T2 also checks that this line is the only `_orphans+=` assignment. The match is on the whole identifier: a regex such as `(?<![A-Za-z0-9_])_orphans\+=` (so `_non_agent_orphans+=` at `:2491` is not a match). The expected count is exactly one, at `:2371` (iteration 7b, code-review SHOULD_FIX-1). A failure gives the D8 re-type message. **Negative cases**, run on modified copies, must each fail: one guard removed; a comment-only copy of an anchor (with the real line removed); a duplicated anchor; a guarded write moved after the closing `fi`. |
| T3 | The D8.6 enumeration rule, with exemptions X1 and X2 pinned by anchor strings. |
| T4 | The module's literal lists equal the bash lists: the runner scripts at `:1858-1860`, the bootstrap files at `:1902-1910`, and the fixed list in `enumerate_framework_files` (`:2298-2302`). |
| T5 | The R2b test is the first statement in `_pack_closure_visit` after `local`. The R2b loop is gone. The equality assertion follows R3. **Iteration 8 (R13-3):** in `_pack_closure_visit`, the `_TXN_CLOSURE` membership test lies after the `_resolve_pack_dir` call and before `_pack_requires`. Inside `_pack_requires`, the `grep` and the `sed` each carry an `LC_ALL=C` prefix. |
| T6 | `_txn check` sits after the adjacency gate and before `PR_ACTIVE=false`. `_brownfield_migrate` contains no `date` call. |

**Mutation and tier.** HIGH tier, so a mutation score of at least 75%. Write the U, C and T tests in round 1.

---

## 5. AC-2c existing-test change list (ESC-3(a), pm C3)

**No existing test needs an edit, as far as tracing can show.** The trace grepped every test that drives or reads `hos_install.sh`, `cut_release.sh` or the docs, listed below. No test pins the moved banner or prerequisite output, the adjacency-gate output order, or `git -C "$TARGET_REPO"` call text, beyond the substrings D7 preserves.

The tests traced:

- `test_install_hos_hardening.py`
- `test_install_pr_branch_shared_remote.py`
- `test_install_role_flags.py`
- `test_install_registry_data.py`
- `test_install_sandbox_config.py`
- `test_install_tmp_root.py`
- `test_pack_install.py`
- `test_requires_closure.py`
- `test_release_install_smoke.py`
- `test_tmp_reaper_packaging.py`
- `test_consumer_agents_canonical.py`
- `test_consumer_framework_files.py`

**Behaviour changes listed for ESC-3(a) and AC-2c** (no existing test pins them; traced):

- **`.hos-manifest` lines beginning with TAB:** now exit 1 (D9; S1a-2).
- **Iteration 6, S1a-2:** a `framework_consumer_files.txt` entry that fails `valid_rel_path`, or whose source path has a symlink or special file at any component, now exits 1 (D8 a2, D10). In the shipped list no entry does, so no consumer sees it.
- **Iteration 7, S1a-2** (listed in iteration 7b, pm SF-3): a regular file at a parent implied only by `.hos-manifest` entries is treated as absent (exit 0, as today); a symlink or special entry there is exit 6, within the R11-4 wrong-type refusal (D8; ADR R12-5, C4). Iteration 8 (R13-1): for a `b`-only entry, the same holds where that parent is itself an F or A entry, such as `AGENTS.md` or `prompts/README.md`, as today.
- **Iteration 8, S1a-2 (R13-3):** `pack.toml` `requires` lines are parsed by bytes (`LC_ALL=C`), as they already are today under a C locale. Non-ASCII whitespace such as U+00A0 or U+2003 is no longer whitespace. (i) If it comes before `requires` or before `=`, the line is not recognised: the pack is treated as having no dependencies, and they are not installed (exit 0). (ii) If it pads a dependency name, the name fails the pack-name check: exit 1, 'invalid pack name'. Both depart from AC-2c for such files and are cleared under ESC-3(a).

Existing behaviour that S1a keeps, and that these tests rely on:

- the unknown-pack and cycle exits and their texts (D11);

If the coder's suite run shows that an edit is needed anyway:

- it must be limited to output ordering, or to exit code 6 or 8;
- it goes into the code PR body with its old and new assertion;
- it is presented under ESC-3(a). The S1a-2 presentation of ESC-3(a) also names the wrong-type refusal (R11-4);
- it uses the part's spare file slot. S1a-1 has none, so `bootstrap/README.md` moves to S1a-2 to free one (§0).

Any other kind of edit is an AC-2c regression, and goes back to technical-design.

---

## 6. Traceability

**ADR §8 S1a obligations row.**

| # | Clause | Where |
|---|---|---|
| 1 | Exact checked-set declaration and its stage-time computability (AD-4) | D8 |
| 2 | Static parser: assignment resolution and enumeration rule (CR-S5, SEC-S6) | D8.6, T2, T3 |
| 9 | AC-2c test-change list | §5 |
| 10 | Brownfield `<ts>` computed once before the precheck and passed in place of `:924` | D12 |
| 11 | SEC-R2-4 path helper, reused by S2 | D9, C1 |
| 12 | The `:976-977` rewrite, the static rule, the agent-filename regression test (CWE-94) | D13, T1, BF1 |
| 13 | Pack-name validation at the entry of `_pack_closure_visit`; the contained closure; AD-4(d2); the equality assertion; the names-only listing | D11, D8 (d5), X1, C7 to C9, K1, T5 |
| 14 | The `-I` rule covers bare `python3 <<` heredocs | D13, T1 |
| 15 | AD-4 cross-references re-checked against the final ADR text | done against round 10 at `8deae58db`, and again for iteration 2 against Round 11 at `bb2bd37bf`. Every ADR line anchor S1a uses is re-anchored in D3, D7 and D8.6. AD-3 step 8's `.hos-manifest` and `PACK=` reads happen inside `check` through the same primitive. |

**ADR Round 11 obligations (iteration 2).**

| Ruling | Obligation | Where |
|---|---|---|
| R11-1 / R11b-2 | Pairing: `PROTOCOL` removed; `_TXN_SHA256` equals the module digest, checked at step 4 before fd 9 and before any module code; static equality test | D1, D3 step 4, D14, §3, U4, B2, S1, T1 |
| R11-1 | The split, ≤10 files per part, S1a-1 claims no checked-set containment | §0 |
| R11-4 | Wrong type is exit 6; the typing rule applied to every row | D8 (rule and re-derivation), D14, C3 |
| R11-7 | e1 and e2 as the S1a AD-4(e) condition | D8 |
| Architect r1 edit 8 | Exit 1 over collected exit 6; refused pack not followed | D8 refusal semantics, D11, C10 |
| R11-4 "Guarded sites" (architect r2 edit 1) | Each downgrade's guard pinned by the static test | D8 downgrade table (GD1 to GD9), T2 |
| PM-3, PM-4, PM-5/SEC-2, SEC-3 | Same-release download (REQ-2.12); `.hos-release` exit 6; F2 skip wording; unchecked items listed | D15 |
| SEC-4 | Guard anchors exact-once, non-comment, inside the guarding block, with negative cases | T2 |
| NITs | `:586`; `cut_release.sh:334`, `:395-400`; stale block removed; TAB-leading manifest line; symlinked `hos_install.sh`; `gh pr create` text; `_tgh` git config | D6; §3; header; D9, C6; D1; D7; D7, G2 |
| AD-6 (architect r2 edit 2) | Closure-phase source paths `lstat`-classified before use; `pack.toml` opened only if regular, without blocking | D11, D10, C5 |

**ADR Round 12 obligations (iteration 6).**

| Ruling | Obligation | Where |
|---|---|---|
| R12-2 | No pre-lock git on `HOS_REPO_ROOT`, or with working-directory discovery, unless the source-git gate passes (real `.git` directory; no directory on its physical path is the target, by identity) | D3 step 2, D7 `_sgit`, D14, G5, S1, T1 |

**ADR Round 13 obligations (iteration 8).**

| Ruling | Obligation | Where |
|---|---|---|
| R13-1 | A `b`-implied ancestor contributes A in merging. In the walk of a `b`-only entry every ancestor is an A-ancestor. A declared F, A, D or E path keeps its type. Architect verified (Round 13 architect verification, C5 to C7) | D8, C3 |
| R13-3 | `LC_ALL=C` on `_pack_requires`; Python parses bytes with the six-byte class; membership in `_TXN_CLOSURE` before any `pack.toml` read; the partial order lists every resolved pack | D11, §3, C7, T5, §5 |

**ADR §8 S1a files and acceptance.**

| Item | Where |
|---|---|
| File list | §0 and §3. Split under R11-1, because the release packaging adds four files; `bootstrap/README.md` joins S1a-1 (CR-1). |
| AC-1 | the §4 AC-1 matrix, P1 |
| Static test | T1 to T6, S1 |
| AC-2c | §5 |

**Issue ledger.**

| Item | Disposition |
|---|---|
| 1. The closure omits the HOS-shipped `pack.toml` fallback | **S1a-2**: D11, C8 |
| 2. The interactive brownfield slug bypasses the scaffold destination check | **S1a-2**: D12 (d4) |
| 5. The interactive scaffold writes through an unchecked `packs/` link | **S1a-2**: D12 (d4), D8 |
| 7. `python3 <path>.py` honours an inherited `PYTHONPATH` | **S1a-2** (decided, with justification): D13, T1 |
| 3, 4 and 6 | S1b (the ADR's owner). Not in S1a. |
| #2659 F2: no containment claim over the checkout's tool copies | D15. The gap is stated in the docs and the PR body; tool selection stays in S1b. |
| #2659 F3: an expected type per checked leaf | D8 (F, D, A, E), D14, C3 |
| Second review `20261215T101523` codex CWE-862 (stale-agent move of a manifest-claimed ignored directory) | **Deferred to #2655** (already ledgered there); D9 "Scope". Not changed by S1a. |
| AD-7 r10 ACL and private-group predicate | **not touched by S1a.** S1a's e1/e2 check is type-only. The predicate is S1b's (§8 S1b row). |

---

## 7. Group II ESC items delivered by S1a

The human is not asked here. **Each part's code PR cannot merge until every item it delivers is cleared** (§5 of the ADR; the `bootstrap/**` protected-surface gate enforces this).

| Item | What S1a delivers | Part | Recommended default |
|---|---|---|---|
| ESC-2(2a) | S1a's interim check-time containment. In a shared checkout it is open to other users with write access until S1b. | S1a-2 | Accept for v0.7.0. It ends when S1b merges. |
| ESC-3(a) | New exit codes 6 (the `.hos-release` read in part 1; the precheck in part 2, including the wrong-type refusal, R11-4) and 8 (part 1), with each part's AC-2c list (§5: no existing-test edit identified), plus the §5 behaviour changes (the `.git`-test ordering, the `ls-remote` probe, the TAB-leading manifest line, and the iteration-6 items: newline paths, the `..`-after-symlink refusal (D5 step 1, ADR C1), the paired helper, the source-git gate, the `--pr` repository binding (including one regression: with an ssh host alias in origin's URL, the branch is pushed but the PR must be opened by hand) and create-only push, the `framework_consumer_files.txt` validation, the R12-5 A-ancestor rule, as amended by R13-1, the byte-locale (`LC_ALL=C`) `pack.toml` `requires` parsing (R13-3)). The `--pr` items (here and under ESC-3(q)) change post-commit behaviour that REQUIREMENTS-2635 REQ-2.10 states is unchanged. Clearing them approves that departure, and pm-agent then records it against REQ-2.10 (iteration 7b, pm SF-1; the requirements file is not edited before clearance). | S1a-1, S1a-2 | Proceed |
| ESC-3(n) | An invalid `.hos-manifest` path refuses with exit 1 (D9) | S1a-2 | Proceed |
| ESC-3(o), S1a part | Pack names refused before any lookup; a link in an active consumer pack gives exit 6 (D11) | S1a-2 | Proceed |

---

## 8. Risk tier

Expect **HIGH**, or CRITICAL if the risk-assessor raises it. It is a protected surface that runs operator-privileged on every consumer install. Required: the HIGH reviewer set, plus security and reliability, and the agy+codex second review. Each part needs human approval to merge.

---

## 9. Architect decisions: resolved

Iteration 1 escalated E1 to E7. The architect ruled on all seven in ADR Round 11 (`bb2bd37bf`) and in `.claudetmp/design/architect-2635-S1a-r1.md`. None is open.

| # | Question (iteration 1) | Ruling | Applied in |
|---|---|---|---|
| E2 | Defer the category-3 rule | **R11-2.** Accepted. It moves to S1b. | §1 |
| E4 | Exit 6 for a wrong type | **R11-4.** Accepted, with a binding typing rule. | D8, D14, C3 |
| E7 | S1a's AD-4(e) condition | **R11-7.** Accepted as D8 e1 and e2. | D8 |

**Design-PR review, ruled in ADR Round 11b** (`.claudetmp/design/architect-2635-S1a-r4.md`):

| Finding | Ruling | Applied in |
|---|---|---|
| PM-2 | **R11b-2.** Pair bound by content digest; `PROTOCOL` removed. | D1, D3, D14, §0, §3, U4, B2, S1, T1 |

**Iteration-2 interpretations.** The architect ruled on these in round 2 (`.claudetmp/design/architect-2635-S1a-r2.md`) and accepted all four:

- **(ii)** The typing rule for guarded sites. It is recorded in ADR R11-4, "Guarded sites", and the guards are pinned by T2 (GD1 to GD9; GD9 since iteration 7).
- **(iv)** The closure walk runs before the D10 walk. Closure-phase source paths are now `lstat`-classified before use (D11).

Iteration 3 applied the two round-2 edits. Iteration 4 applies the 17 round-4 directions and the findings' NITs.


**Startup-gap check.** R11b-1 was a process startup gap, and R11b-2 partly one (ADR Round 11b). The worker annotates #2635. No code exists, so no code sign-off is orphaned. The design lanes re-run as a delta on D1 (pairing) and on ESC-3(p)/(q) and the docs, per Round 11b's affected sign-offs. E1 was a startup-artifact gap (R11, "Startup-gap and affected sign-offs"). The worker annotates #2635. No code has been written against this TD, so no sign-off is affected. Every other iteration-2 change refines a mechanism that no code has been written against.

---

## 10. Iteration 6 change log (ruling A, 2026-12-15)

**Trigger.** The full-range second review at `bdc115398` (`.claudetmp/second-review/step2635-S1a-20261215T101523.md`; agy and codex, `request_changes`, 6 blocking). ScottThurlow ruled "2635 A" at 2026-12-15T17:32Z: one design round, with the cap lifted, to fix its findings. Line numbers below are in this iteration-6 file.

| # | Finding (second review) | Severity | Fix | Landed in (section, lines) | Slice |
|---|---|---|---|---|---|
| 1 | agy D8 c7: unconditional `.gitkeep` children re-type `audit/escalations` and `audit/panel-runs` as D | HIGH | Each `.gitkeep` is declared only when its parent is a directory by `lstat` (the d5 pattern); C3 case added (`audit/` a directory, `audit/escalations` a regular file, exit 0), and C2 golden runs with both layouts | D8 c7 row (382), downgrade table c7 (401), C2 (724), C3 (725) | S1a-2 |
| 2 | agy D8 a2 / D10: a2 filtered before the source walk; no `valid_rel_path` | HIGH | Every parsed entry: `valid_rel_path` (exit 1), then a per-component `lstat` walk below `HOS_SOURCE` (skip only `ENOENT` and a non-directory ancestor; exit 1 on a symlink or special entry), then only a present regular file joins a2 | D8 a2 row (366), refusal phase 4 (437), D10 (518-525), D14 (617), C5 (727), §5 (806) | S1a-2 |
| 6 | codex CWE-862: stale-agent move of a manifest-claimed directory | HIGH | **Not changed** (already ledgered). The deferral now cites #2655 explicitly | D9 "Scope" (510), §6 issue ledger | — |
| 8 | agy D9/D11: exit 6 on the `.hos-manifest` / `config.sh` phase reads | MEDIUM | Collected, de-duplicated with c9/c3, file treated as empty for its phase, later phases run; C10 cases (i)-(iv) | D8 refusal semantics (443), D9 (505), D11 seeds (548), C10 (732) | S1a-2 |

**File budget.** No fix adds a file to either part. Every change lands in files already listed in §0: `bootstrap/hos_install.sh`, `bootstrap/install_txn.py`, the two test files, `README.md` (the D15 `--pr` sentence) and, for S1a-2, `tests/framework/test_install_txn_unit.py`. **S1a-1 stays at 10 files and S1a-2 at 7.** `bootstrap/lib/sandbox_paths.sh` is not edited (its digest is pinned).

**ADR Round 12.** R12-1 (item 4) amends AD-3 "Root" and "Pin". R12-2 (item 5) amends AD-3 ordering step 2 and bounds R11b-3. R12-3 (item 3) extends R11b-2's pairing to a second file and amends R11-1's "single candidate" scope. R12-4 (items 9, 10) amends AD-5 post-commit step (i) ("code unchanged apart from `_tgit` and the timeouts"). Items 1, 2, 7, 8 and 11 apply existing rules (R11-4, AD-6, D7, AD-8) and change no ADR text.

**Needs architect sign-off** (iteration 6; all verified in architect round 6, ADR-2635 "Round 12 architect verification", and C1 to C4 applied in iteration 7).
- **Items 1, 2, 8:** within existing rulings, but they change the D8 declaration and the precedence rules the architect approved in rounds 2 and 3.

**Observation (same class as item 1): resolved.** See ADR-2635 "Round 12 architect verification", R12-5 and condition C4, applied in iteration 7 (§10, "Iteration 7 change log", row C4).

**Startup-gap and affected sign-offs.** Items 3, 4, 5, 9 and 10 are pre-existing installer behaviour that the initial design should have settled; items 1, 2 and 8 are gaps in this TD's own declaration rules. No code exists for S1a, so no code sign-off is orphaned. The design sign-offs on iteration 4/5 (code-review, security, reliability, pm-agent, architect round 5) stand for everything outside the sections listed above; each lane re-checks the listed sections as a delta. pm-agent re-checks the §5 and §7 ESC-3(a) additions and the D15 README sentence. The worker annotates the `startup-artifact-gap` record on #2635.

### Iteration 7 change log (architect round 6, conditions C1 to C4, 2026-12-15)

**Trigger.** The architect's round 6 (cap-lifted under ruling "2635 A") on iteration 6 at `9d7d06520` returned CONDITIONAL with four conditions, each carrying exact text (ADR-2635 "Round 12 architect verification", committed in `285a8aa05`; register `.claudetmp/signoffs/step2635-S1a-register.md`, architecture, round 6). It was the last architect round. Iteration 7 applies that text verbatim; nothing else in the design changes. Line numbers below are in this iteration-7 file.

| Condition | ADR ruling | Applied text | Landed in (section, lines) | Slice |
|---|---|---|---|---|
| C4 | R12-5 | `b`-only ancestors are A-ancestors (regular file: absent, no finding; directory: walked; link or special: exit 6; any other implying entry: D); D2 "Not `S_ISDIR`" exception; downgrade-table row with guard anchor GD9 (`:2371`); T2 checks GD9 exactly-once, non-comment, and that it is the only `_orphans+=` assignment; three C3 cases; this section's former "Observation, not fixed here" replaced by a pointer | D8 (335), D2 step 2 (127), D8 downgrade table (406), T2 (767), C3 (727), §10 observation (1008) | S1a-2 |

**File budget.** No condition adds a file. C1 to C3 land in `bootstrap/hos_install.sh`, `bootstrap/install_txn.py`, `tests/framework/test_install_txn_unit.py` and `tests/framework/test_install_containment.py`; C4 lands in `bootstrap/install_txn.py`, `tests/framework/test_install_txn_unit.py` and `tests/framework/test_install_checked_set_static.py`. All are already in the §0 lists. **S1a-1 stays at 10 files and S1a-2 at 7.**

**Startup-gap and affected sign-offs.** As the ADR's Round 12 architect verification records: R12-5 is a startup gap (the initial declaration should have settled it), and the worker annotates the `startup-artifact-gap` record on #2635. No S1a code exists, so no code sign-off is orphaned. code-review and security re-check D8 and D2 as a delta, together with the §10 sections; C1 to C3 are text-level changes within S1a-1 sections those lanes already re-check. The code-review delta lane confirms verbatim application.

### Iteration 7b change log (delta-review text fixes, 2026-12-15)

**Trigger.** The delta reviews of iterations 6 and 7 at `e690d91a4` (`.claudetmp/signoffs/step2635-S1a-r6-{code-review,security,reliability,process}.md`): code-review, security and reliability APPROVED with SHOULD_FIX and NIT items; pm-agent CHANGES_REQUIRED on MF-1 and MF-2. The architect's round-6 cap is spent, so iteration 7b applies text only: clarifications, listings and tests of mechanisms the architect already approved. An item that would change a mechanism or an ADR rule is deferred, not applied. Line numbers below are in this iteration-7b file.

| Item | Change | Landed in (section, lines) |
|---|---|---|
| pm SF-1 | ESC-3(a) states that clearing the `--pr` items (here and under ESC-3(q)) also approves departing from REQ-2.10; pm-agent records it after clearance. The REQUIREMENTS file is not edited | §7 ESC-3(a) (931) |
| pm SF-3 | R12-5 listed under a new "Iteration 7, S1a-2" bullet; "the R12-5 A-ancestor rule" added to ESC-3(a) | §5 (815), §7 ESC-3(a) (931) |
| code-review SHOULD_FIX-1 | T2's `_orphans+=` check matches the whole identifier, exactly one, at `:2371` | T2 (771) |
| code-review SHOULD_FIX-2 | GD1 to GD8 becomes GD1 to GD9 | D8 (411, 430), T2 (771, "GD1 to GD8 (and GD9, below)"), §6 (876), §9 (973) |
| code-review NIT-1 | Stale "needs architect verification" replaced by "verified in round 6, C1 to C4 applied in iteration 7"; the same for D3 step 2 and the §10 sign-off heading; a "Verified" pointer appended to the ADR Round 12 intro (no earlier ADR text rewritten) | Header (27), D3 step 2 (176), §10 (1007); ADR-2635 Round 12 intro |

**File budget.** No item adds a file. G8 lives in `tests/framework/test_install_containment.py`; every other change is text in this TD, plus the one-line ADR pointer and the prompt-artifact note. **S1a-1 stays at 10 files and S1a-2 at 7.**

**Startup-gap and affected sign-offs.** MF-1 is a listing gap in iteration 7 (a consequence of C1 not carried into §5 and §7), not a startup gap; no code exists, so no code sign-off is orphaned. The three approving lanes stand; pm-agent re-checks MF-1 and MF-2 as a text check, per its own note.

### Iteration 8 change log (#2654 ruling 3, ADR Round 13, 2026-12-15)

**Trigger.** The overseer's cross-vendor second review of PR #2675 at `64b571581` raised four HIGH findings. Under #2654 ruling 3, the PR was sent back for one fix round, limited to those four (PR #2675 comment, 2026-12-15T23:04Z). Line numbers below are in this iteration-8 file. This file's §11 statement that every line above it is verbatim from the source no longer holds for the lines listed here.

| Finding | Ruling | Change | Landed in (section, lines) | Slice |
|---|---|---|---|---|
| agy and overseer HIGH, logic error (ADR R12-5/C4, TD D8): a `b` entry under a declared F or A path re-types it D | R13-1 (architect verified (Round 13 architect verification, C5 to C7)) | A `b`-implied ancestor contributes A in merging. In the walk of a `b`-only entry every ancestor is an A-ancestor. A declared path keeps its type. The merging note says a `b` entry cannot cause an F/D conflict. Three C3 cases: `AGENTS.md/x` (exit 0), `audit/escalations/x` (exit 0), `prompts/README.md` a symlink (exit 6). The §5 iteration-7 bullet is extended | D8 (75), merging (171), C3 (421), §5 (494), §6 (553) | S1a-2 |
| codex HIGH CWE-61 (TD D11): a locale-sensitive bash class, and the comparison runs after the out-of-target read | R13-3 | `LC_ALL=C` on `_pack_requires`'s `grep` and `sed`. Python parses bytes, splits on `\n` and uses the six-byte class. A `_TXN_CLOSURE` membership test runs before any `pack.toml` read. The partial order lists every resolved pack. C7 adds U+00A0 and U+2003 cases under `LC_ALL=C.UTF-8`; T5 pins the order and the prefix | D11 bash (285-287), parsing (307), output (317), §3 (382), C7 (425), T5 (464), §5 (495), §6 (554) | S1a-2 |
| codex HIGH CWE-367 (ADR R12-3) | R13-2 | Applied in the S1a-1 TD ("Paired helper", S1). Here only in the shared §3 row | §3 (382) | S1a-1 |
| codex HIGH CWE-15 (ADR R11-5) | R13-4 (disputed) | No change. The rationale is in the ADR, for the overseer to weigh | Header (29) | — |
| Architect Round 13 verification | C5 to C7 | `b`-only entry defined for the A-ancestor walk; E beats A in merging; C3 mixed-entry case | D8 (75), merging (171), C3 (421) | S1a-2 |
| Iteration 8c: pm MF-1 (delta review at `026c2d859`) | R13-1, R13-3 | ESC-3(a) now says "the R12-5 A-ancestor rule, as amended by R13-1" and lists the byte-locale (`LC_ALL=C`) `requires` parsing (R13-3). Mirrored in the shared S1a-1 row | §7 ESC-3(a) (588) | S1a-1, S1a-2 |
| Iteration 8c: pm MF-2 | R13-3 | The §5 R13-3 bullet is replaced with pm's wording. Both outcomes are now stated: the line is ignored and dependencies are not installed (exit 0), or exit 1 with "invalid pack name". Both depart from AC-2c and are cleared under ESC-3(a) | §5 (495) | S1a-2 |
| Iteration 8c: code-review NIT-2 | R13-1, C5 | "In a `b` walk" becomes "In the walk of a `b`-only entry". The §5 iteration-8 clause is limited to a `b`-only entry | §5 (494), §6 (553), §10 (684) | S1a-2 |

**File budget.** No change adds a file. **S1a-1 stays at 10 files and S1a-2 at 7.**

**Startup-gap and affected sign-offs.** As ADR Round 13 records: R13-1 and R13-3 are startup gaps, and the worker annotates the `startup-artifact-gap` record on #2635. No S1a code exists, so no code sign-off is orphaned. R13-1: architect verified (Round 13 architect verification, C5 to C7); C5 to C7 are applied verbatim, and the code-review delta lane confirms that. code-review and security re-check D8, D11, C3, C7 and T5 as a delta. pm-agent re-checks the two §5 changes.

---

## 11. Split log (ruling 2635 D)

This file is part S1a-2 of TD-2635-S1a iteration 7b (`docs/v0.7.0/TD-2635-S1a-root-pin-lock-precheck.md` at `4c5bb4151`, 1063 lines), split under ruling "2635 D" (#2635, 2026-12-15T19:30Z). Every line above this section is a verbatim line of the source, except the title line and the header-table row "Split". The sibling part is `docs/v0.7.0/TD-2635-S1a-1-root-pin-lock-git-hygiene.md`. Line numbers below ("src N") are source line numbers.

**Decision locations.**

| Decision | File |
|---|---|
| D1 to D7 | `docs/v0.7.0/TD-2635-S1a-1-root-pin-lock-git-hygiene.md` |
| D8 to D13 | `docs/v0.7.0/TD-2635-S1a-2-checked-set-precheck.md` |
| D14, D15 | both files, split by bullet and table row (below) |

**Copied to both files** (verbatim, in full unless noted):

- src 2-61: header table, RISK block, Human Review Required, §0, §1, §2 heading. Basis: shared front matter (ruling).
- src 604-607: D14 heading and intro. Basis: serves both parts.
- src 608-608: D14 'Exit 6, link or special'. Basis: raised by the S1a-1 `read` (D2, U2, R1) and the S1a-2 `check`.
- src 609-611: D14 'Exit 6, wrong type (F3; R11-4)'. Basis: raised by the S1a-1 `read` leaf type test (D2 step 3, U2 directory leaf) and the S1a-2 `check`.
- src 613-613: D14 'Exit 1.' list heading. Basis: its sub-bullets are split.
- src 623-623: D14 'The others are given in D1, D5, D6, D10 and D11.'. Basis: names decisions in both parts.
- src 625-641: D14 closing paragraph; D15 heading, F2 decision text, 'Consumer docs' table header. Basis: D14 closing paragraph names the D11 exception and every S1a refusal; D15 is cited by §0 and §1 for both parts and the F2 gap text names the S1a-2 PR body.
- src 645-653: §3 heading, table header, rows `install_txn.py` and `hos_install.sh` (Part '1, 2'). Basis: explicit Part column '1, 2'.
- src 655-655: §3 row `bootstrap/README.md` (Part '1 (moves to 2 if S1a-1 needs a §5 slot)'). Basis: conditional part assignment; cannot attribute to one part with confidence.
- src 658-659: §3 rows `test_install_txn_unit.py`, `test_install_containment.py`. Basis: explicit Part column '1, 2'.
- src 661-685: §3 row prompt artifact; §3 'Must not change' list; §4 heading and shared intro. Basis: Part '1, 2'; the must-not-change list binds both code PRs.
- src 777-801: §4 'Mutation and tier'; §5 heading, intro, traced-test list, behaviour-change list heading. Basis: the HIGH tier and round-1 rule apply to both parts' U, C and T tests; the §5 trace covers both.
- src 816-818: §5 'Existing behaviour that S1a keeps' lead-in. Basis: serves both parts.
- src 822-839: §5 'If the coder's suite run…' rules; §6 heading; ADR §8 obligations table header. Basis: the rules name both parts' spare slots.
- src 848-848: §6 ADR §8 row 9 (§5). Basis: §5 is in both files.
- src 854-854: §6 ADR §8 row 15 (re-anchoring in D3, D7 and D8.6). Basis: cites sections in both parts.
- src 857-861: §6 Round 11 obligations heading and table header. Basis: serves both parts.
- src 866-867: §6 Round 11 rows R11-1/R11b-2 pairing; R11-1 split (§0). Basis: pairing: both parts set `_TXN_SHA256` (D1) and T1 is S1a-2's; split: §0 is in both.
- src 880-880: §6 Round 11 row PM-3, PM-4, PM-5/SEC-2, SEC-3 (D15). Basis: PM-3 lands in both parts' D15 rows; PM-4 in S1a-1's; PM-5/SEC-3 in S1a-2's.
- src 884-884: §6 Round 11 row NITs. Basis: cites sections in both parts (D6, D1, D7; D9, C6).
- src 886-890: §6 Round 12 obligations heading and table header. Basis: serves both parts.
- src 892-892: §6 Round 12 row R12-2. Basis: S1a-1 mechanism (§0) whose Where column also cites T1, an S1a-2 test.
- src 895-900: §6 'ADR §8 S1a files and acceptance' heading, header, row File list. Basis: §0 and §3 are in both files.
- src 903-909: §6 rows Static test (T1 to T6, S1) and AC-2c (§5); Issue ledger heading and header. Basis: Static test cites T (S1a-2) and S1 (S1a-1); §5 is in both.
- src 914-914: §6 ledger items 3, 4 and 6 (S1b). Basis: concerns neither part specifically; kept in both.
- src 916-916: §6 ledger #2659 F2 (D15). Basis: D15 is in both files; the gap is stated in both parts' docs.
- src 921-929: §7 heading, intro, table header. Basis: serves both parts.
- src 931-931: §7 ESC-3(a). Basis: explicit Part column 'S1a-1, S1a-2'.
- src 938-952: §8 Risk tier; §9 heading, intro, E-table header. Basis: §8 states 'Each part needs human approval'; serves both.
- src 954-954: §9 E2 (R11-2, applied in §1). Basis: §1 is in both files.
- src 960-964: §9 Round 11b heading and table header. Basis: serves both parts.
- src 966-966: §9 PM-2 (R11b-2). Basis: both parts set `_TXN_SHA256`; Applied-in cites T1 (S1a-2).
- src 969-971: §9 iteration-2 interpretations lead-in. Basis: serves both parts.
- src 976-978: §9 'Iteration 3 applied…'. Basis: serves both parts.
- src 980-990: §9 startup-gap check; §10 heading, trigger, table header. Basis: serves both parts.
- src 996-996: §10 iteration 6 row 6 (codex CWE-862, not changed). Basis: Slice column '—'; cannot attribute with confidence.
- src 1002-1007: §10 iteration 6 file budget, ADR Round 12, 'Needs architect sign-off' lead-in. Basis: each names both parts.
- src 1016-1024: §10 startup-gap paragraph; iteration 7 heading, trigger, table header. Basis: serves both parts.
- src 1029-1039: §10 iteration 7 file budget and startup-gap; iteration 7b heading, trigger, table header. Basis: each names both parts.
- src 1042-1042: §10 7b row pm SF-1. Basis: lands only in §7 ESC-3(a), which is in both files.
- src 1052-1052: §10 7b row code-review NIT-1. Basis: lands in the header (both), D3 step 2 (S1a-1) and §10 (both).
- src 1060-1063: §10 7b file budget and startup-gap paragraphs. Basis: each names both parts.

**Placed in this file only (S1a-2)**, by attribution:

- src 327-603: §2 D8 to D13. Basis: §0 row S1a-2; ruling assigns D8-D13 to S1a-2.
- src 618-618: D14 exit 1: invalid manifest path. Basis: D9 `.hos-manifest` validation is S1a-2 per §0.
- src 622-622: D14 exit 1: invalid `framework_consumer_files.txt` entry. Basis: tagged D8 a2; §0 row S1a-2 'the a2 validation'.
- src 644-644: D15 table row tagged S1a-2 (`docs/CUSTOMIZATION.md`). Basis: explicit Part column S1a-2.
- src 657-657: §3 row `docs/CUSTOMIZATION.md`. Basis: explicit Part column 2.
- src 660-660: §3 row `test_install_checked_set_static.py`. Basis: explicit Part column 2.
- src 723-776: §4 'Part 2' (C1-C10, AC-1 matrix, P1, DRY, M1, SRC1, K1, BF1, T1-T6). Basis: explicit '### Part 2' heading.
- src 806-806: §5 behaviour change: `.hos-manifest` TAB lines. Basis: explicit tag 'S1a-2'.
- src 814-815: §5 'Iteration 6, S1a-2' and 'Iteration 7, S1a-2' bullets. Basis: explicit tag 'S1a-2'.
- src 819-819: §5 kept: unknown-pack and cycle exits (D11). Basis: D11 is S1a-2.
- src 840-841: §6 ADR §8 rows 1, 2 (D8, D8.6/T2/T3). Basis: Where column cites S1a-2 sections.
- src 849-853: §6 ADR §8 rows 10 to 14 (D12, D9/C1, D13, D11, D13). Basis: Where column cites S1a-2 sections.
- src 870-870: §6 Round 11 row R11-4 (D8, C3). Basis: Where column cites S1a-2 sections.
- src 873-874: §6 Round 11 rows R11-7 (D8); architect r1 edit 8 (D8, D11, C10). Basis: Where column cites S1a-2 sections.
- src 876-876: §6 Round 11 row R11-4 'Guarded sites' (GD1 to GD9, T2). Basis: Where column cites S1a-2 sections.
- src 881-881: §6 Round 11 row SEC-4 (T2). Basis: T2 is S1a-2.
- src 885-885: §6 Round 11 row AD-6 architect r2 edit 2 (D11, D10, C5). Basis: Where column cites S1a-2 sections.
- src 901-901: §6 row AC-1. Basis: AC-1 is S1a-2 per §0.
- src 910-913: §6 ledger items 1, 2, 5, 7. Basis: explicit tag '**S1a-2**'.
- src 917-917: §6 ledger #2659 F3 (D8, C3). Basis: D8 is S1a-2.
- src 919-920: §6 ledger second-review CWE-862 (D9 'Scope'); AD-7 r10 ACL (e1/e2 check). Basis: D9 and the D8 e1/e2 rows are S1a-2.
- src 930-930: §7 ESC-2(2a). Basis: explicit Part column S1a-2.
- src 934-935: §7 ESC-3(n), ESC-3(o) S1a part. Basis: explicit Part column S1a-2.
- src 956-956: §9 E4 (R11-4, D8, C3). Basis: D8 is S1a-2.
- src 959-959: §9 E7 (R11-7, D8). Basis: D8 is S1a-2.
- src 973-973: §9 interpretation (ii) typing rule, GD1 to GD9. Basis: D8 and T2 are S1a-2.
- src 975-975: §9 interpretation (iv) closure walk before D10. Basis: D10 and D11 are S1a-2.
- src 991-992: §10 iteration 6 rows 1, 2. Basis: explicit Slice column S1a-2.
- src 998-998: §10 iteration 6 row 8. Basis: explicit Slice column S1a-2.
- src 1012-1012: §10 sign-off bullet items 1, 2, 8. Basis: items are Slice S1a-2 in the table.
- src 1015-1015: §10 'Observation (same class as item 1): resolved' (R12-5, C4). Basis: C4 is Slice S1a-2.
- src 1028-1028: §10 iteration 7 row C4. Basis: explicit Slice column S1a-2.
- src 1044-1044: §10 7b row pm SF-3 (R12-5). Basis: R12-5 is S1a-2 (§5 'Iteration 7, S1a-2').
- src 1050-1051: §10 7b rows code-review SHOULD_FIX-1, SHOULD_FIX-2. Basis: land in T2 and D8 (GD anchors).

**Placed in the sibling file only (S1a-1)**, so absent here: src 62-326, 612, 614-617, 619-621, 624, 642-643, 654, 656, 686-722, 802-805, 807-813, 820-821, 842-847, 855-856, 862-865, 868-869, 871-872, 875, 877-879, 882-883, 891, 893-894, 902, 915, 918, 932-933, 936-937, 953, 955, 957-958, 965, 967-968, 972, 974, 979, 993-995, 997, 999-1001, 1008-1011, 1013, 1025-1027, 1040-1041, 1043, 1045-1049, 1053-1059. The sibling's §11 gives the item and basis for each.

**Cross-reference edits: none.** No in-text reference was reworded. Every bare decision reference (`D2`, `D8`, `§2 D3` and so on) is resolvable through the "Split" header row and the decision-location table above, so no edit was needed for a reader to find the target; leaving them unedited keeps every body line verbatim. The front matter (including `§2 D3` in the "Line anchors" row and in §0) is copied verbatim as the ruling requires.

**Other notes.**

- The title line was adapted to the part name, and one header-table row, "Split", was added after "Change classification". Nothing else in the front matter differs.
- Section numbers (§0 to §10), decision numbers (D1 to D15), test IDs and guard anchors are unchanged. A section or table whose rows all went to the sibling keeps its heading only where the heading was copied to both files.
- Line numbers cited inside the copied text (for example the "Landed in (section, lines)" columns in §10, and "Line numbers below are in this iteration-6 file") refer to the source file at `4c5bb4151`, not to this file. They are left as they were, because the ruling permits no rewording.
- Blank lines and `---` separators are carried with the block they belong to; within a split table, the rows keep their source order. The `---` separator directly above this §11 heading was added with §11.
