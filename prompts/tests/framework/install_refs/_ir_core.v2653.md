# Prompt Artifact — tests/framework/install_refs/_ir_core.py (#2653 S2a-2: reference extractor)

| Field | Value |
|---|---|
| **Generated file** | `tests/framework/install_refs/_ir_core.py` |
| **Description** | #2653 slice S2a-2 of #2542: the pure reference extractor for shell, Python and agent prose, with the `dynamic:` and `withheld:` checks and `run_case`, as designed in `docs/v0.7.0/TD-2542-S2a-2-reference-extractor.md`, plus the architect ruling on #2777 (drift `module-ambiguous`, taint through function returns and lambdas, the six coder notes). |
| **Date** | 2027-01-02 |
| **Model** | claude-sonnet-5-6 (code written by the `coder` agent in a claude-opus-5-6 session) |
| **Risk level** | HIGH (protected surface: `tests/framework/install_refs/**`; decides what the completeness check can see) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2653 slice S2a-2. Another coder works in the same tree at the same time on _ir_exec.py,
check_install_refs.py, install_refs.ini and catalogue.toml. You own exactly two files:
tests/framework/install_refs/_ir_core.py (new) and this prompt artifact. Do not touch any other
file. Do not commit, stash, check out or reset.

READ FIRST: docs/v0.7.0/TD-2542-S2a-2-reference-extractor.md sections 3, 5.2, 8 (all), 10.1,
10.8, 11.1, 11.4 and 18 (binding). .claudetmp/2653s2a2/architect-ruling-code-1.md (binding; it
overrides section 8.3.2 step 1 and fills in 8.3.3: drift module-ambiguous, rows PY-76, PY-76b,
PY-77, PY-78, and the six coder notes of #2777: Python bytes constants and __init__.py text are
decoded UTF-8 with surrogateescape; in raw T2 "a one-character parameter" means one with `$` in
front; in `bash -co pipefail "$c"` pipefail is an option value; repo_root_config_forms pairs are
lists [file, text]; calls to functions returning a tainted value are tainted by name and by
attribute; in "unparsable region" T4 means raw T4).
tests/framework/install_refs/_ir_exec.py: AnchorTree, the _RULES / # IR-RULE: / IR_MUTANT /
# IR-SENTINEL-HOOK conventions, and the self-check. The new file must pass it with no new
exemption. Match its code style.

STARTING POINT: two independent prototypes agree on all 321 design rows
(.claudetmp/2653s2a2/proto/ and proto-blind/core.py). Use them as references for behaviour, but
write clean production code. Where they and the design disagree, the design wins.

INTERFACE: exactly section 8.1, including run_case(case, fixture, tree_factory, glob_to_regex).

CONSTRAINTS: all 51 rule IDs of section 8.8, one line each, with the "when an ID is off"
semantics. No regex or loop with quadratic or exponential blow-up on a hostile file; a deeply
nested input must give unparsable drift or raise loudly, never drop content silently. No silent
drop. No assert for control flow, no bare `except Exception`.

VERIFY: every row of proto/rows.py plus the withheld rows and PY-76..78 through run_case, the
complete result compared with the prototype and the design table; each of the 51 rules off,
compared with section 11.4; every real .sh, bin/* and .py file scanned with both, each
difference explained; flake8, mypy and bandit as the gates run them.

Self-flag per AGENTS.md (RISK: HIGH).
```

## Iterations

Recorded in the sign-off register for step 2653 S2a-2.

## Architect rulings used as inputs

1. The ruling on #2777 point 1 and its notes: a new drift for an ambiguous module
   (`module-ambiguous`), rows PY-76, PY-76b, PY-77 and PY-78, and the six coder notes.
2. The ruling on the eight points the code raised beyond the design text. One code change:
   `_PythonFile.flatten` collects the keywords of every join that is a call, and the receiver
   only for `join`, so a second path in a `joinpath` keyword is no longer dropped. Points 2 to 4
   and 6 to 8 are accepted as built. Point 5 (sorted nodes) is already in section 8.1. Rows
   PY-79 to PY-82 and SH-108 pin points 1, 2, 3, 6 and 7, which raises each floor by 5
   (487 inner, 591 ci and slow). The limits of point 4 go into section 18 at the next design edit.
3. The third ruling, on the first review round of the code: shell rules S1 to S11, Python rules
   P1 to P5 and 24 catalogue rows, all drift-only differences from the design. The 66 unit-test
   rows from the same round were added with them.
4. The fix batch after the second review round: shell items A1 to A6, Python items B1 to B7 and
   24 catalogue rows (19 unit-test rows, SH-257 to SH-259, PY-242, PY-243), which raises each floor
   by 24 (604 inner, 708 ci and slow). A1 removes one drift (`V="$x" foo -c "$c"`), A2 (`{"a,b"}`)
   and A5 follow bash; the rest are drift-only.
5. The fix batch after the third review round: four drift-only fixes (quoted expansions in a brace
   list, T2 through a brace list, joined and `bytes` directory names) and rows SH-260 to SH-262 and
   PY-244, which raises each floor by 4 (608 inner, 712 ci and slow).

6. The fourth ruling: container and subscript taint, brace lists with `$[` or `${...}`, `wait -np`,
   `getopts --`, arithmetic, `.parents[k]`. Rows SH-263 to SH-266, PY-245 (613 inner, 717 ci, slow).

The coder's own drift-only extensions, not named by a ruling: S2 and S3 also cover command words
with an expansion; S5 covers `wait -p`; rows SH-235 and SH-236 pin these. In this batch: a
redirection target also counts when any literal word of the command names `.`, `source`, a shell
or Python; a `-vNAME[...]` word is not read as a bracket glob, so SH-119 and SH-236 keep their
results.
