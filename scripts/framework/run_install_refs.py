#!/usr/bin/env python3
"""Run the protected install-completeness check (tests/framework/install_refs) in an isolated pytest.

Protected runner (ADR-2542 D4.7, #2653 S2a-1). Stdlib only. Start it as
`<interpreter> -I -B scripts/framework/run_install_refs.py --mode {inner|ci|slow}`.

Exit codes: 0 pass; 1 tests or result check failed; 2 usage; 3 refusal (a trust,
layout or policy precondition failed before pytest started); 4 pytest timed out.
There is no option, variable or file that disables a defence.
"""

from __future__ import annotations

import sys

# Step 1 (D-SELF) runs before any other import so that a planted module in the cwd or a
# PYTHON* variable cannot run first on an unisolated start.
if __name__ == "__main__" and (sys.flags.isolated != 1 or sys.flags.dont_write_bytecode != 1):
    sys.stderr.write("install-refs: REFUSED [D-SELF] runner must be started with -I -B\n")
    raise SystemExit(3)

# isort: split
import argparse  # noqa: E402
import configparser  # noqa: E402
import contextlib  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import sysconfig  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import typing  # noqa: E402
import xml.etree.ElementTree  # noqa: E402
from pathlib import Path  # noqa: E402

_BOOT_TIMEOUT_S_GIT = 60
_BOOT_KILL_WAIT_S = 10
_MODES = ("inner", "ci", "slow")
_ID_RE = re.compile(r"^check_[a-z0-9_]+\.py::test_[A-Za-z0-9_]+(\[[A-Za-z0-9_.-]+\])?$")
_FUNC_RE = re.compile(r"^test_[A-Za-z0-9_]+$")
_ACL_XATTRS = ("system.posix_acl_access", "system.posix_acl_default")
# Linux errno ENOTSUP (== EOPNOTSUPP). The errno module is not on the allowlist.
_ENOTSUP = 95
_POLICY_INT_KEYS = (
    "floor_inner",
    "floor_ci",
    "floor_slow",
    "timeout_s_inner",
    "timeout_s_ci",
    "timeout_s_slow",
    "timeout_s_git",
    "kill_wait_s",
)


class Refused(Exception):
    """A pre-pytest precondition failed: args are (defence id, reason)."""


class GitError(Exception):
    pass


class ResultFailure(Exception):
    """The result check failed: args are (reason, counts dict)."""


class Bounded(typing.NamedTuple):
    outcome: str
    rc: typing.Optional[int]
    stdout: bytes
    stderr: bytes
    elapsed_s: float


class Junit(typing.NamedTuple):
    ok: bool
    tests: int
    failures: int
    errors: int
    skipped: int
    cases: tuple


def _oneline(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}".replace("\n", " ").replace("\r", " ")


@contextlib.contextmanager
def _mapped(*pairs):
    """Map an exception raised in one step to that step's refusal ID (R-3)."""
    try:
        yield
    except Refused:
        raise
    except Exception as exc:
        for types, tag in pairs:
            if isinstance(exc, types):
                raise Refused(tag, _oneline(exc)) from exc
        raise Refused("D-INTERNAL", _oneline(exc)) from exc


def _printable(text: str) -> str:
    """Escape control characters so a hostile node ID cannot forge or split an output line."""
    return "".join(c if 0x20 <= ord(c) != 0x7F else f"\\x{ord(c):02x}" for c in text)


def _on_sigterm(signum, frame):
    os.write(2, b"install-refs: INTERRUPTED SIGTERM (exit 143)\n")
    raise SystemExit(143)


def _git_env() -> dict:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
    }


def _allowlisted_env(tmp: Path, repo: Path, anchor: str, mode: str) -> dict:
    env = {}
    env.update(_git_env())
    env.update(
        {
            "HOME": f"{tmp}/home",
            "TMPDIR": f"{tmp}/tmp",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",  # IR-DEFENCE: D-AUTOLOAD
            "HOS_IR_REPO": str(repo),
            "HOS_IR_ANCHOR": anchor,
            "HOS_IR_MODE": mode,
            "HOS_IR_PYTHON": sys.executable,
        }
    )
    return env


