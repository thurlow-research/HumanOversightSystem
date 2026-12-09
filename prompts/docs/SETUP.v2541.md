# Prompt Artifact — Linux-only platform statement (#2541)

| Field | Value |
|---|---|
| **Generated file** | `docs/SETUP.md` (+ `README.md`, `docs/CRON-SETUP.md`, `METHODOLOGY.md`, `docs/SHELL-PORTABILITY.md`) |
| **Description** | #2541: state that HOS is supported on Linux only; macOS is deferred (known blockers #2431); Windows is not supported. No doc may present macOS as a supported platform. |
| **Date** | 2026-12-09 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (worker-declared; `METHODOLOGY.md` is a protected surface; risk-assessor may raise) |
| **Human review status** | ⬜ Pending |

---

## Worker design decisions (bind the coder)

1. **Docs only.** No code, no tests. `bootstrap/hos_bootstrap.sh` and `bootstrap/setup_clis.sh` platform-detection code is not touched (issue: "a docs statement, not a removal").
2. **One canonical statement, reused.** Wording: "**Supported platform: Linux.** HOS is supported on Linux only. macOS is not currently supported: known blockers are tracked in #2431 (BSD `RE_DUP_MAX` regex bound, symlinked `/var` record path). Windows is not supported." Link #2431 as `https://github.com/thurlow-research/HumanOversightSystem/issues/2431`.
3. **Where:** `README.md` at the top of "Applying to a Project"; `docs/SETUP.md` as the first item under "Prerequisites"; `docs/CRON-SETUP.md` replaces the line-4 "Works on macOS (development) and Ubuntu/Linux" claim.
4. **CRON-SETUP macOS notes** (gtimeout/coreutils ~line 30, crontab Full Disk Access ~line 488, gtimeout ~line 598): keep them, but each must be visibly marked unsupported — label them "macOS (unsupported, for future reference)" in place. Do not present them as a supported path.
5. **METHODOLOGY.md:487** `hos_bootstrap.sh` row: note the macOS (brew) branch is retained but unsupported (#2431).
6. **docs/SHELL-PORTABILITY.md** "Target environments" lists macOS as a target. Keep the Bash 3.2 portability rule (it is a code-portability rule, not a support claim), but add one sentence stating that the macOS rows are a portability target for scripts, not a supported platform for running HOS (Linux only; #2431).
7. Historical design docs (`docs/v0.4.0/`, `docs/v0.7.0/`, `docs/specs/`, `docs/releases/`) are records and are not edited.

## Prompt

Dispatched by the autonomous worker to the `coder` subagent (exact text below).

```
Implement HOS issue #2541 (docs only) in the Worker clone at the current working directory, on branch worker-2541-linux-only-platform-261209140502-814810. It is already checked out. Do not create or switch branches, and do not git stash, checkout or reset.

Read first: the worker design decisions in prompts/docs/SETUP.v2541.md (they bind you), then README.md ("Applying to a Project", ~line 223), docs/SETUP.md ("Prerequisites", ~line 12), docs/CRON-SETUP.md (lines 1-35, ~480-495, ~590-600), METHODOLOGY.md line ~487, docs/SHELL-PORTABILITY.md lines 1-20.

ISSUE #2541 (binding): HOS does not run on macOS today. State in the docs that HOS is supported on Linux only until the macOS issues are fixed. macOS support is deferred; its known blockers are #2431. Windows is not supported.
Changes:
- Add the canonical platform statement (decision 2) to README.md and docs/SETUP.md where a new user looks first (decision 3).
- docs/CRON-SETUP.md: replace the line-4 claim with that statement. Keep the macOS-specific notes only under an explicit "macOS (unsupported, for future reference)" label (decision 4).
- METHODOLOGY.md ~487: note the macOS branch of hos_bootstrap.sh is retained but unsupported.
- docs/SHELL-PORTABILITY.md: decision 6.
- Leave bootstrap/hos_bootstrap.sh and bootstrap/setup_clis.sh unchanged.
Acceptance: README.md and docs/SETUP.md both state Linux-only support and link #2431. No doc (outside historical design records, decision 7) presents macOS as a supported platform.

Keep edits minimal; plain direct prose. Then commit everything (including prompts/docs/SETUP.v2541.md) as ONE commit:
  docs(#2541): state HOS is supported on Linux only; macOS deferred (#2431)
with exactly one contiguous trailer block at the end (blank line before it, none inside it):
Prompt-Artifact: prompts/docs/SETUP.v2541.md
AI-Model: claude-opus-5-5
AI-Risk: MEDIUM
Supervised-by: ScottThurlow
Do not write any closing keyword (closes/fixes/resolves #N) in the commit message. Do not push. Then run `bash scripts/oversight/run_gates.sh --diff origin/main` and report the result, plus your self-flag (RISK/CONFIDENCE/BLAST RADIUS).
```
