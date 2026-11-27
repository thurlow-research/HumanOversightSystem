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

import contextlib
import os
import signal
import subprocess
from pathlib import Path

import pytest

from scripts.automation import readopt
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
    _read_report_head,
    _tier_gte,
    _uncommitted_self_heal_artifacts,
    assess_pr_readiness,
    write_session_state,
)
from tests.automation.test_readopt import _bind_scenario, make_repo, rname, write_report

BASE = "a" * 40
HEAD = "b" * 40


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path)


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
    check = _check_second_review(tmp_path, 1, "LOW", "b", "h", [])
    assert check.passed is True


def test_second_review_missing_file_fails(tmp_path):
    check = _check_second_review(tmp_path, 1, "MEDIUM", "b", "h", [])
    assert check.passed is False


def test_second_review_error_verdict_fails(tmp_path):
    d = tmp_path / ".claudetmp" / "second-review"
    d.mkdir(parents=True)
    (d / "step1-20260802T060000Z.md").write_text("verdict: error\nreviewed_range: none\n")
    check = _check_second_review(tmp_path, 1, "MEDIUM", "b", "h", [])
    assert check.passed is False


def test_second_review_approve_verdict_passes(tmp_path):
    d = tmp_path / ".claudetmp" / "second-review"
    d.mkdir(parents=True)
    (d / "step1-20260802T060000Z.md").write_text("verdict: approve\nreviewed_range: x..y\n")
    check = _check_second_review(tmp_path, 1, "HIGH", "b", "h", [])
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
    check = _check_second_review(tmp_path, 1, "HIGH", "b", "h", [])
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


# --- #2402 W8: REQ-W-08 content binding (SPEC-219 BC-219-6) ---------------------------


def _binding_entries(sc, *, state="bound", reports=None, head=None, extra=""):
    """A register holding one worker-written readopt-binding entry (a locator, never proof)."""
    listed = ",".join(reports if reports is not None else [rname(1)])
    text = (
        "## readopt-binding | step1 | 2026-11-26T00:00:00Z\n"
        "Status: INFO\nAgent: worker\nIterations: 1\n"
        f"Readopt_original_head: {sc.original}\n"
        f"Review_binding: {state}\n"
        f"Review_binding_head_sha: {head or sc.merged}\n"
        f"Review_binding_register_sha256: {'f' * 64}\n"
        f"Review_binding_prior_sha256: {'f' * 64}\n"
        f"Review_binding_reports: {listed}\n" + extra
    )
    return _parse_register(text)


def _w08(repo, sc, entries):
    return _check_second_review(repo, 1, "HIGH", sc.base, sc.merged, entries)


def _prior(sc):
    return f"{sc.fork}..{sc.original}"


def test_w8_1_no_binding_entry_is_legacy(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", "x..y")
    assert _w08(repo, sc, []).passed is True
    write_report(repo, rname(2), "request_changes", "x..y")
    assert _w08(repo, sc, []).passed is False
    # a `none` record is also legacy
    write_report(repo, rname(3), "approve", "x..y")
    assert _w08(repo, sc, _binding_entries(sc, state="none")).passed is True


def test_w8_2_bound_set_passes_and_later_approving_current_head_report_is_ignored(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(9), "approve", f"{sc.original}..{sc.merged}")
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is True, check.detail
    assert rname(1) in check.detail


def test_w8_18_non_approving_current_head_report_outside_bound_set_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(9), "request_changes", f"{sc.original}..{sc.merged}")
    write_report(
        repo, rname(10), "approve", f"{'1' * 40}..{'2' * 40}"
    )  # latest approves: reach the deeper rule
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert rname(9) in check.detail
    assert "current-head-report-not-approving" in check.detail


def test_w8_19_later_non_approving_report_at_original_head_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(9), "request_changes", f"{sc.base}..{sc.original}")
    write_report(
        repo, rname(10), "approve", f"{'1' * 40}..{'2' * 40}"
    )  # latest approves: reach the deeper rule
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert rname(9) in check.detail
    assert "later-report-not-approving" in check.detail


def test_w8_20_exact_approve_with_non_approving_merge_delta_at_head_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "request_changes", f"{sc.original}..{sc.merged}")
    write_report(
        repo, rname(10), "approve", f"{'1' * 40}..{'2' * 40}"
    )  # latest approves: reach the deeper rule
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert rname(2) in check.detail
    assert "current-head-report-not-approving" in check.detail


