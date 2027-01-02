# Prompt Artifact — #2653 S2a-2 design (TD-2542-S2a-2, ADR-2542 §10 bullet)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/TD-2542-S2a-2-reference-extractor.md`, `docs/v0.7.0/ADR-2542-consumer-install-completeness.md` (the §10 bullet "2027-01-01 (#2653, architect)") |
| **Description** | Technical design for slice S2a-2 of #2542: the pure reference extractor `_ir_core.py` for shell, Python and prose, the `dynamic:` and `withheld:` checks, the fixture catalogue, and one mutation test for each detection rule |
| **Date** | 2027-01-01 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (design for a protected check; docs only in this PR) |
| **Human review status** | ⬜ PR approval pending |

---

## Provenance

S2a-1 (the protected runner, the self-check and the loader) is on `main`. The combined S2a design at commit `6798c6ab2` held the rest of the slice as one half. That half was too large for one review, so the worker asked the architect for a further split.

A docs PR carries this design. The code comes later, in its own PR.

## Architect ruling (2027-01-01), summarized

- The split is approved with changes. S2a-2 is the pure extractor. S2a-3 is exec-position edges, the execution closure and the trusted install, designed in its own document.
- No S2a-3 code, field or policy key may be stubbed in S2a-2.
- R1: string code (`bash -c '…'`, `eval`, `trap`, `env -S`, `python -c`) is refused, not parsed again.
- R2: `-m` and `source` need no model of exec position.
- R3: a reference inside an operated `${…}` or an arithmetic body is drift.
- R4: a shell value is known only if nothing else in the file mentions its name in a binding position.
- R5: a bare `export NAME` or `readonly NAME` is not a binding. In this ruling it is the only move away from drift. Later rulings added three more (§10.8).
- R6: the P3-LOAD rule leaves S2a-2.
- S2b waits for S2a-2. S2c waits for S2a-3 and S2b.
- One ADR §10 bullet records the split. TD-2542-S2a-1 is not edited.

## Brief to `technical-design`, summarized

> Write a self-contained design that a coder can build S2a-2 from. Keep the combined design's section numbers. State each rule once, in final form, with no review history. Include the interfaces, the policy keys with exact values, the grammar rules, the detection-rule IDs, the catalogue rows, the mutation rows, the acceptance gates, the traceability, the hand-over and the known limits. The one rule is that any doubt is drift. Precedence between rules must be total. Record each outcome that differs from the combined design in one table, with its direction and authority. Mark any other looser need as an open question, and do not decide it. Choose how the set of sourced libraries reaches `scan_shell`. Check every row and every mutation against the rules. Edit nothing else in the ADR. The three files together add at most 115 KB.

## Notes for the reviewer

- The architect answered the three questions of the first draft: `unset` and the exact word `/dev/null` are looser rules (§10.8), and the third stays drift.
- Review round 1 (2027-01-01): the architect's texts, and the findings of a code review, of outside reviewers and of a blind implementation were applied. They add the rules T6 and DEVNULL and 29 catalogue rows.
- §18 lists the forms that the extractor does not see.
- Review round 2 (2027-01-01): the architect's two texts (T2 with plain text before the slash, and the looser row for `Path(a, b)`) and small exact edits were applied. They add 13 catalogue rows.
- Final text edits (2027-01-01): small exact wording changes from a second blind implementation, with `su` and `runuser` as shell names and four more catalogue rows.
- Last one-line fixes (2027-01-01): a call after a join on `__file__`, an `ansi` part in a P2B path, and the harness and `withheld` row wording. They add two catalogue rows: 321 rows, 51 rules, floors 478 (inner) and 582 (ci and slow).
