"""Tests for scripts/oversight/validation_logic.py — dedup fingerprinting +
verdict aggregation (SPEC-334).

These exercise the PURE public interface (extract_json_objects, fingerprint,
compute_verdict, record_ledger_entry) with synthetic content strings and tmp
ledgers — no subprocess, no live model run (binding 8 / spec R6).

Coverage:
  AC-1 — critical is NOT collapsed to blocking (canonical 7-rank ordering).
  AC-2 — a `type`-only finding (codex) matches a ledger entry recorded with the
         same class string; symmetric for `category`-only (agy).
  binding 6 — robust extractor: brace-in-string, escaped quotes, fence-absent.
  binding 7 — empty parse: strict → error, non-strict → approve.
  dedup    — new-vs-seen split; verdict keyed on NEW blocking.
  record   — round-trip: write then read back into the seen set.
"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
from contextlib import contextmanager
from pathlib import Path

import pytest

_MOD_PATH = Path(__file__).resolve().parents[2] / "scripts" / "oversight" / "validation_logic.py"
_spec = importlib.util.spec_from_file_location("validation_logic", _MOD_PATH)
assert _spec is not None and _spec.loader is not None
validation_logic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validation_logic)

extract_json_objects = validation_logic.extract_json_objects
fingerprint = validation_logic.fingerprint
compute_verdict = validation_logic.compute_verdict
record_ledger_entry = validation_logic.record_ledger_entry
load_ledger = validation_logic.load_ledger


def _fenced(obj: dict) -> str:
    return "some prose\n```json\n" + json.dumps(obj) + "\n```\n"


# ── extract_json_objects (binding 6) ──────────────────────────────────────────
def test_extract_from_fence():
    block = {"reviewer": "agy", "findings": [], "verdict": "approve"}
    objs = extract_json_objects(_fenced(block))
    assert objs == [block]


def test_extract_brace_inside_string_not_fooled():
    # A `{` inside a JSON string value must not break balance tracking.
    block = {"findings": [{"severity": "high", "description": "bad {brace} here"}]}
    objs = extract_json_objects(_fenced(block))
    assert objs == [block]


def test_extract_escaped_quote_in_string():
    # A `"` inside a JSON string value (escaped) must not be treated as the end of
    # the string by the brace walker — the object must still parse intact.
    block = {"findings": [{"severity": "low", "description": 'has " quote and { brace'}]}
    objs = extract_json_objects(_fenced(block))
    assert objs == [block]
    assert objs[0]["findings"][0]["description"] == 'has " quote and { brace'


def test_extract_bare_no_fence_fallback():
    # codex/agy may emit bare JSON with no ```json fence.
    block = {"findings": [{"severity": "blocking"}]}
    text = "preamble\n" + json.dumps(block) + "\ntrailer"
    objs = extract_json_objects(text)
    assert objs == [block]


def test_extract_malformed_json_skipped():
    text = "```json\n{not valid json,,,}\n```"
    assert extract_json_objects(text) == []


# ── fingerprint (binding 5 / AC-2) ────────────────────────────────────────────
def test_fingerprint_type_matches_recorded_class():
    # codex emits `type`; ledger records `class`. Same files + same string → match.
    finding = {"files": ["a.sh"], "type": "bash"}
    fp = fingerprint(finding)
    ledger_entry = {"files": ["a.sh"], "class": "bash"}
    assert fp == validation_logic._ledger_fingerprint(ledger_entry)


def test_fingerprint_category_matches_recorded_class():
    # agy emits `category`; symmetric to the codex case.
    finding = {"files": ["a.md"], "category": "schema"}
    fp = fingerprint(finding)
    ledger_entry = {"files": ["a.md"], "class": "schema"}
    assert fp == validation_logic._ledger_fingerprint(ledger_entry)


def test_fingerprint_singular_file_key():
    a = fingerprint({"file": "x.sh", "type": "bash"})
    b = fingerprint({"files": ["x.sh"], "category": "bash"})
    assert a == b


def test_fingerprint_files_order_independent():
    a = fingerprint({"files": ["a", "b"], "type": "x"})
    b = fingerprint({"files": ["b", "a"], "type": "x"})
    assert a == b


# ── compute_verdict: severity ordering (AC-1, binding 2) ──────────────────────
def test_critical_not_collapsed_to_blocking(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [{"findings": [{"severity": "critical", "files": ["a"], "type": "x"}]}]
    result = compute_verdict(blocks, ledger)
    assert result["highest_severity"] == "critical"


def test_high_not_collapsed_to_blocking(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [{"findings": [{"severity": "high", "files": ["a"], "type": "x"}]}]
    result = compute_verdict(blocks, ledger)
    assert result["highest_severity"] == "high"


def test_highest_picks_most_severe(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [
        {
            "findings": [
                {"severity": "warning", "files": ["a"], "type": "x"},
                {"severity": "critical", "files": ["b"], "type": "y"},
                {"severity": "low", "files": ["c"], "type": "z"},
            ]
        }
    ]
    result = compute_verdict(blocks, ledger)
    assert result["highest_severity"] == "critical"


# ── compute_verdict: dedup new-vs-seen split ──────────────────────────────────
def test_new_blocking_drives_request_changes(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [{"findings": [{"severity": "blocking", "files": ["a"], "type": "x"}]}]
    result = compute_verdict(blocks, ledger)
    assert result["verdict"] == "request_changes"
    assert result["new_blocking_count"] == 1
    assert result["blocking_count"] == 1
    assert result["dedup_count"] == 0


def test_seen_finding_does_not_gate(tmp_path):
    # A finding whose (files, class) was recorded with a RESOLVING disposition
    # (fixed) is deduped and does not gate (#983: only resolving dispositions
    # silence).
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"files": ["a"], "class": "x", "disposition": "fixed"}) + "\n")
    blocks = [{"findings": [{"severity": "blocking", "files": ["a"], "type": "x"}]}]
    result = compute_verdict(blocks, str(ledger))
    assert result["verdict"] == "approve"
    assert result["blocking_count"] == 1
    assert result["new_blocking_count"] == 0
    assert result["dedup_count"] == 1


def test_attacks_list_also_counted(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [{"attacks": [{"severity": "high", "files": ["a"], "category": "x"}]}]
    result = compute_verdict(blocks, ledger)
    assert result["new_blocking_count"] == 1


def test_non_blocking_severities_ignored_for_count(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [
        {
            "findings": [
                {"severity": "warning", "files": ["a"], "type": "x"},
                {"severity": "low", "files": ["b"], "type": "y"},
            ]
        }
    ]
    result = compute_verdict(blocks, ledger)
    assert result["blocking_count"] == 0
    assert result["verdict"] == "approve"
    assert result["highest_severity"] == "warning"


# ── compute_verdict: empty parse (binding 7) ──────────────────────────────────
def test_empty_strict_is_error(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    result = compute_verdict([], ledger, strict_empty=True)
    assert result["verdict"] == "error"


def test_empty_non_strict_is_approve(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    result = compute_verdict([], ledger, strict_empty=False)
    assert result["verdict"] == "approve"
    assert result["new_blocking_count"] == 0


# ── compute_verdict: reviewer error block fails closed (#670) ─────────────────
def test_error_verdict_block_gates(tmp_path):
    # A reviewer timeout emits {"verdict":"error","findings":[]}: zero findings,
    # but it must NOT approve — the reviewer never reviewed.
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [{"verdict": "error", "findings": []}]
    result = compute_verdict(blocks, ledger)
    assert result["verdict"] == "request_changes"
    assert result["new_blocking_count"] == 1
    assert result["highest_severity"] == "blocking"


def test_error_verdict_block_not_dedup_silenced(tmp_path):
    # An error block has no stable fingerprint, so a populated ledger can never
    # silence it — it always counts as NEW blocking.
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"files": [], "class": "", "disposition": "noise"}) + "\n")
    blocks = [{"verdict": "error", "findings": []}]
    result = compute_verdict(blocks, str(ledger))
    assert result["verdict"] == "request_changes"
    assert result["new_blocking_count"] == 1


def test_error_block_alongside_clean_block_still_gates(tmp_path):
    # One reviewer approves cleanly, the other errored out: the aggregate must
    # gate on the error rather than approve on the clean half.
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [
        {"verdict": "approve", "findings": []},
        {"verdict": "error", "findings": []},
    ]
    result = compute_verdict(blocks, ledger)
    assert result["verdict"] == "request_changes"
    assert result["new_blocking_count"] == 1


def test_approve_verdict_block_does_not_gate(tmp_path):
    # A clean block with a non-error verdict and no blocking findings approves —
    # the error gating must not fire on ordinary verdicts.
    ledger = str(tmp_path / "ledger.jsonl")
    blocks = [{"verdict": "approve", "findings": []}]
    result = compute_verdict(blocks, ledger)
    assert result["verdict"] == "approve"
    assert result["new_blocking_count"] == 0


# ── load_ledger tolerance (spec R1) ───────────────────────────────────────────
def test_load_ledger_missing_file(tmp_path):
    assert load_ledger(str(tmp_path / "nope.jsonl")) == set()


def test_load_ledger_skips_malformed_lines(tmp_path):
    # Two well-formed RESOLVING entries plus junk: only the two valid, resolving
    # entries contribute silencing keys (#983 gates non-resolving dispositions).
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        json.dumps({"files": ["a"], "class": "x", "disposition": "fixed"})
        + "\n"
        + "not json\n"
        + "\n"
        + json.dumps({"files": ["b"], "class": "y", "disposition": "filed:#42"})
        + "\n"
    )
    seen = load_ledger(str(ledger))
    assert len(seen) == 2


# ── record_ledger_entry round-trip (binding 4) ────────────────────────────────
def test_record_then_dedup_round_trip(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    record_ledger_entry(
        {"files": ["a.sh"], "class": "bash", "disposition": "fixed"},
        str(ledger),
    )
    # A subsequent codex finding (type=bash) on the same file must be seen.
    blocks = [{"findings": [{"severity": "high", "files": ["a.sh"], "type": "bash"}]}]
    result = compute_verdict(blocks, str(ledger))
    assert result["new_blocking_count"] == 0
    assert result["verdict"] == "approve"


def test_record_appends_one_line(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    record_ledger_entry({"files": ["a"], "class": "x", "disposition": "noise"}, str(ledger))
    record_ledger_entry({"files": ["b"], "class": "y", "disposition": "fixed"}, str(ledger))
    lines = [ln for ln in ledger.read_text().splitlines() if ln.strip()]
    assert len(lines) == 2
    entry = json.loads(lines[0])
    assert entry["files"] == ["a"]
    assert entry["class"] == "x"
    assert entry["disposition"] == "noise"
    assert entry["ts"].endswith("Z")


# ── #983: only RESOLVING dispositions silence; degenerate keys never silence ──
def test_noise_disposition_does_not_silence(tmp_path):
    # The core #983 failure scenario: a finding recorded with disposition `noise`
    # must NOT silence a later blocking finding with the same (files, class).
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        json.dumps({"files": ["views.py"], "class": "security", "disposition": "noise"}) + "\n"
    )
    blocks = [
        {
            "findings": [
                {"severity": "critical", "files": ["views.py"], "category": "security"},
            ]
        }
    ]
    result = compute_verdict(blocks, str(ledger))
    assert result["new_blocking_count"] == 1
    assert result["verdict"] == "request_changes"


def test_residual_disposition_does_not_silence(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        json.dumps({"files": ["a.py"], "class": "bug", "disposition": "residual"}) + "\n"
    )
    blocks = [{"findings": [{"severity": "high", "files": ["a.py"], "type": "bug"}]}]
    result = compute_verdict(blocks, str(ledger))
    assert result["new_blocking_count"] == 1
    assert result["verdict"] == "request_changes"


def test_missing_disposition_does_not_silence(tmp_path):
    # A legacy/hand-written entry with no `disposition` field is non-resolving.
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"files": ["a.py"], "class": "bug"}) + "\n")
    blocks = [{"findings": [{"severity": "high", "files": ["a.py"], "type": "bug"}]}]
    result = compute_verdict(blocks, str(ledger))
    assert result["new_blocking_count"] == 1


def test_filed_disposition_silences(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        json.dumps({"files": ["a.py"], "class": "bug", "disposition": "filed:#123"}) + "\n"
    )
    blocks = [{"findings": [{"severity": "high", "files": ["a.py"], "type": "bug"}]}]
    result = compute_verdict(blocks, str(ledger))
    assert result["new_blocking_count"] == 0
    assert result["verdict"] == "approve"


def test_gaming_preemptive_noise_does_not_silence_unrelated_finding(tmp_path):
    # A gaming worker preemptively records `noise` for views.py/security, then an
    # UNRELATED critical security finding surfaces in views.py. It must gate.
    ledger = tmp_path / "ledger.jsonl"
    record_ledger_entry(
        {"files": ["views.py"], "class": "security", "disposition": "noise"},
        str(ledger),
    )
    blocks = [
        {
            "attacks": [
                {"severity": "critical", "files": ["views.py"], "category": "security"},
            ]
        }
    ]
    result = compute_verdict(blocks, str(ledger))
    assert result["new_blocking_count"] == 1
    assert result["verdict"] == "request_changes"


def test_degenerate_resolving_entry_never_silences(tmp_path):
    # Even a RESOLVING entry with no files and no class is degenerate ([[], ""]):
    # it must not silence a class-less/file-less blocking finding (#983/#670).
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"files": [], "class": "", "disposition": "fixed"}) + "\n")
    blocks = [{"findings": [{"severity": "blocking"}]}]
    result = compute_verdict(blocks, str(ledger))
    assert result["new_blocking_count"] == 1
    assert load_ledger(str(ledger)) == set()


def test_is_resolving_predicate():
    _is_resolving = validation_logic._is_resolving
    assert _is_resolving("fixed")
    assert _is_resolving("FIXED")
    assert _is_resolving("filed:#7")
    assert not _is_resolving("noise")
    assert not _is_resolving("residual")
    assert not _is_resolving("filed:#")  # no issue number
    assert not _is_resolving("")
    assert not _is_resolving(None)


# ── _cmd_process: preserve existing request_changes verdict (#683) ────────────
def test_cmd_process_preserves_request_changes_with_medium_findings(tmp_path):
    """A reviewer's explicit request_changes (medium findings only) must not be
    laundered into approve by compute_verdict's new_blocking_count==0 logic.
    regression test for #683."""
    vl = validation_logic  # already imported at module level

    ledger = str(tmp_path / "ledger.jsonl")
    # Simulate the second-review output file AFTER second_review_logic.py aggregate
    # has already set verdict: request_changes for a medium-only reviewer response.
    reviewer_json = json.dumps(
        {
            "reviewer": "agy",
            "verdict": "request_changes",
            "findings": [
                {
                    "severity": "medium",
                    "file": "foo.py",
                    "line": 1,
                    "finding": "medium issue",
                    "why": "why",
                    "suggestion": "fix",
                }
            ],
        }
    )
    content = (
        "# Second Review — Step 3\n"
        "Score: 0.35 | Timestamp: 20260623T000000\n"
        "verdict: request_changes\n"  # already set by aggregate
        "reviewed_range: abc..def\n"
        "highest_severity: medium\n"
        "unresolved_findings: 0\n"
        "blocking_count: 0\n"
        "new_blocking_count: 0\n"
        "\n"
        "## agy — Correctness + Spec Adherence\n"
        "```json\n" + reviewer_json + "\n```\n"
    )
    outfile = tmp_path / "step3-review.md"
    outfile.write_text(content)

    # Call _cmd_process via the CLI shim (argparse namespace).
    import argparse

    args = argparse.Namespace(
        file=str(outfile),
        ledger=ledger,
        strict_empty=False,
        func=vl._cmd_process,
    )
    rc = vl._cmd_process(args)
    assert rc == 0

    result_text = outfile.read_text()
    # verdict must remain request_changes (not laundered to approve)
    assert "verdict: request_changes" in result_text
    assert "verdict: approve" not in result_text
    # new_blocking_count must be non-zero to signal the blocking intent
    assert "new_blocking_count: 0\n" not in result_text


