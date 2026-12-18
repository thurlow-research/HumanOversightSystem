#!/usr/bin/env bash
# run_tests_inner_loop.sh — Run the inner-loop test suite (required for PR approval).
#
# Skips tests marked @pytest.mark.slow or @pytest.mark.integration.
# These are the tests that must pass before opening or merging a PR.
# Expected runtime: < 60s.
#
# Usage:
#   ./scripts/framework/run_tests_inner_loop.sh                # run inner-loop tests
#   ./scripts/framework/run_tests_inner_loop.sh --failure-log   # + keep a full log on failure (#1903)
#   ./scripts/framework/run_tests_inner_loop.sh --help

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

CYAN="\033[36m"
RED="\033[31m"; BOLD="\033[1m"; RESET="\033[0m"

# #1903: opt-in --failure-log. May appear anywhere in the args (not just $1);
# strip it here so the rest pass through to pytest unchanged.
FAILURE_LOG=0
_args=()
for _a in "$@"; do
  if [[ "$_a" == "--failure-log" ]]; then
    FAILURE_LOG=1
  else
    _args+=("$_a")
  fi
done
set -- ${_args[@]+"${_args[@]}"}

case "${1:-}" in
  --help|-h)
    echo "Usage: $0 [--failure-log] [pytest-args...]"
    echo ""
    echo "Runs the inner-loop test suite — all tests except @pytest.mark.slow"
    echo "and @pytest.mark.integration. Required to pass before PR approval."
    echo ""
    echo "  --failure-log   On a nonzero exit, keep a full stdout+stderr log in"
    echo "                  /tmp and print its path as INNER_LOOP_LOG=<path> on"
    echo "                  stdout. No log is created on a passing run. (#1903)"
    echo ""
    echo "Before the suite, bootstrap/tmp_reaper.py frees stale test temp (pytest"
    echo "run dirs and leaked tmp* entries older than 24 h); it never aborts the run."
    echo ""
    echo "For the full release suite: ./scripts/framework/run_tests_release.sh"
    exit 0
    ;;
esac

