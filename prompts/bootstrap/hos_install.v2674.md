# Prompt Artifact — hos_install.sh --prune archive retention without line parsing (#2674)

| Field | Value |
|---|---|
| **Generated file** | `bootstrap/hos_install.sh` (+ `tests/framework/test_install_archive_retention.py`) |
| **Description** | #2674 (CWE-22): replace the `ls -dt … \| tail \| while read; rm -rf` archive-retention pipeline with a NUL-free, line-free enumeration that deletes only verified direct-child `removed-in-*` directories of `.hos-archive/`, plus a regression test. |
| **Date** | 2026-12-17 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (validated by risk-assessor; worker-declared HIGH) |
| **Human review status** | ⬜ Pending |

---

## Worker design decisions (bind the coder)

1. **Python enumeration, not shell parsing.** The installer already requires python3 3.10+ (prereq check) and uses inline `python3 - … <<'PYEOF'` helpers. Retention moves into a named shell function `_hos_archive_retention <arch_root> <keep>` whose body runs one inline Python helper. Names come from `os.scandir`, so no name is ever split on a newline and no name can contain `/`.
2. **What may be deleted.** Only a direct child of the archive root whose name starts with `removed-in-`, which is a real directory (`is_dir(follow_symlinks=False)`; symlinks, files and other types are skipped and never deleted). The 2 newest by `st_mtime` (the same ordering `ls -t` used) are kept. Deletion is `shutil.rmtree` on `os.path.join(root, name)`.
3. **Root check.** If the archive root is itself a symlink or not a directory, retention does nothing (warns). Full TOCTOU-proof containment (dir-fd walks) belongs to #2635 and is out of scope; record that as a residual in a short comment.
4. **Best-effort, never fatal.** Retention failure warns and does not abort the install (the old pipeline was also non-fatal). Never prints the raw name of a skipped entry unescaped (use `repr`/`ascii`).
5. **Test exercises the real code.** The test extracts the `_hos_archive_retention` function text from `bootstrap/hos_install.sh` and runs it in bash — no mirrored copy. A static guard asserts the old `ls -dt "$_arch_root"/removed-in-*` form is gone and the call site uses the function.

## Prompt

Dispatched by the autonomous worker to the `coder` subagent (exact text below).