def _git(args, *, cwd, timeout, kill_wait) -> bytes:
    """Bounded git call (section 4.8). Raises GitError, never returns partial output."""
    try:
        proc = subprocess.Popen(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args],
            cwd=str(cwd),
            env=_git_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        raise GitError(f"git {args[0]}: {_oneline(exc)}") from exc
    pgid = proc.pid
    outcome = "exited"
    out, err = b"", b""
    try:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            outcome = "timeout"
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                out, err = proc.communicate(timeout=kill_wait)
            except subprocess.TimeoutExpired:
                for pipe in (proc.stdout, proc.stderr):
                    if pipe is not None:
                        pipe.close()
                try:
                    proc.wait(timeout=kill_wait)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if outcome == "timeout":
        raise GitError(f"git {args[0]}: timeout after {timeout}s")
    rc = proc.returncode
    if rc is None or rc != 0:
        text = err[:2048].decode("utf-8", "replace").strip().replace("\n", " ")
        raise GitError(f"git {args[0]}: rc={rc}: {text}")
    return out


def _launch_pytest(argv, *, cwd, env, timeout, kill_wait) -> Bounded:
    """The runner's only interpreter start (exemption 1, bounded launch of section 4.8)."""
    started = time.monotonic()
    proc = subprocess.Popen(
        argv,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    pgid = proc.pid
    timed_out = False
    out, err = b"", b""
    try:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                out, err = proc.communicate(timeout=kill_wait)
            except subprocess.TimeoutExpired:
                for pipe in (proc.stdout, proc.stderr):
                    if pipe is not None:
                        pipe.close()
                try:
                    proc.wait(timeout=kill_wait)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    elapsed = time.monotonic() - started
    rc = proc.returncode
    if timed_out:
        return Bounded("timeout", None, out, err, elapsed)
    if rc is None:
        return Bounded("signal", -1, out, err, elapsed)
    return Bounded("signal" if rc < 0 else "exited", rc, out, err, elapsed)


def _walk_error(exc: OSError) -> None:
    """os.walk onerror: an unreadable directory is a refusal, never a silent skip."""
    raise exc


def _refuse_pkg_init(checkdir: Path) -> None:
    """D-LAYOUT: no `__init__.py` and no symlink anywhere under the check directory."""
    try:
        offenders = []
        for dirpath, dirnames, filenames in os.walk(
            checkdir, followlinks=False, onerror=_walk_error
        ):
            for name in list(dirnames) + list(filenames):
                full = os.path.join(dirpath, name)
                if name == "__init__.py" or os.path.islink(full):
                    offenders.append(full)
    except OSError as exc:
        raise Refused("D-LAYOUT", _oneline(exc)) from exc
    if offenders:
        raise Refused(
            "D-LAYOUT", f"package marker or symlink in check directory: {sorted(offenders)[0]}"
        )


def _site_dirs() -> list:
    found = set()
    paths = sysconfig.get_paths()
    for key in ("purelib", "platlib"):
        found.add(os.path.realpath(paths[key]))
    for entry in tuple(sys.path):
        if entry and os.path.basename(entry) in ("site-packages", "dist-packages"):
            if os.path.isdir(entry):
                found.add(os.path.realpath(entry))
    return sorted(found)


def _startup_hook(directory: str) -> typing.Optional[str]:
    try:
        entries = sorted(os.scandir(directory), key=lambda e: e.name)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Refused(
            "D-INTERP",
            f"unreadable site-packages directory ({type(exc).__name__}): {directory}",
        ) from exc
    for entry in entries:
        stem = entry.name.split(".")[0]
        if entry.name.endswith(".pth") or stem in ("sitecustomize", "usercustomize"):
            return os.path.join(directory, entry.name)
    return None


def _check_interpreter(repo: Path, anchor: str, policy: dict) -> None:
    """D-INTERP: interpreter version, in-tree location and site-packages startup hooks."""
    prefix = policy["prefix"]
    timeout = policy["timeout_s_git"]
    kill_wait = policy["kill_wait_s"]
    if sys.version_info < (3, 11):
        raise Refused(
            "D-INTERP",
            "interpreter older than 3.11 (check code needs tomllib): "
            f"{sys.version_info[0]}.{sys.version_info[1]}",
        )
    paths = sysconfig.get_paths()
    candidates = [sys.executable, os.path.realpath(sys.executable)]
    candidates += [sys.prefix, sys.base_prefix, sys.exec_prefix]
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        candidates.append(paths[key])
    repo_real = os.path.realpath(repo)
    allowed_root = os.path.join(repo_real, prefix)
    inside = False
    for cand in candidates:
        real = os.path.realpath(cand)
        if real != repo_real and not real.startswith(repo_real + os.sep):
            continue
        if real != allowed_root and not real.startswith(allowed_root + os.sep):
            raise Refused("D-INTERP", f"interpreter path inside the repo outside {prefix}: {cand}")
        inside = True
    if inside:
        try:
            tracked = (
                _git(
                    ["ls-tree", "-r", "--name-only", anchor, "--", prefix],
                    cwd=repo,
                    timeout=timeout,
                    kill_wait=kill_wait,
                )
                .decode("utf-8", "replace")
                .splitlines()
            )
            tracked += (
                _git(["ls-files", "--", prefix], cwd=repo, timeout=timeout, kill_wait=kill_wait)
                .decode("utf-8", "replace")
                .splitlines()
            )
        except GitError as exc:
            raise Refused("D-GIT", _oneline(exc)) from exc
        if tracked:
            raise Refused("D-INTERP", f"tracked file under {prefix}: {sorted(tracked)[0]}")
    hooks = []
    for directory in _site_dirs():
        hook = _startup_hook(directory)
        if hook is not None:
            hooks.append(hook)
    if hooks:
        raise Refused("D-INTERP", f"startup hook in interpreter site-packages: {sorted(hooks)[0]}")


def trusted_base_failure(base: str) -> typing.Optional[str]:
    """Return a reason naming the first untrusted directory from / to `base`, else None.

    Trusted: owned by the current uid or root, not group- or other-writable (a sticky bit
    is no exemption), and carrying no extended ACL. An ACL that cannot be read is untrusted
    unless the filesystem reports that it has none to give (ENOTSUP).
    """
    parts = Path(base).parts
    me = os.geteuid()
    for i in range(1, len(parts) + 1):
        directory = os.path.join(*parts[:i])
        try:
            st = os.stat(directory)
        except OSError as exc:
            return f"{directory} (cannot stat: {type(exc).__name__})"
        if st.st_uid != me and st.st_uid != 0:
            return f"{directory} (owned by uid {st.st_uid})"
        if st.st_mode & 0o022:
            return f"{directory} (group- or other-writable)"
        try:
            names = os.listxattr(directory)
        except OSError as exc:
            if exc.errno == _ENOTSUP:
                continue
            return f"{directory} (ACL unreadable: {type(exc).__name__})"
        if any(name in _ACL_XATTRS for name in names):
            return f"{directory} (extended ACL)"
    return None


def _split(value: str) -> list:
    return value.split()


def _load_policy(checkdir: Path, mode: str) -> dict:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string((checkdir / "install_refs.ini").read_text(encoding="utf-8"))
    section = parser["install_refs"]
    policy: dict = {}
    for key in _POLICY_INT_KEYS:
        value = int(section[key].strip())
        if value < 1:
            raise ValueError(f"{key} must be >= 1")
        policy[key] = value
    required = _split(section["required_ids"])
    functions = _split(section["mutation_functions"])
    if not required or len(set(required)) != len(required):
        raise ValueError("required_ids must be a non-empty list of distinct IDs")
    for node in required:
        if not _ID_RE.match(node):
            raise ValueError(f"malformed required id: {node}")
    if len(set(functions)) != len(functions) or not all(_FUNC_RE.match(f) for f in functions):
        raise ValueError("mutation_functions must be distinct test function names")
    if mode == "inner":
        required = [r for r in required if r.split("::")[1].split("[")[0] not in functions]
    if not 1 <= len(required) <= policy[f"floor_{mode}"]:
        raise ValueError("effective required set must be 1..floor")
    policy["required"] = required
    policy["marker"] = section[f"marker_{mode}"].strip()
    policy["prefix"] = section["trusted_venv_prefix"].strip()
    if policy["prefix"] != "scripts/oversight/.venv":
        raise ValueError("trusted_venv_prefix must be scripts/oversight/.venv")
    return policy


def _node_id(classname: str, name: str) -> str:
    return f"{classname.replace('.', '/')}.py::{name}"


def _parse_junit(path: Path) -> Junit:
    try:
        if not path.is_file():
            return Junit(False, 0, 0, 0, 0, ())
        root = xml.etree.ElementTree.parse(path).getroot()
    except (OSError, xml.etree.ElementTree.ParseError):
        return Junit(False, 0, 0, 0, 0, ())
    suites = list(root) if root.tag == "testsuites" else [root]
    suites = [s for s in suites if s.tag == "testsuite"]
    if not suites:
        return Junit(False, 0, 0, 0, 0, ())

    try:
        counts = {
            attr: sum(int(s.attrib.get(attr, "0")) for s in suites)
            for attr in ("tests", "failures", "errors", "skipped")
        }
        if any(
            int(s.attrib.get(attr, "0")) < 0
            for s in suites
            for attr in ("tests", "failures", "errors", "skipped")
        ):
            raise ValueError("negative count")
    except ValueError:
        return Junit(False, 0, 0, 0, 0, ())

    cases = []
    for suite in suites:
        for case in suite.iter("testcase"):
            kids = {child.tag for child in case}
            if "failure" in kids:
                outcome = "failed"
            elif "error" in kids:
                outcome = "error"
            elif "skipped" in kids:
                outcome = "skipped"
            else:
                outcome = "passed"
            cases.append(
                (_node_id(case.attrib.get("classname", ""), case.attrib.get("name", "")), outcome)
            )
    return Junit(
        True,
        counts["tests"],
        counts["failures"],
        counts["errors"],
        counts["skipped"],
        tuple(sorted(cases)),
    )


def _counts(junit: Junit, floor: int, missing: int) -> dict:
    return {
        "tests": junit.tests,
        "floor": floor,
        "failures": junit.failures,
        "errors": junit.errors,
        "skipped": junit.skipped,
        "missing_required": missing,
    }


def _check_counts(rc: typing.Optional[int], junit: Junit, floor: int, required: list) -> None:
    """D-FLOOR: exact collected count, no failure or skip, every required ID passed once."""
    ids = [node for node, _ in junit.cases]
    missing = [r for r in required if ids.count(r) != 1 or (r, "passed") not in junit.cases]
    counts = _counts(junit, floor, len(missing))
    if rc != 0:
        raise ResultFailure("rc", counts)
    if not junit.ok:
        raise ResultFailure("junit", counts)
    if not junit.tests == len(junit.cases) == floor:
        raise ResultFailure("count" if junit.tests != len(junit.cases) else "floor", counts)
    if (
        junit.failures
        or junit.errors
        or junit.skipped
        or any(o != "passed" for _, o in junit.cases)
    ):
        raise ResultFailure("outcome", counts)
    if missing:
        for node in missing:
            print(f"install-refs: MISSING {_printable(node)}")
        raise ResultFailure("required", counts)


def _emit(stream, data: bytes) -> None:
    stream.write(data.decode("utf-8", "replace"))
    stream.flush()


def _resolve_layout(runner: Path) -> tuple:
    """D-LAYOUT: the runner and the check directory are regular, with no symlink on the path."""
    with _mapped((OSError, "D-LAYOUT")):
        if runner.is_symlink() or not runner.is_file():
            raise Refused("D-LAYOUT", f"runner is not a regular file: {runner}")
        repo = Path(os.path.realpath(runner)).parents[2]
        checkdir = repo / "tests" / "framework" / "install_refs"
        if checkdir.is_symlink() or not checkdir.is_dir():
            raise Refused("D-LAYOUT", f"check directory is not a regular directory: {checkdir}")
        if os.path.realpath(checkdir) != os.path.join(
            str(repo), "tests", "framework", "install_refs"
        ):
            raise Refused("D-LAYOUT", f"check directory path contains a symlink: {checkdir}")
    return repo, checkdir


def _run(mode: str, started: float) -> int:
    # Step 1 (self-isolation) is the module-level check above the imports.
    # Step 2: paths.
    repo, checkdir = _resolve_layout(Path(__file__))
    # Step 3: anchor.
    with _mapped((GitError, "D-GIT")):
        anchor = (
            _git(
                ["rev-parse", "--verify", "HEAD^{commit}"],
                cwd=repo,
                timeout=_BOOT_TIMEOUT_S_GIT,
                kill_wait=_BOOT_KILL_WAIT_S,
            )
            .decode("ascii", "replace")
            .strip()
        )
    # Step 4: layout.
    _refuse_pkg_init(checkdir)  # IR-DEFENCE: D-LAYOUT
    # Step 5: policy.
    with _mapped(
        (configparser.Error, "D-POLICY"),
        (ValueError, "D-POLICY"),
        (UnicodeDecodeError, "D-POLICY"),
        (KeyError, "D-POLICY"),
        (OSError, "D-POLICY"),
    ):
        policy = _load_policy(checkdir, mode)
    kill_wait = policy["kill_wait_s"]
    # Step 6: interpreter trust.
    _check_interpreter(repo, anchor, policy)  # IR-DEFENCE: D-INTERP
    # The SIGTERM handler precedes the step-7 temp root so that it is always in cleanup scope.
    signal.signal(signal.SIGTERM, _on_sigterm)
    # Step 7: temp root.
    with _mapped((OSError, "D-TMP")):
        raw = os.environ.get("TMPDIR", "")
        if not raw or not os.path.isabs(raw):
            raise Refused("D-TMP", f"TMPDIR must be an absolute path: {raw!r}")
        base = os.path.realpath(raw)
        failure = trusted_base_failure(base)
        if failure is not None:
            raise Refused("D-TMP", f"TMPDIR is not a trusted per-user base: {failure}")
    tmp: typing.Optional[Path] = None
    try:
        with _mapped((OSError, "D-TMP")):
            tmp = Path(tempfile.mkdtemp(prefix="hos-ir-", dir=base))
            for sub in ("pyc", "home", "tmp"):
                (tmp / sub).mkdir(mode=0o700)
        env = _allowlisted_env(tmp, repo, anchor, mode)  # IR-DEFENCE: D-ENV
        marker_args = ["-m", policy["marker"]] if policy["marker"] else []
        argv = [
            sys.executable,
            "-I",  # IR-DEFENCE: D-ISO
            "-B",
            f"-Xpycache_prefix={tmp}/pyc",  # IR-DEFENCE: D-PYC
            "-m",
            "pytest",
            f"-c={checkdir}/install_refs.ini",  # IR-DEFENCE: D-CFG
            f"--rootdir={checkdir}",  # IR-DEFENCE: D-CFG
            "--noconftest",  # IR-DEFENCE: D-NOCONF
            "-p",
            "no:cacheprovider",
            "--import-mode=prepend",
            "--junitxml",
            f"{tmp}/junit.xml",
            *marker_args,
            "-q",
            str(checkdir),
        ]
        # Step 8: launch.
        timeout_key = f"timeout_s_{mode}"
        with _mapped((OSError, "D-LAUNCH")):
            result = _launch_pytest(
                argv, cwd=repo, env=env, timeout=policy[timeout_key], kill_wait=kill_wait
            )
        _emit(sys.stdout, result.stdout)
        _emit(sys.stderr, result.stderr)
        if result.outcome == "timeout":
            print(
                f"install-refs: TIMEOUT pytest {timeout_key}={policy[timeout_key]}", file=sys.stderr
            )
            return 4
        floor = policy[f"floor_{mode}"]
        required = policy["required"]
        # Step 9: result check.
        with _mapped():
            junit = _parse_junit(tmp / "junit.xml")
            for node, outcome in junit.cases:
                print(f"install-refs: TEST {_printable(node)} {outcome}")
            try:
                if result.outcome == "signal":
                    raise ResultFailure("rc", _counts(junit, floor, 0))
                _check_counts(result.rc, junit, floor, required)  # IR-DEFENCE: D-FLOOR
            except ResultFailure as failure_exc:
                reason, counts = failure_exc.args
                print(
                    f"install-refs: FAIL [D-FLOOR] {reason} (tests={counts['tests']} floor={counts['floor']} "
                    f"failures={counts['failures']} errors={counts['errors']} skipped={counts['skipped']} "
                    f"missing_required={counts['missing_required']})"
                )
                return 1
            wall = time.monotonic() - started
            print(
                f"install-refs: PASS mode={mode} tests={junit.tests} floor={floor} "
                f"required={len(policy['required'])} wall_s={wall:.1f} anchor={anchor[:9]}"
            )
        return 0
    finally:
        if tmp is not None:
            with contextlib.suppress(OSError):
                shutil.rmtree(tmp)


def main(argv=None) -> int:
    pass  # IR-SENTINEL-HOOK
    started = time.monotonic()
    parser = argparse.ArgumentParser(prog="run_install_refs.py")
    parser.add_argument("--mode", required=True, choices=_MODES)
    args = parser.parse_args(argv)
    try:
        return _run(args.mode, started)
    except Refused as exc:
        tag, reason = exc.args
        print(f"install-refs: REFUSED [{tag}] {reason}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - R-3: no traceback may escape a pre-launch step
        print(f"install-refs: REFUSED [D-INTERNAL] {_oneline(exc)}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
