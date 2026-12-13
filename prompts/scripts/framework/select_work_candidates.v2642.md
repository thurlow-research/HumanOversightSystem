# Prompt Artifact — select_work_candidates.py

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/select_work_candidates.py` (and `tests/framework/test_select_work_candidates_started.py`) |
| **Description** | #2642 slice 1: started signal honours merge-tree conflict status, binds the reflog time to the enumerated OID, resolves origin/main once, and fails safe on undecodable git output |
| **Date** | 2026-12-12 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM |
| **Human review status** | ⬜ Pending |

---

## Prompt

```
Implement HOS issue #2642 slice 1 in scripts/framework/select_work_candidates.py
(function _started_stages and its helpers _git, _branch_has_unlanded_work,
_reflog_time) with regression tests in
tests/framework/test_select_work_candidates_started.py.
Protected surface: scripts/framework/**. Bug fix; no spec needed.

In scope (issue body items 1 and 2, the 2026-12-11 23:34Z amendment "item 3",
and substitute-review comment item 5, which is the same defect as body item 2):

1. CWE-253: _branch_has_unlanded_work ignores the `git merge-tree --write-tree`
   exit status. In a modify/delete conflict git exits 1 but the result tree
   equals main's tree, so the attempt reads as landed. Fix: keep the exit
   status. Exit 1 => unlanded (True). Compare the result tree with main's tree
   only on exit 0. Any other status stays a _GitFailure (the existing
   all-unstarted path). _git returns only stdout today, so add a small variant
   helper that returns (returncode, stdout) under the same ok_codes rule,
   timeout and failure handling; do not change _git's existing contract for
   other callers.

2. CWE-367: freshness takes _reflog_time(refname), keyed by the mutable ref,
   while merge-tree judges the OID captured by for-each-ref. Fix: read the
   newest reflog entry's commit OID together with its time (e.g.
   `--format=%H %gd`), and use the time only when that OID equals the
   enumerated attempt's OID; otherwise the reflog time is missing (None), never
   a _GitFailure. Also resolve refs/remotes/origin/main to a commit OID ONCE per
   _started_stages call, and use that OID for the tree lookup (<oid>^{tree}),
   the merge-tree base, and the docs ls-tree scan.

3. Undecodable output: _git decodes with text=True and catches only OSError and
   TimeoutExpired. A non-UTF-8 i18n.logOutputEncoding raises UnicodeDecodeError
   out of _started_stages. Fix: treat a decode failure as a _GitFailure in the
   git helper(s) (or decode bytes explicitly and raise _GitFailure on error);
   for the reflog call that means a missing time.

Constraints:
- No change to stdout format, exit codes, INFO/WARN line formats, or the
  zero-GitHub-request property of the stage computation.
- Keep the existing comments/docstrings accurate: the current
  _branch_has_unlanded_work comment claiming a conflict tree "never equals
  main's" is false and must be corrected; _reflog_time's docstring ("Keyed by
  refname, not OID: a ref that moved can only make activity fresher") must be
  replaced with the OID-bound rule.
- Stdlib only. Small, reviewable diff.

Tests (each must FAIL on current main, PASS after):
- A real-git fixture with a modify/delete conflict attempt (attempt deletes a
  file that main later modifies): the issue is marked started.
- The ref moves between enumeration and the reflog read (monkeypatch/spy so the
  reflog's newest entry names a different OID than the enumerated one): the
  stale reflog time is not used (e.g. an otherwise-stale attempt stays stale).
- A _git spy asserts refs/remotes/origin/main is resolved exactly once per
  _started_stages call, and later reads use the resolved OID.
- Injected undecodable output (or i18n.logOutputEncoding set to a non-UTF-8
  encoding with a non-ASCII reflog message) does not raise from
  _started_stages; it returns a result or the all-unstarted None.
- Fix the existing tests whose fakes depend on the old call shapes; do not
  weaken any assertion.

Out of scope (later slices of #2642, posted as comments 1-4, 6, 7 on the
issue): newest-attempt rule unification with readopt prune, re-rank after
reap, upgrade-window import, per-contender object reads, aggregate reflog
deadline, the vacuous test_reflog_extends_activity.
```

---

## Notes

- Threat model for item 2 is a concurrent writer to the worker clone's local
  refs or a concurrent fetch during one selector run; same boundary as the
  accepted #2629 security residual L-2.
- All three defects fail safe today in the sense that no candidate is dropped;
  the fix restores the started ranking.
