"""pr_readiness.py — worker pre-PR deterministic self-assessment gate (#317, #1131).

worker.md step 8.9 runs this immediately before `gh pr create` (never after):
exit 0 = PASS, proceed to open the PR; exit non-zero = do NOT open a PR.

`docs/specs/SPEC-317-worker-pre-pr-gate.md` and
`docs/v0.4.0/TECHNICAL-DESIGN-317-pre-pr-gate.md` specified this module
(REQ-W-01..W-17) on 2026-06-16, but it was never built — worker.md cited a
gate that did not exist (#1131, the "startup-artifact-gap" this issue tracks).
Several artifacts that design assumed have since diverged or were never built:

  * REQ-W-01/02 assumed persisted, head_sha-stamped markers
    (`.claudetmp/oversight/inner-loop-result.json`, `gates-result.json`).
    Neither exists. REQ-W-01 is implemented by actually re-running the
    inner-loop test command (deterministic, no trust placed in an assertion).
    REQ-W-02 reads the real marker `scripts/oversight/gates/run_gates.sh`
    writes: `.claudetmp/oversight/validators/gate-results.json`.
  * REQ-W-03's staleness guard uses the one artifact that actually carries a
    `head_sha` stamp: the committed `signoffs/validators/step{N}/summary.json`
    (falls back to the ephemeral `.claudetmp/oversight/validators/summary.json`,
    existence-only, when the committed copy is absent).
  * REQ-W-05/06 read the markdown sign-off register
    (`.claudetmp/signoffs/step{N}-register.md`) — the artifact the
    oversight-evaluator itself reads for Phase 1 compliance — not the
    committed `.stamp` files (`scripts/oversight/signoff_gate.py`), which
    structurally cannot represent `ESCALATED` (REQ-W-06 has no other source).
  * REQ-W-09 shells out to `scripts/oversight/change_classifier.py
    --domains-only --roles <N/A'd roles>`, the existing independent
    re-derivation tool cited by `contract/OVERSIGHT-CONTRACT.md` §2a condition
    9 for exactly this purpose. Roles with no domain rule (code-review,
    test-unit, test-system, process) cannot be independently verified and are
    silently skipped rather than failed.
  * REQ-W-08 judges the step's latest own report (`step{N}-<ts>.md`, fullmatch)
    through `second_review_logic.effective_verdict` against exactly
    `step{N}-ledger.jsonl` (#2084, ADR-2084 AD-2); it no longer reads the header
    alone.
  * REQ-W-13 globs `.claudetmp/oversight/step{N}-evaluation-*.md` (the path
    `oversight-evaluator.md`'s own output contract documents) — not
    `.claudetmp/signoffs/` as worker.md step 8.5's prose loosely says.
  * REQ-W-17's "claim envelope" alternative is dropped: current worker.md
    step 8.9 already resolves this to session-state.md only, and nothing
    populates a claim envelope with gate-result data.
  * REQ-W-15/16 (the gate is deterministic and non-bypassable) are properties
    of this module's existence and CLI contract, not runtime checks — hence
    only 14 checks execute per run, matching the design doc's "all 14 checks
    run even after a FAIL."

Entry point: `assess_pr_readiness(cid, base_sha, head_sha, step, risk_tier,
*, repo_root=".", ...)` runs every check (continues past a FAIL) and returns
a `ReadinessResult`. `write_session_state()` records the result to
`.claudetmp/session-state.md`; a write failure there is a hard FAIL
(architect binding 3 — session-state.md is the authoritative record).

CLI: python -m scripts.automation.lib.pr_readiness --cid C --base-sha B \
    --head-sha H --step N --risk-tier TIER [--system-test-applicable] \
    [--manifest PATH] [--repo-root PATH] [--no-write-state]
Exit 0 = PASS, 1 = FAIL, 2 = operational error (bad arguments/environment).

Environment: HOS_PR_READINESS_INNER_LOOP_TIMEOUT (integer seconds, 60..7200,
default 1800) caps the REQ-W-01 inner-loop test run (#2660). An unset or empty
value uses the default; any other invalid value fails REQ-W-01 closed.

REQ-W-01 teardown (#2660, #2668): the suite runs in its own session behind a watchdog shim
(_WATCHDOG_SHIM). Cancellation (SIGTERM, KeyboardInterrupt, timeout), SIGKILL of this process,
and a normal exit of the suite all end with the whole test group SIGKILLed, so no background
descendant outlives the run. The shim reports the suite's outcome on a status pipe; REQ-W-01
passes or fails on that line, never on the shim's own exit code. Output is captured into bounded
tails (last 64 KiB per stream). Residuals: the watchdog relies on POSIX pipe EOF semantics and
polls at 0.2 s; on platforms without os.waitid/WNOWAIT the SIGTERM grace is a fixed sleep instead
of an early-exit wait; descendants that deliberately leave the group (setsid) are out of reach of
any group signal.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import importlib.util
import json
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import sleep as _sleep  # by name: tests swap pr_readiness.time for a fake lacking sleep
from typing import IO, Optional, Union

from scripts.automation.lib.gate_compliance import gates_required as _gates_required_flag
from scripts.automation.lib.gate_compliance import load_composite_score, load_gate_results
from scripts.automation.lib.merge_authority import RiskTier

# ---------------------------------------------------------------------------
# Artifact paths (relative to repo_root)
# ---------------------------------------------------------------------------

_INNER_LOOP_TEST_SCRIPT = "scripts/framework/run_tests_inner_loop.sh"
# REQ-W-01 wall-clock cap (#2660): the suite outgrew the old hard-coded 900 s.
_INNER_LOOP_TIMEOUT_ENV = "HOS_PR_READINESS_INNER_LOOP_TIMEOUT"
_INNER_LOOP_TIMEOUT_DEFAULT = 1800
_INNER_LOOP_TIMEOUT_MIN = 60
_INNER_LOOP_TIMEOUT_MAX = 7200
_INNER_LOOP_TERM_GRACE_SECONDS = 10
_INNER_LOOP_DRAIN_SECONDS = 5
_INNER_LOOP_REAP_SECONDS = 5
_INNER_LOOP_POLL_SECONDS = 0.05
_INNER_LOOP_TAIL_BYTES = 64 * 1024
_STATUS_MAX_BYTES = 1024
# Leader wait states: "lost" means waitid says the pid is no longer our child, so ownership of
# its pid (= pgid) is unknown and no group signal may be sent.
_LEADER_EXITED = "exited"
_LEADER_TIMEOUT = "timeout"
_LEADER_LOST = "lost"
# run_tests_inner_loop.sh self-heals these in place before pytest runs (#1414).
# REQ-W-01 must confirm the self-heal result made it into a commit, not just
# that pytest exited 0 — the freshness tests read the post-self-heal working
# tree, so they pass even when the fix is uncommitted (#1500).
_SELF_HEAL_ARTIFACTS = ("SCRIPTS-INDEX.md", ".github/CODEOWNERS")
_SUMMARY_PATH = ".claudetmp/oversight/validators/summary.json"
_RISK_ASSESSMENT_PATH = ".claudetmp/oversight/validators/risk-assessment.md"
_CHANGE_CLASSIFIER_SCRIPT = "scripts/oversight/change_classifier.py"
_SESSION_STATE_PATH = ".claudetmp/session-state.md"
_STEP_MANIFEST_DEFAULT = "contract/step-manifest.yaml"

# Roles change_classifier.py's DOMAIN_RULES can independently verify (#74).
# Any other N/A'd role is not independently checkable and is skipped.
_DOMAIN_CHECKABLE_ROLES = frozenset({"security", "privacy", "ui", "ops", "reliability", "infra"})

_ESCALATED_STATUS = "ESCALATED"
_NA_STATUSES = frozenset({"N/A", "NA"})
_REGISTER_REQUIRED_FIELDS = ("Status", "Agent", "Artifact", "Iterations")

# Doc-currency heuristic (REQ-W-11, best-effort): surfaces whose contract
# changes are expected to carry an accompanying doc update.
_DOC_TRIGGER_GLOBS = (
    re.compile(r"^\.claude/agents/.*\.md$"),
    re.compile(r"^contract/.*\.(md|yaml)$"),
)
_DOC_SATISFYING_GLOB = re.compile(r"^docs/")


def _committed_summary_path(step: Union[str, int]) -> str:
    return f"signoffs/validators/step{step}/summary.json"


def _register_path(step: Union[str, int]) -> str:
    return f".claudetmp/signoffs/step{step}-register.md"


def _human_authorization_path(step: Union[str, int]) -> str:
    return f".claudetmp/oversight/step{step}-human-authorization.md"


def _second_review_pattern(step: Union[str, int]) -> str:
    return f".claudetmp/second-review/step{step}-<YYYYMMDDTHHMMSS>[Z].md"


def _evaluation_glob(step: Union[str, int]) -> str:
    return f".claudetmp/oversight/step{step}-evaluation-*.md"


def _panel_context_path(step: Union[str, int]) -> str:
    return f".claudetmp/oversight/step{step}-panel-context.md"


_OVERSIGHT_DIR = Path(__file__).resolve().parents[2] / "oversight"


def _load_oversight_module(filename: str):
    """Load scripts/oversight/<filename> by file path (not repo_root: that is the
    artifact location, and tests point it at tmp_path). Same by-path pattern as
    second_review_logic._load_validation_logic."""
    name = f"_pr_readiness_{Path(filename).stem}"
    mod = sys.modules.get(name)
    if mod is None:
        path = _OVERSIGHT_DIR / filename
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
        except BaseException:
            sys.modules.pop(name, None)
            raise
    return mod


_SUSPENSION_MANAGER_PATH = (
    Path(__file__).resolve().parents[2] / "oversight" / "suspension_manager.py"
)
_suspension_manager_module = None


def _handoff_path(step: Union[str, int]) -> str:
    return f".claudetmp/oversight/step{step}-handoff.md"


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class CheckResult:
    check_id: str
    passed: bool
    detail: str


_DETAIL_MAX_LINES = 30
_DETAIL_MAX_LINE_CHARS = 1000
_DETAIL_CONTINUATION_INDENT = " " * 6
_DETAIL_FENCE_INDENT = " " * 4


def _escape_char(c: str) -> str:
    if c == "\n" or c.isprintable():
        return c
    if ord(c) < 0x100:
        return f"\\x{ord(c):02x}"
    if ord(c) < 0x10000:
        return f"\\u{ord(c):04x}"
    return f"\\U{ord(c):08x}"


def _escape_bounded(raw: str, limit: int) -> str:
    """Escape `raw` but stop scanning once the escaped text exceeds `limit` characters."""
    pieces: list[str] = []
    size = 0
    for c in raw:
        piece = _escape_char(c)
        pieces.append(piece)
        size += len(piece)
        if size > limit:
            return "".join(pieces)[:limit] + "..."
    return "".join(pieces)


def _bounded_lines(detail: str) -> list[str]:
    """Escaped lines of `detail`, with the line and per-line budgets applied while scanning the RAW
    input, so an unbounded input is never fully escaped or split (CWE-400)."""
    lines: list[str] = []
    pos = 0
    total = len(detail)
    while True:
        end = detail.find("\n", pos)
        if end == -1:
            end = total
        # Escaping never shrinks a character, so 1001 raw chars always overflow the line budget.
        lines.append(
            _escape_bounded(
                detail[pos : min(end, pos + _DETAIL_MAX_LINE_CHARS + 1)], _DETAIL_MAX_LINE_CHARS
            )
        )
        if end >= total:
            return lines
        pos = end + 1
        if len(lines) >= _DETAIL_MAX_LINES:
            lines.append("... (truncated)")
            return lines


def _literal_detail(detail: str) -> str:
    """Render untrusted check output as bounded, literal single-stream text (CWE-117).

    Non-printable characters (terminal escapes, CR, ...) become visible \\xNN escapes; "\n" is the
    only line break kept. Every line after the first is indented, so no line of the detail can
    start at column 0 as a heading or list item. Used for the console; the session-state file
    wraps the same lines in a code fence (_fenced_detail).
    """
    return ("\n" + _DETAIL_CONTINUATION_INDENT).join(_bounded_lines(detail))


def _fenced_detail(detail: str, indent: str) -> list[str]:
    """The escaped, bounded detail as a fenced code block indented by `indent` (CWE-117).

    Inside a fence no renderer sees headings, lists, links, HTML or inline markup. The fence is
    longer than any backtick run in the content, so the content cannot close it.
    """
    lines = _bounded_lines(detail)
    longest = max((len(m) for line in lines for m in re.findall("`+", line)), default=0)
    fence = "`" * max(3, longest + 1)
    return [indent + fence, *(indent + line for line in lines), indent + fence]


@dataclass
class ReadinessResult:
    cid: str
    step: Union[str, int]
    checks: list[CheckResult] = field(default_factory=list)
    session_state_written: bool = False
    session_state_error: Optional[str] = None

    @property
    def checks_passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def passed(self) -> bool:
        # Architect binding 3: a session-state.md write failure is a hard FAIL
        # even when every check passed — it is the authoritative record.
        return self.checks_passed and self.session_state_error is None

    @property
    def failures(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.passed]

    def to_markdown(self, *, timestamp: Optional[str] = None) -> str:
        ts = timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines = [
            "## Pre-PR gate result",
            f"- Timestamp: {ts}",
            f"- cid: {self.cid}",
            f"- Step: {self.step}",
            f"- Result: {'PASS' if self.passed else 'FAIL'}",
        ]
        if self.failures:
            lines.append("- Failing checks:")
            for c in self.failures:
                lines.append(f"  - [{c.check_id}]")
                lines.extend(_fenced_detail(c.detail, _DETAIL_FENCE_INDENT))
        if self.session_state_error:
            lines.append("- session-state write error:")
            lines.extend(_fenced_detail(self.session_state_error, "  "))
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Small IO helpers
# ---------------------------------------------------------------------------


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _read_json(path: Path) -> Optional[dict]:
    text = _read_text(path)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _run(
    cmd: list[str], cwd: Path, timeout: Optional[int] = None
) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _tier_gte(tier: str, floor: str) -> bool:
    """True when `tier` is at or above `floor` in RiskTier order (never hardcoded)."""
    return RiskTier.from_str(tier).value >= RiskTier.from_str(floor).value


# ---------------------------------------------------------------------------
# Register parsing (markdown sign-off register — REQ-W-05/06/09/12)
# ---------------------------------------------------------------------------

_ENTRY_HEADER_RE = re.compile(r"^##\s+(?P<role>[^|#]+?)\s*(?:\|.*)?$")


def _parse_register(text: str) -> list[dict]:
    """Parse `.claudetmp/signoffs/step{N}-register.md` into ordered entries.

    Each entry: {"role": str, "fields": {field_name: value}}. Entries appear
    in file order; a role may have multiple entries (one per iteration/file
    group) — callers that want "current state" take the last matching entry.
    """
    entries: list[dict] = []
    current: Optional[dict] = None
    for line in text.splitlines():
        m = _ENTRY_HEADER_RE.match(line)
        if m:
            if current is not None:
                entries.append(current)
            current = {"role": m.group("role").strip(), "fields": {}}
            continue
        if current is None:
            continue
        stripped = line.strip()
        if not stripped or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        current["fields"][key.strip()] = value.strip()
    if current is not None:
        entries.append(current)
    return entries


def _latest_entry_by_role(entries: list[dict], role: str) -> Optional[dict]:
    for entry in reversed(entries):
        if entry["role"].lower() == role.lower():
            return entry
    return None


def _latest_entries_by_role(entries: list[dict]) -> dict[str, dict]:
    """Reduce `entries` to the latest occurrence per role (lowercased key).

    A later register entry for the same role supersedes an earlier one (e.g.
    an early N/A or ESCALATED entry that a subsequent entry resolved) — checks
    that scan the register for a role's *current* state must use this instead
    of iterating over every historical entry (#1197 panel finding, tier2).
    """
    latest: dict[str, dict] = {}
    for entry in entries:
        latest[entry["role"].lower()] = entry
    return latest


def _parse_required_signoffs(manifest_path: Path, step: Union[str, int]) -> list[str]:
    """Extract `required_signoffs: [a, b, c]` for `step` from step-manifest.yaml.

    Hand-rolled line scan (stdlib only), mirroring gate_compliance.gates_required's
    approach for the same file. Returns [] if the manifest, the step, or the
    field is absent.
    """
    text = _read_text(manifest_path)
    if text is None:
        return []
    step_str = str(step)
    in_steps = False
    in_target_step = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("steps:"):
            in_steps = True
            continue
        if not in_steps:
            continue
        if line and not line[0].isspace() and ":" in line and not stripped.startswith("-"):
            in_steps = False
            in_target_step = False
            continue
        if stripped.startswith("- id:"):
            id_val = stripped[len("- id:") :].strip().strip("\"'")
            in_target_step = id_val == step_str
            continue
        if in_target_step and stripped.startswith("id:"):
            id_val = stripped[len("id:") :].strip().strip("\"'")
            in_target_step = id_val == step_str
            continue
        if in_target_step and stripped.startswith("required_signoffs:"):
            raw = stripped[len("required_signoffs:") :].strip()
            raw = raw.strip("[]")
            if not raw:
                return []
            return [r.strip() for r in raw.split(",") if r.strip()]
    return []


# ---------------------------------------------------------------------------
# Individual checks (REQ-W-01..W-14) — every check always runs
# ---------------------------------------------------------------------------


# Watchdog shim (#2668). The suite's session/group leader is this fixed shim, not bash: it starts
# the real command in the same group, then reports the outcome and SIGKILLs the whole group, on
# every path: the command exited (`exit <code>` / `signal <n>` on the status pipe), the read end
# of the parent-death pipe reached EOF (readiness died, even by SIGKILL), or the shim itself
# failed (`error <message>`, also written to stderr). Killing the group each time means no
# background descendant outlives the run, and stdout/stderr reach EOF even if one held them. The
# shim is alive until that final kill, so the pgid cannot be recycled while it watches; the parent
# judges REQ-W-01 from the status line, never from the shim's (always SIGKILL) exit code. SIGTERM
# is caught (not ignored: an ignored disposition would be inherited by the command) so a group
# SIGTERM reaches the command and the shim then reports and kills the rest. argv: <parent-death
# fd> <status fd> <command...>; no user data is interpolated into the code. The parent launches
# it with SIGINT/SIGTERM blocked (fork/exec inherits the mask), so the shim's first act is to
# clear the mask for itself and everything it spawns. poll(), not select(): select() rejects fds
# >= 1024. The command does not inherit either fd (close_fds).
_WATCHDOG_SHIM = """
import os, select, signal, subprocess, sys
status = -1
line = "error supervisor did not start"
try:
    signal.signal(signal.SIGTERM, lambda *_: None)
    signal.pthread_sigmask(signal.SIG_SETMASK, set())
    pfd = int(sys.argv[1])
    status = int(sys.argv[2])
    child = subprocess.Popen(sys.argv[3:])
    poller = select.poll()
    poller.register(pfd, select.POLLIN)
    while True:
        rc = child.poll()
        if rc is not None:
            line = "exit %d" % rc if rc >= 0 else "signal %d" % -rc
            break
        if poller.poll(200) and not os.read(pfd, 1):
            line = "error parent exited"
            break
except BaseException as exc:
    line = "error " + ascii(exc)[:200]
    try:
        sys.stderr.write("watchdog shim: " + line + "\\n")
        sys.stderr.flush()
    except BaseException:
        pass
try:
    os.write(status, (line + "\\n").encode("ascii"))
    os.close(status)
except BaseException:
    pass
os.killpg(0, signal.SIGKILL)
"""


def _inner_loop_timeout() -> Union[int, str]:
    """The REQ-W-01 cap in seconds, or an error message when the env value is invalid."""
    raw = os.environ.get(_INNER_LOOP_TIMEOUT_ENV)
    if raw is None or raw == "":
        return _INNER_LOOP_TIMEOUT_DEFAULT
    # The length guard keeps int() under Python's int-string digit limit for absurd values.
    if len(raw) <= len(str(_INNER_LOOP_TIMEOUT_MAX)) and re.fullmatch(r"[0-9]+", raw):
        value = int(raw)
        if _INNER_LOOP_TIMEOUT_MIN <= value <= _INNER_LOOP_TIMEOUT_MAX:
            return value
    shown = "".join(c for c in raw[:32] if c.isprintable())
    return (
        f"{_INNER_LOOP_TIMEOUT_ENV} must be an integer number of seconds between "
        f"{_INNER_LOOP_TIMEOUT_MIN} and {_INNER_LOOP_TIMEOUT_MAX} (got {shown!r})"
    )


def _kill_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _leader_lost(pid: int) -> bool:
    """True if `pid` is no longer our child (reaped elsewhere): its pid, and so the pgid, may be
    recycled, and no group signal may be sent."""
    flags = getattr(os, "WNOWAIT", None)
    if not hasattr(os, "waitid") or flags is None:
        return False
    try:
        os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | flags)
    except ChildProcessError:
        return True
    return False


def _wait_exited_unreaped(pid: int, grace: float) -> str:
    """Wait up to `grace` s for child `pid` to exit WITHOUT reaping it.

    The leader stays an unreaped zombie so its pid, which is also the process-group id, cannot be
    recycled before the final group SIGKILL (a reaped pgid could be reused by an unrelated group).
    Returns "exited" once the child has exited and is still ours to signal, "timeout" if `grace`
    elapsed, or "lost" if it is no longer our child (never treated as exited: ownership of the
    pgid is then unknown). Without os.waitid/WNOWAIT (non-Linux) this returns "timeout"
    immediately; callers do the plain bounded-wait fallback.
    """
    flags = getattr(os, "WNOWAIT", None)
    if not hasattr(os, "waitid") or flags is None:
        return _LEADER_TIMEOUT
    deadline = None
    while True:
        try:
            if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | flags) is not None:
                return _LEADER_EXITED
        except ChildProcessError:
            return _LEADER_LOST
        now = time.monotonic()
        if deadline is None:
            deadline = now + grace
        if now >= deadline:
            return _LEADER_TIMEOUT
        _sleep(_INNER_LOOP_POLL_SECONDS)


def _wait_leader(proc: "subprocess.Popen[bytes]", timeout: float) -> str:
    """Wait for the group leader (the shim): "exited", "timeout" or "lost" (see
    _wait_exited_unreaped).

    Where possible the leader is left unreaped, so its pgid cannot be recycled before any final
    group signal; without WNOWAIT the plain wait reaps it (and the shim has already killed the
    group by then).
    """
    if hasattr(os, "waitid") and getattr(os, "WNOWAIT", None) is not None:
        return _wait_exited_unreaped(proc.pid, timeout)
    try:
        proc.wait(timeout=timeout)
        return _LEADER_EXITED
    except subprocess.TimeoutExpired:
        return _LEADER_TIMEOUT


def _terminate_group(proc: "subprocess.Popen[bytes]") -> None:
    """SIGTERM the child's process group, wait a bounded grace, then SIGKILL it and reap.

    No group signal is ever sent once the leader has been reaped (`proc.returncode` set, whether
    here or by communicate()'s internal wait): a reaped pgid may already belong to an unrelated
    group. The early return can leave descendants running when an interrupt arrives after the
    reap (accepted trade-off against PGID reuse). On the WNOWAIT path the leader stays an unreaped
    zombie until after the final SIGKILL. Without WNOWAIT the grace is a plain bounded sleep (the
    leader cannot be observed without being reaped), and the reap likewise happens only after the
    SIGKILL.
    """
    if proc.returncode is not None or _leader_lost(proc.pid):
        return
    _kill_group(proc.pid, signal.SIGTERM)
    lost = False
    try:
        if hasattr(os, "waitid") and getattr(os, "WNOWAIT", None) is not None:
            lost = _wait_exited_unreaped(proc.pid, _INNER_LOOP_TERM_GRACE_SECONDS) == _LEADER_LOST
        else:
            _sleep(_INNER_LOOP_TERM_GRACE_SECONDS)
    finally:
        if not lost:
            _kill_group(proc.pid, signal.SIGKILL)
        try:
            proc.wait(timeout=_INNER_LOOP_REAP_SECONDS)
        except subprocess.TimeoutExpired:
            pass


@contextlib.contextmanager
def _signals_blocked():
    """Block SIGTERM/SIGINT (main thread, where supported); blocked signals are delivered when the
    old mask is restored on exit, i.e. only after the guarded section has completed."""
    old_mask = None
    if hasattr(signal, "pthread_sigmask") and threading.current_thread() is threading.main_thread():
        old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
    try:
        yield
    finally:
        if old_mask is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)


def _terminate_group_masked(proc: "subprocess.Popen[bytes]") -> None:
    """_terminate_group with SIGTERM/SIGINT blocked so a second signal cannot abort the teardown
    before the group SIGKILL. A signal that was held back is raised when the mask is restored; the
    caller's finally blocks (pipe/fd closes, handler restore) still run when it does."""
    with _signals_blocked():
        _terminate_group(proc)


def _raise_on_sigterm(signum: int, frame: object) -> None:
    raise SystemExit(128 + signum)


def _close_fd(fd: Optional[int]) -> None:
    """Close an fd, tolerating an already-closed one; callers drop their reference first."""
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def _close_pipe(pipe: object) -> None:
    close = getattr(pipe, "close", None)
    if close is not None:
        try:
            close()
        except OSError:
            pass


class _Drain:
    """Drains a child's stdout and stderr completely, keeping only a bounded tail of each.

    One reader thread per stream polls its fd so it can be told to stop; the fds are only closed
    by the caller after finish(), never while a reader is mid-read.
    """

    def __init__(self, proc: "subprocess.Popen[bytes]") -> None:
        self._stop = threading.Event()
        self._tails = (bytearray(), bytearray())
        self._threads = [
            threading.Thread(target=self._pump, args=(pipe, tail), daemon=True)
            for pipe, tail in zip((proc.stdout, proc.stderr), self._tails)
            if pipe is not None
        ]
        for thread in self._threads:
            thread.start()

    def _pump(self, pipe: IO[bytes], tail: bytearray) -> None:
        fd = pipe.fileno()
        poller = select.poll()
        poller.register(fd, select.POLLIN)
        try:
            while not self._stop.is_set():
                if not poller.poll(100):
                    continue
                chunk = os.read(fd, 65536)
                if not chunk:
                    return
                tail += chunk
                if len(tail) > _INNER_LOOP_TAIL_BYTES:
                    del tail[: len(tail) - _INNER_LOOP_TAIL_BYTES]
        except OSError:
            return

    def finish(self) -> tuple[str, str]:
        """Join the readers (bounded), stop any straggler, and return (stdout, stderr) tails."""
        for thread in self._threads:
            thread.join(timeout=_INNER_LOOP_DRAIN_SECONDS)
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=1)
        return tuple(bytes(t).decode("utf-8", "replace") for t in self._tails)  # type: ignore[return-value]


def _read_status(fd: int) -> str:
    """The single status record the shim wrote ("" unless exactly one newline-terminated line
    followed by EOF, within the size cap). The shim writes one line, then kills the group, so any
    extra line, overflow or partial tail means something else wrote to the pipe: fail closed. A
    bounded, non-blocking read done after the shim is gone: it can neither block nor grow."""
    os.set_blocking(fd, False)
    data = b""
    try:
        while len(data) <= _STATUS_MAX_BYTES:
            chunk = os.read(fd, _STATUS_MAX_BYTES + 1 - len(data))
            if not chunk:
                break  # EOF
            data += chunk
        else:
            return ""  # more than the cap
    except OSError:  # includes BlockingIOError: the write end is still open, so no EOF
        return ""
    text = data.decode("ascii", "replace")
    if text.count("\n") != 1 or not text.endswith("\n"):
        return ""
    return text[:-1]


_STATUS_EXIT_RE = re.compile(r"exit (0|[1-9][0-9]{0,2})")
# Only `exit 0` may pass: a signal number is 1..64, never 0.
_STATUS_SIGNAL_RE = re.compile(r"signal ([1-9][0-9]?)")


def _inner_loop_outcome(status: str) -> Union[int, str]:
    """The suite's exit code (negative for a signal death) from the shim's status line, or an
    error message when the line reports a shim failure or is missing/unparseable (fail closed)."""
    if m := _STATUS_EXIT_RE.fullmatch(status):
        return int(m.group(1))
    if (m := _STATUS_SIGNAL_RE.fullmatch(status)) and int(m.group(1)) <= 64:
        return -int(m.group(1))
    shown = "".join(c for c in status[:200] if c.isprintable())
    if status.startswith("error "):
        return f"inner-loop test run failed to start (supervisor error): {shown[6:]}"
    return f"inner-loop test status missing or unparseable (got {shown!r})"


def _tail15(*streams: Optional[str]) -> str:
    return "\n".join("".join(s or "" for s in streams).splitlines()[-15:])


def _check_inner_loop_tests(repo_root: Path) -> CheckResult:
    script = repo_root / _INNER_LOOP_TEST_SCRIPT
    if not script.exists():
        return CheckResult("REQ-W-01", False, f"missing {_INNER_LOOP_TEST_SCRIPT}")
    cap = _inner_loop_timeout()
    if isinstance(cap, str):
        return CheckResult("REQ-W-01", False, cap)
    started = time.monotonic()
    on_main = threading.current_thread() is threading.main_thread()
    # The suite runs in its own session, so a group-wide signal aimed at this process (GNU
    # timeout without --foreground, a supervisor) no longer reaches it. SIGTERM is turned into
    # SystemExit so the teardown below runs; the handler is installed BEFORE the launch so no
    # window exists where a SIGTERM could orphan the group. SIGKILL of this process cannot be
    # handled: the watchdog shim sees the pipe close and kills the group (Linux/POSIX; the
    # residual is a SIGKILL landing inside Popen itself, which the watchdog also covers once this
    # process is gone). Signal handlers can only be set from the main thread.
    previous = None
    proc: "Optional[subprocess.Popen[bytes]]" = None
    drain: Optional[_Drain] = None
    watch_r: Optional[int] = None
    watch_w: Optional[int] = None
    status_r: Optional[int] = None
    status_w: Optional[int] = None
    finished = False
    try:
        if on_main:
            previous = signal.signal(signal.SIGTERM, _raise_on_sigterm)
        # Signals are held back from here until every fd is accounted for, so a SIGTERM/SIGINT
        # cannot land between Popen returning and `proc` being set, nor between an fd close and
        # its bookkeeping (each fd is closed exactly once). A held signal is raised on leaving the
        # block, with `proc` set, and the finally below tears the group down.
        with _signals_blocked():
            # os.pipe fds are non-inheritable: only the shim gets watch_r and status_w (pass_fds).
            try:
                watch_r, watch_w = os.pipe()
                status_r, status_w = os.pipe()
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        _WATCHDOG_SHIM,
                        str(watch_r),
                        str(status_w),
                        "bash",
                        str(script),
                    ],
                    cwd=repo_root,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                    pass_fds=(watch_r, status_w),
                )
            except OSError as exc:
                return CheckResult(
                    "REQ-W-01",
                    False,
                    f"inner-loop test run failed to start: {type(exc).__name__}: {exc}",
                )
            read_end, watch_r = watch_r, None
            write_end, status_w = status_w, None
            _close_fd(read_end)
            _close_fd(write_end)
            drain = _Drain(proc)
        leader = _wait_leader(proc, cap)
        if leader == _LEADER_LOST:
            # Not our child any more: its pid/pgid may belong to someone else, so signal nothing.
            finished = True
            out, err = drain.finish()
            return CheckResult(
                "REQ-W-01",
                False,
                "inner-loop test run: lost track of the suite leader (it is no longer our child); "
                f"its process group was not signalled\n{_tail15(out, err)}",
            )
        if leader == _LEADER_TIMEOUT:
            elapsed = int(time.monotonic() - started)
            _terminate_group_masked(proc)
            finished = True
            out, err = drain.finish()
            return CheckResult(
                "REQ-W-01",
                False,
                f"inner-loop tests timed out after {elapsed}s (cap {cap}s; raise "
                f"{_INNER_LOOP_TIMEOUT_ENV} if the suite has outgrown it)\n{_tail15(out, err)}",
            )
        # Normally the shim has reported and SIGKILLed the group already (a no-op repeat here). If
        # it died abnormally (OOM, external SIGKILL) this is what stops the suite. Safe: the
        # leader is still an unreaped zombie on the WNOWAIT path, so the pgid is held; never
        # signal once it has been reaped.
        if proc.returncode is None:
            _kill_group(proc.pid, signal.SIGKILL)
        out, err = drain.finish()
        outcome = _inner_loop_outcome(_read_status(status_r))
        proc.wait(timeout=_INNER_LOOP_REAP_SECONDS)
        finished = True
    finally:
        try:
            # Interrupted (KeyboardInterrupt, or SystemExit from the SIGTERM handler): never
            # leave the test group running.
            if proc is not None and not finished:
                _terminate_group_masked(proc)
        finally:
            try:
                try:
                    if drain is not None:
                        drain.finish()
                finally:
                    if proc is not None:
                        _close_pipe(proc.stdout)
                        _close_pipe(proc.stderr)
                    for fd in (watch_r, watch_w, status_r, status_w):
                        _close_fd(fd)
            finally:
                if on_main:
                    # previous is None when the old handler was installed from C.
                    signal.signal(
                        signal.SIGTERM,
                        previous if previous is not None else signal.SIG_DFL,
                    )
    if isinstance(outcome, str):
        return CheckResult("REQ-W-01", False, f"{outcome}\n{_tail15(out, err)}")
    if outcome != 0:
        return CheckResult(
            "REQ-W-01", False, f"inner-loop tests exited {outcome}\n{_tail15(out, err)}"
        )
    stale = _uncommitted_self_heal_artifacts(repo_root)
    if stale:
        return CheckResult(
            "REQ-W-01",
            False,
            f"self-heal regenerated {stale} but the change is uncommitted — commit it before opening the PR",
        )
    return CheckResult("REQ-W-01", True, "inner-loop tests exit 0")


