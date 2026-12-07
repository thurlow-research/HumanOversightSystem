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
