"""#2616 gap-closing tests (PROPOSED — to be placed at
tests/oversight/test_vendor_invoke_codex_pin_gaps.py by the coder).

Closes the review gaps (advisory in authority mode, advisory in the agy-unavailable
fallback path, aggregate verdict unchanged by the advisory) and kills the mutants that
survived tests/oversight/test_vendor_invoke_codex_pin.py:

  M07  model_rejected without the rc != 0 guard
  M08  model_rejected without the codex-vendor guard
  M17  model_mismatch checked before empty_output
  M18  served model: last match wins
  M19  served effort: last match wins
  M20  served model: `^` anchor dropped
  M21  served effort: `^` anchor dropped
  M22  served value: CR strip dropped
  M25  served effort not charset-validated
  M35  model_mismatch not echoed to stderr
  R01  fallback-path advisory call dropped
  R03  fallback-path model-file argument dropped
  R09  advisory: empty/missing-record skip dropped
  R10  advisory: backtick strip dropped

Helpers are imported from the sibling test modules (no copies).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.automation.test_overseer_second_review import _BINS, AGY_APPROVE, CODEX_APPROVE, Shell
from tests.oversight.test_vendor_invoke_codex_pin import (
    _REPO_ROOT,
    _SCRIPT,
    _VENDOR_INVOKE_SH,
    _advisory,
    _call,
    _env,
    _write_exec,
)
from tests.tmp_hygiene import child_env

# ── vendor_invoke: a fully scriptable codex/agy stub ─────────────────────────
#   STUB_STDERR  printf %b text written to stderr (so \n and \r are real)
#   STUB_STDERR_FILE  file whose bytes are copied to stderr verbatim (large inputs)
#   STUB_STDOUT  stdout (default a valid review; set to "" for empty output)
#   STUB_RC      exit status (default 0)
_SCRIPTABLE_STUB = """#!/bin/bash
echo "$@" > "$STUB_DIR/argv.$(basename "$0").txt"
cat > /dev/null
env > "$STUB_DIR/env.$(basename "$0").txt"
[[ -n "${STUB_STDERR:-}" ]] && printf '%b' "$STUB_STDERR" >&2
[[ -n "${STUB_STDERR_FILE:-}" ]] && cat "$STUB_STDERR_FILE" >&2
printf '%s' "${STUB_STDOUT-ok}"
exit "${STUB_RC:-0}"
"""

_HDR = "--------\\nmodel: gpt-6.2-sol\\nreasoning effort: high\\n--------\\n"


def _call_scriptable(tmp_path: Path, extra: dict[str, str], vendor: str = "codex"):
    """Same snippet as the pin tests' `_call`, but with the scriptable stub on PATH."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    _write_exec(fake_bin / "codex", _SCRIPTABLE_STUB)
    _write_exec(fake_bin / "agy", _SCRIPTABLE_STUB)
    snippet = tmp_path / "snippet.sh"
    snippet.write_text(
        f'source "{_VENDOR_INVOKE_SH}"\n'
        'prompt=$(vendor_invoke_tmpfile); printf hello > "$prompt"\n'
        "out=$(vendor_invoke_tmpfile)\n"
        f'vendor_invoke {vendor} 30 "$prompt" "$out" --flag\n'
        "rc=$?\n"
        'echo "rc=$rc class=$VENDOR_INVOKE_CLASS detail=$VENDOR_INVOKE_DETAIL" >&2\n'
        'echo "served=[$VENDOR_INVOKE_SERVED_MODEL|$VENDOR_INVOKE_SERVED_EFFORT]" >&2\n'
    )
    return subprocess.run(
        ["bash", str(snippet)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=_env(tmp_path, fake_bin, extra),
    )


# kills M18 (model) and M19 (effort): the FIRST header line of each kind wins.
@pytest.mark.parametrize(
    "stderr, served",
    [
        ("model: gpt-6.2-sol\\nmodel: gpt-other\\nreasoning effort: high\\n", "gpt-6.2-sol|high"),
        (
            "reasoning effort: high\\nreasoning effort: low\\nmodel: gpt-6.2-sol\\n",
            "gpt-6.2-sol|high",
        ),
    ],
)
def test_first_header_line_wins_over_later_repeats(tmp_path, stderr, served):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr


# kills M20 / M21: only a line that STARTS with the key is a header line.
def test_indented_or_prefixed_lookalike_lines_are_not_header_lines(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {"STUB_STDERR": "note: previous model: gpt-evil\\nnote: reasoning effort: low\\n"},
    )
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[unreported|unreported]" in r.stderr


# kills M22: a CRLF session header is still parsed.
def test_crlf_session_header_is_parsed(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {"STUB_STDERR": "model: gpt-6.2-sol\\r\\nreasoning effort: high\\r\\n"},
    )
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


# kills M25 (the model twin is test_malformed_served_value_is_a_mismatch): a reported
# but charset-failing effort fails closed; the raw value is never echoed.
def test_malformed_served_effort_is_a_mismatch(tmp_path):
    r = _call(tmp_path, {"STUB_SERVED_EFFORT": "HIGH!"})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|<invalid>]" in r.stderr
    assert "HIGH!" not in r.stderr


