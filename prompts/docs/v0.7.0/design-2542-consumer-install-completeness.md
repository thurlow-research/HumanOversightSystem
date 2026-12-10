# Prompt Artifact — #2542 design records (REQUIREMENTS, ADR, TD-S1)

| Field | Value |
|---|---|
| **Generated file** | `docs/v0.7.0/REQUIREMENTS-2542-consumer-install-completeness.md`, `docs/v0.7.0/ADR-2542-consumer-install-completeness.md`, `docs/v0.7.0/TD-2542-S1-osr-not-installed.md` |
| **Description** | Design records for #2542 (consumer install completeness), split out of PR #2587 (then amended for second-review findings) into their own docs PR under the standing v0.7.0 ruling on #2119 (design docs go in their own PR ahead of the code) |
| **Date** | 2026-12-08 |
| **Model** | claude-opus-5-5 |
| **Risk level** | HIGH (diff_size tier floor: over 400 changed lines; no code changes) |
| **Human review status** | ✅ Human ruled C on #2542 (ScottThurlow, 2026-12-08 18:35Z): split; this PR carries REQ + ADR AD-1/AD-2/AD-6 S1 + TD-S1. ⬜ PR approval pending. ESC-1 moved to #2593 with AD-3..AD-5 |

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

## Second-review amendments (same PR, second commit)

The HIGH-tier cross-vendor second review of the copied docs (codex approved; agy
request_changes) found five spec defects. The worker verified each against the
text. The three docs are therefore no longer identical to `21b4a1b35`. Two agents
amended them, each editing only its own file:

- `architect`, ADR-2542 §5 AD-4: the extractor regex ended on `[A-Za-z0-9_]`,
  so its discard rule for directory, glob and template tokens could never fire.
  Brief (summarised): amend AD-4 so the discard is reachable; pick one approach
  and state it precisely; record it as a dated amendment. Outcome: capture the
  whole token, normalise it, then classify it (discard, keep or pattern drift).
  The new §10 "Amendments" records this and the rejected lookahead option.
- `technical-design`, TD-2542-S1: four findings.
  - §4.1/§4.2 were not synced with §10 delta 2 (the `head=-` carve-outs).
  - §2 `<GEN>` did not reject a bare `event` token.
  - §2 step 3 did not chain `cd` with `&&`.
  - §3.3's `count` regex admitted octal leading zeros.

  Brief (summarised): fix each in the normative sections and tests, recorded as
  §10 "Post-approval delta 3". A follow-up brief corrected delta 3's
  affected-sign-offs sentence. The S1 code at `21b4a1b35` predates delta 3, so
  the re-adopted S1 code PR must bring the code into line with it.

The architect then re-reviewed the amended TD.

Round 2 of the second review, at `2b1200d04`, raised three further findings
(agy, MEDIUM/LOW, verified by the worker). They were fixed in a third commit:

- `architect`, AD-4 stage 1: an optional leading `./` is now matched outside
  the token.
- `architect`, AD-4 stage 2(b): a closing Markdown emphasis run is stripped only
  when the emphasis is balanced. Any other trailing `*` is pattern drift or a
  glob discard. Recorded as the second §10 bullet.
- `technical-design`, TD §3.3: the prior `first_seen`/`count` are kept only as a
  pair. Recorded as delta 3a.

Round 3 came from the overseer's bounce of PR #2588 at `80b64c11e`. It raised
three findings, which the worker verified. They were fixed on a fresh
re-entry branch cut from main, with the three earlier commits cherry-picked:

- `architect`, AD-3/AD-4 (agy, MEDIUM): the closure roots were limited to
  `framework_consumer_files.txt`. The declared ship set is now defined once in
  §4 (list, `scripts/oversight/` rsync, hard-coded installer copies, agents
  with PROJECT stripped, generated files), and AD-3 and AD-4 both use it.
