"""Tests for the "already started" signal and started-first ordering in
scripts/framework/select_work_candidates.py (#2155: WIP discipline).

The git-backed tests build a REAL throwaway repository under pytest's tmp_path
(a local `origin/main` ref stands in for the remote) so the `git merge-tree` and
`git ls-tree` logic is exercised for real. The fixtures are duplicated from
test_select_work_candidates.py: tests/framework is not a package.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts.automation import readopt
from scripts.framework import branch_grace as bg
from scripts.framework import requester_trust as rt
from scripts.framework import select_work_candidates as swc

PREFIX = "select_work_candidates: "
ROOT = Path(__file__).resolve().parents[2]

_ZERO_DEPS = {"blocked_by": 0, "blocking": 0, "total_blocked_by": 0, "total_blocking": 0}
_ZERO_SUBS = {"total": 0, "completed": 0, "percent_completed": 0}

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}


def _issue(number: int, *labels: str, title: str = "") -> dict:
    return {
        "number": number,
        "title": title or f"issue {number}",
        "labels": [{"name": n} for n in ["needs-ai", *labels]],
        "user": {"login": "ScottThurlow", "type": "User"},
        "pull_request": None,
        "issue_dependencies_summary": _ZERO_DEPS,
        "sub_issues_summary": _ZERO_SUBS,
    }


class _Repo:
    """A real git repo whose `origin/main` is a local ref."""

    def __init__(self, root: Path):
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.git("config", "commit.gpgsign", "false")
        self.write("README.md", "base\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.publish()

    def git(self, *args: str, env: "dict | None" = None) -> str:
        result = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, **_GIT_ENV, **(env or {})},
        )
        return result.stdout.strip()

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def publish(self) -> None:
        """Point origin/main at the local main tip."""
        self.git("update-ref", "refs/remotes/origin/main", self.git("rev-parse", "main"))

    def doc_on_main(self, rel: str) -> None:
        self.git("checkout", "-q", "main")
        self.write(rel, "doc\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"add {rel}")
        self.publish()

    def branch_with_commit(self, name: str, fname: str = "work.txt") -> str:
        self.git("checkout", "-q", "main")
        self.git("checkout", "-q", "-b", name)
        self.write(fname, f"{name}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"work on {name}")
        sha = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        return sha

    def multi_commit_branch(self, name: str, count: int = 3) -> None:
        self.git("checkout", "-q", "main")
        self.git("checkout", "-q", "-b", name)
        for i in range(count):
            self.write(f"{name}-{i}.txt", f"{i}\n")
            self.git("add", "-A")
            self.git("commit", "-q", "-m", f"step {i}")
        self.git("checkout", "-q", "main")

    def squash_onto_main(self, name: str) -> None:
        """Land a whole branch as ONE new commit (a GitHub squash merge)."""
        self.git("checkout", "-q", "main")
        self.git("merge", "--squash", name)
        self.git("commit", "-q", "-m", f"squash {name}")
        self.publish()

    def land_on_main(self, sha: str) -> None:
        """Re-apply a branch commit onto main (new SHA, same patch)."""
        self.git("checkout", "-q", "main")
        self.git("cherry-pick", sha)
        self.publish()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path
    (root / ".github").mkdir()
    (root / ".github" / "CODEOWNERS").write_text("* @ScottThurlow\n")
    fw = root / "scripts" / "framework"
    fw.mkdir(parents=True)
    (fw / "machine-accounts.env").write_text(
        'BOT_WORKER_USERNAME="hos-worker-hos[bot]"\n'
        'BOT_OVERSEER_USERNAME="hos-overseer-hos[bot]"\n'
        'BOT_HUMAN_USERNAME="scottthurlow-claude[bot]"\n'
        'COPILOT_BOT_LOGIN="copilot[bot]"\n'
    )
    r = _Repo(root)
    monkeypatch.setattr(swc, "_REPO_ROOT", root)
    return r


class _Gh:
    def __init__(self):
        self.issues: list = []

    def __call__(self, endpoint: str):
        if re.search(r"/issues\?.*page=1\b", endpoint):
            return self.issues
        if re.search(r"/issues\?.*page=\d+", endpoint):
            return []
        raise AssertionError(f"unexpected endpoint {endpoint!r}")


@pytest.fixture
def gh(monkeypatch):
    stub = _Gh()
    monkeypatch.setattr(swc, "_run_gh", stub)
    monkeypatch.setattr(rt, "_run_gh_get", stub)
    return stub


def _run(capsys, *args: str):
    rc = swc.main(["--repo", "owner/repo", "--milestone", "5", *args])
    cap = capsys.readouterr()
    return (
        rc,
        [ln for ln in cap.out.splitlines() if ln.strip()],
        [ln for ln in cap.err.splitlines() if ln.strip()],
    )


def _nums(lines: list) -> list:
    return [int(ln.split()[0].lstrip("#")) for ln in lines]


class TestStageClassification:
    def test_branch_beats_design_beats_none_and_beats_priority(self, repo, gh, capsys):
        repo.branch_with_commit("worker-30-built-1")
        repo.doc_on_main("docs/TECHNICAL-DESIGN-20-thing.md")
        gh.issues = [
            _issue(10, "priority:critical"),
            _issue(20, "priority:low"),
            _issue(30, "priority:low"),
        ]
        rc, out, err = _run(capsys)
        assert rc == 0
        assert _nums(out) == [30, 20, 10]
        assert out[0] == "#30 [low] [started:branch] issue 30"
        assert out[1] == "#20 [low] [started:design] issue 20"
        assert out[2] == "#10 [critical] issue 10"
        assert PREFIX + "STARTED branch=1 design=1" in err

    def test_priority_then_number_within_a_level(self, repo, gh, capsys):
        repo.branch_with_commit("worker-31-a")
        repo.branch_with_commit("worker-32-b")
        repo.branch_with_commit("worker-33-c")
        gh.issues = [
            _issue(33, "priority:high"),
            _issue(32, "priority:low"),
            _issue(31, "priority:low"),
        ]
        _, out, _ = _run(capsys)
        assert _nums(out) == [33, 31, 32]

    def test_branch_wins_when_both_signals_present(self, repo, gh, capsys):
        repo.doc_on_main("docs/TECHNICAL-DESIGN-40-x.md")
        repo.branch_with_commit("worker-40-y")
        gh.issues = [_issue(40)]
        _, out, err = _run(capsys)
        assert out == ["#40 [low] [started:branch] issue 40"]
        assert PREFIX + "STARTED branch=1 design=0" in err

    def test_walk_admits_started_issue_past_the_candidate_clamp(self, repo, gh, capsys):
        repo.branch_with_commit("worker-99-low")
        gh.issues = [_issue(n, "priority:critical") for n in range(1, 8)] + [
            _issue(99, "priority:low")
        ]
        rc, out, _ = _run(capsys)
        assert rc == 0
        assert len(out) == 5
        assert _nums(out)[0] == 99

    def test_branch_cherry_picked_onto_main_is_not_started(self, repo, gh, capsys):
        sha = repo.branch_with_commit("worker-50-landed")
        repo.land_on_main(sha)
        gh.issues = [_issue(50)]
        _, out, err = _run(capsys)
        assert out == ["#50 [low] issue 50"]
        assert PREFIX + "STARTED branch=0 design=0" in err

    def test_multi_commit_branch_squash_merged_is_not_started(self, repo, gh, capsys):
        repo.multi_commit_branch("worker-52-squashed")
        repo.squash_onto_main("worker-52-squashed")
        gh.issues = [_issue(52)]
        _, out, err = _run(capsys)
        assert out == ["#52 [low] issue 52"]
        assert PREFIX + "STARTED branch=0 design=0" in err

    def test_landed_branch_stays_landed_after_main_changes_other_files(self, repo, gh, capsys):
        repo.multi_commit_branch("worker-53-squashed")
        repo.squash_onto_main("worker-53-squashed")
        repo.doc_on_main("docs/unrelated.md")
        gh.issues = [_issue(53)]
        _, out, _ = _run(capsys)
        assert out == ["#53 [low] issue 53"]

    def test_branch_conflicting_with_main_is_started(self, repo, gh, capsys):
        repo.git("checkout", "-q", "-b", "worker-54-conflict")
        repo.write("README.md", "branch side\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "branch edit")
        repo.git("checkout", "-q", "main")
        repo.write("README.md", "main side\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "main edit")
        repo.publish()
        gh.issues = [_issue(54)]
        _, out, _ = _run(capsys)
        assert out == ["#54 [low] [started:branch] issue 54"]

    def test_branch_with_no_commits_beyond_main_is_not_started(self, repo, gh, capsys):
        repo.git("branch", "worker-51-empty", "main")
        gh.issues = [_issue(51)]
        _, out, _ = _run(capsys)
        assert out == ["#51 [low] issue 51"]

    def test_branch_for_other_issue_or_other_prefix_is_ignored(self, repo, gh, capsys):
        repo.branch_with_commit("worker-60-x")
        repo.branch_with_commit("feature-61-x")
        gh.issues = [_issue(61)]
        _, out, _ = _run(capsys)
        assert out == ["#61 [low] issue 61"]

    def test_design_doc_number_boundaries(self, repo, gh, capsys):
        repo.doc_on_main("docs/TECHNICAL-DESIGN-1552-other.md")
        repo.doc_on_main("docs/v0.7.0/TECHNICAL-DESIGN-1660-1662-combined.md")
        repo.doc_on_main("docs/TECHNICAL-DESIGN-70.md")
        gh.issues = [_issue(155), _issue(1660), _issue(1662), _issue(70), _issue(7)]
        _, out, _ = _run(capsys)
        started = {int(ln.split()[0][1:]) for ln in out if "[started:design]" in ln}
        assert started == {1660, 1662, 70}
        assert _nums(out)[:3] == [70, 1660, 1662]

    def test_adr_only_does_not_mark_design(self, repo, gh, capsys):
        repo.doc_on_main("docs/ADR-80-x.md")
        gh.issues = [_issue(80)]
        _, out, _ = _run(capsys)
        assert out == ["#80 [low] issue 80"]

    def test_design_stage_low_priority_is_emitted_past_the_clamp(self, repo, gh, capsys):
        repo.doc_on_main("docs/TECHNICAL-DESIGN-98-x.md")
        gh.issues = [_issue(n, "priority:high") for n in range(1, 8)] + [_issue(98, "priority:low")]
        rc, out, _ = _run(capsys)
        assert rc == 0
        assert len(out) == 5
        assert _nums(out)[0] == 98
        assert out[0] == "#98 [low] [started:design] issue 98"

    def test_unstarted_lines_are_byte_identical_to_the_old_format(self, repo, gh, capsys):
        gh.issues = [_issue(8, "priority:high", title="Some  title")]
        _, out, err = _run(capsys)
        assert out == ["#8 [high] Some  title"]
        assert PREFIX + "STARTED branch=0 design=0" in err


class TestFailSafe:
    def _unstarted_baseline(self, repo, gh, capsys):
        gh.issues = [_issue(1, "priority:low"), _issue(2, "priority:critical")]
        return _run(capsys)

    def test_missing_origin_main_degrades_to_none_with_one_warn(self, repo, gh, capsys):
        repo.branch_with_commit("worker-1-x")
        repo.git("update-ref", "-d", "refs/remotes/origin/main")
        rc, out, err = self._unstarted_baseline(repo, gh, capsys)
        assert rc == 0
        assert _nums(out) == [2, 1]
        assert all("[started:" not in ln for ln in out)
        assert err.count(PREFIX + "WARN started-signal-unavailable") == 1

    def test_git_failure_changes_neither_exit_code_nor_candidate_set(
        self, repo, gh, capsys, monkeypatch
    ):
        repo.branch_with_commit("worker-1-x")
        rc_ok, out_ok, _ = self._unstarted_baseline(repo, gh, capsys)

        def boom(*_a, **_k):
            raise subprocess.TimeoutExpired("git", 1)

        monkeypatch.setattr(swc.subprocess, "run", boom)
        # gh is stubbed, so only the git call sites see the failing runner.
        rc, out, err = self._unstarted_baseline(repo, gh, capsys)
        assert rc == rc_ok == 0
        assert sorted(_nums(out)) == sorted(_nums(out_ok))
        assert all("[started:" not in ln for ln in out)
        assert err.count(PREFIX + "WARN started-signal-unavailable") == 1

    def test_not_a_git_repo_degrades(self, tmp_path, gh, capsys, monkeypatch):
        (tmp_path / ".github").mkdir()
        (tmp_path / ".github" / "CODEOWNERS").write_text("* @ScottThurlow\n")
        fw = tmp_path / "scripts" / "framework"
        fw.mkdir(parents=True)
        (fw / "machine-accounts.env").write_text(
            'BOT_WORKER_USERNAME="hos-worker-hos[bot]"\n'
            'BOT_OVERSEER_USERNAME="hos-overseer-hos[bot]"\n'
            'BOT_HUMAN_USERNAME="scottthurlow-claude[bot]"\n'
            'COPILOT_BOT_LOGIN="copilot[bot]"\n'
        )
        monkeypatch.setattr(swc, "_REPO_ROOT", tmp_path)
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
        gh.issues = [_issue(3)]
        rc, out, err = _run(capsys)
        assert rc == 0
        assert out == ["#3 [low] issue 3"]
        assert err.count(PREFIX + "WARN started-signal-unavailable") == 1


class TestDesignNumbers:
    @pytest.mark.parametrize(
        "path,expected",
        [
            ("docs/TECHNICAL-DESIGN-1552-x.md", {1552}),
            ("docs/TECHNICAL-DESIGN-1660-1662-x.md", {1660, 1662}),
            ("docs/a/TECHNICAL-DESIGN-1540-S1-S2-x.md", {1540}),
            ("docs/TECHNICAL-DESIGN-12.md", {12}),
            ("docs/TECHNICAL-DESIGN-12_x.md", {12}),
            ("docs/TECHNICAL-DESIGN-12abc.md", set()),
            ("docs/ADR-12-x.md", set()),
            ("docs/ADR-1660-1662-x.md", set()),
            ("docs/MY-TECHNICAL-DESIGN-12-x.md", set()),
            ("docs/REQUIREMENTS-12-x.md", set()),
        ],
    )
    def test_design_numbers(self, path, expected):
        assert swc._design_numbers([path]) == expected


class TestWorkerPromptStatesTheOrdering:
    def test_step_2_and_3_carry_the_wip_rules(self):
        text = (ROOT / "bootstrap" / "worker-cron-prompt.md").read_text()
        assert "[started:branch]" in text
        assert "[started:design]" in text
        assert "does not skip a level" in text
        assert "a merged spec is not done" in text.lower()

    def test_p1_started_branch_bullet_states_the_newest_live_attempt_rule(self):
        """#2629 S2: the prompt and worker.md describe the newest-attempt, 7-day rule."""
        text = (ROOT / "bootstrap" / "worker-cron-prompt.md").read_text()
        (bullet,) = [ln for ln in text.splitlines() if ln.startswith("- `[started:branch]`:")]
        assert "The selector only marks a branch started when merging it into" not in text
        assert "newest local `worker-<N>-*` attempt" in bullet
        assert "in the last 7 days" in bullet
        agent = (ROOT / ".claude" / "agents" / "worker.md").read_text()
        assert "newest local attempt branch, active in the last 7 days" in agent


