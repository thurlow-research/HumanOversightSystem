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
import shutil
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
    script: Path = _VENDOR_INVOKE_SH,
) -> subprocess.CompletedProcess:
    fake_bin = _stubs(tmp_path)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'source "{script}"\n{_CALL.format(vendor=vendor, flags=flags)}\n')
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


# -- #2631 S3a D1/D2: the defaults come from scripts/framework/codex-pin.conf ----------------

from tests.oversight.test_codex_pin_conf_bash import (  # noqa: E402
    _CRED_MODEL,
    CORPUS,
    loaded_pin,
    make_tools_root,
    run_loader,
)

_CONF_REL = Path("scripts") / "framework" / "codex-pin.conf"


def test_a1_the_shipped_conf_yields_the_pin_with_the_env_unset(tmp_path):
    """A1: the shipped conf, bytes exact (A33 pins them), through vendor_invoke_codex_pin."""
    assert _pin_fn(tmp_path, None)[:2] == (0, "gpt-6.2-sol high\n")
    state = run_loader(tmp_path, make_tools_root(tmp_path, _SHIPPED))
    assert (state["status"], state["pin_rc"], state["pin_out"]) == ("ok", "0", "[gpt-6.2-sol high]")


_SHIPPED = (_REPO_ROOT / _CONF_REL).read_bytes()


def test_a2_no_literal_pin_is_assigned_to_the_default_variables():
    """A2: static grep. The values live only in the conf."""
    text = _VENDOR_INVOKE_SH.read_text()
    assert "gpt-6.2-sol" not in "\n".join(
        ln for ln in text.splitlines() if "_VENDOR_INVOKE_DEFAULT_CODEX_" in ln and "=" in ln
    )
    for name in ("MODEL", "EFFORT"):
        assignments = re.findall(rf'^_VENDOR_INVOKE_DEFAULT_CODEX_{name}="([^"]*)"', text, re.M)
        assert assignments == [""] or all(not a or a.startswith("$") for a in assignments)


def test_a3_a_missing_conf_is_missing_and_the_pin_function_is_silent_rc_3(tmp_path):
    """A3."""
    state = run_loader(tmp_path, make_tools_root(tmp_path, None))
    assert state["status"] == "missing" and loaded_pin(state) is None
    assert (state["pin_rc"], state["pin_out"], state["pin_err"]) == ("3", "[]", "[]")


def test_a4_a_symlinked_conf_is_missing_even_when_it_points_at_a_valid_file(tmp_path):
    """A4."""
    root = make_tools_root(tmp_path, None)
    target = tmp_path / "valid.conf"
    target.write_bytes(_SHIPPED)
    (root / _CONF_REL).symlink_to(target)
    state = run_loader(tmp_path, root)
    assert state["status"] == "missing" and (state["pin_rc"], state["pin_out"]) == ("3", "[]")


_INVALID = [c for c in CORPUS if c[2] is None]


@pytest.mark.parametrize("name,raw,expected", _INVALID, ids=[c[0] for c in _INVALID])
def test_a5_to_a13_an_invalid_conf_is_invalid_rc_3_with_no_output(tmp_path, name, raw, expected):
    """A5-A13 (NUL, 4097 bytes, no final newline, CRLF, non-ASCII, duplicates, spacing, unknown
    key, length limits): invalid as a whole, the pin function prints nothing and returns 3."""
    state = run_loader(tmp_path, make_tools_root(tmp_path, raw))
    assert state["status"] == "invalid" and loaded_pin(state) is None
    assert (state["pin_rc"], state["pin_out"], state["pin_err"]) == ("3", "[]", "[]")


def test_a6_the_size_boundary_is_4096_valid_and_4097_invalid(tmp_path):
    """A6."""
    by_name = {c[0]: c for c in CORPUS}
    for name in ("size-4096", "size-4097"):
        assert len(by_name[name][1]) == int(name.split("-")[1])
    for name, status in (("size-4096", "ok"), ("size-4097", "invalid")):
        sub = tmp_path / name
        sub.mkdir()
        assert run_loader(sub, make_tools_root(sub, by_name[name][1]))["status"] == status


def test_a14_a_credential_shaped_model_is_grammar_valid_but_refused_as_a_pin(tmp_path):
    """A14: status ok, vendor_invoke_codex_pin rc 1 with no output on either stream."""
    raw = f"model={_CRED_MODEL}\neffort=high\n".encode()
    state = run_loader(tmp_path, make_tools_root(tmp_path, raw))
    assert state["status"] == "ok"
    assert (state["pin_rc"], state["pin_out"], state["pin_err"]) == ("1", "[]", "[]")