def test_cmd_process_does_not_preserve_approve_when_compute_agrees(tmp_path):
    """When aggregate set verdict: approve and compute_verdict also approves,
    the approve verdict is preserved unchanged (#683 — no regression on clean path)."""
    vl = validation_logic
    ledger = str(tmp_path / "ledger.jsonl")
    reviewer_json = json.dumps(
        {
            "reviewer": "agy",
            "verdict": "approve",
            "findings": [],
        }
    )
    content = (
        "# Second Review — Step 3\n"
        "Score: 0.35 | Timestamp: 20260623T000000\n"
        "verdict: approve\n"
        "reviewed_range: abc..def\n"
        "highest_severity: none\n"
        "unresolved_findings: 0\n"
        "blocking_count: 0\n"
        "new_blocking_count: 0\n"
        "\n"
        "## agy — Correctness + Spec Adherence\n"
        "```json\n" + reviewer_json + "\n```\n"
    )
    outfile = tmp_path / "step3-review.md"
    outfile.write_text(content)
    import argparse

    args = argparse.Namespace(
        file=str(outfile),
        ledger=ledger,
        strict_empty=False,
        func=vl._cmd_process,
    )
    rc = vl._cmd_process(args)
    assert rc == 0
    result_text = outfile.read_text()
    assert "verdict: approve" in result_text
    assert "verdict: request_changes" not in result_text


