# Prompt Artifact — scripts/oversight/security_scan_logic.py

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/security_scan_logic.py` (+ `tests/oversight/test_security_scan_exemptions.py`, `contract/gate-suspension.md`, `tests/oversight/test_suspension_timebox.py`, `docs/v0.7.0/TECHNICAL-DESIGN-2214-dep-mapper-low-suspension.md`) |
| **Description** | Renew the 11 shipped dependency-audit exemptions to 2027-03-31 and the dep-mapper suspension to 2027-06-30 before the 2026-12-31 cliffs (#2704) |
| **Date** | 2026-12-19 |
| **Model** | claude-opus-5-5 |
| **Risk level** | MEDIUM (provisional; set from the classifier floor before risk assessment) |
| **Human review status** | ⬜ Pending — protected surfaces, needs ScottThurlow's CODEOWNER approval |

---

## Prompt

```
Autonomous HOS worker cron cycle, 2026-12-19. Step 2 selected #2704 (priority:critical,
needs-ai, v0.7.0): renew time-boxed dates before the 2026-12-31 cliffs.

Authority:
- Exemption dates: ScottThurlow on #2120, 2026-12-19T01:40Z, "1: extend to 03-31"
  (https://github.com/thurlow-research/HumanOversightSystem/issues/2120#issuecomment-7858599679).
  This is the fresh human decision the X5 test asks for. It supersedes, for this renewal
  only, the 2026-11-20 direction to stop extending exemptions.
- dep-mapper suspension: the human proxy decided 2027-06-30, keeping until-closed: #2162,
  subject to Scott's CODEOWNER approval of this PR (stated in the #2704 issue body).

Required change (date renewal only; no logic change):
1. scripts/oversight/security_scan_logic.py: set expires=datetime.date(2027, 3, 31) on
   every shipped exemption record. There are 11 records (the issue says 12; the roster
   test R1 pins 11). Add a RULINGS docstring bullet citing the ruling URL. Update the
   module-docstring wording that names the 2026-12-31 and 2027-01-31 boxes so it
   describes the current dates. Append the renewal ruling to each record's reason.
2. tests/oversight/test_security_scan_exemptions.py: update the constants and literal
   assertions that pin the SHIPPED records' dates, and the module docstring's cliff
   dates, to 2027-03-31. Leave synthetic test fixtures (records the test builds
   itself, never shipped) unchanged. Do not change any test's behaviour, the X5 test
   included.
3. contract/gate-suspension.md: SUSPENDED line -> "expires: 2027-06-30 until-closed: #2162";
   append the renewal to Reason:, update Date:, and change "from 2027-01-01 UTC" in the
   provenance comment to "from 2027-07-01 UTC".
4. tests/oversight/test_suspension_timebox.py: update the shipped-file pin to
   ("2027-06-30", 2162). Leave synthetic-line fixtures unchanged.
5. docs/v0.7.0/TECHNICAL-DESIGN-2214-dep-mapper-low-suspension.md: add a short dated
   amendment note that the shipped expiry is now 2027-06-30 under #2704 (the TD's
   §7/D-2/T-C12 text pins 2026-12-31). This is the only file outside the issue's list.
   It is needed because pr_readiness REQ-W-11 requires a docs/ change alongside any
   contract/ change.

Change nothing else: not the exemption-matching logic, not the suspension parser, and
not any test's assertions beyond the date pins.
```

## Notes

- The record count discrepancy (12 in the issue vs 11 in the code) is disclosed in the PR body.
