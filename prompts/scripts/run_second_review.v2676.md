# Prompt Artifact — run_second_review.sh (#2676: quiet SC2163 in `_pin_assign`)

| Field | Value |
|---|---|
| **Generated file** | `scripts/run_second_review.sh` (`_pin_assign`, one line) |
| **Description** | Issue #2676: the CI `shellcheck` job has been red on main since #2666. Its only new finding is SC2163 on `export "$1"` / `export -n "$1"` in `_pin_assign`; the fix uses the `${1?}` form shellcheck documents. No behaviour change. |
| **Date** | 2026-12-17 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (validated: composite 0.5465 MEDIUM from whole-file signals `shell_logic` 0.90 and `historical_density` 0.91; the diff itself is one line. The brief below was written at LOW and its trailer block was raised to MEDIUM on amend) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief (verbatim, trailer block elided):

```
Issue #2676 (bug fix, no design needed). You are on branch
worker-2676-shellcheck-sc2163-261217103501-2172578. Do not switch branches, do not stash,
do not push.

Problem: the CI `shellcheck` job (.github/workflows/shellcheck.yml, runs
`shellcheck --shell=bash --severity=warning`) has been red on main since #2666.
Reproduced locally; the only finding new since #2666 is:

scripts/run_second_review.sh:555:38: warning: This does not export '1'. Remove $/${} for
that, or use ${var?} to quiet. [SC2163]
scripts/run_second_review.sh:555:59: (same, for `export -n "$1"`)

Line 555, in `_pin_assign()`:
    if [[ "$3" -eq 1 ]]; then export "$1"; else export -n "$1"; fi

Exporting the variable *named by* $1 is intentional (#2631 S2 pin save/restore). Fix with
shellcheck's documented idiom, with no behaviour change: `export "${1?}"` and
`export -n "${1?}"`. $1 is always set here (the preceding `printf -v "$1"` already used
it). Do NOT add a `# shellcheck disable`; make no other change. Do NOT fix the SC2337
warnings shellcheck 0.12 reports elsewhere — CI's older shellcheck does not flag them, so
they are out of scope.

Verify with shellcheck --shell=bash --severity=warning on the file (only SC2337 may
remain), then run the targeted tests (`pytest -k "second_review or pin"`). Commit exactly
one commit. Self-flag per AGENTS.md.
```

## Iterations

One. The coder reported 1318 targeted tests passed and 0 failed, and full-tree shellcheck
clean apart from SC2337.

## Notes

- SC2337 ("grep -q under pipefail is subject to a race") appears in 24 places across the
  tree under shellcheck 0.12.0 but did not fail CI before #2666, so the runner's shellcheck
  predates that check. It is out of scope here and becomes live when the runner upgrades.