# #2616 F1: "unreported" is a legal reported VALUE, not only the missing-marker, so a
# reported "unreported" that differs from the pin is a mismatch.
@pytest.mark.parametrize(
    "stderr, served",
    [
        ("model: unreported\\nreasoning effort: high\\n", "unreported|high"),
        ("model: gpt-6.2-sol\\nreasoning effort: unreported\\n", "gpt-6.2-sol|unreported"),
    ],
)
def test_reported_literal_unreported_is_a_mismatch(tmp_path, stderr, served):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr


# #2616 F1: comparison is against the requested value, so a literal match is fine.
def test_reported_literal_unreported_matching_the_request_is_ok(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {
            "STUB_STDERR": "model: unreported\\nreasoning effort: high\\n",
            "HOS_CODEX_MODEL": "unreported",
        },
    )
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[unreported|high]" in r.stderr


# #2616 F1: reported-but-unparseable values fail closed; the raw (possibly
# credential-shaped) text appears in neither the stderr record nor the served globals.
@pytest.mark.parametrize(
    "stderr, served, raw",
    [
        ("model: gpt-5 (fallback)\\nreasoning effort: high\\n", "<invalid>|high", "fallback"),
        ("model: " + "a" * 129 + "\\nreasoning effort: high\\n", "<invalid>|high", "a" * 129),
        ("model: gpt-6.2-sol\\nreasoning effort: High\\n", "gpt-6.2-sol|<invalid>", "High"),
        ("model: gpt-6.2-sol\\nreasoning effort: hi gh\\n", "gpt-6.2-sol|<invalid>", "hi gh"),
        ("model:  \\nreasoning effort: high\\n", "<invalid>|high", None),
    ],
)
def test_reported_but_invalid_value_is_a_mismatch_without_echoing_it(tmp_path, stderr, served, raw):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr
    if raw:
        assert raw not in r.stderr


# #2616 r5 (codex CWE-20): the header KEY is detected apart from its value, so an
# explicitly empty field is reported-and-invalid, never absent.
@pytest.mark.parametrize(
    "stderr, served",
    [
        ("model:\\nreasoning effort: high\\n", "<invalid>|high"),
        ("model: \\nreasoning effort: high\\n", "<invalid>|high"),
        ("model:\\t\\nreasoning effort: high\\n", "<invalid>|high"),
        ("model: gpt-6.2-sol\\nreasoning effort:\\n", "gpt-6.2-sol|<invalid>"),
        ("model: gpt-6.2-sol\\nreasoning effort: \\n", "gpt-6.2-sol|<invalid>"),
    ],
)
def test_empty_header_field_is_a_mismatch(tmp_path, stderr, served):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr


# #2616 r6 (human ruling): `model:x` (no blank after the colon) is a REPORTED value, so a
# mismatch fails closed. Keys that merely resemble the key stay unreported.
@pytest.mark.parametrize(
    "stderr, served",
    [
        ("model:gpt-6.2-sol\\nreasoning effort:high\\n", "gpt-6.2-sol|high"),
        ("model:gpt-6.2-sol\\nreasoning effort: high\\n", "gpt-6.2-sol|high"),
    ],
)
def test_key_without_a_separating_blank_matching_the_pin_is_ok(tmp_path, stderr, served):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr


@pytest.mark.parametrize(
    "stderr, served",
    [
        ("model:other-model\\nreasoning effort: high\\n", "other-model|high"),
        ("model: gpt-6.2-sol\\nreasoning effort:low\\n", "gpt-6.2-sol|low"),
        ("model:x y\\nreasoning effort: high\\n", "<invalid>|high"),
    ],
)
def test_key_without_a_separating_blank_is_a_reported_mismatch(tmp_path, stderr, served):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr


@pytest.mark.parametrize(
    "stderr",
    [
        "models: x\\nmodel : x\\n",
        " model: x\\n reasoning effort: low\\n",
        "Model: x\\nReasoning effort: low\\n",
    ],
)
def test_lookalike_keys_are_not_a_header_field(tmp_path, stderr):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[unreported|unreported]" in r.stderr


# #2616 F1: an absent header stays accepted as "unreported" (ruled acceptable residual).
def test_absent_header_stays_accepted_as_unreported(tmp_path):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": "nothing to see\\n"})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[unreported|unreported]" in r.stderr


# kills M07: codex echoes review text on stderr; a reviewed finding that mentions the
# phrase must not turn a successful run into a rejection.
@pytest.mark.parametrize("phrase", ["model is not supported", "model_not_found"])
def test_rejection_phrase_on_a_zero_exit_run_is_not_a_rejection(tmp_path, phrase):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": f"{_HDR}reviewing: the {phrase} path\\n"})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


# kills M08: the model_rejected detail is codex-only.
def test_rejection_phrase_from_agy_is_a_plain_nonzero_exit(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {"STUB_STDERR": "the model is not supported\\n", "STUB_RC": "1"},
        vendor="agy",
    )
    assert "rc=1 class=vendor detail=vendor_nonzero_exit" in r.stderr, r.stderr


# kills M17: no output is empty_output even when the header also disagrees.
def test_empty_output_outranks_a_model_mismatch(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {"STUB_STDERR": "model: gpt-other\\nreasoning effort: high\\n", "STUB_STDOUT": ""},
    )
    assert "rc=1 class=vendor detail=empty_output" in r.stderr, r.stderr