- `architect`, AD-4 stage 3 (agy, LOW): `classify` is now one ordered function.
  Extensionless tokens are kept only under `bin/`, otherwise they are pattern
  drift. Stage 2(b) runs the whole function on the candidate. 11 cases are
  pinned.
- `architect`, AD-5/ESC-1 (codex, HIGH, CWE-284): option B left
  `lib/github.py` and the rest of the executed closure unprotected. The
  finding was accepted. The recommendation is now A', with the measured
  PR-volume cost, and S2 gains a closure-protection test. ESC-1 stays a
  human decision.
- `technical-design`, TD §4.2 Edit 2 (agy, MEDIUM): the cron-prompt text now
  checks `verdict=skipped-held` first, matching §4.1 and AD-2a. Recorded as
  delta 4 with new NI-10 needles.
- The missing reliability-reviewer sign-off (REVIEW_CHAIN) was run in the same
  cycle.

Round 4 came from the full-range second review at `97e4867d7`. agy returned
three new findings and codex approved. The worker verified all three, and the
architect fixed them:

- AD-5 (HIGH): the closure now includes each parent package's `__init__.py`
  path, whether or not the file exists (`scripts/oversight/__init__.py` and
  `scripts/oversight/lib/__init__.py` do not), so a PR cannot inject one.
- AD-3 (MEDIUM): the exhaustive partition has a fourth bucket for
  installer-generated templates (the two cron prompts).
- AD-3/AD-5 (LOW): one shared edge set, which now includes Python
  subprocess and by-path script edges.

Round 5 came from the overseer bounce of #2591 (bounce 2 of 2), from the agy
second review at `090b30cc4`. The bounced docs were cherry-picked onto a fresh
branch from main, and the worker verified each finding against the tree:

- `architect`, AD-3/AD-4 (agy, MEDIUM): `$REPO_ROOT/` and `${REPO_ROOT}/` shell
  path edges (`bin/hos-cron:526`, `:551`) were dropped by the AD-4 lookbehind.
  They now resolve to repo-relative paths. Any other `$NAME/` path is pattern
  drift unless a protected `dynamic:` allowlist entry clears it.
- `architect`, AD-3 (agy, MEDIUM): relative imports resolve against the
  importing package. A direct package import yields that package's own
  `__init__.py` node. The `parents[N]` by-path load in `pr_readiness.py:161` is
  now an edge.
- `architect`, AD-5: the A' set is `scripts/automation/**` plus the closure
  of all its roots. The count is a lower bound for S2 to pin. This resolves the
  items filed as #2590 in the ADR.
- `technical-design`, TD §4.1(c) (agy, MEDIUM): `<H>` is the full 40-hex head
  SHA. The raise check fails on any `pr<N>-*-raise.json`, on any head. Recorded
  as delta 5, with new NI-10 needles.

Round 6 came from the full-range second review at `c99f86d08`. agy raised one
MEDIUM finding and codex approved. Braced `${SCRIPT_DIR}/` and non-`lib/`
`$_HOS_CRON_DIR/` forms (`bin/hos-cron:3104`,
`scripts/framework/setup_branch_protection.sh:47`) were dropped silently. The
`architect` closed it as a class: braced and unbraced forms are the same for
every name; any path after a script-dir or repo-root variable resolves
(normpath); every other name is drift unless a protected per-file variable
entry clears it.

Round 7 came from the code-reviewer (MUST_FIX, `bin/hos-cron:408`
`$(cd "$_HOS_CRON_DIR" && pwd -P)/lib/...` dropped) and agy at `6cf8c12a0`
(suffix truncated before normpath; parameter-expansion operators). codex
approved. Enumerating shell forms did not converge, so the `architect` made
the code scan default-deny: every code-dir segment or expansion-before-`/`
occurrence must be consumed by a positive rule (literal path, root plus fully
literal suffix incl. the `cd && pwd` wrapper, Python edge, protected
allowlist entry), or it is pattern drift.