# #2054: pick the temp dir for this run, first match wins, and export it as
# TMPDIR so pytest-of-<user>, tempfile and mktemp land on disk, not on /tmp:
#   1. HOS_TMP_DIR, when a launcher chose one: a 0700 dir owned by the user, not
#      a symlink, not inside this clone (else WARN and fall through)
#   2. the "local" role dir from bootstrap/lib/hos_tmp_root.py (--create)
#   3. the inherited non-empty TMPDIR, unless it is inside this clone (WARN)
#   4. unset, i.e. /tmp (WARN)
# Blindly inheriting TMPDIR is not allowed: in a sandboxed ad-hoc session it is
# Claude Code's /tmp/claude, which would put pytest back on the RAM-backed tmpfs.
_select_tmpdir() {
  local _tool="$REPO_ROOT/bootstrap/lib/hos_tmp_root.py" _dir="" _why=""
  if [[ -n "${HOS_TMP_DIR:-}" ]]; then
    if _why="$(python3 -I "$_tool" check-dir --repo "$REPO_ROOT" --dir "$HOS_TMP_DIR" 2>&1)"; then
      export TMPDIR="$HOS_TMP_DIR"
      return 0
    fi
    echo -e "  ${RED}!${RESET}  WARN: ignoring HOS_TMP_DIR (${_why##*$'\n'}) — falling back" >&2
  fi
  if _dir="$(python3 -I "$_tool" resolve --repo "$REPO_ROOT" --role local --create 2>/dev/null)"; then
    if [[ -d "$_dir" && -w "$_dir" ]]; then
      export TMPDIR="$_dir"
      return 0
    fi
    _why="the resolved dir is not writable"
  else
    # Failure path only: stdout is the dir (never mixed with stderr), so re-run for the reason.
    # Last line only: a crashed resolver prints a traceback.
    _why="$(python3 -I "$_tool" resolve --repo "$REPO_ROOT" --role local --create 2>&1 >/dev/null | tail -n 1 || true)"
    _why="${_why#hos_tmp_root: }"
  fi
  if [[ -n "${TMPDIR:-}" ]]; then
    # Independent of the resolver (which may be what failed): physical paths, so a
    # symlink into the clone is caught too.
    local _tmp_real _repo_real
    _tmp_real="$(cd "$TMPDIR" 2>/dev/null && pwd -P || true)"
    _repo_real="$(cd "$REPO_ROOT" && pwd -P)"
    if [[ "$_tmp_real" != "$_repo_real" && "$_tmp_real" != "$_repo_real"/* ]]; then
      echo -e "  ${RED}!${RESET}  WARN: HOS local tmp dir unavailable (${_why:-unknown}) — keeping inherited TMPDIR=$TMPDIR" >&2
      return 0
    fi
    echo -e "  ${RED}!${RESET}  WARN: HOS local tmp dir unavailable (${_why:-unknown}) and the inherited TMPDIR is inside this clone — using /tmp" >&2
  else
    echo -e "  ${RED}!${RESET}  WARN: HOS local tmp dir unavailable (${_why:-unknown}) and TMPDIR unset — using /tmp" >&2
  fi
  unset TMPDIR
}
_select_tmpdir

echo -e "${BOLD}HOS Inner-Loop Tests${RESET} (PR-required tier)"
echo -e "  ${CYAN}→${RESET}  Skipping: @slow, @integration"
echo -e "  ${CYAN}→${RESET}  Repo: $REPO_ROOT"
echo ""

# Activate the oversight venv (where pytest lives)
VENV="$REPO_ROOT/scripts/oversight/.venv"
if [ -f "$VENV/bin/python" ]; then
  PYTHON="$VENV/bin/python"
elif command -v python3 &>/dev/null; then
  PYTHON="python3"
else
  echo -e "  ${RED}✘${RESET}  python not found — run: ./bootstrap/hos_bootstrap.sh"
  exit 1
fi

cd "$REPO_ROOT"

# #1903: LOG_FILE stays empty unless --failure-log was passed AND mktemp
# succeeded. Everything below degrades to the plain (unlogged) path whenever
# LOG_FILE is empty, so a logging failure never fails the run. Flat in /tmp
# (not $TMPDIR, no subdirectory) — the host /tmp sweep only deletes files.
LOG_FILE=""
if [[ "$FAILURE_LOG" -eq 1 ]]; then
  _ts="$(date -u +%Y%m%dT%H%M%SZ)"
  _sha="$(git rev-parse --short HEAD 2>/dev/null || echo nohead)"
  if ! LOG_FILE="$(mktemp "/tmp/hos-inner-loop-${_ts}-${_sha}-XXXXXX" 2>/dev/null)"; then
    LOG_FILE=""
    echo -e "  ${RED}✘${RESET}  --failure-log: mktemp failed — continuing without a failure log" >&2
  fi
fi

# ---------------------------------------------------------------------------
# #2653 S2a-1: advisory install-refs check under a per-run, .pth-free interpreter
# (TD-2542-S2a-1 section 4.7.2, TD-Q-17 = B). Nothing here is persistent: the
# interpreter is provisioned from tests/framework/install_refs/requirements.txt on
# every run and removed afterwards. The runner's own exit status is never mapped to 0.
# ---------------------------------------------------------------------------

# ACL-aware probe (acceptance gate 12, CWE-863): one listxattr per directory. An access or
# default ACL, or any error but ENOTSUP/EOPNOTSUPP (95 on Linux), is untrusted.
_IR_ACL_PROBE='import os, sys
for d in sys.argv[1:]:
    try:
        names = os.listxattr(d)
    except OSError as e:
        if e.errno == 95:
            continue
        print(d)
        sys.exit(1)
    if "system.posix_acl_access" in names or "system.posix_acl_default" in names:
        print(d)
        sys.exit(1)'

# Requirement (R) and hash-continuation (H) line grammar, see TD section 4.7.2.
_IR_R='[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!_-]+( --hash=sha256:[0-9a-f]{64})*( \\)?'
_IR_H=' +--hash=sha256:[0-9a-f]{64}( \\)?'

# Prints the first directory from / to $1 that cannot be trusted, or nothing (CWE-367).
# Trusted: owned by the current uid or root, not group- or other-writable (every
# group-writable ancestor is refused, acceptance gate 17; a sticky bit is no exemption),
# no extended ACL. A failed enumeration, stat, id or probe is untrusted, never a set -e exit.
_ir_trusted_base_failure() {
  local _base="$1" _d _me _st _uid _gid _mode _dirs=() _out="" _prc=0
  if ! _me="$(id -u 2>/dev/null)" || [[ -z "$_me" ]]; then
    echo "$_base"
    return 0
  fi
  _d="$_base"
  while :; do
    _dirs=("$_d" ${_dirs[@]+"${_dirs[@]}"})
    if [[ "$_d" == "/" || -z "$_d" ]]; then
      break
    fi
    _d="${_d%/*}"
    if [[ -z "$_d" ]]; then
      _d="/"
    fi
  done
  for _d in "${_dirs[@]}"; do
    if ! _st="$(stat -c '%u %g %a' -- "$_d" 2>/dev/null)"; then
      echo "$_d"
      return 0
    fi
    read -r _uid _gid _mode <<<"$_st" || true
    if [[ "$_uid" != "$_me" && "$_uid" != "0" ]] || [[ ! "$_mode" =~ ^[0-7]+$ ]]; then
      echo "$_d"
      return 0
    fi
    if (( (8#$_mode & 8#022) != 0 )); then
      echo "$_d"
      return 0
    fi
  done
  _out="$("$PYTHON" -I -c "$_IR_ACL_PROBE" "${_dirs[@]}" 2>/dev/null)" || _prc=$?
  if [[ "$_prc" -ne 0 ]]; then
    if [[ -z "$_out" ]]; then
      echo "(ACL probe failed)"
    else
      echo "${_out%%$'\n'*}"
    fi
  fi
  return 0
}

# Removes the per-run directory; never runs rm on an empty or foreign path.
_ir_cleanup() {
  if [[ -n "${_ir_dir:-}" && "$_ir_dir" == */hos-ir-venv.* ]]; then
    rm -rf -- "$_ir_dir"
  fi
}