# kills M35: the mismatch is reported on stderr, both sides named (a raw line, not the tail= echo).
def test_model_mismatch_is_echoed_with_both_sides(tmp_path):
    r = _call(tmp_path, {"STUB_SERVED_MODEL": "gpt-other"})
    assert re.search(
        r"(?m)^vendor_invoke: codex served model=gpt-other effort=high "
        r"but gpt-6.2-sol/high was requested \(model_mismatch, #2616\)$",
        r.stderr,
    ), r.stderr


# ── append_codex_model_advisory in isolation (kills R09, R10) ────────────────
def _advisory_fn_source() -> str:
    text = _SCRIPT.read_text()
    m = re.search(r"(?ms)^append_codex_model_advisory\(\) \{\n.*?^\}\n", text)
    assert m, "append_codex_model_advisory() not found"
    return m.group(0)


def _run_advisory(tmp_path: Path, record: Path) -> str:
    outfile = tmp_path / "report.md"
    outfile.write_text("HEADER\n")
    snippet = tmp_path / "adv.sh"
    snippet.write_text(
        f'OUTFILE="{outfile}"\n{_advisory_fn_source()}\nappend_codex_model_advisory "{record}"\n'
    )
    r = subprocess.run(
        ["bash", str(snippet)],
        capture_output=True,
        text=True,
        timeout=30,
        env=child_env({"PATH": "/usr/bin:/bin"}),
    )
    assert r.returncode == 0, r.stderr
    return outfile.read_text()


def test_advisory_is_skipped_for_an_empty_record(tmp_path):
    record = tmp_path / "rec.json"
    record.write_text("")
    assert _run_advisory(tmp_path, record) == "HEADER\n"


def test_advisory_is_skipped_for_a_missing_record(tmp_path):
    assert _run_advisory(tmp_path, tmp_path / "does-not-exist.json") == "HEADER\n"


def test_advisory_strips_backticks_so_the_plain_fence_cannot_be_closed(tmp_path):
    record = tmp_path / "rec.json"
    record.write_text('{"served_model": "x```\\n## injected"}\n')
    out = _run_advisory(tmp_path, record)
    body = out.split("## [ADVISORY] Codex model (#2616)\n```\n", 1)[1]
    assert body.count("`") == 3  # exactly the closing fence
    assert body.startswith('{"served_model": "x')


# ── run_second_review.sh: fallback path (agy unavailable) ────────────────────
_REVIEW_STUB = """#!/bin/bash
cat > /dev/null
if [[ -n "${STUB_SERVED_MODEL:-}" ]]; then
    printf 'model: %s\\nreasoning effort: high\\n' "$STUB_SERVED_MODEL" >&2
else
    printf 'model: gpt-6.2-sol\\nreasoning effort: high\\n' >&2
fi
printf '%s' '{"reviewer":"codex","findings":[],"verdict":"approve","summary":"ok"}'
"""


def _fallback_review(tmp_path: Path, extra: dict[str, str] | None = None) -> str:
    """HIGH tier, score 0.9, agy NOT on PATH (only a minimal tool set + a codex stub)."""
    (tmp_path / "target.py").write_text("def f():\n    return 1\n")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    for name in _BINS:
        real = shutil.which(name)
        if real is None:
            pytest.skip(f"{name} not available")
        if not (fake_bin / name).exists():
            (fake_bin / name).symlink_to(real)
    _write_exec(fake_bin / "codex", _REVIEW_STUB)
    env = _env(tmp_path, fake_bin, extra)
    env["PATH"] = str(fake_bin)  # no real agy anywhere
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
        env=env,
    )
    matches = sorted((tmp_path / ".claudetmp" / "second-review").glob("step3-*.md"))
    assert matches, f"stdout={r.stdout}\nstderr={r.stderr}"
    text = matches[-1].read_text()
    assert "fallback: agy unavailable" in text, text  # we really took the fallback branch
    return text


