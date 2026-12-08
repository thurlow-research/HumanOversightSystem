# Prompt Artifact — readopt.py (#2556 narrowed batch refs + same-tip dedupe)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/readopt.py` (`_commit_issue_refs` narrowed, new `duplicate-tip` rule in `reap_orphans`), `tests/automation/test_readopt.py`, `docs/CRON-SETUP.md` |
| **Description** | The #2291 batched-branch guard counts only issues a branch actually batches (subject-line ref, closing keyword, or slug token), so a bare body mention of an open epic no longer pins a closed issue's attempts; `reap-orphans` collapses same-tip duplicate `worker-<N>-*` attempts (#2556) |
| **Date** | 2026-12-07 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief (verbatim):

```
You are implementing GitHub issue #2556 in the HOS repo, on the already-checked-out branch
worker-2556-narrow-batch-ref-dedupe-261207182001-3089322. Do NOT create, switch, stash or
reset branches; do NOT run `git stash` or `git checkout`. Do NOT edit any file under
.claude/agents/ (the orchestrator edits worker.md itself). Do not file issues, post
comments or change labels.

Context. scripts/automation/readopt.py has two closed-issue deletion paths that share one
batched-branch guard (#2291):
  - reap_orphans rule D2 (`_decide_rest`, reason `issue-closed`, archived first) — already
    runs every worker cycle from bin/hos-cron (`reap-orphans --max-deletions 25`);
  - prune_attempts(issue_closed=True) via `_closed_issue_deletable`.
Both call `_commit_issue_refs(git, base, tip)`, which returns EVERY `#<n>` in the
`base..tip` commit messages. A live dry run keeps 12 closed-issue branches as
`issue-closed-batch-open` only because a commit body cites an open parent/epic in prose,
e.g. "(#2100)". So nothing closed ever gets reaped and the local branch count grows.

Change 1 — narrow the batch signal (both callers). Replace the reference set with the set
of issues a branch actually batches. An issue M counts when ANY of:
  (a) `#M` appears in a commit SUBJECT line (first line of a message), e.g.
      "feat(x): ... (#2214, #2349)" or "fix(#1549): ...";
  (b) `#M` follows a GitHub closing keyword anywhere in a message: close/closes/closed,
      fix/fixes/fixed, resolve/resolves/resolved, case-insensitive, word-bounded, with
      optional ":" and whitespace between keyword and "#M" (e.g. "Closes #12",
      "fixes: #12"). Only the number directly after the keyword counts;
  (c) M is an all-digit hyphen token in the branch name's slug: for `worker-<N>-<rest>`,
      strip a trailing `-<12 digits>-<digits>` cycle suffix from <rest>, then every token of
      <rest> split on "-" that is all digits. (Branch names that do not match `worker-<N>-`
      contribute nothing.)
A bare `#M` only in a message body (e.g. "Refs #1549, #1643", "see #2100") no longer counts.
Keep the None-on-git-error contract (caller keeps the branch). Implement this by changing
`_commit_issue_refs` to take the branch name (signature e.g.
`_commit_issue_refs(git, base, tip, branch)`) and to read messages with a NUL-separated
format (e.g. `git log --format=%B%x00`) so subjects can be split reliably. Update both call
sites (`reap_orphans` pass 1 uses `ref.name`; `_closed_issue_deletable` uses the attempt
name). Everything downstream — the batched state lookup, `issue-closed-batch-open`, the
prune-attempts WARN text — stays as is. Update docstrings (prune_attempts, the helper,
and the module/D2 docstring text that says "every #ref") so they describe the narrowed rule.
#2291's hazard stays covered: a branch for closed N whose commit says "Closes #M" or whose
subject names #M, with M open, is still KEPT.

