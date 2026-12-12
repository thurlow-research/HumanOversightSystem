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


# ── Mutation-kill tests (unit-test authority, #2631 S1) ──────────────────────
def _tail(r: subprocess.CompletedProcess) -> str:
    """The `tail=` line of `_CALL` (the codex VENDOR_INVOKE_STDERR)."""
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("tail=")]
    assert lines, _all_output(r)
    return lines[0]


@pytest.mark.parametrize(
    "secret",
    [
        "ghp_" + "a" * 24,
        "github_pat_" + "B" * 24,  # pragma: allowlist secret
        SK,
        AKIA,
        JWT,
        "Bearer abcdefghijklmnop12",
    ],
)
def test_each_credential_pattern_is_redacted_on_its_own_and_context_kept(tmp_path, secret):
    r = _call(tmp_path, {"STUB_STDERR": f"boom {secret} after\\n", "STUB_RC": "1"})
    tail = _tail(r)
    assert secret not in _all_output(r)
    assert tail.startswith("tail=boom [REDACTED]") and tail.endswith(" after"), tail
    assert "[REDACTED]" in tail


def test_header_value_of_exactly_1024_bytes_is_still_validated_not_dropped(tmp_path):
    value = " " * 1013 + "gpt-6.2-sol"
    assert len(value) == 1024
    r = _call(tmp_path, {"STUB_STDERR": f"model:{value}\\n", "STUB_RC": "1"})
    assert _tail(r) == "tail=model: gpt-6.2-sol", _tail(r)


def test_header_value_of_1025_bytes_is_invalid_even_if_it_would_trim_to_valid(tmp_path):
    value = " " * 1014 + "gpt-6.2-sol"
    assert len(value) == 1025
    r = _call(tmp_path, {"STUB_STDERR": f"model:{value}\\n", "STUB_RC": "1"})
    assert _tail(r) == "tail=model: <invalid>", _tail(r)


def test_header_value_cap_counts_bytes_not_characters(tmp_path):
    """The sanitizer pins LC_ALL=C: 400 three-byte blanks are 1200 bytes, over the cap."""
    locales = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.lower()
    if "c.utf8" not in locales and "c.utf-8" not in locales:
        pytest.skip("C.UTF-8 locale unavailable")
    value = "　" * 400 + "gpt-6.2-sol"
    r = _call(
        tmp_path,
        {"STUB_STDERR": f"model:{value}\\n", "STUB_RC": "1", "LC_ALL": "C.UTF-8"},
    )
    assert _tail(r) == "tail=model: <invalid>", _tail(r)


def _sgr(n: int) -> str:
    return "\\0033[1m" * n


def test_line_with_more_sgr_escapes_than_the_cap_is_replaced_whole(tmp_path):
    hdr = f"{_sgr(33)}model: gpt-6.2-sol\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert _tail(r) == "tail=<invalid>", _tail(r)


def test_line_with_exactly_the_cap_of_sgr_escapes_is_still_parsed(tmp_path):
    hdr = f"{_sgr(32)}model: gpt-6.2-sol\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert "model: gpt-6.2-sol" in _tail(r), _tail(r)
    assert "<invalid>" not in _tail(r)


def test_sgr_wrapped_malformed_value_is_redacted(tmp_path):
    hdr = "\\0033[1mmodel: LEAKY_VALUE!\\0033[0m\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert "LEAKY_VALUE!" not in _all_output(r)
    assert "model: <invalid>" in _tail(r)