def _header_verdict(text: str) -> dict[str, str]:
    out = {}
    for line in text.split("\n"):
        if line.startswith("## "):
            break
        m = re.match(r"^([a-z_]+): (.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


# kills R01 (advisory call dropped) and R03 (model file never handed to the fallback call)
def test_fallback_path_records_requested_and_served_model(tmp_path):
    text = _fallback_review(tmp_path)
    assert _advisory(text) == {
        "vendor": "codex",
        "requested_model": "gpt-6.2-sol",
        "requested_effort": "high",
        "served_model": "gpt-6.2-sol",
        "served_effort": "high",
    }
    assert text.count("## [ADVISORY] Codex model (#2616)") == 1  # one codex run, one record


def test_fallback_path_failed_codex_run_still_fails_closed_and_records_the_model(tmp_path):
    text = _fallback_review(tmp_path, {"STUB_SERVED_MODEL": "gpt-other"})
    payload = _advisory(text)
    assert payload["served_model"] == "gpt-other"
    assert payload["requested_model"] == "gpt-6.2-sol"
    assert "model_mismatch" in text
    assert _header_verdict(text)["verdict"] != "approve"


# ── aggregate verdict is unchanged by the advisory (reserve path, real run) ──
def _strip_advisory(text: str) -> str:
    stripped = re.sub(
        r"## \[ADVISORY\] Codex model \(#2616\)\n```\n.*?\n```\n\n?", "", text, flags=re.S
    )
    assert stripped != text
    return stripped


def _reaggregate(tmp_path: Path, text: str) -> dict[str, str]:
    copy = tmp_path / "stripped.md"
    copy.write_text(text)
    r = subprocess.run(
        [
            "python3",
            str(_REPO_ROOT / "scripts" / "oversight" / "second_review_logic.py"),
            "aggregate",
            "--file",
            str(copy),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=child_env({"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path)}),
    )
    assert r.returncode == 0, r.stderr
    return _header_verdict(copy.read_text())


@pytest.mark.parametrize(
    "extra",
    [
        {"STUB_SERVED_MODEL": "gpt-other"},  # model_mismatch
        {
            "STUB_REJECT": "ERROR: The 'x' model is not supported when using Codex."
        },  # model_rejected
    ],
)
def test_failing_codex_run_verdict_is_identical_with_and_without_the_advisory(tmp_path, extra):
    from tests.oversight.test_vendor_invoke_codex_pin import _review

    text = _review(tmp_path, extra)
    assert _advisory(text)["requested_model"] == "gpt-6.2-sol"
    with_advisory = _header_verdict(text)
    assert with_advisory["verdict"] != "approve"  # fail-closed: no independent judgment
    keys = ("verdict", "highest_severity", "unresolved_findings")
    without = _reaggregate(tmp_path, _strip_advisory(text))
    assert {k: with_advisory[k] for k in keys} == {k: without[k] for k in keys}


def test_advisory_never_adds_a_finding_to_a_passing_run(tmp_path):
    from tests.oversight.test_vendor_invoke_codex_pin import _review

    text = _review(tmp_path)
    header = _header_verdict(text)
    assert header["unresolved_findings"] == "0"
    assert header["verdict"] == "approve"


# ── authority mode (--authority): the advisory is recorded there too ─────────
_AUTH_CODEX_STUB = """#!/bin/sh
cat > /dev/null
printf 'model: %s\\nreasoning effort: high\\n' "${STUB_SERVED_MODEL:-gpt-6.2-sol}" >&2
printf '%s' '__PAYLOAD__'
"""


def _authority_sh(tmp_path: Path) -> Shell:
    sh = Shell(tmp_path)
    sh.vendor("agy", AGY_APPROVE)
    body = _AUTH_CODEX_STUB.replace("__PAYLOAD__", json.dumps(CODEX_APPROVE))
    _write_exec(sh.bin / "codex", body)
    return sh


def test_authority_mode_records_requested_and_served_model(tmp_path):
    sh = _authority_sh(tmp_path)
    proc = sh.run(sh.auth_cmd(tier="HIGH"))
    assert proc.returncode == 0, proc.stderr
    text = sh.report()
    assert _advisory(text) == {
        "vendor": "codex",
        "requested_model": "gpt-6.2-sol",
        "requested_effort": "high",
        "served_model": "gpt-6.2-sol",
        "served_effort": "high",
    }
    header = _header_verdict(text)
    assert header["mode"] == "authority"
    assert header["verdict"] == "approve"
    assert header["unresolved_findings"] == "0"


def test_authority_mode_mismatch_fails_closed_and_the_advisory_does_not_change_the_verdict(
    tmp_path,
):
    sh = _authority_sh(tmp_path)
    sh.run(sh.auth_cmd(tier="HIGH"), STUB_SERVED_MODEL="gpt-other")
    text = sh.report()
    assert _advisory(text)["served_model"] == "gpt-other"
    assert "model_mismatch" in text
    with_advisory = _header_verdict(text)
    assert with_advisory["verdict"] != "approve"
    keys = ("verdict", "highest_severity", "unresolved_findings")
    without = _reaggregate(tmp_path, _strip_advisory(text))
    assert {k: with_advisory[k] for k in keys} == {k: without[k] for k in keys}


# ── r2: header-scoped parsing, ERROR:-anchored rejection, detail summaries ───
def test_prompt_echo_after_the_second_separator_is_ignored(tmp_path):
    stderr = _HDR + "model: gpt-evil\\nreasoning effort: low\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


def test_header_lines_after_the_second_separator_are_not_candidates(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {"STUB_STDERR": "--------\\nmodel: gpt-6.2-sol\\n--------\\nreasoning effort: high\\n"},
    )
    assert "served=[gpt-6.2-sol|unreported]" in r.stderr, r.stderr


def test_trailing_blanks_are_trimmed_from_served_values(tmp_path):
    r = _call_scriptable(
        tmp_path, {"STUB_STDERR": "model: gpt-6.2-sol \\t\\nreasoning effort: high  \\n"}
    )
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


def test_error_anchored_rejection_is_model_rejected(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {
            "STUB_STDERR": "noise\\nERROR: The 'x' model is not supported when using Codex.\\n",
            "STUB_RC": "1",
        },
    )
    assert "rc=1 class=vendor detail=model_rejected" in r.stderr, r.stderr


def test_echoed_rejection_phrase_without_error_prefix_is_a_plain_nonzero_exit(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {
            "STUB_STDERR": "reviewing: the model is not supported path\\nmodel_not_found\\n",
            "STUB_RC": "1",
        },
    )
    assert "rc=1 class=vendor detail=vendor_nonzero_exit" in r.stderr, r.stderr


@pytest.mark.parametrize(
    "extra, needle",
    [
        ({"HOS_CODEX_MODEL": "bad model"}, "HOS_CODEX_MODEL and HOS_CODEX_EFFORT"),
        (
            {"STUB_REJECT": "ERROR: The 'x' model is not supported when using Codex."},
            "Never re-run on another model",
        ),
        ({"STUB_SERVED_MODEL": "gpt-other"}, "the review is not trusted"),
    ],
)
def test_detail_specific_summaries(tmp_path, extra, needle):
    from tests.oversight.test_vendor_invoke_codex_pin import _review

    text = _review(tmp_path, extra)
    assert needle in text, text


# r3 residual gaps. With the ERROR:-anchored rejection check, the earlier M07/M08 tests no
# longer reach the rc/vendor guards, and nothing pinned the same-line bound:
#   M07  model_rejected without the `rc != 0` guard
#   M08  model_rejected without the codex-vendor guard
#   N04c `[^\n]*` loosened to `.*`
# Mutant N10 (removing the `[[ -n "$m" && -n "$e" ]] && break` early exit in
# _vendor_invoke_parse_served) is equivalent: the -z first-match guards already prevent
# overwrite, so the early exit changes no observable result.
_ERR_LINE = "ERROR: The 'x' model is not supported when using Codex."


def test_error_line_on_a_zero_exit_run_is_not_a_rejection(tmp_path):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": f"{_HDR}{_ERR_LINE}\\n"})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


def test_error_line_from_agy_is_a_plain_nonzero_exit(tmp_path):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": f"{_ERR_LINE}\\n", "STUB_RC": "1"}, vendor="agy")
    assert "rc=1 class=vendor detail=vendor_nonzero_exit" in r.stderr, r.stderr


def test_rejection_phrase_on_a_later_line_than_error_is_a_plain_nonzero_exit(tmp_path):
    r = _call_scriptable(
        tmp_path,
        {
            "STUB_STDERR": "ERROR: something unrelated failed\\nthe model is not supported\\n",
            "STUB_RC": "1",
        },
    )
    assert "rc=1 class=vendor detail=vendor_nonzero_exit" in r.stderr, r.stderr


# kills G08: the key is `reasoning effort:` with exactly ONE blank between the words.
@pytest.mark.parametrize(
    "stderr",
    [
        "model: gpt-6.2-sol\\nreasoningeffort: low\\n",
        "model: gpt-6.2-sol\\nreasoning  effort: low\\n",
    ],
)
def test_effort_key_with_missing_or_extra_inner_blank_is_not_a_header_field(tmp_path, stderr):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|unreported]" in r.stderr


# kills G12/G13: ALL leading blanks (several spaces, tabs) are stripped, not just one.
@pytest.mark.parametrize(
    "stderr",
    [
        "model:   gpt-6.2-sol\\nreasoning effort:   high\\n",
        "model:\\t\\tgpt-6.2-sol\\nreasoning effort:\\t\\thigh\\n",
        "model: \\t gpt-6.2-sol\\nreasoning effort: \\t high\\n",
    ],
)
def test_multiple_leading_blanks_are_stripped_from_served_values(tmp_path, stderr):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


# kills G11: only blank/tab are stripped; a leading vertical tab / form feed is part of
# the value, fails the charset check and is reported-and-invalid.
@pytest.mark.parametrize(
    "stderr, served",
    [
        ("model:\\vgpt-6.2-sol\\nreasoning effort: high\\n", "<invalid>|high"),
        ("model: gpt-6.2-sol\\nreasoning effort:\\fhigh\\n", "gpt-6.2-sol|<invalid>"),
    ],
)
def test_leading_non_blank_whitespace_is_not_stripped(tmp_path, stderr, served):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr


# r7 (security M1, CWE-20): under a UTF-8 locale `.` skips an invalid multibyte byte, so
# `model:\xff` would not match the key regex and be read as absent. LC_ALL=C is pinned in
# the parser, so every byte matches and the invalid value reaches validation.
@pytest.mark.parametrize(
    "stderr, served",
    [
        ("model:\\xff\\nreasoning effort: high\\n", "<invalid>|high"),
        ("model: \\xffabc\\nreasoning effort: high\\n", "<invalid>|high"),
        ("model: gpt-6.2-sol\\nreasoning effort:\\xff\\n", "gpt-6.2-sol|<invalid>"),
        ("model: gpt-6.2-sol\\nreasoning effort: \\xffabc\\n", "gpt-6.2-sol|<invalid>"),
    ],
)
@pytest.mark.parametrize("loc", ["C.UTF-8", "en_US.UTF-8"])
def test_invalid_multibyte_header_value_is_invalid_under_a_utf8_locale(
    tmp_path, stderr, served, loc
):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr, "LC_ALL": loc})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert f"served=[{served}]" in r.stderr


# ── r8: mid-turn `model rerouted:` notices and ANSI-coloured header labels ───
_ESC = "\\x1b"
_PROMPT_ECHO = "user\\nplease review this\\n"


def test_reroute_after_the_header_is_a_model_mismatch(tmp_path):
    stderr = _HDR + _PROMPT_ECHO + "model rerouted: gpt-6.2-sol -> other-model\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=1 class=vendor detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


@pytest.mark.parametrize("raw", ["bad model", "evil;rm", "x$(id)", "to->"])
def test_reroute_with_an_invalid_target_is_invalid_and_never_echoed(tmp_path, raw):
    stderr = _HDR + _PROMPT_ECHO + f"model rerouted: gpt-6.2-sol -> {raw}\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr
    assert raw not in r.stderr and raw not in r.stdout


def test_reroute_without_an_arrow_is_invalid_mismatch(tmp_path):
    r = _call_scriptable(tmp_path, {"STUB_STDERR": _HDR + "model rerouted: something odd\\n"})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


def test_reroute_to_the_pin_itself_still_fails_closed(tmp_path):
    r = _call_scriptable(
        tmp_path, {"STUB_STDERR": _HDR + "model rerouted: other -> gpt-6.2-sol\\n"}
    )
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


def test_reroute_before_the_second_separator_is_detected(tmp_path):
    stderr = (
        "--------\\nmodel: gpt-6.2-sol\\nmodel rerouted: gpt-6.2-sol -> other-model\\n"
        "reasoning effort: high\\n--------\\n"
    )
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


def test_reroute_phrase_not_at_line_start_is_not_a_reroute(tmp_path):
    stderr = _HDR + "note: model rerouted: a -> b\\n  model rerouted: a -> b\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


def test_coloured_reroute_line_is_a_mismatch(tmp_path):
    stderr = _HDR + f"{_ESC}[33mmodel rerouted: a -> {_ESC}[1mother-model{_ESC}[0m\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


def test_coloured_off_pin_model_label_is_a_mismatch(tmp_path):
    stderr = f"{_ESC}[1mmodel:{_ESC}[0m other\\nreasoning effort: high\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other|high]" in r.stderr


def test_coloured_off_pin_effort_label_is_a_mismatch(tmp_path):
    stderr = f"model: gpt-6.2-sol\\n{_ESC}[2;32mreasoning effort:{_ESC}[0m low\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|low]" in r.stderr


def test_coloured_on_pin_labels_and_values_are_ok(tmp_path):
    stderr = (
        f"--------\\n{_ESC}[1mmodel:{_ESC}[0m {_ESC}[36mgpt-6.2-sol{_ESC}[0m\\n"
        f"{_ESC}[1mreasoning effort:{_ESC}[0m {_ESC}[36mhigh{_ESC}[0m\\n--------\\n"
    )
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


# ── r8 unit-test round 7: mutant-killing additions for the reroute / SGR parse ──
def test_reroute_target_is_the_text_after_the_last_arrow(tmp_path):
    stderr = _HDR + "model rerouted: a -> b -> other-model\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


def test_reroute_target_trailing_blanks_are_trimmed(tmp_path):
    stderr = _HDR + "model rerouted: a -> other-model \\t\\r\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


def test_reroute_target_leading_blanks_are_trimmed(tmp_path):
    stderr = _HDR + "model rerouted: a ->  \\t other-model\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


def test_first_reroute_notice_wins_over_a_later_one(tmp_path):
    stderr = (
        _HDR + _PROMPT_ECHO + "model rerouted: a -> first-model\\n"
        "model rerouted: first-model -> second-model\\n"
    )
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[first-model|high]" in r.stderr


def test_invalid_second_reroute_does_not_mask_a_valid_first_one(tmp_path):
    stderr = _HDR + "model rerouted: a -> first-model\\nmodel rerouted: b -> bad model\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[first-model|high]" in r.stderr


def test_reroute_key_requires_the_colon(tmp_path):
    stderr = _HDR + "model rerouted a -> b\\nmodel reroutedx: a -> b\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


def test_bare_sgr_reset_without_parameters_is_stripped(tmp_path):
    stderr = f"{_ESC}[mmodel: other\\nreasoning effort: high\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other|high]" in r.stderr


def test_many_sgr_escapes_on_one_line_are_all_stripped(tmp_path):
    stderr = (
        f"{_ESC}[1m{_ESC}[31m{_ESC}[0mmodel:{_ESC}[0m {_ESC}[1m{_ESC}[36mother{_ESC}[0m\\n"
        "reasoning effort: high\\n"
    )
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other|high]" in r.stderr


