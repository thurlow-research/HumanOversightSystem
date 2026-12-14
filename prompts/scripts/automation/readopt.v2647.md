# Prompt Artifact — readopt.py (#2647 S1: owner-only keep-state dir, coherent snapshot, tip-matched tally, test setup skips)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/readopt.py` (`keep_state_path`, `_open_keep_dir`, `_write_keep_state`, `_read_keep_state`, `_counted_local_branches` + new snapshot helper, `_keep_tally`, `record_keep_state`), `tests/automation/test_readopt.py`, `docs/CRON-SETUP.md` §5b keep-state wording |
| **Description** | Issue #2647 slice 1: findings 1 (CWE-732), 2 (CWE-362), 3 (CWE-367) and the s6/s13 chown setup skip. Findings 4 (CWE-345 `--keep` provenance) and comment item 5 (split thresholds) are a later slice. |
| **Date** | 2026-12-12 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (validated: composite 0.5174 MEDIUM, `diff_size` tier floor HIGH; the brief below was written at the MEDIUM `.py` floor and its trailer block was raised to HIGH on amend) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief (verbatim):

```
You are implementing GitHub issue #2647 SLICE 1 in the HOS repo (cwd = the Worker clone
root), on the already-checked-out branch
worker-2647-keep-state-hardening-s1-261212205001-1176305. Do NOT create, switch, stash or
reset branches; do NOT run `git stash`, `git checkout` or `git reset`. Do NOT edit any file
under .claude/agents/ or bootstrap/. Do not file issues, post comments or change labels.

CONTEXT. scripts/automation/readopt.py `reap-orphans` writes an informational one-line
tally (`REAP-KEEP v=1 ...`) that `branch-counts` reads and appends as four keep_* fields.
The tally NEVER feeds a reap decision, deletion, the deletion order, the reap budget, a
printed reap line (KEEP/WOULD-REAP/REAPED/SUMMARY) or an exit code. HARD CONSTRAINT: none of
those may change in this slice (a change would re-tier the work CRITICAL). The BRANCH-COUNTS
line format and the REAP-KEEP file line format are also unchanged.

IMPLEMENT (all in scripts/automation/readopt.py unless noted):

1. CWE-732 — owner-only state directory.
   a. `keep_state_path` returns `<git-common-dir>/hos/keep-state/reap-keep.state`
      (i.e. store_dir(...).parent / "keep-state" / "reap-keep.state"). Update the module
      docstring line ~23 and the comment/docstrings that name the old path.
   b. `_open_keep_dir` becomes STRICT: refuse (PermissionError "bad-dir") unless the fd is a
      directory, st_uid == os.geteuid(), and (st_mode & 0o077) == 0. Drop the
      "group-writable but own gid" allowance entirely. Keep O_NOFOLLOW|O_DIRECTORY|O_CLOEXEC.
      The same function is used by both the writer and the reader (validate on both).
   c. Writer: create the state directory (path.parent) with mode 0o700 when absent
      (FileExistsError -> continue to the strict open). Do not create its parents beyond
      what the writer does today for `hos/` itself: if `hos/` (path.parent.parent) is
      absent, create it 0o700 as today's writer did for its directory; never chmod an
      existing `hos/` (it belongs to branch_ownership.sh and may legitimately be 0775).
      An existing state dir with any group/other bit set -> one
      `readopt: keep-state not written: bad-dir` stderr line, nothing written (do NOT chmod
      it to repair; refusal is the safe behaviour).
   d. Migration: the legacy file `<git-common-dir>/hos/reap-keep.state` is NOT read and NOT
      migrated (the tally is fully recomputed by every reap-orphans run, so the next run
      repopulates the new location; reading the legacy file would trust the very
      group-writable directory this fix stops trusting). Do not delete it either. State
      this in the keep_state_path docstring.
   e. Residual to state in a comment: a member of a shared group can still rename the whole
      `keep-state/` entry inside a group-writable `hos/` and later restore it, replaying an
      older tally; the replay carries its own true `at=` stamp, so `keep_age_m` exposes it.

2. CWE-362 — one coherent snapshot.
   Add a helper (e.g. `_local_branch_snapshot(git)`) that performs the three reads
   (`for-each-ref --format=%(refname) %(objectname) refs/heads/`, `symbolic-ref --quiet
   --short HEAD` with the existing rc 0/1 handling, `worktree list --porcelain`) and returns
   the counted branches as an ordered list of (name, tip) pairs, applying exactly today's
   exclusions (protected names, current branch, worktree-checked-out branches). To make it
   coherent: take the full raw view (refs+tips, current, worktree set) twice in a row and
   accept only if both views are identical; otherwise retry, at most 3 attempts total. If no
   two consecutive views agree, raise GitError("unstable branch snapshot"). Any listing
   failure still raises GitError as today. `_counted_local_branches` keeps its name and
   contract (list of names) and is implemented on top of the helper, so `branch-counts`
   (`_local_branch_count`) gets the same coherence (an unstable view -> local=unknown via the
   existing GitError path). Update its docstring.

3. CWE-367 — match decisions on name AND tip.
   `_keep_tally` takes the snapshot as (name, tip) pairs. A counted ref whose local decision
   exists but whose `d.ref.tip` differs from the snapshot tip is counted as `other` (it was
   advanced or recreated after classification). Everything else keeps today's mapping. Update
   the docstring. `record_keep_state` passes the snapshot from the new helper. The
   KEEP_STATE_REASONS vocabulary does not change.

4. Tests (tests/automation/test_readopt.py):
   a. Update existing keep-state tests to the new path/layout and the strict mode policy
      (fixtures that make the state dir must make it 0o700; tests that asserted a
      group-writable own-gid directory is ACCEPTED must now assert it is REFUSED with the
      bad-dir line). Keep test names stable where the behaviour is unchanged.
   b. `test_s6_group_writable_directory_with_foreign_gid_is_refused` and
      `test_s13_foreign_gid_directory_that_is_not_group_writable_is_accepted`: wrap the
      setup `os.chown(..., -1, gid)` so that PermissionError/OSError -> pytest.skip with a
      reason naming the unmapped-gid user-namespace case. (s13's expectation under the strict
      policy: a 0o700 dir with a foreign gid is still ACCEPTED, since no group bit is set.)
   c. New discriminating tests, each of which must FAIL on the pre-change code:
      - group-writable state dir with own gid is refused by writer (nothing written,
        one bad-dir line) and by reader (keep fields unknown, reason=bad-dir);
      - group-readable/executable (0o750) state dir refused (any 0o077 bit);
      - writer creates `keep-state/` 0o700 under an existing 0o775 `hos/` and does not
        chmod `hos/`;
      - a legacy `hos/reap-keep.state` is ignored by branch-counts (keep fields unknown when
        only the legacy file exists);
      - snapshot coherence: a fake GitRunner whose for-each-ref output changes between the
        first and second read but is stable afterwards yields the stable view; one that
        changes on every read raises GitError and, through record_keep_state, writes no
        state and changes neither rc nor stdout of reap-orphans;
      - tip mismatch: a local branch classified (e.g. would-reap in dry-run, and a KEEP
        reason in a real run) whose tip changes before publication is tallied `other`.
   d. Pin that stdout of reap-orphans (dry-run and real) is byte-identical with and without
      keep_state set, if an equivalent test does not already exist.

5. docs/CRON-SETUP.md §5b (lines ~306, ~404, ~633): update the path to
   `<git-common-dir>/hos/keep-state/reap-keep.state` and the bad-dir conditions (the
   `keep-state/` directory must be owned by the running user with no group or other
   permission bits; the old "group-writable with a foreign group" wording goes). Mention that
   the legacy `hos/reap-keep.state` is ignored and is repopulated in the new location by the
   next reap. Keep the edit minimal.

PROCESS. Read the code first (keep-state block ~lines 1764-2020, record_keep_state ~1641,
_counted_local_branches ~2238, branch_counts ~2302, and the tests from ~5146). Run
`scripts/oversight/.venv/bin/python -m pytest tests/automation/test_readopt.py -q` until
green, and `black`/`ruff` via that venv if present. Then commit ONCE with message:

  fix(#2647): owner-only keep-state dir, coherent branch snapshot, tip-matched keep tally (S1)

  <2-4 line body>

  Prompt-Artifact: prompts/scripts/automation/readopt.v2647.md
  AI-Model: claude-opus-5-5
  AI-Risk: MEDIUM
  Supervised-by: ScottThurlow

(the trailers must be ONE contiguous block at the very end, no blank lines inside it; do
not use a closing keyword like "closes #2647"). Include the already-present untracked file
prompts/scripts/automation/readopt.v2647.md in the commit. Report: files changed, test
counts, every place you deviated from this brief and why, and your self-flag
(RISK/CONFIDENCE/BLAST RADIUS per AGENTS.md).
```

