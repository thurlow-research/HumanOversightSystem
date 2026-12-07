# Prompt Artifact — change_classifier.py (#2454)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/change_classifier.py` (+ `tests/oversight/test_change_classifier.py`) |
| **Description** | #2454: `new-user-facing-state` no longer fires on `prompts/**` provenance artifacts or on test files |
| **Date** | 2026-12-05 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (application-code `.py`; module feeds oversight-evaluator Condition-10 gating) |
| **Human review status** | ⬜ Pending |

---

## Prompt

Prompt from the worker to the `coder` subagent. It is verbatim except that the boilerplate (branch name, no-git-write rules, self-flag request, trailer block) is summarized, and two literal code tokens are paraphrased in `<angle brackets>` so this artifact does not trip the auth/route signatures itself:

```
Problem (#2454): scripts/oversight/change_classifier.py detect_structural() raises the
`new-user-facing-state` ADDED_LINE_SIGNATURES signal on two kinds of file that cannot add
user-facing state, forcing a false oversight-evaluator Condition-10 ESCALATE (same class as
#2201/#2254/#2424). Real evidence from the #2393 range:
  prompts/scripts/oversight/suspension_manager.v2393.md:
    - If `main != wt` → new status `unverified` (`STATUS_UNVERIFIED = "unverified"`, exit
  tests/oversight/test_suspension_verified.py:
    assert sm._STATUS_EXIT[st["status"]] == 6

Required change (narrow; only this one signal):
1. Add a path-based exemption that applies ONLY to the `new-user-facing-state` signature
   (every other signature keeps scanning these paths). Exempt:
   a. prompt artifacts: `^prompts/` (repo-root anchored — a provenance record of a coder
      brief; the generated code it describes is in the same diff and scanned at its own path);
   b. test files: a `tests/` or `__tests__/` directory component anywhere in the path, or a
      basename matching `test_*.py`, `*_test.py`, or `*.test.(js|jsx|ts|tsx)` /
      `*.spec.(js|jsx|ts|tsx)`.
   Implement it as a named, compiled module-level regex plus a mapping in the style of
   INTERNAL_TOOLING / INTERNAL_TOOLING_EXEMPT (e.g. a dict signature-name -> path regex) and a
   short comment citing #2454 that explains why (provenance/test code cannot add user-facing
   state; the code under test / code generated is scanned at its own path). Do not change any
   signature regex. Keep the regexes linear (no nested unbounded quantifiers).
2. Do not touch the FRAMEWORK_TOOLING, INTERNAL_TOOLING, dependency-manifest, new-template,
   tier-floor or SPEC-121 doc logic.

Regression tests in tests/oversight/test_change_classifier.py (call detect_structural directly,
as the existing #2201/#2254 tests do):
- The two exact evidence lines above, at those exact paths -> no new-user-facing-state signal.
- The same STATUS_UNVERIFIED line in a genuine application path (e.g. app/models.py,
  src/state.py) -> still flagged (acceptance: real new user-facing state still flagged).
- Path-boundary probes: `app/contests/models.py`, `latest_results.py`, `attests/x.py`,
  `myprompts/x.md`, `docs/prompts/x.md` (not repo-root) -> still flagged; `pkg/tests/x.py`,
  `app/__tests__/a.ts`, `a/test_b.py`, `a/b_test.py`, `a/c.test.ts`, `a/c.spec.jsx` -> exempt.
- Signal scoping: a <Django login-decorator> (auth) or <Django route-registration call> (route) line in a tests/ or
  prompts/ file still raises its own signal — only new-user-facing-state is exempt.
Avoid literal state tokens in test SOURCE lines where they are not needed; build probe strings
so the test file itself reads clearly.
Run: scripts/oversight/.venv/bin/python -m pytest tests/oversight/test_change_classifier.py -q
and black/ruff on both files.
```

## Constraints Specified

- Exempt only `new-user-facing-state`; every other compiled rule and every other signature is unchanged for these paths.
- `prompts/` is anchored at the repo root; test-path matching uses whole path components / basename shapes so `contests/`, `attests/`, `latest_*.py` stay in scope.
- No change to any signature regex.

## Refinement History

- v1: `NON_STATE_PATHS` regex + `PATH_EXEMPT_SIGNATURES` mapping, skip in `detect_structural`; regression tests. Replay: the fixed classifier reports zero structural signals on the #2393 range.
- v2 (follow-up to the coder): the scoping test's auth/route probe strings were split across concatenations, so no test source line contains a whole token and this branch's own diff raises no Condition-10 signal.
- v3 (risk-assessor should-fix): `^prompts/` exempted any file type, so a consumer's real `prompts/` Python package could hide a state enum. The alternative is narrowed to Markdown prompt artifacts (`^prompts/.*\.md$`), with tests showing `prompts/*.py` is still flagged. A test also pins the accepted residual: test-named files such as `app/tests/models.py` are exempt because they are not shipped surfaces.

Accepted residual: an agent could put a state enum in a test-named file and import it from production code. That file would raise no `new-user-facing-state` signal. Test-named files are not shipped surfaces, and the production module that imports the enum is scanned at its own path.

## Ruling B amendment (2026-12-05)

A cross-vendor reviewer raised CWE-693: an importable module such as `app/tests/models.py` holding a state enum, imported from production code, evaded the Condition-10 gate under the v3 rule. The human ruled option B on #2454. The test exemption now requires BOTH a `tests/` or `__tests__/` directory component AND a test-named basename (`test_*.py`, `*_test.py`, `*.test|spec.(js|jsx|ts|tsx)`) at any depth beneath it. The bare-directory and bare-basename alternatives are dropped; the `prompts/**/*.md` alternative is unchanged. Consequently `app/tests/models.py`, `tests/<placeholder>.py`, `pkg/tests/conftest.py`, `src/test_models.py` and `attests/test_<placeholder>.py` are flagged again.

Remaining accepted residual: a test-named file inside a tests directory (e.g. `tests/pkg/test_mod.py`) that production code imports stays exempt; the importing production module is scanned at its own path.

## Human Review Notes

<!-- After human review, record findings here:
     - Reviewed by: [initials or role]
     - Date reviewed:
     - Findings: [what was caught, what was confirmed correct]
-->
