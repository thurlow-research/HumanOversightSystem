"""Tests for scripts/oversight/second_review_logic.py — second-review logic (SPEC-331).

These exercise the PURE public interface (select_reviewers, classify_prose,
aggregate_verdicts) with synthetic content strings — no subprocess, network, or
file I/O, and no live model run (architect binding 5/6).

Coverage:
  AC1 — reviewer selection (score-only, tier-floor, below-both, boundary equality).
  AC2 — verdict aggregation (approve + request_changes/high → request_changes/high/1).
  AC3 — prose classification (must-fix, no-issues, unrecognizable).
  AC4 — error precedence + empty reviewer list → error (binding 4).
"""

from __future__ import annotations

import builtins
import hashlib
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

_MOD_PATH = Path(__file__).resolve().parents[2] / "scripts" / "oversight" / "second_review_logic.py"
_spec = importlib.util.spec_from_file_location("second_review_logic", _MOD_PATH)
# spec_from_file_location returns ModuleSpec | None, and .loader is Loader | None;
# both are None only if the module is missing or unloadable, which is a broken
# checkout rather than a test failure — assert so mypy sees the narrowing and the
# failure mode names itself instead of surfacing as an AttributeError.
assert _spec is not None and _spec.loader is not None, f"cannot load {_MOD_PATH}"
second_review_logic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(second_review_logic)

select_reviewers = second_review_logic.select_reviewers
classify_prose = second_review_logic.classify_prose
aggregate_verdicts = second_review_logic.aggregate_verdicts
digest_validators = second_review_logic.digest_validators


# Convenience: a valid second-review output-file header (the "## " sections are
# what get parsed; the header lines are ignored by aggregation but present in
# real files).
_HEADER = (
    "# Second Review — Step 3\n"
    "Score: 0.67 | Timestamp: 20260617T000000\n"
    "verdict: pending\n"
    "highest_severity: none\n"
    "unresolved_findings: 0\n"
    "agy_threshold: 0.30 | codex_threshold: 0.55\n\n"
)


def _section(name: str, payload: str) -> str:
    """Render one reviewer section with a fenced JSON (or prose) body."""
    return f"## {name}\n```json\n{payload}\n```\n\n"


# --------------------------------------------------------------------------- #
# AC1 — reviewer selection                                                    #
# --------------------------------------------------------------------------- #
def test_ac1a_score_only_agy_fires():
    assert select_reviewers(0.45, "", 0.30, 0.55) == (True, False)


def test_ac1b_high_tier_forces_both():
    assert select_reviewers(0.20, "HIGH", 0.30, 0.55) == (True, True)


def test_ac1c_low_tier_below_thresholds_neither():
    assert select_reviewers(0.20, "LOW", 0.30, 0.55) == (False, False)


def test_medium_tier_floor_forces_agy_only():
    assert select_reviewers(0.0, "medium", 0.30, 0.55) == (True, False)


def test_critical_tier_floor_forces_both():
    assert select_reviewers(0.0, "CRITICAL", 0.30, 0.55) == (True, True)


def test_threshold_boundary_is_inclusive():
    # score == agy_threshold fires agy (>= is inclusive).
    assert select_reviewers(0.30, "", 0.30, 0.55) == (True, False)
    assert select_reviewers(0.55, "", 0.30, 0.55) == (True, True)


def test_tier_whitespace_and_case_tolerated():
    assert select_reviewers(0.0, "  high  ", 0.30, 0.55) == (True, True)


# --------------------------------------------------------------------------- #
# AC3 — prose classification                                                  #
# --------------------------------------------------------------------------- #
def test_ac3a_must_fix_is_request_changes():
    assert classify_prose("This has a must-fix problem in the handler.") == "request_changes"


def test_ac3b_no_issues_found_is_approve():
    assert classify_prose("Reviewed the diff: no issues found.") == "approve"


def test_ac3c_unrecognizable_is_unparseable():
    assert classify_prose("The weather today is pleasant and sunny.") == "unparseable"


def test_prose_branch_order_critical_beats_approve():
    # Body with both "critical" and "approve" → request_changes (risk/blocking
    # checks precede the approve check).
    assert classify_prose("A critical bug here, but otherwise I approve.") == "request_changes"


def test_prose_risk_low_is_approve():
    assert classify_prose("Risk: low — minor nit only.") == "approve"


def test_prose_risk_high_is_request_changes():
    assert classify_prose("Risk: high — auth bypass.") == "request_changes"


# --------------------------------------------------------------------------- #
# AC2 — verdict aggregation                                                    #
# --------------------------------------------------------------------------- #
def test_ac2_approve_plus_request_changes_high():
    content = (
        _HEADER
        + _section("agy — Correctness", '{"reviewer":"agy","findings":[],"verdict":"approve"}')
        + _section(
            "codex — Security",
            '{"reviewer":"codex","verdict":"request_changes",'
            '"findings":[{"severity":"high","finding":"x"}]}',
        )
    )
    result = aggregate_verdicts(content)
    assert result == {
        "verdict": "request_changes",
        "highest_severity": "high",
        "unresolved_findings": 1,
    }


# --------------------------------------------------------------------------- #
# AC4 — error precedence + empty reviewer list                                #
# --------------------------------------------------------------------------- #
def test_ac4_error_precedence_over_request_changes():
    content = (
        _HEADER
        + _section("agy — Correctness", '{"reviewer":"agy","verdict":"error","findings":[]}')
        + _section(
            "codex — Security",
            '{"reviewer":"codex","verdict":"request_changes",'
            '"findings":[{"severity":"critical","finding":"x"}]}',
        )
    )
    assert aggregate_verdicts(content)["verdict"] == "error"


def test_empty_reviewer_list_is_error():
    # Only the header, no ## agy / ## codex sections.
    assert aggregate_verdicts(_HEADER) == {
        "verdict": "error",
        "highest_severity": "none",
        "unresolved_findings": 0,
    }


def test_skipped_section_ignored():
    content = (
        _HEADER
        + "## agy — SKIPPED\n\n"
        + _section("codex — Security", '{"reviewer":"codex","findings":[],"verdict":"approve"}')
    )
    assert aggregate_verdicts(content)["verdict"] == "approve"


def test_unparseable_precedence_below_error_above_approve():
    content = (
        _HEADER
        + _section("agy — Correctness", "The weather is sunny and pleasant today.")
        + _section("codex — Security", '{"reviewer":"codex","findings":[],"verdict":"approve"}')
    )
    assert aggregate_verdicts(content)["verdict"] == "unparseable"


def test_severity_walk_counts_critical_and_high():
    content = _HEADER + _section(
        "agy — Correctness",
        '{"reviewer":"agy","verdict":"request_changes","findings":['
        '{"severity":"critical","finding":"a"},{"severity":"critical","finding":"b"}]}',
    )
    result = aggregate_verdicts(content)
    assert result["unresolved_findings"] == 2
    assert result["highest_severity"] == "critical"


def test_empty_body_section_is_error():
    # A reviewer section with an empty fenced body → error ("empty" branch).
    content = _HEADER + "## agy — Correctness\n```json\n\n```\n\n"
    assert aggregate_verdicts(content)["verdict"] == "error"


def test_fenced_body_json_parses():
    content = _HEADER + _section(
        "codex — Security",
        '{"reviewer":"codex","verdict":"approve","findings":[]}',
    )
    assert aggregate_verdicts(content)["verdict"] == "approve"


# --------------------------------------------------------------------------- #
# #1737 — a verdict-less JSON body must never default to approve             #
# --------------------------------------------------------------------------- #
def test_verdict_less_review_shaped_body_is_unparseable_not_approve():
    """A JSON body that parses and carries findings but no recognizable
    `verdict` key answered the review — just not in the exact expected shape.
    That is `unparseable` (preserved for a human), never a silent `approve`."""
    content = _HEADER + _section(
        "agy — Correctness",
        '{"reviewer":"agy","findings":[{"severity":"medium","finding":"x"}]}',
    )
    result = aggregate_verdicts(content)
    assert result["verdict"] == "unparseable"
    assert result["highest_severity"] == "medium"


def test_verdict_less_non_review_shaped_body_is_error_not_approve():
    """A JSON body that parses but has neither `verdict` nor `findings`/
    `attacks` is exactly the shape of an unsalvaged agy status envelope
    (conversation_id/status/response/usage). Defense-in-depth: even fed
    directly here (bypassing salvage_review_json entirely), this must never
    read as a clean pass."""
    content = _HEADER + _section(
        "agy — Correctness",
        '{"conversation_id":"x","status":"SUCCESS","response":"{}","usage":{}}',
    )
    assert aggregate_verdicts(content)["verdict"] == "error"


def test_unsalvaged_envelope_fed_directly_is_error_not_approve():
    """The exact real-world envelope shape (#1737) — if it ever reached this
    layer unsalvaged — must aggregate to `error`, never `approve`."""
    import json as _json

    envelope = _json.dumps(
        {
            "conversation_id": "abc",
            "status": "SUCCESS",
            "response": _json.dumps({"verdict": "request_changes", "findings": []}),
            "duration_seconds": 1.0,
            "num_turns": 1,
            "usage": {},
        }
    )
    content = _HEADER + _section("agy — Correctness", envelope)
    assert aggregate_verdicts(content)["verdict"] == "error"


def test_recognized_approve_verdict_still_approves():
    """Regression: a well-formed `{"verdict":"approve", ...}` body is
    unaffected by the #1737 tightening."""
    content = _HEADER + _section(
        "agy — Correctness", '{"reviewer":"agy","verdict":"approve","findings":[]}'
    )
    assert aggregate_verdicts(content)["verdict"] == "approve"


# --------------------------------------------------------------------------- #
# #1737 test-unit review — severity value edge cases (unexpected casing/type) #
# --------------------------------------------------------------------------- #
def test_mixed_case_severity_is_normalized():
    """A finding severity of 'HIGH' (uppercase — a real vendor formatting
    variance, not just 'high') must still be recognized as high, not silently
    treated as an unrecognized/low severity."""
    content = _HEADER + _section(
        "agy — Correctness",
        json.dumps(
            {"verdict": "request_changes", "findings": [{"severity": "HIGH", "finding": "x"}]}
        ),
    )
    result = aggregate_verdicts(content)
    assert result["highest_severity"] == "high"
    assert result["unresolved_findings"] == 1


def test_non_string_severity_does_not_crash_and_is_not_treated_as_high():
    """A finding whose `severity` is a non-string (e.g. an integer some
    malformed reviewer output could produce) must not crash the aggregator —
    it degrades safely to an unrecognized/`none` severity rather than raising,
    since `_SEV_RANK` only recognizes canonical string severities."""
    content = _HEADER + _section(
        "agy — Correctness",
        json.dumps({"verdict": "request_changes", "findings": [{"severity": 5, "finding": "x"}]}),
    )
    result = aggregate_verdicts(content)  # must not raise
    assert result["verdict"] == "request_changes"
    assert result["highest_severity"] == "none"
    assert result["unresolved_findings"] == 0


# --------------------------------------------------------------------------- #
# #1737 security review — severity/verdict whitespace normalization (Medium) #
# --------------------------------------------------------------------------- #
def test_leading_whitespace_severity_is_normalized():
    """A finding severity of ' critical' (leading space — a real vendor
    formatting variance) must still rank as critical, not fall to
    unrecognized/'none' — an un-.strip()'d comparison let this through
    create_finding_issues's `sev not in ("critical","high")` check too,
    silently skipping issue creation for a real critical finding."""
    content = _HEADER + _section(
        "agy — Correctness",
        json.dumps(
            {"verdict": "request_changes", "findings": [{"severity": " critical", "finding": "x"}]}
        ),
    )
    result = aggregate_verdicts(content)
    assert result["highest_severity"] == "critical"
    assert result["unresolved_findings"] == 1