def _uncommitted_self_heal_artifacts(repo_root: Path) -> Optional[str]:
    existing = [p for p in _SELF_HEAL_ARTIFACTS if (repo_root / p).exists()]
    if not existing:
        return None
    result = _run(["git", "diff", "--name-only", "--", *existing], cwd=repo_root)
    if result is None or result.returncode != 0:
        return None
    dirty = [line for line in result.stdout.splitlines() if line.strip()]
    return ", ".join(dirty) if dirty else None


def _check_gates(repo_root: Path, manifest_path: Path, step: Union[str, int]) -> CheckResult:
    required = _gates_required_flag(manifest_path, step)
    results = load_gate_results(repo_root)
    if required and not results:
        return CheckResult("REQ-W-02", False, "gates_required=true but gate-results.json is absent")
    failed = [r for r in results if r.get("exit_code", 0) != 0 and not r.get("suspended", False)]
    if failed:
        names = ", ".join(str(r.get("gate", "<unknown>")) for r in failed)
        return CheckResult("REQ-W-02", False, f"gate(s) failed: {names}")
    return CheckResult(
        "REQ-W-02", True, "gates pass" if results else "no gates required for this step"
    )


def _check_validators_current(repo_root: Path, step: Union[str, int], head_sha: str) -> CheckResult:
    committed = _read_json(repo_root / _committed_summary_path(step))
    if committed is not None:
        composite = committed.get("composite_score")
        stamped_head = committed.get("head_sha")
        if composite is None:
            return CheckResult(
                "REQ-W-03", False, f"{_committed_summary_path(step)} missing composite_score"
            )
        if stamped_head != head_sha:
            return CheckResult(
                "REQ-W-03",
                False,
                f"{_committed_summary_path(step)} head_sha={stamped_head!r} != current head {head_sha!r} — stale",
            )
        return CheckResult(
            "REQ-W-03", True, f"validators current (head_sha matches, score={composite})"
        )

    composite = load_composite_score(repo_root)
    if composite is None:
        return CheckResult(
            "REQ-W-03",
            False,
            f"neither {_committed_summary_path(step)} nor {_SUMMARY_PATH} has a composite_score",
        )
    return CheckResult(
        "REQ-W-03",
        True,
        f"validators ran (score={composite}); no committed summary yet to stamp-check head_sha",
    )


