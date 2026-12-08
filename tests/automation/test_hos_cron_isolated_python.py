"""#2429 S1+S3 (CWE-427): bin/hos-cron must run every unsandboxed Python call isolated.

bin/hos-cron runs Python outside the sandbox while holding the role's App token. A
sandboxed model session can plant an untracked stdlib-shadow file (json.py, ...) in the
clone; `python3 -m` / `python3 -c` put the cwd first on sys.path, so it would run with the
token on the next cycle. These tests pin the two halves of the fix: a static guard that
no invocation lacks `-I`, and a behavioral check of the module-runner argv prefixes. Since S3 the
runner (bin/lib/pymod_runner.py) resolves repo imports from files tracked at an anchor commit
only, so every fake root here is a committed git repository and plants are made after the commit.
The full import-trust matrix is in test_pymod_runner_import_trust.py.
"""

import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOS_CRON = REPO / "bin" / "hos-cron"

# A python interpreter used as a command word: bare, minor-versioned (`python3.11`) or
# absolute-path-qualified (`/usr/bin/python3`). Not a relative/variable path component
# (`.venv/bin/python`, `"$d/bin/python"`), not part of a longer identifier.
_PY_WORD = re.compile(r"(?<![\w/.\-])(?:/[\w.\-]+)*/?python(?:3(?:\.\d+)?)?(?![\w\-./])")

# `[[ -x /usr/bin/python3 ]]`-style file tests name the interpreter without running it.
_FILE_TEST_BEFORE = re.compile(r"\[\[?\s+-[a-zA-Z]\s+[\"']?$")

# Interpreter options that take an argument (`-W ignore`, `-X dev`, `-Wignore`).
_ARG_OPTS = "WX"


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """(first physical line number, text) with backslash continuations joined.

    Mirrors bash: a comment line never continues, and only an odd run of trailing
    backslashes (no trailing whitespace) continues; `\\ ` or `\\\\` do not.
    """
    out: list[tuple[int, str]] = []
    buf, start = "", 0
    for n, raw in enumerate(text.splitlines(), 1):
        if not buf:
            start = n
            if raw.lstrip().startswith("#"):
                out.append((n, raw))
                continue
        trailing = len(raw) - len(raw.rstrip("\\"))
        if trailing % 2 == 1:
            buf += raw[:-1] + " "
            continue
        out.append((start, buf + raw))
        buf = ""
    if buf:
        out.append((start, buf))
    return out


# A shell separator ends the command: an attached or spaced `|`, `;`, `&`, `)` or redirect
# means whatever follows (`| grep -I x`) is not an interpreter option of this python.
_SHELL_SEP = re.compile(r"[|;&)<>]")


def _parse_options(rest: str) -> tuple[bool, bool]:
    """(isolated, runs_module) from the text after `python`.

    Parsing ends at a shell separator, `-c`, `-m`, `-`, `--` or the first non-option word;
    `-I` and `-m` count only before that point. `-m` may be attached (`-Imscripts.x`).
    """
    toks = _SHELL_SEP.split(rest, 1)[0].split()
    isolated = module = False
    i = 0
    while i < len(toks):
        tok = toks[i]
        i += 1
        if tok in ("-", "--") or not tok.startswith("-"):
            break
        if tok.startswith("--"):
            continue
        stop = False
        for j, ch in enumerate(tok[1:], 1):
            if ch == "I":
                isolated = True
            elif ch in "cm":
                module = module or ch == "m"
                stop = True
                break
            elif ch in _ARG_OPTS:
                if j == len(tok) - 1:
                    i += 1  # argument is the next token
                break
        if stop:
            break
    return isolated, module


def _is_isolated(rest: str) -> bool:
    return _parse_options(rest)[0]


def _non_isolated_invocations(text: str) -> list[str]:
    bad = []
    for n, line in _logical_lines(text):
        if line.lstrip().startswith("#"):
            continue
        for m in _PY_WORD.finditer(line):
            if _FILE_TEST_BEFORE.search(line[: m.start()]):
                continue
            if not _is_isolated(line[m.end() :]):
                bad.append(f"bin/hos-cron:{n}: {line.strip()[:120]}")
    return bad