def test_verdict_casing_and_whitespace_is_normalized():
    """`"Request_Changes"` (mixed case) and `" request_changes "` (padded)
    must both still be recognized as the canonical `request_changes` verdict.
    An exact-match comparison downgraded a hard block (exit 2) to a soft
    `unparseable` warning (exit 0) purely on casing/whitespace."""
    for raw_verdict in ("Request_Changes", " request_changes ", "REQUEST_CHANGES"):
        content = _HEADER + _section(
            "agy — Correctness", json.dumps({"verdict": raw_verdict, "findings": []})
        )
        result = aggregate_verdicts(content)
        assert result["verdict"] == "request_changes", f"raw_verdict={raw_verdict!r}"


def test_verdict_approve_casing_is_normalized():
    content = _HEADER + _section(
        "agy — Correctness", json.dumps({"verdict": " Approve ", "findings": []})
    )
    assert aggregate_verdicts(content)["verdict"] == "approve"


# --------------------------------------------------------------------------- #
# #1737 security review — malformed findings must not crash (Low)           #
# --------------------------------------------------------------------------- #
def test_non_dict_finding_entry_does_not_crash():
    """A bare string in the findings list (`["not a dict"]`) must not raise
    AttributeError out of `_aggregate_full` — it degrades to unknown severity
    and is never counted as a NEW critical/high finding."""
    content = _HEADER + _section(
        "agy — Correctness",
        json.dumps({"verdict": "request_changes", "findings": ["not a dict"]}),
    )
    result = aggregate_verdicts(content)  # must not raise
    assert result["verdict"] == "request_changes"
    assert result["highest_severity"] == "none"
    assert result["unresolved_findings"] == 0


def test_null_findings_does_not_crash():
    content = _HEADER + _section(
        "agy — Correctness", json.dumps({"verdict": "request_changes", "findings": None})
    )
    result = aggregate_verdicts(content)  # must not raise
    assert result["verdict"] == "request_changes"
    assert result["unresolved_findings"] == 0


def test_non_list_findings_does_not_crash():
    content = _HEADER + _section(
        "agy — Correctness", json.dumps({"verdict": "request_changes", "findings": "oops"})
    )
    result = aggregate_verdicts(content)  # must not raise
    assert result["verdict"] == "request_changes"
    assert result["unresolved_findings"] == 0


def test_mixed_valid_and_malformed_findings_still_counts_the_valid_one():
    """Fail-closed direction: a malformed entry must not suppress a genuine
    critical/high finding sitting alongside it in the same list."""
    content = _HEADER + _section(
        "agy — Correctness",
        json.dumps(
            {
                "verdict": "request_changes",
                "findings": ["not a dict", {"severity": "critical", "finding": "real one"}, None],
            }
        ),
    )
    result = aggregate_verdicts(content)
    assert result["highest_severity"] == "critical"
    assert result["unresolved_findings"] == 1


# --------------------------------------------------------------------------- #
# #1737 security review — an aggregation crash must write `error`, never    #
# leave the artifact at its `verdict: pending` default (Low, defence-in-depth)#
# --------------------------------------------------------------------------- #
def test_cmd_aggregate_crash_writes_error_verdict_not_pending(tmp_path, monkeypatch):
    def _boom(content):
        raise RuntimeError("synthetic aggregation crash")

    monkeypatch.setattr(second_review_logic, "_aggregate_full", _boom)
    f = tmp_path / "out.md"
    f.write_text(_HEADER)
    rc = second_review_logic.main(["aggregate", "--file", str(f)])
    assert rc == 0
    text = f.read_text()
    assert "verdict: error" in text
    assert "verdict: pending" not in text


# --------------------------------------------------------------------------- #
# #982 — prose reviewer report with its own "## " headings must not truncate  #
# --------------------------------------------------------------------------- #
def test_prose_report_with_internal_headings_not_truncated():
    """A prose reviewer report (agy returned markdown, not JSON) whose body has
    its own '## ' headings must be classified in full — the must-fix content
    below the model's first heading must NOT be silently dropped (#982, the #113
    degradation path). Previously the naïve '^## ' split truncated the reviewer
    section at '## Critical Issues', leaving only the 'Looks good' preamble →
    approve."""
    prose = "Looks good overall.\n" "## Critical Issues\n" "- must-fix: SQL injection in views.py\n"
    content = _HEADER + _section("agy — Correctness", prose)
    result = aggregate_verdicts(content)
    assert result["verdict"] == "request_changes"
    assert result["highest_severity"] == "critical"


def test_advisory_block_after_reviewer_does_not_corrupt_json():
    """A '## [ADVISORY]' block the shell appends AFTER a reviewer section (a
    top-level, outside-fence header) is not a reviewer and must not be pulled
    into the preceding reviewer's fenced JSON body (fence-aware split guard for
    the #982 fix — greedy fence extraction must still see only the reviewer's
    own JSON)."""
    content = (
        _HEADER
        + _section("agy — Correctness", '{"reviewer":"agy","verdict":"approve","findings":[]}')
        + "## [ADVISORY] Full-context request — diff-centric mode (SPEC-379)\n"
        + "```\n[ADVISORY] Reviewer requested full-repository context.\n```\n\n"
    )
    assert aggregate_verdicts(content)["verdict"] == "approve"


# --------------------------------------------------------------------------- #
# ADR-1683 D-3 — validator-summary digest (three-tier degradation)            #
# --------------------------------------------------------------------------- #
def _make_summary(n_results: int, raw_value_len: int = 0, error_len: int = 0) -> dict:
    """A synthetic validators/summary.json shaped like the real thing (13
    dimensions in production; arbitrary count here to control serialized
    size). `raw_value_len` / `error_len` pad specific fields to force a
    tier to exceed the 16,384-byte cap."""
    results = []
    for i in range(n_results):
        results.append(
            {
                "dimension": f"dim{i}",
                "score": 0.5,
                "weight": 0.1,
                "tier_floor": None,
                "error": ("e" * error_len) if error_len else None,
                "raw_value": {"blob": "x" * raw_value_len} if raw_value_len else {"ok": True},
                "evidence": [{"file": "a.py", "line": 1, "message": "m", "severity": "low"}] * 2,
                "findings": [{"severity": "low", "file": "a.py", "line": 1, "message": "m"}],
                "checklist_items": ["c1", "c2"],
            }
        )
    return {
        "composite_score": 0.42,
        "tier": "MEDIUM",
        "validator_count": n_results,
        "successful_validators": n_results,
        "results": results,
    }


def test_digest_tier1_used_when_within_cap():
    """A small summary fits tier 1 (full per-validator scores/weights/floors +
    evidence/finding/checklist COUNTS) with no degradation and no stderr line."""
    digest, stderr_lines = digest_validators(_make_summary(3, raw_value_len=50))
    assert digest["_digest_tier"] == 1
    assert stderr_lines == []
    assert digest["results"][0]["raw_value"] == {"blob": "x" * 50}
    assert digest["results"][0]["evidence_count"] == 2
    assert digest["results"][0]["finding_count"] == 1
    assert digest["results"][0]["checklist_count"] == 2
    json.loads(json.dumps(digest))


def test_digest_degrades_to_tier2_at_the_16384_byte_boundary():
    """Tier 1 exceeds the cap (large `raw_value`s) -> tier 2 drops `raw_value`
    per validator and fits; exactly one degradation line is printed."""
    digest, stderr_lines = digest_validators(_make_summary(10, raw_value_len=3000))
    assert digest["_digest_tier"] == 2
    assert len(stderr_lines) == 1
    assert "tier 2" in stderr_lines[0]
    assert "16384" in stderr_lines[0]
    assert "raw_value" not in digest["results"][0]
    assert digest["results"][0]["dimension"] == "dim0"
    json.loads(json.dumps(digest))


def test_digest_degrades_to_tier3_when_tier2_also_exceeds_cap():
    """Even with `raw_value` dropped, enough validators (large `error` text)
    still exceed the cap -> tier 3 drops all per-validator detail down to a
    bare `dimension: score` map. Two degradation lines are printed (2, then 3)."""
    digest, stderr_lines = digest_validators(_make_summary(120, error_len=250))
    assert digest["_digest_tier"] == 3
    assert len(stderr_lines) == 2
    assert "tier 2" in stderr_lines[0]
    assert "tier 3" in stderr_lines[1]
    assert "results" not in digest
    assert digest["scores"] == {f"dim{i}": 0.5 for i in range(120)}
    json.loads(json.dumps(digest))


def test_digest_never_carries_evidence_findings_or_checklist_arrays():
    """D-3's whole point: the anchoring content (evidence/findings/checklist
    arrays — file:line:message pointers) must never survive into the prompt,
    at ANY tier — only aggregate counts (tier 1/2) or nothing (tier 3)."""
    for summary, expect_tier in (
        (_make_summary(3, raw_value_len=10), 1),
        (_make_summary(10, raw_value_len=3000), 2),
        (_make_summary(120, error_len=250), 3),
    ):
        digest, _ = digest_validators(summary)
        assert digest["_digest_tier"] == expect_tier
        blob = json.dumps(digest)
        assert '"evidence"' not in blob, blob
        assert '"findings"' not in blob, blob
        assert '"checklist_items"' not in blob, blob


def test_digest_carries_tier_and_note_and_is_valid_json_at_every_tier():
    for summary in (
        _make_summary(3, raw_value_len=10),
        _make_summary(10, raw_value_len=3000),
        _make_summary(120, error_len=250),
    ):
        digest, _ = digest_validators(summary)
        assert digest["_digest_tier"] in (1, 2, 3)
        assert digest["_digest_note"]
        json.loads(json.dumps(digest))


# ── digest-validators CLI shim: never take run_second_review.sh down with it ──


def _run_digest_cli(tmp_path, raw_text, capsys):
    """Invoke the `digest-validators` subcommand against a file holding
    `raw_text`, returning (exit_code, stdout, stderr)."""
    f = tmp_path / "summary.json"
    f.write_text(raw_text, encoding="utf-8")
    rc = second_review_logic.main(["digest-validators", "--file", str(f)])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def test_digest_cli_exits_zero_on_json_that_parses_but_is_not_an_object(tmp_path, capsys):
    """A summary.json that is valid JSON but not an object (a list, or `null`)
    must not reach _digest_tier1's .get() and raise. The shell assigns this via
    VALIDATOR_DIGEST=$(python3 ...) under `set -euo pipefail`, so a non-zero
    exit here kills the whole second review — the exact silent-disable class
    #1683 exists to remove. Degrade to an empty digest instead, as a missing
    file already did."""
    for payload in ("[]", '["a", "b"]', "null", '"a string"', "42"):
        rc, out, _ = _run_digest_cli(tmp_path, payload, capsys)
        assert rc == 0, f"payload={payload!r} exited {rc}"
        assert out == "", f"payload={payload!r} printed {out!r}"


