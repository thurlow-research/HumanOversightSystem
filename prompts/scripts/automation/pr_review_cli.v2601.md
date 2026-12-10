# Prompt Artifact — pr_review_cli.py (#2601 split 2: AD-2d head binding, delta 10)

| Field | Value |
|---|---|
| **Generated file** | `scripts/automation/pr_review_cli.py`, `bootstrap/pr_review.sh` (header comment only), `tests/automation/test_pr_review_wrapper.py`, `tests/automation/test_pr_review_resolution.py`; the AD-2d call sites in `.claude/agents/overseer.md`, authored by the top-level worker session |
| **Description** | Every overseer `submit-verdict` that approves, or asks for approval, names the head it checked (`--expected-head`); the wrapper refuses before any write if the PR's head moved (`expected_head_mismatch`). AUTO_MERGE merges send the same head as the merge `sha` (ADR-2542 AD-2d; TD-2542-S1 deltas 10-10e) |
| **Date** | 2026-12-10 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (protected surfaces `bootstrap/**`, `.claude/agents/**`; changes overseer approval and merge governance) |
| **Human review status** | Pending — protected-surface CODEOWNERS approval at merge |

---

## Provenance

This is split 2 of 3 of the #2601 code (PR #2613 was bounced at 197 KB, over the 180 KB second-review ceiling; ScottThurlow's standing #2119 ruling: split, never chunk). Split 1 (docs, #2617) is merged. Split 3 (the not-installed fallback: `bin/hos-cron`, `cycle_log.py`, `overseer-cron-prompt.md`, CRON-SETUP, the `test_hos_cron*` files and `prompts/bin/hos-cron.v2542.md`) follows this PR.

The four code/test files are taken unchanged from the reviewed head `f7c38fded` (`git checkout f7c38fded -- <files>`); none of them changed on `main` since. Their generating prompt is recorded in `prompts/bin/hos-cron.v2542.md` §"Delta 10" on that head, reproduced here:

```
coder: Implement exactly TD §4.4 items 1-7 — scripts/automation/pr_review_cli.py:
`--expected-head` argparse validator (re.fullmatch [0-9a-f]{40}, exit 2); D-0b pre-network
check (exit 2 when --event approve or --expected-action APPROVE lacks --expected-head); H-0
check right after _resolve_preamble/_verdict_payload_base, before D-1 and every other
gate/skip/write, exit 3 refusal_reason expected_head_mismatch with commit_id and
expected_head in the payload; no second head read; read args.expected_head directly;
module docstring sentence. bootstrap/pr_review.sh: header comment only. Fix existing tests
(test_pr_review_wrapper.py helper + APPROVE argv, test_pr_review_resolution.py
_make_submit_args, the NI mg_tier needle) without adding files (15-file cap).

unit-test: Write EH-01..EH-08 (TD §8.3) and NI-10c (§8.1); mutate D-0b, H-0 and the
validator and confirm each mutant is killed; revert all mutants.
```

Later test-only additions on that head: delta 10e test fixes (valid 40-hex heads in direct `_cmd_submit_verdict` calls, bounds-checked flag reader, EH-01 non-approving mismatch cases) and EH-09 (`test_eh_09_h0_precedes_every_disposition_and_approval_gate_after_it`, killing the H-0-after-D-1 mutant).

## overseer.md hand split (top-level worker session, 2026-12-10)

`overseer.md`'s diff at `f7c38fded` mixes AD-2d (this split) with AD-2/2a-2c (split 3). The worker built this split's copy from `main` mechanically: take every AD-2d hunk from `f7c38fded`, and leave every `reason=not-installed` hunk for split 3. Concretely:

- Taken verbatim: the `hold` bullet's "Post it without `--expected-head` (step 6 preamble)"; `--expected-head <head_sha>` at every full `submit-verdict` invocation (DIRTY, AUTO_MERGE, both HUMAN_REQUIRED, PROPOSE_ONLY, 6b re-approve, tools table, § Posting verdicts block); the 10b exit-3 exception sentences; the 10c merge `sha` and 409 rule (AUTO_MERGE, 6b step 4, § Merge); the preamble's mismatch and override sentences.
- Edited to drop split-3 references: preamble sentence 1 names the head as "the OSR line's `head`" (the not-installed `<H>` clause is split 3's); the omit-`--expected-head` exception names only the `hold` verdict (split 3 adds the not-installed MEDIUM-or-above verdict); the not-installed fallback sentences in the AUTO_MERGE and HUMAN_REQUIRED (other reasons) bullets are removed.
- Left for split 3: the `reason=not-installed` bullet and its sub-bullets, the not-installed exceptions in "Only `approve`…", "Never ask for approval…" and the G1c paragraph, and the step 6 / halt-on-failure not-installed fallback lines.

**Main stays working if this merges alone:** no `reason=not-installed` OSR line exists until split 3 lands, so nothing in this copy refers to one. The wrapper's new `--expected-head` requirement applies to every approving verdict, and every such call site in `overseer.md` now passes it. `bootstrap/overseer-cron-prompt.md` on `main` names `submit-verdict` only through `overseer.md`; it gains no invocation in this split.
