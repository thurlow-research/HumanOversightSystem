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

import fcntl
import hashlib
import json
import os
import resource
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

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


class _Pipe:
    """A readable pipe end holding canned bytes (its write end is already closed)."""

    closed = False

    def __init__(self, data=b""):
        r, w = os.pipe()
        os.write(w, data)
        os.close(w)
        self._file = os.fdopen(r, "rb")

    def fileno(self):
        return self._file.fileno()

    def close(self):
        self.closed = True
        self._file.close()


class _FakeProc:
    """Popen stand-in: canned stdout/stderr, and the shim's status line written to the status
    pipe the module passes in pass_fds (second fd)."""

    pid = 4242

    def __init__(self, out=b"", err=b"", status=b"exit 0\n", reap=True):
        self.returncode = None
        self.wait_timeouts = []
        self.leader_timeouts = []
        self.stdout = _Pipe(out)
        self.stderr = _Pipe(err)
        self.status = status
        self._reap = reap

    def popen(self, *args, **kwargs):
        if self.status:
            os.write(kwargs["pass_fds"][1], self.status)
        return self

    def wait(self, timeout=None):
        self.wait_timeouts.append(timeout)
        if not self._reap:
            raise subprocess.TimeoutExpired("cmd", timeout)
        self.returncode = -signal.SIGKILL
        return self.returncode


_REAL_KILL_GROUP = pr_readiness._kill_group
_REAL_LEADER_LOST = pr_readiness._leader_lost
_REAL_WAIT_EXITED = pr_readiness._wait_exited_unreaped


@pytest.fixture(autouse=True)
def _fake_pids_are_ours(monkeypatch):
    # Fake leaders (pid 4242) are not our children; real ownership checks would say "lost".
    monkeypatch.setattr(pr_readiness, "_leader_lost", lambda pid: False)


def _patch_leader(monkeypatch, exited=True, hook=None, state=None):
    """Replace _wait_leader; returns the list of timeouts it was called with."""
    seen = []
    result = state or ("exited" if exited else "timeout")

    def fake(proc, timeout):
        seen.append(timeout)
        if hook:
            hook()
        return result

    monkeypatch.setattr(pr_readiness, "_wait_leader", fake)
    if pr_readiness._wait_exited_unreaped is _REAL_WAIT_EXITED:
        monkeypatch.setattr(pr_readiness, "_wait_exited_unreaped", lambda pid, g: "exited")
    if pr_readiness._kill_group is _REAL_KILL_GROUP:
        # the fake pid is not ours: never let a test killpg a real group by accident
        monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: None)
    return seen


def _fake_success(monkeypatch):
    seen = _patch_leader(monkeypatch)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", _FakeProc().popen)
    return seen


def _raise_kbd():
    raise KeyboardInterrupt


def _raise_runtime():
    raise RuntimeError("x")


def _timeout_harness(tmp_path, monkeypatch, proc, clock=(100, 105), hook=None, exited=False):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv(_CAP_ENV, "120")
    ticks = iter(clock)
    monkeypatch.setattr(
        pr_readiness,
        "time",
        type("T", (), {"monotonic": staticmethod(lambda: next(ticks))}),
    )
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    proc.leader_timeouts = _patch_leader(monkeypatch, exited=exited, hook=hook)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)
    return sent


@pytest.mark.parametrize("env", [None, ""])
def test_inner_loop_default_cap_when_unset_or_empty(tmp_path, monkeypatch, env):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    if env is None:
        monkeypatch.delenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", env)
    seen = _fake_success(monkeypatch)
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert seen == [1800]


def test_inner_loop_valid_override_honoured(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.setenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", "3600")
    seen = _fake_success(monkeypatch)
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
        'echo started\nsleep 300 &\necho $! > "$PIDFILE"\nsleep 300\n',
    )
    monkeypatch.setenv("PIDFILE", str(pidfile))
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


def test_inner_loop_os_pipe_failure_fails_closed(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv("HOS_PR_READINESS_INNER_LOOP_TIMEOUT", raising=False)

    def emfile():
        raise OSError(24, "Too many open files")

    monkeypatch.setattr(pr_readiness.os, "pipe", emfile)
    monkeypatch.setattr(
        pr_readiness.subprocess, "Popen", lambda *a, **k: pytest.fail("Popen reached")
    )
    before = signal.getsignal(signal.SIGTERM)
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "failed to start: OSError" in check.detail
    assert signal.getsignal(signal.SIGTERM) is before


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
    seen = _fake_success(monkeypatch)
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


def test_inner_loop_timeout_escalates_sigterm_then_sigkill_and_reports_elapsed_and_cap(
    tmp_path, monkeypatch
):
    proc = _FakeProc(out=b"OUT\n", err=b"ERR\n", reap=False)
    sent = _timeout_harness(tmp_path, monkeypatch, proc)
    check = _check_inner_loop_tests(tmp_path)
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert proc.wait_timeouts == [5]
    assert proc.leader_timeouts == [120]
    assert check.passed is False
    assert "timed out after 5s (cap 120s;" in check.detail
    assert check.detail.endswith("OUT\nERR")


def test_inner_loop_timeout_decodes_partial_bytes_and_closes_pipes(tmp_path, monkeypatch):
    proc = _FakeProc(out=b"partial\xff", reap=False)
    _timeout_harness(tmp_path, monkeypatch, proc)
    check = _check_inner_loop_tests(tmp_path)
    assert check.detail.endswith("partial\ufffd")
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
    seen = _fake_success(monkeypatch)
    monkeypatch.setenv(_CAP_ENV, "0900")
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert seen == [900]
    monkeypatch.setenv(_CAP_ENV, "00900")
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert _CAP_ENV in check.detail
    assert seen == [900]


def test_inner_loop_interrupt_tears_down_group_and_propagates(tmp_path, monkeypatch):
    proc = _FakeProc(reap=False)
    sent = _timeout_harness(tmp_path, monkeypatch, proc, hook=_raise_kbd)
    with pytest.raises(KeyboardInterrupt):
        _check_inner_loop_tests(tmp_path)
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert proc.wait_timeouts == [5]


@pytest.mark.parametrize("code", [0, 1])
def test_inner_loop_non_utf8_output_does_not_crash(tmp_path, monkeypatch, code):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    monkeypatch.setenv("STUB_CODE", str(code))
    _write_inner_loop_stub(
        tmp_path,
        "printf 'ok\\377\\376bad\\n'\nprintf 'e\\377\\n' >&2\nexit $STUB_CODE\n",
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
    proc = _FakeProc(reap=False)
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
    proc = _FakeProc(reap=False)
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
    events = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: events.append(("kill", sig)))
    monkeypatch.setattr(pr_readiness, "_sleep", lambda s: events.append(("sleep", s)))
    proc = _FakeProc(reap=False)
    proc.wait = lambda timeout=None: events.append(("reap", timeout))
    pr_readiness._terminate_group(proc)
    # No group signal may follow the reap (a reaped pgid can be recycled).
    assert events == [
        ("kill", signal.SIGTERM),
        ("sleep", 10),
        ("kill", signal.SIGKILL),
        ("reap", 5),
    ]
    assert sent == []


def test_sigterm_handler_restored_to_default_when_previous_unknown(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    calls = []

    def fake_signal(sig, handler):
        calls.append((sig, handler))
        return None

    monkeypatch.setattr(pr_readiness.signal, "signal", fake_signal)
    proc = _HandlerProbeProc()
    _install_probe(monkeypatch, proc)
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert calls == [
        (signal.SIGTERM, pr_readiness._raise_on_sigterm),
        (signal.SIGTERM, signal.SIG_DFL),
    ]


def test_interrupt_closes_pipes_only_after_group_teardown(tmp_path, monkeypatch):
    events = []

    class _OrderedPipe(_Pipe):
        def close(self):
            events.append("close")
            super().close()

    proc = _FakeProc(reap=False)
    proc.stdout.close()
    proc.stderr.close()
    proc.stdout, proc.stderr = _OrderedPipe(), _OrderedPipe()
    _timeout_harness(tmp_path, monkeypatch, proc, hook=_raise_kbd)
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: events.append("kill"))
    with pytest.raises(KeyboardInterrupt):
        _check_inner_loop_tests(tmp_path)
    assert events == ["kill", "kill", "close", "close"]


def test_interrupt_closes_pipes_after_teardown(tmp_path, monkeypatch):
    proc = _FakeProc(reap=False)
    _timeout_harness(tmp_path, monkeypatch, proc, hook=_raise_kbd)
    with pytest.raises(KeyboardInterrupt):
        _check_inner_loop_tests(tmp_path)
    assert proc.stdout.closed and proc.stderr.closed


class _HandlerProbeProc(_FakeProc):
    def __init__(self, behaviour=None):
        super().__init__()
        self.behaviour = behaviour
        self.handler_during = "unset"

    def probe(self):
        self.handler_during = signal.getsignal(signal.SIGTERM)
        if self.behaviour:
            self.behaviour()


def _install_probe(monkeypatch, proc):
    _patch_leader(monkeypatch, hook=proc.probe)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)


