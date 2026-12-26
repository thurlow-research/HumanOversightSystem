#!/usr/bin/env bash
# ensure_venv.sh — Create the oversight pip venv if it does not exist.
#
# Source this from other oversight scripts to export VENV, VENV_BIN, and
# OVERSIGHT_PYTHON without activating the venv globally (no PATH pollution).
#
#   source "$(dirname "${BASH_SOURCE[0]}")/ensure_venv.sh"        # from scripts/oversight/
#   source "$GATES_DIR/../ensure_venv.sh"                          # from scripts/oversight/gates/
#
# Or run standalone to create / verify the venv:
#   ./scripts/oversight/ensure_venv.sh
#
# The venv lives at scripts/oversight/.venv and is git-ignored (.venv/).
# On first use it is created from scripts/oversight/requirements.txt.
# Ubuntu 24.04+ (PEP 668 / EXTERNALLY-MANAGED): system and --user pip are
# blocked; this venv is the intended install path.
#
# An existing venv is NOT re-synced when requirements.txt changes, so floors such
# as pyjwt/filelock reach it only on rebuild. To pick one up, run
#   scripts/oversight/.venv/bin/pip install -r scripts/oversight/requirements.txt
# or delete scripts/oversight/.venv to rebuild it.
#
# MCP policy (#2204): _create_venv checks requirements.txt against
# mcp_approved_list.json BEFORE any pip command runs, and refuses to build the venv
# (fail closed) on a violation or when the check cannot run. The post-install
# gates/mcp_policy.sh --installed stays the drift control and the only transitive one.
# A refusal also prints one stable stderr line, HOS_VENV_FAILURE_REASON=<reason>
# (mcp_policy_preinstall_refused | mcp_policy_preinstall_cannot_check), which bin/hos-cron
# parses into its log and audit; exit codes are unchanged (sourcers depend on exit 1).
# A violation (deterministic) is negative-cached in
# ~/.hos/setup-validation/mcp-policy-refused-<repo hash>, keyed on a hash of
# requirements.txt + mcp_approved_list.json + mcp_policy_logic.py, so a cron loop does not
# rebuild a venv just to refuse it again every cycle; "cannot check" is never cached.
# The smoke-test-failure rebuild path removes the existing venv BEFORE the policy check
# runs, so if the policy then refuses, a venv that had only transiently failed its smoke
# test is gone. This is a deliberate fail-closed trade: an unauthorized requirement set
# must not keep a usable venv. Recovery is to fix the list/requirements via a
# CODEOWNER-approved PR.
#
# Flags (effective only when run as a subprocess — not when sourced):
#   --quiet   Suppress informational stdout; errors still go to stderr.

_ENSURE_VENV_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$_ENSURE_VENV_DIR/.venv"
VENV_BIN="$VENV/bin"
OVERSIGHT_PYTHON="$VENV_BIN/python3"
REPO_ROOT="$(cd "$_ENSURE_VENV_DIR/../.." && pwd)"
REPO_HASH=$(echo -n "$REPO_ROOT" | md5sum 2>/dev/null | cut -d' ' -f1)

# --quiet suppresses informational stdout; only meaningful when run as a subprocess.
_ENSURE_VENV_QUIET=false
[[ "${1:-}" == "--quiet" ]] && _ENSURE_VENV_QUIET=true

GREEN="\033[32m"; CYAN="\033[36m"; RED="\033[31m"; YELLOW="\033[33m"; RESET="\033[0m"

_evenv_info() { $_ENSURE_VENV_QUIET || echo -e "  ${CYAN}→${RESET}  $*"; }
_evenv_ok()   { $_ENSURE_VENV_QUIET || echo -e "  ${GREEN}✔${RESET}  $*"; }
_evenv_err()  { echo -e "  ${RED}✘${RESET}  $*" >&2; }
# One stable machine-readable line per policy refusal; bin/hos-cron parses it (#2220).
_evenv_reason() { printf 'HOS_VENV_FAILURE_REASON=%s\n' "$1" >&2; }
warn() { echo -e "  ${YELLOW}⚠${RESET}  $*" >&2; }