def test_module_docstring_documents_the_stage_key():
    assert "stage" in (swc.__doc__ or "") and "#2155" in swc.__doc__


# ---------------------------------------------------------------------------
# #2629: the started signal counts only the newest LIVE attempt
# ---------------------------------------------------------------------------

NOW = 1_800_000_000
GRACE = bg.DEFAULT_GRACE_DAYS * 86400


def _stamp(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%y%m%d%H%M%S")


def _attempt(repo: _Repo, name: str, committed: int, *, content: str = "") -> str:
    """A branch with one commit dated `committed`, its reflog emptied so the
    commit date is the only activity signal."""
    repo.git("checkout", "-q", "main")
    repo.git("checkout", "-q", "-b", name)
    repo.write(f"{name}.txt", content or f"{name}\n")
    repo.git("add", "-A")
    date = f"{committed} +0000"
    repo.git("commit", "-q", "-m", f"work {name}", env={"GIT_COMMITTER_DATE": date})
    repo.git("checkout", "-q", "main")
    repo.git("reflog", "expire", "--expire=all", f"refs/heads/{name}")
    return name


def _stages(repo: _Repo, numbers, now: int = NOW):
    return swc._started_stages(str(repo.root), list(numbers), now=now)


class TestNewestLiveAttempt:
    def test_stale_newest_is_not_started_and_counted_stale(self, repo, capsys):
        _attempt(repo, f"worker-5-x-{_stamp(NOW - GRACE - 1)}-1", NOW - GRACE - 1)
        assert _stages(repo, [5]) == {}
        err = capsys.readouterr().err
        assert "INFO started-ignored n=1 stale=1 superseded=0 landed=0 branches=worker-5-x-" in err
        assert "INFO started issue=" not in err

    def test_fresh_newest_is_started_with_info_line(self, repo, capsys):
        name = _attempt(repo, f"worker-5-x-{_stamp(NOW - 86400)}-1", NOW - 86400 - 5)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        err = capsys.readouterr().err
        assert f"{PREFIX}INFO started issue=#5 branch={name} age_days=1\n" in err
        assert "started-ignored" not in err

    def test_activity_exactly_grace_old_is_stale_one_second_less_is_fresh(self, repo):
        _attempt(repo, "worker-5-edge", NOW - GRACE)
        _attempt(repo, "worker-6-edge", NOW - GRACE + 1)
        assert _stages(repo, [5, 6]) == {6: swc._STAGE_BRANCH}

    def test_older_fresh_with_newer_stale_is_not_started_older_counted_superseded(
        self, repo, capsys
    ):
        _attempt(repo, f"worker-5-old-{_stamp(NOW - 7200)}-1", NOW - 60)
        _attempt(repo, f"worker-5-new-{_stamp(NOW - 3600)}-1", NOW - GRACE - 10)
        assert _stages(repo, [5]) == {}
        err = capsys.readouterr().err
        assert "INFO started-ignored n=2 stale=1 superseded=1 landed=0" in err

    def test_newer_fresh_wins_over_older_stale(self, repo, capsys):
        _attempt(repo, f"worker-5-old-{_stamp(NOW - GRACE * 3)}-1", NOW - GRACE * 3)
        _attempt(repo, f"worker-5-new-{_stamp(NOW - 3600)}-1", NOW - 3600)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        assert "superseded=1" in capsys.readouterr().err

    def test_fresh_newest_already_on_main_is_landed(self, repo, capsys):
        name = f"worker-5-x-{_stamp(NOW - 60)}-1"
        _attempt(repo, name, NOW - 60)
        repo.squash_onto_main(name)
        assert _stages(repo, [5]) == {}
        assert "INFO started-ignored n=1 stale=0 superseded=0 landed=1" in capsys.readouterr().err

    def test_future_dates_cannot_keep_a_stale_branch_alive(self, repo):
        future = NOW + 100_000
        _attempt(repo, f"worker-5-x-{_stamp(future)}-1", future)
        assert _stages(repo, [5]) == {}

    def test_future_name_stamp_ranks_below_a_valid_one(self, repo):
        _attempt(repo, f"worker-5-forged-{_stamp(NOW + 100_000)}-1", NOW - GRACE * 2)
        _attempt(repo, f"worker-5-real-{_stamp(NOW - 100)}-1", NOW - 100)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}

    @pytest.mark.parametrize("ahead,usable", [(300, True), (301, False)])
    def test_committer_skew_boundary_is_300_seconds(self, repo, ahead, usable):
        _attempt(repo, "worker-5-skew", NOW + ahead)
        # Only the future-dated commit could make this live; NOW - GRACE would be stale.
        expected = {5: swc._STAGE_BRANCH} if usable else {}
        assert _stages(repo, [5]) == expected

    @pytest.mark.parametrize("ahead,kept", [(300, True), (301, False)])
    def test_name_stamp_skew_boundary_is_300_seconds(self, repo, ahead, kept):
        _attempt(repo, f"worker-5-a-{_stamp(NOW + ahead)}-1", NOW - 10)
        _attempt(repo, f"worker-5-b-{_stamp(NOW - 50)}-1", NOW - GRACE * 2)
        # A kept future stamp makes branch `a` the newest (fresh); a rejected one
        # makes the dated branch `b` the newest (stale).
        expected = {5: swc._STAGE_BRANCH} if kept else {}
        assert _stages(repo, [5]) == expected

    def test_suffixed_beats_unsuffixed_even_when_unsuffixed_is_fresher(self, repo):
        _attempt(repo, "worker-5-zzz", NOW - 10)
        _attempt(repo, f"worker-5-aaa-{_stamp(NOW - 500)}-1", NOW - GRACE * 2)
        assert _stages(repo, [5]) == {}

    def test_full_tie_falls_to_greatest_refname(self, repo, capsys):
        _attempt(repo, "worker-5-a", NOW - 10)
        _attempt(repo, "worker-5-b", NOW - GRACE * 2)
        # equal rank (no stamp): later activity wins
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        capsys.readouterr()
        _attempt(repo, "worker-6-a", NOW - 10)
        _attempt(repo, "worker-6-b", NOW - 10)
        _stages(repo, [6])
        err = capsys.readouterr().err
        assert "INFO started issue=#6 branch=worker-6-b " in err

    def test_reflog_extends_activity(self, repo):
        repo.branch_with_commit("worker-5-x")  # reflog stamped with the real clock
        old_commit = int(repo.git("log", "-1", "--format=%ct", "worker-5-x"))
        assert _stages(repo, [5], now=old_commit + GRACE * 2) == {}
        assert _stages(repo, [5], now=old_commit + 10) == {5: swc._STAGE_BRANCH}

    def test_reflog_failure_uses_committer_date_without_warn(self, repo, capsys, monkeypatch):
        _attempt(repo, "worker-5-x", NOW - 60)
        real = swc._git

        def flaky(root, *args, **kw):
            if args[:2] == ("log", "-g"):
                raise swc._GitFailure("no reflog")
            return real(root, *args, **kw)

        monkeypatch.setattr(swc, "_git", flaky)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        assert "WARN" not in capsys.readouterr().err

    def _forge_reflog(self, repo, monkeypatch, at: int) -> str:
        """Stale branch whose newest reflog line (real OID) claims time `at`."""
        _attempt(repo, "worker-5-x", NOW - GRACE * 2)
        oid = repo.git("rev-parse", "worker-5-x")  # stdout already stripped
        assert re.fullmatch(r"[0-9a-f]{40}", oid)
        real = swc._git

        def forged(root, *args, **kw):
            if args[:2] == ("log", "-g"):
                return f"{oid} worker-5-x@{{{at}}}\n"
            return real(root, *args, **kw)

        monkeypatch.setattr(swc, "_git", forged)
        return oid

    def test_forged_reflog_inside_window_is_accepted_control(self, repo, monkeypatch):
        # Positive control: the forged line parses and its OID matches, so the
        # future-time case below can only be rejected by the skew guard.
        oid = self._forge_reflog(repo, monkeypatch, NOW - 10)
        assert swc._reflog_time(str(repo.root), "refs/heads/worker-5-x", oid) == NOW - 10
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}

    def test_future_reflog_is_ignored(self, repo, monkeypatch):
        oid = self._forge_reflog(repo, monkeypatch, NOW + 301)
        # Same forged line, same OID: it parses, so the {} below is skew rejection.
        assert swc._reflog_time(str(repo.root), "refs/heads/worker-5-x", oid) == NOW + 301
        assert _stages(repo, [5]) == {}

    def test_no_usable_time_is_stale(self, repo, monkeypatch):
        _attempt(repo, "worker-5-x", NOW - 10)
        real = swc._git

        def blank(root, *args, **kw):
            out = real(root, *args, **kw)
            if args[:1] == ("for-each-ref",):
                ref, _, oid = out.rstrip("\n").split("\t")
                return f"{ref}\t\t{oid}\n"
            return out

        monkeypatch.setattr(swc, "_git", blank)
        assert _stages(repo, [5]) == {}

    def test_merge_tree_runs_only_on_the_fresh_newest(self, repo, monkeypatch):
        _attempt(repo, f"worker-5-old-{_stamp(NOW - 9000)}-1", NOW - 60)
        _attempt(repo, f"worker-5-new-{_stamp(NOW - 100)}-1", NOW - 60)
        _attempt(repo, f"worker-6-x-{_stamp(NOW - 100)}-1", NOW - GRACE * 2)
        real = swc._git_rc
        merged: list = []

        def spy(root, *args, **kw):
            if args[:1] == ("merge-tree",):
                merged.append(args[-1])
            return real(root, *args, **kw)

        monkeypatch.setattr(swc, "_git_rc", spy)
        _stages(repo, [5, 6])
        assert merged == [repo.git("rev-parse", f"worker-5-new-{_stamp(NOW - 100)}-1")]

    def test_stage_computation_makes_no_gh_call(self, repo, monkeypatch):
        _attempt(repo, "worker-5-x", NOW - 60)
        real_run = subprocess.run

        def only_git(argv, *a, **k):
            assert argv[0] == "git", argv
            return real_run(argv, *a, **k)

        def no_gh(endpoint):
            raise AssertionError("gh must not be called")

        monkeypatch.setattr(swc.subprocess, "run", only_git)
        monkeypatch.setattr(swc, "_run_gh", no_gh)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}


