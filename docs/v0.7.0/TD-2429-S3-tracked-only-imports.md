# TD-2429-S3: the privileged runner resolves imports only from tracked files

**Status:** DRAFT, design-loop iteration 2 of 5. Revised for architect MF-1 to MF-6 (iteration 1 ruling at the end of this file). Needs architect review before `coder` starts.
**Iteration 2 changes:**
- MF-1: the hook ignores the open mode.
- MF-2: the hook also acts on `import` events.
- MF-3: the hook is total and fails closed.
- MF-4: the anchor is the `origin/main` SHA held by hos-cron.
- MF-5: `PYTHONPYCACHEPREFIX` is set for the OSR tree, plus test T-5.
- MF-6: the runner refuses an interpreter inside the clone.
- The new `ls-files` call uses `-c core.fsmonitor=false`.
- Q-1 is removed. The coordinator is filing it as a follow-up.
**Issue:** #2429 item 2 (CWE-427). S1 (`cf5ec4d19`) and S2 (PR #2566) are merged. S3 is item 2 only.
**Risk tier (expected): HIGH.** This changes the import-trust control for every unsandboxed Python run that `bin/hos-cron` makes while holding an App token, and it touches `bin/` (a protected surface). Change class: **additive**. It narrows what can resolve and adds no new authority.
**Line numbers** are against branch head `bd78f20dd`.

## 0. Requirement (human ruling, 2026-12-06, binding)

> A privileged hos-cron Python process never resolves an import from an untrusted or untracked location. It resolves only from the stdlib, site-packages, or files tracked at the verified commit.

Verification must not rely on module-name lists. It needs a static check and a dynamic check (§5). Origin-of-loaded-modules alone is not enough. Absent modules fall through to any search location, as the msvcrt case showed.

## 1. Scope

**In scope**
- Every `_HOS_PYMOD` / `_HOS_PYMOD_U` run. The call sites today are `bin/hos-cron` lines 429, 473, 1551, 1852, 2006, 2068, 2604 and 2699. These runs happen in worker cycles and overseer cycles, not only in the OSR phase.
- Resolution through the import system (`import`, `importlib.import_module`, `find_spec`, runpy).
- By-path loads made inside the run (`spec_from_file_location` in cycle_log, merge_config, merge_authority, pr_readiness and second_review_logic).
- Bytecode caches.
- The two #2357 trusted-checkout checks, as defence in depth for the OSR subprocess tree.

**Out of scope, with reasons**
- **Modified tracked files.** The worker legitimately runs cycles with uncommitted edits to `scripts/**` while it is building. Refusing them would degrade every worker cycle. In the OSR phase, the trusted-checkout check already refuses them (`status --porcelain --untracked-files=no` must be empty).
- **What a writable `.git/` still allows.** `contract/sandbox-policy.template.json:183` denies writes only to `bin/` and the values sidecar. Committing a plant on the session's own branch no longer helps it, because the anchor is `origin/main` (D2). Three gaps remain:
  - the pre-fetch window, where the local `origin/main` ref could have been moved;
  - tampering with the fetch refspec or config;
  - `core.fsmonitor` on git calls that read the index.

  These are follow-up **#2570** (v0.7.4), which also covers the in-clone `scripts/oversight/.venv`. The cross-clone write gap is **#2538**.
- **`python3 -I <file>.py` script runs** (`bootstrap/lib/*.py`, `bootstrap/tmp_reaper.py`, `bin/lib/*.py`). Under `-I`, no repo directory is on `sys.path`, so these runs cannot reach an untracked file by import. The S1 static guard already covers them.
- **Subprocesses launched by a run module.** They are separate interpreters. The OSR tree is covered by §4. Other trees are not covered here.

## 2. Decisions

