# [your project] — Oversight Pipeline Runbook

Complete guide to running the Human Oversight System for each build step.
Reference `contract/step-manifest.yaml` for per-step risk tiers and required sign-offs.

---

## Prerequisites

```bash
# Verify CLIs are authenticated
agy -p "hello"              # should respond
codex exec "hello"          # should respond
gh auth status              # should show authenticated
scancode --version          # should show version (Level 1 IP detection)

# Verify validators are ready
cd ~/[your project]
bash scripts/oversight/run_validators.sh parking/admin.py 2>/dev/null \
  && cat .claudetmp/oversight/validators/summary.json | python3 -m json.tool | head -5
```

---

## Autonomous Operation Layer

The pipeline in this runbook can be driven two ways: by a human in an
interactive Claude Code session, or **autonomously** by two cron agents —
`worker` and `overseer`. Both ship in `.claude/agents/` (`worker.md`,
`overseer.md`) and each has an INTERACTIVE mode and an AUTONOMOUS mode; the
agent checks which mode it is in before acting.

**What each does (autonomous mode):**

- **`worker`** (`bin/hos-cron --role worker`) — picks the highest-priority open
  `needs-ai` issue for the active milestone (`priority:critical` > `high` >
  `medium` > `low`; no label ⇒ `low`), breaking ties by lowest issue number,
  runs the per-step pipeline below
  through the specialist agents, runs the inner-loop tests and validators, and
  hands off to `oversight-orchestrator` to open a PR. It opens PRs; it never
  approves or merges them, and it never writes implementation work itself.