def test_digest_cli_exits_zero_on_unparseable_and_missing_input(tmp_path, capsys):
    """The pre-existing read/parse guard still holds."""
    rc, out, _ = _run_digest_cli(tmp_path, "{not json", capsys)
    assert rc == 0 and out == ""

    rc = second_review_logic.main(["digest-validators", "--file", str(tmp_path / "absent.json")])
    assert rc == 0 and capsys.readouterr().out == ""


def test_digest_cli_prints_a_digest_for_a_well_formed_object(tmp_path, capsys):
    """The guard must not swallow the happy path."""
    rc, out, err = _run_digest_cli(tmp_path, json.dumps(_make_summary(3, raw_value_len=50)), capsys)
    assert rc == 0
    assert json.loads(out)["_digest_tier"] == 1
    assert err == "", "the happy path must not emit a degradation line"


def test_digest_cli_names_the_cause_on_stderr_when_input_is_not_an_object(tmp_path, capsys):
    """Exiting 0 must not mean degrading silently. The non-dict branch drops the
    entire validator digest from the reviewer prompt; without a stderr line that
    loss is invisible, which is the same silent-loss-of-review-context class
    #1683 exists to remove, arriving by a third route. Also keeps true the claim
    run_second_review.sh makes in its own comment above the call."""
    for payload, typename in (("[]", "list"), ("null", "NoneType"), ("42", "int")):
        rc, out, err = _run_digest_cli(tmp_path, payload, capsys)
        assert rc == 0 and out == ""
        assert err.strip(), f"payload={payload!r} degraded silently"
        assert typename in err, f"payload={payload!r} stderr did not name the type: {err!r}"
        assert "empty validator summary" in err, err


def test_digest_cli_names_the_cause_on_stderr_when_input_cannot_be_read(tmp_path, capsys):
    """Same guarantee for the read/parse branch — and for any future bug inside
    digest_validators(), which now sits inside this try and would otherwise
    degrade to silent-empty."""
    rc, out, err = _run_digest_cli(tmp_path, "{not json", capsys)
    assert rc == 0 and out == ""
    assert "JSONDecodeError" in err or "ValueError" in err, err
    assert "empty validator summary" in err, err

    rc = second_review_logic.main(["digest-validators", "--file", str(tmp_path / "absent.json")])
    captured = capsys.readouterr()
    assert rc == 0 and captured.out == ""
    assert "FileNotFoundError" in captured.err, captured.err


def test_degradation_lines_name_the_artifact_they_actually_measured():
    """The tier-2/tier-3 stderr lines report the size of the tier-1/tier-2
    DIGEST, not of the full summary. Calling either 'full summary' makes an
    operator under-read the real overage on a path the ADR added specifically
    to be trustworthy."""
    _, lines = digest_validators(_make_summary(120, error_len=250))
    assert "tier 1 digest" in lines[0], lines[0]
    assert "tier 2 digest" in lines[1], lines[1]
    assert "full summary" not in " ".join(lines)


# ── #1718 — assess_consumption ───────────────────────────────────────────────

assess_consumption = second_review_logic.assess_consumption
_T = 6.0


def _meta(input_tokens, cache=None, num_turns=None):
    usage = {"input_tokens": input_tokens}
    if cache is not None:
        usage["cache_read_tokens"] = cache
    meta = {"usage": usage}
    if num_turns is not None:
        meta["num_turns"] = num_turns
    return meta


def test_consumption_verified_at_four_bytes_per_token():
    r = assess_consumption(400_000, _meta(100_000), _T)
    assert r["status"] == "verified"
    assert r["bytes_per_token"] == 4.0
    assert set(r) == {
        "status",
        "prompt_bytes",
        "input_tokens",
        "cache_read_tokens",
        "consumed_tokens",
        "bytes_per_token",
        "threshold",
        "num_turns",
        "reason",
    }


def test_consumption_not_consumed_for_the_measured_1718_case():
    r = assess_consumption(793_000, _meta(68_000), _T)
    assert r["status"] == "not_consumed"
    assert round(r["bytes_per_token"], 1) == 11.7


def test_consumption_threshold_boundary():
    assert assess_consumption(600, _meta(100), _T)["status"] == "verified"
    assert assess_consumption(60_001, _meta(10_000), _T)["status"] == "not_consumed"


def test_consumption_cache_both_readings_over_is_not_consumed():
    r = assess_consumption(1_000_000, _meta(100_000, cache=50_000), _T)
    assert r["status"] == "not_consumed"
    assert r["consumed_tokens"] == 150_000


def test_consumption_cache_readings_disagree_is_unverified():
    # generous 900k/150k = 6.0 (<= T) but input-only 900k/100k = 9.0 (> T)
    r = assess_consumption(900_000, _meta(100_000, cache=50_000), _T)
    assert r["status"] == "unverified"
    assert r["reason"] == "cache_semantics_unmeasured"


def test_consumption_cache_both_readings_under_is_verified():
    assert assess_consumption(400_000, _meta(100_000, cache=50_000), _T)["status"] == "verified"


def test_consumption_multi_turn_under_threshold_is_unverified():
    r = assess_consumption(400_000, _meta(100_000, num_turns=3), _T)
    assert r["status"] == "unverified" and r["reason"] == "multi_turn"


def test_consumption_multi_turn_over_threshold_is_still_not_consumed():
    assert assess_consumption(793_000, _meta(68_000, num_turns=3), _T)["status"] == "not_consumed"


def test_consumption_bool_num_turns_is_ignored():
    assert assess_consumption(400_000, _meta(100_000, num_turns=True), _T)["status"] == "verified"


def test_consumption_invalid_input_tokens_fail_closed():
    for bad in (0, True, "68000", -4, 1.5):
        assert assess_consumption(400_000, _meta(bad), _T)["status"] == "invalid_usage", bad


def test_consumption_negative_or_garbage_cache_is_invalid():
    assert assess_consumption(400_000, _meta(100_000, cache=-1), _T)["status"] == "invalid_usage"
    assert assess_consumption(400_000, _meta(100_000, cache="x"), _T)["status"] == "invalid_usage"


def test_consumption_no_usage_is_unverified():
    for meta in ({}, {"usage": None}, {"usage": {"output_tokens": 5}}, {"usage": []}):
        r = assess_consumption(400_000, meta, _T)
        assert r["status"] == "unverified" and r["reason"] == "no_usage", meta


def test_consumption_no_prompt_bytes_is_unverified():
    for nbytes in (0, -5, True, None):
        r = assess_consumption(nbytes, _meta(100_000), _T)
        assert r["status"] == "unverified" and r["reason"] == "no_prompt_bytes", nbytes
        assert r["bytes_per_token"] is None and r["consumed_tokens"] == 100_000


def test_consumption_threshold_clamp_is_lower_only():
    resolve = second_review_logic.resolve_threshold
    assert resolve("9.0")[0] == 6.0 and resolve("9.0")[1]
    assert resolve("3.0") == (3.0, "")
    assert resolve("")[0] == 6.0 and resolve("")[1] == ""
    for bad in ("abc", "nan", "inf", "1.0", "-3"):
        assert resolve(bad)[0] == 6.0 and resolve(bad)[1], bad


def _run_consumption_cli(tmp_path, capsys, meta_text, prompt_bytes, extra=()):
    meta = tmp_path / "meta.json"
    if meta_text is not None:
        meta.write_text(meta_text)
    rc = second_review_logic.main(
        ["consumption", "--prompt-bytes", str(prompt_bytes), "--metadata-file", str(meta), *extra]
    )
    out = capsys.readouterr().out
    return rc, json.loads(out)


def test_consumption_cli_exit_codes(tmp_path, capsys):
    rc, r = _run_consumption_cli(tmp_path, capsys, json.dumps(_meta(100_000)), 400_000)
    assert (rc, r["status"]) == (0, "verified")
    rc, r = _run_consumption_cli(tmp_path, capsys, "{}", 400_000)
    assert (rc, r["status"]) == (0, "unverified")
    rc, r = _run_consumption_cli(tmp_path, capsys, json.dumps(_meta(68_000)), 793_000)
    assert (rc, r["status"]) == (1, "not_consumed")
    rc, r = _run_consumption_cli(tmp_path, capsys, json.dumps(_meta(0)), 400_000)
    assert (rc, r["status"]) == (1, "invalid_usage")


def test_consumption_cli_missing_or_garbage_metadata_is_unverified(tmp_path, capsys):
    rc, r = _run_consumption_cli(tmp_path, capsys, None, 400_000)
    assert (rc, r["status"]) == (0, "unverified")
    rc, r = _run_consumption_cli(tmp_path, capsys, "{not json", 400_000)
    assert (rc, r["status"]) == (0, "unverified")
    rc, r = _run_consumption_cli(tmp_path, capsys, "[1,2]", 400_000)
    assert (rc, r["status"]) == (0, "unverified")


def test_consumption_cli_threshold_override(tmp_path, capsys):
    meta = json.dumps(_meta(100_000))
    rc, r = _run_consumption_cli(tmp_path, capsys, meta, 400_000, ("--max-bytes-per-token", "3.0"))
    assert (rc, r["status"], r["threshold"]) == (1, "not_consumed", 3.0)
    rc, r = _run_consumption_cli(tmp_path, capsys, meta, 700_000, ("--max-bytes-per-token", "9.0"))
    assert (rc, r["status"], r["threshold"]) == (1, "not_consumed", 6.0)


def test_consumption_non_scalar_vendor_values_are_dropped():
    """CWE-74: nothing non-int from vendor output survives into the result."""
    forged = {"a": "```json"}
    meta = {"num_turns": forged, "usage": {"input_tokens": forged, "cache_read_tokens": "```"}}
    r = assess_consumption(1000, meta, _T)
    assert r["num_turns"] is None and r["input_tokens"] is None
    meta["usage"] = {"input_tokens": 100, "cache_read_tokens": ["```"]}
    r = assess_consumption(1000, meta, _T)
    assert r["num_turns"] is None and r["cache_read_tokens"] is None
    assert "`" not in json.dumps(r)


# --------------------------------------------------------------------------- #
# #2036 — ledger-aware aggregation (JSON sections only)                       #
# --------------------------------------------------------------------------- #
_validation_logic = second_review_logic._load_validation_logic()


def _rc(findings=None, attacks=None, verdict="request_changes") -> str:
    body: dict = {"verdict": verdict}
    if findings is not None:
        body["findings"] = findings
    if attacks is not None:
        body["attacks"] = attacks
    return json.dumps(body)


def _blk(file="a.py", cls="CWE-20", severity="high") -> dict:
    return {"severity": severity, "file": file, "category": cls, "finding": "x"}


def _seen(tmp_path, *entries) -> set:
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return _validation_logic.load_ledger(str(ledger))


def _agg(payload: str, seen, name="agy") -> dict:
    return aggregate_verdicts(_HEADER + _section(name, payload), seen)


def _entry(disposition, files=("a.py",), cls="CWE-20") -> dict:
    return {"files": list(files), "class": cls, "disposition": disposition}


def test_2036_ledgered_filed_and_fixed_approve(tmp_path):
    for disp in ("filed:#2032", "fixed"):
        seen = _seen(tmp_path, _entry(disp))
        r = _agg(_rc(findings=[_blk()]), seen)
        assert r["verdict"] == "approve", disp
        assert r["unresolved_findings"] == 0
        assert set(r) == {"verdict", "highest_severity", "unresolved_findings"}


def test_2036_noise_and_residual_do_not_resolve(tmp_path):
    for disp in ("noise", "residual"):
        seen = _seen(tmp_path, _entry(disp))
        r = _agg(_rc(findings=[_blk()]), seen)
        assert r["verdict"] == "request_changes", disp
        assert r["unresolved_findings"] == 1


