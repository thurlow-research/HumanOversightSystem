# Prompt Artifact — #2631 S3b-1 design amendments (TD-2631-S3, ADR-2357)

| Field | Value |
|---|---|
| **Changed files** | `docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md`, `docs/v0.7.0/ADR-2357-overseer-second-review.md` |
| **Description** | Amendments SR2-T1, SR2-T1a, SR3-T1 and SR4-T1: what must back the stamp on an overseer's interim APPROVE |
| **Date** | 2026-12-25 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (design for the overseer's authorizing verdict; docs only in this PR) |
| **Human review status** | PR approval pending |

## Provenance

Worker cycle `worker-hos-261225062001-20501` was landing the S3b-1 code when its cross-vendor second
review found two gaps in the design. The amendments were first written beside the code. The standing
#2119 ruling, applied to #2631 on 2026-12-14, puts design documents in their own PR before the code,
so this branch was cut from `origin/main` (`6fb2b8297`) with only the two documents. The code is
finished on another branch and follows this PR.

## Prompts

1. **`technical-design`, SR2-T1.** Codex and agy (CWE-367): the record behind an interim APPROVE was
   read before `stamp_tier` waited for the head lock. Decide the smallest correct contract; a failed
   read must not become `codex=none`; say that the window between lock release and POST is residual
   R2; add test rows. Leave the record's verdict to S1d.
2. **`architect`, SR2-T1a.** Confirm or correct it, and check whether refusing on any invalid record
   could stall a PR for good. Result: approved, but only files at or above the needed vendor set refuse.
3. **`architect`, SR3-T1.** Codex (CWE-863): a `request_changes` record could still back the stamp.
   Decide whether G1c's verdict test belongs in S3b-1, looking hard for a legitimate path it would
   break. Result: yes, through one shared function; no path breaks. Also: the reuse check confirms
   the head and review that `stamp-status` read.
4. **`architect`, split.** Make both documents correct for merging before the code, changing no rule.
5. **`architect`, SR4-T1.** Apply the findings of the first review round (five lanes, agy, Codex and
   dep-mapper) in one pass, reopening no ruled decision: correct B69, bound repeated `not_approved`
   refusals, record the git-origin residual, and say what an operator must fix first.
