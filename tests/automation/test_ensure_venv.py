"""
Tests for scripts/oversight/ensure_venv.sh — smoke-test-gated venv management.

Strategy
--------
ensure_venv.sh is a pure-bash script whose key behaviors are:

  1. Smoke test (import radon, bandit, flake8) runs on every invocation.
  2. Marker is only written AFTER a successful smoke test.
  3. A failing smoke test triggers a venv rebuild; if the rebuild also fails
     the script exits non-zero and leaves the marker absent.

We test these behaviors by:
  * Copying ensure_venv.sh to a temp directory (so VENV = tmp/oversight/.venv).
  * Injecting a stub python3 onto PATH that:
      - handles `python3 -m venv <path>`: creates a minimal fake venv with
        a stub python3 inside (stale-check shebang correct, pip exits 0).
      - handles `python3 -c "..."` (smoke test): exits via HOS_TEST_SMOKE_EXIT
        (default 0) or consumes a one-shot fail-file (HOS_TEST_SMOKE_FAIL_ONCE).
      - handles everything else (pip invocations, --version): exits 0.
  * Overriding HOME so marker writes land in a temp directory.
  * Asserting on exit code and marker-file presence.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.tmp_hygiene import child_env

BASH = shutil.which("bash") or "/bin/bash"

REASON_PREFIX = "HOS_VENV_FAILURE_REASON="
REFUSED = "mcp_policy_preinstall_refused"
CANNOT_CHECK = "mcp_policy_preinstall_cannot_check"


def reason_line(reason: str) -> str:
    return REASON_PREFIX + reason


ENSURE_VENV_SH = Path(__file__).parent.parent.parent / "scripts" / "oversight" / "ensure_venv.sh"


def _write_exec(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


class EnsureVenvEnv:
    """
    Test harness for ensure_venv.sh.

    Injects a stub python3 that controls venv creation and smoke-test outcomes
    without performing real pip installs.  HOME is redirected to a temp dir so
    marker writes don't touch the real machine.
    """

    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        # repo_root simulates a consumer project checkout; script_dir simulates
        # its scripts/oversight/ — VENV = script_dir/.venv. Two levels of nesting
        # (matching the real repo layout) so ensure_venv.sh's REPO_ROOT resolves
        # to repo_root, not some directory outside our sandbox.
        self.repo_root = tmp_path / "repo"
        self.script_dir = self.repo_root / "scripts" / "oversight"
        self.stub_bin = tmp_path / "stub_bin"
        self.venv = self.script_dir / ".venv"
        self.marker_dir = self.home / ".hos" / "setup-validation"

        self.home.mkdir()
        self.script_dir.mkdir(parents=True)
        self.stub_bin.mkdir()

        # Copy the real ensure_venv.sh — it will compute VENV relative to itself.
        self.script = self.script_dir / "ensure_venv.sh"
        shutil.copy2(ENSURE_VENV_SH, self.script)
        self.script.chmod(0o755)

        # Empty requirements.txt (no real packages to install during tests)
        (self.script_dir / "requirements.txt").write_text("")

        # Placeholders so the pre-install MCP policy check's file-presence guard passes
        # (#2204); the stub python3 below stands in for the real checker.
        self.logic = self.script_dir / "mcp_policy_logic.py"
        self.logic.write_text("")
        (self.script_dir / "mcp_approved_list.json").write_text("{}")
        self.policy_call_log = tmp_path / "policy_calls.log"

        # Stub python3:
        #   python3 -m venv <path>          → create minimal fake venv (copies stub)
        #   python3 -c "import ..."         → smoke test (controlled by env vars)
        #   python3 --version               → "Python 3.10.0"
        #   python3 /path/to/pip [...]      → exits 0  (pip-via-shebang invocations)
        _write_exec(
            self.stub_bin / "python3",
            "#!/usr/bin/env bash\n"
            # Use realpath so copies inherit the same path resolution
            'SELF="$(realpath "$0" 2>/dev/null || readlink -f "$0" 2>/dev/null || echo "$0")"\n'
            # Drop a leading -I from the -m/-c forms; the policy check keeps its argv.
            "FLAGS=()\n"
            'if [[ "${1:-}" == "-I" && ( "${2:-}" == "-m" || "${2:-}" == "-c" ) ]]; then\n'
            "  FLAGS=(-I); shift\n"
            "fi\n"
            # HOS_TEST_REAL_PY: also run a real import with the same flags from the same
            # directory, so a module planted there is imported exactly when it would be.
            'if [[ -n "${HOS_TEST_REAL_PY:-}" && "${1:-}" == "-m" ]]; then\n'
            '  "$HOS_TEST_REAL_PY" "${FLAGS[@]}" -m venv --help >/dev/null\n'
            '  echo venv >> "$HOS_TEST_PROBE_LOG"\n'
            "fi\n"
            'if [[ -n "${HOS_TEST_REAL_PY:-}" && "${1:-}" == "-c" ]]; then\n'
            '  "$HOS_TEST_REAL_PY" "${FLAGS[@]}" -c $\'try:\\n import radon\\nexcept ImportError:\\n pass\'\n'
            '  echo radon >> "$HOS_TEST_PROBE_LOG"\n'
            "fi\n"
            # python3 -m venv <path>: create minimal fake venv
            'if [[ "${1:-}" == "-m" && "${2:-}" == "venv" ]]; then\n'
            '  P="${3}"\n'
            '  mkdir -p "$P/bin"\n'
            '  cp "$SELF" "$P/bin/python3"\n'
            '  chmod 755 "$P/bin/python3"\n'
            # pip shebang must match VENV path for ensure_venv.sh stale check
            '  printf "#!%s/bin/python3\\n# stub pip\\n" "$P" > "$P/bin/pip"\n'
            '  chmod 755 "$P/bin/pip"\n'
            "  exit 0\n"
            "fi\n"
            # python3 --version
            'if [[ "${1:-}" == "--version" ]]; then\n'
            '  echo "Python 3.10.0"\n'
            "  exit 0\n"
            "fi\n"
            # MCP policy pre-install check (#2204): argv starts with -I, so this must
            # precede the pip-logging fallback. Logs to its own file, never the pip log.
            'if [[ "$*" == *mcp_policy_logic.py* ]]; then\n'
            '  printf "%s\\n" "$*" >> "${HOS_TEST_POLICY_CALL_LOG:-/dev/null}"\n'
            '  [[ "${HOS_TEST_POLICY_EXIT:-0}" == "1" && -z "${HOS_TEST_POLICY_NO_VIOLATION:-}" ]]'
            ' && echo "VIOLATION: test"\n'
            '  exit "${HOS_TEST_POLICY_EXIT:-0}"\n'
            "fi\n"
            # python3 -c "import ..." smoke test
            'if [[ "${1:-}" == "-c" ]]; then\n'
            # HOS_TEST_SMOKE_FAIL_ONCE: if set and the named file exists, consume it
            # and fail (next call succeeds — simulates broken-then-rebuilt scenario).
            '  ONCE="${HOS_TEST_SMOKE_FAIL_ONCE:-}"\n'
            '  if [[ -n "$ONCE" && -f "$ONCE" ]]; then\n'
            '    rm -f "$ONCE"\n'
            "    exit 1\n"
            "  fi\n"
            '  exit "${HOS_TEST_SMOKE_EXIT:-0}"\n'
            "fi\n"
            # Fallback: pip-via-shebang invocations (python3 /path/to/pip install ...).
            # Log args so tests can assert which -r files were installed.
            '[[ -n "${HOS_TEST_PIP_CALL_LOG:-}" ]] && printf "%s\\n" "$*" >> "$HOS_TEST_PIP_CALL_LOG"\n'
            # HOS_TEST_PIP_FAIL_ON_SUBSTRING: fail only the pip call whose args
            # contain this substring (e.g. a specific requirements filename).
            'if [[ -n "${HOS_TEST_PIP_FAIL_ON_SUBSTRING:-}" && "$*" == *"${HOS_TEST_PIP_FAIL_ON_SUBSTRING}"* ]]; then\n'
            "  exit 1\n"
            "fi\n"
            "exit 0\n",
        )
        self.pip_call_log = self.tmp / "pip_calls.log"

    def create_fake_venv(self) -> None:
        """Pre-create a minimal fake venv (so ensure_venv.sh skips the creation step)."""
        self.venv.mkdir(parents=True)
        (self.venv / "bin").mkdir()
        # python3: copy the stub so smoke tests go through it
        venv_python = self.venv / "bin" / "python3"
        shutil.copy2(self.stub_bin / "python3", venv_python)
        venv_python.chmod(0o755)
        # pip: shebang first line must start with VENV path (stale check uses head -1)
        pip = self.venv / "bin" / "pip"
        pip.write_text(f"#!{self.venv}/bin/python3\n# stub pip\n")
        pip.chmod(0o755)

    def marker_exists(self) -> bool:
        """True if any oversight-venv-* marker was written under our temp HOME."""
        if not self.marker_dir.exists():
            return False
        return bool(list(self.marker_dir.glob("oversight-venv-*")))

    def write_project_requirements(
        self, name: str = "requirements.txt", content: str = "django\n"
    ) -> Path:
        """Drop a consumer-project requirements file at the fake repo root."""
        path = self.repo_root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def pip_calls(self) -> list:
        """Args logged by the stub pip fallback, one entry per invocation."""
        if not self.pip_call_log.exists():
            return []
        return self.pip_call_log.read_text().splitlines()

    def policy_calls(self) -> list:
        """Args logged by the stub for the MCP policy pre-install check."""
        if not self.policy_call_log.exists():
            return []
        return self.policy_call_log.read_text().splitlines()

    def run(self, env_overrides=None, quiet=True, cwd=None) -> subprocess.CompletedProcess:
        env = {
            "HOME": str(self.home),
            # Stub python3 precedes system bins so venv creation uses our stub
            "PATH": f"{self.stub_bin}:/usr/bin:/bin",
            "HOS_TEST_PIP_CALL_LOG": str(self.pip_call_log),
            "HOS_TEST_POLICY_CALL_LOG": str(self.policy_call_log),
        }
        for key, value in (env_overrides or {}).items():
            if value is None:  # None unsets the variable
                env.pop(key, None)
            else:
                env[key] = value
        args = [BASH, str(self.script)]
        if quiet:
            args.append("--quiet")
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            cwd=cwd,
            env=child_env(env),
        )


@pytest.fixture
def venv_env(tmp_path):
    return EnsureVenvEnv(tmp_path)


# ─────────────────────── Healthy venv — marker written ─────────────────────
class TestHealthyVenv:
    def test_healthy_venv_exits_zero(self, venv_env):
        """Smoke test passes → script exits 0."""
        venv_env.create_fake_venv()
        r = venv_env.run()
        assert r.returncode == 0, r.stderr

    def test_healthy_venv_writes_marker(self, venv_env):
        """Smoke test passes → marker is written."""
        venv_env.create_fake_venv()
        venv_env.run()
        assert venv_env.marker_exists(), "marker must be written after a successful smoke test"

    def test_no_venv_created_and_smoke_passes_writes_marker(self, venv_env):
        """No pre-existing venv: create_venv runs, smoke passes, marker written."""
        # No call to create_fake_venv() — script must create the venv itself
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        assert venv_env.marker_exists()

    def test_quiet_flag_suppresses_stdout(self, venv_env):
        """--quiet suppresses informational output; errors still go to stderr."""
        venv_env.create_fake_venv()
        r = venv_env.run(quiet=True)
        assert r.returncode == 0, r.stderr
        # Quiet mode: no "→ creating" or "✔ ready" on stdout
        assert "creating" not in r.stdout
        assert "installing" not in r.stdout


# ─────────────── Broken venv → auto-repaired, marker written ───────────────
class TestBrokenVenvAutoRepair:
    def test_broken_venv_triggers_rebuild(self, venv_env):
        """Smoke test fails → venv is rebuilt → smoke test passes → exit 0."""
        venv_env.create_fake_venv()
        # First smoke test fails; after rebuild the flag is gone and it succeeds
        flag = venv_env.tmp / "smoke_fail_once"
        flag.touch()
        r = venv_env.run(env_overrides={"HOS_TEST_SMOKE_FAIL_ONCE": str(flag)})
        assert r.returncode == 0, f"expected successful rebuild; stderr={r.stderr}"

    def test_broken_venv_marker_written_after_rebuild(self, venv_env):
        """After auto-repair, marker is written."""
        venv_env.create_fake_venv()
        flag = venv_env.tmp / "smoke_fail_once"
        flag.touch()
        venv_env.run(env_overrides={"HOS_TEST_SMOKE_FAIL_ONCE": str(flag)})
        assert venv_env.marker_exists(), "marker must be written after successful rebuild"

    def test_broken_venv_no_marker_before_repair(self, venv_env):
        """If smoke always fails, marker must NOT be written."""
        venv_env.create_fake_venv()
        r = venv_env.run(env_overrides={"HOS_TEST_SMOKE_EXIT": "1"})
        assert r.returncode != 0
        assert (
            not venv_env.marker_exists()
        ), "marker must not be written when smoke test fails even after rebuild"


# ─────────────── Rebuild also fails — exit non-zero, no marker ─────────────
class TestRebuildFails:
    def test_rebuild_also_fails_exits_nonzero(self, venv_env):
        """All smoke tests fail → exit non-zero."""
        r = venv_env.run(env_overrides={"HOS_TEST_SMOKE_EXIT": "1"})
        assert r.returncode != 0, "must exit non-zero when rebuild also fails"

    def test_rebuild_also_fails_no_marker(self, venv_env):
        """All smoke tests fail → marker NOT written."""
        venv_env.run(env_overrides={"HOS_TEST_SMOKE_EXIT": "1"})
        assert (
            not venv_env.marker_exists()
        ), "marker must not be written when venv cannot be repaired"


# ─────────── Modules planted in the current directory (#2734) ───────────
class TestPlantedModules:
    def test_venv_and_radon_in_the_current_directory_are_not_imported(self, venv_env):
        checkout = venv_env.repo_root
        for name in ("venv", "radon"):
            (checkout / f"{name}.py").write_text(f"open('imported-{name}', 'w').close()\n")
        probe_log = venv_env.tmp / "probes.log"

        r = venv_env.run(
            env_overrides={
                "HOS_TEST_REAL_PY": sys.executable,
                "HOS_TEST_PROBE_LOG": str(probe_log),
            },
            cwd=checkout,
        )

        assert r.returncode == 0, r.stderr
        assert probe_log.read_text().split() == ["venv", "radon"]
        assert sorted(p.name for p in checkout.glob("imported-*")) == []


# ─────────── Consumer-project requirements installed on venv build (#956) ───────────
class TestProjectRequirements:
    def test_no_project_requirements_skips_install(self, venv_env):
        """No requirements.txt at repo root → only the oversight requirements install runs."""
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        calls = venv_env.pip_calls()
        project_req = str(venv_env.repo_root / "requirements.txt")
        assert not any(project_req in c for c in calls)

    def test_project_requirements_installed_on_fresh_build(self, venv_env):
        """A project requirements.txt at repo root is pip-installed when the venv is built."""
        req = venv_env.write_project_requirements()
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        calls = venv_env.pip_calls()
        assert any(
            str(req) in c for c in calls
        ), f"expected a pip install -r {req} call, got: {calls}"

    def test_project_requirements_subdir_installed(self, venv_env):
        """requirements/*.txt files are installed too (same convention as expensive_gates_stub.sh)."""
        req = venv_env.write_project_requirements(name="requirements/base.txt")
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        calls = venv_env.pip_calls()
        assert any(
            str(req) in c for c in calls
        ), f"expected a pip install -r {req} call, got: {calls}"

    def test_healthy_existing_venv_does_not_reinstall_project_requirements(self, venv_env):
        """An already-built, healthy venv is left alone — no rebuild, no project pip calls."""
        venv_env.create_fake_venv()
        req = venv_env.write_project_requirements()
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        assert not any(str(req) in c for c in venv_env.pip_calls())

    def test_project_requirements_install_failure_fails_build(self, venv_env):
        """A broken project requirements.txt fails the whole venv build, no marker written."""
        req = venv_env.write_project_requirements()
        r = venv_env.run(env_overrides={"HOS_TEST_PIP_FAIL_ON_SUBSTRING": str(req)})
        assert r.returncode != 0
        assert not venv_env.marker_exists()


# ─── HOS_SKIP_PROJECT_REQUIREMENTS opts out of installing untrusted PR content (#1380) ───
class TestSkipProjectRequirements:
    def test_skip_env_var_prevents_install_even_when_file_present(self, venv_env):
        """HOS_SKIP_PROJECT_REQUIREMENTS=1 skips the pip install even if a requirements
        file exists at the repo root (e.g. added by an untrusted PR head)."""
        req = venv_env.write_project_requirements()
        r = venv_env.run(env_overrides={"HOS_SKIP_PROJECT_REQUIREMENTS": "1"})
        assert r.returncode == 0, r.stderr
        assert not any(str(req) in c for c in venv_env.pip_calls())

    def test_skip_env_var_still_builds_a_healthy_venv(self, venv_env):
        """Skipping project requirements does not block the venv from becoming ready."""
        venv_env.write_project_requirements()
        r = venv_env.run(env_overrides={"HOS_SKIP_PROJECT_REQUIREMENTS": "1"})
        assert r.returncode == 0, r.stderr
        assert venv_env.marker_exists()

    def test_unset_env_var_still_installs(self, venv_env):
        """Without the opt-out, existing behavior (install project requirements) holds."""
        req = venv_env.write_project_requirements()
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        assert any(str(req) in c for c in venv_env.pip_calls())


# ─────────── MCP policy is checked before anything is installed (#2204) ───────────
class TestMcpPreinstallCheck:
    def _assert_refused(self, venv_env, r):
        assert r.returncode != 0
        assert venv_env.pip_calls() == [], "no pip command may run before/after a refusal"
        assert not venv_env.venv.exists()
        assert not venv_env.marker_exists()

    def test_policy_violation_refuses_install(self, venv_env):
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        self._assert_refused(venv_env, r)
        assert "VIOLATION" in r.stderr
        assert "refusing" in r.stderr

    @pytest.mark.parametrize("code", ["2", "127"])
    def test_policy_cannot_check_refuses_install(self, venv_env, code):
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": code})
        self._assert_refused(venv_env, r)
        assert "could not be checked" in r.stderr
        assert "fail closed" in r.stderr

    @pytest.mark.parametrize("missing", ["mcp_policy_logic.py", "mcp_approved_list.json"])
    def test_policy_missing_guard_file_refuses(self, venv_env, missing):
        (venv_env.script_dir / missing).unlink()
        r = venv_env.run()
        self._assert_refused(venv_env, r)
        assert "could not be checked" in r.stderr

    def test_policy_runs_before_any_pip_call(self, venv_env):
        req = venv_env.write_project_requirements()
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        calls = venv_env.policy_calls()
        assert len(calls) == 1
        assert f"--requirements {venv_env.script_dir}/requirements.txt" in calls[0]
        assert str(req) not in calls[0]

    def test_preexisting_venv_dir_is_removed_before_creation(self, venv_env):
        sentinel = venv_env.venv / "lib" / "site-packages" / "evil.pth"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("import os\n")  # no bin/python3: stale check is skipped
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        assert len(venv_env.policy_calls()) == 1
        assert not sentinel.exists(), "pre-existing venv content must not survive creation"

    def test_smoke_rebuild_refusal_no_loop(self, venv_env):
        venv_env.create_fake_venv()
        r = venv_env.run(env_overrides={"HOS_TEST_SMOKE_EXIT": "1", "HOS_TEST_POLICY_EXIT": "1"})
        assert r.returncode != 0
        assert len(venv_env.policy_calls()) == 1
        assert not venv_env.venv.exists()
        assert not venv_env.marker_exists()

    # ── #2220: machine-readable reason line + violation-only negative cache ──
    def _cache_files(self, venv_env):
        return list(venv_env.marker_dir.glob("mcp-policy-refused-*"))

    def test_violation_emits_refused_reason_line(self, venv_env):
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert r.returncode == 1
        assert reason_line(REFUSED) in r.stderr.splitlines()

    @pytest.mark.parametrize("code", ["2", "127"])
    def test_cannot_check_emits_cannot_check_reason_line(self, venv_env, code):
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": code})
        assert reason_line(CANNOT_CHECK) in r.stderr.splitlines()

    @pytest.mark.parametrize("missing", ["mcp_policy_logic.py", "mcp_approved_list.json"])
    def test_missing_guard_file_emits_cannot_check_reason_line(self, venv_env, missing):
        (venv_env.script_dir / missing).unlink()
        r = venv_env.run()
        assert reason_line(CANNOT_CHECK) in r.stderr.splitlines()

    def test_violation_writes_negative_cache(self, venv_env):
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        (cache,) = self._cache_files(venv_env)
        assert len(cache.read_text().strip()) == 64

    def test_cached_refusal_skips_checker_and_venv_creation(self, venv_env):
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert len(venv_env.policy_calls()) == 1
        sentinel = venv_env.venv / "keep.txt"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("x")  # rm -rf / python3 -m venv would clobber this
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert r.returncode == 1
        assert len(venv_env.policy_calls()) == 1, "checker must not run on a cache hit"
        assert sentinel.exists(), "venv creation must be skipped on a cache hit"
        assert "cached from a previous check" in r.stderr
        assert reason_line(REFUSED) in r.stderr.splitlines()

    @pytest.mark.parametrize(
        "changed", ["requirements.txt", "mcp_approved_list.json", "mcp_policy_logic.py"]
    )
    def test_changed_input_invalidates_cache(self, venv_env, changed):
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        with open(venv_env.script_dir / changed, "a") as fh:
            fh.write("\n# changed\n")
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert r.returncode == 1
        assert len(venv_env.policy_calls()) == 2

    def test_cannot_check_does_not_write_cache(self, venv_env):
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "2"})
        assert self._cache_files(venv_env) == []

    def test_successful_check_removes_stale_cache(self, venv_env):
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        (cache,) = self._cache_files(venv_env)
        cache.write_text("stale-key\n")  # differs from the current key: real check runs
        r = venv_env.run()
        assert r.returncode == 0, r.stderr
        assert self._cache_files(venv_env) == []

    def test_cache_write_failure_is_tolerated(self, venv_env):
        (venv_env.home / ".hos").write_text("not a directory")  # mkdir -p will fail
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert r.returncode == 1
        assert reason_line(REFUSED) in r.stderr.splitlines()
        assert self._cache_files(venv_env) == []

    def test_mktemp_failure_keeps_earlier_captured_stderr(self, venv_env, tmp_path):
        shim = tmp_path / "shim_bin"
        _write_exec(shim / "mktemp", "#!/bin/sh\nexit 1\n")
        captured = tmp_path / "captured_stderr.txt"
        env = child_env(
            {
                "HOME": str(venv_env.home),
                "PATH": f"{shim}:{venv_env.stub_bin}:/usr/bin:/bin",
                "HOS_TEST_POLICY_CALL_LOG": str(venv_env.policy_call_log),
                "HOS_TEST_POLICY_EXIT": "1",
            }
        )
        with open(captured, "w") as fh:  # stderr is a plain file, as in hos-cron's capture
            r = subprocess.run(
                [
                    BASH,
                    "-c",
                    f'echo seeded-before-check >&2; exec "{BASH}" "{venv_env.script}" --quiet',
                ],
                stdout=subprocess.PIPE,
                stderr=fh,
                text=True,
                timeout=30,
                check=False,
                env=env,
            )
        text = captured.read_bytes().replace(b"\0", b"").decode()
        assert r.returncode == 1
        assert "seeded-before-check" in text
        assert "VIOLATION: test" in text
        assert reason_line(CANNOT_CHECK) in text.splitlines()
        assert self._cache_files(venv_env) == []

    @pytest.mark.parametrize("policy_exit", ["0", "1"])
    def test_policy_output_temp_file_is_removed(self, venv_env, tmp_path, policy_exit):
        scratch = tmp_path / "scratch_tmp"
        scratch.mkdir()
        venv_env.run(env_overrides={"TMPDIR": str(scratch), "HOS_TEST_POLICY_EXIT": policy_exit})
        assert len(venv_env.policy_calls()) == 1
        assert list(scratch.iterdir()) == []

    def test_no_sha256_tool_means_no_cache(self, venv_env, tmp_path):
        tools = tmp_path / "tools_bin"
        tools.mkdir()
        for name in (
            "bash",
            "env",
            "cat",
            "cut",
            "grep",
            "mktemp",
            "rm",
            "mkdir",
            "dirname",
            "head",
            "df",
            "awk",
            "cp",
            "chmod",
            "touch",
            "tr",
            "realpath",
            "readlink",
            "md5sum",
            "sed",
        ):
            found = shutil.which(name, path="/usr/bin:/bin")
            if found:
                (tools / name).symlink_to(found)
        assert shutil.which("sha256sum", path=str(tools)) is None
        path = f"{venv_env.stub_bin}:{tools}"
        for _ in range(2):
            r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1", "PATH": path})
            assert r.returncode == 1, r.stderr
        assert self._cache_files(venv_env) == []
        assert len(venv_env.policy_calls()) == 2

    def test_missing_guard_file_with_cache_present_is_cannot_check(self, venv_env):
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert self._cache_files(venv_env)
        (venv_env.script_dir / "mcp_approved_list.json").unlink()
        r = venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert reason_line(CANNOT_CHECK) in r.stderr.splitlines()
        assert "cached" not in r.stderr

    def test_home_unset_does_not_abort_and_does_not_cache(self, venv_env):
        r = venv_env.run(env_overrides={"HOME": None, "HOS_TEST_POLICY_EXIT": "1"})
        assert r.returncode == 1
        assert "unbound variable" not in r.stderr
        assert reason_line(REFUSED) in r.stderr.splitlines()
        assert self._cache_files(venv_env) == []

    def test_sourced_under_set_eu_with_home_unset_has_no_unbound_variable(self, venv_env):
        env = {"PATH": f"{venv_env.stub_bin}:/usr/bin:/bin", "HOS_TEST_POLICY_EXIT": "1"}
        r = subprocess.run(
            [BASH, "-c", f'set -euo pipefail; source "{venv_env.script}" --quiet'],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env=child_env(env),
        )
        assert r.returncode == 1
        assert "unbound variable" not in r.stderr

    def test_exit_1_without_violation_line_is_cannot_check_and_not_cached(self, venv_env):
        r = venv_env.run(
            env_overrides={"HOS_TEST_POLICY_EXIT": "1", "HOS_TEST_POLICY_NO_VIOLATION": "1"}
        )
        assert r.returncode == 1
        lines = r.stderr.splitlines()
        assert reason_line(CANNOT_CHECK) in lines
        assert reason_line(REFUSED) not in lines
        assert self._cache_files(venv_env) == []

    def test_bytes_shifted_between_files_changes_the_key(self, venv_env):
        req, lst = (
            venv_env.script_dir / "requirements.txt",
            venv_env.script_dir / "mcp_approved_list.json",
        )
        req.write_text("AB")
        lst.write_text("C")
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        req.write_text("A")
        lst.write_text("BC")  # same concatenated bytes, different split
        venv_env.run(env_overrides={"HOS_TEST_POLICY_EXIT": "1"})
        assert len(venv_env.policy_calls()) == 2

    def test_acceptance_real_interpreter_refuses_unlisted_mcp(self, tmp_path):
        """Real python3, no stub: an unlisted MCP line is refused before any pip call."""
        probe = subprocess.run(
            ["python3", "-I", "-c", "import ensurepip, venv"],
            capture_output=True,
            check=False,
            env=child_env({"PATH": "/usr/bin:/bin"}),
        )
        if probe.returncode != 0:
            pytest.skip("system python3 lacks ensurepip/venv")
        oversight = ENSURE_VENV_SH.parent
        home = tmp_path / "home"
        home.mkdir()
        script_dir = tmp_path / "repo" / "scripts" / "oversight"
        script_dir.mkdir(parents=True)
        for name in ("ensure_venv.sh", "mcp_policy_logic.py", "mcp_approved_list.json"):
            shutil.copy2(oversight / name, script_dir / name)
        (script_dir / "requirements.txt").write_text("mcp-server-git==1.0\n")
        r = subprocess.run(
            [BASH, str(script_dir / "ensure_venv.sh"), "--quiet"],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            env=child_env({"HOME": str(home), "PATH": "/usr/bin:/bin"}),
        )
        assert r.returncode != 0
        assert "VIOLATION" in r.stderr and "unlisted MCP package mcp-server-git" in r.stderr
        assert not (script_dir / ".venv").exists()