def test_2036_one_ledgered_one_unledgered_stays_request_changes(tmp_path):
    seen = _seen(tmp_path, _entry("filed:#1"))
    r = _agg(_rc(findings=[_blk(), _blk(file="b.py")]), seen)
    assert r["verdict"] == "request_changes"
    assert r["unresolved_findings"] == 2


def test_2036_degenerate_blocking_finding_never_resolved(tmp_path):
    seen = _seen(tmp_path, _entry("fixed", files=(), cls=""))
    r = _agg(_rc(findings=[{"severity": "high", "finding": "x"}]), seen)
    assert r["verdict"] == "request_changes"
    # Even a hand-forged `[[], ""]` key in the set must not silence it.
    forged = {json.dumps([[], ""], sort_keys=True)}
    assert _agg(_rc(findings=[{"severity": "high"}]), forged)["verdict"] == "request_changes"


def test_2036_ledgered_blocking_in_attacks_approves(tmp_path):
    seen = _seen(tmp_path, _entry("filed:#7"))
    r = _agg(_rc(attacks=[_blk()]), seen, name="codex")
    assert r["verdict"] == "approve"


def test_2036_findings_and_attacks_both_must_be_ledgered(tmp_path):
    seen = _seen(tmp_path, _entry("fixed"))
    r = _agg(_rc(findings=[_blk()], attacks=[_blk(file="z.py")]), seen)
    assert r["verdict"] == "request_changes"


def test_2036_malformed_attacks_never_downgrades(tmp_path):
    seen = _seen(tmp_path, _entry("fixed"))
    body = json.dumps({"verdict": "request_changes", "findings": [_blk()], "attacks": "oops"})
    assert _agg(body, seen)["verdict"] == "request_changes"


def test_2036_explicit_null_findings_or_attacks_never_downgrades(tmp_path):
    seen = _seen(tmp_path, _entry("fixed"))
    for other in ("attacks", "findings"):
        key = "findings" if other == "attacks" else "attacks"
        body = json.dumps({"verdict": "request_changes", key: [_blk()], other: None})
        assert _agg(body, seen)["verdict"] == "request_changes", other


def test_2036_prose_request_changes_ignores_ledger(tmp_path):
    seen = _seen(tmp_path, _entry("fixed"))
    prose = "## Critical Issues\nMust fix: a.py CWE-20 unvalidated input\n"
    assert _agg(prose, seen)["verdict"] == "request_changes"


def test_2036_medium_only_request_changes_unchanged(tmp_path):
    seen = _seen(tmp_path, _entry("fixed"))
    r = _agg(_rc(findings=[_blk(severity="medium")]), seen)
    assert r["verdict"] == "request_changes"


def test_2036_basisless_request_changes_unchanged(tmp_path):
    seen = _seen(tmp_path, _entry("fixed"))
    assert _agg(_rc(findings=[]), seen)["verdict"] == "request_changes"


def test_2036_error_section_not_downgraded(tmp_path):
    seen = _seen(tmp_path, _entry("fixed"))
    assert _agg(json.dumps({"verdict": "error", "findings": [_blk()]}), seen)["verdict"] == "error"


def test_2036_no_seen_is_unchanged(tmp_path):
    payload = _rc(findings=[_blk()])
    assert _agg(payload, None)["verdict"] == "request_changes"
    assert _agg(payload, set())["verdict"] == "request_changes"


def _cli_verdict(tmp_path, capsys, ledger_arg: list[str]) -> str:
    out = tmp_path / "review.md"
    out.write_text(_HEADER + _section("agy", _rc(findings=[_blk()])))
    rc = second_review_logic.main(["aggregate", "--file", str(out), *ledger_arg])
    assert rc == 0
    capsys.readouterr()
    return next(
        line.split(": ", 1)[1]
        for line in out.read_text().splitlines()
        if line.startswith("verdict: ")
    )


def test_2036_cli_ledger_flag_downgrades(tmp_path, capsys):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps(_entry("filed:#2032")) + "\n")
    assert _cli_verdict(tmp_path, capsys, ["--ledger", str(ledger)]) == "approve"


def test_2036_cli_without_ledger_flag_unchanged(tmp_path, capsys):
    assert _cli_verdict(tmp_path, capsys, []) == "request_changes"


def test_2036_cli_missing_ledger_file_is_empty(tmp_path, capsys):
    missing = tmp_path / "nope.jsonl"
    assert _cli_verdict(tmp_path, capsys, ["--ledger", str(missing)]) == "request_changes"


def test_2036_cli_ledger_load_failure_does_not_downgrade(tmp_path, capsys, monkeypatch):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps(_entry("filed:#2032")) + "\n")

    def boom(_path):
        raise OSError("disk on fire")

    monkeypatch.setattr(_validation_logic, "load_ledger", boom)
    assert _cli_verdict(tmp_path, capsys, ["--ledger", str(ledger)]) == "request_changes"


# --------------------------------------------------------------------------- #
# R3 — effective_verdict (#2084)                                              #
# --------------------------------------------------------------------------- #


effective_verdict = second_review_logic.effective_verdict
load_resolved = second_review_logic.load_resolved
_vl = second_review_logic._load_validation_logic()

_HIGH = {"severity": "high", "file": "a.py", "category": "logic-error", "finding": "boom"}
_HIGH_B = {"severity": "high", "file": "b.py", "category": "logic-error", "finding": "bang"}
_MEDIUM = {"severity": "medium", "file": "c.py", "cwe": "CWE-362", "finding": "race"}
_LOW = {"severity": "low", "file": "d.py", "category": "style", "finding": "nit"}
_CRIT = {"severity": "critical", "file": "e.py", "category": "injection", "finding": "rce"}
_APPROVE_OBJ = {"verdict": "approve", "findings": []}

_EV_TOP_RE = re.compile(
    r"(ok|recomputed-approve|cross-check-blocking|header-missing|header-duplicate|header-error|header-skipped"
    r"|header-unparseable|header-pending|header-unknown|no-vendor-section|resolved-invalid"
    r"|required-vendors-invalid|recompute-failed:\w+|report-unreadable|ledger-unreadable"
    r"|(vendor-missing|vendor-skipped|review-inconsistent|empty-body|duplicate-keys"
    r"|json-recursion|json-not-object|vendor-error|strict-empty|new-blocking"
    r"|prose-request-changes|verdict-missing|verdict-unknown|prose-unparseable|ok):(agy|codex))"
)
_ENTRY_KEYS = {"vendor", "fingerprint", "fp8", "severity", "summary"}


def _assert_schema(res):
    assert set(res) == {
        "verdict",
        "header_verdict",
        "reason",
        "vendors",
        "new_blocking",
        "dispositioned",
        "nonblocking_count",
    }
    assert res["verdict"] in second_review_logic._EV_VERDICTS
    assert _EV_TOP_RE.fullmatch(res["reason"]), res["reason"]
    for info in res["vendors"].values():
        assert set(info) == {"status", "parsed_from", "reason"}
        assert info["parsed_from"] in ("json", "prose", "none")
    for entry in res["new_blocking"] + res["dispositioned"]:
        assert set(entry) == _ENTRY_KEYS
        assert entry["vendor"] in ("agy", "codex", "report")
        assert entry["fp8"] is None or re.fullmatch(r"[0-9a-f]{8}", entry["fp8"])
    assert res["nonblocking_count"] >= 0
    return res


def _ev_report(header: str, *sections: str) -> str:
    return _HEADER.replace("verdict: pending", f"verdict: {header}") + "".join(sections)


def _jsec(name: str, obj) -> str:
    return _section(name, json.dumps(obj))


def _rev(findings, verdict="request_changes"):
    return {"verdict": verdict, "findings": findings}


def _ledger(tmp_path, entries, name="ledger.jsonl") -> str:
    path = tmp_path / name
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return str(path)


def _led(finding, disposition):
    return {
        "files": _vl._files_of(finding),
        "class": _vl._class_of_finding(finding),
        "disposition": disposition,
    }


def _fp8(fp):
    return hashlib.sha256(fp.encode("utf-8")).hexdigest()[:8]


_AGY_CLEAN = _jsec("agy — Correctness", _APPROVE_OBJ)
_CODEX_CLEAN = _jsec("codex — Security", _APPROVE_OBJ)


@pytest.mark.parametrize(
    "agy_findings, nonblocking",
    [([_MEDIUM], 1), ([_LOW, _MEDIUM], 2)],
)
def test_ev_4_nonblocking_request_changes_recomputes_to_approve(agy_findings, nonblocking):
    report = _ev_report(
        "request_changes", _jsec("agy — Correctness", _rev(agy_findings)), _CODEX_CLEAN
    )
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("approve", "recomputed-approve")
    assert res["new_blocking"] == []
    assert res["nonblocking_count"] == nonblocking


def test_ev_5_filed_ledger_dispositions_blocking(tmp_path):
    report = _ev_report("request_changes", _jsec("agy — Correctness", _rev([_HIGH])))
    resolved = load_resolved(_ledger(tmp_path, [_led(_HIGH, "filed:#7")]))
    res = _assert_schema(effective_verdict(report, resolved))
    assert (res["verdict"], res["reason"]) == ("approve", "recomputed-approve")
    fp = _vl.fingerprint(_HIGH)
    assert res["dispositioned"] == [
        {
            "vendor": "agy",
            "fingerprint": fp,
            "fp8": _fp8(fp),
            "severity": "high",
            "summary": "boom",
        }
    ]


def test_ev_6_fixed_ledger_vs_empty_set(tmp_path):
    report = _ev_report("request_changes", _jsec("agy — Correctness", _rev([_HIGH])))
    resolved = load_resolved(_ledger(tmp_path, [_led(_HIGH, "fixed")]))
    assert _assert_schema(effective_verdict(report, resolved))["verdict"] == "approve"
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("request_changes", "new-blocking:agy")


def test_ev_7_new_plus_ledgered(tmp_path):
    report = _ev_report("request_changes", _jsec("agy — Correctness", _rev([_HIGH, _HIGH_B])))
    resolved = load_resolved(_ledger(tmp_path, [_led(_HIGH, "fixed")]))
    res = _assert_schema(effective_verdict(report, resolved))
    assert res["verdict"] == "request_changes"
    assert [e["fingerprint"] for e in res["new_blocking"]] == [_vl.fingerprint(_HIGH_B)]
    assert [e["fingerprint"] for e in res["dispositioned"]] == [_vl.fingerprint(_HIGH)]


def test_ev_8_approve_header_is_not_a_free_pass():
    crit = _ev_report("approve", _jsec("agy — Correctness", _rev([_CRIT], "approve")))
    res = _assert_schema(effective_verdict(crit, frozenset()))
    assert res["verdict"] == "request_changes"
    high = _ev_report("approve", _jsec("agy — Correctness", _rev([_HIGH])))
    assert _assert_schema(effective_verdict(high, frozenset()))["verdict"] == "request_changes"


def test_ev_9_prose_request_changes_ignores_full_ledger(tmp_path):
    prose = "## Critical Issues\nMUST FIX: the thing is broken"
    report = _ev_report("request_changes", _section("agy — Correctness", prose))
    resolved = load_resolved(_ledger(tmp_path, [_led(_HIGH, "fixed")]))
    res = _assert_schema(effective_verdict(report, resolved))
    assert (res["verdict"], res["reason"]) == ("request_changes", "prose-request-changes:agy")
    assert res["vendors"]["agy"]["parsed_from"] == "prose"
    assert [e["summary"] for e in res["new_blocking"]] == ["synthetic:prose-request-changes"]
    assert res["new_blocking"][0]["fingerprint"] is None


