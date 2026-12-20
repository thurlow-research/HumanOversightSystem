#!/usr/bin/env bash
# vendor_invoke.sh — one bash launch primitive for agy/codex (ADR-1683 D-1/D-2).
#
# Sourced library, NOT an executable entry point. Fixes #1683: passing a large
# review prompt as a single argv element hits Linux's per-argument MAX_ARG_STRLEN
# (131,072 bytes) and dies with a silent E2BIG at execve. Every vendor CLI call
# in this repo must go through here, on stdin, never via argv.
#
# BOUNDARY (ADR-1683 D-7 / ADR-1643 AD-16): this helper's vendor set is agy and
# codex ONLY. `claude` invocations go through ADR-1643's `bootstrap/invoke_agent.sh`
# / `scripts/automation/agent_invoke_cli.py`, which carry agent resolution, posture
# files, and `--settings` — concepts agy/codex do not have. Neither primitive may
# grow a path into the other's vendor set.
#
# Usage (from scripts/*.sh):
#   source "$(dirname "${BASH_SOURCE[0]}")/oversight/lib/vendor_invoke.sh"
#
#   prompt_file=$(vendor_invoke_tmpfile)
#   printf '%s' "$prompt" > "$prompt_file"
#   stdout_file=$(vendor_invoke_tmpfile)
#   if vendor_invoke agy 900 "$prompt_file" "$stdout_file" --sandbox --output-format json; then
#       result=$(cat "$stdout_file")
#   else
#       # $VENDOR_INVOKE_CLASS / $VENDOR_INVOKE_DETAIL / $VENDOR_INVOKE_STDERR /
#       # $VENDOR_INVOKE_RC / $VENDOR_INVOKE_BYTES / $VENDOR_INVOKE_MAX_BYTES
#       # are set on every call.
#       :
#   fi
#
# PER-VENDOR PROMPT CEILING (#1718): agy has been measured silently truncating an
# oversized prompt while reporting SUCCESS, so vendor_invoke REFUSES, before
# launching anything, a prompt larger than the vendor's byte ceiling (agy 180,000;
# codex 1,048,576 — codex's ceiling is a loud-failure classification bound from
# #1384, not a truncation bound). The refusal is class `harness`, detail
# `prompt_too_large`; the binary is never launched. Ceilings may only be LOWERED,
# via VENDOR_INVOKE_MAX_BYTES_AGY / VENDOR_INVOKE_MAX_BYTES_CODEX; a larger or
# malformed value is ignored with a stderr warning. `vendor_invoke_max_bytes
# <vendor>` prints the effective ceiling and is the only implementation of it.
#
# vendor_invoke_tmpfile creates a file under this helper's own per-process temp
# directory (D-6), so the EXIT/INT/TERM trap installed on first use cleans it up
# on every exit path, including failure — no per-call rm -f needed by callers.
#
# THE BASE FORMS — the single place in the repo where these live (D-2). Verified
# empirically against the installed binary before this PR opened, per D-2's
# instruction (agy's `-p` flag form was not to be assumed):
#
#   agy --version                                          -> 1.2.3  (2026-09-15)
#   agy --sandbox --output-format json -p < prompt_file     -> rc=2, empty stdout,
#       stderr: "flag needs an argument: -p"  (this build's `-p` requires a value;
#       a bare `-p` with the prompt on stdin, as ADR-1683 originally anticipated
#       trying, does not work on 1.2.3)
#   agy --sandbox --output-format json    < prompt_file     -> rc=0, well-formed
#       JSON envelope, same shape as the pre-#1683 `-p "$prompt"` invocation
#       (non-TTY stdin alone triggers agy's print/non-interactive mode; #1683 had
#       already verified this via `echo … | agy`).
#
# Per the above, the verified fallback (drop `-p` entirely) is what ships:
#
#   agy   -> `agy`        with `< "$prompt_file"`
#   codex -> `codex exec` with `< "$prompt_file"`
#
# MODEL PIN (#2616): HOS never lets the Codex CLI pick its own model or effort.
# EVERY codex launch is `codex exec -m <model> -c model_reasoning_effort=<effort>`.
# Defaults (ScottThurlow's ruling on #2616, 2026-12-11) are the two named variables
# _VENDOR_INVOKE_DEFAULT_CODEX_MODEL / _VENDOR_INVOKE_DEFAULT_CODEX_EFFORT, loaded at
# source time from the protected data file scripts/framework/codex-pin.conf (#2631 S3,
# TD-2631-S3 D1/D2): parsed as data, never sourced; a missing, symlinked or invalid file
# leaves both empty, which the launch refuses (model_config_invalid). HOS_CODEX_MODEL /
# HOS_CODEX_EFFORT override them in WORKER runs only (`${VAR-default}`: an
# exported-but-EMPTY value is NOT replaced by the default, it is refused); a
# `run_second_review.sh --authority` run unsets both, so the conf alone decides (D4).
# `-m` and `-c` override config.toml's model and reasoning effort; other codex config (CODEX_HOME, model_provider, base_url)
# still applies and is NOT pinned by this change. The recorded values report what
# the CLI requested and said it served, not a server-side guarantee. Fail closed:
# before the binary is started, an empty / malformed model (<=128 bytes,
# ^[A-Za-z0-9][A-Za-z0-9._:-]*$) or effort (<=32 bytes, ^[a-z]+$; the level list is
# validated by the server, not here) is refused as class `harness`, detail
# `model_config_invalid`. A server rejection of the model ("not supported" /
# model_not_found) is class `vendor`, detail `model_rejected`. If codex reports
# (stderr session header) a model or effort different from the requested one, the
# call fails as `vendor` / `model_mismatch`: a silent substitute is never accepted.
# A value the header does not report is recorded as "unreported", not a failure. A
# value it DOES report is compared with the requested pin as-is (reported-ness is
# tracked apart from the value, so a served value literally "unreported" is a
# mismatch unless it was requested); a reported value that fails the charset check
# is a mismatch too, recorded as the fixed sentinel "<invalid>" — never the raw text.
# Codex (only) is launched with NO_COLOR=1 and FORCE_COLOR / CLICOLOR_FORCE unset (#2616 r11).
# A header key with an empty or blank value ("model:", "model: ") counts as reported
# (and invalid), never as absent; so does one with no blank after the colon
# ("model:x" is the reported value "x"), so a mismatch fails closed (#2616 r6, human ruling).
#
# The effective pin is resolved in ONE place, _vendor_invoke_resolve_codex_pin; the public
# vendor_invoke_codex_pin prints it (validated) for the second-review record binding (#2631 S2).
#
# HARDENING (#2631 S1). (1) A credential-shaped model value (a substring matching one of
# _vendor_invoke_cred_patterns — the SAME list the stderr tail is redacted with) is
# invalid: HOS_CODEX_MODEL is refused as `model_config_invalid` (the message never echoes
# it) and a served model or reroute target becomes `<invalid>` (a mismatch). (2) The whole
# codex pin path (vendor_invoke, _vendor_invoke_codex_config_valid,
# _vendor_invoke_parse_served) is case-sensitive whatever the caller's `nocasematch` is,
# and the caller's state is restored on every return path. (3) The `model_rejected`
# condition spans blanks only, never a line break. (4) A NUL byte in codex's stderr (which
# command substitution would silently drop) makes both served fields `<invalid>` and sets
# the mismatch flag; stderr is read with NULs removed, from ONE private snapshot (the
# vendor's stderr file may still be written by a descendant, CWE-367), and a failed
# snapshot, wc or tr is treated as a NUL; with a NUL every model / effort key line in
# VENDOR_INVOKE_STDERR is replaced by `<key> <invalid>` whatever it holds. The credential
# list is source literals printed by a function (never a variable an environment could
# pre-set, CWE-78); `_VENDOR_INVOKE_CORE_SCRUB` is likewise assigned unconditionally. (5) For codex only,
# VENDOR_INVOKE_STDERR replaces the value of a `model:` / `reasoning effort:` line that
# fails validation with `<invalid>` on every exit path; valid values and agy are unchanged.
#
# Lens flags (e.g. `--sandbox --output-format json`) are the CALLER's — this
# helper owns only the base command and the stdin contract, never prompt content.
#
# CREDENTIAL SCRUB (#2429 item 4; ruled A by ScottThurlow, 2026-11-24): the second
# review runs unsandboxed holding the role's GitHub App token, and agy is agentic,
# so the vendor CLIs (and anything they run) must never inherit it. The vendor is
# launched as `env -u NAME -u NAME ... <base> <extra>`: argv carries credential
# NAMES only, NEVER values. (An `env -i NAME=value` rebuild was rejected: `timeout`
# stays alive as the parent for the whole run, so every value would sit in its
# world-readable /proc/<pid>/cmdline, CWE-214.) The caller's shell is unchanged.
#
# NAMES come from the FULL inherited environment, via `env -0` piped through
# `LC_ALL=C sed -z -e '/=/!Q 3' -e 's/=.*/=/'` into a file in this helper's temp
# dir (#2564 S2, ADR-1683 D-9): the file holds `NAME=` records, never a value byte
# (the reader strips one trailing `=`; an empty name is refused), and
# is parsed NUL by NUL, so entries bash passes to children but `compgen -e` omits
# (e.g. `OTHER-TOKEN`) are classified too. LC_ALL=C is mandatory: under UTF-8 `.`
# does not match an invalid byte and value bytes would survive. The policy lives
# in ONE place, `_vendor_invoke_scrub_names` (evaluated at call time), which fills
# _VENDOR_INVOKE_SCRUB_NAMES. Per name, in order:
#   1. exact, case-sensitive vendor-auth allowlist -> KEEP: OPENAI_API_KEY,
#      CODEX_API_KEY, GEMINI_API_KEY, GOOGLE_API_KEY, GOOGLE_APPLICATION_CREDENTIALS
#      (agy/codex use these to authenticate themselves);
#   2. exact member of the fixed core set _VENDOR_INVOKE_CORE_SCRUB -> SCRUB;
#   3. otherwise, matched case-insensitively (`nocasematch`, under LC_ALL=C so a
#      tr_TR locale cannot mis-fold `i`), SCRUB when the name
#        - contains TOKEN, SECRET, PASSWORD, PASSWD or PEM; or
#        - starts with ANTHROPIC_, GITHUB_, GH_, GIT_CONFIG_KEY_,
#          GIT_CONFIG_VALUE_ or BASH_FUNC_; or
#        - starts with NPM_CONFIG_ and contains _AUTH; or
#        - ends with _KEY (which covers _API_KEY), _CREDENTIALS, _ACCESS_KEY_ID
#          or _PAT; or
#        - ends with DATABASE_URL;
#      everything else (PATH, HOME, TMPDIR, XDG_*, LANG/LC_*, HTTPS_PROXY,
#      NPM_CONFIG_CACHE, GIT_CONFIG_GLOBAL/SYSTEM/NOSYSTEM, vendor config, and
#      non-matching odd names such as `weird.name`) is KEPT. There is no blanket
#      *_URL and no blanket NPM_CONFIG_* rule (#2564 S2, ADR-1683 D-10).
# The core set (GH_TOKEN, GITHUB_TOKEN, GH_ENTERPRISE_TOKEN, GITHUB_ENTERPRISE_TOKEN,
# CLAUDE_CODE_OAUTH_TOKEN, ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, HOS_WORKER_PEM,
# HOS_OVERSEER_PEM, HOS_HUMAN_PEM, GIT_CONFIG_COUNT, GIT_CONFIG_PARAMETERS,
# GIT_ASKPASS, SSH_ASKPASS, SSH_AUTH_SOCK) is passed to `env -u` on EVERY launch,
# whatever the listing returned (`env -u` of an unset name is harmless). The git
# credential-helper triple and askpass names are D-8; SSH_AUTH_SOCK is D-10 (core).
#
# FAIL CLOSED: vendor_invoke refuses to launch (class `harness`, detail
# `env_scrub_failed`, return 1, the vendor is never started) when the listing
# cannot be trusted: no temp file; `env -0` or `sed` fails (PIPESTATUS, captured
# on the very next statement; a platform without `env -0` refuses rather than
# leaks; sed exits 3 on an entry lacking `=`); the listing is empty or missing;
# any name is empty; the listing's last byte is not NUL; or the output ends in
# an unterminated record (`env -0` NUL-terminates every entry, and `sed -z`
# preserves a missing final NUL, so newline-framed or truncated output is
# refused). The listing file is 0600 in the 0700 helper dir and removed on every
# path. The listing check needs `env`, `sed`, `tail` and `od` on PATH: a caller
# with a stripped PATH that lacks one of them gets `env_scrub_failed` (refused,
# never a silent skip). The allowlist and core comparisons are case-sensitive
# even when the caller has `nocasematch` enabled (the caller's state is restored).
#
# shellcheck disable=SC2034
# The ten VENDOR_INVOKE_* globals are this library's public output contract,
# read by the sourcing caller (see `second_review_failure_json` in
# scripts/run_second_review.sh). shellcheck cannot follow a `source` back into
# the consumer, so it reports every one of them as unused. Scoped to the whole
# file deliberately: they are assigned on ~15 lines and a per-line directive on
# each would read as noise rather than as one contract.
#
# Known cost, verified rather than assumed (shellcheck 0.11.0): a file-level
# directive placed before the first command applies to the whole file, so
# SC2034 is suppressed on function-locals here too — an unused `local` in this
# file will NOT be reported. That is the price of the one-contract comment
# above, accepted knowingly. If this file grows logic where an unused local is
# a plausible bug, narrow this to per-line directives on the assignments
# instead of leaving the blind spot in place.

