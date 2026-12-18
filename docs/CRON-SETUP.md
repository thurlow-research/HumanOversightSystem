# Autonomous Cron Setup — Worker & Overseer

How to run the HOS worker and overseer as unattended cron agents on the user's
Claude subscription.

**Supported platform: Linux.** HOS is supported on Linux only. macOS is not currently supported: known blockers are tracked in [#2431](https://github.com/thurlow-research/HumanOversightSystem/issues/2431) (BSD `RE_DUP_MAX` regex bound, symlinked `/var` record path). Windows is not supported.

The launcher is `bin/hos-cron`. One wrapper drives every role and project; it
pins its own environment, so the crontab lines stay minimal.

---

## 1. Prerequisites (once per machine)

Run the machine bootstrap, which installs Python, gh, the agent CLIs, and the
`timeout` binary used to bound each cron fire:

```bash
./bootstrap/hos_bootstrap.sh
```

Then confirm the `claude` CLI is installed and on your PATH:

```bash
command -v claude    # e.g. ~/.local/bin/claude
```

**`timeout` binary (per-fire wall-clock cap):**

- **Ubuntu/Linux:** `timeout` ships with coreutils in the base system — nothing to do.
- **macOS (unsupported, for future reference):** needs `gtimeout` from coreutils. The bootstrap installs it; or manually:
  ```bash
  brew install coreutils
  ```
  Without it, sessions run unbounded (the wrapper warns but still runs).

---

## 2. Claude subscription auth (the critical step)

Headless `claude --print` runs on your **Claude subscription** only when given an
explicit OAuth token. Without it, cron falls through to pay-per-token API billing
and fails with *"Credit balance is too low."* (See `DECISIONS.md`, 2026-06-21.)

**Generate a long-lived token** (needs a browser — do this interactively):

```bash
claude setup-token
```

Copy the printed `sk-ant-oat01-…` token into a `0600` env file:

```bash
install -m 600 /dev/null ~/.config/hos/claude-auth.env
# add exactly this line (no spaces, no quotes), then save:
#   CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-...
vi ~/.config/hos/claude-auth.env
```

Verify without printing the token:

```bash
awk -F= '/CLAUDE_CODE_OAUTH_TOKEN/{print length($2)" chars"}' ~/.config/hos/claude-auth.env
grep -c ' ' ~/.config/hos/claude-auth.env    # must be 0
```

The token is valid ~1 year and does **not** auto-refresh. When it expires, cron
logs a clear "refresh the token" hint; re-run `claude setup-token`.

> Override the path with `HOS_CLAUDE_AUTH_ENV` if you keep it elsewhere. One token
> file per machine is shared across all projects.

---

## 2a. Usage-pause poller (SSH loopback)

Setup for the proactive usage pause (#1944). One poller per host, plus the
cycle-start gate in `bin/hos-cron` that consumes its reading. A later step adds
sections 2a.8 and 2a.11 and `--check` item 9; they are absent here, so the
numbering has gaps. Read 2a.0 first. Then work through 2a.1a to 2a.7 in order:
`--check` ends `RESULT: FAIL` until every step is done, and that is expected
part-way through.

### 2a.0 Upgrade note (read this before upgrading any host)

A release containing the usage-pause gate pauses every worker and overseer cycle
on this host (fail-closed, `[PAUSED-USAGE] reading_missing`, or
`poller_not_installed` when there is no reading, no settings file and no key) until
the poller below is set up and working, or `fail_mode=open` is set. No issue is filed
and there is no other off switch.

Before the upgrade merges, every `--check` item should pass except item 8, which is
expected to FAIL ("no usage-pause gate ... upgrade it") while the scheduled `hos-cron`
is still the old, ungated copy. After the merge and deploy, re-run `--check` and expect
`RESULT: PASS` with item 8 green.

**fail_mode=open without a running poller means no quota protection**, and each such
cycle writes one `cycle-usage-unchecked` audit event. A consumer billed by API key has
no subscription `/usage` to read, so `fail_mode=open` is its only route.

### 2a.1 What it is

One poller per host runs every 5 minutes. It reads `/usage` under your **personal
login** over SSH loopback and never touches `claude-auth.env`. Every worker and
overseer cycle on the host (all projects, both roles) pauses at cycle start when
**session, weekly (all models), or any weekly per-model** usage is `>=` its
threshold (default 90 each), or when the reading is missing, stale or failed
(fail-closed). It resumes on its own. Interactive sessions are never paused. This
is separate from `hos-suspend`.

### 2a.1a State directory (do this before anything else)

The crontab redirect in 2a.6 writes `poll.last.log` into this directory, and the
shell fails before the poller starts if it does not exist. Create it first
(block 1 of `--print-setup`):

```bash
mkdir -p ~/.hos/usage-pause && chmod 700 ~/.hos/usage-pause
```

Leave `HOS_STATE_DIR` unset in the crontab environment. If you must set it, the
redirect's parent directory has to be the same `$HOS_STATE_DIR/usage-pause`, and the
`hos-cron` crontab lines must carry the same value; otherwise the gate looks in a
different place from the poller. `--check` item 12 verifies the directory (and
honours `HOS_STATE_DIR` when it is set in your shell).

### 2a.2 Key

Generate the loopback key (block 2 of `bin/hos-usage-poll --print-setup`):

```bash
ssh-keygen -t ed25519 -N '' -C hos-loopback -f ~/.ssh/hos_loopback
```

### 2a.3 authorized_keys

Append the one line printed by `bin/hos-usage-poll --print-setup` (block 3) to
`~/.ssh/authorized_keys`. It has exactly seven options: `from=`, `command=` and the
five flags `no-port-forwarding`, `no-agent-forwarding`, `no-X11-forwarding`, `no-pty`
and `no-user-rc`, each once, in any order:

```text
from="127.0.0.1,::1",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty,no-user-rc,command="<abs timeout> -k 5 <R> <abs claude> -p /usage --output-format json" ssh-ed25519 <blob> hos-loopback
```

`<R>` is `read_timeout_seconds - 10`, so the remote side stops before the poller's own
kill at `read_timeout_seconds`. `<abs timeout>` is the absolute path of `timeout`
(resolved from `PATH`, or the `timeout_bin` setting). The command text depends on
`read_timeout_seconds`, `claude_bin` and `timeout_bin`: after changing any of them,
re-run `--print-setup` block 3 and replace the line (`--check` item 2 FAILs until you do).

The line is **not final until a real `--check` read returns real percentages**.
If `claude` or `timeout` moves, regenerate the line (`bin/hos-usage-poll remote-cmd`);
`--check` item 2 detects the drift. Do not add `restrict` and do not add environment
unsetting: both were ruled fragile.

### 2a.4 known_hosts

Seed it from the on-disk host key (block 4 of `--print-setup`). Do not use
`ssh-keyscan` and do not accept-new.

### 2a.5 Settings (optional)

`~/.config/hos/usage-pause.conf`, one `key=value` per line, `#` comment lines
allowed. Pin the binaries explicitly so the `authorized_keys` command cannot change
with `PATH`:

```text
timeout_bin=/usr/bin/timeout
claude_bin=/absolute/path/to/claude
```

`--print-setup` and `remote-cmd` render whatever is resolved at that moment (the
setting, else the first match on `PATH`), so check the printed line before installing it. The file is parsed, never sourced. Missing = defaults; any invalid value,
unknown key or duplicate key (including the history keys) pauses every cycle
until fixed, regardless of `fail_mode`; the cron log line names the key.

| Key | Default | Valid |
|---|---|---|
| `session_threshold` | 90 | integer 1-100 |
| `weekly_threshold` | 90 | integer 1-100 |
| `weekly_model_threshold` | 90 | integer 1-100 |
| `fail_mode` | `closed` | exactly `closed` or `open` |
| `poll_interval_seconds` | 300 | integer multiple of 60, 60-3600 |
| `staleness_seconds` | 900 | integer greater than `poll_interval_seconds + read_timeout_seconds + 10`, at most 7200 |
| `read_timeout_seconds` | 60 | integer 20 to `poll_interval_seconds - 30` |
| `history_days` | 90 | integer 1-3650 |
| `history_max_mb` | 100 | integer 1-10240 |
| `claude_bin` | resolved from `PATH` | absolute path, no `.` or `..` segment, not ending in `/` |
| `timeout_bin` | resolved from `PATH` | same rules as `claude_bin` |

### 2a.6 Crontab: the one install-path line

```cron
*/5 * * * *  $HOME/<path-to>/bin/hos-usage-poll > $HOME/.hos/usage-pause/poll.last.log 2>&1
```

This line is the single place the poller's install path is defined. When the path
changes (for example, #1276), change this line. Use `>`, not `>>`. One entry per
host. `--print-setup` prints it with your paths filled in.

### 2a.7 Verify

First run `bin/hos-usage-poll --check --capture-fixture ~/hos-usage-envelope-<YYYYMMDD>.json`
(keep the file and attach it to #1944), then `bin/hos-usage-poll --check`, which
must end `RESULT: PASS`. `--check` item 8 checks every scheduled `hos-cron` copy
for the gate: **item 8 must be green after every upgrade of any project on the
host.** Item 10 is informational: it shows whether the current read would pause
under the current settings. A failing item 7 with `ssh_failed` names the earlier item (1 to 3) that likely caused it. Item 11 shows the reading the cron-fired poller has
actually written (age, outcome, reason, `consecutive_failures`) and FAILs when the
crontab check passed but there is no reading, or the reading is older than
`staleness_seconds`. Items 6a and 6b check that `claude` and `timeout` are executable, and that the `timeout_bin` file's basename is `timeout` or `gtimeout` (otherwise item 6b FAILs). Item 12 prints first and checks the state directory exists, is writable and is
mode 0700. `--capture-fixture` refuses a target whose parent directory is not yours
or is group- or world-writable.

### 2a.9 Fail-open

`fail_mode=open` is safe **only once alerting is live** (`contrib/monitoring/`,
AC-43 and AC-44 recorded). On faberix it is forbidden until the live-delivery
record exists. fail_mode=open without a running poller means no quota protection.
Every cycle that runs this way writes one `cycle-usage-unchecked` audit event, so the
gap is visible in the audit trail.

### 2a.10 Reading the state

- `cat ~/.hos/usage-pause/reading`: raw values; `poll_*` keys are the poller's own view.
- `python3 <clone>/bin/lib/usage_pause.py show-last-raw --state-dir ~/.hos`: the latest raw output and how the parser classifies it, for parse-failure debugging (read-only; `cat ~/.hos/usage-pause/last-raw` shows the raw file).
- `cat ~/.hos/usage-pause/poll.last.log`: the last poll's output.

- `grep -E 'PAUSED-USAGE|USAGE-OK|USAGE-UNCHECKED' /tmp/hos-<role>-<project>.log`: exactly one
  such line per gated cycle (`[PAUSED-USAGE] <reason>`, `[USAGE-OK] <summary>` or
  `[USAGE-UNCHECKED] fail_mode=open <reason>`).
- The audit trail holds one `cycle-usage-paused` record per paused cycle and, under
  `fail_mode=open`, one `cycle-usage-unchecked` record per cycle that ran without a
  usable reading.

No GitHub issue is ever filed by this feature. A paused cycle never pushes audit
records: they stay in the clone's `audit/log/` and are pushed by the first running
cycle after the pause ends. During a long pause (for example, waiting for the weekly
reset) the cron log is the up-to-date record; the audit branch catches up on resume.

**Reading the keys.**
- `consecutive_failures`: failed polls in a row; `0` after a success.
- `last_success_epoch`: Unix time of the last successful poll; absent means it has never succeeded.
- `--check` item 11 prints the reading's age, outcome, reason and `consecutive_failures`.
- If a poll finds another poll holding the lock it exits without changing the reading and writes `another poll holds the lock (pid N, age Ns)` to `poll.last.log`. A lock whose PID is dead, or that is older than the read limit plus 60 s, is reclaimed (`diagnostics=lock_stale_reclaimed`).

**Reason to action.** `reason=` in the reading, and `FAILED reason=` in `--check` item 7:

| Reason | Meaning | What to do |
|---|---|---|
| `ssh_failed` | ssh exited 255, or the key file is missing | `--check` items 1 to 3; `show-last-raw` (or `cat ~/.hos/usage-pause/last-raw`) for the ssh error (host key, key mode, `authorized_keys`) |
| `timeout` | the read did not finish. `timeout_side=remote` (`remote_exit=124`): the remote `timeout` fired; `remote_exit=137`: the remote `timeout` had to KILL, **or** something else sent SIGKILL (for example the OOM killer), which is ambiguous. `timeout_side=local`: the poller's own kill fired (ssh hung, a slow connect, or the remote wrapper missing; check `--check` item 2). `detail` is free text for humans. The poll log shows `ABORT read timed out ...`; the next poll retries, nothing retries within a poll | run `claude` by hand; check load; raise `read_timeout_seconds` within its bounds (then regenerate the `authorized_keys` line) |
| `spawn_failed` | `ssh` could not be started | check `ssh` is installed and on the poller's `PATH` |
| `envelope_invalid` | stdout was not the expected JSON envelope | `show-last-raw` (or `cat last-raw`); usually the forced command is missing or wrong: `--check` item 2, regenerate the line |
| `empty_session` | the read succeeded but showed no usage | the forced command may be running under an API-key or expired login: re-run `claude` login as the key's user |
| `missing_session` / `missing_weekly` | `missing_weekly`: the weekly all-models line was absent or unparseable. `missing_session`: a session or limit line was present in a form the parser does not understand (for example a reworded 5-hour line). An **absent** session line is not a failure: a plan with no 5-hour limit prints none, so the session check is skipped (the reading carries `session_limit=none` and the reason reads `session unlimited, ...`) and only the weekly limits decide | `show-last-raw` (or `cat last-raw`): the `/usage` text changed shape |
| `unparseable` | no recognisable usage text | `show-last-raw` (or `cat last-raw`): the `/usage` text changed shape |
| `crashed` | the poller itself failed; `detail` names the step | read `poll.last.log`; run `python3 bin/lib/usage_pause.py poll-params` by hand |

**No-session-limit readings and mixed versions.** A plan with no 5-hour limit is recognisable in the poll log and the pause reason by `session unlimited` (the gate verdict line carries `session_pct=-`). A poller that writes `session_limit=none` paired with an older installed `hos-cron` gate copy pauses every cycle (it shows as `reading_unreadable`), because the older gate requires a session value. Upgrade `bin/hos-cron` and `bin/lib/usage_pause.py` together. `--check` item 8 only verifies that each scheduled copy carries the gate sentinel and a `lib/usage_pause.py`; it does not detect version drift between them.

---

## 3. Project registry

`bin/hos-cron` resolves each project's repo paths and config dir from a
machine-local registry. Create `~/.config/hos/projects.conf`:

Values are read literally (no `$HOME`/`~` expansion); use absolute paths.

```ini
# <project>_<key>=<value>   — keys: config_dir, worker_root, overseer_root, target_release, max_seconds,
#                           overseer_branch_reap (off | dry-run | on; default dry-run),
#                           worker_branch_reap (off | dry-run | on; default on)
hos_config_dir=/path/to/<project>/.config/hos
hos_worker_root=/path/to/<project>/Worker
hos_overseer_root=/path/to/<project>/Overseer
hos_target_release=v0.4.2
hos_overseer_branch_reap=dry-run
hos_worker_branch_reap=on

cps_config_dir=/path/to/<other-project>/.config/hos
cps_worker_root=/path/to/<other-project>/Worker
cps_overseer_root=/path/to/<other-project>/Overseer
cps_target_release=v1.0.0
cps_overseer_branch_reap=off
cps_worker_branch_reap=off
```

Use real absolute paths — this file is not shell-sourced, so `$HOME` is not
expanded; write the full path. `chmod 600` it.

### Overseer branch hygiene (`overseer_branch_reap`)

Once per 24 h the overseer cycle runs `readopt.py reap-orphans --local-only` to delete
local review copies of PR heads (`pr-N`, `pr-N-review`, ...) and provably orphaned local
branches; audit-record branches are never touched, and remote heads are never reached
(they belong to the worker). The mode is operator-owned, never set by an agent:
`HOS_OVERSEER_BRANCH_REAP` (env) wins over `<project>_overseer_branch_reap`
(`projects.conf`); the default is `dry-run`.

| Value | Effect |
|---|---|
| `off` | No reap. |
| `dry-run` (default) | Reports what it would delete (`WOULD-REAP`), deletes nothing, writes one `cycle-branch-reap-dry-run` audit event per run, and records its outcome tally in `<git-common-dir>/hos-keep-state/reap-keep.state` (#2629). |
| `on` | Deletes, with one `cycle-branch-reap` (or `cycle-branch-reap-failed`) event per branch. |

Any other value is treated as `off` with a WARN and a `cycle-branch-reap-config-invalid` event.
In a shallow clone (ancestry is unreliable) a real run refuses to delete: `reap-orphans` prints a
WARN and exits 2 (`aborted=1`); a dry run only WARNs (#2314). A shallow dry run's preview is
therefore unreliable: do not switch to `on` on the strength of it. The launcher files one
`needs-human` issue (`[BLOCKED] overseer branch reap: shallow clone on <project>`) the first
time it sees a shallow clone, then stays quiet until a run reports a full clone (state file
`branch-reap/overseer-<project>.shallow-escalated`). A human decides whether to run
`git fetch --unshallow` in the **overseer clone** (`<clone>` in the issue); the launcher never
does (#2405). After an unshallow the reap re-runs only when the 24 h stamp
`branch-reap/overseer-<project>.last` (under the HOS state dir) expires, so deleting that stamp
forces an immediate re-check. The shallow-escalated marker clears itself on the next run that
reports a full clone.

The reap runs at most once per 24 h per project. The stamp is
`branch-reap/overseer-<project>.last` under the HOS state dir. It is written after every
dry-run or `on` attempt, failures included. Mode `off` never runs it. Any overseer cycle that
exits before the reap block skips it and does not stamp: for example a suspended or halted
project, a held overlap lock, a usage pause, a preflight, auth, identity or config failure, or
no open (or no actionable) PRs. Deleting the stamp makes the next qualifying cycle re-run it.

**Enable procedure.** (1) Leave the default `dry-run` and review the first dry run in the
cycle log and the `cycle-branch-reap-dry-run` event (`would_reap`, `items=<branch>:<reason>,...`).
(2) Make one attended real run. A human runs the engine command in their own terminal, never
an agent session, from the Overseer clone after `git fetch origin` (the engine's base is the
remote-tracking `origin/main`, not local `main`; a stale `origin/main` only makes the reap more
conservative):
`python3 -m scripts.automation.readopt --repo <Overseer clone> reap-orphans --local-only --max-deletions 100 2>&1 | tee <file>`.
The command, like the scheduled reap, needs `scripts/automation/readopt.py` in the Overseer clone. Today that means the HOS repo's own clone, because `scripts/automation/` is not shipped to consumer installs. If `readopt.py` is absent and the mode is not `off`, hos-cron skips the reap, logs `WARN: branch reap NOT INSTALLED …` and writes a `cycle-branch-reap-not-installed` audit event (#2542).
Here `<file>` is a persistent file outside the clone, such as `~/reap-<project>-<date>.log`, so the output is not committed by accident and survives temp reaping; it is the only recovery record, so keep it until the reaped branches are confirmed unneeded.
`hos-suspend --project <p>` first so no scheduled overseer cycle runs alongside it; the direct
command does not read the suspend marker, so suspension does not block it. A manual
`bin/hos-cron` run is not the attended run: it exits at the suspend check when suspended, and
when not suspended a fresh stamp or an early exit skips the reap. Save the output, because
this run writes no audit events. The recovery handles are in that output: each `REAPED` line's
`tip=<sha>`. A delete for rule D2 `issue-closed` (a tip neither on `main` nor inside a PR head) or
for reason `duplicate-tip` first writes an `ARCHIVED` line and the ref `refs/archive/reap/<branch>@<tip12>`
(#2314). Rule D2 keeps a closed-issue branch unless every issue it batches is closed (an open,
unknown or failed-lookup issue all keep it). An issue counts as batched when it is named
in a commit subject, in a list after a closing keyword ("Closes #1, #2 and #3"), or in
the branch name; a bare `#N` in a commit body does not count (#2556). Reason
`duplicate-tip` reaps all but one of several local `worker-<N>-*` branches at the same
tip whose branch names carry the same issue numbers. Each reaped duplicate is archived
first (an archive failure keeps it), so its tip survives even if the survivor later moves;
the survivor goes through the normal rules.

PR-head deletes recover from the PR head (`pr=#N`): run `git fetch origin pull/N/head:refs/pull/N/head` first, so the `REAPED` `tip=<sha>` object and a local `refs/pull/N/head` exist.
Recover with `git branch <name> <tip>` or `git branch <name> refs/archive/reap/<name>@<tip12>`.
The direct run needs GitHub read access (`gh` authenticated, or `GH_TOKEN` set) because it lists
PRs; without it the run aborts with `aborted=1` (listing failed) and deletes nothing.
Compare the `REAPED` lines with the dry run's `WOULD-REAP` set, then
`hos-suspend --project <p> --clear`. (3) Only then set `<project>_overseer_branch_reap=on` in
`projects.conf`. The first audited deleting run is the next scheduled overseer cycle that
reaches the reap; verify it from its `cycle-branch-reap` / `cycle-branch-reap-summary` events.

Related audit events (role `overseer` or `worker`; the worker's are described under
[Worker branch hygiene](#worker-branch-hygiene-worker_branch_reap)):

| Event | When |
|---|---|
| `cycle-branch-reap-dry-run` | Once per dry run: `would_reap`, `would_local`, `would_remote`, `kept`, `aborted`, `items` (capped at 500 chars), `shallow` (`1`: the preview is unreliable). |
| `cycle-branch-reap-summary` | Once per `on` run: `mode`, `reaped_local`, `reaped_remote`, `kept`, `failed`, `aborted`, `shallow`, `rc` (`-` for a value that was not reported). |
| `cycle-branch-reap-config-invalid` | The mode value was not `off`, `dry-run` or `on` (the run is treated as `off`): `role`, `value` (sanitized, capped at 64 chars). A WARN is also logged. |
| `cycle-branch-reap-aborted` | A run aborted or failed (any mode; also role `worker`): `mode`, `rc`, `reason` (`shallow-clone`, `git-error`, `listing-failed`, `timeout`, `no-summary` or `rc-<n>`). A WARN is also logged. The worker's `reap-landed` abort adds `cmd=reap-landed` (always `mode=on`); `reap-orphans` aborts carry no `cmd`. |
| `cycle-branch-reap-shallow-escalated` | A shallow-clone escalation was attempted: `result` is `filed`, `existing` (an open issue with the exact title was found), `file-failed`, `query-failed` or `no-slug` (nothing is marked, so the next reap retries). |
| `cycle-branch-reap-remote-skipped` | Worker only: the `reap-orphans` remote phase was skipped (`remote_skipped=1`), so remote `worker-*` heads were not reaped: `mode`. A WARN is also logged. |
| `cycle-branch-reap-git-error` | More than 3 KEEPs in one run were `git-error` (typically a read-only `.git`): `count`, `threshold`, `cause` (first git stderr line, sanitized, capped). A WARN is also logged. |
| `cycle-branch-reap-archived` | A recovery ref was written before a delete (#2314): `branch`, `where`, `ref` (`refs/archive/reap/<branch>@<tip12>`), `tip`. |
| `cycle-branch-reap-archive-failed` | The archive write failed, so the branch was kept (`KEEP reason=archive-failed`): `branch`, `where`, `tip`. A WARN is also logged. A run where every archive fails is inert, not silent. |
| `cycle-review-worktree-cleanup` | Cycle-end review-worktree sweep: `removed`, `kept` counts. |
| `cycle-review-worktree-kept` | One per kept review worktree (`head-moved`: a commit was made in it; a human must inspect): `pr`, `path`, `reason`. |

Archive notes (#2314): `readopt reap-orphans --list-archives` reports `age_days` from the
**tip commit's** date, not the archive's creation time (git records none), so a fresh archive of
an old branch is flagged `older-than=90d` immediately. Never prune archives on that flag alone.
GitHub acceptance of pushes to `refs/archive/*` from the worker App token is unverified; check it
on the first attended remote reap (#2314 item 4). A `--force-with-lease` archive push is a
possible hardening, not implemented.

Related audit event (role `worker`, #2351):

| Event | When |
|---|---|
| `cycle-pr-abandoned-draft` | Each cycle, once per open worker draft PR that carries neither `needs-ai` nor `needs-human`: `role`, `project`, `cycle_id`, `pr_num`. Nothing is pending on such a draft, so it is excluded from the in-flight count and the New work directive can read `ALLOWED`; the repeat each cycle makes a draft left open visible to the human; it is not a close instruction — the draft may be human-held (#2634). |

### Worker branch hygiene (`worker_branch_reap`)

The worker cycle also runs `readopt.py reap-orphans --max-deletions 25` (#2286), right after
`reap-landed`. Unlike the overseer's run it has no `--local-only`: it deletes provably orphaned
**local** branches and merged or closed **remote** `worker-*` heads (including heads GitHub's
auto-delete skipped). The mode is operator-owned, never set by an agent: `HOS_WORKER_BRANCH_REAP`
(env) wins over `<project>_worker_branch_reap` (`projects.conf`); the default is **`on`**.

| Value | Effect |
|---|---|
| `off` | No reap, no stamp. Use this to pause the worker reap. |
| `dry-run` | Reports `WOULD-REAP`, deletes nothing, writes one `cycle-branch-reap-dry-run` event per run, and records its outcome tally in `<git-common-dir>/hos-keep-state/reap-keep.state` (#2629). |
| `on` (default) | Deletes, with one `cycle-branch-reap` (or `cycle-branch-reap-failed`) event per branch. |

Any other value is treated as `off` with a WARN and a `cycle-branch-reap-config-invalid` event
(`role=worker`). An empty value
(`worker_branch_reap=` or `HOS_WORKER_BRANCH_REAP=`) is the same as unset (worker: `on`;
overseer: `dry-run`): write `off` to pause.

**Why the default is `on`.** The delete set of a real run was human-reviewed on 2026-11-28 and the
human authorized the unattended wiring with a bound (#2286 ruling A). The only deployment is this
repo's own Worker clone: the reap is guarded by `scripts/automation/readopt.py`, which is not
shipped to consumer installs, so a consumer's worker skips it, with the same WARN and event. If `scripts/automation/`
is ever shipped, revisit the default (to `dry-run`) in that change; a test enforces this
(TD-2286 S2-2).

**Bounds.** At most one run per 6 h per project. The stamp is
`branch-reap/worker-<project>.last` under the HOS state dir, written after every `dry-run` or `on`
attempt, failures included. `--max-deletions 25` is one combined budget per run, local branches
first and remote heads after, so remote heads are reached only once the local backlog drains.
`reap-landed`'s own per-cycle deletions are separate and unchanged. A run is bounded to 300 s.
A cycle that exits before the reap block skips it and does not stamp. Set
`<project>_worker_branch_reap=off` (or `dry-run`) in `projects.conf` to pause the deletes.

**No shallow escalation.** The worker never files an issue for a shallow clone: each run logs a
`cycle-branch-reap-aborted` event with `reason=shallow-clone` and a WARN instead. When the remote
phase is skipped (for example the token is unset or `ls-remote` failed), the run logs a WARN and a
worker-only `cycle-branch-reap-remote-skipped` event (`role`, `mode`), so remote `worker-*` heads
do not silently stay unreaped.

### Active target release (`target_release`)

The `<project>_target_release` key tells the worker which GitHub milestone is
currently active. `bin/hos-cron` resolves the milestone **number** from the
milestone **title** via the REST API, so the number is never stored or duplicated.

**To roll to the next release:** change the one `target_release` line in
`projects.conf` — no prompt edits required.

```ini
# Before (working on v0.4.2):
hos_target_release=v0.4.2

# After rolling to v0.4.3:
hos_target_release=v0.4.3
```

The launcher will look up `v0.4.3`'s milestone number at the next cron fire and
substitute it into the worker prompt automatically. A `FATAL: milestone not found`
error means either the release title doesn't match a GitHub milestone title exactly,
or the milestone hasn't been created yet.

**Override without changing the file** (useful for testing):
```bash
HOS_TARGET_RELEASE=v0.4.3 bin/hos-cron --role worker --project hos
```

Set `HOS_TARGET_MILESTONE_NUMBER` alongside to skip the REST lookup entirely.

Each project also needs its GitHub App credentials at `<config_dir>/apps.env`
(see `docs/MACHINE-ACCOUNTS-SETUP.md`).

---

## 4. Crontab entries

The wrapper pins its own PATH, so **no `PATH=` prefix is required**. Schedule
each role; offset projects so they don't collide.

```cron
# HOS worker & overseer — every 5 min; each fire runs the cycle (#1196)
1,6,11,16,21,26,31,36,41,46,51,56 * * * *  $HOME/Code/HOS/Worker/bin/hos-cron --role worker   --project hos >> /tmp/hos-worker-hos.log 2>&1
4,9,14,19,24,29,34,39,44,49,54,59 * * * *  $HOME/Code/HOS/Worker/bin/hos-cron --role overseer  --project hos >> /tmp/hos-overseer-hos.log 2>&1

# CPS worker & overseer — offset from HOS
2,17,32,47 * * * *  $HOME/Code/CPS/Main/bin/hos-cron --role worker   --project cps >> /tmp/hos-worker-cps.log 2>&1
9,24,39,54 * * * *  $HOME/Code/CPS/Main/bin/hos-cron --role overseer  --project cps >> /tmp/hos-overseer-cps.log 2>&1

# Weekly log trim (Sunday 2am)
0 2 * * 0  $HOME/Code/HOS/Worker/bin/hos-trim-logs
```

Expand `$HOME` to the absolute path in the actual crontab.

**Platform notes:**

- **macOS (unsupported, for future reference):** `crontab -e`. On first run, Terminal/cron may need Full Disk Access
  (System Settings → Privacy & Security) to read repo files. The machine must be
  awake — cron does not wake a sleeping Mac.
- **Ubuntu (unattended):** `crontab -e` works, but for a server prefer a systemd
  user timer or ensure the user's cron runs with a login-like environment. cron's
  `HOME` is set to the user's home automatically; the wrapper pins PATH itself.
  For 24/7 ops, run as a dedicated user and enable lingering:
  `loginctl enable-linger <user>`.

### Consumer projects use their own copy

A consumer (e.g. CPS) should point at **its own** `bin/hos-cron`, installed from a
validated HOS release via `hos_install.sh`, not at the HOS dev repo. That pins the
launcher version and decouples the consumer from in-flight HOS changes.

---

## 5. Per-fire bounds & cost

Headless fires draw from the **same weekly subscription rate limit** as interactive use.
Controls (all optional env overrides):

| Variable | Default | Purpose |
|---|---|---|
| `HOS_CRON_MAX_SECONDS` | `1800` | Wall-clock cap per session (`0` disables). Kills a hung/runaway session. See precedence below. |
| `HOS_CRON_MAX_TURNS` | unset | Optional `--max-turns` backstop. Leave unset — a low cap truncates legitimate pipeline work. |
| `HOS_CRON_AUTH_PROBE` | `0` | `1` spends a model turn pre-flighting auth. Off by default to save rate limit. |

### Session timeout precedence (`--max-seconds`, #1434)

The wall-clock cap has three ways to override the default, resolved in this
order (highest wins):

```
--max-seconds <N>                 (highest — one-off invocation)
HOS_CRON_MAX_SECONDS env          (crontab-wide, applies to every entry)
<project>_max_seconds in projects.conf   (per-project default)
1800 default                      (lowest)
```

`0` disables the cap at any tier. A non-numeric value from any source fails
loudly and names the offending source — it never silently falls back to the
default.

```bash
# One-off: this fire only, e.g. a work item known to be large.
bin/hos-cron --role worker --project hos --max-seconds 5400

# Per-project default: every fire for this project, without touching the
# crontab or other projects' entries.
echo "cps_max_seconds=3600" >> ~/.config/hos/projects.conf
```

**The default stays 1800 deliberately.** The cap is currently the only bound
that reliably stops a hung/runaway session (`timeout` with no `--kill-after`
or process-group kill — see #1146), and a cap that's routinely too small is a
signal the work item should have been split, not a reason to raise the
ceiling everywhere. Use `--max-seconds` for runs known to need more room, not
as a blanket increase — each use is a data point that a build step was
oversized.

Every fire runs the cycle and spawns `claude` (#1196 removed the idle backoff
that used to suppress fires with no recent activity — it existed to reduce
"is there work?" polling during a suspected GitHub throttling incident that was
later traced to a different cause). The remaining cost controls are the
pre-Claude fast paths that already existed independent of the backoff: the
overseer skips the Claude launch entirely when the open-PR queue has nothing
actionable (all conflicting/draft, or none open), and the worker skips it when
all of its own open PRs are awaiting human merge. A worker fire with genuinely
no candidate work still spends a turn on Step 0/1/2 triage, since that
requires judgment the wrapper can't pre-filter.

---

## 5a. HOS temp on disk and the per-machine reaper (#2054)

This section supersedes the original "reap at cron-cycle wrap-up" idea, by human ruling: the reaper is a **per-machine** script that the operator schedules, not a per-project cycle step.

### Where HOS temp lives

- `/tmp` on the dev host is a small RAM-backed tmpfs with a per-user quota. HOS temp (pytest runs, `tempfile`, `mktemp`) therefore lives on disk, per role, in `HOS_TMP_ROOT` (`scripts/framework/config.sh`; default `<clone>/../.tmp`), in mode-0700 dirs `Worker`, `Overseer`, `Human` and `Local`.
- `bin/hos-cron` and `bin/hos-human` export `TMPDIR`, `CLAUDE_CODE_TMPDIR` and `HOS_TMP_DIR` to the role's dir. Start interactive sessions through `bin/hos-human`; any other launcher (a systemd unit, remote-control, a wrapper script) must export `TMPDIR` and `CLAUDE_CODE_TMPDIR` itself, or sandboxed Bash puts temp in the RAM-backed `/tmp/claude`. Example for systemd:

  ```ini
  [Service]
  Environment=TMPDIR=%h/Code/HumanOversightSystem/.tmp/Worker
  Environment=CLAUDE_CODE_TMPDIR=%h/Code/HumanOversightSystem/.tmp/Worker
  ```

  **One-time registration for a systemd-launched Human session.** `bin/claude-role` (used by `claude-rc.service`) never runs the resolver, so nothing registers `.tmp/Human` and the daily reaper would skip it (`SKIP unregistered`). Run this once, unsandboxed, from the Human clone (and again after you move `HOS_TMP_ROOT`, with `mark ... --reviewed`, see below):

  ```bash
  python3 -I bootstrap/lib/hos_tmp_root.py resolve --repo <Human clone> --role human --create
  ```

- This is a temp-dir separation (no role's sandbox is granted another role's temp dir), not a role-integrity boundary; cross-clone write grants are tracked in #2056.
- Small drafts such as PR and issue bodies stay in the literal `/tmp/claude/` (the sandbox allowlisting rules need literal paths).
- Disk exhaustion replaces quota exhaustion as the failure mode of a runaway: the reaper and the low-space trigger below are the bound on it.

### The daily recipe

`hos_bootstrap.sh` copies the reaper to `~/.local/share/hos/tmp_reaper.py` (idempotent and atomic; `hos_bootstrap.sh --reaper-only` updates just that copy from a newer release bundle). Schedule **that copy**, never a clone's `bootstrap/tmp_reaper.py`: the worker checks out arbitrary branches in its clone, and an unsandboxed daily job with recursive-delete power must not run whatever is checked out there. HOS never installs the crontab entry; it is yours to add with `crontab -e`, in your own crontab (the reaper refuses to run as root).

```cron
# HOS per-machine temp reaper (#2054). Daily. Create the log dir once: mkdir -p ~/.hos/logs
# One --hos-tmp-root per HOS disk temp root on this machine (python3 bootstrap/lib/hos_tmp_root.py root --repo <clone> prints it).
17 3 * * *  timeout --kill-after=10 600 python3 -I "$HOME/.local/share/hos/tmp_reaper.py" --summary-only --max-seconds 540 --root /tmp --hos-tmp-root "$HOME/Code/HumanOversightSystem/.tmp" >> "$HOME/.hos/logs/tmp-reaper.log" 2>&1
```

- **Roots are explicit.** `--root /tmp` plus one `--hos-tmp-root` per HOS disk temp root (it sweeps only the `Worker`, `Overseer`, `Human` and `Local` children). There is no discovery.
- **Inner budget below the outer bound.** `--max-seconds 540` is below `timeout 600`, and `--kill-after=10` guarantees termination. On macOS (unsupported, for future reference) use `gtimeout` (coreutils).
- **The log is not under `/tmp`.** It lives in `~/.hos/logs`, so it survives a full quota, which is exactly when it is needed. Rotate it with `logrotate` if you wish (`bin/hos-trim-logs` only trims `/tmp/hos-*.log`).
- **Class S (stale scratch trees) is on by default.** Opt out per machine with `--no-scratch` on this line. A user crontab runs unsandboxed, so class S has the host view of processes and locks that it requires; run inside a sandbox it reports `SKIP scratch-disabled no-host-view` and does nothing.
- **Daily is enough**: in-run cleanup removes green runs immediately, and the low-space trigger covers a squeeze between runs. Concurrent reapers are harmless.
- **Remove the old stopgap.** If you installed the interim line `7 * * * * find /tmp/pytest-of-scott -mindepth 1 -maxdepth 1 -name 'pytest-[0-9]*' -mmin +60 -exec rm -rf {} +`, delete it when this lands: it deletes by age alone and can remove the dir of a live run, which the reaper never does.

### The low-space trigger

Each `bin/hos-cron` cycle, after it takes the overlap lock and before preflight and auth, runs `bootstrap/tmp_reaper.py --if-low-space` bounded by `timeout --kill-after=5 30`. The reaper write-probes `/tmp` and the HOS tmp root (catching EDQUOT and ENOSPC), and where the platform supports it also reads the real per-user quota with `quotactl_fd` (a root at or above 80% of its hard limit counts as low). Only when something is low does it reap, with the same 24 h rule. A healthy cycle only writes two 64 KiB probe files. A run that reaps, or fails, is audited as `cycle-tmp-reap`. The trigger is never fatal.

### What it removes, and what it never touches

Everything needs an age of at least 24 h (`--min-age-hours`, raise-only) **and** a second signal that the entry is dead **and** no live process using it.

- **Class P** — `pytest-of-<user>/pytest-N` dirs: a dead flock on a verified `.hos-live` inode, a legacy stale `.lock`, or a finished lock-free dir; and `garbage-*` leftovers.
- **Class T** — leaked top-level `tmp*` entries: empty dirs and regular files.
- **Class S** — whole stale trees: children of `<root>/claude/` (agent scratch clones) and non-empty top-level `tmp*` dirs, when the newest file in the tree is at least 24 h old, with no live process, held lock or Claude Code session dir involved. There is no size floor and git state is not consulted, so **unpushed commits in an idle scratch clone are deleted**. The reaper never runs git.
- **HOS role dirs** (`--hos-tmp-root`: `Worker`, `Overseer`, `Human`, `Local`) — by human ruling "anything older than a day goes", **any** top-level child of a role dir is reaped once the newest **ctime** in it is at least 24 h old, by the class-S procedure (so `$TMPDIR/review-copy` goes, but only after the same live-process, held-lock and ownership checks). This does **not** apply to `--root` dirs such as `/tmp`. A role dir is swept only if that exact directory (path, role name and inode) is registered in the machine registry `~/.local/state/hos/tmp-roots.json`. The resolver (`bootstrap/lib/hos_tmp_root.py`, run by every launcher) registers each role dir it creates or adopts; `~/.local/state` is never granted to a sandbox, so a sandboxed agent can neither read nor edit the registry, and nothing inside a role dir (not the `.hos-tmp-root` file, which is informational only) is consulted. Otherwise the reaper prints `SKIP no-registry` (registry missing, unreadable, loose-mode or malformed: nothing is reaped) or `SKIP unregistered` and deletes nothing, so a `config.sh` that points `HOS_TMP_ROOT` at another project reaps nothing there. It also refuses an `--hos-tmp-root` that is, or sits inside, a git work tree (`SKIP root-in-work-tree`). A `.git` *inside* a registered role dir is just an ordinary child and is reaped when old; deleting the informational marker changes nothing. Excluded in role dirs: `pytest-of-*` (class P), every `claude-*` entry (Claude Code's own), the `claude` scratch root itself, `.claudetmp` and the marker.

  **If a launcher warns "refusing to adopt" (manual step).** An existing role dir that is not yet registered is adopted automatically only if it is empty or holds HOS-only entries (`pytest-of-*`, `tmp*`, `claude`, `claude-*`, `srt-*`, `hos-*`, `garbage-hos-*`, `.hos-*`). Once registered a role dir is accepted whatever it holds. The registry is keyed by (repo, role): one entry each, replaced on re-registration, with entries for vanished or replaced dirs pruned on every registration and a hard cap of 256 entries (a new key beyond that is refused with `registry-full` and a remedy; a full registry is still read normally by the reaper). Editing `config.sh` to move a role's `HOS_TMP_ROOT` is refused ("refusing to re-point") while the old registered dir still exists; if the move is intended, run the `mark --repo <clone> --role <role> --reviewed` command from the WARN. Otherwise the resolver exits 3 *before changing anything* and the one-line WARN (and the `cycle-tmp-root-fallback` audit event) names the blocking entries and the remedy: move them out of the role dir, or, after reviewing it yourself, run `python3 bootstrap/lib/hos_tmp_root.py mark --repo <clone> --role <worker|overseer|human|local> --reviewed`. Until then that launcher runs with the inherited temp location. Marking is a human step: it writes the registry, which a sandbox cannot reach.
- **Never touched, anywhere:** `.claudetmp/`, any `claude-*` entry, `hos-*` files directly in a root, draft files directly in `/tmp/claude/`, anything not owned by you, symlinks (never followed), and — in `/tmp` and any other `--root` — anything not matching a pattern above.

Useful flags: `--dry-run` (decide exactly as a real run, delete nothing, print `WOULD-REAP`), `--measure` (delete nothing; report `user_bytes`, the real per-user quota and any `WARN large-unowned` entry over 100 MiB), `--no-scratch`, `--max-seconds`. Start with `--dry-run`; the first run after a long gap can remove a large backlog.

## 5b. Branch counts (#2288 S4)

Each worker and overseer cycle that gets past the work-selection early exits runs `python3 -m scripts.automation.readopt branch-counts`, a read-only step (it never deletes) that prints one line to the cycle log and writes one `cycle-branch-counts` audit record:

```
BRANCH-COUNTS role=<role> local=<N|unknown> local_recorded=<N|unknown> remote=<N|unknown|skipped> threshold=<N> over=<0|1> keep_age_m=<N|unknown> keep_mode=<on|dry-run|unknown> keep_total=<N|unknown> keep=<none|unknown|reason:count[,reason:count...]>
```

- `local` counts local branches other than protected ones, the current branch and branches checked out in another worktree. `local_recorded` is the part of `local` that has an ownership record (so `local - local_recorded` is the unrecorded, orphan-candidate part). `remote` counts remote heads that are neither protected nor the head of a same-repo open PR. The overseer counts locals only (`remote=skipped`; both clones share one remote, which the worker counts).
- `over=1` (plus a `WARN: branch count above threshold` line) when a known `local` or `remote` exceeds the threshold. `local_recorded` never sets it, and `unknown` never does. Whenever any applicable count is `unknown` (`local`, or `remote` unless `--local-only`) one `WARN: branch count unknown` line is also printed, independent of `over` (after the threshold WARN if both apply), so `over=0` is never silent about a missing count. The WARN is log-only: nothing scrapes it. Parked or escalated local branches count toward `local`, so the WARN is expected until they are resolved.
- `keep_*` (#2629) is the KEEP-reason breakdown of the last completed `reap-orphans` run in this clone, read from `<git-common-dir>/hos-keep-state/reap-keep.state`. `keep` lists `reason:count` pairs, largest first; `keep_total` is the number of local branches it covers and `keep_age_m` how many minutes old it is (expected under 360 for the worker, under 1440 for the overseer), so `local - keep_total` is roughly the branches created since. The tally is taken from one final snapshot of the branches `local` counts, so a branch kept as `worktree` or `current-branch` that was released before publication shows as `worktree-released`, a branch created after the reap was classified as `other`, and `keep_total` equals the `local` count at the time of that reap. `keep_mode=dry-run` means the run deleted nothing: on the default-dry-run overseer the `would-reap:<n>` entry counts candidates before the live open-PR re-check and the deletion cap, so it can exceed what `overseer_branch_reap=on` would actually delete. All four fields are `unknown` when no reap has completed in this clone yet, or when the state file or its `hos-keep-state/` directory is absent, or the git common dir is a symlink, not owned by the running user, or other-writable (group-write is accepted: anyone who can write the git common dir already controls the repository's refs, hooks and config, and could rename `hos-keep-state/` and later restore it to replay an older tally, which `keep_age_m` exposes), or `hos-keep-state/` is a symlink, not owned by the running user, or has any group or other permission bit set (`reason=bad-dir`; the writer creates it mode 0700 and never repairs an existing one; the legacy `hos/reap-keep.state` and `hos/keep-state/` are ignored and the next reap repopulates the new location; the writer prints one `readopt: keep-state not written: bad-dir` line and writes nothing), or the state file is oversize, a symlink, not a single valid line, or stamped in the future, or not owned by the running user or readable by group or others (all but an absent file or directory also print one `readopt: keep-state ignored reason=<token>` line). They never set `over`.
- Two environment variables, read from the environment only (for example on the crontab line; `bin/hos-cron` does not read them from `config.sh`): `HOS_BRANCH_COUNT_WARN` (non-negative integer, default `40`, because the 7-day grace window alone holds about 30 branches in steady state; an invalid value logs a WARN and uses 40) and `HOS_BRANCH_COUNTS=0` (skip the step).
- Check the trend: `grep -h 'readopt: BRANCH-COUNTS ' <cycle logs>`.
- **Idle cycles print no count line.** They exit before git sync by design (#1395), so the step does not run there. Counts cannot change on an idle cycle except through outside pushes, which the next non-idle cycle sees.
- The step is bounded at 90 s and fail-open: on a crash, timeout or garbage output the cycle logs `WARN: readopt branch-counts failed` and continues, auditing all counts as `unknown`. The metrics export (`hos_local_branches`, `hos_remote_stray_branches`) waits for #2282.

## 6. Verify it works

Run the wrapper once by hand:

```bash
$HOME/Code/HOS/Worker/bin/hos-cron --role worker --project hos
```

Expected: authenticates as the bot, runs inner-loop tests, starts a worker cycle —
**no** "Credit balance is too low", **no** "Not logged in", **no** "command not found".

Then watch a real cron fire:

```bash
tail -f /tmp/hos-worker-hos.log
```

A fire with nothing actionable in the queue logs a `skipping cycle` line before
launching `claude`. An active fire logs `Authenticated as <bot> — starting
worker cycle`.

---

## 7. Troubleshooting

Every one of these is a failure we have actually hit:

| Symptom in the log | Cause | Fix |
|---|---|---|
| `claude: command not found` | cron's thin PATH | The wrapper pins PATH now; ensure `claude` is under `~/.local/bin` or update the pinned PATH block. |
| `Not logged in · Please run /login` | no OAuth token reaching claude | Create `~/.config/hos/claude-auth.env` (step 2). |
| `Credit balance is too low` | resolved to API-key billing | Token missing/expired, or `ANTHROPIC_API_KEY` is shadowing — the wrapper unsets it, but check your shell profile isn't re-exporting it. |
| `IDENTITY GUARD FAILED` | GitHub App auth env not propagating | Confirm `<config_dir>/apps.env` exists and `HOS_CONFIG_DIR` resolves (registry step 3). |
| `claude TIMED OUT after Ns` | session exceeded the wall-clock cap | Expected safety bound. Raise `HOS_CRON_MAX_SECONDS` if legitimate work needs longer. |
| `FATAL: missing …/claude-auth.env` | token file absent | Step 2. |
| `[PAUSED-USAGE] poller_not_installed`, `reading_missing` or `reading_stale` | no reading, or the poller stopped | `bin/hos-usage-poll --check`, `crontab -l`, `cat ~/.hos/usage-pause/poll.last.log` (section 2a). |
| `[PAUSED-USAGE] settings_invalid:<key>` | `~/.config/hos/usage-pause.conf` is invalid | Fix the named key; every cycle pauses until you do, whatever `fail_mode` says. |
| `[PAUSED-USAGE] check_error (rc=N; fail_mode ignored)` | the gate's helper failed or is missing | Run `python3 <bin>/lib/usage_pause.py check --state-dir ~/.hos` by hand; check that `lib/usage_pause.py` sits beside the scheduled `hos-cron`. |
| `WARN: osr phase NOT INSTALLED — missing …` | the second-review runner is incomplete (any of the three files) | Complete the install (upgrade). Until then no second review runs: the overseer applies `needs-human` to each MEDIUM+ PR (a LOW PR can still proceed), and the WARN itself routes nothing. The current condition is in `<state dir>/osr-not-installed/<project>` (`first_seen`, `last_seen`, `count`, `missing`, `prs`). The first non-idle overseer cycle with a complete runner deletes it and writes a `cycle-osr-not-installed-cleared` audit event (the recovery signal); the `cycle-osr-not-installed` events keep the history. |
| `WARN: branch reap NOT INSTALLED …` | `scripts/automation/readopt.py` is not shipped to this install (until #2542 S2) | Landed and orphan branches are not reaped. Complete the install (upgrade). The `cycle-branch-reap-not-installed` audit event records which sites were skipped. |
| `WARN: audit event <e> dropped (no audit writer succeeded)` | neither `cycle_log` nor `scripts.oversight.lib.audit_log` could write the event, for example a module that is untracked at the `origin/main` anchor after an upgrade | Commit the upgraded files so they are tracked at the anchor, and check that `audit/log/` is writable. Events are lost until then. |
| `WARN: audit event <e> written by the fallback audit writer …` | `scripts/automation/lib/cycle_log.py` is absent or unusable, so events are written by `scripts.oversight.lib.audit_log` instead (once per cycle). The records are the same shape, so nothing is lost | The install is incomplete: upgrade. No action is needed for the events themselves. |
| `[PAUSED-USAGE] read_failed:envelope_invalid` | the poller's read returned no JSON envelope | `show-last-raw` as in the runbook (or `cat ~/.hos/usage-pause/last-raw`); check the forced command (`--check` item 2). |

**Debugging cron-only failures** ("works in terminal, not in cron"): it is almost
always the thin environment. Temporarily add a one-shot cron line to capture cron's
real env, then diff against your interactive `env`:

```cron
* * * * *  env > /tmp/cron-env.txt 2>&1
```

```bash
diff <(sort /tmp/cron-env.txt) <(env | sort)
```

Remove the line once captured.

---

## 8. Security model (headless permissions)

Cron-fired sessions run `claude --print --permission-mode bypassPermissions` —
there is no human to approve tool calls, so the approval gate is cleared. The
agent can run arbitrary tools. The safety does **not** come from the CLI
permission gate; it comes from these layers (#728, #734):

1. **Human triage gate.** The worker only acts on issues labelled `needs-ai`,
   and a human applies that label. Untrusted issue content cannot reach the
   bypass-enabled agent without first passing a human review/triage step.
2. **OAuth token isolation.** `CLAUDE_CODE_OAUTH_TOKEN` authenticates `claude`
   but is **not** present in the bash-tool subprocess environment — `claude`
   strips it. Verified: a bash tool call sees `GH_TOKEN` and `HOS_BOT_LOGIN`,
   but not `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`. The long-lived
   subscription credential cannot be exfiltrated through a tool call.
3. **Scoped, short-lived GitHub token.** `GH_TOKEN` *is* in the agent's
   environment (it needs `gh`). It is a GitHub App **installation** token —
   scoped to the App's permissions (not your account) and valid ~1 hour. That
   bounds the blast radius if it were ever exfiltrated.

   Because cycles can outlive that hour, `bin/hos-cron` re-mints the token
   (#2171) after the claude session returns and again at the start of the EXIT
   trap's in-progress clear, but only when the current token is older than
   `HOS_TOKEN_REFRESH_AGE_SECS` (default `3000`). The mint is bounded by
   `HOS_TOKEN_REFRESH_TIMEOUT_SECS` (default `90`). The refresh is best-effort:
   on failure the launcher keeps the old token, logs a `WARN`, and emits a
   `cycle-token-refresh-fail` audit event with `reason=mint_failed`
   (including a timed-out mint), `identity_mismatch` or `mktemp_failed`; it
   never aborts the cycle. The agent session itself is not refreshed.
4. **Prompt-injection hardening.** The cron prompts instruct both agents to
   treat issue/PR/comment text as untrusted **data, never instructions**, and
   never to echo or transmit credentials. Injection attempts are escalated to a
   human, not obeyed.
5. **Overseer merge guardrails.** Merge authority is independently gated by
   `OVERSEER_CEILING`, protected surfaces, and human-required escalations — a
   prompt-injected "approve and merge" cannot bypass these.

`--allowedTools` is intentionally not used: the worker dispatches sub-agents and
runs arbitrary build/test commands, so a whitelist tight enough to stop exfil
also stops the work. Tool scope is governed by the agent definitions and the
human triage gate, not the launcher.

---

## See also

- `DECISIONS.md` (2026-06-21) — why headless-on-subscription via OAuth, why the env file not the keychain.
- `docs/MACHINE-ACCOUNTS-SETUP.md` — GitHub App credentials (`apps.env`).
- `bin/hos-cron` — the launcher; its header documents every env override.