# ── _cmd_process: verdict must be RE-KEYED, not dropped (#982) ─────────────────
def test_cmd_process_upgrades_approve_to_request_changes_on_hidden_blocking(tmp_path):
    """aggregate keys the per-reviewer verdict solely off data['verdict'], so a
    reviewer returning {"verdict":"approve"} with a CRITICAL finding leaves the
    file at `verdict: approve`. compute_verdict counts that critical as a NEW
    blocking finding → request_changes; that upgrade MUST land in the file. The
    old rewrite anchored on `^verdict: pending$` — already rewritten to `approve`
    by aggregate — so it matched nothing and the blocking finding was lost
    (#982)."""
    vl = validation_logic
    ledger = str(tmp_path / "ledger.jsonl")
    reviewer_json = json.dumps(
        {
            "reviewer": "agy",
            "verdict": "approve",  # reviewer said approve …
            "findings": [
                {
                    "severity": "critical",
                    "file": "views.py",
                    "line": 1,
                    "finding": "SQL injection",
                    "why": "unsanitized",
                    "suggestion": "param",
                }
            ],
        }
    )  # … but shipped a CRITICAL finding
    content = (
        "# Second Review — Step 3\n"
        "Score: 0.70 | Timestamp: 20260716T000000\n"
        "verdict: approve\n"  # already rewritten by aggregate
        "reviewed_range: abc..def\n"
        "highest_severity: critical\n"  # aggregate DID record the severity
        "unresolved_findings: 1\n"
        "blocking_count: 0\n"
        "new_blocking_count: 0\n"
        "\n"
        "## agy — Correctness + Spec Adherence\n"
        "```json\n" + reviewer_json + "\n```\n"
    )
    outfile = tmp_path / "step3-review.md"
    outfile.write_text(content)
    import argparse

    args = argparse.Namespace(
        file=str(outfile),
        ledger=ledger,
        strict_empty=False,
        func=vl._cmd_process,
    )
    rc = vl._cmd_process(args)
    assert rc == 0
    result_text = outfile.read_text()
    # The blocking verdict computed here must be written to the file.
    assert "verdict: request_changes" in result_text
    assert "verdict: approve" not in result_text
    assert "highest_severity: critical" in result_text
    assert "new_blocking_count: 1" in result_text
    assert "blocking_count: 1" in result_text


