# Prompt Artifact — second_review_logic.py / validation_logic.py / pr_readiness.py (v2502, Part 1)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/second_review_logic.py`, `scripts/oversight/validation_logic.py`, `scripts/automation/lib/pr_readiness.py`, `tests/oversight/test_second_review_logic.py`, `tests/oversight/test_validation_logic.py`, `tests/automation/test_pr_readiness.py`, `docs/OVERSIGHT-RUNBOOK.md` |
| **Description** | #2502 Part 1 (findings 2–6). Report and ledger reads refuse symlinks, FIFOs and other non-regular files, and are size-capped. `effective` gets a `--fail-exit` mode. The `_load_validation_logic` cache no longer keeps a half-initialised module after a failed load. `effective_verdict` is split into helpers with no behaviour change. Finding 1 (the producer-side delimiter for the forged-fence prose case, architect ruling A-5) is **not** in this part, because it needs its own design pass. |
| **Design** | No new design. These are bounded SHOULD_FIX/NIT findings from the #2084 S1 review, listed in issue #2502 with their fixes. The existing design is `docs/v0.7.0/ADR-2084-ledger-aware-second-review-verdict.md` / `TD-2084-S1-effective-verdict-req-w08.md`. |
| **Date** | 2026-12-05 |
| **Model** | claude-opus-5-5 (orchestrating worker and `coder` subagent) |
| **Risk level** | HIGH (planned; `.py` gate logic on the REQ-W-08 path, security-finding domain) |
| **Human review status** | ⬜ Pending |

---

## Prompt

Worker → `coder` subagent brief:

```
Implement Part 1 of GitHub issue #2502 (findings 2, 3, 4, 5, 6 only — NOT finding 1) in the HOS
repo. cwd: the Worker clone root. Branch
worker-2502-verdict-read-hardening-261205110501-1809681 is already checked out. Do NOT switch
branches, stash, check out other refs, reset, or push.

Background: #2084 S1 (merged) added effective_verdict in scripts/oversight/second_review_logic.py
and moved REQ-W-08 (_check_second_review in scripts/automation/lib/pr_readiness.py) onto it. The
review of S1 left these bounded findings. Read issue #2502's text in this brief, not the issue.

F2 — symlinks (CWE-59). _check_second_review reads the latest report and step<N>-ledger.jsonl and
  follows symlinks. Refuse a symlinked report file, a symlinked ledger file, and a symlinked
  .claudetmp/second-review directory. REQ-W-08 fails closed with a clear message naming the file
  (never its contents).
F3 — FIFO / oversize hang. Three reads do no regular-file check and no size cap:
  `latest.read_text` in _check_second_review; validation_logic.load_ledger's open(); and the
  `effective` CLI's open(args.file) in _cmd_effective. Fix: open with
  O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC, fstat, require S_ISREG, then do a bounded read.
  Refuse anything over a cap (use 4 MiB; the largest real report is ~18 KB) instead of
  truncating. Put ONE shared helper in validation_logic.py (second_review_logic already loads
  that module by path, and pr_readiness reaches it through second_review_logic). Do not copy the
  logic into three places. Before writing it, look at the existing patterns:
  scripts/oversight/chunk_logic.py:_read_regular_file (repo-relative only, chunk errors, so not
  directly reusable), bootstrap/tmp_reaper.py:497, bin/lib/usage_pause.py:2169.
  Semantics to keep: load_ledger still treats a MISSING ledger as the empty set. Every other
  failure (symlink, FIFO, directory, oversize, ELOOP, any OSError) must RAISE so the callers
  fail closed. Today load_resolved raises and REQ-W-08 reports "ledger ... unreadable — failing
  closed". Keep that path. The `effective` CLI prints its existing report-unreadable /
  ledger-unreadable error JSON. load_ledger is shared with run_panel.sh (lines ~789, ~828),
  validation_logic `process`, and validate_agents/scripts/self.sh. Check each consumer and
  confirm the stricter read cannot break a legitimate ledger. Report what you found.
F4 — CLI exit code. `second_review_logic.py effective` exits 0 even when it prints `error`, so a
  shell caller checking $? fails open. Add an opt-in `--fail-exit` flag. With it, exit 0 ONLY
  when the printed verdict is exactly "approve" (an allowlist), exit 1 for every other verdict
  including error, and keep exit 2 for usage errors. Without the flag, behaviour is unchanged
  (there is no caller yet; #2084 S2a will be the first). Update the docstring, the argparse help,
  and docs/OVERSIGHT-RUNBOOK.md ~line 842 (one sentence about --fail-exit for shell callers).
F5 — loader cache. second_review_logic._load_validation_logic sets sys.modules[name] before
  exec_module and leaves a half-initialised module behind when the load fails. Pop it on
  failure, exactly as pr_readiness._load_oversight_module already does (lines ~137-155).
F6 — readability. effective_verdict has cyclomatic complexity ~41. Extract `_ev_header` and
  `_ev_collect_sections` (or similarly named private helpers). This is a PURE refactor: every
  existing effective_verdict test must pass unchanged.

Out of scope: finding 1 (forged fence / producer delimiter), _split_sections, aggregate_verdicts,
run_second_review.sh, the other CLI subcommands (aggregate, salvage, digest-validators,
consumption), fingerprint/ledger schema (#2503), coverage evidence (#2492), .claude/agents/**,
bootstrap/**, contract/**. REQ-W-08 behaviour on well-formed reports must not change.

Tests (each finding needs a regression test; put them in the existing test files):
  - F2: symlinked report, symlinked ledger, and symlinked review dir each fail REQ-W-08 closed.
    The CLI refuses a symlinked --file and a symlinked --ledger.
  - F3: a FIFO at the report path and at the ledger path fails closed WITHOUT hanging (use
    os.mkfifo, and guard the test with a timeout so a regression fails instead of hanging). An
    oversize report/ledger fails closed. A directory at the ledger path fails closed. A missing
    ledger is still the empty set.
  - F4: --fail-exit gives 0 on approve, 1 on request_changes and 1 on error (unreadable report);
    the default stays 0.
  - F5: a failing load leaves no sys.modules entry, and a later load succeeds.
  - F6: covered by the unchanged existing suite.
  Use tmp_path for everything. The suite enforces zero leaked temp entries.

Commits: small and logical. Every commit message ends with ONE contiguous trailer block (no
blank lines inside it):
Prompt-Artifact: prompts/scripts/oversight/second_review_logic.v2502.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Never write "closes/fixes/resolves #N" in a commit message. Refer to the issue as "#2502 Part 1".

Before you report back, run:
  scripts/oversight/.venv/bin/python -m pytest tests/oversight/test_second_review_logic.py
    tests/oversight/test_validation_logic.py tests/automation/test_pr_readiness.py -q
  bash scripts/oversight/run_gates.sh --diff origin/main
and fix anything red (black formatting included). Self-flag per AGENTS.md (RISK / CONFIDENCE /
BLAST RADIUS). Report: the commit SHAs, the files changed, the load_ledger consumer audit, and
the test and gate results.
```

