# Prompt Artifact — #2631 S3a: protected Codex pin source (codex-pin.conf) and items 34-39

| Field | Value |
|---|---|
| **Generated file** | `scripts/framework/codex-pin.conf` (new), `scripts/oversight/lib/vendor_invoke.sh`, `scripts/run_second_review.sh`, `scripts/automation/lib/overseer_second_review.py`, `scripts/framework/require_overseer_approval.py` (parser only), `scripts/framework/framework_consumer_files.txt`, tests under `tests/oversight/`, `tests/automation/`, `tests/framework/` (including `tests/framework/test_self_review_scripts_1828.py`). Not `protected_surfaces.txt` or `.github/CODEOWNERS`: rows 13-14 were re-sliced to the S3a-0 protection PR (see Round R12). |
| **Description** | #2631 slice S3a per `docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md` §3 (D1-D5, rows 1-12; rows 13-14 re-sliced to S3a-0) and the D6 conf parser, plus the S3a code obligations bound on #2631 (issuecomment-7863290664, -7863337597) and ScottThurlow's S3-8 ruling (items 1-3 accepted, item 4 A, incl. SR-B-H2) recorded on PR #2706. |
| **Date** | 2026-12-20 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (ADR S3-7; pin source for every authority second review; protected surfaces) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2631 slice S3a. Branch worker-2631-s3a-pin-source-261220022001-1567157 is checked out,
cut from origin/main 5f29eb4ad. Do not switch branches, stash, or check out other refs; for an
old copy of a file use `git show <rev>:<path> > /tmp/claude/<name>`. Commit nothing — the worker
commits.

SPEC (binding): docs/v0.7.0/TD-2631-S3-posted-approval-pin-binding.md
- §3 in full (3.1 files, the S3a checklist, the Contingency paragraph, D1-D5, 3.2, 3.3 tests
  A1-A44);
- §4 / D6, ONLY `CODEX_PIN_CONF_MAX_BYTES`, `CODEX_PIN_CONF_REL` and `parse_codex_pin_conf`
  (no stamp renderer/parser/predicate — those are S3b);
- §5.3 rows B40 and B41 (tests/framework/test_codex_pin_conf_parity.py);
- §9 R1, R10 for context. ADR context: docs/v0.7.0/ADR-2357-overseer-second-review.md
  amendment "#2631 S3" (S3-2, S3-6).
Do NOT implement anything from S3b (D7-D11) or S3c (D12).