# Any python word, including relative/venv paths (`.venv/bin/python -m x`).
_ANY_PY_WORD = re.compile(r"(?<![\w\-])python[\d.]*(?![\w\-])")


def _module_invocations(text: str) -> list[str]:
    """Call sites that run `-m` (also `-Im`, `-I -W x -m`, `-Imx`): they bypass the runner."""
    return [
        f"bin/hos-cron:{n}: {line.strip()[:120]}"
        for n, line in _logical_lines(text)
        if not line.lstrip().startswith("#")
        and any(_parse_options(line[m.end() :])[1] for m in _ANY_PY_WORD.finditer(line))
    ]


class TestStaticGuard:
    def test_every_python_invocation_in_hos_cron_is_isolated(self):
        bad = _non_isolated_invocations(HOS_CRON.read_text())
        assert not bad, "python invoked without -I (CWE-427, #2429):\n" + "\n".join(bad)

    @pytest.mark.parametrize(
        "line",
        [
            "python3 -m scripts.x",
            'v=$(python3 -c "print(1)")',
            "cd r && timeout 5 python3 -u -m scripts.x",
            "x=${y:+$(python3 script.py)}",
            "python3 \\\n  -m scripts.x",
            "python scripts/x.py",
            "# note \\\npython3 -m x",  # a comment never continues
            "python3 - -I",  # -I after `-` is a script argument
            "python3 -c -I",  # -I after -c is a program argument
            "/usr/bin/python3 -m x",
            "python3.11 -c 'pass'",
            "python3 -m -I x",
            "python3 -W -I -c 'pass'",  # -W consumes -I as its argument
            "python3 \\ \n-I -c 'pass'",  # backslash-space is not a continuation
            "echo x | python3 -u|grep -I x",  # an attached pipe ends the python command
            "python3 -u;grep -I x",
            "python3 -u&&grep -I x",
            "(python3 -u)grep -I x",
        ],
    )
    def test_guard_flags_bypass_shapes(self, line):
        assert _non_isolated_invocations(line + "\n")

    @pytest.mark.parametrize(
        "line",
        [
            "python3 -I /abs/x.py",
            "python3 -I -u -c 'pass'",
            "python3 \\\n  -I -c 'pass'",  # -I on a continuation line is still isolated
            '_x=$(printf a | python3 -I -c "pass")',
            "# python3 -m comment",
            '[[ -x "$d/bin/python" ]]',
            "[[ -x /usr/bin/python3 ]]",
            "python3 -Iu -c 'pass'",
            "python3 -uI -c 'pass'",
            "python3 -I -W ignore -c 'pass'",
            "python3 -Wignore -I -c 'pass'",
            "/usr/bin/python3.12 -I -c 'pass'",
            "python3 -Im x",  # isolated; the call-site test owns the -m ban
        ],
    )
    def test_guard_accepts_isolated_shapes(self, line):
        assert not _non_isolated_invocations(line + "\n")


_GIT_CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
_GIT_IDENT = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
_NO_ANCHOR = "0" * 40


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *_GIT_IDENT, *args],
        env=_GIT_CLEAN_ENV,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")


def _commit(root: Path, *paths: str) -> None:
    """Commit `paths` (default: every file) so they are tracked at HEAD; later files are plants."""
    _git(root, "add", "-f", *(paths or ("-A",)))
    _git(root, "commit", "-q", "-m", "fixture")


def _anchor(root: Path) -> str:
    try:
        return _git(root, "rev-parse", "HEAD")
    except subprocess.CalledProcessError:
        return _NO_ANCHOR


