# Prompt Artifact — #2542 design records (REQUIREMENTS, ADR, TD-S1)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/REQUIREMENTS-2542-consumer-install-completeness.md`, `docs/v0.7.0/ADR-2542-consumer-install-completeness.md`, `docs/v0.7.0/TD-2542-S1-osr-not-installed.md` |
| **Description** | Design records for #2542 (consumer install completeness), split verbatim out of PR #2587 into their own docs PR under the standing v0.7.0 ruling on #2119 (design docs go in their own PR ahead of the code) |
| **Date** | 2026-12-08 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (diff_size tier floor: 424 changed lines > 400; no code changes) |
| **Human review status** | ⬜ Pending; ADR ESC-1 (whether to protect `scripts/automation/**` on consumers) needs a human ruling before S2 merges |

---

## Provenance

An earlier autonomous worker cycle on 2026-12-08 wrote all three documents and
committed them as `d71e151fe` on branch
`worker-2542-install-completeness-261208080501-1512213`. It dispatched:

- `pm-agent`: wrote the requirements (REQ-1..6, slicing S1-S4).
- `architect`: wrote the ADR (AD-1..4; section 9 rulings AD-2a..2c on the
  LOW-tier path; ESC-1 left open for S2). It approved the S1 TD, and later
  ratified post-sign-off deltas at head `21b4a1b35`.
- `technical-design`: wrote TD-2542-S1 (osr-not-installed, no silent skip).

That cycle did not capture the exact subagent prompts as separate artifacts.
The S1 coder brief is `prompts/bin/hos-cron.v2542.md`, which ships with the S1
code PR.

## This PR

On 2026-12-08, the human-proxy bounced PR #2587. Its required change 1 was to
open a design-docs PR first, containing only these three files.

The worker (top-level session) did not dispatch any authoring agent for this
PR. It made a byte-for-byte copy of the three files from `21b4a1b35`:

```
git checkout worker-2542-install-completeness-261208080501-1512213 -- \
  docs/v0.7.0/REQUIREMENTS-2542-consumer-install-completeness.md \
  docs/v0.7.0/ADR-2542-consumer-install-completeness.md \
  docs/v0.7.0/TD-2542-S1-osr-not-installed.md
```

The S1 code (`bin/hos-cron`, `overseer.md`, `overseer-cron-prompt.md`,
`cycle_log.py`, `docs/CRON-SETUP.md`, the tests and `prompts/bin/hos-cron.v2542.md`)
will be rebuilt in a separate PR after this one merges.
