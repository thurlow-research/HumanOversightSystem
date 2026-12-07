"""#2429 S3 unit tests for bin/lib/pymod_runner.py (gap closure and mutation-kill tests).

test_pymod_runner_import_trust.py drives the runner as a subprocess. This file complements it:

- Pure and near-pure functions (`_check_interpreter`, `_tracked_set`, `_tracked_dirs`, the finder,
  the loader, the usage/refusal paths of `main`) are exercised in-process, so line coverage sees
  them. The module is loaded with `exec` and never run as `__main__`.
- Nothing here calls the real `_install_audit_hook`: it installs a permanent audit hook, so every
  test that needs a live hook runs the runner as a subprocess.

Closes the prompt-fidelity gaps G-1 (the audit hook cannot be installed), G-2 (the interpreter
check's base_prefix and sys.path branches) and G-4 (ls-files fails and the bash side treats the
checkout as untrusted, end to end through the real `_osr_phase` lines).

Coverage note: the audit hook's body runs with tracing disabled by the interpreter, so line
coverage can never see it; its behavior is pinned by the subprocess tests and the mutation pass.

Equivalent mutants (manual pass over bin/lib/pymod_runner.py; each yields identical observable
behavior, so no test can or should kill them):
- `[p if p else cwd for p in sys.path]` -> `[p for p in sys.path]`: realpath("") is the cwd.
- `_tracked_dirs`: dropping `parent not in dirs` only removes redundant re-walks of the same set.
- hook: dropping `if not isabs(path): path = join(getcwd(), path)`: realpath is already
  cwd-relative for a relative path.
- hook: dropping `path.endswith(".py")` from the refuse test: tracked_py holds only `.py` names.
- hook: dropping ".pyc" from the extra suffixes: it is already in all_suffixes().
- finder: dropping `if not top: return None`: an empty top falls through every branch to None.
"""

from __future__ import annotations

import json
import os
import py_compile
import shlex
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests.automation.test_hos_cron_isolated_python import _anchor, _commit, _git, _init_repo
from tests.automation.test_pymod_runner_import_trust import (
    HOS_CRON,
    RUNNER,
    UNTRACKED_CODE,
    _bash_trust_block,
    _env,
    _first_line,
    _function_body,
    _run_bash_trust_block,
    _run_runner,
    _trusted_bash,
    _trusted_py,
    _write,
)


def _load_runner() -> types.ModuleType:
    """Load the runner's functions without running it and without writing bytecode."""
    mod = types.ModuleType("pymod_runner_unit")
    mod.__file__ = str(RUNNER)
    exec(compile(RUNNER.read_text(), str(RUNNER), "exec"), mod.__dict__)
    return mod


r = _load_runner()


@pytest.fixture
def main_clone(tmp_path):
    """A clean checkout on main, level with origin/main, with one tracked package."""
    root = tmp_path / "clone"
    _write(root, "scripts/automation/lib/__init__.py", "")
    _write(root, "scripts/automation/lib/untracked_code.py", UNTRACKED_CODE.read_text())
    _write(root, "bootstrap/keep.sh", "#!/bin/sh\n")
    _init_repo(root)
    _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    _commit(root)
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return root


def _real(path: Path) -> Path:
    return Path(os.path.realpath(path))


# --------------------------------------------------------------------------------------------
# G-2: the interpreter-under-root check, every candidate source
# --------------------------------------------------------------------------------------------
class TestCheckInterpreter:
    @pytest.fixture
    def layout(self, tmp_path, monkeypatch):
        root = _real(tmp_path) / "root"
        outside = _real(tmp_path) / "outside"
        root.mkdir()
        outside.mkdir()
        monkeypatch.setattr(sys, "prefix", str(outside))
        monkeypatch.setattr(sys, "base_prefix", str(outside))
        monkeypatch.setattr(sys, "path", [str(outside)])
        monkeypatch.chdir(outside)
        return root, outside

    @staticmethod
    def _check(root: Path) -> None:
        r._check_interpreter(str(root), str(root) + "/")

    def test_control_everything_outside_the_root_passes(self, layout):
        self._check(layout[0])

    def test_sys_prefix_under_the_root_is_refused(self, layout, monkeypatch):
        root, _ = layout
        (root / "venv").mkdir()
        monkeypatch.setattr(sys, "prefix", str(root / "venv"))
        with pytest.raises(r._Refused, match="interpreter under repo root"):
            self._check(root)

    def test_sys_base_prefix_under_the_root_is_refused_on_its_own(self, layout, monkeypatch):
        root, _ = layout
        (root / "base").mkdir()
        monkeypatch.setattr(sys, "base_prefix", str(root / "base"))
        with pytest.raises(r._Refused, match="interpreter under repo root"):
            self._check(root)

    def test_a_sys_path_entry_under_the_root_is_refused(self, layout, monkeypatch):
        root, outside = layout
        (root / "lib").mkdir()
        monkeypatch.setattr(sys, "path", [str(outside), str(root / "lib")])
        with pytest.raises(r._Refused, match="interpreter under repo root"):
            self._check(root)

    def test_a_sys_path_entry_that_is_the_root_itself_is_refused(self, layout, monkeypatch):
        root, outside = layout
        monkeypatch.setattr(sys, "path", [str(root)])
        with pytest.raises(r._Refused):
            self._check(root)

    def test_a_prefix_that_is_the_root_itself_is_refused(self, layout, monkeypatch):
        root, _ = layout
        monkeypatch.setattr(sys, "prefix", str(root))
        with pytest.raises(r._Refused):
            self._check(root)

    def test_an_empty_sys_path_entry_means_the_cwd_and_a_cwd_under_the_root_is_refused(
        self, layout, monkeypatch
    ):
        root, _ = layout
        (root / "work").mkdir()
        monkeypatch.setattr(sys, "path", [""])
        monkeypatch.chdir(root / "work")
        with pytest.raises(r._Refused, match="interpreter under repo root"):
            self._check(root)

    def test_an_empty_sys_path_entry_with_a_cwd_outside_the_root_passes(self, layout, monkeypatch):
        monkeypatch.setattr(sys, "path", [""])
        self._check(layout[0])

    def test_a_sibling_directory_sharing_the_root_name_prefix_is_not_under_the_root(
        self, layout, monkeypatch
    ):
        root, _ = layout
        sibling = root.parent / (root.name + "2")
        sibling.mkdir()
        monkeypatch.setattr(sys, "prefix", str(sibling))
        monkeypatch.setattr(sys, "base_prefix", str(sibling))
        monkeypatch.setattr(sys, "path", [str(sibling)])
        self._check(root)

    def test_a_symlink_from_outside_into_the_root_is_resolved_and_refused(
        self, layout, monkeypatch
    ):
        root, outside = layout
        (root / "real").mkdir()
        (outside / "link").symlink_to(root / "real")
        monkeypatch.setattr(sys, "path", [str(outside / "link")])
        with pytest.raises(r._Refused):
            self._check(root)

    def test_a_non_string_sys_path_entry_is_ignored_not_a_crash(self, layout, monkeypatch):
        root, outside = layout
        monkeypatch.setattr(sys, "path", [str(outside), os.fsencode(root / "x"), 7, None])
        self._check(root)


# --------------------------------------------------------------------------------------------
# G-1: the audit hook cannot be installed
# --------------------------------------------------------------------------------------------
_NO_HOOK_DRIVER = """\
import sys, types
sys.dont_write_bytecode = True
runner, *rest = sys.argv[1:]
mod = types.ModuleType("pymod_runner_driver")
exec(compile(open(runner).read(), runner, "exec"), mod.__dict__)
def refuse_hook(callback):
    raise RuntimeError("audit hooks disabled")
sys.addaudithook = refuse_hook
sys.exit(mod.main(rest))
"""


