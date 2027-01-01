#!/usr/bin/env bash
# changeset.sh — shared changeset-resolution library (#1759).
#
# One argument grammar for run_gates.sh and every file-list gate. Before this
# library, run_gates.sh forwarded its own argv verbatim to each gate script,
# so `run_gates.sh --diff origin/main` pushed the literal strings "--diff" and
# "origin/main" into each gate's own FILES array as bogus filenames — the gate
# scanned zero real files and reported PASS/SKIP having checked nothing
# (docs/v0.7.0/TECHNICAL-DESIGN-1759-run-gates-diff-parsing.md).
#
# Sourced library, NOT an executable entry point.
#   - No `set -e`/`set -u`, no top-level side effects — safe to source
#     repeatedly (same contract as lib/step_range.sh).
#   - Never calls `exit`. Fatal cases return 1 and set HOS_CHANGESET_EXIT so
#     the caller can write its own artifact before exiting.
#   - bash 3.2 compatible: no `mapfile`, no `declare -A`; every array
#     expansion is guarded as `${arr[@]+"${arr[@]}"}`.
#
# Public surface (§4.2 of the design):
#   hos_changeset_parse <label> [arg ...]     — parse argv, resolve the
#                                                changeset, populate the
#                                                globals below. FILES holds
#                                                only what a tool may read
#                                                (#2747).
#   hos_changeset_parse_keep "<kinds>" <label> [arg ...]
#                                              — the same, but paths of the
#                                                listed path kinds stay in
#                                                FILES, for a gate that
#                                                reports them itself.
#   hos_changeset_selector <label> [arg ...]  — the same grammar, messages and
#                                                exit codes, for a caller that
#                                                makes its own file list
#                                                (secret_scan.sh). FILES holds
#                                                every listed name, also one
#                                                that is missing on disk.
#   hos_changeset_summary <label>             — print the one-line summary.
#   hos_changeset_not_checked <label>         — print the case-2 NOT CHECKED
#                                                line.
#   hos_changeset_skip_kind <label> <kind> <n> — print the zero-of-kind SKIP
#                                                 line.
#   hos_changeset_usage <label>               — print the usage block.
#   hos_changeset_path_kind <path>            — print one word saying what a
#                                                path is, without opening it.
#
# Globals set by hos_changeset_parse and _selector (§4.3), reset at the top of every call:
#   HOS_CHANGESET_STATUS     ok | unscoped | all | empty — the SOLE authority
#                             on scope intent (INV-SELECTOR). No code path may
#                             infer scope from ${#FILES[@]}.
#   HOS_CHANGESET_MODE       none | all | explicit | diff | step | staged |
#                             empty-changeset
#   HOS_CHANGESET_FILES      array — existing, repo-root-relative paths
#                             (_selector: every listed path). Empty unless
#                             STATUS=ok.
#   HOS_CHANGESET_RAW_COUNT  paths the selector produced before the existence
#                             filter
#   HOS_CHANGESET_DROPPED    paths dropped because they are not on disk
#                             (broken links and left-out folders not counted)
#   HOS_CHANGESET_DELETED    paths excluded by --diff-filter=ACMRT
#                             (diff/step/staged only)
#   HOS_CHANGESET_REF        raw --diff ref / resolved BASE..HEAD / empty
#   HOS_CHANGESET_STEP       the --step value, or empty
#   HOS_CHANGESET_SOURCE     human-readable selector description
#   HOS_CHANGESET_EXIT       set only on a fatal: 2 (usage) or 3 (resolution)

# shellcheck source=step_range.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/step_range.sh"

_HCS_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_HCS_CLASSIFIER="$_HCS_LIB_DIR/../changeset_logic.py"

# ── Internal helpers ──────────────────────────────────────────────────────────

# Human-readable name for a selector, used only in conflict messages.
_hcs_selector_name() {
    case "$1" in
        all) printf -- '--all' ;;
        staged) printf -- '--staged' ;;
        empty-changeset) printf -- '--empty-changeset' ;;
        diff) printf -- '--diff' ;;
        explicit) printf 'explicit path(s)' ;;
        step) printf -- '--step' ;;
        *) printf '%s' "$1" ;;
    esac
}

# _hcs_fatal <label> <code> <message> — record a fatal: print the diagnostic
# and usage to stderr, set HOS_CHANGESET_EXIT. Caller must `return 1` itself.
_hcs_fatal() {
    local label="$1" code="$2" msg="$3"
    echo "${label}: ${msg}" >&2
    hos_changeset_usage "$label" >&2
    HOS_CHANGESET_EXIT="$code"
}

