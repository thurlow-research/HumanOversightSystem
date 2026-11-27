# Prompt Artifact — scripts/automation/readopt.py (#2402 SPEC-219 content binding for D-7 delta re-adoption)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/readopt.py`, `scripts/automation/lib/pr_readiness.py`, `tests/automation/test_readopt.py`, `tests/automation/test_pr_readiness.py`, `contract/OVERSIGHT-CONTRACT.md`, `docs/specs/SPEC-219-second-review-range-check.md` |
| **Description** | Add `readopt review-binding` / `compute_review_binding` (content-identity binding of a prior second-review report set to the register range after a D-7 delta re-adoption), wire it into REQ-W-08, and document BC-219-6 |
| **Date** | 2026-11-26 (stages 1-2); 2026-11-27 (stage 3) |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (relaxes a SPEC-219 compliance FAIL; protected governance text) |
| **Human review status** | Design rulings given on #2402 (2026-11-20: Q1 A, Q2 A, Q3 A, Q4 A; 2026-11-27: B, fold #2468 items 1/2/4/5 in); full review chain re-run 2026-11-27 |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent in three stages with the briefs
below. The design is `docs/v0.7.0/TECHNICAL-DESIGN-2402-delta-readopt-content-binding.md`
(architect round 1 APPROVED WITH CHANGES, `[ARCH-R1]` marks applied in place) with the
requirements in `docs/v0.7.0/REQUIREMENTS-2402-delta-readopt-content-binding.md`. The human
ruled Q1 A (build code + governance text in one PR), Q2 A (accept DN-1..DN-8 defaults),
Q3 A (ARCH-Q1: strict REQ-W-08 on ledgered request_changes; W8-10 pins it), Q4 A (ARCH-Q2:
fail closed after a squash).

### Stage 1 — readopt primitive

```
Implement TD-2402 §2 (all subsections) in scripts/automation/readopt.py plus tests B1-B22 of
§9 in tests/automation/test_readopt.py. Do NOT switch branches, stash, checkout, reset or
rebase. No `git stash`; use `git show <rev>:<path>` for old copies. Single Bash commands
only.

- New subcommand `review-binding` (--step, --base-sha, --head-sha, --original-head) with the
  exact stdout block, exit codes and fail-closed rules of §2.1, including the [ARCH-R1]
  widening of main()'s exception re-raise and untruncated report lists.
- Library `compute_review_binding(...) -> ReviewBinding` (frozen dataclass, never raises).
- §2.2 algorithm steps 1-7 in order, first failure wins, with the strict report-name regex,
  §2.3 header parser, shallow/grafts preconditions, ancestry decisions as exit 0, and
  compute_review_path driven by the hardened runner.
- §2.4 hardened diff derivation and versioned SHA-256, the 30 s per-call / 90 s overall
  deadline, streaming Popen reads with the 64 MiB cap, and make_git(timeout=) defaulting to
  today's behaviour.
- Update the module docstring Usage / Exit codes; leave its first line unchanged.
- Also update the TD header Status line to record the human rulings above.
Commit trailers: Prompt-Artifact: prompts/scripts/automation/readopt.v2402.md,
AI-Model: claude-opus-5-5, AI-Risk: HIGH, Supervised-by: ScottThurlow (one contiguous block).
```

### Stage 2 — REQ-W-08, contract, SPEC-219, parity tests

```
Implement TD-2402 §6 in scripts/automation/lib/pr_readiness.py (the [ARCH-R1] step order),
tests W8-1..W8-10 in tests/automation/test_pr_readiness.py, the contract §3 paragraph of §3
in contract/OVERSIGHT-CONTRACT.md, the SPEC-219 amendment and table row of §5, and the B17
AC6 parity test. Do not edit any .claude/agents/*.md file (the worker session authors
those, #1347). Same git and shell rules and the same trailers as stage 1.
```

The `.claude/agents/oversight-evaluator.md` (§4) and `.claude/agents/worker.md` (§7) edits are
authored directly by the worker session, per CLAUDE.md and #1347.

### Stage 3 — #2468 fold-in (human ruling B, 2026-11-27)

The human ruled `2402 B` on the 2026-11-26 escalation: fold #2468 items 1, 2, 4 and 5 into this
step, then run a fresh second review. The worker had REQ AC5/AC8 (pm-agent) and the TD
(technical-design) amended, and the architect approved the amendment in round 2 (AM-1: strict
UTF-8 decode). The evaluator L514 text was again authored by the worker session (#1347). The
coder brief, condensed:

```
Implement the TD-2402 sections tagged [#2468] (§2.2 step 7 [ARCH-R6-1], §6 step 3, §6
"Guarded legacy-report read", §9 B28c reversed and W8-25..W8-31) and REQ AC5(b)/AC8.
1. readopt.py: drop the _RANGE_RE filter from the later-report-not-approving loop.
2. pr_readiness.py: _LEGACY_REPORT_READ_CAP = 64 KiB; _read_report_head(path, limit) never
   raises: one os.open O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC, fstat S_ISREG on that fd,
   read limit+1, drop the partial last line when over the cap, strict UTF-8 -> decode-failed;
   reasons not-a-regular-file / open-failed:<ERRNO> / read-failed:<ERRNO>.
   _check_second_review_latest uses it (FAIL "{name} unreadable ({reason}) — no verdict").
   _check_exact_report_set(listing, base_sha, head_sha). Bound branch: list_step_reports
   first, then the legacy verdict (SR-4), then the exact set on the same listing, then the
   head pin, then the binding. Leave _read_text's other callers unchanged.
3. Tests per the TD; FIFO tests carry a signal.alarm guard.
Also set window_error in make_git's TimeoutExpired branch (#2401/#2402 merge interaction).
No git checkout/stash/reset; single Bash commands; same trailers as stages 1-2.
```
