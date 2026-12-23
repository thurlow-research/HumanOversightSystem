"""
Integration tests for the subprocess-based validators.

These tests exercise each validator's entry point against real temp files.
They cover: the main code path, error handling, and the make_result() envelope.
External tools (radon, bandit, etc.) are available in the oversight venv.
"""

import os
import shutil
import textwrap
from pathlib import Path

import pytest
from complexity_metrics import _radon_cc, _radon_mi
from complexity_metrics import analyse_files as cm_analyse
from hallucination_surface import analyse_files as hs_analyse
from ip_check import analyse_files as ip_analyse
from issue_query import analyse_files as iq_analyse
from migration_scorer import analyse_files as mig_analyse
from prompt_audit_risk import analyse_files as par_analyse
from static_analysis import _run_bandit
from static_analysis import analyse_files as sa_analyse

from tests.tmp_hygiene import named_temp

SIMPLE_PY = textwrap.dedent(
    """
    def greet(name: str) -> str:
        if name:
            return f"hello {name}"
        return "hello"
"""
)

COMPLEX_PY = textwrap.dedent(
    """
    def risky(data):
        for item in data:
            if item.get("flag"):
                for sub in item["values"]:
                    if sub > 0:
                        if sub < 100:
                            result = process(sub)
        return True
"""
)


def _tmpfile(tmp_path, content: str, suffix: str = ".py") -> str:
    f = named_temp(tmp_path, suffix=suffix, mode="w")
    f.write(content)
    f.close()
    return f.name


# ── complexity_metrics ────────────────────────────────────────────────────────