def _check_risk_assessment_scope(repo_root: Path, base_sha: str, head_sha: str) -> CheckResult:
    text = _read_text(repo_root / _RISK_ASSESSMENT_PATH)
    if text is None:
        return CheckResult("REQ-W-04", False, f"missing {_RISK_ASSESSMENT_PATH}")
    fields = {}
    for line in text.splitlines()[:20]:
        stripped = line.strip()
        if ":" in stripped:
            key, _, value = stripped.partition(":")
            fields[key.strip()] = value.strip()
    doc_base, doc_head = fields.get("base_sha"), fields.get("head_sha")
    if doc_base != base_sha or doc_head != head_sha:
        return CheckResult(
            "REQ-W-04",
            False,
            f"risk-assessment.md scoped to base_sha={doc_base!r} head_sha={doc_head!r}, "
            f"expected {base_sha!r}/{head_sha!r}",
        )
    return CheckResult("REQ-W-04", True, "risk-assessment.md scoped to current commit range")


def _load_register(repo_root: Path, step: Union[str, int]) -> tuple[Optional[str], list[dict]]:
    text = _read_text(repo_root / _register_path(step))
    if text is None:
        return None, []
    return text, _parse_register(text)


# Status values §3 of the contract defines as valid register entries.
# ESCALATED is included here — an ESCALATED-without-resolution entry is a
# distinct compliance gap caught by REQ-W-06, not by this presence check.
_SIGNOFF_VALID_STATUSES = frozenset({"APPROVED", "CONDITIONAL", "ESCALATED"} | _NA_STATUSES)


