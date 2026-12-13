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
_VENDOR_INVOKE_STDERR_CAP=65536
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


def test_sgr_wrapped_valid_line_is_kept_but_stripped_of_escapes(tmp_path):
    hdr = "\\0033[1mmodel: gpt-6.2-sol\\0033[0m\\n"
    r = _call(tmp_path, {"STUB_STDERR": hdr, "STUB_RC": "1"})
    assert _tail(r) == "tail=model: gpt-6.2-sol", repr(_tail(r))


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
    """The one private snapshot (`head -c N FILE`) failing is treated as a NUL (CWE-367)."""
    real_head = shutil.which("head")
    assert real_head
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(
        fake_bin / "head",
        f'#!/bin/bash\n[[ "$1" == "-c" && $# -eq 3 ]] && exit 1\nexec {real_head} "$@"\n',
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
    """agy takes no snapshot: a failing snapshot `head -c` must not blank its diagnostic."""
    real_head = shutil.which("head")
    assert real_head
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(
        fake_bin / "head",
        f'#!/bin/bash\n[[ "$1" == "-c" && $# -eq 3 ]] && exit 1\nexec {real_head} "$@"\n',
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
    real_head = shutil.which("head")
    assert real_head
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(
        fake_bin / "head",
        "#!/bin/bash\n"
        'if [[ "$1" == "-c" && $# -eq 3 ]]; then\n'
        f'  {real_head} "$@"; rc=$?\n'
        "  printf '\\0model: leak\\n' >> \"$3\"\n"
        "  exit $rc\n"
        "fi\n"
        f'exec {real_head} "$@"\n',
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


# ── Round 6 (ruling C): items 9 (SGR-split credentials) and 10 (stderr byte cap) ──
# Test value; _CALL overrides the production 16 MiB cap to this after `source` (temp budget).
CAP = 65536
SPLIT_SK = "sk-abcdefghij\\033[0mklmnopqrstuvwxyz0123"  # SK split by an SGR escape  # pragma: allowlist secret


def test_sgr_split_credential_in_a_reroute_target_is_invalid_and_absent(tmp_path):
    r = _call(
        tmp_path,
        {"STUB_STDERR": GOOD_HDR + f"model rerouted: gpt-6.2-sol -> {SPLIT_SK}\\n", "STUB_RC": "1"},
    )
    assert "model rerouted: <invalid>" in _tail(r), _all_output(r)
    assert "abcdefghij" not in _all_output(r)
    assert "klmnopqrstuvwxyz0123" not in _all_output(r)


def test_sgr_split_credential_in_a_reroute_source_is_redacted(tmp_path):
    r = _call(
        tmp_path,
        {"STUB_STDERR": GOOD_HDR + f"model rerouted: {SPLIT_SK} -> gpt-6.2-sol\\n", "STUB_RC": "1"},
    )
    assert "[REDACTED]" in _tail(r), _all_output(r)
    assert "klmnopqrstuvwxyz0123" not in _all_output(r)


def test_sgr_split_credential_on_an_ordinary_line_is_redacted(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR": f"boom {SPLIT_SK}\\n", "STUB_RC": "1"})
    assert "[REDACTED]" in _tail(r), _all_output(r)
    assert "klmnopqrstuvwxyz0123" not in _all_output(r)


def test_esc_bytes_on_a_valid_key_line_do_not_reach_the_tail(tmp_path):
    r = _call(
        tmp_path,
        {
            "STUB_STDERR": "model: gpt-6.2-sol\\033[0m\\nreasoning effort: \\033[1mhigh\\n",
            "STUB_RC": "1",
        },
    )
    assert "model: gpt-6.2-sol reasoning effort: high" in _tail(r), _all_output(r)
    assert "\x1b" not in _all_output(r)


def test_valid_reroute_line_is_kept_and_invalid_one_is_not(tmp_path):
    ok = _call(
        tmp_path, {"STUB_STDERR": GOOD_HDR + "model rerouted: gpt-a -> gpt-b\\n", "STUB_RC": "1"}
    )
    assert "model rerouted: gpt-a -> gpt-b" in _tail(ok), _all_output(ok)
    bad = _call(
        tmp_path,
        {"STUB_STDERR": GOOD_HDR + "model rerouted: gpt-a -> bad target!\\n", "STUB_RC": "1"},
    )
    assert "model rerouted: <invalid>" in _tail(bad), _all_output(bad)
    assert "bad target" not in _all_output(bad)


def test_overlong_reroute_line_is_invalid(tmp_path):
    r = _call(
        tmp_path, {"STUB_STDERR": "model rerouted: a -> " + "g" * 600 + "\\n", "STUB_RC": "1"}
    )
    assert "model rerouted: <invalid>" in _tail(r), _all_output(r)


def test_nul_forces_every_reroute_target_invalid(tmp_path):
    r = _call(
        tmp_path,
        {"STUB_STDERR": "model rerouted: gpt-a -> gpt-6.2\\0000-sol\\n", "STUB_RC": "1"},
    )
    assert "model rerouted: <invalid>" in _tail(r), _all_output(r)
    assert "gpt-6.2-sol" not in _all_output(r)


def _stderr_file(tmp_path: Path, size: int) -> str:
    """GOOD_HDR then newline-terminated filler, exactly `size` bytes, no NUL / ESC."""
    hdr = "--------\nmodel: gpt-6.2-sol\nreasoning effort: high\n--------\n"
    f = tmp_path / "big_stderr.txt"
    f.write_bytes((hdr + "x" * (size - len(hdr) - 1) + "\n").encode())
    assert f.stat().st_size == size
    return str(f)


def test_stderr_exactly_at_the_cap_is_accepted(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP)})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    assert "served=[gpt-6.2-sol|high]" in r.stdout


def test_stderr_over_the_cap_fails_closed_with_a_distinct_marker(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP + 1)})
    assert "rc=1 class=vendor detail=stderr_overflow" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
    assert "stderr_overflow" in _tail(r)


