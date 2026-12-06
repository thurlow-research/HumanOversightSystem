# Prompt Artifact — bin/hos-cron (#2429 S1: isolated Python invocation, CWE-427)

| Field | Value |
|---|---|
| **Generated file** | `bin/hos-cron` (an isolated module-runner helper; `-I` on every unsandboxed Python call), `tests/automation/` (a static guard plus a behavioral stdlib-shadow test) |
| **Description** | `bin/hos-cron` runs Python unsandboxed while holding the role's App token. `python3 -m` and `python3 -c` put the cwd (the clone root) first on `sys.path`, so an untracked stdlib-shadow file such as `json.py`, planted by a sandboxed model session in cycle N, runs with the token in cycle N+1. S1 covers #2429 items 1 and 3. Item 2 (untracked `*.py` in the trusted-checkout check) and item 4 (vendor-CLI env allowlist) are later slices. |
| **Date** | 2026-12-06 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surface `bin/**`; security fix) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2429 slice S1 (items 1 and 3 only), CWE-427, on branch
worker-2429-hos-cron-isolated-python-261206005001-4076367 (already checked out, cut from origin/main).
Read `bash bootstrap/query_issues.sh --app worker --issue 2429 --full` for the full issue.

PROBLEM. bin/hos-cron runs Python UNSANDBOXED while holding the role's GitHub App token.
`python3 -m pkg.mod` and `python3 -c '...'` put the cwd ('' / the clone root) at sys.path[0],
ahead of the stdlib. Sandboxed model sessions can write untracked files anywhere in the clone,
so a planted `<clone>/json.py` (or tempfile.py, secrets.py, ...) runs with the token next cycle.

FIX (S1):
1. Add ONE helper near the top of bin/hos-cron, defined before its first use (in_progress clear
   at ~line 407 and _audit at ~line 451 use it). It runs a repo module with the repo root AFTER
   the stdlib and site-packages and never puts cwd or a script dir on sys.path:
     python3 -I [extra python opts such as -u] -c 'import runpy, sys; root = sys.argv.pop(1);
       mod = sys.argv.pop(1); sys.path.append(root); sys.argv[0] = mod;
       runpy.run_module(mod, run_name="__main__", alter_sys=True)' "$REPO_ROOT" <module> <args...>
   (The shape is a suggestion; the invariants are what matter. -I works on Python 3.10, our floor:
   isolated mode removes the script dir/cwd from sys.path. Do NOT use PYTHONPATH, which also sits
   ahead of the stdlib, and do not rely on -P, which is 3.11+.) Keep each call site's existing
   `cd "$REPO_ROOT"`, timeout/bound wrappers, `-u`, redirections and exit-code handling unchanged.
   Only the interpreter invocation changes.
2. Convert EVERY unsandboxed `python3 -m ...` site in bin/hos-cron to the helper. Today:
   in_progress clear (~407), _audit -> scripts.automation.lib.cycle_log (~451),
   select_work_candidates (~1529), readopt (~1830, ~1984, ~2046; these use -u),
   overseer_second_review mark-hold-label (~2582) and run (~2677). Re-grep; don't trust the list.
3. Add -I to every `python3 -c` site (~276, ~1052, ~1066, ~1399-1403, ~1609-1611, ~3175, and any
   others). Verify each inline program uses only the stdlib. `python3 -I <abs path>.py` sites are
   already isolated; leave them.
4. -I also implies -E (PYTHON* env vars ignored) and -s (no user site-packages). For EACH module
   converted in item 2, check that its imports (transitively, the parts actually reached) need
   nothing from PYTHONPATH or the user site-packages, and that it reads no PYTHON* env var it depends
   on. If any module genuinely needs a user-site package, STOP and report it as a design question;
   do not drop -I for it.