**D1. Move the runner program to a tracked file: `bin/lib/pymod_runner.py`.**
The inline one-liner cannot hold a tracked-set loader, an audit hook and a source-only loader legibly. The file is safe to load for three reasons:
- **`bin/` is `denyWrite` for the session's own clone.** `contract/sandbox-policy.template.json:183-186` denies writes to `__PROJECT_ROOT__/bin` only, while `allowWrite` (lines 172-182) covers all three clones. So a session in one clone can still write a *sibling* clone's `bin/`. The runner therefore has exactly the protection `bin/hos-cron` has: anyone who can write the runner can already write the launcher. That is the right bar, and it is stronger than `scripts/` has. The cross-clone `bin/` gap is pre-existing and is a follow-up, not S3 scope. (The rendered `.claude/settings.local.json` could not be read from the architect's session; it is either absent or masked. The claim is checked against the template.)
- **`-I` keeps the script's directory off `sys.path` on every supported version.** This holds on 3.4 and later; on 3.11 and later `-I` also implies `-P`. Nothing next to the runner is importable, so the runner must be one file that uses only the stdlib.
- **A script run as `__main__` is never loaded from bytecode cache.**

Minimum Python is 3.10 (the repo floor). This host runs 3.14.4. The runner uses only APIs present in 3.10: `sys.addaudithook`, `importlib.machinery.SourceFileLoader`, `ModuleSpec` and `runpy`. bin/hos-cron must compute an absolute path once: `_HOS_PYMOD_RUNNER="$(cd "$_HOS_CRON_DIR" && pwd -P)/lib/pymod_runner.py"`. `_HOS_CRON_DIR` (line 152) may be relative, and the call sites `cd "$REPO_ROOT"` first. The arrays become `_HOS_PYMOD=(python3 -I "$_HOS_PYMOD_RUNNER" "$REPO_ROOT" "$_HOS_PYMOD_ANCHOR")`, and `_HOS_PYMOD_U` is the same with `-u` (D2 explains the anchor). The call-site usage does not change. `_HOS_PYMOD_PROG` is deleted. The S1 comment block at 392-409 is rewritten to describe S3. No PYTHONPATH, no `-P`.

**D2. "Tracked at the verified commit" means: a regular blob in the tree of the anchor commit A. A is the `origin/main` SHA that `bin/hos-cron` resolves and holds in its own memory (MF-4).**

**bin/hos-cron side.**
- A function `_hos_pymod_set_anchor` sets `_HOS_PYMOD_ANCHOR` from a subshell that first unsets every `GIT_*` variable (for example by iterating `compgen -e`; this is inside bin/hos-cron, so allowlisting is not a concern), then runs `git -C "$REPO_ROOT" --no-replace-objects rev-parse --verify --quiet 'refs/remotes/origin/main^{commit}'` (empty on failure). It then redefines both arrays. **`set -e` safety:** hos-cron runs under `set -e`, and a failing command substitution in a plain assignment aborts the launcher (see the comment at 1545-1550). Write it as `_HOS_PYMOD_ANCHOR="$( … )" || _HOS_PYMOD_ANCHOR=""`. The self-check must be guarded the same way, as `"${_HOS_PYMOD[@]}" --self-check && _sc=0 || _sc=$?`. Neither may ever end the cycle; a repository with no `origin/main` gets the WARN, not an abort.
- It is called twice:
  - where the arrays are defined today (line ~410);
  - immediately after the unsandboxed `git fetch origin --prune` at line 1667, before any session launch. The forced default refspec resets a locally moved `origin/main` there.
- Each call is followed by the D3 self-check.
- Pre-fetch runs (early `_audit`s, the selector at 1551) use the pre-fetch local ref. That is the residual named in §1.

**Runner side.**
- argv is `<repo_root> <anchor> <module> [args...]`.
- The anchor must match `^([0-9a-f]{40}|[0-9a-f]{64})$`, or the runner exits 78.
- T is the set of entries from `git --no-replace-objects ls-tree -r -z --full-tree <anchor>` whose mode is `100644` or `100755`. Symlinks (`120000`) and gitlinks (`160000`) are excluded.
- The command runs from `REPO_ROOT` with every `GIT_*` variable removed and stdin set to `/dev/null`. `--no-replace-objects` stops `refs/replace` from substituting the tree.
- If the object is missing, `ls-tree` fails, and that is also a refusal.
- Measured cost: about 4 ms.

**Why not `HEAD` or the index.** In a worker cycle, `HEAD` is the session's own branch, so `git add && git commit` would make a plant "tracked" within the same cycle. The index is weaker still. In the OSR phase the trusted-checkout check pins `HEAD == origin/main`, so the anchor is the same commit there.

**Consequences, stated.**
- A module that exists only on a feature branch, or is staged but not committed, cannot be imported by a privileged run. If a branch changes a runner entry point to import a new module, that phase fails, and audit events are lost on that branch until it merges. This is intended: such code has not reached the verified commit.
- A tracked file that is **modified** in the working tree still loads from disk. That remains out of scope (§1).

**D3. Fail closed, and never wedge the cycle.** The runner refuses in four cases:
- the anchor is missing or malformed;
- the tracked set cannot be computed (no git, not a repository, unknown object, non-zero exit);
- the interpreter is rooted inside the clone (§3 step 1);
- the audit hook cannot be installed.

In each case it writes `hos-pymod: REFUSED: <reason>` to stderr, exits **78**, and does not import the module. It never falls back to untracked resolution. Callers already treat any non-zero exit as a failure or degraded state:
- `_audit` (473) and the in-progress clear (429) swallow it.
- The selector `case` (1554-1557) maps an unexpected code to "candidates unknown".
- readopt and OSR record the rc (1852, 2699 → `_osr_py ingest`).

To make sure a refusal is not silent, `bin/hos-cron` runs `"${_HOS_PYMOD[@]}" --self-check` after each `_hos_pymod_set_anchor` call. That call runs §3 steps 1 and 2 and exits 0 or 78. On **any** non-zero rc it logs `WARN: isolated runner refused (rc=<rc>) — audit events and module phases will fail this cycle`. If `$_HOS_PYMOD_RUNNER` is not a regular file, it logs a distinct `WARN: isolated runner missing at <path> (incomplete install?)` instead. That case covers a stale or partial consumer install, where python exits 2 rather than 78. A module name cannot start with `-`, so `--self-check` cannot collide with one.

## 3. Runner behaviour (`bin/lib/pymod_runner.py`)

`main(argv)` takes `<repo_root> <anchor> <module> [args...]`. The test harness calls `main` directly (§5). The runner proceeds in this order:

1. **Prepare.**
   - Set `root = os.path.realpath(repo_root)` and `rootp = root + "/"`.
   - **Interpreter check (MF-6).** If the realpath of `sys.prefix`, of `sys.base_prefix`, or of any `sys.path` entry equals `root` or starts with `rootp`, exit 78 with `REFUSED: interpreter under repo root`. Today `PATH` is pinned (hos-cron:137) and holds no clone directory, so this is a guard, not a fix.
   - Validate the anchor (D2).
   - Build the tracked set T. It holds POSIX relative paths and is compared case-exactly. Derive `T_dirs`, the set of every proper parent directory of a `.py` entry in T.
   - Set `top = module.partition(".")[0]`.
   - Set `sys.dont_write_bytecode = True`.
2. **Install the audit hook before any repo import (MF-1 to MF-3).**
   - **Bound at install time:** `os.fspath`, `os.path.realpath`, `os.path.normpath`, `os.getcwd`, `rootp`, a frozenset of T's `.py` entries, and the code-suffix tuple: `importlib.machinery.all_suffixes()` plus `.pyc` and `.pyo`. The hook itself does no imports and no `open`.
   - **Totality:** the first statement returns unless the event is exactly `"open"`, `"import"` or `"ctypes.dlopen"`. For those events, the whole evaluation is wrapped so that any internal exception becomes the refusal (fail closed). For every other event the hook never raises.
   - **`open` events, any mode.** The mode is ignored entirely: `io.open_code` reports `'r'` and `os.open` reports `None` (checked on 3.14 for this TD). Take `args[0]`. If it is an `int`, ignore the event. Otherwise apply `fspath` and decode bytes with `os.fsdecode` (both bound at install).
   - **`import` events.** Take `args[1]`, the filename, which is `None` for an ordinary finder-driven import; `None` is ignored. A `str`, `bytes` or PathLike filename is normalized with `fspath` and `fsdecode` and judged as below. Any other type is refused (`ImportError`, fail closed). This catches extension modules: a `dlopen` raises no `open` event (MF-2).
   - **`ctypes.dlopen` events (round 2, security SF-4).** Take `args[0]`. `None` (the main program) and a bare soname with no `/` (searched by the dynamic loader, never the cwd) are ignored. Any other name is judged as below, and a path under the root is refused outright: no file under the root is ever loadable as a shared object.
   - **Two views of every path (round 2, security MF-1).** Join a relative path to the cwd, then compute the **lexical** path (`normpath`) and the **real** path (`realpath`). A symlink under the root that points outside it has a real path outside the root but is still the name python opens, so a real-path-only test is bypassed (`root/csv -> /outside/csv/`, `root/msvcrt.py -> /outside/x.py`: both ran). If either view starts with `rootp`, the event is judged: for `open` if **either** view (not only the view under root) ends with a code suffix (an `endswith` test, not `splitext`), for `import` always. This covers `root/x.txt -> /outside/evil.py` and `/outside/a.py -> root/data.txt`, where the suffix is on the view outside the root. It is **refused (`PermissionError` for `open`/`dlopen`, `ImportError` for `import`) unless the lexical and the real path are equal and the file is a tracked `.py`**. A symlink that points into the root from outside is therefore refused too, even when its target is tracked.
   - **Effects:**
     - **No `.pyc` under the clone can be read.** That includes a stale cache or a planted `__pycache__/x.cpython-3XX.pyc` next to a tracked source. `SourceLoader.get_code` catches `OSError` on the bytecode read and compiles the source. This also covers `spec_from_file_location` loads. Compiling the OSR closure from source costs about 42 ms for 9.2k lines.
     - **No untracked `.py` or extension file under the clone can be loaded as code by any path.**
     - **Writes to code files under root are also refused.** None is legitimate, because `dont_write_bytecode` is set.
     - **Stdlib and site-packages are untouched.** They sit outside `root` by the step 1 check.
     - The hook cannot be removed after it is installed.
   - **Residuals and side effects, stated:**
     - `os.open(name, dir_fd=fd)` is resolved against the cwd, not against `dir_fd`. The import system never uses `dir_fd`.
     - An in-process *data* read of an untracked code-suffix file under root is also refused. No closure path does such a read today: the OSR review worktree is under `$TMPDIR` (`bootstrap/review_worktree.sh:120-122`), and the closure's binary reads are findings JSON and reports. The coder must re-grep the closure for `open(`, `read_bytes` and `read_text` on `.py` paths, and record the result in the PR.
3. **Install `TrackedRootFinder`, appended at the END of `sys.meta_path` (as in S1).** The builtin, frozen and stdlib/site `PathFinder` keep precedence for top-level names. The S1 test `test_finder_is_consulted_after_stdlib...` still holds.
   - **Names claimed:** `top`, plus any name that starts with `top + "."` and arrives with `path` equal to the `__path__` of a package this finder created. Every other name gets `None`.
   - **Resolution:** let `P = name.replace(".", "/")`. Check these in order, and use the first one that is tracked and exists on disk:
     1. `P/__init__.py` in T gives a regular package.
     2. `P.py` in T gives a module. This is never allowed for `top`, which must be a package (the S1 rule).
     3. `P` in `T_dirs` gives a namespace package.

     Untracked files are never looked at. A tracked `P.py` wins over an untracked `P/__init__.py`. An untracked directory with no tracked `.py` beneath it does not exist as far as the finder is concerned.
   - **Disk checks:** `os.path.realpath(root/P...)` must equal `root + "/" + P...` exactly. This refuses a symlinked file or a symlinked parent directory. Paths are joined component by component from the name, never globbed. On a case-insensitive filesystem an exact-case T entry cannot coexist with a case variant, so the exact-string comparison is sufficient.
   - **Specs:**
     - Modules and regular packages use `TrackedSourceLoader(name, abs_path)`. This is a `SourceFileLoader` subclass whose `get_code` returns `self.source_to_code(self.get_data(self.path), self.path)`, so it never consults a cache.
     - Namespace packages use a no-op loader (`create_module` → `None`, `exec_module` → pass, `is_package` → `True`). Loader `None` is not used, because it would make CPython wrap `__path__` in a `_NamespacePath` that recalculates itself.
     - **Every package spec created by this finder has `submodule_search_locations = []`.** An empty `__path__` means the default `PathFinder` can never search a repo directory for a submodule. All `top.*` lookups fall through to this finder alone. The closure does not use `__path__`, `pkgutil` or `importlib.resources` (verified by grep).
   - **Never emitted:** sourceless (`.pyc`) loaders, extension modules, or any suffix other than `.py`.
4. `runpy.run_module(module, run_name="__main__", alter_sys=True)`. This is unchanged from S1.

## 4. Trusted-checkout defence in depth (OSR phase)

Both the bash phase and the Python `_trusted_checkout` gain one condition, evaluated by **one shared implementation** (round 2; it replaces the duplicated bash and Python pathspecs, whose parity could drift and which both missed MF-2 and MF-3): `check()` in `scripts/automation/lib/untracked_code.py`, a stdlib-only tracked module with a CLI. `overseer_second_review._trusted_checkout` calls `untracked_code.check(root, <ctx.git seam>)`. `bin/hos-cron` calls it through the isolated runner: `"$_OSR_TB" --kill-after=10 90 "${_HOS_PYMOD[@]}" scripts.automation.lib.untracked_code "$REPO_ROOT"`. The git read inside it keeps its own 60 s timeout, and the wrapper is bounded so a hung runner is a strike, not a stall.

**What it reads.** `git -c core.fsmonitor=false ls-files -z --others --directory --no-empty-directory`:
- **Not `--exclude-standard`.** A gitignored plant is still a plant.
- **`-c core.fsmonitor=false`:** `.git/config` is writable from the sandbox, and `ls-files` reads the index.
- **`--directory`:** a wholly untracked directory is one entry (`dir/`) and is then walked by the check itself, with `lstat` and `scandir`, so the check sees what git does not show.
- `GIT_*` is stripped from the environment and `LC_ALL=C` is set for its own git call.

**What it refuses (any one makes the checkout untrusted):**
1. an untracked file with a code suffix: `.py .pyc .pyo .so .pyd .pyz .pth`;
2. **any untracked symlink**, whatever it points at (outside the clone, or into a dot-directory). Every listed entry is `lstat`ed. Inside a walked directory a symlink is flagged without following it (MF-3);
3. **a nested git repository or worktree**: any walked directory that has a `.git` entry, file or directory. `ls-files --others` does not list the contents of such a directory, so `scripts/oversight/json/{.git,__init__.py}` hid a package that loaded on `import json` (MF-2);
4. anything it cannot read: a non-zero git exit, **any stderr output from git** (git skips a directory it cannot open, prints `could not open directory`, and exits 0; a searchable-but-unreadable package directory is still importable by name), an entry that cannot be `lstat`ed, a directory that cannot be scanned, and a tree of more than `MAX_ENTRIES` (200,000) entries (`walk-limit`, its own reason).

**What it ignores.** Ordinary untracked data (`audit/log/**/*.json`, `signoffs/**/*.md`). Directories whose name starts with `.` and `__pycache__` directories are not entered, either as listed entries or while walking: nothing in them is importable by name, and the OSR phase sets `PYTHONPYCACHEPREFIX` (MF-5, below). A symlink that points *into* such a directory is still an untracked symlink (rule 2). The walk never follows a symlink and stops at 20 offenders.

**What it reports.** A `Verdict(reason, count, sample)`: `reason` is one of `ok`, `untracked-code`, `untracked-symlink`, `nested-repo`, `walk-limit`, `unreadable`. `sample` is at most three repo-relative paths, each reduced to `[A-Za-z0-9._/+@-]` (everything else becomes `?`, so no newline, escape or `key=value` text can forge a log line, CWE-117) and at most 100 characters. The CLI prints `ok` (exit 0) or `<reason> n=<count> first=<sample>` on one line (exit 1).

**Trusted-checkout condition, in `bin/hos-cron`.** The cause is named, in this order: `branch` (not on `main`), `head` (HEAD is not `origin/main`), `dirty` (`status --porcelain --untracked-files=no` is non-empty or unreadable), then the shared check: exit 1 with a named reason is `untracked-code`, and any other exit (runner refused, timeout, crash) is `unreadable` with `rc=<n>`. The WARN is `osr phase: the overseer checkout is not trusted (cause=<c> detail=<d>): ...`, and `cycle-osr-untrusted-checkout` carries `cause=` and `detail=` fields. The existing `untrusted-checkout` synth and strike path are reused. The shared check runs only when the three cheaper legs pass.

**Python twin.** `_trusted_checkout` keeps its four git reads, then requires `untracked_code.check(...)` to be trusted; a failed read is untrusted (T-4).

**Consequence.** `untracked_code.py` is a module that the runner serves only once it is tracked at `origin/main`. On a checkout whose `origin/main` does not yet contain it, the call is refused by the runner and the phase is `unreadable`: fail-closed, and the same documented consequence as every other runner call.

Rationale: OSR launches subprocess Python with the script directory on `sys.path`, for example `[sys.executable, change_classifier.py, ...]` at `overseer_second_review.py:596-598`, and the second-review scripts. The runner (§3) does not protect those subprocesses. The worker clone is not affected, because these checks run only in the overseer OSR phase.

**Bytecode prefix for the OSR tree (MF-5).** In `_osr_run` (bin/hos-cron ~2733), after `_OSR_SCRATCH` is created:
- Run `mkdir -m 700 "$_OSR_SCRATCH/pycache"`. If it fails, print a distinct WARN (`osr pycache directory could not be created`), set `_osr_rc=75` and use the existing abort path. This line runs in the main shell, which is under `set -e`, so it must be a guarded branch of the existing `if`: `elif ! mkdir -m 700 "$_OSR_SCRATCH/pycache" 2>/dev/null; then echo "…WARN…" >&2; _osr_rc=75; else …`. The subshell is skipped on that path.
- Run the phase as `( set -euo pipefail; export PYTHONPYCACHEPREFIX="$_OSR_SCRATCH/pycache"; _osr_phase )`.

Scope and limits:
- The scratch directory comes from `mktemp -d` under `$TMPDIR`, outside the clone. It is removed at the end of the phase, as today.
- The prefix applies to the whole OSR subprocess tree on Python 3.8 and later. Stdlib caches are also redirected, so children recompile the stdlib once per cycle into the prefix. That costs a few hundred ms per cycle.
- `-I`/`-E` children ignore the variable. The runner is one of them and is protected by its own hook. The coder must grep the OSR tree (`overseer_second_review.py`, `scripts/run_second_review.sh` and what it calls, `bootstrap/review_worktree.sh`) for `-I`/`-E` children that import repo modules, and list them in the PR. Any found are a MUST_FIX in this slice.
- Residual: the directory is mode 0700, but the sandbox runs as the same uid. A concurrent session in a sibling clone that guessed the random name during the phase could plant into it. That is follow-up class (the cross-clone write gap).

## 5. Tests

**Fixture change (S1 file).** The `planted` fixture, and any test that adds a legitimate file, must run `git init`, `git add` and `git commit` on the fake root (via a `_commit(root)` helper). Plants are created after the commit, so they are untracked. The fixture's commit SHA is passed as the anchor. `_prefix_script()` extracts the `_HOS_PYMOD_RUNNER=` line, and the tests set `_HOS_PYMOD_ANCHOR` to the fixture SHA before expanding the arrays. They do not source `_hos_pymod_set_anchor`, because the fixture has no `origin/main`. A separate static test asserts that hos-cron calls `_hos_pymod_set_anchor` both before the first runner use and after line 1667's fetch, and before any `claude` launch. All existing planted-shadow tests stay and must pass unchanged in intent.

**Static check: the human's check (1).** For each converted entry point (cycle_log, in_progress, select_work_candidates, readopt, overseer_second_review), run it through a harness. The harness loads `bin/lib/pymod_runner.py` by path, wraps `main`, and makes these assertions at entry, before `runpy`:
- **S-1.** No `sys.path` entry, and neither `sys.prefix` nor `sys.base_prefix`, is under `root` or the cwd. Every entry is under `sysconfig` stdlib/purelib/platlib or `sys.base_prefix`. Companion test: when the interpreter's prefix is under root (simulated by a venv created inside the fixture root, run with that venv's `python3`), the runner exits 78 with `interpreter under repo root`.
- **S-2.** `TrackedRootFinder` is last in `sys.meta_path`, and it appears exactly once. Every other finder's defining module has an origin outside `root` (builtin, frozen, or under stdlib/purelib/platlib). Do not assert an exact list: on this host `-I` already puts setuptools' `_distutils_hack.DistutilsMetaFinder` at `meta_path[0]`, and editable-install finders vary by host.
- **S-3.** After the run, every `sys.modules` entry whose `__file__` is under `root` is in T and has a `TrackedSourceLoader` or the no-op loader. Every package under `top` has `__path__ == []`.

