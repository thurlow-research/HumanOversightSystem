"""A module planted beside suspension_manager.py must not suspend a gate (#2734).

Each test runs a copy of scripts/oversight in a temp repo that also holds an
argparse.py which exits 0, the answer the callers read as "suspended".
"""

from __future__ import annotations

import importlib.util
import json
import os
import py_compile
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.tmp_hygiene import child_env

_REPO = Path(__file__).resolve().parents[2]
_OVERSIGHT = _REPO / "scripts" / "oversight"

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
    root.mkdir(exist_ok=True)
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


def _run(root: Path, script: str, **extra_env: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "GATE_RETRIES": "1", **extra_env}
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


def test_the_workflow_refuses_a_tree_with_a_planted_audit_log_pyc(tmp_path):
    root = _repo(tmp_path / "repo", suspended=False)
    # Bytecode that exits 0 and is never compared with its source.
    evil = tmp_path / "evil.py"
    evil.write_text("raise SystemExit(0)\n")
    source = root / "scripts" / "oversight" / "lib" / "audit_log.py"
    planted = importlib.util.cache_from_source(str(source))
    py_compile.compile(
        str(evil),
        cfile=planted,
        doraise=True,
        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
    )
    # The bytecode is for this interpreter, so the gate's python3 must be it.
    shim = tmp_path / "bin" / "python3"
    shim.parent.mkdir()
    shim.write_text(f'#!/usr/bin/env bash\nexec {shlex.quote(sys.executable)} "$@"\n')
    shim.chmod(0o755)
    path = f"{shim.parent}{os.pathsep}{os.environ['PATH']}"

    before = _run(root, "gates/lint.sh", PATH=path)

    assert before.returncode == 0, before.stdout + before.stderr
    assert "GATE SUSPENDED: lint" in before.stdout

    subprocess.run(
        ["git", "add", "-f", "--", planted], cwd=str(root), check=True, capture_output=True
    )
    workflow = yaml.safe_load((_REPO / ".github/workflows/oversight-gates.yml").read_text())
    steps = workflow["jobs"]["oversight-gate-lint"]["steps"]
    (refusal,) = [s for s in steps if s["name"] == "Refuse committed build products"]
    res = subprocess.run(
        ["bash", "-c", refusal["run"]], cwd=str(root), capture_output=True, text=True
    )

    assert res.returncode == 1, res.stdout + res.stderr
    assert "::error::This PR tracks compiled Python" in res.stdout
