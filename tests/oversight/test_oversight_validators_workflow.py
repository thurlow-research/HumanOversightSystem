"""oversight-validators.yml: run each job's script against stub validators (#2730)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.tmp_hygiene import child_env

_REPO = Path(__file__).resolve().parents[2]
_VALIDATORS = _REPO / "scripts" / "oversight" / "validators"
_WORKFLOW = yaml.safe_load((_REPO / ".github/workflows/oversight-validators.yml").read_text())
_JOBS = _WORKFLOW["jobs"]

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git required",
)

# job suffix -> the validator scripts it runs
_STUBS = {
    "python": [
        "rn_calculator",
        "complexity_metrics",
        "function_metrics",
        "n1_detector",
        "static_analysis",
        "hallucination_surface",
        "portability_check",
    ],
    "js": [
        "rn_calculator_js",
        "complexity_metrics_js",
        "function_metrics_js",
        "n1_detector_js",
        "static_analysis_js",
        "hallucination_surface_js",
    ],
    "migration": ["migration_scorer"],
    "shell": ["shell_logic_check"],
    "diff-size": ["diff_size"],
}

_STUB = """\
import json, os, sys
name = os.path.basename(__file__)[:-3]
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps([name, *sys.argv[1:]]) + "\\n")
out = json.loads(os.environ.get("STUB_OUT", "{}")).get(name)
print(out if out is not None else json.dumps({"dimension": name, "score": 0.1, "error": None}))
"""

_NAMES = [
    "--diff",
    "--step",
    "-d/package.json",
    "-x.py",
    "-x.sh",
    "-y.js",
    "3",
    "\u00e9.py",
]
_PREFIXED = [f"./{n}" if n.startswith("-") else n for n in _NAMES]


def _script(job: str) -> str:
    return _JOBS[f"oversight-validator-{job}"]["steps"][-1]["run"]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _tree(root: Path, names: list[str]) -> None:
    """A repo whose origin/base is one commit behind a change to `names`."""
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "seed.txt").write_text("seed\n")
    _git(root, "add", "seed.txt")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "branch", "base")
    _git(root, "remote", "add", "origin", ".")
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("{}\n")
    _git(root, "add", "--", *names)
    _git(root, "commit", "-q", "-m", "change")

    validators = root / "scripts" / "oversight" / "validators"
    validators.mkdir(parents=True)
    for stub in (s for group in _STUBS.values() for s in group):
        (validators / f"{stub}.py").write_text(_STUB)
    (root / "stub-bin").mkdir()
    (root / "scripts" / "oversight" / "ensure_venv.sh").write_text(
        f'OVERSIGHT_PYTHON="{sys.executable}"\nVENV_BIN="{root}/stub-bin"\n'
    )


def _run(root: Path, job: str, outputs: dict[str, str] | None = None, **extra_env: str):
    return subprocess.run(
        ["bash", "-c", _script(job)],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=child_env(
            {
                **os.environ,
                **_WORKFLOW["env"],
                "GITHUB_BASE_REF": "base",
                "STUB_LOG": str(root / "stub.log"),
                "STUB_OUT": json.dumps(outputs or {}),
                **extra_env,
            }
        ),
    )


def _calls(root: Path) -> dict[str, list[str]]:
    lines = (root / "stub.log").read_text().splitlines()
    return {name: argv for name, *argv in map(json.loads, lines)}


@pytest.mark.parametrize(
    "job,validator,expected",
    [
        ("python", "rn_calculator", ["./-x.py", "\u00e9.py"]),
        ("js", "static_analysis_js", ["./-y.js"]),
        ("js", "hallucination_surface_js", ["./-y.js", "./-d/package.json"]),
        ("migration", "migration_scorer", _PREFIXED),
        ("shell", "shell_logic_check", ["./-x.sh"]),
        ("diff-size", "diff_size", _PREFIXED),
    ],
)
def test_job_passes_every_name_as_a_path(tmp_path, job, validator, expected):
    _tree(tmp_path, _NAMES)

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    argv = _calls(tmp_path)[validator]
    if "--changed-file-list" in argv:
        argv = argv[argv.index("--changed-file-list") + 1 :]
    assert argv == expected
    assert not (tmp_path / "signoffs").exists()


_BAD = [
    json.dumps({"score": 0.0, "error": "boom\n::error::injected"}),
    '{"score": 0.0',
    "[1]",
]


@pytest.mark.parametrize("output", _BAD, ids=["error", "truncated", "not-an-object"])
@pytest.mark.parametrize(
    "job,validator",
    [
        ("python", "rn_calculator"),
        ("js", "rn_calculator_js"),
        ("migration", "migration_scorer"),
        ("shell", "shell_logic_check"),
        ("diff-size", "diff_size"),
    ],
)
def test_job_fails_on_an_exit_0_result_with_no_signal(tmp_path, job, validator, output):
    _tree(tmp_path, _NAMES)

    res = _run(tmp_path, job, {validator: output})

    assert res.returncode == 1, res.stdout + res.stderr
    assert "FAILED" in res.stdout
    assert "    error: " in res.stdout
    assert not [line for line in res.stdout.splitlines() if line.lstrip().startswith("::")]


def test_partial_semgrep_js_scan_fails_the_job(tmp_path):
    _tree(tmp_path, ["a.js"])
    validators = tmp_path / "scripts" / "oversight" / "validators"
    for name in ("static_analysis_js.py", "schema.py"):
        shutil.copy2(_VALIDATORS / name, validators / name)
    shutil.copytree(_VALIDATORS / "semgrep_rules", validators / "semgrep_rules")
    semgrep = tmp_path / "stub-bin" / "semgrep"
    semgrep.write_text('#!/usr/bin/env bash\necho \'{"results": [], "errors": [{}]}\'\n')
    semgrep.chmod(0o755)

    res = _run(tmp_path, "js")

    assert res.returncode == 1, res.stdout + res.stderr
    assert "FAILED  static_analysis_js" in res.stdout
    assert "partial scan" in res.stdout


def test_semgrep_error_in_the_python_job_is_a_warning(tmp_path):
    _tree(tmp_path, ["a.py"])
    output = json.dumps(
        {"dimension": "static_analysis", "score": 0.0, "raw_value": {"semgrep_error": "timed out"}}
    )

    res = _run(tmp_path, "python", {"static_analysis": output})

    assert res.returncode == 0, res.stdout + res.stderr
    assert 'WARNING semgrep_error (scan did not complete): "timed out"' in res.stdout


def test_migration_job_skips_a_deletion_only_change(tmp_path):
    _tree(tmp_path, ["a.py"])
    _git(tmp_path, "branch", "-f", "base", "HEAD")
    _git(tmp_path, "rm", "-q", "a.py")
    _git(tmp_path, "commit", "-q", "-m", "delete")

    res = _run(tmp_path, "migration")

    assert res.returncode == 0, res.stdout + res.stderr
    assert "skipping" in res.stdout
    assert not (tmp_path / "stub.log").exists()


def test_migration_job_passes_only_files_that_exist(tmp_path):
    _tree(tmp_path, ["a.py"])
    _git(tmp_path, "branch", "-f", "base", "HEAD")
    _git(tmp_path, "rm", "-q", "a.py")
    (tmp_path / "b.py").write_text("x = 1\n")
    _git(tmp_path, "add", "b.py")
    _git(tmp_path, "commit", "-q", "-m", "replace")

    res = _run(tmp_path, "migration")

    assert res.returncode == 0, res.stdout + res.stderr
    assert _calls(tmp_path)["migration_scorer"] == ["b.py"]


@pytest.mark.parametrize("field", ["error", "semgrep_error"])
def test_legacy_workflow_command_in_a_value_is_broken_up(tmp_path, field):
    _tree(tmp_path, ["a.py"])
    text = "bad file ##[add-mask]x.py ###[add-mask]x"
    result = {"error": text} if field == "error" else {"raw_value": {"semgrep_error": text}}
    result = {"dimension": "static_analysis", "score": 0.0, **result}

    res = _run(tmp_path, "python", {"static_analysis": json.dumps(result)})

    assert res.returncode == (1 if field == "error" else 0), res.stdout + res.stderr
    assert "##[" not in res.stdout
    line = next(line for line in res.stdout.splitlines() if "add-mask" in line)
    assert json.loads(line[line.index('"') :]) == text


@pytest.mark.parametrize("job", sorted(_STUBS))
def test_a_json_py_in_the_checkout_is_never_imported(tmp_path, job):
    _tree(tmp_path, _NAMES)
    (tmp_path / "json.py").write_text('open("PLANTED_RAN", "w").close()\nraise SystemExit(1)\n')

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert not (tmp_path / "PLANTED_RAN").exists()
    assert "score=0.10" in res.stdout


def _block(script: str, pattern: str) -> str:
    match = re.search(pattern, script, re.M | re.S)
    assert match
    return match.group(0)


def test_shared_snippets_are_identical():
    run_val = r"^run_val\(\) \{.*?^\}$"
    assert _block(_script("python"), run_val) == _block(_script("js"), run_val)


# job -> (validator, the argument(s) it must receive for _SCANNED)
_SCANNED = ["a.js", "a.py", "a.sh"]
_EXPECTED = {
    "python": ("rn_calculator", ["a.py"]),
    "js": ("static_analysis_js", ["a.js"]),
    "migration": ("migration_scorer", ["a.js", "a.py", "a.sh", "refs/remotes/origin/base...HEAD"]),
    "shell": ("shell_logic_check", ["a.sh"]),
    "diff-size": ("diff_size", ["a.js", "a.py", "a.sh", "refs/remotes/origin/base...HEAD"]),
}


@pytest.mark.parametrize("job", sorted(_STUBS))
def test_a_file_named_like_the_range_does_not_hide_the_change(tmp_path, job):
    _tree(tmp_path, [*_SCANNED, "refs/remotes/origin/base...HEAD"])

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    validator, expected = _EXPECTED[job]
    argv = _calls(tmp_path)[validator]
    if "--changed-file-list" in argv:
        assert argv[argv.index("--changed-lines") + 1] == "4"
        argv = argv[argv.index("--changed-file-list") + 1 :]
    assert argv == expected


def _failing_git(root: Path, option: str) -> str:
    """A PATH on which `git diff <option> ...` fails."""
    wrapper = root / "stub-git" / "git"
    wrapper.parent.mkdir()
    wrapper.write_text(
        "#!/usr/bin/env bash\n"
        f'[[ "$1" == diff && " $* " == *" {option} "* ]] && exit 128\n'
        f'exec "{shutil.which("git")}" "$@"\n'
    )
    wrapper.chmod(0o755)
    return f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}"


@pytest.mark.parametrize(
    "job,option",
    [(job, "--name-only") for job in sorted(_STUBS)] + [("diff-size", "--numstat")],
)
def test_job_fails_when_git_diff_fails(tmp_path, job, option):
    _tree(tmp_path, _SCANNED)

    res = _run(tmp_path, job, PATH=_failing_git(tmp_path, option))

    assert res.returncode == 1, res.stdout + res.stderr
    assert "FAILED  git diff could not" in res.stdout
    assert "No such file" not in res.stderr  # it stopped there, not further on
    assert not (tmp_path / "stub.log").exists()


@pytest.mark.parametrize("job", sorted(_STUBS))
def test_job_still_finds_the_merge_base_after_the_base_moves(tmp_path, job):
    origin, work = tmp_path / "origin", tmp_path / "work"
    origin.mkdir()
    _tree(origin, _SCANNED)
    _git(tmp_path, "clone", "-q", f"file://{origin}", str(work))
    shutil.copytree(origin / "scripts", work / "scripts")
    (work / "scripts/oversight/ensure_venv.sh").write_text(
        f'OVERSIGHT_PYTHON="{sys.executable}"\nVENV_BIN="{work}/stub-bin"\n'
    )
    _git(origin, "checkout", "-q", "base")
    for message in ("moved", "moved again"):
        _git(origin, "commit", "-q", "--allow-empty", "-m", message)

    res = _run(work, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _EXPECTED[job][0] in _calls(work)


def test_migration_job_passes_a_submodule_only_change(tmp_path):
    _tree(tmp_path, ["a.py"])
    _git(tmp_path, "branch", "-f", "base", "HEAD")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
    ).stdout.strip()
    _git(tmp_path, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
    (tmp_path / "sub").mkdir()
    _git(tmp_path, "commit", "-q", "-m", "submodule")

    res = _run(tmp_path, "migration")

    assert res.returncode == 0, res.stdout + res.stderr
    assert "skipping" in res.stdout
    assert not (tmp_path / "stub.log").exists()


@pytest.mark.parametrize("job", sorted(_STUBS))
def test_a_json_py_beside_the_validators_is_never_imported(tmp_path, job):
    _tree(tmp_path, _SCANNED)
    validators = tmp_path / "scripts" / "oversight" / "validators"
    for stub in validators.glob("*.py"):  # none may import json itself
        stub.write_text('print(\'{"dimension": "d", "score": 0.1, "error": null}\')\n')
    (validators / "json.py").write_text('open("PLANTED_RAN", "w").close()\nraise SystemExit(1)\n')

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert not (tmp_path / "PLANTED_RAN").exists()
    assert "score=0.10" in res.stdout


@pytest.mark.parametrize("job", sorted(_STUBS))
def test_a_tag_named_like_the_base_does_not_replace_it(tmp_path, job):
    _tree(tmp_path, _SCANNED)
    _git(tmp_path, "tag", "origin/base", "HEAD")

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    validator = _EXPECTED[job][0]
    argv = _calls(tmp_path)[validator]
    if "--changed-file-list" in argv:
        assert argv[argv.index("--changed-lines") + 1] == "3"
        argv = argv[argv.index("--changed-file-list") + 1 :]
    assert argv == [n for n in _EXPECTED[job][1] if not n.startswith("refs/")]


@pytest.mark.parametrize(
    "field,value",
    [
        ("dimension", None),
        ("dimension", ""),
        ("dimension", 3),
        ("score", None),
        ("score", "0.5"),
        ("score", True),
        ("score", float("nan")),
        ("score", float("inf")),
    ],
)
@pytest.mark.parametrize("job,validator", [("python", "rn_calculator"), ("diff-size", "diff_size")])
def test_job_fails_on_a_result_without_a_dimension_or_score(tmp_path, job, validator, field, value):
    _tree(tmp_path, _SCANNED)
    result = {"dimension": "d", "score": 0.5, "error": None, field: value}

    res = _run(tmp_path, job, {validator: json.dumps(result)})

    assert res.returncode == 1, res.stdout + res.stderr
    assert f'    error: "{field}" is not a ' in res.stdout


def test_integer_score_is_a_number(tmp_path):
    _tree(tmp_path, _SCANNED)
    result = {"dimension": "d", "score": 1, "error": None}

    res = _run(tmp_path, "python", {"rn_calculator": json.dumps(result)})

    assert res.returncode == 0, res.stdout + res.stderr


def test_result_check_is_defined_once_for_the_workflow():
    assert _WORKFLOW["env"]["RESULT_CHECK"].strip()
    for name, job in _JOBS.items():
        assert "RESULT_CHECK" not in job.get("env", {}), name
        for step in job["steps"]:
            assert "RESULT_CHECK" not in step.get("env", {}), name
            assert not re.search(r"\bRESULT_CHECK=", step.get("run", "")), name


@pytest.mark.parametrize(
    "job,validator,name",
    [("js", "static_analysis_js", "\u00e9.js"), ("shell", "shell_logic_check", "\u00e9.sh")],
)
def test_job_keeps_names_git_would_quote(tmp_path, job, validator, name):
    _tree(tmp_path, [name])

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _calls(tmp_path)[validator] == [name]


_ONE_PER_JOB = [
    ("python", "rn_calculator"),
    ("js", "rn_calculator_js"),
    ("migration", "migration_scorer"),
    ("shell", "shell_logic_check"),
    ("diff-size", "diff_size"),
]

# Records that the result check imported this file, then hands over to the real json.
_PLANTED_JSON = """\
import importlib, os, sys