class TestStartedObservability:
    def test_ignored_line_caps_at_ten_names_and_masks_unsafe_names(self, repo, capsys):
        for i in range(11):
            _attempt(repo, f"worker-5-a{i:02d}-{_stamp(NOW - GRACE * 3 + i)}-1", NOW - GRACE * 3)
        _attempt(repo, "worker-5-caf\u00e9", NOW - GRACE * 3)  # unstamped: ranks last
        assert _stages(repo, [5]) == {}
        line = next(
            ln for ln in capsys.readouterr().err.splitlines() if "INFO started-ignored" in ln
        )
        assert "n=12 stale=1 superseded=11 landed=0" in line
        assert line.endswith("(+2 more)")
        assert len(line.split("branches=")[1].rsplit("(", 1)[0].split(",")) == 10
        assert "\u00e9" not in line

    def test_unsafe_name_is_rendered_as_placeholder(self):
        assert swc._safe_branch_name("worker-5-caf\u00e9") == "<unsafe-name>"
        assert swc._safe_branch_name("worker-5-a b\x1b[31m") == "<unsafe-name>"
        assert swc._safe_branch_name("worker-5-a.b/c@d+e-f") == "worker-5-a.b/c@d+e-f"

    def test_started_info_goes_to_stderr_and_stdout_keeps_its_format(
        self, repo, gh, capsys, monkeypatch
    ):
        _attempt(repo, f"worker-5-x-{_stamp(NOW - 60)}-1", NOW - 60)
        monkeypatch.setattr(swc, "time", types.SimpleNamespace(time=lambda: NOW))
        gh.issues = [_issue(5)]
        rc, out, err = _run(capsys)
        assert rc == 0
        assert out == ["#5 [low] [started:branch] issue 5"]
        assert any(ln.startswith(PREFIX + "INFO started issue=#5 branch=worker-5-x-") for ln in err)

    def test_stale_attempt_leaves_issue_in_priority_order(self, repo, gh, capsys, monkeypatch):
        _attempt(repo, f"worker-5-x-{_stamp(NOW - GRACE * 3)}-1", NOW - GRACE * 3)
        monkeypatch.setattr(swc, "time", types.SimpleNamespace(time=lambda: NOW))
        gh.issues = [_issue(5, "priority:low"), _issue(6, "priority:high")]
        _, out, _ = _run(capsys)
        assert out == ["#6 [high] issue 6", "#5 [low] issue 5"]


