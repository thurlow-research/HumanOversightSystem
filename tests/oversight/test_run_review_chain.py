"""run_review_chain.sh: changed file names reach the validators as paths (#2730).

The script is copied into a temporary repo next to a stub run_validators.sh that
records its argv. Only the LOW tier is used, so no reviewer CLI is ever run.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.oversight.run_validators_harness import OUT_REL, commit_files, hermetic_run, init_repo
from tests.tmp_hygiene import child_env

_REPO = Path(__file__).resolve().parents[2]
_NAMES = ["--diff", "--step", "-x.py", "3", "\u00e9.py"]  # git's sort order

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git required",
)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _tree(root: Path, validators: str = "") -> None:
    (root / "scripts" / "oversight").mkdir(parents=True)
    shutil.copy2(_REPO / "scripts" / "run_review_chain.sh", root / "scripts")
    (root / "scripts" / "oversight" / "run_validators.sh").write_text(
        "#!/usr/bin/env bash\nprintf '%s\\0' \"$@\" > argv.bin\n" + validators
    )
    (root / "scripts" / "oversight" / "run_validators.sh").chmod(0o755)


def _changed_names(root: Path) -> None:
    for name in _NAMES:
        (root / name).write_text("x = 1\n")
    _git(root, "add", "--", *_NAMES)
    _git(root, "commit", "-q", "-m", "names")


def _chain(root: Path, *args: str, env: dict[str, str] | None = None):
    return subprocess.run(
        ["bash", "scripts/run_review_chain.sh", "--tier", "LOW", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=child_env({**os.environ, **(env or {})}),
    )


def _argv(root: Path) -> list[str]:
    return (root / "argv.bin").read_bytes().decode().split("\0")[:-1]


@pytest.mark.parametrize("mode", ["--since-tag", "--since-main"])
def test_autodetected_names_follow_double_dash(tmp_path, mode):
    init_repo(tmp_path)
    _git(tmp_path, "tag", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    _changed_names(tmp_path)
    _tree(tmp_path)

    res = _chain(tmp_path, mode)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "5 changed file(s) detected" in res.stdout
    assert _argv(tmp_path) == ["--", *_NAMES]


def test_step_precedes_double_dash_and_explicit_names_follow(tmp_path):
    init_repo(tmp_path)
    _tree(tmp_path)

    res = _chain(tmp_path, "--step", "7", "--", *_NAMES)

    assert res.returncode == 0, res.stdout + res.stderr
    assert _argv(tmp_path) == ["--step", "7", "--", *_NAMES]


def test_option_shaped_names_do_not_choose_the_step(tmp_path):
    init_repo(tmp_path)
    _git(tmp_path, "tag", "base")
    _changed_names(tmp_path)
    real = tmp_path / "real"
    shutil.copytree(
        _REPO / "scripts" / "oversight",
        real / "scripts" / "oversight",
        ignore=shutil.ignore_patterns(".venv", "__pycache__"),
    )
    # The stub hands over to the real script, with every validator canned.
    hermetic_run(tmp_path, "seed.txt")  # installs the shim
    shutil.rmtree(tmp_path / OUT_REL)
    _tree(
        tmp_path,
        f'PYTHON="{tmp_path}/validator_python_shim.py" VALIDATOR_RETRIES=0 '
        f'exec bash "{_REPO}/scripts/oversight/run_validators.sh" "$@"\n',
    )

    res = _chain(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / OUT_REL / "summary.json").is_file()
    assert not (tmp_path / "signoffs").exists()


def test_failing_git_diff_is_not_an_empty_diff(tmp_path):
    init_repo(tmp_path)
    _git(tmp_path, "tag", "base")
    _changed_names(tmp_path)
    _tree(tmp_path)
    wrapper = tmp_path / "bin" / "git"
    wrapper.parent.mkdir()
    wrapper.write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$1" == diff ]] && exit 128\n'
        f'exec "{shutil.which("git")}" "$@"\n'
    )
    wrapper.chmod(0o755)

    res = _chain(tmp_path, env={"PATH": f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}"})

    assert res.returncode == 1, res.stdout + res.stderr
    assert "git diff failed" in res.stderr
    assert not (tmp_path / "argv.bin").exists()


def test_empty_range_warns_and_passes_no_files(tmp_path):
    init_repo(tmp_path)
    _git(tmp_path, "tag", "base")
    _tree(tmp_path)

    res = _chain(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "diff range was empty" in res.stdout
    assert _argv(tmp_path) == ["--"]


def test_renamed_annotated_tag_falls_back_to_the_previous_commit(tmp_path):
    init_repo(tmp_path)
    _git(tmp_path, "tag", "-a", "-m", "t", "original")
    _git(tmp_path, "update-ref", "refs/tags/renamed", "refs/tags/original")
    _git(tmp_path, "tag", "-d", "original")
    commit_files(tmp_path, {"mod.py": "x = 1\n"})
    commit_files(tmp_path, {"two.py": "x = 2\n"})
    _tree(tmp_path)

    res = _chain(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "falling back to HEAD~1..HEAD" in res.stdout
    assert _argv(tmp_path) == ["--", "two.py"]
