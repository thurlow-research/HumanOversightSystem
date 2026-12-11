"""#2616 — the Codex model and reasoning effort are pinned on every launch.

`vendor_invoke()` builds `codex exec -m <model> -c model_reasoning_effort=<effort>`,
refuses a bad pin before starting the binary, records what the CLI says it served,
and fails loudly (never a silent substitute). `run_second_review.sh` records the
requested and served values in a verdict-inert advisory block.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

from tests.tmp_hygiene import child_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "run_second_review.sh"
_VENDOR_INVOKE_SH = _REPO_ROOT / "scripts" / "oversight" / "lib" / "vendor_invoke.sh"

_REJECTION = (
    "ERROR: The 'gpt-nonexistent-model' model is not supported when using Codex "
    "with a ChatGPT account."
)

# Prints a 0.177.0-style session header on stderr. STUB_* env vars steer it.
_CODEX_STUB = """#!/bin/bash
echo "$@" > "$STUB_DIR/argv.codex.txt"
touch "$STUB_DIR/ran.codex"
cat > /dev/null
if [[ -n "${STUB_REJECT:-}" ]]; then
    echo "$STUB_REJECT" >&2
    exit 1
fi
if [[ -z "${STUB_NO_HEADER:-}" ]]; then
    {
        echo "--------"
        echo "model: ${STUB_SERVED_MODEL:-gpt-6.2-sol}"
        echo "reasoning effort: ${STUB_SERVED_EFFORT:-high}"
        echo "--------"
    } >&2
fi
printf '%s' '{"reviewer":"codex","findings":[],"verdict":"approve","summary":"ok"}'
"""

_AGY_STUB = """#!/bin/bash
echo "$@" > "$STUB_DIR/argv.agy.txt"
cat > /dev/null
printf '%s' '{"reviewer":"agy","findings":[],"verdict":"approve","summary":"ok"}'
"""


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def _stubs(tmp_path: Path) -> Path:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _CODEX_STUB)
    _write_exec(fake_bin / "agy", _AGY_STUB)
    return fake_bin


def _env(tmp_path: Path, fake_bin: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    for k in ("HOS_CODEX_MODEL", "HOS_CODEX_EFFORT"):
        env.pop(k, None)
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    env["STUB_DIR"] = str(tmp_path)
    env["TMPDIR"] = str(tmp_path / "isolated_tmp")
    (tmp_path / "isolated_tmp").mkdir(exist_ok=True)
    env.update(extra or {})
    scoped = child_env(env)
    assert scoped is not None
    return scoped


_CALL = """
prompt=$(vendor_invoke_tmpfile); printf 'hello' > "$prompt"
out=$(vendor_invoke_tmpfile)
vendor_invoke {vendor} 30 "$prompt" "$out" {flags}
rc=$?
echo "rc=$rc class=$VENDOR_INVOKE_CLASS detail=$VENDOR_INVOKE_DETAIL" >&2
echo "req=[$VENDOR_INVOKE_MODEL|$VENDOR_INVOKE_EFFORT]" \\
    "served=[$VENDOR_INVOKE_SERVED_MODEL|$VENDOR_INVOKE_SERVED_EFFORT]" >&2