@pytest.fixture
def mini(tmp_path):
    """A committed fake root with probes that report what the runner did to the process."""
    root = tmp_path / "root"
    _write(root, "pkg/__init__.py", "")
    _write(
        root,
        "pkg/echo.py",
        "import json, sys\n"
        "print(json.dumps({'name': __name__, 'argv': sys.argv, 'dwb': sys.dont_write_bytecode}))\n",
    )
    _write(root, "pkg/exit3.py", "import sys\nsys.exit(3)\n")
    _write(root, "pkg/assets/logo.json", "{}\n")  # a tracked directory with no .py in it
    _write(
        root,
        "pkg/probe.py",
        "import importlib, sys\n"
        "try:\n"
        "    print('OK', importlib.import_module(sys.argv[1]).__name__)\n"
        "except BaseException as e:\n"
        "    print('ERR', type(e).__name__)\n",
    )
    _write(
        root,
        "pkg/audit_probe.py",
        "import json, sys\n"
        "res = {}\n"
        "def fire(label, event, *args):\n"
        "    try:\n"
        "        sys.audit(event, *args)\n"
        "        res[label] = 'ok'\n"
        "    except BaseException as e:\n"
        "        res[label] = type(e).__name__ + ':' + str(e)\n"
        "for label, path in zip(sys.argv[1::2], sys.argv[2::2]):\n"
        "    fire(label, 'import', 'm', path, [], [], [])\n"
        "fire('nonstr', 'import', 'm', None, [], [], [])\n"
        "fire('otherevent', 'hos.unrelated', sys.argv[2])\n"
        "print(json.dumps(res))\n",
    )
    _write(root, "pkg/tracked_mod.py", "VALUE = 1\n")
    _write(
        root,
        "pkg/mark.py",
        "import os\nopen(os.environ['HOS_MARK'], 'a').write('x')\n",
    )
    _write(
        root,
        "pkg/forms.py",
        "import json, os, pathlib, sys\n"
        "res = {}\n"
        "makers = (('str', lambda p: p), ('bytes', os.fsencode), ('path', pathlib.Path))\n"
        "for label, make in makers:\n"
        "    for p in sys.argv[1:]:\n"
        "        try:\n"
        "            open(make(p)).close()\n"
        "            res[label + ':' + p] = 'ok'\n"
        "        except BaseException as e:\n"
        "            res[label + ':' + p] = type(e).__name__\n"
        "print(json.dumps(res))\n",
    )
    _init_repo(root)
    _commit(root)
    return root


class TestAuditHookNotInstalled:
    def test_g1_main_refuses_with_exit_78_when_the_hook_cannot_be_installed(self, mini, tmp_path):
        driver = tmp_path / "driver.py"
        driver.write_text(_NO_HOOK_DRIVER)
        proc = subprocess.run(
            [sys.executable, "-I", str(driver), str(RUNNER), str(mini), _anchor(mini), "pkg.mark"],
            cwd=mini,
            env=_env(tmp_path),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 78, proc.stdout + proc.stderr
        assert proc.stderr == "hos-pymod: REFUSED: audit hook not installed (RuntimeError)\n"
        assert not (tmp_path / "mark").exists(), "the module ran without the audit hook"

    def test_g1_self_check_also_refuses_without_the_hook(self, mini, tmp_path):
        driver = tmp_path / "driver.py"
        driver.write_text(_NO_HOOK_DRIVER)
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                str(driver),
                str(RUNNER),
                str(mini),
                _anchor(mini),
                "--self-check",
            ],
            cwd=mini,
            env=_env(tmp_path),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 78, proc.stdout + proc.stderr
        assert "audit hook not installed" in proc.stderr

    def test_g1_install_raises_refused_and_the_failure_type_is_named(self, monkeypatch):
        def boom(_cb):
            raise ValueError("nope")

        monkeypatch.setattr(sys, "addaudithook", boom)
        with pytest.raises(r._Refused) as exc:
            r._install_audit_hook("/nonexistent-root", "/nonexistent-root/", frozenset())
        assert str(exc.value) == "audit hook not installed (ValueError)"

    def test_g1_in_process_main_does_not_append_the_finder_or_run_the_module(
        self, mini, monkeypatch, tmp_path, capsys
    ):
        def boom(_cb):
            raise RuntimeError("nope")

        monkeypatch.setattr(sys, "addaudithook", boom)
        monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
        monkeypatch.setenv("HOS_MARK", str(tmp_path / "mark"))
        before = list(sys.meta_path)
        rc = r.main([str(mini), _anchor(mini), "pkg.mark"])
        assert rc == 78
        assert (
            "hos-pymod: REFUSED: audit hook not installed (RuntimeError)" in capsys.readouterr().err
        )
        assert sys.meta_path == before
        assert not (tmp_path / "mark").exists()


# --------------------------------------------------------------------------------------------
# main(): usage, argv hand-off, exit codes
# --------------------------------------------------------------------------------------------
class TestMain:
    @pytest.mark.parametrize("argv", [[], ["root"], ["root", "anchor"]])
    def test_too_few_arguments_is_a_usage_refusal(self, argv, capsys):
        assert r.main(argv) == 78
        err = capsys.readouterr().err
        assert err.startswith("hos-pymod: REFUSED: usage:")

    def test_two_arguments_through_the_real_cli_is_a_usage_refusal(self, mini):
        proc = subprocess.run(
            [sys.executable, "-I", str(RUNNER), str(mini), _anchor(mini)],
            cwd=mini,
            env=_env(mini.parent),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 78 and "usage" in proc.stderr, proc.stderr

    def test_the_module_runs_as_main_with_its_own_argv_and_no_bytecode(self, mini):
        proc = _run_runner(mini, "pkg.echo", "alpha", "--beta")
        assert proc.returncode == 0, proc.stderr
        out = json.loads(_first_line(proc))
        assert out["name"] == "__main__"
        assert out["argv"][0].endswith("/pkg/echo.py")
        assert out["argv"][1:] == ["alpha", "--beta"]
        assert out["dwb"] is True

    def test_a_module_with_no_args_gets_an_empty_argv_tail(self, mini):
        out = json.loads(_first_line(_run_runner(mini, "pkg.echo")))
        assert len(out["argv"]) == 1

    def test_the_modules_exit_code_is_the_process_exit_code(self, mini):
        assert _run_runner(mini, "pkg.exit3").returncode == 3

    def test_self_check_runs_no_module_and_exits_zero(self, mini):
        proc = _run_runner(mini, "--self-check")
        assert proc.returncode == 0 and proc.stdout == "" and proc.stderr == ""
        assert not (mini.parent / "mark").exists()

    def test_a_missing_module_is_not_swallowed(self, mini):
        proc = _run_runner(mini, "pkg.does_not_exist")
        assert proc.returncode != 0 and proc.returncode != 78
        assert "No module named" in proc.stderr


# --------------------------------------------------------------------------------------------
# _prepare: the anchor check precedes any hook or bytecode change
# --------------------------------------------------------------------------------------------
class TestAnchorValidation:
    @pytest.mark.parametrize(
        "anchor",
        [
            "",
            None,
            "g" * 40,
            "a" * 39,
            "a" * 41,
            "a" * 63,
            "a" * 65,
            "A" * 40,
            "a" * 40 + "\n",
            " " + "a" * 40,
            "a" * 40 + "x",
        ],
    )
    def test_a_malformed_anchor_is_refused_before_git_runs(self, tmp_path, anchor):
        with pytest.raises(r._Refused, match="anchor missing or malformed"):
            r._prepare(str(tmp_path), anchor)

    @pytest.mark.parametrize("anchor", ["a" * 40, "b" * 64])
    def test_both_object_name_widths_pass_the_syntax_check(self, mini, anchor):
        # No such object, so the failure is the ls-tree one, proving the anchor was accepted.
        with pytest.raises(r._Refused, match=r"tracked set unavailable \(git ls-tree rc="):
            r._prepare(str(mini), anchor)


# --------------------------------------------------------------------------------------------
# _tracked_set against real git and against a recording or misbehaving git on PATH
# --------------------------------------------------------------------------------------------
def _install_git_shim(tmp_path: Path, monkeypatch, body: str) -> None:
    real = shutil.which("git")
    assert real
    shimdir = tmp_path / "shimbin"
    shimdir.mkdir()
    shim = shimdir / "git"
    shim.write_text(body.replace("@REAL@", real))
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shimdir}:{os.environ['PATH']}")