def test_w8_20_exact_approve_with_approving_merge_delta_at_head_passes(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "approve", f"{sc.original}..{sc.merged}")
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is True


def test_w8_21_exact_approve_with_later_non_approving_other_range_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "request_changes", f"{sc.base}..{sc.original}")
    assert _w08(repo, sc, []).passed is False  # legacy reads the latest report
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert rname(2) in check.detail
    assert "binding cannot relax the legacy verdict" in check.detail


def test_w8_23_exact_set_later_non_approving_report_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "request_changes", f"{sc.base}..{sc.original}")
    write_report(
        repo, rname(3), "approve", f"{'1' * 40}..{'2' * 40}"
    )  # latest approves: legacy passes, reach the exact-set rule
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert rname(2) in check.detail
    assert "later-report-not-approving" in check.detail


def test_w8_24_exact_reports_appearing_during_binding_check_fail_closed(repo, monkeypatch):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    monkeypatch.setattr(
        readopt,
        "compute_review_binding",
        lambda *a, **k: readopt.ReviewBinding(
            binding="none", reason="x", exact_reports=(rname(1),)
        ),
    )
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "appeared during binding check" in check.detail


def _scenario_exact_then_later_rc(repo, sc):
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "request_changes", f"{sc.base}..{sc.original}")


def _scenario_bound_latest_rc(repo, sc):
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(9), "request_changes", f"{sc.original}..{sc.merged}")


def _scenario_bound_set_with_rc(repo, sc):
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "request_changes", _prior(sc))


def _scenario_exact_approve_then_delta_rc(repo, sc):
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "request_changes", f"{sc.original}..{sc.merged}")


def _scenario_all_approve(repo, sc):
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "approve", f"{sc.base}..{sc.merged}")


@pytest.mark.parametrize(
    "build",
    [
        _scenario_exact_then_later_rc,
        _scenario_bound_latest_rc,
        _scenario_bound_set_with_rc,
        _scenario_exact_approve_then_delta_rc,
        _scenario_all_approve,
    ],
)
def test_w8_22_bound_branch_is_never_more_permissive_than_legacy(repo, build):
    """[SR-4] A worker-written record can only add checks, never remove one."""
    sc = _bind_scenario(repo)
    build(repo, sc)
    legacy = _w08(repo, sc, [])
    bound = _w08(repo, sc, _binding_entries(sc, reports=[rname(1)]))
    if not legacy.passed:
        assert bound.passed is False, bound.detail


def test_w8_3_bound_set_with_request_changes_fails_naming_it(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "request_changes", _prior(sc))
    write_report(
        repo, rname(9), "approve", f"{'1' * 40}..{'2' * 40}"
    )  # latest approves: legacy passes, reach bad_bound
    check = _w08(repo, sc, _binding_entries(sc, reports=[rname(1), rname(2)]))
    assert check.passed is False
    assert "bound report(s) not approving" in check.detail
    assert rname(2) in check.detail and rname(1) not in check.detail


def test_w8_4_handwritten_bound_with_fake_hashes_fails_when_script_says_none(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{'1' * 40}..{'2' * 40}")
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "not reproduced" in check.detail


def test_w8_5_recorded_report_list_differs_from_rederived(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "approve", _prior(sc))
    check = _w08(repo, sc, _binding_entries(sc, reports=[rname(1)]))
    assert check.passed is False
    assert "differ" in check.detail


def test_w8_6_record_pinned_to_another_head_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    check = _w08(repo, sc, _binding_entries(sc, head=sc.original))
    assert check.passed is False
    assert "AC7" in check.detail


@pytest.mark.parametrize("exact_is_latest", [True, False])
def test_w8_7_exact_range_request_changes_fails_despite_binding(repo, exact_is_latest):
    sc = _bind_scenario(repo)
    exact = f"{sc.base}..{sc.merged}"
    write_report(repo, rname(1), "request_changes", exact)
    write_report(repo, rname(2), "approve", _prior(sc))
    if not exact_is_latest:
        write_report(repo, rname(3), "approve", f"{sc.original}..{sc.merged}")
    else:
        write_report(repo, rname(3), "request_changes", exact)
    check = _w08(repo, sc, _binding_entries(sc, reports=[rname(2)]))
    assert check.passed is False
    assert rname(1) in check.detail or rname(3) in check.detail


def test_w8_11_all_approve_exact_reports_pass_when_latest_is_another_range(repo):
    sc = _bind_scenario(repo)
    exact = f"{sc.base}..{sc.merged}"
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "approve", exact)
    write_report(repo, rname(3), "approve", exact)
    write_report(repo, rname(4), "approve", f"{sc.original}..{sc.merged}")
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is True, check.detail
    assert rname(2) in check.detail and rname(3) in check.detail


