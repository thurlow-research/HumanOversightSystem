"""#2564 item 1 — validate_agents.sh and validate_scripts.sh launch agy/codex through
`vendor_invoke()`, so the vendor never inherits credential variables, the prompt
arrives on stdin (never argv), and the timeout / failure paths still record the
existing error JSON.

Real subprocesses against the real scripts, hermetic: fake agy/codex/claude on PATH
that record their environment, argv and stdin.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.tmp_hygiene import child_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_AGENTS_SH = _REPO_ROOT / "scripts" / "framework" / "validate_agents.sh"
_SCRIPTS_SH = _REPO_ROOT / "scripts" / "framework" / "validate_scripts.sh"

_SECRETS = {
    "GH_TOKEN": "sentinel-gh-token-aaaa",  # pragma: allowlist secret
    "GITHUB_TOKEN": "sentinel-github-token-bbbb",  # pragma: allowlist secret
    "HOS_WORKER_PEM": "sentinel-pem-cccc",  # pragma: allowlist secret
    "SOME_SERVICE_KEY": "sentinel-svckey-dddd",  # pragma: allowlist secret
}

_VENDOR_APPROVE = {
    "agy": '{"reviewer":"agy","lens":"x","findings":[],"verdict":"approve","summary":"ok"}',
    "codex": '{"reviewer":"codex","lens":"x","attacks":[],"verdict":"approve","summary":"ok"}',
}

# STUB_MODE: ok | sleep | fail | empty. The record files go next to the stub (STUB_DIR).
_VENDOR_STUB = """#!/bin/bash
env > "$STUB_DIR/env.NAME"
printf '%s\\n' "$@" > "$STUB_DIR/argv.NAME"
cat > "$STUB_DIR/stdin.NAME"
case "$STUB_MODE" in
    sleep) exec sleep 30 ;;
    fail) exit 1 ;;
    empty) exit 0 ;;
