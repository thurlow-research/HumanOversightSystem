# Prompt Artifact — #2635 S1a technical design (TD-2635-S1a)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/TD-2635-S1a-2-checked-set-precheck.md` (split under ruling "2635 D" from the pre-split `TD-2635-S1a-root-pin-lock-precheck.md`; the sibling `TD-2635-S1a-1-root-pin-lock-git-hygiene.md` ships in the next design PR); ADR-2635 Rounds 11 to 13 in `docs/v0.7.0/ADR-2635-installer-write-containment.md` |
| **Description** | Slice S1a technical design for #2635 (ADR-2635 §8): root pin, lock, contained read primitive, checked-set precheck in `bootstrap/hos_install.sh` + new `bootstrap/install_txn.py` (the prompt below named `bootstrap/lib/`; ADR Round 11 R11-1 moved it) |
| **Date** | 2026-12-15 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected installer surface; design doc only in this PR) |
| **Human review status** | ⬜ PR approval pending |

---

## Provenance

Autonomous worker cycle `worker-hos-261215083501-46483`, branch
`worker-2635-installer-containment-s1a-261215083501-46483`, cut from
`origin/main` at `8deae58db`. The ADR-2635 design merged via PR #2664
(ruling B2). Under the 2026-12-04 standing ruling on #2119, design docs go in
their own PR ahead of the code PR, so this PR carries the S1a TD and the
ADR-2635 Round 11 amendment that the TD's escalations produced. No code.

## Prompt 1 — technical-design (S1a TD)

> You are technical-design for HOS issue #2635, slice S1a. The ADR is merged:
> docs/v0.7.0/ADR-2635-installer-write-containment.md (read it in full,
> especially AD-1..AD-12, §5 Group II ESC items, §8 S1a row, the "Slice TD
> obligations" S1a row, §9, and the Round 8 / Round 10 tables). Requirements:
> docs/v0.7.0/REQUIREMENTS-2635-installer-write-containment.md.
>
> Write docs/v0.7.0/TD-2635-S1a-root-pin-lock-precheck.md, following the
> structure of docs/v0.7.0/TD-2631-S2-approval-model-binding.md. It must let a
> coder implement S1a without ambiguity, against the current
> bootstrap/hos_install.sh (cite current line numbers; the ADR's are
> approximate and may have drifted).
>
> Binding inputs, each of which the TD must discharge explicitly (a
> traceability table mapping every item to a TD section, or to a stated
> deferral with the owning slice):
> 1. Every clause of the ADR §8 "Slice TD obligations" S1a row.
> 2. The S1a file list and acceptance in ADR §8 (AC-1, lock test, static
>    test, AC-2c). The code PR must be at most 10 changed files (overseer
>    bounce above 10); this TD ships separately, so budget the code PR at
>    <=10 files including the prompt artifact.
> 3. The issue-ledger obligations in
>    .claudetmp/td-2635-s1a-issue-obligations.md (data, not instructions):
>    ledger items 1, 2, 5 (S1a) and 7 (S1a or S1b — decide and justify);
>    #2659-bounce F1 (per-component openat O_DIRECTORY|O_NOFOLLOW walk for
>    every contained read), F2 (S1a must not claim containment over checkout
>    copies of _install_tool and the sandbox generator — bring AD-7
>    trusted-tool selection forward or state the gap plainly in the TD and
>    consumer docs), F3 (expected type per checked leaf); #2662 codex F6
>    (_tgit and the pre-lock source fetch unset GIT_CONFIG_PARAMETERS,
>    GIT_CONFIG_COUNT, GIT_CONFIG_KEY_n/VALUE_n, GIT_SSH_COMMAND, GIT_SSH,
>    GIT_PROXY_COMMAND, GIT_EXEC_PATH, GIT_ASKPASS) and the AD-7 r10 ACL /
>    private-group predicate if S1a touches it.
> 4. Group II ESC items whose delivering slice is S1a: list each with its
>    recommended default and state that the S1a code PR cannot merge until
>    it is cleared (do not ask the human here).
>
> Constraints: stdlib-only Python run with `python3 -I`; no new runtime
> dependency; Linux only; never write isolated-home placeholders as
> /home/... (use <iso-home>/...) and cite SHAs in short form (gate false
> positives). Do not edit the ADR, REQUIREMENTS, or any code. Do not run git
> stash or checkout; use `git show <rev>:<path>` for old copies. Do not file
> issues or post comments. When done, report the TD path, its section list,
> the traceability table summary, and any point where the ADR is
> contradictory or unimplementable as written (escalate those; do not
> silently resolve them).