def test_sgr_escape_followed_by_a_carriage_return_is_stripped(tmp_path):
    stderr = f"model: other{_ESC}[0m\\r\\nreasoning effort: high\\r\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other|high]" in r.stderr


def test_non_sgr_escape_in_a_value_is_invalid_not_accepted(tmp_path):
    stderr = f"model: gpt-6.2-sol{_ESC}[K\\nreasoning effort: high\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


def test_non_sgr_escape_before_a_reroute_key_is_not_a_reroute(tmp_path):
    stderr = _HDR + f"{_ESC}[Kmodel rerouted: a -> b\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


def test_carriage_return_hidden_behind_a_trailing_sgr_escape_is_not_normalised(tmp_path):
    # CR is stripped only from the raw line end, before SGR stripping: a CR that sits
    # before a trailing escape stays in the value, which is then invalid (fail closed).
    stderr = f"model: gpt-6.2-sol\\r{_ESC}[0m\\nreasoning effort: high\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


# ── r9: the SGR strip is bounded (CWE-407); the echoed prompt is untrusted ───
def _call_stderr_file(tmp_path: Path, stderr: str):
    """Large stderr cannot ride an env var (128 KiB cap): the stub cats a file instead."""
    f = tmp_path / "stderr.bin"
    f.write_bytes(stderr.encode())
    start = time.monotonic()
    r = _call_scriptable(tmp_path, {"STUB_STDERR_FILE": str(f)})
    return r, time.monotonic() - start


