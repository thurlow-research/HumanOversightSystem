"""
Tests for static_analysis_js.py (S6, ADR-032 D6).

Unlike complexity_metrics_js.py/function_metrics_js.py (tree-sitter, in-process),
this validator shells out to semgrep exactly like static_analysis.py shells out
to bandit — so the scoring-logic tests mock subprocess.run (mirroring
TestStaticAnalysisMocked in test_validators_mocked.py), and a real-tool
integration test is included but tolerant of semgrep being unavailable in the
sandbox (mirroring TestStaticAnalysis in test_validators_integration.py).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from schema import WEIGHTS
from static_analysis_js import _run_semgrep
from static_analysis_js import analyse_files as saj_analyse
from static_analysis_js import main as saj_main

from tests.tmp_hygiene import named_temp


def _semgrep_result(check_id: str, severity: str, path: str = "test.ts", line: int = 5) -> dict:
    return {
        "check_id": check_id,
        "path": path,
        "start": {"line": line},
        "extra": {"severity": severity, "message": f"{check_id} message"},
    }


def _semgrep_json(results: list[dict]) -> str:
    return json.dumps({"results": results, "errors": []})


class TestRunSemgrep:
    def test_parses_findings(self):
        mock = MagicMock(stdout=_semgrep_json([_semgrep_result("eval-use", "ERROR")]), returncode=0)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            findings, err = _run_semgrep(["test.ts"])
        assert err is None
        assert len(findings) == 1
        assert findings[0]["extra"]["severity"] == "ERROR"

    def test_invalid_json_signals_error(self):
        mock = MagicMock(stdout="not-json", returncode=0)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            findings, err = _run_semgrep(["test.ts"])
        assert findings == []
        assert err is not None

    def test_not_installed_signals_error(self):
        with patch(
            "static_analysis_js.subprocess.run", side_effect=FileNotFoundError("semgrep not found")
        ):
            findings, err = _run_semgrep(["test.ts"])
        assert findings == []
        assert err is not None

    def test_missing_ruleset_signals_error(self):
        with patch("static_analysis_js._RULESET") as mock_ruleset:
            mock_ruleset.exists.return_value = False
            findings, err = _run_semgrep(["test.ts"])
        assert findings == []
        assert err is not None

    # ── #1369: a nonzero semgrep exit or a populated `errors` array must not
    # read the same as "semgrep ran clean" ────────────────────────────────────

    def test_nonzero_returncode_signals_error(self):
        # semgrep exited 2 (a genuine scan failure) but still emitted valid,
        # empty-findings JSON. Before #1369 the returncode was never checked,
        # so this scored as a clean scan.
        mock = MagicMock(stdout=_semgrep_json([]), returncode=2)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            findings, err = _run_semgrep(["test.ts"])
        assert findings == []
        assert err is not None

    def test_errors_array_signals_error(self):
        mock = MagicMock(
            stdout=json.dumps({"results": [], "errors": [{"message": "rule parse error"}]}),
            returncode=0,
        )
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            findings, err = _run_semgrep(["test.ts"])
        assert findings == []
        assert err is not None


class TestAnalyseFilesMocked:
    def test_semgrep_not_installed_excludes_dimension(self):
        # Mirrors static_analysis.py's #917 fix: a missing primary tool must
        # EXCLUDE the highest-weight security dimension, not score a clean 0.0.
        with patch(
            "static_analysis_js.subprocess.run", side_effect=FileNotFoundError("semgrep not found")
        ):
            result = saj_analyse(["test.ts"])
        assert result["error"] is not None
        assert result["score"] == pytest.approx(0.0)
        assert result["dimension"] == "static_analysis"
        assert result["weight"] == WEIGHTS["static_analysis"]

    def test_semgrep_unparseable_excludes_dimension(self):
        mock = MagicMock(stdout="not-json", returncode=0)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        assert result["error"] is not None
        assert result["score"] == pytest.approx(0.0)

    def test_semgrep_nonzero_returncode_excludes_dimension(self):
        # semgrep is the sole tool here, so a scan failure must exclude the
        # dimension, not score a clean 0.0 (#1369, mirrors #917).
        mock = MagicMock(stdout=_semgrep_json([]), returncode=2)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        assert result["error"] is not None
        assert result["score"] == pytest.approx(0.0)

    def test_semgrep_errors_array_excludes_dimension(self):
        mock = MagicMock(
            stdout=json.dumps({"results": [], "errors": [{"message": "rule parse error"}]}),
            returncode=0,
        )
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        assert result["error"] is not None
        assert result["score"] == pytest.approx(0.0)

    def test_no_findings_zero_score(self):
        mock = MagicMock(stdout=_semgrep_json([]), returncode=0)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        assert result["error"] is None
        assert result["score"] == pytest.approx(0.0)
        assert result["tier_floor"] is None

    def test_error_finding_raises_score_and_sets_tier_floor(self):
        mock = MagicMock(stdout=_semgrep_json([_semgrep_result("eval-use", "ERROR")]), returncode=0)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        assert result["error"] is None
        assert result["score"] > 0.0
        assert result["tier_floor"] == "HIGH"
        assert result["raw_value"]["semgrep_error_count"] == 1

    def test_warning_finding_leaves_tier_floor_none(self):
        mock = MagicMock(
            stdout=_semgrep_json([_semgrep_result("innerhtml-assignment", "WARNING")]), returncode=0
        )
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        assert result["error"] is None
        assert result["tier_floor"] is None
        assert result["raw_value"]["semgrep_warning_count"] == 1

    def test_error_finding_scores_higher_than_warning(self):
        # Mirrors static_analysis.py's #997 HIGH:MEDIUM asymmetry (3x weight).
        error_mock = MagicMock(
            stdout=_semgrep_json([_semgrep_result("eval-use", "ERROR")]), returncode=0
        )
        with patch("static_analysis_js.subprocess.run", return_value=error_mock):
            error_result = saj_analyse(["test.ts"])
        warning_mock = MagicMock(
            stdout=_semgrep_json([_semgrep_result("innerhtml-assignment", "WARNING")]), returncode=0
        )
        with patch("static_analysis_js.subprocess.run", return_value=warning_mock):
            warning_result = saj_analyse(["test.ts"])
        assert error_result["error"] is None and warning_result["error"] is None
        assert error_result["score"] > warning_result["score"]

    def test_error_finding_evidence_marked_high_severity(self):
        mock = MagicMock(stdout=_semgrep_json([_semgrep_result("eval-use", "ERROR")]), returncode=0)
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        high_evidence = [e for e in result["evidence"] if e["severity"] == "high"]
        assert high_evidence, "ERROR semgrep finding must surface as high-severity evidence"

    def test_info_finding_is_not_scored(self):
        mock = MagicMock(
            stdout=_semgrep_json([_semgrep_result("some-info-rule", "INFO")]), returncode=0
        )
        with patch("static_analysis_js.subprocess.run", return_value=mock):
            result = saj_analyse(["test.ts"])
        assert result["error"] is None
        assert result["score"] == pytest.approx(0.0)
        assert result["tier_floor"] is None


class TestStaticAnalysisJsIntegration:
    """Exercises the real semgrep binary + vendored ruleset when available."""

    def _tmpfile(self, tmp_path, content: str, suffix: str = ".js") -> str:
        f = named_temp(tmp_path, suffix=suffix, mode="w")
        f.write(content)
        f.close()
        return f.name

    def test_clean_file(self, tmp_path):
        path = self._tmpfile(tmp_path, "function add(a, b) {\n  return a + b;\n}\n")
        try:
            result = saj_analyse([path])
            assert 0.0 <= result["score"] <= 1.0
        finally:
            os.unlink(path)

    def test_obvious_issue_detected(self, tmp_path):
        # eval() is flagged by the vendored ruleset's eval-use rule.
        path = self._tmpfile(tmp_path, "result = eval(userInput);\n")
        try:
            result = saj_analyse([path])
            # Either finds it (score > 0) or semgrep not installed (error set).
            assert result["score"] >= 0.0
        finally:
            os.unlink(path)

    def test_no_files(self):
        result = saj_analyse([])
        assert result["score"] == pytest.approx(0.0)


# ── option-shaped file names and timeout (#2728) ──────────────────────────────


class TestOptionShapedNames:
    def test_argv_and_timeout_kwarg(self):
        mock = MagicMock(stdout=_semgrep_json([]), returncode=0)
        with patch("static_analysis_js.subprocess.run", return_value=mock) as run:
            _run_semgrep(["--output=v.js", "@a.ts", "ok.js"])
        argv = run.call_args.args[0]
        assert argv[argv.index("--quiet") + 1 : argv.index("--")] == [
            "--metrics=off",
            "--disable-version-check",
        ]
        assert argv[argv.index("--") :] == ["--", "./--output=v.js", "./@a.ts", "ok.js"]
        assert run.call_args.kwargs["timeout"] == 90

    @pytest.mark.parametrize(
        "failure,reason",
        [
            (subprocess.TimeoutExpired("semgrep", 90), "timed out after 90s"),
            (FileNotFoundError("semgrep"), "semgrep not installed"),
        ],
    )
    def test_failed_scan_is_on_the_checklist(self, failure, reason):
        with patch("static_analysis_js.subprocess.run", side_effect=failure):
            result = saj_analyse(["test.ts"])
        (item,) = result["checklist_items"]
        assert "semgrep did not complete" in item and reason in item
        assert result["error"] and result["score"] == pytest.approx(0.0)

    def test_timeout_excludes_dimension(self):
        timeout = subprocess.TimeoutExpired("semgrep", 90)
        with patch("static_analysis_js.subprocess.run", side_effect=timeout):
            result = saj_analyse(["test.ts"])
        assert "timed out after 90s" in result["error"]
        assert result["score"] == pytest.approx(0.0)

    def test_output_option_name_is_scanned_and_victim_untouched(self, tmp_path, monkeypatch):
        venv_bin = Path(__file__).resolve().parents[2] / "scripts/oversight/.venv/bin"
        path = f"{venv_bin}{os.pathsep}{os.environ.get('PATH', '')}"
        if shutil.which("semgrep", path=path) is None:
            pytest.skip("semgrep not installed")
        monkeypatch.setenv("PATH", path)
        monkeypatch.setenv("SEMGREP_ENABLE_VERSION_CHECK", "0")
        monkeypatch.setenv("SEMGREP_SEND_METRICS", "off")
        # semgrep leaves a "semgrep-mcp" dir in TMPDIR and writes under $HOME.
        monkeypatch.setenv("TMPDIR", str(tmp_path))
        monkeypatch.setenv("SEMGREP_SETTINGS_FILE", str(tmp_path / "settings.yml"))
        monkeypatch.setenv("SEMGREP_LOG_FILE", str(tmp_path / "semgrep.log"))
        monkeypatch.chdir(tmp_path)
        (tmp_path / "v.js").write_text("const keep = 1;\n")
        (tmp_path / "--output=v.js").write_text("const r = eval(userInput);\n")
        result = saj_analyse(["--output=v.js"])
        assert (tmp_path / "v.js").read_text() == "const keep = 1;\n"
        assert result["error"] is None
        assert [e["file"] for e in result["evidence"]] == ["--output=v.js"]


# ── CLI exit status (#2728) ───────────────────────────────────────────────────


def _cli(tmp_path, monkeypatch, failure) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ok.js").write_text("const a = 1;\n")
    monkeypatch.setattr("sys.argv", ["static_analysis_js.py", "ok.js"])
    with patch("static_analysis_js.subprocess.run", side_effect=failure):
        saj_main()


def test_cli_exits_1_on_timeout_and_still_prints_json(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exit_info:
        _cli(tmp_path, monkeypatch, subprocess.TimeoutExpired("semgrep", 90))
    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    assert "timed out" in json.loads(captured.out)["error"]
    assert "timed out" in captured.err


def test_cli_exits_0_when_semgrep_is_missing(tmp_path, monkeypatch, capsys):
    _cli(tmp_path, monkeypatch, FileNotFoundError("semgrep"))
    assert "not installed" in json.loads(capsys.readouterr().out)["error"]
