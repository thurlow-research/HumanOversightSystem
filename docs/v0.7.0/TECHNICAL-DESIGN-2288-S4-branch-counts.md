# TECHNICAL-DESIGN-2288-S4: branch-count cycle-log line — `readopt branch-counts` (#2288 slice 4, child of #2285)

**Status:** APPROVED (architect, 2026-11-09). Q1 ruled A plus a `local_recorded=` sub-count, and Q2 ruled accept-and-document (§9). Five defects were corrected in place (§10).
**Binding input:** #2288 item 4 and #2285 item 3: "export `hos_local_branches{role}` and `hos_remote_stray_branches` (#2282), with an alert above a small threshold. Until #2282 lands, print a cycle-log line with the counts." #2282 (logging/metrics API, v0.7.4) has **not** landed, so this slice is the cycle-log line, a threshold WARN and one audit event. The parent acceptance, "counts stay at zero across a week of cycles", means the line must be greppable and its format stable. TD-2286, TD-2288-S1, S2 and S3 (all APPROVED) stay in force, and this document overrides none of them.
**Change class:** additive. A new read-only subcommand plus one new fail-open `bin/hos-cron` step. No existing subcommand, line format or decision changes. No startup gap: item 4 was always scheduled after the reapers it measures, and no code was built against a contract this changes, so every prior sign-off stands.
**Contract only.** This document contains no implementation.

```
RISK: MEDIUM — the slice touches bin/hos-cron (protected surface, bin/**) on the
      path every worker and overseer cycle runs. The new step is read-only and
      fail-open, and it is bounded by a timeout.
CONFIDENCE: HIGH — it reuses the existing listing helpers unchanged and makes
      no deletions. The architect ruled on both open points (§9).
BLAST RADIUS: cycle log text, one audit record per cycle that reaches the step,
      and wall-clock time of at most one bounded ls-remote plus one paginated
      open-PR listing per worker cycle. No ref writes and no GitHub writes.
```

## Human Review Required
- **Protected surface.** `bin/hos-cron` matches `bin/**` (`scripts/framework/protected_surfaces.txt:26`), so the PR needs CODEOWNER human approval at any tier.
- **The WARN will fire at once in the Worker clone.** The clone holds about 30 parked or escalated local `worker-*` branches by design. With the default threshold of 5, every worker cycle will print the WARN until those branches are resolved. This is intended (§9 Q1). Nothing in `bin/`, `scripts/` or `bootstrap/` scrapes `WARN:` lines, so the WARN raises no notification and blocks nothing. The `local_recorded=` sub-count separates deliberately parked branches from true orphans.

---

## 0. Scope

