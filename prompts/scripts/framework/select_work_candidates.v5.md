# Prompt Artifact — select_work_candidates.py

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/select_work_candidates.py` (also `scripts/framework/branch_grace.py`, `scripts/automation/readopt.py` constant line, `scripts/framework/framework_consumer_files.txt`, tests) |
| **Description** | #2629 started signal counts only the newest live attempt (grace-bounded) |
| **Date** | 2026-12-11 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH |
| **Human review status** | ⬜ Pending |

---

## Prompt

```
Implement HOS issue #2629 slice 1 (selector items 1, 2 and 4; item 3, the
cycle-branch-counts KEEP-reason metric, is a later slice and out of scope).
Risk tier: HIGH (architect triage). Protected surface: scripts/framework/**.

Problem: scripts/framework/select_work_candidates.py _started_stages() marks an
open issue as started (stage 0) when ANY local worker-<N>-* branch has content
not on origin/main. About 70 old unlanded attempt branches (kept on purpose by
readopt reap-orphans rule A1) make their issues jump the queue.

Binding architect ruling (.claudetmp/signoffs/architect-triage-2629.md):

1. Open-PR condition: option (b). Do NOT add any GitHub/pulls read. Issue N is
   stage 0 only if its NEWEST attempt branch is fresh (within grace) and has
   content not on origin/main. The zero-request contract stays. Record the
   omission of the issue's "or has an open PR" condition as a deliberate
   deviation in the module docstring (a worker-authored open PR already blocks
   new work via the New-work directive; the only lost case falls back to plain
   priority order, which is pre-#2155 behaviour).
2. Newest attempt, per issue N over local refs/heads/worker-<N>-*: primary key
   is the creation stamp in the name suffix -(\d{12})-(\d+)$ (YYMMDDHHMMSS,
   UTC). A missing/unparseable suffix, or one more than 300 s in the future,
   ranks below every valid one. Ties go to the later activity time, then the
   greatest refname. Only the newest attempt is evaluated; if it is stale or
   landed, N is not started (no fallback to an older branch).
   Activity time = max(committer date, last reflog update), each ignored if
   more than 300 s in the future. Committer date via %(committerdate:unix) in
   the existing for-each-ref format; reflog via
   git log -g -1 --date=unix --format=%gd parsed with @\{(\d+)\}$ (same as
   reap-orphans); a failure of that per-branch reflog call means "reflog time
   missing", NOT a _GitFailure. Fresh iff now - activity < DEFAULT_GRACE_DAYS*86400
   (strict, same as reap). No usable time => stale. Ownership-record mtime is
   deliberately not used. Order: parse names (free) -> age check -> merge-tree
   only on the fresh newest branch. for-each-ref / rev-parse / merge-tree
   failures keep the existing all-unstarted path with the single existing WARN.
   Make `now` injectable for tests.
3. New shipped stdlib-only module scripts/framework/branch_grace.py holding
   DEFAULT_GRACE_DAYS = 7 plus small helpers parse_attempt_stamp(name) and
   newest_activity(stamps, now, skew=300). Add it to
   scripts/framework/framework_consumer_files.txt next to the selector.
   readopt.py replaces its literal with
   `from scripts.framework.branch_grace import DEFAULT_GRACE_DAYS` (name stays
   importable from readopt). Leave DEFAULT_GRACE_SECS alone. The selector must
   NOT import scripts.automation.* (readopt is not shipped to consumers).
4. Observability on stderr in the module's existing _emit style; stdout (parsed
   contract) unchanged; no audit-log write:
   - one `INFO started issue=#<N> branch=<name> age_days=<d>` per started issue
   - one `INFO started-ignored n=<k> stale=<a> superseded=<b> landed=<c> branches=<first 10>(+<m> more)`
     summary; the 10-name cap is mandatory.
   - CWE-117: print a branch name only if it fully matches [A-Za-z0-9._/@+-]+,
     else `<unsafe-name>`.
5. Rewrite the docstring paragraph about `stage` (lines ~37-47) to state the
   newest-attempt rule, the grace rule, the open-PR deviation and the
   unchanged fail-safe.

Required tests (minimum): stale newest -> not started (stale); fresh newest ->
started + INFO line; older fresh + newer stale -> not started, older counted
superseded; fresh newest already on main -> not started (landed); future
committer date + future name stamp on a stale branch -> not started; suffixed
beats unsuffixed, full tie falls to refname; reflog failure on one branch ->
committer date only, no WARN; for-each-ref or merge-tree failure -> existing
all-unstarted path, one WARN, same exit code, stdout byte-identical; activity
exactly grace*86400 old -> stale; readopt.DEFAULT_GRACE_DAYS is
branch_grace.DEFAULT_GRACE_DAYS and readopt has no grace literal 7; importing
the selector loads no scripts.automation.* module (subprocess -I, sys.modules);
branch_grace.py is in the ship-set; ignored line caps at 10 names and prints
<unsafe-name>; computing stages makes no gh call. Write tests that kill
mutants of the boundary comparisons and the 300 s skew from the first round.
Do not touch anything outside the files named above.
```

## Constraints Specified

- Python stdlib only in the new module; no new dependencies.
- No GitHub/API requests added to the stage signal; stdout contract unchanged; exit codes unchanged.
- Selector must not import `scripts.automation.*`.
- CWE-117 sanitisation and a 10-name cap on logged branch names.
- Scope limited to the selector, the new module, readopt's constant line, the ship-set line and tests.

## Refinement History

v1: brief derived from the #2629 issue body plus the binding architect triage ruling (option (b) on the open-PR condition).

## Human Review Notes

<!-- After human review, record findings here. -->

---

## Reproducibility Check

To verify this prompt still produces equivalent output in a new session:
1. Open a fresh Claude Code session
2. Paste the prompt above verbatim
3. Compare key logic paths against `scripts/framework/select_work_candidates.py` and `scripts/framework/branch_grace.py`
4. Note any drift in a new version artifact (`select_work_candidates.v6.md`)