def test_sgr_wrapped_valid_line_is_left_untouched(tmp_path):
    hdr = "\\0033[1mmodel: gpt-6.2-sol\\0033[0m\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert "\x1b[1mmodel: gpt-6.2-sol\x1b[0m" in _tail(r), repr(_tail(r))


def test_crlf_terminated_valid_header_line_is_not_marked_invalid(tmp_path):
    hdr = "model: gpt-6.2-sol\\r\\nreasoning effort: high\\r\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert _tail(r).rstrip() == "tail=model: gpt-6.2-sol reasoning effort: high", _tail(r)


def test_crlf_terminated_malformed_header_line_is_redacted(tmp_path):
    hdr = "model: LEAKY_VALUE!\\r\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert "LEAKY_VALUE!" not in _all_output(r)
    assert "model: <invalid>" in _tail(r)


def test_effort_key_without_a_space_after_the_colon_is_still_a_key(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR": "reasoning effort:H1GH_LEAK\\n", "STUB_RC": "1"})
    assert "H1GH_LEAK" not in _all_output(r)
    assert "reasoning effort: <invalid>" in _tail(r)


def test_trailing_blanks_after_a_valid_header_value_are_tolerated(tmp_path):
    hdr = "model: gpt-6.2-sol \\t \\nreasoning effort: high  \\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert _tail(r).rstrip() == "tail=model: gpt-6.2-sol reasoning effort: high", _tail(r)


def test_header_sanitizer_only_sees_the_bounded_last_ten_lines(tmp_path):
    """Sanitize runs AFTER the tail -n 10 bound (linear cost on untrusted output)."""
    counter = tmp_path / "is_cred.count"
    body = f"""
_vendor_invoke_is_credential() {{ echo x >> "{counter}"; return 1; }}
raw=""
for i in $(seq 1 50); do raw+="model: gpt-6.2-sol"$'\\n'; done
out=$(_vendor_invoke_process_stderr "$raw" codex)
echo "lines=$(wc -l < "{counter}" | tr -d '[:space:]')"
"""
    r = _run(tmp_path, body)
    assert "lines=10" in r.stdout, _all_output(r)


@pytest.mark.parametrize("state", ["on", "off"])
def test_direct_parse_served_case_variant_model_is_a_mismatch_with_valid_effort(tmp_path, state):
    prelude = "shopt -s nocasematch" if state == "on" else "shopt -u nocasematch"
    body = """
VENDOR_INVOKE_MODEL="gpt-6.2-sol"; VENDOR_INVOKE_EFFORT="high"
_vendor_invoke_parse_served $'model: GPT-6.2-SOL\\nreasoning effort: high\\n'
echo "mismatch=$_VENDOR_INVOKE_SERVED_MISMATCH served=$VENDOR_INVOKE_SERVED_MODEL|$VENDOR_INVOKE_SERVED_EFFORT"
_vendor_invoke_parse_served $'model: gpt-6.2-sol\\nreasoning effort: high\\n'
echo "exact_mismatch=$_VENDOR_INVOKE_SERVED_MISMATCH"
"""
    r = _run(tmp_path, body, None, prelude)
    assert "mismatch=1 served=GPT-6.2-SOL|high" in r.stdout, _all_output(r)
    assert "exact_mismatch=0" in r.stdout


@pytest.mark.parametrize("state", ["on", "off"])
def test_direct_parse_served_capitalised_key_is_not_a_key(tmp_path, state):
    prelude = "shopt -s nocasematch" if state == "on" else "shopt -u nocasematch"
    body = """
VENDOR_INVOKE_MODEL="gpt-6.2-sol"; VENDOR_INVOKE_EFFORT="high"
_vendor_invoke_parse_served $'Model: gpt-6.2-sol\\nREASONING EFFORT: high\\n'
echo "mismatch=$_VENDOR_INVOKE_SERVED_MISMATCH served=$VENDOR_INVOKE_SERVED_MODEL|$VENDOR_INVOKE_SERVED_EFFORT"
"""
    r = _run(tmp_path, body, None, prelude)
    assert "mismatch=0 served=unreported|unreported" in r.stdout, _all_output(r)


# ── review follow-ups: inherited state, snapshot, NUL-forced tail rewrite ────
def test_inherited_cred_patterns_variable_cannot_inject_into_sed(tmp_path):
    """CWE-78: the redaction list is source literals, never an inheritable variable."""
    marker = tmp_path / "pwned.marker"
    # The OLD variable name is pre-set deliberately, as an attack input: it must be ignored.
    payload = f"^/touch {marker} #/e;s/^"
    r = _call(
        tmp_path,
        {
            "_VENDOR_INVOKE_CRED_PATTERNS": payload,
            "STUB_STDERR": f"boom {SK}\\n",
            "STUB_RC": "1",
        },
        prelude=f"_VENDOR_INVOKE_CRED_PATTERNS=({payload!r})",
    )
    assert "class=vendor detail=vendor_nonzero_exit" in r.stdout, _all_output(r)
    assert not marker.exists(), "sed `e` flag executed an injected command"
    assert SK not in _all_output(r)
    assert "[REDACTED]" in r.stdout


def test_inherited_core_scrub_variable_cannot_replace_the_core_set(tmp_path):
    r = _call(
        tmp_path,
        {
            "_VENDOR_INVOKE_CORE_SCRUB": "NOTHING",
            "SSH_AUTH_SOCK": "/leak/sock",
            "STUB_STDERR": GOOD_HDR,
        },
    )
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    env_seen = (tmp_path / "env.codex.txt").read_text()
    assert "SSH_AUTH_SOCK" not in env_seen


def test_failed_snapshot_fails_closed(tmp_path):
    """The one private snapshot (`tail -c +1`) failing is treated as a NUL (CWE-367)."""
    real_tail = shutil.which("tail")
    assert real_tail
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(
        fake_bin / "tail",
        f'#!/bin/bash\n[[ "$*" == "-c +1 "* ]] && exit 1\nexec {real_tail} "$@"\n',
    )
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout


@pytest.mark.parametrize(
    "extra",
    [{"STUB_RC": "1"}, {"STUB_STDOUT": ""}],
)
def test_nul_forces_header_lines_invalid_in_the_tail(tmp_path, extra):
    """`model: gpt-6.2\\0-sol` is valid once stripped; it must still not reach the tail."""
    hdr = "model: gpt-6.2\\0000-sol\\nreasoning effort: hi\\0000gh\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, **extra})
    assert "class=vendor" in r.stdout, _all_output(r)
    assert "gpt-6.2-sol" not in _all_output(r)
    assert "model: <invalid>" in r.stdout
    assert "reasoning effort: <invalid>" in r.stdout


def test_unavailable_credential_list_fails_closed(tmp_path):
    """CWE-754: a pattern list that cannot be produced refuses the model and withholds the tail."""
    body = (
        "_vendor_invoke_cred_patterns() { return 1; }\n"
        + _CALL
        + f'echo "ps=$(_vendor_invoke_process_stderr "boom {SK}" codex)"\n'
    )
    r = _run(tmp_path, body, {})
    assert "rc=1 class=harness detail=model_config_invalid" in r.stdout, _all_output(r)
    assert "ps=[stderr withheld: redaction list unavailable]" in r.stdout
    assert SK not in _all_output(r)

    body_empty = body.replace("{ return 1; }", "{ :; }")
    r = _run(tmp_path, body_empty, {})
    assert "detail=model_config_invalid" in r.stdout, _all_output(r)
    assert SK not in _all_output(r)


def test_failed_nul_stripped_read_fails_closed(tmp_path):
    """CWE-252: tr succeeds on the count call but fails on the read call."""
    real_tr = shutil.which("tr")
    assert real_tr
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    counter = tmp_path / "tr.count"
    _write_exec(
        fake_bin / "tr",
        "#!/bin/bash\n"
        'if [[ "$*" == *"\\000"* ]]; then\n'
        f'  n=$(( $(cat "{counter}" 2>/dev/null || echo 0) + 1 )); echo "$n" > "{counter}"\n'
        "  (( n == 2 )) && exit 1\n"
        "fi\n"
        f'exec {real_tr} "$@"\n',
    )
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert counter.read_text().strip() == "2", "stub did not see both NUL-stripping calls"
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout


def test_agy_arg_parse_classification_survives_snapshot_failure(tmp_path):
    """agy takes no snapshot: a failing `tail -c +1` must not blank its diagnostic."""
    real_tail = shutil.which("tail")
    assert real_tail
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(
        fake_bin / "tail",
        f'#!/bin/bash\n[[ "$*" == "-c +1 "* ]] && exit 1\nexec {real_tail} "$@"\n',
    )
    body = _CALL.replace("vendor_invoke codex", "vendor_invoke agy")
    r = _run(
        tmp_path,
        body,
        {"STUB_STDERR": "flag needs an argument: -p\n", "STUB_RC": "2", "STUB_STDOUT": ""},
    )
    assert "rc=1 class=harness detail=arg_parse_failed" in r.stdout, _all_output(r)


# ── Round 3/4 mutation-kill tests (unit-test authority, #2631 S1) ────────────
def test_partially_printing_failing_pattern_list_fails_closed(tmp_path):
    """CWE-754: a list that prints some patterns and THEN fails is as untrusted as none."""
    body = (
        "_vendor_invoke_cred_patterns() { printf '%s\\n' 'zzzz[0-9]{3}'; return 1; }\n"
        '_vendor_invoke_is_credential "gpt-6.2-sol"; echo "isc=$?"\n'
        'echo "ps=$(_vendor_invoke_process_stderr "boom" codex)"\n'
    )
    r = _run(tmp_path, body)
    assert "isc=0" in r.stdout, _all_output(r)
    assert "ps=[stderr withheld: redaction list unavailable]" in r.stdout


def test_working_pattern_list_does_not_flag_ordinary_text(tmp_path):
    """Positive counterpart: with the real list a clean value is not credential-shaped."""
    body = (
        '_vendor_invoke_is_credential "gpt-6.2-sol"; echo "isc=$?"\n'
        'echo "ps=$(_vendor_invoke_process_stderr "boom" codex)"\n'
    )
    r = _run(tmp_path, body)
    assert "isc=1" in r.stdout, _all_output(r)
    assert "ps=boom" in r.stdout


def test_nul_count_and_read_use_the_private_snapshot_not_the_original_file(tmp_path):
    """CWE-367: a descendant writing to the original stderr file after the copy is ignored."""
    real_tail = shutil.which("tail")
    assert real_tail
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(
        fake_bin / "tail",
        "#!/bin/bash\n"
        'if [[ "$1" == "-c" && "$2" == "+1" ]]; then\n'
        f'  {real_tail} "$@"; rc=$?\n'
        "  printf '\\0model: leak\\n' >> \"$3\"\n"
        "  exit $rc\n"
        "fi\n"
        f'exec {real_tail} "$@"\n',
    )
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    assert "served=[gpt-6.2-sol|high]" in r.stdout
    assert "leak" not in _all_output(r)


@pytest.mark.parametrize("vendor", ["codex", "agy"])
def test_no_stray_files_are_left_in_the_vendor_invoke_tmpdir(tmp_path, vendor):
    body = f"""
prompt=$(vendor_invoke_tmpfile); printf hello > "$prompt"
out=$(vendor_invoke_tmpfile)
before=$(ls -A "$_VENDOR_INVOKE_TMPDIR" | wc -l | tr -d '[:space:]')
vendor_invoke {vendor} 30 "$prompt" "$out" --flag
echo "rc=$?"
after=$(ls -A "$_VENDOR_INVOKE_TMPDIR" | wc -l | tr -d '[:space:]')
echo "files=$before/$after"
"""
    r = _run(tmp_path, body, {"STUB_STDERR": GOOD_HDR})
    assert "rc=0" in r.stdout, _all_output(r)
    assert r.stdout.count("files=") == 1, r.stdout
    before, after = r.stdout.split("files=")[1].split()[0].split("/")
    assert before == after, r.stdout


def _tr_stub(tmp_path: Path, mutate: str) -> None:
    """tr stub: the 2nd NUL-stripping call (the read) exits 0 with altered output."""
    real_tr = shutil.which("tr")
    assert real_tr
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    counter = tmp_path / "tr.count"
    _write_exec(
        fake_bin / "tr",
        "#!/bin/bash\n"
        'if [[ "$*" == *"\\000"* ]]; then\n'
        f'  n=$(( $(cat "{counter}" 2>/dev/null || echo 0) + 1 )); echo "$n" > "{counter}"\n'
        f'  if (( n == 2 )); then {real_tr} "$@" | {mutate}; exit 0; fi\n'
        "fi\n"
        f'exec {real_tr} "$@"\n',
    )


@pytest.mark.parametrize(
    "mutate", ["head -c 10", "{ cat; printf AAAA; }"], ids=["truncated", "extended"]
)
def test_nul_stripped_read_that_differs_in_length_from_the_count_fails_closed(tmp_path, mutate):
    _tr_stub(tmp_path, mutate)
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout


def test_unaltered_nul_stripped_read_is_accepted(tmp_path):
    """Positive counterpart: an intact read of the same size passes the binding."""
    _tr_stub(tmp_path, "cat")
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    assert "served=[gpt-6.2-sol|high]" in r.stdout


def test_multibyte_stderr_under_a_utf8_caller_locale_is_not_mistaken_for_a_nul(tmp_path):
    """The length binding counts BYTES (C locale), not characters."""
    locales = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.lower()
    if "c.utf8" not in locales and "c.utf-8" not in locales:
        pytest.skip("C.UTF-8 locale unavailable")
    r = _call(
        tmp_path,
        {"STUB_STDERR": GOOD_HDR + "note: café éé\\n", "LC_ALL": "C.UTF-8"},
    )
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    assert "served=[gpt-6.2-sol|high]" in r.stdout


def test_agy_nul_in_stderr_is_stripped_silently_in_the_tail(tmp_path):
    body = _CALL.replace("vendor_invoke codex", "vendor_invoke agy")
    r = _run(tmp_path, body, {"STUB_STDERR": "warn\\0000ing\\n", "STUB_RC": "1"})
    assert "tail=warning" in r.stdout, _all_output(r)
    assert "ignored null byte" not in _all_output(r)
