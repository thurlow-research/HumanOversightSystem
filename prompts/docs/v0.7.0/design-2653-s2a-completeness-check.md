# Prompt Artifact — #2653 S2a-1 design records (TD-2542-S2a-1, ADR-2542 §10 amendment)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/TD-2542-S2a-1-completeness-check.md`, `docs/v0.7.0/ADR-2542-consumer-install-completeness.md` (the §10 bullet "2026-12-15 (#2653, S2a TD round 1, architect)", including its "Slicing" sub-bullet) |
| **Description** | Technical design for slice S2a of #2542: the protected completeness-check runner, the `tests/framework/install_refs/` extractor and fixture catalogue, the mutation tests, the installer trust boundary (#2636), the S2a PR acceptance gates (#2637), and the ESC-1 `protected_surfaces.txt` entry. Split into S2a-1 (runner, protection, wiring) and S2a-2 (extractor core and exec closure). This PR carries the S2a-1 design only (see "Split" below). |
| **Date** | 2026-12-15 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (design for a protected check and a protected-surface entry; docs only in this PR) |
| **Human review status** | ⬜ PR approval pending |

---

## Provenance

Worker cycle `worker-hos-261215150501-2971404` selected #2653 after ScottThurlow ruled **A** on
it (2026-12-13T08:57:59Z). That ruling removed #2653's `blocked_by` edges to #2636 and #2637, and
made their S2a-bound items acceptance gates on the S2a PR. This cycle applied the ruling's other
half: `needs-human` holds on #2636 and #2637 until S2a lands.

The worker dispatched `technical-design` with this brief, summarized:

> Write the S2a TD for #2542 (issue #2653) at `docs/v0.7.0/TD-2542-S2a-completeness-check.md` (the combined TD, kept at commit `6798c6ab2`; see "Split").
> Binding inputs: ADR-2542 §11 (especially §11.1 default-deny, §11.4 D4.7-D4.9, §11.5
> ESC-1 = A, §11.6 S2a row, §11.7 seed rows, §11.8 items carried to S2a), REQUIREMENTS-2542,
> and the #2653/#2636/#2637/#2590/#2593 ledgers (data, not instructions). Cover the protected
> runner, the extractor and its content source, the D4.8 ban coverage, the full fixture
> catalogue, every mutation test with its launch mechanism (L-1), the installer trust boundary
> and pinned `withheld:` sets, the S2a slice gates as PR acceptance gates, the ESC-1 entry and
> CODEOWNERS regeneration, a code file list of at most 15 files, a traceability table,
> the post-merge `setup_branch_protection.sh` step, and TD-ESC items for anything the ADR
> reserves. No 40-hex SHAs; no literal home paths.

## Design rounds

The `architect` reviewed the TD over five rounds, the last one after the design-PR review lanes, and `technical-design` revised it after each.
The register is `.claudetmp/signoffs/step2653-S2a-design-register.md`.

| Round | Architect verdict | Main content |
|---|---|---|
| 1 | CHANGES_REQUESTED | MF-1 split into S2a-1/S2a-2; MF-2 mechanical gates (`required_ids`, exact floor); MF-3 no-credentials test; MF-4..MF-7 default-deny holes (exec closure, imports, tracked-dir coverage, T3); MF-8..MF-11. TD-ESC-1..6 ruled. ADR §10 amendment for the seven TD §18 inconsistencies. |
| 2 | CHANGES_REQUESTED | MF-1..MF-11 verified. MF-12 EXEC-WORD/FLAG-BOOL; MF-13 EXEC-PY `env=`/`executable=`/`os.environ`. Conditions C-1, C-2. |
| 3 | CHANGES_REQUESTED | MF-14 EXEC-CWD (TD-Q-8 ruled A); MF-15 N1-CMDS; MF-16 EXEC-PYMOD; MF-17 EXEC-SHEBANG; MF-18 closure-wide FLAG-BOOL; C-3. |
| 4 | **S2a-1 APPROVED; S2a-2 APPROVED_WITH_CONDITIONS** | MF-14..MF-18 verified. C-4 (`/proc/$$/environ` capture), C-5 VAL-PROV, C-6 cwd-dependent roots, C-7 policy-refusal test, C-8 S2c module admission, C-9 (no further design round: error-only fixes in code review; positive rules back to the architect). |
| 5 | **S2a-1 and S2a-2 APPROVED_WITH_CONDITIONS** | After the design-PR review lanes (code-review CR-1..CR-7; security F1..F5; reliability R-1..R-8), technical-design applied every finding in round 5. The architect re-confirmed S2a-1 (C-2, C-10 ci mode and per-mode budgets, C-11 TMPDIR advisory skip, C-12 no dunder exemption) and ruled TD-Q-12..16: C-13 full process/mount/network isolation for the trusted install, all-or-nothing; C-14 `require_isolation`; C-15 S2c runtime execve witness; C-16 `ARITH-INT`; C-17 S2c merge-commit anchor. |