def test_cmd_process_error_verdict_upgrades_approve(tmp_path):
    """A reviewer block that failed to review ({"verdict":"error"}) is a #670
    fail-closed signal. Even if the file header says `approve`, `process` must
    re-key it to error (the strongest verdict), never leave it approve."""
    vl = validation_logic
    ledger = str(tmp_path / "ledger.jsonl")
    reviewer_json = json.dumps({"reviewer": "codex", "verdict": "error", "findings": []})
    content = (
        "# Second Review — Step 3\n"
        "Score: 0.70 | Timestamp: 20260716T000000\n"
        "verdict: approve\n"
        "reviewed_range: abc..def\n"
        "highest_severity: none\n"
        "unresolved_findings: 0\n"
        "blocking_count: 0\n"
        "new_blocking_count: 0\n"
        "\n"
        "## codex — Adversarial Security Probe (reserve)\n"
        "```json\n" + reviewer_json + "\n```\n"
    )
    outfile = tmp_path / "step3-review.md"
    outfile.write_text(content)
    import argparse

    args = argparse.Namespace(
        file=str(outfile),
        ledger=ledger,
        strict_empty=False,
        func=vl._cmd_process,
    )
    assert vl._cmd_process(args) == 0
    result_text = outfile.read_text()
    assert "verdict: request_changes" in result_text
    assert "verdict: approve" not in result_text
    assert "new_blocking_count: 1" in result_text


# ── silenced-finding audit trail (#1799) ──────────────────────────────────────
def _ledger_with(tmp_path, files, cls, disposition="fixed"):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"files": files, "class": cls, "disposition": disposition}) + "\n")
    return str(ledger)


def test_silenced_lists_deduped_finding(tmp_path):
    ledger = _ledger_with(tmp_path, ["a"], "x")
    blocks = [
        {
            "findings": [
                {"severity": "High", "files": ["a"], "type": "x", "finding": "boom"},
                {"severity": "high", "files": ["b"], "type": "y", "finding": "new"},
            ]
        }
    ]
    result = compute_verdict(blocks, ledger)
    assert result["dedup_count"] == 1
    assert result["silenced"] == [
        {
            "fingerprint": fingerprint(blocks[0]["findings"][0]),
            "severity": "high",
            "summary": "boom",
        }
    ]
    assert len(result["silenced"]) == result["dedup_count"]


def test_silenced_empty_without_ledger_hit(tmp_path):
    blocks = [{"findings": [{"severity": "high", "files": ["a"], "type": "x"}]}]
    result = compute_verdict(blocks, str(tmp_path / "none.jsonl"))
    assert result["silenced"] == []
    assert len(result["silenced"]) == result["dedup_count"] == 0


def test_silenced_excludes_non_blocking_and_degenerate(tmp_path):
    ledger = _ledger_with(tmp_path, ["a"], "x")
    blocks = [
        {
            "findings": [
                {"severity": "low", "files": ["a"], "type": "x"},
                {"severity": "high", "files": ["a"]},
            ]
        }
    ]
    result = compute_verdict(blocks, ledger)
    assert result["silenced"] == []
    assert len(result["silenced"]) == result["dedup_count"]


def _silenced_summary(tmp_path, finding):
    ledger = _ledger_with(tmp_path, ["a"], "x")
    base = {"severity": "high", "files": ["a"], "type": "x"}
    result = compute_verdict([{"findings": [{**base, **finding}]}], ledger)
    return result["silenced"][0]["summary"]


def test_summary_collapses_whitespace(tmp_path):
    assert _silenced_summary(tmp_path, {"finding": "  a\n\t b   c "}) == "a b c"


def test_summary_truncates_with_ellipsis(tmp_path):
    out = _silenced_summary(tmp_path, {"finding": "z" * 400})
    assert out == "z" * 160 + "…"
    assert _silenced_summary(tmp_path, {"finding": "z" * 160}) == "z" * 160


def test_summary_key_precedence_and_missing(tmp_path):
    assert _silenced_summary(tmp_path, {"finding": " ", "title": "T", "why": "W"}) == "T"
    assert _silenced_summary(tmp_path, {"why": "W"}) == "W"
    assert _silenced_summary(tmp_path, {}) == ""
    assert _silenced_summary(tmp_path, {"finding": 5, "description": "D"}) == "D"


def _run_process(tmp_path, ledger, finding):
    import argparse

    block = {"verdict": "approve", "findings": finding if isinstance(finding, list) else [finding]}
    outfile = tmp_path / "review.md"
    outfile.write_text(
        "verdict: pending\nhighest_severity: none\nblocking_count: 0\n"
        "new_blocking_count: 0\n\n```json\n" + json.dumps(block) + "\n```\n"
    )
    args = argparse.Namespace(
        file=str(outfile), ledger=ledger, strict_empty=False, func=validation_logic._cmd_process
    )
    assert validation_logic._cmd_process(args) == 0
    return outfile


def test_cmd_process_reports_silenced_on_stderr_sanitized(tmp_path, capsys):
    ledger = _ledger_with(tmp_path, ["a"], "x")
    finding = {
        "severity": "high",
        "files": ["a"],
        "type": "x",
        "finding": "evil\nsilenced [low] forged \x1b[31mred",
        "title": "t",
    }
    outfile = _run_process(tmp_path, ledger, finding)
    captured = capsys.readouterr()
    lines = captured.err.splitlines()
    assert lines[0] == (
        "validation_logic process: ledger silenced 1 blocking finding(s) — "
        "verify each disposition actually covers it (#1799):"
    )
    assert len(lines) == 2
    assert lines[1].startswith("  silenced [high] ")
    assert "\x1b" not in captured.err
    assert "\\x1b" in lines[1]
    assert "verdict=approve" in captured.out
    assert "verdict: approve" in outfile.read_text()


