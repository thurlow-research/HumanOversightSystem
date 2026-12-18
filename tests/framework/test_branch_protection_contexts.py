"""Regression guard for the #737 status-check context mismatch.

GitHub reports a Actions check's status-check *context* under the job's `name:`
field. Branch protection (scripts/framework/setup_branch_protection.sh) requires
a fixed set of contexts. If a required context has no producing workflow job
whose `name:` matches it exactly, that context stays permanently "expected" and
every merge returns HTTP 405 — while the gates themselves run green. That is the
exact failure #737 documents (overseer AUTO_MERGE never completes; all PRs
silently human-merged).

These tests make that drift fail in the inner loop instead of at merge time:
every required context must be produced by some workflow job, by exact name.

#1981: the script ships to consumers, so its literal ("core") list may only
hold contexts whose producing workflow also ships. HOS-repo-only contexts live
in scripts/framework/hos_required_contexts.txt, which never ships.
"""

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from tests.tmp_hygiene import child_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FRAMEWORK_DIR = _REPO_ROOT / "scripts" / "framework"
_SETUP_SCRIPT = _FRAMEWORK_DIR / "setup_branch_protection.sh"
_HOS_CONTEXTS_FILE = _FRAMEWORK_DIR / "hos_required_contexts.txt"
_CONSUMER_FILES = _FRAMEWORK_DIR / "framework_consumer_files.txt"
_INSTALLER = _REPO_ROOT / "bootstrap" / "hos_install.sh"
_WORKFLOWS_DIR = _REPO_ROOT / ".github" / "workflows"
_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_INVENTORY_DOC = _REPO_ROOT / "docs" / "CI-EXECUTION-INVENTORY.md"
_INVENTORY_JOB_RE = re.compile(r"\(job: `([^`]+)`\)")


def _core_contexts() -> list[str]:
    """Extract the literal required_status_checks.contexts from the setup script."""
    text = _SETUP_SCRIPT.read_text(encoding="utf-8")
    # The payload is a JSON heredoc; grab the contexts array line.
    m = re.search(r'"contexts"\s*:\s*\[([^\]]*)\]', text)
    assert m, "could not find required_status_checks.contexts in setup_branch_protection.sh"
    return re.findall(r'"([^"]+)"', m.group(1))


