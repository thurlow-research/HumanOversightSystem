"""A module planted beside suspension_manager.py must not suspend a gate (#2734).

Each test runs a copy of scripts/oversight in a temp repo that also holds an
argparse.py which exits 0, the answer the callers read as "suspended".
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.tmp_hygiene import child_env

_OVERSIGHT = Path(__file__).resolve().parents[2] / "scripts" / "oversight"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git required",
)

# A gate that always fails unless it is suspended.
_GATE = """\
#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/check_suspension.sh"
is_suspended "lint" && { print_suspended "lint"; exit 0; }
echo GATE-RAN
exit 1
"""

_SUSPENSION = """\
## Currently suspended

SUSPENDED: lint expires: 2999-12-31
Authorized by: a-human
"""


def _repo(root: Path, *, suspended: bool) -> Path:
    oversight = root / "scripts" / "oversight"
    shutil.copytree(_OVERSIGHT, oversight, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    for gate in (oversight / "gates").glob("*.sh"):
        if gate.name != "check_suspension.sh":
            gate.unlink()
    (oversight / "gates" / "lint.sh").write_text(_GATE)
    (oversight / "argparse.py").write_text("raise SystemExit(0)\n")
    (root / "audit").mkdir()
    if suspended:
        (root / "contract").mkdir()
        (root / "contract" / "gate-suspension.md").write_text(_SUSPENSION)
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True, capture_output=True)
    return root


def _run(root: Path, script: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "GATE_RETRIES": "1"}
    env.pop("OVERSIGHT_PYTHON", None)
    return subprocess.run(
        ["bash", f"scripts/oversight/{script}"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=60,
        env=child_env(env),
    )


def _audit_events(root: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in (root / "audit").rglob("*.json")]


def _result(root: Path) -> dict:
    path = root / ".claudetmp" / "oversight" / "validators" / "gate-results.json"
    (record,) = json.loads(path.read_text())
    return record


def test_planted_argparse_does_not_suspend_a_gate(tmp_path):
    res = _run(_repo(tmp_path, suspended=False), "gates/lint.sh")

    assert res.returncode == 1, res.stdout + res.stderr
    assert "GATE-RAN" in res.stdout
    assert "GATE SUSPENDED" not in res.stdout
    assert _audit_events(tmp_path) == []


def test_a_real_suspension_still_suspends_and_is_audited(tmp_path):
    res = _run(_repo(tmp_path, suspended=True), "gates/lint.sh")

    assert res.returncode == 0, res.stdout + res.stderr
    assert "GATE SUSPENDED: lint" in res.stdout
    assert "GATE-RAN" not in res.stdout
    (event,) = _audit_events(tmp_path)
    assert (event["event"], event["gate"], event["authorized_by"]) == (
        "gate-suspended",
        "lint",
        "a-human",
    )


def test_planted_argparse_does_not_suspend_a_gate_through_run_gates(tmp_path):
    res = _run(_repo(tmp_path, suspended=False), "run_gates.sh")

    assert res.returncode == 1, res.stdout + res.stderr
    assert "GATE-RAN" in res.stdout
    assert (_result(tmp_path)["exit_code"], _result(tmp_path)["suspended"]) == (1, False)


def test_run_gates_still_records_a_real_suspension(tmp_path):
    res = _run(_repo(tmp_path, suspended=True), "run_gates.sh")

    assert res.returncode == 0, res.stdout + res.stderr
    assert (_result(tmp_path)["exit_code"], _result(tmp_path)["suspended"]) == (0, True)
    assert [e["event"] for e in _audit_events(tmp_path)] == ["gate-suspended"]