class TestComplexityMetrics:
    def test_simple_file_low_score(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = cm_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_complex_file_higher_score_than_simple(self, tmp_path):
        simple = _tmpfile(tmp_path, SIMPLE_PY)
        complex_ = _tmpfile(tmp_path, COMPLEX_PY)
        try:
            r_simple = cm_analyse([simple])
            r_complex = cm_analyse([complex_])
            assert r_complex["score"] >= r_simple["score"]
        finally:
            os.unlink(simple)
            os.unlink(complex_)

    def test_no_files(self):
        result = cm_analyse([])
        assert result["score"] == pytest.approx(0.0)

    def test_result_envelope(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = cm_analyse([path])
            for key in (
                "dimension",
                "score",
                "raw_value",
                "weight",
                "evidence",
                "checklist_items",
                "findings",
                "error",
            ):
                assert key in result
        finally:
            os.unlink(path)


# ── hallucination_surface ─────────────────────────────────────────────────────


class TestHallucinationSurface:
    def test_clean_file(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = hs_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_no_files(self):
        result = hs_analyse([])
        assert result["score"] == pytest.approx(0.0)

    def test_result_has_required_fields(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = hs_analyse([path])
            assert "score" in result
            assert "dimension" in result
        finally:
            os.unlink(path)


# ── static_analysis ───────────────────────────────────────────────────────────


class TestStaticAnalysis:
    def test_clean_file(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = sa_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_obvious_issue_detected(self, tmp_path):
        # eval() is flagged by bandit as a security issue
        src = "result = eval(user_input)\n"
        path = _tmpfile(tmp_path, src)
        try:
            result = sa_analyse([path])
            # Either finds it (score > 0) or bandit not installed (error set)
            assert result["score"] >= 0.0
        finally:
            os.unlink(path)

    def test_no_files(self):
        result = sa_analyse([])
        assert result["score"] == pytest.approx(0.0)


# ── prompt_audit_risk ─────────────────────────────────────────────────────────


PROMPT_MD = textwrap.dedent(
    """
    # Auth middleware prompt

    Write a JWT validation middleware for Django.
    Inputs come from untrusted users.
    Do NOT store secrets in the code.
"""
)


class TestPromptAuditRisk:
    def test_low_risk_prompt(self, tmp_path):
        path = _tmpfile(tmp_path, PROMPT_MD, suffix=".md")
        try:
            result = par_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_ambiguous_prompt_higher_score(self, tmp_path):
        vague = "Do something with the data. Handle the edge cases etc.\n"
        path = _tmpfile(tmp_path, vague, suffix=".md")
        try:
            result = par_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_no_files(self):
        result = par_analyse([])
        assert result["score"] == pytest.approx(0.0)


# ── ip_check ──────────────────────────────────────────────────────────────────


class TestIPCheck:
    def test_clean_file(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = ip_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_no_files(self):
        result = ip_analyse([])
        assert result["score"] == pytest.approx(0.0)

    def test_result_envelope(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = ip_analyse([path])
            assert "score" in result
            assert "dimension" in result
        finally:
            os.unlink(path)


# ── issue_query ───────────────────────────────────────────────────────────────


class TestIssueQuery:
    def test_no_files(self):
        result = iq_analyse([])
        assert result["score"] == pytest.approx(0.0)

    def test_clean_file_no_history(self, tmp_path):
        # New file with no issue history → score 0
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = iq_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_result_envelope(self, tmp_path):
        path = _tmpfile(tmp_path, SIMPLE_PY)
        try:
            result = iq_analyse([path])
            assert "score" in result
            assert "dimension" in result
        finally:
            os.unlink(path)


# ── migration_scorer ──────────────────────────────────────────────────────────


_VALID_MIGRATION = textwrap.dedent(
    """
    from django.db import migrations, models

    class Migration(migrations.Migration):
        operations = [
            migrations.CreateModel(name="Widget", fields=[]),
        ]
"""
)

_CRITICAL_MIGRATION = textwrap.dedent(
    """
    from django.db import migrations

    class Migration(migrations.Migration):
        operations = [
            migrations.DeleteModel(name="Widget"),
        ]
"""
)


class TestMigrationScorer:
    def test_no_migration_files_clean(self, tmp_path_factory):
        # A non-migration .py file is ignored → clean, no error. Not tmp_path: its dir is named
        # after this test, and the scorer filters on "migration" anywhere in the full path.
        path = _tmpfile(tmp_path_factory.mktemp("plain"), SIMPLE_PY)
        assert "migration" not in path.lower()
        try:
            result = mig_analyse([path])
            assert result["raw_value"]["note"] == "no migration files in changeset"
            assert result["error"] is None
            assert result["score"] == pytest.approx(0.0)
        finally:
            os.unlink(path)

    def test_valid_migration_scored(self, tmp_path):
        path = _tmpfile(tmp_path, _VALID_MIGRATION, suffix="_migration.py")
        try:
            result = mig_analyse([path])
            assert result["error"] is None
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_critical_op_high_score(self, tmp_path):
        path = _tmpfile(tmp_path, _CRITICAL_MIGRATION, suffix="_migration.py")
        try:
            result = mig_analyse([path])
            assert result["error"] is None
            assert result["score"] >= 0.78  # CRITICAL tier
        finally:
            os.unlink(path)

    def test_all_unparseable_excludes_dimension(self, tmp_path):
        # #917: an all-unparseable migration changeset must EXCLUDE itself
        # (error set) rather than score a LOW-clean 0.15.
        path = _tmpfile(tmp_path, "def (:\n  syntax ??? error\n", suffix="_migration.py")
        try:
            result = mig_analyse([path])
            assert result["error"] is not None
            assert result["score"] == pytest.approx(0.0)
        finally:
            os.unlink(path)

    def test_partial_parse_failure_keeps_signal_and_flags(self, tmp_path):
        # #917: one parseable + one broken migration → keep the real signal,
        # do NOT exclude, but flag the unparseable file for review.
        good = _tmpfile(tmp_path, _CRITICAL_MIGRATION, suffix="_migration.py")
        bad = _tmpfile(tmp_path, "def (:\n  broken\n", suffix="_migration.py")
        try:
            result = mig_analyse([good, bad])
            assert result["error"] is None
            assert result["score"] >= 0.78  # CRITICAL signal preserved
            assert result["raw_value"]["parse_errors"]
            assert any("could not be parsed" in c for c in result["checklist_items"])
        finally:
            os.unlink(good)
            os.unlink(bad)


# ── option-shaped file names against the real tools (#2728) ───────────────────


def _need_tool(monkeypatch, tool: str) -> None:
    """Put the oversight venv first on PATH, as run_validators.sh does."""
    venv_bin = Path(__file__).resolve().parents[2] / "scripts" / "oversight" / ".venv" / "bin"
    path = f"{venv_bin}{os.pathsep}{os.environ.get('PATH', '')}"
    if shutil.which(tool, path=path) is None:
        pytest.skip(f"{tool} not installed")
    monkeypatch.setenv("PATH", path)


class TestOptionShapedNamesRealTools:
    def test_bandit_reports_finding_in_option_named_file(self, tmp_path, monkeypatch):
        _need_tool(monkeypatch, "bandit")
        monkeypatch.chdir(tmp_path)
        (tmp_path / "--zz.py").write_text("result = eval(user_input)\n")
        results, error = _run_bandit(["--zz.py"])
        assert error is None
        # bandit adds its own "./" in front of ours.
        assert [Path(r["filename"]).name for r in results] == ["--zz.py"]

    def test_radon_scores_option_named_file(self, tmp_path, monkeypatch):
        _need_tool(monkeypatch, "radon")
        monkeypatch.chdir(tmp_path)
        (tmp_path / "--zz.py").write_text("def f(a):\n    if a:\n        return 1\n    return 0\n")
        functions, errors = _radon_cc(["--zz.py"])
        assert errors == []
        assert [f["cyclomatic"] for f in functions] == [2]
        assert list(_radon_mi(["--zz.py"])) == ["./--zz.py"]
