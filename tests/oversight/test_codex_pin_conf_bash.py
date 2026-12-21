"""#2631 S3a (TD-2631-S3 D1/D2, A33): the bash side of the codex-pin.conf grammar.

`CORPUS` is the one grammar corpus. Each case is run through the bash loader in
scripts/oversight/lib/vendor_invoke.sh; tests/framework/test_codex_pin_conf_parity.py (B40) runs
the same cases through require_overseer_approval.parse_codex_pin_conf.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.tmp_hygiene import child_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SHIPPED_CONF = (_REPO_ROOT / "scripts" / "framework" / "codex-pin.conf").read_bytes()

_OK = b"model=gpt-6.2-sol\neffort=high\n"
_PAIR = ("gpt-6.2-sol", "high")
_CRED_MODEL = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"  # pragma: allowlist secret

# (name, raw bytes, expected (model, effort) or None). The covered catalogue IDs are A3-A14.
CORPUS: list[tuple[str, bytes, tuple[str, str] | None]] = [
    ("shipped", _SHIPPED_CONF, _PAIR),
    ("minimal", _OK, _PAIR),
    ("comments-and-blanks", b"# a\n\nmodel=m1\n# b\n\neffort=low\n\n", ("m1", "low")),
    ("effort-before-model", b"effort=low\nmodel=m1\n", ("m1", "low")),
    ("tab-in-comment", b"#\tx\nmodel=m1\neffort=low\n", ("m1", "low")),
    ("model-128", b"model=" + b"a" * 128 + b"\neffort=high\n", ("a" * 128, "high")),
    ("model-129", b"model=" + b"a" * 129 + b"\neffort=high\n", None),
    ("effort-32", b"model=m1\neffort=" + b"a" * 32 + b"\n", ("m1", "a" * 32)),
    ("effort-33", b"model=m1\neffort=" + b"a" * 33 + b"\n", None),
    ("effort-capitalised", b"model=m1\neffort=High\n", None),
    ("effort-digit", b"model=m1\neffort=high2\n", None),
    ("effort-empty", b"model=m1\neffort=\n", None),
    ("model-empty", b"model=\neffort=high\n", None),
    ("model-leading-dash", b"model=-m1\neffort=high\n", None),
    ("model-with-space", b"model=a b\neffort=high\n", None),
    ("model-charset", b"model=gpt-x.1:beta_2\neffort=high\n", ("gpt-x.1:beta_2", "high")),
    (
        "credential-shaped-model",
        f"model={_CRED_MODEL}\neffort=high\n".encode(),
        (_CRED_MODEL, "high"),
    ),
    ("size-4096", b"#" + b"x" * (4096 - len(_OK) - 2) + b"\n" + _OK, _PAIR),
    ("size-4097", b"#" + b"x" * (4097 - len(_OK) - 2) + b"\n" + _OK, None),
    ("no-final-newline", b"model=m1\neffort=high", None),
    ("crlf", b"model=m1\r\neffort=high\r\n", None),
    ("bare-cr-in-comment", b"#a\rb\nmodel=m1\neffort=high\n", None),
    ("nul-after-final-newline", _OK + b"\x00", None),
    ("nul-inside", b"model=m1\x00\neffort=high\n", None),
    ("non-ascii-comment", "# caf\u00e9\nmodel=m1\neffort=high\n".encode(), None),
    ("del-byte-in-comment", b"#\x7f\nmodel=m1\neffort=high\n", None),
    ("two-model-lines-equal", b"model=m1\nmodel=m1\neffort=high\n", None),
    ("zero-effort-lines", b"model=m1\n", None),
    ("zero-model-lines", b"effort=high\n", None),
    ("spaces-around-equals", b"model = m1\neffort=high\n", None),
    ("leading-space", b" model=m1\neffort=high\n", None),
    ("trailing-space", b"model=m1 \neffort=high\n", None),
    ("leading-tab", b"\tmodel=m1\neffort=high\n", None),
    ("uppercase-key", b"MODEL=m1\neffort=high\n", None),
    ("unknown-key", b"model=m1\neffort=high\nfoo=bar\n", None),
    ("empty-file", b"", None),
    ("only-newline", b"\n", None),
    # Boundary cases that pin each grammar rule at its edge (unit-test round 1, mutation survivors).
    ("tilde-and-space-in-comment", b"# ~ x ~\nmodel=m1\neffort=low\n", ("m1", "low")),
    ("two-effort-lines-equal", b"model=m1\neffort=high\neffort=high\n", None),
    ("two-effort-lines-differ", b"model=m1\neffort=high\neffort=low\n", None),
    ("model-leading-dot", b"model=.m1\neffort=high\n", None),
    ("model-leading-underscore", b"model=_m1\neffort=high\n", None),
    ("model-leading-colon", b"model=:m1\neffort=high\n", None),
    ("model-trailing-garbage-char", b"model=m1!\neffort=high\n", None),
    ("effort-trailing-garbage-char", b"model=m1\neffort=high!\n", None),
]

_PROGRAM = r"""
{prelude}
source "{script}"
echo "status=$_VENDOR_INVOKE_PIN_CONF_STATUS"
echo "model=[$_VENDOR_INVOKE_DEFAULT_CODEX_MODEL]"
echo "effort=[$_VENDOR_INVOKE_DEFAULT_CODEX_EFFORT]"
if shopt -q nocasematch; then echo "nocase=on"; else echo "nocase=off"; fi
pin_out=$(vendor_invoke_codex_pin 2>"{errfile}") && pin_rc=0 || pin_rc=$?
echo "pin_rc=$pin_rc"
echo "pin_out=[$pin_out]"
echo "pin_err=[$(cat "{errfile}")]"
"""


def make_tools_root(tmp_path: Path, conf: bytes | None, name: str = "tools") -> Path:
    """F-CONF: a fake tools root holding a real copy of vendor_invoke.sh and what it sources,
    plus scripts/framework/codex-pin.conf with the given bytes (no file when None)."""
    root = tmp_path / name
    oversight = root / "scripts" / "oversight"
    (oversight / "lib").mkdir(parents=True)
    shutil.copy(_REPO_ROOT / "scripts/oversight/lib/vendor_invoke.sh", oversight / "lib")
    shutil.copy(_REPO_ROOT / "scripts/oversight/lib/audit_log.sh", oversight / "lib")
    shutil.copy(_REPO_ROOT / "scripts/oversight/run_with_retry.sh", oversight)
    (root / "scripts" / "framework").mkdir(parents=True)
    if conf is not None:
        (root / "scripts" / "framework" / "codex-pin.conf").write_bytes(conf)
    return root


def run_loader(
    tmp_path: Path, root: Path, *, prelude: str = "", extra_env: dict[str, str] | None = None
) -> dict[str, str]:
    """Source root's vendor_invoke.sh and report the loader's state and the pin function's result."""
    errfile = tmp_path / "pin.err"
    prog = _PROGRAM.format(
        prelude=prelude,
        script=root / "scripts" / "oversight" / "lib" / "vendor_invoke.sh",
        errfile=errfile,
    )
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}
    env.update(extra_env or {})
    proc = subprocess.run(
        ["bash", "-c", prog],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=child_env(env),
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == "", proc.stderr  # sourcing and loading print nothing
    return dict(line.split("=", 1) for line in proc.stdout.splitlines())


def loaded_pin(state: dict[str, str]) -> tuple[str, str] | None:
    """The (model, effort) the loader produced, bracket-stripped; None unless status is ok."""
    if state["status"] != "ok":
        assert state["model"] == "[]" and state["effort"] == "[]"
        return None
    return state["model"][1:-1], state["effort"][1:-1]


@pytest.mark.parametrize("name,raw,expected", CORPUS, ids=[c[0] for c in CORPUS])
def test_a33_the_bash_loader_matches_the_corpus(tmp_path, name, raw, expected):
    """A33 (A3-A14): every corpus case through the bash loader."""
    state = run_loader(tmp_path, make_tools_root(tmp_path, raw))
    assert loaded_pin(state) == expected
    assert state["status"] == ("ok" if expected else "invalid")


def test_a33_the_corpus_is_large_enough_and_unique():
    assert len(CORPUS) >= 25
    assert len({c[0] for c in CORPUS}) == len(CORPUS)
    assert len({c[1] for c in CORPUS}) == len(CORPUS)


def test_a33_the_shipped_conf_is_the_exact_documented_text():
    """D1 initial content, bytes exact (A1's input)."""
    assert _SHIPPED_CONF == (
        b"# Authority Codex pin (#2616 ruling; #2631 S3). Protected: scripts/framework/**.\n"
        b"# Parsed as data, never sourced. Grammar: TD-2631-S3 D1. Changing a value is a\n"
        b"# pin rollover: every codex-bound approval stops counting until re-reviewed.\n"
        b"model=gpt-6.2-sol\n"
        b"effort=high\n"
    )