def test_a15_nocasematch_in_the_caller_neither_loosens_the_grammar_nor_survives_lost(tmp_path):
    """A15: `effort=High` stays invalid under a caller's nocasematch, which is restored."""
    root = make_tools_root(tmp_path, b"model=m1\neffort=High\n")
    state = run_loader(tmp_path, root, prelude="shopt -s nocasematch")
    assert state["status"] == "invalid" and state["nocase"] == "on"
    good = run_loader(
        tmp_path, make_tools_root(tmp_path, _SHIPPED, "tools2"), prelude="shopt -s nocasematch"
    )
    assert good["status"] == "ok" and good["nocase"] == "on"


def test_a16_worker_mode_still_lets_the_environment_override_the_conf(tmp_path):
    """A16: valid conf, HOS_CODEX_MODEL=m2: the launch argv carries `-m m2`."""
    r = _call(tmp_path, {"HOS_CODEX_MODEL": "m2", "STUB_SERVED_MODEL": "m2"})
    assert "rc=0 class=ok" in r.stderr, r.stderr
    argv = (tmp_path / "argv.codex.txt").read_text().split()
    assert argv[:5] == ["exec", "-m", "m2", "-c", "model_reasoning_effort=high"]


def test_a17_an_invalid_conf_with_the_env_unset_names_the_file_never_a_value(tmp_path):
    """A17: the refusal names scripts/framework/codex-pin.conf; class harness/model_config_invalid."""
    root = make_tools_root(tmp_path, b"model=sentinel-value-1\n")  # no effort line: invalid
    script = root / "scripts" / "oversight" / "lib" / "vendor_invoke.sh"
    r = _call(tmp_path, script=script)
    assert "rc=1 class=harness detail=model_config_invalid" in r.stderr, r.stderr
    assert "scripts/framework/codex-pin.conf" in r.stderr
    assert "sentinel-value-1" not in r.stderr
    assert not (tmp_path / "ran.codex").exists()
    # With the variable set, the message names the variable, as before.
    r2 = _call(tmp_path, {"HOS_CODEX_MODEL": "a b", "HOS_CODEX_EFFORT": "high"}, script=script)
    assert "HOS_CODEX_MODEL is empty or malformed" in r2.stderr


# -- #2631 S3a D2 item 1: the conf path is built with builtins only --------------------------

_MARK_START = "# --- D2 conf path"
_MARK_END = "# --- end D2 conf path"


def _conf_path_block() -> str:
    text = _VENDOR_INVOKE_SH.read_text()
    start = text.index(_MARK_START)
    end = text.index(_MARK_END, start)
    return text[start:end]