---

## Review-round addition (outside the original brief)

The brief above covers findings F2–F6 only. One further change was made during review and is **not** in that brief. It is recorded here so the artifact matches what was built.

- **What was found.** The first full cross-vendor second review (codex, report `step2502-20261205T113743.md`) raised a HIGH CWE-367 (time-of-check/time-of-use) on REQ-W-08. `_check_second_review` checked that `.claudetmp/second-review` and the report were not symlinks, then opened them by path. A directory swapped in between the check and the open could redirect the reads.
- **What was added.**
  - A new shared primitive, `open_dir_nofollow(root, components)` in `scripts/oversight/validation_logic.py`. It walks from a root fd and opens each component with `O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC` relative to the parent fd, then returns the final directory fd.
  - An optional keyword-only `dir_fd` argument on the four readers: `read_regular_text` and `load_ledger` (`validation_logic.py`), and `read_report_text` and `load_resolved` (`second_review_logic.py`).
  - `_check_second_review` (`scripts/automation/lib/pr_readiness.py`) now walks repo root → `.claudetmp` → `second-review` through `open_dir_nofollow`, holds that fd, and lists the directory, reads the report and reads the ledger relative to it. It closes the fd on every path. A symlinked `.claudetmp` or `second-review` now fails REQ-W-08 closed, naming the component.
- **Commits.** `8b960af10` (the held-fd walk and the `dir_fd` keyword), `5f65b2829` (tests that kill the walk's mutants: ELOOP mapping and fd-leak accounting) and `769c3fce7` (restores the REQ-W-13 `latest.name` message changed by a rename in `8b960af10`, and merges a string literal).
- **Why it was built without a new brief.** It was a review finding on the change under review, fixed within the same files and the same REQ-W-08 path. The security-reviewer and code-reviewer re-reviewed it, and the final second review at `769c3fce7` approves.
- **Follow-up.** The final agy second review raised two low defensive gaps in `open_dir_nofollow`: no validation of path components (`..`, separators, absolute paths), and the close-before-reassign ordering in the walk. Neither is reachable from the single current caller, which passes the literal components `(".claudetmp", "second-review")`. Both are tracked in **#2533**.
