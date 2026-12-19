# Prompt Artifact — #2631 S3 design records (TD-2631-S3, ADR-2357 S3 amendment)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md` (new), `docs/v0.7.0/ADR-2357-overseer-second-review.md` (sections S3-1..S3-9, "S3 architect review iteration 1", "S3 architect verification (iteration 2)", "S3 architect review iteration 3", "S3 architect verification (iteration 4)", "S3 architect verification (iteration 5)") |
| **Description** | Design records for #2631 slice S3 (item 33, Codex HIGH CWE-863): overseer approvals and interim APPROVE sign-offs are stamped with the Codex pin that cleared them, and the required check and R7 accept a stamp only if it matches the trusted current pin, read from a new protected `scripts/framework/codex-pin.conf` at the default-branch tip. Also items 34-39 (pin resolver trust and hygiene) and a rollover rerun workflow. Three code slices: S3a, S3b, S3c |
| **Date** | 2026-12-18 / 2026-12-19 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (design for the required merge-authority check; docs only in this PR) |
| **Human review status** | ⬜ PR approval pending. ADR S3-8 items 1-4 must be cleared by the CODEOWNER before any S3 code is built |

---

## Provenance

Worker cycle `worker-hos-261218232002-338144` cut branch
`worker-2631-s3-posted-approval-pin-design-261218232002-338144` from `origin/main`
(`067392179`) via `bootstrap/create_branch.sh`. It did not reuse any earlier branch. The
selector's `[started:branch]` mark on #2631 points at the pre-squash S2 branch (`89a482010`),
which landed via PR #2666, so that mark is a known false positive.

Scope comes from ScottThurlow's ruling **A** on #2631 (2026-12-14T17:40Z). That ruling made
item 33 (posted overseer approvals survive a Codex pin rollover) slice S3, and it carried
items 34-39 as follow-ups (#2631 comments of 2026-12-15T05:28Z and 05:31Z).

## Prompts

1. **`architect`, direction.** The brief stated item 33 and items 34-39, and pointed to
   `require_overseer_approval.py:135`, `approval_merge.py` R7, TD-2631-S2 and the ADR-2357 S2
   amendment. It asked for a proportionate (#2155) amendment that decides:
   - the mechanism (stamp vs dismiss);
   - the trusted current-pin source, given where the required check runs;
   - which of items 34-39 are in S3;
   - migration cost, every reader and writer, protected surfaces, and a slice plan within the
     15-file and agy-size limits.

   Result: S3-1..S3-9. The pin moves to a protected conf, and approvals get a stamp written
   by one writer.
2. **`technical-design`, TD.** It wrote TD-2631-S3 from the amendment: per-slice files,
   interfaces, stamp grammar, CI read and fail-closed behaviour, migration, the rollover
   workflow, and a test catalogue.
3. **Architect iterations 1-5** (cap 5, converged at 5):
   - **Iteration 1:** CONDITIONAL, AC1-AC8 (Q1-Q6 ruled).
   - **Iteration 2:** verified AC1-AC8.
   - **Iteration 3:** rulings on the round-1 design reviews, AC9-AC27. Two of its own rulings
     were reversed: the S3-8 item 1 overclaim, and resolving the pin under the lock. A human
     question was added as S3-8 item 4.
   - **Iteration 4:** AC28 (sweep ancestry check).
   - **Iteration 5:** APPROVED, with AC29 (opt-in Retry-After cap) and AC30 (straggler-base
     evidence step).
4. **TD iterations 2-5b** applied each AC verbatim plus the reviewer fixes, each tagged with
   its source ID in TD §11.
5. **Design reviews.**
   - **code-review:** rounds 1-5, APPROVED at round 5.
   - **security:** rounds 1-4, APPROVED at round 2 and after.
   - **reliability:** rounds 1-4, APPROVED at round 2 and after.

   The sign-offs are in `.claudetmp/signoffs/step2631-S3-design-*-r{1..5}.md`.

## Open human questions (ADR S3-8, cleared at this PR's CODEOWNER gate)

1. Changing the authority Codex pin becomes a CODEOWNER-approved PR to `codex-pin.conf`.
   `HOS_CODEX_*` no longer changes the authority pin.
2. At deploy and at each rollover, open PRs briefly fail the required check until the
   overseer re-posts a stamped approval.
3. In consumer projects, the authority pin is the HOS-shipped conf, and an HOS upgrade
   replaces it.
4. Protect `vendor_invoke.sh`, `run_second_review.sh`, `overseer_second_review.py` and
   `pr_review_cli.py` in S3a:
   - **(A)**, recommended: yes, protect them.
   - **(B)**: no, and accept the AD-9 residual.