def _check_signoffs_present(
    entries: list[dict], register_present: bool, required_roles: list[str]
) -> CheckResult:
    if not register_present:
        return CheckResult("REQ-W-05", False, "sign-off register is missing")
    if not required_roles:
        return CheckResult("REQ-W-05", True, "no required_signoffs configured for this step")
    missing = []
    for role in required_roles:
        entry = _latest_entry_by_role(entries, role)
        if entry is None:
            missing.append(f"{role}: no entry")
            continue
        absent_fields = [f for f in _REGISTER_REQUIRED_FIELDS if not entry["fields"].get(f)]
        if absent_fields:
            missing.append(f"{role}: missing field(s) {', '.join(absent_fields)}")
            continue
        status = entry["fields"].get("Status", "").strip().upper()
        if status not in _SIGNOFF_VALID_STATUSES:
            missing.append(f"{role}: Status={status!r} is not an approving value")
    if missing:
        return CheckResult("REQ-W-05", False, "; ".join(missing))
    return CheckResult(
        "REQ-W-05", True, f"all {len(required_roles)} required role(s) present with required fields"
    )


def _check_no_unresolved_escalations(entries: list[dict], register_present: bool) -> CheckResult:
    if not register_present:
        return CheckResult("REQ-W-06", False, "sign-off register is missing")
    unresolved = []
    for entry in _latest_entries_by_role(entries).values():
        status = entry["fields"].get("Status", "").strip().upper()
        if status == _ESCALATED_STATUS and not entry["fields"].get("Human_resolution", "").strip():
            unresolved.append(entry["role"])
    if unresolved:
        return CheckResult(
            "REQ-W-06",
            False,
            f"ESCALATED without Human_resolution: {', '.join(sorted(unresolved))}",
        )
    return CheckResult("REQ-W-06", True, "no unresolved ESCALATED entries")


