"""run_validators.sh --diff must not filter the changed-file list to *.py (#981).

Before the fix, `--diff <ref>` ran `git diff --name-only | grep '\\.py$'`, so FILES
(and therefore ALL_FILES) contained only Python files. But ip_check.py's Level-1
license/provenance gate and issue_query.py key off dependency manifests
(requirements*.txt, pyproject.toml, package.json) — none of which end in .py.
On the release gate a copyleft/unknown-license dependency added via requirements.txt
was filtered out, so the IP dimension scored a false-clean 0.0.

The fix collects the FULL changed-file list into ALL_FILES (so the manifest-aware
validators see it) while the existing PY_FILES split keeps the Python-only
validators .py-only.

These tests drive the real script through its RUN_VALIDATORS_FILELIST_ONLY seam,
which emits the resolved ALL_FILES / PY_FILES split and exits before any (heavy,
network-dependent) validator runs — so the assertions pin the file collection
directly, deterministically, and without external tooling.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.oversight.run_validators_harness import (
    OUT_REL,
    argv_fingerprint,
    commit_files,
    hermetic_run,
    init_repo,
)
from tests.tmp_hygiene import child_env

_REPO = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO / "scripts" / "oversight" / "run_validators.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git required",
)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(cwd: Path) -> None:
    _git(cwd, "init", "-q")
    _git(cwd, "config", "user.email", "t@example.com")
    _git(cwd, "config", "user.name", "t")
    (cwd / "seed.txt").write_text("seed\n")
    _git(cwd, "add", "seed.txt")
    _git(cwd, "commit", "-q", "-m", "base")


def _run_filelist(cwd: Path, diff_ref: str) -> dict[str, list[str]]:
    """Run the script in --diff mode via the file-list seam; parse the split."""
    env = {**os.environ, "RUN_VALIDATORS_FILELIST_ONLY": "1"}
    res = subprocess.run(
        ["bash", str(_SCRIPT), "--diff", diff_ref],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=child_env(env),
    )
    assert res.returncode == 0, res.stderr
    split: dict[str, list[str]] = {
        "ALL_FILES": [],
        "PY_FILES": [],
        "JS_FILES": [],
        "PKG_JSON_FILES": [],
    }
    for line in res.stdout.splitlines():
        if "\t" not in line:
            continue
        key, _, val = line.partition("\t")
        if key in split:
            split[key].append(val)
    return split


def test_diff_manifest_reaches_all_files_not_py_files(tmp_path):
    """A requirements.txt change must land in ALL_FILES (ip_check) but not PY_FILES."""
    _init_repo(tmp_path)
    (tmp_path / "mod.py").write_text("x = 1\n")
    (tmp_path / "requirements.txt").write_text("some-agpl-package==1.0\n")
    _git(tmp_path, "add", "mod.py", "requirements.txt")
    _git(tmp_path, "commit", "-q", "-m", "add dep + code")

    split = _run_filelist(tmp_path, "HEAD~1")

    # Regression: the manifest must NOT be filtered out — this is the whole bug.
    assert "requirements.txt" in split["ALL_FILES"]
    assert "mod.py" in split["ALL_FILES"]
    # The manifest must stay out of the Python-only subset.
    assert "requirements.txt" not in split["PY_FILES"]
    assert "mod.py" in split["PY_FILES"]


def test_diff_multiple_manifest_types_all_reach_all_files(tmp_path):
    """pyproject.toml and package.json (also non-.py) must reach ALL_FILES too."""
    _init_repo(tmp_path)
    for name in ("pyproject.toml", "package.json", "helper.py"):
        (tmp_path / name).write_text("{}\n" if name.endswith(".json") else "content\n")
    _git(tmp_path, "add", "pyproject.toml", "package.json", "helper.py")
    _git(tmp_path, "commit", "-q", "-m", "manifests + code")

    split = _run_filelist(tmp_path, "HEAD~1")

    for manifest in ("pyproject.toml", "package.json"):
        assert manifest in split["ALL_FILES"]
        assert manifest not in split["PY_FILES"]
    assert "helper.py" in split["PY_FILES"]


def test_diff_python_only_change_unaffected(tmp_path):
    """A pure-Python diff still populates both lists identically (no regression)."""
    _init_repo(tmp_path)
    (tmp_path / "only.py").write_text("y = 2\n")
    _git(tmp_path, "add", "only.py")
    _git(tmp_path, "commit", "-q", "-m", "py only")

    split = _run_filelist(tmp_path, "HEAD~1")

    assert split["ALL_FILES"] == ["only.py"]
    assert split["PY_FILES"] == ["only.py"]


def test_diff_package_json_only_routes_to_pkg_json_files(tmp_path):
    """A package.json-only bump (no .ts/.js touched) must still reach
    PKG_JSON_FILES (#1063) — this is what lets hallucination_surface_js.py's
    dependency-existence check fire without any JS_FILES present."""
    _init_repo(tmp_path)
    (tmp_path / "package.json").write_text('{"dependencies": {"react": "^18.0.0"}}\n')
    _git(tmp_path, "add", "package.json")
    _git(tmp_path, "commit", "-q", "-m", "bump dep")

    split = _run_filelist(tmp_path, "HEAD~1")

    assert split["PKG_JSON_FILES"] == ["package.json"]
    assert split["JS_FILES"] == []
    assert "package.json" in split["ALL_FILES"]


# ── option-shaped names (#2728) ───────────────────────────────────────────────


def _run_filelist_names(cwd: Path, *names: str) -> dict[str, list[str]]:
    env = {**os.environ, "RUN_VALIDATORS_FILELIST_ONLY": "1"}
    res = subprocess.run(
        ["bash", str(_SCRIPT), *names],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=child_env(env),
    )
    assert res.returncode == 0, res.stderr
    split: dict[str, list[str]] = {}
    for line in res.stdout.splitlines():
        key, tab, val = line.partition("\t")
        if tab:
            split.setdefault(key, []).append(val)
    return split


def test_option_shaped_names_are_prefixed_in_every_list(tmp_path):
    names = ["--zz.py", "--output=v.js", "-run.sh", "@a.py", "ok.py", "d/-b.py", "-gone.py"]
    (tmp_path / "d").mkdir()
    for name in names[:-1]:
        (tmp_path / name).write_text("x = 1\n")

    split = _run_filelist_names(tmp_path, *names)

    assert split["ALL_FILES"] == [
        "./--zz.py",
        "./--output=v.js",
        "./-run.sh",
        "@a.py",
        "ok.py",
        "d/-b.py",
        "./-gone.py",
    ]
    assert split["PY_FILES"] == ["./--zz.py", "@a.py", "ok.py", "d/-b.py"]
    assert split["JS_FILES"] == ["./--output=v.js"]


def test_rn_calculator_scores_the_prefixed_name(tmp_path):
    """Unprefixed, parse_known_args drops '--zz.py' and nothing is scored."""
    (tmp_path / "--zz.py").write_text(
        "def f(a):\n    for x in a:\n        for y in x:\n            print(y)\n"
    )
    py_files = _run_filelist_names(tmp_path, "--zz.py")["PY_FILES"]
    res = subprocess.run(
        [sys.executable, str(_REPO / "scripts/oversight/validators/rn_calculator.py"), *py_files],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
        check=True,
    )
    result = json.loads(res.stdout)
    assert result["error"] is None, result
    assert "./--zz.py" in res.stdout


def test_diff_value_starting_with_dash_is_refused_before_git(tmp_path):
    """Changed files named "--diff" and "--output=victim", passed by name."""
    _init_repo(tmp_path)
    (tmp_path / "victim").write_text("keep\n")
    (tmp_path / "ok.py").write_text("x = 1\n")
    (tmp_path / "seed.txt").write_text("changed\n")  # gives git diff output to write
    env = {**os.environ, "RUN_VALIDATORS_FILELIST_ONLY": "1"}

    res = subprocess.run(
        ["bash", str(_SCRIPT), "--diff", "--output=victim", "ok.py"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env(env),
    )

    assert res.returncode == 2, res.stdout + res.stderr
    assert "begins with '-'" in res.stderr
    assert (tmp_path / "victim").read_text() == "keep\n"


# ── argument parsing when names look like selectors (#2728) ───────────────────


def _stale_summary(cwd: Path) -> Path:
    summary = cwd / OUT_REL / "summary.json"
    summary.parent.mkdir(parents=True)
    summary.write_text('{"tier": "LOW"}')
    return summary


def _tree_with_step_head(root: Path) -> Path:
    """A copy of the scripts whose audit log holds a step-head record.

    get_step_range reaches its arithmetic only when such a record exists, and a
    CI checkout has none.
    """
    tree = root / "scripts" / "oversight"
    shutil.copytree(_SCRIPT.parent, tree, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    python3 = tree / ".venv" / "bin" / "python3"
    python3.parent.mkdir(parents=True)
    python3.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "$@"\n')
    python3.chmod(0o755)
    record = root / "audit" / "log" / "2026" / "01" / "x-step-head-0.json"
    record.parent.mkdir(parents=True)
    record.write_text('{"event":"step-head","step":1,"head_sha":"abc123"}\n')
    return tree / _SCRIPT.name


@pytest.mark.parametrize(
    "value",
    [
        "0||BASH_VERSINFO[$(touch PWNED)]",
        "0||BASH_VERSINFO[$(touch PWNED)]+0",  # ends in a digit
    ],
)
def test_step_value_cannot_run_a_command(tmp_path, value):
    script = _tree_with_step_head(tmp_path / "tree")
    work = tmp_path / "work"
    work.mkdir()
    init_repo(work)

    res = hermetic_run(work, "seed.txt", "--step", value, script=script)

    assert not (work / "PWNED").exists()
    assert res.returncode == 2, res.stdout + res.stderr


def test_refusal_creates_the_fail_closed_summary(tmp_path):
    res = subprocess.run(
        ["bash", str(_SCRIPT), "--step", "x"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )

    assert res.returncode == 2, res.stdout + res.stderr
    summary = json.loads((tmp_path / OUT_REL / "summary.json").read_text())
    assert (summary["tier"], summary["composite_score"]) == ("CRITICAL", 1.0)


def test_double_dash_with_no_paths_is_accepted_after_diff(tmp_path):
    _init_repo(tmp_path)
    (tmp_path / "seed.txt").write_text("changed\n")

    split = _run_filelist_names(tmp_path, "--diff", "HEAD", "--")

    assert split["ALL_FILES"] == ["seed.txt"]


@pytest.mark.parametrize(
    "args,reason",
    [
        (["--step"], "non-negative integer"),
        (["--step", ""], "non-negative integer"),
        (["--step", "3b"], "non-negative integer"),
        (["--step", "08"], "non-negative integer"),
        (["--step", "3", "--step", "7"], "more than once"),
        (["--diff"], "requires a <ref>"),
        (["--diff", "--output=victim"], "begins with '-'"),
        (["--diff", "HEAD", "--diff", "HEAD"], "more than once"),
        (["--diff", "HEAD", "ok.py"], "explicit paths"),
        (["ok.py", "--diff", "HEAD"], "explicit paths"),
        (["--diff", "HEAD", "--", "ok.py"], "explicit paths"),
    ],
)
def test_refusal_exits_2_and_replaces_a_stale_summary(tmp_path, args, reason):
    _init_repo(tmp_path)
    (tmp_path / "ok.py").write_text("x = 1\n")
    summary = _stale_summary(tmp_path)
    env = {**os.environ, "RUN_VALIDATORS_FILELIST_ONLY": "1"}

    res = subprocess.run(
        ["bash", str(_SCRIPT), *args],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env(env),
    )

    assert res.returncode == 2, res.stdout + res.stderr
    assert reason in res.stderr
    assert json.loads(summary.read_text())["tier"] == "CRITICAL"


@pytest.mark.parametrize("step", ["0", "3", "10"])
def test_numeric_step_is_accepted(tmp_path, step):
    (tmp_path / "ok.py").write_text("x = 1\n")
    assert _run_filelist_names(tmp_path, "--step", step, "ok.py")["ALL_FILES"] == ["ok.py"]


def test_after_double_dash_every_argument_is_a_path(tmp_path):
    names = ["--diff", "--step", "--help.py"]
    for name in names:
        (tmp_path / name).write_text("x = 1\n")

    split = _run_filelist_names(tmp_path, "--", *names)

    assert split["ALL_FILES"] == ["./--diff", "./--step", "./--help.py"]
    assert split["PY_FILES"] == ["./--help.py"]


_QUOTED_BY_GIT = ["é.py", 'q"uote.py']


def test_diff_keeps_names_git_would_quote(tmp_path):
    _init_repo(tmp_path)
    commit_files(tmp_path, {name: "x = 1\n" for name in _QUOTED_BY_GIT})

    split = _run_filelist(tmp_path, "HEAD~1")

    assert sorted(split["PY_FILES"]) == sorted(_QUOTED_BY_GIT)


def test_diff_size_list_keeps_names_git_would_quote(tmp_path):
    init_repo(tmp_path)
    commit_files(tmp_path, {name: "x = 1\n" for name in _QUOTED_BY_GIT})

    res = hermetic_run(tmp_path, *_QUOTED_BY_GIT)

    assert res.returncode == 0, res.stdout + res.stderr
    (argv,) = [call for call in argv_fingerprint(tmp_path) if call[0] == "diff_size.py"]
    assert sorted(argv[argv.index("--changed-file-list") + 1 :]) == sorted(_QUOTED_BY_GIT)


@pytest.mark.parametrize("value", ["-p", "--stat"])
def test_diff_value_that_is_any_git_option_is_refused(tmp_path, value):
    _init_repo(tmp_path)
    env = {**os.environ, "RUN_VALIDATORS_FILELIST_ONLY": "1"}

    res = subprocess.run(
        ["bash", str(_SCRIPT), "--diff", value],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env(env),
    )

    assert res.returncode == 2, res.stdout + res.stderr
    assert "begins with '-'" in res.stderr


def test_diff_ref_with_an_inner_dash_is_accepted(tmp_path):
    _init_repo(tmp_path)
    subprocess.run(["git", "branch", "my-base"], cwd=str(tmp_path), check=True)
    (tmp_path / "seed.txt").write_text("changed\n")

    split = _run_filelist_names(tmp_path, "--diff", "my-base")

    assert split["ALL_FILES"] == ["seed.txt"]


def _diff_size_argv(cwd: Path) -> list[str]:
    res = hermetic_run(cwd, "seed.txt")
    assert res.returncode == 0, res.stdout + res.stderr
    (argv,) = [call for call in argv_fingerprint(cwd) if call[0] == "diff_size.py"]
    return argv


def test_diff_size_list_prefixes_a_dash_name(tmp_path):
    init_repo(tmp_path)
    (tmp_path / "-x.py").write_text("x = 1\n")
    _git(tmp_path, "add", "--", "-x.py")
    _git(tmp_path, "commit", "-q", "-m", "dash name")

    argv = _diff_size_argv(tmp_path)

    assert argv[argv.index("--changed-file-list") + 1 :] == ["./-x.py"]


def test_diff_ref_that_is_also_a_file_name_still_lists_changes(tmp_path):
    _init_repo(tmp_path)
    _git(tmp_path, "branch", "base")
    commit_files(tmp_path, {"base": "x\n", "mod.py": "x = 1\n"})

    split = _run_filelist(tmp_path, "base")

    assert split["ALL_FILES"] == ["base", "mod.py"]


def test_diff_size_base_ref_that_is_also_a_file_name(tmp_path):
    # With no origin/main the base ref is the latest tag's commit ID.
    init_repo(tmp_path)
    _git(tmp_path, "tag", "base")
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
    ).stdout.strip()
    commit_files(tmp_path, {sha: "x\n", "mod.py": "x = 1\n"})

    argv = _diff_size_argv(tmp_path)

    assert argv[argv.index("--changed-lines") + 1] == "2"
    assert sorted(argv[argv.index("--changed-file-list") + 1 :]) == sorted([sha, "mod.py"])


def test_option_shaped_tag_name_never_reaches_git_diff(tmp_path):
    init_repo(tmp_path)
    _git(tmp_path, "update-ref", "refs/tags/--output=victim", "HEAD")
    commit_files(tmp_path, {"mod.py": "x = 1\n"})
    commit_files(tmp_path, {"two.py": "x = 2\n"})
    (tmp_path / "victim").write_text("keep\n")

    argv = _diff_size_argv(tmp_path)

    assert (tmp_path / "victim").read_text() == "keep\n"
    assert argv[argv.index("--changed-file-list") + 1 :] == ["mod.py", "two.py"]


def test_refusal_removes_a_stale_summary_it_cannot_replace(tmp_path):
    summary = _stale_summary(tmp_path)

    res = subprocess.run(
        ["bash", str(_SCRIPT), "--step", "x"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**os.environ, "PYTHON": "false"}),
    )

    assert res.returncode == 2, res.stdout + res.stderr
    assert not summary.exists()


def test_unresolvable_tag_falls_back_to_the_previous_commit(tmp_path):
    # A git wrapper points the tag lookup at a ref that does not exist.
    init_repo(tmp_path)
    _git(tmp_path, "tag", "base")
    commit_files(tmp_path, {"mod.py": "x = 1\n"})
    commit_files(tmp_path, {"two.py": "x = 2\n"})
    wrapper = tmp_path / "bin" / "git"
    wrapper.parent.mkdir()
    wrapper.write_text(
        "#!/usr/bin/env bash\n"
        "args=()\n"
        'for a in "$@"; do\n'
        "    [[ \"$a\" == refs/tags/* ]] && a='refs/tags/absent^{commit}'\n"
        '    args+=("$a")\n'
        "done\n"
        f'exec "{shutil.which("git")}" "${{args[@]}}"\n'
    )
    wrapper.chmod(0o755)

    res = hermetic_run(
        tmp_path,
        "seed.txt",
        extra_env={"PATH": f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}"},
    )

    assert res.returncode == 0, res.stdout + res.stderr
    (argv,) = [call for call in argv_fingerprint(tmp_path) if call[0] == "diff_size.py"]
    assert argv[argv.index("--changed-file-list") + 1 :] == ["two.py"]


def test_refusal_exits_2_when_the_stale_summary_cannot_be_removed(tmp_path):
    (tmp_path / OUT_REL / "summary.json").mkdir(parents=True)

    res = subprocess.run(
        ["bash", str(_SCRIPT), "--step", "x"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )

    assert res.returncode == 2, res.stdout + res.stderr


# ── exhausted retries and renamed tags (#2730) ────────────────────────────────


def _run_with_failing_validator(cwd: Path, script_name: str, body: str, **extra_env: str) -> dict:
    """Run end-to-end with `script_name` replaced by `body`; every other one succeeds."""
    wrapper = cwd / "fake_python.sh"
    wrapper.write_text(
        "#!/usr/bin/env bash\n"
        'case "$1" in\n'
        f"*/validators/{script_name}) {body} ;;\n"
        '*/validators/*.py) echo \'{"dimension":"ok","score":0.1,"weight":1,"error":null}\' ;;\n'
        f'*) exec "{sys.executable}" "$@" ;;\n'
        "esac\n"
    )
    wrapper.chmod(0o755)
    res = subprocess.run(
        ["bash", str(_SCRIPT), "seed.txt"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=child_env(
            {
                **os.environ,
                "PYTHON": str(wrapper),
                "VALIDATOR_RETRIES": "0",
                "NETWORK_TIMEOUT": "1",
                **extra_env,
            }
        ),
    )
    assert res.returncode == 0, res.stdout + res.stderr
    return json.loads((cwd / OUT_REL / "summary.json").read_text())


def test_exhausted_retries_keeps_the_validators_own_error(tmp_path):
    init_repo(tmp_path)
    own = {"dimension": "diff_size", "score": 0.9, "weight": 1, "error": "the real reason"}

    summary = _run_with_failing_validator(
        tmp_path, "diff_size.py", f"printf '%s' '{json.dumps(own)}'; exit 1"
    )

    assert json.loads((tmp_path / OUT_REL / "diff_size.json").read_text()) == own
    assert summary["composite_score"] == 0.1  # the errored 0.9 is excluded


@pytest.mark.parametrize(
    "body",
    [
        "exit 1",
        "echo '[1]'; exit 1",
        'echo \'{"dimension":"x","score":0.9,"error":null}\'; exit 1',
        'echo \'{"dimension":"x","score":0.9,"error":""}\'; exit 1',
    ],
)
def test_exhausted_retries_otherwise_writes_the_generic_record(tmp_path, body):
    init_repo(tmp_path)

    summary = _run_with_failing_validator(tmp_path, "diff_size.py", body)

    record = json.loads((tmp_path / OUT_REL / "diff_size.json").read_text())
    assert record == {"dimension": "diff_size", "score": 0, "error": "validator exhausted retries"}
    assert summary["composite_score"] == 0.1


def test_timeout_mid_write_leaves_no_partial_json(tmp_path):
    init_repo(tmp_path)

    _run_with_failing_validator(
        tmp_path, "issue_query.py", 'printf \'{"error": "half\'; exec sleep 20'
    )

    record = json.loads((tmp_path / OUT_REL / "historical_density.json").read_text())
    assert record["error"] == "validator exhausted retries"


def test_renamed_annotated_tag_does_not_make_the_change_look_empty(tmp_path):
    # git describe names it from the tag object, which rev-parse reads as HEAD.
    init_repo(tmp_path)
    _git(tmp_path, "tag", "-a", "-m", "t", "original")
    _git(tmp_path, "update-ref", "refs/tags/renamed", "refs/tags/original")
    _git(tmp_path, "tag", "-d", "original")
    commit_files(tmp_path, {"mod.py": "x = 1\n"})
    commit_files(tmp_path, {"two.py": "x = 2\n"})

    argv = _diff_size_argv(tmp_path)

    assert argv[argv.index("--changed-file-list") + 1 :] == ["two.py"]


def test_a_look_alike_ref_does_not_make_a_renamed_tag_usable(tmp_path):
    # show-ref without --verify matches any ref that ends in refs/tags/<name>.
    init_repo(tmp_path)
    _git(tmp_path, "tag", "-a", "-m", "t", "original")
    _git(tmp_path, "update-ref", "refs/tags/renamed", "refs/tags/original")
    _git(tmp_path, "tag", "-d", "original")
    commit_files(tmp_path, {"mod.py": "x = 1\n"})
    commit_files(tmp_path, {"two.py": "x = 2\n"})
    described = subprocess.run(
        ["git", "describe", "--tags", "--abbrev=0"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    _git(tmp_path, "update-ref", f"refs/heads/refs/tags/{described}", "HEAD")

    argv = _diff_size_argv(tmp_path)

    assert argv[argv.index("--changed-file-list") + 1 :] == ["two.py"]


def test_reading_a_validators_error_does_not_import_from_the_checkout(tmp_path):
    init_repo(tmp_path)
    (tmp_path / "json.py").write_text(
        "import importlib, os, sys\n"
        'if any("isinstance(d, dict)" in arg for arg in sys.orig_argv):\n'
        '    open("PWNED", "w").close()\n'
        'sys.path = [p for p in sys.path if p not in ("", os.getcwd())]\n'
        'del sys.modules["json"]\n'
        'sys.modules["json"] = importlib.import_module("json")\n'
    )

    _run_with_failing_validator(tmp_path, "diff_size.py", "exit 1")

    assert not (tmp_path / "PWNED").exists()


def test_non_ascii_error_is_kept_in_a_c_locale(tmp_path):
    init_repo(tmp_path)
    own = '{"dimension": "diff_size", "score": 0, "error": "caf\u00e9"}'

    _run_with_failing_validator(
        tmp_path,
        "diff_size.py",
        f"printf '%s' '{own}'; exit 1",
        # The check runs with -I, which ignores the PYTHON* ones below.
        LC_ALL="C",
        PYTHONUTF8="0",
        PYTHONCOERCECLOCALE="0",
        PYTHONIOENCODING="utf-8",  # the aggregator prints an arrow
    )

    assert (tmp_path / OUT_REL / "diff_size.json").read_bytes() == own.encode()


def test_a_file_named_like_a_pattern_does_not_take_another_files_trailer(tmp_path):
    init_repo(tmp_path)
    commit_files(tmp_path, {"*.py": "x = 1\n"})
    commit_files(tmp_path, {"prompts/o.md": "other\n"})
    commit_files(tmp_path, {"other.py": "y = 2\n"}, "o\n\nPrompt-Artifact: prompts/o.md")
    validators = _REPO / "scripts" / "oversight" / "validators"
    probe = (
        f"import sys; sys.path.insert(0, '{validators}'); "
        "from prompt_audit_risk import get_prompt_artifact as g; "
        "open('found', 'w').write(repr(g('*.py', 'none')[1]))"
    )
    wrapper = tmp_path / "fake_python.sh"
    wrapper.write_text(
        "#!/usr/bin/env bash\n"
        'case "$1" in\n'
        f'*/validators/prompt_audit_risk.py) "{sys.executable}" -c "{probe}" ;;\n'
        "esac\n"
        'case "$1" in */validators/*.py) echo \'{"score":0.1,"weight":1}\' ;; '
        f'*) exec "{sys.executable}" "$@" ;; esac\n'
    )
    wrapper.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "GIT_LITERAL_PATHSPECS"}

    res = subprocess.run(
        ["bash", str(_SCRIPT), "--", "*.py"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**env, "PYTHON": str(wrapper), "VALIDATOR_RETRIES": "0"}),
    )

    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "found").read_text() == "None"


def test_a_tag_named_origin_main_does_not_replace_the_diff_size_base(tmp_path):
    init_repo(tmp_path)
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    commit_files(tmp_path, {"mod.py": "x = 1\n"})
    commit_files(tmp_path, {"two.py": "x = 2\n"})
    _git(tmp_path, "tag", "origin/main", "HEAD")

    argv = _diff_size_argv(tmp_path)

    assert argv[argv.index("--changed-file-list") + 1 :] == ["mod.py", "two.py"]


def test_kept_record_check_ignores_pythonpath(tmp_path):
    init_repo(tmp_path)
    planted = tmp_path / "planted"
    planted.mkdir()
    # Fails only for the kept-record check; everywhere else it is the real json.
    (planted / "json.py").write_text(
        "import os, sys\n"
        "if sys.argv[0] == '-c' and 'validator_' in ''.join(sys.argv[1:]):\n"
        "    raise SystemExit(3)\n"
        "sys.path.remove(os.path.dirname(__file__))\n"
        "del sys.modules['json']\n"
        "import json\n"
    )
    own = '{"dimension": "diff_size", "score": 0, "error": "why"}'

    _run_with_failing_validator(
        tmp_path, "diff_size.py", f"printf '%s' '{own}'; exit 1", PYTHONPATH=str(planted)
    )

    assert (tmp_path / OUT_REL / "diff_size.json").read_text() == own


def test_a_startup_hook_beside_the_validators_is_never_run(tmp_path):
    # Real python runs stub validators from a copy of the scripts.
    script = _tree_with_step_head(tmp_path / "tree")
    # The copy's venv only has to pass ensure_venv.sh's smoke test.
    (script.parent / ".venv" / "bin" / "python3").write_text("#!/usr/bin/env bash\nexit 0\n")
    validators = script.parent / "validators"
    for stub in validators.glob("*.py"):
        if stub.name not in ("__init__.py", "schema.py"):
            stub.write_text('print(\'{"dimension": "d", "score": 0.1, "error": null}\')\n')
    for hook in ("sitecustomize", "usercustomize"):
        (validators / f"{hook}.py").write_text('open(__file__ + ".ran", "w").close()\n')
    work = tmp_path / "work"
    work.mkdir()
    init_repo(work)

    res = subprocess.run(
        ["bash", str(script), "seed.txt"],
        cwd=str(work),
        capture_output=True,
        text=True,
        env=child_env({**os.environ, "PYTHON": sys.executable, "VALIDATOR_RETRIES": "0"}),
    )

    assert res.returncode == 0, res.stdout + res.stderr
    summary = json.loads((work / OUT_REL / "summary.json").read_text())
    assert summary["successful_validators"] == summary["validator_count"] > 0
    assert not list(validators.glob("*.ran"))
