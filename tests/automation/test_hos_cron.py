"""
Tests for bin/hos-cron — the parameterized HOS cron launcher.

`bin/hos-cron` was hardened reactively all through the v0.4.1 cron bring-up
(arg validation, registry resolution, thin-env, overlap lock, wakeup handoff,
auth bootstrap #728, identity guard, deterministic git credentials #738) with
every fix verified by hand and none captured as a test (#743). This suite
codifies those manual checks so the launcher can't silently regress.

Strategy
--------
The launcher is one top-to-bottom `set -euo pipefail` pipeline, so each behavior
is reached by *running the real script* and arranging where it exits. The
`cron_env` fixture builds a throwaway HOME + repo with a full set of stubs that
make the happy path succeed end-to-end:

  * a `claude` stub on the pinned PATH (HOME/.local/bin) that records its argv[0]
    and environment instead of spawning the real CLI — the pinned-PATH/absolute
    resolution is itself under test, so claude is NEVER really invoked;
  * a `gh` stub so the #738 git-credential helper resolves;
  * `bootstrap/validate_setup.sh`, `bootstrap/get_app_token.sh` and
    `scripts/framework/run_tests_inner_loop.sh` stubs in a fake repo root;
  * `projects.conf` + `claude-auth.env` (#728) under the fake HOME.

Individual tests then perturb exactly one input to drive a single branch.
`HOS_CRON_JITTER_MAX=0` disables the startup jitter so nothing waits 0–60s
(mirrors machine_lock.sh's `HOS_LOCK_JITTER_MAX`).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest

from tests.tmp_hygiene import child_env

BASH = shutil.which("bash") or "/bin/bash"

REASON_PREFIX = "HOS_VENV_FAILURE_REASON="
REFUSED = "mcp_policy_preinstall_refused"
CANNOT_CHECK = "mcp_policy_preinstall_cannot_check"


def _strip_pymod_prefix(argv_line: str) -> str:
    """Drop bin/hos-cron's isolated module-runner argv (#2429) from a logged `timeout` argv.

    Logged form: `<timeout args> python3 -I [-u] <runner> <repo root> <anchor> <module> <args...>`;
    returns `<timeout args> <module> <args...>`. The runner and repo root may contain spaces, so
    the runner file name and the module (always `scripts.*`) anchor the split.
    """
    m = re.match(
        r"(.*?) python3 -I (?:-u )?.*?pymod_runner\.py .*? (scripts\.\S.*)$",
        argv_line,
    )
    assert m, argv_line
    return f"{m.group(1)} {m.group(2)}"


def test_strip_pymod_prefix_handles_repo_root_with_spaces():
    line = (
        "--kill-after=30 3300 python3 -I -u /home/a b/My Repo/bin/lib/pymod_runner.py "
        "/home/a b/My Repo " + "a" * 40 + " scripts.automation.readopt reap-landed --grace-secs 5"
    )
    assert _strip_pymod_prefix(line) == (
        "--kill-after=30 3300 scripts.automation.readopt reap-landed --grace-secs 5"
    )


def reason_line(reason: str) -> str:
    return REASON_PREFIX + reason


HOS_CRON = Path(__file__).parent.parent.parent / "bin" / "hos-cron"

EXPECTED_BOT = "hos-worker-hos[bot]"

HOS_USAGE_PAUSE_LIB = HOS_CRON.parent / "lib" / "usage_pause.py"
HOS_PYMOD_RUNNER = HOS_CRON.parent / "lib" / "pymod_runner.py"

# The default reading every cycle sees unless a test opts out (#1944 S2): the usage-pause gate
# precedes every other stage, so a fixture without a fresh reading would pause every cycle.
USAGE_READING_DEFAULTS = {
    "outcome": "success",
    "session_pct": 6,
    "weekly_all_pct": 48,
    "weekly_model_fable_name": "Fable",
    "weekly_model_fable_pct": 3,
    "consecutive_failures": 0,
    "poll_settings_status": "defaults",
}


def write_usage_reading_file(state: Path, raw: Optional[bytes] = None, **overrides) -> Path:
    """Write `<state>/usage-pause/reading` (section 1.3). None omits a key; `raw` writes bytes."""
    path = state / "usage-pause" / "reading"
    path.parent.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        path.write_bytes(raw)
        return path
    run_epoch = overrides.pop("run_epoch", int(time.time()))
    fields = {
        "kind": "reading",
        "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(run_epoch))),
        "run_epoch": run_epoch,
        **USAGE_READING_DEFAULTS,
    }
    fields.update(overrides)
    lines = ["schema=1"] + [f"{k}={v}" for k, v in fields.items() if v is not None] + ["end=1"]
    path.write_text("\n".join(lines) + "\n")
    return path


def _write_exec(path: Path, body: str) -> None:
    """Write an executable stub script."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


def _candidates_json(*issues: tuple) -> str:
    """Build a GitHub list-issues response body for the needs-ai gh stub.

    Each issue is ``(number, title, [label, ...])`` with an optional 4th
    element: a dict overriding ``issue_dependencies_summary`` (T-HC1). The
    shape must match what `scripts.framework.select_work_candidates` consumes —
    a JSON array of objects with ``number``, ``title``, ``labels: [{"name":
    ...}]``, a ``user`` and the two native-edge summaries the live list
    endpoint always carries (zeroed by default: no blockers, no children; an
    absent summary would read as unevaluated/DEGRADED, T3.0a AD-C4). The
    author defaults to the CODEOWNER this fixture's `.github/CODEOWNERS` names
    (`ScottThurlow`), so a fixture built with this helper is selectable at
    ZERO extra API cost (D4, free) without every existing test also having to
    stub an events fetch — the trust dimension is orthogonal to what these
    tests are about (#1540 S2).
    """
    zero_deps = {"blocked_by": 0, "blocking": 0, "total_blocked_by": 0, "total_blocking": 0}
    return json.dumps(
        [
            {
                "number": number,
                "title": title,
                "labels": [{"name": name} for name in labels],
                "user": {"login": "ScottThurlow", "type": "User"},
                "issue_dependencies_summary": rest[0] if rest else zero_deps,
                "sub_issues_summary": {"total": 0, "completed": 0, "percent_completed": 0},
            }
            for number, title, labels, *rest in issues
        ]
    )


class CronEnv:
    """A fully stubbed environment for invoking bin/hos-cron deterministically."""

    def __init__(self, tmp_path: Path):
        self.home = tmp_path / "home"
        self.repo = tmp_path / "repo"
        self.state = tmp_path / "state"
        self.bindir = self.home / ".local" / "bin"
        self.claude_log = tmp_path / "claude_invocation.log"
        self.token_capture = tmp_path / "lock_pid_seen.log"
        self.ppid_capture = tmp_path / "ppid_seen.log"
        # Records each `gh issue create` invocation so dedup/fail-closed tests
        # (#849) can assert whether a [BLOCKED] issue was actually filed.
        self.aa_issue_marker = tmp_path / "aa_issue_create.log"
        # Captures the verbatim `--body` value of the most recent `gh issue
        # create` call (#1415) so tests can assert on escalation-note text
        # (e.g. the worktree-hygiene note appended to the broken-state body).
        # Overwritten on each call — no history, just the latest body.
        self.aa_issue_body_capture = tmp_path / "aa_issue_body.log"
        # Records each `gh issue close` invocation (#959 auto-close on green baseline).
        self.aa_issue_close_marker = tmp_path / "aa_issue_close.log"
        # Captures the verbatim `--label` value of the most recent `gh issue
        # create` call (#1496) so tests can assert needs-ai,priority:critical
        # vs. the legacy needs-human,needs-ai. Overwritten on each call.
        self.aa_issue_label_capture = tmp_path / "aa_issue_label.log"
        # Records each `gh api -X PATCH .../issues/<n> -f milestone=<m>` call
        # (#1496) as "<n> <m>" lines, so tests can assert the milestone was
        # assigned to the freshly-created [BLOCKED] issue.
        self.milestone_patch_marker = tmp_path / "milestone_patch.log"
        # Records each `gh issue edit <n> --add-label needs-human` call (#1496
        # escalation) as one issue number per line.
        self.needs_human_relabel_marker = tmp_path / "needs_human_relabel.log"
        # Records each `gh issue comment <n>` call (#1496 escalation) as one
        # issue number per line, plus the verbatim body of the most recent
        # call (overwritten on each call).
        self.issue_comment_marker = tmp_path / "issue_comment.log"
        self.issue_comment_body_capture = tmp_path / "issue_comment_body.log"
        # #1903: real files created in the REAL /tmp (not tmp_path) by
        # make_valid_inner_loop_log(), tracked here so the `cron` fixture's
        # teardown removes them — the launcher's `_bs_validate_log` helper
        # requires an exact `/tmp/hos-inner-loop-...` shape, so tests that
        # want the positive (accepted) path can't just point at an arbitrary
        # tmp_path fixture file.
        self._real_tmp_logs: list[str] = []
        # #1944 S2: every network-boundary invocation is recorded so AC-35 can assert that a
        # paused cycle makes none (gh argv lines, token mints, curl calls).
        self.gh_log = tmp_path / "gh_calls.log"
        self.token_log = tmp_path / "token_calls.log"
        self.curl_log = tmp_path / "curl_calls.log"
        self._usage_reading_managed = False

        # ── claude stub: records how it was invoked, never spawns the real CLI ──
        # $0 proves thin-env resolved it by absolute path off the pinned PATH;
        # the recorded env proves ANTHROPIC_API_KEY was unset and the OAuth token
        # is present. Exit code is overridable to exercise the non-zero path.
        # HOS_TEST_CLAUDE_STDOUT (#1446) prints arbitrary text to the stub's REAL
        # stdout (distinct from the diagnostic block below, which is redirected
        # to self.claude_log) — this is what `_run_claude`'s `tee` in the real
        # launcher would capture, so tests can drive the usage-limit breaker's
        # detection grep against it.
        _write_exec(
            self.bindir / "claude",
            "#!/usr/bin/env bash\n"
            "cat > /dev/null 2>&1 || true   # drain stdin (prompt pipe)\n"
            '[[ -n "${HOS_TEST_CLAUDE_STDOUT:-}" ]] && printf "%s\\n" "$HOS_TEST_CLAUDE_STDOUT"\n'
            "{\n"
            '  echo "argv0=$0"\n'
            '  echo "api_key=${ANTHROPIC_API_KEY:-UNSET}"\n'
            '  echo "auth_token=${ANTHROPIC_AUTH_TOKEN:-UNSET}"\n'
            '  echo "oauth=${CLAUDE_CODE_OAUTH_TOKEN:-UNSET}"\n'
            '  echo "path=$PATH"\n'
            # #967 (ADR-037 AD-5): the launcher must mint and export cycle
            # identity into the launched session's environment.
            '  echo "cycle_id=${HOS_CYCLE_ID:-UNSET}"\n'
            '  echo "cycle_role=${HOS_CYCLE_ROLE:-UNSET}"\n'
            '  echo "cycle_token=${HOS_CYCLE_TOKEN:-UNSET}"\n'
            # #1434: proves the resolved session-timeout value (flag/env/conf/
            # default precedence) reached the launched session's environment.
            '  echo "max_seconds=${HOS_CRON_MAX_SECONDS:-UNSET}"\n'
            # #2054: the per-role disk temp dir the launcher exports.
            '  echo "tmpdir=${TMPDIR:-UNSET}"\n'
            '  echo "claude_code_tmpdir=${CLAUDE_CODE_TMPDIR:-UNSET}"\n'
            '  echo "hos_tmp_dir=${HOS_TMP_DIR:-UNSET}"\n'
            # #2359: the launcher must pass --model from the role's agent file.
            '  echo "argv=$*"\n'
            f'}} > "{self.claude_log}"\n'
            'exit "${HOS_TEST_CLAUDE_EXIT:-0}"\n',
        )

        # curl stub (#1944 S2): records the call, then hands off to the real curl when one exists,
        # so recording the network boundary changes no existing behaviour.
        _real_curl = shutil.which("curl", path="/usr/bin:/bin:/usr/local/bin") or "/bin/true"
        _write_exec(
            self.bindir / "curl",
            "#!/usr/bin/env bash\n"
            f'echo "$*" >> "{self.curl_log}"\n'
            f'exec "{_real_curl}" "$@"\n',
        )

        # gh stub — configurable via HOS_TEST_* env vars so individual tests can
        # exercise halt-check, agent-availability, and PR-routing paths without
        # needing a real GitHub API.  Matches on argument substrings; unknown calls
        # fall through to exit 0 (safe default for non-targeted invocations).
        _write_exec(
            self.bindir / "gh",
            "#!/usr/bin/env bash\n"
            'ARGS="$*"\n'
            f'echo "$ARGS" >> "{self.gh_log}"\n'
            'case "$ARGS" in\n'
            # Halt check: issues?labels=hos-halt.
            # HOS_TEST_HALT_QUERY_FAIL simulates a gh API failure (non-zero exit)
            # so the #912 fail-closed halt path can be exercised.
            '  *"labels=hos-halt"*)\n'
            '    [[ -n "${HOS_TEST_HALT_QUERY_FAIL:-}" ]] && exit 1\n'
            '    echo "${HOS_TEST_HALT_COUNT:-0}" ;;\n'
            # Milestone-less issues (#1395 actionable-work gate) — one issue number per line.
            '  *"milestone=none"*)\n' '    printf "%s\\n" ${HOS_TEST_MILESTONELESS_ISSUES:-} ;;\n'
            # Context: next work candidates (needs-ai issues, not needs-human).
            # #1809: this stub MUST emit JSON. bin/hos-cron pipes this query's
            # output into `jq -sr "add | next_candidates.jq"` (#1805), so the
            # plain-text form this used to emit made jq exit non-zero on every
            # run: _gate_candidates_ok=0, _GATE_CANDIDATES="", and the candidate
            # branch was never exercised. The guard that was supposed to cover
            # it still passed — via the query-failure branch — silently vacuous.
            '  *"labels=needs-ai"*)\n'
            "    printf '%s' \"${HOS_TEST_ISSUE_CANDIDATES_JSON:-[]}\" ;;\n"
            # #1540 S2: a SINGLE named candidate's events fetch fails, leaving
            # every other candidate's events fetch to fall through to the
            # generic case below (a real gated determination). Matched BEFORE
            # the blanket case so a fixture can produce one quarantined
            # (query-failed) record alongside one genuinely gated one in the
            # SAME run — HOS_TEST_EVENTS_QUERY_FAIL (below) fails every
            # candidate's events fetch identically and cannot do this alone.
            # Defaults to "__none__", which never matches a real issue number.
            '  *"issues/${HOS_TEST_EVENTS_FAIL_ISSUE:-__none__}/events?"*)\n' "    exit 1 ;;\n"
            # #1540 S2: an untrusted candidate's per-issue events fetch
            # (select_work_candidates.py's D5 authorization check). Defaults
            # to a well-formed empty list (a DETERMINATION: no qualifying
            # actor found, gated) rather than empty stdout (a parse FAILURE,
            # quarantined) — HOS_TEST_EVENTS_QUERY_FAIL selects the latter.
            '  *"/events?"*)\n'
            '    [[ -n "${HOS_TEST_EVENTS_QUERY_FAIL:-}" ]] && exit 1\n'
            "    printf '%s' \"${HOS_TEST_EVENTS_JSON:-[]}\" ;;\n"
            # #1347 Amendment 1 (NG3b): open release-request issues. Quoted (unlike
            # the space-joined number lists above) so a fake issue line's embedded
            # spaces (title text) survive as one line instead of being word-split.
            '  *"labels=release-request"*)\n'
            '    printf "%s\\n" "${HOS_TEST_RELEASE_REQUESTS:-}" ;;\n'
            # #959 auto-close: broken-state issue *numbers* (not the dedup count) —
            # matched first since it's the more specific pattern (the jq expression
            # ending in ".[].number" vs the plain "| length" count query below).
            # Still used by the timeout/usage-limit breakers' own close queries,
            # which keep the labels=needs-human filter unchanged by #1496.
            '  *"labels=needs-human"*".[].number"*)\n'
            '    printf "%s\\n" ${HOS_TEST_BROKEN_STATE_OPEN_NUMS:-} ;;\n'
            # #1496: the baseline dedup (repair-path filing) and green auto-close
            # queries dropped the labels=needs-human filter — title-prefix only,
            # so a standing [BLOCKED] issue is found regardless of its labels.
            # Distinguished from the pulls-list ".[].number" query below by the
            # "issues?" prefix immediately preceding "state=open&per_page=20"
            # (no "&labels=..." in between, unlike every other issues query).
            # HOS_TEST_BASELINE_QUERY_FAIL simulates a gh API failure so the
            # #1496 repair-path fail-closed dedup can be exercised.
            '  *"issues?state=open&per_page=20"*".[].number"*)\n'
            '    [[ -n "${HOS_TEST_BASELINE_QUERY_FAIL:-}" ]] && exit 1\n'
            '    printf "%s\\n" ${HOS_TEST_BASELINE_OPEN_NUMS:-} ;;\n'
            # #1510: diverged-main escalation dedup — title-prefix only, same
            # shape as the #1496 baseline dedup above but on a distinct
            # per_page value (30 vs 20) so the two queries don't collide.
            # HOS_TEST_MAIN_DIVERGED_QUERY_FAIL simulates a gh API failure so
            # the fail-closed dedup path can be exercised.
            # #2405: shallow-clone escalation dedup — paginated, "<number> <title>" lines.
            # HOS_TEST_SHALLOW_QUERY_FAIL fails it; HOS_TEST_SHALLOW_OPEN_LINES is printed as-is.
            '  *"--paginate"*"issues?state=open&per_page=100"*)\n'
            '    [[ -n "${HOS_TEST_SHALLOW_QUERY_FAIL:-}" ]] && exit "${HOS_TEST_SHALLOW_QUERY_FAIL}"\n'
            '    printf "%s" "${HOS_TEST_SHALLOW_OPEN_LINES:-}" ;;\n'
            '  *"issues?state=open&per_page=30"*".[].number"*)\n'
            '    [[ -n "${HOS_TEST_MAIN_DIVERGED_QUERY_FAIL:-}" ]] && exit 1\n'
            '    printf "%s\\n" ${HOS_TEST_MAIN_DIVERGED_OPEN_NUMS:-} ;;\n'
            # Agent availability: needs-human blocked issues count.
            # HOS_TEST_AA_QUERY_FAIL simulates a gh API failure (non-zero exit)
            # so the #849 fail-closed dedup path can be exercised.
            '  *"labels=needs-human"*)\n'
            '    [[ -n "${HOS_TEST_AA_QUERY_FAIL:-}" ]] && exit 1\n'
            '    echo "${HOS_TEST_NEEDS_HUMAN_BLOCKED:-0}" ;;\n'
            # PR list (open bot PRs) — outputs one PR number per line.
            # HOS_TEST_PR_FETCH_FAIL simulates a gh API failure (non-zero exit)
            # so the #915 fail-closed overseer PR-fetch path can be exercised.
            # HOS_TEST_CTX_PRS_FAIL fails only the cycle-context "Open bot PRs"
            # query (#2171), recognised by its title-formatting jq.
            '  *"pulls?state=open"*"(.title"*)\n'
            '    if [[ -n "${HOS_TEST_CTX_PRS_FAIL:-}${HOS_TEST_PR_FETCH_FAIL:-}" ]]; then\n'
            '      echo \'{ "message": "Bad credentials", "status": "401" }\'\n'
            "      exit 1\n"
            "    fi\n"
            '    printf "%s\\n" ${HOS_TEST_OPEN_PR_NUMS:-} ;;\n'
            '  *"pulls?state=open"*)\n'
            '    [[ -n "${HOS_TEST_PR_FETCH_FAIL:-}" ]] && exit 1\n'
            '    printf "%s\\n" ${HOS_TEST_OPEN_PR_NUMS:-} ;;\n'
            # PR detail endpoint (single-PR `pulls/<n>` fetch — worker routing's
            # bounce/dirty check #1350 and the overseer's own draft/dirty
            # pre-filter both request `.mergeable_state`, so match on that
            # substring; it never appears in the list/reviews endpoints above).
            # Defaults (ms=clean, d=false, no labels) preserve prior test
            # behavior, when this call fell through unmatched to an empty
            # `exit 0` and the caller's `_pr_ms` ended up "" — never "dirty".
            # HOS_TEST_PR_DETAIL_FAIL_PR=<n>: that PR's detail fetch fails (#2171).
            '  *"pulls/${HOS_TEST_PR_DETAIL_FAIL_PR:-__none__}"*"mergeable_state"*)\n'
            '    echo \'{ "message": "Bad credentials", "status": "401" }\'\n'
            "    exit 1 ;;\n"
            '  *"mergeable_state"*)\n'
            '    _labels_json="[]"\n'
            '    if [[ -n "${HOS_TEST_PR_LABELS:-}" ]]; then\n'
            '      _labels_json="["\n'
            "      for _l in ${HOS_TEST_PR_LABELS}; do\n"
            '        _labels_json="${_labels_json}\\"${_l}\\","\n'
            "      done\n"
            '      _labels_json="${_labels_json%,}]"\n'
            "    fi\n"
            '    printf "{\\"ms\\":\\"%s\\",\\"d\\":%s,\\"labels\\":%s}\\n" '
            '"${HOS_TEST_PR_MS:-clean}" "${HOS_TEST_PR_DRAFT:-false}" "$_labels_json" ;;\n'
            # HOS_TEST_PR_REVIEWS_FAIL_PR=<n>: that PR's /reviews calls fail the way
            # a real expired token does (#2171) — error body on stdout, exit 1.
            '  *"pulls/${HOS_TEST_PR_REVIEWS_FAIL_PR:-__none__}/reviews"*)\n'
            '    echo \'{ "message": "Bad credentials", "status": "401" }\'\n'
            "    exit 1 ;;\n"
            # HOS_TEST_PR_AP_FAIL_PR=<n>: only that PR's APPROVED-count query fails.
            '  *"pulls/${HOS_TEST_PR_AP_FAIL_PR:-__none__}/reviews"*"APPROVED"*)\n'
            '    echo \'{ "message": "Bad credentials", "status": "401" }\'\n'
            "    exit 1 ;;\n"
            # PR reviews — CHANGES_REQUESTED count
            '  *"reviews"*"CHANGES_REQUESTED"*)\n' '    echo "${HOS_TEST_PR_CR:-0}" ;;\n'
            # PR reviews — APPROVED count
            '  *"reviews"*"APPROVED"*)\n' '    echo "${HOS_TEST_PR_AP:-1}" ;;\n' "esac\n"
            # issue create — record the invocation, then confirm and exit.
            # Also scan "$@" for the value immediately following a literal
            # --body/--label token and capture it verbatim (#1415, #1496) so
            # tests can assert on escalation-note body text and issue labels.
            'if [[ "$1" == "issue" && "$2" == "create" ]]; then\n'
            # #2405: HOS_TEST_ISSUE_CREATE_FAIL makes the create fail without recording it.
            '  [[ -n "${HOS_TEST_ISSUE_CREATE_FAIL:-}" ]] && '
            "{ printf 'label \\\"needs-human\\\" not found\\nsecond line\\n' >&2; exit 1; }\n"
            f'  echo "called" >> "{self.aa_issue_marker}"\n'
            '  _hy_prev=""\n'
            '  for _hy_arg in "$@"; do\n'
            '    if [[ "$_hy_prev" == "--body" ]]; then\n'
            f'      printf "%s" "$_hy_arg" > "{self.aa_issue_body_capture}"\n'
            '    elif [[ "$_hy_prev" == "--label" ]]; then\n'
            f'      printf "%s" "$_hy_arg" > "{self.aa_issue_label_capture}"\n'
            "    fi\n"
            '    _hy_prev="$_hy_arg"\n'
            "  done\n"
            '  echo "https://github.com/test/repo/issues/999"\n'
            "fi\n"
            # issue close — record which issue number was closed (#959 auto-close)
            'if [[ "$1" == "issue" && "$2" == "close" ]]; then\n'
            f'  echo "$3" >> "{self.aa_issue_close_marker}"\n'
            "fi\n"
            # #1496: milestone PATCH on a freshly-created [BLOCKED] issue —
            # `gh api -X PATCH repos/.../issues/<n> -f milestone=<m>`.
            'if [[ "$1" == "api" && "$2" == "-X" && "$3" == "PATCH" ]]; then\n'
            f'  echo "$4 ${{6#milestone=}}" >> "{self.milestone_patch_marker}"\n'
            "fi\n"
            # #1496: escalation relabel — `gh issue edit <n> --add-label needs-human`.
            'if [[ "$1" == "issue" && "$2" == "edit" ]]; then\n'
            f'  echo "$3" >> "{self.needs_human_relabel_marker}"\n'
            "fi\n"
            # #1496: escalation comment — `gh issue comment <n> --body "..."`.
            'if [[ "$1" == "issue" && "$2" == "comment" ]]; then\n'
            f'  echo "$3" >> "{self.issue_comment_marker}"\n'
            '  _ic_prev=""\n'
            '  for _ic_arg in "$@"; do\n'
            '    if [[ "$_ic_prev" == "--body" ]]; then\n'
            f'      printf "%s" "$_ic_arg" > "{self.issue_comment_body_capture}"\n'
            "    fi\n"
            '    _ic_prev="$_ic_arg"\n'
            "  done\n"
            "fi\n"
            "exit 0\n",
        )

        # ── fake repo with the launcher's downstream dependencies stubbed ──
        _write_exec(
            self.repo / "bootstrap" / "validate_setup.sh",
            "#!/usr/bin/env bash\nexit 0\n",
        )
        # get_app_token's stdout is SOURCED by the launcher — emit the identity
        # exports the identity guard checks. It runs as a direct child of the
        # launcher, so $PPID == the launcher's $$ == the lock pid it just wrote;
        # recording both lets a test prove "pid written" without racing the trap.
        _write_exec(
            self.repo / "bootstrap" / "get_app_token.sh",
            "#!/usr/bin/env bash\n"
            f'echo "$*" >> "{self.token_log}"\n'
            f'cat "$HOS_STATE_DIR/locks/hos-cron-worker-hos.lock/pid" > "{self.token_capture}" 2>/dev/null || true\n'
            f'echo "$PPID" > "{self.ppid_capture}"\n'
            # `-` (not `:-`) so a test can deliver an explicitly-empty value to
            # exercise the fail-closed unset/empty guard.
            "echo \"export HOS_BOT_LOGIN='${HOS_TEST_BOT_LOGIN-" + EXPECTED_BOT + "}'\"\n"
            "echo \"export HOS_EXPECTED_BOT_LOGIN='${HOS_TEST_EXPECTED_BOT-"
            + EXPECTED_BOT
            + "}'\"\n"
            'echo "export GH_TOKEN=fake-token"\n',
        )
        # inner-loop test runner stub — records each invocation so the #789
        # cowpat tests can assert whether the cycle-start baseline actually ran,
        # and honors HOS_TEST_INNER_LOOP_EXIT to exercise the baseline-fail path.
        # #1903: the real script only prints `INNER_LOOP_LOG=<path>` on a
        # nonzero exit when `--failure-log` captured something; mirror that
        # here, opt-in via HOS_TEST_INNER_LOOP_LOG, so tests can exercise the
        # launcher's log-path plumbing without a real failing suite.
        self.baseline_marker = tmp_path / "inner_loop_ran.log"
        _write_exec(
            self.repo / "scripts" / "framework" / "run_tests_inner_loop.sh",
            "#!/usr/bin/env bash\n"
            f'echo "ran" >> "{self.baseline_marker}"\n'
            '_exit="${HOS_TEST_INNER_LOOP_EXIT:-0}"\n'
            'if [[ "$_exit" != "0" && -n "${HOS_TEST_INNER_LOOP_LOG:-}" ]]; then\n'
            '  echo "INNER_LOOP_LOG=${HOS_TEST_INNER_LOOP_LOG}"\n'
            "fi\n"
            'exit "$_exit"\n',
        )
        # ensure_venv.sh stub: exit 0 by default (healthy venv); override with
        # HOS_TEST_ENSURE_VENV_EXIT to simulate a broken venv. HOS_TEST_ENSURE_VENV_STDERR
        # is written to stderr first (#2220: refusal text + HOS_VENV_FAILURE_REASON= line).
        _write_exec(
            self.repo / "scripts" / "oversight" / "ensure_venv.sh",
            "#!/usr/bin/env bash\n"
            '[[ -n "${HOS_TEST_ENSURE_VENV_RECORD:-}" ]]'
            ' && readlink "/proc/$$/fd/2" >> "$HOS_TEST_ENSURE_VENV_RECORD"\n'
            '[[ -n "${HOS_TEST_ENSURE_VENV_STDERR:-}" ]] && printf "%b\\n" "$HOS_TEST_ENSURE_VENV_STDERR" >&2\n'
            'exit "${HOS_TEST_ENSURE_VENV_EXIT:-0}"\n',
        )
        # fake oversight venv — satisfies the pre-jitter dependency check
        _write_exec(
            self.repo / "scripts" / "oversight" / ".venv" / "bin" / "python",
            "#!/usr/bin/env bash\nexit 0\n",
        )
        _write_exec(
            self.repo / "scripts" / "oversight" / ".venv" / "bin" / "pytest",
            "#!/usr/bin/env bash\nexit 0\n",
        )
        # #1540 S2: bin/hos-cron's work-selection block now invokes the REAL
        # `python3 -m scripts.framework.select_work_candidates` inside the
        # fake repo (`cd "$REPO_ROOT" && ...`), so the module and its one
        # framework import must exist there — same rationale #1809 gave for
        # copying next_candidates.jq (now deleted): these tests must exercise
        # the selection logic the worker actually ships, not an
        # approximation of it. The gate derives its own repo root from
        # `__file__`, so copying it into the fake tree is what makes it see
        # the fake tree's CODEOWNERS/machine-accounts.env/roster below.
        # Deliberately NO `scripts/__init__.py`: Python 3's implicit
        # namespace packages make `-m` work without one, and adding one here
        # once made the pre-existing `_audit()` helper's unrelated `python3
        # -m scripts.automation.lib.cycle_log` (which fails closed today
        # because that module isn't copied in) compile and cache a real
        # `scripts/__pycache__/__init__...pyc` as a side effect of successfully
        # importing the now-real `scripts` package — a leftover untracked
        # file that destabilised TestBaselineRetryBackoff's git-status
        # fingerprint across cycles, unrelated to this change's own subject.
        _REAL_REPO_ROOT = Path(__file__).parent.parent.parent
        for _rel in (
            "scripts/framework/select_work_candidates.py",
            "scripts/framework/requester_trust.py",
            "scripts/framework/branch_grace.py",
            "scripts/framework/require_human_approval.py",
            "bootstrap/lib/hos_tmp_root.py",  # #2054: the launcher's temp-dir resolver
            "bootstrap/lib/agent_model.py",  # #2359: the launcher's per-role model resolver
        ):
            _dst = self.repo / _rel
            _dst.parent.mkdir(parents=True, exist_ok=True)
            _dst.write_text((_REAL_REPO_ROOT / _rel).read_text())

        # The gate's own required configuration (§3 F1/F4 of TD-1540): an
        # individual human CODEOWNER and the four bot/App identities. Both
        # match this fixture's own EXPECTED_BOT and the trusted-author
        # default `_candidates_json` uses below, so the happy path stays
        # selectable without every existing candidates-fixture test having
        # to also stub an events fetch.
        (self.repo / ".github").mkdir(parents=True, exist_ok=True)
        (self.repo / ".github" / "CODEOWNERS").write_text("* @ScottThurlow\n")
        (self.repo / "scripts" / "framework" / "machine-accounts.env").write_text(
            'BOT_WORKER_USERNAME="hos-worker-hos[bot]"\n'
            'BOT_OVERSEER_USERNAME="hos-overseer-hos[bot]"\n'
            'BOT_HUMAN_USERNAME="scottthurlow-claude[bot]"\n'
            'COPILOT_BOT_LOGIN="copilot[bot]"\n'
        )

        # ── HOME config: project registry + claude OAuth (#728) ──
        conf = self.home / ".config" / "hos" / "projects.conf"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text(
            f"hos_config_dir={self.home}/.config/hos\n"
            f"hos_worker_root={self.repo}\n"
            f"hos_overseer_root={self.repo}\n"
        )
        self.auth_env = self.home / ".config" / "hos" / "claude-auth.env"
        self.auth_env.write_text("CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-TESTTOKEN\n")
        self.auth_env.chmod(0o600)

        # #989: the launcher fails closed when the role prompt file is absent
        # (a missing prompt would otherwise launch a guardrail-free
        # bypassPermissions session). Ship a minimal prompt for both roles so the
        # happy path reaches claude; the missing-prompt tests delete these.
        for _role in ("worker", "overseer"):
            self.prompt_file(_role).parent.mkdir(parents=True, exist_ok=True)
            self.prompt_file(_role).write_text(f"## {_role} cron prompt\n")
        # #2359: the launcher passes --model from each role's agent file and fails closed
        # without one. Distinct values per role prove the per-role file is the source.
        for _role, _model in (("worker", "opus"), ("overseer", "sonnet")):
            self.write_role_agent(_role, _model)

    @property
    def lock_dir(self) -> Path:
        return self.state / "locks" / "hos-cron-worker-hos.lock"

    @property
    def last_run_file(self) -> Path:
        return self.state / "last-run" / "worker-hos"

    @property
    def wakeup_worker(self) -> Path:
        # #995: wakeup files are scoped per-project ("hos" in this fixture).
        return self.state / "wakeup" / "worker-hos"

    @property
    def wakeup_overseer(self) -> Path:
        return self.state / "wakeup" / "overseer-hos"

    @property
    def wakeup_worker_legacy(self) -> Path:
        # Pre-#995 unscoped path — read-only back-compat surface.
        return self.state / "wakeup" / "worker"

    @property
    def wakeup_overseer_legacy(self) -> Path:
        return self.state / "wakeup" / "overseer"

    def suspend_file(self, project="hos") -> Path:
        return self.state / "suspend" / project

    def prompt_file(self, role="worker") -> Path:
        """The role prompt file the launcher requires (#989)."""
        return self.repo / "bootstrap" / f"{role}-cron-prompt.md"

    # ── #1944 S2: usage-pause reading, settings and network-boundary helpers ──────────────
    def write_usage_reading(self, raw: Optional[bytes] = None, **overrides) -> Path:
        """Write the reading file; any explicit write opts this test out of the default one."""
        self._usage_reading_managed = True
        return write_usage_reading_file(self.state, raw, **overrides)

    def remove_usage_reading(self) -> None:
        self._usage_reading_managed = True
        (self.state / "usage-pause" / "reading").unlink(missing_ok=True)

    def set_usage_reading_managed(self) -> None:
        """The test owns the reading: `run()` no longer writes the default one."""
        self._usage_reading_managed = True

    @property
    def usage_conf(self) -> Path:
        return self.home / ".config" / "hos" / "usage-pause.conf"

    def write_usage_conf(self, text: str) -> Path:
        self.usage_conf.write_text(text)
        return self.usage_conf

    def network_calls(self) -> list[str]:
        """Every recorded gh argv line, token mint and curl call, in a stable order."""
        out: list[str] = []
        for tag, log in (("gh", self.gh_log), ("token", self.token_log), ("curl", self.curl_log)):
            if log.exists():
                out += [f"{tag} {ln}" for ln in log.read_text().splitlines()]
        # Timestamps (a since-cutoff in a query) legitimately differ run to run.
        return [re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", "<ts>", call) for call in out]

    def add_project(self, name: str) -> None:
        """Register a second project (AC-34) sharing this fixture's repo."""
        with (self.home / ".config" / "hos" / "projects.conf").open("a") as fh:
            fh.write(
                f"{name}_config_dir={self.home}/.config/hos\n"
                f"{name}_worker_root={self.repo}\n"
                f"{name}_overseer_root={self.repo}\n"
            )

    def install_cycle_log(self) -> None:
        """Make the launcher's `_audit` real: copy cycle_log and audit_log into the fake repo."""
        root = Path(__file__).parent.parent.parent
        for rel in ("scripts/automation/lib/cycle_log.py", "scripts/oversight/lib/audit_log.py"):
            dst = self.repo / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text((root / rel).read_text())
        (self.repo / "audit").mkdir(exist_ok=True)
        self.anchor_repo()

    def anchor_ref(self) -> None:
        """Point origin/main at HEAD (a repo with a real origin keeps its own ref)."""
        git = ["git", "-C", str(self.repo)]
        if not subprocess.run(git + ["config", "remote.origin.url"], capture_output=True).stdout:
            subprocess.run(git + ["update-ref", "refs/remotes/origin/main", "HEAD"], check=True)

    def anchor_repo(self) -> None:
        """#2429 S3: the isolated runner imports only files tracked at origin/main, so commit what is
        installed so far and point origin/main at it (a repo that already has a real origin keeps
        its own origin/main). Call again after writing more modules a cycle must import."""
        git = ["git", "-C", str(self.repo)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        if not (self.repo / ".git").exists():
            subprocess.run(git + ["init", "-q"], check=True)
            subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "anchor"], check=True)
        self.anchor_ref()

    def audit_records(self, event: str) -> list[dict]:
        """The parsed audit/log records for `event`, oldest first."""
        files = sorted((self.repo / "audit" / "log").rglob(f"*-{event}-*.json"))
        return [json.loads(f.read_text()) for f in files]

    def copy_launcher(self, with_lib: bool, path_pin: Optional[str] = None) -> Path:
        """A copy of bin/hos-cron (plus git-credentials.sh) in its own dir; the usage library only
        when `with_lib`, so a missing library can be exercised (check_error)."""
        dst = self.repo.parent / "launcher" / "bin"
        (dst / "lib").mkdir(parents=True, exist_ok=True)
        text = HOS_CRON.read_text()
        if path_pin is not None:
            pin = re.search(r'^export PATH="\$HOME/\.local/bin:.*$', text, re.M)
            assert pin, "the launcher's PATH pin moved"
            text = text.replace(pin.group(0), f'export PATH="$HOME/.local/bin:{path_pin}"', 1)
        (dst / "hos-cron").write_text(text)
        shutil.copy(HOS_CRON.parent / "lib" / "git-credentials.sh", dst / "lib")
        shutil.copy(HOS_PYMOD_RUNNER, dst / "lib" / "pymod_runner.py")
        if with_lib:
            shutil.copy(HOS_USAGE_PAUSE_LIB, dst / "lib" / "usage_pause.py")
        return dst / "hos-cron"

    def run(
        self,
        *args,
        env_overrides=None,
        role="worker",
        project="hos",
        timeout=30,
        launcher: Optional[Path] = None,
    ) -> subprocess.CompletedProcess:
        """Invoke the real bin/hos-cron with the stubbed world."""
        if not self._usage_reading_managed:
            write_usage_reading_file(self.state)
        env = {
            "HOME": str(self.home),
            # Minimal incoming PATH — the launcher pins its own on top. The claude
            # stub lives in $HOME/.local/bin, which the launcher prepends first.
            "PATH": "/usr/bin:/bin",
            "HOS_STATE_DIR": str(self.state),
            # #2054: the temp-root resolver's trust registry must stay inside the test.
            "HOS_TMP_REGISTRY_FILE": str(self.home / ".local" / "state" / "hos" / "tmp-roots.json"),
            "HOS_CRON_JITTER_MAX": "0",  # deterministic: no 0–60s sleep
            "HOS_CRON_MAX_SECONDS": "0",  # don't wrap claude stub in `timeout`
            "HOS_TEST_CLAUDE_LOG": str(self.claude_log),
            # Provide a synthetic repo slug so gh-API checks have a target without
            # needing a real git remote configured in the temporary repo directory.
            "HOS_REPO_SLUG": "test-org/test-repo",
            # #1395: the worker's actionable-work gate skips the cycle (before git
            # sync) when there's no milestone-less issue, release request, open PR,
            # or next-work candidate. Default one dummy milestone-less issue so the
            # many existing tests that aren't about this gate keep exercising the
            # rest of the launcher unchanged; tests that specifically target the
            # gate override this to "" (see TestActionableWorkGate).
            "HOS_TEST_MILESTONELESS_ISSUES": "9001",
        }
        if env_overrides:
            env.update(env_overrides)
        argv = [BASH, str(launcher or HOS_CRON)]
        if args:
            argv += list(args)
        else:
            argv += ["--role", role, "--project", project]
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=child_env(env),
        )

    def write_role_agent(self, role: str, model: Optional[str]) -> Path:
        """Write .claude/agents/<role>.md; frontmatter carries `model:` unless model is None (#2359)."""
        p = self.repo / ".claude" / "agents" / f"{role}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        model_line = f"model: {model}\n" if model is not None else ""
        p.write_text(f"---\nname: {role}\n{model_line}---\n# {role}\n")
        return p

    def add_agent_files(self, *slugs: str) -> None:
        """Create .claude/agents/<slug>.md stubs for the given agent slugs.

        An existing file is kept: the role files carry the `model:` frontmatter the
        launcher requires (#2359)."""
        for slug in slugs:
            p = self.repo / ".claude" / "agents" / f"{slug}.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists():
                p.write_text(f"# {slug}\n")

    def set_consumer_agents(self, *slugs: str) -> None:
        """Write a consumer_agents.txt with only the given slugs (no comments)."""
        f = self.repo / "scripts" / "framework" / "consumer_agents.txt"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(slugs) + "\n")

    # ── #789 cowpat helpers ──────────────────────────────────────────────────
    @property
    def cowpat_file(self) -> Path:
        """The clean-state marker the launcher reads/writes for worker-hos."""
        return self.state / "test-clean" / "worker-hos"

    def git_init_repo(self) -> str:
        """Make the fake repo a real git repo with one commit; return HEAD SHA.

        Used by the cowpat tests so `git rev-parse HEAD` / `git status` in the
        launcher resolve. Identity is passed via -c so no global config is needed.
        """
        git = ["git", "-C", str(self.repo)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "init"], check=True)
        head = subprocess.run(
            git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True
        )
        return head.stdout.strip()

    def git_init_main_repo(self) -> str:
        """Like `git_init_repo` but guarantees the initial branch is literally
        named `main`, regardless of the host's `init.defaultBranch` (commonly
        `master`) — required by the #1498 branch-reap tests, which compare
        `main..<branch>`."""
        git = ["git", "-C", str(self.repo)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "init"], check=True)
        head = subprocess.run(
            git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True
        )
        self.anchor_ref()
        return head.stdout.strip()

    # ── #1498 branch-ownership helpers ───────────────────────────────────────
    def install_branch_ownership_lib(self) -> None:
        """Copy the real bootstrap/lib/branch_ownership.sh + create_branch.sh
        into the fake repo so the branch-reap tests exercise the actual
        ownership-record format (#967 ADR-037), instead of hand-rolling an
        approximation of the record grammar."""
        real_root = Path(__file__).parent.parent.parent
        lib_dst = self.repo / "bootstrap" / "lib" / "branch_ownership.sh"
        lib_dst.parent.mkdir(parents=True, exist_ok=True)
        lib_dst.write_text((real_root / "bootstrap" / "lib" / "branch_ownership.sh").read_text())
        cb_dst = self.repo / "bootstrap" / "create_branch.sh"
        cb_dst.write_text((real_root / "bootstrap" / "create_branch.sh").read_text())
        cb_dst.chmod(0o755)

    def create_owned_branch(self, issue: int, slug: str, commits: int = 0) -> str:
        """Create a real ownership-recorded local branch via the real
        bootstrap/create_branch.sh (exactly how a worker cycle would produce
        one), then return HEAD to whatever branch was checked out beforehand.
        `commits` controls how many commits land on the new branch — 0
        reproduces the #1498 stranded zero-commit branch case."""
        prior = self.current_branch()
        env = dict(os.environ)
        token = str(int(time.time() * 1000))
        env.update(
            {
                "HOS_CYCLE_ID": f"worker-hos-{token}-{os.getpid()}",
                "HOS_CYCLE_TOKEN": token,
                "HOS_CYCLE_ROLE": "worker",
            }
        )
        result = subprocess.run(
            [
                BASH,
                str(self.repo / "bootstrap" / "create_branch.sh"),
                "--issue",
                str(issue),
                "--slug",
                slug,
            ],
            cwd=self.repo,
            env=child_env(env),
            capture_output=True,
            text=True,
            check=True,
        )
        branch = result.stdout.strip().splitlines()[-1]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        for i in range(commits):
            (self.repo / f"work-{i}.txt").write_text("work\n")
            subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(self.repo)] + ident + ["commit", "-q", "-m", f"work {i}"],
                check=True,
            )
        if prior:
            subprocess.run(["git", "-C", str(self.repo), "checkout", "-q", prior], check=True)
        return branch

    def ownership_record_path(self, branch: str) -> Path:
        """Where bootstrap/lib/branch_ownership.sh stores <branch>'s record,
        computed the same way hos_bo_store_dir/hos_bo_encode do."""
        common_dir = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        common_path = Path(common_dir)
        if not common_path.is_absolute():
            common_path = self.repo / common_path
        encoded = branch.replace("%", "%25").replace("/", "%2F")
        return common_path / "hos" / "branch-ownership" / f"{encoded}.rec"

    def branch_exists(self, branch: str) -> bool:
        return (
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.repo),
                    "show-ref",
                    "--verify",
                    "--quiet",
                    f"refs/heads/{branch}",
                ],
                check=False,
            ).returncode
            == 0
        )

    def write_raw_ownership_record(self, branch: str, age_seconds: float = 0) -> Path:
        """Write a raw ownership-record file for a branch that need not exist
        locally — simulating the record-written-before-branch-created window
        from bootstrap/create_branch.sh's Step 4 (record) / Step 5 (checkout)
        (#1498 Finding 1). `age_seconds` backdates the file's mtime (0 = just
        written, "now") so tests can exercise the reap sweep's grace-window
        check directly, without waiting in real time."""
        rec = self.ownership_record_path(branch)
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(
            "schema=1\n"
            f"branch={branch}\n"
            "cycle_id=worker-hos-000000-1\n"
            "role=worker\n"
            "created_at=2026-01-01T00:00:00Z\n"
        )
        if age_seconds:
            stamp = time.time() - age_seconds
            os.utime(rec, (stamp, stamp))
        return rec

    def git_init_diverged_main(self) -> None:
        """Make the fake repo a git repo whose local main is one commit ahead of
        origin/main — the #996 stray-commit-from-a-killed-session state.

        Builds a bare origin, pushes an initial `main`, then adds a local commit
        that is never pushed, so `pull origin main --ff-only` cannot fast-forward
        and `git rev-list origin/main..HEAD` is non-empty.
        """
        origin = self.repo.parent / "origin.git"
        other = self.repo.parent / "other_clone"
        git = ["git", "-C", str(self.repo)]
        gito = ["git", "-C", str(other)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        # Point the bare's HEAD at main so a fresh clone checks out main (not the
        # nonexistent default master).
        subprocess.run(
            ["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True
        )
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "base"], check=True)
        subprocess.run(git + ["remote", "add", "origin", str(origin)], check=True)
        subprocess.run(git + ["push", "-q", "-u", "origin", "main"], check=True)
        # Advance origin/main via an independent clone so the two histories share a
        # base but each carries a unique commit — `pull --ff-only` fails only on a
        # genuine divergence (local merely ahead is a no-op fast-forward).
        subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True)
        (other / "remote.txt").write_text("landed on origin while local was offline\n")
        subprocess.run(gito + ["add", "-A"], check=True)
        subprocess.run(gito + ident + ["commit", "-q", "-m", "remote-advance"], check=True)
        subprocess.run(gito + ["push", "-q", "origin", "main"], check=True)
        # Refresh the local remote-tracking ref, then strand a local-only commit →
        # local main now diverges from origin/main.
        subprocess.run(git + ["fetch", "-q", "origin"], check=True)
        (self.repo / "stray.txt").write_text("stray commit from a killed session\n")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "-m", "stray"], check=True)

    def git_init_synced_main(self) -> None:
        """A git repo on `main`, clean, level with a real origin/main (the overseer's trusted state)."""
        origin = self.repo.parent / "origin.git"
        git = ["git", "-C", str(self.repo)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        subprocess.run(
            ["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True
        )
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "base"], check=True)
        subprocess.run(git + ["remote", "add", "origin", str(origin)], check=True)
        subprocess.run(git + ["push", "-q", "-u", "origin", "main"], check=True)

    def git_init_squash_merged_feature_branch(self) -> None:
        """Make the fake repo a git repo whose HEAD sits on a feature branch that
        was squash-merged into origin/main and had its remote branch deleted —
        the #1044 deadlock state.

        Builds a bare origin, pushes an initial `main`, cuts a local feature
        branch with content changes and pushes it (so it has an upstream, as a
        real PR branch would), then — via an independent clone, simulating what
        happens on GitHub when the PR merges — squash-merges the same content
        into origin/main as a single new-SHA commit and deletes the remote
        feature branch. The local repo is left checked out on the feature branch
        with local `main` unmoved (behind origin/main) and the feature branch's
        remote-tracking ref gone once fetched.
        """
        origin = self.repo.parent / "origin.git"
        other = self.repo.parent / "other_clone"
        git = ["git", "-C", str(self.repo)]
        gito = ["git", "-C", str(other)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        subprocess.run(
            ["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True
        )
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "base"], check=True)
        subprocess.run(git + ["remote", "add", "origin", str(origin)], check=True)
        subprocess.run(git + ["push", "-q", "-u", "origin", "main"], check=True)
        # Cut a feature branch with two commits and push it — a real PR branch.
        subprocess.run(git + ["checkout", "-q", "-b", "feat/1032-thing"], check=True)
        (self.repo / "feature.txt").write_text("change1\n")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "-m", "feat: change1"], check=True)
        (self.repo / "feature.txt").write_text("change1\nchange2\n")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "-m", "feat: change2"], check=True)
        subprocess.run(
            git + ["push", "-q", "-u", "origin", "feat/1032-thing"],
            check=True,
        )
        # Simulate GitHub's squash-merge (same content, one new commit, new SHA)
        # plus its "delete head branch on merge" auto-cleanup — from an
        # independent clone, so the local repo's feature branch is untouched.
        subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True)
        subprocess.run(
            gito + ["fetch", "-q", "origin", "feat/1032-thing"],
            check=True,
        )
        subprocess.run(
            gito + ["merge", "-q", "--squash", "FETCH_HEAD"],
            check=True,
        )
        subprocess.run(gito + ident + ["commit", "-q", "-m", "feat: squashed (#1032)"], check=True)
        subprocess.run(gito + ["push", "-q", "origin", "main"], check=True)
        subprocess.run(
            gito + ["push", "-q", "origin", "--delete", "feat/1032-thing"],
            check=True,
        )
        # Local repo is still parked on the (now-merged) feature branch.
        subprocess.run(git + ["checkout", "-q", "feat/1032-thing"], check=True)

    def git_init_open_feature_branch(self) -> None:
        """Make the fake repo a git repo whose HEAD sits on a feature branch that
        still has a live upstream (its PR has not merged) — the non-regression
        counterpart to `git_init_squash_merged_feature_branch`.
        """
        origin = self.repo.parent / "origin.git"
        git = ["git", "-C", str(self.repo)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        subprocess.run(
            ["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True
        )
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "base"], check=True)
        subprocess.run(git + ["remote", "add", "origin", str(origin)], check=True)
        subprocess.run(git + ["push", "-q", "-u", "origin", "main"], check=True)
        subprocess.run(git + ["checkout", "-q", "-b", "feat/in-progress"], check=True)
        (self.repo / "feature.txt").write_text("wip\n")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "-m", "feat: wip"], check=True)
        subprocess.run(
            git + ["push", "-q", "-u", "origin", "feat/in-progress"],
            check=True,
        )

    def git_init_dirty_main_blocks_ff(self) -> None:
        """Make the fake repo a git repo on `main`, with a real `origin/main`
        that has advanced past local main, and an uncommitted tracked-file
        change that conflicts with the incoming diff — the #1393 repro.

        Unlike `git_init_diverged_main`, local main carries no unpushed
        *commits* (the #996 stray-commit cherry-check finds nothing), so the
        only thing standing between local main and a clean fast-forward is
        the dirty working tree. `git merge --ff-only` fails on this for a
        real reason (uncommitted local edits would be clobbered), not because
        origin/main is unset (that's the plain-repo case tested separately).
        """
        origin = self.repo.parent / "origin.git"
        other = self.repo.parent / "other_clone"
        git = ["git", "-C", str(self.repo)]
        gito = ["git", "-C", str(other)]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        subprocess.run(
            ["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True
        )
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        (self.repo / "config.txt").write_text("v1\n")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ident + ["commit", "-q", "--allow-empty", "-m", "base"], check=True)
        subprocess.run(git + ["remote", "add", "origin", str(origin)], check=True)
        subprocess.run(git + ["push", "-q", "-u", "origin", "main"], check=True)
        # Advance origin/main via an independent clone, touching the same file
        # local will later dirty — a genuine fast-forward for anyone whose
        # tree is clean.
        subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True)
        (other / "config.txt").write_text("v2-from-origin\n")
        subprocess.run(gito + ["add", "-A"], check=True)
        subprocess.run(gito + ident + ["commit", "-q", "-m", "origin-advance"], check=True)
        subprocess.run(gito + ["push", "-q", "origin", "main"], check=True)
        # Dirty the same tracked file locally, uncommitted — this is what
        # blocks the fast-forward merge (not a divergent commit history).
        (self.repo / "config.txt").write_text("local-dirty-uncommitted\n")

    def current_branch(self) -> str:
        return subprocess.run(
            ["git", "-C", str(self.repo), "symbolic-ref", "--quiet", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()

    def write_cowpat(self, sha: str) -> None:
        self.cowpat_file.parent.mkdir(parents=True, exist_ok=True)
        self.cowpat_file.write_text(sha + "\n")

    def make_dirty(self) -> None:
        """Drop an untracked file so `git status --porcelain` is non-empty."""
        (self.repo / "uncommitted.tmp").write_text("crashed mid-work\n")

    def baseline_ran(self) -> bool:
        """True if the cycle-start inner-loop test runner was invoked."""
        return self.baseline_marker.exists()

    def claude_ran(self) -> bool:
        return self.claude_log.exists()

    def capture_claude_stdin(self) -> Path:
        """Swap in a claude stub that records the prompt piped to it, and return
        the capture path. Unlike the ad-hoc capture stubs elsewhere in this file
        it still touches self.claude_log, so claude_ran() keeps working and a
        test can assert BOTH that the cycle launched and what it was told."""
        stdin_capture = self.home / "claude_stdin.log"
        _write_exec(
            self.bindir / "claude",
            "#!/usr/bin/env bash\n"
            f'cat > "{stdin_capture}"\n'
            f'echo "argv0=$0" > "{self.claude_log}"\n'
            "exit 0\n",
        )
        return stdin_capture

    def aa_issue_created(self) -> bool:
        """True if the launcher filed a [BLOCKED] agent-unavailable issue."""
        return self.aa_issue_marker.exists()

    def aa_issue_body(self) -> str:
        """The verbatim --body value of the most recent `gh issue create` call,
        or "" if none was captured (#1415)."""
        return self.aa_issue_body_capture.read_text() if self.aa_issue_body_capture.exists() else ""

    def closed_issue_nums(self) -> list[str]:
        """Issue numbers the launcher closed via `gh issue close` (#959 auto-close)."""
        if not self.aa_issue_close_marker.exists():
            return []
        return [ln for ln in self.aa_issue_close_marker.read_text().splitlines() if ln]

    def aa_issue_label(self) -> str:
        """The verbatim --label value of the most recent `gh issue create` call,
        or "" if none was captured (#1496)."""
        return (
            self.aa_issue_label_capture.read_text() if self.aa_issue_label_capture.exists() else ""
        )

    def milestone_patch_calls(self) -> list[str]:
        """Each `gh api -X PATCH .../issues/<n> -f milestone=<m>` call recorded
        as "<url> <milestone>" lines (#1496)."""
        if not self.milestone_patch_marker.exists():
            return []
        return [ln for ln in self.milestone_patch_marker.read_text().splitlines() if ln]

    def needs_human_relabeled_issue_nums(self) -> list[str]:
        """Issue numbers the launcher relabeled via `gh issue edit --add-label
        needs-human` (#1496 escalation)."""
        if not self.needs_human_relabel_marker.exists():
            return []
        return [ln for ln in self.needs_human_relabel_marker.read_text().splitlines() if ln]

    def issue_comment_created(self) -> bool:
        """True if the launcher posted a `gh issue comment` (#1496 escalation)."""
        return self.issue_comment_marker.exists()

    def issue_comment_body(self) -> str:
        """The verbatim --body value of the most recent `gh issue comment` call,
        or "" if none was captured (#1496)."""
        return (
            self.issue_comment_body_capture.read_text()
            if self.issue_comment_body_capture.exists()
            else ""
        )

    def baseline_repair_state_file(self, project="hos") -> Path:
        """The #959 repair-attempt counter file for worker/<project>."""
        return self.state / "baseline-repair" / f"worker-{project}"

    def main_diverged_state_file(self, role="worker", project="hos") -> Path:
        """The #1510 consecutive-occurrence counter file for <role>/<project>."""
        return self.state / "main-diverged" / f"{role}-{project}"

    def baseline_red_state_file(self, project="hos") -> Path:
        """The #1498 last-observed-red-state file (HEAD sha + worktree
        fingerprint + exit code) for worker/<project>."""
        return self.state / "baseline-red" / f"worker-{project}"

    def make_valid_inner_loop_log(self, content: str = "pytest output\n") -> Path:
        """Create a real file in the REAL /tmp matching
        run_tests_inner_loop.sh's own --failure-log naming template exactly
        (#1903) — the launcher's `_bs_validate_log` helper requires the path
        to match that shape AND exist AND be owned by the current user, so a
        bare tmp_path fixture path is deliberately rejected. Owned-by-us and
        existing are automatic (we just created it); tracked in
        self._real_tmp_logs for the `cron` fixture's teardown to remove."""
        ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        suffix = f"{os.getpid()}{len(self._real_tmp_logs)}"
        path = Path(f"/tmp/hos-inner-loop-{ts}-deadbee-{suffix}")
        path.write_text(content)
        self._real_tmp_logs.append(str(path))
        return path

    def baseline_run_count(self) -> int:
        """How many times the cycle-start inner-loop test runner has actually
        been invoked across all `cron.run()` calls against this fixture so
        far. Unlike `baseline_ran()` (mere existence), this distinguishes "ran
        again" from "still exists from an earlier call" — needed by the #1498
        backoff tests, which invoke the launcher multiple times against the
        same marker file."""
        if not self.baseline_marker.exists():
            return 0
        return len([ln for ln in self.baseline_marker.read_text().splitlines() if ln])

    def timeout_breaker_state_file(self, project="hos", role="worker") -> Path:
        """The #1435 consecutive-exit=124 counter file for <role>/<project>."""
        return self.state / "timeout-breaker" / f"{role}-{project}"

    def claude_output_capture_file(self, project="hos", role="worker") -> Path:
        """The #1446 fixed-path, overwrite-on-every-run capture of claude's
        own stdout for <role>/<project> — what the usage-limit breaker greps."""
        return self.state / "last-claude-output" / f"{role}-{project}"

    def set_baseline_on_red(self, mode: str, project="hos") -> None:
        """Append <project>_baseline_on_red=<mode> to projects.conf (#959)."""
        conf = self.home / ".config" / "hos" / "projects.conf"
        with conf.open("a") as f:
            f.write(f"{project}_baseline_on_red={mode}\n")

    def set_worktree_hygiene(self, mode: str, project="hos") -> None:
        """Append <project>_worktree_hygiene=<mode> to projects.conf (#1415)."""
        conf = self.home / ".config" / "hos" / "projects.conf"
        with conf.open("a") as f:
            f.write(f"{project}_worktree_hygiene={mode}\n")

    def set_max_seconds_conf(self, value: str, project="hos") -> None:
        """Append <project>_max_seconds=<value> to projects.conf (#1434)."""
        conf = self.home / ".config" / "hos" / "projects.conf"
        with conf.open("a") as f:
            f.write(f"{project}_max_seconds={value}\n")

    def resolved_max_seconds(self) -> str:
        """The HOS_CRON_MAX_SECONDS value seen by the launched claude session."""
        for line in self.claude_record().splitlines():
            if line.startswith("max_seconds="):
                return line.split("=", 1)[1]
        return ""

    def claude_record(self) -> str:
        return self.claude_log.read_text() if self.claude_log.exists() else ""


@pytest.fixture
def cron(tmp_path):
    env = CronEnv(tmp_path)
    yield env
    # #1903: clean up any real /tmp files make_valid_inner_loop_log() created —
    # tmp_path itself is auto-cleaned by pytest, but the real /tmp is not.
    for _p in env._real_tmp_logs:
        Path(_p).unlink(missing_ok=True)


# ───────────────────────────── Arg validation ──────────────────────────────
class TestArgValidation:
    def test_missing_role_and_project_errors(self, cron):
        r = cron.run("--role", "")  # both end up empty
        assert r.returncode == 1
        assert "required" in (r.stdout + r.stderr)

    def test_no_args_errors(self, cron):
        # Pass an explicit empty role so argv isn't auto-filled by run().
        r = cron.run("--project", "hos")  # role missing
        assert r.returncode == 1
        assert "required" in (r.stdout + r.stderr)

    def test_invalid_role_rejected(self, cron):
        r = cron.run("--role", "wizard", "--project", "hos")
        assert r.returncode == 1
        assert "must be worker or overseer" in (r.stdout + r.stderr)

    def test_unknown_flag_shows_usage(self, cron):
        r = cron.run("--frobnicate", "x")
        assert r.returncode == 1
        assert "Usage:" in (r.stdout + r.stderr)


# ──────────────────────────── Registry resolution ──────────────────────────
class TestRegistryResolution:
    def test_unknown_project_errors(self, cron):
        r = cron.run("--role", "worker", "--project", "ghost")
        assert r.returncode == 1
        assert "no ghost_config_dir" in (r.stdout + r.stderr)

    def test_missing_role_root_errors(self, cron):
        # config_dir present but worker_root absent → distinct error.
        conf = cron.home / ".config" / "hos" / "projects.conf"
        conf.write_text(f"hos_config_dir={cron.home}/.config/hos\n")
        r = cron.run()
        assert r.returncode == 1
        assert "no hos_worker_root" in (r.stdout + r.stderr)

    def test_resolved_project_proceeds_past_registry(self, cron):
        # A fully resolvable project runs the whole happy path (claude stub fires).
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no hos_config_dir" not in r.stdout
        assert cron.claude_ran()


# ───────────────────── Session timeout resolution (#1434) ──────────────────
# Precedence: --max-seconds flag > HOS_CRON_MAX_SECONDS env > <project>_max_seconds
# in projects.conf > 1800 default. `run()`'s default env always sets
# HOS_CRON_MAX_SECONDS=0 (so the launcher doesn't wrap the claude stub in
# `timeout`) — tests below that exercise the conf/default tiers must override
# it to "" so the "env absent" branch is genuinely reached.
class TestMaxSecondsResolution:
    def test_flag_wins_over_env_and_conf(self, cron):
        cron.set_max_seconds_conf("300")
        r = cron.run(
            "--role",
            "worker",
            "--project",
            "hos",
            "--max-seconds",
            "5400",
            env_overrides={"HOS_CRON_MAX_SECONDS": "900"},
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.resolved_max_seconds() == "5400"

    def test_env_wins_over_conf(self, cron):
        cron.set_max_seconds_conf("300")
        r = cron.run(env_overrides={"HOS_CRON_MAX_SECONDS": "900"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.resolved_max_seconds() == "900"

    def test_conf_used_when_flag_and_env_absent(self, cron):
        cron.set_max_seconds_conf("300")
        r = cron.run(env_overrides={"HOS_CRON_MAX_SECONDS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.resolved_max_seconds() == "300"

    def test_default_used_when_nothing_set(self, cron):
        r = cron.run(env_overrides={"HOS_CRON_MAX_SECONDS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.resolved_max_seconds() == "1800"

    def test_zero_disables_cap_via_flag(self, cron):
        r = cron.run("--role", "worker", "--project", "hos", "--max-seconds", "0")
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.resolved_max_seconds() == "0"
        assert cron.claude_ran()

    def test_malformed_flag_value_fails_loudly(self, cron):
        r = cron.run("--role", "worker", "--project", "hos", "--max-seconds", "notanumber")
        assert r.returncode == 1
        out = r.stdout + r.stderr
        assert "invalid max-seconds value 'notanumber'" in out
        assert "--max-seconds flag" in out
        assert not cron.claude_ran()

    def test_malformed_env_value_fails_loudly(self, cron):
        r = cron.run(env_overrides={"HOS_CRON_MAX_SECONDS": "notanumber"})
        assert r.returncode == 1
        out = r.stdout + r.stderr
        assert "invalid max-seconds value 'notanumber'" in out
        assert "HOS_CRON_MAX_SECONDS env" in out
        assert not cron.claude_ran()

    def test_malformed_conf_value_fails_loudly(self, cron):
        cron.set_max_seconds_conf("notanumber")
        r = cron.run(env_overrides={"HOS_CRON_MAX_SECONDS": ""})
        assert r.returncode == 1
        out = r.stdout + r.stderr
        assert "invalid max-seconds value 'notanumber'" in out
        assert "hos_max_seconds in" in out
        assert not cron.claude_ran()


# ────────────────────────────── Overlap lock ───────────────────────────────
class TestOverlapLock:
    def test_live_holder_makes_second_invocation_exit_zero(self, cron):
        # Pre-seed the lock with a *live* pid (this test process) → held.
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")
        r = cron.run()
        assert r.returncode == 0
        assert "holds the lock" in r.stdout
        assert not cron.claude_ran(), "must not run work while another holder is live"

    def test_stale_dead_pid_lock_is_reclaimed(self, cron):
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "pid").write_text("99999999\n")  # never-alive pid
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "reclaiming stale lock" in r.stdout
        assert cron.claude_ran(), "after reclaim the cycle should proceed"

    def test_pid_written_is_the_launcher_pid(self, cron):
        # Seed a stale lock, then confirm the launcher overwrote the pid file with
        # its own pid. get_app_token (a direct child) snapshots both the pid file
        # and its own $PPID mid-run, before the EXIT trap removes the lock dir.
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "pid").write_text("99999999\n")
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        seen_lock_pid = cron.token_capture.read_text().strip()
        launcher_pid = cron.ppid_capture.read_text().strip()
        assert seen_lock_pid.isdigit()
        assert seen_lock_pid != "99999999", "stale pid should have been overwritten"
        assert seen_lock_pid == launcher_pid, "lock pid must be the launcher's own pid"

    def test_empty_pid_lock_is_not_reclaimed(self, cron):
        # #1002 (a): a fresh lock whose holder has done `mkdir` but not yet written
        # its pid presents an empty/absent pid file. A contender must read that as
        # "holder in-flight" and back off — NOT reclaim the live lock (which would
        # let both sessions run in one checkout). The dir is freshly created here,
        # so its age is well under the ceiling.
        cron.lock_dir.mkdir(parents=True)  # no pid file written yet
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "acquiring the lock" in r.stdout
        assert "reclaiming stale lock" not in r.stdout
        assert not cron.claude_ran(), "must not run work while a holder is mid-acquire"
        assert cron.lock_dir.exists(), "in-flight lock must not be removed"
        assert not (cron.lock_dir / "pid").exists(), "back-off must not stamp a pid"

    def test_old_lock_reclaimed_even_with_live_pid(self, cron):
        # #1002 (b): after a reboot the recorded PID can be reused by a long-lived
        # same-user process, so `kill -0` succeeds forever. A lock older than the
        # age ceiling (floored at 3600s here since HOS_CRON_MAX_SECONDS=0) must be
        # reclaimed regardless of PID liveness, bounding the standstill.
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")  # a genuinely live pid
        old = time.time() - 7200  # 2h ago, past the 1h ceiling
        os.utime(cron.lock_dir, (old, old))
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "reclaiming stale lock" in r.stdout
        assert "ceiling" in r.stdout
        assert cron.claude_ran(), "after the age-ceiling reclaim the cycle should proceed"

    # ── Reboot staleness (#1666) ─────────────────────────────────────────────
    # Ceiling raised well past any lock age here so only the boot-based fast
    # paths (never the age ceiling) can explain a reclaim.
    _HUGE_CEILING = {"HOS_CRON_MAX_SECONDS": str(10**9)}

    @staticmethod
    def _real_boot_id() -> str:
        try:
            return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except OSError:
            pytest.skip("no /proc boot_id on this platform")

    @staticmethod
    def _real_btime() -> int:
        try:
            for line in Path("/proc/stat").read_text().splitlines():
                if line.startswith("btime "):
                    return int(line.split()[1])
        except OSError:
            pass
        pytest.skip("no /proc/stat btime on this platform")

    def test_empty_pid_lock_predating_boot_is_reclaimed(self, cron):
        self._real_btime()
        cron.lock_dir.mkdir(parents=True)
        os.utime(cron.lock_dir, (1, 1))
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "#1666" in r.stdout
        assert "ceiling" not in r.stdout
        assert cron.claude_ran(), "after the boot-time reclaim the cycle should proceed"

    def test_fresh_empty_pid_lock_still_backs_off_1666(self, cron):
        cron.lock_dir.mkdir(parents=True)
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "acquiring the lock" in r.stdout
        assert not cron.claude_ran()

    def test_live_pid_with_different_boot_id_is_reclaimed(self, cron):
        self._real_boot_id()
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "boot_id").write_text("00000000-0000-0000-0000-000000000000\n")
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "#1666" in r.stdout
        assert "00000000-0000-0000-0000-000000000000" in r.stdout
        assert cron.claude_ran()

    def test_live_pid_same_boot_id_old_mtime_not_reclaimed(self, cron):
        boot_id = self._real_boot_id()
        btime = self._real_btime()
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "boot_id").write_text(boot_id + "\n")
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")
        os.utime(cron.lock_dir, (btime - 60, btime - 60))
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "holds the lock" in r.stdout
        assert not cron.claude_ran(), "no clock-based reclaim for a lock with a pid"

    def test_pidless_lock_with_real_boot_id_not_reclaimed_on_clock(self, cron):
        boot_id = self._real_boot_id()
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "boot_id").write_text(boot_id + "\n")
        os.utime(cron.lock_dir, (1, 1))
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "acquiring the lock" in r.stdout
        assert "reclaiming" not in r.stdout
        assert cron.lock_dir.exists()
        assert not cron.claude_ran()

    def test_live_pid_with_invalid_boot_id_not_reclaimed(self, cron):
        self._real_btime()
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "boot_id").write_text("not/valid!\n")
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")
        os.utime(cron.lock_dir, (1, 1))
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "holds the lock" in r.stdout
        assert "reclaiming" not in r.stdout
        assert not cron.claude_ran()

    def test_pidless_lock_with_mtime_equal_to_btime_not_reclaimed(self, cron):
        btime = self._real_btime()
        cron.lock_dir.mkdir(parents=True)
        os.utime(cron.lock_dir, (btime, btime))
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "acquiring the lock" in r.stdout
        assert "#1666" not in r.stdout
        assert not cron.claude_ran()

    def test_pidless_lock_with_unreadable_mtime_not_reclaimed(self, cron):
        self._real_btime()
        cron.lock_dir.mkdir(parents=True)
        os.utime(cron.lock_dir, (1, 1))
        # bindir is first on the launcher's pinned PATH; a failing `stat` makes
        # _stat_mtime fall back to 0, which the 0b guard must treat as unreadable.
        stub = cron.bindir / "stat"
        stub.write_text("#!/bin/sh\nexit 1\n")
        stub.chmod(0o755)
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "boot time or lock mtime unreadable" in r.stdout
        assert "#1666" not in r.stdout
        assert "acquiring the lock" in r.stdout
        assert not cron.claude_ran()

    def test_live_pid_with_short_non_uuid_boot_id_not_reclaimed(self, cron):
        self._real_boot_id()
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "boot_id").write_text("0\n")
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "holds the lock" in r.stdout
        assert "reclaiming" not in r.stdout
        assert not cron.claude_ran()

    def test_live_pid_without_boot_id_never_reclaimed_on_clock(self, cron):
        btime = self._real_btime()
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")
        os.utime(cron.lock_dir, (btime - 60, btime - 60))
        r = cron.run(env_overrides=self._HUGE_CEILING)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "holds the lock" in r.stdout
        assert not cron.claude_ran()

    def test_acquired_lock_records_boot_id(self, cron):
        boot_id = self._real_boot_id()
        # get_app_token (stub) runs mid-cycle; point its capture at boot_id too
        # by reading the lock dir from a wrapper around the existing stub.
        stub = cron.repo / "bootstrap" / "get_app_token.sh"
        seen = cron.token_capture.parent / "boot_id_seen.log"
        stub.write_text(
            stub.read_text().replace(
                "#!/usr/bin/env bash\n",
                "#!/usr/bin/env bash\n"
                f'cat "$HOS_STATE_DIR/locks/hos-cron-worker-hos.lock/boot_id" > "{seen}" 2>/dev/null || true\n',
                1,
            )
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert seen.read_text().strip() == boot_id

    def test_real_concurrent_invocations_only_one_proceeds(self, cron, tmp_path):
        # This test verifies genuine independent-process contention against the
        # SAME lock is handled correctly: two separately-launched hos-cron
        # processes for the same (role, project), racing real, concurrent
        # `mkdir` calls, with the second correctly backing off while the first
        # holds the lock (defense in depth — real #1002-style race coverage).
        # Every test above simulates a single process encountering an
        # already-existing lock directory pre-seeded on disk; this one uses
        # two actual OS processes instead.
        #
        # NOTE: this was originally written to reproduce #1265's own report of
        # "two real hos-cron processes for the same (role, project) alive at
        # once, one nested as a child of the other". It does NOT reproduce
        # that: #1265's observed shape (~2m37s gap between the two processes'
        # `ps` start times, direct parent→child ancestry, no second cron entry
        # point anywhere in cron/systemd) is now understood to be a single
        # process's own `_build_prompt | _run_claude` pipeline subshell
        # appearing in `ps` under the SAME cmdline as its parent — see the
        # comment above that pipeline in bin/hos-cron, and
        # test_pipeline_subshell_shows_nested_argv_child_benign_1265 below,
        # which pins that benign shape directly. No second process, and no
        # lock-race, was ever actually involved in #1265.
        #
        # The default claude stub exits immediately, too fast to reliably
        # overlap a second real invocation. Replace it with a gated version:
        # it signals "reached claude" via a marker file, then blocks until
        # released — holding the lock open for the whole window a genuinely
        # contended second process needs to observe it live.
        started = tmp_path / "a_started"
        release = tmp_path / "a_release"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n"
            "cat > /dev/null 2>&1 || true   # drain stdin (prompt pipe)\n"
            f'touch "{started}"\n'
            f'while [[ ! -f "{release}" ]]; do sleep 0.05; done\n'
            f'echo "ran" > "{cron.claude_log}"\n'
            "exit 0\n",
        )

        env = {
            "HOME": str(cron.home),
            "PATH": "/usr/bin:/bin",
            "HOS_STATE_DIR": str(cron.state),
            "HOS_CRON_JITTER_MAX": "0",
            "HOS_CRON_MAX_SECONDS": "0",
            "HOS_TEST_CLAUDE_LOG": str(cron.claude_log),
            "HOS_REPO_SLUG": "test-org/test-repo",
            "HOS_TEST_MILESTONELESS_ISSUES": "9001",
        }
        cron.write_usage_reading()
        proc_a = subprocess.Popen(
            [BASH, str(HOS_CRON), "--role", "worker", "--project", "hos"],
            cwd=str(cron.repo),
            env=child_env(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.time() + 10
            while not started.exists():
                assert (
                    proc_a.poll() is None
                ), f"process A exited before reaching claude: rc={proc_a.returncode}"
                assert time.time() < deadline, "process A never reached claude"
                time.sleep(0.05)

            # Process A now holds the real overlap lock and is blocked inside
            # claude. A second, independently-launched hos-cron process for
            # the SAME (role, project) must back off cleanly, not proceed.
            r_b = cron.run()
            assert r_b.returncode == 0, r_b.stdout + r_b.stderr
            assert "holds the lock" in r_b.stdout, r_b.stdout
            assert not cron.claude_ran(), "B must not reach claude while A genuinely holds the lock"
            assert cron.lock_dir.exists(), "A's lock must still be held after B backs off"

            release.touch()
            out_a, err_a = proc_a.communicate(timeout=10)
        finally:
            if proc_a.poll() is None:
                proc_a.kill()
                proc_a.communicate()

        assert proc_a.returncode == 0, out_a + err_a
        assert cron.claude_ran(), "A must complete its cycle once released"
        assert not cron.lock_dir.exists(), "the lock must be released once A exits (EXIT trap)"

    def test_pipeline_subshell_shows_nested_argv_child_benign_1265(self, cron, tmp_path):
        # Pins the actual #1265 shape as expected and benign: bin/hos-cron's
        # `_build_prompt | _run_claude` pipeline puts `_run_claude` (a shell
        # function, not an external binary) on the right of `|`, so bash forks
        # it without an execve() — the forked subshell keeps the SAME argv as
        # this script's own top-level invocation. Once this process is
        # blocked inside the claude stub, /proc must show a process whose
        # PPID is this top-level process's own PID and whose cmdline is
        # IDENTICAL to the `argv` list this test launches hos-cron with below
        # (the real invocation uses absolute paths, not the shorthand
        # `bash bin/hos-cron --role worker --project hos` used elsewhere in
        # this file for readability) — that nested, same-argv child is
        # exactly what #1265 observed and mistook for a
        # second concurrent cycle. It is not: the overlap lock is acquired
        # once, earlier in the script (see TestOverlapLock's other tests),
        # and this subshell never re-acquires it. Pinning this here means a
        # future host observation of the same shape does not get
        # re-investigated as a lock bug.
        #
        # Linux-only (/proc), which is fine for this repo's CI.
        started = tmp_path / "c_started"
        release = tmp_path / "c_release"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n"
            "cat > /dev/null 2>&1 || true   # drain stdin (prompt pipe)\n"
            f'touch "{started}"\n'
            f'while [[ ! -f "{release}" ]]; do sleep 0.05; done\n'
            f'echo "ran" > "{cron.claude_log}"\n'
            "exit 0\n",
        )

        argv = [BASH, str(HOS_CRON), "--role", "worker", "--project", "hos"]
        env = {
            "HOME": str(cron.home),
            "PATH": "/usr/bin:/bin",
            "HOS_STATE_DIR": str(cron.state),
            "HOS_CRON_JITTER_MAX": "0",
            "HOS_CRON_MAX_SECONDS": "0",
            "HOS_TEST_CLAUDE_LOG": str(cron.claude_log),
            "HOS_REPO_SLUG": "test-org/test-repo",
            "HOS_TEST_MILESTONELESS_ISSUES": "9001",
        }
        cron.write_usage_reading()
        proc = subprocess.Popen(
            argv,
            cwd=str(cron.repo),
            env=child_env(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.time() + 10
            while not started.exists():
                assert (
                    proc.poll() is None
                ), f"hos-cron exited before reaching claude: rc={proc.returncode}"
                assert time.time() < deadline, "hos-cron never reached claude"
                time.sleep(0.05)

            # Poll /proc briefly: the pipeline-subshell fork happens
            # essentially as soon as claude is reached, but leave a short
            # window for scheduling jitter.
            match_deadline = time.time() + 5
            nested_pid = None
            while nested_pid is None and time.time() < match_deadline:
                for entry in os.listdir("/proc"):
                    if not entry.isdigit():
                        continue
                    try:
                        with open(f"/proc/{entry}/status") as f:
                            status_text = f.read()
                        ppid_line = next(
                            line for line in status_text.splitlines() if line.startswith("PPid:")
                        )
                        ppid = int(ppid_line.split()[1])
                        if ppid != proc.pid:
                            continue
                        with open(f"/proc/{entry}/cmdline", "rb") as f:
                            raw_cmdline = f.read()
                    except (FileNotFoundError, ProcessLookupError, StopIteration):
                        continue  # process exited mid-scan — not a match
                    parts = [p for p in raw_cmdline.split(b"\0") if p]
                    cmdline = [p.decode() for p in parts]
                    if cmdline == argv:
                        nested_pid = int(entry)
                        break
                if nested_pid is None:
                    time.sleep(0.05)

            assert nested_pid is not None, (
                "expected a /proc child of the top-level hos-cron process "
                "with IDENTICAL argv (the benign _run_claude pipeline-"
                "subshell shape from #1265) — none found"
            )

            release.touch()
            out, err = proc.communicate(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

        assert proc.returncode == 0, out + err
        assert cron.claude_ran(), "the cycle must complete normally once released"


# ─────────────────────────────────── Wakeup ────────────────────────────────
class TestWakeupBackoff:
    def test_wakeup_file_is_consumed_and_cycle_runs(self, cron):
        cron.wakeup_worker.parent.mkdir(parents=True, exist_ok=True)
        cron.wakeup_worker.write_text('{"reason":"overseer-signal"}')
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "wakeup signal received" in r.stdout
        assert "reason=overseer-signal" in r.stdout
        assert not cron.wakeup_worker.exists(), "wakeup file must be consumed"
        assert cron.claude_ran()

    def test_legacy_wakeup_for_this_project_is_consumed(self, cron):
        # #995: an unscoped wakeup from an older launcher whose JSON names THIS
        # project is honored (back-compat) and consumed.
        cron.wakeup_worker_legacy.parent.mkdir(parents=True, exist_ok=True)
        cron.wakeup_worker_legacy.write_text('{"reason":"legacy-mine","project":"hos"}')
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "wakeup signal received" in r.stdout
        assert "reason=legacy-mine" in r.stdout
        assert (
            not cron.wakeup_worker_legacy.exists()
        ), "legacy wakeup for this project must be consumed"
        assert cron.claude_ran()

    def test_legacy_wakeup_without_project_is_consumed(self, cron):
        # #995: a truly pre-scoping signal (no "project" field) stays back-compat —
        # consumed by whichever cron fires, matching the old behavior.
        cron.wakeup_worker_legacy.parent.mkdir(parents=True, exist_ok=True)
        cron.wakeup_worker_legacy.write_text('{"reason":"legacy-global"}')
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "reason=legacy-global" in r.stdout
        assert not cron.wakeup_worker_legacy.exists()
        assert cron.claude_ran()

    def test_legacy_wakeup_for_other_project_is_not_stolen(self, cron):
        # #995 core fix: a legacy wakeup addressed to a DIFFERENT project must not
        # be consumed/rm'd by this project's cron — it is left for its owner.
        cron.wakeup_worker_legacy.parent.mkdir(parents=True, exist_ok=True)
        cron.wakeup_worker_legacy.write_text('{"reason":"legacy-theirs","project":"otherproj"}')
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "ignoring legacy wakeup" in r.stdout
        assert cron.wakeup_worker_legacy.exists(), "another project's wakeup must not be stolen"
        assert "reason=legacy-theirs" not in r.stdout

    def test_recent_last_run_no_longer_blocks_cycle(self, cron):
        # #1196: the idle backoff that used to skip a cycle when the last run was
        # recent is gone — every fire runs the cycle regardless of last-run age.
        cron.last_run_file.parent.mkdir(parents=True, exist_ok=True)
        now = int(subprocess.run(["date", "+%s"], capture_output=True, text=True).stdout)
        cron.last_run_file.write_text(str(now))
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "idle backoff" not in r.stdout
        assert "s since last run" in r.stdout
        assert cron.claude_ran(), "a recent last-run must not skip the cycle"

    def test_stale_last_run_logs_elapsed_and_runs(self, cron):
        cron.last_run_file.parent.mkdir(parents=True, exist_ok=True)
        now = int(subprocess.run(["date", "+%s"], capture_output=True, text=True).stdout)
        cron.last_run_file.write_text(str(now - 100_000))
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "s since last run" in r.stdout
        assert cron.claude_ran()


# ───────────────────────── Git sync divergence (#996) ──────────────────────
class TestGitSyncDivergence:
    def test_diverged_local_main_skips_cycle_fail_closed(self, cron):
        # #996: a stray local commit (killed-session state) makes `pull --ff-only`
        # fail forever. The launcher must detect the divergence, log loudly, and
        # skip the cycle fail-closed instead of silently building from a stale base.
        cron.git_init_diverged_main()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "DIVERGED" in r.stdout
        assert "#996" in r.stdout
        assert not cron.claude_ran(), "diverged main must skip the cycle (no build)"

    def test_ff_only_failure_without_divergence_still_runs(self, cron):
        # A plain git repo with no upstream: `pull --ff-only` fails but local main
        # is NOT ahead of origin/main — nothing was masked, so the cycle proceeds
        # (no false-positive divergence halt).
        cron.git_init_repo()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "DIVERGED" not in r.stdout
        assert cron.claude_ran()

    def test_squash_merged_feature_branch_does_not_deadlock(self, cron):
        # #1044 bug repro: HEAD parked on a feature branch whose commit was
        # squash-merged into origin/main (new SHA, same content) with the remote
        # branch deleted. The old guard measured `origin/main..HEAD` and saw the
        # feature branch's own commits as "diverged local main" forever — this
        # is the state that deadlocked the worker for 11+ hours after every
        # merge. It must not falsely halt the cycle.
        cron.git_init_squash_merged_feature_branch()
        assert cron.current_branch() == "feat/1032-thing"
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "DIVERGED" not in r.stdout, r.stdout
        assert cron.claude_ran()

    def test_squash_merged_feature_branch_returns_to_main(self, cron):
        # #1044 durable fix: once a feature branch's upstream is gone (merged &
        # pruned), the launcher must check out `main` so the checkout doesn't
        # accumulate dead branches indefinitely and future branches are cut from
        # a base that reflects the merge.
        cron.git_init_squash_merged_feature_branch()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.current_branch() == "main"
        assert "returned to main" in r.stdout
        assert "#1044" in r.stdout

    def test_dirty_tree_blocking_ff_only_skips_cycle_fail_closed(self, cron):
        # #1393: local main has no unpushed commits (the #996 stray-commit
        # check finds nothing), but an uncommitted tracked-file change blocks
        # `merge --ff-only`. Previously this was masked by `|| true` and the
        # cycle proceeded to build against a stale main with no signal
        # anywhere. It must now be detected and fail closed, same as #996.
        cron.git_init_dirty_main_blocks_ff()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "could not fast-forward" in r.stdout
        assert "#1393" in r.stdout
        assert not cron.claude_ran(), "blocked fast-forward must skip the cycle (no build)"

    def test_open_feature_branch_with_live_upstream_is_left_alone(self, cron):
        # A feature branch whose PR is still open (remote branch still exists)
        # must NOT be swept back to main mid-build.
        cron.git_init_open_feature_branch()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "returned to main" not in r.stdout
        assert "DIVERGED" not in r.stdout
        assert cron.current_branch() == "feat/in-progress"
        assert cron.claude_ran()


# ──────────── Diverged-main escalation, no recovery path (#1510) ────────────
class TestMainDivergedEscalation:
    """The #996 guard above correctly detects and fail-closes on a diverged
    local main, but on its own repeats the same log line every cycle forever
    with nobody notified. HOS_DIVERGED_MAIN_MAX_ATTEMPTS (default 3) bounds
    how many consecutive occurrences fail-close silently before a needs-human
    issue is filed."""

    def test_first_occurrence_does_not_escalate(self, cron):
        cron.git_init_diverged_main()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "consecutive occurrence 1/3" in r.stdout
        assert not cron.aa_issue_created(), "must not escalate on first occurrence"
        assert cron.main_diverged_state_file().read_text().strip() == "1"

    def test_second_occurrence_still_does_not_escalate(self, cron):
        cron.git_init_diverged_main()
        cron.main_diverged_state_file().parent.mkdir(parents=True, exist_ok=True)
        cron.main_diverged_state_file().write_text("1\n")
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "consecutive occurrence 2/3" in r.stdout
        assert not cron.aa_issue_created()
        assert cron.main_diverged_state_file().read_text().strip() == "2"

    def test_third_consecutive_occurrence_escalates(self, cron):
        cron.git_init_diverged_main()
        cron.main_diverged_state_file().parent.mkdir(parents=True, exist_ok=True)
        cron.main_diverged_state_file().write_text("2\n")
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "consecutive occurrence 3/3" in r.stdout
        assert cron.aa_issue_created(), "3rd consecutive occurrence must escalate (#1510)"
        assert cron.aa_issue_label() == "needs-human,priority:critical"
        assert "#1510" in cron.aa_issue_body()
        assert "3 consecutive cycles" in cron.aa_issue_body()

    def test_custom_threshold_escalates_immediately(self, cron):
        cron.git_init_diverged_main()
        r = cron.run(env_overrides={"HOS_DIVERGED_MAIN_MAX_ATTEMPTS": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.aa_issue_created(), "threshold of 1 must escalate on first occurrence"

    def test_dedup_avoids_duplicate_issue(self, cron):
        cron.git_init_diverged_main()
        cron.main_diverged_state_file().parent.mkdir(parents=True, exist_ok=True)
        cron.main_diverged_state_file().write_text("2\n")
        r = cron.run(env_overrides={"HOS_TEST_MAIN_DIVERGED_OPEN_NUMS": "555"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.aa_issue_created(), "existing issue #555 → must not file a duplicate"
        assert "already open" in r.stdout

    def test_dedup_query_failure_fails_closed(self, cron):
        cron.git_init_diverged_main()
        cron.main_diverged_state_file().parent.mkdir(parents=True, exist_ok=True)
        cron.main_diverged_state_file().write_text("2\n")
        r = cron.run(env_overrides={"HOS_TEST_MAIN_DIVERGED_QUERY_FAIL": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.aa_issue_created(), "dedup query failed → must fail closed, not file"
        assert "fail-closed" in r.stdout

    def test_counter_resets_once_recovered(self, cron):
        cron.git_init_repo()  # not diverged
        cron.main_diverged_state_file().parent.mkdir(parents=True, exist_ok=True)
        cron.main_diverged_state_file().write_text("2\n")
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.main_diverged_state_file().exists(), "recovery must reset the counter"
        assert cron.claude_ran()

    def test_overseer_role_also_tracked_and_escalates(self, cron):
        """#1510 was found on the overseer's clone — the guard runs for both
        roles and must escalate identically."""
        cron.git_init_diverged_main()
        state = cron.main_diverged_state_file(role="overseer")
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text("2\n")
        # An open, actionable PR (matches the real incident, #1510) so the
        # overseer's own actionable-work gate doesn't skip the cycle before
        # ever reaching the git-sync divergence check below it.
        r = cron.run(role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.aa_issue_created()


# ───────────────────────────── Auth bootstrap (#728) ───────────────────────
class TestClaudeAuthBootstrap:
    def test_missing_claude_auth_env_is_ex_config(self, cron):
        cron.auth_env.unlink()
        r = cron.run()
        assert r.returncode == 78, "missing claude-auth.env must exit EX_CONFIG (78)"
        assert "missing" in r.stdout
        assert not cron.claude_ran()

    def test_empty_oauth_token_is_ex_config(self, cron):
        cron.auth_env.write_text("CLAUDE_CODE_OAUTH_TOKEN=\n")
        r = cron.run()
        assert r.returncode == 78
        assert "CLAUDE_CODE_OAUTH_TOKEN not set" in r.stdout
        assert not cron.claude_ran()

    def test_api_key_unset_before_claude_invoke(self, cron):
        # A shadowing ANTHROPIC_API_KEY in the environment must be cleared so the
        # OAuth subscription token wins (#728).
        r = cron.run(env_overrides={"ANTHROPIC_API_KEY": "sk-shadow-should-be-cleared"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.claude_ran()
        assert "api_key=UNSET" in cron.claude_record()
        assert "auth_token=UNSET" in cron.claude_record()
        assert "oauth=sk-ant-oat01-TESTTOKEN" in cron.claude_record()


# ───────────────────────────── Identity guard ──────────────────────────────
class TestIdentityGuard:
    def test_login_mismatch_exits_one(self, cron):
        r = cron.run(env_overrides={"HOS_TEST_BOT_LOGIN": "imposter[bot]"})
        assert r.returncode == 1
        assert "IDENTITY GUARD FAILED" in r.stdout
        assert not cron.claude_ran()

    def test_expected_login_unset_exits_one(self, cron):
        # get_app_token emits an empty HOS_EXPECTED_BOT_LOGIN → guard fails closed.
        r = cron.run(env_overrides={"HOS_TEST_EXPECTED_BOT": ""})
        assert r.returncode == 1
        assert "IDENTITY GUARD FAILED" in r.stdout
        assert not cron.claude_ran()

    def test_matching_login_proceeds(self, cron):
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert f"Authenticated as {EXPECTED_BOT}" in r.stdout
        assert cron.claude_ran()


# ─────────────────────────── Cycle identity (#967) ──────────────────────────
class TestCycleIdentity:
    """bin/hos-cron mints HOS_CYCLE_ID / HOS_CYCLE_ROLE / HOS_CYCLE_TOKEN once
    per invocation and exports them into the launched Claude session's
    environment (ADR-037 AD-5). This is P1: mechanism only — nothing reads
    these yet (bootstrap/submit_pr.sh's enforcement check is P2). This suite
    covers the launcher side of the contract only."""

    def _env(self, cron, role="worker", project="hos", env_overrides=None) -> dict:
        r = cron.run(role=role, project=project, env_overrides=env_overrides)
        assert r.returncode == 0, r.stdout + r.stderr
        out = {}
        for line in cron.claude_record().splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                out[k] = v
        return out

    def test_cycle_vars_are_minted_and_exported(self, cron):
        env = self._env(cron)
        assert env.get("cycle_id", "UNSET") != "UNSET"
        assert env.get("cycle_role", "UNSET") != "UNSET"
        assert env.get("cycle_token", "UNSET") != "UNSET"

    def test_cycle_id_matches_the_documented_grammar(self, cron):
        import re

        env = self._env(cron)
        assert re.match(r"^[A-Za-z0-9._-]+$", env["cycle_id"]), env["cycle_id"]
        assert env["cycle_id"].startswith("worker-hos-")

    def test_cycle_token_is_a_12_digit_utc_timestamp(self, cron):
        import re

        env = self._env(cron)
        assert re.match(r"^\d{12}$", env["cycle_token"]), env["cycle_token"]

    def test_cycle_role_matches_the_invoked_role(self, cron):
        env = self._env(cron, role="worker")
        assert env["cycle_role"] == "worker"

    def test_overseer_also_receives_a_cycle_identity(self, cron):
        # AD-5: minted for BOTH roles. The overseer creates no branches, but
        # withholding the identity would be a role-detection heuristic, which
        # AD-5 explicitly avoids — role scoping is enforced by the recorded
        # role= value in the ownership record (P2), not by minting selectively.
        # An actionable open PR is stubbed so the overseer's own PR pre-filter
        # (unrelated to #967) reaches the Claude launch at all.
        env = self._env(
            cron,
            role="overseer",
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
            },
        )
        assert env.get("cycle_id", "UNSET") != "UNSET"
        assert env["cycle_role"] == "overseer"

    def test_two_invocations_mint_different_cycle_ids(self, cron):
        env1 = self._env(cron)
        # Clear the claude log so the second invocation's record isn't confused
        # with the first's.
        if cron.claude_log.exists():
            cron.claude_log.unlink()
        env2 = self._env(cron)
        assert env1["cycle_id"] != env2["cycle_id"]


# ───────────── Per-role disk temp dir (#2054, TD §2A.3, test L1) ─────────────
class TestHosTmpDir:
    """bin/hos-cron exports TMPDIR, CLAUDE_CODE_TMPDIR and HOS_TMP_DIR, all set
    to <HOS_TMP_ROOT>/<RoleDir>, into the launched session. The fake repo has no
    config.sh, so the root is the default <repo>/../.tmp."""

    def _record(self, cron) -> dict:
        out = {}
        for line in cron.claude_record().splitlines():
            key, _, value = line.partition("=")
            out[key] = value
        return out

    @pytest.mark.parametrize(
        "role,role_dir,env_overrides",
        [
            ("worker", "Worker", None),
            ("overseer", "Overseer", {"HOS_TEST_OPEN_PR_NUMS": "856"}),
        ],
    )
    def test_session_gets_the_three_variables_and_a_0700_dir(
        self, cron, role, role_dir, env_overrides
    ):
        r = cron.run(role=role, env_overrides=env_overrides)
        assert r.returncode == 0, r.stdout + r.stderr
        expected = cron.repo.parent / ".tmp" / role_dir
        rec = self._record(cron)
        assert rec["tmpdir"] == str(expected)
        assert rec["claude_code_tmpdir"] == str(expected)
        assert rec["hos_tmp_dir"] == str(expected)
        assert expected.is_dir()
        assert (expected.stat().st_mode & 0o777) == 0o700

    def test_resolver_failure_warns_audits_and_continues(self, cron):
        cron.install_cycle_log()
        _write_exec(
            cron.repo / "bootstrap" / "lib" / "hos_tmp_root.py",
            "#!/usr/bin/env python3\nimport sys\nsys.stderr.write('hos_tmp_root: boom\\n')\nsys.exit(3)\n",
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        warns = [ln for ln in r.stdout.splitlines() if "HOS tmp root unusable" in ln]
        assert len(warns) == 1, r.stdout
        assert "boom" in warns[0] and "TMPDIR left as-is" in warns[0]
        records = cron.audit_records("cycle-tmp-root-fallback")
        assert len(records) == 1
        assert "boom" in json.dumps(records[0])
        rec = self._record(cron)
        # TMPDIR stays whatever was inherited (the hygiene fixture's session dir here).
        assert not rec["tmpdir"].endswith("/.tmp/Worker")
        assert (rec["claude_code_tmpdir"], rec["hos_tmp_dir"]) == (
            "UNSET",
            "UNSET",
        ), "a failed resolve must export none of the three"
        assert cron.claude_record(), "the cycle must still reach the launched session"

    def test_a_refused_adoption_surfaces_the_remedy_in_the_warning_and_the_audit(self, cron):
        cron.install_cycle_log()
        foreign = cron.repo.parent / "otherproj"
        for sub in (".git", "src"):
            (foreign / "Worker" / sub).mkdir(parents=True)
        cfg = cron.repo / "scripts" / "framework" / "config.sh"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(f'export HOS_TMP_ROOT="{foreign}"\n')
        r = cron.run()
        assert r.returncode == 0 and cron.claude_ran(), r.stdout + r.stderr
        line = next(ln for ln in r.stdout.splitlines() if "HOS tmp root unusable" in ln)
        assert "refusing to adopt" in line and "Remedy:" in line and "--reviewed" in line
        (record,) = cron.audit_records("cycle-tmp-root-fallback")
        assert "Remedy:" in json.dumps(record)
        assert not (foreign / "Worker" / ".hos-tmp-root").exists()

    def test_resolver_reason_is_stripped_of_control_bytes_in_the_log(self, cron):
        _write_exec(
            cron.repo / "bootstrap" / "lib" / "hos_tmp_root.py",
            "#!/usr/bin/env python3\nimport sys\n"
            "sys.stderr.write('hos_tmp_root: evil\\x1b[31mred\\x07bell\\n')\nsys.exit(3)\n",
        )
        r = cron.run()
        line = next(ln for ln in r.stdout.splitlines() if "HOS tmp root unusable" in ln)
        assert "evil" in line and not any(ord(c) < 32 for c in line)


# ───────────── Low-space trigger (#2054, TD §8.5, test C2) ─────────────
class TestLowSpaceTrigger:
    """bin/hos-cron runs `tmp_reaper.py --if-low-space` once per lock-acquiring cycle,
    after the TMPDIR export and before the usage-pause gate. The reaper is a stub."""

    @pytest.fixture
    def reaper(self, cron):
        log = cron.repo.parent / "reaper_calls.log"
        stub = cron.repo / "bootstrap" / "tmp_reaper.py"
        _write_exec(
            stub,
            "#!/usr/bin/env python3\n"
            "import os, sys, time\n"
            f"open({str(log)!r}, 'a').write("
            "' '.join(sys.argv[1:]) + ' TMPDIR=' + os.environ.get('TMPDIR', '-') + '\\n')\n"
            "time.sleep(float(os.environ.get('HOS_TEST_REAPER_SLEEP', '0')))\n"
            "print(os.environ.get('HOS_TEST_REAPER_OUT', 'TMP_REAPER_PROBE ok'))\n"
            "sys.exit(int(os.environ.get('HOS_TEST_REAPER_RC', '0')))\n",
        )
        cron.install_cycle_log()
        return SimpleNamespace(
            log=log, calls=lambda: log.read_text().splitlines() if log.exists() else []
        )

    def test_invoked_once_with_the_documented_arguments(self, cron, reaper):
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        calls = reaper.calls()
        assert len(calls) == 1
        expected_root = cron.repo.parent / ".tmp"
        assert calls[0].startswith(
            f"--if-low-space --summary-only --max-seconds 20 --root /tmp --hos-tmp-root {expected_root}"
        )
        assert f"TMPDIR={expected_root}/Worker" in calls[0], "runs after the TMPDIR export"

    def test_hos_tmp_root_pair_is_absent_when_the_resolver_fails(self, cron, reaper):
        _write_exec(
            cron.repo / "bootstrap" / "lib" / "hos_tmp_root.py",
            "#!/usr/bin/env python3\nimport sys\nsys.stderr.write('hos_tmp_root: boom\\n')\nsys.exit(3)\n",
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert len(reaper.calls()) == 1 and "--hos-tmp-root" not in reaper.calls()[0]

    def test_the_reaper_log_is_bounded_to_200_lines(self, cron, reaper):
        flood = "\n".join(f"REAP T file /x/{i} 1" for i in range(500))
        r = cron.run(env_overrides={"HOS_TEST_REAPER_OUT": flood + "\nTMP_REAPER_PROBE ok"})
        assert r.returncode == 0
        assert len([ln for ln in r.stdout.splitlines() if " REAP T file /x/" in ln]) <= 200

    def test_still_invoked_when_the_token_mint_fails(self, cron, reaper):
        _write_exec(cron.repo / "bootstrap" / "get_app_token.sh", "#!/usr/bin/env bash\nexit 1\n")
        cron.run()
        assert len(reaper.calls()) == 1

    def test_not_invoked_when_suspended_or_lock_held(self, cron, reaper):
        cron.suspend_file().parent.mkdir(parents=True, exist_ok=True)
        cron.suspend_file().write_text(json.dumps({"suspended_at": "2026-06-23T00:00:00Z"}))
        cron.run()
        assert reaper.calls() == []
        cron.suspend_file().unlink()
        cron.lock_dir.mkdir(parents=True)
        (cron.lock_dir / "pid").write_text(f"{os.getpid()}\n")
        r = cron.run()
        assert "holds the lock" in r.stdout and reaper.calls() == []

    def test_runs_before_the_usage_pause_gate(self, cron, reaper):
        r = cron.run()
        out = r.stdout
        assert out.index("TMP_REAPER_PROBE ok") < out.index("[USAGE-OK]"), out

    def test_a_healthy_probe_adds_no_audit_record(self, cron, reaper):
        cron.run()
        assert cron.audit_records("cycle-tmp-reap") == []

    @pytest.mark.parametrize(
        "env",
        [
            {"HOS_TEST_REAPER_OUT": "TMP_REAPER_PROBE low roots=/tmp\nTMP_REAPER roots=1 reaped=3"},
            {"HOS_TEST_REAPER_RC": "1"},
        ],
    )
    def test_a_low_probe_or_failure_is_audited_and_the_cycle_continues(self, cron, reaper, env):
        r = cron.run(env_overrides=env)
        assert r.returncode == 0 and cron.claude_ran(), r.stdout + r.stderr
        records = cron.audit_records("cycle-tmp-reap")
        assert len(records) == 1
        if "HOS_TEST_REAPER_RC" in env:
            assert records[0]["rc"] == 1
        else:
            assert "TMP_REAPER_PROBE low roots=/tmp" in json.dumps(records[0])

    @pytest.mark.skipif(shutil.which("timeout") is None, reason="needs timeout(1)")
    def test_a_reaper_past_the_bound_is_killed_and_the_cycle_continues(self, cron, reaper):
        text = HOS_CRON.read_text()
        assert "_TR_CHECK_TIMEOUT_S=30" in text and "_TR_CHECK_KILL_AFTER_S=5" in text
        launcher = cron.copy_launcher(with_lib=True)
        launcher.write_text(
            launcher.read_text()
            .replace("_TR_CHECK_TIMEOUT_S=30", "_TR_CHECK_TIMEOUT_S=1")
            .replace("_TR_CHECK_KILL_AFTER_S=5", "_TR_CHECK_KILL_AFTER_S=1")
        )
        launcher.chmod(0o755)
        r = cron.run(launcher=launcher, env_overrides={"HOS_TEST_REAPER_SLEEP": "30"}, timeout=25)
        assert r.returncode == 0 and cron.claude_ran(), r.stdout + r.stderr
        assert len(cron.audit_records("cycle-tmp-reap")) == 1


# ───────────── Branch-count cycle-log line (#2288 S4, TD tests H1-H8) ─────────────
class TestBranchCounts:
    """The worker and overseer run `readopt branch-counts` after `reap-landed`. readopt.py is a
    stub that dispatches on its subcommand (worker cycles also call `reap-landed`)."""

    VALID = (
        "BRANCH-COUNTS role={role} local=3 local_recorded=1 remote={remote} threshold={thr} over=0"
    )

    @pytest.fixture
    def stub(self, cron):
        log = cron.repo.parent / "readopt_calls.log"
        _write_exec(
            cron.repo / "scripts" / "automation" / "readopt.py",
            "import os, sys, time\n"
            f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1] != 'branch-counts':\n"
            "    sys.exit(0)\n"
            "a = sys.argv[2:]\n"
            "role = a[a.index('--role') + 1]\n"
            "thr = a[a.index('--threshold') + 1] if '--threshold' in a else '5'\n"
            "remote = 'skipped' if '--local-only' in a else '2'\n"
            "valid = ('BRANCH-COUNTS role=%s local=3 local_recorded=1 remote=%s threshold=%s over=0'\n"
            "         % (role, remote, thr))\n"
            "mode = os.environ.get('HOS_TEST_BC_MODE', 'ok')\n"
            "if mode == 'ok':\n"
            "    print(valid)\n"
            "elif mode == 'rc1':\n"
            "    print('boom'); sys.exit(1)\n"
            "elif mode == 'sleep':\n"
            "    time.sleep(30)\n"
            "elif mode == 'garbage':\n"
            "    print('hello world')\n"
            "elif mode == 'forged':\n"
            "    print(valid + '; rm -rf /')\n"
            "    print('BRANCH-COUNTS role=worker local=1\\nlocal_recorded=1 remote=1 threshold=5 over=1')\n"
            "elif mode == 'suffix':\n"
            "    print(valid + os.environ['HOS_TEST_BC_SUFFIX'])\n"
            "elif mode == 'two':\n"
            "    print(valid)\n"
            "    print(valid.replace('local=3', 'local=9'))\n"
            "elif mode == 'mismatch':\n"
            "    print(valid.replace('role=' + role, 'role=' + ('overseer' if role == 'worker' else 'worker')))\n",
        )
        cron.install_cycle_log()
        return SimpleNamespace(
            log=log, calls=lambda: log.read_text().splitlines() if log.exists() else []
        )

    @staticmethod
    def bc_calls(stub):
        return [c for c in stub.calls() if c.startswith("branch-counts")]

    def test_h1_worker_prints_line_and_audits(self, cron, stub):
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "readopt: BRANCH-COUNTS role=worker local=3 local_recorded=1 remote=2" in r.stdout
        recs = cron.audit_records("cycle-branch-counts")
        assert len(recs) == 1
        assert (recs[0]["role"], recs[0]["local"], recs[0]["local_recorded"]) == ("worker", 3, 1)
        assert (recs[0]["remote"], recs[0]["threshold"], recs[0]["over"]) == (2, 40, 0)
        (call,) = self.bc_calls(stub)
        assert "--role worker" in call and "--local-only" not in call

    def test_h2_overseer_is_local_only(self, cron, stub):
        r = cron.run(role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert r.returncode == 0, r.stdout + r.stderr
        (call,) = self.bc_calls(stub)
        assert "--role overseer" in call and "--local-only" in call
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert rec["role"] == "overseer" and rec["remote"] == "skipped"

    @pytest.mark.parametrize("mode", ["rc1", "garbage"])
    def test_h3_failure_is_fail_open(self, cron, stub, mode):
        r = cron.run(env_overrides={"HOS_TEST_BC_MODE": mode})
        assert r.returncode == 0 and cron.claude_ran(), r.stdout + r.stderr
        assert "WARN: readopt branch-counts failed" in r.stdout
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert rec["local"] == "unknown" and rec["remote"] == "unknown" and rec["over"] == 0
        assert rec["reason"] == ("rc=1" if mode == "rc1" else "no-report")

    @pytest.mark.skipif(shutil.which("timeout") is None, reason="needs timeout(1)")
    def test_h3_timeout_is_fail_open(self, cron, stub):
        text = HOS_CRON.read_text()
        assert "timeout --kill-after=10 90" in text
        launcher = cron.copy_launcher(with_lib=True)
        launcher.write_text(
            launcher.read_text().replace("timeout --kill-after=10 90", "timeout --kill-after=1 1")
        )
        launcher.chmod(0o755)
        r = cron.run(launcher=launcher, env_overrides={"HOS_TEST_BC_MODE": "sleep"}, timeout=25)
        assert r.returncode == 0 and cron.claude_ran(), r.stdout + r.stderr
        assert "branch-counts failed (rc=124 timeout)" in r.stdout
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert rec["local"] == "unknown" and rec["reason"] == "rc=124 timeout"

    def test_h4_disabled_by_env(self, cron, stub):
        cron.run(env_overrides={"HOS_BRANCH_COUNTS": "0"})
        assert self.bc_calls(stub) == []
        assert cron.audit_records("cycle-branch-counts") == []

    def test_h5_invalid_threshold_falls_back_to_40(self, cron, stub):
        r = cron.run(env_overrides={"HOS_BRANCH_COUNT_WARN": "abc"})
        assert "WARN: invalid HOS_BRANCH_COUNT_WARN — using 40 (#2288)" in r.stdout
        (call,) = self.bc_calls(stub)
        assert "--threshold 40" in call

    def test_h5_unset_threshold_defaults_to_40(self, cron, stub):
        cron.run()
        (call,) = self.bc_calls(stub)
        assert "--threshold 40" in call

    def test_h5_valid_threshold_is_passed(self, cron, stub):
        cron.run(env_overrides={"HOS_BRANCH_COUNT_WARN": "12"})
        (call,) = self.bc_calls(stub)
        assert "--threshold 12" in call

    def test_h6_runs_after_reap_landed(self, cron, stub):
        cron.run()
        kinds = [c.split()[0] for c in stub.calls()]
        assert kinds.index("reap-landed") < kinds.index("branch-counts")

    def test_h7_forged_lines_never_reach_the_audit(self, cron, stub):
        r = cron.run(env_overrides={"HOS_TEST_BC_MODE": "forged"})
        assert r.returncode == 0, r.stdout + r.stderr
        recs = cron.audit_records("cycle-branch-counts")
        assert len(recs) == 1 and recs[0]["reason"] == "no-report"
        assert "rm -rf" not in json.dumps(recs)

    def test_h8_first_match_only_and_role_must_match(self, cron, stub):
        cron.run(env_overrides={"HOS_TEST_BC_MODE": "two"})
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert rec["local"] == 3

    def test_h8_role_mismatch_is_no_report(self, cron, stub):
        cron.run(env_overrides={"HOS_TEST_BC_MODE": "mismatch"})
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert rec["reason"] == "no-report" and rec["local"] == "unknown"

    def test_step_skipped_when_readopt_absent(self, cron):
        cron.install_cycle_log()
        cron.run()
        assert cron.audit_records("cycle-branch-counts") == []

    # ---- #2629 S2: keep fields (TD H9-H14) ----
    KEEP_FIELDS = ("keep_age_m", "keep_mode", "keep_total", "keep")

    def _suffix_run(self, cron, suffix):
        r = cron.run(env_overrides={"HOS_TEST_BC_MODE": "suffix", "HOS_TEST_BC_SUFFIX": suffix})
        assert r.returncode == 0, r.stdout + r.stderr
        (rec,) = cron.audit_records("cycle-branch-counts")
        return r, rec

    def test_h9_keep_fields_are_audited(self, cron, stub):
        _, rec = self._suffix_run(
            cron, " keep_age_m=42 keep_mode=on keep_total=7 keep=grace:5,unlanded-open-issue:2"
        )
        assert (rec["keep_age_m"], rec["keep_mode"], rec["keep_total"]) == (42, "on", 7)
        assert rec["keep"] == "grace:5,unlanded-open-issue:2"
        assert (rec["local"], rec["local_recorded"], rec["remote"]) == (3, 1, 2)
        assert "reason" not in rec

    def test_h10_old_format_line_still_audits_counts_with_unknown_keep(self, cron, stub):
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert rec["local"] == 3 and "reason" not in rec
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)

    def test_h11_forged_keep_tail_is_no_report(self, cron, stub):
        r, rec = self._suffix_run(
            cron, " keep_age_m=1 keep_mode=on keep_total=1 keep=grace:1; rm -rf /"
        )
        assert rec["reason"] == "no-report"
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)
        assert "rm -rf" not in json.dumps(cron.audit_records("cycle-branch-counts"))

    def test_h12_oversize_keep_list_audits_counts_but_not_the_list(self, cron, stub):
        long_list = ",".join(["grace:1"] * 160)
        assert len(long_list) > 1024
        _, rec = self._suffix_run(
            cron, f" keep_age_m=1 keep_mode=on keep_total=160 keep={long_list}"
        )
        assert rec["local"] == 3 and "reason" not in rec
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)

    def test_h13_partially_unknown_keep_is_all_unknown(self, cron, stub):
        _, rec = self._suffix_run(cron, " keep_age_m=3 keep_mode=unknown keep_total=7 keep=grace:7")
        assert rec["local"] == 3 and "reason" not in rec
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)

    @pytest.mark.parametrize(
        "suffix",
        [
            " keep_age_m=unknown keep_mode=on keep_total=7 keep=grace:7",
            " keep_age_m=3 keep_mode=on keep_total=unknown keep=grace:7",
            " keep_age_m=3 keep_mode=on keep_total=7 keep=unknown",
        ],
    )
    def test_h13_each_single_unknown_keep_field_makes_all_unknown(self, cron, stub, suffix):
        _, rec = self._suffix_run(cron, suffix)
        assert rec["local"] == 3 and "reason" not in rec
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)

    def test_h9_dry_run_keep_mode_is_audited(self, cron, stub):
        _, rec = self._suffix_run(cron, " keep_age_m=2 keep_mode=dry-run keep_total=1 keep=none")
        assert rec["keep_mode"] == "dry-run" and rec["keep"] == "none" and rec["keep_age_m"] == 2

    def test_h12_keep_list_of_exactly_1024_chars_is_audited(self, cron, stub):
        long_list = ",".join(["grace:1"] * 126 + ["grace:1" + "0" * 9])
        assert len(long_list) == 1024
        _, rec = self._suffix_run(cron, f" keep_age_m=1 keep_mode=on keep_total=1 keep={long_list}")
        assert rec["keep"] == long_list and rec["keep_mode"] == "on"

    def test_h12_keep_list_of_1025_chars_is_not_audited(self, cron, stub):
        long_list = ",".join(["grace:1"] * 126 + ["grace:1" + "0" * 10])
        assert len(long_list) == 1025
        _, rec = self._suffix_run(cron, f" keep_age_m=1 keep_mode=on keep_total=1 keep={long_list}")
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)

    def test_h13_a_21_reason_keep_list_including_worktree_released_is_audited(self, cron, stub):
        # 21 is the full vocabulary (#2644); _BC_RE has no pair bound of its own, the
        # reader's regex caps the state line at 21 pairs.
        names = [f"reason-{c}" for c in "abcdefghijklmnopqrst"] + ["worktree-released"]
        listing = ",".join(f"{n}:1" for n in names)
        _, rec = self._suffix_run(cron, f" keep_age_m=1 keep_mode=on keep_total=21 keep={listing}")
        assert rec["keep"] == listing and rec["keep_total"] == 21

    @pytest.mark.parametrize("mode", ["rc1", "garbage"])
    def test_h14_failure_paths_carry_unknown_keep_fields(self, cron, stub, mode):
        cron.run(env_overrides={"HOS_TEST_BC_MODE": mode})
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)

    @pytest.mark.skipif(shutil.which("timeout") is None, reason="needs timeout(1)")
    def test_h14_timeout_path_carries_unknown_keep_fields(self, cron, stub):
        launcher = cron.copy_launcher(with_lib=True)
        launcher.write_text(
            launcher.read_text().replace("timeout --kill-after=10 90", "timeout --kill-after=1 1")
        )
        launcher.chmod(0o755)
        cron.run(launcher=launcher, env_overrides={"HOS_TEST_BC_MODE": "sleep"}, timeout=25)
        (rec,) = cron.audit_records("cycle-branch-counts")
        assert all(rec[k] == "unknown" for k in self.KEEP_FIELDS)


# ── #2629 S2: the gated-marker grep is a whole-line match (pattern-level negatives) ──
GATED_GREP_RE = re.compile(r'''grep -qxE '([^']+)' "\$_gate_err"''')
GATED_PRIMARY = (
    "select_work_candidates: ALL-CANDIDATES-GATED 3 of 4 in-milestone issues"
    " are held for human authorization"
)


def _gated_pattern() -> str:
    matches = GATED_GREP_RE.findall(HOS_CRON.read_text())
    assert len(matches) == 1, "the gated-marker grep line was not found exactly once"
    return matches[0]


class TestGatedMarkerAnchor:
    @staticmethod
    def _grep_rc(tmp_path: Path, line: str) -> int:
        f = tmp_path / "gate_err"
        f.write_text(line + "\n")
        return subprocess.run(
            ["grep", "-qxE", _gated_pattern(), str(f)],
            env={**os.environ, "LC_ALL": "C"},
        ).returncode

    def test_g2_exact_primary_line_matches(self, tmp_path):
        assert self._grep_rc(tmp_path, GATED_PRIMARY) == 0

    @pytest.mark.parametrize(
        "line",
        [
            "x" + GATED_PRIMARY,
            GATED_PRIMARY + " extra",
            " " + GATED_PRIMARY,
            "select_work_candidates: ALL-CANDIDATES-GATED reasons: no-codeowner-actor=1",
            "select_work_candidates: INFO started-ignored n=1 stale=1 superseded=0 landed=0"
            " branches=ALL-CANDIDATES-GATED",
            "select_work_candidates: INFO started issue=#7"
            " branch=worker-7-ALL-CANDIDATES-GATED-x-261212000000-1 age_days=0",
        ],
    )
    def test_g2_near_misses_do_not_match(self, tmp_path, line):
        assert self._grep_rc(tmp_path, line) == 1


# ───────────────────────────── Thin-env hardening ──────────────────────────
class TestThinEnv:
    def test_claude_resolved_by_absolute_path_from_minimal_path(self, cron):
        # Incoming PATH is just /usr/bin:/bin (no claude). The launcher pins its
        # own PATH and resolves the stub in $HOME/.local/bin by absolute path.
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        argv0 = next(
            (line for line in cron.claude_record().splitlines() if line.startswith("argv0=")),
            "",
        )
        assert (
            argv0 == f"argv0={cron.bindir}/claude"
        ), "claude must be invoked by its absolute pinned-PATH location"

    def test_pinned_path_includes_standard_bins(self, cron):
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        path_line = next(
            (line for line in cron.claude_record().splitlines() if line.startswith("path=")),
            "",
        )
        # The launcher prepends the pinned dirs regardless of the sparse inbound PATH.
        assert f"{cron.bindir}" in path_line
        assert "/usr/bin" in path_line


# ── #957: missing bin/lib/git-credentials.sh must self-heal, not crash-loop ──
# `CronEnv.run()` always executes the *real* `bin/hos-cron` at its real path,
# so `${BASH_SOURCE[0]}` resolves inside this dev checkout's own `bin/`, where
# `lib/git-credentials.sh` genuinely exists — that fixture can never exercise
# the "missing" branch. These tests instead run a standalone copy of the
# script from a throwaway git checkout so the file can be made to actually be
# absent, with a real `origin` remote for the self-heal fetch+ff-merge to act
# on (mirrors a role's checkout having missed an upgrade a sibling role
# already applied, #957's failure mode).
class TestGitCredentialsGuard:
    IDENT = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
    REAL_GIT_CREDS_LIB = HOS_CRON.parent / "lib" / "git-credentials.sh"

    def _write_claude_stub(self, home: Path) -> None:
        _write_exec(
            home / ".local" / "bin" / "claude",
            "#!/usr/bin/env bash\ncat > /dev/null 2>&1 || true\nexit 0\n",
        )

    def _init_repo(self, tmp_path: Path, include_git_creds_lib: bool):
        """Bare `origin` + a local clone containing a copy of the real
        `bin/hos-cron` (and optionally `bin/lib/git-credentials.sh`), committed
        and pushed, so the guard's self-heal runs against real git plumbing."""
        origin = tmp_path / "origin.git"
        repo = tmp_path / "repo"
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        subprocess.run(
            ["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True
        )
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        git = ["git", "-C", str(repo)]
        subprocess.run(git + ["symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        (repo / "bin" / "lib").mkdir(parents=True)
        shutil.copy(HOS_CRON, repo / "bin" / "hos-cron")
        (repo / "bin" / "hos-cron").chmod(0o755)
        # #1944 S2: a copied launcher carries the gate, so it needs the library beside it.
        shutil.copy(HOS_USAGE_PAUSE_LIB, repo / "bin" / "lib" / "usage_pause.py")
        if include_git_creds_lib:
            shutil.copy(self.REAL_GIT_CREDS_LIB, repo / "bin" / "lib" / "git-credentials.sh")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + self.IDENT + ["commit", "-q", "-m", "init"], check=True)
        subprocess.run(git + ["remote", "add", "origin", str(origin)], check=True)
        subprocess.run(git + ["push", "-q", "-u", "origin", "main"], check=True)
        return origin, repo

    def _run(self, repo: Path, tmp_path: Path) -> subprocess.CompletedProcess:
        home = tmp_path / "home"
        self._write_claude_stub(home)
        # #1944 S2: a fresh reading under this test's state dir, so the gate would let it run.
        write_usage_reading_file(home / ".hos")
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "HOS_CRON_JITTER_MAX": "0"}
        return subprocess.run(
            [BASH, str(repo / "bin" / "hos-cron")],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            env=child_env(env),
        )

    def test_present_file_sources_normally(self, tmp_path):
        _, repo = self._init_repo(tmp_path, include_git_creds_lib=True)
        r = self._run(repo, tmp_path)
        combined = r.stdout + r.stderr
        assert "git-credentials.sh missing" not in combined
        assert "hos-cron: --role and --project required" in combined

    def test_missing_file_no_fix_on_origin_is_fatal(self, tmp_path):
        """No sibling checkout has advanced origin — the self-heal fetch has
        nothing to pull, so the guard must degrade to a clear diagnostic and a
        stable exit code, not a bare 'No such file or directory' crash."""
        _, repo = self._init_repo(tmp_path, include_git_creds_lib=False)
        r = self._run(repo, tmp_path)
        assert r.returncode == 78
        assert "still missing after self-update attempt" in r.stderr
        assert "No such file or directory" not in r.stderr

    def test_missing_file_self_heals_via_fetch_ff_merge(self, tmp_path):
        """Origin has already been upgraded (as if a sibling role's checkout
        applied it first) — the guard's fetch+ff-merge should pull the file in
        and sourcing should proceed, reaching normal arg validation."""
        origin, repo = self._init_repo(tmp_path, include_git_creds_lib=False)
        other = tmp_path / "other_clone"
        subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True)
        (other / "bin" / "lib").mkdir(parents=True, exist_ok=True)
        shutil.copy(self.REAL_GIT_CREDS_LIB, other / "bin" / "lib" / "git-credentials.sh")
        gito = ["git", "-C", str(other)]
        subprocess.run(gito + ["add", "-A"], check=True)
        subprocess.run(
            gito + self.IDENT + ["commit", "-q", "-m", "add git-credentials.sh"], check=True
        )
        subprocess.run(gito + ["push", "-q", "origin", "main"], check=True)

        r = self._run(repo, tmp_path)
        combined = r.stdout + r.stderr
        assert "attempting self-update" in r.stderr
        assert "still missing after self-update attempt" not in r.stderr
        assert "hos-cron: --role and --project required" in combined
        assert (
            repo / "bin" / "lib" / "git-credentials.sh"
        ).exists(), "local checkout must actually be fast-forwarded onto origin/main"


# ──────────── last-run written only on exit 0 + wakeup hand-off ─────────────
class TestPostCycleBookkeeping:
    def test_last_run_written_on_success(self, cron):
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.last_run_file.exists(), "successful cycle must stamp last-run"
        assert cron.last_run_file.read_text().strip().isdigit()

    def test_last_run_not_written_when_claude_fails(self, cron):
        r = cron.run(env_overrides={"HOS_TEST_CLAUDE_EXIT": "7"})
        # The launcher itself still exits 0 (it logs the claude failure); the
        # contract is that last-run is NOT stamped, so the next fire retries.
        assert "claude exited 7" in r.stdout
        assert (
            not cron.last_run_file.exists()
        ), "last-run must NOT be written when the claude session fails (#711)"

    def test_wakeup_dropped_to_overseer(self, cron):
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.wakeup_overseer.exists(), "worker must signal the overseer"
        payload = cron.wakeup_overseer.read_text()
        assert "worker-cycle-complete" in payload
        assert '"project":"hos"' in payload


class TestMidCycleTokenRefresh:
    """#2171: installation tokens expire after 1h but cycles run longer, so the
    launcher re-mints before its post-agent steps and never parses a gh error
    body as data."""

    def _setup(self, cron, tmp_path):
        """Counting get_app_token (SECRETTOK<n>), a gh wrapper that 401s the
        first token once claude has run, and an in_progress stub that records
        the token it ran with."""
        counter = tmp_path / "mint_count"
        gh_tokens = tmp_path / "gh_tokens.log"
        inprog = tmp_path / "inprog_token.log"
        _write_exec(
            cron.repo / "bootstrap" / "get_app_token.sh",
            "#!/usr/bin/env bash\n"
            f'echo "$*" >> "{cron.token_log}"\n'
            f'n=$(( $(cat "{counter}" 2>/dev/null || echo 0) + 1 ))\n'
            f'echo "$n" > "{counter}"\n'
            'if (( n >= 2 )) && [[ -n "${HOS_TEST_REFRESH_FAIL:-}" ]]; then exit 1; fi\n'
            'if (( n >= 2 )) && [[ -n "${HOS_TEST_REFRESH_SLEEP:-}" ]]; then sleep "$HOS_TEST_REFRESH_SLEEP"; fi\n'
            'login="${HOS_TEST_BOT_LOGIN-' + EXPECTED_BOT + '}"\n'
            'if (( n >= 2 )) && [[ -n "${HOS_TEST_REFRESH_LOGIN:-}" ]]; then login="$HOS_TEST_REFRESH_LOGIN"; fi\n'
            'expected="' + EXPECTED_BOT + '"\n'
            'if (( n >= 2 )) && [[ -n "${HOS_TEST_REFRESH_LOGIN_CONSISTENT:-}" ]]; then\n'
            '  login="$HOS_TEST_REFRESH_LOGIN_CONSISTENT"; expected="$login"\n'
            "fi\n"
            "echo \"export HOS_BOT_LOGIN='$login'\"\n"
            "echo \"export HOS_EXPECTED_BOT_LOGIN='$expected'\"\n"
            'echo "export GH_TOKEN=SECRETTOK$n"\n',
        )
        orig = cron.bindir / "gh.orig"
        (cron.bindir / "gh").rename(orig)
        _write_exec(
            cron.bindir / "gh",
            "#!/usr/bin/env bash\n"
            f'echo "$GH_TOKEN $*" >> "{gh_tokens}"\n'
            f'if [[ "$GH_TOKEN" == "SECRETTOK1" && -e "{cron.claude_log}" ]]; then\n'
            '  echo \'{ "message": "Bad credentials", "status": "401" }\'\n'
            "  exit 1\n"
            "fi\n"
            'case "$*" in\n'
            '  *"pulls?state=all"*) echo 1; exit 0 ;;\n'
            "esac\n"
            f'exec "{orig}" "$@"\n',
        )
        stub = cron.repo / "scripts" / "automation" / "in_progress.py"
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.write_text(
            "import os\n"
            f'open({str(inprog)!r}, "a").write(os.environ.get("GH_TOKEN", "") + "\\n")\n'
        )
        cron.anchor_repo()
        return counter, gh_tokens, inprog

    def test_expired_token_refreshed_before_post_agent_steps(self, cron, tmp_path):
        counter, gh_tokens, inprog = self._setup(cron, tmp_path)
        r = cron.run(env_overrides={"HOS_TOKEN_REFRESH_AGE_SECS": "0"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "token refreshed" in r.stdout
        assert "arithmetic syntax error" not in r.stdout + r.stderr
        assert "outcome: did-work" in r.stdout
        post = [ln for ln in gh_tokens.read_text().splitlines() if "pulls?state=all" in ln]
        assert post and all(
            ln.startswith("SECRETTOK") and not ln.startswith("SECRETTOK1 ") for ln in post
        )
        # The EXIT-trap clear (last invocation) ran with a refreshed token.
        assert inprog.read_text().splitlines()[-1] != "SECRETTOK1"

    def test_no_refresh_below_age_threshold(self, cron, tmp_path):
        counter, _, _ = self._setup(cron, tmp_path)
        r = cron.run(env_overrides={"HOS_TOKEN_REFRESH_AGE_SECS": "99999"})
        assert "token refreshed" not in r.stdout
        assert counter.read_text().strip() == "1"

    def test_invalid_age_falls_back_to_default(self, cron, tmp_path):
        counter, _, _ = self._setup(cron, tmp_path)
        r = cron.run(env_overrides={"HOS_TOKEN_REFRESH_AGE_SECS": "abc"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert counter.read_text().strip() == "1"

    def test_refresh_mint_failure_keeps_going(self, cron, tmp_path):
        counter, _, inprog = self._setup(cron, tmp_path)
        r = cron.run(
            env_overrides={"HOS_TOKEN_REFRESH_AGE_SECS": "0", "HOS_TEST_REFRESH_FAIL": "1"}
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: token refresh failed" in r.stdout
        assert "token refreshed" not in r.stdout
        assert "arithmetic syntax error" not in r.stdout + r.stderr
        assert "outcome: idle" in r.stdout
        assert cron.last_run_file.exists()
        assert inprog.read_text().splitlines()[-1] == "SECRETTOK1"  # old env kept

    def test_refresh_identity_mismatch_refused(self, cron, tmp_path):
        _, _, inprog = self._setup(cron, tmp_path)
        r = cron.run(
            env_overrides={
                "HOS_TOKEN_REFRESH_AGE_SECS": "0",
                "HOS_TEST_REFRESH_LOGIN": "imposter[bot]",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "token refresh refused (identity mismatch)" in r.stdout
        assert "token refreshed" not in r.stdout
        assert inprog.read_text().splitlines()[-1] == "SECRETTOK1"

    def test_refresh_self_consistent_but_different_identity_refused(self, cron, tmp_path):
        _, _, inprog = self._setup(cron, tmp_path)
        r = cron.run(
            env_overrides={
                "HOS_TOKEN_REFRESH_AGE_SECS": "0",
                "HOS_TEST_REFRESH_LOGIN_CONSISTENT": "other[bot]",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "token refresh refused (identity mismatch)" in r.stdout
        assert "token refreshed" not in r.stdout
        assert inprog.read_text().splitlines()[-1] == "SECRETTOK1"

    def test_refresh_mint_timeout_is_warn_and_cycle_completes(self, cron, tmp_path):
        _, _, inprog = self._setup(cron, tmp_path)
        r = cron.run(
            env_overrides={
                "HOS_TOKEN_REFRESH_AGE_SECS": "0",
                "HOS_TOKEN_REFRESH_TIMEOUT_SECS": "1",
                "HOS_TEST_REFRESH_SLEEP": "5",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: token refresh failed" in r.stdout
        assert "token refreshed" not in r.stdout
        assert cron.last_run_file.exists()
        assert inprog.read_text().splitlines()[-1] == "SECRETTOK1"

    def test_gh_401_on_did_work_query_is_idle_not_arithmetic_error(self, cron, tmp_path):
        self._setup(cron, tmp_path)
        r = cron.run(env_overrides={"HOS_TOKEN_REFRESH_AGE_SECS": "99999"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "arithmetic syntax error" not in r.stdout + r.stderr
        assert "WARN: did-work query failed" in r.stdout
        assert "outcome: idle" in r.stdout

    def test_token_value_never_logged(self, cron, tmp_path):
        self._setup(cron, tmp_path)
        for age in ("0", "99999"):
            r = cron.run(env_overrides={"HOS_TOKEN_REFRESH_AGE_SECS": age})
            assert "SECRETTOK" not in r.stdout + r.stderr


_GH_CMD = re.compile(
    r"(?:^|[;&|\n(]|\b(?:command|exec|env|time|nice|timeout\s+\S+)\s)\s*(?:\w+=\S*\s+)*gh\s"
)


def _scan_substitution(text: str, i: int, opener: str) -> tuple[int, bool]:
    """Walk a substitution body starting at `i`; return (end index, saw a `||`
    outside quotes). Quotes are tracked so a `)` or `||` inside a quoted jq
    string neither ends the substitution nor counts."""
    depth, quote, has_or = 1, "", False
    while i < len(text) and depth:
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif quote == '"':
            quote = "" if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif c == "`" and opener == "`":
            depth = 0
        elif c == "(" and opener == "$(":
            depth += 1
        elif c == ")" and opener == "$(":
            depth -= 1
        elif text.startswith("||", i):
            has_or = True
            i += 1
        i += 1
    return i, has_or


def _unchecked_gh_substitutions(text: str) -> list[int]:
    """Line numbers of command substitutions (`$(...)` and backticks) that run
    `gh` and carry an in-substitution `||`.

    Such a fallback appends to the error body gh writes to stdout on an HTTP
    failure (#2171). Comment lines are ignored; substitutions inside single
    quotes or after a backslash are literal text and are skipped.
    """
    text = "\n".join("" if ln.lstrip().startswith("#") else ln for ln in text.splitlines())
    bad, quote, i = [], "", 0
    while i < len(text):
        c = text[i]
        if c == "\n":
            quote = ""  # resync: heredoc/multi-line prose must not poison later lines
        elif quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif c == "'":
            quote = "'"
        elif c == "`" or text.startswith("$(", i):
            opener = "`" if c == "`" else "$("
            start = i + len(opener)
            end, has_or = _scan_substitution(text, start, opener)
            if has_or and _GH_CMD.search(text[start:end]):
                bad.append(text.count("\n", 0, i) + 1)
        i += 1
    return bad


class TestNoUncheckedGhSubstitution:
    """#2171 AC3: no hos-cron step consumes `gh` output without checking its
    exit status — a `$(gh ...)` must not carry an in-substitution `||` fallback."""

    def test_hos_cron_has_no_unchecked_gh_substitution(self):
        bad = _unchecked_gh_substitutions(HOS_CRON.read_text())
        assert (
            not bad
        ), f"bin/hos-cron: `$(gh ...) || ...` fallback inside substitution at line(s) {bad}"

    def test_checker_flags_inline_fallback(self):
        assert _unchecked_gh_substitutions("x=$(gh api foo || echo 0)\n") == [1]

    def test_checker_flags_continuation_form(self):
        snippet = "echo hi\nx=$(gh api foo \\\n  --jq .a 2>/dev/null \\\n  || echo 0)\n"
        assert _unchecked_gh_substitutions(snippet) == [2]

    @pytest.mark.parametrize(
        "snippet",
        [
            # ")" inside a quoted jq string must not end the substitution early
            "x=$(gh api foo --jq '.[] | select(.a == \"(\")' || echo 0)\n",
            'x=$(gh api foo --jq "length)" || echo 0)\n',
            # backtick substitution
            "x=`gh api foo || echo 0`\n",
            # gh as a later / wrapped command word
            "x=$(timeout 5 gh api foo || echo 0)\n",
            "x=$(command gh api foo || echo 0)\n",
            "x=$(cd /tmp && gh api foo || echo 0)\n",
            # newline right after the opener
            "x=$(\n  gh api foo || echo 0\n)\n",
        ],
    )
    def test_checker_flags_hardened_bad_forms(self, snippet):
        assert _unchecked_gh_substitutions(snippet) == [1]

    @pytest.mark.parametrize(
        "snippet",
        [
            "if x=$(gh api foo); then\n",
            "x=$(gh api foo --jq 'select(.a == \"||\")')\n",
            "x=`git log || echo 0`\n",
            "x=$(gh api foo) && rc=0 || rc=$?\n",
            'gh api -X PATCH foo || echo "WARN"\n',
            "# x=$(gh api foo || echo 0)\n",
            "x=$(git rev-parse HEAD || echo 0)\n",
        ],
    )
    def test_checker_passes_good_snippets(self, snippet):
        assert _unchecked_gh_substitutions(snippet) == []


class TestPRRoutingGhFailure:
    """#2171: a failed per-PR gh call routes `unknown`, never `awaiting-merge`."""

    def _assert_audit(self, cron, pr_nums, failed):
        (rec,) = cron.audit_records("cycle-pr-state-unknown")
        assert rec["role"] == "worker" and rec["project"] and rec["cycle_id"].startswith("worker-")
        assert (str(rec["pr_nums"]), str(rec["failed_pr_nums"])) == (pr_nums, failed)

    def _capture(self, cron):
        cron.install_cycle_log()
        stdin_capture = cron.home / "claude_stdin.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n" f'cat > "{stdin_capture}"\n' "exit 0\n",
        )
        return stdin_capture

    def test_failed_reviews_call_routes_unknown(self, cron):
        stdin_capture = self._capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_PR_REVIEWS_FAIL_PR": "856",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: PR #856 state fetch failed which=changes_requested" in r.stdout
        self._assert_audit(cron, "856", "856")
        assert "awaiting human merge" not in r.stdout
        assert "arithmetic syntax error" not in r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=unknown" in context
        assert "could not be determined" in context
        # The unknown directive must keep the needs-human hold (#1526) and
        # require the worker's own fresh read before acting (#2171).
        assert "WITHOUT `needs-human`" in context
        assert "carrying `needs-human`" in context
        assert "read succeeds now" in context
        assert "cannot read, is left alone" in context
        assert "Step 0 triage still runs" in context
        assert "awaiting-merge" not in context

    def test_definite_needs_fix_on_later_pr_wins_over_failed_pr(self, cron):
        stdin_capture = self._capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856 857",
                "HOS_TEST_PR_CR": "1",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_PR_REVIEWS_FAIL_PR": "856",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: PR #856 state fetch failed which=changes_requested" in r.stdout
        assert "routing=needs-fix" in stdin_capture.read_text()
        assert cron.audit_records("cycle-pr-state-unknown") == []

    def test_failed_approved_count_routes_unknown(self, cron):
        stdin_capture = self._capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_PR_AP_FAIL_PR": "856",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: PR #856 state fetch failed which=approved" in r.stdout
        self._assert_audit(cron, "856", "856")
        assert "awaiting human merge" not in r.stdout
        assert "routing=unknown" in stdin_capture.read_text()

    def test_failed_detail_fetch_routes_unknown(self, cron):
        stdin_capture = self._capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_PR_DETAIL_FAIL_PR": "856",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: PR #856 state fetch failed which=detail" in r.stdout
        self._assert_audit(cron, "856", "856")
        assert "awaiting human merge" not in r.stdout
        assert "routing=unknown" in stdin_capture.read_text()

    def test_overseer_detail_failure_keeps_pr_actionable(self, cron):
        cron.install_cycle_log()
        r = cron.run(
            role="overseer",
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_DETAIL_FAIL_PR": "856",
            },
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert (
            "WARN: PR #856 detail fetch failed which=detail — treating as actionable ms=unknown"
            in r.stdout
        )
        assert "actionable: #856" in r.stdout
        assert cron.claude_ran()
        (rec,) = cron.audit_records("cycle-pr-state-unknown")
        assert rec["role"] == "overseer" and rec["cycle_id"].startswith("overseer-")
        assert (rec["which"], rec["fallback"], str(rec["failed_pr_nums"])) == (
            "detail",
            "actionable",
            "856",
        )

    def test_context_open_prs_fetch_failure_is_not_none(self, cron):
        stdin_capture = self._capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_CTX_PRS_FAIL": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        section = context.split("### Open bot PRs", 1)[1].split("###", 1)[0]
        assert "(fetch failed — the New work directive below is authoritative)" in section
        assert "None." not in section
        assert "Bad credentials" not in context


# ──────────────────────────── _validate_env ─────────────────────────────────
class TestValidateEnv:
    def test_bootstrap_marker_absent_warns(self, cron):
        """Missing bootstrap marker → warning in output."""
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "bootstrap marker missing" in r.stdout

    def test_bootstrap_marker_present_no_warn(self, cron):
        """Bootstrap marker present → no bootstrap warning."""
        marker_dir = cron.home / ".hos" / "setup-validation"
        marker_dir.mkdir(parents=True)
        (marker_dir / "bootstrap").touch()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "bootstrap marker missing" not in r.stdout

    def test_broken_venv_warns(self, cron):
        """ensure_venv.sh exits non-zero → cron logs oversight-venv warning."""
        r = cron.run(env_overrides={"HOS_TEST_ENSURE_VENV_EXIT": "1"})
        assert r.returncode == 0, r.stdout + r.stderr  # fail-open: cron still runs
        assert "oversight-venv broken or missing" in r.stdout

    def test_healthy_venv_no_warn(self, cron):
        """ensure_venv.sh exits 0 → no oversight-venv warning."""
        marker_dir = cron.home / ".hos" / "setup-validation"
        marker_dir.mkdir(parents=True)
        (marker_dir / "bootstrap").touch()
        r = cron.run()  # default HOS_TEST_ENSURE_VENV_EXIT=0
        assert r.returncode == 0, r.stdout + r.stderr
        assert "oversight-venv" not in r.stdout
        assert "✓ environment validated" in r.stdout

    # ── #2220: the refusal reason reaches the cron log and the audit record ──
    _REFUSAL = {
        "HOS_TEST_ENSURE_VENV_EXIT": "1",
        "HOS_TEST_ENSURE_VENV_STDERR": ("VIOLATION: unapproved mcp\\n" + reason_line(REFUSED)),
    }

    def test_refusal_text_reaches_cron_log_and_audit_detail(self, cron):
        cron.install_cycle_log()
        r = cron.run(env_overrides=self._REFUSAL)
        assert r.returncode == 0, r.stdout + r.stderr  # still fail-open
        assert "oversight-venv broken or missing" in r.stdout
        assert "VIOLATION: unapproved mcp" in r.stdout
        (rec,) = cron.audit_records("cycle-env-warn")
        assert rec["reason"] == "oversight_venv_unavailable"
        assert rec["detail"] == REFUSED

    def test_no_reason_line_audits_detail_unknown(self, cron):
        cron.install_cycle_log()
        r = cron.run(env_overrides={"HOS_TEST_ENSURE_VENV_EXIT": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        (rec,) = cron.audit_records("cycle-env-warn")
        assert rec["reason"] == "oversight_venv_unavailable"
        assert rec["detail"] == "unknown"

    def test_bad_reason_chars_audit_detail_unknown(self, cron):
        cron.install_cycle_log()
        env = {
            "HOS_TEST_ENSURE_VENV_EXIT": "1",
            "HOS_TEST_ENSURE_VENV_STDERR": reason_line("Bad;1"),
        }
        cron.run(env_overrides=env)
        (rec,) = cron.audit_records("cycle-env-warn")
        assert rec["detail"] == "unknown"

    def test_cannot_check_reason_propagates(self, cron):
        cron.install_cycle_log()
        env = {
            "HOS_TEST_ENSURE_VENV_EXIT": "1",
            "HOS_TEST_ENSURE_VENV_STDERR": reason_line(CANNOT_CHECK),
        }
        cron.run(env_overrides=env)
        (rec,) = cron.audit_records("cycle-env-warn")
        assert rec["detail"] == CANNOT_CHECK

    def test_last_reason_line_wins(self, cron):
        cron.install_cycle_log()
        env = {
            "HOS_TEST_ENSURE_VENV_EXIT": "1",
            "HOS_TEST_ENSURE_VENV_STDERR": (
                reason_line("first_reason") + "\\n" + reason_line("second_reason")
            ),
        }
        cron.run(env_overrides=env)
        (rec,) = cron.audit_records("cycle-env-warn")
        assert rec["detail"] == "second_reason"

    def test_log_tail_is_limited_to_last_10_lines(self, cron):
        env = {
            "HOS_TEST_ENSURE_VENV_EXIT": "1",
            "HOS_TEST_ENSURE_VENV_STDERR": "\\n".join(f"errline{i:02d}" for i in range(1, 16)),
        }
        r = cron.run(env_overrides=env)
        assert "errline05" not in r.stdout
        for i in range(6, 16):
            assert f"ensure_venv: errline{i:02d}" in r.stdout

    def test_control_chars_are_stripped_from_logged_tail(self, cron):
        env = {
            "HOS_TEST_ENSURE_VENV_EXIT": "1",
            "HOS_TEST_ENSURE_VENV_STDERR": "bad\\033[31mred\\033[0m\\rtail",
        }
        r = cron.run(env_overrides=env)
        assert "ensure_venv: bad[31mred[0mtail" in r.stdout
        assert "\x1b" not in r.stdout
        assert "\r" not in r.stdout

    @pytest.mark.parametrize("exit_code", ["0", "1"])
    def test_no_mktemp_leftovers_after_validate_env(self, cron, tmp_path, exit_code):
        record = tmp_path / "ev_record.txt"
        cron.run(
            env_overrides={
                "HOS_TEST_ENSURE_VENV_EXIT": exit_code,
                "HOS_TEST_ENSURE_VENV_RECORD": str(record),
            }
        )
        paths = [Path(x) for x in record.read_text().split()]
        assert paths
        assert not any(x.exists() for x in paths)


# ─────────────────────── Pre-jitter dependency check ─────────────────────────
class TestPreJitterDepsCheck:
    def test_missing_venv_self_heals_via_ensure_venv(self, cron):
        """Missing oversight venv python → build via ensure_venv.sh, then proceed (#953).

        The preflight must not shadow the auto-repair _validate_env already relies
        on: a missing venv that ensure_venv.sh can build self-heals rather than
        FATAL'ing and looping forever.
        """
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        r = cron.run()  # ensure_venv.sh stub exits 0 by default → build succeeds
        assert r.returncode == 0, r.stdout + r.stderr
        assert "building via ensure_venv.sh" in r.stdout

    def test_missing_venv_build_failure_exits_78(self, cron):
        """Missing venv + ensure_venv.sh build fails → exit 78 (fail-closed) (#953)."""
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        r = cron.run(env_overrides={"HOS_TEST_ENSURE_VENV_EXIT": "1"})
        assert r.returncode == 78, r.stdout + r.stderr
        assert "ensure_venv.sh failed to build" in r.stdout
        assert not cron.claude_ran()

    def test_build_failure_shows_stderr_and_audits_detail(self, cron):
        """#2220: refusal stderr stays visible; audit keeps reason= and adds detail=."""
        cron.install_cycle_log()
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        r = cron.run(env_overrides=TestValidateEnv._REFUSAL)
        assert r.returncode == 78, r.stdout + r.stderr
        assert "VIOLATION: unapproved mcp" in r.stdout + r.stderr
        (rec,) = cron.audit_records("cycle-preflight-fail")
        assert rec["reason"] == "oversight_venv_build_failed"
        assert rec["detail"] == REFUSED

    def test_build_success_reemits_stderr_without_preflight_fail_audit(self, cron):
        cron.install_cycle_log()
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        r = cron.run(env_overrides={"HOS_TEST_ENSURE_VENV_STDERR": "warn-from-ensure-venv"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "warn-from-ensure-venv" in r.stdout + r.stderr
        assert cron.audit_records("cycle-preflight-fail") == []

    @pytest.mark.parametrize("exit_code", ["0", "1"])
    def test_no_mktemp_leftovers_after_preflight(self, cron, tmp_path, exit_code):
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        record = tmp_path / "ev_record.txt"
        cron.run(
            env_overrides={
                "HOS_TEST_ENSURE_VENV_EXIT": exit_code,
                "HOS_TEST_ENSURE_VENV_RECORD": str(record),
            }
        )
        paths = [Path(x) for x in record.read_text().split()]
        assert paths
        assert not any(x.exists() for x in paths)

    def test_build_failure_bad_reason_chars_not_propagated(self, cron):
        cron.install_cycle_log()
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        env = {
            "HOS_TEST_ENSURE_VENV_EXIT": "1",
            "HOS_TEST_ENSURE_VENV_STDERR": reason_line("BAD-1"),
        }
        r = cron.run(env_overrides=env)
        assert r.returncode == 78, r.stdout + r.stderr
        (rec,) = cron.audit_records("cycle-preflight-fail")
        assert rec["reason"] == "oversight_venv_build_failed"
        assert rec["detail"] == "unknown"

    def test_missing_pytest_self_heals_via_ensure_venv(self, cron):
        """pytest missing from venv → build via ensure_venv.sh, then proceed (#953)."""
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "pytest").unlink()
        r = cron.run()  # ensure_venv.sh stub exits 0 by default → build succeeds
        assert r.returncode == 0, r.stdout + r.stderr
        assert "building via ensure_venv.sh" in r.stdout

    def test_successful_check_writes_marker(self, cron):
        """Successful deps check writes a marker file in validation-cache."""
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        cache_dir = cron.state / "validation-cache"
        assert any(cache_dir.glob("deps-*")), "successful check must write deps marker"

    def test_fresh_marker_skips_validation_after_venv_removed(self, cron):
        """Once a fresh marker exists, removing the venv no longer causes exit 78."""
        # First run: succeeds and writes marker
        r1 = cron.run()
        assert r1.returncode == 0, r1.stdout + r1.stderr
        cache_dir = cron.state / "validation-cache"
        assert any(cache_dir.glob("deps-*"))
        # Remove venv python to simulate broken environment
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        if cron.claude_log.exists():
            cron.claude_log.unlink()
        # Second run: marker is fresh → validation skipped → cycle proceeds
        r2 = cron.run()
        assert r2.returncode == 0, r2.stdout + r2.stderr
        assert cron.claude_ran()

    def test_stale_marker_triggers_revalidation_and_fails(self, cron):
        """A marker older than 7 days triggers re-validation; missing venv whose
        build also fails → exit 78 (fail-closed) (#953)."""
        # Run once to get the marker written
        r1 = cron.run()
        assert r1.returncode == 0, r1.stdout + r1.stderr
        cache_dir = cron.state / "validation-cache"
        markers = list(cache_dir.glob("deps-*"))
        assert markers
        # Make the marker appear 8 days old
        old_time = time.time() - (8 * 24 * 3600)
        for m in markers:
            os.utime(str(m), (old_time, old_time))
        # Remove venv so re-validation finds a missing dependency
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "python").unlink()
        if cron.claude_log.exists():
            cron.claude_log.unlink()
        if cron.last_run_file.exists():
            cron.last_run_file.unlink()
        # Re-run: stale marker → revalidation → venv missing → build fails → exit 78
        r2 = cron.run(env_overrides={"HOS_TEST_ENSURE_VENV_EXIT": "1"})
        assert r2.returncode == 78, r2.stdout + r2.stderr
        assert "ensure_venv.sh failed to build" in r2.stdout


# ──────────────────────────── Suspension (#778) ──────────────────────────────
class TestSuspension:
    """Suspension check exits cleanly before lock acquisition."""

    def test_suspended_project_exits_0_without_claude(self, cron):
        """Marker present → exit 0, Claude never invoked."""
        import json

        cron.suspend_file().parent.mkdir(parents=True, exist_ok=True)
        cron.suspend_file().write_text(json.dumps({"suspended_at": "2026-06-23T00:00:00Z"}))
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "[SUSPENDED]" in r.stdout
        assert not cron.claude_ran()

    def test_suspended_project_logs_clear_hint(self, cron):
        """Log message includes the --clear hint so the operator knows how to resume."""
        import json

        cron.suspend_file().parent.mkdir(parents=True, exist_ok=True)
        cron.suspend_file().write_text(json.dumps({"suspended_at": "2026-06-23T00:00:00Z"}))
        r = cron.run()
        assert "--clear" in r.stdout

    def test_suspended_until_future_exits_0(self, cron):
        """Marker with future --until date → still suspended."""
        import json

        cron.suspend_file().parent.mkdir(parents=True, exist_ok=True)
        cron.suspend_file().write_text(
            json.dumps({"suspended_at": "2026-06-23T00:00:00Z", "until": "2099-12-31"})
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "[SUSPENDED]" in r.stdout
        assert not cron.claude_ran()

    def test_suspended_until_past_removes_marker_and_runs(self, cron):
        """Marker with expired --until → marker removed, cycle proceeds normally."""
        import json

        cron.suspend_file().parent.mkdir(parents=True, exist_ok=True)
        cron.suspend_file().write_text(
            json.dumps({"suspended_at": "2026-01-01T00:00:00Z", "until": "2026-01-02"})
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "expired" in r.stdout
        assert not cron.suspend_file().exists()
        assert cron.claude_ran()

    def test_no_marker_runs_normally(self, cron):
        """No suspend marker → normal cycle, Claude invoked."""
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "[SUSPENDED]" not in r.stdout
        assert cron.claude_ran()


# ───────────────────────────── Halt check (#793) ─────────────────────────────
class TestHaltCheck:
    def test_halt_issue_present_skips_claude(self, cron):
        """Open hos-halt issue → cycle exits 0, Claude not launched."""
        r = cron.run(env_overrides={"HOS_TEST_HALT_COUNT": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "HALT" in r.stdout
        assert "hos-halt" in r.stdout
        assert not cron.claude_ran()

    def test_halt_issue_present_logs_audit_event(self, cron):
        """cycle-skip reason=hos-halt is emitted (even if _audit silently fails)."""
        r = cron.run(env_overrides={"HOS_TEST_HALT_COUNT": "2"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.claude_ran()

    def test_no_halt_issue_proceeds(self, cron):
        """No halt issues → cycle runs normally."""
        r = cron.run(env_overrides={"HOS_TEST_HALT_COUNT": "0"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "HALT" not in r.stdout
        assert cron.claude_ran()

    def test_halt_check_empty_slug_fails_closed(self, cron):
        """#912: empty repo slug → halt-state UNKNOWN → skip cycle, Claude not launched."""
        r = cron.run(env_overrides={"HOS_REPO_SLUG": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "HALT CHECK UNAVAILABLE" in r.stdout
        assert not cron.claude_ran()

    def test_halt_check_api_error_fails_closed(self, cron):
        """#912: gh API failure → halt-state UNKNOWN → skip cycle, Claude not launched."""
        r = cron.run(env_overrides={"HOS_TEST_HALT_QUERY_FAIL": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "HALT CHECK UNAVAILABLE" in r.stdout
        assert not cron.claude_ran()


# ─────────────────────── Agent availability check (#794) ─────────────────────
class TestAgentAvailability:
    def test_no_agents_list_proceeds(self, cron):
        """No consumer_agents.txt → check skipped, cycle runs normally."""
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "AGENT AVAILABILITY" not in r.stdout
        assert cron.claude_ran()

    def test_all_agents_present_proceeds(self, cron):
        """All listed agents exist → cycle runs normally."""
        cron.set_consumer_agents("worker", "overseer", "coder")
        cron.add_agent_files("worker", "overseer", "coder")
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "AGENT AVAILABILITY" not in r.stdout
        assert cron.claude_ran()

    def test_missing_agent_exits_one(self, cron):
        """One agent missing → exit 1, Claude not launched."""
        cron.set_consumer_agents("worker", "coder")
        cron.add_agent_files("worker")  # coder missing
        r = cron.run()
        assert r.returncode == 1, r.stdout + r.stderr
        assert "AGENT AVAILABILITY FAIL" in r.stdout
        assert "coder" in r.stdout
        assert not cron.claude_ran()

    def test_missing_agent_files_needs_human_issue_filed(self, cron):
        """Missing agents with no existing blocked issue → issue create called."""
        cron.set_consumer_agents("coder")
        # coder agent file absent; stub reports 0 existing blocked issues
        r = cron.run(env_overrides={"HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"})
        assert r.returncode == 1, r.stdout + r.stderr
        assert not cron.claude_ran()
        assert cron.aa_issue_created(), "expected a [BLOCKED] issue to be filed"

    def test_missing_agent_duplicate_issue_guard(self, cron):
        """Existing blocked issue → no second issue create (duplicate guard)."""
        cron.set_consumer_agents("coder")
        # Stub reports 1 existing blocked issue → should NOT create another
        r = cron.run(env_overrides={"HOS_TEST_NEEDS_HUMAN_BLOCKED": "1"})
        assert r.returncode == 1, r.stdout + r.stderr
        assert not cron.claude_ran()
        assert not cron.aa_issue_created(), "existing issue → must not file a duplicate"

    def test_missing_agent_dedup_query_failure_fails_closed(self, cron):
        """#849: a dedup-query *error* must NOT default the count to 0 and file a
        duplicate [BLOCKED] issue (fail-open). On query failure, skip filing and
        warn (fail-closed)."""
        cron.set_consumer_agents("coder")
        r = cron.run(env_overrides={"HOS_TEST_AA_QUERY_FAIL": "1"})
        assert r.returncode == 1, r.stdout + r.stderr
        assert not cron.claude_ran()
        assert (
            not cron.aa_issue_created()
        ), "dedup query failed → must fail closed and NOT file an issue"
        assert "fail-closed" in r.stdout

    def test_comments_and_blanks_in_agents_list_ignored(self, cron):
        """Comment lines and blank lines in consumer_agents.txt are skipped."""
        f = cron.repo / "scripts" / "framework" / "consumer_agents.txt"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("# a comment\n\nworker\n\n# another comment\n")
        cron.add_agent_files("worker")
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.claude_ran()


# ─────────────────── Cycle-start baseline cowpat (#789) ──────────────────────
class TestCycleStartBaselineCowpat:
    """The worker skips the cycle-start inner-loop baseline when the repo is
    provably unchanged since the last green run (HEAD == cowpat, clean tree),
    runs it otherwise, and on baseline failure files a deduplicated [BLOCKED]
    issue instead of exiting silently.

    Since #1496, an ordinary assertion failure (pytest exit 1) defaults to the
    diagnose-and-fix path: the issue is filed needs-ai,priority:critical (never
    needs-human) and the cycle continues (Claude launches). The legacy
    immediate-halt behavior (needs-human, exit 1, Claude never launches) is now
    only reached via the explicit `<project>_baseline_on_red=halt` opt-out —
    see TestBaselineRepairMode for the escalation-after-N-attempts path.

    The agent-availability block is skipped here (no consumer_agents.txt), so
    the only issue-create/dedup traffic in these tests comes from the #789/
    #1496 broken-state flow.
    """

    def test_clean_repo_skips_baseline(self, cron):
        """HEAD matches cowpat and tree is clean → baseline skipped, Claude runs."""
        head = cron.git_init_repo()
        cron.write_cowpat(head)
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.baseline_ran(), "clean repo must skip the cycle-start baseline"
        assert "skipping cycle-start baseline" in r.stdout
        assert cron.claude_ran()

    def test_head_moved_runs_baseline_and_restamps_cowpat(self, cron):
        """Cowpat SHA differs from HEAD (new commits) → baseline runs, cowpat updated."""
        head = cron.git_init_repo()
        cron.write_cowpat("0" * 40)  # stale SHA from an earlier green run
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.baseline_ran(), "HEAD moved → baseline must run"
        assert cron.cowpat_file.read_text().strip() == head
        assert cron.claude_ran()

    def test_dirty_tree_runs_baseline(self, cron):
        """HEAD matches cowpat but uncommitted files present → baseline runs."""
        head = cron.git_init_repo()
        cron.write_cowpat(head)
        cron.make_dirty()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.baseline_ran(), "dirty tree → baseline must run"
        assert cron.claude_ran()

    def test_no_cowpat_runs_baseline_and_bootstraps_marker(self, cron):
        """First run (no cowpat) → baseline runs and the marker is bootstrapped."""
        head = cron.git_init_repo()
        assert not cron.cowpat_file.exists()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.baseline_ran(), "no cowpat → baseline must run"
        assert cron.cowpat_file.read_text().strip() == head
        assert cron.claude_ran()

    def test_non_git_repo_runs_baseline_without_marker(self, cron):
        """Unresolvable HEAD (non-git REPO_ROOT) → baseline runs, no marker written."""
        # the fixture repo is not a git repo by default
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.baseline_ran(), "unresolvable HEAD → baseline must run"
        assert not cron.cowpat_file.exists(), "no SHA to stamp → must not write a marker"
        assert cron.claude_ran()

    def test_baseline_failure_files_broken_state_issue(self, cron):
        """Explicit legacy halt opt-out (#1496): baseline fails with no existing
        broken-state issue → needs-human issue filed, Claude not launched, exit 1."""
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "BASELINE TESTS FAILED" in r.stdout
        assert cron.aa_issue_created(), "expected a broken-state needs-human issue"
        assert not cron.claude_ran()

    def test_baseline_failure_duplicate_issue_guard(self, cron):
        """Explicit legacy halt opt-out (#1496): baseline fails but a broken-state
        issue is already open → no duplicate."""
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "1",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert not cron.aa_issue_created(), "existing issue → must not file a duplicate"
        assert "already open" in r.stdout
        assert not cron.claude_ran()

    def test_baseline_failure_dedup_query_failure_fails_closed(self, cron):
        """Explicit legacy halt opt-out (#1496): a broken-state dedup-query error
        must NOT default the count to 0 and file a fresh issue every cycle — fail
        closed, skip filing, warn."""
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_AA_QUERY_FAIL": "1",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert (
            not cron.aa_issue_created()
        ), "dedup query failed → must fail closed and NOT file an issue"
        assert "fail-closed" in r.stdout
        assert not cron.claude_ran()

    def test_baseline_green_auto_closes_standing_blocked_issue(self, cron):
        """#959: baseline passes → any standing [BLOCKED] issue is auto-closed,
        even in default "halt" mode (this is the unconditional "at minimum" ask).

        Membership, not exact-list equality: the gh stub can't distinguish
        which real title-prefix a `--jq ... .[].number` query was for, so
        the #1446 usage-limit-breaker auto-close (also unconditional on any
        exit=0 cycle — it has no state file to gate on, unlike the timeout
        breaker below) sees the same fake "321" and issues its own harmless
        `gh issue close 321` too. Same convention already used by the
        timeout breaker's analogous test."""
        cron.git_init_repo()
        r = cron.run(env_overrides={"HOS_TEST_BROKEN_STATE_OPEN_NUMS": "321"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "321" in cron.closed_issue_nums()
        assert cron.claude_ran()

    def test_baseline_green_no_standing_issue_closes_nothing(self, cron):
        """No standing [BLOCKED] issue → auto-close is a no-op."""
        cron.git_init_repo()
        r = cron.run(env_overrides={"HOS_TEST_BROKEN_STATE_OPEN_NUMS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.closed_issue_nums() == []
        assert cron.claude_ran()


# ───────────────── Baseline repair mode, opt-in (#959) ───────────────────────
class TestBaselineRepairMode:
    """<project>_baseline_on_red=repair (opt-in via projects.conf) scopes a red
    baseline cycle to fixing the failing tests instead of halting — but only for
    ordinary assertion failures (pytest exit 1); any other nonzero exit means the
    environment itself is broken and always halts. Bounded by
    HOS_BASELINE_REPAIR_MAX_ATTEMPTS consecutive cycles before escalating."""

    def test_default_mode_now_repairs_on_assertion_failure(self, cron):
        """No <project>_baseline_on_red set → default flipped to repair (#1496):
        the diagnose-and-fix issue is filed needs-ai,priority:critical (never
        needs-human) and the cycle continues."""
        cron.git_init_repo()
        r = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.claude_ran()
        assert cron.aa_issue_created(), "#1496: issue must be filed on first repair attempt"
        assert cron.aa_issue_label() == "needs-ai,priority:critical"
        assert cron.baseline_repair_state_file().read_text().strip() == "1"

    def test_explicit_halt_mode_preserves_legacy_behavior(self, cron):
        """<project>_baseline_on_red=halt (explicit opt-out, #1496) → unchanged
        legacy immediate-halt behavior."""
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert not cron.claude_ran()
        assert not cron.baseline_repair_state_file().exists()

    def test_repair_mode_absorbs_assertion_failure_and_launches_claude(self, cron):
        """repair mode + pytest exit 1 (assertion failures) → no halt, Claude
        launches, attempt counter stamped at 1, and the diagnose-and-fix issue is
        filed immediately as needs-ai,priority:critical (#1496) — never deferred
        to exhaustion, since it must sort first in Step 2 candidate selection
        right away."""
        cron.git_init_repo()
        cron.set_baseline_on_red("repair")
        r = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.aa_issue_created(), "#1496: issue must be filed on first repair attempt"
        assert cron.aa_issue_label() == "needs-ai,priority:critical"
        assert cron.claude_ran(), "repair mode must still launch Claude, scoped to the fix"
        assert "baseline repair mode: attempt 1/3" in r.stdout
        assert cron.baseline_repair_state_file().read_text().strip() == "1"

    def test_repair_mode_still_halts_on_environmental_failure(self, cron):
        """repair mode + pytest exit 2 (collection/session error — environmental,
        not an ordinary assertion failure) → halts exactly like default mode; the
        worker cannot fix broken infrastructure."""
        cron.git_init_repo()
        cron.set_baseline_on_red("repair")
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "2",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert not cron.claude_ran()
        assert cron.aa_issue_created()
        assert not cron.baseline_repair_state_file().exists()

    def test_repair_mode_escalates_after_max_attempts(self, cron):
        """Repair attempts exceeding HOS_BASELINE_REPAIR_MAX_ATTEMPTS escalate to
        the same needs-human halt path instead of repairing forever."""
        cron.git_init_repo()
        cron.set_baseline_on_red("repair")
        cron.baseline_repair_state_file().parent.mkdir(parents=True, exist_ok=True)
        cron.baseline_repair_state_file().write_text("3\n")  # already used all 3 attempts
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_BASELINE_REPAIR_MAX_ATTEMPTS": "3",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "repair exhausted" in r.stdout
        assert cron.aa_issue_created(), "exhausted repair mode must still escalate to a human"
        assert not cron.claude_ran()


# ───────────────── Worktree hygiene, opt-in, cycle-start only (#1415) ────────
class TestWorktreeHygiene:
    """Pre-baseline sweep that quarantines-then-verifies-then-reverts debris left
    by a dead cycle (untracked scratch files, uncommitted tracked-file edits) so
    it doesn't defeat the #1044 return-to-main check / #1393 ff-only guard and
    doesn't block every subsequent cycle's baseline. Opt-in
    (<project>_worktree_hygiene=preserve or HOS_WORKTREE_HYGIENE=preserve;
    default "off", worker-only). See docs/v0.7.0/ADR-1415-worktree-hygiene.md.
    """

    def test_default_off_is_true_noop(self, cron):
        """Hygiene not configured (default off) → untracked debris survives the
        cycle untouched, and the broken-state escalation body is byte-identical
        to pre-#1415 (no "Worktree hygiene" note appended)."""
        cron.git_init_repo()
        cron.make_dirty()
        cron.set_baseline_on_red("halt")
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert (cron.repo / "uncommitted.tmp").exists(), "default off must not touch the worktree"
        assert cron.aa_issue_created()
        assert "Worktree hygiene" not in cron.aa_issue_body()

    def test_enabled_clean_tree_is_noop_sweep(self, cron):
        """Hygiene enabled but the tree is already clean → nothing_to_sweep, the
        common case, and the cycle proceeds normally."""
        cron.set_worktree_hygiene("preserve")
        cron.git_init_repo()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.claude_ran()

    def test_untracked_debris_swept_and_quarantined(self, cron):
        """An untracked scratch file is copied to a timestamped quarantine dir
        (with MANIFEST.txt + RESTORE.md) and removed from the worktree; the
        baseline then runs clean and the cycle completes normally."""
        cron.set_worktree_hygiene("preserve")
        cron.git_init_repo()
        cron.make_dirty()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not (cron.repo / "uncommitted.tmp").exists(), "swept debris must be removed"

        qbase = cron.state / "worktree-quarantine" / "worker-hos"
        qdirs = sorted(qbase.iterdir()) if qbase.exists() else []
        assert len(qdirs) == 1, f"expected exactly one quarantine dir, got {qdirs}"
        qdir = qdirs[0]
        assert (qdir / "MANIFEST.txt").exists()
        assert (qdir / "RESTORE.md").exists()
        swept_copy = qdir / "untracked" / "uncommitted.tmp"
        assert swept_copy.exists(), "quarantine must hold a copy of the swept file's content"
        assert swept_copy.read_text() == "crashed mid-work\n"
        assert cron.claude_ran()

    def test_dirty_tracked_file_reverted_and_patched(self, cron):
        """An uncommitted edit to an already-tracked file is reverted to HEAD and
        its diff preserved as a non-empty tracked.patch in the quarantine dir."""
        cron.git_init_repo()
        target = cron.repo / "bootstrap" / "validate_setup.sh"
        original = target.read_text()
        with target.open("a") as f:
            f.write("# dirty edit from a dead cycle\n")
        assert target.read_text() != original, "test setup must actually dirty the file"
        cron.set_worktree_hygiene("preserve")
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert target.read_text() == original, "tracked file must be reverted to HEAD"

        qbase = cron.state / "worktree-quarantine" / "worker-hos"
        qdirs = sorted(qbase.iterdir()) if qbase.exists() else []
        assert len(qdirs) == 1, f"expected exactly one quarantine dir, got {qdirs}"
        patch = qdirs[0] / "tracked.patch"
        assert patch.exists()
        assert patch.stat().st_size > 0, "tracked.patch must preserve the reverted diff"

    def test_escalation_note_genuine_breakage(self, cron):
        """Hygiene ran and verified the tree clean, but the baseline still
        failed → the escalation note says this is genuine breakage, not debris."""
        cron.set_worktree_hygiene("preserve")
        cron.set_baseline_on_red("halt")
        cron.git_init_repo()
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        body = cron.aa_issue_body()
        assert "Worktree hygiene (#1415):" in body
        assert "genuine breakage, not debris" in body

    def test_escalation_note_hygiene_failed_size_ceiling(self, cron):
        """Hygiene itself refuses (size ceiling exceeded) → it must touch
        nothing, never crash the cycle, and the escalation note must say the red
        baseline may be a consequence of the leftover debris, not the code."""
        cron.set_worktree_hygiene("preserve")
        cron.set_baseline_on_red("halt")
        cron.git_init_repo()
        cron.make_dirty()
        r = cron.run(
            env_overrides={
                "HOS_WORKTREE_HYGIENE_MAX_BYTES": "1",
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert (cron.repo / "uncommitted.tmp").exists(), "a refused sweep must touch nothing"
        body = cron.aa_issue_body()
        assert "Worktree hygiene (#1415): FAILED" in body
        assert "size_ceiling_exceeded" in body

    def test_invalid_config_value_falls_back_to_off(self, cron):
        """An unrecognized worktree_hygiene value warns and falls back to off
        rather than blocking the cycle or crashing the launcher."""
        cron.set_worktree_hygiene("bogus")
        cron.git_init_repo()
        cron.make_dirty()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "worktree_hygiene" in r.stdout
        assert "bogus" in r.stdout
        assert (
            cron.repo / "uncommitted.tmp"
        ).exists(), "invalid config must fall back to off, not sweep"
        assert cron.claude_ran()

    def test_overseer_role_never_triggers_hygiene(self, cron):
        """Hygiene is gated `[[ "$ROLE" == "worker" ]] || return 0` — an
        overseer cycle must never sweep, even with hygiene enabled and debris
        present."""
        cron.set_worktree_hygiene("preserve")
        cron.git_init_repo()
        cron.make_dirty()
        cron.run(role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert (cron.repo / "uncommitted.tmp").exists(), "hygiene must never run for role=overseer"


# ───────────────── Baseline retry backoff, always-on (#1498) ─────────────────
class TestBaselineRetryBackoff:
    """A cycle-start baseline that fails identically on consecutive cycles
    (same HEAD, same `git status --porcelain` fingerprint) skips the redundant
    ~2-3 min suite re-run and reuses the recorded exit code — but any change to
    HEAD or the worktree invalidates the cache, and the fail-closed halt/repair
    classification downstream is completely unaffected by whether the suite
    actually ran or the exit code came from the cache."""

    def test_first_failure_runs_suite_and_records_state(self, cron):
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert cron.baseline_run_count() == 1
        state = cron.baseline_red_state_file()
        assert state.exists()
        content = state.read_text()
        assert "exit=1" in content
        assert "sha=" in content
        assert "fp=" in content

    def test_repeat_state_skips_suite_but_dedups_correctly(self, cron):
        """Second cycle at the identical HEAD+worktree state must not re-run
        the suite, yet must still halt and go through the existing dedup path
        (an issue already open from cycle 1 → no duplicate filed)."""
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r1 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r1.returncode == 1, r1.stdout + r1.stderr
        assert cron.baseline_run_count() == 1
        assert cron.aa_issue_created()

        r2 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "1"}
        )
        assert r2.returncode == 1, r2.stdout + r2.stderr
        assert (
            cron.baseline_run_count() == 1
        ), "identical state must skip the redundant suite re-run"
        assert "skipping redundant re-run" in r2.stdout
        assert "already open" in r2.stdout

    def test_head_moved_runs_suite_fresh(self, cron):
        """A new commit since the recorded failure must never hit the cache."""
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r1 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r1.returncode == 1, r1.stdout + r1.stderr
        assert cron.baseline_run_count() == 1

        (cron.repo / "new.txt").write_text("change\n")
        subprocess.run(["git", "-C", str(cron.repo), "add", "-A"], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(cron.repo),
                "-c",
                "user.email=t@t",
                "-c",
                "user.name=t",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-q",
                "-m",
                "new work",
            ],
            check=True,
        )
        r2 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r2.returncode == 1, r2.stdout + r2.stderr
        assert (
            cron.baseline_run_count() == 2
        ), "HEAD moved → must re-run, not reuse the cached failure"

    def test_dirty_tree_change_runs_suite_fresh(self, cron):
        """Same HEAD but the worktree fingerprint changed (more/different
        debris) must never hit the cache either — SHA alone is not enough."""
        cron.git_init_repo()
        cron.make_dirty()
        cron.set_baseline_on_red("halt")
        r1 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r1.returncode == 1, r1.stdout + r1.stderr
        assert cron.baseline_run_count() == 1

        (cron.repo / "another.tmp").write_text("more debris\n")
        r2 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r2.returncode == 1, r2.stdout + r2.stderr
        assert (
            cron.baseline_run_count() == 2
        ), "worktree fingerprint changed → must re-run, not reuse the cached failure"

    def test_green_baseline_clears_red_state(self, cron):
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r1 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r1.returncode == 1, r1.stdout + r1.stderr
        assert cron.baseline_red_state_file().exists()

        (cron.repo / "fix.txt").write_text("fixed\n")
        subprocess.run(["git", "-C", str(cron.repo), "add", "-A"], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(cron.repo),
                "-c",
                "user.email=t@t",
                "-c",
                "user.name=t",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-q",
                "-m",
                "fix",
            ],
            check=True,
        )
        r2 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "0"})
        assert r2.returncode == 0, r2.stdout + r2.stderr
        assert (
            not cron.baseline_red_state_file().exists()
        ), "green baseline must clear the stale red-state record"

    def test_repair_mode_attempt_counter_advances_even_when_backoff_skips_suite(self, cron):
        """Repair mode's bounded attempt counter and its escalation behavior
        must be completely unaffected by whether the backoff cache was hit —
        four consecutive identical-state cycles here only ever run the suite
        once, yet still advance the counter to exhaustion and escalate."""
        cron.git_init_repo()
        cron.set_baseline_on_red("repair")

        r1 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r1.returncode == 0, r1.stdout + r1.stderr
        assert cron.baseline_run_count() == 1
        assert cron.baseline_repair_state_file().read_text().strip() == "1"

        r2 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r2.returncode == 0, r2.stdout + r2.stderr
        assert cron.baseline_run_count() == 1, "identical state → suite must not re-run"
        assert cron.baseline_repair_state_file().read_text().strip() == "2"
        assert "attempt 2/3" in r2.stdout

        r3 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r3.returncode == 0, r3.stdout + r3.stderr
        assert cron.baseline_run_count() == 1
        assert cron.baseline_repair_state_file().read_text().strip() == "3"

        r4 = cron.run(
            env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1", "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0"}
        )
        assert r4.returncode == 1, r4.stdout + r4.stderr
        assert "repair exhausted" in r4.stdout
        assert cron.aa_issue_created()
        assert cron.baseline_run_count() == 1, "the suite was never re-run across all four cycles"


# ───────────────── Baseline failure log plumbing, opt-in (#1903) ────────────
class TestBaselineFailureLog:
    """`run_tests_inner_loop.sh --failure-log` (always passed by the launcher
    now) prints `INNER_LOOP_LOG=<path>` on stdout on a nonzero exit; the
    launcher greps that marker off a teed scratch copy of the suite's stdout
    (never disturbing what reaches the console) and threads the path through
    the FAILED echo line, the [BLOCKED] issue bodies, and the #1498 red-state
    cache used by the repeat-skip path.

    The marker and the cached _BR_STATE copy are both parsed off untrusted
    surfaces (the suite's own stdout; a file whose prior write came from that
    same parse), so the launcher's `_bs_validate_log` helper re-validates both
    against the exact `/tmp/hos-inner-loop-<ts>-<sha>-<rand>` shape AND
    requires `-f`/`-O` before ever using the value — see
    TestBaselineFailureLogSpoofing for the rejection cases. Positive-path
    tests here use `cron.make_valid_inner_loop_log()`, a real file in the
    real /tmp matching that exact shape (a bare tmp_path fixture file would
    now be correctly rejected).

    `_audit`'s own `cycle-preflight-fail` event is not independently
    observable in this harness (scripts.automation.lib.cycle_log is
    deliberately not copied into the fake repo — see the setup comment above
    — so `_audit` fails closed and is silently swallowed). The FAILED stdout
    line is written from the exact same validated `_bs_log` variable used to
    build the `_audit` call's separate `log=` argument, so it is the
    equivalent observable proxy for what reaches the audit event."""

    def test_log_path_appears_on_failure_line_and_issue_body(self, cron):
        """Default (repair) mode, ordinary assertion failure with a captured
        log path → the path appears on the FAILED stdout line and in the
        filed diagnose-and-fix issue body."""
        fake_log = cron.make_valid_inner_loop_log()
        cron.git_init_repo()
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_INNER_LOOP_LOG": str(fake_log),
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert f"— log: {fake_log}" in r.stdout
        assert cron.aa_issue_created()
        assert f"Full test output: `{fake_log}`" in cron.aa_issue_body()
        assert "not retained long-term" in cron.aa_issue_body()
        assert "swept from /tmp after" not in cron.aa_issue_body()

    def test_log_path_appears_in_legacy_halt_issue_body(self, cron):
        """Explicit halt opt-out (#1496) → the log path also appears in the
        needs-human "worker halted" issue body."""
        fake_log = cron.make_valid_inner_loop_log()
        cron.git_init_repo()
        cron.set_baseline_on_red("halt")
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_INNER_LOOP_LOG": str(fake_log),
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "0",
            }
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert cron.aa_issue_created()
        assert f"Full test output: `{fake_log}`" in cron.aa_issue_body()
        assert "not retained long-term" in cron.aa_issue_body()

    def test_no_log_path_omits_log_field_everywhere(self, cron):
        """The stub emits no INNER_LOOP_LOG marker (HOS_TEST_INNER_LOOP_LOG
        unset) → no "— log:" on the FAILED line and no "Full test output"
        note in the issue body — byte-identical to pre-#1903 behavior."""
        cron.git_init_repo()
        r = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "INNER-LOOP BASELINE TESTS FAILED (exit 1)" in r.stdout
        assert "— log:" not in r.stdout
        assert cron.aa_issue_created()
        assert "Full test output" not in cron.aa_issue_body()

    def test_repeat_skip_reuses_cached_log_when_file_still_exists(self, cron):
        """#1498 repeat-skip path: identical HEAD+worktree state reuses the
        cached exit code without re-running the suite — and, per #1903, also
        reuses the cached log path when that file is still on disk (and
        re-validates against the exact same shape/-f/-O check)."""
        fake_log = cron.make_valid_inner_loop_log()
        cron.git_init_repo()
        r1 = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_INNER_LOOP_LOG": str(fake_log),
            }
        )
        assert r1.returncode == 0, r1.stdout + r1.stderr
        assert cron.baseline_run_count() == 1
        assert "log=" + str(fake_log) in cron.baseline_red_state_file().read_text()

        r2 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r2.returncode == 0, r2.stdout + r2.stderr
        assert (
            cron.baseline_run_count() == 1
        ), "identical state must skip the redundant suite re-run"
        assert "skipping redundant re-run" in r2.stdout
        assert f"— log: {fake_log}" in r2.stdout, "cached log path must survive the repeat-skip"

    def test_repeat_skip_drops_cached_log_when_file_gone(self, cron):
        """Same repeat-skip scenario, but the cached log file has since been
        swept from /tmp — the launcher must not claim a path that no longer
        exists."""
        fake_log = cron.make_valid_inner_loop_log()
        cron.git_init_repo()
        r1 = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_INNER_LOOP_LOG": str(fake_log),
            }
        )
        assert r1.returncode == 0, r1.stdout + r1.stderr
        assert cron.baseline_run_count() == 1

        fake_log.unlink()
        r2 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r2.returncode == 0, r2.stdout + r2.stderr
        assert (
            cron.baseline_run_count() == 1
        ), "identical state must still skip the redundant suite re-run"
        assert "skipping redundant re-run" in r2.stdout
        assert "— log:" not in r2.stdout, "swept log file must not be reused"


# ───────────── Baseline failure log spoofing rejection, security (#1903) ────
class TestBaselineFailureLogSpoofing:
    """The INNER_LOOP_LOG=<path> marker is parsed off the same stdout stream
    that carries untrusted test output, and the cached _BR_STATE copy is just
    as untrusted (written from a prior identical parse) — either could be
    spoofed by test output that happens to contain a line shaped like the
    marker. `_bs_validate_log` must reject anything that doesn't match the
    exact shape AND exist AND be owned by the current user; a rejection must
    degrade to exactly the no-log behavior (no path anywhere in stdout or the
    issue body), never propagate the spoofed value.

    The `-O` (owned-by-current-user) branch of the check is exercised
    directly by a standalone shell check during development (not practical
    to cover here — creating a file owned by a DIFFERENT uid needs root/sudo,
    unavailable in this test environment); the exact-shape and `-f` branches
    below are what's mechanically testable in-process."""

    def _assert_log_rejected_everywhere(self, cron, r, spoofed: str) -> None:
        # The raw `INNER_LOOP_LOG=<spoofed>` line is the (fake) suite's own
        # real stdout, legitimately teed straight through to the console/cron
        # log unaltered — that's expected and matches production (a hostile
        # test's real output does reach the log). What must NEVER happen is
        # the launcher treating it as a validated path: it must not appear on
        # the launcher's own annotated "— log:" line, nor in anything the
        # launcher itself writes (issue body, audit event proxy).
        assert r.returncode == 0, r.stdout + r.stderr
        assert "— log:" not in r.stdout
        assert cron.aa_issue_created()
        assert spoofed not in cron.aa_issue_body()
        assert "Full test output" not in cron.aa_issue_body()

    def test_spoofed_marker_outside_tmp_is_rejected(self, cron):
        """A marker pointing at an arbitrary file (e.g. /etc/passwd) — wrong
        shape entirely — must never surface anywhere."""
        cron.git_init_repo()
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_INNER_LOOP_LOG": "/etc/passwd",
            }
        )
        self._assert_log_rejected_everywhere(cron, r, "/etc/passwd")

    def test_spoofed_marker_with_backtick_is_rejected(self, cron):
        """A marker that looks superficially plausible but carries a
        shell-metacharacter payload must be rejected by the anchored regex,
        not merely have the payload survive inertly."""
        spoofed = "/tmp/hos-inner-loop-20260101T000000Z-abc1234-x`id`"
        cron.git_init_repo()
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_INNER_LOOP_LOG": spoofed,
            }
        )
        self._assert_log_rejected_everywhere(cron, r, spoofed)

    def test_correctly_shaped_but_nonexistent_marker_is_rejected(self, cron):
        """A marker matching the regex exactly but pointing at a file that
        was never actually created (the suite lied, or the file was already
        reaped) must fail the `-f` check."""
        spoofed = "/tmp/hos-inner-loop-20260101T000000Z-abc1234-ZZZZZZ"
        assert not Path(spoofed).exists(), "test precondition: file must not exist"
        cron.git_init_repo()
        r = cron.run(
            env_overrides={
                "HOS_TEST_INNER_LOOP_EXIT": "1",
                "HOS_TEST_INNER_LOOP_LOG": spoofed,
            }
        )
        self._assert_log_rejected_everywhere(cron, r, spoofed)

    def test_spoofed_br_state_log_is_rejected_on_repeat_skip(self, cron):
        """The #1498 repeat-skip cache read must apply the exact same
        validation as the fresh parse — a hand-edited or otherwise corrupted
        _BR_STATE `log=` line must not resurrect a spoofed path just because
        it made it onto disk once."""
        cron.git_init_repo()
        r1 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r1.returncode == 0, r1.stdout + r1.stderr
        assert cron.baseline_run_count() == 1

        state = cron.baseline_red_state_file()
        lines = [ln for ln in state.read_text().splitlines() if not ln.startswith("log=")]
        lines.append("log=/etc/passwd")
        state.write_text("\n".join(lines) + "\n")

        r2 = cron.run(env_overrides={"HOS_TEST_INNER_LOOP_EXIT": "1"})
        assert r2.returncode == 0, r2.stdout + r2.stderr
        assert (
            cron.baseline_run_count() == 1
        ), "identical state must still skip the redundant suite re-run"
        assert "skipping redundant re-run" in r2.stdout
        assert "/etc/passwd" not in r2.stdout
        assert "— log:" not in r2.stdout
        assert "/etc/passwd" not in cron.aa_issue_body()


# ───────────────── Stranded zero-commit branch reap, always-on (#1498) ───────
class TestBranchReap:
    """Every worker cycle, after the #1044 return-to-main check, walks the
    branch-ownership record store and deletes any LOCAL branch that is exactly
    zero commits ahead of main — a dead cycle that crashed before its first
    commit. A branch with commits, the currently checked-out branch, and a
    stale record pointing at an already-deleted branch are each handled
    without ever crashing the cycle."""

    def test_zero_commit_branch_reaped(self, cron):
        cron.git_init_main_repo()
        cron.install_branch_ownership_lib()
        branch = cron.create_owned_branch(1498, "dead-cycle", commits=0)
        assert cron.branch_exists(branch)
        rec = cron.ownership_record_path(branch)
        assert rec.exists()
        # Push the record's mtime past the reap sweep's #1265 grace window
        # (_BO_REAP_GRACE_SECS=300) so it reads as genuinely stranded rather
        # than a branch that might still be mid-first-commit by a concurrent
        # cycle (#1498 Finding 1).
        past = time.time() - 301
        os.utime(rec, (past, past))

        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.branch_exists(branch), "zero-commit branch must be reaped"
        assert not rec.exists(), "its ownership record must be removed with it"
        assert f"reaped stranded zero-commit branch '{branch}'" in r.stdout
        assert cron.claude_ran()

    def test_zero_commit_branch_within_grace_left_alone(self, cron):
        """A zero-commit branch whose ownership record is YOUNGER than
        _BO_REAP_GRACE_SECS must be left alone even though it otherwise
        qualifies for reap (zero commits ahead, not checked out) — it may
        belong to a concurrently-running cycle (#1265) that hasn't made its
        first commit yet. The #1044 return-to-main check earlier in the same
        cycle already parks HEAD back on `main` for any branch lacking an
        upstream, which every brand-new unpushed branch does, so this branch
        is routinely NOT the reaping process's own checked-out branch either
        — the grace window is the only thing standing between it and
        force-deletion (#1498 Finding 1)."""
        cron.git_init_main_repo()
        cron.install_branch_ownership_lib()
        branch = cron.create_owned_branch(1498, "dead-cycle", commits=0)
        assert cron.branch_exists(branch)
        # Overwrite the real record create_branch.sh wrote with one whose
        # mtime is explicitly and deliberately well inside the grace window.
        rec = cron.write_raw_ownership_record(branch, age_seconds=10)

        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.branch_exists(branch), (
            "a zero-commit branch with a record younger than the grace " "window must not be reaped"
        )
        assert rec.exists(), "its ownership record must be left in place too"
        assert f"reaped stranded zero-commit branch '{branch}'" not in r.stdout

    def test_branch_with_commits_left_alone(self, cron):
        cron.git_init_main_repo()
        cron.install_branch_ownership_lib()
        branch = cron.create_owned_branch(1498, "in-progress", commits=1)
        rec = cron.ownership_record_path(branch)
        # Backdate past the grace window so this exercises the "has commits"
        # protection specifically, not the grace window (which would also
        # leave it alone, but for an unrelated reason).
        past = time.time() - 301
        os.utime(rec, (past, past))

        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.branch_exists(branch), "a branch with commits must never be reaped"
        assert rec.exists()

    def test_currently_checked_out_branch_never_deleted(self, cron):
        """Even a zero-commit branch must survive if it is the branch HEAD is
        currently on. A fake upstream is registered so the unrelated #1044
        return-to-main check leaves HEAD parked here (that check fires for ANY
        branch with no upstream at all, not just merged ones) — this test is
        specifically about the reap sweep's own "never delete what's under
        you" guard, not #1044's behavior."""
        cron.git_init_main_repo()
        cron.install_branch_ownership_lib()
        branch = cron.create_owned_branch(1498, "in-progress", commits=0)
        subprocess.run(
            ["git", "-C", str(cron.repo), "remote", "add", "origin", "/nonexistent/fake-origin"],
            check=True,
        )
        tip = subprocess.run(
            ["git", "-C", str(cron.repo), "rev-parse", branch],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        subprocess.run(
            ["git", "-C", str(cron.repo), "update-ref", f"refs/remotes/origin/{branch}", tip],
            check=True,
        )
        subprocess.run(["git", "-C", str(cron.repo), "checkout", "-q", branch], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(cron.repo),
                "branch",
                "--set-upstream-to",
                f"origin/{branch}",
                branch,
            ],
            check=True,
        )

        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.current_branch() == branch
        assert cron.branch_exists(branch), "must never delete the currently checked-out branch"
        assert cron.ownership_record_path(branch).exists()

    def test_stale_record_missing_branch_cleaned_up(self, cron):
        cron.git_init_main_repo()
        cron.install_branch_ownership_lib()
        branch = cron.create_owned_branch(1498, "ghost", commits=0)
        rec = cron.ownership_record_path(branch)
        assert rec.exists()
        subprocess.run(["git", "-C", str(cron.repo), "branch", "-D", branch], check=True)
        assert not cron.branch_exists(branch)
        # Push the record's mtime past the reap sweep's #1265 grace window
        # (_BO_REAP_GRACE_SECS=300) so it reads as genuinely stale rather than
        # a record that might still be mid-write by a concurrent cycle.
        past = time.time() - 301
        os.utime(rec, (past, past))

        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not rec.exists(), "a stale record for an already-deleted branch must be cleaned up"

    def test_missing_ownership_lib_is_silent_noop(self, cron):
        """An older/foreign target project without
        bootstrap/lib/branch_ownership.sh must not crash the cycle — the sweep
        degrades to a silent no-op."""
        cron.git_init_main_repo()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.claude_ran()

    def test_overseer_role_never_reaps(self, cron):
        cron.git_init_main_repo()
        cron.install_branch_ownership_lib()
        branch = cron.create_owned_branch(1498, "dead-cycle", commits=0)
        cron.run(role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert cron.branch_exists(branch), "reap sweep must never run for role=overseer"


# ──────────────── Overseer branch hygiene wiring (#2287, H1-H6) ────────────────
SHA7 = "ab" * 20


class TestOverseerBranchHygiene:
    """The overseer cycle runs `readopt reap-orphans --local-only` once a day (dry-run by
    default, mode set by the operator) and, at cycle end, sweeps stale review worktrees."""

    def _stubs(self, cron, out="", rc=0, landed_out="", landed_rc=0):
        """Stub readopt and review_worktree.sh: each records its argv. readopt prints `out` and
        exits `rc`, except for the `reap-landed` subcommand, which prints `landed_out` and exits
        `landed_rc` (the worker runs both; overseer tests never call `reap-landed`)."""
        cron.readopt_log = cron.repo.parent / "readopt_argv.log"
        cron.cleanup_log = cron.repo.parent / "cleanup_argv.log"
        out_file = cron.repo.parent / "readopt_out.txt"
        out_file.write_text(out)
        landed_file = cron.repo.parent / "readopt_landed_out.txt"
        landed_file.write_text(landed_out)
        stub = cron.repo / "scripts" / "automation" / "readopt.py"
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.write_text(
            "import sys\n"
            f"open({str(cron.readopt_log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1] == 'reap-landed':\n"
            f"    sys.stdout.write(open({str(landed_file)!r}).read())\n"
            f"    sys.exit({landed_rc})\n"
            f"sys.stdout.write(open({str(out_file)!r}).read())\n"
            f"sys.exit({rc})\n"
        )
        _write_exec(
            cron.repo / "bootstrap" / "review_worktree.sh",
            "#!/usr/bin/env bash\n"
            f'echo "$*" >> "{cron.cleanup_log}"\n'
            'echo "REMOVED-WORKTREE pr=7 path=/x/hos-review-pr7.abcdef/wt"\n'
            'echo "KEPT-WORKTREE pr=8 path=/x/hos-review-pr8.abcdef/wt reason=head-moved" >&2\n',
        )
        cron.install_cycle_log()
        cron.git_init_main_repo()

    def _run(self, cron, **env):
        env.setdefault("HOS_TEST_OPEN_PR_NUMS", "123")
        return cron.run(role="overseer", env_overrides=env)

    def _invocations(self, cron):
        log = cron.readopt_log
        lines = log.read_text().splitlines() if log.exists() else []
        # #2288 S4: the read-only branch-counts call is covered by TestBranchCounts; these
        # reap-mode tests pin only the reap invocations.
        return [ln for ln in lines if not ln.startswith("branch-counts")]

    def stamp(self, cron):
        return cron.state / "branch-reap" / "overseer-hos.last"

    def test_h1_default_mode_is_dry_run_local_only_and_stamps(self, cron):
        self._stubs(cron)
        r = self._run(cron)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self._invocations(cron) == [
            "reap-orphans --local-only --max-deletions 100 --dry-run"
        ]
        assert self.stamp(cron).exists()

    @pytest.mark.parametrize(
        "mode,expect",
        [
            ("on", ["reap-orphans --local-only --max-deletions 100"]),
            ("off", []),
            ("bogus", []),
        ],
    )
    def test_h2_modes(self, cron, mode, expect):
        self._stubs(cron)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP=mode)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self._invocations(cron) == expect
        invalid = cron.audit_records("cycle-branch-reap-config-invalid")
        if mode == "bogus":
            assert "unrecognized overseer_branch_reap value 'bogus'" in r.stdout
            assert len(invalid) == 1 and invalid[0]["value"] == "bogus"
            assert invalid[0]["role"] == "overseer"
        else:
            assert not invalid

    def test_h2_projects_conf_value_is_read_and_env_wins(self, cron):
        self._stubs(cron)
        with (cron.home / ".config" / "hos" / "projects.conf").open("a") as f:
            f.write("hos_overseer_branch_reap=on\n")
        self._run(cron)
        assert self._invocations(cron) == ["reap-orphans --local-only --max-deletions 100"]
        self.stamp(cron).unlink()
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="off")
        assert len(self._invocations(cron)) == 1

    def test_h3_stamp_younger_than_24h_skips_and_older_runs(self, cron):
        self._stubs(cron)
        self.stamp(cron).parent.mkdir(parents=True)
        self.stamp(cron).touch()
        self._run(cron)
        assert self._invocations(cron) == []
        old = time.time() - 25 * 3600
        os.utime(self.stamp(cron), (old, old))
        self._run(cron)
        assert len(self._invocations(cron)) == 1

    def test_h3_failing_run_still_stamps(self, cron):
        self._stubs(cron, rc=2)
        r = self._run(cron)
        assert "readopt reap-orphans (overseer) failed (rc=2)" in r.stdout
        assert self.stamp(cron).exists()

    def test_h3_suspended_project_never_reaches_the_reap(self, cron):
        """#2396: a manual `on` run on a suspended project exits at the suspend check."""
        import json

        self._stubs(cron)
        cron.suspend_file().parent.mkdir(parents=True, exist_ok=True)
        cron.suspend_file().write_text(json.dumps({"suspended_at": "2026-06-23T00:00:00Z"}))
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "[SUSPENDED]" in r.stdout
        assert self._invocations(cron) == []
        assert not self.stamp(cron).exists()

    def test_h3_no_open_prs_skips_the_reap_and_does_not_stamp(self, cron):
        """#2396: an overseer cycle with no open PRs exits before the reap."""
        self._stubs(cron)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on", HOS_TEST_OPEN_PR_NUMS="")
        assert "no open PRs" in r.stdout
        assert self._invocations(cron) == []
        assert not self.stamp(cron).exists()

    def test_h3_dry_run_stamp_blocks_a_following_on_run_until_removed(self, cron):
        """#2396: the 24 h stamp is shared by dry-run and on."""
        self._stubs(cron)
        self._run(cron)
        assert self.stamp(cron).exists()
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert self._invocations(cron) == [
            "reap-orphans --local-only --max-deletions 100 --dry-run"
        ]
        self.stamp(cron).unlink()
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert self._invocations(cron)[-1] == "reap-orphans --local-only --max-deletions 100"

    def test_h8_enable_procedure_documents_the_engine_command(self):
        """#2396: the enable procedure is the TD-2287 6.4 engine command, not a manual hos-cron run."""
        text = (HOS_CRON.parent.parent / "docs" / "CRON-SETUP.md").read_text()
        section = text[text.index("### Overseer branch hygiene") :]
        start = section.index("**Enable procedure.**")
        para = section[start:].split("\n\n", 1)[0]
        assert "reap-orphans --local-only --max-deletions 100" in para
        assert "HOS_OVERSEER_BRANCH_REAP=on" not in para
        cadence_start = section.index("The reap runs at most once per 24 h")
        cadence = section[cadence_start:start]
        assert "branch-reap/overseer-<project>.last" in cadence
        assert "does not stamp" in cadence
        assert "Mode `off` never runs it" in cadence

    def test_h4_worker_role_never_runs_the_overseer_block(self, cron):
        self._stubs(cron)
        r = cron.run(role="worker")
        assert r.returncode == 0, r.stdout + r.stderr
        assert not any("--local-only" in ln for ln in self._invocations(cron))
        assert not cron.cleanup_log.exists()
        assert "readopt-overseer" not in r.stdout
        assert not self.stamp(cron).exists()

    @pytest.mark.parametrize("claude_exit", ["0", "1"])
    def test_h5_cycle_end_sweeps_review_worktrees_even_when_claude_fails(self, cron, claude_exit):
        self._stubs(cron)
        r = self._run(cron, HOS_TEST_CLAUDE_EXIT=claude_exit)
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.cleanup_log.read_text().splitlines() == [
            f"--repo {cron.repo} --cleanup-all --older-than-mins 60"
        ]
        assert "review-worktree: REMOVED-WORKTREE pr=7" in r.stdout
        assert "review-worktree: KEPT-WORKTREE pr=8" in r.stdout
        (rec,) = cron.audit_records("cycle-review-worktree-cleanup")
        assert (rec["removed"], rec["kept"]) == (1, 1)
        assert rec["role"] == "overseer"
        assert "WARN: 1 review worktree(s) kept" in r.stdout
        assert "human must inspect (#2287)" in r.stdout

    def test_h2_invalid_config_value_is_sanitised_and_capped(self, cron):
        self._stubs(cron)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="x\x07y" + "z" * 200)
        assert "\x07" not in r.stdout
        (rec,) = cron.audit_records("cycle-branch-reap-config-invalid")
        assert rec["value"].startswith("xyz") and len(rec["value"]) == 64

    def test_h5_sweep_runs_before_the_audit_sync_in_the_launcher(self):
        text = HOS_CRON.read_text()
        sweep = text.index("--cleanup-all --older-than-mins 60")
        assert sweep < text.index('\n_sync_audit_logs "$REPO_ROOT"\n')

    def test_h6_reaped_lines_are_audited_even_when_the_run_times_out(self, cron):
        line = f"REAPED branch=pr-7-review reason=review-pr-done where=local pr=#7 tip={SHA7}"
        self._stubs(cron, out=line + "\nnot a REAPED line\n", rc=124)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert "failed (rc=124 timeout)" in r.stdout
        (rec,) = [
            e for e in cron.audit_records("cycle-branch-reap") if e["event"] == "cycle-branch-reap"
        ]
        assert rec["role"] == "overseer" and rec["branch"] == "pr-7-review"
        assert (rec["reason"], rec["where"], rec["pr"], rec["tip"]) == (
            "review-pr-done",
            "local",
            "#7",
            SHA7,
        )

    def test_h6_reap_failed_line_audits_with_dash_pr(self, cron):
        self._stubs(
            cron, out=f"REAP-FAILED branch=pr-7 reason=delete-failed where=local tip={SHA7}\n"
        )
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        (rec,) = cron.audit_records("cycle-branch-reap-failed")
        assert rec["pr"] == "-" and rec["reason"] == "delete-failed"

    def test_h6_archived_and_archive_failed_lines_are_audited(self, cron):
        ref = f"refs/archive/reap/worker-5-x@{SHA7[:12]}"
        self._stubs(
            cron,
            out=(
                f"ARCHIVED branch=worker-5-x where=local ref={ref} tip={SHA7}\n"
                f"KEEP branch=worker-6-y reason=archive-failed where=local tip={SHA7}\n"
                f"KEEP branch=worker-7-z reason=git-error where=local tip={SHA7}\n"
            ),
        )
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert "could not archive worker-6-y" in r.stdout
        (arch,) = cron.audit_records("cycle-branch-reap-archived")
        assert (arch["branch"], arch["where"], arch["ref"], arch["tip"]) == (
            "worker-5-x",
            "local",
            ref,
            SHA7,
        )
        (fail,) = cron.audit_records("cycle-branch-reap-archive-failed")
        assert (fail["branch"], fail["where"], fail["tip"]) == ("worker-6-y", "local", SHA7)

    def test_h6_percent_encoded_names_are_audited_verbatim(self, cron):
        ref = f"refs/archive/reap/worker-5-a%20b@{SHA7[:12]}"
        self._stubs(
            cron,
            out=(
                f"ARCHIVED branch=worker-5-a%20b where=local ref={ref} tip={SHA7}\n"
                f"KEEP branch=worker-6-c%0Ad reason=archive-failed where=local tip={SHA7}\n"
            ),
        )
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        (arch,) = cron.audit_records("cycle-branch-reap-archived")
        assert (arch["branch"], arch["ref"]) == ("worker-5-a%20b", ref)
        (fail,) = cron.audit_records("cycle-branch-reap-archive-failed")
        assert fail["branch"] == "worker-6-c%0Ad"

    def test_h6_archive_failed_with_pr_remote_and_malformed_archived(self, cron):
        self._stubs(
            cron,
            out=(
                f"KEEP branch=worker-8-r reason=archive-failed where=remote pr=#8 tip={SHA7}\n"
                f"ARCHIVED branch=worker-9-b where=local ref=refs/archive/reap/x@abc tip=short\n"
                f"KEEP branch=worker-9-c reason=archive-failed where=local tip={SHA7}0\n"
            ),
        )
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert "could not archive worker-8-r" in r.stdout
        (fail,) = cron.audit_records("cycle-branch-reap-archive-failed")
        assert (fail["branch"], fail["where"], fail["tip"]) == ("worker-8-r", "remote", SHA7)
        assert cron.audit_records("cycle-branch-reap-archived") == []

    def test_h7_dry_run_writes_one_summary_audit_event(self, cron):
        out = (
            f"WOULD-REAP branch=pr-7-review reason=review-pr-done where=local pr=#7 tip={SHA7}\n"
            f"WOULD-REAP branch=pr-8 reason=landed-ancestor where=local pr=- tip={SHA7}"
            f" archive=refs/archive/reap/pr-8@abcdef123456\n"
            "WOULD-REAP branch=evil reason=x where=local pr=- tip=short\n"
            "SUMMARY reaped_local=2 reaped_remote=0 kept=5 failed=0 deferred=0 api_calls=3"
            " aborted=0 remote_skipped=1 recheck=skipped archived=0\n"
        )
        self._stubs(cron, out=out)
        r = self._run(cron)
        assert r.returncode == 0, r.stdout + r.stderr
        (rec,) = cron.audit_records("cycle-branch-reap-dry-run")
        assert rec["role"] == "overseer"
        assert (rec["would_reap"], rec["would_local"], rec["would_remote"]) == (2, 2, 0)
        assert (rec["kept"], rec["aborted"]) == (5, 0)
        assert rec["items"] == "pr-7-review:review-pr-done,pr-8:landed-ancestor"
        assert not [
            e for e in cron.audit_records("cycle-branch-reap") if e["event"] == "cycle-branch-reap"
        ]

    def test_h7_real_run_writes_no_dry_run_event(self, cron):
        self._stubs(cron, out=f"WOULD-REAP branch=a reason=b where=local pr=- tip={SHA7}\n")
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert not cron.audit_records("cycle-branch-reap-dry-run")

    def test_h8_git_error_warn_is_logged_and_audited(self, cron):
        warn = "WARN: git-error KEEPs=9 exceeds 3 \u2014 first stderr: fatal: Read-only file system"
        self._stubs(cron, out=warn + "\nWARN: git-error KEEPs=x exceeds 3 \u2014 forged\n")
        r = self._run(cron)
        assert "hit 9 git-error KEEPs (threshold 3)" in r.stdout
        (rec,) = cron.audit_records("cycle-branch-reap-git-error")
        assert rec["role"] == "overseer"
        assert (rec["count"], rec["threshold"]) == (9, 3)
        assert rec["cause"] == "fatal: Read-only file system"

    def test_h8_cause_is_stripped_of_control_bytes_and_capped(self, cron):
        cause = "fatal: bad\x01\x1b[31m" + "x" * 300
        self._stubs(cron, out=f"WARN: git-error KEEPs=9 exceeds 3 \u2014 first stderr: {cause}\n")
        self._run(cron)
        (rec,) = cron.audit_records("cycle-branch-reap-git-error")
        assert len(rec["cause"]) == 200
        assert not any(ord(c) < 32 or ord(c) == 127 for c in rec["cause"])
        assert rec["cause"].startswith("fatal: bad[31m")

    def test_h10_kept_worktree_path_with_space_is_audited(self, cron):
        self._stubs(cron)
        _write_exec(
            cron.repo / "bootstrap" / "review_worktree.sh",
            "#!/usr/bin/env bash\n"
            'echo "KEPT-WORKTREE pr=8 path=/x/my dir/wt reason=head-moved" >&2\n',
        )
        self._run(cron)
        (rec,) = cron.audit_records("cycle-review-worktree-kept")
        assert (rec["pr"], rec["path"], rec["reason"]) == (8, "/x/my dir/wt", "head-moved")

    # ---- #2405: on-mode aborts and shallow clones must be visible ----------------------------

    _SUMMARY_ABORT = (
        "SUMMARY reaped_local=0 reaped_remote=0 kept=0 failed=0 deferred=0 api_calls=0"
        " aborted=1 remote_skipped=0 recheck=none archived=0 shallow=1 abort_reason=shallow-clone\n"
    )
    _SUMMARY_OK = (
        "SUMMARY reaped_local=2 reaped_remote=0 kept=4 failed=1 deferred=0 api_calls=3"
        " aborted=0 remote_skipped=1 recheck=done archived=0 shallow=0 abort_reason=none\n"
    )

    def shallow_state(self, cron):
        return cron.state / "branch-reap" / "overseer-hos.shallow-escalated"

    def issues_created(self, cron):
        marker = cron.aa_issue_marker
        return len(marker.read_text().splitlines()) if marker.exists() else 0

    def age_stamp(self, cron):
        old = time.time() - 25 * 3600
        os.utime(self.stamp(cron), (old, old))

    def test_i1_on_mode_abort_audits_summary_and_aborted(self, cron):
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert r.returncode == 0, r.stdout + r.stderr
        (summ,) = cron.audit_records("cycle-branch-reap-summary")
        assert (summ["role"], summ["mode"], summ["aborted"], summ["shallow"], summ["rc"]) == (
            "overseer",
            "on",
            1,
            1,
            2,
        )
        (ab,) = cron.audit_records("cycle-branch-reap-aborted")
        assert (ab["role"], ab["mode"], ab["rc"], ab["reason"]) == (
            "overseer",
            "on",
            2,
            "shallow-clone",
        )
        assert "WARN: overseer branch reap (mode=on) aborted or failed: reason=shallow-clone" in (
            r.stdout
        )

    def test_i2_on_mode_success_audits_summary_only(self, cron):
        self._stubs(cron, out=self._SUMMARY_OK)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        (summ,) = cron.audit_records("cycle-branch-reap-summary")
        assert (summ["reaped_local"], summ["reaped_remote"], summ["kept"], summ["failed"]) == (
            2,
            0,
            4,
            1,
        )
        assert (summ["aborted"], summ["shallow"], summ["rc"]) == (0, 0, 0)
        assert not cron.audit_records("cycle-branch-reap-aborted")

    def test_i3_no_summary_with_timeout_rc_is_aborted_timeout(self, cron):
        self._stubs(cron, out="", rc=124)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        (summ,) = cron.audit_records("cycle-branch-reap-summary")
        assert (summ["reaped_local"], summ["aborted"], summ["shallow"]) == ("-", "-", "-")
        (ab,) = cron.audit_records("cycle-branch-reap-aborted")
        assert (ab["reason"], ab["rc"]) == ("timeout", 124)

    @pytest.mark.parametrize(
        "out,rc,reason",
        [("", 0, "no-summary"), (_SUMMARY_OK, 3, "rc-3")],
    )
    def test_i3_no_summary_rc_zero_and_plain_rc_reasons(self, cron, out, rc, reason):
        self._stubs(cron, out=out, rc=rc)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        (ab,) = cron.audit_records("cycle-branch-reap-aborted")
        assert ab["reason"] == reason

    def test_i4_dry_run_event_carries_shallow_and_warns(self, cron):
        out = (
            "SUMMARY reaped_local=0 reaped_remote=0 kept=5 failed=0 deferred=0 api_calls=3"
            " aborted=0 remote_skipped=1 recheck=skipped archived=0 shallow=1 abort_reason=none\n"
        )
        self._stubs(cron, out=out)
        r = self._run(cron)
        (rec,) = cron.audit_records("cycle-branch-reap-dry-run")
        assert (rec["kept"], rec["shallow"]) == (5, 1)
        assert "dry-run preview is unreliable" in r.stdout
        assert not cron.audit_records("cycle-branch-reap-aborted")

    def test_i4_dry_run_abort_is_audited(self, cron):
        self._stubs(cron, out="", rc=2)
        self._run(cron)
        (ab,) = cron.audit_records("cycle-branch-reap-aborted")
        assert (ab["mode"], ab["reason"]) == ("dry-run", "no-summary")
        assert not cron.audit_records("cycle-branch-reap-summary")

    def test_i5_shallow_escalates_once_then_rearms_after_unshallow(self, cron):
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.issues_created(cron) == 1
        assert cron.aa_issue_label() == "needs-human,priority:high"
        assert "fetch --unshallow" in cron.aa_issue_body()
        assert "#2405" in cron.aa_issue_body()
        assert self.shallow_state(cron).exists()
        (esc,) = cron.audit_records("cycle-branch-reap-shallow-escalated")
        assert (esc["role"], esc["result"]) == ("overseer", "filed")

        self.age_stamp(cron)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert self.issues_created(cron) == 1, "state file present: no second filing"
        assert len(cron.audit_records("cycle-branch-reap-shallow-escalated")) == 1

        self._stubs(cron, out=self._SUMMARY_OK)
        self.age_stamp(cron)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert not self.shallow_state(cron).exists(), "shallow=0 clears the marker"

        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        self.age_stamp(cron)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert self.issues_created(cron) == 2, "a recurrence escalates again"

    def test_i6_shallow_escalation_dedup_query_failure_fails_closed(self, cron):
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on", HOS_TEST_SHALLOW_QUERY_FAIL="1")
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.issues_created(cron) == 0
        assert not self.shallow_state(cron).exists()
        (esc,) = cron.audit_records("cycle-branch-reap-shallow-escalated")
        assert esc["result"] == "query-failed"

    def test_i6_shallow_escalation_dedup_query_timeout_fails_closed(self, cron):
        """gh killed by timeout(1) exits 124: same fail-closed path, no marker, no filing."""
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on", HOS_TEST_SHALLOW_QUERY_FAIL="124")
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.issues_created(cron) == 0
        assert not self.shallow_state(cron).exists()
        (esc,) = cron.audit_records("cycle-branch-reap-shallow-escalated")
        assert esc["result"] == "query-failed"

    def test_i7_existing_open_issue_is_not_duplicated_and_marks_state(self, cron):
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        title = "[BLOCKED] overseer branch reap: shallow clone on hos \u2014 needs manual recovery"
        self._run(
            cron,
            HOS_OVERSEER_BRANCH_REAP="dry-run",
            HOS_TEST_SHALLOW_OPEN_LINES=f"12 unrelated\n77 {title}\n",
        )
        assert self.issues_created(cron) == 0
        assert self.shallow_state(cron).exists()
        (esc,) = cron.audit_records("cycle-branch-reap-shallow-escalated")
        assert esc["result"] == "existing"

    def test_i7_other_project_with_same_prefix_does_not_dedup(self, cron):
        """Project "hos" must not match the open issue of project "hos2" (#2405)."""
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        other = "[BLOCKED] overseer branch reap: shallow clone on hos2 \u2014 needs manual recovery"
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on", HOS_TEST_SHALLOW_OPEN_LINES=f"78 {other}\n")
        assert self.issues_created(cron) == 1
        (esc,) = cron.audit_records("cycle-branch-reap-shallow-escalated")
        assert esc["result"] == "filed"

    def test_i9_file_failed_writes_no_marker_and_retries(self, cron):
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on", HOS_TEST_ISSUE_CREATE_FAIL="1")
        assert r.returncode == 0, r.stdout + r.stderr
        assert not self.shallow_state(cron).exists()
        (esc,) = cron.audit_records("cycle-branch-reap-shallow-escalated")
        assert esc["result"] == "file-failed"
        assert "escalation file-failed (gh: label" in r.stdout
        assert "second line" not in r.stdout
        self.age_stamp(cron)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        results = [e["result"] for e in cron.audit_records("cycle-branch-reap-shallow-escalated")]
        assert sorted(results) == ["file-failed", "filed"]
        assert self.shallow_state(cron).exists()

    def test_i10_unknown_shallow_neither_clears_nor_files(self, cron):
        out = self._SUMMARY_ABORT.replace("shallow=1", "shallow=-")
        self._stubs(cron, out=out, rc=2)
        self.shallow_state(cron).parent.mkdir(parents=True)
        self.shallow_state(cron).touch()
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert self.shallow_state(cron).exists(), "shallow=- must not clear the marker"
        assert self.issues_created(cron) == 0
        self.shallow_state(cron).unlink()
        self.age_stamp(cron)
        self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert self.issues_created(cron) == 0
        assert not self.shallow_state(cron).exists()
        assert not cron.audit_records("cycle-branch-reap-shallow-escalated")

    def test_i11_empty_repo_slug_never_files_and_the_branch_is_audited(self, cron):
        """An empty slug already halts the cycle at the fail-closed halt check (before the
        reap), so the reap block's own no-slug branch is a defensive second guard: pin both."""
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on", HOS_REPO_SLUG="")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "HALT CHECK UNAVAILABLE: empty repo slug" in r.stdout
        assert self.issues_created(cron) == 0
        assert not self.shallow_state(cron).exists()
        text = HOS_CRON.read_text()
        assert '_rb_sh_result="no-slug"' in text

    def test_i12_abort_warn_claims_nothing_deleted_only_for_a_clean_abort(self, cron):
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert "nothing was deleted by this run" in r.stdout
        assert "deletions before the failure may have occurred" not in r.stdout

    @pytest.mark.parametrize("out,rc", [("", 124), ("", 0), ("SUMMARY_OK", 3)])
    def test_i12_crash_or_timeout_warn_admits_partial_deletes(self, cron, out, rc):
        out = self._SUMMARY_OK if out else out
        self._stubs(cron, out=out, rc=rc)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert "deletions before the failure may have occurred" in r.stdout
        assert "cycle-branch-reap audit events" in r.stdout
        assert "nothing was deleted by this run" not in r.stdout

    def test_i13_title_prefix_literal_agrees_with_the_requester_trust_marker(self):
        from scripts.framework.requester_trust import MACHINE_FILING_MARKERS

        (literal,) = re.findall(r'^\s*_rb_sh_prefix="([^"]*)"$', HOS_CRON.read_text(), re.M)
        (marker,) = [
            m for m in MACHINE_FILING_MARKERS if m.marker_id == "hos-cron/overseer-reap-shallow"
        ]
        assert literal == marker.title_prefix
        assert literal.endswith(" on ")

    def test_i14_real_readopt_shallow_summary_feeds_the_launcher_parser(self, cron, tmp_path):
        """Contract: SUMMARY from the REAL readopt on a REAL shallow clone must satisfy the
        launcher's regex, so producer and parser cannot drift apart."""
        src, clone = tmp_path / "ro-src", tmp_path / "ro-clone"
        ident = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(src)], check=True)
        for n in ("a", "b"):
            (src / n).write_text(n)
            subprocess.run(["git", "-C", str(src), "add", n], check=True)
            subprocess.run(["git", "-C", str(src)] + ident + ["commit", "-q", "-m", n], check=True)
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", f"file://{src}", str(clone)], check=True
        )
        root = Path(__file__).parent.parent.parent
        real = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.automation.readopt",
                "--repo",
                str(clone),
                "reap-orphans",
                "--local-only",
                "--max-deletions",
                "100",
            ],
            cwd=root,
            capture_output=True,
            text=True,
        )
        assert real.returncode == 2, real.stdout + real.stderr
        assert " shallow=1 abort_reason=shallow-clone" in real.stdout
        self._stubs(cron, out=real.stdout, rc=real.returncode)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert r.returncode == 0, r.stdout + r.stderr
        (summ,) = cron.audit_records("cycle-branch-reap-summary")
        assert (summ["aborted"], summ["shallow"], summ["rc"]) == (1, 1, 2)
        (ab,) = cron.audit_records("cycle-branch-reap-aborted")
        assert ab["reason"] == "shallow-clone"
        (esc,) = cron.audit_records("cycle-branch-reap-shallow-escalated")
        assert esc["result"] == "filed"

    def test_i8_worker_reap_landed_failure_is_audited(self, cron):
        self._stubs(cron, landed_rc=124, out=self._SUMMARY_OK)
        r = cron.run(role="worker")
        assert r.returncode == 0, r.stdout + r.stderr
        (ab,) = [
            e
            for e in cron.audit_records("cycle-branch-reap-aborted")
            if e.get("cmd") == "reap-landed"
        ]
        assert (ab["role"], ab["mode"], ab["rc"], ab["reason"], ab["cmd"]) == (
            "worker",
            "on",
            124,
            "timeout",
            "reap-landed",
        )

    def test_h9_each_kept_worktree_is_audited_with_pr_path_reason(self, cron):
        self._stubs(cron)
        self._run(cron)
        (rec,) = cron.audit_records("cycle-review-worktree-kept")
        assert rec["role"] == "overseer"
        assert (rec["pr"], rec["reason"]) == (8, "head-moved")
        assert rec["path"] == "/x/hos-review-pr8.abcdef/wt"
        assert len(cron.audit_records("cycle-review-worktree-cleanup")) == 1

    # ---- O1 (TD-2286 §11.6 B3): overseer golden output, full lines + audit key sets ----------
    # Written and green against the pre-refactor launcher BEFORE the block moved into
    # _branch_reap_orphans, so it proves the baseline the shared function must reproduce.

    @staticmethod
    def _log_lines(stdout):
        """Cycle log lines with the `[hos-overseer-cron:hos] <timestamp> ` prefix removed."""
        pre = re.compile(r"^\[hos-overseer-cron:hos\] \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ ")
        return [pre.sub("", ln, count=1) for ln in stdout.splitlines() if pre.match(ln)]

    _AUDIT_BASE = {"event", "role", "timestamp"}

    def _keys(self, cron, event):
        # audit_records globs by prefix, so `cycle-branch-reap` also matches its siblings.
        (rec,) = [e for e in cron.audit_records(event) if e["event"] == event]
        assert rec["role"] == "overseer"
        return set(rec) - self._AUDIT_BASE

    def test_o1_overseer_golden_warn_and_prefix_lines(self, cron):
        self._stubs(cron, out=f"WOULD-REAP branch=a reason=b where=local pr=- tip={SHA7}\n", rc=2)
        r = self._run(cron)
        lines = self._log_lines(r.stdout)
        assert (
            f"readopt-overseer: WOULD-REAP branch=a reason=b where=local pr=- tip={SHA7}" in lines
        )
        assert "WARN: readopt reap-orphans (overseer) failed (rc=2) — continuing (#2287)" in lines
        assert (
            "WARN: overseer branch reap (mode=dry-run) aborted or failed: reason=no-summary rc=2"
            " — a dry run deletes nothing (#2405)"
        ) in lines

    def test_o1_overseer_golden_config_invalid_line(self, cron):
        self._stubs(cron)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="bogus")
        assert (
            "WARN: unrecognized overseer_branch_reap value 'bogus' — treating as off (#2287)"
            in self._log_lines(r.stdout)
        )
        assert self._keys(cron, "cycle-branch-reap-config-invalid") == {"value"}

    def test_o1_overseer_golden_shallow_dry_run_and_abort_lines(self, cron):
        self._stubs(cron, out=self._SUMMARY_ABORT, rc=2)
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        assert (
            "WARN: overseer branch reap (mode=on) aborted or failed: reason=shallow-clone rc=2"
            " — nothing was deleted by this run (#2405)"
        ) in self._log_lines(r.stdout)
        assert self._keys(cron, "cycle-branch-reap-summary") == {
            "mode", "reaped_local", "reaped_remote", "kept", "failed", "aborted", "shallow", "rc",
        }  # fmt: skip
        assert self._keys(cron, "cycle-branch-reap-aborted") == {"mode", "rc", "reason"}
        assert self._keys(cron, "cycle-branch-reap-shallow-escalated") == {"result"}
        assert not [
            e
            for e in cron.audit_records("cycle-branch-reap")
            if e["event"] == "cycle-branch-reap-remote-skipped"
        ]

    def test_o1_overseer_golden_dry_run_shallow_warn_line(self, cron):
        out = (
            "SUMMARY reaped_local=0 reaped_remote=0 kept=5 failed=0 deferred=0 api_calls=3"
            " aborted=0 remote_skipped=1 recheck=skipped archived=0 shallow=1 abort_reason=none\n"
        )
        self._stubs(cron, out=out)
        r = self._run(cron)
        lines = self._log_lines(r.stdout)
        assert (
            "WARN: overseer clone is shallow — the dry-run preview is unreliable and a real run"
            " deletes nothing; do not switch overseer_branch_reap to on on the strength of it"
            " (#2405)"
        ) in lines
        assert self._keys(cron, "cycle-branch-reap-dry-run") == {
            "would_reap", "would_local", "would_remote", "kept", "aborted", "items", "shallow",
        }  # fmt: skip
        # B1 is worker-only: the overseer's remote_skipped=1 SUMMARY must stay silent.
        assert not any("remote phase skipped" in ln for ln in lines)
        assert not [
            e
            for e in cron.audit_records("cycle-branch-reap")
            if e["event"] == "cycle-branch-reap-remote-skipped"
        ]

    def test_o1_overseer_golden_archive_and_git_error_lines_and_event_keys(self, cron):
        ref = f"refs/archive/reap/worker-5-x@{SHA7[:12]}"
        self._stubs(
            cron,
            out=(
                f"REAPED branch=pr-7 reason=review-pr-done where=local pr=#7 tip={SHA7}\n"
                f"REAP-FAILED branch=pr-8 reason=delete-failed where=local tip={SHA7}\n"
                f"ARCHIVED branch=worker-5-x where=local ref={ref} tip={SHA7}\n"
                f"KEEP branch=worker-6-y reason=archive-failed where=local tip={SHA7}\n"
                "WARN: git-error KEEPs=9 exceeds 3 \u2014 first stderr: fatal: Read-only file system\n"
            ),
        )
        r = self._run(cron, HOS_OVERSEER_BRANCH_REAP="on")
        lines = self._log_lines(r.stdout)
        assert (
            "WARN: readopt (overseer) could not archive worker-6-y — branch kept (#2314)" in lines
        )
        assert (
            "WARN: readopt (overseer) hit 9 git-error KEEPs (threshold 3) — is .git read-only?"
            " first stderr: fatal: Read-only file system (#2313)"
        ) in lines
        reap_keys = {"branch", "reason", "where", "pr", "tip"}
        assert self._keys(cron, "cycle-branch-reap") == reap_keys
        assert self._keys(cron, "cycle-branch-reap-failed") == reap_keys
        assert self._keys(cron, "cycle-branch-reap-archived") == {"branch", "where", "ref", "tip"}
        assert self._keys(cron, "cycle-branch-reap-archive-failed") == {"branch", "where", "tip"}
        assert self._keys(cron, "cycle-branch-reap-git-error") == {"count", "threshold", "cause"}
        assert self._keys(cron, "cycle-branch-reap-aborted") == {"mode", "rc", "reason"}


# ──────────────── Worker branch reap wiring (#2286 slice 2, W1-W16) ────────────────
class TestWorkerBranchReap:
    """The worker cycle runs `readopt reap-orphans --max-deletions 25` (local branches AND remote
    worker-* heads) at most once per 6 h, default on, right after `reap-landed`."""

    _stubs = TestOverseerBranchHygiene._stubs
    _invocations = TestOverseerBranchHygiene._invocations
    _log_lines = staticmethod(
        lambda stdout: [
            re.sub(r"^\[hos-worker-cron:hos\] \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ ", "", ln, count=1)
            for ln in stdout.splitlines()
            if ln.startswith("[hos-worker-cron:hos] ")
        ]
    )

    SUMMARY_OK = (
        "SUMMARY reaped_local=1 reaped_remote=1 kept=4 failed=0 deferred=0 api_calls=3"
        " aborted=0 remote_skipped=0 recheck=done archived=0 shallow=0 abort_reason=none\n"
    )
    ORPHANS = "reap-orphans --max-deletions 25"

    def _run(self, cron, **env):
        return cron.run(role="worker", env_overrides=env)

    def stamp(self, cron):
        return cron.state / "branch-reap" / "worker-hos.last"

    def _orphan_calls(self, cron):
        return [ln for ln in self._invocations(cron) if ln.startswith("reap-orphans")]

    def _events(self, cron, event):
        return [e for e in cron.audit_records("cycle-branch-reap") if e["event"] == event]

    def test_w1_default_mode_is_on_after_reap_landed_and_stamps(self, cron):
        self._stubs(cron, out=self.SUMMARY_OK)
        r = self._run(cron)
        assert r.returncode == 0, r.stdout + r.stderr
        # 300 is _BO_REAP_GRACE_SECS in bin/hos-cron (pinned here so a change fails loudly).
        assert re.search(r"^_BO_REAP_GRACE_SECS=300\b", HOS_CRON.read_text(), re.M)
        assert self._invocations(cron) == ["reap-landed --grace-secs 300", self.ORPHANS]
        assert not any(
            "--local-only" in ln or "--remote-only" in ln for ln in self._invocations(cron)
        )
        assert self.stamp(cron).exists()

    @pytest.mark.parametrize("mode", ["dry-run", "off", "bogus"])
    def test_w2_modes(self, cron, mode):
        self._stubs(cron, out=self.SUMMARY_OK)
        r = self._run(cron, HOS_WORKER_BRANCH_REAP=mode)
        assert r.returncode == 0, r.stdout + r.stderr
        invalid = self._events(cron, "cycle-branch-reap-config-invalid")
        if mode == "dry-run":
            assert self._invocations(cron)[1:] == [self.ORPHANS + " --dry-run"]
            assert self.stamp(cron).exists()
        else:
            assert self._invocations(cron) == ["reap-landed --grace-secs 300"]
            assert not self.stamp(cron).exists()
        if mode == "bogus":
            assert "unrecognized worker_branch_reap value 'bogus'" in r.stdout
            assert len(invalid) == 1 and invalid[0]["role"] == "worker"
        else:
            assert not invalid

    def test_w3_projects_conf_value_is_read_and_env_wins(self, cron):
        self._stubs(cron, out=self.SUMMARY_OK)
        with (cron.home / ".config" / "hos" / "projects.conf").open("a") as f:
            f.write("hos_worker_branch_reap=off\n")
        self._run(cron)
        assert self._orphan_calls(cron) == []
        self._run(cron, HOS_WORKER_BRANCH_REAP="on")
        assert self._orphan_calls(cron) == [self.ORPHANS]

    def test_w4_stamp_younger_than_6h_skips_and_older_runs(self, cron):
        self._stubs(cron, out=self.SUMMARY_OK)
        self.stamp(cron).parent.mkdir(parents=True)
        self.stamp(cron).touch()
        old = time.time() - 5 * 3600
        os.utime(self.stamp(cron), (old, old))
        self._run(cron)
        assert self._orphan_calls(cron) == []
        assert self._invocations(cron) == ["reap-landed --grace-secs 300"]
        old = time.time() - 7 * 3600
        os.utime(self.stamp(cron), (old, old))
        self._run(cron)
        assert self._orphan_calls(cron) == [self.ORPHANS]

    def test_w5_failing_run_warns_stamps_and_the_cycle_continues(self, cron):
        self._stubs(cron, rc=2)
        r = self._run(cron)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: readopt reap-orphans (worker) failed (rc=2) — continuing (#2286)" in (
            self._log_lines(r.stdout)
        )
        assert self.stamp(cron).exists()
        assert cron.claude_ran()

    def test_w6_reaped_and_failed_remote_lines_are_audited_with_role_worker(self, cron):
        self._stubs(
            cron,
            out=(
                f"REAPED branch=worker-5-x reason=pr-merged where=remote pr=#5 tip={SHA7}\n"
                f"REAP-FAILED branch=worker-6-y reason=cas-or-push-failed where=remote tip={SHA7}\n"
                + self.SUMMARY_OK
            ),
        )
        r = self._run(cron)
        assert (
            f"readopt-worker: REAPED branch=worker-5-x reason=pr-merged where=remote pr=#5 tip={SHA7}"
            in self._log_lines(r.stdout)
        )
        (rec,) = self._events(cron, "cycle-branch-reap")
        assert rec["role"] == "worker" and rec["branch"] == "worker-5-x"
        assert (rec["reason"], rec["where"], rec["pr"], rec["tip"]) == (
            "pr-merged",
            "remote",
            "#5",
            SHA7,
        )
        (fail,) = self._events(cron, "cycle-branch-reap-failed")
        assert fail["role"] == "worker" and fail["pr"] == "-"
        assert (fail["reason"], fail["where"]) == ("cas-or-push-failed", "remote")
        # The reap-landed and reap-orphans outputs are parsed separately.
        assert all(e.get("reason") != "landed" for e in self._events(cron, "cycle-branch-reap"))

    def test_w7_on_run_writes_one_summary_and_no_abort(self, cron):
        self._stubs(cron, out=self.SUMMARY_OK)
        self._run(cron)
        (summ,) = self._events(cron, "cycle-branch-reap-summary")
        assert (summ["role"], summ["mode"], summ["reaped_local"], summ["reaped_remote"]) == (
            "worker",
            "on",
            1,
            1,
        )
        assert summ["rc"] == 0
        assert not self._events(cron, "cycle-branch-reap-aborted")

    def test_w8_timeout_is_an_abort_without_a_cmd_key_and_stamps(self, cron):
        self._stubs(cron, out="", rc=124)
        r = self._run(cron)
        (ab,) = self._events(cron, "cycle-branch-reap-aborted")
        assert (ab["role"], ab["mode"], ab["rc"], ab["reason"]) == ("worker", "on", 124, "timeout")
        assert "cmd" not in ab
        assert "WARN: worker branch reap (mode=on) aborted or failed: reason=timeout" in r.stdout
        assert "deletions before the failure may have occurred" in r.stdout
        assert self.stamp(cron).exists()

    def test_w9_dry_run_writes_one_dry_run_event_and_no_reap_events(self, cron):
        self._stubs(
            cron,
            out=(
                f"WOULD-REAP branch=worker-5-x reason=pr-merged where=remote pr=#5 tip={SHA7}\n"
                + self.SUMMARY_OK
            ),
        )
        self._run(cron, HOS_WORKER_BRANCH_REAP="dry-run")
        (rec,) = self._events(cron, "cycle-branch-reap-dry-run")
        assert rec["role"] == "worker" and rec["would_remote"] == 1
        assert not self._events(cron, "cycle-branch-reap")

    def test_w10_shallow_clone_aborts_but_never_files_an_issue(self, cron):
        abort = (
            "SUMMARY reaped_local=0 reaped_remote=0 kept=0 failed=0 deferred=0 api_calls=0"
            " aborted=1 remote_skipped=0 recheck=none archived=0 shallow=1"
            " abort_reason=shallow-clone\n"
        )
        self._stubs(cron, out=abort, rc=2)
        r = self._run(cron)
        assert r.returncode == 0, r.stdout + r.stderr
        (ab,) = self._events(cron, "cycle-branch-reap-aborted")
        assert (ab["role"], ab["reason"]) == ("worker", "shallow-clone")
        assert not cron.aa_issue_marker.exists()
        assert not self._events(cron, "cycle-branch-reap-shallow-escalated")
        assert not (cron.state / "branch-reap" / "worker-hos.shallow-escalated").exists()

    def test_w11_reap_landed_failure_is_distinguished_and_does_not_skip_orphans(self, cron):
        self._stubs(cron, landed_rc=124, out=self.SUMMARY_OK)
        self._run(cron)
        (ab,) = self._events(cron, "cycle-branch-reap-aborted")
        assert (ab["cmd"], ab["role"], ab["mode"], ab["rc"], ab["reason"]) == (
            "reap-landed",
            "worker",
            "on",
            124,
            "timeout",
        )
        assert self._orphan_calls(cron) == [self.ORPHANS]

    def test_w12_overseer_never_runs_the_worker_reap(self, cron):
        self._stubs(cron, out=self.SUMMARY_OK)
        r = cron.run(
            role="overseer",
            env_overrides={"HOS_WORKER_BRANCH_REAP": "on", "HOS_TEST_OPEN_PR_NUMS": "123"},
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert not any("--max-deletions 25" in ln for ln in self._invocations(cron))
        assert not self.stamp(cron).exists()
        assert "readopt-worker:" not in r.stdout

    def test_w13_one_shared_function_and_two_call_sites(self):
        text = HOS_CRON.read_text()
        assert text.count("_branch_reap_orphans() {") == 1
        assert len(re.findall(r"^\s*_branch_reap_orphans (overseer|worker) ", text, re.M)) == 2
        assert text.count("_RB_EVENT_RE=") == 1
        assert len(re.findall(r"^\s*_rb_sh_prefix=", text, re.M)) == 1
        (worker_call,) = re.findall(r"^\s*_branch_reap_orphans worker .*$", text, re.M)
        assert "--max-deletions 25" in worker_call and " 360 " in worker_call
        # B2: a `local x="$(...)"` anywhere in the function would mask the exit status.
        body = text[text.index("_branch_reap_orphans() {") :]
        body = body[: body.index("\n}\n")]
        assert not re.search(r"^\s*local\b[^\n]*=\"?\$\(", body, re.M)
        assert re.findall(r"^\s*local\b.*$", body, re.M) == ["  local role mode tag stamp_mins"]

    def test_w14_docs_describe_the_worker_reap(self):
        text = (HOS_CRON.parent.parent / "docs" / "CRON-SETUP.md").read_text()
        section = text[text.index("### Worker branch hygiene") :].split("\n### ", 1)[0]
        for needle in (
            "worker_branch_reap",
            "branch-reap/worker-<project>.last",
            "6 h",
            "--max-deletions 25",
        ):
            assert needle in section, needle

    def test_w15_remote_skipped_is_surfaced_for_the_worker_only(self, cron):
        skipped = self.SUMMARY_OK.replace("remote_skipped=0", "remote_skipped=1")
        self._stubs(cron, out=skipped)
        # The overseer's remote phase is always skipped (--local-only): it must stay silent.
        o = cron.run(role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert o.returncode == 0, o.stdout + o.stderr
        assert "remote phase skipped" not in o.stdout
        assert not self._events(cron, "cycle-branch-reap-remote-skipped")

        r = self._run(cron)
        (rec,) = self._events(cron, "cycle-branch-reap-remote-skipped")
        assert (rec["role"], rec["mode"]) == ("worker", "on")
        warn = (
            "WARN: worker branch reap (mode=on): remote phase skipped — remote worker-* heads"
            " were not reaped; see the readopt WARN above (#2286)"
        )
        assert warn in self._log_lines(r.stdout)

        self._stubs(cron, out=self.SUMMARY_OK)
        self.stamp(cron).unlink()
        r = self._run(cron)
        assert "remote phase skipped" not in r.stdout
        assert len(self._events(cron, "cycle-branch-reap-remote-skipped")) == 1

    @pytest.mark.skipif(shutil.which("timeout") is None, reason="needs timeout(1)")
    def test_w17_orphans_run_is_bounded_at_300s_and_reap_landed_at_120s(self, cron):
        """The bound is only observable through the wrapper's argv: shim `timeout` and log it."""
        self._stubs(cron, out=self.SUMMARY_OK)
        log = cron.repo.parent / "timeout_argv.log"
        real = shutil.which("timeout")
        _write_exec(
            cron.bindir / "timeout",
            f'#!/usr/bin/env bash\necho "$*" >> "{log}"\nexec {real} "$@"\n',
        )
        r = self._run(cron)
        assert r.returncode == 0, r.stdout + r.stderr
        calls = [
            _strip_pymod_prefix(ln)
            for ln in log.read_text().splitlines()
            if "scripts.automation.readopt" in ln
        ]
        assert calls == [
            "--kill-after=10 120 scripts.automation.readopt reap-landed --grace-secs 300",
            "--kill-after=10 300 scripts.automation.readopt reap-orphans --max-deletions 25",
            # #2288 S4: the read-only count is bounded at 90s.
            "--kill-after=10 90 scripts.automation.readopt branch-counts --role worker --threshold 40",
        ]

    def test_w18_remote_skipped_field_must_be_exactly_1(self, cron):
        """`remote_skipped=10` is not `=1`: the trailing-field boundary in the regex is anchored."""
        self._stubs(cron, out=self.SUMMARY_OK.replace("remote_skipped=0", "remote_skipped=10"))
        r = self._run(cron)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "remote phase skipped" not in r.stdout
        assert not self._events(cron, "cycle-branch-reap-remote-skipped")
        assert len(self._events(cron, "cycle-branch-reap-summary")) == 1

    def test_w19_log_forging_line_is_not_audited(self, cron):
        """A line that merely contains an event, or has trailing text, is never audited (CWE-117)."""
        self._stubs(
            cron,
            out=(
                f"noise REAPED branch=worker-5-x reason=pr-merged where=remote pr=#5 tip={SHA7}\n"
                f"REAPED branch=worker-6-x reason=pr-merged where=remote pr=#6 tip={SHA7} extra\n"
                + self.SUMMARY_OK
                + "noise "
                + self.SUMMARY_OK.replace("reaped_local=1", "reaped_local=9")
            ),
        )
        self._run(cron)
        assert not self._events(cron, "cycle-branch-reap")
        (summ,) = self._events(cron, "cycle-branch-reap-summary")
        assert summ["reaped_local"] == 1

    def test_w20_call_without_the_sentinel_warns_and_runs_nothing(self, tmp_path):
        """`_branch_reap_orphans <role> <mode> <tag> <mins> <args>` without `--` is refused: the
        function is extracted from bin/hos-cron and driven alone with a recording `_audit`."""
        text = HOS_CRON.read_text()
        start = text.index("_branch_reap_orphans() {")
        func = text[start : text.index("\n}\n", start) + 3]
        repo = tmp_path / "repo"
        (repo / "scripts" / "automation").mkdir(parents=True)
        ran = tmp_path / "ran.log"
        (repo / "scripts" / "automation" / "readopt.py").write_text(
            f"open({str(ran)!r}, 'a').write('ran')\n"
        )
        (repo / "scripts" / "__init__.py").write_text("")
        (repo / "scripts" / "automation" / "__init__.py").write_text("")
        state = tmp_path / "state"
        audit = tmp_path / "audit.log"
        script = (
            "set -uo pipefail\n"
            f"LOG_PREFIX=PFX REPO_ROOT={repo} _HOS_DIR={state} PROJECT=p\n"
            f'_audit() {{ echo "$*" >> {audit}; }}\n'
            f"{func}\n"
            "_branch_reap_orphans worker on '#2286' 360 reap-orphans --max-deletions 25\n"
            "echo rc=$?\n"
        )
        r = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            timeout=30,
            env={"PATH": "/usr/bin:/bin"},
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "PFX WARN: _branch_reap_orphans called without -- (#2286)" in r.stdout
        assert "rc=0" in r.stdout
        assert not ran.exists() and not audit.exists() and not state.exists()

    def test_w16_scripts_automation_is_not_in_the_consumer_ship_set(self):
        """TD-2286 S2-2 re-decision tripwire: the worker `on` default is only safe because
        scripts/automation/ is never installed into a consumer project."""
        root = HOS_CRON.parent.parent
        ship = (root / "scripts" / "framework" / "framework_consumer_files.txt").read_text()
        stripped = [ln.strip() for ln in ship.splitlines()]
        entries = [ln for ln in stripped if ln and not ln.startswith("#")]
        msg = (
            "scripts/automation/ is now shipped to consumers: TD-2286 S2-2 requires re-deciding"
            " the worker_branch_reap default (on -> dry-run) in the same change"
        )
        assert not [e for e in entries if e.startswith("scripts/automation")], msg
        assert "scripts/automation" not in (root / "bootstrap" / "hos_install.sh").read_text(), msg


# ──────────────────────── Timeout breaker, exit=124 (#1435) ──────────────────
class TestTimeoutBreaker:
    """A claude session killed at the wall-clock cap (exit=124) becomes a
    token-burning loop if the next fire just retries forever — each fire spends
    a full session, is killed at the ceiling, discards its work, and starts
    over. After HOS_TIMEOUT_BREAKER_MAX_ATTEMPTS consecutive timeouts AT AN
    UNCHANGED CAP the project is suspended via the real bin/hos-suspend (never
    stubbed — this is an integration point, not a unit boundary) and a
    needs-human issue is filed so the suspension is visible in the queue. A
    cap change resets the counter instead of tripping (human ruling 2: a
    changed cap is a legitimate operator response, not a blind retry). A
    normally-completing cycle clears the counter and auto-closes any standing
    breaker issue.
    """

    def test_first_timeout_no_trip(self, cron):
        """One exit=124 at the default (0s/disabled) cap → counter stamped at
        1, no suspend, no issue filed."""
        r = cron.run(env_overrides={"HOS_TEST_CLAUDE_EXIT": "124"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "claude TIMED OUT" in r.stdout
        assert "timeout breaker: attempt 1/2" in r.stdout
        assert cron.timeout_breaker_state_file().read_text().splitlines() == ["1", "0"]
        assert not cron.suspend_file().exists()
        assert not cron.aa_issue_created()

    def test_second_timeout_same_cap_trips_breaker(self, cron):
        """A second consecutive exit=124 at the SAME cap reaches the default
        threshold (2) → suspends via the real hos-suspend and files a
        needs-human issue."""
        sf = cron.timeout_breaker_state_file()
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text("1\n0\n")
        r = cron.run(env_overrides={"HOS_TEST_CLAUDE_EXIT": "124"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "TIMEOUT BREAKER TRIPPED" in r.stdout
        assert cron.suspend_file().exists(), "expected hos-suspend to write a suspension marker"
        marker = cron.suspend_file().read_text()
        assert "timed out 2 consecutive cycles at 0s" in marker
        assert '"until"' not in marker, "the breaker must never set --until (silent auto-resume)"
        assert cron.aa_issue_created()
        assert cron.timeout_breaker_state_file().read_text().splitlines() == ["2", "0"]

    def test_second_timeout_changed_cap_resets_not_trips(self, cron):
        """A second exit=124 under a DIFFERENT cap than the recorded one is not
        a repetition under unchanged conditions (ruling 2) — reset to 1, no
        trip, no suspend."""
        sf = cron.timeout_breaker_state_file()
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text("1\n0\n")
        r = cron.run(env_overrides={"HOS_TEST_CLAUDE_EXIT": "124", "HOS_CRON_MAX_SECONDS": "60"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "TIMEOUT BREAKER TRIPPED" not in r.stdout
        assert "timeout breaker: attempt 1/2" in r.stdout
        assert not cron.suspend_file().exists()
        assert not cron.aa_issue_created()
        assert cron.timeout_breaker_state_file().read_text().splitlines() == ["1", "60"]

    def test_trip_dedup_query_failure_still_suspends(self, cron):
        """The needs-human dedup query failing must not block the suspend
        itself (#1435 acceptance: dedup failure skips filing, still
        suspends) — fail-closed only withholds the duplicate-issue filing."""
        sf = cron.timeout_breaker_state_file()
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text("1\n0\n")
        r = cron.run(env_overrides={"HOS_TEST_CLAUDE_EXIT": "124", "HOS_TEST_AA_QUERY_FAIL": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "TIMEOUT BREAKER TRIPPED" in r.stdout
        assert cron.suspend_file().exists(), "dedup query failure must not block the suspend"
        assert not cron.aa_issue_created(), "dedup query failed → must fail closed, no issue"
        assert "fail-closed" in r.stdout

    def test_normal_completion_clears_breaker_and_closes_issue(self, cron):
        """A cycle that completes normally (exit 0) clears the standing
        counter and auto-closes any open breaker issue — the steady state
        must not stay 'permanently suspended + stale human issue'."""
        sf = cron.timeout_breaker_state_file()
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text("2\n0\n")
        r = cron.run(env_overrides={"HOS_TEST_BROKEN_STATE_OPEN_NUMS": "555"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.timeout_breaker_state_file().exists()
        assert "555" in cron.closed_issue_nums()
        assert cron.claude_ran()

    def test_normal_completion_no_standing_state_is_a_noop(self, cron):
        """No prior timeout-breaker state → normal completion touches nothing
        breaker-related."""
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.timeout_breaker_state_file().exists()
        assert cron.claude_ran()


# ──────────────────────────── Usage-limit breaker (#1446) ────────────────────
@pytest.mark.skip(
    reason="#1446 usage-limit breaker is commented out in bin/hos-cron "
    "(operator request 2026-09-01) — false-positive trips on any session "
    "whose transcript merely contains the phrase. Un-skip when the block "
    "is re-enabled with a narrower match."
)
class TestUsageLimitBreaker:
    """A genuine Claude usage-limit refusal detected in the session's own
    captured stdout (a hard signal from Anthropic's side) trips the project
    into suspension via the real bin/hos-suspend on the FIRST detection — no
    consecutive-attempt counter, unlike the timeout breaker above — and files
    a needs-human issue so the pause is visible in the queue. v1 is
    reactive-only: no sanctioned credential can read `/usage` percentages
    headlessly (see #1446), so this only watches for the CLI's own refusal
    text via a broad, case-insensitive match against multiple known
    phrasings. Detection runs independent of $_claude_exit's value.
    """

    @pytest.mark.parametrize(
        "phrase",
        [
            "Claude usage limit reached. Your limit will reset at 3pm (UTC).",
            "You've hit your session limit · resets 3pm",
            "You've hit your weekly limit · resets Friday",
            "You've hit your Opus limit · resets Friday",
            # Case-insensitivity
            "CLAUDE USAGE LIMIT REACHED.",
        ],
    )
    def test_known_phrasing_trips_breaker(self, cron, phrase):
        r = cron.run(env_overrides={"HOS_TEST_CLAUDE_STDOUT": phrase})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "USAGE LIMIT BREAKER TRIPPED" in r.stdout
        assert cron.suspend_file().exists(), "expected hos-suspend to write a suspension marker"
        marker = cron.suspend_file().read_text()
        assert '"until"' not in marker, "the breaker must never set --until (silent auto-resume)"
        assert cron.aa_issue_created()
        assert phrase in cron.claude_output_capture_file().read_text()

    def test_normal_output_does_not_trip_breaker(self, cron):
        """Ordinary session output with no usage-limit phrase → no trip."""
        r = cron.run(
            env_overrides={"HOS_TEST_CLAUDE_STDOUT": "Opened PR #123. Done for this cycle."}
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "USAGE LIMIT BREAKER TRIPPED" not in r.stdout
        assert not cron.suspend_file().exists()
        assert not cron.aa_issue_created()

    def test_no_captured_output_does_not_trip_breaker(self, cron):
        """No HOS_TEST_CLAUDE_STDOUT at all (the ordinary happy path) → the
        capture file still exists (claude always writes something to stdout
        in real use) but contains no usage-limit phrasing, so no trip."""
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "USAGE LIMIT BREAKER TRIPPED" not in r.stdout
        assert not cron.suspend_file().exists()
        assert not cron.aa_issue_created()

    def test_dedup_skips_duplicate_issue(self, cron):
        """A second cycle's dedup query reporting an existing open breaker
        issue does not file a duplicate — the suspend still fires (it's the
        very next cycle that's blocked by it, not this check)."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_CLAUDE_STDOUT": "Claude usage limit reached. Your limit will reset at 3pm (UTC).",
                "HOS_TEST_NEEDS_HUMAN_BLOCKED": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "USAGE LIMIT BREAKER TRIPPED" in r.stdout
        assert cron.suspend_file().exists()
        assert "already open — not filing a duplicate" in r.stdout
        assert not cron.aa_issue_created()

    def test_trip_dedup_query_failure_still_suspends(self, cron):
        """The needs-human dedup query failing must not block the suspend
        itself — mirrors the timeout breaker's identical acceptance
        criterion; fail-closed only withholds the duplicate-issue filing."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_CLAUDE_STDOUT": "Claude usage limit reached. Your limit will reset at 3pm (UTC).",
                "HOS_TEST_AA_QUERY_FAIL": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "USAGE LIMIT BREAKER TRIPPED" in r.stdout
        assert cron.suspend_file().exists(), "dedup query failure must not block the suspend"
        assert not cron.aa_issue_created(), "dedup query failed → must fail closed, no issue"
        assert "fail-closed" in r.stdout

    def test_trips_regardless_of_claude_exit_code(self, cron):
        """A nonzero exit alongside a usage-limit refusal still trips the
        breaker — detection is independent of $_claude_exit's value."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_CLAUDE_STDOUT": "You've hit your session limit · resets 3pm",
                "HOS_TEST_CLAUDE_EXIT": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "USAGE LIMIT BREAKER TRIPPED" in r.stdout
        assert cron.suspend_file().exists()

    def test_normal_completion_auto_closes_standing_issue(self, cron):
        """A cycle that completes normally (exit 0, no usage-limit phrase)
        auto-closes any standing usage-limit-breaker issue — symmetry with
        the timeout breaker's auto-close, defense-in-depth for a suspend
        marker cleared without also closing the issue."""
        r = cron.run(env_overrides={"HOS_TEST_BROKEN_STATE_OPEN_NUMS": "777"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "777" in cron.closed_issue_nums()
        assert cron.claude_ran()


# ──────────────────────────── PR routing skip (#791) ─────────────────────────
class TestPRRoutingSkip:
    def test_no_open_prs_launches_claude(self, cron):
        """No open bot PRs → no routing skip, Claude launched."""
        r = cron.run(env_overrides={"HOS_TEST_OPEN_PR_NUMS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "awaiting" not in r.stdout
        assert cron.claude_ran()

    def test_awaiting_merge_still_launches_claude_for_triage(self, cron):
        """One open PR with APPROVED and no CHANGES_REQUESTED → new work blocked,
        but Claude still launches so Step 0 triage can run (#1198 Stage 0 item 3)."""
        stdin_capture = cron.home / "claude_stdin.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n" f'cat > "{stdin_capture}"\n' "exit 0\n",
        )
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "awaiting human merge" in r.stdout
        assert stdin_capture.exists(), "claude must still launch for Step 0 triage"
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context

    def test_awaiting_merge_drops_overseer_wakeup(self, cron):
        """Blocked cycle still signals overseer so it can act on the ready PR.

        The `awaiting-merge` branch writes an explicit "worker-cycle-skip"
        wakeup as its own side effect (#1198 Stage 0 item 3 keeps this write).
        Since Claude now runs to completion instead of exiting early, the
        unconditional end-of-cycle "signal the other agent" block (unrelated
        to #1198) overwrites it with "worker-cycle-complete" before the script
        exits — a superset outcome (the overseer still gets pinged, now with
        confirmation the full cycle, including Step 0 triage, ran)."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.wakeup_overseer.exists(), "overseer wakeup must be dropped"
        payload = cron.wakeup_overseer.read_text()
        assert "worker-cycle-complete" in payload

    def test_awaiting_merge_stamps_last_run(self, cron):
        """Skipped cycle still stamps last-run for diagnostic visibility."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.last_run_file.exists(), "last-run must be stamped on skip"

    def test_changes_requested_launches_claude(self, cron):
        """PR with CHANGES_REQUESTED → worker must fix, Claude is launched."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "1",
                "HOS_TEST_PR_AP": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "awaiting" not in r.stdout
        assert cron.claude_ran()

    def test_unapproved_pr_launches_claude(self, cron):
        """PR with no approvals yet → not 'awaiting merge', Claude launched."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",  # not yet approved
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "awaiting" not in r.stdout
        assert cron.claude_ran()

    def test_overseer_role_not_subject_to_pr_routing(self, cron):
        """PR routing skip applies only to worker — overseer always launches."""
        r = cron.run(
            role="overseer",
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
            },
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "awaiting" not in r.stdout
        assert cron.claude_ran()

    def test_overseer_role_gets_no_new_work_directive(self, cron):
        """The "New work directive" section is worker-only (#1198) — the overseer
        must never see a NEW WORK: line in its prompt context."""
        stdin_capture = cron.home / "claude_stdin.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n" f'cat > "{stdin_capture}"\n' "exit 0\n",
        )
        r = cron.run(
            role="overseer",
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
            },
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK:" not in context


# ───────────────────────── Actionable-work gate (#1395) ───────────────────────
class TestActionableWorkGate:
    """The worker's actionable-work gate runs before git sync and the baseline
    test suite, skipping the cycle early when there is genuinely nothing to do.

    A single query failure must never be misread as "empty" (mirrors #915) —
    the gate only skips when every signal query succeeds AND every signal is
    empty. The `cron` fixture's default env already sets
    HOS_TEST_MILESTONELESS_ISSUES=9001, so tests here override it (and any
    other signal under test) explicitly.
    """

    @pytest.fixture(autouse=True)
    def _anchored(self, cron):
        """#2429 S3: the real selector runs through the isolated runner, which imports only files
        tracked at origin/main."""
        cron.anchor_repo()

    def test_no_signals_skips_before_sync_and_baseline(self, cron):
        """No milestone-less issue, release request, open PR, or next-work
        candidate → cycle exits 0 before git sync/baseline, Claude never runs,
        but last-run is still stamped."""
        r = cron.run(env_overrides={"HOS_TEST_MILESTONELESS_ISSUES": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" in r.stdout
        assert not cron.claude_ran()
        assert not cron.baseline_ran()
        assert cron.last_run_file.exists()

    def test_milestoneless_issue_alone_proceeds(self, cron):
        """A milestone-less issue alone is sufficient to make the cycle proceed."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "42",
                "HOS_TEST_OPEN_PR_NUMS": "",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert cron.claude_ran()

    def test_open_pr_alone_proceeds(self, cron):
        """An open PR alone is sufficient to make the cycle proceed."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert cron.claude_ran()

    def test_release_request_alone_proceeds(self, cron):
        """An open release-request issue alone is sufficient to make the cycle
        proceed."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_RELEASE_REQUESTS": "#1300 Ship v0.6.1 [release-request] assignees=0",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert cron.claude_ran()

    def test_next_work_candidate_alone_proceeds(self, cron):
        """A next-work candidate alone is sufficient to make the cycle proceed.
        Milestone resolution is skipped by setting HOS_TARGET_MILESTONE_NUMBER
        directly (mirrors the REST-lookup-skip pattern the launcher itself
        supports).

        #1809: "no actionable work" not in stdout is NOT sufficient on its own —
        that assertion is equally satisfied by the query-failure branch
        (_gate_all_ok=0 ⇒ never skip), which is what it silently degraded to
        when the gh stub stopped parsing as JSON. The rendered candidate line is
        asserted below so this guard can only pass via the candidate branch.
        """
        stdin_capture = cron.capture_claude_stdin()
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": _candidates_json(
                    (901, "Some candidate issue", ["needs-ai", "priority:high"]),
                ),
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert cron.claude_ran()
        # Non-vacuity: the candidate must actually reach the prompt, which only
        # happens when the query parsed and _GATE_CANDIDATES is non-empty.
        context = stdin_capture.read_text()
        assert "#901 [high] Some candidate issue" in context

    def test_empty_candidate_list_still_skips(self, cron):
        """Companion to the test above, and the guard on the stub itself: with a
        milestone set and the candidates query returning a well-formed EMPTY
        list, the gate must read "no candidates" (not "query failed") and skip.

        If the stub ever regresses to output jq cannot parse, _gate_candidates_ok
        drops to 0, _gate_all_ok follows, and this test fails — whereas
        test_next_work_candidate_alone_proceeds' "not in stdout" assertion alone
        would keep passing (#1809)."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": "[]",
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" in r.stdout
        assert not cron.claude_ran()

    def test_candidates_ordered_by_priority_then_number(self, cron):
        """The rendered section applies next_candidates.jq end to end inside the
        real `gh ... | jq -sr "add | ..."` pipeline: needs-human is excluded,
        priority outranks issue number, and an unlabelled issue defaults to low.

        This is the only test that exercises that shipped pipeline shape — the
        next_candidates.jq tests run jq standalone against fixture files (#1809).
        """
        stdin_capture = cron.capture_claude_stdin()
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": _candidates_json(
                    (700, "No priority label", ["needs-ai"]),
                    (800, "Blocked on a human", ["needs-ai", "needs-human"]),
                    (900, "Later but critical", ["needs-ai", "priority:critical"]),
                    (400, "Earlier and critical", ["needs-ai", "priority:critical"]),
                    (500, "Medium priority", ["needs-ai", "priority:medium"]),
                ),
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        section = context.split("### Next work candidates", 1)[1]
        rendered = [ln for ln in section.splitlines() if ln.startswith("#")]
        assert rendered == [
            "#400 [critical] Earlier and critical",
            "#900 [critical] Later but critical",
            "#500 [medium] Medium priority",
            "#700 [low] No priority label",
        ], rendered
        assert "#800" not in section

    def test_natively_blocked_candidate_never_reaches_the_worker(self, cron):
        """T-HC1 (T3.0a): the one test that runs the real `bin/hos-cron` path
        against a natively blocked issue (ADR-1644 §0: no behavior had been
        run under the launcher). #10 carries `blocked_by=1` and must be
        excluded from the prompt's candidate block even though it outranks
        #11; the selector's EXCLUDED line passes through on stderr."""
        stdin_capture = cron.capture_claude_stdin()
        blocked = {"blocked_by": 1, "blocking": 0, "total_blocked_by": 1, "total_blocking": 0}
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": _candidates_json(
                    (10, "blocked", ["needs-ai", "priority:critical"], blocked),
                    (11, "free", ["needs-ai"]),
                ),
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        section = stdin_capture.read_text().split("### Next work candidates", 1)[1]
        rendered = [ln for ln in section.splitlines() if ln.startswith("#")]
        assert rendered == ["#11 [low] free"], rendered
        assert "#10" not in section
        assert "EXCLUDED issues: #10(blocked-by-open-issue)" in r.stderr

    def test_query_failure_does_not_skip(self, cron):
        """A query failure is "unknown", never "empty" — it must never cause a
        skip on its own (mirrors #915)."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_PR_FETCH_FAIL": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert cron.claude_ran()

    def test_overseer_role_not_subject_to_this_gate(self, cron):
        """The gate's signals are worker-only — an overseer cycle with no
        milestone-less issues and no open PRs still hits the (unchanged,
        pre-existing) overseer "no open PRs" skip, not this gate. Confirms the
        two skip paths don't cross-contaminate."""
        r = cron.run(
            role="overseer",
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
            },
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert "no open PRs" in r.stdout
        assert not cron.claude_ran()


# ── select_work_candidates.py call-site contract (#1540 S2, AM-32) ───────────
class TestSelectionGateCallerContract:
    """`bin/hos-cron`'s explicit `case "$_gate_rc"` on the gate's exit status
    (§2.4) — F25's launcher-side degradation, F30's `$LOG_PREFIX` cycle-log
    lines (both exits), AM-12's bounced-draft-PR independence, and AM-32's
    binding call-site test that exit 3 must NOT produce the #1395 skip."""

    @pytest.fixture(autouse=True)
    def _anchored(self, cron):
        """#2429 S3: the real selector runs through the isolated runner, which imports only files
        tracked at origin/main."""
        cron.anchor_repo()

    def test_gate_module_missing_degrades_like_a_query_failure(self, cron):
        """F25: a broken/missing module (python3 exits non-zero on import,
        not one of the gate's own 0/2/3 codes) must fall into the launcher's
        existing "unknown, proceed" arm — same shape as today's query
        failure — never a false empty-candidates skip."""
        (cron.repo / "scripts" / "framework" / "select_work_candidates.py").unlink()
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert cron.claude_ran()

    def test_all_candidates_gated_complete_emits_prefixed_log_line(self, cron):
        """F30, the complete=yes arm: exit 0 with the ALL-CANDIDATES-GATED
        block still produces the launcher's own prefixed cycle-log line."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": _candidates_json(
                    (42, "an untrusted issue", ["needs-ai"]),
                ).replace('"ScottThurlow"', '"some-stranger"'),
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "ALL WORK CANDIDATES GATED" in r.stdout
        assert "WORK SELECTION INCOMPLETE" not in r.stdout
        # complete=yes + eligible=0 IS "behaviourally identical to an empty
        # milestone, deliberately" (§2.4's semantics table) — with every
        # other signal also empty, the #1395 skip legitimately fires here.
        # AM-32's binding requirement is about the complete=NO arm below.
        assert "skipping before git sync (#1395)" in r.stdout
        assert not cron.claude_ran()

    GATED_LINE = (
        "select_work_candidates: ALL-CANDIDATES-GATED 1 of 1 in-milestone issues"
        " are held for human authorization"
    )

    def _stub_selector(self, cron, stderr_line):
        """#2629 S2: a committed selector stub that prints one stderr line and exits 0."""
        _write_exec(
            cron.repo / "scripts" / "framework" / "select_work_candidates.py",
            f"import sys\nprint({stderr_line!r}, file=sys.stderr)\n",
        )
        cron.anchor_repo()
        return cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )

    def test_g1_branch_name_holding_the_marker_does_not_fire_the_gated_line(self, cron):
        """#2629 S2: an INFO started line whose branch name contains the marker is not the
        gated line (whole-line anchor)."""
        r = self._stub_selector(
            cron,
            "select_work_candidates: INFO started issue=#7"
            " branch=worker-7-ALL-CANDIDATES-GATED-x-261212000000-1 age_days=0",
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "ALL WORK CANDIDATES GATED" not in r.stdout

    def test_g2_exact_primary_line_fires_the_gated_line(self, cron):
        r = self._stub_selector(cron, self.GATED_LINE)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "ALL WORK CANDIDATES GATED" in r.stdout

    def test_all_candidates_gated_incomplete_emits_both_log_lines_and_proceeds(self, cron):
        """F30, the complete=no arm (AM-32/RP4-2): a quarantined events query
        forces complete=no. Both the ALL-CANDIDATES-GATED line and the
        WORK SELECTION INCOMPLETE line must fire, and the cycle must not
        take the #1395 skip even though the gate exits 3 with nothing to
        show.

        Two untrusted candidates are needed to exercise this genuinely:
        #42's events query fails (quarantined -- `unevaluated:query-failed`,
        forcing complete=no) and #43's succeeds with no qualifying actor (a
        real gated determination). ALL-CANDIDATES-GATED additionally
        requires `gated_count > 0` with nothing eligible (§5) -- a single
        quarantined-only candidate (gated=0) cannot supply that, so with
        only #42 present the block never fires and this test's own
        assertion on it would be vacuously true rather than genuinely
        checked."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": _candidates_json(
                    (42, "an untrusted issue", ["needs-ai"]),
                    (43, "another untrusted issue, genuinely gated", ["needs-ai"]),
                ).replace('"ScottThurlow"', '"some-stranger"'),
                # #42 is quarantined; #43 falls through to the generic events
                # stub (a well-formed empty list) and is gated for real.
                "HOS_TEST_EVENTS_FAIL_ISSUE": "42",
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WORK SELECTION INCOMPLETE" in r.stdout
        assert "ALL WORK CANDIDATES GATED" in r.stdout
        assert "skipping before git sync (#1395)" not in r.stdout
        assert cron.claude_ran()

    def test_exit_3_does_not_produce_the_no_actionable_work_skip(self, cron):
        """AM-32's binding call-site test. Every OTHER actionable-work signal
        is empty; the gate alone exits 3 (degraded, nothing to show). The
        launcher must read this as "unknown", not "no candidates" — the
        exact failure this test exists to catch is the #1395 skip firing on
        a gate that could not finish looking."""
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": _candidates_json(
                    (42, "an untrusted issue", ["needs-ai"]),
                    (43, "another untrusted issue, genuinely gated", ["needs-ai"]),
                ).replace('"ScottThurlow"', '"some-stranger"'),
                # #42 is quarantined; #43 falls through to the generic events
                # stub (a well-formed empty list) and is gated for real.
                "HOS_TEST_EVENTS_FAIL_ISSUE": "42",
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "skipping before git sync (#1395)" not in r.stdout
        assert cron.claude_ran()

    def test_bounced_draft_pr_still_reaches_the_worker_and_blocks_the_skip(self, cron):
        """AM-12's binding condition on DEV-1. A bounced draft PR (surfaced
        via the PULLS endpoint, entirely independent of the issues query the
        gate replaces) must still reach the worker's context AND still
        prevent the #1395 no-actionable-work skip, even with an EMPTY
        candidate list. `_OPEN_PR_NUMS` gates the skip independently of
        `_GATE_CANDIDATES` (bin/hos-cron's `-z "$_OPEN_PR_NUMS"` clause)."""
        stdin_capture = cron.capture_claude_stdin()
        r = cron.run(
            env_overrides={
                "HOS_TEST_MILESTONELESS_ISSUES": "",
                "HOS_TEST_ISSUE_CANDIDATES_JSON": "[]",
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "needs-ai",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no actionable work" not in r.stdout
        assert cron.claude_ran()
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-fix-bounce" in context


# ── G11's acceptance mechanism (#1540 S2, AM-11: required, not optional) ─────
class TestCronPromptFallbackIsSandboxAllowlistable:
    """`bootstrap/worker-cron-prompt.md` Step 2's fallback command, AFTER
    `_build_prompt`'s `@@MILESTONE_NUMBER@@` substitution, must contain no
    command substitution, no variable expansion, no inline `jq`, and no
    backslash continuation (G11's four conditions, AM-11). Asserted against
    the BYTES the launcher actually pipes to the model — via the `claude`
    stub's captured stdin — not against the template file, which would pass
    while proving nothing about the rendered form (AM-28(a))."""

    def test_rendered_fallback_has_no_substitution_expansion_jq_or_continuation(self, cron):
        # The `cron` fixture ships a minimal stub prompt (#989's fail-closed
        # guard only needs it to exist) — this test needs the REAL Step 2
        # fallback text, or it would assert against nothing.
        real_prompt = (
            Path(__file__).parent.parent.parent / "bootstrap" / "worker-cron-prompt.md"
        ).read_text()
        cron.prompt_file("worker").write_text(real_prompt)
        stdin_capture = cron.capture_claude_stdin()
        r = cron.run(
            env_overrides={
                "HOS_TARGET_RELEASE": "v0.6.1",
                "HOS_TARGET_MILESTONE_NUMBER": "7",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        prompt = stdin_capture.read_text()
        m = re.search(r"python3 -m scripts\.framework\.select_work_candidates[^\n`]*", prompt)
        assert m, "no rendered fallback invocation found in the piped prompt"
        rendered = m.group(0)
        assert "@@MILESTONE_NUMBER@@" not in rendered, "the placeholder was not substituted"
        assert "$(" not in rendered and "`" not in rendered, "command substitution present"
        assert "$" not in rendered, "variable expansion present"
        for jq_marker in ("--jq", "jq -f", "jq '"):
            assert jq_marker not in rendered, f"inline jq present ({jq_marker!r})"
        assert not rendered.rstrip().endswith("\\"), "backslash continuation present"


# ──────────────────── Overseer open-PR fetch failure (#915) ──────────────────
class TestOverseerPRFetchFailure:
    """A transient open-PR fetch error must NOT be misread as 'no open PRs'.

    The old `$(... || true)` swallowed gh's non-zero exit into an empty result,
    misreading a transient API blip as a genuine empty PR queue. The fetch
    failure must skip the cycle WITHOUT stamping last-run so the next cycle
    retries immediately, under a distinct audit reason.
    """

    @staticmethod
    def _overseer_last_run(cron) -> Path:
        # last_run_file is hardcoded to worker-hos; the overseer stamps overseer-hos.
        return cron.state / "last-run" / "overseer-hos"

    def test_fetch_failure_does_not_stamp_last_run(self, cron):
        r = cron.run(role="overseer", env_overrides={"HOS_TEST_PR_FETCH_FAIL": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert not self._overseer_last_run(
            cron
        ).exists(), "a fetch failure must not stamp last-run — next cycle must retry"

    def test_fetch_failure_is_distinct_from_empty(self, cron):
        r = cron.run(role="overseer", env_overrides={"HOS_TEST_PR_FETCH_FAIL": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "open-PR fetch failed" in r.stdout
        assert (
            "no open PRs" not in r.stdout
        ), "fetch failure must not be masked as a genuine empty-PR cycle"

    def test_fetch_failure_does_not_launch_claude(self, cron):
        r = cron.run(role="overseer", env_overrides={"HOS_TEST_PR_FETCH_FAIL": "1"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert not cron.claude_ran(), "no AI turn on an unfetchable PR queue"

    def test_genuine_empty_pr_list_stamps_last_run(self, cron):
        """A SUCCESSFUL fetch returning zero PRs still stamps last-run."""
        r = cron.run(role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no open PRs" in r.stdout
        assert self._overseer_last_run(
            cron
        ).exists(), "a genuine empty-PR cycle still stamps last-run"
        assert not cron.claude_ran()


# ──────────────────── Missing prompt file fails closed (#989) ─────────────────
class TestMissingPromptFile:
    """A missing role prompt file must fail closed, never fall back to an ad-hoc
    prompt: the prompt file carries all runtime governance (injection hardening
    #734, REST-only, the Step-4 test/validator HARD GATE, PR attribution, the
    identity guard), and the launch is `--permission-mode bypassPermissions` with
    full tool access. Falling back would run a guardrail-free autonomous agent.
    """

    def test_missing_worker_prompt_exits_78_without_claude(self, cron):
        cron.prompt_file("worker").unlink()
        r = cron.run()
        assert r.returncode == 78, r.stdout + r.stderr
        assert (
            not cron.claude_ran()
        ), "a missing prompt must NOT launch a guardrail-free bypassPermissions session"
        assert "role prompt file missing" in r.stdout

    def test_missing_worker_prompt_does_not_stamp_last_run(self, cron):
        # Fail-closed config errors must not stamp last-run — next fire retries.
        cron.prompt_file("worker").unlink()
        r = cron.run()
        assert r.returncode == 78, r.stdout + r.stderr
        assert not cron.last_run_file.exists()

    def test_missing_overseer_prompt_exits_78_without_claude(self, cron):
        # Give the overseer an open PR so it proceeds past the "no open PRs" skip
        # and reaches the prompt-file guard.
        cron.prompt_file("overseer").unlink()
        r = cron.run(role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "856"})
        assert r.returncode == 78, r.stdout + r.stderr
        assert not cron.claude_ran()
        assert "role prompt file missing" in r.stdout

    def test_present_prompt_still_launches_claude(self, cron):
        # Guard: the fixture ships a prompt, so the happy path is unaffected.
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert cron.claude_ran()


# ──────────────────────── Working directory injection (#805) ──────────────────
class TestWorkingDirectoryInjection:
    def test_prompt_file_prepended_with_working_directory(self, cron):
        """When a prompt file exists, it is piped with WORKING DIRECTORY prepended."""
        # Write a minimal worker-cron-prompt.md; capture stdin via claude stub.
        prompt_file = cron.repo / "bootstrap" / "worker-cron-prompt.md"
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text("hello from prompt\n")
        # Override claude stub to capture its stdin to a file.
        stdin_capture = cron.home / "claude_stdin.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n" f'cat > "{stdin_capture}"\n' "exit 0\n",
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        stdin_text = stdin_capture.read_text()
        assert stdin_text.startswith(
            "WORKING DIRECTORY:"
        ), "First line must be the injected WORKING DIRECTORY"
        assert str(cron.repo) in stdin_text, "Injected path must match REPO_ROOT"
        assert "hello from prompt" in stdin_text

    def test_claude_invoked_with_cwd_at_repo_root(self, cron):
        """claude's process cwd must be $REPO_ROOT (#1126).

        Claude Code's `.claude/agents/*.md` custom-subagent discovery is
        cwd-based at process start, not derived from the injected
        "WORKING DIRECTORY:" prompt text. Without a `cd` before invocation,
        the launcher inherits its own launch cwd (unrelated to $REPO_ROOT)
        and the worker/overseer session can dispatch none of its shipped
        agents — a silent, systemic governance-pipeline failure.
        """
        pwd_capture = cron.home / "claude_pwd.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n"
            "cat > /dev/null 2>&1 || true   # drain stdin (prompt pipe)\n"
            f'pwd -P > "{pwd_capture}"\n'
            "exit 0\n",
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        actual = pwd_capture.read_text().strip()
        expected = str(cron.repo.resolve())
        assert actual == expected, (
            f"claude must run with cwd=REPO_ROOT for agent discovery; "
            f"got {actual!r}, expected {expected!r}"
        )

    def test_no_hardcoded_paths_in_worker_prompt(self):
        """worker-cron-prompt.md must contain no absolute paths (regression guard)."""
        prompt = (
            Path(__file__).parent.parent.parent / "bootstrap" / "worker-cron-prompt.md"
        ).read_text()
        import re

        hardcoded = re.findall(r"(?:^|\s)(/(?:home|Users)/\S+)", prompt, re.MULTILINE)
        assert (
            not hardcoded
        ), f"Hardcoded absolute paths found in worker-cron-prompt.md: {hardcoded}"

    def test_no_hardcoded_paths_in_overseer_prompt(self):
        """overseer-cron-prompt.md must contain no absolute paths (regression guard)."""
        prompt = (
            Path(__file__).parent.parent.parent / "bootstrap" / "overseer-cron-prompt.md"
        ).read_text()
        import re

        hardcoded = re.findall(r"(?:^|\s)(/(?:home|Users)/\S+)", prompt, re.MULTILINE)
        assert (
            not hardcoded
        ), f"Hardcoded absolute paths found in overseer-cron-prompt.md: {hardcoded}"


# ─────────────────────── Pre-computed cycle context (#792) ─────────────────────
class TestCycleContextBlock:
    """_build_context() appends a pre-computed block to the Claude prompt (#792)."""

    def _setup_stdin_capture(self, cron: CronEnv) -> Path:
        """Replace claude stub to capture its stdin; write a minimal prompt file."""
        stdin_capture = cron.home / "claude_stdin.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n" f'cat > "{stdin_capture}"\n' "exit 0\n",
        )
        prompt_file = cron.repo / "bootstrap" / "worker-cron-prompt.md"
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text("## Worker step instructions\n")
        return stdin_capture

    def test_context_block_present_no_open_prs(self, cron):
        """0 open bot PRs → context block header present and 'None.' shown."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(env_overrides={"HOS_TEST_OPEN_PR_NUMS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "Pre-computed cycle context" in context
        assert "None." in context
        assert "NEW WORK: ALLOWED" in context

    def test_context_block_one_open_pr(self, cron):
        """1 open bot PR → context block shows that PR number and the
        needs-attention directive; the launcher also audits the case (#1198
        Stage 0 item 2 — previously invisible)."""
        stdin_capture = self._setup_stdin_capture(cron)
        # PR_AP=0: unapproved → routing marks needs-attention → Claude launched
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_CR": "0",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "Pre-computed cycle context" in context
        assert "856" in context
        # Scoped to the "Open bot PRs" section: it must show the PR, not
        # "None." — the NG3b release-requests section below it legitimately
        # prints "None." here since HOS_TEST_RELEASE_REQUESTS isn't set.
        pr_section = context.split("### Open bot PRs", 1)[1].split("###", 1)[0]
        assert "None." not in pr_section
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-attention" in context

    def test_context_block_needs_fix_directive(self, cron):
        """A PR with CHANGES_REQUESTED → BLOCKED directive cites needs-fix."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "1",
                "HOS_TEST_PR_AP": "1",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-fix" in context

    def test_context_block_three_open_prs(self, cron):
        """3 open bot PRs → context block lists all three numbers."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856 857 858",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_CR": "0",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "Pre-computed cycle context" in context
        assert "856" in context
        assert "857" in context
        assert "858" in context

    def test_context_block_follows_prompt_content(self, cron):
        """Context block is appended after the prompt file content, not before it."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(env_overrides={"HOS_TEST_OPEN_PR_NUMS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        prompt_pos = context.find("## Worker step instructions")
        ctx_pos = context.find("Pre-computed cycle context")
        assert prompt_pos >= 0, "prompt file content must be present"
        assert ctx_pos >= 0, "context block must be present"
        assert prompt_pos < ctx_pos, "context block must follow prompt content"

    def test_context_block_present_when_awaiting_merge(self, cron):
        """All PRs awaiting merge → new work blocked, but Claude still launches
        for Step 0 triage and receives the context block (#1198 Stage 0 item 3)."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_PR_CR": "0",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "awaiting human merge" in r.stdout
        context = stdin_capture.read_text()
        assert "Pre-computed cycle context" in context
        assert "NEW WORK: BLOCKED" in context

    def test_context_block_bounced_pr_routes_needs_fix_bounce(self, cron):
        """A PR the overseer bounced (draft + `needs-ai`) must route to the
        distinct `needs-fix-bounce` directive, not `needs-attention` — #1350.
        Zero CHANGES_REQUESTED/APPROVED reviews mirrors record_pr_bounce()'s
        actual signal: it posts a COMMENT review (never CHANGES_REQUESTED, by
        design), so the bounce is invisible to the review-state checks alone."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "needs-ai",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-fix-bounce" in context
        assert "routing=needs-attention" not in context

    def test_context_block_abandoned_draft_does_not_block_new_work(self, cron):
        """#2351 replay of the #2348 sequence: bounced (draft + `needs-ai`),
        then the re-entry escalated and removed `needs-ai`, leaving a draft
        with no actor label. Nothing is pending on it, so it must not count
        as in-flight work — the directive is ALLOWED, not BLOCKED."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "abandoned draft" in r.stdout
        assert "NEW WORK: ALLOWED" in context
        assert "NEW WORK: BLOCKED" not in context
        # The directive must not claim "no open PRs" — it names the ignored draft.
        assert "unlabeled drafts #856" in context
        assert "no open PRs authored by this worker" not in context
        # #2634: the directive must not tell the worker to close the draft.
        assert "NOT an instruction to close" in context
        assert "Close them per" not in context

    def test_context_block_human_held_draft_never_told_to_close(self, cron):
        """#2634 replay of PR #2633: a draft a human ruling keeps open for a
        hand-merge carries no actor label. It stays excluded (ALLOWED) but the
        directive must never tell the worker to close it."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: ALLOWED" in context
        assert not [ln for ln in context.splitlines() if "#856" in ln and "Close them" in ln]
        assert "Do not close" in context

    def test_context_block_multiple_abandoned_drafts_listed_and_not_closed(self, cron):
        """#2634: with several unlabeled drafts the directive lists each one
        (`#856, #857`) and still never instructs closing any of them."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856 857",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: ALLOWED" in context
        assert "unlabeled drafts #856, #857 (" in context
        assert "NOT an instruction to close" in context
        assert "Close them" not in context

    def test_worker_md_step6_never_closes_on_directive_alone(self):
        """#2634: worker.md step 6 must not carry the blanket close-if-unlabeled
        rule and must forbid closing on the New work directive alone."""
        text = " ".join(
            (Path(__file__).parent.parent.parent / ".claude/agents/worker.md").read_text().split()
        )
        assert "never close one on the strength of the cycle's New work directive alone" in text
        assert "if no actor label applies, close it" not in text

    def test_context_block_abandoned_draft_cannot_hide_a_degraded_sibling(self, cron):
        """#2351 fail-closed: an abandoned draft (#856) next to a PR whose state
        fetch fails (#857) must leave the routing `unknown` and #857 in the
        blocked set — a failed read is never treated as abandoned."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856 857",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "",
                "HOS_TEST_PR_DETAIL_FAIL_PR": "857",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=unknown" in context
        assert "#857" in context
        # #2634: no close instruction anywhere on the unknown path.
        assert "Close them" not in context

    def test_context_block_draft_with_needs_human_still_blocks(self, cron):
        """A draft carrying `needs-human` is waiting on a human, not abandoned
        — it keeps counting (#2351 must not widen the exclusion)."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "needs-human",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "abandoned draft" not in r.stdout

    def test_context_block_dirty_and_bounced_pr_routes_needs_fix(self, cron):
        """A PR that is BOTH conflicting and bounced must still route to plain
        `needs-fix` — the dirty check is ordered first (a merge conflict takes
        priority over the bounce signal), guarding against an ordering
        regression in the routing loop (#1350)."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "dirty",
                "HOS_TEST_PR_DRAFT": "true",
                "HOS_TEST_PR_LABELS": "needs-ai",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-fix" in context
        assert "routing=needs-fix-bounce" not in context

    def test_context_block_needs_ai_label_on_open_pr_routes_needs_fix(self, cron):
        """A human hand-applying `needs-ai` to a still-open (non-draft) PR must
        route to `needs-fix`, not `needs-attention` — #1522. Mirrors the actual
        incident: a human posted a COMMENTED (not CHANGES_REQUESTED) review and
        swapped the label, and the gate previously read neither signal."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "false",
                "HOS_TEST_PR_LABELS": "needs-ai",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-fix" in context
        assert "routing=needs-attention" not in context
        assert "routing=needs-fix-bounce" not in context

    def test_context_block_needs_ai_and_needs_human_labels_falls_through_to_review_state(
        self, cron
    ):
        """A PR carrying BOTH `needs-ai` and `needs-human` must not be forced to
        `needs-fix` — `merge_authority.py`'s `labels_to_add` write path applies a
        bot `needs-ai` on any non-PROCEED verdict with no way to distinguish that
        from a human-applied one, so this combination means a human is the actor,
        not the worker. Routing must fall through to the ordinary review-state
        checks (CHANGES_REQUESTED / APPROVED count) instead — #1526."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "0",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "false",
                "HOS_TEST_PR_LABELS": "needs-ai needs-human",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-attention" in context
        assert "routing=needs-fix" not in context

    def test_context_block_approved_pr_with_stale_needs_ai_label_still_routes_needs_fix(self, cron):
        """Documents current-by-design behavior that motivates clearing the label
        after a fix (#1526): an approved, clean PR that still carries `needs-ai`
        (nothing ever cleared it) keeps routing to `needs-fix` — the label alone
        is the signal, independent of review/approval state. This is the
        livelock #1526 fixes at the source (worker now clears the label after
        pushing a fix), not by changing this routing check."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_PR_MS": "clean",
                "HOS_TEST_PR_DRAFT": "false",
                "HOS_TEST_PR_LABELS": "needs-ai",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "NEW WORK: BLOCKED" in context
        assert "routing=needs-fix" in context


# ────────────── Open release requests (NG3b, #1347 Amendment 1) ───────────────
class TestReleaseRequestContextBlock:
    """_build_context() surfaces open release-request issues (worker only) so
    Step 0.5 in worker.md / worker-cron-prompt.md has something to read every
    cycle — a standing gate, not new-work discovery (#1347 Amendment 1)."""

    def _setup_stdin_capture(self, cron: CronEnv) -> Path:
        """Replace claude stub to capture its stdin; write a minimal prompt file."""
        stdin_capture = cron.home / "claude_stdin.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n" f'cat > "{stdin_capture}"\n' "exit 0\n",
        )
        prompt_file = cron.repo / "bootstrap" / "worker-cron-prompt.md"
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text("## Worker step instructions\n")
        return stdin_capture

    def test_open_release_request_appears_in_worker_prompt(self, cron):
        stdin_capture = self._setup_stdin_capture(cron)
        fake_line = "#1300 Ship v0.6.1 [release-request] assignees=0"
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_RELEASE_REQUESTS": fake_line,
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "### Open release requests (NG3b)" in context
        assert fake_line in context

    def test_no_release_requests_shows_none(self, cron):
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "",
                "HOS_TEST_RELEASE_REQUESTS": "",
            }
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "### Open release requests (NG3b)" in context
        # The heading's own "None." — not some other section's.
        heading_pos = context.index("### Open release requests (NG3b)")
        following = context[heading_pos:]
        assert "None." in following.splitlines()[1]

    def test_overseer_role_gets_no_release_request_section(self, cron):
        """Worker-only (mirrors the "New work directive" gate) — the overseer
        never sees this heading or any release-request content."""
        stdin_capture = cron.home / "claude_stdin.log"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n" f'cat > "{stdin_capture}"\n' "exit 0\n",
        )
        r = cron.run(
            role="overseer",
            env_overrides={
                "HOS_TEST_OPEN_PR_NUMS": "856",
                "HOS_TEST_PR_CR": "0",
                "HOS_TEST_PR_AP": "1",
                "HOS_TEST_RELEASE_REQUESTS": "#1300 Ship v0.6.1 [release-request] assignees=0",
            },
        )
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        assert "Open release requests (NG3b)" not in context
        assert "release-request" not in context

    def test_release_requests_precede_new_work_directive(self, cron):
        """The NG3b section renders before "New work directive" — it is a
        standing gate the worker must evaluate every cycle, independent of
        whether new backlog work is allowed this cycle."""
        stdin_capture = self._setup_stdin_capture(cron)
        r = cron.run(env_overrides={"HOS_TEST_OPEN_PR_NUMS": ""})
        assert r.returncode == 0, r.stdout + r.stderr
        context = stdin_capture.read_text()
        release_pos = context.index("### Open release requests (NG3b)")
        directive_pos = context.index("### New work directive")
        assert release_pos < directive_pos


# ───────────────────────── _sync_audit_logs ────────────────────────────────
def _extract_sync_audit_logs_func() -> str:
    """Extract the _sync_audit_logs function body from bin/hos-cron."""
    lines = HOS_CRON.read_text().splitlines()
    in_func, depth, collected = False, 0, []
    for line in lines:
        if line.startswith("_sync_audit_logs()"):
            in_func = True
        if in_func:
            collected.append(line)
            depth += line.count("{") - line.count("}")
            if depth == 0 and len(collected) > 1:
                break
    return "\n".join(collected)


_SYNC_FUNC = _extract_sync_audit_logs_func()


def _git(*args, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(["git"] + list(args), cwd=cwd, check=True, capture_output=True, text=True)


def _make_repos(tmp_path: Path) -> tuple[Path, Path]:
    """Create a bare remote and a fully-configured local clone with a main branch."""
    remote = tmp_path / "remote.git"
    local = tmp_path / "local"
    _git("init", "--bare", str(remote))
    _git("init", str(local))
    _git("-C", str(local), "config", "user.email", "test@hos.test")
    _git("-C", str(local), "config", "user.name", "HOS Test")
    _git("-C", str(local), "commit", "--allow-empty", "-m", "init", "--quiet")
    _git("-C", str(local), "remote", "add", "origin", str(remote))
    _git("-C", str(local), "push", "origin", "HEAD:main", "--quiet")
    return remote, local


def _run_sync(local: Path, env_extra=None) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(local.parent)}
    if env_extra:
        env.update(env_extra)
    script = (
        "#!/usr/bin/env bash\n"
        "set -uo pipefail\n"
        'LOG_PREFIX="[test]"\n' + _SYNC_FUNC + f'\n_sync_audit_logs "{local}"\n'
    )
    return subprocess.run(
        [BASH, "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=child_env(env),
    )


def _remote_branch_exists(remote: Path, branch: str) -> bool:
    r = subprocess.run(
        ["git", "ls-remote", "--exit-code", str(remote), branch],
        capture_output=True,
        check=False,
    )
    return r.returncode == 0


def _files_on_branch(remote: Path, branch: str) -> list[str]:
    r = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", f"refs/heads/{branch}"],
        cwd=remote,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.stdout.splitlines()


class TestSyncAuditLogs:
    """Unit tests for _sync_audit_logs() in bin/hos-cron (#861)."""

    def test_changed_audit_files_pushed_to_audit_log_branch(self, tmp_path):
        """Per-entry audit records present and new → committed and pushed to audit-log (not main)."""
        remote, local = _make_repos(tmp_path)
        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / "2026-06-23T200555Z-cycle-start-a28b130933d0.json").write_text(
            '{"event":"cycle-start"}\n'
        )

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _remote_branch_exists(remote, "audit-log")
        tree = _files_on_branch(remote, "audit-log")
        assert any(
            "cycle-start" in f for f in tree
        ), f"Expected audit record on audit-log branch, got: {tree}"

    def test_retired_oversight_log_jsonl_not_synced(self, tmp_path):
        """Regression (#1303): the retired single-file audit/oversight-log.jsonl
        is no longer a sync target — only audit/log/**/*.json per-entry records
        and audit/overnight-loop-log.md are. A file at the old path alone must
        not create the audit-log branch."""
        remote, local = _make_repos(tmp_path)
        audit_dir = local / "audit"
        audit_dir.mkdir(parents=True)
        (audit_dir / "oversight-log.jsonl").write_text('{"event":"cycle-start"}\n')

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr
        assert not _remote_branch_exists(
            remote, "audit-log"
        ), "the retired oversight-log.jsonl path must not trigger a sync"

    def test_already_synced_record_not_recopied(self, tmp_path):
        """A per-entry record already present on the base branch is skipped, but
        a genuinely new one alongside it still syncs (write-once/content-addressed
        dedup, not an all-or-nothing skip)."""
        remote, local = _make_repos(tmp_path)

        seed_local = tmp_path / "seed"
        _git("clone", str(remote), str(seed_local))
        _git("-C", str(seed_local), "config", "user.email", "test@hos.test")
        _git("-C", str(seed_local), "config", "user.name", "HOS Test")
        _git("-C", str(seed_local), "checkout", "-b", "audit-log", "--quiet")
        seed_record_dir = seed_local / "audit" / "log" / "2026" / "06"
        seed_record_dir.mkdir(parents=True)
        existing_record = "2026-06-23T200555Z-cycle-start-a28b130933d0.json"
        (seed_record_dir / existing_record).write_text('{"event":"old"}\n')
        _git("-C", str(seed_local), "add", f"audit/log/2026/06/{existing_record}")
        _git("-C", str(seed_local), "commit", "-m", "prior audit", "--quiet")
        _git("-C", str(seed_local), "push", "origin", "HEAD:audit-log", "--quiet")

        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / existing_record).write_text('{"event":"old"}\n')
        new_record = "2026-06-23T201425Z-human-authorized-merge-2035673c0319.json"
        (record_dir / new_record).write_text('{"event":"new"}\n')

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "audit logs pushed" in r.stdout
        tree = _files_on_branch(remote, "audit-log")
        assert any(new_record in f for f in tree), f"new record missing from tree: {tree}"

    def test_no_audit_files_on_disk_no_push(self, tmp_path):
        """No audit files on disk → function returns early, audit-log branch not created."""
        remote, local = _make_repos(tmp_path)

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr
        assert not _remote_branch_exists(remote, "audit-log")

    def test_audit_log_branch_absent_bases_off_main(self, tmp_path):
        """No existing audit-log branch → new branch is rooted at main."""
        remote, local = _make_repos(tmp_path)
        assert not _remote_branch_exists(remote, "audit-log")

        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / "2026-06-23T200555Z-cycle-start-a28b130933d0.json").write_text(
            '{"event":"test"}\n'
        )

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _remote_branch_exists(remote, "audit-log"), "audit-log branch should be created"
        assert "audit logs pushed" in r.stdout

    def test_audit_log_branch_exists_rebases_from_it(self, tmp_path):
        """Existing audit-log branch → new commit is based on it, not on main."""
        remote, local = _make_repos(tmp_path)

        # Seed the remote audit-log branch with a prior commit
        seed_local = tmp_path / "seed"
        _git("clone", str(remote), str(seed_local))
        _git("-C", str(seed_local), "config", "user.email", "test@hos.test")
        _git("-C", str(seed_local), "config", "user.name", "HOS Test")
        _git("-C", str(seed_local), "checkout", "-b", "audit-log", "--quiet")
        (seed_local / "audit").mkdir(parents=True)
        (seed_local / "audit" / "overnight-loop-log.md").write_text("# prior\n")
        _git("-C", str(seed_local), "add", "audit/overnight-loop-log.md")
        _git("-C", str(seed_local), "commit", "-m", "prior audit", "--quiet")
        _git("-C", str(seed_local), "push", "origin", "HEAD:audit-log", "--quiet")

        # Now add new content to local and sync
        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / "2026-06-23T201425Z-human-authorized-merge-2035673c0319.json").write_text(
            '{"event":"new"}\n'
        )

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "audit logs pushed" in r.stdout

    def test_push_failure_warns_and_exits_zero(self, tmp_path):
        """Push failure prints WARN line but the function exits 0 (retry next cycle)."""
        remote, local = _make_repos(tmp_path)
        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / "2026-06-23T200555Z-cycle-start-a28b130933d0.json").write_text(
            '{"event":"test"}\n'
        )

        # Fake git that succeeds on all operations except push
        fake_bin = tmp_path / "fakebin"
        fake_bin.mkdir()
        fake_git = fake_bin / "git"
        real_git = subprocess.check_output(["which", "git"], text=True).strip()
        fake_git.write_text(
            "#!/usr/bin/env bash\n"
            'if [[ "$*" == *"push"* ]]; then\n'
            '  echo "fatal: fake push failure" >&2\n'
            "  exit 1\n"
            "fi\n"
            f'exec "{real_git}" "$@"\n'
        )
        fake_git.chmod(0o755)

        r = _run_sync(local, env_extra={"PATH": f"{fake_bin}:/usr/bin:/bin"})
        assert r.returncode == 0, f"push failure must not exit non-zero; got {r.returncode}"
        assert "WARN" in r.stdout and "push failed" in r.stdout

    # ── #988: the sync must never mutate the live shared working tree ─────────
    def test_live_checkout_never_branch_switched(self, tmp_path):
        """The sync runs `git checkout` in a scratch worktree, never in $REPO_ROOT.

        The old code did `git checkout -b _audit-sync-$$` **in the live checkout**;
        a SIGKILL (sleep/reboot/OOM) between that and the restoring `git checkout -`
        stranded the shared working tree on an audit-log branch, so the next cycle
        built/pushed feature work off audit-log history. The isolated-worktree fix
        must issue no `checkout` against the live repo at all — and leak no
        `_audit-sync-*` branch there.
        """
        remote, local = _make_repos(tmp_path)
        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / "2026-06-23T200555Z-cycle-start-a28b130933d0.json").write_text(
            '{"event":"cycle"}\n'
        )

        # A git wrapper that records every subcommand, then delegates to real git.
        log_file = tmp_path / "git-calls.log"
        fake_bin = tmp_path / "gitlog-bin"
        fake_bin.mkdir()
        fake_git = fake_bin / "git"
        real_git = subprocess.check_output(["which", "git"], text=True).strip()
        fake_git.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$*" >> "{log_file}"\n'
            f'exec "{real_git}" "$@"\n'
        )
        fake_git.chmod(0o755)

        r = _run_sync(local, env_extra={"PATH": f"{fake_bin}:/usr/bin:/bin"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "audit logs pushed" in r.stdout  # the sync still happened

        calls = log_file.read_text()
        # Token-exact match: a scratch worktree path can *contain* the substring
        # "checkout"; what must never appear is `checkout` as a git subcommand.
        assert not any("checkout" in line.split() for line in calls.splitlines()), (
            "sync must not run `git checkout` (it branch-switches the live tree); "
            f"git calls were:\n{calls}"
        )
        leaked = _git("-C", str(local), "branch", "--list", "_audit-sync-*").stdout
        assert leaked.strip() == "", f"leaked audit-sync branch(es): {leaked!r}"

    def test_live_head_index_and_worktree_pristine(self, tmp_path):
        """A pre-existing branch + staged change survives the sync byte-for-byte.

        Guards the live HEAD, branch and index from the sync, and asserts no
        scratch worktree registration is left behind in the live repo.
        """
        remote, local = _make_repos(tmp_path)
        _git("-C", str(local), "checkout", "-b", "feature-x", "--quiet")
        (local / "work.py").write_text("x = 1\n")
        _git("-C", str(local), "add", "work.py")
        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / "2026-06-23T200555Z-cycle-start-a28b130933d0.json").write_text(
            '{"event":"cycle"}\n'
        )
        before_head = _git("-C", str(local), "rev-parse", "HEAD").stdout.strip()

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr

        assert (
            _git("-C", str(local), "symbolic-ref", "--short", "HEAD").stdout.strip() == "feature-x"
        )
        assert _git("-C", str(local), "rev-parse", "HEAD").stdout.strip() == before_head
        staged = _git("-C", str(local), "diff", "--cached", "--name-only").stdout.split()
        assert "work.py" in staged, "the live index must be untouched by the sync"
        worktrees = _git("-C", str(local), "worktree", "list").stdout.strip().splitlines()
        assert len(worktrees) == 1, f"scratch worktree leaked into live repo: {worktrees}"

    def test_uncommitted_worktree_changes_not_leaked_to_audit_branch(self, tmp_path):
        """Only audit files reach audit-log — never a carried-along feature change.

        The old branch-switch could carry a staged working-tree change onto the
        temp branch and push it; the scratch worktree only ever contains the
        copied audit files, so unrelated work can't leak onto the audit branch.
        """
        remote, local = _make_repos(tmp_path)
        (local / "secret_feature.py").write_text("leaked = True\n")
        _git("-C", str(local), "add", "secret_feature.py")
        record_dir = local / "audit" / "log" / "2026" / "06"
        record_dir.mkdir(parents=True)
        (record_dir / "2026-06-23T200555Z-cycle-start-a28b130933d0.json").write_text(
            '{"event":"cycle"}\n'
        )

        r = _run_sync(local)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _remote_branch_exists(remote, "audit-log")
        tree = _files_on_branch(remote, "audit-log")
        assert any("cycle-start" in f for f in tree), tree
        assert (
            "secret_feature.py" not in tree
        ), f"feature change leaked onto audit-log branch: {tree}"


# ───────────────── #1944 S2: the cycle-start usage-pause gate ─────────────────
USAGE_TAGS = ("[PAUSED-USAGE]", "[USAGE-OK]", "[USAGE-UNCHECKED]")
# The overseer's own pre-filter needs an actionable open PR to reach the Claude launch at all.
ROLE_ENV = {"worker": {}, "overseer": {"HOS_TEST_OPEN_PR_NUMS": "856"}}


def _tree_hash(root: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        digest.update(str(path.relative_to(root)).encode())
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _usage_lines(r: subprocess.CompletedProcess) -> list[str]:
    return [ln for ln in r.stdout.splitlines() if any(tag in ln for tag in USAGE_TAGS)]


@pytest.fixture(params=["worker", "overseer"])
def role(request):
    return request.param


class TestUsagePauseGate:
    """The real launcher against the §4.7 harness. Worker and overseer are both parametrized."""

    def go(self, cron, role, project="hos", env=None, **kw):
        overrides = dict(ROLE_ENV[role])
        overrides.update(env or {})
        return cron.run(role=role, project=project, env_overrides=overrides, **kw)

    def reset_run_marks(self, cron):
        for log in (cron.claude_log, cron.gh_log, cron.token_log, cron.curl_log):
            log.unlink(missing_ok=True)

    def assert_paused(self, cron, r, reason):
        assert r.returncode == 0, r.stdout + r.stderr
        lines = _usage_lines(r)
        assert len(lines) == 1 and "[PAUSED-USAGE]" in lines[0], r.stdout
        assert lines[0].split("[PAUSED-USAGE] ", 1)[1] == reason, lines[0]
        assert not cron.claude_ran()

    def test_under_threshold_runs_usage_ok_line(self, cron, role):
        r = self.go(cron, role)
        assert r.returncode == 0, r.stdout + r.stderr
        lines = _usage_lines(r)
        assert len(lines) == 1 and "[USAGE-OK] session 6% < 90" in lines[0], r.stdout
        assert cron.claude_ran()

    def test_session_90_pauses_before_anything(self, cron, role):
        cron.write_usage_reading(session_pct=90)
        r = self.go(cron, role)
        self.assert_paused(cron, r, "session 90% >= 90")
        assert not cron.baseline_ran()
        assert cron.network_calls() == []

    def test_89_89_runs(self, cron, role):
        cron.write_usage_reading(session_pct=89, weekly_all_pct=89)
        r = self.go(cron, role)
        assert cron.claude_ran() and "[USAGE-OK]" in r.stdout

    def test_weekly_90_reason_names_weekly_all(self, cron, role):
        cron.write_usage_reading(weekly_all_pct=90)
        self.assert_paused(cron, self.go(cron, role), "weekly_all 90% >= 90")

    def test_model_90_pauses_reason_names_model(self, cron, role):
        cron.write_usage_reading(weekly_model_fable_pct=90)
        self.assert_paused(cron, self.go(cron, role), "weekly_model:Fable 90% >= 90")

    def test_no_model_line_runs(self, cron, role):
        cron.write_usage_reading(weekly_model_fable_name=None, weekly_model_fable_pct=None)
        r = self.go(cron, role)
        assert cron.claude_ran()
        assert "weekly_model" not in _usage_lines(r)[0]

    def test_empty_session_reading_pauses_closed(self, cron, role):
        cron.write_usage_reading(
            outcome="failure",
            reason="empty_session",
            session_pct=None,
            weekly_all_pct=None,
            weekly_model_fable_name=None,
            weekly_model_fable_pct=None,
        )
        self.assert_paused(cron, self.go(cron, role), "read_failed:empty_session")

    def test_failopen_failure_runs_unchecked_line(self, cron, role):
        cron.write_usage_conf("fail_mode=open\n")
        cron.write_usage_reading(outcome="failure", reason="timeout", session_pct=None)
        r = self.go(cron, role)
        assert cron.claude_ran()
        lines = _usage_lines(r)
        assert lines and lines[0].endswith("[USAGE-UNCHECKED] fail_mode=open read_failed:timeout")
        assert len(lines) == 1

    @pytest.mark.parametrize(
        "reading,reason",
        [
            ({"run_epoch": 1}, "reading_stale"),
            ({"run_epoch": int(time.time()) + 3600}, "reading_future"),
            ({"raw": b"schema=1\nkind=reading\n"}, "reading_truncated"),
            ({"raw": b"garbage\nend=1\n"}, "reading_unreadable"),
            ({"raw": b"schema=2\nkind=reading\nend=1\n"}, "schema_unknown"),
            (
                {"raw": b"schema=1\nkind=reading\nrun_epoch=abc\noutcome=success\nend=1\n"},
                "reading_unreadable",
            ),
        ],
    )
    def test_unusable_reasons_distinct(self, cron, role, reading, reason):
        cron.write_usage_reading(**reading)
        self.assert_paused(cron, self.go(cron, role), reason)

    def test_missing_reading_reasons_distinct(self, cron, role):
        cron.remove_usage_reading()
        self.assert_paused(cron, self.go(cron, role), "poller_not_installed")
        cron.write_usage_conf("session_threshold=90\n")
        self.assert_paused(cron, self.go(cron, role), "reading_missing")

    def test_auto_resume_next_cycle(self, cron, role):
        cron.write_usage_reading(session_pct=92)
        self.assert_paused(cron, self.go(cron, role), "session 92% >= 90")
        cron.write_usage_reading(session_pct=40, weekly_all_pct=30, weekly_model_fable_pct=10)
        r = self.go(cron, role)
        assert cron.claude_ran() and "[USAGE-OK]" in r.stdout
        assert "[PAUSED-USAGE]" not in r.stdout

    def test_human_suspend_marker_untouched(self, cron, role):
        cron.write_usage_reading(session_pct=99)
        marker = cron.suspend_file()
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"suspended_at": "2026-06-23T00:00:00Z"}))
        before = marker.read_bytes()
        r = self.go(cron, role)
        assert "[SUSPENDED]" in r.stdout and "[PAUSED-USAGE]" not in r.stdout
        assert marker.read_bytes() == before
        marker.unlink()
        suspend_tree = _tree_hash(cron.state / "suspend")
        self.assert_paused(cron, self.go(cron, role), "session 99% >= 90")
        assert _tree_hash(cron.state / "suspend") == suspend_tree
        assert list((cron.state / "suspend").iterdir()) == []

    def test_global_pause_all_projects_both_roles(self, cron):
        cron.add_project("hos2")
        cron.write_usage_reading(weekly_all_pct=95)
        (cron.state / "suspend").mkdir(parents=True, exist_ok=True)
        suspend_tree = _tree_hash(cron.state / "suspend")
        combos = [(r_, p_) for r_ in ("worker", "overseer") for p_ in ("hos", "hos2")]
        for role_, project in combos:
            r = self.go(cron, role_, project=project)
            self.assert_paused(cron, r, "weekly_all 95% >= 90")
        assert _tree_hash(cron.state / "suspend") == suspend_tree
        cron.write_usage_reading()
        for role_, project in combos:
            self.reset_run_marks(cron)
            r = self.go(cron, role_, project=project)
            assert cron.claude_ran(), (role_, project, r.stdout)
            assert "[USAGE-OK]" in r.stdout

    @pytest.mark.parametrize("scenario", ["over", "read_failed", "invalid_settings", "check_error"])
    def test_paused_cycles_make_zero_network_calls(self, cron, role, scenario):
        launcher = None
        if scenario == "over":
            cron.write_usage_reading(session_pct=97)
        elif scenario == "read_failed":
            cron.write_usage_reading(outcome="failure", reason="ssh_failed")
        elif scenario == "invalid_settings":
            cron.write_usage_reading()
            cron.write_usage_conf("nope=1\n")
        else:
            cron.write_usage_reading()
            launcher = cron.copy_launcher(with_lib=False)
        r = self.go(cron, role, launcher=launcher)
        assert r.returncode == 0 and "[PAUSED-USAGE]" in r.stdout, r.stdout + r.stderr
        assert not cron.claude_ran()
        assert cron.network_calls() == []

    def test_running_cycles_gate_adds_no_github_calls(self, cron, role):
        self.go(cron, role)
        baseline = cron.network_calls()
        assert baseline, "a plain running cycle makes calls; the comparison needs a baseline"
        # fail-open failure runs, and makes exactly the baseline's calls
        self.reset_run_marks(cron)
        cron.write_usage_conf("fail_mode=open\n")
        cron.write_usage_reading(outcome="failure", reason="timeout")
        self.go(cron, role)
        assert cron.network_calls() == baseline
        # resume after a pause makes exactly the baseline's calls
        self.reset_run_marks(cron)
        cron.usage_conf.unlink()
        cron.write_usage_reading(session_pct=95)
        self.go(cron, role)
        assert cron.network_calls() == []
        cron.write_usage_reading()
        self.go(cron, role)
        assert cron.network_calls() == baseline
        for call in baseline:
            assert not re.search(
                r"gh issue (create|comment|edit)|--add-label|\[PAUSED\]|\[DEGRADED\]", call
            )

    def test_threshold_80_applies_without_new_poll_all_projects(self, cron):
        cron.add_project("hos2")
        cron.write_usage_reading(session_pct=85, poll_session_threshold=90, poll_pause_condition=0)
        cron.write_usage_conf("session_threshold=80\n")
        for role_ in ("worker", "overseer"):
            for project in ("hos", "hos2"):
                r = self.go(cron, role_, project=project)
                self.assert_paused(cron, r, "session 85% >= 80")

    def test_transcript_wording_never_pauses(self, cron, role):
        phrase = "You've hit your usage limit. Your limit will reset at 3am"
        r = self.go(cron, role, env={"HOS_TEST_CLAUDE_STDOUT": phrase})
        assert cron.claude_ran() and "[PAUSED-USAGE]" not in r.stdout
        self.reset_run_marks(cron)
        r = self.go(cron, role)
        assert cron.claude_ran() and "[USAGE-OK]" in r.stdout

    def test_running_cycle_not_killed(self, cron, role):
        cron.write_usage_reading()
        now_expr = "$(date +%s)"
        _write_exec(
            cron.bindir / "claude",
            "#!/usr/bin/env bash\n"
            "cat > /dev/null 2>&1 || true\n"
            f'printf "schema=1\\nkind=reading\\nrun_epoch={now_expr}\\noutcome=success\\n'
            'session_pct=95\\nweekly_all_pct=48\\nend=1\\n" '
            '> "$HOS_STATE_DIR/usage-pause/reading"\n'
            f'echo ran > "{cron.claude_log}"\n'
            "exit 0\n",
        )
        r = self.go(cron, role)
        assert r.returncode == 0 and cron.claude_ran(), r.stdout + r.stderr
        self.reset_run_marks(cron)
        r = self.go(cron, role)
        self.assert_paused(cron, r, "session 95% >= 90")

    def test_gate_precedes_token_mint_and_claude_auth(self, cron, role):
        cron.auth_env.unlink()
        _write_exec(
            cron.repo / "bootstrap" / "get_app_token.sh",
            f'#!/usr/bin/env bash\necho "$*" >> "{cron.token_log}"\nexit 1\n',
        )
        cron.write_usage_reading(session_pct=96)
        r = self.go(cron, role)
        self.assert_paused(cron, r, "session 96% >= 90")
        assert not cron.token_log.exists(), "a paused cycle must not mint a token"

    def test_gate_precedes_deps_jitter_wakeup(self, cron, role):
        marker = cron.state.parent / "ensure_venv_called"
        _write_exec(
            cron.repo / "scripts" / "oversight" / "ensure_venv.sh",
            f'#!/usr/bin/env bash\necho called >> "{marker}"\nexit 0\n',
        )
        (cron.repo / "scripts" / "oversight" / ".venv" / "bin" / "pytest").unlink()
        wakeup = cron.state / "wakeup" / f"{role}-hos"
        wakeup.parent.mkdir(parents=True, exist_ok=True)
        wakeup.write_text('{"reason":"signal"}')
        cron.write_usage_reading(session_pct=96)
        self.assert_paused(cron, self.go(cron, role), "session 96% >= 90")
        assert wakeup.exists(), "a paused cycle leaves the wakeup marker for the next running cycle"
        assert not marker.exists(), "the deps check must not run on a paused cycle"
        cron.write_usage_reading()
        self.go(cron, role)
        assert marker.exists(), "premise: the deps check does run on a running cycle"
        assert not wakeup.exists()

    def test_check_error_pauses_even_failopen(self, cron, role):
        cron.write_usage_conf("fail_mode=open\n")
        cron.write_usage_reading()
        r = self.go(cron, role, launcher=cron.copy_launcher(with_lib=False))
        lines = _usage_lines(r)
        assert len(lines) == 1, r.stdout
        assert re.search(r"\[PAUSED-USAGE\] check_error \(rc=\d+; fail_mode ignored\)$", lines[0])
        assert not cron.claude_ran()

    def test_invalid_settings_pause_even_failopen_log_names_key(self, cron, role):
        cron.write_usage_conf("fail_mode=open\nbogus=1\n")
        cron.write_usage_reading()
        self.assert_paused(cron, self.go(cron, role), "settings_invalid:bogus (fail_mode ignored)")

    def test_one_log_line_per_cycle(self, cron, role):
        r = self.go(cron, role)
        assert len(_usage_lines(r)) == 1
        cron.write_usage_reading(session_pct=99)
        assert len(_usage_lines(self.go(cron, role))) == 1
        cron.write_usage_conf("fail_mode=open\n")
        cron.write_usage_reading(outcome="failure", reason="timeout")
        assert len(_usage_lines(self.go(cron, role))) == 1

    def test_paused_cycle_audit_event_fields(self, cron, role):
        cron.install_cycle_log()
        cron.write_usage_reading(session_pct=92)
        r = self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        self.assert_paused(cron, r, "session 92% >= 90")
        records = cron.audit_records("cycle-usage-paused")
        assert len(records) == 1, records
        rec = records[0]
        assert rec["role"] == role and rec["project"] == "hos"
        assert re.fullmatch(rf"{role}-hos-\d{{12}}-\d+", rec["cycle_id"]), rec["cycle_id"]
        assert rec["reason"] == "session 92% >= 90"
        assert (rec["session_pct"], rec["weekly_all_pct"]) == (92, 48)
        assert isinstance(rec["reading_age_s"], int) and rec["reading_age_s"] >= 0
        assert (rec["fail_mode"], rec["settings"]) == ("closed", "defaults")

    def test_running_cycle_no_usage_audit_event(self, cron, role):
        cron.install_cycle_log()
        self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        assert cron.claude_ran()
        assert cron.audit_records("cycle-usage-paused") == []
        assert cron.audit_records("cycle-usage-unchecked") == []

    def test_gate_writes_nothing_under_usage_pause(self, cron, role):
        cron.write_usage_reading(session_pct=96)
        before = _tree_hash(cron.state / "usage-pause")
        self.assert_paused(cron, self.go(cron, role), "session 96% >= 90")
        assert _tree_hash(cron.state / "usage-pause") == before
        cron.write_usage_reading()
        before = _tree_hash(cron.state / "usage-pause")
        self.go(cron, role)
        assert cron.claude_ran()
        assert _tree_hash(cron.state / "usage-pause") == before

    def test_consumer_no_poller_pauses_reading_missing(self, cron, role):
        cron.remove_usage_reading()
        r = self.go(cron, role)
        self.assert_paused(cron, r, "poller_not_installed")
        key = cron.home / ".ssh" / "hos_loopback"
        key.parent.mkdir()
        key.write_text("k")
        self.assert_paused(cron, self.go(cron, role), "reading_missing")

    def test_consumer_no_poller_failopen_runs(self, cron, role):
        cron.remove_usage_reading()
        cron.write_usage_conf("fail_mode=open\n")
        r = self.go(cron, role)
        assert cron.claude_ran()
        assert _usage_lines(r)[0].endswith("[USAGE-UNCHECKED] fail_mode=open reading_missing")

    def test_gate_runs_on_bash_without_timeout(self, cron, tmp_path):
        """The block alone, under set -euo pipefail, with no timeout or gtimeout on PATH."""
        text = HOS_CRON.read_text()
        begin = text.index("# ── Usage-threshold pause gate")
        end_anchor = "# ── end usage-threshold pause gate (#1944) ──"
        block = text[begin : text.index(end_anchor) + len(end_anchor)]
        bindir = tmp_path / "pathonly"
        bindir.mkdir()
        python = shutil.which("python3", path="/usr/bin:/bin:/usr/local/bin")
        assert python, "premise: a system python3"
        (bindir / "python3").symlink_to(python)
        assert shutil.which("timeout", path=str(bindir)) is None
        assert shutil.which("gtimeout", path=str(bindir)) is None
        cron_dir = HOS_CRON.parent
        state = tmp_path / "gate_state"
        write_usage_reading_file(state)
        script = (
            "set -euo pipefail\n"
            f'ROLE=worker PROJECT=hos HOS_CYCLE_ID=t LOG_PREFIX="[t]" _HOS_DIR="{state}"\n'
            f'_HOS_CRON_DIR="{cron_dir}"\n'
            "_audit() { :; }\n" + block + '\necho "THROUGH"\n'
        )
        r = subprocess.run(
            [BASH, "-c", script],
            capture_output=True,
            text=True,
            check=False,
            env=child_env({"PATH": str(bindir), "HOME": str(tmp_path / "nohome")}),
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "[USAGE-OK]" in r.stdout and "THROUGH" in r.stdout

    @pytest.mark.parametrize("reason", ["read_failed", "reading_missing", "reading_stale"])
    def test_failopen_unchecked_audit_event(self, cron, role, reason):
        cron.install_cycle_log()
        cron.write_usage_conf("fail_mode=open\n")
        if reason == "read_failed":
            cron.write_usage_reading(outcome="failure", reason="timeout", session_pct=None)
            text = "read_failed:timeout"
        elif reason == "reading_missing":
            cron.remove_usage_reading()
            text = "reading_missing"
        else:
            cron.write_usage_reading(run_epoch=1)
            text = "reading_stale"
        r = self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        assert cron.claude_ran(), "fail-open still runs the cycle"
        records = cron.audit_records("cycle-usage-unchecked")
        assert len(records) == 1, records
        rec = records[0]
        assert rec["role"] == role and rec["project"] == "hos" and rec["reason"] == text
        assert re.fullmatch(rf"{role}-hos-\d{{12}}-\d+", rec["cycle_id"])
        assert rec["fail_mode"] == "open" and rec["settings"] == "valid"
        assert cron.audit_records("cycle-usage-paused") == []
        assert len(_usage_lines(r)) == 1
        # one key per argument (the record is stored with sorted keys, so no order is checked)
        assert {k for k in rec} - {"event", "timestamp"} == {
            "role",
            "project",
            "cycle_id",
            "reason",
            "session_pct",
            "weekly_all_pct",
            "reading_age_s",
            "fail_mode",
            "settings",
        }

    def test_failopen_unchecked_per_cycle(self, cron, role):
        cron.install_cycle_log()
        cron.write_usage_conf("fail_mode=open\n")
        cron.remove_usage_reading()
        self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        time.sleep(1.1)  # record filenames carry a one-second timestamp plus a content hash
        self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        assert len(cron.audit_records("cycle-usage-unchecked")) == 2

    def test_poller_not_installed_is_never_failopen(self, cron, role):
        """fail_mode=open can only come from the conf, and a conf is itself a poller artifact."""
        cron.install_cycle_log()
        cron.remove_usage_reading()
        r = self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        self.assert_paused(cron, r, "poller_not_installed")
        assert cron.audit_records("cycle-usage-unchecked") == []

    def test_ok_run_emits_no_unchecked_event(self, cron, role):
        cron.install_cycle_log()
        self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        assert cron.claude_ran()
        assert cron.audit_records("cycle-usage-unchecked") == []

    def test_unchecked_event_synced_same_cycle(self, cron, role, tmp_path):
        """The record exists when the same cycle's audit sync starts (it is pushed that cycle)."""
        cron.install_cycle_log()
        cron.git_init_repo()
        cron.anchor_ref()  # #2429 S3: the runner's anchor must hold the installed cycle_log
        seen = tmp_path / "sync_saw_records"
        real_git = shutil.which("git", path="/usr/bin:/bin:/usr/local/bin")
        _write_exec(
            cron.bindir / "git",
            "#!/usr/bin/env bash\n"
            'if [[ "$1" == "fetch" && "$*" == *audit-log* ]]; then\n'
            f'  ls -R "{cron.repo}/audit/log" >> "{seen}" 2>/dev/null\n'
            "  exit 1\n"
            "fi\n"
            f'exec "{real_git}" "$@"\n',
        )
        cron.write_usage_conf("fail_mode=open\n")
        cron.remove_usage_reading()
        self.go(cron, role, env={"PYTHONDONTWRITEBYTECODE": "1"})
        assert seen.exists(), "the cycle must reach its audit sync"
        assert "cycle-usage-unchecked" in seen.read_text()

    def test_check_helper_exit_70_pauses_with_check_error(self, cron, role):
        """The real launcher with a helper that exits 70 (the library's own crash code)."""
        cron.write_usage_conf("fail_mode=open\n")
        cron.write_usage_reading()
        launcher = cron.copy_launcher(with_lib=False)
        (launcher.parent / "lib" / "usage_pause.py").write_text(
            "import sys\nprint('usage_pause check: boom', file=sys.stderr)\nsys.exit(70)\n"
        )
        r = self.go(cron, role, launcher=launcher)
        lines = _usage_lines(r)
        assert len(lines) == 1 and lines[0].endswith(
            "[PAUSED-USAGE] check_error (rc=70; fail_mode ignored)"
        ), r.stdout
        assert "usage_pause check: boom" in r.stderr
        assert not cron.claude_ran() and cron.network_calls() == []

    @pytest.mark.parametrize(
        "body,rc",
        [
            ("print('this is not a verdict')", 0),
            (
                "print('USAGE_PAUSE v=2 decision=run class=limit fail_mode=open settings=defaults "
                "session_pct=1 weekly_all_pct=1 reading_age_s=1 reason=x')",
                0,
            ),
            ("import sys; sys.exit(124)", 124),
        ],
        ids=["garbled_stdout", "contradictory_verdict", "exit_124"],
    )
    def test_bad_helper_output_pauses_with_check_error(self, cron, role, body, rc):
        cron.write_usage_conf("fail_mode=open\n")
        cron.write_usage_reading()
        launcher = cron.copy_launcher(with_lib=False)
        (launcher.parent / "lib" / "usage_pause.py").write_text(body + "\n")
        r = self.go(cron, role, launcher=launcher)
        lines = _usage_lines(r)
        assert len(lines) == 1 and lines[0].endswith(
            f"[PAUSED-USAGE] check_error (rc={rc}; fail_mode ignored)"
        ), r.stdout
        assert not cron.claude_ran() and cron.network_calls() == []

    def test_real_launcher_runs_without_timeout_or_gtimeout(self, cron, role, tmp_path):
        """The whole launcher on a PATH with neither timeout nor gtimeout (empty-array path)."""
        pathdir = tmp_path / "notimeout"
        pathdir.mkdir()
        for entry in Path("/usr/bin").iterdir():
            if entry.name not in ("timeout", "gtimeout"):
                (pathdir / entry.name).symlink_to(entry)
        launcher = cron.copy_launcher(with_lib=True, path_pin=str(pathdir))
        assert shutil.which("timeout", path=f"{cron.bindir}:{pathdir}") is None
        r = self.go(cron, role, launcher=launcher)
        lines = _usage_lines(r)
        assert len(lines) == 1 and "[USAGE-OK]" in lines[0], r.stdout + r.stderr
        assert cron.claude_ran()


# ──────────────────── Cycle model from the role agent file (#2359) ────────────────────
class TestCycleModel:
    """The top-level cycle ignores the agent file's `model:` unless the launcher passes it."""

    @pytest.mark.parametrize("role,model", [("worker", "opus"), ("overseer", "sonnet")])
    def test_claude_argv_carries_the_role_agent_files_model(self, cron, role, model):
        cron.install_cycle_log()
        r = cron.run(role=role, env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert cron.claude_ran(), r.stdout + r.stderr
        assert f"argv=--print --permission-mode bypassPermissions --model {model}" in (
            cron.claude_record()
        )
        assert f"model={model} (from .claude/agents/{role}.md)" in r.stdout
        recs = [x for x in cron.audit_records("cycle-model") if x["event"] == "cycle-model"]
        assert recs, "cycle-model audit record missing"
        assert model in json.dumps(recs[-1])

    def test_helper_stderr_noise_on_success_never_reaches_model(self, cron):
        cron.install_cycle_log()
        (cron.repo / "bootstrap" / "lib" / "agent_model.py").write_text(
            "import sys\nprint('WARNING: noisy', file=sys.stderr)\nprint('opus')\n"
        )
        r = cron.run(role="worker", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert cron.claude_ran(), r.stdout + r.stderr
        rec = cron.claude_record()
        assert "--model opus" in rec
        assert "noisy" not in rec

    def test_non_model_helper_output_fails_closed(self, cron):
        cron.install_cycle_log()
        (cron.repo / "bootstrap" / "lib" / "agent_model.py").write_text(
            "print('opus --dangerous-flag')\n"
        )
        r = cron.run(role="worker", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert r.returncode == 78
        assert not cron.claude_ran()
        assert not cron.token_log.exists()
        assert "not a single safe model id" in r.stdout
        recs = cron.audit_records("cycle-model-unresolved")
        assert recs and recs[-1]["reason"]
        assert "--dangerous-flag" not in json.dumps(recs[-1])

    @pytest.mark.parametrize("role", ["worker", "overseer"])
    def test_missing_agent_file_fails_closed(self, cron, role):
        cron.install_cycle_log()
        (cron.repo / ".claude" / "agents" / f"{role}.md").unlink()
        r = cron.run(role=role, env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert r.returncode == 78
        assert not cron.claude_ran()
        assert not cron.token_log.exists(), "fail-closed must precede the token mint"
        assert f".claude/agents/{role}.md" in r.stdout
        assert "unreadable" in r.stdout  # the helper's one-line reason is surfaced
        recs = cron.audit_records("cycle-model-unresolved")
        assert recs and "unreadable" in recs[-1]["reason"]

    @pytest.mark.parametrize("role", ["worker", "overseer"])
    def test_model_less_agent_file_fails_closed(self, cron, role):
        cron.install_cycle_log()
        cron.write_role_agent(role, None)
        r = cron.run(role=role, env_overrides={"HOS_TEST_OPEN_PR_NUMS": "123"})
        assert r.returncode == 78
        assert not cron.claude_ran()
        assert not cron.token_log.exists(), "fail-closed must precede the token mint"
        assert "no top-level model: key" in r.stdout
        recs = cron.audit_records("cycle-model-unresolved")
        assert recs and recs[-1]["reason"]
        assert not [x for x in cron.audit_records("cycle-model") if x["event"] == "cycle-model"]


# ───────────── Overseer second-review phase (#2357 S1b, TD-2357-S1b section 4) ─────────────
_OSR_FAKE_RUNNER = """\
import json, os, sys, time
from pathlib import Path

CTL = Path(__file__).resolve().parents[3] / ".fake_osr"
argv = sys.argv[1:]
with open(CTL / "calls.log", "a") as fh:
    fh.write(" ".join(argv) + "\\n")
if argv[0] == "mark-hold-label":
    rc = CTL / "mark.rc"
    sys.exit(int(rc.read_text()) if rc.exists() else 0)
pr = argv[argv.index("--pr") + 1]
lock = Path(os.environ["HOS_STATE_DIR"]) / "locks" / "hos-cron-overseer-hos.lock"
with open(CTL / "lock_mtimes.log", "a") as fh:
    fh.write("%s %d\\n" % (pr, lock.stat().st_mtime_ns))
spec = json.loads((CTL / ("pr%s.json" % pr)).read_text())
cache_only = "--cache-only" in argv
if not cache_only and spec.get("sleep"):
    time.sleep(spec["sleep"])
if "stdout" in spec:
    sys.stdout.write(spec["stdout"])
else:
    print(json.dumps(spec["cache_only_result"] if cache_only and "cache_only_result" in spec else spec["result"]))
sys.exit(spec.get("rc", 0))
"""

_OSR_EDIT_ISSUE_STUB = """#!/usr/bin/env bash
echo "$*" >> "$(dirname "$0")/../.fake_osr/edit.log"
rc="$(dirname "$0")/../.fake_osr/edit.rc"
[[ -f "$rc" ]] && exit "$(cat "$rc")"
exit 0
"""

_OSR_TIMEOUT_SHIM = """#!/usr/bin/env bash
echo "$*" >> "{log}"
if [[ "$1" == "--kill-after=30" ]]; then
  shift 2
  exec /usr/bin/timeout --kill-after=1 1 "$@"
fi
exec /usr/bin/timeout "$@"
"""

_OSR_HELPER = HOS_CRON.parent / "lib" / "osr_phase.py"
_OSR_H40 = "1" * 40
_OSR_B40 = "3" * 40
_OSR_REASON = {"approve": "ok", "request_changes": "findings", "not-required": "tier-below-medium"}


def _osr_result(repo, pr, verdict="approve", **over):
    recs = f"{repo}/.claudetmp/overseer-authority/second-review/records"
    result = {
        "schema": 1,
        "check": "second-review",
        "pr": pr,
        "head_sha": _OSR_H40,
        "base_sha": _OSR_B40,
        "range": f"{_OSR_B40}..{_OSR_H40}",
        "tier": "MEDIUM",
        "vendors": "agy",
        "verdict": verdict,
        "status": "final",
        "reason": _OSR_REASON.get(verdict, "ok"),
        "reused": False,
        "findings_file": None,
        "record": f"{recs}/pr{pr}-{_OSR_H40[:12]}-agy.json",
        "hold_label_applied": None,
        "pending_count": None,
        "pending_last_reason": None,
    }
    if verdict == "hold":
        result.update(status="hold", reason="binary-unreviewed", hold_label_applied=False)
    if verdict == "pending":
        result.update(
            status=None,
            reason="budget",
            record=None,
            tier=None,
            vendors=None,
            base_sha=None,
            range=None,
        )
    result.update(over)
    return result


def _osr_line(
    pr,
    *,
    head=_OSR_H40,
    base=_OSR_B40,
    tier="MEDIUM",
    vendors="agy",
    verdict="approve",
    reason="ok",
    findings="-",
    reused="false",
    persisted="true",
    count="-",
    last="-",
    label="-",
):
    return (
        f"OSR pr=#{pr} head={head} base={base} tier={tier} vendors={vendors} verdict={verdict} "
        f"reason={reason} findings_file={findings} reused={reused} persisted={persisted} "
        f"count={count} last_reason={last} label={label}"
    )


class TestOverseerSecondReviewPhase:
    """The cron pre-model phase, end to end through the real launcher and the real helper.

    The runner is a fake module in the fake repo (scripted per PR from `.fake_osr/`) so what is
    under test is the launcher: process control, labels, strikes, budget and the prompt block."""

    PRS = "101 102"

    @pytest.fixture
    def osr(self, cron):
        cron.install_cycle_log()
        mod = cron.repo / "scripts" / "automation" / "lib" / "overseer_second_review.py"
        mod.parent.mkdir(parents=True, exist_ok=True)
        mod.write_text(_OSR_FAKE_RUNNER)
        # #2542: the runner is complete only with its CLI too; without it every phase test would
        # be a not-installed test.
        (cron.repo / "scripts" / "automation" / "pr_review_cli.py").write_text("# stub\n")
        # The phase's trusted-checkout test runs the real shared check through the isolated runner.
        untracked = cron.repo / "scripts" / "automation" / "lib" / "untracked_code.py"
        untracked.write_text(
            (
                Path(__file__).parent.parent.parent / "scripts/automation/lib/untracked_code.py"
            ).read_text()
        )
        _write_exec(cron.repo / "bootstrap" / "edit_issue.sh", _OSR_EDIT_ISSUE_STUB)
        cron.git_init_synced_main()
        # #2357 bounce of PR #2456: the cycle's audit-sync commit ran with no git identity on CI
        # (empty GECOS), exit 128. Forbid guessing one so this fails locally too, then give the
        # repo (and its linked audit-sync worktree) an explicit identity.
        gitconfig = cron.home / ".gitconfig"
        with gitconfig.open("a") as fh:
            fh.write("[user]\n\tuseConfigOnly = true\n")
        for key, val in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "-C", str(cron.repo), "config", key, val], check=True)
        self.ctl = cron.repo / ".fake_osr"
        self.ctl.mkdir()
        self.stdin = cron.capture_claude_stdin()
        return cron

    def script(self, pr, result=None, **spec):
        if result is not None:
            spec["result"] = result
        (self.ctl / f"pr{pr}.json").write_text(json.dumps(spec))

    def approve_all(self, cron, prs=None):
        for pr in (prs or self.PRS).split():
            self.script(pr, _osr_result(cron.repo, int(pr)))

    def cycle(self, cron, *, prs=None, labels="", launcher=None, **env):
        overrides = {"HOS_TEST_OPEN_PR_NUMS": prs or self.PRS, **env}
        if labels:
            overrides["HOS_TEST_PR_LABELS"] = labels
        return cron.run(role="overseer", env_overrides=overrides, launcher=launcher)

    def prompt(self):
        return self.stdin.read_text()

    def block(self):
        text = self.prompt()
        header = "[hos-cron overseer second review (#2357)]"
        assert header in text, text
        body = text[text.index(header) :].split("\n---\n", 1)[0]
        return body.splitlines()

    def calls(self):
        path = self.ctl / "calls.log"
        return path.read_text().splitlines() if path.exists() else []

    def edits(self):
        path = self.ctl / "edit.log"
        return path.read_text().splitlines() if path.exists() else []

    def strike(self, cron, pr):
        path = cron.state / "osr-phase" / "hos" / "strikes" / f"pr{pr}.json"
        return json.loads(path.read_text()) if path.exists() else None

    # -- T-CR-01 / 02 / 03 ---------------------------------------------------------------
    def test_t_cr_01_the_block_follows_the_prefilter_and_carries_one_line_per_pr(self, osr):
        self.approve_all(osr)
        r = self.cycle(osr)
        assert r.returncode == 0, r.stdout + r.stderr
        text = self.prompt()
        pre = text.index("[hos-cron pre-filter]")
        sep = text.index("\n---\n", pre) + len("\n---\n")
        assert text[sep:].startswith("[hos-cron overseer second review (#2357)]\n")
        assert self.block() == [
            "[hos-cron overseer second review (#2357)]",
            _osr_line(101),
            _osr_line(102),
        ]
        assert self.calls() == ["run --pr 101", "run --pr 102"]
        assert self.edits() == []
        assert text.index("\n---\n", sep) < text.index("## overseer cron prompt")

    def test_t_cr_02_the_worker_role_runs_no_phase(self, osr):
        r = osr.run(role="worker", env_overrides={"HOS_TEST_OPEN_PR_NUMS": self.PRS})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "hos-cron overseer second review" not in self.prompt()
        assert self.calls() == []

    def test_t_cr_03_an_absent_module_is_not_installed_not_a_silent_skip(self, osr):
        (osr.repo / "scripts" / "automation" / "lib" / "overseer_second_review.py").unlink()
        r = self.cycle(osr)
        assert r.returncode == 0, r.stdout + r.stderr
        assert (
            "WARN: osr phase NOT INSTALLED \u2014 missing "
            "scripts/automation/lib/overseer_second_review.py; 2 actionable PR(s)"
        ) in r.stderr
        not_installed = [
            _osr_line(
                pr,
                head="-",
                base="-",
                tier="-",
                vendors="-",
                verdict="pending",
                reason="not-installed",
                persisted="-",
            )
            for pr in (101, 102)
        ]
        assert self.block()[1:] == not_installed
        assert self.calls() == []
        assert osr.claude_ran()

    # -- T-CR-04: no timeout binary -------------------------------------------------------
    def test_t_cr_04_without_timeout_the_runner_is_never_called(self, osr, tmp_path):
        pathdir = tmp_path / "notimeout"
        pathdir.mkdir()
        for entry in Path("/usr/bin").iterdir():
            if entry.name not in ("timeout", "gtimeout"):
                (pathdir / entry.name).symlink_to(entry)
        launcher = osr.copy_launcher(with_lib=True, path_pin=str(pathdir))
        shutil.copy(_OSR_HELPER, launcher.parent / "lib" / "osr_phase.py")
        self.approve_all(osr)
        r = self.cycle(osr, launcher=launcher)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == []
        assert self.block()[1:] == [
            _osr_line(
                pr,
                head="-",
                base="-",
                tier="-",
                vendors="-",
                verdict="pending",
                reason="runner-unbounded",
                persisted="-",
                count="1",
                last="runner-unbounded",
            )
            for pr in (101, 102)
        ]
        assert osr.claude_ran()

    # -- T-CR-05 / 06 ---------------------------------------------------------------------
    def test_t_cr_05_three_failing_cycles_hold_and_label_the_pr(self, osr):
        self.script(101, rc=1, result=_osr_result(osr.repo, 101))
        for cycle in (1, 2):
            r = self.cycle(osr, prs="101")
            assert r.returncode == 0, r.stdout + r.stderr
            assert self.block()[1] == _osr_line(
                101,
                head="-",
                base="-",
                tier="-",
                vendors="-",
                verdict="pending",
                reason="runner-failed",
                persisted="-",
                count=str(cycle),
                last="runner-failed",
            )
            assert self.edits() == []
        r = self.cycle(osr, prs="101")
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.block()[1] == _osr_line(
            101,
            head="-",
            base="-",
            tier="-",
            vendors="-",
            verdict="hold",
            reason="pending-stuck",
            persisted="false",
            count="3",
            last="runner-failed",
            label="applied",
        )
        assert self.edits() == ["--number 101 --add-label needs-human --app overseer"]
        assert self.strike(osr, 101)["count"] == 3

    def test_t_cr_06_a_runner_past_its_limit_is_killed_and_strikes(self, osr):
        shim_log = osr.home / "timeout.log"
        _write_exec(osr.bindir / "timeout", _OSR_TIMEOUT_SHIM.format(log=shim_log))
        self.script(101, sleep=30, result=_osr_result(osr.repo, 101))
        r = self.cycle(osr, prs="101")
        assert r.returncode == 0, r.stdout + r.stderr
        runner = [ln for ln in shim_log.read_text().splitlines() if "overseer_second_review" in ln]
        assert [_strip_pymod_prefix(ln) for ln in runner] == [
            "--kill-after=30 3000 scripts.automation.lib.overseer_second_review run --pr 101"
        ]
        assert self.block()[1] == _osr_line(
            101,
            head="-",
            base="-",
            tier="-",
            vendors="-",
            verdict="pending",
            reason="runner-failed",
            persisted="-",
            count="1",
            last="runner-failed",
        )
        assert "exited 124" in r.stderr

    # -- T-CR-07 --------------------------------------------------------------------------
    def test_t_cr_07_a_held_pr_is_skipped_and_never_run(self, osr):
        self.approve_all(osr)
        r = self.cycle(osr, labels="needs-human")
        assert r.returncode == 0, r.stdout + r.stderr
        held = _osr_line(
            101,
            head="-",
            base="-",
            tier="-",
            vendors="-",
            verdict="skipped-held",
            reason="held-label",
            persisted="-",
        )
        assert self.block()[1:] == [held, held.replace("#101", "#102")]
        assert self.calls() == [] and self.edits() == []

    # -- T-CR-08 / 09 / 16 ----------------------------------------------------------------
    def test_t_cr_08_a_failed_label_is_rendered_and_audited(self, osr):
        self.script(101, _osr_result(osr.repo, 101, "hold"))
        (self.ctl / "edit.rc").write_text("1")
        r = self.cycle(osr, prs="101")
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.block()[1] == _osr_line(
            101,
            verdict="hold",
            reason="binary-unreviewed",
            persisted="true",
            label="failed",
        )
        assert "could not apply needs-human to PR #101" in r.stderr
        assert osr.audit_records("cycle-osr-hold-label-failed")
        assert not [c for c in self.calls() if c.startswith("mark-hold-label")]

    def test_t_cr_09_mark_hold_label_failure_warns_only_for_a_persisted_hold(self, osr):
        (self.ctl / "mark.rc").write_text("3")
        self.script(101, _osr_result(osr.repo, 101, "hold"))
        r = self.cycle(osr, prs="101")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "osr mark-hold-label for PR #101 exited 3" in r.stderr
        assert osr.audit_records("cycle-osr-mark-hold-failed")
        assert self.block()[1].endswith("label=applied")

    def test_t_cr_09b_a_non_persisted_hold_never_calls_mark_hold_label(self, osr):
        (self.ctl / "mark.rc").write_text("3")
        self.script(101, rc=1, result=_osr_result(osr.repo, 101))
        for _ in range(3):
            r = self.cycle(osr, prs="101")
            assert r.returncode == 0, r.stdout + r.stderr
        assert "mark-hold-label" not in r.stderr
        assert [c for c in self.calls() if c.startswith("mark-hold-label")] == []

    def test_t_cr_16_mark_hold_label_gets_exactly_pr_head_and_applied_true(self, osr):
        self.script(101, _osr_result(osr.repo, 101, "hold"))
        r = self.cycle(osr, prs="101")
        assert r.returncode == 0, r.stdout + r.stderr
        marks = [c for c in self.calls() if c.startswith("mark-hold-label")]
        assert marks == [f"mark-hold-label --pr 101 --head {_OSR_H40} --applied true"]

    # -- T-CR-10 / 15: a broken helper ----------------------------------------------------
    def broken_helper(self, osr, command):
        """A launcher copy whose helper fails or lies on `command` and is otherwise the real one."""
        launcher = osr.copy_launcher(with_lib=True)
        wrapper = (
            "import runpy, sys\n"
            f"REAL = {str(_OSR_HELPER)!r}\n"
            f"if sys.argv[1] == {command!r}:\n"
            + (
                "    print('garbage')\n    sys.exit(0)\n"
                if command == "render"
                else "    sys.exit(1)\n"
            )
            + "sys.argv[0] = REAL\n"
            "runpy.run_path(REAL, run_name='__main__')\n"
        )
        (launcher.parent / "lib" / "osr_phase.py").write_text(wrapper)
        return launcher

    def test_t_cr_10_a_bad_rendered_line_replaces_the_block_and_labels_every_pr(self, osr):
        self.approve_all(osr)
        r = self.cycle(osr, launcher=self.broken_helper(osr, "render"))
        assert r.returncode == 0, r.stdout + r.stderr
        phase_error = [
            _osr_line(
                pr,
                head="-",
                base="-",
                tier="-",
                vendors="-",
                verdict="pending",
                reason="phase-error",
                persisted="-",
            )
            for pr in (101, 102)
        ]
        assert self.block()[1:] == phase_error
        assert sorted(self.edits()) == [
            "--number 101 --add-label needs-human --app overseer",
            "--number 102 --add-label needs-human --app overseer",
        ]
        assert osr.audit_records("cycle-osr-render-failed")
        assert osr.claude_ran()

    def test_t_cr_15_an_aborting_helper_never_stops_the_cycle_and_the_third_abort_labels(self, osr):
        self.approve_all(osr)
        launcher = self.broken_helper(osr, "order")
        line_re = re.compile(
            r"^OSR pr=#[1-9][0-9]{0,6} head=- base=- tier=- vendors=- verdict=pending "
            r"reason=phase-error findings_file=- reused=false persisted=- count=- "
            r"last_reason=- label=-$"
        )
        for cycle in (1, 2, 3):
            r = self.cycle(osr, launcher=launcher)
            assert r.returncode == 0, r.stdout + r.stderr
            assert osr.claude_ran(), "the model must still run after a phase abort"
            osr.claude_log.unlink()
            block = self.block()
            assert block[0] == "[hos-cron overseer second review (#2357)]"
            assert len(block) == 3 and all(line_re.match(ln) for ln in block[1:])
            assert "osr phase aborted" in r.stderr
            if cycle < 3:
                assert self.edits() == []
        assert sorted(self.edits()) == [
            "--number 101 --add-label needs-human --app overseer",
            "--number 102 --add-label needs-human --app overseer",
        ]
        assert (osr.state / "osr-phase" / "hos" / "phase-aborts").read_text().strip() == "3"
        # Same-second cycles write identical records to one file, so count the event, not cycles.
        assert [r["rc"] for r in osr.audit_records("cycle-osr-phase-error")][:1] == [1]
        assert self.calls() == []

    # -- T-CR-11 / 13 / 17 ----------------------------------------------------------------
    def budget_world(self, osr):
        with (osr.home / ".config" / "hos" / "projects.conf").open("a") as fh:
            fh.write("hos_overseer_sr_budget=600\n")
        for pr in (101, 102):
            self.script(
                pr,
                sleep=2,
                result=_osr_result(osr.repo, pr),
                cache_only_result=_osr_result(osr.repo, pr, "pending"),
            )

    def test_t_cr_11_17_budget_spent_after_the_first_review_defers_the_rest_to_the_next_cycle(
        self, osr
    ):
        self.budget_world(osr)
        env = {"SECOND_REVIEW_VENDOR_TIMEOUT": "100"}
        r = self.cycle(osr, **env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == ["run --pr 101", "run --pr 102 --cache-only"]
        assert self.block()[1:] == [
            _osr_line(101),
            _osr_line(
                102,
                head=_OSR_H40,
                base="-",
                tier="-",
                vendors="-",
                verdict="pending",
                reason="budget",
                persisted="-",
            ),
        ]
        deferred = json.loads((osr.state / "osr-phase" / "hos" / "deferred.json").read_text())
        assert deferred["prs"] == [102]
        # Next cycle: the deferred PR goes first and is the one reviewed uncached; the other, now
        # served from its cache, renders its approve in the same cycle (AR6).
        self.script(
            101,
            result=_osr_result(osr.repo, 101),
            cache_only_result=_osr_result(osr.repo, 101, reused=True),
            sleep=2,
        )
        (self.ctl / "calls.log").unlink()
        r = self.cycle(osr, **env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == ["run --pr 102", "run --pr 101 --cache-only"]
        assert self.block()[1:] == [
            _osr_line(101, reused="true"),
            _osr_line(102),
        ]

    def test_t_cr_13_the_lock_is_touched_before_each_runner_call(self, osr):
        self.approve_all(osr)
        for pr in (101, 102):
            self.script(pr, sleep=2, result=_osr_result(osr.repo, pr))
        r = self.cycle(osr)
        assert r.returncode == 0, r.stdout + r.stderr
        seen = [
            int(ln.split()[1]) for ln in (self.ctl / "lock_mtimes.log").read_text().splitlines()
        ]
        assert len(seen) == 2 and seen[1] - seen[0] >= 1_500_000_000

    # -- T-CR-12 / 14 ---------------------------------------------------------------------
    def test_t_cr_12_an_untrusted_checkout_runs_no_review_and_strikes(self, osr):
        self.approve_all(osr)
        validate = osr.repo / "bootstrap" / "validate_setup.sh"
        validate.write_text(validate.read_text() + "# local edit\n")
        r = self.cycle(osr)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == []
        assert self.block()[1:] == [
            _osr_line(
                pr,
                head="-",
                base="-",
                tier="-",
                vendors="-",
                verdict="pending",
                reason="untrusted-checkout",
                persisted="-",
                count="1",
                last="untrusted-checkout",
            )
            for pr in (101, 102)
        ]
        assert "overseer checkout is not trusted (cause=dirty)" in r.stderr
        assert osr.audit_records("cycle-osr-untrusted-checkout")

    @pytest.mark.parametrize(
        "plant", ["scripts/automation/lib/foo.py", "json.py", "bootstrap/x/__init__.py"]
    )
    def test_t_cr_12b_an_untracked_importable_file_is_an_untrusted_checkout(self, osr, plant):
        """#2429 S3: the python subprocesses this phase launches would import it with the token."""
        self.approve_all(osr)
        target = osr.repo / plant
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x = 1\n")
        r = self.cycle(osr)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == []
        assert "(cause=untracked-code detail=untracked-code n=1 first=" in r.stderr
        assert osr.audit_records("cycle-osr-untrusted-checkout")
        assert all("untrusted-checkout" in ln for ln in self.block()[1:])

    @pytest.mark.parametrize("shape", ["nested-repo", "symlink-to-outside", "symlink-to-dot-dir"])
    def test_t_cr_12d_nested_repos_and_untracked_symlinks_are_an_untrusted_checkout(
        self, osr, shape, tmp_path
    ):
        """#2429 S3 security MF-2/MF-3: shapes `git ls-files --others` alone does not show."""
        self.approve_all(osr)
        lib = osr.repo / "scripts" / "oversight"
        lib.mkdir(parents=True, exist_ok=True)
        if shape == "nested-repo":
            (lib / "json").mkdir()
            (lib / "json" / "__init__.py").write_text("x = 1\n")
            subprocess.run(["git", "init", "-q", str(lib / "json")], check=True)
        elif shape == "symlink-to-outside":
            outside = tmp_path / "outside_csv"
            outside.mkdir()
            (lib / "csv").symlink_to(outside, target_is_directory=True)
        else:
            (osr.repo / ".claudetmp").mkdir(exist_ok=True)
            (osr.repo / ".claudetmp" / "pkg").mkdir()
            (lib / "csv").symlink_to("../../.claudetmp/pkg", target_is_directory=True)
        r = self.cycle(osr)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == []
        assert "(cause=untracked-code detail=" in r.stderr
        rec = osr.audit_records("cycle-osr-untrusted-checkout")
        assert rec and rec[-1]["cause"] == "untracked-code", rec

    def test_t_cr_12c_untracked_data_and_dot_directory_code_stay_trusted(self, osr):
        self.approve_all(osr)
        (osr.repo / ".claudetmp").mkdir()
        (osr.repo / ".claudetmp" / "x.py").write_text("x = 1\n")
        r = self.cycle(osr)
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == ["run --pr 101", "run --pr 102"]

    def test_t_cr_14_the_per_pr_limit_is_clamped_to_the_lock_ceiling(self, osr):
        shim_log = osr.home / "timeout.log"
        _write_exec(osr.bindir / "timeout", _OSR_TIMEOUT_SHIM.format(log=shim_log))
        self.script(101, result=_osr_result(osr.repo, 101))
        r = self.cycle(osr, prs="101", SECOND_REVIEW_VENDOR_TIMEOUT="1500")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "clamped to 3300s by the lock ceiling" in r.stderr
        runner = [ln for ln in shim_log.read_text().splitlines() if "overseer_second_review" in ln]
        assert runner and _strip_pymod_prefix(runner[0]).startswith("--kill-after=30 3300 ")

    def test_t_cr_14b_an_unusable_vendor_timeout_is_a_config_error_hold(self, osr):
        self.approve_all(osr)
        r = self.cycle(osr, prs="101", SECOND_REVIEW_VENDOR_TIMEOUT="abc")
        assert r.returncode == 0, r.stdout + r.stderr
        assert self.calls() == []
        assert self.block()[1] == _osr_line(
            101,
            head="-",
            base="-",
            tier="-",
            vendors="-",
            verdict="hold",
            reason="config-error",
            persisted="false",
            label="applied",
        )
        assert self.edits() == ["--number 101 --add-label needs-human --app overseer"]
