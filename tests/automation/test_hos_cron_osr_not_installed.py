"""#2542 S1 (TD-2542-S1): an incomplete second-review runner, an absent readopt.py and an absent
cycle_log.py are loud and durable, never a silent skip.

NI-*: the overseer's not-installed path, end to end through the real launcher and helper.
AF-*: the `_audit` fallback writer (audit_log.py write) when cycle_log.py is unusable.
RP-*: the branch-reap sites when readopt.py is absent.
"""

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from tests.automation.test_hos_cron import (
    _OSR_EDIT_ISSUE_STUB,
    _OSR_FAKE_RUNNER,
    _OSR_HELPER,
    CronEnv,
    _osr_line,
    _write_exec,
)
from tests.automation.test_hos_cron_isolated_python import _commit, _init_repo, _prefix_script

REPO = Path(__file__).resolve().parents[2]
HOS_CRON = REPO / "bin" / "hos-cron"
HOS_CRON_TEXT = HOS_CRON.read_text()
EM = "—"

RUNNER = "scripts/automation/lib/overseer_second_review.py"
CLI = "scripts/automation/pr_review_cli.py"
HELPER = "bin/lib/osr_phase.py"


@pytest.fixture
def cron(tmp_path):
    env = CronEnv(tmp_path)
    yield env
    for _p in env._real_tmp_logs:
        Path(_p).unlink(missing_ok=True)


def _lift(name: str) -> str:
    m = re.search(rf"^{re.escape(name)}\(\) \{{\n.*?^\}}\n", HOS_CRON_TEXT, re.M | re.S)
    assert m, f"{name}() not found in bin/hos-cron"
    return m.group(0)


def _assign(name: str) -> str:
    m = re.search(rf"^{name}=.*$", HOS_CRON_TEXT, re.M)
    assert m, f"{name}= not found in bin/hos-cron"
    return m.group(0)


def _renderer_script(body: str, prs: str = "#101 #102", held: str = "") -> str:
    return "\n".join(
        [
            "set -euo pipefail",
            _assign("_OSR_HEADER"),
            f"_HOS_ACTIONABLE_PRS={shlex.quote(prs)}",
            f"_HOS_HELD_PRS={shlex.quote(held)}",
            _lift("_osr_phase_error_block"),
            _lift("_osr_block_valid"),
            _assign("_OSR_LINE_RE"),
            body,
        ]
    )


def _bash(script: str):
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, timeout=30, check=False
    )


def _not_installed_line(pr, verdict="pending"):
    return _osr_line(
        pr,
        head="-",
        base="-",
        tier="-",
        vendors="-",
        verdict=verdict,
        reason="not-installed",
        persisted="-",
    )


AGENT_NEEDLES = (
    # head format (delta 5)
    "the full 40-character lowercase hexadecimal SHA",
    "If `<H>` is not exactly 40 lowercase hexadecimal characters, the PR is not LOW",
    # raise glob (delta 5)
    "No file matching `pr<N>-*-raise.json` (a raise on any head of this PR)",
    # head-match carve-out (delta 2/3)
    "**Only `approve` or `not-required`, or a `reason=not-installed` line proven LOW under the "
    "rule above, continues.**",
    "A `reason=not-installed` line is the one exception to the head match: it carries `head=-`, "
    "because no review ran, and is matched to the PR by `pr` alone.",
    "A `reason=not-installed` line, matched by `pr` alone, counts as a `not-required` line whose "
    "`vendors` covers the tier only for a PR proven LOW under the rule above; for any other PR "
    "it never permits `APPROVE`.",
)
AGENT_GONE = (
    "`pr<N>-<H>-raise.json`",
    "**Only `approve` or `not-required` continues.**",
)
DELTA_AGENT_NEEDLES = (
    "The PR can be LOW only if its base ref (`base.ref`) is the repository's default branch and "
    "`<B>` is exactly 40 lowercase hexadecimal characters",
    "A LOW verdict without all three quotes is not LOW",
    # delta 7: where base.ref and the default branch come from
    "Read `base.ref` from the PR's GitHub API record and the default branch from the "
    "repository's GitHub API record (`default_branch`), never from the PR's title, body, "
    "comments or any other PR text.",
)
STEP1_NEEDLES = (
    "Only `approve` or `not-required` for the head under review, or a `reason=not-installed` "
    "line for a PR proven LOW under `overseer.md` step 4a, lets a PR go on to step 4d, the "
    "matrix and step 6; a `reason=not-installed` line carries `head=-` and is matched to the "
    "PR by `pr` alone, not by head.",
    "With `verdict=skipped-held`, post nothing and change no label",
    "Only a `verdict=pending` line for a PR proven LOW",
    "any raise record for the PR on any head",
    "full 40-character lowercase hexadecimal SHA, never abbreviated",
)
STEP1_GONE = ("for the head under review lets a PR go on to step 4d",)
DELTA_STEP1_NEEDLES = (
    "unless its base ref is the repository's default branch",
    "a LOW verdict without all three quotes is handled as MEDIUM or above",
    # delta 7
    "Read the base ref from the PR's GitHub API record and the default branch from the "
    "repository's GitHub API record, never from PR text.",
)


