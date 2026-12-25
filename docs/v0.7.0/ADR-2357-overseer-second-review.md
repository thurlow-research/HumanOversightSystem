# ADR-2357: At MEDIUM and above, the overseer runs the cross-vendor second review itself, and its own result decides the PR

**Status:** PROPOSED (revision 2, with in-place corrections C1-C7 from technical-design and A1, A2, A5 and A6 from the architect's TD-2357-S1a review on 2026-11-16, all marked inline, plus the TD-2357-S1b correction note of 2026-11-18 before "Amendment traceability"). It binds `technical-design` and `coder` once the human accepts this design PR. Revision 1 (2026-11-15) was never reviewed. Its AD-1 placement (inside the model's Bash tool, 270 s vendor cap) is withdrawn by the Q1 ruling.
**Date:** 2026-11-16 (rev 2), 2026-11-15 (rev 1)
**Author:** architect (autonomous worker cycle)
**Issue:** #2357, which is the first slice of epic #1709. **Milestone:** v0.7.0, bucket 1. **Risk tier: HIGH.** The change touches protected surface (`.claude/agents/overseer.md`, `bootstrap/**`, `bin/hos-cron`, `scripts/automation/**`), so the CODEOWNER gate applies. Edits to `.claude/agents/**` are made by the top-level session, never by `coder` (#1347).
**Product boundary:** the human ruled on 2026-11-15 and accepted two costs: roughly twice the agy and codex calls, and longer overseer cycles. The new user-visible failure modes are all forms of "the PR is not approved". (1) A vendor failure, an oversized diff, or a stuck review holds the PR with `needs-human` and a reason. Acceptance 3 requires this. (2) A review that has not finished yet leaves the PR unapproved until a later cycle. (3) An interactive overseer session cannot approve a PR unless a cron cycle, or a human running the runner, has recorded a review for that head (AD-9). (4) *(Added by the architect in TD-2357-S1a review, A1.)* A PR whose diff contains a binary file or a submodule pointer is never auto-approved. It is held `binary-unreviewed` for a human, because no vendor can read that content. That is item 9's "partial coverage is never an approval" applied to unreadable content. It has had zero occurrences on `main` since 2026-08-01. None of these changes cost, retention or topology beyond what the ruling accepted, so no further PM or human clearance is needed. The human reviews this PR at the CODEOWNER gate and can reject (3) or (4) there. **(4) is called out explicitly for that review.**

## Rulings (binding)

- **Q1 = B (ScottThurlow, 2026-11-15).** The overseer's second review runs in a **pre-model phase of `bin/hos-cron --role overseer`**, not in the model's Bash tool. The phase has no 600 s tool cap and keeps the normal `SECOND_REVIEW_VENDOR_TIMEOUT=900`.
- **Q2 = A.** This PR may edit the `.claude/settings.json` allowlist. **That edit is no longer needed and is dropped.** The model never calls the runner. `bin/hos-cron` calls it as an ordinary unsandboxed host process. The model only passes a findings file path to `bootstrap/merge_authority.sh route` and uses `bootstrap/edit_issue.sh` and `bootstrap/pr_review.sh`, all of which are already allowlisted.
- **Codex amendment items 1-10 (2026-11-15) are required.** The traceability table at the end maps each item to the AD that satisfies it.
- **#2358 addition.** The overseer's result must be countable from GitHub alone: a machine-readable marker in the verdict or bounce comment naming PR, head, tier, vendors, verdict and whether it caused a bounce (AD-4).
- **Not-adopted codex item, option A.** The evaluator, security and reliability reviewers stay worker-attested until #1815, #2327 and #1643. They are out of scope here.
- **Epic #1709.** This is the first slice. The storage layout, the record schema and the approval gate are keyed by a `check` name (`second-review`), so later #1709 slices add checks without replacing this one (AD-2, AD-9).

## 0. Verification findings

All line numbers are against this branch at `7df317440`.

- **VF-1 (diff from objects only).** `run_second_review.sh --diff A..B` builds the diff with `git diff "$DIFF_REF"` in cwd and records the range as full SHAs (`scripts/run_second_review.sh:297-304`). It needs only the commit objects. `bootstrap/review_worktree.sh --pr N --expect-sha <sha40>` fetches `refs/pull/N/head` into `FETCH_HEAD` and exits 4 if the head moved (header, lines 11-24). So the main checkout can review a PR without any local branch, and diff-only mode (SPEC-379, line 120) needs no PR tree on disk.
- **VF-2 (ledger can clear a finding).** `LEDGER_FILE=.claudetmp/second-review/step<STEP>-ledger.jsonl` (line 171). `aggregate --ledger` (line 1054) downgrades `request_changes` to `approve` when every blocking finding is ledgered (`scripts/oversight/second_review_logic.py:329`), and `process --ledger` (line 1084) treats ledgered fingerprints as not new. `--record` writes the ledger (lines 150, 183). Any ledger in authority mode lets the author's dispositions clear the authority's findings. `aggregate` accepts no `--ledger`. `process` requires `--ledger` (`scripts/oversight/validation_logic.py:792`) but treats a missing file as empty (`:423-435`).
- **VF-3 (silent pass and substitution paths).** `skipped` exits 0 (lines 233-249). At HIGH, codex stands in for a missing agy and runs one combined review (lines 255-257, 1002-1017). `--score` absent reads `.claudetmp/oversight/validators/summary.json` from cwd (line 196), and the validator digest also reads it from cwd (line 443). Either file may describe a different PR.
- **VF-4 (cwd config).** The runner reads `.env` (line 90, lower-only clamp) and **sources** `scripts/framework/config.sh` from cwd (line 382), which runs it as shell. With a PR tree as cwd, that is code execution of the author's file. With the overseer's main checkout as cwd, it is main's file.
- **VF-5 (side effect).** `create_finding_issues` (line 470) runs `gh issue create` for each high or critical finding and is called on every vendor path (lines 998, 1015, 1035).
- **VF-6 (oversize).** `vendor_invoke` refuses a prompt over the vendor ceiling (agy 180,000 bytes, `scripts/oversight/lib/vendor_invoke.sh:92`), recording `outcome_detail: prompt_too_large`, and never launches the binary (`:309-317`). The runner already greps for it (line 1171). It is a refusal, not a truncation.
- **VF-7 (timing).** Vendors run in sequence. agy can be invoked twice (one prose-reinforce retry, lines 766-790), so a HIGH run is at most 3 x 900 s plus overhead, about 2,800 s.
- **VF-8 (cron session cap and lock).** `HOS_CRON_MAX_SECONDS` wraps **only** the claude session (`bin/hos-cron:2342-2343`). Anything before line 2342 does not count against it. The overlap lock's staleness ceiling is `2 x HOS_CRON_MAX_SECONDS`, floored at 3,600 s (`:324-327`). It is measured from the lock directory's mtime (`:344-345`), and a contender reclaims at or above the ceiling regardless of PID liveness (`:370-373`). With this project's `hos_max_seconds=10800`, the ceiling is 21,600 s. With the default of 1,800 s, it is 3,600 s. One HIGH review (VF-7) plus a full claude session at the default cap would exceed that unless the holder refreshes the mtime.
- **VF-9 (trusted checkout).** After sync, `bin/hos-cron` fast-forwards the working tree only when HEAD is `main` (`:1924-1938`). Otherwise it moves `refs/heads/main` without touching the tree (`:1941`). "Run the tool from the main checkout" is trustworthy only when HEAD is `main`, HEAD equals `origin/main`, and tracked files are clean.
- **VF-10 (audit log is not overseer-owned).** Every role pushes `audit/log/**/*.json` to the unprotected `audit-log` branch, and a workflow commits those files to `main` (`bin/hos-cron:568-628`). The worker's audit records therefore arrive in the overseer's `audit/log/` on the next sync. An `overseer-second-review` event in `audit/log/` is **forgeable by the worker**. It can be evidence, never authority.
- **VF-11 (route re-reads the head).** `route` re-fetches the PR and takes `head_sha` from it (`scripts/automation/merge_authority_cli.py:1206-1207`). It pins that head again just before writing (`:1061-1069`, `:1384`). The argv surface deliberately has no `--head-sha` (`:188-195`, §3.4.0 Rule A). The findings file's top level must be exactly `{"findings": [...]}` (`scripts/automation/lib/merge_authority.py:1724-1729`). The CLI parses the JSON itself before canonicalizing it (`merge_authority_cli.py:1185-1203`).
- **VF-12 (approval is head-pinned).** `pr_review_cli.py submit-verdict` re-fetches the PR and posts with `commit_id = pre.head_sha` (`scripts/automation/pr_review_cli.py:747-904`). Refusal guards G0-G2 sit before the POST (`:792-880`). Branch protection sets `dismiss_stale_reviews: true` (`scripts/framework/setup_branch_protection.sh:171`), so an approval covers only the head it names. The wrapper already appends a code-owned marker and refuses a body that contains one (`pr_review_cli.py:934-946`).
- **VF-13 (tier inputs available without the model).** `scripts/oversight/change_classifier.py --tier-floor --base <sha> --head <sha>` re-derives a deterministic floor from git objects only (`:323-345`, `:670-676`, `:716`). The worker records its validated tier in each commit's `AI-Risk:` trailer (W-10). `run_validators.sh --diff` lists the changed names but scores the files **in cwd** (`scripts/oversight/run_validators.sh:73-85`, `:125-131`). In the main checkout that means main's copy, not the PR's, so it is not a valid pre-model tier source as is.
- **VF-14 (existing lock primitive).** `merge_authority._bounce_lock` is a kernel `flock` with a timeout and transient/deterministic classification. It is safe across sandbox PID namespaces (`merge_authority.py:2355-2432`; the range was corrected by TD-2357-S1a C1). Reuse it rather than writing a second one.

## AD-1: Placement. A pre-model phase in `bin/hos-cron --role overseer`

**Where.** It is a new block in `bin/hos-cron`, placed after the main-sync guards (`:1862-1941`) and the overseer branch-reap block (`:1781-1848`), before `# ── Cycle start` (`:2284`). The PR list is `_HOS_ACTIONABLE_PRS` from the existing pre-filter (`:1537-1596`).

**Trusted-checkout precondition (VF-9).** Before any PR is processed, the phase checks that `git symbolic-ref --short HEAD` is `main`, that `HEAD` equals `origin/main`, and that `git status --porcelain --untracked-files=no` is empty. If any check fails, no PR is reviewed. Every actionable PR gets `verdict=pending reason=untrusted-checkout`, and the phase writes the `cycle-osr-untrusted-checkout` audit event. Tools always run by absolute path from `$REPO_ROOT`, with `$REPO_ROOT` as cwd.

**Per PR.** The phase loops over the PRs in the committed script, not at an agent prompt. For each PR it does four things:

1. Run `_hos_refresh_token` (`:1095`), which does nothing while the token is young.
2. Refresh the lock heartbeat with `touch "$_LOCK_DIR"` (AD-12).
3. Run `<timeout> --kill-after=30 $_OSR_PER_PR_MAX python3 -m scripts.automation.lib.overseer_second_review run --pr <N> [--cache-only]` with cwd `$REPO_ROOT`.
4. Read exactly one JSON line from the runner's stdout. Validate it, then append one context line (AD-3).

A non-zero exit, a timeout (124 or 137), or output that is not valid JSON gives `verdict=pending reason=runner-failed`. The phase never aborts the cycle. The model still runs, so merges on human approval and other duties proceed.

**After the loop.** The phase applies `needs-human` mechanically to every `hold` result (AD-3), refreshes the heartbeat and the token one last time, and hands the context block to the prompt injection at `:2494` (AD-3).

**The runner** is `scripts/automation/lib/overseer_second_review.py` with a `main()`. It is not a bootstrap wrapper, because no model calls it. It owns everything specific to one PR:

1. Fetch the PR with `scripts/automation/lib/github.py`: head SHA, base ref, labels, author.
2. Skip held PRs. If the PR carries `needs-human` or `hos-halt`, return the stored `hold` state if one exists, else `verdict=skipped-held`. Make no vendor call. This is what stops a held PR from re-spending vendor calls every cycle.
3. If the head commit or the PR's `base.sha` commit is not in the local object store, run `bootstrap/review_worktree.sh --pr N --expect-sha <head>` now to fetch them (step 6's mapping applies).
4. Set `base = git merge-base <pr.base.sha> <head>`. Compute the tier (AD-7). Look up the record under the per-key lock (AD-2). On a final hit, return it with `reused: true`. Below MEDIUM, write a `not-required` record and return.
5. With `--cache-only`, stop here and return `pending reason=budget`.
6. If step 3 did not run it, run `bootstrap/review_worktree.sh --pr N --expect-sha <head>` now, which pins the head right before the review. Exit 4 gives `pending reason=head-moved`. Any other non-zero exit gives `pending reason=fetch-failed`.
7. (Merged into step 4.)
8. Run `scripts/run_second_review.sh --authority --out-dir <run-dir> --step pr<N> --diff <base>..<head> --tier <T> --score 0` (AD-8).

*Correction (TD-2357-S1a C3, C4, C5).* Revision 2 computed the tier and the cache key before the fetch and the merge-base, but both need the head objects and `base`. It used `origin/<base-ref>`, which is stale for any base other than `main` and widens the diff past GitHub's file list. It also omitted `--step`, which `run_second_review.sh` requires (`:165-168`). Steps 3-8 above replace that order. A cache hit on a head whose objects are already local makes no fetch.
9. Classify the result, write the findings file and the record atomically, and write the audit evidence event (AD-2, AD-3).
10. Always run `review_worktree.sh --cleanup --pr N`.

## AD-2: The overseer's own state. Records, cache and lock

**Location.** Everything goes under `$REPO_ROOT/.claudetmp/overseer-authority/second-review/` in the **overseer's** clone. That location is persistent working state: never reaped, never committed, never synced (CLAUDE.md "Temp and working-state locations" rule 2). It is not under `audit/log/` (VF-10) and not under `.claudetmp/second-review/`, which is the worker-style runner's directory and holds ledgers (VF-2). The worker cannot write it because it lives in a different clone, outside the worker sandbox's allowed paths. The design relies on that boundary and states it here.

```
records/pr<N>-<head40>-<vendorset>.json   final or hold record (vendorset = "agy" | "agy+codex" | "none")
runs/pr<N>-<head12>-<UTC-ts>/             run_second_review out-dir: raw report, findings.json
```

**Record schema (v1):**

```
{schema: 1, check: "second-review", repo, pr, head_sha, base_sha, range, tier, tier_sources,
 vendors_required, vendors_run, status: "final"|"hold", verdict, reason, unresolved_findings,
 findings_file, outfile, files_reviewed, binary_files, hold_label_applied, vendor_failures, created_at}
```

