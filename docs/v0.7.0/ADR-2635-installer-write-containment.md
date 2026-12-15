# ADR-2635: Installer write containment and transactional upgrade

**Status:** Accepted for design, round 10 (ruling B2, 2026-12-14: AD-7 and AD-5 corrected, codex F4 and F6 bound to slice TDs; see the Round 10 table in §10). Group I is ruled (Q-I.1 to Q-I.4 all A; Q-I.3 decided A, "keep the access ACL or fail", by the human-proxy on 2026-12-13, not overruled, and accepted by the human's approval of this design PR). The technical decisions (AD-1 to AD-12) bind. §5 splits the human questions by timing. **Group I** (ESC-1, ESC-3(d), (e) and (l), including the named REQ-1 exception) carries the design itself, and the human must answer it **before this design PR merges**. A non-default answer reworks this ADR. **Group II** (ESC-2 with the S1a interim containment, and the remaining ESC-3 items) is cleared before the code PR of the slice that delivers each item merges. It does not block any TD or build. Every item has a recommended default, and the design is buildable under the defaults.
**Date:** 2026-12-11. **Author:** architect (autonomous worker cycle, no human present).
**Input:** `docs/v0.7.0/REQUIREMENTS-2635-installer-write-containment.md` (pm-agent, `b5ac54429`; amended in round 2, see §Amendments there). Tree read at `fc43468c7`.
**Binds:** `technical-design`, `coder`, `code-reviewer` and the reviewers for every #2635 slice. It also binds #2542 S2 for its sequencing (§9).
**Round 2:** this revision resolves the round-1 review (code, security and reliability, all CHANGES_REQUESTED). §10 maps every finding to its resolution. The largest change is AD-8: the recovery record moves from an in-tree `.hos-install-txn/` into `.git/`, which a commit cannot write to.

**Round 3:** this revision resolves round 2 (code and security APPROVED, reliability CHANGES_REQUESTED). AD-8 gains a same-mount precheck (REL-R2-M1). The round-2 SHOULD_FIX items are bound to slice TDs in §8. See the round-3 table in §10.

**Round 4:** this revision applies the four pm-agent conditions (C1 to C4) and two non-blocking reviewer notes, and restructures §5 by timing. There is no change to any mechanism. See the round-4 table in §10.

**Round 5 (second review 20261213T085504):** this revision resolves the two-vendor second review (agy and codex, 8 blocking). It changes mechanisms in AD-1, AD-2 (the prepare/apply split and the `rmdir` apply order), AD-3, AD-4, AD-5, AD-6 (the source-side check walk), AD-7 and AD-8. It re-opens **Q-I.3** for human re-confirmation (access-ACL preservation, §5). It adds Group II items ESC-3(m) and (n). See the round-5 table in §10 and the affected-sign-offs analysis in §9.

**Round 8 (second review 20261214T062527, ruling A of 2026-12-14):** this revision resolves the eight blocking findings of the full-range two-vendor review and binds the medium and low findings to slice TDs. Mechanism changes: AD-1 (ACL composition order, ownership and group, inherited-ACL removal), AD-2 (probe-only comparison, the `--apply` precheck mismatch skips file rollback), AD-3 (no interpolated Python source), AD-4(d) (active consumer packs), AD-5 and AD-8 (pre-existing `<new>` refused, `discard`, the `branch-created` and `applying` markers, the `orig`-tip precondition, directory owner and ACL on rollback), AD-7 (post-commit tools skipped when the write set is writable by another principal). §2 restates the concurrent-writer residual. Group I rulings Q-I.1 to Q-I.4 (all A) stand unchanged. New Group II item ESC-3(o). See the Round 8 table in §10 and §9.

---

## 1. Findings: confirmed, corrected, added

| # | Ruling |
|---|---|
| V1-V10 | **Confirmed** against `fc43468c7`. |
| N1 | **The first target read comes before the python3 check.** `.hos-release` is read at `:452`. The prerequisite block is at `:550-576`. AD-3 moves the whole block. |
| N2 | **`fail()` does not exit** (`:185`). A run that records an error keeps going and exits 1 at `:2579`. AD-2's gate turns `ERRORS > 0` before publish into "nothing written". |
| N3 | **`scripts/framework/install.sh --target` and `gen_sandbox_config.py` need the real root.** The first validates and defaults `HOS_TMP_ROOT` against it (`install.sh:254-274`). The second embeds `--clone-dir`. Both stay after the commit point (AD-7). |
| N4 | **The brownfield report is a target write** (`.claudetmp/brownfield-<ts>-report.txt`, `:925`). |
| N5 | **No tracked symlinks exist in HOS** (`git ls-files -s`, mode `120000`: none). |
| N6 | **`err()` writes to stdout** (`:173`). New messages go to stderr (AD-9). |
| N7 (new, r2) | **The installer executes checkout content as tools.** `_install_tool` is resolved only from the target (`:1729`). The sandbox generator is looked for in the target first (`:1803`). Neither file is in `framework_consumer_files.txt`, so the target's copy is consumer content, not a published HOS file. AD-7 fixes this by always running the HOS-source copy. |
| N8 (new, r2) | **CR-S6 corrected.** `:879` (`_substitute_into`) and `:1433` (`_subst_pack_tokens`) run `perl -i` on Phase-A staging files under `$_AGENT_STAGE` in `$TMPDIR` (`:1374`, `:1492`, `:1522`), not on the target. `:1211` (`perl -i` removing `PACK=` from `$_subst_config`) **is** a missed target write. It is added to REQ §2 B. |
| N9 (new, r2) | **`install.sh --target` write set, traced** (no `--source`, which is how `hos_install.sh` calls it):<br>- `mkdir -p` of `.claude/agents`, `docs/pm`, `docs/architecture`, `docs/design`, `scripts/framework`, `.claudetmp/framework` and `audit` (`:56-71`);<br>- `perl -i` over **every** `.claude/agents/*.md` that holds a placeholder (`:297-302`);<br>- a full `cat >` rewrite of `config.sh`, then `cat >>` (`:316`, `:369`);<br>- `chmod +x` on 7 `scripts/framework/*.sh` paths (`:384-393`). `chmod` follows symlinks.<br>It also executes the target's `bootstrap/lib/hos_tmp_root.py` (shipped) and `scripts/framework/check_agents_static.sh` (not shipped).<br>The `--source` copy loop at `:76-117` is never reached from `hos_install.sh`. |
| N10 (new, r2) | **`hos_install.sh` uses no numbered file descriptor today** (no `exec N<`). A fixed fd is free. |

---

## 2. Threat model

- **In scope (A1):** the checkout's *content* is untrusted. A commit can plant a symlink, FIFO, socket or device at any path git can create. It **cannot** create anything under `.git/`: git refuses tree entries named `.git` (the CVE-2014-9390 class of protections). It also cannot create a hard link to an inode outside the tree, set setuid/setgid/sticky bits, or create an untracked file.
- **Trusted:** the operator; the HOS release they fetched (A3); `$TMPDIR`; the components above the target root (Q2); `.git/` (operator- and git-owned); and the running installer bundle, **on one condition**. If the bundle's physical directory is inside `TARGET_ROOT` (the layout `:230` describes), its code is checkout content. Containment cannot protect against a modified installer. The installer prints a stderr NOTICE in that case (AD-3), and the docs recommend running a bundle from outside the target. No hard refusal, because that would break the documented in-repo bundle flow. This is ESC-3(i).
- **Hostile concurrent writer (outside A1; REQ-1.3 asks for a statement). (r8, codex CWE-367)** This is any principal that can modify a directory in the checkout during the run: a process with the operator's UID, **or another user or group in a shared checkout** whose directories are group- or other-writable or grant write through an ACL. The two differ in privilege. A different-UID writer that redirects an operator write reaches files that only the operator can write.
  - From S1b on, every target mutation is relative to a verified `O_NOFOLLOW` directory fd. A symlink swapped in mid-run cannot redirect a write, whoever swaps it.
  - A verified directory *renamed out of the tree* mid-run is followed by the held dirfd. The writes land in the operator-verified directory inode, which holds only the files the installer was going to write there anyway. Nobody gains write access they did not already have. This residual is stated, not mitigated.
  - In S1a only, containment is check-then-act (AD-11). Under A1 that is sufficient. Under this model it is not, for a same-UID writer **or** a different-UID writer in a shared checkout. REQ-1.3 requires human acceptance of this (ESC-2(2a)).
  - The post-commit tools are check-then-invoke. From S1b on they run only when no directory in their write set is writable by any principal other than the euid (AD-7). The remaining window is then open only to a process running as the operator's euid, or as root (ESC-2(2b)).
- **Writers of `.git/` (r8, codex medium CWE-732).** `.git/` is trusted (above). A principal who can write `.git/`, for example a group under `core.sharedRepository`, can already plant `.git/hooks/*` or `.git/config` (`core.fsmonitor`, `core.sshCommand`) that run as the operator on the operator's next ordinary git command. Hiding the recovery record by renaming `hos-install-txn/` gives that principal nothing beyond this. So such a layout is outside the model. It is detected and named, not refused (AD-8, S2).
- **Hard links:** writes are temp + `renameat`, so a hard-linked inode is replaced, never written through.
- **Power loss (A4):** the fsync barrier in AD-8 gives this guarantee on a filesystem that honours `fsync`: after power loss there is either a durable journal, which the next run recovers, or the fully committed tree. On a filesystem that ignores `fsync`, it is best effort. A torn journal is a hard stop, never "clean".
- **Unsupported:** NFS and FUSE filesystems where `flock` is a silent no-op. A bind-mounted second path to the same tree works, because `flock` is per inode and the journal lives in the same `.git/`.

---

## 3. Decisions

### AD-1: One stdlib Python module is the only writer to the target

- **`bootstrap/lib/install_txn.py`** (new) is stdlib only.
  - It is invoked as `python3 -I "<bundle>/lib/install_txn.py"`. `<bundle>` is the physical directory of the running `hos_install.sh`. The release's copy is never used.
  - It is **not** shipped to consumers. It is not in `framework_consumer_files.txt`, just as `hos_install.sh` is not.
  - A bundle-completeness test asserts the file exists beside `hos_install.sh` in the repo and in the release bundle.
  - If the module is missing, the run exits 1 ("installer bundle incomplete") before any target access. There is no bash fallback.
- **Platform:** Linux is required (A2). The primitives are POSIX: `dir_fd=`, `O_NOFOLLOW`, `O_DIRECTORY`, `O_NONBLOCK`, `O_NOCTTY`, `flock`, `linkat`, `renameat`. macOS is untested and is owned by #2541.
- **Contained write primitive** (S1b on):
  - Walk from the root fd one component at a time with `openat(O_DIRECTORY|O_NOFOLLOW)`.
  - Create a missing directory with `mkdirat`, then reopen it `O_NOFOLLOW`. **(r8, agy medium)** A target directory created this way keeps the `S_ISGID` bit the kernel inherits from a setgid parent, exactly as today's `mkdir -p` does. That bit is the parent's group policy and is not carried from S. Its mode is then set with `fchmod((m & 0o777) | inherited S_ISGID)` and read back.
  - `fstatat(AT_SYMLINK_NOFOLLOW)` the leaf, and refuse a symlink or non-regular entry.
  - Write a new file as an `O_CREAT|O_EXCL|O_NOFOLLOW` temp in the destination dirfd. Then apply ownership, ACL and mode in the order below, then `fsync`, `renameat`.
  - **Never `chmod` or write in place.** A mode-only change is also temp + rename, so a hard-link backup keeps the original mode (CR NIT).
  - **Replacement ownership and group (r8, codex CWE-281).** When the temp replaces an existing entry, its access must not differ from the original's except by the build's own mode change.
    - **Owner.** A replacement can only be owned by the euid (an unprivileged process cannot `fchown` to another user). So the publish precheck-all refuses any file it would replace or delete, and any directory it would `rmdir`, whose `st_uid` is not the euid: exit 1, "<rel> is owned by another user", nothing written (ESC-3(o)). Root runs are not special-cased: the same rule applies.
    - **Group.** The temp is `fchown(fd, -1, pre.gid)` whenever its inherited gid differs from the original's. The precheck-all verifies beforehand that this will succeed: `pre.gid` is the egid or is in `getgroups()`. Otherwise it refuses with exit 1, nothing written (ESC-3(o)). `fchown` runs **before** `fchmod`, because a group change can clear `S_ISGID`, and the mode is set last.
    - A **new** file (no pre) gets the euid and the kernel-inherited gid, exactly as today's `cp` to a new path does.
  - **Access ACL (r5, codex CWE-732; r8 order corrected, agy H66).** On Linux, setting `system.posix_acl_access` rewrites the file's group and other mode bits from the ACL, and `chmod` on a file with an extended ACL rewrites `ACL_USER_OBJ`, `ACL_MASK` and `ACL_OTHER` from the mode. So the ACL is applied **first** and the mode **second**. Let `m` be the published mode (`mode & 0o777` from S).
    - **Original has an extended access ACL** (any entry beyond the three base entries): `fsetxattr(system.posix_acl_access, original bytes)`, then `fchmod(m)`. Read back both. `st_mode & 0o777` must equal `m`. The ACL must equal the original with `ACL_USER_OBJ`, `ACL_MASK` and `ACL_OTHER` replaced by the owner, group and other bits of `m`; the named entries and `ACL_GROUP_OBJ` are unchanged. This is exactly what `chmod m` on the original would do today. When the build did not change the mode, `m` is `pre.mode`, whose group bits are the original mask, so the ACL comes back byte-identical. The mask widens only where the build itself widened the group bits.
    - **Original has no access ACL, or only a minimal one** (which Linux does not store as an xattr): `fremovexattr(system.posix_acl_access)` on the temp (`ENODATA` is success), then `fchmod(m)`. Read back: the xattr is absent (`ENODATA`) and `st_mode & 0o777` equals `m`. This removes any access ACL the temp inherited from a default ACL on the parent, which the original never had (security r5 TD note 1).
    - If any step or read-back fails (`ENOTSUP`, `EPERM`, a mismatch), the op fails. That fails the run before commit (S1b: may be partial; S2 on: rolled back). It never publishes a broadened replacement.
    - A copy-fallback backup (AD-8) follows the same procedure with `m = pre.mode`, which reproduces the original ACL exactly.
    - Default ACLs live only on directories. A directory created by publish inherits its parent's default ACL, as today's `mkdir -p` does. Other xattrs are not carried (Q-I.3).
  - Deletes use `unlinkat` for files and `rmdir` for directories, relative to the verified fd. From S2 on, a directory delete is a journaled `rmdir` op (AD-8).
- **Contained read primitive** (S1a on), used for every target read:
  - Open with `O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_NOCTTY`, then `fstat`. Refuse anything that is not `S_ISREG` (exit 6).
  - Clear `O_NONBLOCK`, read, and hash **the bytes read**. There is never a second read.
  - A FIFO therefore never blocks, and a device is never opened with side effects (SEC-S1).
- **Mode rule (SEC-S2):** every mode published or staged is `mode & 0o777`. setuid, setgid and sticky bits are never carried from S. (r8: the one exception is the kernel-inherited `S_ISGID` on a target directory that publish creates, above.) New files and directories get their mode from the build in S, which already ran under the operator's umask, so umask is not applied twice. Existing files keep the mode the build left them, matching today's `cp` onto an existing file.

### AD-2: Transaction model is a staging tree plus a contained publish

1. **Pin, lock, recover** (AD-3, AD-8).
2. **Precheck and stage-in** (`install_txn.py stage`).
   - S is created by the module with `mkdtemp(prefix="hos-install-stage.", dir=$TMPDIR)`. It then verifies with `lstat` that S is a directory owned by the UID, mode 0700, and not a link (SEC-S3).
   - S is registered in `CLEANUP_DIRS`. It also holds an owner file naming `TARGET_ROOT`, so a later run can sweep it (AD-8).
   - The stage step walks the **checked set** (AD-4). Any symlink, FIFO, socket or device at a checked path, at an ancestor component, or inside an enumerated directory is a **refusal, exit 6, nothing written**.
   - It copies the **staged set** into S as regular files and directories with `mode & 0o777`. Probe-only paths (AD-4) are staged as zero-length placeholders.
   - It writes a snapshot record outside the S tree: type, mode, `st_uid`, `st_gid`, sha256 and probe-only flag per path, plus each existing ancestor directory. **(r8, agy low)** For a probe-only path the target bytes are never read or hashed, so its record holds type, mode, owner and group only.
3. **Build in S.** The bash logic runs unchanged against S, with `TARGET_REPO` repointed to S (AD-4 has the three use categories).
   - Every deletion or move-away the build makes is **recorded**: `txn_note_delete <rel>` sits beside each `rm`/`mv` site (`:2167`, `:2183`, `:2418`, `:2465`, `:2485`) and writes to a delete list outside the S tree (REL-M4).
   - The build ends by setting `BUILD_COMPLETE=1` on its last line.
4. **Publish gate.** Publish only if `BUILD_COMPLETE=1` and `ERRORS == 0`. Otherwise discard S, exit with the run's code, and the target was **never written** (REQ-2.2 for every pre-publish failure, AC-2a, AC-2d).
5. **Publish** (`install_txn.py publish`): compute the diff, verify it in full, then apply it.
   - **Diff rules (fail closed; each failure is exit 1 before the first mutation):**
     - A path changed or created in S must be in the staged set. Otherwise it is an "unstaged write".
     - A path present in the snapshot but absent from S is a delete **only if** it, or an ancestor, is on the delete list. Otherwise it is an internal error, "absent without a recorded delete" (REL-M4).
     - A probe-only path whose S placeholder is no longer zero bytes is an internal error. **(r8, agy low)** The comparison is with empty bytes, never with a target hash. The probe-only flag is set only for `.ai-local/**` entries that exist at stage-in. A file the build creates under `.ai-local/` on a fresh install (`.ai-local/sample.salt`) is an ordinary staged-set create (S1b TD obligation on where the salt is generated).
     - Every **verbatim ship-set path** (written by `cp_framework_file`, the consumer-files loop, or rsync) must have S bytes equal to the HOS-source bytes. This catches truncation from a masked ENOSPC/EIO in S. Generated and merged files (agents, prompts, `CLAUDE.md`, `settings.json`) are not covered by this check.
     - **Staging-path scan:** no published file's bytes may contain S's absolute path. This is the fail-closed backstop for any missed content-embedding site (CR-M1).
     - An S entry that is a symlink or special file is refused: exit 1 if it came from source (REQ-1.9), exit 6 otherwise.
   - **Precheck-all:** before the first mutation, every diff path and its ancestors are re-verified against the snapshot (type, mode, owner, group, sha; type, mode, owner and group only for probe-only paths). A mismatch means the run refuses: exit 6 if the path is now a symlink or special file, otherwise exit 1 "target changed during install". **(r8)** It also applies the AD-1 ownership and group refusals (exit 1). Nothing is written in any of these cases. This is the whole of S1b's in-publish protection (AD-11).
   - **Apply order:** directories created; files created or replaced; deletes, deepest first (each directory's files before the directory itself, which is removed by `rmdir` only once it is empty; a non-empty directory at that point is an error, never a recursive delete); `.hos-manifest`; `.hos-release`; then the commit point (AD-5).
   - **S2 split (r5, agy M179):** from S2 on, publish runs as two calls with the branch step between them. `publish --prepare` does the diff verification, the precheck-all, the same-mount check, and the atomic journal write. Bash then runs `_tgit checkout -b` (AD-5). `publish --apply` first writes the `branch-created` marker (AD-8), then **re-runs the precheck-all** against the snapshot, and only if it passes writes the `applying` marker and begins mutating. **(r8, agy H97)** A precheck-all mismatch inside `--apply` has made **zero** mutations, so it runs **no file rollback**. Running one would find the changed path at neither pre nor post and turn a clean refusal into an exit-7 conflict, or would overwrite an external file that happens to match post. It does only the branch restore through the AD-8 table (when `pr` is recorded) and removes `.git/hos-install-txn/`, then exits 1, or 6 for a link. Nothing can then change a checked path unobserved between the verification and the first write. Each op re-checks its leaf at write time through the AD-1 primitive. S→target is always a byte copy into a temp in the destination directory, so there is no cross-filesystem rename (REL-S7).

**Why staging.** Staging contains reads as well as writes. It contains rsync and the subprocess writers without rewriting them. It makes every pre-publish failure free, and it leaves the merge logic untouched. Alternatives are in §6.

### AD-3: Root pin, lock, and normative ordering

- **Root:** `TARGET_ROOT="$(cd "$arg" && pwd -P)"` at `:125`. If it differs from the argument, print `Target (resolved): <physical>` (Q2).
- **Pin:** `exec 9<"$TARGET_ROOT"`. That is a fixed fd number, which is bash 3.2 safe (CR-S7, N10). A static test asserts fd 9 has no other use.
  - Every `install_txn.py` call receives `--root-fd 9`.
  - **Every other child that can outlive the installer runs with `9<&-`:**
    - all target `git` and `gh` calls go through one wrapper, `_tgit`/`_tgh`. It closes fd 9, sets `GIT_TERMINAL_PROMPT=0`, passes `-c core.fsmonitor=false` so no fsmonitor daemon inherits the lock, and applies a bounded timeout to network calls (REL-S1);
    - **hooks (r5, codex CWE-114):** every installer-internal git call passes `-c core.hooksPath=/dev/null`. That covers the eligibility reads, `checkout -b`, the branch restore and compare-and-delete, and every rollback and recovery call. So no hook runs while the installer holds the lock, whether it comes from a tracked hooks directory or anywhere else. The `--pr` `add`, `commit` and `push` (AD-5 post-commit step (i)) keep the repository's hooks, as today. They run after commit, in the same way as the operator's own commit, and are recorded as a residual (§7). Delivered in S1a for the calls S1a owns (`:677-707`), and in S2/S3 for rollback and recovery (ESC-3(m));
    - the post-commit tools also run with `9<&-`.
  - Short-lived build children (perl, grep, rsync, the python helpers) may inherit fd 9. They cannot outlive the installer except after SIGKILL. In that case the lock is held until they exit, and the next run gets exit 8, which is retryable (SEC-S4).
- **Lock:** the first helper call does `flock(9, LOCK_EX|LOCK_NB)`. Locking an `O_RDONLY` directory fd is deliberate, because `flock` does not need write access.
  - `EWOULDBLOCK` gives **exit 8**.
  - Any other `flock` error fails closed with exit 1 (REL-S2).
  - There is no waiting and no PID-liveness check (#1616).
  - A dry run holds the lock until it exits.
- **Ordering (normative):**
  1. Argument parsing and the `TARGET_ROOT` resolve.
  2. `resolve_hos_source` (`:445`). The network release fetch happens **before** the lock.
  3. The **whole** prerequisite block (`:550-576`), moved as a unit (CR-S8).
  4. The bundle-completeness check, and the bundle-in-target NOTICE.
  5. Pin and lock.
  6. The `.git` in-target symlink test (AD-8, S1a), then recovery (AD-8, S3).
  7. The `.git` directory test (`:585`).
  8. Pre-stage contained reads through `install_txn.py read`: `.hos-release` (`:452`), `.hos-manifest`, and `config.sh` `PACK=`.
  9. The adjacency gate.
  10. Precheck and stage-in. These come **before** `--pr` eligibility in every slice, so a refusal always precedes any git change.
  11. `--pr` eligibility (`:677-731`): under the lock and with timeouts. From S1b on it does **not** create the branch (AD-5).
  12. **Repoint** `TARGET_REPO=S`.
  13. Build.
  14. Gate.
  15. PR branch. (From S2 on, steps 15 and 16 interleave: `publish --prepare` writes the journal, then the branch is created, then `publish --apply` runs; AD-2, AD-5.)
  16. Publish and commit.
  17. Post-commit tools (AD-7).
  18. `--pr` git.
  19. Summary and "Next steps".
- **Python isolation (r5, codex CWE-427; S1a):** every `python3` call in `hos_install.sh` whose code comes from `-c` or from stdin (`python3 -`, heredocs) runs as `python3 -I`. Those forms put the working directory on `sys.path`, and the operator often launches from inside the consumer checkout. **(r8, agy low)** The rule covers every `python3` invocation whose program does not come from a script file path: `-c`, `python3 -`, and a bare stdin redirection or heredoc such as `python3 <<'EOF'` with no `-`. A static test asserts that no such call lacks `-I`. Calls that run a script file (`python3 <path>.py`) are outside the rule.
- **No interpolated Python source (r8, codex CWE-94; S1a).** `-I` limits imports. It does not stop code that the shell has spliced into the program text. `hos_install.sh:976-977` build their `-c` program by interpolating `$_json_out`, which embeds the slug of a checkout agent filename, so a crafted filename runs code as the operator during `--brownfield`. **S1a** rewrites both counters to a fixed single-quoted program that takes the path from `sys.argv` (`python3 -I -c '<fixed>' "$_json_out"`). The S1a static test adds: every `python3 -c` program is a single-quoted literal, or a double-quoted string containing no `$` and no backtick; every heredoc that feeds `python3` uses a quoted delimiter (`<<'EOF'`). A regression test runs `--brownfield` on a fixture whose agent filename contains `'`, `;` and `)` and asserts the name is handled as data (a sentinel file the payload would create does not appear). This is pre-existing, but it is an operator-privileged execution path driven by checkout content, which is inside A1, and S1a already edits these lines for `-I`. So it is fixed here rather than deferred, and no follow-up issue is needed.
- Every `TARGET_REPO` reference that today sits above the repoint line becomes `TARGET_ROOT`. That covers `:585`, `:677-707`, and the basename at `:696`. A static test asserts that no `TARGET_REPO` use appears above the repoint line.

### AD-4: Path categories, the checked set, and the staged set

**Three categories for every use of the target path in `hos_install.sh`.** These are mechanically enforced (CR-M1, CR-S5).

| Category | Variable | Sites (at `fc43468c7`; the TD re-anchors them) |
|---|---|---|
| (1) Filesystem target of a build read or write | `TARGET_REPO` (= S after repoint) | all `"$TARGET_REPO/<path>"` and derived variables: `GITIGNORE` `:744`, the salt path, `_subst_config` `:825`, `SETTINGS_DST`, `_manifest_file`, `_stale_root`, `_sandbox_live`, `$_dst`/`$_file` for `perl -i` against the target |
| (2) git, gh, and the fd | `TARGET_ROOT` via `_tgit`/`_tgh` | `:585`, `:677-707`, `:1937` (`remote get-url`), `:2517-2562` |
| (3) Content embedding and display: bytes written, tool arguments, printed text | `TARGET_ROOT` | `_cron_worker_dir`/`_cron_overseer_dir` `:1939-1940`, which are substituted into the cron prompts at `:1979`/`:1986`; `_hos_claude_project_state … "$TARGET_ROOT"` `:1809`; `_sb_hos_root` `:1811`; `--clone-dir` `:1833`; `install.sh --target` `:1738`; every `info/ok/warn/err/fail/dry_run/echo` string naming the root (`:544`, `:583`, `:930`, `:1731-1745`, `:1844`, `:1895`, `:2114-2115`, `:2136`, `:2240`, `:2508`, `:2583-2642`) |

- **`:1937` fallback:** the `|| echo` never fires because the pipeline status is `sed`'s. With `TARGET_ROOT` the git call works, so the output is unchanged. The dead fallback is left as it is, to keep AC-2c byte-identical, and the worker files a follow-up.
- **Checked set:** every path that is type-checked at stage-in. Anything other than a regular file or directory at the path, at an ancestor, or inside an enumerated directory is an exit-6 refusal. It is the union of:
  - (a) the **ship set**: `framework_consumer_files.txt`; `consumer_agents.txt` as `.claude/agents/<name>.md`; the source enumeration of `scripts/oversight/` (excluding `.venv`, `__pycache__` and `*.pyc`, as rsync does); and the hard-coded files (runner scripts, the 5 `bootstrap/` files, contract, `.github`, `AGENTS.md`, `METHODOLOGY.md`, the cron prompts, `bin/hos-human`);
  - (b) the paths listed in the previous `.hos-manifest`. **(r5, codex CWE-862, containment part)** `.hos-manifest` is checkout content, so each path is validated before it joins any set. It uses the AD-8 journal-path rule: relative, normalized, no `..`, no empty or `.` component, and no `.git` component (case-insensitive, SEC-R2-4). A violation is exit 1 "invalid path in .hos-manifest: <entry>", and nothing is written (ESC-3(n)). This bounds the manifest to paths inside the root. Whether a listed path is really a framework file, which decides the stale-agent archive and `--prune`, is an *authorization* question. It is outside #2635 and tracked by #2655.
  - (c) the **fixed declaration** of consumer edit targets and generated files:
    - `.gitignore`, `.gitattributes`, `CLAUDE.md`, `CLAUDE.human.generated.md`;
    - `.claude/settings.json`, `.claude/settings.local.json`, `.claude/hos-sandbox.values`;
    - `scripts/framework/config.sh`, `.ai-local/panel`, `.ai-local/sample.salt`;
    - **only with `--brownfield`** (SEC-S7): the `.claudetmp/` directory entry itself, and the exact report path `.claudetmp/brownfield-<ts>-report.txt`. **(r5, agy L151)** `<ts>` is computed once, before stage-in (AD-3 step 8), and passed into the build in place of the timestamp taken at `:925`. So the path is computable at stage-in, and the rest of `.claudetmp/` is neither staged nor checked;
    - `prompts/README.md`, the `audit/` scaffold, `audit/oversight-log.jsonl`, `contract/resolved-packs.txt`, and the stamps;
  - (d) **enumerated directories**, whole but regular entries only: `.claude/agents/` (stale-agent scan, the `grep -r` at `:1721`, the `install.sh` glob), `.hos-stale/`, `.hos-archive/`, `contract/dimensions/` (SEC-S6); and, only when the flag is active (r5, agy L151), `.hos-brownfield/` (`--brownfield`) and `packs/<slug>/` (`--scaffold-pack`), whose written contents are not enumerable ahead of the build;
  - (d2) **active consumer packs (r8, codex CWE-61; S1a check, S1b stage).** Every run that resolves packs, including a flagless upgrade that reads `PACK=` from `config.sh`, reads consumer-local pack bodies first (`_resolve_pack_dir`, `:1115-1124`): `pack.toml` (`requires`, `name`), `packs/<p>/<agent>.md` (inject-pack) and `packs/<p>/dimensions.yaml` (registry). So:
    - **Names first.** Each pack name, whether from `--pack`, the contained `config.sh` `PACK=` read, or a `requires` entry, is checked against `^[a-z0-9][a-z0-9-]*$` **before** any lookup. Today the R2b check at `:1288-1293` runs after the R2c closure walk at `:1251-1283` has already called `_resolve_pack_dir` with unvalidated names; S1a moves the check to the entry of `_pack_closure_visit`. An invalid name is exit 1, nothing written.
    - **The closure.** `install_txn.py check` computes the active pack closure from the seed names, reading each consumer `packs/<p>/pack.toml` through the contained read and applying the same single-line `requires` rule. For every name in it, `packs/<p>` is checked: absent or a regular file means the HOS-shipped pack applies (as today); a directory joins (d) and is enumerated whole; anything else is exit 6. `packs/` itself is checked as an ancestor. After R3, bash asserts that its own `_resolved_packs` equals the precomputed closure; a difference is exit 1 ("internal error: pack closure mismatch"), so the two parsers cannot silently diverge.
    - From S1b on, those directories are staged, so `_resolve_pack_dir` against S finds the same consumer packs it finds today. Without this, the repoint would silently switch a consumer pack to the HOS-shipped one.
    - The "available (consumer)" listing on the unknown-pack error path (`:1265`, `:1307`) prints names only. From S1b on it names `TARGET_ROOT` (category 3) and lists through `install_txn.py`, names only, never content;
  - (e) the **post-commit tool write set**, checked only when that tool may run. `install.sh` may run when `-t 0` and `HOS_NO_CONFIG` is not 1. Its paths are N9's 7 directories, `config.sh`, `.claude/agents/` (already in d), the 7 `chmod` targets, `bootstrap/lib/hos_tmp_root.py`, and `scripts/framework/check_agents_static.sh`. The sandbox generator may run on the human role when `settings.local.json` is absent; its paths are `.claude/`, `settings.local.json` and `hos-sandbox.values`.
- **Staged set** = (a) ∪ (b) ∪ (c) ∪ (d). These are copied into S. Set (e) is checked only, not staged.
- **Probe-only:** `.ai-local/**` is staged as zero-length placeholders, because the build only tests for existence there. Secret-bearing bytes are never copied into `$TMPDIR` (SEC-S3). The S1b TD must confirm the build never reads those contents.
- **Not coarse trees.** A consumer symlink outside the checked set, for example `.github/workflows/theirs.yml`, does not block an upgrade.
- **Computability:** every element must be computable at stage-in from the flags, the source, and the pre-stage contained reads. If the TD finds one that is not, the declaration widens to the enclosing directory, and that directory joins (d).
- **Mechanical checks:**
  - **(i) Static (S1a).** Parses `hos_install.sh`:
    - It resolves simple `VAR="$TARGET_REPO/…"` assignments, so derived variables count.
    - Each category-1 path must be in the staged set.
    - Each `find`/`ls`/glob/`grep -r` over a target directory must be in (d).
    - No category-3 string may contain `$TARGET_REPO`.
    - No `TARGET_REPO` may appear above the repoint line.
  - **(ii) Differential (S1b).** Run the installer on a fixture, once plain and once with unstaged consumer files planted at every path literal the script names. Assert identical published bytes, modes and exit code. A read the static test missed then shows up as a behaviour difference.
  - **(iii)** The publisher's fail-closed diff rules and the staging-path scan (AD-2).

### AD-5: Commit point; PR branch ownership; post-commit order

- **Commit** is the unlink of `.git/hos-install-txn/journal` (S2 on) after `.hos-release` is applied. In S1b, which has no journal, commit is the successful application of `.hos-release`. The stale/prune audit lines are written in S, so they publish only on commit (REQ-2.7).
- **PR branch (CR-S1, one owner per slice):**
  - **S1a:** the branch is still created at `:707`. The precheck (AD-3 step 10) runs before `:677`, so a refusal leaves git untouched.
  - **S1b:** bash creates the branch **after the gate and immediately before publish**: `_tgit checkout -b "$PR_BRANCH"`, after the name passes the validation below. A validated name cannot start with `-`, so it cannot be read as an option.
    - Bash's EXIT trap restores the branch on any exit before publish's first mutation: `_tgit checkout "$PR_ORIG_BRANCH" --`, then `_tgit update-ref -d refs/heads/<new> <orig-sha>` (syntax in "Branch validation" below). **(r8)** The trap acts only after this run's `checkout -b` succeeded. A pre-existing `<new>` is refused before `checkout -b` as in S2 (below), so the trap never deletes a branch the run did not create.
    - After the first mutation, S1b cannot roll back. On failure it stays on `PR_BRANCH` (the #993 rule) and says so.
  - **S2:** the journal records `pr = {orig, new, orig_sha}`, and the order becomes `publish --prepare` (journal) → `_tgit checkout -b` → `publish --apply` (mutations) (AD-2 S2 split). Rollback restores the branch. **S3:** recovery does the same after a kill, using the branch-state table in AD-8.
  - **Pre-existing `<new>` and a failed `checkout -b` (r8, agy H184; reliability r5 TD note 1).** The installer only ever deletes a branch it created.
    - Before `publish --prepare`, bash tests `refs/heads/<new>` (`rev-parse --verify --quiet`). `publish --prepare` re-tests it under the lock before it writes the journal. If `<new>` exists, the case is today's branch-creation failure, decided **before** any journal exists: under `--pr` (on), exit 1, nothing written; in auto mode, `prepare` is called without a `pr` record and the run publishes in place with today's "Could not create branch … applying in place" warning (`:720`).
    - If `_tgit checkout -b` itself fails after the journal exists, bash calls `install_txn.py discard`. `discard` verifies that neither the `branch-created` nor the `applying` marker exists, removes `.git/hos-install-txn/` without any file or branch rollback, and returns. Then: `--pr` (on), exit 1; auto mode, a fresh `publish --prepare` without `pr`, in place, with today's warning. If a marker does exist, `discard` refuses and the AD-8 abort path runs instead.
    - After a kill, the AD-8 table deletes `<new>` only when the `branch-created` marker proves the installer created it.
  - **(r5)** Hooks are disabled on `checkout -b` and on every restore or delete (AD-3, `core.hooksPath=/dev/null`), so no post-checkout hook runs. `checkout -b` at the same commit changes no working-tree file. As a second line, the precheck-all runs after `checkout -b`: in S1b because the branch step precedes publish, and from S2 on because `publish --apply` re-runs it. A `checkout -b` failure is today's branch-creation failure (exit 1 under `--pr`, nothing written; from S2 on the zero-mutation journal is removed by `discard`, never by a rollback; r8, above).
- **Branch validation (SEC-M2), wherever a branch is restored or deleted:**
  - `new` matches `^hos-upgrade/[A-Za-z0-9._-]+$` and passes `git check-ref-format --branch`.
  - **(r5, agy M184)** `orig` is **not** held to the `hos-upgrade/` pattern, since it is the consumer's branch, for example `main`. It must pass `git check-ref-format --branch`, must not start with `-`, and `refs/heads/<orig>` must exist (`rev-parse --verify --quiet`).
  - `orig != new`.
  - **Argument forms (r5):** create with `checkout -b <new>`. Restore with `checkout <orig> --`: the branch is the tree-ish, and the trailing `--` ends option parsing so `<orig>` can never be read as a pathspec. A fully qualified `refs/heads/<orig>` would detach HEAD, and `-- <orig>` would be a pathspec, so neither is used for the restore. Only `update-ref` takes fully qualified refs. Neither name can start with `-`.
  - **(r8, security r5 TD note 3)** After the restore checkout, `symbolic-ref HEAD` must equal `refs/heads/<orig>`, and `refs/heads/<orig>` must still resolve to `orig_sha`. Otherwise: in S1b's journal-less bash EXIT trap only, warn and stop branch handling; from S2 on, exit 7 (below).
  - Deletion is a compare-and-delete: `update-ref -d refs/heads/<new> <orig_sha>`. It applies only if `new`'s tip still equals `orig_sha` and `new` is not checked out in any worktree (`git worktree list --porcelain`).
  - On a mismatch: in S1b's journal-less bash EXIT trap only, warn and leave the branch; from S2 on, exit 7 (below).
  - **Fail-closed scope (r10, B2: agy F2).** "Warn and leave the branch" exists only in S1b, whose EXIT trap has no journal to keep. From S2 on, both the in-process `abort` and recovery follow the AD-8 branch-state table and fail closed with **exit 7, journal kept**, on any precondition failure (the validation above, or the AD-8 `orig`-tip precondition), a post-restore `symbolic-ref HEAD` mismatch, or a compare-and-delete mismatch. **(r10b, B2 review)** AD-8 row 3's leave-with-warning when no `branch-created` marker exists is a defined outcome, not a compare-and-delete mismatch; a refusal because `<new>` is checked out in another worktree is a compare-and-delete mismatch, so it is exit 7 from S2 on.
- **Post-commit, in this order (CR-M3):**
  1. (ii) `install.sh --target` and (iii) the sandbox generator (AD-7). They write on `PR_BRANCH`'s working tree, **before** the `--pr` `add`/`commit`, exactly as today, so their edits land in the upgrade commit and never on the original branch (#993).
  2. (i) `--pr` `add -A`, `commit`, `push`, `gh pr create`, checkout-back. The code is unchanged apart from `_tgit` and the timeouts. **(r8, code-review r5 advisory 5)** The checkout-back and any `branch -D` here are installer-internal and run with `core.hooksPath=/dev/null`. Only `commit` and `push` keep the repository's hooks (AD-3).
  3. (iv) "Next steps".
- **REL-S5 residual (stated here, in §7 and in the docs):**
  - A kill after the commit point but before `git commit` leaves an installed, uncommitted tree on `PR_BRANCH`. The next `--pr` run refuses on eligibility (dirty tree).
  - A kill inside S1b's window between `checkout -b` and the first mutation leaves the branch with nothing written. Today's "branch exists" message applies. From S2 on, the journal covers this window.

### AD-6: Refusal semantics (REQ-1.4, REQ-1.8, REQ-1.9, Q1)

- A non-regular, non-directory entry or a symlink anywhere in the checked set (AD-4) is **exit 6, not committed, nothing written**. It is never skipped and carried past.
- The decision is made at stage-in, over the whole checked set, so dry-run and the real run agree. The publish-time re-check is a second line (AD-2).
- **Q1: option A, no override.** This explicitly includes git-ignored untracked operator-local paths and entries inside enumerated directories (ESC-1).
- **Source symlinks:** exit 1, "HOS source contains a symlink at <rel>; refusing" (N5). **(r5, agy M446)** From S1a on, `install_txn.py check` `lstat`-walks the **source side** of ship set (a), including the `scripts/oversight/` enumeration and every ancestor below `HOS_SOURCE`, before any target write. So S1a's in-place `cp` and `rsync` can never dereference a source link, and `--dry-run` reports the refusal too. The S1b publish rule in AD-2 stays as the second line.

### AD-7: Subprocess writers (REQ-1.6)

| Subprocess | Placement | Containment |
|---|---|---|
| `brownfield.py`, `regions.py`, inline `python3 -c` writers | inside, against S | staging and publish |
| rsync, or the `cp -R` fallback | inside, into S | same. The fallback's `rm -rf .venv` acts on S, and `.venv` is never staged, so the consumer's `.venv` survives (a bug fix, ESC-3f). |
| `scripts/framework/install.sh --target "$TARGET_ROOT" --tool-root "$HOS_SOURCE" --no-validate` | post-commit, `9<&-` | It runs **the HOS-source copy** (`$HOS_SOURCE/scripts/framework/install.sh`), never the target's (N7). If the source copy is missing, the tool is skipped with a warning. **(r5, codex CWE-829)** S1b adds two arguments to `install.sh`. `--tool-root` makes it resolve `bootstrap/lib/hos_tmp_root.py` from the tool root only, with no fallback to the target. `--no-validate` skips Step 7 (`cd` into the target, then `bash scripts/framework/check_agents_static.sh`). That step runs an unshipped checkout file, and the validator sources the checkout's `config.sh`, so even the HOS-source copy would execute checkout content. In its place, `hos_install.sh` prints the existing "Next step" validation hint. Without this, AD-7 would *widen* exposure: today `install.sh` runs only where the target has its own copy, but after S1b it runs on every interactive run that has unresolved placeholders. The legacy call forms without the new flags behave exactly as today. Its write set (N9) is in checked set (e), so a link there refuses the whole run at stage-in. Immediately before invocation, `install_txn.py check --set install-tool` re-verifies the set. If the re-check fails, the tool is skipped with `fail` (exit 3, install committed). |
| `gen_sandbox_config.py --clone-dir "$TARGET_ROOT"` | post-commit, `9<&-` | The same pattern, **HOS-source copy only** (`:1803`'s target-first loop is removed). |

- Today a non-zero exit from either tool only warns. That stays a warning.
- Residuals:
  - **(r5)** Execution of the target's `hos_tmp_root.py` and `check_agents_static.sh` is **removed**, not carried: `--tool-root` and `--no-validate` above. The round-4 "tool-root follow-up" is now delivered in S1b.
  - **(r5, codex CWE-94; pre-existing, tracked by #2059)** `install.sh` reads saved values out of the checkout's `config.sh` as text, offers them as defaults, and writes them back into a `config.sh` that the consumer's own scripts source. It validates only `HOS_TMP_ROOT`. That is not a containment defect, and #2635 does not make it worse: anyone who can commit a value into `config.sh` can already commit code into a sourced file. With `--no-validate`, the installer itself no longer sources the file. #2059 owns the serialization fix.
  - Check-then-invoke on the tool's own writes stays in ESC-2(2b), **narrowed in r8 (codex CWE-367):**
    - Both tools reopen paths by name, and `install.sh`'s `cat >` rewrite of `config.sh`, its `perl -i` and its `chmod +x` follow symlinks. In a shared checkout, a different-UID collaborator who can write a directory on one of those paths could swap in a link after the re-check and have the tool write or `chmod` a file that only the operator can write.
    - So the immediately-before-invocation re-check (`install_txn.py check --set install-tool`, and `--set sandbox-tool`) also refuses when **any directory** on the tool's write set, from `TARGET_ROOT` down to each leaf's parent, is writable by a principal other than the euid. **(r10, B2: agy F1)** A plain `g+w` test would skip both tools on every default Linux host (umask 0002 with user private groups gives 0775 directories), and when an access ACL is present the mode's group bits are the ACL mask, not the owning group's permissions. So the predicate is:
      - **Verified single-user private group (SUPG).** A gid `g` is a SUPG only if all of these hold: `getpwuid(euid)` and `getgrgid(g)` both succeed; `g` equals that passwd entry's `pw_gid`; the group's `gr_name` equals the euid's `pw_name`; the group's `gr_mem` is empty; and every entry returned by `getpwall()` whose `pw_gid` is `g` has `pw_uid` equal to the euid. If any lookup or enumeration raises or cannot be completed (`KeyError`, an NSS or `OSError` failure), `g` is **not** a SUPG, and the directory refuses (fail closed). Residual: a directory service that does not enumerate through `getpwall()` can hide another member whose primary gid is `g`. The other checks still bind.
      - **Always refuses:** an owner other than the euid; `o+w` in the mode (with an ACL, the mode's other bits are `ACL_OTHER`); a read of `system.posix_acl_access` that fails with anything other than `ENODATA`, `ENOTSUP` or `EOPNOTSUPP` (for example `EACCES` or `EIO`); an ACL that does not parse.
      - **No access ACL** (`ENODATA`; **(r10b, B2 review)** also `ENOTSUP`/`EOPNOTSUPP`, because on a filesystem without ACL support the mode bits are authoritative): `g+w` refuses unless the directory's gid is a SUPG.
      - **Access ACL present:** the mode's group bits are ignored as a group signal, because they are `ACL_MASK`. Each `ACL_USER`, `ACL_GROUP_OBJ` and `ACL_GROUP` entry is evaluated with its permissions ANDed with `ACL_MASK`. Masked write refuses for a named user other than the euid and for any named group. For `ACL_GROUP_OBJ` it refuses unless the directory's gid is a SUPG.
    - On refusal the tool is skipped with `fail` (exit 3, install committed), and the message names the directory and prints the manual command, as the current skip path does. `TARGET_ROOT`'s own parent is above the root and trusted (Q2).
    - Swapping an entry needs write permission on its parent directory, so after this check only a process running as the euid, or root, can still race the tool. That is the residual ESC-2(2b) asks the human to accept. Closing it fully means fd-relative writers inside both tools, which is the ESC-2(2b) follow-up.

### AD-8: Recovery record, trust anchor, atomicity, durability (Q3)

- **Location: `.git/hos-install-txn/` (r2 change; resolves SEC-M1).**
  - The installer already requires `.git` to be a directory (`:585`).
  - A commit cannot write under `.git/`, so the journal and backups can never be checkout content. The record survives reboot and the reaper. It moves with the tree. A clone does not copy it. It is never seen by `git add -A` or `.hos-manifest` (REQ-2.6, "not tracked" by construction).
  - It adds no write surface outside the target.
  - `.git` is opened `O_DIRECTORY`. Following a `.git` symlink is allowed, because only the operator can make one. **Exception (r3, SEC-R2-7):** a `.git` symlink whose resolved target lies inside `TARGET_ROOT` is refused, exit 1, nothing written. `hos-install-txn` itself is opened and created `O_NOFOLLOW`, mode 0700, with `mkdirat` failing on `EEXIST` (REL-S2's second line).
  - **Named REQ-1 exception (r4, pm C2).** Following an operator-made `.git` symlink that resolves **outside** `TARGET_ROOT` means the recovery record is written through a symlinked path component. That departs from the letter of REQ-1.2 and REQ-2.6 ("written under REQ-1"). The justification is the threat model: git cannot create `.git`, so only the operator can make that link (§2). This is an explicit exception, not an implicit one, and it holds only if the human accepts it in ESC-3(l3). It is the **only** symlinked component the installer ever follows. Everything under `.git/hos-install-txn/` is still walked `O_NOFOLLOW`.
  - **In-target test (r4, security note):** "resolves inside `TARGET_ROOT`" compares `realpath(.git)` with `TARGET_ROOT` **by path component**, never by string prefix, so `/x/repo-other` is not inside `/x/repo`. The test runs before recovery opens anything under `.git/` (S1a TD obligation).
  - Gitfile worktrees and submodules (`.git` is a file) are already refused by the `-d` test at `:586`. That stays as it is, and it is not a regression.
  - **Ownership and modes (r5, agy H2; replaces the round-3 SEC-R2-2 wording).** `hos-install-txn/` and `backup/` are directories owned by the euid with mode 0700. `journal` and `journal.tmp` are owned by the euid with mode 0600. On every load, anything else is exit 7. That covers `core.sharedRepository`, which can make `.git/` group-writable. **Entries inside `backup/` are not mode- or owner-checked.** A `linkat` or delete-rename backup *is* the original inode, and it keeps that inode's mode, for example 0664 under umask 0002. That is how rollback restores modes without a `chmod`. The integrity of a backup rests on two things: the euid-owned 0700 `backup/` directory, which no other user can traverse, and the `pre.sha256` check before restore (SEC-R2-5). A modified backup is a conflict, exit 7.
  - **Creation of the record directories (r8, agy medium).** Under `core.sharedRepository`, `.git/` can be setgid, and `mkdirat` would then give `hos-install-txn/` and `backup/` mode 02700, failing the exact-0700 load check. It can also carry a default ACL, which a new directory inherits. So each is created with `mkdirat(…, 0700)`, reopened `O_DIRECTORY|O_NOFOLLOW`, then `fremovexattr` of `system.posix_acl_access` and `system.posix_acl_default` (`ENODATA` is success), then `fchmod(0o700)`, which clears the inherited `S_ISGID`, then read back. The load check compares `st_mode & 0o7777` with 0700 (0600 for the files) and requires both ACL xattrs to be absent on the two directories. The markers below follow the file rule.
  - **Markers (r8, agy H97 and H184).** Two empty files, euid-owned, mode 0600, each fsynced with an fsync of `hos-install-txn/` after creation, and load-checked like `journal`:
    - `branch-created`: written by `publish --apply` as its first action (it runs only after `checkout -b` succeeded), and by a row-1 rollback before its restore checkout. It proves the installer created `<new>`.
    - `applying`: written by `publish --apply` after its precheck-all passes and **before** its first mutation. Its absence proves that no target path was mutated.
  - **Shared `.git/` (r8, codex medium CWE-732).** A principal who can write `.git/` can rename `hos-install-txn/` away, and the next run would see "nothing" and take the clean path. §2 places such a principal outside the model. `publish --prepare` detects the layout (`.git/` writable by a principal other than the euid, by the AD-7 predicate applied to the `.git/` directory; r10, B2: agy F1, so a user-private-group 0775 `.git/` does not print the NOTICE on every default Linux host) and prints a stderr NOTICE naming the residual. It does not refuse, because shared repositories install today and refusing them would gain nothing against a principal who already controls `.git/hooks`.
  - **Anchor premise (r3, SEC-R2-7):** "a commit cannot write under `.git/`" is stated for **patched git on case-sensitive Linux**. The CVE-2024-32002 class (case-folding filesystems, unpatched git) is outside it. The case-insensitive path validation below is the defence in depth.
  - **Same-mount requirement (r3, REL-R2-M1, CR-R2-S2):** every backup `linkat`, delete-rename into `backup/` and restore `renameat` crosses between `.git/hos-install-txn/` and a destination directory. Linux fails these with `EXDEV` across mounts, including two bind mounts of one filesystem (`st_dev` alone cannot detect that). So, during publish precheck-all and **before `hos-install-txn/` is created**, the publisher compares the mount identity of the `.git` fd with that of every destination directory in the plan. For a directory the plan creates, it uses the nearest existing ancestor. Mount identity is the pair (`st_dev`, `mnt_id`), with `mnt_id` read from `/proc/self/fdinfo/<fd>`. Any mismatch, or an unreadable `mnt_id`, means **exit 1, nothing written**. Two layouts are therefore unsupported: a `.git` symlinked to another mount, and a mount nested under the target that holds a managed path. This is ESC-3(l). With the check in place, cross-mount publishing is excluded rather than handled, and no copy path exists for deletes or restores. As defence in depth, an `EXDEV` that still occurs is an ordinary failure while backing up and gives exit 7 (journal kept) during restore.
- **Validation on every load (SEC-M1 b and d), even though the location is trusted:**
  - Each journal path is relative and normalized: no `..`, no empty or `.` components, nothing under `.git/`. A violation means exit 7.
  - Each backup is hashed and compared with its `pre.sha256` before it is restored. A mismatch is a conflict, exit 7.
- **Journal content:** a plan-ahead undo log.
  - Header: format version, nonce, start time, release, flags, the `pr` record, and **(r5, agy M502; replaces the round-3 SEC-R2-3 `st_dev`/`st_ino` binding)** the tree identity `(st_ino of TARGET_ROOT, st_ino of .git)`. `st_dev` is **not** bound. On Linux it can change across a reboot (dm/LVM minors, btrfs, loop devices, reordered NVMe), and recovery after a reboot is the case the record exists for. A same-filesystem move of the tree keeps both inode numbers and recovers normally, which matches "it moves with the tree". A copy of `.git/` into another tree, or a cross-filesystem relocation, gets new inode numbers: exit 7. Residual: on a filesystem whose inode numbers are not stable across a remount (some overlayfs setups), a post-reboot recovery fails closed with exit 7 and needs a human.
  - One entry per diff path: `op`, `pre` (absent, or type + `mode & 0o777` + `st_gid` + sha256), `post` sha256, backup name `backup/<index>` (unique by entry index), and temp name `<dir>/.hos-txn-<nonce>-<index>`.
  - **(r5, agy H3)** A directory delete is its own op, `rmdir`. It has no backup, no sha256 and no temp. Directories have no content to restore, and their children each have their own entries. It is applied after every entry for a path beneath it (AD-2 apply order). On rollback, which runs in reverse, it is undone first, so the children's restores have a directory to land in. SEC-R2-5's `S_ISREG` rule applies only to file backups, and `rmdir` entries have none.
    - **(r8, codex CWE-281; security r5 TD note 5)** `pre` records the directory's access controls in full: `(dir, st_mode & 0o7777, st_gid, access ACL bytes or none, default ACL bytes or none)`. Its owner is the euid, which the precheck-all guaranteed (AD-1).
    - **Undo:** `mkdirat(…, 0700)` so the directory is never briefly broader than intended (reliability r5 TD note 2); reopen `O_NOFOLLOW`; `fchown(-1, pre.gid)` if the inherited gid differs; the access ACL, set from `pre` or removed if `pre` has none (this strips anything inherited from the parent's default ACL); `fchmod(pre.mode)`; the default ACL, set from `pre` or removed; fsync the parent; read back every field. A failed step or read-back is exit 7, journal kept.
    - **Idempotency:** a directory whose read-back equals `pre` in every field is "at pre", skip it. Absent means restore it. A directory that differs only in those fields, as after a kill partway through the undo, is repaired by re-running the undo sequence on it. Anything else (a file, a link, a directory not owned by the euid) is a conflict, exit 7.
  - Trailer: byte length and sha256 of everything above it.
- **Atomic publish of the journal (REL-M1, CR-M2):**
  1. Write `journal.tmp`, fsync it, `renameat` it to `journal`, then fsync `hos-install-txn/`.
  2. Mutation begins only after that.
- **Torn-journal semantics (REL-M1 and SEC-S5 reconciled):**

| Found in `.git/hos-install-txn/` | Meaning | Action |
|---|---|---|
| nothing | clean | proceed |
| no `journal` (with or without `journal.tmp`, markers and backups) | no mutation began, or a commit completed | contained removal of the directory, then proceed |
| `journal` with a valid trailer and paths | interrupted run | roll back (below) |
| `journal` with an unparseable or invalid trailer, or invalid paths | corruption or tampering, never "committed" | **exit 7**, keep everything |

  A renamed `journal` is always complete when written. An invalid one is therefore never ours in a consistent state, and it is a hard stop.
- **Temp files (CR-M2, REL-M2):** temp names are fixed in the journal before any is created. Rollback unlinks every recorded temp that exists and is a regular file. It never globs. After recovery, the code asserts that no recorded temp remains.
- **Backups:** made immediately before each path changes.
  - The primary method is `linkat` of the original inode.
  - On **any** link failure other than the AD-1 symlink refusal (`EPERM`, `EMLINK`, …; `EXDEV` is excluded up front by the same-mount check), the fallback is a contained byte copy plus mode. The copy's data is fsynced before `backup/` is fsynced (SEC N1, REL-S3, REL-R2 note).
  - ENOSPC while backing up is an ordinary failure that rolls back.
  - File deletes are renames into `backup/`. Directory deletes are `rmdir` ops (above) and need no backup.
  - A copy-fallback backup gets `pre.gid`, `pre.mode` and, where the original had one, its access ACL, through the AD-1 procedure (r5; r8 order and group).
  - Restoring uses `renameat` from the backup. Because the same-mount check guarantees the rename is on one mount, rollback needs no free space (REL-S7). A residual `EXDEV` or `ENOSPC` keeps the journal and gives exit 7.
- **Durability barrier (REL-M3; the barrier is chosen and the claim is not softened beyond A4):**
  - After each backup link or copy, fsync `backup/`.
  - After each `mkdirat`, fsync the parent.
  - After each `renameat` or `unlinkat`, fsync the containing directory.
  - The commit is the `journal` unlink, then an fsync of `hos-install-txn/`. Only after that are the backups and the directory removed. Leftovers are cleared by the next run (table row 2).
- **Rollback (reverse order, idempotent):**
  - **(r8, agy H97) File rollback runs only when the `applying` marker exists.** Without it no target path was mutated, so rollback is the branch handling below plus removal of `hos-install-txn/`, and it never classifies a file. That covers an `--apply` precheck-all refusal, a kill between `prepare` and the first mutation, and a `checkout -b` failure.
  - If a path is at `pre`, skip it. A missing mode is re-applied from `pre` (CR NIT).
  - If it is at `post`, or absent while a backup exists, restore it, or remove it if `pre` was absent.
  - **Anything else is a conflict:** keep the journal, exit 7.
  - Created directories are removed only if empty.
  - Then restore the branch (AD-5). The in-process abort uses the same branch-state table as recovery (below).
  - A journal with zero backups is a no-op rollback, not a conflict (SEC N5).
  - **Errors** (EIO, ENOSPC, EACCES, EROFS) keep the journal and backups and exit 7. `hos-install-txn/` is removed only when every entry is verified at `pre` (REL-S4).
  - SIGINT, SIGTERM and SIGHUP are masked during rollback.
  - A kill during rollback is safe, because the next run repeats it.
- **Recovery (S3) runs right after the lock, before any other target read:**
  - **Real run:** roll back, print a NOTICE to stderr, then continue against the restored tree.
  - **Branch state when `pr` is recorded (r5, agy H1; replaces "HEAD is not `new` gives exit 7").** Classify the state **before** touching any file. Rollback idempotency then covers every kill point: after the journal rename and before `checkout -b`; between `checkout -b` and the first mutation; mid-apply; and mid-rollback, including after the branch restore.

    **(r8, agy H285) Precondition for rows 1 to 3:** `refs/heads/<orig>` exists and still resolves to `orig_sha`. If the operator committed on, pulled into or reset `orig` after the kill, rolling files back would land them on a different commit, and row 1's restore would move the tree onto it. Any `orig` tip mismatch, or a missing `orig`, is row 4.

    | HEAD | `refs/heads/<new>` | Meaning | Action |
    |---|---|---|---|
    | `new` | tip = `orig_sha` | killed after `checkout -b`, at any point up to commit or during file rollback | write `branch-created` if absent; roll back files (if `applying`); then restore the branch (AD-5) |
    | `orig` | absent | killed before `checkout -b`, or after the branch restore and delete completed | roll back files (if `applying`; normally all already at `pre`); no branch action |
    | `orig` | tip = `orig_sha` | killed between the restore checkout and the compare-and-delete; **or** (no `branch-created`) a branch of that name made by someone else after a kill before `checkout -b` | roll back files (if `applying`); compare-and-delete `new` **only if `branch-created` exists**, otherwise leave it and print a stderr warning naming it |
    | anything else (another branch, detached, `new`'s tip ≠ `orig_sha`, or the precondition fails) | any | the operator moved HEAD, committed, or moved `orig` | **exit 7**, journal kept (REL-S5) |

    Row 1 needs no marker test, because `prepare` refused a pre-existing `<new>` under the lock (AD-5), so `HEAD = new` at `orig_sha` after a kill is the installer's own branch. Rows 2 and 3 are safe to roll back on `orig` because `new` was created at `orig_sha` with no commit, and the precondition holds `orig` at that commit, so the working tree the journal describes does not depend on which of the two is checked out. Every file is still subject to the pre/post/conflict rule above, which catches an operator edit.
  - **`--dry-run`:** report what a real run would roll back, then **exit 9** with nothing written (REQ-2.11).
  - It also sweeps stale `hos-install-stage.*` directories in `$TMPDIR` that are owned by the UID and whose owner file names this `TARGET_ROOT`. The lock guarantees no live run uses them (SEC-S3). Until a next run happens, S stays in `$TMPDIR` until the 24 h reap (ESC-3j).
- **In-process abort (S2):** the bash EXIT trap calls `install_txn.py abort --root-fd 9` when a journal exists and the run did not commit. The publisher's signal handlers set a flag that it checks between ops, then it rolls back. A failed abort surfaces exit 7. **(r8)** `abort` follows the marker rules above, including the precondition and row 3's marker gate. **(r10, B2: agy F2)** Any branch precondition failure, post-restore `symbolic-ref HEAD` mismatch or compare-and-delete mismatch in `abort` is exit 7 with the journal kept, never S1b's warn-and-leave (AD-5). The explicit `checkout -b` failure path calls `discard` (AD-5), not `abort`.
- **Orphan publisher (S3, SEC-S4):** the publisher records `getppid()` at start and checks it at every op boundary. If the parent has died, it stops at that boundary, leaves the journal, and exits. The next run recovers.
- **Why roll back, not forward:** rolling forward needs durable new contents and replays a dead run's decisions while the operator is absent (Q3).

### AD-9: Exit codes and messages

| Code | Meaning | Target state | Retry? |
|---|---|---|---|
| 0 | committed | new install | n/a |
| 1 | **not committed**: a pre-commit failure (gate `ERRORS>0`, unstaged write, absent-without-delete, ship-set mismatch, target changed, source symlink, missing helper, a `flock` error; r8: a managed path owned by another user or in a group the operator cannot set, an invalid pack name, a pack-closure mismatch) | untouched if before publish. From S2: rolled back if publish began. In S1b: may be partial after the first publish mutation, and the message says so. | fix, then retry |
| 2 | usage (unchanged) | untouched | n/a |
| **3** | **committed, but a post-commit step failed** (`git commit`, push, PR create, a post-commit tool skipped on its re-check). This was exit 1 at `:2579`. | new install | finish by hand |
| 4 | drift or abort hard-stop (unchanged) | untouched | after resolving |
| **6** | containment refusal | untouched (stage-in); rolled back (write-time, S2 on) | after fixing the link |
| **7** | recovery needs a human: a conflict, a corrupt or invalid journal, a rollback I/O failure, a branch mismatch, or a failed abort | journal and backups kept | **no** |
| **8** | another run holds the lock | untouched | **yes** |
| **9** | dry run: a recovery is pending | untouched | real run recovers |
| 129/130/143 | signal (unchanged) | before publish: untouched. From S2: rolled back. | yes |

Templates go to stderr; the TD fixes the wording. Paths are always printed relative to the root.
- **6:** `ERROR: refusing to install — <rel> is a <symlink|FIFO|…>[ (parent of <rel2>)]. HOS never writes or reads through links or special files in the target. Replace it with a real file or directory and re-run. Nothing was changed.`
- **7:** `ERROR: an interrupted hos_install.sh run (started <ts>, <release>) could not be rolled back automatically: <reason>. Pre-run copies are in .git/hos-install-txn/backup/ (index in .git/hos-install-txn/journal). Restore by hand, delete .git/hos-install-txn/, and re-run. Re-running without doing this will stop here again.`
- **8:** `ERROR: another hos_install.sh run is in progress on <root>. Nothing was changed. Retry when it finishes.`
- **9:** `NOTICE: an interrupted install (started <ts>) is pending; a real run will roll back <n> path(s) first.`
- **NOTICE (recovery):** `NOTICE: rolled back an interrupted install (started <ts>): <n> path(s) restored.` This line is the only signal (Q6).
- **3:** the existing `fail` text, plus `The upgrade itself is installed (committed).`

### AD-10: Flag interactions

- **`--dry-run`:** lock, then recovery check (exit 9), then precheck (exit 6), then today's `[dry]` walk run against S (S1b on). There is no publish, journal or branch, and the lock is released on exit. The `[dry]` text names `TARGET_ROOT` (category 3), so it is unchanged.
- **`--pr`:** eligibility stays early. The branch follows AD-5.
- **`--squash`, `--force`, `--prune`, `--brownfield`, `--scaffold-pack`, `--full`, `--pack`:** semantics unchanged. All their writes happen in S.
- **Exit 4:** happens before publish, so the target is untouched (AC-2d).

### AD-11: Slice-interim guarantees (CR-S2, REL-S6)

| After | Containment | Transaction |
|---|---|---|
| S1a | Check-time: a checked-set refusal before any write. **Complete under A1**, because a planted link exists before the run and no concurrent process is assumed. Reads go through the contained read before stage-in. Bash still writes in place. This is the check-then-act form that REQ-1.3 permits only with human acceptance. It is listed in ESC-2 and must be cleared before the S1a code PR merges (pm C1). | unchanged from today |
| S1b | Write-time (AD-1) | Pre-publish failures write nothing. Publish does a precheck-all before its first mutation, so only I/O errors or a hostile race mid-apply can leave a partial tree. **There is no rollback, and no rollback claim is made.** |
| S2 | same | in-process rollback of publish |
| S3 | same | kill recovery. REQ-2 complete. |

`docs/CUSTOMIZATION.md` states each slice's guarantee *as delivered* when that slice merges. No slice's docs claim a later slice's guarantee.

### AD-12: Test fault hook (SEC-S8, CR-S3)

- `HOS_INSTALL_TEST_FAULT=<fail|kill|enospc>@<point>` is honoured **only** when `HOS_INSTALL_TEST_MODE=1` **and** both `TARGET_ROOT` and S resolve physically under `$TMPDIR`. The gating logic lives only in `install_txn.py fault <point>`.
- Bash call sites invoke it only when the variable is set.
- When the hook is active it prints a loud stderr line. When the variable is set but the gate fails, it prints "fault hook ignored".
- It can only cause a failure, a self-SIGKILL, or a simulated ENOSPC. It never skips a check or forces success.
- An inert-by-default test is required.
- **Point ownership:**
  - **S1b:** pre-publish points `B`, `C-phaseB`, `E-rsync`, `E-list`, `F`, and `enospc@build` (ENOSPC/EIO in S, REL-M4).
  - **S2:** `publish-mid-apply`, `publish-after-apply`, `publish-between-stamps`, `backup-enospc`, `rollback-eio`, `journal-before-rename`, `journal-after-rename`.
  - **S3:** reuses S2's points with `kill`.
- **AC-2b mapping:** "inside the shipped-file copies" is `publish-mid-apply`. "After Phase B, before manifest" is `publish-after-apply`. "Between `.hos-manifest` and `.hos-release`" is `publish-between-stamps`. A kill during the build writes nothing to the target. S is swept by the next run.

---

## 4. Open questions answered

- **Q1:** A, no override. The scope is explicit in ESC-1.
- **Q2:** default confirmed. The root is resolved with `pwd -P` and pinned on fd 9.
- **Q3:** staging tree plus a plan-ahead journal; roll back; the record lives in `.git/hos-install-txn/`; the lock is `flock` on the root fd; a real run recovers and continues, while a dry run exits 9.
- **Q4:** confirmed. Both tools run after commit, before the `--pr` commit, using the HOS-source copies.
- **Q5:** deferred. Detection is cheap (`.git/hos-install-txn/journal`). The worker files the follow-up when S3 merges.
- **Q6:** stderr only, no audit event.

---

## 5. ESC items, grouped by when the human must answer

Every item has a recommended default, and the design is buildable under the defaults. Group I must be answered before this design PR merges, because a non-default answer changes the ADR itself. Group II is cleared before the code PR of the delivering slice merges. The `bootstrap/**` protected-surface gate makes that timing enforceable. Group II does not block any TD or build.

### Group I: answer BEFORE the design PR merges

A non-default answer to any question in this group reworks this ADR (AD-1, AD-6 or AD-8) before any slice is designed.

**Q-I.1 (ESC-1, REQ-1.4 / Q1): a symlink, FIFO, socket or device at a path the installer manages.** An entry like this anywhere in the checked set (AD-4) refuses the whole run with exit 6, and nothing is written. Answer separately for each scope:
- **(i) tracked managed paths**, for example `.github/` linked in a monorepo. Options: **A**, refuse with no override; **B**, a per-path audited opt-in (a new permission surface and a new trust decision). **Default: A.**
- **(ii) git-ignored, untracked, operator-local paths** that a commit cannot plant: `.ai-local/`, a git-ignored `scripts/framework/config.sh`, and `.claudetmp/` under `--brownfield`. Options: **A**, refuse; **B**, as in (i); **C**, skip that path with a stderr warning, never reading or writing through the link. C needs a REQ-1.4 amendment, and a skipped `config.sh` means the install runs without the consumer's saved values. **Default: A.**
- **(iii) symlinked custom agents inside `.claude/agents/`.** Options: **A**, refuse; **B**, as in (i). **Default: A.**

**Q-I.2 (ESC-3(d), data retention; delivered in S2): pre-run copies of consumer files kept inside `.git/`.** While a publish is running, and after a kill until the next run recovers, `.git/hos-install-txn/backup/` holds pre-run copies of the files being changed. Those can include consumer-edited files such as `CLAUDE.md`, `.claude/settings.json` and `scripts/framework/config.sh`. The directory is mode 0700, invisible to `git status`, never committed, and not copied by a clone. It is removed on commit or after a successful rollback. After an exit 7 it stays until the operator deletes it by hand, as the exit-7 message instructs. Options:
- **A**, keep the backups in `.git/hos-install-txn/` as described.
- **B**, keep them in a per-user state directory outside the target. This adds a write surface outside the target and a `HOME` dependency, and an out-of-tree location is not authenticated by location (§6). The ADR would need to be reworked.
- Not keeping backups at all is not an option. REQ-2.3 requires changed consumer files to be restored after a failed publish.
**Default: A.**

**Q-I.3 (ESC-3(e), file identity; delivered in S1b): every published file gets a new inode.** *(r5: re-opened for re-confirmation. On 2026-12-12 the human ruled A on the round-4 text, which said POSIX ACLs are dropped. The second review showed that dropping an access ACL can **broaden** access, because the group mode bits are the ACL mask and become owning-group permissions. Round 5 therefore changes A to preserve the access ACL, fail-closed (AD-1). This narrows what A does. It does not widen it, but it is a different behaviour from the one ruled on, so the human confirms it. It was decided A by the human-proxy on 2026-12-13, was not overruled, and is accepted by the human's approval of this design PR.)* Each write is a temp file plus a rename (AD-1), never an in-place write. This is the basis of write-time containment and of the hard-link backups (AD-8). Compared with today's in-place `cp`, a managed file that is hard-linked elsewhere stops being linked, its extended attributes **other than the POSIX access ACL** are not carried over, and its mtime is not guaranteed. Its mode is kept, masked to `0o777`. **Its access ACL is kept.** If the ACL cannot be applied and verified on the replacement, the run fails before commit and does not publish a replacement with broader access. Options:
- **A (r5)**, accept as described, with the access ACL preserved fail-closed.
- **B**, as A, plus a best-effort copy of xattrs, which include POSIX ACLs, onto the temp file before the rename. Hard links still break. This adds work in S1b without reworking the ADR.
- **C**, keep writing in place for files with more than one link. That brings back check-then-act, breaks the hard-link backup, and reworks AD-1 and AD-8.
**Default: A.**

**Q-I.4 (ESC-3(l), `.git` layouts; part (l1) delivered in S2, parts (l2) and (l3) in S1a).** The recovery record lives in `.git/hos-install-txn/` (AD-8). Three decisions follow from that:
- **(l1) A `.git` on a different mount from a managed destination directory is refused** with exit 1, and nothing is written. This covers a `.git` symlinked to another filesystem, and a nested mount or bind mount under the target that holds a managed path. That layout installs today. With this ruling it would stop working. Options: **A**, refuse; **B**, support it by adding a copy fallback to rollback. B means rollback can fail when the disk is full, which brings back the dependency on free space that REL-S7 removed, and it reworks AD-8. **Default: A.**
- **(l2) A `.git` symlink that resolves inside the target is refused** with exit 1, and nothing is written. Otherwise the journal would live in checkout content, which a commit can forge. The test compares path components (AD-8). Options: **A**, refuse; **B**, allow it. B is not recommended, because it reopens SEC-M1. **Default: A.**
- **(l3) Named REQ-1 exception.** A `.git` symlink that the operator made and that resolves **outside** the target, on the same mount, is followed when the record is written. That departs from the letter of REQ-1.2 and REQ-2.6, which require the record to be written without following a symlinked component. Only the operator can create `.git`, because git refuses to. This is the only link the installer ever follows. Options: **A**, accept it as a named exception to REQ-1.2 and REQ-2.6; **B**, refuse any `.git` symlink with exit 1, nothing written. B needs no exception, but a gitdir-symlink layout that installs today would stop working. **Default: A.**

### Group II: clear before the delivering slice's code PR merges

- **ESC-2 (REQ-1.3 check-then-act residuals; clear before the S1a code PR merges).** REQ-1.3 permits check-then-act only if the human accepts it. Two places use it:
  - **(2a) S1a interim containment (pm C1).** Until S1b merges, the checked-set refusal happens at check time, and bash still writes in place (AD-11). This is complete under A1. A hostile concurrent writer could swap a link between the check and the write: a same-UID process, or (r8, codex CWE-367) another user or group with write access to a checkout directory in a shared checkout, who could then redirect an operator write to a file only the operator can write (§2).
  - **(2b) the post-commit tools (from S1b).** `install.sh` and the sandbox generator are check-then-invoke. (r5: `install.sh` no longer executes the target's `hos_tmp_root.py` or `check_agents_static.sh`; AD-7.) **(r8, codex CWE-367)** The re-check skips a tool (exit 3, install committed, manual command printed) when any directory on its write set is writable by a principal other than the euid. That is a new consumer-visible skip in shared checkouts. After it, the residual window is open only to a process running as the operator's euid, or root.
  - **Default: accept both for v0.7.0.** (2a) ends when S1b merges. For (2b), the worker files follow-ups for fd-relative writers in both tools. The tool-root argument is now delivered in S1b (r5).
- **ESC-3 (product-boundary clearance, CORE checkpoint).** Clear each item before the code PR that delivers it merges. The slice is in brackets. Items (d), (e) and (l) are in Group I.
  - (a) new exit codes 3, 6, 7, 8 and 9. Post-commit failures move from 1 to 3. [3: S1b; 6 and 8: S1a; 7: S2; 9: S3] **Includes the AC-2c test-change list (pm C3).** AC-2c says the existing tests "pass unchanged". Each slice TD lists every existing test it edits, with the old and the new assertion. Each change must be limited to output ordering or an exit code listed in this item. The human accepts that list as part of clearing (a) for that slice. An existing-test change outside those two kinds is a regression and fails AC-2c.
  - (b) a run that records any error now writes nothing [S1b]
  - (c) **the config and sandbox steps run after commit, using the HOS-source tools** [S1b] (pm C4; traced at `1aa4e0402`). What a consumer sees:
    - **Config step, interactive.** "Interactive" means stdin is a terminal (`-t 0`) and `HOS_NO_CONFIG` is not `1`. Today the step runs `scripts/framework/install.sh` only if the target already has its own copy (`:1729`, `:1735`). That file is not shipped (N7), so a normal fresh consumer install never prompts. It prints `Placeholders still present as raw tokens in scaffolded agents: <keys>` and a hint to run a file that does not exist. After S1b the HOS-source copy always runs. On any interactive run where placeholder keys remain after the build (normally a fresh install, or an upgrade that adds a new key), the consumer sees `Configuring project values via scripts/framework/install.sh (<keys>) …`. Then come `install.sh`'s Step 4 prompts: for each unset value, `  <KEY>: <description>`, an optional `  Default: <value>` and `  Value: `; for an existing value, `  New value (or Enter to keep): `; and the `HOS_TMP_ROOT` prompt, which re-asks with `  Enter a different HOS_TMP_ROOT [<default>]: ` until the value validates. An upgrade whose `config.sh` already holds every key sees no prompt, as today.
    - **Sandbox step, human role, no `settings.local.json`.** The prompt `Handoff directory for this Human clone (absolute path, no default): ` already appears today when stdin is a terminal and `HOS_HANDOFF_DIR` is unset. Only its position changes, and the target's copy of the generator is never used.
    - **When.** Both prompts now come at the end of the run, after the install is committed and before the `--pr` commit (AD-5). Today they come in the middle of the run. If the consumer presses Ctrl-C at a prompt, the install stays committed, placeholders stay as raw tokens, and the exit code is 130. With `--pr`, the tree is left uncommitted on the PR branch (the REL-S5 residual).
    - **Non-interactive, CI, cron or piped stdin, or `HOS_NO_CONFIG=1`.** No prompt, the same warnings as today, and the same exit code. A tool's non-zero exit is still only a warning (AD-7).
    - **`--dry-run`:** unchanged.
  - (f) a consumer's `scripts/oversight/.venv` survives on hosts without rsync [S1b]
  - (g) a test-only fault hook, double-gated (AD-12), ships in the protected installer [S1b]
  - (h) the installer now runs the HOS-source `install.sh` and `gen_sandbox_config.py`, never the target's copies [S1b]
  - (i) a stderr NOTICE when the installer bundle sits inside the target [S1a]
  - (j) after a kill, the staging copy (ship set and consumer edit targets, **not** `.ai-local` contents) persists in `$TMPDIR` (mode 0700) until the next run or the 24 h reap [S1b]
  - (k) setuid, setgid and sticky bits on managed files are dropped [S1b]
  - (m) **(r5)** no git hook runs on the installer's internal git calls (`core.hooksPath=/dev/null`): eligibility, `checkout -b`, the branch restore and delete, rollback and recovery. A consumer's post-checkout hook no longer fires when the upgrade branch is created. The `--pr` commit and push hooks still run, as today [S1a for `:677-707`; S2/S3 for rollback and recovery]
  - (n) **(r5)** an invalid path in `.hos-manifest` (absolute, `..`, or `.git`) refuses the run with exit 1, and nothing is written. Today it would be acted on [S1a]
  - (h) addendum **(r5)**: the HOS-source `install.sh` is called with `--tool-root` and `--no-validate`. When the installer launches it, it never runs the target's `hos_tmp_root.py` or `check_agents_static.sh`, and it prints the validation hint instead [S1b]
  - (o) **(r8, codex CWE-281 and CWE-61)** new pre-publish refusals, each exit 1 with nothing written: a managed file or directory the run would replace or delete that is owned by another user, or whose group the operator cannot set. Today such a file is overwritten in place and keeps its owner. An invalid pack name from `--pack`, `config.sh` `PACK=` or a `requires` entry is still exit 1, as today, but is now refused before any lookup rather than after the closure walk. A symlink or special entry in an active consumer pack refuses with exit 6 (as for every checked path); today it is read through. Also new: a stderr NOTICE when `.git/` is writable by another principal (AD-8) [S1a for the pack checks; S1b for owner and group; S2 for the NOTICE]

  **Default for Group II ESC-3 items: proceed.** Everything listed narrows behaviour, fixes a bug, or is small and documented.

---

## 6. Alternatives considered

| Alternative | Rejected because |
|---|---|
| Bash `[[ -L ]]` walks at each write site | check-then-act at about 60 sites; reads and rsync stay uncontained |
| A per-operation Python helper at each site, in place | correct, but rewrites about 60 sites and every read, and needs an rsync replacement |
| Git-based transaction (stash, worktree, reset) | ignored state is not covered, and git operations become destructive |
| Copy the whole target and swap it | copies the consumer's whole repo; a live checkout cannot be renamed atomically |
| Roll forward | AD-8 |
| Journal in-tree as a self-ignoring `.hos-install-txn/` (round 1) | it is checkout content: a committed forged journal drives writes during recovery (SEC-M1) |
| An in-tree journal authenticated by an out-of-tree marker in `~/.local/state` | adds a write surface outside the target and a `HOME` dependency; `.git/` gives the same authentication by location |
| Journal in `$TMPDIR` | lost on a tmpfs reboot and to the reaper |
| PID lock file | the #1616 failure class |
| Refuse on the diff rather than the checked set | dry-run could not predict it, and it would come after the build |

---

## 7. Consequences

- **Positive:**
  - "Nothing written" on exit 4 becomes true.
  - Every pre-publish failure is free.
  - Containment lives in one testable module, and reads are contained as well as writes.
  - The installer stops executing checkout copies of its tools (N7).
  - #2542 S2b can widen the ship set safely.
- **Costs:**
  - the stage-in copy;
  - about 150 `TARGET_REPO` references to sort into AD-4's categories;
  - fsync latency, in the order of hundreds of directory fsyncs per publish (seconds at worst);
  - a protected-surface PR for every slice;
  - inode replacement.
- **Residuals:**
  - the directory-rename race;
  - ESC-2;
  - NFS/FUSE `flock`;
  - power loss on filesystems that ignore `fsync`;
  - an exit-7 conflict needs a human;
  - the REL-S5 `--pr` windows (AD-5);
  - **(r5)** the `--pr` `commit` and `push` run the repository's hooks after commit, as today (AD-3);
  - **(r5)** a post-reboot recovery on a filesystem with unstable inode numbers fails closed with exit 7 (AD-8);
  - **(r5)** stale-agent and `--prune` *authorization* rests on the checkout's `.hos-manifest` (outside #2635; tracked by #2655);
  - **(r5)** #2059: `config.sh` value serialization;
  - **(r8)** the post-commit tools' remaining race is open to a process with the operator's euid, or root, not to other users (AD-7, ESC-2(2b));
  - **(r8)** a principal who can write `.git/` can hide a pending recovery record; such a principal already controls `.git/hooks`, and the layout gets a NOTICE (§2, AD-8);
  - S1a's check-time containment until S1b, which in a shared checkout is open to other users with write access too (ESC-2(2a)).

---

## 8. Slice plan (each at most 15 files; each slice's TD is written when it is built)

**S1a: root pin, lock, contained read, checked-set precheck.** REQ-1.1, REQ-1.3 to REQ-1.5 and REQ-1.8 under A1 (AD-11), REQ-1.9, REQ-2.9 (lock).
- **Files (10):**
  - `bootstrap/lib/install_txn.py` (new: `lock`, `read`, `check`, the checked-set declaration, `S_ISREG` gating);
  - `bootstrap/hos_install.sh` (`pwd -P`, the prerequisite block moved, the bundle check and NOTICE, fd 9 and lock, `_tgit`/`_tgh` with timeouts and `core.hooksPath=/dev/null`, `TARGET_ROOT` above the precheck, the precheck immediately before `:677`, exits 6 and 8; **r5:** `python3 -I` on every `-c`/stdin call, `.hos-manifest` path validation, the source-side symlink walk for REQ-1.9; **r8:** the `:976-977` counters take the path from `sys.argv`, pack-name validation before lookup and the closure equality assertion, the brownfield `<ts>` computed before the precheck);
  - `tests/framework/test_install_txn_unit.py` (new; includes FIFO and device, and bundle completeness);
  - `tests/framework/test_install_containment.py` (new; AC-1 for every writer class including `--pr` and a sentinel outside the target; the lock gives exit 8; **r6:** an invalid `.hos-manifest` path gives exit 1 with nothing written (ESC-3(n)); `core.hooksPath=/dev/null` on the S1a-owned git calls (ESC-3(m)); the source-side symlink walk gives exit 1, and `--dry-run` reports it too (AD-6); **r8:** a symlink in an active consumer pack, and in a dependency pack reached through `requires`, gives exit 6 with nothing written on a flagless upgrade; a pack name such as `../x` in `config.sh` `PACK=` or in `requires` gives exit 1 before any lookup; a `--brownfield` agent filename containing `'`, `;` and `)` is handled as data (AD-3));
  - `tests/framework/test_install_checked_set_static.py` (new; AD-4 check (i); **r6:** no `python3` call without `-I` whose program is not a script path; **r8:** this includes bare heredocs, and no `python3 -c` program text contains a shell expansion (AD-3));
  - the existing install tests that pin moved prerequisite output (up to 2);
  - `docs/CUSTOMIZATION.md`;
  - TD-2635-S1a;
  - the prompt artifact.
- **Acceptance:** AC-1, the lock test, the static test, and AC-2c.

**S1b: staging, build-in-S, publish (no journal).** REQ-1.2, REQ-1.3 (write-time), REQ-1.6, REQ-1.7, REQ-2.1, REQ-2.2 (pre-publish), REQ-2.4, REQ-2.7, REQ-2.8, REQ-2.10 (in-process), REQ-2.11.
- **Files (14, r5):**
  - `install_txn.py` (`stage`, `publish` with the diff rules and precheck-all, the delete list, ship-set verify, the staging-path scan, the mode mask, `fault`);
  - `hos_install.sh` (repoint; categories 1 to 3; `txn_note_delete`; the gate; the branch before publish with trap restore; post-commit reorder; HOS-source tools; exit 3; fault call sites; **r5:** the brownfield `<ts>` is passed into the build in S; r8: computing it moves to S1a);
  - **(r5)** `scripts/framework/install.sh` (`--tool-root`, `--no-validate`; the legacy call forms are unchanged). Its tests go in `test_install_transaction.py`. The slice is now 14 files;
  - the unit tests;
  - `tests/framework/test_install_transaction.py` (new; AC-2a at B, C, E, F and `enospc@build`; AC-2d; branch unchanged);
  - `tests/framework/test_install_content_embedding.py` (new; target **not** under `$TMPDIR`; published bytes contain no staging path and equal the pre-change installer's);
  - `tests/framework/test_install_staged_set_differential.py` (new);
  - existing tests that pin moved output (up to 3);
  - `docs/CUSTOMIZATION.md`;
  - TD;
  - the prompt.
- **Acceptance:** AC-2a (pre-publish), AC-2c, AC-2d, the AD-4 checks (ii) and (iii), and the fault hook inert by default.

**S2: journal in `.git/`, backups, in-process rollback.** REQ-2.2 (during publish), REQ-2.3, REQ-2.6, REQ-2.10 (journal-backed).
- **Files (8):**
  - `install_txn.py` (journal format and trailer, atomic rename, backups and fallback, the fsync barrier, rollback, `abort`, signal masking, branch restore with validation; **r5:** `publish --prepare`/`--apply`, the `rmdir` op, the branch-state table);
  - `hos_install.sh` (EXIT-trap abort; exit 7);
  - the unit tests;
  - `test_install_transaction.py` (publish-internal faults: mid-apply, a symlink raced at write time, SIGTERM, backup ENOSPC, rollback EIO giving exit 7, journal kill points before and after the rename; **AC-2a cross-mount row (r3):** a mount-identity mismatch between `.git` and a destination directory gives exit 1, and a target snapshot equal to the pre-run snapshot shows nothing was written, with no `.git/hos-install-txn/`. Run it with a real bind mount under `unshare --user --mount` where the host allows that, and always run it as a unit test with an injected `mnt_id` probe; read-only `.git` gives exit 1 before any mutation);
  - `tests/framework/test_install_txn_journal.py` (new; invalid paths, torn trailer, branch-name validation, zero-backup no-op);
  - `CUSTOMIZATION.md`;
  - TD;
  - the prompt.
- **Acceptance:** AC-2a (publish-internal points) and REQ-2.3 in full.

**S3: kill recovery.** REQ-2.5, REQ-2.6 (survival), REQ-2.9 (pending), REQ-2.12.
- **Files (8):**
  - `install_txn.py` (`recover`, the torn-journal table, temp cleanup and assertion, the orphan-parent check, the stale-S sweep);
  - `hos_install.sh` (recovery step, exit 9, NOTICE);
  - `tests/framework/test_install_recovery.py` (new; AC-2b at the three mapped points; a kill during rollback; a conflict; a pending run followed by a new run; an orphan publisher; a branch switched after the kill; a moved tree. **r5:** one row for each branch-state table row in AD-8, including a kill at `journal-after-rename` before `checkout -b`, and a kill after the branch restore but before the delete; a `--prune` kill that needs `rmdir` undone; a same-filesystem move that recovers, and a `.git/` copied into another tree that gives exit 7);
  - the unit tests;
  - `docs/CUSTOMIZATION.md` and the README install section (REQ-2.12 complete, including exit 8 retryable and exit 7 not);
  - TD;
  - the prompt.
- **Acceptance:** AC-2b and AC-2c. The worker files the Q5 follow-up.

### Slice TD obligations (binding; deferred SHOULD_FIX detail)

| Slice TD | Must specify |
|---|---|
| S1a | the exact checked-set declaration and its stage-time computability (AD-4); the static parser's assignment resolution and enumeration rule (CR-S5, SEC-S6); a timeout value for every `_tgit`/`_tgh` network call under the lock: `ls-remote` `:695`/`:701`, and later push and PR create (REL-S1); the `flock` errno map (REL-S2); the NOTICE wording for a bundle inside the target (SEC-S9); **(r3)** `_tgit` unsets `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY` and `GIT_NAMESPACE`, and verifies `rev-parse --absolute-git-dir` equals `realpath(TARGET_ROOT/.git)` and `--show-toplevel` equals `TARGET_ROOT`, with a mismatch giving exit 1 (SEC-R2-1); a `.git` symlink that resolves inside `TARGET_ROOT` is refused, exit 1, and the anchor premise is stated as "patched git, case-sensitive Linux" (SEC-R2-7, AD-8); **(r4)** the in-target test compares `realpath(TARGET_ROOT/.git)` with `TARGET_ROOT` component by component (path-component containment, never a string prefix, so a sibling such as `<root>-x` is not inside), and it runs before anything under `.git/` is opened (security note); the AC-2c test-change list: every existing test edited, with its old and new assertion, each limited to output ordering or an ESC-3(a) exit code (6, 8), presented for human acceptance under ESC-3(a) (pm C3); **(r8)** the brownfield `<ts>` computed once before the precheck and passed into `_brownfield_migrate` in place of the `date` call at `:924`, so the report path is in checked set (c) at S1a precheck time (agy medium); the SEC-R2-4 path helper in `install_txn.py` (relative, normalized, no `..`, no empty or `.` component, any `.git` component rejected case-insensitively including trailing-dot and trailing-space variants), used by `.hos-manifest` validation and reused by S2 for journal paths (agy medium); the `:976-977` counters rewritten to a fixed single-quoted program reading `sys.argv`, the static rule against shell expansion in `python3 -c` program text and unquoted heredoc delimiters, and the agent-filename regression test (codex CWE-94, AD-3); pack-name validation at the entry of `_pack_closure_visit`, the contained closure computation, AD-4(d2) checking, the bash/Python closure equality assertion, and the names-only error listing (codex CWE-61); the `-I` static rule covers bare `python3 <<` heredocs (agy low); every AD-4 cross-reference the TD relies on is re-checked against the final ADR text (code-review r5 advisory 8); **(r10, B2: codex F6, CWE-15)** `_tgit`, and the git calls of the pre-lock source fetch, also unset `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` and every `GIT_CONFIG_KEY_<n>`/`GIT_CONFIG_VALUE_<n>`, and the transport overrides `GIT_SSH_COMMAND`, `GIT_SSH`, `GIT_PROXY_COMMAND`, `GIT_EXEC_PATH` and `GIT_ASKPASS`, so `ls-remote` under the lock cannot run an injected command, with a test that sets each and asserts it has no effect; **(r10b, B2 review)** unsetting `GIT_SSH_COMMAND`, `GIT_SSH`, `GIT_ASKPASS` and `GIT_PROXY_COMMAND` is a consumer-visible behaviour change, and the TD documents it in the consumer notes (`docs/CUSTOMIZATION.md`/README) |
| S1b | the full delete-site list with `txn_note_delete` pairing, and a static test for it (REL-M4); confirmation that the build never reads `.ai-local` contents (probe-only); the differential fixture's path list (CR-S5); the re-anchored category-3 site list (CR-M1); the exit-3 mapping of every post-commit `fail`; the worker files the `:1937` fallback follow-up; **(r3)** a kill during the S1b publish leaves unrecorded `.hos-txn-*` temps that a later `--pr` `git add -A` could commit. The TD either excludes them from the `--pr` staging and cleans them at the next run's start, or states the residual explicitly next to AD-11 (REL-R2 note); **(r4)** the AC-2c test-change list as in S1a, covering exit 1 to 3 for post-commit failures and the moved config and sandbox output (pm C3); the ESC-3(c) consumer-visible text as §5 states it, checked against the built code. The "Run later" and "run: bash …" hints name a command that still works after the run. A fetched `HOS_SOURCE` is a temp directory removed on exit (`:411-412`), so the hint must not name it (pm C4); **(r5)** the access-ACL copy and read-back on replacement, its errno map, and a test on a file with a named-user ACL (AD-1, Q-I.3); `install.sh --tool-root`/`--no-validate` and the printed validation hint (AD-7); passing S1a's pre-computed brownfield `<ts>` into the build in S (AD-4; r8: the computation itself is S1a); **(r8)** the AD-1 ACL order (`fsetxattr` then `fchmod`), the composed-ACL and mode read-back, a minimal ACL treated as none, and removal of an inherited access ACL when the original had none, with tests for: a build mode change (`+x`) on a file with a named-user ACL; an original with no ACL under a parent with a default ACL; a minimal ACL (agy H66, codex CWE-281, security r5 note 1); the snapshot `st_uid`/`st_gid`, the precheck-all owner and group refusals (exit 1, ESC-3(o)) and `fchown(-1, pre.gid)` before `fchmod`, with tests (codex CWE-281); target directories keep the kernel-inherited `S_ISGID`, read back; after `mkdtemp`, `fchmod(S, 0o700)` before the `lstat` verification, so a setgid `$TMPDIR` does not fail it (agy medium); probe-only snapshot holds no hash, the S placeholder is compared with empty bytes, and the flag is set only for `.ai-local` entries present at stage-in (agy low); on a fresh install `:782` generates `.ai-local/sample.salt` inside S, which puts a secret in `$TMPDIR` and contradicts ESC-3(j)'s "not `.ai-local` contents": the TD either generates the salt at publish through the contained writer, so no secret byte is ever in S (preferred), or amends ESC-3(j) for human clearance (agy low); the AD-7 writable-by-another-principal directory check in `check --set install-tool` and `--set sandbox-tool`, with a test where a shared-group-writable directory (r10: not a SUPG) on the write set skips the tool with exit 3 (codex CWE-367); **(r10, B2: agy F1)** the AD-7 split predicate and the SUPG verification, with tests: a user-private-group 0775 directory passes; a shared-group 0775 directory refuses (exit 3); an ACL directory with a named-user write entry refuses; an ACL directory whose mask hides group write passes; an NSS lookup failure (injected) refuses; **(r10b, B2 review)** an `ENOTSUP` filesystem with a SUPG 0775 directory passes; the `system.posix_acl_access` binary parse (version-2 header, 8-byte `(tag, perm, id)` entries, total length `4 + 8n`), where an unknown tag, a bad length, or a named entry with no `ACL_MASK` "does not parse" and refuses; the SUPG result computed once per gid per run and cached; a `getpwall()` enumeration that raises or exceeds a TD-specified bound "cannot be completed" and refuses; the skip message names an unverifiable or shared group as the cause; **(r10, B2: codex F4, CWE-367)** validation and mutation use the same pinned destination-directory fds; the snapshot records `(st_dev, st_ino)` for every destination directory and ancestor, and any reopen of a directory by name verifies them, failing closed (exit 1, or 6 for a link) on a mismatch, so a real directory substituted after the snapshot cannot pass `O_NOFOLLOW`; **(r10b, B2 review)** that `(st_dev, st_ino)` snapshot is in-run only and never journaled, consistent with AD-8's `st_dev` non-binding; the post-commit checkout-back and `branch -D` (`:2519-2520`) go through `_tgit` with `core.hooksPath=/dev/null` (code-review r5 advisory 5); the `rm -rf` at `:2485` is the producer of directory deletes, recorded as per-file deletes plus directory entries, removed deepest-first (code-review r5 advisory 6); `--tool-root` and `--source` are mutually exclusive in `install.sh` (both given is a usage error, exit 2), and the TD states it (code-review r5 advisory 9) |
| S2 | the journal schema and trailer encoding; the fsync call sites (REL-M3); backup fallback errnos (REL-S3); the rollback error map to exit 7 (REL-S4); compare-and-delete branch restore (SEC-M2); **(r3)** the AD-8 same-mount check: its call site in precheck-all before `hos-install-txn/` is created, the `/proc/self/fdinfo` `mnt_id` read, nearest-existing-ancestor resolution for created directories, fail-closed when `mnt_id` is unreadable, exit 1, and the AC-2a cross-mount test row (REL-R2-M1, CR-R2-S2); fsync `.git/` after creating `hos-install-txn/`, and fsync `hos-install-txn/` after creating `backup/` (REL-R2 note); fsync the data of copy-fallback backups (REL-R2 note); a read-only or unwritable `.git` (`EROFS`/`EACCES` on `mkdirat`) gives exit 1 before any target mutation (REL-R2 note); **(r5, superseding the r3 wording)** `hos-install-txn/` and `backup/` are euid-owned 0700 and `journal`/`journal.tmp` are euid-owned 0600, with anything else on load giving exit 7, which covers `core.sharedRepository`. Entries inside `backup/` are **not** mode- or owner-checked, because they are the original inodes; integrity comes from `pre.sha256` (SEC-R2-2, AD-8). The journal header binds the tree identity `(st_ino(root), st_ino(.git))`, not `st_dev`, a mismatch gives exit 7, and S3 enforces that on recovery (SEC-R2-3, AD-8); the `rmdir` op schema and its reverse-order `mkdirat` restore (AD-8); the `publish --prepare`/`--apply` split with the precheck-all re-run in `--apply` (AD-2); the copy-fallback backup carrying the access ACL (AD-1); journal path validation reuses S1a's SEC-R2-4 helper (r8: the helper moves to S1a, below); the backup hash is read through the AD-1 contained read (`S_ISREG`, `O_NONBLOCK`) (SEC-R2-5); **(r4)** the AC-2c test-change list as in S1a, exit 7 (pm C3); one ordering, consistent with S3 (CR note): `.git` in-target symlink test → read-only or unwritable `.git` probe → publish. A read-only `.git` gives exit 1 only on the publish path, when `hos-install-txn/` must be created, never earlier on a run that has nothing to publish; **(r8)** the `branch-created` and `applying` markers: write points, fsync, load checks (AD-8); `install_txn.py discard`, which refuses when either marker exists (AD-5); bash and `publish --prepare` refuse a pre-existing `refs/heads/<new>` before the journal, with the `--pr`-on exit 1 and auto-mode in-place paths (agy H184, reliability r5 note 1); an `--apply` precheck-all mismatch does branch handling and journal removal only, never file rollback (agy H97); the record directories are created `mkdirat(0700)`, ACL xattrs removed, `fchmod(0o700)` (clears inherited `S_ISGID`), read back, and the load check compares `st_mode & 0o7777` and requires no ACL xattrs on them (agy medium); the full `rmdir` `pre` record and the undo sequence with read-back, with a `--prune` test on a setgid directory carrying a default ACL (codex CWE-281, security r5 note 5, reliability r5 note 2); `pre.gid` in file entries and on copy-fallback backups; the `orig`-tip precondition and the `symbolic-ref HEAD` assertion after the restore checkout in the in-process abort (agy H285, security r5 note 3); **(r10, B2: agy F2)** in `abort`, any branch precondition failure, post-restore `symbolic-ref HEAD` mismatch or compare-and-delete mismatch is exit 7 with the journal kept (never S1b's warn-and-leave), with a test for each; one git runner inside `install_txn.py`, used by every git call it makes, that unsets `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_NAMESPACE`, `GIT_CONFIG_PARAMETERS` and `GIT_CONFIG_COUNT` (**(r10b, B2 review)** plus S1a's extended codex F6 list: every `GIT_CONFIG_KEY_<n>`/`GIT_CONFIG_VALUE_<n>`, `GIT_SSH_COMMAND`, `GIT_SSH`, `GIT_PROXY_COMMAND`, `GIT_EXEC_PATH` and `GIT_ASKPASS`), sets `GIT_TERMINAL_PROMPT=0`, passes `-c core.fsmonitor=false -c core.hooksPath=/dev/null`, and verifies `rev-parse --absolute-git-dir` and `--show-toplevel` as `_tgit` does (SEC-R2-1 extended, agy medium); the shared-`.git/` NOTICE at `prepare` (codex medium CWE-732, ESC-3(o)); `fstat` of the `.git` fd after the `O_DIRECTORY` open (`S_ISDIR`), and its `st_ino` used for the tree identity (code-review r5 advisory 7) |
| S3 | the torn-journal table as code paths; stale-S sweep matching; orphan-check granularity; doc text for exit 8 (retryable) and exit 7 (not) (REL-S8); the REL-S5 doc paragraph; **(r3)** the stale-S sweep removes fd-relative, with `O_NOFOLLOW`, and only entries owned by the euid (SEC-R2-6); recovery runs before the `:586` `.git` test, so a missing or non-directory `.git` means nothing to recover, never an error (REL-R2 note); the tree-identity header check (`st_ino` of the root and of `.git`, r5; SEC-R2-3); the AD-8 branch-state table as code (r5); **(r4)** the AC-2c test-change list as in S1a, exit 9 (pm C3); recovery sits after the `.git` in-target symlink test and before the `:586` `-d` test, and on a read-only `.git` with **no** `hos-install-txn/` it is a no-op. A read-only `.git` that **does** hold a journal gives exit 7, and the S2 exit-1 rule does not apply there. The S3 TD states the final AD-3 order and confirms that the S2 tests still pass unchanged (CR note); **(r8)** the AD-8 branch table with the `orig`-tip precondition and row 3's `branch-created` gate, with tests: `orig` moved after the kill gives exit 7 with the journal kept; a same-named branch made by someone else after a kill before `checkout -b` (no marker) is left with a warning; a kill between `prepare` and the first mutation runs no file rollback (agy H285, H184, H97); recovery's git calls use the S2 runner, which runs at AD-3 step 6 before any `_tgit` call, so an inherited `GIT_DIR` or `GIT_WORK_TREE` cannot redirect them (agy medium); the markers are removed with the rest of the directory under torn-journal row 2 |

---

## 9. Sequencing and startup-gap

- **#2542 S2b stays `blocked_by` #2635 until S1a, S1b, S2 and S3 have all merged.**
- Until then, no #2542 slice adds a bash target write, an rsync, or a subprocess writer. New ship-set entries are fine. After S1a, any new target path must be in the checked-set declaration, and the static test enforces it.
- **Startup-gap:** none. This is round 4 of a design that has not been built, so no prior sign-off is affected. Round 4 changes no mechanism. It names the S1a interim containment in ESC-2, names the `.git` exception, and adds TD obligations, so the round-3 code, security and reliability approvals stand.
- **Round 5 startup-gap and affected sign-offs.** Nothing has been built, so no code sign-off is orphaned. Round 5 does change mechanisms, so the round-4 **design** approvals are orphaned for the changed sections until they are re-checked:
  - **security-reviewer:** re-review AD-1 (ACL), AD-2 (the prepare/apply split, the `rmdir` apply order), AD-3 (hooks, `-I`), AD-4(b) (manifest path validation), AD-5 (argument forms), AD-6 (the source-side check walk), AD-7 (`--tool-root`/`--no-validate`) and AD-8 (ownership scope, tree identity).
  - **reliability-reviewer:** re-review AD-2 (S2 split, `rmdir` ordering), AD-5 and AD-8 (branch-state table, `rmdir` op, tree identity without `st_dev`).
  - **code-reviewer:** a delta pass over the same sections, including AD-2 (the prepare/apply split, the `rmdir` apply order) and AD-6 (the source-side check walk), and §8 (S1b is now 14 files).
  - **pm-agent:** ESC-3(m), (n) and the (h) addendum (Group II), and the re-opened Q-I.3.
  - **human:** Q-I.3 (A with access-ACL preservation) is resolved. It was decided A by the human-proxy on 2026-12-13 and not overruled, and the human accepts it by approving this design PR. The other Group I rulings (Q-I.1, Q-I.2, Q-I.4) are unaffected and stand.
  - Was this a startup gap? Partly. The ACL broadening and the `install.sh` validator widening should have been caught in the initial review. They are recorded as `startup-artifact-gap` for the worker to annotate on #2635.
- **Round 8 startup-gap and affected sign-offs (ruling A, 2026-12-14).** Nothing has been built, so no code sign-off is orphaned. Round 8 changes mechanisms in AD-1, AD-2, AD-3, AD-4(d2), AD-5, AD-7 and AD-8, so the round-5 **design** approvals of security, reliability and code-review are orphaned for those sections. Under ruling A they are re-checked in the one cap-lifted batched round, and then by the final full-range two-vendor review. pm-agent re-checks ESC-3(o) and the narrowed ESC-2 text (Group II, no Group I change). Group I rulings Q-I.1 to Q-I.4 (all A, with Q-I.3 as "keep the access ACL or fail") stand: round 8 corrects how the ACL is kept and adds narrowing refusals, and it does not change what Q-I.3 decided. Was this a startup gap? Partly. Ownership and group on replacement, and the consumer-pack read path, should have been in the initial review's AD-1 and AD-4. The worker annotates the existing `startup-artifact-gap` record on #2635.

---

## 10. Review round 2 dispositions

| ID | Resolution |
|---|---|
| CR-M1 | **Resolved.** AD-4 category 3 with the sites enumerated; the staging-path scan (AD-2); the content-embedding test with the target outside `$TMPDIR` (S1b) |
| CR-M2 | **Resolved.** AD-8: temps named in the journal, rollback unlinks them, atomic `journal.tmp` rename, torn table |
| CR-M3 | **Resolved.** N9 traced the write set (`:66-109` is `--source`-only and never reached); AD-4(e); AD-5 order: tools, then the `--pr` commit |
| CR-S1 | **Resolved.** AD-5 gives one owner per slice |
| CR-S2 | **Resolved.** Precheck-all (AD-2), AD-11, no S1 rollback claim |
| CR-S3 | **Resolved.** AD-12 point ownership and the AC-2b mapping; S persistence (ESC-3j) and the sweep |
| CR-S4 | **Resolved.** AD-9: exit 3 for post-commit failures; exit 7 split into 7 and 9 |
| CR-S5 | **Resolved.** Assignment resolution in the static test, plus the differential test (AD-4) |
| CR-S6 | **Partly rejected.** `:879` and `:1433` act on `$TMPDIR` (N8); `:1211` added to REQ §2 |
| CR-S7 | **Resolved.** Fixed fd 9 (AD-3) |
| CR-S8 | **Resolved.** AD-3 normative ordering, the whole prerequisite block moved, `TARGET_ROOT` above the repoint |
| CR NITs | **Resolved.** `:2579`; Linux only (AD-1); not shipped plus the completeness test; no in-place chmod; S1 split into S1a and S1b |
| SEC-M1 | **Resolved.** The record moves to `.git/` (it cannot be committed); path validation and backup hash checks; the tracked check is moot |
| SEC-M2 | **Resolved.** AD-5 branch validation and compare-and-delete |
| SEC-S1 | **Resolved.** AD-1 contained read with `O_NONBLOCK`, hashing the bytes read |
| SEC-S2 | **Resolved**, except staging owner-rw (rejected: it would change in-S behaviour, and S is 0700 anyway) |
| SEC-S3 | **Resolved.** S verification, probe-only `.ai-local`, the sweep, ESC-3(j) |
| SEC-S4 | **Resolved.** `9<&-` for git, gh and the tools; `core.fsmonitor=false`; the orphan-parent check (S3); residual stated |
| SEC-S5 | **Resolved.** The torn-journal table |
| SEC-S6 | **Resolved.** AD-4(d) includes `.claude/agents/`; the static enumeration rule |
| SEC-S7 | **Resolved by ESC.** Explicit ESC-1(ii) with option C; `.claudetmp` only under `--brownfield` |
| SEC-S8 | **Resolved.** AD-12 |
| SEC-S9 | **Resolved.** Threat-model condition and NOTICE (ESC-3i) |
| SEC N1-N5 | **Resolved.** Fallback on any link errno; the hard-link scope is precise (§2); the record is no longer in-tree data; `O_RDONLY` `flock` stated, NFS/FUSE unsupported, bind mounts fine; zero-backup no-op |
| REL-M1 | **Resolved.** Atomic rename, trailer, torn table |
| REL-M2 | **Resolved.** Recorded temps, post-recovery assertion |
| REL-M3 | **Resolved.** fsync barrier (AD-8); the claim is scoped to filesystems that honour `fsync` |
| REL-M4 | **Resolved.** Delete list, ship-set byte verification, `enospc@build` |
| REL-S1 | **Resolved.** Fetch before the lock; `_tgit`/`_tgh` timeouts, `GIT_TERMINAL_PROMPT=0`, `9<&-`; values set in the S1a TD |
| REL-S2 | **Resolved.** Non-`EWOULDBLOCK` errors fail closed; FUSE stated; `mkdirat` `EEXIST`; PID check rejected (#1616) |
| REL-S3 | **Resolved.** AD-8 backups |
| REL-S4 | **Resolved.** AD-8 rollback errors, signal masking |
| REL-S5 | **Resolved.** AD-5 residual; branch-switch gives exit 7 |
| REL-S6 | **Resolved.** AD-11 |
| REL-S7 | **Resolved.** Always a copy; rollback by rename needs no space |
| REL-S8 | **Resolved.** AD-9 retry column |
| REL NITs | **Resolved.** The dry run releases the lock; backup names unique by index; the hook gate; NOTICE as the only signal; a post-checkout hook is caught by precheck-all (AD-5) |

### Review round 3 dispositions (round-2 findings)

| ID | Resolution |
|---|---|
| REL-R2-M1 | **Resolved, option (a).** AD-8 same-mount check (`st_dev` + `mnt_id`, which also catches same-filesystem bind mounts) before `hos-install-txn/` exists; exit 1, nothing written; ESC-3(l); the "no free space" claim now rests on the check; a residual `EXDEV` gives exit 7. S2 obligation and AC-2a cross-mount row. Option (b) was rejected because it adds a copy path to rollback, which brings back the free-space dependency REL-S7 removed |
| CR-R2-S2 (SHOULD_FIX) | **Resolved.** Same as REL-R2-M1; the "always renameat" claim is qualified |
| SEC-R2-1 | **Bound to S1a.** `_tgit` `GIT_*` scrub and `rev-parse` verification |
| SEC-R2-2 | **Bound to S2.** Owned by the euid, no group or other write, exit 7 on load (r5: scoped to the directories and the journal; backup entries are verified by hash) |
| SEC-R2-3 | **Bound to S2 (schema) and S3 (check).** Root `st_dev`/`st_ino` in the header (r5: replaced by `(st_ino root, st_ino .git)`; `st_dev` is not reboot-stable) |
| SEC-R2-4 | **Bound to S2.** Case-insensitive `.git` component rejection, including trailing dot and space |
| SEC-R2-5 | **Bound to S2.** The backup hash is read through the contained read |
| SEC-R2-6 | **Bound to S3.** The stale-S sweep is fd-relative, `O_NOFOLLOW`, euid-owned only |
| SEC-R2-7 | **Decided, bound to S1a.** A `.git` symlink that resolves inside the target is refused (ESC-3(l)); the premise is restated in AD-8 |
| REL-R2 notes | **Bound.** fsync `.git/` and `hos-install-txn/` after `mkdirat`, fsync copy-fallback data, read-only `.git` gives exit 1 (S2); a missing `.git` means nothing to recover (S3); S1b `.hos-txn-*` temps against `--pr` (S1b); gitfile worktrees are already refused at `:586` (AD-8) |

### Review round 4 dispositions (pm-agent CONDITIONAL, r3; reviewer notes)

| ID | Resolution |
|---|---|
| pm C1 | **Resolved.** The S1a interim check-time containment is ESC-2(2a), with human acceptance required by REQ-1.3 and cleared before the S1a code PR merges (§5 Group II). AD-11 and §2 reference it |
| pm C2 | **Resolved.** AD-8 names following an operator-made `.git` symlink that resolves outside the target as an explicit exception to REQ-1.2 and REQ-2.6. The human answers it as ESC-3(l3) in Group I, with option B (refuse every `.git` symlink) as the alternative that needs no exception |
| pm C3 | **Resolved.** ESC-3(a) now includes the AC-2c test-change list. Each slice TD lists every edited existing test with its old and new assertion, limited to output ordering or an ESC-3(a) exit code, for human acceptance (§8 obligations for S1a to S3) |
| pm C4 | **Resolved.** ESC-3(c) gives the concrete consumer-visible behaviour, traced at `1aa4e0402`: which prompts appear, when, and the interactive versus non-interactive, `HOS_NO_CONFIG` and dry-run behaviour. The S1b TD confirms it against the built code and fixes the "run later" hint, which must not name a fetched temp `HOS_SOURCE` |
| pm timing | **Adopted.** §5 is split into Group I (before the design PR merges: ESC-1, ESC-3(d), (e), (l)) and Group II (before the delivering slice's code PR merges) |
| SEC note (r3) | **Bound to S1a.** The in-target `.git` test uses path-component containment, never a string prefix, and runs before anything under `.git/` is opened (AD-8; AD-3 step 6) |
| CR note (r3) | **Bound to S2 and S3.** A single ordering: in-target symlink test, then recovery (a no-op with no journal), then the `:586` test, then a read-only `.git` giving exit 1 only on the publish path. A read-only `.git` holding a journal gives exit 7 |

### Round 5 (second review 20261213T085504)

| Finding | Disposition | Where |
|---|---|---|
| agy H1 (`HEAD != new` → exit 7 vs kill before `checkout -b` or mid-rollback) | **Fixed.** A branch-state table replaces the single rule. HEAD=`orig` with `new` absent, or with `new` at `orig_sha`, rolls back normally | AD-8 Recovery, AD-5, S3 tests |
| agy H2 (SEC-R2-2 vs `linkat`/rename backups keeping the inode mode) | **Fixed.** The ownership/mode rule covers the directories and the journal only. Backup entries are verified by `pre.sha256` | AD-8 Ownership, S2 obligation |
| agy H3 (directory delete: `rmdir` vs backup rename vs `S_ISREG`) | **Fixed.** A journaled `rmdir` op with `pre.mode`, no backup, undone first by `mkdirat` + `fchmod`; never a recursive delete | AD-1, AD-2 apply order, AD-8 |
| agy M184 (`--` and fully qualified refs break the restore; `orig` regex) | **Fixed.** `checkout <orig> --` for the restore; fully qualified refs only for `update-ref`; `orig` not held to `hos-upgrade/` | AD-5 |
| agy M179 (hook after precheck-all in S2) | **Fixed.** Hooks disabled; `publish --prepare` → `checkout -b` → `publish --apply`, which re-runs the precheck-all | AD-2, AD-3, AD-5 |
| agy M446 (REQ-1.9 assigned to S1a but checked only in S1b) | **Fixed.** S1a `check` walks the source-side ship set | AD-6, §8 S1a |
| agy M502 (`st_dev` unstable across reboot) | **Fixed.** Tree identity is `(st_ino root, st_ino .git)`; the residual is stated | AD-8, S2/S3 obligations, §7 |
| agy L151 (brownfield `<ts>` not computable) | **Fixed.** `<ts>` computed before stage-in; `.hos-brownfield/` and `packs/<slug>/` moved to (d) | AD-4 (c), (d) |
| codex CWE-829 (`install.sh` runs the checkout's `check_agents_static.sh`) | **Fixed.** `--tool-root` and `--no-validate`; the design no longer widens this exposure | AD-7, ESC-3(h), §8 S1b |
| codex CWE-94 (`config.sh` values into a sourced file) | **Pre-existing, out of scope. Tracked by #2059.** Not a containment defect and not widened by #2635; the installer no longer sources `config.sh` (`--no-validate`) | AD-7 residual, §7 |
| codex CWE-427 (inline Python imports from the launch dir) | **Fixed** (pre-existing, but inside A1 and a one-line rule). `python3 -I` on every `-c`/stdin call, with a static test | AD-3, §8 S1a |
| codex CWE-862 (checkout `.hos-manifest` authorizes the stale archive and prune) | **Split.** Containment part **fixed**: manifest paths are validated as normalized relative paths (exit 1). Authorization part **pre-existing, out of scope** (REQ §6 non-goal: `--prune` and stale-archive semantics unchanged). Tracked by #2655 | AD-4(b), ESC-3(n), §7 |
| codex CWE-114 (checkout-controlled hooks on installer git calls) | **Fixed** for every installer-internal call (`core.hooksPath=/dev/null`). The `--pr` commit and push keep hooks, as today (residual) | AD-3, ESC-3(m), §7 |
| codex CWE-732 (dropping ACLs broadens access) | **Fixed.** The access ACL is preserved fail-closed. **Q-I.3 re-opened** for human re-confirmation | AD-1, AD-8, §5 Q-I.3 |

### Round 6 (code-review r5 delta)

| Finding | Disposition | Where |
|---|---|---|
| code-review r5 delta (1 MUST_FIX, 3 SHOULD_FIX) and #2655 filed | **Fixed.** Removed the stale "`install.sh` tool-root follow-up" from the S1b obligations, since S1b delivers it (AD-7, ESC-2). Named the S1a host test files for the r5 assertions, keeping S1a at 10 files. Added AD-2 and AD-6 to the round-5 paragraph and to the security and code-review re-review bullets in §9. Restated the AD-3 `-I` rule as covering `-c`/stdin calls only. Replaced the CWE-862 "new issue" wording with #2655. No mechanism change | §0, AD-3, AD-4(b), §7, §8 S1a and S1b, §9, §10 |

### Round 7 (code-review r6, mechanical, ruling Q-M A)

| Finding | Disposition | Where |
|---|---|---|
| Round 6 table inserted inside the Round 5 table | **Fixed.** The Round 5 codex CWE-114 and CWE-732 rows moved back under Round 5, byte-identical. No design text changed | §10 |

### Round 8 (second review 20261214T062527, ruling A)

| Finding | Disposition | Where |
|---|---|---|
| 1. agy H66: `fchmod` then `fsetxattr` reverts the build's mode | **Fixed.** ACL first, mode second; read back the mode and the composed ACL (`ACL_USER_OBJ`, `ACL_MASK`, `ACL_OTHER` from the mode; named entries and `ACL_GROUP_OBJ` unchanged); a minimal ACL is treated as none | AD-1, AD-8 backups, §8 S1b |
| 2. agy H285: branch table never checks `refs/heads/<orig>` | **Fixed.** Rows 1 to 3 require `orig` to exist at `orig_sha`; otherwise row 4, exit 7. `symbolic-ref` asserted after the restore | AD-8 table, AD-5, §8 S2 and S3 |
| 3. agy H184: a failed `checkout -b` can delete a branch the installer did not create | **Fixed.** A pre-existing `<new>` is refused before the journal (today's branch-creation failure, `--pr` exit 1 or auto in place); a failed `checkout -b` calls `discard` (no rollback); row 3 deletes only with the `branch-created` marker | AD-5, AD-8 markers and table, §8 S2 and S3 |
| 4. agy H97: `--apply` precheck mismatch runs file rollback after zero mutations | **Fixed.** The `applying` marker gates all file rollback; a precheck mismatch does branch handling and journal removal only | AD-2 S2 split, AD-8 rollback and markers, §8 S2 |
| 5. codex CWE-94: `:976-977` interpolate `$_json_out` into `python3 -c` | **Fixed in S1a** (not deferred). Fixed program text reading `sys.argv`; static rule against shell expansion in `-c` text and unquoted heredoc delimiters; regression test. No follow-up issue | AD-3, §8 S1a files and obligations |
| 6. codex CWE-61: active consumer packs are read outside the checked set | **Fixed.** AD-4(d2): pack names validated before any lookup; the active closure computed by contained reads; each consumer `packs/<p>/` enumerated (exit 6 on a link); bash/Python closure equality asserted; staged from S1b | AD-4(d2), ESC-3(o), §8 S1a |
| 7. codex CWE-281: owner, group, inherited ACL, directory rollback | **Fixed.** Replace/delete of another user's path refused (exit 1); `fchown(-1, pre.gid)` with an up-front feasibility check; inherited access ACL removed when the original had none; `rmdir` records and restores gid, full mode, access and default ACL, with read-back | AD-1, AD-2, AD-8 `rmdir`, ESC-3(o), §8 S1b and S2 |
| 8. codex CWE-367: post-commit tools and the same-UID residual | **Narrowed and restated.** The pre-invocation re-check skips a tool (exit 3) when any directory on its write set is writable by another principal, so the remaining race needs the operator's euid or root. §2, ESC-2(2a) and (2b) and §7 now name the different-UID shared-checkout case. Full closure stays the ESC-2(2b) fd-relative-writer follow-up | §2, AD-7, ESC-2, §7, §8 S1b |
| agy medium: setgid `.git/` makes the record directories 02700 | **Bound.** `mkdirat(0700)`, ACL xattrs removed, `fchmod(0o700)`, read back; load check on `st_mode & 0o7777`; staging S gets `fchmod(0o700)`; target directories keep kernel-inherited `S_ISGID` (parity) | AD-1, AD-8, §8 S1b and S2 |
| agy medium: `<ts>` and SEC-R2-4 bound to the wrong slice | **Bound to S1a.** S1b passes `<ts>` into the build; S2 reuses the S1a path helper. The round-3 "SEC-R2-4: S2" row above is superseded | §8 S1a, S1b, S2 |
| agy medium: `GIT_*` scrub missing from `install_txn.py`'s own git calls | **Bound to S2 and S3.** One runner in `install_txn.py` with the `_tgit` scrub (plus `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`), the `-c` set and the `rev-parse` verification | §8 S2 and S3 |
| codex medium CWE-732: renaming `hos-install-txn/` hides recovery | **Bound to S2 as detection, not refusal.** A writer of `.git/` already controls `.git/hooks`, so it is outside the model (§2); `prepare` prints a NOTICE for a `.git/` writable by another principal | §2, AD-8, ESC-3(o), §7, §8 S2 |
| agy low: probe-only comparison and fresh-install salt | **Fixed and bound.** No hash for probe-only paths; compared with empty bytes; flag only for entries present at stage-in. S1b decides where the salt is generated so ESC-3(j) stays true | AD-2, §8 S1b |
| agy low: bare `python3 <<` heredocs escape the `-I` test | **Fixed.** The rule covers every non-script-path program | AD-3, §8 S1a |
| agy low: prompt artifact lacks rounds 5 and 6 | **Worker action, outside the ADR.** The worker appends rounds 5 to 8 to the prompt artifact before the final review | n/a |
| Prior TD notes (register round 5) | **Checked and bound.** Security 1 (inherited ACL) AD-1/S1b; 2 done (#2655); 3 (`symbolic-ref` after restore) AD-5/S2/S3; 4 done (r6); 5 (`rmdir` full mode and ACL) AD-8/S2, restoring and verifying the ACL rather than refusing. Reliability 1 (pre-existing `<new>`) AD-5/S2; 2 (`mkdirat` restrictive first) AD-8/S2. Code-review advisories 5 to 7 and 9 bound to S1b/S2; 8 bound to S1a as a cross-reference re-check | AD-1, AD-5, AD-8, §8 |

### Round 10 (B2 ruling, 2026-12-14)

| Finding | Disposition | Where |
|---|---|---|
| agy F1 (HIGH): the AD-7 `g+w` test skips both tools under umask 0002 with user private groups; the ACL clause is unreachable because the mode's group bits are the mask | **Resolved.** Split predicate: no ACL, `g+w` allowed only for a verified single-user private group (fail closed on any lookup failure); ACL, entries evaluated against the mask, only the owning-group entry of a verified SUPG exempt. The AD-8 shared-`.git/` NOTICE reuses it | AD-7, AD-8 shared `.git/`, §8 S1b |
| agy F2 (HIGH): AD-5 "warn and leave the branch" contradicts AD-8's exit-7 `abort` | **Resolved.** Warn-and-leave is scoped to S1b's journal-less EXIT trap; from S2 on, `abort` and recovery exit 7, journal kept, on any branch precondition, restore or compare-and-delete mismatch | AD-5 branch validation, AD-8 in-process abort, §8 S2 |
| codex F4 (CWE-367): the AD-2 snapshot omits `st_dev`/`st_ino`, so a substituted real directory passes `O_NOFOLLOW` | **Bound to S1b.** Same pinned destination-directory fds for validation and mutation; recorded `(st_dev, st_ino)` verified on any reopen, fail closed | §8 S1b |
| codex F6 (CWE-15): `_tgit` leaves `GIT_CONFIG_*` and transport overrides set | **Bound to S1a.** Extended unset list for `_tgit` and the pre-lock source fetch | §8 S1a |
| codex F3 | **Duplicate** of second-review ledger items 2 and 5, already bound to S1a | n/a |
| codex F5 | **Pre-existing residual, owned by #2059** | AD-7 residual, §7 |
| r10b: delta-review SHOULD_FIX (security/reliability/code-review) | **Folded in: items 1-5** (`ENOTSUP` as no ACL; ACL parse, SUPG cache, enumeration bound and skip message; row-3 and worktree scoping; S2 runner unset list; consumer-visible env unset documented) | AD-7, AD-5, §8 S1a, S1b, S2 |

---

```
RISK: HIGH
CONFIDENCE: HIGH on the mechanism (staging + contained publish, .git/-anchored journal,
  fsync barrier, flock on the pinned root fd); MEDIUM on AD-4 completeness (three
  mechanical checks guard it) and on the exact category-3 site list (TD re-anchors)
CHANGE CLASSIFICATION: additive/narrowing; ESC-3 lists the user-visible changes
BLAST RADIUS: every consumer install and upgrade (bootstrap/hos_install.sh, new
  bootstrap/lib/install_txn.py, protected surface); gates #2542 S2b
```

## Human Review Required

**Before this design PR merges (§5 Group I):**
- **Q-I.1 (ESC-1):** refusal scope (i), (ii) and (iii). Default A for each.
- **Q-I.2 (ESC-3(d)):** backups retained in `.git/hos-install-txn/`. Default A.
- **Q-I.3 (ESC-3(e)):** inode replacement. **Re-opened in round 5:** default A now preserves the POSIX access ACL, fail-closed. The human ruling of 2026-12-12 covered the round-4 text. Resolved: decided A by the human-proxy on 2026-12-13, not overruled, and accepted by the human's approval of this design PR.
- **Q-I.4 (ESC-3(l)):** (l1) cross-mount refusal, (l2) in-target `.git` symlink refusal, (l3) the named REQ-1.2/REQ-2.6 exception for an out-of-target `.git` symlink. Default A for each.

**Before the delivering slice's code PR merges (§5 Group II):**
- **ESC-2:** accept (2a) S1a's interim check-time containment (before S1a) and (2b) the post-commit check-then-invoke residual (before S1b), with the follow-ups filed.
- **ESC-3:** clear (a), including that slice's AC-2c test-change list, (b), (c), (f), (g), (h) with its r5 addendum, (i), (j), (k), (m), (n) and (o) (r8), each before its delivering slice's code PR merges.