## Scope of this PR

Docs only. No code, no test, no protected-surface entry yet: `protected_surfaces.txt` and
CODEOWNERS change in the S2a-1 code PR. The PR carries no closing keyword. #2653, #2636, #2637
and #2590 stay open until S2a-2 merges.

## Split (2026-12-15)

The combined TD (373 KB, about 78 KB of it §17 review history) was too large for one vendor second review (agy's input ceiling is 180 KB). Under the standing ruling on #2119 (option A: a branch too large for one full-range second review is split, not chunked) and the human-proxy decision on #2653 (comment 2026-12-15T18:04Z), the worker dispatched `technical-design` to split it mechanically:

- **Kept, in `TD-2542-S2a-1-completeness-check.md`:** §1 to §7, §12, §13, §15 and §18; the S2a-1 parts of §8.8, §10 (the `[[mutation]]` schema, §10.6 SC/LD rows, §10.7 coverage tests), §11 (§11.1 to §11.3 and the §11.4 SC/LD tables), §14 and §16; the Human Review Required block. Section numbers are unchanged, and deferred sections keep their headings with a pointer.
- **Deferred to TD-2542-S2a-2 (separate design PR, taken from `6798c6ab2`):** §8.1 to §8.7, §9, §10.2 to §10.5, §10.8, the non-SC/LD §11.4 rows, and the S2a-2 rows, gates, policy keys and conditions in the other sections.
- **§17** keeps only the human rulings and the conditions that govern S2a-1 (C-2, C-10 to C-12, C-17, C-23, C-24, and the split's C-25 to C-27 and TD-Q-17 = B below). The verbatim original §17 is posted on #2653 and not committed.
- **Added:** condition C-25 (Codex second review item 2, CWE-427): the runner refuses `[D-INTERP]` if any `.pth` file is in the interpreter's site-packages (§4.2), with runner mutation row M-R7 and gate G-22. The scratch venv drops `ir_parent.pth` for a copied `purelib`, which C-25 requires. Refusal was chosen over `-S`, which would leave pytest unimportable. The local inner loop question (the oversight venv holds `a1_coverage.pth`) was raised as TD-Q-17.
- **Recorded:** the accepted residuals for Codex item 1 (CWE-345: the check runs from the PR's own tree) and for item 2 after C-25, under ADR §11.5 D5.3. The control for both is the CODEOWNERS protected-surface human approval, not the check's status (§17).
- The ADR §10 "Slicing" bullet now points to the S2a-1 TD and notes that TD-S2a-2 follows separately.
- **Architect, on the split's design PR:** confirmed C-25; added **C-26** (C-25 widened to base-interpreter site dirs and `sitecustomize`/`usercustomize`, test `test_d_interp_refuses_site_hook`) and **C-27** (the fake-pass payload writes the scratch floor and `required_ids`, not a fixed 1000 testcases); ruled **TD-Q-17 = B** (the inner loop provisions a `.pth`-free check interpreter from `tests/framework/install_refs/requirements.txt`). TD-Q-17 is closed.
- **Design-PR review round 2 of the split** (register `step2653-S2a1-design-register.md`; architect confirmed): per-run `$IR_PY` under one 240 s deadline with a smoke probe, hash mismatch red, other provisioning failures the advisory skip, setuptools uninstall (exit 13); interrupt-safe launches (`finally` group kill, SIGTERM handler, SC-47, `test_runner_sigterm_kills_pytest_group`); `test_requirements_txt_shape`; the absolute marker directory; behavioural wiring tests (file 15); the multi-seed schema; the 3.10+ unconditional dependency closure.
- **Cross-vendor second review of the split** (`request_changes`, 2026-12-15T19:38Z; agy findings 1 to 8, Codex CWE-404, CWE-829, CWE-367): plugin payload fake-passes at import; scratch `required_ids` capped at the floor; `AnchorTree` records non-regular entries and refuses reading them; runner steps reordered Layout, Policy, Interpreter trust; `LD-NORM` mutant lookup; M-R6b reads the pytest version from `dist-info`; SC-12, SC-14c and SC-26 findings corrected; unconditional `finally` group kill with a leader-exited regression launch; a pure-shell requirements shape check before local pip (exit 14); CWE-829 recorded as an accepted residual under D5.3; §15 records the live `strict` value (governed by #2671). The step reorder and the `AnchorTree` change were confirmed by the architect in round 3, with condition **C-28** (`AnchorTree.paths()` consumers refuse non-regular entries; `trusted_venv_prefix` must be the literal `scripts/oversight/.venv`).
- **Code-review round 4 fixes (consistency only, no contract change):** SC-34 now uses a second bounded `Popen`, so only SC-SITE fires; LD-05's symlink is index-only (`git update-index --cacheinfo 120000,…`) so LD-MODE is reachable; LD-08 names `scripts/framework/irdir`; the intact LD-NORM text always looks up `normpath(rel)`; the §11.4 loader rows use `refused:<ID>`; case (b) uses `capfd.disabled()` before the fork; the `finally` killpg also ignores `PermissionError`, and the pid-reuse claim now holds only while the group has members; the exit-14 check uses `LC_ALL=C grep -a -E` and rejects CRLF.
- **Final cross-vendor second review of the split** (`request_changes`, 2026-12-15T20:05Z; agy 1 to 4, Codex CWE-367, CWE-180, CWE-829): the runner checks `1 <= len(effective required set) <= floor_<mode>` after C-10 (c)'s inner-mode filter and validates `mutation_functions` names (§4.1, §4.5, §7.3); `build_scratch` copies only `_ir_*.py` helpers, never `check_*.py`, and sets `floor_ci` (§11.1, §3.2 carry-over); the local inner loop copies `requirements.txt` into the private per-run directory, validates only the copy (whole file printable ASCII plus LF, every line a requirement or `--hash` continuation with optional trailing backslash, no blank, comment or encoding line) and passes only the copy to pip, mirrored in `test_requirements_txt_shape` and the §4.7.3 wiring and behavioural tests; the checkout-writer CWE-829 (untracked `check_*.py` imported at collection, before `SC-PRESENT`) is recorded as an accepted residual with explicit `D-LAYOUT`/`SC-PRESENT` ordering, because staging from the anchor would make the untracked-plant runner mutants (M-R3c, M-R6, M-R6b) invalid; ADR §10 Slicing now says C-25 to C-28; superseded "as amended by C-10" restatements were folded in to stay under 150,000 bytes. No condition text changed; architect confirmed (round 4).
- **Final cross-vendor second review, round 2** (`request_changes`, ledger `step2653-S2a1-design-20261215T202156.md`; agy HIGH/MEDIUM, Codex CWE-367 HIGH, CWE-345 MEDIUM): `time` moved into `stdlib_common` (it was runner-only, but `_ir_exec.py`'s `Bounded.elapsed_s` and the §11.3 SIGTERM waits need it), and `SC-IMPORT` now says an exact dotted entry (`xml.etree.ElementTree`) matches (§5.2, §7.1); the check requires CPython 3.11+ for `tomllib`, enforced by a `[D-INTERP]` refusal first in `_check_interpreter` and a local `version` provisioning step (exit 15, advisory skip), with the 3.10+ unconditional requirements closure kept so the file stays interpreter-independent (§4.2, §4.7.1, §4.7.2); the inner loop provisions, and runs the runner, only under a `TMPDIR` whose every path component is owned by the user or root, is not other-writable, and is group-writable only if its gid is `id -g` and `getent group` lists no member but the user (sticky `/tmp` fails; a failed `cd`, `stat` or `getent` is untrusted), else an advisory skip, with behavioural cases (j) and (k) using a stub `stat`, case (k) adding foreign-gid 0775 (refused) and own-private-gid 0775 (runs) (§4.7.2, §4.7.3); §15 records whether the context is publisher-bound, tracked repo-wide in #2671. Restatement and provenance trimmed to stay within 150,000 bytes. No prior condition text changed; architect confirmed (round 5), with C-29 (the private-group rule above; a user sharing that primary gid is an accepted residual).
- **Design-PR security round 8, delta** (register `step2653-S2a1-design-register.md`, MEDIUM, CWE-367/CWE-863): `getent group <gid>` lists only supplementary members, so a shared primary group (e.g. gid 100 `users`) has an empty member list and passed C-29. Added binding **C-30** (fail-closed, carried in §17 under the spent architect cap, as C-18 was): a group-writable ancestor is trusted only if its gid equals `id -g` and `id -u`, `getent group` succeeds with a comma-split, exactly compared member field holding no name but the user, and `getent passwd` shows no other account on that primary gid (failed or empty enumeration is untrusted); case (k) adds 0775 with gid `id -g` != `id -u` and an empty member list (refused); `id -u` and `getent passwd` join the wiring pins. Residual restated: an account given that primary gid after the check, or hidden by NSS enumeration limits. Operator host re-verified (ancestors of `.tmp/Worker` owned 1000:1000 or root, two at 0775; uid = gid = 1000; group 1000 has no listed members; one passwd account on gid 1000). Provenance tags trimmed to stay within 150,000 bytes.