_SGR_HEAVY = "\x1b[1m" * 50_000


def test_sgr_heavy_post_header_prompt_line_is_skipped_fast(tmp_path):
    r, took = _call_stderr_file(tmp_path, _HDR.replace("\\n", "\n") + _SGR_HEAVY + "\n")
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert took < 5, took


def test_sgr_heavy_post_header_rerouted_line_fails_closed_fast(tmp_path):
    line = _SGR_HEAVY + "model rerouted: gpt-6.2-sol -> x\n"
    r, took = _call_stderr_file(tmp_path, _HDR.replace("\\n", "\n") + line)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr
    assert took < 5, took


def test_header_line_with_escapes_beyond_the_cap_is_a_mismatch(tmp_path):
    stderr = "model: gpt-6.2-sol\n" + "\x1b[1m" * 40 + "reasoning effort: high\n"
    r, _ = _call_stderr_file(tmp_path, stderr)
    assert "detail=model_mismatch" in r.stderr, r.stderr


def test_header_line_with_escapes_at_the_cap_is_still_read(tmp_path):
    stderr = "model: gpt-6.2-sol\n" + "\x1b[1m" * 32 + "reasoning effort: high\n"
    r, _ = _call_stderr_file(tmp_path, stderr)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


def test_post_header_rerouted_not_at_line_start_is_not_a_reroute(tmp_path):
    line = "see: model rerouted: a -> b\n"
    r, _ = _call_stderr_file(tmp_path, _HDR.replace("\\n", "\n") + line)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