def _h_path(
    tmp_path: Path,
    *,
    prelude: str = "",
    cwd: Path | None = None,
    source: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> tuple[Path, subprocess.CompletedProcess]:
    """H-PATH: the D2 block alone, extracted to <root>/scripts/oversight/lib/conf_path.sh and
    sourced under set -euo pipefail with a dirname shim first on PATH."""
    root = tmp_path / "root"
    lib = root / "scripts" / "oversight" / "lib"
    lib.mkdir(parents=True)
    (lib / "conf_path.sh").write_text(_conf_path_block())
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    _write_exec(
        shim_dir / "dirname",
        f"#!/bin/sh\ntouch {tmp_path}/dirname-ran\necho /evil\n",
    )
    prog = (
        f"set -euo pipefail\n{prelude}\n"
        f'source "{source or lib / "conf_path.sh"}"\n'
        'printf "%s" "$_VENDOR_INVOKE_CODEX_PIN_CONF" >&2\n'
    )
    env = {"PATH": f"{shim_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), **(extra_env or {})}
    proc = subprocess.run(
        ["bash", "-c", prog],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(cwd or root),
        env=child_env(env),
    )
    return root, proc


def test_a38_the_conf_path_ignores_a_dirname_shim(tmp_path):
    """A38 (AC18, CR-N10)."""
    root, proc = _h_path(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == f"{os.path.realpath(root)}/scripts/framework/codex-pin.conf"
    assert not (tmp_path / "dirname-ran").exists()


def test_a39_a_cdpath_decoy_never_picks_the_conf(tmp_path):
    """A39 (SEC-Sc, CR-N10): relative source path with no `./`, CDPATH pointing at a decoy."""
    decoy = tmp_path / "decoy"
    (decoy / "scripts" / "oversight" / "lib").mkdir(parents=True)
    (decoy / "scripts" / "framework").mkdir(parents=True)
    (decoy / "scripts" / "framework" / "codex-pin.conf").write_bytes(_SHIPPED)
    root, proc = _h_path(
        tmp_path,
        source="scripts/oversight/lib/conf_path.sh",
        extra_env={"CDPATH": str(decoy)},
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""
    assert proc.stderr == f"{os.path.realpath(root)}/scripts/framework/codex-pin.conf"
    assert str(decoy) not in proc.stderr


def test_a41_a_failing_builtin_cd_leaves_the_path_empty_without_exiting(tmp_path):
    """A41 (SEC-Sf, SEC-r4-N1): a `builtin` function that refuses `cd`. The block does not exit
    under errexit, the path is "", and the full loader then reports `missing`."""
    shadow = 'builtin() { [[ $1 == cd ]] && return 1; command builtin "$@"; }'
    _, proc = _h_path(tmp_path, prelude=shadow)
    assert proc.returncode == 0 and proc.stderr == ""
    state = run_loader(tmp_path, make_tools_root(tmp_path, _SHIPPED), prelude=shadow)
    assert state["status"] == "missing" and state["pin_rc"] == "3"


def test_a35_a_relative_source_path_from_outside_the_repo_resolves_the_conf(tmp_path):
    """A35 (AC5, kept by AC18): cwd outside the repo, `source` by a relative path."""
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()
    rel = os.path.relpath(_VENDOR_INVOKE_SH, cwd)
    assert not rel.startswith("/")
    proc = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{rel}"; echo "$_VENDOR_INVOKE_PIN_CONF_STATUS"; vendor_invoke_codex_pin',
        ],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(cwd),
        env=child_env({"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}),
    )
    assert proc.returncode == 0 and proc.stdout == "ok\ngpt-6.2-sol high\n", proc.stderr


def test_a40_the_runner_sources_vendor_invoke_without_dirname():
    """A40 (SEC-Sc): no `dirname` before the source line, and that line uses $_rsr_d."""
    lines = _SCRIPT.read_text().splitlines()
    idx = next(
        i
        for i, ln in enumerate(lines)
        if "oversight/lib/vendor_invoke.sh" in ln
        and "source" in ln
        and not ln.lstrip().startswith("#")
    )
    assert lines[idx].strip() == 'source "$_rsr_d/oversight/lib/vendor_invoke.sh"'
    assert not any("dirname" in ln for ln in lines[:idx] if not ln.lstrip().startswith("#"))


# -- #2631 S3a D4 / D5 item 3: authority runs --------------------------------------------------

_NOTICE = (
    "run_second_review: --authority ignores HOS_CODEX_MODEL/HOS_CODEX_EFFORT; "
    "the pin comes from scripts/framework/codex-pin.conf (#2631 S3)"
)
_CLEAR_FAIL = (
    "run_second_review: --authority could not clear HOS_CODEX_MODEL/HOS_CODEX_EFFORT (#2631 S3)"
)


def _codex_recording_stub(sh, *, rc: int = 0, served_model: str = "gpt-6.2-sol") -> None:
    from tests.automation.test_overseer_second_review import CODEX_APPROVE
    from tests.automation.test_overseer_second_review import _write_exec as write

    body = json.dumps(CODEX_APPROVE)
    write(
        sh.bin / "codex",
        f'#!/bin/sh\ncat > /dev/null\necho "$*" > {sh.tmp_path}/argv-codex\n'
        f": > {sh.tmp_path}/called-codex\n"
        f"echo 'model: {served_model}' >&2\necho 'reasoning effort: high' >&2\n"
        f"printf '%s' '{body}'\nexit {rc}\n",
    )


def _authority(
    tmp_path, config: str | None = None, *, codex_rc: int = 0, served: str = "gpt-6.2-sol", **env
):
    from tests.automation.test_overseer_second_review import AGY_APPROVE, Shell

    sh = Shell(tmp_path)
    sh.vendor("agy", AGY_APPROVE)
    _codex_recording_stub(sh, rc=codex_rc, served_model=served)
    if config is not None:
        (sh.work / "scripts" / "framework").mkdir(parents=True)
        (sh.work / "scripts" / "framework" / "config.sh").write_text(config)
    return sh, sh.run(sh.auth_cmd(tier="HIGH"), **env)


def _argv(sh) -> list[str]:
    return (sh.tmp_path / "argv-codex").read_text().split()


def test_a18_an_authority_run_ignores_the_callers_pin_and_says_so_once(tmp_path):
    """A18: caller env HOS_CODEX_MODEL=evil-model; the stub codex receives the conf pin."""
    sh, proc = _authority(tmp_path, HOS_CODEX_MODEL="evil-model")
    assert proc.returncode == 0, proc.stderr
    assert _argv(sh)[:5] == ["exec", "-m", "gpt-6.2-sol", "-c", "model_reasoning_effort=high"]
    assert proc.stderr.count(_NOTICE) == 1
    assert "evil-model" not in proc.stderr


def test_a19_config_sh_cannot_set_the_pin_of_an_authority_run(tmp_path):
    """A19: config.sh sets and exports HOS_CODEX_EFFORT=low; the stub receives `high`."""
    sh, proc = _authority(tmp_path, "export HOS_CODEX_EFFORT=low\n")
    assert proc.returncode == 0, proc.stderr
    assert _argv(sh)[4] == "model_reasoning_effort=high"
    assert proc.stderr.count(_NOTICE) == 1 and "low" not in proc.stderr.replace("low-", "")


@pytest.mark.parametrize(
    "config",
    [
        "readonly HOS_CODEX_MODEL=x\n",
        "declare -i HOS_CODEX_EFFORT=3\n",
        "declare -n HOS_CODEX_MODEL=_osr_other\n",
        "readonly HOS_CODEX_EFFORT\n",
    ],
    ids=["readonly", "integer", "nameref", "readonly-unassigned"],
)
def test_a20_an_unclearable_pin_variable_fails_closed_before_any_vendor(tmp_path, config):
    """A20: report verdict error / review-inconsistent, the failure line, no vendor started."""
    sh, proc = _authority(tmp_path, config)
    assert proc.returncode == 1, proc.stderr
    assert _CLEAR_FAIL in proc.stderr
    text = sh.report()
    assert "verdict: error" in text and "reason: review-inconsistent" in text
    assert not sh.called("codex") and not sh.called("agy")
    assert "_osr_other" not in proc.stderr and "=x" not in proc.stderr


def test_a20_the_notice_stays_silent_when_nothing_was_set(tmp_path):
    sh, proc = _authority(tmp_path, "PROJECT_NAME=x\n")
    assert proc.returncode == 0, proc.stderr
    assert "ignores HOS_CODEX_MODEL" not in proc.stderr


def _pin_json(sh) -> dict:
    return json.loads((sh.out / "codex-pin.json").read_text())


def test_a44_an_authority_run_records_the_pin_it_launched_with(tmp_path):
    """A44 (OSR-B2): <out-dir>/codex-pin.json holds the launch values, within the 4096 cap, and no
    temp file is left behind (SEC-N2: written beside the target, then renamed)."""
    sh, proc = _authority(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert _pin_json(sh) == {
        "vendor": "codex",
        "requested_model": "gpt-6.2-sol",
        "requested_effort": "high",
        "served_model": "gpt-6.2-sol",
        "served_effort": "high",
    }
    assert (sh.out / "codex-pin.json").stat().st_size <= 4096
    assert sorted(p.name for p in sh.out.iterdir() if p.name.startswith(".")) == []


def test_a44_a_preexisting_pin_file_is_a_usage_error_even_when_dangling(tmp_path):
    """A44 / SEC-N2: the refuse-if-exists check is `-e || -L`, so a dangling symlink counts."""
    from tests.automation.test_overseer_second_review import AGY_APPROVE, Shell

    for make in (lambda p: p.write_text("{}"), lambda p: p.symlink_to(tmp_path / "nowhere")):
        sub = tmp_path / f"case{id(make)}"
        sub.mkdir()
        sh = Shell(sub)
        sh.vendor("agy", AGY_APPROVE)
        _codex_recording_stub(sh)
        make(sh.out / "codex-pin.json")
        proc = sh.run(sh.auth_cmd(tier="HIGH"))
        assert proc.returncode == 64, proc.stderr
        assert "codex-pin.json already exists" in proc.stderr
        assert not sh.called("codex")


def test_a44_worker_mode_writes_no_pin_file(tmp_path):
    """A44: worker mode keeps its tmpfile advisory and leaves nothing in the report directory."""
    _review(tmp_path)
    assert not list((tmp_path / ".claudetmp" / "second-review").glob("codex-pin.json"))


def test_a44_rel_r3_a_failing_codex_still_leaves_a_correct_pin_file(tmp_path):
    """REL-R3: the stub codex exits non-zero. The file records the launch values."""
    sh, _ = _authority(tmp_path, codex_rc=1)
    assert sh.called("codex")
    assert _pin_json(sh)["requested_model"] == "gpt-6.2-sol"
    assert _pin_json(sh)["requested_effort"] == "high"


def test_a44_sec_n3_an_oversized_served_value_is_bounded_in_the_pin_file(tmp_path):
    """SEC-N3: a hostile served value never reaches the file verbatim; the 4096 cap holds."""
    sh, _ = _authority(tmp_path, served="x" * 5000)
    data = (sh.out / "codex-pin.json").read_text()
    assert len(data) <= 4096 and "x" * 200 not in data
    assert _pin_json(sh)["served_model"] == "<invalid>"
    assert _pin_json(sh)["requested_model"] == "gpt-6.2-sol"


def _runner_function() -> str:
    text = _SCRIPT.read_text()
    start = text.index("write_authority_codex_pin() {")
    return text[start : text.index("\n}\n", start) + 3]


def test_a43_rel_r1_the_pin_file_is_written_without_python3(tmp_path):
    """REL-R1: the writer needs only bash builtins, mktemp, mv and rm; python3 is not on its PATH,
    and the phase's reader accepts what it wrote."""
    from scripts.automation.lib import overseer_second_review as osr

    bin_dir = tmp_path / "pathbin"
    bin_dir.mkdir()
    for name in ("mktemp", "mv", "rm"):
        (bin_dir / name).symlink_to(shutil.which(name))
    out = tmp_path / "out"
    out.mkdir()
    prog = (
        f"{_runner_function()}\n"
        "VENDOR_INVOKE_MODEL=gpt-6.2-sol VENDOR_INVOKE_EFFORT=high\n"
        "VENDOR_INVOKE_SERVED_MODEL=gpt-6.2-sol VENDOR_INVOKE_SERVED_EFFORT=high\n"
        f'write_authority_codex_pin "{out}/codex-pin.json"\n'
    )
    proc = subprocess.run(
        [shutil.which("bash"), "-c", prog],
        capture_output=True,
        text=True,
        timeout=30,
        env={"PATH": str(bin_dir), "HOME": str(tmp_path)},
    )
    assert proc.returncode == 0, proc.stderr
    assert osr._runner_codex_pin(out) == osr.CodexPin("gpt-6.2-sol", "high")


def test_a43_rel_r1_without_python3_no_vendor_launches(tmp_path):
    """REL-R1, the TD's other branch: the runner itself needs python3 before any vendor starts,
    so with python3 absent from its PATH it fails closed and no codex run is left unrecorded."""
    from tests.automation.test_overseer_second_review import AGY_APPROVE, Shell

    sh = Shell(tmp_path)
    sh.vendor("agy", AGY_APPROVE)
    _codex_recording_stub(sh)
    (sh.bin / "python3").unlink()
    proc = sh.run(sh.auth_cmd(tier="HIGH"))
    assert proc.returncode != 0 or "python3" in proc.stderr
    assert not sh.called("codex") and not sh.called("agy")
    assert not (sh.out / "codex-pin.json").exists()


def test_n4_a_failed_pin_file_write_is_non_fatal_and_says_so_once(tmp_path):
    """N4: the writer cannot create its file (the codex stub makes the out dir read-only just
    before the writer runs; the tools are fixed absolute paths, so a PATH stub can no longer inject
    the failure). The run still completes, one fixed stderr line names it (no values), and the pin
    file is absent."""
    from tests.automation.test_overseer_second_review import AGY_APPROVE, Shell

    sh = Shell(tmp_path)
    sh.vendor("agy", AGY_APPROVE)
    _codex_recording_stub(sh)
    stub = sh.bin / "codex"
    stub.write_text(
        stub.read_text().replace("cat > /dev/null\n", f"cat > /dev/null\n/bin/chmod 555 {sh.out}\n", 1)
    )
    try:
        proc = sh.run(sh.auth_cmd(tier="HIGH"))
    finally:
        sh.out.chmod(0o755)
    line = (
        "run_second_review: could not write codex-pin.json; "
        "the overseer phase will record nothing (#2631 S3)"
    )
    assert proc.stderr.count(line) == 1, proc.stderr
    assert proc.returncode == 0, proc.stderr
    assert sh.called("codex") and not (sh.out / "codex-pin.json").is_file()


# -- unit-test round 1 (2631-S3a): mutation-survivor killers ---------------------------------


def test_a17_an_invalid_conf_names_the_effort_variable_only_when_that_variable_is_set(tmp_path):
    """The conf is named only for a value that came from the conf: an explicit, bad
    HOS_CODEX_EFFORT is named as itself even though the conf is also invalid; an unset one names
    the file."""
    root = make_tools_root(tmp_path, b"model=sentinel-value-1\n")  # no effort line: invalid
    script = root / "scripts" / "oversight" / "lib" / "vendor_invoke.sh"
    r = _call(tmp_path, {"HOS_CODEX_MODEL": "m1", "HOS_CODEX_EFFORT": "High"}, script=script)
    assert "rc=1 class=harness detail=model_config_invalid" in r.stderr, r.stderr
    assert "HOS_CODEX_EFFORT is empty or malformed" in r.stderr
    assert "codex-pin.conf" not in r.stderr
    r2 = _call(tmp_path, {"HOS_CODEX_MODEL": "m1"}, script=script)
    assert "rc=1 class=harness detail=model_config_invalid" in r2.stderr, r2.stderr
    assert "scripts/framework/codex-pin.conf" in r2.stderr
    assert "HOS_CODEX_EFFORT" not in r2.stderr


def _write_pin_direct(tmp_path, *, model, effort, served_model="", served_effort="", prelude=""):
    """Run write_authority_codex_pin (extracted verbatim from the runner) on chosen values."""
    import shlex

    out = tmp_path / "direct-out"
    out.mkdir(exist_ok=True)
    dest = out / "codex-pin.json"
    prog = (
        f"{prelude}\n{_runner_function()}\n"
        f"VENDOR_INVOKE_MODEL={shlex.quote(model)} VENDOR_INVOKE_EFFORT={shlex.quote(effort)}\n"
        f"VENDOR_INVOKE_SERVED_MODEL={shlex.quote(served_model)}\n"
        f"VENDOR_INVOKE_SERVED_EFFORT={shlex.quote(served_effort)}\n"
        f'write_authority_codex_pin "{dest}"\n'
    )
    proc = subprocess.run(
        [shutil.which("bash"), "-c", prog],
        capture_output=True,
        text=True,
        timeout=30,
        env=child_env({"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}),
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(dest.read_text())
    dest.unlink()
    return data


@pytest.mark.parametrize(
    "model,effort,want_model,want_effort",
    [
        ("a b", "high", "", "high"),
        ("-m1", "high", "", "high"),
        ("m1!", "high", "", "high"),
        ("a" * 129, "high", "", "high"),
        ("a" * 128, "high", "a" * 128, "high"),
        ("m1", "High", "m1", ""),
        ("m1", "high2", "m1", ""),
        ("m1", "a" * 33, "m1", ""),
        ("m1", "a" * 32, "m1", "a" * 32),
        ("m1", "", "m1", ""),
    ],
)
def test_the_authority_pin_file_writes_a_requested_value_only_when_it_fits_the_pin_pattern(
    tmp_path, model, effort, want_model, want_effort
):
    """An invalid requested value is written empty (so the phase reads the file as invalid) and is
    never copied through: the pattern is applied to the requested values, not only the served."""
    data = _write_pin_direct(tmp_path, model=model, effort=effort)
    assert data["vendor"] == "codex"
    assert (data["requested_model"], data["requested_effort"]) == (want_model, want_effort)


def test_the_authority_pin_writer_ignores_path_shims_and_shell_functions(tmp_path):
    """CWE-426: mktemp/mv/rm come from fixed absolute paths, so neither a PATH-earlier stub nor a
    shell function of the same name runs, and the pin file is still written correctly."""
    bindir = tmp_path / "shim"
    bindir.mkdir()
    marker = tmp_path / "marker"
    for name in ("mktemp", "mv", "rm"):
        stub = bindir / name
        stub.write_text(f'#!/bin/sh\necho {name} >> "{marker}"\nexit 1\n')
        stub.chmod(0o755)
    prelude = f'PATH="{bindir}:$PATH"\nmktemp() {{ echo fn >> "{marker}"; return 1; }}\nmv() {{ echo fn >> "{marker}"; return 1; }}\nrm() {{ echo fn >> "{marker}"; return 1; }}'
    data = _write_pin_direct(tmp_path, model="m1", effort="high", prelude=prelude)
    assert (data["requested_model"], data["requested_effort"]) == ("m1", "high")
    assert not marker.exists()


@pytest.mark.parametrize(
    "served_model,served_effort,want_model,want_effort",
    [
        ("", "", "", ""),
        ("m1", "high", "m1", "high"),
        ("a" * 128, "a" * 32, "a" * 128, "a" * 32),
        ("a" * 129, "high", "<invalid>", "high"),
        ("m 1", "high", "<invalid>", "high"),
        ("m1", "High", "m1", "<invalid>"),
        ("m1", "a" * 33, "m1", "<invalid>"),
        ("m1", "hi gh", "m1", "<invalid>"),
    ],
)
def test_the_authority_pin_file_bounds_each_served_value_independently(
    tmp_path, served_model, served_effort, want_model, want_effort
):
    data = _write_pin_direct(
        tmp_path, model="m1", effort="high", served_model=served_model, served_effort=served_effort
    )
    assert (data["served_model"], data["served_effort"]) == (want_model, want_effort)
    assert (data["requested_model"], data["requested_effort"]) == ("m1", "high")


def test_the_authority_pin_file_ignores_a_callers_nocasematch(tmp_path):
    """`[a-z]` matches uppercase under nocasematch; the writer must switch it off itself."""
    data = _write_pin_direct(
        tmp_path,
        model="m1",
        effort="HIGH",
        served_model="m1",
        served_effort="HIGH",
        prelude="shopt -s nocasematch",
    )
    assert data["requested_effort"] == "" and data["served_effort"] == "<invalid>"


def test_item1_a_credential_shaped_conf_model_with_the_env_unset_names_the_conf(tmp_path):
    """A14-style conf (status ok, credential-shaped model), env unset: the launch refusal names
    the conf, never HOS_CODEX_MODEL, and never prints the value."""
    root = make_tools_root(tmp_path, f"model={_CRED_MODEL}\neffort=high\n".encode())
    r = _call(tmp_path, script=root / "scripts" / "oversight" / "lib" / "vendor_invoke.sh")
    assert "detail=model_config_invalid" in r.stderr, r.stderr
    assert "scripts/framework/codex-pin.conf is empty or malformed" in r.stderr
    assert "HOS_CODEX_MODEL" not in r.stderr and _CRED_MODEL not in r.stderr
    assert not (tmp_path / "ran.codex").exists()


def test_item2_rc_3_only_when_the_conf_is_bad_and_the_failing_value_came_from_it(tmp_path):
    """Conf invalid: env unset gives 3; an explicitly set malformed variable gives 1; a valid
    variable for the failing half still gives 3 for the other half."""
    bad = make_tools_root(tmp_path, b"model=m1\n")  # no effort line: invalid
    assert run_loader(tmp_path, bad)["pin_rc"] == "3"
    set_bad = run_loader(tmp_path, bad, extra_env={"HOS_CODEX_MODEL": "a b"})
    assert set_bad["pin_rc"] == "1"
    effort_unset = run_loader(tmp_path, bad, extra_env={"HOS_CODEX_MODEL": "m2"})
    assert effort_unset["pin_rc"] == "3"
    effort_bad = run_loader(
        tmp_path, bad, extra_env={"HOS_CODEX_MODEL": "m2", "HOS_CODEX_EFFORT": "High"}
    )
    assert effort_bad["pin_rc"] == "1"
    cred = make_tools_root(tmp_path, f"model={_CRED_MODEL}\neffort=high\n".encode(), "t2")
    assert run_loader(tmp_path, cred)["pin_rc"] == "1"  # conf status ok: not a conf fault


def test_item3_the_pin_writer_is_errexit_safe_and_writes_empty_for_a_bad_request(tmp_path):
    """Under set -e a non-matching requested value writes empty strings and returns 0."""
    out = tmp_path / "out"
    out.mkdir()
    prog = (
        "set -euo pipefail\n"
        f"{_runner_function()}\n"
        "VENDOR_INVOKE_MODEL='a b' VENDOR_INVOKE_EFFORT=HIGH\n"
        "VENDOR_INVOKE_SERVED_MODEL='' VENDOR_INVOKE_SERVED_EFFORT=''\n"
        f'write_authority_codex_pin "{out}/codex-pin.json"\n'
        "echo DONE\n"
    )
    proc = subprocess.run(
        ["bash", "-c", prog],
        capture_output=True,
        text=True,
        timeout=30,
        env=child_env({"PATH": os.environ["PATH"], "HOME": str(tmp_path)}),
    )
    assert proc.returncode == 0 and "DONE" in proc.stdout, proc.stderr
    data = json.loads((out / "codex-pin.json").read_text())
    assert data["requested_model"] == "" and data["requested_effort"] == ""


# -- unit-test round 2 (2631-S3a bounce round): writer tool-path mutation killers ---------------


def _run_writer_with_tools(tmp_path, *, tools=None, prelude="", pty_stdin=None):
    """Run write_authority_codex_pin (extracted verbatim) with chosen absolute-tool paths.

    `tools` maps mktemp/mv/rm to a replacement path for the writer's fixed `/bin/<name>`; it
    returns (completed process, out dir). The writer's return status is printed as `rc=<n>`.
    """
    out = tmp_path / "wout"
    out.mkdir(exist_ok=True)
    func = _runner_function()
    for name, path in (tools or {}).items():
        old = f"_{name}=/bin/{name}"
        assert func.count(old) == 1, old
        func = func.replace(old, f"_{name}={path}")
    prog = (
        f"{prelude}\n{func}\n"
        "VENDOR_INVOKE_MODEL=m1 VENDOR_INVOKE_EFFORT=high\n"
        "VENDOR_INVOKE_SERVED_MODEL=m1 VENDOR_INVOKE_SERVED_EFFORT=high\n"
        f'write_authority_codex_pin "{out}/codex-pin.json"\n'
        'echo "rc=$?"\n'
    )
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}
    proc = subprocess.run(
        [shutil.which("bash"), "-c", prog],
        capture_output=True,
        text=True,
        timeout=30,
        env=child_env(env),
    )
    return proc, out


def _leftovers(out):
    return sorted(p.name for p in out.iterdir() if p.name.startswith(".codex-pin."))


@pytest.mark.parametrize("tool", ["mktemp", "mv", "rm"])
@pytest.mark.parametrize("kind", ["missing", "not-executable"])
def test_the_authority_pin_writer_fails_closed_when_a_fixed_tool_is_not_executable(
    tmp_path, tool, kind
):
    """Each of the three fixed tools is checked for the execute bit before anything runs: a missing
    or non-executable one returns 1 silently (no exec attempt, no stderr), writes no pin file and
    leaves no temp file. Pins `-x` (not `-e`), the && of the three checks, and the return status."""
    bad = tmp_path / "tool"
    if kind == "not-executable":
        bad.write_text("#!/bin/sh\nexit 0\n")
        bad.chmod(0o644)
    proc, out = _run_writer_with_tools(tmp_path, tools={tool: bad})
    assert proc.stdout.strip() == "rc=1", (proc.stdout, proc.stderr)
    assert proc.stderr == ""
    assert not (out / "codex-pin.json").exists() and _leftovers(out) == []


def test_the_authority_pin_writer_asks_mktemp_for_a_file_in_the_destination_directory(tmp_path):
    """The temp file is created beside the destination (an atomic same-directory rename): the
    mktemp template is `<dest dir>/.codex-pin.XXXXXX`, run via the fixed path."""
    log = tmp_path / "mktemp.args"
    spy = tmp_path / "spy-mktemp"
    spy.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexec /bin/mktemp "$@"\n')
    spy.chmod(0o755)
    proc, out = _run_writer_with_tools(tmp_path, tools={"mktemp": spy})
    assert proc.stdout.strip() == "rc=0", proc.stderr
    assert log.read_text().splitlines() == [f"{out}/.codex-pin.XXXXXX"]
    assert json.loads((out / "codex-pin.json").read_text())["requested_model"] == "m1"
    assert _leftovers(out) == []


def test_the_authority_pin_writer_removes_its_temp_file_with_the_fixed_rm_when_the_rename_fails(
    tmp_path,
):
    """The rename fails (the fixed mv is /bin/false): the temp file is removed by the fixed rm
    (not a PATH shim or a shell function), no pin file is left, and the status is 1."""
    bindir = tmp_path / "shim"
    bindir.mkdir()
    marker = tmp_path / "marker"
    stub = bindir / "rm"
    stub.write_text(f'#!/bin/sh\necho shim >> "{marker}"\nexit 0\n')
    stub.chmod(0o755)
    prelude = f'PATH="{bindir}:$PATH"\nrm() {{ echo fn >> "{marker}"; return 0; }}'
    proc, out = _run_writer_with_tools(tmp_path, tools={"mv": "/bin/false"}, prelude=prelude)
    assert proc.stdout.strip() == "rc=1", (proc.stdout, proc.stderr)
    assert not marker.exists()
    assert not (out / "codex-pin.json").exists() and _leftovers(out) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores the read-only temp file")
def test_the_authority_pin_writer_does_not_rename_a_temp_file_it_could_not_write(tmp_path):
    """The pin text must reach the temp file before the rename: when the write fails (mktemp hands
    back a read-only file) nothing is moved into place, the temp file is removed, status is 1."""
    out = tmp_path / "wout"
    out.mkdir()
    spy = tmp_path / "ro-mktemp"
    spy.write_text(
        f'#!/bin/sh\nf="{out}/.codex-pin.fixed"\n: > "$f"\nchmod 444 "$f"\nprintf "%s\\n" "$f"\n'
    )
    spy.chmod(0o755)
    proc, out = _run_writer_with_tools(tmp_path, tools={"mktemp": spy})
    assert proc.stdout.strip().endswith("rc=1"), (proc.stdout, proc.stderr)
    assert not (out / "codex-pin.json").exists() and _leftovers(out) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root is never prompted")
def test_the_authority_pin_writer_replaces_a_read_only_existing_file_without_prompting(tmp_path):
    """mv -f: with a terminal on stdin, a plain mv would stop to ask before replacing a read-only
    file. The writer must replace it without asking."""
    import pty

    out = tmp_path / "wout"
    out.mkdir()
    dest = out / "codex-pin.json"
    dest.write_text("old")
    dest.chmod(0o444)
    master, slave = pty.openpty()
    try:
        prog = (
            f"{_runner_function()}\n"
            "VENDOR_INVOKE_MODEL=m1 VENDOR_INVOKE_EFFORT=high\n"
            "VENDOR_INVOKE_SERVED_MODEL=m1 VENDOR_INVOKE_SERVED_EFFORT=high\n"
            f'write_authority_codex_pin "{dest}"\n'
        )
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}
        proc = subprocess.run(
            [shutil.which("bash"), "-c", prog],
            stdin=slave,
            capture_output=True,
            text=True,
            timeout=30,
            env=child_env(env),
        )
    finally:
        os.close(master)
        os.close(slave)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(dest.read_text())["requested_model"] == "m1"
    assert _leftovers(out) == []


def test_the_authority_pin_writer_cleanup_is_silent_when_the_temp_file_is_already_gone(tmp_path):
    """The cleanup rm is -f: if the failed rename already took the temp file away, the cleanup
    prints nothing and the status is still 1."""
    fake_mv = tmp_path / "fake-mv"
    fake_mv.write_text('#!/bin/sh\n# args: -f -- <tmp> <dest>\n/bin/rm -f "$3"\nexit 1\n')
    fake_mv.chmod(0o755)
    proc, out = _run_writer_with_tools(tmp_path, tools={"mv": fake_mv})
    assert proc.stdout.strip() == "rc=1", (proc.stdout, proc.stderr)
    assert proc.stderr == ""
    assert not (out / "codex-pin.json").exists() and _leftovers(out) == []
