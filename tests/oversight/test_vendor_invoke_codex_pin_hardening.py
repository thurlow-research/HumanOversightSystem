"""#2631 S1 — hardening of the Codex pin path in vendor_invoke.sh.

Items covered (from the #2616 second-review follow-ups):
  2  credential-shaped model values are invalid (CWE-532)
  3  the pin path is case-sensitive under the caller's `nocasematch` (CWE-178)
  4  `model_rejected` cannot span a line break
  6  NUL bytes in codex stderr fail closed (CWE-158)
  7  malformed header values never reach VENDOR_INVOKE_STDERR (CWE-532)
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.oversight.test_vendor_invoke_codex_pin import _VENDOR_INVOKE_SH, _env, _write_exec
from tests.oversight.test_vendor_invoke_codex_pin_gaps import _SCRIPTABLE_STUB

SK = "sk-abcdefghijklmnopqrstuvwxyz0123"  # pragma: allowlist secret
AKIA = "AKIAIOSFODNN7EXAMPLE"  # pragma: allowlist secret
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3.sig"  # pragma: allowlist secret
TOKENS = [SK, AKIA, JWT]
GOOD_HDR = "--------\\nmodel: gpt-6.2-sol\\nreasoning effort: high\\n--------\\n"


def _run(tmp_path: Path, body: str, extra: dict[str, str] | None = None, prelude: str = ""):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _SCRIPTABLE_STUB)
    _write_exec(fake_bin / "agy", _SCRIPTABLE_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'{prelude}\nsource "{_VENDOR_INVOKE_SH}"\n{body}\n')
    return subprocess.run(
        ["bash", str(snippet)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=_env(tmp_path, fake_bin, extra),
    )


_CALL = """
prompt=$(vendor_invoke_tmpfile); printf hello > "$prompt"
out=$(vendor_invoke_tmpfile)
vendor_invoke codex 30 "$prompt" "$out" --flag
rc=$?
echo "rc=$rc class=$VENDOR_INVOKE_CLASS detail=$VENDOR_INVOKE_DETAIL"
echo "served=[$VENDOR_INVOKE_SERVED_MODEL|$VENDOR_INVOKE_SERVED_EFFORT]"
echo "tail=$VENDOR_INVOKE_STDERR"
shopt -q nocasematch && echo "nocase=on" || echo "nocase=off"
"""


def _call(tmp_path: Path, extra: dict[str, str], prelude: str = ""):
    return _run(tmp_path, _CALL, extra, prelude)


def _all_output(r: subprocess.CompletedProcess) -> str:
    return r.stdout + r.stderr


# ── A: credential-shaped model values ────────────────────────────────────────
@pytest.mark.parametrize("token", TOKENS)
def test_credential_shaped_hos_codex_model_is_refused_and_never_echoed(tmp_path, token):
    r = _call(tmp_path, {"HOS_CODEX_MODEL": token})
    assert "rc=1 class=harness detail=model_config_invalid" in r.stdout, _all_output(r)
    assert token not in _all_output(r)
    assert not (tmp_path / "argv.codex.txt").exists(), "codex must not be launched"


@pytest.mark.parametrize("token", TOKENS)
def test_credential_shaped_served_model_is_invalid_mismatch(tmp_path, token):
    r = _call(
        tmp_path,
        {"STUB_STDERR": f"--------\\nmodel: {token}\\nreasoning effort: high\\n--------\\n"},
    )
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|high]" in r.stdout
    assert token not in _all_output(r)


@pytest.mark.parametrize("token", TOKENS)
def test_credential_shaped_reroute_target_is_invalid_mismatch(tmp_path, token):
    r = _call(
        tmp_path,
        {"STUB_STDERR": GOOD_HDR + f"model rerouted: gpt-6.2-sol -> {token}\\n"},
    )
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|high]" in r.stdout
    assert token not in _all_output(r)


def test_ordinary_model_names_are_not_credential_shaped(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)


# ── B: nocasematch isolation ─────────────────────────────────────────────────
@pytest.mark.parametrize("state", ["on", "off"])
def test_effort_case_variant_refused_under_nocasematch(tmp_path, state):
    prelude = "shopt -s nocasematch" if state == "on" else "shopt -u nocasematch"
    r = _call(tmp_path, {"HOS_CODEX_EFFORT": "High"}, prelude)
    assert "rc=1 class=harness detail=model_config_invalid" in r.stdout, _all_output(r)
    assert f"nocase={state}" in r.stdout


@pytest.mark.parametrize("state", ["on", "off"])
def test_case_variant_served_model_is_mismatch_and_state_restored(tmp_path, state):
    prelude = "shopt -s nocasematch" if state == "on" else "shopt -u nocasematch"
    r = _call(
        tmp_path,
        {"STUB_STDERR": "--------\\nmodel: GPT-6.2-SOL\\nreasoning effort: high\\n--------\\n"},
        prelude,
    )
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert f"nocase={state}" in r.stdout


@pytest.mark.parametrize("state", ["on", "off"])
def test_direct_calls_are_case_sensitive_and_restore_state(tmp_path, state):
    prelude = "shopt -s nocasematch" if state == "on" else "shopt -u nocasematch"
    body = """
