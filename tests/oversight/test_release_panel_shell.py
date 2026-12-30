"""Shell smoke tests for scripts/run_release_panel.sh and the
--release-range argument handling in scripts/run_panel.sh (ADR-1340;
docs/v0.7.0/TECHNICAL-DESIGN-1340-release-panel.md §5.4).

Mirrors this repo's existing pytest-drives-bash idiom (see
tests/oversight/test_red_team_fail_closed.py): the real scripts are driven as
real subprocesses, hermetically — a temp dir is used as the script's own
REPO_ROOT (never this clone), and any GitHub/vendor-CLI touchpoint is either
unreachable by construction (argument-parsing failures fire before any
network code runs) or stubbed to a script that refuses to be a real call.

The verify-mode tests need `scripts/run_release_panel.sh`'s OWN notion of its
repo root (computed from `dirname "${BASH_SOURCE[0]}"`) to point at a
throwaway git repo we fully control — never this clone's real tags/history.
We do that by symlinking the real, unmodified implementation files into a
tmp_path tree and `git init`-ing tmp_path itself:

  <tmp>/scripts/run_release_panel.sh          -> real (symlink)
  <tmp>/scripts/run_panel.sh                  -> real (symlink) or a fail-stub
  <tmp>/scripts/oversight/release_panel_logic.py       -> real (symlink)
  <tmp>/scripts/oversight/release_panel_exclusions.txt -> real (symlink)
  <tmp>/bootstrap/post_comment.sh             -> stub (never invoked by the
                                                  cases below; only its
                                                  existence is preflight-checked)
  <tmp>/bootstrap/query_issues.sh             -> stub that `cat`s a fixture
                                                  NDJSON comments file
  <tmp>/.git                                  -> a real, local, throwaway repo

`release_panel_logic.py`'s own `sys.path` bootstrap (`Path(__file__).resolve()`)
follows the symlink back to this clone's real `scripts/framework/` package for
imports — harmless, since that package is read-only stdlib-only code and is
not what these tests are pinning.

Coverage (TD §5.4 IDs):
  T-S-1   verify PASS against a fixture that matches the temp repo
  T-S-2   verify with a MUTATED head_sha in the posted verdict — see the
          docstring on that test for a discovered TD/code divergence
  T-S-3   verify with no verdict block -> verdict-missing
  T-S-4   verify invokes no vendor CLI / run_panel.sh (AD-7's hard prohibition)
  T-S-5   run_panel.sh --release-range + a PR# -> mutual exclusivity (AD-1)
  T-S-6   run_panel.sh --release-range with an abbreviated/symbolic range
  T-S-7   run_panel.sh --release-range + --record -> ledger is PR-mode only
  T-S-8   run_release_panel.sh in a shallow repo -> exit 2, remediation printed
  T-S-9   --verify --dry-run -> usage error
  T-S-10  --verify with no resolvable author -> exit 1, author-unresolved
  T-S-11  every exit code in TD §2.5 is documented in --help (+ reachability)

The tests of TECHNICAL-DESIGN-2735-panel-inputs.md are here too: S1 (run
folder, compose exit check, working directory, no sampling) and S2 (what
`prepare` hands the reviewers).

Not covered here (TD §5.5): a PR-mode regression test for run_panel.sh is
deliberately NOT written — run_panel.sh's PR mode has never executed in this
repository, so there is no baseline to assert against. The two exceptions are
what #2735 requires to stay as it is in PR mode: its run folder name, and its
sample with the log entry and summary note.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.oversight.test_release_panel_logic import _forge_commit_graph, _graft_unrelated_tag
from tests.tmp_hygiene import child_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RUN_RELEASE_PANEL = _REPO_ROOT / "scripts" / "run_release_panel.sh"
_RUN_PANEL = _REPO_ROOT / "scripts" / "run_panel.sh"
_RELEASE_LOGIC = _REPO_ROOT / "scripts" / "oversight" / "release_panel_logic.py"
_EXCLUSIONS = _REPO_ROOT / "scripts" / "oversight" / "release_panel_exclusions.txt"

sys.path.insert(0, str(_REPO_ROOT / "scripts" / "oversight"))
import release_panel_logic as rpl  # noqa: E402  (path set up above)

_AUTHOR = "hos-worker-hos[bot]"


@pytest.fixture(autouse=True)
def _no_real_clis(tmp_path_factory, monkeypatch):
    """No test here may start a real vendor CLI or reach GitHub."""
    stubs = tmp_path_factory.mktemp("no_clis")
    for name in ("claude", "agy", "codex", "gh"):
        _write_exec(stubs / name, "#!/usr/bin/env bash\nexit 97\n")
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")


# --------------------------------------------------------------------------- #
# Tree-building helpers                                                       #
# --------------------------------------------------------------------------- #
def _write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _make_release_tree(root: Path, *, panel_stub_fails: bool = False) -> None:
    (root / "scripts" / "oversight").mkdir(parents=True)
    (root / "bootstrap").mkdir(parents=True)

    (root / "scripts" / "run_release_panel.sh").symlink_to(_RUN_RELEASE_PANEL)
    (root / "scripts" / "oversight" / "release_panel_logic.py").symlink_to(_RELEASE_LOGIC)
    (root / "scripts" / "oversight" / "release_panel_exclusions.txt").symlink_to(_EXCLUSIONS)

    if panel_stub_fails:
        _write_exec(
            root / "scripts" / "run_panel.sh",
            "#!/usr/bin/env bash\n"
            'echo "FAIL-ON-CALL: run_panel.sh must never be invoked in --verify mode" >&2\n'
            "exit 99\n",
        )
    else:
        (root / "scripts" / "run_panel.sh").symlink_to(_RUN_PANEL)

    # Preflight only checks existence; never invoked by any case in this file.
    _write_exec(root / "bootstrap" / "post_comment.sh", "#!/usr/bin/env bash\nexit 0\n")


def _init_tagged_repo(root: Path) -> None:
    """A real, local, non-shallow repo with one tag and one commit past it."""
    _git("init", "-q", cwd=root)
    _git("config", "user.email", "test@example.com", cwd=root)
    _git("config", "user.name", "Test", cwd=root)
    (root / "README.md").write_text("base\n")
    _git("add", "README.md", cwd=root)
    _git("commit", "-q", "-m", "base", cwd=root)
    _git("tag", "v1.0.0", cwd=root)
    (root / "app.py").write_text("print('release candidate')\n")
    _git("add", "app.py", cwd=root)
    _git("commit", "-q", "-m", "release candidate", cwd=root)


def _init_shallow_repo(tmp_path: Path, dest: Path) -> None:
    """A real, local, SHALLOW clone (git clone --depth 1) — no network."""
    src = tmp_path / "_src"
    src.mkdir()
    _init_tagged_repo(src)
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{src}", str(dest)],
        check=True,
        capture_output=True,
        text=True,
    )


def _derive(root: Path) -> rpl.RangeResult:
    return rpl.derive_range(
        cwd=str(root),
        exclusions_path=str(root / "scripts" / "oversight" / "release_panel_exclusions.txt"),
    )


def _build_pass_body(
    root: Path, *, author: str = _AUTHOR, head_sha: str | None = None
) -> tuple[rpl.RangeResult, dict, str]:
    """Derive the real range for `root`'s temp repo, compose a genuine PASS
    verdict for it, and render the comment body extract_verdicts/select_verdict
    will parse — the same functions the shell CLI itself calls, so the fixture
    is guaranteed consistent with what a real run would produce."""
    rr = _derive(root)
    panel = {
        "files_reviewed": list(rr.reviewed),
        "chunks_attempted": 1,
        "chunks_completed": 1,
        "findings": {"total": 0, "tier1": 0, "tier2": 0, "tier1_undispositioned": 0},
        "arbiter_salvaged": False,
        "effective_tier": "MEDIUM",
        "deterministic_floor": "MEDIUM",
        "validator_tier": "MEDIUM",
        "sqc": {"sampled": False, "rate": 0, "advisory": True},
        "roster": [{"reviewer": "agy", "lens": "correctness", "status": "ok"}],
        "run_dir": str(root),
        "arbiter_sha256": "a" * 64,
        "findings_raw_sha256": "b" * 64,
    }
    verdict = rpl.compose_verdict(
        range_result=rr,
        panel=panel,
        exclusions_path=str(root / "scripts" / "oversight" / "release_panel_exclusions.txt"),
        run_id="test-run-id",
        issue=1,
        panel_exit_code=0,
    )
    if head_sha is not None:
        verdict["range"]["head_sha"] = head_sha
    body = rpl.render_comment_body(verdict=verdict, panel_summary_md="panel summary body")
    return rr, verdict, body


def _write_query_issues_stub(root: Path, fixture: Path) -> None:
    _write_exec(
        root / "bootstrap" / "query_issues.sh",
        f"#!/usr/bin/env bash\ncat {fixture}\n",
    )


def _write_query_issues_fail_stub(root: Path) -> None:
    _write_exec(
        root / "bootstrap" / "query_issues.sh",
        "#!/usr/bin/env bash\n"
        'echo "FAIL-ON-CALL: query_issues.sh must never be invoked (T-S-9/T-S-10 usage errors fire before it)" >&2\n'
        "exit 98\n",
    )


def _ndjson(entries: list[dict]) -> str:
    return "\n".join(json.dumps(e) for e in entries) + "\n"


def _run(
    root: Path,
    *args: str,
    extra_path: Path | None = None,
    env_overrides: dict | None = None,
    cwd: Path | None = None,
    umask: int = -1,
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("HOS_EXPECTED_BOT_LOGIN", None)
    if extra_path is not None:
        env["PATH"] = os.pathsep.join([str(extra_path), env.get("PATH", "")])
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        ["bash", str(root / "scripts" / "run_release_panel.sh"), *args],
        cwd=str(cwd or root),
        env=child_env(env),
        capture_output=True,
        text=True,
        timeout=60,
        umask=umask,
    )


def _last_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


# --------------------------------------------------------------------------- #
# T-S-1 — verify PASS against a fixture matching the temp repo                #
# --------------------------------------------------------------------------- #
def test_ts1_verify_pass_against_matching_fixture(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _make_release_tree(root)
    _init_tagged_repo(root)

    _, verdict, body = _build_pass_body(root)
    fixture = tmp_path / "comments.ndjson"
    fixture.write_text(
        _ndjson([{"user": _AUTHOR, "created_at": "2026-01-01T00:00:01Z", "body": body}])
    )
    _write_query_issues_stub(root, fixture)

    result = _run(root, "--verify", "--issue", "1", "--author", _AUTHOR)
    assert result.returncode == 0, result.stdout + result.stderr
    last = _last_line(result.stdout)
    assert last.startswith("release-panel: verify PASS reason=none"), result.stdout
    assert verdict["result"] == "PASS"


# --------------------------------------------------------------------------- #
# T-S-2 — a mutated head_sha in the posted verdict                            #
# --------------------------------------------------------------------------- #
def test_ts2_mutated_head_sha_in_posted_verdict(tmp_path):
    """TD §5.4 T-S-2 specifies this case as "exit 8, reason=head-sha-mismatch"
    (i.e. AD-7 check 2 failing). That is NOT what the shipped `--verify` CLI
    does, and this test pins the ACTUAL behaviour rather than fabricating an
    assertion that doesn't match the code (see this file's module docstring
    and the unit-test agent's final report for the full analysis):

    `_cmd_verify` calls `select_verdict(candidates, head_sha=range_result.head_sha,
    author=...)` BEFORE it ever calls `verify_verdict`. `select_verdict`
    filters candidates on `verdict["range"]["head_sha"] == head_sha` (AD-7 §3
    step 2) — a mutated head_sha is filtered out of the candidate set entirely,
    so zero candidates reach `verify_verdict`, and the CLI exits 7
    ("verdict-missing"), never 8. AD-7 check 2 (a second, independent
    `rev_parse("HEAD")` recomputation inside `verify_verdict` itself) is real
    and IS reachable — but only by constructing a verdict directly, bypassing
    selection, as this repo's test_release_panel_logic.py::test_tv2_* does.
    Confirmed empirically against the real module before writing this test.
    """
    root = tmp_path / "repo"
    root.mkdir()
    _make_release_tree(root)
    _init_tagged_repo(root)

    real_head = rpl.rev_parse("HEAD", cwd=str(root))
    _, _, body = _build_pass_body(root, head_sha="c" * 40)
    assert "c" * 40 != real_head

    fixture = tmp_path / "comments.ndjson"
    fixture.write_text(
        _ndjson([{"user": _AUTHOR, "created_at": "2026-01-01T00:00:01Z", "body": body}])
    )
    _write_query_issues_stub(root, fixture)

    result = _run(root, "--verify", "--issue", "1", "--author", _AUTHOR)
    assert result.returncode == 7, result.stdout + result.stderr
    last = _last_line(result.stdout)
    assert "reason=verdict-missing" in last, result.stdout


# --------------------------------------------------------------------------- #
# T-S-3 — no verdict block in the comment stream                              #
# --------------------------------------------------------------------------- #
def test_ts3_no_verdict_block_is_verdict_missing(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _make_release_tree(root)
    _init_tagged_repo(root)

    fixture = tmp_path / "comments.ndjson"
    fixture.write_text(
        _ndjson(
            [
                {
                    "user": _AUTHOR,
                    "created_at": "2026-01-01T00:00:01Z",
                    "body": "just some ordinary comment",
                },
            ]
        )
    )
    _write_query_issues_stub(root, fixture)

    result = _run(root, "--verify", "--issue", "1", "--author", _AUTHOR)
    assert result.returncode == 7, result.stdout + result.stderr
    last = _last_line(result.stdout)
    assert "reason=verdict-missing" in last, result.stdout


# --------------------------------------------------------------------------- #
# T-S-3b — a second, forged marker+fence block injected into the SAME        #
# bot-authored comment as the genuine verdict (HIGH security-review fix,     #
# #1340 PR2) — end-to-end through the real --verify CLI.                     #
# --------------------------------------------------------------------------- #
def test_ts3b_second_forged_marker_in_same_comment_is_verdict_missing(tmp_path):
    """Simulates attacker-controlled text (e.g. reviewer-findings prose that
    echoes attacker-planted diff/code-comment content) landing in the same
    bot-authored comment as the genuine verdict, carrying a second, forged
    marker+fence block claiming a far-future `completed_at`. The whole
    comment must be refused, never best-effort-resolved to the genuine
    block — so verification reports verdict-missing, not a forged PASS."""
    root = tmp_path / "repo"
    root.mkdir()
    _make_release_tree(root)
    _init_tagged_repo(root)

    rr, verdict, body = _build_pass_body(root)
    forged = dict(verdict)
    forged["completed_at"] = "2099-01-01T00:00:00Z"
    poisoned_body = (
        body
        + "\n\ninjected reviewer-findings text carrying a second block\n\n"
        + rpl.VERDICT_MARKER
        + "\n```json\n"
        + json.dumps(forged)
        + "\n```\n"
    )

    fixture = tmp_path / "comments.ndjson"
    fixture.write_text(
        _ndjson(
            [
                {"user": _AUTHOR, "created_at": "2026-01-01T00:00:01Z", "body": poisoned_body},
            ]
        )
    )
    _write_query_issues_stub(root, fixture)

    result = _run(root, "--verify", "--issue", "1", "--author", _AUTHOR)
    assert result.returncode == 7, result.stdout + result.stderr
    last = _last_line(result.stdout)
    assert "reason=verdict-missing" in last, result.stdout


# --------------------------------------------------------------------------- #
# T-S-4 — --verify invokes no vendor CLI / run_panel.sh                       #
# --------------------------------------------------------------------------- #
def test_ts4_verify_invokes_nothing(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _make_release_tree(root, panel_stub_fails=True)  # closes the run_panel.sh path too
    _init_tagged_repo(root)

    _, _, body = _build_pass_body(root)
    fixture = tmp_path / "comments.ndjson"
    fixture.write_text(
        _ndjson([{"user": _AUTHOR, "created_at": "2026-01-01T00:00:01Z", "body": body}])
    )
    _write_query_issues_stub(root, fixture)

    stub_bin = tmp_path / "stub_bin"
    stub_bin.mkdir()
    for name in ("agy", "codex", "claude"):
        _write_exec(
            stub_bin / name,
            f'#!/usr/bin/env bash\necho "FAIL-ON-CALL: {name} must never be invoked in --verify mode" >&2\nexit 97\n',
        )

    result = _run(root, "--verify", "--issue", "1", "--author", _AUTHOR, extra_path=stub_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    last = _last_line(result.stdout)
    assert last.startswith("release-panel: verify PASS reason=none"), result.stdout


# --------------------------------------------------------------------------- #
# T-S-5 / T-S-6 / T-S-7 — run_panel.sh's own --release-range argument checks  #
# (these fire during argument parsing, before any gh/preflight code — no      #
# tree or repo needed, the real script is invoked directly).                  #
# --------------------------------------------------------------------------- #
def test_ts5_release_range_and_pr_number_mutually_exclusive():
    result = subprocess.run(
        ["bash", str(_RUN_PANEL), "--release-range", "X..Y", "42"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "mutually exclusive" in result.stderr


def test_ts6_abbreviated_or_symbolic_range_rejected():
    result = subprocess.run(
        ["bash", str(_RUN_PANEL), "--release-range", "HEAD~1..HEAD"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "40-hex" in result.stderr


def test_ts7_record_is_pr_mode_only():
    result = subprocess.run(
        ["bash", str(_RUN_PANEL), "--release-range", "X..Y", "--record", "a", "b", "c"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "PR-mode only" in result.stderr


# --------------------------------------------------------------------------- #
# T-S-8 — run_release_panel.sh in a shallow repo                              #
# --------------------------------------------------------------------------- #
def test_ts8_shallow_repo_refuses_with_remediation(tmp_path):
    root = tmp_path / "repo"
    # `git clone` creates `root` itself; the release-panel tree is layered
    # into that same directory afterwards (order matters: clone first).
    _init_shallow_repo(tmp_path, root)
    (root / "scripts" / "oversight").mkdir(parents=True)
    (root / "bootstrap").mkdir(parents=True)
    (root / "scripts" / "run_release_panel.sh").symlink_to(_RUN_RELEASE_PANEL)
    (root / "scripts" / "run_panel.sh").symlink_to(_RUN_PANEL)
    (root / "scripts" / "oversight" / "release_panel_logic.py").symlink_to(_RELEASE_LOGIC)
    (root / "scripts" / "oversight" / "release_panel_exclusions.txt").symlink_to(_EXCLUSIONS)
    _write_exec(root / "bootstrap" / "post_comment.sh", "#!/usr/bin/env bash\nexit 0\n")

    assert rpl.is_shallow(cwd=str(root)) is True  # sanity: genuinely shallow

    result = _run(root, "--issue", "5")
    assert result.returncode == 2, result.stdout + result.stderr
    assert "git fetch --unshallow --tags" in result.stderr


# --------------------------------------------------------------------------- #
# T-S-9 — --verify --dry-run is a usage error                                 #
# --------------------------------------------------------------------------- #
def test_ts9_verify_dry_run_is_usage_error():
    # Fires before any preflight/file-existence check, so the real script can
    # be invoked directly with no tree at all.
    result = subprocess.run(
        ["bash", str(_RUN_RELEASE_PANEL), "--verify", "--dry-run", "--issue", "1"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "--verify --dry-run" in result.stderr


# --------------------------------------------------------------------------- #
# T-S-10 — --verify with no resolvable author                                 #
# --------------------------------------------------------------------------- #
def test_ts10_verify_no_resolvable_author(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _make_release_tree(root)
    _write_query_issues_fail_stub(root)  # must never even be reached
    _init_tagged_repo(root)

    # No --author, no HOS_EXPECTED_BOT_LOGIN, and no
    # scripts/framework/machine-accounts.env in this tree -> unresolvable.
    result = _run(root, "--verify", "--issue", "1")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "author-unresolved" in result.stderr


# --------------------------------------------------------------------------- #
# T-S-11 — every exit code in TD §2.5 is documented in --help and reachable   #
# in the script's own source (static presence, since not every code is       #
# exercised by the cases above — e.g. NO_TAG/operational failures/FAIL-posted #
# are execute-mode paths this PR is deliberately inert for; #1340 PR 1 never  #
# runs live).                                                                 #
# --------------------------------------------------------------------------- #
def test_ts11_help_documents_every_exit_code():
    result = subprocess.run(
        ["bash", str(_RUN_RELEASE_PANEL), "--help"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    for code in range(9):
        assert re.search(
            rf"(?m)^\s*{code}\s", result.stdout
        ), f"exit code {code} not documented in --help:\n{result.stdout}"


def test_ts11_every_exit_code_reachable_in_source():
    # Codes 0-6 appear as literal `exit N` in run_release_panel.sh. Codes 7/8
    # (verify mode only) are NOT literal in the shell — the script propagates
    # whatever `release_panel_logic.py verify` returned via `exit "$VERIFY_EXIT"`
    # (see run_release_panel.sh's own tail) — so their reachability is pinned
    # in the Python CLI itself (_cmd_verify's own `return 7` / `return 8`)
    # plus the shell's pass-through, rather than a literal grep on this file.
    src = _RUN_RELEASE_PANEL.read_text()
    for code in range(7):
        assert re.search(rf"exit {code}\b", src), f"exit {code} not present in run_release_panel.sh"

    assert (
        'exit "$VERIFY_EXIT"' in src
    ), "run_release_panel.sh must propagate verify's own exit code (7/8) verbatim"
    logic_src = _RELEASE_LOGIC.read_text()
    assert re.search(
        r"return 7\b", logic_src
    ), "exit 7 (verdict-missing) not reachable in release_panel_logic.py"
    assert re.search(
        r"return 8\b", logic_src
    ), "exit 8 (a verify check failed) not reachable in release_panel_logic.py"


# --------------------------------------------------------------------------- #
# panel_risk_floor, release branch (#2730): the function is run as extracted   #
# from run_panel.sh, since no case above reaches it.                           #
# --------------------------------------------------------------------------- #
_OPTION_NAMES = ["--step", "3", "--diff", "-x.py", "\u00e9.py"]


def _shell_function(name: str) -> str:
    source = _RUN_PANEL.read_text()
    match = re.search(rf"^{name}\(\)[ \t]*\{{(?:[^\n]*\}}$|.*?^\}}$)", source, re.M | re.S)
    assert match, f"{name}() not found in run_panel.sh"
    return match.group(0)


def _risk_floor(root: Path, run_validators: str) -> subprocess.CompletedProcess:
    (root / "scripts" / "oversight").mkdir(parents=True)
    (root / "scripts" / "oversight" / "run_validators.sh").write_text(run_validators)
    for name in _OPTION_NAMES:
        (root / name).write_text("x = 1\n")
    harness = root / "scripts" / "harness.sh"
    harness.write_text(
        "set -euo pipefail\n"
        'warn() { echo "WARN $*"; }\n'
        + _shell_function("rank")
        + "\n"
        + _shell_function("max_risk")
        + "\n"
        + _shell_function("panel_risk_floor")
        + "\n"
        + 'REVIEWED=("$@")\n'
        + 'CHANGED_FILES="$(printf \'%s\\n\' "$@")"\n'
        + f'PANEL_MODE=release; ADDED=0; SIZE_FLOOR=100000; PANEL_LOGIC="{_REPO_ROOT}'
        + '/scripts/oversight/panel_logic.py"\n'
        + "panel_risk_floor\n"
        + 'echo "TIER=$VALIDATOR_TIER FLOOR=$FLOOR"\n'
    )
    return subprocess.run(
        ["bash", str(harness), *_OPTION_NAMES],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )


def _validators_stub(exit_code: int, tier: str | None) -> str:
    write = ""
    if tier:
        write = (
            "mkdir -p .claudetmp/oversight/validators\n"
            f'echo \'{{"tier": "{tier}"}}\' > .claudetmp/oversight/validators/summary.json\n'
        )
    return f"printf '%s\\0' \"$@\" > argv.bin\n{write}exit {exit_code}\n"


@pytest.mark.parametrize(
    "exit_code,written,tier,floor",
    [
        (0, "HIGH", "HIGH", "HIGH"),
        (1, "CRITICAL", "CRITICAL", "CRITICAL"),
        (1, "HIGH", "unavailable", "MEDIUM"),
        (1, "LOW", "unavailable", "MEDIUM"),
        (3, "CRITICAL", "unavailable", "MEDIUM"),
        (1, None, "unavailable", "MEDIUM"),
        (0, None, "unavailable", "MEDIUM"),
        (2, "LOW", "CRITICAL", "CRITICAL"),
        (2, None, "CRITICAL", "CRITICAL"),
    ],
)
def test_release_floor_follows_the_validator_exit_code(tmp_path, exit_code, written, tier, floor):
    res = _risk_floor(tmp_path, _validators_stub(exit_code, written))

    assert res.returncode == 0, res.stdout + res.stderr
    assert f"TIER={tier} FLOOR={floor}" in res.stdout
    assert ("refused its arguments" in res.stdout) == (exit_code == 2)
    noted = f"(run_validators.sh exit {exit_code})" in res.stdout
    assert noted == (tier == "unavailable" and exit_code != 0)
    argv = (tmp_path / "argv.bin").read_bytes().decode().split("\0")[:-1]
    assert argv == ["--", *_OPTION_NAMES]


def test_release_floor_option_shaped_names_do_not_choose_the_step(tmp_path):
    real = _REPO_ROOT / "scripts" / "oversight" / "run_validators.sh"
    stub = "export RUN_VALIDATORS_FILELIST_ONLY=1\n" f'bash "{real}" "$@" > split.txt\n'

    res = _risk_floor(tmp_path, stub)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "refused" not in res.stdout
    split = (tmp_path / "split.txt").read_text().splitlines()
    assert [line for line in split if line.startswith("ALL_FILES")] == [
        f"ALL_FILES\t{n}" for n in ["./--step", "3", "./--diff", "./-x.py", "\u00e9.py"]
    ]


def test_release_floor_ignores_a_stale_summary_on_exit_1(tmp_path):
    summary = tmp_path / ".claudetmp" / "oversight" / "validators" / "summary.json"
    summary.parent.mkdir(parents=True)
    summary.write_text('{"tier": "CRITICAL"}')
    os.utime(summary, (0, 0))

    res = _risk_floor(tmp_path, "exit 1\n")

    assert res.returncode == 0, res.stdout + res.stderr
    assert "TIER=unavailable FLOOR=MEDIUM" in res.stdout


def _fetch_release_diff(root: Path, names: list[str]) -> subprocess.CompletedProcess:
    """Run panel_fetch_diff's release branch over a change to `names`."""
    _init_tagged_repo(root)
    _make_release_tree(root)
    for name in names:
        (root / name).write_text(f"changed = {name!r}\n")
    _git("--literal-pathspecs", "add", "--", *names, cwd=root)
    _git("commit", "-q", "-m", "names", cwd=root)
    return _run_fetch_diff(root)


