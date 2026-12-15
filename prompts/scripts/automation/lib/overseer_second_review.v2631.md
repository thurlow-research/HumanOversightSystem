# Prompt Artifact — scripts/automation/lib/overseer_second_review.py (#2631 S2: bind second-review records to the Codex model pin)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/lib/overseer_second_review.py` (record fields, pin resolver, reuse binding), `scripts/oversight/lib/vendor_invoke.sh` (`_vendor_invoke_resolve_codex_pin`, public `vendor_invoke_codex_pin`; only the two `local cfg_*=` lines of the codex launch branch change), `scripts/run_second_review.sh` (D2a: under `--authority`, save/restore `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT` around sourcing `config.sh`), tests under `tests/automation/` and `tests/oversight/` |
| **Description** | #2631 slice S2 = item 1 (Codex medium, CWE-863): cached overseer second-review approvals are keyed only on `(repo, pr, head_sha, base_sha, vendorset)`, so a `final approve` record produced before the #2616 pin, or under a weaker `HOS_CODEX_MODEL`/`HOS_CODEX_EFFORT`, still satisfies the authority gate. Design: `docs/v0.7.0/TD-2631-S2-approval-model-binding.md` (architect APPROVED WITH CHANGES, AR1-AR6) and the 2026-12-14 amendment in `docs/v0.7.0/ADR-2357-overseer-second-review.md`. Out of scope: #2631 items 5, 8, 20, 26-32. |
| **Date** | 2026-12-14 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (overseer merge-authority gate; codex launch path) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2631 slice S2 (item 1 only). Branch worker-2631-approval-model-binding-s2-261214080501-798845
is checked out, cut from origin/main 6c95caabe. Do not switch branches, stash, reset, or check out
other refs; for an old copy of a file use `git show <rev>:<path> > /tmp/claude/<name>`.

The design is binding and complete:
- docs/v0.7.0/TD-2631-S2-approval-model-binding.md (read all of it, including §7 architect rulings
  AR1-AR6; the *(AR n)* inline marks override the draft text they sit next to).
- docs/v0.7.0/ADR-2357-overseer-second-review.md, section "Amendment (#2631 S2, architect 2026-12-14)".

Implement exactly the TD's §3 "Files to change" and §4 "Tests" (A1-A14, B1-B7, C1), and nothing on
the §3 "Must NOT change" list. In particular (AR1): in the `codex)` launch branch of
scripts/oversight/lib/vendor_invoke.sh change ONLY the two `local cfg_model=` / `local cfg_effort=`
lines to use the shared resolver; the validator call, refusal text, model_config_invalid and argv
stay byte-identical. Never print, log or write a model/effort value that failed validation. In
run_second_review.sh change only the D2a save/restore, and its notice must not include the values.

If the TD is ambiguous or wrong against the code, STOP and report the question rather than guessing.

Conventions: Python is black-formatted (line length per pyproject); bash follows
bootstrap/setup_clis.sh conventions and must stay nocasematch-safe (reuse the existing save/restore
pattern). Temp files via tempfile/mktemp only. Run the touched test files with
scripts/oversight/.venv/bin/python -m pytest <files> -q and make them pass; then run
bash scripts/oversight/run_gates.sh scoped to your changed files if it supports that, and fix any
finding. If SCRIPTS-INDEX.md / CODEOWNERS need regeneration, run scripts/framework/regen_all.sh.

Commit (one commit, `git add` only the files you changed) with a message starting
`fix(#2631): bind second-review records to the Codex model pin (S2)` and this exact trailer block
as ONE contiguous block at the end (no blank lines inside it):

Prompt-Artifact: prompts/scripts/automation/lib/overseer_second_review.v2631.md
AI-Model: claude-opus-5-5
AI-Risk: HIGH
Supervised-by: ScottThurlow
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

End with your self-flag (RISK / CONFIDENCE / BLAST RADIUS per AGENTS.md), the commit SHA, the files
changed, and the test command output summary.
```

## Iterations

Recorded in the sign-off register `.claudetmp/signoffs/step2631-S2-register.md`.

## Round 2 prompt (second-review findings F1/F2, TD-2631-S2 D7, architect AR7-AR9)

```
Issue #2631 slice S2, coder round 2. Branch worker-2631-approval-model-binding-s2-261214080501-798845
at e86e3dd03 is checked out. No git stash/checkout/reset; old copies via `git show <rev>:<path>`.