def test_overflow_is_marked_on_nonzero_exit_paths_too(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP + 5), "STUB_RC": "3"})
    assert "rc=1 class=vendor detail=vendor_nonzero_exit" in r.stdout, _all_output(r)
    assert _tail(r) == (
        "tail=vendor_invoke: codex stderr withheld (stderr_overflow, #2631); "
        "rc=3 class=vendor/vendor_nonzero_exit"
    )


def test_on_disk_stderr_never_exceeds_the_cap_plus_one(tmp_path):
    real_head = shutil.which("head")
    assert real_head
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    seen = tmp_path / "snap_size.txt"
    _write_exec(
        fake_bin / "head",
        "#!/bin/bash\n"
        'if [[ "$1" == "-c" && $# -eq 3 ]]; then\n'
        f'  stat -c %s "$3" > "{seen}"\n'
        "fi\n"
        f'exec {real_head} "$@"\n',
    )
    r = _call(tmp_path, {"STUB_STDERR_FILE": _stderr_file(tmp_path, 3 * CAP)})
    assert "detail=stderr_overflow" in r.stdout, _all_output(r)
    assert int(seen.read_text()) == CAP + 1


@pytest.mark.parametrize(
    "extra, expect",
    [
        (
            {"STUB_RC": "2", "STUB_STDOUT": "", "STUB_STDERR": "flag needs an argument: -p\\n"},
            "rc=1 class=harness detail=arg_parse_failed",
        ),
        ({"STUB_RC": "124"}, "rc=1 class=vendor detail=timeout"),
        ({"STUB_RC": "5"}, "rc=1 class=vendor detail=vendor_nonzero_exit"),
    ],
)
def test_vendor_exit_status_survives_the_capture_pipe(tmp_path, extra, expect):
    r = _call(tmp_path, extra)
    assert expect in r.stdout, _all_output(r)
    rc = _run(tmp_path, _CALL.replace('echo "rc=$rc', 'echo "vrc=$VENDOR_INVOKE_RC rc=$rc'), extra)
    assert f"vrc={extra['STUB_RC']} " in rc.stdout, _all_output(rc)


def test_agy_stderr_is_not_capped_or_marked(tmp_path):
    body = _CALL.replace("vendor_invoke codex", "vendor_invoke agy")
    r = _run(tmp_path, body, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP + 10)})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)


_LINGERING_STUB = """#!/bin/bash
cat > /dev/null
printf '%b' "--------\\\\nmodel: gpt-6.2-sol\\\\nreasoning effort: high\\\\n--------\\\\n" >&2
sleep 30 &
echo $! > "$STUB_DIR/lingering.pid"
printf ok
exit 0
"""


