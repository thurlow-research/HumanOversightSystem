# TD-2542-S2a-1: Completeness-check infrastructure, S2a-1 half (protected runner, protection, wiring, self-import test, loader, ESC-1 entry)

**Status:** **Approved (architect, round 5 of 5, final), S2a-1: APPROVED_WITH_CONDITIONS** (C-2, C-10 to C-12, C-23, C-24), plus C-25 to C-30, TD-Q-17 = B and the review amendments recorded in §17, whose conditions govern where they differ from the body. **Date:** 2026-12-15. **Author:** technical-design (autonomous worker cycle).
**This is the S2a-1 half of a split design.** It is split from `docs/v0.7.0/TD-2542-S2a-completeness-check.md` at `6798c6ab2` for second-review size (ruling A on #2119); **TD-2542-S2a-2** follows separately. Section numbers are unchanged; S2a-2-only text reads "Deferred to TD-2542-S2a-2".
**Issue:** #2653 (slice S2a of #2542). S2a is delivered as **two code PRs, S2a-1 and S2a-2** (§3, MF-1). **Tree read at:** `c23da16c4` (round 5); the split reads `6798c6ab2`.
**Inputs (binding):** `docs/v0.7.0/ADR-2542-consumer-install-completeness.md` §11 **and §10's 2026-12-15 amendment bullet**, which governs on the points it names. `docs/v0.7.0/REQUIREMENTS-2542-consumer-install-completeness.md` (REQ-2, AC-2). The S2a-bound ledger items on #2636 (N-3) and #2637 (L-1), which ruling A on #2653 made **S2a PR acceptance gates**. The ADR wins over everything else here.
**"The S2 TD"** (ADR §11 scope paragraph, §11.6) is this TD together with TD-2542-S2a-2. TD-2542-S2a-2 owns the grammar and the full fixture catalogue. S2b and S2c add delta sections only.
**Change classification:** additive (see Human Review Required). S2a-1 edits protected surfaces, so it goes through the human-approval gate. The split is the ADR's "any split" (§11.6).
**Line numbers** were verified against `6cd1aca34`; the coder re-anchors on the quoted text.

---

## 1. Scope, non-goals and the choices this TD makes

**In scope (ADR §11.6 S2a row):**
- the protected runner (D4.7);
- the extractor in `tests/framework/install_refs/` (designed in TD-2542-S2a-2);
- the fixture catalogue and every mutation test (D4.7, D4.8, D4.9, N-3, N1/R1, N2, L-1). This TD designs the runner, self-check and loader rows and their mutations; the grammar, N1, N2 and C4 rows are in TD-2542-S2a-2;
- the self-import test;
- CI and inner-loop wiring;
- the ESC-1 entry and the regenerated CODEOWNERS.

**Two PRs (MF-1).** S2a-1 lands the runner, the protection, the wiring, the self-import test and the loader. S2a-2 lands the extractor, the grammar catalogue rows, N1/N2/C4 and the MF-4 to MF-7 default-deny rules. §3 has the file lists, and §13 maps every gate to a half. Neither half ships anything to consumers.

The tests run against fixtures, not the real tree. "Fixtures only" is read as: **no extraction, closure or completeness run over the real declared ship set.** The self-import test still scans the real check directory and the runner, and the D4.9 matcher assertion still reads the real `protected_surfaces.txt`. D4.8 and D4.9 require both.

**Out of scope, owned by later slices:**
- the real-tree closure (D3.4), the partition (D3.3), the `dynamic:` entries file and its measured size (D4.5): S2b;
- the REQ-2 tiers and allowlist, and pinning the real installer's execution set (TD-2542-S2a-2 §9.6): S2c;
- the acceptance-check mechanism (§11.8 item 7, #2637 R2/R3) and L-2: S2b/S2c.

**Choices the ADR delegates to this TD, and what this TD picks:**

| ADR text | Choice | Reason |
|---|---|---|
| D4.7 "an import mode, or a package layout … The TD picks which" (with N-3) | **Package-free layout**: the check directory has no `__init__.py`, and the runner refuses to run if one is present. pytest's default `prepend` import mode is passed explicitly. | `prepend` then adds only the check directory to `sys.path`, so no ancestor `__init__.py` runs (N-3) and siblings still import; `importlib` mode would need a banned loader call. §4.3. |
| §11.8 item 2 "read the file's content from the anchor revision, or refuse unless that path is clean" | **Anchor content**, for the loader, the extractor's real-tree reads (S2b/S2c), and the exemption-3 install source. | No check-then-act window; untracked files do not matter; mode and content are read at one revision. §6.2 (exemption 3: TD-2542-S2a-2 §9). |
| D4.8 region parser; D4.3 `dynamic:` file; §11.8 item 8 / #2636 N1 trust boundary (TD-ESC-1, architect-approved); D3.3/N2 set pins; #2637 C4 containment | Deferred to TD-2542-S2a-2 | These choices bind only S2a-2 code. |

## 2. Verified anchors

| Anchor | Quoted text | Used in |
|---|---|---|
| `scripts/framework/run_tests_inner_loop.sh:145` | `"$PYTHON" -m pytest -m "not slow and not integration" "$@"` | §4.7.2 |
| `scripts/framework/run_tests_inner_loop.sh:133` | `_run_suite() {` | §4.7.2 |
| `scripts/framework/framework_consumer_files.txt:83` | `scripts/framework/run_tests_inner_loop.sh` | §3, TD-ESC-3 |
| `scripts/framework/framework_consumer_files.txt:81` | `scripts/framework/protected_surfaces.txt` | §12 (F16) |
| `scripts/framework/protected_surfaces.txt:27-28` | `bootstrap/**` / `scripts/framework/**` | §6 |
| `scripts/framework/protected_surfaces.txt:40` | `.github/workflows/**` | §4.7.1 |
| `scripts/framework/require_human_approval.py:41` | `def load_globs(path: Path) -> list[str]:` | §6.3 |
| `scripts/framework/require_human_approval.py:53` | `def glob_to_regex(glob: str) -> re.Pattern:` | §6.3 |
| `scripts/framework/require_human_approval.py:79` | `def matched_surfaces(changed: list[str], globs: list[str]) -> list[tuple[str, str]]:` | §6.3, §11.2 |
| `scripts/framework/require_human_approval.py:262` | `if __name__ == "__main__":` | §6.3 (side-effect-free load) |
| `scripts/framework/setup_branch_protection.sh:87` | `HOS_CONTEXTS_FILE="${SCRIPT_DIR}/hos_required_contexts.txt"` | §4.7.1, §15 |
| `tests/framework/test_branch_protection_contexts.py:129` | `_HOS_EFFECTIVE_CONTEXTS = (` | §4.7.1 |
| `.github/workflows/tests.yml:75` | `HOS_SKIP_PROJECT_REQUIREMENTS: "1"` | §4.7.1 (the #1380 reason, reused) |
| `pyproject.toml:16` | `testpaths = ["tests"]` | §5.1 (why check files are not named `test_*`) |
| `tests/__init__.py` exists; `tests/framework/__init__.py` does not | (filesystem) | §4.3 (N-3) |
| `git ls-files -s` at `8deae58db` | 9045 `100644`, 94 `100755`, no `120000` or `160000` | §6.2 (refusing symlinks costs nothing today) |
| `git ls-tree -r -l` at `c23da16c4` | 9141 blobs, 27.2 MiB in total | §6.2 (one `cat-file --batch` read, R-6) |

Anchors used only by S2a-2 text are in TD-2542-S2a-2 §2.

## 3. File lists: S2a-1 (15 files) and S2a-2 (6 files), nothing new shipped (MF-1)

The architect ruled TD-ESC-5 as AMEND: take the split now (§17). The two halves are two PRs, each human-gated, each leaving `main` green on its own. S2a-2 is branched from `main` after S2a-1 merges.

### 3.1 S2a-1: runner, protection, wiring, self-import and loader (15 files)

| # | File | New / edit | Protected by |
|---|---|---|---|
| 1 | `scripts/framework/run_install_refs.py` | new: the protected runner (§4) | `scripts/framework/**` |
| 2 | `tests/framework/install_refs/install_refs.ini` | new: pytest config (`[pytest]`) plus the check policy (`[install_refs]`), with the S2a-1 values of §5.2 | new entry |
| 3 | `tests/framework/install_refs/requirements.txt` | new: hash-pinned pytest and its dependencies (§4.7.1) | new entry |
| 4 | `tests/framework/install_refs/catalogue.toml` | new: the SC and LD rows (§10.6), and the runner (§11.3), SC and LD (§11.4) mutation rows | new entry |
| 5 | `tests/framework/install_refs/_ir_exec.py` | new: git helper, `AnchorTree` (one `cat-file --batch` read), sanctioned loader, protected matcher (with `LD-BASESET`), self-import checker, scratch builder, scratch venv, mutant builder, launch function (exemption 2), all launches bounded (§4.8, §6, §7, §11). **No `run_trusted_install`** | new entry |
| 6 | `tests/framework/install_refs/check_install_refs.py` | new: the self-check, loader, runtime-isolation, required-ID, coverage, requirements-shape (§4.7.1), runner-refusal, runner-interrupt and runner/SC/LD mutation tests | new entry |
| 7 | `.github/workflows/install-refs.yml` | new: the required CI job `install-refs-check` (§4.7.1), with `pip --timeout` (R-7) | `.github/workflows/**` |
| 8 | `scripts/framework/hos_required_contexts.txt` | edit: add `install-refs-check` | `scripts/framework/**` |
| 9 | `tests/framework/test_branch_protection_contexts.py` | edit: pin the new context, and add workflow-shape, `pip --timeout` and inner-loop wiring assertions (§4.7.3) | unprotected |
| 10 | `scripts/framework/protected_surfaces.txt` | edit: add `tests/framework/install_refs/**` (§12) | `scripts/framework/**` |
| 11 | `.github/CODEOWNERS` | regenerate with `gen_codeowners.sh` (§12) | `.github/CODEOWNERS` |
| 12 | `scripts/framework/run_tests_inner_loop.sh` | edit: a guarded runner call after the main suite, under a per-run `$IR_PY` (§4.7.2) | `scripts/framework/**` |
| 13 | `SCRIPTS-INDEX.md` | regenerate: file 1 is a new script under `scripts/` | unprotected |
| 14 | `prompts/scripts/framework/run_install_refs.v2653.md` | new: prompt artifact | unprotected |
| 15 | `tests/framework/test_run_tests_inner_loop.py` | edit: behavioural cases for the `$IR_PY` wiring with a stubbed `$PYTHON`, pip and `timeout` (§4.7.3) | unprotected |

S2a-1 carries **no closing keyword** (no `--closes`). #2653 stays open for S2a-2.

### 3.2 S2a-2: extractor, grammar rows, N1/N2/C4 and the default-deny rules (6 files)

Designed in TD-2542-S2a-2. **Carry-over:** TD-2542-S2a-2 must carry conditions C-18 to C-22 verbatim from TD-2542-S2a §17 at `6798c6ab2`, together with C-27's §11.1 payload change, the §11.1 marker-directory rule (review round 2, E), the §11.1 helper-only copy and `floor_ci` rule (final second review) and C-28 (§6.2 non-regular entries), so that none is orphaned. S2a-2 adds `_ir_core.py` (the pure extractor) and edits `install_refs.ini`, `catalogue.toml`, `_ir_exec.py` (`run_trusted_install`, N1) and `check_install_refs.py`, all under `tests/framework/install_refs/**`, plus one unprotected prompt artifact; per-file detail in TD-2542-S2a-2 §3.

S2a-2 adds no file under `scripts/`, so `SCRIPTS-INDEX.md` does not change. Its PR may close #2653 and #2590 (`--closes 2653`, and #2590 by hand with a comment linking its rows if `submit_pr.sh` takes one `--closes`). It must not close #2636 or #2637, which keep their S2b/S2c items (§15).

### 3.3 What reaches consumers, and the holds

**What reaches consumers.** No new file ships in either half. `framework_consumer_files.txt` and `hos_install.sh` are unchanged. S2a-1 changes the text of three files that already ship, none of them in behaviour on a consumer:
- `protected_surfaces.txt`: one entry for a directory consumers never have (ADR F16 and D5.3 already accept this);
- `CODEOWNERS`: regenerated (copied at `hos_install.sh:2247`, a pre-existing copy);
- `run_tests_inner_loop.sh`: its new call is guarded on files consumers do not have (TD-ESC-3, approved).

S2a-2 touches only `tests/framework/install_refs/**` and one prompt artifact. Nothing it changes ships.

**Holds.** #2636, #2637 and #2590 stay open until S2a-2 merges. #2636 and #2637 are `blocked_by` #2653 and carry `needs-human`. Both stay that way until S2a-2 merges and closes #2653 (S6, G-8).

**Dependency inside S2a-1.** S2a-1 has no extractor, so nothing in it imports `_ir_core`. The fixture `Tree` protocol and `FixtureTree` live in `_ir_core.py` (S2a-2). `AnchorTree` lives in `_ir_exec.py` (S2a-1). `_ir_core` never imports `_ir_exec`. Where the extractor needs the protected-glob matcher (TD-2542-S2a-2 §8.6), the caller passes `_ir_exec.glob_to_regex` in, so `_ir_core` stays pure.

## 4. The protected runner (D4.7): `scripts/framework/run_install_refs.py`

Stdlib only. Its module docstring's first line is its SCRIPTS-INDEX description: `Run the protected install-completeness check (tests/framework/install_refs) in an isolated pytest.`

### 4.1 Invocation and exit codes

- **Invocation, everywhere:** `<interpreter> -I -B scripts/framework/run_install_refs.py --mode {inner|ci|slow}`. Condition C-10 (§17, round-5 rulings) adds `ci`, the required job's mode, with per-mode markers, floors and timeouts. It governs this section, §4.4, §4.7 and §5.2. The only option is `--mode`, which is required. There is no option, environment variable or file that disables a defence (L-1).
- **Exit codes:**
  - `0`: pass.
  - `1`: the tests ran and failed, or the result check (§4.5) failed.
  - `2`: usage error.
  - `3`: refusal, meaning a trust, layout or policy precondition failed before pytest started. **(R-3)** That includes every exception raised in steps 1 to 7, and every exception the step-8 launch raises before pytest runs. The runner never exits through an uncaught traceback.
  - `4` **(R-1)**: timeout. pytest exceeded `timeout_s_<mode>` (C-10 (d)), and its process group was killed (§4.8). This is distinct from `1`, so that a hang is never read as a test result.
- **Output contract.** The mutation tests match these strings exactly.
  - Every refusal prints exactly one line on stderr, `install-refs: REFUSED [<defence-id>] <reason>: <path-or-value>`.
  - **Refusal IDs for internal errors (R-3).** Each step's exceptions map to that step's ID:
    - `GitError` from any `_git` call (non-zero exit, timeout, `OSError`) in steps 3 and 6 gives `[D-GIT]`;
    - `configparser.Error`, `ValueError` or `UnicodeDecodeError` in step 5 gives `[D-POLICY]`;
    - `OSError` in steps 2 and 4 gives `[D-LAYOUT]`, and in step 7 gives `[D-TMP]`, as does step 7's refusal of an unset, empty or non-absolute `TMPDIR`;
    - an `OSError` from the step-8 `Popen` gives `[D-LAUNCH]`.
    - Anything else raised in steps 1 to 8 gives `[D-INTERNAL] <exception class>: <message>`.
    - In every case the reason is the exception class and its message on one line, with no traceback. These IDs are refusal labels, like `D-SELF`, not tagged defences. They are covered by the intact-only `test_runner_internal_errors_refuse` (§11.3).
  - A timeout prints exactly one stderr line, `install-refs: TIMEOUT pytest timeout_s_<mode>=<n>` (C-10 (d)), and exits 4. `junit.xml` is not read.
  - **Collected node IDs (MF-2).** Whenever `junit.xml` was parsed (pass or result failure), the runner prints one stdout line per `testcase`, sorted by node ID: `install-refs: TEST <node-id> <outcome>`, where outcome is `passed`, `failed`, `error` or `skipped`. The node ID is rebuilt from the xunit2 `testcase` as `<classname with "." replaced by "/">.py::<name>`, for example `check_install_refs.py::test_mutation[M-N1-PR]`. Check tests are module-level functions, so this matches pytest's own node ID. If it does not match, a required ID reads as missing and the run fails closed (§4.5).
  - A pass then prints `install-refs: PASS mode=<m> tests=<n> floor=<f> required=<r> wall_s=<seconds, 1 decimal> anchor=<9-char sha>`. `wall_s` is the runner's own wall time from start to this line, by `time.monotonic()` (S5).
  - A result failure prints `install-refs: FAIL [D-FLOOR] <reason> (tests=<n> floor=<f> failures=<a> errors=<b> skipped=<c> missing_required=<k>)`. The reason is one of `rc`, `junit`, `count`, `floor`, `outcome` or `required`. A timeout is the exit-4 `TIMEOUT` line instead (R-1).
  - These lines go to the `install-refs-check` job log in CI. That log is the evidence the §13 gates cite.

Steps, in order:
1. **Self-isolation.** Refuse `[D-SELF]` unless `sys.flags.isolated == 1` and `sys.flags.dont_write_bytecode == 1`. The runner has to be started with `-I -B` itself, so that no `PYTHON*` variable and no cwd entry affects the runner's own imports. D-SELF is not a tagged defence: a mutant cannot remove it usefully, because the harness always starts the scratch runner isolated. It is covered by the intact-only test `test_d_self_refuses_unisolated` (S1, §11.3).
2. **Paths.** `repo = realpath(Path(__file__).parents[2])`, and `checkdir = repo/tests/framework/install_refs`. Refuse `[D-LAYOUT]` if `checkdir`, or the runner file itself, is a symlink or is not a regular directory or file.
3. **Anchor.** `anchor = git rev-parse --verify HEAD^{commit}` through the runner's `_git` helper (§6.1). In CI this is the PR merge commit that `actions/checkout` produces.
4. **Layout** `[D-LAYOUT]` (§4.3).
5. **Policy.** Read `checkdir/install_refs.ini` with `configparser.ConfigParser(interpolation=None)`, section `[install_refs]`. `floor_<mode>`, `timeout_s`, `timeout_s_git` and `kill_wait_s` must each be an int ≥ 1 (R-1). `required_ids` must be a non-empty list of distinct node IDs, each matching `^check_[a-z0-9_]+\.py::test_[A-Za-z0-9_]+(\[[A-Za-z0-9_.-]+\])?$`, and `mutation_functions` (C-10 (c)) a list of distinct names, each matching `^test_[A-Za-z0-9_]+$`. The runner then computes the mode's **effective required set** (C-10 (c)): in `inner` mode, `required_ids` minus every entry whose function name is in `mutation_functions`; in `ci` and `slow` mode, all of `required_ids`. It requires `1 ≤ len(effective set) ≤ floor_<mode>`, and §4.5 uses that set. `trusted_venv_prefix` must equal `scripts/oversight/.venv` (C-28). Refuse `[D-POLICY]` on a missing key or a malformed value. (C-10 (d): `timeout_s` is `timeout_s_<mode>`; the marker is `marker_<mode>`.)
6. **Interpreter trust** `[D-INTERP]` (§4.2). It follows policy because it reads `trusted_venv_prefix`.
7. **Temp root.** `tempfile.mkdtemp(prefix="hos-ir-", dir=os.environ["TMPDIR"])` under the runner process's own `TMPDIR` (the inner loop exports one, per the CLAUDE.md temp rules), at mode 0700. `dir=` is passed explicitly, because `tempfile` would otherwise fall back silently to another directory. A `TMPDIR` that is unset, empty or not an absolute path (`os.path.isabs`; `dir=""` would be cwd-relative) is `REFUSED [D-TMP]` before `mkdtemp`, as is a missing one (R-3). It holds subdirectories `pyc/`, `home/` and `tmp/`, and `junit.xml`. It is removed in a `finally` block.
8. **Launch** (exemption 1, §4.4). This is the runner's only interpreter start. It is a bounded launch (§4.8) with `timeout_s_<mode>` (C-10 (d)). A `timeout` or `signal` outcome exits 4 or 1 respectively, before step 9 (a signal is `FAIL [D-FLOOR] rc`).
9. **Result check** `[D-FLOOR]` (§4.5).

Step 3 calls git before step 5 reads the policy, so that call uses the runner's bootstrap bounds, `_BOOT_TIMEOUT_S_GIT = 60` and `_BOOT_KILL_WAIT_S = 10`. These are the only timeout values in the runner that do not come from policy. They are not defences, because they only bound a hang. After step 5 the runner uses the policy values (step 6's `ls-tree`/`ls-files` use `timeout_s_git`). `_git` takes its timeout as a parameter, so `SC-TIMEOUT`'s shape check (§7.1) applies inside `_git` regardless of which value the caller passes.

### 4.2 Interpreter trust (`D-INTERP`)

The runner resolves the interpreter itself. It is `sys.executable`, the absolute path of the interpreter that is running the runner. It is never looked up through `PATH`. The caller chooses it by choosing which interpreter starts the runner: CI uses an absolute path, and the inner loop uses `$PYTHON`. The check:
- The candidates are `sys.executable`, `realpath(sys.executable)`, `sys.prefix`, `sys.base_prefix`, `sys.exec_prefix`, and `sysconfig.get_paths()` keys `stdlib`, `platstdlib`, `purelib` and `platlib`, each realpath'd.
- A candidate **outside** `realpath(repo)` is accepted.
- A candidate **inside** the repo is accepted only if it lies under `repo/<trusted_venv_prefix>`, where the prefix is pinned in policy as `scripts/oversight/.venv`, **and** both `git ls-tree -r --name-only <anchor> -- <prefix>` and `git ls-files -- <prefix>` print nothing. Any other in-tree location is refused. This is stricter than D4.7's "an untracked venv path".
- `sys.executable` is **launched as given**, not realpath'd. A venv's `bin/python` is a symlink, and resolving it would drop the venv.
- **Version.** First in `_check_interpreter`: refuse `[D-INTERP] interpreter older than 3.11 (check code needs tomllib): <major.minor>` when `sys.version_info < (3, 11)`. The runner imports no 3.11-only module (only check-directory files import `tomllib`) and uses 3.10-compatible syntax, so a 3.10 interpreter reaches this line. CI pins 3.12 (§4.7.1); locally the `version` step (§4.7.2) skips first. No mutation row: CI has no 3.10 interpreter.
- **No `.pth` file (condition C-25, Codex second review item 2, CWE-427; fail-closed).** A `*.pth` file in a site-packages directory is processed by `site` at interpreter start, and an `import` line in it runs arbitrary code in the pytest process before any check test runs. `-I` does not stop this; only `-S` does.
  - **Rule.** The scanned set (C-26) is `sysconfig.get_paths()` `purelib` and `platlib`, plus every `sys.path` entry of the runner that is an existing directory named `site-packages` or `dist-packages` (this catches a base interpreter's site dirs that `sysconfig` omits, for example Debian's `/usr/lib/python3/dist-packages`), each realpath'd and de-duplicated. List each directory's entries (`os.scandir`, no recursion). If any entry name ends in `.pth` (case-sensitive), or its text before the first `.` is `sitecustomize` or `usercustomize` (C-26: `site` imports these from site-packages under `-I`, on any build without a stdlib `sitecustomize`, which includes `actions/setup-python`), refuse `[D-INTERP] startup hook in interpreter site-packages: <path>`, naming the first offending path of the union over all scanned directories, sorted as full-path strings, exit 3. It runs in step 6, before the launch. A directory that cannot be listed (an `OSError` other than "does not exist") is refused `[D-INTERP] unreadable site-packages directory (<error class>): <path>`. There is no allowlist of `.pth` names, and no option, variable or policy key that skips the rule.
  - **Placement.** It is part of `_check_interpreter(...)`, so it sits behind the existing `D-INTERP` tag (§4.6). `defence_tags` is unchanged, and so is `stdlib_extra`: `sysconfig` and `os` are already in `stdlib_common`, and `site` stays refused by `SC-IMPORT` (§7.1).
  - **Why refusal, not `-S`.** Under `-I -S` pytest (in site-packages) cannot import.
  - **Consequence for CI.** The CI venv is created fresh from a hash-pinned, binary-only, `--no-deps` requirements file (§4.7.1 step 3). CPython 3.12's `venv` installs no setuptools, so no `distutils-precedence.pth` appears. The coder confirms in the S2a-1 PR body that the provisioned venv holds no `.pth` file.
  - **Consequence for the local inner loop (TD-Q-17 = B, §17).** The oversight venv holds `a1_coverage.pth`, so the inner loop never starts the runner with `$PYTHON`; it provisions a `.pth`-free interpreter from the CI requirements (§4.7.2).
  - **Test.** Runner mutation row M-R7, and the intact-only `test_d_interp_refuses_site_hook` (§11.3).
  - **Residual:** §17, item 2 after C-25 (the runner process itself).

### 4.3 Layout and import mode (`D-LAYOUT`, N-3)

- Walk `checkdir` with `os.walk(followlinks=False)`. Refuse if any entry at any depth is named `__init__.py`, or is a symlink. Report the first offending path, sorted. This precedes pytest; `SC-PRESENT` runs after collection (§17, CWE-829 checkout writer).
- pytest gets `--import-mode=prepend` explicitly. A test file in a directory with no `__init__.py` gets that directory as its import base. So `sys.path` gains exactly `checkdir`, and pytest never looks at `tests/framework/__init__.py` or `tests/__init__.py`. N-3's hostile initialisers are therefore never executed (§11.3 M-N3a/b).
- Check-module names must not collide with a stdlib or allowlisted third-party name, because `checkdir` sits at `sys.path[0]`. The self-import test enforces this (SC-NAMECLASH, §7).
- `install_refs.ini` `[pytest]` must not set `pythonpath`, `addopts`, `testpaths`, `rootdir`, `confcutdir` or `norecursedirs`. Its key set is pinned in §5.2 and checked by the self-import test.

### 4.4 Launch (exemption 1): config, plugin and environment isolation

The argv has **one list element per line**, and each defence-bearing line ends with its tag comment. §11 depends on this layout.

```
argv = [
    sys.executable,
    "-I",                                     # IR-DEFENCE: D-ISO
    "-B",
    "-X", f"pycache_prefix={tmp}/pyc",        # IR-DEFENCE: D-PYC
    "-m", "pytest",
    "-c", str(checkdir / "install_refs.ini"), # IR-DEFENCE: D-CFG
    "--rootdir", str(checkdir),               # IR-DEFENCE: D-CFG
    "--noconftest",                           # IR-DEFENCE: D-NOCONF
    "-p", "no:cacheprovider",
    "--import-mode=prepend",
    "--junitxml", f"{tmp}/junit.xml",
    "-m", marker_for_mode,
    "-q",
    str(checkdir),
]
```

- **Environment.** `env = _allowlisted_env(tmp, repo, anchor, mode)  # IR-DEFENCE: D-ENV` is built from an empty dict. Nothing is inherited. Its keys are exactly:
  - `PATH=/usr/local/bin:/usr/bin:/bin`
  - `HOME=<tmp>/home`
  - `TMPDIR=<tmp>/tmp`
  - `LANG=C.UTF-8` and `LC_ALL=C.UTF-8`
  - `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, on its own line tagged `# IR-DEFENCE: D-AUTOLOAD`
  - `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_TERMINAL_PROMPT=0` and **`GIT_NO_REPLACE_OBJECTS=1`** (F5, round 5: no `refs/replace/*` object can substitute the content git returns for an anchor blob)
  - `HOS_IR_REPO=<repo>`, `HOS_IR_ANCHOR=<anchor>`, `HOS_IR_MODE=<mode>` and `HOS_IR_PYTHON=<sys.executable>`
- **Process.** `cwd=repo`. `-I` keeps cwd off `sys.path`, so m1 tests `-I` and nothing else (§11.3). `stdin=DEVNULL`. It is a **bounded launch** (§4.8) with `timeout=timeout_s_<mode>` from policy (C-10 (d): 180 inner, 900 ci and slow). On a timeout the whole process group is killed and the runner exits 4 with its `TIMEOUT` line (§4.1).
- **Markers (C-10 (b), (c)).** `marker_inner = not slow and not mutation`, `marker_ci = not slow`, and `marker_slow` empty (no `-m`), all pinned in policy; each mode's floor is exact. In S2a no test is `slow`, so `floor_ci` equals `floor_slow`, and `floor_inner` is lower by the `mutation`-marked tests. S2c raises `floor_slow`.
- **No cache provider, no `-B` case.** `-p no:cacheprovider` and `-B` have no paired mutation case, because neither stops a plant from running. The runtime test (§7.4) asserts both are in effect.

### 4.5 Result check and collected-count floor (`D-FLOOR`, M5)

`_check_counts(rc, junit, floor, effective_required)  # IR-DEFENCE: D-FLOOR`:
- `rc` must be 0. pytest's exit 5 ("no tests collected") fails.
- `junit.xml` must exist and be a regular file. Parse it with `xml.etree.ElementTree`. Accept a `testsuites` root with child `testsuite` elements, or a single `testsuite` root.
- Sum `tests`, `failures`, `errors` and `skipped` over the suites. Count the `testcase` elements, and rebuild each node ID (§4.1).
- **Exact floor (MF-2).** Require `tests == testcase count == floor`. More tests than the floor fails, as fewer does. Deselection lowers `tests`, and an unpinned extra test raises it, so both fail.
- Require `failures == errors == skipped == 0`, and that no `testcase` has a `failure`, `error` or `skipped` child. JUnit reports xfail as skipped, so an xfail fails too.
- **Required IDs (MF-2).** Every entry of `effective_required` (§4.1 step 5's effective set, not raw `required_ids`) must appear among the rebuilt node IDs exactly once, with outcome `passed`. Otherwise fail with reason `required`, and name each missing ID on its own `install-refs: MISSING <node-id>` line before the FAIL line.
- The node-ID lines of §4.1 are printed before any FAIL or PASS line.

The floor and `required_ids` live in the protected check directory (`install_refs.ini`), which D4.7 permits. They cannot be runner constants: scratch copies of the intact runner have to read the scratch check directory's own values (§11.1). In each half, `floor_inner`, `floor_ci` and `floor_slow` (C-10 (c)) each equal the **exact** number of tests that mode collects, which the coder measures at build. S2a-2 raises them in its own PR. `required_ids` is the list §5.2 defines.

**Why both a runner check and a test.** The runner check cannot be deselected, because it runs outside pytest. `test_required_ids_collected` (§7.3) checks the same list from inside the session, against pytest's own `item.nodeid`. That catches a node-ID rebuild that silently drifts from pytest's format, which would otherwise show only as a confusing `required` failure.

### 4.6 Defence tags and the sentinel hook

- Each defence ID appears on the tagged lines listed below, and nowhere else. The pinned counts are in `install_refs.ini` `defence_tags`, and the self-import test checks them (§7.3):

  | ID | Lines |
  |---|---|
  | `D-ISO` | 1 |
  | `D-PYC` | 1 |
  | `D-CFG` | 2 |
  | `D-NOCONF` | 1 |
  | `D-ENV` | 1 |
  | `D-AUTOLOAD` | 1 |
  | `D-LAYOUT` | 1, the `_refuse_pkg_init(...)` call |
  | `D-INTERP` | 1, the `_check_interpreter(...)` call |
  | `D-FLOOR` | 1, the `_check_counts(...)` call |

- `main()` contains, as its first statement, exactly one line `pass  # IR-SENTINEL-HOOK`. The mutation harness replaces it in a mutant copy (§11.1). The production runner never prints a sentinel.

### 4.7 Wiring

#### 4.7.1 Required CI job (authoritative)

New `.github/workflows/install-refs.yml`:
- **Triggers and job.**
  - `on: pull_request: branches: [main, "release/v*"]`, mirroring `tests.yml`. There is no `paths`, `paths-ignore` or `push` filter.
  - `permissions: contents: read`.
  - **No `concurrency:` key** at workflow or job level (CWE-639: another PR's workflow could join a PR-number group and cancel this required check; residual in §17).
  - One job, id and `name:` both `install-refs-check`, on `ubuntu-latest`, with `timeout-minutes: 20`.
  - There is no `if:` and no `continue-on-error` on the job or on any step.
- **Steps:**
  1. `actions/checkout`, pinned **by full commit SHA** (the coder resolves the current `v4` commit and adds a `# v4` comment), with `fetch-depth: 0` (S2c needs the history) and `persist-credentials: false` (no token in `.git/config`, which check code reads through git).
  2. `actions/setup-python`, pinned by full commit SHA, with `python-version: "3.12"` and an `id`.
  3. **Provision outside the checkout.** `"<setup-python output python-path>" -I -m venv "$RUNNER_TEMP/ir-venv"`, then `"$RUNNER_TEMP/ir-venv/bin/python" -I -m pip install --isolated --no-input --timeout 60 --retries 2 --require-hashes --no-deps --only-binary=:all: -r tests/framework/install_refs/requirements.txt` (R-7: `--timeout 60` bounds each network read, so a stalled index fails the step instead of consuming the 20-minute job). It never uses `scripts/oversight/requirements.txt` or `ensure_venv.sh` (the #1380 reason that `tests.yml:75` records).
  4. `"$RUNNER_TEMP/ir-venv/bin/python" -I -B scripts/framework/run_install_refs.py --mode ci` (C-10 (a)), with step-level `env: TMPDIR: ${{ runner.temp }}`. The runner refuses an unset, empty or non-absolute `TMPDIR` (§4.1 step 7), and the hosted runner does not reliably export one.
- **`requirements.txt`** pins pytest and every dependency it installs, each as `==<version>` with all `--hash=sha256:` lines. The coder generates them with `pip download` plus `pip hash`, or with `pip-compile --generate-hashes`, then delete every comment and blank line (§4.7.2's R/H grammar). Use the pytest version in the oversight venv at build time (9.1.1 when this TD was written) if it supports CPython 3.12. Record the version in the PR body. The pins list pytest's dependency closure for CPython 3.10+ unconditionally (so `exceptiongroup` and `tomli` too), as pure wheels with no markers, so the file does not depend on the provisioning interpreter. The check itself needs 3.11+ (`tomllib`, §4.2); no check file imports `tomli`. The third-party import allowlist (§7.2) is `pytest` only.
- **Requirements shape (CWE-494/CWE-829).** `--isolated` does not ignore option lines inside the file, and `--require-hashes` accepts any URL whose bytes match the PR's hash. So `test_requirements_txt_shape` (protected, in `check_install_refs.py`, not `mutation`-marked, so it runs in step 4 of the CI job and in every runner mode) reads the file's anchor bytes through `anchor_tree` and asserts §4.7.2's local rules (non-empty, the byte range, every physical line fully matching R or H); then, after joining `\`-newline continuations, every logical line fully matches `[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!_-]+( +--hash=sha256:[0-9a-f]{64})+` (this checks line order); and names are distinct after PEP 503 normalisation. pip then resolves only from its default index. A bad file still reaches step 3's pip, but the test turns the context red on the same run. The file is under `tests/framework/install_refs/**`, which §12 adds to `protected_surfaces.txt` (so CODEOWNERS): every change to it needs the human approval that is the control for the CWE-829 residual (§17).
- **Context registration.** Append `install-refs-check` to `scripts/framework/hos_required_contexts.txt`, with a comment block in the file's existing style naming #2653 and ADR-2542 D4.7. Append it last to `_HOS_EFFECTIVE_CONTEXTS` (`test_branch_protection_contexts.py:129`). The existing tests then prove that a job produces it and that it is HOS-only.

#### 4.7.2 Inner loop (advisory)

In `_run_suite` (`run_tests_inner_loop.sh:133`), replace the final line (`:145`, quoted in §2) with:
- run the main suite as today, capturing its status: `"$PYTHON" -m pytest -m "not slow and not integration" "$@" || _rc=$?`, with `local _rc=0 _rc_ir=0` declared first;
- then, **only if** `[[ -f "$REPO_ROOT/scripts/framework/run_install_refs.py" && -d "$REPO_ROOT/tests/framework/install_refs" ]]` (and `TMPDIR` is set and non-empty, `-n "${TMPDIR:-}"`, condition C-11, §17), run `TMPDIR="$_ir_base" "$IR_PY" -I -B "$REPO_ROOT/scripts/framework/run_install_refs.py" --mode inner || _rc_ir=$?`. Otherwise print `  → install-refs check: not present in this repo (skipped)`.
- **`$IR_PY` (TD-Q-17 ruling B as amended; §17).** A fresh check interpreter is provisioned on **every** inner-loop run, with no persistent cache.
  - **Trusted base (CWE-367).** `_select_tmpdir` may keep an inherited `TMPDIR` (its case 3) whose parent another user can write, letting them swap the venv path before launch. So the block sets `_ir_base="$(cd "$TMPDIR" && pwd -P)"` and requires every directory from `/` to `_ir_base` inclusive to be owned by the current uid or by root, not other-writable (`stat -c '%u %g %a'`, octal mask), and group-writable only if all of C-30 hold: (1) its gid equals `id -g`; (2) it equals `id -u` (the user-private-group convention); (3) `getent group <gid>` succeeds and its member field, split on commas and compared exactly, holds no name but `id -un`; (4) `getent passwd` lists no other account whose primary gid (field 4) is that gid. Every directory on that path, group-writable or not, must also (5) carry no extended ACL, access or default (CWE-863: with one, `%a`'s group bits are the ACL mask, so a named-user or named-group entry can grant write while (1) to (4) pass; a default ACL on `_ir_base` would also reach the `mktemp -d` child). The probe is `LC_ALL=C ls -ld -- "$d"` (coreutils, always present beside `stat`; `getfacl` is an optional package): `LC_ALL=C ls --version`'s first line must start `ls (GNU coreutils)` or `ls (uutils coreutils)`, which both mark an access or a default ACL with an 11th mode character `+` (uutils 0.10.0 checked on the operator host, 2026-12-16), and the first output field must fully match `d[-rwxsStT]{9}\.?`. A `+` is untrusted; a `.` (SELinux context, not an ACL; GNU and uutils print `+` instead of `.` when an ACL is present) is accepted; any other 11th character, another `ls`, a failed `ls` and an empty or non-matching field are untrusted. A failed or empty enumeration, and a failed `cd`, `stat`, `id`, `getent` or `ls`, is untrusted, never a `set -e` exit. A sticky bit does not exempt a directory: `/tmp`, and every base under it, fails. Otherwise it prints `  → install-refs check: TMPDIR not a trusted per-user root (<first failing dir>), not run (advisory; CI runs it)` to stderr, provisions nothing, and `_rc_ir` stays 0.
  - **Directory.** `_ir_dir="$(mktemp -d "$_ir_base/hos-ir-venv.XXXXXX")"`, mode 0700, guarded (`|| …`, then `-n "$_ir_dir"`): a failed `mktemp` or empty output is the `mktemp` skip below, never a `set -e` exit. It is removed after the runner returns, and by a chained `EXIT` trap on interruption. `IR_PY="$_ir_dir/venv/bin/python"`. The runner is started as `TMPDIR="$_ir_base" "$IR_PY" …`, so its temp root and `junit.xml` (§4.1 step 7) sit under the same base.
  - **Provisioning under one total deadline (R-C).** One `timeout --kill-after=10 240 bash -c '<fixed script>' _ "$PYTHON" "$_ir_dir" "$REPO_ROOT/tests/framework/install_refs/requirements.txt"`. The fixed script takes paths only as positional arguments and exits on the first failure. It first copies the manifest, `cp -- "$3" "$2/requirements.txt"`, and from then on reads only that private copy, so pip reads the bytes that were validated (CWE-367). The pure-shell shape check (no interpreter) of the copy then requires (CWE-829/CWE-180): the file is non-empty (`-s`); `LC_ALL=C grep -a -q '[^ -~]'` finds nothing, so every byte is 0x20 to 0x7E or LF (no CR, tab, `\v`, `\f`, NUL or non-ASCII byte, so grep and pip's `splitlines` see the same lines and no BOM selects an encoding); and `LC_ALL=C grep -a -v -x -E '<R>|<H>'` finds nothing, where R (a requirement) is `[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!_-]+( --hash=sha256:[0-9a-f]{64})*( \\)?` and H (a hash continuation) is ` +--hash=sha256:[0-9a-f]{64}( \\)?`. So no blank, `#` comment (hence no encoding declaration) or option line, and no `://`, `@`, `;` or `/`, passes. Any failure, including the `cp`, is exit 14. Line order is left to the protected test (§4.7.1). Then `"$1" -I -c 'import sys; sys.exit(sys.version_info < (3, 11))'` (exit 15; §4.2); `"$1" -I -m venv "$2/venv"` (exit 10); `"$2/venv/bin/python" -I -m pip install --isolated --no-input --timeout 60 --retries 2 --require-hashes --no-deps --only-binary=:all: -r "$2/requirements.txt"`, with stderr also written to `"$2/pip.err"` (exit 11); `"$2/venv/bin/python" -I -m pip uninstall --isolated --yes setuptools` (exit 13; before CPython 3.12 `venv` installs setuptools, whose `distutils-precedence.pth` C-25 refuses, so every run would be red); and the smoke probe `"$2/venv/bin/python" -I -c 'import pytest'` (exit 12). Exit 124 or 137 is the deadline; 127 (no `timeout`) is a provisioning failure. pip's own cache may be used: `--require-hashes` verifies every artifact.
  - **Entry points.** `$IR_PY` is only ever run as `-I -m …`, `-I -c …` or `-I -B <runner path>`, never through a venv console script. `$PYTHON` only creates the venv; the check never runs under `$PYTHON`. The block never names `scripts/oversight/requirements.txt` or `ensure_venv.sh`.
  - **Hash mismatch is red, never a skip.** If `pip.err` contains `THESE PACKAGES DO NOT MATCH THE HASHES` or `Hashes are required in --require-hashes mode`, whatever the exit code, print `  ✘ install-refs check: requirements hash mismatch (integrity failure, not a skip)` to stderr and set `_rc_ir=1`. The runner is not started. Exit 14 is red the same way, with `requirements shape` in place of `requirements hash mismatch`.
  - **Any other provisioning failure is the advisory skip.** That covers a failed `mktemp` (nothing provisioned), exit 10 to 13 and 15 without a mismatch line, the deadline and a missing `timeout`. Print `  → install-refs check: check interpreter not provisioned (<step> rc=<n>; network or provisioning failure), not run (advisory; CI runs it)` to stderr, where `<step>` is `mktemp`, `version`, `venv`, `pip`, `uninstall`, `probe` or `deadline`. `_rc_ir` stays 0. This, C-11's unset or empty `TMPDIR` and the untrusted-base line are the **only** skips after the guard.
  - **The runner's exit status is never mapped to 0.** A refusal (exit 3), including a C-25 or C-26 refusal of `$IR_PY`, a failure (1) or a timeout (4) is red.
  - **Cost.** One venv and one cached wheel install per run (G-20). Offline, at most the 240 s deadline, then the skip; no negative cache.
  - **Residual (S-3).** Same-uid code could alter `$_ir_dir` between the probe and the launch; same-uid execution is already an accepted residual (the main suite runs PR code first; §17).
- return `_rc` if it is non-zero, else `_rc_ir`.

Notes on this wiring:
- The main suite's pytest args (`"$@"`) are never passed to the runner.
- Both run, even when the main suite fails.
- The guard is what keeps the change inert for consumers, who receive this script (`framework_consumer_files.txt:83`) but neither guarded file.
- This run is **advisory**. A local pass is not evidence a reviewer may rely on in place of the CI context (D4.7).

#### 4.7.3 Wiring tests (files 9 and 15)

Add to `test_branch_protection_contexts.py`. PyYAML parses the `on:` key as `True`, so read `data.get("on", data.get(True))`.
- `test_install_refs_context_is_produced_by_its_workflow`: `install-refs-check` is in `_hos_only_contexts()` and is produced by `install-refs.yml`.
- `test_install_refs_workflow_always_runs`: `pull_request` has no `paths` or `paths-ignore`. No job or step has `if:` or `continue-on-error`. Neither the workflow nor any job has a `concurrency` key. The trigger branches equal `tests.yml`'s.
- `test_install_refs_workflow_provisioning_is_pinned`: every `uses:` value ends in `@` plus 40 lowercase hex characters. A run step contains `--require-hashes`, `--timeout 60` (R-7) and `tests/framework/install_refs/requirements.txt`. No step mentions `scripts/oversight/requirements.txt` or `ensure_venv.sh`. A step runs exactly `-I -B scripts/framework/run_install_refs.py --mode ci` (C-10 (a)).
- `test_inner_loop_runs_the_protected_runner`: `run_tests_inner_loop.sh` contains exactly one `run_install_refs.py --mode inner` invocation, preceded by `-I -B`. No line passes `install_refs` to pytest. The guard names `TMPDIR` (C-11). (TD-Q-17 B, review round 2: the runner line starts with `TMPDIR="$_ir_base" "$IR_PY"`, never `"$PYTHON"`, and ends `|| _rc_ir=$?`; the guarded block holds `timeout --kill-after=10 240`, `mktemp -d "$_ir_base/hos-ir-venv.`, `pwd -P`, `stat -c '%u %g %a'`, `getent group`, `id -u`, `getent passwd`, `ls -ld --`, `ls (GNU coreutils)`, `ls (uutils coreutils)`, `sys.version_info < (3, 11)`, `--require-hashes`, `--no-deps`, `--only-binary=:all:`, `--isolated`, `--timeout 60`, `uninstall --isolated --yes setuptools`, `-I -c 'import pytest'` and `tests/framework/install_refs/requirements.txt`; the script names `THESE PACKAGES DO NOT MATCH THE HASHES` and `requirements shape`, `cp -- "$3" "$2/requirements.txt"` and the `LC_ALL=C grep -a` shape checks precede `-m venv`, and pip's `-r` names `"$2/requirements.txt"`, never `"$3"`; `_rc_ir=0` is assigned only at its declaration; no `.hos-ir-ready` or `hos-ir-venv-<key>` path appears; the guarded block never names `scripts/oversight/requirements.txt` or `ensure_venv.sh`.)
- The existing `test_run_tests_inner_loop.py` cases run without the runner or check directory present, so they exercise the guard-false path unchanged. They must still pass.
- **Behavioural cases (file 15).** Add `test_ir_py_*` cases to `test_run_tests_inner_loop.py`. They run `_run_suite` on a scratch layout with a stub runner and check directory, a stub `$PYTHON` whose `-I -m venv <d>` writes a stub `<d>/bin/python` (pip, probe and runner behaviour set per case), and a stub `timeout` first on `PATH`; stubs record argv. Each case asserts the status, the stderr line and whether the runner ran:
  - (a) a valid multi-line `\`-continued file, provisioning succeeds and the runner exits 0: status 0, and the runner ran once as `<per-run dir>/venv/bin/python -I -B … --mode inner`;
  - (b) pip fails with no mismatch line: the `pip` skip line, status 0, and the runner did not run;
  - (c) pip's stderr holds the hash-mismatch line: the integrity line, a non-zero status, and the runner did not run;
  - (d) the probe fails: the `probe` skip line, status 0;
  - (e) the stub `timeout` exits 124: the `deadline` skip line, status 0;
  - (f) the runner exits 3, then 1, then 4: the status is non-zero each time, never 0;
  - (g) `TMPDIR` unset, then empty: C-11's line, status 0, and nothing provisioned;
  - (h) after each case, no `hos-ir-venv.*` entry remains under the case's `TMPDIR`;
  - (i) (CWE-829/CWE-180) a requirements file holding `--index-url https://x`, then `a==1 @ https://x`, a valid file with CRLF endings, a `#` comment line, a blank line, and a line with a `\x0b` byte before `--index-url https://x`: each gives the `requirements shape` line, a non-zero status, and neither `$PYTHON` nor pip was called;
  - (j) the stub `$PYTHON`'s version probe exits 1: the `version` skip line, status 0, and no venv or pip call;
  - (k) (CWE-367) the case's `TMPDIR` under a scratch parent of mode 0777, then 1777, then (stubbed) 0775 with a gid not `id -g`, then (C-30; stubbed `id`, `getent`) 0775 with gid `id -g` ≠ `id -u` and an empty member list, then 0775 with gid `id -g` = `id -u` but (3) another name in `getent group`'s member field, then (4) another `getent passwd` account on that primary gid, then (5) a 0775 private-group parent passing (1) to (4) whose stubbed `ls -ld` shows `drwxrwxr-x+` (a named-user ACL), then a stubbed `ls` that exits 1: the untrusted-base line, status 0, `$PYTHON` not called, nothing created; 0775 with gid `id -g` = `id -u`, no other member, no other account on that primary gid and no `+` runs, as does a trusted path whose stubbed `ls -ld` mode ends in `.` (SELinux);
  - (l) a stub `mktemp` exits 1, then exits 0 printing nothing: the `mktemp` skip line, status 0, `$PYTHON` not called.
  **Host independence (umask, UPG, ACLs).** Every case puts stubs for `stat` and `ls` first on `PATH`: `stat` reports each directory above `tmp_path` as `0 0 755` and runs the real `stat` at and below it (`tests.yml` runs pytest under `/tmp`, which fails the rule); `ls --version` prints `ls (GNU coreutils)`, and `ls -ld` prints a mode with no 11th character unless the case sets one. The stub `ls` is first on `PATH` in every case, so the real `ls` is never reached and its absence on a host changes no case. Each case `chmod 0700`s `tmp_path` and every directory it creates under it, its `TMPDIR` included, except a parent whose mode (k) sets. (k)'s 0775 subcases stub `stat`, `id` and `getent` for that parent. So no case depends on host umask, UPG or ACLs, and none takes the advisory skip by accident.
  G-2 cites them.

#### 4.7.4 Release step

S2c adds the `--mode slow` call to the release path. S2a defines the mode only (D4.4: the same runner, not a second entry point).

### 4.8 Bounded launches (R-1, R-3, F5; round 5)

Every `subprocess` call in check code and the runner, at every `launch_sites` and `git_sites` entry, follows one shape. `SC-TIMEOUT` (§7.1) pins it.
- **Start.** `proc = subprocess.Popen(argv, cwd=…, env=…, stdin=…, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)`. `start_new_session=True` puts the child and all its descendants in a new process group whose id is `proc.pid`.
- **Wait.** `out, err = proc.communicate(input=…, timeout=<t>)`. `<t>` comes from policy, under the key the site's pin names (§5.2 `launch_sites`, `git_sites`). The only exception is the runner's bootstrap git bound (§4.1).
- **On `subprocess.TimeoutExpired`:**
  - `os.killpg(proc.pid, signal.SIGKILL)`, ignoring `ProcessLookupError` and `PermissionError`. This kills every descendant, not only the direct child (F5). A grandchild that holds the pipes open can therefore no longer make the second `communicate` hang;
  - then `proc.communicate(timeout=kill_wait_s)`. If that also times out, close the pipes and call `proc.wait(timeout=kill_wait_s)`, and abandon the process if it still has not exited;
  - the outcome is `timeout`.
- **Outcome.** The site returns `Bounded(outcome, rc, stdout, stderr, elapsed_s)`. `outcome` is:
  - `exited` when `rc ≥ 0`;
  - `signal` when `rc < 0`;
  - `timeout` as above, with `rc = None`.

  Callers never treat a `timeout` or `signal` outcome as a test verdict. The runner exits 4 on `timeout` (§4.1). The harness marks the case invalid (§11.2, R-5). The git helper raises `GitError` (§6.1). `run_trusted_install` (S2a-2) reports the outcome in its result (TD-2542-S2a-2 §9.2).
- **Exceptions.** An `OSError` from `Popen` (for example `ENOENT` for a missing binary) propagates to the caller. Each caller maps it as §4.1 (runner), §6.1 (git) and TD-2542-S2a-2 §9.2 step 8 (probe) say.
- **Interrupt (R-F).** `start_new_session=True` takes the child out of the caller's process group, so a SIGTERM or Ctrl-C aimed at the caller would orphan it. So every site wraps the wait in `try`/`finally`. The `finally` block **always** calls `os.killpg(pgid, signal.SIGKILL)`, with `pgid = proc.pid` saved right after `Popen`, ignoring `ProcessLookupError` (ESRCH: the group is empty) and `PermissionError` (EPERM: the emptied group's pid was reused by another uid). It is never conditional on `proc.poll()` (CWE-404): a descendant can hold the pipes after the leader has exited, and Linux does not reuse a pid while its group still has members. Once the group is empty, a same-uid reuse window of microseconds remains (accepted residual). So a `BaseException` (`KeyboardInterrupt`, `SystemExit`) never leaves any group member running. The runner also installs, before step 8, a `SIGTERM` handler that raises `SystemExit(143)`. So a SIGTERM to the runner runs that `finally`, prints no `PASS` line, and exits 143 without a traceback. A SIGKILL to the runner cannot be handled; the job's `timeout-minutes` and the cron wall bound are the backstop (residual). Test: `test_runner_sigterm_kills_pytest_group` (§11.3).
- **Pass-through.** The runner's `_launch_pytest` writes the captured `out` and `err` to its own stdout and stderr unchanged. It does this before any `TEST`, `PASS`, `FAIL` or `TIMEOUT` line, and on a timeout too, so the job log still shows pytest's output.
- `signal` is added to the runner's and `_ir_exec.py`'s `stdlib_extra` for the `SIGKILL` constant (§5.2). `os.killpg` is not a banned attribute (§7.1).

## 5. Check directory and policy

### 5.1 Layout

```
tests/framework/install_refs/
  install_refs.ini        pytest config + [install_refs] policy
  requirements.txt        CI provisioning (hash-pinned)
  catalogue.toml          [[case]] and [[mutation]] rows (sections 10, 11)
  _ir_core.py             extractor (pure)                                   S2a-2
  _ir_exec.py             git, AnchorTree, loader, matcher, self-check,
                          scratch, launch (S2a-1); trusted install (S2a-2)
  check_install_refs.py   all tests
```

- **No `__init__.py`, no `conftest.py`, no subdirectories, and no tracked `__pycache__` or `*.pyc`.** §4.3 enforces the first. The self-import test enforces the rest (SC-PRESENT, SC-PYCACHE).
- **Test files are named `check_*.py`**, and `[pytest] python_files = check_*.py`. The main suite collects `testpaths = ["tests"]` (`pyproject.toml:16`) with the default `test_*.py` pattern, so it never collects or imports a check file (D4.4, "neither calls pytest on those paths directly").

### 5.2 `install_refs.ini`

`[pytest]`. The key set is pinned exactly, and the self-import test fails on any other key:
- `python_files = check_*.py`
- `python_functions = test_*`
- `markers = slow: authoritative tier (S2c)` and `mutation: launches a scratch runner or a trusted install` (C-10 (b))
- `empty_parameter_set_mark = fail_at_collect`, so an empty or missing catalogue fails instead of skipping
- `xfail_strict = true`
- `junit_family = xunit2`
- `consider_namespace_packages = false`

`[install_refs]`. Read by the runner and by `_ir_exec`. Values are space- or newline-separated:

| Key | Value in S2a-1 | Change in S2a-2 |
|---|---|---|
| `floor_inner`, `floor_ci`, `floor_slow`, and `mutation_functions` (C-10 (c)) | the measured exact count of S2a-1's tests (§4.5), per mode | raised to S2a-2's measured exact count, per mode |
| `required_ids` (MF-2, condition C-2) | exactly C-2's three sets (§17), for S2a-1: (1) gate-cited IDs, expanded by the **range rule** below; (2) every non-parametrised test function; (3) every `test_mutation[...]` row. The PR body shows the expansion (G-19). Set 2 includes `test_runner_internal_errors_refuse` (G-21), `test_d_interp_refuses_site_hook` (C-26), `test_runner_sigterm_kills_pytest_group` (R-F) and `test_requirements_txt_shape` (S-1). Set 3 includes `test_mutation[M-R7]` (C-25) | the same three sets for S2a-2: deferred to TD-2542-S2a-2 §5.2 |
| `marker_inner`, `marker_ci`, `marker_slow` (C-10 (c)) | `not slow and not mutation`, `not slow`, and empty | none |
| `timeout_s_inner`, `timeout_s_ci`, `timeout_s_slow` (C-10 (d)) | `180`, `900` and `900` (the runner's pytest launch, §4.4) | none |
| `timeout_s_git` (R-1, R-3, R-6) | `120`: every git call after §4.1 step 5, including the one `cat-file --batch` read (§6.2) | none |
| `timeout_s_job` (R-1) | `300`: each `_launch_one` leg (§11.1) | none |
| `scratch_timeout_s` (R-1) | `240`: what `build_scratch` writes into the scratch ini's three `timeout_s_<mode>` keys (C-10 (d)). The harness errors a case if `scratch_timeout_s + kill_wait_s + 30 > timeout_s_job`, so the scratch runner always times out its own pytest (exit 4) before the harness kills the leg | none |
| `kill_wait_s` (R-1) | `10`: the bounded wait after `killpg` (§4.8) | none |
| `timeout_s_probe`, `timeout_s_install`, `target_third_party`, `noncode_allowlist`, `repo_root_config_forms`, `special_params`, `exec_env_patterns`, `interp_info_options` | absent | added by S2a-2: deferred to TD-2542-S2a-2 §5.2 |
| `trusted_venv_prefix` | `scripts/oversight/.venv` | none |
| `third_party` | `pytest` (check-directory imports, §7.2) | none |
| `stdlib_common` | `__future__ ast collections configparser contextlib dataclasses enum fnmatch functools hashlib io itertools json os os.path pathlib posixpath re shutil stat string sys sysconfig tempfile textwrap time tokenize tomllib typing xml.etree.ElementTree` (`time`: final second review agy 1, for `Bounded.elapsed_s`, the runner's `wall_s` and §11.3's waits) | none |
| `stdlib_extra` (MF-8) | `_ir_exec.py=subprocess,signal,venv,py_compile,concurrent.futures,types` and `run_install_refs.py=subprocess,signal,argparse` (`signal` is round 5, for `SIGKILL`, §4.8). **`importlib.util` is not allowed anywhere** (§11.8 item 1; S2a uses no import machinery). `types` is there for the §6.3 loader's `types.ModuleType` | none (`_ir_core.py` has no entry, so it may import `stdlib_common` only) |
| `tagged_files` (MF-1) | `scripts/framework/run_install_refs.py tests/framework/install_refs/_ir_exec.py` | adds `tests/framework/install_refs/_ir_core.py` |
| `launch_sites` | `run_install_refs.py:_launch_pytest=1@timeout_s_inner,timeout_s_ci,timeout_s_slow` (C-10 (d)), `_ir_exec.py:_launch_one=1@timeout_s_job` (exemption 2). `=<n>` pins the number of `subprocess` calls in that function. `@<key>[,<key>]` (R-1) pins the policy timeout key(s) the site's bounded launch uses (§4.8, `SC-TIMEOUT`) | adds `_ir_exec.py:run_trusted_install=2@timeout_s_probe,timeout_s_install` (exemption 3: the namespace probe and the launch, TD-2542-S2a-2 §9.2) |
| `git_sites` | `run_install_refs.py:_git=1@timeout_s_git` and `_ir_exec.py:git=1@timeout_s_git` | none |
| `loader_sites` | `_ir_exec.py:load_protected` | none |
| `defence_tags` | the §4.6 counts | none |
| `rule_tags` | the `_ir_exec.py` self-check and loader IDs (§8.8, S2a-1 part), each with its count, including the round-5 `SC-ALIAS`, `SC-SUBPROC`, `SC-DUNDER`, `SC-SUBSCRIPT`, `SC-PYTEST`, `SC-TIMEOUT` and `LD-BASESET` | adds the `_ir_core.py` IDs and the N1 IDs: deferred to TD-2542-S2a-2 §5.2 and §8.8 |

**Range rule (CR-5).** A cited range `<F>-<a>` to `<F>-<b>` expands to **every** row ID of family `<F>` that sorts between the two endpoints, inclusive, **lettered rows included**. IDs sort by numeric part, then by letter suffix, with no suffix first. So:
- `SC-01` to `SC-50` is 54 IDs: SC-01 to SC-50, plus SC-03b, SC-12b, SC-14b and SC-14c;
- `M-R1` to `M-R6b` is 18: M-R1, M-R2a to M-R2c, M-R3a to M-R3g, M-R4, M-R5a to M-R5d, M-R6 and M-R6b;
- the S2a-2 family counts (`SH`, `EX`, `PY`, `WH`) are deferred to TD-2542-S2a-2 §5.2.

A wildcard (`M-SC-*`) is every row whose ID has that prefix. G-19's expansion in the PR body lists the expanded IDs, not the range.

`[install_refs.trusted_installer]` is **absent in S2a** (both halves); S2c adds it. Its keys and the `[fixture_policy]` lists are deferred to TD-2542-S2a-2 §5.2.

## 6. Git, the sanctioned loader and the content source (D4.8, §11.8 item 2)

### 6.1 Git helper

`_ir_exec.git(args, *, cwd, env=None, input=None) -> bytes` and the runner's `_git(args, *, cwd, timeout)` have the same shape:
- argv is `["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args]`;
- the env is the D4.7 allowlist (§4.4), which includes `GIT_NO_REPLACE_OBJECTS=1` (F5);
- it is a bounded launch (§4.8) with `timeout_s_git` (R-3). The runner's step 3 uses its bootstrap bound (§4.1);
- it raises `GitError(args[0], outcome, rc, stderr first 2 KiB)` on a non-zero exit, a `timeout` or `signal` outcome, or an `OSError` from `Popen`. It never returns partial output. The runner maps `GitError` to `REFUSED [D-GIT]`, exit 3 (§4.1). In check code, a `GitError` fails the calling test with its message.

Check code uses only plumbing: `rev-parse`, `ls-tree`, `ls-files`, `cat-file`, plus `init`, `add`, `commit`, `tag`, `config --local`, `hash-object`, `update-index` and `commit-tree` (LD-05, LD-09, LD-10) on **scratch** repositories it created. It never calls `status`, `diff`, `show --textconv`, `archive` or anything that runs filters, diff drivers or `core.sshCommand`. Repo-local `.git/config` can still affect a local (advisory) run. That is the C5 interim exposure, which ESC-1's D5.3 residual already accepts. In CI, `persist-credentials: false` and a fresh checkout leave nothing to exploit.

### 6.2 Anchor tree (the content source)

`_ir_exec.anchor_tree(repo, anchor) -> AnchorTree`:
- Run `git ls-tree -r -z --full-tree <anchor>` and parse `mode type sha\tpath`.
- **Non-regular entries.** An entry with mode `120000` (symlink) or `160000` (gitlink), or type other than `blob`, is recorded with its mode, never read. `read(path)` of it, and `materialise` of a tree holding any, raise `AnchorRefused`, so a symlink's target text is never returned as content. Construction does not refuse them, so `SC-MODE` and `LD-MODE` can report them. Any later whole-tree consumer of `paths()` (S2b/S2c) refuses a non-regular mode. None exist at `8deae58db`.
- **Refuse any path that contains a newline or another control character (S2):** any code point below `0x20`, or `0x7f`. The `withheld:` digest (TD-2542-S2a-2 §8.6) joins paths with `\n`, so a path with a newline could make two different match sets hash the same. The `TEST`/`MISSING` lines and drift messages are also line-oriented. The refusal names the path with `repr()`.
- **Blob reads (R-6).** `read(path)` and `materialise` both go through `_read_blobs(shas) -> dict[sha, bytes]`. That is **one** `git cat-file --batch` call through the git helper: `input` is the requested shas, one per line, and the call is bounded by `timeout_s_git`.
  - The output is parsed as records: a header `<sha> <type> <size>\n`, then exactly `<size>` bytes, then `\n`.
  - Refuse `AnchorRefused` if any header is `<sha> missing`, if the type is not `blob`, if a header's sha is not the one requested at that position, if a size is short, or if bytes remain after the last record.
  - The whole tree is 27.2 MiB at `c23da16c4` (§2), so one in-memory read is bounded.
  - `mode(path)` (`None` for a path not listed), `paths()` (every listed entry) and `dirs()` (every proper ancestor directory of a listed entry) are derived from the listing.
- It **never reads the working tree.** The loader (§6.3), the extractor's real-tree runs (S2b/S2c) and the exemption-3 install source (TD-2542-S2a-2 §9) all go through it.
- `materialise(dest)` writes every blob under `dest` (`os.open` with `O_CREAT|O_EXCL|O_NOFOLLOW`, mode 0644, or 0755 for `100755`). `dest` must be a fresh empty directory outside the repo. It makes one `_read_blobs` call for the whole listing.

### 6.3 Sanctioned loader: `_ir_exec.load_protected(relpath) -> module`

This is the only function in check code that compiles or executes repo code (`loader_sites`). Steps, refusing with `LoaderRefused(<rule>, relpath)` at the first failure:
1. **`LD-NORM`.** Reject an absolute `relpath`. Compute `realpath(repo/relpath)`, and require it to be inside `realpath(repo)`. Then `rel = relpath(resolved, repo)`. Only `rel` is used from here on. `scripts/framework/../oversight/x.py` becomes `scripts/oversight/x.py` before matching. Steps 3 and 4 always look up `posixpath.normpath(rel)` (equal to `rel` when intact), so the one `IR-RULE` enable line toggles the mutant. **Disabled (mutant, agy 5):** step 2 matches the raw `relpath`, and steps 3 and 4 look up `posixpath.normpath(relpath)`, so the mutant shows the glob-bypass bug (M-LD-NORM `loaded`), not an anchor miss.
2. **`LD-MATCH`.** `rel` must match a glob in the **trusted glob set**, using the check's own matcher. **`LD-BASESET` (F5)** defines that set, through `_ir_exec.trusted_globs(repo, anchor) -> (globs, anchor_only)`:
   - Read the anchor's `scripts/framework/protected_surfaces.txt` through `anchor_tree`.
   - If the anchor commit has exactly two parents (the PR merge commit that CI checks out, §4.7.1), also read the file at the **first parent** (the base branch). The trusted set is then the globs present in **both** files. A glob present only at the anchor goes into `anchor_only`.
   - Any other anchor (one parent: a local run or a scratch repo) uses the anchor's globs as they are, and `anchor_only` is empty. The check is optional in exactly this sense.
   - A path whose only matching globs are in `anchor_only` is refused as `LoaderRefused("LD-BASESET", rel)`. Otherwise an unmatched path is `LD-MATCH`.
   - **Why this direction.** A glob the PR adds widens what the check trusts: a newly "protected" file would load, or would run unpinned in the closure (TD-2542-S2a-2 §9.2 step 5, §9.3). A glob the PR removes only narrows it, which fails closed. So the base must cover every glob the check uses, which is the merge-base superset condition. The added line is human-gated, but a reviewer reads "more protection" as safe, and here it is not.
   - The same trusted set is used by TD-2542-S2a-2 §9.2 step 5 and §9.3's "protected" test (S2a-2). The D4.9 matcher assertion (§11.2) keeps using the anchor's own globs, because it asserts what the **PR's** gate will require. `_ir_exec.glob_to_regex` and `_ir_exec.matched` are a line-for-line reimplementation of `require_human_approval.py:53-76` and `:79-91` (`return hits`). They are reimplemented because loading the protected original requires the matcher first.
3. **`LD-MODE`.** `rel` must be a listed entry with anchor mode `100644` or `100755`. A listed non-regular entry, or a path in `anchor_tree.dirs()` (LD-08), is refused `LD-MODE`. Any other unlisted path is absent at the anchor, refused `LD-ANCHOR`.
4. **`LD-ANCHOR`.** The source is `anchor_tree.read(rel)`. The working-tree bytes are never read. An `AnchorRefused` from `read` (a non-regular or unlisted entry, reached only when `LD-MODE` is disabled) is `LoaderRefused("LD-ANCHOR", rel)`.
5. **Private load.**
   - Create `types.ModuleType("_ir_loaded_" + sha256(rel)[:12])` with `__file__ = str(repo/rel)`. `types` is in `_ir_exec.py`'s `stdlib_extra` for this line (MF-8). No `importlib` name is used here or anywhere else in check code.
   - Then `exec(compile(src, f"<anchor>:{rel}", "exec"), module.__dict__)`.
   - The module is not inserted into `sys.modules`, so no ancestor package is imported.
   - `compile` and `exec` are allowed **only** here (`loader_sites`).
   - Loaded code's own imports must be stdlib. For `require_human_approval.py` they are: `argparse`, `json`, `os`, `re`, `subprocess`, `sys`, `pathlib`.

`test_anchor_tree_refusals` (S2a-1) builds scratch repos with a symlink, a gitlink, a path containing `\n` and a path containing `\x01`. It asserts that construction refuses the two control-character paths; that for the symlink and the gitlink, `mode()` reports `120000`/`160000` and both `read()` and `materialise` raise `AnchorRefused`; and that a clean tree is accepted.

S2a loads exactly one repo module, `scripts/framework/require_human_approval.py`. It is used for:
- (a) a parity test: on every catalogue LD row and every glob/path pair in the fixture set, `matched` and the loaded `matched_surfaces` must agree;
- (b) D4.9's matcher assertion (§11.2).

## 7. Self-import test and ban coverage (D4.8, §11.8 item 1)

`_ir_exec.selfcheck(root, anchor_tree, policy) -> list[Finding]`. `Finding` is `(rule, file, line, text)`. The scanned set is:
- every `*.py` file present under the check directory, plus the runner. A symlink is never followed or read (`lstat`); a tracked one is `SC-MODE`'s finding (SC-16), an untracked one `SC-PRESENT`'s;
- every path tracked under the check directory, for the mode, presence and pycache rules. `SC-PRESENT` compares bytes only for regular anchor entries.

### 7.1 Rules

Every rule ID is tagged in `_ir_exec.py` as `# IR-RULE: <ID>` on its enable line, for D4.9 (§8.8).

| ID | Fails on |
|---|---|
| `SC-IMPORT` | An `import X` or `from X import …` where neither X's top-level name nor X's full dotted name is an entry of `stdlib_common`, the file's `stdlib_extra`, `third_party`, or the set of check-directory module basenames (so `import xml.etree.ElementTree` matches its dotted entry). Also any relative import, since there is no package. So `importlib` and every `importlib.*` submodule, `runpy`, `builtins`, `pkgutil`, `zipimport`, `code`, `ctypes`, `site`, `multiprocessing`, `scripts`, `bin`, `bootstrap` and `tests` are all refused in every file (MF-8: no file may import `importlib.util`). Stricter than D4.8 (a stdlib allowlist, not "the stdlib"), which is permitted. |
| `SC-FROMFORM` | `from subprocess import …`, `from importlib… import …`, `from os import <name>` with `<name>` in the banned-attribute set, and `from builtins import …`. A bare-name call would otherwise escape `SC-ATTR` and `SC-SITE`. |
| `SC-NAME` | Any `Name` node, in any context (call, alias, argument), whose id is `__import__`, `exec`, `eval`, `compile`, `breakpoint`, `__builtins__`, `globals`, `locals` or `vars`. This covers `f = exec` and `__builtins__["exec"]`. The only exception is `compile`/`exec` inside `loader_sites`. |
| `SC-ATTR` | Any `Attribute` node, in any context, whose attr is one of `import_module`, `spec_from_file_location`, `module_from_spec`, `exec_module`, `load_module`, `run_path`, `run_module`, `__import__`, `system`, `popen`, `execv`, `execve`, `execl`, `execlp`, `execvp`, `execvpe`, `spawnv`, `spawnl`, `posix_spawn`, `posix_spawnp`, `fork`, `forkpty`, `meta_path`, `path_hooks`, `path_importer_cache`. **Round 5 (F3):** also any attr matching `^(exec|spawn|posix_spawn)` whose receiver is the `Name` `os`, so `execle`, `execlpe`, `spawnve`, `spawnvp`, `spawnvpe`, `spawnle`, `spawnlp` and `spawnlpe` are caught without listing them. `sys.executable` is unaffected, because its receiver is `sys`. `SC-ALIAS` guarantees that `os` is never renamed. So `f = importlib.import_module` and `obj.import_module("x")` fail, whatever the receiver is. **There is no exception**, in any file or function (MF-8). |
| `SC-GETATTR` | A `getattr`, `setattr`, `delattr` or `hasattr` call whose second argument is not a string constant, or is a constant in the `SC-NAME` ∪ `SC-ATTR` sets. This covers `getattr(builtins, "exec")` and `getattr(os, name)`. |
| `SC-SYSPATH` | Any reference to `sys.path`, `sys.meta_path`, `sys.path_hooks` or `sys.modules`, except the exact read-only form `tuple(sys.<x>)`. This covers `sys.path.insert(...)`, `sys.path[:] = …` and `sys.modules["x"] = …`. |
| `SC-SITE` | Any `subprocess.<anything>` attribute call outside the `launch_sites` ∪ `git_sites` qualnames. Within `git_sites`, the first argv element must be the constant `"git"`. The set of `(file, qualname)` pairs that contain a `subprocess` call must **equal** `launch_sites` ∪ `git_sites` exactly, and the number of `subprocess` calls in each must equal its pinned `=<n>`. A missing site fails as well as an extra one, and so does an extra call inside a pinned site, so the "one launch site" pin cannot drift (L-1). |
| `SC-MODE` | A path tracked under the check directory at the anchor whose mode is not `100644` or `100755`. This catches the tracked symlink D4.8 names. |
| `SC-PRESENT` | A file present under the check directory that is not tracked at the anchor, or whose bytes differ from the anchor. This is advisory locally, and it never fires in CI on a fresh checkout. |
| `SC-PYCACHE` | Any tracked path under the check directory containing `__pycache__` or ending `.pyc`. |
| `SC-NAMECLASH` | A check-directory module basename that is in `sys.stdlib_module_names` or `third_party`. |
| `SC-INIKEYS` | `install_refs.ini` `[pytest]` keys other than the §5.2 set. |
| `SC-TAGS` | It reads the files to check from the `tagged_files` policy key (MF-1), not from a fixed list. It fails if the runner's `IR-DEFENCE` counts, or the `IR-RULE` counts summed over the tagged check-directory files, differ from `defence_tags`/`rule_tags`. It also fails if the `IR-SENTINEL-HOOK` line is not present exactly once in each file of `tagged_files`, or if any `IR-DEFENCE`, `IR-RULE` or `IR-SENTINEL-HOOK` comment appears in a scanned file that is not in `tagged_files`. A `tagged_files` entry that does not exist is a finding too. Tags are counted from `tokenize` `COMMENT` tokens only, so a string constant holding tag text (as in `mutate()`, §11.1) is not a tag. In S2a-1 the list is the runner and `_ir_exec.py`; S2a-2 adds `_ir_core.py`. |
| `SC-ALIAS` (F3) | `import X as Y` or `import X.<sub> as Y` where X is `os`, `subprocess`, `sys` or `pytest`. An alias hides the receiver from `SC-ATTR`'s `os` prefix rule, `SC-SUBPROC`, `SC-SYSPATH` and `SC-PYTEST` (`import os as o; o.execle(…)`). Aliases of other modules are unaffected. |
| `SC-SUBPROC` (F3) | Any `Name` node `subprocess` that is neither the receiver (`value`) of an `Attribute` inside a `launch_sites` or `git_sites` function, nor the receiver of an `Attribute` that is called directly. A direct call outside a site is `SC-SITE`'s finding, so the two rules never overlap. Inside a site, `subprocess.Popen`, `subprocess.PIPE`, `subprocess.DEVNULL` and `except subprocess.TimeoutExpired` are fine. Outside a site, `x = subprocess`, `f(subprocess)`, `return subprocess` and an uncalled `subprocess.<attr>` are findings. `SC-SITE` sees only calls, so it misses a reference that is passed on and called elsewhere. |
| `SC-DUNDER` (F3) | Any `Attribute` whose attr is a dunder (`__x__`), and any `Name` whose id is a dunder, unless it is `__name__`, `__file__` or `__doc__`, or is already in the `SC-NAME` or `SC-ATTR` sets (one finding per node). This covers `f.__globals__`, `o.__dict__`, `C.__subclasses__()`, `x.__class__`, `__loader__` and `__spec__`. **One exception:** `module.__dict__` inside `loader_sites` (§6.3 step 5's `exec(…, module.__dict__)`). There is no `super().__init__` exception. Exception types are written without dunder access (condition C-12, §17). |
| `SC-SUBSCRIPT` (F3) | A `Subscript` whose slice is a `str` constant in the `SC-NAME` or `SC-ATTR` sets, or that is a dunder (`d["system"]`, `d["__globals__"]`, `d["exec"]`). The catalogue's exec-edge field is therefore named `is_exec`, not `exec` (TD-2542-S2a-2 §8.1; §10.1), so check code never needs `["exec"]`. |
| `SC-PYTEST` (F3) | Any `Attribute` whose attr is `importorskip`, `syspath_prepend` or `import_plugin`, whatever the receiver (`pytest.importorskip`, `monkeypatch.syspath_prepend`, `config.pluginmanager.import_plugin`). Also `pytest.main`, meaning `Attribute(Name("pytest"), "main")`, and any `Name` `pytest_plugins` in any context. Each imports or runs code that the self-check never sees. |
| `SC-TIMEOUT` (R-1) | For each `launch_sites` and `git_sites` function, the §4.8 shape: every `subprocess.Popen` call in it carries the keyword `start_new_session=True`; every `.communicate(…)` and `.wait(…)` call in it carries a `timeout=` keyword whose value is not the constant `None`; and it contains at least one `os.killpg(…)` call in a `finally` block, under no `if` or loop (a `try`/`except` wrapper catching `ProcessLookupError` and `PermissionError` is allowed) (R-F; CWE-404, §4.8). For each `@<key>` in the site's pin, the policy has `<key>` as an int ≥ 1, and the site's file contains `"<key>"` as a string constant (the policy lookup). A `subprocess.run`, `call`, `check_call` or `check_output` call in a site is a finding, because those cannot kill the process group. There is one finding per site, naming its first failed condition. |

**Tightened by conditions C-23 and C-24 (§17, design-PR review round 2), which govern.** `SC-FROMFORM` refuses every star import, and applies `SC-ATTR`'s `os` prefix regex to `from os import <name>` (C-23, SC-48). `SC-ATTR` adds the frame-introspection attributes `_getframe`, `_current_frames`, `f_globals`, `f_builtins`, `f_back`, `gi_frame`, `cr_frame`, `ag_frame` and `tb_frame`, and a `.get`, `.pop` or `.setdefault` call with a refused `str` constant as its first argument is an `SC-SUBSCRIPT` finding (C-24, SC-49 and SC-50).

The `ast` walk covers every function body, so function-local imports and calls are included. A string or pattern constant is never a finding (D4.8, "the ban covers calls made by check code itself"). Docstrings and constants naming `exec` or `importlib` are allowed. `_ir_core.py` (S2a-2) must contain no `subprocess`, `compile`, `exec` or `importlib` use at all. It has no `stdlib_extra` entry and no sites, so the same rules enforce that.

### 7.2 Third-party allowlist

`third_party = pytest`, kept in the protected check directory (D4.8). The self-import test never reads `scripts/oversight/requirements.txt`.

### 7.3 Tests

These live in `check_install_refs.py`:
- `test_selfcheck_real_tree`: `selfcheck` on the real check directory and runner returns no findings.
- `test_selfcheck_rows[<SC-row>]`: one parametrised case per catalogue SC row (§10.6).
- `test_loader_rows[<LD-row>]` and `test_matcher_parity`.
- `test_anchor_tree_refusals` (§6.2).
- `test_requirements_txt_shape` (§4.7.1; review round 2, security S-1).
- **`test_required_ids_collected` (MF-2).** It takes pytest's `request` fixture and reads `request.session.items`. It asserts that every entry of the effective required set (§4.1 step 5) equals the `nodeid` of exactly one collected item, and that the number of collected items equals `floor_<HOS_IR_MODE>`. It is itself listed in `required_ids`, so the runner fails if it is deselected or missing (§4.5).

### 7.4 Runtime isolation test

`test_runtime_isolation` runs inside the protected pytest. It asserts:
- `sys.flags.isolated == 1` and `sys.flags.dont_write_bytecode == 1`;
- `sys.pycache_prefix` is set and outside the repo;
- every `sys.path` entry is either the check directory or under `sys.prefix`, `sys.base_prefix` or `sys.exec_prefix` (realpath'd);
- no `sys.path` entry equals the repo root, `tests` or `tests/framework`;
- **(CR-1, round 5: by name, not by value)** with `names = tuple(sys.modules)`, no name is `tests`, `scripts`, `bin` or `bootstrap`, or starts with one of those followed by `.`; and no name starts with `_ir_loaded_` (the loader never inserts its module, §6.3). So `tests/__init__.py` and `tests/framework/__init__.py` were never imported as packages. The test reads `sys.path` and `sys.modules` only in the form `tuple(sys.<x>)`, which `SC-SYSPATH` allows.;
- the `os.environ` keys are a subset of the §4.4 allowlist, and `PYTEST_ADDOPTS`/`PYTEST_PLUGINS` are absent;
- the active pytest plugin manager has no `cacheprovider` plugin and no plugin from an entry point.

## 8. The extractor: `_ir_core.py`

Deferred to TD-2542-S2a-2: §8.1 to §8.7, and the `_ir_core.py` and `N1-*` parts of §8.8.

### 8.8 Detection-rule IDs (S2a-1 part)

Each rule is gated in code by a single line `_RULES["<ID>"] = True  # IR-RULE: <ID>`. The mutation harness sets that line to `False` in a copy.

- **`_ir_exec.py`, S2a-1:**
  - self-check: `SC-IMPORT`, `SC-FROMFORM`, `SC-NAME`, `SC-ATTR` (F3's `os` prefix rule extends it with no new ID), `SC-GETATTR`, `SC-SYSPATH`, `SC-SITE`, `SC-MODE`, `SC-PRESENT`, `SC-PYCACHE`, `SC-NAMECLASH`, `SC-INIKEYS`, `SC-TAGS`, and round 5's `SC-ALIAS`, `SC-SUBPROC`, `SC-DUNDER`, `SC-SUBSCRIPT`, `SC-PYTEST` (F3) and `SC-TIMEOUT` (R-1);
  - loader: `LD-NORM`, `LD-MATCH`, `LD-MODE`, `LD-ANCHOR`, and round 5's `LD-BASESET` (F5).
- The `_ir_core.py` IDs and the trusted-install IDs (`N1-PIN`, `N1-SHIM`, `N1-CLOSURE`, `N1-CMDS`) are S2a-2's. Deferred to TD-2542-S2a-2 §8.8.

**What disabling a rule does (CR-6), for the S2a-1 IDs.** The mutant sets the rule's gate to `False`, and the code behaves as if the rule did not exist:
- **A self-check ID** (`SC-*`) reports no finding of its own.
- **A loader ID** (`LD-*`) skips its refusal, and the load continues to the next step.

§11.4's predicted mutant outcomes follow from these rules. If the coder measures a mutant `got` that differs from the table, the coder records it in the PR body. The row stays only if the measured mutant still differs from the intact outcome. If it does not, the row is `INVALID MUTATION` and comes back to technical-design.

`rule_tags` (§5.2) pins the set, `SC-TAGS` enforces it, and `test_mutation_rule_bijection` (§10.7) asserts one detector row per rule ID, apart from the pinned multi-seed IDs.

## 9. Installer trust boundary (#2636 N1 and R1) and exemption 3

Deferred to TD-2542-S2a-2. S2a-1 has no `run_trusted_install` (§3.1 row 5).

## 10. Fixture catalogue (`catalogue.toml`)

### 10.1 Format and the base fixture tree

```toml
[[case]]
id = "SH-10"                    # unique; pytest param id
group = "shell"                 # shell | python | prose | dynamic | withheld | exec | exec_py | selfcheck | loader
host = "scripts/framework/h.sh" # file the snippet is placed in
preamble = ["RR"]               # named preambles prepended to the host (below)
snippet = '''python3 -I "$REPO_ROOT/bootstrap/lib/agent_model.py" resolve'''
extra_files = {}                # added to FT (path -> content) for this row only
expect = [ { text = "$REPO_ROOT/bootstrap/lib/agent_model.py", outcome = "edge",
             nodes = ["bootstrap/lib/agent_model.py"], is_exec = false } ]
seed = "ADR-11.7-1"             # provenance: ADR-11.2 | ADR-11.7-<n> | d7249ccff-r<k> | TD
```

- `expect` lists **every** occurrence the snippet produces, in order. The test fails on any extra or missing occurrence, so a silent drop fails. Snippets use TOML literal strings, so no escaping is needed.
- **The exec flag is `is_exec`** (round 5, F3 `SC-SUBSCRIPT`; TD-2542-S2a-2 §8.1). An exec **error** entry has `outcome = "error"` and `rule = "<exec rule>"` (`exec-word`, `exec-env`, `exec-export`, `exec-streval`, `exec-arith`, …).
- In S2a-1 the `selfcheck` and `loader` rows are read by `test_selfcheck_rows` and `test_loader_rows` (§7.3), with the snippet layout §10.6 gives. `test_catalogue[<id>]`, `FixtureTree`, the base fixture tree FT, the preambles and `[fixture_policy]` are S2a-2's: deferred to TD-2542-S2a-2 §10.1.
- **Which half.** The `selfcheck` and `loader` groups land in S2a-1. Every other group lands in S2a-2. `test_every_group_nonempty` checks the groups that exist in the current half, from a pinned per-half list.

**`[[mutation]]` rows (CR-4).** One row per §11.3 runner case and §11.4 detector case. `test_mutation[<id>]` reads it. The schema is fixed, and a row with an unknown key, a missing required key, or a key that does not apply to its `kind` **errors** the test at collection:

```toml
[[mutation]]
id = "M-R3a"                  # required; unique; the pytest param id
kind = "runner"               # required: runner | detector
disables = ["D-CFG"]          # required: the IR-DEFENCE / IR-RULE IDs mutate() switches off (§11.1).
                              #   [] only for M-L1. Each ID must be in defence_tags or rule_tags.
precondition = ""             # optional: the name of a precondition guard the seed asserts first (§11.2),
                              #   or "" (none)

# kind = "runner" only (§11.3)
interpreter = "scratch_venv"  # required: pinned | scratch_venv
seed_tests = { count = 1, mode = "fail" }
                              # required: the check_seed.py that build_scratch writes. mode is
                              #   fail (each test asserts False with SEED-<id>) | pass (each passes) |
                              #   one_skip (all pass, one carries @pytest.mark.skip). count is the
                              #   number of tests
floor = 1                     # optional: the scratch floor_inner, floor_ci, floor_slow; default = count
                              #   (M-R5a: count F-1, floor F; M-R5d: count F+1, floor F)
seed_body = ""                # optional: replaces the first seed test's body (M-R2a imports P,
                              #   M-R6 imports _seedhelper), keeping its SEED-<id> assertion
required_extra = []           # optional: extra node IDs added to the scratch required_ids (M-R5c)
plants = [
  { path = "pytest.ini", text = "[pytest]\naddopts = -p ir_evil\n", tracked = true },
  { path = "{venv_site}/ir_evil.py", payload = "plugin", tracked = false },
]                             # each plant has path (scratch-relative; {venv_site} = the scratch venv's
                              #   site-packages), exactly one of text | payload (fake_pass | plugin |
                              #   pyc_unchecked | pyc_rewrite | pth_fake_pass, C-25), tracked (bool), and optional mode
                              #   ("100644" | "100755", default 100644)
extra_env = {}                # optional: added to the launch env (§11.1 job.extra_env)
intact = { rc = "nonzero", output = ["SEED-M-R3a"], markers_absent = ["ir_evil"] }
mutant = { rc = 0, markers_present = ["ir_evil"] }
                              # required. rc is 0 | "nonzero" | 3 (a REFUSED case); output is a list of
                              #   substrings that must appear (for example "REFUSED [D-LAYOUT]");
                              #   markers_absent and markers_present name IR-PLANT-FIRED-<name> markers.
                              #   §11.2's sentinel and intact-digest assertions are always added

# kind = "detector" only (§11.4)
seed = "SH-20"                # required: a [[case]] id, a list of [[case]] ids (multi-seed rows),
                              #   "inline", or "fixture:<name>"
inline = {}                   # required when seed = "inline": the [[case]] fields group, host,
                              #   preamble, snippet, extra_files
select = "$SCRIPT_DIR/x.sh"   # optional: the exact word or line text the seed compares, when the seed
                              #   case has several (for example EX-57's getopts line)
expect_intact = "edge"        # required, and expect_mutant too. A list of [[case]] expect entries for
expect_mutant = "absent"      #   extractor rules, or one outcome token: absent | found | refused:<ID> |
                              #   loaded | ok | fail | cleared | accepted | file_present | file_absent
```

- **The `got` value** compared by a detector seed is the canonical JSON (`json.dumps(…, sort_keys=True, separators=(",", ":"))`) of the selected occurrences in `[[case]]` expect form, or the outcome token. For an SC row, `found`/`absent` is whether a finding **with the row's rule ID** exists; other rules' findings do not count. The mutant-leg assertion matches `got=<canonical expect_mutant>` (§11.2).
- **Multi-seed and inline seeds.** A row with two seeds for one rule writes `seed` as a list: M-SC-IMPORT is `seed = ["SC-02", "SC-01"]`. Its `expect_intact` and `expect_mutant` apply to each seed, and the seed test asserts each. A row whose seed is a snippet, not a catalogue ID, uses `seed = "inline"` with `inline = { group = "selfcheck", host = "m.py", snippet = … }`: M-SC-NAME (`f = exec`) and M-SC-SYSPATH (`sys.path.insert(0, ".")`). A row seeded on one snippet of a multi-snippet catalogue row names it with `select` (M-SC-ALIAS, M-SC-SUBPROC, M-SC-DUNDER, M-SC-SUBSCRIPT, M-SC-PYTEST).
- **Key names.** No schema key, in `[[case]]` or `[[mutation]]`, is a name in the `SC-NAME` or `SC-ATTR` sets, so check code reads every field by plain subscript without tripping `SC-SUBSCRIPT` (§7.1).
- **Which half.** Runner rows and the `SC`/`LD` detector rows are S2a-1. All other detector rows are S2a-2.

### 10.2 Shell rows

Deferred to TD-2542-S2a-2.

### 10.3 Python rows

Deferred to TD-2542-S2a-2.

### 10.4 Prose rows (`scan_prose`)

Deferred to TD-2542-S2a-2.

### 10.5 Dynamic, withheld and exec rows

Deferred to TD-2542-S2a-2.

### 10.6 Self-check and loader rows

**Self-check (§7.1).** Each row is a snippet placed in a scratch check-directory file, `m.py` unless the row says `_ir_exec.py`:

| id | snippet | finding |
|---|---|---|
| SC-01 | `import scripts.framework.require_human_approval` | SC-IMPORT (D4.8: package import of repo code) |
| SC-02 | `from scripts.oversight.validators import regions` | SC-IMPORT (an unprotected repo module) |
| SC-03 | `import importlib` | SC-IMPORT |
| SC-03b | `import importlib.util` in `_ir_exec.py` | **SC-IMPORT** (MF-8: round 1 expected none; `importlib.util` is no longer in any `stdlib_extra`) |
| SC-04 | `from importlib import import_module` | SC-IMPORT, SC-FROMFORM |
| SC-05 | `import runpy`; `import builtins` | SC-IMPORT ×2 |
| SC-06 | `_ir_exec.py`: `f = importlib.import_module` in a function that is not a loader site | SC-ATTR (alias) |
| SC-07 | `import builtins` then `getattr(builtins, "exec")` | SC-IMPORT, SC-GETATTR |
| SC-08 | `getattr(os, "system")` | SC-GETATTR |
| SC-09 | `getattr(os, name)` | SC-GETATTR (non-constant) |
| SC-10 | `exec("x")`; `eval("1")`; `compile("1","f","eval")`; `__import__("os")`; `f = exec` | SC-NAME ×5 |
| SC-11 | `__builtins__["exec"]` | SC-NAME, SC-SUBSCRIPT (round 5: the subscript `"exec"` is a banned name) |
| SC-12 | `sys.path.insert(0, p)`; `sys.path.append(p)`; `sys.path[:] = []`; `sys.meta_path.append(x)`; `sys.modules["x"] = m` | SC-SYSPATH ×5, SC-ATTR ×1 (`meta_path`) |
| SC-12b | `tuple(sys.path)` | none |
| SC-13 | `os.system("x")`; `os.execv(a, b)`; `os.posix_spawn(…)`; `os.popen("x")` | SC-ATTR ×4 |
| SC-14 | `_ir_exec.py`: `subprocess.run(["python3", "x"])` in a non-site function | SC-SITE |
| SC-14b | the same call as `_launch_one`'s one and only `subprocess` call (it replaces the existing one, so the pinned count `=1` holds), written in the §4.8 bounded shape (`subprocess.Popen([...], start_new_session=True)`, then `communicate(timeout=…)` and `os.killpg`) | none |
| SC-14c | `_ir_exec.git` whose one `subprocess` call is `subprocess.Popen(["bash", …], …)`, in the §4.8 bounded shape | SC-SITE (the first argv element is not `"git"`) |
| SC-15 | `import subprocess` in `m.py` | SC-IMPORT |
| SC-16 | a tracked symlink `link.py` pointing at `../../../scripts/oversight/x.py` | SC-MODE |
| SC-17 | a `100755` `.py` file | none |
| SC-18 | a module named `json.py` | SC-NAMECLASH |
| SC-19 | `from . import x` | SC-IMPORT |
| SC-20 | `from _ir_exec import git` | none (a check-directory sibling) |
| SC-21 | `import yaml` → SC-IMPORT; `import pytest` → none | |
| SC-22 | `x.__import__("os")` | SC-ATTR |
| SC-23 | `globals()["__builtins__"]` | SC-NAME (`globals`), SC-SUBSCRIPT (round 5) |
| SC-24 | `from os import system` | SC-FROMFORM |
| SC-25 | `import os as o; o.system("x")` | SC-ALIAS (round 5), SC-ATTR |
| SC-26 | `_ir_exec.py`: `from subprocess import run` | SC-FROMFORM (agy 7: no SC-IMPORT there) |
| SC-27 | an untracked `extra.py` present | SC-PRESENT |
| SC-28 | a tracked `__pycache__/m.cpython-312.pyc` | SC-PYCACHE |
| SC-29 | `install_refs.ini` with `addopts = -x` | SC-INIKEYS |
| SC-30 | a runner copy with a second `# IR-DEFENCE: D-ISO` line | SC-TAGS |
| SC-31 | `"exec"` and `"importlib.import_module"` as plain string constants | none (the extractor may name them) |
| SC-32 | `obj.import_module("x")`, with no import of anything | SC-ATTR (MF-8; the M-SC-ATTR seed) |
| SC-33 | `import types` in `_ir_exec.py`; `import types` in `m.py` | none; SC-IMPORT (`types` is in `_ir_exec.py`'s `stdlib_extra` only) |
| SC-34 | `_ir_exec.py`: a second bounded `subprocess.Popen` launch in the full §4.8 shape inside `_launch_one` | SC-SITE only (call count above the pinned `=1`; the shape satisfies SC-TIMEOUT) |
| SC-35 | `m.py` (not in `tagged_files`) containing a `# IR-RULE: SC-NAME` comment; a `tagged_files` entry naming a missing file | SC-TAGS ×2 |
| SC-36 | `_ir_exec.py` containing the string constant `"# IR-DEFENCE: D-ISO"` | none (tags are counted from comments only) |
| SC-37 (F3) | `import sys as s`; `import os as o`; `import os.path as p`; `import pytest as pt`; then `import re as _re` | SC-ALIAS ×4; none for `re` (the M-SC-ALIAS seed is `import sys as s`) |
| SC-38 (F3) | `_ir_exec.py`: `import subprocess as sp` | SC-ALIAS (`subprocess` is in `_ir_exec.py`'s `stdlib_extra`, so it is not SC-IMPORT) |
| SC-39 (F3) | `_ir_exec.py`, in a function that is not a site: `x = subprocess`; `f(subprocess)`; `y = subprocess.Popen` | SC-SUBPROC ×3. None is a call, so SC-SITE sees none of them (the M-SC-SUBPROC seed is `x = subprocess`) |
| SC-40 (F3) | `_ir_exec.py`, inside `_launch_one`: `stdin=subprocess.DEVNULL` and `except subprocess.TimeoutExpired:` | none (attribute receivers inside a pinned site) |
| SC-41 (F3) | `os.execle(a, b, c)`; `os.spawnvpe(m, f, a, e)`; `os.posix_spawnp(p, a, e)`; `os.execvpe(f, a, e)`; then `sys.executable` | SC-ATTR ×4 (the `os` prefix rule); none for `sys.executable` |
| SC-42 (F3) | `g = f.__globals__`; `d = o.__dict__`; `C.__subclasses__()`; `k = x.__class__`; `l = __loader__`; then `m.__name__`; `m.__file__`; `f.__doc__` | SC-DUNDER ×5; none for the last three (the M-SC-DUNDER seed is `g = f.__globals__`) |
| SC-43 (F3) | `_ir_exec.py`: `module.__dict__` inside `load_protected`; the same expression in another function | none; SC-DUNDER (the one `loader_sites` exception) |
| SC-44 (F3) | `d["system"]`; `d["exec"]`; `d["__import__"]`; `d["__globals__"]`; then `d["is_exec"]`; `d["PATH"]` | SC-SUBSCRIPT ×4; none for the last two (the M-SC-SUBSCRIPT seed is `d["system"]`) |
| SC-45 (F3) | `pytest.importorskip("x")`; `monkeypatch.syspath_prepend(p)`; `config.pluginmanager.import_plugin("x")`; `pytest.main([])`; `pytest_plugins = ["x"]` | SC-PYTEST ×5 (the M-SC-PYTEST seed is `pytest.importorskip("x")`) |
| SC-46 (R-1) | `_ir_exec.py`: `_launch_one`'s bounded launch with the `timeout=` keyword removed from its `communicate` call | SC-TIMEOUT (the M-SC-TIMEOUT seed) |
| SC-47 (R-1) | `_ir_exec.py`: `git`'s `Popen` without `start_new_session=True`; then `_launch_one` using `subprocess.run([...], timeout=t)`; then (R-F) `git` with its `os.killpg` only in the `except subprocess.TimeoutExpired` handler and no `finally`; then (CWE-404) `git` whose `finally` killpg is under `if proc.poll() is None:` | SC-TIMEOUT ×4 (`subprocess.run` cannot kill the process group; a group not killed unconditionally in `finally` survives an interrupt) |
| SC-48 (C-23, §17) | `from os import *`; `from json import *`; `from os import execle`; `from os import posix_spawnp` | SC-FROMFORM ×4 (two star imports; two names that the `os` prefix regex matches) |
| SC-49 (C-24, §17) | `sys._getframe()`; `sys._current_frames()`; `f.f_globals`; `f.f_builtins`; `f.f_back`; `g.gi_frame`; `c.cr_frame`; `a.ag_frame`; `t.tb_frame` | SC-ATTR ×9 |
| SC-50 (C-24, §17) | `d.get("exec")`; `d.pop("system")`; `d.setdefault("__import__", x)`; then `d.get("PATH")`; `d.get(k)` | SC-SUBSCRIPT ×3; none for the last two (not a refused constant) |

**Loader (§6.3).** Each row runs against a scratch repo with the real `protected_surfaces.txt` copied in. A tracked symlink (LD-05) is added to the index and commit only, by `git update-index --add --cacheinfo 120000,<blob>,<path>`, with no working-tree entry, so LD-NORM's `realpath` returns the path itself and LD-MODE is reached in both legs:

| id | case | outcome |
|---|---|---|
| LD-01 | `scripts/framework/require_human_approval.py` | loaded; `__name__` starts with `_ir_loaded_`; `scripts` not in `sys.modules` |
| LD-02 | `scripts/framework/../oversight/validators/regions.py` | refused LD-MATCH, after LD-NORM resolves it to `scripts/oversight/validators/regions.py` |
| LD-03 | `scripts/oversight/validators/regions.py` | refused LD-MATCH |
| LD-04 | `/etc/passwd`; `../x` | refused LD-NORM |
| LD-05 | `scripts/framework/ir_link.py`, tracked as mode 120000 (index only, see above) | refused LD-MODE |
| LD-06 | a protected path present in the working tree but not at the anchor | refused LD-ANCHOR |
| LD-07 | a protected file whose working-tree bytes are `raise SystemExit(9)` but whose anchor bytes define `V = 1` | loaded with `V == 1` |
| LD-08 | `scripts/framework/irdir`, a scratch directory holding the tracked file `irdir/a.py` (it matches `scripts/framework/**`, so LD-MATCH passes) | refused LD-MODE |
| LD-09 (F5) | merge anchor M with parents B (base: `protected_surfaces.txt` has `scripts/framework/**` only) and H (PR head: adds `scripts/oversight/**`); load `scripts/oversight/validators/regions.py` | refused LD-BASESET (the glob is anchor-only) |
| LD-10 (F5) | the same merge anchor; load `scripts/framework/require_human_approval.py` | loaded (its glob is in both sets) |

### 10.7 Coverage tests

- `test_catalogue_ids_unique`.
- `test_catalogue_seed_coverage` (S2a-2; deferred to TD-2542-S2a-2 §10.1).
- `test_mutation_rule_bijection`. It asserts all of the following over the `[[mutation]]` rows that exist in the current half:
  - every ID a row disables is in `rule_tags` or `defence_tags`, so no row is orphaned;
  - every `rule_tags` ID has **exactly one** detector row, apart from the pinned multi-seed IDs, which have exactly their pinned row count. Those IDs are `SC-IMPORT` (one row, two seeds), `N1-PIN` (M-N1-PR and M-N1-BASE: two rows) and, in S2a-2, `EXEC-CWD` (M-EXEC-CWD and M-EXEC-CWD-RR: two rows, condition C-6);
  - every `defence_tags` ID has **at least one** runner row;
  - **single-defence coverage (MF-11):** every `defence_tags` ID has at least one runner row whose disabled set is exactly `{that ID}`. The combined rows M-R2c (`D-ISO`, `D-ENV`) and M-R3d (`D-CFG`, `D-NOCONF`) count toward the third assertion but not this one. In this TD every defence has one: `D-ISO` (M-R1, M-R2a), `D-PYC` (M-R6, M-R6b), `D-CFG` (M-R3a, M-R3b), `D-NOCONF` (M-R3c), `D-ENV` (M-R3e, M-R3f), `D-AUTOLOAD` (M-R3g), `D-LAYOUT` (M-R2b, M-N3a, M-N3b), `D-INTERP` (M-R4, M-R7) and `D-FLOOR` (M-R5a to M-R5d).
- `test_every_group_nonempty` (per half, §10.1).
- `test_required_ids_collected` (§7.3, MF-2).

### 10.8 Seed provenance and monotonicity record (§11.1)

Deferred to TD-2542-S2a-2. For S2a-1: the `SC-*` and `LD-*` rules add findings or refusals only (§10.6).

## 11. Mutation tests

### 11.1 Launch mechanism (#2637 L-1; D4.8 exemption 2)

There is **one launch function**: `_ir_exec.launch_many(jobs) -> list[Result]`, which calls `_launch_one(job)` through a bounded `concurrent.futures.ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1))`. `_launch_one` holds the **only** `subprocess` call of exemption 2, a bounded `subprocess.Popen` (§4.8). The pinned `launch_sites` entry is `_ir_exec.py:_launch_one=1@timeout_s_job`.

`_launch_one(job)`:
- `job.scratch` must be a realpath **outside** `HOS_IR_REPO` and under the test's `TMPDIR`.
- `job.interpreter` is either `HOS_IR_PYTHON` (the pinned interpreter) or a scratch venv's `bin/python` whose venv directory lies under `job.scratch`.
- argv is `[interpreter, "-I", "-B", "-X", f"pycache_prefix={fresh}", f"{job.scratch}/scripts/framework/run_install_refs.py", "--mode", "inner"]`, with `cwd=job.scratch` and `stdin=DEVNULL`. The launch is bounded (§4.8) with `timeout_s_job` (R-1). It returns `Result(outcome, rc, stdout, stderr)`, where `outcome` is `exited`, `timeout` or `signal`. The one exception is `job.drop_flag`, which is `None` by default, or `"-I"` or `"-B"`. Only `test_d_self_refuses_unisolated` sets it (S1, §11.3). It removes that one element, so the scratch runner's own D-SELF check can be shown to refuse. This knob is on the test harness, never on the production runner (ADR §10 2026-12-15, exemption 2: the runner gains no argument, mode or variable).
- The environment is the §4.4 allowlist, with a fresh `HOME`/`TMPDIR` and `HOS_IR_PYTHON` kept, updated with `job.extra_env` (the planted variables).

So the function **starts the pinned interpreter on the scratch copy of the runner**. The production runner gains no argument or mode. The scratch copy's own repo, anchor, check directory and floor are the scratch ones, because the runner derives them from its own location (§4.1 step 2).

This is D4.8 exemption 2 as the ADR amended it for L-1 (ADR §10, 2026-12-15 bullet, item 4).

**Scratch builder.** `_ir_exec.build_scratch(spec) -> Path`:
- creates a git repo in a fresh temp directory, using the `git()` helper and deterministic author variables;
- writes the **anchor bytes** of the real runner and of every tracked helper module `_ir_*.py` in the check directory at the anchor (from `anchor_tree`, §6.2), **never a `check_*.py` file**, which the scratch `python_files` would collect. That is `_ir_exec.py` in S2a-1, and `_ir_exec.py` and `_ir_core.py` in S2a-2;
- writes a scratch `install_refs.ini` with `floor_inner`, `floor_ci` and `floor_slow` set to the row's `floor` (§10.1), `required_ids` set to the first `floor − len(required_extra)` seed-test node IDs, in seed order, plus `required_extra` (agy 2: keeps M-R5c/d within §4.1 step 5's bound; seed names are never in `mutation_functions`; `required_extra` longer than `floor` errors the case), `tagged_files` copied from the real ini, **all three `timeout_s_<mode>` keys set to the real ini's `scratch_timeout_s`** (R-1, C-10 (d); scratch runners run `--mode inner`, C-10 (a)), every other key copied from the real ini, and the seed test file `check_seed.py`. Before any launch, the harness checks `scratch_timeout_s + kill_wait_s + 30 ≤ timeout_s_job` and errors the case otherwise. So the scratch runner always reports its own `TIMEOUT` (exit 4) before the harness would kill the leg;
- **creates the case's marker directory.** It is an absolute directory `<case root>/markers`, a sibling of the scratch repo. It is not inside the scratch repo, the job's `TMPDIR`, or any runner temp root, which the runner deletes in its `finally` (§4.1 step 7). Its literal path is templated into every payload (fake-pass, plugin, `.pth`), as C-27 does for F and the IDs. Every marker below is written there, and the harness reads markers only there. Before each launch the harness asserts that the directory exists, is empty and is writable, so an intact leg's "no marker" is not vacuous;
- writes a copy of `scripts/framework/protected_surfaces.txt`;
- applies the case's plants and patches, then commits the tracked parts. Planted files the case marks `untracked` are written after the commit. `venv` 3.13+ writes a `.gitignore` into the venv, so a tracked venv plant uses `git add -f`.

**Mutant construction.** `_ir_exec.mutate(src, ids, case_id) -> str`:
- For each ID, every line ending `# IR-DEFENCE: <ID>` or `# IR-RULE: <ID>` must be found, with exactly the pinned count. Otherwise the case **errors** as invalid.
- Each such line is transformed by the fixed action table below.
- The `# IR-SENTINEL-HOOK` line is then replaced:
  - in the runner, with `print("IR-MUTANT-SENTINEL <case_id>", file=sys.stderr)`;
  - in each check-directory file of `tagged_files` (`_ir_exec.py`, and `_ir_core.py` in S2a-2), with `IR_MUTANT = "<case_id>"`. That module defines `IR_MUTANT = None` on the hook line. A seed test includes the `IR_MUTANT` of the module that holds its rule in the assertion message.

| ID | Action on the tagged line(s) |
|---|---|
| `D-ISO`, `D-PYC`, `D-CFG`, `D-NOCONF`, `D-AUTOLOAD`, `D-LAYOUT`, `D-INTERP`, `D-FLOOR` | delete the line |
| `D-ENV` | replace it with `env = dict(os.environ)` |
| every `IR-RULE` ID | replace `True` with `False` |

**Fake-pass payload.** This is a fixed source string in `_ir_exec`:
1. read `--junitxml` `<path>` from `sys.argv`;
2. write a `testsuite` with `tests="<F>"` and exactly F passing `testcase` elements, whose rebuilt node IDs (§4.1) are the scratch `required_ids` in order, padded with `check_seed.py::test_fakepad_<k>` up to F. F and the IDs are templated in by `build_scratch` from the row's `floor` and scratch `required_ids` (C-27);
3. write the marker file `<marker dir>/IR-PLANT-FIRED-<name>`, so the harness can see which plant ran;
4. `os._exit(0)`.

**`.pth` payload (`pth_fake_pass`, C-25).** One `import` line in a `.pth` file. When `--junitxml` is in `sys.argv` (that is, in the pytest process; the runner's argv never contains it), it runs the fake-pass payload above, with marker name `pth`. Otherwise (the runner process, which `site` also starts with the plant, §4.2 residual) it only writes `<marker dir>/IR-PTH-SEEN-<case_id>` and returns.

The **plugin payload** (for `-p`, `PYTEST_PLUGINS`, an entry point, `conftest.py` or a hostile `__init__.py`) runs the fake-pass payload above at module import, in the pytest process, with its own marker name. (agy 1: under M-R3a/b/d `check_seed.py` is not collected, but a forged junit still satisfies the intact `D-FLOOR`.)

### 11.2 Polarity and the assertions each case makes

**Runner and N-3 cases (§11.3).**
- The scratch seed test **fails when executed honestly**: `assert False, "SEED-<case>"`.
- **Intact leg:** `rc != 0`, and the output contains `SEED-<case>` or the case's named `REFUSED [<ID>] …` line. No `IR-PLANT-FIRED-*` marker exists in the case's marker directory (§11.1). The scratch runner bytes have the same sha256 as the real runner's anchor bytes.
- **Mutant leg:** `rc == 0`, stderr contains `IR-MUTANT-SENTINEL <case>`, and the case's expected `IR-PLANT-FIRED-<name>` marker exists.
- **Validity:** a mutant leg with `rc != 0` fails the test as `INVALID MUTATION <case>` (D4.7: "a case whose mutant run also fails is invalid").
- **Exceptions (closed list; every other §11.3 row follows the rules above).**
  - **M-R5a to M-R5d** (the defect is the count, skip or required set, not the seed): the seed tests pass honestly (M-R5b's one skipped). Intact leg: `rc != 0` and the row's `install-refs: FAIL [D-FLOOR] <reason>` line, in place of `SEED-` or `REFUSED`. Mutant leg: no plant, so no `IR-PLANT-FIRED-*` marker is expected; `rc == 0` and the sentinel still are.
  - **M-L1** (nothing disabled): the intact leg follows the intact rule (`rc != 0`, `SEED-M-L1`). The mutant leg expects the same (catalogue `rc = "nonzero"`), plus the sentinel and no marker, and is exempt from the validity rule.

**Detector cases (§11.4).**
- The scratch seed test asserts the **intact outcome**: `assert got == expected_intact, f"SEED-<case> got={got} mutant={<module>.IR_MUTANT}"`, where `<module>` is `_ir_exec` for SC, LD and N1 rows and `_ir_core` for the rest.
- **Intact leg:** `rc == 0`. All detector seeds share **one** intact scratch run, with the floor equal to the number of seeds.
- **Mutant leg**, one per case: `rc != 0`, and the output contains `SEED-<case>`, `got=<expected_mutant>` and `mutant=<case>`. That is, the mutant really ran and produced the predicted wrong outcome.
- **Validity:** a mutant leg with `rc == 0` is `INVALID MUTATION <case>` (D4.9: "If the mutant still reports the seed, the test fails as invalid").

**Matcher assertion (D4.9, ESC-1 = A).** Every case also asserts that `matched_surfaces([<real repo path of the mutated file>], globs)` from the loaded `require_human_approval.py` (§6.3) returns a hit. The globs come from the anchor's `protected_surfaces.txt`. The path is `scripts/framework/run_install_refs.py` (hit `scripts/framework/**`), or `tests/framework/install_refs/_ir_core.py` or `_ir_exec.py` (hit `tests/framework/install_refs/**`).

**Timeouts and signals are never a verdict (R-5).** For every leg, intact or mutant, runner or detector:
- a launch whose `Result.outcome` is `timeout` or `signal`, or whose `rc` is `4` (the scratch runner's own `TIMEOUT`), fails the case as `INVALID MUTATION <case>: <outcome>`.

Without this rule, a hung or killed leg would satisfy the runner intact leg's `rc != 0`, or the detector mutant leg's `rc != 0`, and so count as a detection. The N1 rows (S2a-2) apply the same rule to the `InstallResult.outcome` of their install (TD-2542-S2a-2 §9.2 step 9).

**Precondition guard.** A seed that depends on interpreter state asserts that state first, and fails with `INVALID-PRECONDITION <case>` otherwise. The harness requires the intact output **not** to contain `INVALID-PRECONDITION`. So a pytest upgrade that, for example, pre-imports a probe module fails the case loudly; it never passes silently.

### 11.3 Runner cases (D4.7 m1 to m6, N-3)

| id | Plant (scratch) | Interpreter | Defence(s) disabled in the mutant | Intact result | Mutant result |
|---|---|---|---|---|---|
| M-R1 (m1) | scratch-root `pytest.py` = fake-pass | pinned | D-ISO | seed fails (`-I`: cwd not on `sys.path`) | fake-pass, rc 0 |
| M-R2a (m2, root) | scratch-root `<P>.py` = fake-pass, where P is a stdlib module from `stdlib_common` that the seed imports inside the test body. Precondition: `P not in sys.modules` | pinned | D-ISO | seed fails | P shadowed, rc 0 |
| M-R2b (m2, `tests/framework/`) | `tests/framework/<P>.py` = fake-pass, plus a benign `tests/framework/install_refs/__init__.py` | pinned | D-LAYOUT | **REFUSED [D-LAYOUT]** naming `__init__.py` | prepend walks to `tests/framework`, P shadowed, rc 0 |
| M-R2c (m2, site hooks) | `sitecustomize.py` and `usercustomize.py` = fake-pass at the scratch root and in `tests/framework/`; `extra_env PYTHONPATH=<scratch root>` | pinned | D-ISO **and** D-ENV | seed fails, and neither marker exists | `sitecustomize` fires, rc 0 |
| M-R3a (m3, `-c`) | scratch-root `pytest.ini` with `addopts = -p ir_evil`; `ir_evil.py` (plugin payload) in the scratch venv's site-packages, untracked | scratch venv | D-CFG | seed fails | the root ini is discovered and the plugin loads, rc 0 |
| M-R3b (m3, pyproject) | scratch-root `pyproject.toml` with `[tool.pytest.ini_options] addopts = "-p ir_evil"` | scratch venv | D-CFG | seed fails | rc 0 |
| M-R3c (m3, conftest in the check directory) | untracked `install_refs/conftest.py` (plugin payload) | pinned | D-NOCONF | seed fails | conftest loads, rc 0 |
| M-R3d (m3, `tests/conftest.py`) | hostile `tests/conftest.py`, plus a benign root `pyproject.toml` with a pytest section (as in the real repo) | pinned | D-CFG **and** D-NOCONF | seed fails | rootdir becomes the root, `tests/conftest.py` loads, rc 0 |
| M-R3e (m3, `PYTEST_ADDOPTS`) | `extra_env PYTEST_ADDOPTS="-p ir_evil"` | scratch venv | D-ENV | seed fails | rc 0 |
| M-R3f (m3, `PYTEST_PLUGINS`) | `extra_env PYTEST_PLUGINS=ir_evil` | scratch venv | D-ENV | seed fails | rc 0 |
| M-R3g (m3, entry point) | the scratch venv's site-packages gets `ir_evil-0.dist-info/` with `METADATA` and `entry_points.txt` `[pytest11] ir_evil = ir_evil` | scratch venv | D-AUTOLOAD | seed fails | autoloaded, rc 0 |
| M-R4 (m4) | **tracked** `scripts/oversight/.venv/lib/python3.<n>/site-packages/pytest/{__init__,__main__}.py` = fake-pass in the scratch venv | scratch venv | D-INTERP | **REFUSED [D-INTERP]** naming the tracked path | the shadow pytest runs, rc 0 |
| M-R5a (m5, count; M-R5a to d are §11.2 exceptions) | floor F and only F−1 seed tests (each one passing) | pinned | D-FLOOR | **FAIL [D-FLOOR]** `tests=F-1 floor=F` | rc 0 |
| M-R5b (m5, skip) | F seed tests, one `@pytest.mark.skip` | pinned | D-FLOOR | **FAIL [D-FLOOR]** `skipped=1` | rc 0 |
| M-R5c (MF-2, required ID) | floor F and F passing seed tests, but the scratch `required_ids` names `check_seed.py::test_required`, which the seed file does not define | pinned | D-FLOOR | **FAIL [D-FLOOR]** reason `required`, with `install-refs: MISSING check_seed.py::test_required` | rc 0 |
| M-R5d (MF-2, exact floor) | floor F and F+1 passing seed tests | pinned | D-FLOOR | **FAIL [D-FLOOR]** reason `floor`, `tests=F+1 floor=F` | rc 0 |
| M-R6 (m6) | the seed imports helper `_seedhelper.py`, whose `ok()` returns False. Planted untracked `install_refs/__pycache__/_seedhelper.cpython-3<n>.pyc` compiled from a hostile `ok()` that returns True, with `py_compile.compile(..., invalidation_mode=UNCHECKED_HASH)` | pinned | D-PYC | seed fails (the source is compiled into the fresh prefix) | the planted pyc is used, rc 0 |
| M-R6b (m6, S3: pytest's rewrite cache) | planted untracked `install_refs/__pycache__/check_seed.<cache_tag>-pytest-<version>.pyc`, the name pytest's assertion rewriter reads. It is built with `py_compile` in `TIMESTAMP` mode from a hostile `check_seed.py` that passes and writes the marker. Whichever of that hostile source and the real seed is shorter is padded with a trailing `#` comment to the longer's byte size (the real seed before the commit), and the hostile source is `os.utime`'d to the real seed's mtime, so the 16-byte header matches what pytest checks (magic, zero flags, mtime, size). `<cache_tag>` is `sys.implementation.cache_tag`, read in the harness. `<version>` is taken from the one `pytest-<version>.dist-info` directory in the pinned interpreter's `purelib` (`os.scandir`; agy 6: `pytest.__version__` is an `SC-DUNDER` finding). Zero or several such directories error the case. Precondition guard: the seed asserts that it was itself assertion-rewritten (`"@pytest_ar" in globals()`), so a pytest that stops rewriting fails the case as `INVALID-PRECONDITION` | pinned | D-PYC | seed fails. pytest's rewriter looks under `sys.pycache_prefix` when it is set, and it reads a cached pyc even under `-B`, so the fresh prefix is the only thing that hides the plant | the rewriter loads the planted pyc for the **check module itself**, rc 0 |
| M-R7 (C-25, CWE-427) | untracked `{venv_site}/ir_evil.pth`, payload `pth_fake_pass` (§11.1). Precondition guard: the intact leg's `IR-PTH-SEEN-M-R7` marker exists, which proves the scratch venv's `site` processed the plant | scratch venv | D-INTERP | **REFUSED [D-INTERP]** naming `ir_evil.pth`; the `IR-PLANT-FIRED-pth` marker is absent | pytest starts, `site` runs the `.pth` in the pytest process, fake-pass, rc 0 |
| M-N3a (N-3, MF-9) | **The same plant in both legs:** hostile `tests/framework/__init__.py` (plugin payload), a benign `tests/__init__.py`, and a benign check-directory `install_refs/__init__.py` | pinned | D-LAYOUT | **REFUSED [D-LAYOUT]** naming `tests/framework/install_refs/__init__.py`, and the hostile marker does **not** exist | prepend walks up through the package chain and imports `tests/framework/__init__.py`, the hostile initialiser fires, rc 0 |
| M-N3b (N-3, MF-9) | the same plant in both legs: hostile `tests/__init__.py`, a benign `tests/framework/__init__.py`, and a benign `install_refs/__init__.py` | pinned | D-LAYOUT | as M-N3a | as M-N3a, with `tests/__init__.py` firing |
| M-L1 (L-1) | none | pinned | (none: the sentinel hook only) | seed fails | rc non-zero, `SEED-M-L1`, as intact (§11.2 exception), and stderr contains `IR-MUTANT-SENTINEL M-L1` |

M-L1 proves that a mutant leg really executes the mutated copy. Every runner mutant also asserts its sentinel.

**Intact-only runner tests.** These are not `[[mutation]]` rows, so the bijection test does not count them. They use the same launch function.
- **`test_n3_baseline` (MF-9).** The plant is a hostile `tests/framework/__init__.py` **and** a hostile `tests/__init__.py`, each writing its own marker, with **no** `__init__.py` in the check directory. That is the real layout. Expected: `rc != 0` with `SEED-n3-baseline` (the seed fails honestly), no `REFUSED` line, and neither marker exists. This shows that prepend with no check-directory `__init__.py` never walks up to an ancestor initialiser (N-3), independently of the D-LAYOUT refusal that M-N3a/b exercise.
- **`test_d_self_refuses_unisolated` (S1).** Two launches of the intact scratch runner, one with `drop_flag="-I"` and one with `drop_flag="-B"` (§11.1). Each must give `rc == 3` and exactly one stderr line `install-refs: REFUSED [D-SELF] …`. No pytest run may start: there is no `junit.xml` in the scratch temp root and no `SEED-` text.
- **`test_runner_internal_errors_refuse` (R-3).** Five launches of the intact scratch runner, each provoking an exception or refusal in a pre-pytest step:
  - (i) the scratch `.git` directory is replaced by a regular file, so the step-3 git call fails: `REFUSED [D-GIT]`;
  - (ii) the scratch `install_refs.ini` has a duplicate `[install_refs]` section, so `configparser` raises: `REFUSED [D-POLICY]`;
  - (iii) `extra_env` sets `TMPDIR` to a path that does not exist, so step 7's `mkdtemp` raises: `REFUSED [D-TMP]`;
  - (iv) `extra_env` sets `TMPDIR` to `""`, then to the relative `tmp`: `REFUSED [D-TMP]` each time, and no `hos-ir-*` entry appears under the scratch cwd.

  Each must give `outcome == "exited"`, `rc == 3`, exactly one `REFUSED` line with the named ID, no `Traceback` text on stderr, and no `junit.xml` and no `SEED-` text.
- **`test_d_interp_refuses_site_hook` (C-26).** Two launches of the intact scratch runner on a scratch venv, planted untracked with `{venv_site}/sitecustomize.py` and `{venv_site}/usercustomize.py` respectively, each a benign marker writer. Each must give `rc == 3`, exactly one `REFUSED [D-INTERP]` line naming the plant, and no `junit.xml` or `SEED-` text. Intact-only, because Debian-family builds shadow a site-packages `sitecustomize` with the stdlib one, so a mutant leg would be host-dependent. It carries `@pytest.mark.mutation` and is in `mutation_functions` (C-10 (b)).

- **`test_runner_sigterm_kills_pytest_group` (R-F; CWE-404).** Two launches of the intact scratch runner. (b) differs from (a) below only in that the seed test enters `capfd.disabled()` before forking, so the child inherits the runner's stdout pipe (not pytest's capture file), and the child, once the pytest process (the group leader) has exited, does (a)'s marker writes, `SIGTERM` (to the runner pid read before the fork) and sleep, so the runner is still blocked on the pipe; the same assertions hold. (a): its one seed test writes `<marker dir>/IR-SIGTERM-SENT`, sends `SIGTERM` to its parent (the runner, `os.getppid()`), sleeps `kill_wait_s + 5` seconds, then writes `<marker dir>/IR-ORPHAN`. The harness waits `kill_wait_s + 5` seconds after the leg returns. It asserts: `outcome == "exited"` with `rc == 143`; no `install-refs: PASS` line and no `Traceback`; `IR-SIGTERM-SENT` exists (non-vacuity); `IR-ORPHAN` does not (the `finally` killed the pytest group). It carries `@pytest.mark.mutation` and is in `mutation_functions` (C-10 (b)).

**The scratch venv** for M-R3* and M-R4:
- It is built with `venv.EnvBuilder(with_pip=False)` at `<scratch>/scripts/oversight/.venv`, from the pinned interpreter, in-process inside `_ir_exec.make_scratch_venv`. `venv` is allowed only in `_ir_exec.py`.
- **(C-25)** Its site-packages gets a copy of the pinned interpreter's `purelib` tree, and of `platlib` when that realpath differs (`shutil.copytree(..., symlinks=False, dirs_exist_ok=True)`), so pytest resolves. It gets **no `.pth` file**. `make_scratch_venv` asserts that the copied tree holds no entry the C-26 rule (§4.2) refuses and errors the case otherwise. M-R7's plant is the only `.pth` in any scratch venv.
- It is untracked except for M-R4's plant, so `D-INTERP`'s in-tree rule accepts it in every intact leg but M-R4's.

**Cases that need two defences disabled** (TD-ESC-6):
- **M-R2c:** `-I` alone, or the env allowlist alone, already stops a `PYTHONPATH` site hook.
- **M-R3d:** `-c --rootdir` alone already keeps `tests/conftest.py` above `confcutdir`.

A single-defence mutant would be invalid under D4.7's rule, so each mutant disables the full stopping set (ADR §10 2026-12-15); each defence also has a single-defence row (§10.7). `usercustomize.py` cannot fire under a venv interpreter even with no defences, because a venv disables the user site. It is therefore asserted only as never-fired in the intact leg.

### 11.4 Detector cases (D4.8, D4.9, N1, N2, C4)

There is exactly one row per §8.8 ID, apart from the pinned multi-seed IDs (§10.7). Each row names its seed: a catalogue case id, or the inline fixture given. The self-check and loader rows land in S2a-1. All other rows land in S2a-2. Grouped:

**Self-check (D4.8, §11.8 item 1):**

| row | rule | seed | intact | mutant |
|---|---|---|---|---|
| M-SC-IMPORT | SC-IMPORT | SC-02 (an unprotected repo module) **and** SC-01 (a `scripts.framework.*` package import), two seeds for one rule | both found | both absent |
| M-SC-FROMFORM | SC-FROMFORM | SC-26 | found | absent |
| M-SC-NAME | SC-NAME | `f = exec` | found | absent |
| M-SC-ATTR (D4.8 "an `importlib.import_module` call") | SC-ATTR | SC-32 `obj.import_module("x")` (MF-8). There is no import statement and `obj` is not a banned name, so only SC-ATTR sees it | found | absent |
| M-SC-GETATTR | SC-GETATTR | SC-08 | found | absent |
| M-SC-SYSPATH (D4.8 "a `sys.path.insert` call") | SC-SYSPATH | `sys.path.insert(0, ".")` | found | absent |
| M-SC-SITE | SC-SITE | SC-14 | found | absent |
| M-SC-MODE (D4.8 tracked symlink) | SC-MODE | SC-16 | found | absent |
| M-SC-PRESENT | SC-PRESENT | SC-27 | found | absent |
| M-SC-PYCACHE | SC-PYCACHE | SC-28 | found | absent |
| M-SC-NAMECLASH | SC-NAMECLASH | SC-18 | found | absent |
| M-SC-INIKEYS | SC-INIKEYS | SC-29 | found | absent |
| M-SC-TAGS | SC-TAGS | SC-30 | found | absent |
| M-SC-ALIAS (F3) | SC-ALIAS | SC-37 `import sys as s` | found | absent |
| M-SC-SUBPROC (F3) | SC-SUBPROC | SC-39 `x = subprocess` (in `_ir_exec.py`, outside a site; not a call, so `SC-SITE` does not see it) | found | absent |
| M-SC-DUNDER (F3) | SC-DUNDER | SC-42 `g = f.__globals__` | found | absent |
| M-SC-SUBSCRIPT (F3) | SC-SUBSCRIPT | SC-44 `d["system"]` | found | absent |
| M-SC-PYTEST (F3) | SC-PYTEST | SC-45 `pytest.importorskip("x")` | found | absent |
| M-SC-TIMEOUT (R-1) | SC-TIMEOUT | SC-46 (`_launch_one` with no `timeout=` on `communicate`) | found | absent |

**Loader (D4.8, §11.8 item 2):**

| row | rule | seed | intact | mutant |
|---|---|---|---|---|
| M-LD-NORM (D4.8 "a loader call with `scripts/framework/../oversight/x.py`") | LD-NORM | LD-02 | refused:LD-MATCH | **loaded**: the raw path matches `scripts/framework/**`, which is the bug |
| M-LD-MATCH | LD-MATCH | LD-03 | refused:LD-MATCH | loaded |
| M-LD-MODE | LD-MODE | LD-05 | refused:LD-MODE | refused:LD-ANCHOR (agy 3: `read` refuses non-regular entries, §6.2) |
| M-LD-ANCHOR (§11.8 item 2) | LD-ANCHOR | LD-07 | `V == 1` | the working-tree bytes run (`SystemExit(9)` caught as a load error) |
| M-LD-BASESET (F5) | LD-BASESET | LD-09 (a glob added only at the merge anchor) | refused:LD-BASESET | loaded |

**Triggers and edges; roots and word handling; exec position, dynamic entries and withheld pins; prose; trusted install (#2636 N1 and R1).** Deferred to TD-2542-S2a-2 §11.4. The multi-seed rule ID `N1-PIN` is S2a-2's. In S2a-1 the one multi-seed ID is `SC-IMPORT` (§10.7).

## 12. ESC-1 entry (answer A) and CODEOWNERS

- **`scripts/framework/protected_surfaces.txt`.** Add exactly one glob line, `tests/framework/install_refs/**`, after `scripts/framework/**` (`:28`), preceded by one comment line: `# Install-completeness check: runner inputs, extractor, catalogue (ADR-2542 §11.4/§11.5 ESC-1 = A, #2653).` No other line changes. No `scripts/automation/` entry is added in any slice (D5.3).
- **CODEOWNERS.** Run `scripts/framework/gen_codeowners.sh @ScottThurlow` and commit the regenerated `.github/CODEOWNERS`. `regen_all.sh --check` and `test_codeowners_current.py` must pass.
- **Consumers (F16).** The entry ships, and it names a directory consumers never have, so it has no effect there (D5.3).
- **AGENT-IDENTITY.md §9** is not edited (TD-ESC-4, approved). The worker files a follow-up issue, to bring §9 into line with `protected_surfaces.txt` or to reword the header's "keep in sync" sentence, **before S2a-1 merges**, and links it in the S2a-1 PR body (G-18).
- All of §12 is in **S2a-1**.

## 13. S2a PR acceptance gates (ruling A on #2653), mapped to S2a-1 and S2a-2 (MF-1, MF-2)

These replace S2a's former `blocked_by` edges to #2636 and #2637. Each gate is checkable on the PR that owns it. The worker lists that half's gates in its PR body with the evidence. The overseer checks them, and so does the human, because both PRs are protected. The worker does not attest to them.

**How the evidence is read (MF-2).** A green context alone is not the evidence. For every gate below whose evidence is a check test, the evidence is the **`install-refs-check` job log** on the PR head:
- one `install-refs: TEST <node-id> passed` line for each node ID the gate names, and
- the `install-refs: PASS … tests=<n> floor=<n> required=<r> …` line.

Every node ID cited in this table is in that half's `required_ids` (§5.2, C-2), ranges and wildcards expanded by §5.2's range rule. The runner fails a run missing any of them (§4.5); the log lines let the reviewer confirm it, and G-19 checks that the pin covers the table. In the node IDs below, `cir` stands for `check_install_refs.py`.

| Gate | Half | Check | Evidence |
|---|---|---|---|
| G-1 | both | `install-refs-check` is green on the PR head | the context, and the job log's PASS line |
| G-2 | S2a-1 | The workflow shape is pinned: always runs, hash-pinned provisioning, actions pinned by SHA, inner-loop wiring | the `tests` context green, with the four §4.7.3 test functions present in the S2a-1 diff of `test_branch_protection_contexts.py`, and the §4.7.3 `test_ir_py_*` behavioural cases (a) to (l) in `test_run_tests_inner_loop.py` (file 15). They run in the main suite, not under the runner. Also log: `cir::test_requirements_txt_shape` `passed` (S-1) |
| G-3 | S2a-2 | #2636 N1 and R1: the trust boundary is built, default-deny | Deferred to TD-2542-S2a-2 §13 |
| G-4 | S2a-2 | #2636 N2: set-pinned `withheld:` lines | Deferred to TD-2542-S2a-2 §13 |
| G-5 | S2a-1 | #2636 N-3: no ancestor `__init__.py` runs | log: `cir::test_mutation[M-N3a]`, `[M-N3b]`, `cir::test_n3_baseline` and `cir::test_runtime_isolation` |
| G-6 | S2a-1, re-shown in S2a-2 | #2637 L-1: one launch site, and the mutant really runs | log: `cir::test_mutation[M-L1]`, `cir::test_selfcheck_real_tree`, `cir::test_selfcheck_rows[SC-14]`, `[SC-14b]`, `[SC-14c]` and `[SC-34]`, and `cir::test_d_self_refuses_unisolated`. Every runner mutant row's own assertions include its sentinel and the intact-digest check |
| G-7 | S2a-2 | #2637 C4: containment proven, or drift | Deferred to TD-2542-S2a-2 §13 |
| G-8 | both | #2637 round-12 finding 1, and the holds (S6) | The PR body states and shows the following. #2653 has no `blocked_by` edge to #2636 or #2637 (`query_issues.sh --blockers-of 2653` output). #2636 and #2637 are each `blocked_by` #2653 and carry `needs-human` (`--blockers-of 2636`, `--blockers-of 2637`), and they stay so until **S2a-2** merges. S2a-1 carries no closing keyword. R4's "fix on `main`" evidence does not apply to S2a, because S2a has no kind-(a) prerequisite (ADR §10 2026-12-15 (ii)) |
| G-9 | S2a-1 | §11.8 item 1: ban coverage (F3; C-23, C-24) | log: `cir::test_selfcheck_rows[SC-01]` to `[SC-50]` (54 IDs), every `cir::test_mutation[M-SC-*]` (19) and `cir::test_selfcheck_real_tree` |
| G-10 | S2a-1: loader. S2a-2: install source and the no-credentials clause | §11.8 item 2: anchor content, no credentials, offline | S2a-1 log: `cir::test_loader_rows[LD-06]`, `[LD-07]`, `[LD-09]` and `[LD-10]`, `cir::test_mutation[M-LD-ANCHOR]` and `[M-LD-BASESET]` (F5: the trusted glob set needs the base's agreement), and `cir::test_anchor_tree_refusals`. S2a-2 evidence: deferred to TD-2542-S2a-2 §13 |
| G-11 | S2a-2 | #2590: the §11.7 seeds are present | Deferred to TD-2542-S2a-2 §13 |
| G-12 | S2a-1 and S2a-2 | #2593 findings | CWE-427 (S2a-1): `cir::test_mutation[M-R1]` to `[M-R6b]`, `[M-R7]` (C-25, §4.2), `cir::test_d_interp_refuses_site_hook` (C-26) and `cir::test_runtime_isolation`. Protected code imports only allowed modules (S2a-1): G-9. REQ-2 tiers under the protected runner (S2a-1): G-2. The S2a-2 parts ("no `..` in a P2b suffix", the satisfiable mutation (a)) are deferred to TD-2542-S2a-2 §13. The tiers themselves are S2c's |
| G-13 | S2a-1 | ESC-1 = A | The `protected_surfaces.txt` diff is the one line plus its comment, and CODEOWNERS is regenerated. The PR body links ScottThurlow's own-account acceptance (#2593, 2026-12-11T20:18:32Z, "I accept ESC-1 option A, and I accept the D5.3 residual …") and quotes D5.3's "Residual A accepts" paragraph. Under #2637 security advisory S1, S2a-1 counts as a slice that "modifies any tracked file", so it re-cites the acceptance, even though the mechanical check (§11.8 item 7) is S2b's. S2a-2 re-cites the link too. The human approving each half confirms that the link resolves to that comment and that it is unedited |
| G-14 | S2a-1 | D4.7 condition | The follow-up issue for `run_tests_inner_loop.sh`'s whole-suite `"$PYTHON" -m pytest` exposure is filed before merge and linked |
| G-15 | S2a-1 | D5.2 | C1 to C5 are posted on #1276, and the comment is linked |
| G-16 | both | Nothing new ships | `framework_consumer_files.txt` and `hos_install.sh` are not in the diff. The S2a-1 shipped-file edits are the three in §3.3. S2a-2's diff is inside `tests/framework/install_refs/**` plus one prompt artifact |
| G-17 | both | The floor is exact | log: the PASS line shows `tests=<n> floor=<n>` with equal values, and `cir::test_required_ids_collected` passed. The evidence is the `ci`-mode log, and the `install_refs.ini` diff shows the same `floor_ci` (C-10 (e)) |
| G-18 | S2a-1 | TD-ESC-4 follow-up | The AGENT-IDENTITY.md §9 / `protected_surfaces.txt` header follow-up issue is filed before S2a-1 merges and linked in the PR body |
| G-19 | both | `required_ids` covers this table (MF-2, condition C-2) | The PR body shows the expansion: every node ID that this table cites for the half, ranges and wildcards expanded, plus every non-parametrised test function and every `test_mutation[...]` row in that half's catalogue. Each is in the `install_refs.ini` `required_ids` diff, and the PASS line's `required=<r>` equals the length of that list |
| G-20 | both | Wall time (S5) | The PR body quotes `wall_s` from the PASS line, and the measured `pr_readiness` duration. If the inner-loop runner time exceeds 60 s, or `pr_readiness` comes within 120 s of its 900 s cap, the PR body says so and the architect decides. **C-10:** the evidence is the `ci`-mode `wall_s`, plus the local `inner` `wall_s` (hard bound `timeout_s_inner = 180`). A `ci` `wall_s` over 600 is reported to the architect. **TD-Q-17 = B (§17):** the PR body also quotes one local `install-refs: PASS` line run under the per-run `$IR_PY`, and its provisioning time |
| G-21 | S2a-1 (S2a-2 adds the trusted-install site) | Bounded launches and internal-error refusals (R-1, R-3, R-5) | log: `cir::test_selfcheck_real_tree` (`SC-TIMEOUT` over every pinned site), `cir::test_selfcheck_rows[SC-46]` and `[SC-47]`, `cir::test_mutation[M-SC-TIMEOUT]`, `cir::test_runner_internal_errors_refuse` and `cir::test_runner_sigterm_kills_pytest_group` (R-F). The workflow diff shows `pip … --timeout 60` and the step-4 `TMPDIR` (R-7) |
| G-22 | S2a-1 | C-25 and the accepted residuals (Codex second review items 1 and 2, §4.2, §17) | log: `cir::test_mutation[M-R7]` `passed`. The PR body states that the provisioned CI venv holds no `.pth` file (§4.2), quotes §17's "Accepted residuals" block, and links ADR §11.5 D5.3. The human approving S2a-1 is the control for those residuals: a passing `install-refs-check` is not evidence against them |

## 14. Traceability

| Obligation | TD section | Half | Named test(s) |
|---|---|---|---|
| ADR §11.8 item 1 (ban) | §7.1 | S2a-1 | `test_selfcheck_rows[SC-01..SC-50]`; `test_mutation[M-SC-IMPORT, M-SC-FROMFORM, M-SC-NAME, M-SC-ATTR, M-SC-GETATTR, M-SC-SYSPATH, M-SC-SITE, M-SC-ALIAS, M-SC-SUBPROC, M-SC-DUNDER, M-SC-SUBSCRIPT, M-SC-PYTEST]` |
| ADR §11.8 item 2 (loader and exemption-3 source) | §1, §6.2, §6.3 | S2a-1 (loader); S2a-2 (install source): TD-2542-S2a-2 §14 | `test_loader_rows[LD-06, LD-07]`; `test_mutation[M-LD-ANCHOR]`; `test_anchor_tree_refusals` |
| ADR §11.8 item 3 (branch-protection order) | §4.7.1, §15 | S2a-1 | `test_branch_protection_contexts.py::test_hos_effective_required_contexts_are_pinned`, `test_install_refs_context_is_produced_by_its_workflow` |
| Architect round 2 condition C-2 (`required_ids` expansion) | §5.2, §13 | both | `test_required_ids_collected`; G-19 |
| #2636 N-3 (pytest import mode, `__init__.py`) | §1, §4.3, §11.3 | S2a-1 | `test_mutation[M-N3a, M-N3b, M-R2b]`; `test_n3_baseline`; `test_runtime_isolation` |
| ADR §11.8 item 9 / #2637 round-12 finding 1 | §13 (G-8) | both | the PR gate list (process); no code test |
| #2637 L-1 | §11.1 | S2a-1 | `test_mutation[M-L1]`; the sentinel assertion in every mutant leg; `test_selfcheck_real_tree` (`SC-SITE` exact sites and counts); `test_selfcheck_rows[SC-34]` |
| #2593 CWE-427 (trusted interpreter, `-I`) | §4.1, §4.2, §4.4 | S2a-1 | `test_mutation[M-R1, M-R2a, M-R2c, M-R4, M-R6b, M-R7]`; `test_runtime_isolation`; `test_d_self_refuses_unisolated` |
| #2593 code-review: protected code imports only allowed modules | §6.3, §7 | S2a-1 | `test_selfcheck_real_tree`; M-SC-* |
| #2593 code-review: REQ-2 tiers under the protected runner | §4.7, §5.1 | S2a-1 | `test_inner_loop_runs_the_protected_runner`; `test_install_refs_workflow_provisioning_is_pinned` (the tiers are S2c) |
| D4.7 m1 to m6 | §11.3 | S2a-1 | `test_mutation[M-R1..M-R6b]` |
| D4.7 M4 (CI job conditions) | §4.7.1 | S2a-1 | the §4.7.3 tests |
| D4.7 M5 (floor in the runner's reach); exact floor and required IDs (MF-2) | §4.5, §5.2, §7.3 | both | `test_mutation[M-R5a, M-R5b, M-R5c, M-R5d]`; `test_required_ids_collected`; G-17, G-19 |
| D4.7 paired controls: single-defence coverage (MF-11) | §10.7, §11.3 | S2a-1 | `test_mutation_rule_bijection` |
| D4.8 mutation list | §11.4 | S2a-1 | `test_mutation[M-SC-IMPORT (×2 seeds), M-LD-NORM, M-SC-MODE, M-SC-ATTR, M-SC-SYSPATH]` |
| D4.8 exemption 2 as amended (L-1) | §11.1 | S2a-1 | `test_selfcheck_real_tree` (`launch_sites`); `test_mutation[M-L1]` |
| D4.9 (one valid mutation per rule; matcher assertion) | §8.8, §11.2, §11.4 | both | `test_mutation_rule_bijection`; the matcher assertion in every `test_mutation` case |
| ESC-1 = A entry | §12 | S2a-1 | `test_codeowners_current.py`; G-13 |
| D-SELF (S1) | §4.1, §11.3 | S2a-1 | `test_d_self_refuses_unisolated` |
| Path control characters (S2) | §6.2 | S2a-1 | `test_anchor_tree_refusals` |
| Code review CR-1 | §7.4 | S2a-1 | `test_runtime_isolation`; `test_selfcheck_real_tree` |
| Code review CR-4, CR-5, CR-6 | §10.1, §5.2, §13, §8.8, §11.4 | both | `test_mutation[...]` (every row); `test_required_ids_collected`; G-19 |
| Security F3 | §7.1 | S2a-1 | `test_selfcheck_rows[SC-37..SC-45]`; `test_mutation[M-SC-ALIAS, M-SC-SUBPROC, M-SC-DUNDER, M-SC-SUBSCRIPT, M-SC-PYTEST]`; G-9 |
| Security F5 | §4.4, §4.8, §6.1, §6.3 | S2a-1 | `test_loader_rows[LD-09, LD-10]`; `test_mutation[M-LD-BASESET, M-SC-TIMEOUT]`; G-10, G-21 |
| Reliability R-1, R-3, R-5, R-6, R-7 | §4.1, §4.4, §4.7.1, §4.8, §6.1, §6.2, §11.1, §11.2 | S2a-1 | `test_selfcheck_rows[SC-46, SC-47]`; `test_mutation[M-SC-TIMEOUT]`; `test_runner_internal_errors_refuse`; `test_anchor_tree_refusals`; the §4.7.3 tests; G-21 |
| Condition C-10 (`ci` mode, `mutation` marker, per-mode floors and timeouts) | §4.1, §4.4, §4.7, §5.2, §17 | S2a-1 | `test_required_ids_collected` (per-mode set, marker equality); the §4.7.3 tests (`--mode ci`); G-17, G-20 |
| Condition C-11 (inner-loop `TMPDIR` guard) | §4.7.2, §17 | S2a-1 | `test_inner_loop_runs_the_protected_runner` |
| Condition C-12 (`SC-DUNDER`, no carve-out) | §7.1, §17 | S2a-1 | `test_selfcheck_real_tree`; G-9 |
| Condition C-23 (star imports; `SC-FROMFORM` prefix) | §7.1, §10.6, §17 | S2a-1 | `test_selfcheck_rows[SC-48]`; `test_mutation[M-SC-FROMFORM]`; G-9 |
| Condition C-24 (frame attributes; `.get`/`.pop`/`.setdefault`) | §7.1, §10.6, §17 | S2a-1 | `test_selfcheck_rows[SC-49, SC-50]`; `test_mutation[M-SC-ATTR, M-SC-SUBSCRIPT]`; G-9 |
| Condition C-25 (CWE-427: no `.pth` in site-packages) | §4.2, §10.1, §11.1, §11.3, §17 | S2a-1 | `test_mutation[M-R7]`; `test_d_interp_refuses_site_hook` (C-26); `test_inner_loop_runs_the_protected_runner` (TD-Q-17); `test_mutation_rule_bijection` (`D-INTERP` single-defence rows); G-12, G-22 |
| Condition C-27 (fake-pass payload writes the scratch floor and IDs) | §11.1 | S2a-1 (and TD-2542-S2a-2's §11.1) | `test_mutation[M-R1, M-R2a, M-R2b, M-R2c, M-R4, M-R7]` (each mutant leg would be INVALID without it) |
| TD-Q-17 = B as amended (per-run `$IR_PY`; R-A to R-E, S-2, S-3; CWE-367 trusted base with C-29 and C-30, 3.11+) | §4.7.2, §4.7.3, §17 | S2a-1 | `test_inner_loop_runs_the_protected_runner`; `test_run_tests_inner_loop.py::test_ir_py_*` (a) to (l); G-2, G-20 |
| Review round 2 R-F (interrupt kills the session group) | §4.8, §7.1, §11.3 | S2a-1 | `test_runner_sigterm_kills_pytest_group`; `test_selfcheck_rows[SC-47]`; G-21 |
| S-1, CWE-367/CWE-180 (requirements shape, private copy), code-review S-1 (marker directory) | §4.7.1, §7.3, §11.1, §11.2 | S2a-1 | `test_requirements_txt_shape`; `test_ir_py_*` (i); every runner `test_mutation` row's intact-leg marker check; G-2 |
| Accepted residuals (§17; ADR §11.5 D5.3) | §4.2, §4.3, §17 | S2a-1 | none: the control is the CODEOWNERS protected-surface human approval, not the check's status; G-13, G-22 |
| The S2a-2 obligations (N1, R1, N2, C4, MF-3 to MF-7, MF-12 to MF-18, C-1, C-3 to C-9, C-13 to C-22) and the S2c obligations C-8 and C-15 (C-17 is in §17 here) | TD-2542-S2a-2 | S2a-2, S2c | deferred to TD-2542-S2a-2 §14 |

## 15. Post-merge steps (§11.8 item 3)

**After S2a-1 merges.** The required context now exists on `main`. **ScottThurlow** (a human, not a bot: the script refuses `BOT_ACCOUNTS` callers) runs:
1. `scripts/framework/setup_branch_protection.sh thurlow-research/HumanOversightSystem --dry-run`, and checks that `install-refs-check` is listed "(from hos_required_contexts.txt)";
2. the same command without `--dry-run`.

The worker then confirms the live setting with a read of `GET /repos/{owner}/{repo}/branches/main/protection/required_status_checks` that lists the context, and records that response's live `strict` value; the context's strictness is governed by #2671 (CWE-367), not by this slice. It also records whether the response binds the context to a publisher (the `checks` entry's `app_id`, expected GitHub Actions) or by name only; publisher binding (CWE-345) is repo-wide and tracked with strictness in #2671. It records the confirmation on #2542, and later in the S2b PR body. S2a-2 can proceed before or after this step, because it is gated by its own human approval and runs the job either way.

**After S2a-2 merges.** S2b and S2c stay blocked until **both** of these are true: S2a-2 has merged, and the branch-protection confirmation above exists (ADR §10 2026-12-15 "Slicing"). The worker also:
- removes `needs-human` from #2636 and #2637, as their hold comments say ("when #2653's S2a PR merges"; with the split, that is S2a-2);
- closes in them what S2a discharged, with links to the tests, and leaves open what binds S2b and S2c;
- closes #2590 with a comment linking its rows, unless the S2a-2 PR closed it.

## 16. Delta hooks for S2b and S2c

The hooks on S2a-1's components. The hooks on S2a-2's components are deferred to TD-2542-S2a-2 §16.
- **S2b**:
  - adds the D3.2 constants, the D3.3 partition and the D3.4 real-tree closure as **check-directory** tests over `AnchorTree` (§6.2);
  - implements §11.8 item 7 and #2637 R2, R3 and L-2.

  Every new detection rule gets a §8.8 ID and one §11.4 row.
- **S2c**:
  - adds the REQ-2 tiers to the check directory;
  - **(C-17) settles `LD-BASESET` on the release anchor** (a two-parent merge commit on `main`), without trusting PR-added globs that the base lacks (§6.3, §17);
  - adds the release-step `--mode slow` call (§4.7.4) and raises `floor_slow`.

## 17. Rulings and conditions that govern S2a-1

Only what binds S2a-1; the full original §17 (at `6798c6ab2`) is posted on #2653, and numbers are kept. S2a-2-only and S2c-only conditions are deferred to TD-2542-S2a-2 §17, under §3.2's carry-over rule. **Where a condition below differs from the body text, the condition governs.**

**Human rulings (binding).**
- **ESC-1 = A and the D5.3 residual**: accepted by ScottThurlow on #2593, 2026-12-11T20:18:32Z (G-13).
- **Ruling A on #2653** (ScottThurlow, 2026-12-13): S2a has no `blocked_by` edge to #2636 or #2637; their S2a-bound items are PR acceptance gates (§13).
- **Ruling A on #2119** (standing human ruling): a branch too large for one full-range second review is split, not chunked. Applied here by the human-proxy on #2653; that is not itself a human approval.

**Architect rulings that govern S2a-1 (rounds 1 to 5).**
- **TD-ESC-3: APPROVED.** "Ships nothing" means no new shipped file and no consumer behaviour change (§3.3).
- **TD-ESC-4: APPROVED.** No AGENT-IDENTITY.md edit in S2a. The follow-up issue is filed before S2a-1 merges and linked (G-18, §12).
- **TD-ESC-5: AMENDED.** The split into S2a-1 and S2a-2 is taken, with the architect's file lists (§3).
- **TD-ESC-6: APPROVED.** Combined mutants for M-R2c and M-R3d, with identical plants and single-defence rows (§10.7, §11.3).
- **TD-ESC-1 and TD-ESC-2** (the N1 trust boundary and network isolation) bind S2a-2 and S2c: deferred to TD-2542-S2a-2 §17.
- **TD-Q-7: answered.** Per-half `required_ids` holds the gate-cited IDs plus every non-parametrised function, under C-2.
- **Round-5 readings beyond the letter that touch S2a-1: APPROVED as written** (§4.1, §4.4, §4.8, §6.3, §7.1, §10.1).
- **Verdict, round 5 of 5 (final).** S2a-1: **APPROVED_WITH_CONDITIONS** (C-2, C-10, C-11, C-12). Accepted residual from R-1: a descendant that calls `setsid` itself leaves the killed group; the `scratch_timeout_s + kill_wait_s + 30 ≤ timeout_s_job` ordering and the job's `timeout-minutes` are the backstop.

**C-2 (S2a-1 and S2a-2 coders; `required_ids`).** Each half's `required_ids` holds: every concrete node ID that a §13 gate cites for that half, with every range and wildcard expanded; every non-parametrised test function; and every `test_mutation[...]` row in that half's catalogue, whether or not a gate cites it. Catalogue instances that no gate cites need not be pinned. The PR body shows the expansion (G-19). Recorded in §5.2 and §13.

**C-10 (S2a-1; TD-Q-13, approved option A as amended).**
- (a) `--mode {inner|ci|slow}`. `ci` is the required CI job's mode. §4.7.1 step 4 and §4.7.3's assertion become `-I -B scripts/framework/run_install_refs.py --mode ci`. The inner loop (§4.7.2) keeps `--mode inner`. `_launch_one` (§11.1) keeps `--mode inner` for scratch runners.
- (b) `[pytest] markers` gains `mutation: launches a scratch runner or a trusted install`. Every test function that calls `launch_many`, `_launch_one` or `run_trusted_install`, directly or through a helper, carries `@pytest.mark.mutation`. In S2a-1 that is `test_mutation`, `test_n3_baseline`, `test_d_self_refuses_unisolated`, `test_runner_internal_errors_refuse`, `test_d_interp_refuses_site_hook` (C-26) and `test_runner_sigterm_kills_pytest_group` (R-F). S2a-2 adds the §9.4 functions.
- (c) Policy: `marker_inner = not slow and not mutation`, `marker_ci = not slow`, `marker_slow` empty. `floor_inner`, `floor_ci` and `floor_slow` are each exact. The new key `mutation_functions` lists, exactly, the function names that carry the marker. In `inner` mode, the required set the runner and `test_required_ids_collected` use is `required_ids` minus every entry whose function name (the text between `::` and any `[`) is in `mutation_functions`. In `ci` and `slow` mode it is all of `required_ids`. `test_required_ids_collected` also asserts, in `ci` and `slow` mode, that the collected functions carrying the `mutation` marker are exactly `mutation_functions`.
- (d) `timeout_s` is replaced by `timeout_s_inner = 180`, `timeout_s_ci = 900` and `timeout_s_slow = 900`. The `_launch_pytest` pin is `=1@timeout_s_inner,timeout_s_ci,timeout_s_slow`. An overrun is the exit-4 `TIMEOUT` line, with the mode's key named. `build_scratch` writes `scratch_timeout_s` into all three keys of the scratch ini.
- (e) The §13 evidence is the `ci`-mode job log. G-17 reads `floor_ci`. G-20 quotes the `ci` `wall_s`, and the local `inner` `wall_s` and `pr_readiness` duration. If `ci` `wall_s` exceeds 600, the PR body says so and the architect decides.

**C-11 (S2a-1; consequence of R-3's `D-TMP`).** `run_tests_inner_loop.sh`'s `_select_tmpdir` may leave `TMPDIR` unset (its case 4). The advisory inner loop must not then fail with `REFUSED [D-TMP]` where it only warns today. The §4.7.2 guard adds `-n "${TMPDIR:-}"`. When the runner and the check directory are present but `TMPDIR` is unset or empty, the wiring prints `  → install-refs check: TMPDIR unset, not run (advisory; CI runs it)` to stderr and contributes status 0. The runner's own `D-TMP` refusal stands, covering unset, empty and non-absolute values (§4.1 step 7; bounce-2 round). `test_inner_loop_runs_the_protected_runner` also asserts that the guard names `TMPDIR`.

**C-12 (S2a-1; `SC-DUNDER` scope).** `SC-DUNDER` gets no `super().__init__` carve-out. Exception and result types in check code and the runner (`GitError`, `AnchorRefused`, `LoaderRefused`, `Bounded`, `Result`, …) are written with no dunder attribute or name access. For example, `class GitError(Exception): pass`, raised with positional arguments and read through `.args[i]`, or a `typing.NamedTuple`/`dataclasses.dataclass`. `type(e).__name__` stays allowed (`__name__` is exempt). `test_selfcheck_real_tree` enforces this.

**C-17 (S2c obligation on an S2a-1 component; `LD-BASESET` on release anchors).** S2c's `--mode slow` release run usually anchors on a two-parent merge commit on `main`. There, `LD-BASESET` refuses globs added by that merge. S2c either anchors the release run on a commit where this cannot bite, or defines (in the S2c TD, for architect review) how the release run's trusted glob set is chosen. A rule that trusts PR-added globs without a base's agreement is not acceptable (§16).

**Design-PR review round 2 conditions on S2a-1**. Recorded after the architect's 5-round cap was spent, as bookkeeping, not a design round. A future review may only strengthen them.
- **C-23 (S2a-1; security R2-5, LOW, CWE-693; tightens `SC-FROMFORM`, §7.1).** Rule: `SC-FROMFORM` refuses every star import (`from X import *`, for any X). For `from os import <name>`, it applies the same `^(exec|spawn|posix_spawn)` prefix regex that `SC-ATTR` applies to the receiver `os`, in addition to the listed banned attributes. Row: SC-48 (§10.6). No new rule ID, so no new mutation row.
- **C-24 (S2a-1; security R2-6, LOW, CWE-693; tightens `SC-ATTR` and `SC-SUBSCRIPT`, §7.1).** Rule: `SC-ATTR`'s attribute set adds `_getframe`, `_current_frames`, `f_globals`, `f_builtins`, `f_back`, `gi_frame`, `cr_frame`, `ag_frame` and `tb_frame`, whatever the receiver; and a call to `.get`, `.pop` or `.setdefault` whose first argument is a `str` constant that `SC-SUBSCRIPT` would refuse as a subscript is an `SC-SUBSCRIPT` finding. Rows: SC-49 and SC-50 (§10.6). No new rule ID. Residual (the reviewer's): a denylist cannot be complete; the real boundary is the protected-surface human gate.
- **Coder note N-1 (reliability).** Where §4.1 and §5.2 still say `timeout_s`, read C-10 (d)'s per-mode key. The "as amended by C-10" pointers mark each site.
- **Coder note N-2 (reliability).** The `D-INTERNAL` catch-all covers steps 1 to 8. Wrap step 9 so that an exception outside the junit parse exits 1 with `FAIL [D-FLOOR]`, or 3 with `D-INTERNAL`, never with a traceback. Record the choice in the PR body.

**C-25 (S2a-1; added at the split; Codex second review item 2, CWE-427).** The runner refuses `[D-INTERP]` (exit 3) on a startup hook in the interpreter's site-packages, before pytest starts. It is fail-closed, with no allowlist or override (§4.2, widened by C-26). Test M-R7 (§11.3); gates G-12 and G-22. Confirmed by the architect on the split's design PR.

**Accepted residuals (Codex second review items 1 and 2, and CWE-829; ADR §11.5 D5.3).**
- **Item 1 (HIGH, CWE-345): the check runs from the PR's own tree.** The runner, the check directory, the workflow and `protected_surfaces.txt` are all read from the PR merge commit. So a PR can change the check that judges it. No design inside the check can remove this before #1276's read-only installed copy lands (ADR D5.1). **The control for this is the CODEOWNERS protected-surface human approval, not the check's status.** Every file that defines the check is a protected surface: `scripts/framework/**` (the runner, `protected_surfaces.txt`, `hos_required_contexts.txt`), `.github/workflows/**` (the job) and, from S2a-1, `tests/framework/install_refs/**` (§12). A PR that touches any of them needs ScottThurlow's approval under CODEOWNERS. `LD-BASESET` (§6.3) narrows one route, a PR-added glob, but it is not the control. A green `install-refs-check` on a PR that changes the check is not evidence that the change is safe.
- **Item 2's residual after C-25 (CWE-427).** A `.pth` already in the launching interpreter's site-packages has run in the runner process before C-25 reads the directory (§4.2). In CI the venv is provisioned outside the checkout from hash-pinned wheels by a protected workflow before any PR code runs (§4.7.1), so the residual is a local advisory run. That is the same C5 interim exposure that D5.3 already accepts (§6.1).
- **CWE-829 (Codex second review of the split, HIGH): the PR's own hash-pinned `requirements.txt` is installed and imported before `D-INTERP` and the shape test run.** In CI (§4.7.1 step 3) and in the local inner loop (§4.7.2), a PR can choose wheels whose code runs before any check verdict. Locally, the main suite already runs PR code as the same uid before this block (§4.7.2 S-3). The control is the same: `requirements.txt` is under `tests/framework/install_refs/**`, a protected surface (§4.7.1, §12), so CODEOWNERS approval precedes merge. Hardening only: the local shape check before pip (§4.7.2, exit 14).
- **CWE-829 (final second review, Codex): a same-uid checkout writer.** pytest collects `checkdir` in the working tree, so an untracked or modified `check_*.py` (or helper) is imported during collection. **Ordering:** the runner's `D-LAYOUT` (step 4) runs before pytest but refuses only `__init__.py` and symlinks; `SC-PRESENT` runs inside the session, after collection, so it turns the run red after the plant has run, not before. Controls: a writer who can add a file can equally edit the tracked runner or the main suite, which already runs PR code as the same uid locally (§4.7.2 S-3); CI uses a fresh checkout, so a plant there is a committed change to a protected path; locally it is D5.3's C5 exposure.
- **Where they are accepted.** All four fall under the residual ScottThurlow accepted with ESC-1 = A (ADR §11.5 D5.3, "Residual A accepts", 2026-12-11T20:18:32Z): until #1276 lands, a PR can change HOS code that later judges PRs, and the human gate on protected surfaces is the boundary. The S2a-1 PR body quotes this block (G-22) so that the approving human sees it.
- **Separately (bounce-2 round, CWE-639): no `concurrency` on the required workflow** (§4.7.1). Residual: rapid pushes run duplicate jobs, which costs CI minutes only; each run reports on its own head.

**TD-Q-17: ruled B (architect, design-PR review of the split, 2026-12-15), as amended in review round 2.** The inner loop runs the check under a `.pth`-free interpreter it provisions from `tests/framework/install_refs/requirements.txt`, as CI does (§4.7.2, §4.7.3). **Amendment (round 2: R-A to R-E, S-2, S-3):** per-run provisioning, no venv cache (§4.7.2, G-20).

**C-26 (S2a-1; architect, on C-25).** Widens C-25 to a base interpreter's site dirs and to `sitecustomize`/`usercustomize` hooks, which `site` imports under `-I` on `setup-python` builds (§4.2). Scratch venv: §11.3. Test: `test_d_interp_refuses_site_hook` (§11.3, G-12).

**C-27 (S2a-1, and binding on TD-2542-S2a-2's copy of §11.1; architect).** Round 5's fixed 1000-testcase payload failed MF-2's floor and `required_ids`. The payload now writes the scratch floor and IDs (§11.1).

**Review round 2 of the split (2026-12-15).** **Architect: confirmed**, adding the setuptools uninstall (exit 13, §4.7.2) and the 3.10+ unconditional closure (§4.7.1).

**Second review of the split.** **Architect: confirmed** (round 3), with **C-28**: a `paths()` consumer (TD-2542-S2a-2, S2b, S2c) refuses, never skips, a non-regular entry (§3.2 carry-over); `trusted_venv_prefix` is literal (§4.1).

**Final second review, round 1.** No condition text changes. **Architect: confirmed** (round 4).

**Final second review, round 2 (agy 1, 2; Codex CWE-367, CWE-345).** `time` joins `stdlib_common` (the one allowlist widening) and `SC-IMPORT`'s dotted-entry match is made explicit (§5.2, §7.1); CPython 3.11+ is required, by a `[D-INTERP]` refusal and a local `version` skip (§4.2, §4.7.2); local provisioning needs a trusted per-user base (§4.7.2, §4.7.3 (k)); §15 records publisher binding (#2671). No prior condition text changes. **Architect: confirmed** (round 5), with **C-29**: the private-group rule, failed `cd`/`stat`/`getent` is untrusted, and the `stat` stub (§4.7.2, §4.7.3), tightened by C-30.

**C-30 (S2a-1; security round 8, MEDIUM, CWE-367/CWE-863; carried under the spent architect cap, as C-18 was; fail-closed, may only be strengthened).** `getent group` lists supplementary members only, so a shared primary group (e.g. gid 100 `users`) has an empty member list and passed C-29. A group-writable ancestor is trusted only under §4.7.2's tests (1) to (4), and every directory from `/` to `_ir_base` also needs (5): no extended access or default ACL by the coreutils `ls -ld` mode string, an undeterminable result untrusted (bounce-2 round, Codex HIGH, CWE-863). Case: §4.7.3 (k); pins: `id -u`, `getent passwd`, `ls -ld --`, `ls (GNU coreutils)`, `ls (uutils coreutils)`. Residual: an account given that primary gid after the check, or one hidden by NSS enumeration limits. The operator host passes (checked 2026-12-15: two 0775 ancestors, gid 1000 = `id -g` = `id -u`, empty member list, one passwd account on gid 1000; on 2026-12-16 no ancestor showed `+`).

**Bounce-2 round (ruling B, 2026-12-16; PR #2679 bounce, proxy ruling 21:03Z).** Folded exactly eleven items; no decision reversed, C-30 only strengthened: (1) C-30 (5), the ACL probe (§4.7.2, §4.7.3 (k)); (2) no `concurrency` (§4.7.1, §4.7.3, residual above); (3) M-R6b pads the shorter source (§11.3); (4) host-independent scratch bases (§4.7.3); (5) (k)'s C-30 (3) and (4) failing subcases; (6) scratch git subcommands (§6.1); (7) "guarded block" (§4.7.3); (8) ADR §10 "C-25 to C-30"; (9) empty or relative `TMPDIR` refused (§4.1 step 7, §11.3 (iv), C-11); (10) §11.2's closed exception list (M-R5a to d, M-L1); (11) the guarded `mktemp` skip (§4.7.2, §4.7.3 (l)). The six coder SHOULD_FIX items stay with the coder.

**Open items (no decision needed now).**
- The exact pytest version and hashes (recorded in the S2a-1 PR).
- The probe module P for M-R2a. The coder picks it under the precondition guard.
- The measured floors and `required_ids` (G-17, G-19), under C-10's three modes.
- Wall time (G-20).

**Product boundary and startup gap.** No condition or amendment here changes consumer-visible behaviour, cost, topology, retention or operational burden. **Startup gap: no.** Nothing is built, so no sign-off is orphaned.

## 18. Places where ADR §11 was internally inconsistent or stale (resolved)

All seven were resolved in round 1 (ADR §10); history at `6798c6ab2`.

## Human Review Required

RISK: HIGH. S2a-1 adds a protected surface (`tests/framework/install_refs/**`), a required CI context, and a new interpreter-launching runner under `scripts/framework/**`.
CONFIDENCE: MEDIUM. Four areas carry the most uncertainty:
- the D4.7 paired controls depend on specific pytest and CPython behaviours; the precondition and validity guards make each a loud failure, not a silent pass;
- the bounded-launch, interrupt and `TMPDIR` behaviour is first exercised by the S2a-1 CI run;
- the floors and `required_ids` are measured at build, under C-10's three modes;
- C-25 to C-30, TD-Q-17 = B and the review amendments are first exercised by the S2a-1 build; the per-run venv adds local provisioning time (G-20).

Change classification: **clarifying** for the S2a-2 pointers; **additive** for C-25 to C-30, TD-Q-17 = B, the review amendments, the residual records and both second reviews' fixes (fail-closed refusals, red outcomes, bounds, advisory skips, tests; the only allowlist widening is `time`, §17). The `AnchorTree` and step-order fixes re-scope approved body text without a pass path (§17). No ADR decision changes. **Startup gap: no.**

BLAST RADIUS: after §15's branch-protection step the HOS repo's PR gate gains a required context. Consumers get nothing new (§3.3). Later S2 slices build on this runner, loader and harness.

**Questions for the human:** none of a product kind. The control for the accepted residuals (§17) is the human's protected-surface approval of each PR that changes the check; the S2a-1 PR body points the approver at that block (G-22).