# O-1: one audit record per advisory skip. Best-effort: nothing here may change _rc_ir or the
# exit status (the writer runs in a subshell, output discarded, failure ignored).
# CWE-829: this path is protected, so the record is written inline with PATH tools only; nothing
# under $REPO_ROOT is sourced or executed. The grammar mirrors scripts/oversight/lib/audit_log.py
# (canonical sorted-key compact JSON + "\n"; <ts>-<slug>-<sha256[:12]>.json, write-once); a test
# cross-checks the two writers.
_ir_audit_skip() {
  local _host _ts _step _rc
  _host="$(hostname 2>/dev/null | LC_ALL=C tr -cd 'A-Za-z0-9._-')" || _host=""
  _ts="$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null)" || _ts=""
  _step="$(printf '%s' "$1" | LC_ALL=C tr -cd 'a-z0-9-')" || _step=""
  _rc="${2:-0}"
  [[ "$_rc" =~ ^[0-9]{1,9}$ ]] || _rc=0
  (
    [[ "$_ts" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ && -n "$_step" ]] || exit 0
    _json="{\"event\":\"cycle-install-refs-skipped\",\"host\":\"${_host}\",\"rc\":${_rc},\"step\":\"${_step}\",\"timestamp\":\"${_ts}\"}"
    _fts="${_ts//:/}"
    _hash="$(printf '%s\n' "$_json" | sha256sum | cut -c 1-12)" || exit 0
    [[ "$_hash" =~ ^[0-9a-f]{12}$ ]] || exit 0
    _dir="$REPO_ROOT/audit/log/${_fts:0:4}/${_fts:5:2}"
    mkdir -p -- "$_dir" || exit 0
    set -o noclobber
    printf '%s\n' "$_json" > "$_dir/${_fts}-cycle-install-refs-skipped-${_hash}.json"
  ) > /dev/null 2>&1 || true
  return 0
}

# O-2: first line of pip.err (printable ASCII, 200 chars) for the skip and mismatch lines.
_ir_pip_first_line() {
  local _line=""
  if [[ -f "$_ir_dir/pip.err" ]]; then
    _line="$(head -n 1 "$_ir_dir/pip.err" 2>/dev/null | LC_ALL=C tr -cd ' -~' | cut -c 1-200)" || _line=""
  fi
  printf '%s' "$_line"
}