## Round 2 prompt (after code-review round 1, advisories 1 and 2)

The worker dispatched the `coder` subagent again with this brief (verbatim):

```
Round 2 of #2647 S1 on the already-checked-out branch
worker-2647-keep-state-hardening-s1-261212205001-1176305 (head 5bab0b2f7). Same rules as
round 1: no git stash/checkout/reset, no branch changes, no edits under .claude/agents/ or
bootstrap/, no issues/comments/labels.

Code review round 1 APPROVED with two advisories to fix now:

A. REGRESSION (CWE-61, re-opens part of #2644): the old _open_keep_dir opened `hos/` itself
   with O_NOFOLLOW and refused a symlinked `hos/`. Now only `keep-state/` is opened with
   O_NOFOLLOW, so a symlinked `hos/` is followed by path resolution. Fix in
   scripts/automation/readopt.py so that BOTH writer and reader:
   1. open `hos/` (path.parent.parent) with O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC and
      refuse (bad-dir) unless it is a directory owned by the euid and NOT other-writable
      (group-writable `hos/` stays acceptable: it is branch_ownership.sh's 0775 directory);
      the writer creates `hos/` 0o700 first only when absent, as today;
   2. create (writer only, os.mkdir(name, 0o700, dir_fd=hos_fd); FileExistsError ->
      continue) and open `keep-state` RELATIVE to that hos dirfd (os.open(name, flags,
      dir_fd=hos_fd)) with O_NOFOLLOW, applying the strict check (euid owner,
      mode & 0o077 == 0);
   3. close the hos dirfd once the keep-state dirfd is obtained; every later operation stays
      relative to the keep-state dirfd as today.
   An absent `hos/` or `keep-state/` on the reader side stays silent (returns None) as today.
   Keep the docstrings and docs/CRON-SETUP.md accurate: the bad-dir conditions now name
   both `hos/` (symlink, not owned by the user, other-writable) and `keep-state/` (symlink,
   not owned by the user, any group or other bit).
B. Tests (tests/automation/test_readopt.py), each must fail on head 5bab0b2f7:
   - symlinked `hos/` (pointing at a 0o700 dir the user owns that contains a valid
     keep-state/reap-keep.state) is refused by the writer (one bad-dir line, nothing
     written through the link) and the reader (reason=bad-dir, keep fields unknown);
   - other-writable `hos/` refused both ways;
   - neither `hos/` nor `keep-state/` exists: the writer creates both 0o700 and writes the
     state (kills a "drop the hos mkdir" mutant);
   - reader refusal of a 0o770 own-gid keep-state dir asserted at the branch-counts level
     (all four keep fields unknown and the bad-dir stderr line).

Run `scripts/oversight/.venv/bin/python -m pytest tests/automation/test_readopt.py -q -p
no:cacheprovider > .claudetmp/coder2647-r2.log 2>&1` (single command, then Read the log)
until green, run black via the venv on the two .py files. Then make ONE new commit (do not
amend) with subject
  fix(#2647): refuse a symlinked hos/ again and open keep-state relative to it (S1 r2)
a 1-3 line body, and the trailer block as the last lines, contiguous:
  Prompt-Artifact: prompts/scripts/automation/readopt.v2647.md
  AI-Model: claude-opus-5-5
  AI-Risk: HIGH
  Supervised-by: ScottThurlow
Include the modified prompts/scripts/automation/readopt.v2647.md in that commit. Report
files, test result, deviations, and self-flag.
```