def _parse_context_lines(text: str) -> list[str]:
    """Non-blank, non-comment lines, stripped (the script's own parsing rules)."""
    lines = (line.strip() for line in text.splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _hos_only_contexts() -> list[str]:
    """Names from hos_required_contexts.txt (HOS-repo-only; absent in consumers)."""
    return _parse_context_lines(_HOS_CONTEXTS_FILE.read_text(encoding="utf-8"))


def _required_contexts() -> list[str]:
    """Every context the script can require in the HOS repo: core + HOS-only."""
    return _core_contexts() + _hos_only_contexts()


def _consumer_shipped_paths() -> set[str]:
    return set(_parse_context_lines(_CONSUMER_FILES.read_text(encoding="utf-8")))


def _workflow_job_names() -> dict[str, str]:
    """Map every workflow job's reported check context (its `name:`) -> source file."""
    names: dict[str, str] = {}
    for wf in sorted(_WORKFLOWS_DIR.glob("*.yml")):
        data = yaml.safe_load(wf.read_text(encoding="utf-8"))
        for job_id, job in (data.get("jobs") or {}).items():
            # GitHub uses `name:` as the check context; absent name falls back
            # to the job id.
            context = (job or {}).get("name", job_id)
            names[context] = wf.name
    return names


def test_every_core_context_is_produced_by_a_consumer_shipped_workflow():
    """#1981: the literal list ships to consumers, so each of its contexts must be
    produced by a workflow that ships too — else a consumer's PRs wait forever
    on a check nothing in their repo produces (#737)."""
    produced = _workflow_job_names()
    shipped = _consumer_shipped_paths()
    unshipped = {}
    for ctx in _core_contexts():
        wf = produced.get(ctx)
        if wf is None or f".github/workflows/{wf}" not in shipped:
            unshipped[ctx] = wf
    assert not unshipped, (
        f"Core required context(s) {unshipped} have no producing workflow listed "
        "in scripts/framework/framework_consumer_files.txt. Consumers running "
        "setup_branch_protection.sh would be blocked on checks that never report "
        "(#1981, #737). Move HOS-only contexts to hos_required_contexts.txt."
    )


def test_hos_contexts_file_is_not_shipped_to_consumers():
    """T-RP-09: the HOS-only file must stay out of the consumer manifest + installer."""
    rel = "scripts/framework/hos_required_contexts.txt"
    assert (
        rel not in _consumer_shipped_paths()
    ), f"{rel} must not be in framework_consumer_files.txt (#1981)"
    assert "hos_required_contexts" not in _INSTALLER.read_text(encoding="utf-8")


def test_hos_contexts_file_format():
    """Every entry matches the name pattern, is unique, and is disjoint from core."""
    hos = _hos_only_contexts()
    assert hos, "hos_required_contexts.txt declares no contexts"
    bad = [c for c in hos if not _NAME_RE.match(c)]
    assert not bad, f"invalid context names in hos_required_contexts.txt: {bad}"
    assert len(hos) == len(set(hos)), "duplicate names in hos_required_contexts.txt"
    overlap = set(hos) & set(_core_contexts())
    assert not overlap, f"contexts in both core list and hos file: {sorted(overlap)}"


def test_setup_script_exists():
    assert _SETUP_SCRIPT.is_file(), f"missing {_SETUP_SCRIPT}"


_HOS_EFFECTIVE_CONTEXTS = (
    "require-overseer-approval",
    "require-human-approval",
    "require-tier-ceiling",
    "tests",
    "oversight-gate-repo-scoped",
    "oversight-validator-python",
    "oversight-validator-migration",
    "oversight-validator-shell",
    "oversight-validator-diff-size",
    "oversight-gate-lint",
    "oversight-gate-type-check",
    "install-refs-check",
)


def test_hos_effective_required_contexts_are_pinned():
    """Pin the HOS repo's exact effective required-context list, in order.

    Removing or adding a required context must be a deliberate edit of
    _HOS_EFFECTIVE_CONTEXTS too (#1981), so a silent drop (weaker protection)
    or add (possible #737 deadlock) fails here. #1542 PR 2 will append
    sandbox-detector / sandbox-coverage to this tuple.
    """
    assert tuple(_core_contexts() + _hos_only_contexts()) == _HOS_EFFECTIVE_CONTEXTS


def test_required_contexts_are_nonempty():
    contexts = _required_contexts()
    assert contexts, "branch protection declares no required status checks"


def test_every_required_context_has_a_producing_job():
    """Each required context MUST be produced by a workflow job of the same name.

    A required context with no producer is the #737 failure: it stays
    permanently 'expected' and blocks every merge while looking green.
    """
    contexts = _required_contexts()
    produced = _workflow_job_names()
    missing = [c for c in contexts if c not in produced]
    assert not missing, (
        f"Required status-check context(s) {missing} have no producing workflow "
        f"job (by exact `name:`). Produced contexts: {sorted(produced)}. "
        "This is the #737 failure mode — reconcile the job `name:` in "
        ".github/workflows/ with setup_branch_protection.sh."
    )


def test_known_gate_contexts_present():
    """The four server-side gates must be required + produced."""
    contexts = set(_required_contexts())
    produced = _workflow_job_names()
    for gate in (
        "require-overseer-approval",
        "require-human-approval",
        "require-tier-ceiling",
        "tests",
    ):
        assert gate in contexts, f"{gate} is no longer a required status check"
        assert gate in produced, f"{gate} has no producing workflow job named {gate!r}"


def test_rerun_gate_checks_not_a_required_context():
    """The rerun-gate-checks dispatcher (#1299) must NEVER be a required status
    check. It only runs on pull_request_review events, so on a PR with no
    review yet the context would sit permanently "expected" and block every
    merge — the #737 failure mode this repo has already hit once. It reruns
    EXISTING gate workflow runs rather than gating anything itself."""
    contexts = set(_required_contexts())
    assert "rerun-gate-checks" not in contexts, (
        "rerun-gate-checks must not be a required status check — it only "
        "fires on review events, so it would stay permanently 'expected' on "
        "any PR without a review yet and block every merge (#737)."
    )


def test_inventory_doc_does_not_call_required_gates_advisory():
    """#1837/#1830: a CI-EXECUTION-INVENTORY.md row whose job is a required
    context must say "required", never "advisory". A stale "advisory" row led
    two reviewers to treat a red required check as non-blocking on PR #1830.
    """
    matched: list[str] = []
    stale: list[str] = []
    required = set(_required_contexts())
    for line in _INVENTORY_DOC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        m = _INVENTORY_JOB_RE.search(cells[2])
        if not m or m.group(1) not in required:
            continue
        job = m.group(1)
        matched.append(job)
        status = cells[1].lower()
        if "advisory" in status or "required" not in status:
            stale.append(f"row {cells[0]} (job {job}): status {cells[1]!r}")
    assert "oversight-gate-lint" in matched, (
        "no inventory row matched job `oversight-gate-lint`; the doc format "
        "changed and this guard would be vacuous (#1837)"
    )
    assert not stale, (
        f"docs/CI-EXECUTION-INVENTORY.md marks required gate(s) as not required: {stale}. "
        "scripts/framework/setup_branch_protection.sh is the authority for "
        "required contexts (#1837, #1830)."
    )


# ── Behavioural tests of the script (hermetic: stub gh, no network) ───────────

_STUB_GH = """#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
if [ "$1" = "api" ] && [ "$2" = "user" ]; then
  echo "humanadmin"
  exit 0
fi
case "$*" in
  *"--method PUT"*) cat > "$GH_CAPTURE"; echo '{}' ;;
  *) echo '{}' ;;
esac
exit 0
"""


def _run_script(
    tmp_path: Path,
    hos_file: str | None,
    *args: str,
    python3_stub: str | None = None,
    extra_env: dict | None = None,
):
    """Run a copy of the script in an isolated dir with a stub gh on PATH."""
    script_dir = tmp_path / "scripts"
    script_dir.mkdir()
    shutil.copy(_SETUP_SCRIPT, script_dir / "setup_branch_protection.sh")
    (script_dir / "machine-accounts.env").write_text('BOT_ACCOUNTS="somebot[bot]"\n')
    if hos_file is not None:
        (script_dir / "hos_required_contexts.txt").write_text(hos_file)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(_STUB_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    if python3_stub is not None:
        py = bin_dir / "python3"
        py.write_text(python3_stub)
        py.chmod(py.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "gh.log"
    capture = tmp_path / "payload.json"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GH_LOG": str(log),
        "GH_CAPTURE": str(capture),
        **(extra_env or {}),
    }
    proc = subprocess.run(
        ["bash", str(script_dir / "setup_branch_protection.sh"), "owner/repo", *args],
        capture_output=True,
        text=True,
        env=child_env(env),
        timeout=60,
    )
    return proc, log, capture


_CORE = ["require-overseer-approval", "require-human-approval", "require-tier-ceiling"]


def test_script_without_hos_file_requires_only_core(tmp_path):
    proc, _, _ = _run_script(tmp_path, None, "--dry-run")
    assert proc.returncode == 0, proc.stderr
    for ctx in _CORE:
        assert ctx in proc.stdout
    assert "Required status checks (3)" in proc.stdout
    assert "hos_required_contexts.txt" not in proc.stdout


def test_script_dry_run_lists_appended_hos_contexts(tmp_path):
    proc, _, _ = _run_script(tmp_path, "# header\n\nalpha-one\r\n  beta.two  \n", "--dry-run")
    assert proc.returncode == 0, proc.stderr
    assert "Required status checks (5)" in proc.stdout
    assert "alpha-one   (from hos_required_contexts.txt)" in proc.stdout
    assert "beta.two   (from hos_required_contexts.txt)" in proc.stdout


def test_script_payload_is_core_then_file_names_in_order(tmp_path):
    proc, _, capture = _run_script(tmp_path, "alpha-one\nbeta.two\n")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(capture.read_text())
    assert payload["required_status_checks"]["contexts"] == _CORE + ["alpha-one", "beta.two"]


def test_help_prints_exactly_the_header_block(tmp_path):
    proc, _, _ = _run_script(tmp_path, None, "--help")
    assert proc.returncode == 0, proc.stderr
    assert "Restrictions" in proc.stdout
    assert "set -euo pipefail" not in proc.stdout


@pytest.mark.parametrize("bad_line", ['bad"name', 'x", "y', "has space", "semi;colon"])
def test_script_rejects_invalid_context_before_any_api_call(tmp_path, bad_line):
    proc, log, capture = _run_script(tmp_path, f"good-one\n{bad_line}\n")
    assert proc.returncode != 0
    assert not log.exists() or log.read_text() == "", "gh was invoked before validation"
    assert not capture.exists()


@pytest.mark.parametrize("locale_name", ["C.UTF-8", "en_US.UTF-8"])
def test_script_rejects_non_ascii_context_under_utf8_locale(tmp_path, locale_name):
    proc, log, capture = _run_script(
        tmp_path, "good-one\ncaf\u00e9\n", extra_env={"LC_ALL": locale_name}
    )
    assert proc.returncode != 0
    assert "Invalid context name" in proc.stderr + proc.stdout
    assert not log.exists() or log.read_text() == ""
    assert not capture.exists()


@pytest.mark.parametrize("extra", [(), ("--dry-run",)])
def test_script_refuses_to_apply_when_payload_parse_fails(tmp_path, extra):
    proc, log, capture = _run_script(
        tmp_path, "alpha-one\n", *extra, python3_stub="#!/usr/bin/env bash\nexit 1\n"
    )
    assert proc.returncode != 0
    assert "not valid JSON" in proc.stderr + proc.stdout
    assert not log.exists() or "--method PUT" not in log.read_text()
    assert not capture.exists()


_INSTALL_REFS_WORKFLOW = _WORKFLOWS_DIR / "install-refs.yml"
_INNER_LOOP = _FRAMEWORK_DIR / "run_tests_inner_loop.sh"
_SHA_RE = re.compile(r"@[0-9a-f]{40}$")


def _install_refs_workflow() -> dict:
    return yaml.safe_load(_INSTALL_REFS_WORKFLOW.read_text(encoding="utf-8"))


def _workflow_triggers(data: dict) -> Any:
    # PyYAML parses the bare `on:` key as the boolean True.
    return data.get("on", data.get(True))


def _install_refs_steps() -> list:
    return _install_refs_workflow()["jobs"]["install-refs-check"]["steps"]


def test_install_refs_context_is_produced_by_its_workflow():
    """#2653: `install-refs-check` is HOS-only and produced by install-refs.yml."""
    assert "install-refs-check" in _hos_only_contexts()
    assert _workflow_job_names().get("install-refs-check") == "install-refs.yml"


def test_install_refs_workflow_always_runs():
    """No filter, condition or concurrency group can skip or cancel the required check."""
    data = _install_refs_workflow()
    trigger = _workflow_triggers(data)
    assert set(trigger) == {"pull_request"}
    assert "paths" not in trigger["pull_request"] and "paths-ignore" not in trigger["pull_request"]
    tests_trigger = _workflow_triggers(
        yaml.safe_load((_WORKFLOWS_DIR / "tests.yml").read_text(encoding="utf-8"))
    )
    assert trigger["pull_request"]["branches"] == tests_trigger["pull_request"]["branches"]
    assert "concurrency" not in data
    for job in data["jobs"].values():
        assert "concurrency" not in job and "if" not in job and "continue-on-error" not in job
        for step in job["steps"]:
            assert "if" not in step and "continue-on-error" not in step
    assert data["permissions"] == {"contents": "read"}
    job = data["jobs"]["install-refs-check"]
    assert job["name"] == "install-refs-check" and job["timeout-minutes"] == 20


def test_install_refs_workflow_provisioning_is_pinned():
    steps = _install_refs_steps()
    for step in steps:
        if "uses" in step:
            assert _SHA_RE.search(step["uses"]), f"unpinned action: {step['uses']}"
    runs = "\n".join(step.get("run", "") for step in steps)
    assert "--require-hashes" in runs and "--timeout 60" in runs
    assert "--only-binary=:all:" in runs and "--no-deps" in runs
    assert "tests/framework/install_refs/requirements.txt" in runs
    assert "scripts/oversight/requirements.txt" not in runs and "ensure_venv.sh" not in runs
    commands = [ln.strip() for ln in runs.splitlines() if "run_install_refs.py" in ln]
    assert len(commands) == 1
    assert commands[0].endswith("-I -B scripts/framework/run_install_refs.py --mode ci")
    final = steps[-1]
    assert final["timeout-minutes"] == 16, "runner step: ci timeout 900 s plus margin"
    provision = next(st for st in steps if "--require-hashes" in st.get("run", ""))
    assert provision["timeout-minutes"] == 5
    assert final["env"]["TMPDIR"] == "/ir-tmp"
    checkout = steps[0]["with"]
    assert checkout["fetch-depth"] == 0 and checkout["persist-credentials"] is False


def test_install_refs_workflow_creates_the_tmpdir_under_root_before_the_runner():
    steps = _install_refs_steps()
    creators = [i for i, st in enumerate(steps) if "sudo install -d" in st.get("run", "")]
    assert len(creators) == 1, "exactly one step creates the runner's TMPDIR"
    run = steps[creators[0]]["run"].strip()
    assert run.startswith('sudo install -d -o "$(id -u)"') and " -m 0700 " in run
    path = run.split()[-1]
    runner = next(i for i, st in enumerate(steps) if "run_install_refs.py" in st.get("run", ""))
    assert steps[runner]["env"]["TMPDIR"] == path
    assert path.startswith("/") and len(Path(path).parts) == 2, "one component under /"
    for banned in ("/home", "$RUNNER_TEMP", "${{ runner.temp }}", "/tmp", "/var/tmp"):
        assert not path.startswith(banned), banned
    provision = next(i for i, st in enumerate(steps) if "--require-hashes" in st.get("run", ""))
    assert provision < creators[0] < runner
    assert runner == len(steps) - 1


def _load_install_refs_runner():
    spec = importlib.util.spec_from_file_location(
        "run_install_refs_under_test", _FRAMEWORK_DIR / "run_install_refs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_tree(monkeypatch, runner, tree: dict) -> None:
    """tree maps directory -> (uid, mode, xattr names); os.stat/os.listxattr as the runner sees them."""

    def fake_stat(path):
        uid, mode, _ = tree[os.fspath(path)]
        return SimpleNamespace(st_uid=uid, st_mode=stat.S_IFDIR | mode)

    def fake_listxattr(path):
        return list(tree[os.fspath(path)][2])

    fake_os = SimpleNamespace(
        stat=fake_stat, listxattr=fake_listxattr, geteuid=os.geteuid, path=os.path
    )
    monkeypatch.setattr(runner, "os", fake_os)


def test_install_refs_tmpdir_predicate_hosted_runner_home_acl_and_new_path(monkeypatch):
    """The real D-TMP predicate refuses the hosted VM's ACL on /home and accepts /ir-tmp."""
    runner = _load_install_refs_runner()
    me = os.geteuid()
    acl = ["system.posix_acl_access"]
    old = {
        "/": (0, 0o755, []),
        "/home": (0, 0o755, acl),
        "/home/runner": (me, 0o755, []),
        "/home/runner/work": (me, 0o755, []),
        "/home/runner/work/_temp": (me, 0o755, []),
        "/home/runner/work/_temp/ir-tmp": (me, 0o700, []),
    }
    _fake_tree(monkeypatch, runner, old)
    assert runner.trusted_base_failure("/home/runner/work/_temp/ir-tmp") == "/home (extended ACL)"
    new = {"/": (0, 0o755, []), "/ir-tmp": (me, 0o700, [])}
    _fake_tree(monkeypatch, runner, new)
    assert runner.trusted_base_failure("/ir-tmp") is None


def test_install_refs_tmpdir_predicate_refuses_writable_and_foreign_owned_ancestors(monkeypatch):
    """The /ir-tmp ancestry is safe only because D-TMP still refuses these; pin both."""
    runner = _load_install_refs_runner()
    me = os.geteuid()
    foreign = me + 1 if me + 1 != 0 else me + 2
    base = {"/": (0, 0o755, []), "/ir-tmp": (me, 0o700, [])}
    _fake_tree(monkeypatch, runner, base)
    assert runner.trusted_base_failure("/ir-tmp") is None
    for mode in (0o775, 0o757, 0o777):
        _fake_tree(monkeypatch, runner, {**base, "/": (0, mode, [])})
        assert runner.trusted_base_failure("/ir-tmp") == "/ (group- or other-writable)", mode
    _fake_tree(monkeypatch, runner, {**base, "/ir-tmp": (me, 0o770, [])})
    assert runner.trusted_base_failure("/ir-tmp") == "/ir-tmp (group- or other-writable)"
    _fake_tree(monkeypatch, runner, {**base, "/ir-tmp": (foreign, 0o700, [])})
    assert runner.trusted_base_failure("/ir-tmp") == f"/ir-tmp (owned by uid {foreign})"


def test_inner_loop_runs_the_protected_runner():
    text = _INNER_LOOP.read_text(encoding="utf-8")
    assert text.count('run_install_refs.py" --mode inner') == 1
    line = next(ln for ln in text.splitlines() if "--mode inner" in ln)
    assert line.strip().startswith('TMPDIR="$_ir_base" "$IR_PY" -I -B ')
    assert line.rstrip().endswith("|| _rc_ir=$?")
    assert not any("install_refs" in ln for ln in text.splitlines() if "pytest -m" in ln)
    assert '-n "${TMPDIR:-}"' in text
    assert "ensure_venv.sh" not in text and "scripts/oversight/requirements.txt" not in text