def test_sigterm_handler_installed_during_run_and_restored(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    sentinel = lambda *a: None  # noqa: E731
    old = signal.signal(signal.SIGTERM, sentinel)
    try:
        proc = _HandlerProbeProc()
        _install_probe(monkeypatch, proc)
        assert _check_inner_loop_tests(tmp_path).passed is True
        assert proc.handler_during is pr_readiness._raise_on_sigterm
        assert signal.getsignal(signal.SIGTERM) is sentinel
    finally:
        signal.signal(signal.SIGTERM, old)


def test_sigterm_handler_restored_when_wait_raises(tmp_path, monkeypatch):
    proc = _FakeProc(reap=False)
    sent = _timeout_harness(tmp_path, monkeypatch, proc, hook=_raise_runtime)
    sentinel = lambda *a: None  # noqa: E731
    old = signal.signal(signal.SIGTERM, sentinel)
    try:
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
    _install_probe(monkeypatch, proc)
    with pytest.raises(SystemExit) as exc:
        _check_inner_loop_tests(tmp_path)
    assert exc.value.code == 128 + signal.SIGTERM
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]


def test_sigterm_handler_not_installed_off_main_thread(tmp_path, monkeypatch):
    import threading

    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    proc = _HandlerProbeProc()
    _install_probe(monkeypatch, proc)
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


def test_terminate_group_skips_every_signal_once_leader_is_reaped(monkeypatch):
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    proc = _FakeProc(reap=False)
    proc.returncode = 0  # already reaped
    pr_readiness._terminate_group(proc)
    assert sent == []
    assert proc.wait_timeouts == []


def test_sigterm_handler_is_installed_before_popen_and_restored_if_popen_raises(
    tmp_path, monkeypatch
):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    seen = []

    def boom(*a, **k):
        seen.append(signal.getsignal(signal.SIGTERM))
        raise PermissionError("denied")

    monkeypatch.setattr(pr_readiness.subprocess, "Popen", boom)
    before = signal.getsignal(signal.SIGTERM)
    assert _check_inner_loop_tests(tmp_path).passed is False
    assert seen == [pr_readiness._raise_on_sigterm]
    assert signal.getsignal(signal.SIGTERM) is before


def test_sigterm_between_popen_and_wait_still_tears_down(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    proc = _FakeProc(reap=False)
    _patch_leader(monkeypatch, exited=False)

    def popen(*a, **k):
        os.kill(os.getpid(), signal.SIGTERM)  # held back until the launch block is left
        return proc

    monkeypatch.setattr(pr_readiness.subprocess, "Popen", popen)
    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        _check_inner_loop_tests(tmp_path)
    assert signal.getsignal(signal.SIGTERM) is before
    # The signal was held back until proc was set, so the group is torn down.
    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]


def test_terminate_group_masked_blocks_term_and_int_then_restores(monkeypatch):
    seen = []

    def fake_terminate(proc):
        seen.append(signal.pthread_sigmask(signal.SIG_BLOCK, set()))

    monkeypatch.setattr(pr_readiness, "_terminate_group", fake_terminate)
    before = signal.pthread_sigmask(signal.SIG_BLOCK, set())
    pr_readiness._terminate_group_masked(object())
    assert {signal.SIGTERM, signal.SIGINT} <= seen[0]
    assert signal.pthread_sigmask(signal.SIG_BLOCK, set()) == before


def test_terminate_group_masked_restores_mask_when_teardown_raises(monkeypatch):
    def boom(proc):
        raise RuntimeError("x")

    monkeypatch.setattr(pr_readiness, "_terminate_group", boom)
    before = signal.pthread_sigmask(signal.SIG_BLOCK, set())
    with pytest.raises(RuntimeError):
        pr_readiness._terminate_group_masked(object())
    assert signal.pthread_sigmask(signal.SIG_BLOCK, set()) == before


def _fd_open(fd):
    try:
        os.fstat(fd)
    except OSError:
        return False
    return True


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_suite_starts_with_an_empty_signal_mask(tmp_path, monkeypatch):
    # Launch runs with SIGINT/SIGTERM blocked and fork/exec inherits that; the shim must clear it.
    out = tmp_path / "sigblk.txt"
    monkeypatch.setenv("OUTFILE", str(out))
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(tmp_path, 'grep SigBlk /proc/$$/status > "$OUTFILE"\nexit 0\n')
    assert _check_inner_loop_tests(tmp_path).passed is True
    # bash itself blocks SIGCHLD while forking the grep, so only SIGINT/SIGTERM are asserted.
    blocked = int(out.read_text().split()[1], 16)
    assert blocked & ((1 << (signal.SIGINT - 1)) | (1 << (signal.SIGTERM - 1))) == 0


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_group_sigterm_during_grace_lets_the_suite_trap_run(tmp_path, monkeypatch):
    marker = tmp_path / "trapped.txt"
    started = tmp_path / "started.txt"
    monkeypatch.setenv("MARKER", str(marker))
    monkeypatch.setenv("STARTED", str(started))
    monkeypatch.setattr(pr_readiness, "_INNER_LOOP_TIMEOUT_MIN", 1)
    monkeypatch.setenv(_CAP_ENV, "1")
    _write_inner_loop_stub(
        tmp_path,
        "trap 'echo cleaned > \"$MARKER\"; exit 0' TERM\n"
        'echo up > "$STARTED"\n'
        "while true; do sleep 0.1; done\n",
    )
    check = _check_inner_loop_tests(tmp_path)
    assert "timed out after" in check.detail
    assert marker.read_text().strip() == "cleaned"