class TestTrackedSet:
    def test_regular_files_only_and_posix_relative(self, tmp_path):
        root = _real(tmp_path) / "root"
        _write(root, "top.py", "")
        _write(root, "a/b/deep.py", "")
        _write(root, "a/data.json", "")
        _write(root, "space dir/é.py", "")
        script = _write(root, "run.sh", "#!/bin/sh\n")
        script.chmod(0o755)
        (root / "a" / "link.py").symlink_to("b/deep.py")
        _init_repo(root)
        _commit(root)
        got = r._tracked_set(str(root), _anchor(root))
        assert got == {"top.py", "a/b/deep.py", "a/data.json", "space dir/é.py", "run.sh"}

    def test_a_gitlink_submodule_entry_is_not_a_regular_file(self, tmp_path):
        root = _real(tmp_path) / "root"
        _write(root, "keep.py", "")
        _init_repo(root)
        _commit(root)
        _git(root, "update-index", "--add", "--cacheinfo", f"160000,{_anchor(root)},sub")
        _git(root, "commit", "-q", "-m", "gitlink")
        assert r._tracked_set(str(root), _anchor(root)) == {"keep.py"}

    def test_the_set_comes_from_the_anchor_commit_not_the_work_tree_or_index(self, tmp_path):
        root = _real(tmp_path) / "root"
        _write(root, "old.py", "")
        _init_repo(root)
        _commit(root)
        anchor = _anchor(root)
        _write(root, "staged.py", "")
        _git(root, "add", "staged.py")
        _write(root, "loose.py", "")
        assert r._tracked_set(str(root), anchor) == {"old.py"}

    def test_paths_are_repo_relative_even_when_root_is_a_subdirectory(self, tmp_path):
        root = _real(tmp_path) / "root"
        _write(root, "sub/inner.py", "")
        _write(root, "outer.py", "")
        _init_repo(root)
        _commit(root)
        assert r._tracked_set(str(root / "sub"), _anchor(root)) == {"sub/inner.py", "outer.py"}

    def test_an_unknown_anchor_is_refused_with_the_git_return_code(self, tmp_path):
        root = _real(tmp_path) / "root"
        _write(root, "a.py", "")
        _init_repo(root)
        _commit(root)
        with pytest.raises(r._Refused, match=r"^tracked set unavailable \(git ls-tree rc=128\)$"):
            r._tracked_set(str(root), "0" * 40)

    def test_git_missing_from_path_is_refused_and_names_the_error(self, tmp_path, monkeypatch):
        root = _real(tmp_path) / "root"
        root.mkdir()
        monkeypatch.setenv("PATH", str(tmp_path / "empty"))
        with pytest.raises(r._Refused, match=r"^tracked set unavailable \(FileNotFoundError\)$"):
            r._tracked_set(str(root), "a" * 40)

    def test_a_git_that_hangs_is_cut_off_by_the_timeout_and_refused(self, tmp_path, monkeypatch):
        root = _real(tmp_path) / "root"
        root.mkdir()
        _install_git_shim(tmp_path, monkeypatch, "#!/bin/sh\nexec sleep 5\n")
        monkeypatch.setattr(r, "_GIT_TIMEOUT", 0.3)
        with pytest.raises(r._Refused, match=r"^tracked set unavailable \(TimeoutExpired\)$"):
            r._tracked_set(str(root), "a" * 40)

    def test_the_exact_git_command_cwd_and_scrubbed_environment(self, tmp_path, monkeypatch):
        root = _real(tmp_path) / "root"
        _write(root, "a.py", "")
        _init_repo(root)
        _commit(root)
        rec = tmp_path / "rec.txt"
        _install_git_shim(
            tmp_path,
            monkeypatch,
            "#!/bin/sh\n"
            '{ printf "ARGV"; for a in "$@"; do printf " [%s]" "$a"; done; printf "\\n";'
            ' printf "PWD %s\\n" "$(pwd -P)"; env | grep -E "^(GIT_|GITLIKE=|HOS_KEEP=)" | sort; }'
            ' > "$HOS_REC"\n'
            'exec "@REAL@" "$@"\n',
        )
        monkeypatch.setenv("HOS_REC", str(rec))
        monkeypatch.setenv("HOS_KEEP", "yes")
        monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
        monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path / "elsewhere"))
        monkeypatch.setenv("GIT_REPLACE_REF_BASE", "refs/other/")
        monkeypatch.setenv("GITLIKE", "not-a-git-var")
        anchor = _anchor(root)
        assert r._tracked_set(str(root), anchor) == {"a.py"}
        lines = rec.read_text().splitlines()
        assert (
            lines[0] == f"ARGV [--no-replace-objects] [ls-tree] [-r] [-z] [--full-tree] [{anchor}]"
        )
        assert lines[1] == f"PWD {root}"
        # no GIT_* variable reached git; a look-alike name and an ordinary variable did
        assert lines[2:] == ["GITLIKE=not-a-git-var", "HOS_KEEP=yes"], lines

    @pytest.mark.parametrize(
        "output",
        [
            "garbage\\000",
            "100644 blob abc\\000",  # no tab
            "100644 blob\\tx.py\\000",  # two fields
            "100644 blob abc extra\\tx.py\\000",  # four fields
            "\\tx.py\\000",
        ],
    )
    def test_an_unparseable_ls_tree_record_is_refused(self, tmp_path, monkeypatch, output):
        root = _real(tmp_path) / "root"
        root.mkdir()
        _install_git_shim(tmp_path, monkeypatch, f"#!/bin/sh\nprintf '{output}'\n")
        with pytest.raises(r._Refused, match="^tracked set unparseable$"):
            r._tracked_set(str(root), "a" * 40)

    def test_modes_types_blank_records_and_non_utf8_names_in_ls_tree_output(
        self, tmp_path, monkeypatch
    ):
        root = _real(tmp_path) / "root"
        root.mkdir()
        out = (
            "\\000"  # a blank record is skipped, not parsed
            "100644 blob abc\\ta.py\\000"
            "100755 blob abc\\tb.sh\\000"
            "120000 blob abc\\tlink.py\\000"  # symlink
            "160000 commit abc\\tsub\\000"  # gitlink
            "100644 tree abc\\tnotblob\\000"  # right mode, wrong object type
            "100644 blob abc\\t\\377.py\\000"  # not UTF-8: round-trips through fsdecode
            "\\000"
        )
        _install_git_shim(tmp_path, monkeypatch, f"#!/bin/sh\nprintf '{out}'\n")
        assert r._tracked_set(str(root), "a" * 40) == {"a.py", "b.sh", os.fsdecode(b"\xff.py")}

    def test_empty_output_is_an_empty_set(self, tmp_path, monkeypatch):
        root = _real(tmp_path) / "root"
        root.mkdir()
        _install_git_shim(tmp_path, monkeypatch, "#!/bin/sh\nexit 0\n")
        assert r._tracked_set(str(root), "a" * 40) == set()


class TestTrackedDirs:
    def test_every_proper_parent_of_every_file_and_no_files(self):
        got = r._tracked_dirs({"a/b/c.py", "a/d.py", "e.py", "x/y/z/w.py"})
        assert got == {"a", "a/b", "x", "x/y", "x/y/z"}
        assert isinstance(got, frozenset)

    def test_top_level_files_and_empty_input_have_no_directories(self):
        assert r._tracked_dirs({"e.py", "f.py"}) == frozenset()
        assert r._tracked_dirs(set()) == frozenset()

    def test_shared_ancestors_are_not_lost_when_a_shorter_chain_is_seen_first(self):
        assert r._tracked_dirs(["a/b/c.py", "a/b/c/d/e.py"]) == {"a", "a/b", "a/b/c", "a/b/c/d"}
        assert r._tracked_dirs(["a/b/c/d/e.py", "a/b/c.py"]) == {"a", "a/b", "a/b/c", "a/b/c/d"}


# --------------------------------------------------------------------------------------------
# The finder and loaders, in-process
# --------------------------------------------------------------------------------------------
def _finder(root: Path, top: str, py: set[str]):
    return r.TrackedRootFinder(str(root), top, frozenset(py), r._tracked_dirs(py))


