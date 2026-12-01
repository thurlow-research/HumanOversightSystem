# Prompt Artifact — chunk_logic.py + lib/chunked_review.sh (v2014, slice S1a)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/chunk_logic.py`, `scripts/oversight/lib/chunked_review.sh`, `tests/oversight/test_chunk_logic.py`, `tests/oversight/test_chunked_review_lib.py` |
| **Description** | #2014 slice S1a: the shared chunking primitive for oversized cross-vendor review input. It plans byte-bounded chunks with a coverage proof, records per-chunk results, and verifies the run fail-closed. A bash lib runs each chunk through the vendor with the #1718 consumption check. No caller is wired, so behaviour is unchanged on merge. |
| **Design** | `docs/v0.7.0/TECHNICAL-DESIGN-2014-chunked-vendor-review.md` §4, §6, §7, §8.3 (lib function), §10 S1a, §13 AR-1..AR-14 |
| **Date** | 2026-11-28 |
| **Model** | claude-opus-5-5 (orchestrating worker and `coder` subagent) |
| **Risk level** | HIGH (TD §10 S1a: new fail-closed decision logic that two gates will depend on) |
| **Human review status** | ⬜ Pending |

---

## Prompt

Worker → `coder` subagent brief:

```
Implement GitHub issue #2014 slice S1a in the HOS repo (cwd = the Worker clone root;
branch worker-2014-s1a-chunk-primitive-261128023501-720241 is already checked out — do NOT
switch branches, stash, reset, or check out other refs; use `git show <rev>:<path>` to read
old copies).

## Authority
The technical design is docs/v0.7.0/TECHNICAL-DESIGN-2014-chunked-vendor-review.md,
architect-APPROVED WITH CONDITIONS for S1a (§13). Read the WHOLE TD first. The binding
parts for S1a are §4 (chunk_logic.py contract: plan / byte budget / packing / preamble /
manifest / record-result / verify-run), §6 (aggregation, coverage gate D6, the #1718
consumption check on every chunk, recorded fields), §7 (caps, env cap rules, timeouts),
§8.3's description of the lib function that takes over run_second_review.sh's
salvage → single retry → consumption body (S1a ADDS it to the lib; it does NOT edit
run_second_review.sh — that is S2), and every architect ruling AR-1..AR-14 in §13 that
touches the primitive or the lib (in particular AR-3, AR-4, AR-5, AR-7, AR-8, AR-9 and the
§13 constraint that S1a gets a test importing the three named dependencies). Where §13
amends §4–§8, §13 wins.

## Scope (TD §10 S1a — 7 files, no caller wired)
1. scripts/oversight/chunk_logic.py (new) — stdlib-only Python, deterministic.
2. scripts/oversight/lib/chunked_review.sh (new) — sourced bash lib. Reuse the existing
   scripts/oversight/lib/vendor_invoke.sh and the #1718 consumption helpers; do not
   reimplement them (search scripts/, bootstrap/, bin/, scripts/automation/lib/ first and
   say in your report what you reused). It owns the reinforce suffix and exports
   `chunked_review_reserve_bytes` (§8.3).
3. tests/oversight/test_chunk_logic.py (new) and
4. tests/oversight/test_chunked_review_lib.py (new) — hermetic. Implement EVERY test
   listed in TD §10 under "chunk_logic", "Added by the architect review", "verify-run" and
   "lib" (stub agy that logs stdin sizes; the #1718 truncating-stub fixture pattern). Tests
   use tmp_path / mktemp only, clean up after themselves (tests/conftest.py enforces zero
   leaked temp entries), and make no network calls.
5. DECISIONS.md — append one dated entry at the bottom (append-only file).
6. SCRIPTS-INDEX.md — regenerate with `bash scripts/framework/regen_all.sh`; never hand-edit.
7. The prompt artifact prompts/scripts/oversight/chunk_logic.v2014.md already exists — leave it.
Do NOT edit run_second_review.sh, validate_docs.sh, validate_spec_compliance.sh,
reverify_self.sh, or any .claude/agents/ file. Those are later slices.

## Conventions
- Follow CLAUDE.md shell rules and bootstrap/setup_clis.sh conventions for bash.
- Exit codes exactly as the TD defines them (e.g. 2 = malformed/marker error, 3 = unit or
  pair too large, 4 = chunk cap exceeded, verify-run 1 = coverage failure).
- Fail closed: any uncertainty about coverage is a failure, never a partial pass.
- Self-flag per AGENTS.md (RISK / CONFIDENCE / BLAST RADIUS) in your final report.

## Verification you must run before reporting
- scripts/oversight/.venv/bin/python -m pytest tests/oversight/test_chunk_logic.py tests/oversight/test_chunked_review_lib.py -q
- bash scripts/oversight/run_gates.sh --diff origin/main   (black/isort/shellcheck etc. must be clean)
- bash scripts/framework/regen_all.sh --check

## Commit
Commit on this branch (one or a few commits; total for the PR must stay ≤ 10). Every commit
message ends with ONE contiguous trailer block (no blank lines inside it):
Prompt-Artifact: prompts/scripts/oversight/chunk_logic.v2014.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Message prefix: `feat(#2014): ...` and say "Part of #2014" in the body — never a closing keyword.

Report: files changed, test count and result, gate result, what you reused, any TD
ambiguity you resolved (and how), and your self-flag.
```
