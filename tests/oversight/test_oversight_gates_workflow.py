"""oversight-gates.yml: run each file-scoped job's script against stub gates (#2734)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.oversight.test_oversight_validators_workflow import _failing_git, _git
from tests.tmp_hygiene import child_env

_REPO = Path(__file__).resolve().parents[2]


def _workflow(name: str) -> dict:
    return yaml.safe_load((_REPO / ".github" / "workflows" / name).read_text())


_GATES_WORKFLOW = _workflow("oversight-gates.yml")
_JOBS = _GATES_WORKFLOW["jobs"]

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git required",
)

# job -> the gate script it runs
_GATES = {
    "oversight-gate-secret-scan": "secret_scan.sh",
    "oversight-gate-lint": "lint_check.sh",
    "oversight-gate-type-check": "type_check.sh",
    "oversight-gate-bash-check": "bash_check.sh",
    "oversight-gate-portability": "portability_check.sh",
    "oversight-gate-template-refs": "template_refs_check.sh",
    "oversight-gate-security-scan": "security_scan.sh",
}
_SECURITY_JOB = "oversight-gate-security-scan"
_ALL_JOBS = pytest.mark.parametrize("job", list(_GATES))

_STUB = """\
#!/usr/bin/env bash
printf '%s\\0' "${0##*/}" "$@" >>"$STUB_LOG"
printf '%b' "${STUB_SAY:-}"
printf '%b' "${STUB_SAY:-}" >&2
exit "${STUB_RC:-0}"
"""

_RANGE_NAMES = ["origin/base...HEAD", "refs/remotes/origin/base...HEAD"]

# What a gate might print from a crafted file name; expanded by the stub's %b.
_HOSTILE_OUTPUT = r"::error::x\na\r::error::x\r::error::x\nx ##[add-mask]y ##[add-mask]z\n"


def _commit(root: Path, names: list[str], message: str) -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"{name}\n")
    _git(root, "add", "--", *names)
    _git(root, "commit", "-q", "-m", message)


def _stub_gates(root: Path) -> None:
    gates = root / "scripts" / "oversight" / "gates"
    gates.mkdir(parents=True, exist_ok=True)
    for gate in _GATES.values():
        (gates / gate).write_text(_STUB)


def _tree(root: Path, names: list[str]) -> None:
    """A repo whose origin/base is one commit behind a change to `names`."""
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(root, ["seed.txt"], "base")
    _git(root, "branch", "base")
    _git(root, "remote", "add", "origin", ".")
    _commit(root, names, "change")
    _stub_gates(root)


def _run(root: Path, job: str, **extra_env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", _JOBS[job]["steps"][-1]["run"]],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=child_env(
            {
                **os.environ,
                **_GATES_WORKFLOW["env"],
                "GITHUB_BASE_REF": "base",
                "STUB_LOG": str(root / "stub.log"),
                **extra_env,
            }
        ),
    )


def _argv(root: Path, job: str) -> list[str]:
    """The arguments the job's gate received, sorted."""
    gate, *argv = (root / "stub.log").read_bytes().decode().split("\0")[:-1]
    assert gate == _GATES[job]
    return sorted(argv)


def _as_passed(job: str, names: list[str]) -> list[str]:
    everything = job == _SECURITY_JOB
    return sorted(f"./{n}" if everything or n.startswith("-") else n for n in names)


def test_every_job_that_lists_changed_files_is_covered():
    listing = [
        name
        for name, job in _JOBS.items()
        if any("git diff" in step.get("run", "") for step in job["steps"])
    ]
    assert sorted(listing) == sorted(_GATES)


def test_the_listing_block_is_identical_in_all_jobs():
    pattern = r'^# A failed diff.*?^mapfile [^\n]*\nrm -f "\$list"$'
    blocks = set()
    for job in _GATES:
        match = re.search(pattern, _JOBS[job]["steps"][-1]["run"], re.M | re.S)
        assert match, job
        blocks.add(match.group(0))
    assert len(blocks) == 1


@_ALL_JOBS
def test_a_file_named_like_the_range_does_not_hide_the_change(tmp_path, job):
    names = ["a.py", *_RANGE_NAMES]
    _tree(tmp_path, names)

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _argv(tmp_path, job) == _as_passed(job, names)


@_ALL_JOBS
def test_job_fails_when_git_diff_fails(tmp_path, job):
    _tree(tmp_path, ["a.py"])

    res = _run(tmp_path, job, PATH=_failing_git(tmp_path, "--name-only"))

    assert res.returncode == 1, res.stdout + res.stderr
    assert "FAILED  git diff could not list the changed files" in res.stdout
    assert not (tmp_path / "stub.log").exists()