class TestStartedFailSafeUnchanged:
    @pytest.mark.parametrize("failing", ["for-each-ref", "merge-tree"])
    def test_git_failure_keeps_all_unstarted_path(self, repo, gh, capsys, monkeypatch, failing):
        _attempt(repo, f"worker-5-x-{_stamp(NOW - 60)}-1", NOW - 60)
        monkeypatch.setattr(swc, "time", types.SimpleNamespace(time=lambda: NOW))
        gh.issues = [_issue(5, "priority:low"), _issue(6, "priority:high")]
        rc_ok, out_ok, _ = _run(capsys)
        assert out_ok[0] == "#5 [low] [started:branch] issue 5"
        real = swc._git_rc

        def fail(root, *args, **kw):
            if args[:1] == (failing,):
                raise swc._GitFailure("boom")
            return real(root, *args, **kw)

        # `_git` delegates to `_git_rc`, so one patch covers every git call.
        monkeypatch.setattr(swc, "_git_rc", fail)
        rc, out, err = _run(capsys)
        assert rc == rc_ok == 0
        assert out == ["#6 [high] issue 6", "#5 [low] issue 5"]
        assert err.count(PREFIX + "WARN started-signal-unavailable") == 1
        assert not any("INFO started" in ln for ln in err)


class TestBranchGrace:
    def test_readopt_shares_the_constant(self):
        assert readopt.DEFAULT_GRACE_DAYS is bg.DEFAULT_GRACE_DAYS
        assert bg.DEFAULT_GRACE_DAYS == 7
        source = (ROOT / "scripts" / "automation" / "readopt.py").read_text()
        assert not re.search(r"^DEFAULT_GRACE_DAYS\s*=", source, re.M)

    def test_selector_import_loads_no_automation_module(self):
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "import scripts.framework.select_work_candidates;"
            "bad = sorted(m for m in sys.modules if m.startswith('scripts.automation'));"
            "sys.exit(1 if bad else 0)"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-c", code, str(ROOT)], capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr

    def test_branch_grace_is_in_the_ship_set(self):
        listed = (ROOT / "scripts" / "framework" / "framework_consumer_files.txt").read_text()
        assert "scripts/framework/branch_grace.py" in listed.splitlines()

    @pytest.mark.parametrize(
        "name,expected",
        [
            ("worker-5-x-261211060501-1931762", 1796969101),
            ("worker-5-x", None),
            ("worker-5-x-26121106050-1", None),
            ("worker-5-x-261311060501-1", None),
            ("worker-5-x-261211060501-", None),
            ("worker-5-x-261211060501-12-y", None),
        ],
    )
    def test_parse_attempt_stamp(self, name, expected):
        assert bg.parse_attempt_stamp(name) == expected

    def test_newest_activity_skew_and_missing(self):
        assert bg.newest_activity([None, None], 1000) is None
        assert bg.newest_activity([], 1000) is None
        assert bg.newest_activity([1300], 1000) == 1300
        assert bg.newest_activity([1301], 1000) is None
        assert bg.newest_activity([10, 1301, 500], 1000) == 500
        assert bg.newest_activity([1250], 1000, skew=100) is None


