# Prompt Artifact — readopt.py

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/readopt.py` (also `scripts/automation/lib/github.py` `get_issue` + `list_pulls` head encoding, `tests/automation/test_readopt.py`, `tests/automation/test_github.py`, the `bin/hos-cron` reap-landed hook, the `bootstrap/worker-cron-prompt.md` Step 2 bullet; `.claude/agents/worker.md` was authored by the worker session, not this prompt) |
| **Description** | Stalled-branch re-adoption tooling: D-7 review-path rule, post-merge reap, duplicate prune (#2126) |
| **Date** | 2026-10-24 |
| **Model** | claude-opus-5-5[1m] |
| **Risk level** | HIGH (diff_size tier floor: 4 domains) |
| **Human review status** | ⬜ Pending |

---

## Prompt

The autonomous worker (top-level session) dispatched the `coder` subagent with this brief
(context paragraphs condensed; the Build section is as sent):

```
You are implementing issue #2126 ... branch worker-2126-readoption-protocol-... is already
checked out — stay on it. Do NOT edit .claude/agents/** (the worker session edits worker.md
itself). Do NOT git add -A — stage only your files explicitly.

Context: the worker re-adopts stalled, already-reviewed local branches onto current main via
bootstrap/create_branch.sh --from <stalled-branch>. Human rulings:
- D-7: full re-review when the merge from main touched any file in the reviewed set OR new
  (non-merge) commits were added beyond the originally reviewed head; otherwise delta.
- D-8: after the PR merges, delete the local branch and its ownership record. Duplicate or
  superseded attempts for the same issue are deleted without adoption, keeping the newest (or
  an explicitly named head). A branch whose issue is closed is deleted.
Reuse (do not duplicate): bin/hos-cron zero-commit reaper (300s grace keyed on record mtime),
bootstrap/lib/branch_ownership.sh, select_work_candidates._branch_has_unlanded_work,
scripts/automation/lib/github.py, pre_pr_stale_check.py CLI style, tests/automation fixtures.

Build
1. scripts/automation/readopt.py (python3 -m scripts.automation.readopt <subcommand>):
   - decide_review_path(reviewed_files, merge_touched_files, added_commits) -> (path, reason);
     full iff reviewed ∩ merge-touched non-empty or added_commits non-empty.
   - review-path --original-head <ref> --merged-head <ref> [--base origin/main]; prints
     REVIEW_PATH= and REASON=; exit 2 on git error (callers treat error as full).
   - reap-landed [--dry-run] [--grace-secs 300]: iterate ownership records only (never touch an
     unrecorded branch — the ~300 leftovers need a separate human-authorized cleanup). Landed iff
     tip is an ancestor of origin/main, OR a merged PR from that branch has head.sha == local
     tip. Landed -> git branch -D + remove record. API failure -> skip, WARN (never delete on
     uncertainty).
   - prune-attempts --issue <N> [--keep <branch>] [--issue-closed] [--dry-run]: --issue-closed
     deletes all worker-<N>-* attempts; else keep --keep or the newest tip, delete the rest.
     Never delete the checked-out branch. Remove records for deleted branches.
   Git runner and PR lookup injectable for tests.
2. Wire reap-landed into bin/hos-cron worker preamble after the existing reaper, fail-open,
   ROLE=worker only; audit cycle-branch-reap per reaped branch.
3. tests/automation/test_readopt.py: decision rule (touched-reviewed-file -> full; added commit
   -> full; neither -> delta); review-path on a temp repo; reap-landed after a simulated merge
   (ancestor and injected merged-PR paths) removes branch + record, keeps young-record and
   unrecorded branches, keeps on lookup failure; prune-attempts deletes duplicates and keeps
   newest, honors --keep, --issue-closed deletes all.
4. Update bootstrap/worker-cron-prompt.md Step 2 [started:branch] bullet minimally to point at
   worker.md §"Re-adopting a stalled branch" and the readopt subcommands.
5. Regenerate SCRIPTS-INDEX.md; 6. run the inner-loop suite green; 7. commit with trailers.
```

## Constraints Specified

- Stdlib + existing repo libs only; no new dependencies.
- Must NOT delete any branch lacking an ownership record, the checked-out branch, a branch whose
  record is inside the grace window, or any branch when git/API state is uncertain.
- Must NOT edit agent definition files; must NOT stage unrelated working-tree files.
- hos-cron integration is fail-open.
- Added in refinement: `--issue-closed` fails closed unless GitHub reports the issue closed;
  PR lookups are capped per run (default 20) and chosen at random; 2 consecutive lookup
  failures abort further lookups; the hos-cron step is bounded by `timeout 120`.

## Refinement History

The brief above produced v1 (d1d506e0e after `black`). Later rounds were sent to the same
coder as follow-up messages, each driven by a recorded finding (see the step register):

- 093398c19 (risk-assessor brief): server-verified `--issue-closed` via new `github.get_issue`;
  WARN when no `--keep`; `--max-lookups` cap; `timeout --kill-after=10 120` around the hook;
  review-path catches unexpected exceptions (exit 2).
- a79117bb7 (code-review suggestion): review-path tests where the original head already merged
  an older main.
- 3c0a2c1bd (security/reliability/ops advisories): circuit breaker after 2 consecutive lookup
  failures; hook processes output on both paths with `python3 -u`, WARN carries rc/timeout;
  `REAP-FAILED` → `cycle-branch-reap-failed` audit; `SUMMARY` line; `git branch -D --`;
  option-like record names skipped; `list_pulls` URL-encodes `head`.
- 564c25ce7 (worker's live dry run: newest-first ordering starved 94 of 114 records under the
  cap): two-phase reap — local checks for all records, then shuffled capped lookups (injectable
  seed); one collapsed cap WARN line.
- b3d871df0 (security CWE-117 + reliability, delta round): exception text single-lined; hook
  audits only lines matching an anchored regex; ancestry reaps run before PR lookups.
- cfde98b6a (cross-vendor second review): review-path fails closed unless the merge from base is
  done and counts base's changes since the fork (catches `--ours` resolutions); deletion is an
  atomic `update-ref -d <branch> <verified-tip>` compare-and-delete, worktree-aware; the cron
  prompt adopts via `create_branch.sh --from`, never cherry-pick.
- 7b18c4c57 (codex CWE-693): review-path recomputes the merge with `git merge-tree --write-tree`;
  conflicts or any tree difference from the independent merge mean `full`.

Pasting only the brief into a fresh session reproduces v1, not the final code; the follow-ups
above are needed as well.

## #2286 reap-orphans (slice 1)

Date 2026-11-08, model claude-opus-5-5, risk HIGH. The `coder` subagent was dispatched by the
worker with this brief (condensed):

```
Implement slice 1 of issue #2286 exactly as specified by the APPROVED technical design
docs/v0.7.0/TECHNICAL-DESIGN-2286-reap-orphans.md, including its binding section 10 architect
edits A1-A11 (they override earlier sections). Files: scripts/automation/readopt.py,
scripts/automation/lib/github.py, tests/automation/test_readopt.py (+ test_github.py for the
helpers), and this artifact. Do not edit .claude/agents/worker.md or bin/hos-cron (slice 2).
Hard rules: never run reap-orphans / prune-attempts without --dry-run against the real repo;
tests use temp repos with a local bare origin and fake github.py; the GitHub token never
appears in argv, URLs, printed output or exception text.
```

Intent: a `readopt.py reap-orphans` subcommand deleting orphaned local branches and remote
`worker-*` heads by PR / issue / content state after a 7-day grace, fail-closed on any failed
listing, never touching open-PR heads or unlanded work on open issues; `prune-attempts` also
deletes the remote head of each attempt it deletes (compare-and-swap, WARN-only on failure).
Remote deletes are one batched, per-ref-leased `git push` whose auth travels only in the
subprocess environment.

Design-contract deviations found while building (the TD has the contract, the code is right):
the branch-reflog timestamp is read with `git log -g -1 --date=unix --format=%gd` (parsed from
`<branch>@{<epoch>}`), because `%ct` under `-g` is the commit's date, not the reflog entry's;
`github.gh_call_count()` was added so the SUMMARY `api_calls=` is a measured number;
`_one_line` now redacts the token before collapsing whitespace; a young (grace) branch with an
open PR is relabelled `open-pr` (N5 outranks G1 in the table; both are KEEP); the remote runner
keeps its redacted last stderr on `run.last_stderr` for the ls-remote WARN; the injection seams
have these shapes: `pulls(state)` returns PR dicts, `issue_states(needed)` is the hybrid of
A9 (per-issue reads at or below 20 numbers, else one list), `remote_heads(pattern)` returns
`[(branch, sha)]`; and `--dry-run` skips the pre-delete open-PR re-check.

Fix round 1 (reviewer SHOULD_FIX/NIT items): a push timeout (rc 124) reports
`reason=push-timeout` with a WARN that the next run's ls-remote is the truth, and the batched
remote delete is chunked at 50 refs per push, each with its own timeout; SUMMARY gains the
appended fields `remote_skipped=<0|1>` (remote phase could not run; exit stays 0) and
`recheck=<done|none|skipped>` (`skipped` on dry-run, so a WOULD-REAP can become KEEP open-pr in
the real run); the push auth env is built at call time from the current GH_TOKEN and `_redact`
scrubs both the creation-time and the current token; `GIT_ASKPASS` and `SSH_ASKPASS` are
stripped from the child git env; every exit-2 path (store dir, base tree, for-each-ref, slug)
prints a final `SUMMARY ... aborted=1` line; the remote-head grace uses the tip commit date
(accepted and documented, TD section 10 post-review note, behaviour unchanged).

## #2288 S4 branch-counts

Date 2026-11-09, model claude-opus-5-5, risk MEDIUM (bin/hos-cron is a protected surface). The
`coder` subagent was dispatched by the worker with this brief (condensed):

```
Implement the APPROVED technical design docs/v0.7.0/TECHNICAL-DESIGN-2288-S4-branch-counts.md
exactly, including its binding section 10 architect corrections (detached HEAD via the
symbolic-ref exit code, threshold from the environment only, first-matching-line plus
role-equals-$ROLE audit rule, cron test stub that dispatches on its subcommand,
`local_recorded` sub-count, the docs/CRON-SETUP.md idle-cycle note). Files: scripts/automation/
readopt.py, bin/hos-cron, tests/automation/test_readopt.py (C1-C14), tests/automation/
test_hos_cron.py (H1-H8), scripts/automation/lib/cycle_log.py (docstring), docs/CRON-SETUP.md.
Reuse the existing readopt.py helpers; do not reimplement listing or redaction. The new
subcommand must never delete anything.
```

Intent: a read-only `readopt.py branch-counts` subcommand printing one `BRANCH-COUNTS` line
(`local`, `local_recorded`, `remote`, `threshold`, `over`; counts only, never branch names) and a
WARN above the threshold, always exiting 0; plus a bounded, fail-open `bin/hos-cron` step after
`reap-landed` that echoes the line and writes one `cycle-branch-counts` audit record from the
anchored regex captures only. The overseer runs it with `--local-only`.

Design-contract deviations found while building (the TD has the contract, the code is right):
`branch_counts` takes an extra injectable `git` runner (as `reap_orphans` does) so the
recording, failing and rc-128 runners of C8, C10 and C13 can be injected; the audit helper
stores numeric fields as integers, so the H-tests compare `3`/`0` rather than strings.

## #2314 archive-before-delete for prune-attempts, exception safety, shallow-clone refusal

Risk HIGH. Intent, as built (PR #2400):

- `prune-attempts` archives before it deletes. A local attempt whose tip is not reachable from
  `origin/main` first gets the create-only recovery ref `refs/archive/reap/<branch>@<tip12>`
  (an existing ref at the same tip is success) and an `ARCHIVED branch=<b> where=local ref=<ref>
  tip=<sha>` line; only then is the branch (and its remote head) deleted. If the archive cannot
  be written the branch is kept: `KEEP branch=<b> reason=archive-failed where=local tip=<sha>`,
  with a one-line WARN naming the cause, and the CLI exits 3 (others may still have been
  deleted). A tip already on base needs no archive. A dry run prints `archive=<ref>` and writes
  nothing. `delete-head` needs no archive: `refs/pull/N/head` retains a closed PR's head, and it
  uses no ancestry, so it has no shallow check.
- An exception from a git call during the archive step (timeout, OSError) is an archive failure,
  never an aborted run: prune-attempts prints a WARN with the one-line cause, the same KEEP line,
  keeps the branch and continues with the rest. In reap-orphans a raising local archive write is
  the same KEEP `archive-failed`; a raising best-effort local copy after a successful remote
  archive prints `WARN: local archive ref not written for <name>: <cause>` and the remote delete
  proceeds (the remote archive is what gates it).
- Shallow clones: ancestry checks are unreliable, so deleting modes fail closed on
  `git rev-parse --is-shallow-repository` (anything other than rc 0 with output `false`,
  including a failed call, counts as shallow). prune-attempts prints `WARN: shallow clone —
  prune-attempts refuses to delete; keeping all <n> attempt(s)` and a `KEEP ...
  reason=shallow-clone` line per attempt, deletes nothing and exits 3. reap-orphans prints one
  WARN, deletes nothing, prints SUMMARY with `aborted=1` and exits 2 (its existing
  nothing-deleted abort code). Dry runs only WARN and preview as usual.

## Human Review Notes

<!-- pending -->

---

## Reproducibility Check

To verify this prompt still produces equivalent output in a new session:
1. Open a fresh Claude Code session
2. Paste the prompt above as written
3. Compare key logic paths against `scripts/automation/readopt.py`
4. Note any drift in a new version artifact (`readopt.v1.md`)