# INT/TERM during provisioning: stop the provisioning job first, then exit (EXIT trap cleans up).
_ir_abort() {
  if [[ -n "${_ir_job:-}" ]]; then
    kill -TERM "$_ir_job" 2>/dev/null || true
    wait "$_ir_job" 2>/dev/null || true
  fi
  exit "$1"
}

_ir_skip() {
  local _detail=""
  if [[ "$1" == "pip" ]]; then
    _detail="$(_ir_pip_first_line)"
    if [[ -n "$_detail" ]]; then
      _detail=": $_detail"
    fi
  fi
  echo "  → install-refs check: check interpreter not provisioned ($1 rc=$2; network or provisioning failure$_detail), not run (advisory; CI runs it)" >&2
  _ir_audit_skip "$1" "$2"
}

# Sets _rc_ir (declared by _run_suite) to the runner's status or to 1 on an integrity failure.
_ir_check_run() {
  local _ir_base="" _bad="" _mk_rc=0 _prc=0 _step="" IR_PY="" _ir_script
  _ir_dir=""
  # `cd --` is defence in depth: the absolute-path test above already excludes a leading dash.
  if [[ "$TMPDIR" != /* ]] || ! _ir_base="$(cd -- "$TMPDIR" 2>/dev/null && pwd -P)"; then
    _ir_base=""
  fi
  if [[ -z "$_ir_base" ]]; then
    _bad="$TMPDIR"
  else
    _bad="$(_ir_trusted_base_failure "$_ir_base")"
  fi
  if [[ -n "$_bad" ]]; then
    echo "  → install-refs check: TMPDIR not a trusted per-user root ($_bad), not run (advisory; CI runs it)" >&2
    _ir_audit_skip tmpdir-untrusted 0
    return 0
  fi
  _ir_dir="$(mktemp -d "$_ir_base/hos-ir-venv.XXXXXX" 2>/dev/null)" || _mk_rc=$?
  if [[ -z "$_ir_dir" ]]; then
    _ir_skip mktemp "$_mk_rc"
    return 0
  fi
  _ir_job=""
  trap '_ir_cleanup' EXIT
  trap '_ir_abort 130' INT
  trap '_ir_abort 143' TERM
  IR_PY="$_ir_dir/venv/bin/python"
  _ir_script="$(cat <<'IR_EOS'
[ -f "$3" ] && [ ! -L "$3" ] || exit 14
cp -- "$3" "$2/requirements.txt" || exit 14
[ -s "$2/requirements.txt" ] || exit 14
LC_ALL=C grep -a -q '[^ -~]' "$2/requirements.txt"; _g=$?
[ "$_g" -eq 1 ] || exit 14
LC_ALL=C grep -a -v -x -E "$4|$5" "$2/requirements.txt" > /dev/null; _g=$?
[ "$_g" -eq 1 ] || exit 14
"$1" -I -c 'import sys; sys.exit(sys.version_info < (3, 11))' || exit 15
"$1" -I -m venv "$2/venv" || exit 10
"$2/venv/bin/python" -I -m pip install --isolated --no-input --timeout 60 --retries 2 --require-hashes --no-deps --only-binary=:all: -r "$2/requirements.txt" 2>&1 > /dev/null | tee "$2/pip.err" >&2
_pip_rc=${PIPESTATUS[0]}
[ "$_pip_rc" -eq 0 ] || exit 11
"$2/venv/bin/python" -I -m pip uninstall --isolated --yes setuptools > /dev/null || exit 13
"$2/venv/bin/python" -I -c 'import pytest' || exit 12
IR_EOS
)"
  # Background job + wait: a trapped INT/TERM runs at once, not after the (own-process-group)
  # `timeout` child exits, and the trap stops that job before cleaning up.
  timeout --kill-after=10 240 bash -c "$_ir_script" _ "$PYTHON" "$_ir_dir" "$REPO_ROOT/tests/framework/install_refs/requirements.txt" "$_IR_R" "$_IR_H" &
  _ir_job=$!
  wait "$_ir_job" || _prc=$?
  _ir_job=""
  if [[ -f "$_ir_dir/pip.err" ]] && grep -q -e 'THESE PACKAGES DO NOT MATCH THE HASHES' -e 'Hashes are required in --require-hashes mode' "$_ir_dir/pip.err"; then
    echo "  ✘ install-refs check: requirements hash mismatch (integrity failure, not a skip): $(_ir_pip_first_line)" >&2
    _rc_ir=1
  elif [[ "$_prc" -eq 14 ]]; then
    echo "  ✘ install-refs check: requirements shape (integrity failure, not a skip)" >&2
    _rc_ir=1
  elif [[ "$_prc" -ne 0 ]]; then
    case "$_prc" in
      15) _step=version ;;
      10) _step=venv ;;
      11) _step=pip ;;
      13) _step=uninstall ;;
      12) _step=probe ;;
      *) _step=deadline ;;
    esac
    _ir_skip "$_step" "$_prc"
  else
    TMPDIR="$_ir_base" "$IR_PY" -I -B "$REPO_ROOT/scripts/framework/run_install_refs.py" --mode inner || _rc_ir=$?
  fi
  _ir_cleanup
  trap - EXIT INT TERM
  return 0
}

_run_suite() {
  # #2054 (TD 8.1): free stale test debris (classes P and T only) before the suite
  # runs. --no-scratch is explicit: a test run never deletes agent scratch trees.
  # Best-effort: a failure here never changes this script's exit code.
  if [[ -f "$REPO_ROOT/bootstrap/tmp_reaper.py" ]]; then
    "$PYTHON" -I "$REPO_ROOT/bootstrap/tmp_reaper.py" --summary-only --no-scratch --max-seconds 20 \
      --root "${TMPDIR:-/tmp}" --root /tmp \
      || echo -e "  ${RED}✘${RESET}  tmp_reaper failed (rc=$?) — continuing" >&2
  fi
  echo -e "  ${CYAN}→${RESET}  Regenerating derived artifacts (SCRIPTS-INDEX.md, CODEOWNERS)..."
  "$SCRIPT_DIR/regen_all.sh" || return $?
  echo ""
  local _rc=0 _rc_ir=0
  "$PYTHON" -m pytest -m "not slow and not integration" "$@" || _rc=$?
  # #2653 S2a-1: the protected install-completeness check (advisory here; the required
  # CI job `install-refs-check` is the evidence). Guarded on files consumers do not have.
  if [[ -f "$REPO_ROOT/scripts/framework/run_install_refs.py" && -d "$REPO_ROOT/tests/framework/install_refs" ]]; then
    if [[ -n "${TMPDIR:-}" ]]; then
      _ir_check_run
    else
      echo "  → install-refs check: TMPDIR unset, not run (advisory; CI runs it)" >&2
      _ir_audit_skip tmpdir-unset 0
    fi
  else
    echo "  → install-refs check: not present in this repo (skipped)"
  fi
  if [[ "$_rc" -ne 0 ]]; then
    return "$_rc"
  fi
  return "$_rc_ir"
}

if [[ -n "$LOG_FILE" ]]; then
  # Tee everything (regen_all.sh + pytest, both stdout and stderr) to the log
  # while still showing it on the console exactly as today. set +e/-e around
  # the pipeline: pipefail alone would trip this script's own set -e before
  # PIPESTATUS can be read; _run_suite already returns the right code itself
  # via its explicit `|| return $?` on the regen_all.sh step.
  set +e
  _run_suite "$@" 2>&1 | tee "$LOG_FILE"
  # PIPESTATUS is clobbered by the very next simple command (even a bare
  # assignment), so both elements must be captured in one shot.
  _ps=("${PIPESTATUS[@]}")
  _exit="${_ps[0]}"
  _tee_exit="${_ps[1]}"
  set -e
  if [[ "$_exit" -eq 0 ]]; then
    rm -f "$LOG_FILE"
  elif [[ "$_tee_exit" -ne 0 || ! -s "$LOG_FILE" ]]; then
    # tee itself failed (e.g. disk full) — what's on disk is empty/truncated,
    # not a usable log. Never claim one exists; the suite's own exit code is
    # still the one that matters and is preserved below either way.
    echo -e "  ${RED}✘${RESET}  --failure-log: tee failed — no log kept" >&2
    rm -f "$LOG_FILE"
  else
    echo -e "  ${RED}✘${RESET}  Failure log kept: $LOG_FILE" >&2
    echo "INNER_LOOP_LOG=$LOG_FILE"
  fi
  exit "$_exit"
fi

_run_suite "$@"