def test_ev_10_other_prose_outcomes():
    ok = _assert_schema(
        effective_verdict(
            _ev_report("approve", _section("agy — Correctness", "LGTM, no issues")), frozenset()
        )
    )
    assert ok["verdict"] == "approve" and ok["vendors"]["agy"]["parsed_from"] == "prose"
    vague = _assert_schema(
        effective_verdict(
            _ev_report("approve", _section("agy — Correctness", "hmm, interesting")), frozenset()
        )
    )
    assert (vague["verdict"], vague["reason"]) == ("unparseable", "prose-unparseable:agy")
    # severity high, not critical: the prose classifier keys on the word "critical".
    embedded = "looks good\n" + json.dumps(_rev([_HIGH], "approve"))
    wrapped = _assert_schema(
        effective_verdict(
            _ev_report("approve", _section("agy — Correctness", embedded)), frozenset()
        )
    )
    assert (wrapped["verdict"], wrapped["reason"]) == ("request_changes", "new-blocking:agy")


@pytest.mark.parametrize("v", ["error", "skipped", "unparseable", "pending"])
def test_ev_11_header_floor_passthrough(v):
    res = _assert_schema(effective_verdict(_ev_report(v, _AGY_CLEAN), frozenset()))
    assert (res["verdict"], res["reason"], res["header_verdict"]) == (v, f"header-{v}", v)


def test_ev_11_header_floor_missing_and_odd():
    no_header = "# Second Review\n" + _AGY_CLEAN
    res = _assert_schema(effective_verdict(no_header, frozenset()))
    assert (res["verdict"], res["reason"]) == ("unparseable", "header-missing")
    inside = "# Second Review\n" + _section("agy — Correctness", "verdict: approve")
    res = _assert_schema(effective_verdict(inside, frozenset()))
    assert res["reason"] == "header-missing"
    empty = _assert_schema(effective_verdict(_ev_report("", _AGY_CLEAN), frozenset()))
    assert empty["reason"] == "header-missing"
    for raw in ("reject", "changes_requested", "approved"):
        res = _assert_schema(effective_verdict(_ev_report(raw, _AGY_CLEAN), frozenset()))
        assert (res["verdict"], res["reason"], res["header_verdict"]) == (
            "unparseable",
            "header-unknown",
            raw,
        )
    dup = _ev_report("approve", _AGY_CLEAN).replace(
        "verdict: approve\n", "verdict: approve\nverdict: approve\n"
    )
    res = _assert_schema(effective_verdict(dup, frozenset()))
    assert (res["verdict"], res["reason"]) == ("error", "header-duplicate")
    folded = _ev_report("APPROVE", _AGY_CLEAN).replace("verdict: APPROVE", "Verdict: APPROVE")
    assert _assert_schema(effective_verdict(folded, frozenset()))["verdict"] == "approve"


_BOTH = frozenset({"agy", "codex"})


@pytest.mark.parametrize(
    "sections, required, verdict, reason",
    [
        (_AGY_CLEAN, _BOTH, "skipped", "vendor-missing:codex"),
        (_AGY_CLEAN + "## codex — SKIPPED\nno key\n", _BOTH, "skipped", "vendor-skipped:codex"),
        (_AGY_CLEAN + _AGY_CLEAN, None, "error", "review-inconsistent:agy"),
        (_AGY_CLEAN + "## agy — SKIPPED\nx\n", None, "error", "review-inconsistent:agy"),
        ("## agy — Correctness\n```json\n\n```\n", None, "error", "empty-body:agy"),
        (
            _section("agy — X", '{"verdict":"approve","verdict":"approve"}'),
            None,
            "error",
            "duplicate-keys:agy",
        ),
        (_section("agy — X", "[" * 100000), None, "error", "json-recursion:agy"),
        (_section("agy — X", "[1,2]"), None, "error", "json-not-object:agy"),
        (
            _section("agy — X", '{"verdict":"error","findings":[]}'),
            None,
            "error",
            "vendor-error:agy",
        ),
        (_section("agy — X", '{"error":"timeout"}'), None, "error", "vendor-error:agy"),
        (_section("agy — X", '{"foo":1}'), None, "error", "strict-empty:agy"),
        (
            _jsec("agy — X", {"findings": [_MEDIUM]}),
            None,
            "unparseable",
            "verdict-missing:agy",
        ),
        ("", None, "skipped", "no-vendor-section"),
        ("## agy — SKIPPED\nx\n## codex — SKIPPED\ny\n", None, "skipped", "no-vendor-section"),
    ],
)
def test_ev_12_section_failures(sections, required, verdict, reason):
    res = _assert_schema(
        effective_verdict(_ev_report("approve", sections), frozenset(), required_vendors=required)
    )
    assert (res["verdict"], res["reason"]) == (verdict, reason)


@pytest.mark.parametrize(
    "obj, summary",
    [
        ({"verdict": "request_changes", "findings": None}, "synthetic:malformed"),
        ({"verdict": "request_changes", "findings": []}, "synthetic:basis-less"),
    ],
)
def test_ev_12_synthetic_blocking(obj, summary):
    res = _assert_schema(
        effective_verdict(_ev_report("approve", _jsec("agy — X", obj)), frozenset())
    )
    assert res["verdict"] == "request_changes"
    assert [e["summary"] for e in res["new_blocking"]] == [summary]


def test_ev_13_skipped_is_not_present_under_none():
    report = _ev_report("approve", _AGY_CLEAN, "## codex — SKIPPED\nno key\n")
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert res["verdict"] == "approve"
    assert "codex" not in res["vendors"]


def test_ev_14_heading_parity_with_aggregate():
    cases = {
        "agy — Correctness + Spec Adherence": ("agy", False),
        "codex — Adversarial Security Probe (reserve)": ("codex", False),
        "codex — Correctness + Security (fallback: agy unavailable)": ("codex", False),
        "agy — SKIPPED": ("agy", True),
        "codex — SKIPPED": ("codex", True),
        "[ADVISORY] Prompt consumption unverified (#1718)": (None, False),
        "Verdict": (None, False),
    }
    for head, expected in cases.items():
        assert second_review_logic._ev_section_vendor(head) == expected
    advisory = "## [ADVISORY] Prompt consumption unverified (#1718)\nnote\n"
    assert aggregate_verdicts(advisory)["verdict"] == "error"
    assert aggregate_verdicts(_AGY_CLEAN)["verdict"] == "approve"
    assert aggregate_verdicts("## agy — SKIPPED\nx\n")["verdict"] == "error"


def test_ev_15_degenerate_finding_never_dispositioned():
    degen = {"severity": "high", "file": "a.py", "cwe": "CWE-XXX", "finding": "no class"}
    resolved = frozenset({json.dumps([["a.py"], ""], sort_keys=True)})
    report = _ev_report("request_changes", _jsec("agy — X", _rev([degen])))
    res = _assert_schema(effective_verdict(report, resolved))
    assert res["verdict"] == "request_changes"
    assert len(res["new_blocking"]) == 1
    assert res["dispositioned"] == []


def test_ev_16_precedence():
    err = _section("agy — X", '{"error":"timeout"}')
    rc = _jsec("codex — X", _rev([_HIGH]))
    assert _assert_schema(effective_verdict(_ev_report("approve", err, rc), frozenset()))[
        "verdict"
    ] == ("error")
    verdictless = _jsec("agy — X", {"findings": [_MEDIUM]})
    assert (
        _assert_schema(effective_verdict(_ev_report("approve", verdictless, rc), frozenset()))[
            "verdict"
        ]
        == "request_changes"
    )
    vague = _section("codex — X", "hmm, interesting")
    assert (
        _assert_schema(effective_verdict(_ev_report("approve", _AGY_CLEAN, vague), frozenset()))[
            "verdict"
        ]
        == "unparseable"
    )
    agy_rc = _jsec("agy — X", _rev([_HIGH]))
    res = effective_verdict(_ev_report("approve", agy_rc), frozenset(), required_vendors=_BOTH)
    assert _assert_schema(res)["verdict"] == "skipped"


def test_ev_17_fault_injection(monkeypatch):
    report = _ev_report("approve", _AGY_CLEAN)

    def boom(*_a, **_k):
        raise RuntimeError("x")

    monkeypatch.setattr(second_review_logic, "_split_sections", boom)
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("error", "recompute-failed:RuntimeError")
    monkeypatch.undo()

    def no_import():
        raise ImportError("x")

    monkeypatch.setattr(second_review_logic, "_load_validation_logic", no_import)
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("error", "recompute-failed:ImportError")


@pytest.mark.parametrize("bad", [None, {1}])
def test_ev_18_resolved_validation(bad):
    res = _assert_schema(effective_verdict(_ev_report("approve", _AGY_CLEAN), bad))
    assert (res["verdict"], res["reason"]) == ("error", "resolved-invalid")


@pytest.mark.parametrize("bad", ["agy", set(), {"gemini"}])
def test_ev_18_required_vendors_validation(bad):
    report = _ev_report("approve", _AGY_CLEAN)
    res = _assert_schema(effective_verdict(report, frozenset(), required_vendors=bad))
    assert (res["verdict"], res["reason"]) == ("error", "required-vendors-invalid")


def test_ev_20_purity(monkeypatch):
    approve = _ev_report("approve", _AGY_CLEAN)
    rc = _ev_report("request_changes", _jsec("agy — X", _rev([_HIGH])))
    effective_verdict(approve, frozenset())  # warm-up: module import may do I/O

    def forbidden(*_a, **_k):
        raise AssertionError("effective_verdict performed I/O")

    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "getenv", forbidden)
    # Direct os.environ reads (subscript and .get) bypass os.getenv; patch the class.
    monkeypatch.setattr(os._Environ, "__getitem__", forbidden)
    monkeypatch.setattr(os._Environ, "get", forbidden, raising=False)
    assert effective_verdict(approve, frozenset())["verdict"] == "approve"
    assert effective_verdict(rc, frozenset())["verdict"] == "request_changes"


def test_ev_purity_guard_detects_environ_reads(monkeypatch):
    """The environ patches used by test_ev_20_purity actually trip on a direct read."""

    def forbidden(*_a, **_k):
        raise AssertionError("environ read")

    monkeypatch.setattr(os._Environ, "__getitem__", forbidden)
    monkeypatch.setattr(os._Environ, "get", forbidden, raising=False)
    with pytest.raises(AssertionError):
        os.environ["PATH"]
    with pytest.raises(AssertionError):
        os.environ.get("PATH")


def test_ev_fenced_section_marker_is_not_a_duplicate_section():
    # A "## agy" line INSIDE the fenced body is reviewer content, not a section.
    body = "LGTM overall\n## agy - follow-up notes\nall fine here"
    res = _assert_schema(
        effective_verdict(_ev_report("approve", _section("agy - Correctness", body)), frozenset())
    )
    assert (res["verdict"], res["reason"]) == ("approve", "ok")
    assert res["vendors"]["agy"] == {"status": "approve", "parsed_from": "prose", "reason": "ok"}
    # The same inside a JSON-carrying body must not disturb the JSON read either.
    inner = '{"verdict":"approve","findings":[]}\n## codex - fake'
    res = _assert_schema(
        effective_verdict(_ev_report("approve", _section("agy - Correctness", inner)), frozenset())
    )
    assert res["reason"] != "review-inconsistent:agy"
    assert "codex" not in res["vendors"]