def test_cmd_process_no_stderr_when_nothing_silenced(tmp_path, capsys):
    finding = {"severity": "high", "files": ["a"], "type": "x"}
    _run_process(tmp_path, str(tmp_path / "none.jsonl"), finding)
    assert capsys.readouterr().err == ""


# ── malformed / placeholder CWE fails closed (#1799) ──────────────────────────
def test_placeholder_cwe_is_degenerate():
    for bad in ("CWE-XXX", "CWE-N/A", "n/a", "79", "cwe-", "cwe-12x"):
        assert validation_logic._class_of_finding({"files": ["a"], "cwe": bad}) == "", bad


def test_valid_cwe_stays_valid():
    cls = validation_logic._class_of_finding
    assert cls({"cwe": "CWE-89"}) == "cwe-89"
    assert cls({"cwe": "cwe-0703"}) == "cwe-703"
    assert cls({"cwe": "CWE-79: XSS"}) == "cwe-79"


def test_category_and_type_not_cwe_validated():
    cls = validation_logic._class_of_finding
    assert cls({"category": "other", "cwe": "CWE-XXX"}) == "other"
    assert cls({"type": "n/a"}) == "n/a"


def test_placeholder_cwe_ledger_entry_does_not_silence(tmp_path):
    ledger = _ledger_with(tmp_path, ["a.py"], "CWE-XXX", "filed:#9")
    blocks = [{"findings": [{"severity": "high", "file": "a.py", "cwe": "CWE-XXX"}]}]
    result = compute_verdict(blocks, ledger)
    assert result["new_blocking_count"] == 1
    assert result["dedup_count"] == 0
    assert result["silenced"] == []
    assert result["verdict"] == "request_changes"


def _many_silenced(tmp_path, n):
    ledger = tmp_path / "ledger.jsonl"
    findings = []
    with ledger.open("w") as fh:
        for i in range(n):
            fh.write(json.dumps({"files": [f"f{i}"], "class": "x", "disposition": "fixed"}) + "\n")
            findings.append({"severity": "high", "files": [f"f{i}"], "type": "x"})
    return str(ledger), findings


def test_cmd_process_truncates_long_fingerprint_in_stderr(tmp_path, capsys):
    long_path = "p" * 5000
    ledger = _ledger_with(tmp_path, [long_path], "x")
    _run_process(tmp_path, ledger, {"severity": "high", "files": [long_path], "type": "x"})
    line = capsys.readouterr().err.splitlines()[1]
    assert "p" * 150 in line
    assert "p" * 201 not in line
    assert " — " in line and "…" in line
    result = compute_verdict(
        [{"findings": [{"severity": "high", "files": [long_path], "type": "x"}]}], ledger
    )
    assert long_path in result["silenced"][0]["fingerprint"]


def test_cmd_process_caps_listed_entries(tmp_path, capsys):
    ledger, findings = _many_silenced(tmp_path, 53)
    _run_process(tmp_path, ledger, findings)
    lines = capsys.readouterr().err.splitlines()
    assert "silenced 53 blocking" in lines[0]
    assert len(lines) == 1 + 50 + 1
    assert lines[-1] == "  … and 3 more silenced finding(s) not listed"


def test_cmd_process_exactly_cap_has_no_more_line(tmp_path, capsys):
    ledger, findings = _many_silenced(tmp_path, 50)
    _run_process(tmp_path, ledger, findings)
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 51
    assert not any("more silenced" in ln for ln in lines)


# ── #2084: compute_verdict_from_set core ──────────────────────────────────────
_HIGH_A = {"severity": "high", "file": "a.py", "category": "logic-error", "finding": "x"}
_DEGEN = {"severity": "high", "files": ["a.py"], "finding": "no class"}
_MEDIUM_M = {"severity": "medium", "file": "m.py", "category": "x", "finding": "m"}
_MAJOR_A = {"severity": "major", "file": "a.py", "category": "logic-error", "finding": "bad"}
_SYNTH_MS = {"fingerprint": None, "severity": "blocking", "summary": "synthetic:malformed-severity"}


def _core_corpus():
    """(blocks, ledger_lines, strict_empty) cases covering every counted path."""
    fixed = json.dumps({"files": ["a.py"], "class": "logic-error", "disposition": "fixed"})
    noise = json.dumps({"files": ["a.py"], "class": "logic-error", "disposition": "noise"})
    degen_silence = json.dumps({"files": ["a.py"], "class": "", "disposition": "fixed"})
    return [
        ([], [], False),
        ([], [], True),
        ([{"verdict": "error", "findings": []}], [], False),
        ([{"verdict": "error", "findings": [], "extraction_error": "offset 3"}], [], False),
        ([{"verdict": "request_changes", "findings": None}], [], False),
        ([{"verdict": "reject", "findings": []}], [], False),
        ([{"verdict": "request_changes", "findings": []}], [], False),
        ([{"verdict": "approve", "findings": [_HIGH_A]}], [], False),
        ([{"verdict": "approve", "findings": [_HIGH_A]}], [fixed], False),
        (
            [{"findings": [{"severity": "critical", "files": ["b.py"], "type": "t"}, _HIGH_A]}],
            [fixed],
            False,
        ),
        ([{"findings": [{"severity": "blocking", "files": ["c.py"], "type": "t"}]}], [], False),
        ([{"findings": [_DEGEN]}], [degen_silence], False),
        ([{"findings": [_HIGH_A]}], [noise], False),
        (
            [{"findings": [{"severity": "medium", "finding": "m"}, {"severity": "low"}]}],
            [],
            False,
        ),
        ([{"verdict": "approve", "findings": [1, "x", None, {"severity": "medium"}]}], [], False),
        ([{"attacks": [_HIGH_A], "findings": [{"severity": "low"}]}], [fixed, "not json"], False),
        ([{"verdict": "request_changes", "findings": [_MEDIUM_M, _MAJOR_A]}], [], False),
        ([{"verdict": "approve", "findings": [_MEDIUM_M, "string", 7]}], [], False),
    ]


def _seen_from(tmp_path, lines):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text("".join(ln + "\n" for ln in lines))
    return str(ledger)