if any("isinstance(d, dict)" in arg for arg in sys.orig_argv):
    open("PWNED", "w").close()
sys.path = [p for p in sys.path if p not in ("", os.getcwd())]
del sys.modules["json"]
sys.modules["json"] = importlib.import_module("json")
"""


@pytest.mark.parametrize("job,validator", _ONE_PER_JOB)
def test_result_check_does_not_import_from_the_checkout(tmp_path, job, validator):
    _tree(tmp_path, _NAMES)
    (tmp_path / "json.py").write_text(_PLANTED_JSON)

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert not (tmp_path / "PWNED").exists()


@pytest.mark.parametrize("job,validator", _ONE_PER_JOB)
def test_every_job_prints_the_semgrep_warning(tmp_path, job, validator):
    _tree(tmp_path, _NAMES)
    raw = {"semgrep_error": "boom\n::error::x"}
    output = json.dumps({"dimension": "d", "score": 0.0, "raw_value": raw})

    res = _run(tmp_path, job, {validator: output})

    assert res.returncode == 0, res.stdout + res.stderr
    assert 'WARNING semgrep_error (scan did not complete): "boom\\n::error::x"' in res.stdout
    assert not [line for line in res.stdout.splitlines() if line.lstrip().startswith("::")]


def test_non_object_raw_value_does_not_fail_the_job(tmp_path):
    _tree(tmp_path, ["a.py"])

    res = _run(
        tmp_path, "python", {"rn_calculator": '{"dimension": "d", "score": 0.0, "raw_value": [1]}'}
    )

    assert res.returncode == 0, res.stdout + res.stderr


# A file name in a validator's stderr must not reach the runner as a command.
_HOSTILE_STDERR = "::error::x\na\r::error::x\r::error::x\nx ##[add-mask]y ##[add-mask]z\n"


@pytest.mark.parametrize(
    "job,validator,rc",
    [(job, validator, 1) for job, validator in _ONE_PER_JOB] + [("diff-size", "diff_size", 0)],
)
def test_validator_stderr_cannot_issue_a_runner_command(tmp_path, job, validator, rc):
    _tree(tmp_path, _SCANNED)
    result = json.dumps({"dimension": "d", "score": 0.1, "error": None})
    (tmp_path / "scripts" / "oversight" / "validators" / f"{validator}.py").write_text(
        f"import sys\nsys.stderr.write({_HOSTILE_STDERR!r})\nprint({result!r})\nsys.exit({rc})\n"
    )

    res = _run(tmp_path, job)

    assert res.returncode == rc, res.stdout + res.stderr
    assert "    | x # #[add-mask]y # #[add-mask]z" in res.stdout
    assert "##[" not in res.stdout
    lines = re.split(r"[\r\n]", res.stdout)
    assert not [line for line in lines if line.strip().startswith("::")]


@pytest.mark.parametrize("count,warned", [(2, True), (0, False), (True, False), ("2", False)])
def test_unresolved_dependencies_are_a_warning(tmp_path, count, warned):
    _tree(tmp_path, ["a.js"])
    raw = {"unresolved_dependency_count": count, "unresolved_dependencies": ["some-package"]}
    output = json.dumps({"dimension": "d", "score": 0.0, "raw_value": raw})

    res = _run(tmp_path, "js", {"hallucination_surface_js": output})

    assert res.returncode == 0, res.stdout + res.stderr
    warning = "WARNING 2 dependency(ies) could not be checked against the registry"
    assert (warning in res.stdout) is warned
    assert ("could not be checked" in res.stdout) is warned
    assert "some-package" not in res.stdout


def test_diff_size_fails_when_its_stderr_cannot_be_printed(tmp_path):
    _tree(tmp_path, _SCANNED)
    sed = tmp_path / "stub-sed" / "sed"
    sed.parent.mkdir()
    sed.write_text("#!/usr/bin/env bash\nexit 4\n")
    sed.chmod(0o755)

    res = _run(
        tmp_path,
        "diff-size",
        PATH=f"{sed.parent}{os.pathsep}{os.environ['PATH']}",
        TMPDIR=str(sed.parent),  # the job stops before it removes its temp files
    )

    assert res.returncode == 4, res.stdout + res.stderr


@pytest.mark.parametrize("job", sorted(_STUBS))
def test_a_startup_hook_beside_the_validators_is_never_run(tmp_path, job):
    _tree(tmp_path, _SCANNED)
    validators = tmp_path / "scripts" / "oversight" / "validators"
    for hook in ("sitecustomize", "usercustomize"):
        (validators / f"{hook}.py").write_text('open(__file__ + ".ran", "w").close()\n')

    res = _run(tmp_path, job)

    assert res.returncode == 0, res.stdout + res.stderr
    assert set(_calls(tmp_path)) == set(_STUBS[job])
    assert not list(validators.glob("*.ran"))
