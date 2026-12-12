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