def _prefix_script(root: Path) -> str:
    """The runner path and array definitions, lifted verbatim from bin/hos-cron.

    The arrays are built inside `_hos_pymod_set_anchor`; that function needs origin/main, which
    the fixtures lack, so only its array-building lines are lifted and the anchor is the
    fixture's HEAD (the static tests below pin the function's own anchor resolution).
    """
    text = HOS_CRON.read_text()
    runner = [ln for ln in text.splitlines() if ln.startswith("_HOS_PYMOD_RUNNER=")]
    arrays = [
        ln.strip() for ln in text.splitlines() if re.match(r"\s+_HOS_PYMOD(_U)?=\(python3", ln)
    ]
    assert len(runner) == 1 and len(arrays) == 2, (runner, arrays)
    return "\n".join(
        [
            f"_HOS_CRON_DIR={shlex.quote(str(HOS_CRON.parent))}",
            runner[0],
            f"_HOS_PYMOD_ANCHOR={_anchor(root)}",
            "_HOS_PYMOD_OK=1",
            *arrays,
        ]
    )


def _run(prefix: str, root: Path, cwd: Path, args: str, env_extra=None, stdin=None):
    env = {"PATH": os.environ["PATH"], "REPO_ROOT": str(root)}
    env.update(env_extra or {})
    script = f'{_prefix_script(root)}\n"${{{prefix}[@]}}" {args}'
    return subprocess.run(
        ["bash", "-c", script],
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.fixture
def planted(tmp_path):
    """A committed fake repo root with one module, and a cwd holding stdlib-shadow plants."""
    root = tmp_path / "root"
    pkg = root / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "tool.py").write_text(
        "import json, sys\n"
        "if __name__ == '__main__':\n"
        "    print(json.dumps({'name': __name__, 'argv': sys.argv[1:]}))\n"
        "    sys.exit(7)\n"
    )
    _init_repo(root)
    _commit(root)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    marker = tmp_path / "pwned"
    (cwd / "json.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
    return root, cwd, marker


class TestIsolatedModuleRunner:
    @pytest.mark.parametrize("prefix", ["_HOS_PYMOD", "_HOS_PYMOD_U"])
    def test_cwd_stdlib_shadow_is_not_imported_and_module_runs_as_main(self, planted, prefix):
        root, cwd, marker = planted
        r = _run(prefix, root, cwd, "pkg.tool --flag 'a b'")
        assert not marker.exists(), "planted json.py ran: cwd is on sys.path"
        assert r.returncode == 7, r.stderr  # exit code propagated
        assert '"name": "__main__"' in r.stdout  # run_name semantics
        assert '"argv": ["--flag", "a b"]' in r.stdout  # root/module popped from argv

    def test_the_old_invocation_was_exploitable(self, planted):
        """Premise: without the helper, the same plant does run (the test has teeth)."""
        root, cwd, marker = planted
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(root)}
        subprocess.run(
            ["python3", "-m", "pkg.tool"], cwd=cwd, env=env, capture_output=True, timeout=60
        )
        assert marker.exists()

    def test_pythonpath_and_cwd_do_not_widen_the_import_path(self, planted):
        root, cwd, marker = planted
        evil = cwd / "evil"
        evil.mkdir()
        (evil / "json.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
        r = _run("_HOS_PYMOD", root, cwd, "pkg.tool", env_extra={"PYTHONPATH": str(evil)})
        assert not marker.exists()
        assert r.returncode == 7, r.stderr

    def test_untracked_toplevel_module_is_not_run_even_as_the_run_module(self, planted):
        """Only a package spec is accepted from the root: a planted plain module never runs."""
        root, cwd, _ = planted
        (root / "plantedmod.py").write_text("print('planted-ran')\n")
        r = _run("_HOS_PYMOD", root, cwd, "plantedmod")
        assert "planted-ran" not in r.stdout
        assert r.returncode != 0


def _plant_sentinel(path: Path, marker: Path) -> None:
    path.write_text(f"open({str(marker)!r}, 'w').write('x')\nprint('planted-ran')\n")


def _plant_pkg(path: Path, marker: Path) -> None:
    """A package directory (the only shape the root finder would accept) that writes marker."""
    path.mkdir()
    (path / "__init__.py").write_text(
        f"open({str(marker)!r}, 'w').write('x')\nprint('planted-ran')\n"
    )


_PLANTERS = pytest.mark.parametrize("kind", ["module", "package"])


def _plant(root: Path, name: str, marker: Path, kind: str) -> None:
    if kind == "module":
        _plant_sentinel(root / f"{name}.py", marker)
    else:
        _plant_pkg(root / name, marker)


class TestAbsentModuleFallthrough:
    """CWE-427: an untracked root file must not satisfy an import absent on the host."""

    @_PLANTERS
    def test_msvcrt_planted_in_root_is_not_run_via_subprocess(self, planted, kind):
        root, cwd, marker = planted
        _plant(root, "msvcrt", marker, kind)
        (root / "pkg" / "usesub.py").write_text("import subprocess\nprint('subprocess-ok')\n")
        _commit(root, "pkg/usesub.py")
        r = _run("_HOS_PYMOD", root, cwd, "pkg.usesub")
        assert r.returncode == 0, r.stderr
        assert "subprocess-ok" in r.stdout
        assert "planted-ran" not in r.stdout
        assert not marker.exists(), "planted msvcrt.py ran with the process's credentials"

    @_PLANTERS
    def test_generic_absent_module_stays_absent(self, planted, kind):
        root, cwd, marker = planted
        _plant(root, "hos_absent_xyz", marker, kind)
        (root / "pkg" / "absent.py").write_text(
            "try:\n    import hos_absent_xyz\nexcept ModuleNotFoundError:\n    print('ok')\n"
        )
        _commit(root, "pkg/absent.py")
        r = _run("_HOS_PYMOD", root, cwd, "pkg.absent")
        assert r.returncode == 0, r.stderr
        assert "ok" in r.stdout and "planted-ran" not in r.stdout
        assert not marker.exists()

    def test_repo_root_is_not_on_sys_path(self, planted):
        root, cwd, _ = planted
        (root / "pkg" / "paths.py").write_text(
            f"import sys\nprint('onpath=' + str(any(p == {str(root)!r} for p in sys.path)))\n"
        )
        _commit(root, "pkg/paths.py")
        r = _run("_HOS_PYMOD", root, cwd, "pkg.paths")
        assert "onpath=False" in r.stdout, r.stdout + r.stderr

    def test_run_package_submodules_still_resolve_from_root(self, planted):
        root, cwd, _ = planted
        (root / "pkg" / "helper.py").write_text("VALUE = 41\n")
        (root / "pkg" / "sub.py").write_text(
            "from pkg.helper import VALUE\nprint('v=%d' % (VALUE + 1))\n"
        )
        _commit(root, "pkg/helper.py", "pkg/sub.py")
        r = _run("_HOS_PYMOD", root, cwd, "pkg.sub")
        assert "v=42" in r.stdout, r.stdout + r.stderr


def _audit_function() -> str:
    """The `_audit` helper, lifted verbatim from bin/hos-cron."""
    m = re.search(r"^_audit\(\) \{\n.*?^\}\n", HOS_CRON.read_text(), re.M | re.S)
    assert m, "_audit() not found in bin/hos-cron"
    return m.group(0)


class TestAuditEndToEnd:
    """`_audit` -> real isolated runner -> real cycle_log -> an audit event file on disk."""

    @pytest.fixture
    def fake_root(self, tmp_path):
        root = tmp_path / "root"
        (root / "audit").mkdir(parents=True)
        for rel in ("scripts/automation/lib/cycle_log.py", "scripts/oversight/lib/audit_log.py"):
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text((REPO / rel).read_text())
        _init_repo(root)
        _commit(root, "scripts")
        marker = tmp_path / "pwned"
        # A planted (untracked) stdlib shadow in the cwd the helper cds into (the repo root).
        (root / "json.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
        return root, marker

    def _call_audit(self, root: Path, args: str):
        script = f"{_prefix_script(root)}\n{_audit_function()}\n_audit {args}"
        env = {"PATH": os.environ["PATH"], "REPO_ROOT": str(root)}
        return subprocess.run(
            ["bash", "-c", script],
            cwd=root.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_audit_lands_an_event_file_with_passthrough_args(self, fake_root):
        import json

        root, marker = fake_root
        r = self._call_audit(root, "cycle-e2e-probe pr=42 note=hello 'quoted=a b' flag")
        assert r.returncode == 0, r.stderr
        files = list((root / "audit" / "log").rglob("*-cycle-e2e-probe-*.json"))
        assert len(files) == 1, files
        rec = json.loads(files[0].read_text())
        assert rec["event"] == "cycle-e2e-probe"
        assert rec["role"] == "worker"
        assert rec["pr"] == 42  # "$@" passed through; int coercion by cycle_log
        assert rec["note"] == "hello"
        assert rec["quoted"] == "a b"  # word-splitting preserved
        assert rec["flag"] is True
        assert not marker.exists(), "planted json.py ran during _audit"

    def test_audit_swallows_failure(self, fake_root):
        root, _ = fake_root
        r = self._call_audit(root / "missing", "cycle-e2e-probe")  # cd fails; _audit still rc 0
        assert r.returncode == 0
        # #2542: neither writer succeeded, so the drop is announced once, never silent.
        assert r.stderr.splitlines() == [
            " WARN: audit event cycle-e2e-probe dropped (no audit writer succeeded)"
        ]
        assert r.stdout == ""
        assert not list((root / "audit" / "log").rglob("*.json"))


class TestRunnerFlavours:
    def test_unbuffered_flavour_is_unbuffered_and_plain_flavour_is_not(self, planted):
        root, cwd, _ = planted
        (root / "pkg" / "flags.py").write_text(
            "import sys\nprint('unbuf=%d isolated=%d' % (int(sys.stdout.write_through), sys.flags.isolated))\n"
        )
        _commit(root, "pkg/flags.py")
        u = _run("_HOS_PYMOD_U", root, cwd, "pkg.flags")
        p = _run("_HOS_PYMOD", root, cwd, "pkg.flags")
        assert "unbuf=1 isolated=1" in u.stdout, u.stderr
        assert "unbuf=0 isolated=1" in p.stdout, p.stderr

    def test_alter_sys_makes_the_module_see_itself_as_the_main_script(self, planted):
        root, cwd, _ = planted
        (root / "pkg" / "who.py").write_text(
            "import sys\nprint('argv0=' + sys.argv[0])\nprint('main=' + sys.modules['__main__'].__name__)\n"
            "print('file=' + str(sys.modules['__main__'].__file__))\n"
        )
        _commit(root, "pkg/who.py")
        r = _run("_HOS_PYMOD", root, cwd, "pkg.who")
        assert r.stdout.count("who.py") >= 2, r.stdout + r.stderr  # argv[0] and __main__.__file__

    def test_readopt_call_sites_use_the_unbuffered_runner(self):
        """readopt output is salvaged after a timeout kill (REAPED audit events), so every
        readopt call site must be unbuffered; nothing else needs to be."""
        text = HOS_CRON.read_text()
        assert text.count('"${_HOS_PYMOD_U[@]}" scripts.automation.readopt') == 3
        assert '"${_HOS_PYMOD[@]}" scripts.automation.readopt' not in text
        assert text.count('"${_HOS_PYMOD_U[@]}"') == 3

    def test_every_module_call_site_goes_through_the_isolated_runner(self):
        bad = _module_invocations(HOS_CRON.read_text())
        assert not bad, bad

    @pytest.mark.parametrize(
        "text",
        [
            "python3 -m x",
            "python3 -Im x",
            "python3 -I \\\n  -m scripts.foo",
            "/usr/bin/python3.11 -u -m x",
            "python3 -I -W ignore -m scripts.x",  # option with a separate argument
            "python3 -I -X dev -m scripts.x",
            "python3 -I -mscripts.x",  # attached module name
            "python3 -Imscripts.x",
            ".venv/bin/python -m x",
        ],
    )
    def test_call_site_guard_catches_module_runs(self, text):
        assert _module_invocations(text + "\n")

    @pytest.mark.parametrize(
        "text",
        [
            '"${_HOS_PYMOD[@]}" scripts.x',
            "# python3 -m x",
            "python3 -I -c 'pass'",
            "python3 -I -c 'print(1)' | grep -m1 x",  # -m belongs to grep
            "python3 -I /abs/x.py -m",  # -m after the script is a script argument
        ],
    )
    def test_call_site_guard_accepts_runner_use(self, text):
        assert not _module_invocations(text + "\n")


class TestFinderScope:
    """The meta-path finder resolves exactly the run package, from the root only, last."""

    def test_finder_is_consulted_after_stdlib_so_it_cannot_shadow_it(self, planted, tmp_path):
        """Run package named like a stdlib package: stdlib must win (finder is appended)."""
        root, cwd, marker = planted
        shadow = root / "json"
        shadow.mkdir()
        (shadow / "__init__.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
        (shadow / "tool.py").write_text("print('planted-tool')\n")
        r = _run("_HOS_PYMOD", root, cwd, "json.tool", stdin="{}")
        assert not marker.exists(), "root-planted json package beat the stdlib one"
        assert "planted-tool" not in r.stdout
        assert r.returncode == 0, r.stderr  # the real json.tool ran on the stdin

    @_PLANTERS
    def test_only_the_exact_toplevel_name_resolves_not_a_prefix_match(self, planted, kind):
        root, cwd, marker = planted
        _plant(root, "pkgextra", marker, kind)
        (root / "pkg" / "imp.py").write_text(
            "try:\n    import pkgextra\nexcept ModuleNotFoundError:\n    print('absent-ok')\n"
        )
        _commit(root, "pkg/imp.py")
        r = _run("_HOS_PYMOD", root, cwd, "pkg.imp")
        assert "absent-ok" in r.stdout, r.stdout + r.stderr
        assert not marker.exists(), "a name merely starting with the run package resolved"

    def test_cwd_is_not_a_fallback_search_location_for_the_run_package(self, planted):
        """The finder searches [root] only: a package present only in the cwd must not run."""
        root, cwd, marker = planted
        ghost = cwd / "ghostpkg"
        ghost.mkdir()
        (ghost / "__init__.py").write_text("")
        (ghost / "tool.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
        r = _run("_HOS_PYMOD", root, cwd, "ghostpkg.tool")
        assert r.returncode != 0
        assert not marker.exists(), "cwd-only package was run (finder path widened beyond root)"

    def test_planted_toplevel_module_cannot_shadow_a_namespace_package(self, planted):
        """PEP 420 dir loses to <top>.py in FileFinder: the finder must refuse the module."""
        root, cwd, marker = planted
        ns = root / "nspkg"
        ns.mkdir()
        (ns / "tool.py").write_text("print('ns-token')\n")
        _commit(root, "nspkg/tool.py")
        _plant_sentinel(root / "nspkg.py", marker)
        r = _run("_HOS_PYMOD", root, cwd, "nspkg.tool")
        assert not marker.exists(), "planted <top>.py was executed instead of the package"
        assert "planted-ran" not in r.stdout
        assert r.returncode != 0 or "ns-token" in r.stdout

    def test_namespace_run_package_still_runs(self, planted):
        root, cwd, marker = planted
        ns = root / "nspkg"
        ns.mkdir()
        (ns / "tool.py").write_text("print('ns-token')\n")
        _commit(root, "nspkg/tool.py")
        r = _run("_HOS_PYMOD", root, cwd, "nspkg.tool")
        assert r.returncode == 0, r.stderr
        assert "ns-token" in r.stdout

    def test_planted_solo_module_with_no_package_is_not_run(self, planted):
        root, cwd, marker = planted
        _plant_sentinel(root / "solo.py", marker)
        r = _run("_HOS_PYMOD", root, cwd, "solo.x")
        assert r.returncode != 0
        assert not marker.exists(), "a bare top-level module file was executed"


class TestRootFinderAbsentTopLevel:
    """A run package absent from the root must fail as a clean import error, not a crash."""

    def test_missing_run_package_fails_with_module_not_found_not_attribute_error(self, planted):
        root, cwd, _ = planted
        r = _run("_HOS_PYMOD", root, cwd, "hos_no_such_pkg.tool")
        assert r.returncode != 0
        assert "ModuleNotFoundError" in r.stderr, r.stderr
        assert "AttributeError" not in r.stderr, r.stderr
