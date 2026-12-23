# Prompt Artifact — scripts/oversight/security_scan_logic.py (#2723)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/security_scan_logic.py`, `tests/oversight/test_security_scan_exemptions.py` |
| **Description** | Exempt wcmatch CVE-2026-141598 from the dependency audit until 2027-03-31, by ScottThurlow's ruling on #2723 (2026-12-23, option A) |
| **Date** | 2026-12-23 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (adds a suppression to a blocking security gate) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) dispatched the `coder` subagent with this brief:

```
Issue #2723. Branch worker-2723-wcmatch-exemption-261223023501-1853466 is checked out, cut
from origin/main 1f3372f8b. Do not switch branches or stash. Do not commit.

RULING: ScottThurlow, 2026-12-23T03:48:37Z, answered "A": exempt wcmatch CVE-2026-141598
from the dependency audit until 2027-03-31 (https://github.com/thurlow-research/HumanOversightSystem/issues/2723#issuecomment-7978389177).

EDIT EXACTLY TWO FILES.
1. scripts/oversight/security_scan_logic.py
   - Append one Exemption after the wcmatch CVE-2026-132276 record: package "wcmatch",
     advisory_id "CVE-2026-141598", fixed_in "13.0.0" (as pip-audit reports it), expires
     2027-03-31, tracking_issue 2120. Follow the existing record's comment and reason style.
     The reason must say: a pattern with three or more `**` separated by other text, matched
     against a long path, takes polynomial time; CPU exhaustion only; HOS never imports
     wcmatch; semgrep's one glob.globmatch call enables GLOBSTAR and wraps each rule path
     pattern as `**/<p>` and `**/<p>/**`, adding at most two `**`; HOS passes no
     --include/--exclude, and its rulesets (p/django, whose single path pattern is `*.html`
     per the #2425 analysis, not re-fetched, and the tracked JS ruleset, which has none) stay
     below three; wrapped matching measured at most 0.5 ms on 4 KB paths; p/django is remote,
     so a future pattern there is bounded by the 60 s scan timeout, which surfaces as an
     error, not a clean pass; semgrep 1.190.0 still pins wcmatch~=8.3, so no fixed combination
     is installable; tracked in #2120; premise enforced by tests PR9, PR9b and PR9c; human
     ruling #2723, 2026-12-23.
   - Add a matching dated bullet at the end of the module docstring's ruling list, with the
     ruling comment URL. Leave the older bullets unchanged.
2. tests/oversight/test_security_scan_exemptions.py
   - The roster pin r1: twelve records (rename the test to match).
   - A suppression test like s2i for 141598: suppressed at 8.5.2, kept at 13.0.0; alias
     GHSA-5fhc-4v76-7q52.
   - _PREMISE_132276's message must name both CVE-2026-132276 and CVE-2026-141598 (required
     by the ruling's recommendation). Rename the constant only if that stays mechanical.
   - Check whether PR9c would refuse a tracked ruleset pattern that reaches three `**` once
     wrapped. If a form slips through, add the smallest assertion that catches it; otherwise
     add a parametrized case to the _star_count test showing that a three-`**` pattern such
     as `**/src/**/test/**/*.py` counts above 1.
   - Update any other pinned count or name this changes. Do not weaken any test.

RUN: that test file, plus other tests naming security_scan_logic, in parallel; black, isort,
flake8 and mypy on both files; and scripts/oversight/gates/dependency_audit* on the real
environment, which must now pass. REPORT: files, results, and the AGENTS.md self-flag.
Write the report to .claudetmp/2723/coder-report.md.
```

## After review

The coder made two follow-up edits from review findings:

- The new record's reason text: how semgrep wraps patterns, the 2026-12-23 fetch of `p/django`, what a scan timeout really does, and the file-name gap tracked in #2728.
- PR9c now refuses any `**` in a tracked ruleset's path patterns, as well as more than one star.
