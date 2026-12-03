# ADR-2084: One ledger-aware second-review verdict rule, shared by the worker's REQ-W-08 and the overseer's authority review

**Status:** PROPOSED. It binds `technical-design` and `coder` for slices S1 and S2a once this design PR is accepted. Slice S2b also waits for the answer to "Human decision required" below.
**Date:** 2026-12-02
**Author:** architect (autonomous worker cycle)
**Issue:** #2084 (priority:critical, milestone v0.7.0), with its scope widened by ScottThurlow on 2026-11-30. Related: #683, #983, #1989, #2036, #2073 (deferred to v0.7.10), #2357 / ADR-2357, #2428 (S1d), #2429, #2492, #2402 (`blocked_by` this issue), #2014.
**Risk tier (expected):** S1 is HIGH, because it changes a hard gate's pass rule. S2a and S2b are HIGH and touch protected surface (`.claude/agents/overseer.md`, `bootstrap/**`). The risk-assessor sets the real tier per slice.

## Product boundary

- **Cleared by the human's 2026-11-30 ruling.** That ruling covers S1 and S2a. Two rules come from it: "pass on 0 undispositioned blocking findings", and "the same rule at both gates". One consequence is user-visible, and it is called out here for the CODEOWNER review. A vendor `request_changes` whose findings are all below `high` (no `critical`, `high` or `blocking`) no longer blocks either gate. That is already how the oversight-evaluator decides: `compute_verdict` is severity-keyed (`validation_logic.BLOCKING_SEVERITIES`; ADR-2033 AD-8). Requirement 1 states that rule, and requirement 2 extends it to the overseer.
- **Not cleared.** S2b would let a disposition change the authority review's outcome. That reverses ADR-2357 codex amendment item 1, which the human made a required item. It also changes the merge path, a user-visible behaviour. It therefore goes to the human below, and S2b is not built until the human answers.

## 0. Verification findings

Line numbers are against `main` at `18f4465fb`.

