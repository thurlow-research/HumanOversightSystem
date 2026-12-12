# Prompt Artifact — readopt.py + bin/hos-cron (#2629 S2: KEEP-reason breakdown, anchored gated marker, prompt doc currency)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/readopt.py` (`reap_orphans` writes `<git-common-dir>/hos/reap-keep.state`; `branch_counts` reads it), `bin/hos-cron` (`_BC_RE` optional KEEP group, four new `cycle-branch-counts` fields, default `HOS_BRANCH_COUNT_WARN` 5 → 40, anchored `ALL-CANDIDATES-GATED` match), `scripts/automation/cycle_log.py` (docstring), `docs/CRON-SETUP.md` §5b, `bootstrap/worker-cron-prompt.md` line 100, tests |
| **Description** | Issue #2629 slice 2: item 3 (cycle-branch-counts carries the latest reap's KEEP-reason breakdown; threshold revisited), slice-1 security L-1 (unanchored marker grep), and the slice-1 doc-currency deferral |
| **Date** | 2026-12-12 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief (verbatim):

```
You are implementing GitHub issue #2629 SLICE 2 in the HOS repo (cwd
<Worker clone root>), on the already-checked-out branch
worker-2629-started-s2-keep-reasons-261212002001-2386106. Do NOT create, switch, stash or
reset branches; do NOT run `git stash`, `git checkout` or `git reset`. Do NOT edit any file
under .claude/agents/ (the orchestrator already committed the worker.md F6 edit itself).
Do not file issues, post comments or change labels.

The binding design is `.claudetmp/signoffs/td-2629-s2.md` (technical-design, amended and
APPROVED by the architect: `.claudetmp/signoffs/architect-2629-s2.md`, amendments A1-A7 in
the TD's revision log). Implement it exactly. If anything in it is ambiguous or wrong
against the code, stop and report the question rather than improvising.

Scope (from the TD; nothing outside it):
- scripts/automation/readopt.py: reap_orphans writes the REAP-KEEP state line (after the
  SUMMARY line, wrapped so no exception escapes and the exit code / stdout never change,
  per A1); branch_counts reads and strictly validates it and appends
  keep_age_m= keep_mode= keep_total= keep= after over=. NO change to any reap decision,
  printed reap line, deletion order or budget (that would re-tier CRITICAL).
- bin/hos-cron: optional trailing KEEP group in _BC_RE, four new cycle-branch-counts audit
  fields (all `unknown` on any failure), default HOS_BRANCH_COUNT_WARN 5 -> 40 (both the
  default and the invalid-value fallback), and the Part B anchored full-line
  ALL-CANDIDATES-GATED match. _branch_reap_orphans unchanged.
- scripts/automation/cycle_log.py: docstring only.
- docs/CRON-SETUP.md §5b (and the dry-run rows per A2).
- bootstrap/worker-cron-prompt.md line 100: the exact F5 replacement sentence in TD §4.
- Tests per TD §5 (with A3-A6 applied): tests/automation/test_readopt.py,
  tests/automation/test_hos_cron.py, and the other test files the TD names. No test may
  touch the live clone's git directory (A4); use the existing tmp-repo fixtures.

Process:
1. Self-flag per AGENTS.md (RISK/CONFIDENCE/BLAST RADIUS) at the end.
2. Run the targeted tests, then `bash scripts/oversight/run_gates.sh` on your changed files
   and fix lint/format findings.
3. Commit (one or a few logical commits). Every commit message ends with exactly this
   single contiguous trailer block (no blank line inside it):

Prompt-Artifact: prompts/scripts/automation/readopt.v2629s2.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

   Never write a closing keyword (closes/fixes/resolves #N) in a commit message; the PR
   submission declares the issue closure itself.
4. Report: files changed, commits, test results, any TD deviations.
```

## Refinement iterations

**Round 2 (2026-12-12, after the Codex-only second review step2629-20261212T022422):**
the worker dispatched `coder` with a brief to fix four verified mediums in-scope:
(1) CWE-682, `_keep_tally` must exclude exactly the refs `_local_branch_count` excludes
(protected names, current branch, any worktree branch) by name, not by first KEEP reason,
with no change to reap decision order; (2) CWE-252, the writer loops until every byte is
written and treats a short or zero write as a failed publication that preserves the prior
file; (3) CWE-345, the reader rejects a state file not owned by the effective uid or with
any group/other permission bit (closed token), and the writer creates `hos/` 0700; (4)
CWE-841, the F5 prompt sentence describes recency as the selector's ranking only and
defers head choice to the re-adoption protocol (including an escalation's `--keep`), and
the `docs/CRON-SETUP.md` dry-run text notes `would-reap` is a pre-recheck, pre-cap
candidate count. Each fix needed a discriminating test.

**Round 3 (2026-12-12, re-entry after the overseer bounce of PR #2645):** the bounce named
the two Codex mediums that slice 2 had deferred to #2644. The worker folded #2644 into the
slice and dispatched `coder` with this brief (summary; the full brief is kept with the
step's working state):
(1) CWE-61: one helper opens the state directory as a dirfd with
`O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC` and refuses it unless it is a directory owned by the
effective uid, not other-writable, and, if group-writable, owned by the effective gid. The
writer creates it 0700 when absent and does every create, write, replace and unlink relative
to that dirfd. The reader opens the file relative to it. A refused directory gives the closed
token `bad-dir`. The issue suggested rejecting any group-writable directory; the brief
deliberately does not, because `branch_ownership.sh` creates `hos/` under the process umask
(0775 on the live clone, umask 0002, user-private group) and the strict check would make the
tally permanently `unknown`.
(2) CWE-362: tally membership comes from one final snapshot. The set of names
`_local_branch_count` counts is extracted into one shared helper that `record_keep_state` also
uses. A counted branch kept for `worktree` or `current-branch` but no longer checked out is
tallied under the new reason `worktree-released`. A counted name with no decision is tallied
as `other`. The reader and `bin/hos-cron` pair bounds are widened for the 21-key vocabulary.
There is no change to any reap decision, printed line, deletion order or budget. Each fix
needs a discriminating test.

At capture time there was no refinement iteration. Redaction: the brief's absolute clone path is shown as `<Worker clone
root>` (portability gate); the coder received the literal path.
