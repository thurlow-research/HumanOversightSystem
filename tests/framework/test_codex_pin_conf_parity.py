"""#2631 S3a (TD-2631-S3 §5.3 B40-B41): the bash and Python codex-pin.conf parsers agree.

The corpus is tests/oversight/test_codex_pin_conf_bash.py::CORPUS (A33); no fixture file.
"""

from __future__ import annotations

import pytest

from scripts.framework import require_overseer_approval as roa
from tests.oversight.test_codex_pin_conf_bash import (
    _CRED_MODEL,
    CORPUS,
    loaded_pin,
    make_tools_root,
    run_loader,
)


@pytest.mark.parametrize("name,raw,expected", CORPUS, ids=[c[0] for c in CORPUS])
def test_b40_python_and_bash_parse_every_corpus_case_alike(tmp_path, name, raw, expected):
    """B40: the bash side reads _VENDOR_INVOKE_DEFAULT_CODEX_*, not vendor_invoke_codex_pin, which
    keeps the credential check out of the comparison."""
    bash_pin = loaded_pin(run_loader(tmp_path, make_tools_root(tmp_path, raw)))
    try:
        text = raw.decode("ascii")  # the caller's strict-ASCII decode (D6)
    except UnicodeDecodeError:
        assert bash_pin is None and expected is None
        return
    assert roa.parse_codex_pin_conf(text) == bash_pin == expected


def test_b41_a_credential_shaped_model_parses_but_the_pin_function_refuses_it(tmp_path):
    """B41: the divergence is intended (D1): Python accepts the value, bash refuses it as a pin."""
    raw = f"model={_CRED_MODEL}\neffort=high\n".encode()
    assert roa.parse_codex_pin_conf(raw.decode("ascii")) == (_CRED_MODEL, "high")
    state = run_loader(tmp_path, make_tools_root(tmp_path, raw))
    assert state["status"] == "ok"
    assert state["pin_rc"] == "1" and state["pin_out"] == "[]" and state["pin_err"] == "[]"


def test_the_parser_never_raises_and_the_constants_are_the_documented_ones():
    assert roa.CODEX_PIN_CONF_MAX_BYTES == 4096
    assert roa.CODEX_PIN_CONF_REL == "scripts/framework/codex-pin.conf"
    for hostile in ("", "\n", "\x00", "model=m\neffort=e\n\x00", "\ud800", "é" * 10):
        assert roa.parse_codex_pin_conf(hostile) is None
    assert roa.parse_codex_pin_conf(None) is None  # type: ignore[arg-type]