def _check_critical_human_authorization(
    repo_root: Path, step: Union[str, int], risk_tier: str
) -> CheckResult:
    if not _tier_gte(risk_tier, "CRITICAL"):
        return CheckResult("REQ-W-07", True, f"tier {risk_tier} below CRITICAL — not required")
    text = _read_text(repo_root / _human_authorization_path(step))
    if text is None or not text.strip():
        return CheckResult("REQ-W-07", False, f"missing/empty {_human_authorization_path(step)}")
    return CheckResult("REQ-W-07", True, "human-authorization file present")


_SECOND_REVIEW_PASSING = frozenset({"approve"})


def _check_second_review(repo_root: Path, step: Union[str, int], risk_tier: str) -> CheckResult:
    if not _tier_gte(risk_tier, "MEDIUM"):
        return CheckResult("REQ-W-08", True, f"tier {risk_tier} below MEDIUM — not required")
    try:
        srl = _load_oversight_module("second_review_logic.py")
    except Exception as exc:
        return CheckResult(
            "REQ-W-08",
            False,
            f"cannot load second_review_logic ({type(exc).__name__}) — failing closed",
        )
    # validation_logic is loaded explicitly, before any read, so a module-load failure
    # (ImportError, SyntaxError, a missing file) is never reported as a report that is
    # unreadable (#2502).
    try:
        vl = srl._load_validation_logic()
    except Exception as exc:
        return CheckResult(
            "REQ-W-08",
            False,
            f"cannot load validation_logic ({type(exc).__name__}) — failing closed",
        )
    # CWE-59/CWE-367 (#2502): walk .claudetmp/second-review with O_NOFOLLOW on every
    # component and hold the final directory fd; the listing, report and ledger are all
    # read through it, so a later swap of the directory cannot redirect them. Error text
    # names components and files only, never contents.
    try:
        dir_fd = vl.open_dir_nofollow(str(repo_root), (".claudetmp", "second-review"))
    except FileNotFoundError:
        return CheckResult(
            "REQ-W-08", False, f"no second-review file matching {_second_review_pattern(step)}"
        )
    except OSError as exc:
        detail = (
            str(exc)
            if isinstance(exc, vl.UnsafeReadError)
            else f"unreadable ({type(exc).__name__})"
        )
        return CheckResult("REQ-W-08", False, f"second-review directory {detail} — failing closed")
    try:
        return _second_review_verdict(srl, dir_fd, step)
    finally:
        os.close(dir_fd)