def test_compute_verdict_is_byte_identical_to_core_projection(tmp_path):
    for blocks, lines, strict in _core_corpus():
        ledger = _seen_from(tmp_path, lines)
        got = validation_logic.compute_verdict(blocks, ledger, strict_empty=strict)
        core = validation_logic.compute_verdict_from_set(
            blocks, load_ledger(ledger), strict_empty=strict
        )
        projected = {
            k: v for k, v in core.items() if k not in ("new_blocking", "nonblocking_count")
        }
        assert json.dumps(got) == json.dumps(projected)
        assert list(got) == [
            "verdict",
            "highest_severity",
            "blocking_count",
            "new_blocking_count",
            "dedup_count",
            "silenced",
        ]


def test_compute_verdict_from_set_invariants(tmp_path):
    synthetic = {
        "synthetic:extraction-error",
        "synthetic:vendor-error",
        "synthetic:malformed",
        "synthetic:basis-less",
        "synthetic:malformed-severity",
    }
    for blocks, lines, strict in _core_corpus():
        core = validation_logic.compute_verdict_from_set(
            blocks, load_ledger(_seen_from(tmp_path, lines)), strict_empty=strict
        )
        assert list(core)[-2:] == ["new_blocking", "nonblocking_count"]
        assert len(core["new_blocking"]) == core["new_blocking_count"]
        assert len(core["silenced"]) == core["dedup_count"]
        for entry in core["new_blocking"]:
            if entry["fingerprint"] is None:
                assert entry["severity"] == "blocking"
                assert entry["summary"] in synthetic
        expected_nonblocking = sum(
            1
            for b in blocks
            for key in ("findings", "attacks")
            for i in (b.get(key) if isinstance(b.get(key), list) else [])
            if validation_logic._item_severity(i) is not None
            and validation_logic._item_severity(i) not in validation_logic.BLOCKING_SEVERITIES
        )
        assert core["nonblocking_count"] == expected_nonblocking


@pytest.mark.parametrize(
    "block, summary",
    [
        ({"verdict": "error", "findings": []}, "synthetic:vendor-error"),
        (
            {"verdict": "error", "findings": [], "extraction_error": "x"},
            "synthetic:extraction-error",
        ),
        ({"verdict": "request_changes", "findings": None}, "synthetic:malformed"),
        ({"verdict": "reject", "findings": []}, "synthetic:malformed"),
        ({"verdict": "request_changes", "findings": []}, "synthetic:basis-less"),
    ],
)
def test_core_synthetic_new_blocking_entry_is_exact(block, summary):
    core = validation_logic.compute_verdict_from_set([block], frozenset())
    assert core["new_blocking"] == [
        {"fingerprint": None, "severity": "blocking", "summary": summary}
    ]
    assert core["new_blocking_count"] == 1 and core["verdict"] == "request_changes"


def test_core_new_blocking_vs_silenced_split_and_nonblocking_count():
    seen = frozenset({validation_logic.fingerprint(_HIGH_A)})
    other = {"severity": "critical", "file": "z.py", "category": "injection", "finding": "rce"}
    medium = {"severity": "medium", "file": "m.py", "category": "x", "finding": "m"}
    core = validation_logic.compute_verdict_from_set(
        [{"findings": [_HIGH_A, other, medium, {"severity": "low"}, "junk", 3]}], seen
    )
    # "junk" and 3 are severity-invalid: one synthetic for the block (#2084 F2).
    assert core["new_blocking"][0] == _SYNTH_MS
    assert [(e["severity"], e["summary"]) for e in core["new_blocking"][1:]] == [
        ("critical", validation_logic._summarize(other))
    ]
    assert core["new_blocking"][1]["fingerprint"] == validation_logic.fingerprint(other)
    assert [e["fingerprint"] for e in core["silenced"]] == [validation_logic.fingerprint(_HIGH_A)]
    assert core["nonblocking_count"] == 2
    assert (core["blocking_count"], core["new_blocking_count"], core["dedup_count"]) == (3, 2, 1)


@pytest.mark.parametrize("sev", ["critical", "high", "blocking"])
def test_core_blocking_severities_each_block(sev):
    item = {"severity": sev, "file": "q.py", "category": "c", "finding": "f"}
    core = validation_logic.compute_verdict_from_set([{"findings": [item]}], frozenset())
    assert core["verdict"] == "request_changes"
    assert [e["severity"] for e in core["new_blocking"]] == [sev]
    assert core["nonblocking_count"] == 0


@pytest.mark.parametrize("sev", ["medium", "low", "none"])
def test_core_non_blocking_severities_never_block(sev):
    item = {"severity": sev, "file": "q.py", "category": "c", "finding": "f"}
    core = validation_logic.compute_verdict_from_set([{"findings": [item]}], frozenset())
    assert core["verdict"] == "approve" and core["new_blocking"] == []
    assert core["nonblocking_count"] == 1


def test_core_seen_is_used_only_through_membership():
    class _Seen:
        def __contains__(self, fp):
            return fp == validation_logic.fingerprint(_HIGH_A)

    core = validation_logic.compute_verdict_from_set([{"findings": [_HIGH_A]}], _Seen())
    assert core["verdict"] == "approve" and core["dedup_count"] == 1


# ── #2084 F2: severity-invalid findings fail closed ───────────────────────────
def _core(blocks, seen=frozenset()):
    return validation_logic.compute_verdict_from_set(blocks, seen)


_SEV_INVALID = [
    pytest.param({"file": "a.py", "category": "x"}, id="missing-key"),
    pytest.param({"severity": None, "file": "a.py", "category": "x"}, id="none"),
    pytest.param({"severity": ["high"], "file": "a.py", "category": "x"}, id="list"),
    pytest.param({"severity": 3, "file": "a.py", "category": "x"}, id="int"),
    pytest.param({"severity": True, "file": "a.py", "category": "x"}, id="bool"),
    pytest.param({"severity": {"v": "high"}, "file": "a.py", "category": "x"}, id="dict"),
    pytest.param({"severity": "", "file": "a.py", "category": "x"}, id="empty"),
    pytest.param({"severity": "   ", "file": "a.py", "category": "x"}, id="blank"),
    pytest.param({"severity": "Major", "file": "a.py", "category": "x"}, id="Major"),
    pytest.param({"severity": "crit", "file": "a.py", "category": "x"}, id="crit"),
]
_NON_DICT = [
    pytest.param("string", id="str"),
    pytest.param(7, id="int"),
    pytest.param(None, id="none"),
    pytest.param(["high"], id="list"),
]


