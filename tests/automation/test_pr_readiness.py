"""Tests for scripts/automation/lib/pr_readiness.py (#317, #1131).

Covers:
  - register parsing: multi-entry, latest-wins, missing fields
  - required_signoffs manifest parsing (flow-style list)
  - tier-gte ordering (delegates to merge_authority.RiskTier)
  - ReadinessResult: checks_passed / passed / failures / to_markdown
  - write_session_state: append behavior, hard-fail on write error
  - individual checks that don't require subprocess (risk-assessment scope,
    signoffs present, unresolved escalations, CRITICAL human-authorization,
    second-review verdict, system-test applicability, evaluator verdict,
    handoff artifacts)
  - git-backed checks (Prompt-Artifact trailers, doc currency) against a real
    temp git repo — marked slow
  - end-to-end assess_pr_readiness wiring with every artifact stubbed — marked slow
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from scripts.automation.lib import pr_readiness
from scripts.automation.lib.pr_readiness import (
    CheckResult,
    ReadinessResult,
    _check_critical_human_authorization,
    _check_doc_currency,
    _check_evaluator_verdict,
    _check_handoff_artifacts,
    _check_inner_loop_tests,
    _check_na_domains,
    _check_no_unresolved_escalations,
    _check_prompt_artifact_trailers,
    _check_risk_assessment_scope,
    _check_second_review,
    _check_signoffs_present,
    _check_system_tests,
    _parse_register,
    _parse_required_signoffs,
    _tier_gte,
    _uncommitted_self_heal_artifacts,
    assess_pr_readiness,
    write_session_state,
)

BASE = "a" * 40
HEAD = "b" * 40


# ---------------------------------------------------------------------------
# Register parsing
# ---------------------------------------------------------------------------


def test_parse_register_single_entry():
    text = (
        "## code-review | app/views.py | 2026-06-11T14:30Z\n"
        "Status: APPROVED\n"
        "Agent: code-reviewer\n"
        "Artifact: app/views.py\n"
        "Iterations: 2\n"
    )
    entries = _parse_register(text)
    assert len(entries) == 1
    assert entries[0]["role"] == "code-review"
    assert entries[0]["fields"]["Status"] == "APPROVED"
    assert entries[0]["fields"]["Iterations"] == "2"


def test_parse_register_multiple_entries_latest_wins():
    text = (
        "## security | a.py | T1\n"
        "Status: ESCALATED\n"
        "Agent: security-reviewer\n"
        "## security | a.py | T2\n"
        "Status: APPROVED\n"
        "Agent: security-reviewer\n"
        "Artifact: a.py\n"
        "Iterations: 2\n"
    )
    entries = _parse_register(text)
    assert len(entries) == 2
    from scripts.automation.lib.pr_readiness import _latest_entry_by_role

    latest = _latest_entry_by_role(entries, "security")
    assert latest["fields"]["Status"] == "APPROVED"


def test_parse_register_empty_text():
    assert _parse_register("") == []


def test_parse_register_ignores_lines_before_first_header():
    text = "some preamble\nnot: a header\n## code-review | x | t\nStatus: N/A\n"
    entries = _parse_register(text)
    assert len(entries) == 1
    assert entries[0]["fields"]["Status"] == "N/A"


# ---------------------------------------------------------------------------
# required_signoffs manifest parsing
# ---------------------------------------------------------------------------


def test_parse_required_signoffs_finds_step(tmp_path):
    manifest = tmp_path / "step-manifest.yaml"
    manifest.write_text(
        "steps:\n"
        "  - id: 1\n"
        "    name: Scaffold\n"
        "    required_signoffs: [code-review]\n"
        "  - id: 2\n"
        "    name: Auth\n"
        "    required_signoffs: [code-review, security, test-unit]\n"
    )
    assert _parse_required_signoffs(manifest, 1) == ["code-review"]
    assert _parse_required_signoffs(manifest, 2) == ["code-review", "security", "test-unit"]


def test_parse_required_signoffs_missing_step_returns_empty(tmp_path):
    manifest = tmp_path / "step-manifest.yaml"
    manifest.write_text("steps:\n  - id: 1\n    required_signoffs: [code-review]\n")
    assert _parse_required_signoffs(manifest, 99) == []


def test_parse_required_signoffs_missing_file_returns_empty(tmp_path):
    assert _parse_required_signoffs(tmp_path / "nope.yaml", 1) == []


def test_parse_required_signoffs_empty_list(tmp_path):
    manifest = tmp_path / "step-manifest.yaml"
    manifest.write_text("steps:\n  - id: 1\n    required_signoffs: []\n")
    assert _parse_required_signoffs(manifest, 1) == []


# ---------------------------------------------------------------------------
# Tier ordering
# ---------------------------------------------------------------------------


def test_tier_gte_ordering():
    assert _tier_gte("CRITICAL", "MEDIUM") is True
    assert _tier_gte("MEDIUM", "MEDIUM") is True
    assert _tier_gte("LOW", "MEDIUM") is False
    assert _tier_gte("SAFE", "LOW") is False


# ---------------------------------------------------------------------------
# ReadinessResult
# ---------------------------------------------------------------------------


def test_readiness_result_passed_when_all_checks_pass():
    result = ReadinessResult(cid="abc123", step=1, checks=[CheckResult("REQ-W-01", True, "ok")])
    assert result.checks_passed is True
    assert result.passed is True
    assert result.failures == []


def test_readiness_result_failed_when_any_check_fails():
    result = ReadinessResult(
        cid="abc123",
        step=1,
        checks=[
            CheckResult("REQ-W-01", True, "ok"),
            CheckResult("REQ-W-05", False, "missing role"),
        ],
    )
    assert result.checks_passed is False
    assert result.passed is False
    assert [c.check_id for c in result.failures] == ["REQ-W-05"]


def test_readiness_result_session_state_error_forces_fail_despite_passing_checks():
    result = ReadinessResult(cid="abc123", step=1, checks=[CheckResult("REQ-W-01", True, "ok")])
    result.session_state_error = "disk full"
    assert result.checks_passed is True
    assert result.passed is False


def test_readiness_result_to_markdown_lists_failures():
    result = ReadinessResult(
        cid="abc123",
        step=1,
        checks=[CheckResult("REQ-W-06", False, "ESCALATED without Human_resolution: security")],
    )
    md = result.to_markdown(timestamp="2026-08-02T06:00:00Z")
    assert "## Pre-PR gate result" in md
    assert "Result: FAIL" in md
    assert "[REQ-W-06] ESCALATED without Human_resolution: security" in md


# ---------------------------------------------------------------------------
# write_session_state
# ---------------------------------------------------------------------------


def test_write_session_state_appends_and_creates_dir(tmp_path):
    result = ReadinessResult(cid="c1", step=1, checks=[CheckResult("REQ-W-01", True, "ok")])
    write_session_state(tmp_path, result)
    assert result.session_state_written is True
    assert result.session_state_error is None
    content = (tmp_path / ".claudetmp" / "session-state.md").read_text()
    assert "## Pre-PR gate result" in content


def test_write_session_state_preserves_prior_content(tmp_path):
    state_path = tmp_path / ".claudetmp" / "session-state.md"
    state_path.parent.mkdir(parents=True)
    state_path.write_text("# Session State\nprior content\n")
    result = ReadinessResult(cid="c1", step=1, checks=[CheckResult("REQ-W-01", True, "ok")])
    write_session_state(tmp_path, result)
    content = state_path.read_text()
    assert "prior content" in content
    assert "## Pre-PR gate result" in content


def test_write_session_state_failure_recorded(tmp_path):
    # .claudetmp exists as a FILE, not a dir, so mkdir(parents=True, exist_ok=True) raises.
    blocker = tmp_path / ".claudetmp"
    blocker.write_text("not a directory")
    result = ReadinessResult(cid="c1", step=1, checks=[CheckResult("REQ-W-01", True, "ok")])
    write_session_state(tmp_path, result)
    assert result.session_state_written is False
    assert result.session_state_error is not None
    assert result.passed is False


# ---------------------------------------------------------------------------
# Individual checks — no subprocess required
# ---------------------------------------------------------------------------


def test_risk_assessment_scope_matches(tmp_path):
    p = tmp_path / ".claudetmp" / "oversight" / "validators"
    p.mkdir(parents=True)
    (p / "risk-assessment.md").write_text(
        f"# Risk Assessment — Step 1\nvalidated_tier: MEDIUM\nbase_sha: {BASE}\nhead_sha: {HEAD}\n"
    )
    check = _check_risk_assessment_scope(tmp_path, BASE, HEAD)
    assert check.passed is True


def test_risk_assessment_scope_mismatch(tmp_path):
    p = tmp_path / ".claudetmp" / "oversight" / "validators"
    p.mkdir(parents=True)
    (p / "risk-assessment.md").write_text(f"base_sha: {'c' * 40}\nhead_sha: {HEAD}\n")
    check = _check_risk_assessment_scope(tmp_path, BASE, HEAD)
    assert check.passed is False
    assert check.check_id == "REQ-W-04"


def test_risk_assessment_scope_missing_file(tmp_path):
    check = _check_risk_assessment_scope(tmp_path, BASE, HEAD)
    assert check.passed is False


def test_signoffs_present_all_required_roles_ok():
    entries = [
        {
            "role": "code-review",
            "fields": {
                "Status": "APPROVED",
                "Agent": "code-reviewer",
                "Artifact": "a.py",
                "Iterations": "1",
            },
        },
        {
            "role": "security",
            "fields": {
                "Status": "N/A",
                "Agent": "security-reviewer",
                "Artifact": "a.py",
                "Iterations": "1",
            },
        },
    ]
    check = _check_signoffs_present(entries, True, ["code-review", "security"])
    assert check.passed is True


def test_signoffs_present_missing_role():
    entries = [
        {
            "role": "code-review",
            "fields": {"Status": "APPROVED", "Agent": "x", "Artifact": "a.py", "Iterations": "1"},
        }
    ]
    check = _check_signoffs_present(entries, True, ["code-review", "security"])
    assert check.passed is False
    assert "security" in check.detail


def test_signoffs_present_missing_required_field():
    entries = [
        {"role": "code-review", "fields": {"Status": "APPROVED", "Agent": "x"}}
    ]  # no Artifact/Iterations
    check = _check_signoffs_present(entries, True, ["code-review"])
    assert check.passed is False
    assert "Artifact" in check.detail


def test_signoffs_present_register_missing():
    check = _check_signoffs_present([], False, ["code-review"])
    assert check.passed is False


def test_signoffs_present_no_required_roles_configured():
    check = _check_signoffs_present([], True, [])
    assert check.passed is True


@pytest.mark.parametrize("status", ["REJECTED", "PENDING", "BLOCKED", "REQUEST_CHANGES", ""])
def test_signoffs_present_rejects_non_approving_status(status):
    # #1197 panel finding (tier2): a non-empty but non-approving Status must
    # not satisfy the presence check — only Status non-emptiness was checked.
    entries = [
        {
            "role": "security",
            "fields": {"Status": status, "Agent": "x", "Artifact": "a.py", "Iterations": "1"},
        }
    ]
    check = _check_signoffs_present(entries, True, ["security"])
    assert check.passed is False
    assert "security" in check.detail


@pytest.mark.parametrize("status", ["APPROVED", "CONDITIONAL", "N/A", "NA", "ESCALATED"])
def test_signoffs_present_accepts_approving_status(status):
    entries = [
        {
            "role": "security",
            "fields": {"Status": status, "Agent": "x", "Artifact": "a.py", "Iterations": "1"},
        }
    ]
    check = _check_signoffs_present(entries, True, ["security"])
    assert check.passed is True


def test_no_unresolved_escalations_passes_when_resolved():
    entries = [
        {
            "role": "security",
            "fields": {"Status": "ESCALATED", "Human_resolution": "2026-06-11 — waived by human"},
        }
    ]
    check = _check_no_unresolved_escalations(entries, True)
    assert check.passed is True


def test_no_unresolved_escalations_fails_when_unresolved():
    entries = [{"role": "security", "fields": {"Status": "ESCALATED"}}]
    check = _check_no_unresolved_escalations(entries, True)
    assert check.passed is False
    assert "security" in check.detail


def test_no_unresolved_escalations_ignores_superseded_entry():
    # #1197 panel finding (tier2): an early ESCALATED entry later resolved by
    # a subsequent APPROVED entry for the same role must not be flagged —
    # only the latest entry per role reflects current state.
    entries = [
        {"role": "security", "fields": {"Status": "ESCALATED"}},
        {
            "role": "security",
            "fields": {"Status": "APPROVED", "Agent": "x", "Artifact": "a.py", "Iterations": "2"},
        },
    ]
    check = _check_no_unresolved_escalations(entries, True)
    assert check.passed is True


def test_critical_human_authorization_not_required_below_critical(tmp_path):
    check = _check_critical_human_authorization(tmp_path, 1, "HIGH")
    assert check.passed is True


def test_critical_human_authorization_missing_file(tmp_path):
    check = _check_critical_human_authorization(tmp_path, 1, "CRITICAL")
    assert check.passed is False


def test_critical_human_authorization_present(tmp_path):
    p = tmp_path / ".claudetmp" / "oversight"
    p.mkdir(parents=True)
    (p / "step1-human-authorization.md").write_text("Authorized by ScottThurlow on 2026-08-02.\n")
    check = _check_critical_human_authorization(tmp_path, 1, "CRITICAL")
    assert check.passed is True


def test_second_review_not_required_below_medium(tmp_path):
    check = _check_second_review(tmp_path, 1, "LOW")
    assert check.passed is True


def test_second_review_missing_file_fails(tmp_path):
    check = _check_second_review(tmp_path, 1, "MEDIUM")
    assert check.passed is False


def test_second_review_error_verdict_fails(tmp_path):
    d = tmp_path / ".claudetmp" / "second-review"
    d.mkdir(parents=True)
    (d / "step1-20260802T060000Z.md").write_text("verdict: error\nreviewed_range: none\n")
    check = _check_second_review(tmp_path, 1, "MEDIUM")
    assert check.passed is False


def test_second_review_approve_verdict_passes(tmp_path):
    d = tmp_path / ".claudetmp" / "second-review"
    d.mkdir(parents=True)
    (d / "step1-20260802T060000Z.md").write_text(
        "verdict: approve\nreviewed_range: x..y\n\n"
        '## agy — Correctness\n```json\n{"verdict":"approve","findings":[]}\n```\n'
    )
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is True


@pytest.mark.parametrize(
    "verdict", ["reject", "rejected", "fail", "changes_requested", "blocked", "request_changes"]
)
def test_second_review_rejection_verdict_fails(tmp_path, verdict):
    # #1197 panel finding (tier1, cross-vendor confirmed): the old check
    # blacklisted only {error, skipped, unparseable, pending} and let any
    # other value — including an explicit rejection — pass through.
    d = tmp_path / ".claudetmp" / "second-review"
    d.mkdir(parents=True)
    (d / "step1-20260802T060000Z.md").write_text(f"verdict: {verdict}\nreviewed_range: x..y\n")
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False


def test_system_tests_not_applicable_passes(tmp_path):
    check = _check_system_tests([], False, False)
    assert check.passed is True


def test_system_tests_applicable_missing_entry_fails(tmp_path):
    check = _check_system_tests([], True, True)
    assert check.passed is False


def test_system_tests_applicable_approved_passes():
    entries = [{"role": "test-system", "fields": {"Status": "APPROVED"}}]
    check = _check_system_tests(entries, True, True)
    assert check.passed is True


def test_evaluator_verdict_missing_file_fails(tmp_path):
    check = _check_evaluator_verdict(tmp_path, 1)
    assert check.passed is False


def test_evaluator_verdict_proceed_passes(tmp_path):
    d = tmp_path / ".claudetmp" / "oversight"
    d.mkdir(parents=True)
    (d / "step1-evaluation-20260802T060000Z.md").write_text(
        "## Oversight Evaluation complete — PROCEED\n\n---\n**Recommendation:** PROCEED\n**Reason:** clean.\n"
    )
    check = _check_evaluator_verdict(tmp_path, 1)
    assert check.passed is True


def test_evaluator_verdict_escalate_fails(tmp_path):
    d = tmp_path / ".claudetmp" / "oversight"
    d.mkdir(parents=True)
    (d / "step1-evaluation-20260802T060000Z.md").write_text("**Recommendation:** ESCALATE\n")
    check = _check_evaluator_verdict(tmp_path, 1)
    assert check.passed is False


def test_evaluator_verdict_picks_latest_by_sort_order(tmp_path):
    d = tmp_path / ".claudetmp" / "oversight"
    d.mkdir(parents=True)
    (d / "step1-evaluation-20260802T060000Z.md").write_text("**Recommendation:** ESCALATE\n")
    (d / "step1-evaluation-20260802T070000Z.md").write_text("**Recommendation:** PROCEED\n")
    check = _check_evaluator_verdict(tmp_path, 1)
    assert check.passed is True


def test_handoff_artifacts_both_present(tmp_path):
    d = tmp_path / ".claudetmp" / "oversight"
    d.mkdir(parents=True)
    (d / "step1-panel-context.md").write_text("x")
    (d / "step1-handoff.md").write_text("x")
    check = _check_handoff_artifacts(tmp_path, 1)
    assert check.passed is True


def test_handoff_artifacts_missing_one(tmp_path):
    d = tmp_path / ".claudetmp" / "oversight"
    d.mkdir(parents=True)
    (d / "step1-panel-context.md").write_text("x")
    check = _check_handoff_artifacts(tmp_path, 1)
    assert check.passed is False
    assert "handoff.md" in check.detail


def test_na_domains_no_na_entries_passes(tmp_path):
    check = _check_na_domains(tmp_path, [], BASE, HEAD)
    assert check.passed is True


def test_na_domains_skips_non_checkable_roles(tmp_path):
    entries = [{"role": "code-review", "fields": {"Status": "N/A"}}]
    check = _check_na_domains(tmp_path, entries, BASE, HEAD)
    assert check.passed is True  # code-review has no domain rule — not independently checkable


def test_na_domains_ignores_superseded_na_entry(tmp_path):
    # #1197 panel finding (tier2): an early N/A entry later superseded by an
    # APPROVED entry for the same role must not trigger the independent
    # domain-verification path — only the latest entry per role is current.
    # (No change_classifier.py invocation should be needed since no role is
    # currently N/A once the later entry is considered.)
    entries = [
        {"role": "security", "fields": {"Status": "N/A"}},
        {
            "role": "security",
            "fields": {"Status": "APPROVED", "Agent": "x", "Artifact": "a.py", "Iterations": "2"},
        },
    ]
    check = _check_na_domains(tmp_path, entries, BASE, HEAD)
    assert check.passed is True
    assert check.detail == "no independently-checkable N/A entries"


# ---------------------------------------------------------------------------
# Git-backed checks — real temp git repo
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("init\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    return repo, base


@pytest.mark.slow
def test_prompt_artifact_trailers_all_present(git_repo):
    repo, base = git_repo
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-q", "-m", "add a.py\n\nPrompt-Artifact: none (LOW risk)\n")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    check = _check_prompt_artifact_trailers(repo, base, head, "MEDIUM")
    assert check.passed is True


@pytest.mark.slow
def test_prompt_artifact_trailers_missing(git_repo):
    repo, base = git_repo
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-q", "-m", "add a.py without trailer")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    check = _check_prompt_artifact_trailers(repo, base, head, "MEDIUM")
    assert check.passed is False


@pytest.mark.slow
def test_prompt_artifact_trailers_not_required_below_medium(git_repo):
    repo, base = git_repo
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-q", "-m", "no trailer")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    check = _check_prompt_artifact_trailers(repo, base, head, "LOW")
    assert check.passed is True


@pytest.mark.slow
def test_doc_currency_no_trigger_passes(git_repo):
    repo, base = git_repo
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-q", "-m", "unrelated change")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    check = _check_doc_currency(repo, base, head)
    assert check.passed is True


@pytest.mark.slow
def test_doc_currency_agent_surface_without_docs_fails(git_repo):
    repo, base = git_repo
    (repo / ".claude" / "agents").mkdir(parents=True)
    (repo / ".claude" / "agents" / "worker.md").write_text("x")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "edit agent contract")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    check = _check_doc_currency(repo, base, head)
    assert check.passed is False


@pytest.mark.slow
def test_doc_currency_agent_surface_with_docs_passes(git_repo):
    repo, base = git_repo
    (repo / ".claude" / "agents").mkdir(parents=True)
    (repo / ".claude" / "agents" / "worker.md").write_text("x")
    (repo / "docs").mkdir()
    (repo / "docs" / "NOTE.md").write_text("x")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "edit agent contract with doc update")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    check = _check_doc_currency(repo, base, head)
    assert check.passed is True


# ---------------------------------------------------------------------------
# Self-heal artifact commit check (#1500 — the overseer's finding on #1414)
# ---------------------------------------------------------------------------


@pytest.mark.slow
def test_uncommitted_self_heal_artifacts_none_when_clean(git_repo):
    repo, _base = git_repo
    (repo / "SCRIPTS-INDEX.md").write_text("committed\n")
    _git(repo, "add", "SCRIPTS-INDEX.md")
    _git(repo, "commit", "-q", "-m", "add index")
    assert _uncommitted_self_heal_artifacts(repo) is None


@pytest.mark.slow
def test_uncommitted_self_heal_artifacts_flags_working_tree_drift(git_repo):
    repo, _base = git_repo
    (repo / "SCRIPTS-INDEX.md").write_text("committed\n")
    _git(repo, "add", "SCRIPTS-INDEX.md")
    _git(repo, "commit", "-q", "-m", "add index")
    # simulate self-heal rewriting the working-tree copy without a commit
    (repo / "SCRIPTS-INDEX.md").write_text("regenerated, different\n")
    assert _uncommitted_self_heal_artifacts(repo) == "SCRIPTS-INDEX.md"


@pytest.mark.slow
def test_uncommitted_self_heal_artifacts_none_when_absent(tmp_path):
    assert _uncommitted_self_heal_artifacts(tmp_path) is None


@pytest.mark.slow
def test_check_inner_loop_tests_fails_when_selfheal_left_uncommitted_diff(git_repo):
    """REQ-W-01 must not pass purely on pytest's exit code (#1500): a stub
    script that self-heals a tracked artifact without committing it must fail
    the check, even though the script itself exits 0."""
    repo, _base = git_repo
    (repo / "SCRIPTS-INDEX.md").write_text("committed\n")
    _git(repo, "add", "SCRIPTS-INDEX.md")
    _git(repo, "commit", "-q", "-m", "add index")

    scripts_dir = repo / "scripts" / "framework"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "run_tests_inner_loop.sh").write_text(
        "#!/bin/bash\necho 'regenerated, different' > SCRIPTS-INDEX.md\nexit 0\n"
    )

    check = _check_inner_loop_tests(repo)
    assert check.passed is False
    assert "SCRIPTS-INDEX.md" in check.detail
    assert "uncommitted" in check.detail


def _write_inner_loop_stub(repo, body):
    scripts_dir = repo / "scripts" / "framework"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    (scripts_dir / "run_tests_inner_loop.sh").write_text(body)


class _FakeProc:
    pid = 1
    returncode = 0

    def __init__(self, seen):
        self.seen = seen

    def communicate(self, timeout=None):
        self.seen.append(timeout)
        return "", ""


@pytest.mark.parametrize("env", [None, ""])
def test_inner_loop_default_cap_when_unset_or_empty(tmp_path, monkeypatch, env):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    if env is None:
        monkeypatch.delenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", env)
    seen = []
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: _FakeProc(seen))
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert seen == [1800]


def test_inner_loop_valid_override_honoured(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", "3600")
    seen = []
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: _FakeProc(seen))
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert seen == [3600]


@pytest.mark.parametrize(
    "bad", ["abc", "-5", "59", "7201", " 900", "900\n", "1e3", "\x1b[31m" + "9" * 60]
)
def test_inner_loop_invalid_cap_fails_closed(tmp_path, monkeypatch, bad):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", bad)
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "HOS_PR_READINESS_INNER_LOOP_TIMEOUT" in check.detail
    assert "60" in check.detail and "7200" in check.detail
    assert "\x1b" not in check.detail
    assert "9" * 33 not in check.detail


def test_inner_loop_timeout_reports_cap_and_kills_children(tmp_path, monkeypatch):
    pidfile = tmp_path / "child.pid"
    _write_inner_loop_stub(
        tmp_path,
        f"echo started\nsleep 300 &\necho $! > {pidfile}\nsleep 300\n",
    )
    monkeypatch.setattr(pr_readiness, "_INNER_LOOP_TIMEOUT_MIN", 1)
    monkeypatch.setenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", "1")
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "timed out after" in check.detail
    assert "cap 1s" in check.detail
    assert "HOS_PR_READINESS_INNER_LOOP_TIMEOUT" in check.detail
    assert "failed to execute" not in check.detail
    child = int(pidfile.read_text().strip())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        try:
            # A zombie awaiting a non-reaping init is dead for our purposes.
            if Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                break
        except (OSError, IndexError):
            pass
        time.sleep(0.1)
    else:
        os.kill(child, signal.SIGKILL)
        pytest.fail("background child survived the timeout")


def test_inner_loop_oserror_at_launch(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")

    def boom(*a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(pr_readiness.subprocess, "Popen", boom)
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "failed to start: PermissionError: denied" in check.detail


_CAP_ENV = "HOS_PR_READINESS_INNER_LOOP_TIMEOUT"


@pytest.mark.parametrize("edge", [60, 7200])
def test_inner_loop_cap_bounds_are_inclusive(tmp_path, monkeypatch, edge):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv(_CAP_ENV, str(edge))
    seen = []
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: _FakeProc(seen))
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert seen == [edge]


def test_inner_loop_invalid_cap_echo_is_truncated_to_32_printable_chars(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv(_CAP_ENV, "\x1b" + "x" * 60)
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "x" * 31 in check.detail
    assert "x" * 32 not in check.detail
    assert "x1b" not in check.detail


def test_inner_loop_nonzero_exit_reports_code_and_last_15_lines_of_both_streams(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(
        tmp_path,
        "for i in $(seq 1 10); do echo o$i; echo e$i >&2; done\nexit 3\n",
    )
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "exited 3\n" in check.detail
    # stdout is followed by stderr; last 15 lines of the concatenation are o6..o10, e1..e10.
    assert "o6" in check.detail and "o5\n" not in check.detail
    assert "e1\n" in check.detail and "e10" in check.detail


def test_inner_loop_signal_death_is_a_failure(tmp_path, monkeypatch):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(tmp_path, "kill -KILL $$\n")
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "exited -9" in check.detail


def test_inner_loop_timeout_tail_has_both_streams_last_15_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(pr_readiness, "_INNER_LOOP_TIMEOUT_MIN", 1)
    monkeypatch.setenv(_CAP_ENV, "1")
    _write_inner_loop_stub(
        tmp_path,
        "for i in $(seq 1 10); do echo o$i; echo e$i >&2; done\nexec sleep 300\n",
    )
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "timed out after " in check.detail
    assert "(cap 1s;" in check.detail
    assert "o6" in check.detail and "o5\n" not in check.detail
    assert "e1\n" in check.detail and "e10" in check.detail


class _TimeoutProc:
    """Popen stand-in whose first communicate() times out."""

    pid = 4242
    returncode = None

    def __init__(self, drain, partial_out=b"", partial_err=b""):
        self.drain = drain
        self.partial = (partial_out, partial_err)
        self.calls = []
        self.wait_timeouts = []
        self.stdout = _Pipe()
        self.stderr = _Pipe()

    def communicate(self, timeout=None):
        self.calls.append(timeout)
        if len(self.calls) == 1:
            raise subprocess.TimeoutExpired(
                "cmd", timeout, output=self.partial[0], stderr=self.partial[1]
            )
        if isinstance(self.drain, BaseException):
            raise self.drain
        return self.drain

    def wait(self, timeout=None):
        self.wait_timeouts.append(timeout)
        raise subprocess.TimeoutExpired("cmd", timeout)


class _Pipe:
    closed = False

    def close(self):
        self.closed = True


def _timeout_harness(tmp_path, monkeypatch, proc, clock=(100, 105)):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv(_CAP_ENV, "120")
    ticks = iter(clock)
    monkeypatch.setattr(
        pr_readiness, "time", type("T", (), {"monotonic": staticmethod(lambda: next(ticks))})
    )
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: proc)
    return sent


def test_inner_loop_timeout_escalates_sigterm_then_sigkill_and_reports_elapsed_and_cap(
    tmp_path, monkeypatch
):
    proc = _TimeoutProc(drain=("OUT\n", "ERR\n"))
    sent = _timeout_harness(tmp_path, monkeypatch, proc)
    check = _check_inner_loop_tests(tmp_path)
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert proc.wait_timeouts == [5]
    assert proc.calls == [120, 5]
    assert check.passed is False
    assert "timed out after 5s (cap 120s;" in check.detail
    assert check.detail.endswith("OUT\nERR")


def test_inner_loop_timeout_falls_back_to_partial_bytes_and_closes_pipes(tmp_path, monkeypatch):
    proc = _TimeoutProc(
        drain=subprocess.TimeoutExpired("cmd", 5),
        partial_out=b"partial\xff",
        partial_err=None,
    )
    _timeout_harness(tmp_path, monkeypatch, proc)
    check = _check_inner_loop_tests(tmp_path)
    assert check.detail.endswith("partial�")
    assert "b'" not in check.detail
    assert proc.stdout.closed and proc.stderr.closed


def test_inner_loop_oversized_digit_cap_fails_closed_without_crashing(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv(_CAP_ENV, "9" * 5000)
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert _CAP_ENV in check.detail
    assert "9" * 33 not in check.detail


def test_inner_loop_cap_length_guard_rejects_zero_padded_values_beyond_four_chars(
    tmp_path, monkeypatch
):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    seen = []
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: _FakeProc(seen))
    monkeypatch.setenv(_CAP_ENV, "0900")
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert seen == [900]
    monkeypatch.setenv(_CAP_ENV, "00900")
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert _CAP_ENV in check.detail
    assert seen == [900]


def test_inner_loop_interrupt_tears_down_group_and_propagates(tmp_path, monkeypatch):
    class _InterruptedProc(_TimeoutProc):
        def communicate(self, timeout=None):
            raise KeyboardInterrupt

    proc = _InterruptedProc(drain=("", ""))
    sent = _timeout_harness(tmp_path, monkeypatch, proc)
    with pytest.raises(KeyboardInterrupt):
        _check_inner_loop_tests(tmp_path)
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert proc.wait_timeouts == [5]


@pytest.mark.parametrize("code", [0, 1])
def test_inner_loop_non_utf8_output_does_not_crash(tmp_path, monkeypatch, code):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(
        tmp_path, f"printf 'ok\\377\\376bad\\n'\nprintf 'e\\377\\n' >&2\nexit {code}\n"
    )
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is (code == 0)
    if code:
        assert "exited 1" in check.detail and "\ufffd" in check.detail


def test_terminate_group_kills_in_finally_and_reaps_after_grace_error(monkeypatch):
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))

    def boom(pid, grace):
        raise KeyboardInterrupt

    monkeypatch.setattr(pr_readiness, "_wait_exited_unreaped", boom)
    proc = _TimeoutProc(drain=("", ""))
    with pytest.raises(KeyboardInterrupt):
        pr_readiness._terminate_group(proc)
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert proc.wait_timeouts == [5]


def test_wait_exited_unreaped_does_not_reap_the_leader():
    proc = subprocess.Popen(["true"], start_new_session=True)
    try:
        pr_readiness._wait_exited_unreaped(proc.pid, 5)
        os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)  # still waitable
        assert proc.poll() == 0
    finally:
        proc.wait()


def test_inner_loop_valid_utf8_output_is_decoded_not_mangled(tmp_path, monkeypatch):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(tmp_path, "printf 'caf\\303\\251\\n'\nexit 1\n")
    check = _check_inner_loop_tests(tmp_path)
    assert "caf\u00e9" in check.detail


def test_wait_exited_unreaped_returns_after_grace_when_child_keeps_running():
    proc = subprocess.Popen(["sleep", "4"], start_new_session=True)
    try:
        start = time.monotonic()
        pr_readiness._wait_exited_unreaped(proc.pid, 0.5)
        elapsed = time.monotonic() - start
        assert 0.3 <= elapsed < 3
    finally:
        proc.kill()
        proc.wait()


def test_wait_exited_unreaped_returns_at_once_for_an_already_reaped_child():
    proc = subprocess.Popen(["true"], start_new_session=True)
    proc.wait()
    start = time.monotonic()
    pr_readiness._wait_exited_unreaped(proc.pid, 5)
    assert time.monotonic() - start < 1


def test_wait_exited_unreaped_without_wnowait_returns_immediately(monkeypatch):
    monkeypatch.delattr(pr_readiness.os, "WNOWAIT")
    proc = subprocess.Popen(["sleep", "4"], start_new_session=True)
    try:
        start = time.monotonic()
        pr_readiness._wait_exited_unreaped(proc.pid, 5)
        assert time.monotonic() - start < 1
    finally:
        proc.kill()
        proc.wait()


def test_terminate_group_passes_term_grace_to_unreaped_wait(monkeypatch):
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: None)
    seen = []
    monkeypatch.setattr(pr_readiness, "_wait_exited_unreaped", lambda pid, g: seen.append((pid, g)))
    proc = _TimeoutProc(drain=("", ""))
    pr_readiness._terminate_group(proc)
    assert seen == [(4242, 10)]
    assert proc.wait_timeouts == [5]


def test_terminate_group_falls_back_to_plain_wait_without_wnowait(monkeypatch):
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(
        pr_readiness,
        "_wait_exited_unreaped",
        lambda pid, g: pytest.fail("waitid path used without WNOWAIT"),
    )
    monkeypatch.delattr(pr_readiness.os, "WNOWAIT")
    proc = _TimeoutProc(drain=("", ""))
    pr_readiness._terminate_group(proc)
    assert proc.wait_timeouts == [10, 5]
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]


def test_sigterm_handler_restored_to_default_when_previous_unknown(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    calls = []

    def fake_signal(sig, handler):
        calls.append((sig, handler))
        return None

    monkeypatch.setattr(pr_readiness.signal, "signal", fake_signal)
    proc = _HandlerProbeProc()
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: proc)
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert calls == [
        (signal.SIGTERM, pr_readiness._raise_on_sigterm),
        (signal.SIGTERM, signal.SIG_DFL),
    ]


def test_interrupt_closes_pipes_only_after_group_teardown(tmp_path, monkeypatch):
    class _InterruptedProc(_TimeoutProc):
        def communicate(self, timeout=None):
            raise KeyboardInterrupt

    events = []

    class _OrderedPipe(_Pipe):
        def close(self):
            events.append("close")
            super().close()

    proc = _InterruptedProc(drain=("", ""))
    proc.stdout, proc.stderr = _OrderedPipe(), _OrderedPipe()
    _timeout_harness(tmp_path, monkeypatch, proc)
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: events.append("kill"))
    with pytest.raises(KeyboardInterrupt):
        _check_inner_loop_tests(tmp_path)
    assert events == ["kill", "kill", "close", "close"]


def test_interrupt_closes_pipes_after_teardown(tmp_path, monkeypatch):
    class _InterruptedProc(_TimeoutProc):
        def communicate(self, timeout=None):
            raise KeyboardInterrupt

    proc = _InterruptedProc(drain=("", ""))
    _timeout_harness(tmp_path, monkeypatch, proc)
    with pytest.raises(KeyboardInterrupt):
        _check_inner_loop_tests(tmp_path)
    assert proc.stdout.closed and proc.stderr.closed


class _HandlerProbeProc(_TimeoutProc):
    def __init__(self, behaviour=None):
        super().__init__(drain=("", ""))
        self.behaviour = behaviour
        self.handler_during = "unset"
        self.returncode = 0

    def communicate(self, timeout=None):
        self.handler_during = signal.getsignal(signal.SIGTERM)
        if self.behaviour:
            self.behaviour()
        return "", ""


def test_sigterm_handler_installed_during_run_and_restored(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    sentinel = lambda *a: None  # noqa: E731
    old = signal.signal(signal.SIGTERM, sentinel)
    try:
        proc = _HandlerProbeProc()
        monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: proc)
        assert _check_inner_loop_tests(tmp_path).passed is True
        assert proc.handler_during is pr_readiness._raise_on_sigterm
        assert signal.getsignal(signal.SIGTERM) is sentinel
    finally:
        signal.signal(signal.SIGTERM, old)


def test_sigterm_handler_restored_when_communicate_raises(tmp_path, monkeypatch):
    sent = _timeout_harness(tmp_path, monkeypatch, None)
    sentinel = lambda *a: None  # noqa: E731
    old = signal.signal(signal.SIGTERM, sentinel)
    try:

        class _Boom(_TimeoutProc):
            def communicate(self, timeout=None):
                raise RuntimeError("x")

        proc = _Boom(drain=("", ""))
        monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: proc)
        with pytest.raises(RuntimeError):
            _check_inner_loop_tests(tmp_path)
        assert signal.getsignal(signal.SIGTERM) is sentinel
        assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    finally:
        signal.signal(signal.SIGTERM, old)


def test_sigterm_during_run_tears_down_group_and_exits(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    proc = _HandlerProbeProc(behaviour=lambda: os.kill(os.getpid(), signal.SIGTERM))
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: proc)
    with pytest.raises(SystemExit) as exc:
        _check_inner_loop_tests(tmp_path)
    assert exc.value.code == 128 + signal.SIGTERM
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]


def test_sigterm_handler_not_installed_off_main_thread(tmp_path, monkeypatch):
    import threading

    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    proc = _HandlerProbeProc()
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", lambda *a, **k: proc)
    before = signal.getsignal(signal.SIGTERM)
    result = []
    th = threading.Thread(target=lambda: result.append(_check_inner_loop_tests(tmp_path)))
    th.start()
    th.join()
    assert result[0].passed is True
    assert proc.handler_during is before
    assert signal.getsignal(signal.SIGTERM) is before


def test_kill_group_signals_the_process_group_and_swallows_gone_or_denied(monkeypatch):
    sent = []
    monkeypatch.setattr(pr_readiness.os, "killpg", lambda pid, sig: sent.append((pid, sig)))
    pr_readiness._kill_group(7, signal.SIGTERM)
    assert sent == [(7, signal.SIGTERM)]
    for exc in (ProcessLookupError, PermissionError):

        def raiser(pid, sig, exc=exc):
            raise exc()

        monkeypatch.setattr(pr_readiness.os, "killpg", raiser)
        pr_readiness._kill_group(7, signal.SIGKILL)


def test_tail15_keeps_last_15_lines_and_tolerates_none():
    text = "".join(f"l{i}\n" for i in range(1, 21))
    assert pr_readiness._tail15(text, None, "") == "\n".join(f"l{i}" for i in range(6, 21))
    assert pr_readiness._tail15(None) == ""


# ---------------------------------------------------------------------------
# End-to-end wiring
# ---------------------------------------------------------------------------


@pytest.mark.slow
def test_assess_pr_readiness_all_pass(git_repo):
    """Every artifact stubbed minimally so all 14 checks pass; verifies wiring."""
    repo, base = git_repo
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-q", "-m", "add a.py\n\nPrompt-Artifact: none (LOW risk)\n")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()

    # inner-loop test stub — always exits 0
    scripts_dir = repo / "scripts" / "framework"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "run_tests_inner_loop.sh").write_text("#!/bin/bash\nexit 0\n")

    # step manifest — no required signoffs, system tests not applicable
    contract_dir = repo / "contract"
    contract_dir.mkdir()
    (contract_dir / "step-manifest.yaml").write_text(
        "steps:\n  - id: 1\n    required_signoffs: []\n    system_test_applicable: false\n"
    )

    # register present but empty (no required roles to satisfy)
    signoffs_dir = repo / ".claudetmp" / "signoffs"
    signoffs_dir.mkdir(parents=True)
    (signoffs_dir / "step1-register.md").write_text(
        f"# Sign-off Register — Step 1\nbase_sha: {base}\nhead_sha: {head}\n"
    )

    # risk-assessment.md scoped correctly
    validators_dir = repo / ".claudetmp" / "oversight" / "validators"
    validators_dir.mkdir(parents=True)
    (validators_dir / "risk-assessment.md").write_text(
        f"base_sha: {base}\nhead_sha: {head}\nvalidated_tier: LOW\n"
    )
    (validators_dir / "summary.json").write_text('{"composite_score": 0.1}')

    # evaluator verdict + handoff artifacts
    oversight_dir = repo / ".claudetmp" / "oversight"
    (oversight_dir / "step1-evaluation-20260802T060000Z.md").write_text(
        "**Recommendation:** PROCEED\n"
    )
    (oversight_dir / "step1-panel-context.md").write_text("x")
    (oversight_dir / "step1-handoff.md").write_text("x")

    result = assess_pr_readiness(
        "cid123",
        base,
        head,
        1,
        "LOW",
        repo_root=repo,
        system_test_applicable=False,
        write_state=True,
    )
    assert result.passed, [(c.check_id, c.detail) for c in result.failures]
    assert result.session_state_written is True


@pytest.mark.slow
def test_assess_pr_readiness_fails_closed_when_artifacts_absent(tmp_path):
    (tmp_path / "scripts" / "framework").mkdir(parents=True)
    (tmp_path / "scripts" / "framework" / "run_tests_inner_loop.sh").write_text(
        "#!/bin/bash\nexit 0\n"
    )
    result = assess_pr_readiness(
        "cid123",
        BASE,
        HEAD,
        1,
        "LOW",
        repo_root=tmp_path,
        write_state=False,
    )
    assert result.passed is False
    failing_ids = {c.check_id for c in result.failures}
    assert "REQ-W-04" in failing_ids  # risk-assessment.md absent
    assert "REQ-W-05" in failing_ids  # register absent
    assert "REQ-W-13" in failing_ids  # evaluation file absent
    assert "REQ-W-14" in failing_ids  # panel-context/handoff absent


# ---------------------------------------------------------------------------
# REQ-W-08: ledger-aware effective verdict (#2084, ADR-2084 AD-1/AD-2)
# ---------------------------------------------------------------------------


_SRL = pr_readiness._load_oversight_module("second_review_logic.py")
_VL = _SRL._load_validation_logic()
_SR_HIGH = {"severity": "high", "file": "a.py", "category": "logic-error", "finding": "boom"}
_SR_MEDIUM = {"severity": "medium", "file": "c.py", "cwe": "CWE-362", "finding": "race"}
_SR_CRIT = {"severity": "critical", "file": "e.py", "category": "injection", "finding": "rce"}


def _sr_sec(name, obj):
    return f"## {name}\n```json\n{json.dumps(obj)}\n```\n\n"


_SR_CLEAN = _sr_sec("agy — Correctness", {"verdict": "approve", "findings": []})


def _sr_rc(*findings, verdict="request_changes"):
    return _sr_sec("agy — Correctness", {"verdict": verdict, "findings": list(findings)})


def _sr_dir(tmp_path):
    d = tmp_path / ".claudetmp" / "second-review"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sr_report(d, name, header, sections=""):
    (d / name).write_text(
        f"# Second Review — Step 1\nverdict: {header}\nreviewed_range: x..y\n\n{sections}"
    )


def _sr_ledger(d, step, lines):
    (d / f"step{step}-ledger.jsonl").write_text("".join(ln + "\n" for ln in lines))


def _sr_led(finding, disposition):
    return json.dumps(
        {
            "files": _VL._files_of(finding),
            "class": _VL._class_of_finding(finding),
            "disposition": disposition,
        }
    )


def test_second_review_header_only_approve_fails(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve")
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "effective=skipped reason=no-vendor-section" in check.detail


def test_second_review_ledgered_blocking_passes(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    _sr_ledger(d, 1, [_sr_led(_SR_HIGH, "filed:#9")])
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is True, check.detail
    assert (
        "header='request_changes' effective=approve reason=recomputed-approve dispositioned=1"
        in check.detail
    )


def test_second_review_medium_only_request_changes_passes(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_MEDIUM))
    assert _check_second_review(tmp_path, 1, "HIGH").passed is True


def test_second_review_new_blocking_fails_with_fp8(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    check = _check_second_review(tmp_path, 1, "HIGH")
    fp8 = hashlib.sha256(_VL.fingerprint(_SR_HIGH).encode("utf-8")).hexdigest()[:8]
    assert check.passed is False
    for part in (
        "header='request_changes'",
        "effective=request_changes",
        "reason=new-blocking:agy",
        f"agy:{fp8}:high",
    ):
        assert part in check.detail


def test_second_review_approve_header_with_critical_fails(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _sr_rc(_SR_CRIT, verdict="approve"))
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "effective=request_changes" in check.detail


def test_second_review_sibling_ledgers_ignored(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    _sr_ledger(d, 10, [_sr_led(_SR_HIGH, "fixed")])
    (d / "step1-r4-ledger.jsonl").write_text(_sr_led(_SR_HIGH, "fixed") + "\n")
    assert _check_second_review(tmp_path, 1, "HIGH").passed is False


def test_second_review_sibling_reports_ignored(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1657-20260924T074756.md", "approve", _SR_CLEAN)
    _sr_report(d, "step1657-r6-20260923T224340.md", "error")
    (d / "step1657-notes.md").write_text("verdict: error\n")
    check = _check_second_review(tmp_path, "1657", "HIGH")
    assert check.passed is True and "step1657-20260924T074756.md" in check.detail


def test_second_review_only_sibling_report_means_no_file(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1657-r4-20260923T224340.md", "approve", _SR_CLEAN)
    check = _check_second_review(tmp_path, "1657", "HIGH")
    assert check.passed is False and "no second-review file matching" in check.detail


def test_second_review_ledger_edge_cases(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    assert _check_second_review(tmp_path, 1, "HIGH").passed is True  # no ledger file
    _sr_report(d, "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    assert _check_second_review(tmp_path, 1, "HIGH").passed is False  # no ledger, new blocking
    (d / "step1-ledger.jsonl").mkdir()
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "ledger step1-ledger.jsonl unreadable (IsADirectoryError)" in check.detail
    (d / "step1-ledger.jsonl").rmdir()
    (d / "step1-ledger.jsonl").write_text("[1]\n")
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "(AttributeError)" in check.detail


def test_second_review_oversight_dir_is_module_relative(tmp_path):
    assert pr_readiness._OVERSIGHT_DIR == (
        Path(pr_readiness.__file__).resolve().parents[2] / "oversight"
    )
    d = _sr_dir(tmp_path)  # tmp_path has no scripts/ directory
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    assert _check_second_review(tmp_path, 1, "HIGH").passed is True


def test_second_review_loader_failure_fails_closed(tmp_path, monkeypatch):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(pr_readiness, "_OVERSIGHT_DIR", empty)
    monkeypatch.delitem(sys.modules, "_pr_readiness_second_review_logic")
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "cannot load second_review_logic" in check.detail
    sys.modules.pop("_pr_readiness_second_review_logic", None)


def test_second_review_latest_own_report_is_judged(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    _sr_report(d, "step1-20260802T070000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "step1-20260802T070000Z.md" in check.detail


def test_second_review_hyphenated_step_id(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1644-T3.0a-20261001T000000.md", "approve", _SR_CLEAN)
    assert _check_second_review(tmp_path, "1644-T3.0a", "HIGH").passed is True
    check = _check_second_review(tmp_path, "1644", "HIGH")
    assert check.passed is False and "no second-review file" in check.detail


def test_second_review_detail_is_sanitised(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "appr\x1bove", _SR_CLEAN)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "'appr\\x1bove'" in check.detail and "\x1b" not in check.detail
    evil = dict(_SR_HIGH, finding="line1\nFAKE LOG LINE \x1b[31mred")
    _sr_report(d, "step1-20260802T070000Z.md", "request_changes", _sr_rc(evil))
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "FAKE LOG LINE" not in check.detail and "\x1b" not in check.detail
    assert "\n" not in check.detail


def test_second_review_unreadable_report_fails_closed(tmp_path):
    d = _sr_dir(tmp_path)
    (d / "step1-20260802T060000Z.md").write_bytes(b"\xff\xfe\x00bad")
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "unreadable (UnicodeDecodeError)" in check.detail


def test_second_review_directory_listing_error_fails_closed(tmp_path, monkeypatch):
    _sr_dir(tmp_path)
    real_listdir = os.listdir

    def flaky(path="."):
        if isinstance(path, int):  # the held review-directory fd
            raise PermissionError("denied")
        return real_listdir(path)

    monkeypatch.setattr(os, "listdir", flaky)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "second-review directory unreadable (PermissionError)" in check.detail
    (tmp_path / "scripts" / "framework").mkdir(parents=True)
    (tmp_path / "scripts" / "framework" / "run_tests_inner_loop.sh").write_text("exit 0\n")
    result = assess_pr_readiness(
        "cid", BASE, HEAD, 1, "HIGH", repo_root=tmp_path, write_state=False
    )
    assert "REQ-W-08" in {c.check_id for c in result.failures}


@pytest.mark.parametrize("bad", ["empty", "raises"])
def test_second_review_defence_in_depth_on_result(tmp_path, monkeypatch, bad):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)

    def raises(*_a, **_k):
        raise RuntimeError("x")

    monkeypatch.setattr(
        _SRL, "effective_verdict", (lambda *_a, **_k: {}) if bad == "empty" else raises
    )
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "effective_verdict returned no verdict" in check.detail


def test_second_review_is_eighth_check_in_assess_pr_readiness(tmp_path):
    (tmp_path / "scripts" / "framework").mkdir(parents=True)
    (tmp_path / "scripts" / "framework" / "run_tests_inner_loop.sh").write_text("exit 0\n")
    result = assess_pr_readiness(
        "cid", BASE, HEAD, 1, "HIGH", repo_root=tmp_path, write_state=False
    )
    ids = [c.check_id for c in result.checks]
    assert ids.index("REQ-W-08") == 7
    assert ids[6] == "REQ-W-07"


def test_second_review_loader_spec_none_fails_closed(tmp_path, monkeypatch):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    monkeypatch.delitem(sys.modules, "_pr_readiness_second_review_logic")
    monkeypatch.setattr(
        pr_readiness.importlib.util, "spec_from_file_location", lambda *_a, **_k: None
    )
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "cannot load second_review_logic (ImportError)" in check.detail


def test_second_review_loader_spec_without_loader_fails_closed(tmp_path, monkeypatch):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    monkeypatch.delitem(sys.modules, "_pr_readiness_second_review_logic")

    class _Spec:
        loader = None

    monkeypatch.setattr(
        pr_readiness.importlib.util, "spec_from_file_location", lambda *_a, **_k: _Spec()
    )
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "cannot load second_review_logic" in check.detail


def test_render_new_blocking_shapes():
    render = pr_readiness._render_new_blocking
    assert render(None) == "" and render("x") == "" and render([]) == ""
    entries = [
        "not-a-dict",
        {"vendor": "agy", "fp8": "deadbeef", "severity": "high", "summary": "SECRET TEXT"},
        {"vendor": "codex", "fp8": None, "severity": "blocking", "summary": "synthetic:malformed"},
    ]
    assert render(entries) == "agy:deadbeef:high, codex:synthetic:malformed"
    many = [{"vendor": "agy", "fp8": f"{i:08x}", "severity": "high"} for i in range(12)]
    out = render(many)
    assert out.endswith(", +2 more") and out.count("agy:") == 10
    assert render(many[:10]).count("more") == 0
    assert (
        render(many, limit=3) == "agy:00000000:high, agy:00000001:high, agy:00000002:high, +9 more"
    )


def test_second_review_synthetic_blocking_is_named_in_detail(tmp_path):
    d = _sr_dir(tmp_path)
    prose = "## Critical Issues\nMUST FIX: broken"
    _sr_report(
        d, "step1-20260802T060000Z.md", "request_changes", f"## agy - X\n```json\n{prose}\n```\n"
    )
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "agy:synthetic:prose-request-changes" in check.detail
    assert "MUST FIX" not in check.detail


def test_second_review_passing_detail_counts(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_HIGH, _SR_MEDIUM))
    _sr_ledger(d, 1, [_sr_led(_SR_HIGH, "fixed")])
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is True
    assert "dispositioned=1 nonblocking=1 resolved=1" in check.detail


def test_second_review_below_medium_not_required(tmp_path):
    check = _check_second_review(tmp_path, 1, "LOW")
    assert check.passed is True and "not required" in check.detail
    assert _check_second_review(tmp_path, 1, "MEDIUM").passed is False


@pytest.mark.parametrize(
    "name",
    [
        "step1-2026080T060000Z.md",
        "step1-202608020T060000Z.md",
        "step1-20260802T06000Z.md",
        "step1-20260802T0600000Z.md",
        "step1-20260802T060000ZZ.md",
        "step1-20260802T060000Z.md.bak",
        "step1-20260802T060000Z.mdx",
        "xstep1-20260802T060000Z.md",
        "step1-20260802T060000z.md",
    ],
)
def test_second_review_malformed_report_names_are_ignored(tmp_path, name):
    d = _sr_dir(tmp_path)
    _sr_report(d, name, "approve", _SR_CLEAN)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "no second-review file matching" in check.detail


def test_second_review_both_timestamp_forms_are_accepted(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000.md", "approve", _SR_CLEAN)
    assert _check_second_review(tmp_path, 1, "HIGH").passed is True
    (d / "step1-20260802T060000.md").unlink()
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    assert _check_second_review(tmp_path, 1, "HIGH").passed is True


def test_second_review_step_id_is_escaped_not_a_regex(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1x0-20260802T060000Z.md", "approve", _SR_CLEAN)
    _sr_report(d, "step1a0-20260802T060000Z.md", "approve", _SR_CLEAN)
    check = _check_second_review(tmp_path, "1.0", "HIGH")
    assert check.passed is False and "no second-review file matching" in check.detail
    _sr_report(d, "step1.0-20260802T060000Z.md", "approve", _SR_CLEAN)
    check = _check_second_review(tmp_path, "1.0", "HIGH")
    assert check.passed is True and "step1.0-20260802T060000Z.md" in check.detail


def test_second_review_latest_is_chosen_by_sorted_name_not_listing_order(tmp_path, monkeypatch):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    _sr_report(d, "step1-20260802T070000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    real_iterdir = Path.iterdir

    def newest_first(self):
        return iter(sorted(real_iterdir(self), reverse=True))

    monkeypatch.setattr(Path, "iterdir", newest_first)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "step1-20260802T070000Z.md" in check.detail
    monkeypatch.setattr(Path, "iterdir", lambda self: iter(sorted(real_iterdir(self))))
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "step1-20260802T070000Z.md" in check.detail


def test_second_review_missing_directory_is_no_file_not_unreadable(tmp_path):
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "no second-review file matching" in check.detail
    assert "unreadable" not in check.detail


def test_render_new_blocking_rejects_non_list_containers():
    entry = {"vendor": "agy", "fp8": "deadbeef", "severity": "high"}
    assert pr_readiness._render_new_blocking((entry,)) == ""
    assert pr_readiness._render_new_blocking({"k": entry}) == ""
    assert pr_readiness._render_new_blocking([entry]) == "agy:deadbeef:high"


def test_load_oversight_module_pops_sys_modules_on_exec_failure(monkeypatch, tmp_path):
    (tmp_path / "boom_mod.py").write_text("raise RuntimeError('boom')\n")
    monkeypatch.setattr(pr_readiness, "_OVERSIGHT_DIR", tmp_path)
    with pytest.raises(RuntimeError):
        pr_readiness._load_oversight_module("boom_mod.py")
    assert "_pr_readiness_boom_mod" not in sys.modules
    with pytest.raises(RuntimeError):
        pr_readiness._load_oversight_module("boom_mod.py")


def test_render_new_blocking_never_emits_reviewer_text_without_fingerprint():
    render = pr_readiness._render_new_blocking
    entries = [
        {"vendor": "agy", "fp8": None, "severity": "blocking", "summary": "evil\nINJECTED"},
        {"vendor": "codex", "fp8": "", "severity": "blocking", "summary": None},
        {"vendor": "agy", "fp8": None, "severity": "blocking", "summary": "synthetic:malformed"},
    ]
    assert (
        render(entries) == "agy:<no-fingerprint>, codex:<no-fingerprint>, agy:synthetic:malformed"
    )


_SR_F2_BLOCK = {
    "verdict": "request_changes",
    "findings": [
        {"severity": "medium", "file": "m.py", "category": "x", "finding": "m"},
        {"severity": "major", "file": "a.py", "category": "logic-error", "finding": "bad"},
    ],
}


@pytest.mark.parametrize("header", ["request_changes", "approve"])
def test_second_review_severity_invalid_finding_fails(tmp_path, header):
    # #2084 F2-T13: a valid medium finding must not give a `major` sibling a free pass.
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", header, _sr_sec("agy — Correctness", _SR_F2_BLOCK))
    _sr_ledger(d, 1, [])
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "effective=request_changes" in check.detail
    assert "reason=new-blocking:agy" in check.detail
    assert "agy:synthetic:malformed-severity" in check.detail


_SR_HIDDEN = {"severity": "high", "file": "app/db.py", "cwe": "CWE-89", "finding": "SQL injection"}


@pytest.mark.parametrize("balanced", [False, True])
@pytest.mark.parametrize("header", ["request_changes", "approve"])
def test_second_review_fence_escape_finding_fails(tmp_path, header, balanced):
    # #2084 F3-T12 (+ A-3): a finding hidden behind a forged section boundary still fails,
    # whether or not the forged fences balance.
    body = (
        '{"verdict": "approve", "findings": []}\n```\n## Notes\n'
        + json.dumps({"verdict": "request_changes", "findings": [_SR_HIDDEN]})
        + ("\n```json" if balanced else "")
    )
    d = _sr_dir(tmp_path)
    _sr_report(
        d, "step1-20260802T060000Z.md", header, f"## agy — Correctness\n```json\n{body}\n```\n\n"
    )
    _sr_ledger(d, 1, [])
    check = _check_second_review(tmp_path, 1, "HIGH")
    fp8 = hashlib.sha256(_VL.fingerprint(_SR_HIDDEN).encode("utf-8")).hexdigest()[:8]
    assert check.passed is False
    assert (
        f"header='{header}' effective=request_changes reason=cross-check-blocking" in check.detail
    )
    assert f"report:{fp8}:high" in check.detail
    assert "SQL injection" not in check.detail


# -- #2502 Part 1: REQ-W-08 refuses symlinks, FIFOs, oversize reads ----------- #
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


def test_second_review_symlinked_report_fails_closed(tmp_path):
    d = _sr_dir(tmp_path)
    real = tmp_path / "elsewhere.md"
    real.write_text("# Second Review\nverdict: approve\n\n" + _SR_CLEAN)
    (d / "step1-20260802T060000Z.md").symlink_to(real)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "step1-20260802T060000Z.md is a symlink" in check.detail


def test_second_review_symlinked_ledger_fails_closed(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    real = tmp_path / "elsewhere.jsonl"
    real.write_text("")
    (d / "step1-ledger.jsonl").symlink_to(real)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "step1-ledger.jsonl is a symlink" in check.detail


def test_second_review_symlinked_review_dir_fails_closed(tmp_path):
    real = tmp_path / "elsewhere"
    real.mkdir()
    _sr_report(real, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    (tmp_path / ".claudetmp").mkdir()
    (tmp_path / ".claudetmp" / "second-review").symlink_to(real)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "second-review: not a plain directory" in check.detail


def test_second_review_fifo_report_fails_closed_without_hanging(tmp_path):
    d = _sr_dir(tmp_path)
    os.mkfifo(d / "step1-20260802T060000Z.md")
    with _hang_guard():
        check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "unreadable" in check.detail


def test_second_review_fifo_ledger_fails_closed_without_hanging(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    os.mkfifo(d / "step1-ledger.jsonl")
    with _hang_guard():
        check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "ledger step1-ledger.jsonl unreadable" in check.detail


def test_second_review_oversize_report_and_ledger_fail_closed(tmp_path):
    d = _sr_dir(tmp_path)
    cap = pr_readiness._load_oversight_module("validation_logic.py").MAX_READ_BYTES
    (d / "step1-20260802T060000Z.md").write_bytes(b" " * (cap + 1))
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "unreadable" in check.detail
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    (d / "step1-ledger.jsonl").write_bytes(b" " * (cap + 1))
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "ledger step1-ledger.jsonl unreadable" in check.detail


def test_second_review_helper_load_failure_fails_closed(tmp_path, monkeypatch):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    srl = pr_readiness._load_oversight_module("second_review_logic.py")

    def broken():
        raise ImportError("broken sibling")

    monkeypatch.setattr(srl, "_load_validation_logic", broken)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "cannot load validation_logic (ImportError) — failing closed" in check.detail
    assert "broken sibling" not in check.detail


def test_second_review_symlinked_claudetmp_fails_closed(tmp_path):
    real = tmp_path / "elsewhere"
    _sr_report(
        _sr_dir(tmp_path / "elsewhere-root"), "step1-20260802T060000Z.md", "approve", _SR_CLEAN
    )
    real.symlink_to(tmp_path / "elsewhere-root" / ".claudetmp")
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".claudetmp").symlink_to(real)
    check = _check_second_review(root, 1, "HIGH")
    assert check.passed is False and ".claudetmp: not a plain directory" in check.detail


def test_second_review_missing_dirs_keep_no_file_message(tmp_path):
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "no second-review file matching" in check.detail
    (tmp_path / ".claudetmp").mkdir()
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "no second-review file matching" in check.detail


def test_second_review_reads_go_through_held_dir_fd(tmp_path, monkeypatch):
    """Swap the review directory for a symlink to an approving decoy right after the
    walk; the check must still judge the ORIGINAL directory (a blocking report)."""
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    _sr_report(decoy, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    vl = pr_readiness._load_oversight_module("second_review_logic.py")._load_validation_logic()
    real_open = vl.open_dir_nofollow

    def swapping(root, components):
        fd = real_open(root, components)
        d.rename(tmp_path / "moved-away")
        d.symlink_to(decoy)
        return fd

    monkeypatch.setattr(vl, "open_dir_nofollow", swapping)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False and "effective=request_changes" in check.detail


def test_second_review_crlf_report_same_verdict_as_lf(tmp_path):
    d = _sr_dir(tmp_path)
    body = "# Second Review — Step 1\nverdict: approve\nreviewed_range: x..y\n\n" + _SR_CLEAN
    (d / "step1-20260802T060000Z.md").write_bytes(body.encode())
    lf = _check_second_review(tmp_path, 1, "HIGH")
    (d / "step1-20260802T060000Z.md").write_bytes(body.replace("\n", "\r\n").encode())
    crlf = _check_second_review(tmp_path, 1, "HIGH")
    assert lf.passed is True and crlf.passed is True and crlf.detail == lf.detail


def test_second_review_validation_logic_missing_is_load_failure(tmp_path, monkeypatch):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    srl = pr_readiness._load_oversight_module("second_review_logic.py")

    def missing():
        raise FileNotFoundError("validation_logic.py")

    monkeypatch.setattr(srl, "_load_validation_logic", missing)
    check = _check_second_review(tmp_path, 1, "HIGH")
    assert check.passed is False
    assert "cannot load validation_logic (FileNotFoundError) — failing closed" in check.detail
    assert "unreadable" not in check.detail


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc/self/fd (Linux)")
def test_second_review_check_closes_held_dir_fd_on_every_path(tmp_path):
    d = _sr_dir(tmp_path)
    _sr_report(d, "step1-20260802T060000Z.md", "approve", _SR_CLEAN)
    other = tmp_path / "other"
    other.mkdir()
    _sr_report(_sr_dir(other), "step1-20260802T060000Z.md", "request_changes", _sr_rc(_SR_HIGH))
    empty = tmp_path / "empty"
    _sr_dir(empty)
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(10):
        assert _check_second_review(tmp_path, 1, "HIGH").passed is True  # approving
        assert _check_second_review(other, 1, "HIGH").passed is False  # blocking verdict
        assert _check_second_review(empty, 1, "HIGH").passed is False  # no matching file
    assert len(os.listdir("/proc/self/fd")) == before