@_ALL_JOBS
def test_job_still_finds_the_merge_base_after_the_base_moves(tmp_path, job):
    origin, work = tmp_path / "origin", tmp_path / "work"
    origin.mkdir()
    _tree(origin, ["a.py"])
    _git(tmp_path, "clone", "-q", f"file://{origin}", str(work))
    _stub_gates(work)
    _git(origin, "checkout", "-q", "base")
    for message in ("moved", "moved again"):
        _git(origin, "commit", "-q", "--allow-empty", "-m", message)

    res = _run(work, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _argv(work, job) == _as_passed(job, ["a.py"])


@_ALL_JOBS
def test_a_tag_named_like_the_base_does_not_replace_it(tmp_path, job):
    _tree(tmp_path, ["a.py"])
    _git(tmp_path, "tag", "origin/base", "HEAD")

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _argv(tmp_path, job) == _as_passed(job, ["a.py"])


@_ALL_JOBS
def test_every_name_arrives_as_a_path(tmp_path, job):
    # A bare `--help`/`-h` makes a gate print usage and exit 0.
    names = ["--help", "-h", "-x.py", "\u00e9.py", "dir/a.py"]
    _tree(tmp_path, names)

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _argv(tmp_path, job) == _as_passed(job, names)


@_ALL_JOBS
def test_a_deletion_only_change_is_skipped(tmp_path, job):
    _tree(tmp_path, ["a.py", "-x.py"])
    _git(tmp_path, "branch", "-f", "base", "HEAD")
    _git(tmp_path, "rm", "-q", "--", "a.py", "-x.py")
    _git(tmp_path, "commit", "-q", "-m", "delete")

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "skipping" in res.stdout
    assert not (tmp_path / "stub.log").exists()


@_ALL_JOBS
def test_a_deleted_file_is_not_passed(tmp_path, job):
    _tree(tmp_path, ["gone.py"])
    _git(tmp_path, "branch", "-f", "base", "HEAD")
    _git(tmp_path, "rm", "-q", "gone.py")
    _commit(tmp_path, ["new.py"], "replace")

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _argv(tmp_path, job) == _as_passed(job, ["new.py"])


@_ALL_JOBS
def test_the_gate_output_is_quoted_and_its_exit_status_fails_the_job(tmp_path, job):
    _tree(tmp_path, ["a.py"])

    res = _run(tmp_path, job, STUB_RC="3", STUB_SAY=_HOSTILE_OUTPUT)

    assert res.returncode == 3, res.stdout + res.stderr
    # Unbuffered, so a cancelled job still shows the last lines.
    assert '2>&1 | sed -u "$QUOTE_OUTPUT"' in _JOBS[job]["steps"][-1]["run"]
    # Both streams arrive, and neither holds anything the runner would obey.
    assert res.stdout.count("    | x # #[add-mask]y # #[add-mask]z") == 2
    for stream in (res.stdout, res.stderr):
        assert "##[" not in stream
        lines = re.split(r"[\r\n]", stream)
        assert not [line for line in lines if line.strip().startswith("::")]


def test_both_workflows_quote_with_the_same_sed_script():
    validators = _workflow("oversight-validators.yml")
    assert _GATES_WORKFLOW["env"]["QUOTE_OUTPUT"] == validators["env"]["QUOTE_STDERR"]


# Built at run time so that our own portability scan does not flag this file.
_HOME_PATH = "/".join(["", "home", "devuser", "project"])


@pytest.mark.parametrize(
    "gate,name,content,finding",
    [
        (
            "portability_check.sh",
            "bad.py",
            f'CONFIG = "{_HOME_PATH}"\n',
            "machine-specific absolute path",
        ),
        (
            "bash_check.sh",
            "bad.sh",
            "#!/usr/bin/env bash\nmapfile -t x </dev/null\n",
            "BASH-3.2 UNSAFE",
        ),
    ],
)
def test_a_re_py_in_the_checkout_does_not_hide_a_finding(tmp_path, gate, name, content, finding):
    (tmp_path / "re.py").write_text("raise SystemExit(0)\n")
    (tmp_path / name).write_text(content)

    res = subprocess.run(
        ["bash", str(_REPO / "scripts" / "oversight" / "gates" / gate), name],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env(dict(os.environ)),
    )

    assert res.returncode == 1, res.stdout + res.stderr
    assert finding in res.stdout


def test_the_real_secret_scan_still_scans_beside_a_file_named_like_the_range(tmp_path):
    job = "oversight-gate-secret-scan"
    _tree(tmp_path, ["a.py", *_RANGE_NAMES])
    # Built at run time so that our own scan does not flag this file.
    fake = "AKIA" + "IOSFODNN7EXAMPLE" + "KEY1234567890abcd"
    (tmp_path / "creds.py").write_text(f'API_TOKEN = "{fake}"\n')
    _git(tmp_path, "add", "creds.py")
    _git(tmp_path, "commit", "-q", "-m", "secret")
    # Run the repo's gate in place, so it finds its own helpers and venv.
    real = _REPO / "scripts" / "oversight" / "gates" / "secret_scan.sh"
    stub = tmp_path / "scripts" / "oversight" / "gates" / "secret_scan.sh"
    stub.write_text(f'exec bash "{real}" "$@"\n')

    res = _run(tmp_path, job, GATE_TIMEOUT="20", GATE_RETRIES="1")

    assert res.returncode == 1, res.stdout + res.stderr
    assert "GATE FAIL: potential secrets detected" in res.stdout


_REFUSE = "Refuse committed build products"
_REFUSAL = (
    "::error::This PR tracks compiled Python (.pyc, .so, .pyd) or scripts/oversight/.venv, "
    "which would run instead of the reviewed source (#2734).\n"
)
_WORKFLOWS = ["oversight-gates.yml", "oversight-validators.yml"]


def _refusal_step() -> dict:
    return _JOBS["oversight-gate-secret-scan"]["steps"][1]


@pytest.mark.parametrize(
    "workflow,job", [(name, job) for name in _WORKFLOWS for job in _workflow(name)["jobs"]]
)
def test_the_refusal_comes_straight_after_the_checkout(workflow, job):
    checkout, refusal = _workflow(workflow)["jobs"][job]["steps"][:2]

    assert checkout["uses"].startswith("actions/checkout@")
    # The same step everywhere, with no `if:` or `continue-on-error:`.
    assert refusal == _refusal_step()
    assert sorted(refusal) == ["name", "run"]
    assert refusal["name"] == _REFUSE


def _run_refusal(root: Path) -> subprocess.CompletedProcess:
    # No -e here: the step has to set it itself.
    return subprocess.run(
        ["bash", "-c", _refusal_step()["run"]],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=child_env({**os.environ, "GIT_CEILING_DIRECTORIES": str(root.parent)}),
    )


def _clean_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(root, ["kept.py"], "base")


@pytest.mark.parametrize(
    "planted",
    [
        "loose.pyc",
        "lib/deep/mod.abi3.so",
        "mod.pyd",
        "scripts/oversight/.venv/bin/python3",
    ],
)
def test_a_tracked_build_product_is_refused(tmp_path, planted):
    _clean_repo(tmp_path)
    (tmp_path / planted).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / planted).write_text("x\n")
    _git(tmp_path, "add", "-f", "--", planted)

    res = _run_refusal(tmp_path)

    assert res.returncode == 1, res.stdout + res.stderr
    # The whole output, so no file name is printed.
    assert res.stdout == _REFUSAL
    assert (tmp_path / planted).exists()