@pytest.mark.parametrize("second", ["AGY - Second", "Agy - Second", "agy - second"])
def test_ev_differently_cased_second_heading_is_a_duplicate(second):
    report = _ev_report("approve", _AGY_CLEAN, f"## {second}\nLGTM\n")
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("error", "review-inconsistent:agy")
    assert res["vendors"]["agy"]["reason"] == "review-inconsistent"


def test_ev_codex_heading_case_insensitive_and_vendors_independent():
    report = _ev_report("approve", _AGY_CLEAN, "## CODEX - Security\nLGTM\n")
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert res["verdict"] == "approve"
    assert set(res["vendors"]) == {"agy", "codex"}


def test_ev_non_vendor_sections_are_ignored():
    advisory = "## [ADVISORY] Prompt consumption unverified (#1718)\nnote\n"
    res = _assert_schema(effective_verdict(_ev_report("approve", advisory), frozenset()))
    assert (res["verdict"], res["reason"]) == ("skipped", "no-vendor-section")
    assert res["vendors"] == {}
    res = _assert_schema(
        effective_verdict(_ev_report("approve", advisory, _AGY_CLEAN), frozenset())
    )
    assert (res["verdict"], res["reason"]) == ("approve", "ok")
    assert set(res["vendors"]) == {"agy"}
    # A heading that merely CONTAINS a vendor name is not a vendor section.
    res = _assert_schema(
        effective_verdict(
            _ev_report("approve", _section("Notes on agy", "LGTM"), _AGY_CLEAN), frozenset()
        )
    )
    assert set(res["vendors"]) == {"agy"}


def test_ev_required_vendor_present_and_clean_is_approve():
    report = _ev_report("approve", _AGY_CLEAN, _CODEX_CLEAN)
    res = _assert_schema(effective_verdict(report, frozenset(), required_vendors=_BOTH))
    assert (res["verdict"], res["reason"]) == ("approve", "ok")
    # A skipped vendor NOT named in required_vendors is not present and not a failure.
    report = _ev_report("approve", _AGY_CLEAN, "## codex - SKIPPED\nx\n")
    res = _assert_schema(effective_verdict(report, frozenset(), required_vendors={"agy"}))
    assert res["verdict"] == "approve" and "codex" not in res["vendors"]
    # required_vendors accepts any collection, not just a frozenset.
    for coll in (["agy"], ("agy",), {"agy"}):
        res = effective_verdict(
            _ev_report("approve", _AGY_CLEAN), frozenset(), required_vendors=coll
        )
        assert res["verdict"] == "approve"


def test_ev_header_value_is_truncated_not_trusted():
    long_value = "approve" + "x" * 200
    res = _assert_schema(effective_verdict(_ev_report(long_value, _AGY_CLEAN), frozenset()))
    assert res["reason"] == "header-unknown"
    assert len(res["header_verdict"]) == 64


def test_ev_header_region_stops_at_first_section():
    # A verdict-looking line AFTER the first "## " is body content, not a header.
    report = "# R\n" + _section("agy - X", "verdict: error") + "verdict: approve\n"
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert res["reason"] == "header-missing"
    # Only the region before the first section counts for duplicates too.
    report = _ev_report("approve", _AGY_CLEAN) + "verdict: approve\n"
    assert _assert_schema(effective_verdict(report, frozenset()))["verdict"] == "approve"


def test_ev_new_blocking_accumulates_across_vendors_in_order():
    report = _ev_report(
        "request_changes",
        _jsec("agy - X", _rev([_HIGH, _MEDIUM])),
        _jsec("codex - X", _rev([_CRIT, _LOW, _LOW])),
    )
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert [(e["vendor"], e["severity"]) for e in res["new_blocking"]] == [
        ("agy", "high"),
        ("codex", "critical"),
    ]
    assert res["nonblocking_count"] == 3
    assert res["reason"] == "new-blocking:agy"


def test_ev_dispositioned_and_new_are_split_per_vendor(tmp_path):
    resolved = load_resolved(_ledger(tmp_path, [_led(_HIGH, "fixed")]))
    report = _ev_report(
        "request_changes",
        _jsec("agy - X", _rev([_HIGH])),
        _jsec("codex - X", _rev([_HIGH_B])),
    )
    res = _assert_schema(effective_verdict(report, resolved))
    assert [e["vendor"] for e in res["dispositioned"]] == ["agy"]
    assert [e["vendor"] for e in res["new_blocking"]] == ["codex"]
    assert res["reason"] == "new-blocking:codex"
    assert res["vendors"]["agy"]["status"] == "approve"


def test_ev_failure_result_has_full_schema_with_empty_collections():
    res = _assert_schema(effective_verdict(_ev_report("pending", _AGY_CLEAN), frozenset()))
    assert res["vendors"] == {} and res["new_blocking"] == [] and res["dispositioned"] == []
    assert res["nonblocking_count"] == 0


def test_ev_prose_request_changes_alongside_ledgered_json_core():
    # prose body that also embeds an already-dispositioned JSON block
    embedded = "MUST FIX: broken\n" + json.dumps(_rev([_HIGH]))
    resolved = frozenset({_vl.fingerprint(_HIGH)})
    res = _assert_schema(
        effective_verdict(_ev_report("request_changes", _section("agy - X", embedded)), resolved)
    )
    assert (res["verdict"], res["reason"]) == ("request_changes", "prose-request-changes:agy")
    assert [e["summary"] for e in res["new_blocking"]] == ["synthetic:prose-request-changes"]
    assert [e["fingerprint"] for e in res["dispositioned"]] == [_vl.fingerprint(_HIGH)]


def test_ev_prose_embedded_new_blocking_is_core_reason():
    embedded = "looks good\n" + json.dumps(_rev([_HIGH], "approve"))
    res = _assert_schema(
        effective_verdict(_ev_report("approve", _section("agy - X", embedded)), frozenset())
    )
    assert res["vendors"]["agy"] == {
        "status": "request_changes",
        "parsed_from": "prose",
        "reason": "new-blocking",
    }


def test_ev_json_verdict_normalised_before_error_check():
    for raw in ('" ERROR "', '"Error"'):
        res = _assert_schema(
            effective_verdict(
                _ev_report("approve", _section("agy - X", '{"verdict":%s,"findings":[]}' % raw)),
                frozenset(),
            )
        )
        assert res["reason"] == "vendor-error:agy"


def test_ev_error_outranks_skipped_across_vendors():
    err = _section("agy - X", '{"error":"timeout"}')
    res = _assert_schema(
        effective_verdict(_ev_report("approve", err), frozenset(), required_vendors=_BOTH)
    )
    assert (res["verdict"], res["reason"]) == ("error", "vendor-error:agy")
    assert res["vendors"]["codex"]["status"] == "skipped"
    # and the mirror: an unparseable vendor never outranks a skipped required one
    vague = _section("agy - X", "hmm, interesting")
    res = _assert_schema(
        effective_verdict(_ev_report("approve", vague), frozenset(), required_vendors=_BOTH)
    )
    assert res["verdict"] == "skipped"


def test_ev_required_vendors_must_all_be_known():
    report = _ev_report("approve", _AGY_CLEAN)
    for bad in ({"agy", "gemini"}, ["gemini", "agy"], ("codex", "")):
        res = _assert_schema(effective_verdict(report, frozenset(), required_vendors=bad))
        assert res["reason"] == "required-vendors-invalid"


def test_ev_resolved_accepts_plain_set_and_rejects_other_collections():
    report = _ev_report("approve", _AGY_CLEAN)
    assert effective_verdict(report, {"fp"})["verdict"] == "approve"
    assert effective_verdict(report, set())["verdict"] == "approve"
    for bad in ([], ["fp"], ("fp",), "fp", {"fp": 1}):
        res = _assert_schema(effective_verdict(report, bad))
        assert (res["verdict"], res["reason"]) == ("error", "resolved-invalid")


def test_ev_resolved_every_member_must_be_a_string():
    class _Ordered(frozenset):
        def __iter__(self):
            yield "a-string"
            yield 7

    res = _assert_schema(effective_verdict(_ev_report("approve", _AGY_CLEAN), _Ordered({"x", 7})))
    assert (res["verdict"], res["reason"]) == ("error", "resolved-invalid")


@pytest.mark.parametrize(
    "head", ["agy - SKIPPED (no key)", "agy - skipped: quota", "AGY - Skipped by operator"]
)
def test_ev_skipped_heading_is_a_substring_case_insensitive_match(head):
    report = _ev_report("approve", f"## {head}\nx\n", _CODEX_CLEAN)
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert set(res["vendors"]) == {"codex"}
    assert second_review_logic._ev_section_vendor(head) == ("agy", True)


def test_ev_prose_unparseable_with_embedded_new_blocking_is_request_changes():
    # No approve keyword anywhere (the JSON must not say "approve"), so the prose
    # classifier alone says unparseable; the embedded new blocking finding wins.
    embedded = "hmm, interesting\n" + json.dumps({"findings": [_HIGH]})
    assert second_review_logic._classify_prose_full(embedded)[0] == "unparseable"
    res = _assert_schema(
        effective_verdict(_ev_report("approve", _section("agy - X", embedded)), frozenset())
    )
    assert res["vendors"]["agy"] == {
        "status": "request_changes",
        "parsed_from": "prose",
        "reason": "new-blocking",
    }
    assert res["verdict"] == "request_changes"


def test_ev_header_verdict_is_reported_on_every_post_header_result(monkeypatch):
    dup = _ev_report("approve", _AGY_CLEAN).replace(
        "verdict: approve\n", "verdict: approve\nverdict: error\n"
    )
    res = _assert_schema(effective_verdict(dup, frozenset()))
    assert (res["reason"], res["header_verdict"]) == ("header-duplicate", "approve")
    res = _assert_schema(effective_verdict(_ev_report("request_changes", ""), frozenset()))
    assert (res["reason"], res["header_verdict"]) == ("no-vendor-section", "request_changes")
    res = _assert_schema(effective_verdict(_ev_report("approve", _AGY_CLEAN), frozenset()))
    assert res["header_verdict"] == "approve"

    def boom(*_a, **_k):
        raise RuntimeError("x")

    monkeypatch.setattr(second_review_logic, "_split_sections", boom)
    res = _assert_schema(effective_verdict(_ev_report("request_changes", _AGY_CLEAN), frozenset()))
    assert (res["reason"], res["header_verdict"]) == (
        "recompute-failed:RuntimeError",
        "request_changes",
    )


def test_ev_load_resolved_returns_frozenset(tmp_path):
    assert type(load_resolved(str(tmp_path / "nope.jsonl"))) is frozenset
    ledger = _ledger(tmp_path, [_led(_HIGH, "fixed")])
    assert type(load_resolved(ledger)) is frozenset
    assert len(load_resolved(ledger)) == 1


def test_ev_cli_vendors_tolerates_whitespace(tmp_path, capsys):
    p = _write(tmp_path, "r.md", _ev_report("approve", _AGY_CLEAN, _CODEX_CLEAN))
    code, out, _ = _cli(
        ["effective", "--file", p, "--ledger", "-", "--vendors", " agy , codex "], capsys
    )
    assert code == 0 and json.loads(out)["verdict"] == "approve"