**Finder property table (S-4).** On a committed fake root, each of the following must be refused, with a sentinel that must not run:
- untracked `.py` module
- untracked `pkg/__init__.py` next to a tracked `pkg.py` (the tracked one wins)
- untracked package that shadows nothing
- untracked namespace directory
- file staged but not committed
- file committed on a branch on top of the anchor (the anchor is passed, `HEAD` is the newer commit)
- tracked symlink, both to a tracked target and to an untracked target
- symlinked parent directory
- sourceless `x.pyc` with no `x.py`
- `x.so`
- case-variant name (skip the case-insensitive filesystem case where it cannot be planted)
- poisoned `__pycache__/<tracked>.cpython-*.pyc`, given a matching mtime and size header so the default loader would accept it. The tracked source must run instead.
- `spec_from_file_location` aimed at an untracked `.py` under root: `PermissionError`, no sentinel.
- `spec_from_file_location` plus `exec_module` aimed at an untracked `.so` under root: `ImportError` from the `import` event, no sentinel. Copy a real stdlib extension under root. Pick it at test time as any file in `lib-dynload` (`sysconfig.get_path("platstdlib") + "/lib-dynload"`), for example `_bz2`. Do not hard-code `_json`: on this host it is built in and has no `.so`. Its init does not run a sentinel, so assert the refusal and that the module is not in `sys.modules`.
- `os.open` and text-mode `open` of an untracked `.py` under root: refused. A `.json` under root opens normally, which shows the hook is mode-agnostic and limited to code suffixes.
- Hook totality: other events (for example `os.listdir`, `subprocess.Popen`) and an `open` with an int fd pass through. A monkeypatched failure inside the evaluation of a targeted event becomes a refusal.