_vendor_invoke_codex_config_valid "gpt-6.2-sol" "High"; echo "cfg_effort=$?"
shopt -q nocasematch && echo "after_cfg=on" || echo "after_cfg=off"
VENDOR_INVOKE_MODEL="gpt-6.2-sol"; VENDOR_INVOKE_EFFORT="high"
_vendor_invoke_parse_served $'model: GPT-6.2-SOL\\nreasoning effort: HIGH\\n'
echo "mismatch=$_VENDOR_INVOKE_SERVED_MISMATCH served=$VENDOR_INVOKE_SERVED_MODEL|$VENDOR_INVOKE_SERVED_EFFORT"
shopt -q nocasematch && echo "after_parse=on" || echo "after_parse=off"
_vendor_invoke_parse_served $'model rerouted: x -> y\\n'
echo "rr_mismatch=$_VENDOR_INVOKE_SERVED_MISMATCH"
"""
    r = _run(tmp_path, body, None, prelude)
    assert "cfg_effort=2" in r.stdout, _all_output(r)
    assert f"after_cfg={state}" in r.stdout
    assert "mismatch=1 served=GPT-6.2-SOL|<invalid>" in r.stdout
    assert f"after_parse={state}" in r.stdout
    assert "rr_mismatch=1" in r.stdout


def test_scrub_policy_still_matches_case_insensitively(tmp_path):
    """_vendor_invoke_matches_pattern deliberately enables nocasematch."""
    body = """