def _second_review_verdict(srl, dir_fd: int, step: Union[str, int]) -> CheckResult:
    """REQ-W-08 body, reading only through the held `dir_fd` (see _check_second_review)."""
    # fullmatch over a listing, not glob: `step1657` must not match `step1657-r4-…`,
    # and a step id with glob metacharacters must not widen the match (#2084).
    name_re = re.compile(rf"step{re.escape(str(step))}-\d{{8}}T\d{{6}}Z?\.md")
    try:
        matches = sorted(n for n in os.listdir(dir_fd) if name_re.fullmatch(n))
    except OSError as exc:
        return CheckResult(
            "REQ-W-08",
            False,
            f"second-review directory unreadable ({type(exc).__name__}) — failing closed",
        )
    if not matches:
        return CheckResult(
            "REQ-W-08", False, f"no second-review file matching {_second_review_pattern(step)}"
        )
    latest = matches[-1]
    ledger_name = f"step{step}-ledger.jsonl"
    # Safe-read: refuses a symlink, FIFO or other non-regular file and anything over the
    # size cap. UnicodeDecodeError is not an OSError, so it is named here too (that is
    # why this is not _read_text).
    try:
        text = srl.read_report_text(latest, dir_fd=dir_fd)
    except (OSError, UnicodeDecodeError) as exc:
        if getattr(exc, "errno", None) == errno.ELOOP:
            return CheckResult(
                "REQ-W-08",
                False,
                f"{latest} is a symlink — refusing to follow it, failing closed",
            )
        return CheckResult(
            "REQ-W-08", False, f"{latest} unreadable ({type(exc).__name__}) — failing closed"
        )
    try:
        resolved = srl.load_resolved(ledger_name, dir_fd=dir_fd)
    except Exception as exc:
        if getattr(exc, "errno", None) == errno.ELOOP:
            return CheckResult(
                "REQ-W-08",
                False,
                f"{ledger_name} is a symlink — refusing to follow it, failing closed",
            )
        return CheckResult(
            "REQ-W-08",
            False,
            f"{latest}: ledger {ledger_name} unreadable ({type(exc).__name__}) — failing closed",
        )
    try:
        res = srl.effective_verdict(text, resolved)
        malformed = None if isinstance(res, dict) and isinstance(res.get("verdict"), str) else ""
    except Exception as exc:
        res, malformed = None, type(exc).__name__
    if malformed is not None:
        return CheckResult(
            "REQ-W-08",
            False,
            f"{latest}: effective_verdict returned no verdict "
            f"({malformed or 'malformed'}) — failing closed",
        )
    verdict = res["verdict"]
    header = res.get("header_verdict")
    reason = res.get("reason")
    # Allowlist, not a blacklist (#1197): only "approve" passes; error, skipped,
    # unparseable, pending, request_changes and anything unknown FAIL. The verdict
    # is the ledger-aware recompute (#2084), not the frozen header.
    if verdict not in _SECOND_REVIEW_PASSING:
        return CheckResult(
            "REQ-W-08",
            False,
            f"{latest} header={header!r} effective={verdict} reason={reason} "
            f"new_blocking=[{_render_new_blocking(res.get('new_blocking'))}] "
            "— not an approving verdict",
        )
    return CheckResult(
        "REQ-W-08",
        True,
        f"{latest} header={header!r} effective=approve reason={reason} "
        f"dispositioned={len(res.get('dispositioned') or [])} "
        f"nonblocking={res.get('nonblocking_count')} resolved={len(resolved)}",
    )