Also, each of these must give exit 78 without running the module (the module would write a sentinel):
- no git on `PATH`;
- a non-repository root;
- an empty anchor, a non-hex anchor, or an unknown-but-well-formed anchor.

`--self-check` must exit 0 on a committed root with a valid anchor.

**Dynamic check: the human's check (2).**
1. Copy the tracked `scripts/` tree (via `git archive HEAD scripts`) into a fresh committed temporary repository under `$TMPDIR`.
2. Run each entry point through the harness with `--help`, and run cycle_log in full with a test event. The harness installs a recording finder at `sys.meta_path[0]`, which records `(name, path)` and returns `None`. It also installs `import` and `open` audit hooks. The finder catches the `importlib.import_module` lookups that the `import` event misses.
3. **D-1.** Every recorded lookup that resolved to a file under `root` has an origin in T. Every `open` event (any mode) on a code suffix under `root`, and every `import` event whose filename is under `root`, names a file in T.
4. **D-2.** For each name that was attempted but not found, plant a sentinel `.py` and a sentinel `<name>/__init__.py`, both untracked. Plant them at the root and in every tracked package directory, for top-level names. Plant them at the mapped path, for dotted names.
5. Run again. No sentinel may run, and the set of loaded modules must be identical.

Limitation, stated: lazy imports on code paths that the run does not reach are not observed dynamically. S-4 covers them structurally.