# _hcs_git_preconditions <label> — G1/G2. Sets _HCS_TOPLEVEL on success.
_hcs_git_preconditions() {
    local label="$1"
    if ! _HCS_TOPLEVEL="$(git rev-parse --show-toplevel 2>/dev/null)"; then
        _hcs_fatal "$label" 3 "--diff/--step/--staged require a git repository; none found at $(_hcs_show "$PWD")"
        return 1
    fi
    local top_p cwd_p
    top_p="$(cd "$_HCS_TOPLEVEL" 2>/dev/null && pwd -P)"
    cwd_p="$(pwd -P)"
    if [[ "$top_p" != "$cwd_p" ]]; then
        _hcs_fatal "$label" 3 "must be run from the repository root ($(_hcs_show "$_HCS_TOPLEVEL")); cwd is $(_hcs_show "$PWD")"
        return 1
    fi
    return 0
}

# _hcs_join_comma <part> [part ...] — join with ", " (bash 3.2: IFS join only
# honours the first char of IFS in "$*", so this is a small explicit loop).
_hcs_join_comma() {
    local out="" first=true part
    for part in "$@"; do
        if $first; then
            out="$part"
            first=false
        else
            out="${out}, ${part}"
        fi
    done
    printf '%s' "$out"
}

# A name from the PR, safe to print: control characters become "?".
_hcs_show() { printf '%s' "${1//[[:cntrl:]]/?}"; }