Change 2 — collapse same-tip duplicates in reap_orphans (local refs only). New REAP reason
`duplicate-tip` (NOT in ARCHIVE_REASONS: the tip survives on the kept branch). In phase B,
for local refs matching `worker-<N>-` that are in `pending` and not already decided in
pass 1 (open-pr / pr-merged), group by (N, tip) together with every OTHER local
`worker-<N>-*` ref at the same tip (including ones already KEPT in phase A for
current-branch/worktree/grace/etc. — those are never reaped by this rule). If the group has
2+ refs: the survivor is a non-pending ref if any exists; else, among pending ones, prefer a
ref with an ownership record (recs_by_branch), then the lexicographically greatest name.
Every other pending ref in the group is a REAP `duplicate-tip` decision (pr field "-"),
decided before and instead of `_decide_rest`. The survivor goes through the normal rules.
The open-PR re-check, --max-deletions budget, dry-run WOULD-REAP output, and REAPED line
format apply unchanged (reason matches bin/hos-cron's `[a-z-]+`). Remote refs are never
deduped. Add `duplicate-tip` to the reap_orphans docstring and to the reason list in
docs/CRON-SETUP.md if that doc enumerates reap reasons (keep the doc change to one or two
sentences; also correct any CRON-SETUP.md sentence that says D2 needs "every issue its
commits reference" closed).

Do NOT add any new bin/hos-cron wiring: the per-cycle closed-issue prune the issue asks for
is reap_orphans D2, which is already scheduled every worker cycle with archive-before-delete
and audit events; it was ineffective only because of Change 1.

Tests (tests/automation/test_readopt.py; follow the existing fake-git / injected-lookup
patterns already used for D2 and #2291 tests):
  - reap_orphans: closed issue N, commit body cites "(#M)" with M open -> REAPED/WOULD-REAP
    issue-closed (archived); commit says "Closes #M" with M open -> KEEP
    issue-closed-batch-open; subject "(#N, #M)" with M open -> KEEP; branch name
    worker-N-M-slug-<stamp>-<pid> with M open -> KEEP; the cycle-suffix digits never count.
  - prune_attempts --issue-closed: the same three cases (bare mention pruned; keyword kept
    with WARN naming #M; subject kept); --dry-run deletes nothing.
  - the #2137 shape: three attempts of a closed issue whose bodies cite an open epic -> all
    pruned.
  - duplicate-tip: two pending worker-N-* refs at the same tip on an OPEN issue -> one
    REAPED duplicate-tip, the survivor KEPT unlanded-open-issue; survivor preference
    (recorded > greatest name); a non-pending same-tip ref (e.g. grace) is the survivor and
    is not reaped; refs of different issues at the same tip are not grouped; remote refs not
    deduped; dry-run prints WOULD-REAP and deletes nothing; duplicate-tip writes no archive.
  - `_commit_issue_refs` unit tests for keyword variants (Closes/fixed/Resolves:), subject
    extraction, "Refs #M" not counted, git error -> None.
Existing tests must pass (update any existing test whose fixture relied on a bare body
mention pinning the branch, and say which ones you changed and why).

Process: run `scripts/oversight/.venv/bin/python -m pytest tests/automation/test_readopt.py -q`
then `bash scripts/framework/run_tests_inner_loop.sh`; then
`bash scripts/oversight/run_gates.sh --diff origin/main` and fix black/lint findings. Self-flag
per AGENTS.md (RISK/CONFIDENCE/BLAST RADIUS). Commit only readopt.py, test_readopt.py and
docs/CRON-SETUP.md (if changed), in one or two commits, subject prefix `fix(#2556):`, with
this exact contiguous trailer block at the end of each message (no blank line inside it):

Prompt-Artifact: prompts/scripts/automation/readopt.v2556.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow

No closing keywords (closes/fixes/resolves #N) anywhere in commit messages — write
"for #2556" / "(#2556)" instead. Report: files changed, test counts, any existing test you
modified, and your self-flag.
```

### Refinement iterations

**Round 2 (2026-12-07)** — one batched delta of the reviewers' SHOULD_FIX items (code-review, security, reliability). Brief, verbatim:

```
Round 2 for #2556 on the already-checked-out branch
worker-2556-narrow-batch-ref-dedupe-261207182001-3089322 (head cd5ae043e). Same rules as
round 1: do not create/switch/stash/reset branches, do not edit .claude/agents/ or
prompts/, no issues/comments/labels. All reviewers approved; this is one batched delta of
their SHOULD_FIX items.

1. scripts/automation/readopt.py, reap_orphans: `_covers` is computed for each undecided
   ref in pass 1 and again in the plans loop. Compute it once and reuse it (e.g. a dict
   keyed on id(ref)). No behaviour change.
2. `_CLOSING_REF_RE` / `_commit_issue_refs`: a closing keyword followed by a LIST must pin
   every listed issue: "Closes #1, #2", "Fixes #1 and #2", "Resolves #1, #2, and #3",
   "closes #1 #2" (whitespace-separated). Only `#N` items joined by commas, "and", or
   whitespace directly continuing the list count; the list ends at the first other token.
   Over-pinning is the safe direction (more KEEPs). Keep the regex linear (no nested
   unbounded quantifiers that can backtrack catastrophically). Update the docstring and
   the existing test that pinned first-number-only behaviour (say which).
3. docs/CRON-SETUP.md (the sentence(s) you added for #2556, ~line 344): D2 keeps a branch
   unless every issue it batches is CLOSED (open, unknown or failed lookup all keep) — say
   "not closed", not "open". Do not call the duplicate-tip survivor "the kept branch"
   unconditionally: the survivor goes through the normal rules and, if it is itself
   reaped, its tip is preserved by its own archive, PR head or main. Put the new text on
   its own wrapped lines (≤100 chars) instead of one long physical line, separate from the
   unrelated recovery instruction.
4. Tests: list-form keyword cases (comma, "and", Oxford comma, whitespace) in both
   `_commit_issue_refs` unit tests and one reap_orphans D2 KEEP case where only the second
   listed issue is open; a negative case "Closes #1 see #2" pins only #1.

Run the readopt tests, `bash scripts/framework/run_tests_inner_loop.sh` (redirect to
.claudetmp/ and Read), and `bash scripts/oversight/run_gates.sh --diff origin/main`.
Single commands only, no && chains or pipes. Commit readopt.py, test_readopt.py and
docs/CRON-SETUP.md in ONE commit, subject `fix(#2556): ...`, ending with this exact
contiguous trailer block (no blank line inside, nothing after it), no closing keywords
anywhere in the message:

Prompt-Artifact: prompts/scripts/automation/readopt.v2556.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow

Report: commit SHA, test counts, which existing test changed, self-flag.
```

**Round 3 (2026-12-07)** — fixes for the cross-vendor second review (agy + codex: duplicate-tip grouping ignored slug batch refs; Unicode digits; docstring). Brief, verbatim:

```
Round 3 for #2556 on the already-checked-out branch
worker-2556-narrow-batch-ref-dedupe-261207182001-3089322 (head 5f6f6fb8f). Same rules as
before: no branch create/switch/stash/reset, do not edit .claude/agents/ or prompts/, no
issues/comments/labels. Commit only scripts/automation/readopt.py and
tests/automation/test_readopt.py (explicit git add paths).

The cross-vendor second review (agy + codex, both independently) found:

1. HIGH — duplicate-tip bypasses the slug batch signal. reap_orphans groups same-tip
   worker-<N>-* refs by (N, tip) only. Example: worker-90-91-work and worker-90-z at the
   same tip, #90 closed, #91 open. worker-90-91-work loses (name order) and is reaped as
   duplicate-tip; worker-90-z then has no #91 in its slug and D2 reaps it as issue-closed.
   Fix: extract the slug-token parsing from `_commit_issue_refs` into a helper
   `_slug_issue_refs(branch) -> frozenset[int]` (used by `_commit_issue_refs` too, so the
   two never diverge) and make the duplicate-tip grouping key
   (N, tip, _slug_issue_refs(name)). Refs with different slug issue sets are never
   duplicates of each other. (Commit-message refs are identical within a group because the
   tip is identical, so the slug is the only per-branch part.) Settled-survivor logic still
   applies within the narrowed group: a settled ref only spares/absorbs pending refs that
   share its full key.
2. LOW — `t.isdigit()` accepts Unicode digits like '²' that int() rejects -> ValueError
   aborts the reap. Use ASCII-only digit matching (e.g. re.fullmatch(r"[0-9]+", t)).
3. LOW — reap_orphans docstring (~lines 1292-1295) says the duplicate-tip survivor is a ref
   "decided or kept by another rule" and calls it "the kept branch". pr-merged refs are
   excluded from grouping, not survivors; a pending survivor goes through the normal rules
   and, if reaped, its tip is preserved by its own archive, PR head or origin/main. Fix the
   wording.

Tests: the exact worker-90-91-work / worker-90-z scenario (#90 closed, #91 open) -> neither
is reaped as duplicate-tip; worker-90-91-work KEPT issue-closed-batch-open; worker-90-z is
decided by its own rules. Two same-slug-set duplicates still collapse. A settled ref with a
different slug set does not absorb a pending one. A branch token '²' (or another non-ASCII
digit) neither raises nor counts. `_slug_issue_refs` unit tests (cycle suffix stripped,
non-worker names -> empty).

Run the readopt tests, then `bash scripts/framework/run_tests_inner_loop.sh` (redirect to
.claudetmp/ and Read), then `bash scripts/oversight/run_gates.sh --diff origin/main`. Single
commands only, no && chains or pipes. One commit, subject `fix(#2556): ...`, ending with
exactly this contiguous trailer block and nothing after it (no Co-Authored-By line), no
closing keywords anywhere in the message:

Prompt-Artifact: prompts/scripts/automation/readopt.v2556.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow

Report: commit SHA, test counts, self-flag.
```

**Round 4 (2026-12-07, re-adopting cycle worker-hos-261207203501-1204169)** — fixes for the full-range cross-vendor second review at ebe3648ae (codex HIGH CWE-367; agy LOW zero token). Brief given to coder: archive every duplicate-tip loser before deleting it by adding "duplicate-tip" to ARCHIVE_REASONS (refs/archive/reap/<branch>@<tip12>, archive failure keeps the branch as archive-failed, same as issue-closed), so the loser delete no longer depends on the survivor still holding the tip (codex: survivor moved between listing and delete leaves no durable ref). Restrict slug issue tokens to positive integers, re.fullmatch(r"[1-9][0-9]*", t), so a -0- or leading-zero token is not an issue (agy: issue 0 can never verify closed and pins the branch forever). Update the reap_orphans docstring, module docstring and the tests that assert duplicate-tip writes no archive; add tests for the archive line and archive-failed keep on a duplicate-tip loser, and for 0 / 007 slug tokens. Worker session updates worker.md and docs/CRON-SETUP.md wording (no longer "not archived"). Trailers: Prompt-Artifact: prompts/scripts/automation/readopt.v2556.md, AI-Model: claude-opus-5-5, AI-Risk: HIGH, Supervised-by: ScottThurlow.

**Round 5 (2026-12-07, same cycle)** — fix for the full-range second review at cfc5e3dd8 (agy MEDIUM spec-adherence; codex approve). Brief given to coder: a duplicate-tip loser must pass the audit-records guard (_audit_guard, R5: an unlanded branch whose diff touches audit records is never deleted) before it is reaped; the duplicate-tip pass skipped _decide_rest and so skipped that guard. Evaluate the guard once per duplicate group (members share the tip, so the result is identical); a git error (None-safe semantics as in _decide_rest) or a hit means the group is not collapsed and every member goes through the normal rules. Tests: a same-tip pair whose diff touches audit/ is not reaped as duplicate-tip; a guard error keeps both from duplicate-tip. agy LOWs (#0 / leading-zero in _ISSUE_REF_RE, \s joiner) not changed: both only over-pin, which keeps branches.

**Round 6 (2026-12-07, PR #2581 needs-fix cycle)** — fixes for the human-proxy bounce on PR #2581 at da8605e8b (comment 7499307879: required 1 and 2; required 3 is a PR-body correction with no code change). Brief, verbatim:

```
Round 6 for #2556 on the already-checked-out branch
worker-2556-narrow-batch-ref-dedupe-r3-261207203501-1204169 (head da8605e8b), which is
open PR #2581. Rules: do not create/switch/stash/reset/rebase branches, do not edit
.claude/agents/, prompts/, bootstrap/ or docs/v0.7.0/; no issues/comments/labels/pushes.
Commit only scripts/automation/readopt.py and tests/automation/test_readopt.py (plus
docs/CRON-SETUP.md only if a sentence there becomes false), with explicit git add paths.
This is the reviewers' last allowed round: make every change below in ONE commit.

1. --no-issue-closed must also suppress duplicate-tip.
   bootstrap/hos_repo_sync.sh (the Human-clone prune) runs `reap-orphans --local-only
   --grace-days 1 --max-deletions 25 --no-issue-closed`. Its header and TD-2288-S3 say that
   call deletes a branch only when its PR is merged/closed or its content is on main,
   because unlanded (possibly never-pushed) commits must not be deleted there. The new
   duplicate-tip block in reap_orphans is not gated by issue_closed, so that call can now
   delete an unlanded same-tip attempt. Fix: when issue_closed is False, skip the
   duplicate-tip grouping entirely (no duplicate-tip decisions; every ref goes through the
   normal rules exactly as on main). Update: the reap_orphans docstring ("suppresses rule
   D2 only" -> D2 and duplicate-tip, the two unlanded-deleting rules), the --no-issue-closed
   argparse help text, and the module docstring if it describes the flag.
   Tests: (a) a same-tip duplicate pair of an OPEN issue with issue_closed=False ->
   neither is reaped, no ARCHIVED line, no duplicate-tip in output; (b) the same pair with
   the default issue_closed=True still collapses (existing test may already cover this —
   name it); (c) CLI: main([... "reap-orphans", "--local-only", "--no-issue-closed",
   "--dry-run"]) on such a pair prints no WOULD-REAP for duplicate-tip.

2. Use the repository's closing-keyword matcher, not a second copy.
   scripts/automation/closing_keywords.py (what bootstrap/submit_pr.sh enforces) defines a
   closing reference: keywords close/closes/closed/fix/fixes/fixed/resolve/resolves/
   resolved, optional colon, then #N, owner/repo#N, GH-N, or an issues/pull URL, with chains
   joined by ",", ", and", "&" or "and". readopt's `_CLOSING_REF_RE` is narrower: "Fixes #80
   & #81", "Closes GH-81", "Closes thurlow-research/HumanOversightSystem#81" and
   "Closes https://github.com/thurlow-research/HumanOversightSystem/issues/81" do not pin
   #81, so rule D2 can delete a branch that closes a still-open issue (unsafe direction).
   Fix: delete `_CLOSING_REF_RE`; in `_commit_issue_refs`, take the closing references of
   each commit message from `closing_keywords.find_closing_refs(message, repo_slug)` and
   keep the keys that are plain decimal numbers (refs to THIS repository; a key for another
   repo, "owner/repo#N", does not pin). `_commit_issue_refs` therefore needs the repo slug
   as "owner/repo": thread it from the callers (reap_orphans and
   _closed_issue_deletable / prune_attempts already resolve `slug or _slug_from_origin(git)`
   — resolve it before calling, lazily where it is resolved today, and do not add a git
   call on paths that never reach _commit_issue_refs). Import as
   `from scripts.automation import closing_keywords` (precedent:
   scripts/oversight/suspension_manager.py). Keep the subject-line rule (any #M in a
   commit SUBJECT pins M) and the slug rule unchanged.
   Behaviour change to state in the docstrings and report: a whitespace-only list
   ("Closes #1 #2") now pins only #1, matching GitHub and closing_keywords; update the
   existing test that asserted it pins both (name it). Update the `_commit_issue_refs`
   docstring and the reap_orphans/prune_attempts docstrings to say closing references are
   those closing_keywords recognises.
   Tests: one shared table, parametrized, that asserts `_commit_issue_refs` pins exactly
   the issues closing_keywords.find_closing_refs reports as this-repo numbers, over at
   least: "Fixes #80 & #81", "Closes GH-81", "Closes <owner>/<repo>#81" (this repo -> pins
   81), "Closes other/repo#81" (does not pin 81), "Closes https://github.com/<owner>/<repo>/issues/81",
   ".../pull/81", "Closes #1, #2 and #3", "Resolves: #5", "Closes #1 see #2" (pins 1 only),
   "Refs #9" in a body (pins nothing). Put each in a commit BODY (not the subject) so the
   subject rule cannot mask the closing-keyword path. Plus one reap_orphans D2 case:
   closed #80 branch whose body says "Fixes #79 & #81" with #81 open -> KEPT
   issue-closed-batch-open naming 81.

3. Small test fix: test_duplicate_tip_guard_not_called_for_singleton_groups asserts
   `len(calls) <= 2`; with two open-issue singletons the expected count is exactly 0.
   Make it assert the exact expected count so it can fail.

Then run, single commands only (no &&, ;, pipes; redirect to .claudetmp/ and Read):
  python3 -m pytest tests/automation/test_readopt.py tests/automation/test_closing_keywords.py -q > .claudetmp/r6-2556-readopt.txt 2>&1
  bash scripts/framework/run_tests_inner_loop.sh > .claudetmp/inner-2556-r8.log 2>&1
  python3 -m black scripts/automation/readopt.py tests/automation/test_readopt.py
  bash scripts/oversight/run_gates.sh --diff origin/main > .claudetmp/gates-2556-r9.txt 2>&1
One commit, subject `fix(#2556): ...`, ending with exactly this contiguous trailer block
and nothing after it (no Co-Authored-By line), and no closing keywords anywhere in the
message (write the forms as "the & chain, GH-N, owner/repo#N and URL forms", never a
keyword followed by a reference):

Prompt-Artifact: prompts/scripts/automation/readopt.v2556.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow

Report: commit SHA, test counts (readopt + inner loop), gate result, which existing tests
changed and why, the self-flag (RISK/CONFIDENCE/BLAST RADIUS).
```