**Trusted-checkout (T-1..T-4).**
- **T-1.** A clean main with untracked `audit/log/*.json`, `signoffs/**/*.md` and `.claudetmp/x.py` counts as trusted.
- **T-2.** An untracked `scripts/automation/lib/foo.py` counts as untrusted.
- **T-3.** An untracked `bootstrap/x/__init__.py`, or a root `json.py`, counts as untrusted.
- **T-4.** A failure of the shared check's git read, a runner refusal, or a non-repository counts as untrusted.
- **T-6 (round 2, PoC-shaped).** Each is untrusted in both phases: a nested git repo holding a package (`scripts/oversight/json/{.git,__init__.py}`), a nested repo deeper in an untracked directory, an untracked symlink to a directory outside the clone, an untracked symlink into a dot-directory, an untracked symlink to a file, a symlink nested in an untracked directory, a code file nested in a wholly untracked directory, each of `.pyd .pyz .pth .pyo`, and a package directory that git cannot open (mode 0311). Negative: untracked audit JSON and signoff notes stay trusted.
- **T-7 (round 2).** Unit tests of `untracked_code`: the CLI contract and exit codes; the sanitized, bounded sample; the walk cap (`walk-limit`); an `lstat` failure and an unscannable directory (`unreadable`); `GIT_ARGS` content; dot-directories and `__pycache__` not entered. A static test asserts that `bin/hos-cron` and `_trusted_checkout` both call the shared module and that no duplicate `ls-files` pathspec remains.
- **T-8 (round 2, hos-cron).** End to end through the launcher: the three PoC shapes make the phase untrusted, with `cause=untracked-code` in the WARN and the audit event. `_audit` fails fast with a one-line `WARN: audit event <name> dropped (isolated runner refused)` once `_hos_pymod_set_anchor` saw a refusal (`_HOS_PYMOD_OK=0`) and does not call the runner; a later successful re-anchor resets the flag. The refusal WARN carries `anchor=<12 hex>`.
- **S-4 additions (round 2).** The hook refuses, with a sentinel that must not run: an untracked symlink to a directory outside the root imported by name from a root on `sys.path`; an untracked `.py` symlink to an outside file imported by name, loaded by path and opened; an untracked `.so` symlink loaded by path and opened; a symlink outside the root that points in (even at a tracked file); a relative path through a symlinked directory; and `ctypes.CDLL` of a `.so` under the root, of a symlink to one, of an outside link to one, and of `./x.so` relative to the cwd, while a `.so` outside the root still loads.

- **T-5 (MF-5).** In a fixture tree:
  - Commit `scripts/s.py`, which imports the tracked `scripts/helper.py`, where `helper` prints `tracked`.
  - Plant `scripts/__pycache__/helper.cpython-XY.pyc`, compiled from a sentinel source, with a header whose mtime and size match the tracked `helper.py`.
  - **Control:** `python3 scripts/s.py` without the prefix runs the sentinel. This proves the plant works.
  - **Test:** with `PYTHONPYCACHEPREFIX` set to a fresh 0700 directory, it prints `tracked` and no sentinel runs.
  - **Static half:** `_osr_run` creates `$_OSR_SCRATCH/pycache` with mode 700 and exports `PYTHONPYCACHEPREFIX` inside the `_osr_phase` subshell.

Run T-1 through T-6 against both the Python `_trusted_checkout` (with a stub `ctx.git`) and the real bash block run through the runner. T-1 must also assert that the git argv includes `-c core.fsmonitor=false`. The old bash/Python pathspec parity test is replaced by the static test in T-7: with one implementation there is nothing to keep in step.

## 6. Files to change (7 source/test files; 12 with the TD, the prompt artifact and the tests listed)

1. `bin/lib/pymod_runner.py`: new, per §3.
2. `bin/hos-cron`: §2 D1/D2 (`_hos_pymod_set_anchor`, called twice, and the `_HOS_PYMOD_OK` flag read by `_audit`)/D3 and §4 (trusted-checkout cause and `PYTHONPYCACHEPREFIX`).
3. `scripts/automation/lib/untracked_code.py`: new (round 2), the one shared untracked-code check, §4.
4. `scripts/automation/lib/overseer_second_review.py`: `_trusted_checkout` calls it (§4).
5. `scripts/framework/framework_consumer_files.txt`: add `bin/lib/pymod_runner.py` next to line 25. (`untracked_code.py` is HOS-repo only, like the OSR phase it serves.)
6. `tests/automation/test_hos_cron_isolated_python.py`: fixture and prefix changes (§5).
7. `tests/automation/test_pymod_runner_import_trust.py`: new. Covers S-1..S-4, D-1/D-2 and T-1..T-6.

Also in the change set: `tests/automation/test_hos_cron.py`, `tests/automation/test_overseer_second_review.py`, `tests/automation/test_pymod_runner_unit.py`, this TD and `prompts/bin/lib/pymod_runner.v2429.md`. The set is 12 files, under the 15-file cap.

## 7. Open questions

None for S3. Iteration 1's Q-1 is out of scope; the coordinator is filing the follow-up described in §1.

RISK: HIGH. Import-trust control for token-holding processes. `bin/` is a protected surface.
CONFIDENCE: MEDIUM-HIGH. The mechanisms were checked against the 3.14 stdlib. The open-event modes `'r'`/`None` were re-measured for this revision, and the git commands were measured on this clone. The suite runs on the host interpreter only, so other versions are not exercised. The hook's rule is mode-agnostic and does not depend on version-specific event details, beyond the `import` event's filename argument.

## Human Review Required
- §1 out-of-scope items: modified tracked files, and the writable-`.git/` residuals now covered by the follow-up.
- D2 consequence: on a branch that changes a runner entry point to import a module that is not yet on `origin/main`, that phase and its audit events fail until the branch merges.
- D3: exit 78 plus a WARN after each anchor resolution, rather than refusing the whole cycle.

## Architect review — iteration 1 (2026-12-07)

