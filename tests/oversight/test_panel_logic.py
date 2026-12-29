"""Tests for scripts/oversight/panel_logic.py — corroboration ranking (SPEC-376)
plus the deterministic triage floor + SQC sampling (SPEC-332).

These exercise the PURE public interface (count_corroboration, reconcile_membership,
rank_findings, compute_triage_floor, compute_sqc_sample) plus the annotate_and_rank
assembler — all with plain dicts / synthetic inputs, no subprocess / network /
file I/O (AC4 / R4 / binding 6).

Coverage:
  SPEC-376 AC1 — corroboration counts (two vendors, single, same-vendor-two-lenses).
  SPEC-376 AC2 — tier assignment + ordering (tier1 before tier2, severity within).
  SPEC-376 binding 7 — fail-open: missing/empty/malformed merged_from -> (1, [...]).
  SPEC-376 — reconcile_membership file+line+/-5 match/no-match boundaries.
  SPEC-332 AC1-AC5 — triage floor escalation (source/auth/payment/size/multi-file).
  SPEC-332 AC6-AC8 — SQC reproducibility, threshold boundary, HIGH/CRITICAL rate=0.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path

_MOD_PATH = Path(__file__).resolve().parents[2] / "scripts" / "oversight" / "panel_logic.py"
_spec = importlib.util.spec_from_file_location("panel_logic", _MOD_PATH)
assert _spec is not None and _spec.loader is not None
panel_logic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(panel_logic)

count_corroboration = panel_logic.count_corroboration
reconcile_membership = panel_logic.reconcile_membership
rank_findings = panel_logic.rank_findings
annotate_and_rank = panel_logic.annotate_and_rank
reconcile_arbiter = panel_logic.reconcile_arbiter
compute_triage_floor = panel_logic.compute_triage_floor
compute_sqc_sample = panel_logic.compute_sqc_sample
extract_json = panel_logic.extract_json
aggregate_findings = panel_logic.aggregate_findings
count_tiers = panel_logic.count_tiers
render_tier_section = panel_logic.render_tier_section


# --------------------------------------------------------------------------- #
# AC1 — corroboration counting                                                #
# --------------------------------------------------------------------------- #
def test_two_distinct_vendors_corroborated_by_2():
    finding = {
        "file": "a.py",
        "line": 10,
        "merged_from": [
            {"reviewer": "agy", "lens": "correctness"},
            {"reviewer": "codex", "lens": "security"},
        ],
    }
    count, reviewers = count_corroboration(finding)
    assert count == 2
    assert reviewers == ["agy", "codex"]  # sorted, deterministic


def test_single_vendor_corroborated_by_1():
    finding = {"reviewer": "agy", "merged_from": [{"reviewer": "agy", "lens": "correctness"}]}
    count, reviewers = count_corroboration(finding)
    assert count == 1
    assert reviewers == ["agy"]


def test_same_vendor_two_lenses_collapses_to_1():
    finding = {
        "merged_from": [
            {"reviewer": "codex", "lens": "security"},
            {"reviewer": "codex", "lens": "adversary"},
        ]
    }
    count, reviewers = count_corroboration(finding)
    assert count == 1  # same vendor, two lenses -> 1 independent source (binding 3)
    assert reviewers == ["codex"]


def test_three_findings_two_vendors_collapses_correctly():
    # agy + codex:security + codex:adversary -> {agy, codex} -> 2
    finding = {
        "merged_from": [
            {"reviewer": "agy", "lens": "correctness"},
            {"reviewer": "codex", "lens": "security"},
            {"reviewer": "codex", "lens": "adversary"},
        ]
    }
    count, reviewers = count_corroboration(finding)
    assert count == 2
    assert reviewers == ["agy", "codex"]


# --------------------------------------------------------------------------- #
# Binding 7 — fail-open                                                        #
# --------------------------------------------------------------------------- #
def test_missing_merged_from_fails_open_to_own_reviewer():
    count, reviewers = count_corroboration({"reviewer": "agy"})
    assert count == 1
    assert reviewers == ["agy"]


def test_empty_merged_from_fails_open_to_unknown():
    count, reviewers = count_corroboration({"merged_from": []})
    assert count == 1
    assert reviewers == ["unknown"]


def test_malformed_merged_from_entries_fail_open():
    # entries without a usable reviewer key -> floor
    count, reviewers = count_corroboration(
        {"reviewer": "codex", "merged_from": [{"lens": "x"}, "garbage", 7]}
    )
    assert count == 1
    assert reviewers == ["codex"]


def test_merged_from_not_a_list_fails_open():
    count, reviewers = count_corroboration({"merged_from": "agy", "reviewer": "agy"})
    assert count == 1
    assert reviewers == ["agy"]


# --------------------------------------------------------------------------- #
# reconcile_membership — file + line +/-5 proximity                           #
# --------------------------------------------------------------------------- #
def _raw(file, line, reviewer, lens="correctness"):
    return {"file": file, "line": line, "reviewer": reviewer, "lens": lens}


def test_reconcile_matches_within_5_lines():
    raw = [_raw("a.py", 12, "agy"), _raw("a.py", 100, "codex")]
    finding = {"file": "a.py", "line": 10}
    membership = reconcile_membership(raw, finding)
    assert membership == [{"reviewer": "agy", "lens": "correctness"}]


def test_reconcile_delta_5_matches_delta_6_does_not():
    finding = {"file": "a.py", "line": 10}
    assert reconcile_membership([_raw("a.py", 15, "agy")], finding)  # delta 5 matches
    assert reconcile_membership([_raw("a.py", 16, "agy")], finding) == []  # delta 6 no


def test_reconcile_different_file_no_match():
    finding = {"file": "a.py", "line": 10}
    assert reconcile_membership([_raw("b.py", 10, "agy")], finding) == []


def test_reconcile_finding_without_line_returns_empty():
    assert reconcile_membership([_raw("a.py", 10, "agy")], {"file": "a.py"}) == []


def test_reconcile_raw_without_line_skipped():
    finding = {"file": "a.py", "line": 10}
    raw = [{"file": "a.py", "reviewer": "agy"}, _raw("a.py", 11, "codex")]
    membership = reconcile_membership(raw, finding)
    assert membership == [{"reviewer": "codex", "lens": "correctness"}]


# --------------------------------------------------------------------------- #
# AC2 — tier assignment + ordering                                            #
# --------------------------------------------------------------------------- #
def test_rank_tier1_before_tier2():
    findings = [
        {"corroboration_tier": 2, "severity": "tier1", "file": "a.py", "line": 1},
        {"corroboration_tier": 1, "severity": "tier4", "file": "b.py", "line": 2},
    ]
    ranked = rank_findings(findings)
    # tier-1 finding first even though its severity is lower
    assert ranked[0]["corroboration_tier"] == 1
    assert ranked[1]["corroboration_tier"] == 2


def test_rank_severity_within_tier():
    findings = [
        {"corroboration_tier": 1, "severity": "tier3", "file": "a.py", "line": 1},
        {"corroboration_tier": 1, "severity": "tier1", "file": "b.py", "line": 2},
        {"corroboration_tier": 1, "severity": "tier2", "file": "c.py", "line": 3},
    ]
    ranked = rank_findings(findings)
    assert [f["severity"] for f in ranked] == ["tier1", "tier2", "tier3"]


def test_rank_missing_tier_treated_as_tier2():
    findings = [
        {"severity": "tier1", "file": "a.py", "line": 1},  # no corroboration_tier
        {"corroboration_tier": 1, "severity": "tier4", "file": "b.py", "line": 2},
    ]
    ranked = rank_findings(findings)
    assert ranked[0]["corroboration_tier"] == 1


def test_rank_is_deterministic_and_pure():
    findings = [
        {"corroboration_tier": 2, "severity": "tier2", "file": "z.py", "line": 9},
        {"corroboration_tier": 1, "severity": "tier1", "file": "a.py", "line": 1},
    ]
    snapshot = [dict(f) for f in findings]
    first = rank_findings(findings)
    second = rank_findings(findings)
    assert [id(x) for x in first] != [id(findings)]  # new list
    assert first == second  # deterministic
    assert findings == snapshot  # input not mutated


# --------------------------------------------------------------------------- #
# annotate_and_rank — end-to-end assembler (still pure, dict in / dict out)   #
# --------------------------------------------------------------------------- #
def test_annotate_and_rank_full_object():
    arbiter = {
        "summary": "overview",
        "findings": [
            {
                "file": "a.py",
                "line": 5,
                "severity": "tier3",
                "merged_from": [{"reviewer": "agy", "lens": "correctness"}],
            },
            {
                "file": "b.py",
                "line": 20,
                "severity": "tier2",
                "merged_from": [
                    {"reviewer": "agy", "lens": "correctness"},
                    {"reviewer": "codex", "lens": "security"},
                ],
            },
        ],
    }
    out = annotate_and_rank(arbiter)
    assert out["summary"] == "overview"  # passed through untouched
    # Tier 1 (two vendors) ordered first
    assert out["findings"][0]["file"] == "b.py"
    assert out["findings"][0]["corroboration_tier"] == 1
    assert out["findings"][0]["corroborated_by"] == 2
    assert out["findings"][0]["corroborating_reviewers"] == ["agy", "codex"]
    assert out["findings"][1]["corroboration_tier"] == 2
    assert out["findings"][1]["corroborated_by"] == 1


def test_annotate_reconciles_missing_membership_from_raw():
    arbiter = {
        "summary": "s",
        "findings": [{"file": "a.py", "line": 10, "severity": "tier1"}],  # no merged_from
    }
    raw = [
        {"file": "a.py", "line": 11, "reviewer": "agy", "lens": "correctness"},
        {"file": "a.py", "line": 12, "reviewer": "codex", "lens": "security"},
    ]
    out = annotate_and_rank(arbiter, raw_findings=raw)
    f = out["findings"][0]
    assert f["corroborated_by"] == 2
    assert f["corroborating_reviewers"] == ["agy", "codex"]
    assert f["corroboration_tier"] == 1


def test_annotate_no_suppression_all_findings_survive():
    arbiter = {"findings": [{"file": "a", "line": 1}, {"file": "b", "line": 2}]}
    out = annotate_and_rank(arbiter)
    assert len(out["findings"]) == 2  # binding 9: nothing dropped


# --------------------------------------------------------------------------- #
# SPEC-332 — deterministic triage floor (compute_triage_floor)                #
# --------------------------------------------------------------------------- #
def test_triage_floor_source_file_medium():
    # AC1: a source-code file escalates LOW -> MEDIUM.
    assert compute_triage_floor(["src/views.py"], 10) == "MEDIUM"


def test_triage_floor_auth_high():
    # AC2: an auth path escalates to HIGH.
    assert compute_triage_floor(["app/auth/login.py"], 10) == "HIGH"


def test_triage_floor_payment_critical():
    # AC3: a payment/billing path escalates to CRITICAL.
    assert compute_triage_floor(["billing/stripe.py"], 10) == "CRITICAL"


def test_triage_floor_size_boundary():
    # AC4: strict `>` boundary — 501 trips MEDIUM, 500 does not (parity with shell).
    assert compute_triage_floor(["README.md"], 501, size_floor=500) == "MEDIUM"
    assert compute_triage_floor(["README.md"], 500, size_floor=500) == "LOW"


def test_triage_floor_multi_file_max():
    # AC5: across files the highest floor wins (auth beats a plain README).
    files = ["README.md", "app/auth/session.py"]
    assert compute_triage_floor(files, 5) == "HIGH"


def test_triage_floor_default_low():
    # A docs-only small change stays LOW.
    assert compute_triage_floor(["README.md"], 5) == "LOW"


def test_triage_floor_dep_manifest_medium():
    # A dependency manifest escalates to MEDIUM.
    assert compute_triage_floor(["package-lock.json"], 1) == "MEDIUM"


def test_triage_floor_case_insensitive():
    # Parity with the shell's `grep -qiE` — patterns match case-insensitively.
    assert compute_triage_floor(["APP/AUTH/Login.PY"], 1) == "HIGH"


def test_triage_floor_is_pure():
    # R4: deterministic, input not mutated.
    files = ["src/a.py", "app/auth/b.py"]
    snapshot = list(files)
    first = compute_triage_floor(files, 10)
    second = compute_triage_floor(files, 10)
    assert first == second == "HIGH"
    assert files == snapshot  # not mutated


# --------------------------------------------------------------------------- #
# SPEC-332 — SQC sampling (compute_sqc_sample)                                 #
# --------------------------------------------------------------------------- #
_RATES = {"LOW": 25, "MEDIUM": 50}


def _expected_roll(head_sha: str, salt: str) -> int:
    # The same byte recipe the function uses — pins parity with run_panel.sh.
    return int(hashlib.sha256((head_sha + salt).encode()).hexdigest()[:8], 16) % 100


def test_sqc_reproducible():
    # AC6: identical args -> identical sampled/roll on every call (non-gameability).
    a = compute_sqc_sample("deadbeef", "s3cr3t", "LOW", _RATES)
    b = compute_sqc_sample("deadbeef", "s3cr3t", "LOW", _RATES)
    assert a == b
    assert a["roll"] == _expected_roll("deadbeef", "s3cr3t")


def test_sqc_threshold_boundary():
    # AC7: strict `<` — roll < rate selected; roll == rate not selected.
    roll = _expected_roll("abc", "salt")  # 23 for this vector
    # rate one above the roll -> selected
    sel = compute_sqc_sample("abc", "salt", "LOW", {"LOW": roll + 1, "MEDIUM": 50})
    assert sel == {"sampled": True, "roll": roll, "rate": roll + 1}
    # rate exactly equal to the roll -> NOT selected (boundary)
    notsel = compute_sqc_sample("abc", "salt", "LOW", {"LOW": roll, "MEDIUM": 50})
    assert notsel == {"sampled": False, "roll": roll, "rate": roll}


def test_sqc_high_returns_rate_zero():
    # AC8: HIGH is not sampled by this function (fires the adversary via shell roster).
    assert compute_sqc_sample("abc", "salt", "HIGH", _RATES) == {
        "sampled": False,
        "roll": -1,
        "rate": 0,
    }


def test_sqc_critical_returns_rate_zero():
    # AC8: CRITICAL likewise returns rate=0, sampled=False from this function.
    assert compute_sqc_sample("abc", "salt", "CRITICAL", _RATES) == {
        "sampled": False,
        "roll": -1,
        "rate": 0,
    }


def test_sqc_hash_matches_known_vector():
    # Byte-for-byte parity anchor (binding 6): pin the exact SHA256 recipe.
    expected = int(hashlib.sha256(("abc" + "salt").encode()).hexdigest()[:8], 16) % 100
    result = compute_sqc_sample("abc", "salt", "LOW", {"LOW": 100, "MEDIUM": 100})
    assert result["roll"] == expected == 23


def test_sqc_missing_rate_key_not_sampled():
    # A tier absent from sample_rates defaults to rate 0 -> not sampled (safe parity).
    assert compute_sqc_sample("abc", "salt", "LOW", {"MEDIUM": 50}) == {
        "sampled": False,
        "roll": -1,
        "rate": 0,
    }


# --------------------------------------------------------------------------- #
# SPEC-333 — extract_json (Spec R1 / AC1-AC4)                                  #
# --------------------------------------------------------------------------- #
def test_extract_json_clean():
    # AC1: a clean JSON string returns the parsed dict directly.
    assert extract_json('{"findings":[{"file":"a.py","line":5}]}') == {
        "findings": [{"file": "a.py", "line": 5}]
    }


def test_extract_json_fenced_block():
    # AC2: a ```json ... ``` fence returns the inner object.
    raw = 'Sure, here is my review:\n```json\n{"findings":[{"title":"x"}]}\n```\n'
    assert extract_json(raw) == {"findings": [{"title": "x"}]}


def test_extract_json_fenced_block_bare_fence():
    # Parity: a bare ``` ... ``` fence (no json tag) is also parsed.
    raw = '```\n{"findings":[]}\n```'
    assert extract_json(raw) == {"findings": []}


def test_extract_json_embedded_in_prose():
    # AC3: leading prose + embedded object + trailing text returns the object.
    raw = 'I found this: {"findings":[]} and some trailing commentary.'
    assert extract_json(raw) == {"findings": []}


def test_extract_json_no_json_fallback():
    # AC4: no JSON whatsoever -> fallback {"findings": []}.
    assert extract_json("there is nothing parseable here") == {"findings": []}


def test_extract_json_empty_string_fallback():
    # Empty input is a benign degrade to the fallback (never raises).
    assert extract_json("") == {"findings": []}


def test_extract_json_top_level_array_returned_as_is():
    # Parity: a top-level JSON array is returned as a list (caller plucks).
    assert extract_json('[{"a":1}]') == [{"a": 1}]


# --------------------------------------------------------------------------- #
# SPEC-333 — aggregate_findings (Spec R2 / AC5-AC6)                            #
# --------------------------------------------------------------------------- #
def test_aggregate_tags_reviewer_and_lens_in_order():
    # AC5: agy/correctness (1) + codex/security (2) -> 3 findings, tagged, in order.
    responses = [
        {"reviewer": "agy", "lens": "correctness", "raw": {"findings": [{"title": "a"}]}},
        {
            "reviewer": "codex",
            "lens": "security",
            "raw": {"findings": [{"title": "b"}, {"title": "c"}]},
        },
    ]
    out = aggregate_findings(responses)
    assert len(out) == 3
    assert out[0] == {"title": "a", "reviewer": "agy", "lens": "correctness"}
    assert out[1] == {"title": "b", "reviewer": "codex", "lens": "security"}
    assert out[2] == {"title": "c", "reviewer": "codex", "lens": "security"}


def test_aggregate_missing_findings_key_contributes_zero():
    # AC6: a raw with no findings key contributes 0.
    responses = [
        {"reviewer": "agy", "lens": "correctness", "raw": {"summary": "all good"}},
        {"reviewer": "codex", "lens": "security", "raw": {"findings": [{"title": "x"}]}},
    ]
    out = aggregate_findings(responses)
    assert out == [{"title": "x", "reviewer": "codex", "lens": "security"}]


def test_aggregate_overwrites_echoed_tags():
    # R2: reviewer/lens are source-of-truth from the response, overwriting any echo.
    responses = [
        {
            "reviewer": "agy",
            "lens": "correctness",
            "raw": {"findings": [{"title": "x", "reviewer": "WRONG", "lens": "WRONG"}]},
        }
    ]
    out = aggregate_findings(responses)
    assert out[0]["reviewer"] == "agy"
    assert out[0]["lens"] == "correctness"


def test_aggregate_does_not_mutate_input():
    # Purity: the caller's finding dict is not mutated.
    finding = {"title": "x"}
    responses = [{"reviewer": "agy", "lens": "correctness", "raw": {"findings": [finding]}}]
    aggregate_findings(responses)
    assert "reviewer" not in finding


# --------------------------------------------------------------------------- #
# SPEC-333 — count_tiers (Spec R3a / AC7)                                      #
# --------------------------------------------------------------------------- #
def test_count_tiers_basic():
    # AC7: 1x tier1 + 2x tier2 -> {total:3, tier1:1, tier2:2}.
    findings = [
        {"corroboration_tier": 1},
        {"corroboration_tier": 2},
        {"corroboration_tier": 2},
    ]
    assert count_tiers(findings) == {"total": 3, "tier1": 1, "tier2": 2}


def test_count_tiers_missing_field_counts_as_tier2():
    # Parity with shell `(.corroboration_tier // 2) == 2`: absent -> tier2.
    findings = [{"corroboration_tier": 1}, {}]
    assert count_tiers(findings) == {"total": 2, "tier1": 1, "tier2": 1}


def test_count_tiers_empty():
    assert count_tiers([]) == {"total": 0, "tier1": 0, "tier2": 0}


# --------------------------------------------------------------------------- #
# SPEC-333 — render_tier_section (Spec R3b / AC8-AC9)                          #
# --------------------------------------------------------------------------- #
def test_render_tier_section_format():
    # AC8: a tier-1 finding renders a line with `views.py:42` and (agy, codex).
    findings = [
        {
            "corroboration_tier": 1,
            "severity": "tier1",
            "lens": "correctness",
            "corroborating_reviewers": ["agy", "codex"],
            "file": "views.py",
            "line": 42,
            "title": "Missing guard",
            "detail": "Can return null",
        }
    ]
    out = render_tier_section(findings, 1)
    assert "`views.py:42`" in out
    assert "(agy, codex)" in out
    assert "**tier1 / correctness**" in out
    assert "**Missing guard**" in out
    assert "Can return null" in out


def test_render_tier_section_empty_tier_returns_empty():
    # AC9: no tier-1 findings -> empty string.
    findings = [{"corroboration_tier": 2}]
    assert render_tier_section(findings, 1) == ""


def test_render_tier_section_reviewer_fallback_chain():
    # Fallback: corroborating_reviewers absent -> [reviewer]; absent -> ["panel"].
    findings = [
        {"corroboration_tier": 2, "reviewer": "agy", "title": "t"},
        {"corroboration_tier": 2, "title": "u"},
    ]
    out = render_tier_section(findings, 2).splitlines()
    assert "(agy)" in out[0]
    assert "(panel)" in out[1]


def test_render_tier_section_tier2_includes_missing_field():
    # Parity: tier-2 selection includes findings missing corroboration_tier.
    findings = [{"title": "x"}]
    out = render_tier_section(findings, 2)
    assert "**x**" in out


def test_render_tier_section_defaults():
    # Defaults: severity tier?, lens ?, file ?, line 0, title/detail empty.
    findings = [{"corroboration_tier": 1}]
    out = render_tier_section(findings, 1)
    assert "**tier? / ?**" in out
    assert "`?:0`" in out


# --------------------------------------------------------------------------- #
# #910 — `--risk` override may only RAISE the deterministic floor, never lower #
# it. The override branch in run_panel.sh must clamp to the floor like the     #
# Haiku and fallback branches; a bare `RISK="$RISK_OVERRIDE"` lets `--risk LOW` #
# short-circuit the cross-vendor panel on a CRITICAL-floor PR. This is a       #
# static-source guard because the clamp lives in shell, not in panel_logic.py. #
# --------------------------------------------------------------------------- #
_RUN_PANEL = Path(__file__).resolve().parents[2] / "scripts" / "run_panel.sh"


def _override_branch() -> str:
    src = _RUN_PANEL.read_text().splitlines()
    start = next(i for i, ln in enumerate(src) if 'if [[ -n "$RISK_OVERRIDE" ]]' in ln)
    end = next(i for i, ln in enumerate(src[start + 1 :], start + 1) if ln.startswith("elif"))
    return "\n".join(src[start:end])


def test_risk_override_clamps_to_floor():
    # The override branch must raise RISK to at least the floor via max_risk.
    branch = _override_branch()
    assert (
        'max_risk "$FLOOR" "$RISK_OVERRIDE"' in branch
    ), "--risk override must be clamped to the deterministic floor (#910)"


def test_risk_override_not_bare_assignment():
    # Regression: a bare `RISK="$RISK_OVERRIDE"` reintroduces the floor bypass.
    branch = _override_branch()
    assert (
        'RISK="$RISK_OVERRIDE"' not in branch
    ), "bare RISK=$RISK_OVERRIDE lets --risk lower the floor (#910 regression)"


# --------------------------------------------------------------------------- #
# #978 — arbiter fail-open reconciliation. The Sonnet arbiter gates what        #
# reaches the human; when it collapses a non-empty raw reviewer set to zero     #
# findings (claude off PATH, or a prose/empty response — #113), the panel must  #
# NOT silently drop the findings and leave the PR mergeable. reconcile_arbiter  #
# salvages the raw findings ungrouped and flags the verdict for escalation.     #
# --------------------------------------------------------------------------- #
def test_reconcile_salvages_when_arbiter_drops_nonempty_raw():
    # claude off PATH → the shell else-branch hands us an empty verdict, but the
    # reviewers found real issues (findings.raw.json non-empty). Salvage them.
    arbiter = {"summary": "Panel found no issues under the active lenses.", "findings": []}
    raw = [
        {
            "file": "a.py",
            "line": 10,
            "severity": "tier1",
            "reviewer": "agy",
            "lens": "correctness",
            "title": "off-by-one",
        },
        {
            "file": "b.py",
            "line": 3,
            "severity": "tier2",
            "reviewer": "codex",
            "lens": "security",
            "title": "unescaped input",
        },
    ]
    out = reconcile_arbiter(arbiter, raw)
    assert out["arbiter_salvaged"] is True
    assert out["findings"] == raw  # raw findings surface, ungrouped
    assert "2 reviewer finding" in out["summary"]
    assert "#978" in out["summary"]


def test_reconcile_salvages_on_prose_empty_arbiter():
    # claude present but returned prose → extract_json fallback {"findings": []}.
    # Same fail-open signature (arbiter 0, raw > 0) → same salvage.
    arbiter = {"findings": []}
    raw = [{"file": "x.py", "line": 1, "severity": "tier3", "reviewer": "agy", "lens": "quality"}]
    out = reconcile_arbiter(arbiter, raw)
    assert out["arbiter_salvaged"] is True
    assert out["findings"] == raw


def test_reconcile_passthrough_when_arbiter_has_findings():
    # Arbiter produced a real synthesized verdict → do NOT overwrite it.
    arbiter = {
        "summary": "one issue",
        "findings": [{"file": "a.py", "line": 5, "severity": "tier1"}],
    }
    raw = [
        {"file": "a.py", "line": 5, "severity": "tier1", "reviewer": "agy", "lens": "correctness"}
    ]
    out = reconcile_arbiter(arbiter, raw)
    assert out["arbiter_salvaged"] is False
    assert out["findings"] == arbiter["findings"]
    assert out["summary"] == "one issue"


def test_reconcile_no_false_salvage_when_raw_empty():
    # Genuine "no findings" run (RAW_COUNT == 0): the empty verdict is CORRECT,
    # not a fail-open. Must not fabricate a salvage.
    arbiter = {"summary": "Panel found no issues.", "findings": []}
    for raw in ([], None):
        out = reconcile_arbiter(arbiter, raw)
        assert out["arbiter_salvaged"] is False
        assert out["findings"] == []


def test_reconcile_treats_malformed_arbiter_as_empty():
    # A malformed/None arbiter object with a non-empty raw set still salvages —
    # the raw findings must never be lost to a bad arbiter payload.
    raw = [
        {"file": "a.py", "line": 2, "severity": "tier1", "reviewer": "codex", "lens": "security"}
    ]
    for bad in (None, [], "prose", {"findings": "not-a-list"}):
        out = reconcile_arbiter(bad, raw)
        assert out["arbiter_salvaged"] is True
        assert out["findings"] == raw


def test_reconcile_does_not_mutate_inputs():
    arbiter = {"findings": []}
    raw = [{"file": "a.py", "line": 1, "severity": "tier1", "reviewer": "agy", "lens": "x"}]
    out = reconcile_arbiter(arbiter, raw)
    out["findings"].append({"file": "injected"})
    assert arbiter == {"findings": []}  # caller's arbiter untouched
    assert len(raw) == 1  # caller's raw list untouched


def test_reconcile_arbiter_cli_roundtrip(tmp_path, monkeypatch, capsys):
    # Exercise the CLI wiring run_panel.sh depends on: arbiter JSON on stdin,
    # --raw findings.raw.json → salvaged verdict on stdout with the flag set.
    import io
    import json as _json

    raw = [
        {"file": "a.py", "line": 9, "severity": "tier1", "reviewer": "agy", "lens": "correctness"}
    ]
    raw_path = tmp_path / "findings.raw.json"
    raw_path.write_text(_json.dumps(raw))
    monkeypatch.setattr("sys.stdin", io.StringIO(_json.dumps({"findings": []})))

    rc = panel_logic.main(["reconcile-arbiter", "--raw", str(raw_path)])
    assert rc == 0
    out = _json.loads(capsys.readouterr().out)
    assert out["arbiter_salvaged"] is True
    assert out["findings"] == raw


# ── Shell-wiring guards: the salvage is only effective if run_panel.sh calls it ──
def test_run_panel_calls_reconcile_arbiter():
    src = _RUN_PANEL.read_text()
    assert "reconcile-arbiter" in src, (
        "run_panel.sh must call panel_logic.py reconcile-arbiter to close the "
        "arbiter fail-open (#978)"
    )


def test_run_panel_salvage_escalates():
    src = _RUN_PANEL.read_text()
    assert "ARBITER_SALVAGED" in src, "salvage flag must be tracked in run_panel.sh (#978)"
    # The escalation gate must consider the salvage flag, not tier1 count alone.
    assert 'ARBITER_SALVAGED:-0}" -eq 1' in src, (
        "a salvaged arbiter must force escalation (exit 3), else a silent arbiter "
        "failure still slides through mergeable (#978 regression)"
    )


# ── #2016 / ADR-1340 carve-out (c): chunk-diff ────────────────────────────────

import json  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import pytest  # noqa: E402

from tests.tmp_hygiene import child_env  # noqa: E402

chunk_diff = panel_logic.chunk_diff
_RUN_PANEL = _MOD_PATH.parents[1] / "run_panel.sh"


def _file_diff(name: str, hunks: list[bytes]) -> bytes:
    header = (
        f"diff --git a/{name} b/{name}\nindex 1111111..2222222 100644\n"
        f"--- a/{name}\n+++ b/{name}\n"
    ).encode()
    return header + b"".join(hunks)


def _hunk(i: int, lines: int = 20, width: int = 40) -> bytes:
    body = b"".join(b"+" + (b"x" * width) + b"\n" for _ in range(lines))
    return f"@@ -{i},0 +{i},{lines} @@\n".encode() + body


def _strip_header(chunk: bytes, header: bytes) -> bytes:
    assert chunk.startswith(header)
    return chunk[len(header) :]


def _header_of(diff: bytes) -> bytes:
    return diff[: diff.index(b"@@")]


def _run_cli(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(_MOD_PATH), *argv], capture_output=True, text=True)


def test_t1_single_large_file_splits_on_hunks():
    diff = _file_diff("big.py", [_hunk(i * 60, lines=60) for i in range(40)])
    assert len(diff) > 60000
    chunks, manifest = chunk_diff(diff, 60000)
    header = _header_of(diff)
    assert len(chunks) >= 2
    for blob, _ in chunks:
        assert len(blob) <= 60000
        assert blob.startswith(header)
    assert manifest["files"][0]["whole"] is False
    assert manifest["all_whole"] is False
    rebuilt = header + b"".join(_strip_header(b, header) for b, _ in chunks)
    assert rebuilt == diff


def test_t2_oversize_hunk_splits_on_line_boundaries():
    diff = _file_diff("one.py", [_hunk(1, lines=400, width=40)])
    cap = 5000
    assert len(diff) > cap
    chunks, manifest = chunk_diff(diff, cap)
    header = _header_of(diff)
    assert len(chunks) >= 2
    for blob, _ in chunks:
        assert len(blob) <= cap
        assert blob.endswith(b"\n")
    rebuilt = header + b"".join(_strip_header(b, header) for b, _ in chunks)
    assert rebuilt == diff
    assert manifest["all_whole"] is False


def test_t3_unsplittable_line_exits_3_and_writes_nothing(tmp_path):
    diff = _file_diff("w.py", [b"@@ -1 +1 @@\n+" + b"y" * 3000 + b"\n"])
    src = tmp_path / "in.diff"
    src.write_bytes(diff)
    out = tmp_path / "out"
    cap = 1000
    res = _run_cli("chunk-diff", "--diff", str(src), "--cap", str(cap), "--out-dir", str(out))
    header = _header_of(diff)
    line_len = len(b"+" + b"y" * 3000 + b"\n")
    assert res.returncode == 3
    assert res.stderr == (
        f"chunk-diff: UNSPLITTABLE: w.py: header+line {len(header) + line_len} "
        f"bytes exceeds cap {cap} bytes\n"
    )
    assert not out.exists() or list(out.iterdir()) == []


def test_t3_header_over_cap_exits_3(tmp_path):
    diff = _file_diff("h.py", [_hunk(1)])
    src = tmp_path / "in.diff"
    src.write_bytes(diff)
    res = _run_cli(
        "chunk-diff", "--diff", str(src), "--cap", "50", "--out-dir", str(tmp_path / "o")
    )
    assert res.returncode == 3
    assert res.stderr.startswith("chunk-diff: UNSPLITTABLE: h.py: header ")
    assert "bytes exceeds cap 50 bytes" in res.stderr


def test_t4_fast_path_is_byte_identical(tmp_path):
    diff = _file_diff("a.py", [_hunk(1, lines=2)]) + _file_diff("b.py", [_hunk(1, lines=2)])
    src = tmp_path / "in.diff"
    src.write_bytes(diff)
    out = tmp_path / "out"
    res = _run_cli("chunk-diff", "--diff", str(src), "--cap", "60000", "--out-dir", str(out))
    assert res.returncode == 0
    assert (out / "chunk-001.diff").read_bytes() == diff
    manifest = json.loads((out / "chunk-manifest.json").read_text())
    assert manifest["schema"] == "panel-chunk-manifest/1"
    assert manifest["input_sha256"] == hashlib.sha256(diff).hexdigest()
    assert len(manifest["chunks"]) == 1
    assert manifest["chunks"][0]["path"] == "chunk-001.diff"
    assert manifest["all_whole"] is True
    assert [f["file"] for f in manifest["files"]] == ["a.py", "b.py"]
    assert all(f["whole"] for f in manifest["files"])


def test_t4_empty_input_gives_one_empty_chunk():
    chunks, manifest = chunk_diff(b"", 100)
    assert chunks[0][0] == b"" and chunks[0][1]["files"] == []
    assert len(chunks) == 1 and manifest["all_whole"] is True


def test_t4_no_trailing_newline_preserved():
    diff = _file_diff("a.py", [b"@@ -1 +1 @@\n+x"])
    chunks, _ = chunk_diff(diff, 60000)
    assert chunks[0][0] == diff


def test_t5_small_large_small_ordering():
    small_a = _file_diff("a.py", [_hunk(1, lines=2)])
    large = _file_diff("big.py", [_hunk(i * 30) for i in range(10)])
    small_b = _file_diff("c.py", [_hunk(1, lines=2)])
    cap = 3000
    assert len(small_a) <= cap and len(small_b) <= cap and len(large) > cap
    chunks, manifest = chunk_diff(small_a + large + small_b, cap)
    names = [m["files"] for _, m in chunks]
    n_large = names.count(["big.py"])
    assert n_large >= 2
    assert names == [["a.py"]] + [["big.py"]] * n_large + [["c.py"]]
    assert chunks[0][0] == small_a and chunks[-1][0] == small_b
    assert [(f["file"], f["whole"]) for f in manifest["files"]] == [
        ("a.py", True),
        ("big.py", False),
        ("c.py", True),
    ]
    assert manifest["files"][1]["parts"] == n_large
    assert [m["part"] for _, m in chunks if m["files"] == ["big.py"]] == list(range(1, n_large + 1))


def test_t6_multibyte_counts_bytes_not_chars():
    body = "+" + "é" * 20 + "\n"
    hunks = [f"@@ -{i} +{i} @@\n{body}".encode() for i in range(30)]
    diff = _file_diff("u.py", hunks)
    cap = len(diff.decode()) + 10
    assert len(diff) > cap
    chunks, manifest = chunk_diff(diff, cap)
    assert len(chunks) >= 2
    assert all(len(b) <= cap for b, _ in chunks)
    assert manifest["all_whole"] is False


def test_t7_header_only_section_and_preamble_preserved():
    preamble = b"From abc Mon Sep 17\nSubject: x\n\n"
    binary = (
        b"diff --git a/img.png b/img.png\nnew file mode 100644\n"
        b"Binary files /dev/null and b/img.png differ\n"
    )
    big = _file_diff("big.py", [_hunk(i * 30) for i in range(6)])
    cap = len(big) - 100
    chunks, manifest = chunk_diff(preamble + binary + big, cap)
    assert chunks[0][0] == preamble + binary
    assert chunks[0][1]["files"] == ["img.png"] and chunks[0][1]["whole"] is True
    assert manifest["files"][0] == {
        "file": "img.png",
        "bytes": len(binary),
        "parts": 1,
        "whole": True,
    }


def test_t7_preamble_over_cap_becomes_own_chunk():
    preamble = b"p" * 100 + b"\n"
    sec = _file_diff("a.py", [_hunk(1, lines=2)])
    chunks, _ = chunk_diff(preamble + sec, len(sec) + 10)
    assert chunks[0] == (preamble, chunks[0][1]) and chunks[0][1]["files"] == []
    assert chunks[1][0] == sec


def test_t8_cli_usage_errors_exit_2(tmp_path):
    src = tmp_path / "in.diff"
    src.write_bytes(b"x\n")
    out = tmp_path / "out"
    assert (
        _run_cli("chunk-diff", "--diff", str(src), "--cap", "0", "--out-dir", str(out)).returncode
        == 2
    )
    missing = _run_cli(
        "chunk-diff", "--diff", str(tmp_path / "nope.diff"), "--cap", "10", "--out-dir", str(out)
    )
    assert missing.returncode == 2
    assert missing.stderr.startswith("chunk-diff: ERROR: ")
    assert not out.exists()


def test_t9_run_panel_source_pins():
    src = _RUN_PANEL.read_text()
    assert 'head -c "$CAP" "$2"' not in src
    assert 'python3 "$PANEL_LOGIC" chunk-diff --diff "$DIFF_FILE"' in src
    assert "refusing to truncate (#2016)" in src
    preflight = src.index('for c in "${CHUNKS[@]}"; do (( $(wc -c < "$c") <= CAP ))')
    assert preflight < src.index('for spec in "${ROSTER[@]}"; do\n  tool="${spec%%:*}"')
    assert '$(head -c "$CAP" "$DIFF_FILE")' in src
    assert preflight < src.index("build_review_prompt() {")
    assert '$(cat "$2")' in src
    assert "chunk manifest yielded no chunks — refusing to review nothing (#2016)" in src


# ── #2016 / ADR-1340 carve-out (c5): amplification bound + quoted names ───────


def test_c5_header_over_half_cap_is_refused_and_named(tmp_path):
    diff = _file_diff("h.py", [_hunk(i * 20, lines=20) for i in range(10)])
    header = _header_of(diff)
    cap = 2 * len(header) - 2  # header > cap // 2, but still < cap
    assert cap // 2 < len(header) < cap < len(diff)
    src = tmp_path / "in.diff"
    src.write_bytes(diff)
    out = tmp_path / "out"
    res = _run_cli("chunk-diff", "--diff", str(src), "--cap", str(cap), "--out-dir", str(out))
    assert res.returncode == 3
    assert res.stderr.startswith(f"chunk-diff: UNSPLITTABLE: h.py: header {len(header)} bytes")
    assert f"cap/2 ({cap // 2} bytes)" in res.stderr
    assert not out.exists() or list(out.iterdir()) == []


def test_c5_header_at_half_cap_with_short_lines_splits_within_bound():
    diff = _file_diff("h" * 200, [_hunk(i, lines=1, width=8) for i in range(600)])
    header = _header_of(diff)
    cap = 2 * len(header)  # header == cap // 2 exactly
    assert len(header) == cap // 2 and len(diff) > cap
    chunks, manifest = chunk_diff(diff, cap)
    assert len(chunks) >= 2 and manifest["all_whole"] is False
    assert all(len(b) <= cap for b, _ in chunks)
    assert sum(len(b) for b, _ in chunks) <= 4 * len(diff) + cap


def test_c5_total_size_backstop_fires_on_chunker_bug(monkeypatch):
    diff = _file_diff("big.py", [_hunk(i * 20) for i in range(20)])
    cap = len(diff) // 2
    monkeypatch.setattr(panel_logic, "_split_section", lambda sec, c: [b"q" * c] * 20)
    with pytest.raises(panel_logic.UnsplittableError) as exc:
        chunk_diff(diff, cap)
    msg = str(exc.value)
    assert msg.startswith(f"chunk-diff: UNSPLITTABLE: chunks total {20 * cap} bytes")
    assert f"for {len(diff)} input bytes" in msg and "ratio" in msg
    assert f"4x input + cap ({4 * len(diff) + cap} bytes)" in msg


def test_c5_header_at_half_cap_with_20_line_hunks_succeeds():
    diff = _file_diff("h" * 200, [_hunk(i * 20, lines=20, width=8) for i in range(60)])
    cap = 2 * len(_header_of(diff))  # header == cap // 2; measured 2.16x here
    chunks, _ = chunk_diff(diff, cap)
    total = sum(len(b) for b, _ in chunks)
    assert 2 * len(diff) < total <= 4 * len(diff) + cap
    assert all(len(b) <= cap for b, _ in chunks)


def test_c5_many_small_files_are_not_count_limited():
    diff = b"".join(_file_diff(f"f{i}.py", [_hunk(1, lines=2)]) for i in range(300))
    chunks, _ = chunk_diff(diff, len(_file_diff("f0.py", [_hunk(1, lines=2)])) + 10)
    assert len(chunks) == 300


def test_c5_quoted_git_path_name_is_unquoted():
    diff = (
        b'diff --git "a/x y.py" "b/x y.py"\nindex 1..2 100644\n'
        b'--- "a/x y.py"\n+++ "b/x y.py"\n@@ -1 +1 @@\n+x\n'
    )
    chunks, manifest = chunk_diff(diff, 60000)
    assert chunks[0][1]["files"] == ["x y.py"]
    assert manifest["files"][0]["file"] == "x y.py"
    assert panel_logic._file_name(b'diff --git "a/x y" "b/x y"\n') == "x y"


# ── #2016 (c5) greedy packing: no flush around line-split hunks ───────────────


def _header_for(size: int) -> str:
    """A file name whose diff header is the largest one that is <= size bytes."""
    const = len(_header_of(_file_diff("", [b"@@"])))
    return "h" * ((size - const) // 4)


def _ratio(diff: bytes, cap: int) -> float:
    chunks, _ = chunk_diff(diff, cap)
    assert all(len(b) <= cap for b, _ in chunks)
    return sum(len(b) for b, _ in chunks) / len(diff)


def _architect_pattern(cap: int, cycles: int) -> bytes:
    hunks = []
    for _ in range(cycles):
        hunks.append(b"@@ -1 +1 @@\n+t\n")
        hunks.append(b"@@ -2 +2 @@\n+" + b"x" * (cap // 2 - 2) + b"\n+y\n")
    return _file_diff(_header_for(cap // 2), hunks)


@pytest.mark.parametrize("cap", [60000, 1000])
def test_c5_architect_pattern_stays_within_ratio_3(cap):
    diff = _architect_pattern(cap, 30)
    assert len(_header_of(diff)) <= cap // 2
    assert _ratio(diff, cap) <= 3


def test_c5_alternating_51_line_and_1_line_hunks_ratio_le_3():
    cap = 1000
    hunks = []
    for i in range(30):
        hunks.append(_hunk(i, lines=51, width=8))
        hunks.append(_hunk(i, lines=1, width=8))
    diff = _file_diff(_header_for(cap // 2), hunks)
    assert len(_header_of(diff)) <= cap // 2
    assert _ratio(diff, cap) <= 3


def test_c5_fuzz_lossless_capped_and_ratio_le_3():
    import random

    rng = random.Random(2016)
    for _ in range(200):
        cap = rng.randint(400, 3000)
        header_size = rng.randint(100, cap // 2)
        hunks = []
        for i in range(rng.randint(1, 25)):
            lines = [f"@@ -{i} +{i} @@\n".encode()]
            for _ in range(rng.randint(1, 30)):
                lines.append(b"+" + b"z" * rng.randint(0, cap // 2 - 2) + b"\n")
            hunks.append(b"".join(lines))
        diff = _file_diff(_header_for(header_size), hunks)
        header = _header_of(diff)
        assert len(header) <= cap // 2
        if len(diff) <= cap:
            continue
        chunks, _ = chunk_diff(diff, cap)
        assert all(len(b) <= cap and b.startswith(header) for b, _ in chunks)
        assert header + b"".join(_strip_header(b, header) for b, _ in chunks) == diff
        assert sum(len(b) for b, _ in chunks) / len(diff) <= 3


# --------------------------------------------------------------------------- #
# read-context follows no link and reads the file it checked (#2735)          #
# --------------------------------------------------------------------------- #
_LINKED_TEXT = "TEXT BEHIND THE LINK\n"


def _init_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True, capture_output=True)


def _context_dir(root: Path) -> Path:
    _init_repo(root)
    folder = root / ".claudetmp" / "oversight"
    folder.mkdir(parents=True)
    return folder


def _swap_for_link(path: Path, root: Path) -> None:
    (root / "secret").write_text(_LINKED_TEXT)
    path.unlink()
    path.symlink_to(root / "secret")


def _read_context_process(
    root: Path, env: dict | None = None, repo: bool = True
) -> subprocess.CompletedProcess:
    if repo:
        _init_repo(root)
    # The timeout turns a blocking open into a failure.
    return subprocess.run(
        [sys.executable, "-I", str(_MOD_PATH), "read-context"],
        cwd=str(root),
        capture_output=True,
        timeout=30,
        env=child_env({**os.environ, **(env or {})}),
    )


def test_read_context_picks_the_highest_step_and_keeps_its_bytes(tmp_path):
    folder = _context_dir(tmp_path)
    (folder / "step9-panel-context.md").write_bytes(b"NINE\n")
    (folder / "step10-panel-context.md").write_bytes(b"TEN\r\n\xff\n")

    res = _read_context_process(tmp_path)

    assert (res.returncode, res.stdout) == (0, b"TEN\r\n\xff\n")
    assert b"step10-panel-context.md' (7 bytes)" in res.stderr


@pytest.mark.parametrize("present", [[], [".claudetmp"], [".claudetmp/oversight"]])
def test_read_context_exits_3_without_a_context_file(tmp_path, present):
    for folder in present:
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "step9-handoff.md").write_text("internal\n")

    res = _read_context_process(tmp_path)

    assert (res.returncode, res.stdout, res.stderr) == (3, b"", b"")


@pytest.mark.parametrize("linked", [".claudetmp", ".claudetmp/oversight"])
@pytest.mark.parametrize("target", ["empty", "dangling"])
def test_read_context_refuses_a_linked_folder_with_no_context(tmp_path, linked, target):
    if target == "empty":
        (tmp_path / "elsewhere" / "oversight").mkdir(parents=True)
    (tmp_path / linked).parent.mkdir(exist_ok=True)
    (tmp_path / linked).symlink_to(tmp_path / "elsewhere")

    res = _read_context_process(tmp_path)

    assert res.returncode == 2, res.stderr


@pytest.mark.parametrize("kind", ["fifo", "folder", "fifo-as-claudetmp"])
def test_read_context_refuses_what_is_not_a_regular_file(tmp_path, kind):
    if kind == "fifo-as-claudetmp":
        os.mkfifo(tmp_path / ".claudetmp")
    else:
        path = _context_dir(tmp_path) / "step9-panel-context.md"
        os.mkfifo(path) if kind == "fifo" else path.mkdir()

    res = _read_context_process(tmp_path)

    assert (res.returncode, res.stdout) == (2, b""), res.stderr


@pytest.mark.parametrize("kind", ["file", "folder"])
def test_read_context_prints_no_raw_escape_from_a_name(tmp_path, kind):
    path = _context_dir(tmp_path) / "step9\x1b[2J\\n-panel-context.md"
    path.write_text("x\n") if kind == "file" else path.mkdir()

    res = _read_context_process(tmp_path)

    assert res.returncode == (0 if kind == "file" else 2)
    assert b"\x1b" not in res.stderr
    assert b"\\x1b[2J" in res.stderr


def _after(monkeypatch, name: str, action) -> None:
    """Run `action` once, right after the first call to os.<name> returns."""
    real = getattr(os, name)
    done: list[bool] = []

    def wrapper(*args, **kwargs):
        result = real(*args, **kwargs)
        if not done:
            done.append(True)
            action()
        return result

    monkeypatch.setattr(panel_logic.os, name, wrapper)


def test_read_context_returns_the_file_it_checked_when_the_path_changes(
    tmp_path, monkeypatch, capsysbinary
):
    path = _context_dir(tmp_path) / "step9-panel-context.md"
    path.write_text("ORIGINAL\n")
    monkeypatch.chdir(tmp_path)
    _after(monkeypatch, "fstat", lambda: _swap_for_link(path, tmp_path))

    code = panel_logic.main(["read-context"])
    monkeypatch.undo()

    assert path.is_symlink()
    assert (code, capsysbinary.readouterr().out) == (0, b"ORIGINAL\n")


@pytest.mark.parametrize("change", ["linked", "removed"])
def test_read_context_refuses_a_file_changed_after_the_listing(
    tmp_path, monkeypatch, capsysbinary, change
):
    path = _context_dir(tmp_path) / "step9-panel-context.md"
    path.write_text("ORIGINAL\n")
    monkeypatch.chdir(tmp_path)
    action = (lambda: _swap_for_link(path, tmp_path)) if change == "linked" else path.unlink
    _after(monkeypatch, "listdir", action)

    code = panel_logic.main(["read-context"])
    monkeypatch.undo()

    out = capsysbinary.readouterr()
    assert (code, out.out) == (2, b"")
    assert _LINKED_TEXT.encode() not in out.err


@pytest.mark.parametrize("kind", ["file", "folder"])
def test_read_context_closes_every_descriptor(tmp_path, monkeypatch, capsysbinary, kind):
    path = _context_dir(tmp_path) / "step9-panel-context.md"
    path.write_text("x\n") if kind == "file" else path.mkdir()
    monkeypatch.chdir(tmp_path)
    opened = []
    real_open = os.open

    def tracking(*args, **kwargs):
        opened.append(real_open(*args, **kwargs))
        return opened[-1]

    monkeypatch.setattr(panel_logic.os, "open", tracking)
    panel_logic.main(["read-context"])
    monkeypatch.undo()

    assert len(opened) == 3
    for fd in opened:
        with pytest.raises(OSError):
            os.fstat(fd)


# --------------------------------------------------------------------------- #
# read-context refuses a context folder that git tracks (#2735)               #
# --------------------------------------------------------------------------- #
_COMMITTED_TEXT = "TEXT A PR COMMITTED\n"


def _force_add(root: Path, path: str) -> None:
    (root / ".gitignore").write_text(".claudetmp/\n")
    subprocess.run(["git", "add", "-f", path], cwd=str(root), check=True, capture_output=True)


def _assert_refused(res: subprocess.CompletedProcess, reason: bytes) -> None:
    assert (res.returncode, res.stdout) == (2, b""), res.stderr
    assert reason in res.stderr


@pytest.mark.parametrize("env", [{}, {"GIT_LITERAL_PATHSPECS": "1"}], ids=["plain", "literal"])
@pytest.mark.parametrize("folder", [".claudetmp", ".ClaudeTmp"])
def test_read_context_refuses_a_committed_context_file(tmp_path, folder, env):
    _init_repo(tmp_path)
    path = tmp_path / folder / "oversight" / "step9-panel-context.md"
    path.parent.mkdir(parents=True)
    path.write_text(_COMMITTED_TEXT)
    _force_add(tmp_path, f"{folder}/oversight/step9-panel-context.md")

    res = _read_context_process(tmp_path, env=env)

    _assert_refused(res, f"git tracks '{folder}/oversight/step9-panel-context.md'".encode())


def test_read_context_refuses_a_context_folder_committed_as_a_repository(tmp_path):
    (_context_dir(tmp_path) / "step9-panel-context.md").write_text(_COMMITTED_TEXT)
    nested = tmp_path / ".claudetmp"
    _init_repo(nested)
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    for args in (["add", "-A"], [*identity, "commit", "-q", "-m", "nested"]):
        subprocess.run(["git", *args], cwd=str(nested), check=True, capture_output=True)
    _force_add(tmp_path, ".claudetmp")

    res = _read_context_process(tmp_path)

    _assert_refused(res, b"git tracks '.claudetmp'")


def test_read_context_refuses_a_tracked_folder_with_no_context_file(tmp_path):
    _init_repo(tmp_path)
    (tmp_path / ".claudetmp").mkdir()
    (tmp_path / ".claudetmp" / "a\x1b[2J").write_text("x\n")
    _force_add(tmp_path, ".claudetmp")

    res = _read_context_process(tmp_path)

    _assert_refused(res, b"\\x1b[2J")
    assert b"\x1b" not in res.stderr


@pytest.mark.parametrize("env", [{}, {"GIT_LITERAL_PATHSPECS": "1"}], ids=["plain", "literal"])
def test_read_context_loads_an_untracked_ignored_file(tmp_path, env):
    (_context_dir(tmp_path) / "step9-panel-context.md").write_text("SIGNALS\n")
    (tmp_path / "tracked.txt").write_text("x\n")
    _force_add(tmp_path, "tracked.txt")

    res = _read_context_process(tmp_path, env=env)

    assert (res.returncode, res.stdout) == (0, b"SIGNALS\n"), res.stderr


@pytest.mark.parametrize(
    "case, reason",
    [
        ("no-repository", b"git ls-files failed (exit 128)"),
        ("no-git", b"git could not be run"),
        ("git-not-executable", b"git could not be run"),
        ("git-killed", b"git ls-files failed (exit -9)"),
    ],
)
def test_read_context_refuses_when_git_cannot_answer(tmp_path, case, reason):
    root = tmp_path / "work"
    (root / ".claudetmp" / "oversight").mkdir(parents=True)
    (root / ".claudetmp" / "oversight" / "step9-panel-context.md").write_text("SIGNALS\n")
    env = {"GIT_CEILING_DIRECTORIES": str(tmp_path)}
    if case != "no-repository":
        env["PATH"] = str(tmp_path / "bin")
    if case in ("git-not-executable", "git-killed"):
        stub = tmp_path / "bin" / "git"
        stub.parent.mkdir()
        # A signal gives a negative code and no output, like a clean answer.
        stub.write_text("#!/bin/sh\nkill -9 $$\n")
        stub.chmod(0o755 if case == "git-killed" else 0o644)

    res = _read_context_process(root, env=env, repo=False)

    _assert_refused(res, reason)


def test_read_context_refuses_when_git_does_not_answer_in_time(tmp_path, monkeypatch, capsysbinary):
    (_context_dir(tmp_path) / "step9-panel-context.md").write_text("SIGNALS\n")
    monkeypatch.chdir(tmp_path)
    waited = []

    def hang(cmd, **kwargs):
        waited.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(panel_logic.subprocess, "run", hang)
    code = panel_logic.main(["read-context"])
    monkeypatch.undo()

    out = capsysbinary.readouterr()
    assert (code, out.out, waited) == (2, b"", [30])
    assert b"git did not answer in 30 seconds" in out.err
