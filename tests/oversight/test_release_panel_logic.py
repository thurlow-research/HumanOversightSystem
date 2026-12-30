"""Tests for scripts/oversight/release_panel_logic.py — range derivation,
exclusions, and the AD-4 verdict contract for the release panel (ADR-1340;
docs/v0.7.0/TECHNICAL-DESIGN-1340-release-panel.md §1, §5.1-5.3).

Git is faked by monkeypatching `release_panel_logic.run_git` (TD §1.2) for
every test in this file except the two CLI-boundary checks in T-E11, which
spawn the module as a real subprocess against a throwaway local git repo
(no network, no dependency on this clone's own tags/history) purely to pin
the "uncaught FileNotFoundError -> interpreter exit 1" CLI contract TD §1.5
describes. No test in this file requires a real tag, a real network, or a
vendor CLI.

Coverage (TD §5 IDs):
  T-R1..T-R10  — derive_range: the four AD-2 states + precedence + two-dot +
                 no-HEAD~1-fallback invariants.
  T-E1..T-E12  — exclusions parsing/matching, sha256, files_digest, the
                 fatal-on-missing-file contract, and the shared-glob-matcher
                 delegation (no second glob engine, D41).
  T-C1..T-C11  — compose_verdict + render_comment_body (AC 6 / AD-4 / AC 2).
  T-S1..T-S10  — extract_verdicts + select_verdict (AD-7 §2-3), including the
                 TD-VF-5 spoof-closure case (T-S3) and the SHA-shadowing case
                 (T-S6/T-S7).
  T-V1..T-V18  — verify_verdict: one test per AD-7 check failing in isolation,
                 typing strictness, completeness, and the forgery-cost case.

Not covered here (TD §5.5): PR-mode behaviour of run_panel.sh cannot be
regression-tested — the panel core has never executed in this repository, so
there is no baseline to pin. See tests/oversight/test_release_panel_shell.py
for the shell-level smoke tests (TD §5.4).
"""

from __future__ import annotations

import copy
import dataclasses
import errno
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_MOD_PATH = _REPO_ROOT / "scripts" / "oversight" / "release_panel_logic.py"
_spec = importlib.util.spec_from_file_location("release_panel_logic", _MOD_PATH)
assert _spec is not None and _spec.loader is not None
rpl = importlib.util.module_from_spec(_spec)
# @dataclass introspects sys.modules[cls.__module__] — register before exec_module.
sys.modules["release_panel_logic"] = rpl
_spec.loader.exec_module(rpl)

_REAL_EXCLUSIONS = str(_REPO_ROOT / "scripts" / "oversight" / "release_panel_exclusions.txt")
_GLOBS = rpl.load_exclusions(_REAL_EXCLUSIONS)

_A40 = "a" * 40
_B40 = "b" * 40


# --------------------------------------------------------------------------- #
# Shared git-faking harness (TD §1.2 — every test monkeypatches run_git)      #
# --------------------------------------------------------------------------- #
_NAME_DIFF = ["diff", "-z", "--name-only", "--no-renames", "--ignore-submodules=none"]
_NAME_DIFF.append("--no-relative")


def _fake_run_git(
    *, shallow=False, describe=(1, "", "not a git repository"), rev_parse=None, diff=None
):
    """Build a fake `run_git` dispatching on the exact argv shape each thin
    wrapper (`is_shallow`/`latest_tag`/`rev_parse`/`changed_files`) emits, and
    recording every call for the no-HEAD~1 / two-dot assertions."""
    rev_parse = rev_parse or {}
    diff = diff or {}
    calls: list[list[str]] = []

    def fake(args, *, cwd="."):
        calls.append(list(args))
        if args == ["rev-parse", "--is-shallow-repository"]:
            return (0, "true", "") if shallow else (0, "false", "")
        if args == ["describe", "--tags", "--abbrev=0"]:
            return describe
        if len(args) == 4 and args[:3] == ["rev-parse", "--verify", "--quiet"]:
            rev = args[3]
            return rev_parse.get(rev, (1, "", "unknown revision"))
        if args[:6] == _NAME_DIFF and args[8:] == ["--"]:
            base, head = args[6], args[7]
            return diff.get((base, head), (0, "", ""))
        raise AssertionError(f"unexpected git call in fake: {args}")

    fake.calls = calls
    return fake


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _make_tagged_repo(root: Path) -> None:
    """A minimal, throwaway, local (no network) git repo with one tag and one
    commit past it — used only by the CLI-boundary test T-E11."""
    _git("init", "-q", cwd=root)
    _git("config", "user.email", "test@example.com", cwd=root)
    _git("config", "user.name", "Test", cwd=root)
    (root / "a.py").write_text("x = 1\n")
    _git("add", "a.py", cwd=root)
    _git("commit", "-q", "-m", "base", cwd=root)
    _git("tag", "v0.1.0", cwd=root)
    (root / "b.py").write_text("y = 2\n")
    _git("add", "b.py", cwd=root)
    _git("commit", "-q", "-m", "head", cwd=root)


# --------------------------------------------------------------------------- #
# 5.1 — Range derivation: the four AD-2 states (AC 1)                        #
# --------------------------------------------------------------------------- #
def test_tr1_shallow_refuses_before_tag_lookup(monkeypatch):
    fake = _fake_run_git(shallow=True)
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path="unused.txt")
    assert rr.state == "SHALLOW"
    assert "shallow clone" in rr.reason
    assert rr.remediation == "git fetch --unshallow --tags"
    assert not any(
        c[:1] == ["describe"] for c in fake.calls
    ), "latest_tag must never be called once SHALLOW is determined"


def test_tr2_describe_nonzero_is_no_tag(monkeypatch):
    fake = _fake_run_git(shallow=False, describe=(1, "", "fatal: no tags"))
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path="unused.txt")
    assert rr.state == "NO_TAG"


def test_tr3_describe_zero_but_empty_stdout_is_no_tag(monkeypatch):
    fake = _fake_run_git(shallow=False, describe=(0, "", ""))
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path="unused.txt")
    assert rr.state == "NO_TAG"  # empty stdout != found, even on exit 0


def test_tr4_base_sha_unresolvable_maps_onto_no_tag_not_a_fifth_state(monkeypatch):
    fake = _fake_run_git(
        shallow=False,
        describe=(0, "v1.0.0", ""),
        rev_parse={"v1.0.0^{commit}": (1, "", "bad revision 'v1.0.0^{commit}'")},
    )
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path="unused.txt")
    assert rr.state == "NO_TAG"
    assert rr.reason == "range-derivation-failed: base sha unresolvable"


def test_tr5_diff_lists_only_excluded_paths_is_no_content(tmp_path, monkeypatch):
    excl = tmp_path / "excl.txt"
    excl.write_text("docs/**\n")
    fake = _fake_run_git(
        shallow=False,
        describe=(0, "v1.0.0", ""),
        rev_parse={"v1.0.0^{commit}": (0, _A40, ""), "HEAD": (0, _B40, "")},
        diff={(_A40, _B40): (0, "docs/readme.md\0docs/x.md\0", "")},
    )
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path=str(excl))
    assert rr.state == "NO_CONTENT"
    assert rr.files_in_range == 2
    assert rr.reviewed == ()


def test_tr6_empty_diff_is_no_content(tmp_path, monkeypatch):
    excl = tmp_path / "excl.txt"
    excl.write_text("docs/**\n")
    fake = _fake_run_git(
        shallow=False,
        describe=(0, "v1.0.0", ""),
        rev_parse={"v1.0.0^{commit}": (0, _A40, ""), "HEAD": (0, _B40, "")},
        diff={(_A40, _B40): (0, "", "")},
    )
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path=str(excl))
    assert rr.state == "NO_CONTENT"
    assert rr.files_in_range == 0


def test_tr7_happy_path_mixed_included_and_excluded(tmp_path, monkeypatch):
    excl = tmp_path / "excl.txt"
    excl.write_text("docs/**\n")
    fake = _fake_run_git(
        shallow=False,
        describe=(0, "v1.0.0", ""),
        rev_parse={"v1.0.0^{commit}": (0, _A40, ""), "HEAD": (0, _B40, "")},
        diff={(_A40, _B40): (0, "src/b.py\0docs/x.md\0src/a.py\0", "")},
    )
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path=str(excl))
    assert rr.state == "OK"
    assert rr.reviewed == ("src/a.py", "src/b.py")  # sorted
    assert rr.excluded == ("docs/x.md",)
    assert rr.files_in_range == len(rr.reviewed) + len(rr.excluded)


