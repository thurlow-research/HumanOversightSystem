# Prompt Artifact — hos_install.sh --prune archive retention without line parsing (#2674)

| Field | Value |
|---|---|
| **Generated file** | `bootstrap/hos_install.sh` (+ `tests/framework/test_install_archive_retention.py`) |
| **Description** | #2674 (CWE-22): replace the `ls -dt … \| tail \| while read; rm -rf` archive-retention pipeline with a NUL-free, line-free enumeration that deletes only verified direct-child `removed-in-*` directories of `.hos-archive/`, plus a regression test. |
| **Date** | 2026-12-17 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (worker-declared; risk-assessor may raise) |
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
