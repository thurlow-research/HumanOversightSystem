# Requirements — #2402 SPEC-219 binding for D-7 delta re-adoption

**Issue:** #2402  **Author:** pm-agent  **Date:** 2026-11-20  **Status:** DRAFT. Needs human approval (structural, see §7).
**Touches:** `.claude/agents/worker.md` §"Re-adopting a stalled branch" step 5; `.claude/agents/oversight-evaluator.md`
"Second-review range verification (SPEC-219)"; `docs/specs/SPEC-219-second-review-range-check.md` (amendment);
`scripts/automation/readopt.py`; `scripts/automation/lib/pr_readiness.py` REQ-W-08.

## 1. Problem

D-7 lets a re-adopted branch take the `delta` path. On that path only the oversight-evaluator and a
"delta second review" re-run, and the delta path is chosen only when the merge from main touched no
reviewed file, added no commits, had no conflicts, and produced the same tree as an independent
`git merge-tree`. Three parts of the pipeline disagree about this path:

1. **SPEC-219 can never pass on `delta`.** The evaluator requires a report whose `reviewed_range`
   equals the register's `base_sha..head_sha` byte for byte, and it has no re-adoption exception.
   After the merge, the original report (old-base..reviewed-head) does not match the register range
   (new-base..merged-head), and neither does a delta report (reviewed-head..merged-head). The result
   is a COMPLIANCE FAIL followed by ESCALATE.
