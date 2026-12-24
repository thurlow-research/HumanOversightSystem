"""type_check.sh mypy lane: non-.py args must not reach mypy (#1096).

run_gates.sh forwards the whole changeset to every gate. Before this fix,
type_check.sh appended every positional arg to FILES with no extension
filter, so a non-.py path (a .sh gate script, a .md doc, a JS/TS file) in
the changeset landed directly in mypy's argv and crashed the gate with a
spurious "Invalid syntax" error — unrelated to any real type issue.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.tmp_hygiene import child_env

_REPO = Path(__file__).resolve().parents[2]
_TYPE_CHECK = _REPO / "scripts" / "oversight" / "gates" / "type_check.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash unavailable")

_MYPY = (_REPO / "scripts" / "oversight" / ".venv" / "bin" / "mypy").exists()


def _run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(_TYPE_CHECK), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )


def test_non_py_arg_alone_skips_mypy_without_crashing(tmp_path):
    # Wording changed under #1759: the old string ("no Python files found in
    # project") was a false statement about the *project* when only the
    # *changeset* (an explicit, single non-.py argument here) had none — the
    # exact false statement the issue quotes. The subject of this test is
    # unchanged: a non-.py arg must not reach mypy, and must not crash it.
    sh_file = tmp_path / "some_gate.sh"
    sh_file.write_text("#!/usr/bin/env bash\necho hi\n")
    res = _run(tmp_path, "some_gate.sh")
    assert "SKIP — 0 of 1 changeset file(s) are Python" in res.stdout
    assert "Invalid syntax" not in res.stdout
    assert res.returncode == 0


@pytest.mark.skipif(not _MYPY, reason="mypy not present in oversight venv")
def test_non_py_arg_mixed_with_clean_py_does_not_crash_mypy(tmp_path):
    (tmp_path / "some_gate.sh").write_text("#!/usr/bin/env bash\necho hi\n")
    (tmp_path / "clean.py").write_text("x: int = 1\n")
    res = _run(tmp_path, "some_gate.sh", "clean.py")
    assert "Invalid syntax" not in res.stdout
    assert "GATE PASS" in res.stdout
    assert res.returncode == 0


# ── option-shaped and "@" names (#2728) ───────────────────────────────────────


@pytest.mark.skipif(not _MYPY, reason="mypy not present in oversight venv")
def test_at_file_name_is_type_checked_not_expanded(tmp_path):
    # Expanded, "@a.py" reads a.py as arguments: "--version" exits 0 unchecked.
    (tmp_path / "a.py").write_text("--version\n")
    (tmp_path / "@a.py").write_text('x: int = "s"\n')
    res = _run(tmp_path, "@a.py")
    assert "Incompatible types" in res.stdout
    assert "GATE FAIL" in res.stdout
    assert res.returncode == 1


def test_mypy_argv_ends_options_before_file_names(tmp_path):
    # A copy of the gate with a stub venv: the shared changeset library refuses
    # '-' names, so "--" is only observable in the argv.
    source = _REPO / "scripts" / "oversight"
    tree = tmp_path / "tree" / "scripts" / "oversight"
    for rel in (
        "ensure_venv.sh",
        "changeset_logic.py",
        "gates/type_check.sh",
        "gates/check_suspension.sh",
        "lib/resolve_node_tool.sh",
        "lib/changeset.sh",
        "lib/step_range.sh",
        "lib/audit_log.sh",
    ):
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source / rel, tree / rel)
    venv_bin = tree / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    for name, body in (
        # 1 = "not suspended" to check_suspension.sh; 0 passes the venv smoke test.
        ("python3", 'case "$*" in *--is-suspended*) exit 1 ;; esac'),
        ("mypy", "printf 'ARG:%s\\n' \"$@\""),
    ):
        stub = venv_bin / name
        stub.write_text(f"#!/usr/bin/env bash\n{body}\n")
        stub.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    (work / "@a.py").write_text("x = 1\n")
    (work / "b.py").write_text("x = 1\n")

    res = subprocess.run(
        ["bash", str(tree / "gates" / "type_check.sh"), "@a.py", "b.py"],
        cwd=str(work),
        capture_output=True,
        text=True,
        env=child_env({**os.environ, "HOME": str(tmp_path)}),
    )

    assert res.returncode == 0, res.stdout + res.stderr
    argv = [ln[4:] for ln in res.stdout.splitlines() if ln.startswith("ARG:")]
    assert argv[argv.index("--") :] == ["--", "./@a.py", "b.py"]
