# Release Planning

Forward-looking release plans for HOS development. Each file captures the theme, bucket rationale, feature list, triage criteria, and open decisions for a release.

| File | Release | Theme | Status |
|------|---------|-------|--------|
| [v0.4.0.md](v0.4.0.md) | v0.4.0 — Autonomous Worker | Make the loop truly autonomous | ✅ **Shipped** 2026-06-20 |
| [v0.4.1.md](v0.4.1.md) | v0.4.1 — Operational Polish | Fix what broke, stabilize what shipped | ✅ **Shipped** |
| [v0.5.0.md](v0.5.0.md) | v0.5.0 — Governance, Accuracy & Usability | Tighten governance, improve accuracy, fix usability gaps | ✅ **Shipped** 2026-07-13 |
| v0.5.1 — Patch | Bug/governance fixes to shipped v0.5.0 code — on the `release/0.5.x` branch | ☠️ **Dead — no further updates.** Closed to new triage (#1173); its last remaining issue (#1215) was moved to v0.6.0 on 2026-08-10, leaving it with zero open issues. Do not re-target work here. |
| [v0.6.0.md](v0.6.0.md) | v0.6.0 — Astro & JS Support | node + astro packs, JS/TS validator & gate parity | ✅ **Shipped** 2026-08-14 (tag `v0.6.0`; milestone drained 2026-08-12, #1330). Closed to new triage — patches route to v0.6.1. |
| [v0.6.1 — Stabilization](https://github.com/thurlow-research/HumanOversightSystem/milestone/17) | Bug/patch fixes to shipped v0.6.0 code (node/astro packs, JS/TS validators & gates) | 🔄 **Active** — the patch line for v0.6.0, same role v0.5.1 played for v0.5.0. |
| [v0.7.0.md](v0.7.0.md) | v0.7.0 — Quality | Measure and improve quality over time | Planning — see the v0.7.x line below |
| [v0.8.0.md](v0.8.0.md) | v0.8.0 — Agility | Fully embrace agile | Planning (early) |

## The v0.7.x line

v0.7 is split into themed point releases rather than one release.

### Release numbering rule

- **Even-numbered releases** (v0.7.0, v0.7.2, ...) carry planned work. Each has a theme. Deferred work goes to the even release whose theme fits it best.
- **Odd-numbered releases** (v0.7.1, v0.7.3, ...) are reserved for bugs found in a released version. They hold fixes for bugs reported after the preceding even release ships, and nothing else. No deferred work, no follow-ups from unreleased work, no new capability. Until that even release ships, its odd successor stays empty.
- Once a release is frozen, a new follow-up goes to its theme release. The one exception is a follow-up that blocks an issue kept in the frozen release (#2119, 2026-12-04).

| Release | Theme | Plan |
|---------|-------|------|
| [v0.7.0 — Quality](https://github.com/thurlow-research/HumanOversightSystem/milestone/2) | Bugs, correctness, structural improvements, governance hardening (scope frozen) | [v0.7.0.md](v0.7.0.md) |
| [v0.7.1 — Stabilization](https://github.com/thurlow-research/HumanOversightSystem/milestone/11) | Bug fixes for v0.7.0 after it ships. Empty until then. | — |
| [v0.7.2 — Deterministic Orchestration](https://github.com/thurlow-research/HumanOversightSystem/milestone/20) | Deterministic orchestration | — |
| [v0.7.4 — Sandboxing & Isolation](https://github.com/thurlow-research/HumanOversightSystem/milestone/12) | Sandboxed HOS processes, worker/overseer isolation, egress control, Human clone sync | — |
| [v0.7.6 — Testability](https://github.com/thurlow-research/HumanOversightSystem/milestone/18) | Everything testable and tested — invert the test regime, drive the exemption set to zero, classify the shell surface | [v0.7.4.md](v0.7.4.md) (file keeps its old name) |
| [v0.7.8 — Design-Chain Panel (ADR-033)](https://github.com/thurlow-research/HumanOversightSystem/milestone/13) | Cross-vendor design-chain panel: spec + ADR + technical design reviewed together, pre-coding | — |
| [v0.7.10 — Governance Enforceability](https://github.com/thurlow-research/HumanOversightSystem/milestone/14) | Convert prose-only human clearance into enforceable artifacts; anti-gaming; reviewer stopping conditions | — |
| [v0.7.12 — Tooling, Identity & Validators](https://github.com/thurlow-research/HumanOversightSystem/milestone/15) | Mint/act/revoke wrapper family, PAT→GitHub App migration, API robustness, validator depth | — |
| [v0.7.14 — Docs, Drift & Observability](https://github.com/thurlow-research/HumanOversightSystem/milestone/16) | Documentation-reality drift detection, research index, operator dashboard | — |
| [v0.7.16 — Model Provider Abstraction & Local Inference](https://github.com/thurlow-research/HumanOversightSystem/milestone/19) | Model provider abstraction and local inference | — |

> **Renumbered 2026-08-03.** `v0.7.4 — Testability` was inserted, cascading the themes after it up by two. Issues and comments written before that date cite the **old** numbers:
>
> | Cited as (pre-2026-08-03) | Became (2026-08-03) |
> |---|---|
> | v0.7.4 — Design-Chain Panel | **v0.7.6** |
> | v0.7.6 — Governance Enforceability | **v0.7.8** |
> | v0.7.8 — Tooling, Identity & Validators | **v0.7.10** |
> | v0.7.10 — Docs, Drift & Observability | **v0.7.12** |
>
> These are the numbers as of 2026-08-03. For the current numbers, see the next table.
>
> **Renumbered again later.** `v0.7.2 — Deterministic Orchestration` was added, and the themes after it shifted up by two again. Older text may cite the numbers below:
>
> | Cited as (after 2026-08-03) | Now |
> |---|---|
> | v0.7.2 — Sandboxing & Isolation | **v0.7.4** |
> | v0.7.4 — Testability | **v0.7.6** |
> | v0.7.6 — Design-Chain Panel | **v0.7.8** |
> | v0.7.8 — Governance Enforceability | **v0.7.10** |
> | v0.7.10 — Tooling, Identity & Validators | **v0.7.12** |
> | v0.7.12 — Docs, Drift & Observability | **v0.7.14** |
>
> Milestone **ids** did not change, so links by id still resolve. Renaming a milestone keeps its issues attached; a cascade must run **top-down** (10→12 first) or GitHub rejects the duplicate title mid-way.

## Triage criteria (worker decision guide)

When a new issue is filed, triage it to the appropriate release.

**Precedence rule — priority and field-reports override theme match (#1387):**

1. **`priority:critical` goes to the release being built now** — or, if the
   problem is a bug in a shipped release, to that release's odd bug-fix
   successor (for example v0.6.1 for v0.6.0). It is never deferred to a later
   theme release and never parked. See [Priority levels](#priority-levels) for
   what qualifies. Non-bug work never routes into an odd release. The release
   being built now is the worker's active milestone, set in `projects.conf` (see
   [Active milestone config](#active-milestone-config)).
2. **`field-report` issues are biased toward the active patch/stabilization
   milestone** (v0.6.1 today; its future odd successors, such as v0.7.1, per the
   [Release numbering rule](#release-numbering-rule)) when the fix is **isolated and
   minor** — small, contained, doesn't require redesigning already-shipped
   functionality. This is a bias, not an automatic rule: a field report that
   turns out to be a larger design gap still routes by theme as below.

Apply this precedence rule first; if neither clause applies, fall through to the
theme table:

| Release | Take if... |
|---------|-----------|
| **v0.6.1** | Bug/patch fix to already-shipped v0.6.0 code — node/astro packs, JS/TS validator or gate parity, pack `requires` resolution (epic #1029). The role v0.6.0 played while active (absorbing this class of fix) now belongs to v0.6.1; v0.6.0 itself is closed to new triage. Also takes an isolated/minor `field-report` fix per the precedence rule above. |
| **v0.7.0** | Frozen. Takes only (a) a critical bug or security finding in v0.7.0's own code (see rule 1 and [Priority levels](#priority-levels)), or (b) a follow-up that blocks an issue already kept in v0.7.0 (#2119). Everything else goes to the even release whose theme fits it. |
| **v0.7.4** | Sandboxing and isolation — sandboxed HOS processes, worker/overseer isolation, egress control, Human clone sync. |
| **v0.7.6** | Test-regime work — coverage/mutation scope, test-exemption accounting, shell→Python migration of decision logic, or a CI gate that enforces any of it. See [v0.7.4.md](v0.7.4.md) (the file keeps its old name). |
| **v0.8.0** | Agility improvement — reduces friction, improves throughput, pull-system flow, developer experience. Not blocking anything today. |
| **Backlog** | Nice-to-have with no clear theme fit, or requires human design decision before scoping. |

**v0.5.1 is dead — closed to new triage and receiving no further updates (#1173).** No decision rule above may select it. This isn't just a triage preference: until #1173's worker milestone-eligibility fix lands (`milestone == active` → `milestone <= active`), any issue left in v0.5.1 is permanently unreachable to the autonomous worker the moment the active milestone moves past it — exactly what stranded #1166, #1155, and (until 2026-08-10) #1215. Treat v0.5.1 as closed for good; if it ever needs one more fix, that requires explicit human authorization of a maintenance-branch exception, not a milestone re-open.

**v0.6.0 is shipped (2026-08-14; milestone drained 2026-08-12, #1330) — closed to new triage.** A bug found today in v0.6.0's own delivered code (node/astro packs, JS/TS validators, gates) routes to **v0.6.1**, its patch line — not back to v0.6.0. This mirrors the v0.5.0 → v0.5.1 pattern; unlike v0.5.1, v0.6.1 is not dead and stays open to absorb this work (subject to the same #1173 milestone-eligibility caveat above once the active line moves past it).

**Decision rule:** `priority:critical` → the release being built now (or, for a bug in a shipped release, its odd bug-fix successor), regardless of theme. Isolated/minor `field-report` fix → biased toward v0.6.1. Otherwise: bug in shipped v0.6.0 code → v0.6.1. Testability, coverage scope, or shell→Python logic migration → v0.7.6. Sandboxing/isolation → v0.7.4. Other planned work → the even release whose theme fits it best. Non-bug work never goes to an odd release. Agility/DX → v0.8.0.

### Priority levels

Priority orders the worker's selection inside a release. It never changes merge authority, risk tier or any gate.

- **`priority:critical`** — severe impact that must jump the queue. Use it only when waiting for normal ordering would cause severe harm:
  - the pipeline is halted or merging is blocked (for example a red inner-loop baseline, per worker Step 0.7, or every PR unable to merge);
  - a security exposure that is open now;
  - data loss or corruption;
  - a shipped consumer install that is broken or silently missing a control.

  A critical issue is worked now, in the release being built or its open bug-fix release. It is never deferred to a later theme release and never parked.
  - **The test:** "If this waited for normal priority order in its release, would that cause severe harm?" If no, it is not critical.
  - The topic alone (security, governance, "the overseer is wrong") does not make an issue critical. Urgency does.
- **`priority:high`** — important work done early in its release. No queue jump.
- **`priority:medium`** — normal planned work. This is the default for a well-specified issue.
- **`priority:low`** — nice to have, done if time allows. An unlabeled issue is treated as low.

Rules:

- **Deferring drops critical.** When a critical issue moves to a later release or is parked, relabel it `priority:high` at most, with a one-line note saying why it could wait.
- **Only two releases carry priorities:** the release in progress and the next planned release (ScottThurlow, 2026-12-05). Issues in later releases have no `priority:*` label. They are retriaged when their release starts. Triage must not add a priority to an issue in a later release.
- **Priority confers no privilege.** It orders selection only.

**Scope of triage:** only issues filed **without** a milestone are triaged (worker Step 0). Issues that already carry a milestone are left as-is — corrections made here are stable and won't be re-triaged on a later cycle.

## Conventions

- **Planning docs** (this directory) are forward-looking and evolve throughout the release.
- **Release notes** (`docs/releases/`) are backward-looking and frozen at ship time.
- The GitHub milestone is the machine-readable version; planning docs are the human-readable rationale.
- The worker updates planning docs when issues are filed, milestones change, or open decisions resolve.
- Humans author the theme and bucket structure. Workers fill in the issue table and triage new issues per the criteria above.
- **A point release does not require a planning doc.** The milestone description carries the theme; a doc is added when the release needs bucket rationale, sequencing, or open decisions recorded. Rows marked `—` above are intentionally doc-less for now.

## Active milestone config

The worker's active target milestone is **not** hardcoded in any prompt. It is
set in `~/.config/hos/projects.conf` as `<project>_target_release=<title>` (e.g.
`hos_target_release=v0.6.1`). `bin/hos-cron` resolves the milestone number via
the REST API at each cycle start. To roll to the next release, change one line in
`projects.conf` — see `docs/CRON-SETUP.md §3` for the full procedure.