def test_w8_13_earlier_exact_request_changes_fails_despite_later_exact_approve(repo):
    sc = _bind_scenario(repo)
    exact = f"{sc.base}..{sc.merged}"
    write_report(repo, rname(1), "request_changes", exact)
    write_report(repo, rname(2), "approve", exact)
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert rname(1) in check.detail and rname(2) not in check.detail


def test_w8_14_sibling_substep_report_is_not_a_candidate(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    sibling = write_report(
        repo, "step1-s2-20261118T069900Z.md", "approve", f"{sc.base}..{sc.merged}"
    )
    assert sibling.name > rname(1)  # lexically latest under the loose glob
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is True, check.detail
    assert sibling.name not in check.detail


def test_w8_15_unparseable_candidate_fails_closed_in_bound_branch(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "approve", _prior(sc)).write_text("no header\n")
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False


def test_w8_16_symlinked_second_review_dir_fails_exact_set_check(repo, tmp_path):
    sc = _bind_scenario(repo)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / rname(1)).write_text(f"verdict: approve\nreviewed_range: {sc.base}..{sc.merged}\n")
    (repo / ".claudetmp").mkdir(exist_ok=True)
    (repo / ".claudetmp" / "second-review").symlink_to(outside, target_is_directory=True)
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "second-review report set rejected: report-not-regular" in check.detail


def test_w8_17_validly_named_directory_member_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(2), "approve", f"{sc.base}..{sc.merged}")
    (repo / ".claudetmp" / "second-review" / rname(1)).mkdir()
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "second-review report set rejected: report-not-regular" in check.detail


def test_w8_8_binding_error_fails(repo, monkeypatch):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    monkeypatch.setattr(
        readopt,
        "compute_review_binding",
        lambda *a, **k: readopt.ReviewBinding(binding="none", reason="error: boom", error=True),
    )
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "binding error" in check.detail


def test_w8_9_stale_bound_record_with_exact_latest_report_takes_exact_set_path(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "approve", f"{sc.base}..{sc.merged}")
    check = _w08(repo, sc, _binding_entries(sc, head=sc.original))
    assert check.passed is True, check.detail
    assert rname(2) in check.detail


def test_w8_9b_stale_bound_record_with_exact_non_approving_report_fails(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "request_changes", f"{sc.base}..{sc.merged}")
    check = _w08(repo, sc, _binding_entries(sc, head=sc.original))
    assert check.passed is False
    assert rname(2) in check.detail
    assert rname(1) not in check.detail


def test_w8_10_mixed_verdict_2151_shape_fails_naming_both_request_changes(repo):
    sc = _bind_scenario(repo)
    verdicts = ["approve", "request_changes", "approve", "request_changes"]
    for i, v in enumerate(verdicts):
        write_report(repo, rname(i), v, _prior(sc))
    write_report(
        repo, rname(9), "approve", f"{'1' * 40}..{'2' * 40}"
    )  # latest approves: legacy passes, reach bad_bound
    check = _w08(repo, sc, _binding_entries(sc, reports=[rname(i) for i in range(4)]))
    assert check.passed is False
    assert "bound report(s) not approving" in check.detail
    assert rname(1) in check.detail and rname(3) in check.detail
    assert rname(0) not in check.detail and rname(2) not in check.detail


def test_w8_12_latest_report_without_verdict_in_first_ten_lines_fails(repo):
    sc = _bind_scenario(repo)
    report = write_report(repo, rname(1), "approve", _prior(sc))
    report.write_text("# Second review\n" + "\n" * 12 + "verdict: approve\n")
    check = _w08(repo, sc, [])
    assert check.passed is False
    assert "not an approving verdict" in check.detail


# --- #2468: guarded legacy-report read and bound-branch order -------------------------------