# Detect a stale venv: shebangs embed the absolute venv path at creation time.
# After a repo move the shebang points to the old location and tools break with
# "bad interpreter: No such file or directory".  If the pip shebang doesn't
# start with the current VENV path, the venv was built elsewhere — delete it so
# the creation block below rebuilds it in the right place.
_check_venv_stale() {
  local pip="$VENV/bin/pip"
  [[ -f "$pip" ]] || return 0  # doesn't exist yet, not stale
  local shebang
  shebang=$(head -1 "$pip" 2>/dev/null)
  if [[ "$shebang" != "#!${VENV}/"* ]]; then
    return 1  # stale
  fi
  return 0
}

# Free space (in KB) below which pip is likely to fail with ENOSPC while
# building the venv (radon/bandit/flake8 + their deps). A full disk otherwise
# surfaces as a generic "venv unavailable" with no hint about the real cause
# (#954: a full /tmp made pip ENOSPC, which read as a missing-venv FATAL).
# Bumped for semgrep's footprint (ADR-032 D6) — semgrep alone brings the venv
# to ~480 MB, well past the pre-JS floor.
_EVENV_MIN_FREE_KB=1024000  # ~1 GB

# Report free space at the venv's filesystem, e.g. "412 MB free". Best-effort:
# returns nothing if df is unavailable or reports oddly.
_evenv_free_space() {
  df -Pk "$_ENSURE_VENV_DIR" 2>/dev/null \
    | awk 'NR==2 && $4 ~ /^[0-9]+$/ {printf "%d MB free", int($4/1024)}'
}

# Warn (do NOT block) when disk is low, so a subsequent pip failure is read as
# ENOSPC rather than a mystery. The pip exit-code checks below are the actual
# arbiter — this is purely an explicit early heads-up.
_check_disk_space() {
  local avail
  avail=$(df -Pk "$_ENSURE_VENV_DIR" 2>/dev/null | awk 'NR==2 {print $4}')
  [[ "$avail" =~ ^[0-9]+$ ]] || return 0  # can't tell — don't warn
  if (( avail < _EVENV_MIN_FREE_KB )); then
    warn "low disk: only $((avail/1024)) MB free at $_ENSURE_VENV_DIR (need ~$((_EVENV_MIN_FREE_KB/1024)) MB) — pip may fail with ENOSPC"
  fi
}

