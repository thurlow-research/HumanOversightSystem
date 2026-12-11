"""#2429 item 4 — the vendor CLIs (agy, codex) never receive credential variables.

`vendor_invoke()` is the single launch seam for agy/codex (ADR-1683 D-1/D-2). It
removes credential NAMES from the vendor's environment with `env -u` (names only in argv).
These tests use fake vendors that dump their environment, with sentinel values.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.tmp_hygiene import child_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "run_second_review.sh"
_VENDOR_INVOKE_SH = _REPO_ROOT / "scripts" / "oversight" / "lib" / "vendor_invoke.sh"

# name -> sentinel value; every one must be scrubbed.
_SECRETS = {
    "GH_TOKEN": "sentinel-gh-token-aaaa",  # pragma: allowlist secret
    "GITHUB_TOKEN": "sentinel-github-token-bbbb",  # pragma: allowlist secret
    "CLAUDE_CODE_OAUTH_TOKEN": "sentinel-oauth-cccc",  # pragma: allowlist secret
    "ANTHROPIC_API_KEY": "sentinel-anthropic-dddd",  # pragma: allowlist secret
    "HOS_WORKER_PEM": "sentinel-pem-eeee",  # pragma: allowlist secret
    "SOME_SERVICE_KEY": "sentinel-svckey-ffff",  # pragma: allowlist secret
    "MY_SECRET": "sentinel-secret-gggg",  # pragma: allowlist secret
    "gh_token": "sentinel-lower-hhhh",  # pragma: allowlist secret
}
# name -> value; every one must pass through unchanged.
_PASSTHROUGH = {
    "OPENAI_API_KEY": "keep-openai-1111",  # pragma: allowlist secret
    "CODEX_API_KEY": "keep-codex-2222",  # pragma: allowlist secret
    "GEMINI_API_KEY": "keep-gemini-3333",  # pragma: allowlist secret
    "GOOGLE_API_KEY": "keep-google-4444",  # pragma: allowlist secret
    "GOOGLE_APPLICATION_CREDENTIALS": "/keep/creds-5555.json",  # pragma: allowlist secret
    "HOS_CYCLE_ID": "keep-cycle-6666",  # pragma: allowlist secret
    # spaces, '=', a newline and a glob char must survive the env -i rebuild intact
    "HOS_ODD_VALUE": "a b=c\nd*e",
}


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


_DUMPER = """\
import os, sys
data = b"\\0".join(k + b"=" + v for k, v in os.environb.items())
with open(sys.argv[1], "wb") as fh:
    fh.write(data)
"""


def _dump_path(tmp_path: Path, vendor: str) -> Path:
    return tmp_path / f"vendor_env.{vendor}.bin"


def _fake_vendors(tmp_path: Path, sleep: int = 0) -> tuple[Path, dict[str, Path]]:
    """Fake agy and codex that dump their environment (NUL-joined k=v, portable:
    no GNU `env -0`) to one file per vendor."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    dumper = tmp_path / "dump_env.py"
    dumper.write_text(_DUMPER)
    dumps = {}
    for vendor in ("agy", "codex"):
        dumps[vendor] = _dump_path(tmp_path, vendor)
        _write_exec(
            fake_bin / vendor,
            f"""#!/bin/bash
cat > /dev/null
echo "$@" > "{tmp_path}/argv.{vendor}.txt"
{f"sleep {sleep}" if sleep else ":"}
"{sys.executable}" "{dumper}" "{dumps[vendor]}"
printf '%s' '{{"reviewer":"{vendor}","findings":[],"verdict":"approve","summary":"ok"}}'
""",
        )
    return fake_bin, dumps


def _parse_env(dump: Path) -> dict[str, str]:
    out = {}
    for item in dump.read_bytes().split(b"\0"):
        if b"=" in item:
            k, _, v = item.partition(b"=")
            out[k.decode()] = v.decode()
    return out


def _env(tmp_path: Path, fake_bin: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    for k in list(env):
        if k.upper() in {n.upper() for n in _SECRETS}:
            del env[k]
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    env["TMPDIR"] = str(tmp_path / "isolated_tmp")
    (tmp_path / "isolated_tmp").mkdir(exist_ok=True)
    env.update(_SECRETS)
    env.update(_PASSTHROUGH)
    env.update(extra or {})
    scoped = child_env(env)
    assert scoped is not None
    return scoped


def _run_snippet(
    tmp_path: Path, fake_bin: Path, body: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'source "{_VENDOR_INVOKE_SH}"\n{body}\n')
    return subprocess.run(
        ["bash", str(snippet)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=_env(tmp_path, fake_bin, extra_env),
    )


_CALL = """
prompt=$(vendor_invoke_tmpfile); printf 'hello' > "$prompt"
out=$(vendor_invoke_tmpfile)
vendor_invoke {vendor} 30 "$prompt" "$out" --flag
echo "rc=$?" >&2
"""


@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_credentials_never_reach_the_vendor(tmp_path, vendor):
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps[vendor]
    r = _run_snippet(tmp_path, fake_bin, _CALL.format(vendor=vendor))
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dump)
    raw = dump.read_bytes().decode()
    for name, value in _SECRETS.items():
        assert name not in seen, f"{name} reached {vendor}"
        assert value not in raw, f"value of {name} reached {vendor}"


@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_vendor_auth_and_ordinary_env_pass_through(tmp_path, vendor):
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps[vendor]
    r = _run_snippet(tmp_path, fake_bin, _CALL.format(vendor=vendor))
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dump)
    for name, value in _PASSTHROUGH.items():
        assert seen.get(name) == value, name
    assert seen.get("HOME") == os.environ["HOME"]
    assert seen.get("PATH", "").startswith(str(fake_bin))