def test_a_descendant_holding_stderr_open_cannot_stall_vendor_invoke(tmp_path):
    """Ruling C: the wait on the stderr reader is bounded (~2 s), not on the descendant."""
    import os
    import signal
    import time

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _LINGERING_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'source "{_VENDOR_INVOKE_SH}"\n{_CALL}\n')
    start = time.monotonic()
    try:
        r = subprocess.run(
            ["bash", str(snippet)],
            capture_output=True,
            text=True,
            timeout=20,
            cwd=str(tmp_path),
            env=_env(tmp_path, fake_bin, {}),
        )
        took = time.monotonic() - start
    finally:
        pid_file = tmp_path / "lingering.pid"
        if pid_file.exists():
            try:
                os.kill(int(pid_file.read_text()), signal.SIGKILL)
            except (ProcessLookupError, ValueError):
                pass
    # r7: the reader killed at the deadline means the capture is incomplete (fails closed).
    assert "rc=1 class=vendor detail=stderr_incomplete" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
    # Lower bound: 20 polls of a >= 0.1 s sleep can never take less than 2 s, however fast the
    # machine, so it cannot flake; it kills a poll count cut short or a poll that does not
    # sleep. Upper bound: 3x the nominal ~2.1 s, far below the 30 s descendant.
    assert 1.8 <= took < 6, took


_SURVIVOR_STUB = """#!/bin/bash
cat > /dev/null
printf '%b' "--------\\\\nmodel: gpt-6.2-sol\\\\nreasoning effort: high\\\\n--------\\\\n" >&2
(
    n=0
    while [[ ! -e "$STUB_DIR/go" && $n -lt 600 ]]; do sleep 0.1; n=$((n + 1)); done
    echo x >&2 && touch "$STUB_DIR/survived"
) &
echo $! > "$STUB_DIR/lingering.pid"
printf ok
exit 0
"""


def test_a_timed_out_stderr_reader_and_its_children_are_killed_not_left_holding_the_pipe(tmp_path):
    """Kills 'drop the children kill': the reader subshell's `head` child (still waiting for
    the cap while a descendant holds the pipe) must die too. The descendant writes to stderr
    only AFTER vendor_invoke returned (a marker file, no fixed sleep, so no timing race): if a
    reader is still alive the write succeeds and `survived` appears; if every reader process
    was killed the write hits a broken pipe (SIGPIPE) and the descendant dies first."""
    import os
    import signal
    import time

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _SURVIVOR_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'source "{_VENDOR_INVOKE_SH}"\n{_CALL}\ntouch "{tmp_path}/go"\n')
    pid_file = tmp_path / "lingering.pid"
    pid = None
    try:
        r = subprocess.run(
            ["bash", str(snippet)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(tmp_path),
            env=_env(tmp_path, fake_bin, {}),
        )
        assert "detail=stderr_incomplete" in r.stdout, _all_output(r)
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
            except (FileNotFoundError, ProcessLookupError):
                break
            if state in ("Z", "X") or (tmp_path / "survived").exists():
                break
            time.sleep(0.1)
    finally:
        if pid is not None:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    assert not (tmp_path / "survived").exists(), "a stderr reader process outlived vendor_invoke"


def test_clean_exit_does_not_wait_for_the_reader_poll_bound(tmp_path):
    import time

    # A wait on the reader poll bound would cost >= 2.0 s (20 polls of >= 0.1 s). Best of three
    # runs against a 1.9 s ceiling: a loaded machine can slow one run, not all three, and any
    # unconditional wait can never fall under the ceiling.
    best = None
    for i in range(3):
        sub = tmp_path / f"run{i}"
        sub.mkdir()
        start = time.monotonic()
        r = _call(sub, {"STUB_STDERR": GOOD_HDR})
        took = time.monotonic() - start
        assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
        best = took if best is None else min(best, took)
    assert best < 1.9, best


def test_overflow_detail_is_not_double_prefixed(tmp_path):
    """Kills 'prefix applied on the stderr_overflow detail too'."""
    r = _call(tmp_path, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP + 1)})
    assert "detail=stderr_overflow" in r.stdout, _all_output(r)
    assert not _tail(r).startswith("tail=[stderr_overflow]"), _tail(r)
    assert _tail(r).count("stderr_overflow") == 1, _tail(r)


def test_stderr_at_the_cap_gets_no_overflow_prefix_on_a_nonzero_exit(tmp_path):
    """Kills 'prefix on non-overflow paths': at exactly the cap the marker must be absent."""
    r = _call(tmp_path, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP), "STUB_RC": "3"})
    assert "detail=vendor_nonzero_exit" in r.stdout, _all_output(r)
    assert "stderr_overflow" not in _all_output(r)