```
Implement HOS issue #2674 (CWE-22) in the Worker clone root (current directory) on branch worker-2674-prune-retention-nul-261217193502-3951547 (already checked out — do not create or switch branches; never git stash or git checkout other refs).

Read first: bootstrap/hos_install.sh around lines 2445-2490 (the `if $PRUNE; then` block; the bug is the retention line
  ls -dt "$_arch_root"/removed-in-* 2>/dev/null | tail -n +3 | while IFS= read -r _old; do rm -rf "$_old"; done
), the worker design decisions in prompts/bootstrap/hos_install.v2674.md (they bind you), and tests/framework/test_install_hos_hardening.py for test style.

Problem: GNU ls prints names literally when piped, so a directory named `removed-in-x<NEWLINE>../../something` under .hos-archive/ splits into two lines; the second becomes an rm -rf operand relative to the caller's cwd and can delete data outside the checkout.

Changes:
1. bootstrap/hos_install.sh: define a top-level function `_hos_archive_retention` (args: archive root, number to keep) near the other helper functions (before first use; it must be extractable as a self-contained `_hos_archive_retention() {` … `}` block at column 0 with no dependency on other installer functions except that it may call `warn` if defined — guard with `declare -F warn` or just print to stderr). Its body runs one inline `python3 - "$root" "$keep" <<'PYEOF'` helper that:
   - returns 0 doing nothing if root is a symlink (os.path.islink) or not a directory, printing a one-line warning to stderr;
   - lists direct children with os.scandir(root); keeps only entries whose name startswith "removed-in-" and entry.is_dir(follow_symlinks=False) is True (symlinks to dirs, files, fifos etc. are never deleted);
   - sorts those by entry.stat(follow_symlinks=False).st_mtime descending (ties broken by name for determinism), keeps the first <keep>, and shutil.rmtree(os.path.join(root, entry.name)) the rest; an rmtree error prints a warning naming the entry with ascii() and continues;
   - exits 0 always for per-entry failures (best-effort, as before).
   Include a short comment: why line-based parsing was unsafe (#2674), and that TOCTOU-proof dir-fd containment is #2635's scope.
   Replace the retention line at the call site with `_hos_archive_retention "$_arch_root" 2 || warn "archive retention failed (non-fatal)"` (keep the existing "Retention: keep the 2 most recent archive sets." comment).
2. New test file tests/framework/test_install_archive_retention.py (pytest, tmp_path only, no network, clean temp). Helper extracts the function text from bootstrap/hos_install.sh with a regex anchored on `^_hos_archive_retention\(\) \{` through the first following line that is exactly `}`, then runs `bash -c '<function text>; _hos_archive_retention "$1" "$2"' _ <root> 2` with cwd set to a separate tmp dir. Tests:
   (a) regression: in a layout tmp/work/target/.hos-archive with three normal removed-in-* dirs (distinct mtimes via os.utime) plus a dir named "removed-in-x\n../../sentinel" (newest mtime is fine), and a sentinel dir at a location that the old code would have resolved relative to cwd (make cwd such that "../../sentinel" points at a real sentinel dir with a file inside) — assert the sentinel and its file survive; the two newest legitimate-or-not removed-in-* dirs are kept and the others deleted, exactly as the rule says. Also add a test showing the OLD pipeline (as a string constant in the test) WOULD delete the sentinel in the same layout, so the test demonstrably fails on the old code (mark it clearly as documenting the bug).
   (b) keeps exactly 2 newest of 4 normal sets; with ≤2 sets nothing is deleted.
   (c) a symlink named removed-in-link pointing at an external dir with content is never deleted and its target survives; a regular file named removed-in-file is untouched; non-matching names (e.g. DO-NOT-USE.md, other-dir) are untouched.
   (d) archive root that is a symlink → nothing deleted in its target, exit 0; missing root → exit 0.
   (e) static guard: installer source no longer contains `ls -dt "$_arch_root"/removed-in-*` and the prune block calls `_hos_archive_retention "$_arch_root" 2`.

Commit with message `fix(#2674): --prune archive retention enumerates without line parsing (CWE-22)` and this trailer block exactly (one contiguous block after one blank line, nothing after it):
Prompt-Artifact: prompts/bootstrap/hos_install.v2674.md
AI-Model: claude-opus-5-5
AI-Risk: MEDIUM
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Include prompts/bootstrap/hos_install.v2674.md in the commit (it already exists; do not edit it).

Verify before committing: scripts/oversight/.venv/bin/python -m pytest tests/framework/test_install_archive_retention.py tests/framework/test_install_hos_hardening.py -q ; shellcheck bootstrap/hos_install.sh (no NEW findings vs origin/main) ; bash -n bootstrap/hos_install.sh. After committing run: bash scripts/oversight/run_gates.sh --diff origin/main and report its summary. Report: files changed, commit SHA, test results, gate result, your self-flag (RISK/CONFIDENCE/BLAST RADIUS).
```

## Follow-up prompt (worker → same coder agent, amended into the first commit)

The worker reviewed the first diff and found that `python3 -` puts the caller's cwd on `sys.path` (CWE-427). Exact text sent:

```
One more change before review (worker decision, same branch, same rules: no stash/checkout). `python3 -` puts the cwd ('') on sys.path, so a `shutil.py` planted in the operator's cwd (e.g. the target checkout root when the installer is run from there) would be imported and executed (CWE-427). Change the helper invocation to `python3 -I - "$1" "$2" <<'PYEOF'` (isolated mode: no cwd/script dir on sys.path, PYTHON* env ignored, no user site) and add a one-line comment saying why. Add a test: cwd contains a `shutil.py` that writes a marker file on import; run retention with 3+ sets; assert the marker file does not exist and retention still worked. Also extend the static guard to assert `python3 -I -` is used in the function. Then black the test, run the same pytest + shellcheck + bash -n, and AMEND the existing unpushed commit (keep the message and trailer block byte-identical). Re-run `bash scripts/oversight/run_gates.sh --diff origin/main` and report the new SHA, test count and gate result.
```

## Unit-test lane

The `unit-test` agent ran 20 manual mutants and added 5 killing tests in a separate commit (`test(#2674): kill surviving retention mutants`). It was given no new behaviour to build.

## Second-review fix prompt (worker → same coder agent, new commit)

agy's full-range second review (`step2674-20261217T201238`) raised one medium and two lows. The worker reproduced the medium (`lstat("link/")` follows the link) and sent all three to the coder:

1. MEDIUM logic-error: strip trailing separators from the root before the `islink` check, refuse an empty root; test `link/` and `link//`.
2. LOW error-handling: wrap per-entry `is_dir`/`stat` in `try/except OSError`, warn with `ascii(entry.name)`, continue.
3. LOW: reject a negative or non-integer keep with a warning and exit 2, deleting nothing.

The coder made one new commit (`fix(#2674): retention normalizes trailing-slash roots, guards per-entry lstat, rejects negative keep (second review)`). Item 2 has a static test only: no portable way exists to make `is_dir`/`stat` raise mid-scan from another process.

## Overseer bounce fix prompt (worker → coder, new commit, 2026-12-17)

The overseer's HIGH second review on `ab71a275b` bounced the PR with codex CWE-367 (finding `ab71a275b21f-F1`): a root or set swapped for a symlink between check and delete redirects deletion. Earlier this was deferred to #2635; the bounce rejects that deferral, and the overseer's dispute path is not yet evaluated (`merge_authority_cli.py` S1b stub), so the worker fixes it here. Exact text sent:

```
Branch worker-2674-retention-dirfd-261217230501-1343520 in <worker-clone> (already checked out; do NOT git stash, git checkout, or switch branches). Fix the overseer bounce finding on PR #2692 (ab71a275b21f-F1, codex, CWE-367): `_hos_archive_retention` in bootstrap/hos_install.sh checks the archive root by path (`os.path.islink`/`isdir`), scans it by path, then deletes `os.path.join(root, name)` with shutil.rmtree by path. A root (or a removed-in-* entry) swapped for a symlink between check and delete redirects the deletion outside the checkout. Make the whole helper fd-anchored so no path is re-resolved after the check:

1. Open the root once: `os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)` (after the existing trailing-slash strip and empty-root refusal). A symlink or non-directory root raises OSError (ELOOP/ENOTDIR/ENOENT) -> print the existing "archive retention skipped: archive root is a symlink or not a directory" message to stderr and exit 0, deleting nothing. Remove the separate islink/isdir path checks (the open IS the check). Close the fd in a finally.
2. Enumerate with `os.scandir(root_fd)`; keep the removed-in- prefix filter, `entry.is_dir(follow_symlinks=False)`, `entry.stat(follow_symlinks=False)`, the per-entry OSError warning with ascii(name), and the (-mtime, name) sort. Keep the keep-count validation exactly as is.
3. Delete each surplus set relative to root_fd, never by path. The installer's floor is Python 3.10 (bootstrap/hos_install.sh ~line 559), so `shutil.rmtree(dir_fd=...)` (3.11+) is NOT allowed. Use `os.fwalk(name, topdown=False, dir_fd=root_fd, follow_symlinks=False)`: in each (dirpath, dirnames, filenames, dfd) unlink filenames with `dir_fd=dfd`; for dirnames, `os.rmdir(d, dir_fd=dfd)` and on NotADirectoryError (a symlink listed as a dir) `os.unlink(d, dir_fd=dfd)` — never follow it. Then `os.rmdir(name, dir_fd=root_fd)`. Before walking, re-verify the entry is still a real directory with `os.stat(name, dir_fd=root_fd, follow_symlinks=False)` + S_ISDIR; if it became a symlink, unlink nothing, warn and continue. Any OSError for one set warns with ascii(name) and continues to the next set (same as today). If `os.fwalk` or dir_fd support for open/unlink/rmdir/stat is missing (`os.fwalk` not in os namespace, or os.open/os.unlink/os.rmdir/os.stat not in os.supports_dir_fd), refuse retention with a stderr warning and exit 0 — never fall back to path-based deletion.
4. Keep `python3 -I -` and the heredoc form. Update the comment block above the function: remove the "Residual: TOCTOU-proof dir-fd containment is #2635's scope" line and say the root and every deletion are fd-anchored (O_NOFOLLOW root, dir_fd-relative walk) so a swapped root or set cannot redirect deletion (CWE-367). Do not touch the call site or anything else in the installer.
5. Tests in tests/framework/test_install_archive_retention.py (same harness: it extracts the real function text from the installer and runs it in bash — reuse its helpers): (a) a removed-in-* set containing a symlink to a directory OUTSIDE the archive (with a sentinel file) is removed while the outside dir and sentinel survive; (b) a set containing nested subdirectories and files is fully removed; (c) the symlinked-root and trailing-slash-symlink-root tests still pass (skipped, nothing outside touched); (d) a static guard asserting the function uses O_NOFOLLOW, dir_fd=, os.fwalk, and does NOT contain `shutil.rmtree(` or `os.path.join(root`; (e) a test that simulates the race deterministically: monkeypatching is impossible across the bash/python boundary, so instead assert via a sitecustomize-free approach of your choice OR, if no deterministic race test is feasible, say so explicitly in your report (do not write a flaky sleep-based test). Update any existing static guard that asserted `shutil.rmtree` or `os.path.islink` is present. black the test file.

Commit as ONE new commit (do not amend or rewrite existing commits) with message `fix(#2674): fd-anchor archive retention so a swapped root cannot redirect deletion (CWE-367, overseer bounce)` and this exact trailer block as one contiguous block after a blank line:
Prompt-Artifact: prompts/bootstrap/hos_install.v2674.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Include prompts/bootstrap/hos_install.v2674.md in the commit (it is already modified in the working tree; do not edit it).

Verify before committing: scripts/oversight/.venv/bin/python -m pytest tests/framework/test_install_archive_retention.py tests/framework/test_install_hos_hardening.py -q ; shellcheck bootstrap/hos_install.sh (no NEW findings vs origin/main) ; bash -n bootstrap/hos_install.sh. After committing run: bash scripts/oversight/run_gates.sh --diff origin/main and report its summary. Report: files changed, commit SHA, test results, gate result, your self-flag (RISK/CONFIDENCE/BLAST RADIUS).
```

### Follow-up after code review (worker → same coder, amended into the fix commit)

code-reviewer APPROVED but noted that on Python 3.10 `os.fwalk` re-opens the set by name without `O_NONBLOCK`, so a set swapped for a FIFO between the S_ISDIR re-check and the walk could block the installer. The worker asked the coder to (1) open each surplus set once with `O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC` relative to the root fd and walk `"."` from that fd (no per-set name re-resolution before the final `rmdir`), dropping the stat re-check; (2) reword the empty-root message to "archive root is empty"; (3) add a no-hang test with a FIFO named like a set; and amend the fix commit.

## Second-review fix prompt, bounce round (worker → coder, new commit)

The full-range HIGH second review at `d032362dd` (`step2674-20261217T234340`): agy approve with one low; codex request_changes with a HIGH CWE-61 (intermediate checkout path components; ledgered `filed:#2635`, the installer-wide containment design), a MEDIUM CWE-367 (ranked-set identity) and a MEDIUM CWE-1287 (nested FIFO on 3.10 fwalk). The worker sent the two mediums and the low to the coder. Exact text sent:

```
Second-review fixes (full-range HIGH run step2674-20261217T234340, worker decision; same branch, same rules: no stash/checkout/switch/amend of others' commits). HEAD is d032362dd (unit-test's tests-only commit on top of your fix). Make ONE new commit.

1. codex MEDIUM CWE-367 (identity): at scan time record (st_dev, st_ino) from entry.stat(follow_symlinks=False) alongside mtime and name. After opening each surplus set (existing O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC open relative to root_fd), os.fstat(set_fd) and compare (st_dev, st_ino) with the recorded pair; on mismatch warn "archive retention: skipped %s: changed since scan" (ascii name), close, and continue without deleting anything.
2. codex MEDIUM CWE-1287 (nested FIFO hang on Python 3.10 fwalk, which opens nested dirs in blocking mode): replace os.fwalk with a small descriptor-relative walker defined in the heredoc, e.g. `_clear_dir(dfd)`: for each entry in list(os.scandir(dfd)): if entry.is_dir(follow_symlinks=False): child = os.open(entry.name, O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC, dir_fd=dfd); verify os.fstat(child) (st_dev, st_ino) equals entry.stat(follow_symlinks=False)'s, else raise OSError (treated as a per-set failure); recurse; close child in finally; then os.rmdir(entry.name, dir_fd=dfd). Otherwise os.unlink(entry.name, dir_fd=dfd) (symlinks, files, FIFOs, sockets are unlinked, never opened or followed). Recursion is fine (sets mirror repo paths); also catch RecursionError per set alongside OSError so one pathological set warns and the loop continues. After _clear_dir(set_fd) completes and set_fd is closed, os.rmdir(name, dir_fd=root_fd) as today. Update the capability guard to exactly what is used: os.open, os.unlink, os.rmdir in os.supports_dir_fd and os.scandir in os.supports_fd (drop the os.fwalk requirement). Update the function's comment block in one or two lines: every directory open is O_NOFOLLOW|O_DIRECTORY|O_NONBLOCK and identity-checked against the scan.
3. agy LOW: test_planted_shutil_in_cwd_is_not_imported no longer proves -I (shutil is no longer imported). Replace or supplement it with a behavioural test: PYTHONPATH=<tmp dir containing sitecustomize.py that writes a marker file> in the environment of the bash child; run retention; assert the marker does not exist and retention worked. Keep the static `python3 -I -` guard.
4. Tests (black the file): (a) deterministic identity-race test using the existing "run the extracted Python body with a prelude" harness the capability tests use: a prelude wraps os.open so that just before the first open of a removed-in-* surplus set name it renames that set away and renames a decoy directory (with a sentinel file) into its place; assert the decoy and its sentinel survive and a "changed since scan" warning is printed. (b) deterministic nested-FIFO test with the same prelude technique: before the open of a nested directory inside a surplus set, replace it with a FIFO (os.rmdir + os.mkfifo); run under a 20s subprocess timeout; assert completion (no hang) — the set either is removed or a per-set warning is printed, and nothing outside the archive changes. (c) update the static guard: assert `os.fwalk` is absent, O_NONBLOCK appears on every directory open (count the O_NONBLOCK occurrences >= 2), and `shutil` is absent. Keep all existing behavioural tests passing (adjust only those that referenced fwalk).

Commit message: `fix(#2674): identity-check ranked sets and walk with nonblocking no-follow opens (second review)` with this exact contiguous trailer block after a blank line:
Prompt-Artifact: prompts/bootstrap/hos_install.v2674.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Include prompts/bootstrap/hos_install.v2674.md in the commit (already modified in the working tree; do not edit it).

Verify: scripts/oversight/.venv/bin/python -m pytest tests/framework/test_install_archive_retention.py tests/framework/test_install_hos_hardening.py -q ; bash -n bootstrap/hos_install.sh. After committing: bash scripts/oversight/run_gates.sh --diff origin/main. Report SHA, test count, gate result, self-flag.
```

## Human ruling "2674 A" fix prompt (worker -> coder, new commit, 2026-12-18)

ScottThurlow ruled "2674 A" (2026-12-18T00:22Z), authorising exactly three small fixes to `_hos_archive_retention`: (1) capture each child directory's (st_dev, st_ino) from `entry.stat(follow_symlinks=False)` during the `os.scandir(dfd)` listing, before any child is opened or recursed into, with scan-time stat errors propagating to the per-set report; (2) add `os.O_NONBLOCK` to the archive-root open flags; (3) one-file-system guard: refuse (OSError, reported as "could not remove ...", loop continues) any child directory whose st_dev differs from its parent fd's st_dev and any surplus set whose st_dev differs from the root's, like `rm --one-file-system`. The header comment was updated to match and `ascii()` kept on every printed name. Tests added: scan-to-open child swap refused, root open flags include O_NONBLOCK, st_dev mismatch refused for child and for set (simulated, since a real mount needs root). Commit subject: `fix(#2674): scan-time child identity, nonblocking root open, one-file-system guard (ruling 2674 A)`.