def test_a_tracked_venv_link_is_refused(tmp_path):
    _clean_repo(tmp_path)
    (tmp_path / "scripts" / "oversight").mkdir(parents=True)
    (tmp_path / "scripts" / "oversight" / ".venv").symlink_to("../..")
    _git(tmp_path, "add", "-f", "--", "scripts/oversight/.venv")

    res = _run_refusal(tmp_path)

    assert res.returncode == 1, res.stdout + res.stderr
    assert res.stdout == _REFUSAL


@pytest.mark.parametrize("venv", ["directory", "dangling link"])
def test_a_venv_reached_through_a_linked_directory_is_refused(tmp_path, venv):
    _clean_repo(tmp_path)
    (tmp_path / "other").mkdir()
    if venv == "directory":
        _commit(tmp_path, ["other/.venv/bin/python3"], "venv")
    else:
        (tmp_path / "other" / ".venv").symlink_to("nowhere")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "oversight").symlink_to("../other")
    _git(tmp_path, "add", "-f", "--", "other/.venv", "scripts/oversight")

    res = _run_refusal(tmp_path)

    assert res.returncode == 1, res.stdout + res.stderr
    assert res.stdout == _REFUSAL


@pytest.mark.parametrize("untracked", [None, "loose.pyc"])
def test_a_tree_that_tracks_no_build_product_is_accepted(tmp_path, untracked):
    _clean_repo(tmp_path)
    if untracked:
        (tmp_path / untracked).write_text("x\n")

    res = _run_refusal(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    assert res.stdout == ""


def test_the_refusal_fails_when_git_cannot_list_the_files(tmp_path):
    res = _run_refusal(tmp_path)

    assert res.returncode != 0, res.stdout + res.stderr
