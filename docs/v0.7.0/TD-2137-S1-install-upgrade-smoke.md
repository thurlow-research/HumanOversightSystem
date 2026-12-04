# TD-2137-S1: the consumer install/upgrade smoke test, required by `cut_release.sh`

**Status:** APPROVED by the architect with changes, design-loop iteration 1 of 5 (2026-12-04). Q-1 to Q-3 are decided in §0.1. The architect's changes are folded into §2.2, §3.3, §5.2, §6 and §8 and are marked "(architect)". `coder` may start.
**Issue:** #2137, single slice S1. There is no ADR for this issue. The binding inputs are the issue body, the human rulings of 2026-12-04 on #2137 (the `blocked_by #2100` edge is removed; #2100 S4a is not pulled into v0.7.0 and v0.7.0 is not held for it), and the worker's probe comment of 2026-12-04T11:50Z on #2137.
**Baseline:** `main` at `2465a65d4`. Line numbers refer to that commit.
**Risk tier (expected): HIGH.** The slice adds a blocking step to the release gate. `scripts/framework/cut_release.sh` is a protected surface (`scripts/framework/**`), so the PR needs human approval. The risk-assessor sets the real tier.
**Change classification: `additive`.** It adds one test module and one blocking release step. It loosens no gate and changes no install, launcher or resolver behaviour. Nothing here is `structural`.
**Startup-gap analysis:** not applicable. This is the initial design for #2137, not a reactive change to an approved contract, so no prior sign-off is affected.

**Behaviour change, stated plainly:**
- `cut_release.sh` runs a new step, **2b**, before the validation gate. It runs the new smoke-test module. Any non-zero pytest exit stops the cut with exit 1.
- `--skip-validation` does **not** skip step 2b (§2.3).
- The PR inner loop pays for the static tests in the module only (well under 1 s). The install-driven tests are `@pytest.mark.slow`, so they run at release time and in `run_tests_release.sh`.
- No installer, launcher or resolver file changes.

---

## 0. Resolutions and open questions