@pytest.mark.parametrize("total, valid", [(512, True), (513, False)])
def test_sanitiser_reroute_line_bound_is_512_bytes_inclusive(tmp_path, total, valid):
    """Kills the -le -> -lt mutant of the shared reroute-target helper (via the sanitiser)."""
    head, tail_ = "model rerouted: ", " -> gpt-b"
    line = head + "a" * (total - len(head) - len(tail_)) + tail_
    assert len(line) == total
    body = f'_vendor_invoke_sanitize_header_lines "{line}"'
    r = _run(tmp_path, body)
    expect = line if valid else "model rerouted: <invalid>"
    assert r.stdout.strip() == expect, _all_output(r)


def test_sanitiser_reroute_target_is_trimmed_before_validation(tmp_path):
    """Kills dropping the trailing-blank trim: a valid target followed by blanks stays valid."""
    body = "_vendor_invoke_sanitize_header_lines $'model rerouted: a -> gpt-b \\t '"
    r = _run(tmp_path, body)
    assert r.stdout.strip() == "model rerouted: a -> gpt-b", _all_output(r)


def test_a_callers_own_background_job_survives_the_reader_reap(tmp_path):
    """The reap kills only the reader it launched, never the caller's earlier `$!` job."""
    import os
    import signal

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _LINGERING_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(
        f'source "{_VENDOR_INVOKE_SH}"\n'
        'sleep 60 >/dev/null 2>&1 &\ncaller=$!\necho "$caller" > "$STUB_DIR/caller.pid"\n'
        f"{_CALL}\n"
        'kill -0 "$caller" 2>/dev/null && echo callerjob=alive || echo callerjob=dead\n'
    )
    try:
        r = subprocess.run(
            ["bash", str(snippet)],
            capture_output=True,
            text=True,
            timeout=20,
            cwd=str(tmp_path),
            env=_env(tmp_path, fake_bin, {}),
        )
    finally:
        for name in ("lingering.pid", "caller.pid"):
            f = tmp_path / name
            if f.exists():
                try:
                    os.kill(int(f.read_text()), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass
    assert "detail=stderr_incomplete" in r.stdout, _all_output(r)
    assert "callerjob=alive" in r.stdout, _all_output(r)


# ── r7 (ruling B): incomplete stderr capture fails closed; item 18 ───────────
_LATE_STUB = """#!/bin/bash
cat > /dev/null
printf '%b' "--------\\nmodel: gpt-6.2-sol\\nreasoning effort: high\\n--------\\n" >&2
( sleep 1.5; echo "model rerouted: gpt-6.2-sol -> gpt-evil" >&2 ) &
echo $! > "$STUB_DIR/lingering.pid"
printf ok
exit 0
"""

_SHORT_REAP = "_VENDOR_INVOKE_STDERR_REAP_POLLS=3\n"


def _kill_lingering(tmp_path: Path) -> None:
    import os
    import signal

    f = tmp_path / "lingering.pid"
    if f.exists():
        try:
            os.kill(int(f.read_text()), signal.SIGKILL)
        except (ProcessLookupError, ValueError):
            pass


def test_late_reroute_past_the_reap_deadline_is_stderr_incomplete_never_ok(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _LATE_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'source "{_VENDOR_INVOKE_SH}"\n{_SHORT_REAP}{_CALL}\n')
    try:
        r = subprocess.run(
            ["bash", str(snippet)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(tmp_path),
            env=_env(tmp_path, fake_bin, {}),
        )
    finally:
        _kill_lingering(tmp_path)
    assert "rc=1 class=vendor detail=stderr_incomplete" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
    assert "class=ok" not in r.stdout


def _failing_capture_head(tmp_path: Path) -> None:
    """A head shim whose stdin-reading (capture) form fails its write, like ENOSPC."""
    real_head = shutil.which("head")
    assert real_head
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(
        fake_bin / "head",
        "#!/bin/bash\n"
        'if [[ "$1" == "-c" && $# -eq 2 ]]; then\n'
        f'  exec {real_head} "$@" > /dev/full\n'
        "fi\n"
        f'exec {real_head} "$@"\n',
    )


def test_capture_write_failure_is_stderr_incomplete(tmp_path):
    _failing_capture_head(tmp_path)
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "rc=1 class=vendor detail=stderr_incomplete" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout


def test_normal_call_is_ok_and_leaves_no_marker_or_temp_files(tmp_path):
    body = """
prompt=$(vendor_invoke_tmpfile); printf hello > "$prompt"
out=$(vendor_invoke_tmpfile)
before=$(ls -A "$_VENDOR_INVOKE_TMPDIR" | wc -l | tr -d '[:space:]')
vendor_invoke codex 30 "$prompt" "$out" --flag
echo "rc=$? class=$VENDOR_INVOKE_CLASS detail=$VENDOR_INVOKE_DETAIL"
after=$(ls -A "$_VENDOR_INVOKE_TMPDIR" | wc -l | tr -d '[:space:]')
echo "files=$before/$after"
"""
    r = _run(tmp_path, body, {"STUB_STDERR": GOOD_HDR})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    before, after = r.stdout.split("files=")[1].split()[0].split("/")
    assert before == after, r.stdout


def test_incomplete_capture_leaves_no_marker_or_temp_files(tmp_path):
    _failing_capture_head(tmp_path)
    body = """
prompt=$(vendor_invoke_tmpfile); printf hello > "$prompt"
out=$(vendor_invoke_tmpfile)
before=$(ls -A "$_VENDOR_INVOKE_TMPDIR" | wc -l | tr -d '[:space:]')
vendor_invoke codex 30 "$prompt" "$out" --flag
echo "detail=$VENDOR_INVOKE_DETAIL"
after=$(ls -A "$_VENDOR_INVOKE_TMPDIR" | wc -l | tr -d '[:space:]')
echo "files=$before/$after"
"""
    r = _run(tmp_path, body, {"STUB_STDERR": GOOD_HDR})
    assert "detail=stderr_incomplete" in r.stdout, _all_output(r)
    before, after = r.stdout.split("files=")[1].split()[0].split("/")
    assert before == after, r.stdout


def test_overflow_reports_overflow_not_incomplete(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP + 1)})
    assert "detail=stderr_overflow" in r.stdout, _all_output(r)
    assert "stderr_incomplete" not in _all_output(r)