- **Key.** The key is repo, PR, base, head and the required vendor set. Repo and base are verified fields inside the record. The filename carries PR, head and vendor set, because one clone serves one repo and the base is almost always a function of the head. *(Corrected by architect, TD-2357-S1a A5. Under C4, base is `merge-base(pr.base.sha, head)`. It can change for an unchanged head when the base branch absorbs some of the head's ancestors, for example when a stacked PR's parent merges. The lookup therefore always passes `base_sha`. A mismatch is treated as absent, and the re-review atomically replaces the record at the same filename, which now covers GitHub's narrower diff.)*
- **Locking.** *(Corrected by architect, TD-2357-S1a A6: the lock key is `(repo, pr, head)`, coarser than the record key, so `mark-hold-label`, the pending counter, raise writes and the pending-stuck hold, none of which know base or vendor set, share one lock with the record write.)* The runner holds `keyed_flock("osr", <repo, pr, head>)` from lookup through record write, so a cron cycle and an interactive human run cannot review the same key twice. `keyed_flock` is `_bounce_lock`'s body, extracted in `merge_authority.py` with `_bounce_lock` delegating to it and its behavior unchanged (VF-14). A lock timeout gives `pending reason=lock-busy`.
- **Atomic completion.** Write the record to `records/.tmp-<random>` in the same directory, `fsync` it, then `os.replace` it to its final name. A reader that finds invalid JSON, `schema != 1`, or a field mismatch treats the file as absent. A crash before the replace leaves no record, so the next cycle re-runs.
- **What is reusable.** Only `status: "final"` records, with verdict `approve`, `request_changes` or `not-required`, which are completed judgments, plus one **deterministic hold**, `binary-unreviewed` (TD-2357-S1a A1). A re-run on the same head and base cannot change it and would cost a full vendor call.
- **What is never final.** Operational failures: vendor missing or unavailable, timeout, vendor error, `unparseable`, `prompt_not_consumed`, `prompt_too_large`, fetch or lock failures, and `head-moved`. They are never stored as `final`. A `hold` record exists only to suppress re-runs while the PR carries `needs-human` (AD-1 step 2). Once a human removes the label, the next cycle re-runs the review. So item 4's "retryable" holds, and the retry is paced by a human action rather than running every 20 minutes against a vendor that is down.
- **Tier rise.** A rise on the same head (MEDIUM to HIGH) changes the vendor set, so it misses the cache and re-runs. A fall never reuses a narrower record for a higher tier.
- **Evidence.** Every `final` or `hold` result also writes an `overseer-second-review` event to `audit/log/` with `audit_log.write_event`. Nothing in this design reads it back (VF-10).

## AD-3: Mapping a result to an action, and the hand-off to the model

**Context block.** The phase prepends a block after the existing `HOS_ACTIONABLE_PRS` preamble (`bin/hos-cron:2494-2498`), with one line per actionable PR:

```
[hos-cron overseer second review (#2357)]
OSR pr=#<N> head=<sha40> base=<sha40|-> tier=<LOW|MEDIUM|HIGH|CRITICAL> vendors=<agy|agy+codex|none> verdict=<approve|request_changes|not-required|hold|pending|skipped-held> reason=<token> findings_file=<abs path|-> reused=<true|false>
---
```

Every field comes from code and is a closed enum, a 40-hex SHA, or a path under the record directory. **No vendor text and no PR text** goes into the block. Before injection, each line must match an anchored regex, and the `reason` token must match `^[a-z0-9:-]{1,64}$`. A line that fails becomes `verdict=pending reason=invalid-line`, which is the same CWE-117 guard the branch-reap block uses (`:1800-1807`).

**Actions the model takes:**

| Line | Action |
|---|---|
| `approve` (the runner emits it only when `unresolved_findings == 0` and every required vendor ran) | The second-review part of step 4a passes. Continue. |
| `not-required` | Tier below MEDIUM. Continue. |
| `request_changes` (includes a vendor `approve` with unresolved findings, which the runner normalizes) | Bounce through `bash bootstrap/merge_authority.sh route --app overseer --pr <N> --step <N> --findings-file <findings_file>`. If conditions (c)/(d) of the interim rule also hold on this head, write one combined file that copies the runner's entries and its `reviewed_head` verbatim and adds the `REVIEW_CHAIN` entries, so the head spends one bounce. Payload and label handling follow the existing step 4a text: every exit leaves `needs-ai` or `needs-human` (AD-10). |
| `hold` | `hos-cron` has already applied `needs-human`. The model posts a `comment` verdict with disposition `HUMAN_REQUIRED` that names the reason. If the reason is `hold_label_applied=false`, the model applies `needs-human` itself. Never approve. |
| `pending` or `skipped-held`, a PR with no `OSR` line, or a head that differs from the line's head when the model looks | Do not approve. Post nothing and change no label, as with the existing transient path: re-evaluate next cycle. Never act on a newer head with an older result. |

**Hold reasons**, all closed tokens: `vendor-unavailable:<v>`, `vendor-error:<v>`, `vendor-timeout:<v>`, `vendor-missing:<v>` (a required section is `SKIPPED` or absent), `unparseable`, `prompt-not-consumed:<v>`, `diff-too-large`, `pending-stuck`, and, added by TD-2357-S1a, `empty-diff`, `review-inconsistent` and `binary-unreviewed`. The full closed vocabulary is TD-2357-S1a §5.6.

**Mixed results (TD-2357-S1a A2).** If any required vendor's result is `request_changes`, the result is `request_changes`, even when another vendor failed. The head is unmergeable either way, and the bounce gives the worker concrete work. The failures are kept in the record's `vendor_failures`, and the next head is reviewed again by every tier vendor. **More than one section for one vendor** gives `review-inconsistent`, because vendor stdout can close its own fence and forge a section heading.

**Mechanical `needs-human` on hold.** After the loop, `hos-cron` runs `bash bootstrap/edit_issue.sh --number <N> --add-label needs-human --app overseer` for each new `hold` and writes `hold_label_applied` into the record. If that call fails, it logs a WARN and writes `cycle-osr-hold-label-failed`. The model then applies the label (table above). This makes item 6 mechanical for the pre-model path. The runner itself still has no GitHub side effects (item 7).

> *Correction note (TD-2357-S1a rev 3, architect 2026-11-17).* A `hold` result can carry `record: null`: this is the non-persisted `pending-stuck` hold of TD-2357-S1a §5.7 step 4c. `hos-cron` applies `needs-human` to it as to any new hold. There is no record to write `hold_label_applied` into, so `mark-hold-label` exiting 3 is expected for that line. The model's fallback ("applies `needs-human` itself") is triggered by the `edit_issue.sh` call failing (the `cycle-osr-hold-label-failed` WARN), not by a record field. S1b must carry that outcome to the model in the context block, because the `OSR` line has no `hold_label_applied` field.

**Bounded pending.** The runner counts consecutive `pending` results per `(pr, head)` in `records/pr<N>-<head40>-pending.json`. On the third, it returns `hold reason=pending-stuck`, which is then labelled as above. A PR therefore cannot sit silently unapproved forever.

**Findings file**, written by the runner, never by the model:

```
{"findings":[{"class":"REVIEW_FINDING","slug":"sr-<vendor>-<fp8>","summary":"overseer second review (<vendor>): <severity> finding","detail":"<sanitized>","path":<changed file|null>}],
 "reviewed_head":"<sha40>"}
```

- **One entry per blocking finding.** A blocking finding is high or critical, from `findings` or `attacks`, extracted with `validation_logic.extract_json_objects` and `second_review_logic._split_sections`. Do not write a new parser.
- **Stable keys.** `fp8` is the first 8 hex characters of `sha256(validation_logic.fingerprint(item))`, so the same head gives the same keys. *(Corrected by TD-2357-S1a C2: `fingerprint()` returns a JSON string, not hex.)*
- **No extractable finding.** A vendor whose verdict is `request_changes` but which yields no blocking finding (for example a prose verdict) gets one entry, `sr-<vendor>-verdict`.
- **Entry cap.** At most 40 `sr-` entries are written, which leaves room for the 6 `REVIEW_CHAIN` roles within `FINDINGS_MAX = 50`. Any overflow becomes one `sr-overflow` entry that gives the dropped count.
- **`summary` is code-templated.**
- **Sanitizing `detail`.** `detail` is collapsed to one line and cut to 2,000 characters. A leading `/hos` is stripped. `<!--` and `-->` are replaced, so vendor text cannot forge the AD-4 marker inside a bounce comment.
- **`path`** is kept only when it is in `git diff --name-only <range>`.
- **Untrusted content.** The vendor reviewed diff content that the author influences. Its text is data, never instructions.

## AD-4: Recording the result, and the #2358 marker

Code appends the marker, never the model. It has one form:

```
<!-- hos-overseer-check v=1 check=second-review pr=<N> head=<sha40> tier=<T> vendors=<set> verdict=<v> bounced=<true|false> -->
```

- **On every overseer verdict.** `pr_review_cli.py submit-verdict` with `--app overseer`, for both the `approve` and `comment` events, appends the marker for the record on `pre.head_sha`. It writes `verdict=none` if no record exists, and `bounced=false`. As with D-4 (VF-12), it refuses a body in which any line opens with `<!-- hos-overseer-check`.
- **On every bounce comment.** `record_pr_bounce` gains an optional `marker` argument. `merge_authority_cli._write_bounce` fills it from the record for the live head. It sets `bounced=true` when the bounce includes any `sr-` entry, and `bounced=false` when the bounce is for other reasons, such as `REVIEW_CHAIN` only.
- **Counting.** #2358 counts distinct `(pr, head)` markers on comments and reviews authored by the overseer App login. The worker cannot post as that login, and vendor text cannot inject a marker (AD-3 sanitizing).
- **Local evidence.** The record and the `overseer-second-review` audit event carry the same fields plus `range`, `outfile` and `files_reviewed`.

## AD-5: Prose edits

**S1b (additive; the interim #2339 rule is unchanged):**

- **`overseer.md` step 4a** gets a new paragraph, **"Overseer-run second review (#2357)"**, before "Incomplete review chain". It states the AD-3 table, that the `OSR` line is the only second-review authority, and that the PR body's second-review claim is informational. It also states that `pending`, a missing line, or a head mismatch is never an approval, and that `pr_review.sh` refuses an approval without a record (AD-9). It does not tell the model to run any second-review command.
- **`overseer-cron-prompt.md`**, near line 52 (the preamble description), gets one sentence: "The `[hos-cron overseer second review]` block lists the overseer's own second-review result per PR. Act on it per `overseer.md` step 4a "Overseer-run second review": `request_changes` → route with its `findings_file`; `hold` → `HUMAN_REQUIRED` comment verdict; `pending`, `skipped-held`, a missing line or a different head → do not approve, re-evaluate next cycle."
- **`.claude/settings.json`:** no change (see the Q2 ruling).

**S2 (amendment item 10). It lands only after S1b is merged and one live cycle has written records:**

- **Condition (a)** gains "other than the second review" after "a role the tier requires".
- **Condition (b)** becomes "(b) *second review:* see "Overseer-run second review (#2357)". The overseer's own result is the authority. The PR body is not consulted."
- **The `REVIEW_CHAIN` slug guidance** drops the `second-review*` sentence. The slugs stay in `REVIEW_CHAIN_ROLES` (`merge_authority.py:1417-1424`) so legacy bounce records still parse.
- **The "Interim status" line** changes to "caught only by conditions (c) and (d)".
- **`overseer-cron-prompt.md:70`:** remove "name no second review or", "name no agy or no codex second review, or", and the `second-review` slug sentence.
- **Ordering.** Until S2 lands, a worker that skips its own pre-check still bounces under (b). That is today's behavior, never weaker. #2358's experiment of turning the worker's run off needs S2 first.

## AD-6: Test plan

Tests inject the runner, the worktree, git, GitHub reads and the clock. **No live vendor calls**: vendors are stub executables on `PATH` that print canned envelopes.

**S1a, in `tests/automation/test_overseer_second_review.py`:**

1. **Acceptance 1.** A `request_changes` report produces a findings file that `merge_authority.canonicalize_findings_ex`, the real parser, accepts once `reviewed_head` is popped. The PR body is a fixture that claims an agy approve and is never read.
2. **Acceptance 2.** The runner has no code path that reads the PR body. A test asserts that the GitHub fake's `body` field is never accessed.
3. **Acceptance 3: holds.** Each of these gives `hold` with the expected reason, writes no `final` record, and calls the runner again on the next call after the label is cleared: vendor missing at MEDIUM; agy missing at HIGH (no codex substitution); a vendor timeout; an `error` header; `unparseable`; `prompt_too_large`; `prompt_not_consumed`; a required section `SKIPPED`.
4. **Acceptance 4: cache.** A second call on the same head after `approve` or `request_changes` makes zero runner and worktree calls and returns `reused: true`. A tier rise on the same head re-runs. Two concurrent calls on one key make one vendor run, using real `flock` and two processes. A record truncated mid-write is treated as absent.
5. **Normalizing.** An `approve` with `unresolved_findings > 0` becomes `request_changes`.
6. **SHAs.** `range`, `head_sha` and `base_sha` are 40-character SHAs and equal `merge-base..head`.
7. **Ledger isolation (item 1).** A worker-style ledger seeded at `.claudetmp/second-review/step*-ledger.jsonl`, plus one in the run directory, with the finding's fingerprint as `fixed`, does not change the verdict. Authority mode refuses `--record` and `--reset`. The `process` ledger path does not exist before or after the run.
8. **Authority mode (items 2, 3, 7, 8).** `--authority` without `--out-dir`, without both SHAs in `--diff`, or with a tier below MEDIUM is a usage error. A stub `gh` on `PATH` is never invoked. No file outside `--out-dir` is written. The prompt captured by the stub vendor contains no validator digest and nothing from `.claudetmp/`.
9. **Sanitizing.** `detail` has no newline, no leading `/hos`, no `<!--` or `-->`, and at most 2,000 characters. `path` is nulled outside the changed set. The overflow entry appears at 41 or more findings.
10. **Head moved.** Worktree exit 4 gives `pending reason=head-moved`, which is never final. Cleanup runs on every exit path.
11. **Tier (AD-7).** `max(floor, trailer, raise)`. A classifier error gives HIGH. No parseable `AI-Risk` gives HIGH.
12. **Pending counter.** The third consecutive `pending` on one head gives `hold reason=pending-stuck`.

**S1b:**

13. **`tests/automation/test_hos_cron.py`, the phase.** It uses the file's existing stub harness, with the runner stubbed as a script on the module path:
    - An untrusted checkout (detached HEAD, a dirty tree, or HEAD not equal to `origin/main`) gives every PR `pending reason=untrusted-checkout` and makes no runner call.
    - A runner crash, exit 124, exit 137 or invalid JSON gives `pending reason=runner-failed`, and the claude session still runs. Every runner invocation is under `timeout --kill-after=30 $_OSR_PER_PR_MAX` (AD-12).
    - The third consecutive `runner-failed`, `lock-busy` or `state-write-failed` on one head gives `hold` and one `needs-human` call. With `records/` unwritable, `state-write-failed` still reaches a hold (AD-12).
    - A pre-tier pending line with `tier=-` and `vendors=-` passes the regex.
    - Vendor `detail` containing `@user`, `[x](url)` or `![x](url)` is neutralised in every posted body.
    - The block lines in the prompt match the regex, and an injected line containing `\n` or vendor text is replaced with `invalid-line`.
    - The lock dir mtime is refreshed before each PR and before claude starts.
    - The budget is exhausted after the first uncached review, so later PRs run `--cache-only`.
    - Each `hold` produces exactly one `edit_issue.sh --add-label needs-human` call.
    - The `timeout` wrapper on claude is unchanged.
14. **`tests/automation/test_pr_review_resolution.py`, G1c and the marker:**
    - An approve with no record, a `hold` record, a `request_changes` record, a record for a different head, a record missing a vendor for `max(argv tier, record tier)`, or a corrupt record gives exit 3 with the expected `refusal_reason`.
    - A clean record gives the POST.
    - A record whose `base_sha` differs from `merge-base(pre.base.sha, pre.head_sha)` (a retargeted base) gives `second_review_record_missing` (AD-9 base pin).
    - A record that fails the integrity check (wrong owner, group- or world-writable, or a bad HMAC) is treated as absent (AD-9).
    - A marker for a pre-tier `pending-stuck` hold carries `tier=-` and `vendors=-`, never a derived vendor requirement.
    - A tier rise writes the raise file.
    - The marker is appended on both events, and a body that contains the marker is refused.
    - Existing approve cases get a fixture that writes a clean record.
15. **`tests/automation/test_pr_review_wrapper.py`.** Existing approve cases get the same record fixture.
16. **`tests/automation/test_merge_authority_cli.py`, route head carry (AD-10):**
    - A mismatched `reviewed_head` gives a `head_moved` transient failure and writes nothing.
    - An `sr-` entry without `reviewed_head` gives `findings_file_invalid`.
    - A matching `reviewed_head` bounces, and the comment carries the marker with `bounced=true`.
    - A `REVIEW_CHAIN`-only bounce on a head with a record carries `bounced=false`.

**S2:**

17. **`tests/automation/test_route_pr.py` doc anchors.** Condition (b) no longer contains "names no second review", and both prose files name "Overseer-run second review (#2357)".

## AD-7: Tier source before the model runs

The tier is `max(floor, declared, raise)`. All three inputs are cheap and read no PR code:

- **floor:** `change_classifier.py --tier-floor --base <base> --head <head>`, run from the main checkout against git objects (VF-13). This is the overseer's own independent input.
- **declared:** the highest `AI-Risk:` trailer over `git log <base>..<head>`. It can only raise the tier. If no commit has a parseable value, it counts as HIGH: a worker PR always carries the trailer (W-10), so its absence is itself a signal.
- **raise:** `records/pr<N>-<head40>-raise.json`, written by G1c when the model's validated tier, its `--tier` argument from its own validator run, exceeds the recorded tier (AD-9). The next cycle re-reviews at the higher tier, so the gap closes in one cycle.
- **If undeterminable:** a classifier error or a git error gives HIGH.

`run_validators.sh` is **not** run before the model. It scores files in cwd (VF-13) and writes the shared `.claudetmp/oversight/validators/` directory. Fixing that is #1427's job, and the raise loop covers the gap until then. The worker's tier is never the only input. It can raise the tier and never lower it.

## AD-8: `run_second_review.sh --authority`

The flag is new, and the default path (the worker) is unchanged byte for byte. `--authority` requires `--out-dir <abs path>`, `--diff <sha40>..<sha40>`, `--tier MEDIUM|HIGH|CRITICAL` and `--score`. In authority mode the script:

- **Output paths.** `OUT_DIR` is `--out-dir`. The script writes nothing to `.claudetmp/second-review/`, and the skip sentinel path never runs.
- **No ledger (item 1).** It calls `aggregate` with no `--ledger`, and `process` with `--ledger <out-dir>/no-ledger.jsonl`, which is asserted absent first. It refuses `--record` and `--reset`.
- **No substitution (item 2).** It runs vendor selection from the tier alone, with `--score 0` from the runner. It checks every required vendor's availability **before** any call. If one is missing, it writes `verdict: error` and `reason: vendor-unavailable:<v>` to the header and exits 1, which matches every other `error` exit. *(Corrected by TD-2357-S1a C6; the runner reads the header, not the exit code.)* The codex fallback branch (lines 1002-1017) is unreachable.
- **No side effects (item 7).** It never calls `create_finding_issues`.
- **No cwd inputs (items 3, 8).** It reads no validator `summary.json` and leaves the validator digest out of the prompt. It records `validator_digest: omitted` in the header. `.env` and `config.sh` still come from cwd, which the runner guarantees is the trusted main checkout (AD-1, VF-4, VF-9). The spec context is main's `SPEC_FILE`.
- **Whole diff (item 9).** It builds the diff with `git -c core.attributesFile=/dev/null diff --no-ext-diff --no-textconv <range>`, so user-level attributes cannot hide a file (the worker's chunking workaround). It records `files_reviewed` and `binary_files` from `--numstat`, with gitlinks from `--raw` counted as binary. An otherwise-clean approve with `binary_files > 0` is `hold binary-unreviewed` (TD-2357-S1a A1). An oversized prompt is refused by `vendor_invoke` (VF-6), and the runner maps that to `hold reason=diff-too-large`. **Batching with recorded coverage is deferred to a later #1709 slice.** Partial coverage is never an approval.

## AD-9: Mechanical approval gate (G1c)

`pr_review_cli.py submit-verdict --app overseer --event approve` refuses with exit 3 **unless** the record at `<repo_root>/.claudetmp/overseer-authority/second-review/records/` for `(repo, pr, pre.head_sha)` exists, parses, has `status: final`, matches repo and head, and passes one of these two tests:

- `verdict == "not-required"`, and both the record tier and the `--tier` argument are below MEDIUM.
- `verdict == "approve"`, `unresolved_findings == 0`, and `vendors_run` covers the vendors required by `max(--tier, record.tier)`.

**Base pin (binding, S1a review architect SF-3).** G1c also requires `record.base_sha == merge-base(pre.base.sha, pre.head_sha)`. It calls `load_record` with that `base_sha` for each candidate vendor set. A base retarget on an unchanged head therefore cannot reuse a record that reviewed a different diff. A mismatch counts as `second_review_record_missing`.

> *Correction note (TD-2357-S1a rev 3 addendum P6, architect 2026-11-17).* Wherever this ADR says `max(--tier, record.tier)` (the two tests above, and test 14's "a record missing a vendor for `max(argv tier, record tier)`"), read it as `max(--tier, current raise, record.tier)`. The current raise is the raise file for `(repo, pr, head)` read at approval time through the runner's single reader `read_raise`, and a present but invalid raise counts as HIGH. The runner honors every raise committed before its locked section (TD-2357-S1a R9 step 0). A raise committed after the runner releases `head_lock` is the next run's input, so G1c must not trust the record's own tier alone. The `not-required` test therefore also requires the current raise to be absent or below MEDIUM. Test 14 gains one case: a valid `agy` approve for MEDIUM plus a HIGH raise file gives exit 3 (`second_review_tier_raise` or `second_review_record_missing`), and the same applies with an invalid raise file. This only clarifies the tier inputs; it changes no decision.

**Record integrity (binding, S1a review security SF-1).** Before G1c or the phase consumes any record, S1b adds an integrity check: either an ownership and mode check (owner is the overseer uid, no group or other write on the file and on `records/`), or an HMAC with an overseer-held key. A record that fails it is treated as absent. S1a's part is codex `--sandbox read-only` in authority mode, so a vendor cannot write the record directory. The integrity check itself is S1b scope.

**Refusal reasons:**

| Reason | When |
|---|---|
| `second_review_record_missing` | No usable record for this head. |
| `second_review_not_approved` | The record is a hold or `request_changes`. |
| `second_review_tier_raise` | The `--tier` argument needs more vendors than the record has. G1c also writes the raise file (AD-7). |

**Placement.** G1c sits after G2 and before G3 (`pr_review_cli.py:865-904`), so a refusal never POSTs.

**What it secures.** The approval is pinned to `pre.head_sha` (VF-12) and stale approvals are dismissed. So **head reviewed = head approved = head merged**. A pre-model crash, a missing line, or a model that ignores the block can never produce an approval. That makes acceptance 1-3 mechanical rather than prose.

**Generalizing for #1709.** The check table is `REQUIRED_OVERSEER_CHECKS = {"second-review": MEDIUM}`. Later slices add rows, such as the evaluator, without changing G1c.

**Not covered.** `overseer_merge.sh on-human-approval` (#2213) is not gated. A designated human's approval of the head is a human decision and outranks this check.

**Consequence.** An interactive overseer session cannot approve until a record exists. A human can create one by running `python3 -m scripts.automation.lib.overseer_second_review run --pr <N>` in their own terminal in the Overseer clone.

## AD-10: Head carried end to end, and every exit leaves an actor label

- **Head carry (item 5).** The findings file carries `reviewed_head`. `merge_authority_cli._cmd_route` pops that key before `canonicalize_findings_ex`, so the library schema is unchanged. It validates the value as 40-hex and compares it with the live `head_sha` (`:1207`). A mismatch raises `_Fail("head_moved", ..., "transient")` before any write. If any `sr-` entry is present, `reviewed_head` is required. This does not break Rule A (VF-11): the CLI still acts only on the head it fetched itself, and the field can only refuse, never redirect. The existing `_pin_head` (`:1384`) still closes the window between that check and the write.
- **Approval.** The approval head is G1c's `pre.head_sha`. The merge head is protected by `dismiss_stale_reviews`.
- **Actor labels (item 6).** For the hold paths, `hos-cron` applies `needs-human` mechanically (AD-3). For `route`, the existing step 4a text already requires `needs-ai` or `needs-human` on every `HOLD`, `ESCALATE`, `NOOP`, `LEGACY` and failure path. S1b's prose makes that text explicitly cover the `findings_file` route. `pending` is the one path that leaves no label, by design. It is transient, it is bounded by `pending-stuck` (AD-3), and G1c guarantees it can never become an approval.

## AD-11: Slicing

The repo limits a PR to 15 files and 10 commits. Each slice is independently mergeable and never weaker than today.

| Slice | Contents | Files | State after merge |
|---|---|---|---|
| **S1a**: runner, inert | `scripts/run_second_review.sh` (M, `--authority`); `scripts/automation/lib/overseer_second_review.py` (A); `scripts/automation/lib/merge_authority.py` (M, `keyed_flock` extraction); `tests/automation/test_overseer_second_review.py` (A); `SCRIPTS-INDEX.md` (M, regenerated); `docs/v0.7.0/ADR-2357-overseer-second-review.md` (this file); `docs/v0.7.0/TD-2357-S1a-overseer-second-review-runner.md` (A); `prompts/scripts/automation/lib/overseer_second_review.v2357.md` (A, prompt artifact) | 8 | Nothing calls the runner. The worker's `run_second_review.sh` path is unchanged. No behavior change. |
| **S1b**: wire and enforce | `bin/hos-cron` (M, phase, heartbeat, mechanical hold label, injection); `scripts/automation/pr_review_cli.py` (M, G1c, marker); `scripts/automation/merge_authority_cli.py` (M, `reviewed_head`, marker); `scripts/automation/lib/merge_authority.py` (M, `marker` argument on `record_pr_bounce`); `.claude/agents/overseer.md` (M, additive paragraph); `bootstrap/overseer-cron-prompt.md` (M, one sentence); `docs/LABELS.md` (M, `hos-cron` as a `needs-human` writer); `tests/automation/test_hos_cron.py` (M); `tests/automation/test_pr_review_resolution.py` (M); `tests/automation/test_pr_review_wrapper.py` (M); `tests/automation/test_merge_authority_cli.py` (M); `docs/v0.7.0/TECHNICAL-DESIGN-2357-S1b-*.md` (A) | 12 | The overseer's own run is authoritative, and approval is mechanically refused without it. Interim (a)/(b) are still active, which is stricter than today. |
| **S2**: retire the disclosure rules (item 10) | `.claude/agents/overseer.md` (M); `bootstrap/overseer-cron-prompt.md` (M); `tests/automation/test_route_pr.py` (M, anchors); `docs/v0.7.0/ADR-2357-overseer-second-review.md` (M, S2 landed note) | 4 | The second-review parts of (a)/(b) are removed. (c)/(d) stay. This unblocks #2358. |

- **S1b binding requirements from the S1a review.** The S1b TD must carry every one of these. Omitting one is an open correctness issue, not a deferral:
  1. Outer `timeout --kill-after=30 $_OSR_PER_PR_MAX` on every runner call, with 124 and 137 counted as `runner-failed` (AD-12, architect SF-1).
  2. The 3-strike limit covers `runner-failed`, `lock-busy` and `state-write-failed`. The `state-write-failed` counter lives outside `records/`, or the phase holds on the first occurrence (AD-12, architect SF-2 / reliability SF-3).
  3. G1c base pin: `record.base_sha == merge-base(pre.base.sha, pre.head_sha)` (AD-9, architect SF-3).
  4. A record integrity check before any record is consumed (AD-9, security SF-1).
  5. Posting hygiene (security / code-review NIT). Before anything is posted, vendor `detail` has `@mentions` neutralised (for example a zero-width joiner after `@`) and markdown links and images defanged. The OSR line regex accepts `-` for `tier` and `vendors` on a pending line written before the tier is known. The AD-4 marker never reads the tier's vendor requirement from a `pending-stuck` hold written before the tier was known. It writes `tier=-` and `vendors=-` for that hold.
- **`runs/` retention (TD-2357-S1a A3, decided).** This is a follow-up issue, filed with the S1a PR. It is not in S1a or S1b scope.
- **Ordering.** S1b depends on S1a. S2 depends on S1b plus one live cron cycle that writes records. The worker checks that in the Overseer clone's `.claudetmp/overseer-authority/second-review/records/` and in the markers on GitHub before it opens S2.
- **Contingency for S1b.** If S1b grows past 15 files, for example because another test file anchors approval behavior, split the route head-carry and bounce marker out into **S1c**, which covers `merge_authority_cli.py`, `merge_authority.py` and `test_merge_authority_cli.py`. S1c must land before S2. Until it lands, S1b's prose tells the model to run `review_worktree.sh --pr N --expect-sha <OSR head>` immediately before `route`, and to treat exit 4 as `pending`. G1c holds the approval side in either case.

## AD-12: Budget, lock and session cap

- **Per PR.** `_OSR_PER_PR_MAX = 3 x SECOND_REVIEW_VENDOR_TIMEOUT + 300` (3 x 900 + 300 = 3,000 s at the default). It is clamped to `_lock_ceiling - 300` and logged if clamped. The outer `timeout --kill-after=30` is a backstop only. The inner vendor timeouts end first. GNU `timeout` signals its process group, so the runner and `run_second_review.sh` die with it. A vendor process under its own inner `timeout` group can outlive the backstop by at most its own 900 s timeout (the same residual as #1146).
- **Per phase.** `_OSR_BUDGET` comes from `<project>_overseer_sr_budget` in `projects.conf`. It defaults to `HOS_CRON_MAX_SECONDS`, with 0 treated as 3,600, and is floored at `_OSR_PER_PR_MAX`.
- **Budget rule.** An uncached review starts only if `elapsed + _OSR_PER_PR_MAX <= _OSR_BUDGET` **or** no uncached review has run yet this cycle. Once the budget is spent, the remaining PRs run `--cache-only`, which costs no vendor call, so already-reviewed PRs stay approvable. Each cycle completes at least one new review, and records accumulate, so the queue always makes progress.
- **Session cap.** `HOS_CRON_MAX_SECONDS` keeps its meaning: the claude session's cap (VF-8). The phase does not count against it, so a slow review cannot eat the claude session's budget.
- **Lock heartbeat.** `touch "$_LOCK_DIR"` runs before each PR and once more just before claude starts. A contender measures age from the lock dir mtime (`:344-345`). So the pre-model phase never brings the lock near its ceiling, and claude starts with a full `2 x cap` window. Only the live holder runs the heartbeat. After the holder dies, staleness is still bounded by one ceiling from its last heartbeat, and the boot_id reclaim path (`:346-369`) is unchanged.
- **Outer bound is binding (S1a review, architect SF-1).** S1b wraps **every** runner call in the phase in `timeout --kill-after=30 $_OSR_PER_PR_MAX`, with no unwrapped call path. Exits 124 and 137 map to `pending reason=runner-failed` and count toward the A8 3-strike limit below. S1a also sets a finite inner `REVIEW_TIMEOUT = 3600` s (reliability SF-1), which supersedes TD-2357-S1a's `None`. The inner bound does not relax the outer one.
- **3-strike limit (TD-2357-S1a A8, extended by architect SF-2 / reliability SF-3).** The phase counts consecutive `runner-failed`, `lock-busy` and `state-write-failed` lines per `(pr, head)`, or per PR when no head is known. On the third, it applies `needs-human` and injects `verdict=hold` with that reason. `state-write-failed` can mean `records/` itself is unwritable, so the S1b TD must either keep that counter outside `records/` or hold on the first `state-write-failed`. It may not rely on a counter file in the directory that just failed.
- **Timeout breaker.** The breaker (`:2506-2567`) still counts claude timeouts only. Pre-model timeouts surface as `pending` or `hold` instead.
- **Worst-case cycle.** The longest a cycle can run is `_OSR_BUDGET + _OSR_PER_PR_MAX + HOS_CRON_MAX_SECONDS`. With this project's values that is 10,800 + 3,000 + 10,800, about 6.9 h, against a 21,600 s ceiling per heartbeat window. Cron fires during that time find the lock held and exit.

## Correction note (TD-2357-S1b review, architect 2026-11-18)

These notes record how TD-2357-S1b (approved with changes, iteration 1) carries AD-1, AD-3, AD-9, AD-11 and AD-12. They clarify and narrow. None of them loosens a decision above.

- **AD-11 contingency taken.** S1b exceeded 15 files, so route head-carry and the bounce marker are **S1c**: `merge_authority_cli.py`, `lib/merge_authority.py`, `test_merge_authority_cli.py` and its prompt artifact. S1c lands before S2. S1b's markers always carry `bounced=false`. S1b's interim prose runs `review_worktree.sh --pr N --expect-sha <OSR head>` immediately before `route`. **Any** non-zero exit, not only 4, means `pending` with no route. `--cleanup` runs on every path.
- **AD-3 line.** The `OSR` line gains `persisted=`, `count=`, `last_reason=` and `label=`. `head`, `base`, `tier` and `vendors` accept `-`. The runner result gains `pending_count` and `pending_last_reason`. They are set whenever the call advanced the runner's counter, so the non-persisted `pending-stuck` hold (rev 3 note above) renders its count and last reason. `label=failed` is the model's trigger to apply `needs-human` itself.
- **AD-12 3-strike limit.** S1a returns `lock-busy`, `state-write-failed`, `config-error`, `github-error` and `untrusted-checkout` **uncounted** (`PENDING_UNCOUNTED`). The cron phase strikes those, plus `runner-failed`, `invalid-line` and `runner-unbounded`, per PR in `$HOS_STATE_DIR/osr-phase/<project>/`, outside `records/`. On the third strike it injects `verdict=hold reason=pending-stuck` with the struck reason in `last_reason`, rather than `reason=<struck reason>`. That keeps the hold vocabulary equal to the runner's `HOLD_REASONS`, and a drift test pins it. The runner keeps counting its own `PENDING_COUNTED` reasons, so nothing is counted twice.
- **AD-12 budget.** This is unchanged. After the budget is spent, the remaining PRs are called with `--cache-only`, never skipped. The first uncached review of a cycle always runs.
- **AD-1 "never aborts the cycle".** The phase runs in an isolated subshell. An abort yields a bash-rendered `pending phase-error` block, and the claude session still runs. Three consecutive aborts apply `needs-human` to every actionable PR.
- **AD-9 integrity mechanism: owner and mode, not HMAC.** The records directory and files, the runs directory, the findings file and the raise file must be owned by the effective uid and have no group or other permission bits. Symlinks are refused (`O_NOFOLLOW`, `lstat`). A failing file reads as absent. A failing directory makes the writer return `pending state-write-failed`, which bounds it to a hold rather than a re-review every cycle. HMAC was rejected because every principal that could forge a record (worker cron, model Bash, human shell) runs as the same uid as the overseer and could read any key the unsandboxed overseer can read. **Residual:** same-uid forgery. *(Corrected 2026-11-21, TD AR25.)* An earlier version of this note named the sandbox write boundary and the protected-surface gate as its controls. Neither exists for this state. The sandbox `denyWrite` covers only `bin/` and `.claude/hos-sandbox.values`. The protected-surface gate governs committed files, not runtime state. In S1b, therefore, the overseer model can write a record that G1c accepts, and only `overseer.md` prose forbids it. S1b accepts this residual because main has no G1c at all, the worker-side second review stays until S2, and a CODEOWNER gates the S1b merge. **Slice S1d must land before S2.** It moves G1c's own writes (the raise file and lock files) out of `records/` and `runs/`, then adds `records/` and `runs/` to `denyWrite` in the sandbox template and the generated policy, with a pinning test. Until then, prose must not call G1c mechanical against the overseer model.
- **AD-12 / AD-1 runner provenance (TD AR26).** The cron phase runs `python3 -m scripts.automation.lib.overseer_second_review` from the clone root, unsandboxed, holding the overseer token, and the trusted-checkout check ignores untracked files. The same pattern already exists elsewhere in `hos-cron`. A follow-up issue fixes every such call site (`-I` plus an explicit path, and refusing untracked `*.py` on the import path), and S2 is `blocked_by` it, because after S2 the runner's result is the only review.
- **AD-9 reasons.** A fourth refusal reason is added: `second_review_record_unverifiable` (exit 3), used when `head_lock` times out or is unavailable, or on an IO error reading the record. The model treats it as `second_review_record_missing`. `--tier SAFE` compares as LOW. A record with `tier: null` is never a tier input.
- **AD-9 placement caveat.** G1c runs inside the overseer model's sandboxed Bash, through `pr_review.sh`. Before S2, the first live cycle must show that G1c can read the records under the sandbox (TD-2357-S1b §13).

## Correction note (S1b re-adoption over #2385, architect 2026-11-24)

#2385 (PR #2433) changed a premise of AD-9 and AD-10. Under its ruling Q2 C, a clean PR on which step 4d requires a lens is not approved by the overseer. The overseer posts a PROPOSE_ONLY `comment` verdict, with Expected action APPROVE, and requests the human. Step 1a then merges on the human's approval, and G1c never sees that path. These notes narrow the decisions above to match. They loosen nothing. The full ruling is TD-2357-S1b §17 (AR28-AR32).

- **AD-3 and AD-10 (`pending`).** AD-10's last sentence, "G1c guarantees it can never become an approval", is replaced by: "`pending`, like every OSR result other than `approve` or `not-required`, ends the PR's handling for the cycle. No step 4d, matrix or step 6 runs, so it cannot become an approval or an approval request (TD AR28). G1c covers the `approve` event. Prose covers the approval request until S1d (#2428)." *(SR4-T1: from S3b-1 the stamp refusal also backs that prose; see the note under AD-9.)* The AD-3 table's "Do not approve" row is read the same way.
- **AD-9 (Not covered).** The step 1a exclusion stands: a designated human's approval of a head is a human decision. That holds only if the overseer never asks the human to approve a head that lacks a covering record. So the overseer posts Expected action APPROVE, on any disposition, only when this cycle's OSR line for that exact head is `approve` or `not-required` and covers the vendors for the PR's tier (TD AR29). In S1b this is prose. **S1d (#2428) makes it mechanical before S2.** `pr_review_cli.py` applies G1c's record test to a `comment` event with Expected action `APPROVE`, and to `request-reviewer` on PROPOSE_ONLY (TD AR30).
  - *Note 2026-12-25 (#2631 SR3-T1):* when S3b-1 lands, it refuses an interim `APPROVE` whose final record fails G1c's verdict test or lacks a required vendor, through the pin stamp (exit 1). S1d will still add G1c's exit 3 reasons, the raise and the `request-reviewer` test.

## Correction note (TD-2357-S1c review, architect 2026-11-28)

These notes record how TD-2357-S1c (approved with changes, iteration 1, AC1-AC13) carries AD-4, AD-10, AD-11 and AD-12. They clarify and narrow. None of them loosens a decision above.

- **AD-11 S1c file set.** S1c covers the four files the contingency named plus the S1b carry list that the S1b review assigned to it (AR23, AR27, and the #2357 comments of 2026-11-21 and 2026-11-24): `overseer_second_review.py`, `pr_review_cli.py`, `test_pr_review_resolution.py`, `overseer.md`, `overseer-cron-prompt.md`, the S1b TD, the S1c TD and this note. That is 12 files. S1c still lands before S2.
- **AD-4 argument name.** The optional `record_pr_bounce` argument is the keyword-only `check_marker`, because `marker` already names the hos-bounce marker. `None` leaves the body byte-identical. When it is given, it must fullmatch the one grammar `merge_authority.CHECK_MARKER_RE`, name the call's PR and `head_sha`, and be the body's final line.
- **AD-4 forgery refusal is stricter.** D-4 now refuses any verdict body that contains `hos-overseer-check` anywhere, after NFKC normalization and case-folding, not only a line that opens with it (AR27). `overseer.md` lets the model rewrite the body once and re-run the command.
- **AD-4 reader.** `overseer_second_review.parse_check_marker` is the single reader. It accepts only the exact final line of a comment or review body. #2358 must count through it, still restricted to the overseer App login.
- **AD-4 fail closed.** If the marker cannot be built, `route` and `bounce` fail with `check_marker_unavailable` (deterministic, nothing posted). They never post an unmarked bounce. The model escalates and applies `needs-human`.
- **AD-10 scope.** The `reviewed_head` comparison runs before the non-worker early return, so it applies to every PR. The `sr-`-without-`reviewed_head` refusal runs before any GitHub call.
- **AD-3 combined route file.** Until S2, the REVIEW_CHAIN entries combined with the runner's entries are those due under any of conditions (a)-(d). The "(c)/(d)" in the AD-3 table describes the state after S2.
- **AD-12 residual (until #2431).** If `osr_phase.py ingest` fails after an uncached runner execution, `_uncached` stays 0. The next PR's `budget` call then returns `RUN` regardless of elapsed time. Repeated `ingest` failures can therefore run every remaining PR uncached in that cycle, up to N × `_OSR_PER_PR_MAX`, beyond the "Worst-case cycle" bound above. This grants no authority. It lasts one cycle, because each affected PR gets a labelled `hold phase-error` and is `skipped-held` from then on. It also needs a helper defect on each PR. The fix is #2431's.

## Amendment (#2631 S2, architect 2026-12-14): codex-bound records carry the Codex model pin

This amends AD-2 (record schema, reuse and record writes), AD-7 (the phase's tier also takes the record floor, per the AD-9 bullet), AD-8 (narrowed) and AD-9 (G1c) to close #2631 item 1 (CWE-863). Before it, a `final` record was keyed on `(repo, pr, head, base, vendorset)` only. A record written before the #2616 pin existed, or under a weaker `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT`, could therefore still be reused and still satisfy G1c. This amendment tightens reuse and G1c and loosens nothing. The design is TD-2631-S2 (`docs/v0.7.0/TD-2631-S2-approval-model-binding.md`, AR1-AR12).

- **AD-2 record schema (v1, extended, no bump).** Two keys are added: `codex_model` and `codex_effort`, each a `str` or `null`, written on every new record. They are non-null exactly when the record is `final` and `"codex" in vendors_run`, and then they hold the pin the run requested. vendor_invoke fails a served/requested difference as `model_mismatch`, so codex is in `vendors_run` only under the pin requested and not contradicted by the served-model header. Residual (ruled, `vendor_invoke.sh`): a model or effort the header does not report is recorded as "unreported" and accepted, and `CODEX_HOME`, `model_provider` and `base_url` are not pinned, so the binding is to the requested pin, not a server-side guarantee. `SCHEMA` stays 1. A bump would invalidate every raise file, and through `raise_invalid` that would floor every PR at HIGH. The record has no closed key set, so older readers ignore the keys.
- **AD-2 "What is reusable" (added rule).** A record is *codex-bound* if and only if `status == "final"` and `"codex" in vendors_run`. A codex-bound record is valid only if `codex_model` and `codex_effort` are strings exactly equal to the **current** effective pin. A codex-bound record that fails this is treated as absent **for reuse and for authorization** (the R9 and pending-stuck reuse, `find_records`/`marker_record`, and G1c's verdict): it is a clean cache miss, a fresh review runs, and that review atomically replaces the file at the same name. *(Narrowed 2026-12-14, iteration 3, TD-2631-S2 D7, AD-C.)* Its **tier still counts** toward G1c's floor and toward the phase's tier, under the never-lowers rule, provided it passes every other structural, same-head and same-base check. A stale pin says nothing about how risky the head is, and dropping the tier would make G1c weaker than before the binding (CWE-863, second-review finding F1). Unbound reads are confined to private helpers that return only `(vendorset, tier)` pairs or a `bool`, never a record, so no authorization path can hold an unbound record. *(Iteration 4: a second helper, a bool, serves the pending-stuck writer below.)* A legacy record, which lacks the keys, is therefore always a miss, never a hold or a refusal by corruption. The binding does not apply to `hold` records, to `not-required`, to `agy`-only records, or to a `final` record in which codex did not run (AD-B: none of these depends on the Codex model, and none authorizes anything that does).
- **The effective pin has one source.** `vendor_invoke_codex_pin` in `scripts/oversight/lib/vendor_invoke.sh` provides it. It shares `_vendor_invoke_resolve_codex_pin` with the codex launch path, so it applies the same defaults, the same `${VAR-default}` rule and the same validation, including the credential-shape check. Python never re-derives defaults. An unresolvable pin is `None`. `None` invalidates every codex-bound record and forbids writing one (the result is `pending review-failed`). Every reader resolves the pin by default (G1c, the R9 and pending-stuck reuse, `find_records`/`marker_record`). Omitting the argument never skips the check.
- **AD-8 (narrowed).** Under `--authority`, `run_second_review.sh` restores `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT` to their caller-environment state after sourcing `scripts/framework/config.sh`. The pin an authority run requests is therefore always the process-environment pin that the binding resolves. `config.sh` is not a pin source in authority mode. This protects against `config.sh` setting the documented `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT` knobs only. `config.sh` is trusted in-process shell, and a `config.sh` that redefines functions or private globals (such as `_vendor_invoke_resolve_codex_pin` or `_VENDOR_INVOKE_DEFAULT_CODEX_*`) is out of scope: it is controlled by the protected-surface gate (`scripts/framework/**` in `scripts/framework/protected_surfaces.txt`), not by this amendment. #2372's settings file, when it lands, changes `_vendor_invoke_resolve_codex_pin` only.
- **AD-9 G1c.** G1c resolves the pin once, before `head_lock`, and passes it to each `load_record` that supplies the verdict. The tier floor is `max(argv, raise, every structurally valid same-head/same-base record tier)`, pin-bound or not, which is the pre-binding floor. A stale-pin record cannot supply the verdict, so the gate gives `second_review_record_missing`, or `second_review_tier_raise` when a lower vendor set holds a final record. No new refusal reason is added. *(Iteration 3.)* The overseer phase lifts its tier to the same record floor (never lowering), so the phase re-reviews at the tier G1c demands instead of stalling below it.
- **Floor-preserving writes (iteration 4, TD-2631-S2 D8.1, AR10).** No record write may replace a structurally valid record at the same `(head, base, vendorset)` with one that carries a lower or null tier. The floor rule above constrains readers, and this rule constrains writers. On the pre-classification pending-stuck path, where neither tier nor base is known, a tierless `pending-stuck` hold may replace only an absent record or another tierless `pending-stuck` hold. The check ignores the pin and the base, and the existing tier-carrying record (a final of any pin state, or a tier-carrying hold) is kept as it is. The classified pending-stuck path satisfies the rule by construction: it writes `tier = ctx.tier` after the phase lift, under the same `head_lock`. Before this rule, a tier-carrying hold could be replaced by a tierless hold, which dropped its tier from G1c's floor. That gap predates S2 (TD-2357-S1b protected finals only), and S2's binding extended it to stale-pin finals (second-review finding H1).
- **Residual (accepted, fail closed).** If the process that runs `pr_review.sh` has a different `HOS_CODEX_*` environment from the phase, G1c refuses an approve that the phase reused. That is a stall without a label, never an authorization (TD-2631-S2 AR4). Two further residuals are accepted under ruling A (ScottThurlow, 2026-12-14T17:40Z). (i) The binding governs new approve events only: an overseer APPROVED review already posted on GitHub survives a pin rollover (#2631 item 33, slice S3). (ii) The pin resolver takes `HOS_CODEX_*` from the environment of the `pr_review.sh` caller, so the binding is to whatever pin that environment requests (#2631 item 34, follow-up).
- **Deploy cost.** After deploy, every stored codex-bound `final` record misses once. Each open HIGH/CRITICAL PR that the overseer phase re-evaluates gets one fresh agy+codex review on its next overseer cycle. A PR whose overseer approval is already posted keeps that approval until S3.
- **Startup-gap recovery.** Should this have been settled in the initial review? Partly. The pin itself (#2616) post-dates this ADR, so binding to it could not have been specified at the time. The gap is a consequence of #2616 landing without a cache-binding clause, not an initial-review omission. Affected sign-offs: S1a, S1b and S1c built the record and G1c without the binding. Their sign-offs stand for what they reviewed. This amendment adds a check and changes no behaviour they approved, and S2's own HIGH review chain covers the new code. No S1a-S1c sign-off is invalidated. *(Iteration 3.)* The first version of this amendment ("treated as absent" without separating the floor from the verdict) was an S2 design gap, caught by S2's full-range second review. The S2 inner-loop sign-offs on `e86e3dd03` are orphaned for `approval_gate`, `load_record`, `_write_record` and the phase lift sites, and must re-review the TD-2631-S2 D7 delta. Their sign-offs on the `vendor_invoke.sh`, `run_second_review.sh` and resolver changes stand. *(Iteration 4.)* The floor-preserving-writes rule should have been stated with the floor rule in D7. Its absence orphans the S2 inner-loop sign-offs on `9b21afe44` for `_count_pending_locked`, `_count_pending` and `_run` (TD-2631-S2 D8.6). The TD-2357-S1b sign-offs stand for the `main` behaviour they reviewed.

## Amendment (#2631 S3, architect 2026-12-18): posted overseer approvals are bound to the Codex pin

**Status:** PROPOSED. This direction binds `technical-design` now. It binds `coder` only after the product/policy point in S3-8 is cleared at this design PR's CODEOWNER gate. This amendment closes #2631 item 33 (Codex HIGH, CWE-863), which ruling A (ScottThurlow, 2026-12-14) assigned to slice S3. It also takes items 34-39 (S3-6). It amends AD-4 (a second code-written line), AD-8 (it supersedes S2's "AD-8 (narrowed)"), AD-9 ("What it secures") and the S2 amendment's residuals (i) and (ii). It tightens only. The design is TD-2631-S3 (to be written).

**Verified premises (`067392179`).**
- `require_overseer_approval.overseer_has_approved` (`:135`) accepts any APPROVED review by the overseer login. It checks no head, record or pin, and relies on `dismiss_stale_reviews`, which fires only on a push.
- `approval_merge` R7 (`:429-440`) accepts the latest overseer verdict on the head if it is APPROVED or carries an interim `action=APPROVE` marker. It also checks no pin.
- The required check runs in `.github/workflows/require-overseer-approval.yml` under `pull_request_target`, with a checkout at the event's `base.sha`. A rerun (`rerun_gate_checks.py`) replays the **original** event and therefore its original `base.sha`. That checkout cannot see a pin rolled after the event.
- The pin defaults live in `scripts/oversight/lib/vendor_invoke.sh:204-205`. That file is **not** in `protected_surfaces.txt`, so today a pin change needs no human approval.
- Interim sign-offs are COMMENTED reviews, and GitHub cannot dismiss those.

### S3-1. Mechanism: stamp and verify, not dismissal

Every overseer verdict that can authorize a merge carries a **pin stamp**. That means an `approve` event, and a `comment` event with Expected action APPROVE. Each reader that treats such a verdict as authority checks the stamp against the trusted current pin (S3-2).
- **Why not dismissal.** It cannot reach interim sign-offs. It depends on the overseer running a sweep after every rollover, and a missed sweep fails open. It is also an irreversible write.
- **Why not both.** Stamp-and-verify is self-sufficient once S3-5 re-evaluates stale check runs.

**Stamp grammar (costly to reverse).** One hidden line, `<!-- hos:overseer-pin v=1 head=<40-hex> codex=<model>/<effort> -->`, or `codex=none` when the authorizing record has no codex-bound result (AD-B of S2: `not-required`, agy-only).
- `/` is outside both pin charsets.
- Exactly one stamp line per body is valid. Zero or several fail closed.
- The **grammar, renderer and parser live in `scripts/framework/require_overseer_approval.py`** (protected). This follows the `render_interim_marker` precedent: the predicate that authorizes a merge is owned by a protected file. The stamp is not a new field in the AD-4 check marker. That marker's grammar lives in unprotected `merge_authority.py`, and #2358 counts it. Its grammar and version stay unchanged.

**Writer.** `pr_review_cli.py submit-verdict` is the only writer.
- It places the stamp before the AD-4 check marker, which stays the final line.
- It takes the value from the record G1c (or S1d's record test for interim APPROVE; until S1d, `stamp_tier(...).record`, TD-2631-S3 D9, *SR4-T1*) accepted: `codex_model/codex_effort` when `"codex" in vendors_run`, else `none`. It never takes the value from the environment.
- If the stamp cannot be built, it posts nothing. A new deterministic refusal says so, and it never posts an unstamped authorizing verdict.
- D-4's forgery refusal extends to the stamp prefix after NFKC normalization and case-folding, the same rule as AR27.

### S3-2. Trusted current pin: one protected file, read at the default-branch tip

**Source.** The authority pin moves into one data file: `scripts/framework/codex-pin.conf` (protected via `scripts/framework/**`). It holds two `KEY=value` lines and is parsed strictly, never sourced. It starts with **the current defaults byte-for-byte**, so S3a's deploy is not a rollover. `vendor_invoke.sh`'s defaults are read from this file, and the hard-coded `_VENDOR_INVOKE_DEFAULT_CODEX_*` values are removed. Validation, including the credential-shape check, stays bash-only, as S2 D1 decided.

**Per context:**
- **CI (the required check).** It reads the file at the **live tip of the repository's default branch** through the contents API, as data, with `contents: read`, which the workflow already has. It never uses the event checkout, which goes stale on reruns. It never uses the PR head. A read or parse failure exits 2 (fail closed) for a `codex=` stamp that names a model. The default branch is the right source because it is the overseer's trusted checkout (AD-1). For a PR targeting `release/v*`, the pin is still main's.
- **Overseer (runner, G1c, writer, R7).** The trusted main checkout's copy of the same file, resolved through the bash resolver with a scrubbed environment (S3-6).
- **Consequence of lag.** When the overseer's checkout lags main's tip, its stamps name the old pin. CI then stays red until the next synced cycle re-reviews and re-stamps. That is a stall, never an authorization.

**Never a source.** Any caller-controlled environment, including `HOS_CODEX_*`, in any authority context. A design that reads one re-creates item 34.

### S3-3. Readers (exhaustive at `067392179`)

| Reader | Change |
|---|---|
| `require_overseer_approval.py` overseer path | An overseer (Bot) APPROVED review counts only if its `commit_id` is the current head (`resolve_head` moves before the test), it carries one valid stamp naming that head, and its `codex=` is `none` or equals the S3-2 pin. Today's "any APPROVED" set semantics are otherwise kept. |
| `require_overseer_approval.py` interim path | For `action=APPROVE`, the same stamp test applies. Other actions are unchanged: the human approval there is a human decision (AD-9 "Not covered"). |
| `approval_merge.py` R7 | The same stamp test, through the shared roa predicate, on the latest verdict. The local pin enters the snapshot, and a missing pin gives `_und(7, ...)`. |
| `pr_review_cli.py` G3 (`already_approved_on_head`) and G6 (`interim_signoff_on_head`) | A skip happens only when the existing verdict passes the stamp test against the current pin. Otherwise the verdict is posted again, so an unstamped or stale approval can always be superseded. |
| `require_tier_ceiling.py` `overseer_has_approved` | **Unchanged, deliberately.** It decides whether the ceiling check applies. Narrowing it would make the ceiling check pass trivially, which weakens it. The stamp test belongs to the approval gate only. |
| `rerun_gate_checks.py` review-event dispatch | Unchanged. It already reruns on overseer reviews. |

Other `"APPROVED"` reads in `merge_authority*.py` concern human approvals, and the `signoff_gate`, `pr_readiness` and `release_artifact` reads concern register statuses. None is in scope.

### S3-4. Migration (fail closed)

At S3b's deploy, every posted overseer approval and every interim APPROVE sign-off is unstamped, so it stops counting.
- **Cost for each open PR that relies on one** *(not a PR carrying `needs-human`: see the S3b fold amendment, 2026-12-22)***:** one overseer cycle in which G3/G6 re-post a stamped verdict. No vendor run is needed while the PR's record is pin-current, and S3a keeps the pin unchanged. No human re-approval is needed, because human approvals bind to the head, not the pin.
- **Until that cycle:** the PR's check goes red once re-evaluated (S3-5), and R7 refuses with `NOT_ELIGIBLE` and continues to the normal chain.
- **Each later rollover:** each open PR whose merge relies on a codex-bound approval costs one fresh agy+codex review (S2's cost) plus one re-post.

### S3-5. Re-evaluation on rollover

A check run evaluated before a rollover stays green until something reruns it. A human merging in the UI would rely on that stale green. A new workflow (protected `.github/workflows/**`) closes this. It triggers on push to the default branch that touches `scripts/framework/codex-pin.conf` or `require_overseer_approval.py`. It reruns `require-overseer-approval` for every open PR into a protected base, through `rerun_gate_checks.py`. The rerun replays the old event, but the S3-2 pin comes from the live tip, so the result is current. The overseer AUTO_MERGE path is already covered: G1c runs before G3 on every attempt.

### S3-6. Items 34-39: all in S3a

- **Item 34 is in S3.** A coherent S3 cannot exist without it: if G1c and R7 compare against an environment pin while CI compares against the file, any override stalls every codex-bound PR forever. Under `--authority`, `run_second_review.sh` **unsets** `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT` after sourcing `config.sh`, failing closed on readonly or other attributes as S2 D2a step 2 does. This supersedes S2's "AD-8 (narrowed)" restore-caller-environment rule. Worker (non-authority) mode still honours the environment.
- **Item 37.** `resolve_codex_pin` runs bash with an explicit minimal environment and `--noprofile --norc`, with no `BASH_ENV` and no `HOS_CODEX_*`.
- **Items 36 and 38.** Pipes are closed on every path, and `killpg` suppresses `PermissionError` (fail closed).
- **Item 35.** G1c resolves the pin under `head_lock`.
- **Item 39.** The pin is resolved and checked before vendors launch when the set includes codex.

All of these are in the files S3a already touches.

### S3-7. Slices, protected surfaces, tier

All three slices are expected at **HIGH** (authorization predicate, CWE-863). All touch protected surfaces, so each needs CODEOWNER approval and none auto-merges.

| Slice | Content | Files (estimate) | Protected |
|---|---|---|---|
| **S3a** | S3-2 source plus S3-6 | `codex-pin.conf` (new), `vendor_invoke.sh`, `run_second_review.sh`, `overseer_second_review.py`, `framework_consumer_files.txt`, 3-4 tests, prompt artifact: about 10 | `scripts/framework/**` |
| **S3b** | S3-1 and S3-3 | `require_overseer_approval.py`, `pr_review_cli.py`, `approval_merge.py`, `overseer.md` (G3/G6 re-post prose, if needed), 3-4 tests including a bash/Python parity test for the conf parser, prompt artifact: about 10 | `scripts/framework/**`, `.claude/agents/**` |
| **S3c** | S3-5 | the new workflow, `rerun_gate_checks.py`, 2 tests, prompt artifact: about 5 | `.github/workflows/**`, `scripts/framework/**` |

- **Order.** S3a, then S3b (a stamp is only as trustworthy as its pin source), then S3c. S3b and S3c may merge into one PR if the result is 15 files or fewer.
- **Until S3c lands,** stale greens on open PRs persist, which is today's behaviour.
- **Design documents.** One TD-2631-S3 covers all three slices at no more than about 60 KB, so a design PR with this amendment stays well under 150 KB and agy reviews it unchunked. The 115 KB S2 TD is not the model.

### S3-8. Product/policy boundary (cleared at this PR's CODEOWNER gate)

Two consequences are called out for the human:
1. **Rolling the authority Codex pin becomes a CODEOWNER-approved PR** to `scripts/framework/codex-pin.conf`. `HOS_CODEX_*` no longer steers authority runs. Today an unprotected file or an environment variable can change it. This is a new operational obligation.
2. **The S3-4 migration and rollover holds.** Open PRs briefly go red, and each rollover costs one re-review and one re-post.

Both tighten. If either is rejected, S3 has no coherent fail-closed design, and item 33 stays an accepted residual.

### S3-9. Startup-gap recovery

Should this have been settled in the initial review? No. The pin (#2616) post-dates AD-9, and S2 deferred item 33 on record under ruling A. Affected sign-offs:
- S1a-S1c, TD-2174 (interim sign-off) and S2 sign-offs stand for the behaviour they reviewed.
- S2's sign-offs on the D2a restore in `run_second_review.sh`, and on `resolve_codex_pin`'s environment handling, are **superseded**, not invalidated. S3a replaces that code under its own HIGH review chain.
- No merged code is left unaudited against this amendment.

### S3 architect review iteration 1 (architect, 2026-12-18): TD-2631-S3 at `fae82d737`

**Verdict: CONDITIONAL.** The TD may bind `coder` once C1-C8 are applied as written below and S3-8 is cleared. The architect re-checks the C-list in iteration 2. No other section needs to change.

**What is sound, and why.**
- **D6's needle count.** Counting needle lines, rather than counting well-formed stamps, is the correct reading of "zero or several fail closed". Counting only well-formed stamps would let a valid stamp pass beside a forged or garbled one.
- **D7's order.** `codex=none` passes without an API read, and a pin-read failure exits 2 only when no stamp could pass without the pin. Both match S3-2.
- **D7's contents read.** Omitting `ref` resolves to the live default-branch tip. Refusing `type: symlink` and checking `size` against the decoded length are both correct.
- **D10's two R7 outcomes.** A pin that cannot be resolved gives `_und`. A stamp mismatch gives `_ne`. That split is right: an unresolved pin is an infrastructure fault, while a stale stamp is a fact about the PR.
- **D12's event model.** Same-repo filtering is right, `cancel-in-progress: false` is right, and no workflow input reaches the script.

**What can still go wrong.**
- The PATH-shim forgery in C4.
- The not-installed regression in C2.
- Q1's stale-script window, which C1 bounds.

**Rulings on Q1-Q6.**
- **Q1: TD options (B) and (C), with (C) bound to the first rollover rather than to deploy.** The exposure in Q1(b) becomes real only when the pin changes while a PR whose last gate event predates S3b is still open. Before that, its old "any APPROVED" predicate and the new stamp test agree, because S3a keeps the pin value. The trigger on `require_overseer_approval.py` stays, because it is the event on which (B)'s warning step names the stragglers. See C1.
- **Q2: (i) partly yes, (ii) yes.** Refusing when the record is `None` regresses step 4a's `reason=not-installed` LOW path (`overseer.md:417`, `:432`). That path posts an interim APPROVE with no record by design, and after S3b it would fall through to `needs-human` with Expected action OTHER, so R7 could never merge it. A hold record must never back an APPROVE (`overseer.md:431`), so refusing on a hold is a pure mechanization. `codex=none` is correct for a final record that is not codex-bound. Tier coverage stays S1d's question (#2428). See C2.
- **Q3: HOS-owned, for S3.** A consumer's authority pin is HOS's pin, which equals today's *default*. The consumer loses the environment override for authority runs only. That is a product consequence that S3-8 did not state, so it is added below as **S3-8 item 3**. A consumer-owned override location is out of S3 scope. If the human rejects item 3, it goes to `pm-agent` as a separate requirement, and S3a still ships HOS-owned.
- **Q4: a new workflow file. Accepted.** One event model per file outweighs one more named entry in the `actions: write` containment set. The containment test enumerates the set exactly, so the widening is visible and pinned.
- **Q5: `stamp-status` is accepted. S3-3's reader table gains one row:** "`pr_review_cli.py stamp-status` (read-only) — the overseer's reuse path ends unless the latest authorizing verdict on the head passes the stamp test against the local pin (TD D11)." Without it, the reuse path would freeze a stale interim APPROVE forever.
- **Q6: confirmed, and `vendor_invoke.sh` stays unprotected in S3.**
  - G1c resolves under `head_lock`, which supersedes S2 AR3/D8.2 for G1c only. The phase keeps priming before the lock. The extra 30 s of lock hold is inside the phase's 60 s `lock_timeout`.
  - Protecting `vendor_invoke.sh` alone would be inconsistent. `run_second_review.sh`, `overseer_second_review.py` (G1c itself) and `pr_review_cli.py` (the stamp writer) are equally unprotected, and so is the whole second-review chain. That is an ADR-1935 classification question across the chain, not a slice decision. See C8.

**Rulings on the TD's tightenings and on R2.**
- **G3 exact-equal stamp (D8 item 8): accepted.** It only adds posts, never skips. It also stops an existing `codex=none` approval from suppressing a codex-bound one after a tier raise.
- **CI requires `user.type == "Bot"` (D7): accepted.** It matches `latest_overseer_verdict_on_head`, which the interim path already uses. The overseer is an App, so every legitimate review carries `type: Bot`.
- **R2 (`codex=none` survives a same-head tier raise): a follow-up, not S3.** It predates S3, it does not depend on the pin, and closing it needs the overseer to retract approvals on a raise. That is a new write path. See C7.

**S3-8 item 3 (added; cleared at the same CODEOWNER gate as items 1 and 2).** In a consumer project, the authority Codex pin is the HOS-shipped `codex-pin.conf`, and an HOS upgrade replaces it. A consumer can no longer keep a different authority pin through `HOS_CODEX_*`, although worker-mode runs still honour it.

**Required corrections (exact text for TD-2631-S3).**

- **C1 (§8 Q1, §6, §7, §9 R5).**
  - Replace "This TD currently specifies (A)" with "Ruled (B)+(C), ADR S3 review iteration 1."
  - Add to D12, as a second step of the new workflow job: "**Straggler report (report-only).** For each listed PR, compare the `head_sha` of its latest `require-overseer-approval` run (the base commit that run checked out) with `github.sha` through `GET /repos/{repo}/compare/{a}...{b}`. When the comparison lists `scripts/framework/require_overseer_approval.py`, emit `::warning::PR #<N>'s overseer gate runs a pre-<sha12> gate script; push or close and reopen it to evaluate it under the current gate`. A failed compare emits the same warning (fail toward reporting). The step never fails the job." Add tests C17-C19: changed script warns, unchanged script is silent, compare error warns.
  - Add to §7's operator procedure, as step 0: "**Before merging the first `codex-pin.conf` change after S3b,** run the workflow by `workflow_dispatch`. Close and reopen every PR it names. Do not merge the conf change while any named PR remains open."
  - Replace R5 with: "R5 (bounded by C1). A PR whose last gate event predates S3b keeps the old predicate until it gets a fresh event. It is harmless until the first rollover, and §7 step 0 removes it before then."
- **C2 (D9, D8 items 1 and 3, B29).** Replace D9's "No record" bullet with:
  > **Record and tier rules for an interim APPROVE stamp.**
  > - If `_marker_record` returns a hold, refuse with `pin_stamp_unavailable` (a hold never backs an APPROVE).
  > - If it returns `None`: when `--tier` is MEDIUM or above, refuse with `pin_stamp_unavailable`. When `--tier` is below MEDIUM, stamp `codex=none`. This keeps step 4a's `reason=not-installed` LOW path working.
  > - *Corrected 2026-12-25 (SR2-T1):* the record and tier come from the one `stamp_tier` call, not `_marker_record` and `--tier`. An invalid record file that could matter at that tier is refused, not read as `None`.
  > - A final record that is not codex-bound is stamped `codex=none`.
  > - Tier coverage is S1d's job (#2428).
  > - *Corrected 2026-12-25 (SR3-T1):* tier coverage (ruling 2631 C) and G1c's verdict and finding test are both applied in S3b-1. A final record that fails the latter is refused with `pin_stamp_unavailable` (`not_approved`). TD-2631-S3 D8 rule (c) and D9 have the contract.

  Change `_pin_stamp_for` (D8 item 1) to take `tier` and follow these rules. Its `record is None` branch raises only as stated above. Replace B29 with three cases: `None` at MEDIUM is refused with no POST; `None` at LOW is stamped `codex=none` and posted; a hold at LOW is refused.
- **C3 (Human Review Required, Q3).** Replace the "Consumer projects (Q3)" bullet with: "**Consumer projects.** Ruled HOS-owned. This is ADR S3-8 item 3, cleared at this design PR's CODEOWNER gate with items 1 and 2."
- **C4 (D3, §3.1, §5.1, B40-B41). Close the PATH-shim forgery.**
  - D3's `PATH` passthrough leaves the `bash` that `Popen` executes chosen by the caller's `PATH`. A shimmed `bash` could print any well-formed pin, and G1c and R7 would accept it. Only CI's independent read would still catch it.
  - Add D3 item 5: "**Cross-check.** `resolve_codex_pin` also reads `<tools_root>/scripts/framework/codex-pin.conf` itself (`os.open` with `O_NOFOLLOW`, at most 4096 bytes, strict ASCII) and parses it with `require_overseer_approval.parse_codex_pin_conf`. It returns a pin only when the bash reply equals that parse exactly. A mismatch, a read failure or a `None` parse returns `None` with token `malformed`. The bash call stays the validator (S2 D1), and Python never re-implements the credential check."
  - Move `parse_codex_pin_conf` (D6) and the parity test (row 10, B40-B41) from S3b into S3a. S3a gains `scripts/framework/require_overseer_approval.py` (parser only) and `tests/framework/test_codex_pin_conf_parity.py`, for 12 files. S3b drops row 10.
  - Add test A34: a fake `bash` on `PATH` that prints `evil-model high` gives `None`.
- **C5 (D2 item 1).** Replace the `_VENDOR_INVOKE_CODEX_PIN_CONF` definition with: "set at source time as `"$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/framework/codex-pin.conf"`, the idiom `vendor_invoke.sh:188` already uses. A failed `cd` leaves the path empty, so the status is `missing`." Add test A35: sourcing through a relative path from another cwd resolves the conf.
- **C6 (§5.1 D11, Q5).** Add: "Ruled accepted. ADR S3-3 gains the `stamp-status` row (S3 review iteration 1)."
- **C7 (§9 R2).** Append: "Ruled a follow-up. Before the S3b PR opens, the worker files an issue, 'Overseer retracts its approval when a same-head tier raise outgrows the approval's stamp'. It links that issue in the S3b PR body."
- **C8 (§8 Q6).** Append: "Ruled. The narrowing is confirmed for G1c only. `vendor_invoke.sh` is not added to `protected_surfaces.txt` in S3. The worker files a follow-up for an ADR-1935 classification of the second-review authority chain (`vendor_invoke.sh`, `run_second_review.sh`, `overseer_second_review.py`, `pr_review_cli.py`). That is a protected-surface policy change, so it is human-gated."

**Affected sign-offs.** None. No code has been built against TD-2631-S3.

### S3 architect verification (iteration 2, architect, 2026-12-19): TD-2631-S3 at `63b39df1a`

**Verdict: APPROVED.** TD-2631-S3 binds `coder` once S3-8 items 1-3 are cleared at this design PR's CODEOWNER gate. No C-list remains.

**Method.** `git diff 33df16364 63b39df1a` touches only the TD. Every hunk traces to one of C1-C8 or to its status and §11 bookkeeping. No D-section, test or file row changed beyond the C-list.

| C | Verified |
|---|---|
| C1 | The D12 straggler text is verbatim. Tests C17-C19 are present. §7 step 0 and the R5 text are verbatim. Q1 reads "Ruled (B)+(C)". The `continue-on-error` step, the 300-file compare cap, and an unresolvable run all fail toward reporting, which is within C1. |
| C2 | The D9 rules block is verbatim. `_pin_stamp_for` takes `tier` and `interim`. A hold always raises. `None` is stamped `codex=none` only for an interim APPROVE below MEDIUM, where "below MEDIUM" means SAFE or LOW, consistent with AD-9. B29 has three cases. |
| C3 | The consumer bullet is verbatim. S3-8 is now stated as items 1-3. |
| C4 | D3 item 5 is verbatim. Reading 4097 bytes to detect "more than 4096" is consistent with the cap. The parser and the parity test have moved to S3a, which is now 12 files. A34 covers the shim, the symlink and the 4097-byte conf. The `roa` import in `overseer_second_review.py` creates no cycle, because `require_overseer_approval.py` imports nothing from `scripts/automation`. |
| C5 | The path idiom is verbatim (`/../..` from `scripts/oversight/lib` resolves to `scripts/framework/codex-pin.conf`). A35 is present. |
| C6, C7, C8 | Each is verbatim. C7 and C8 are also on the S3b pre-PR checklist. |

**Size.** The TD is 69,907 bytes. With this amendment, the design PR stays well under 150 KB, so agy reviews it unchunked (S3-7).

**Loop.** Closed at iteration 2 of 5. *(Reopened at iteration 3. The round-1 design reviewers at `63b39df1a` returned CHANGES_REQUIRED.)*

### S3 architect review iteration 3 (architect, 2026-12-19): design-review round 1 at `63b39df1a`

**Verdict: CHANGES_REQUIRED.** TD-2631-S3 must apply AC9-AC27 below and return for iteration 4. The iteration-2 approval is withdrawn: it checked AC1-AC8 only, and the reviewers found correctness gaps it did not cover.

**Namespace (code-review 4).** From now on, the architect's conditions are `AC<n>`. The earlier C1-C8 are renamed AC1-AC8, so the TD's `*(C n)*` tags become `*(AC n)*`. S3c test IDs keep `C<n>`.

**Two earlier rulings revised.**
- **S3-8 item 1 overclaimed (security M1).** The conf protects only the *declared* pin. The code that launches under that pin, resolves it and stamps it is unprotected today:
  - `vendor_invoke.sh` (launch, conf reader);
  - `run_second_review.sh` (authority run);
  - `overseer_second_review.py` (G1c, resolver);
  - `pr_review_cli.py` (stamp writer).

  A below-CRITICAL worker PR could therefore make the writer stamp the current pin unconditionally, and the overseer reviews and approves changes to its own gate. That is a self-review hole. It predates S3, but S3-8 must not hide it. S3-8 item 1 is therefore reworded (below), AD-9 gains a residual, and the protection decision becomes **S3-8 item 4**, a human question. Iteration 1's Q6/AC8 deferral is superseded.
- **Q6 "G1c resolves under `head_lock`" is revised (reliability S2).** The approval_gate lock timeout is 10 s by default (`approval_gate` `lock_timeout=10.0`, called at `pr_review_cli.py:960` without an override). So a 30 s resolver subprocess under the lock makes concurrent G1c calls and the pending counter fail. Item 35 is closed instead by AC14: the subprocess stays before the lock, as S2 AR3/D8.2 decided, and the lock holds an in-process re-parse only.

**AD-9 "What it secures", residual (added).** The stamp binds a posted approval to the pin that the overseer's code says it reviewed under. That code is not protected unless S3-8 item 4 (A) is chosen. Under (B), a merged change to the second-review chain can forge a stamp, as it can already forge G1c's verdict today. The control is then the overseer's review plus the HIGH-tier second review of that PR, not the protected-surface gate.

**S3-8, revised text (it supersedes items 1 and 3 above).** These are cleared at the design PR's CODEOWNER gate.
1. Rolling the authority Codex pin becomes a CODEOWNER-approved PR to `scripts/framework/codex-pin.conf`, and `HOS_CODEX_*` no longer steers authority runs. **The file protects the declared pin only.** The code that launches, resolves and stamps under that pin is protected only as item 4 decides.
2. *(unchanged)*
3. In a consumer project, the authority pin is the HOS-shipped conf, and an HOS upgrade replaces it. The conf is only as protected as the consumer's own protected-surface set makes `scripts/framework/**` (security N4).
4. **Human question.** Should S3a add `scripts/oversight/lib/vendor_invoke.sh`, `scripts/run_second_review.sh`, `scripts/automation/lib/overseer_second_review.py` and `scripts/automation/pr_review_cli.py` to `protected_surfaces.txt`?
   - **(A) Yes.** S3a gains `protected_surfaces.txt` and the regenerated `.github/CODEOWNERS`, for 14 files. Cost: those four files had 20 commits from 2026-10-19 to 2026-12-18, and each future PR touching them needs a human CODEOWNER approval.
   - **(B) No.** The AD-9 residual above is accepted as stated, and the AC8 follow-up (ADR-1935 classification) stays open.

   **The architect recommends (A).** The overseer should not approve changes to its own approval gate.

**Required corrections.** Each item gives exact TD text, or an exact instruction where the change is mechanical.

- **AC9 (security M1 → S3-8 item 4).** Add to Human Review Required: "**S3-8 item 4 (human question).** Should S3a protect the second-review authority chain (`vendor_invoke.sh`, `run_second_review.sh`, `overseer_second_review.py`, `pr_review_cli.py`)? (A): S3a adds `scripts/framework/protected_surfaces.txt` and the regenerated `.github/CODEOWNERS` (regen via `scripts/framework/regen_all.sh`), for 14 files. (B): the ADR AD-9 residual is accepted." Add both files as rows 13-14 of §3.1, marked "only under S3-8 item 4 (A)". Remove AC8's "follow-up" wording from §8 Q6 and the S3b checklist. Replace it with "superseded by S3-8 item 4 (ADR S3 review iteration 3)".
- **AC10 (security S2): R7 reads the pin CI reads.** Replace D10 item 2 with:
  > **`fetch_snapshot`** gains the keyword-only argument `resolve_pin`. Its default reads `scripts/framework/codex-pin.conf` at the **default-branch tip through the GitHub contents API**, as CI does: same path constant, same `type`/`path`/`encoding`/`size`/base64 checks, same `roa.parse_codex_pin_conf`. It goes through `scripts/automation/lib/github.py`'s existing retry/backoff read, never the local working tree.
  >
  > A failed read stores `None`, and R7 gives `_und(7, "missing:codex_pin")`. The validation steps are one function in `require_overseer_approval.py`, `trusted_pin_from_contents(reply: object) -> tuple[str, str] | None`, shared by `read_trusted_pin` and R7, so the two readers cannot drift.

  Add to S3-2's overseer bullet (TD §7, R4): "G1c, the writer and `stamp-status` keep the local checkout. A lagging or dirty tree can only produce a stamp the tip-reading readers (CI, R7) refuse. That is a stall." Add B42: R7 with a local conf P and a tip conf P2 gives `pin_stamp_stale` for a P stamp.
- **AC11 (security S3): the stamp tier is G1c's tier.** In D8 item 1, replace "`tier` is `args.tier`" with:
  > `tier` is `osr.stamp_tier(...)`, a new public function in `overseer_second_review.py`. It returns exactly the tier G1c's verdict test uses: `max(argv --tier, current raise via read_raise, _record_floor_tiers)`, with an invalid raise counting as HIGH. It is factored out of `approval_gate` so that one computation serves both. It reads under `head_lock` with G1c's 10 s timeout. A lock or IO failure raises, which gives `pin_stamp_unavailable`.
  >
  > *Corrected 2026-12-25 (SR2-T1, CWE-367):* `stamp_tier` returns `StampState(tier, record, invalid)`, all read under that one lock. `tier` is the value described above. TD-2631-S3 D8 item 1 has the contract.

  S3b gains `scripts/automation/lib/overseer_second_review.py` and `tests/automation/test_overseer_second_review.py` (§5.1, up to 13 files). Add B43: `--tier LOW` with a HIGH raise file present, `None` record → refused.
- **AC12 (reliability M1, security S1): the sweep is bounded and loud.** Add to D12 `rerun_gate_checks.py` changes:
  > **(a) Deadline.** `process_open_prs` takes a monotonic deadline of 30 min. On expiry it stops and prints the unprocessed PR numbers.
  >
  > **(b) Circuit breaker.** After 3 consecutive 403, 429 or status-0 results, stop. A 429, or a 403 whose body names a rate limit, is retryable. Sleep for `Retry-After`, or until `x-ratelimit-reset`, capped at 60 s. Any other 403 is not retried. `_gh_api` therefore returns the response headers it needs. The review-event dispatcher's retry behaviour is otherwise unchanged.
  >
  > **(c) Exit status.** In `--open-prs` mode, exit 1 when attempted ≠ succeeded, when the listing failed or was truncated, when the deadline was hit, or when the breaker tripped. Review mode keeps exit 0.
  >
  > **(d) Limits and timeouts.** `OPEN_PR_PAGE_LIMIT = 2` (200 PRs, within one token-hour's budget; more is truncation, so exit 1). The workflow sets step `timeout-minutes: 35` on the sweep and `15` on the straggler step, and `if: always()` on the straggler step.

  Add tests C20-C23: deadline stop, breaker trip, 429 retried and then succeeding, exit 1 on partial.
- **AC13 (security S4, reliability N1, N3): the straggler report is exact and fails red.** Replace AC1's compare-API text in D12 with:
  > For each listed PR, read the blob SHA of `scripts/framework/require_overseer_approval.py` at its latest gate run's `head_sha` and at `github.sha` (contents API, two calls, no cap). Differing SHAs, or any failed read, give the `::warning::` and count as a straggler. The step exits **1** when the count is non-zero. Its single-shot reads mean a warning says "not verified current", not "verified stale".

  Add `.github/workflows/rerun-overseer-gate-on-pin-change.yml` to the workflow's `push.paths`, so S3c's own merge runs the first sweep and report. §7 step 0 stays as the operator rule, and a red straggler step on main is its signal. A new required check that blocks the conf PR is **rejected as disproportionate**. The window is one-time (PRs open at S3b's deploy), and the conf PR is already CODEOWNER-gated. C17-C19 change to blob comparison accordingly.
- **AC14 (reliability S2, N2; replaces D5 item 1 and the iteration-1 Q6 ruling).** Use this text:
  > **Item 35 (G1c).** The resolver subprocess stays **before** `head_lock` (S2 AR3/D8.2 unchanged). Inside the lock, before `read_raise`, G1c re-reads and re-parses the conf in-process with D3 item 5's read and `parse_codex_pin_conf`, and requires the result to equal the primed pin. Otherwise it refuses with `second_review_record_unverifiable`.
  >
  > The conf is opened with `O_RDONLY|O_NOFOLLOW|O_NONBLOCK`, then `fstat` must give `S_ISREG`, else the read fails. This applies to D3 item 5 as well.

  A29 then asserts that the in-lock re-parse falls between lock-enter and `read_raise`, and that no subprocess runs inside the lock. Add A36: the conf changes between the prime and the lock → refusal. Add A37: a FIFO at the conf path fails without blocking.
- **AC15 (reliability S1): retry the CI contents read.** Add to D7 `read_trusted_pin`: "Up to 3 attempts, sleeping 2 s and then 4 s, only on a `gh` timeout, a 5xx, a 429 or a rate-limit 403. A 404 or any parse fault is not retried. The stderr line says `transient (retries exhausted)` or `permanent`. `exit_on_error=False` also catches `subprocess.TimeoutExpired` and `FileNotFoundError`, returning `None`." Add to §7: "After a GitHub outage, run the sweep by `workflow_dispatch`." Add B12 cases for both exceptions, and B44: two 5xx then success returns P.
- **AC16 (reliability S3).** In D11 item 3, replace the condition sentence with: "The condition holds when it exits 0 with `stamp_status` `ok`. On `pin_unavailable`, or a failed call, skip the PR this cycle and post nothing (retry next cycle). On any other status, end the reuse."
- **AC17 (security S5).** Add to S3-3's table, via TD §1: "`bin/hos-cron` (~`:1559`) counts any APPROVED review to route a PR to `awaiting-merge`. It is a routing hint, not an authority reader: it authorizes nothing, and a stale approval there causes at most a stall. It is out of S3. It is listed in the R2 follow-up issue (AC7) for a stamp-aware count." The "exhaustive" claim is amended to "exhaustive for authority readers".
- **AC18 (security S6, code-review 10; supersedes AC5's idiom).** Replace D2 item 1's path text with:
  > `_VENDOR_INVOKE_CODEX_PIN_CONF` is set at source time with builtins only:
  > ```
  > _vi_d="${BASH_SOURCE[0]}"
  > [[ "$_vi_d" == */* ]] && _vi_d="${_vi_d%/*}" || _vi_d=.
  > ```
  > then `"$(cd "$_vi_d/../.." && pwd -P)/framework/codex-pin.conf"`. `cd` and `pwd` are builtins, so no `PATH` lookup takes place. A failed `cd` leaves the path empty, so the status is `missing`. `_vi_d` is unset afterwards.

  A35 is kept. Add A38: a `dirname` shim on `PATH` does not change the resolved path.
- **AC19 (security S7).** Reword D12's checkout bullet to: "The `if:` guard is not a security control against a branch writer, whose own copy of the workflow carries its own `if:`. That capability already exists for any writer." Add: "`rerun_gate_checks.py --open-prs` exits 2 unless `GITHUB_SHA` equals the default branch's tip, read through the API." Add test C24.
- **AC20 (code-review MUST_FIX 1).** Add to D8:
  > **Scope.** Stamping, `_pin_stamp_for` and `pin_stamp_unavailable` apply only when `ctx.app_role == "overseer"`. Other roles' approvals are not counted by any reader and stay unstamped. For an overseer `approve` where `gate is None` or `gate.record is None`, refuse with `pin_stamp_unavailable`. Never raise `AttributeError`.

  Add B45: a worker approve is unchanged and unstamped. Add B46: an overseer approve with `gate.record None` is refused and nothing is posted.
- **AC21 (code-review 2).** Place D5 item 2's check immediately after the `cache_only` return, before `_ensure_private_dir`/`_fetch_head`. A31 then asserts no fetch, no runner call and no per-run directory.
- **AC22 (code-review 3).** Add to D4: "The `test_d2a_*` tests (`test_vendor_invoke_codex_pin.py:365-500`) are deleted and replaced by A18-A20. `_pin_save`, `_pin_assign`, `_pin_verify`, `_pin_restore` and `_pin_restore_fail` are removed. The new block keeps a `# --- D4 mainline` extraction marker."
- **AC23 (code-review 5).** Add to the D11 item 3 `overseer.md` edit: "Never quote stamp or marker text (`hos:overseer-pin`, `hos-overseer-check`, `hos:overseer-interim-signoff`) in a verdict body. Paraphrase it, because the wrapper refuses those strings."
- **AC24 (code-review 6).** Add to D11: "`stamp-status` registers in `_HANDLERS` with envelope `subcommand: "stamp-status"` and runs through `main()`'s generic context." Add B47: the parser rejects `--tier` and `--event`.
- **AC25 (code-review 7).** Add to D10: "CI uses set semantics (any stamp-`ok` overseer APPROVED on the head). R7 uses the latest verdict. The asymmetry is intentional, and both fail closed." Add B48: an older `ok` approval plus a newer unstamped verdict gives CI exit 0 and R7 `pin_stamp_unstamped`.
- **AC26 (NITs, accepted).** Apply each of these:
  - security N2: add to §9: "A pin rolled A→B→A revalidates A-stamped approvals on the same head. This is intended."
  - security N3: replace the `fnmatch` patterns with an exact semantic: `ref == "main"`, or `ref` starts with `release/v` and has no further `/`. C2 compares semantics on a sample set.
  - code-review 9: change the D7 success message to "carries a valid pin stamp".
  - code-review 11: add to D7 "The default-branch tip is intended for every base, `release/v*` included (ADR S3-2)."
  - code-review 8: refresh line cites, optional.
  - security N1, N5: no change.
- **AC27 (size).** The TD must stay at or below 85 KB. Collapse the answered §8 Q1-Q6 to one line each pointing at the ADR rulings, and compress §11 to the AC→location table.

**Slice counts after AC9-AC27.**
- **S3a:** 12, or 14 under item 4 (A).
- **S3b:** up to 13, adding `overseer_second_review.py` and its test (AC11).
- **S3c:** 7 (no new files).

All are at or under 15, so no re-slice is needed.

**Affected sign-offs.** The round-1 design sign-offs at `63b39df1a` are superseded by round 2 on the AC9-AC27 head. No code exists.

### S3 architect verification (iteration 4, architect, 2026-12-19): TD-2631-S3 at `df90a5900`

**Verdict: remaining AC-list (AC28).** AC9-AC27 are present and tagged `*(AC n)*`. No stale `(C n)` condition tags remain; `(C16)` is a test reference. The diff from `f415d2235` to `df90a5900` touches only the TD. The TD is 81,846 bytes (cap 85 KB). The design diff from `067392179` is 123,362 bytes (cap about 140 KB). The slice counts hold: S3a 12 (14 under item 4 (A)), S3b 13 and S3c 7.

**Rulings on technical-design's three deviations.**
1. **AC22 range (`:365` to about `:556`, including `test_d2a_non_authority_*`, `test_c1d_*` and `test_c1e_*`): accepted.** The range note and the carry-forward to A16 and A20 are correct. AC22 meant the whole D2a section.
2. **AC10 `ref=default_branch`: accepted.** `github.get_contents` requires `ref`, and a branch name resolves to its live tip, which is the object CI's ref-less read returns. The value must be the `default_branch` that `fetch_snapshot` already reads from the repository record (`approval_merge.py`, about `:216`). The TD's call matches that, so no change is needed.
3. **AC19 tip equality: rejected as specified. This is an architect defect in AC19.** The TD's "the later push's run covers the sweep" holds only for pushes that match `push.paths`. Main also takes pushes that touch neither path, and those queue no new run. An unrelated merge that lands between a conf push and its sweep's start would make that sweep exit 2 with no later run to cover it, so stale greens would survive a rollover: the S3-5 harm. AC28 replaces equality with ancestry.

**AC28 (replaces the AC19 tip check in D12 `main()`, §6 item, and test C24).** Use this text:
> `--open-prs` and `--straggler-report` exit 2 unless `GITHUB_SHA` is the default-branch tip or an ancestor of it. The check is `GET /repos/{repo}/compare/{GITHUB_SHA}...{default_branch}` with `status` `identical` or `ahead`, read through `_gh_api` with AC12's retry rules. Any other status (`behind`, `diverged`) or a failed read exits 2 before any POST. This keeps the branch-writer guard, since a branch-only commit is never an ancestor of the tip, and an unrelated push to main no longer cancels a sweep. The checked-out script is then a merged main revision, and the pin is read live (D7) regardless.

Replace the "**Consequence.**" bullet with: "An unrelated push to main between trigger and start does not stop the sweep (AC28)." C24 becomes three cases:
- a branch-only SHA (`diverged`) exits 2 with zero POSTs;
- an ancestor SHA (`ahead`) proceeds;
- a failed compare exits 2.

**Next.** Iteration 5 (the last under the cap) verifies AC28 only. Everything else is verified.

### S3 architect verification (iteration 5, final cap round, architect, 2026-12-19): TD-2631-S3 at `6b5a5dbf4`

**Verdict: APPROVED, with binding corrections AC29 and AC30.**
- These two corrections narrow named TD lines. They are complete as written here and open no design question, so the loop converges at iteration 5 and no escalation is needed.
- This ADR binds `coder` over the TD where they differ. Before the design PR opens, technical-design folds AC29 and AC30 into the TD text verbatim. That fold is mechanical and needs no further architect round: a grep for "AC29" and "AC30" at the named locations is the check.
- The TD may grow to about 87 KB for the fold, provided the design diff stays at or under about 140 KB. Today the TD is 84,952 bytes and the diff from `067392179` is 129,159 bytes.
- `coder` is still bound only after S3-8 items 1-4 are cleared.

**AC28: verified.**
- D12 item 5 carries AC28's text verbatim.
- The "Consequence" bullet is replaced.
- C24 has the three cases, and C28 adds `behind` and the straggler mode.

**Rulings on technical-design's three points.**
1. **The compare goes through `_gh_api_full`, with at most 3 attempts: accepted.** `_gh_api` is a wrapper over `_gh_api_full` that drops the headers AC12(b)'s capped `Retry-After` sleep needs. "Through `_gh_api` with AC12's retry rules" means that layer. Three attempts is the bound AC12 already uses.
2. **R9, the branch/tag ambiguity in a compare by branch name: accepted as a residual.** A tag that shares the default branch's name could at most let a writer's own commit pass the ancestry check. That gives a branch workflow the `actions: write` rerun capability that any writer's own workflow file already has (AC19's note). It grants no pin or approval authority, because the pin is read live from the branch ref (SEC-Sd). Resolving the name to a SHA first is not required.
3. **SEC-Sb, `pull_requests[].base.sha` as the run's checked-out base: accepted, with the evidence precondition tightened (AC30).** The failure mode that matters is a *false negative*. If the field reflects the PR's *current* base rather than the base at event time, a straggler that runs an old script reads as current, and §7 step 0's signal misses it. Proving the field is present is not enough.

**AC29 (REL-S5, narrowed). Replace §5.1 row 15 and D10 item 2's "Bounded wait" bullet with:**
> `github._run_gh` gains a keyword-only `max_retry_after: Optional[float] = None`. `None` keeps today's behaviour exactly, for every existing caller. When it is set, the Retry-After sleep is `min(retry_after, max_retry_after)`, and a non-finite or negative Retry-After counts as absent. `get_branch` and `get_contents` pass it through as a keyword. Only R7's default `resolve_pin` passes `max_retry_after=60`.
>
> A capped retry that is still rate-limited raises `RateLimitError`, which fails closed (`_und(7, "missing:codex_pin")`).

Rationale: a global cap changes rate-limit behaviour for every automation caller of a shared library. That is blast radius outside S3. The file count is unchanged at 14. B50 gains a case: a default caller's sleep is uncapped, as before.

**AC30 (SEC-Sb evidence, tightened). Replace D12 "The base" → "Evidence first" with:**
> Before coding, the coder captures one real `pull_request_target` gate run (`actions/runs/<id>`) for an open same-repo PR **whose base branch has advanced since that run**, redacted to the fields used, as C25's fixture. The precondition holds only if that run's `pull_requests[]` entry for the PR has a 40-hex `base.sha` that equals the base commit the run checked out. That commit is the `ref:` that the run's "Checkout (TRUSTED base …)" step logged (`actions/jobs/<id>/logs`, read once by hand), and it is **not** the base branch's current tip.
>
> If the field is absent, or equals the current tip rather than the checked-out commit, stop. Escalate to technical-design and the architect, with the captured object. The straggler report then has no designed base source. Do not substitute the run's top-level `head_sha`.

**Other round-2 fixes: within the rulings.**
- CR-N1 through CR-N9 are clarifications and test or placement fixes.
- SEC-Sa equals AC28.
- SEC-Sc (`CDPATH`-proof builtins, and the runner's `source` without `dirname`) completes AC18's intent.
- SEC-Sd (`get_branch`, then read at the SHA) is a stricter reading of AC10.
- REL-N4 and REL-N5 are reporting fixes.
- SEC-NIT-N1 is recorded as R8.

None of these changes a slice boundary. With AC29, S3b is 14 files, S3a 12 (14 under item 4 (A)), and S3c 7.

**Loop.** Converged at iteration 5 of 5. Loop state deleted.

**Affected sign-offs.** The round-2 design sign-offs at `df90a5900` stand for their findings. The design-review round on `6b5a5dbf4` plus the AC29 and AC30 fold is technical-design's final round. No code exists.

### S3b fold amendment (architect, 2026-12-22): held PRs, the merge's pin binding, stall records, slices

This amends S3-3, S3-4, S3-7 and S3-8. It comes from folding the #2631 S3b obligations (S3-OPS-*, S3-SR-*, SR-B-*, SR-C-H1) into TD-2631-S3. No S3b code exists.

**S3-3, two new rows.**

| Reader | Change |
|---|---|
| `overseer_merge_cli.py` merge preflight (SR-B-H1, CWE-367) | When R7 matched a stamp that names a model, the preflight re-reads the default-branch pin before its PR-state re-reads and the merge PUT. An unreadable or different pin aborts with no PUT. A `codex=none` stamp needs no re-read. The state re-reads stay last, so a slow pin read cannot widen the `hos-halt`, label and base window. Each R7 or preflight pin read has a total deadline of 90 s across its two API calls, and a read that passes it counts as unreadable. The deadline is opt-in, like AC29's `max_retry_after`, so other GitHub callers do not change. The age of the validated pin is bounded: a monotonic clock starts just before the pin re-read, and if more than 180 s have passed when the PUT would be sent, the preflight aborts with no PUT and the next cycle re-evaluates. Accepted residual: a rollover that lands after the re-read's branch-tip read and before GitHub processes the PUT is not seen. That window is at most 180 s plus the PUT request itself. It cannot be closed, because GitHub's merge PUT can be conditioned only on the head SHA. |
| `overseer_merge_cli.py` stall recorder (S3-OPS-M1) | Report-only. On a `NOT_ELIGIBLE` or `UNDETERMINABLE` outcome it records a posted authorizing verdict that the stamp test refuses, and a failed read of the PR, the repository or its reviews (`read:pull`, `read:repo`, `read:reviews`). A streak is counted per operator action: `relabel`, `sync` or `check`. At a streak's third consecutive cycle it comments on the PR, at most once per head, action and trusted pin. It looks for its own `hos:stall-notice` marker line before posting, so a lost reply or a failed audit write cannot repeat the comment. A later stall with the same three values is recorded but not announced again. On `MERGE` only its clearing half runs: it closes an open streak, because R7 has just accepted the stamp. That write comes after the merge attempt, so it cannot delay the PUT, and it records no stall and posts no comment. The recorder never changes an outcome, an exit code or a label, and its failure never blocks. This narrows ADR-2213 AD-6/AD-7's "writes nothing" for those two outcomes. `DEFER` still posts and writes nothing. |

**S3-4, corrected: the "one overseer cycle" cost is false for held PRs.**
- **Fact.** A PR carrying `needs-human` is skipped by the second-review phase (AD-1: `bin/hos-cron` leaves it out of the run list, and the runner returns `skipped-held`). `overseer.md` step 4a then ends its handling. Every HUMAN_REQUIRED PR carries that label while it waits, except on the CRITICAL-tier path. That includes the PRs waiting for a CODEOWNER.
- **Consequence.** The overseer never re-posts on such a PR by itself, at S3b-2's deploy or after a rollover. The check stays red and R7 refuses, even after the human approves, until someone removes the label. This fails closed, but it is not self-healing.
- **Decision: a documented manual step, not a design change.** The operator removes `needs-human` once from each held PR that meets all of these:
  - Its latest overseer verdict on the head is authorizing, and that verdict's stamp fails the stamp test. If the pin itself is unreadable or lagging, fix the checkout first.
  - The overseer App applied `needs-human` last (the newest `labeled` event).
  - It has no failed merge recorded for this head, judged by rule 12's own evidence (ADR-2213): a `hos:merge-on-human-approval-failed` marker for this head in a comment whose author is the overseer App (login and `type: Bot`), or a `merge-on-human-approval-failed` event for this PR and head in the overseer checkout's audit log. Either one is enough. The same string in anyone else's comment is not evidence. If either source cannot be read, the label stays.
  - It is waiting only for a human approval. No person has asked to hold it, and no second-review hold, bounce-cap or other escalation is open. The operator reads this from the PR, because the overseer App also applies the label for its own holds, so the actor test alone cannot show it.
- **The label stays on every other held PR,** including any with `hos-halt`. Removing it there releases a real hold. After a failed merge, a designated human's removal also permits a new merge attempt (ADR-2213 rule 12).
- **What follows a removal.** If no human has approved the head, the next overseer cycles review the PR in full, post a stamped verdict and re-apply the label if a human is still needed. If a human has already approved the head:
  - Before S3b-2 is live, the next cycle can merge the PR at step 1a with no re-review, because R7 does not read stamps yet. On a qualifying PR the label was not preventing that merge (R8 accepts the overseer's own label).
  - Once S3b-2 is live, R7 refuses until a stamped verdict is posted. The existing approval then counts, and the PR can merge with no further human action.
- **Rejected alternatives.** Running the phase on held PRs would reverse AD-1's rule that a held PR belongs to a human, and would spend vendor runs on it. Removing the label in code would let the overseer override a human's hold.

**S3-7, slices.** S3b is split. The order is S3b-1, S3b-2, S3c.
- **S3b-1 (writer):** the stamp grammar, `stamp_tier`, the writer, the G3/G6 comparison, `stamp-status` and the reuse rule. No merge gate reads a stamp yet, so the gates behave as today and item 33 stays open. The overseer's posting behaviour does change: it re-posts unstamped verdicts and refuses what it cannot stamp.
- **S3b-2 (readers):** CI, R7, the merge preflight and the stall recorder. It merges only after S3b-1 has merged and the held PRs have been re-stamped, so only the PRs listed in the S3b-2 PR body as accepted red are expected to go red.
- The `v=1` grammar is frozen once S3b-1 merges, because stamps posted in the interval must satisfy the S3b-2 readers.

**S3-8 item 5 (added; needs ScottThurlow's clearance).** It corrects item 2, which said open PRs "briefly go red". S3b-1 does not depend on it. `coder` is not bound on S3b-2 until it is cleared. The text for the human is:

> You accepted that open PRs go red until the overseer re-posts its approval. A PR carrying `needs-human` does not recover by itself, and that includes most PRs waiting for your CODEOWNER approval. Approving it does not help.
>
> **What someone must do.** Before S3b-2 merges, and after every later Codex pin rollover, remove `needs-human` once from each affected PR. A PR is affected only if the overseer applied the label, the PR is waiting only for a human approval, and the overseer's sign-off is unstamped or out of date. The label stays on a PR that a person asked to hold, that had a failed merge, or that the overseer escalated for another reason.
>
> **What happens next.** The overseer reviews the PR again in full and may reach a different verdict.
>
> **If you have already approved that commit, removing the label can lead straight to a merge:**
> - Before S3b-2 is live, the overseer can merge the PR in its next cycle, without reviewing it again.
> - After S3b-2 is live, it reviews and re-posts first. It can then merge on your existing approval without asking you again.
>
> If you no longer want such a PR merged, withdraw your approval or ask for a hold before the label is removed.
>
> Do you accept this manual step?

**S3-OPS-S2 (rollover record): met without a new event.** Git history of the protected `codex-pin.conf` records when a rollover happened. The stamp on each posted verdict, with `pin_stamp` and `prior_stamp_status` on the sign-off audit event, records which PRs were re-evaluated and under which pin.

**Startup-gap recovery.** The held-PR gap should have been caught in S3-4, because AD-1's skip predates it. It is recorded on #2631. S3a and S3a-0 sign-offs stand, because neither relies on S3-4. The design sign-offs on TD D6-D11 need re-review for the folded text only, and D13 is new. TD-2213's sign-offs stand for the decision and the merge, and the two new `overseer_merge_cli.py` behaviours are reviewed fresh in S3b-2.

## Amendment traceability

| Item | Satisfied by |
|---|---|
| 1. The worker's ledger cannot clear the overseer's review; the state is the overseer's own | AD-8 (no ledger, `--record`/`--reset` refused), AD-2 (overseer-clone state, not `audit/log`, VF-10), test 7 |
| 2. Every tier vendor must succeed; no codex-for-agy | AD-8 availability preflight, AD-3 `vendor-missing`/`vendor-unavailable` holds, test 3 |
| 3. Trusted tools and config from main; explicit paths | AD-1 trusted-checkout precondition, AD-8 `--out-dir` and no cwd summary, VF-4, VF-9 |
| 4. Own cache, locking, atomic completion; failures retryable | AD-2, test 4 |
| 5. Expected head end to end | AD-1 `--expect-sha`, AD-10 `reviewed_head`, AD-9 G1c on `pre.head_sha`, `dismiss_stale_reviews` |
| 6. Every exit leaves an actor label | AD-3 mechanical hold label and `pending-stuck`, AD-10 |
| 7. No side effects in the runner | AD-8 (no `create_finding_issues`), test 8 |
| 8. No prior reports or dispositions in the prompt | AD-8 (digest omitted, no ledger), test 8 |
| 9. Oversized diffs never pass | AD-8 `diff-too-large` hold, whole diff with attributes neutralized; batching deferred to #1709 |
| 10. Remove (a)/(b) second-review parts in both files | AD-5 S2, AD-11 ordering |
| #2358. Countable from GitHub | AD-4 marker on verdicts and bounces, anti-forgery |

## Consequences and residual risks

- **Cost and duration.** There is one authoritative vendor run per head at MEDIUM and above, in addition to the worker's pre-check until #2358 decides whether the pre-check stays. Overseer cycles take longer by up to `_OSR_BUDGET`.
- **Raise loop delay.** A PR whose real tier exceeds both its floor and its declared tier waits one extra cycle. This is the AD-7 raise loop.
- **Trust assumption.** The worker can write neither the overseer clone's `.claudetmp/` nor its process environment. This is the sandbox boundary, and it is the same assumption the bounce lock and the overseer's local state already make.
- **Prompt consumption is not gated.** When agy reports no usage metadata, the shell writes a "Prompt consumption unverified" advisory section. That happens in 225 of 341 local agy reports. Truncation below the ceiling then cannot be ruled out, but the authority runner does not hold on it, because holding would hold most PRs. That would be a product change outside the 2026-11-15 ruling. Only a measured `prompt_not_consumed` holds. This residual belongs to #1718.
- **Out of scope.** The evaluator, security and reliability attestations (#1815, #2327, #1643); an independent composite tier (#1427); diff batching; the overseer running the deterministic checks itself (#1570).

## Startup-gap recovery

- **Should this have been settled earlier?** No. This is a reactive revision of an ADR that was never reviewed.
- **Affected sign-offs: none.** No design, code or sign-off was built against revision 1. The revision 1 commit `16f624a23` is superseded by this file. The stale local branch `worker-2357-overseer-own-second-review-261115203502-2982115` is a false started-branch signal.

## Open questions

None. Every decision above is technical and falls within the 2026-11-15 rulings.