@pytest.fixture
def froot(tmp_path):
    root = _real(tmp_path) / "root"
    _write(root, "pkg/__init__.py", "")
    _write(root, "pkg/mod.py", "VALUE = 'mod'\n")
    _write(root, "pkg/both/__init__.py", "")
    _write(root, "pkg/both.py", "")
    _write(root, "pkg/sub/inner.py", "VALUE = 'inner'\n")  # a directory with no __init__.py
    _write(root, "pkg/a/__init__.py", "")
    _write(root, "pkg/a/m.py", "VALUE = 'a.m'\n")
    _write(root, "flat.py", "VALUE = 'flat'\n")
    _write(root, "pkgx.py", "VALUE = 'lookalike'\n")  # starts with the run package's name
    return root


FPY = {
    "pkg/__init__.py",
    "pkg/mod.py",
    "pkg/both/__init__.py",
    "pkg/both.py",
    "pkg/sub/inner.py",
    "pkg/a/__init__.py",
    "pkg/a/m.py",
    "flat.py",
    "pkgx.py",
}


class TestFinder:
    def test_the_top_package_is_served_from_its_tracked_init(self, froot):
        spec = _finder(froot, "pkg", FPY).find_spec("pkg")
        origin = f"{froot}/pkg/__init__.py"
        assert type(spec.loader) is r.TrackedSourceLoader
        assert spec.loader.path == origin and spec.origin == origin
        assert spec.has_location is True
        assert spec.submodule_search_locations is not None

    def test_the_top_name_with_a_search_path_is_not_ours(self, froot):
        assert _finder(froot, "pkg", FPY).find_spec("pkg", ["/elsewhere"]) is None

    def test_names_outside_the_run_package_are_not_ours(self, froot):
        f = _finder(froot, "pkg", FPY)
        top = f.find_spec("pkg")
        owned = top.submodule_search_locations
        for name in ("flat", "json", "pkgx", "pkgx.mod", "other.pkg", "pkg_other.mod"):
            # `pkgx` is tracked and on disk: only the name check keeps it out.
            assert f.find_spec(name) is None, name
            assert f.find_spec(name, owned) is None, name

    def test_an_empty_top_serves_nothing(self, froot):
        f = _finder(froot, "", FPY)
        assert (
            f.find_spec("pkg") is None and f.find_spec("flat") is None and f.find_spec("") is None
        )

    def test_a_submodule_is_served_only_for_a_search_path_this_finder_handed_out(self, froot):
        f = _finder(froot, "pkg", FPY)
        owned = f.find_spec("pkg").submodule_search_locations
        spec = f.find_spec("pkg.mod", owned)
        assert type(spec.loader) is r.TrackedSourceLoader
        assert spec.origin == f"{froot}/pkg/mod.py" and spec.has_location is True
        assert spec.submodule_search_locations is None
        assert f.find_spec("pkg.mod", None) is None
        assert f.find_spec("pkg.mod", []) is None
        assert f.find_spec("pkg.mod", [str(froot / "pkg")]) is None

    def test_a_package_wins_over_a_same_named_module_file(self, froot):
        f = _finder(froot, "pkg", FPY)
        spec = f.find_spec("pkg.both", f.find_spec("pkg").submodule_search_locations)
        assert spec.origin == f"{froot}/pkg/both/__init__.py"
        assert spec.submodule_search_locations is not None

    def test_a_tracked_directory_with_no_init_is_a_loaderless_namespace_package(self, froot):
        f = _finder(froot, "pkg", FPY)
        spec = f.find_spec("pkg.sub", f.find_spec("pkg").submodule_search_locations)
        assert isinstance(spec.loader, r._NamespaceLoader)
        assert spec.origin is None and spec.has_location is False
        assert spec.submodule_search_locations == []  # empty __path__: nothing else can search it
        inner = f.find_spec("pkg.sub.inner", spec.submodule_search_locations)
        assert inner.origin == f"{froot}/pkg/sub/inner.py"

    def test_subpackages_of_a_later_package_are_recognised(self, froot):
        f = _finder(froot, "pkg", FPY)
        f.find_spec("pkg.both", f.find_spec("pkg").submodule_search_locations)
        a = f.find_spec("pkg.a", f.find_spec("pkg").submodule_search_locations)
        m = f.find_spec("pkg.a.m", a.submodule_search_locations)
        assert m is not None and m.origin == f"{froot}/pkg/a/m.py"

    def test_a_top_level_module_file_is_never_served_as_the_run_package(self, froot):
        assert _finder(froot, "flat", FPY).find_spec("flat") is None

    def test_an_untracked_name_is_not_served_even_if_it_exists_on_disk(self, froot):
        _write(froot, "pkg/planted.py", "VALUE = 'x'\n")
        _write(froot, "pkg/plant_dir/__init__.py", "")
        f = _finder(froot, "pkg", FPY)
        owned = f.find_spec("pkg").submodule_search_locations
        assert f.find_spec("pkg.planted", owned) is None
        assert f.find_spec("pkg.plant_dir", owned) is None

    def test_a_tracked_name_missing_on_disk_is_not_served(self, froot):
        (froot / "pkg" / "mod.py").unlink()
        shutil.rmtree(froot / "pkg" / "sub")
        f = _finder(froot, "pkg", FPY)
        owned = f.find_spec("pkg").submodule_search_locations
        assert f.find_spec("pkg.mod", owned) is None
        assert f.find_spec("pkg.sub", owned) is None

    def test_a_tracked_module_replaced_by_a_symlink_is_not_served(self, froot):
        (froot / "pkg" / "mod.py").unlink()
        (froot / "pkg" / "mod.py").symlink_to("a/m.py")
        f = _finder(froot, "pkg", FPY)
        assert f.find_spec("pkg.mod", f.find_spec("pkg").submodule_search_locations) is None

    def test_a_tracked_init_replaced_by_a_symlink_is_not_served(self, froot):
        (froot / "pkg" / "a" / "__init__.py").unlink()
        (froot / "pkg" / "a" / "__init__.py").symlink_to("m.py")
        f = _finder(froot, "pkg", FPY)
        spec = f.find_spec("pkg.a", f.find_spec("pkg").submodule_search_locations)
        assert spec is None

    def test_a_tracked_directory_replaced_by_a_symlink_is_not_served(self, froot, tmp_path):
        shutil.rmtree(froot / "pkg" / "sub")
        outside = _real(tmp_path) / "outside_sub"
        _write(outside, "inner.py", "VALUE = 'evil'\n")
        (froot / "pkg" / "sub").symlink_to(outside)
        f = _finder(froot, "pkg", FPY)
        owned = f.find_spec("pkg").submodule_search_locations
        assert f.find_spec("pkg.sub", owned) is None

    def test_a_tracked_directory_path_that_is_a_file_on_disk_is_not_served(self, froot):
        shutil.rmtree(froot / "pkg" / "sub")
        (froot / "pkg" / "sub").write_text("not a dir")
        f = _finder(froot, "pkg", FPY)
        assert f.find_spec("pkg.sub", f.find_spec("pkg").submodule_search_locations) is None


class TestLoaders:
    def test_get_code_compiles_the_source_with_its_own_path_as_the_filename(self, tmp_path):
        mod = _real(tmp_path) / "m.py"
        mod.write_text("VALUE = 1\n")
        code = r.TrackedSourceLoader("m", str(mod)).get_code("m")
        assert code.co_filename == str(mod)
        ns: dict = {}
        exec(code, ns)
        assert ns["VALUE"] == 1

    def test_get_code_ignores_a_valid_looking_bytecode_cache_and_writes_none(self, tmp_path):
        import importlib.util

        d = _real(tmp_path) / "d"
        d.mkdir()
        mod = d / "m.py"
        mod.write_text("VALUE = 2\n")
        os.utime(mod, (1_700_000_000, 1_700_000_000))
        cache = Path(importlib.util.cache_from_source(str(mod)))
        py_compile.compile(str(mod), cfile=str(cache), doraise=True)
        mod.write_text("VALUE = 1\n")  # same size; mtime restored so the cache looks fresh
        os.utime(mod, (1_700_000_000, 1_700_000_000))
        before = cache.read_bytes()
        ns: dict = {}
        exec(r.TrackedSourceLoader("m", str(mod)).get_code("m"), ns)
        assert ns["VALUE"] == 1, "a stale bytecode cache was executed"
        assert cache.read_bytes() == before

    def test_get_code_creates_no_pycache(self, tmp_path):
        d = _real(tmp_path) / "d"
        d.mkdir()
        (d / "m.py").write_text("VALUE = 1\n")
        r.TrackedSourceLoader("m", str(d / "m.py")).get_code("m")
        assert not (d / "__pycache__").exists()

    def test_the_namespace_loader_is_a_no_op_package_loader(self):
        loader = r._NamespaceLoader()
        assert loader.create_module(None) is None
        assert loader.exec_module(types.ModuleType("x")) is None
        assert loader.is_package("anything") is True