def test_nonzero_rc_with_incomplete_stderr_keeps_rc_detail_and_prefix(tmp_path):
    _failing_capture_head(tmp_path)
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR, "STUB_RC": "3"})
    assert "rc=1 class=vendor detail=vendor_nonzero_exit" in r.stdout, _all_output(r)
    assert _tail(r) == (
        "tail=vendor_invoke: codex stderr withheld (stderr_incomplete, #2631); "
        "rc=3 class=vendor/vendor_nonzero_exit"
    ), _tail(r)


def test_complete_capture_gets_no_incomplete_prefix(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR, "STUB_RC": "3"})
    assert "stderr_incomplete" not in _all_output(r)


def test_reroute_target_is_not_exported_to_children_and_global_is_unchanged(tmp_path):
    seen = tmp_path / "seen.txt"
    body = f"""
export _VENDOR_INVOKE_RR_TARGET=callerval
VENDOR_INVOKE_MODEL=gpt-6.2-sol; VENDOR_INVOKE_EFFORT=high
set -T
trap 'env | grep "^_VENDOR_INVOKE_RR_TARGET=" >> "{seen}"' DEBUG
_vendor_invoke_parse_served $'model rerouted: a -> gpt-rawtarget\\n'
_vendor_invoke_sanitize_header_lines $'model rerouted: a -> gpt-rawtarget2' > /dev/null
trap - DEBUG
echo "global=$_VENDOR_INVOKE_RR_TARGET"
env | grep -c "^_VENDOR_INVOKE_RR_TARGET=callerval$"
"""
    r = _run(tmp_path, body)
    assert "global=callerval" in r.stdout, _all_output(r)
    text = seen.read_text() if seen.exists() else ""
    assert "rawtarget" not in text, text
    assert "callerval" in text  # the trap did fire in the caller's scope


def _failing_marker_mktemp(tmp_path: Path) -> Path:
    """A mktemp shim that fails the 5th `vi.XXXXXX` request, the capture-complete MARKER.

    The six requests of a codex call are, in order: prompt, out, credential-scrub listing,
    stderr_file, MARKER, snapshot. Every request, and the codex launch, is appended to the
    returned log so the test can prove the failed request was the one made immediately
    before the vendor launch (the marker) and not some other file.
    """
    real = shutil.which("mktemp")
    assert real
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    log = tmp_path / "mktemp.log"
    _write_exec(
        fake_bin / "mktemp",
        "#!/bin/bash\n"
        'if [[ "${!#}" == *vi.XXXXXX ]]; then\n'
        f'  echo req >> "{log}"\n'
        f'  if [[ "$(wc -l < "{log}")" -eq 5 ]]; then echo FAILED >> "{log}"; exit 1; fi\n'
        "fi\n"
        f'exec {real} "$@"\n',
    )
    _write_exec(fake_bin / "codex.real", _SCRIPTABLE_STUB)
    _write_exec(
        fake_bin / "codex",
        f'#!/bin/bash\necho LAUNCH >> "{log}"\nexec "$(dirname "$0")/codex.real" "$@"\n',
    )
    return log