# Consumer projects (e.g. a Django app) keep their own app dependencies in
# requirements*.txt / requirements/*.txt at the project root — the same
# convention expensive_gates_stub.sh already checks against. run_tests_inner_loop.sh
# runs pytest from this venv against $REPO_ROOT, so without this step a fresh
# venv build on such a project fails pytest collection with ModuleNotFoundError
# even though the oversight tooling itself installed cleanly (#956).
#
# requirements*.txt is part of the branch under review, so pip-installing it
# is code execution from that branch's content (setup.py, PEP 517 build
# backends, --index-url, VCS refs). Callers that build the venv against
# content they do not control (e.g. CI checking out an externally-authored
# PR head) must set HOS_SKIP_PROJECT_REQUIREMENTS=1 to opt out (#1380).
_install_project_requirements() {
  if [[ "${HOS_SKIP_PROJECT_REQUIREMENTS:-}" == "1" ]]; then
    _evenv_info "HOS_SKIP_PROJECT_REQUIREMENTS=1 — skipping project requirements install"
    return 0
  fi
  local req
  for req in "$REPO_ROOT"/requirements*.txt "$REPO_ROOT"/requirements/*.txt; do
    [[ -f "$req" ]] || continue
    _evenv_info "installing project dependencies from ${req#"$REPO_ROOT"/} ..."
    if ! "$VENV_BIN/pip" install --quiet -r "$req"; then
      _evenv_err "pip install of project requirements ($req) failed — disk full or network down? ($(_evenv_free_space))"
      return 1
    fi
  done
  return 0
}

# Negative cache for deterministic MCP policy refusals (#2220). It can only ever cause a
# refusal, never an approval: a missing, stale or forged cache file just means the real
# check runs. Every failure here is swallowed — caching is best-effort. The path is built
# inside _create_venv (HOME may be unset in a `set -u` sourcer); no HOME means no cache.

# sha256 of stdin, first field only. Prints nothing when no sha256 tool exists.
_evenv_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 | cut -d' ' -f1
  fi
}

# Key over everything the policy verdict depends on. Each file is hashed separately and
# the key hashes the "name:sha" lines, so bytes moved between files change the key. Prints
# nothing (caching skipped) when there is no sha256 tool or a file cannot be hashed. Never
# fails: sourcers may run under set -e / pipefail.
_evenv_policy_key() {
  local f h lines=""
  for f in requirements.txt mcp_approved_list.json mcp_policy_logic.py; do
    h="$(_evenv_sha256 < "$_ENSURE_VENV_DIR/$f" 2>/dev/null)" || h=""
    [[ -n "$h" ]] || return 0
    lines+="$f:$h"$'\n'
  done
  printf '%s' "$lines" | _evenv_sha256 || true
  return 0
}

_create_venv() {
  _check_disk_space
  # The pre-install MCP policy check (#2204) needs both files; without them it cannot
  # run, so refuse before creating anything (fail closed).
  if [[ ! -f "$_ENSURE_VENV_DIR/mcp_policy_logic.py" || ! -f "$_ENSURE_VENV_DIR/mcp_approved_list.json" ]]; then
    _evenv_err "MCP policy could not be checked — refusing to install (fail closed): mcp_policy_logic.py or mcp_approved_list.json missing from $_ENSURE_VENV_DIR"
    _evenv_reason mcp_policy_preinstall_cannot_check
    return 1
  fi
  local policy_key="" cached_key="" refused_cache=""
  if [[ -n "${HOME:-}" && -n "${REPO_HASH:-}" ]]; then
    refused_cache="$HOME/.hos/setup-validation/mcp-policy-refused-${REPO_HASH}"
    policy_key="$(_evenv_policy_key)" || policy_key=""
  fi
  if [[ -n "$policy_key" && -f "$refused_cache" ]]; then
    cached_key="$(cat "$refused_cache" 2>/dev/null)" || cached_key=""
    if [[ "$cached_key" == "$policy_key" ]]; then
      _evenv_err "MCP policy: refusal cached from a previous check of identical inputs (requirements.txt, mcp_approved_list.json, mcp_policy_logic.py unchanged) — not rebuilding the venv. Update scripts/oversight/mcp_approved_list.json via a CODEOWNER-approved PR, or delete $refused_cache to re-check"
      _evenv_reason mcp_policy_preinstall_refused
      return 1
    fi
  fi
  _evenv_info "creating oversight venv at $VENV"
  # Start from nothing: a pre-existing $VENV without bin/python3 skips the stale check, and
  # `python3 -m venv` would keep any file in it (e.g. a force-added site-packages/*.pth that
  # runs when the policy checker starts; -I does not disable site).
  rm -rf "$VENV"
  # -I here and in the smoke test: never import a module from the checkout (#2734).
  if ! python3 -I -m venv "$VENV"; then
    _evenv_err "python3 -m venv failed — is python3 (>= 3.8) installed? ($(_evenv_free_space))"
    return 1
  fi
  # Authorize before acting: the fresh venv holds only ensurepip's pip, nothing from any
  # requirements file. Explicit rc capture because callers may source us under set -e.
  # VIOLATION lines go to stderr so --quiet / stdout-capturing callers still show them.
  local policy_rc=0 policy_out
  # Output goes to a temp file, then back to stderr, so a real VIOLATION line can be told
  # apart from an uncaught Python exception (also exit 1). No temp file: nothing cacheable.
  policy_out="$(mktemp 2>/dev/null)" || policy_out=""
  # Without a temp file, duplicate fd 2 (>&2) rather than reopening /dev/stderr by path,
  # which would truncate a file stderr (e.g. hos-cron's capture) and lose earlier lines.
  local -a policy_cmd=("$VENV_BIN/python3" -I "$_ENSURE_VENV_DIR/mcp_policy_logic.py"
    --list "$_ENSURE_VENV_DIR/mcp_approved_list.json"
    --requirements "$_ENSURE_VENV_DIR/requirements.txt")
  if [[ -n "$policy_out" ]]; then
    PYTHONSAFEPATH=1 "${policy_cmd[@]}" >"$policy_out" 2>&1 || policy_rc=$?
  else
    PYTHONSAFEPATH=1 "${policy_cmd[@]}" >&2 2>&1 || policy_rc=$?
  fi
  local policy_violation=false
  if [[ -n "$policy_out" ]]; then
    cat "$policy_out" >&2
    grep -aq '^VIOLATION: ' "$policy_out" 2>/dev/null && policy_violation=true
    rm -f "$policy_out"
  fi
  if (( policy_rc != 0 )); then
    if (( policy_rc == 1 )) && $policy_violation; then
      if [[ -n "$policy_key" ]]; then
        { mkdir -p "$(dirname "$refused_cache")" && printf '%s\n' "$policy_key" > "$refused_cache"; } 2>/dev/null || true
      fi
      _evenv_reason mcp_policy_preinstall_refused
      _evenv_err "MCP policy: refusing to install oversight requirements — unapproved MCP software (see above); update scripts/oversight/mcp_approved_list.json via a CODEOWNER-approved PR"
    else
      _evenv_reason mcp_policy_preinstall_cannot_check
      _evenv_err "MCP policy could not be checked — refusing to install (fail closed)"
    fi
    rm -rf "$VENV"
    return 1
  fi
  [[ -z "$refused_cache" ]] || rm -f "$refused_cache" 2>/dev/null || true
  _evenv_info "installing oversight dependencies (this runs once) ..."
  # Check pip's exit code — a failed install (e.g. ENOSPC on a full disk) must
  # NOT be reported as "ready" and silently leave a broken venv behind (#954).
  if ! "$VENV_BIN/pip" install --quiet --upgrade pip; then
    _evenv_err "pip self-upgrade failed — disk full or network down? ($(_evenv_free_space))"
    return 1
  fi
  if ! "$VENV_BIN/pip" install --quiet -r "$_ENSURE_VENV_DIR/requirements.txt"; then
    _evenv_err "pip install of oversight requirements failed — disk full or network down? ($(_evenv_free_space))"
    return 1
  fi
  if ! _install_project_requirements; then
    return 1
  fi
  _evenv_ok "oversight venv ready"
}

# Smoke test: fast (~50ms) check that key packages are importable.
# Runs on every invocation so a broken venv (e.g. after a Python upgrade or
# path change) is caught and repaired without human intervention.
_smoke_test_venv() {
  "$OVERSIGHT_PYTHON" -I -c "import radon, bandit, flake8, tree_sitter, tree_sitter_typescript, semgrep" 2>/dev/null
}

if ! _check_venv_stale; then
  warn "Venv shebang is stale (repo may have moved) — rebuilding venv"
  rm -rf "$VENV"
fi

if [[ ! -x "$OVERSIGHT_PYTHON" ]]; then
  if ! _create_venv; then exit 1; fi
fi

# Smoke test on every invocation — detects broken packages and auto-repairs.
if ! _smoke_test_venv; then
  warn "Oversight venv smoke test failed (key packages not importable) — rebuilding"
  rm -rf "$VENV"
  if ! _create_venv; then
    _evenv_err "Venv rebuild failed — oversight venv unavailable"
    exit 1
  fi
  if ! _smoke_test_venv; then
    _evenv_err "Venv smoke test failed after rebuild — key packages still not importable"
    exit 1
  fi
  _evenv_ok "oversight venv rebuilt and verified"
fi

export VENV VENV_BIN OVERSIGHT_PYTHON

# Drop marker file only after a successful smoke test — the marker is a cache
# hint, not a trust anchor.  A broken venv leaves the marker absent until the
# smoke test passes again.
mkdir -p ~/.hos/setup-validation 2>/dev/null || true
touch ~/.hos/setup-validation/oversight-venv-${REPO_HASH} 2>/dev/null || true

# When executed directly (not sourced): print venv status and exit.
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  echo "Oversight venv : $VENV"
  echo "Python         : $("$OVERSIGHT_PYTHON" --version 2>&1)"
  echo ""
  "$VENV_BIN/pip" list --format=columns 2>/dev/null
fi