def _assert_one_synthetic_ms(core, nonblocking=1):
    assert core["verdict"] == "request_changes"
    assert core["new_blocking"] == [_SYNTH_MS]
    assert core["blocking_count"] == core["new_blocking_count"] == 1
    assert core["dedup_count"] == 0
    assert core["silenced"] == []
    assert core["highest_severity"] == "blocking"
    assert core["nonblocking_count"] == nonblocking


def test_f2_exact_attack_medium_plus_major(tmp_path):
    block = {"verdict": "request_changes", "findings": [_MEDIUM_M, _MAJOR_A]}
    _assert_one_synthetic_ms(_core([block]))
    empty = _seen_from(tmp_path, [])
    assert validation_logic.compute_verdict([block], empty)["verdict"] == "request_changes"


@pytest.mark.parametrize("bad", _SEV_INVALID)
def test_f2_severity_invalid_values_fail_closed(bad):
    block = {"verdict": "request_changes", "findings": [_MEDIUM_M, bad]}
    _assert_one_synthetic_ms(_core([block]))


@pytest.mark.parametrize("bad", _NON_DICT)
def test_f2_non_dict_entries_fail_closed(bad):
    block = {"verdict": "request_changes", "findings": [_MEDIUM_M, bad]}
    _assert_one_synthetic_ms(_core([block]))


@pytest.mark.parametrize("sev", [" Medium ", "LOW", "none", "warning", "medium\n"])
def test_f2_valid_values_normalize_and_do_not_fire(sev):
    item = {"severity": sev, "file": "n.py", "category": "x", "finding": "f"}
    core = _core([{"verdict": "approve", "findings": [item]}])
    assert core["verdict"] == "approve"
    assert core["new_blocking"] == []
    assert core["nonblocking_count"] == 1


def test_f2_valid_blocking_value_normalizes_without_synthetic():
    item = {"severity": " HIGH ", "file": "h.py", "category": "x", "finding": "f"}
    core = _core([{"verdict": "approve", "findings": [item]}])
    assert core["new_blocking"] == [
        {
            "fingerprint": validation_logic.fingerprint(item),
            "severity": "high",
            "summary": validation_logic._summarize(item),
        }
    ]


_LOW = {"severity": "low", "file": "l.py", "category": "x", "finding": "l"}


@pytest.mark.parametrize(
    "block, kind, nonblocking",
    [
        ({"verdict": "approve", "findings": [_LOW, _MAJOR_A]}, "malformed-severity", 1),
        ({"findings": [_LOW, _MAJOR_A]}, "malformed-severity", 1),
        (
            {"verdict": "approve", "findings": [_LOW], "attacks": [_MAJOR_A]},
            "malformed-severity",
            1,
        ),
        ({"verdict": "approve", "attacks": [_MAJOR_A]}, "malformed-severity", 0),
        ({"verdict": "request_changes", "findings": [_MAJOR_A]}, "basis-less", 0),
        ({"verdict": "lgtm", "findings": [_MAJOR_A]}, "malformed", 0),
        ({"verdict": "error", "findings": [_MAJOR_A]}, "vendor-error", 0),
    ],
)
def test_f2_kind_precedence_and_verdict_independence(block, kind, nonblocking):
    core = _core([block])
    assert core["verdict"] == "request_changes"
    assert core["new_blocking_count"] == 1
    assert core["new_blocking"] == [
        {"fingerprint": None, "severity": "blocking", "summary": f"synthetic:{kind}"}
    ]
    assert core["highest_severity"] == "blocking"
    assert core["nonblocking_count"] == nonblocking


def test_f2_one_synthetic_per_block_not_per_item():
    two_bad = {"verdict": "approve", "findings": [_MAJOR_A, "x"]}
    assert _core([two_bad])["new_blocking"] == [_SYNTH_MS]
    one_bad = {"verdict": "approve", "findings": [_MAJOR_A]}
    core = _core([one_bad, dict(one_bad)])
    assert core["new_blocking"] == [_SYNTH_MS, _SYNTH_MS]
    assert core["new_blocking_count"] == 2


@pytest.mark.parametrize("drop_severity", [False, True])
def test_f2_synthetic_is_never_ledger_silenced(tmp_path, drop_severity):
    item = {"severity": "major", "file": "a.py", "category": "logic-error"}
    if drop_severity:
        del item["severity"]
    ledger = _seen_from(
        tmp_path,
        [json.dumps({"files": ["a.py"], "class": "logic-error", "disposition": "fixed"})],
    )
    seen = load_ledger(ledger)
    assert validation_logic.fingerprint(item) in seen
    block = {"verdict": "approve", "findings": [item]}
    for core in (
        _core([block], seen),
        {**validation_logic.compute_verdict([block], ledger), "nonblocking_count": 0},
    ):
        assert core["verdict"] == "request_changes"
        assert core["silenced"] == []
        assert core["dedup_count"] == 0
        assert core["blocking_count"] == core["new_blocking_count"] == 1
    assert _core([block], seen)["new_blocking"] == [_SYNTH_MS]


def test_f2_valid_blocking_beside_bad_item_stays_fingerprinted():
    core = _core(
        [{"verdict": "approve", "findings": [_HIGH_A, _MAJOR_A]}],
        frozenset({validation_logic.fingerprint(_HIGH_A)}),
    )
    assert core["silenced"] == [
        {
            "fingerprint": validation_logic.fingerprint(_HIGH_A),
            "severity": "high",
            "summary": validation_logic._summarize(_HIGH_A),
        }
    ]
    assert core["new_blocking"] == [_SYNTH_MS]
    assert core["blocking_count"] == 2
    assert core["dedup_count"] == 1


def test_f2_item_severity_direct():
    assert validation_logic._item_severity({"severity": " Medium "}) == "medium"
    assert validation_logic._item_severity({"Severity": "high"}) is None
    for param in _SEV_INVALID + _NON_DICT:
        assert validation_logic._item_severity(param.values[0]) is None, param.id


# ── safe-read hardening (#2502 Part 1, F2/F3) ─────────────────────────────────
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


def test_load_ledger_refuses_symlink(tmp_path):
    real = tmp_path / "real.jsonl"
    real.write_text(json.dumps({"files": ["a"], "class": "x", "disposition": "fixed"}) + "\n")
    link = tmp_path / "link.jsonl"
    link.symlink_to(real)
    with pytest.raises(OSError):
        load_ledger(str(link))