def _render_new_blocking(entries: object, limit: int = 10) -> str:
    """Compact, log-safe rendering of effective_verdict's new_blocking entries.
    Never includes a finding's summary text: it is reviewer-controlled (CWE-117)
    and the session-state file is a log."""
    items = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        if e.get("fp8"):
            items.append(f"{e.get('vendor')}:{e['fp8']}:{e.get('severity')}")
        else:
            summary = e.get("summary")
            if not (isinstance(summary, str) and summary.startswith("synthetic:")):
                summary = "<no-fingerprint>"
            items.append(f"{e.get('vendor')}:{summary}")
    shown = ", ".join(items[:limit])
    return shown + (f", +{len(items) - limit} more" if len(items) > limit else "")


def _check_na_domains(
    repo_root: Path, entries: list[dict], base_sha: str, head_sha: str
) -> CheckResult:
    na_roles = sorted(
        entry["role"]
        for role, entry in _latest_entries_by_role(entries).items()
        if role in _DOMAIN_CHECKABLE_ROLES
        and entry["fields"].get("Status", "").strip().upper() in _NA_STATUSES
    )
    if not na_roles:
        return CheckResult("REQ-W-09", True, "no independently-checkable N/A entries")
    script = repo_root / _CHANGE_CLASSIFIER_SCRIPT
    if not script.exists():
        return CheckResult(
            "REQ-W-09", False, f"missing {_CHANGE_CLASSIFIER_SCRIPT} — cannot verify N/A waiver(s)"
        )
    result = _run(
        [
            sys.executable,
            str(script),
            "--base",
            base_sha,
            "--head",
            head_sha,
            "--domains-only",
            "--roles",
            ",".join(na_roles),
        ],
        cwd=repo_root,
        timeout=120,
    )
    if result is None or result.returncode != 0:
        return CheckResult(
            "REQ-W-09", False, "change_classifier.py failed to run — cannot verify N/A waiver(s)"
        )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return CheckResult("REQ-W-09", False, "change_classifier.py produced unparseable output")
    touched = set(payload.get("domains_touched", {}) or {})
    invalidated = sorted(r for r in na_roles if r.lower() in touched)
    if invalidated:
        return CheckResult(
            "REQ-W-09",
            False,
            f"N/A not credible — domain(s) actually touched: {', '.join(invalidated)}",
        )
    return CheckResult("REQ-W-09", True, f"{len(na_roles)} N/A waiver(s) independently verified")


def _check_prompt_artifact_trailers(
    repo_root: Path, base_sha: str, head_sha: str, risk_tier: str
) -> CheckResult:
    if not _tier_gte(risk_tier, "MEDIUM"):
        return CheckResult("REQ-W-10", True, f"tier {risk_tier} below MEDIUM — not required")
    result = _run(["git", "log", "--format=%H", f"{base_sha}..{head_sha}"], cwd=repo_root)
    if result is None or result.returncode != 0:
        return CheckResult("REQ-W-10", False, f"git log {base_sha}..{head_sha} failed")
    shas = [s for s in result.stdout.splitlines() if s]
    if not shas:
        return CheckResult("REQ-W-10", True, "no commits in range")
    missing = []
    for sha in shas:
        msg_result = _run(["git", "log", "-1", "--format=%B", sha], cwd=repo_root)
        body = msg_result.stdout if msg_result else ""
        if "Prompt-Artifact:" not in body:
            missing.append(sha[:8])
    if missing:
        return CheckResult(
            "REQ-W-10", False, f"commit(s) missing Prompt-Artifact trailer: {', '.join(missing)}"
        )
    return CheckResult(
        "REQ-W-10", True, f"all {len(shas)} commit(s) carry a Prompt-Artifact trailer"
    )


def _check_doc_currency(repo_root: Path, base_sha: str, head_sha: str) -> CheckResult:
    result = _run(["git", "diff", "--name-only", f"{base_sha}..{head_sha}"], cwd=repo_root)
    if result is None or result.returncode != 0:
        return CheckResult("REQ-W-11", False, f"git diff --name-only {base_sha}..{head_sha} failed")
    changed = [f for f in result.stdout.splitlines() if f]
    triggers = [f for f in changed if any(rx.match(f) for rx in _DOC_TRIGGER_GLOBS)]
    if not triggers:
        return CheckResult("REQ-W-11", True, "no doc-requiring surface changed")
    if any(_DOC_SATISFYING_GLOB.match(f) for f in changed):
        return CheckResult(
            "REQ-W-11", True, "doc-requiring surface changed and docs/ updated alongside it"
        )
    return CheckResult(
        "REQ-W-11",
        False,
        f"contract/agent surface changed ({', '.join(triggers[:5])}) with no docs/ update in the same range",
    )


def _check_system_tests(
    entries: list[dict], register_present: bool, system_test_applicable: bool
) -> CheckResult:
    if not system_test_applicable:
        return CheckResult("REQ-W-12", True, "system tests not applicable to this step")
    if not register_present:
        return CheckResult("REQ-W-12", False, "sign-off register is missing")
    entry = _latest_entry_by_role(entries, "test-system")
    if entry is None:
        return CheckResult(
            "REQ-W-12", False, "system tests applicable but no test-system register entry"
        )
    status = entry["fields"].get("Status", "").strip().upper()
    if status not in {"APPROVED", "CONDITIONAL"}:
        return CheckResult(
            "REQ-W-12",
            False,
            f"test-system entry status is {status!r}, expected APPROVED/CONDITIONAL",
        )
    return CheckResult("REQ-W-12", True, "system tests approved")


_EVALUATOR_ACCEPTABLE = frozenset({"PROCEED", "CONDITIONAL_PROCEED"})


def _check_evaluator_verdict(repo_root: Path, step: Union[str, int]) -> CheckResult:
    directory = repo_root / ".claudetmp" / "oversight"
    matches = sorted(directory.glob(f"step{step}-evaluation-*.md")) if directory.is_dir() else []
    if not matches:
        return CheckResult(
            "REQ-W-13", False, f"no evaluation file matching {_evaluation_glob(step)}"
        )
    latest = matches[-1]
    text = _read_text(latest) or ""
    verdict = None
    m = re.search(r"\*\*Recommendation:\*\*\s*([A-Z_]+)", text)
    if m:
        verdict = m.group(1)
    if verdict not in _EVALUATOR_ACCEPTABLE:
        return CheckResult(
            "REQ-W-13",
            False,
            f"{latest.name} recommendation={verdict!r} — not PROCEED/CONDITIONAL_PROCEED",
        )
    return CheckResult("REQ-W-13", True, f"{latest.name} recommendation={verdict}")


def _check_handoff_artifacts(repo_root: Path, step: Union[str, int]) -> CheckResult:
    missing = [
        p for p in (_panel_context_path(step), _handoff_path(step)) if not (repo_root / p).exists()
    ]
    if missing:
        return CheckResult("REQ-W-14", False, f"missing: {', '.join(missing)}")
    return CheckResult("REQ-W-14", True, "panel-context.md and handoff.md present")