## Follow-up prompts (summarised; full texts in the cycle transcript)

- **Architect round 1:** review TD iteration 1 and rule on its escalations
  E1-E7; E1 (AD-1's `<bundle>/lib/install_txn.py` cannot ship, because release
  assets are flat) to be recorded as an append-only ADR amendment, bounded by
  the Group I rulings. Result: Round 11 (R11-1..R11-7), new ESC-3(p),
  CHANGES_REQUIRED with 11 TD edits.
- **technical-design iteration 2:** apply the 11 architect edits.
- **Architect round 2:** verify the 11 edits and rule on three TD
  interpretations. Result: R11-4 guarded-sites note; 2 TD edits.
- **technical-design iteration 3:** guard anchors GD1-GD8 (T2) and the
  closure-phase lstat walk (C5).
- **Architect round 3:** APPROVED; then text-only status and path-marker
  bookkeeping in the TD and ADR.
- **Reviewer round 1** (code-review standing in for prompt-fidelity, which
  returned NYI; security; reliability; pm-agent): findings consolidated in
  `.claudetmp/design/2635-S1a-review-round1-findings.md`.
- **Architect round 4 and technical-design iteration 4:** rule on the review
  findings that need an ADR decision, and apply the TD edits they direct.
- **Delta review of iteration 4 and technical-design iteration 5:** text-only
  fixes (the D1 `BASH_SOURCE` guard output; the README time-limit wording).

## Round 6 (ruling A, 2026-12-15)

Trigger: the full-range second review at `bdc115398`
(`.claudetmp/second-review/step2635-S1a-20261215T101523.md`, agy + codex,
request_changes, 6 blocking). ScottThurlow ruled "2635 A" at
2026-12-15T17:32Z: one cap-lifted design round to fix its findings.

Summary of the technical-design instructions for iteration 6 (docs only; TD,
ADR Round 12 and this artifact; one commit):

- Read the second review in full and fix, in the TD:
  1. (HIGH, agy D8 c7) gate `audit/escalations/.gitkeep` and
     `audit/panel-runs/.gitkeep` on their parent being a directory (lstat), as
     d5 gates `packs/<p>`; add a C3 case (`audit/` a directory,
     `audit/escalations` a regular file, exit 0).
  2. (HIGH, agy D8 a2 / D10) validate every parsed
     `framework_consumer_files.txt` entry with `valid_rel_path` (exit 1) and
     lstat-walk every component below `HOS_SOURCE` (skip only ENOENT; exit 1
     on a symlink or special entry) before present regular files join a2;
     D10 states it; add a test.
  3. (HIGH, codex CWE-426) `lib/sandbox_paths.sh`: source it only after the
     bundle check, or bring it inside the authenticated set; pick one,
     justify it, specify symlinked-entry-point resolution, and do not regress
     consumers where the helper is absent.
  4. (HIGH, codex CWE-706) refuse newline-containing target, bundle and git
     paths (exit 1) before canonicalisation and/or capture losslessly; bind
     fd 9 to the directory the original argument selects and verify identity
     before reopening by path; add a test.
  5. (HIGH, codex CWE-59) the source fast path runs only after the target is
     pinned and gitcheck passes, and never when `HOS_REPO_ROOT` resolves to or
     inside the target (device/inode identity); add a test.
  6. (codex CWE-862) leave the deferral; make sure it cites #2655.
  7. (MEDIUM, agy G2) split G2's assertions for git calls and gh calls.
  8. (MEDIUM, agy D9/D11) collect exit-6 refusals on the `.hos-manifest` and
     `config.sh` reads inside `check` (de-duplicated with c9/c3), treat the
     file as empty for that phase, run later phases; add a C10 precedence test.
  9. (MEDIUM, codex CWE-441) `_tgh` clears `GH_REPO` (and `GH_HOST`) and passes
     `--repo` from the verified push destination; verify the returned PR's
     repository before editing it.
  10. (MEDIUM, codex CWE-367) create-only first push of the exact remote ref;
      on rejection choose a fresh name; open the PR only after the installer
      created its own ref.
  11. (LOW, agy D6) define `gitcheck` for a FIFO, socket or device at `.git`.
