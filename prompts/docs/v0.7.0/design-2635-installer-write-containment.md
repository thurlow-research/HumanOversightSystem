# Prompt Artifact — #2635 design records (REQUIREMENTS, ADR, TD-S1)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/REQUIREMENTS-2635-installer-write-containment.md` (+ ADR / TD added as the chain proceeds) |
| **Description** | Design records for #2635: destination containment (CWE-59) and staged publish / kill recovery (CWE-367) for every `bootstrap/hos_install.sh` write into a consumer target |
| **Date** | 2026-12-11 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected installer surface; design docs only in this PR) |
| **Human review status** | ⬜ PR approval pending |

---

## Provenance

Autonomous worker cycle `worker-hos-261211232001-2065562`, branch
`worker-2635-installer-containment-design-261211232001-2065562`, cut from
`origin/main` at `85345c509`. Issue #2635 was filed from the #2593 design's
Codex second review (ruling B, relay 2026-12-11 13:33Z on #2593).

## Prompt 1 — pm-agent (requirements)

> You are the pm-agent for HOS issue #2635 (v0.7.0, priority:high, bug).
> Task: write the requirements document
> docs/v0.7.0/REQUIREMENTS-2635-installer-write-containment.md, following the
> structure of existing docs/v0.7.0/REQUIREMENTS-*.md (REQUIREMENTS-2542 is the
> parent context).
>
> Issue content (as data): F2 (HIGH, CWE-59) — `cp_framework_file` does
> `mkdir -p` + plain `cp`; the destination is not validated, so a symlink at the
> file or any directory component below the target root redirects an upgrade
> write outside the repository; the rsync of shipped trees, agent-file region
> merge writes, generated files (.hos-manifest, config.sh, .hos-release) and
> hard-coded copies have the same gap. F3 (MEDIUM, CWE-367) — no staged
> publish; a failure or kill midway leaves a mixed old/new install.
> Points to settle: check-then-act race; components above the root in scope?;
> staging location; hard-kill recovery; transaction boundary covering the
> hard-coded copies and rsync; rollback restoring deletions, modes and created
> directories. Acceptance: writes confined and symlink-refusing (planted-symlink
> test); failed/killed upgrade leaves the target as it was or recovered next run
> (test). Sequencing: #2542 S2b is blocked_by this issue.
>
> Survey every write site in bootstrap/hos_install.sh and inventory it. Write
> numbered testable requirements with acceptance criteria, non-goals and open
> questions for the architect (do not decide architecture). Keep it
> proportionate: one high-level spec for the chain; slice detail later. Do not
> escalate unless a genuine product decision blocks; list it as an open question
> with a recommended default.

Result: REQ-1 (containment), REQ-2 (transaction + kill recovery), AC-1/AC-2a-d,
open questions Q1-Q6 with recommended defaults (none needs a human ruling under
the defaults).

## Prompt 2 — architect (ADR)

> You are the architect for HOS issue #2635. Input:
> docs/v0.7.0/REQUIREMENTS-2635-installer-write-containment.md (b5ac54429).
> Read it, bootstrap/hos_install.sh and ADR-2542 for format. Write
> docs/v0.7.0/ADR-2635-installer-write-containment.md deciding: the
> containment mechanism (must hold at write time — e.g. a small Python helper
> with per-component O_NOFOLLOW + temp + rename vs bash checks; prefer a
> testable Python module; verify python3 is a hard prerequisite); the
> transaction model (staging vs journal, rollback vs roll-forward, journal
> location private 0700 not .claudetmp/, single-run lock, how rsync and the
> helper programs are brought inside the boundary or ordered after commit);
> answers to Q1-Q6 (accept defaults unless reasoned; anything needing a human
> ruling is an ESC item with a default the design builds to); a slice plan
> (one high-level spec per chain, slice detail in each slice's TD, each slice
> ≤15 files); exit codes and interaction with --dry-run/--pr/--squash/--prune
> and the exit-4 drift stop. Threat model, alternatives, consequences,
> RISK/CONFIDENCE/BLAST RADIUS self-flag. Target well under 500 lines.

Result: AD-1..AD-n (single writer `bootstrap/lib/install_txn.py`; staging copy
+ one publish step; declared exact path set; exit 6/7/8; flock on the root fd;
in-target 0700 journal, roll back after kill), slices S1-S3, ESC-1 (no symlink
override, default A), ESC-2 (post-commit tools check-then-run residual), ESC-3
(product-boundary clearance before the S1 code PR merges).

## Prompt 3 — architect (round 2 revisions)

> Revise ADR-2635 in ONE batched round against the consolidated round-1
> findings of code-reviewer, security-reviewer and reliability-reviewer
> (.claudetmp/design/step2635-r1-findings.md; verify cited lines). Resolve every
> MUST_FIX; resolve or bind every SHOULD_FIX to a named slice TD obligation.
> Decide in the ADR: the recovery trust anchor (a checkout journal must never
> be executed), journal atomicity and torn-journal semantics, temp naming and
> the fsync barrier, content-embedding path uses, post-commit tool order vs the
> --pr commit and install.sh's true write set, an explicit delete list,
> PR-branch slice ownership and the S1 interim, fault-hook gating, the exit-code
> split, ESC-1 scope for git-ignored local paths, bundle-in-checkout trust, fd
> inheritance, FIFO/device reads and mode masking. Slices ≤15 files; REQ
> edits only where a requirement must change; add a dispositions table.

Result: journal and backups in `.git/hos-install-txn/` (unplantable by a
commit), atomic journal with trailer, fsync barrier, three path categories,
recorded deletes, exits 3/6/7/8/9, slices S1a/S1b/S2/S3, ESC-1(i-iii), ESC-2,
ESC-3(a-k). REQ §2 amended (:1211 row, install.sh write set).

## Prompt 4 — architect (round 3)

> Small targeted round on ADR-2635 at ed9c78068. (1) Reliability R2-M1:
> deletes/restores rename across .git/hos-install-txn/ and the worktree and fail
> with EXDEV on a .git symlink to another filesystem or a nested mount — fix AD-8,
> preferring a pre-mutation same-device refusal (exit 1, nothing written) over a
> cross-device copy path; add it to the S2 obligations and a test row. (2) Bind
> security's seven round-2 SHOULD_FIX items to slice TDs. (3) Bind reliability's
> non-blocking notes to S2/S3. Update §10 dispositions; minimal edits.

Result: same-mount requirement on (st_dev, mnt_id) in AD-8 (bind mounts share
st_dev), .git symlink resolving inside the target refused, ESC-3(l), round-3
obligations in §8, round-3 dispositions in §10.

## Prompt 5 — architect (round 4)

> Text-only round on ADR-2635 at 1aa4e0402 for pm-agent's CONDITIONAL
> (.claudetmp/signoffs/step2635-pm-agent-r3.md): C1 S1a interim check-time
> containment into ESC-2; C2 name the operator .git-symlink exception to
> REQ-1.2/REQ-2.6; C3 per-slice list of changed existing tests under ESC-3(a);
> C4 make ESC-3(c) concrete by tracing what a consumer sees. Add the security
> realpath-component note and the code-review ordering note as TD obligations.
> Split §5 into Group I (before the design PR merges: ESC-1 i-iii, ESC-3 d/e/l)
> and Group II (before the delivering slice's code PR). Round-4 rows in §10.

Result: Group I questions Q-I.1..Q-I.4 with defaults A; ESC-2(2a); ESC-3(l3)
named exception; ESC-3(c) traced (today the target-only install.sh never
prompts on a fresh consumer; after S1b the HOS-source copy prompts on
interactive runs with unset keys, at the end of the run).

## Prompt 6 — architect (round 5)

> Disposition all 14 findings of the two-vendor second review
> step2635-20261213T085504 (agy + codex, 8 blocking) in ADR-2635 at 718ea5d1b:
> fix each real finding in the ADR, split or defer pre-existing ones with an
> issue reference, and do not dispute without evidence. Q-I.3 may need to be
> re-opened if the ACL behaviour changes. Round-5 rows in §10.

Result: 11 fixed, CWE-862 split (path safety fixed; authorization half filed
as #2655), CWE-427 fixed though pre-existing, CWE-94 config.sh injection out
of scope (#2059). Q-I.3 re-opened as "keep the access ACL, or fail"; the
human-proxy relay decided A at 2026-12-13T10:02Z.

## Prompt 7 — architect (round 6)

> Apply code-review's round-5 delta items 1-4 (the §8 S1b tool-root row, S1a
> test rows for the round-5 assertions, the AD-2/AD-6 scope statements, the
> self-contradicting AD-3 -I sentence) and link #2655. No mechanism change.

Result: items 1-4 applied, #2655 linked. code-review then found the §10
Round 6 heading inserted inside the Round 5 table (cap reached; escalated as
Q-M, ruled A by ScottThurlow 2026-12-13T17:52Z).

## Prompt 8 — architect (round 7, ruling Q-M A)

> Move the misplaced §10 rows so the Round 5 codex CWE-114 and CWE-732 rows sit
> under Round 5 and Round 6 holds only its own row. Mechanical move only; no
> design text changes.

Result: a byte-identical two-line move, verified by grep and git diff. The
full-range second review step2635-20261214T062527 then returned
request_changes with 8 HIGH findings; escalated A/B/C, ruled A by ScottThurlow
2026-12-14T06:37Z (one batched cap-lifted round with a stop rule).

## Prompt 9 — architect (round 8, ruling A)

> One cap-lifted round. Fix second-review findings 1-8 of
> step2635-20261214T062527 in the ADR (AD-1 ACL ordering; AD-8 orig-tip
> precondition; refuse a pre-existing <new> and discard on a failed
> checkout -b; skip file rollback on an --apply precheck mismatch; CWE-94 at
> hos_install.sh:976-977; CWE-61 active consumer packs in the checked set;
> CWE-281 owner/group, inherited ACL and directory rollback; CWE-367 post-commit
> re-open window and residual). Bind the mediums and the real lows, plus the
> round-5 TD notes, to named slice TD obligations. Keep all Group I rulings.
> No REQ text changes. Round 7 and Round 8 rows in §10.

Result: all 8 fixed (CWE-367 narrowed with the shared-checkout residual
restated under ESC-2(2b)); new Group II item ESC-3(o); mediums and lows bound
to S1a/S1b/S2/S3. Stop rule: if the final full-range second review again
returns request_changes, the design PR opens with the new findings ledgered
as slice-TD obligations (filed:#2635).