def test_marker_mktemp_failure_is_stderr_incomplete_never_ok(tmp_path):
    log = _failing_marker_mktemp(tmp_path)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'source "{_VENDOR_INVOKE_SH}"\n{_CALL}\n')
    r = subprocess.run(
        ["bash", str(snippet)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=_env(tmp_path, tmp_path / "bin", {"STUB_STDERR": GOOD_HDR}),
    )
    # The 5th request is the one made right before the launch: the marker (a reorder of
    # the mktemp calls fails here instead of silently retargeting the failure).
    assert log.read_text().split() == [
        "req",
        "req",
        "req",
        "req",
        "req",
        "FAILED",
        "LAUNCH",
        "req",
    ], log.read_text()
    assert "rc=1 class=vendor detail=stderr_incomplete" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
    assert "class=ok" not in r.stdout


def test_incomplete_detail_is_not_double_prefixed(tmp_path):
    """Kills 'prefix applied on the stderr_incomplete detail too'."""
    _failing_capture_head(tmp_path)
    r = _call(tmp_path, {"STUB_STDERR": GOOD_HDR})
    assert "detail=stderr_incomplete" in r.stdout, _all_output(r)
    assert "[stderr_incomplete]" not in _tail(r), _tail(r)
    assert _tail(r).count("stderr_incomplete") == 1, _tail(r)


_OVERFLOW_LINGER_STUB = """#!/bin/bash
cat > /dev/null
yes a | head -c %d >&2
( sleep 1.5 ) &
echo $! > "$STUB_DIR/lingering.pid"
printf ok
exit 0
""" % (
    CAP + 1
)


def test_overflow_with_a_killed_reader_reports_overflow_not_incomplete(tmp_path):
    """Both flags set: stderr_overflow keeps precedence over stderr_incomplete."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _OVERFLOW_LINGER_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(f'source "{_VENDOR_INVOKE_SH}"\n{_SHORT_REAP}{_CALL}\n')
    try:
        r = subprocess.run(
            ["bash", str(snippet)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(tmp_path),
            env=_env(tmp_path, fake_bin, {}),
        )
    finally:
        _kill_lingering(tmp_path)
    assert "rc=1 class=vendor detail=stderr_overflow" in r.stdout, _all_output(r)
    assert "stderr_incomplete" not in _all_output(r)


# ── Round 8 (ruling A): 16 MiB production cap, agy lows ──────────────────────
def test_production_stderr_cap_is_16_mib_and_named_in_the_overflow_message(tmp_path):
    body = (
        'echo "cap=$_VENDOR_INVOKE_STDERR_CAP"\n'
        "_VENDOR_INVOKE_STDERR_CAP=8\n"
        'prompt=$(vendor_invoke_tmpfile); printf hello > "$prompt"\n'
        "out=$(vendor_invoke_tmpfile)\n"
        'vendor_invoke codex 30 "$prompt" "$out" --flag\n'
        'echo "tail=$VENDOR_INVOKE_STDERR"\n'
    )
    r = _run(tmp_path, body, {"STUB_STDERR": GOOD_HDR})
    assert "cap=16777216" in r.stdout, _all_output(r)
    assert "more than 8 bytes" in r.stdout, _all_output(r)
    src = _VENDOR_INVOKE_SH.read_text()
    assert "_VENDOR_INVOKE_STDERR_CAP=16777216" in src


def test_reader_pid_capture_tolerates_an_unset_bang_under_set_u():
    # `$!` cannot be made unset deterministically on bash >= 4.4, so pin the source text.
    src = _VENDOR_INVOKE_SH.read_text()
    assert 'rd="${!:-}"' in src
    assert "rd=$!" not in src


_PARSE_SPY = (
    '_vendor_invoke_parse_served() { touch "%s/parse_called"; '
    '_vendor_invoke_parse_served_impl "$@"; }\n'
)


def test_untrusted_stderr_skips_parse_served_and_is_invalid(tmp_path):
    prelude_spy = _PARSE_SPY % tmp_path
    hdr = "--------\\nmodel: gpt-6.2-sol\\nreasoning effort: high\\n--------\\n\\0000"
    body = prelude_spy + _CALL
    r = _run(tmp_path, body, {"STUB_STDERR": hdr})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
    assert not (tmp_path / "parse_called").exists()


def test_overflow_stderr_skips_parse_served_and_is_invalid(tmp_path):
    body = _PARSE_SPY % tmp_path + _CALL
    r = _run(tmp_path, body, {"STUB_STDERR_FILE": _stderr_file(tmp_path, CAP + 1)})
    assert "rc=1 class=vendor detail=stderr_overflow" in r.stdout, _all_output(r)
    assert "served=[<invalid>|<invalid>]" in r.stdout
    assert not (tmp_path / "parse_called").exists()


def test_trusted_stderr_still_calls_parse_served_and_is_ok(tmp_path):
    body = _PARSE_SPY % tmp_path + _CALL
    r = _run(tmp_path, body, {"STUB_STDERR": GOOD_HDR})
    assert "rc=0 class=ok detail=ok" in r.stdout, _all_output(r)
    assert "served=[gpt-6.2-sol|high]" in r.stdout
    assert (tmp_path / "parse_called").exists()


# ── ruling B round: items 24 (withhold), 19 (control bytes), 25 (IFS-safe reap) ──────────────
MARK = "eyJNQVJLRVI"  # fake JWT claims, cut before its second `.` so redaction cannot match it


def _jwt_straddling_file(tmp_path: Path, total: int) -> str:
    """50-byte lines of filler, then a truncated JWT starting just inside the cap boundary."""
    jwt = f"eyJhbGciOiJIUzI1NiJ9.{MARK}" + "A" * 80  # no second `.`
    pad = ("x" * 49 + "\n") * ((CAP - 60) // 50)
    body = pad + jwt + "\n" + ("y" * 49 + "\n") * ((total - len(pad) - len(jwt)) // 50)
    f = tmp_path / "jwt_stderr.txt"
    f.write_bytes(body.encode())
    assert f.stat().st_size > CAP
    return str(f)


@pytest.mark.parametrize(
    "rc, detail",
    [
        ("0", "stderr_overflow"),
        ("1", "vendor_nonzero_exit"),
        ("124", "timeout"),
    ],
)
def test_overflow_withholds_all_vendor_text_on_every_exit_path(tmp_path, rc, detail):
    """Kills 'prefix the truncated tail': a JWT cut at the cap must never reach the tail."""
    r = _call(
        tmp_path, {"STUB_STDERR_FILE": _jwt_straddling_file(tmp_path, CAP + 4096), "STUB_RC": rc}
    )
    assert f"class=vendor detail={detail}" in r.stdout, _all_output(r)
    assert MARK not in _all_output(r)
    assert "stderr_overflow" in _tail(r)
    if rc != "0":
        assert f"rc={rc} class=vendor/{detail}" in _tail(r)
        assert "withheld" in _tail(r)


_HOLDER_STUB = """#!/bin/bash
cat > /dev/null
printf '%b' "boom eyJhbGciOiJIUzI1NiJ9.eyJNQVJLRVI\\\\n" >&2
sleep 30 &
echo $! > "$STUB_DIR/lingering.pid"
printf ok
exit "${STUB_RC:-0}"
"""


@pytest.mark.parametrize(
    "rc, detail",
    [
        ("0", "stderr_incomplete"),
        ("1", "vendor_nonzero_exit"),
        ("124", "timeout"),
    ],
)
def test_incomplete_withholds_all_vendor_text_on_every_exit_path(tmp_path, rc, detail):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _HOLDER_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(
        f'source "{_VENDOR_INVOKE_SH}"\n_VENDOR_INVOKE_STDERR_REAP_POLLS=3\n{_CALL}\n'
    )
    try:
        r = subprocess.run(
            ["bash", str(snippet)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(tmp_path),
            env=_env(tmp_path, fake_bin, {"STUB_RC": rc}),
        )
    finally:
        _kill_lingering(tmp_path)
    assert f"class=vendor detail={detail}" in r.stdout, _all_output(r)
    assert MARK not in _all_output(r)
    assert "stderr_incomplete" in _tail(r)
    if rc != "0":
        assert f"rc={rc} class=vendor/{detail}" in _tail(r)
        assert "withheld" in _tail(r)


def test_overflow_arg_parse_and_model_rejected_classification_is_kept_but_text_withheld(tmp_path):
    big = tmp_path / "ap.txt"
    big.write_text("flag needs an argument: -p\n" + ("z" * 49 + "\n") * ((CAP // 50) + 4))
    r = _call(tmp_path, {"STUB_STDERR_FILE": str(big), "STUB_RC": "2", "STUB_STDOUT": ""})
    assert "detail=arg_parse_failed" in r.stdout, _all_output(r)
    assert "flag needs an argument" not in _tail(r)
    assert "rc=2 class=harness/arg_parse_failed" in _tail(r)
    big.write_text(
        "ERROR: model is not supported SECRETWORD\n" + ("z" * 49 + "\n") * ((CAP // 50) + 4)
    )
    r = _call(tmp_path, {"STUB_STDERR_FILE": str(big), "STUB_RC": "1"})
    assert "detail=model_rejected" in r.stdout, _all_output(r)
    assert "SECRETWORD" not in _all_output(r)


_CTRL_STDERR = (
    "a\\007bel b\\033bare c\\033]0;title\\007osc d\\033[2Jcsi e\\177del f\\010bs g\\001soh "
    "h\\\\033[31mliteral i\\\\x1bhex"
)


def test_control_bytes_in_vendor_stderr_are_encoded_visibly(tmp_path):
    """Kills the missing encode step: no control byte (incl. ESC, BEL, DEL) reaches the tail."""
    for vendor in ("codex", "agy"):
        body = _CALL.replace("vendor_invoke codex", f"vendor_invoke {vendor}")
        r = _run(tmp_path, body, {"STUB_STDERR": _CTRL_STDERR, "STUB_RC": "1"})
        tail = _tail(r).encode()
        assert all(b >= 0x20 and b != 0x7F for b in tail), tail
        # Literal backslash text is untouched (it is inert; the sinks no longer interpret it).
        assert b"\\033[31mliteral" in tail
        assert b"a?bel b?bare" in tail


def test_redaction_still_applies_to_clean_tokens_with_the_encoder(tmp_path):
    r = _call(tmp_path, {"STUB_STDERR": f"boom {SK} \\033[2J {AKIA}\\n", "STUB_RC": "1"})
    assert SK not in _all_output(r) and AKIA not in _all_output(r)
    assert "[REDACTED]" in _tail(r)


_SINK_FILES = ["scripts/review_self.sh", "scripts/capture_session.sh"]


@pytest.mark.parametrize("script", _SINK_FILES)
def test_terminal_sink_helpers_do_not_interpret_backslash_escapes_in_the_message(tmp_path, script):
    """Kills `echo -e`: a literal \\033[31m argument must print verbatim, not become an ESC."""
    import re

    root = Path(__file__).resolve().parents[2]
    text = (root / script).read_text().splitlines()
    wanted = re.compile(r"^(GREEN=|RED=|ok\(\)|info\(\)|warn\(\)|err\(\))")
    lines = [ln for ln in text if wanted.match(ln)]
    for helper in ("ok()", "info()", "warn()"):
        assert any(ln.startswith(helper) for ln in lines), (script, helper)
    snip = tmp_path / "sink.sh"
    snip.write_text(
        "\n".join(lines)
        + "\nok '\\033[31m'\ninfo '\\033[31m'\nwarn '\\033[31m'\n"
        + "if declare -F err >/dev/null; then err '\\033[31m'; fi\n"
    )
    r = subprocess.run(["bash", str(snip)], capture_output=True, timeout=20)
    out = r.stdout
    n_calls = out.count(b"\n")
    assert out.count(b"\\033[31m") == n_calls, out
    # Only the helper's own colour + reset escapes remain: 2 ESC bytes per printed line.
    assert out.count(b"\x1b") == 2 * n_calls, out


def test_reap_signals_the_reader_children_under_a_digit_caller_ifs(tmp_path):
    """Kills the IFS-dependent `for cp in $cpid`. The reader runs head then cat sequentially, so it
    never has two children; a digit-valued caller IFS instead makes the old unquoted split yield
    no words for the lone child pid, so `head` was never signalled (same fixture and detection as
    the plain children-kill test)."""
    import os
    import signal
    import time

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _SURVIVOR_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(
        f'source "{_VENDOR_INVOKE_SH}"\nIFS=0123456789\n{_CALL}\nIFS=$\' \\t\\n\'\ntouch "{tmp_path}/go"\n'
    )
    pid = None
    try:
        r = subprocess.run(
            ["bash", str(snippet)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(tmp_path),
            env=_env(tmp_path, fake_bin, {}),
        )
        assert "detail=stderr_incomplete" in r.stdout, _all_output(r)
        pid = int((tmp_path / "lingering.pid").read_text())
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
            except (FileNotFoundError, ProcessLookupError):
                break
            if state in ("Z", "X") or (tmp_path / "survived").exists():
                break
            time.sleep(0.1)
    finally:
        if pid is not None:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    assert not (tmp_path / "survived").exists(), "a stderr reader process outlived vendor_invoke"