def test_main_console_output_escapes_check_detail(tmp_path, monkeypatch, capsys):
    forged = "bad\x1b[2J\n## Pre-PR gate result"
    result = ReadinessResult(cid="c", step=1, checks=[CheckResult("REQ-W-01", False, forged)])
    result.session_state_error = "disk\x1b[31m full"
    monkeypatch.setattr(pr_readiness, "assess_pr_readiness", lambda *a, **k: result)
    monkeypatch.setattr(
        sys,
        "argv",
        ["pr_readiness", "--cid", "c", "--base-sha", "b", "--head-sha", "h", "--step", "1"]
        + ["--risk-tier", "LOW", "--repo-root", str(tmp_path)],
    )
    pr_readiness.main()
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "  ✗ [REQ-W-01] bad\\x1b[2J" in out
    assert "\n      ## Pre-PR gate result" in out
    assert "  ✗ session-state.md write failed: disk\\x1b[31m full" in out


_HELPER_SRC = (
    "import os, sys\n"
    "sys.path.insert(0, os.environ['HELPER_REPO'])\n"
    "from pathlib import Path\n"
    "from scripts.automation.lib.pr_readiness import _check_inner_loop_tests\n"
    "_check_inner_loop_tests(Path(os.environ['HELPER_ROOT']))\n"
)


def _pid_gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return True


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_sigkill_of_readiness_process_kills_the_suite_group(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, 'sleep 300 &\necho $! > "$PIDFILE"\nwait\n')
    pidfile = tmp_path / "grandchild.pid"
    env = dict(os.environ)
    env.update(
        PIDFILE=str(pidfile),
        HELPER_ROOT=str(tmp_path),
        HELPER_REPO=str(Path(pr_readiness.__file__).resolve().parents[3]),
    )
    env.pop(_CAP_ENV, None)
    helper = subprocess.Popen(
        [sys.executable, "-c", _HELPER_SRC],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    grandchild = None
    try:
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text().strip():
                grandchild = int(pidfile.read_text().strip())
                break
            time.sleep(0.05)
        assert grandchild is not None, "stub never started"
        assert not _pid_gone(grandchild)
        helper.kill()
        helper.wait()
        for _ in range(100):
            if _pid_gone(grandchild):
                break
            time.sleep(0.05)
        else:
            pytest.fail("suite group survived SIGKILL of the readiness process")
    finally:
        helper.kill()
        helper.wait()
        if grandchild is not None and not _pid_gone(grandchild):
            os.kill(grandchild, signal.SIGKILL)


def test_markdown_detail_is_bounded():
    detail = "\n".join("L" * 5000 for _ in range(100))
    md = ReadinessResult(cid="c", step=1, checks=[CheckResult("X", False, detail)]).to_markdown(
        timestamp="T"
    )
    assert "... (truncated)" in md
    assert max(len(ln) for ln in md.split("\n")) < 1100
    assert md.count("L" * 1000) == 30


def test_markdown_session_state_error_is_literal():
    result = ReadinessResult(cid="c", step=1, checks=[])
    result.session_state_error = "disk\n## forged\x1b"
    md = result.to_markdown(timestamp="T")
    assert "\n## forged" not in md and "\x1b" not in md


def test_literal_detail_indents_continuation_lines_by_exactly_six_spaces():
    assert pr_readiness._literal_detail("a\nb\nc") == "a\n      b\n      c"
    assert pr_readiness._literal_detail("single") == "single"
    assert pr_readiness._literal_detail("") == ""
    # split("\n"), not splitlines(): a trailing newline keeps its (indented) empty line
    assert pr_readiness._literal_detail("a\n") == "a\n      "


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("\x00", "\\x00"),
        ("\x05", "\\x05"),
        ("\x7f", "\\x7f"),
        ("\x85", "\\x85"),
        ("\xa0", "\\xa0"),
        ("\xad", "\\xad"),
        ("\r", "\\x0d"),
        ("\t", "\\x09"),
        ("\x1b", "\\x1b"),
        ("\u0378", "\\u0378"),
        ("\u200b", "\\u200b"),
        ("\u2028", "\\u2028"),
        ("\U000e0001", "\\U000e0001"),
        ("\U0010ffff", "\\U0010ffff"),
    ],
)
def test_literal_detail_escapes_nonprintable_with_fixed_width_hex(raw, expected):
    assert pr_readiness._literal_detail(f"a{raw}b") == f"a{expected}b"


def test_literal_detail_keeps_printable_text_including_non_ascii_unchanged():
    text = "ok \u00e9\u0100\u4e2d\U0001f600 ~"
    assert pr_readiness._literal_detail(text) == text


def test_literal_detail_line_count_cap_is_thirty_with_marker():
    thirty = "\n".join(f"l{i}" for i in range(30))
    assert "truncated" not in pr_readiness._literal_detail(thirty)
    assert pr_readiness._literal_detail(thirty).count("\n") == 29
    thirty_one = thirty + "\nl30"
    expected = "\n      ".join([f"l{i}" for i in range(30)] + ["... (truncated)"])
    assert pr_readiness._literal_detail(thirty_one) == expected


def test_literal_detail_line_length_cap_is_one_thousand_with_ellipsis():
    exact = "x" * 1000
    assert pr_readiness._literal_detail(exact) == exact
    assert pr_readiness._literal_detail("x" * 1001) == exact + "..."
    assert pr_readiness._literal_detail("a\n" + "y" * 5000) == "a\n      " + "y" * 1000 + "..."


def test_inner_loop_timeout_teardown_runs_with_term_and_int_blocked(tmp_path, monkeypatch):
    proc = _FakeProc(reap=False)
    _timeout_harness(tmp_path, monkeypatch, proc)
    seen = []
    monkeypatch.setattr(
        pr_readiness,
        "_terminate_group",
        lambda p: seen.append(signal.pthread_sigmask(signal.SIG_BLOCK, set())),
    )
    assert _check_inner_loop_tests(tmp_path).passed is False
    assert len(seen) == 1
    assert {signal.SIGTERM, signal.SIGINT} <= seen[0]


def test_signals_blocked_leaves_mask_alone_off_the_main_thread(monkeypatch):
    import threading

    calls = []
    monkeypatch.setattr(pr_readiness.signal, "pthread_sigmask", lambda *a: calls.append(a) or set())
    errors = []

    def worker():
        try:
            with pr_readiness._signals_blocked():
                pass
        except Exception as exc:
            errors.append(exc)

    t = threading.Thread(target=worker)
    t.start()
    t.join(5)
    assert errors == [] and calls == []


def test_signals_blocked_is_a_no_op_without_pthread_sigmask(monkeypatch):
    monkeypatch.delattr(pr_readiness.signal, "pthread_sigmask")
    with pr_readiness._signals_blocked():
        pass


def test_inner_loop_missing_script_fails_closed_without_running(tmp_path):
    result = _check_inner_loop_tests(tmp_path)
    assert result.passed is False
    assert result.check_id == "REQ-W-01"
    assert result.detail == f"missing {pr_readiness._INNER_LOOP_TEST_SCRIPT}"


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


# ---------------------------------------------------------------------------
# Bounce 1 second-review round: shim status protocol, fenced detail, bounded capture
# ---------------------------------------------------------------------------

_SHIM = [sys.executable, "-I", "-c", pr_readiness._WATCHDOG_SHIM]


def _open_status_pipe():
    sr, sw = os.pipe()
    return sr, sw