# --------------------------------------------------------------------------------------------
# The hook's path handling (subprocess: the hook is permanent once installed)
# --------------------------------------------------------------------------------------------
class TestHookPathForms:
    @pytest.fixture
    def plants(self, mini, tmp_path):
        _write(mini, "pkg/plant.py", "x = 1\n")
        sibling = tmp_path / "root2"  # shares the root's name as a string prefix
        _write(sibling, "plant.py", "x = 1\n")
        (tmp_path / "ext_link.txt").symlink_to(mini / "pkg" / "plant.py")
        (tmp_path / "ext_tracked.py").symlink_to(mini / "pkg" / "tracked_mod.py")
        return mini

    def _forms(self, root, *args, cwd=None):
        proc = _run_runner(root, "pkg.forms", *args, cwd=cwd)
        return json.loads(_first_line(proc))

    @pytest.mark.parametrize("label", ["str", "bytes", "path"])
    def test_every_argument_form_and_spelling_of_an_untracked_py_is_refused(
        self, plants, tmp_path, label
    ):
        args = [
            "pkg/plant.py",  # relative to the cwd (the root)
            "pkg/../pkg/plant.py",
            str(plants / "pkg" / "plant.py"),
            str(tmp_path / "ext_link.txt"),  # outside the root, resolves into it
            str(tmp_path / "ext_tracked.py"),  # a link outside onto a tracked file: lexical != real
        ]
        res = self._forms(plants, *args)
        for a in args:
            assert res[f"{label}:{a}"] == "PermissionError", res

    @pytest.mark.parametrize("label", ["str", "bytes", "path"])
    def test_allowed_spellings_stay_allowed(self, plants, tmp_path, label):
        args = [
            "pkg/tracked_mod.py",
            str(tmp_path / "root2" / "plant.py"),  # sibling dir whose name has the root as prefix
        ]
        res = self._forms(plants, *args)
        for a in args:
            assert res[f"{label}:{a}"] == "ok", res

    def test_a_relative_path_is_resolved_against_the_cwd_at_open_time(self, plants):
        res = self._forms(plants, "plant.py", cwd=plants / "pkg")
        assert res["str:plant.py"] == "PermissionError", res

    def test_a_relative_tracked_path_from_a_subdirectory_cwd_is_allowed(self, plants):
        res = self._forms(plants, "tracked_mod.py", cwd=plants / "pkg")
        assert res["str:tracked_mod.py"] == "ok", res


class TestHookImportEvents:
    """The `import` audit event (extension modules and by-path loads) is judged on its own."""

    def test_import_events_for_code_under_the_root_are_refused_unless_tracked(self, mini, tmp_path):
        _write(mini, "pkg/plant.py", "x = 1\n")
        sibling = tmp_path / "root2"
        _write(sibling, "ext.so", "x")
        args = [
            "so", str(mini / "pkg" / "plant.so"),
            "py", str(mini / "pkg" / "plant.py"),
            "tracked", str(mini / "pkg" / "tracked_mod.py"),
            "data", str(mini / "pkg" / "assets" / "logo.json"),
            "outside", str(tmp_path / "elsewhere.so"),
            "sibling", str(sibling / "ext.so"),
        ]  # fmt: skip
        res = json.loads(_first_line(_run_runner(mini, "pkg.audit_probe", *args)))
        refusal = "ImportError:hos-pymod: refused untracked code under the repo root"
        assert res["so"] == refusal, res
        assert res["py"] == refusal, res
        assert res["data"] == refusal, res  # only a tracked .py may be imported from the root
        assert res["tracked"] == "ok", res
        assert res["outside"] == "ok" and res["sibling"] == "ok", res
        assert res["nonstr"] == "ok", res  # an import event with no file name is not judged
        assert res["otherevent"] == "ok", res


class TestHookCodeSuffixes:
    def test_an_untracked_legacy_pyo_open_is_refused(self, mini):
        _write(mini, "pkg/stray.pyo", "x")
        res = json.loads(_first_line(_run_runner(mini, "pkg.forms", "pkg/stray.pyo")))
        assert res["str:pkg/stray.pyo"] == "PermissionError", res


class TestRootSpelling:
    def test_a_symlinked_root_argument_is_resolved_for_the_finder_and_the_hook(
        self, mini, tmp_path
    ):
        link = tmp_path / "rootlink"
        link.symlink_to(mini)
        _write(mini, "pkg/plant.py", "x = 1\n")
        anchor = _anchor(mini)
        ok = _run_runner(link, "pkg.echo", anchor=anchor, cwd=mini)
        assert ok.returncode == 0, ok.stderr
        assert json.loads(_first_line(ok))["name"] == "__main__"
        real = str(mini / "pkg" / "plant.py")
        via = str(link / "pkg" / "plant.py")
        res = json.loads(
            _first_line(_run_runner(link, "pkg.forms", real, via, anchor=anchor, cwd=mini))
        )
        assert res[f"str:{real}"] == "PermissionError" and res[f"str:{via}"] == "PermissionError"


class TestTrackedPySetDrivesDirectories:
    def test_a_tracked_directory_holding_no_py_file_is_not_a_package(self, mini):
        ok = _first_line(_run_runner(mini, "pkg.probe", "pkg.tracked_mod"))
        assert ok == "OK pkg.tracked_mod"
        assert (
            _first_line(_run_runner(mini, "pkg.probe", "pkg.assets")) == "ERR ModuleNotFoundError"
        )


# --------------------------------------------------------------------------------------------
# bin/hos-cron's _hos_pymod_set_anchor, run for real (the static tests only pin its text)
# --------------------------------------------------------------------------------------------
def _run_set_anchor(root: Path, runner: str, extra_env: dict | None = None):
    fn = _function_body(HOS_CRON.read_text(), "_hos_pymod_set_anchor")
    script = (
        "set -euo pipefail\n"
        f"REPO_ROOT={shlex.quote(str(root))}\n"
        "LOG_PREFIX=t\n"
        f"_HOS_PYMOD_RUNNER={shlex.quote(runner)}\n"
        '_HOS_PYMOD_ANCHOR=""\n_HOS_PYMOD_OK=0\n_HOS_PYMOD=()\n_HOS_PYMOD_U=()\n'
        f"{fn}"
        "_hos_pymod_set_anchor\n"
        'echo "reached-end anchor=$_HOS_PYMOD_ANCHOR ok=$_HOS_PYMOD_OK"\n'
        'echo "argv=${_HOS_PYMOD[*]}"\n'
        'echo "argv_u=${_HOS_PYMOD_U[*]}"\n'
    )
    env = _env(root.parent)
    env.update(extra_env or {})
    return subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=120
    )