# ── One shared timeout implementation (ADR-1643 AD-5.3) — do not add a second ─
# shellcheck source=scripts/oversight/run_with_retry.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/run_with_retry.sh"

_VENDOR_INVOKE_TMPDIR=""
_VENDOR_INVOKE_TRAP_INSTALLED=""

# Per-vendor prompt byte ceilings (#1718). Read-only defaults; env may only lower.
# agy: observed silent truncation near 270 KB / ~68k input tokens (#1718); 180,000
# B stays under it even at a dense 3.0 B/token.
_VENDOR_INVOKE_DEFAULT_MAX_BYTES_AGY=180000
# codex: its turn/start API rejects input over 1,048,576 characters loudly
# (#1384, CODEX_MAX_INPUT_CHARS in scripts/framework/validate_agents.sh). Bytes are
# >= characters, so this never admits a prompt codex would reject on length. It is
# a deterministic-classification bound, NOT a truncation bound.
_VENDOR_INVOKE_DEFAULT_MAX_BYTES_CODEX=1048576

# Codex model pin defaults (#2616) — assigned only from a valid scripts/framework/codex-pin.conf
# (_vendor_invoke_load_codex_pin_conf, #2631 S3 D2); empty otherwise, which the launch refuses.
_VENDOR_INVOKE_DEFAULT_CODEX_MODEL=""
_VENDOR_INVOKE_DEFAULT_CODEX_EFFORT=""
_VENDOR_INVOKE_PIN_CONF_STATUS="missing"   # ok | missing | invalid