## Round 3 prompt (after the first full-range second review, Codex CWE-732)

The worker dispatched the `coder` subagent again with this brief (verbatim):

```
Round 3 of #2647 S1 on the already-checked-out branch
worker-2647-keep-state-hardening-s1-261212205001-1176305 (head 31668faea). Same rules as
before: no git stash/checkout/reset, no branch changes, no edits under .claude/agents/ or
bootstrap/, no issues/comments/labels.

The first full-range Codex second review raised a valid medium CWE-732 at
scripts/automation/readopt.py ~1865 (_open_keep_dir): the round-2 hos/ check accepts a
group-writable hos/ whose group is NOT the running user's effective gid. The pre-#2647 code
refused that case (group-writable only when st_gid == os.getegid()). Members of a foreign
group with write+search on a non-sticky hos/ can rename keep-state/ to suppress the tally or
restore an older one.

Fix:
1. In _open_keep_dir, the hos/ check refuses (PermissionError "bad-dir") when hos/ is not a
   directory, not owned by the euid, other-writable (0o002), OR group-writable (0o020) with
   st_gid != os.getegid(). Keep everything else as is (O_NOFOLLOW, relative keep-state open,
   strict 0o077 keep-state check).
2. Update the _open_keep_dir and _write_keep_state docstrings: the residual is now limited to
   members of the running user's OWN effective group when that group is shared (a
   user-private group, the usual Linux default and the live layout, has no other members);
   they can rename keep-state/ inside a group-writable hos/ and restore it later, replaying
   an older tally whose true at= stamp keep_age_m still shows. Closing it fully needs a
   parent no group can write, which would change branch_ownership.sh's hos/ layout; it stays
   tracked on #2647.
3. docs/CRON-SETUP.md §5b bad-dir wording: hos/ is refused when it is a symlink, not owned by
   the running user, other-writable, or group-writable with a group other than the running
   user's. Minimal edit.
4. Tests (tests/automation/test_readopt.py), using the existing chown-or-skip helper for any
   foreign-gid setup:
   - group-writable (0o770/0o775) hos/ with a foreign gid is refused by the writer (one
     bad-dir line, nothing written) and the reader (reason=bad-dir; keep fields unknown at
     branch-counts level);
   - a foreign-gid hos/ that is NOT group-writable (0o755) is still accepted;
   - the existing own-gid 0o775 hos/ acceptance (s5c) still passes.
   The first test must fail on 31668faea.

Run `scripts/oversight/.venv/bin/python -m pytest tests/automation/test_readopt.py -q -p
no:cacheprovider > .claudetmp/coder2647-r3.log 2>&1` (single command, then Read the log)
until green, run black via the venv on the two .py files. Then make ONE new commit (do not
amend) with subject
  fix(#2647): refuse a foreign-group-writable hos/ again (S1 r3, Codex CWE-732)
a 1-3 line body, and this trailer block as the last lines, contiguous, nothing after it:
  Prompt-Artifact: prompts/scripts/automation/readopt.v2647.md
  AI-Model: claude-opus-5-5
  AI-Risk: HIGH
  Supervised-by: ScottThurlow
Include the modified prompts/scripts/automation/readopt.v2647.md in that commit. Report
files, test result, deviations, and self-flag.
```