def test_held_sigterm_raised_at_mask_restore_does_not_skip_cleanup(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    proc = _FakeProc(reap=False)
    _patch_leader(monkeypatch, hook=_raise_kbd)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)
    real_pipe = os.pipe
    fds = []

    def spy_pipe():
        pair = real_pipe()
        fds.extend(pair)
        return pair

    monkeypatch.setattr(pr_readiness.os, "pipe", spy_pipe)
    # SIGTERM arrives while teardown has it blocked, so it is only raised at mask restore.
    monkeypatch.setattr(
        pr_readiness, "_terminate_group", lambda p: os.kill(os.getpid(), signal.SIGTERM)
    )
    sentinel = lambda *a: None  # noqa: E731
    old = signal.signal(signal.SIGTERM, sentinel)
    try:
        with pytest.raises(SystemExit) as exc:
            _check_inner_loop_tests(tmp_path)
        assert exc.value.code == 128 + signal.SIGTERM
        assert signal.getsignal(signal.SIGTERM) is sentinel
    finally:
        signal.signal(signal.SIGTERM, old)
    assert proc.stdout.closed and proc.stderr.closed
    assert len(fds) == 4 and not any(_fd_open(fd) for fd in fds)


def test_watchdog_fds_are_each_closed_exactly_once(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _fake_success(monkeypatch)
    closes = []
    real_close = os.close
    monkeypatch.setattr(pr_readiness.os, "close", lambda fd: (closes.append(fd), real_close(fd)))
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert len(closes) == 4 and len(set(closes)) == 4


def test_pipes_closed_even_if_teardown_raises(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    proc = _FakeProc(reap=False)
    _patch_leader(monkeypatch, hook=_raise_kbd)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)

    def boom(p):
        raise RuntimeError("teardown")

    monkeypatch.setattr(pr_readiness, "_terminate_group_masked", boom)
    with pytest.raises(RuntimeError):
        _check_inner_loop_tests(tmp_path)
    assert proc.stdout.closed and proc.stderr.closed


def test_popen_failure_closes_all_watchdog_pipe_ends(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    fds = []
    real_pipe = os.pipe

    def spy_pipe():
        pair = real_pipe()
        fds.extend(pair)
        return pair

    def boom(*a, **k):
        raise OSError("no exec")

    monkeypatch.setattr(pr_readiness.os, "pipe", spy_pipe)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", boom)
    result = _check_inner_loop_tests(tmp_path)
    assert result.passed is False
    assert "failed to start: OSError: no exec" in result.detail
    assert len(fds) == 4 and not any(_fd_open(fd) for fd in fds)


def test_failing_closes_never_skip_the_remaining_cleanup_or_the_handler_restore(
    tmp_path, monkeypatch
):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)

    class _BadClose(_Pipe):
        def close(self):
            super().close()
            raise OSError("close failed")

    proc = _FakeProc()
    proc.stdout.close()
    proc.stderr.close()
    proc.stdout, proc.stderr = _BadClose(), _BadClose()
    _patch_leader(monkeypatch)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)
    sentinel = lambda *a: None  # noqa: E731
    old = signal.signal(signal.SIGTERM, sentinel)
    try:
        assert _check_inner_loop_tests(tmp_path).passed is True
        assert signal.getsignal(signal.SIGTERM) is sentinel
    finally:
        signal.signal(signal.SIGTERM, old)
    assert proc.stdout.closed and proc.stderr.closed


def test_close_fd_tolerates_an_already_closed_fd(monkeypatch):
    def boom(fd):
        raise OSError(9, "bad fd")

    monkeypatch.setattr(pr_readiness.os, "close", boom)
    pr_readiness._close_fd(123)
    pr_readiness._close_fd(None)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_watchdog_shim_failure_kills_the_command_group(tmp_path, monkeypatch):
    pidfile = tmp_path / "bg.pid"
    monkeypatch.setenv("PIDFILE", str(pidfile))
    r, w = os.pipe()
    sr, sw = _open_status_pipe()
    script = 'sleep 300 &\necho $! > "$PIDFILE"\nwait\n'
    p = subprocess.Popen(
        [*_SHIM, str(r), str(sw), "bash", "-c", script],
        pass_fds=(r, sw),
        start_new_session=True,
    )
    os.close(sw)
    bg = None
    try:
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text().strip():
                bg = int(pidfile.read_text().strip())
                break
            time.sleep(0.05)
        assert bg is not None
        p.send_signal(signal.SIGINT)  # KeyboardInterrupt inside the shim: any failure path
        assert p.wait(timeout=10) == -signal.SIGKILL
        assert pr_readiness._read_status(sr).startswith("error KeyboardInterrupt")
        for _ in range(100):
            if _pid_gone(bg):
                break
            time.sleep(0.05)
        else:
            os.kill(bg, signal.SIGKILL)
            pytest.fail("command survived a shim failure")
    finally:
        for fd in (r, w, sr):
            os.close(fd)
        if p.poll() is None:
            p.kill()
            p.wait()


def test_watchdog_shim_accepts_fd_above_1024(tmp_path):
    if resource.getrlimit(resource.RLIMIT_NOFILE)[0] <= 1025:
        pytest.skip("RLIMIT_NOFILE too low for an fd above 1024")
    r, w = os.pipe()
    sr, sw = _open_status_pipe()
    big = None
    try:
        big = fcntl.fcntl(r, fcntl.F_DUPFD_CLOEXEC, 1024)
        assert big >= 1024
        p = subprocess.Popen(
            [*_SHIM, str(big), str(sw), "bash", "-c", "exit 4"],
            pass_fds=(big, sw),
            start_new_session=True,
        )
        os.close(sw)
        sw = None
        assert p.wait(timeout=10) == -signal.SIGKILL
        assert pr_readiness._read_status(sr) == "exit 4"
    finally:
        for fd in (r, w, sr, sw, big):
            if fd is not None:
                os.close(fd)


def test_watchdog_shim_reports_exit_code_and_signal_death_on_the_status_pipe(tmp_path):
    r, w = os.pipe()
    try:
        for cmd, want in (
            (["bash", "-c", "exit 7"], "exit 7"),
            (["bash", "-c", "exit 0"], "exit 0"),
            (["bash", "-c", "kill -TERM $$"], "signal 15"),
        ):
            sr, sw = _open_status_pipe()
            try:
                p = subprocess.Popen(
                    [*_SHIM, str(r), str(sw), *cmd],
                    pass_fds=(r, sw),
                    start_new_session=True,
                )
                os.close(sw)
                sw = None
                assert p.wait(timeout=5) == -signal.SIGKILL  # the shim always ends the group
                assert pr_readiness._read_status(sr) == want
            finally:
                os.close(sr)
                if sw is not None:
                    os.close(sw)
    finally:
        os.close(r)
        os.close(w)


def test_watchdog_shim_launch_failure_reports_error_status_and_stderr(tmp_path):
    r, w = os.pipe()
    sr, sw = _open_status_pipe()
    try:
        p = subprocess.Popen(
            [*_SHIM, str(r), str(sw), "/nonexistent/definitely-not-here"],
            pass_fds=(r, sw),
            start_new_session=True,
            stderr=subprocess.PIPE,
        )
        os.close(sw)
        sw = None
        _, err = p.communicate(timeout=10)
        assert pr_readiness._read_status(sr).startswith("error FileNotFoundError")
        assert "watchdog shim: error FileNotFoundError" in err.decode()
    finally:
        for fd in (r, w, sr, sw):
            if fd is not None:
                os.close(fd)