# ── r9 unit-test round 8: cap boundary, cap branches, CR glob, per-line reset ───
_E = "\x1b[1m"


def _hdr_nl() -> str:
    return _HDR.replace("\\n", "\n")


def test_header_line_with_one_escape_past_the_cap_is_a_mismatch(tmp_path):
    stderr = "model: gpt-6.2-sol\n" + _E * 33 + "reasoning effort: high\n"
    r, _ = _call_stderr_file(tmp_path, stderr)
    assert "detail=model_mismatch" in r.stderr, r.stderr


def test_capped_header_line_sets_the_flag_without_reading_or_echoing_the_field(tmp_path):
    # The header path (not the reroute path) handled it: served model is not <invalid>
    # and the over-capped `model:` line is not read as a value at all.
    stderr = "model: gpt-6.2-sol" + _E * 33 + "\nreasoning effort: high\n"
    r, _ = _call_stderr_file(tmp_path, stderr)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[unreported|high]" in r.stderr


def test_capped_header_line_does_not_set_a_reroute(tmp_path):
    stderr = "model: gpt-6.2-sol\nreasoning effort: high\n" + _E * 33 + "plain\n"
    r, _ = _call_stderr_file(tmp_path, stderr)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


def test_sgr_escape_budget_is_per_line_not_cumulative(tmp_path):
    filler = (_E + "filler\n") * 40
    stderr = filler + f"{_E}model: gpt-6.2-sol\x1b[0m\n"
    stderr += "reasoning effort: high\n"
    r, _ = _call_stderr_file(tmp_path, stderr)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


def test_post_header_rerouted_line_at_the_cap_is_still_parsed(tmp_path):
    line = "model rerouted: a -> other-model" + _E * 32 + "\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


def test_post_header_rerouted_line_one_escape_past_the_cap_is_a_reroute_with_invalid(tmp_path):
    # Mismatch and <invalid> come from the post-header cap branch (the header branch
    # would leave the served model as the pin).
    line = "model rerouted: a -> other-model" + _E * 33 + "\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


def test_capped_post_header_rerouted_line_does_not_overwrite_an_earlier_reroute(tmp_path):
    lines = "model rerouted: a -> first-model\n" + "model rerouted: b -> c" + _E * 33 + "\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + lines)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[first-model|high]" in r.stderr


def test_post_header_line_without_rerouted_is_never_parsed_as_a_header_field(tmp_path):
    stderr = _hdr_nl() + "model: other\nreasoning effort: low\n" + _E * 40 + "x\n"
    r, _ = _call_stderr_file(tmp_path, stderr)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert "served=[gpt-6.2-sol|high]" in r.stderr


def test_esc_heavy_stderr_without_separators_stays_fast_and_fails_closed(tmp_path):
    stderr = _SGR_HEAVY + "\nmodel: gpt-6.2-sol\nreasoning effort: high\n"
    r, took = _call_stderr_file(tmp_path, stderr)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert took < 5, took