| In (this slice) | Out |
|---|---|
| `readopt branch-counts`: read-only, prints one `BRANCH-COUNTS` line (§1–§3) | Metrics export `hos_local_branches{role}` / `hos_remote_stray_branches` (#2282, v0.7.4) |
| A `bin/hos-cron` step after `reap-landed`, run by the worker and overseer roles (§4) | Cron wiring of `reap-orphans --remote-scope all` (bound by TD-2288-S1 §8 to a human ruling) |
| Audit event `cycle-branch-counts`, threshold WARN (§5) | Any deletion, by any path |
| Tests (§6), docs (§7) | Human-clone counting (`bin/hos-human` is not wired) |

## 1. Subcommand

```
python3 -m scripts.automation.readopt branch-counts --role <role> [--threshold N] [--local-only]
```

- `--role` is required. argparse `choices=("worker", "overseer", "human")`. It is a label only and changes nothing but the output.
- `--threshold` defaults to `5`, parsed with the existing `_non_negative_int`.
- `--local-only` skips the whole remote phase: no `_remote_ops`, no ls-remote and no GitHub call. The report shows `remote=skipped`.
- **Function:** `branch_counts(repo, *, role, threshold=5, local_only=False, remote_heads=None, pulls=None, slug=None) -> int`. It has the same injection seams as `reap_orphans`: `RemoteHeads`, `PullsLookup` and slug. When a seam is `None`, the production default is built.
- **Never deletes.** The function must not call `_push_delete`, `_delete_branch`, `git branch -D`, any `push`, or any GitHub write. The only remote-runner command allowed is `ls-remote`.
- **Exit code is always 0** once the `BRANCH-COUNTS` line has been printed, unknown counts included. Exit 2 is kept for argparse usage errors. An uncaught crash is the only other way to get a non-zero exit, and the caller handles it (§4).
- Module docstring: add the subcommand blurb and the Usage line. Update the exit-code paragraph to say "`branch-counts` always exits 0".

## 2. Count definitions

**Local count (`local`).**
- **Source:** one call, `git for-each-ref --format=%(refname) refs/heads/`. Strip the `refs/heads/` prefix from each line.
- **Excluded:**
  - `is_protected_branch(name)`, which covers `main`, `audit-log`, `release/*` and `audit/*`;
  - the current branch (`symbolic-ref --quiet --short HEAD`). **rc 0** names the branch. **rc 1** means a detached HEAD, which is a normal state, excludes nothing and is *not* a failure. Any other rc (for example 128) is a failure. Do not reuse `_current_branch` here: it maps every non-zero rc to `""` and cannot tell detached from failed;
  - any branch checked out in **another** worktree, from one `git worktree list --porcelain` call, parsed as `branch refs/heads/<name>` lines (the same token `_checked_out_in_worktree` matches). These are in use, for example interactive worktree sessions. The main worktree's line subsumes the current-branch exclusion; keep both, since they are cheap and explicit.
- **Counted:** everything else, including recorded, parked and unrecorded branches. It is a raw inventory, not a "stray" judgement, and it needs no network.
- **On failure:** if `for-each-ref` fails, print `local=unknown`. A `symbolic-ref` failure (rc not in {0, 1}) or a `worktree list` failure also gives `local=unknown`, because the count must never be silently over- or under-stated.

**Recorded sub-count (`local_recorded`, §9 Q1).**
- **Definition:** the number of branches counted in `local` that have at least one ownership record. The records come from `read_records(store_dir(git, repo))`, which is local files only, with no network. So `local_recorded ≤ local`, and `local − local_recorded` is the unrecorded (orphan-candidate) inventory that `reap-orphans` targets.
- **On failure:** if `store_dir` raises `GitError`, print `local_recorded=unknown`. `read_records` already skips unreadable records. If `local` is `unknown`, then `local_recorded` is `unknown` too.
- **Never sets `over`.** It is a breakdown of `local`, not a third alerted count.

**Remote stray count (`remote`).**
- **Formula:** `S = H − P − O`, where:
  - `H` is the names from one `_ls_remote(run, url, "refs/heads/*")` call, which is TD-2288-S1's verified all-heads pattern;
  - `P` is the names where `is_protected_branch` is true;
  - `O` is the `head.ref` keys of `_index_pulls(pulls("open"), slug)`, which covers same-repo open PRs only. A fork PR never shields a head.
- **Unsafe names count.** Names that fail `_SAFE_NAME_RE` are counted and are never printed. The line carries counts only and no branch names, so it has no log-injection surface (CWE-117).
- **Open PRs only.** The pulls call is `pulls("open")`, not `"all"`. `github.list_all_pulls` allows an empty `state=open` result (only `state=all` raises on empty), so a repo with no open PRs correctly gives `O = ∅`.
- **Any failure gives `remote=unknown`, never 0.** This covers:
  - `_remote_ops` returning `None`: no origin, an unsupported scheme, or `GH_TOKEN` unset. Its existing WARN line is printed.
  - `GitError` from `_ls_remote` or `_slug_from_origin`.
  - Any exception from `pulls`, such as `GitHubError` or a timeout.

  In every case the line still prints, with the local count intact.
- **Read-only:** `remote=skipped` with `--local-only`.
- **Accepted transient:** a head pushed seconds before its PR is opened counts as 1 for one cycle. That stays below any sensible threshold, so no grace window is applied. Using a grace window would need commit dates and make the count less stable.

## 3. Output contract

There is exactly one report line, and its field order is fixed (it is the contract, as A8 is for reap lines):

```
BRANCH-COUNTS role=<role> local=<N|unknown> local_recorded=<N|unknown> remote=<N|unknown|skipped> threshold=<N> over=<0|1>
```

- `over=1` if and only if at least one **known** count of `local` or `remote` is strictly greater than `threshold`. `local_recorded` never sets it. `unknown` and `skipped` never set `over`. An unknown count is its own signal, and it does not raise an alert.
- When `over=1`, a second line follows:
  `WARN: branch count above threshold role=<role> local=<…> local_recorded=<…> remote=<…> threshold=<N> (#2288)`.
- Any other output is limited to the existing `WARN:` lines from the reused helpers. Every printed string goes through `_redact`, and no token can appear.
- Grep for the week-long acceptance: `grep -h 'readopt: BRANCH-COUNTS ' <cycle logs>`.

## 4. `bin/hos-cron` wiring

- **Placement:** directly after the `reap-landed` block (after its closing `fi`, currently `bin/hos-cron:1738`) and before the diverged-main check. The worker's count therefore reflects the state after the reap.
- **Guard:** `[[ ( "$ROLE" == "worker" || "$ROLE" == "overseer" ) && -f "$REPO_ROOT/scripts/automation/readopt.py" && "${HOS_BRANCH_COUNTS:-1}" != "0" ]]`.
- **Role arguments:**
  - worker: `--role worker`, full run.
  - overseer: `--role overseer --local-only`. Both clones share one remote, so the remote is counted once per worker cycle. That matches the unlabelled `hos_remote_stray_branches` metric.
- **Threshold:** `HOS_BRANCH_COUNT_WARN`, from the environment only (for example on the crontab line), default `5`. `bin/hos-cron` does not source `config.sh`, so a `config.sh` value would be silently ignored. Neither the docs nor the code may claim one is read. If the value is not `^[0-9]+$`, the step prints `WARN: invalid HOS_BRANCH_COUNT_WARN — using 5 (#2288)` and uses 5.
- **Bound:** its own array `_BC_BOUND`, using `timeout --kill-after=10 90` or `gtimeout`, built the same way as `_RO_BOUND`. It does not reuse `_RO_BOUND`, which is only set inside the worker-only block. Ninety seconds covers the 60 s ls-remote timeout plus one 30 s gh attempt. It does **not** cover a degraded GitHub. `github.py` retries up to 3 times at 30 s each, with exponential backoff, so a failing listing can run past the bound. That case falls deliberately into the fail-open path (`reason=rc=124 timeout`, both counts `unknown`), and the local count is lost for that cycle. This is accepted: do not raise the bound, because the step's per-cycle cost matters more than one cycle's count during an outage. Use `python3 -u` so a line already printed survives a kill.
- **Output handling:** echo every output line as `$LOG_PREFIX readopt: <line>`, the same as `reap-landed`. Parse the report line with an **anchored** regex:
  `_BC_RE='^BRANCH-COUNTS role=(worker|overseer) local=([0-9]+|unknown) local_recorded=([0-9]+|unknown) remote=([0-9]+|unknown|skipped) threshold=([0-9]+) over=([01])$'`
  Only the **first** fully matching line is used, and only if its `role` capture equals `$ROLE`. A later matching line, or a role mismatch, is echoed but never audited. A mismatch on the first match is treated as `reason=no-report`.
- **Fail-open:** if the process exits non-zero, or no line fully matches (crash, timeout, garbage), print `$LOG_PREFIX WARN: readopt branch-counts failed (rc=<N>[ timeout]) — continuing (#2288)` and continue. The step never changes the cycle's exit status, never `exit`s, and runs with `|| _bc_rc=$?` in the same way as `_ro_rc`.
- **Reach (stated, not changed):** the step runs only on cycles that get past the work-selection early exits. For the worker those are `hos-cron:1418` and `:1496`; for the overseer, `:1523`, `:1529` and `:1561`. Idle cycles print no count line. This is ruled acceptable (§9 Q2) and must be stated in the `docs/CRON-SETUP.md` subsection.

## 5. Audit event

`_audit cycle-branch-counts "role=<r>" "local=<v>" "local_recorded=<v>" "remote=<v>" "threshold=<n>" "over=<0|1>"`. It is emitted exactly once per run of the step:
- **Match:** the values come from the `_BC_RE` capture groups only, never from raw output. `role` is `$ROLE`.
- **No match or non-zero rc:** `local=unknown local_recorded=unknown remote=unknown over=0`, plus `"reason=rc=<N>[ timeout]"` or `"reason=no-report"`. `threshold` is the value the step passed.

Add `cycle-branch-counts` to the event list in the `scripts/automation/lib/cycle_log.py` module docstring. No code change is needed there, because there is no event allowlist.

## 6. Tests

**`tests/automation/test_readopt.py`** (existing `repo` fixture with a bare-repo origin; `pr()` and `fake_pulls` helpers):

| # | Setup | Expect |
|---|---|---|
| C1 | Locals `main`, current branch, `a`, `b`, `release/x`; no remote strays | `local=2 remote=0 over=0`, exit 0 |
| C2 | Branch `w` checked out in a second worktree | `w` is not counted |
| C3 | Remote heads `main`, `audit-log`, `fix/open` (open PR), `fix/stray`, `worker-1-x` (closed PR) | `remote=2` |
| C4 | Open PR from a fork with `head.ref == "fix/stray"` | `fix/stray` is still counted |
| C5 | `pulls` raises `GitHubError`; separately, `remote_heads` raises `GitError`; separately, `GH_TOKEN` is unset with a github origin | `remote=unknown`, `local` is still numeric, `over` comes from local only, exit 0 |
| C6 | `--local-only` | `remote=skipped`. A recording `remote_heads` and `pulls` are never called |
| C7 | local = threshold, then threshold+1; `--threshold 0` with one stray | `over=0`, then `over=1` with the WARN line; `over=1` |
| C8 | Recording `git` runner and a spy on `_push_delete`/`remote_delete` | No `push`, `branch -D` or `update-ref` argv; refs are byte-identical before and after |
| C9 | A remote name starting with `-` and a non-ASCII remote name | Both are counted. Neither appears in any output line, and the report line matches `_BC_RE` |
| C10 | `for-each-ref` fails | `local=unknown`, line printed, exit 0 |
| C11 | Report-line format | Matches `_BC_RE` (copied from `bin/hos-cron`, as `RO_EVENT_RE` is), so the regex and the output cannot drift apart |
| C12 | Locals `a` (with an ownership record), `b` (no record), current branch with a record | `local=2 local_recorded=1`. With `local=6 local_recorded=6 --threshold 5`, `over=1`, so recorded branches still count toward `over` (Q1 = A) |
| C13 | Detached HEAD (symbolic-ref rc 1); separately, a runner returning rc 128 for symbolic-ref | Detached: `local` is numeric and nothing is excluded. rc 128: `local=unknown local_recorded=unknown` |
| C14 | `store_dir` raises `GitError` | `local` is numeric, `local_recorded=unknown`, exit 0 |

**`tests/automation/test_hos_cron.py`** (existing `cron` fixture; install a stub `scripts/automation/readopt.py` module that prints canned output and exit codes, following the `in_progress.py` stub precedent at `test_hos_cron.py:2453`). The stub must **dispatch on its subcommand**, because worker cycles also invoke it for `reap-landed`. It answers `reap-landed` with no output and rc 0, and records each argv to an invocation log. The fixture repo has no `readopt.py` by default, so the `-f` guard skips the new step in every existing test and no current test changes behaviour:

| # | Setup | Expect |
|---|---|---|
| H1 | Worker cycle, stub prints a valid line | `readopt: BRANCH-COUNTS role=worker …` in the log, one `cycle-branch-counts` record with matching fields, invoked with `--role worker` and without `--local-only` |
| H2 | Overseer cycle with an actionable PR | Invoked with `--role overseer --local-only` |
| H3 | Stub exits 1, then a stub that sleeps past the bound, then a stub that prints garbage | WARN `branch-counts failed`, audit `local=unknown remote=unknown`, cycle continues and `claude_ran()` |
| H4 | `HOS_BRANCH_COUNTS=0` | Not invoked, no audit record |
| H5 | `HOS_BRANCH_COUNT_WARN=abc` | WARN line, invoked with `--threshold 5` |
| H6 | Worker cycle | The step runs after `reap-landed` (order of the stub invocation log) |
| H7 | Stub prints a forged line (`… over=1; rm -rf` / an embedded newline) | No audit record carries non-matching text |
| H8 | Worker cycle; stub prints two valid lines, then separately one valid line with `role=overseer` | Exactly one audit record, from the first line. The role mismatch gives `reason=no-report` |

## 7. Files

| File | Change |
|---|---|
| `scripts/automation/readopt.py` | `branch_counts`, subparser, docstring |
| `tests/automation/test_readopt.py` | C1–C14 |
| `bin/hos-cron` | §4 step and §5 audit (protected) |
| `tests/automation/test_hos_cron.py` | H1–H8 |
| `scripts/automation/lib/cycle_log.py` | Docstring event entry only |
| `docs/CRON-SETUP.md` | Short "Branch counts" subsection: line format, both env vars (env only, not `config.sh`), the grep, and the fact that idle cycles emit no line (Q2) |
| `prompts/scripts/automation/readopt.md` | Add the subcommand to the file's prompt record, if that file is maintained per change (coder checks its convention) |
| this TD | |

That is eight files, within the 15-file cap.

## 8. Risk notes

- **Read-only by construction.** C8 asserts it, and the only remote-runner command is `ls-remote`.
- **Cost.** Each worker cycle that reaches the step adds at most one ls-remote and one open-PR listing (pages of 100, usually one), bounded at 90 s. Overseer runs are local-only, with no network.
- **Failure mode.** The worst case is a missing or `unknown` line plus a WARN. The cycle outcome never changes.
- **Format stability.** C11 and H1 pin the line. #2282 will later read the same counts, and this line can then be kept or retired by that slice.

## 9. Architect rulings (2026-11-09)

Both questions are technical calls within architecture authority. Neither changes user-visible behaviour, cost model, topology, retention or operational obligations: the WARN is log-only, and no tooling scrapes `WARN:` lines. Neither needs a human ruling.

- **Q1: the local-count definition versus parked branches. Ruled A, plus the `local_recorded=` sub-count (§2).**
  - **Raw count.** `local` stays the raw count and `over` keys on it. #2285's acceptance ("zero stray branches … counts stay at zero") counts every stray, and a parked branch is a stray until its ruling resolves it. Persistent WARN pressure is the intended signal.
  - **B rejected.** Excluding open or parked branches needs per-issue network reads, which makes the count network-dependent and unstable across cycles. It would also let a branch hide by being "parked", which is exactly the accumulation #2285 targets.
  - **C rejected.** It masks the same signal by tuning.
  - **Sub-count.** `local_recorded` is local-only and cheap, and it lets the operator tell "30 parked, 0 orphaned" from "30 orphaned". It is a breakdown, not an alert input.
  - **Acceptance note for pm-agent and the human.** #2285's acceptance cannot be met while about 30 parked branches exist. That is a property of the parent's acceptance criterion, not of this design.
- **Q2: idle cycles. Ruled accept and document.**
  - **Why.** Idle cycles exit before git sync by design (#1395). Counting there would add an ls-remote and a pulls listing to every idle worker cycle, which reverses #1395's purpose.
  - **No gap.** An idle cycle runs no reap and creates no branch, so the counts cannot change on it, except through human or remote pushes, which the next non-idle cycle sees. A week of non-idle cycles' lines is sufficient evidence for the acceptance.
  - **Required.** The `docs/CRON-SETUP.md` subsection states this limitation.

## 10. Architect review: defects corrected in place

1. **symbolic-ref rc semantics (§2).** The draft classed every `symbolic-ref` failure as `local=unknown`, while also saying a detached HEAD "excludes nothing". With `--quiet`, a detached HEAD exits 1, so the draft contradicted itself and would report `unknown` on every detached cycle. The fix separates rc 1 (detached) from other non-zero codes and forbids reusing `_current_branch`, which collapses the two. C13 pins this.
2. **`config.sh` threshold source (§4).** `bin/hos-cron` never sources `config.sh`, so the claimed source did not exist. The threshold is now env-only.
3. **Bound arithmetic (§4).** "90 s covers one 30 s gh call" ignored `github.py`'s 3-retry backoff. The bound is unchanged, and the overrun is now an explicitly accepted fail-open case.
4. **Duplicate or forged report lines (§4, §5).** The draft did not say which matching line is audited, or check the role. It now uses the first match only, requires role equal to `$ROLE`, and emits exactly one record. H8 pins this.
5. **Cron stub dispatch (§6).** The stub also receives `reap-landed` on worker cycles. Without subcommand dispatch, H1 and H6 would double-count or mis-order.

Verified as stated against `readopt.py`:
- `_remote_ops` returns `None` after a WARN for no origin, an unsupported scheme or an unset `GH_TOKEN`;
- `_ls_remote` raises `GitError` with a 60 s timeout;
- `_index_pulls` matches same-repo PRs only;
- `list_all_pulls` raises on an empty listing only for `state=all`;
- `is_protected_branch` and `_SAFE_NAME_RE` behave as described;
- the `reap-landed` block ends at `bin/hos-cron:1738`, and `_RO_BOUND` is local to it;
- the early exits at lines 1496, 1523, 1529 and 1561.

All prior sign-offs on TD-2286 and TD-2288-S1 to S3 stand. This slice changes none of their contracts.