def _load_suspension_manager():
    """Load scripts/oversight/suspension_manager.py by file path (cached)."""
    global _suspension_manager_module
    if _suspension_manager_module is None:
        spec = importlib.util.spec_from_file_location(
            "hos_suspension_manager", _SUSPENSION_MANAGER_PATH
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _suspension_manager_module = mod
    return _suspension_manager_module


def _check_dep_mapper_suspension(
    repo_root: Path,
    step: Union[str, int],
    base_sha: str,
    head_sha: str,
    risk_tier: str,
) -> CheckResult:
    """REQ-W-18 (#2214): a `suspended:` dep-mapper LOW resolution must be fully valid.

    Calls check_suspended_resolutions with NO today / issue_state / read_text
    override, so the production clock and live GitHub read are the only path. The step
    manifest's human gate is read at pinned SHAs from the fixed path (#2392); the
    `--manifest` override does not reach it.
    """
    try:
        sm = _load_suspension_manager()
    except Exception as exc:  # fail closed
        return CheckResult("REQ-W-18", False, f"cannot load suspension_manager: {exc}")
    risk_text = _read_text(repo_root / _RISK_ASSESSMENT_PATH)
    if risk_text is None:
        return CheckResult(
            "REQ-W-18", True, "not applicable; REQ-W-04 owns risk-assessment absence"
        )
    if not sm.suspension_applies(risk_text):
        return CheckResult("REQ-W-18", True, "no suspended dep-mapper resolution")
    if not (sm.is_full_sha(base_sha) and sm.is_full_sha(head_sha)):
        return CheckResult(
            "REQ-W-18",
            False,
            f"base/head must be full 40-hex SHAs, got {base_sha!r}..{head_sha!r}",
        )
    changed = sm.changed_files_in_range(base_sha, head_sha, repo_root)
    if changed is None:
        return CheckResult("REQ-W-18", False, f"git diff --name-only {base_sha}..{head_sha} failed")
    main = sm.read_default_branch_suspension(repo_root)
    eff = sm.effective_manifest_human_gate(str(step), head_sha, main, repo_root)
    res = sm.check_suspended_resolutions(
        risk_text,
        str(step),
        base_sha,
        head_sha,
        risk_tier,
        eff["flag"],
        changed,
        main["text"],
        sm.read_exact_text(repo_root / sm.SUSPENSION_FILE),
        handoff_text=_read_text(repo_root / _handoff_path(step)),
        require_disclosure=True,
        repo_root=repo_root,
        main_suspension_error=main["error"],
        human_gate_error=eff["error"],
    )
    if res["ok"]:
        if not any(
            f.get("resolution", "").lower().startswith("suspended:")
            for f in sm.parse_blocking_findings(risk_text)
        ):
            return CheckResult(
                "REQ-W-18",
                True,
                "no suspended dep-mapper resolution "
                "(dep-mapper finding left to REQ-W-04/evaluator 7b(ii))",
            )
        return CheckResult(
            "REQ-W-18",
            True,
            "dep-mapper LOW resolved by active suspension; trace and disclosure valid",
        )
    errors = list(res["errors"]) + [f"{f['id']}: {e}" for f in res["findings"] for e in f["errors"]]
    return CheckResult("REQ-W-18", False, "; ".join(errors))


# ---------------------------------------------------------------------------
# session-state.md recording (REQ-W-17)
# ---------------------------------------------------------------------------


def write_session_state(repo_root: Path, result: ReadinessResult) -> None:
    """Append the gate result to `.claudetmp/session-state.md`.

    Mutates `result.session_state_written` / `result.session_state_error` in
    place. A write failure is surfaced via `session_state_error`, which makes
    `ReadinessResult.passed` False regardless of check outcomes (architect
    binding 3 — session-state.md is the authoritative record of gate runs).
    """
    path = repo_root / _SESSION_STATE_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n" + result.to_markdown())
        result.session_state_written = True
    except OSError as exc:
        result.session_state_error = str(exc)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def assess_pr_readiness(
    cid: str,
    base_sha: str,
    head_sha: str,
    step: Union[str, int],
    risk_tier: str,
    *,
    repo_root: Union[str, Path] = ".",
    system_test_applicable: bool = False,
    write_state: bool = True,
    step_manifest_path: Optional[Union[str, Path]] = None,
) -> ReadinessResult:
    """Run REQ-W-01..W-14 and W-18, then (if write_state) record to session-state.md.

    Every check runs regardless of earlier failures — the caller always gets
    a full picture of every gap, not just the first one hit.
    """
    root = Path(repo_root)
    manifest_path = (
        Path(step_manifest_path) if step_manifest_path else root / _STEP_MANIFEST_DEFAULT
    )
    register_text, entries = _load_register(root, step)
    register_present = register_text is not None
    required_roles = _parse_required_signoffs(manifest_path, step)

    checks = [
        _check_inner_loop_tests(root),
        _check_gates(root, manifest_path, step),
        _check_validators_current(root, step, head_sha),
        _check_risk_assessment_scope(root, base_sha, head_sha),
        _check_signoffs_present(entries, register_present, required_roles),
        _check_no_unresolved_escalations(entries, register_present),
        _check_critical_human_authorization(root, step, risk_tier),
        _check_second_review(root, step, risk_tier),
        _check_na_domains(root, entries, base_sha, head_sha),
        _check_prompt_artifact_trailers(root, base_sha, head_sha, risk_tier),
        _check_doc_currency(root, base_sha, head_sha),
        _check_system_tests(entries, register_present, system_test_applicable),
        _check_evaluator_verdict(root, step),
        _check_handoff_artifacts(root, step),
        _check_dep_mapper_suspension(root, step, base_sha, head_sha, risk_tier),
    ]

    result = ReadinessResult(cid=cid, step=step, checks=checks)
    if write_state:
        write_session_state(root, result)
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Worker pre-PR deterministic self-assessment gate (#317).",
        epilog=(
            f"Environment: {_INNER_LOOP_TIMEOUT_ENV} = REQ-W-01 inner-loop test cap in seconds "
            f"({_INNER_LOOP_TIMEOUT_MIN}..{_INNER_LOOP_TIMEOUT_MAX}, "
            f"default {_INNER_LOOP_TIMEOUT_DEFAULT})."
        ),
    )
    parser.add_argument("--cid", required=True)
    parser.add_argument("--base-sha", required=True)
    parser.add_argument("--head-sha", required=True)
    parser.add_argument("--step", required=True)
    parser.add_argument("--risk-tier", required=True, choices=[t.name for t in RiskTier])
    parser.add_argument("--system-test-applicable", action="store_true")
    parser.add_argument(
        "--manifest", default=None, help=f"default: <repo-root>/{_STEP_MANIFEST_DEFAULT}"
    )
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--no-write-state", action="store_true")
    args = parser.parse_args()

    root = Path(args.repo_root)
    if not root.is_dir():
        sys.stderr.write(f"pr_readiness: repo-root not found: {root}\n")
        return 2

    result = assess_pr_readiness(
        args.cid,
        args.base_sha,
        args.head_sha,
        args.step,
        args.risk_tier,
        repo_root=root,
        system_test_applicable=args.system_test_applicable,
        write_state=not args.no_write_state,
        step_manifest_path=args.manifest,
    )

    print(f"=== pr_readiness — cid={result.cid} step={result.step} ===")
    for c in result.checks:
        mark = "✓" if c.passed else "✗"
        print(f"  {mark} [{c.check_id}] {_literal_detail(c.detail)}")
    if result.session_state_error:
        print(f"  ✗ session-state.md write failed: {_literal_detail(result.session_state_error)}")
    print()
    print(f"pr_readiness: {'PASS' if result.passed else 'FAIL'}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
