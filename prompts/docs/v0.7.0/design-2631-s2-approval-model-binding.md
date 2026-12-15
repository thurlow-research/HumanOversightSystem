# Prompt Artifact — #2631 S2 design records (TD-2631-S2, ADR-2357 amendment)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/TD-2631-S2-approval-model-binding.md`, `docs/v0.7.0/ADR-2357-overseer-second-review.md` (section "Amendment (#2631 S2, architect 2026-12-14)") |
| **Description** | Design records for #2631 slice S2 (item 1, CWE-863): cached overseer second-review records bound to the Codex model/effort pin, the G1c tier floor kept pin-independent (D7), and floor-preserving record writes (D8) |
| **Date** | 2026-12-15 (split-out); design authored 2026-12-14 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (design for the overseer merge-authority gate; docs only in this PR) |
| **Human review status** | ⬜ PR approval pending |

---

## Provenance

The two documents were authored and approved on 2026-12-14 with the S2 code on local
branch `worker-2631-approval-model-binding-s2-261214080501-798845` (head `89a482010`,
cut from `origin/main` at `6c95caabe`):

- `technical-design` wrote TD-2631-S2, and `architect` wrote the ADR-2357 amendment, from
  #2631 item 1 and the #2616 pin design.
- `architect` reviewed them over four iterations: APPROVED WITH CHANGES AR1-AR6 (iteration 1),
  the `config.sh` residual note (iteration 2), D7 / AR7-AR9 after second-review finding F1
  (iteration 3), and D8 / AR10-AR12 after second-review finding H1 (iteration 4).
- The S2 inner-loop reviewers re-reviewed the D7 and D8 deltas with the code (code-review and
  security rounds 2-3). The sign-offs are in `.claudetmp/signoffs/step2631-S2-register.md`.

ScottThurlow ruled **A** on #2631 (2026-12-14T17:40Z): ship S2, with the Codex HIGH on
already-posted overseer approvals as slice S3 (item 33) and the CWE-15 medium as item 34.
The human-proxy work-up (2026-12-14T11:05Z) applied the standing #2119 ruling: the design
goes in its own PR first, then the code PR. Worker cycle `worker-hos-261215010502-3625943`
cut branch `worker-2631-s2-design-261215010502-3625943` from `origin/main` (`7de441dfe`)
and took both files from `89a482010` (`git checkout 89a482010 -- <paths>`). Neither file
has changed on `main` since `6c95caabe`. The design-PR review (step `2631-S2-design`:
code-review, security, architect iterations 5-6) changed text only, no design rule:

- **TD, `technical-design`:** the stale `Status` row ("DRAFT, iteration 3") now records the
  iteration-4 approval and ruling A. D7.4 gains a "superseded in part by D8.1" marker. D2 no
  longer says a substituted model can never be recorded, and it names the "unreported" and
  unpinned-provider residuals.
- **ADR-2357 amendment, `architect`:** a "designed and approved, not yet implemented" status
  paragraph, which the S2 code PR removes. The same AD-2 wording fix. Items 33 and 34 added to
  the residuals, and "Deploy cost" limited to PRs the overseer phase re-evaluates.
- **After the first full-range second review (agy, spec adherence; Codex approved):**
  - TD: the §3 table now says the code PR removes the ADR status paragraph, and covers D2-D8 and
    the D7.6/D8.5 test tables. D7.1's `_UNBOUND` allowlist is marked as extended in D8.1. The
    CODEOWNER deploy note now carries the ruling-A qualifier (`technical-design`).
  - ADR: the amendment intro names every AD it amends (AD-2, AD-7, AD-8, AD-9) and cites
    AR1-AR12 (`architect`, iteration 7).

## Prompts

The authoring and review briefs are in the S2 code artifact
(`prompts/scripts/automation/lib/overseer_second_review.v2631.md`). That artifact ships with
the S2 code PR. The design inputs were:

- #2631 item 1 (Codex medium, CWE-863): cached overseer second-review approvals keyed on
  `(repo, pr, head_sha, base_sha, vendorset)` only, so a `final approve` record produced
  before the #2616 pin, or under a weaker `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT`, still
  satisfies G1c.
- ADR-2357 AD-2, AD-8 and AD-9 as they stand on `main`.
- The #2616 pin resolver in `scripts/oversight/lib/vendor_invoke.sh`.

## Iterations

Architect iterations 1-4 are recorded in `.claudetmp/signoffs/step2631-S2-register.md`. The
split-out step's register is `.claudetmp/signoffs/step2631-S2-design-register.md`.