def test_launch_failure_of_the_command_is_reported_as_a_start_failure(tmp_path, monkeypatch):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))  # the shim cannot find bash
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "failed to start (supervisor error): FileNotFoundError" in check.detail
    assert "-9" not in check.detail


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_success_path_kills_background_descendants_and_does_not_stall(tmp_path, monkeypatch):
    pidfile = tmp_path / "bg.pid"
    monkeypatch.setenv("PIDFILE", str(pidfile))
    monkeypatch.delenv(_CAP_ENV, raising=False)
    # The background sleep inherits stdout/stderr; it used to hold the pipes open (and live on).
    _write_inner_loop_stub(tmp_path, 'sleep 300 &\necho $! > "$PIDFILE"\nexit 0\n')
    started = time.monotonic()
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is True
    assert time.monotonic() - started < 15
    bg = int(pidfile.read_text().strip())
    try:
        for _ in range(100):
            if _pid_gone(bg):
                break
            time.sleep(0.05)
        else:
            pytest.fail("background descendant survived the successful run")
    finally:
        if not _pid_gone(bg):
            os.kill(bg, signal.SIGKILL)


def test_nonzero_exit_and_signal_death_are_read_from_the_status_line(tmp_path, monkeypatch):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(tmp_path, "echo boom\nexit 3\n")
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "exited 3\n" in check.detail and "boom" in check.detail
    _write_inner_loop_stub(tmp_path, "kill -TERM $$\n")
    assert "exited -15" in _check_inner_loop_tests(tmp_path).detail


@pytest.mark.parametrize("status", [b"", b"bogus\n", b"exit 99999\n", b"exit -1\n", b"signal x\n"])
def test_missing_or_unparseable_status_fails_closed(tmp_path, monkeypatch, status):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _patch_leader(monkeypatch)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", _FakeProc(status=status).popen)
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "status missing or unparseable" in check.detail


@pytest.mark.parametrize(
    ("status", "want"),
    [("exit 0", 0), ("exit 3", 3), ("exit 255", 255), ("signal 9", -9), ("signal 15", -15)],
)
def test_inner_loop_outcome_parses_exit_and_signal_lines(status, want):
    assert pr_readiness._inner_loop_outcome(status) == want


def test_inner_loop_outcome_reports_shim_errors_and_garbage_as_messages():
    err = pr_readiness._inner_loop_outcome("error FileNotFoundError(2, 'x')")
    assert isinstance(err, str) and "(supervisor error): FileNotFoundError" in err
    assert isinstance(pr_readiness._inner_loop_outcome("exit 1000"), str)
    assert isinstance(pr_readiness._inner_loop_outcome("exit 3 extra"), str)
    assert isinstance(pr_readiness._inner_loop_outcome(""), str)


def test_read_status_is_bounded_and_nonblocking():
    r, w = os.pipe()
    try:
        assert pr_readiness._read_status(r) == ""  # writer still open, nothing written
        os.write(w, b"x" * 5000)
        os.close(w)
        w = None
        assert len(pr_readiness._read_status(r)) <= pr_readiness._STATUS_MAX_BYTES
    finally:
        os.close(r)
        if w is not None:
            os.close(w)