def _overseer_core() -> str:
    agent = (REPO / ".claude/agents/overseer.md").read_text()
    return agent.split("<!-- HOS:CORE:START -->", 1)[1].split("<!-- HOS:CORE:END -->", 1)[0]


def _step1() -> str:
    text = (REPO / "bootstrap/overseer-cron-prompt.md").read_text()
    return text.split("**Step 1 — Review open PRs:**", 1)[1].split("**Merge on a designated", 1)[0]


def _assert_skipped_held_first(text: str) -> None:
    """The held rule is checked before any tier is established or any PR is routed."""
    held = text.index("With `verdict=skipped-held`, post nothing and change no label")
    pending = text.index("With `verdict=pending`, establish the tier")
    routed = text.index("route the PR to a human")
    assert held < pending < routed


class Ov:
    """An overseer clone with a complete second-review runner; `remove`/`restore` break it."""

    PRS = "101"

    def __init__(self, cron: CronEnv, *, cycle_log: bool = True):
        self.cron = cron
        cron.install_cycle_log()
        if not cycle_log:
            (cron.repo / "scripts/automation/lib/cycle_log.py").unlink()
        runner = cron.repo / RUNNER
        runner.parent.mkdir(parents=True, exist_ok=True)
        runner.write_text(_OSR_FAKE_RUNNER)
        (cron.repo / CLI).write_text("# stub\n")
        untracked = cron.repo / "scripts/automation/lib/untracked_code.py"
        untracked.write_text((REPO / "scripts/automation/lib/untracked_code.py").read_text())
        _write_exec(cron.repo / "bootstrap" / "edit_issue.sh", _OSR_EDIT_ISSUE_STUB)
        # The real prompt text, so NI-10 can see what the model is told.
        cron.prompt_file("overseer").write_text(
            (REPO / "bootstrap/overseer-cron-prompt.md").read_text()
        )
        cron.git_init_synced_main()
        with (cron.home / ".gitconfig").open("a") as fh:
            fh.write("[user]\n\tuseConfigOnly = true\n")
        for key, val in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "-C", str(cron.repo), "config", key, val], check=True)
        self.ctl = cron.repo / ".fake_osr"
        self.ctl.mkdir()
        self.stdin = cron.capture_claude_stdin()
        self.launcher = cron.copy_launcher(with_lib=True)
        self.restore(HELPER)

    def _path(self, rel: str) -> Path:
        if rel == HELPER:
            return self.launcher.parent / "lib" / "osr_phase.py"
        return self.cron.repo / rel

    def remove(self, *rels: str) -> None:
        for rel in rels:
            self._path(rel).unlink()

    def restore(self, rel: str) -> None:
        path = self._path(rel)
        if rel == HELPER:
            path.write_text(_OSR_HELPER.read_text())
        elif rel == RUNNER:
            path.write_text(_OSR_FAKE_RUNNER)
        else:
            path.write_text("# stub\n")

    def cycle(self, *, prs=None, labels="", **env):
        overrides = {"HOS_TEST_OPEN_PR_NUMS": prs or self.PRS, **env}
        if labels:
            overrides["HOS_TEST_PR_LABELS"] = labels
        return self.cron.run(role="overseer", env_overrides=overrides, launcher=self.launcher)

    def prompt(self) -> str:
        return self.stdin.read_text()

    def block(self) -> list:
        text = self.prompt()
        header = "[hos-cron overseer second review (#2357)]"
        assert header in text, text
        return text[text.index(header) :].split("\n---\n", 1)[0].splitlines()

    def calls(self) -> list:
        path = self.ctl / "calls.log"
        return path.read_text().splitlines() if path.exists() else []

    def edits_exist(self) -> bool:
        return (self.ctl / "edit.log").exists()

    @property
    def record(self) -> Path:
        return self.cron.state / "osr-not-installed" / "hos"

    def events(self, event="cycle-osr-not-installed") -> list:
        return [r for r in self.cron.audit_records(event) if r["event"] == event]


@pytest.fixture
def ov(cron):
    return Ov(cron)


def _warn(missing: str, n: int = 1) -> str:
    return (
        f"WARN: osr phase NOT INSTALLED {EM} missing {missing}; "
        f"{n} actionable PR(s) have no second review this cycle"
    )


def _kv(path: Path) -> dict:
    return dict(line.split("=", 1) for line in path.read_text().splitlines())