The full-range second review (.claudetmp/second-review/step2631-S2-20261214T091716.md) raised
F1 (codex CWE-863: approval_gate derives its tier floor from pin-bound records, so a stale-pin HIGH
record drops out of the floor) and F2 (agy: _write_record writes codex_* on hold records).
The fix is designed in docs/v0.7.0/TD-2631-S2-approval-model-binding.md section D7 (D7.1-D7.7) and
section 8 (architect AR7-AR9, binding; they override the iteration-2 draft text), plus the updated
ADR-2357 amendment. Implement exactly D7 as corrected by AR7-AR9 and its tests (G1-G3, P1-P4, U1, W1),
and nothing else. In particular AR7: every unbound read goes through the single private helper
_record_floor_tiers, which returns only (vendorset, tier) pairs and never a record; the gate's bound
`found` code stays as it is.

If the TD is ambiguous or wrong against the code, STOP and report. Run the touched test files with
scripts/oversight/.venv/bin/python -m pytest <files> -q, run black on touched Python files, then
bash scripts/oversight/run_gates.sh <changed files> and fix any finding.

Commit once (git add only your files), message starting
`fix(#2631): tier floor ignores the codex pin; hold records keep null codex fields (S2 D7)`
with the same single contiguous trailer block as round 1 (Prompt-Artifact: this file, AI-Model:
claude-opus-5-5, AI-Risk: HIGH, Supervised-by: ScottThurlow, Co-Authored-By line).
Return self-flag, SHA, files, test summary.
```

## Round 3 prompt (final second-review findings H1/M1/L1/L2, TD-2631-S2 D8, architect AR10-AR12)

```
Issue #2631 slice S2, coder round 3. Branch worker-2631-approval-model-binding-s2-261214080501-798845
is checked out. No git stash/checkout/reset; old copies via `git show <rev>:<path>`.

The final second review (.claudetmp/second-review/step2631-S2-20261214T095022.md) raised H1 (agy HIGH:
_count_pending_locked's vendorset-None collision check is pin-bound, so a stale-pin final is overwritten
by a tierless pending-stuck hold and drops out of the floor), M1 and L1 (test gaps in U1 and W1) and
L2 (pin resolver spawned under head_lock). Implement exactly TD-2631-S2 section D8 as corrected by
section 9 (architect AR10-AR12, binding; they override the D8 draft text): _tiered_record_exists
(bool-only, pin-independent) replacing the collision read; pin priming before the lock per D8.2/AR12;
and the D8.5 tests (H1a-H1d, P3/A11 extensions, L2a-L2c, U1(e), W1(b)). Nothing else.

If the TD is ambiguous or wrong against the code, STOP and report. Run the touched tests, black, and
run_gates.sh on the changed files. Commit once (git add only your files), message starting
`fix(#2631): pending-stuck hold never erases a tiered record; prime the pin before the lock (S2 D8)`
with the same contiguous trailer block as rounds 1-2. Return self-flag, SHA, files, test summary.
```

## S2 code-PR obligations (2026-12-15)

Prompt intent: implement the code and test obligations of TD-2631-S2 D9 (D9.1-D9.6), the D2a
restore verification rule and the architect's AR13 and AR14, on the existing S2 branch. No scope
beyond the TD.

- D2a (`scripts/run_second_review.sh`): the save and restore become named functions. Attributes are
  read from the `declare -p` token inside an `if`, through one helper. A readonly, nameref, integer
  or other attribute (anything but `-x` or `--`) is refused before any assignment. Each restore
  command is guarded, a verify step re-reads set state, value and attribute token, and every failure
  goes to `authority_fail review-inconsistent`. No `|| true` and no `|| :`.
- D2/D9.2/D9.3 (`overseer_second_review.py`): unanchored `fullmatch` patterns, and the resolver
  runs through `Popen` in a new session and kills the process group on timeout.
- D9.4/AR14: `codex_pin` and `codex_pin_value` appended to the G1c diag, built only from a validated pin.
- D9.5: `find_records` resolves lazily through `load_record`, at most once per call.
- Tests: C1(d)-(i), R1-R4, G4(a-f), Z1(a-g), the D9.6 items, B3/B4 stderr assertions.