# ---------------------------------------------------------------------------
# #2629 unit-test round 1: tests that kill the surviving hand-mutants
# ---------------------------------------------------------------------------


def _touch_reflog(repo: _Repo, name: str, when: int) -> None:
    """Append a reflog entry for `name` dated `when` without changing its tip.
    (`git update-ref` to the same SHA writes nothing, so the log is appended.)"""
    sha = repo.git("rev-parse", f"refs/heads/{name}")
    log = repo.root / ".git" / "logs" / "refs" / "heads" / name
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as fh:
        fh.write(f"{sha} {sha} t <t@example.invalid> {when} +0000\ttouch\n")


def _rewrite_for_each_ref(monkeypatch, committed_by_suffix: dict) -> None:
    """Replace the committer-date column of for-each-ref output, per branch name."""
    real = swc._git

    def patched(root, *args, **kw):
        out = real(root, *args, **kw)
        if args[:1] != ("for-each-ref",):
            return out
        rows = []
        for line in out.splitlines():
            ref, _, oid = line.split("\t")
            date = committed_by_suffix.get(ref.removeprefix("refs/heads/"), "")
            rows.append(f"{ref}\t{date}\t{oid}")
        return "\n".join(rows) + "\n"

    monkeypatch.setattr(swc, "_git", patched)


