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


# -- #2631 S2: vendor_invoke_codex_pin ---------------------------------------------

_CRED = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1"


def _pin_fn(tmp_path: Path, extra: dict[str, str] | None, prelude: str = "") -> tuple:
    snippet = tmp_path / "pin.sh"
    snippet.write_text(
        f'source "{_VENDOR_INVOKE_SH}"\n{prelude}\n'
        "vendor_invoke_codex_pin; rc=$?\n"
        'if shopt -q nocasematch; then echo "nocase=on" >&2; else echo "nocase=off" >&2; fi\n'
        "exit $rc\n"
    )
    r = subprocess.run(
        ["bash", str(snippet)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=_env(tmp_path, _stubs(tmp_path), extra),
    )
    return r.returncode, r.stdout, r.stderr


def test_pin_function_prints_the_defaults_as_one_line(tmp_path):
    assert _pin_fn(tmp_path, None)[:2] == (0, "gpt-6.2-sol high\n")


def test_pin_function_prints_an_override(tmp_path):
    extra = {"HOS_CODEX_MODEL": "gpt-x.1:beta", "HOS_CODEX_EFFORT": "low"}
    assert _pin_fn(tmp_path, extra)[:2] == (0, "gpt-x.1:beta low\n")


@pytest.mark.parametrize(
    "extra",
    [
        {"HOS_CODEX_MODEL": ""},
        {"HOS_CODEX_MODEL": "a b"},
        {"HOS_CODEX_EFFORT": "High"},
        {"HOS_CODEX_EFFORT": ""},
        {"HOS_CODEX_MODEL": _CRED},
    ],
)
def test_pin_function_prints_nothing_and_returns_1_for_an_invalid_pin(tmp_path, extra):
    rc, out, err = _pin_fn(tmp_path, extra)
    assert rc == 1 and out == ""
    for value in extra.values():
        if value:
            assert value not in err


def test_pin_function_keeps_nocasematch_state_and_stays_case_sensitive(tmp_path):
    rc, out, err = _pin_fn(tmp_path, {"HOS_CODEX_EFFORT": "HIGH"}, "shopt -s nocasematch")
    assert (rc, out) == (1, "") and "nocase=on" in err
    rc, out, err = _pin_fn(tmp_path, None, "shopt -s nocasematch")
    assert (rc, out) == (0, "gpt-6.2-sol high\n") and "nocase=on" in err
    assert "nocase=off" in _pin_fn(tmp_path, None)[2]


@pytest.mark.parametrize(
    "extra",
    [
        None,
        {"HOS_CODEX_MODEL": "foo-1.2", "HOS_CODEX_EFFORT": "low"},
        {"HOS_CODEX_MODEL": ""},
        {"HOS_CODEX_MODEL": "a b"},
        {"HOS_CODEX_EFFORT": "High"},
        {"HOS_CODEX_MODEL": _CRED},
    ],
)
def test_launch_and_the_pin_function_agree(tmp_path, extra):
    """The (model, effort) the launch passes to codex is the pin the function reports."""
    served = {}
    if extra and extra.get("HOS_CODEX_MODEL") == "foo-1.2":
        served = {"STUB_SERVED_MODEL": "foo-1.2", "STUB_SERVED_EFFORT": "low"}
    rc, out, _ = _pin_fn(tmp_path, extra)
    r = _call(tmp_path, {**(extra or {}), **served})
    if rc == 0:
        model, effort = out.split()
        argv = (tmp_path / "argv.codex.txt").read_text().split()
        assert argv[:5] == ["exec", "-m", model, "-c", f"model_reasoning_effort={effort}"]
    else:
        assert "detail=model_config_invalid" in r.stderr
        assert not (tmp_path / "ran.codex").exists()
        assert _CRED not in r.stderr


# -- D2a: the --authority save/restore block around `source config.sh` (#2631 S2) ----


_D2A_START = "_pin_vars=(HOS_CODEX_MODEL"
_D2A_MAINLINE = "# --- D2a mainline"
_D2A_END = "# Consumer projects may define SPEC_FILE"
_D2A_FAIL_STUB = 'authority_fail() { echo "AUTHORITY_FAIL:$1" >&2; exit 1; }\n'


def _d2a_block() -> str:
    """The exact save / source / restore block from run_second_review.sh."""
    text = _SCRIPT.read_text()
    return text[text.index(_D2A_START) : text.index(_D2A_END)]


def _d2a_functions() -> str:
    """The block's function definitions only, without the mainline that calls them."""
    block = _d2a_block()
    return block[: block.index(_D2A_MAINLINE)]


def _bash(tmp_path, prog: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", prog],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
        env=child_env({"PATH": os.environ["PATH"], "HOME": str(tmp_path)}),
        timeout=30,
    )


def _run_d2a_raw(tmp_path, setup: str, config: str, authority: int = 1):
    (tmp_path / "scripts" / "framework").mkdir(parents=True, exist_ok=True)
    (tmp_path / "scripts" / "framework" / "config.sh").write_text(config)
    prog = (
        "set -euo pipefail\n"
        f"{_D2A_FAIL_STUB}AUTHORITY={authority}\n{setup}\n{_d2a_block()}\n"
        "for v in HOS_CODEX_MODEL HOS_CODEX_EFFORT; do\n"
        '  if [[ -z "${!v+x}" ]]; then echo "$v=UNSET"; continue; fi\n'
        '  d=$(declare -p "$v"); k=local; [[ "$d" == "declare -x "* ]] && k=exported\n'
        '  echo "$v=$k:${!v}"\n'
        "done\n"
    )
    return _bash(tmp_path, prog)


def _run_d2a(tmp_path, setup: str, config: str, authority: int = 1):
    """Run only the D2a block. Returns (stderr, {var: (state, value)}) per variable."""
    r = _run_d2a_raw(tmp_path, setup, config, authority)
    assert r.returncode == 0, r.stderr
    state = dict(line.split("=", 1) for line in r.stdout.splitlines())
    return r.stderr, state


_D2A_NOTICE = "--authority ignores HOS_CODEX_MODEL/HOS_CODEX_EFFORT set by config.sh"
_D2A_OVERRIDE = "HOS_CODEX_MODEL=weak-1\nHOS_CODEX_EFFORT=low\n"
_D2A_EXPORT_OVERRIDE = "export HOS_CODEX_MODEL=weak-1\nexport HOS_CODEX_EFFORT=low\n"


@pytest.mark.parametrize("config", [_D2A_OVERRIDE, _D2A_EXPORT_OVERRIDE])
def test_d2a_exported_caller_pin_is_restored_and_stays_exported(tmp_path, config):
    err, st = _run_d2a(tmp_path, "export HOS_CODEX_MODEL=m-1 HOS_CODEX_EFFORT=high", config)
    assert st == {"HOS_CODEX_MODEL": "exported:m-1", "HOS_CODEX_EFFORT": "exported:high"}
    assert _D2A_NOTICE in err
    assert "weak-1" not in err and "m-1" not in err


def test_d2a_unexported_caller_pin_is_restored_and_stays_unexported(tmp_path):
    # config.sh exports the override: the restore must undo the export (export -n).
    err, st = _run_d2a(tmp_path, "HOS_CODEX_MODEL=m-1; HOS_CODEX_EFFORT=high", _D2A_EXPORT_OVERRIDE)
    assert st == {"HOS_CODEX_MODEL": "local:m-1", "HOS_CODEX_EFFORT": "local:high"}
    assert _D2A_NOTICE in err


def test_d2a_mixed_export_state_is_preserved_per_variable(tmp_path):
    _, st = _run_d2a(
        tmp_path, "export HOS_CODEX_MODEL=m-1; HOS_CODEX_EFFORT=high", _D2A_EXPORT_OVERRIDE
    )
    assert st == {"HOS_CODEX_MODEL": "exported:m-1", "HOS_CODEX_EFFORT": "local:high"}
    _, st = _run_d2a(
        tmp_path, "HOS_CODEX_MODEL=m-1; export HOS_CODEX_EFFORT=high", _D2A_EXPORT_OVERRIDE
    )
    assert st == {"HOS_CODEX_MODEL": "local:m-1", "HOS_CODEX_EFFORT": "exported:high"}


def test_d2a_caller_set_empty_value_stays_empty_not_defaulted(tmp_path):
    err, st = _run_d2a(tmp_path, "export HOS_CODEX_MODEL= HOS_CODEX_EFFORT=", _D2A_OVERRIDE)
    assert st == {"HOS_CODEX_MODEL": "exported:", "HOS_CODEX_EFFORT": "exported:"}
    assert _D2A_NOTICE in err


def test_d2a_partial_case_unset_effort_is_unset_again_after_config_sets_it(tmp_path):
    err, st = _run_d2a(tmp_path, "export HOS_CODEX_MODEL=m-1", _D2A_OVERRIDE)
    assert st == {"HOS_CODEX_MODEL": "exported:m-1", "HOS_CODEX_EFFORT": "UNSET"}
    assert _D2A_NOTICE in err


def test_d2a_partial_case_unset_model_is_unset_again_after_config_sets_it(tmp_path):
    err, st = _run_d2a(tmp_path, "export HOS_CODEX_EFFORT=high", _D2A_OVERRIDE)
    assert st == {"HOS_CODEX_MODEL": "UNSET", "HOS_CODEX_EFFORT": "exported:high"}
    assert _D2A_NOTICE in err


def test_d2a_neither_set_by_caller_config_cannot_introduce_either(tmp_path):
    err, st = _run_d2a(tmp_path, ":", _D2A_EXPORT_OVERRIDE)
    assert st == {"HOS_CODEX_MODEL": "UNSET", "HOS_CODEX_EFFORT": "UNSET"}
    assert _D2A_NOTICE in err


@pytest.mark.parametrize(
    "config,which",
    [
        ("HOS_CODEX_MODEL=weak-1\n", "model"),
        ("HOS_CODEX_EFFORT=low\n", "effort"),
        ("unset HOS_CODEX_MODEL\n", "model"),
        ("unset HOS_CODEX_EFFORT\n", "effort"),
    ],
)
def test_d2a_config_changing_only_one_variable_still_notifies_and_restores(tmp_path, config, which):
    err, st = _run_d2a(tmp_path, "export HOS_CODEX_MODEL=m-1 HOS_CODEX_EFFORT=high", config)
    assert st == {"HOS_CODEX_MODEL": "exported:m-1", "HOS_CODEX_EFFORT": "exported:high"}
    assert _D2A_NOTICE in err


def test_d2a_config_that_leaves_the_pin_alone_is_silent(tmp_path):
    err, st = _run_d2a(
        tmp_path, "export HOS_CODEX_MODEL=m-1 HOS_CODEX_EFFORT=high", "PROJECT_NAME=x\n"
    )
    assert st == {"HOS_CODEX_MODEL": "exported:m-1", "HOS_CODEX_EFFORT": "exported:high"}
    assert err == ""


def test_d2a_config_setting_the_same_value_is_silent(tmp_path):
    err, _ = _run_d2a(
        tmp_path,
        "export HOS_CODEX_MODEL=m-1 HOS_CODEX_EFFORT=high",
        "HOS_CODEX_MODEL=m-1\nHOS_CODEX_EFFORT=high\n",
    )
    assert err == ""


def test_d2a_non_authority_run_lets_config_sh_set_the_pin(tmp_path):
    err, st = _run_d2a(tmp_path, ":", _D2A_OVERRIDE, authority=0)
    assert st == {"HOS_CODEX_MODEL": "local:weak-1", "HOS_CODEX_EFFORT": "local:low"}
    assert err == ""


# -- C1(d)-(i): the restore fails closed and is verified (D2a, AR13, obligations 1 and 9) --

_FAILED_RESTORE = "could not restore HOS_CODEX_MODEL/HOS_CODEX_EFFORT after config.sh"


def _authority_run(tmp_path, config: str, **env: str):
    """A full --authority run (HIGH, so agy+codex) whose config.sh is `config`."""
    from tests.automation.test_overseer_second_review import AGY_APPROVE, CODEX_APPROVE, Shell

    sh = Shell(tmp_path)
    sh.vendor("agy", AGY_APPROVE)
    sh.vendor("codex", CODEX_APPROVE)
    (sh.work / "scripts" / "framework").mkdir(parents=True)
    (sh.work / "scripts" / "framework" / "config.sh").write_text(config)
    proc = sh.run(sh.auth_cmd(tier="HIGH"), **env)
    return sh, proc


def _assert_refused_closed(sh, proc, *secrets: str):
    assert proc.returncode == 1, proc.stderr
    assert _FAILED_RESTORE in proc.stderr
    text = sh.report()
    assert "verdict: error" in text and "reason: review-inconsistent" in text
    assert not sh.called("codex")
    for secret in secrets:
        assert secret not in proc.stderr


@pytest.mark.parametrize("var", ["HOS_CODEX_MODEL", "HOS_CODEX_EFFORT"])
@pytest.mark.parametrize("caller", [None, "foo-1.2"])
def test_c1d_a_readonly_pin_in_config_sh_is_refused_through_authority_fail(tmp_path, var, caller):
    env = {var: caller} if caller else {}
    sh, proc = _authority_run(tmp_path, f"readonly {var}=weak-1\n", **env)
    _assert_refused_closed(sh, proc, "weak-1", *([caller] if caller else []))


@pytest.mark.parametrize("var", ["HOS_CODEX_MODEL", "HOS_CODEX_EFFORT"])
def test_c1e_readonly_on_the_same_value_is_still_refused(tmp_path, var):
    sh, proc = _authority_run(tmp_path, f"readonly {var}\n", **{var: "foo-1.2"})
    _assert_refused_closed(sh, proc, "foo-1.2")


def _fn_prog(body: str) -> str:
    return (
        f"set -euo pipefail\n{_D2A_FAIL_STUB}{_d2a_functions()}\n"
        "export HOS_CODEX_MODEL=m-1; HOS_CODEX_EFFORT=high\n"
        "_pin_save\n"
        f"{body}\n"
        "echo CONTINUED\n"
    )


def test_c1f_a_failed_restore_assignment_fails_closed_and_stops(tmp_path):
    r = _bash(
        tmp_path, _fn_prog("HOS_CODEX_MODEL=weak-1\n_pin_assign() { return 1; }\n_pin_restore")
    )
    assert r.returncode == 1
    assert "AUTHORITY_FAIL:review-inconsistent" in r.stderr and _FAILED_RESTORE in r.stderr
    assert "CONTINUED" not in r.stdout and "weak-1" not in r.stderr


@pytest.mark.parametrize(
    "assign",
    [
        '_pin_assign() { printf -v "$1" %s different; }',
        '_pin_assign() { printf -v "$1" %s "$2"; export "$1"; }',
    ],
    ids=["wrong-value", "wrong-export-state"],
)
def test_c1g_the_verify_step_catches_a_restore_that_did_not_take(tmp_path, assign):
    r = _bash(tmp_path, _fn_prog(f"HOS_CODEX_MODEL=weak-1\n{assign}\n_pin_restore"))
    assert r.returncode == 1
    assert "AUTHORITY_FAIL:review-inconsistent" in r.stderr
    assert "CONTINUED" not in r.stdout


def test_c1g_control_the_unmodified_functions_restore_and_verify(tmp_path):
    r = _bash(tmp_path, _fn_prog("HOS_CODEX_MODEL=weak-1\n_pin_restore"))
    assert r.returncode == 0 and "CONTINUED" in r.stdout, r.stderr


def test_c1g_verify_refuses_a_variable_that_was_unset_and_is_declared_again(tmp_path):
    prog = (
        f"set -euo pipefail\n{_D2A_FAIL_STUB}{_d2a_functions()}\n"
        "unset HOS_CODEX_MODEL HOS_CODEX_EFFORT\n_pin_save\n"
        "HOS_CODEX_MODEL=x\n_pin_verify\necho CONTINUED\n"
    )
    r = _bash(tmp_path, prog)
    assert r.returncode == 1 and "CONTINUED" not in r.stdout


def test_c1h_no_restore_command_is_guarded_by_true_and_every_one_fails_closed():
    block = _d2a_block()
    assert "|| true" not in block and "|| :" not in block
    lines = block.splitlines()
    restores = [ln for ln in lines if '_pin_assign "$v"' in ln or 'unset "$v"' in ln]
    assert len(restores) == 2
    assert all(ln.rstrip().endswith("|| _pin_restore_fail") for ln in restores)
    fail_fn = block[block.index("_pin_restore_fail() {") :].split("}")[0]
    assert "authority_fail review-inconsistent" in fail_fn
    # every `declare -p` read sits inside an `if`, never a bare assignment under errexit
    reads = [ln for ln in lines if "declare -p" in ln and not ln.lstrip().startswith("#")]
    assert reads and all(ln.lstrip().startswith("if _o=$(declare -p") for ln in reads)


def test_c1_the_save_and_restore_calls_bracket_the_config_sh_source():
    lines = _SCRIPT.read_text().splitlines()
    i = next(
        n for n, ln in enumerate(lines) if ln.startswith('[[ -f "scripts/framework/config.sh"')
    )
    assert "source scripts/framework/config.sh" in lines[i]
    assert lines[i - 1].strip() == 'if [[ "$AUTHORITY" -eq 1 ]]; then _pin_save; fi'
    assert lines[i + 1].strip() == 'if [[ "$AUTHORITY" -eq 1 ]]; then _pin_restore; fi'


def test_c1i_a_nameref_left_by_config_sh_is_refused_before_any_assignment(tmp_path):
    sh, proc = _authority_run(tmp_path, "declare -n HOS_CODEX_MODEL=_osr_other\n")
    _assert_refused_closed(sh, proc, "_osr_other")


def test_c1i_an_integer_attribute_left_by_config_sh_is_refused_not_a_nounset_exit(tmp_path):
    sh, proc = _authority_run(tmp_path, "declare -i HOS_CODEX_EFFORT\n", HOS_CODEX_EFFORT="high")
    _assert_refused_closed(sh, proc)


def test_c1i_a_value_containing_r_is_not_mistaken_for_a_readonly_attribute(tmp_path):
    sh, proc = _authority_run(
        tmp_path, "PROJECT_NAME=x\n", HOS_CODEX_MODEL="prefix-r", HOS_CODEX_EFFORT="high"
    )
    assert _FAILED_RESTORE not in proc.stderr
    assert sh.called("codex")