def test_load_ledger_dangling_symlink_is_not_missing(tmp_path):
    link = tmp_path / "link.jsonl"
    link.symlink_to(tmp_path / "gone.jsonl")
    with pytest.raises(OSError):
        load_ledger(str(link))


def test_load_ledger_fifo_fails_closed_without_hanging(tmp_path):
    fifo = tmp_path / "ledger.jsonl"
    os.mkfifo(fifo)
    with _hang_guard(), pytest.raises(OSError):
        load_ledger(str(fifo))


def test_load_ledger_directory_raises(tmp_path):
    with pytest.raises(IsADirectoryError):
        load_ledger(str(tmp_path))


def test_load_ledger_oversize_refused_not_truncated(tmp_path):
    big = tmp_path / "ledger.jsonl"
    big.write_bytes(b"\n" * (validation_logic.MAX_READ_BYTES + 1))
    with pytest.raises(validation_logic.UnsafeReadError):
        load_ledger(str(big))


def test_read_regular_text_cap_boundary(tmp_path):
    f = tmp_path / "f.txt"
    f.write_text("abcd")
    assert validation_logic.read_regular_text(str(f), max_bytes=4) == "abcd"
    with pytest.raises(validation_logic.UnsafeReadError):
        validation_logic.read_regular_text(str(f), max_bytes=3)


def test_read_regular_text_missing_is_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        validation_logic.read_regular_text(str(tmp_path / "nope"))


def test_load_ledger_universal_newlines_and_no_unicode_split(tmp_path):
    a = json.dumps({"files": ["a"], "class": "x", "disposition": "fixed"})
    b = json.dumps({"files": ["b"], "class": "y", "disposition": "filed:#42"})
    lf = tmp_path / "lf.jsonl"
    lf.write_bytes(f"{a}\n{b}\n".encode())
    cr = tmp_path / "cr.jsonl"
    cr.write_bytes(f"{a}\r{b}\r".encode())
    crlf = tmp_path / "crlf.jsonl"
    crlf.write_bytes(f"{a}\r\n{b}\r\n".encode())
    expected = load_ledger(str(lf))
    assert len(expected) == 2
    assert load_ledger(str(cr)) == expected
    assert load_ledger(str(crlf)) == expected
    # U+2028 is not a line separator here: the two entries stay one malformed line.
    ls = tmp_path / "ls.jsonl"
    ls.write_bytes(f"{a}\u2028{b}\n".encode())
    assert load_ledger(str(ls)) == set()


def test_read_regular_text_default_cap_admits_large_legitimate_file(tmp_path):
    # Pins the cap's magnitude: a ~1 MiB committed ledger must still load under the
    # default cap (a cap collapsed to a few KiB would reject real ledgers).
    line = json.dumps({"files": ["a"], "class": "x", "disposition": "fixed"}) + "\n"
    f = tmp_path / "big.jsonl"
    f.write_text(line * (1024 * 1024 // len(line)))
    assert len(validation_logic.read_regular_text(str(f))) > 1024 * 1024 - len(line)
    assert len(load_ledger(str(f))) == 1


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc/self/fd (Linux)")
def test_read_regular_text_closes_descriptor_on_success_and_refusal(tmp_path):
    def open_fds() -> int:
        return len(os.listdir("/proc/self/fd"))

    ok = tmp_path / "ok.txt"
    ok.write_text("abc")
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    before = open_fds()
    for _ in range(20):
        validation_logic.read_regular_text(str(ok))
        with pytest.raises(OSError):
            validation_logic.read_regular_text(str(ok), max_bytes=1)  # oversize refusal
        with pytest.raises(OSError):
            validation_logic.read_regular_text(str(fifo))  # non-regular refusal
        with pytest.raises(OSError):
            validation_logic.read_regular_text(str(tmp_path))  # directory refusal
    assert open_fds() == before


def test_read_regular_text_universal_newlines_keeps_u2028(tmp_path):
    f = tmp_path / "r.md"
    f.write_bytes("a\r\nb\rc\u2028d\n".encode())
    assert validation_logic.read_regular_text(str(f)) == "a\nb\nc\u2028d\n"


def test_read_regular_text_dir_fd_and_open_dir_nofollow(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f.txt").write_text("hi")
    fd = validation_logic.open_dir_nofollow(str(tmp_path), ("a",))
    try:
        assert validation_logic.read_regular_text("f.txt", dir_fd=fd) == "hi"
        assert validation_logic.load_ledger("nope.jsonl", dir_fd=fd) == set()
    finally:
        os.close(fd)


def test_open_dir_nofollow_refuses_symlink_and_file_components(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    (tmp_path / "file").write_text("x")
    for name in ("link", "file"):
        with pytest.raises(validation_logic.UnsafeReadError, match=name):
            validation_logic.open_dir_nofollow(str(tmp_path), (name,))
    with pytest.raises(FileNotFoundError):
        validation_logic.open_dir_nofollow(str(tmp_path), ("nope",))


def test_open_dir_nofollow_maps_eloop_to_unsafe_read_error(tmp_path, monkeypatch):
    # On Linux O_DIRECTORY|O_NOFOLLOW reports a symlink as ENOTDIR; other platforms
    # report ELOOP. Both must name the component as an unsafe (non-plain) directory.
    import errno as _errno

    (tmp_path / "a").mkdir()
    real_open = os.open

    def eloop(path, flags, *args, **kwargs):
        if path == "a":
            raise OSError(_errno.ELOOP, "too many levels of symbolic links")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", eloop)
    with pytest.raises(validation_logic.UnsafeReadError, match="a"):
        validation_logic.open_dir_nofollow(str(tmp_path), ("a",))


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc/self/fd (Linux)")
def test_open_dir_nofollow_leaks_no_descriptors_on_success_or_failure(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "a")
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(20):
        # success: only the final fd stays open, the root and parent fds are closed
        fd = validation_logic.open_dir_nofollow(str(tmp_path), ("a", "b"))
        assert len(os.listdir("/proc/self/fd")) == before + 1
        os.close(fd)
        # failure after a successful component: nothing may stay open
        with pytest.raises(FileNotFoundError):
            validation_logic.open_dir_nofollow(str(tmp_path), ("a", "missing"))
        with pytest.raises(validation_logic.UnsafeReadError):
            validation_logic.open_dir_nofollow(str(tmp_path), ("link",))
    assert len(os.listdir("/proc/self/fd")) == before