class TestReflogActivity:
    def test_newer_reflog_entry_keeps_an_old_commit_alive(self, repo):
        _attempt(repo, "worker-5-x", NOW - GRACE * 3)
        _touch_reflog(repo, "worker-5-x", NOW - 60)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}

    def test_only_the_newest_reflog_entry_counts(self, repo):
        # The branch was created long ago and touched recently: the reflog holds
        # an old and a new entry; `log -g -1` must read the NEW one.
        _attempt(repo, "worker-5-x", NOW - GRACE * 3)
        repo.git("reflog", "expire", "--expire=all", "refs/heads/worker-5-x")
        _touch_reflog(repo, "worker-5-x", NOW - GRACE * 3)
        _touch_reflog(repo, "worker-5-x", NOW - 60)
        oid = repo.git("rev-parse", "worker-5-x")
        assert swc._reflog_time(str(repo.root), "refs/heads/worker-5-x", oid) == NOW - 60
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}

    @pytest.mark.parametrize("mode", ["fail", "garbage", "empty"])
    def test_unusable_reflog_is_a_missing_time_not_zero(self, repo, capsys, monkeypatch, mode):
        # z has NO usable time at all (None); a has a real, if ancient, commit time
        # of 0. Missing must rank BELOW 0, so `a` is the newest and `z` superseded.
        _attempt(repo, "worker-5-z", NOW - 10)
        _attempt(repo, "worker-5-a", NOW - 10)
        _rewrite_for_each_ref(monkeypatch, {"worker-5-a": "0"})
        real = swc._git

        def broken(root, *args, **kw):
            if args[:2] == ("log", "-g"):
                if mode == "fail":
                    raise swc._GitFailure("no reflog")
                return "garbage\n" if mode == "garbage" else ""
            return real(root, *args, **kw)

        monkeypatch.setattr(swc, "_git", broken)
        assert swc._reflog_time(str(repo.root), "refs/heads/worker-5-z", "0" * 40) is None
        assert _stages(repo, [5]) == {}
        err = capsys.readouterr().err
        assert (
            "INFO started-ignored n=2 stale=1 superseded=1 landed=0 branches=worker-5-z,worker-5-a"
            in err
        )

    def test_missing_time_is_stale_even_when_now_is_small(self, repo, monkeypatch):
        # `now - 0` is under the grace window here, so a missing time that were
        # coerced to 0 would read as fresh.
        _attempt(repo, "worker-5-x", NOW - 10)
        _rewrite_for_each_ref(monkeypatch, {})
        assert _stages(repo, [5], now=1000) == {}

    def test_non_numeric_committer_date_is_a_missing_time(self, repo, monkeypatch):
        _attempt(repo, "worker-5-x", NOW - 10)
        _rewrite_for_each_ref(monkeypatch, {"worker-5-x": "abc"})
        assert _stages(repo, [5]) == {}


class TestSelectionAndCounts:
    def test_older_names_are_listed_in_ascending_order_before_the_newest(self, repo, capsys):
        for tag, age in (("b", 5000), ("a", 6000), ("c", 4000)):
            _attempt(repo, f"worker-5-{tag}-{_stamp(NOW - age)}-1", NOW - 10)
        _attempt(repo, f"worker-5-new-{_stamp(NOW - 100)}-1", NOW - GRACE * 2)
        assert _stages(repo, [5]) == {}
        err = capsys.readouterr().err
        names = err.split("branches=")[1].split()[0].split(",")
        assert names == sorted(names[:3]) + [names[3]]
        assert [n.split("-")[2] for n in names] == ["a", "b", "c", "new"]

    def test_unwanted_issue_branches_are_not_inspected_or_reported(self, repo, capsys):
        _attempt(repo, "worker-7-x", NOW - GRACE * 3)
        _attempt(repo, "worker-5-x", NOW - 10)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        assert "started-ignored" not in capsys.readouterr().err

    def test_branch_with_no_activity_and_no_wanted_issue_is_silent(self, repo, capsys):
        _attempt(repo, "worker-7-x", NOW - GRACE * 3)
        assert _stages(repo, [5]) == {}
        assert capsys.readouterr().err == ""

    def test_counts_are_independent_per_issue(self, repo, capsys):
        _attempt(repo, f"worker-5-old-{_stamp(NOW - 900)}-1", NOW - 10)
        _attempt(repo, f"worker-5-new-{_stamp(NOW - 800)}-1", NOW - GRACE * 2)  # stale
        landed = f"worker-6-x-{_stamp(NOW - 100)}-1"
        _attempt(repo, landed, NOW - 10)
        repo.squash_onto_main(landed)  # landed
        _attempt(repo, "worker-8-x", NOW - GRACE * 2)  # stale
        _stages(repo, [5, 6, 8])
        err = capsys.readouterr().err
        assert "INFO started-ignored n=4 stale=2 superseded=1 landed=1" in err


class TestMergeTreeGate:
    def test_exit_code_two_is_a_git_failure(self, repo, monkeypatch):
        def fake_run(argv, *a, **k):
            return types.SimpleNamespace(returncode=2, stdout="", stderr="bad")

        monkeypatch.setattr(swc.subprocess, "run", fake_run)
        with pytest.raises(swc._GitFailure):
            swc._branch_has_unlanded_work(str(repo.root), "refs/heads/x", "main", "tree")

    def test_empty_merge_tree_output_counts_as_unlanded(self, repo, monkeypatch):
        monkeypatch.setattr(swc, "_git_rc", lambda *a, **k: (0, ""))
        assert swc._branch_has_unlanded_work(str(repo.root), "x", "main", "tree") is True

    def test_tree_oid_is_compared_after_stripping_whitespace(self, repo, monkeypatch):
        monkeypatch.setattr(swc, "_git_rc", lambda *a, **k: (0, "abc123  \nrest\n"))
        assert swc._branch_has_unlanded_work(str(repo.root), "x", "main", "abc123") is False
        assert swc._branch_has_unlanded_work(str(repo.root), "x", "main", "abc124") is True

    def test_conflict_exit_is_unlanded_even_when_the_printed_tree_equals_main(
        self, repo, monkeypatch
    ):
        monkeypatch.setattr(swc, "_git_rc", lambda *a, **k: (1, "abc123\n"))
        assert swc._branch_has_unlanded_work(str(repo.root), "x", "main", "abc123") is True


class TestIgnoredLineCapAndMask:
    @pytest.mark.parametrize(
        "total,suffix",
        [(10, ""), (11, "(+1 more)"), (12, "(+2 more)")],
    )
    def test_more_suffix_boundary(self, repo, capsys, total, suffix):
        for i in range(total):
            _attempt(repo, f"worker-5-a{i:02d}-{_stamp(NOW - GRACE * 3 + i)}-1", NOW - GRACE * 3)
        _stages(repo, [5])
        line = next(
            ln for ln in capsys.readouterr().err.splitlines() if "INFO started-ignored" in ln
        )
        assert f"n={total} " in line
        assert line.endswith(suffix) if suffix else not line.endswith(")")
        if not suffix:
            assert "more" not in line
        assert len(line.split("branches=")[1].replace(suffix, "").split(",")) == 10

    def test_unsafe_name_inside_the_first_ten_is_masked_in_the_ignored_line(self, repo, capsys):
        _attempt(repo, "worker-5-café", NOW - GRACE * 3)  # unstamped: ranks last
        _attempt(repo, f"worker-5-ok-{_stamp(NOW - 60)}-1", NOW - GRACE * 3)
        _stages(repo, [5])
        err = capsys.readouterr().err
        assert "branches=<unsafe-name>,worker-5-ok-" in err
        assert "é" not in err

    def test_unsafe_newest_name_is_masked_in_the_started_line(self, repo, capsys):
        _attempt(repo, "worker-5-café", NOW - 60)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        err = capsys.readouterr().err
        assert "INFO started issue=#5 branch=<unsafe-name> age_days=0" in err
        assert "é" not in err

    @pytest.mark.parametrize(
        "name",
        ["", "worker-5_x", "Worker-5-X", "a/b", "a.b", "a+b", "a@b", "a-b", "0123456789"],
    )
    def test_safe_branch_name_accepts_the_documented_set(self, name):
        expected = name if name else "<unsafe-name>"
        assert swc._safe_branch_name(name) == expected

    @pytest.mark.parametrize("name", ["a b", "a\n", "a;b", "a$b", "a\x00b", "a'b", "aé"])
    def test_safe_branch_name_masks_everything_else(self, name):
        assert swc._safe_branch_name(name) == "<unsafe-name>"