## Round 4 prompt (re-entry after the bounce of PR #2651, human ruling A on #2647, Codex CWE-362 + CWE-732)

The worker dispatched the `coder` subagent with this brief (verbatim):

```
You are implementing GitHub issue #2647 SLICE 1, ROUND 4 (re-entry after the overseer bounce
of PR #2651; the human ruled option A on #2647 at 2026-12-13T03:40:57Z: one more batched
round to fix the two Codex findings below). cwd = the Worker clone root, on the
already-checked-out branch worker-2647-keep-state-hardening-s1-reentry-261213035002-2179488.
Do NOT create, switch, stash or reset branches; do NOT run `git stash`, `git checkout` or
`git reset`. Do NOT edit any file under .claude/agents/ or bootstrap/. Do not file issues,
post comments or change labels.

HARD CONSTRAINT (unchanged): the keep tally and the branch counts are informational. No reap
decision, deletion, deletion order, reap budget, printed reap line (KEEP/WOULD-REAP/REAPED/
SUMMARY) or exit code may change. The REAP-KEEP file line format is unchanged. KEEP EVERY
EXISTING REFUSAL when restructuring a permission check (earlier rounds regressed the
symlinked-hos/ and foreign-gid refusals; those tests must still pass or be moved to the new
parent with the same meaning).

FINDING A (Codex CWE-362, introduced by this slice). `_local_branch_snapshot`
(scripts/automation/readopt.py ~2290) compares the raw views INCLUDING tips before the
exclusions are applied. Tip churn on any branch (including excluded/protected ones) across
`_SNAPSHOT_ATTEMPTS` reads raises GitError("unstable branch snapshot"); `_local_branch_count`
then returns (None, None), and `branch_counts` computes over from known values only, so a
`--local-only` overseer run prints `local=unknown ... over=0` and the WARN is lost.
Fix:
1. Counting (`_counted_local_branches`, used by `_local_branch_count`) must judge stability
   on the FILTERED NAME SET only (names after protected/current/worktree exclusions), never
   on tips. Tip churn alone must not make `local` unknown. Keep the bounded retry. The
   reap-keep tally path that needs tips (`_local_branch_snapshot` callers in the tally) keeps
   its tip-matched behaviour; if the cleanest way is a name-only helper beside the existing
   snapshot, do that. Do not change what is counted.
2. An unknown count must never read as `over=0`. In `branch_counts`, when no applicable count
   is known (local unknown and either --local-only or remote unknown), print `over=unknown`
   on the BRANCH-COUNTS line instead of `over=0`, and print one extra line
   `WARN: branch count unknown <fields> <keep_fields> (#2647)` (through `_redact`, like the
   existing WARN). When at least one known count exceeds the threshold, behaviour is as
   today (over=1 + the existing WARN). When some counts are known and none exceeds, over=0
   as today. Still always return 0. Update the docstring and docs/CRON-SETUP.md §5b (the
   `over` description near the BRANCH-COUNTS / keep_* text, ~line 620-640) minimally.
   Grep bin/, scripts/, bootstrap/ and tests/ for any parser of `over=` and keep it working.