# ── NI-01..04: the completeness check ────────────────────────────────────────────────────
class TestNotInstalled:
    @pytest.mark.parametrize("missing", [RUNNER, CLI, HELPER], ids=["runner", "cli", "helper"])
    def test_ni_01_03_each_file_absent_in_turn(self, ov, missing, tmp_path):
        ov.remove(missing)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert _warn(missing) in r.stderr
        assert "routed to a human" not in r.stderr
        assert "osr phase skipped" not in r.stderr
        assert ov.block() == [
            "[hos-cron overseer second review (#2357)]",
            _not_installed_line(101),
        ]
        block_file = tmp_path / "block.txt"
        block_file.write_text("\n".join(ov.block()) + "\n---\n")
        check = _bash(_renderer_script(f"_osr_block_valid {shlex.quote(str(block_file))} 1"))
        assert check.returncode == 0, check.stderr
        assert ov.calls() == []
        assert not ov.edits_exist()
        assert not (ov.cron.state / "osr-phase" / "hos" / "phase-aborts").exists()
        assert ov.cron.claude_ran()

    def test_ni_04_all_absent_lists_all_three_in_fixed_order(self, ov):
        ov.remove(HELPER, CLI, RUNNER)
        r = ov.cycle(prs="101 102")
        assert r.returncode == 0, r.stdout + r.stderr
        assert _warn(f"{RUNNER},{CLI},{HELPER}", 2) in r.stderr

    def test_ni_05_event(self, ov):
        ov.remove(CLI)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        (rec,) = ov.events()
        assert rec["missing"] == CLI
        assert rec["prs"] == "#101"
        assert rec["role"] == "overseer"
        assert rec["project"] == "hos"
        assert rec["cycle_id"].startswith("overseer-hos-")

    def test_ni_06_state_lifecycle(self, ov):
        ov.remove(CLI)
        assert ov.cycle().returncode == 0
        assert ov.record.parent.stat().st_mode & 0o777 == 0o700
        assert ov.record.stat().st_mode & 0o777 == 0o600
        assert [ln.split("=")[0] for ln in ov.record.read_text().splitlines()] == [
            "first_seen",
            "last_seen",
            "count",
            "cycle_id",
            "missing",
            "prs",
        ]
        first = _kv(ov.record)
        assert first["count"] == "1" and first["first_seen"] == first["last_seen"]
        assert first["missing"] == CLI and first["prs"] == "#101"
        assert ov.cycle().returncode == 0
        second = _kv(ov.record)
        assert second["count"] == "2" and second["first_seen"] == first["first_seen"]
        ov.restore(CLI)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not ov.record.exists()
        assert "osr phase NOT INSTALLED" not in r.stderr
        assert "reason=not-installed" not in "\n".join(ov.block())
        assert ov.calls(), "the real phase ran the runner once it was complete"
        # Recovery signal: exactly one cleared event, carrying who and which cycle cleared it.
        (cleared,) = ov.events("cycle-osr-not-installed-cleared")
        assert cleared["role"] == "overseer" and cleared["project"] == "hos"
        assert cleared["cycle_id"].startswith("overseer-hos-")
        # A further healthy cycle has no record to clear, so it emits nothing more.
        assert ov.cycle().returncode == 0
        assert len(ov.events("cycle-osr-not-installed-cleared")) == 1
        assert len(ov.events()) == 2

    @pytest.mark.parametrize(
        "record",
        [
            "first_seen=yesterday\ncount=$(touch /x)\nmissing=zzz\n",
            "first_seen=2020-01-01T00:00:00Z\ncount=08\n",
            "first_seen=2020-01-01T00:00:00Z\ncount=09\n",
            "first_seen=2020-01-01T00:00:00Z\ncount=007\n",
            "first_seen=unknown\ncount=3\n",
        ],
        ids=["junk", "count-08", "count-09", "count-007", "first-seen-unknown"],
    )
    def test_ni_07_malformed_prior_record_resets_the_pair(self, ov, record):
        ov.remove(CLI)
        ov.record.parent.mkdir(parents=True)
        ov.record.write_text(record)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "arithmetic" not in r.stderr and "value too great" not in r.stderr
        got = _kv(ov.record)
        # Both fields reset together: a good first_seen is never kept next to a rejected count.
        assert got["count"] == "1" and got["first_seen"] == got["last_seen"]
        assert got["first_seen"] != "2020-01-01T00:00:00Z"
        assert got["missing"] == CLI

    def test_ni_07_symlinked_prior_record_is_replaced_not_followed(self, ov, tmp_path):
        ov.remove(CLI)
        target = tmp_path / "victim.txt"
        target.write_text("first_seen=2020-01-01T00:00:00Z\ncount=41\n")
        ov.record.parent.mkdir(parents=True)
        ov.record.symlink_to(target)
        assert ov.cycle().returncode == 0
        assert target.read_text() == "first_seen=2020-01-01T00:00:00Z\ncount=41\n"
        assert not ov.record.is_symlink()
        assert _kv(ov.record)["count"] == "1"

    def test_ni_08_unwritable_state_never_ends_the_cycle(self, ov):
        ov.remove(CLI)
        ov.record.parent.parent.mkdir(parents=True, exist_ok=True)
        (ov.cron.state / "osr-not-installed").write_text("i am a file\n")
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "WARN: could not write the osr-not-installed record" in r.stderr
        assert "; left unchanged" in r.stderr
        assert ov.cron.claude_ran()
        assert len(ov.events()) == 1
        assert ov.block()[1] == _not_installed_line(101)

    def test_ni_09_held_pr_renders_skipped_held(self, ov):
        ov.remove(CLI)
        r = ov.cycle(labels="needs-human")
        assert r.returncode == 0, r.stdout + r.stderr
        line = ov.block()[1]
        assert line == _not_installed_line(101, verdict="skipped-held")
        assert "verdict=skipped-held reason=not-installed" in line

    def test_ni_10_prompt_carries_block_and_guidance(self, ov):
        ov.remove(CLI)
        assert ov.cycle().returncode == 0
        text = ov.prompt()
        assert "reason=not-installed" in text
        assert "second review not installed" in text
        assert "A `reason=not-installed` line means the second review is not installed" in text
        for needle in STEP1_NEEDLES:
            assert needle in text, needle
        for gone in STEP1_GONE:
            assert gone not in text, gone
        _assert_skipped_held_first(text)

    def test_ni_10_static_agent_and_launcher_text(self):
        core = _overseer_core()
        for needle in (
            "**`reason=not-installed`:**",
            "**not installed**",
            "`verdict=skipped-held`",
            "main checkout",
            "python3 scripts/oversight/change_classifier.py --tier-floor --base <B> --head <H>",
            "`tier_floor` field is exactly `LOW`",
            "git log --format=%B <B>..<H>",
            "`AI-Risk:`",
            "fail closed",
            "second review not installed",
            "needs-human could not be applied",
            "do not retry it this cycle",
            "Handle the head under the MEDIUM-or-above bullet instead",
            *AGENT_NEEDLES,
        ):
            assert needle in core, needle
        for gone in AGENT_GONE:
            assert gone not in core, gone
        assert "osr phase skipped" not in HOS_CRON_TEXT

    def test_ni_10_static_step1_text(self):
        step1 = _step1()
        for needle in STEP1_NEEDLES:
            assert needle in step1, needle
        for gone in STEP1_GONE:
            assert gone not in step1, gone
        _assert_skipped_held_first(step1)

    def test_ni_10b_delta_6_and_7_needles_static_and_in_the_prompt(self, ov):
        core = _overseer_core()
        for needle in DELTA_AGENT_NEEDLES:
            assert needle in core, needle
        assert "cite in the verdict the classifier's `tier_floor` output" not in core
        step1 = _step1()
        for needle in DELTA_STEP1_NEEDLES:
            assert needle in step1, needle
        ov.remove(CLI)
        assert ov.cycle().returncode == 0
        for needle in DELTA_STEP1_NEEDLES:
            assert needle in ov.prompt(), needle

    def test_ni_11_renderer_default_bytes_and_not_installed_lines(self):
        phase_error = (
            "[hos-cron overseer second review (#2357)]\n"
            "OSR pr=#101 head=- base=- tier=- vendors=- verdict=pending reason=phase-error "
            "findings_file=- reused=false persisted=- count=- last_reason=- label=-\n"
            "OSR pr=#102 head=- base=- tier=- vendors=- verdict=pending reason=phase-error "
            "findings_file=- reused=false persisted=- count=- last_reason=- label=-\n---\n"
        )
        for args in ("", " phase-error", " bogus"):
            out = _bash(_renderer_script(f"_osr_phase_error_block{args}", held="102"))
            assert out.returncode == 0, out.stderr
            assert out.stdout == phase_error
        out = _bash(_renderer_script("_osr_phase_error_block not-installed", held="102"))
        assert out.returncode == 0, out.stderr
        lines = out.stdout.splitlines()
        assert lines[1] == _not_installed_line(101)
        assert lines[2] == _not_installed_line(102, verdict="skipped-held")
        regex = re.compile(
            re.search(r"^_OSR_LINE_RE='(.*)'$", HOS_CRON_TEXT, re.M).group(1).replace("[+]", "\\+")
        )
        assert all(regex.match(ln) for ln in lines[1:3])
        # No review ran, so a not-installed line never carries a head to match on.
        assert all(re.search(r" head=- base=- ", ln) for ln in lines[1:3])

    def test_ni_12_worker_role_logs_no_osr_signal(self, ov):
        ov.remove(CLI)
        r = ov.cron.run(
            role="worker", env_overrides={"HOS_TEST_OPEN_PR_NUMS": "101"}, launcher=ov.launcher
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "osr phase" not in r.stderr and "osr phase" not in r.stdout
        assert ov.events() == []
        assert not ov.record.exists()


# ── AF-*: the _audit fallback writer ─────────────────────────────────────────────────────
def _audit_root(tmp_path: Path, *, cycle_log: str, audit_log: str) -> Path:
    """`cycle_log` / `audit_log`: tracked, untracked or absent."""
    root = tmp_path / "root"
    (root / "audit").mkdir(parents=True)
    _init_repo(root)
    tracked = []
    for rel, mode in (
        ("scripts/automation/lib/cycle_log.py", cycle_log),
        ("scripts/oversight/lib/audit_log.py", audit_log),
    ):
        if mode == "absent":
            continue
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text((REPO / rel).read_text())
        if mode == "tracked":
            tracked.append(rel)
    (root / "README").write_text("x\n")
    _commit(root, "README", *tracked)
    return root


def _call_audit(root: Path, args: str, *, strict: bool = True, path_prefix: Path | None = None):
    prelude = "set -euo pipefail\n" if strict else ""
    script = "\n".join(
        [
            _prefix_script(root),
            prelude,
            "LOG_PREFIX='[t]'",
            "_HOS_PYMOD_DROP_WARNED=0",
            _lift("_audit"),
            args,
            "echo done-rc=$?",
        ]
    )
    path = os.environ["PATH"] if path_prefix is None else f"{path_prefix}:{os.environ['PATH']}"
    env = {"PATH": path, "REPO_ROOT": str(root)}
    return subprocess.run(
        ["bash", "-c", script],
        cwd=root.parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _records(root: Path, event: str) -> list:
    files = sorted((root / "audit" / "log").rglob(f"*-{event}-*.json"))
    return [json.loads(f.read_text()) for f in files]


class TestAuditFallback:
    def test_af_01_cycle_log_absent_fallback_lands_events(self, cron):
        ov = Ov(cron, cycle_log=False)
        ov.remove(CLI)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        (rec,) = ov.events()
        assert rec["missing"] == CLI and rec["prs"] == "#101"
        assert ov.events("cycle-start"), "cycle-start must land through the fallback too"
        assert "dropped" not in r.stderr
        # The incomplete install is visible even apart from the not-installed event, once.
        assert r.stderr.count("written by the fallback audit writer") == 1

    def test_af_02_cycle_log_untracked_one_record_per_event(self, tmp_path):
        root = _audit_root(tmp_path, cycle_log="untracked", audit_log="tracked")
        r = _call_audit(root, "_audit cycle-e2e-probe pr=7")
        assert r.returncode == 0, r.stderr
        recs = _records(root, "cycle-e2e-probe")
        assert len(recs) == 1 and recs[0]["pr"] == 7
        assert r.stderr.splitlines() == [
            "[t] WARN: audit event cycle-e2e-probe written by the fallback audit writer "
            "(scripts/automation/lib/cycle_log.py unusable)"
        ]

    def test_af_02b_fallback_signal_is_once_per_anchor_and_absent_on_the_primary(self, tmp_path):
        root = _audit_root(tmp_path / "f", cycle_log="untracked", audit_log="tracked")
        r = _call_audit(root, "_audit e1\n_audit e2\n_audit e3")
        assert r.returncode == 0, r.stderr
        assert r.stderr.count("written by the fallback audit writer") == 1
        assert len(_records(root, "e2")) == 1
        primary = _audit_root(tmp_path / "p", cycle_log="tracked", audit_log="tracked")
        r = _call_audit(primary, "_audit e1")
        assert r.returncode == 0 and r.stderr == ""

    def test_af_03_field_parity_with_cycle_log(self, tmp_path):
        argv = "e pr=42 note=hello 'quoted=a b' flag role=overseer"
        primary = _audit_root(tmp_path / "a", cycle_log="tracked", audit_log="tracked")
        fallback = _audit_root(tmp_path / "b", cycle_log="absent", audit_log="tracked")
        for root in (primary, fallback):
            r = _call_audit(root, f"_audit {argv}")
            assert r.returncode == 0, r.stderr
        (a,) = _records(primary, "e")
        (b,) = _records(fallback, "e")
        a.pop("timestamp")
        b.pop("timestamp")
        assert a == b
        assert b["pr"] == 42 and b["flag"] is True and b["quoted"] == "a b"
        assert b["role"] == "overseer"

    def test_af_03_default_role_matches_cycle_log(self, tmp_path):
        root = _audit_root(tmp_path, cycle_log="absent", audit_log="tracked")
        assert _call_audit(root, "_audit e").returncode == 0
        assert _records(root, "e")[0]["role"] == "worker"

    @pytest.mark.parametrize("bad", ["event=x", "event=", "event"], ids=["kv", "empty-kv", "bare"])
    def test_af_03_an_event_key_fails_in_both_writers(self, tmp_path, bad):
        # Both writers are present, so each one is exercised: cycle_log raises TypeError and
        # the fallback builder refuses, so nothing lands and the drop is reported once.
        root = _audit_root(tmp_path, cycle_log="tracked", audit_log="tracked")
        r = _call_audit(root, f"_audit e pr=42 {bad}")
        assert r.returncode == 0, r.stderr
        assert "done-rc=0" in r.stdout
        assert list((root / "audit").rglob("*.json")) == []
        assert "dropped (no audit writer succeeded)" in r.stderr

    @pytest.mark.parametrize(
        "argv",
        [["e", "pr=42", "event=x"], ["e", "pr=42", "event="], ["e", "pr=42", "event"], []],
        ids=["kv", "empty-kv", "bare", "empty-argv"],
    )
    def test_af_03_the_builder_rejects_with_no_output(self, argv):
        gen = re.search(r"python3 -I -c '(.*?)' \"\$event\"", _lift("_audit"), re.S).group(1)
        r = subprocess.run(
            ["python3", "-I", "-c", gen, *argv],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert r.returncode != 0 and r.stdout == ""

    def test_af_03_the_builder_accepts_a_value_containing_event(self):
        gen = re.search(r"python3 -I -c '(.*?)' \"\$event\"", _lift("_audit"), re.S).group(1)
        r = subprocess.run(
            ["python3", "-I", "-c", gen, "e", "note=event", "x=event=y"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout)["note"] == "event"

    def test_af_04_planted_json_py_never_runs_on_the_fallback_path(self, tmp_path):
        root = _audit_root(tmp_path, cycle_log="absent", audit_log="tracked")
        marker = tmp_path / "pwned"
        (root / "json.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
        r = _call_audit(root, "_audit e")
        assert r.returncode == 0, r.stderr
        assert len(_records(root, "e")) == 1
        assert not marker.exists(), "planted json.py ran during the fallback"

    def test_af_05_both_writers_fail_warn_once_rc_0(self, tmp_path):
        root = _audit_root(tmp_path, cycle_log="untracked", audit_log="untracked")
        r = _call_audit(root, "_audit e1\n_audit e2\n_audit e3")
        assert r.returncode == 0, r.stderr
        assert r.stderr.splitlines() == [
            "[t] WARN: audit event e1 dropped (no audit writer succeeded)"
        ]
        assert "done-rc=0" in r.stdout
        assert not (root / "audit" / "log").exists() or not list(
            (root / "audit" / "log").rglob("*.json")
        )

    def test_af_06_write_stdout_never_reaches_the_caller(self, tmp_path):
        for cycle_log in ("tracked", "absent"):
            root = _audit_root(tmp_path / cycle_log, cycle_log=cycle_log, audit_log="tracked")
            r = _call_audit(root, "_audit e pr=1")
            assert r.returncode == 0, r.stderr
            assert r.stdout == "done-rc=0\n", r.stdout
            assert len(_records(root, "e")) == 1

    @staticmethod
    def _timeout_stub(tmp_path: Path, body: str) -> Path:
        bindir = tmp_path / "bin"
        bindir.mkdir()
        _write_exec(bindir / "timeout", "#!/bin/bash\n" + body)
        return bindir

    def test_af_07_a_timeout_is_a_writer_failure_never_a_hang_or_abort(self, tmp_path):
        bindir = self._timeout_stub(tmp_path, "cat >/dev/null 2>&1 || true\nexit 124\n")
        root = _audit_root(tmp_path / "r", cycle_log="absent", audit_log="tracked")
        r = _call_audit(root, "_audit e1\n_audit e2", path_prefix=bindir)
        assert r.returncode == 0, r.stderr
        assert "done-rc=0" in r.stdout
        assert r.stderr.splitlines() == [
            "[t] WARN: audit event e1 dropped (no audit writer succeeded)"
        ]
        assert _records(root, "e1") == []

    def test_af_08_the_fallback_stages_run_under_the_resolved_timeout(self, tmp_path):
        log = tmp_path / "timeout.log"
        bindir = self._timeout_stub(
            tmp_path, f'echo "$1 $2" >> {shlex.quote(str(log))}\nshift 2\nexec "$@"\n'
        )
        root = _audit_root(tmp_path / "r", cycle_log="absent", audit_log="tracked")
        r = _call_audit(root, "_audit e pr=1", path_prefix=bindir)
        assert r.returncode == 0, r.stderr
        assert len(_records(root, "e")) == 1
        # Both pipeline stages (the record builder and the runner) are bounded at 30s.
        assert log.read_text().splitlines() == ["--kill-after=5 30", "--kill-after=5 30"]


# ── RP-*: branch-reap not installed ──────────────────────────────────────────────────────
def _conf(cron: CronEnv, text: str) -> None:
    with (cron.home / ".config" / "hos" / "projects.conf").open("a") as fh:
        fh.write(text)


def _site(cron: CronEnv) -> list:
    return [r["site"] for r in cron.audit_records("cycle-branch-reap-not-installed")]


BRANCH_WARN = "WARN: branch reap NOT INSTALLED"


class TestBranchReapNotInstalled:
    def test_rp_01_worker_defaults_name_every_site(self, cron):
        cron.install_cycle_log()
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert (
            f"{BRANCH_WARN} {EM} scripts/automation/readopt.py is absent; skipped: "
            "reap-landed,reap-orphans,branch-counts (role=worker)"
        ) in r.stderr
        (rec,) = cron.audit_records("cycle-branch-reap-not-installed")
        assert rec["site"] == "reap-landed,reap-orphans,branch-counts"
        assert rec["role"] == "worker"
        assert rec["project"] == "hos"
        assert rec["cycle_id"].startswith("worker-hos-")

    def test_rp_02_worker_off_and_no_counts_leaves_reap_landed(self, cron):
        cron.install_cycle_log()
        r = cron.run(env_overrides={"HOS_WORKER_BRANCH_REAP": "off", "HOS_BRANCH_COUNTS": "0"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert _site(cron) == ["reap-landed"]

    def test_rp_03_overseer_off_is_silent(self, ov):
        r = ov.cycle(HOS_OVERSEER_BRANCH_REAP="off", HOS_BRANCH_COUNTS="0")
        assert r.returncode == 0, r.stdout + r.stderr
        assert BRANCH_WARN not in r.stderr
        assert _site(ov.cron) == []

    def test_rp_04_overseer_default_and_invalid_mode(self, ov):
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "skipped: reap-orphans,branch-counts (role=overseer)" in r.stderr
        assert _site(ov.cron) == ["reap-orphans,branch-counts"]
        r = ov.cycle(HOS_OVERSEER_BRANCH_REAP="bogus")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "skipped: branch-counts (role=overseer)" in r.stderr
        assert "reap-orphans" not in r.stderr.split(BRANCH_WARN)[-1]

    def test_rp_05_readopt_present_is_silent(self, cron):
        cron.install_cycle_log()
        _write_exec(
            cron.repo / "scripts" / "automation" / "readopt.py", "import sys\nsys.exit(0)\n"
        )
        r = cron.run()
        assert r.returncode == 0, r.stdout + r.stderr
        assert BRANCH_WARN not in r.stderr + r.stdout
        assert _site(cron) == []


# ── Mutation-gap tests (unit-test authority, #2542 S1) ───────────────────────────────────
class TestNotInstalledMutationGaps:
    def test_mg_held_match_is_whole_pr_number_not_substring(self):
        out = _bash(
            _renderer_script("_osr_phase_error_block not-installed", prs="#101 #1010", held="1010")
        )
        assert out.returncode == 0, out.stderr
        lines = out.stdout.splitlines()
        assert lines[1] == _not_installed_line(101)
        assert lines[2] == _not_installed_line(1010, verdict="skipped-held")

    @pytest.mark.parametrize(
        "record",
        [
            "first_seen=2020-01-01T00:00:00Z\ncount=abc\n",
            "first_seen=yesterday\ncount=7\n",
            "first_seen=2020-01-01T00:00:00Z\ncount=1234567890\n",
            "first_seen=2020-01-01T00:00:00Z\ncount=\n",
            "count=7\n",
            "first_seen=2020-01-01T00:00:00Z\n",
        ],
        ids=[
            "bad-count",
            "bad-first-seen",
            "ten-digit-count",
            "empty-count",
            "no-first",
            "no-count",
        ],
    )
    def test_mg_either_field_malformed_resets_the_whole_record(self, ov, record):
        ov.remove(CLI)
        ov.record.parent.mkdir(parents=True)
        ov.record.write_text(record)
        assert ov.cycle().returncode == 0
        got = _kv(ov.record)
        assert got["count"] == "1" and got["first_seen"] == got["last_seen"]
        assert got["first_seen"] != "2020-01-01T00:00:00Z"

    def test_mg_valid_prior_record_is_kept_and_counted(self, ov):
        ov.remove(CLI)
        ov.record.parent.mkdir(parents=True)
        ov.record.write_text("first_seen=2020-01-01T00:00:00Z\ncount=8\n")
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        got = _kv(ov.record)
        assert got["count"] == "9" and got["first_seen"] == "2020-01-01T00:00:00Z"
        assert got["last_seen"] != got["first_seen"]

    def test_mg_no_actionable_no_actionable_prs_is_silent_and_writes_nothing(self, ov):
        ov.remove(CLI)
        r = ov.cron.run(
            role="overseer", env_overrides={"HOS_TEST_OPEN_PR_NUMS": ""}, launcher=ov.launcher
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "osr phase NOT INSTALLED" not in r.stderr
        assert ov.events() == []
        assert not ov.record.exists()

    def test_mg_tier_evidence_guidance_is_pinned_in_the_agent_and_the_prompt(self, ov):
        # Mutation gaps: each sentence below is a fail-closed control on the LOW proof; deleting
        # or inverting one left every other text test green.
        core = _overseer_core()
        for needle in (
            "Never run them from the PR-head review worktree or with any file the PR changes: "
            "a PR can edit `change_classifier.py`.",
            "An absent `records/` directory means no such file exists; any other error "
            "listing it fails (c).",
            "and the highest such tier is `LOW`",
        ):
            assert needle in core, needle
        step1_needles = (
            "write `needs-human could not be applied: <reason>` in the verdict's executive "
            "summary if the label could not be applied",
            "If `bootstrap/pr_review.sh` is absent, fails or refuses that approval, do not "
            "retry it this cycle; handle the PR as MEDIUM or above instead.",
        )
        step1 = _step1()
        ov.remove(CLI)
        assert ov.cycle().returncode == 0
        prompt = ov.prompt()
        for needle in step1_needles:
            assert needle in step1, needle
            assert needle in prompt, needle

    def test_mg_record_prs_missing_record_prs_field_lists_every_actionable_pr(self, ov):
        ov.remove(CLI)
        assert ov.cycle(prs="101 102").returncode == 0
        got = _kv(ov.record)
        assert got["prs"] == "#101,#102" and got["missing"] == CLI
        assert got["cycle_id"].startswith("overseer-hos-")


# ── NI-13..15: record removal, atomic write, date fallback (delta 6) ─────────────────────
class TestRecordHardening:
    def test_ni_13_directory_at_the_record_path_never_ends_a_healthy_cycle(self, ov):
        ov.remove(CLI)
        assert ov.cycle().returncode == 0
        ov.record.unlink()
        ov.record.mkdir()
        (ov.record / "keep").write_text("x\n")
        ov.restore(CLI)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert ov.cron.claude_ran()
        assert "reason=not-installed" not in "\n".join(ov.block())
        warn = f"WARN: could not clear the osr-not-installed record {ov.record}"
        assert r.stderr.count(warn) == 1, r.stderr
        assert (ov.record / "keep").read_text() == "x\n"
        assert ov.events("cycle-osr-not-installed-cleared") == [], "a failed clear is no recovery"

    def test_ni_13_dangling_symlink_at_the_record_path_is_cleared_on_a_healthy_cycle(
        self, ov, tmp_path
    ):
        # `-e` is false for a dangling symlink, so the clear must test `-L` as well.
        ov.record.parent.mkdir(parents=True)
        ov.record.symlink_to(tmp_path / "does-not-exist")
        assert not ov.record.exists() and ov.record.is_symlink()
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert not os.path.lexists(ov.record)
        assert len(ov.events("cycle-osr-not-installed-cleared")) == 1

    def test_ni_14_directory_at_the_record_path_is_never_moved_into(self, ov):
        ov.remove(CLI)
        ov.record.mkdir(parents=True)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert f"could not write the osr-not-installed record {ov.record}; left unchanged" in (
            r.stderr
        )
        assert list(ov.record.iterdir()) == [], "mv moved the temp file into the directory"
        assert not Path(f"{ov.record}.tmp").exists()
        assert len(ov.events()) == 1 and ov.cron.claude_ran()

    def test_ni_14_planted_tmp_symlink_is_never_written_through(self, ov, tmp_path):
        ov.remove(CLI)
        victim = tmp_path / "victim.txt"
        victim.write_text("precious\n")
        ov.record.parent.mkdir(parents=True)
        Path(f"{ov.record}.tmp").symlink_to(victim)
        r = ov.cycle()
        assert r.returncode == 0, r.stdout + r.stderr
        assert victim.read_text() == "precious\n"
        assert not os.path.lexists(f"{ov.record}.tmp")
        assert _kv(ov.record)["count"] == "1"

    def test_ni_15_date_failure_falls_back_to_unknown(self):
        body = _lift("_osr_not_installed")
        assert '_now="$(date -u +%Y-%m-%dT%H:%M:%SZ)" || _now=unknown' in body
        # `unknown` must fail the first_seen check, so the next cycle resets the pair.
        assert "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$" in body


class TestBranchReapModeMatrix:
    @pytest.mark.parametrize("mode", ["on", "dry-run"])
    def test_rp_06_worker_explicit_active_modes_name_reap_orphans(self, cron, mode):
        cron.install_cycle_log()
        r = cron.run(env_overrides={"HOS_WORKER_BRANCH_REAP": mode, "HOS_BRANCH_COUNTS": "0"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert _site(cron) == ["reap-landed,reap-orphans"]

    def test_rp_07_worker_invalid_mode_counts_as_off(self, cron):
        cron.install_cycle_log()
        r = cron.run(env_overrides={"HOS_WORKER_BRANCH_REAP": "bogus", "HOS_BRANCH_COUNTS": "0"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert _site(cron) == ["reap-landed"]

    @pytest.mark.parametrize("mode", ["on", "dry-run"])
    def test_rp_08_overseer_explicit_active_modes_name_reap_orphans(self, ov, mode):
        r = ov.cycle(HOS_OVERSEER_BRANCH_REAP=mode, HOS_BRANCH_COUNTS="0")
        assert r.returncode == 0, r.stdout + r.stderr
        assert _site(ov.cron) == ["reap-orphans"]

    def test_rp_09_worker_config_file_mode_is_honoured(self, cron):
        cron.install_cycle_log()
        _conf(cron, "\nhos_worker_branch_reap=off\n")
        r = cron.run(env_overrides={"HOS_BRANCH_COUNTS": "0"})
        assert r.returncode == 0, r.stdout + r.stderr
        assert _site(cron) == ["reap-landed"]

    def test_rp_10_overseer_branch_counts_off_drops_only_that_site(self, ov):
        r = ov.cycle(HOS_BRANCH_COUNTS="0")
        assert r.returncode == 0, r.stdout + r.stderr
        assert _site(ov.cron) == ["reap-orphans"]