**Verdict: CHANGES REQUIRED.** 6 MUST_FIX items remain for `technical-design`. The architect made three small corrections in place during this review: D1's `denyWrite` claim, D3's self-check rc handling, and S-2's exact-list assertion. The overall approach is right: a tracked-set meta-path finder at the end of `meta_path`, a source-only loader, empty `__path__`, git-derived T with replace objects off and `GIT_*` stripped, and a §4 git check with no module-name list. The findings below are against mechanism details. Several were checked live on this host (Python 3.14.4).

### MUST_FIX

**MF-1. The audit hook's mode filter matches no import read, and it crashes on `os.open`.** I measured this on 3.14 with an `open` audit hook. `io.open_code` (every source and `.pyc` read by `SourceLoader.get_data`) reports mode **`'r'`**, not `'rb'`. `os.open` reports mode **`None`**. So the §3 step 2 filter ("mode contains `r` and `b`") never fires on any import read, and the poisoned-cache and by-path protections are no-ops. Also, `'b' in None` raises `TypeError` inside the hook. That would break every `os.open` in the process. The mode string also varies across versions: 3.10's `open_code` goes through `io.open(path, "rb")`. Required change:
- Make the rule **mode-agnostic**. Act on every `open` event whose path argument is a `str`, `bytes` or PathLike, and ignore int fds.
- Refuse when realpath(path) is under `root` and the path ends with any `all_suffixes()` entry or `.pyc`/`.pyo`, unless it is a `.py` in T. Use an `endswith` test, not `splitext`.
- Writes to code files under root are never legitimate here (`dont_write_bytecode` is set), so refusing every mode loses nothing.
- Delete the CONFIDENCE line's "re-confirmed on 3.10 by the S-4 test". The suite runs on the host interpreter only (3.14 here). The mode-agnostic rule is what makes the result version-independent.

**MF-2. Extension modules emit no `open` event.** I measured this: `spec_from_file_location` on a `.so` copied under a scratch root, then `exec_module`, raised only an **`import`** audit event (args: name, filename, ...). It raised no `open` event, because `dlopen` bypasses `io`. So §3's claim "an untracked ... extension file under the clone cannot be read as code by any path" is false. Required change:
- The hook must also act on `import` events. When `args[1]` is a str filename under `root` that is not a tracked `.py`, raise `ImportError`.
- Add an S-4 row: a by-path `spec_from_file_location` load of an untracked `.so` under root must be refused, with no sentinel run.

**MF-3. The hook must be total, and must be safe to raise from.** An exception raised from a hook on `open` or `import` propagates to the caller and aborts that one operation. That is the PEP 578 contract, and it is safe for these two events. The hazard is the hook failing on events it is *not* targeting, or recursing. Specify:
- Return immediately unless the event is exactly `open` or `import`.
- No imports and no `open` inside the hook. Bind `os.fspath`, `os.path.realpath`, the suffix tuple, `root + "/"` and T at install time.
- For a targeted event, any internal exception during evaluation is converted to the refusal (fail closed). For every other event the hook never raises.
- State the residual: `os.open(name, dir_fd=fd)` is resolved against the cwd, not `dir_fd`. The import system never uses `dir_fd`.
- State the side effect: an in-process *data* read of an untracked code-suffix file under root is also refused. I checked this: the OSR review worktree lives under `$TMPDIR` outside the repo (`bootstrap/review_worktree.sh:120-122`), so no closure path does such a read today. The coder must re-grep for one.