FINDING B (Codex CWE-732, residual). keep-state/ lives inside `<git-common-dir>/hos/`, which
branch_ownership.sh creates with `mkdir -p` under the caller's umask (0775 on this machine,
own user-private group). Members of the running user's own effective group, if shared, can
rename keep-state/ inside hos/ and restore it later, replaying an old tally. Fix by giving
keep-state a parent that only the repo owner controls:
1. `keep_state_path` returns `<git-common-dir>/hos-keep-state/reap-keep.state` — the 0700
   keep-state directory is a DIRECT child of the git common dir, no longer under hos/. hos/ is
   no longer touched or checked by the keep-state code at all (no mkdir of hos/, no hos/
   check) — branch_ownership.sh keeps owning hos/.
2. `_open_keep_dir`: open the git common dir with O_NOFOLLOW|O_DIRECTORY and require it to be
   a directory owned by the euid and not other-writable (0o002). Group-write on the git
   common dir is accepted and documented as the trust boundary: anyone who can write the
   git common dir can already rewrite refs, hooks and config, i.e. control the repository;
   the keep tally cannot be protected from them and that is out of scope. Then create
   (writer only, 0700) and open `hos-keep-state` relative to that fd with O_NOFOLLOW; it
   must be a directory owned by the euid with NO group or other bit (0o077), exactly as the
   current keep-state check. Remove the `st_gid != os.getegid()` exception and the
   `os.mkdir(path.parent.parent, 0o700)` call (the git common dir always exists).