_vendor_invoke_matches_pattern "my_secret_thing"; echo "m=$?"
_vendor_invoke_matches_pattern "PATH"; echo "p=$?"
"""
    r = _run(tmp_path, body)
    assert "m=0" in r.stdout and "p=1" in r.stdout, _all_output(r)


# ── C: model_rejected cannot span a line break ───────────────────────────────
def test_two_line_error_is_not_model_rejected(tmp_path):
    r = _call(
        tmp_path,
        {"STUB_STDERR": "ERROR: The 'x' model\\nis not supported\\n", "STUB_RC": "1"},
    )
    assert "rc=1 class=vendor detail=vendor_nonzero_exit" in r.stdout, _all_output(r)


def test_same_line_tab_separated_error_is_still_model_rejected(tmp_path):
    r = _call(
        tmp_path,
        {"STUB_STDERR": "ERROR: The 'x' model\\tis  not supported\\n", "STUB_RC": "1"},
    )
    assert "detail=model_rejected" in r.stdout, _all_output(r)


# ── D: NUL bytes ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "header",
    [
        # NUL spliced into the key: stripped text would equal the pin
        "--------\\nmo\\0000del: gpt-6.2-sol\\nreasoning effort: high\\n--------\\n",
        # NUL inside the model value
        "--------\\nmodel: gpt-6.2\\0000-sol\\nreasoning effort: high\\n--------\\n",
        # NUL inside the effort value
        "--------\\nmodel: gpt-6.2-sol\\nreasoning effort: hi\\0000gh\\n--------\\n",
    ],
)
def test_nul_in_stderr_is_a_mismatch(tmp_path, header):
    r = _call(tmp_path, {"STUB_STDERR": header})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
    assert "ignored null byte" not in _all_output(r)


def test_nul_free_stderr_is_unaffected(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    assert "served=[gpt-6.2-sol|high]" in r.stdout


def test_agy_with_nul_in_stderr_is_unchanged(tmp_path):
    body = _CALL.replace("vendor_invoke codex", "vendor_invoke agy")
    r = _run(tmp_path, body, {"STUB_STDERR": "warn\\0000ing\\n"})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)


# ── E: malformed header values never reach the stderr tail ───────────────────
BAD_MODEL = "LEAKY_VALUE!"
BAD_EFFORT = "H1GH_LEAK"


@pytest.mark.parametrize(
    "extra",
    [
        {"STUB_RC": "1"},  # nonzero exit
        {"STUB_STDOUT": ""},  # empty output
        {"STUB_RC": "1", "STUB_STDOUT": ""},
    ],
)
@pytest.mark.parametrize("bad", [BAD_MODEL, SK, AKIA, JWT])
def test_malformed_model_value_absent_from_stderr_tail(tmp_path, extra, bad):
    hdr = f"--------\\nmodel: {bad}\\nreasoning effort: high\\n--------\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, **extra})
    assert "class=vendor" in r.stdout, _all_output(r)
    assert bad not in _all_output(r)
    assert "model: <invalid>" in r.stdout
    assert "reasoning effort: high" in r.stdout


def test_malformed_effort_value_absent_from_stderr_tail(tmp_path):
    hdr = f"--------\\nmodel: gpt-6.2-sol\\nreasoning effort: {BAD_EFFORT}\\n--------\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert "detail=vendor_nonzero_exit" in r.stdout, _all_output(r)
    assert BAD_EFFORT not in _all_output(r)
    assert "reasoning effort: <invalid>" in r.stdout
    assert "model: gpt-6.2-sol" in r.stdout


def test_empty_value_and_colon_form_header_lines_are_handled(tmp_path):
    hdr = "model:\\nreasoning effort:  \\nmodel:LEAKY!X\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert "LEAKY!X" not in _all_output(r)
    assert "model: <invalid>" in r.stdout


def test_valid_header_values_stay_in_the_tail(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR, "STUB_RC": "1"})
    assert "tail=-------- model: gpt-6.2-sol reasoning effort: high --------" in r.stdout
    assert "<invalid>" not in r.stdout


def test_agy_tail_is_not_rewritten(tmp_path):
    body = _CALL.replace("vendor_invoke codex", "vendor_invoke agy")
    r = _run(tmp_path, body, {"STUB_STDERR": "model: LEAKY_AGY\\n", "STUB_RC": "1"})
    assert "tail=model: LEAKY_AGY" in r.stdout, _all_output(r)


def test_stderr_redaction_still_redacts_each_credential_pattern(tmp_path):
    ghp = "ghp_" + "a" * 24
    bearer = "Bearer abcdefghijklmnop12"
    r = _call(
        tmp_path,
        {"STUB_STDERR": f"boom {ghp} {SK} {AKIA} {JWT} {bearer}\\n", "STUB_RC": "1"},
    )
    out = _all_output(r)
    for secret in (ghp, SK, AKIA, bearer):
        assert secret not in out
    assert out.count("[REDACTED]") >= 5


def test_failing_nul_check_fails_closed(tmp_path):
    """wc failing on both stderr size counts (empty == empty) must not pass the NUL check.

    wc call order in vendor_invoke: 1 prompt size, 2 stderr size, 3 NUL-stripped stderr
    size (then stdout size); calls 2 and 3 fail here, everything else runs the real wc.
    """
    real_wc = shutil.which("wc")
    assert real_wc
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    counter = tmp_path / "wc.count"
    _write_exec(
        fake_bin / "wc",
        "#!/bin/bash\n"
        f'n=$(( $(cat "{counter}" 2>/dev/null || echo 0) + 1 )); echo "$n" > "{counter}"\n'
        "(( n == 2 || n == 3 )) && exit 1\n"
        f'exec {real_wc} "$@"\n',
    )
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