5. Static guard test (#2429 item 3): a test that reads bin/hos-cron and fails on any non-comment
   line that invokes python3 / python without -I (a bare `python3 -m`, `python3 -c`, or
   `python3 <script>`), naming the line. Make sure it is not trivially bypassed by line
   continuations or by a `$(...)` / `${...}` prefix.
6. Behavioral test: in a tmp dir (tmp_path / mktemp; the suite enforces zero leaked temp), plant a
   stdlib-shadow module (e.g. json.py or another module the target imports) that writes a marker
   when imported. Run the helper exactly as hos-cron runs it, with cwd = that dir and REPO_ROOT
   pointing at the real repo (or a minimal fake package under the planted root). Assert that the
   marker is NOT written and that the target module still ran (argv passed, exit code propagated,
   `__main__` semantics). Also cover a non-shadowing untracked top-level module: since the root is
   appended after the stdlib, it may resolve only for names nothing earlier provides. Document that
   residual in a test comment; #2429 item 2 closes it later. Find hos-cron's existing test harness
   (tests/automation/test_hos_cron*.py) and reuse its approach for extracting or running the helper
   rather than inventing a new one.
7. Run `bash scripts/framework/run_tests_inner_loop.sh` (the full suite must stay green, including
   the existing hos-cron tests that stub python / modules) and
   `bash scripts/oversight/run_gates.sh` on your changed files. Fix black/shellcheck findings.

CONSTRAINTS: change only bin/hos-cron and tests (plus this prompt artifact, which already exists).
No other scripts, no .claude/agents, no docs unless a doc states the exact old invocation and is
now wrong. Never use git stash, git checkout or git reset; never push. Commit on this branch, with
this exact contiguous trailer block at the end of each commit message (no blank lines inside it):
Prompt-Artifact: prompts/bin/hos-cron.v2429.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

Self-flag per AGENTS.md (RISK / CONFIDENCE / BLAST RADIUS) in your final reply, and list every
call site converted with its new line number.
```

## Revision: overseer bounce (absent-module fallthrough)

Finding: appending the repo root to sys.path still let an untracked root file satisfy an import of a
module ABSENT on the host (subprocess.py does `try: import msvcrt except ModuleNotFoundError`; a planted
msvcrt.py would run with the role's App token). Instruction given: replace `sys.path.append(root)` with a
meta-path finder at the END of sys.meta_path that resolves from the repo root only when `path is None`
and the name equals the run module's top-level package (`mod.partition(".")[0]`), delegating to
`importlib.machinery.PathFinder.find_spec(name, [root])`; root never on sys.path; Python 3.10 compatible.
Tests added: planted msvcrt.py via subprocess, generic absent module, root not on sys.path, submodules
still resolve. Untracked files inside the `scripts/` package remain out of scope (#2429 item 2).

## Bounce #2 re-entry (agy namespace-shadow finding)

Finding: if `<root>/<top>/` is a PEP 420 namespace dir (no `__init__.py`), FileFinder prefers a
top-level `<root>/<top>.py` over it, so a planted `<top>.py` returned by the root finder would run
(unsandboxed, with the App token) before runpy failed on the submodule. Change: the finder now
returns the `PathFinder.find_spec(name, [root])` result only when it is a package spec
(`submodule_search_locations is not None`), else None (fail closed; ModuleNotFoundError is the
acceptable outcome). Gating (`path is None and name == top`), `-I`, and append-last are unchanged.
Tests added in TestFinderScope: namespace package + planted `<top>.py` (marker absent), namespace
package still runs, bare planted `solo.py` not run.

- Pre-existing test `test_residual_untracked_toplevel_module_resolves_for_unshadowed_names` was
  inverted into `test_untracked_toplevel_module_is_not_run_even_as_the_run_module`: the
  package-only rule removes the previously documented residual, so a planted top-level module can
  no longer run even as the run module itself.
- Commit ea3d37e98 added `TestRootFinderAbsentTopLevel::test_missing_run_package_fails_with_module_not_found_not_attribute_error`,
  killing the mutant that drops `s is not None` (an absent run package must fail with
  ModuleNotFoundError, not AttributeError).
- The security guarantee of `test_planted_toplevel_module_cannot_shadow_a_namespace_package` is
  its marker-absent assertion (the planted module never executed).