# --- D2 conf path (#2631 S3): builtins only, so neither PATH nor CDPATH picks the conf ---
_vi_d="${BASH_SOURCE[0]}"
[[ "$_vi_d" == */* ]] && _vi_d="${_vi_d%/*}" || _vi_d=.
_vi_d="${_vi_d:-/}"
[[ "$_vi_d" == /* ]] || _vi_d="./$_vi_d"
_vi_r="$(CDPATH='' builtin cd -P -- "$_vi_d/../.." && builtin pwd -P)" || _vi_r=""
_VENDOR_INVOKE_CODEX_PIN_CONF=""
if [[ -n "$_vi_r" ]]; then _VENDOR_INVOKE_CODEX_PIN_CONF="$_vi_r/framework/codex-pin.conf"; fi
unset _vi_d _vi_r
# --- end D2 conf path ---

# Set by _vendor_invoke_resolve_ceiling (not via command substitution, so they
# survive in the caller's shell).
_VENDOR_INVOKE_CEILING=""
_VENDOR_INVOKE_CEILING_LOWERED_BY=""
# Set by _vendor_invoke_resolve_codex_pin (same reason: no command substitution).
_VENDOR_INVOKE_PIN_MODEL=""
_VENDOR_INVOKE_PIN_EFFORT=""

# _vendor_invoke_resolve_ceiling <vendor> — the ONLY implementation of the
# lower-only clamp. Sets _VENDOR_INVOKE_CEILING and, when an env var lowered it,
# _VENDOR_INVOKE_CEILING_LOWERED_BY (the variable's name). Returns 1 for an
# unknown vendor. Falling back to the default on a bad value is the stronger
# setting, so ignoring it is safe; it is never silent.
_vendor_invoke_resolve_ceiling() {
    local vendor="$1" default env_name env_val
    _VENDOR_INVOKE_CEILING=""
    _VENDOR_INVOKE_CEILING_LOWERED_BY=""
    case "$vendor" in
        agy)   default="$_VENDOR_INVOKE_DEFAULT_MAX_BYTES_AGY";   env_name="VENDOR_INVOKE_MAX_BYTES_AGY" ;;
        codex) default="$_VENDOR_INVOKE_DEFAULT_MAX_BYTES_CODEX"; env_name="VENDOR_INVOKE_MAX_BYTES_CODEX" ;;
        *) return 1 ;;
    esac
    _VENDOR_INVOKE_CEILING="$default"
    env_val="${!env_name:-}"
    [[ -z "$env_val" ]] && return 0
    if [[ "$env_val" =~ ^[1-9][0-9]*$ && ${#env_val} -le 18 ]] && (( env_val <= default )); then
        if (( env_val < default )); then
            _VENDOR_INVOKE_CEILING="$env_val"
            _VENDOR_INVOKE_CEILING_LOWERED_BY="$env_name"
        fi
    else
        printf -v env_val '%q' "${env_val:0:64}"
        echo "vendor_invoke: ignoring ${env_name}=${env_val} — may only lower the ${default}-byte ceiling" >&2
    fi
    return 0
}

# vendor_invoke_max_bytes <vendor> — print the effective prompt ceiling in bytes.
# Prints nothing and returns 1 for an unknown vendor.
vendor_invoke_max_bytes() {
    _vendor_invoke_resolve_ceiling "$1" || return 1
    printf '%s\n' "$_VENDOR_INVOKE_CEILING"
}

# _vendor_invoke_init_tmpdir — create the one per-process temp dir (idempotent).
# mktemp -d (not mkdir -p on a $$-suffixed path): mode 0700 regardless of the
# caller's umask, and it never silently reuses a directory another local user
# pre-created at a predictable name — mkdir -p would do both of those wrong.
#
# Called eagerly at the bottom of this file (source time), not only lazily
# from vendor_invoke()/vendor_invoke_tmpfile(). Reason: `prompt_file=$(vendor_invoke_tmpfile)`
# runs in a command-substitution SUBSHELL, and bash's own optimization for a
# subshell whose last command is a plain external command (here, the trailing
# `mktemp` in vendor_invoke_tmpfile) replaces that subshell process via exec()
# instead of forking — so any EXIT/INT/TERM trap installed inside it is never
# run, because the bash instance that would run it is gone. mktemp's name is
# unpredictable per call, so if initialization happened for the first time
# inside such a subshell, each subshell would mint its own directory and none
# of them would ever be cleaned up (verified empirically: two distinct
# directories leaked using the naive lazy-only approach). Initializing once at
# source time — never inside a subshell, since `source` runs in the caller's
# own shell — establishes one directory and one real, live trap before any
# subshell exists; later lazy calls from within subshells then see the
# directory already created and skip straight past both the mktemp and the
# trap-install (the idempotency guards below), so they never attempt to
# install a trap of their own in the first place.
_vendor_invoke_init_tmpdir() {
    if [[ -z "$_VENDOR_INVOKE_TMPDIR" || ! -d "$_VENDOR_INVOKE_TMPDIR" ]]; then
        _VENDOR_INVOKE_TMPDIR="$(mktemp -d "${TMPDIR:-/tmp}/hos_vendor_invoke.XXXXXX")"
    fi
    _vendor_invoke_install_trap
}

# _vendor_invoke_install_trap — chain onto any existing EXIT/INT/TERM handler
# rather than clobbering it (D-6). Idempotent: installs at most once per
# process, even if the helper is sourced or called more than once.
#
# `trap -p SIG` always prints its command already shell-quoted, e.g.
# `trap -- 'echo '\''hi'\''' EXIT`. Recovering the literal command by stripping
# quotes with a regex breaks the moment the original command itself contains a
# quote (verified: a pre-existing `trap "echo 'hi'" EXIT` produced a
# syntactically broken composed trap under the old sed-based extraction, and
# NEITHER the original handler NOR the new cleanup ran). Instead, strip only
# the fixed `trap -- ` prefix and ` SIG` suffix — both literal, never part of
# the quoted payload — and let the shell itself unquote the remainder via
# `eval printf '%s'`, which is quote-syntax-safe by construction.
#
# KNOWN RESIDUAL CASE (considered, not missed): chaining cannot save a
# pre-existing handler that itself ends in `exit` — the shell leaves before
# reaching `${cleanup}`, and the temp dir survives until the OS reaps /tmp.
# Prepending cleanup instead would merely move the loss to the other handler,
# which is the one the caller wrote and therefore the one that must win. The
# leak is bounded (one dir of prompt/stdout files, mode 0700) and this helper
# is the only writer, so the trade is deliberate.
_vendor_invoke_install_trap() {
    [[ -n "$_VENDOR_INVOKE_TRAP_INSTALLED" ]] && return 0
    _VENDOR_INVOKE_TRAP_INSTALLED=1
    local sig existing_raw existing q cleanup
    # %q-quote the path (CWE-78, #2564 bounce F2): it is baked into trap source
    # text, and TMPDIR is caller-controlled, so a `$(cmd)` or backtick in it
    # would otherwise execute when the trap fires. %q yields a shell-safe word.
    printf -v q '%q' "$_VENDOR_INVOKE_TMPDIR"
    cleanup="rm -rf -- ${q}"
    for sig in EXIT INT TERM; do
        existing_raw="$(trap -p "$sig")"
        if [[ -n "$existing_raw" ]]; then
            existing="${existing_raw#trap -- }"
            existing="${existing%" $sig"}"
            existing="$(eval "printf '%s' $existing")"
            # shellcheck disable=SC2064  # expansion at install time is required,
            # not accidental: $_VENDOR_INVOKE_TMPDIR is per-process and is baked
            # into the handler here so the trap still names the right directory
            # if the variable is later unset or reassigned. Deferring expansion
            # (single quotes) would be the bug.
            trap "${existing}; ${cleanup}" "$sig"
        else
            # shellcheck disable=SC2064  # same rationale as above.
            trap "${cleanup}" "$sig"
        fi
    done
}

# vendor_invoke_tmpfile — mktemp a file under the shared per-process dir.
vendor_invoke_tmpfile() {
    _vendor_invoke_init_tmpdir
    mktemp "$_VENDOR_INVOKE_TMPDIR/vi.XXXXXX"
}

# The credential-shaped patterns (ERE), defined ONCE (#2631 item 2). They serve two
# uses that must never drift apart: _vendor_invoke_process_stderr redacts every match
# from the stderr tail, and _vendor_invoke_codex_config_valid treats a model value
# containing a match as invalid. The list is printed (one pattern per line) from SOURCE
# LITERALS on every call and is never held in a variable: an inherited or pre-set
# variable of any name cannot alter it, and the redaction interpolates these into a sed
# program, so a tampered list would be code execution (CWE-78, GNU sed `e` flag).
_vendor_invoke_cred_patterns() {
    printf '%s\n' \
        'gh[pousr]_[A-Za-z0-9]{20,}' \
        'github_pat_[A-Za-z0-9_]{20,}' \
        'sk-[A-Za-z0-9_-]{20,}' \
        'AKIA[0-9A-Z]{16}' \
        'ey[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.' \
        '[Bb]earer +[A-Za-z0-9._-]{12,}'
}

# _vendor_invoke_is_credential TEXT — true iff TEXT contains a credential-shaped
# substring (same unanchored semantics as the redaction). The caller owns case
# sensitivity (the codex pin path runs with nocasematch cleared).
_vendor_invoke_is_credential() {
    local p pats
    # Fail closed (CWE-754): a list that cannot be produced means "credential-shaped".
    pats="$(_vendor_invoke_cred_patterns)" || return 0
    [[ -n "$pats" ]] || return 0
    while IFS= read -r p; do
        [[ "$1" =~ $p ]] && return 0
    done <<< "$pats"
    return 1
}

# _vendor_invoke_sanitize_header_lines TEXT [force] — #2631 item 7 (CWE-532, codex only):
# prints TEXT with the value of every `model:` / `reasoning effort:` key line (the
# parser's key detection, after SGR strip and one trailing CR) replaced by `<invalid>`
# when the value fails validation; valid lines are untouched. A line whose SGR escapes
# exceed _VENDOR_INVOKE_SGR_CAP cannot be read and is replaced whole. A value longer
# than 1024 bytes is invalid without being trimmed (linear cost). The raw value is
# never copied. With a second argument `force` (a NUL was seen in the stderr, so no value
# can be trusted even if it validates once stripped, #2631 CWE-532) EVERY key line is
# replaced. Callers pass the already-bounded last-10-lines text.
# #2631 items 9 (CWE-532): EVERY line is emitted SGR-stripped (never raw), so the later
# whitespace-collapse + credential redaction in _vendor_invoke_process_stderr sees a token
# that escapes had split (`sk-abc\e[0mdef...`) rejoined; no ESC byte of a valid line
# reaches the tail. A `model rerouted:` line has its target validated by the parser's own
# helper (_vendor_invoke_reroute_target + _vendor_invoke_codex_config_valid) and prints
# `model rerouted: <invalid>` when the target fails; in `force` mode every reroute target is
# `<invalid>`. Cost stays linear: one bounded strip and one extraction per line.
_vendor_invoke_sanitize_header_lines() {
    local LC_ALL=C
    local line plain n capped key v
    # #2631 item 18 (CWE-532): the shared extractor's out-variable is function-scoped and
    # explicitly non-exported, so a caller that exported this name never leaks a raw target.
    local _VENDOR_INVOKE_RR_TARGET=""
    declare +x _VENDOR_INVOKE_RR_TARGET
    local sgr=$'\e\\[[0-9;:]*m'
    while IFS= read -r line; do
        plain="$line"
        [[ "$plain" == *$'\r' ]] && plain="${plain:0:${#plain}-1}"
        capped=0 n=0
        while [[ "$plain" == *$'\e'* && "$plain" =~ $sgr ]]; do
            if [[ "$n" -ge "$_VENDOR_INVOKE_SGR_CAP" ]]; then capped=1; break; fi
            plain="${plain/"${BASH_REMATCH[0]}"/}"
            n=$((n + 1))
        done
        if [[ "$capped" -eq 1 ]]; then
            printf '%s\n' "<invalid>"
            continue
        fi
        if [[ "$plain" == "model rerouted:"* ]]; then
            if [[ -z "${2:-}" ]]; then
                _vendor_invoke_reroute_target "$plain"
                _vendor_invoke_codex_config_valid "$_VENDOR_INVOKE_RR_TARGET" "x" \
                    && { printf '%s\n' "$plain"; continue; }
            fi
            printf '%s\n' "model rerouted: <invalid>"
            continue
        fi
        key=""
        if [[ "$plain" == model:* ]]; then key="model:"
        elif [[ "$plain" == "reasoning effort:"* ]]; then key="reasoning effort:"; fi
        if [[ -z "$key" ]]; then
            printf '%s\n' "$plain"
            continue
        fi
        v="${plain#"$key"}"
        if [[ ${#v} -gt 1024 ]]; then
            v=""
        else
            v="${v#"${v%%[![:blank:]]*}"}"
            v="${v%"${v##*[![:blank:]]}"}"
        fi
        if [[ -n "${2:-}" ]]; then
            :
        elif [[ "$key" == "model:" ]]; then
            _vendor_invoke_codex_config_valid "$v" "x" && { printf '%s\n' "$plain"; continue; }
        else
            _vendor_invoke_codex_config_valid "x" "$v" && { printf '%s\n' "$plain"; continue; }
        fi
        printf '%s\n' "${key} <invalid>"
    done <<< "$1"
}

# _vendor_invoke_process_stderr RAW_TEXT [codex|codex-nul] — D-5: last 10 lines -> (codex only:
# malformed model / effort header values replaced by `<invalid>`, #2631 item 7) ->
# collapse all whitespace runs to single spaces -> redact known secret patterns
# (_vendor_invoke_cred_patterns) -> encode remaining C0/DEL control bytes as `?` (#2631
# item 19) -> $HOME replacement -> truncate to 500 bytes with a trailing ellipsis.
# Order matters: truncating before redacting can split a token into something the
# patterns no longer match.
_vendor_invoke_process_stderr() {
    local raw="$1" tail p pats force=""
    local -a sed_args=()
    [[ -z "$raw" ]] && return 0
    # Fail safe (CWE-754): with no redaction list, withhold the tail rather than emit it raw.
    pats="$(_vendor_invoke_cred_patterns)" || pats=""
    if [[ -z "$pats" ]]; then
        printf '%s' "[stderr withheld: redaction list unavailable]"
        return 0
    fi
    tail="$(printf '%s' "$raw" | tail -n 10)"
    if [[ "${2:-}" == "codex" || "${2:-}" == "codex-nul" ]]; then
        [[ "$2" == "codex-nul" ]] && force=force
        tail="$(_vendor_invoke_sanitize_header_lines "$tail" "$force")"
    fi
    tail="$(printf '%s' "$tail" | tr -s '[:space:]' ' ')"
    while IFS= read -r p; do
        sed_args+=(-e "s/${p}/[REDACTED]/g")
    done <<< "$pats"
    tail="$(printf '%s' "$tail" | sed -E "${sed_args[@]}")"
    # #2631 item 19 (CWE-117/150): every control byte left after the collapse (bare ESC, CSI/OSC
    # bodies, BEL, BS, DEL, other C0) becomes a visible `?`. Deliberately NOT a backslash escape:
    # `\033` would turn back into a control at an `echo -e` sink. Done AFTER redaction so the
    # patterns see exactly the text they see today (redaction is no weaker), and BEFORE the
    # truncation so the 500-byte bound counts the final text.
    tail="$(printf '%s' "$tail" | LC_ALL=C tr '\000-\037\177' '?')"
    tail="${tail//$HOME/~}"
    if [[ ${#tail} -gt 500 ]]; then
        tail="${tail:0:499}…"
    fi
    printf '%s' "$tail"
}

# _vendor_invoke_is_arg_parse_error TEXT — narrow, bounded signature match for
# "the CLI rejected its own flags" (ADR-1683 gap in the rc-classification
# table: a Go-style flag package returns rc=2 with EMPTY stdout on a bad flag,
# which the ADR's literal rule would otherwise misclassify as `vendor`). Only
# fires alongside rc=2 AND empty stdout (checked by the caller) — this is not a
# general stderr-sniffing heuristic.
_vendor_invoke_is_arg_parse_error() {
    printf '%s' "$1" | grep -qE 'flag needs an argument|flag provided but not defined|^Usage of '
}

# The fixed core of the scrub policy (#2429 item 4): always removed, independent of
# the pattern pass. Assigned unconditionally from source literals on every `source` (no
# `declare -p` guard): a guard would accept an inherited variable of this name and silently
# replace the core set with caller-controlled text (#2631).
_VENDOR_INVOKE_CORE_SCRUB=(
    GH_TOKEN GITHUB_TOKEN GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN
    CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
    HOS_WORKER_PEM HOS_OVERSEER_PEM HOS_HUMAN_PEM
    GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS GIT_ASKPASS SSH_ASKPASS SSH_AUTH_SOCK
)

# _vendor_invoke_is_core NAME — true iff NAME is in the fixed core scrub set.
# Exact, case-sensitive compare whatever the caller's `nocasematch` is.
_vendor_invoke_is_core() {
    local c had_nocase=0 rc=1
    shopt -q nocasematch && had_nocase=1
    shopt -u nocasematch
    for c in "${_VENDOR_INVOKE_CORE_SCRUB[@]}"; do
        if [[ "$c" == "$1" ]]; then rc=0; break; fi
    done
    if [[ "$had_nocase" -eq 1 ]]; then shopt -s nocasematch; fi
    return "$rc"
}

# _vendor_invoke_matches_pattern NAME — true iff NAME matches one of the
# credential-shaped patterns (policy step 3). nocasematch gives the
# case-insensitive match; it is saved and restored on every path, and LC_ALL=C is
# local to this function so case folding is locale-independent.
_vendor_invoke_matches_pattern() {
    local LC_ALL=C had_nocase=0 rc=1
    shopt -q nocasematch && had_nocase=1
    shopt -s nocasematch
    case "$1" in
        *TOKEN*|*SECRET*|*PASSWORD*|*PASSWD*|*PEM*|ANTHROPIC_*|GITHUB_*|GH_*|*_KEY|*_CREDENTIALS)
            rc=0 ;;
        GIT_CONFIG_KEY_*|GIT_CONFIG_VALUE_*|*_ACCESS_KEY_ID|*_PAT|*DATABASE_URL|BASH_FUNC_*)
            rc=0 ;;
        NPM_CONFIG_*_AUTH*)
            rc=0 ;;
    esac
    if [[ "$had_nocase" -eq 1 ]]; then shopt -s nocasematch; else shopt -u nocasematch; fi
    return "$rc"
}

# _vendor_invoke_scrub_names — the ONLY implementation of the credential policy
# (#2429 item 4; see the header). Fills the global array
# _VENDOR_INVOKE_SCRUB_NAMES (reset on every call) with the names of inherited
# environment entries to remove from the vendor's environment. No eval; no values
# are stored or printed. Returns 1 (fail closed) on any doubt about the listing.
_vendor_invoke_scrub_names() {
    # The allowlist and core comparisons must be case-SENSITIVE even if the caller
    # enabled `nocasematch`: disable it for the duration and restore it on the one
    # return path below.
    local had_nocase=0 rc=0
    shopt -q nocasematch && had_nocase=1
    shopt -u nocasematch
    _vendor_invoke_scrub_names_impl || rc=$?
    if [[ "$had_nocase" -eq 1 ]]; then shopt -s nocasematch; fi
    return "$rc"
}

_vendor_invoke_scrub_names_impl() {
    _VENDOR_INVOKE_SCRUB_NAMES=()
    local listing name="" last
    local -a pst
    listing="$(mktemp "$_VENDOR_INVOKE_TMPDIR/vi.XXXXXX")" || return 1
    # Names only (#2564 S2, ADR-1683 D-9): sed strips every value before it reaches
    # the file. LC_ALL=C is mandatory: under UTF-8 `.` skips invalid bytes and would
    # leave value bytes behind. `/=/!Q 3` exits 3 on a record lacking `=`. The `=`
    # is kept (`s/=.*/=/`) so an unterminated final record such as `=leak` cannot
    # shrink to zero bytes and hide its missing NUL; it is stripped when read below.
    env -0 2>/dev/null | LC_ALL=C sed -z -e '/=/!Q 3' -e 's/=.*/=/' > "$listing"
    pst=("${PIPESTATUS[@]}")
    if [[ "${pst[0]:-1}" -ne 0 || "${pst[1]:-1}" -ne 0 || ! -s "$listing" ]]; then
        rm -f "$listing"
        return 1
    fi
    # `env -0` NUL-terminates EVERY entry and `sed -z` preserves a missing final NUL,
    # so the last byte must be NUL. An unterminated record such as `A=1\0=leak`
    # leaves a 1-byte `=` after sed, so this check and the post-loop remainder check
    # each refuse it independently (defence in depth, ADR-1683 D-9).
    # Any failure of tail/od yields a non-matching string and refuses.
    last="$(tail -c 1 "$listing" 2>/dev/null | od -An -tx1 2>/dev/null)"
    last="${last//[[:space:]]/}"
    if [[ "$last" != "00" ]]; then
        rm -f "$listing"
        return 1
    fi
    # Every record read below is therefore complete.
    while IFS= read -r -d '' name; do
        name="${name%=}"
        if [[ -z "$name" ]]; then
            rm -f "$listing"
            return 1
        fi
        case "$name" in
            OPENAI_API_KEY|CODEX_API_KEY|GEMINI_API_KEY|GOOGLE_API_KEY|GOOGLE_APPLICATION_CREDENTIALS)
                continue ;;
        esac
        if _vendor_invoke_is_core "$name" || _vendor_invoke_matches_pattern "$name"; then
            _VENDOR_INVOKE_SCRUB_NAMES+=("$name")
        fi
    done < "$listing"
    rm -f "$listing"
    # A non-empty remainder is an unterminated trailing record (newline-framed or
    # truncated output): refuse.
    [[ -z "$name" ]] || return 1
    return 0
}

# _vendor_invoke_nocase_isolated FUNC ARGS... — runs FUNC with `nocasematch` cleared
# and restores the caller's state on the one return path (#2631 item 3, CWE-178). Every
# [[ =~ ]] / [[ == ]] / case on the codex pin path is case-sensitive whatever the
# caller's shell option is; the public pin functions below are thin wrappers over
# `_impl` bodies through this.
_vendor_invoke_nocase_isolated() {
    local had_nocase=0 rc=0
    shopt -q nocasematch && had_nocase=1
    shopt -u nocasematch
    "$@" || rc=$?
    if [[ "$had_nocase" -eq 1 ]]; then shopt -s nocasematch; fi
    return "$rc"
}

# _vendor_invoke_load_codex_pin_conf — sets _VENDOR_INVOKE_DEFAULT_CODEX_MODEL/_EFFORT and
# _VENDOR_INVOKE_PIN_CONF_STATUS (ok | missing | invalid) from the conf at
# _VENDOR_INVOKE_CODEX_PIN_CONF; returns 0 always (#2631 S3 D1/D2). The file is DATA:
# bash builtins only, no subprocess, never sourced. Grammar (TD-2631-S3 D1), invalid as a
# whole on any breach: 1..4096 bytes; every byte \t, \n or 0x20-0x7E; last byte \n; each
# line empty, a `#` comment, `model=<v>` or `effort=<v>`; exactly one of each. The
# credential-shape check is NOT grammar (it stays in _vendor_invoke_codex_config_valid).
_vendor_invoke_load_codex_pin_conf() {
    _vendor_invoke_nocase_isolated _vendor_invoke_load_codex_pin_conf_impl
    return 0
}

_vendor_invoke_load_codex_pin_conf_impl() {
    local LC_ALL=C
    local p="$_VENDOR_INVOKE_CODEX_PIN_CONF" c="" line="" rest="" model="" effort="" n_model=0 n_effort=0
    local byte_re=$'^[\t\n -~]+$' model_re='^model=([A-Za-z0-9][A-Za-z0-9._:-]{0,127})$' effort_re='^effort=([a-z]{1,32})$'
    _VENDOR_INVOKE_DEFAULT_CODEX_MODEL=""
    _VENDOR_INVOKE_DEFAULT_CODEX_EFFORT=""
    _VENDOR_INVOKE_PIN_CONF_STATUS="missing"
    [[ -n "$p" && -f "$p" && ! -L "$p" ]] || return 0
    _VENDOR_INVOKE_PIN_CONF_STATUS="invalid"
    # read -d '' returns 0 only when it found a NUL delimiter, i.e. the file holds a NUL.
    if IFS= read -r -d '' c 2>/dev/null < "$p"; then return 0; fi
    [[ ${#c} -ge 1 && ${#c} -le 4096 ]] || return 0
    [[ "$c" =~ $byte_re ]] || return 0
    [[ "${c: -1}" == $'\n' ]] || return 0
    rest="$c"
    while [[ -n "$rest" ]]; do
        line="${rest%%$'\n'*}"
        rest="${rest#*$'\n'}"
        if [[ -z "$line" || "${line:0:1}" == "#" ]]; then
            :
        elif [[ "$line" =~ $model_re ]]; then
            model="${BASH_REMATCH[1]}"; n_model=$((n_model + 1))
        elif [[ "$line" =~ $effort_re ]]; then
            effort="${BASH_REMATCH[1]}"; n_effort=$((n_effort + 1))
        else
            return 0
        fi
    done
    [[ "$n_model" -eq 1 && "$n_effort" -eq 1 ]] || return 0
    _VENDOR_INVOKE_DEFAULT_CODEX_MODEL="$model"
    _VENDOR_INVOKE_DEFAULT_CODEX_EFFORT="$effort"
    _VENDOR_INVOKE_PIN_CONF_STATUS="ok"
    return 0
}

_vendor_invoke_load_codex_pin_conf

# _vendor_invoke_resolve_codex_pin — the ONLY place the effective Codex pin is resolved
# (#2631 S2): sets _VENDOR_INVOKE_PIN_MODEL / _VENDOR_INVOKE_PIN_EFFORT from
# ${HOS_CODEX_MODEL-default} / ${HOS_CODEX_EFFORT-default}. Resolves only, never
# validates, always returns 0. The codex launch and vendor_invoke_codex_pin share it, so
# launch and the second-review record binding cannot drift apart.
_vendor_invoke_resolve_codex_pin() {
    _VENDOR_INVOKE_PIN_MODEL="${HOS_CODEX_MODEL-$_VENDOR_INVOKE_DEFAULT_CODEX_MODEL}"
    _VENDOR_INVOKE_PIN_EFFORT="${HOS_CODEX_EFFORT-$_VENDOR_INVOKE_DEFAULT_CODEX_EFFORT}"
    return 0
}

# vendor_invoke_codex_pin — print the effective, VALIDATED Codex pin as one line,
# `<model> <effort>`, and return 0. An invalid pin prints nothing (stdout or stderr: the
# value may be credential-shaped) and returns 1, or 3 when the conf itself is missing or
# invalid (a conf fault; #2631 S3 D2 item 3). Used by the second-review record binding
# (#2631 S2).
vendor_invoke_codex_pin() {
    local cfg_rc=0
    _vendor_invoke_resolve_codex_pin
    _vendor_invoke_codex_config_valid "$_VENDOR_INVOKE_PIN_MODEL" "$_VENDOR_INVOKE_PIN_EFFORT" || cfg_rc=$?
    if [[ "$cfg_rc" -ne 0 ]]; then
        # 3 names a conf fault (the resolver's token is this status, S2 D9.3): the conf is not
        # ok AND the failing value came from it (its variable is unset). Anything else is 1.
        if [[ "$_VENDOR_INVOKE_PIN_CONF_STATUS" != "ok" ]] \
            && { [[ "$cfg_rc" -eq 1 && -z "${HOS_CODEX_MODEL+x}" ]] \
                || [[ "$cfg_rc" -eq 2 && -z "${HOS_CODEX_EFFORT+x}" ]]; }; then
            return 3
        fi
        return 1
    fi
    printf '%s %s\n' "$_VENDOR_INVOKE_PIN_MODEL" "$_VENDOR_INVOKE_PIN_EFFORT"
}

# _vendor_invoke_codex_config_valid MODEL EFFORT — the #2616 charset/length check.
# LC_ALL=C so ranges are ASCII and ${#x} counts bytes. Bash builtins only. Return 1:
# the model is invalid (empty, >128 bytes, outside the charset, or credential-shaped per
# _vendor_invoke_cred_patterns, #2631 item 2); 2: the effort is invalid. Case-sensitive
# whatever the caller's nocasematch is.
_vendor_invoke_codex_config_valid() {
    _vendor_invoke_nocase_isolated _vendor_invoke_codex_config_valid_impl "$@"
}

_vendor_invoke_codex_config_valid_impl() {
    local LC_ALL=C
    [[ -n "$1" && ${#1} -le 128 && "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._:-]*$ ]] || return 1
    _vendor_invoke_is_credential "$1" && return 1
    [[ -n "$2" && ${#2} -le 32 && "$2" =~ ^[a-z]+$ ]] || return 2
    return 0
}

# _vendor_invoke_parse_served RAW_STDERR — sets VENDOR_INVOKE_SERVED_MODEL/_EFFORT
# and _VENDOR_INVOKE_SERVED_MISMATCH from the first `model: X` / `reasoning effort: X`
# lines of codex's session header. Whether a field was REPORTED is tracked apart from
# its value (#2616 F1): the string "unreported" is also a legal reported value, so it
# is never used as a missing-marker in a comparison. The KEY is detected apart from the
# value (#2616 r5/r6): a line starting with exactly `model:` / `reasoning effort:`
# (then anything, possibly nothing, blank or not) is a reported field; leading blanks of
# the remainder are stripped. An explicitly empty value is reported-and-invalid, not
# absent, and `model:x` is the reported value `x` (human ruling: a mismatch then fails
# closed). `models: x`, `model : x`, ` model: x` and `Model: x` are not the key.
# LC_ALL=C is pinned for the whole parse (#2616 r7, CWE-20): under a UTF-8 locale `.` in
# `^model:(.*)$` skips an invalid multibyte byte, so `model:\xff` would fail to match and
# be read as absent (accepted); byte semantics make every byte match and reach validation.
#   not reported        -> "unreported", accepted (ruled acceptable residual)
#   reported, valid     -> the value; mismatch iff it differs from the requested pin
#   reported, invalid   -> the fixed sentinel "<invalid>" (outside the model charset,
#                          the raw value is NEVER copied anywhere); always a mismatch
# When the stderr has `--------` separator lines, only lines before the SECOND one are
# candidates for the header fields (0.177.0 echoes the prompt after the header); with
# none (stubs) all are.
# SGR colour escapes are stripped from every line before matching, so coloured labels and
# values are read like plain ones (#2616 r8).
# A line starting with `model rerouted: <from> -> <to>` ANYWHERE in the stderr (codex
# 0.177.0 prints it mid-turn, after the header) is a mismatch (fail closed, even if <to>
# equals the pin); <to> (text after the last ` -> `) becomes SERVED_MODEL if it passes the
# charset check, else `<invalid>` (unparsable too). This scan never stops early.
# Cost is bounded (#2616 r9, CWE-407): the echoed prompt is untrusted and the parse runs
# after with_timeout, so lines past the header that do not contain `rerouted` are skipped
# outright, and at most _VENDOR_INVOKE_SGR_CAP (32) escapes are stripped per line. If SGR
# escapes remain at the cap the line FAILS CLOSED, never accepted, no raw text copied: any
# header line sets the mismatch flag; a post-header `rerouted` line is a reroute with the
# `<invalid>` served model. SGR parameters may use `:` (colon-form, `ESC[38:2::255:0:0m`).
# The reroute target is extracted linearly (#2616 r11, CWE-407): a `model rerouted:` line
# longer than _VENDOR_INVOKE_REROUTE_MAX (512) bytes is a reroute with the `<invalid>`
# served model and is never expanded; shorter lines take the text after the last ` -> `.
# Case-sensitive whatever the caller's nocasematch is, caller state restored (#2631 item 3).
# A credential-shaped model or reroute target is `<invalid>` (#2631 item 2).
# (Residual: an escape spliced inside the word `rerouted` on a post-header line is not seen
# by this parser. Codex is launched with NO_COLOR=1 and FORCE_COLOR / CLICOLOR_FORCE
# removed, so the source does not colour; the parser still fails closed on what it sees.)
_VENDOR_INVOKE_SGR_CAP=32
_VENDOR_INVOKE_REROUTE_MAX=512
# #2631 item 10 (CWE-770): codex stderr bytes kept on disk and read back (16 MiB).
_VENDOR_INVOKE_STDERR_CAP=16777216
# #2631 item 10: after the vendor returns, wait at most this many 0.1 s polls (2 s) for the
# stderr reader; a descendant holding stderr open cannot extend vendor_invoke past it.
_VENDOR_INVOKE_STDERR_REAP_POLLS=20

# _vendor_invoke_reroute_target LINE — the ONE extraction of a `model rerouted: <a> -> <b>`
# target, shared by _vendor_invoke_parse_served and _vendor_invoke_sanitize_header_lines
# (#2631 item 9) so they can never disagree. LINE is already CR- and SGR-stripped. Sets
# _VENDOR_INVOKE_RR_TARGET (which each caller declares local and non-exported, #2631 item 18) to the blank-trimmed text after the last ` -> `, or "" when the
# line is longer than _VENDOR_INVOKE_REROUTE_MAX or has no ` -> ` (never expanded).
_vendor_invoke_reroute_target() {
    local t=""
    if [[ "${#1}" -le "$_VENDOR_INVOKE_REROUTE_MAX" && "$1" == *" -> "* ]]; then
        t="${1##* -> }"
        t="${t#"${t%%[![:blank:]]*}"}"
        t="${t%"${t##*[![:blank:]]}"}"
    fi
    _VENDOR_INVOKE_RR_TARGET="$t"
}
_vendor_invoke_parse_served() {
    _vendor_invoke_nocase_isolated _vendor_invoke_parse_served_impl "$@"
}

_vendor_invoke_parse_served_impl() {
    local LC_ALL=C
    local line m="" e="" capped=0 n=0 seps=0 m_seen=0 e_seen=0 in_header=1 rr_seen=0 rr=""
    # #2631 item 18 (CWE-532): function-scoped and non-exported (see the sanitiser).
    local _VENDOR_INVOKE_RR_TARGET=""
    declare +x _VENDOR_INVOKE_RR_TARGET
    local sgr=$'\e\\[[0-9;:]*m'
    VENDOR_INVOKE_SERVED_MODEL="unreported"
    VENDOR_INVOKE_SERVED_EFFORT="unreported"
    _VENDOR_INVOKE_SERVED_MISMATCH=0
    while IFS= read -r line; do
        # One trailing CR (linear glob test; `${line%$'\r'}` is super-linear on long lines).
        [[ "$line" == *$'\r' ]] && line="${line:0:${#line}-1}"
        # Past the header only a line naming `rerouted` can matter (linear glob test); every
        # other echoed-prompt line (untrusted) skips the strip and the match entirely.
        if [[ "$in_header" -eq 0 && "$line" != *rerouted* ]]; then continue; fi
        # Strip SGR colour escapes (pure bash, only on lines that carry an ESC), at most
        # _VENDOR_INVOKE_SGR_CAP escapes per line so the cost stays linear (#2616 r9).
        capped=0 n=0
        while [[ "$line" == *$'\e'* && "$line" =~ $sgr ]]; do
            if [[ "$n" -ge "$_VENDOR_INVOKE_SGR_CAP" ]]; then capped=1; break; fi
            line="${line/"${BASH_REMATCH[0]}"/}"
            n=$((n + 1))
        done
        if [[ "$capped" -eq 1 ]]; then
            # Cap exhausted, escapes remain: never accept. Header line -> mismatch flag;
            # post-header `rerouted` line -> a reroute with an unparsable target (<invalid>).
            if [[ "$in_header" -eq 1 ]]; then
                _VENDOR_INVOKE_SERVED_MISMATCH=1
            elif [[ "$rr_seen" -eq 0 ]]; then
                rr_seen=1 rr=""
            fi
            continue
        fi
        # Reroute notices may appear anywhere in the turn: this scan never breaks early.
        if [[ "$rr_seen" -eq 0 && "$line" =~ ^model\ rerouted:(.*)$ ]]; then
            rr_seen=1
            _vendor_invoke_reroute_target "$line"
            rr="$_VENDOR_INVOKE_RR_TARGET"
        fi
        [[ "$in_header" -eq 1 ]] || continue
        if [[ "$line" == "--------" ]]; then
            seps=$((seps + 1))
            [[ "$seps" -ge 2 ]] && in_header=0
            continue
        fi
        if [[ "$m_seen" -eq 0 && "$line" =~ ^model:(.*)$ ]]; then m="${BASH_REMATCH[1]}"; m_seen=1; fi
        if [[ "$e_seen" -eq 0 && "$line" =~ ^reasoning\ effort:(.*)$ ]]; then e="${BASH_REMATCH[1]}"; e_seen=1; fi
    done <<< "$1"
    m="${m#"${m%%[![:blank:]]*}"}"
    e="${e#"${e%%[![:blank:]]*}"}"
    m="${m%"${m##*[![:blank:]]}"}"
    e="${e%"${e##*[![:blank:]]}"}"
    if [[ "$m_seen" -eq 1 ]]; then
        if _vendor_invoke_codex_config_valid "$m" "x"; then
            VENDOR_INVOKE_SERVED_MODEL="$m"
            [[ "$m" != "$VENDOR_INVOKE_MODEL" ]] && _VENDOR_INVOKE_SERVED_MISMATCH=1
        else
            VENDOR_INVOKE_SERVED_MODEL="<invalid>"
            _VENDOR_INVOKE_SERVED_MISMATCH=1
        fi
    fi
    if [[ "$e_seen" -eq 1 ]]; then
        if _vendor_invoke_codex_config_valid "x" "$e"; then
            VENDOR_INVOKE_SERVED_EFFORT="$e"
            [[ "$e" != "$VENDOR_INVOKE_EFFORT" ]] && _VENDOR_INVOKE_SERVED_MISMATCH=1
        else
            VENDOR_INVOKE_SERVED_EFFORT="<invalid>"
            _VENDOR_INVOKE_SERVED_MISMATCH=1
        fi
    fi
    if [[ "$rr_seen" -eq 1 ]]; then
        # Any reroute notice fails closed, even one that names the pin.
        _VENDOR_INVOKE_SERVED_MISMATCH=1
        if _vendor_invoke_codex_config_valid "$rr" "x"; then
            VENDOR_INVOKE_SERVED_MODEL="$rr"
        else
            VENDOR_INVOKE_SERVED_MODEL="<invalid>"
        fi
    fi
    return 0
}

# vendor_invoke <vendor> <timeout_sec> <prompt_file> <stdout_file> [extra argv...]
#
# Returns 0 iff the child exited 0 AND stdout_file is non-empty. Always sets
# (on every call, success or failure):
#   VENDOR_INVOKE_RC       raw child exit status ("" if never launched)
#   VENDOR_INVOKE_CLASS    ok | harness | vendor
#   VENDOR_INVOKE_DETAIL   ok | unknown_vendor | binary_not_found | not_executable |
#                          exec_failed | argv_content_detected | vendor_nonzero_exit |
#                          timeout | empty_output | arg_parse_failed |
#                          prompt_too_large (class harness, never launched, #1718) |
#                          env_scrub_failed (class harness, never launched, #2429) |
#                          model_config_invalid | model_rejected | model_mismatch (#2616) |
#                          stderr_overflow (#2631 item 10: codex wrote > 16 MiB of stderr; class
#                          vendor, served model/effort `<invalid>`; on every other codex exit
#                          path VENDOR_INVOKE_STDERR is a fixed withheld diagnostic `vendor_invoke:
#                          codex stderr withheld (<detail>, #2631); rc=<rc> class=<class>/<detail>`
#                          with no vendor text, #2631 item 24)
#                          stderr_incomplete (#2631 r7: the codex stderr capture is not known to
#                          be complete - reader killed at the reap deadline, capture write
#                          failed, or no trusted reader pid; class vendor, served model/effort
#                          `<invalid>`; on every other codex exit path VENDOR_INVOKE_STDERR is
#                          the same fixed withheld diagnostic, no vendor text, #2631 item 24;
#                          stderr_overflow takes precedence)
#   VENDOR_INVOKE_STDERR   redacted, single-line, <=500-byte tail (D-5)
#   VENDOR_INVOKE_BYTES    byte size of <prompt_file>
#   VENDOR_INVOKE_MAX_BYTES effective prompt ceiling for the vendor ("" if unknown vendor)
#   VENDOR_INVOKE_MODEL / VENDOR_INVOKE_EFFORT  requested codex model / effort ("" for agy, #2616)
#   VENDOR_INVOKE_SERVED_MODEL / VENDOR_INVOKE_SERVED_EFFORT  what codex's stderr session
#                          header reported, or "unreported" ("" for agy, #2616)
# Codex stderr is capped at _VENDOR_INVOKE_STDERR_CAP bytes during capture (#2631 item 10);
# the wait for the stderr reader after the vendor returns is bounded
# (_VENDOR_INVOKE_STDERR_REAP_POLLS x 0.1 s); a reader still alive then (a descendant holds
# stderr open) is killed and the capture is INCOMPLETE: it fails closed as stderr_incomplete
# (a late `model rerouted:` line could have been written after the deadline). The reader
# writes a capture-complete marker only when `head` exits 0, so a failed capture write
# (ENOSPC/EDQUOT) is incomplete too. The reader pid is trusted only if process substitution
# set `$!` (bash >= 4.4): otherwise the wait and the kill are skipped entirely (never
# signalling a caller's job) and, with no way to know the reader finished, the capture is
# incomplete - on bash < 4.4 every codex call fails closed as stderr_incomplete (this repo
# is Linux/bash 5 only). Residual: the first cap+1 bytes are what is judged, so a flood
# after them is discarded unseen (an overflow, which fails closed).
# and, for #2616, DETAIL may also be model_config_invalid (class harness, never
# launched), model_rejected or model_mismatch (class vendor).
vendor_invoke() {
    _vendor_invoke_nocase_isolated _vendor_invoke_impl "$@"
}

_vendor_invoke_impl() {
    local vendor="$1" timeout_sec="$2" prompt_file="$3" stdout_file="$4"
    shift 4
    local extra=("$@")

    _vendor_invoke_init_tmpdir

    VENDOR_INVOKE_RC=""
    VENDOR_INVOKE_CLASS=""
    VENDOR_INVOKE_DETAIL=""
    VENDOR_INVOKE_STDERR=""
    VENDOR_INVOKE_BYTES=0
    VENDOR_INVOKE_MAX_BYTES=""
    VENDOR_INVOKE_MODEL=""
    VENDOR_INVOKE_EFFORT=""
    VENDOR_INVOKE_SERVED_MODEL=""
    VENDOR_INVOKE_SERVED_EFFORT=""
    : > "$stdout_file"

    if [[ -f "$prompt_file" ]]; then
        VENDOR_INVOKE_BYTES="$(wc -c < "$prompt_file" | tr -d '[:space:]')"
    fi

    # D-2 runtime guard: no prompt content may ever reach argv through this
    # function. This makes REINTRODUCING #1683 through this path impossible,
    # not merely detectable — checked before any launch, regardless of vendor.
    local a
    for a in "${extra[@]}"; do
        if [[ ${#a} -gt 4096 ]]; then
            VENDOR_INVOKE_CLASS="harness"
            VENDOR_INVOKE_DETAIL="argv_content_detected"
            echo "vendor_invoke: refused — an extra argv element for '${vendor}' exceeds 4096 bytes (looks like prompt content in argv, not a lens flag)" >&2
            return 1
        fi
    done

    local base=()
    case "$vendor" in
        agy)   base=(agy) ;;
        codex)
            # #2616: pin the model and effort on every codex launch; refuse bad
            # config before anything is started.
            _vendor_invoke_resolve_codex_pin
            local cfg_model="$_VENDOR_INVOKE_PIN_MODEL" cfg_effort="$_VENDOR_INVOKE_PIN_EFFORT"
            local cfg_rc=0 cfg_var=""
            _vendor_invoke_codex_config_valid "$cfg_model" "$cfg_effort" || cfg_rc=$?
            if [[ "$cfg_rc" -eq 1 ]]; then cfg_var="HOS_CODEX_MODEL"
            elif [[ "$cfg_rc" -eq 2 ]]; then cfg_var="HOS_CODEX_EFFORT"; fi
            # #2631 S3: an unset variable means the value came from the conf (invalid, or
            # grammar-valid but credential-shaped), so name the file, never the variable.
            if [[ "$cfg_rc" -eq 1 && -z "${HOS_CODEX_MODEL+x}" ]] \
                || [[ "$cfg_rc" -eq 2 && -z "${HOS_CODEX_EFFORT+x}" ]]; then
                cfg_var="scripts/framework/codex-pin.conf"
            fi
            if [[ -n "$cfg_var" ]]; then
                VENDOR_INVOKE_CLASS="harness"
                VENDOR_INVOKE_DETAIL="model_config_invalid"
                VENDOR_INVOKE_STDERR="vendor_invoke: refused — ${cfg_var} is empty or malformed (model: non-empty, <=128 bytes, [A-Za-z0-9][A-Za-z0-9._:-]*; effort: non-empty, <=32 bytes, [a-z]+); codex was not launched (#2616)"
                echo "$VENDOR_INVOKE_STDERR" >&2
                return 1
            fi
            VENDOR_INVOKE_MODEL="$cfg_model"
            VENDOR_INVOKE_EFFORT="$cfg_effort"
            base=(codex exec -m "$cfg_model" -c "model_reasoning_effort=${cfg_effort}")
            ;;
        *)
            VENDOR_INVOKE_CLASS="harness"
            VENDOR_INVOKE_DETAIL="unknown_vendor"
            echo "vendor_invoke: unknown vendor '${vendor}' (must be agy or codex)" >&2
            return 1
            ;;
    esac

    # #1718: ceiling check BEFORE command -v and launch, so refusal is
    # deterministic and the binary is never started on an oversized prompt.
    _vendor_invoke_resolve_ceiling "$vendor"
    VENDOR_INVOKE_MAX_BYTES="$_VENDOR_INVOKE_CEILING"
    if [[ "$VENDOR_INVOKE_BYTES" -gt "$VENDOR_INVOKE_MAX_BYTES" ]]; then
        local lowered=""
        [[ -n "$_VENDOR_INVOKE_CEILING_LOWERED_BY" ]] && lowered=" (lowered by ${_VENDOR_INVOKE_CEILING_LOWERED_BY})"
        VENDOR_INVOKE_CLASS="harness"
        VENDOR_INVOKE_DETAIL="prompt_too_large"
        VENDOR_INVOKE_STDERR="vendor_invoke: refused — prompt is ${VENDOR_INVOKE_BYTES} bytes, over the ${VENDOR_INVOKE_MAX_BYTES}-byte ${vendor} ceiling${lowered} (#1718: agy silently truncates oversized input). Narrow the input; do not re-run as-is."
        echo "$VENDOR_INVOKE_STDERR" >&2
        return 1
    fi

    if ! command -v "${base[0]}" &>/dev/null; then
        VENDOR_INVOKE_CLASS="harness"
        VENDOR_INVOKE_DETAIL="binary_not_found"
        echo "vendor_invoke: '${base[0]}' not found on PATH — harness defect, not a vendor failure" >&2
        return 1
    fi

    local stderr_file rc=0 raw_stderr stdout_bytes=0
    # #2429 item 4: credential NAMES (never values) are removed from the vendor's
    # environment with `env -u` (child-only; this shell keeps everything). Fail
    # closed if the listing cannot be trusted. rc 127 from env, if the binary
    # cannot be exec'd, still classifies as exec_failed below.
    if ! _vendor_invoke_scrub_names; then
        VENDOR_INVOKE_CLASS="harness"
        VENDOR_INVOKE_DETAIL="env_scrub_failed"
        VENDOR_INVOKE_STDERR="vendor_invoke: refused — could not compute the credential scrub list (env_scrub_failed); '${vendor}' was not launched"
        echo "$VENDOR_INVOKE_STDERR" >&2
        return 1
    fi
    local env_args=() n
    for n in "${_VENDOR_INVOKE_CORE_SCRUB[@]}" ${_VENDOR_INVOKE_SCRUB_NAMES[@]+"${_VENDOR_INVOKE_SCRUB_NAMES[@]}"}; do
        env_args+=(-u "$n")
    done
    stderr_file="$(mktemp "$_VENDOR_INVOKE_TMPDIR/vi.XXXXXX")"
    # #2616 r11: codex is launched uncoloured (NO_COLOR=1, force-colour vars removed) so
    # escapes cannot be spliced into its notices; agy's launch is unchanged.
    if [[ "$vendor" == "codex" ]]; then
        env_args+=(-u FORCE_COLOR -u CLICOLOR_FORCE NO_COLOR=1)
    fi
    local marker="" reader_killed=0 stderr_incomplete=0
    if [[ "$vendor" == "codex" ]]; then
        # #2631 r7: capture-complete marker. The reader writes `ok` into it only when `head`
        # exits 0 (before the drain), so it stays empty on a failed capture write.
        marker="$(mktemp "$_VENDOR_INVOKE_TMPDIR/vi.XXXXXX")"
        # #2631 item 10 (CWE-770): the vendor's stderr goes to a process-substitution reader,
        # `head -c CAP+1 > file; cat > /dev/null`, so at most _VENDOR_INVOKE_STDERR_CAP+1
        # bytes reach the disk and the vendor is never killed by SIGPIPE (the drain). The
        # vendor's rc is taken directly from with_timeout (no pipeline status). The reader's
        # redirection comes BEFORE `> stdout_file` so it does not inherit the stdout file, and
        # its own stdout/stderr go to /dev/null so a lingering reader cannot hold the caller's
        # pipes. with_timeout is plain `timeout N cmd`: on a timeout it signals its child's
        # process group, but on a normal exit it never touches descendants, so a descendant
        # may keep stderr open after the vendor returns.
        local rd cp rd_polls=0 cpids=() pre_bg="${!:-}"
        with_timeout "$timeout_sec" env "${env_args[@]}" "${base[@]}" "${extra[@]}" \
            < "$prompt_file" \
            2> >({ head -c $((_VENDOR_INVOKE_STDERR_CAP + 1)) > "$stderr_file" && printf ok > "$marker"; cat > /dev/null; } >/dev/null 2>&1) \
            > "$stdout_file" || rc=$?
        rd="${!:-}"
        # Bash < 4.4 does not set `$!` for a process substitution, so `$!` could still be the
        # caller's own earlier background job: rd is the reader only if it is all digits and
        # differs from the pre-launch `$!`; otherwise there is NO wait and NO kill.
        if [[ ! "$rd" =~ ^[0-9]+$ || "$rd" == "$pre_bg" ]]; then rd=""; fi
        # Bounded wait for the reader (never unbounded, even if a descendant holds stderr):
        # _VENDOR_INVOKE_STDERR_REAP_POLLS polls of 0.1 s (the `read -t` on a never-written
        # fd is a builtin sleep). Then the reader is killed and whatever the bounded file
        # holds is INCOMPLETE (fails closed as stderr_incomplete).
        while [[ -n "$rd" ]] && kill -0 "$rd" 2>/dev/null; do
            if [[ "$rd_polls" -ge "$_VENDOR_INVOKE_STDERR_REAP_POLLS" ]]; then
                # The children file has no trailing newline, so `read` returns 1 even when it
                # filled cpid: keep what it read, and only digit-only words are signalled.
                # IFS is pinned to a space for the split: a caller's IFS must not hide the children.
                cpids=()
                IFS=' ' read -r -a cpids < "/proc/$rd/task/$rd/children" 2>/dev/null || true
                reader_killed=1
                kill "$rd" 2>/dev/null
                for cp in "${cpids[@]}"; do
                    [[ "$cp" =~ ^[0-9]+$ ]] && kill "$cp" 2>/dev/null
                done
                break
            fi
            rd_polls=$((rd_polls + 1))
            read -r -t 0.1 <> <(:) || true
        done
    else
        with_timeout "$timeout_sec" env "${env_args[@]}" "${base[@]}" "${extra[@]}" \
            < "$prompt_file" > "$stdout_file" 2> "$stderr_file" || rc=$?
    fi
    VENDOR_INVOKE_RC="$rc"
    if [[ "$vendor" == "codex" ]]; then
        # Incomplete unless a trusted reader finished unkilled and its head exited 0.
        if [[ -z "$rd" || "$reader_killed" -eq 1 || ! -s "$marker" ]]; then stderr_incomplete=1; fi
        rm -f "$marker"
    fi

    # #2631 item 6 (CWE-158): command substitution silently drops NUL bytes, which could
    # splice a key (`mo\0del: x`) or hide a value. The stderr file may still be held (and
    # written) by a descendant of the vendor, so it is read exactly ONCE, into a private
    # snapshot no child holds (CWE-367); the NUL check (byte counts via wc/tr) and the
    # NUL-stripped read (no "ignored null byte" warning) use that snapshot only. Every step
    # fails closed: no snapshot, or counts that are not both numeric and equal (a failed wc
    # or tr leaves them empty), means a NUL is assumed. Codex only; agy is unchanged.
    local stderr_nul=0 stderr_over=0 sz_all sz_nonul snap
    if [[ "$vendor" == "codex" ]]; then
        snap="$(mktemp "$_VENDOR_INVOKE_TMPDIR/vi.XXXXXX" 2>/dev/null)" || snap=""
        if [[ -n "$snap" ]] && head -c $((_VENDOR_INVOKE_STDERR_CAP + 1)) "$stderr_file" > "$snap" 2>/dev/null; then
            sz_all="$(wc -c < "$snap" 2>/dev/null | tr -d '[:space:]')"
            # #2631 item 10: more than the cap seen fails closed (treated as untrusted, like a NUL).
            if [[ "$sz_all" =~ ^[0-9]+$ && "$sz_all" -gt "$_VENDOR_INVOKE_STDERR_CAP" ]]; then
                stderr_over=1
            fi
            sz_nonul="$(tr -d '\000' < "$snap" 2>/dev/null | wc -c | tr -d '[:space:]')"
            [[ "$sz_all" =~ ^[0-9]+$ && "$sz_all" == "$sz_nonul" ]] || stderr_nul=1
            # The read is bound to what was counted (CWE-252): a sentinel `x` appended only
            # when tr succeeded survives command substitution's trailing-newline strip, so a
            # failed read has no sentinel and the byte length (C locale) must equal sz_nonul.
            raw_stderr="$(LC_ALL=C tr -d '\000' < "$snap" 2>/dev/null && printf x)" || raw_stderr=""
            if [[ "$raw_stderr" == *x ]]; then
                raw_stderr="${raw_stderr%x}"
                [[ "$(LC_ALL=C; echo "${#raw_stderr}")" == "$sz_nonul" ]] || stderr_nul=1
            else
                stderr_nul=1
                raw_stderr=""
            fi
        else
            stderr_nul=1
            raw_stderr=""
        fi
        rm -f "$stderr_file" ${snap:+"$snap"}
    else
        # agy is unchanged (#2631): its stderr file is read directly, no snapshot, and a
        # failed read is tolerated as before.
        raw_stderr="$(tr -d '\000' < "$stderr_file" 2>/dev/null || true)"
        rm -f "$stderr_file"
    fi
    [[ "$stderr_over" -eq 1 || "$stderr_incomplete" -eq 1 ]] && stderr_nul=1
    if [[ "$vendor" == "codex" ]]; then
        if [[ "$stderr_over" -eq 1 || "$stderr_incomplete" -eq 1 ]]; then
            # Never build a tail from a truncated capture (#2631 item 24); a fixed text is set below.
            VENDOR_INVOKE_STDERR=""
        elif [[ "$stderr_nul" -eq 1 ]]; then
            VENDOR_INVOKE_STDERR="$(_vendor_invoke_process_stderr "$raw_stderr" codex-nul)"
        else
            VENDOR_INVOKE_STDERR="$(_vendor_invoke_process_stderr "$raw_stderr" codex)"
        fi
        if [[ "$stderr_nul" -eq 1 ]]; then
            # Untrusted stderr: skip the line parse (it would only be overwritten).
            VENDOR_INVOKE_SERVED_MODEL="<invalid>"
            VENDOR_INVOKE_SERVED_EFFORT="<invalid>"
            _VENDOR_INVOKE_SERVED_MISMATCH=1
        else
            _vendor_invoke_parse_served "$raw_stderr"
        fi
    else
        VENDOR_INVOKE_STDERR="$(_vendor_invoke_process_stderr "$raw_stderr")"
    fi

    [[ -s "$stdout_file" ]] && stdout_bytes="$(wc -c < "$stdout_file" | tr -d '[:space:]')"

    if [[ "$rc" -eq 126 ]]; then
        VENDOR_INVOKE_CLASS="harness"; VENDOR_INVOKE_DETAIL="not_executable"
    elif [[ "$rc" -eq 127 ]]; then
        VENDOR_INVOKE_CLASS="harness"; VENDOR_INVOKE_DETAIL="exec_failed"
    elif [[ "$rc" -eq 124 ]]; then
        # Deliberately `vendor`, though the cause is genuinely ambiguous: a real
        # vendor stall and a SECOND_REVIEW_VENDOR_TIMEOUT set too low are
        # indistinguishable from here. `vendor` is the useful default because the
        # timeout value is this repo's own constant and visible to whoever reads
        # the record, whereas a hung vendor is not. The `timeout` detail is what
        # actually routes the operator; the class is the coarser hint.
        VENDOR_INVOKE_CLASS="vendor"; VENDOR_INVOKE_DETAIL="timeout"
    elif [[ "$rc" -eq 2 && "$stdout_bytes" -eq 0 ]] && _vendor_invoke_is_arg_parse_error "$raw_stderr"; then
        # ADR-1683 gap fix: an argument-parse failure (wrong flags shipped in
        # THIS repo) is a harness defect, not a vendor-side failure — despite
        # rc!=0, sending an operator to check the vendor's auth/quota here
        # would be exactly the misdiagnosis this ADR exists to remove.
        VENDOR_INVOKE_CLASS="harness"; VENDOR_INVOKE_DETAIL="arg_parse_failed"
        echo "vendor_invoke: '${base[0]}' rejected its own invocation flags (arg_parse_failed, rc=2) — fix the flags shipped in this repo; this is not a vendor-side failure" >&2
    elif [[ "$rc" -ne 0 && "$vendor" == "codex" && "$raw_stderr" =~ (^|$'\n')ERROR:[^$'\n']*(model[[:blank:]]+is[[:blank:]]+not[[:blank:]]+supported|model_not_found) ]]; then
        # #2616: the server refused the pinned model. Never retried with another.
        VENDOR_INVOKE_CLASS="vendor"; VENDOR_INVOKE_DETAIL="model_rejected"
    elif [[ "$rc" -ne 0 ]]; then
        VENDOR_INVOKE_CLASS="vendor"; VENDOR_INVOKE_DETAIL="vendor_nonzero_exit"
    elif [[ "$stdout_bytes" -eq 0 ]]; then
        VENDOR_INVOKE_CLASS="vendor"; VENDOR_INVOKE_DETAIL="empty_output"
    elif [[ "$stderr_over" -eq 1 ]]; then
        # #2631 item 10: distinct from a vendor fault and from model_mismatch.
        VENDOR_INVOKE_CLASS="vendor"; VENDOR_INVOKE_DETAIL="stderr_overflow"
        VENDOR_INVOKE_STDERR="vendor_invoke: codex wrote more than ${_VENDOR_INVOKE_STDERR_CAP} bytes of stderr (stderr_overflow, #2631); the served model cannot be verified"
        echo "$VENDOR_INVOKE_STDERR" >&2
    elif [[ "$stderr_incomplete" -eq 1 ]]; then
        # #2631 r7: the capture may be missing bytes, so the served model cannot be trusted.
        VENDOR_INVOKE_CLASS="vendor"; VENDOR_INVOKE_DETAIL="stderr_incomplete"
        VENDOR_INVOKE_STDERR="vendor_invoke: codex stderr capture is incomplete (stderr_incomplete, #2631); the served model cannot be verified"
        echo "$VENDOR_INVOKE_STDERR" >&2
    elif [[ "$vendor" == "codex" && "$_VENDOR_INVOKE_SERVED_MISMATCH" -eq 1 ]]; then
        # #2616: a silent substitute is a failure.
        VENDOR_INVOKE_CLASS="vendor"; VENDOR_INVOKE_DETAIL="model_mismatch"
        VENDOR_INVOKE_STDERR="vendor_invoke: codex served model=${VENDOR_INVOKE_SERVED_MODEL} effort=${VENDOR_INVOKE_SERVED_EFFORT} but ${VENDOR_INVOKE_MODEL}/${VENDOR_INVOKE_EFFORT} was requested (model_mismatch, #2616)"
        echo "$VENDOR_INVOKE_STDERR" >&2
    else
        VENDOR_INVOKE_CLASS="ok"; VENDOR_INVOKE_DETAIL="ok"
    fi

    # An overflow is visible on every codex exit path, not only the rc-0 one. #2631 item 24
    # (CWE-532): the truncated capture is never emitted (a JWT cut before its second `.`
    # escapes redaction), so these paths carry a fixed diagnostic with no vendor text.
    if [[ "$stderr_over" -eq 1 && "$VENDOR_INVOKE_DETAIL" != "stderr_overflow" ]]; then
        VENDOR_INVOKE_STDERR="vendor_invoke: codex stderr withheld (stderr_overflow, #2631); rc=${rc} class=${VENDOR_INVOKE_CLASS}/${VENDOR_INVOKE_DETAIL}"
    elif [[ "$stderr_incomplete" -eq 1 && "$stderr_over" -eq 0 && "$VENDOR_INVOKE_DETAIL" != "stderr_incomplete" ]]; then
        VENDOR_INVOKE_STDERR="vendor_invoke: codex stderr withheld (stderr_incomplete, #2631); rc=${rc} class=${VENDOR_INVOKE_CLASS}/${VENDOR_INVOKE_DETAIL}"
    fi

    [[ "$VENDOR_INVOKE_CLASS" == "ok" ]]
}

# Eager, source-time initialization — see the comment on
# _vendor_invoke_init_tmpdir above for why this must not be left purely lazy.
_vendor_invoke_init_tmpdir