HUMAN RULING (ScottThurlow, PR #2706, 2026-12-19): S3-8 items 1-3 accepted; item 4 = A.
So rows 13-14 ARE in scope: add to scripts/framework/protected_surfaces.txt
  scripts/oversight/lib/vendor_invoke.sh
  scripts/run_second_review.sh
  scripts/automation/lib/overseer_second_review.py
  scripts/automation/pr_review_cli.py
  scripts/oversight/run_with_retry.sh        (SR-B-H2)
  scripts/oversight/lib/audit_log.sh         (SR-B-H2)
then regenerate with `bash scripts/framework/regen_all.sh` (CODEOWNERS etc.). Follow the
file's existing comment conventions.

ADDITIONAL BINDING S3a OBLIGATIONS (each closes only with code plus a test):
- SR-B-M1: D5 item 3 — when "codex" not in outcome.vendors_run, the record is written with
  codex_pin=None explicitly (agy-only); the runner-pin check does not apply. Test asserts it.
- SEC-N2: the runner's refuse-if-exists check for <out-dir>/codex-pin.json is
  `[[ -e ... || -L ... ]]`, and the file is written atomically (temp in the same dir + mv).
- SEC-N3: bound or omit any served_* values in codex-pin.json; the 4096-byte cap applies to the
  whole file (the reader refuses > 4096).
- SEC-N4 + OPS-O1: the mismatch stderr line never echoes pin values and carries a reason token
  `missing|invalid|primed-none|differs`, e.g.
  `codex pin mismatch (<token>): runner pin differs from primed pin; no record written`
  (keep the TD's fixed prefix wording; values never printed). A43(b)/(c) assert the token.
- REL-R1 (livelock): under --authority, codex-pin.json is written WITHOUT python3 — a printf of
  values already validated against the _PIN_*_RE-equivalent bash patterns — or the runner fails
  before any vendor launches. A missing/invalid file is distinguished from a runner/primed
  mismatch (the token above). Add an A43 case with python3 absent from the runner's PATH.
- REL-R3: A44 adds the case where the stub codex exits non-zero (file still correct or absent
  as designed; record behaviour asserted).
- OPS-O2: a _PIN_BASH OSError emits exactly one stderr line `pin resolver: interpreter
  unavailable`; A42 asserts it.
- ARCH-O3 / SEC-N1 (optional code): you MAY reuse _PIN_BASH for the phase's own bash argv
  entries in overseer_second_review.py (review_worktree, --cleanup, the runner launch). If you
  do, test it; if not, say so in your report (the worker records the residual).
- CR-S1: D5 item 3 reads codex-pin.json with a path-taking helper shared with _read_pin_conf
  (one O_RDONLY|O_NOFOLLOW|O_NONBLOCK + fstat S_ISREG + <=4096 + strict ASCII reader).

CONTINGENCY / FILE BUDGET (hard limit 15 files in the PR, including the prompt artifact and one
TD doc edit the worker adds separately — so YOU have at most 13 files):
- Before coding, grep tests/ for fixtures that copy vendor_invoke.sh or scripts/oversight/lib
  into a fake root; each such site now needs a conf fixture or HOS_CODEX_* (worker mode). Prefer
  fixing them in a shared helper/conftest already used, and count every file you touch.
- Drop optional row 10 (ADR note). If tests/framework/install_refs/** must be regenerated for the
  consumer ship-set, do it via regen_all.sh and count it.
- If the total would exceed 13, STOP before writing and report the exact list — do not trim
  tests or obligations to fit.

CONVENTIONS: read the existing tests (tests/oversight/test_vendor_invoke_codex_pin.py,
tests/automation/test_overseer_second_review.py) for fixture/stub conventions; every new test
names its catalogue ID in its docstring. Bash style per bootstrap/setup_clis.sh. Temp files via
mktemp/tmp_path, never hard-coded /tmp. Use scripts/oversight/.venv/bin/python for pytest.
Run the directly-affected test files plus tests/framework/test_codeowners_current.py,
test_regen_all.py and test_consumer_framework_files.py, and report pass/fail counts.

SELF-FLAG per AGENTS.md (RISK/CONFIDENCE/BLAST RADIUS) at the end, list every file changed, and
list any TD rule you could not implement as written (do not silently deviate — ask instead).
```

## Refinements

(Recorded below as review iterations occur.)

### Round R11 (bounce, 2026-12-20)

Human-proxy decision (PR #2711, 2026-12-20T06:03Z, #2654 ruling 3) authorizes exactly three fixes:
1. CWE-426: `write_authority_codex_pin` in `scripts/run_second_review.sh` calls `mktemp`, `mv` and
   `rm` by fixed absolute path (`/bin/...`), fail-closed `return 1` if not executable, so neither
   PATH nor a same-named shell function chooses them. Test: PATH stubs and shell functions are
   not called and the pin file is still written.
2. CWE-94: `_Ctx.run_bash` in `scripts/automation/lib/overseer_second_review.py` also drops every
   env key starting with `BASH_FUNC_`. Test pins the prefix rule (`XBASH_FUNC_`, `BASH_FUNCX` kept).
3. shellcheck SC1007: `scripts/oversight/lib/vendor_invoke.sh` uses `CDPATH='' builtin cd`.
Doc currency: TD-2631-S3 updated only where it describes the writer's tools, run_bash's env scrub
and the `CDPATH` idiom. Nothing else changed.

### Round R12 (restructure, 2026-12-20)

Human-proxy decision `2631 S3a B` (PR #2711, 2026-12-20T08:03Z, #2654 ruling 3, the #2119
split-not-chunk standing ruling). No code change in this round:
- The TD-2631-S3 edits (status, S3a-0 re-slice, D5 item 3 obligations, R10/R11 wording, including
  the R11 doc-currency edits above) moved out of this PR into a separate docs PR, byte-identical.
  This PR changes no file under `docs/`.
- Artifact drift fixed (evaluator item 7): the brief above put §3.1 rows 13-14
  (`protected_surfaces.txt`, `.github/CODEOWNERS`) in scope, but protecting
  `scripts/run_second_review.sh` trips two ratchet tests, so those rows and the two test updates
  were re-sliced to the S3a-0 protection PR (TD Contingency) and are not in this PR. The brief's
  rows 13-14 instruction is superseded by that re-slice. The header now lists
  `tests/framework/test_self_review_scripts_1828.py`, which the coder changed for the conf fixture
  (TD Contingency, CR-N6).