def _run_fetch_diff(root: Path, after_pin: str = "") -> subprocess.CompletedProcess:
    """`after_pin` runs between pinning BASE_SHA/HEAD_SHA and the fetch."""
    harness = root / "scripts" / "harness.sh"
    harness.write_text(
        "set -euo pipefail\n"
        'die() { echo "DIE $*"; exit 1; }\n'
        + _shell_function("panel_fetch_diff")
        + "\nPANEL_MODE=release; RUN_DIR=.; CAP=60000\n"
        + 'BASE_SHA="$(git rev-parse v1.0.0)"; HEAD_SHA="$(git rev-parse HEAD)"\n'
        + after_pin
        + "\npanel_fetch_diff\n"
    )
    return subprocess.run(
        ["bash", str(harness)],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )


def test_release_diff_reads_every_name_literally(tmp_path):
    names = [":(exclude)a.py", "a.py", "*", "\u00e9.py"]

    res = _fetch_release_diff(tmp_path, names)

    assert res.returncode == 0, res.stdout + res.stderr
    diff = (tmp_path / "pr.diff").read_text()
    for name in names:
        assert f"+changed = {name!r}" in diff, name


def test_release_diff_refuses_a_name_with_a_newline(tmp_path):
    res = _fetch_release_diff(tmp_path, ["a\nb.py"])

    assert res.returncode == 1, res.stdout + res.stderr
    assert "range derivation refused" in res.stderr