Round 8 came from codex (HIGH, CWE-284: the closure extractor and test were
unprotected), agy (P2b no-node gaps) and the code-reviewer (quote-closed
expansion, heredoc comments, scale) at `a9c255578`. The `architect` stated a
normative default-deny invariant (any doubt is drift), tightened P2b, and moved
the tokenizer grammar, fixture catalogue and drift-count measurement into the
S2 TD. It protected `tests/framework/install_refs/**` behind a protected
isolated runner, folded into ESC-1. This was the architect's fifth round;
a further AD-3..AD-5 defect escalates to the human.

Round 9 (re-entry after closing #2591, human ruling C on #2542, 2026-12-08).
The full-range second review at `d7249ccff` raised three more AD-3..AD-5
findings (codex HIGH CWE-427, agy MEDIUM x2). The worker escalated A/B/C and
ScottThurlow chose C: split. The worker filed S2 design chain #2593 (carrying
the three findings, the two carried code-reviewer SHOULD_FIX items, #2590,
and the #1276 ESC-1 relay) and dispatched:

- `architect` (brief summarised): implement ruling C on the ADR only. Replace
  §4-§6 (AD-3..AD-5) with one withdrawal section pointing at #2593 and at
  `d7249ccff` as non-binding history; keep §1 facts, AD-1, AD-2, §7, the §8 S1
  scope table and §9 unchanged; delete round 1-8 amendments (all AD-3..AD-5
  only) and add one round-9 amendment; verify S1 does not depend on AD-3..AD-5
  against TD-2542-S1. Result: APPROVED, 403 → 90 lines.
- `pm-agent` (brief summarised): status line, §4 slicing note and §6 ESC-1
  carry-forward only; REQ-1..6 and acceptance criteria unchanged. Result:
  APPROVED.

Fresh full-range reviews of the adopted commits followed:

- `code-reviewer`: APPROVED, with 5 NITs.
- `security-reviewer`: APPROVED, with 2 SHOULD_FIX items. The LOW branch requires a default-branch base and a 40-hex `<B>`, and a LOW verdict must quote the classifier, trailer and raise outputs.
- `reliability-reviewer`: APPROVED, with 2 SHOULD_FIX items. The state-record `rm -f` was not set-e-safe, and a failed write left `.tmp` behind.

The worker then dispatched:

- `technical-design` (brief summarised): fold the four SHOULD_FIX items into TD-2542-S1 as post-approval delta 6, with narrowing and hardening only, and add §8 needles and cases. It also found and closed a GNU `mv`-into-directory silent success, using a `-d` guard.
- `architect`: ratified delta 6 (APPROVED; consistent with AD-1 layer 2 and AD-2b).
- `security-reviewer` and `reliability-reviewer`: delta re-check APPROVED.

Round 10 (#2601 split, human ruling C on #2601, 2026-12-10).
PR #2606 (#2542 S1 code) was bounced twice. The worker fixed the second
bounce (overseer codex finding `25bf3453f64e-F1`, CWE-367) on local branch
`worker-2601-s1-osr-expected-head-261209215001-3867460` at `ef547197c`. That
fix carried TD-2542-S1 post-approval deltas 7, 8 and 10-10e (9 is reserved
for #2602) and ADR-2542 AD-2d plus two §10 amendments, all reviewed there
(technical-design authored, architect ratified; code-reviewer, security,
reliability, ops, unit-test and architecture APPROVED at `ef547197c`). The
worker escalated A/B/C on #2601 and ScottThurlow chose C: "split into docs
PR and code PR". This docs PR takes the two design files verbatim from
`ef547197c` (`git checkout ef547197c -- <ADR> <TD>`, no edits). The S1 code
and its tests, the overseer text, the cron prompt and CRON-SETUP follow in a
separate code PR after this one. Follow-ups #2607 (G1d), #2608 and #2609 are
cited by the deltas and stay open.