@contextlib.contextmanager
def _hang_guard(seconds=10):
    def on_alarm(signum, frame):
        raise AssertionError("blocked reading a FIFO")

    old = signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def _report_dir_of(repo: Path) -> Path:
    d = repo / ".claudetmp" / "second-review"
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_w8_25_fifo_latest_report_does_not_hang(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    os.mkfifo(_report_dir_of(repo) / rname(2))
    with _hang_guard():
        check = _w08(repo, sc, [])
    assert check.passed is False
    assert check.detail == f"{rname(2)} unreadable (not-a-regular-file) — no verdict"
    with _hang_guard():
        assert _read_report_head(_report_dir_of(repo) / rname(2)) == (None, "not-a-regular-file")
        bound = _w08(repo, sc, _binding_entries(sc))
    assert bound.passed is False
    assert "second-review report set rejected: report-not-regular" in bound.detail


def test_w8_25_fifo_with_loose_name_reaches_guarded_read_under_bound_record(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    os.mkfifo(_report_dir_of(repo) / "step1-s2-20261118T0600Z.md")
    with _hang_guard():
        check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "binding cannot relax the legacy verdict" in check.detail
    assert "unreadable (not-a-regular-file)" in check.detail


def test_w8_26_symlinked_latest_report_is_not_followed(repo, tmp_path):
    sc = _bind_scenario(repo)
    target = tmp_path / "target.md"
    target.write_text("verdict: approve\nreviewed_range: x..y\n")
    (_report_dir_of(repo) / rname(1)).symlink_to(target)
    check = _w08(repo, sc, [])
    assert check.passed is False
    assert check.detail == f"{rname(1)} unreadable (open-failed:ELOOP) — no verdict"


def test_w8_27_non_utf8_report_fails_closed_without_raising(repo):
    sc = _bind_scenario(repo)
    path = _report_dir_of(repo) / rname(1)
    path.write_bytes(b"# R\n\nverdict: approve\nreviewed_range: x..y\n\xff\xfe\n")
    check = _w08(repo, sc, [])
    assert check.passed is False
    assert check.detail == f"{rname(1)} unreadable (decode-failed) — no verdict"
    path.write_bytes(b"# R\n\nverdict: appr\xffove\nreviewed_range: x..y\n")
    assert _w08(repo, sc, []).detail == f"{rname(1)} unreadable (decode-failed) — no verdict"
    assert _read_report_head(path) == (None, "decode-failed")


def test_w8_28_oversized_report_reads_only_the_cap_and_still_parses_header(repo, monkeypatch):
    sc = _bind_scenario(repo)
    path = _report_dir_of(repo) / rname(1)
    path.write_text("# R\n\nverdict: approve\nreviewed_range: x..y\n" + "z" * (1 << 20) + "\n")
    requested: list[int] = []
    real_read = os.read

    def counting_read(fd, n):
        requested.append(n)
        return real_read(fd, n)

    monkeypatch.setattr(pr_readiness.os, "read", counting_read)
    check = _w08(repo, sc, [])
    assert check.passed is True, check.detail
    assert sum(requested) <= 64 * 1024 + 1
    monkeypatch.undo()
    # the verdict line straddles the cap: the partial trailing line is dropped, so no verdict
    path.write_text("# R\n" + "p" * (64 * 1024 - 20) + "\nverdict: approve_x\n" + "q" * 100)
    cut = _w08(repo, sc, [])
    assert cut.passed is False and "verdict=None" in cut.detail
    path.write_text("a" * (64 * 1024 + 500))  # no newline before the cap
    nonl = _w08(repo, sc, [])
    assert nonl.passed is False and "verdict=None" in nonl.detail


def test_w8_29_bound_branch_validates_before_the_legacy_read(repo, monkeypatch, tmp_path):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    (_report_dir_of(repo) / rname(2)).mkdir()

    def boom(*a, **k):
        raise AssertionError("legacy reader called before report-set validation")

    monkeypatch.setattr(pr_readiness, "_read_report_head", boom)
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "second-review report set rejected: report-not-regular" in check.detail


def test_w8_29_symlinked_directory_is_rejected_before_any_legacy_open(repo, monkeypatch, tmp_path):
    sc = _bind_scenario(repo)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / rname(1)).write_text(f"verdict: approve\nreviewed_range: {sc.base}..{sc.merged}\n")
    (repo / ".claudetmp").mkdir(exist_ok=True)
    (repo / ".claudetmp" / "second-review").symlink_to(outside, target_is_directory=True)

    def boom(*a, **k):
        raise AssertionError("legacy reader called before report-set validation")

    monkeypatch.setattr(pr_readiness, "_read_report_head", boom)
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is False
    assert "second-review report set rejected" in check.detail


def _count_listings(monkeypatch):
    calls: list[object] = []
    real = readopt.list_step_reports

    def counting(*a, **k):
        res = real(*a, **k)
        calls.append(res)
        return res

    monkeypatch.setattr(readopt, "list_step_reports", counting)
    return calls


def test_w8_30_exact_set_decision_uses_a_single_listing(repo, monkeypatch):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    calls = _count_listings(monkeypatch)
    seen: list[object] = []
    real_exact = pr_readiness._check_exact_report_set

    def spy(listing, base, head):
        seen.append(listing)
        return real_exact(listing, base, head)

    monkeypatch.setattr(pr_readiness, "_check_exact_report_set", spy)
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is True, check.detail
    assert len(calls) == 1
    assert len(seen) == 1 and seen[0] is calls[0]


def test_w8_30_bound_path_lists_exactly_twice(repo, monkeypatch):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", _prior(sc))
    calls = _count_listings(monkeypatch)
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is True, check.detail
    assert len(calls) == 2  # step 3(a) + compute_review_binding


def test_w8_31_later_non_approving_none_range_report_fails_on_both_paths(repo):
    sc = _bind_scenario(repo)
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "error", "none")
    write_report(repo, rname(3), "approve", f"{'1' * 40}..{'2' * 40}")
    exact = _w08(repo, sc, _binding_entries(sc))
    assert exact.passed is False and "later-report-not-approving" in exact.detail
    for f in _report_dir_of(repo).glob("*.md"):
        f.unlink()
    write_report(repo, rname(1), "approve", _prior(sc))
    write_report(repo, rname(2), "error", "none")
    write_report(repo, rname(3), "approve", f"{'1' * 40}..{'2' * 40}")
    bound = _w08(repo, sc, _binding_entries(sc))
    assert bound.passed is False
    assert "recorded binding not reproduced: later-report-not-approving:" in bound.detail