**MF-4. D2's anchor `HEAD` is not "the verified commit" in a worker cycle.** In the worker clone, `HEAD` is the session's own feature branch. A plain `git add && git commit`, which the session does routinely and which needs no `.git/` tampering, makes a plant "tracked" before the next `_audit` in the same cycle. With HEAD as the anchor, S3 gives almost no protection against a deliberate plant in worker cycles, and it does not meet the human's wording. Required change:
- The anchor is a commit SHA that **`bin/hos-cron` resolves and holds in its own memory**, passed to the runner on argv: `<repo_root> <anchor_sha> <module> ...`.
- Resolve it first where the arrays are defined, as `git --no-replace-objects rev-parse --verify --quiet refs/remotes/origin/main^{commit}` with `GIT_*` stripped.
- Re-resolve it, and redefine both arrays, **immediately after the unsandboxed `git fetch origin --prune` at line 1667**, before any session launch. The forced default refspec resets a locally moved `origin/main` there.
- The runner validates the anchor as 40 or 64 hex characters, and exits 78 otherwise, or on an empty value.
- The trusted-checkout check already pins `HEAD == origin/main` in OSR, so this is equivalent there.
- Document the consequence: a module that is new on a feature branch, and not on `origin/main`, is not importable by a privileged run. This follows the same logic as the TD's existing staged-not-committed rule.
- Pre-fetch calls (the selector at 1551 and early `_audit`s) use the pre-fetch local ref. That window, plus refspec or config tampering, is the residual that Q-1 now covers.
- Update the D2 wording, the D3 failure list (add "anchor unresolvable"), the §5 fixtures (pass the fixture repo's commit as the anchor), and S-4: add a row where a plant committed on top of the anchor is refused.

**MF-5. The §4 `__pycache__` exclusion defeats §4's own purpose.** §4 exists for the OSR subprocesses that the runner does *not* protect (`python3 <script>`, with the script directory on `sys.path`). Those interpreters will load a planted `__pycache__/<tracked>.cpython-3XX.pyc` that has a matching header. The rationale "the runner refuses every clone `.pyc`" does not apply to them. Flagging `__pycache__` is not workable either, because sandboxed pytest runs write it throughout the tree. Required change:
- `bin/hos-cron` creates a per-cycle `mktemp -d` directory, mode 0700, outside the clone. The OSR scratch root is acceptable.
- It exports `PYTHONPYCACHEPREFIX=<that dir>` for the whole OSR phase subprocess tree. `cache_from_source` then maps every cache path into the prefix, and in-tree `__pycache__` is never consulted. This works on 3.8 and later.
- Keep the `__pycache__` exclusion in the pathspec, but restate its rationale as this prefix.
- State that `-I`/`-E` children ignore the variable. The coder must grep the OSR tree to confirm that no `-I`/`-E` child imports repo modules.
- Add **T-5**: plant a poisoned `__pycache__` `.pyc` for a module that a script run by the OSR phase imports, and show the tracked source runs.

**MF-6. The runner must refuse an interpreter rooted inside the clone.** If `python3` resolved to an in-clone venv (for example `scripts/oversight/.venv`), its site-packages would sit under `root`. That location is sandbox-writable, so it is untrusted, and the hook would refuse its files and make it fail in confusing ways. Required change:
- In `main` (and therefore `--self-check`), exit 78 with `REFUSED: interpreter under repo root` when `sys.prefix`, `sys.base_prefix`, or any `sys.path` entry has a realpath under `root`.
- S-1 tests the same property. Today `PATH` is pinned (hos-cron:137) and contains no clone directory, so this is a guard, not a fix.

### Answers to the review questions
- **(a) bin/lib/pymod_runner.py:** sound, with the corrected claim (edited into D1). It is as protected as `bin/hos-cron`. `-I` keeps the script directory off `sys.path`, and `__main__` is never loaded from cache. Adding it to `framework_consumer_files.txt` is necessary and sufficient: the installer copies list entries under `bin/*` and runs `chmod +x` on them. On consumers, `scripts/automation/` is not shipped, so `_audit` already does nothing there. The rc-2 missing-runner case now gets a distinct WARN (edited into D3). Separately, `bin/lib/osr_phase.py` is also missing from the consumer list. That is pre-existing and out of scope.
- **(b) Audit hook:** not robust as written (MF-1, MF-2). With MF-1 to MF-3 applied, raising on `open` and `import` is safe on 3.10 to 3.14, because both events propagate the exception to the caller. Third-party site-packages and the stdlib's lazy imports are untouched, because the hook acts only under `root` and MF-6 keeps the interpreter outside it.
- **(c) Exit 78:** it does not wedge any caller. I checked every call site: 429 and 473 use `|| true`, 1551 uses `&& rc=0 || rc=$?` with a default `case`, 1852, 2006, 2068 and 2604 use `|| rc=$?`, and 2699's rc goes to `ingest`, which yields a hold or phase-error (fail closed). Audit events are lost while the refusal persists. The once-per-cycle WARN is the signal. That is acceptable, and D3 stays in Human Review Required.
- **(d) Pathspec:** correct. I verified it live: root `json.py`, nested `__init__.py`, a bare `.pyc` and a `.so` are flagged; `.claudetmp/`, any dot-directory and `__pycache__` are excluded; a root `.hidden.py` is flagged (conservative, harmless). On this clone it runs in 51 ms with 56,108 untracked paths and gives empty output. SHOULD: add `-c core.fsmonitor=false` to the new `ls-files` call. `.git/config` is sandbox-writable and `ls-files` reads the index. The existing `git status` has the same exposure, which is Q-1 class.
- **(e) Proportionality:** one slice. Even with MF-1 to MF-6 it stays at about 6 files, well under 15. The hook stays in this slice. MF-1 to MF-3 make it smaller and more exact, not bigger.

### Q-1
Agree that it is out of scope for S3 and needs a follow-up issue. With MF-4 applied, its scope narrows to the residual from a writable `.git/`: the pre-fetch local-ref window, fetch-refspec or config tampering, and `core.fsmonitor` on index-reading git calls. The follow-up should also cover the cross-clone `bin/` write gap and the sandbox-writable in-clone `scripts/oversight/.venv`. Any unsandboxed use of that venv is the same CWE-427 class, through a planted `.pth` or module.

**Next:** `technical-design` revises for MF-1 to MF-6 → architect iteration 2.

## Architect review — iteration 2 (2026-12-07)

**Verdict: APPROVED** for `coder`, subject to the human review items listed above. All six iteration-1 MUST_FIX items are resolved, and the fsmonitor recommendation is applied. In this pass the architect made three small corrections in place; none of them changes the design:
- the `set -e` guards on the anchor assignment and self-check (D2);
- the `set -e`-safe `elif` form of the pycache `mkdir` (§4);
- the S-4 `.so` example. `_json` is built in on this host, so the example now picks any `lib-dynload` file.

The §1 follow-up reference now names #2570 and #2538.

**Per item**
- **MF-1 resolved.** The hook ignores the mode, ignores int fds, decodes bytes, and tests code suffixes with `endswith`. The S-4 rows for `os.open` and text-mode `open`, with a `.json` control, prove both mode-agnosticism and the suffix limit.
- **MF-2 resolved.** The `import` event's `args[1]` filename is checked, and the S-4 by-path `.so` row asserts the refusal and that the module is absent from `sys.modules`.
- **MF-3 resolved.** The hook returns first for any event other than `open`/`import`. For targeted events, any internal error becomes the refusal. Binding at install time (`fspath`, `fsdecode`, `realpath`, `getcwd`, `rootp`, a frozenset of T's `.py` entries, and the suffix tuple), with no imports or `open` inside the hook, removes the recursion and late-import hazards. `posixpath.realpath` uses only `lstat`/`readlink`/`getcwd`, which raise no `open` event. Residual: a refused `open` of a tracked runner's own source during traceback rendering only drops source lines from a traceback (`linecache` catches `OSError`). This is acceptable.
- **MF-4 resolved.**
  - `_hos_pymod_set_anchor` strips `GIT_*`, uses `--no-replace-objects`, runs at array definition (before the first `_audit` at 471 and the selector at 1551), and runs again right after the unsandboxed forced fetch at 1667, before the session launch at ~2815. A static test pins this ordering.
  - Consequence after the fetch: until the later ff-only merge, the disk may be behind the anchor. Files that the new `origin/main` deleted are refused. Files it added are absent on disk, so they are not found. Files it changed load as "modified tracked", which is out of scope. All three cases fail closed or are already out of scope.
  - The feature-branch consequence is stated plainly and listed for human review.
  - The pre-fetch window is correctly placed in #2570.
- **MF-5 resolved.**
  - The prefix directory is a 0700 subdirectory of a `mktemp -d` scratch directory, which is already 0700. The export lives inside the `_osr_phase` subshell, so it does not leak into the post-phase overseer session. The rc 75 path reuses the existing abort, WARN and phase-aborts accounting.
  - T-5 has a control that proves the plant works without the prefix. Without that control, the test would be vacuous.
  - Residual: scratch lands in `/tmp` when `TMPDIR` is unset in cron, and every sandbox can write `/tmp` as the same uid. The TD's residual note covers it (#2538/#2570 class).
- **MF-6 resolved.** `sys.prefix`, `sys.base_prefix` and every `sys.path` entry are checked. The in-clone venv companion test exercises the refusal for real.

**Coder guidance (binding, not MUST_FIX on the design)**
- The `-I`/`-E` grep in §4 must be reported in the PR. If it finds a child that imports repo modules, stop and escalate to the architect rather than widening the slice ad hoc.
- The data-read grep in §3 step 2 must also be reported.
- Both `set -e` guards above are test-asserted by a static test.

Q-1: filed as #2570 (v0.7.4). No open questions remain for S3.

## Implementation round 2 (2026-12-07): security, reliability and ops findings

Amended in place: §3 (hook), §4 (trusted-checkout), §5 (T-4, T-6..T-8, S-4 additions) and §6 (files).

| Finding | Resolution |
|---|---|
| Security MF-1 (symlink bypass of the hook) | §3: the hook judges the lexical and the real path; either under the root is refused unless they are equal and the file is a tracked `.py`. |
| Security MF-2 (nested git repo) | §4: one shared check walks untracked directories and refuses any `.git` entry. |
| Security MF-3 (untracked symlink to a directory) | §4: every untracked symlink is refused, whatever its target. |
| Security SF-4 (`ctypes.dlopen`) | §3: hooked, same two-view rule; a path under the root is refused outright. |
| Reliability SF-1 (dropped audit events, repeated stalls) | `_HOS_PYMOD_OK`: `_audit` fails fast with a one-line WARN while the runner is refused; a successful re-anchor resets it. |
| Reliability SF-2 (unbounded `ls-files`) | The check runs under `"$_OSR_TB" --kill-after=10 90`, and its git read has its own 60 s timeout. |
| Reliability SF-3 / ops SHOULD_FIX (undiagnosable untrusted-checkout) | The WARN and the audit event name the cause (`branch`, `head`, `dirty`, `untracked-code`, `unreadable`) and a sanitized path sample. |
| Ops NITs | A distinct WARN for the pycache `mkdir` failure (still rc 75); `anchor=<12 hex>` in the refusal WARN. |
| Reliability NIT-1 (wrong constant named in a comment) | The comment now names the shared module; the constant it named no longer exists. |
| Found while fixing (not in the reviews) | git skips an unopenable directory and exits 0, so a mode-0311 package directory was invisible; any git stderr now fails closed (`unreadable`). |

## Architect review — iteration 3 (post-review amendment, 2026-12-07)

Reviewed: the amended §3–§6, the round-2 resolution table, and the diff `68461fdc3..a2e017a01` (`bin/hos-cron`, `bin/lib/pymod_runner.py`, `scripts/automation/lib/untracked_code.py`, `overseer_second_review.py`).

**Verdict: CHANGES REQUIRED. One MUST_FIX item, and it is small.** The rest of the amendment is approved as built.

### MUST_FIX

**MF-7. `MAX_ENTRIES` counts git-listed entries, so the check will permanently fail closed as the untracked audit log grows.** `check()` calls `scan.count()` for every entry that `ls-files` prints, including the plain untracked `audit/log/**/*.json` records that it then ignores. Measured on this Worker clone: `check()` returns `ok`, but `seen=39,026`, and 38,982 of those are untracked `audit/log` records. The month buckets show about 11.6k–13.8k a month (the known #1803 gap). The Overseer clone already holds 21,472. At that rate the 200k cap is reached in roughly one to two years. From then on, every OSR phase becomes `walk-limit` and the second review stops for good. That outcome is fail-closed and diagnosable, but it is a predictable wedge caused by benign data. The cap exists to bound the **filesystem walk** of untracked directories. Git's own listing is already bounded by the 60 s git timeout and the 90 s wrapper, and each listed entry costs one `lstat` (about 100 ms total on this clone). Required change:
- Apply `MAX_ENTRIES` only to children visited inside `_walk`, and do not count listed entries.
- Add a T-7 unit test that runs with a monkeypatched small cap. N listed plain-data files above the cap must stay `ok`, and a walked untracked directory holding more than the cap must give `walk-limit`.
- No TD text beyond this note is needed. §4's "a tree of more than `MAX_ENTRIES`" is read as "a walked tree".

### Approved as built (with reasons)

- **Hook, lexical and real path views.** The rule correctly closes both symlink directions. A view under the root is refused unless `lexical == real`, the file is a `.py`, and it is in T. `root` and `getcwd()` are both physical paths, so tracked files compare equal. A tracked symlink is refused, which is consistent with D2. Install-time binding is preserved: `normpath` was added, and the hook still does no imports or `open`.
- **`ctypes.dlopen`** (an audit event since 3.8). The hook ignores `None` and bare sonames, which are resolved by the loader search path, never the cwd. Every path under the root is refused. That is correct, since nothing under the root is a legitimate shared object.
- **One shared implementation** (`untracked_code.check`) replaces the duplicated pathspecs, and is used by both callers. This is the right structural fix: the parity drift is gone by construction, and T-7's static test pins it.
  - `--directory` plus its own walk that never follows symlinks closes MF-2 (nested `.git` hides a package) and MF-3 (untracked symlink to a directory).
  - Refusing any untracked symlink is deliberately broad, and correct.
  - Treating any git stderr as fail-closed correctly closes the mode-0311 hole. Liveness note: any *persistent* benign git warning in the overseer clone now disables OSR every cycle. The audit `detail=` names the first stderr line, so it is diagnosable. I accept that: a git warning during a trust check deserves a human look.
- **Skipping dot-directories and `__pycache__`** is consistent with §4. A symlink named `__pycache__` or `.x` is still a listed file entry, so it is `lstat`ed and refused.
- **Sanitization.** Python reduces the sample to `[A-Za-z0-9._/+@-]`, and bash then restricts the whole line to a superset and truncates it to 300 characters. No field can be forged (CWE-117). The fixed `n=`/`first=` tokens are the only `=` characters.
- **Cause ordering** (`branch` → `head` → `dirty` → shared check), and the rule that any non-0/1 rc is `unreadable rc=<n>`: correct and fail-closed. Labelling `walk-limit` as cause `untracked-code` is slightly imprecise, but `detail` carries the real reason. That is acceptable.
- **Timeouts:** `--kill-after=10 90` on the wrapper and 60 s on the inner git read. Correct.
- **`_HOS_PYMOD_OK`:** it is reset at each `_hos_pymod_set_anchor` and set only on a successful self-check, and `_audit` fails fast. Correct. SHOULD (not blocking): the "audit event dropped" WARN prints once per event. In a repo with no `origin/main` that is dozens of lines per cycle. Consider printing it once per anchor epoch.
- **File count:** 12, under the 15-file cap.

### Ruling on the pre-merge window

**Accepted.** One correction to how the window was described: `overseer_second_review` imports `untracked_code` at module top. So until that file is tracked at the anchor, the runner refuses the **whole** module, not just `_trusted_checkout`. Both `overseer_second_review run` and `mark-hold-label` exit non-zero. Both outcomes are fail-closed: `run` gives a phase error or hold, and with `mark-hold-label` the label stands.

The window only exists where the working tree carries this branch but the anchor's `origin/main` does not. That means this branch's own clone and test fixtures, and the Worker clone does not run OSR. In the overseer clone, the first cycle after merge goes through these steps in order:
1. the fetch at 1667;
2. the re-anchor;
3. the fast-forward;
4. then OSR at ~2790, so the file is both in T and on disk.

So in production the window is empty, apart from the pre-existing hazard of bash reading a script that is replaced mid-run, which this slice does not change. No transitional fallback is permitted: a fallback that served the module untracked would reopen the exact hole this slice closes.

**Next:** `coder` applies MF-7 and its test. Re-review by the architect is not required if the change is limited to moving the `count()` calls and adding the T-7 test. `code-reviewer` confirms that scope. Any wider change returns here.

**MF-7 resolved (coder, 2026-12-07):** `check()` no longer counts git-listed entries; `MAX_ENTRIES` bounds only children visited in `_walk`. T-7 test `test_t7_the_cap_bounds_the_walk_not_the_listed_untracked_data_files` pins both halves. The SHOULD (one "audit event dropped" WARN per anchor) is done via `_HOS_PYMOD_DROP_WARNED`, reset in `_hos_pymod_set_anchor`.