def test_ip_agent_passes_names_to_git_literally(tmp_path):
    stub = tmp_path / "scripts" / "oversight" / "validators" / "ip_check.py"
    stub.parent.mkdir(parents=True)
    stub.write_text("import os\nprint(os.environ.get('GIT_LITERAL_PATHSPECS'))\n")
    harness = tmp_path / "scripts" / "harness.sh"
    harness.write_text(
        _shell_function("ip_agent") + "\nIP_STUB=0; CHANGED_FILES=a.py; ip_agent x\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "GIT_LITERAL_PATHSPECS"}

    res = subprocess.run(
        ["bash", str(harness)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env(env),
    )

    assert res.stdout.strip() == "1", res.stdout + res.stderr


def test_release_diff_shows_a_rename_as_delete_and_add(tmp_path):
    _init_tagged_repo(tmp_path)
    _make_release_tree(tmp_path)
    _git("mv", "app.py", "moved.py", cwd=tmp_path)
    _git("commit", "-q", "-m", "move", cwd=tmp_path)
    _git("tag", "-f", "v1.0.0", "HEAD~1", cwd=tmp_path)

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    diff = (tmp_path / "pr.diff").read_text()
    assert "deleted file mode" in diff and "new file mode" in diff
    assert "rename from" not in diff


def _commit_files(root: Path, files: dict[str, bytes]) -> None:
    for name, content in files.items():
        (root / name).write_bytes(content)
    _git("add", "--", *files, cwd=root)
    _git("commit", "-q", "-m", "files", cwd=root)


def _release_repo(root: Path) -> None:
    _init_tagged_repo(root)
    _make_release_tree(root)


@pytest.mark.parametrize("attribute", [b"-diff", b"binary"], ids=["minus-diff", "binary"])
def test_release_diff_shows_a_text_file_marked_as_not_diffable(tmp_path, attribute):
    _release_repo(tmp_path)
    attributes = b"*.py " + attribute + b"\n"
    _commit_files(tmp_path, {".gitattributes": attributes, "a.py": b"secret = 1\n"})

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    diff = (tmp_path / "pr.diff").read_text()
    assert "+secret = 1\n" in diff and "+print('release candidate')\n" in diff
    assert "Binary files" not in diff


@pytest.mark.parametrize(
    "key,attributes",
    [("diff.external", b""), ("diff.hide.textconv", b"*.py diff=hide\n")],
    ids=["external", "textconv"],
)
def test_release_diff_ignores_configured_diff_commands(tmp_path, key, attributes):
    _release_repo(tmp_path)
    _commit_files(tmp_path, {".gitattributes": attributes, "a.py": b"secret = 1\n"})
    _git("config", key, "echo HIDDEN", cwd=tmp_path)

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    diff = (tmp_path / "pr.diff").read_text()
    assert "+secret = 1\n" in diff
    assert "HIDDEN" not in diff


def test_chunk_diff_keeps_the_raw_bytes_of_a_binary_patch(tmp_path):
    _init_tagged_repo(tmp_path)
    blob = b"".join(b"\x00\xff\xfe\r%d\n" % i for i in range(200))
    _commit_files(tmp_path, {"blob.bin": blob})
    patch = subprocess.run(
        ["git", "diff", "--text", "v1.0.0", "HEAD"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
    ).stdout
    (tmp_path / "pr.diff").write_bytes(patch)

    chunked = subprocess.run(
        [
            sys.executable,
            str(_REPO_ROOT / "scripts" / "oversight" / "panel_logic.py"),
            "chunk-diff",
            "--diff",
            str(tmp_path / "pr.diff"),
            "--cap",
            "600",
            "--out-dir",
            str(tmp_path / "chunks"),
        ],
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )

    assert chunked.returncode == 0, chunked.stderr
    manifest = json.loads((tmp_path / "chunks" / "chunk-manifest.json").read_text())
    parts = [(tmp_path / "chunks" / c["path"]).read_bytes() for c in manifest["chunks"]]
    assert all(len(p) <= 600 for p in parts)
    # Every added line arrives in some part, byte for byte.
    joined = b"".join(parts)
    assert all(b"+" + line + b"\n" in joined for line in blob.split(b"\n")[:-1])


# --------------------------------------------------------------------------- #
# What the reviewers would not see is refused or shown (#2735)                #
# --------------------------------------------------------------------------- #
def _fetch_change(
    root: Path, before: dict[str, bytes], after: dict[str, bytes]
) -> subprocess.CompletedProcess:
    """Tag `before`, commit `after` on top, and run the release fetch."""
    _release_repo(root)
    if before:
        _commit_files(root, before)
        _git("tag", "-f", "v1.0.0", cwd=root)
    _commit_files(root, after)
    return _run_fetch_diff(root)


def _header(name: str) -> str:
    return ascii(f"diff --git a/{name} b/{name}")


@pytest.mark.parametrize(
    "before,after",
    [
        (b"", b"ok = 1\x00\n"),
        (b"", "caf\u00e9\n".encode("latin-1")),
        (b"\x00\x01\n", b"now text\n"),
        (b"", b"".join(b"\x00\xff\xfe\r%d\n" % i for i in range(200))),
    ],
    ids=["nul", "latin-1", "binary-on-the-deleted-side", "binary"],
)
def test_release_diff_refuses_a_file_it_cannot_show(tmp_path, before, after):
    res = _fetch_change(
        tmp_path,
        {"bad.txt": before} if before else {},
        {"bad.txt": after, "good.txt": b"fine\n"},
    )

    assert res.returncode == 1, res.stdout + res.stderr
    assert "release diff was not prepared" in res.stdout
    assert not (tmp_path / "pr.diff").exists()
    assert f"NUL byte or not UTF-8: {_header('bad.txt')}" in res.stderr
    assert "good.txt" not in res.stderr
    assert "scripts/oversight/release_panel_exclusions.txt" in res.stderr
    assert "cut the range at a newer tag" in res.stderr
    assert "removes every later change to the path from review" in res.stderr
    assert "any other file needs a maintainer's decision first" in res.stderr


def test_release_diff_passes_non_ascii_utf8(tmp_path):
    res = _fetch_change(tmp_path, {}, {"a.txt": "caf\u00e9 \u2014 \u2603\n".encode()})

    assert res.returncode == 0, res.stdout + res.stderr


def test_release_diff_attributes_a_file_holding_header_like_lines(tmp_path):
    lookalike = b"diff --git a/good.txt b/good.txt\n+diff --git a/good.txt b/good.txt\n"

    res = _fetch_change(tmp_path, {}, {"bad.txt": lookalike + b"\x00\n", "good.txt": lookalike})

    assert res.returncode == 1, res.stdout + res.stderr
    assert f"NUL byte or not UTF-8: {_header('bad.txt')}" in res.stderr
    assert "good.txt" not in res.stderr


def _replace_file_with_directory(root: Path, path: str, inside: str):
    _release_repo(root)
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    _commit_files(root, {path: b"a file\n"})
    _git("tag", "-f", "v1.0.0", cwd=root)
    (root / path).unlink()
    (root / path).mkdir()
    (root / path / inside).write_bytes(b"inside\n")
    _git("add", "-A", "--", path, cwd=root)
    _git("commit", "-q", "-m", "directory", cwd=root)
    return _run_fetch_diff(root)


def test_release_diff_refuses_excluded_files_under_a_replaced_file(tmp_path):
    res = _replace_file_with_directory(tmp_path, "audit/log", "x\x1b[31m.json")

    assert res.returncode == 1, res.stdout + res.stderr
    named = ascii("audit/log/x\x1b[31m.json")
    assert f"in the patch but not in the reviewed list: {named}" in res.stderr
    assert "\x1b" not in res.stderr
    assert "cut the range at a newer tag" in res.stderr
    assert "nobody reviews the change to that file, including its deletion" in res.stderr


def test_release_diff_passes_a_file_that_became_a_symlink(tmp_path):
    _release_repo(tmp_path)
    _commit_files(tmp_path, {"a.py": b"x = 1\n"})
    _git("tag", "-f", "v1.0.0", cwd=tmp_path)
    (tmp_path / "a.py").unlink()
    (tmp_path / "a.py").symlink_to("app.py")
    _git("add", "--", "a.py", cwd=tmp_path)
    _git("commit", "-q", "-m", "symlink", cwd=tmp_path)

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    # Git shows a type change as two sections with the same header.
    header = "diff --git a/a.py b/a.py\n"
    assert (tmp_path / "pr.diff").read_text().count(header) == 2
    parts = sorted((tmp_path / "chunks").glob("chunk-*.diff"))
    assert "".join(part.read_text() for part in parts).count(header) == 2


def test_release_diff_allows_a_replaced_file_with_nothing_excluded(tmp_path):
    res = _replace_file_with_directory(tmp_path, "pkg", "mod.py")

    assert res.returncode == 0, res.stdout + res.stderr


_OLD_POINTER, _NEW_POINTER = "1" * 40, "2" * 40


def _commit_pointer(root: Path, sha: str) -> None:
    _git("update-index", "--add", "--cacheinfo", f"160000,{sha},vendored", cwd=root)
    # "ignore = all" hides the staged pointer from commit's own "anything to do?".
    _git("commit", "-q", "--allow-empty", "-m", "pointer", cwd=root)


@pytest.mark.parametrize(
    "config",
    [{}, {"diff.submodule": "log", "diff.ignoreSubmodules": "all"}],
    ids=["gitmodules", "local-config"],
)
def test_release_diff_shows_a_moved_submodule_pointer(tmp_path, config):
    _release_repo(tmp_path)
    _commit_files(
        tmp_path,
        {
            ".gitmodules": b'[submodule "vendored"]\n\tpath = vendored\n'
            b"\turl = ./nowhere\n\tignore = all\n"
        },
    )
    _commit_pointer(tmp_path, _OLD_POINTER)
    _git("tag", "-f", "v1.0.0", cwd=tmp_path)
    _commit_pointer(tmp_path, _NEW_POINTER)
    for key, value in config.items():
        _git("config", key, value, cwd=tmp_path)

    assert _derive(tmp_path).reviewed == ("vendored",)
    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    diff = (tmp_path / "pr.diff").read_text()
    assert f"-Subproject commit {_OLD_POINTER}\n" in diff
    assert f"+Subproject commit {_NEW_POINTER}\n" in diff


@pytest.mark.parametrize(
    "key,value",
    [
        ("color.diff", "always"),
        ("diff.noprefix", "true"),
        ("diff.srcPrefix", "elsewhere/"),
        ("diff.dstPrefix", "elsewhere/"),
        ("diff.context", "0"),
    ],
)
def test_release_diff_ignores_presentation_config(tmp_path, key, value):
    _release_repo(tmp_path)
    _commit_files(tmp_path, {"a.py": b"keep\nold\n"})
    _git("tag", "-f", "v1.0.0", cwd=tmp_path)
    _commit_files(tmp_path, {"a.py": b"keep\nnew\n"})
    _git("config", key, value, cwd=tmp_path)

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    diff = (tmp_path / "pr.diff").read_bytes()
    assert b"\x1b" not in diff
    assert diff.startswith(b"diff --git a/a.py b/a.py\n")
    assert b"\n keep\n-old\n+new\n" in diff
    # run_panel.sh's own added-line count.
    count = re.search(r"^ADDED=\$\((grep [^\n]*?) 2>/dev/null", _RUN_PANEL.read_text(), re.M)
    assert count
    added = subprocess.run(
        ["bash", "-c", f"DIFF_FILE=pr.diff; {count.group(1)}"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )
    assert added.stdout.strip() == "1"


def test_release_verdict_input_holds_a_file_list_over_one_argument(tmp_path):
    names = [f"d/{i:04d}-{'x' * 90}.py" for i in range(1600)] + [" lead.py", 'q"\\ \u00e9.py']
    listed = "".join(name + "\n" for name in names)
    assert len(listed.encode()) > 128 * 1024
    (tmp_path / "reviewed-files.txt").write_text(listed)
    block = re.search(
        r'^if \[\[ "\$PANEL_MODE" == "release" \]\]; then\n  sha256_file\(\).*?^fi$',
        _RUN_PANEL.read_text(),
        re.M | re.S,
    )
    assert block, "release-mode verdict-input block not found in run_panel.sh"
    harness = tmp_path / "harness.sh"
    harness.write_text(
        "set -euo pipefail\n"
        "PANEL_MODE=release; RUN_DIR=.; BASE_SHA=b; HEAD_SHA=h; RISK=MEDIUM; FLOOR=MEDIUM\n"
        "FCOUNT=0; TIER1_COUNT=0; TIER2_COUNT=0; SAMPLED=0; RATE=0\n"
        "ROSTER=(agy:correctness); DEGRADED_TOOLS=()\n"
        "mapfile -t REVIEWED < reviewed-files.txt\n" + block.group(0) + "\n"
    )

    res = subprocess.run(
        ["bash", str(harness)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )

    assert res.returncode == 0, res.stdout + res.stderr
    written = json.loads((tmp_path / "panel-release.json").read_text())
    assert written["files_reviewed"] == names


def test_release_diff_refuses_when_head_moved_after_the_pin(tmp_path):
    _release_repo(tmp_path)

    res = _run_fetch_diff(tmp_path, after_pin="git commit -q --allow-empty -m later")

    assert res.returncode == 1, res.stdout + res.stderr
    assert "differs from the pinned range" in res.stderr
    assert not (tmp_path / "pr.diff").exists()


def test_release_diff_refuses_when_the_tag_moved_after_the_pin(tmp_path):
    _release_repo(tmp_path)
    _commit_files(tmp_path, {"a.py": b"x = 1\n"})
    base = rpl.rev_parse("v1.0.0", cwd=str(tmp_path))
    moved = rpl.rev_parse("HEAD~1", cwd=str(tmp_path))
    head = rpl.rev_parse("HEAD", cwd=str(tmp_path))

    res = _run_fetch_diff(tmp_path, after_pin="git tag -f v1.0.0 HEAD~1 >/dev/null")

    assert res.returncode == 1, res.stdout + res.stderr
    assert f"derived range {moved}..{head} differs from the pinned range {base}..{head}" in (
        res.stderr
    )
    assert not (tmp_path / "pr.diff").exists()


def test_release_fetch_stops_when_prepare_refuses_beside_an_earlier_list(tmp_path):
    _release_repo(tmp_path)
    (tmp_path / "reviewed-files.txt").write_text("app.py\n")

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 1, res.stdout + res.stderr
    assert "DIE release mode: the release diff was not prepared" in res.stdout


def test_release_fetch_keeps_a_leading_space_in_a_name(tmp_path):
    _release_repo(tmp_path)
    _commit_files(tmp_path, {" lead.py": b"x = 1\n"})

    res = _run_fetch_diff(tmp_path, after_pin='trap \'printf "[%s]\\n" "${REVIEWED[@]}"\' EXIT')

    assert res.returncode == 0, res.stdout + res.stderr
    assert "[ lead.py]\n" in res.stdout


def test_release_diff_allows_an_excluded_change_elsewhere_in_the_range(tmp_path):
    _release_repo(tmp_path)
    (tmp_path / "docs" / "releases").mkdir(parents=True)
    _commit_files(tmp_path, {"docs/releases/notes.md": b"left out\n"})

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize("kind", ["blob", "head", "other-namespace", "after-pin"])
def test_release_diff_shows_the_real_content_despite_replacements(tmp_path, monkeypatch, kind):
    _release_repo(tmp_path)
    monkeypatch.delenv("GIT_NO_REPLACE_OBJECTS", raising=False)
    base = rpl.rev_parse("v1.0.0", cwd=str(tmp_path))
    head = rpl.rev_parse("HEAD", cwd=str(tmp_path))
    blob = rpl.rev_parse("HEAD:app.py", cwd=str(tmp_path))
    other = rpl.rev_parse("HEAD:README.md", cwd=str(tmp_path))
    after_pin = ""
    if kind == "blob":
        _git("replace", blob, other, cwd=tmp_path)
    elif kind == "head":
        _git("replace", head, base, cwd=tmp_path)
    elif kind == "other-namespace":
        monkeypatch.setenv("GIT_REPLACE_REF_BASE", "refs/elsewhere/")
        _git("update-ref", f"refs/elsewhere/{head}", base, cwd=tmp_path)
    else:
        after_pin = f"git replace {blob} {other}"

    res = _run_fetch_diff(tmp_path, after_pin=after_pin)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "+print('release candidate')\n" in (tmp_path / "pr.diff").read_text()


def test_release_diff_shows_the_real_content_despite_a_forged_commit_graph(tmp_path):
    _release_repo(tmp_path)
    _forge_commit_graph(tmp_path, "v1.0.0")

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "+print('release candidate')\n" in (tmp_path / "pr.diff").read_text()


def test_release_diff_is_made_despite_a_graft(tmp_path, monkeypatch):
    _release_repo(tmp_path)
    monkeypatch.delenv("GIT_GRAFT_FILE", raising=False)
    _graft_unrelated_tag(tmp_path, tmp_path / ".git" / "info" / "grafts")

    res = _run_fetch_diff(tmp_path)

    assert res.returncode == 0, res.stdout + res.stderr
    assert "+print('release candidate')\n" in (tmp_path / "pr.diff").read_text()


# --------------------------------------------------------------------------- #
# #2735 slice S1 — helpers                                                    #
# --------------------------------------------------------------------------- #
_PARENTS = ("hos", "hos/panel", "hos/panel/release")


def _verdict_text(result: str | None) -> str:
    verdict = {"verdict_reason": "PLANTED", "coverage": {"files_reviewed": 999}}
    if result:
        verdict["result"] = result
    return json.dumps(verdict)


def _runner_repo(
    root: Path,
    *,
    artifact: str | None = "{}",
    panel_exit: int = 0,
    staged: tuple[int, str | None] | None = None,
) -> Path:
    """A release tree over a stub panel. The panel leaves `panel-started` and,
    without `staged`, plants a PASS verdict. `staged` replaces compose with one
    that writes the given verdict text (or none) and exits with the given code.
    A post appends to `posts`."""
    repo = root / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    _make_release_tree(repo, panel_stub_fails=True)
    (root / "planted").write_text(_verdict_text("PASS"))
    write = ""
    if artifact is not None:
        write = f"printf '%s' '{artifact}' > \"$PANEL_RUN_DIR/panel-release.json\"\n"
    if staged is None:
        write += f'cp "{root}/planted" "$PANEL_RUN_DIR/verdict.json"\n'
    _write_exec(
        repo / "scripts" / "run_panel.sh",
        "#!/usr/bin/env bash\nset -e\n"
        f'touch "{root}/panel-started"\n{write}'
        'echo PLANTED > "$PANEL_RUN_DIR/comment-body.md"\n'
        f"exit {panel_exit}\n",
    )
    _write_exec(
        repo / "bootstrap" / "post_comment.sh",
        f'#!/usr/bin/env bash\necho posted >> "{root}/posts"\n',
    )
    if staged is not None:
        code, text = staged
        logic = repo / "scripts" / "oversight" / "release_panel_logic.py"
        logic.unlink()
        logic.write_text(
            "import os, sys\n"
            "if sys.argv[1] != 'compose':\n"
            f"    real = {str(_RELEASE_LOGIC)!r}\n"
            "    os.execv(sys.executable, [sys.executable, real, *sys.argv[1:]])\n"
            f"text = {text!r}\n"
            "if text is not None:\n"
            "    with open(sys.argv[sys.argv.index('--out-verdict') + 1], 'w') as fh:\n"
            "        fh.write(text)\n"
            f"sys.exit({code})\n"
        )
    return repo


def _run_folders(repo: Path) -> list[Path]:
    return list((repo / ".git" / "hos" / "panel" / "release").iterdir())


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _assert_refused(res: subprocess.CompletedProcess, reason: str) -> None:
    assert res.returncode == 5, res.stdout + res.stderr
    last = _last_line(res.stdout)
    assert last.startswith(f"release-panel: execute FAIL reason={reason} "), res.stdout
    assert last.endswith(" files_reviewed=0")


# --------------------------------------------------------------------------- #
# A failed compose is never read as a verdict (D6)                            #
# --------------------------------------------------------------------------- #
def _assert_compose_failed(res: subprocess.CompletedProcess, root: Path) -> None:
    _assert_refused(res, "compose-failed")
    assert "PLANTED" not in res.stdout + res.stderr
    assert res.stderr.count("compose-failed") == 1
    assert not (root / "posts").exists()


@pytest.mark.parametrize("dry_run", [["--dry-run"], []], ids=["dry-run", "post"])
def test_a_planted_verdict_is_refused_when_compose_crashes(tmp_path, dry_run):
    repo = _runner_repo(tmp_path, artifact="{not json")

    res = _run(repo, "--issue", "5", *dry_run)

    _assert_compose_failed(res, tmp_path)


@pytest.mark.parametrize("dry_run", [["--dry-run"], []], ids=["dry-run", "post"])
@pytest.mark.parametrize(
    "code, text",
    [
        (1, _verdict_text("PASS")),
        (1, _verdict_text("FAIL")),
        (0, _verdict_text("FAIL")),
        (6, _verdict_text("PASS")),
        (0, None),
        (6, None),
        (6, "not json PLANTED"),
        (6, ""),
        (6, _verdict_text(None)),
        (6, '{"result": "FAIL", "coverage": "PLANTED"}'),
    ],
    ids=[
        "pass-then-crash",
        "fail-then-crash",
        "0-fail",
        "6-pass",
        "0-missing",
        "6-missing",
        "6-not-json",
        "6-empty",
        "6-no-result",
        "6-jq-fails-later",
    ],
)
def test_a_verdict_that_does_not_match_compose_is_refused(tmp_path, code, text, dry_run):
    repo = _runner_repo(tmp_path, staged=(code, text))

    res = _run(repo, "--issue", "5", *dry_run)

    _assert_compose_failed(res, tmp_path)


@pytest.mark.parametrize("field", [".result", ".verdict_reason", ".coverage.files_reviewed"])
def test_a_verdict_field_that_jq_fails_to_read_is_refused(tmp_path, field):
    repo = _runner_repo(tmp_path, staged=(0, _verdict_text("PASS")))
    stubs = tmp_path / "bin"
    stubs.mkdir()
    # jq prints the real value and then fails, for this one field.
    _write_exec(
        stubs / "jq",
        f'#!/usr/bin/env bash\n{shutil.which("jq")} "$@"; rc=$?\n'
        f'case "$*" in *"{field}"*verdict.json*) exit 1;; esac\nexit $rc\n',
    )

    res = _run(repo, "--issue", "5", extra_path=stubs)

    _assert_compose_failed(res, tmp_path)


def test_a_panel_that_exits_non_zero_still_gives_a_posted_fail(tmp_path):
    repo = _runner_repo(tmp_path, panel_exit=1)

    res = _run(repo, "--issue", "5")

    assert res.returncode == 6, res.stdout + res.stderr
    assert "reason=panel-exit-nonzero " in _last_line(res.stdout)
    assert (tmp_path / "posts").read_text() == "posted\n"


# --------------------------------------------------------------------------- #
# The run folder (D2)                                                         #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "kwargs, code",
    [
        ({"staged": (0, _verdict_text("PASS"))}, 0),
        ({"staged": (6, _verdict_text("FAIL"))}, 6),
        ({"staged": (1, _verdict_text("FAIL"))}, 5),
        ({"artifact": None, "panel_exit": 1}, 5),
    ],
    ids=["pass", "fail", "compose-crash", "panel-crash"],
)
def test_the_run_folder_is_private_and_stays(tmp_path, kwargs, code):
    repo = _runner_repo(tmp_path, **kwargs)

    res = _run(repo, "--issue", "5", umask=0)

    assert res.returncode == code, res.stdout + res.stderr
    (run_dir,) = _run_folders(repo)
    head = rpl.rev_parse("HEAD", cwd=str(repo))
    assert re.fullmatch(rf"{head}-\d{{8}}-\d{{6}}\.\w{{6}}", run_dir.name)
    assert _mode(run_dir) == 0o700
    assert [_mode(repo / ".git" / p) for p in _PARENTS] == [0o700] * 3
    assert json.loads((run_dir / "range.json").read_text())["state"] == "OK"


@pytest.mark.parametrize("parent", _PARENTS)
def test_a_parent_open_to_others_is_closed(tmp_path, parent):
    repo = _runner_repo(tmp_path, staged=(0, _verdict_text("PASS")))
    (repo / ".git" / parent).mkdir(parents=True)
    (repo / ".git" / parent).chmod(0o777)

    res = _run(repo, "--issue", "5", umask=0)

    assert res.returncode == 0, res.stdout + res.stderr
    assert [_mode(repo / ".git" / p) & 0o022 for p in _PARENTS] == [0] * 3


@pytest.mark.parametrize("parent", _PARENTS)
def test_a_linked_parent_stops_the_run(tmp_path, parent):
    repo = _runner_repo(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = repo / ".git" / parent
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(elsewhere)

    res = _run(repo, "--issue", "5")

    _assert_refused(res, "run-dir-failed")
    assert not (tmp_path / "panel-started").exists()
    assert not list(elsewhere.iterdir())


@pytest.mark.parametrize("broken", ["rev-parse", "old-git", "mkdir", "chmod", "mktemp", "write"])
def test_a_run_folder_step_that_fails_stops_the_run(tmp_path, broken):
    repo = _runner_repo(tmp_path)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    real = {name: shutil.which(name) for name in ("git", "mktemp", "mkdir")}
    name, body = {
        "rev-parse": (
            "git",
            f'case "$*" in *--git-common-dir*) exit 1;; esac\nexec {real["git"]} "$@"\n',
        ),
        # A git without --path-format prints the option back and a relative path.
        "old-git": (
            "git",
            'case "$*" in *--git-common-dir*) echo --path-format=absolute; echo .git; exit 0;; '
            f'esac\nexec {real["git"]} "$@"\n',
        ),
        "mkdir": ("mkdir", "exit 1\n"),
        "chmod": ("chmod", "exit 1\n"),
        "mktemp": ("mktemp", "exit 1\n"),
        # A folder where range.json should go.
        "write": (
            "mktemp",
            f'd="$({real["mktemp"]} "$@")"\n{real["mkdir"]} "$d/range.json"\necho "$d"\n',
        ),
    }[broken]
    _write_exec(stubs / name, "#!/usr/bin/env bash\n" + body)

    res = _run(repo, "--issue", "5", extra_path=stubs)

    _assert_refused(res, "run-dir-failed")
    assert not (tmp_path / "panel-started").exists()
    if broken == "old-git":
        assert "git 2.31" in res.stderr


# Each stub does the real work and then reports failure, so only the
# `|| return 1` after that call can notice it.
@pytest.mark.parametrize("broken", ["rev-parse", "mkdir", "date", "mktemp", "relative-git"])
def test_a_run_folder_step_that_only_reports_failure_stops_the_run(tmp_path, broken):
    repo = _runner_repo(tmp_path)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    real = {name: shutil.which(name) for name in ("git", "mktemp", "mkdir", "date")}
    name, body = {
        "rev-parse": (
            "git",
            f'{real["git"]} "$@"; rc=$?\n'
            'case "$*" in *--git-common-dir*) exit 1;; esac\nexit $rc\n',
        ),
        "mkdir": ("mkdir", f'{real["mkdir"]} "$@"\nexit 1\n'),
        "date": ("date", f'{real["date"]} "$@"\nexit 1\n'),
        "mktemp": ("mktemp", f'{real["mktemp"]} "$@"\nexit 1\n'),
        # A relative answer that would otherwise work from the root.
        "relative-git": (
            "git",
            'case "$*" in *--git-common-dir*) echo .git; exit 0;; esac\n'
            f'exec {real["git"]} "$@"\n',
        ),
    }[broken]
    _write_exec(stubs / name, "#!/usr/bin/env bash\n" + body)

    res = _run(repo, "--issue", "5", extra_path=stubs)

    _assert_refused(res, "run-dir-failed")
    assert not (tmp_path / "panel-started").exists()


# --------------------------------------------------------------------------- #
# Whole release runs over the real panel, with stub CLIs                      #
# --------------------------------------------------------------------------- #
def _make_full_tree(repo: Path) -> None:
    _make_release_tree(repo)
    for name in ("panel_logic.py", "run_with_retry.sh", "lib"):
        (repo / "scripts" / "oversight" / name).symlink_to(_REPO_ROOT / "scripts/oversight" / name)


def _cli_stubs(root: Path) -> Path:
    """gh that accepts anything, and reviewers that find nothing. Each records
    its working directory and PANEL_RUN_DIR."""
    stubs = root / "clis"
    stubs.mkdir()
    for name in ("claude", "agy", "codex"):
        _write_exec(
            stubs / name,
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$PWD" >> "{root}/cwd.log"\n'
            f'printf "%s\\n" "$PANEL_RUN_DIR" >> "{root}/run_dir.log"\n'
            'echo \'{"risk": "MEDIUM", "findings": []}\'\n',
        )
    _write_exec(stubs / "gh", "#!/usr/bin/env bash\nexit 0\n")
    return stubs


def _full_run(
    root: Path, repo: Path, cwd: Path, stubs: Path | None = None
) -> subprocess.CompletedProcess:
    # Sampling at 100% would take a sample on every run, were release mode to.
    env = {"OVERSIGHT_SAMPLE_LOW": "100", "OVERSIGHT_SAMPLE_MED": "100"}
    env["OVERSIGHT_SAMPLE_SALT"] = ""
    stubs = stubs or _cli_stubs(root)
    return _run(repo, "--issue", "5", cwd=cwd, extra_path=stubs, env_overrides=env)


def _assert_full_pass(res: subprocess.CompletedProcess, run_dir: Path) -> None:
    assert res.returncode == 0, res.stdout + res.stderr
    assert "release-panel: execute PASS" in _last_line(res.stdout)
    panel = json.loads((run_dir / "panel-release.json").read_text())
    assert panel["effective_tier"] == "MEDIUM"
    assert panel["sqc"] == {"sampled": False, "rate": 0, "advisory": True}


@pytest.mark.parametrize("ai_local", ["absent", "linked"])
def test_a_release_run_leaves_ai_local_alone(tmp_path, ai_local):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    _make_full_tree(repo)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    if ai_local == "linked":
        (repo / ".ai-local").symlink_to(elsewhere)

    res = _full_run(tmp_path, repo, repo)

    (run_dir,) = _run_folders(repo)
    _assert_full_pass(res, run_dir)
    assert (repo / ".ai-local").exists() == (ai_local == "linked")
    assert not list(elsewhere.iterdir())


def test_a_release_run_from_a_subfolder_finishes(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    _make_full_tree(repo)
    (repo / "sub").mkdir()

    res = _full_run(tmp_path, repo, repo / "sub")

    (run_dir,) = _run_folders(repo)
    _assert_full_pass(res, run_dir)
    assert set((tmp_path / "cwd.log").read_text().splitlines()) == {str(repo)}


def test_a_release_run_from_a_linked_worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    tree = tmp_path / "tree"
    _git("worktree", "add", "-q", "--detach", str(tree), cwd=repo)
    _make_full_tree(tree)

    res = _full_run(tmp_path, tree, tmp_path)

    (run_dir,) = _run_folders(repo)
    _assert_full_pass(res, run_dir)
    assert set((tmp_path / "cwd.log").read_text().splitlines()) == {str(tree)}
    assert set((tmp_path / "run_dir.log").read_text().splitlines()) == {str(run_dir)}
    verdict = json.loads((run_dir / "verdict.json").read_text())
    assert verdict["run"]["run_dir"] == str(run_dir)


def test_verify_works_from_a_subfolder(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _make_release_tree(root, panel_stub_fails=True)
    _init_tagged_repo(root)
    _, _, body = _build_pass_body(root)
    fixture = tmp_path / "comments.ndjson"
    fixture.write_text(
        _ndjson([{"user": _AUTHOR, "created_at": "2026-01-01T00:00:01Z", "body": body}])
    )
    _write_query_issues_stub(root, fixture)
    (root / "sub").mkdir()

    res = _run(root, "--verify", "--issue", "1", "--author", _AUTHOR, cwd=root / "sub")

    assert res.returncode == 0, res.stdout + res.stderr


# --------------------------------------------------------------------------- #
# Planted Python files are not loaded (CWE-427)                               #
# --------------------------------------------------------------------------- #
def _marker_code(marker: Path) -> str:
    return f"open({str(marker)!r}, 'w').close()\n"


def test_a_release_run_does_not_load_python_planted_in_the_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    _make_full_tree(repo)
    marker = tmp_path / "loaded"
    for name in ("glob.py", "re.py"):
        (repo / name).write_text(_marker_code(marker))
    context = repo / ".claudetmp" / "oversight" / "step3-panel-context.md"
    context.parent.mkdir(parents=True)
    context.write_text("signals\n")

    res = _full_run(tmp_path, repo, repo)

    assert not marker.exists()
    (run_dir,) = _run_folders(repo)
    _assert_full_pass(res, run_dir)
    assert "Panel context: .claudetmp/oversight/step3-panel-context.md" in res.stdout


def _copied_logic_repo(repo: Path) -> Path:
    """A tagged repo with real copies of the logic and what it imports: the
    logic finds its repo root by resolving its own path, so a link would point
    back at this clone."""
    repo.mkdir()
    _init_tagged_repo(repo)
    for rel in (
        "scripts/__init__.py",
        "scripts/framework/require_human_approval.py",
        "scripts/oversight/panel_logic.py",
        "scripts/oversight/release_panel_logic.py",
        "scripts/oversight/release_panel_exclusions.txt",
    ):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_REPO_ROOT / rel, repo / rel)
    return repo / "scripts" / "oversight" / "release_panel_logic.py"


def _run_logic(repo: Path, mode: str, env: dict | None = None) -> subprocess.CompletedProcess:
    logic = repo / "scripts" / "oversight" / "release_panel_logic.py"
    args = ["--exclusions", str(logic.with_name("release_panel_exclusions.txt"))]
    if mode == "verify":
        comments = repo.parent / "comments.ndjson"
        args += ["--comments-json", str(comments), "--author", _AUTHOR]
    return subprocess.run(
        ["python3", str(logic), mode, *args, "--cwd", str(repo)],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=child_env({**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}),
        timeout=60,
    )


@pytest.mark.parametrize("mode", ["derive-range", "verify"])
def test_the_logic_does_not_load_a_stdlib_name_planted_at_the_root(tmp_path, mode):
    repo = tmp_path / "repo"
    _copied_logic_repo(repo)
    _, _, body = _build_pass_body(repo)
    (tmp_path / "comments.ndjson").write_text(
        _ndjson([{"user": _AUTHOR, "created_at": "2026-01-01T00:00:01Z", "body": body}])
    )
    marker = tmp_path / "loaded"
    (repo / "shutil.py").write_text(_marker_code(marker))

    res = _run_logic(repo, mode)

    assert not marker.exists()
    assert res.returncode == 0, res.stdout + res.stderr
    out = json.loads(res.stdout)
    assert out["state" if mode == "derive-range" else "result"] in ("OK", "PASS")


@pytest.mark.parametrize("has_matcher", [True, False], ids=["with-matcher", "without-matcher"])
def test_the_logic_refuses_another_scripts_package(tmp_path, has_matcher):
    repo = tmp_path / "repo"
    _copied_logic_repo(repo)
    marker = tmp_path / "loaded"
    other = tmp_path / "other"
    (other / "scripts").mkdir(parents=True)
    (other / "scripts" / "__init__.py").write_text(_marker_code(marker))
    if has_matcher:
        (other / "scripts" / "framework").mkdir()
        (other / "scripts" / "framework" / "require_human_approval.py").write_text(
            _marker_code(marker) + "glob_to_regex = load_globs = None\n"
        )

    res = _run_logic(repo, "derive-range", env={"PYTHONPATH": str(other)})

    assert not marker.exists()
    assert res.returncode == 1, res.stdout + res.stderr
    assert res.stdout == ""
    assert "refusing to run" in res.stderr
    assert "Traceback" not in res.stderr


# --------------------------------------------------------------------------- #
# Refusals before the panel                                                   #
# --------------------------------------------------------------------------- #
_MODES = [[], ["--verify", "--author", _AUTHOR]]


@pytest.mark.parametrize("mode", _MODES, ids=["execute", "verify"])
@pytest.mark.parametrize("missing", ["git", "repository"])
def test_no_git_or_no_repository_exits_1(tmp_path, missing, mode):
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_release_tree(repo, panel_stub_fails=True)
    env = {"GIT_CEILING_DIRECTORIES": str(tmp_path)}
    if missing == "git":
        _init_tagged_repo(repo)
        only = tmp_path / "bin"
        only.mkdir()
        for name in ("bash", "dirname", "python3", "jq"):
            (only / name).symlink_to(shutil.which(name))
        env["PATH"] = str(only)

    res = _run(repo, "--issue", "5", *mode, env_overrides=env)

    assert res.returncode == 1, res.stdout + res.stderr
    wanted = "git not found" if missing == "git" else "not a git repository"
    assert wanted in res.stderr
    assert "release-panel:" not in res.stdout


@pytest.mark.parametrize("mode", _MODES, ids=["execute", "verify"])
def test_no_tag_refusal_prints_its_remedy(tmp_path, mode):
    _init_tagged_repo(tmp_path)
    _make_release_tree(tmp_path, panel_stub_fails=True)
    (tmp_path / "a\nb.py").write_text("x\n")
    _git("add", "--", "a\nb.py", cwd=tmp_path)
    _git("commit", "-q", "-m", "newline name", cwd=tmp_path)
    _write_query_issues_fail_stub(tmp_path)

    res = _run(tmp_path, "--issue", "5", *mode)

    assert res.returncode == 3, res.stdout + res.stderr
    assert "remediation: rename the file" in res.stderr


# --------------------------------------------------------------------------- #
# run_panel.sh's own run folder, and PR mode's sample                         #
# --------------------------------------------------------------------------- #
def _run_panel(root: Path, *args: str, run_dir: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PANEL_RUN_DIR"}
    if run_dir is not None:
        env["PANEL_RUN_DIR"] = run_dir
    return subprocess.run(
        ["bash", str(_RUN_PANEL), *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=child_env(env),
        timeout=30,
    )


@pytest.mark.parametrize("run_dir", [None, "", "missing", "a-file"])
def test_release_mode_needs_an_existing_run_folder(tmp_path, monkeypatch, run_dir):
    monkeypatch.setenv("PATH", f"{_cli_stubs(tmp_path)}{os.pathsep}{os.environ['PATH']}")
    (tmp_path / "a-file").write_text("x\n")

    res = _run_panel(tmp_path, "--release-range", f"{'a' * 40}..{'b' * 40}", run_dir=run_dir)

    assert res.returncode == 1, res.stdout + res.stderr
    assert "PANEL_RUN_DIR must name an existing folder" in res.stderr
    assert not (tmp_path / ".ai-local").exists()


def test_pr_mode_keeps_its_run_folder_name(tmp_path, monkeypatch):
    stubs = _cli_stubs(tmp_path)
    # Stop at the diff, just after the run folder is made.
    _write_exec(
        stubs / "gh",
        '#!/usr/bin/env bash\ncase "$*" in *"pr diff"*) exit 1;; esac\necho abc123\n',
    )
    given = tmp_path / "given"
    given.mkdir()
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")

    res = _run_panel(tmp_path, "7", run_dir=str(given))

    assert "could not fetch diff for PR #7" in res.stderr
    (made,) = (tmp_path / ".ai-local" / "panel").iterdir()
    assert re.fullmatch(r"pr7-\d{8}-\d{6}", made.name)
    assert not list(given.iterdir())


def test_pr_mode_still_takes_and_logs_its_sample(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    _make_full_tree(repo)
    stubs = _cli_stubs(tmp_path)
    # The AI-Risk trailer is needed: without one, PR mode exits after the header.
    _write_exec(
        stubs / "gh",
        "#!/usr/bin/env bash\n"
        'case "$*" in\n'
        '  *"pr diff"*--name-only*) echo app.py ;;\n'
        '  *"pr diff"*) printf \'diff --git a/app.py b/app.py\\n--- a/app.py\\n'
        "+++ b/app.py\\n@@ -1 +1 @@\\n-a\\n+b\\n' ;;\n"
        "  *headRefOid*) echo abc123 ;;\n"
        '  *"json commits"*) echo "AI-Risk: MEDIUM" ;;\n'
        "esac\n",
    )
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("OVERSIGHT_SAMPLE_LOW", "100")
    monkeypatch.setenv("OVERSIGHT_SAMPLE_MED", "100")
    monkeypatch.setenv("OVERSIGHT_SAMPLE_SALT", "salt")

    res = subprocess.run(
        ["bash", str(repo / "scripts" / "run_panel.sh"), "--dry-run", "7"],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
        timeout=60,
    )

    assert res.returncode == 0, res.stdout + res.stderr
    entry = json.loads((repo / ".ai-local" / "panel" / "sample-log.jsonl").read_text())
    assert entry["pr"] == "7" and entry["selected"] is True
    assert "Selected for random red-team audit" in res.stdout


# --------------------------------------------------------------------------- #
# #2735 slice S2 — the parts come from prepare                                #
# --------------------------------------------------------------------------- #
def _split_repo(root: Path) -> tuple[Path, Path]:
    """A full tree whose release holds a file larger than the cap, and stubs
    whose agy records every prompt."""
    repo = root / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    _make_full_tree(repo)
    body = b"".join(b"value_%05d = 'some content here'\n" % i for i in range(3000))
    _commit_files(repo, {"big.py": body})
    stubs = _cli_stubs(root)
    _write_exec(
        stubs / "agy",
        f'#!/usr/bin/env bash\ncat >> "{root}/agy.log"\necho \'{{"findings": []}}\'\n',
    )
    return repo, stubs


def _triage_stub(stubs: Path, action: str) -> None:
    """claude runs `action` when triage calls it: after the fetch, before the split."""
    _write_exec(
        stubs / "claude",
        f'#!/usr/bin/env bash\n{action}\necho \'{{"risk": "MEDIUM", "findings": []}}\'\n',
    )


def test_a_patch_file_changed_after_the_fetch_does_not_reach_the_reviewers(tmp_path):
    repo, stubs = _split_repo(tmp_path)
    _triage_stub(stubs, 'echo "diff --git a/x b/x" > "$PANEL_RUN_DIR/pr.diff"')

    res = _full_run(tmp_path, repo, repo, stubs)

    (run_dir,) = _run_folders(repo)
    _assert_full_pass(res, run_dir)
    assert (run_dir / "pr.diff").read_text() == "diff --git a/x b/x\n"  # the change happened
    sent = (tmp_path / "agy.log").read_text()
    assert "+value_00000 = 'some content here'\n" in sent
    assert "+value_02999 = 'some content here'" in sent
    assert "diff --git a/x b/x" not in sent


def test_release_mode_without_a_manifest_stops_before_any_reviewer(tmp_path):
    repo, stubs = _split_repo(tmp_path)
    _triage_stub(stubs, 'rm -f "$PANEL_RUN_DIR/chunks/chunk-manifest.json"')

    res = _full_run(tmp_path, repo, repo, stubs)

    assert res.returncode == 5, res.stdout + res.stderr
    assert "chunk-manifest.json is missing" in res.stdout + res.stderr
    assert not (tmp_path / "agy.log").exists()


def test_a_failed_write_of_a_part_starts_no_reviewer(tmp_path):
    repo, stubs = _split_repo(tmp_path)
    logic = repo / "scripts" / "oversight" / "release_panel_logic.py"
    logic.unlink()
    logic.write_text(
        "import builtins, runpy\n"
        "real_open = builtins.open\n"
        "def failing(path, *args, **kwargs):\n"
        "    if str(path).endswith('chunk-002.diff'):\n"
        "        raise OSError(28, 'No space left on device')\n"
        "    return real_open(path, *args, **kwargs)\n"
        "builtins.open = failing\n"
        f"runpy.run_path({str(_RELEASE_LOGIC)!r}, run_name='__main__')\n"
    )

    res = _full_run(tmp_path, repo, repo, stubs)

    assert res.returncode == 5, res.stdout + res.stderr
    assert "release-panel: prepare: " in res.stderr
    assert "No space left on device" in res.stderr
    assert not (tmp_path / "agy.log").exists()
    (run_dir,) = _run_folders(repo)
    assert not list(run_dir.rglob("chunk-manifest.json"))


def test_pr_mode_splits_with_the_same_command_as_before(tmp_path):
    harness = tmp_path / "harness.sh"
    harness.write_text(
        "set -euo pipefail\n"
        "python3() { printf '%s\\n' \"$@\" > argv; }\n"
        + _shell_function("panel_chunk_diff")
        + "\nPANEL_MODE=pr; PANEL_LOGIC=logic.py; DIFF_FILE=d; CAP=9; CDIR=c\n"
        + "panel_chunk_diff\n"
    )

    res = subprocess.run(
        ["bash", str(harness)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=child_env({**os.environ}),
    )

    assert res.returncode == 0, res.stdout + res.stderr
    argv = (tmp_path / "argv").read_text().split()
    assert argv == "logic.py chunk-diff --diff d --cap 9 --out-dir c".split()


_RECORD_GIT = (
    'printf "%s %s\\n" "${GIT_NO_REPLACE_OBJECTS-unset}" "${GIT_GRAFT_FILE-unset}" >> "$LOG/env.log"\n'
    'git log -1 --format=%H >/dev/null 2>>"$LOG/hint.log" || true\n'
)


def _pr_mode_run(root: Path, repo: Path, stubs: Path) -> subprocess.CompletedProcess:
    _write_exec(
        stubs / "gh",
        "#!/usr/bin/env bash\n" + _RECORD_GIT + 'case "$*" in\n'
        '  *"pr diff"*--name-only*) echo app.py ;;\n'
        '  *"pr diff"*) printf \'diff --git a/app.py b/app.py\\n--- a/app.py\\n'
        "+++ b/app.py\\n@@ -1 +1 @@\\n-a\\n+b\\n' ;;\n"
        "  *headRefOid*) echo abc123 ;;\n"
        '  *"json commits"*) echo "AI-Risk: MEDIUM" ;;\n'
        "esac\n",
    )
    return subprocess.run(
        ["bash", str(repo / "scripts" / "run_panel.sh"), "--dry-run", "--no-sample", "7"],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=child_env({**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}"}),
        timeout=60,
    )


@pytest.mark.parametrize("mode", ["release", "pr"])
def test_processes_the_panel_starts_read_real_objects_and_see_no_hint(tmp_path, monkeypatch, mode):
    monkeypatch.delenv("GIT_NO_REPLACE_OBJECTS", raising=False)
    monkeypatch.delenv("GIT_GRAFT_FILE", raising=False)
    monkeypatch.setenv("LOG", str(tmp_path))
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_tagged_repo(repo)
    _make_full_tree(repo)
    ip_check = repo / "scripts" / "oversight" / "validators" / "ip_check.py"
    ip_check.parent.mkdir()
    ip_check.write_text(
        "import os, subprocess\n"
        f"subprocess.run(['bash', '-c', {_RECORD_GIT!r}], check=True)\n"
        "open(os.environ['LOG'] + '/ip_check.ran', 'w').close()\n"
        "print('{\"findings\": []}')\n"
    )
    stubs = _cli_stubs(tmp_path)
    _triage_stub(stubs, _RECORD_GIT)

    if mode == "release":
        res = _full_run(tmp_path, repo, repo, stubs)
    else:
        res = _pr_mode_run(tmp_path, repo, stubs)

    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "ip_check.ran").exists()
    assert (tmp_path / "hint.log").read_text() == ""
    assert set((tmp_path / "env.log").read_text().splitlines()) == {"1 /dev/null/none"}