# _hcs_show_list <path ...> — the first 20 names, safe and joined with ", ",
# then how many more there are.
_hcs_show_list() {
    local shown=() p more=""
    [[ $# -le 20 ]] || more=" and $(($# - 20)) more"
    for p in "${@:1:20}"; do
        shown+=("$(_hcs_show "$p")")
    done
    _hcs_join_comma "${shown[@]}"
    printf '%s' "$more"
}

# _hcs_mktemp <label> — sets _HCS_TMP to a new temporary file.
_hcs_mktemp() {
    if ! _HCS_TMP="$(mktemp)"; then
        _hcs_fatal "$1" 3 "could not create a temporary file. Check that the temporary folder exists and has space."
        return 1
    fi
}

# _hcs_read0 <file> — sets _HCS_READ to the NUL-terminated items of <file>.
# False if the file can't be opened or its last item has no NUL.
_hcs_read0() {
    local item=""
    _HCS_READ=()
    while IFS= read -r -d '' item; do
        _HCS_READ+=("$item")
    done <"$1" || return 1
    [[ -z "$item" ]]
}

# _hcs_check_paths <label> <failed-msg> <before> <after> <command> [path ...]
# Runs a changeset_logic.py command that names the paths a gate must not go on
# with, and gives it the paths on stdin. Only a complete answer counts: status
# 0 with no output passes; status 1 with NUL-terminated names refuses them;
# everything else is a failure. Plain python3: $OVERSIGHT_PYTHON is the venv's.
_hcs_check_paths() {
    local label="$1" failed="$2" before="$3" after="$4" cmd="$5"; shift 5
    local in_file out_file rc=0 complete=true
    _hcs_mktemp "$label" || return 1
    in_file="$_HCS_TMP"
    if ! _hcs_mktemp "$label"; then
        rm -f "$in_file"
        return 1
    fi
    out_file="$_HCS_TMP"
    if [[ $# -gt 0 ]] && ! printf '%s\0' "$@" >"$in_file"; then
        rc=2
    else
        # shellcheck disable=SC2086  # <command> is a command and its options
        python3 -I "$_HCS_CLASSIFIER" $cmd <"$in_file" >"$out_file" || rc=$?
    fi
    _hcs_read0 "$out_file" || complete=false
    rm -f "$in_file" "$out_file"

    if $complete && [[ $rc -eq 0 && ${#_HCS_READ[@]} -eq 0 ]]; then
        return 0
    fi
    if $complete && [[ $rc -eq 1 && ${#_HCS_READ[@]} -gt 0 ]]; then
        _hcs_fatal "$label" 3 "${before}$(_hcs_show_list "${_HCS_READ[@]}")${after}"
    else
        _hcs_fatal "$label" 3 "$failed (exit $rc). Check that python3 and git run and that the temporary folder has space."
    fi
    return 1
}

# _hcs_check_lookup <label> <options> [path ...] — refuse a path whose lookup is
# uncertain, so that it is never taken for deleted.
_hcs_check_lookup() {
    local label="$1" options="$2"; shift 2
    _hcs_check_paths "$label" "could not check whether every path can be looked up" \
        "cannot look up: " ". Give search permission on the folder, or remove the link." \
        "unreachable $options" ${1+"$@"}
}

# _hcs_classify_missing <label> <ref-or-empty> <path ...>
# Runs the Ruling-I classifier once over the whole missing-path batch and acts
# on the result: drops deleted/shallow/undecidable paths (counting them and
# warning once each), and fails fatally, immediately, on any fabricated path
# without waiting for the set to empty (TD-D13/TD-D15).
_hcs_classify_missing() {
    local label="$1" ref="$2"; shift 2
    local missing=("$@")
    local python_bin="${OVERSIGHT_PYTHON:-python3}"

    local hcs_input
    hcs_input="$(printf '%s\n' "${missing[@]}")"

    local output rc=0
    if [[ -n "$ref" ]]; then
        output="$(printf '%s\n' "$hcs_input" | PYTHONSAFEPATH=1 "$python_bin" "$_HCS_CLASSIFIER" classify --ref "$ref" 2>/dev/null)" || rc=$?
    else
        output="$(printf '%s\n' "$hcs_input" | PYTHONSAFEPATH=1 "$python_bin" "$_HCS_CLASSIFIER" classify 2>/dev/null)" || rc=$?
    fi

    # An answer that lacks what its status says is no answer: a crash is status
    # 1 with no output, and its paths must not vanish from the list.
    local state path bare answered=0
    while IFS=$'\t' read -r state path; do
        case "$state" in
            deleted|fabricated|shallow|undecidable) answered=$((answered + 1)) ;;
        esac
    done <<< "$output"
    if [[ $rc -eq 1 && $'\n'"$output" != *$'\n'fabricated$'\t'* ]] ||
        [[ $rc -eq 0 && $answered -lt ${#missing[@]} ]]; then
        rc=2
    fi

    if [[ $rc -ne 0 && $rc -ne 1 ]]; then
        # The classifier itself could not run — degrade every path to
        # undecidable. A broken classifier must never become a new way to
        # fail a green PR (TD-D15).
        echo "${label}: the missing-path classifier could not run — treating all missing path(s) as undecidable" >&2
        output=""
        local p
        for p in "${missing[@]}"; do
            output="${output}undecidable"$'\t'"${p}"$'\n'
        done
    fi

    local fabricated_paths=() degraded_count=0
    while IFS=$'\t' read -r state path; do
        [[ -z "$state" ]] && continue
        # The selector keeps these paths, so there is nothing to say about them.
        [[ "${_HCS_SELECT_ONLY:-false}" == true && "$state" != fabricated ]] && continue
        # Still on disk as a link: it isn't deleted, there is nothing behind it.
        bare="$path"
        while [[ "$bare" == ?*/ ]]; do bare="${bare%/}"; done
        if [[ "$state" != fabricated && -L "$bare" && ! -e "$bare" ]]; then
            echo "${label}: broken link, nothing to check behind it, excluded: $(_hcs_show "$path")" >&2
            continue
        fi
        case "$state" in
            deleted)
                HOS_CHANGESET_DROPPED=$((HOS_CHANGESET_DROPPED + 1))
                echo "${label}: path not on disk (deleted), excluded: $(_hcs_show "$path")" >&2
                ;;
            fabricated)
                fabricated_paths+=("$path")
                ;;
            shallow|undecidable)
                HOS_CHANGESET_DROPPED=$((HOS_CHANGESET_DROPPED + 1))
                degraded_count=$((degraded_count + 1))
                echo "${label}: path not on disk and history is truncated (${state}) — cannot tell a deletion from a typo; excluded: $(_hcs_show "$path")" >&2
                ;;
        esac
    done <<< "$output"

    if [[ ${#fabricated_paths[@]} -gt 0 ]]; then
        _hcs_fatal "$label" 3 "path(s) git has never tracked and which are not on disk: $(_hcs_show_list "${fabricated_paths[@]}") — refusing to report a result on a file list that names files that do not exist"
        return 1
    fi

    if [[ $degraded_count -gt 0 ]]; then
        echo "${label}: a missing path could not be classified with full confidence — this clone may be shallow (fetch-depth: 1) or its history could not be read. Run 'git fetch --unshallow', or pass --diff/--step so classification uses the ref's tree instead of history." >&2
    fi

    return 0
}

# _hcs_sort_paths <label> <path ...>
# The one rule for a path that is on disk: a tool gets it only if it is a
# readable file, reached through no link or one that ends at a tracked file.
# Submodules, empty folders and links to folders are left out by name; anything
# else is refused. Kinds in _HCS_KEEP stay in the list. Adds to
# HOS_CHANGESET_FILES and sets _HCS_MISSING to the paths that are not on disk.
_hcs_sort_paths() {
    local label="$1"; shift
    local c bare ask kind why refused=()
    _HCS_MISSING=()
    for c in ${1+"$@"}; do
        # An ordinary file costs no process.
        if [[ -f "$c" && -r "$c" ]] && ! _hcs_crosses_link "$c"; then
            HOS_CHANGESET_FILES+=("$c")
            continue
        fi
        if [[ ! -e "$c" ]]; then
            # A final slash makes a file, or a link to one, look missing.
            bare="$c"
            while [[ "$bare" == ?*/ ]]; do bare="${bare%/}"; done
            if [[ -e "$bare" ]]; then
                refused+=("$c")
                continue
            fi
            _HCS_MISSING+=("$c")
            continue
        fi
        # git records a submodule without "./" and a final slash, and a final
        # slash makes a link to a folder look like the folder.
        ask="$c"
        while :; do
            case "$ask" in
                ./*)
                    ask="${ask#./}"
                    while [[ "$ask" == /* ]]; do ask="${ask#/}"; done
                    ;;
                ?*/) ask="${ask%/}" ;;
                *) break ;;
            esac
        done
        kind="$(hos_changeset_path_kind "${ask:-.}")"
        if [[ "$kind" == file || ( -n "$kind" && " $_HCS_KEEP " == *" $kind "* ) ]]; then
            HOS_CHANGESET_FILES+=("$c")
            continue
        fi
        case "$kind" in
            skip-submodule) why="submodule" ;;
            skip-empty-dir) why="empty folder" ;;
            skip-dir-link) why="link to a folder" ;;
            *)
                refused+=("$c")
                continue
                ;;
        esac
        echo "${label}: left out (${why}): $(_hcs_show "$c")"
    done

    if [[ ${#refused[@]} -gt 0 ]]; then
        _hcs_fatal "$label" 3 "cannot check: $(_hcs_show_list "${refused[@]}"). Each is a folder, can't be read, or is reached through a link that does not end at a tracked file. Pass the files themselves."
        return 1
    fi
    return 0
}

# _hcs_apply_rex <label> <ref-or-empty> <candidate ...>
# The existence filter (§4.4 R-EX), shared by explicit/diff/step/staged.
# Fails closed (exit 3) on any candidate that begins with '-' (#2097).
_hcs_apply_rex() {
    local label="$1" ref="$2"; shift 2
    local candidates=("$@")
    HOS_CHANGESET_RAW_COUNT=${#candidates[@]}
    HOS_CHANGESET_FILES=()

    if [[ "${_HCS_SELECT_ONLY:-false}" == true ]]; then
        # A range reads git objects, but its list can still lack a path. No
        # link is followed here, because the secret scan never follows one.
        if [[ "$HOS_CHANGESET_MODE" == diff || "$HOS_CHANGESET_MODE" == step ]]; then
            _hcs_check_lookup "$label" "--index --no-follow" ${_HCS_LISTED[@]+"${_HCS_LISTED[@]}"} || return 1
        fi
        _hcs_apply_selector "$label" "$ref" ${candidates[@]+"${candidates[@]}"}
        return $?
    fi

    # A git-sourced name (diff/step/staged) can legally begin with '-' and
    # would be parsed as an option by the tools the gates forward it to (e.g.
    # bandit --output=/dev/null turns a scan into a false PASS). The argv loop
    # already rejects such tokens; refuse them here for every selector (#2097).
    local missing=() c
    for c in ${candidates[@]+"${candidates[@]}"}; do
        if [[ -z "$c" ]]; then
            _hcs_fatal "$label" 3 "an empty path was given"
            return 1
        fi
        if [[ "$c" == -* ]]; then
            _hcs_fatal "$label" 3 "changeset path '$(_hcs_show "$c")' begins with '-' — refusing to forward an option-shaped name to tools"
            return 1
        fi
    done

    # Before anything is dropped: is the working copy what the selector names?
    case "$HOS_CHANGESET_MODE" in
        staged)
            _hcs_check_paths "$label" "could not compare the staged version with the working copy" \
                "cannot check the staged version of: " \
                ". The working copy differs, or a link does not lead to an unchanged tracked file. Stage or stash the change, or use --diff HEAD to check the working copy (before the first commit, pass the paths)." \
                staged-differs || return 1
            ;;
        diff|step)
            _hcs_check_lookup "$label" "--index" ${_HCS_LISTED[@]+"${_HCS_LISTED[@]}"} || return 1
            ;;
        *)
            _hcs_check_lookup "$label" "" ${candidates[@]+"${candidates[@]}"} || return 1
            ;;
    esac

    _hcs_sort_paths "$label" ${candidates[@]+"${candidates[@]}"} || return 1
    missing=(${_HCS_MISSING[@]+"${_HCS_MISSING[@]}"})

    if [[ ${#missing[@]} -gt 0 ]]; then
        _hcs_classify_missing "$label" "$ref" "${missing[@]}" || return 1
    fi

    if [[ $HOS_CHANGESET_RAW_COUNT -eq 0 ]]; then
        HOS_CHANGESET_STATUS="empty"
        return 0
    fi

    if [[ ${#HOS_CHANGESET_FILES[@]} -eq 0 ]]; then
        # Every candidate was left out or dropped, never refused or
        # fabricated (that already returned above). An all-deletions
        # changeset resolved perfectly — the honest answer is case 2, not a
        # resolution failure (Ruling I / RISK-1).
        HOS_CHANGESET_STATUS="empty"
        return 0
    fi

    HOS_CHANGESET_STATUS="ok"
    return 0
}

# _hcs_apply_selector <label> <ref-or-empty> <candidate ...>
# The selector's form of R-EX. No name reaches a tool from here, so nothing is
# dropped and none is refused for a leading '-'. A path that is missing on disk
# and that git never knew is still fatal. A broken link is on disk.
_hcs_apply_selector() {
    local label="$1" ref="$2"; shift 2
    local missing=() c
    for c in ${1+"$@"}; do
        HOS_CHANGESET_FILES+=("$c")
        # Git-listed names are kept as they are; only a typed path can be wrong.
        if [[ -z "$ref" && ! -e "$c" && ! -L "$c" ]]; then
            missing+=("$c")
        fi
    done
    if [[ ${#missing[@]} -gt 0 ]]; then
        _hcs_classify_missing "$label" "$ref" "${missing[@]}" || return 1
    fi
    HOS_CHANGESET_STATUS="ok"
    return 0
}

# _hcs_git_diff <arg ...> — the listing call, with the settings the secret
# scan's collector uses: no replace refs, grafts, file monitor or relative paths,
# and no rename pairs. A pair is listed by its new name only, so an old name
# still on disk (git rm --cached) would never be looked up.
_hcs_git_diff() {
    GIT_NO_REPLACE_OBJECTS=1 GIT_GRAFT_FILE=/dev/null \
        git -c core.fsmonitor=false -c advice.graftFileDeprecated=false diff --no-relative --no-renames "$@"
}

# _hcs_resolve_via_diff <label> <classify-ref> <diff-arg ...>
# Shared by diff/step/staged: computes the unfiltered count (for the deletion
# tally, TD-D4), the ACMRT-filtered candidate list, then applies R-EX.
# <classify-ref> is what tier 1 of the Ruling-I classifier is told (the raw
# --diff ref, the resolved step range, or HEAD for --staged).
_hcs_resolve_via_diff() {
    local label="$1" classify_ref="$2"; shift 2
    local diff_args=("$@")

    # -z: NUL-delimited, never C-quoted. Without it core.quotepath renders a
    # non-ASCII name as "-\303\251.py" — the leading quote hides a leading '-'
    # from the option-shape check and the quoted literal is not on disk (#2097).
    local stderr_file out_file
    _hcs_mktemp "$label" || return 1
    stderr_file="$_HCS_TMP"
    if ! _hcs_mktemp "$label"; then
        rm -f "$stderr_file"
        return 1
    fi
    out_file="$_HCS_TMP"

    # Two listings: every path, then those that still have content.
    local unfiltered_files=() candidates=() listing filter rc
    for listing in all kept; do
        filter=""
        [[ $listing == kept ]] && filter="--diff-filter=ACMRT"
        rc=0
        # shellcheck disable=SC2086  # an empty filter is no argument
        _hcs_git_diff -z --name-only $filter "${diff_args[@]}" -- >"$out_file" 2>"$stderr_file" || rc=$?
        if [[ $rc -ne 0 ]]; then
            local gstderr
            gstderr="$(cat "$stderr_file" 2>/dev/null)"
            rm -f "$stderr_file" "$out_file"
            # Line by line, so that git's own line breaks are kept.
            local line safe_err=""
            while IFS= read -r line; do
                safe_err+="$(_hcs_show "$line")"$'\n'
            done <<<"$gstderr"
            [[ -n "$gstderr" ]] ||
                safe_err="git failed (exit $rc). Check that the temporary folder has space."
            _hcs_fatal "$label" 3 "cannot resolve '$(_hcs_show "${diff_args[*]}")': ${safe_err%$'\n'}"
            return 1
        fi
        if ! _hcs_read0 "$out_file"; then
            rm -f "$stderr_file" "$out_file"
            _hcs_fatal "$label" 3 "cannot resolve '$(_hcs_show "${diff_args[*]}")': git's list of files could not be read in full"
            return 1
        fi
        if [[ $listing == all ]]; then
            unfiltered_files=(${_HCS_READ[@]+"${_HCS_READ[@]}"})
        else
            candidates=(${_HCS_READ[@]+"${_HCS_READ[@]}"})
        fi
    done
    rm -f "$stderr_file" "$out_file"
    _HCS_LISTED=(${unfiltered_files[@]+"${unfiltered_files[@]}"})

    # A combined diff (X^! of a merge) leaves paths out. The selector's caller,
    # the secret scan, checks this itself.
    if [[ "$HOS_CHANGESET_MODE" == diff && "${_HCS_SELECT_ONLY:-false}" != true ]]; then
        rc=0
        python3 -I "$_HCS_CLASSIFIER" diff-argument -- "${diff_args[0]}" || rc=$?
        if [[ $rc -eq 2 ]]; then
            _hcs_fatal "$label" 3 "cannot use '--diff $(_hcs_show "${diff_args[0]}")'"
            return 1
        elif [[ $rc -ne 0 ]]; then
            _hcs_fatal "$label" 3 "could not check '--diff $(_hcs_show "${diff_args[0]}")' (exit $rc). Check that python3 and git run and that the temporary folder has space."
            return 1
        fi
    fi

    HOS_CHANGESET_DELETED=$(( ${#unfiltered_files[@]} - ${#candidates[@]} ))

    _hcs_apply_rex "$label" "$classify_ref" ${candidates[@]+"${candidates[@]}"}
}

# ── Public surface ────────────────────────────────────────────────────────────

# Each public function sets both internal switches, so the environment can't.
hos_changeset_parse() {
    _HCS_SELECT_ONLY=false
    _HCS_KEEP=""
    _hcs_parse "$@"
}

hos_changeset_parse_keep() {
    _HCS_SELECT_ONLY=false
    _HCS_KEEP="$1"
    shift
    _hcs_parse "$@"
}

hos_changeset_selector() {
    _HCS_SELECT_ONLY=true
    _HCS_KEEP=""
    _hcs_parse "$@"
}

hos_changeset_usage() {
    local label="$1"
    cat <<USAGE
Usage: ${label} [--diff <ref> | --step <n> | --staged | --all | <path> ...] [--help]

  --diff <ref>   Resolve the changeset from a two-dot git diff against <ref>
                 (deletions excluded from what is forwarded; <ref> may itself
                 be a range, e.g. "origin/main...HEAD").
  --step <n>     Resolve the changeset from step <n>'s recorded commit range
                 (audit log step-head events). May be combined with another
                 selector as metadata only — it never scopes when one is given.
  --staged       Resolve the changeset from the git index (git diff --cached).
  --all          Enumerate the whole project (this script's own extension set).
  <path> ...     An explicit, space-separated file list.
  --help, -h     Print this usage block and exit 0.

A range or --step checks the end state only: something added and then removed
inside it is not seen. --diff <ref> lists only what git reports.

In the gates other than secret_scan: --staged is refused if the working copy is
not what is staged; --step and ranges check today's working copy; --diff refuses
X^! of a merge (name one parent, X^1..X).

Selectors are mutually exclusive: --diff, --staged, --all, --empty-changeset
and explicit paths cannot be combined with each other.

Exit codes: 0 = ran (or nothing to check); 1 = a blocking finding;
2 = usage error (nothing ran); 3 = the changeset could not be resolved
(nothing ran) — including a changeset naming a path that begins with '-',
which is refused rather than forwarded to tools.
USAGE
}

# True if the path is a link, or passes through one. An absolute path outside
# the current folder comes from the caller, so only its last part is looked at.
_hcs_crosses_link() {
    local rest="${1#"$PWD"/}"
    [[ -L "$1" ]] && return 0
    [[ "$rest" == /* ]] && return 1
    while [[ "$rest" == */* ]]; do
        rest="${rest%/*}"
        [[ -L "$rest" ]] && return 0
    done
    return 1
}

# True if the path, with every link followed, is a file in this repository's
# index. Any failure (no python3, no git, no repository) is false.
# samestat: past the path length limit realpath can name another file than the
# one opened, even the link itself; the file opened must be the one at that name,
# and that name must not be a link. Exact name: a pathspec also matches the
# entries below it.
_hcs_ends_at_tracked() {
    python3 -I -c 'import os, subprocess, sys
path = sys.argv[1]
real = os.path.realpath(path)
cmd = ["git", "--literal-pathspecs", "ls-files", "-z", "--", real]
out = subprocess.run(cmd, stdout=subprocess.PIPE, check=True).stdout
names = {os.path.normpath(os.path.join(os.getcwdb(), n)) for n in out.split(b"\0") if n}
sys.exit(not (os.path.samestat(os.stat(path), os.lstat(real)) and os.fsencode(real) in names))' "$1" >/dev/null 2>&1
}

# hos_changeset_path_kind <path> — prints one word and returns 0:
#   file              readable regular file; if it is or passes through a link,
#                     the file it ends at is in this repository's index
#   refuse-link       any other readable regular file reached through a link
#   skip-empty-dir    empty folder
#   skip-dir-link     link to a folder
#   skip-submodule    submodule, as git records it
#   refuse-dir        any other folder
#   refuse-unreadable everything else
# The path is never opened: opening a pipe would hang (#2747).
hos_changeset_path_kind() {
    local path="$1" listing entry head mode_re tab=$'\t'

    if [[ -f "$path" && -r "$path" ]]; then
        if _hcs_crosses_link "$path" && ! _hcs_ends_at_tracked "$path"; then
            echo refuse-link
        else
            echo file
        fi
    elif [[ ! -d "$path" ]]; then
        echo refuse-unreadable
    elif [[ -L "$path" ]]; then
        echo skip-dir-link
    # The x keeps the newlines: a name made of them must not look like nothing.
    elif ! listing="$(ls -A -- "$path" 2>/dev/null && echo x)"; then
        echo refuse-unreadable
    elif [[ "$listing" == "x" ]]; then
        echo skip-empty-dir
    else
        entry="$(git --literal-pathspecs -c core.quotePath=false ls-files -s -- "$path" 2>/dev/null)" || entry=""
        head="${entry%%"$tab"*}"
        mode_re='^160000 [0-9a-f]+ 0$'
        if [[ "$head" =~ $mode_re && "$entry" == "$head$tab$path" ]]; then
            echo skip-submodule
        else
            echo refuse-dir
        fi
    fi
    return 0
}

hos_changeset_not_checked() {
    local label="$1"
    printf '%s: NOT CHECKED — %s resolved to 0 scannable file(s). Nothing was checked; this is not a pass.\n' \
        "$label" "$HOS_CHANGESET_SOURCE"
}

hos_changeset_skip_kind() {
    local label="$1" kind="$2" matched="$3"
    printf '%s: SKIP — %d of %d changeset file(s) are %s (nothing for this gate to check).\n' \
        "$label" "$matched" "${#HOS_CHANGESET_FILES[@]}" "$kind"
}

hos_changeset_summary() {
    local label="$1"
    local parts=()
    if [[ ${HOS_CHANGESET_DELETED:-0} -gt 0 ]]; then
        parts+=("${HOS_CHANGESET_DELETED} deletion(s) excluded")
    fi
    if [[ ${HOS_CHANGESET_DROPPED:-0} -gt 0 ]]; then
        parts+=("${HOS_CHANGESET_DROPPED} path(s) not on disk")
    fi
    local suffix=""
    if [[ ${#parts[@]} -gt 0 ]]; then
        suffix=" ($(_hcs_join_comma "${parts[@]}"))"
    fi
    printf '%s: changeset = %d file(s) from %s%s\n' \
        "$label" "${#HOS_CHANGESET_FILES[@]}" "$HOS_CHANGESET_SOURCE" "$suffix"
}

# shellcheck disable=SC2034
# The five HOS_CHANGESET_{STATUS,MODE,REF,STEP,EXIT} globals are this library's
# public output contract (§4.3 above), read by the sourcing caller — run_gates.sh
# and every file-list gate. shellcheck cannot follow a `source` back into the
# consumer, so it reports each of them as unused. Scoped to this function rather
# than the whole file: shellcheck anchors SC2034 at a variable's LAST assignment,
# and all five land inside this function, so a function-level directive clears
# every finding while leaving the rest of the file checked.
#
# Known cost, verified rather than assumed (shellcheck 0.11.0): the directive
# suppresses SC2034 on this function's locals too, so an unused `local` in
# _hcs_parse will NOT be reported. That blind spot stops at the closing
# brace — the resolution helpers above (_hcs_apply_rex, _hcs_classify_missing,
# _hcs_resolve_via_diff), where an unused local is a far more plausible bug, are
# still fully checked. This is deliberately narrower than the file-level
# equivalent in lib/vendor_invoke.sh, per that comment's own advice to narrow
# the scope once a file grows logic worth checking.
_hcs_parse() {
    local label="$1"; shift

    HOS_CHANGESET_STATUS=""
    HOS_CHANGESET_MODE=""
    HOS_CHANGESET_FILES=()
    HOS_CHANGESET_RAW_COUNT=0
    HOS_CHANGESET_DROPPED=0
    HOS_CHANGESET_DELETED=0
    HOS_CHANGESET_REF=""
    HOS_CHANGESET_STEP=""
    HOS_CHANGESET_SOURCE=""
    HOS_CHANGESET_EXIT=""

    local selector="" diff_ref="" step_val=""
    local diff_seen=false step_seen=false
    local explicit_paths=()

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --help|-h)
                hos_changeset_usage "$label"
                HOS_CHANGESET_EXIT=0
                return 1
                ;;
            --all)
                if [[ -n "$selector" && "$selector" != "all" ]]; then
                    _hcs_fatal "$label" 2 "'--all' and '$(_hcs_selector_name "$selector")' are mutually exclusive selectors"
                    return 1
                fi
                selector="all"
                shift
                ;;
            --staged)
                if [[ -n "$selector" && "$selector" != "staged" ]]; then
                    _hcs_fatal "$label" 2 "'--staged' and '$(_hcs_selector_name "$selector")' are mutually exclusive selectors"
                    return 1
                fi
                selector="staged"
                shift
                ;;
            --empty-changeset)
                if [[ -n "$selector" && "$selector" != "empty-changeset" ]]; then
                    _hcs_fatal "$label" 2 "'--empty-changeset' and '$(_hcs_selector_name "$selector")' are mutually exclusive selectors"
                    return 1
                fi
                selector="empty-changeset"
                shift
                ;;
            --diff)
                if $diff_seen; then
                    _hcs_fatal "$label" 2 "--diff given more than once"
                    return 1
                fi
                if [[ $# -lt 2 || "$2" == -* ]]; then
                    _hcs_fatal "$label" 2 "--diff requires a <ref> argument"
                    return 1
                fi
                if [[ -n "$selector" && "$selector" != "diff" ]]; then
                    _hcs_fatal "$label" 2 "'--diff' and '$(_hcs_selector_name "$selector")' are mutually exclusive selectors"
                    return 1
                fi
                diff_seen=true
                diff_ref="$2"
                selector="diff"
                shift 2
                ;;
            --step)
                if $step_seen; then
                    _hcs_fatal "$label" 2 "--step given more than once"
                    return 1
                fi
                if [[ $# -lt 2 || ! "$2" =~ ^[0-9]+$ ]]; then
                    _hcs_fatal "$label" 2 "--step requires a non-negative integer"
                    return 1
                fi
                step_seen=true
                step_val="$2"
                shift 2
                ;;
            -*)
                _hcs_fatal "$label" 2 "unknown option '$(_hcs_show "$1")' — refusing to treat it as a filename"
                return 1
                ;;
            *)
                if [[ -n "$selector" && "$selector" != "explicit" ]]; then
                    _hcs_fatal "$label" 2 "'$(_hcs_show "$1")' and '$(_hcs_selector_name "$selector")' are mutually exclusive selectors"
                    return 1
                fi
                selector="explicit"
                explicit_paths+=("$1")
                shift
                ;;
        esac
    done

    if $step_seen; then
        HOS_CHANGESET_STEP="$step_val"
        if [[ -z "$selector" ]]; then
            selector="step"
        fi
    fi

    case "$selector" in
        "")
            HOS_CHANGESET_STATUS="unscoped"
            HOS_CHANGESET_MODE="none"
            HOS_CHANGESET_SOURCE="no selector (project enumeration)"
            ;;
        all)
            HOS_CHANGESET_STATUS="all"
            HOS_CHANGESET_MODE="all"
            HOS_CHANGESET_SOURCE="--all (project enumeration)"
            ;;
        empty-changeset)
            HOS_CHANGESET_STATUS="empty"
            HOS_CHANGESET_MODE="empty-changeset"
            HOS_CHANGESET_SOURCE="an empty changeset resolved by the runner"
            ;;
        explicit)
            HOS_CHANGESET_MODE="explicit"
            HOS_CHANGESET_SOURCE="${#explicit_paths[@]} explicit path(s)"
            _hcs_apply_rex "$label" "" "${explicit_paths[@]}" || return 1
            ;;
        diff)
            HOS_CHANGESET_MODE="diff"
            HOS_CHANGESET_REF="$diff_ref"
            HOS_CHANGESET_SOURCE="--diff $(_hcs_show "$diff_ref")"
            _hcs_git_preconditions "$label" || return 1
            _hcs_resolve_via_diff "$label" "$diff_ref" "$diff_ref" || return 1
            ;;
        step)
            _hcs_git_preconditions "$label" || return 1
            local range
            range="$(get_step_range "$step_val" "$_HCS_TOPLEVEL")"
            if [[ -z "$range" ]]; then
                _hcs_fatal "$label" 3 "step ${step_val} has no step-head audit event — cannot scope a changeset; pass --diff <ref>"
                return 1
            fi
            local base="${range%%..*}"
            if [[ -z "$base" ]]; then
                _hcs_fatal "$label" 3 "step ${step_val} has no base commit (range '$(_hcs_show "$range")') — cannot scope a changeset; pass --diff <ref>"
                return 1
            fi
            HOS_CHANGESET_MODE="step"
            HOS_CHANGESET_REF="$range"
            HOS_CHANGESET_SOURCE="--step ${step_val} ($(_hcs_show "$range"))"
            _hcs_resolve_via_diff "$label" "$range" "$range" || return 1
            ;;
        staged)
            HOS_CHANGESET_MODE="staged"
            HOS_CHANGESET_SOURCE="--staged"
            _hcs_git_preconditions "$label" || return 1
            _hcs_resolve_via_diff "$label" "HEAD" "--cached" || return 1
            ;;
    esac

    return 0
}