- **`overseer`** (`bin/hos-cron --role overseer`) — reviews the open bot PRs,
  runs every applicable review lens itself (INTERIM #2385, until #1643 W7/W8;
  only where the dimension sweep is installed, i.e. the HOS source repo, and
  every consumer verdict says the lenses did not run:
  the lenses `run_post_change_sweep.sh` returns for the PR's changed files, each
  dispatched to its reviewer agent without the worker's register or PR-body
  rationale; a blocking lens finding bounces the PR, a lens that fails to run
  means `needs-human`; on any PR where a lens is required, the overseer never
  auto-merges and only proposes, per the #2385 Q2 C ruling, until W7), checks
  the risk tier and gates against the merge-authority matrix, and either
  **auto-merges** (tier ≤ `OVERSEER_CEILING`, default `HIGH`, non-protected
  surface, all checks green) or escalates to **HUMAN_REQUIRED** (CRITICAL tier,
  protected surface, or above ceiling). It evaluates and merges; it never opens
  branches or PRs.

Together they build, review, and merge LOW–HIGH risk changes end-to-end with no
human in the loop. CRITICAL and protected-surface changes always stop at a human.

**Invocation & scheduling.** `bin/hos-cron` is run from crontab on a staggered
schedule so the two roles never collide, e.g.:

```cron
1,6,11,...  * * * *  /path/to/hos-cron --role worker   --project <name> >> /tmp/hos-worker-<name>.log 2>&1
4,9,14,...  * * * *  /path/to/hos-cron --role overseer  --project <name> >> /tmp/hos-overseer-<name>.log 2>&1
```

**Monitoring logs.** Each cycle appends to `/tmp/hos-<role>-<project>.log`
(the redirect target above). Cron lifecycle events are also written to the
cycle log, and audit decisions land in `audit/oversight-log.jsonl` (synced to
the `audit-log` branch each cycle). Tail the log to watch a cycle:

```bash
tail -f /tmp/hos-worker-<project>.log
tail -f /tmp/hos-overseer-<project>.log
```

**Intervening.** Three controls, from softest to hardest:

1. **`needs-human` ⇄ `needs-ai` handoff** — the normal channel. The overseer
   escalates a PR by labeling its issue `needs-human`; you respond by removing
   `needs-human`, adding `needs-ai`, and commenting your decision. Agents treat
   the `needs-ai` label (not a bare comment) as the resume signal.

   **The act must be performed from your own GitHub account** (the web UI,
   the mobile app, or a personal-access-token `gh` invocation under your own
   login) — `scripts/framework/select_work_candidates.py` (#1540 S2) verifies
   the account that applied the label from the GitHub Events API, not the
   account that happened to be logged in when the label changed.
   **`bootstrap/edit_issue.sh --app human` will NOT work as an authorization
   act**: it writes as `scottthurlow-claude[bot]`, which the gate excludes
   unconditionally, and no helper script can ever be written to fix this — any
   such tool would run under an App identity and produce the same excluded
   actor. **If the issue already carries `needs-ai`** (the common case for an
   overseer escalation that has cycled before, or any issue a human is
   re-authorizing), GitHub's label writes are idempotent and re-applying it
   produces no new event: remove it first, then re-add it, both from your own
   account.

   **What the act does and does not do (FR29's meaning clause).** Applying
   the dispatch label from your own account **starts autonomous work on that
   issue** — including an issue you did not author and whose content you do
   not control. It does **not** make the issue's author trusted, and it does
   **not** make the issue's body trustworthy: the gate never reads an
   issue's body or its labels as evidence of who filed it.

   See `docs/LABELS.md` § "The `needs-ai` authorizing act" for the full
   rule, including why `/approve` does not perform this act in the S2 era.

   **Exception — release-request issues (NG3b).** On an issue labeled
   `release-request`, `needs-human` does not mean "the overseer escalated this."
   The worker applies it *itself* (protocol step R4) as part of posting the
   authorization request, and your **removal** of it is one of the three
   authorization signals the worker verifies from the GitHub Events API — not a
   routing gesture. Authorizing a release means performing all three, as the
   same CODEOWNER account, directly in GitHub: add `release-authorized`, remove
   `needs-human`, then assign the issue to **yourself** (last). Do **not** add
   `needs-ai` — it is not the resume signal here; the worker re-evaluates every
   open release request on every cycle. A chat message, a comment, or a
   `needs-ai` label authorizes nothing. See `.claude/agents/worker.md`
   §"Release authorization protocol (NG3b)" and
   `docs/v0.6.0/ADR-039-ng3b-self-assignment-authorization.md`.
2. **Suspend** — pause a project's cron cycles without touching the crontab:
   `bin/hos-suspend --project <name>` (clear with `--clear`). The next cycle
   sees the suspension marker and exits early.
3. **Halt** — open an issue labeled `hos-halt` (#793). At the start of every
   cycle the cron checks for an open `hos-halt` issue and skips the cycle if one
   exists; the overseer treats removing or disabling the halt as outside its
   authority. Close the issue to resume.

For the agent rosters, model assignments, and the full pipeline diagram, see
`docs/AGENTS.md` → *Autonomous Operation Layer*. To configure this layer (the
`OVERSEER_CEILING` ceiling, the active-milestone/build-plan routing, and the
`HOS_BOT_LOGIN` identity guard), see `docs/CUSTOMIZATION.md`.

---

## Brownfield Onboarding — Applying HOS to an Existing Codebase

> **For recommended gate re-enable order and strategic guidance**, see [`docs/BROWNFIELD-ONBOARDING.md`](BROWNFIELD-ONBOARDING.md). This section covers the mechanical steps; that document covers why and in what order.

When adding HOS gates to a codebase that was not built with them, everything will fail at once. The gate suspension mechanism lets you accept the existing technical debt, then eliminate it domain by domain while preventing new debt from accumulating in domains you've already cleaned up.

**Process:**

**1. Create the suspension manifest** (human only — agents may not create this):
```bash
cp contract/gate-suspension.template.md contract/gate-suspension.md
# Edit the file: fill in Authorized by, Date, Reason
# Add one SUSPENDED: line per gate/reviewer you're suspending
git add contract/gate-suspension.md
git commit -m "chore: add gate suspension for brownfield HOS onboarding"
```

**2. Verify gates are suspended:**
```bash
bash scripts/oversight/gates/lint_check.sh --all
# Should print: ⏸ GATE SUSPENDED: lint
```

**3. Work reviewer by reviewer.** Choose a domain (e.g., lint), fix all existing issues in that domain, verify the gate passes clean, then re-enable it:
```bash
# Fix all lint issues, then verify:
bash scripts/oversight/gates/lint_check.sh --all
# → GATE PASS: ...

# Re-enable: remove the SUSPENDED: lint line from contract/gate-suspension.md
# Add an entry to the Re-enable log, then commit:
git add contract/gate-suspension.md
git commit -m "chore: re-enable lint gate — all existing lint errors resolved"
```

**4. Repeat for each domain.** The invariant: once re-enabled, a gate stays on. Do not re-suspend a gate that has already been re-enabled — fix the regression instead.

**Gate name reference:**

| Gate script | Suspension name | Sign-off role name |
|---|---|---|
| `lint_check.sh` | `lint` | — |
| `type_check.sh` | `types` | — |
| `secret_scan.sh` | `secrets` | — |
| `security_scan.sh` | `security` | `security` |
| `dependency_audit.sh` | `dependencies` | — |
| `template_refs_check.sh` | `template-refs` | — |
| `portability_check.sh` | `portability` | — |
| `django_check.sh` | `django` | — |
| code-reviewer sign-off | `code-review` | `code-review` |
| security-reviewer sign-off | `security` | `security` |
| privacy-reviewer sign-off | `privacy` | `privacy` |
| ui-reviewer sign-off | `ui` | `ui` |
| a11y-reviewer sign-off | `a11y` | `a11y` |
| infra-reviewer sign-off | `infra` | `infra` |
| ops-reviewer sign-off | `ops` | `ops` |
| reliability-reviewer sign-off | `reliability` | `reliability` |
| unit-test sign-off | `test-unit` | `test-unit` |
| system-test sign-off | `test-system` | `test-system` |

> Any required sign-off role can be suspended by adding `SUSPENDED: <role>` to
> `contract/gate-suspension.md` — the evaluator's suspension check is generic over
> every role in `required_signoffs`. **Differences in how they re-enable:** pure
> script gates (lint, types, secrets, template-refs, portability, django) are
> auto-re-enabled after consecutive clean passes; reviewer-role suspensions —
> `security`, which has a reviewer counterpart a passing scan can't satisfy, and
> `dependencies`, whose pass depends on a live advisory database and is therefore
> not reproducible on demand — are removed only by a human. Suspension of any role is additionally **ignored**
> on a step behind the effective human gate (validated tier == CRITICAL or
> `human_gate_required`).
>
> A role suspension takes effect only **after it merges**. The evaluator checks
> each role with `suspension_manager.py --verified-suspension-status <role>`,
> which honours a `SUSPENDED:` line only if the same line is on origin's default
> branch. A PR that adds or edits a suspension line gets `unverified` (exit 6), so
> it still needs that role's sign-off, and so does the PR that first adds the
> suspension. To land a suspension, merge it in its own PR first; the work it
> covers follows in a later PR. If the default branch cannot be verified (no network, stale
> `origin/<default>`), the result is `unknown` and the role is not waived. Run
> `git fetch origin` and re-run (#2393).

**5. Delete the suspension file when done:**
```bash
rm contract/gate-suspension.md
git add -u && git commit -m "chore: remove gate suspension — all gates active"
```

---

## Project Start Sequence

Run this once before the first build step begins. These agents produce the documents that every subsequent agent reads.

```
1. pm-agent          → docs/pm/CONFIRMED-REQUIREMENTS.md
2. ux-designer        → docs/design/UX-DESIGN-READINESS.md  (pm-agent validates)
3. architect          → docs/architecture/ADR-001-pilot.md
4. ops-designer*      → docs/ops/TELEMETRY-SPEC.md  (architect validates)  *if ops configured
5. technical-design   → docs/design/TECHNICAL-DESIGN.md  (iterated with architect)
```

**Invoke in order:**

```bash
# 1. PM agent — spec review and human Q&A
# "Invoke pm-agent for initial spec review"
# Wait for pm-agent to complete its Q&A with you and write CONFIRMED-REQUIREMENTS.md

# 2. UX designer — design pack audit against full spec
# "Invoke ux-designer for initial design audit"
# ux-designer reads the spec + confirmed requirements, fills all design pack gaps,
# and writes UX-DESIGN-READINESS.md. The readiness document must include:
#   - Feature-by-feature coverage summary
#   - Additions made (token/class/copy-rule) with file and spec feature linkage
#   - Open structural questions (unresolved brand or layout decisions)
# The design pack is ready only when all additive gaps are filled and
# all structural questions are answered or explicitly deferred.
# pm-agent validates the design pack faithfully represents product intent.
# Answer any structural brand questions it surfaces before proceeding.

# 3. Architect — technical architecture
# "Invoke architect for initial architecture review"
# architect reads confirmed requirements + UX-DESIGN-READINESS.md,
# asks any technical questions, and writes ADR-001-pilot.md
# NOTE: architect decisions are final on architecture, but a decision that
# alters user-visible behavior, the cost model, deployment-topology risk, the
# data-retention surface, or operational obligations (e.g. sync→async/queue)
# must clear a human/PM product-boundary checkpoint BEFORE it binds. A change
# with product consequences is not "pure architecture." (see docs/AGENTS.md §2)

# 4. Ops designer — telemetry spec (SKIP if project has no ops complexity)
# "Invoke ops-designer to produce the telemetry spec"
# ops-designer reads the spec + ADR, authors docs/ops/TELEMETRY-SPEC.md.
# architect signs off on the spec before any build step begins.
# Skip this step for CLI tools, libraries, or projects without background jobs,
# external integrations, or multi-service architecture.

# 5. Technical design — detailed spec
# "Invoke technical-design to produce the technical design"
# technical-design reads all documents above, iterates with architect,
# and writes TECHNICAL-DESIGN.md
```

**Gate:** Do not start build step 1 until TECHNICAL-DESIGN.md is architect-approved.

---

## Inner Development Loop (during coding — before the per-step pipeline)

The per-step pipeline below (PHASE 0–11) runs *once per build step*, after coding is complete. But coding itself is an incremental process — N sequential prompts, each building on the previous change. Without local verification between prompts, errors accumulate silently and become expensive to untangle.

**Rule: run cheap gates after every incremental change, before the next prompt.**

```bash
# After each agent-produced code change, before issuing the next prompt:
bash scripts/oversight/gates/lint_check.sh [changed files]
bash scripts/oversight/gates/type_check.sh [changed files]
python manage.py test [affected test module] --keepdb   # or your stack's equivalent
```

If any check fails: fix it before issuing the next prompt. Do not accumulate failures across prompts.

> **Why this matters:** AI agents have limited cross-prompt memory of codebase state. An agent asked to "add X" on a tree where Y is already broken produces code that looks correct but depends on a broken foundation. By the time PHASE 1 gates run (after coding is complete), the failure stack may span many prompts and require significant archaeology to untangle. Local verification after each prompt is the only reliable way to keep the codebase in a known-good state throughout development.

The PHASE 1 gate scripts below serve as a **safety net** — if the inner loop ran correctly, PHASE 1 should be green. A PHASE 1 failure on a gate that the inner loop should have caught (lint, type errors) is a signal that the inner loop was skipped.

---

## Per-Step Pipeline

Run this sequence for each build step (N = step number, e.g. 3).

---

### PHASE 0 — Spec Red-Team (before coding starts)

Invoke the `spec-red-team` Claude agent on the relevant spec section before any code is written. It uses agy adversarially to find gaming vectors, contradictions, and implicit assumptions.

```bash
# Open Claude Code in [your project] and invoke the agent:
# "Use spec-red-team to review the spec section for step N"
# The agent will call agy and create spec-gap GitHub issues for any findings.
# pm-agent must resolve open spec-gap issues before coder starts.
```

**Output:** `spec-gap` GitHub issues (if findings). Coder does not start until pm-agent confirms spec is clear.

---

### PHASE 1 — Gate Scripts (blocking, before review chain)

Run before coding is submitted for review. These fail fast and cheap.

```bash
cd ~/[your project]

# Lint + formatting
bash scripts/oversight/gates/lint_check.sh [changed files...]
# or: bash scripts/oversight/gates/lint_check.sh --all

# Type checking
bash scripts/oversight/gates/type_check.sh [changed files...]

# Secret detection
bash scripts/oversight/gates/secret_scan.sh [changed files...]
# or with staged files: bash scripts/oversight/gates/secret_scan.sh --staged

# Security scan (bandit, HIGH severity = blocking; file-scoped, offline)
bash scripts/oversight/gates/security_scan.sh [changed files...]

# Dependency audit (pip-audit; repo-scoped and network-dependent — takes no
# file arguments and ignores any it is given)
bash scripts/oversight/gates/dependency_audit.sh
```

`secret_scan.sh` reads what the selector names (changed in #2747):

- `--staged`, `--diff` and `--step` scan the git objects, so a later change on disk does not hide a staged or committed key. `--diff <ref>` with one revision also scans the working copy and the staged copy. `--staged` no longer drops files by extension.
- A range or `--step` checks the end state only. A key added and then removed inside the range stays in history and is not found. `--diff <ref>` lists only what git reports.
- Explicit paths and `--all` scan both the working copy and the staged copy. A link is scanned as its target text. `--all` still reads only links and `.py .txt .yaml .yml .json .env .cfg .ini .sh` files.
- `--all` fails if it cannot list a folder: make the folder readable, move it out of the checkout, or pass the changed files or `--diff`. `--all` does not see a staged file that was deleted from disk; use `--staged`.
- `--diff` refuses a merge given as `X^!`; name one parent, `X^1..X`.
- A folder argument fails, unless the folder is empty or a submodule. Merge conflicts and files that cannot be read fail too.
- A second, plain-text pass looks for keys with a known format in files the normal pass skips (`.svg`, `.lock`, paths containing `swagger`, comments in YAML and INI files, validation stamps).
- An allowlist comment (`pragma: allowlist secret`) excuses a password or a random string, but not a key with a known format, and not a password inside a URL (user and password written before the host name). See below.
- Possible keys are no longer checked online, so a revoked key is still reported.
- A large input gets more time (`GATE_TIMEOUT` plus 20 s per MiB), so a run can take longer.

**A fake key that must stay.** Remove a real key and revoke it. For a fake one, add a line to `contract/secret-scan-exceptions.txt`; the file is protected, so a human has to approve it.

- One entry per line: the git blob id, one space, the path from the top of the repository (`<id> tests/fixtures/fake.py`). Empty lines and lines that start with `#` are ignored. Any other line, a NUL or a Windows line end fails the scan.
- `git ls-files -s -- <file>` prints the id of the staged file, and `git hash-object --no-filters <file>` that of the working copy. If the two differ, each needs its own entry.
- Stage the entry for `--staged`, or commit it for every other selector (they read the list from `HEAD`). An entry that is only on disk has no effect.
- Any edit of the file ends the entry.
- An entry covers the whole file, also keys that the report does not list, so the approver must read the file.
- The entry covers the plain-text pass only. If the normal pass reads the file too, each line with the key also needs the comment.
- A key in a `.json` file (no comments) or in the text of a link may have no way out.
- Without detect-secrets, entries excuse nothing; a list that can't be read still fails.
- Limit: some known formats are found only in a certain form. An AWS secret access key without quotes is missed if any comment follows it on the line.

The other gates run tools on the files in the working copy, so they stop (exit 3) when that is not what you named (#2747). `run_gates.sh` then runs no gate at all, so run `secret_scan.sh` on its own if you need its answer.

- `--staged` needs each staged file to be the same on disk. Stage or stash the change, or use `--diff HEAD` to check the working copy (before the first commit, pass the paths). A staged link must lead to an unchanged tracked file.
- `--step` and ranges check today's working copy, not the end of the range. `--diff` refuses a merge given as `X^!`.
- A path that can't be looked up stops the run, also `secret_scan.sh` with `--diff` or `--step`. Give search permission on the folder, or remove the link. With `--diff` and `--step` this covers every tracked file, not only the changed ones; `--staged` looks at the staged paths, and explicit paths at those given.
- A folder, an unreadable file, a pipe, or a link that does not end at a tracked file is refused: pass the files themselves. `bash_check` and `portability_check` report these as findings (exit 1), but with `--staged` all of these stop them with exit 3 first.
- A file that git converted on checkout (`autocrlf`, `eol=crlf`, Git LFS, filters) differs from what is staged, so `--staged` refuses it, and staging it again does not help. Use `--diff HEAD`.
- Submodules, empty folders and links to folders are left out by name; `security_scan.sh` run on its own fails on an empty folder or a link to a folder whose name ends in `.py`. A broken link is left out too.

All must exit 0 before proceeding. Fix any failures before the review chain.

Since #1605 the dependency audit is repo-scoped. It ignores every path argument `run_gates.sh` forwards, because dependency posture is a property of the installed environment, not of a diff. It skips only the runner's explicit `--empty-changeset` no-op run, reporting `NOT CHECKED` with no network call. Any other invocation, including a bare direct run, still checks. The only sanctioned ways to stop a checked run from reporting `GATE FAIL` are a human suspension of the `dependencies` key or fixing the findings (#1504).

---

### PHASE 2 — Risk Assessment

> **For MEDIUM+ steps: capture the prompt artifact BEFORE running this phase.** risk-assessor reads `Prompt-Artifact:` git trailers to invoke `prompt-fidelity`; if the artifact is missing at assessment time, risk-assessor records a missing-artifact finding; on MEDIUM+ the evaluator treats missing trailers/files according to prompt-artifact compliance rules. Only semantic comparison NYI is a non-blocking coverage gap. Run `bash scripts/capture_prompt.sh` and commit with the trailer first, then proceed with Phase 2. (Phase 5 below is a record-keeping step for this artifact, not the trigger.)

Run after gates pass. Scores the code across 12 signal dimensions (across 12 validator scripts) and produces an inspection brief for reviewers.

```bash
# Establish the step's commit range — the SAME range risk-assessor and the
# evaluator use (#204). A build step is normally several sequential commits, so
# HEAD~1 would score only the LAST commit; the validator composite score (which
# drives tier + reviewer-set) must cover the whole step, and must match
# risk-assessor's files_assessed or the evaluator's §7 7b scope check will fail.
PREV_HEAD=$(grep -h '"event":"step-head"' audit/oversight-log.jsonl 2>/dev/null \
  | tail -1 | sed -n 's/.*"head_sha":"\([0-9a-f]*\)".*/\1/p')
BASE_SHA="${PREV_HEAD:-$(git merge-base HEAD "$(git remote show origin 2>/dev/null | sed -n 's/.*HEAD branch: //p' || echo main)")}"
HEAD_SHA=$(git rev-parse HEAD)

# Collect changed files over the whole step range (adjust pattern as needed)
# into an array, so a name with spaces or a leading - stays one file. If the
# count is 0 for a range you know has changes, stop: git diff failed.
CHANGED=()
while IFS= read -r -d '' f; do CHANGED+=("$f"); done \
  < <(git diff -z --name-only "${BASE_SHA}..${HEAD_SHA}" -- '*.py')
echo "${#CHANGED[@]} changed file(s)"

# Run all validators (includes ip_check, prompt_audit_risk, rn_calculator, etc.)
# Keep the --: without it, a changed file named like an option is read as one.
bash scripts/oversight/run_validators.sh -- "${CHANGED[@]}"

# Read results
cat .claudetmp/oversight/validators/summary.json | python3 -m json.tool
```

**Key outputs:**
- `composite_score` — 0.0–1.0
- `tier` — LOW / MEDIUM / HIGH / CRITICAL
- `successful_validators` — if 0, pipeline halted (fail-closed)
- Per-dimension scores in `.claudetmp/oversight/validators/*.json`

**IP check results** (from `ip_check.json`):
```bash
cat .claudetmp/oversight/validators/ip_check.json | python3 -m json.tool
# Level 1: dependency license findings (copyleft/unknown = HIGH)
# Level 2: prompt artifact clean-room analysis
# Level 3: regurgitation stub (not yet active)
```

**Prompt ambiguity results** (from `prompt_ambiguity.json`):
```bash
cat .claudetmp/oversight/validators/prompt_ambiguity.json | python3 -m json.tool
# High ambiguity score → spec was unclear → reviewer attention directed here
```

Then invoke the `risk-assessor` Claude agent:
```
"Run risk-assessor for step N on [changed files]. Score is [composite] (tier: [TIER])."
```

The agent reads all validator output, validates the risk tier (applying deterministic floor rules for auth, DB migrations, PII, booking gates, right-to-erasure, audit log, admin control), and writes `.claudetmp/oversight/validators/risk-assessment.md` containing the validated tier and inspection brief. It scopes its analysis to the step's commit range `base_sha..head_sha` — **not** `git diff HEAD`, which is empty after the coder commits — and records `base_sha`/`head_sha`/`files_assessed` plus a machine-readable `blocking_findings:` list in the artifact header so the evaluator can verify the assessment covered the real diff and act on any blocking finding (#204).

**Subagent Invocations based on Risk Tier:**
- **At MEDIUM+**: risk-assessor invokes `prompt-fidelity` subagent against prompt artifacts to perform semantic prompt-to-code comparison.
- **At HIGH+**: risk-assessor also invokes `dep-mapper` (to map direct imports and framework implicit wiring) and `risk-historian` (to analyze issue history and git churn).
- **At CRITICAL**: risk-assessor additionally performs spec-code fidelity checks and flags confidence-complexity mismatches.

---

### PHASE 3 — Internal Review Chain

Run the review agents in order, directed by the inspection brief from risk-assessor.

**Always required (every step):**
```
Invoke: code-reviewer
Input: inspection brief from risk-assessment.md
Output: sign-off register entry → .claudetmp/signoffs/stepN-register.md
```

**Required by step (check step-manifest.yaml):**

```bash
# See which reviewers are required for step N:
python3 -c "
import yaml
m = yaml.safe_load(open('contract/step-manifest.yaml'))
step = next(s for s in m['steps'] if s['id'] == N)
print('Required:', step['required_signoffs'])
print('System test:', step.get('system_test_applicable'))
print('Human gate:', step.get('human_gate_required'))
"
```

Run parallel reviewers (security + privacy run simultaneously after code-reviewer approves):
```
Invoke: security-reviewer  ← always for MEDIUM+
Invoke: privacy-reviewer   ← steps with PII: 3, 6, 9, 10, 11
Invoke: ui-reviewer        ← step 10 (templates)
Invoke: a11y-reviewer      ← step 10 (templates)
Invoke: infra-reviewer     ← steps 1, 11 (infrastructure)
Invoke: ops-reviewer          ← steps with background jobs, external integrations,
                                 or async work (if ops configured for this project)
Invoke: reliability-reviewer  ← steps introducing or modifying outbound connections
                                 (DB queries, HTTP calls, queue ops, cache reads/writes)
```

> **Note — `ux-designer` has two modes:**
> - **Project start (proactive):** invoked after `pm-agent` completes Q&A, before `architect`. Audits the design pack against the full spec, fills all gaps, and writes `docs/design/UX-DESIGN-READINESS.md`. The architect and technical-design agent read this document before starting their own work.
> - **During the build (reactive):** when `ui-reviewer` or `a11y-reviewer` finds a design pack gap (missing token, undocumented component, contrast failure), they invoke `ux-designer` rather than escalating to human. `ux-designer` extends the design pack and notifies both reviewers. This happens within the existing review iteration — it does not add a new pipeline phase.

> **Note — `ops-designer` has two modes (optional — projects with background jobs, external integrations, or multi-service architecture):**
> - **Project start (proactive):** invoked after `architect` completes the ADR. Authors `docs/ops/TELEMETRY-SPEC.md` — the observability contract covering logging conventions, metric naming, tracing requirements, health checks, and dashboard/alerting intent. `architect` signs off on the spec before any build step begins.
> - **During the build (reactive):** when `ops-reviewer` finds a gap not covered by the spec, it escalates to `ops-designer` who fills the gap (additive: already-covered component only) or escalates to architect + human (structural: new component, new dependency, new instrumentation class). This happens within the existing review iteration — it does not add a new pipeline phase.

**Unit tests (iterate with coder until 80%/75%):**
```
Invoke: unit-test
Target: 80% coverage, 75% mutant score
Issues: creates test-resistance GitHub issue on 5-round loop exhaustion
```

**Sign-off register** — each agent writes one entry. Format:
```
## security | parking/views.py | 2026-06-11T15:10Z
Status: APPROVED
Agent: security-reviewer
Artifact: parking/views.py, parking/models.py
Iterations: 2
Critical_findings_resolved: false
Notes: Clean review. select_for_update() present. No cross-tenant leaks.
```

---

### PHASE 4 — System Tests (if applicable for this step)

```bash
# Check if system tests apply for this step:
# system_test_applicable: true in step-manifest.yaml

# Run system tests
cd ~/[your project]
python manage.py test tests/system/ --keepdb

# pm-agent must have signed off on the test plan before tests run.
# Invoke: system-test agent (runs tests + writes register entry)
```

Persistent failures after 5 rounds → `bug` GitHub issue filed → escalate to architect.

---

### PHASE 5 — Prompt Artifact Capture (MEDIUM+ steps)

For steps where risk tier is MEDIUM or above, capture the prompt artifact. If you haven't already done so before Phase 2 (see note at Phase 2), do it now and amend the commit with the `Prompt-Artifact:` trailer.

```bash
# Capture prompt artifact (mirrors src/ structure into prompts/)
bash scripts/capture_prompt.sh parking/views.py "Booking gate logic for step 6"

# Add Prompt-Artifact trailer to commit message:
git commit -m "Add booking gate view

Implements three-gate booking creation: horizon check, one-active check,
and GiST exclusion constraint for overlap safety.

Prompt-Artifact: prompts/parking/views.md
AI-Model: <actual-model-id-running-this-session>
AI-Risk: CRITICAL"
```

---

### PHASE 6 — Second Review (pre-PR, cross-vendor)

Run after all internal reviewers have approved and system tests pass.

```bash
# Get composite score AND validated tier from validators (or re-run if stale)
SCORE=$(cat .claudetmp/oversight/validators/summary.json | \
  python3 -c "import json,sys; print(json.load(sys.stdin)['composite_score'])")
TIER=$(grep -i '^validated_tier:' .claudetmp/oversight/validators/risk-assessment.md | head -1 | awk '{print $2}')

echo "Score: $SCORE  Tier: $TIER"

# Run second review. Pass BOTH --tier and --score: the review must fire on the
# validated tier floor OR the score, because the deterministic risk floor raises
# tier (auth→HIGH, booking/payment→CRITICAL) without raising the score. Gating on
# score alone would let a floor-raised MEDIUM+ step silently skip cross-vendor review.
# Use the SAME step commit range as the validators / risk-assessor (#204), not
# HEAD~1 — otherwise the mandatory MEDIUM+ cross-vendor review silently covers
# only the last commit of a multi-commit step. (BASE_SHA/HEAD_SHA computed as in
# the risk-validators step above; run_second_review's --diff accepts a range.)
bash scripts/run_second_review.sh \
  --step N \
  --tier "$TIER" \
  --score $SCORE \
  --diff "${BASE_SHA}..${HEAD_SHA}"

# Fires when: tier ≥ MEDIUM OR score ≥ 0.30 (agy);  tier ≥ HIGH OR score ≥ 0.55 (codex)
# Output: .claudetmp/second-review/stepN-{timestamp}.md
# verdict: skipped on a MEDIUM+ tier is a COMPLIANCE FAIL — the review must actually run.
# Top-level fields: verdict, highest_severity, unresolved_findings, validated_tier
```

Check the verdict:
```bash
head -8 .claudetmp/second-review/stepN-*.md | tail -5
# verdict: approve | request_changes | error | skipped
```

If `request_changes`: address findings, re-run. If `verdict: error`: check CLI auth.

**Token usage after second review:**
```bash
python3 scripts/oversight/token_tracker.py report
# Shows agy + codex usage vs. subscription quotas
```

---

### PHASE 7 — Oversight Evaluation

Invoke the `oversight-evaluator` agent. It runs Phase 1 (compliance) then Phase 2 (quality).

As part of Phase 1, the evaluator independently re-derives — using `scripts/oversight/change_classifier.py` — the two upstream determinations that can *loosen* oversight: a `Status: N/A` reviewer waiver (verified against the diff for the N/A'd roles, contract §7 condition 9) and an authoring agent's `additive`/`clarifying` self-classification of a change that carries a structural-override signature (contract §2a, condition 10). These checks run **only in the loosening direction** — a step that already cleared a human gate, or a change already classified `structural` with authorization, is not re-checked. A rejected waiver or an uncovered structural change fails compliance and escalates; both emit audit events (`na-invalidated`, `structural-override`) so misclassifications are measurable.

The evaluator also verifies the **risk-assessment scope** (contract §7 condition 7b, #204): `risk-assessment.md`'s recorded `base_sha..head_sha` must match the register's commit range and its `files_assessed` must cover the step diff — otherwise the assessment was scoped to a different (possibly empty) file set and compliance fails. Any `blocking_findings` entry left `resolution: unresolved` (e.g. a non-suspended dep-mapper `Data confidence: LOW` at HIGH+) is itself a **COMPLIANCE FAIL** — this is the consumer that makes a blocking finding actually stop the PR.

```
Invoke: oversight-evaluator
Input: contract/step-manifest.yaml, .claudetmp/signoffs/stepN-register.md,
       .claudetmp/second-review/stepN-*.md,
       .claudetmp/oversight/validators/risk-assessment.md,
       .claudetmp/oversight/step{N}-human-authorization.md (if CRITICAL step)
```

**For any step whose manifest has human_gate_required: true or whose validated tier is CRITICAL — human authorization is required before oversight-evaluator runs (steps 3 and 6 are examples):**
```bash
# Before running oversight-evaluator on applicable steps:
mkdir -p .claudetmp/oversight
cat > .claudetmp/oversight/stepN-human-authorization.md << EOF
Authorized: $(date -I)
Decision: [your explicit decision to proceed]
Reviewed: [what you personally reviewed]
Authorized by: Scott Thurlow
EOF
```

**Evaluator outputs:**
- `PROCEED` → orchestrator opens PR
- `CONDITIONAL_PROCEED` → PR opens with "Human Review Required Before Merge" section
- `ESCALATE` → PR does NOT open; specific question surfaced to human

For ESCALATE, read the escalation items, address them, then re-run.

---

### PHASE 8 — Orchestrator (open PR)

Invoke the `oversight-orchestrator` agent after evaluator recommends PROCEED or CONDITIONAL.

```
Invoke: oversight-orchestrator
Input: .claudetmp/oversight/stepN-evaluation-{ts}.md
```

The orchestrator acts on the evaluator's recommendation:
- **On `PROCEED`**:
  1. Writes `panel-context.md` — structural risk signals only (no internal findings).
  2. Writes `handoff.md` — full picture for human/PR body (with AI-PR attribution).
  3. Opens the PR: `gh pr create --title "[AI: oversight-orchestrator] Step {N}: {name}" --body "$(cat .claudetmp/oversight/stepN-handoff.md)"`.
  4. Prints the panel command.
- **On `CONDITIONAL_PROCEED`**:
  - Same as PROCEED, but appends a "Human Review Required Before Merge" section listing confidence gaps and resolved critical findings.
- **On `ESCALATE`**:
  - PR is NOT opened. Outputs a formatted escalation box to the console listing compliance/quality issues that must be addressed, along with specific remediation instructions.

---

### PHASE 9 — Cross-Vendor Panel (post-PR)

Run after the PR is open. This is the outer loop — adversarial, independent.

```bash
# Get the PR number from the orchestrator output or:
PR=$(gh pr view --json number -q .number)

# Run the full panel
bash scripts/run_panel.sh $PR

# Panel uses: agy (correctness), codex (security + adversary), IP agent, Copilot
# Reads: .claudetmp/oversight/stepN-panel-context.md (structural signals only)
# Posts: one PR thread per finding
# Creates: escaped-defect GitHub issues for new findings
```

**Monitor panel output:**
```bash
# Panel logs to .ai-local/panel/pr{N}-{date}/
ls .ai-local/panel/
```

**Token usage after panel:**
```bash
python3 scripts/oversight/token_tracker.py report
```

---

### PHASE 10 — Human Gate

Review and resolve all PR threads before merging. Threads come from two sources: the
Phase 9 panel (one per finding) and the overseer's own blocking findings — DIRTY-
disposition findings and §8.2 HUMAN_REQUIRED escalations, posted via
`bootstrap/post_review_thread.sh` rather than a plain PR comment specifically so they
participate in this gate (#1207; see `.claude/agents/overseer.md` "Posting comments").

```bash
# List open threads
gh pr view $PR --json reviewThreads

# Each finding must be explicitly addressed:
# - Fix the code and push → thread resolves on re-review
# - Respond with explanation if you disagree → thread resolves when reviewer agrees
# Merge is blocked until ALL threads are resolved (branch protection setting)

# Merge when clean
gh pr merge $PR --squash
```

---

### PHASE 11 — Audit Log Entry

After merge, append the step summary to the audit trail.

```bash
cd ~/[your project]

# Quick entry (full entry generated by orchestrator at PR open time)
python3 -c "
import json
from datetime import datetime, timezone
entry = {
    'ts': datetime.now(timezone.utc).isoformat(),
    'event': 'merge',
    'step': N,
    'pr': $PR,
    'commit': '$(git rev-parse HEAD)',
    'tier': 'HIGH',  # replace with actual tier from summary.json
}
with open('audit/oversight-log.jsonl', 'a') as f:
    f.write(json.dumps(entry) + '\n')
print('Audit entry written')
"

git add audit/
git commit -m "Step N: audit log entry — merge PR $PR"
git push origin build
```

---

## Cross-Role Feedback Loops

When work mid-build reveals a gap in the spec, design pack, or telemetry spec, agents route through a defined chain rather than jumping directly to pm-agent or human. The universal principle: **enter at the lowest authority that can resolve it; escalate only if that level cannot.**

### Spec-gap chain (requirements and design gaps)

```
coder / security-reviewer / privacy-reviewer / reliability-reviewer / system-test design-untestable gaps / other reviewers with contract gaps
  → technical-design    (can it be resolved at the implementation design level?)
      → architect        (does it require an architectural decision?)
          → spec-gap issue for pm-agent   (only if it requires a product decision)
```

**Rules:**
- `coder` halts on meaningful behavioral ambiguity → escalates to `technical-design` with both interpretations
- `security-reviewer` / `privacy-reviewer` with a spec gap → escalate to `technical-design`, not pm-agent directly
- `technical-design` handles the gap or escalates up; it is the first receiver for all spec-gap routes below it
- `architect` creates the `spec-gap` issue when it confirms a product decision is needed; it does not route directly to pm-agent for implementation questions
- `pm-agent` receives `spec-gap` issues, updates the spec, notifies the blocked agent and architect/technical-design of the change

### Design pack loop (UX gaps)

```
ui-reviewer / a11y-reviewer
  → ux-designer    (fill the gap)
      → re-notify invoking reviewer to re-review
          → if still unresolved after 2 cycles: escalate to human
```

**Rules:**
- `ui-reviewer` states the specific missing element when escalating; `ux-designer` fills and notifies back
- `a11y-reviewer` escalates contrast failures; `ux-designer` adds accessible token and notifies back
- `ux-designer` consults `pm-agent` when reactive gap-filling reveals a product-scope question not in the original spec; if pm-agent confirms it's out of scope, creates a `spec-gap` issue and halts
- Maximum 2 cycles before human escalation

### Telemetry spec loop (observability gaps) — projects with ops configured

```
ops-reviewer
  → ops-designer    (fill the spec gap)
      → re-notify ops-reviewer to re-review
          → if still unresolved after 2 cycles: escalate to architect, then human
```

See ops-designer and ops-reviewer agent files for additive vs. structural classification rules.

### What pm-agent does when it receives a spec-gap mid-build

1. Read the issue — understand what agent raised it and what it is blocked on
2. Classify: clarifying / additive / structural
3. Update the spec (structural changes require human approval first)
4. Notify the blocked agent (via issue comment) and `architect` + `technical-design` of the change
5. Close the issue only after the spec is updated and the blocked agent is unblocked

---

## Checkpoint Red-Teams

Run at steps 3, 6, 10, 11 (after those steps are merged):

```bash
# After step 3 — auth system
bash scripts/run_red_team.sh --milestone auth

# After step 6 — booking gates
bash scripts/run_red_team.sh --milestone booking

# After step 10 — admin portals
bash scripts/run_red_team.sh --milestone admin

# After step 11 — live deployment
bash scripts/run_red_team.sh --milestone deploy
```

Each red-team:
- Reads the full codebase (not just a diff)
- Uses codex (adversarial attack chains) + agy (spec vs. implementation gap)
- Requires "not exploitable" attestations — a clean finding list without them is invalid
- Creates `red-team-finding` GitHub issues for critical/high findings
- Output: `.claudetmp/red-team/checkpoint-{milestone}-{ts}.md`

---

## IP Check Details

IP checking runs automatically as part of `run_validators.sh`. But you can run it standalone:

```bash
# Check changed dependency files + prompt artifacts
python3 scripts/oversight/validators/ip_check.py \
  --prompts-dir prompts/ \
  requirements.txt parking/views.py

# Level 1: License check (ScanCode Toolkit — full text comparison)
# Level 2: Prompt artifact clean-room analysis
# Level 3: Regurgitation stub — awaiting AboutCode API access
```

**If Level 1 finds copyleft/unknown licenses:**
```bash
cat .claudetmp/oversight/validators/ip_check.json | \
  python3 -c "
import json, sys
d = json.load(sys.stdin)
for f in d.get('findings', []):
    if f.get('severity') in ('high', 'medium'):
        print(f['message'])
"
```

Address copyleft findings before the PR opens. Unknown licenses → legal review before shipping.

---

## Useful Queries

```bash
# Token burn today
python3 scripts/oversight/token_tracker.py report

# Token burn all-time
python3 scripts/oversight/token_tracker.py report --all

# Escaped defects surface as PR review threads / filed issues, not an audit event.
#   (There is no panel-run audit event; the panel posts to the PR.)
gh issue list --label escaped-defect --state all

# All security findings filed
gh issue list --label security-finding --state all

# Sign-off register for step N
cat .claudetmp/signoffs/stepN-register.md

# Second review run record for step N (the header is frozen at run time, not the gate's verdict)
head -10 .claudetmp/second-review/stepN-<ts>.md
# Second review verdict REQ-W-08 applies: the latest stepN-<ts>.md recomputed against the step ledger (#2084)
python3 scripts/oversight/second_review_logic.py effective --file <latest stepN-<ts>.md> --ledger .claudetmp/second-review/stepN-ledger.jsonl
# Shell callers checking $? add --fail-exit: exit 0 only on an `approve` verdict, 1 for every other verdict including `error` (default exit is 0 for all)

# Risk tier for the current step — read the risk-assessment artifact
#   (risk-assessor writes this file; it does not emit an audit-log event)
head -20 .claudetmp/oversight/validators/risk-assessment.md

# Step head commits recorded in the audit log
jq 'select(.event=="step-head") | {step, head_sha}' \
  audit/oversight-log.jsonl
```

---

## Post-Change Sweep

Run before committing any batch of changes. The sweep agent categorizes your diff and drives all relevant reviews automatically.

```bash
# Step 1 — explain which review dimensions apply to the diff, from the registry
# (no AI, instant; HOS-repo-only until #1643 W7, #1930)
bash scripts/framework/run_post_change_sweep.sh

# Step 2 — invoke the sweep agent in Claude Code
# "Run post-change sweep"
# The agent categorizes the diff itself and invokes the relevant agents in order.
```

**Framework-only changes** (agent files, docs, framework scripts):
```bash
# Fast path — static + AI review of framework files only
bash scripts/framework/run_framework_validation.sh

# Or static-only (no AI, for quick pre-commit check):
bash scripts/framework/run_framework_validation.sh --static-only
```

**What the sweep agent drives, by domain:**

| Domain changed | Agents invoked |
|---|---|
| `.claude/agents/*.md`, `docs/AGENTS.md`, `docs/OVERSIGHT-RUNBOOK.md`, `docs/SETUP.md`, `docs/CUSTOMIZATION.md`, `scripts/framework/**` | `framework-validator` |
| `*.py` app code (application-code) | `code-reviewer` → (parallel) `security-reviewer`, `privacy-reviewer`, `ops-reviewer`* |
| `**/migrations/*.py` (migrations) | `code-reviewer` → (parallel) `security-reviewer`, `privacy-reviewer` |
| `templates/*.html` (templates) | `ui-reviewer`, `a11y-reviewer` (after `code-reviewer` approves) |
| `docker-compose.yml`, `Caddyfile`, `**/*.env.example`, `{project}/scripts/backup.sh` (infrastructure) | `infra-reviewer` |
| `tests/**` (tests) | `unit-test` |
| `Specs/*design*/**` (design-pack) | `ux-designer` → `ui-reviewer` |
| `Specs/*.md` (spec) | `pm-agent` |
| `**/admin*.py`, `**/audit*.py`, `**/operator_console/**` (admin-audit) | `code-reviewer` → (parallel) `security-reviewer`, `privacy-reviewer` |

*\* `ops-reviewer` runs when the change introduces background jobs, external API calls, async tasks, or new failure paths AND `docs/ops/TELEMETRY-SPEC.md` exists. If spec is absent but ops complexity is present, `ops-designer` is invoked first.*

> **Note on `ux-designer`:** Has two modes. **At project start** it is invoked proactively (after `pm-agent`, before `architect`) to audit the design pack against the full spec and write `docs/design/UX-DESIGN-READINESS.md` — see the Project Start Sequence above. **During the per-step pipeline** it is reactive: when `ui-reviewer` or `a11y-reviewer` finds a design pack gap, they invoke `ux-designer` rather than escalating to human. `ux-designer` extends the design pack and notifies both reviewers within the existing review iteration, without adding a new phase.

> **Note on `ops-designer` / `ops-reviewer`:** Optional pair for projects with ops complexity. **At project start** `ops-designer` produces `docs/ops/TELEMETRY-SPEC.md` after `architect` completes the ADR; `architect` signs off. **During the per-step pipeline** `ops-reviewer` enforces the spec; gaps escalate to `ops-designer` (additive changes) or `architect` + human (structural changes). N/A for projects without background jobs, external integrations, or multi-service architecture.

---

## Quick Reference — Which Reviewers for Which Steps

| Step | Risk | code | security | privacy | ui/a11y | infra | test-unit | test-system | process | human gate | red-team |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 Scaffold | LOW | ✓ | | | | ✓ | | | | | |
| 2 Multi-tenant | HIGH | ✓ | ✓ | | | | ✓ | | | | |
| 3 Auth | CRITICAL | ✓ | ✓ | ✓ | | | ✓ | ✓ | ✓ | ✓ | auth |
| 4 Data model | HIGH | ✓ | ✓ | | | | ✓ | | | | |
| 5 Availability | HIGH | ✓ | ✓ | | | | ✓ | ✓ | ✓ | | |
| 6 Booking gates | CRITICAL | ✓ | ✓ | ✓ | | | ✓ | ✓ | ✓ | ✓ | booking |
| 7 Horizon | MEDIUM | ✓ | ✓ | | | | ✓ | ✓ | ✓ | | |
| 8 Cancellation | MEDIUM | ✓ | ✓ | | | | ✓ | ✓ | ✓ | | |
| 9 Notifications | MEDIUM | ✓ | ✓ | ✓ | | | ✓ | ✓ | ✓ | | |
| 10 Admin portals | HIGH | ✓ | ✓ | ✓ | ✓ | | ✓ | ✓ | ✓ | | admin |
| 11 Deploy | HIGH | ✓ | ✓ | ✓ | | ✓ | ✓ | ✓ | | | deploy |

---

## Filing Release-Blocking Issues

If you encounter a bug in HOS that affects a production deployment, use this protocol to report it and request a patch.

**Where to file:** Open an issue in the HOS repo at `thurlow-research/HumanOversightSystem` — not in your consumer project repo. The HOS maintainers triage issues filed there; issues filed in your own repo are not monitored for framework bugs.

**Labels:** Use the existing `bug` label — no new label is needed. The worker's triage picks up `bug`-labeled issues automatically.

**Indicating a release is blocked:** In the issue body, include the line:
```
Release blocking: affects v<version> in production
```
Or prefix the issue title with `[BLOCKER]`, for example:
```
[BLOCKER] R5 §6 condition 2 uses wrong field for authorizing actor
```
Either form signals to the worker that this issue should be triaged with elevated priority.

**Requesting a patch release:** Open an issue with a title starting `[PATCH REQUEST]`. The worker picks up `[PATCH REQUEST]` issues and routes them to human triage. Include:
- The version affected (e.g., `v0.3.x`)
- A minimal reproduction or description of the failure
- The urgency (blocking a deployment, blocking a release cut, etc.)

**What happens next:** The worker's triage classifies the issue. If it is confirmed release-blocking, the maintainer will open a `release-request` issue and cut a patch through the standard release authorization protocol. You will be notified via the original issue.