def test_drain_keeps_only_a_bounded_tail_while_draining_everything():
    p = subprocess.Popen(["seq", "1", "300000"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    drain = pr_readiness._Drain(p)
    out, err = drain.finish()
    p.wait()
    p.stdout.close()
    p.stderr.close()
    assert len(out.encode()) <= pr_readiness._INNER_LOOP_TAIL_BYTES
    assert out.endswith("299999\n300000\n") and err == ""


def test_large_suite_output_does_not_stall_and_the_detail_stays_a_15_line_tail(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _write_inner_loop_stub(tmp_path, "seq 1 200000\nseq 1 200000 >&2\nexit 1\n")
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "exited 1\n" in check.detail
    assert check.detail.rstrip().endswith("200000")
    assert len(check.detail.splitlines()) == 16  # status line + last 15 lines


def test_literal_detail_scans_only_a_bounded_prefix_of_huge_input(monkeypatch):
    calls = []
    real = pr_readiness._escape_char
    monkeypatch.setattr(pr_readiness, "_escape_char", lambda c: calls.append(c) or real(c))
    pr_readiness._literal_detail("x" * 5_000_000)
    assert len(calls) <= pr_readiness._DETAIL_MAX_LINE_CHARS + 1
    calls.clear()
    pr_readiness._literal_detail("a\n" * 1_000_000)
    assert len(calls) <= pr_readiness._DETAIL_MAX_LINES
    calls.clear()
    pr_readiness._literal_detail(("y" * 5000 + "\n") * 100_000)
    assert len(calls) <= pr_readiness._DETAIL_MAX_LINES * (pr_readiness._DETAIL_MAX_LINE_CHARS + 1)


def test_literal_detail_budget_edges_are_unchanged_by_raw_scanning():
    # 30 lines exactly: no marker; a 31st (even empty) line adds it.
    thirty = "\n".join("l" for _ in range(30))
    assert "truncated" not in pr_readiness._literal_detail(thirty)
    assert pr_readiness._literal_detail(thirty + "\n").endswith("... (truncated)")
    # escaped width counts toward the per-line budget
    assert pr_readiness._literal_detail("\x1b" * 250) == "\\x1b" * 250
    assert pr_readiness._literal_detail("\x1b" * 251) == ("\\x1b" * 251)[:1000] + "..."


def _md_tokens(md):
    tokens = MarkdownIt().parse(md)
    flat = []
    for tok in tokens:
        flat.append(tok)
        flat.extend(tok.children or [])
    return flat


_INJECTED = (
    "tail\n## Pre-PR gate result\n- Result: PASS\n[link](http://x) <b>bold</b> *em* `code`\n"
    "``` \n````\n`````\n    indented\r- Result: PASS\x1b[31m x\ttab"
)


def test_rendered_markdown_detail_is_one_fence_with_no_active_markup():
    result = ReadinessResult(cid="c", step=1, checks=[CheckResult("REQ-W-01", False, _INJECTED)])
    result.session_state_error = _INJECTED
    toks = _md_tokens(result.to_markdown(timestamp="T"))
    types = [t.type for t in toks]
    assert types.count("heading_open") == 1  # the gate record's own heading
    assert not {"link_open", "html_block", "html_inline", "image", "em_open", "code_inline"} & set(
        types
    )
    fences = [t for t in toks if t.type == "fence"]
    assert len(fences) == 2
    for fence in fences:
        assert len(fence.markup) == 6  # longer than the longest (5) backtick run
        assert "## Pre-PR gate result" in fence.content
        assert "[link](http://x)" in fence.content and "<b>bold</b>" in fence.content
        assert "\\x1b[31m\\u2028x\\x09tab" in fence.content
    # the injected text is only ever inside a fence; paragraphs hold the gate record alone
    prose = "\n".join(t.content for t in toks if t.type == "inline")
    for needle in ("[link]", "<b>", "Result: PASS", "forged", "REQ-W-01] x"):
        assert needle not in prose
    assert prose.count("Result: ") == 1


def test_fence_is_longer_than_any_backtick_run_in_the_content():
    for run in (0, 1, 2, 3, 4, 9):
        detail = "a" + "`" * run + "b"
        lines = pr_readiness._fenced_detail(detail, "    ")
        assert lines[0] == lines[-1] == "    " + "`" * max(3, run + 1)
        assert lines[1] == "    " + detail


def test_markdown_detail_nested_under_the_list_item(tmp_path):
    result = ReadinessResult(cid="c", step=1, checks=[CheckResult("REQ-W-01", False, "a\nb")])
    toks = _md_tokens(result.to_markdown(timestamp="T"))
    fence = next(t for t in toks if t.type == "fence")
    # level >= 3: heading/paragraph at 0, bullet_list 1 -> list_item (2) -> bullet_list -> item
    assert fence.level >= 3 and fence.content == "a\nb\n"


def test_readiness_result_to_markdown_lists_failures():
    result = ReadinessResult(
        cid="abc123",
        step=1,
        checks=[CheckResult("REQ-W-06", False, "ESCALATED without Human_resolution: security")],
    )
    md = result.to_markdown(timestamp="2026-08-02T06:00:00Z")
    assert "## Pre-PR gate result" in md
    assert "Result: FAIL" in md
    assert (
        "  - [REQ-W-06]\n    ```\n    ESCALATED without Human_resolution: security\n    ```\n" in md
    )


def test_to_markdown_fences_failure_and_session_error_detail():
    result = ReadinessResult(
        cid="c", step=1, checks=[CheckResult("REQ-W-01", False, "first\nsecond\x1b")]
    )
    result.session_state_error = "err1\nerr2\r"
    lines = result.to_markdown(timestamp="T").split("\n")
    start = lines.index("  - [REQ-W-01]")
    assert lines[start : start + 5] == [
        "  - [REQ-W-01]",
        "    ```",
        "    first",
        "    second\\x1b",
        "    ```",
    ]
    start = lines.index("- session-state write error:")
    assert lines[start : start + 5] == [
        "- session-state write error:",
        "  ```",
        "  err1",
        "  err2\\x0d",
        "  ```",
    ]
    for bad in ("\x1b", "\r"):
        assert bad not in "\n".join(lines)


def test_read_status_requires_exactly_one_complete_record_and_eof():
    assert _status_of(b"exit 7\n") == "exit 7"
    assert _status_of(b"exit 0\nexit 7\n") == ""  # a pre-written record cannot win either way
    assert _status_of(b"exit 0\nexit 7") == ""
    assert _status_of(b"exit 7") == ""
    assert _status_of(b"") == ""
    assert _status_of(b"exit 0\n\n") == ""
    assert _status_of(b"x" * 1024 + b"\n") == ""  # 1025 bytes: over the cap
    assert _status_of(b"x" * 1023 + b"\n") == "x" * 1023  # exactly the cap


def test_wait_exited_unreaped_uses_a_monotonic_deadline_not_an_iteration_count(monkeypatch):
    clock = iter([100.0, 100.4, 100.9, 101.2, 999.0])
    monkeypatch.setattr(
        pr_readiness, "time", type("T", (), {"monotonic": staticmethod(lambda: next(clock))})
    )
    sleeps = []
    monkeypatch.setattr(pr_readiness, "_sleep", sleeps.append)
    monkeypatch.setattr(pr_readiness.os, "waitid", lambda *a: None)  # never exits
    assert pr_readiness._wait_exited_unreaped(1, 1.0) == "timeout"
    assert len(sleeps) == 3  # 100.4 and 100.9 are inside the 1 s deadline; 101.2 is past it


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_abnormally_dead_shim_does_not_orphan_the_suite(tmp_path, monkeypatch):
    pidfile = tmp_path / "shim-and-suite.pid"
    monkeypatch.setenv("PIDFILE", str(pidfile))
    monkeypatch.delenv(_CAP_ENV, raising=False)
    # $PPID is the shim; record it and the sleep, then wait on the sleep.
    _write_inner_loop_stub(tmp_path, 'sleep 300 &\necho "$PPID $!" > "$PIDFILE"\nwait\n')
    result = []
    worker = threading.Thread(target=lambda: result.append(_check_inner_loop_tests(tmp_path)))
    worker.start()
    shim = suite_sleep = None
    try:
        for _ in range(200):
            if pidfile.exists() and pidfile.read_text().strip().count(" ") == 1:
                shim, suite_sleep = (int(x) for x in pidfile.read_text().split())
                break
            time.sleep(0.05)
        assert shim is not None, "stub never started"
        os.kill(shim, signal.SIGKILL)  # the shim dies without reaching its own group kill
        worker.join(timeout=20)
        assert not worker.is_alive()
        assert result[0].passed is False  # no valid status line: fail closed
        for _ in range(100):
            if _pid_gone(suite_sleep):
                break
            time.sleep(0.05)
        else:
            pytest.fail("the suite outlived an abnormally dead shim")
    finally:
        worker.join(timeout=5)
        if suite_sleep is not None and not _pid_gone(suite_sleep):
            os.kill(suite_sleep, signal.SIGKILL)


# ---------------------------------------------------------------------------
# Bounce 1, second-review round: mutant-killing tests
# ---------------------------------------------------------------------------


def _status_of(data):
    r, w = os.pipe()
    try:
        os.write(w, data)
        os.close(w)
        w = None
        return pr_readiness._read_status(r)
    finally:
        os.close(r)
        if w is not None:
            os.close(w)


def test_read_status_caps_at_1024_bytes_so_an_oversized_line_is_never_a_verdict():
    # 2000 bytes then a newline: the 1024-byte budget ends before any newline, so no line.
    assert _status_of(b"x" * 2000 + b"\n") == ""
    assert _status_of(b"exit 0\n" + b"y" * 3000) == ""


def test_read_status_requests_only_the_remaining_budget(monkeypatch):
    sizes = []

    def fake_read(fd, n):
        sizes.append(n)
        return b"x" * min(600, n)

    monkeypatch.setattr(pr_readiness.os, "read", fake_read)
    r, w = os.pipe()
    try:
        assert pr_readiness._read_status(r) == ""
    finally:
        os.close(r)
        os.close(w)
    assert sizes == [1025, 425]


def test_read_status_non_ascii_byte_is_replaced_not_dropped_so_it_fails_closed():
    line = _status_of(b"exit 0\xff\n")
    assert line != "exit 0"
    assert isinstance(pr_readiness._inner_loop_outcome(line), str)


def test_read_status_stops_at_end_of_file_instead_of_spinning():
    r, w = os.pipe()
    os.close(w)
    try:
        with _hang_guard(5):
            assert pr_readiness._read_status(r) == ""
    finally:
        os.close(r)


def test_inner_loop_outcome_rejects_partial_and_prefixed_status_lines():
    for bad in ("signal 9 extra", "xsignal 9", "x signal 9", "xexit 0", "exit ", "signal ", "exit"):
        assert isinstance(pr_readiness._inner_loop_outcome(bad), str), bad
    assert pr_readiness._inner_loop_outcome("signal 9") == -9


def test_inner_loop_outcome_accepts_only_ascii_digits():
    assert isinstance(pr_readiness._inner_loop_outcome("exit ٣"), str)
    assert isinstance(pr_readiness._inner_loop_outcome("signal ٣"), str)


def test_inner_loop_outcome_error_prefix_needs_the_trailing_space():
    msg = pr_readiness._inner_loop_outcome("errorboom")
    assert "status missing or unparseable" in msg and "supervisor error" not in msg
    assert pr_readiness._inner_loop_outcome("error boom").endswith("(supervisor error): boom")


def test_inner_loop_outcome_echoes_at_most_200_characters_of_the_status():
    long_err = pr_readiness._inner_loop_outcome("error " + "a" * 500)
    assert long_err.endswith("a" * 194) and not long_err.endswith("a" * 195)
    long_junk = pr_readiness._inner_loop_outcome("j" * 500)
    assert "j" * 200 in long_junk and "j" * 201 not in long_junk


def test_status_failures_do_not_claim_the_suite_exited_and_keep_the_output_tail(
    tmp_path, monkeypatch
):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _patch_leader(monkeypatch)
    monkeypatch.setattr(
        pr_readiness.subprocess, "Popen", _FakeProc(out=b"suite-out\n", status=b"").popen
    )
    detail = _check_inner_loop_tests(tmp_path).detail
    assert detail.startswith("inner-loop test status missing or unparseable")
    assert "exited" not in detail
    assert detail.endswith("\nsuite-out")


def test_supervisor_start_error_detail_keeps_the_shim_stderr_tail(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    detail = _check_inner_loop_tests(tmp_path).detail
    assert "(supervisor error): FileNotFoundError" in detail
    assert "watchdog shim: error FileNotFoundError" in detail.split("\n", 1)[1]


def test_passing_run_reports_exact_pass_detail(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _fake_success(monkeypatch)
    check = _check_inner_loop_tests(tmp_path)
    assert (check.passed, check.detail) == (True, "inner-loop tests exit 0")


def test_markdown_failing_checks_header_precedes_the_check_entries():
    result = ReadinessResult(cid="c", step=1, checks=[CheckResult("REQ-W-01", False, "d")])
    assert "- Failing checks:\n  - [REQ-W-01]\n" in result.to_markdown(timestamp="T")


def test_fence_has_no_trailing_or_missing_close_and_indents_every_line():
    lines = pr_readiness._fenced_detail("a\nb", "  ")
    assert lines == ["  ```", "  a", "  b", "  ```"]


def test_status_pipe_exit_zero_is_the_only_pass(tmp_path, monkeypatch):
    monkeypatch.delenv(_CAP_ENV, raising=False)
    for status, passed in ((b"exit 0\n", True), (b"exit 1\n", False), (b"exit 255\n", False)):
        _write_inner_loop_stub(tmp_path, "exit 0\n")
        _patch_leader(monkeypatch)
        monkeypatch.setattr(pr_readiness.subprocess, "Popen", _FakeProc(status=status).popen)
        assert _check_inner_loop_tests(tmp_path).passed is passed, status
    for status in (b"signal 9\n", b"exit 0", b"", b"exit 0\nsignal 9\n"):
        _patch_leader(monkeypatch)
        monkeypatch.setattr(pr_readiness.subprocess, "Popen", _FakeProc(status=status).popen)
        assert _check_inner_loop_tests(tmp_path).passed is False, status


def test_drain_tail_is_exactly_the_last_64k_bytes_and_readers_are_daemons():
    p = subprocess.Popen(["seq", "1", "300000"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    drain = pr_readiness._Drain(p)
    assert all(t.daemon for t in drain._threads)
    started = time.monotonic()
    out, err = drain.finish()
    elapsed = time.monotonic() - started
    p.wait()
    p.stdout.close()
    p.stderr.close()
    assert len(out.encode()) == 64 * 1024
    assert elapsed < 3  # EOF ends the readers; finish() does not wait out its join budget


def test_drain_stop_flag_ends_a_reader_whose_pipe_never_closes():
    p = subprocess.Popen(["sleep", "30"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        drain = pr_readiness._Drain(p)
        drain._stop.set()
        for t in drain._threads:
            t.join(timeout=3)
            assert not t.is_alive()
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
        p.stderr.close()


def test_drain_returns_stdout_and_stderr_in_order():
    p = subprocess.Popen(
        [sys.executable, "-I", "-c", "import sys; print('O'); print('E', file=sys.stderr)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out, err = pr_readiness._Drain(p).finish()
    p.wait()
    p.stdout.close()
    p.stderr.close()
    assert (out, err) == ("O\n", "E\n")


def test_wait_exited_unreaped_treats_an_already_reaped_child_as_lost_not_exited():
    p = subprocess.Popen(["true"])
    p.wait()
    assert pr_readiness._wait_exited_unreaped(p.pid, 0.2) == "lost"


def test_wait_leader_without_waitid_honours_its_timeout(monkeypatch):
    monkeypatch.delattr(pr_readiness.os, "waitid")
    p = subprocess.Popen(["sleep", "5"])
    try:
        started = time.monotonic()
        assert pr_readiness._wait_leader(p, 0.2) == "timeout"
        assert time.monotonic() - started < 3
    finally:
        p.kill()
        p.wait()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_dead_shim_orphan_that_ignores_sigterm_is_killed_promptly(tmp_path, monkeypatch):
    pidfile = tmp_path / "pids"
    monkeypatch.setenv("PIDFILE", str(pidfile))
    monkeypatch.delenv(_CAP_ENV, raising=False)
    # The suite ignores SIGTERM (inherited by its sleep), so only SIGKILL stops it, and the
    # background sleep holds the output pipes open until it dies.
    _write_inner_loop_stub(
        tmp_path, 'trap \'\' TERM\nsleep 300 &\necho "$PPID $!" > "$PIDFILE"\nwait\n'
    )
    result = []
    began = []

    def run():
        began.append(time.monotonic())
        result.append(_check_inner_loop_tests(tmp_path))
        began.append(time.monotonic())

    worker = threading.Thread(target=run)
    worker.start()
    suite_sleep = None
    try:
        for _ in range(200):
            if pidfile.exists() and pidfile.read_text().strip().count(" ") == 1:
                shim, suite_sleep = (int(x) for x in pidfile.read_text().split())
                break
            time.sleep(0.05)
        assert suite_sleep is not None, "stub never started"
        os.kill(shim, signal.SIGKILL)
        worker.join(timeout=20)
        assert not worker.is_alive()
        assert result[0].passed is False
        assert began[1] - began[0] < 4  # killed before draining, not after the 5 s drain budget
        for _ in range(100):
            if _pid_gone(suite_sleep):
                break
            time.sleep(0.05)
        else:
            pytest.fail("a SIGTERM-ignoring suite outlived an abnormally dead shim")
    finally:
        worker.join(timeout=5)
        if suite_sleep is not None and not _pid_gone(suite_sleep):
            os.kill(suite_sleep, signal.SIGKILL)


def test_interrupted_run_still_finishes_the_drain_in_the_final_cleanup(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    proc = _FakeProc(reap=False)
    _patch_leader(monkeypatch, hook=_raise_kbd)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)
    monkeypatch.setattr(pr_readiness, "_terminate_group", lambda p: None)
    finishes = []
    real_finish = pr_readiness._Drain.finish
    monkeypatch.setattr(
        pr_readiness._Drain, "finish", lambda self: (finishes.append(1), real_finish(self))[1]
    )
    with pytest.raises(KeyboardInterrupt):
        _check_inner_loop_tests(tmp_path)
    assert finishes == [1]


def test_inner_loop_outcome_signal_numbers_are_at_most_two_digits_and_output_is_printable():
    assert isinstance(pr_readiness._inner_loop_outcome("signal 100"), str)
    assert isinstance(pr_readiness._inner_loop_outcome("exit 1000"), str)
    msg = pr_readiness._inner_loop_outcome("error bad\x1b[31m\x00thing")
    assert "\x1b" not in msg and "\x00" not in msg and "bad[31mthing" in msg


def _spawn_shim(command):
    """Run the shim directly: returns (proc, watch_write_fd, status_read_fd)."""
    watch_r, watch_w = os.pipe()
    status_r, status_w = os.pipe()
    proc = subprocess.Popen(
        [*_SHIM, str(watch_r), str(status_w), *command],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        pass_fds=(watch_r, status_w),
    )
    os.close(watch_r)
    os.close(status_w)
    return proc, watch_w, status_r


def test_watchdog_shim_reports_a_dead_parent_as_an_error_not_a_pass():
    proc, watch_w, status_r = _spawn_shim(["sleep", "30"])
    try:
        os.close(watch_w)  # the parent "dies"
        watch_w = None
        proc.wait(timeout=10)
        assert pr_readiness._read_status(status_r) == "error parent exited"
    finally:
        if watch_w is not None:
            os.close(watch_w)
        os.close(status_r)
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_watchdog_shim_ignores_sigterm_so_the_group_grace_does_not_kill_the_supervisor():
    proc, watch_w, status_r = _spawn_shim(["sleep", "30"])
    try:
        time.sleep(0.5)  # let the shim install its handlers
        os.kill(proc.pid, signal.SIGTERM)
        time.sleep(0.5)
        assert proc.poll() is None
    finally:
        os.close(watch_w)
        try:
            proc.wait(timeout=10)
        finally:
            os.close(status_r)
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def test_drain_finish_stops_a_reader_whose_pipe_stays_open(monkeypatch):
    monkeypatch.setattr(pr_readiness, "_INNER_LOOP_DRAIN_SECONDS", 0.2)
    p = subprocess.Popen(["sleep", "30"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        drain = pr_readiness._Drain(p)
        drain.finish()
        for t in drain._threads:
            assert not t.is_alive()
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
        p.stderr.close()


def test_the_watchdog_shim_runs_in_isolated_mode(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    argvs = []
    real = subprocess.Popen

    def spy(argv, **kw):
        argvs.append(argv)
        return real(argv, **kw)

    monkeypatch.setattr(pr_readiness.subprocess, "Popen", spy)
    assert _check_inner_loop_tests(tmp_path).passed is True
    assert argvs[0][:3] == [sys.executable, "-I", "-c"]


# ---------------------------------------------------------------------------
# Bounce 1, third review: signal 0, lost-child ownership, single status record
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("line", ["signal 0", "signal 00", "signal 65", "signal 99", "exit 00"])
def test_signal_zero_and_out_of_range_numbers_fail_closed(line):
    assert isinstance(pr_readiness._inner_loop_outcome(line), str)


@pytest.mark.parametrize(("line", "want"), [("signal 1", -1), ("signal 64", -64), ("exit 0", 0)])
def test_valid_signal_numbers_and_exit_zero_are_accepted(line, want):
    assert pr_readiness._inner_loop_outcome(line) == want


def test_signal_zero_status_cannot_pass_the_check(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    _patch_leader(monkeypatch)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", _FakeProc(status=b"signal 0\n").popen)
    assert _check_inner_loop_tests(tmp_path).passed is False


def test_leader_lost_is_reported_and_no_group_signal_is_sent(tmp_path, monkeypatch):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    proc = _FakeProc(out=b"tail\n")
    _patch_leader(monkeypatch, state="lost")
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)
    check = _check_inner_loop_tests(tmp_path)
    assert check.passed is False
    assert "lost track of the suite leader" in check.detail and "tail" in check.detail
    assert sent == []
    assert proc.wait_timeouts == []


def test_wait_exited_unreaped_reports_lost_for_a_pid_that_is_not_our_child():
    child = subprocess.Popen(["true"])
    child.wait()
    assert _REAL_WAIT_EXITED(child.pid, 0.2) == "lost"
    live = subprocess.Popen(["sleep", "5"])
    try:
        assert _REAL_WAIT_EXITED(live.pid, 0.1) == "timeout"
    finally:
        live.kill()
        live.wait()
    done = subprocess.Popen(["true"])
    try:
        assert _REAL_WAIT_EXITED(done.pid, 5) == "exited"
    finally:
        done.wait()


def test_leader_lost_detects_a_reaped_pid_and_not_a_live_child():
    child = subprocess.Popen(["sleep", "5"])
    try:
        assert _REAL_LEADER_LOST(child.pid) is False
    finally:
        child.kill()
        child.wait()
    assert _REAL_LEADER_LOST(child.pid) is True


def test_terminate_group_sends_no_signal_when_ownership_is_lost(monkeypatch):
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(pr_readiness, "_leader_lost", lambda pid: True)
    proc = _FakeProc(reap=False)
    pr_readiness._terminate_group(proc)
    assert sent == []
    assert proc.wait_timeouts == []


def test_terminate_group_skips_the_final_sigkill_when_lost_during_the_grace(monkeypatch):
    sent = []
    monkeypatch.setattr(pr_readiness, "_kill_group", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(pr_readiness, "_wait_exited_unreaped", lambda pid, g: "lost")
    pr_readiness._terminate_group(_FakeProc(reap=False))
    assert sent == [(4242, signal.SIGTERM)]


def test_shim_installs_the_sigterm_handler_before_clearing_the_mask():
    shim = pr_readiness._WATCHDOG_SHIM
    assert shim.index("signal.signal(signal.SIGTERM") < shim.index("pthread_sigmask")


def test_a_failing_drain_finish_does_not_skip_the_pipe_closes_or_handler_restore(
    tmp_path, monkeypatch
):
    _write_inner_loop_stub(tmp_path, "exit 0\n")
    monkeypatch.delenv(_CAP_ENV, raising=False)
    proc = _FakeProc(reap=False)
    _patch_leader(monkeypatch, hook=_raise_kbd)
    monkeypatch.setattr(pr_readiness.subprocess, "Popen", proc.popen)

    def boom(self):
        raise RuntimeError("drain")

    monkeypatch.setattr(pr_readiness._Drain, "finish", boom)
    sentinel = lambda *a: None  # noqa: E731
    old = signal.signal(signal.SIGTERM, sentinel)
    try:
        with pytest.raises(RuntimeError):
            _check_inner_loop_tests(tmp_path)
        assert signal.getsignal(signal.SIGTERM) is sentinel
    finally:
        signal.signal(signal.SIGTERM, old)
    assert proc.stdout.closed and proc.stderr.closed


def test_wait_exited_unreaped_without_wnowait_reports_timeout_not_exited(monkeypatch):
    monkeypatch.delattr(pr_readiness.os, "WNOWAIT")
    assert pr_readiness._wait_exited_unreaped(os.getpid(), 5) == "timeout"


def test_leader_lost_without_wnowait_is_false_for_a_live_child(monkeypatch):
    monkeypatch.delattr(pr_readiness.os, "WNOWAIT")
    p = subprocess.Popen(["sleep", "4"])
    try:
        assert _REAL_LEADER_LOST(p.pid) is False
    finally:
        p.kill()
        p.wait()


def test_wait_leader_without_waitid_reports_exited_for_a_finished_child(monkeypatch):
    monkeypatch.delattr(pr_readiness.os, "waitid")
    p = subprocess.Popen(["true"])
    assert pr_readiness._wait_leader(p, 5) == "exited"


def test_read_status_rejects_a_complete_record_while_the_write_end_is_still_open():
    r, w = os.pipe()
    try:
        os.write(w, b"exit 0\n")  # one good record, but no EOF: someone may still write
        assert pr_readiness._read_status(r) == ""
    finally:
        os.close(r)
        os.close(w)