2. **The delta second review reviews the wrong code.** On a no-touch merge, the range
   reviewed-head..merged-head contains only main's own merged code and none of the step's. On #2151
   it raised findings against unrelated main code (#2401).
3. **REQ-W-08 reads the wrong file.** It takes the lexically latest `step<N>-*.md`. On #2151 that was
   the delta report, whose `request_changes` blocked readiness.

On #2151 the old full-range diff and the post-merge `git diff origin/main...HEAD` were byte-identical.
The only compliant remedy was a full re-run of a multi-chunk vendor review, which the quota could not
cover.

## 2. Direction (proposals from the issue, evaluated)

- **Proposal 1, content-identity binding: ACCEPTED with refinements.** On `delta`, a prior review can
  satisfy SPEC-219 for the new range if a script shows that the step content it reviewed is
  byte-identical to the content of the new register range. The refinements are R2 (what is compared),
  R4 (the full report set, not one file) and R5 (the evaluator re-derives everything).
- **Proposal 2, the merge-only delta second review: ACCEPTED as "drop".** On `delta` the merge has no
  conflicts by definition, so the "conflict-resolved hunks" scope is always empty. When a binding
  holds, no vendor run happens (R6).
- **Proposal 3, REQ-W-08 uses the bound report: ACCEPTED** (R7).
- **Rejected: a hash recorded in the register as proof.** A recorded hash is evidence for audit only.
  It is never an input to the decision (R5).

## 3. Requirements

**R1 — Eligibility.** A binding can apply only when all of these hold:
(a) `readopt review-path` returns exit 0 with `REVIEW_PATH=delta`, computed afresh for the current
`--original-head` and merged head; (b) a prior review set exists whose `reviewed_range` head equals that
`--original-head`; (c) the register's `head_sha` equals the merged head. If any one fails, there is no
binding and the full path applies.

**R2 — What "identical" means.** The binding script derives the step diff twice: once for the prior
report's `reviewed_range` and once for the current register `base_sha..head_sha`. Both derivations use
the same derivation and diff options that `run_second_review.sh` uses to build reviewer input, so the
two can never be normalised differently. The script compares the two outputs by cryptographic hash
over the exact bytes. Equal hashes mean `bound`. Anything else, including an empty diff on either side,
means `none`.

**R3 — Deterministic script, one invocation site.** The binding is a subcommand of
`scripts/automation/readopt.py`, next to `review-path` (technical-design chooses the name and exact
interface). It prints machine-readable `BINDING=bound|none` and `REASON=` lines, plus both hashes and
the bound report file(s). Only exit 0 with a parsed `BINDING=bound` counts as a binding. Agents never
compute diffs or hashes inline.

**R4 — Chunked and partitioned reviews.** The binding covers the whole prior review set, never a
subset. That means every `step<N>-*.md` report whose `reviewed_range` equals the prior range. The set
can be:
- one TD-2014 report with `chunks: n` and its `<report>.chunks/` directory; or
- several reports for the same range, as on #2151 (4 reports partitioned through `core.attributesFile`).

Each report in the set must pass the R2 identity, which holds trivially because all of them share one
range. The set then gets exactly the verdict and coverage handling it would get if its range were the
current one. A binding never turns a `request_changes`, `error`, `skipped`, `unparseable` or
uncovered-chunk outcome into a pass.

**R5 — Anti-gaming.** The evaluator runs the R3 script itself, against the register range it
established in Phase 1. REQ-W-08 also re-runs it (R7). Neither of them reads a hash, a
`BINDING=` line or a `REVIEW_PATH=` value that an agent wrote into the register or a report. Those
recorded values are audit evidence only. A binding is pinned to `head_sha`: any new commit voids it.

**R6 — No merge-only vendor run on `delta`.** When R1 to R5 yield `bound`, worker.md D-7 step 5 does
not run a delta second review. The register records the path, `REASON=`, the binding result and the
bound report file(s), all pinned to the new head. When the result is `none`, the worker takes the full
path, which includes a full-range second review. The old instruction "evaluator plus a delta second
review" is removed.

**R7 — REQ-W-08 selection.** When the register records a binding for this head, REQ-W-08 does three
things. It re-runs the R3 script. It evaluates the bound report set, not the lexically latest file. It
ignores approving reports for other ranges, such as a stray approving delta report. A non-approving
report outside the bound set is never ignored; AC5 lists the two cases that give `none`. If the script
fails, returns `none`, or
the recorded set differs from the set the script finds, REQ-W-08 FAILS. When the register records no
binding, selection is unchanged; the hardened report read of AC8 applies in both cases.

**R8 — Evaluator disposition.** The SPEC-219 table gains one row: "range mismatch, but the R3 script
returns `bound` for this register range → treat as match, and add a COMPLIANCE NOTE that names both
ranges and both hashes". In every other mismatch case it is still a COMPLIANCE FAIL. `UNCOMMITTED`,
`none`, `error` and `pending` handling are unchanged.

**R9 — Fail closed everywhere.** A script error, a git failure, a missing report, a missing chunk
directory, an unparseable output, a timeout or an ambiguous report set each mean no binding, and the
full path applies. Uncertainty never produces `bound`.

**R10 — Three documents, one meaning.** worker.md D-7, oversight-evaluator.md and pr_readiness REQ-W-08
describe the same eligibility, the same script and the same failure behaviour. SPEC-219 gets a dated
amendment.

## 4. Non-goals and accepted residual risk

- The full path does not change. SPEC-219's exact-match rule does not change outside re-adoption.
- This work does not fix #2401's findings in main's code.
- **Accepted residual risk (inherited from D-7, not new):** main's change to a file outside the reviewed
  set can change how the step's code behaves while leaving its diff byte-identical. D-7 already accepts
  this risk on `delta`. Re-running gates, validators and tests on the merged head (D-7 step 4) is the
  control for it.
- Report authenticity is trusted exactly as much as it is today. A forged report is a separate,
  pre-existing threat.

## 5. Acceptance criteria

- **AC1.** A delta-path re-adoption whose step diff is byte-identical passes SPEC-219 and REQ-W-08 with
  no new vendor run. The evaluator runs the binding script itself. A test covers both a single report
  and a multi-report partitioned set of the #2151 shape.
- **AC2.** A one-byte change in step content, a merge that touched a reviewed file, an added commit, or
  a conflicted merge each give `BINDING=none`, and the full path applies (tests for each).
- **AC3.** A register entry that carries a hand-written `bound` or hash value, where the script returns
  `none`, still FAILS in both the evaluator and REQ-W-08.
- **AC4.** A script error, a missing report or a missing `.chunks/` directory gives no binding (tests).
- **AC5.** When a binding is recorded, REQ-W-08 FAILS if any report in the bound set is not approving.
  A report outside the bound set is ignored (superseded) only if its verdict is `approve`. A
  non-approving report outside the bound set makes the binding `none`, and the full path applies, in
  either of two cases (tests for each):
  - (a) its `reviewed_range` ends at the current register head, whatever its name order
    (`current-head-report-not-approving:<name>`);
  - (b) its name sorts lexically after the latest report in the bound set
    (`later-report-not-approving:<name>`), whatever its `reviewed_range`. Reports whose range is
    `none` or `UNCOMMITTED` are inside case (b). This matches the exact-range path and the legacy
    latest-report rule: a binding is never more permissive than legacy REQ-W-08 (SR-4).

  A non-approving report that ends at a different head and sorts before the bound set does not void
  the binding. This is the case of an earlier fix-delta `request_changes` followed by a full-range
  `approve`.
- **AC6.** A static or text test asserts that worker.md D-7, oversight-evaluator.md and pr_readiness name
  the same subcommand and the same fail-closed rule.
- **AC7.** A commit added after binding voids it, because it is pinned to `head_sha`.
- **AC8. REQ-W-08 legacy report read is hardened.** When REQ-W-08 reads the lexically latest
  second-review report, the read does not follow a symlink, does not block on a non-regular file
  (such as a FIFO), is size-bounded, and does not crash on non-UTF-8 content. Each of those cases
  makes REQ-W-08 FAIL (fail closed). This holds with or without a recorded binding. When the register
  records a binding, the report directory and member validation (`list_step_reports`) runs before the
  legacy read, so an invalid directory or member FAILS before any legacy read. Technical-design sets
  the size bound. There are tests for each case.

## 6. Decisions needed (recommended defaults, used if no ruling arrives)

- **DN-1. Which prior review set is eligible?** Default: every report whose `reviewed_range` head equals
  `--original-head`, provided the latest completed register at that head accepted it. Alternative: any
  report whose diff matches. That alternative is rejected because it widens the attack surface.
- **DN-2. A newer report matches the current range exactly. Does it beat the binding?** Default: YES.
  A genuine current-range review always wins over a binding, so binding is only a fallback and can
  never hide a newer `request_changes`.
- **DN-3. Where does the binding evidence live in the register?** Default: new fields in the existing
  `process`/evaluator entry, documented in `contract/OVERSIGHT-CONTRACT.md` §3. That file is protected,
  so this goes through the same human gate. Technical-design owns the field names.
- **DN-4. Hash algorithm.** Default: SHA-256 over the raw diff bytes.

## 7. Classification and human review

This is **structural**. It adds a new acceptance path to a SPEC-219 rule that currently has no
exception, and it changes D-7's flow step. worker.md, oversight-evaluator.md and the contract are
protected surfaces, so the human/CODEOWNERS gate applies. This document is a draft and must not be
applied to SPEC-219 or any agent file before human sign-off.

RISK: HIGH. Relaxes a compliance FAIL on protected governance surfaces.
CONFIDENCE: MEDIUM. The direction is clear, but DN-1 and DN-2 change how much this can be gamed.

## Human Review Required
- Approve the structural SPEC-219 amendment (R8) and the D-7 change (R6).
- Rule on DN-1 to DN-4, or accept the defaults.

## Amendment 2026-11-26 [ARCH-R6-2]

Classification: **additive** (tightening only). AC5 and R7 said REQ-W-08 ignores a later report for a
different range without any condition. That contradicted DN-2 ("binding … can never hide a newer
`request_changes`") and R9 ("Uncertainty never produces `bound`"). The amendment makes AC5 and R7 match
what those sections already required. Two non-approving cases now make the binding `none`. The first
is `current-head-report-not-approving` (second-review round 2, codex CWE-863). The second is
`later-report-not-approving` (architect ARCH-R6-1). An approving report outside the bound set is still
superseded.

The change adds no pass path and adds no new user obligation, permission, or flow step. It can only
turn a `bound` result into `none`, and `none` means the existing full path applies. It therefore needs
no separate human ruling. The whole document still sits behind the §7 human/CODEOWNERS gate.

RISK: LOW. The amendment only removes a fail-open case.
CONFIDENCE: HIGH. The text traces to DN-2, R9 and the ARCH-R6-1 rule as specified.

## Amendment 2026-11-27 [#2468, ruling B]

Source: the human's ruling "B" on #2402, which folds follow-up issue #2468 into this step.

Classification: **structural, human-approved** (ruling B). Both changes only tighten. Neither adds a
pass path, a user obligation, a permission, or a flow step.

1. **AC5 case (b) widened.** The 2026-11-26 amendment limited case (b) to reports whose
   `reviewed_range` is a full-SHA pair. Reports with a `none` or `UNCOMMITTED` range that sorted after
   the bound set could therefore leave the binding `bound`. Legacy REQ-W-08 would FAIL on the same
   latest file, so the binding was more permissive than the rule it replaces (SR-4). Case (b) now covers
   any non-approving report outside the bound set that sorts after the latest bound report, whatever its
   range. The change can only turn `bound` into `none`.
2. **AC8 added: hardened legacy report read.** REQ-W-08's read of the lexically latest report must not
   follow a symlink, block on a FIFO, read an unbounded amount, or crash on non-UTF-8 content. Each of
   those cases FAILS. With a recorded binding, `list_step_reports` validation runs first. R7's last
   sentence now says the no-binding *selection* is unchanged, and the hardened read applies in both
   cases. This changes the no-binding REQ-W-08 path only in that inputs which could crash, hang, or be
   redirected now FAIL. That is why the classification is structural and not additive.

The 2026-11-26 amendment still stands. Its two named cases are unchanged; only the scope of case (b)
is wider. Nothing in it contradicts this amendment.

RISK: MEDIUM. The change is to the REQ-W-08 readiness gate on a protected surface, and it only tightens.
CONFIDENCE: HIGH. The text follows ruling B and the #2468 items as relayed. The size bound is left to
technical-design.

## Human Review Required
- Confirm that this amendment reflects ruling B on #2402 / #2468 as intended. In particular, confirm
  that AC8's fail-closed read also applies when no binding is recorded.
