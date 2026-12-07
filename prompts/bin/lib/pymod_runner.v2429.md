# Prompt Artifact — bin/lib/pymod_runner.py (#2429 S3: tracked-only imports for the unsandboxed runner, CWE-427)

| Field | Value |
|---|---|
| **Generated file** | `bin/lib/pymod_runner.py` (new: the isolated module runner, moved out of `bin/hos-cron`, with a tracked-only meta-path finder and an audit hook), `bin/hos-cron` (anchor resolution, runner arrays, self-check, OSR `PYTHONPYCACHEPREFIX`, trusted-checkout untracked-code check), `scripts/automation/lib/overseer_second_review.py` (`_trusted_checkout` untracked-code check), `scripts/automation/lib/untracked_code.py` (round 2: the one shared untracked-code check), `scripts/framework/framework_consumer_files.txt`, `tests/automation/` |
| **Description** | #2429 item 2. S1 left a residual: the root finder sits at the end of `sys.meta_path` and claims only the top-level package, so untracked files *inside* `scripts/` (a package directory shadowing a tracked module, or a new module) still resolve via the default PathFinder and run with the App token. S3 enforces the human's invariant: a privileged hos-cron Python process resolves imports only from the stdlib, site-packages, or files tracked at the verified commit (the `origin/main` SHA hos-cron resolves itself). Design: `docs/v0.7.0/TD-2429-S3-tracked-only-imports.md` (architect-approved iteration 2). |
| **Date** | 2026-12-07 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surface `bin/**`; security fix) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Implement #2429 slice S3 (item 2, CWE-427) exactly as specified in
docs/v0.7.0/TD-2429-S3-tracked-only-imports.md (architect-APPROVED at iteration 2;
read the whole file, including both "Architect review" sections — the iteration-2
in-place corrections and binding guidance are part of the spec). Branch
worker-2429-import-path-tracked-only-261207015002-752803 is checked out.

Context: issue #2429 (`bash bootstrap/query_issues.sh --app worker --issue 2429 --full`
and `--comments 2429`); the S1 runner is bin/hos-cron:392-412 and its tests are
tests/automation/test_hos_cron_isolated_python.py.

Binding requirements (from the TD; do not widen scope):
- Move the runner to bin/lib/pymod_runner.py with argv <repo_root> <anchor> <module> ...;
  tracked set = regular files in the anchor commit's tree (git --no-replace-objects
  ls-tree -r -z --full-tree, GIT_* stripped); finder at END of meta_path claims the run
  package + submodules from the tracked set only; packages get empty __path__; source-only
  loader; audit hook on open/import only, bound at install time, mode-agnostic, refuses
  untracked code files and repo .pyc reads; exit 78 on every fail-closed case in the TD
  (bad anchor, git failure, interpreter under repo root, ...); --self-check mode.
- bin/hos-cron: _hos_pymod_set_anchor at array definition and right after its fetch (~1667),
  set -e guarded per the architect's iteration-2 corrections; self-check with the guarded
  form; OSR phase exports PYTHONPYCACHEPREFIX to a 0700 dir under $_OSR_SCRATCH (elif ! mkdir
  → existing rc 75 path); trusted-checkout check adds the exact §4 `git -c core.fsmonitor=false
  ls-files -z --others` pathspec command. Same §4 check in overseer_second_review._trusted_checkout.
- Add bin/lib/pymod_runner.py to the consumer files list.
- Tests per the TD test plan (static S-*, dynamic D-*, T-5, set -e guard static test); no
  module-name lists for the invariant tests; keep and adapt the S1 tests (git-init fixture,
  anchor arg).
- Report in your final message: the -I/-E subprocess grep and the in-process data-read grep
  results. If the grep finds a child process that imports repo modules, STOP and report —
  do not widen the slice.
- Run the new/changed test files and tests/automation/test_hos_cron*.py and make them pass.
- Commit in small logical commits with this trailer block on every commit (one contiguous
  block at the end of the message, no blank lines inside it):
    Prompt-Artifact: prompts/bin/lib/pymod_runner.v2429.md
    AI-Model: claude-opus-5-5
    AI-Risk: HIGH
    Supervised-by: ScottThurlow
    Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Do not push. Do not use git stash or switch branches.
```

## Fix round 2 (2026-12-07)

The coder was dispatched again with the security, reliability and ops findings of round 1 (symlink bypass of the audit hook, nested git repo, untracked symlink to a directory, `ctypes.dlopen`, dropped audit events, undiagnosable untrusted-checkout). The brief required: the hook judges lexical and real paths; the duplicated bash and Python pathspec checks are replaced by ONE tracked implementation called from both sites (bash through `"${_HOS_PYMOD[@]}"`); it refuses untracked code suffixes, any untracked symlink and any nested git repo; it uses `git -c core.fsmonitor=false ls-files -z --others --directory --no-empty-directory` with a bounded walk that fails closed; it returns a reason and a sanitized path sample; `_audit` fails fast once the runner refused; the OSR check is time-bounded; the TD is amended. Design: `docs/v0.7.0/TD-2429-S3-tracked-only-imports.md` ("Implementation round 2").

Final round (2026-12-07, re-adopted cycle, commits 3ab47d775/26a10920f/1750d9dcc): the coder was dispatched with the four residual items from the chunked agy second review at 8f39ada12. The brief required: (1) the hook's `import` event ignores only a `None` filename; a str/bytes/PathLike filename is normalized with `fspath`/`fsdecode` and judged; anything else is refused; (2) the trust check runs when EITHER the lexical or the real view has a code suffix once either view is under root (closing `root/x.txt -> outside/evil.py`); (3) `scripts.automation.lib.untracked_code` is added to the integration ENTRY_POINTS; (4) the absent-name plant test removes the directories it creates, deepest-first. Each new refusal test had to fail against the old hook. unit-test then added tests pinning the symlink (`lexical == real`), bare-soname dlopen, dot-segment and PathLike decisions, and technical-design aligned TD §3 step 2.