def test_ev_cli_vendors_gemini_alone_is_usage_error(tmp_path, capsys):
    p = _write(tmp_path, "r.md", _ev_report("approve", _AGY_CLEAN))
    code, out, err = _cli(
        ["effective", "--file", p, "--ledger", "-", "--vendors", "gemini"], capsys
    )
    assert code == 2 and out == "" and "--vendors" in err


def test_ev_unfenced_json_body_is_read_as_json_not_prose():
    # The section heading must be stripped before the body is parsed.
    report = _ev_report("approve", '## agy - X\n{"verdict":"approve","findings":[]}\n')
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert res["vendors"]["agy"] == {"status": "approve", "parsed_from": "json", "reason": "ok"}


def test_ev_codex_heading_must_start_with_vendor_name():
    report = _ev_report("approve", _section("Notes on codex", "LGTM"), _AGY_CLEAN)
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert set(res["vendors"]) == {"agy"}
    assert second_review_logic._ev_section_vendor("Notes on codex") == (None, False)
    assert second_review_logic._ev_section_vendor("CODEX - Security") == ("codex", False)


# -- effective CLI ----------------------------------------------------------- #
def _cli(argv, capsys):
    code = second_review_logic.main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def test_ev_22_cli_approve(tmp_path, capsys):
    p = _write(tmp_path, "r.md", _ev_report("approve", _AGY_CLEAN))
    code, out, _ = _cli(["effective", "--file", p, "--ledger", "-"], capsys)
    assert code == 0 and len(out.splitlines()) == 1
    res = _assert_schema(json.loads(out))
    assert res["verdict"] == "approve"


def test_ev_23_cli_ledger_honoured(tmp_path, capsys):
    p = _write(
        tmp_path,
        "r.md",
        _ev_report("request_changes", _jsec("agy — Correctness", _rev([_HIGH]))),
    )
    ledger = _ledger(tmp_path, [_led(_HIGH, "filed:#7")])
    code, out, _ = _cli(["effective", "--file", p, "--ledger", ledger], capsys)
    assert code == 0 and json.loads(out)["verdict"] == "approve"
    code, out, _ = _cli(["effective", "--file", p, "--ledger", "-"], capsys)
    assert code == 0 and json.loads(out)["verdict"] == "request_changes"


def test_ev_24_cli_missing_and_unreadable_ledger(tmp_path, capsys):
    p = _write(tmp_path, "r.md", _ev_report("approve", _AGY_CLEAN))
    missing = str(tmp_path / "nope.jsonl")
    code, out, _ = _cli(["effective", "--file", p, "--ledger", missing], capsys)
    assert code == 0 and json.loads(out)["verdict"] == "approve"
    code, out, err = _cli(["effective", "--file", p, "--ledger", str(tmp_path)], capsys)
    res = json.loads(out)
    assert code == 0 and (res["verdict"], res["reason"]) == ("error", "ledger-unreadable")
    assert "IsADirectoryError" in err


def test_ev_25_cli_unreadable_report(tmp_path, capsys):
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00bad")
    for target in (str(tmp_path / "nope.md"), str(bad)):
        code, out, _ = _cli(["effective", "--file", target, "--ledger", "-"], capsys)
        res = _assert_schema(json.loads(out))
        assert code == 0 and (res["verdict"], res["reason"]) == ("error", "report-unreadable")


def test_ev_26_cli_usage_errors(tmp_path, capsys):
    p = _write(tmp_path, "r.md", _ev_report("approve", _AGY_CLEAN))
    with pytest.raises(SystemExit) as exc:
        second_review_logic.main(["effective", "--file", p])
    assert exc.value.code == 2
    capsys.readouterr()
    for vendors in ("agy,gemini", ","):
        code, out, _ = _cli(
            ["effective", "--file", p, "--ledger", "-", "--vendors", vendors], capsys
        )
        assert code == 2 and out == ""
    code, out, _ = _cli(
        ["effective", "--file", p, "--ledger", "-", "--vendors", "agy,codex"], capsys
    )
    assert code == 0 and json.loads(out)["reason"] == "vendor-missing:codex"


def test_ev_27_load_resolved(tmp_path):
    assert load_resolved(str(tmp_path / "nope.jsonl")) == frozenset()
    with pytest.raises(IsADirectoryError):
        load_resolved(str(tmp_path))
    ledger = _ledger(
        tmp_path,
        [
            _led(_HIGH, "noise"),
            _led(_HIGH_B, "filed:#3"),
            {"files": ["z.py"], "class": "", "disposition": "fixed"},
        ],
    )
    assert load_resolved(ledger) == frozenset({_vl.fingerprint(_HIGH_B)})
    bad = tmp_path / "bad.jsonl"
    bad.write_text("[1]\n")
    with pytest.raises(AttributeError):
        load_resolved(str(bad))


# --- #2084 S1 second review: unknown vendor verdicts fail closed -------------- #
@pytest.mark.parametrize(
    "bad",
    ["unparseable", "skipped", "pending", "reject", "changes_requested", 1, True, ["approve"], {}],
)
def test_ev_json_unknown_verdict_is_unparseable(bad):
    res = _assert_schema(
        effective_verdict(
            _ev_report("approve", _jsec("agy — X", {"verdict": bad, "findings": []})), frozenset()
        )
    )
    assert (res["verdict"], res["reason"]) == ("unparseable", "verdict-unknown:agy")


def test_ev_json_request_changes_without_blocking_stays_approve():
    res = effective_verdict(
        _ev_report("request_changes", _jsec("agy — X", _rev([_MEDIUM]))), frozenset()
    )
    assert res["verdict"] == "approve"


@pytest.mark.parametrize("prose", ["the weather is nice", "hmm, interesting", "ship it"])
def test_ev_prose_without_approve_keyword_is_unparseable(prose):
    res = _assert_schema(
        effective_verdict(_ev_report("approve", _section("agy — X", prose)), frozenset())
    )
    assert (res["verdict"], res["reason"]) == ("unparseable", "prose-unparseable:agy")


@pytest.mark.parametrize(
    "inner",
    [
        {"verdict": "error", "findings": []},
        {"error": "timeout"},
        json.dumps({"verdict": "error", "findings": []}),
    ],
)
def test_ev_status_envelope_wrapping_error_never_approves(inner):
    envelope = {"conversation_id": "abc", "status": "SUCCESS", "response": inner, "usage": {}}
    res = _assert_schema(
        effective_verdict(_ev_report("approve", _jsec("agy — X", envelope)), frozenset())
    )
    assert res["verdict"] != "approve"


# ── #2084 F2: severity-invalid findings through effective_verdict ─────────────
_F2_MEDIUM = {"severity": "medium", "file": "m.py", "category": "x", "finding": "m"}
_F2_MAJOR = {"severity": "major", "file": "a.py", "category": "logic-error", "finding": "bad"}
_F2_BLOCK = {"verdict": "request_changes", "findings": [_F2_MEDIUM, _F2_MAJOR]}
_F2_SYNTH = {
    "vendor": "agy",
    "fingerprint": None,
    "fp8": None,
    "severity": "blocking",
    "summary": "synthetic:malformed-severity",
}


def _f2_assert_blocked(res):
    assert res["verdict"] == "request_changes"
    assert res["reason"] == "new-blocking:agy"
    assert res["vendors"]["agy"] == {
        "status": "request_changes",
        "parsed_from": "json",
        "reason": "new-blocking",
    }
    assert res["new_blocking"] == [_F2_SYNTH]
    assert res["dispositioned"] == []
    assert res["nonblocking_count"] == 1


@pytest.mark.parametrize(
    "header, verdict", [("request_changes", "request_changes"), ("approve", "approve")]
)
def test_f2_effective_verdict_blocks_severity_invalid_attack(tmp_path, header, verdict):
    block = {**_F2_BLOCK, "verdict": verdict}
    report = _ev_report(header, _jsec("agy — Correctness", block))
    _f2_assert_blocked(_assert_schema(effective_verdict(report, frozenset())))
    resolved = load_resolved(_ledger(tmp_path, [_led(_F2_MAJOR, "fixed")]))
    assert _vl.fingerprint(_F2_MAJOR) in resolved
    _f2_assert_blocked(_assert_schema(effective_verdict(report, resolved)))


def test_f2_effective_verdict_prose_path_with_embedded_bad_severity():
    prose = "Looks good, approve.\n" + json.dumps(
        {"verdict": "approve", "findings": [{"severity": "major", "file": "a.py", "category": "x"}]}
    )
    report = _ev_report("approve", _section("agy — Correctness", prose))
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("request_changes", "new-blocking:agy")
    assert res["vendors"]["agy"]["parsed_from"] == "prose"
    assert [e["summary"] for e in res["new_blocking"]] == ["synthetic:malformed-severity"]


# --------------------------------------------------------------------------- #
# TD-2084-S1 §F3 — whole-report cross-check (step 11a), codex CWE-20          #
# --------------------------------------------------------------------------- #
_HIDDEN = {"severity": "high", "file": "app/db.py", "cwe": "CWE-89", "finding": "SQL injection"}
_F3_APPROVE_JSON = '{"verdict": "approve", "findings": []}'
_F3_TAIL = "\n```\n## Notes\n" + json.dumps({"verdict": "request_changes", "findings": [_HIDDEN]})
_F3_CROSS_OFF = lambda *_a, **_k: {"verdict": "approve", "new_blocking": []}  # noqa: E731


def _f3_evil(pre: str, balanced: bool = False) -> str:
    return pre + _F3_TAIL + ("\n```json" if balanced else "")


def _f3_hidden_entry() -> dict:
    fp = _vl.fingerprint(_HIDDEN)
    return {
        "vendor": "report",
        "fingerprint": fp,
        "fp8": _fp8(fp),
        "severity": "high",
        "summary": "SQL injection",
    }


def _f3_report(header: str, pre: str, balanced: bool = False) -> str:
    return _ev_report(header, _section("agy — Correctness", _f3_evil(pre, balanced)))


_F3_PRES = [
    (_F3_APPROVE_JSON, "json", False),
    ("Looks good overall; approve.\n" + _F3_APPROVE_JSON, "prose", False),
    ("LGTM, approve.", "prose", False),
    (_F3_APPROVE_JSON, "json", True),
]


@pytest.mark.parametrize("header", ["request_changes", "approve"])
@pytest.mark.parametrize("pre, parsed_from, balanced", _F3_PRES)
def test_f3_t1_fence_escape_cannot_hide_a_json_finding(
    monkeypatch, pre, parsed_from, balanced, header
):
    report = _f3_report(header, pre, balanced)
    secs = second_review_logic._split_sections(report)
    assert any(s.splitlines()[0] == "Notes" for s in secs)
    with monkeypatch.context() as m:
        m.setattr(second_review_logic, "_ev_cross_check", _F3_CROSS_OFF)
        assert effective_verdict(report, frozenset())["verdict"] == "approve"
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert res["verdict"] == "request_changes"
    assert res["reason"] == "cross-check-blocking"
    assert res["header_verdict"] == header
    assert res["vendors"] == {
        "agy": {"status": "approve", "parsed_from": parsed_from, "reason": "ok"}
    }
    assert res["new_blocking"] == [_f3_hidden_entry()]
    assert res["dispositioned"] == []
    assert res["nonblocking_count"] == 0