esac
printf '%s' '@@APPROVE@@'
"""

_CLAUDE_STUB = """#!/bin/bash
cat > /dev/null
printf '%s' '{"reviewer":"opus-self","lens":"scripts","findings":[],"verdict":"approve","summary":"ok"}'
"""


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


def _env(tmp_path: Path, mode: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for vendor in ("agy", "codex"):
        _write_exec(
            bin_dir / vendor,
            _VENDOR_STUB.replace("NAME", vendor).replace("@@APPROVE@@", _VENDOR_APPROVE[vendor]),
        )
    _write_exec(bin_dir / "claude", _CLAUDE_STUB)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["HOS_FEED_KNOWN_ISSUES"] = "0"  # hermetic: no `gh`
    env["STUB_DIR"] = str(tmp_path)
    env["STUB_MODE"] = mode
    env["HOS_SCRIPTS_REVIEW_LEDGER"] = str(tmp_path / "ledger.jsonl")
    env.update(_SECRETS)
    env.update(extra or {})
    scoped = child_env(env)
    assert scoped is not None
    return scoped


def _run_agents(tmp_path: Path, mode: str, *flags: str, extra=None) -> str:
    agents_dir = tmp_path / "agents"
    docs_dir = tmp_path / "docs"
    agents_dir.mkdir(exist_ok=True)
    docs_dir.mkdir(exist_ok=True)
    (agents_dir / "coder.md").write_text("---\nname: coder\n---\n\nSECRET-REVIEW-BODY\n")
    subprocess.run(
        [
            "bash",
            str(_AGENTS_SH),
            "--agents-dir",
            str(agents_dir),
            "--docs-dir",
            str(docs_dir),
            *flags,
        ],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=120,
        env=_env(tmp_path, mode, extra),
    )
    outs = sorted((tmp_path / ".claudetmp" / "framework").glob("validation-*.md"))
    assert outs, "validate_agents.sh wrote no output file"
    return outs[-1].read_text()


def _run_scripts(tmp_path: Path, mode: str, *flags: str, extra=None) -> str:
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "scripts" / "a.sh").write_text("#!/bin/bash\necho SECRET-REVIEW-BODY\n")
    subprocess.run(
        ["bash", str(_SCRIPTS_SH), *flags],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=120,
        env=_env(tmp_path, mode, extra),
    )
    outs = sorted((tmp_path / ".claudetmp" / "framework").glob("scripts-validation-*.md"))
    assert outs, "validate_scripts.sh wrote no output file"
    return outs[-1].read_text()


def _assert_scrubbed(tmp_path: Path, vendor: str) -> None:
    env_dump = (tmp_path / f"env.{vendor}").read_text()
    for name in _SECRETS:
        assert f"{name}=" not in env_dump, f"{name} reached {vendor}'s environment"
    for value in _SECRETS.values():
        assert value not in env_dump
    assert "PATH=" in env_dump  # the dump is real: non-credential env still passes
    assert "SECRET-REVIEW-BODY" not in (tmp_path / f"argv.{vendor}").read_text()


@pytest.mark.parametrize("script", ["agents", "scripts"])
def test_credentials_never_reach_agy_or_codex(tmp_path, script):
    run = _run_agents if script == "agents" else _run_scripts
    out = run(tmp_path, "ok")
    assert '"reviewer":"agy"' in out and '"reviewer":"codex"' in out
    _assert_scrubbed(tmp_path, "agy")
    _assert_scrubbed(tmp_path, "codex")


def test_validate_scripts_prompt_is_on_stdin_for_both_vendors(tmp_path):
    _run_scripts(tmp_path, "ok")
    for vendor in ("agy", "codex"):
        assert "SECRET-REVIEW-BODY" in (tmp_path / f"stdin.{vendor}").read_text()
    # agy keeps its lens flag; the old `-p <prompt>` form is gone.
    assert (tmp_path / "argv.agy").read_text().split() == ["--sandbox"]
    assert (tmp_path / "argv.codex").read_text().split() == [
        "exec",
        "-m",
        "gpt-6.2-sol",
        "-c",
        "model_reasoning_effort=high",
    ]


def test_validate_agents_codex_prompt_on_stdin_agy_instruction_on_stdin(tmp_path):
    _run_agents(tmp_path, "ok")
    assert "SECRET-REVIEW-BODY" in (tmp_path / "stdin.codex").read_text()
    assert (tmp_path / "argv.codex").read_text().split() == [
        "exec",
        "-m",
        "gpt-6.2-sol",
        "-c",
        "model_reasoning_effort=high",
    ]
    agy_stdin = (tmp_path / "stdin.agy").read_text()
    assert agy_stdin.startswith("Read the file at ")
    agy_argv = (tmp_path / "argv.agy").read_text().split()
    assert agy_argv[0] == "--add-dir" and "-p" not in agy_argv


def test_validate_agents_timeout_path_records_the_existing_error_json(tmp_path):
    out = _run_agents(tmp_path, "sleep", extra={"AI_REVIEW_TIMEOUT": "1"})
    assert '"error":"agy timed out after 1s"' in out
    assert '"error":"codex timed out after 1s"' in out


def test_validate_agents_failure_path_records_the_existing_error_json(tmp_path):
    out = _run_agents(tmp_path, "fail")
    assert '"error":"agy invocation failed"' in out
    assert '"error":"codex invocation failed"' in out


def test_validate_scripts_timeout_path_keeps_the_timeout_reason(tmp_path):
    out = _run_scripts(tmp_path, "sleep", extra={"AI_REVIEW_TIMEOUT": "1"})
    assert "agy timed out after 1s (hang guard)" in out
    assert "codex timed out after 1s (hang guard)" in out


def test_validate_scripts_failure_path_records_a_failed_reason(tmp_path):
    out = _run_scripts(tmp_path, "fail")
    assert "agy failed (rc=1) [vendor_nonzero_exit] or produced empty output (hang guard)" in out
    assert "codex failed (rc=1) [vendor_nonzero_exit] or produced empty output (hang guard)" in out


def test_validate_scripts_refusal_detail_is_visible_in_the_reason(tmp_path):
    out = _run_scripts(
        tmp_path,
        "ok",
        extra={"VENDOR_INVOKE_MAX_BYTES_AGY": "100", "VENDOR_INVOKE_MAX_BYTES_CODEX": "100"},
    )
    assert "agy failed (rc=1) [prompt_too_large] or produced empty output" in out
    assert "codex failed (rc=1) [prompt_too_large] or produced empty output" in out
    assert not (tmp_path / "env.agy").exists()  # refused before launch


def test_validate_agents_empty_output_records_the_invocation_failed_json(tmp_path):
    # ADR-1643 AD-16.8 (iii): exit 0 with empty stdout is a failure, not a success.
    out = _run_agents(tmp_path, "empty")
    assert '"error":"agy invocation failed"' in out
    assert '"error":"codex invocation failed"' in out


def test_skip_flags_still_skip_the_vendors(tmp_path):
    _run_scripts(tmp_path, "ok", "--skip-3p")
    assert not (tmp_path / "env.agy").exists()
    assert not (tmp_path / "env.codex").exists()