def test_tr8_no_head_tilde_fallback_anywhere(tmp_path, monkeypatch):
    excl = tmp_path / "excl.txt"
    excl.write_text("docs/**\n")
    scenarios = [
        _fake_run_git(shallow=True),
        _fake_run_git(shallow=False, describe=(1, "", "")),
        _fake_run_git(shallow=False, describe=(0, "", "")),
        _fake_run_git(
            shallow=False,
            describe=(0, "v1.0.0", ""),
            rev_parse={"v1.0.0^{commit}": (1, "", "")},
        ),
        _fake_run_git(
            shallow=False,
            describe=(0, "v1.0.0", ""),
            rev_parse={"v1.0.0^{commit}": (0, _A40, ""), "HEAD": (0, _B40, "")},
            diff={(_A40, _B40): (0, "docs/x.md", "")},
        ),
        _fake_run_git(
            shallow=False,
            describe=(0, "v1.0.0", ""),
            rev_parse={"v1.0.0^{commit}": (0, _A40, ""), "HEAD": (0, _B40, "")},
            diff={(_A40, _B40): (0, "src/a.py", "")},
        ),
    ]
    for fake in scenarios:
        monkeypatch.setattr(rpl, "run_git", fake)
        rpl.derive_range(cwd=".", exclusions_path=str(excl))
        assert not any("HEAD~1" in call for call in fake.calls), fake.calls


def test_tr9_changed_files_uses_two_dot_never_three_dot(tmp_path, monkeypatch):
    excl = tmp_path / "excl.txt"
    excl.write_text("docs/**\n")
    fake = _fake_run_git(
        shallow=False,
        describe=(0, "v1.0.0", ""),
        rev_parse={"v1.0.0^{commit}": (0, _A40, ""), "HEAD": (0, _B40, "")},
        diff={(_A40, _B40): (0, "src/a.py", "")},
    )
    monkeypatch.setattr(rpl, "run_git", fake)
    rpl.derive_range(cwd=".", exclusions_path=str(excl))
    diff_calls = [c for c in fake.calls if c and c[0] == "diff"]
    assert diff_calls == [[*_NAME_DIFF, _A40, _B40, "--"]]
    assert not any(f"{_A40}...{_B40}" in " ".join(c) for c in fake.calls)


def test_tr10_shallow_precedes_no_tag(monkeypatch):
    fake = _fake_run_git(shallow=True, describe=(1, "", "no tags"))
    monkeypatch.setattr(rpl, "run_git", fake)
    rr = rpl.derive_range(cwd=".", exclusions_path="unused.txt")
    assert rr.state == "SHALLOW"  # precedence, not NO_TAG


# --------------------------------------------------------------------------- #
# 5.2 — Exclusions and digests (AD-3, AC 8)                                  #
# --------------------------------------------------------------------------- #
def test_te1_shipped_file_parses_to_exactly_ad3_seven_globs():
    globs = rpl.load_exclusions(_REAL_EXCLUSIONS)
    assert globs == [
        "SCRIPTS-INDEX.md",
        ".github/CODEOWNERS",
        ".hos-manifest",
        "scripts/framework/validation-stamps/**",
        "audit/log/**",
        "audit/oversight-log.jsonl",
        "docs/releases/**",
    ]


def test_te2_audit_log_json_excluded():
    reviewed, excluded = rpl.apply_exclusions(["audit/log/2026/09/x.json"], _GLOBS)
    assert excluded == ["audit/log/2026/09/x.json"]
    assert reviewed == []


def test_te3_audit_report_md_is_reviewed_not_excluded():
    reviewed, excluded = rpl.apply_exclusions(["audit/report.md"], _GLOBS)
    assert reviewed == ["audit/report.md"]
    assert excluded == []


def test_te4_governance_surfaces_deliberately_not_excluded():
    files = [
        "docs/ADR-x.md",
        "contract/OVERSIGHT-CONTRACT.md",
        ".claude/agents/worker.md",
        "packs/django/coder.md",
    ]
    reviewed, excluded = rpl.apply_exclusions(files, _GLOBS)
    assert sorted(reviewed) == sorted(files)
    assert excluded == []


def test_te5_double_star_crosses_path_separators():
    reviewed, excluded = rpl.apply_exclusions(
        ["scripts/framework/validation-stamps/a/b.json"], _GLOBS
    )
    assert excluded == ["scripts/framework/validation-stamps/a/b.json"]
    assert reviewed == []


def test_te6_generated_and_archival_paths_excluded():
    files = [
        "SCRIPTS-INDEX.md",
        ".github/CODEOWNERS",
        ".hos-manifest",
        "docs/releases/v0.6.0.md",
    ]
    reviewed, excluded = rpl.apply_exclusions(files, _GLOBS)
    assert reviewed == []
    assert sorted(excluded) == sorted(files)


def test_te7_exclusions_sha256_is_raw_bytes_and_comment_sensitive(tmp_path):
    p1 = tmp_path / "a.txt"
    p1.write_text("# comment one\nfoo/**\n")
    p2 = tmp_path / "b.txt"
    p2.write_text("# comment 1ne\nfoo/**\n")  # one char different, still a comment
    h1 = rpl.exclusions_sha256(str(p1))
    h2 = rpl.exclusions_sha256(str(p2))
    assert h1 == hashlib.sha256(p1.read_bytes()).hexdigest()
    assert h1 != h2


def test_te8_files_digest_empty_list_is_empty_string_digest():
    digest = rpl.files_digest([])
    assert digest == hashlib.sha256(b"").hexdigest()
    assert digest.startswith("e3b0c442")


def test_te9_files_digest_is_order_independent():
    assert rpl.files_digest(["b", "a"]) == rpl.files_digest(["a", "b"])


def test_te10_files_digest_formula_trailing_newline_every_entry():
    assert rpl.files_digest(["a", "b"]) == hashlib.sha256(b"a\nb\n").hexdigest()


def test_te11_missing_exclusions_file_raises_never_empty_list():
    with pytest.raises(FileNotFoundError):
        rpl.load_exclusions("/nonexistent/path/does-not-exist.txt")


