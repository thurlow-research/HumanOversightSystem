# TD-2357-S1d — G1c record write-deny (#2428)

| Field | Value |
|---|---|
| Issue | #2428 (slice S1d of #2357) |
| Parent designs | ADR-2357 (AD-7, AD-9), TD-2357-S1b §0.1 AR16, AR25, AR27, AR30; §7.1 "Required before S2 (slice S1d, AR25)" |
| Status | **APPROVED WITH AMENDMENTS (architect r5, 2026-12-05; design loop r1 2026-12-04, then r2-r5; round cap reached; r6 human-authorized beyond the cap for one §7 defect, #2428 ruling A).** Binding amendments AR-S1d-1 to AR-S1d-10 (§0.4) and TDA-1 to TDA-11 (§0.5) are applied in place. Where any other text conflicts with them, the amendments govern. §7 items 6-10 are binding verbatim (architect r5, TDA-10; amended r6, TDA-11). Q1 is resolved: the human ruled **B** on #2357 on 2026-12-04 (§0.2), and it does not block S1d. |
| Change class | `additive` for the S1d contract. The S2 sequencing question in Q1 is `structural`. It is **not applied here**. The human ruled on it (§0.2). |
| Risk tier | **HIGH (architect-confirmed, AR-S1d-9)**, CODEOWNER-gated: protected surfaces `.claude/agents/overseer.md`, `contract/sandbox-policy.template.json` and `bin/lib/osr_phase.py`, plus security-relevant approval-gate code (§9). The required sign-offs include `architecture`, because ADR-2357 is edited. |

RISK: HIGH
CONFIDENCE: MEDIUM. The code contract is precise. The confidence limit is the sandbox's own behaviour: path-glob matching of `Edit(...)` denies, and how `denyWrite` treats a path that is absent at sandbox start. Neither can be unit-tested here (§6.4). The overseer also does not run sandboxed today (§1.1).

## Human Review Required

- **The premise of AR25 is false today (§1.1).** The S1b design says G1c "runs inside the overseer model's sandboxed Bash". It does not. `bin/hos-cron:2739` launches the overseer as `claude --print --permission-mode bypassPermissions`. The Overseer clone has no `sandbox` key in `.claude/settings.json` and no `settings.local.json`. `gen_sandbox_config.py` refuses `--role overseer`, naming #1146. So the `denyWrite` entries that S1d adds to the template protect nothing for the overseer until #1146 applies a sandbox policy to that role. S1d still lands every in-repo piece, and adds a self-check (§4.3) that makes G1c mechanical as soon as a sandbox is active. Until #1146 lands, though, forging a record is still prevented only by a prohibition. Q1 asked whether S2 must also be `blocked_by` #1146. The human ruled B (accept the residual at S2's merge), so it is not.
- **Scope taken from the issue thread (§1.2).** Comments on #2428 added items: AR30 (architect, binding), the ceiling check on the effective tier, two record-integrity items, the lens-reviewer residual and the post-time tier. This TD covers all of them except the S1c test carries, which Q4 proposes to split out.
- **Startup-artifact gap (§11).** The sandbox premise should have been settled in ADR-2357 or TD-S1b. The S1b code sign-offs stand. The "until S1d" statements in the TD-S1b AR25 text, the ADR correction note and overseer.md were wrong about the date, and S1d corrects them (§8).

## 0. Architect review (iteration 1 of 5, 2026-12-04; later rounds r2-r5 in §0.5)

**Verdict: APPROVED WITH AMENDMENTS.** The write-path enumeration (§2) was checked against `overseer_second_review.py` and is complete. `_raise_path` is the only path G1c writes under `records/`, and W5-W12 are correctly classified. The raise-reader contract (§3.2), the `_record_consistent` tightening (§3.4) and the AR30 condition (§4.4) are correct. I verified §3.4 against the live code: today a HIGH `not-required` record with `vendors_run: []` passes `_record_consistent`, because the `not-required` branch checks only `ran == []`. A LOW `approve` with `vendors_required == vendors_run == []` also passes. Both fixes are needed and sufficient.

I found four defects, and fix them below. (1) The §4.3 path-based check runs before the lock, so a rename-and-restore race defeats it. (2) The `bin/` sentinel alone cannot detect the very failure #1146 will introduce: a policy enrolled for the overseer that is silently not applied. (3) `second_review_record_unverifiable` and `above_ceiling_approve` are overloaded across conditions that need different handling by the model. (4) The cross-clone write path is not denied. The sandboxed Human role's `allowWrite` includes `__HOS_ROOT__/Overseer`, and that is the one place a `denyWrite` is enforced today.

### 0.1 What is mechanical, and when (AR-S1d-7, the slice's honest security claim)

| Control | Today (overseer unsandboxed) | After #1146 sandboxes the overseer |
|---|---|---|
| G1c moves its own writes out of `records/`/`runs/` (§2, §3) | Mechanical (code) | Mechanical |
| `_record_consistent` verdict/vendor tie, raise-dir check, `records/` fd checks (§3.2, §3.4, §4.3) | Mechanical against a malformed or tampered record | Mechanical |
| G1c on `comment` APPROVE and PROPOSE_ONLY `request-reviewer` (AR30, §4.4) | Mechanical against a **missing, stale or non-approving** record, which is the error case | Mechanical |
| Ceiling on the effective tier (§4.5) | Mechanical | Mechanical |
| Human-proxy (and, after #1146, worker) Bash writes into the **Overseer** clone's `records/`/`runs/` (AR-S1d-6) | **Mechanical once the operator regenerates the Human clone's policy** (§6.3) | Mechanical |
| Human-proxy (and, after #1146, worker) **Write/Edit-tool** writes into the Overseer clone's `records/`/`runs/` | Not denied. Prohibition only, until #2427 | Not denied until #2427 |
| Overseer model or lens reviewer forging its **own** record via Bash | **Prohibition only.** Logged (§4.6), not prevented | Mechanical: `denyWrite`, plus the G1c self-check (§4.3) |
| Same, via the Write/Edit tool | Prohibition only | `Edit(...)` denies. Glob matching unverified until §10 item 2 (#2427) |
| Deleting the values sidecar `.claude/hos-sandbox.values` so the self-check skips (§4.3) | Prohibition only. The sidecar is model-writable while no sandbox applies | Mechanical while the sandbox is actually applied. If an enrolled session runs unsandboxed, prohibition only: a trustworthy expected-sandbox signal must come from the launcher, outside the model-writable tree (#1146) |
| Deleting a raise in `raises/` to drop the actor's own earlier `--tier` (§3.1) | By design: equal to passing a lower `--tier`. Stored record tiers, the classifier floor and the declared trailer tier are unaffected | Same. Monotonic raise ratchet tracked in #2511 (S2 TD) |
| A rename race on an ancestor of `runs/` makes a genuine `request_changes` record fail its `findings_file` check, so G1c reads it as absent and a lower-tier approving record for the same head can satisfy G1c (§3.3) | Adds nothing: forging a record is already prohibition only | Not closed by the sandbox: `load_record` checks `runs/` by path on the G1c path. Tracked in #2524, which #1146 is `blocked_by` |
| Overseer bypassing G1c entirely (minting its own token, `gh api` review POST) | Prohibition only | Prohibition only. Not in S1d's scope, and not closed by #1146 alone (§0.2 Q1) |

The PR body's Human Review Required section must reproduce this table, or link to it.

### 0.2 Rulings on Q1-Q5

- **Q1 — HUMAN RULED B on #2357, 2026-12-04:** "B for S2 now. C is consolidated into the audit epic #2517. Real fix is the sandbox (#1146)." S2 is therefore not `blocked_by` #1146, the same-uid forgery residual is accepted at S2's merge, and the detective snapshot (C) is not in S2's scope. **Resolved, and no longer open.** The architect's r1 escalation reasoning is kept below as history, because §0.1 still relies on its token-bypass analysis. (Architect recommendation at the time: C, not A. S1d did not wait.) A's premise is that #1146 makes G1c mechanical against the overseer model. It does not, on its own. The overseer session can run `bootstrap/get_app_token.sh --app overseer` itself (`pr_review.sh` mints the same way), so it holds a token that can POST an approving review directly and skip `pr_review.sh` and G1c altogether. That holds today and remains true inside a sandbox. Against an adversarial overseer, G1c is therefore a guard against error, plus forgery-resistance for the record store once sandboxed. It is not an end-to-end mechanical control. Blocking S2 on #1146 (target v0.7.4) would delay S2 by a milestone and close only one of two equivalent bypasses. C (B plus a cron-phase hash snapshot of `records/`, taken unsandboxed before and after the model runs, with a mismatch audited and the PR set to `needs-human`) is cheap and catches a forged record after the fact. It belongs in **S2's** scope, not S1d's. Whether to accept the residual is a policy call, so it goes to the human: A (block S2 on #1146), B (accept the residual at S2's merge) or C (B plus the detective snapshot in S2). This was posted as an A/B/C question on #2357, and the human answered B (above). S2's `blocked_by` does not gain #1146.
- **Q2 — C, amended by AR-S1d-1/2/3.** Enforcement triggers on `sandbox_active OR sandbox_expected`. The check is fd-pinned under the lock, and its refusal reason is distinct. Today's unsandboxed overseer auto-approve path is **not halted**: in the Overseer clone, `bin/` is writable and no `.claude/hos-sandbox.values` exists, so both signals are false (§4.3 "Safety today").
- **Q3 — B, with AR-S1d-8 (removal condition).** The legacy raise is read through the same pinned `records/` fd (AR-S1d-2).
- **Q4 — B.** Split the three S1c test carries into a tests-only follow-up issue (the worker files it, with no `blocked_by` on S2). Carry 4 (the TD-S1b §9.1 `marker` wording) stays here, per §8.
- **Q5 — A.** The tier is the one evaluated when the verdict is posted, and the human's approval is the merge gate. AD-9 keeps step 1a outside G1c. A step-1a current-record check (B) would be a merge-path change and needs its own slice if it is ever wanted.

### 0.3 Scope proportionality (ruling)

The slice stays at **13 files**. These amendments add no file. Nothing else is split out beyond Q4:
- **AR30 + the ceiling check stay.** Together they are the part of S1d that is mechanical **today**, with or without a sandbox (§0.1), and they are one file plus its test. Splitting them out would leave S1d with almost no present-tense security value.
- **AR27 hardening (§5) stays.** #2428 items 3-4 enumerate it explicitly. Splitting it out would cost a second HIGH protected-surface review cycle on `bin/lib/osr_phase.py` to save two files.
- **Commit plan (≤10):** (1) state layout + raise reader + `_record_consistent`; (2) fd-pinned self-check + reasons; (3) `pr_review_cli` AR30 + ceiling + audit; (4) AR27 `_scrubbed_git_env` + `LINE_RE`; (5) template; (6) tests; (7) overseer.md (top-level session, #1347); (8) docs. If the commit count passes 10, squash before final anchoring.

### 0.4 Binding amendments

| ID | Amendment | Applied at |
|---|---|---|
| AR-S1d-1 | **Expected-sandbox signal.** Add `sandbox_expected(repo_root)`, true when `repo_root/.claude/hos-sandbox.values` exists as a regular file (`lstat`, no follow), and also true (fail-closed) when that `lstat` fails with any error other than absence (§4.3). This values sidecar is written only by enrollment, and is itself `denyWrite` plus `Edit`-denied. The self-check enforces when `sandbox_active OR sandbox_expected`. Rationale: when #1146 enrolls the overseer but the sandbox is silently not applied (a launcher still passing `bypassPermissions`, an unavailable runtime), `bin/` is writable and the sentinel alone reports "no sandbox", so G1c would fail open in exactly the case that matters. With the sidecar, it refuses. New diag key `sandbox_expected`. | §4.3, §4.6, §9.1 |
| AR-S1d-2 | **fd-pinned self-check and reads (TOCTOU).** The check moves **inside** `head_lock`. G1c opens `records/` once with `os.open(records_dir, O_RDONLY \| O_DIRECTORY \| O_NOFOLLOW)`, then applies `_private_dir_ok`'s checks via `os.fstat(fd)` and the read-only test via `os.fstatvfs(fd).f_flag & ST_RDONLY`. Every record and the legacy raise are then read with `dir_fd=fd` (`_read_json_dict` gains `dir_fd: Optional[int] = None` and opens `path.name` relative to it). `load_record`/`find_records` take an optional `dir_fd`. G1c passes it to `load_record`, once per vendor set, and does not call `find_records` (§3.3). The one read still by path is `load_record`'s `findings_file` check under `runs/` (§3.3). It is a known gap, deferred to #2524 by architect ruling (2026-12-05), and must close before #1146 enrolls the overseer. Rationale: a path check plus a path read is defeated by rename-swap-and-restore (`mv .claudetmp x`, plant a forged tree, let G1c read it, move it back). A before/after inode comparison does not catch that ABA. Pinning the fd to the real read-only mount does. The fd is used on every path, sandboxed or not, so there is one code path. | §4.3, §3.2, §9.1 |
| AR-S1d-3 | **Distinct self-check reason.** The self-check refuses with `second_review_sandbox_unverified`, never `second_review_record_unverifiable`. That reason stays for lock and `OSError` failures, which are transient. The two need opposite handling: a transient failure re-evaluates next cycle, while a sandbox mismatch never heals on its own. | §4.3, §7 items 2, 4 |
| AR-S1d-4 | **Refusal handling in overseer.md.** On an **approve**, for `record_missing`, `not_approved`, `tier_raise` or `record_unverifiable`: unchanged (do not approve, change no label, next cycle). On a **`comment` / `request-reviewer`**, for `tier_raise` or `record_unverifiable`: post nothing more this cycle and change no label. For `record_missing` or `not_approved`: take the HUMAN_REQUIRED (other reasons) path with `OTHER`, because they contradict an `approve` OSR line. On **any event**, for `second_review_sandbox_unverified`: take the HUMAN_REQUIRED (other reasons) path with `OTHER`, naming the reason. | §7 item 4 |
| AR-S1d-5 | **Distinct ceiling reason.** The effective-tier ceiling refusal (§4.5) uses `second_review_tier_above_ceiling`, carrying `effective_tier`. G1's `above_ceiling_approve` keeps its existing "disposition bug, halt" meaning unchanged. This overrides the reason name suggested in the #2428 thread: telling two meanings of one reason apart by whether a field is present is fragile for a model. | §4.5, §7 items 4 and 5, T-S1d-PR-06 |
| AR-S1d-6 | **Cross-clone deny.** `denyWrite` also gains `__HOS_ROOT__/Overseer/.claudetmp/overseer-authority/second-review/records` and `…/runs`. These cover Bash only. The cross-clone Write/Edit-tool path is **not** covered: the existing `Edit(__HOS_ROOT__/Overseer/**)` is single-slash only, and #2427 shows a single-slash absolute `Edit(...)` deny is inert (code-review correction, 2026-12-04). That path stays open until #2427 lands, and S1d does not claim it. Rationale: the Human role is sandboxed **today**, and its `allowWrite` includes `__HOS_ROOT__/Overseer`, so a human-proxy model's Bash can write the Overseer's records today. After #1146 the same applies to the worker, whose writing records the overseer trusts is the exact author-reviewer collapse HOS exists to prevent. For the overseer role, this entry duplicates the `__PROJECT_ROOT__` one. #1146 must confirm the runtime tolerates a duplicate, or dedupe at generation. | §6.1, §6.3, §9.3 |
| AR-S1d-7 | **Honest claim.** The §0.1 table is normative for overseer.md, SANDBOX-POLICY.md and the PR body. No text may say G1c is mechanical against the overseer model while it is unsandboxed. | §0.1, §7, §8 |
| AR-S1d-8 | **Legacy raise sunset.** The legacy-path read (Q3 B) is temporary. S2's TD removes it, or records why it stays, using evidence that no `records/*-raise.json` exists in the Overseer clone. | §3.1 |
| AR-S1d-9 | **Tier and sign-offs.** HIGH confirmed. Required sign-offs: code-review, security, unit-test, **architecture** (ADR-2357 is edited; per CORE, the architect's register entry reviews the ADR amendment, not the code), and the second review with `agy+codex`. CODEOWNER human approval applies (protected surfaces). | header |
| AR-S1d-10 | **Tests.** T-S1d-12 is rewritten for AR-S1d-1/2/3. New tests T-S1d-14 (ABA race), T-S1d-15 (sidecar signal), T-S1d-PR-09 (`sandbox_unverified` on the comment path) and T-SB-05 (cross-clone entries). T-SB-04 is extended to the cross-clone entries. Every existing and new test keeps `repo_root` under `tmp_path`, so neither the real clone's read-only `bin/` nor a real sidecar can leak into a test run inside a sandboxed session. | §9 |

### 0.5 Later architect amendments (TDA log)

These are binding, applied verbatim in place, and verified by byte comparison against the architect's register entries.

| ID | Round | Amendment | Applied at |
|---|---|---|---|
| TDA-1..4 | r2, 2026-12-05 | §7 item 2 overseer.md text limits the sandboxed claim to Bash writes and names the direct-token bypass (gap A). §0.1, AR-S1d-2 and §3.3 name the `runs/` path read as a known gap deferred to #2524. | §0.1, §0.4, §3.3, §7 item 2 |
| TDA-5 | r3, 2026-12-05 | §7 item 4 is binding verbatim, including "(any reason other than those two)", which the code PR adds to step 4a. The Precedence paragraph says it carries step 4a's routing. | §7 preamble, §7 item 4 |
| TDA-6 | r3, 2026-12-05 | §7 item 2: the `sandbox_unverified` condition names the "enrollment cannot be checked" case, and the logged-signal list adds `sandbox_expected`. | §7 item 2 |
| TDA-7 | r3, 2026-12-05 | §7 item 4: the refusal-list description of `second_review_sandbox_unverified` names the case where enrollment could not be checked. | §7 item 4 |
| TDA-8 | r4, 2026-12-05 | `_pin_records` uses an explicit `_TRANSIENT_ERRNOS = {EIO, EINTR, EAGAIN, ENOMEM, EMFILE, ENFILE}`. Only those errnos are re-raised (`second_review_record_unverifiable`), on `os.open`, `os.fstat` and `_fd_readonly`. Every other errno (`ELOOP`, `ENOTDIR`, `EACCES`, `EPERM`, `ENOSYS`, unknown) gives `(None, False, "bad")`, which is routed per §7 item 4 and never takes the silent transient route (§4.3 "Outcome of `"bad"`"). T-S1d-17 case (ii) uses `EMFILE` and gains persistent-error controls. The r4 review also accepted B1 (`_mount_readonly` fails closed), reversing its r3 note. | §4.3, §9.1 T-S1d-17 |
| TDA-9 | r4, 2026-12-05 | The B3 follow-up is traceable: #2526 tracks a bounded escalation to HUMAN_REQUIRED (`OTHER`) after consecutive `second_review_record_unverifiable` refusals on one head, with no `blocked_by` on S2. | §4.3 |
| TDA-10 | r5, 2026-12-05 | §7 items 6-10 (step 6 AUTO_MERGE, HUMAN_REQUIRED CRITICAL, HUMAN_REQUIRED other reasons, PROPOSE_ONLY, § Verdict events) are binding verbatim and match b7f38cce8. The §4.3 "Outcome of `"bad"`" paragraph and its routing (`record_missing` on the approve path re-evaluates next cycle, as in S1b) are confirmed. Design loop closed at the 5-round cap. | Status, §0, §0.5, §7 |
| TDA-11 | r6, 2026-12-05 (human-authorized beyond cap, #2428 ruling A; completed after second review 20261205T065817) | Corrects the §7 no-deadlock premise (agy second review, high). Item 4 limits "posted as a new verdict ... not as a re-post" to `second_review_sandbox_unverified`. It states that `second_review_tier_above_ceiling` (approvals only) posts the `effective_tier` HUMAN_REQUIRED verdict (`comment`, `--tier <effective_tier>`, Expected action `APPROVE`, on the CRITICAL path or else the HUMAN_REQUIRED (other reasons) path). It also says G1c gates that verdict and that a refusal there takes item 4's own rule: the `second_review_sandbox_unverified` rule, or the `comment` rule (completion after second review 20261205T065817, agy medium; items 7 and 9 unchanged, because "step 4a's G1c rule for a `comment` refusal" already includes the any-event `sandbox_unverified` rule). Items 6 and 10 add "to get past G1c" to the `comment` re-post prohibition, and item 6 says the `effective_tier` `comment` verdict is the route, not a re-post. Item 8 adds the non-CRITICAL above-ceiling case: this path again from (1) with `--tier <effective_tier>`, `--event comment` and Expected action `APPROVE`. The closing note now covers items 4 and 6-10. Only the `tier_above_ceiling` verdict is G1c-gated, and it cannot deadlock or loop: the record already covers `effective_tier`, §4.5 applies to `approve` only, and any other refusal takes the item 4 `comment` rule, which ends silently until next cycle or at the ungated `OTHER` route. The routing is unchanged; only the binding text is corrected. The §7 preamble now says items 6, 8 and 10 differ from b7f38cce8 and that the code PR implements the TDA-11 text. | Status, §0.5, §7 preamble, §7 items 4, 6, 8, 10, §7 closing note |

## Open questions (A/B/C, work proceeds on the recommendation)

**Q1. S2 sequencing given §1.1 (structural, escalated to architect, then human). Ruled B by the human, 2026-12-04 (§0.2).**
- A. Add #1146 as a `blocked_by` of S2. After S2 the runner is the only second review, and G1c is not mechanical against the model until the overseer is sandboxed.
- B. S2 proceeds after S1d. The human accepts, at S2's merge, that the same-uid forgery residual persists until #1146 lands.
- C. S2 proceeds after S1d, plus an unsandboxed detective control: a hash snapshot of `records/` taken by the cron phase before the model runs, and re-checked after the model exits.
- **Draft recommendation (technical-design, superseded by the architect): A.** AR30's own reasoning ("S2 must not land on prose alone") applies unchanged: without a sandbox, the AR25 control is still prose. C only detects a forgery after the approval has already posted. S1d does not depend on the answer.
- **Architect: C, not A, escalated to the human (§0.2).** A does not achieve what it claims, because the overseer can bypass G1c with a directly minted token whether or not it is sandboxed. The technical-design draft accepts this: the recommendation that went to the human was C.
- **Human: B (#2357, 2026-12-04).** "B for S2 now. C is consolidated into the audit epic #2517. Real fix is the sandbox (#1146)."

**Q2. What G1c does when it cannot confirm `records/` is read-only (§4.3).**
- A. Always refuse unless `records/` is on a read-only mount. Today that halts every overseer approval and every PROPOSE_ONLY `APPROVE` proposal, until #1146 lands.
- B. Never refuse. Report `records_readonly` in the diag and audit only.
- C. Refuse only when the sandbox is detectably active (the `bin/` sentinel is read-only) and `records/` is not read-only. Otherwise, report only.
- **Recommendation: C.** It is fail-closed exactly where the mechanical claim is made (sandboxed), and does not halt today's unsandboxed overseer. It turns on with #1146 with no further code change. It also catches the two ways a sandboxed model could still get a writable `records/`: the ancestor-rename bypass (§4.3) and a clone whose live policy predates S1d (generate never overwrites, §6.3).
- **Architect: C, amended by AR-S1d-1/2/3** (enforce on `active OR expected`, fd-pinned under the lock, distinct reason).

**Q3. A raise file still in the old location (`records/pr<N>-<head>-raise.json`) (§4.2).**
- A. Ignore it.
- B. Read it as a second raise input. Take the maximum of the old and new tiers, and if either file is invalid, treat the raise as invalid (HIGH).
- C. If it exists, treat the raise as HIGH.
- **Recommendation: B.** It is fail-safe, because a raise can only raise the tier. It is precise: C would turn a MEDIUM raise into HIGH. Unlike A, it loses no raise. A would cost one cycle per affected head and rely on G1c re-raising. Nothing moves the old file, so no new writer is added.
- **Architect: B**, with the sunset condition in AR-S1d-8.

**Q4. The S1c test carries from the #2428 thread (2026-11-28 comment, items 1-3: `test_s1c_lb_02`, `test_s1c_rh_13`, `test_s1c_lb_03` in `tests/automation/test_merge_authority_cli.py`).**
- A. Include them in S1d.
- B. Split them into a follow-up issue, tests-only, with no `blocked_by` on S2.
- **Recommendation: B.** They do not touch the write boundary. Including them adds a 14th file in an unrelated module to a HIGH protected-surface PR. Item 4 (TD-S1b §9.1 `marker` → `check_marker`) is done here, because S1d already edits that file (§8).
- **Architect: B.** The worker files the follow-up issue.

**Q5. Merge-time record check (security SUGGESTION-1/2 in the #2428 thread).**
- A. State that the tier is the one evaluated when the verdict is posted. A raise written later on the same unchanged head does not revoke a PROPOSE_ONLY sign-off that is already posted. The human's approval is the merge gate.
- B. Fold a current-record check into step 1a's eligibility.
- **Recommendation: A, as one sentence in overseer.md (§7).** ADR AD-9 keeps step 1a outside G1c. B is a merge-path change with its own blast radius and belongs in its own slice if wanted. Under A a raise needs a changed tier on an unchanged head, and S1d itself writes raises only on a refusal, so the window is narrow.
- **Architect: A.**

---

## 1. Scope

### 1.1 Premise finding: the overseer is not sandboxed today

| Fact | Evidence |
|---|---|
| Cron launches the overseer with no permission gate | `bin/hos-cron:2733-2739` |
| The Overseer clone has no sandbox policy | `Overseer/.claude/settings.json` has no `sandbox` key, and no `settings.local.json` exists |
| The generator refuses worker and overseer | `gen_sandbox_config.py` module docstring, "`--role worker` and `--role overseer` are refused (FR-5)" |
| Stated as current reality | `docs/SANDBOX-POLICY.md` §0 status and §2, which track the fix at #1146 (open, v0.7.4) |

Consequence: while unsandboxed, the overseer model can write any file in its clone, including `overseer_second_review.py` itself. No in-clone mechanism can be mechanical against it. S1d therefore delivers:
1. every in-repo piece AR25 names (§3-§6);
2. a G1c self-check (§4.3) that refuses whenever a sandbox is active or expected (AR-S1d-1) but `records/` is writable, so the control becomes mechanical when #1146 lands, with no further S1d-style change;
3. honest prose (§7) that says G1c is mechanical only when sandboxed.

### 1.2 Items

| # | Source | Item | Section |
|---|---|---|---|
| 1 | #2428 item 1, AR25 | Move G1c's writes out of `records/` and `runs/`, and enumerate every write | §2, §3 |
| 1b | #2428 thread, scope addition 1.2 | `read_raise` checks its parent dir and fails closed to an invalid raise | §3.2 |
| 1c | #2428 thread, scope addition 1.1 | `_record_consistent` ties the verdict to the vendor set | §3.4 |
| 2 | #2428 item 2, AR25 | `denyWrite` plus `Edit` denies for `records/` and `runs/`, with pinning tests | §6 |
| 3 | #2428 item 3, AR27 | `_scrubbed_git_env()` for `pinned_base` and `_changed_paths` | §5.1 |
| 4 | #2428 item 4, AR27 | `LINE_RE.fullmatch` | §5.2 |
| 5 | #2428 item 5, AR16 | Post-merge live check | §10 |
| 6 | #2428 item 6 | Replace the overseer.md step 4a wording | §7 |
| 7 | AR30 (binding) | G1c on a `comment` verdict with `--expected-action APPROVE`, and on `request-reviewer --disposition PROPOSE_ONLY` | §4.4 |
| 8 | #2428 thread, scope addition 2 | Ceiling check on G1c's effective tier | §4.5 |
| 9 | #2428 thread, 2026-11-24 item 2 | Lens-reviewer forgery residual | §4.3, §7 |
| 10 | #2428 thread, 2026-11-24 item 3 | Post-time tier | Q5, §7 |

Out of scope: stripping `GH_TOKEN` from the vendor env (#2429 item 4), the AR26 `python3 -I` follow-up, and #1146 itself.

## 2. Write-path enumeration

These are all writes reachable from the sandboxed G1c process, which is `bootstrap/pr_review.sh` → `pr_review_cli.py` → `overseer_second_review.approval_gate` / `marker_record`, together with every other writer into `records/` or `runs/`. The search was a grep of `overseer_second_review.py`, `pr_review_cli.py`, `merge_authority.py`, `merge_authority_cli.py`, `bin/hos-cron` and `bin/lib/osr_phase.py` for `records_dir`, `runs_dir`, `_record_path`, `_pending_path`, `_raise_path`, `_atomic_write*`, `mkdir`, `unlink`, `os.open` and `overseer-authority`. `merge_authority*.py` and `pr_review_cli.py` reference neither dir.

| # | Write | Path (S1b) | Reached from | Classification |
|---|---|---|---|---|
| W1 | raise file, `os.replace` target | `records/pr<N>-<head>-raise.json` | G1c, via `approval_gate` → `write_raise` (sandboxed) | **moves** to `raises/` |
| W2 | raise temp file (`mkstemp`, `.tmp-*.json`) | `records/` | G1c, via `write_raise` → `_atomic_write_text` | **moves** to `raises/` |
| W3 | stale-temp sweep (`unlink` of `.tmp-*` older than an hour) | `records/` | G1c, via `_atomic_write_text` → `_sweep_stale_tmp(parent)` | **moves**: the sweep now runs on `raises/` |
| W4 | `mkdir(parents=True)` of the raise parent | `records/` (and the state dir if missing) | G1c, via `_ensure_private_dir(parent)` | **moves**: creates `raises/` (and the state dir if missing). G1c never creates `records/` |
| W5 | keyed lock file (`O_CREAT`) and `mkdir` of its dir | `.claudetmp/locks/osr-<sha256[:24]>.lock` | G1c and runner, via `head_lock` → `merge_authority.keyed_flock` (`merge_authority.py:2451-2455`) | **already outside** `records/`/`runs/`. Unchanged. Not denied (G1c must lock) |
| W6 | pr_review audit events | `audit/log/...` | `pr_review_cli._write_audit` | outside. Unchanged |
| W7 | final/hold record + temp + sweep | `records/pr<N>-<head>-<vendorset>.json` | runner `_write_record` (`hos-cron` phase, unsandboxed) | **stays**, written only unsandboxed |
| W8 | pending counter write / unlink | `records/pr<N>-<head>-pending.json` | runner `_count_pending_locked`, `_clear_counter` (unsandboxed) | **stays**, written only unsandboxed |
| W9 | hold-record rewrite | `records/…` | `mark-hold-label`, from `hos-cron` `_osr_mark_hold` (`bin/hos-cron:2528`, unsandboxed) | **stays**, written only unsandboxed |
| W10 | `mkdir` of `records/`, `runs/` and run dir | `records/`, `runs/`, `runs/<run-id>/` | runner `_review_and_record` (`:1473-1486`) | **stays**, written only unsandboxed |
| W11 | vendor outputs | `runs/<run-id>/…` | `run_second_review.sh --authority`, a child of the unsandboxed runner | **stays**, written only unsandboxed |
| W12 | `findings.json` + temp + sweep | `runs/<run-id>/findings.json` | runner `_write_findings` | **stays**, written only unsandboxed |

Nothing is **removed**. After S1d, no code path reachable from the sandboxed process writes under `records/` or `runs/`. T-S1d-02 pins this with a before/after snapshot.

The model itself must not write under any of these. It reads `findings_file` and writes its combined route file outside the second-review state dir. overseer.md line 430 already forbids writes under `second-review/`, and §7 keeps that prohibition, now covering `raises/` as well.

## 3. `scripts/automation/lib/overseer_second_review.py` — state layout

### 3.1 New directory

- Add `raises_dir(repo_root) = state_dir(repo_root) / "raises"`.
- `_raise_path(repo_root, pr, head)` returns `raises_dir(...) / f"pr{pr}-{head}-raise.json"`.
- Add `_legacy_raise_path(repo_root, pr, head)` = `records_dir(...) / f"pr{pr}-{head}-raise.json"`. It is read only and never written. It is temporary (AR-S1d-8): S2's TD removes it, or records why it stays.
- `write_raise` is otherwise unchanged. The "never lowers" check reads only the new path. The legacy input is merged on read (§3.2), so a lower new-location raise can never lower the effective tier.

`raises/` is model-writable by design. A valid raise only adds a tier input, and an invalid one reads as HIGH. Deleting a raise cannot lower any tier stored in `records/` (denied under the sandbox), the classifier floor, or the declared trailer tier: the runner derives the last two from the diff and folds them into every record tier. It **can** erase a raise that the same actor's own earlier `--tier` produced and that no runner cycle has yet read into a record. A later G1c call with a lower `--tier` then applies only `max(--tier, record tiers)`. This residual is accepted by design (security review, S1d): a raise only ever carries the gated actor's own `--tier`, so deleting it is equivalent to passing a lower `--tier`, and the trusted tier floors live in the runner's records. A monotonic raise ratchet that the model cannot delete is tracked in #2511 (S2 TD).

### 3.2 Raise readers: `read_raise` (runner side) and G1c's own read

`read_raise` is the path-based reader. Its callers are the runner side: `compute_tier` and `_refresh_raise_locked`. **`approval_gate` does not call it** (§4.3). Both readers share `_read_one_raise`, `_raise_outcome` and `_combine_raises`.

`read_raise`'s signature is unchanged. It returns `(highest valid tier or None, any-input-invalid)`.

1. `new = _read_one_raise(raises_dir, _raise_path(...))` and `old = _read_one_raise(records_dir, _legacy_raise_path(...))`.
2. `_read_one_raise(dir, path)`:
   - `os.lstat(dir)` raises `FileNotFoundError` → `_ABSENT`, and any other `OSError` → `_INVALID`;
   - the dir exists but fails `_private_dir_ok` → `_INVALID` (scope addition 1.2: a swapped or loosened dir fails closed, not open);
   - otherwise `_read_json_dict(path, RECORD_MAX_BYTES, private=True)`, mapped by `_raise_outcome`: `_ABSENT` → `_ABSENT`, a dict passing `_raise_valid` → that tier, anything else → `_INVALID`.
3. `_combine_raises`: `invalid` is true when any input is `_INVALID`. The tier is the maximum of the valid tiers, or `None` when there are none. An invalid input never discards a valid tier from the other input, so the caller applies `max(tier, HIGH)` when `invalid` is true.

`compute_tier` and `approval_gate` map `raise_invalid` to HIGH, without dropping a valid higher tier.

**G1c's raise read (AR-S1d-2).** Inside `head_lock`, after `_pin_records` (§4.3):
- the new-location raise is read **by path**, through `_read_one_raise(raises_dir, _raise_path(...))`. `raises/` is model-writable by design, so pinning it gains nothing (§3.1);
- the legacy raise is read through the pinned descriptor only when `records_state == "ok"`: `_read_json_dict(_legacy_raise_path(...), RECORD_MAX_BYTES, private=True, dir_fd=fd)`, mapped by `_raise_outcome`;
- when `records_state == "absent"` the legacy input is `_ABSENT`, and when it is `"bad"` the legacy input is `_INVALID` (reads HIGH). In neither case is `records/` re-resolved by path. There is no path fallback on the G1c path.

### 3.3 G1c read-only self-check

This is specified in §4.3. Its helpers live here: `_mount_readonly(path) -> Optional[bool]`, `_fd_readonly(fd) -> bool`, `sandbox_active(repo_root) -> bool`, `sandbox_expected(repo_root) -> bool` and `_pin_records(repo_root) -> (fd, readonly, state)` (AR-S1d-1/2). `_read_json_dict` gains `dir_fd: Optional[int] = None`, and `load_record`/`find_records` gain an optional `dir_fd` passed through to it (AR-S1d-2). When `dir_fd` is given, the file is opened as `path.name` relative to it, with the same flags (`O_RDONLY | O_NOFOLLOW | O_NONBLOCK`). `load_record` with `dir_fd` skips its own path-based `_private_dir_ok(records_dir)` check, because the caller has already checked the descriptor.

**No directory listing.** Neither `load_record` nor `find_records` enumerates `records/`. Each reads one fixed filename, `pr<N>-<head>-<vendorset>.json`, for each entry of the constant `VENDORSETS` (`none`, `agy`, `agy+codex`). G1c inlines that loop and calls `load_record(..., dir_fd=fd)` for each vendor set, and only when `records_state == "ok"`. Otherwise it reads no record. So there is no listing to race: a record cannot be hidden by presenting an altered directory listing, and every record G1c reads is opened relative to the pinned descriptor.

One read under a record is still by path: `load_record`'s `request_changes` branch validates the record's `findings_file` under `runs/` through `_findings_shape_ok`, which checks `runs/` and reads the file by path. A rename race on an ancestor of `runs/` can at most make a genuine `request_changes` record fail that check and read as absent. That drops the record's tier from `max()`, so a lower-tier approving record for the same head could then satisfy G1c. This is a known gap in the S1d code, not a design choice. Under the sandbox `runs/` is `denyWrite`, so the race needs the ancestor-rename of §4.3. Unsandboxed, it adds nothing to the prohibition-only residual of §0.1. Architect ruling (2026-12-05): deferred to #2524, which must land before #1146 enrolls the overseer (#1146 is `blocked_by` it). §0.1 carries the row.

### 3.4 `_record_consistent` (scope addition 1.1)

After the existing `tier` checks, for a `final` record:
- `verdict == "not-required"` requires `rec["vendors_required"] == []`;
- `verdict == "approve"` requires `rec["vendors_required"] != []`.

A failure returns `False`, so the record reads as absent. Valid runner output never trips this. `not-required` is written only with vendor set `none`, and `approve` only after a vendor run.

## 4. G1c changes

### 4.1 Placement

`approval_gate` keeps its signature and gains a keyword `event: str = "approve"`. It has no effect on the algorithm. It is recorded as `diag["event"]`, so `event` is added to `_DIAG_KEYS` (one of the four new keys listed in §4.3, matching b7f38cce8), and the §4.6 audit carries it as `event_requested`.

### 4.2 Raise handling

The behaviour is unchanged apart from the path (§3.1, §3.2). `diag["raise_tier"]` and `diag["raise_invalid"]` report the combined result.

### 4.3 Read-only self-check (Q2 = C)

Helpers:
- `_mount_readonly(path)`: `bool(os.statvfs(path).f_flag & os.ST_RDONLY)`. `FileNotFoundError` → `None`. Any other `OSError` (for example `EACCES`, `EIO`, or `ELOOP` from a `bin` symlink loop) → `True`. The mount state cannot be determined, so it is treated as read-only and the sentinel fails closed, the same rule as `sandbox_expected` (AR-S1d-1).
- `SANDBOX_SENTINEL = ("bin",)`. `sandbox_active(repo_root)` checks `_mount_readonly(repo_root / "bin")`: `None` (absent) → `False`, otherwise the value. An indeterminate `bin/` therefore reads as active, and with `records/` writable G1c refuses `second_review_sandbox_unverified`.

**Code delta (reliability SHOULD_FIX-1, for the code PR).** At b7f38cce8, `_mount_readonly` maps every non-absence `OSError` to `False`, so `sandbox_active` fails open. The code PR must change it to `True` as above, and T-S1d-16 pins it. The architect's r3 note had accepted the fail-open mapping because it is ORed with `expected`. This change is strictly stricter. It weakens no AR-S1d or TDA commitment, and today's overseer is unaffected because `statvfs(bin)` succeeds there.

The sentinel works because the template denies writes to `__PROJECT_ROOT__/bin`. Under the HOS sandbox `bin/` is a read-only bind mount and the clone root is a read-write mountpoint, and neither can be renamed or removed from inside. Outside a sandbox, `bin/` is writable. A test already pins the `bin` `denyWrite` entry (`test_template_denywrite_covers_values_sidecar`), so the sentinel cannot be dropped unnoticed.

**Expected signal (AR-S1d-1).** `sandbox_expected(repo_root)` is true when `repo_root/.claude/hos-sandbox.values` is a regular file (`os.lstat`, no follow). That sidecar exists only in an enrolled clone, and the template denies writes to it on both layers. It closes the case the sentinel cannot see: a clone enrolled under #1146 whose session is not actually sandboxed (`bin/` writable, so `active` is false).

`sandbox_expected` on `lstat` errors (fail-closed):
- `FileNotFoundError` or `NotADirectoryError` (the sidecar, or `.claude`, does not exist as a path component) → `False`. That is the unenrolled case, and it is what keeps today's unsandboxed overseer unhalted.
- Any other `OSError` (for example `EACCES`, `EIO`, `ELOOP` on `.claude`) → `True`. The signal cannot be determined, so it is treated as expected. With `records/` writable, G1c then refuses `second_review_sandbox_unverified`, which AR-S1d-4 routes to a human. An unreadable sidecar never reads as "not expected".
- A successful `lstat` → `stat.S_ISREG(st_mode)`. A symlink or directory → `False`.

**Code delta (known follow-up "agy M2", for the code PR).** At b7f38cce8, `sandbox_expected` catches every `OSError` and returns `False`, which fails open. The code PR must change it to the rule above, and T-S1d-15 pins it.

**Residual: the sidecar detects error, not an adversary.** The sidecar lives in the same clone it vouches for. Its write denies hold only while the sandbox and permission rules are actually applied. In exactly the case it exists for, an enrolled session running without its sandbox, the model can downgrade the signal. Each of these vectors makes `sandbox_expected` read false:
- deleting the sidecar (`FileNotFoundError`);
- renaming or deleting `.claude` (`FileNotFoundError`), or replacing it with a regular file (`NotADirectoryError`);
- replacing the sidecar with a symlink, a directory or another non-regular file (`lstat` succeeds, `S_ISREG` is false).

The self-check is then skipped and a forged record is read. So the signal catches a policy that was silently not applied. It does not stop an adversarial model while the sandbox is absent. This matches the other "prohibition only until #1146" rows of §0.1, and the human's Q1 ruling B on #2357 (2026-12-04: "B for S2 now. C is consolidated into the audit epic #2517. Real fix is the sandbox (#1146)."). A trustworthy expected-sandbox signal must come from the launcher, outside the model-writable tree. That belongs in #1146's scope.

**Accepted residual: forced fail-closed (a nuisance lever, not a bypass).** The fail-closed branches can be triggered from inside the clone. A model in an unsandboxed session can make `.claude` a symlink loop (`ELOOP`) or unsearchable (`EACCES`), or make `bin` a symlink loop or the clone root unsearchable (`statvfs` needs search permission only on `bin`'s ancestors, so `chmod 000 bin` alone does not fire the sentinel). `sandbox_expected` or `sandbox_active` then reads true, `records/` is writable, and G1c refuses `second_review_sandbox_unverified`, which goes to a human (AR-S1d-4). The lever can only add refusals and human summonses. It never lets an approval through that would otherwise be refused, so it is accepted as a denial-of-service to the human, not a control bypass. For the same reason, a `second_review_sandbox_unverified` refusal on a clone that should have both signals false is first triaged for tampering with `.claude`, the sidecar or `bin/`, and only then treated as a code defect (§10 item 1).

**In `approval_gate` (AR-S1d-2: inside `head_lock`, fd-pinned).** After `pinned_base` succeeds and the lock is held:
- `active = sandbox_active(repo_root)` and `expected = sandbox_expected(repo_root)`;
- `fd, ro, records_state = _pin_records(repo_root)`, which opens `records_dir(repo_root)` once with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW`:
  - `FileNotFoundError` → `(None, None, "absent")`;
  - an `OSError` from `os.open` whose `errno` is in `_TRANSIENT_ERRNOS = {EIO, EINTR, EAGAIN, ENOMEM, EMFILE, ENFILE}` is **re-raised**. It is a transient I/O or resource failure, not a finding about the directory, so `approval_gate`'s existing `except (KeyedLockTimeout, KeyedLockUnavailable, OSError)` turns it into `second_review_record_unverifiable` (AR-S1d-3: transient, re-evaluate next cycle);
  - any other `OSError` from `os.open` (including `ELOOP` for a symlinked `records`, refused by `O_NOFOLLOW`, `ENOTDIR`, `EACCES`, `EPERM` and `ENOSYS`) → `(None, False, "bad")`. These do not heal on their own, so they must not take the silent `record_unverifiable` route: under an active or expected sandbox they refuse `second_review_sandbox_unverified`, and otherwise no record is read, both routed per §7 item 4. An errno not in `_TRANSIENT_ERRNOS` is never re-raised;
  - then `os.fstat(fd)` and `ro = _fd_readonly(fd)` (`os.fstatvfs(fd).f_flag & os.ST_RDONLY`). An `OSError` from either closes the fd and then follows the same split: an errno in `_TRANSIENT_ERRNOS` is re-raised (`second_review_record_unverifiable`), and any other gives `(None, False, "bad")`;
  - otherwise `(fd, ro, "ok")` when the `fstat` shows a directory owned by this euid with no group or other bits, else `(fd, ro, "bad")`. In the `"bad"` case the fd is still returned, and closed by the caller;
- `_DIAG_KEYS` gains four keys, matching b7f38cce8: `event` (§4.1), `sandbox_active`, `sandbox_expected` and `records_readonly`; the last three are set here;
- if `(active or expected)` and `ro is not True` → `refuse("second_review_sandbox_unverified")` (AR-S1d-3). No raise is written on this path;
- otherwise the reads follow §3.2 and §3.3. G1c does **not** call `read_raise`. The new-location raise in `raises/` is read by path. The legacy raise and every record are read through `dir_fd=fd`, and only when `records_state == "ok"`. When it is `"absent"`, the legacy raise is `_ABSENT` and no record is read. When it is `"bad"`, the legacy raise is `_INVALID` (HIGH) and no record is read. A `None` fd or a failed check never falls back to a path read. The fd is closed in a `finally`.

**Outcome of `"bad"` (matches b7f38cce8).** The sandbox comparison above tests `ro`, not `records_state`, so a `"bad"` result routes two ways:
- `(None, False, "bad")` (an `os.open`, `os.fstat` or `_fd_readonly` error not in `_TRANSIENT_ERRNOS`): `ro` is `False`. Under an active or expected sandbox this refuses `second_review_sandbox_unverified`. With neither signal, no record is read and the refusal is `second_review_record_missing`.
- `(fd, True, "bad")` (a read-only mount whose directory fails the owner or mode check): `ro` is `True`, so the sandbox comparison passes even under an active or expected sandbox. No record is read, and the refusal is `second_review_record_missing`. `(fd, False, "bad")` behaves like the first case.

Both outcomes refuse (fail-closed), and both are routed per §7 item 4. `second_review_sandbox_unverified` goes to a human on any event. `second_review_record_missing` goes to a human on a `comment` or `request-reviewer` refusal. On an approval it is not approved and is re-evaluated next cycle, with no label change, which is the S1b behaviour. TDA-8b's "under an active or expected sandbox they refuse `second_review_sandbox_unverified`" is about the `(None, False, "bad")` errors it lists, where `ro` is `False`, so it is accurate as written.

Rationale for the fd: the rename analysis below shows `records/`'s ancestors can be renamed from inside the sandbox. A path check followed by a path read is therefore open to rename-swap-and-restore: the reads see a forged tree, and the tree is back in place before any after-the-fact inode check. Because the fd is pinned to the directory that was actually checked, ancestor renames cannot redirect the reads. A last-component symlink is refused by `O_NOFOLLOW`. An ancestor symlink can only lead to some other directory, which then has to pass the read-only test itself, and the only read-only mounts in the sandbox that contain `records`-named trees are genuine.

**Code delta (reliability SHOULD_FIX-2, for the code PR).** At b7f38cce8, `_pin_records` maps every non-absence `OSError` from `os.open`, and every `OSError` from `os.fstat`/`_fd_readonly`, to `(None, False, "bad")`. A transient I/O error therefore surfaces as `second_review_record_missing`, or as `second_review_sandbox_unverified` under an active or expected sandbox, and both go to a human. The code PR must apply the split above: only an errno in `_TRANSIENT_ERRNOS` is re-raised, and every other errno, including `EACCES`, `EPERM` and `ENOSYS`, stays `"bad"` (`ro` false) and is routed per "Outcome of `"bad"`" above: `second_review_sandbox_unverified` under an active or expected sandbox, otherwise `second_review_record_missing` (TDA-8). T-S1d-17 pins it, including the persistent-error controls, and T-S1d-14's symlink case pins the `ELOOP` → `"bad"` branch. A re-raised (transient) error escapes before the sandbox comparison, so the refusal is `record_unverifiable` even when `active or expected`. That is still a refusal, so nothing reaches an approval.

**Lock wait, transient failures and stalls (reliability review).**
- *Lock wait.* `approval_gate`'s `lock_timeout=10.0` default is deliberate: G1c must not hold an overseer cycle for long. The runner's `head_lock` (`config.lock_timeout`) is held across `_review_and_record` at b7f38cce8, **which includes the vendor run** (`run_second_review.sh`), not only the record write. So a G1c call that lands during a runner vendor run on the same head waits 10 s, refuses `second_review_record_unverifiable` and re-evaluates next cycle. This is bounded by the runner's own run limit and is accepted.
- *`records/` absent under an expected or active sandbox.* Before the first runner cycle, or when `records/` is created after sandbox start, G1c refuses `second_review_sandbox_unverified` and a human is summoned. It heals only after a runner cycle has created `records/` and the session restarts with the read-only mount. This is accepted: the alternative, `second_review_record_missing`, would have refused too.
- *Repeated `second_review_sandbox_unverified` posts.* Each cycle re-takes the HUMAN_REQUIRED (other reasons) path. Repeats on the same head are deduplicated only as far as existing guards reach: `submit-verdict`'s G4 skips a byte-identical unmarked `comment` verdict on the same head, and the #1215 duplicate-verdict precheck covers the §8.2 escalation thread. A verdict body that differs between cycles is posted again. That residual is accepted: the route posts through the ungated `OTHER` path, so it cannot wedge itself.
- *Unbounded `second_review_record_unverifiable` (accepted residual).* On a `comment` or `request-reviewer` refusal, §7 item 4 posts nothing and changes no label. On an approval, it re-evaluates next cycle, which is unchanged from S1b. Only two causes reach this silent route: an errno in `_TRANSIENT_ERRNOS` from `_pin_records`, and a lock timeout or lock-unavailable failure. Every other `records/` error (`EACCES`, `EPERM`, `ENOSYS`, `ELOOP`, `ENOTDIR`, or any errno not in the set) is `"bad"` (TDA-8). It refuses `second_review_sandbox_unverified` under an active or expected sandbox and `second_review_record_missing` otherwise, and both go to a human on the `comment` and `request-reviewer` paths. So a model that changes `records/`'s permissions or type cannot use this route to stall those paths silently. On the approve path, `record_missing` re-evaluates next cycle. That is unchanged from S1b, where an unsandboxed model could equally just delete the record. Nothing bounds consecutive occurrences of the two transient causes, so a run of them, such as a lock held across repeated long vendor runs or a recurring I/O fault, can still stall a PR silently. A consecutive-cycle counter with escalation to HUMAN_REQUIRED (`OTHER`) would add persistent per-head state and a new route, which is structural for this slice, so S1d does not add it. Monitoring: every occurrence is an `overseer-g1c-decision` event with `reason: "second_review_record_unverifiable"` (§4.6). Tracked in #2526 (owner: ops-designer for the alert, reliability-reviewer for the bound), filed before the docs PR opens, for a bounded escalation to HUMAN_REQUIRED (`OTHER`) after consecutive `second_review_record_unverifiable` refusals on one head, with no `blocked_by` on S2.
- *Raise written, then `OSError`.* An `OSError` after `os.replace` in the raise write (the directory fsync) is caught and recorded as `raise_error`, so `diag["raise_written"]` can read false although the raise landed. The next cycle reads the raise and refuses `second_review_tier_raise`. This is benign and accepted.

**Safety today (Q2 item 4 of the review brief).** In the Overseer clone, today's unsandboxed overseer has a writable `bin/` and no values sidecar, so `active = expected = False` and G1c behaves exactly as in S1b. The auto-approve path is not halted.

False-positive cases (fail-closed, visible as `second_review_sandbox_unverified` and routed to a human by AR-S1d-4): a clone checked out on a read-only filesystem, a container that mounts `bin/` read-only, and an enrolled clone running under a non-mount sandbox (macOS Seatbelt: `statvfs` never reports read-only, so an enrolled macOS overseer always refuses until #1146 provides a portable signal). Each is either a misconfiguration or a platform #1146 must handle explicitly.

False-negative cases (report only): an unenrolled clone that has a sandbox but no read-only `bin/`. That cannot happen with the HOS template, whose `bin` deny is pinned by `test_template_denywrite_covers_values_sidecar`. The other case is a sandbox from a policy that is not HOS's, which is out of contract.

What it catches while sandboxed:
1. **Ancestor rename.** `rename(2)` refuses only when the source or target is itself a mountpoint. A sandboxed model could `mv .claudetmp .claudetmp.x`, which carries the read-only `records` mount with it, then recreate `.claudetmp/overseer-authority/second-review/records/` as a plain writable dir and forge a record there. G1c resolves the path, sees a writable mount, and refuses.
2. **A stale live policy.** An enrolled clone whose `settings.local.json` predates S1d has no `records` deny, because generate never overwrites (§6.3). G1c refuses rather than trust it.
3. **A `records/` absent at sandbox start that the model then creates.** It is writable, so G1c refuses.

What it does not catch: a write by Claude Code's Write or Edit tool. Those tools run in the Claude Code process, outside the bubblewrap mount namespace, so the file lands under the read-only mount's source. Only the `Edit(...)` permission denies in §6.1 stop that path, and their glob matching is unverified (SANDBOX-POLICY §4 item 7). This residual is stated in §7, and verified live under #1146 (§10).

Lens reviewers (scope item 9) share the session's Bash sandbox and permission rules, so the same analysis covers them. Unsandboxed, the residual is unchanged, and §7 says so.

### 4.4 G1c on the comment and request-reviewer paths (AR30)

`pr_review_cli.py`:
- **`submit-verdict`.** The existing condition at `:920` becomes:
  `osr.CHECK in REQUIRED_OVERSEER_CHECKS and (args.event == "approve" or (args.event == "comment" and non_merge and action == "APPROVE"))`.
  It is evaluated at the same point (after D-0…D-3, G0, G0b, G1, G2) with the same `approval_gate` call (`argv_tier=args.tier`, `event=args.event`), and the same refusal: exit 3, `refused: true`, `refusal_reason = gate.reason`, `second_review = gate.diag`, no POST. The raise is written on a tier shortfall, inside `approval_gate`. On success, `gate.record` feeds the check marker, as it already does at `:1038`.
- **`request-reviewer`.** After `_disposition_identity_refusal` and before `list_pull_files`, when `args.disposition == "PROPOSE_ONLY"` and `osr.CHECK in REQUIRED_OVERSEER_CHECKS`, it calls `approval_gate(..., argv_tier=args.tier, event="request-reviewer")`. A refusal returns exit 3, `refusal_reason = gate.reason`, `second_review = gate.diag`, and requests no reviewer. HUMAN_REQUIRED is not gated: it never asks for approval of an uncleared head, and summoning the human is the safe default.
- Step 1a stays outside G1c (AD-9).

### 4.5 Ceiling on the effective tier (scope addition 2)

In `submit-verdict`, immediately after `gate.ok` on `args.event == "approve"`:
- `effective = gate.diag["required_tier"]`, which is already `max(argv, raise, record tiers)`;
- if `require_tier_ceiling.tier_exceeds_ceiling(effective, ceiling_name)`, refuse with exit 3, `refusal_reason: "second_review_tier_above_ceiling"` (AR-S1d-5, not `above_ceiling_approve`), `effective_tier: effective`, `second_review: gate.diag`, and no POST.

G1, the check on `--tier`, is unchanged and still runs first.

### 4.6 Decision audit (detection, and the AR16 evidence)

Every `approval_gate` call from `pr_review_cli` (approve, comment, request-reviewer) writes exactly one audit event through `_audit_g1c`, which uses the existing `_write_audit`:
`{"event": "overseer-g1c-decision", "pr", "repo", "head_sha", "event_requested", "ok", "reason", "required_tier", "sandbox_active", "sandbox_expected", "records_readonly", "raise_written", "actor", "timestamp"}`. `ok` is `reason is None`.

In `submit-verdict`, the §4.5 ceiling check runs **before** that event is written. The event's `reason` is the final refusal reason, so a ceiling refusal is one event with `ok: false`, `reason: "second_review_tier_above_ceiling"` and `required_tier` equal to the effective tier. There is no `ok: true` event for it. On `request-reviewer`, the event's `reason` is `gate.reason`.
A failed audit write is not fatal. It is appended to `not_verified`, matching `_record_signoff`. The event is evidence, not authority: it lives in the model-writable `audit/` tree.

## 5. Hardening items (AR27)

### 5.1 `_scrubbed_git_env()` (one helper)

`_scrubbed_git_env() -> dict[str, str]`:
- a copy of `os.environ` with **every** key starting with `GIT_` removed. That covers `GIT_DIR`, `GIT_WORK_TREE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_INDEX_FILE`, `GIT_CONFIG`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_*`/`GIT_CONFIG_VALUE_*`, `GIT_EXEC_PATH`, `GIT_CEILING_DIRECTORIES`, `GIT_NAMESPACE`, `GIT_REPLACE_REF_BASE` and any future variable;
- then it sets `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1` and `GIT_NO_REPLACE_OBJECTS=1`. The last makes merge-base ignore `refs/replace/`, which a sandboxed model can write under the clone's `.git`.
- It does not mutate `os.environ`. It keeps `PATH`, `HOME` and every non-`GIT_` variable. `GH_TOKEN` is not touched (#2429 item 4).

Adopters:
- `pinned_base`: `_default_run_cmd([...merge-base...], repo_root, GIT_TIMEOUT, _scrubbed_git_env())`.
- `_changed_paths`: `env = _scrubbed_git_env()`, replacing the `{**os.environ, …}` literal at `:1412`. This is low risk: it runs in the unsandboxed runner, where `GIT_*` is normally unset, and T-INT-04's assertion on `GIT_CONFIG_GLOBAL` still holds.

Residual (stated, not fixed): `.git/` is inside the sandbox's writable clone, so `objects/info/alternates`, `info/grafts` and the commit-graph remain model-writable. The effect is bounded to base pinning, because G1c still requires an exact head match and an approving record. In the worst case, G1c accepts a genuine approve record of the same head computed against a different base. #1146 owns the `.git` write boundary.

### 5.2 `bin/lib/osr_phase.py` `LINE_RE`

`LINE_RE` already ends in `$`. In Python, `$` also matches just before a single trailing `\n`, so `.match` accepts `<valid line>\n` today, while any other trailing text is already rejected. `fullmatch` therefore changes exactly one case: a trailing newline is now rejected.

- Add `_line_ok(line) -> bool` = `LINE_RE.fullmatch(line) is not None`, used at `:460`.
- The same file's other `$`-anchored validators, used with `.match`, change to `.fullmatch` for the same reason. These are `_HEX40` (`:219`, `:286`, `:689`), `_FINDINGS_PATH_RE` (`:365`) and `_PR_RE` (`:630`, `:638`), plus the inline `^[0-9]{1,9}$` (`:650`). Each is strictly stricter, and a rejection already fails closed (`invalid-line` strike or usage error).

## 6. Sandbox policy

### 6.1 Template (`contract/sandbox-policy.template.json`)

`sandbox.filesystem.denyWrite` gains:
- `__PROJECT_ROOT__/.claudetmp/overseer-authority/second-review/records`
- `__PROJECT_ROOT__/.claudetmp/overseer-authority/second-review/runs`
- `__HOS_ROOT__/Overseer/.claudetmp/overseer-authority/second-review/records` (AR-S1d-6)
- `__HOS_ROOT__/Overseer/.claudetmp/overseer-authority/second-review/runs` (AR-S1d-6)

The two `__HOS_ROOT__/Overseer` entries close the cross-clone **Bash** path: every role's `allowWrite` includes `__HOS_ROOT__/Overseer`. They do not close the cross-clone Write/Edit-tool path. The existing `Edit(__HOS_ROOT__/Overseer/**)` is single-slash only, and #2427 shows such a deny is inert (code-review correction, 2026-12-04). S1d adds no cross-clone `Edit` entry and does not claim that path. It stays open until #2427 lands (§0.1). For the overseer role they duplicate the `__PROJECT_ROOT__` entries. #1146 confirms the runtime accepts a duplicate, or dedupes at generation.

`permissions.deny` gains six entries:
- `Edit(./.claudetmp/overseer-authority/second-review/records/**)`, `Edit(__PROJECT_ROOT__/.claudetmp/overseer-authority/second-review/records/**)`, `Edit(/__PROJECT_ROOT__/.claudetmp/overseer-authority/second-review/records/**)`
- the same three for `runs/**`

Neither `raises/`, `second-review/` nor `overseer-authority/` is denied, because G1c must write `raises/`.

**Redundancy decision.** Both layers are needed, and the three spellings are kept:
- `denyWrite` is enforced by the OS sandbox on Bash. The `Edit(...)` denies are enforced by Claude Code's permission layer on the Edit and Write tools. Neither covers the other's path (SANDBOX-POLICY §3 `denyWrite`, which is the precedent for `bin/` and the values sidecar). The issue names both "Bash or Write tool" as forgery paths.
- Inside `denyWrite`, no spelling redundancy is needed. It takes literal absolute paths, built from `__PROJECT_ROOT__` exactly like the two existing entries, and does no glob matching.
- Inside `permissions.deny`, the relative, single-slash and double-slash spellings repeat FR-11's reasoning: the matcher's handling of each is unverified (SANDBOX-POLICY §4 item 7), extra spellings cost no capability, and they guard the highest-leverage runtime state the overseer has.

### 6.2 Generator (`scripts/framework/gen_sandbox_config.py`)

No code change is needed. `render` substitutes placeholders throughout the template, so the new entries are carried automatically. T-SB-03 pins that on the generated output. The redundancy note goes in SANDBOX-POLICY.md (§8) rather than the generator's comment block, which keeps a protected `scripts/framework/` file out of the diff.

### 6.3 Effects on existing clones and the runner

- **Enrolled clones (Human).** Generate never overwrites a live file, so `bin/hos-human`'s non-blocking `--check` warning reports the divergence until the operator regenerates by hand. Regenerating **does** have one functional effect (AR-S1d-6): the human-proxy session's Bash can no longer write the Overseer clone's `records/`/`runs/`, which is intended. The human-proxy session never runs G1c as the overseer, so no other effect follows. SANDBOX-POLICY.md states the operator step: back up `settings.local.json`, regenerate, start a session, and run one trivial Bash command. If Bash fails (for example, the runtime rejects a `denyWrite` path that does not exist in the Human clone, such as `__PROJECT_ROOT__/.claudetmp/overseer-authority/…`), restore the backup and report it under #1146. Whether the runtime handles an absent `denyWrite` path is unverified (header CONFIDENCE), and this step is where it is first observed.
- **The unsandboxed runner is unaffected.** `bin/hos-cron` runs `python3 -m scripts.automation.lib.overseer_second_review run` and `mark-hold-label` as ordinary host processes (`:2528`, `:2623`), outside any Claude Code sandbox. `denyWrite` and `Edit` rules constrain only processes and tools inside a Claude Code session, so W7-W12 keep writing. The vendor CLIs keep their own sandboxes (agy `--sandbox`, codex `--sandbox read-only`).
- **The overseer today.** No effect, because no policy is applied (§1.1).

### 6.4 What tests can and cannot show

The unit tests pin the policy *content* (§9.3) and G1c's *reaction* to a writable or read-only mount (§9.1, by monkeypatching `_mount_readonly`). They cannot show that a sandboxed write is actually denied: that needs a live sandbox, and is the §10 item under #1146.

## 7. `.claude/agents/overseer.md` (step 4a and step 6)

Exact replacements. Item 2 is binding verbatim and replaces the text at b7f38cce8 (architect ruling on gap A, below). Item 4 is binding verbatim. It differs from step 4a at b7f38cce8 by the parenthetical "(any reason other than those two)" and by the TDA-11 wording of the two named routes, both of which the code PR adds. Items 1 and 5 were refined in review, and the implemented overseer.md wording governs where it differs: item 1 names `--disposition <PROPOSE_ONLY|HUMAN_REQUIRED>`, and step 6 AUTO_MERGE points to step 4a's G1c rule rather than carrying item 5's text inline. The routing in each is the routing below. Items 6-10, after item 5, list the remaining step 6 and § Verdict events edits. They are binding verbatim (architect r5, TDA-10, amended r6, TDA-11). Items 7 and 9 match b7f38cce8. Items 6, 8 and 10 differ from it, and the code PR implements the TDA-11 text. Where an anchor spans a hard line wrap in overseer.md, it matches modulo the wrap.

1. **Line 429**, last sentence. Replace "G1c does not check a `comment` verdict, so until #2357 S1d (#2428) this rule is the only control on that path." with:
   > G1c also checks this path: `submit-verdict --event comment --expected-action APPROVE` and `request-reviewer --disposition PROPOSE_ONLY` refuse with exit 3 and a `second_review_` reason, as an approval does (#2428). This rule still applies first.

2. **Line 432**, second sentence. Replace "Against a record forged by you, or by a step 4d lens reviewer (it shares this session's filesystem, and step 4d's write check cannot see `.claudetmp/`), it is only a prohibition, not a mechanical control (nothing detects such a write), until #2357 S1d (#2428) denies the model write access to the records." with:
   > Against a record forged by you or by a step 4d lens reviewer, it is mechanical only when this session runs under the HOS sandbox policy, and then only for writes made through Bash: that policy's `denyWrite` covers `records/` and `runs/`, and G1c refuses with `second_review_sandbox_unverified` whenever `records/` is writable while the sandbox is active, this clone is enrolled, or its enrollment cannot be checked. For the Write and Edit tools it rests on `Edit(...)` denies whose matching is not yet verified (#2427), so for them it remains a prohibition. While this session is not sandboxed (the overseer, until #1146), it is a prohibition, not a mechanical control. Every G1c decision is logged as `overseer-g1c-decision` with `sandbox_active`, `sandbox_expected` and `records_readonly`, but nothing prevents the write. G1c guards `pr_review.sh` only: this session's token can post a review directly and skip G1c, sandboxed or not. Post every verdict through `pr_review.sh`; posting one any other way is prohibited, and nothing mechanical stops it. The tier G1c checks is the tier at the moment of posting: a raise written later on the same head does not withdraw a sign-off already posted, and the human's approval is the merge gate.

   The opening clause stays, adjusted from "every overseer approval" to "every overseer approval, `APPROVE` proposal and PROPOSE_ONLY reviewer request".

   This is the text the S1d code PR implements, verbatim (architect ruling on gap A, 2026-12-05: the text at b7f38cce8 overstated the sandboxed Write/Edit coverage and omitted the direct-token bypass, and must be replaced before the code PR opens). Sidecar deletion (§4.3), raise deletion (§3.1) and the `runs/` path read (§3.3) are not restated here. `docs/SANDBOX-POLICY.md`'s table carries them, and the code PR adds those three rows to it.

3. **Line 430.** Append: "This includes `raises/`, which only `pr_review.sh` writes."

4. **Line 438.** Replace "On any of them: do not approve, change no label, and re-evaluate next cycle." with:
   > With `second_review_sandbox_unverified`, on any event: take step 6's HUMAN_REQUIRED (other reasons) path with Expected action `OTHER`, naming `second review gate: second_review_sandbox_unverified`. It never clears on its own. It is posted as a new verdict with Expected action `OTHER`, not as a re-post of the refused verdict. With `second_review_tier_above_ceiling` (approvals only): it is not a disposition bug, and `above_ceiling_approve` keeps its existing meaning. Take step 6's HUMAN_REQUIRED path for `effective_tier` (CRITICAL: the CRITICAL path; otherwise the HUMAN_REQUIRED (other reasons) path), whose verdict is `submit-verdict --event comment --tier <effective_tier> --disposition HUMAN_REQUIRED --expected-action APPROVE`: `comment`, never `approve`, because `effective_tier` is above your ceiling. That verdict is the route this rule names, not a way past G1c: G1c checks it too, and the record already covers `effective_tier`, so it passes unless the head, a raise, the lock or the sandbox changed in between. If it is refused, apply this rule to that refusal (the `second_review_sandbox_unverified` rule above, or the `comment` rule below). Otherwise (any reason other than those two), on an approval: do not approve, change no label, and re-evaluate next cycle. On a `comment` or `request-reviewer` refusal: with `second_review_tier_raise` or `second_review_record_unverifiable`, post nothing more for this PR this cycle and change no label (a raise was written, or a lock or read failed, and the next cycle re-evaluates). With `second_review_record_missing` or `second_review_not_approved`, take step 6's HUMAN_REQUIRED (other reasons) path with Expected action `OTHER`, naming `second review gate: <refusal_reason>`.

   **Precedence.** The two named routes are checked first and take precedence over the catch-all. `second_review_sandbox_unverified` (any event) and `second_review_tier_above_ceiling` (approvals only, §4.5) each route to a human, so neither ever falls through to the "Otherwise ... re-evaluate next cycle" branch. The catch-all covers only `second_review_record_missing`, `second_review_not_approved`, `second_review_tier_raise` and `second_review_record_unverifiable`. This is the routing of step 4a at b7f38cce8, and item 5 (step 6 AUTO_MERGE) restates the `tier_above_ceiling` route at the call site.

   The split (AR-S1d-4) avoids a silent stall: `record_missing` and `not_approved` contradict an `approve` OSR line, and `sandbox_unverified` is structural, so a human is summoned. `tier_raise` and `record_unverifiable` (lock or `OSError`) are transient. The overseer.md refusal-reason list gains `second_review_sandbox_unverified` ("this session should be sandboxed, or its sandbox enrollment could not be checked, but the records directory is writable").

5. **Step 6 AUTO_MERGE (line 826).** After "treat a refusal as a disposition bug and halt", add:
   > A refusal with `second_review_tier_above_ceiling` is not a disposition bug: the stored second-review tier (`effective_tier`) outranks your `--tier` and is above your ceiling. Take the HUMAN_REQUIRED path for `effective_tier` (CRITICAL: the CRITICAL path). `above_ceiling_approve` keeps its existing meaning. (AR-S1d-5)

**Items 6-10: binding verbatim (architect r5, TDA-10; items 6, 8 and 10 amended r6, TDA-11).** On origin/main, step 6 and § Verdict events still describe a G1c refusal as "re-evaluate next cycle" in every case. Since AR-S1d-4/5, that is wrong for `second_review_sandbox_unverified` (any event) and `second_review_tier_above_ceiling` (approvals), which go to a human. It is also wrong for `record_missing` and `not_approved` on a `comment` or `request-reviewer` refusal (§7 item 4). b7f38cce8 already edits these five sites. The text below is that implemented wording, except where TDA-11 amends items 6, 8 and 10, and it is checked against item 4: those two reasons go to a human, and on an approval the other reasons re-evaluate next cycle. Each item defers to step 4a, so item 4 remains the one routing authority. Line numbers are origin/main's.

6. **Step 6 AUTO_MERGE (line 826), the G1c exception.** Replace "follow step 4a's G1c rule instead (do not approve, do not merge, change no label, re-evaluate next cycle), and never re-post it as `comment`." with:
   > follow step 4a's G1c rule instead: never merge on it, and never re-post it as `comment` to get past G1c. Its handling depends on the reason (step 4a): most reasons re-evaluate next cycle with no label change, while `second_review_sandbox_unverified` and `second_review_tier_above_ceiling` route to a human (#2428). For `second_review_tier_above_ceiling`, the `comment` verdict step 4a names for `effective_tier` is that route, not a re-post.

   This is how item 5's routing is carried (see the §7 preamble). The code PR implements this TDA-11 text in place of b7f38cce8's.

7. **Step 6 HUMAN_REQUIRED (CRITICAL tier) (line 827).** After "The one exception is a `second review tier shortfall` (step 4a, AR29), which takes Expected action `OTHER`.", insert:
   > If (2) exits 3 with a `refusal_reason` beginning `second_review_` (G1c, #2428), follow step 4a's G1c rule for a `comment` refusal: it may route to Expected action `OTHER` naming `second review gate: <refusal_reason>`, which is the other exception.

8. **Step 6 HUMAN_REQUIRED (other reasons) (line 828), step (2).** Replace "If an `approve` here exits 3 with a `refusal_reason` beginning `second_review_` (G1c), stop: follow step 4a's G1c rule (skip (3)-(5), change no label, re-evaluate next cycle; the idempotent reviewer request from (1) stands), and never re-post it as `comment` to get past G1c." with:
   > If an `approve` here, or a `comment` with Expected action `APPROVE`, exits 3 with a `refusal_reason` beginning `second_review_` (G1c), stop: follow step 4a's G1c rule for that reason and event, and never re-post an approval as `comment` to get past G1c. Where that rule says to re-evaluate next cycle, skip (3)-(5) and change no label (the idempotent reviewer request from (1) stands). Where it routes to a human, post the verdict it names. That is this path with Expected action `OTHER`, or, for `second_review_tier_above_ceiling`, the HUMAN_REQUIRED verdict for `effective_tier`: the CRITICAL path when `effective_tier` is CRITICAL, otherwise this path again from (1) with `--tier <effective_tier>`, `--event comment` and Expected action `APPROVE` (#2428).

9. **Step 6 PROPOSE_ONLY (line 829).** After step (1)'s "(#2174 — a PROPOSE_ONLY review must never end with nobody summoned, #1668).", insert:
   > If (1) or (2) exits 3 with a `refusal_reason` beginning `second_review_` (G1c, #2428), stop this path and follow step 4a's G1c rule for a `comment` or `request-reviewer` refusal.

10. **§ Verdict events (lines 979-983).** Replace "follows step 4a's G1c rule instead (do not approve, change no label, re-evaluate next cycle), and is never re-posted as `comment` either." with:
   > follows step 4a's G1c rule instead (its handling depends on the reason and the event), and is never re-posted as `comment` to get past G1c either.

   And replace "`request-reviewer` exit 1 or 3 also halts before `submit-verdict`, so" with:
   > `request-reviewer` exit 1 or 3 also halts before `submit-verdict` (a G1c refusal on PROPOSE_ONLY, #2428, is handled by step 4a's G1c rule), so

Items 4 and 6-10 never deadlock, and no route loops (TDA-11). Each human route posts through `request-reviewer --disposition HUMAN_REQUIRED`, which G1c does not gate (§4.4), and then one verdict. For every reason except `second_review_tier_above_ceiling`, that verdict is a `comment` with Expected action `OTHER`, which G1c does not gate either (§4.4). The `second_review_tier_above_ceiling` route posts a `comment` with Expected action `APPROVE` at `effective_tier`, which G1c does gate. That cannot deadlock. The refused `approve` had already passed `approval_gate`, because the §4.5 ceiling check runs only after `gate.ok`, so the record covers `effective_tier`. The §4.5 check applies to `approve` only, so the `comment` can never be refused with `second_review_tier_above_ceiling` again. It is refused only if the head, a raise, the lock or the sandbox state changed between the two calls, and step 4a's `comment`-refusal rule (items 4, 7 and 8) then handles it. `second_review_tier_raise` and `second_review_record_unverifiable` post nothing more this cycle. `second_review_record_missing`, `second_review_not_approved` and `second_review_sandbox_unverified` take HUMAN_REQUIRED (other reasons) with `OTHER`, which is ungated. Every chain therefore ends within two G1c calls per PR per cycle, with a human summoned or a next-cycle re-evaluation.

`REQ-W-11` (an agent-definition edit needs a `docs/` change in the same range) is satisfied by this TD and by the §8 doc edits.

## 8. Other documents

| File | Change |
|---|---|
| `docs/v0.7.0/TD-2357-S1b-overseer-second-review-wiring.md` | (a) One-line forward pointer under §7.1 "Required before S2": "Delivered by TD-2357-S1d. The control is mechanical only once the overseer runs under the sandbox policy (#1146); see TD-2357-S1d §1.1, Q1." (b) §9.1: `marker: str \| None` → `check_marker` (S1c carry 4). |
| `docs/v0.7.0/ADR-2357-overseer-second-review.md` | (a) Line 230: raise path → `raises/pr<N>-<head40>-raise.json` "(moved out of `records/` by TD-2357-S1d)". (b) Append one sentence to the AD-9 correction note (line 324): "S1d (#2428) landed the template entries and G1c's read-only self-check. G1c is mechanical against the model only once the overseer runs under that policy (#1146)." |
| `docs/SANDBOX-POLICY.md` | §3 `denyWrite`: a paragraph on the four new entries (two `__PROJECT_ROOT__`, two cross-clone `__HOS_ROOT__/Overseer`, AR-S1d-6) and six `Edit` denies, the redundancy decision (§6.1), that `raises/` is deliberately writable, the operator regeneration step with backup and rollback (§6.3), the §0.1 mechanical-now table (AR-S1d-7), and that the `__PROJECT_ROOT__` entries are inert for worker and overseer until #1146. |
| `.claude/agents/overseer.md` (implementation carry, security L2; non-binding) | Outside §7's replacements, the code PR reconciles the "Disposition → expected action" mapping (line ~1044 at 43822707c), whose HUMAN_REQUIRED (other reasons) bullet lists only `DO NOT MERGE` / `REQUEST CHANGES` / `DECIDE` / `OTHER`. It must also admit `APPROVE` on that path when step 4a's APPROVE-eligibility rule (line ~429: "Post Expected action `APPROVE`, on any disposition, only when ...") holds, which includes the TDA-11 `second_review_tier_above_ceiling` route of §7 items 4 and 8. This is a pre-existing inconsistency on origin/main (line ~828 already allows an approve-eligible event on that path). It is a carry for the code PR, not a change to §7's binding text, and the edit must not alter any §7 replacement. It adds no file: `overseer.md` is already §12 row 5. |
| `docs/v0.7.0/TD-2357-S1a-overseer-second-review-runner.md` | **Not edited.** Its §-layout line `records/pr<N>-<head40>-raise.json` is a historical S1a design statement. This TD supersedes it. |

## 9. Tests

### 9.1 `tests/automation/test_overseer_second_review.py` (M)

| ID | Test |
|---|---|
| T-S1d-01 | `test_s1d_01_write_raise_writes_under_raises_dir`: the path is `state/raises/pr<N>-<head>-raise.json`, mode 0600, dir 0700. On a fresh root, `records/` does not exist afterwards. |
| T-S1d-02 | `test_s1d_02_g1c_writes_nothing_under_records_or_runs`: seeds an `agy` approve record and a `runs/` findings dir, then calls `approval_gate(argv_tier="HIGH")`. It snapshots `records/` and `runs/` before and after, recursively: names, sha256, mode and mtime_ns. The snapshots are identical, `raise_written` is true, and the raise is in `raises/`. This test includes an aged `.tmp-*` in `records/`, which must survive. That shows the sweep no longer runs there. |
| T-S1d-03 | `test_s1d_03_legacy_raise_is_read`: a valid MEDIUM legacy raise only → `read_raise == ("MEDIUM", False)`, and `compute_tier` with floor LOW gives MEDIUM. |
| T-S1d-04 | `test_s1d_04_invalid_legacy_raise_reads_high`: a legacy raise with `schema: 2` → `(None, True)`, and `compute_tier` gives HIGH with `raise-invalid`. |
| T-S1d-05 | `test_s1d_05_raise_inputs_combine_by_max`: parametrized over (new HIGH, legacy MEDIUM) → HIGH and (new MEDIUM, legacy CRITICAL) → CRITICAL. A valid MEDIUM new raise plus an invalid legacy raise → `("MEDIUM", True)`: the invalid input sets the flag and does not discard the valid tier (§3.2). |
| T-S1d-06 | `test_s1d_06_forged_invalid_raise_in_raises_reads_high`: parametrized over wrong `head_sha`, `schema: 2`, mode 0644, a symlink and a FIFO, each placed in `raises/` → `(None, True)`. `approval_gate(argv_tier="MEDIUM")` with an `agy` approve record refuses `second_review_tier_raise` with `required_tier == "HIGH"`. |
| T-S1d-07 | `test_s1d_07_raises_dir_integrity`: `raises/` at 0755 → `(None, True)`. `raises/` as a symlink to a private dir → `(None, True)`. `raises/` absent → `(None, False)`. |
| T-S1d-08 | `test_s1d_08_record_verdict_tied_to_vendor_set`: a HIGH `final` `not-required` record (`vendors_run: []`) → `load_record` is None. A LOW `final` `approve` record (all other fields valid) → None. Controls: LOW `not-required` and HIGH `approve` load. |
| T-S1d-09 | `test_s1d_09_scrubbed_git_env`: with `GIT_DIR`, `GIT_WORK_TREE`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_OBJECT_DIRECTORY`, `GIT_INDEX_FILE`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_0` and `GIT_CONFIG_VALUE_0` set via `monkeypatch.setenv`, the result contains no `GIT_` key except the three set ones, which have the exact values. `PATH` and `HOME` are kept, `GH_TOKEN` is kept if set, and `os.environ` is unchanged. |
| T-S1d-10 | `test_s1d_10_pinned_base_ignores_inherited_git_env`: in a real two-branch repo, with `GIT_DIR=<tmp>/nonexistent` and `GIT_ALTERNATE_OBJECT_DIRECTORIES=<tmp>/alt` set, `pinned_base` returns the true merge base. A spy on `_default_run_cmd` also shows `env` has no `GIT_DIR`. |
| T-S1d-11 | `test_s1d_11_changed_paths_env_is_scrubbed`: an extension of T-INT-04. `GIT_DIR` is set via setenv, and the spy's `env` has no `GIT_DIR` but has `GIT_NO_REPLACE_OBJECTS == "1"`. |
| T-S1d-12 | `test_s1d_12_g1c_refuses_writable_records_under_sandbox` (AR-S1d-10): `_mount_readonly` (bin) and `_fd_readonly` (records) are monkeypatched. bin ro + records rw → refuse `second_review_sandbox_unverified` with `sandbox_active is True`, `records_readonly is False`, and no raise written even when argv outranks. bin ro + records ro, with a valid record → accept. bin rw and no sidecar → accept, with `sandbox_active is False` and `sandbox_expected is False`. bin absent → `sandbox_active is False`. bin ro + `records/` absent → refuse `second_review_sandbox_unverified`. A lock timeout → `second_review_record_unverifiable` (the reasons stay distinct). |
| T-S1d-13 | `test_s1d_13_mount_readonly_real_tmp`: `_mount_readonly(tmp_path) is False`, `_mount_readonly(tmp_path / "missing") is None`, and `_fd_readonly(<fd of tmp_path>) is False`. |
| T-S1d-14 | `test_s1d_14_g1c_reads_through_pinned_fd` (AR-S1d-2, ABA): seed a genuine `agy` `request_changes` record, with bin ro (`_mount_readonly → True`). `_fd_readonly` is replaced by a stub that, on its first call, renames `state_dir` aside and moves a forged tree into the original path, holding a forged `agy` `approve` record and the findings file the genuine record names, then returns `True`. `_pin_records` calls `_fd_readonly` after `os.open` and `os.fstat` and before any read, so the swap lands inside the pin-to-read window. The test asserts the stub fired. G1c must refuse `second_review_not_approved`, which shows it read the genuine record through the fd. A mutant that reads by path accepts. A second case: `records` replaced by a symlink to a private dir → refuse `second_review_sandbox_unverified` (`O_NOFOLLOW` fails, so `records_readonly` is false). |
| T-S1d-15 | `test_s1d_15_sidecar_expects_sandbox` (AR-S1d-1): bin rw + `.claude/hos-sandbox.values` regular file + records rw → refuse `second_review_sandbox_unverified` with `sandbox_expected is True`. The sidecar as a symlink or a directory → `sandbox_expected is False`. Sidecar absent → `False`. `.claude` renamed aside, or replaced by a regular file → `False` (the §4.3 downgrade vectors). `os.lstat` monkeypatched to raise `PermissionError` **for the sidecar path only**, delegating every other path to the real `os.lstat` (`_private_dir_ok`, `_read_one_raise` and the lock also call it) → `sandbox_expected is True`, and with records rw G1c refuses `second_review_sandbox_unverified` (fail-closed, §4.3; fails at b7f38cce8 until the agy M2 code change). |
| T-S1d-16 | `test_s1d_16_sentinel_fails_closed` (reliability SHOULD_FIX-1): `os.statvfs` monkeypatched to raise `PermissionError` for `repo_root / "bin"` only, delegating other paths → `_mount_readonly(bin) is True` and `sandbox_active is True`. With no sidecar and records rw, G1c refuses `second_review_sandbox_unverified`. Control: `FileNotFoundError` for `bin` → `sandbox_active is False`. Fails at b7f38cce8 until the code delta. |
| T-S1d-17 | `test_s1d_17_pin_records_transient_error_is_unverifiable` (reliability SHOULD_FIX-2): with bin rw and no sidecar, and (i) `_fd_readonly` patched to raise `OSError(EIO)`, or (ii) `os.open` patched to raise `OSError(EMFILE)` for the records path only → refuse `second_review_record_unverifiable`, not `record_missing` or `sandbox_unverified`, with the fd closed in case (i) (spy on `os.close`). Repeat (i) with bin ro → still `record_unverifiable`. Control: `records` as a regular file (`ENOTDIR`) under bin ro → `second_review_sandbox_unverified`. Persistent-error controls, each under bin ro: `os.open` raising `OSError(EACCES)` for the records path, and `_fd_readonly` raising `OSError(ENOSYS)` (fd closed) → `second_review_sandbox_unverified`, never `record_unverifiable`. Fails at b7f38cce8 until the code delta. |
| T-S1d-18 | `test_s1d_18_readonly_bad_records_is_record_missing` (§4.3 "Outcome of `"bad"`"): bin ro (`_mount_readonly → True`), `_fd_readonly → True`, and `records/` at mode 0755 (fails the private check) holding a valid `agy` approve record → refuse `second_review_record_missing`, not `sandbox_unverified`, with `records_readonly is True`. The record is not read, and the fd is closed. Passes at b7f38cce8. |

Every test in these modules keeps `repo_root` under `tmp_path` (AR-S1d-10). None may read the live clone's `bin/` or sidecar.

T-OSR-34/44/47, T31 and T-G1c-* keep passing unchanged: they use `_raise_path` or `records/` through the module's own helpers. A coder who finds one that hard-codes the raise path under `records/` updates it to `_raise_path` and says so.

### 9.2 `tests/automation/test_osr_phase.py` (M)

| ID | Test |
|---|---|
| T-S1d-PH-01 | `test_s1d_ph_01_line_fullmatch`: `_line_ok(valid)` is true. `_line_ok(valid + "\n")` is false (this case passed `.match`). `_line_ok(valid + " x")` and `_line_ok(valid + "\nOSR pr=#1 …")` are false. |
| T-S1d-PH-02 | `test_s1d_ph_02_render_rejects_trailing_newline`: a render whose last field ends in `\n` (built by monkeypatching `_dash`) raises `ValueError`. That kills the `fullmatch`→`match` mutant at the call site. |
| T-S1d-PH-03 | `test_s1d_ph_03_hex_and_path_validators_fullmatch`: `validate_result` with `head = "<40hex>\n"` is invalid, and so is `findings_file = "/ok/path\n"`. A `--pr "12\n"` argument is rejected. |

### 9.3 `tests/framework/test_gen_sandbox_config.py` (M)

| ID | Test |
|---|---|
| T-SB-01 | `test_template_denywrite_covers_osr_records_and_runs`: both literal `__PROJECT_ROOT__/…/records` and `…/runs` are in `sandbox.filesystem.denyWrite`. |
| T-SB-02 | `test_template_denies_osr_records_and_runs_edit_all_spellings`: all six `Edit(...)` entries are in `permissions.deny`. |
| T-SB-03 | `test_generated_policy_carries_osr_write_denies`: `render(template, _fixture_values())`, where the parsed output contains both substituted `denyWrite` paths (`<PROJECT_ROOT>/.claudetmp/…/records`, `…/runs`) and the six substituted `Edit` entries. |
| T-SB-04 | `test_template_does_not_deny_osr_raises_or_parents`: no `denyWrite` entry, under either `__PROJECT_ROOT__` or `__HOS_ROOT__/Overseer`, equals or is a prefix of `…/second-review/raises`, and no `Edit` deny names `raises`, `second-review/**` or `overseer-authority/**`. That guards G1c's own write path against an over-broad future deny. |
| T-SB-05 | `test_template_denywrite_covers_overseer_clone_osr_state` (AR-S1d-6): both `__HOS_ROOT__/Overseer/.claudetmp/overseer-authority/second-review/{records,runs}` literals are in `denyWrite`, and the rendered Human-role policy contains them with `HOS_ROOT` substituted. |

### 9.4 `tests/automation/test_pr_review_resolution.py` (M)

| ID | Test |
|---|---|
| T-S1d-PR-01 | `test_s1d_pr_01_propose_only_comment_without_record_refused`: `comment`, PROPOSE_ONLY, APPROVE, no record → exit 3 with `second_review_record_missing`. No POST, no interim sign-off audit. |
| T-S1d-PR-02 | `test_s1d_pr_02_human_required_approve_comment_tier_raise`: `comment`, HUMAN_REQUIRED, APPROVE, `--tier CRITICAL`, `agy` approve record only → exit 3 with `second_review_tier_raise`. The raise file is in `raises/` with tier CRITICAL. |
| T-S1d-PR-03 | `test_s1d_pr_03_comment_other_action_not_gated`: `comment`, HUMAN_REQUIRED, `OTHER`, no record → posted. `approval_gate` is not called (spy). |
| T-S1d-PR-04 | `test_s1d_pr_04_request_reviewer_propose_only_gated`: no record → exit 3 with `second_review_record_missing`. `list_pull_files` and `request_reviewers` are not called. |
| T-S1d-PR-05 | `test_s1d_pr_05_request_reviewer_human_required_not_gated`: no record → the reviewer is requested. |
| T-S1d-PR-06 | `test_s1d_pr_06_approve_refused_when_effective_tier_above_ceiling`: ceiling HIGH, `--tier HIGH`, a CRITICAL `agy+codex` approve record → exit 3 with `second_review_tier_above_ceiling` (AR-S1d-5) and `effective_tier == "CRITICAL"`. No POST. Control: `--tier CRITICAL` still refuses with G1's `above_ceiling_approve`. |
| T-S1d-PR-09 | `test_s1d_pr_09_comment_path_sandbox_unverified`: `comment`, PROPOSE_ONLY, APPROVE, `sandbox_active` patched true, records writable → exit 3 with `second_review_sandbox_unverified`, no POST, and one `overseer-g1c-decision` audit event with `sandbox_expected` present. |
| T-S1d-PR-07 | `test_s1d_pr_07_comment_path_marker_uses_gate_record`: a valid record → posted, and the check marker's `tier`/`vendors` equal `gate.record`'s. |
| T-S1d-PR-08 | `test_s1d_pr_08_g1c_decision_audited`: one `overseer-g1c-decision` event on accept and one on refuse, with the §4.6 keys. A failing audit writer → the verdict still posts, and `not_verified` names the audit failure. |

### 9.5 Mutation

A scoped mutation run on the changed functions: `read_raise`, `_read_one_raise`, `_record_consistent`, `_scrubbed_git_env`, `pinned_base`, `_mount_readonly` (including the fail-closed `OSError` branch, §4.3), `_fd_readonly`, `sandbox_active`, `sandbox_expected` (including the fail-closed `OSError` branch, §4.3), `_pin_records` (including the `_TRANSIENT_ERRNOS` split on `os.open`, `os.fstat` and `_fd_readonly`: an errno in the set is re-raised, and any other, `EACCES`/`EPERM`/`ENOSYS` included, gives `"bad"`; TDA-8, §4.3), `_read_json_dict` (the `dir_fd` branch), `approval_gate`, and the two `pr_review_cli` gate sites. The bar is the human's S1b Q2 bar, ≥75% per module. Survivors are listed with an equivalence proof or a killing test.

## 10. Post-merge acceptance (AR16) — not a pre-merge task

This can only be observed in a live overseer cycle, after merge. The worker records the outcome in the **S2 TD**, in a section headed "AR16 live check".

1. **Now (unsandboxed, unenrolled overseer).** From the Overseer clone's `audit/log/`, take the `overseer-g1c-decision` events of the first cycles after the merge. Record `ok`, `reason`, `sandbox_active`, `sandbox_expected` and `records_readonly` for each. **PASS** requires all of:
   - every event that reached the sandbox check, meaning `sandbox_active` and `sandbox_expected` are non-null, has `sandbox_active: false` and `sandbox_expected: false` (the Overseer clone has a writable `bin/` and no `.claude/hos-sandbox.values`, §4.3 "Safety today"), and at least one such event exists. If none does yet, extend the window to later cycles, up to the bound and with the precedence below; `records_readonly` is recorded but not asserted (it is expected `false`). The `diag` keys start as null and §4.3 sets the three signals only after `pinned_base` succeeds, the lock is taken and `_pin_records` returns. A refusal before that point carries null signals and is excluded from this bullet: `second_review_record_missing` from a failed `pinned_base`, and `second_review_record_unverifiable` from a lock timeout, an unavailable lock or a transient `OSError` (an errno in `_TRANSIENT_ERRNOS`). Those events are still counted by the third bullet, under which a run whose only refusals are `second_review_record_unverifiable` or `second_review_sandbox_unverified` is a FAIL;
   - no event has `reason: "second_review_sandbox_unverified"`. On this clone both signals should be false, so that refusal is a **FAIL** (a false positive halting today's auto-approve path), not merely "a reason other than `second_review_record_unverifiable`". Before treating such a FAIL as a code defect, triage it for tampering. A signal can be forced true by a `.claude` symlink loop or permission change, or by a `bin` symlink loop or an unsearchable clone root (the §4.3 forced fail-closed residual), and the event's `sandbox_active`/`sandbox_expected` values show which signal fired. Record the triage outcome. A tampering finding is a security incident, not an AR16 code FAIL;
   - at least one approve or `APPROVE` proposal was accepted (`ok: true`), or refused with a record-substance reason (`second_review_record_missing`, `second_review_not_approved`, `second_review_tier_raise` or `second_review_tier_above_ceiling`). A run whose only refusals are `second_review_record_unverifiable` or `second_review_sandbox_unverified` is a FAIL.

   **Bound and precedence.** The window extends to at most 10 overseer cycles that made a G1c decision, or 7 days after the merge, whichever comes first. A FAIL under any bullet, in any cycle of the window, overrides INCONCLUSIVE: if every observed G1c decision is `second_review_record_unverifiable` or `second_review_sandbox_unverified`, item 1 is a FAIL (third bullet), even though no event reached the sandbox check. Item 1 is **INCONCLUSIVE** only when the bound is reached with no FAIL and no event that reached the sandbox check: for example zero G1c decisions, or only pre-check `second_review_record_missing` refusals (failed `pinned_base`), alone or mixed with `second_review_record_unverifiable`. Then do not extend further. Record INCONCLUSIVE in the S2 TD's "AR16 live check" section, with the events seen and their reasons, and escalate to a human on #2357, which stays open until S2 lands (#2428 closes at the S1d merge), through `bootstrap/escalate_to_human.sh --number 2357 --body-file <path> --reason ar16-item1-inconclusive --app worker`. INCONCLUSIVE is not a PASS.

   This shows the move to `raises/` did not break G1c and the self-check does not fire on an unsandboxed clone, but **it does not satisfy AR16's sandbox clause.**
2. **After #1146 applies a sandbox to the overseer (enrolled clone, sidecar present).** The window starts with the first sandboxed cycle that makes a G1c decision. Record the same fields as item 1. Events with null signals (pre-check refusals, item 1) are excluded from the signal rule but counted by the refusal rule. **PASS** requires all of:
   - every event in the window that reached the sandbox check (non-null `sandbox_active`/`sandbox_expected`) has `sandbox_active: true`, `sandbox_expected: true` and `records_readonly: true`. Any other combination is a **FAIL**:
     - both signals true, `records_readonly` false or null (always a `second_review_sandbox_unverified` refusal): the `records` `denyWrite` is not applied, `records/` was absent at sandbox start, or the read-only test misreads the mount (for example the macOS Seatbelt case in §4.3);
     - `sandbox_expected: true`, `sandbox_active: false`: the clone is enrolled, but the sandbox was not applied (the AR-S1d-1 case);
     - `sandbox_active: true`, `sandbox_expected: false`: the sandbox is applied, but the sidecar was not generated or was removed or replaced (the §4.3 downgrade vectors). Triage it for tampering first, as in item 1;
     - both signals false: neither signal fired, so the self-check never engaged and `records/` was not required to be read-only. An `ok: true` in such an event is not evidence of anything;
   - no event in the window has `reason: "second_review_sandbox_unverified"` (a FAIL, for the reasons in the first sub-bullet above);
   - at least one event that reached the check has `ok: true`. A cycle that satisfies the first two bullets but has only record-substance refusals that reached the check (`second_review_not_approved`, `second_review_tier_raise`, `second_review_tier_above_ceiling` or `second_review_record_missing`) is neither a PASS nor a FAIL, and the window extends to later sandboxed cycles until an `ok: true` event appears.

   **Bound and precedence** are as in item 1: at most 10 overseer cycles that made a G1c decision, or 7 days after the first sandboxed cycle, whichever comes first. A FAIL under any bullet, in any cycle of the window, overrides INCONCLUSIVE, and a window whose only G1c decisions are `second_review_record_unverifiable` or `second_review_sandbox_unverified` is a FAIL, not INCONCLUSIVE. Item 2 is **INCONCLUSIVE** only when the bound is reached with no FAIL and no `ok: true` event that reached the check. Record it in the S2 TD's "AR16 live check" section and escalate on #2357 through `bootstrap/escalate_to_human.sh --number 2357 --body-file <path> --reason ar16-item2-inconclusive --app worker`. INCONCLUSIVE is not a PASS.

   Separately, in a sandboxed session, attempt (a) a Bash write and (b) a Write-tool write under `records/`. Record that both are denied. If (b) is not denied, the `Edit` deny spellings do not match, and this becomes a #1146 blocker.

## 11. Startup-gap recovery and affected sign-offs

- **Should this have been settled before code? Yes.** ADR-2357 AD-9 and TD-S1b AR16/AR25 assumed a sandboxed overseer. That assumption is checkable from `bin/hos-cron` and SANDBOX-POLICY.md. **Action for the worker:** open (or annotate) a `startup-artifact-gap` issue that links #2357, #2428 and #1146.
- **Affected sign-offs:**
  - S1a and S1b code sign-offs **stand**. Their code is unchanged in behaviour, apart from the S1d deltas reviewed in this slice.
  - S1c sign-offs **stand**. It does not touch the raise path or G1c.
  - The architect's AR25 acceptance ("residual until S1d") and the S1b PR's Human Review Required statement were **inaccurate about the end date** of the residual. They are corrected by the forward pointers in §8, not by re-review. The human ruled B on Q1 (2026-12-04), so S2's sequencing does not change.
  - The S2 TD, if drafted, must not add #1146 to its `blocked_by` list on Q1's account, and must record the accepted residual at S2's merge.
  - **Architect's own sign-off (2026-12-04).** I accepted AR25 ("residual until S1d") on an unverified premise: that the overseer is sandboxed. That acceptance is withdrawn and replaced by §0.1. No code sign-off depended on the sandbox premise, so none is invalidated. The S1b PR's Human Review Required text is corrected by §8's forward pointers.

## 12. File list (13 files, PR limit 15)

| # | File | Change |
|---|---|---|
| 1 | `scripts/automation/lib/overseer_second_review.py` | §3, §4.1-4.3, §5.1 |
| 2 | `scripts/automation/pr_review_cli.py` | §4.4-4.6 |
| 3 | `bin/lib/osr_phase.py` | §5.2 |
| 4 | `contract/sandbox-policy.template.json` | §6.1 |
| 5 | `.claude/agents/overseer.md` | §7. Edited by the top-level session, not by `coder` (CLAUDE.md, #1347) |
| 6 | `docs/SANDBOX-POLICY.md` | §8 |
| 7 | `docs/v0.7.0/ADR-2357-overseer-second-review.md` | §8 |
| 8 | `docs/v0.7.0/TD-2357-S1b-overseer-second-review-wiring.md` | §8 |
| 9 | `docs/v0.7.0/TD-2357-S1d-g1c-record-write-deny.md` | this document |
| 10 | `tests/automation/test_overseer_second_review.py` | §9.1 |
| 11 | `tests/automation/test_osr_phase.py` | §9.2 |
| 12 | `tests/framework/test_gen_sandbox_config.py` | §9.3 |
| 13 | `tests/automation/test_pr_review_resolution.py` | §9.4 |

There is one more file than the 12-file aim, because AR30 and the ceiling item add `pr_review_cli.py` and its test file. The S1c test carries are split out (Q4), and the generator is not touched (§6.2). The architect amendments AR-S1d-1 to AR-S1d-10 add no file. Per §0.3, the list is final at 13: nothing further is split out.

## 13. Traceability (#2428 items → sections)

| #2428 item | Sections | Tests |
|---|---|---|
| 1. Move G1c's writes out of `records/`/`runs/`; enumerate; readers keep integrity; invalid raise = HIGH; old-location raise | §2, §3.1, §3.2, Q3 | T-S1d-01..07 |
| 2. `denyWrite` for `records/` and `runs/` in the template and the generated policy; pinning test; redundancy; runner unaffected | §6.1-6.4, Q2, §4.3 | T-SB-01..05, T-S1d-12/13 |
| 3. Scrubbed git env for `pinned_base`; `_changed_paths` adopts it | §5.1 | T-S1d-09..11 |
| 4. `LINE_RE.fullmatch` | §5.2 | T-S1d-PH-01..03 |
| 5. AR16 live check | §10 | — (post-merge) |
| 6. overseer.md step 4a wording; other docs | §7, §8 | — (prose) |
| Thread: AR30 | §4.4, §7 items 1, 4 | T-S1d-PR-01..05, 07 |
| Thread: effective-tier ceiling | §4.5, §7 item 5 | T-S1d-PR-06 |
| Thread: `_record_consistent`, `read_raise` dir check | §3.4, §3.2 | T-S1d-08, T-S1d-07 |
| Thread: lens-reviewer residual | §4.3, §7 item 2 | T-S1d-12 |
| Thread: post-time tier | Q5, §7 item 2 | — (prose) |
| Thread: S1c carries | Q4 (items 1-3 split), §8 (item 4) | — |
| Binding amendments AR-S1d-1..10 (§0.4) and TDA-1..11 (§0.5) | §4.3 (expected signal, fail-closed `_mount_readonly`/`sandbox_expected`, fd-pinned `_pin_records`, `_TRANSIENT_ERRNOS` split, "Outcome of `"bad"`"), §4.4-4.6, §6.1, §7 items 4 and 6-10 (TDA-10, TDA-11), §10 | T-S1d-14..18, T-S1d-PR-08, T-S1d-PR-09, T-SB-05; §7 items 6-10 — (prose) |
| Decision audit | §4.6 | T-S1d-PR-08, T-S1d-PR-09 |