3. The legacy locations `<git-common-dir>/hos/reap-keep.state` (shipped on main by #2629)
   and `<git-common-dir>/hos/keep-state/` (never shipped) are ignored; the next reap
   repopulates the new location. Do not delete them.
4. Update the `_open_keep_dir`, `_write_keep_state`, `_read_keep_state`, `keep_state_path`
   docstrings and the module header line (~line 23): the own-group rename residual is closed
   for hos/; state the git-common-dir trust boundary instead. Update docs/CRON-SETUP.md (lines
   ~306, ~404, ~633) for the new path and the bad-dir conditions (git common dir is a
   symlink [it is opened O_NOFOLLOW], not owned by the running user, or other-writable;
   hos-keep-state is a symlink, not owned, or has any group/other bit). Minimal edits.

TESTS (tests/automation/test_readopt.py). Update existing keep-state tests for the new path
(several build `hos/keep-state` paths by hand; grep `keep-state`, `keep_state`, `"hos"`).
Add:
  - tip churn on every read (e.g. a git runner wrapper that changes a tip between reads, or
    a branch whose tip is rewritten each read) leaves `local` a number, not unknown — must
    FAIL on c2b1071a2;
  - name churn that never stabilises → `local=unknown`, and with --local-only the line shows
    `over=unknown` plus the `WARN: branch count unknown` line; with a known remote count
    under the threshold, over=0 and no unknown WARN;
  - a group-writable hos/ with a foreign gid (or own gid) no longer affects the keep-state
    writer/reader (state written and read back) — the tally lives outside hos/;
  - the git common dir other-writable → writer bad-dir and reader reason=bad-dir;
  - hos-keep-state with a group bit, a symlinked hos-keep-state, a foreign-owned one (use the
    existing chown-or-skip helper) → refused, as the existing keep-state tests did;
  - the legacy hos/reap-keep.state and hos/keep-state/reap-keep.state are ignored.
Also fix agy's LOW from the last run: test_u3's "absent" case must actually exercise the
"parent exists, hos-keep-state absent" path (reader silent, keep fields unknown).

Run `scripts/oversight/.venv/bin/python -m pytest tests/automation/test_readopt.py -q -p
no:cacheprovider > .claudetmp/coder2647-r4.log 2>&1` (single command, then Read the log)
until green, then black via the venv (`scripts/oversight/.venv/bin/black`) on the two .py
files, then ruff (`scripts/oversight/.venv/bin/ruff check`) on them. Then make ONE new commit
(do not amend) with subject
  fix(#2647): count filtered names only and move keep-state out of hos/ (S1 r4, ruling A)
a 1-3 line body, and this trailer block as the last lines, contiguous, nothing after it:
  Prompt-Artifact: prompts/scripts/automation/readopt.v2647.md
  AI-Model: claude-opus-5-5
  AI-Risk: HIGH
  Supervised-by: ScottThurlow
Include the modified prompts/scripts/automation/readopt.v2647.md (already edited by the
worker; do not change it) in that commit. Never write "closes/fixes/resolves #N" anywhere.
Report: files, test result (pass/fail counts), deviations from this brief, and your
self-flag (RISK/CONFIDENCE/BLAST RADIUS per AGENTS.md).
```

## Round 4b instruction (worker, same coder instance)

> Worker decision: bin/** is a protected surface (scripts/framework/protected_surfaces.txt) and this slice must not touch it. Amend Finding A part 2 as follows: do NOT introduce over=unknown. The BRANCH-COUNTS line keeps over=<0|1> exactly as on main (so bin/hos-cron's _BC_RE and its audit event stay unchanged; that event already carries local=unknown beside over). Keep the extra line `WARN: branch count unknown <fields> <keep_fields> (#2647)` printed (through _redact) when no applicable count is known (local unknown and either --local-only or remote unknown), so the unknown case is never silent. Revert bin/hos-cron and the test copy BC_RE to their c2b1071a2 content; adjust the tests and docs/CRON-SETUP.md accordingly (over stays 0|1; document that over=0 with local=unknown is accompanied by the unknown WARN). Keep everything else. Rerun the same pytest command (log .claudetmp/coder2647-r4b.log), black, ruff, then make ONE new commit (do not amend) with subject
>   fix(#2647): keep over 0/1 and warn on an unknown count instead (S1 r4b)
> same 4-line trailer block as before, contiguous at the end. Also append to prompts/scripts/automation/readopt.v2647.md a short section "## Round 4b instruction (worker, same coder instance)" quoting this message verbatim, and include it in the commit. Report briefly.

## Round 4c instruction (worker, same coder instance)

> Worker, round 4c (same coder instance), from the risk-assessor's brief:
> 1. The ruling says an unknown count must never read silently as over=0. Print the `WARN: branch count unknown <fields> <keep_fields> (#2647)` line whenever ANY applicable count is unknown (local unknown; or remote unknown when not --local-only), not only when all are unknown — independent of over. If over=1 as well, print both WARNs (existing threshold WARN first). Update test v3 (local unknown, known remote under threshold → over=0 AND the unknown WARN), keep a test where all known and under threshold → no unknown WARN, and add one where local known + remote unknown → the unknown WARN. Update the branch_counts docstring and docs/CRON-SETUP.md wording.
> 2. The `_write_keep_state` docstring claims "Nobody else can rename or replace it" — overstated: anyone who can write the git common dir (e.g. a member of a shared group on a group-writable .git) can rename hos-keep-state and replay an older tally. State that precisely as the trust boundary (they already control refs, hooks and config; a replay keeps its true at= stamp, so keep_age_m exposes it). Check every docstring/doc sentence you touched for the same overclaim.
> 3. docs/CRON-SETUP.md says keep_total equals local "of the same moment"; since local and the tally come from separate reads, soften to "equals the local count at the time of that reap" or similar, minimal.
> Run the same pytest command (log .claudetmp/coder2647-r4c.log), black, ruff. Append "## Round 4c instruction (worker, same coder instance)" with this message verbatim to prompts/scripts/automation/readopt.v2647.md. Make ONE new commit (no amend), subject `fix(#2647): warn on any unknown branch count; state the git-dir trust boundary (S1 r4c)`, same 4-line trailer block contiguous at the end. Report briefly.

## Round 5 prompt (second ruling A on #2647, 2026-12-13T07:38:09Z: keep-tally snapshot compares filtered pairs, Codex CWE-362)

The worker dispatched the coder subagent with this brief (verbatim):

```
You are implementing GitHub issue #2647 SLICE 1, ROUND 5 (the human ruled option A on #2647 a second time at 2026-12-13T07:38:09Z: one more code-review round to fix the single remaining CWE-362 gap below). cwd = <Worker clone root> [absolute home path redacted by the worker for the portability gate], on the already-checked-out branch worker-2647-keep-state-hardening-s1-r7-261214063501-3771881 (it already contains origin/main merged in). Do NOT create, switch, stash or reset branches; do NOT run `git stash`, `git checkout` or `git reset`. Do NOT edit any file under .claude/agents/, bin/ or bootstrap/. Do not file issues, post comments or change labels.

HARD CONSTRAINT (unchanged from earlier rounds): the keep tally and branch counts are informational. No reap decision, deletion, deletion order, reap budget, printed reap line (KEEP/WOULD-REAP/REAPED/SUMMARY), BRANCH-COUNTS line format or exit code may change. REAP-KEEP file line format is unchanged. Keep every existing refusal and every existing test passing (adjust a test only if it asserts the exact old behaviour being fixed, and say which).

THE GAP (Codex MEDIUM CWE-362 + agy LOW, final two-vendor run step2647-20261213T050602, verified by the worker):
scripts/automation/readopt.py `_local_branch_snapshot` (~line 2283-2297), used only by the keep-tally path `record_keep_state` (~line 1646), judges stability by comparing the UNFILTERED raw view from `_raw_branch_view` (all refs/heads with tips, plus current branch and worktree set) before it filters. So tip churn on an EXCLUDED branch (a protected branch such as `main`, the current branch, or a worktree-checked-out branch) during the 3 attempts exhausts `_SNAPSHOT_ATTEMPTS` and raises GitError("unstable branch snapshot"), and the tally write is skipped even though the counted set is stable. `_counted_local_branches` (~2300-2316) was already fixed the same way for names only.

FIX (one function, plus a small shared helper if you like):
- `_local_branch_snapshot` must compare the FILTERED, SORTED (name, tip) pairs of two consecutive reads: i.e., apply the same exclusion (is_protected_branch, current branch, worktree-checked-out) to each read, then compare. Accept when equal; at most `_SNAPSHOT_ATTEMPTS` attempts; otherwise raise GitError("unstable branch snapshot") exactly as now. Tip churn on a COUNTED branch must still make a view unstable (the tally is tip-matched, CWE-367 — keep that).
- Note that changing the current branch or worktree set can change which names are filtered; comparing the filtered pair lists covers that correctly.
- Optional (code-review advisory from round 6): factor the exclusion filter into one private helper used by both `_local_branch_snapshot` and `_counted_local_branches`, so the two cannot drift. Keep it minimal.
- Update the two docstrings so they are accurate (the `_counted_local_branches` docstring currently says tip churn "including on excluded branches" matters only for the tally path — fix wording so both are true after the change).

TESTS (tests/automation/test_readopt.py, near the existing #2647 S1 tests; there are helpers `_flaky_listing`, `_tip_churning(real, only=...)`, `make_branch`, `_FOR_EACH_REF`):
- New test: tip churn on the protected `main` alone (e.g. `_tip_churning(..., only="main")`) on every read → `_local_branch_snapshot` returns the counted pairs (does NOT raise) and equals the stable snapshot.
- New test: tip churn on the current branch / a worktree-checked-out excluded branch alone → same, no raise (pick whichever the helpers make practical; at least the current-branch case if `main` is not the current branch in the fixture — check).
- New test: record_keep_state end to end (via the reap-orphans path the existing t4 test uses) with excluded-branch churn writes the keep-state (no "keep-state not written" line) — model it on test_t4_unstable_snapshot_writes_no_state_and_changes_nothing_else.
- Existing test_v1 (every branch churns, including the counted worker-1-young) must still raise for `_local_branch_snapshot`; existing t2/t3/t5b-style attempt-cap tests must still pass.

RUN: `scripts/oversight/.venv/bin/python -m pytest tests/automation/test_readopt.py -q -p no:cacheprovider > .claudetmp/coder2647-r5.log 2>&1` (one command, then read the log; all must pass with TMP_HYGIENE leaks=0). Then `scripts/oversight/.venv/bin/black scripts/automation/readopt.py tests/automation/test_readopt.py` and `scripts/oversight/.venv/bin/ruff check scripts/automation/readopt.py tests/automation/test_readopt.py` (if those binaries don't exist there, find black/ruff on PATH).

PROMPT ARTIFACT: append to prompts/scripts/automation/readopt.v2647.md a section headed exactly `## Round 5 prompt (second ruling A on #2647, 2026-12-13T07:38:09Z: keep-tally snapshot compares filtered pairs, Codex CWE-362)` followed by the line `The worker dispatched the coder subagent with this brief (verbatim):` and this entire brief inside a ``` fence.

COMMIT: stage only scripts/automation/readopt.py, tests/automation/test_readopt.py and prompts/scripts/automation/readopt.v2647.md (git add with explicit paths; never `git add -A` — there are many untracked audit/log files that must NOT be committed). Make ONE commit with subject
  fix(#2647): keep-tally snapshot judges stability on the filtered pairs (S1 r5, ruling A)
a short body, and then exactly this contiguous trailer block at the end, preceded by one blank line and with no blank lines inside it:
Prompt-Artifact: prompts/scripts/automation/readopt.v2647.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow

Report: the commit SHA, the diff summary (functions changed, tests added), the pytest pass/fail counts and TMP_HYGIENE line, black/ruff results, and any existing test you had to change and why.
```

Note (worker): the coder first recorded a condensed paraphrase here; the worker replaced it with the verbatim brief above before any review anchored on the commit.