| # | Point | Resolution |
|---|---|---|
| R-1 | The issue's acceptance says the test "fails on today's `main` and passes once #2100 S4a lands". The 2026-12-04 ruling says v0.7.0 must not be held for #2100. | The asserts that need S4a (role dirs exist right after install, `HOS_TMP_ROOT` written by a non-interactive install, install exits non-zero on a dirty role dir) are **strict expected failures** (`xfail(strict=True, raises=AssertionError)`), in three dedicated tests (§5.4). Every other assert is live and holds both before and after S4a. The gate is green on `main` today. An S4a merge turns the expected failures into XPASS(strict), which fails the gate. A static tripwire (T-S5) fails the **inner loop** as soon as S4a's `status` subcommand or any installer use of `hos_tmp_root` appears, so the S4a PR must tighten this test in the same PR. **Q-2 to the architect: confirm.** |
| R-2 | Issue item 3 says "with the installed launcher, run the temp-root export step". A real `bin/hos-cron` cycle needs `projects.conf`, a GitHub App token and the network. | The test runs the **launcher's own code**: it extracts the temp-root block verbatim from the **installed** `bin/hos-cron`, between two comment anchors, and runs it in a bash harness with `_audit` stubbed (§4). No change to `bin/hos-cron`. If the anchors or the resolver call drift, the test fails, and the inner loop sees anchor drift through T-S4. **Q-3 to the architect: confirm that coupling the test to the two anchor comments is acceptable.** |
| R-3 | The issue says "isolated `HOME`/registry". | `HOME` isolation alone does **not** isolate the registry or `~` expansion: the resolver derives home from `pwd.getpwuid` (`bootstrap/lib/hos_tmp_root.py:136-137`), not `$HOME`. Every subprocess therefore gets an explicit per-fixture `HOS_TMP_REGISTRY_FILE` (the resolver's test override, `:255-260`), as well as an isolated `HOME`. |
| R-4 | Once S4a lands, a **lone-clone** non-interactive install writes `HOS_TMP_ROOT="~/.local/state/hos/tmp/<slug>"` (S4a TD I-8b, I-11e). That would create role dirs under the real passwd home, outside `$TMPDIR`. | Every fixture uses the **multi-clone layout**: the target is `<base>/proj/Worker`, and the isolated `HOME` has a `projects.conf` that registers it as a worker root (§3.1). `install_default` then returns `../.tmp` (`:585-610`). Role dirs land in `<base>/proj/.tmp/<Role>` both before and after S4a. |
| R-5 | `--skip-validation` exists. Should it skip the smoke test? | No. The step runs regardless of `--skip-validation` and has no bypass flag (§2.3). `--skip-validation` exists because the AI review may not converge. The smoke test is deterministic and offline, so that reason does not apply. A human who truly needs to ship past a red smoke test must change the protected script, which needs human approval. **Q-1 to the architect: confirm.** |
| R-6 | The v0.6.0 tag may be absent, for example in a shallow clone (#1630). | The upgrade fixture **fails** (`pytest.fail`, never `skip`) when `refs/tags/v0.6.0` does not resolve, or does not resolve to the pinned commit `7b1220e48` (the test pins the full 40-character SHA). `cut_release.sh` runs `git fetch --tags` at `:105` before step 2b, so a normal cut has the tag. |
| R-7 | Comment of 2026-10-28 on #2137: also run the MCP-policy check (`mcp_policy_logic.py --installed`) after install and after upgrade. | **Out of scope** (§7). It needs the oversight venv and `pip install -r requirements.txt` from the network inside the fixture. That makes the result depend on PyPI availability and resolver timing, and it costs minutes. This gate must be offline and deterministic. #2197's acceptance should be checked by its own release-time step. The worker should note this on #2197 (§8). |

### 0.1 Architect rulings (2026-12-04, binding)

- **Q-1 (R-5): confirmed. Step 2b has no bypass, and `--skip-validation` does not reach it.** Do not extend the `HOS_ALLOW_UNVALIDATED` escape hatch to cover it. That hatch exists because the AI review may never converge, which is a non-deterministic failure. A red smoke test is a deterministic statement that a consumer install or upgrade is broken. If `--skip-validation` also skipped 2b, the routine escape for a non-converging review would silently ship an install regression, and the `VALIDATION SKIPPED` stamp would misdescribe what was skipped. A separate `HOS_ALLOW_UNSMOKED`-style flag is also refused. The human asked for a blocking gate ("Do not add it as an advisory step"), and the 2026-12-04 ruling defines the response to a #2100-caused red run: report it on #2137 and move #2137 and #2100 to v0.7.2, not ship past it. Adding a bypass would loosen a gate the human chose, so this TD does not add one. A human who needs one makes a human-approved change to the protected script. The residual is the existing `--allow-dirty` path (§6), which is pre-existing and not widened here.
- **Q-2 (R-1): confirmed, with a strengthened tripwire (§5.2 T-S5) and stricter xfail discipline (§5.2 T-S3).** Strict xfail with `raises=AssertionError`, in tests that hold only S4a asserts, is consistent with "do not hold v0.7.0 for #2100". The live asserts still catch the failure the ruling cares about: a fresh or upgraded install whose first cycle is refused or falls back (F-3, F-4, U-5). The remaining silent-pass risk is that S4a lands but stays broken, so X-1 to X-3 keep failing and keep reporting `xfailed`. The inner-loop tripwire is the only thing that stops that, so it must not depend on one subcommand name. T-S5 now fires on either of two independent S4a signals.
- **Q-3 (R-2): confirmed. This is a sound seam, not a reimplementation.** The harness runs the installed launcher's own bytes, and F-2 and U-4 prove those bytes are identical to `ROOT`'s. It reimplements none of the resolver, export or fallback logic. Its stubs (`_audit`, `LOG_PREFIX`, `REPO_ROOT`, `ROLE`) are inputs, not logic. Drift fails closed in every direction. A missing, duplicated or reordered anchor fails T-S4 and `_run_cron_block`. A resolve call that moves out of the block fails the `RESOLVE_CALL` check. A new dependency on an earlier variable or function fails under `set -u` or with "command not found" under `set -e`. Coupling to two comment anchors is acceptable, because T-S4 surfaces the coupling in the inner loop of the PR that breaks it.

---

## 1. Files

| # | File | Change | Protected |
|---|---|---|---|
| 1 | `tests/framework/test_release_install_smoke.py` | **New.** Fixtures, live tests, strict-xfail tests and static tests (§3 to §5). | no |
| 2 | `scripts/framework/cut_release.sh` | New step 2b, between the authored-notes block (`:128-141`) and `# ── Validation gate` (`:143`). One usage-comment edit (`:20`). (§2) | **yes** |
| 3 | `README.md` | `:254`: one sentence. After "gates on the full validation suite", add "and a consumer install/upgrade smoke test (fresh install, v0.6.0 upgrade, first-cycle temp root)". | no |

No other file changes. In particular, do **not** touch `bootstrap/hos_install.sh`, `bin/hos-cron`, `bin/hos-human`, `bootstrap/lib/hos_tmp_root.py`, `scripts/framework/run_tests_release.sh` or `pyproject.toml`.

---

## 2. `scripts/framework/cut_release.sh`: step 2b

### 2.1 Placement

Insert a new block immediately **before** the line `# ── Validation gate ──…` (`:143`). It therefore runs after the version and authored-notes checks and before the AI validation suite. This is a fail-fast choice: the smoke test is cheap (about 30 s) and the validation suite spends tokens. It runs well before `hdr "4. Publish release + upload bootstrap assets"` and before any `gh release create`.

The block's first line is the anchor comment, exactly:
`# ── Consumer install/upgrade smoke test (#2137) ` followed by `─` padding to the file's usual width. Tests match on the prefix `# ── Consumer install/upgrade smoke test (#2137)`.

### 2.2 Behaviour

1. A comment of 3 to 6 lines states that the step is deterministic, offline and required. It says `--skip-validation` does not bypass it, and points to this TD.
2. `hdr "2b. Consumer install/upgrade smoke test (#2137)"`.
3. Define the module path as the literal `tests/framework/test_release_install_smoke.py`, relative. The script has already `cd`'d to `$REPO_ROOT` (`:30`).
4. The exact command, as an argv:
   `env -u PYTEST_ADDOPTS -u PYTEST_PLUGINS "$PYBIN" -m pytest -p no:cacheprovider -o addopts= -rfEsxX tests/framework/test_release_install_smoke.py`
   - `env -u PYTEST_ADDOPTS` stops an operator's `-m "not slow"` from deselecting the install tests. A deselected run would otherwise exit 0 having run only the static tests.
   - `-o addopts=` (bounce F1, PR #2513) overrides `addopts` from repo config (`pyproject.toml` `[tool.pytest.ini_options]`), which `env -u PYTEST_ADDOPTS` does not touch. Without it, a later `addopts = "-m \"not slow\""` would deselect every install test and the gate would exit 0 having run only the static tests. T-S7 proves it against real pytest.
   - `-u PYTEST_PLUGINS` (architect) stops an ambient plugin from loading into the gate run, where it could skip or deselect items without touching this module's source.
   - `-p no:cacheprovider` stops pytest from writing `.pytest_cache` into the release clone.
   - `-rfEsxX` puts failures, errors, skips, xfails and xpasses in the summary, so the operator can see the S4a expected failures and their reason.
   - No `-m` filter is passed. Every test in the module runs.
5. **`$DRY_RUN` true:** print `info "[dry] would run: env -u PYTEST_ADDOPTS -u PYTEST_PLUGINS $PYBIN -m pytest -p no:cacheprovider -o addopts= -rfEsxX tests/framework/test_release_install_smoke.py"` and run nothing. This matches the existing dry-run pattern for step 3 (`:174-175`).
6. **Otherwise:** print `info "running consumer install/upgrade smoke test (fresh install, v0.6.0 upgrade, first-cycle temp root)..."`, then run the command and capture its exit code in `_smoke_rc` with the `|| _smoke_rc=$?` pattern (`set -e` is on).
   - `_smoke_rc` = 0: `ok "consumer install/upgrade smoke test passed"`.
   - Any other value, including pytest's 2 (interrupted), 4 (usage), 5 (no tests collected) and a missing pytest module: print, then `exit 1`:
     - `err "consumer install/upgrade smoke test FAILED (exit $_smoke_rc) — refusing to cut a release."`
     - `err "This gate is deterministic and offline; --skip-validation does not bypass it."`
     - `err "Fix the install/upgrade path, or a missing v0.6.0 tag (git fetch --tags), then re-run."`
     - `err "If pytest itself is missing, run ./bootstrap/hos_bootstrap.sh first."`
7. The step reads neither `$SKIP_VALIDATION` nor `HOS_ALLOW_UNVALIDATED`.

### 2.3 `--skip-validation`

There is no code change in the `$SKIP_VALIDATION` block (`:163-172`). It still governs step 3 only. Change the usage comment at `:20` to:
`#   ./scripts/framework/cut_release.sh --skip-validation   # DANGER: cut without the validation suite (step 2b still runs)`.
Do not add a bypass flag for step 2b.

### 2.4 Exit codes

They are unchanged in meaning: a smoke failure is "1 precondition/validation failure" (header `:25`).

---

## 3. The test module: shared contract

### 3.1 Constants and helpers

- `ROOT = Path(__file__).resolve().parents[2]`. `INSTALL_SH = ROOT / "bootstrap/hos_install.sh"`.
- `V060_TAG = "v0.6.0"`. `V060_COMMIT` = the full 40-character SHA of `v0.6.0`, abbreviated here as `7b1220e48` (`git rev-parse v0.6.0^{commit}`); the test pins the full SHA.
- `LOCAL_RELEASE = "LOCAL (unvalidated working copy)"`. This is the value `--local` writes (`bootstrap/hos_install.sh:368`).
- `PROJECT_AGENT = "code-reviewer"`. Its CORE region changed between v0.6.0 and `main` (verified), and it has a PROJECT region in both.
- `PROJECT_SENTINEL = b"SMOKE-2137 consumer PROJECT body: must survive the upgrade.\n"`.
- `CRON_BLOCK_START = "# ── Per-role disk temp dir (#2054"` and `CRON_BLOCK_END = "# ── Low-space trigger"`. These are the comment prefixes at `bin/hos-cron:486` and `:506`.
- `CUT_STEP_START = "# ── Consumer install/upgrade smoke test (#2137)"` and `CUT_STEP_END = "# ── Validation gate"`.
- `RESOLVE_CALL = 'hos_tmp_root.py" resolve --repo "$REPO_ROOT" --role "$ROLE" --create'`.
- `S4A_PENDING = pytest.mark.xfail(strict=True, raises=AssertionError, reason="#2100 S4a (install-time tmp-root registration) is not on main; remove this marker when S4a lands — TD-2137-S1 §5.4")`.
- `expected_role_dir(target, role_dir_name)` returns `Path(os.path.normpath(os.path.join(os.path.realpath(target), "../.tmp"))) / role_dir_name`. This mirrors the resolver's `../.tmp` default, expanded against `realpath(repo)`.
- `ROLES = {"worker": "Worker", "overseer": "Overseer", "human": "Human", "local": "Local"}`. Add one static test asserting that this equals the resolver's `ROLE_DIRS`, loaded by path with `conftest.load_module_from_path`.
- Import `regions` (`parse`, `region_sha`) exactly as `tests/framework/test_pack_install.py` does. Import `child_env` from `tests.tmp_hygiene`.

### 3.2 Fixture layout and environment

Each install fixture is **module-scoped** and uses `tmp_path_factory.mktemp(<name>)` as `<base>`. The fixture's isolated home directory is the subdirectory `home` of `<base>` (`<base> / "home"` in the test code), written `<iso-home>` below:

```
<iso-home>                           isolated HOME (the subdirectory home of <base>)
<iso-home>/.config/hos/projects.conf   "smoke_config_dir=<iso-home>/.config/hos\nsmoke_worker_root=<base>/proj/Worker\n"
<iso-home>/.local/state/hos/tmp-roots.json   registry (HOS_TMP_REGISTRY_FILE points here)
<base>/proj/Worker/                  the consumer target (git repo)
<base>/proj/.tmp/<Role>/             role dirs (created by the resolver, never by the test, except in the negative fixture)
<base>/inherited-tmp/                the TMPDIR the launcher harness inherits (sentinel)
```

**`_env(base)`** builds every subprocess environment **from scratch**, then passes it through `child_env` so the session's `TMPDIR` is carried in:
- `HOME=<iso-home>`, `PATH=os.environ["PATH"]`, `LANG=C.UTF-8`, `GIT_CONFIG_NOSYSTEM=1`;
- `HOS_TMP_REGISTRY_FILE=<iso-home>/.local/state/hos/tmp-roots.json`.

Nothing else is inherited. In particular `HOS_NO_CONFIG`, `HOS_TMP_ROOT`, `HOS_TMP_DIR`, `CLAUDE_CODE_TMPDIR`, `GH_TOKEN` and `PYTEST_ADDOPTS` must not reach a child. `HOS_NO_CONFIG` is deliberately not set: a consumer's non-interactive install does not set it, and stdin is `/dev/null`.

**`_git_init(target)`**: `git init`, then local `user.email`/`user.name`, then `git commit --allow-empty -m init`, all with `_env`. Running `git init` on `<base>/proj/Worker` creates the directory.

**`_install(installer, target, base)`** runs `["bash", str(installer), "--local", str(target), "--no-pack", "--skip-clis", "--no-pr"]` with `stdin=subprocess.DEVNULL`, `capture_output=True`, `text=True`, `timeout=300`, `env=_env(base)`. It returns the `CompletedProcess`. `--no-pr` makes the in-place path explicit; the fixture has no `origin`, so the PR path is ineligible anyway.

**`_snapshot(target, base)`** returns a dict, captured at one point in time:
- `config_tmp_root_lines`: the lines of `<target>/scripts/framework/config.sh` matching `^\s*(?:export\s+)?HOS_TMP_ROOT=`. Empty list if the file is missing.
- `role_dirs`: for each RoleDir, `None` if `lexists` is false, else `(is_symlink, is_dir, st_mode & 0o777, st_uid, st_dev, st_ino)` from `os.lstat`.
- `registry`: the parsed registry JSON, or `None` if the file is absent.

**`_run_cron_block(target, base, role)`**:
1. Read the **installed** `<target>/bin/hos-cron`. Take the lines from the first line starting with `CRON_BLOCK_START` up to, but not including, the first line starting with `CRON_BLOCK_END`. If either anchor is missing, appears more than once, or the end is not after the start, call `pytest.fail("launcher drift: bin/hos-cron temp-root anchors changed — update TD-2137-S1 §3.1", pytrace=False)`. If the block does not contain `RESOLVE_CALL`, fail the same way.
2. Write `<base>/harness-<role>-<n>.sh` (`n` is a per-call counter). It holds this prelude, the block verbatim, then the epilogue:
   - prelude: `set -euo pipefail`, `_audit() { printf 'AUDIT %s\n' "$*"; }`, `LOG_PREFIX="[smoke-2137]"`, `REPO_ROOT="$1"`, `ROLE="$2"`;
   - epilogue: `printf 'RESULT TMPDIR=%s\n' "${TMPDIR:-}"`, then the same for `CLAUDE_CODE_TMPDIR` and `HOS_TMP_DIR`.
3. Run `bash <harness> <target> <role>` with `_env(base)`, overriding `TMPDIR=<base>/inherited-tmp` (created beforehand, mode 0700). Use `capture_output=True`, `text=True`, `timeout=60`.
4. Return `(returncode, stdout, stderr)`, plus a parsed dict of the `RESULT` lines (empty if none were printed).

`_resolve(target, base, role)` runs `["python3", "-I", str(target / "bootstrap/lib/hos_tmp_root.py"), "resolve", "--repo", str(target), "--role", role, "--create"]` with `_env(base)` and `timeout=60`. This is the exact argv that `bin/hos-human:123` and `run_tests_inner_loop.sh` use.

### 3.3 Fixtures

Each fixture does **all** of its subprocess work once and returns a frozen record (a dataclass or dict). Tests only assert on the record, so they are order-independent and none of them mutates a fixture.

**(architect) Every file-derived fact goes into the record, and each fixture removes its own tree.** Each fixture is a `yield` fixture. After the yield it runs `shutil.rmtree(<base>)`, so the module's footprint does not persist to the session-end budget measurement (`tests/tmp_hygiene.py`, which measures all of basetemp). This matters most when the module runs inside the full `run_tests_release.sh` suite, where other slow tests share the same 50 MiB budget. Because the tree is gone when later tests run, no test may read the filesystem. The record therefore also captures:
- the SHA-256 of the installed `bootstrap/lib/hos_tmp_root.py` and `bin/hos-cron`, and whether `bin/hos-cron` is executable (F-2, U-4). Tests compare these to `ROOT`'s files, which stay on disk;
- `(target / ".tmp").exists()`, read after the first launcher cycle so a `.tmp` created by the launcher or resolver is seen (F-6);
- the `notes.txt` presence and content at each `negative_run` snapshot (N-1, N-3, N-5);
- `.hos-release` content after each install (F-1, U-1, X-3).

pytest runs post-yield code only when setup succeeded. So wrap the setup in `try`/`except BaseException`: remove `<base>`, then re-raise. A setup failure must still surface as an error, never as a skip.

**`fresh_run`**
1. Create the layout (§3.2) and `_git_init(target)`.
2. `install = _install(INSTALL_SH, target, base)`.
3. `after_install = _snapshot(...)`, taken before any resolver call.
4. `cron = {r: _run_cron_block(target, base, r) for r in ("worker", "overseer")}`.
5. `direct = {r: _resolve(target, base, r) for r in ("human", "local")}`.
6. `final = _snapshot(...)`, plus `marker_exists[RoleDir]`.

**`upgrade_run`**
1. If `git -C ROOT rev-parse --verify --quiet refs/tags/v0.6.0^{commit}` fails, or prints anything other than `V060_COMMIT`, call `pytest.fail("v0.6.0 tag absent or moved in <ROOT> (shallow clone? run: git fetch --tags) — the release smoke gate cannot run without it", pytrace=False)`. **Never skip.**
2. Build the v0.6.0 source in `<base>/src-v060`. Stream `git -C ROOT archive --format=tar v0.6.0` into `tar -x -C <base>/src-v060`, with stdout piped to stdin and **no tar file written** (temp budget). Both exit codes must be 0. Then `_git_init` it, `git add -A` and `git commit -m v0.6.0`.
3. Create the target and `_git_init(target)`. Then `old = _install(<base>/src-v060/bootstrap/hos_install.sh, target, base)`.
4. Write `V060_TAG + "\n"` to `<target>/.hos-release`. This is the shape of a release-installed consumer such as Tutelare. With `--local` the adjacency gate is skipped either way (`hos_install.sh:454`).
5. Inject the PROJECT sentinel into `<target>/.claude/agents/code-reviewer.md`. The file must contain exactly one line `<!-- HOS:PROJECT:START -->` and exactly one later line `<!-- HOS:PROJECT:END -->`; otherwise `pytest.fail`. Replace everything between them with `PROJECT_SENTINEL`. Then record `project_before = <PROJECT region body via regions.parse>` and `core_v060_sha = region_sha(<CORE body>)`.
6. Record `shape`: `old.returncode`, whether `<target>/bootstrap/lib/hos_tmp_root.py` exists, and `config_tmp_root_lines`.
7. `git add -A` and `git commit -m "consumer edits"` in the target. Then `shutil.rmtree(<base>/src-v060)` (temp budget; it is no longer needed).
8. `new = _install(INSTALL_SH, target, base)`, then `after_install = _snapshot(...)`.
9. Record `project_after` and `core_after_sha` from the upgraded `code-reviewer.md`, and `core_source_sha` from `ROOT/.claude/agents/code-reviewer.md`.
10. Run steps 4 to 6 of `fresh_run` (cron block for worker and overseer, direct resolve for human and local, final snapshot).

**`negative_run`**
1. Create the layout. **Before** `_git_init`, create `<base>/proj/.tmp` (mode 0700) and `<base>/proj/.tmp/Worker`. `chmod` Worker explicitly to 0o755 so the result does not depend on umask, and write `notes.txt` (`"consumer notes, not HOS temp\n"`) in it. Record its `st_ino`.
2. `_git_init(target)`, then `install = _install(INSTALL_SH, target, base)`. The return code is recorded, not asserted, by the live tests: S4a changes it to 77.
3. `after_install = _snapshot(...)`.
4. `refusal = _resolve(target, base, "worker")`, then `after_refusal = _snapshot(...)`.
5. `cron_blocked = _run_cron_block(target, base, "worker")`.
6. Parse the remedy from `refusal.stderr` with `re.search(r"python3 (\S+) mark --repo (\S+) --role (\S+) --reviewed", refusal.stderr)`, and record the match groups. If there is no match, record `None`; do not fail in the fixture, because N-2 asserts it. If there is a match, run `["python3", group1, "mark", "--repo", group2, "--role", group3, "--reviewed"]` with `_env(base)` as `remedy`. Then take `after_remedy = _snapshot(...)` and run `cron_after = _run_cron_block(target, base, "worker")`.

**Temp budget:** about 3.5 MB per install (measured), one transient v0.6.0 tree of about 9 MB that is deleted in step 7, and v0.6.0 git objects. Peak use during the module stays well under the 50 MiB session budget (`tests/tmp_hygiene.py:38`). Everything is under pytest's basetemp. The installer's own temp goes to the session `TMPDIR`, so a leak by the installer fails the session's zero-leak check. That is intended.

---

## 4. Live tests (pass on `main` today, and after S4a)

All of these use `@pytest.mark.slow`. "Role dir OK" means:
- `lstat` shows a directory that is not a symlink;
- `st_mode & 0o777 == 0o700` and `st_uid == os.getuid()`;
- `<dir>/.hos-tmp-root` exists.

"Registry OK for R" means:
- the registry file exists, and its own `st_mode & 0o777 == 0o600`;
- the JSON has `version == 1`;
- exactly one entry has `repo == realpath(target)` and `role == R`;
- that entry's `path == realpath(expected_role_dir)`, and its `st_dev` and `st_ino` equal the role dir's `lstat`.

"Cron block clean for role" means, for `(rc, out, err, result)`:
- `rc == 0`;
- `"cycle-tmp-root-"` is not in `out + err`, and `"HOS tmp root unusable"` is not in `out + err`;
- `result["TMPDIR"] == result["CLAUDE_CODE_TMPDIR"] == result["HOS_TMP_DIR"] == str(expected_role_dir(target, ROLES[role]))`;
- that value `!= <base>/inherited-tmp`.

### 4.1 Fresh install (`fresh_run`)

| ID | Assert |
|---|---|
| F-1 | `install.returncode == 0` (message: stdout+stderr tail). `.hos-release` stripped `== LOCAL_RELEASE`. |
| F-2 | Installed `bootstrap/lib/hos_tmp_root.py` and `bin/hos-cron` are byte-identical to `ROOT`'s. `bin/hos-cron` is executable (`os.access X_OK`). |
| F-3 | Parametrized over `worker` and `overseer`: the cron block is clean, and the role dir is OK. |
| F-4 | Parametrized over `human` and `local`: `direct[r].returncode == 0`, `stdout.strip() == str(expected_role_dir)`, `stderr == ""`, and the role dir is OK. |
| F-5 | The `final` registry is OK for all four RoleDirs. |
| F-6 | `not (target / ".tmp").exists()`: no temp root inside the clone. |

### 4.2 Upgrade from v0.6.0 (`upgrade_run`)

| ID | Assert |
|---|---|
| U-0 | Fixture shape: `shape.old_rc == 0`; there is no `bootstrap/lib/hos_tmp_root.py` before the upgrade; `shape.config_tmp_root_lines == []`; and `core_v060_sha != core_source_sha`. If that last precondition fails, the message says to pick another `PROJECT_AGENT`. |
| U-1 | `new.returncode == 0`. `.hos-release` stripped `== LOCAL_RELEASE`, so it is no longer `v0.6.0`. |
| U-2 | `project_after == project_before`, and `PROJECT_SENTINEL` is in `project_after` (PROJECT preserved). |
| U-3 | `core_after_sha == core_source_sha` (CORE refreshed, so the upgrade was not a no-op). |
| U-4 | Installed `bootstrap/lib/hos_tmp_root.py` and `bin/hos-cron` are byte-identical to `ROOT`'s. |
| U-5 | As F-3 (worker, overseer), F-4 (human, local) and F-5, on the upgraded target. |

### 4.3 Negative case (`negative_run`)

| ID | Assert |
|---|---|
| N-1 | The install did not touch the foreign dir. In `after_install`, Worker is a directory, not a symlink, with mode `0o755` and the recorded `st_ino`. `notes.txt` is present with unchanged content. |
| N-2 | `refusal.returncode == 3`. `refusal.stdout == ""`. `refusal.stderr` is exactly one line. It starts with `hos_tmp_root: refusing to adopt or chmod `, and contains `'notes.txt'`. The remedy regex matched, with group1 `== str(target / "bootstrap/lib/hos_tmp_root.py")`, group2 `== str(target)` and group3 `== "worker"`. |
| N-3 | After the refusal: Worker's mode is still `0o755` (refused before any chmod), and `notes.txt` is present. No registry entry has `repo == realpath(target)` and `role == "Worker"`, and the registry may be absent. |
| N-4 | The cron block for worker is loud and does not export the dir. `out` has a line that starts with `AUDIT cycle-tmp-root-fallback ` or `AUDIT cycle-tmp-root-refused ` and contains `--reviewed`. `str(expected_role_dir)` is **not** `result.get("TMPDIR")`. The harness return code is not asserted: S2 may change the launcher from fall-back to refuse. |
| N-5 | The printed remedy works. `remedy.returncode == 0` and `remedy.stdout.strip() == str(expected_role_dir)`. In `after_remedy`, Worker's mode is `0o700`, `notes.txt` is still present, and the registry is OK for `Worker`. `cron_after` is clean for worker. |

---

## 5. Strict expected failures (#2100 S4a) and static tests

### 5.1 S4a expected failures

Each test below carries `@pytest.mark.slow` and `@S4A_PENDING`, and only the asserts listed, so that an unrelated failure cannot hide behind the xfail: `raises=AssertionError` makes any other exception a real failure.

| ID | Fixture | Asserts |
|---|---|---|
| X-1 | `fresh_run.after_install` | `config_tmp_root_lines` has exactly one line, and its value after `=`, with matching quotes stripped, is `../.tmp`. All four `role_dirs` are not `None`, and each is a non-symlink directory with mode `0o700`. The registry has an entry for each RoleDir with `repo == realpath(target)`. |
| X-2 | `upgrade_run.after_install` | The same three asserts as X-1. |
| X-3 | `negative_run` | `install.returncode != 0`. `install.stdout + install.stderr` contains `notes.txt`, `mark --repo` and `--reviewed`. `<target>/.hos-release` does not exist. |

### 5.2 Static tests (inner loop: no `slow` marker)

| ID | Assert |
|---|---|
| T-S1 | Ordering in `ROOT/scripts/framework/cut_release.sh` text: `CUT_STEP_START` occurs exactly once. Its offset is less than the offsets of `hdr "3. Validation gate"`, `if $SKIP_VALIDATION; then` and `hdr "4. Publish`. `CUT_STEP_END` occurs after it. (architect) The step text, from `CUT_STEP_START` up to `CUT_STEP_END`, contains neither `SKIP_VALIDATION` nor `HOS_ALLOW_UNVALIDATED`, nor `ALLOW_DIRTY` or `ALLOW_BRANCH`. No flag may gate step 2b. The prose `--skip-validation` in its comment and `err` line is allowed, because the uppercase token check does not match it. |
| T-S2 | Behaviour of the step, through a harness. Extract the lines from `CUT_STEP_START` up to, but not including, `CUT_STEP_END`, and write a script to `tmp_path`. The prelude defines `ok`/`info`/`warn`/`err`/`hdr` as `printf '%s\n' "$*"`, `set -euo pipefail`, and `DRY_RUN` and `PYBIN` from `$1`/`$2`, then `cd "$3"`. `PYBIN` is a stub script that appends its argv, one argument per line, and `PYTEST_ADDOPTS=${PYTEST_ADDOPTS-<unset>}` to a record file, then exits with `$STUB_RC`. Run it with `PYTEST_ADDOPTS="-m 'not slow'"` in the environment. Four cases: (a) `DRY_RUN=false`, `STUB_RC=0`: rc 0, the output has `smoke test passed`, the recorded argv is exactly `-m pytest -p no:cacheprovider -o addopts= -rfEsxX tests/framework/test_release_install_smoke.py`, `PYTEST_ADDOPTS=<unset>` and (architect) `PYTEST_PLUGINS=<unset>`. The run also sets `PYTEST_PLUGINS=bogus` in the environment, and the stub records it the same way. (b) `STUB_RC=1`: rc 1, and the output has `FAILED (exit 1)` and `does not bypass`. (c) `STUB_RC=5`: rc 1. (d) `DRY_RUN=true`: rc 0, the output has `[dry] would run:` and the module path, and the record file does not exist. |
| T-S3 | This module's own source contains none of `pytest.skip`, `mark.skip`, `skipif`, `importorskip` or (architect) `pytest.xfail(`. A skip in a release gate is a silent bypass, and an imperative xfail is a non-strict one. (architect) `mark.xfail` occurs at most once, in the `S4A_PENDING` definition, and that occurrence carries `strict=True` and `raises=AssertionError`. Build the needles by concatenation (for example `"pytest." + "skip"`), so T-S3 does not match its own source. |
| T-S4 | `ROOT/bin/hos-cron` has exactly one line starting with `CRON_BLOCK_START`, exactly one starting with `CRON_BLOCK_END`, in that order, and the text between them contains `RESOLVE_CALL`. This surfaces launcher drift in the PR that causes it, not at release time. |
| T-S5 | S4a tripwire. It fires on **either** of two independent signals (architect), so S4a cannot slip past it by renaming one artifact or splitting across PRs: (i) `ROOT/bootstrap/lib/hos_tmp_root.py` matches `add_parser\(\s*["']status["']` (S4a's read-only subcommand, TD-2100-S4a §2.1); (ii) `ROOT/bootstrap/hos_install.sh` contains `hos_tmp_root` anywhere (on `2465a65d4` it has no reference; any install-time use of the resolver is S4a's install-registration work, TD-2100-S4a §4). On a hit, call `pytest.fail("#2100 S4a has landed (<which signal>): remove S4A_PENDING from X-1..X-3 and delete this tripwire (TD-2137-S1 §5.4)")`. On `main` today it passes. |
| T-S6 | `ROLES` equals the resolver's `ROLE_DIRS`. |
| T-S7 | Config `addopts` cannot deselect the slow tests (bounce F1). Parse the pytest flags from the step 2b text, so the test cannot drift from the script. Run real `pytest --collect-only -q` on this module through `env -u PYTEST_ADDOPTS -u PYTEST_PLUGINS`, with `-c <tmp ini>` whose `addopts = -m "not slow"`. Assert every `@pytest.mark.slow` test is collected. Negative control: the same flags minus `-o addopts=` deselect every slow test. Collect-only, so it never runs them. Not slow. |

### 5.3 The meaning of the result

On `main` today the module reports every live and static test as passed, and X-1 to X-3 as `xfailed`. pytest exits 0, so step 2b passes.

### 5.4 When #2100 S4a lands

The S4a PR must make these changes in the same PR. T-S5 fails its inner loop until it does.
1. Remove `@S4A_PENDING` from X-1, X-2 and X-3, so they become live asserts.
2. Delete T-S5 and the `S4A_PENDING` constant.
3. Optionally tighten X-3 to S4a's exact code (`== 77`).
If S4a merged without this, step 2b would fail on XPASS(strict). The release still fails closed.

---

## 6. Failure modes

| Failure | Result |
|---|---|
| The installer regresses (non-zero, wrong `.hos-release`, PROJECT body lost, CORE not refreshed) | F-1, U-1, U-2 or U-3 fails. Step 2b exits 1 and there is no tag. |
| The resolver refuses a fresh or upgraded role dir (the #2100 fail-closed hazard) or falls back | F-3/F-4/U-5 fails, with the resolver's stderr in the message. Per the 2026-12-04 ruling, the worker reports the output on #2137 and moves #2137 and #2100 to v0.7.2. |
| `bin/hos-cron`'s temp-root block changes shape | T-S4 fails in the inner loop, and `_run_cron_block` fails at release. |
| The v0.6.0 tag is missing or moved | The `upgrade_run` fixture errors and step 2b exits 1. |
| pytest is missing from `$PYBIN` | Non-zero exit, so step 2b exits 1 with the bootstrap hint. |
| The operator has `PYTEST_ADDOPTS=-m "not slow"`, or repo config sets `addopts = "-m \"not slow\""` | The env var is neutralised by `env -u` (T-S2a); config addopts by `-o addopts=` (T-S7). |
| The installer leaks temp | The session's TMP_HYGIENE check fails the run, and step 2b exits 1. |
| The real trust registry is touched | `tests/registry_guard.py` (`_RegistryIsolation`) fails the session. Every child also gets an explicit per-fixture `HOS_TMP_REGISTRY_FILE`. |
| An ambient `PYTEST_PLUGINS` skips or deselects items (architect) | It is neutralised by `env -u` (T-S2a). |
| S4a lands but its install registration is broken, so X-1 to X-3 keep reporting `xfailed` (architect) | T-S5 fails the S4a PR's inner loop on either signal, which forces the markers off in that PR. The X-tests then run live. |
| **Residual, pre-existing, not widened (architect):** `--allow-dirty` | Step 2b installs from the working tree (`--local`), but step 4 tags the committed `HEAD`. With `--allow-dirty`, the smoke test, and the validation suite in step 3, can test bytes that differ from the tagged ones, including an edited test module or script. This is the same property the validation gate already has. It is the human operator's own flag, and closing it (installing from `git archive HEAD`) is out of scope for this slice. |

---

## 7. Out of scope

- The MCP-policy check after install and upgrade (R-7). It needs the network and a venv.
- Install-time role-dir registration, exit 77 and the `HOS_TMP_ROOT` upgrade write. These are #2100 S4a, pinned here only as strict expected failures.
- Launcher changes (`bin/hos-cron`, `bin/hos-human`), the `cycle-tmp-root-refused` event, and remedy wording (#2100 S2).
- Running a full `bin/hos-cron` cycle (auth, `projects.conf` roles, network).
- `--release <tag>` installs, which download from GitHub, and the version-adjacency gate, which only applies to non-`--local` installs.
- `--pack django` installs. Pack wiring is covered by `test_pack_install.py`.
- Wiring `run_tests_release.sh` (the full suite) into `cut_release.sh`. It has no TMPDIR selection and includes `integration` (network) tests. That is a separate decision.
- The lone-clone default. On `main` a lone-clone consumer resolves `../.tmp`, a shared parent dir; S4a's `install-default` changes this. That is a #2100/#2059 matter, and the fixtures deliberately use the multi-clone layout (R-4).
- Any test of the `human` and `local` roles through their own launchers (`bin/hos-human`, `run_tests_inner_loop.sh`). Only their resolver call, which is identical, is exercised.

---

## 8. Notifications and follow-ups (worker actions, not files in this slice)

- Architect review done (§0.1).
- Comment on #2100 that S4a must apply §5.4 in its own PR, because T-S5 enforces it.
- (architect) Comment on #2137 that the acceptance line "fails on today's `main`" is met as three strict expected failures (X-1 to X-3), not as a red gate, per the 2026-12-04 ruling. Name the three S4a behaviours that v0.7.0 ships without: no role dirs at install, no `HOS_TMP_ROOT` from a non-interactive install, and a dirty role dir that does not fail the install. On `main` that last case surfaces at the first cycle as a loud `cycle-tmp-root-fallback`, asserted by N-4. The human then sees the departure on the issue, not only in this TD.
- Comment on #2197 that the MCP-policy install check is not part of the #2137 gate (R-7), so its acceptance needs its own release-time check.

---

## Human Review Required

RISK: HIGH. This adds a blocking step to the release gate in a protected surface (`scripts/framework/cut_release.sh`), and the step has no bypass.
CONFIDENCE: HIGH on the install, upgrade and resolver facts, which were probed on `2465a65d4` and verified against the source. MEDIUM on the long-term upkeep of the anchor-based harness (Q-3).

- **Q-1 (R-5):** `--skip-validation` does not skip step 2b, and there is no bypass flag. A red smoke test can only be overridden by changing the protected script.
- **Q-2 (R-1):** the S4a-dependent asserts are strict expected failures, so the gate is green on `main` now, as the 2026-12-04 ruling requires. This departs from the issue's literal acceptance ("fails on today's main").
- **Q-3 (R-2):** the "first cycle" is the installed launcher's own temp-root block, extracted by two comment anchors and run with `_audit` stubbed. It is not a full `bin/hos-cron` run.