class TestAttemptStampTimezone:
    def test_stamp_is_utc_regardless_of_the_local_timezone(self, monkeypatch):
        import time as _time

        monkeypatch.setenv("TZ", "America/New_York")
        _time.tzset()
        try:
            assert bg.parse_attempt_stamp("worker-5-x-261211060501-1931762") == 1796969101
        finally:
            monkeypatch.undo()
            _time.tzset()


class TestFutureActivityAge:
    def test_started_info_never_prints_a_negative_age_days(self, repo, capsys):
        """Regression guard (#2629): age is clamped with max(0, ...).

        Activity 1..300 s ahead of `now` is accepted as usable (within the skew),
        so `(now - activity) // 86400` is -1 and the INFO line would report
        `age_days=-1` without the clamp."""
        _attempt(repo, "worker-5-x", NOW + 120)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        err = capsys.readouterr().err
        assert "INFO started issue=#5" in err
        assert "age_days=-" not in err
        assert "age_days=0" in err

    def test_started_info_age_days_is_one_at_exactly_one_day(self, repo, capsys):
        """Boundary: activity exactly 86400 s old is age_days=1, 86399 s is 0
        (pins the divisor against an off-by-one such as // 86401)."""
        _attempt(repo, "worker-5-x", NOW - 86400)
        _attempt(repo, "worker-6-x", NOW - 86399)
        assert _stages(repo, [5, 6]) == {5: swc._STAGE_BRANCH, 6: swc._STAGE_BRANCH}
        err = capsys.readouterr().err
        assert "issue=#5 branch=worker-5-x age_days=1" in err
        assert "issue=#6 branch=worker-6-x age_days=0" in err


class TestRound5RefParsingAndBinding:
    """#2629 round 5: CWE-694 (rev separator), CWE-436 (LF-only parse), CWE-367
    (merge-tree judges the enumerated OID, not the mutable ref name)."""

    def test_worktree_file_named_like_the_ref_does_not_hide_a_fresh_reflog(self, repo):
        _attempt(repo, "worker-5-x", NOW - GRACE * 3)
        _touch_reflog(repo, "worker-5-x", NOW - 60)
        # Without `--`, git sees `refs/heads/worker-5-x` as both a rev and a path.
        repo.write("refs/heads/worker-5-x", "decoy\n")
        oid = repo.git("rev-parse", "worker-5-x")
        assert swc._reflog_time(str(repo.root), "refs/heads/worker-5-x", oid) == NOW - 60
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}

    def test_unicode_line_separator_in_a_ref_name_does_not_split_the_record(self, repo, capsys):
        odd = "worker-5-a\u2028worker-7-bogus"
        _attempt(repo, odd, NOW - 60)
        _attempt(repo, "worker-6-ok", NOW - 60)
        assert _stages(repo, [5, 6, 7]) == {5: swc._STAGE_BRANCH, 6: swc._STAGE_BRANCH}
        err = capsys.readouterr().err
        assert "issue=#5 branch=<unsafe-name>" in err
        assert "issue=#6 branch=worker-6-ok" in err
        assert "issue=#7" not in err

    def test_rows_without_a_tab_or_outside_refs_heads_are_skipped(self, repo, monkeypatch):
        _attempt(repo, "worker-6-ok", NOW - 60)
        real = swc._git

        def noisy(root, *args, **kw):
            out = real(root, *args, **kw)
            if args[:1] == ("for-each-ref",):
                return "refs/heads/worker-5-notab\nrefs/tags/worker-5-t\t1\tabc\n" + out
            return out

        monkeypatch.setattr(swc, "_git", noisy)
        assert _stages(repo, [5, 6]) == {6: swc._STAGE_BRANCH}

    def _inject_rows(self, repo, monkeypatch, rows):
        """Prepend raw for-each-ref rows to git's real output."""
        real = swc._git

        def noisy(root, *args, **kw):
            out = real(root, *args, **kw)
            if args[:1] == ("for-each-ref",):
                return "".join(r + "\n" for r in rows) + out
            return out

        monkeypatch.setattr(swc, "_git", noisy)

    def _good_row(self, repo, **over):
        """A row for issue 5 that would be judged started were it accepted."""
        oid = repo.git("rev-parse", "worker-6-ok")
        f = {"ref": "refs/heads/worker-5-x", "time": str(NOW - 60), "oid": oid}
        f.update(over)
        return f

    def test_a_well_formed_injected_row_is_accepted_control(self, repo, monkeypatch):
        _attempt(repo, "worker-6-ok", NOW - 60)
        g = self._good_row(repo)
        self._inject_rows(repo, monkeypatch, ["\t".join((g["ref"], g["time"], g["oid"]))])
        assert _stages(repo, [5, 6]) == {5: swc._STAGE_BRANCH, 6: swc._STAGE_BRANCH}

    def test_row_with_four_fields_is_skipped(self, repo, monkeypatch):
        _attempt(repo, "worker-6-ok", NOW - 60)
        g = self._good_row(repo)
        row = "\t".join((g["ref"], g["time"], g["oid"], "extra"))
        self._inject_rows(repo, monkeypatch, [row])
        assert _stages(repo, [5, 6]) == {6: swc._STAGE_BRANCH}

    def test_row_with_two_fields_is_skipped(self, repo, monkeypatch):
        _attempt(repo, "worker-6-ok", NOW - 60)
        g = self._good_row(repo)
        self._inject_rows(repo, monkeypatch, ["\t".join((g["ref"], g["time"]))])
        assert _stages(repo, [5, 6]) == {6: swc._STAGE_BRANCH}

    def test_valid_shape_row_outside_refs_heads_is_skipped(self, repo, monkeypatch):
        _attempt(repo, "worker-6-ok", NOW - 60)
        g = self._good_row(repo, ref="refs/remotes/origin/worker-5-x")
        self._inject_rows(repo, monkeypatch, ["\t".join((g["ref"], g["time"], g["oid"]))])
        assert _stages(repo, [5, 6]) == {6: swc._STAGE_BRANCH}

    def test_row_with_empty_oid_is_skipped(self, repo, monkeypatch):
        _attempt(repo, "worker-6-ok", NOW - 60)
        g = self._good_row(repo, oid="")
        self._inject_rows(repo, monkeypatch, ["\t".join((g["ref"], g["time"], g["oid"]))])
        assert _stages(repo, [5, 6]) == {6: swc._STAGE_BRANCH}

    def test_merge_tree_judges_the_enumerated_commit_not_the_moved_ref(self, repo, monkeypatch):
        _attempt(repo, "worker-5-x", NOW - 60)
        enumerated = repo.git("rev-parse", "worker-5-x")
        landed = repo.git("rev-parse", "refs/remotes/origin/main")
        real = swc._git_rc
        merged: list = []

        def racing(root, *args, **kw):
            out = real(root, *args, **kw)
            if args[:1] == ("for-each-ref",):
                # The branch is rewritten to already-landed content after enumeration.
                repo.git("update-ref", "refs/heads/worker-5-x", landed)
            if args[:1] == ("merge-tree",):
                merged.append(args[-1])
            return out

        monkeypatch.setattr(swc, "_git_rc", racing)
        assert _stages(repo, [5]) == {5: swc._STAGE_BRANCH}
        assert merged == [enumerated]