def test_te11_cli_derive_range_exits_1_on_missing_exclusions(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_tagged_repo(repo)
    result = subprocess.run(
        [
            sys.executable,
            str(_MOD_PATH),
            "derive-range",
            "--cwd",
            str(repo),
            "--exclusions",
            str(tmp_path / "missing-exclusions.txt"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1, result.stderr
    assert "FileNotFoundError" in result.stderr


def test_te12_apply_exclusions_delegates_to_shared_glob_matcher(monkeypatch):
    real_glob_to_regex = rpl.glob_to_regex
    calls = []

    def spy(glob):
        calls.append(glob)
        return real_glob_to_regex(glob)

    monkeypatch.setattr(rpl, "glob_to_regex", spy)
    rpl.apply_exclusions(["a.py", "docs/x.md"], ["*.py", "docs/**"])
    assert calls == ["*.py", "docs/**"]


# --------------------------------------------------------------------------- #
# 5.3 — Verdict compose / render (AC 6, AC 2, AD-4)                          #
# --------------------------------------------------------------------------- #
@pytest.fixture
def excl_file(tmp_path):
    p = tmp_path / "excl.txt"
    p.write_text("# comment\ngenerated/**\nCHANGELOG.md\n")
    return str(p)


def _range_ok(reviewed, excluded=(), base_ref="v1.0.0", base_sha=None, head_sha=None):
    base_sha = base_sha or _A40
    head_sha = head_sha or _B40
    return rpl.RangeResult(
        state="OK",
        base_ref=base_ref,
        base_sha=base_sha,
        head_sha=head_sha,
        derivation=rpl.DERIVATION,
        files_in_range=len(reviewed) + len(excluded),
        files_excluded=len(excluded),
        reviewed=tuple(reviewed),
        excluded=tuple(excluded),
        reason="",
        remediation="",
    )


def _panel(rr, **overrides):
    base = {
        "files_reviewed": list(rr.reviewed),
        "chunks_attempted": 2,
        "chunks_completed": 2,
        "findings": {"total": 0, "tier1": 0, "tier2": 0, "tier1_undispositioned": 0},
        "arbiter_salvaged": False,
        "effective_tier": "MEDIUM",
        "deterministic_floor": "MEDIUM",
        "validator_tier": "MEDIUM",
        "sqc": {"sampled": False, "rate": 0, "advisory": True},
        "roster": [{"reviewer": "agy", "lens": "correctness", "status": "ok"}],
        "run_dir": "/tmp/run",
        "arbiter_sha256": "a" * 64,
        "findings_raw_sha256": "b" * 64,
    }
    base.update(overrides)
    return base


_AD4_FIELDS = (
    "artifact",
    "schema_version",
    "result",
    "issue",
    "panel_exit_code",
    "verdict_reason",
    "range",
    "exclusions",
    "coverage",
    "risk",
    "roster",
    "findings",
    "arbiter_salvaged",
    "run",
    "completed_at",
)


def test_tc1_happy_panel_every_ad4_field_present_with_exact_names(excl_file):
    rr = _range_ok(["a.py", "b.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=excl_file,
        run_id="run-1",
        issue=42,
        panel_exit_code=0,
    )
    for key in _AD4_FIELDS:
        assert key in verdict, f"missing AD-4 field: {key}"
    assert verdict["schema_version"] == 1
    assert verdict["artifact"] == rpl.VERDICT_ARTIFACT
    assert verdict["range"]["derivation"] == "since-tag"
    assert verdict["result"] == "PASS"
    assert verdict["coverage"]["exclusion_globs"] == rpl.load_exclusions(excl_file)
    assert verdict["risk"]["sqc"] == _panel(rr)["sqc"]


def test_tc2_tier1_undispositioned_fails(excl_file):
    rr = _range_ok(["a.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr, findings={"total": 2, "tier1": 2, "tier2": 0, "tier1_undispositioned": 2}),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    assert verdict["result"] == "FAIL"
    assert verdict["verdict_reason"] == "tier1-undispositioned"


def test_tc3_arbiter_salvaged_fails(excl_file):
    rr = _range_ok(["a.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr, arbiter_salvaged=True),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    assert verdict["result"] == "FAIL"
    assert verdict["verdict_reason"] == "arbiter-salvaged"


def test_tc4_chunk_shortfall_fails(excl_file):
    rr = _range_ok(["a.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr, chunks_attempted=3, chunks_completed=2),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    assert verdict["result"] == "FAIL"
    assert verdict["verdict_reason"] == "chunk-shortfall"


def test_tc5_coverage_mismatch_fails(excl_file):
    # Craft an internally inconsistent RangeResult (files_in_range disagrees
    # with len(reviewed)+len(excluded)) to force the coverage-arithmetic branch.
    rr = rpl.RangeResult(
        state="OK",
        base_ref="v1.0.0",
        base_sha=_A40,
        head_sha=_B40,
        derivation=rpl.DERIVATION,
        files_in_range=5,
        files_excluded=0,
        reviewed=("a.py", "b.py"),
        excluded=(),
        reason="",
        remediation="",
    )
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    assert verdict["result"] == "FAIL"
    assert verdict["verdict_reason"] == "coverage-mismatch"


def test_tc6_panel_exit_nonzero_fails(excl_file):
    rr = _range_ok(["a.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=3,
    )
    assert verdict["result"] == "FAIL"
    assert verdict["verdict_reason"] == "panel-exit-nonzero"


def test_tc7_no_content_range_never_pass(excl_file):
    rr = rpl.RangeResult(
        state="NO_CONTENT",
        base_ref="v1.0.0",
        base_sha=_A40,
        head_sha=_B40,
        derivation=rpl.DERIVATION,
        files_in_range=3,
        files_excluded=3,
        reviewed=(),
        excluded=("docs/a.md", "docs/b.md", "docs/c.md"),
        reason="NO-CONTENT: zero files after exclusions",
        remediation="",
    )
    # Even with a clean, zero-exit panel, NO_CONTENT is composed for the
    # record and must never read PASS.
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    assert verdict["result"] == "NO-CONTENT"
    assert verdict["result"] != "PASS"


def test_tc8_completed_at_format():
    rr = _range_ok(["a.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=_REAL_EXCLUSIONS,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    import re as _re

    assert _re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", verdict["completed_at"])


def test_tc9_render_comment_body_has_prose_coverage_paragraph(excl_file):
    rr = _range_ok(["a.py", "b.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    body = rpl.render_comment_body(verdict=verdict, panel_summary_md="PANEL SUMMARY TEXT")
    assert "Release candidate SHA:" in body
    assert "v1.0.0" in body
    assert "2 file(s) reviewed" in body
    assert "chunks 2/2 completed" in body
    for glob in rpl.load_exclusions(excl_file):
        assert f"`{glob}`" in body
    assert "PANEL SUMMARY TEXT" in body


def test_tc10_marker_own_line_before_fence_and_json_roundtrips(excl_file):
    rr = _range_ok(["a.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    body = rpl.render_comment_body(verdict=verdict, panel_summary_md="summary")
    lines = body.splitlines()
    marker_idx = lines.index(rpl.VERDICT_MARKER)
    assert lines[marker_idx + 1] == "```json"
    fence_end = lines.index("```", marker_idx + 1)
    fenced = "\n".join(lines[marker_idx + 2 : fence_end])
    assert json.loads(fenced) == verdict


def test_tc11_body_never_starts_at_sign_slash(excl_file):
    rr = _range_ok(["a.py"])
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )
    body = rpl.render_comment_body(verdict=verdict, panel_summary_md="@/looks/like/a/path")
    assert not body.startswith("@/")


_ABSENT = object()


def _compose_with_files_reviewed(excl_file, files_reviewed, panel_exit_code=0):
    rr = _range_ok(["a.py", "b.py"])
    panel = _panel(rr, files_reviewed=files_reviewed)
    if files_reviewed is _ABSENT:
        del panel["files_reviewed"]
    return rpl.compose_verdict(
        range_result=rr,
        panel=panel,
        exclusions_path=excl_file,
        run_id="r",
        issue=1,
        panel_exit_code=panel_exit_code,
    )


@pytest.mark.parametrize(
    "files_reviewed",
    [["a.py"], ["a.py", "b.py", "c.py"], ["a.py", "c.py"], ["b.py", "a.py"], _ABSENT, "a.py\nb.py"],
    ids=["missing-file", "extra-file", "swapped-file", "other-order", "absent", "string"],
)
def test_the_panel_must_report_exactly_the_reviewed_list(excl_file, files_reviewed):
    verdict = _compose_with_files_reviewed(excl_file, files_reviewed)

    assert (verdict["result"], verdict["verdict_reason"]) == ("FAIL", "coverage-mismatch")


def test_the_panel_reporting_the_reviewed_list_passes(excl_file):
    verdict = _compose_with_files_reviewed(excl_file, ["a.py", "b.py"])

    assert (verdict["result"], verdict["verdict_reason"]) == ("PASS", "")


def test_panel_exit_nonzero_comes_before_a_files_reviewed_mismatch(excl_file):
    verdict = _compose_with_files_reviewed(excl_file, ["a.py"], panel_exit_code=1)

    assert (verdict["result"], verdict["verdict_reason"]) == ("FAIL", "panel-exit-nonzero")


# --------------------------------------------------------------------------- #
# 5.3 — Extract + select (AD-7 §2-3)                                          #
# --------------------------------------------------------------------------- #
def _verdict_dict(head_sha=_B40, completed_at="2026-01-01T00:00:00Z", result="PASS"):
    return {
        "schema_version": 1,
        "result": result,
        "range": {
            "base_ref": "v1.0.0",
            "base_sha": _A40,
            "head_sha": head_sha,
            "derivation": "since-tag",
        },
        "completed_at": completed_at,
    }


def _body_with_verdict(verdict):
    return (
        "Some prose.\n"
        f"{rpl.VERDICT_MARKER}\n"
        "```json\n" + json.dumps(verdict) + "\n```\n"
        "trailing prose\n"
    )


def _ndjson_line(user, created_at, body):
    return json.dumps({"user": user, "created_at": created_at, "body": body})


def test_ts1_body_with_marker_and_fence_extracts_one_verdict():
    verdict = _verdict_dict()
    line = _ndjson_line("hos-worker-hos[bot]", "2026-01-01T00:00:01Z", _body_with_verdict(verdict))
    out = rpl.extract_verdicts(line)
    assert len(out) == 1
    assert out[0]["verdict"] == verdict
    assert out[0]["user"] == "hos-worker-hos[bot]"


def test_ts2_fenced_json_without_marker_extracts_nothing():
    body = "```json\n" + json.dumps(_verdict_dict()) + "\n```\n"
    line = _ndjson_line("hos-worker-hos[bot]", "2026-01-01T00:00:01Z", body)
    assert rpl.extract_verdicts(line) == []


def test_ts3_forged_delimiter_line_does_not_spoof_authorship():
    """TD-VF-5: a non-worker commenter embeds a literal
    '--- hos-worker-hos[bot] @ ... ---' line plus a marker+fence block in their
    OWN comment. extract_verdicts/select_verdict must attribute the block to
    the true JSON `user` field (the real commenter), never to text inside the
    body — so filtering on author yields zero candidates."""
    forged_verdict = _verdict_dict()
    body = "--- hos-worker-hos[bot] @ 2026-01-01T00:00:00Z ---\n" + _body_with_verdict(
        forged_verdict
    )
    line = _ndjson_line("some-random-commenter", "2026-01-01T00:00:01Z", body)
    candidates = rpl.extract_verdicts(line)
    assert len(candidates) == 1  # the block IS extracted...
    assert candidates[0]["user"] == "some-random-commenter"  # ...but attributed correctly
    block, reason = rpl.select_verdict(candidates, head_sha=_B40, author="hos-worker-hos[bot]")
    assert block is None
    assert reason == "verdict-missing"


def test_ts4_malformed_json_in_fence_skipped_others_still_returned():
    # Two comments, each with exactly ONE marker (a comment carrying two
    # markers is refused outright regardless of validity — test_ts5b/T-S-3b):
    # the first comment's sole block is malformed and yields nothing; the
    # second comment's sole block is valid and is still returned.
    good = _verdict_dict()
    malformed_body = f"{rpl.VERDICT_MARKER}\n```json\n{{not valid json\n```\n"
    good_body = f"more prose\n{rpl.VERDICT_MARKER}\n```json\n{json.dumps(good)}\n```\n"
    ndjson = "\n".join(
        [
            _ndjson_line("bot", "2026-01-01T00:00:01Z", malformed_body),
            _ndjson_line("bot", "2026-01-01T00:00:02Z", good_body),
        ]
    )
    out = rpl.extract_verdicts(ndjson)
    assert len(out) == 1
    assert out[0]["verdict"] == good


def test_ts5_malformed_ndjson_line_skipped_others_still_parsed():
    good_line = _ndjson_line("bot", "2026-01-01T00:00:01Z", _body_with_verdict(_verdict_dict()))
    ndjson = "not even json\n" + good_line + "\n"
    out = rpl.extract_verdicts(ndjson)
    assert len(out) == 1


def test_ts5b_two_markers_in_one_comment_yields_zero_candidates():
    """HIGH security-review fix (#1340 PR2): a comment carrying a genuine
    verdict marker+fence PLUS a second, forged one (e.g. attacker-controlled
    text landing in the same bot-authored comment via render_comment_body's
    panel_summary_md concatenation — this suite's own prompt-injection
    threat model) must be refused OUTRIGHT, never best-effort-resolved to
    "the right one". The whole comment yields zero candidates."""
    genuine = _verdict_dict(completed_at="2026-01-01T00:00:00Z", result="PASS")
    forged = _verdict_dict(completed_at="2099-01-01T00:00:00Z", result="PASS")
    body = (
        "prose before\n"
        f"{rpl.VERDICT_MARKER}\n```json\n{json.dumps(genuine)}\n```\n"
        "injected reviewer-findings text carrying a second block\n"
        f"{rpl.VERDICT_MARKER}\n```json\n{json.dumps(forged)}\n```\n"
    )
    line = _ndjson_line("bot", "2026-01-01T00:00:01Z", body)
    assert rpl.extract_verdicts(line) == []


def test_ts5c_two_markers_does_not_suppress_a_clean_comment_on_another_line():
    poisoned_body = (
        f"{rpl.VERDICT_MARKER}\n```json\n{json.dumps(_verdict_dict())}\n```\n"
        f"{rpl.VERDICT_MARKER}\n```json\n{json.dumps(_verdict_dict())}\n```\n"
    )
    clean = _verdict_dict()
    ndjson = "\n".join(
        [
            _ndjson_line("eve", "2026-01-01T00:00:01Z", poisoned_body),
            _ndjson_line("bot", "2026-01-02T00:00:01Z", _body_with_verdict(clean)),
        ]
    )
    out = rpl.extract_verdicts(ndjson)
    assert len(out) == 1
    assert out[0]["user"] == "bot"
    assert out[0]["verdict"] == clean


def test_ts6_sha_shadowing_newer_fail_beats_older_pass():
    # Tie-break is on the comment's own `created_at` (top-level, as
    # extract_verdicts produces it) — never the verdict payload's internal
    # `completed_at`. Both are set consistently here; test_ts6b below proves
    # `completed_at` is ignored.
    older_pass = _verdict_dict(completed_at="2026-01-01T00:00:00Z", result="PASS")
    newer_fail = _verdict_dict(completed_at="2026-01-02T00:00:00Z", result="FAIL")
    candidates = [
        {"user": "bot", "created_at": "2026-01-01T00:00:00Z", "verdict": older_pass},
        {"user": "bot", "created_at": "2026-01-02T00:00:00Z", "verdict": newer_fail},
    ]
    block, reason = rpl.select_verdict(candidates, head_sha=_B40, author="bot")
    assert reason == ""
    assert block["verdict"]["result"] == "FAIL"


def test_ts6b_tie_break_uses_comment_created_at_never_the_payloads_own_completed_at():
    """HIGH security-review fix (#1340 PR2): a forged block can set ANY
    `completed_at` it likes inside its own JSON payload — that field must
    never decide selection. Here the FIRST (genuine) candidate claims a
    late self-reported `completed_at` and the SECOND (forged) candidate
    claims an even later one, but the forged candidate's real, GitHub-
    authenticated `created_at` is actually EARLIER than the genuine one's.
    If selection used `completed_at`, the forged/later-claiming candidate
    would win; using `created_at`, the genuine one must win."""
    genuine = _verdict_dict(completed_at="2026-01-01T00:00:00Z", result="PASS")
    forged = _verdict_dict(completed_at="2099-01-01T00:00:00Z", result="FAIL")
    candidates = [
        {"user": "bot", "created_at": "2026-01-05T00:00:00Z", "verdict": genuine},
        {"user": "bot", "created_at": "2026-01-01T00:00:00Z", "verdict": forged},
    ]
    block, reason = rpl.select_verdict(candidates, head_sha=_B40, author="bot")
    assert reason == ""
    assert block["verdict"] == genuine


def test_ts7_newer_pass_at_different_sha_does_not_shadow_older_fail_here():
    other_sha_pass = _verdict_dict(
        head_sha="c" * 40, completed_at="2026-01-05T00:00:00Z", result="PASS"
    )
    this_sha_fail = _verdict_dict(head_sha=_B40, completed_at="2026-01-01T00:00:00Z", result="FAIL")
    candidates = [
        {"user": "bot", "created_at": "2026-01-05T00:00:00Z", "verdict": other_sha_pass},
        {"user": "bot", "created_at": "2026-01-01T00:00:00Z", "verdict": this_sha_fail},
    ]
    block, reason = rpl.select_verdict(candidates, head_sha=_B40, author="bot")
    assert reason == ""
    assert block["verdict"]["result"] == "FAIL"
    assert block["verdict"]["range"]["head_sha"] == _B40


def test_ts8_all_blocks_non_worker_author_is_verdict_missing():
    candidates = [{"user": "eve", "verdict": _verdict_dict()}]
    block, reason = rpl.select_verdict(candidates, head_sha=_B40, author="hos-worker-hos[bot]")
    assert block is None
    assert reason == "verdict-missing"


def test_ts9_empty_author_raises():
    with pytest.raises(ValueError):
        rpl.select_verdict([], head_sha=_B40, author="")


def test_ts10_zero_comments_is_verdict_missing():
    assert rpl.extract_verdicts("") == []
    block, reason = rpl.select_verdict([], head_sha=_B40, author="bot")
    assert block is None
    assert reason == "verdict-missing"


# --------------------------------------------------------------------------- #
# 5.3 — verify_verdict: one test per AD-7 check (AC 7)                        #
# --------------------------------------------------------------------------- #
@pytest.fixture
def verify_fixture(tmp_path, monkeypatch):
    excl_path = tmp_path / "excl.txt"
    excl_path.write_text("generated/**\n")
    reviewed = ["f1.py", "f2.py"]
    range_result = rpl.RangeResult(
        state="OK",
        base_ref="v1.0.0",
        base_sha=_A40,
        head_sha=_B40,
        derivation=rpl.DERIVATION,
        files_in_range=2,
        files_excluded=0,
        reviewed=tuple(reviewed),
        excluded=(),
        reason="",
        remediation="",
    )
    digest = rpl.files_digest(reviewed)
    excl_hash = rpl.exclusions_sha256(str(excl_path))
    verdict = {
        "schema_version": 1,
        "result": "PASS",
        "range": {
            "base_ref": "v1.0.0",
            "base_sha": _A40,
            "head_sha": _B40,
            "derivation": "since-tag",
        },
        "exclusions": {"path": str(excl_path), "sha256": excl_hash},
        "coverage": {
            "files_in_range": 2,
            "files_excluded": 0,
            "files_reviewed": 2,
            "files_digest": digest,
            "chunks_attempted": 3,
            "chunks_completed": 3,
        },
        "findings": {"total": 0, "tier1": 0, "tier2": 0, "tier1_undispositioned": 0},
        "arbiter_salvaged": False,
    }

    def fake_run_git(args, *, cwd="."):
        if args == ["rev-parse", "--verify", "--quiet", "HEAD"]:
            return (0, _B40, "")
        raise AssertionError(f"unexpected git call in verify fixture: {args}")

    monkeypatch.setattr(rpl, "run_git", fake_run_git)
    return {"range_result": range_result, "verdict": verdict, "exclusions_path": str(excl_path)}


def _verify(fx, mutated_verdict=None, range_result=None):
    return rpl.verify_verdict(
        mutated_verdict if mutated_verdict is not None else fx["verdict"],
        range_result=range_result if range_result is not None else fx["range_result"],
        exclusions_path=fx["exclusions_path"],
    )


def test_tv1_schema_version_mismatch(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["schema_version"] = 2
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "schema-version-mismatch"


def test_tv2_head_sha_mismatch(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["range"]["head_sha"] = "c" * 40
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "head-sha-mismatch"


def test_tv3_base_sha_mismatch(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["range"]["base_sha"] = "c" * 40
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "base-sha-mismatch"


def test_tv4_exclusions_hash_mismatch(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["exclusions"]["sha256"] = "deadbeef" * 8
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "exclusions-hash-mismatch"


def test_tv5_files_digest_mismatch(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["coverage"]["files_digest"] = "deadbeef" * 8
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "files-digest-mismatch"


def test_tv6_honest_verdict_but_repo_changed_since_run_fails_digest(verify_fixture):
    # The verdict is internally self-consistent (coverage arithmetic is fine),
    # but the freshly re-derived range_result now has an extra reviewed file —
    # simulating a repo whose tracked file set changed since the run. The
    # RECOMPUTATION must decide, not the verdict's own claim.
    changed_range = dataclasses.replace(
        verify_fixture["range_result"],
        reviewed=("f1.py", "f2.py", "f3.py"),
        files_in_range=3,
    )
    vr = _verify(verify_fixture, range_result=changed_range)
    assert vr.result == "FAIL"
    assert vr.reason == "files-digest-mismatch"


def test_tv7_coverage_arithmetic_off_by_one(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["coverage"]["files_reviewed"] = 3
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "coverage-mismatch"


def test_tv8_chunk_shortfall(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["coverage"]["chunks_completed"] = 2  # < chunks_attempted (3)
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "chunk-shortfall"


def test_tv9_result_not_pass(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["result"] = "FAIL"
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "result-not-pass"


def test_tv10_arbiter_salvaged_true(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["arbiter_salvaged"] = True
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "arbiter-salvaged"


def test_tv11_tier1_undispositioned_nonzero(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["findings"]["tier1_undispositioned"] = 1
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "tier1-undispositioned"


def test_tv12_unmutated_verdict_passes_all_ten_checks(verify_fixture):
    vr = _verify(verify_fixture)
    assert vr.result == "PASS"
    assert vr.reason == ""
    assert len(vr.checks) == 10
    assert all(c.ok for c in vr.checks)


def test_tv13_arbiter_salvaged_string_false_fails_strict_typing(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["arbiter_salvaged"] = "false"  # the string, not the bool
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "arbiter-salvaged"


def test_tv14_tier1_undispositioned_string_zero_fails_strict_typing(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["findings"]["tier1_undispositioned"] = "0"  # the string, not the int
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "tier1-undispositioned"


def test_tv15_missing_coverage_key_fails_its_own_checks_no_exception(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    del v["coverage"]
    vr = _verify(verify_fixture, v)  # must not raise
    assert vr.result == "FAIL"
    by_name = {c.name: c.ok for c in vr.checks}
    assert by_name["files_digest"] is False
    assert by_name["coverage_arithmetic"] is False
    assert by_name["chunks"] is False


def test_tv16_refusal_at_verify_time_is_gate_fail_never_pass(verify_fixture):
    shallow_rr = rpl.RangeResult(
        state="SHALLOW",
        base_ref=None,
        base_sha=None,
        head_sha=None,
        derivation=rpl.DERIVATION,
        files_in_range=0,
        files_excluded=0,
        reviewed=(),
        excluded=(),
        reason="range-derivation-failed: shallow clone",
        remediation="git fetch --unshallow --tags",
    )
    vr = _verify(verify_fixture, range_result=shallow_rr)
    assert vr.result == "FAIL"
    assert vr.reason == "range-derivation-failed: shallow clone"
    assert vr.checks == ()


def test_tv17_all_ten_checks_reported_even_when_first_fails(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["schema_version"] = 2
    vr = _verify(verify_fixture, v)
    assert len(vr.checks) == 10


def test_tv18_flipping_result_to_pass_does_not_forge_a_pass(verify_fixture):
    v = copy.deepcopy(verify_fixture["verdict"])
    v["findings"]["tier1_undispositioned"] = 1  # a real, unresolved failure
    v["result"] = "PASS"  # the attacker's tampering
    vr = _verify(verify_fixture, v)
    assert vr.result == "FAIL"
    assert vr.reason == "tier1-undispositioned"


# --------------------------------------------------------------------------- #
# File names keep their real spelling (#2730) — real git, no fake             #
# --------------------------------------------------------------------------- #
def _derive_with(root: Path, *names: str):
    _make_tagged_repo(root)
    for name in names:
        (root / name).write_bytes(b"z = 3\n")
    _git("add", "-A", cwd=root)
    _git("commit", "-q", "-m", "names", cwd=root)
    return rpl.derive_range(cwd=str(root), exclusions_path=_REAL_EXCLUSIONS)


def test_reviewed_names_keep_their_real_spelling(tmp_path):
    names = [" lead.py", "trail.py ", "\u00e9.py", 'q"uote.py']

    rr = _derive_with(tmp_path, *names)

    assert rr.state == "OK", rr.reason
    assert list(rr.reviewed) == sorted(["b.py", *names])


@pytest.mark.parametrize("name", ["a\nb.py", "a\rb.py", os.fsdecode(b"\xff.py")])
def test_a_name_that_is_not_one_utf8_line_refuses_the_range(tmp_path, name):
    rr = _derive_with(tmp_path, name)

    assert (rr.state, rr.reviewed) == ("NO_TAG", ())
    assert "newline or carriage return, or is not UTF-8" in rr.reason
    # ascii() of the name, backslashes doubled for the `echo -e` sink.
    assert rr.reason.endswith(ascii(name).replace("\\", "\\\\"))
    assert "\n" not in rr.reason and "\r" not in rr.reason
    assert rr.base_ref == "v0.1.0"
    assert rr.base_sha == rpl.rev_parse("v0.1.0^{commit}", cwd=str(tmp_path))
    assert rr.head_sha == rpl.rev_parse("HEAD", cwd=str(tmp_path))
    assert rr.files_in_range == 2
    assert "until a newer tag no longer has it" in rr.remediation


def test_runner_and_verifier_agree_on_the_digest(tmp_path):
    rr = _derive_with(tmp_path, " lead.py", "\u00e9.py")
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=_panel(rr),
        exclusions_path=_REAL_EXCLUSIONS,
        run_id="r",
        issue=1,
        panel_exit_code=0,
    )

    again = rpl.derive_range(cwd=str(tmp_path), exclusions_path=_REAL_EXCLUSIONS)
    result = rpl.verify_verdict(
        verdict, range_result=again, exclusions_path=_REAL_EXCLUSIONS, cwd=str(tmp_path)
    )

    assert result.result == "PASS", result


def test_files_digest_command_keeps_the_names_as_given(monkeypatch, capsys):
    names = [" lead.py", "u\u2028x.py"]
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(n + "\n" for n in names)))

    assert rpl.main(["files-digest"]) == 0
    assert capsys.readouterr().out == rpl.files_digest(names)


def test_a_move_into_an_excluded_directory_still_lists_the_old_path(tmp_path):
    _make_tagged_repo(tmp_path)
    (tmp_path / "docs" / "releases").mkdir(parents=True)
    _git("mv", "a.py", "docs/releases/a.py", cwd=tmp_path)
    _git("commit", "-q", "-m", "move", cwd=tmp_path)

    rr = rpl.derive_range(cwd=str(tmp_path), exclusions_path=_REAL_EXCLUSIONS)

    assert "a.py" in rr.reviewed
    assert "docs/releases/a.py" in rr.excluded


def test_a_file_named_like_the_base_sha_does_not_break_the_diff(tmp_path):
    _make_tagged_repo(tmp_path)
    (tmp_path / rpl.rev_parse("v0.1.0^{commit}", cwd=str(tmp_path))).write_text("x\n")

    rr = rpl.derive_range(cwd=str(tmp_path), exclusions_path=_REAL_EXCLUSIONS)

    assert (rr.state, rr.reviewed) == ("OK", ("b.py",)), rr.reason


def test_a_failed_diff_is_not_reported_as_no_content(monkeypatch):
    fake = _fake_run_git(
        describe=(0, "v1.0.0", ""),
        rev_parse={"v1.0.0^{commit}": (0, _A40, ""), "HEAD": (0, _B40, "")},
        diff={(_A40, _B40): (128, "", "fatal: bad object")},
    )
    monkeypatch.setattr(rpl, "run_git", fake)

    rr = rpl.derive_range(cwd=".", exclusions_path=_REAL_EXCLUSIONS)

    assert rr.state == "NO_TAG"
    assert rr.reason == f"range-derivation-failed: git diff failed for {_A40[:12]}..{_B40[:12]}"
    assert (rr.base_ref, rr.base_sha, rr.head_sha) == ("v1.0.0", _A40, _B40)
    assert (rr.files_in_range, rr.remediation) == (0, "")


def test_run_git_survives_stderr_that_is_not_utf8(tmp_path):
    _make_tagged_repo(tmp_path)

    code, _, err = rpl.run_git(["show", os.fsdecode(b"\xff")], cwd=str(tmp_path))

    assert code != 0
    assert "\ufffd" in err


# --------------------------------------------------------------------------- #
# check_diff and the name list (#2735) — real git, no fake                    #
# --------------------------------------------------------------------------- #
def test_diff_relative_does_not_shorten_the_list_from_a_subdirectory(tmp_path):
    _derive_with(tmp_path, "top.py")
    (tmp_path / "sub").mkdir()
    _git("config", "diff.relative", "true", cwd=tmp_path)
    base = rpl.rev_parse("v0.1.0", cwd=str(tmp_path))

    names = rpl.changed_files(base, "HEAD", cwd=str(tmp_path / "sub"))

    assert names == ["b.py", "top.py"]


def _patch(root: Path, names: list[str]) -> bytes:
    argv = ["git", "--literal-pathspecs", "diff", "--no-renames", "v0.1.0", "HEAD", "--", *names]
    return subprocess.run(argv, cwd=str(root), check=True, capture_output=True).stdout


def _check(root: Path, reviewed: list[str], base: str = "v0.1.0") -> list[str]:
    patch = _patch(root, reviewed) if reviewed else b""
    return rpl.check_diff(base, "HEAD", reviewed=reviewed, patch=patch, cwd=str(root))


def test_check_diff_names_a_listed_path_the_patch_does_not_have(tmp_path):
    _make_tagged_repo(tmp_path)

    assert _check(tmp_path, ["b.py"]) == []
    assert _check(tmp_path, ["b.py", "gone.py"]) == [
        "in the reviewed list but not in the patch: 'gone.py'"
    ]


def test_check_diff_refuses_an_empty_list(tmp_path):
    _make_tagged_repo(tmp_path)

    assert _check(tmp_path, []) == ["the reviewed file list is empty"]


def test_check_diff_refuses_when_git_fails(tmp_path):
    _make_tagged_repo(tmp_path)

    assert _check(tmp_path, ["b.py"], base="no-such-rev") == [
        "git diff failed while listing the paths in the patch"
    ]


def test_check_diff_lists_mismatched_paths_in_name_order(tmp_path):
    (tmp_path / "d").mkdir()
    inside = [f"d/{c}.py" for c in "hcafbgde"]
    _derive_with(tmp_path, *inside)
    absent = [f"z-{c}.py" for c in "hcafbgde"]

    # A listed directory selects every change under it.
    problems = _check(tmp_path, ["d", *absent])

    # The last line is the remedy.
    assert problems[:-1] == [
        f"in the patch but not in the reviewed list: '{n}'" for n in sorted(inside)
    ] + [f"in the reviewed list but not in the patch: '{n}'" for n in sorted(["d", *absent])]


def test_check_diff_names_each_unshowable_section_once_by_its_own_header(tmp_path):
    # Two changed files for the patch's two distinct headers.
    _derive_with(tmp_path, "c.py")
    patch = (
        b"junk\x00\n"
        b"diff --git a/x b/x\n+one\x00\n+two\x00\n"
        # A lone "\r" does not start a line, so this names no other file.
        b"+three\rdiff --git a/y b/y\x00\n"
        b"diff --git a/caf\xe9 b/caf\xe9\n"
    )

    problems = rpl.check_diff(
        "v0.1.0", "HEAD", reviewed=["b.py", "c.py"], patch=patch, cwd=str(tmp_path)
    )

    # The last line is the remedy.
    assert problems[:-1] == [
        "NUL byte or not UTF-8: '(before the first file header)'",
        "NUL byte or not UTF-8: 'diff --git a/x b/x'",
        "NUL byte or not UTF-8: " + ascii("diff --git a/caf\udce9 b/caf\udce9"),
    ]


def test_check_diff_takes_a_name_holding_a_unicode_line_separator(tmp_path):
    name = "a\u2028b.py"
    _derive_with(tmp_path, name)

    assert _check(tmp_path, [name, "b.py"]) == []


def test_check_diff_refuses_a_patch_lacking_a_listed_paths_section(tmp_path):
    _derive_with(tmp_path, "c.py")
    patch = _patch(tmp_path, ["b.py"])

    problems = rpl.check_diff(
        "v0.1.0", "HEAD", reviewed=["b.py", "c.py"], patch=patch, cwd=str(tmp_path)
    )

    assert len(problems) == 1
    assert "1 file sections for 2 reviewed files" in problems[0]


def test_check_diff_refuses_more_file_sections_than_reviewed_paths(tmp_path):
    _derive_with(tmp_path, "c.py")
    patch = _patch(tmp_path, ["b.py"]) + b"diff --git a/x b/x\n"

    problems = rpl.check_diff("v0.1.0", "HEAD", reviewed=["b.py"], patch=patch, cwd=str(tmp_path))

    assert len(problems) == 1
    assert "2 file sections for 1 reviewed files" in problems[0]


def _replace(root: Path, kind: str, monkeypatch) -> None:
    """Make git show `v0.1.0`'s content in place of HEAD's (or one blob's)."""
    base = rpl.rev_parse("v0.1.0", cwd=str(root))
    head = rpl.rev_parse("HEAD", cwd=str(root))
    if kind == "blob":
        old = rpl.rev_parse("HEAD:b.py", cwd=str(root))
        _git("replace", old, rpl.rev_parse("HEAD:a.py", cwd=str(root)), cwd=root)
    elif kind == "head":
        _git("replace", head, base, cwd=root)
    else:
        monkeypatch.setenv("GIT_REPLACE_REF_BASE", "refs/elsewhere/")
        _git("update-ref", f"refs/elsewhere/{head}", base, cwd=root)


@pytest.mark.parametrize("kind", ["blob", "head", "other-namespace"])
def test_derive_range_ignores_replacement_objects(tmp_path, monkeypatch, kind):
    _make_tagged_repo(tmp_path)
    monkeypatch.delenv("GIT_NO_REPLACE_OBJECTS", raising=False)
    _replace(tmp_path, kind, monkeypatch)

    rr = rpl.derive_range(cwd=str(tmp_path), exclusions_path=_REAL_EXCLUSIONS)

    assert (rr.state, rr.reviewed) == ("OK", ("b.py",)), rr.reason


def test_changed_files_with_no_paths_lists_nothing(tmp_path):
    _make_tagged_repo(tmp_path)

    assert rpl.changed_files("v0.1.0", "HEAD", cwd=str(tmp_path), paths=[]) == []


def _graft_unrelated_tag(root: Path, grafts: Path) -> None:
    """Write `grafts` so that HEAD's only parent is an unrelated commit tagged
    v9.9.9, which is nearer than the real tag."""

    def out(*args):
        return subprocess.run(
            ["git", *args], cwd=str(root), check=True, capture_output=True, text=True
        ).stdout.strip()

    unrelated = out("commit-tree", "HEAD^{tree}", "-m", "unrelated")
    out("tag", "v9.9.9", unrelated)
    grafts.parent.mkdir(exist_ok=True)
    grafts.write_text(f"{out('rev-parse', 'HEAD')} {unrelated}\n")
    assert out("describe", "--tags", "--abbrev=0") == "v9.9.9", "the graft did not take effect"


@pytest.mark.parametrize("where", ["clone", "environment"])
def test_derive_range_ignores_grafts(tmp_path, monkeypatch, where):
    root = tmp_path / "repo"
    root.mkdir()
    _make_tagged_repo(root)
    monkeypatch.delenv("GIT_GRAFT_FILE", raising=False)
    grafts = root / ".git" / "info" / "grafts" if where == "clone" else tmp_path / "grafts"
    if where == "environment":
        monkeypatch.setenv("GIT_GRAFT_FILE", str(grafts))
    _graft_unrelated_tag(root, grafts)

    rr = rpl.derive_range(cwd=str(root), exclusions_path=_REAL_EXCLUSIONS)

    assert (rr.state, rr.base_ref, rr.reviewed) == ("OK", "v0.1.0", ("b.py",)), rr.reason


def _forge_commit_graph(root: Path, tag: str) -> None:
    """Make the commit-graph file give HEAD the tree of `tag`, under its real ID."""

    def tree(rev):
        return bytes.fromhex(rpl.rev_parse(f"{rev}^{{tree}}", cwd=str(root)))

    real, forged = tree("HEAD"), tree(tag)
    _git("commit-graph", "write", "--reachable", cwd=root)
    graph = root / ".git" / "objects" / "info" / "commit-graph"
    body = graph.read_bytes()[:-20]
    assert body.count(real) == 1
    body = body.replace(real, forged)
    graph.chmod(0o644)
    graph.write_bytes(body + hashlib.sha1(body, usedforsecurity=False).digest())


def test_derive_range_ignores_a_forged_commit_graph(tmp_path):
    _make_tagged_repo(tmp_path)
    _forge_commit_graph(tmp_path, "v0.1.0")
    plain = subprocess.run(
        ["git", "-c", "core.commitGraph=true", "diff", "--name-only", "v0.1.0", "HEAD"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    assert plain.stdout == "", "the forged graph did not take effect"

    rr = rpl.derive_range(cwd=str(tmp_path), exclusions_path=_REAL_EXCLUSIONS)

    assert (rr.state, rr.reviewed) == ("OK", ("b.py",)), rr.reason


# --------------------------------------------------------------------------- #
# The git options S2 keeps (#2752 items 52 to 54)                             #
# --------------------------------------------------------------------------- #
def test_run_git_names_run_panels_graft_path_and_gets_no_hint(tmp_path):
    _make_tagged_repo(tmp_path)

    code, _, err = rpl.run_git(["log", "-1"], cwd=str(tmp_path))

    assert (code, err) == (0, "")
    exported = (_REPO_ROOT / "scripts" / "run_panel.sh").read_text()
    assert "GIT_GRAFT_FILE=/dev/null/none\n" in exported
    assert '"/dev/null/none"' in _MOD_PATH.read_text()


@pytest.mark.parametrize(
    "content",
    [b"one\r\ntwo  \r\n", b"one\n\n\n\n", "caf\u00e9\n".encode("latin-1"), b"last \t"],
    ids=["crlf", "trailing-blank-lines", "invalid-utf-8", "no-final-newline"],
)
def test_release_patch_returns_the_bytes_git_wrote(tmp_path, content):
    _make_tagged_repo(tmp_path)
    (tmp_path / "b.py").write_bytes(content)
    _git("commit", "-q", "-a", "-m", "bytes", cwd=tmp_path)

    patch, _ = rpl.release_patch("v0.1.0", "HEAD", reviewed=["b.py"], cwd=str(tmp_path))

    assert patch == _patch(tmp_path, ["b.py"])


def test_diff_relative_does_not_shorten_the_patch_paths_from_a_subfolder(tmp_path):
    (tmp_path / "sub").mkdir()
    _derive_with(tmp_path, "sub/inner.py")
    _git("config", "diff.relative", "true", cwd=tmp_path)

    # The name is relative to the folder given as cwd, not to the root.
    patch, _ = rpl.release_patch("v0.1.0", "HEAD", reviewed=["inner.py"], cwd=str(tmp_path / "sub"))

    assert patch.startswith(b"diff --git a/sub/inner.py b/sub/inner.py\n")


def test_release_patch_refuses_an_empty_list(tmp_path):
    _make_tagged_repo(tmp_path)

    made = rpl.release_patch("v0.1.0", "HEAD", reviewed=[], cwd=str(tmp_path))

    assert made == (None, "the reviewed file list is empty")


def test_release_patch_keeps_the_context_despite_git_diff_opts(tmp_path, monkeypatch):
    _make_tagged_repo(tmp_path)
    for text in ("one\ntwo\nthree\n", "one\nTWO\nthree\n"):
        (tmp_path / "b.py").write_text(text)
        _git("commit", "-q", "-a", "-m", "lines", cwd=tmp_path)
    monkeypatch.setenv("GIT_DIFF_OPTS", "--unified=0")

    patch, _ = rpl.release_patch("HEAD~1", "HEAD", reviewed=["b.py"], cwd=str(tmp_path))

    assert b"\n one\n" in patch and b"\n three\n" in patch


def test_release_patch_names_the_exit_code_of_a_silent_failure(monkeypatch):
    monkeypatch.setattr(rpl, "run_git", lambda *a, **k: (-9, "", ""))

    made = rpl.release_patch("v0.1.0", "HEAD", reviewed=["b.py"])

    assert made == (None, "git exited with code -9")


# --------------------------------------------------------------------------- #
# prepare (#2735 D1)                                                          #
# --------------------------------------------------------------------------- #
_PANEL_LOGIC = sys.modules["scripts.oversight.panel_logic"]


def _prepare_repo(tmp_path: Path, content: bytes = b"z = 3\n") -> tuple[Path, Path, list[str]]:
    """A tagged repo changing b.py and c.py, an empty out folder, and the
    arguments of a `prepare` that succeeds."""
    repo, out = tmp_path / "repo", tmp_path / "out"
    repo.mkdir()
    out.mkdir()
    _make_tagged_repo(repo)
    (repo / "c.py").write_bytes(content)
    _git("add", "c.py", cwd=repo)
    _git("commit", "-q", "-m", "c", cwd=repo)
    argv = ["prepare", "--base", rpl.rev_parse("v0.1.0", cwd=str(repo))]
    argv += ["--head", rpl.rev_parse("HEAD", cwd=str(repo)), "--exclusions", _REAL_EXCLUSIONS]
    argv += ["--cap", "60000", "--out-dir", str(out), "--cwd", str(repo)]
    return repo, out, argv


def _set(argv: list[str], option: str, value: str) -> None:
    argv[argv.index(option) + 1] = value


def _tree(folder: Path) -> dict:
    return {
        str(p.relative_to(folder)): p.read_bytes() if p.is_file() else None
        for p in sorted(folder.rglob("*"))
    }


def _assert_prepare_refuses(argv: list[str], out: Path, capsys, reason: str) -> None:
    before = _tree(out)

    code = rpl.main(argv)

    err = capsys.readouterr().err
    assert code != 0
    assert err.startswith("release-panel: prepare: "), err
    assert reason in err
    assert "Traceback" not in err
    assert all(line.startswith("release-panel: prepare: ") for line in err.splitlines()), err
    assert _tree(out) == before


def test_prepare_writes_the_list_the_patch_and_chunk_diffs_parts(tmp_path, capsys):
    content = b"".join(b"line %d of the file\n" % i for i in range(200))
    repo, out, argv = _prepare_repo(tmp_path, content)
    _set(argv, "--cap", "600")

    assert rpl.main(argv) == 0, capsys.readouterr().err

    assert (out / "reviewed-files.txt").read_bytes() == b"b.py\nc.py\n"
    assert (out / "pr.diff").read_bytes() == _patch(repo, ["b.py", "c.py"])
    split = ["chunk-diff", "--diff", str(out / "pr.diff"), "--cap", "600"]
    assert _PANEL_LOGIC.main([*split, "--out-dir", str(tmp_path / "again")]) == 0
    assert len(list((out / "chunks").iterdir())) > 3
    assert _tree(out / "chunks") == _tree(tmp_path / "again")


@pytest.mark.parametrize(
    "option,value,reason",
    [
        ("--base", "0" * 40, "differs from the pinned range"),
        ("--head", "0" * 40, "differs from the pinned range"),
        ("--exclusions", "no-such-file", "exclusions file not found"),
        ("--cap", "0", "--cap must be >= 1"),
        ("--cap", "many", "invalid literal"),
        ("--cap", "20", "chunk-diff: UNSPLITTABLE"),
        ("--out-dir", "no-such-folder", "--out-dir is not a folder"),
        ("--out-dir", "", "--out-dir is not a folder"),
        ("--cwd", "no-such-folder", "no-such-folder"),
    ],
    ids=[
        "base",
        "head",
        "exclusions",
        "cap-0",
        "cap-word",
        "unsplittable",
        "out-dir",
        "out-dir-empty",
        "cwd",
    ],
)
def test_prepare_refuses_a_bad_argument(tmp_path, capsys, monkeypatch, option, value, reason):
    _, out, argv = _prepare_repo(tmp_path)
    monkeypatch.chdir(out)  # where an empty --out-dir would write
    _set(argv, option, value)

    _assert_prepare_refuses(argv, out, capsys, reason)


def test_prepare_refuses_a_range_without_content_and_says_why(tmp_path, capsys):
    _, out, argv = _prepare_repo(tmp_path)
    (tmp_path / "all").write_text("**\n")
    _set(argv, "--exclusions", str(tmp_path / "all"))

    _assert_prepare_refuses(argv, out, capsys, "range derivation refused: NO-CONTENT")


def test_prepare_gives_the_name_of_an_error_without_a_message(tmp_path, capsys, monkeypatch):
    _, out, argv = _prepare_repo(tmp_path)

    def out_of_memory(*_args):
        raise MemoryError

    monkeypatch.setattr(rpl, "chunk_diff", out_of_memory)

    _assert_prepare_refuses(argv, out, capsys, "prepare: MemoryError\n")


def test_prepare_shows_the_remedy_and_the_name_as_ascii_writes_it(tmp_path, capsys):
    repo, out, argv = _prepare_repo(tmp_path)
    (repo / "a\nb.py").write_bytes(b"z = 3\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-q", "-m", "name", cwd=repo)

    _assert_prepare_refuses(argv, out, capsys, f"UTF-8: {ascii('a' + chr(10) + 'b.py')}\n")

    assert rpl.main(argv) != 0
    assert "prepare: rename the file; " in capsys.readouterr().err


def test_a_failed_mkdir_removes_no_file(tmp_path, capsys, monkeypatch):
    _, out, argv = _prepare_repo(tmp_path)

    def lost_race(path, *_args, **_kwargs):
        # Another process takes the names between the check and the mkdir.
        for name in ("reviewed-files.txt", "pr.diff"):
            (path.parent / name).write_text("theirs\n")
        raise FileExistsError(errno.EEXIST, "File exists")

    monkeypatch.setattr(Path, "mkdir", lost_race)

    assert rpl.main(argv) != 0
    assert "File exists" in capsys.readouterr().err
    assert sorted(p.name for p in out.iterdir()) == ["pr.diff", "reviewed-files.txt"]


@pytest.mark.parametrize(
    "made,reason",
    [
        ((None, "boom"), "git diff failed"),
        ((b"", ""), "empty patch"),
        ((b"diff --git a/b.py b/b.py\n", ""), "1 file sections for 2 reviewed files"),
    ],
    ids=["git-fails", "empty-patch", "section-count"],
)
def test_prepare_refuses_what_git_made(tmp_path, capsys, monkeypatch, made, reason):
    _, out, argv = _prepare_repo(tmp_path)
    monkeypatch.setattr(rpl, "release_patch", lambda *a, **k: made)

    _assert_prepare_refuses(argv, out, capsys, reason)


@pytest.mark.parametrize(
    "content", [b"a\0b\n", "caf\u00e9\n".encode("latin-1")], ids=["nul", "latin-1"]
)
def test_prepare_refuses_content_it_cannot_show(tmp_path, capsys, content):
    _, out, argv = _prepare_repo(tmp_path, content)

    _assert_prepare_refuses(argv, out, capsys, "prepare: NUL byte or not UTF-8")


@pytest.mark.parametrize("name", ["reviewed-files.txt", "pr.diff", "chunks"])
@pytest.mark.parametrize("taken", ["file", "folder", "broken-link"])
def test_prepare_refuses_a_name_that_is_taken(tmp_path, capsys, name, taken):
    _, out, argv = _prepare_repo(tmp_path)
    if taken == "file":
        (out / name).write_text("earlier\n")
    elif taken == "folder":
        (out / name).mkdir()
    else:
        (out / name).symlink_to(tmp_path / "nowhere")

    _assert_prepare_refuses(argv, out, capsys, f"{name} already exists")
    assert not (tmp_path / "nowhere").exists()


def test_a_failed_write_of_the_second_part_leaves_no_manifest(tmp_path, capsys, monkeypatch):
    content = b"".join(b"line %d of the file\n" % i for i in range(200))
    _, out, argv = _prepare_repo(tmp_path, content)
    _set(argv, "--cap", "600")
    manifest_there = []

    def failing(path, *args, **kwargs):
        if str(path).endswith("chunk-002.diff"):
            manifest_there.append((out / "chunks" / "chunk-manifest.json").exists())
            raise OSError(errno.ENOSPC, "No space left on device")
        return open(path, *args, **kwargs)

    monkeypatch.setattr(_PANEL_LOGIC, "open", failing, raising=False)

    _assert_prepare_refuses(argv, out, capsys, "No space left on device")
    # The manifest is written last, so it did not exist when a part failed.
    assert manifest_there == [False]


@pytest.mark.parametrize("unfinished", ["chunk-001.diff", "chunk-manifest.json.tmp"])
def test_a_write_that_fails_midway_leaves_no_unfinished_file(
    tmp_path, capsys, monkeypatch, unfinished
):
    _, out, argv = _prepare_repo(tmp_path)

    def full_disk(_data):
        raise OSError(errno.ENOSPC, "No space left on device")

    def failing(path, *args, **kwargs):
        handle = open(path, *args, **kwargs)
        if str(path).endswith(unfinished):
            handle.write = full_disk  # the file exists, its content does not
        return handle

    monkeypatch.setattr(_PANEL_LOGIC, "open", failing, raising=False)

    _assert_prepare_refuses(argv, out, capsys, "No space left on device")


@pytest.mark.parametrize("relative", ["false", "true"])
def test_prepare_from_a_subfolder_gives_what_the_root_gives(tmp_path, capsys, relative):
    repo, out, argv = _prepare_repo(tmp_path)
    (repo / "sub").mkdir()
    (repo / "sub" / "b.py").write_text("w = 4\n")
    _git("add", "sub/b.py", cwd=repo)
    _git("commit", "-q", "-m", "sub", cwd=repo)
    _git("config", "diff.relative", relative, cwd=repo)
    _set(argv, "--head", rpl.rev_parse("HEAD", cwd=str(repo)))
    assert rpl.main(argv) == 0, capsys.readouterr().err
    from_sub = tmp_path / "from-sub"
    from_sub.mkdir()
    _set(argv, "--out-dir", str(from_sub))
    _set(argv, "--cwd", str(repo / "sub"))

    assert rpl.main(argv) == 0, capsys.readouterr().err

    assert (from_sub / "reviewed-files.txt").read_bytes() == b"b.py\nc.py\nsub/b.py\n"
    assert _tree(from_sub) == _tree(out)


@pytest.mark.parametrize(
    "folder,reason",
    [("outside", "not a git repository"), ("repo/.git", "must be run in a work tree")],
    ids=["outside", "git-dir"],
)
def test_prepare_refuses_a_cwd_without_a_work_tree(tmp_path, capsys, monkeypatch, folder, reason):
    _, out, argv = _prepare_repo(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    (tmp_path / "outside").mkdir()
    _set(argv, "--cwd", str(tmp_path / folder))

    _assert_prepare_refuses(argv, out, capsys, reason)


@pytest.mark.parametrize("kind", ["link", "file"])
def test_prepare_leaves_what_appears_after_the_name_check(tmp_path, capsys, monkeypatch, kind):
    _, out, argv = _prepare_repo(tmp_path)
    outside = tmp_path / "outside"
    outside.write_text("theirs\n")
    if kind == "link":
        (out / "pr.diff").symlink_to(outside)
    else:
        (out / "pr.diff").write_text("theirs\n")
    monkeypatch.setattr(os.path, "lexists", lambda _path: False)

    # The unchanged tree also shows that the list and chunks/ were removed.
    _assert_prepare_refuses(argv, out, capsys, "File exists")

    assert (out / "pr.diff").is_symlink() == (kind == "link")
    assert outside.read_text() == "theirs\n"