def test_f3_t2_forged_skipped_heading_swallowing_a_real_section():
    agy_body = _F3_APPROVE_JSON + "\n```\n## codex — SKIPPED"
    report = _ev_report(
        "request_changes",
        _section("agy — Correctness", agy_body),
        _jsec("codex — Adversarial Security Probe (reserve)", _rev([_HIDDEN])),
    )
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("request_changes", "cross-check-blocking")
    assert "codex" not in res["vendors"]
    assert res["new_blocking"] == [_f3_hidden_entry()]


def test_f3_t3_unreadable_candidate_outside_vendor_sections():
    tail = '\n```\n## Notes\n{"verdict": "request_changes", "findings": ['
    report = _ev_report("approve", _section("agy — Correctness", _F3_APPROVE_JSON + tail))
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("request_changes", "cross-check-blocking")
    assert res["new_blocking"] == [
        {
            "vendor": "report",
            "fingerprint": None,
            "fp8": None,
            "severity": "blocking",
            "summary": "synthetic:extraction-error",
        }
    ]


def test_f3_t4_cross_check_honours_resolved(tmp_path):
    report = _f3_report("request_changes", _F3_APPROVE_JSON)
    ledger = _ledger(
        tmp_path, [{"files": ["app/db.py"], "class": "CWE-89", "disposition": "filed:#9"}]
    )
    res = _assert_schema(effective_verdict(report, load_resolved(ledger)))
    assert (res["verdict"], res["reason"]) == ("approve", "recomputed-approve")
    assert res["new_blocking"] == []
    assert res["dispositioned"] == []


def test_f3_t5_per_section_fields_survive_a_cross_check_fail(tmp_path):
    resolved = load_resolved(_ledger(tmp_path, [_led(_HIGH, "filed:#7")]))
    pre = json.dumps(_rev([_HIGH, _MEDIUM]))
    tail = "\n```\n## Notes\n" + json.dumps(_rev([_HIGH_B, _LOW]))
    report = _ev_report("request_changes", _section("agy — Correctness", pre + tail))
    res = _assert_schema(effective_verdict(report, resolved))
    assert (res["verdict"], res["reason"]) == ("request_changes", "cross-check-blocking")
    assert [(e["vendor"], e["fingerprint"]) for e in res["new_blocking"]] == [
        ("report", _vl.fingerprint(_HIGH_B))
    ]
    assert [(e["vendor"], e["fingerprint"]) for e in res["dispositioned"]] == [
        ("agy", _vl.fingerprint(_HIGH))
    ]
    assert res["nonblocking_count"] == 1


def test_f3_t6_cross_check_does_not_demand_non_empty_blocks():
    report = _ev_report("approve", _section("agy — Correctness", "LGTM, no issues"))
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("approve", "ok")
    assert res["new_blocking"] == []
    report = _ev_report("request_changes", _section("agy — Correctness", "LGTM, no issues"))
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("approve", "recomputed-approve")
    assert res["new_blocking"] == []
    assert second_review_logic._ev_cross_check(report, frozenset())["verdict"] == "approve"


@pytest.mark.parametrize(
    "header, agy_obj, required, verdict, reason",
    [
        ("approve", {"verdict": "error", "findings": []}, None, "error", "vendor-error:agy"),
        (
            "approve",
            {"findings": [_MEDIUM]},
            None,
            "unparseable",
            "verdict-missing:agy",
        ),
        ("error", _APPROVE_OBJ, None, "error", "header-error"),
        (
            "approve",
            _rev([_HIGH]),
            None,
            "request_changes",
            "new-blocking:agy",
        ),
        (
            "approve",
            _APPROVE_OBJ,
            {"agy", "codex"},
            "skipped",
            "vendor-missing:codex",
        ),
    ],
)
def test_f3_t7_cross_check_only_tightens(header, agy_obj, required, verdict, reason):
    tail = "\n```\n## Notes\n" + json.dumps(_rev([_HIDDEN]))
    report = _ev_report(header, _section("agy — Correctness", json.dumps(agy_obj) + tail))
    res = _assert_schema(effective_verdict(report, frozenset(), required_vendors=required))
    assert (res["verdict"], res["reason"]) == (verdict, reason)
    assert all(e["vendor"] != "report" for e in res["new_blocking"])
    if reason == "new-blocking:agy":
        assert [e["vendor"] for e in res["new_blocking"]] == ["agy"]


def test_f3_t8_runner_written_non_vendor_content_does_not_trip_it():
    unverified = {
        "status": "unverified",
        "reason": "codex_no_usage_envelope",
        "prompt_ceiling_bytes": 400000,
    }
    assessed = second_review_logic.assess_consumption(1000, {}, 6.0)
    context = (
        "## [ADVISORY] Full-context request — diff-centric mode (SPEC-379)\n```\n"
        "[ADVISORY] Reviewer requested full-file/full-repository context while "
        "--diff-only is on.\nReviewer: agy\nMatched pattern: full repository\n"
        "Action: Full-context request not fulfilled. If a specific artifact is needed,\n"
        "re-invoke with the named file passed as targeted context.\n```\n\n"
    )
    report = _ev_report(
        "approve",
        _AGY_CLEAN,
        "## codex — SKIPPED\n",
        f"## [ADVISORY] Prompt consumption unverified (#1718)\n```\n{json.dumps(unverified)}\n```\n\n",
        f"## [ADVISORY] Prompt consumption unverified (#1718)\n```\n{json.dumps(assessed)}\n```\n\n",
        context,
    )
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("approve", "ok")
    assert res["new_blocking"] == []


def test_f3_t9_cross_check_exception_never_escapes(monkeypatch):
    report = _f3_report("approve", _F3_APPROVE_JSON)
    real = _vl.extract_json_objects

    def wrapper(text, *a, **k):
        if text == report:
            raise RuntimeError("boom")
        return real(text, *a, **k)

    monkeypatch.setattr(_vl, "extract_json_objects", wrapper)
    res = _assert_schema(effective_verdict(report, frozenset()))
    assert (res["verdict"], res["reason"]) == ("error", "recompute-failed:RuntimeError")


def test_f3_t10_cli_reports_cross_check_blocking(tmp_path, capsys):
    p = _write(tmp_path, "r.md", _f3_report("request_changes", _F3_APPROVE_JSON))
    code, out, _ = _cli(["effective", "--file", p, "--ledger", "-"], capsys)
    assert code == 0 and len(out.splitlines()) == 1
    res = _assert_schema(json.loads(out))
    assert res["reason"] == "cross-check-blocking"


# -- #2502 Part 1: safe reads, --fail-exit, loader cache ---------------------- #
@contextmanager
def _hang_guard(seconds: int = 5):
    """Fail the test instead of hanging if a read blocks (FIFO regression)."""

    def _boom(signum, frame):
        raise AssertionError(f"read hung for more than {seconds}s")

    old = signal.signal(signal.SIGALRM, _boom)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def _err_json(out):
    res = json.loads(out)
    return res["verdict"], res["reason"]


def test_ev_f2_cli_refuses_symlinked_report_and_ledger(tmp_path, capsys):
    real = _write(tmp_path, "real.md", _ev_report("approve", _AGY_CLEAN))
    link = tmp_path / "link.md"
    link.symlink_to(real)
    code, out, _ = _cli(["effective", "--file", str(link), "--ledger", "-"], capsys)
    assert code == 0 and _err_json(out) == ("error", "report-unreadable")
    led = _ledger(tmp_path, [])
    led_link = tmp_path / "led-link.jsonl"
    led_link.symlink_to(led)
    code, out, _ = _cli(["effective", "--file", real, "--ledger", str(led_link)], capsys)
    assert code == 0 and _err_json(out) == ("error", "ledger-unreadable")


def test_ev_f3_cli_fifo_report_and_ledger_do_not_hang(tmp_path, capsys):
    p = _write(tmp_path, "r.md", _ev_report("approve", _AGY_CLEAN))
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with _hang_guard():
        code, out, _ = _cli(["effective", "--file", str(fifo), "--ledger", "-"], capsys)
        assert code == 0 and _err_json(out) == ("error", "report-unreadable")
        code, out, _ = _cli(["effective", "--file", p, "--ledger", str(fifo)], capsys)
        assert code == 0 and _err_json(out) == ("error", "ledger-unreadable")


def test_ev_f3_cli_oversize_report_and_ledger_fail_closed(tmp_path, capsys):
    cap = second_review_logic._load_validation_logic().MAX_READ_BYTES
    p = _write(tmp_path, "r.md", _ev_report("approve", _AGY_CLEAN))
    big = tmp_path / "big"
    big.write_bytes(b" " * (cap + 1))
    code, out, _ = _cli(["effective", "--file", str(big), "--ledger", "-"], capsys)
    assert _err_json(out) == ("error", "report-unreadable")
    code, out, _ = _cli(["effective", "--file", p, "--ledger", str(big)], capsys)
    assert _err_json(out) == ("error", "ledger-unreadable")


def test_ev_f4_fail_exit_allowlists_approve(tmp_path, capsys):
    ok = _write(tmp_path, "ok.md", _ev_report("approve", _AGY_CLEAN))
    rc = _write(
        tmp_path,
        "rc.md",
        _ev_report("request_changes", _jsec("agy — Correctness", _rev([_HIGH]))),
    )
    missing = str(tmp_path / "nope.md")
    base = ["effective", "--ledger", "-"]
    code, out, _ = _cli(base + ["--file", ok, "--fail-exit"], capsys)
    assert code == 0 and json.loads(out)["verdict"] == "approve"
    code, out, _ = _cli(base + ["--file", rc, "--fail-exit"], capsys)
    assert code == 1 and json.loads(out)["verdict"] == "request_changes"
    code, out, _ = _cli(base + ["--file", missing, "--fail-exit"], capsys)
    assert code == 1 and json.loads(out)["verdict"] == "error"
    code, out, _ = _cli(
        ["effective", "--file", ok, "--ledger", str(tmp_path), "--fail-exit"], capsys
    )
    assert code == 1 and _err_json(out) == ("error", "ledger-unreadable")
    # Default stays 0 for the same non-approving inputs.
    assert _cli(base + ["--file", rc], capsys)[0] == 0
    assert _cli(base + ["--file", missing], capsys)[0] == 0


def test_ev_f4_fail_exit_usage_error_stays_2(tmp_path, capsys):
    ok = _write(tmp_path, "ok.md", _ev_report("approve", _AGY_CLEAN))
    code, _, _ = _cli(
        ["effective", "--file", ok, "--ledger", "-", "--vendors", "bogus", "--fail-exit"], capsys
    )
    assert code == 2


def test_ev_f5_failed_load_leaves_no_cached_module(monkeypatch):
    name = "_second_review_validation_logic"
    monkeypatch.delitem(sys.modules, name, raising=False)

    def boom(_mod):
        raise RuntimeError("load failed")

    fake_spec = types.SimpleNamespace(loader=types.SimpleNamespace(exec_module=boom))
    with monkeypatch.context() as m:
        m.setattr(
            second_review_logic.importlib.util, "spec_from_file_location", lambda *a, **k: fake_spec
        )
        m.setattr(
            second_review_logic.importlib.util,
            "module_from_spec",
            lambda spec: types.ModuleType(name),
        )
        with pytest.raises(RuntimeError):
            second_review_logic._load_validation_logic()
        assert name not in sys.modules
    mod = second_review_logic._load_validation_logic()
    assert hasattr(mod, "load_ledger") and sys.modules[name] is mod