class TestSetAnchorFunction:
    def test_a_good_checkout_gets_the_origin_main_anchor_and_both_arrays(self, main_clone):
        proc = _run_set_anchor(main_clone, str(RUNNER))
        head = _git(main_clone, "rev-parse", "HEAD")
        assert proc.returncode == 0 and proc.stderr == "", proc.stderr
        assert f"reached-end anchor={head} ok=1\n" in proc.stdout
        assert f"argv=python3 -I {RUNNER} {main_clone} {head}\n" in proc.stdout
        assert f"argv_u=python3 -I -u {RUNNER} {main_clone} {head}\n" in proc.stdout

    def test_git_environment_variables_do_not_redirect_the_anchor(self, main_clone, tmp_path):
        other = tmp_path / "other"
        _write(other, "x.py", "")
        _init_repo(other)
        _commit(other)
        env = {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}
        proc = _run_set_anchor(main_clone, str(RUNNER), env)
        head = _git(main_clone, "rev-parse", "HEAD")
        assert f"reached-end anchor={head}" in proc.stdout, proc.stdout + proc.stderr

    def test_a_missing_runner_warns_once_in_its_own_words_and_the_cycle_continues(self, main_clone):
        proc = _run_set_anchor(main_clone, str(main_clone / "no" / "runner.py"))
        assert proc.returncode == 0, proc.stderr
        assert "ok=0\n" in proc.stdout
        assert "WARN: isolated runner missing at" in proc.stderr
        assert "refused" not in proc.stderr

    def test_no_origin_main_leaves_an_empty_anchor_and_a_refused_warning_not_an_abort(
        self, main_clone
    ):
        _git(main_clone, "update-ref", "-d", "refs/remotes/origin/main")
        proc = _run_set_anchor(main_clone, str(RUNNER))
        assert proc.returncode == 0, proc.stderr  # set -e must not end the cycle
        assert "reached-end anchor= ok=0\n" in proc.stdout
        assert "WARN: isolated runner refused (rc=78 anchor=)" in proc.stderr
        assert "isolated runner missing" not in proc.stderr

    def test_a_refusal_names_the_anchor_it_was_given(self, main_clone):
        head = _git(main_clone, "rev-parse", "HEAD")
        runner = main_clone / "bad_runner.py"
        runner.write_text("import sys\nsys.exit(78)\n")
        proc = _run_set_anchor(main_clone, str(runner))
        assert f"(rc=78 anchor={head[:12]})" in proc.stderr, proc.stderr
        assert "ok=0\n" in proc.stdout

    def test_a_later_successful_re_anchor_resets_the_ok_flag(self, main_clone):
        fn = _function_body(HOS_CRON.read_text(), "_hos_pymod_set_anchor")
        runner = main_clone / "flaky.py"
        runner.write_text(
            "import os, sys\n" "sys.exit(0 if os.path.exists(os.environ['HOS_FLAG']) else 78)\n"
        )
        flag = main_clone.parent / "flag"
        script = (
            "set -euo pipefail\n"
            f"REPO_ROOT={shlex.quote(str(main_clone))} LOG_PREFIX=t\n"
            f"_HOS_PYMOD_RUNNER={shlex.quote(str(runner))}\n"
            '_HOS_PYMOD_ANCHOR=""\n_HOS_PYMOD_OK=0\n_HOS_PYMOD=()\n_HOS_PYMOD_U=()\n'
            f"{fn}"
            '_hos_pymod_set_anchor; echo "first=$_HOS_PYMOD_OK"\n'
            f"touch {shlex.quote(str(flag))}\n"
            '_hos_pymod_set_anchor; echo "second=$_HOS_PYMOD_OK"\n'
        )
        env = _env(main_clone.parent, HOS_FLAG=str(flag))
        proc = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        assert proc.stdout.split() == ["first=0", "second=1"], proc.stdout + proc.stderr

    def test_audit_fails_fast_with_a_warning_while_the_runner_is_refused(self, main_clone):
        text = HOS_CRON.read_text()
        audit = _function_body(text, "_audit")
        marker = main_clone.parent / "runner-was-called"
        script = (
            "set -euo pipefail\n"
            f"REPO_ROOT={shlex.quote(str(main_clone))} LOG_PREFIX=t _HOS_PYMOD_OK=0 _HOS_PYMOD_DROP_WARNED=0\n"
            f"_HOS_PYMOD=(touch {shlex.quote(str(marker))})\n"
            f"{audit}"
            "_audit some-event a=b\necho rc=$?\n_audit other-event\n"
        )
        proc = subprocess.run(
            ["bash", "-c", script], env=_env(main_clone.parent), capture_output=True, text=True
        )
        assert proc.stdout.strip() == "rc=0", proc.stdout + proc.stderr
        assert "WARN: audit event some-event dropped (isolated runner refused)" in proc.stderr
        assert "other-event" not in proc.stderr, "the drop WARN must print once per anchor"
        assert not marker.exists(), "_audit re-invoked the refused runner"


# --------------------------------------------------------------------------------------------
# G-4: ls-files fails, and the real _osr_phase lines treat the checkout as untrusted
# --------------------------------------------------------------------------------------------
class TestBashTrustBlockEndToEnd:
    def _failing_ls_files_git(self, tmp_path: Path) -> Path:
        real = shutil.which("git")
        shimdir = tmp_path / "failbin"
        shimdir.mkdir()
        shim = shimdir / "git"
        shim.write_text(
            "#!/bin/sh\n"
            'case " $* " in *" ls-files "*) echo "fatal: ls-files broke" >&2; exit 128;; esac\n'
            f'exec "{real}" "$@"\n'
        )
        shim.chmod(0o755)
        return shimdir

    def test_control_a_clean_main_checkout_is_trusted(self, main_clone):
        proc = _run_bash_trust_block(main_clone)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "synth=", proc.stdout + proc.stderr

    def test_g4_a_failing_ls_files_makes_the_phase_untrusted(self, main_clone, tmp_path):
        proc = _run_bash_trust_block(main_clone, self._failing_ls_files_git(tmp_path))
        assert proc.returncode == 0, proc.stderr
        assert "synth=untrusted-checkout" in proc.stdout, proc.stdout + proc.stderr
        assert "AUDIT cycle-osr-untrusted-checkout role=overseer project=p cause=unreadable" in (
            proc.stdout
        )
        assert "(cause=unreadable detail=rc=1 unreadable n=0 first=-)" in proc.stderr

    def test_an_untracked_importable_file_makes_the_phase_untrusted(self, main_clone):
        _write(main_clone, "scripts/automation/lib/plant.py", "x = 1\n")
        proc = _run_bash_trust_block(main_clone)
        assert "synth=untrusted-checkout" in proc.stdout, proc.stdout + proc.stderr

    def test_the_warning_and_the_audit_event_name_the_cause_and_a_sanitized_path(self, main_clone):
        _write(main_clone, "scripts/pl ant\x1b[31m.py", "x = 1\n")
        proc = _run_bash_trust_block(main_clone)
        assert "cause=untracked-code detail=untracked-code n=1 first=scripts/pl?ant?" in proc.stderr
        assert "\x1b" not in proc.stderr and "\x1b" not in proc.stdout
        assert "cause=untracked-code detail=untracked-code" in proc.stdout  # the AUDIT line
        assert len(proc.stderr.strip().splitlines()) == 1  # no forged extra log lines

    @pytest.mark.parametrize(
        "setup, cause",
        [
            ("branch", "cause=branch"),
            ("head", "cause=head"),
            ("dirty", "cause=dirty"),
        ],
    )
    def test_each_non_untracked_cause_is_named(self, main_clone, setup, cause):
        if setup == "branch":
            _git(main_clone, "checkout", "-q", "-b", "other")
        elif setup == "head":
            _write(main_clone, "scripts/automation/lib/more.py", "")
            _commit(main_clone)
        else:
            _write(main_clone, "bootstrap/keep.sh", "#!/bin/sh\necho changed\n")
        proc = _run_bash_trust_block(main_clone)
        assert f"({cause})" in proc.stderr and "detail=-" in proc.stdout, proc.stderr + proc.stdout

    def test_a_refused_runner_makes_the_phase_untrusted_as_unreadable(self, main_clone):
        proc = _run_bash_trust_block(main_clone, runner_ok=False)
        assert "synth=untrusted-checkout" in proc.stdout, proc.stdout + proc.stderr
        assert "cause=unreadable detail=rc=78" in proc.stderr

    def test_the_untracked_check_is_the_only_leg_firing_in_these_cases(self, main_clone):
        # The branch, head and status legs are all clean here, so the untracked check alone decides.
        assert _git(main_clone, "symbolic-ref", "--short", "HEAD") == "main"
        assert _git(main_clone, "status", "--porcelain", "--untracked-files=no") == ""
        _write(main_clone, "json.py", "x = 1\n")
        assert "synth=untrusted-checkout" in _run_bash_trust_block(main_clone).stdout

    def test_dot_directory_and_pycache_files_do_not_trip_the_block(self, main_clone):
        _write(main_clone, ".claudetmp/x.py", "x = 1\n")
        _write(main_clone, "scripts/__pycache__/m.cpython-314.pyc", "x")
        assert _run_bash_trust_block(main_clone).stdout.strip() == "synth="