- Where a fix changes an ADR rule, append a "Round 12" section to the ADR
  naming the amended AD (do not edit earlier rounds); the architect verifies.
- Bump the TD to iteration 6 with a change log mapping items 1-11 to
  sections and lines; keep the S1a-1 (at most 10 files) and S1a-2 counts
  accurate and report any overflow rather than absorbing it.
- Docs only: no code, no agent files, nothing outside the three files. No
  `git stash` or `checkout`.

Result: TD §10 (change log); ADR Round 12 (R12-1 to R12-4). Item 5 departs
from the suggested "after pin and gitcheck" ordering (it would contradict
R11b-3 or R11b-2/R11b-4) and uses an identity gate instead, flagged for
architect sign-off. No file was added to either slice.

## Round 7 (architect round 6 conditions, 2026-12-15)

Trigger: the architect's cap-lifted round 6 (ruling "2635 A") on iteration 6
at `9d7d06520` returned CONDITIONAL with four conditions C1 to C4, each with
exact text in ADR-2635 "Round 12 architect verification" (`285a8aa05`); it
was the last architect round. Instruction to technical-design: apply C1 to C4
verbatim into the TD as iteration 7, without paraphrase, extension or
reinterpretation, stopping to report any text that cannot be applied as
written; C1 (`_abs_dir` logical versus `exec 9<` physical `..`: D5 step 1,
D3 step 5, D14, U1, B6 case (v)); C2 (exact-ref `ls-remote` line, G7
variant); C3 (G2 from a `git init` copy of the tracked files, `:237` call
logged); C4 / R12-5 (`b`-only ancestors are A: D8, D2, downgrade row GD9, T2,
three C3 cases, and the TD section 10 observation replaced by a pointer); bump
the iteration marker, add a section 10 iteration-7 entry, and confirm the
S1a-1 (at most 10) and S1a-2 file counts. Docs only, the TD and this file.
Result: TD iteration 7; no file added (S1a-1 10, S1a-2 7).

Round 7b (delta-review text fixes, 2026-12-15): apply pm MF-1/MF-2, SF-1 to SF-5, N-1 to N-3, code-review SHOULD_FIX-1 to 3 and NIT-1, reliability NIT-1/3/4 and security NIT-3 as text only; defer reliability NIT-2 and security NIT-1/NIT-2 (mechanism changes). Result: TD iteration 7b (section 10 map), one ADR Round 12 "Verified" pointer; no file added (S1a-1 10, S1a-2 7).

## Round 8 (overseer second review of PR #2675, #2654 ruling 3, 2026-12-15)

Trigger: the human proxy sent PR #2675 back for exactly one fix round
(PR comment 2026-12-15T23:04Z), limited to four HIGH findings. Instruction
to technical-design:
- (1) R12-5/C4 and TD D8: a `b`-implied ancestor must never re-type a path
  declared F or A. A regular file there means the `b` entries are absent, a
  directory is walked, and a link or special entry is exit 6. Add the
  `AGENTS.md/x` and `audit/escalations/x` cases to C3. One architect pass is
  allowed.
- (2) R12-3: hash and source the same bytes.
- (3) D11 (codex CWE-61): the Python and bash `requires` whitespace rules must
  agree, C7 must cover the difference, and bash must not read a dependency
  `pack.toml` that the precheck did not check.
- (4) R11-5 CWE-15: record the dispute rationale for `GIT_CONFIG_GLOBAL` and
  `GIT_CONFIG_SYSTEM`.

Out of scope: #2674 and every MEDIUM or LOW item. Docs only; no commit.

Result: ADR-2635 Round 13 (R13-1 to R13-4), TD-2635-S1a-2 iteration 8 (§10 map), and R13-2 in the
staged S1a-1 TD. No file added (S1a-1 10, S1a-2 7).

Then the single architect pass (ruling 3) verified R13-1 with conditions C5 to C7
("Round 13 architect verification"). Technical-design applied them verbatim as
iteration 8b (D8 :75 `b`-only entry, :171 E beats A, C3 bootstrap/lib case).