echo "tail=$VENDOR_INVOKE_STDERR" >&2
"""


def _call(
    tmp_path: Path,
    extra: dict[str, str] | None = None,
    vendor: str = "codex",
    flags: str = "--flag",
) -> subprocess.CompletedProcess:
    fake_bin = _stubs(tmp_path)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(
        f'source "{_VENDOR_INVOKE_SH}"\n{_CALL.format(vendor=vendor, flags=flags)}\n'
    )
    return subprocess.run(
        ["bash", str(snippet)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=_env(tmp_path, fake_bin, extra),
    )


def test_codex_argv_carries_the_default_pin(tmp_path):
    r = _call(tmp_path)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    argv = (tmp_path / "argv.codex.txt").read_text().strip()
    assert argv == "exec -m gpt-6.2-sol -c model_reasoning_effort=high --flag"
    assert "req=[gpt-6.2-sol|high] served=[gpt-6.2-sol|high]" in r.stderr


def test_env_overrides_the_pin(tmp_path):
    r = _call(
        tmp_path,
        {
            "HOS_CODEX_MODEL": "gpt-x.1:beta",
            "HOS_CODEX_EFFORT": "low",
            "STUB_SERVED_MODEL": "gpt-x.1:beta",
            "STUB_SERVED_EFFORT": "low",
        },
    )
    assert "rc=0 class=ok" in r.stderr, r.stderr
    argv = (tmp_path / "argv.codex.txt").read_text().strip()
    assert argv == "exec -m gpt-x.1:beta -c model_reasoning_effort=low --flag"


def test_agy_argv_is_unchanged_and_globals_are_empty(tmp_path):
    r = _call(tmp_path, vendor="agy", flags="--sandbox")
    assert "rc=0 class=ok" in r.stderr, r.stderr
    assert (tmp_path / "argv.agy.txt").read_text().strip() == "--sandbox"
    assert "req=[|] served=[|]" in r.stderr


@pytest.mark.parametrize(
    "extra, var",
    [
        ({"HOS_CODEX_MODEL": ""}, "HOS_CODEX_MODEL"),
        ({"HOS_CODEX_MODEL": "-bad"}, "HOS_CODEX_MODEL"),
        ({"HOS_CODEX_MODEL": "has space"}, "HOS_CODEX_MODEL"),
        ({"HOS_CODEX_MODEL": "a;rm"}, "HOS_CODEX_MODEL"),
        ({"HOS_CODEX_MODEL": "m" * 129}, "HOS_CODEX_MODEL"),
        ({"HOS_CODEX_EFFORT": ""}, "HOS_CODEX_EFFORT"),
        ({"HOS_CODEX_EFFORT": "High"}, "HOS_CODEX_EFFORT"),
        ({"HOS_CODEX_EFFORT": "hi gh"}, "HOS_CODEX_EFFORT"),
        ({"HOS_CODEX_EFFORT": "a" * 33}, "HOS_CODEX_EFFORT"),
    ],
)
def test_bad_pin_is_refused_and_the_binary_never_runs(tmp_path, extra, var):
    r = _call(tmp_path, extra)
    assert "rc=1 class=harness detail=model_config_invalid" in r.stderr, r.stderr
    assert var in r.stderr
    assert not (tmp_path / "ran.codex").exists()


def test_boundary_lengths_are_accepted(tmp_path):
    model = "m" * 128
    r = _call(
        tmp_path,
        {
            "HOS_CODEX_MODEL": model,
            "HOS_CODEX_EFFORT": "e" * 32,
            "STUB_SERVED_MODEL": model,
            "STUB_SERVED_EFFORT": "e" * 32,
        },
    )
    assert "rc=0 class=ok" in r.stderr, r.stderr


def test_served_mismatch_fails_loudly(tmp_path):
    r = _call(tmp_path, {"STUB_SERVED_MODEL": "gpt-other"})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[gpt-other|high]" in r.stderr


def test_served_effort_mismatch_fails_loudly(tmp_path):
    r = _call(tmp_path, {"STUB_SERVED_EFFORT": "low"})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr


def test_absent_header_is_unreported_and_still_ok(tmp_path):
    r = _call(tmp_path, {"STUB_NO_HEADER": "1"})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[unreported|unreported]" in r.stderr


def test_malformed_served_value_is_a_mismatch(tmp_path):
    r = _call(tmp_path, {"STUB_SERVED_MODEL": "bad model!"})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr
    assert "bad model!" not in r.stderr


def test_server_rejection_is_model_rejected_and_keeps_the_message(tmp_path):
    r = _call(tmp_path, {"STUB_REJECT": _REJECTION})
    assert "rc=1 class=vendor detail=model_rejected" in r.stderr, r.stderr
    assert "model is not supported when using Codex" in r.stderr


def test_model_not_found_form_is_model_rejected(tmp_path):
    r = _call(tmp_path, {"STUB_REJECT": 'ERROR: {"error":{"code":"model_not_found"}}'})
    assert "detail=model_rejected" in r.stderr, r.stderr


# ── run_second_review.sh: the verdict-inert advisory block ────────────────────


def _review(tmp_path: Path, extra: dict[str, str] | None = None) -> str:
    (tmp_path / "target.py").write_text("def f():\n    return 1\n")
    fake_bin = _stubs(tmp_path)
    r = subprocess.run(
        [
            "bash",
            str(_SCRIPT),
            "--files",
            "target.py",
            "--step",
            "3",
            "--tier",
            "HIGH",
            "--score",
            "0.9",
        ],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=120,
        env=_env(tmp_path, fake_bin, extra),
    )
    matches = sorted((tmp_path / ".claudetmp" / "second-review").glob("step3-*.md"))
    assert matches, f"stdout={r.stdout}\nstderr={r.stderr}"
    return matches[-1].read_text()


def _advisory(text: str) -> dict:
    m = re.search(r"## \[ADVISORY\] Codex model \(#2616\)\n```\n(.*?)\n```", text, re.S)
    assert m, text
    return json.loads(m.group(1))


def test_second_review_records_requested_and_served_model(tmp_path):
    text = _review(tmp_path)
    payload = _advisory(text)
    assert payload == {
        "vendor": "codex",
        "requested_model": "gpt-6.2-sol",
        "requested_effort": "high",
        "served_model": "gpt-6.2-sol",
        "served_effort": "high",
    }
    for key in ("verdict", "findings", "attacks", "error"):
        assert key not in payload
    assert "```json\n" + json.dumps(payload) not in text
    assert re.search(r"(?m)^verdict: approve$", text), text


def test_second_review_records_the_model_on_a_failed_codex_run(tmp_path):
    text = _review(tmp_path, {"STUB_REJECT": _REJECTION})
    payload = _advisory(text)
    assert payload["requested_model"] == "gpt-6.2-sol"
    assert payload["served_model"] == "unreported"
    assert "model_rejected" in text