@pytest.mark.parametrize("trusted", [_trusted_py, _trusted_bash], ids=["python", "bash"])
class TestUntrackedCodeShapes:
    """Both implementations of the untracked-importable-file check agree on every code shape."""

    @pytest.mark.parametrize(
        "rel",
        [
            "stray.pyc",  # bytecode outside __pycache__ is importable sourceless
            "scripts/automation/lib/stray.pyc",
            "scripts/ext.so",
            "bootstrap/new_pkg/deep/mod.py",
            "top_level_shadow.py",
        ],
    )
    def test_untracked_code_anywhere_outside_the_exempt_directories_is_untrusted(
        self, main_clone, trusted, rel
    ):
        assert trusted(main_clone)
        _write(main_clone, rel, "x")
        assert not trusted(main_clone)

    @pytest.mark.parametrize(
        "rel",
        [
            ".claudetmp/x.py",
            "scripts/.cache/deep/x.py",
            "scripts/__pycache__/m.cpython-314.pyc",
            "a/b/__pycache__/m.py",
            "audit/log/x.json",
            "docs/notes.txt",
        ],
    )
    def test_data_dot_directories_and_pycache_are_exempt(self, main_clone, trusted, rel):
        _write(main_clone, rel, "x")
        assert trusted(main_clone)

    def test_an_exempt_file_does_not_mask_a_plant_next_to_it(self, main_clone, trusted):
        _write(main_clone, ".claudetmp/x.py", "x")
        _write(main_clone, "scripts/__pycache__/m.pyc", "x")
        _write(main_clone, "scripts/automation/lib/plant.py", "x")
        assert not trusted(main_clone)


def test_a_tracked_file_modified_in_the_work_tree_is_untrusted_in_both_phases(main_clone):
    # The pre-existing status leg, kept honest next to the new untracked-files leg.
    _write(main_clone, "scripts/automation/lib/__init__.py", "changed = 1\n")
    assert not _trusted_py(main_clone)
    assert "synth=untrusted-checkout" in _run_bash_trust_block(main_clone).stdout


def test_the_bash_block_extraction_is_anchored_on_the_real_phase():
    block = _bash_trust_block()
    assert (
        '"$_OSR_TB" --kill-after=10 90 "${_HOS_PYMOD[@]}" scripts.automation.lib.untracked_code'
        in block
    )
    assert "_u_rc=$?" in block and 'cause="unreadable"' in block


# --------------------------------------------------------------------------------------------
# scripts/automation/lib/untracked_code.py: the one shared trusted-checkout implementation
# --------------------------------------------------------------------------------------------
from scripts.automation.lib import untracked_code as uc  # noqa: E402


class TestUntrackedCodeModule:
    def test_the_verdict_names_reason_count_and_a_sample(self, main_clone):
        for i in range(5):
            _write(main_clone, f"scripts/plant{i}.py", "x")
        v = uc.check(main_clone)
        assert (v.reason, v.found) == (uc.UNTRACKED_CODE, 5)
        assert len(v.sample.split(",")) == 3  # a short sample, not the whole list
        assert v.render().startswith("untracked-code n=5 first=scripts/plant")

    def test_a_clean_tree_renders_ok_and_the_cli_exits_zero(self, main_clone, capsys):
        assert uc.check(main_clone) == (uc.OK, 0, "")
        assert uc.main([str(main_clone)]) == 0
        assert capsys.readouterr().out == "ok\n"

    def test_the_cli_exits_one_with_one_line_on_a_plant(self, main_clone, capsys):
        _write(main_clone, "json.py", "x")
        assert uc.main([str(main_clone)]) == 1
        assert capsys.readouterr().out == "untracked-code n=1 first=json.py\n"

    def test_the_cli_rejects_bad_usage(self, capsys):
        assert uc.main([]) == 1 and uc.main(["a", "b"]) == 1
        assert capsys.readouterr().out.startswith("unreadable")

    @pytest.mark.parametrize("path", ["a\nb.py", "a b.py", "é.py", "x=y.py", "a\x1b[0m.py"])
    def test_the_sample_is_ascii_printable_and_cannot_forge_a_log_field(self, path):
        clean = uc.sanitize(path)
        assert all(" " < c <= "~" for c in clean) and "=" not in clean

    def test_the_sample_is_length_bounded(self):
        assert len(uc.sanitize("a" * 1000)) == 100

    def test_a_failing_git_read_is_unreadable(self, main_clone):
        assert uc.check(main_clone, lambda args: (128, "", "")).reason == uc.UNREADABLE

    def test_a_listed_entry_that_cannot_be_statted_is_unreadable(self, main_clone):
        v = uc.check(main_clone, lambda args: (0, "gone.txt\0", ""))
        assert v.reason == uc.UNREADABLE and v.sample == "gone.txt"

    def test_git_is_asked_for_untracked_dirs_with_fsmonitor_off_and_no_standard_excludes(
        self, main_clone
    ):
        seen = []

        def read(args):
            seen.append(tuple(args))
            return 0, "", ""

        uc.check(main_clone, read)
        assert seen == [uc.GIT_ARGS]
        assert uc.GIT_ARGS[:3] == ("-c", "core.fsmonitor=false", "ls-files")
        assert {"--others", "--directory", "--no-empty-directory"} <= set(uc.GIT_ARGS)
        assert "--exclude-standard" not in uc.GIT_ARGS

    def test_the_walk_cap_fails_closed_with_its_own_reason(self, main_clone, monkeypatch):
        for i in range(12):
            _write(main_clone, f"bulk/f{i}.json", "{}")
        monkeypatch.setattr(uc, "MAX_ENTRIES", 5)
        v = uc.check(main_clone)
        assert v.reason == uc.WALK_LIMIT
        monkeypatch.setattr(uc, "MAX_ENTRIES", 1000)
        assert uc.check(main_clone).trusted

    def test_t7_the_cap_bounds_the_walk_not_the_listed_untracked_data_files(
        self, main_clone, monkeypatch
    ):
        # MF-7: untracked data (audit/log JSON) listed by git must never count toward the cap.
        monkeypatch.setattr(uc, "MAX_ENTRIES", 5)
        listing = "".join(f"audit/log/r{i}.json\0" for i in range(20))
        for i in range(20):
            _write(main_clone, f"audit/log/r{i}.json", "{}")
        assert uc.check(main_clone, lambda args: (0, listing, "")).trusted
        for i in range(12):
            _write(main_clone, f"walked/f{i}.json", "{}")
        walked = uc.check(main_clone, lambda args: (0, listing + "walked/\0", ""))
        assert walked.reason == uc.WALK_LIMIT

    def test_a_nested_repo_is_named_as_such(self, main_clone):
        _write(main_clone, "scripts/json/__init__.py", "")
        subprocess.run(["git", "init", "-q", str(main_clone / "scripts" / "json")], check=True)
        v = uc.check(main_clone)
        assert (v.reason, v.sample) == (uc.NESTED_REPO, "scripts/json")

    def test_a_gitfile_worktree_marker_is_a_nested_repo_too(self, main_clone):
        _write(main_clone, "wt/.git", "gitdir: /elsewhere\n")
        _write(main_clone, "wt/mod.py", "x")
        assert uc.check(main_clone).reason == uc.NESTED_REPO

    def test_a_symlink_is_named_as_such_whatever_its_target(self, main_clone, tmp_path):
        (main_clone / "scripts" / "csv").symlink_to(tmp_path, target_is_directory=True)
        v = uc.check(main_clone)
        assert (v.reason, v.sample) == (uc.UNTRACKED_SYMLINK, "scripts/csv")

    def test_a_pycache_symlink_is_still_a_symlink(self, main_clone, tmp_path):
        (main_clone / "scripts" / "__pycache__").symlink_to(tmp_path, target_is_directory=True)
        assert uc.check(main_clone).reason == uc.UNTRACKED_SYMLINK

    def test_dot_directories_and_pycache_are_not_descended_into(self, main_clone, tmp_path):
        _write(main_clone, ".venv/lib/x.py", "x")
        (main_clone / ".venv" / "lib" / "link").symlink_to(tmp_path)
        _write(main_clone, "wholly/new/__pycache__/m.cpython-314.pyc", "x")
        _write(main_clone, "wholly/new/.cache/x.py", "x")
        _write(main_clone, "wholly/new/data.json", "{}")
        assert uc.check(main_clone).trusted

    def test_a_directory_git_cannot_open_fails_closed(self, main_clone):
        # git skips it with a warning and exits 0, yet a searchable-but-unreadable package
        # directory is still importable by name: it must not read as "clean".
        locked = main_clone / "scripts" / "json"
        _write(main_clone, "scripts/json/__init__.py", "x")
        locked.chmod(0o311)
        try:
            if os.access(locked, os.R_OK):
                pytest.skip("running with privileges that ignore directory modes")
            v = uc.check(main_clone)
            assert v.reason == uc.UNREADABLE and "could?not?open?directory" in v.sample
            assert not _trusted_py(main_clone) and not _trusted_bash(main_clone)
        finally:
            locked.chmod(0o755)

    def test_a_directory_the_walk_cannot_scan_fails_closed(self, main_clone):
        locked = main_clone / "wholly" / "locked"
        _write(main_clone, "wholly/locked/a.txt", "x")
        _write(main_clone, "wholly/y.txt", "x")
        locked.chmod(0)
        try:
            if os.access(locked, os.R_OK):
                pytest.skip("running with privileges that ignore directory modes")
            assert uc.check(main_clone).reason == uc.UNREADABLE
        finally:
            locked.chmod(0o755)

    def test_the_offender_list_is_bounded(self, main_clone):
        for i in range(60):
            _write(main_clone, f"scripts/p{i}.py", "x")
        assert uc.check(main_clone).found <= 20