def test_caller_shell_keeps_its_exported_credentials(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = (
        _CALL.format(vendor="agy")
        + """
[[ "$GH_TOKEN" == "sentinel-gh-token-aaaa" ]] || { echo "LOST_VALUE" >&2; exit 3; }
declare -p GH_TOKEN | grep -q -- '-x' || { echo "NOT_EXPORTED" >&2; exit 4; }
echo CALLER_OK >&2
"""
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert r.returncode == 0, r.stderr
    assert "CALLER_OK" in r.stderr


def test_variable_exported_after_sourcing_is_still_scrubbed(tmp_path):
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["codex"]
    body = "export LATE_ADDED_TOKEN=sentinel-late-iiii\n" + _CALL.format(vendor="codex")
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    assert "LATE_ADDED_TOKEN" not in _parse_env(dump)
    assert "sentinel-late-iiii" not in dump.read_bytes().decode()


def test_sentinels_never_appear_in_stderr_or_vendor_invoke_stderr(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = _CALL.format(vendor="agy") + 'echo "VIS=$VENDOR_INVOKE_STDERR" >&2\n'
    r = _run_snippet(tmp_path, fake_bin, body)
    for value in _SECRETS.values():
        assert value not in r.stderr
        assert value not in r.stdout


def test_run_second_review_seam_vendor_never_sees_the_token(tmp_path):
    """End to end through scripts/run_second_review.sh with GH_TOKEN exported."""
    (tmp_path / "target.py").write_text("def f():\n    return 1\n")
    fake_bin, dumps = _fake_vendors(tmp_path)
    r = subprocess.run(
        [
            "bash",
            str(_SCRIPT),
            "--files",
            "target.py",
            "--step",
            "3",
            "--tier",
            "MEDIUM",
            "--score",
            "0.5",
        ],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=120,
        env=_env(tmp_path, fake_bin),
    )
    assert r.returncode == 0, f"stdout={r.stdout}\nstderr={r.stderr}"
    ran = [d for d in dumps.values() if d.exists()]
    assert ran, "no fake vendor ran"
    for dump in ran:
        seen = _parse_env(dump)
        raw = dump.read_bytes().decode()
        for name, value in _SECRETS.items():
            assert name not in seen
            assert value not in raw
        assert seen.get("OPENAI_API_KEY") == "keep-openai-1111"


_CORE_NAMES = [
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "HOS_WORKER_PEM",
    "HOS_OVERSEER_PEM",
    "HOS_HUMAN_PEM",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS",
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "SSH_AUTH_SOCK",
]


def _marker_vendors(tmp_path: Path) -> tuple[Path, Path]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    marker = tmp_path / "vendor_ran.marker"
    for vendor in ("agy", "codex"):
        _write_exec(fake_bin / vendor, f"#!/bin/sh\ncat > /dev/null\ntouch {marker}\necho x\n")
    return fake_bin, marker


def _env_stub(tmp_path: Path, dash_zero_body: str) -> str:
    """Bash that puts a stub `env` on PATH (for the call only). For `-0` it runs
    `dash_zero_body`; otherwise it execs the real env."""
    real_env = subprocess.run(
        ["bash", "-c", "command -v env"], capture_output=True, text=True, check=True
    ).stdout.strip()
    stub_dir = tmp_path / "stub_env"
    stub_dir.mkdir(exist_ok=True)
    _write_exec(
        stub_dir / "env",
        f'#!/bin/sh\nif [ "$1" = "-0" ]; then\n{dash_zero_body}\nfi\nexec {real_env} "$@"\n',
    )
    return f'PATH="{stub_dir}:$PATH"\n'


def _refusal_body(vendor: str, pre: str) -> str:
    return (
        'prompt=$(vendor_invoke_tmpfile); printf hello > "$prompt"; out=$(vendor_invoke_tmpfile)\n'
        + pre
        + f'vendor_invoke {vendor} 30 "$prompt" "$out"\n'
        + 'echo "rc=$? CLASS=$VENDOR_INVOKE_CLASS DETAIL=$VENDOR_INVOKE_DETAIL" >&2\n'
        + 'echo "VIS=$VENDOR_INVOKE_STDERR" >&2\n'
    )


_REFUSED = "rc=1 CLASS=harness DETAIL=env_scrub_failed"


@pytest.mark.parametrize(
    "dash_zero_body",
    [
        "exit 1",
        "exit 0",  # empty listing
        "printf 'PATH=/bin\\0NOEQUALS\\0'; exit 0",  # entry without '='
        "printf 'PATH=/bin\\0=novalue\\0'; exit 0",  # empty name
    ],
    ids=["env0_fails", "empty_listing", "entry_without_equals", "entry_with_empty_name"],
)
@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_untrusted_env_listing_refuses_to_launch(tmp_path, vendor, dash_zero_body):
    fake_bin, marker = _marker_vendors(tmp_path)
    pre = _env_stub(tmp_path, dash_zero_body)
    r = _run_snippet(tmp_path, fake_bin, _refusal_body(vendor, pre))
    assert _REFUSED in r.stderr, r.stderr
    assert not marker.exists(), "vendor was launched despite an untrusted listing"
    # refusal text: names the detail and the vendor; same line on stderr
    vis = [ln for ln in r.stderr.splitlines() if ln.startswith("VIS=")][0][4:]
    assert "env_scrub_failed" in vis and f"'{vendor}'" in vis
    assert vis in r.stderr.replace("VIS=" + vis, "")
    for value in _SECRETS.values():
        assert value not in r.stderr


def test_core_set_is_scrubbed_even_if_pattern_arm_is_subverted(tmp_path):
    """Override the policy so it scrubs NOTHING: the launch still passes the core set."""
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["agy"]
    exports = "".join(f"export {n}=sentinel-core-{i}\n" for i, n in enumerate(_CORE_NAMES))
    body = (
        exports
        + "_vendor_invoke_scrub_names() { _VENDOR_INVOKE_SCRUB_NAMES=(); return 0; }\n"
        + 'printf "%s\\n" "${_VENDOR_INVOKE_CORE_SCRUB[@]}" > '
        + f'"{tmp_path}/core.txt"\n'
        + _CALL.format(vendor="agy")
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    assert (tmp_path / "core.txt").read_text().split() == _CORE_NAMES
    raw = dump.read_bytes().decode()
    seen = _parse_env(dump)
    for i, name in enumerate(_CORE_NAMES):
        assert name not in seen, name
        assert f"sentinel-core-{i}" not in raw


def test_core_name_is_listed_exactly_once_by_the_policy(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    r = _run_snippet(tmp_path, fake_bin, _scrub_names_snippet("export GH_TOKEN=x\n"))
    assert "scrub_rc=0" in r.stderr, r.stderr
    assert r.stderr.splitlines().count("SCRUB:GH_TOKEN") == 1


def test_core_membership_is_exact_not_prefix(tmp_path):
    """GH, HOS_WORKER and CLAUDE_CODE are prefixes of core names and match no
    pattern: they must REACH the vendor (an `is_core` prefix match would drop them)."""
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["agy"]
    body = "export GH=v1 HOS_WORKER=v2 CLAUDE_CODE=v3\n" + _CALL.format(vendor="agy")
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dump)
    assert (seen.get("GH"), seen.get("HOS_WORKER"), seen.get("CLAUDE_CODE")) == ("v1", "v2", "v3")


def test_extra_argv_still_reaches_the_vendor(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    r = _run_snippet(tmp_path, fake_bin, _CALL.format(vendor="agy"))
    assert "rc=0" in r.stderr, r.stderr
    assert (tmp_path / "argv.agy.txt").read_text().strip() == "--flag"


def test_non_identifier_entries_are_classified_from_the_full_environment(tmp_path):
    """codex HIGH (CWE-200): bash passes `OTHER-TOKEN` to children but `compgen -e`
    does not list it. Names now come from `env -0`, so it is scrubbed; a
    non-matching odd name (`weird.name`) passes like any other."""
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["agy"]
    r = _run_snippet(
        tmp_path,
        fake_bin,
        'env | grep -q "^OTHER-TOKEN=" && echo "INHERITED" >&2\n' + _CALL.format(vendor="agy"),
        extra_env={"OTHER-TOKEN": "sentinel-hyphen-jjjj", "weird.name": "keep-dot-kkkk"},
    )
    assert "INHERITED" in r.stderr, "harness did not inherit the non-identifier entry"
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dump)
    assert "OTHER-TOKEN" not in seen
    assert "sentinel-hyphen-jjjj" not in dump.read_bytes().decode()
    assert seen.get("weird.name") == "keep-dot-kkkk"
    for name, value in _PASSTHROUGH.items():
        assert seen.get(name) == value, name
    assert seen.get("HOME") == os.environ["HOME"]


def _descendants(root: int) -> set[int]:
    """PIDs of `root` and all its descendants, via PPID in /proc/<pid>/stat."""
    parent: dict[int, int] = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                stat_text = (entry / "stat").read_text()
                # comm may contain spaces/parens: PPID is the 2nd field after the last ')'
                parent[int(entry.name)] = int(stat_text.rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
    tree = {root}
    grew = True
    while grew:
        grew = False
        for pid, ppid in parent.items():
            if ppid in tree and pid not in tree:
                tree.add(pid)
                grew = True
    return tree


def _scan_cmdlines_while_running(
    snippet: Path, env: dict[str, str], cwd: Path, deadline_s: float = 60.0
) -> bytes:
    """Run the snippet and snapshot the cmdline of its process tree (only) until it
    exits. Kills it and fails on the deadline; asserts a clean exit."""
    proc = subprocess.Popen(
        ["bash", str(snippet)],
        cwd=str(cwd),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    seen = b""
    end = time.monotonic() + deadline_s
    while proc.poll() is None:
        if time.monotonic() > end:
            proc.kill()
            proc.wait()
            pytest.fail(f"snippet did not finish within {deadline_s}s")
        for pid in _descendants(proc.pid):
            try:
                seen += Path(f"/proc/{pid}/cmdline").read_bytes() + b"\n"
            except OSError:
                continue
        time.sleep(0.02)
    assert proc.returncode == 0, f"snippet exited {proc.returncode}"
    return seen


@pytest.mark.skipif(not Path("/proc/self/cmdline").exists(), reason="needs /proc")
def test_no_value_ever_appears_in_any_process_argv(tmp_path):
    """CWE-214: `timeout` stays alive as the parent for the whole vendor run, so
    anything in the launch argv is world-readable. Only NAMES may be there."""
    fake_bin, dumps = _fake_vendors(tmp_path, sleep=2)
    snippet = tmp_path / "argv_snippet.sh"
    snippet.write_text(f'source "{_VENDOR_INVOKE_SH}"\n' + _CALL.format(vendor="agy"))
    seen = _scan_cmdlines_while_running(snippet, _env(tmp_path, fake_bin), tmp_path)
    assert b"GH_TOKEN" in seen, "scan never observed the launch argv (timeout/env -u)"
    values = [v for n, v in {**_SECRETS, **_PASSTHROUGH}.items() if n != "HOS_ODD_VALUE"]
    for value in values:
        assert value.encode() not in seen, f"value {value!r} appeared in a process argv"
    # the kept vendor-auth value still reaches the vendor, via the environment
    assert _parse_env(dumps["agy"]).get("OPENAI_API_KEY") == "keep-openai-1111"


def test_allowlist_is_case_sensitive_lowercase_vendor_key_is_scrubbed(tmp_path):
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["agy"]
    body = "export openai_api_key=sentinel-lower-openai\n" + _CALL.format(vendor="agy")
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    assert "openai_api_key" not in _parse_env(dump)
    assert "sentinel-lower-openai" not in dump.read_bytes().decode()
    assert _parse_env(dump).get("OPENAI_API_KEY") == "keep-openai-1111"


@pytest.mark.skipif(
    "tr_tr.utf8"
    not in subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.lower(),
    reason="tr_TR locale not installed",
)
def test_matching_is_locale_independent_under_turkish_locale(tmp_path):
    """Under tr_TR `i`/`I` fold differently; `github_thing` must still match
    GITHUB_* and `passwd_x`-style names must still be scrubbed."""
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["agy"]
    body = (
        "export LC_ALL=tr_TR.UTF-8\n"
        "export github_thing=sentinel-tr-1 Pem_Path=sentinel-tr-2 my_Token=sentinel-tr-3\n"
        + _CALL.format(vendor="agy")
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dump)
    raw = dump.read_bytes().decode()
    for name in ("github_thing", "Pem_Path", "my_Token"):
        assert name not in seen, name
    for v in ("sentinel-tr-1", "sentinel-tr-2", "sentinel-tr-3"):
        assert v not in raw


def test_nocasematch_state_is_restored_on_return(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = (
        "shopt -u nocasematch; _vendor_invoke_matches_pattern FOO_TOKEN\n"
        'shopt -q nocasematch && echo "LEAK_ON" >&2\n'
        "shopt -s nocasematch; _vendor_invoke_matches_pattern PLAIN\n"
        'shopt -q nocasematch || echo "LEAK_OFF" >&2\n'
        "echo DONE >&2\n"
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "DONE" in r.stderr and "LEAK_ON" not in r.stderr and "LEAK_OFF" not in r.stderr


def test_sourcing_the_library_twice_still_works(tmp_path):
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["codex"]
    body = f'source "{_VENDOR_INVOKE_SH}"\n' + _CALL.format(vendor="codex")
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    assert "readonly" not in r.stderr
    assert "GH_TOKEN" not in _parse_env(dump)


# --- Policy-branch coverage added by unit-test review (step 2429-s2) -----------------
# Each name below is NOT in the fixed core set, so only its own case pattern in
# _vendor_invoke_scrub_names can remove it. Dropping that pattern must fail a test.
_PATTERN_NAMES = {
    "DB_PASSWORD": "sentinel-pw-1",  # pragma: allowlist secret
    "DB_PASSWD": "sentinel-passwd-2",  # pragma: allowlist secret
    "SERVICE_PEM_PATH": "sentinel-pem-3",  # pragma: allowlist secret
    "ANTHROPIC_BASE_THING": "sentinel-anth-4",  # pragma: allowlist secret
    "GITHUB_THING": "sentinel-ghub-5",  # pragma: allowlist secret
    "GH_THING": "sentinel-gh-6",  # pragma: allowlist secret
    "AWS_CREDENTIALS": "sentinel-creds-7",  # pragma: allowlist secret
    "STRIPE_API_KEY": "sentinel-apikey-8",  # pragma: allowlist secret
}


def _scrub_names_snippet(extra: str = "") -> str:
    return (
        extra
        + '_vendor_invoke_scrub_names; echo "scrub_rc=$?" >&2\n'
        + 'printf "SCRUB:%s\\n" "${_VENDOR_INVOKE_SCRUB_NAMES[@]}" >&2\n'
    )


@pytest.mark.parametrize("name", sorted(_PATTERN_NAMES))
def test_each_pattern_class_scrubs_a_non_core_name(tmp_path, name):
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps["codex"]
    body = f"export {name}={_PATTERN_NAMES[name]}\n" + _CALL.format(vendor="codex")
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    assert name not in _parse_env(dump), name
    assert _PATTERN_NAMES[name] not in dump.read_bytes().decode()


def test_pattern_pass_reports_exactly_the_credential_shaped_names(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    r = _run_snippet(tmp_path, fake_bin, _scrub_names_snippet())
    assert "scrub_rc=0" in r.stderr, r.stderr
    listed = {ln[len("SCRUB:") :] for ln in r.stderr.splitlines() if ln.startswith("SCRUB:")}
    assert "SOME_SERVICE_KEY" in listed and "gh_token" in listed
    assert "" not in listed
    for allowed in _PASSTHROUGH:
        assert allowed not in listed, allowed


def test_scrub_names_does_not_accumulate_across_calls(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = (
        "export TRANSIENT_TOKEN=x\n"
        "_vendor_invoke_scrub_names\n"
        "unset TRANSIENT_TOKEN\n"
        "_VENDOR_INVOKE_SCRUB_NAMES+=(STALE_LEFTOVER)\n" + _scrub_names_snippet()
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "scrub_rc=0" in r.stderr, r.stderr
    assert "SCRUB:TRANSIENT_TOKEN" not in r.stderr
    assert "SCRUB:STALE_LEFTOVER" not in r.stderr


# --- Revision 6: framing, caller nocasematch, survivors ------------------------------


@pytest.mark.parametrize(
    "dash_zero_body",
    [
        "printf 'PATH=/bin\\nMY_SECRET=val\\n'; exit 0",  # newline-framed
        "printf 'PATH=/bin\\0FOO_TOKEN=x'; exit 0",  # no final NUL
        "printf 'PATH=/bin\\0HOME=/h\\0'; exit 1",  # valid partial listing, then failure
    ],
    ids=["newline_framed", "unterminated_final_entry", "partial_listing_then_exit_1"],
)
@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_unterminated_or_failed_listing_refuses_to_launch(tmp_path, vendor, dash_zero_body):
    fake_bin, marker = _marker_vendors(tmp_path)
    pre = _env_stub(tmp_path, dash_zero_body)
    r = _run_snippet(tmp_path, fake_bin, _refusal_body(vendor, pre))
    assert _REFUSED in r.stderr, r.stderr
    assert not marker.exists(), "vendor launched on an untrusted listing"


@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_callers_nocasematch_cannot_weaken_the_case_sensitive_comparisons(tmp_path, vendor):
    fake_bin, dumps = _fake_vendors(tmp_path)
    dump = dumps[vendor]
    body = (
        "shopt -s nocasematch\n"
        "export openai_api_key=sentinel-nc-1 gh_token=sentinel-nc-2\n"
        + _CALL.format(vendor=vendor)
        + 'shopt -q nocasematch && echo "NOCASE_STILL_ON" >&2\n'
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dump)
    raw = dump.read_bytes().decode()
    assert "openai_api_key" not in seen and "gh_token" not in seen
    assert "sentinel-nc-1" not in raw and "sentinel-nc-2" not in raw
    assert seen.get("OPENAI_API_KEY") == "keep-openai-1111"
    assert "NOCASE_STILL_ON" in r.stderr


def test_value_containing_equals_does_not_leak_the_name(tmp_path):
    """Pins `%%=*`: the name is everything before the FIRST `=`."""
    fake_bin, dumps = _fake_vendors(tmp_path)
    body = "export FOO_TOKEN='abc=def=='\n" + _CALL.format(vendor="agy")
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    assert "FOO_TOKEN" not in _parse_env(dumps["agy"])
    assert "abc=def==" not in dumps["agy"].read_bytes().decode()


def test_glob_named_entry_is_not_listed_as_a_scrub_name(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    pre = _env_stub(tmp_path, "printf '*=x\\0PATH=/bin\\0'; exit 0")
    r = _run_snippet(tmp_path, fake_bin, pre + _scrub_names_snippet())
    assert "scrub_rc=0" in r.stderr, r.stderr
    assert "SCRUB:*" not in r.stderr.splitlines()


def test_no_listing_file_remains_after_a_successful_scrub(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = (
        "_vendor_invoke_scrub_names\n"
        'echo "LEFT=$(ls "$_VENDOR_INVOKE_TMPDIR" | grep -c "^vi\\.")" >&2\n'
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "LEFT=0" in r.stderr, r.stderr


_HOSTILE_DIRNAMES = ["x$(touch CANARY)y", "x`touch CANARY`y"]


def _run_trap_snippet(tmp_path: Path, hostile: str, body: str, pre: str = ""):
    """Run `source vendor_invoke.sh` + body with TMPDIR pointing at a hostile-named dir."""
    parent = tmp_path / "parent"
    tmpdir = parent / hostile
    tmpdir.mkdir(parents=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    env = child_env({**os.environ, "TMPDIR": str(tmpdir)})
    assert env is not None
    result = subprocess.run(
        ["bash", "-c", f'{pre}source "{_VENDOR_INVOKE_SH}"; {body}'],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(scratch),
        env=env,
    )
    return result, tmpdir, scratch


def _no_canary(tmp_path: Path) -> bool:
    return not any(p.name == "CANARY" for p in tmp_path.rglob("*"))


@pytest.mark.parametrize("hostile", _HOSTILE_DIRNAMES)
def test_cleanup_trap_does_not_execute_tmpdir_text(tmp_path, hostile):
    """CWE-78 (#2564 bounce F2): a TMPDIR holding `$(cmd)`/backticks must not run cmd."""
    result, tmpdir, _ = _run_trap_snippet(
        tmp_path, hostile, "vendor_invoke_tmpfile >/dev/null; exit 0"
    )
    assert result.returncode == 0, result.stderr
    assert _no_canary(tmp_path), "trap executed command text from TMPDIR"
    assert not list(tmpdir.glob("hos_vendor_invoke.*")), "cleanup did not remove the temp dir"


@pytest.mark.parametrize("hostile", _HOSTILE_DIRNAMES)
def test_preexisting_exit_trap_still_runs_with_hostile_tmpdir(tmp_path, hostile):
    marker = tmp_path / "prior-trap-ran"
    result, tmpdir, _ = _run_trap_snippet(
        tmp_path,
        hostile,
        "vendor_invoke_tmpfile >/dev/null; exit 0",
        # sourcing installs the cleanup trap eagerly, so the prior trap must precede it
        pre=f"trap 'touch \"{marker}\"' EXIT; ",
    )
    assert result.returncode == 0, result.stderr
    assert marker.exists(), "pre-existing EXIT trap was clobbered"
    assert _no_canary(tmp_path)
    assert not list(tmpdir.glob("hos_vendor_invoke.*"))


@pytest.mark.parametrize("sig", ["INT", "TERM"])
def test_cleanup_trap_runs_on_signal_not_only_on_exit(tmp_path, sig):
    """The cleanup is chained onto INT and TERM as well as EXIT (D-6)."""
    result, _, _ = _run_trap_snippet(
        tmp_path,
        "plain",
        f'd="$_VENDOR_INVOKE_TMPDIR"; kill -{sig} $$; '
        '[[ -d "$d" ]] && echo "STATE=STILL" || echo "STATE=GONE"; exit 0',
    )
    assert "STATE=GONE" in result.stdout, (result.stdout, result.stderr)


def test_cleanup_trap_handles_option_looking_relative_tmpdir(tmp_path):
    """`rm -rf --`: a temp-dir path beginning with `-` must not be parsed as an rm option."""
    scratch = tmp_path / "scratch"
    (scratch / "-opt").mkdir(parents=True)
    env = child_env(dict(os.environ))
    assert env is not None
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{_VENDOR_INVOKE_SH}"; '
            'rm -rf -- "$_VENDOR_INVOKE_TMPDIR"; trap - EXIT INT TERM; '
            "_VENDOR_INVOKE_TRAP_INSTALLED=; _VENDOR_INVOKE_TMPDIR=-opt; "
            "_vendor_invoke_init_tmpdir; exit 0",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(scratch),
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert "invalid option" not in result.stderr, result.stderr
    assert not (scratch / "-opt").exists(), "cleanup did not remove the option-looking path"


# --- #2564 S2 (ADR-1683 D-8..D-11): git/askpass names, pattern additions, names-only listing ---

_S2_CORE_EXACT = {
    "GIT_CONFIG_COUNT": "sentinel-gcc-1",
    "GIT_CONFIG_PARAMETERS": "sentinel-gcp-2",
    "GIT_ASKPASS": "sentinel-gap-3",
    "SSH_ASKPASS": "sentinel-sap-4",
    "SSH_AUTH_SOCK": "sentinel-sock-5",
}
# step-3 pattern names: each is also exercised in lowercase.
_S2_PATTERN = {
    "GIT_CONFIG_KEY_0": "sentinel-gck-6",
    "GIT_CONFIG_VALUE_0": "sentinel-gcv-7",
    "AWS_ACCESS_KEY_ID": "sentinel-akid-8",  # pragma: allowlist secret
    "DEPLOY_PAT": "sentinel-pat-9",
    "APP_DATABASE_URL": "sentinel-dburl-10",
    "NPM_CONFIG__AUTH": "sentinel-npmauth-11",
}
_S2_SCRUBBED = {
    **_S2_CORE_EXACT,
    **_S2_PATTERN,
    **{k.lower(): v + "-lc" for k, v in _S2_PATTERN.items()},
}
_S2_KEPT = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "HTTPS_PROXY": "http://proxy.invalid:3128",
    "NPM_CONFIG_CACHE": "/keep/npm-cache",
}


def _export_snippet(mapping: dict[str, str]) -> str:
    return "".join(f"export {k}={v}\n" for k, v in mapping.items())


@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_s2_new_names_never_reach_the_vendor(tmp_path, vendor):
    fake_bin, dumps = _fake_vendors(tmp_path)
    body = (
        _export_snippet(_S2_SCRUBBED)
        + "bf_x() { :; }; export -f bf_x\n"
        + _CALL.format(vendor=vendor)
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dumps[vendor])
    raw = dumps[vendor].read_bytes().decode()
    for name, value in _S2_SCRUBBED.items():
        assert name not in seen, name
        assert value not in raw, name
    assert not [k for k in seen if k.startswith("BASH_FUNC_")]


def test_s2_lowercase_bash_func_and_npm_auth_names_are_scrubbed(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = _scrub_names_snippet(
        "export bash_func_lc=1 npm_config_foo_authx=2 NPM_CONFIG_REGISTRY=3\n"
        "bf_y() { :; }; export -f bf_y\n"
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "scrub_rc=0" in r.stderr, r.stderr
    listed = {ln[len("SCRUB:") :] for ln in r.stderr.splitlines() if ln.startswith("SCRUB:")}
    assert {"bash_func_lc", "npm_config_foo_authx", "BASH_FUNC_bf_y%%"} <= listed
    assert "NPM_CONFIG_REGISTRY" not in listed


@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_s2_kept_names_reach_the_vendor_unchanged(tmp_path, vendor):
    fake_bin, dumps = _fake_vendors(tmp_path)
    r = _run_snippet(tmp_path, fake_bin, _export_snippet(_S2_KEPT) + _CALL.format(vendor=vendor))
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dumps[vendor])
    expected = {**_S2_KEPT, **{k: v for k, v in _PASSTHROUGH.items() if k != "HOS_ODD_VALUE"}}
    for name, value in expected.items():
        assert seen.get(name) == value, name


def test_s2_caller_nocasematch_off_is_restored_off(tmp_path):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = (
        "shopt -u nocasematch\n"
        + _CALL.format(vendor="agy")
        + 'shopt -q nocasematch && echo "ON_AFTER_VENDOR_INVOKE" >&2\n'
        "_vendor_invoke_scrub_names\n"
        'shopt -q nocasematch && echo "ON_AFTER_SCRUB_NAMES" >&2\n'
        "echo DONE >&2\n"
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "DONE" in r.stderr and "rc=0" in r.stderr, r.stderr
    assert "ON_AFTER" not in r.stderr


@pytest.mark.parametrize("caller_on", [True, False])
def test_s2_is_core_is_exact_and_case_sensitive_and_restores(tmp_path, caller_on):
    fake_bin, _ = _fake_vendors(tmp_path)
    body = (
        f"{'shopt -s nocasematch' if caller_on else 'shopt -u nocasematch'}\n"
        "_vendor_invoke_is_core GH_TOKEN && echo EXACT_YES >&2\n"
        "_vendor_invoke_is_core gh_token && echo LOWER_YES >&2\n"
        "_vendor_invoke_is_core GH && echo PREFIX_YES >&2\n"
        "_vendor_invoke_is_core SSH_AUTH_SOCK && echo SOCK_YES >&2\n"
        'if shopt -q nocasematch; then echo "STATE=ON" >&2; else echo "STATE=OFF" >&2; fi\n'
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "EXACT_YES" in r.stderr and "SOCK_YES" in r.stderr
    assert "LOWER_YES" not in r.stderr and "PREFIX_YES" not in r.stderr
    assert f"STATE={'ON' if caller_on else 'OFF'}" in r.stderr


def _sed_stub(tmp_path: Path, body: str) -> str:
    stub_dir = tmp_path / "stub_sed"
    stub_dir.mkdir(exist_ok=True)
    _write_exec(stub_dir / "sed", f"#!/bin/sh\n{body}\n")
    return f'PATH="{stub_dir}:$PATH"\n'


@pytest.mark.parametrize(
    "stub",
    [
        ("env", "exit 1"),
        ("sed", "cat >/dev/null; exit 1"),
        ("env", "printf 'PATH=/bin\\0NOEQUALS\\0'; exit 0"),
        ("env", "printf 'PATH=/bin\\0=novalue\\0'; exit 0"),
        ("env", "printf 'PATH=/bin\\0FOO_TOKEN=x'; exit 0"),
        ("env", "printf 'PATH=/bin\\0=leak'; exit 0"),
    ],
    ids=[
        "env_fails",
        "sed_fails",
        "no_equals",
        "empty_name",
        "unterminated_record",
        "unterminated_empty_name",
    ],
)
@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_s2_names_only_listing_refusals(tmp_path, vendor, stub):
    fake_bin, marker = _marker_vendors(tmp_path)
    which, body = stub
    pre = _env_stub(tmp_path, body) if which == "env" else _sed_stub(tmp_path, body)
    r = _run_snippet(tmp_path, fake_bin, _refusal_body(vendor, pre))
    assert _REFUSED in r.stderr, r.stderr
    assert not marker.exists(), "vendor launched on an untrusted listing"
    assert not list((tmp_path / "isolated_tmp").rglob("vi.*")), "listing file left behind"


def test_s2_listing_file_never_holds_a_value_byte(tmp_path):
    """Multi-line value with a non-UTF-8 byte under a UTF-8 locale: only names survive."""
    fake_bin, _ = _fake_vendors(tmp_path)
    capture = tmp_path / "captured_listing.bin"
    shim_dir = tmp_path / "stub_rm"
    shim_dir.mkdir()
    # rm shim copies any vi.* listing before it is removed, then really removes it.
    _write_exec(
        shim_dir / "rm",
        f'#!/bin/sh\nfor f in "$@"; do case "$f" in */vi.*) cp "$f" "{capture}" ;; esac; done\n'
        'exec /bin/rm "$@"\n',
    )
    body = (
        f'PATH="{shim_dir}:$PATH"\n'
        "export LC_ALL=C.UTF-8\n"
        "export VALUE_HOLDER=\"$(printf 'SENTINELLINE1\\nSENTINEL\\xffLINE2')\"\n"
        "export OTHER_TOKEN=SENTINELTOKEN\n" + _scrub_names_snippet()
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "scrub_rc=0" in r.stderr, r.stderr
    data = capture.read_bytes()
    assert b"VALUE_HOLDER" in data and b"OTHER_TOKEN" in data
    assert b"SENTINEL" not in data and b"\xff" not in data
    assert b"LINE1" not in data and b"LINE2" not in data


def test_s2_no_blanket_url_rule_ordinary_urls_are_kept(tmp_path):
    """D-10: there is no blanket *_URL rule; only *DATABASE_URL is credential-shaped."""
    fake_bin, dumps = _fake_vendors(tmp_path)
    kept = {
        "SERVICE_BASE_URL": "https://svc.invalid/",
        "NPM_CONFIG_REGISTRY_URL": "https://r.invalid/",
    }
    body = "".join(f"export {k}={v}\n" for k, v in kept.items()) + _CALL.format(vendor="agy")
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "rc=0" in r.stderr, r.stderr
    seen = _parse_env(dumps["agy"])
    for name, value in kept.items():
        assert seen.get(name) == value, name


@pytest.mark.parametrize(
    "pre_fn",
    [
        lambda t: _env_stub(t, "exit 1"),
        lambda t: _sed_stub(t, "cat >/dev/null; exit 1"),
        lambda t: _env_stub(t, "printf 'PATH=/bin\\0=novalue\\0'; exit 0"),
        lambda t: _env_stub(t, "printf 'PATH=/bin\\0=leak'; exit 0"),
    ],
    ids=["env_fails", "sed_fails", "empty_name", "unterminated"],
)
def test_s2_scrub_names_removes_listing_file_on_every_refusal_path(tmp_path, pre_fn):
    """The listing file is removed in-process on refusal, not left for the exit trap."""
    fake_bin, _ = _fake_vendors(tmp_path)
    body = (
        'before=$(ls "$_VENDOR_INVOKE_TMPDIR" | wc -l)\n'
        + pre_fn(tmp_path)
        + '_vendor_invoke_scrub_names; echo "scrub_rc=$?" >&2\n'
        'after=$(ls "$_VENDOR_INVOKE_TMPDIR" | wc -l)\n'
        'echo "LEFT=$((after - before))" >&2\n'
    )
    r = _run_snippet(tmp_path, fake_bin, body)
    assert "scrub_rc=1" in r.stderr, r.stderr
    assert "LEFT=0" in r.stderr, r.stderr


def _od_stub(tmp_path: Path, body: str) -> str:
    stub_dir = tmp_path / "stub_od"
    stub_dir.mkdir(exist_ok=True)
    _write_exec(stub_dir / "od", f"#!/bin/sh\ncat >/dev/null\n{body}\n")
    return f'PATH="{stub_dir}:$PATH"\n'


@pytest.mark.parametrize(
    "od_body",
    ["exit 1", "exit 0", "echo ' 0a'"],
    ids=["od_fails", "od_silent", "od_reports_non_nul"],
)
@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_s2_last_byte_check_refuses_when_termination_is_not_verified(tmp_path, vendor, od_body):
    """Well-formed real listing, but the last-byte probe cannot confirm a NUL: fail closed."""
    fake_bin, marker = _marker_vendors(tmp_path)
    pre = _od_stub(tmp_path, od_body)
    r = _run_snippet(tmp_path, fake_bin, _refusal_body(vendor, pre))
    assert _REFUSED in r.stderr, r.stderr
    assert not marker.exists(), "vendor launched although termination was not verified"
    assert not list((tmp_path / "isolated_tmp").rglob("vi.*")), "listing file left behind"


@pytest.mark.parametrize(
    "env_body",
    ["printf 'PATH=/bin\\0FOO_TOKEN=x'; exit 0", "exit 0"],
    ids=["unterminated_record", "empty_listing"],
)
@pytest.mark.parametrize("vendor", ["agy", "codex"])
def test_s2_remainder_and_empty_checks_bind_independently_of_the_last_byte_probe(
    tmp_path, vendor, env_body
):
    """A lying last-byte probe (always 00) must not let an unterminated or empty listing through."""
    fake_bin, marker = _marker_vendors(tmp_path)
    pre = _env_stub(tmp_path, env_body) + _od_stub(tmp_path, "echo ' 00'")
    r = _run_snippet(tmp_path, fake_bin, _refusal_body(vendor, pre))
    assert _REFUSED in r.stderr, r.stderr
    assert not marker.exists(), "vendor launched on an untrusted listing"
    assert not list((tmp_path / "isolated_tmp").rglob("vi.*")), "listing file left behind"