def test_only_one_trailing_carriage_return_is_stripped(tmp_path):
    r = _call_scriptable(
        tmp_path, {"STUB_STDERR": "model: gpt-6.2-sol\\r\\r\\nreasoning effort: high\\n"}
    )
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


def test_interior_carriage_return_is_not_stripped(tmp_path):
    r = _call_scriptable(
        tmp_path, {"STUB_STDERR": "model: gpt-6.2-\\rsol\\nreasoning effort: high\\n"}
    )
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


def test_post_header_reroute_with_an_escape_between_word_and_colon_is_a_reroute(tmp_path):
    # Skip glob is `*rerouted*` (not `*rerouted:*`): the strip must run first.
    line = f"model rerouted{_E}: a -> other-model\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other-model|high]" in r.stderr


def test_post_header_capped_line_naming_model_but_not_rerouted_is_skipped(tmp_path):
    line = "model " + _E * 40 + "x\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


def test_post_header_capped_line_naming_reroute_but_not_rerouted_is_skipped(tmp_path):
    line = "reroute " + _E * 40 + "x\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


def test_post_header_capped_line_naming_rerouted_without_model_fails_closed(tmp_path):
    line = "rerouted " + _E * 40 + "x\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


# ── r11: linear reroute-target extraction, colon-form SGR, uncoloured codex launch ───
def _recorded_env(tmp_path: Path, vendor: str) -> dict[str, str]:
    lines = (tmp_path / f"env.{vendor}.txt").read_text(errors="replace").splitlines()
    return dict(ln.split("=", 1) for ln in lines if "=" in ln)


def test_one_mib_reroute_line_is_invalid_and_fast(tmp_path):
    # ~1 MiB line: far under the 16 MiB stderr cap (#2631 item 10), so it is parsed, not overflowed;
    # still ~2000x the reroute bound.
    line = "model rerouted: a -> " + "x" * (1024 * 1024 - 512) + "\n"
    r, took = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr
    assert took < 5, took


def test_reroute_line_of_exactly_the_bound_is_still_parsed(tmp_path):
    pad = "model rerouted: " + "p" * (512 - len("model rerouted:  -> other")) + " -> other\n"
    assert len(pad) == 513
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + pad)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other|high]" in r.stderr


def test_reroute_line_one_byte_over_the_bound_is_invalid(tmp_path):
    pad = "model rerouted: " + "p" * (513 - len("model rerouted:  -> other")) + " -> other\n"
    assert len(pad) == 514  # 513 bytes plus the newline
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + pad)
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr


def test_colon_form_sgr_before_a_header_label_is_stripped_and_read(tmp_path):
    stderr = "\x1b[38:2::255:0:0mmodel:\x1b[0m other\nreasoning effort: high\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[other|high]" in r.stderr


def test_codex_is_launched_uncoloured_even_when_the_caller_forces_colour(tmp_path):
    r = _call_scriptable(tmp_path, {"FORCE_COLOR": "1", "CLICOLOR_FORCE": "1"})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    env = _recorded_env(tmp_path, "codex")
    assert env.get("NO_COLOR") == "1"
    assert "FORCE_COLOR" not in env
    assert "CLICOLOR_FORCE" not in env


def test_agy_launch_environment_is_not_altered(tmp_path):
    r = _call_scriptable(tmp_path, {"FORCE_COLOR": "1"}, vendor="agy")
    assert "rc=0" in r.stderr, r.stderr
    env = _recorded_env(tmp_path, "agy")
    assert "NO_COLOR" not in env
    assert env.get("FORCE_COLOR") == "1"


def test_escape_spliced_inside_rerouted_is_not_seen_by_the_parser_alone(tmp_path):
    # Documents the residual: the parser cannot see a split keyword. The launch-environment
    # test above (NO_COLOR=1, force-colour vars removed) is the control that stops codex
    # from emitting such a line in the first place.
    line = "model rerout\x1b[31med\x1b[0m: a -> other\n"
    r, _ = _call_stderr_file(tmp_path, _hdr_nl() + line)
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr


# ── r11 (unit-test round 9): the launch's NO_COLOR=1 overrides the caller's value ─────
@pytest.mark.parametrize("caller", ["0", ""])
def test_codex_launch_no_color_overrides_the_callers_value(tmp_path, caller):
    r = _call_scriptable(tmp_path, {"NO_COLOR": caller})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert _recorded_env(tmp_path, "codex").get("NO_COLOR") == "1"


def test_codex_launch_no_color_is_set_when_the_caller_did_not_set_it(tmp_path):
    r = _call_scriptable(tmp_path, {})
    assert "rc=0 class=ok detail=ok" in r.stderr, r.stderr
    assert _recorded_env(tmp_path, "codex").get("NO_COLOR") == "1"


# ── r11 (unit-test round 9): the SGR class must stay `m`-terminated, not any final byte ──
@pytest.mark.parametrize("final", ["h", "n", "l"])
def test_lowercase_non_sgr_escape_in_a_value_is_invalid_not_accepted(tmp_path, final):
    stderr = f"model: gpt-6.2-sol{_ESC}[6{final}\\nreasoning effort: high\\n"
    r = _call_scriptable(tmp_path, {"STUB_STDERR": stderr})
    assert "detail=model_mismatch" in r.stderr, r.stderr
    assert "served=[<invalid>|high]" in r.stderr