class TestStartedSignalSnapshot2642:
    """#2642 S1: merge-tree exit status, reflog bound to the enumerated OID,
    origin/main resolved once, undecodable git output."""

    def test_modify_delete_conflict_is_started(self, repo, gh, capsys):
        repo.git("checkout", "-q", "-b", "worker-60-deleter")
        repo.git("rm", "-q", "README.md")
        repo.git("commit", "-q", "-m", "delete readme")
        repo.git("checkout", "-q", "main")
        repo.write("README.md", "main modified\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "main edit")
        repo.publish()
        gh.issues = [_issue(60)]
        _, out, _ = _run(capsys)
        assert out == ["#60 [low] [started:branch] issue 60"]

    def test_reflog_time_of_a_moved_ref_is_not_used(self, repo, monkeypatch):
        _attempt(repo, "worker-5-x", NOW - GRACE * 3)
        _touch_reflog(repo, "worker-5-x", NOW - 60)
        other = repo.git("rev-parse", "refs/remotes/origin/main")
        real = swc._git_rc

        def racing(root, *args, **kw):
            out = real(root, *args, **kw)
            if args[:1] == ("for-each-ref",):
                # The ref moves to another commit after enumeration, so its
                # newest reflog entry no longer names the enumerated OID.
                repo.git("update-ref", "refs/heads/worker-5-x", other)
                log = repo.root / ".git" / "logs" / "refs" / "heads" / "worker-5-x"
                log.write_text(f"{other} {other} t <t@example.invalid> {NOW - 60} +0000\tmove\n")
            return out

        monkeypatch.setattr(swc, "_git_rc", racing)
        assert _stages(repo, [5]) == {}

    def test_reflog_time_requires_the_enumerated_oid(self, repo):
        _attempt(repo, "worker-5-x", NOW - GRACE * 3)
        _touch_reflog(repo, "worker-5-x", NOW - 60)
        oid = repo.git("rev-parse", "worker-5-x")
        assert swc._reflog_time(str(repo.root), "refs/heads/worker-5-x", oid) == NOW - 60
        assert swc._reflog_time(str(repo.root), "refs/heads/worker-5-x", "0" * 40) is None

    def test_origin_main_is_resolved_once_and_reused_by_oid(self, repo, monkeypatch):
        _attempt(repo, "worker-5-x", NOW - 60)
        repo.doc_on_main("docs/TECHNICAL-DESIGN-7-thing.md")
        main_oid = repo.git("rev-parse", "refs/remotes/origin/main")
        real = swc._git_rc
        calls: list = []

        def spy(root, *args, **kw):
            calls.append(args)
            return real(root, *args, **kw)

        monkeypatch.setattr(swc, "_git_rc", spy)
        assert _stages(repo, [5, 7]) == {5: swc._STAGE_BRANCH, 7: swc._STAGE_DESIGN}
        named = [c for c in calls if any("refs/remotes/origin/main" in a for a in c)]
        assert len(named) == 1
        by_cmd = {c[0]: c for c in calls if c[0] in ("merge-tree", "ls-tree")}
        assert main_oid in by_cmd["merge-tree"]
        assert main_oid in by_cmd["ls-tree"]
        assert f"{main_oid}^{{tree}}" in [a for c in calls for a in c]

    @pytest.mark.parametrize("failing", ["log", "for-each-ref"])
    def test_undecodable_git_output_never_raises(self, repo, monkeypatch, failing):
        _attempt(repo, "worker-5-x", NOW - 60)
        real = swc.subprocess.run

        def run(argv, *a, **k):
            if failing in argv:
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
            return real(argv, *a, **k)

        monkeypatch.setattr(swc.subprocess, "run", run)
        # An undecodable reflog is a missing time (the commit date still counts);
        # an undecodable enumeration is the all-unstarted None.
        expected = {5: swc._STAGE_BRANCH} if failing == "log" else None
        assert _stages(repo, [5]) == expected


class TestGitExitCodeContract2642:
    """#2642 S1: the exit-code allowlist is honoured by `_git_rc` and `_git`."""

    def test_git_exit_one_is_a_failure_by_default(self, repo):
        with pytest.raises(swc._GitFailure):
            swc._git(str(repo.root), "rev-parse", "--verify", "--quiet", "refs/heads/nope")
        with pytest.raises(swc._GitFailure):
            swc._git_rc(str(repo.root), "rev-parse", "--verify", "--quiet", "refs/heads/nope")

    def test_git_passes_ok_codes_through_to_git_rc(self, repo):
        args = ("rev-parse", "--verify", "--quiet", "refs/heads/nope")
        assert swc._git(str(repo.root), *args, ok_codes=(0, 1)) == ""
        assert swc._git_rc(str(repo.root), *args, ok_codes=(0, 1)) == (1, "")

    def test_reflog_time_rejects_an_unterminated_selector(self, monkeypatch):
        oid = "a" * 40
        monkeypatch.setattr(swc, "_git", lambda *a, **k: f"{oid} refs/heads/x@{{12\n")
        assert swc._reflog_time("/unused", "refs/heads/x", oid) is None
        monkeypatch.setattr(swc, "_git", lambda *a, **k: f"{oid} refs/heads/x@{{12}}\n")
        assert swc._reflog_time("/unused", "refs/heads/x", oid) == 12