# --------------------------------------------------------------------------------------------
# The audit hook's decision logic, driven directly: addaudithook is captured, never installed
# --------------------------------------------------------------------------------------------
class TestAuditHookDecisions:
    @pytest.fixture
    def hook_env(self, tmp_path, monkeypatch):
        root = _real(tmp_path) / "root"
        outside = _real(tmp_path) / "outside"
        root.mkdir()
        outside.mkdir()
        _write(root, "pkg/ok.py", "x = 1\n")
        _write(root, "pkg/untracked.py", "x = 2\n")
        _write(root, "data.txt", "d")
        _write(root, "notes.txt", "n")
        _write(outside, "evil.py", "x = 3\n")
        captured = []
        monkeypatch.setattr(sys, "addaudithook", captured.append)
        r._install_audit_hook(str(root), str(root) + "/", frozenset({"pkg/ok.py"}))
        return root, outside, captured[0]

    def test_import_with_a_none_filename_is_allowed(self, hook_env):
        _, _, hook = hook_env
        hook("import", ("m", None, None, None, None))

    def test_import_with_a_bytes_path_to_a_tracked_py_is_allowed(self, hook_env):
        root, _, hook = hook_env
        hook("import", ("m", os.fsencode(root / "pkg/ok.py"), None, None, None))

    def test_import_with_a_bytes_path_to_an_untracked_file_is_refused(self, hook_env):
        root, _, hook = hook_env
        with pytest.raises(ImportError):
            hook("import", ("m", os.fsencode(root / "pkg/untracked.py"), None, None, None))

    @pytest.mark.parametrize("bad", [7, object()], ids=["int", "object"])
    def test_import_with_a_non_path_filename_is_refused(self, hook_env, bad):
        _, _, hook = hook_env
        with pytest.raises(ImportError):
            hook("import", ("m", bad, None, None, None))

    def test_a_non_code_name_in_root_linked_to_code_outside_is_refused(self, hook_env):
        root, outside, hook = hook_env
        (root / "x.txt").symlink_to(outside / "evil.py")
        with pytest.raises(PermissionError):
            hook("open", (str(root / "x.txt"), "r", 0))

    def test_a_code_name_outside_root_linked_to_data_inside_is_refused(self, hook_env):
        root, outside, hook = hook_env
        (outside / "a.py").symlink_to(root / "data.txt")
        with pytest.raises(PermissionError):
            hook("open", (str(outside / "a.py"), "r", 0))

    def test_opening_a_plain_untracked_data_file_is_still_allowed(self, hook_env):
        root, _, hook = hook_env
        hook("open", (str(root / "notes.txt"), "r", 0))

    def test_opening_a_tracked_py_is_still_allowed(self, hook_env):
        root, _, hook = hook_env
        hook("open", (str(root / "pkg/ok.py"), "r", 0))


class TestAuditHookPathForms:
    @pytest.fixture
    def env(self, tmp_path, monkeypatch):
        root = _real(tmp_path) / "root"
        outside = _real(tmp_path) / "outside"
        root.mkdir()
        outside.mkdir()
        _write(root, "pkg/mod.py", "x = 1\n")
        _write(root, "pkg/untracked.py", "x = 2\n")
        _write(outside, "evil.py", "x = 3\n")
        (root / "link_in.py").symlink_to(root / "pkg/mod.py")
        (root / "link_out.py").symlink_to(outside / "evil.py")
        tracked = frozenset({"pkg/mod.py", "link_in.py", "link_out.py"})
        captured = []
        monkeypatch.setattr(sys, "addaudithook", captured.append)
        r._install_audit_hook(str(root), str(root) + "/", tracked)
        return root, captured[0]

    @pytest.mark.parametrize("name", ["link_in.py", "link_out.py"])
    def test_open_of_a_tracked_name_that_is_a_symlink_is_refused(self, env, name):
        root, hook = env
        with pytest.raises(PermissionError):
            hook("open", (str(root / name), "r", 0))

    @pytest.mark.parametrize("name", ["link_in.py", "link_out.py"])
    def test_import_of_a_tracked_name_that_is_a_symlink_is_refused(self, env, name):
        root, hook = env
        with pytest.raises(ImportError):
            hook("import", ("m", str(root / name), None, None, None))

    def test_a_bare_soname_dlopen_is_allowed_with_cwd_inside_root(self, env, monkeypatch):
        root, hook = env
        monkeypatch.chdir(root)
        hook("ctypes.dlopen", ("libc.so.6",))

    def test_dlopen_of_a_path_with_a_slash_under_root_is_refused(self, env):
        root, hook = env
        with pytest.raises(PermissionError):
            hook("ctypes.dlopen", (str(root / "lib.so"),))

    @pytest.mark.parametrize("event", ["open", "import"])
    @pytest.mark.parametrize("rel", ["pkg/../pkg/mod.py", "./pkg/mod.py", "pkg/./mod.py"])
    def test_a_tracked_py_addressed_with_dot_segments_is_allowed(self, env, event, rel):
        root, hook = env
        target = str(root) + "/" + rel
        if event == "open":
            hook("open", (target, "r", 0))
        else:
            hook("import", ("m", target, None, None, None))

    def test_a_tracked_py_addressed_with_a_leading_dot_segment_is_allowed(self, env):
        root, hook = env
        hook("import", ("m", str(root.parent / "root" / "." / "pkg/mod.py"), None, None, None))

    def test_import_with_a_pathlike_to_a_tracked_py_is_allowed(self, env):
        root, hook = env
        hook("import", ("m", root / "pkg/mod.py", None, None, None))

    def test_import_with_a_pathlike_to_an_untracked_py_is_refused(self, env):
        root, hook = env
        with pytest.raises(ImportError):
            hook("import", ("m", root / "pkg/untracked.py", None, None, None))

    def test_dlopen_with_a_pathlike_under_root_is_refused(self, env):
        root, hook = env
        with pytest.raises(PermissionError):
            hook("ctypes.dlopen", (root / "lib.so",))

    def test_dlopen_with_a_pathlike_outside_root_is_allowed(self, env):
        _, hook = env
        hook("ctypes.dlopen", (Path("/usr/lib/libc.so.6"),))