# --- #2402 unit-test round 1: mutant-killing tests for the guarded head reader ----------------


def test_read_report_head_exactly_at_cap_is_returned_whole(tmp_path):
    path = tmp_path / "r.md"
    path.write_bytes(b"abc\ndefghi")  # exactly 10 bytes, no trailing newline
    assert _read_report_head(path, limit=10) == ("abc\ndefghi", None)


def test_read_report_head_over_cap_keeps_the_last_complete_line_with_its_newline(tmp_path):
    path = tmp_path / "r.md"
    path.write_bytes(b"abc\ndef\nghijklm")
    assert _read_report_head(path, limit=10) == ("abc\ndef\n", None)


def test_read_report_head_read_oserror_names_errno_and_still_closes_fd(tmp_path, monkeypatch):
    import errno

    path = tmp_path / "r.md"
    path.write_text("verdict: approve\n")
    closed: list[int] = []
    real_close = os.close

    def failing_read(fd, n):
        raise OSError(errno.EIO, "io")

    def recording_close(fd):
        closed.append(fd)
        real_close(fd)

    monkeypatch.setattr(pr_readiness.os, "read", failing_read)
    monkeypatch.setattr(pr_readiness.os, "close", recording_close)
    assert _read_report_head(path) == (None, "read-failed:EIO")
    assert len(closed) == 1


def test_read_report_head_closes_fd_on_non_regular_file(tmp_path, monkeypatch):
    closed: list[int] = []
    real_close = os.close

    def recording_close(fd):
        closed.append(fd)
        real_close(fd)

    monkeypatch.setattr(pr_readiness.os, "close", recording_close)
    assert _read_report_head(tmp_path) == (None, "not-a-regular-file")
    assert len(closed) == 1


def test_w8_exact_set_later_rule_uses_the_latest_exact_report_not_the_earliest(repo):
    sc = _bind_scenario(repo)
    other = f"{'1' * 40}..{'2' * 40}"
    write_report(repo, rname(1), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(2), "request_changes", other)
    write_report(repo, rname(3), "approve", f"{sc.base}..{sc.merged}")
    write_report(repo, rname(4), "approve", other)
    check = _w08(repo, sc, _binding_entries(sc))
    assert check.passed is True, check.detail
    assert rname(3) in check.detail