- **VF-1 (the gate reads the frozen header).** `_check_second_review` (`scripts/automation/lib/pr_readiness.py:505-535`) takes the lexically latest `step<N>-*.md` and passes only on a `verdict:` header of `approve`. The header is written once, when the run happens (`second_review_logic._cmd_aggregate`, `:1090-1162`). A ledger disposition recorded later never reaches it (#683 ratchet).
- **VF-2 (two existing verdict functions disagree).** `aggregate_verdicts(text, seen)` (`second_review_logic.py:220-392`) turns a `request_changes` section into `approve` only when that section has at least one blocking item and every blocking item is ledgered (`_all_blocking_ledgered`, `:193-217`). If the section has **no** blocking items, it stays `request_changes`. `compute_verdict` (`validation_logic.py:475-610`) is keyed on severity: medium and low findings never block, so the same section is `approve`. `compute_verdict` also sees only the JSON blocks `extract_json_objects` finds. It is blind to a prose `request_changes` section, which only `aggregate_verdicts` reads.
- **VF-3 (the live failures are mostly the non-blocking case).** The step reports and ledgers in this clone were re-run through both functions (read-only):

  | Report | Header | `aggregate_verdicts` + ledger | `compute_verdict` + ledger | Content |
  |---|---|---|---|---|
  | `step2402-20261127T202837` | request_changes | request_changes, 0 unresolved | approve, 0 blocking | agy rc with low and medium only; codex approve |
  | `step2402-20261127T203633` (latest) | request_changes | approve | approve, 1 blocking, 0 new | agy only; its one high finding is ledgered |
  | `step2014-20261201T071101` | request_changes | request_changes, 0 unresolved | approve | agy rc with low and medium only |
  | `step2014-20261201T072455` | request_changes | request_changes, 3 | request_changes, 3 new | genuinely new critical and high findings |

  #1666's observed case (one **medium** CWE-362 finding, `filed:#2083`) has the same shape as the first row. The earlier narrow fix on `worker-2073-req-w08-range-and-ledger-verdict-261013113501-3346549` (`4fcb3b65a`) passes only when **both** functions say `approve`. On these artifacts it would still fail #1666, #2402 and #2014.
- **VF-4 (the overseer cannot see the worker's artifacts).** The worker's reports and ledger live in the Worker clone's uncommitted `.claudetmp/second-review/`. The overseer runs in a different clone and cannot read them (ADR-2357 AD-2). It should not read them either: ADR-2357 VF-2 notes that the author writes the ledger.
- **VF-5 (the authority bounces non-blocking `request_changes`).** In `overseer_second_review._vendor_status` (`:885-947`), a vendor `request_changes` with no blocking item becomes `request_changes` with a synthetic `verdict` entry. `classify_run` (`:1047-1057`) bounces when any vendor's status is `request_changes`. The F2 bounces on PRs #2490 and #2491 came from agy `request_changes` verdicts whose blocking findings were already filed and whose other findings were low or medium.
- **VF-6 (condition (b) reads the PR body).** `overseer.md:446`, condition (b), bounces when the PR body "names one whose verdict is not approve/unresolved-free". The worker copies the raw header into the body. A body that says `request_changes, unresolved_findings: 0` (the VF-3 shape) is therefore bounced on worker-attested text.
- **VF-7 (SPEC-317 row).** The REQ-W-08 row reads "second-review with non-error verdict" (`docs/specs/SPEC-317-worker-pre-pr-gate.md:46`). The code is already stricter than that row: it requires `approve`.
- **VF-8 (fingerprint).** `fingerprint(item)` is `(sorted files, class)`. The class is resolved `category` → `type` → canonical `cwe` (`validation_logic.py:332-366`). A finding with no class is degenerate: it can neither silence nor be silenced (`_is_degenerate`). agy's `category` is free text, so the same defect can come back under a different key.

## AD-1: One pure function decides the effective verdict. It lives in `scripts/oversight/second_review_logic.py`

**Signature.** The TD may adjust names. The semantics below are binding.

```python
def effective_verdict(
    report_text: str,
    resolved: frozenset[str],
    *,
    required_vendors: Collection[str] | None = None,
) -> dict
```

**Inputs.**
- `report_text`: the full text of one second-review report, in worker mode or authority mode.
- `resolved`: the set of resolving fingerprints, in the format `validation_logic.load_ledger` returns. The caller decides where the set comes from (AD-3). An empty set means "no dispositions".
- `required_vendors`: the vendor sections that must be present and not `SKIPPED`. `None` means every vendor section present in the report, with at least one required. *(Clarified in the TD-2084-S1 review, 2026-12-02: with `None`, a `SKIPPED` section is not "present". It is ignored, as `_aggregate_full` ignores it, so `None` never adds a vendor-coverage check. An explicit `required_vendors` turns a required vendor's `SKIPPED` section into `skipped`.)*

**Output.** One dict with exactly these keys:
- `verdict`: one of `approve | request_changes | error | skipped | unparseable | pending`.
- `header_verdict`
- `reason`: a closed token.
- `vendors`: per vendor, `{status, parsed_from: json|prose}`.
- `new_blocking`: a list of `{vendor, fingerprint, fp8, severity, summary}`. `vendor` is `agy`, `codex`, or `report` for a finding found only by the whole-report recompute (rule 4). Every consumer must accept `report` and must never filter by vendor before judging pass or fail *(architect ruling Q-3 / A-4, 2026-12-03)*.
- `dispositioned`: the same shape, for blocking findings that `resolved` silenced.
- `nonblocking_count`

**Rule.**
1. **The header is a floor, never upgraded from failure.** If the header verdict is absent, `verdict` is `unparseable`. If the header verdict is anything other than `approve` or `request_changes`, it is returned unchanged with `reason=header-<v>`. That covers `error`, `skipped`, `unparseable`, `pending` and any unknown value. Only an `approve` or `request_changes` header is recomputed.
2. **Per vendor, with the existing parsers.** Sections are split with `_split_sections`, which is fence-aware, and each body is read with `_fenced_body` and `loads_strict`/`extract_json_objects`. Do not write a new parser. A section is a failure in any of these cases:
   - a required vendor's section is missing or `SKIPPED`: `skipped`;
   - more than one section for one vendor: `error`, `review-inconsistent`;
   - an empty body, duplicate JSON keys or a recursion error: `error`;
   - a JSON `verdict: error` or an `error` key: `error`;
   - zero blocks extracted from a section that is not prose: `error` (strict-empty).
3. **Blocking means severity.** A finding blocks only if its severity is in `validation_logic.BLOCKING_SEVERITIES`. The synthetic blocking cases in `compute_verdict` also count: an `error` block, a malformed block, and a `request_changes` with no basis (#670, #2032).

   A blocking finding is **dispositioned** only if its fingerprint is not degenerate and is in `resolved`. Synthetic and degenerate findings are never dispositioned.

   A **prose** `request_changes` section counts as one synthetic blocking finding that can never be dispositioned. A prose section without `request_changes` is `approve` with `parsed_from=prose`.
4. **Aggregation.** The precedence is `error > skipped > request_changes > unparseable > approve`. `approve` is returned only when `new_blocking` is empty and no section failed.

   An `approve` header that recomputes to anything else returns the recomputed value. This is fail-closed, never an upgrade. A `request_changes` header that recomputes to `approve` is the #2084 case. It is the only upgrade the function performs, and it requires every blocking finding in the report to be dispositioned.

   *(Clarified, architect ruling Q-3, 2026-12-03, TD-2084-S1 §F3 / R-13.)* "In the report" means the whole text, not just the sections `_split_sections` returns. Reviewer output can forge section boundaries. So any `approve`, whether `ok` or `recomputed-approve`, also requires the shared core over `extract_json_objects(report_text)`, with the same `resolved` and `strict_empty=False`, to return `approve`. Otherwise the result is `request_changes` with `reason=cross-check-blocking`. The effective verdict is therefore never looser than `process` over the same report with the same ledger.
5. **Never raises.** Any exception gives `verdict=error, reason=recompute-failed:<ExcClass>`. The function is pure. It does no file, process or network I/O. That purity is what lets G1c, the runner and REQ-W-08 all call it.

**Shared core.** The per-block severity, fingerprint and ledger test that `compute_verdict` applies today is extracted into a set-based core, `compute_verdict_from_set(blocks, seen, *, strict_empty)`. `compute_verdict(findings, ledger_path, ...)` becomes `compute_verdict_from_set(blocks, load_ledger(path), ...)`, and its behaviour stays byte-for-byte the same. `effective_verdict` calls that core for each JSON section, so there is one severity and ledger rule, not a third copy.

**What stays unchanged.** `aggregate_verdicts`, `_cmd_aggregate`, the header that `run_second_review.sh` writes, its exit codes and the #683 ratchet all stay as they are. The header remains the record of the run. `effective_verdict` is the judgement at gate time. No producer changes.

**CLI.** `second_review_logic.py effective --file <report> --ledger <path|-> [--vendors agy,codex]` prints the dict as one JSON line and exits 0 for any verdict. It exits 2 only on a usage error. With `--ledger -` it uses the empty set. Two things use it:
- the acceptance re-runs (AD-6);
- a follow-up issue that moves the oversight-evaluator's prose recompute (`compute_verdict` only, so blind to prose sections) onto it. That migration is **not** absorbed here, because evaluator prose is protected surface and has its own review.

**Callers may be stricter, never looser.** A caller may add preconditions on top of the function: report selection, range coverage (#2073), coverage of the reviewer's input (#2492), refusing prose, binary-file holds, or vendor-set checks. A caller may never turn a non-`approve` result into a pass. "One rule" means exactly this: every gate that judges a second-review verdict calls this function, and none re-implements severity, fingerprint or disposition logic.

## AD-2: REQ-W-08 uses AD-1 with the step's own ledger (S1)

- **Selection.** The latest report is still the one judged, but the glob becomes a full match on `step<N>-<YYYYMMDDTHHMMSS>[Z].md`. That is the name `run_second_review.sh:388` writes. With the bare glob, step `1657` also matched `step1657-r4-*` and notes files. This fix is taken from `1d5bbda84`. It concerns which artifact is the step's report, not which range that report covers, so it does not belong to #2073.
- **Ledger.** The ledger is exactly `.claudetmp/second-review/step<N>-ledger.jsonl`, read with `load_ledger`. It is never derived from the artifact name.
  - A missing ledger means the empty set.
  - An unreadable ledger (any `OSError` other than `ENOENT`) fails closed with `verdict=error`.
  - Malformed ledger lines are skipped, as `load_ledger` already does. Skipping can only drop a disposition, which is the fail-closed direction.
- **Dispositions.** REQ-W-08 accepts `fixed` and `filed:#N`, exactly the dispositions `load_ledger` counts as resolving and the oversight-evaluator honours (#983, #1989). The worker gate is the author's own pre-check, so it trusts the author's ledger as much as the evaluator already does. The authority review (AD-3) is the check that does not.
- **Vendors.** `required_vendors=None`. Which vendors the tier needs is still decided by the runner's header. A `skipped` or `error` header fails at rule 1. #2084 adds no tier-to-vendor-coverage check: that belongs to report selection, #2073 and #2492.
  - **Residual, named:** a single-vendor delta report, such as `step2402-…T203633`, is judged on its own. Today's gate would pass it too if its header said `approve`.
- **Pass and fail.** The check passes only when `verdict == "approve"`, keeping the #1197 allowlist. The `CheckResult` detail always names the header verdict, the recomputed verdict and its reason, and `new_blocking` with each finding's `fp8` and severity. That lets a worker see which finding is undispositioned.
- **Loading.** `pr_readiness` loads `scripts/oversight/second_review_logic.py` by file path, relative to its own `__file__`, never relative to `repo_root`, because tests point `repo_root` at `tmp_path`. This reuses the `_load_oversight_module` pattern from `4fcb3b65a`.
- **What is not reused from `4fcb3b65a`.** The "`aggregate_verdicts` AND `compute_verdict` must both approve" rule (VF-3 shows it fails the target cases), the `reviewed_range` selection, and the "every later artifact must approve" rule. The last two belong to #2073.

**SPEC-317 is not edited.** Today's row, "second-review with non-error verdict", already permits a ledger-recomputed `approve`. The code was stricter than the row (VF-7), and after S1 it is still at least as strict as the row. So S1 makes no change to the row, the gate's meaning is consistent with the spec, and Condition 14 is not triggered by #2084. The rule is documented in this ADR and in the function's docstring. When #2073 lands in v0.7.10, it edits the row for its range rule under its own human authorization, and can mention the ledger recompute in the same edit.

**Separation from #2073.** #2084 owns judging a report that has already been chosen. #2073 owns choosing it (exact `reviewed_range`, later artifacts). #2492 owns proving that the chosen report's input covered the diff. When #2073 is re-adopted (#2126 protocol), it drops its own `_second_review_effective_verdict` and calls AD-1 on each artifact it selects. The prior branch's REQ-W-08 sign-offs are therefore orphaned for the verdict half (see Startup-gap recovery).

## AD-3: The authority review uses the same function, with a disposition set only the overseer derives

**The disposition set is a per-caller input, and the trust level is a property of the gate.**

| Gate | Source of `resolved` | Dispositions honoured |
|---|---|---|
| Worker REQ-W-08 (S1) | the worker's local step ledger | `fixed`, `filed:#N` |
| Overseer authority review, S2a | none: the empty set | none (ADR-2357 item 1, unchanged) |
| Overseer authority review, S2b (if the human answers A or B) | GitHub-verified deferrals only (AD-4) | verified `filed:#N` only, **never `fixed`** |

`fixed` is never honoured by the authority. A claim that something is fixed is checked by re-reviewing the new head, and the authority's own run *is* that re-review. If the finding comes back, the claim was false.

**S2a (no ledger, already authorized).** `classify_run` derives each vendor's status and the run's outcome from `effective_verdict(report, frozenset(), required_vendors=vendors_list(vendorset))`. It keeps every stricter precondition it has today:
- the header, range and vendor-set consistency checks;
- `review-inconsistent`, `binary-unreviewed`, `prompt_not_consumed` and `diff-too-large`;
- prose that is not `request_changes` becomes `unparseable`;
- mixed results follow A2.

The single behaviour change is VF-5. A vendor `request_changes` with **zero blocking findings** becomes `approve` for that vendor. Low and medium findings are still listed in the record and in the verdict body as information, but they are not bounce entries. A prose `request_changes` keeps its synthetic `sr-<vendor>-verdict` entry, and so does a malformed section or a basis-less `request_changes`.

ADR-2357 item 1 holds unchanged in S2a: no ledger, `--record` and `--reset` refused, test 7 as written. This alone removes the "new lows" half of the bounce loop.

**Re-deriving existing records.** Records written before S2a have a stored `verdict` produced under the old rule. A record without the S2a rule marker is re-derived from its stored, integrity-checked report in `runs/`, at no vendor cost. It is never reused as-is. If the report is missing or fails the record-integrity rules (ADR-2357 AD-9 correction, owner/mode/no-symlink), the record is treated as a cache miss, which means one vendor re-run. That is fail-closed. Cleanup of `runs/` (the A3 follow-up) must keep a record's report for as long as the record is valid.

**Condition (b) (S2a).** In `overseer.md` step 4a, the verdict clause of condition (b) ("or names one whose verdict is not approve/unresolved-free") is removed. The verdict is decided only by the OSR line, which is the overseer's own derivation through AD-1. The presence clause stays: at MEDIUM or above, the body names no second review, or at HIGH, no agy or no codex review. ADR-2357 S2 still removes that clause later, under its own ordering. `bootstrap/overseer-cron-prompt.md` gets the matching sentence.

This is how requirement 2's "derive it from reports + ledger, never the PR body" is met. The overseer's report is its own authority run. The overseer's ledger is the empty set in S2a, and the verified deferral set in S2b. The worker's report and ledger are neither reachable (VF-4) nor trusted (ADR-2357 VF-2).

**Why S2a does not wait for #2428 (S1d) or #2429.**
- The verdict clause in (b) reads text the worker writes, and a worker that wanted to pass would write `approve`. So the clause is no defence against a forged record (#2428) or a shadowed runner module (#2429), and removing it does not weaken either control.
- S2a adds no new approval path. It changes which vendor outputs count as clean, and the change is the same severity rule the evaluator already uses.
- ADR-2357 S2's preconditions still govern the removal of the presence clause.

## AD-4: Verified deferrals for the authority review (S2b; only if the human answers A or B)

This is the mechanism for requirement 3. It is designed so that the PR author's own words never clear an authority finding.

1. **No local input.** The authority never reads a worker ledger, a worker report or the PR body.
2. **Where a deferral lives.** A deferral is an open GitHub issue in the same repo that carries a code-owned **deferral marker**:

   ```
   <!-- hos-finding-deferral v=1 fp=<sha256 of fingerprint, hex> source=<issue#> sev=<severity> -->
   ```

   The marker appears in the issue body, or in a comment on it, and must be authored by the **worker App login**. The marker is posted by tooling: `run_second_review.sh --record <files> <class> filed:#N` in worker mode, through `bootstrap/post_comment.sh`. A model never composes it by hand. Markers from any other login are ignored. That includes the Human-proxy App, which is not a human (`BOT_ACCOUNTS`).
3. **How the overseer verifies it.** The overseer reads GitHub itself, through `scripts/automation/lib/github.py`, inside a new module `scripts/automation/lib/finding_deferrals.py`. A deferral counts only when every one of these holds:
   - the issue exists, is open, and is not a pull request;
   - the marker's `fp` equals the finding's fingerprint hash, and the fingerprint is not degenerate;
   - the marker's `source` equals the PR's source issue, which the overseer derives from the PR's head ref `worker-<issue>-…`, the name `bootstrap/create_branch.sh` gives it;
   - the marker's `sev` is greater than or equal to the finding's severity. A deferral filed as `high` cannot cover a later `critical`.

   Any read failure means "not deferred", which is fail-closed.
4. **Scope.** A deferral covers only PRs built for its `source` issue. It never silences the same fingerprint on unrelated work.
5. **Evaluation time.** The effective verdict is computed when the gate runs, from the immutable stored report plus the deferral set read at that moment. This happens both when the OSR line is emitted and again inside G1c. A deferral recorded after a bounce therefore takes effect on the next cycle without a new head, and a deferral issue that has since been closed stops counting immediately.
6. **Visible and countable.** Each record and OSR line carries `deferred=<k>`. The verdict body lists every honoured deferral as `fp8 → #issue`. The #2358 check marker (`CHECK_MARKER_RE`) gains a `deferred=` field, so deferred approvals can be counted from GitHub.

**Under answer A** (recommended), when deferrals are present the result is `verdict=approve-deferred` (`deferred > 0`). Two things follow:
- **The overseer never merges it on its own.** G1c refuses `--event approve` with a new refusal reason, `second_review_deferred`. The PR takes the PROPOSE_ONLY path: a `comment` verdict with Expected action `APPROVE` that lists the deferrals, plus a human reviewer request.
- **S1d makes that check mechanical.** S1d (#2428) is what makes the `comment`-with-`APPROVE` check mechanical, so S2b extends S1d's check to accept `approve-deferred` and is `blocked_by` #2428.

**Residual trust (named).**
- **CWE-345 (insufficient verification of data authenticity), partially closed.** The authority confirms that a deferral exists, is public, is scoped to this work, and was posted by the worker App. It cannot confirm that deferring was the *right* decision. The author can still defer its own finding by filing an issue, and that is the remaining self-attestation. Answer A puts a human approval between that attestation and any merge. Answer B does not.
- **Same-uid forgery of the overseer's records and reports before S1d.** This is the existing ADR-2357 residual, unchanged.
- **Fingerprint drift (VF-8).** If agy re-labels a deferred defect under a new `category`, it does not match and bounces again. That is fail-closed, so it costs repeats rather than safety. Classes are not normalized across vendors here.

## AD-5: What stays fail-closed (requirement 4)

`error`, `skipped`, `pending`, `unparseable`, a missing header, an unknown header value, a missing or `SKIPPED` required vendor, more than one section for one vendor, an empty body, duplicate JSON keys, a malformed block, a basis-less `request_changes`, a prose `request_changes`, a degenerate fingerprint, an unreadable ledger, and any exception inside the function: none of these can pass, at either gate.

The authority's holds stay exactly as ADR-2357 AD-3 defines them, including `binary-unreviewed`, `diff-too-large` and `review-inconsistent`. The #2073 range check is not part of #2084 (AD-2).

## AD-6: Acceptance procedure

- **S1.** Re-run REQ-W-08 on the latest step report for #2014 and #2402, using `step2014-ledger.jsonl` and `step2402-ledger.jsonl` from the Worker clone. Also run `second_review_logic.py effective` on the reports in the VF-3 table and on #1666's. Record the output in the S1 PR. Expected results:
  - every report whose blocking findings are all dispositioned, or which has only low and medium findings, gives `approve`;
  - `step2014-…T072455` gives `request_changes` with 3 new blocking findings.
- **S2a.** Re-run `classify_run` (offline, on the stored reports in the Overseer clone's `runs/`) on the reports behind the PR #2490 and PR #2491 F2/F3 bounces. Bounces that were caused only by non-blocking `request_changes` become `approve`. A genuinely new blocking finding still gives `request_changes`. ADR-2357 test 7 still passes unchanged.
- **S2b.** On the same reports, with verified deferral issues in place for the already-filed findings, the result is `approve-deferred` (A) or `approve` (B), and is never `approve` under A. A seeded worker ledger marking the same fingerprints `fixed` still changes nothing.

## AD-7: Slicing (#2155 proportionality)

Each slice merges independently and is never weaker than today. Per-slice detail belongs to the TDs.

| Slice | Contents (indicative) | Surface | Depends on |
|---|---|---|---|
| **S1**: shared function + REQ-W-08 | `scripts/oversight/second_review_logic.py` (`effective_verdict`, `effective` CLI); `scripts/oversight/validation_logic.py` (`compute_verdict_from_set` extraction, behaviour unchanged); `scripts/automation/lib/pr_readiness.py` (REQ-W-08); tests under `tests/oversight/` and `tests/automation/test_pr_readiness.py`; prompt artifact; this ADR; TD-2084-S1; `SCRIPTS-INDEX.md` if regenerated | not protected | none. **Lands without #2073.** |
| **S2a**: authority severity rule + condition (b) | `scripts/automation/lib/overseer_second_review.py` (`classify_run` / `_vendor_status` via AD-1; re-deriving legacy records); `scripts/automation/pr_review_cli.py` (G1c reads the re-derived verdict); `.claude/agents/overseer.md` (verdict clause of (b) removed); `bootstrap/overseer-cron-prompt.md`; tests (`test_overseer_second_review.py`, `test_pr_review_resolution.py`, `test_route_pr.py` anchors); ADR-2357 correction note; TD-2084-S2a | **protected** (CODEOWNER gate; `.claude/agents/**` is edited by the top-level session, never `coder`, #1347) | S1 |
| **S2b**: verified deferrals | `scripts/automation/lib/finding_deferrals.py` (A); the runner and G1c consume it; `scripts/run_second_review.sh` (`--record filed:#N` posts the marker in worker mode); the `CHECK_MARKER_RE` `deferred=` field; the `approve-deferred` token and the `second_review_deferred` refusal (under A); `overseer.md` prose; an ADR-2357 amendment (traceability row 1 re-scoped); tests | **protected** | S2a, **#2428 (S1d)**, and **the human's answer to Q1** |

#2402's rebuild is unblocked on this issue once S1 and S2a land, since S2b is not needed for the non-blocking case that dominates VF-3. Its other blocker, #2492, is unchanged. If the human answers C, S2b is closed and not built.

## AD-8: Test list (required behaviours)

**The function, S1:**
1. A blocking finding ledgered `filed:#N` gives `approve`, with the finding listed under `dispositioned`.
2. A blocking finding ledgered `fixed` gives `approve` with a worker ledger. With the empty set, the same report gives `request_changes`.
3. A new blocking finding alongside a ledgered one gives `request_changes`, and only the new one is in `new_blocking`.
4. A `request_changes` with only low and medium findings gives `approve` (the VF-3 rows, as fixtures).
5. A prose `request_changes` section, even with a full ledger, gives `request_changes`.
6. Headers `error`, `skipped`, `pending` and `unparseable`, a missing header, and an unknown header (`reject`, `changes_requested`) each fail and are never recomputed.
7. Each of these fails: a missing or `SKIPPED` required vendor; two sections for one vendor; an empty body; duplicate keys; a malformed `findings`; a basis-less `request_changes`.
8. A degenerate (class-less) blocking finding is never dispositioned.
9. An `approve` header whose body holds a new blocking finding gives `request_changes` (no false upgrade).
10. An exception inside gives `error` (fault injection).
11. `compute_verdict` output is byte-identical before and after the `compute_verdict_from_set` extraction, across the existing `validation_logic` test corpus.

**REQ-W-08, S1:**
12. The step's own ledger is used. A sibling step's ledger and a sibling step's report (`step1657-r4-*`) are ignored.
13. A missing ledger is treated as the empty set. An unreadable ledger gives FAIL.
14. A below-MEDIUM tier is still exempt.
15. The FAIL detail names the header verdict, the recomputed verdict and each new finding's `fp8`.
16. The function is loaded relative to the module's path, never `repo_root`.

**Authority, S2a:**
17. A vendor `request_changes` with no blocking findings gives `approve`. With a blocking finding it gives `request_changes`, with an `sr-` entry per new blocking finding.
18. Prose `request_changes` still produces the `sr-<vendor>-verdict` entry.
19. ADR-2357 test 7 (ledger isolation) passes unchanged.
20. A legacy record is re-derived from its stored report with no runner call. A missing or tampered report gives a cache miss.
21. G1c accepts the re-derived `approve` and refuses a re-derived `request_changes`.
22. The doc anchors in `overseer.md`: condition (b) no longer contains "whose verdict is not approve".

**Authority, S2b:**
23. A verified deferral gives `approve-deferred`, or `approve` under B.
24. Each of these is not a deferral: a closed issue; a marker from another login; a marker whose `source` does not match the PR's issue; a marker with a lower `sev`; a degenerate `fp`; a GitHub read error.
25. A seeded worker ledger marking the finding `fixed` changes nothing.
26. Under A, G1c refuses `--event approve` with `second_review_deferred`, and the `comment`-with-`APPROVE` check (S1d) accepts `approve-deferred` only when the body lists the deferrals.
27. A deferral recorded after a bounce takes effect on the same head next cycle.

## Traceability

| Requirement / acceptance | Decision |
|---|---|
| R1. The verdict is the ledger-aware recompute; pass on 0 undispositioned blocking findings | AD-1 rules 3-4; AD-2; tests 1-4, 9 |
| R2. REQ-W-08 and condition (b) apply one rule through one code path; the overseer derives the verdict itself, never from the PR body | AD-1 ("one rule"; callers stricter, never looser); AD-2; AD-3 (condition (b) verdict clause → OSR, derived through AD-1); tests 17, 22 |
| R3. An already-ledgered repeat does not re-block the authority; a new blocking finding still bounces | AD-3 S2a (non-blocking repeats); AD-4 (verified deferrals, if the human approves); tests 3, 17, 23-27 |
| R4. `error`, `skipped` and unparseable stay fail-closed; #2073 is coordinated | AD-5; AD-2 separation from #2073; tests 5-8, 10 |
| Acceptance: re-run on #2014 S1a and #2402 heads passes unless a new blocking finding exists | AD-6; VF-3 fixtures; tests 1-4 |
| Acceptance: tests for a ledgered repeat (pass), new blocking (fail), and error/skipped/unparseable (fail) | tests 1, 3, 6, 23 |
| ADR-2357 item 1: the worker's ledger cannot clear the overseer's review | AD-3 table (the worker ledger is never an authority input); test 19, test 25 |
| SPEC-317 consistency, Condition 14 | AD-2 (no row edit) |
| #2492 interface boundary | AD-1 (callers may be stricter, never looser); AD-2 (selection and coverage are the caller's job) |

## Human decision required

**Q1 (blocks S2b only).** ADR-2357 item 1, a required item from your 2026-11-15 ruling, says the worker's dispositions never clear the overseer's own review. Requirement 3 asks that a repeat of an already-filed blocking finding not re-block. S2a already removes repeats that are *non-blocking*, without any ledger. What remains is a *blocking* (`high` or `critical`) finding the worker has filed as `filed:#N` and agy or codex raises again. How should the authority count it?

- **A (recommended). A verified deferral turns a bounce into an approval request, never an autonomous merge.**
  - The overseer verifies the deferral itself on GitHub: an open issue, a marker from the worker App, scoped to the PR's source issue, with severity at least as high (AD-4). `fixed` is never honoured.
  - The result is `approve-deferred`. G1c mechanically refuses the overseer's own `approve`. The PR goes PROPOSE_ONLY, with the deferrals listed, to your approval.
  - Repeats stop bouncing, and no PR merges on the author's own deferral without a human seeing it.
  - Cost: these PRs need your merge approval. Many HIGH PRs already do under #2385 Q2 C.
- **B. A verified deferral counts as a full `approve`.** The verification is the same as A, but auto-merge is allowed. This is the most autonomy. The residual is that the worker can unilaterally defer its own high or critical finding and the PR merges, with only the public deferral issue as the trace.
- **C. No deferrals in the authority review (ADR-2357 item 1 stands).** Repeated blocking findings keep bouncing until the cap and then come to you, as today. Requirement 3 is met only for non-blocking repeats (S2a). S2b is not built.

**Recommendation: A.** It is the only option that meets requirement 3 while keeping item 1's intent that the author's word alone never clears the authority. It also needs no new trust primitive beyond public GitHub state and a check that S1d already makes mechanical. Please answer `2084 Q1 A`, `B` or `C` on #2501 (the S2b issue, split out so this question does not hold #2084's S1 and S2a). S1 and S2a proceed meanwhile.

## Consequences and residual risks

- **The gates agree.** The worker gate and the evaluator now agree on severity semantics. The evaluator still runs its own prose recompute until the follow-up moves it onto AD-1's CLI. Until then it is blind to prose `request_changes` (VF-2), and that gap is pre-existing and not widened here.
- **Medium and low findings stop blocking at the authority (S2a).** Under the 2026-11-30 rule they are information only. A vendor that labels a real defect `medium` is not bounced. This is the same trade the evaluator already makes.
- **Worker gate trust.** REQ-W-08 still honours the author's `fixed`. It is a pre-check, and the authority (S2a/S2b) never honours `fixed`.
- **Fingerprint collision (CWE-697), residual, ruled in the S1 second review on 2026-12-02.** The ledger key is `(sorted files, class)`. The ledger records no severity and no per-defect identity: `record_ledger_entry` writes `files`, `class`, `disposition` and `ts`, and `--record` takes `<files> <class> <disposition>`. As a result, an earlier disposition clears any later finding with the same file set and class, including one of higher severity. This already holds today in `aggregate --ledger` (#2036), in `process`, and in the evaluator's recompute. S1 extends the same rule to REQ-W-08 instead of creating a new one.
  - **Who it affects.** It affects only gates that honour author dispositions. The authority review uses the empty set (S2a) and so is not affected. S2b's deferral marker already requires `sev` to be at least the finding's severity (AD-4). That check closes the severity-escalation case there, but not a collision between two findings of the same severity.
  - **The fix.** The fix is a ledger schema change across every consumer of `validation_logic`: record severity, a severity ceiling on silencing, and a migration for legacy entries. It is tracked as #2503. S1 does not take it on, because a one-gate severity ceiling would break "gates agree" and the byte-identity of `compute_verdict` (test 11).
  - **Ruling.** The human ruled `2084 A` on 2026-12-03, after the bounce of PR #2504 (F1): accepted as a residual for S1, and fixed by #2503.
- **Severity-invalid findings fail closed (CWE-20, PR #2504 bounce 1, F2; fixed in S1 under ruling `2084 A`).** The shared core counts one NEW, unsilenceable blocking finding for any block with a finding whose severity is missing, not a string, or not a known severity (TD-2084-S1 §F2). This applies to every consumer of the core, including `process`. It narrows AD-1's "byte-for-byte the same" to inputs whose findings all carry a valid severity. That covers the whole existing test corpus, so test 11 holds, and every live report. On any other input the core is now stricter, never looser. A finding that is invalid this way has no fingerprint, so no ledger disposition clears it. Such a step converges only when a re-run produces valid output, and otherwise it escalates at the loop cap. The header aggregators are not changed. `process` runs after `aggregate` in `run_second_review.sh` and never downgrades, so the header as finally written is strict. The authority classifier `overseer_second_review._vendor_status` keeps its own loose severity loop. After S1 it fails closed only through `classify_run`'s header cross-check, as a `review-inconsistent` hold rather than `request_changes` (TD-2084-S1 architect review iteration 2, A-2 pins this). Aligning `_aggregate_full`, `_all_blocking_ledgered`, `_vendor_status` and the runner's issue-creation site with the core is a follow-up (A-1). Architect ruling Q-2, 2026-12-03: the narrowing is accepted.
- **Forged section boundaries (CWE-20/CWE-345, codex high at `95235846a`; #2502 item 1, partly fixed in S1).** `effective_verdict` returns `approve` only if a whole-report recompute through the same core, with the same `resolved`, also approves (TD-2084-S1 §F3, R-13). So a JSON finding that an unbalanced fence moves out of its vendor section still blocks, and REQ-W-08 is no longer looser than the header gate it replaced. This holds whether or not the forged fences balance. Residual: a **prose** `request_changes` hidden that way is still missed. `aggregate` misses it too, so this is not a widening. The prose half stays in #2502, which must land before S2a (a `blocked_by` edge). Fence-balance counting does **not** close it, because an attacker can balance the fences. #2502's fix is an unforgeable producer delimiter in `run_second_review.sh`, honoured by `_split_sections` (architect ruling Q-3, A-5, 2026-12-03).
- **Coverage residuals.** Vendor coverage and reviewer-input coverage of the judged report stay residuals owned by #2073 and #2492.
- **CWE-345 (S2b).** The residual is limited to self-deferral by the author, which is visible on GitHub. Under A it is always followed by a human merge approval.

## Startup-gap recovery

- **Should this have been settled earlier?** Yes, in part. ADR-2357 decided that the authority uses no ledger (item 1). It did not decide how findings already deferred through #983/#1989 are treated when a vendor raises them again, or that `classify_run` would bounce a non-blocking `request_changes` that the evaluator passes. Both consequences were foreseeable. The worker annotates #2084 with a `startup-artifact-gap` note referencing ADR-2357, or opens an issue for it.
- **Affected sign-offs.**
  - **ADR-2357 S1a, S1b and S1c (merged): the sign-offs stand.** They were approved for the behaviour they shipped. S2a changes `classify_run`'s mapping for non-blocking `request_changes` and re-derives legacy records. The code that S1a's test 5 (normalizing) and test 7 (ledger isolation) cover is re-reviewed in S2a against this ADR. Both tests must still pass unchanged.
  - **The ADR-2357 amendment traceability row 1 is re-scoped only if Q1 is A or B.** That is done by an ADR-2357 amendment in S2b, not here.
  - **The `worker-2073-…` branch (`22d121283`): its REQ-W-08 verdict sign-offs are orphaned.** That logic is superseded by AD-1 and AD-2, and it fails VF-3. When #2073 is re-adopted in v0.7.10, its code review must be redone against AD-1. Its range-check sign-offs stand only for the range half, and still need #2073's own human authorization (Condition 14) for the SPEC-317 row.
  - **#2402's held branch** is re-adopted under #2126 after S1 and S2a (and #2492). Its reviews are re-run anyway.
  - **#2014 S1a (PR #2494)** is human-approved and is not reopened. Acceptance only re-runs the gates on its head.
