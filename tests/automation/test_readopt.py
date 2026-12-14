"""Tests for scripts/automation/readopt.py (#2126, D-7 / D-8).

Real temp git repositories (with a bare origin) are used for the git-facing
behaviour; the GitHub PR lookup is injected so no test touches the network.
"""

import base64
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from scripts.automation import readopt
from scripts.framework import select_work_candidates as swc

IDENT = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def git(repo: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *IDENT, *args],
        capture_output=True,
        text=True,
        check=check,
    )
    return proc.stdout.strip()


def commit(repo: Path, name: str, text: str, msg: str) -> str:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q")
    git(work, "symbolic-ref", "HEAD", "refs/heads/main")
    commit(work, "a.txt", "".join(f"{i}\n" for i in range(1, 10)), "init a")
    commit(work, "b.txt", "b\n", "init b")
    git(work, "remote", "add", "origin", str(origin))
    git(work, "push", "-q", "origin", "main")
    git(work, "fetch", "-q", "origin")
    return work


def write_record(repo: Path, branch: str, age_secs: int = 3600) -> Path:
    store = readopt.store_dir(readopt.make_git(repo), repo)
    store.mkdir(parents=True, exist_ok=True)
    rec = store / (branch.replace("%", "%25").replace("/", "%2F") + ".rec")
    rec.write_text(f"schema=1\nbranch={branch}\ncycle_id=c-1\nrole=worker\ncreated_at=x\n")
    old = rec.stat().st_mtime - age_secs
    os.utime(rec, (old, old))
    return rec


def make_branch(repo: Path, name: str, fname: str = "a.txt", text: str = "work\n") -> str:
    git(repo, "checkout", "-q", "-b", name, "main")
    tip = commit(repo, fname, text, f"work on {name}")
    git(repo, "checkout", "-q", "main")
    return tip


def advance_main(repo: Path, fname: str, text: str) -> None:
    git(repo, "checkout", "-q", "main")
    commit(repo, fname, text, f"main touches {fname}")
    git(repo, "push", "-q", "origin", "main")
    git(repo, "fetch", "-q", "origin")


def branches(repo: Path) -> set:
    return set(git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines())


# --- D-7 decision rule ------------------------------------------------------


def test_decide_touched_reviewed_file_is_full():
    path, reason = readopt.decide_review_path(["a.py", "b.py"], ["b.py", "z.py"], [])
    assert path == "full"
    assert "b.py" in reason


def test_decide_added_commit_is_full():
    path, reason = readopt.decide_review_path(["a.py"], ["z.py"], ["abc123"])
    assert path == "full"
    assert "1 new commit" in reason


def test_decide_neither_is_delta():
    assert readopt.decide_review_path(["a.py"], ["z.py"], [], "")[0] == "delta"
    assert readopt.decide_review_path([], [], [])[0] == "delta"


def test_decide_unexplained_change_is_full():
    path, reason = readopt.decide_review_path([], [], [], "merge had conflicts: x.py")
    assert (path, reason) == ("full", "merge had conflicts: x.py")


# --- review-path on a real repo --------------------------------------------


def _merged_scenario(repo: Path, main_file: str) -> "tuple[str, str]":
    original = make_branch(repo, "worker-1-x", "a.txt")
    advance_main(repo, main_file, "new\n")
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "origin/main")
    merged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    return original, merged


def test_review_path_unrelated_merge_is_delta(repo):
    original, merged = _merged_scenario(repo, "b.txt")
    path, _ = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "delta"


def test_review_path_merge_touching_reviewed_file_is_full(repo):
    lines = [f"{i}\n" for i in range(1, 10)]
    original = make_branch(repo, "worker-1-x", "a.txt", "".join(["edited\n"] + lines[1:]))
    advance_main(repo, "a.txt", "".join(lines[:-1] + ["main edit\n"]))
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "origin/main")
    merged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    path, reason = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "full"
    assert "a.txt" in reason


def _older_main_already_merged(repo: Path) -> str:
    """Branch edits line 1 of a.txt, merges an OLDER main (which added c.txt);
    returns that merge commit as the originally reviewed head."""
    lines = [f"{i}\n" for i in range(1, 10)]
    git(repo, "checkout", "-q", "-b", "worker-1-x", "main")
    commit(repo, "a.txt", "".join(["edited\n"] + lines[1:]), "branch work")
    git(repo, "checkout", "-q", "main")
    advance_main(repo, "c.txt", "from older main\n")
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "origin/main")
    original = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    return original


def _merge_main_again(repo: Path) -> str:
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "origin/main")
    merged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    return merged


def test_review_path_older_main_merged_then_unrelated_change_is_delta(repo):
    original = _older_main_already_merged(repo)
    advance_main(repo, "b.txt", "main moved on\n")
    merged = _merge_main_again(repo)
    path, _ = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "delta"


def test_review_path_older_main_merged_then_reviewed_file_change_is_full(repo):
    original = _older_main_already_merged(repo)
    lines = [f"{i}\n" for i in range(1, 10)]
    advance_main(repo, "a.txt", "".join(lines[:-1] + ["main edit\n"]))
    merged = _merge_main_again(repo)
    path, reason = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "full"
    assert "a.txt" in reason


def test_review_path_file_from_older_main_merge_is_not_reviewed(repo):
    original = _older_main_already_merged(repo)
    advance_main(repo, "c.txt", "from older main\nchanged later\n")
    merged = _merge_main_again(repo)
    path, reason = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "delta"
    assert "c.txt" not in reason


def test_review_path_added_commit_is_full(repo):
    original, _ = _merged_scenario(repo, "b.txt")
    git(repo, "checkout", "-q", "worker-1-x")
    commit(repo, "d.txt", "d\n", "extra work")
    merged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    path, reason = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "full"
    # The extra commit's file is now reported as an unexplained tree change
    # (checked before the added-commit rule, which decide_review_path still covers).
    assert "d.txt" in reason


def test_review_path_cli_git_error_exits_2(repo, capsys):
    rc = readopt.main(
        [
            "--repo",
            str(repo),
            "review-path",
            "--original-head",
            "nope",
            "--merged-head",
            "nope2",
        ]
    )
    assert rc == 2


def test_review_path_cli_prints_lines(repo, capsys):
    original, merged = _merged_scenario(repo, "b.txt")
    rc = readopt.main(
        [
            "--repo",
            str(repo),
            "review-path",
            "--original-head",
            original,
            "--merged-head",
            merged,
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "REVIEW_PATH=delta" in out
    assert "REASON=" in out


def test_review_path_cli_rejects_option_like_ref(repo):
    rc = readopt.main(
        [
            "--repo",
            str(repo),
            "review-path",
            "--original-head=--output=x",
            "--merged-head",
            "HEAD",
        ]
    )
    assert rc == 2


# --- reap-landed ------------------------------------------------------------


def no_pr(branch, tip):
    return False


def boom(branch, tip):
    raise RuntimeError("api down")


def land_into_main(repo: Path, branch: str) -> None:
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-edit", branch)
    git(repo, "push", "-q", "origin", "main")
    git(repo, "fetch", "-q", "origin")


def test_reap_landed_by_ancestry(repo):
    make_branch(repo, "worker-5-x")
    rec = write_record(repo, "worker-5-x")
    land_into_main(repo, "worker-5-x")
    reaped = readopt.reap_landed(repo, pr_lookup=no_pr)
    assert reaped == ["worker-5-x"]
    assert "worker-5-x" not in branches(repo)
    assert not rec.exists()


def test_reap_landed_by_merged_pr_matching_sha(repo):
    tip = make_branch(repo, "worker-6-x")
    rec = write_record(repo, "worker-6-x")
    seen = []

    def lookup(branch, sha):
        seen.append((branch, sha))
        return True

    reaped = readopt.reap_landed(repo, pr_lookup=lookup)
    assert reaped == ["worker-6-x"]
    assert seen == [("worker-6-x", tip)]
    assert "worker-6-x" not in branches(repo)
    assert not rec.exists()


def test_reap_keeps_unlanded_branch(repo):
    make_branch(repo, "worker-7-x")
    rec = write_record(repo, "worker-7-x")
    assert readopt.reap_landed(repo, pr_lookup=no_pr) == []
    assert "worker-7-x" in branches(repo)
    assert rec.exists()


def test_reap_keeps_branch_within_grace(repo):
    make_branch(repo, "worker-8-x")
    rec = write_record(repo, "worker-8-x", age_secs=10)
    land_into_main(repo, "worker-8-x")
    assert readopt.reap_landed(repo, pr_lookup=no_pr) == []
    assert "worker-8-x" in branches(repo)
    assert rec.exists()


def test_reap_never_touches_unrecorded_branch(repo):
    make_branch(repo, "worker-9-x")
    land_into_main(repo, "worker-9-x")
    assert readopt.reap_landed(repo, pr_lookup=lambda b, t: True) == []
    assert "worker-9-x" in branches(repo)


def test_reap_pr_lookup_failure_keeps_branch(repo, capsys):
    make_branch(repo, "worker-10-x")
    rec = write_record(repo, "worker-10-x")
    assert readopt.reap_landed(repo, pr_lookup=boom) == []
    assert "worker-10-x" in branches(repo)
    assert rec.exists()
    assert "WARN" in capsys.readouterr().out


def test_reap_skips_checked_out_branch(repo):
    make_branch(repo, "worker-11-x")
    write_record(repo, "worker-11-x")
    land_into_main(repo, "worker-11-x")
    git(repo, "checkout", "-q", "worker-11-x")
    assert readopt.reap_landed(repo, pr_lookup=no_pr) == []
    assert "worker-11-x" in branches(repo)


def test_reap_dry_run_deletes_nothing(repo):
    make_branch(repo, "worker-12-x")
    rec = write_record(repo, "worker-12-x")
    land_into_main(repo, "worker-12-x")
    assert readopt.reap_landed(repo, pr_lookup=no_pr, dry_run=True) == ["worker-12-x"]
    assert "worker-12-x" in branches(repo)
    assert rec.exists()


# --- prune-attempts ---------------------------------------------------------


def make_dated_branch(repo: Path, name: str, date: str) -> None:
    git(repo, "checkout", "-q", "-b", name, "main")
    (repo / "a.txt").write_text(name)
    git(repo, "add", "a.txt")
    env = {**os.environ, "GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date}
    subprocess.run(
        ["git", "-C", str(repo), *IDENT, "commit", "-q", "-m", name],
        check=True,
        env=env,
        capture_output=True,
    )
    git(repo, "checkout", "-q", "main")


def closed(issue):
    return "closed"


@pytest.fixture
def attempts(repo, monkeypatch):
    # origin here is a local path: prune's closing-reference matcher needs "owner/repo"
    monkeypatch.setattr(readopt, "_slug_from_origin", lambda git: ("o", "r"))
    make_dated_branch(repo, "worker-20-old", "2026-01-01T00:00:00Z")
    make_dated_branch(repo, "worker-20-new", "2026-03-01T00:00:00Z")
    make_dated_branch(repo, "worker-20-mid", "2026-02-01T00:00:00Z")
    make_dated_branch(repo, "worker-201-other", "2026-04-01T00:00:00Z")
    return repo


def test_prune_keeps_newest_and_deletes_duplicates_and_records(attempts):
    rec_old = write_record(attempts, "worker-20-old")
    deleted = readopt.prune_attempts(attempts, 20)
    assert sorted(deleted) == ["worker-20-mid", "worker-20-old"]
    assert branches(attempts) >= {"worker-20-new", "worker-201-other", "main"}
    assert not rec_old.exists()


def test_prune_archives_unlanded_tip_before_delete(attempts, capsys):
    tip = git(attempts, "rev-parse", "worker-20-old")
    readopt.prune_attempts(attempts, 20)
    ref = f"refs/archive/reap/worker-20-old@{tip[:12]}"
    assert git(attempts, "rev-parse", ref) == tip
    assert f"ARCHIVED branch=worker-20-old where=local ref={ref} tip={tip}" in (
        capsys.readouterr().out
    )


def test_prune_landed_tip_needs_no_archive(repo, capsys):
    make_branch(repo, "worker-30-a")
    make_branch(repo, "worker-30-b")
    land_into_main(repo, "worker-30-a")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    readopt.prune_attempts(repo, 30, keep="worker-30-b")
    assert "worker-30-a" not in branches(repo)
    assert "ARCHIVED" not in capsys.readouterr().out
    assert git(repo, "for-each-ref", "refs/archive/") == ""


def test_prune_archive_failure_keeps_branch(attempts, capsys, monkeypatch):
    monkeypatch.setattr(readopt, "_write_local_archive", lambda *a: False)
    deleted = readopt.prune_attempts(attempts, 20)
    assert deleted == []
    assert {"worker-20-old", "worker-20-mid"} <= branches(attempts)
    out = capsys.readouterr().out
    tip = git(attempts, "rev-parse", "worker-20-old")
    assert f"KEEP branch=worker-20-old reason=archive-failed where=local tip={tip}" in out
    assert "DELETED" not in out


def test_prune_dry_run_writes_no_archive(attempts, capsys):
    readopt.prune_attempts(attempts, 20, dry_run=True)
    assert git(attempts, "for-each-ref", "refs/archive/") == ""
    tip = git(attempts, "rev-parse", "worker-20-old")
    assert (
        f"WOULD-DELETE branch=worker-20-old archive=refs/archive/reap/worker-20-old@{tip[:12]}"
        in capsys.readouterr().out
    )


def test_prune_dry_run_landed_tip_has_no_archive_field(repo, capsys):
    make_branch(repo, "worker-30-a")
    make_branch(repo, "worker-30-b")
    land_into_main(repo, "worker-30-a")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    readopt.prune_attempts(repo, 30, keep="worker-30-b", dry_run=True)
    assert "WOULD-DELETE branch=worker-30-a\n" in capsys.readouterr().out


def test_prune_cli_exits_3_when_archive_failed(attempts, monkeypatch):
    monkeypatch.setattr(readopt, "_write_local_archive", lambda *a: False)
    assert readopt.main(["--repo", str(attempts), "prune-attempts", "--issue", "20"]) == 3
    assert "worker-20-old" in branches(attempts)


def test_prune_cli_exits_0_when_archived(attempts):
    assert readopt.main(["--repo", str(attempts), "prune-attempts", "--issue", "20"]) == 0


def test_fmt_archive_field_is_printable_escaped():
    d = readopt._Decision(readopt._Ref("b", "local", "a" * 40), True, "issue-closed")
    assert "\x1b" not in readopt._fmt("WOULD-REAP", d, archive="refs/archive/x\x1b[31m")


def test_delete_paths_are_archived_or_covered():
    """Every call site of a branch-delete primitive must be listed here with its archive
    story; a new unarchived delete path fails this test (#2314)."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(readopt))
    primitives = {"_delete_branch", "_push_delete", "remote_delete"}
    sites: "set[str]" = set()

    def visit(node, owner):
        for child in ast.iter_child_nodes(node):
            nxt = owner
            if isinstance(child, ast.ClassDef) or (
                isinstance(child, ast.FunctionDef) and owner is None
            ):
                nxt = child.name
            if isinstance(child, ast.Call):
                f = child.func
                called = f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)
                if called in primitives and owner is not None:
                    sites.add(owner)
            visit(child, nxt)

    visit(tree, None)
    covered = {
        "reap_landed": "tip ancestor of base, or merged-PR head (refs/pull/N/head)",
        "prune_attempts": "_archive_unlanded gate before the delete",
        "_PruneRemote": "remote delete follows the archived local delete",
        "reap_orphans": "ARCHIVE_REASONS archive gate; other reasons are on base / in a PR head",
        "delete_head": "closed same-repo PR head retained by refs/pull/N/head",
    }
    assert sites == set(covered), f"unreviewed delete path(s): {sites ^ set(covered)}"


def test_prune_keep_honored(attempts):
    deleted = readopt.prune_attempts(attempts, 20, keep="worker-20-old")
    assert sorted(deleted) == ["worker-20-mid", "worker-20-new"]
    assert "worker-20-old" in branches(attempts)


def test_prune_keep_unknown_errors(attempts):
    with pytest.raises(readopt.GitError):
        readopt.prune_attempts(attempts, 20, keep="worker-20-ghost")
    assert "worker-20-old" in branches(attempts)


def test_prune_issue_closed_deletes_all_but_not_other_issue(attempts):
    deleted = readopt.prune_attempts(attempts, 20, issue_closed=True, issue_state=closed)
    assert sorted(deleted) == ["worker-20-mid", "worker-20-new", "worker-20-old"]
    assert "worker-201-other" in branches(attempts)


def _no_lookup(needed):
    raise AssertionError("issue_states must not be called when no commit references another issue")


def _ref_attempts(repo, ref_msg="also carries #77 work"):
    """worker-20-* attempts: 'old' references another issue in a commit message."""
    git(repo, "checkout", "-q", "worker-20-old")
    commit(repo, "x.txt", "x\n", ref_msg)
    git(repo, "checkout", "-q", "main")
    return repo


def test_prune_closed_no_refs_makes_no_lookup(attempts):
    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=_no_lookup
    )
    assert sorted(deleted) == ["worker-20-mid", "worker-20-new", "worker-20-old"]


def test_prune_closed_keeps_attempt_referencing_open_issue(attempts, capsys):
    _ref_attempts(attempts)
    calls = []

    def states(needed):
        calls.append(set(needed))
        return {77: "open"}

    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=states
    )
    out = capsys.readouterr().out
    assert sorted(deleted) == ["worker-20-mid", "worker-20-new"]
    assert "worker-20-old" in branches(attempts)
    assert "WARN: 'worker-20-old' kept" in out and "#77 (open)" in out
    assert calls == [{77}]


def test_prune_closed_deletes_attempt_whose_other_ref_is_closed(attempts):
    _ref_attempts(attempts)
    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=lambda n: {77: "closed"}
    )
    assert "worker-20-old" in deleted
    assert "worker-20-old" not in branches(attempts)


def test_prune_closed_lookup_failure_keeps_attempt(attempts, capsys):
    _ref_attempts(attempts)

    def boom(needed):
        raise RuntimeError("api down")

    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=boom
    )
    out = capsys.readouterr().out
    assert sorted(deleted) == ["worker-20-mid", "worker-20-new"]
    assert "worker-20-old" in branches(attempts)
    assert "WARN: 'worker-20-old' kept" in out and "api down" in out


def test_prune_closed_unknown_other_issue_keeps_attempt(attempts, capsys):
    _ref_attempts(attempts)
    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=lambda n: {}
    )
    assert "worker-20-old" not in deleted
    assert "worker-20-old" in branches(attempts)
    assert "#77 (unknown)" in capsys.readouterr().out


def test_prune_closed_dry_run_skips_open_ref_attempt(attempts, capsys):
    _ref_attempts(attempts)
    deleted = readopt.prune_attempts(
        attempts,
        20,
        issue_closed=True,
        dry_run=True,
        issue_state=closed,
        issue_states=lambda n: {77: "open"},
    )
    out = capsys.readouterr().out
    assert "WOULD-DELETE branch=worker-20-old" not in out
    assert "WOULD-DELETE branch=worker-20-new" in out
    assert "worker-20-old" not in deleted


def test_prune_closed_git_error_on_ref_scan_keeps_attempts(attempts, capsys):
    run = _failing_git(attempts, fail_prefix=("log", "--format=%B%x00"))
    deleted = readopt.prune_attempts(
        attempts, 20, git=run, issue_closed=True, issue_state=closed, issue_states=_no_lookup
    )
    out = capsys.readouterr().out
    assert deleted == []
    assert "WARN: 'worker-20-old' kept" in out and "git error" in out
    assert {"worker-20-old", "worker-20-mid", "worker-20-new"} <= branches(attempts)


def _ref_commit(repo, branch, msg):
    git(repo, "checkout", "-q", branch)
    commit(repo, f"{branch}.txt", "x\n", msg)
    git(repo, "checkout", "-q", "main")


def test_prune_closed_self_reference_only_makes_no_lookup(attempts):
    _ref_commit(attempts, "worker-20-old", "fix #20 again")
    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=_no_lookup
    )
    assert "worker-20-old" in deleted


def test_prune_closed_batches_one_lookup_with_union_and_mixes_outcomes(attempts, capsys):
    _ref_commit(attempts, "worker-20-old", "carries #77")
    _ref_commit(attempts, "worker-20-mid", "carries #77 and #88")
    calls = []

    def states(needed):
        calls.append(set(needed))
        return {77: "closed", 88: "open"}

    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=states
    )
    out = capsys.readouterr().out
    assert calls == [{77, 88}]
    assert sorted(deleted) == ["worker-20-new", "worker-20-old"]
    assert "worker-20-mid" in branches(attempts)
    assert "WARN: 'worker-20-mid' kept" in out and "#88 (open)" in out
    assert "#77 (" not in out


def test_prune_closed_kept_attempt_never_reaches_remote_step(attempts, capsys):
    _ref_commit(attempts, "worker-20-old", "carries #77")
    for n in ("old", "new", "mid"):
        push_branch(attempts, f"worker-20-{n}")
    readopt.prune_attempts(
        attempts,
        20,
        issue_closed=True,
        issue_state=closed,
        issue_states=lambda n: {77: "open"},
        slug=SLUG,
        open_pr=_no_open_pr,
    )
    out = lines_of(capsys)
    assert "DELETED branch=worker-20-new where=remote" in out
    assert not any("worker-20-old" in ln and "where=remote" in ln for ln in out)
    assert "worker-20-old" in set(remote_heads_of(attempts, "refs/heads/worker-20-*"))
    assert "worker-20-old" in branches(attempts)


def test_prune_closed_cli_plumbs_ref_guard(attempts, monkeypatch):
    _ref_commit(attempts, "worker-20-old", "carries #77")
    monkeypatch.setattr(readopt, "github_issue_state", lambda git: closed)
    monkeypatch.setattr(readopt, "_slug_from_origin", lambda git: ("o", "r"))
    monkeypatch.setattr(readopt, "_github_issue_states", lambda slug: lambda n: {77: "open"})
    rc = readopt.main(
        ["--repo", str(attempts), "prune-attempts", "--issue", "20", "--issue-closed"]
    )
    assert rc == 0
    assert "worker-20-old" in branches(attempts)
    assert "worker-20-new" not in branches(attempts)


def test_prune_never_deletes_checked_out_branch(attempts):
    git(attempts, "checkout", "-q", "worker-20-old")
    deleted = readopt.prune_attempts(attempts, 20, issue_closed=True, issue_state=closed)
    assert "worker-20-old" not in deleted
    assert "worker-20-old" in branches(attempts)


def test_prune_dry_run(attempts):
    deleted = readopt.prune_attempts(attempts, 20, dry_run=True)
    assert len(deleted) == 2
    assert "worker-20-old" in branches(attempts)


def test_prune_issue_closed_refused_when_issue_open(attempts):
    with pytest.raises(readopt.GitError, match="refused"):
        readopt.prune_attempts(attempts, 20, issue_closed=True, issue_state=lambda n: "open")
    assert {"worker-20-old", "worker-20-mid", "worker-20-new"} <= branches(attempts)


def test_prune_issue_closed_refused_when_lookup_fails(attempts):
    def fail(n):
        raise RuntimeError("api down")

    with pytest.raises(readopt.GitError, match="cannot verify"):
        readopt.prune_attempts(attempts, 20, issue_closed=True, issue_state=fail)
    assert "worker-20-old" in branches(attempts)


def test_prune_issue_closed_cli_refuses_without_network(attempts, monkeypatch):
    monkeypatch.setattr(readopt, "github_issue_state", lambda git: lambda n: "open")
    rc = readopt.main(
        ["--repo", str(attempts), "prune-attempts", "--issue", "20", "--issue-closed"]
    )
    assert rc == 2
    assert "worker-20-old" in branches(attempts)


def test_prune_warns_when_choosing_without_keep(attempts, capsys):
    readopt.prune_attempts(attempts, 20, dry_run=True)
    out = capsys.readouterr().out
    assert "WARN: no --keep given; keeping 'worker-20-new'" in out
    assert "escalation comment" in out


def test_prune_no_warn_with_keep(attempts, capsys):
    readopt.prune_attempts(attempts, 20, keep="worker-20-new", dry_run=True)
    assert "no --keep given" not in capsys.readouterr().out


# --- lookup cost bound ------------------------------------------------------


def test_reap_lookup_cap_bounds_api_calls(repo, capsys):
    for i in range(5):
        make_branch(repo, f"worker-3{i}-x")
        write_record(repo, f"worker-3{i}-x")
    calls = []

    def lookup(branch, tip):
        calls.append(branch)
        return False

    assert readopt.reap_landed(repo, pr_lookup=lookup, max_lookups=2) == []
    assert len(calls) == 2
    assert "cap (2) reached" in capsys.readouterr().out


def _unlanded_branches(repo, n):
    names = [f"worker-8{i}-x" for i in range(n)]
    for name in names:
        make_branch(repo, name)
        write_record(repo, name)
    return names


def _looked_up(repo, seed, cap):
    calls = []
    readopt.reap_landed(
        repo,
        pr_lookup=lambda b, t: calls.append(b) or False,
        max_lookups=cap,
        seed=seed,
    )
    return calls


def test_reap_lookup_cap_prints_exactly_one_cap_line(repo, capsys):
    _unlanded_branches(repo, 5)
    readopt.reap_landed(repo, pr_lookup=no_pr, max_lookups=2, seed=1)
    out = capsys.readouterr().out
    cap_lines = [ln for ln in out.splitlines() if "PR-lookup cap" in ln]
    assert cap_lines == ["WARN: PR-lookup cap (2) reached — 3 branch(es) deferred to a later cycle"]


def test_reap_lookup_subset_depends_on_seed(repo):
    _unlanded_branches(repo, 8)
    subsets = {frozenset(_looked_up(repo, seed, 2)) for seed in range(12)}
    assert len(subsets) > 1


def test_reap_lookup_same_seed_is_deterministic(repo):
    _unlanded_branches(repo, 8)
    assert _looked_up(repo, 7, 3) == _looked_up(repo, 7, 3)


def test_reap_lookup_coverage_rotates_to_every_candidate(repo):
    names = _unlanded_branches(repo, 8)
    seen = set()
    for seed in range(40):
        seen.update(_looked_up(repo, seed, 2))
    assert seen == set(names)


def test_reap_cheap_checks_run_for_all_records_despite_cap(repo):
    _unlanded_branches(repo, 4)
    make_branch(repo, "worker-89-x")
    write_record(repo, "worker-89-x", age_secs=100000)
    land_into_main(repo, "worker-89-x")
    assert readopt.reap_landed(repo, pr_lookup=no_pr, max_lookups=0, seed=0) == ["worker-89-x"]


def test_reap_ancestry_landed_makes_no_lookup(repo):
    make_branch(repo, "worker-42-x")
    write_record(repo, "worker-42-x")
    land_into_main(repo, "worker-42-x")
    readopt.reap_landed(repo, pr_lookup=boom, max_lookups=0)
    assert "worker-42-x" not in branches(repo)


def test_production_lookup_empty_github_response_keeps_branch(repo, monkeypatch):
    git_run = readopt.make_git(repo)
    git(repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
    make_branch(repo, "worker-43-x")
    rec = write_record(repo, "worker-43-x")
    monkeypatch.setattr(readopt.github, "list_pulls", lambda *a, **k: [])
    assert readopt.reap_landed(repo, git=git_run) == []
    assert "worker-43-x" in branches(repo)
    assert rec.exists()


def test_production_lookup_github_error_keeps_branch(repo, monkeypatch):
    git(repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
    make_branch(repo, "worker-44-x")
    write_record(repo, "worker-44-x")

    def err(*a, **k):
        raise readopt.github.GitHubError("boom")

    monkeypatch.setattr(readopt.github, "list_pulls", err)
    assert readopt.reap_landed(repo) == []
    assert "worker-44-x" in branches(repo)


def test_review_path_unexpected_exception_exits_2(repo, monkeypatch):
    def explode(*a, **k):
        raise ValueError("surprise")

    monkeypatch.setattr(readopt, "compute_review_path", explode)
    rc = readopt.main(
        [
            "--repo",
            str(repo),
            "review-path",
            "--original-head",
            "HEAD",
            "--merged-head",
            "HEAD",
        ]
    )
    assert rc == 2


# --- review hardening -------------------------------------------------------


def test_circuit_breaker_stops_lookups_after_two_consecutive_failures(repo, capsys):
    for i in range(4):
        make_branch(repo, f"worker-5{i}-x")
        write_record(repo, f"worker-5{i}-x")
    make_branch(repo, "worker-59-x")
    write_record(repo, "worker-59-x", age_secs=100000)
    land_into_main(repo, "worker-59-x")
    calls = []

    def failing(branch, tip):
        calls.append(branch)
        raise RuntimeError("api down")

    reaped = readopt.reap_landed(repo, pr_lookup=failing)
    out = capsys.readouterr().out
    assert len(calls) == 2
    assert out.count("PR lookups aborted after 2 consecutive failures") == 1
    assert reaped == ["worker-59-x"]  # ancestry reap still works
    assert "lookups=2" in out and "lookup_failures=2" in out


def test_breaker_resets_on_success(repo, capsys):
    for i in range(3):
        make_branch(repo, f"worker-6{i}-x")
        write_record(repo, f"worker-6{i}-x", age_secs=1000 * (i + 1))
    results = iter([RuntimeError("x"), False, RuntimeError("y")])

    def flaky(branch, tip):
        r = next(results)
        if isinstance(r, Exception):
            raise r
        return r

    readopt.reap_landed(repo, pr_lookup=flaky)
    assert "aborted" not in capsys.readouterr().out


def test_summary_line(repo, capsys):
    make_branch(repo, "worker-70-x")
    write_record(repo, "worker-70-x")
    make_branch(repo, "worker-71-x")
    write_record(repo, "worker-71-x")
    readopt.reap_landed(repo, pr_lookup=no_pr, max_lookups=1)
    assert "SUMMARY reaped=0 lookups=1 skipped_cap=1 lookup_failures=0" in capsys.readouterr().out


def test_failed_delete_emits_structured_line(repo, capsys):
    make_branch(repo, "worker-72-x")
    rec = write_record(repo, "worker-72-x")
    land_into_main(repo, "worker-72-x")
    real = readopt.make_git(repo)

    def git_no_delete(args):
        if args[:2] == ["update-ref", "-d"]:
            return 1, ""
        return real(args)

    assert readopt.reap_landed(repo, git=git_no_delete, pr_lookup=no_pr) == []
    assert "REAP-FAILED branch=worker-72-x reason=" in capsys.readouterr().out
    assert rec.exists()


def test_delete_is_compare_and_delete(repo):
    calls = []
    real = readopt.make_git(repo)

    def spy(args):
        calls.append(list(args))
        return real(args)

    make_branch(repo, "worker-73-x")
    tip = git(repo, "rev-parse", "worker-73-x")
    assert readopt._delete_branch(spy, "worker-73-x", [], tip)
    assert ["update-ref", "-d", "refs/heads/worker-73-x", tip] in calls


def test_option_like_record_branch_skipped(repo, capsys):
    write_record(repo, "-evil")
    assert readopt.reap_landed(repo, pr_lookup=boom) == []
    assert "option-like branch '-evil'" in capsys.readouterr().out


def test_lookup_exception_text_cannot_forge_reaped_line(repo, capsys):
    make_branch(repo, "worker-90-x")
    write_record(repo, "worker-90-x")

    def forging(branch, tip):
        raise RuntimeError("bad\nREAPED branch=x reason=y")

    readopt.reap_landed(repo, pr_lookup=forging)
    out = capsys.readouterr().out
    assert not [ln for ln in out.splitlines() if ln.startswith("REAPED")]
    assert "bad REAPED branch=x reason=y" in out


def test_one_line_helper_bounds_and_collapses():
    assert readopt._one_line("a\n b\t\tc") == "a b c"
    assert len(readopt._one_line("x" * 1000)) == 300


def test_ancestry_reaps_happen_before_pr_lookups(repo):
    make_branch(repo, "worker-91-x")
    write_record(repo, "worker-91-x")
    land_into_main(repo, "worker-91-x")
    make_branch(repo, "worker-92-x", "z.txt")
    write_record(repo, "worker-92-x")
    seen_at_lookup = []

    def lookup(branch, tip):
        seen_at_lookup.append(set(branches(repo)))
        raise RuntimeError("stall")

    readopt.reap_landed(repo, pr_lookup=lookup)
    assert seen_at_lookup and "worker-91-x" not in seen_at_lookup[0]


def test_review_path_fails_closed_when_merge_not_done(repo):
    original = make_branch(repo, "worker-1-x", "a.txt")
    advance_main(repo, "b.txt", "main moved\n")
    with pytest.raises(readopt.GitError, match="merge not done"):
        readopt.compute_review_path(readopt.make_git(repo), original, original)
    rc = readopt.main(
        [
            "--repo",
            str(repo),
            "review-path",
            "--original-head",
            original,
            "--merged-head",
            original,
        ]
    )
    assert rc == 2


def test_review_path_full_when_conflict_resolved_keeping_branch_blob(repo):
    original = make_branch(repo, "worker-1-x", "a.txt", "branch version\n")
    advance_main(repo, "a.txt", "main version\n")
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "-s", "ours", "origin/main")
    merged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    assert git(repo, "diff", "--name-only", original, merged) == ""  # blob unchanged
    path, reason = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "full"
    assert "a.txt" in reason


def advance_branch_tip(repo: Path, branch: str) -> str:
    tree = git(repo, "rev-parse", f"{branch}^{{tree}}")
    parent = git(repo, "rev-parse", branch)
    new = git(repo, "commit-tree", tree, "-p", parent, "-m", "moved during lookup")
    git(repo, "update-ref", f"refs/heads/{branch}", new)
    return new


def test_reap_refuses_when_branch_advanced_during_lookup(repo, capsys):
    make_branch(repo, "worker-95-x")
    rec = write_record(repo, "worker-95-x")
    moved = []

    def lookup(branch, tip):
        moved.append(advance_branch_tip(repo, branch))
        return True

    assert readopt.reap_landed(repo, pr_lookup=lookup) == []
    assert git(repo, "rev-parse", "worker-95-x") == moved[0]
    assert rec.exists()
    assert "REAP-FAILED branch=worker-95-x" in capsys.readouterr().out


def test_reap_skips_branch_checked_out_in_other_worktree(repo, tmp_path, capsys):
    make_branch(repo, "worker-96-x")
    rec = write_record(repo, "worker-96-x")
    land_into_main(repo, "worker-96-x")
    git(repo, "worktree", "add", "-q", str(tmp_path / "wt"), "worker-96-x")
    assert readopt.reap_landed(repo, pr_lookup=no_pr) == []
    assert "worker-96-x" in branches(repo)
    assert rec.exists()
    assert "checked out in a worktree" in capsys.readouterr().out


def test_prune_compare_and_delete_refuses_moved_branch(attempts, monkeypatch):
    real = readopt._delete_branch
    moved = {}

    def racing(git_runner, branch, recs, sha):
        if branch == "worker-20-old":
            moved["tip"] = advance_branch_tip(attempts, branch)
        return real(git_runner, branch, recs, sha)

    monkeypatch.setattr(readopt, "_delete_branch", racing)
    deleted = readopt.prune_attempts(attempts, 20)
    assert "worker-20-old" not in deleted
    assert git(attempts, "rev-parse", "worker-20-old") == moved["tip"]


def test_review_path_merge_commit_hiding_extra_file_is_full(repo):
    original = make_branch(repo, "worker-1-x", "a.txt")
    advance_main(repo, "b.txt", "main moved\n")
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "origin/main")
    (repo / "evil.sh").write_text("echo pwned\n")
    git(repo, "add", "evil.sh")
    git(repo, "commit", "-q", "--amend", "--no-edit")  # still a 2-parent merge
    merged = git(repo, "rev-parse", "HEAD")
    assert len(git(repo, "rev-list", "--parents", "-n1", merged).split()) == 3
    git(repo, "checkout", "-q", "main")
    path, reason = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "full"
    assert "independent merge" in reason and "evil.sh" in reason


def test_review_path_conflicted_merge_is_full(repo):
    original = make_branch(repo, "worker-1-x", "a.txt", "branch version\n")
    advance_main(repo, "a.txt", "main version\n")
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "-s", "ours", "origin/main")
    merged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    path, reason = readopt.compute_review_path(readopt.make_git(repo), original, merged)
    assert path == "full"
    assert reason == "merge had conflicts: a.txt"


def test_review_path_newer_base_not_merged_fails_closed(repo):
    original = make_branch(repo, "worker-1-x", "a.txt")
    advance_main(repo, "b.txt", "first\n")
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "origin/main")
    merged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    advance_main(repo, "c.txt", "newer main\n")
    git(repo, "checkout", "-q", "worker-1-x")
    git(repo, "merge", "-q", "--no-edit", "origin/main")
    git(repo, "checkout", "-q", "main")
    # merged_head is the first (older-base) merge, but the newer base is not an
    # ancestor of it: fails closed at the ancestry check.
    with pytest.raises(readopt.GitError):
        readopt.compute_review_path(readopt.make_git(repo), original, merged)


# =============================================================================
# #2286 reap-orphans / remote heads / prune-attempts remote delete
# =============================================================================

SLUG = ("o", "r")
FAR = time.time() + 30 * 86400  # injected "now": every just-made branch is 30 days old
# Copied from bin/hos-cron (_RO_EVENT_RE, the reap-landed audit hook). Slice 2's
# cron wiring extends it to capture where=; the field ORDER is the contract (A8).
RO_EVENT_RE = re.compile(r"^(REAPED|REAP-FAILED) branch=([A-Za-z0-9._/@+-]+) reason=")
OTHER_SHA = "0" * 40


def pr(branch, sha, *, merged=False, state="closed", number=1, base="main"):
    return {
        "number": number,
        "state": state,
        "merged_at": "2026-01-01T00:00:00Z" if merged else None,
        "head": {"ref": branch, "sha": sha, "repo": {"full_name": "o/r"}},
        "base": {"ref": base},
    }


def fake_pulls(prs):
    allp = [pr("unrelated-x", OTHER_SHA, merged=True, number=999), *prs]
    return lambda state: [p for p in allp if state == "all" or p["state"] == state]


def reap(repo, *, prs=(), issues=None, now=FAR, **kw):
    states = dict(issues or {})
    kw.setdefault("pulls", fake_pulls(list(prs)))
    kw.setdefault("issue_states", lambda needed: {n: s for n, s in states.items()})
    return readopt.reap_orphans(repo, slug=SLUG, now=now, **kw)


def lines_of(capsys, prefix=None):
    out = capsys.readouterr().out.splitlines()
    return [ln for ln in out if prefix is None or ln.startswith(prefix)]


def remote_heads_of(repo, pattern="refs/heads/*"):
    out = git(repo, "ls-remote", "origin", pattern)
    return {ln.split("\t")[1][len("refs/heads/") :]: ln.split("\t")[0] for ln in out.splitlines()}


def push_branch(repo, name, ref=None):
    git(repo, "push", "-q", "origin", f"{ref or name}:refs/heads/{name}")


def make_old_branch(repo, name):
    make_dated_branch(repo, name, "2026-01-01T00:00:00Z")
    return git(repo, "rev-parse", name)


def test_t1_never_list_names_current_and_worktree(repo, tmp_path, capsys):
    for name in ("audit-log", "release/x", "audit/y", "wt-b", "cur"):
        git(repo, "branch", name, "main")
    git(repo, "worktree", "add", "-q", str(tmp_path / "wt"), "wt-b")
    git(repo, "checkout", "-q", "cur")
    assert reap(repo) == 0
    assert branches(repo) >= {
        "main",
        "audit-log",
        "release/x",
        "audit/y",
        "wt-b",
        "cur",
    }
    out = "\n".join(lines_of(capsys))
    assert "reaped_local=0" in out and "failed=0" in out


def test_t1_reasons_are_reported_in_dry_run(repo, tmp_path, capsys):
    for name in ("audit-log", "release/x", "wt-b", "cur"):
        git(repo, "branch", name, "main")
    git(repo, "worktree", "add", "-q", str(tmp_path / "wt"), "wt-b")
    git(repo, "checkout", "-q", "cur")
    reap(repo, dry_run=True)
    out = "\n".join(lines_of(capsys))
    for name, reason in (
        ("main", "protected-name"),
        ("audit-log", "protected-name"),
        ("release/x", "protected-name"),
        ("cur", "current-branch"),
        ("wt-b", "worktree"),
    ):
        assert f"KEEP branch={name} reason={reason} where=local" in out


def test_t2_open_pr_head_is_never_touched(repo, capsys):
    tip = make_old_branch(repo, "worker-5-x")
    push_branch(repo, "worker-5-x")
    prs = [
        pr("worker-5-x", tip, merged=True, number=1),
        pr("worker-5-x", tip, state="open", number=2),
    ]
    assert reap(repo, prs=prs) == 0
    out = "\n".join(lines_of(capsys))
    assert "REAPED" not in out
    assert "worker-5-x" in branches(repo)
    assert "worker-5-x" in remote_heads_of(repo)
    reap(repo, prs=prs, dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert f"KEEP branch=worker-5-x reason=open-pr where=local tip={tip}" in out
    assert f"KEEP branch=worker-5-x reason=open-pr where=remote tip={tip}" in out


def test_t3_merged_pr_at_tip_reaps_local_and_remote_and_record(repo, capsys):
    tip = make_old_branch(repo, "worker-5-x")
    push_branch(repo, "worker-5-x")
    rec = write_record(repo, "worker-5-x")
    assert reap(repo, prs=[pr("worker-5-x", tip, merged=True, number=7)]) == 0
    out = lines_of(capsys)
    assert f"REAPED branch=worker-5-x reason=pr-merged where=local pr=#7 tip={tip}" in out
    assert f"REAPED branch=worker-5-x reason=pr-merged where=remote pr=#7 tip={tip}" in out
    assert "worker-5-x" not in branches(repo)
    assert "worker-5-x" not in remote_heads_of(repo)
    assert not rec.exists()


def test_t4_closed_unmerged_pr_at_tip_reaps(repo, capsys):
    tip = make_old_branch(repo, "fix/x")
    push_branch(repo, "fix/x")
    reap(repo, prs=[pr("fix/x", tip, number=3)])
    out = lines_of(capsys)
    assert f"REAPED branch=fix/x reason=pr-closed where=local pr=#3 tip={tip}" in out
    assert "fix/x" not in branches(repo)
    assert "fix/x" in remote_heads_of(repo)  # remote phase is worker-* only


def test_t5_landed_by_ancestry_and_by_content(repo, capsys):
    git(repo, "branch", "worker-7-a", "main")
    make_branch(repo, "worker-7-b", "c.txt", "x\n")
    advance_main(repo, "c.txt", "x\n")
    reap(repo, issues={7: "open"})
    out = "\n".join(lines_of(capsys))
    assert "reason=landed-ancestor where=local" in out and "branch=worker-7-a" in out
    assert re.search(r"REAPED branch=worker-7-b reason=landed-content", out)
    assert not ({"worker-7-a", "worker-7-b"} & branches(repo))


def test_t6_closed_issue_reaps_unlanded_but_legacy_branch_is_kept(repo, capsys):
    make_branch(repo, "worker-30-x", "a.txt", "unlanded\n")
    make_branch(repo, "fix/x", "a.txt", "unlanded legacy\n")
    reap(repo, issues={30: "closed"})
    out = lines_of(capsys)
    assert any(ln.startswith("REAPED branch=worker-30-x reason=issue-closed") for ln in out)
    assert "worker-30-x" not in branches(repo)
    assert "fix/x" in branches(repo)
    reap(repo, issues={30: "closed"}, dry_run=True)
    assert any(
        ln.startswith("KEEP branch=fix/x reason=unlanded-no-pr where=local")
        for ln in lines_of(capsys)
    )


def test_ni1_no_issue_closed_keeps_unlanded_closed_issue_branch(repo, capsys):
    make_branch(repo, "worker-30-x", "a.txt", "unlanded\n")
    reap(repo, issues={30: "closed"}, dry_run=True, issue_closed=False)
    assert any(
        ln.startswith("KEEP branch=worker-30-x reason=issue-closed-unlanded where=local")
        for ln in lines_of(capsys)
    )
    reap(repo, issues={30: "closed"}, issue_closed=False)
    assert "worker-30-x" in branches(repo)
    reap(repo, issues={30: "closed"})
    assert "worker-30-x" not in branches(repo)


def test_ni2_no_issue_closed_still_reaps_landed_content(repo, capsys):
    make_branch(repo, "worker-31-x", "c.txt", "x\n")
    advance_main(repo, "c.txt", "x\n")
    reap(repo, issues={31: "closed"}, issue_closed=False)
    assert any(
        ln.startswith("REAPED branch=worker-31-x reason=landed-content") for ln in lines_of(capsys)
    )
    assert "worker-31-x" not in branches(repo)


def test_ni3_no_issue_closed_keeps_a1_and_pr_merged(repo, capsys):
    tip32 = make_branch(repo, "worker-32-x", "a.txt", "closed pr\n")
    tipy = make_branch(repo, "fix/y", "b.txt", "merged\n")
    reap(
        repo,
        prs=[
            pr("worker-32-x", tip32, number=32),
            pr("fix/y", tipy, merged=True, number=33),
        ],
        issues={32: "open"},
        issue_closed=False,
    )
    out = lines_of(capsys)
    assert any(
        f"REAPED branch=fix/y reason=pr-merged where=local pr=#33 tip={tipy}" in ln for ln in out
    )
    assert "worker-32-x" in branches(repo)
    reap(
        repo,
        prs=[pr("worker-32-x", tip32, number=32)],
        issues={32: "open"},
        issue_closed=False,
        dry_run=True,
    )
    assert any(
        "KEEP branch=worker-32-x reason=closed-pr-open-issue" in ln for ln in lines_of(capsys)
    )


def test_ni4_no_issue_closed_does_not_look_up_commit_refs(repo):
    git(repo, "checkout", "-q", "-b", "worker-33-x", "main")
    commit(repo, "a.txt", "w\n", "work, see #99")
    git(repo, "checkout", "-q", "main")
    seen = []

    def states(needed):
        seen.append(set(needed))
        return {33: "closed"}

    reap(repo, issue_states=states, issue_closed=False, dry_run=True)
    reap(repo, issue_states=states, dry_run=True)
    assert seen == [{33}, {33, 99}]


def test_ni5_cli_plumbs_no_issue_closed(repo, monkeypatch):
    seen = []
    monkeypatch.setattr(readopt, "reap_orphans", lambda r, **kw: seen.append(kw) or 0)
    base = ["--repo", str(repo), "reap-orphans", "--local-only", "--dry-run"]
    assert readopt.main([*base, "--no-issue-closed"]) == 0
    assert readopt.main(base) == 0
    assert [kw["issue_closed"] for kw in seen] == [False, True]


def test_t7_tip_beyond_merged_pr_head_is_kept(repo, capsys):
    git(repo, "checkout", "-q", "-b", "worker-40-x", "main")
    first = commit(repo, "a.txt", "one\n", "first")
    commit(repo, "a.txt", "two\n", "second")
    git(repo, "checkout", "-q", "main")
    reap(repo, prs=[pr("worker-40-x", first, merged=True)], issues={40: "open"})
    assert "worker-40-x" in branches(repo)
    reap(
        repo,
        prs=[pr("worker-40-x", first, merged=True)],
        issues={40: "open"},
        dry_run=True,
    )
    assert any(
        "KEEP branch=worker-40-x reason=unlanded-pr-sha-mismatch" in ln for ln in lines_of(capsys)
    )


def test_t8_conflicting_stale_branch_on_open_issue_is_kept(repo, capsys):
    make_branch(repo, "worker-50-x", "a.txt", "branch edit\n")
    advance_main(repo, "a.txt", "main edit\n")
    reap(repo, issues={50: "open"}, dry_run=True)
    assert any(
        "KEEP branch=worker-50-x reason=unlanded-open-issue" in ln for ln in lines_of(capsys)
    )


def test_t9_grace_young_tip(repo, capsys):
    git(repo, "branch", "worker-8-a", "main")
    reap(repo, issues={8: "open"}, now=time.time(), dry_run=True)
    assert any("KEEP branch=worker-8-a reason=grace" in ln for ln in lines_of(capsys))


def test_t9_grace_fresh_record_on_old_tip(repo, capsys):
    make_old_branch(repo, "worker-8-b")
    now = time.time() + 10 * 86400  # reflog is 10 days old; only the record is fresh
    rec = write_record(repo, "worker-8-b", age_secs=0)
    os.utime(rec, (now - 3600, now - 3600))
    reap(repo, issues={8: "open"}, now=now, dry_run=True)
    assert any("KEEP branch=worker-8-b reason=grace" in ln for ln in lines_of(capsys))


def test_t9_grace_fresh_reflog_on_old_tip(repo, capsys):
    tip = make_old_branch(repo, "worker-8-c")  # commit and reflog both dated January
    git(repo, "branch", "-f", "worker-8-c", "main")  # re-created from the old commit,
    git(repo, "branch", "-f", "worker-8-c", tip)  # as create_branch.sh --from does
    reap(repo, issues={8: "open"}, now=time.time(), dry_run=True)
    out = lines_of(capsys)
    assert any("KEEP branch=worker-8-c reason=grace" in ln for ln in out), "\n".join(out)


def test_t10_dry_run_deletes_nothing_and_reports_every_branch(repo, capsys):
    tip = make_old_branch(repo, "worker-5-x")
    push_branch(repo, "worker-5-x")
    git(repo, "branch", "worker-6-y", "main")
    make_branch(repo, "worker-7-z", "a.txt", "w\n")
    local_before, remote_before = branches(repo), remote_heads_of(repo)
    reap(
        repo,
        prs=[pr("worker-5-x", tip, merged=True)],
        issues={6: "open", 7: "open"},
        dry_run=True,
    )
    out = lines_of(capsys)
    assert branches(repo) == local_before and remote_heads_of(repo) == remote_before
    named = {
        re.search(r"branch=(\S+) .*where=local", ln).group(1) for ln in out if "where=local" in ln
    }
    assert named == local_before
    assert any(
        ln.startswith("WOULD-REAP branch=worker-5-x reason=pr-merged where=remote") for ln in out
    )


@pytest.mark.parametrize("failing", ["pulls", "issue_states", "recheck"])
def test_t11_failed_listing_aborts_with_zero_deletions(repo, capsys, failing):
    git(repo, "branch", "worker-6-y", "main")  # landed, would be reaped
    make_branch(repo, "worker-7-z", "a.txt", "w\n")  # needs issue state
    base = fake_pulls([])

    def pulls(state):
        if failing == "pulls" or (failing == "recheck" and state == "open"):
            raise RuntimeError("api down")
        return base(state)

    def issue_states(needed):
        if failing == "issue_states":
            raise RuntimeError("api down")
        return {6: "open", 7: "open"}

    before = branches(repo)
    assert (
        readopt.reap_orphans(repo, slug=SLUG, now=FAR, pulls=pulls, issue_states=issue_states) == 2
    )
    out = "\n".join(lines_of(capsys))
    assert "listing failed — nothing deleted" in out and "aborted=1" in out
    assert branches(repo) == before


def test_t12_remote_moved_between_listing_and_push(repo, capsys):
    tip = make_old_branch(repo, "worker-60-x")
    push_branch(repo, "worker-60-x")
    git(repo, "checkout", "-q", "-b", "tmp", "worker-60-x")
    moved = commit(repo, "a.txt", "moved\n", "moved on")
    git(repo, "checkout", "-q", "main")
    push_branch(repo, "worker-60-x", "tmp")
    git(repo, "branch", "-D", "tmp")
    prs = [pr("worker-60-x", tip, merged=True)]
    assert reap(repo, prs=prs, remote_heads=lambda pat: [("worker-60-x", tip)]) == 0
    out = lines_of(capsys)
    assert f"REAP-FAILED branch=worker-60-x reason=cas-or-push-failed where=remote tip={tip}" in out
    assert remote_heads_of(repo)["worker-60-x"] == moved
    assert "worker-60-x" not in branches(repo)  # the local side is independent
    assert any(RO_EVENT_RE.match(ln) for ln in out if ln.startswith("REAP"))


def test_t24_real_run_lines_match_cron_event_regex(repo, capsys):
    tip = make_old_branch(repo, "worker-5-x")
    push_branch(repo, "worker-5-x")
    reap(repo, prs=[pr("worker-5-x", tip, merged=True)])
    reaped = [ln for ln in lines_of(capsys) if ln.startswith("REAPED")]
    assert len(reaped) == 2 and all(RO_EVENT_RE.match(ln) for ln in reaped)
    assert all(RO_EVENT_RE.match(ln).group(2) == "worker-5-x" for ln in reaped)
    failed = f"REAP-FAILED branch=worker-5-x reason=delete-failed where=local tip={tip}"
    assert RO_EVENT_RE.match(failed)


class _FakeRemote:
    """Stands in for make_git_remote: records argv/env, scripted per subcommand."""

    def __init__(self, heads=(), push_rc=0, push_out="", ls_rc=0, stderr=""):
        self.calls, self.envs, self.timeouts = [], [], []
        self.heads, self.push_rc, self.push_out = list(heads), push_rc, push_out
        self.ls_rc, self.stderr = ls_rc, stderr

    def factory(self, repo, env_fn):
        def run(args, timeout=60):
            self.envs.append(dict(env_fn()))  # env is built per call (lazy)
            self.timeouts.append(timeout)
            self.calls.append(list(args))
            run.last_stderr = self.stderr
            if args[0] == "ls-remote":
                return self.ls_rc, "\n".join(f"{s}\trefs/heads/{b}" for b, s in self.heads)
            return self.push_rc, self.push_out

        run.last_stderr = ""
        return run


def test_t13_token_never_printed_or_passed_in_argv(repo, monkeypatch, capsys):
    sentinel = "SENTINEL"
    b64 = base64.b64encode(f"x-access-token:{sentinel}".encode()).decode()
    monkeypatch.setenv("GH_TOKEN", sentinel)
    git(repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
    tip = make_old_branch(repo, "worker-5-x")
    fake = _FakeRemote(heads=[("worker-5-x", tip)], ls_rc=128, stderr=f"fatal: {sentinel} {b64}")
    monkeypatch.setattr(readopt, "make_git_remote", fake.factory)
    reap(repo, prs=[pr("worker-5-x", tip, merged=True)], do_local=False)
    out = capsys.readouterr()
    assert sentinel not in out.out + out.err and b64 not in out.out + out.err
    assert "WARN: remote head listing failed" in out.out
    assert fake.envs and fake.envs[0]["GIT_CONFIG_VALUE_0"] == f"AUTHORIZATION: basic {b64}"
    assert fake.envs[0]["GIT_CONFIG_KEY_1"] == "credential.helper"
    assert fake.envs[0]["GIT_CONFIG_VALUE_1"] == ""
    assert not any(sentinel in a or b64 in a for c in fake.calls for a in c)
    assert not any(k.startswith("GIT_TRACE") or k == "GIT_CURL_VERBOSE" for k in fake.envs[0])
    assert all("https://github.com/o/r.git" in c for c in fake.calls)


def test_t13_push_failure_text_is_redacted(repo, monkeypatch, capsys):
    sentinel = "SENTINEL"
    monkeypatch.setenv("GH_TOKEN", sentinel)
    git(repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
    tip = make_old_branch(repo, "worker-5-x")
    fake = _FakeRemote(heads=[("worker-5-x", tip)], push_rc=1, push_out=f"!\t:x\t{sentinel}")
    monkeypatch.setattr(readopt, "make_git_remote", fake.factory)
    reap(repo, prs=[pr("worker-5-x", tip, merged=True)], do_local=False)
    out = capsys.readouterr()
    assert sentinel not in out.out + out.err
    assert "REAP-FAILED branch=worker-5-x reason=cas-or-push-failed where=remote" in out.out


def test_push_timeout_reports_distinct_reason_and_warns(repo, monkeypatch, capsys):
    tip = make_old_branch(repo, "worker-5-x")
    fake = _FakeRemote(heads=[("worker-5-x", tip)], push_rc=124)
    monkeypatch.setattr(readopt, "make_git_remote", fake.factory)
    reap(repo, prs=[pr("worker-5-x", tip, merged=True)], do_local=False)
    out = capsys.readouterr().out
    assert "REAP-FAILED branch=worker-5-x reason=push-timeout where=remote" in out
    assert "cas-or-push-failed" not in out
    assert "next run's ls-remote is the truth" in out


def test_push_delete_chunks_at_50_refs_each_with_own_timeout():
    calls = []

    def run(args, timeout=0):
        calls.append((list(args), timeout))
        deleted = [a for a in args if a.startswith(":refs/heads/")]
        return 0, "".join(f"-\t{d}\t[deleted]\n" for d in deleted)

    items = [(f"b{i}", "1" * 40) for i in range(120)]
    got = readopt._push_delete(run, "u", items)
    assert all(v is True for v in got.values()) and len(got) == 120
    sizes = [sum(a.startswith(":refs/heads/") for a in c) for c, _ in calls]
    assert sizes == [50, 50, 20]
    assert all(t == readopt.PUSH_TIMEOUT_SECS for _, t in calls)


def test_push_delete_timeout_marks_only_its_chunk():
    seq = iter([(0, "-\t:refs/heads/b0\t[deleted]\n"), (124, "")])

    def run(args, timeout=0):
        return next(seq)

    items = [(f"b{i}", "1" * 40) for i in range(51)]
    got = readopt._push_delete(run, "u", items)
    assert got["b0"] is True and got["b1"] is False
    assert got["b50"] == readopt.PUSH_TIMEOUT


def test_push_env_uses_token_current_at_call_time(repo, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "OLDTOKEN")
    git(repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
    fake = _FakeRemote()
    monkeypatch.setattr(readopt, "make_git_remote", fake.factory)
    _url, run = readopt._remote_ops(readopt.make_git(repo), repo)
    monkeypatch.setenv("GH_TOKEN", "NEWTOKEN")
    run(["push"], 1)
    new_b64 = base64.b64encode(b"x-access-token:NEWTOKEN").decode()
    assert fake.envs[0]["GIT_CONFIG_VALUE_0"] == f"AUTHORIZATION: basic {new_b64}"


def test_remote_runner_redacts_creation_time_token_after_rotation(repo, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "OLDTOKEN")
    run = readopt.make_git_remote(repo, dict)
    monkeypatch.setenv("GH_TOKEN", "NEWTOKEN")

    class P:
        returncode, stdout, stderr = 1, "", "fatal: OLDTOKEN and NEWTOKEN"

    monkeypatch.setattr(readopt.subprocess, "run", lambda *a, **k: P())
    run(["ls-remote"], 1)
    assert "OLDTOKEN" not in run.last_stderr and "NEWTOKEN" not in run.last_stderr


def test_remote_runner_strips_askpass_and_trace_from_child_env(repo, monkeypatch):
    for k in ("GIT_ASKPASS", "SSH_ASKPASS", "GIT_TRACE", "GIT_CURL_VERBOSE"):
        monkeypatch.setenv(k, "1")
    seen = {}

    class P:
        returncode, stdout, stderr = 0, "", ""

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return P()

    monkeypatch.setattr(readopt.subprocess, "run", fake_run)
    readopt.make_git_remote(repo, lambda: {"X": "y"})(["version"], 1)
    assert seen["X"] == "y"
    assert not {"GIT_ASKPASS", "SSH_ASKPASS", "GIT_TRACE", "GIT_CURL_VERBOSE"} & set(seen)


def test_summary_reports_remote_skipped_and_recheck(repo, monkeypatch, capsys):
    git(repo, "remote", "set-url", "origin", "ssh://git@github.com/o/r.git")
    reap(repo, dry_run=True)
    last = lines_of(capsys, "SUMMARY")[-1]
    assert "aborted=0 remote_skipped=1 recheck=skipped" in last
    git(repo, "remote", "set-url", "origin", str(repo.parent / "origin.git"))
    reap(repo, remote_heads=lambda pat: [], remote_delete=lambda i: {})
    assert "remote_skipped=0 recheck=none" in lines_of(capsys, "SUMMARY")[-1]


def test_summary_remote_skipped_on_listing_failure(repo, capsys):
    def boom(pat):
        raise RuntimeError("down")

    reap(repo, remote_heads=boom, remote_delete=lambda i: {}, dry_run=True)
    assert "remote_skipped=1" in lines_of(capsys, "SUMMARY")[-1]


def test_summary_recheck_done_when_something_is_reaped(repo, capsys):
    git(repo, "branch", "worker-7-a", "main")
    reap(repo, issues={7: "closed"}, remote_heads=lambda p: [], remote_delete=lambda i: {})
    assert "recheck=done" in lines_of(capsys, "SUMMARY")[-1]


def test_git_error_before_listing_still_prints_summary_exit_2(repo, capsys):
    rc = readopt.reap_orphans(repo, slug=SLUG, now=FAR, base="no-such-ref", dry_run=True)
    cap = capsys.readouterr()
    assert rc == 2
    assert cap.out.splitlines()[-1].startswith("SUMMARY ")
    assert "aborted=1" in cap.out.splitlines()[-1]


def test_redact_covers_literal_and_header_forms(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "tok123")
    header = base64.b64encode(b"x-access-token:tok123").decode()
    assert readopt._redact(f"a tok123 b {header}") == "a *** b ***"
    assert "tok123" not in readopt._one_line(RuntimeError("boom tok123"))


def test_local_origin_gets_no_auth_env(repo, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "SENTINEL")
    fake = _FakeRemote()
    monkeypatch.setattr(readopt, "make_git_remote", fake.factory)
    reap(repo, dry_run=True)
    assert fake.envs == [{}]


def test_remote_runner_strips_trace_vars_and_times_out(repo, monkeypatch):
    monkeypatch.setenv("GIT_TRACE", "1")
    monkeypatch.setenv("GIT_CURL_VERBOSE", "1")
    run = readopt.make_git_remote(repo, dict)
    rc, _ = run(["version"], 30)
    assert rc == 0 and run.last_stderr == ""


@pytest.mark.parametrize(
    "url",
    [
        "git@github.com:o/r.git",
        "ssh://git@github.com/o/r.git",
        "https://gitlab.com/o/r.git",
    ],
)
def test_t23_unsupported_origin_skips_remote_phase(repo, monkeypatch, capsys, url):
    monkeypatch.setenv("GH_TOKEN", "SENTINEL")
    git(repo, "remote", "set-url", "origin", url)

    def boom_factory(*_a, **_k):
        raise AssertionError("remote runner must not be built")

    monkeypatch.setattr(readopt, "make_git_remote", boom_factory)
    assert reap(repo, dry_run=True) == 0
    assert "remote phase skipped — unsupported origin URL scheme" in capsys.readouterr().out


def test_t23_github_url_without_token_skips_remote_phase(repo, monkeypatch, capsys):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    git(repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
    assert reap(repo, dry_run=True) == 0
    assert "GH_TOKEN unset — remote phase skipped" in capsys.readouterr().out


def test_t15_max_deletions_defers_the_rest(repo, capsys):
    for n in ("a", "b", "c"):
        git(repo, "branch", f"worker-7-{n}", "main")
    reap(repo, issues={7: "open"}, max_deletions=1)
    out = lines_of(capsys)
    assert sum(ln.startswith("REAPED") for ln in out) == 1
    assert sum(ln.startswith("DEFERRED") for ln in out) == 2
    assert len({"worker-7-a", "worker-7-b", "worker-7-c"} & branches(repo)) == 2
    assert " aborted=0 " in out[-1] and "deferred=2" in out[-1]


def test_t16_local_only_and_remote_only(repo, capsys):
    tip = make_old_branch(repo, "worker-5-x")
    push_branch(repo, "worker-5-x")
    prs = [pr("worker-5-x", tip, merged=True)]
    reap(repo, prs=prs, do_remote=False)
    assert "worker-5-x" not in branches(repo) and "worker-5-x" in remote_heads_of(repo)
    git(repo, "branch", "worker-5-x", tip)
    reap(repo, prs=prs, do_local=False)
    assert "worker-5-x" in branches(repo) and "worker-5-x" not in remote_heads_of(repo)


def test_t16_both_only_flags_exit_2(repo):
    with pytest.raises(SystemExit) as exc:
        readopt.main(["--repo", str(repo), "reap-orphans", "--local-only", "--remote-only"])
    assert exc.value.code == 2


@pytest.mark.parametrize("flag", ["--grace-days", "--max-deletions"])
def test_cli_rejects_negative_numbers(repo, flag):
    with pytest.raises(SystemExit) as exc:
        readopt.main(["--repo", str(repo), "reap-orphans", flag, "-1"])
    assert exc.value.code == 2


def test_t17_unsafe_names_are_kept_and_never_reach_git(repo, capsys):
    git(repo, "update-ref", "refs/heads/-x", "main")
    git(repo, "update-ref", "refs/heads/a,b", "main")
    real = readopt.make_git(repo)
    calls = []

    def spy(args):
        calls.append(list(args))
        return real(args)

    reap(repo, git=spy, dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert re.search(r"KEEP branch=-x reason=unsafe-name where=local", out)
    assert re.search(r"KEEP branch=a%2Cb reason=unsafe-name where=local", out)
    assert not any("-x" in a or "a,b" in a for c in calls for a in c)


def test_t18_closed_pr_on_open_issue_local_kept_remote_reaped(repo, capsys):
    tip = make_old_branch(repo, "worker-70-x")
    push_branch(repo, "worker-70-x")
    legacy = make_old_branch(repo, "fix/y")
    prs = [pr("worker-70-x", tip, number=4), pr("fix/y", legacy, number=5)]
    reap(repo, prs=prs, issues={70: "open"})
    out = lines_of(capsys)
    assert f"REAPED branch=worker-70-x reason=pr-closed where=remote pr=#4 tip={tip}" in out
    assert f"REAPED branch=fix/y reason=pr-closed where=local pr=#5 tip={legacy}" in out
    assert "worker-70-x" in branches(repo) and "fix/y" not in branches(repo)
    assert "worker-70-x" not in remote_heads_of(repo)
    reap(repo, prs=prs, issues={70: "open"}, dry_run=True)
    assert any(
        "KEEP branch=worker-70-x reason=closed-pr-open-issue where=local" in ln
        for ln in lines_of(capsys)
    )


def test_t19_batched_branch_with_open_issue_ref_is_kept(repo, capsys):
    git(repo, "checkout", "-q", "-b", "worker-80-x", "main")
    commit(repo, "a.txt", "batched\n", "S1 work\n\nCloses #81")
    git(repo, "checkout", "-q", "main")
    for issues in ({80: "closed", 81: "open"}, {80: "closed"}):
        reap(repo, issues=issues, dry_run=True)
        assert any(
            "KEEP branch=worker-80-x reason=issue-closed-batch-open" in ln
            for ln in lines_of(capsys)
        )
    reap(repo, issues={80: "closed", 81: "closed"})
    assert "worker-80-x" not in branches(repo)


def test_t20_unknown_issue_is_kept_and_empty_pr_listing_aborts(repo, capsys):
    make_branch(repo, "worker-90-x", "a.txt", "w\n")
    reap(repo, issues={}, dry_run=True)
    assert any("KEEP branch=worker-90-x reason=issue-unknown" in ln for ln in lines_of(capsys))
    before = branches(repo)
    rc = readopt.reap_orphans(
        repo,
        slug=SLUG,
        now=FAR,
        pulls=lambda state: [],
        issue_states=lambda n: {90: "closed"},
    )
    out = "\n".join(lines_of(capsys))
    assert rc == 2 and "aborted=1" in out and branches(repo) == before


def test_t21_tip_behind_merged_pr_head_is_covered(repo, capsys):
    git(repo, "checkout", "-q", "-b", "worker-91-x", "main")
    tip = commit(repo, "a.txt", "one\n", "one")
    git(repo, "checkout", "-q", "-b", "ahead")
    ahead = commit(repo, "a.txt", "two\n", "two")
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "-D", "ahead")  # object stays present locally, as after a fetch
    reap(repo, prs=[pr("worker-91-x", ahead, merged=True, number=6)], issues={91: "open"})
    assert any(
        ln.startswith(f"REAPED branch=worker-91-x reason=pr-merged where=local pr=#6 tip={tip}")
        for ln in lines_of(capsys)
    )


def test_t21_pr_head_object_absent_or_non_main_base_is_not_covered(repo, capsys):
    tip = make_branch(repo, "worker-92-x", "a.txt", "w\n")
    reap(
        repo,
        prs=[pr("worker-92-x", "1" * 40, merged=True)],
        issues={92: "open"},
        dry_run=True,
    )
    assert any(
        "KEEP branch=worker-92-x reason=unlanded-pr-sha-mismatch" in ln for ln in lines_of(capsys)
    )
    reap(
        repo,
        prs=[pr("worker-92-x", tip, merged=True, base="dev")],
        issues={92: "open"},
        dry_run=True,
    )
    out = "\n".join(lines_of(capsys))
    assert "reason=pr-merged" not in out and "worker-92-x reason=unlanded-open-issue" in out


def test_t22_one_batched_push_with_per_ref_results(repo, monkeypatch, capsys):
    tips = {}
    for n in ("a", "b", "c"):
        tips[n] = make_old_branch(repo, f"worker-31-{n}")
        push_branch(repo, f"worker-31-{n}")
    git(repo, "checkout", "-q", "-b", "tmp", "worker-31-b")
    commit(repo, "a.txt", "moved\n", "moved on")
    git(repo, "checkout", "-q", "main")
    push_branch(repo, "worker-31-b", "tmp")  # remote b moved; the injected listing is stale
    real_factory = readopt.make_git_remote
    pushes = []

    def factory(r, env):
        real = real_factory(r, env)

        def run(args, timeout=60):
            if args[0] == "push":
                pushes.append(list(args))
            return real(args, timeout)

        return run

    monkeypatch.setattr(readopt, "make_git_remote", factory)
    prs = [
        pr(f"worker-31-{n}", t, merged=True, number=i) for i, (n, t) in enumerate(tips.items(), 1)
    ]
    stale = lambda pat: [(f"worker-31-{n}", t) for n, t in tips.items()]  # noqa: E731
    reap(repo, prs=prs, remote_heads=stale, do_local=False)
    out = lines_of(capsys)
    assert len(pushes) == 1
    assert all("--atomic" not in a for a in pushes[0]) and "--no-verify" in pushes[0]
    assert sum(ln.startswith("REAPED") for ln in out) == 2
    assert sum(ln.startswith("REAP-FAILED") and "cas-or-push-failed" in ln for ln in out) == 1
    assert set(remote_heads_of(repo, "refs/heads/worker-31-*")) == {"worker-31-b"}


def test_push_parse_requires_per_ref_deleted_line():
    calls = []

    def run(args, timeout=0):
        calls.append(args)
        return (
            1,
            "To x\n-\t:refs/heads/a\t[deleted]\n!\t:refs/heads/b\t[rejected] (stale info)\n",
        )

    got = readopt._push_delete(run, "u", [("a", "1" * 40), ("b", "2" * 40), ("c", "3" * 40)])
    assert got == {"a": True, "b": False, "c": False}
    assert readopt._push_delete(
        lambda a, t=0: (124, "-\t:refs/heads/a\t"), "u", [("a", "1" * 40)]
    ) == {"a": readopt.PUSH_TIMEOUT}


def test_no_candidates_makes_no_github_calls(repo, capsys):
    git(repo, "branch", "wt-keep", "main")
    git(repo, "checkout", "-q", "wt-keep")

    def forbidden(*_a, **_k):
        raise AssertionError("GitHub must not be called")

    rc = readopt.reap_orphans(
        repo,
        slug=SLUG,
        now=time.time(),
        pulls=forbidden,
        issue_states=forbidden,
        dry_run=True,
    )
    out = "\n".join(lines_of(capsys))
    assert rc == 0 and "api_calls=0" in out and "aborted=0" in out


def test_remote_tip_not_local_is_kept(repo, capsys):
    reap(repo, remote_heads=lambda pat: [("worker-5-x", "a" * 40)], dry_run=True)
    assert any(
        "KEEP branch=worker-5-x reason=remote-tip-not-local where=remote" in ln
        for ln in lines_of(capsys)
    )


def test_remote_listing_failure_still_runs_local_phase(repo, capsys):
    git(repo, "branch", "worker-6-y", "main")

    def bad(pat):
        raise GitErrorLike("ls-remote down")

    class GitErrorLike(Exception):
        pass

    rc = reap(repo, issues={6: "open"}, remote_heads=bad)
    out = "\n".join(lines_of(capsys))
    assert rc == 0 and "remote head listing failed" in out and "REAPED branch=worker-6-y" in out


def test_issue_states_default_uses_per_issue_reads_then_list(monkeypatch):
    calls = {"get": [], "list": 0}
    monkeypatch.setattr(
        readopt.github,
        "get_issue",
        lambda o, r, n: (calls["get"].append(n) or ({"state": "closed"} if n != 3 else None)),
    )
    monkeypatch.setattr(
        readopt.github,
        "list_all_issue_states",
        lambda o, r: calls.__setitem__("list", 1) or {9: "open"},
    )
    lookup = readopt._github_issue_states(SLUG)
    assert lookup({1, 3}) == {1: "closed"}  # a 404 is unknown, never closed
    assert lookup(set(range(100, 100 + readopt.PER_ISSUE_READ_LIMIT + 1))) == {9: "open"}
    assert calls["get"] == [1, 3] and calls["list"] == 1


def test_t25_selector_stage_cleared_by_reap(repo):
    git(repo, "checkout", "-q", "-b", "worker-100-x", "main")
    tip = commit(repo, "a.txt", "squashed attempt\n", "attempt")
    git(repo, "checkout", "-q", "main")
    advance_main(repo, "a.txt", "main moved on\n")  # merge-tree now conflicts
    assert swc._started_stages(str(repo), [100]) == {100: swc._STAGE_BRANCH}
    reap(repo, prs=[pr("worker-100-x", tip, merged=True)])
    assert swc._started_stages(str(repo), [100]) == {}


# --- prune-attempts remote head (T14) ---------------------------------------


def _no_open_pr(branch):
    return False


def test_t14_prune_deletes_matching_remote_head(attempts, capsys):
    repo = attempts
    for n in ("old", "new", "mid"):
        push_branch(repo, f"worker-20-{n}")
    readopt.prune_attempts(repo, 20, slug=SLUG, open_pr=_no_open_pr)
    out = lines_of(capsys)
    assert "DELETED branch=worker-20-old where=remote" in out
    assert "DELETED branch=worker-20-old" in out  # back-compat local line
    assert set(remote_heads_of(repo, "refs/heads/worker-20-*")) == {"worker-20-new"}
    assert "worker-20-old" not in branches(repo)


def test_t14_prune_keeps_moved_remote_and_still_deletes_local(attempts, capsys):
    repo = attempts
    push_branch(repo, "worker-20-old")
    git(repo, "checkout", "-q", "-b", "tmp", "worker-20-old")
    moved = commit(repo, "a.txt", "moved\n", "moved")
    git(repo, "checkout", "-q", "main")
    push_branch(repo, "worker-20-old", "tmp")
    git(repo, "branch", "-D", "tmp")
    assert readopt.prune_attempts(repo, 20, slug=SLUG, open_pr=_no_open_pr) == [
        "worker-20-mid",
        "worker-20-old",
    ]
    out = "\n".join(lines_of(capsys))
    assert "remote head moved for 'worker-20-old'" in out
    assert remote_heads_of(repo)["worker-20-old"] == moved
    assert "worker-20-old" not in branches(repo)


def test_t14_prune_open_pr_keeps_remote(attempts, capsys):
    repo = attempts
    push_branch(repo, "worker-20-old")
    readopt.prune_attempts(repo, 20, slug=SLUG, open_pr=lambda b: True)
    assert "has an open PR — remote head kept" in capsys.readouterr().out
    assert "worker-20-old" in remote_heads_of(repo)


def test_t14_prune_indeterminate_open_pr_seam_keeps_remote(attempts, capsys):
    repo = attempts
    push_branch(repo, "worker-20-old")
    deletes = []
    readopt.prune_attempts(
        repo,
        20,
        slug=SLUG,
        open_pr=lambda b: None,
        remote_delete=lambda items: deletes.append(items) or {},
    )
    out = capsys.readouterr().out
    assert "WARN: remote head 'worker-20-old' open-PR lookup indeterminate" in out
    assert "remote head kept" in out
    assert deletes == []
    assert "worker-20-old" in remote_heads_of(repo)


def test_t14_prune_default_lookup_indeterminate_keeps_remote(attempts, capsys, monkeypatch):
    repo = attempts
    push_branch(repo, "worker-20-old")
    monkeypatch.setattr(readopt.github, "list_pulls_strict", lambda *a, **k: None)
    deletes = []
    readopt.prune_attempts(
        repo, 20, slug=SLUG, remote_delete=lambda items: deletes.append(items) or {}
    )
    assert "open-PR lookup indeterminate — remote head kept" in capsys.readouterr().out
    assert deletes == []
    assert "worker-20-old" in remote_heads_of(repo)


def test_t14_prune_dry_run_reads_but_writes_nothing(attempts, capsys):
    repo = attempts
    push_branch(repo, "worker-20-old")
    before = (branches(repo), remote_heads_of(repo))
    readopt.prune_attempts(repo, 20, dry_run=True)
    assert "WOULD-DELETE branch=worker-20-old where=remote" in capsys.readouterr().out
    assert (branches(repo), remote_heads_of(repo)) == before


def test_t14_prune_remote_lookup_failure_never_fails_the_local_delete(attempts, capsys):
    def bad(pat):
        raise RuntimeError("net down")

    got = readopt.prune_attempts(attempts, 20, remote_heads=bad, remote_delete=lambda i: {})
    assert "worker-20-old" in got and "worker-20-old" not in branches(attempts)
    assert "remote head lookup failed" in capsys.readouterr().out


# --- unit-test authority additions (#2286): decision rows not otherwise pinned ---


def _failing_git(repo, *, fail_prefix, rc=128):
    """Real git runner that returns ``rc`` for commands starting with fail_prefix."""
    real = readopt.make_git(repo)

    def run(args):
        if list(args[: len(fail_prefix)]) == list(fail_prefix):
            return rc, ""
        return real(args)

    return run


@pytest.mark.parametrize(
    "fail_prefix",
    [("merge-base", "--is-ancestor"), ("merge-tree", "--write-tree")],
)
def test_git_error_in_landed_probe_keeps_branch(repo, capsys, fail_prefix):
    make_branch(repo, "worker-60-x", "a.txt", "w\n")
    git(repo, "branch", "-f", "worker-61-y", "worker-60-x")
    run = _failing_git(
        repo, fail_prefix=fail_prefix, rc=128 if fail_prefix[0] == "merge-base" else 2
    )
    before = branches(repo)
    assert reap(repo, issues={60: "open", 61: "open"}, git=run) == 0
    assert branches(repo) == before
    reap(repo, issues={60: "open", 61: "open"}, git=run, dry_run=True)
    out = lines_of(capsys, "KEEP")
    assert any("branch=worker-60-x reason=git-error" in ln for ln in out)


def test_git_error_on_closed_issue_commit_scan_keeps_branch(repo, capsys):
    make_branch(repo, "worker-62-x", "a.txt", "w\n")
    advance_main(repo, "a.txt", "main edit\n")  # conflict: not landed
    run = _failing_git(repo, fail_prefix=("log", "--format=%B%x00"))
    assert reap(repo, issues={62: "closed"}, git=run) == 0
    assert "worker-62-x" in branches(repo)
    reap(repo, issues={62: "closed"}, git=run, dry_run=True)
    assert any("branch=worker-62-x reason=git-error" in ln for ln in lines_of(capsys, "KEEP"))


def test_closed_issue_with_all_refs_closed_is_reaped_d2(repo, capsys):
    git(repo, "checkout", "-q", "-b", "worker-63-x", "main")
    commit(repo, "a.txt", "w\n", "work for #63 and #64")
    git(repo, "checkout", "-q", "main")
    advance_main(repo, "a.txt", "main edit\n")
    reap(repo, issues={63: "closed", 64: "closed"}, dry_run=True)
    assert any("WOULD-REAP branch=worker-63-x reason=issue-closed" in ln for ln in lines_of(capsys))
    reap(repo, issues={63: "closed", 64: "open"}, dry_run=True)
    assert any(
        "KEEP branch=worker-63-x reason=issue-closed-batch-open" in ln for ln in lines_of(capsys)
    )


def test_open_pr_appearing_before_delete_phase_blocks_reap(repo, capsys):
    tip = make_old_branch(repo, "worker-65-x")
    push_branch(repo, "worker-65-x")
    merged = pr("worker-65-x", tip, merged=True, number=3)
    late_open = pr("worker-65-x", tip, state="open", number=4)
    calls = []

    def pulls(state):
        calls.append(state)
        if state == "all":
            return [pr("unrelated-x", OTHER_SHA, merged=True, number=999), merged]
        return [late_open]  # the pre-delete re-check sees a new open PR

    assert (
        readopt.reap_orphans(repo, slug=SLUG, now=FAR, pulls=pulls, issue_states=lambda n: {}) == 0
    )
    assert calls == ["all", "open"]
    assert "worker-65-x" in branches(repo) and "worker-65-x" in remote_heads_of(repo)
    out = lines_of(capsys)
    assert not any(ln.startswith("REAPED") for ln in out)
    assert any("reaped_local=0 reaped_remote=0" in ln for ln in out)


def test_young_branch_with_open_pr_is_labelled_open_pr(repo, capsys):
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 19.5 * 86400))
    make_dated_branch(repo, "worker-66-y", soon)  # 0.5 day old at the injected "now"
    make_old_branch(repo, "worker-67-old")  # old enough to force phase B to run
    tip = git(repo, "rev-parse", "worker-66-y")
    prs = [pr("worker-66-y", tip, state="open", number=5)]
    reap(
        repo,
        prs=prs,
        issues={66: "open", 67: "open"},
        now=time.time() + 20 * 86400,
        dry_run=True,
    )
    out = lines_of(capsys, "KEEP")
    assert any("branch=worker-66-y reason=open-pr" in ln for ln in out)
    assert not any("worker-66-y reason=grace" in ln for ln in out)


def test_remote_head_missing_commit_object_is_kept_not_deleted(repo, capsys):
    pushed = []
    reap(
        repo,
        remote_heads=lambda pat: [("worker-68-gone", "1" * 40)],
        remote_delete=lambda items: pushed.append(items) or {},
        dry_run=True,
    )
    assert any(
        "branch=worker-68-gone reason=remote-tip-not-local" in ln for ln in lines_of(capsys, "KEEP")
    )
    assert pushed == []


def test_closed_pr_local_on_closed_issue_is_reaped_but_unknown_issue_is_kept(repo, capsys):
    closed = make_old_branch(repo, "worker-71-x")
    unknown = make_old_branch(repo, "worker-72-x")
    prs = [pr("worker-71-x", closed, number=6), pr("worker-72-x", unknown, number=7)]
    # 71 is closed: the closed PR's head carries no open-issue work. 72 is absent
    # from the state map: unknown is treated like open and the branch is protected.
    reap(repo, prs=prs, issues={71: "closed"}, dry_run=True)
    out = lines_of(capsys)
    assert any("WOULD-REAP branch=worker-71-x reason=pr-closed where=local" in ln for ln in out)
    assert any(
        "KEEP branch=worker-72-x reason=closed-pr-open-issue where=local" in ln for ln in out
    )


def test_remote_head_with_unreadable_commit_date_is_kept_as_git_error(repo, capsys):
    tip = make_old_branch(repo, "worker-73-x")
    run = _failing_git(repo, fail_prefix=("log", "-1", "--format=%ct"))
    pushed = []
    reap(
        repo,
        do_local=False,
        git=run,
        remote_heads=lambda pat: [("worker-73-x", tip)],
        remote_delete=lambda items: pushed.append(items) or {},
        dry_run=True,
    )
    assert any(
        "branch=worker-73-x reason=git-error where=remote" in ln for ln in lines_of(capsys, "KEEP")
    )
    assert pushed == []


# =============================================================================
# #2287: D4 review-named branches, N2a audit-branch names, N6 audit-record guard
# =============================================================================

# Copied from bin/hos-cron (_RB_EVENT_RE, the overseer reap-orphans audit hook).
# Group indices (A10): 1 kind, 2 branch, 3 reason, 4 where, 6 pr, 7 tip.
RB_EVENT_RE = re.compile(
    r"^(REAPED|REAP-FAILED) branch=([A-Za-z0-9._/@+-]+) reason=([a-z-]+) where=(local|remote)"
    r"( pr=(#[0-9]+|-))? tip=([0-9a-f]{40})$"
)
REVIEW_NAMES = ["pr-7-review", "pr7", "pr7-check", "pr-7-new", "pr7-12"]


def ref_snapshot(repo):
    return git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")


def review_copies(repo, names, sha):
    for n in names:
        git(repo, "branch", n, sha)


def make_record_branch(repo, name, relpath="audit/log/2026/06/rec.json", text="{}\n"):
    git(repo, "checkout", "-q", "-b", name, "main")
    (repo / relpath).parent.mkdir(parents=True, exist_ok=True)
    tip = commit(repo, relpath, text, f"record on {name}")
    git(repo, "checkout", "-q", "main")
    return tip


def test_r1_review_copies_of_merged_pr_are_reaped(repo, capsys):
    tip = make_old_branch(repo, "src")
    review_copies(repo, REVIEW_NAMES, tip)
    assert reap(repo, prs=[pr("worker-x", tip, merged=True, number=7)]) == 0
    out = lines_of(capsys)
    for n in REVIEW_NAMES:
        assert f"REAPED branch={n} reason=review-pr-done where=local pr=#7 tip={tip}" in out
    assert not (set(REVIEW_NAMES) & branches(repo))


def test_r2_closed_unmerged_and_non_main_base_review_copies_are_reaped(repo, capsys):
    tip = make_old_branch(repo, "src")
    review_copies(repo, ["pr-7-review"], tip)
    reap(repo, prs=[pr("worker-x", tip, number=7)])
    assert (
        "REAPED branch=pr-7-review reason=review-pr-done where=local pr=#7 " + f"tip={tip}"
        in lines_of(capsys)
    )
    review_copies(repo, ["pr7"], tip)
    reap(repo, prs=[pr("worker-x", tip, merged=True, number=7, base="release-x")])
    assert "REAPED branch=pr7 reason=review-pr-done where=local pr=#7 " + f"tip={tip}" in lines_of(
        capsys
    )


def test_r3_open_pr_review_copy_is_stale_after_grace_only(repo, capsys):
    tip = make_old_branch(repo, "src")
    review_copies(repo, ["pr-7-review"], tip)
    prs = [pr("worker-x", tip, state="open", number=7)]
    reap(repo, prs=prs, now=time.time() + 60, dry_run=True)
    assert any("KEEP branch=pr-7-review reason=grace" in ln for ln in lines_of(capsys))
    assert "pr-7-review" in branches(repo)
    reap(repo, prs=prs)
    assert f"REAPED branch=pr-7-review reason=review-stale where=local pr=#7 tip={tip}" in lines_of(
        capsys
    )
    assert "pr-7-review" not in branches(repo)


def test_r4_mismatch_unknown_and_non_review_names(repo, capsys):
    git(repo, "checkout", "-q", "-b", "src", "main")
    first = commit(repo, "a.txt", "one\n", "first")
    second = commit(repo, "a.txt", "two\n", "second")
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "pr-7-review", second)
    git(repo, "branch", "pr-9-review", first)
    git(repo, "branch", "pr-7-foo", first)
    reap(repo, prs=[pr("worker-x", first, merged=True, number=7)], dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert "KEEP branch=pr-7-review reason=review-pr-sha-mismatch" in out
    assert "KEEP branch=pr-9-review reason=review-pr-unknown" in out
    assert "KEEP branch=pr-7-foo reason=unlanded-no-pr" in out


R5_NAMES = ["audit/x", "chore/audit-overseer-cycle-x", "chore/overseer-audit-x"]


@pytest.mark.parametrize("mode", ["real", "capped", "dry"])
@pytest.mark.parametrize("scenario", ["ancestor", "content", "merged-pr", "closed-pr", "aged"])
def test_r5_audit_patterns_are_never_touched(repo, capsys, scenario, mode):
    prs = []
    for i, name in enumerate(R5_NAMES):
        if scenario == "ancestor":
            git(repo, "branch", name, "main")
        elif scenario == "content":
            make_branch(repo, name, "c.txt", "x\n")
        else:
            tip = make_branch(repo, name, "a.txt", f"edit {i}\n")
            if scenario in ("merged-pr", "closed-pr"):
                prs.append(pr(name, tip, merged=scenario == "merged-pr", number=10 + i))
    if scenario == "content":
        advance_main(repo, "c.txt", "x\n")
    before = ref_snapshot(repo)
    kw = {"dry_run": True} if mode == "dry" else {}
    if mode == "capped":
        kw["max_deletions"] = 1
    assert reap(repo, prs=prs, **kw) == 0
    out = "\n".join(lines_of(capsys))
    assert ref_snapshot(repo) == before
    for name in R5_NAMES:
        reason = "protected-name" if name.startswith("audit/") else "audit-branch"
        if mode == "dry":
            assert f"KEEP branch={name} reason={reason} where=local" in out
        assert f"WOULD-REAP branch={name} " not in out and f"REAPED branch={name} " not in out


def test_r6_audit_content_guard(repo, capsys):
    t_fix_x = make_record_branch(repo, "fix/x")
    t_fix_y = make_record_branch(repo, "fix/y", "audit/oversight-log.jsonl", '{"a":1}\n')
    make_record_branch(repo, "worker-5-x")
    t_rev = make_record_branch(repo, "pr-7-review", "audit/log/2026/06/rev.json")
    t_ok = make_record_branch(repo, "fix/z", "audit/log/2026/06/ok.json")
    prs = [
        pr("fix/x", t_fix_x, number=3),
        pr("fix/y", t_fix_y, number=4),
        pr("worker-r", t_rev, number=7),
        pr("fix/z", t_ok, merged=True, number=6),
    ]
    reap(repo, prs=prs, issues={5: "closed"}, dry_run=True)
    out = "\n".join(lines_of(capsys))
    for n in ("fix/x", "fix/y", "worker-5-x", "pr-7-review"):
        assert f"KEEP branch={n} reason=audit-content where=local" in out
    assert re.search(r"WOULD-REAP branch=fix/z reason=pr-merged where=local pr=#6", out)
    reap(repo, prs=prs, issues={5: "closed"})
    assert branches(repo) >= {"fix/x", "fix/y", "worker-5-x", "pr-7-review"}
    assert "fix/z" not in branches(repo)


def test_r6_guard_git_error_keeps(repo, capsys):
    tip = make_old_branch(repo, "pr-7-review")
    real = readopt.make_git(repo)

    def failing(args):
        return (
            (128, "") if args[:1] == ["merge-base"] and "--is-ancestor" not in args else real(args)
        )

    reap(repo, prs=[pr("worker-x", tip, number=7)], git=failing, dry_run=True)
    assert any("KEEP branch=pr-7-review reason=git-error" in ln for ln in lines_of(capsys))


def test_r7_dry_run_reports_review_candidates(repo, capsys):
    tip = make_old_branch(repo, "src")
    review_copies(repo, ["pr-7-review"], tip)
    before = ref_snapshot(repo)
    reap(repo, prs=[pr("worker-x", tip, merged=True, number=7)], dry_run=True)
    assert (
        f"WOULD-REAP branch=pr-7-review reason=review-pr-done where=local pr=#7 tip={tip}"
        in lines_of(capsys)
    )
    assert ref_snapshot(repo) == before


def test_r8_pulls_failure_aborts_with_zero_deletions(repo, capsys):
    tip = make_old_branch(repo, "src")
    review_copies(repo, ["pr-7-review"], tip)
    before = ref_snapshot(repo)

    def boom(state):
        raise RuntimeError("api down")

    assert (
        readopt.reap_orphans(repo, slug=SLUG, now=FAR, pulls=boom, issue_states=lambda n: {}) == 2
    )
    assert "aborted=1" in "\n".join(lines_of(capsys))
    assert ref_snapshot(repo) == before


def test_r10_event_regex_and_group_indices(repo, capsys):
    tip = make_old_branch(repo, "src")
    review_copies(repo, ["pr-7-review"], tip)
    reap(repo, prs=[pr("worker-x", tip, merged=True, number=7)])
    line = next(ln for ln in lines_of(capsys) if ln.startswith("REAPED branch=pr-7-review"))
    m = RB_EVENT_RE.match(line)
    assert m and (m[1], m[2], m[3], m[4], m[6], m[7]) == (
        "REAPED",
        "pr-7-review",
        "review-pr-done",
        "local",
        "#7",
        tip,
    )
    failed = RB_EVENT_RE.match(
        f"REAP-FAILED branch=pr-7-review reason=delete-failed where=local tip={tip}"
    )
    assert failed and failed[6] is None and failed[7] == tip and failed[3] == "delete-failed"


def test_r11_real_pr_head_named_like_a_review_copy_is_not_d4(repo, capsys):
    git(repo, "checkout", "-q", "-b", "src", "main")
    p456 = commit(repo, "a.txt", "one\n", "first")
    beyond = commit(repo, "a.txt", "two\n", "second")
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "pr-123-review", beyond)
    git(repo, "branch", "pr-7", p456)
    prs = [
        pr("pr-123-review", p456, number=456),
        pr("worker-y", beyond, merged=True, number=123),
        pr("pr-7", p456, state="open", number=9),
    ]
    reap(repo, prs=prs, dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert "KEEP branch=pr-123-review reason=unlanded-pr-sha-mismatch" in out
    assert "review-pr-done" not in out
    assert "KEEP branch=pr-7 reason=open-pr" in out


def test_r6_diff_failure_in_guard_keeps_as_git_error(repo, capsys):
    tip = make_record_branch(repo, "fix/x")
    real = readopt.make_git(repo)

    def failing(args):
        return (128, "") if args[:1] == ["diff"] and "--name-only" in args else real(args)

    reap(repo, prs=[pr("fix/x", tip, number=3)], git=failing, dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert "KEEP branch=fix/x reason=git-error where=local" in out
    assert "WOULD-REAP branch=fix/x" not in out


def test_r6_guard_does_not_block_landed_ancestor_with_records(repo, capsys):
    # N6 (design 4.2) is not applied to D3: records that are on main are safe to reap.
    make_record_branch(repo, "fix/landed")
    git(repo, "merge", "-q", "--ff-only", "fix/landed")
    git(repo, "push", "-q", "origin", "main")
    git(repo, "fetch", "-q", "origin")
    reap(repo, prs=[], dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert "WOULD-REAP branch=fix/landed reason=landed-" in out
    assert "reason=audit-content" not in out


@pytest.mark.parametrize(
    "name",
    ["worker-1517-audit-sync-x", "chore/audit-sync", "chore/overseer-x", "fix/overseer-audit"],
)
def test_n2a_matches_exact_prefixes_not_the_substring_audit(repo, capsys, name):
    tip = make_branch(repo, name, "a.txt", "edit\n")
    reap(repo, prs=[pr(name, tip, number=21)], issues={1517: "closed"}, dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert f"WOULD-REAP branch={name} reason=pr-closed" in out
    assert "reason=audit-branch" not in out


def test_n2a_audit_branch_kept_even_when_current_or_checked_out(repo, capsys):
    git(repo, "checkout", "-q", "-b", "chore/overseer-audit-9", "main")
    reap(repo, prs=[], dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert "KEEP branch=chore/overseer-audit-9 reason=audit-branch where=local" in out


# =============================================================================
# #2288 S1: reap-orphans --remote-scope all (remote janitor for non-worker heads)
# =============================================================================


def remote_only_branch(repo, name):
    """An old branch pushed to origin whose local copy is dropped: a remote-only head."""
    tip = make_old_branch(repo, name)
    push_branch(repo, name)
    git(repo, "branch", "-D", name)
    return tip


def recording_heads(repo, seen):
    def heads(pattern):
        seen.append(pattern)
        return list(remote_heads_of(repo, pattern).items())

    return heads


def reap_all(repo, **kw):
    kw.setdefault("do_local", False)
    return reap(repo, remote_scope="all", **kw)


def test_s1_closed_unmerged_pr_non_worker_remote_head_is_reaped(repo, capsys):
    tip = remote_only_branch(repo, "fix/foo")
    assert reap_all(repo, prs=[pr("fix/foo", tip, number=3)]) == 0
    assert f"REAPED branch=fix/foo reason=pr-closed where=remote pr=#3 tip={tip}" in lines_of(
        capsys
    )
    assert "fix/foo" not in remote_heads_of(repo)


def test_s2_merged_pr_non_worker_remote_head_is_reaped(repo, capsys):
    tip = remote_only_branch(repo, "feat/bar")
    reap_all(repo, prs=[pr("feat/bar", tip, merged=True, number=4)])
    assert f"REAPED branch=feat/bar reason=pr-merged where=remote pr=#4 tip={tip}" in lines_of(
        capsys
    )
    assert "feat/bar" not in remote_heads_of(repo)


def test_s3_protected_remote_names_are_kept(repo, capsys):
    names = ("audit-log", "release/0.5.x", "audit/x")
    for name in names:
        git(repo, "push", "-q", "origin", f"main:refs/heads/{name}")
    reap_all(repo, dry_run=True)
    out = lines_of(capsys)
    for name in ("main", *names):
        assert any(
            ln.startswith(f"KEEP branch={name} reason=protected-name where=remote") for ln in out
        )
    assert {"main", *names} <= set(remote_heads_of(repo))
    assert "REAPED" not in "\n".join(out)


def test_s4_unlanded_no_pr_remote_head_is_kept(repo, capsys):
    remote_only_branch(repo, "docs/wip")
    reap_all(repo, dry_run=True)
    assert any(
        ln.startswith("KEEP branch=docs/wip reason=unlanded-no-pr where=remote")
        for ln in lines_of(capsys)
    )
    assert "docs/wip" in remote_heads_of(repo)


def test_s5_landed_remote_heads_are_reaped_by_ancestor_and_content(repo, capsys):
    git(repo, "push", "-q", "origin", "main~1:refs/heads/docs/done-anc")
    make_branch(repo, "docs/done-content", "c.txt", "x\n")
    push_branch(repo, "docs/done-content")
    git(repo, "branch", "-D", "docs/done-content")
    advance_main(repo, "c.txt", "x\n")
    reap_all(repo)
    out = "\n".join(lines_of(capsys))
    assert "REAPED branch=docs/done-anc reason=landed-ancestor where=remote" in out
    assert "REAPED branch=docs/done-content reason=landed-content where=remote" in out
    assert not ({"docs/done-anc", "docs/done-content"} & set(remote_heads_of(repo)))


def test_s6_default_scope_ignores_non_worker_remote_heads(repo, capsys):
    fix_tip = remote_only_branch(repo, "fix/foo")
    w_tip = remote_only_branch(repo, "worker-5-x")
    seen = []
    prs = [pr("fix/foo", fix_tip, number=3), pr("worker-5-x", w_tip, merged=True, number=7)]
    reap(repo, prs=prs, do_local=False, remote_heads=recording_heads(repo, seen))
    out = lines_of(capsys)
    assert seen == ["refs/heads/worker-*"]
    assert f"REAPED branch=worker-5-x reason=pr-merged where=remote pr=#7 tip={w_tip}" in out
    assert not any("fix/foo" in ln for ln in out)
    assert "fix/foo" in remote_heads_of(repo) and "worker-5-x" not in remote_heads_of(repo)


def test_s7_dry_run_all_scope_reports_and_deletes_nothing(repo, capsys):
    closed_tip = remote_only_branch(repo, "fix/foo")
    merged_tip = remote_only_branch(repo, "feat/bar")
    remote_only_branch(repo, "docs/wip")
    git(repo, "push", "-q", "origin", "main~1:refs/heads/docs/done")
    before = git(repo, "ls-remote", "origin")

    def forbidden(items):
        raise AssertionError("remote_delete must not be called in a dry run")

    prs = [pr("fix/foo", closed_tip, number=3), pr("feat/bar", merged_tip, merged=True, number=4)]
    assert reap_all(repo, prs=prs, dry_run=True, remote_delete=forbidden) == 0
    out = lines_of(capsys)
    assert any(ln.startswith("WOULD-REAP branch=fix/foo reason=pr-closed") for ln in out)
    assert any(ln.startswith("WOULD-REAP branch=feat/bar reason=pr-merged") for ln in out)
    assert any(ln.startswith("WOULD-REAP branch=docs/done reason=landed-ancestor") for ln in out)
    assert any(ln.startswith("KEEP branch=docs/wip reason=unlanded-no-pr") for ln in out)
    assert not any(ln.startswith(("REAPED", "REAP-FAILED")) for ln in out)
    assert git(repo, "ls-remote", "origin") == before


def test_s8_open_pr_wins_for_non_worker_remote_heads(repo, capsys):
    tip = remote_only_branch(repo, "fix/open")
    git(repo, "push", "-q", "origin", "main~1:refs/heads/fix/open-landed")
    anc = git(repo, "rev-parse", "main~1")
    prs = [
        pr("fix/open", tip, number=1),
        pr("fix/open", tip, state="open", number=2),
        pr("fix/open-landed", anc, merged=True, number=3),
        pr("fix/open-landed", anc, state="open", number=4),
    ]
    reap_all(repo, prs=prs, dry_run=True)
    out = lines_of(capsys)
    assert f"KEEP branch=fix/open reason=open-pr where=remote tip={tip}" in out
    assert f"KEEP branch=fix/open-landed reason=open-pr where=remote tip={anc}" in out
    assert {"fix/open", "fix/open-landed"} <= set(remote_heads_of(repo))


def test_s9_pre_delete_recheck_open_pr_keeps_non_worker_head(repo, capsys):
    tip = remote_only_branch(repo, "fix/x")
    closed_pr = pr("fix/x", tip, number=1)
    opened = pr("fix/x", tip, state="open", number=2)
    pulls = lambda state: [pr("unrelated-x", OTHER_SHA, merged=True, number=999)] + (  # noqa: E731
        [opened] if state == "open" else [closed_pr]
    )
    reap_all(repo, pulls=pulls)
    out = lines_of(capsys)
    assert not any(ln.startswith("REAP") for ln in out)
    assert "kept=2" in out[-1] and "recheck=done" in out[-1]
    assert "fix/x" in remote_heads_of(repo)


def test_s10_non_worker_heads_never_read_issue_states(repo, capsys):
    tip = remote_only_branch(repo, "fix/foo")
    remote_only_branch(repo, "fix/worker-12-x")
    git(repo, "push", "-q", "origin", "main~1:refs/heads/docs/done")
    reads = []

    def counting(needed):
        reads.append(set(needed))
        return {}

    prs = [pr("fix/foo", tip, number=3)]
    reap_all(repo, prs=prs, issue_states=counting, dry_run=True)
    out = "\n".join(lines_of(capsys))
    assert "WOULD-REAP branch=fix/foo" in out and "WOULD-REAP branch=docs/done" in out
    assert "KEEP branch=fix/worker-12-x reason=unlanded-no-pr" in out
    reap_all(repo, prs=prs, issue_states=counting)
    assert "fix/foo" not in remote_heads_of(repo) and "docs/done" not in remote_heads_of(repo)
    assert reads == []


def test_s11_all_scope_lists_every_head_pattern(repo, capsys):
    remote_only_branch(repo, "a/b/c")
    seen = []
    reap_all(repo, remote_heads=recording_heads(repo, seen), dry_run=True)
    assert seen == ["refs/heads/*"]
    assert any(
        ln.startswith("KEEP branch=a/b/c reason=unlanded-no-pr where=remote")
        for ln in lines_of(capsys)
    )


def test_s12_scope_usage_errors(repo):
    git(repo, "branch", "keep-me", "main")
    before = branches(repo)
    base = ["--repo", str(repo), "reap-orphans"]
    for argv in (
        [*base, "--local-only", "--remote-scope", "all"],
        [*base, "--remote-scope", "bogus"],
    ):
        with pytest.raises(SystemExit) as exc:
            readopt.main(argv)
        assert exc.value.code == 2
    with pytest.raises(ValueError):
        readopt.reap_orphans(repo, slug=SLUG, now=FAR, remote_scope="x")
    assert branches(repo) == before


def test_s13_all_scope_leaves_worker_head_decisions_unchanged(repo, capsys):
    remote_only_branch(repo, "worker-40-x")
    remote_only_branch(repo, "worker-41-x")
    issues = {40: "closed", 41: "open"}
    worker_lines = {}
    for scope in ("worker", "all"):
        reap(repo, issues=issues, do_local=False, remote_scope=scope, dry_run=True)
        worker_lines[scope] = [ln for ln in lines_of(capsys) if "branch=worker-" in ln]
    assert worker_lines["worker"] == worker_lines["all"]
    joined = "\n".join(worker_lines["all"])
    assert "WOULD-REAP branch=worker-40-x reason=issue-closed where=remote" in joined
    assert "KEEP branch=worker-41-x reason=unlanded-open-issue where=remote" in joined
    reap_all(repo, issues=issues)
    assert any(
        ln.startswith("REAPED branch=worker-40-x reason=issue-closed where=remote")
        for ln in lines_of(capsys)
    )
    assert "worker-40-x" not in remote_heads_of(repo) and "worker-41-x" in remote_heads_of(repo)


def test_s14_unsafe_remote_names_never_reach_git_or_delete(repo, capsys):
    main_tip = git(repo, "rev-parse", "main")
    real = readopt.make_git(repo)
    calls = []

    def spy(args):
        calls.append(list(args))
        return real(args)

    deleted = []
    reap_all(
        repo,
        git=spy,
        remote_heads=lambda pat: [("-x", main_tip), ("é", main_tip)],
        remote_delete=lambda items: deleted.append(items) or {},
        dry_run=True,
    )
    out = "\n".join(lines_of(capsys))
    assert f"KEEP branch=-x reason=unsafe-name where=remote tip={main_tip}" in out
    assert f"KEEP branch=%C3%A9 reason=unsafe-name where=remote tip={main_tip}" in out
    assert "é" not in out
    assert not any(a == "-x" or "é" in a for c in calls for a in c)
    assert deleted == []


def test_s14b_unsafe_remote_names_never_deleted_in_a_real_run(repo, capsys):
    main_tip = git(repo, "rev-parse", "main")
    real = readopt.make_git(repo)
    calls = []

    def spy(args):
        calls.append(list(args))
        return real(args)

    deleted = []
    assert (
        reap_all(
            repo,
            git=spy,
            remote_heads=lambda pat: [("-x", main_tip), ("é", main_tip)],
            remote_delete=lambda items: deleted.append(list(items)) or {},
        )
        == 0
    )
    out = "\n".join(lines_of(capsys))
    assert "kept=2 failed=0" in out and "reaped_remote=0" in out
    assert not any(ln.startswith(("REAPED", "REAP-FAILED")) for ln in out.splitlines())
    assert not any(a == "-x" or "é" in a for c in calls for a in c)
    assert deleted == []


def test_s15_zero_unique_commit_non_worker_head_reaped_as_landed_ancestor(repo, capsys):
    git(repo, "push", "-q", "origin", "main:refs/heads/fix/same-as-main")
    tip = git(repo, "rev-parse", "main")
    reap_all(repo)
    assert f"REAPED branch=fix/same-as-main reason=landed-ancestor where=remote pr=- tip={tip}" in (
        lines_of(capsys)
    )
    assert "fix/same-as-main" not in remote_heads_of(repo)


def test_s15b_zero_unique_commit_non_worker_head_within_grace_is_kept(repo, capsys):
    git(repo, "push", "-q", "origin", "main:refs/heads/fix/same-as-main")
    tip = git(repo, "rev-parse", "main")
    committed = int(git(repo, "log", "-1", "--format=%ct", tip))
    reap_all(repo, now=committed + 3600, dry_run=True)
    assert any(
        ln.startswith("KEEP branch=fix/same-as-main reason=grace where=remote")
        for ln in lines_of(capsys)
    )
    assert "fix/same-as-main" in remote_heads_of(repo)


def test_s16_worker_scope_filters_non_worker_names_even_if_listing_returns_them(repo, capsys):
    tip = git(repo, "rev-parse", "main~1")
    git(repo, "push", "-q", "origin", "main~1:refs/heads/fix/foo")
    reap(
        repo,
        do_local=False,
        dry_run=True,
        remote_heads=lambda pat: [("fix/foo", tip), ("worker-9-x", tip)],
    )
    out = lines_of(capsys)
    assert not any("fix/foo" in ln for ln in out)
    assert any("branch=worker-9-x" in ln for ln in out)


def test_s17_cli_remote_scope_default_and_explicit_plumbing(repo, monkeypatch):
    seen = []
    monkeypatch.setattr(readopt, "reap_orphans", lambda r, **kw: seen.append(kw) or 0)
    base = ["--repo", str(repo), "reap-orphans"]
    assert readopt.main(base) == 0
    assert readopt.main([*base, "--remote-scope", "all"]) == 0
    assert readopt.main([*base, "--remote-scope", "worker"]) == 0
    assert readopt.main([*base, "--local-only"]) == 0
    assert [kw["remote_scope"] for kw in seen] == ["worker", "all", "worker", "worker"]


# ---------------------------------------------------------------------------
# #2288 delete-head
# ---------------------------------------------------------------------------

DH_SLUG = ("acme", "proj")


def push_head(repo: Path, ref: str, rev: str = "main~1") -> str:
    git(repo, "push", "-q", "origin", f"{rev}:refs/heads/{ref}")
    return git(repo, "rev-parse", rev)


def origin_refs(repo: Path) -> str:
    return git(repo, "ls-remote", "--heads", "origin")


def make_pr(ref, sha, *, state="closed", merged=False, head_repo="acme/proj", default="main"):
    return {
        "state": state,
        "merged_at": "2026-01-01T00:00:00Z" if merged else None,
        "base": {"repo": {"full_name": "Acme/Proj", "default_branch": default}},
        "head": {
            "ref": ref,
            "sha": sha,
            "repo": None if head_repo is None else {"full_name": head_repo},
        },
    }


def dh(repo, pr, **kw):
    kw.setdefault("open_pulls_for", lambda b: [])
    kw.setdefault("open_pulls_based_on", lambda b: [])
    return readopt.delete_head(
        repo, 7, git=readopt.make_git(repo), get_pull=lambda n: pr, slug=DH_SLUG, **kw
    )


def test_dh_deletes_exactly_the_pr_head_sha_no_archive_needed(repo):
    """#2314: a closed same-repo PR's head stays reachable via refs/pull/N/head, so no
    archive ref is written; the CAS delete removes only a head still at the PR head sha."""
    tip = push_head(repo, "fix/x")
    deleted = []

    def rdel(items):
        deleted.extend(items)
        return {b: True for b, _ in items}

    assert dh(repo, make_pr("fix/x", tip), remote_delete=rdel) == 0
    assert deleted == [("fix/x", tip)]
    assert git(repo, "for-each-ref", "refs/archive/") == ""


def test_dh1_closed_pr_head_deleted_on_origin(repo, capsys):
    tip = push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", tip)) == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"DELETED pr=#7 branch=fix/x tip={tip}"
    assert "refs/heads/fix/x" not in origin_refs(repo)


def test_dh2_second_run_already_gone(repo, capsys):
    tip = push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", tip)) == 0
    assert dh(repo, make_pr("fix/x", tip)) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "ALREADY-GONE pr=#7 branch=fix/x"


def test_dh3_never_pushed_no_delete_attempted(repo, capsys):
    tip = git(repo, "rev-parse", "main")
    calls = []
    assert dh(repo, make_pr("fix/x", tip), remote_delete=lambda i: calls.append(i) or {}) == 0
    assert calls == []
    assert "ALREADY-GONE" in capsys.readouterr().out


@pytest.mark.parametrize(
    "ref", ["main", "audit-log", "release/0.5.x", "audit/overseer-cycle-x", "trunk"]
)
def test_dh4_protected_names_kept(repo, capsys, ref):
    tip = push_head(repo, ref) if ref != "main" else git(repo, "rev-parse", "main")
    boom = lambda *a: pytest.fail("remote must not be touched")  # noqa: E731
    pr = make_pr(ref, tip, default="trunk" if ref == "trunk" else "main")
    assert dh(repo, pr, remote_heads=boom, remote_delete=boom) == 3
    assert f"KEPT pr=#7 branch={ref} reason=protected-name" in capsys.readouterr().out
    assert ref == "main" or f"refs/heads/{ref}" in origin_refs(repo)


def test_dh5_open_pr_kept(repo, capsys):
    tip = push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", tip, state="open")) == 3
    assert "reason=pr-open" in capsys.readouterr().out
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh6_other_open_pr_on_same_head_kept(repo, capsys):
    tip = push_head(repo, "fix/x")
    other = [{"head": {"repo": {"full_name": "ACME/proj"}}}]
    assert dh(repo, make_pr("fix/x", tip), open_pulls_for=lambda b: other) == 3
    assert "reason=open-pr" in capsys.readouterr().out
    assert "refs/heads/fix/x" in origin_refs(repo)


@pytest.mark.parametrize("payload", [None, {"number": 9}, "x"])
@pytest.mark.parametrize("seam", ["open_pulls_for", "open_pulls_based_on"])
def test_dh6b_indeterminate_pr_lookup_kept(repo, capsys, seam, payload):
    tip = push_head(repo, "fix/x")
    deletes = []
    rc = dh(
        repo,
        make_pr("fix/x", tip),
        remote_delete=lambda i: deletes.append(i) or {},
        **{seam: lambda b: payload},
    )
    assert rc == 3
    assert "KEPT pr=#7 branch=fix/x reason=pr-lookup-indeterminate" in capsys.readouterr().out
    assert deletes == []
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh6c_genuine_empty_lookups_still_delete(repo):
    tip = push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", tip), open_pulls_for=lambda b: []) == 0
    assert "refs/heads/fix/x" not in origin_refs(repo)


def test_dh7_moved_tip_kept(repo, capsys):
    old = push_head(repo, "fix/x", "main~1")
    git(repo, "push", "-q", "origin", "main:refs/heads/fix/x")
    assert dh(repo, make_pr("fix/x", old)) == 3
    now = git(repo, "rev-parse", "main")
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == f"KEPT pr=#7 branch=fix/x reason=moved expected={old} tip={now}"
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh7b_base_of_open_pr_kept(repo, capsys):
    tip = push_head(repo, "fix/x")
    asked = []

    def based(b):
        asked.append(b)
        return [{"number": 9}]

    assert dh(repo, make_pr("fix/x", tip), open_pulls_based_on=based) == 3
    assert asked == ["fix/x"]
    assert "KEPT pr=#7 branch=fix/x reason=base-of-open-pr" in capsys.readouterr().out
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh7c_base_lookup_failure_fails_closed(repo, capsys):
    tip = push_head(repo, "fix/x")

    def boom(b):
        raise readopt.github.GitHubError("api down")

    assert dh(repo, make_pr("fix/x", tip), open_pulls_based_on=boom) == 2
    assert "ERROR pr=#7" in capsys.readouterr().out
    assert "refs/heads/fix/x" in origin_refs(repo)


@pytest.mark.parametrize("head_repo", [None, "other/proj"])
def test_dh8_fork_kept(repo, capsys, head_repo):
    tip = push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", tip, head_repo=head_repo)) == 3
    assert "reason=fork" in capsys.readouterr().out
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh8b_unsafe_name_printed_encoded(repo, capsys):
    tip = git(repo, "rev-parse", "main")
    assert dh(repo, make_pr("fix/x\x1b[31m", tip)) == 3
    out = capsys.readouterr().out
    assert "\x1b" not in out and "reason=unsafe-name" in out


def test_dh9_missing_pr_and_github_error_fail_closed(repo, capsys):
    tip = push_head(repo, "fix/x")
    assert dh(repo, None) == 2
    assert "ERROR pr=#7 reason=PR #7 not found" in capsys.readouterr().out

    def boom(n):
        raise readopt.github.GitHubError("api down")

    rc = readopt.delete_head(
        repo,
        7,
        git=readopt.make_git(repo),
        get_pull=boom,
        slug=DH_SLUG,
        open_pulls_for=lambda b: [],
    )
    assert rc == 2
    assert capsys.readouterr().out.splitlines()[-1].startswith("ERROR pr=#7")
    assert "refs/heads/fix/x" in origin_refs(repo)
    assert tip


def test_dh9b_foreign_repo_pr_is_error(repo, capsys):
    tip = push_head(repo, "fix/x")
    pr = make_pr("fix/x", tip)
    pr["base"]["repo"]["full_name"] = "other/proj"
    assert dh(repo, pr) == 2
    assert "not in this repository" in capsys.readouterr().out


def test_dh9c_unreadable_sha_is_error(repo, capsys):
    push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", "nothex")) == 2
    assert "SHA unreadable" in capsys.readouterr().out


def test_dh10_open_pr_lookup_failure_fails_closed(repo, capsys):
    tip = push_head(repo, "fix/x")

    def boom(b):
        raise readopt.github.GitHubError("api down")

    assert dh(repo, make_pr("fix/x", tip), open_pulls_for=boom) == 2
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh11_push_timeout_is_error(repo, capsys):
    tip = push_head(repo, "fix/x")
    rc = dh(repo, make_pr("fix/x", tip), remote_delete=lambda i: {"fix/x": readopt.PUSH_TIMEOUT})
    assert rc == 2
    assert "outcome unknown" in capsys.readouterr().out


def test_dh12_rejected_push_then_gone_is_already_gone(repo, capsys):
    tip = push_head(repo, "fix/x")

    def lose_race(items):
        git(repo, "push", "-q", "origin", ":refs/heads/fix/x")
        return {"fix/x": False}

    assert dh(repo, make_pr("fix/x", tip), remote_delete=lose_race) == 0
    assert "ALREADY-GONE" in capsys.readouterr().out


def test_dh12b_rejected_push_still_present_is_error(repo, capsys):
    tip = push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", tip), remote_delete=lambda i: {"fix/x": False}) == 2
    assert "push rejected" in capsys.readouterr().out
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh13_tail_match_noise_ignored(repo, capsys):
    tip = push_head(repo, "fix/x")
    push_head(repo, "x/refs/heads/fix/x")
    assert dh(repo, make_pr("fix/x", tip)) == 0
    refs = origin_refs(repo)
    assert "refs/heads/x/refs/heads/fix/x" in refs
    assert not any(ln.endswith("\trefs/heads/fix/x") for ln in refs.splitlines())


def test_dh14_is_protected_branch():
    for name in ("main", "audit-log", "release/0.5.x", "audit/overseer-cycle-x"):
        assert readopt.is_protected_branch(name)
    for name in ("mainline", "release", "audit-logs", "fix/release/x"):
        assert not readopt.is_protected_branch(name)


@pytest.mark.parametrize("bad", ["0", "-1", "abc"])
def test_dh15_cli_rejects_bad_pr(repo, bad):
    with pytest.raises(SystemExit) as exc:
        readopt.main(["--repo", str(repo), "delete-head", "--pr", bad])
    assert exc.value.code == 2


def test_dh16_merged_pr_head_deleted(repo, capsys):
    tip = push_head(repo, "fix/x")
    assert dh(repo, make_pr("fix/x", tip, merged=True)) == 0
    assert "DELETED" in capsys.readouterr().out
    assert "refs/heads/fix/x" not in origin_refs(repo)


def test_dh17_cli_plumbs_pr_number(repo, monkeypatch):
    seen = []
    monkeypatch.setattr(readopt, "delete_head", lambda r, n, **kw: seen.append(n) or 3)
    assert readopt.main(["--repo", str(repo), "delete-head", "--pr", "12"]) == 3
    assert seen == [12]


def test_dh18_remote_phase_unavailable_is_error_and_deletes_nothing(repo, monkeypatch, capsys):
    tip = push_head(repo, "fix/x")
    monkeypatch.setattr(readopt, "_remote_ops", lambda git, r: None)
    assert dh(repo, make_pr("fix/x", tip)) == 2
    assert "reason=remote phase unavailable" in capsys.readouterr().out
    assert "refs/heads/fix/x" in origin_refs(repo)


def test_dh19_open_pr_from_other_repo_does_not_block_delete(repo, capsys):
    tip = push_head(repo, "fix/x")
    other = [{"head": {"repo": {"full_name": "stranger/proj"}}}]
    assert dh(repo, make_pr("fix/x", tip), open_pulls_for=lambda b: other) == 0
    assert "DELETED" in capsys.readouterr().out
    assert "refs/heads/fix/x" not in origin_refs(repo)


# ---------------------------------------------------------------------------
# #2288 S4 branch-counts (TD-2288-S4 C1-C14)
# ---------------------------------------------------------------------------

# Copied from bin/hos-cron (_BC_RE), like RO_EVENT_RE, so the regex and the output
# cannot drift apart.
BC_RE = re.compile(
    r"^BRANCH-COUNTS role=(worker|overseer) local=([0-9]+|unknown)"
    r" local_recorded=([0-9]+|unknown) remote=([0-9]+|unknown|skipped)"
    r" threshold=([0-9]+) over=([01])"
    r"( keep_age_m=([0-9]+|unknown) keep_mode=(on|dry-run|unknown) keep_total=([0-9]+|unknown)"
    r" keep=(none|unknown|[a-z-]+:[0-9]+(,[a-z-]+:[0-9]+)*))?$"
)
BC_SHA = "a" * 40


def bc_heads(*names):
    return lambda pat: [(n, BC_SHA) for n in names]


def bc(repo, capsys, **kw):
    kw.setdefault("slug", ("o", "r"))
    rc = readopt.branch_counts(repo, role=kw.pop("role", "worker"), **kw)
    out = capsys.readouterr().out.splitlines()
    report = [ln for ln in out if ln.startswith("BRANCH-COUNTS")]
    assert len(report) == 1
    return rc, report[0], out


def bc_branches(repo, *names, current=None):
    for n in names:
        make_branch(repo, n)
    if current:
        git(repo, "checkout", "-q", current)


def test_c1_local_excludes_protected_and_current(repo, capsys):
    bc_branches(repo, "cur", "a", "b", "release/x", current="cur")
    rc, line, out = bc(repo, capsys, remote_heads=bc_heads("main"), pulls=fake_pulls([]))
    assert rc == 0
    assert "local=2 " in line and "remote=0 " in line and " over=0 " in line
    assert out == [line]


def test_c2_branch_in_other_worktree_not_counted(repo, capsys, tmp_path):
    bc_branches(repo, "a")
    git(repo, "worktree", "add", "-q", "-b", "w", str(tmp_path / "wt"), "main")
    _, line, _ = bc(repo, capsys, local_only=True)
    assert "local=1 " in line


def test_c3_remote_strays(repo, capsys):
    heads = bc_heads("main", "audit-log", "fix/open", "fix/stray", "worker-1-x")
    prs = fake_pulls([pr("fix/open", BC_SHA, state="open", number=5)])
    _, line, _ = bc(repo, capsys, remote_heads=heads, pulls=prs)
    assert "remote=2 " in line


def test_c4_fork_pr_does_not_shield_head(repo, capsys):
    fork = pr("fix/stray", BC_SHA, state="open", number=6)
    fork["head"]["repo"]["full_name"] = "stranger/proj"
    _, line, _ = bc(
        repo, capsys, remote_heads=bc_heads("main", "fix/stray"), pulls=fake_pulls([fork])
    )
    assert "remote=1 " in line


def test_c5_remote_failures_give_unknown(repo, capsys, monkeypatch):
    bc_branches(repo, *[f"x{i}" for i in range(7)])

    def api_down(state):
        raise readopt.github.GitHubError("api down")

    _, line, _ = bc(repo, capsys, remote_heads=bc_heads("main"), pulls=api_down, threshold=5)
    assert "remote=unknown" in line and "local=7 " in line and " over=1 " in line

    def ls_fail(pat):
        raise readopt.GitError("ls-remote failed")

    rc, line, _ = bc(repo, capsys, remote_heads=ls_fail, pulls=fake_pulls([]))
    assert rc == 0 and "remote=unknown" in line and "local=7 " in line

    git(repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    rc, line, out = bc(repo, capsys)
    assert rc == 0 and "remote=unknown" in line and "local=7 " in line
    assert any("GH_TOKEN unset" in ln for ln in out)


def test_c5_unknown_remote_alone_is_not_over(repo, capsys):
    def api_down(state):
        raise readopt.github.GitHubError("api down")

    _, line, _ = bc(repo, capsys, remote_heads=bc_heads("main"), pulls=api_down)
    assert "remote=unknown" in line and " over=0 " in line


def test_c6_local_only_never_touches_remote(repo, capsys):
    calls = []

    def heads(pat):
        calls.append("heads")
        return []

    def pulls(state):
        calls.append("pulls")
        return []

    _, line, _ = bc(repo, capsys, local_only=True, remote_heads=heads, pulls=pulls)
    assert "remote=skipped" in line and calls == []


def test_c7_threshold_boundaries(repo, capsys):
    bc_branches(repo, *[f"x{i}" for i in range(5)])
    _, line, out = bc(repo, capsys, local_only=True, threshold=5)
    assert " over=0 " in line and out == [line]
    bc_branches(repo, "x5")
    _, line, out = bc(repo, capsys, local_only=True, threshold=5)
    assert " over=1 " in line
    assert out[1].startswith("WARN: branch count above threshold role=worker local=6 ")
    assert out[1].endswith("(#2288)")
    _, line, _ = bc(repo, capsys, local_only=True, threshold=0)
    assert " over=1 " in line


def test_c7_remote_count_alone_drives_over_at_threshold_boundary(repo, capsys):
    five = bc_heads("main", *[f"s{i}" for i in range(5)])
    _, line, out = bc(repo, capsys, remote_heads=five, pulls=fake_pulls([]), threshold=5)
    assert "local=0 " in line and "remote=5 " in line and " over=0 " in line
    assert out == [line]
    six = bc_heads("main", *[f"s{i}" for i in range(6)])
    _, line, out = bc(repo, capsys, remote_heads=six, pulls=fake_pulls([]), threshold=5)
    assert "local=0 " in line and "remote=6 " in line and " over=1 " in line
    assert out[1].startswith("WARN: branch count above threshold ")


def test_c8_never_deletes(repo, capsys, monkeypatch):
    bc_branches(repo, "a", "b")
    git(repo, "push", "-q", "origin", "a")
    seen = []
    base = readopt.make_git(repo)

    def recording(args):
        seen.append(list(args))
        return base(args)

    def forbidden(*a, **k):
        raise AssertionError("branch-counts must never delete")

    monkeypatch.setattr(readopt, "_push_delete", forbidden)
    monkeypatch.setattr(readopt, "_delete_branch", forbidden)
    refs = lambda: git(repo, "for-each-ref")  # noqa: E731
    local_before = refs()
    origin = repo.parent / "origin.git"
    remote_before = git(origin, "for-each-ref")
    readopt.branch_counts(
        repo,
        role="worker",
        git=recording,
        remote_heads=bc_heads("main", "a"),
        pulls=fake_pulls([]),
        slug=("o", "r"),
    )
    capsys.readouterr()
    for argv in seen:
        assert argv[0] not in ("push", "update-ref")
        assert not (argv[0] == "branch" and "-D" in argv)
    assert refs() == local_before and git(origin, "for-each-ref") == remote_before


def test_c9_unsafe_remote_names_counted_not_printed(repo, capsys):
    heads = bc_heads("main", "-weird", "naïve", "bad\nname")
    _, line, out = bc(repo, capsys, remote_heads=heads, pulls=fake_pulls([]))
    assert "remote=3 " in line and BC_RE.match(line)
    text = "\n".join(out)
    assert "weird" not in text and "ve" not in text.replace("remote", "").replace("over", "")
    assert "ï" not in text and "bad" not in text


def test_c10_for_each_ref_failure_gives_unknown_local(repo, capsys):
    base = readopt.make_git(repo)

    def failing(args):
        return (1, "") if args[0] == "for-each-ref" else base(args)

    rc, line, _ = bc(repo, capsys, git=failing, local_only=True)
    assert rc == 0 and "local=unknown local_recorded=unknown" in line


def test_c11_report_line_matches_cron_regex(repo, capsys):
    for kw in ({"local_only": True}, {"remote_heads": bc_heads("main"), "pulls": fake_pulls([])}):
        for role in ("worker", "overseer"):
            _, line, _ = bc(repo, capsys, role=role, **kw)
            assert BC_RE.match(line)


def test_c12_recorded_subcount(repo, capsys):
    bc_branches(repo, "cur", "a", "b", current="cur")
    write_record(repo, "a")
    write_record(repo, "cur")
    _, line, _ = bc(repo, capsys, local_only=True)
    assert "local=2 local_recorded=1 " in line


def test_c12_recorded_branches_still_count_toward_over(repo, capsys):
    names = [f"x{i}" for i in range(6)]
    bc_branches(repo, *names)
    for n in names:
        write_record(repo, n)
    _, line, _ = bc(repo, capsys, local_only=True, threshold=5)
    assert "local=6 local_recorded=6 " in line and " over=1 " in line


def test_c13_detached_head_is_normal_and_rc128_is_unknown(repo, capsys):
    bc_branches(repo, "a", "b")
    git(repo, "checkout", "-q", "--detach")
    _, line, _ = bc(repo, capsys, local_only=True)
    assert "local=2 " in line
    base = readopt.make_git(repo)

    def broken(args):
        return (128, "") if args[0] == "symbolic-ref" else base(args)

    _, line, _ = bc(repo, capsys, git=broken, local_only=True)
    assert "local=unknown local_recorded=unknown" in line


def test_c14_store_dir_failure_gives_unknown_recorded(repo, capsys, monkeypatch):
    bc_branches(repo, "a", "b")

    def boom(git_, repo_):
        raise readopt.GitError("no store")

    monkeypatch.setattr(readopt, "store_dir", boom)
    rc, line, _ = bc(repo, capsys, local_only=True)
    assert rc == 0 and "local=2 local_recorded=unknown" in line


def test_branch_counts_cli_always_exits_zero(repo, capsys):
    assert (
        readopt.main(["--repo", str(repo), "branch-counts", "--role", "overseer", "--local-only"])
        == 0
    )
    assert BC_RE.match(capsys.readouterr().out.strip())
    with pytest.raises(SystemExit) as exc:
        readopt.main(["--repo", str(repo), "branch-counts", "--role", "bogus"])
    assert exc.value.code == 2


def test_c5_no_origin_gives_unknown_remote_and_warns(repo, capsys):
    git(repo, "remote", "remove", "origin")
    bc_branches(repo, "a")
    rc, line, out = bc(repo, capsys)
    assert rc == 0 and "remote=unknown" in line and "local=1 " in line
    assert "WARN: remote phase skipped — no origin remote" in out


def test_c9_unsafe_names_never_printed_exact_output(repo, capsys):
    heads = bc_heads("main", "-weird", "naïve", "bad\nname")
    _, line, out = bc(repo, capsys, remote_heads=heads, pulls=fake_pulls([]))
    # Exactly the one report line (counts only): no branch name fragment can appear.
    assert out == [line]
    assert line == (
        "BRANCH-COUNTS role=worker local=0 local_recorded=0 remote=3 threshold=40 over=0"
        + KEEP_UNKNOWN
    )


def test_c8_never_calls_remote_delete(repo, capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(readopt, "_push_delete", lambda *a, **k: calls.append("push"))
    monkeypatch.setattr(
        readopt, "reap_orphans", lambda *a, **k: calls.append("reap") or 0, raising=False
    )
    bc(repo, capsys, remote_heads=bc_heads("main", "fix/stray"), pulls=fake_pulls([]))
    assert calls == []


def _run_cli(repo, *args):
    root = Path(readopt.__file__).resolve().parents[2]
    env = {**os.environ, "GH_TOKEN": ""}
    return subprocess.run(
        ["python3", "-u", "-m", "scripts.automation.readopt", "--repo", str(repo), *args],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_real_cli_output_passes_the_shell_regex(repo):
    """Real subprocess output (stdout+stderr merged as hos-cron does) must match the
    regex extracted from bin/hos-cron, evaluated by bash itself."""
    src = (Path(readopt.__file__).resolve().parents[2] / "bin" / "hos-cron").read_text()
    m = re.search(r"^\s*_BC_RE='([^']+)'$", src, re.M)
    assert m, "_BC_RE not found in bin/hos-cron"
    for role, extra in (("overseer", ["--local-only"]), ("worker", [])):
        r = _run_cli(repo, "branch-counts", "--role", role, *extra)
        assert r.returncode == 0, r.stderr
        # Worker with an unparseable origin prints a WARN first; hos-cron scans for the
        # first fully matching line, so the report may follow other output.
        reports = [
            ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith("BRANCH-COUNTS")
        ]
        assert len(reports) == 1, r.stdout + r.stderr
        first = reports[0]
        check = subprocess.run(
            ["bash", "-c", '[[ "$1" =~ $2 ]] && echo "${BASH_REMATCH[1]}"', "_", first, m.group(1)],
            capture_output=True,
            text=True,
        )
        assert check.stdout.strip() == role, (first, check.stderr)


# =============================================================================
# #2293 archive-before-delete (refs/archive/reap/*) and --list-archives
# =============================================================================


def archive_name(branch: str, tip: str) -> str:
    return f"refs/archive/reap/{branch}@{tip[:12]}"


def d2_branch(repo, name="worker-30-x"):
    return make_branch(repo, name, "a.txt", "unlanded\n")


def test_a1_local_d2_writes_archive_ref_and_reaped_line_carries_it(repo, capsys):
    tip = d2_branch(repo)
    reap(repo, issues={30: "closed"})
    out = lines_of(capsys)
    ref = archive_name("worker-30-x", tip)
    assert "worker-30-x" not in branches(repo)
    assert git(repo, "rev-parse", ref) == tip
    assert any(
        ln.startswith("REAPED branch=worker-30-x reason=issue-closed")
        and ln.endswith(f" tip={tip}")
        for ln in out
    )
    assert not any(ln.startswith(("REAPED", "REAP-FAILED")) and "archive=" in ln for ln in out)
    archived = f"ARCHIVED branch=worker-30-x where=local ref={ref} tip={tip}"
    assert archived in out
    assert out.index(archived) < next(i for i, ln in enumerate(out) if ln.startswith("REAPED"))
    assert out[-1].endswith(" archived=1 shallow=0 abort_reason=none")


def test_a2_archive_at_different_sha_blocks_deletion(repo, capsys):
    tip = d2_branch(repo)
    git(repo, "update-ref", archive_name("worker-30-x", tip), "main")
    reap(repo, issues={30: "closed"})
    out = lines_of(capsys)
    assert "worker-30-x" in branches(repo)
    assert any("KEEP branch=worker-30-x reason=archive-failed" in ln for ln in out)
    # kept=2: the checked-out main plus the archive-failed branch
    assert "kept=2" in out[-1] and "failed=0" in out[-1] and "archived=0" in out[-1]
    assert git(repo, "rev-parse", archive_name("worker-30-x", tip)) != tip


def test_a2b_update_ref_failure_blocks_deletion(repo, capsys):
    tip = d2_branch(repo)
    flaky = _failing_git(repo, fail_prefix=("update-ref", archive_name("worker-30-x", tip)))
    reap(repo, issues={30: "closed"}, git=flaky)
    out = lines_of(capsys)
    assert "worker-30-x" in branches(repo)
    assert any("reason=archive-failed" in ln for ln in out)
    assert "kept=2" in out[-1]
    assert not git(repo, "for-each-ref", "refs/archive/")


def test_a2c_read_back_mismatch_blocks_deletion(repo, capsys):
    d2_branch(repo)
    real = readopt.make_git(repo)

    def run(args):
        if list(args[:3]) == ["rev-parse", "--verify", "-q"]:
            return 0, "1" * 40
        return real(args)

    reap(repo, issues={30: "closed"}, git=run)
    out = lines_of(capsys)
    assert "worker-30-x" in branches(repo)
    assert any("reason=archive-failed" in ln for ln in out)
    assert "kept=2" in out[-1] and "archived=0" in out[-1]


def test_a3_existing_archive_at_same_tip_is_idempotent(repo, capsys):
    tip = d2_branch(repo)
    git(repo, "update-ref", archive_name("worker-30-x", tip), tip)
    reap(repo, issues={30: "closed"})
    out = lines_of(capsys)
    assert "worker-30-x" not in branches(repo)
    assert any(ln.startswith("ARCHIVED branch=worker-30-x") for ln in out)
    assert any(ln.startswith("REAPED branch=worker-30-x") for ln in out)
    assert git(repo, "rev-parse", archive_name("worker-30-x", tip)) == tip


def test_a4_remote_d2_archives_before_delete_and_gates_the_batch(repo, capsys):
    tips = {}
    for n in ("a", "b", "c"):
        name = f"worker-30-{n}"
        tips[name] = make_branch(repo, name, "a.txt", f"unlanded {n}\n")
        push_branch(repo, name)
        git(repo, "branch", "-D", name)
    order = []

    def rarchive(items):
        order.append(("archive", list(items)))
        return {
            "worker-30-a": True,
            "worker-30-b": False,
            "worker-30-c": readopt.PUSH_TIMEOUT,
        }

    def rdelete(items):
        order.append(("delete", list(items)))
        return {b: True for b, _ in items}

    reap(
        repo,
        issues={30: "closed"},
        do_local=False,
        remote_heads=recording_heads(repo, []),
        remote_delete=rdelete,
        remote_archive=rarchive,
    )
    out = lines_of(capsys)
    assert [k for k, _ in order] == ["archive", "delete"]
    assert order[0][1] == sorted((n, t) for n, t in tips.items())
    assert order[1][1] == [("worker-30-a", tips["worker-30-a"])]
    ref_a = archive_name("worker-30-a", tips["worker-30-a"])
    assert any(ln.startswith("REAPED branch=worker-30-a") for ln in out)
    assert f"ARCHIVED branch=worker-30-a where=remote ref={ref_a} tip={tips['worker-30-a']}" in out
    for n in ("b", "c"):
        want = f"KEEP branch=worker-30-{n} reason=archive-failed where=remote"
        assert any(want in ln for ln in out)
    assert not any("REAPED branch=worker-30-b" in ln for ln in out)
    assert "reaped_remote=1" in out[-1] and "kept=2" in out[-1] and "archived=1" in out[-1]
    # best-effort local copy exists too
    assert git(repo, "rev-parse", ref_a) == tips["worker-30-a"]


def test_a4b_remote_d2_without_archive_runner_fails_closed(repo, capsys):
    tip = make_branch(repo, "worker-30-x", "a.txt", "unlanded\n")
    push_branch(repo, "worker-30-x")
    git(repo, "branch", "-D", "worker-30-x")
    deleted = []
    reap(
        repo,
        issues={30: "closed"},
        do_local=False,
        remote_heads=recording_heads(repo, []),
        remote_delete=lambda items: deleted.extend(items) or {},
    )
    assert not deleted
    assert any("KEEP branch=worker-30-x reason=archive-failed" in ln for ln in lines_of(capsys))
    assert tip


def test_a5_non_archive_reasons_write_no_archive_ref(repo, capsys):
    tip = make_branch(repo, "worker-7-m", "a.txt", "merged work\n")
    git(repo, "branch", "worker-7-anc", "main")
    tip2 = make_branch(repo, "worker-8-c", "a.txt", "closed pr work\n")
    reap(
        repo,
        prs=[pr("worker-7-m", tip, merged=True, number=2), pr("worker-8-c", tip2, number=3)],
        issues={7: "open", 8: "closed"},
    )
    out = lines_of(capsys)
    reasons = {"pr-merged", "landed-ancestor", "pr-closed"}
    assert {re.search(r"reason=(\S+)", ln).group(1) for ln in out if ln.startswith("REAPED")} == (
        reasons
    )
    assert not any("archive=" in ln for ln in out)
    assert not git(repo, "for-each-ref", "refs/archive/")
    assert out[-1].endswith(" archived=0 shallow=0 abort_reason=none")


def test_a6_selectors_ignore_archive_refs(repo, capsys):
    tip = d2_branch(repo)
    reap(repo, issues={30: "closed"})
    capsys.readouterr()
    assert git(repo, "rev-parse", archive_name("worker-30-x", tip)) == tip
    assert not git(repo, "for-each-ref", "refs/heads/worker-30-*")
    reap(repo, issues={30: "closed"})
    out = lines_of(capsys)
    assert not any("worker-30-x" in ln for ln in out)
    assert swc._started_stages(str(repo), [30]) == {}
    readopt.prune_attempts(repo, 30, issue_closed=True, issue_state=lambda n: "closed")
    assert git(repo, "rev-parse", archive_name("worker-30-x", tip)) == tip


def test_a7_restore_recreates_branch_at_old_tip(repo):
    tip = d2_branch(repo)
    reap(repo, issues={30: "closed"})
    assert "worker-30-x" not in branches(repo)
    git(repo, "branch", "worker-30-x", archive_name("worker-30-x", tip))
    assert git(repo, "rev-parse", "worker-30-x") == tip


def test_a8_dry_run_prints_archive_and_writes_nothing(repo, capsys):
    tip = d2_branch(repo)
    reap(repo, issues={30: "closed"}, dry_run=True)
    out = lines_of(capsys)
    assert any(
        ln.startswith("WOULD-REAP branch=worker-30-x reason=issue-closed")
        and ln.endswith(f"archive={archive_name('worker-30-x', tip)}")
        for ln in out
    )
    assert not git(repo, "for-each-ref", "refs/archive/")
    assert "worker-30-x" in branches(repo)


def test_a9_archive_failure_does_not_consume_deletion_budget(repo, capsys):
    t1 = make_branch(repo, "worker-30-a", "a.txt", "one\n")
    make_branch(repo, "worker-30-b", "b.txt", "two\n")
    git(repo, "update-ref", archive_name("worker-30-a", t1), "main")  # blocks only -a
    reap(repo, issues={30: "closed"}, max_deletions=1)
    out = lines_of(capsys)
    assert any("KEEP branch=worker-30-a reason=archive-failed" in ln for ln in out)
    assert any(ln.startswith("REAPED branch=worker-30-b") for ln in out)
    assert not any(ln.startswith("DEFERRED") for ln in out)


def test_a10_push_archive_parses_porcelain_and_timeout():
    items = [("worker-1-a", "a" * 40), ("worker-1-b", "b" * 40)]
    ref_a = archive_name(*items[0])
    seen = []

    def run(args, timeout):
        seen.append(list(args))
        return 0, f"To x\n*\t{'a' * 40}:{ref_a}\t[new reference]\n!\tb:c\t[rejected]\nDone\n"

    got = readopt._push_archive(run, "u", items)
    assert got == {"worker-1-a": True, "worker-1-b": False}
    assert "--force" not in " ".join(seen[0]) and f"{'a' * 40}:{ref_a}" in seen[0]
    assert readopt._push_archive(lambda a, t: (readopt._RC_TIMEOUT, ""), "u", items) == {
        "worker-1-a": readopt.PUSH_TIMEOUT,
        "worker-1-b": readopt.PUSH_TIMEOUT,
    }


def test_a11_list_archives_lists_flags_old_and_deletes_nothing(repo, capsys):
    old = make_old_branch(repo, "worker-40-old")  # commit dated 2026-01-01
    git(repo, "checkout", "-q", "main")
    new = make_branch(repo, "worker-41-new", "b.txt", "n\n")
    git(repo, "update-ref", archive_name("worker-40-old", old), old)
    git(repo, "update-ref", archive_name("worker-41-new", new), new)
    before = ref_snapshot(repo)
    calls = readopt.github.gh_call_count()
    far = int(time.time()) + 30 * 86400
    assert readopt.list_archives(repo, now=far, age_days=45) == 0
    out = lines_of(capsys)
    assert readopt.github.gh_call_count() == calls
    assert ref_snapshot(repo) == before
    old_ln = next(ln for ln in out if "worker-40-old" in ln)
    new_ln = next(ln for ln in out if "worker-41-new" in ln)
    prefix = f"ARCHIVE ref={archive_name('worker-40-old', old)} tip={old} age_days="
    assert old_ln.startswith(prefix)
    assert old_ln.endswith("older-than=45d")
    assert "older-than" not in new_ln
    assert out[-1] == "ARCHIVES total=2 older=1 threshold_days=45"


def test_a12_cli_list_archives_never_reaps(repo, capsys):
    tip = d2_branch(repo)
    git(repo, "update-ref", archive_name("worker-30-x", tip), tip)
    assert readopt.main(["--repo", str(repo), "reap-orphans", "--list-archives"]) == 0
    out = lines_of(capsys)
    assert out[-1] == "ARCHIVES total=1 older=0 threshold_days=90"
    assert "worker-30-x" in branches(repo)


def test_a13_check_ref_format_failure_blocks_deletion(repo, capsys):
    d2_branch(repo)
    reap(
        repo,
        issues={30: "closed"},
        git=_failing_git(repo, fail_prefix=("check-ref-format",), rc=1),
    )
    out = lines_of(capsys)
    assert "worker-30-x" in branches(repo)
    assert any("KEEP branch=worker-30-x reason=archive-failed" in ln for ln in out)
    assert not any(ln.startswith("REAPED") for ln in out)
    assert not git(repo, "for-each-ref", "refs/archive/")


def test_a14_remote_archive_raising_keeps_ref_and_skips_delete(repo, capsys):
    make_branch(repo, "worker-30-x", "a.txt", "unlanded\n")
    push_branch(repo, "worker-30-x")
    git(repo, "branch", "-D", "worker-30-x")
    deleted = []

    def boom(items):
        raise RuntimeError("network down")

    reap(
        repo,
        issues={30: "closed"},
        do_local=False,
        remote_heads=recording_heads(repo, []),
        remote_delete=lambda items: deleted.extend(items) or {},
        remote_archive=boom,
    )
    out = lines_of(capsys)
    assert not deleted
    assert any(ln.startswith("WARN: remote archive failed") for ln in out)
    assert any("KEEP branch=worker-30-x reason=archive-failed where=remote" in ln for ln in out)
    assert "worker-30-x" in remote_heads_of(repo)


def test_a15_remote_archive_failure_still_uses_budget_so_later_ref_is_deferred(repo, capsys):
    for n in ("a", "b"):
        make_branch(repo, f"worker-30-{n}", "a.txt", f"unlanded {n}\n")
        push_branch(repo, f"worker-30-{n}")
        git(repo, "branch", "-D", f"worker-30-{n}")
    reap(
        repo,
        issues={30: "closed"},
        do_local=False,
        max_deletions=1,
        remote_heads=recording_heads(repo, []),
        remote_delete=lambda items: {b: True for b, _ in items},
        remote_archive=lambda items: {b: False for b, _ in items},
    )
    out = lines_of(capsys)
    assert any("KEEP branch=worker-30-a reason=archive-failed" in ln for ln in out)
    assert any(ln.startswith("DEFERRED branch=worker-30-b") for ln in out)


def test_a16_reaped_lines_match_hos_cron_event_regex(repo, capsys):
    """bin/hos-cron audits REAPED lines with an END-ANCHORED regex; an archived reap must
    still match it (#2293 regression). The literal is read from the file, not copied."""
    text = (Path(__file__).resolve().parents[2] / "bin" / "hos-cron").read_text()
    found = re.findall(r"^\s*_RB_EVENT_RE='([^']+)'$", text, re.MULTILINE)
    assert len(found) == 1
    event_re = re.compile(found[0])
    tip = d2_branch(repo)
    reap(repo, issues={30: "closed"})
    reaped = lines_of(capsys, "REAPED")
    assert len(reaped) == 1
    m = event_re.match(reaped[0])
    assert m and m.group(2) == "worker-30-x" and m.group(7) == tip


def _real_push_runner(repo: Path):
    def run(args, timeout):
        proc = subprocess.run(
            ["git", "-C", str(repo), *IDENT, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout

    return run


def test_a17_push_archive_real_bare_repo_creates_ref_at_tip_and_is_idempotent(repo, tmp_path):
    tip = make_branch(repo, "worker-50-a", "a.txt", "unlanded\n")
    origin = str(tmp_path / "origin.git")
    run = _real_push_runner(repo)
    items = [("worker-50-a", tip)]
    ref = readopt._archive_ref("worker-50-a", tip)
    assert readopt._push_archive(run, origin, items) == {"worker-50-a": True}
    assert git(tmp_path / "origin.git", "rev-parse", ref) == tip
    # Second push: porcelain "=" (up to date) still counts as archived.
    assert readopt._push_archive(run, origin, items) == {"worker-50-a": True}


def test_a18_push_archive_real_bare_repo_failure_is_false_and_never_forces(repo, tmp_path):
    tip = make_branch(repo, "worker-50-b", "a.txt", "unlanded\n")
    run = _real_push_runner(repo)
    bad = str(tmp_path / "does-not-exist.git")
    assert readopt._push_archive(run, bad, [("worker-50-b", tip)]) == {"worker-50-b": False}
    # A ref already at a different sha is rejected, not overwritten.
    origin = tmp_path / "origin.git"
    ref = readopt._archive_ref("worker-50-b", tip)
    # Divergent (not an ancestor of tip) so a non-forced push is a rejected non-ff.
    other = make_branch(repo, "worker-50-other", "b.txt", "divergent\n")
    git(repo, "push", "-q", "origin", "worker-50-other")
    git(origin, "update-ref", ref, other)
    assert readopt._push_archive(run, str(origin), [("worker-50-b", tip)]) == {"worker-50-b": False}
    assert git(origin, "rev-parse", ref) == other


def test_a19_push_archive_chunks_over_push_chunk(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(readopt, "PUSH_CHUNK", 2)
    tips = []
    for i in range(3):
        name = f"worker-6{i}-c"
        tips.append((name, make_branch(repo, name, "a.txt", f"w{i}\n")))
    calls = []
    inner = _real_push_runner(repo)

    def run(args, timeout):
        calls.append(args)
        return inner(args, timeout)

    got = readopt._push_archive(run, str(tmp_path / "origin.git"), tips)
    assert got == {n: True for n, _ in tips}
    assert len(calls) == 2


def test_a20_list_archives_rc2_when_for_each_ref_fails(repo, capsys):
    def bad(args):
        return 1, ""

    assert readopt.list_archives(repo, git=bad) == 2
    assert "listing archives failed" in capsys.readouterr().err


# =============================================================================
# #2313/#2329: D4 is local-only under --remote-scope all; the loud git-error WARN
# =============================================================================


def test_d4_review_name_does_not_apply_to_remote_heads_under_remote_scope_all(repo, capsys):
    # D4 is local-only (#2329): a remote head merely named like a review copy is somebody's
    # real branch, so it is never reaped as review-pr-done.
    tip = remote_only_branch(repo, "pr-7-review")
    prs = [pr("worker-x", tip, merged=True, number=7)]
    assert reap_all(repo, prs=prs, dry_run=True) == 0
    out = lines_of(capsys)
    assert not any("review-pr-done" in ln or "review-stale" in ln for ln in out)
    assert not any(ln.startswith("WOULD-REAP branch=pr-7-review") for ln in out)
    assert any("KEEP branch=pr-7-review reason=unlanded-no-pr where=remote" in ln for ln in out)


def test_d4_review_name_remote_head_untouched_by_default_worker_scope(repo, capsys):
    remote_only_branch(repo, "pr-7-review")
    seen = []
    reap(
        repo,
        do_local=False,
        prs=[pr("worker-x", "0" * 40, merged=True, number=7)],
        remote_heads=lambda pat: seen.append(pat) or [],
        dry_run=True,
    )
    assert seen == ["refs/heads/worker-*"]
    assert not any("pr-7-review" in ln for ln in lines_of(capsys))


def test_git_error_keeps_over_threshold_print_warn_with_first_stderr(repo, capsys):
    for i in range(readopt.GIT_ERROR_WARN_THRESHOLD + 1):
        make_branch(repo, f"worker-9{i}-x", f"f{i}.txt", "w\n")
    real = readopt.make_git(repo)

    def run(args):
        if list(args[:2]) == ["merge-tree", "--write-tree"]:
            run.first_error = (
                run.first_error or "fatal: Unable to create 'x.lock': Read-only file system"
            )
            return 2, ""
        return real(args)

    run.first_error = ""
    issues = {90 + i: "open" for i in range(readopt.GIT_ERROR_WARN_THRESHOLD + 1)}
    assert reap(repo, issues=issues, git=run, dry_run=True) == 0
    out = lines_of(capsys)
    n = readopt.GIT_ERROR_WARN_THRESHOLD + 1
    assert (
        f"WARN: git-error KEEPs={n} exceeds {readopt.GIT_ERROR_WARN_THRESHOLD}"
        " — first stderr: fatal: Unable to create 'x.lock': Read-only file system"
    ) in out


def test_git_error_keeps_at_threshold_print_no_warn(repo, capsys):
    for i in range(readopt.GIT_ERROR_WARN_THRESHOLD):
        make_branch(repo, f"worker-8{i}-x", f"f{i}.txt", "w\n")
    run = _failing_git(repo, fail_prefix=("merge-tree", "--write-tree"), rc=2)
    issues = {80 + i: "open" for i in range(readopt.GIT_ERROR_WARN_THRESHOLD)}
    reap(repo, issues=issues, git=run, dry_run=True)
    assert not any(ln.startswith("WARN: git-error") for ln in lines_of(capsys))


def test_make_git_first_error_keeps_first_fatal_only(repo: Path) -> None:
    run = readopt.make_git(repo)
    assert run.first_error == ""  # type: ignore[attr-defined]
    assert run(["status", "--porcelain"])[0] == 0
    assert run.first_error == ""  # type: ignore[attr-defined]  # rc 0 never records
    rc, _ = run(["rev-parse", "--verify", "-q", "refs/heads/no-such"])
    assert rc != 0 and run.first_error == ""  # type: ignore[attr-defined]  # silent failure
    rc, _ = run(["rev-parse", "--verify", "bogus-ref-one^{commit}"])
    assert rc != 0
    first = run.first_error  # type: ignore[attr-defined]
    assert first.lower().startswith("fatal:") and "single revision" in first
    run(["rev-parse", "--verify", "bogus-ref-two^{commit}"])
    assert run.first_error == first  # type: ignore[attr-defined]


def test_make_git_first_error_ignores_warning_only_stderr(repo: Path, tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    shim = fake_bin / "git"
    shim.write_text("#!/bin/sh\necho 'warning: something benign' >&2\nexit 1\n")
    shim.chmod(0o755)
    old = os.environ["PATH"]
    os.environ["PATH"] = f"{fake_bin}:{old}"
    try:
        run = readopt.make_git(repo)
        assert run(["anything"])[0] == 1
    finally:
        os.environ["PATH"] = old
    assert run.first_error == ""  # type: ignore[attr-defined]


# --- #2314 round 2: archive-failure paths, ancestry-error handling, escaping ---------------


def _failing_archive_git(repo: Path, fail_branch: str, cause: str = "fatal: boom"):
    """Real git runner whose archive-ref ``update-ref`` (create-only, 4 args) fails for
    ``fail_branch`` and records ``cause`` as ``window_error``."""
    real = readopt.make_git(repo)

    def run(args):
        if args[0] == "update-ref" and len(args) == 4 and f"/{fail_branch}@" in args[1]:
            run.window_error = cause  # type: ignore[attr-defined]
            return 128, ""
        return real(args)

    run.window_error = ""  # type: ignore[attr-defined]
    return run


def test_prune_archive_failure_prints_sanitized_cause_warn(attempts, capsys):
    run = _failing_archive_git(attempts, "worker-20-old", "fatal: boom\x1b[31m\nKEEP forged")
    readopt.prune_attempts(attempts, 20, git=run)
    out = capsys.readouterr().out
    warns = [ln for ln in out.splitlines() if ln.startswith("WARN: archive of 'worker-20-old'")]
    assert len(warns) == 1
    assert "failed: fatal: boom" in warns[0]
    # newline injection is collapsed (_one_line); the forged text stays on the WARN line
    assert not any(ln.startswith("KEEP forged") for ln in out.splitlines())
    assert "boom\x1b[31m KEEP forged" in warns[0]


def test_prune_archive_failure_without_cause_prints_no_warn(attempts, capsys):
    run = _failing_archive_git(attempts, "worker-20-old", cause="")
    readopt.prune_attempts(attempts, 20, git=run)
    out = capsys.readouterr().out
    assert "reason=archive-failed" in out
    assert "WARN: archive of" not in out


def test_prune_archive_failure_does_not_touch_remote_but_others_proceed(attempts, capsys):
    tips = {b: git(attempts, "rev-parse", b) for b in ("worker-20-old", "worker-20-mid")}
    deleted_remote: list = []

    def rdel(items):
        deleted_remote.extend(items)
        return {b: True for b, _ in items}

    failed: list = []
    deleted = readopt.prune_attempts(
        attempts,
        20,
        git=_failing_archive_git(attempts, "worker-20-old"),
        remote_heads=lambda pat: list(tips.items()),
        remote_delete=rdel,
        open_pr=_no_open_pr,
        slug=SLUG,
        archive_failed=failed,
    )
    out = capsys.readouterr().out
    assert deleted == ["worker-20-mid"]
    assert failed == ["worker-20-old"]
    assert deleted_remote == [("worker-20-mid", tips["worker-20-mid"])]
    assert "worker-20-old" in branches(attempts)
    assert "worker-20-mid" not in branches(attempts)
    assert (
        "worker-20-old where=remote" not in out and "branch=worker-20-old where=remote" not in out
    )
    assert git(attempts, "for-each-ref", "refs/archive/reap/worker-20-old*") == ""


def test_prune_cli_exits_3_yet_deletes_the_archivable_branch(attempts, monkeypatch):
    real = readopt._write_local_archive
    monkeypatch.setattr(
        readopt,
        "_write_local_archive",
        lambda g, b, t: False if b == "worker-20-old" else real(g, b, t),
    )
    rc = readopt.main(["--repo", str(attempts), "prune-attempts", "--issue", "20"])
    assert rc == 3
    assert "worker-20-old" in branches(attempts)
    assert "worker-20-mid" not in branches(attempts)


def test_tip_on_base_only_rc_zero_means_landed():
    for rc, expected in ((0, True), (1, False), (128, False)):
        assert readopt._tip_on_base(lambda a, rc=rc: (rc, ""), "a" * 40, "origin/main") is expected


def test_prune_unreadable_ancestry_is_treated_as_not_landed_and_archived(attempts, capsys):
    real = readopt.make_git(attempts)

    def run(args):
        if args[:2] == ["merge-base", "--is-ancestor"]:
            return 128, ""
        return real(args)

    run.first_error = ""  # type: ignore[attr-defined]
    tip = git(attempts, "rev-parse", "worker-20-old")
    readopt.prune_attempts(attempts, 20, git=run)
    assert git(attempts, "rev-parse", f"refs/archive/reap/worker-20-old@{tip[:12]}") == tip
    assert "worker-20-old" not in branches(attempts)


def test_prune_archive_failure_without_collector_does_not_crash(attempts, capsys):
    deleted = readopt.prune_attempts(
        attempts, 20, git=_failing_archive_git(attempts, "worker-20-old")
    )
    assert "worker-20-old" not in deleted
    assert "worker-20-old" in branches(attempts)


def test_prune_dry_run_archive_field_is_escaped(repo, capsys):
    make_dated_branch(repo, "worker-40-é", "2026-01-01T00:00:00Z")
    make_dated_branch(repo, "worker-40-new", "2026-03-01T00:00:00Z")
    tip = git(repo, "rev-parse", "worker-40-é")
    readopt.prune_attempts(repo, 40, dry_run=True)
    assert (
        f"archive=refs%2Farchive%2Freap%2Fworker-40-%C3%A9%40{tip[:12]}" in capsys.readouterr().out
    )


def test_fmt_archive_field_exact_escaped_output():
    d = readopt._Decision(readopt._Ref("b", "local", "a" * 40), True, "issue-closed")
    line = readopt._fmt("WOULD-REAP", d, archive="refs/archive/x\x1b[31m y")
    assert line.endswith(" archive=refs%2Farchive%2Fx%1B%5B31m%20y")


# --- #2314 round 3: exception-safe archive writes, shallow-clone refusal ---------------------


def _raising_git(repo: Path, matches, exc=None):
    """Real git runner that raises ``exc`` for every call ``matches(args)`` accepts."""
    real = readopt.make_git(repo)
    exc = exc or subprocess.TimeoutExpired("git", 1)

    def run(args):
        if matches(args):
            raise exc
        return real(args)

    run.first_error = ""  # type: ignore[attr-defined]
    return run


def _archive_update_ref(branch):
    return lambda a: a[0] == "update-ref" and len(a) == 4 and f"/{branch}@" in a[1]


def _shallow_git(repo: Path, answer=(0, "true")):
    real = readopt.make_git(repo)

    def run(args):
        if list(args) == ["rev-parse", "--is-shallow-repository"]:
            return answer
        return real(args)

    run.first_error = ""  # type: ignore[attr-defined]
    return run


def test_prune_archive_write_exception_keeps_branch_and_continues(attempts, capsys):
    run = _raising_git(attempts, _archive_update_ref("worker-20-mid"))
    failed: list = []
    deleted = readopt.prune_attempts(attempts, 20, git=run, archive_failed=failed)
    out = capsys.readouterr().out
    tip = git(attempts, "rev-parse", "worker-20-mid")
    assert deleted == ["worker-20-old"]
    assert failed == ["worker-20-mid"]
    assert "worker-20-mid" in branches(attempts)
    assert f"KEEP branch=worker-20-mid reason=archive-failed where=local tip={tip}" in out
    assert "WARN: archive of 'worker-20-mid' raised:" in out
    assert "DELETED branch=worker-20-old" in out


def test_prune_ancestry_exception_keeps_every_branch(attempts, capsys):
    run = _raising_git(attempts, lambda a: a[:2] == ["merge-base", "--is-ancestor"], OSError("x"))
    failed: list = []
    deleted = readopt.prune_attempts(attempts, 20, git=run, archive_failed=failed)
    out = capsys.readouterr().out
    assert deleted == []
    assert sorted(failed) == ["worker-20-mid", "worker-20-old"]
    assert {"worker-20-old", "worker-20-mid"} <= branches(attempts)
    assert out.count("reason=archive-failed where=local") == 2
    assert out.count("WARN: archive of") == 2


def test_prune_cli_exits_3_on_archive_exception(attempts, monkeypatch):
    run = _raising_git(attempts, _archive_update_ref("worker-20-old"))
    monkeypatch.setattr(readopt, "make_git", lambda repo: run)
    assert readopt.main(["--repo", str(attempts), "prune-attempts", "--issue", "20"]) == 3
    assert "worker-20-old" in branches(attempts)
    assert "worker-20-mid" not in branches(attempts)


def test_reap_remote_archive_ok_but_local_copy_raises_still_deletes_remote(repo, capsys):
    tip = make_branch(repo, "worker-30-x", "a.txt", "unlanded\n")
    push_branch(repo, "worker-30-x")
    git(repo, "branch", "-D", "worker-30-x")
    deleted: list = []

    def rdelete(items):
        deleted.extend(items)
        return {b: True for b, _ in items}

    rc = reap(
        repo,
        issues={30: "closed"},
        do_local=False,
        remote_heads=recording_heads(repo, []),
        remote_delete=rdelete,
        remote_archive=lambda items: {b: True for b, _ in items},
        git=_raising_git(repo, _archive_update_ref("worker-30-x")),
    )
    out = lines_of(capsys)
    assert rc == 0
    assert deleted == [("worker-30-x", tip)]
    assert any(ln.startswith("WARN: local archive ref not written for worker-30-x:") for ln in out)
    assert any(ln.startswith("REAPED branch=worker-30-x") for ln in out)


def test_reap_local_archive_exception_keeps_branch(repo, capsys):
    d2_branch(repo)
    rc = reap(
        repo,
        issues={30: "closed"},
        git=_raising_git(repo, _archive_update_ref("worker-30-x")),
    )
    out = lines_of(capsys)
    assert rc == 0
    assert "worker-30-x" in branches(repo)
    assert any("KEEP branch=worker-30-x reason=archive-failed" in ln for ln in out)
    assert any(ln.startswith("WARN: archive of worker-30-x raised:") for ln in out)
    assert not any(ln.startswith("REAPED") for ln in out)


def test_is_shallow_only_false_output_with_rc_0_is_full_clone():
    cases = [((0, "false"), False), ((0, "true"), True), ((128, "false"), True), ((0, ""), True)]
    for answer, expected in cases:
        assert readopt._is_shallow(lambda a, answer=answer: answer) is expected


def test_is_shallow_exception_fails_closed():
    def boom(args):
        raise OSError("no git")

    assert readopt._is_shallow(boom) is True


def test_is_shallow_false_on_real_full_clone(repo):
    assert readopt._is_shallow(readopt.make_git(repo)) is False


@pytest.mark.parametrize("answer", [(0, "true"), (128, "")])
def test_prune_shallow_or_unknown_deletes_nothing(attempts, capsys, answer):
    failed: list = []
    deleted = readopt.prune_attempts(
        attempts, 20, git=_shallow_git(attempts, answer), archive_failed=failed
    )
    out = capsys.readouterr().out
    assert deleted == []
    assert sorted(failed) == ["worker-20-mid", "worker-20-old"]
    assert {"worker-20-old", "worker-20-mid", "worker-20-new"} <= branches(attempts)
    assert "WARN: shallow clone — prune-attempts refuses to delete; keeping all 2 attempt(s)" in out
    tip = git(attempts, "rev-parse", "worker-20-old")
    assert f"KEEP branch=worker-20-old reason=shallow-clone where=local tip={tip}" in out
    assert git(attempts, "for-each-ref", "refs/archive/") == ""
    assert "DELETED" not in out


def test_prune_shallow_cli_exits_3(attempts, monkeypatch):
    run = _shallow_git(attempts)
    monkeypatch.setattr(readopt, "make_git", lambda repo: run)
    assert readopt.main(["--repo", str(attempts), "prune-attempts", "--issue", "20"]) == 3
    assert {"worker-20-old", "worker-20-mid"} <= branches(attempts)


def test_prune_shallow_dry_run_warns_and_previews(attempts, capsys):
    deleted = readopt.prune_attempts(attempts, 20, git=_shallow_git(attempts), dry_run=True)
    out = capsys.readouterr().out
    assert "WARN: shallow clone" in out
    assert sorted(deleted) == ["worker-20-mid", "worker-20-old"]
    assert "WOULD-DELETE branch=worker-20-old" in out
    assert "reason=shallow-clone" not in out


def test_prune_full_clone_unchanged_by_shallow_check(attempts, capsys):
    deleted = readopt.prune_attempts(attempts, 20, git=_shallow_git(attempts, (0, "false")))
    assert sorted(deleted) == ["worker-20-mid", "worker-20-old"]
    assert "shallow" not in capsys.readouterr().out


@pytest.mark.parametrize("answer", [(0, "true"), (128, "")])
def test_reap_orphans_shallow_refuses_with_exit_2_and_deletes_nothing(repo, capsys, answer):
    d2_branch(repo)
    rc = reap(repo, issues={30: "closed"}, git=_shallow_git(repo, answer))
    out = lines_of(capsys)
    assert rc == 2
    assert "worker-30-x" in branches(repo)
    assert any(ln.startswith("WARN: shallow clone — reap-orphans refuses") for ln in out)
    assert out[-1].startswith("SUMMARY") and "aborted=1" in out[-1]
    assert git(repo, "for-each-ref", "refs/archive/") == ""


def test_reap_orphans_shallow_dry_run_warns_and_previews(repo, capsys):
    d2_branch(repo)
    rc = reap(repo, issues={30: "closed"}, git=_shallow_git(repo), dry_run=True)
    out = lines_of(capsys)
    assert rc == 0
    assert any(ln.startswith("WARN: shallow clone") and "dry run" in ln for ln in out)
    assert any(ln.startswith("WOULD-REAP branch=worker-30-x") for ln in out)


# --- #2314 mutation hardening: exact WARN texts and carried causes ---------------------------


def test_prune_archive_exception_warn_carries_sanitized_cause(attempts, capsys):
    run = _raising_git(
        attempts, _archive_update_ref("worker-20-mid"), OSError("disk exploded\nKEEP forged")
    )
    readopt.prune_attempts(attempts, 20, git=run)
    out = capsys.readouterr().out
    warns = [ln for ln in out.splitlines() if ln.startswith("WARN: archive of 'worker-20-mid'")]
    assert warns == ["WARN: archive of 'worker-20-mid' raised: disk exploded KEEP forged"]


def test_prune_archive_failure_with_runner_lacking_first_error_prints_no_cause(attempts, capsys):
    real = _failing_archive_git(attempts, "worker-20-old")

    def run(args):  # a plain callable: no ``first_error`` attribute at all
        return real(args)

    failed: list = []
    readopt.prune_attempts(attempts, 20, git=run, archive_failed=failed)
    out = capsys.readouterr().out
    assert failed == ["worker-20-old"]
    assert "reason=archive-failed" in out
    assert "WARN: archive of" not in out


def test_prune_shallow_warn_text_depends_on_dry_run(attempts, capsys):
    readopt.prune_attempts(attempts, 20, git=_shallow_git(attempts), dry_run=True)
    dry = capsys.readouterr().out.splitlines()
    assert "WARN: shallow clone — ancestry checks are unreliable; dry run continues" in dry
    assert not any("refuses to delete" in ln for ln in dry)
    readopt.prune_attempts(attempts, 20, git=_shallow_git(attempts))
    real = capsys.readouterr().out.splitlines()
    assert not any("ancestry checks are unreliable" in ln for ln in real)


def test_reap_orphans_shallow_warn_text_is_exact_per_mode(repo, capsys):
    d2_branch(repo)
    reap(repo, issues={30: "closed"}, git=_shallow_git(repo), dry_run=True)
    dry = lines_of(capsys)
    assert "WARN: shallow clone — reap-orphans refuses to delete; dry run continues" in dry
    reap(repo, issues={30: "closed"}, git=_shallow_git(repo))
    real = lines_of(capsys)
    assert "WARN: shallow clone — reap-orphans refuses to delete; nothing deleted" in real


# --- #2405: SUMMARY carries shallow= and abort_reason= (appended fields) ----------------------


def _summary_line(capsys):
    (line,) = lines_of(capsys, "SUMMARY")
    return line


def test_summary_shallow_real_run_reports_shallow_clone_abort(repo, capsys):
    d2_branch(repo)
    assert reap(repo, issues={30: "closed"}, git=_shallow_git(repo)) == 2
    assert _summary_line(capsys).endswith(" shallow=1 abort_reason=shallow-clone")


def test_summary_shallow_dry_run_warns_preview_unreliable(repo, capsys):
    d2_branch(repo)
    assert reap(repo, issues={30: "closed"}, git=_shallow_git(repo), dry_run=True) == 0
    out = lines_of(capsys)
    assert (
        "WARN: shallow clone — dry-run preview is unreliable; a real run will delete nothing" in out
    )
    assert out[-1].endswith(" shallow=1 abort_reason=none")
    assert " aborted=0 " in out[-1]


def test_summary_full_clone_reports_shallow_0_and_no_abort(repo, capsys):
    d2_branch(repo)
    assert reap(repo, issues={30: "closed"}, git=_shallow_git(repo, (0, "false"))) == 0
    out = lines_of(capsys)
    assert out[-1].endswith(" shallow=0 abort_reason=none")
    assert not any("unreliable" in ln for ln in out)


def test_summary_setup_git_error_reports_unknown_shallow(repo, capsys):
    run = _failing_git(repo, fail_prefix=("rev-parse", "origin/main^{tree}"))
    assert reap(repo, git=run) == 2
    assert _summary_line(capsys).endswith(
        " aborted=1 remote_skipped=0 recheck=none archived=0 shallow=- abort_reason=git-error"
    )


def test_summary_listing_failure_reports_listing_failed(repo, capsys):
    def pulls(state):
        raise RuntimeError("api down")

    git(repo, "branch", "worker-6-y", "main")
    assert readopt.reap_orphans(repo, slug=SLUG, now=FAR, pulls=pulls) == 2
    assert _summary_line(capsys).endswith(" shallow=0 abort_reason=listing-failed")


def test_reap_local_archive_exception_warn_carries_cause_and_keeps(repo, capsys):
    d2_branch(repo)
    rc = reap(
        repo,
        issues={30: "closed"},
        git=_raising_git(repo, _archive_update_ref("worker-30-x"), OSError("disk exploded")),
    )
    out = lines_of(capsys)
    assert rc == 0
    assert "WARN: archive of worker-30-x raised: disk exploded" in out
    assert "worker-30-x" in branches(repo)


def _remote_d2_reap(repo, **kwargs):
    deleted: list = []

    def rdelete(items):
        deleted.extend(items)
        return {b: True for b, _ in items}

    rc = reap(
        repo,
        issues={30: "closed"},
        do_local=False,
        remote_heads=recording_heads(repo, []),
        remote_delete=rdelete,
        remote_archive=lambda items: {b: True for b, _ in items},
        **kwargs,
    )
    return rc, deleted


def _remote_only_d2_branch(repo):
    tip = make_branch(repo, "worker-30-x", "a.txt", "unlanded\n")
    push_branch(repo, "worker-30-x")
    git(repo, "branch", "-D", "worker-30-x")
    return tip


def test_reap_remote_local_copy_exception_warn_carries_cause(repo, capsys):
    tip = _remote_only_d2_branch(repo)
    rc, deleted = _remote_d2_reap(
        repo, git=_raising_git(repo, _archive_update_ref("worker-30-x"), OSError("disk exploded"))
    )
    out = lines_of(capsys)
    assert rc == 0
    assert deleted == [("worker-30-x", tip)]
    assert "WARN: local archive ref not written for worker-30-x: disk exploded" in out


def test_reap_remote_local_copy_false_warns_without_cause(repo, capsys, monkeypatch):
    tip = _remote_only_d2_branch(repo)
    monkeypatch.setattr(readopt, "_write_local_archive", lambda g, b, t: False)
    rc, deleted = _remote_d2_reap(repo)
    out = lines_of(capsys)
    assert rc == 0
    assert deleted == [("worker-30-x", tip)]
    assert "WARN: local archive ref not written for worker-30-x" in out


def test_reap_remote_local_copy_written_prints_no_warn(repo, capsys):
    tip = _remote_only_d2_branch(repo)
    rc, deleted = _remote_d2_reap(repo)
    out = lines_of(capsys)
    assert rc == 0
    assert deleted == [("worker-30-x", tip)]
    assert git(repo, "rev-parse", f"refs/archive/reap/worker-30-x@{tip[:12]}") == tip
    assert not any(ln.startswith("WARN: local archive ref not written") for ln in out)


# --- #2401: per-branch archive cause, dry-run guard, shallow count --------------------------


def test_make_git_window_error_records_first_in_window_and_resets(repo):
    run = readopt.make_git(repo)
    assert run.window_error == ""  # type: ignore[attr-defined]
    run(["rev-parse", "--verify", "refs/heads/nope-one"])
    run(["cat-file", "-p", "0" * 40])
    run(["update-ref", "-d", "refs/heads/x", "bad"])
    first = run.window_error  # type: ignore[attr-defined]
    assert first
    run(["cat-file", "-p", "1" * 40])
    assert run.window_error == first  # type: ignore[attr-defined]
    run.window_error = ""  # type: ignore[attr-defined]
    run(["cat-file", "-p", "2" * 40])
    assert run.window_error  # type: ignore[attr-defined]  # window re-armed, not left empty
    assert run.window_error != first  # type: ignore[attr-defined]
    assert "2" * 40 in run.window_error  # type: ignore[attr-defined]  # the NEW failure's text
    assert run.first_error == first  # type: ignore[attr-defined]  # sticky, unlike the window


def test_make_git_window_error_captures_error_only_stderr(repo, monkeypatch):
    stderr = "hint: something benign\nerror: cannot lock ref 'refs/heads/x'\n"
    monkeypatch.setattr(
        readopt.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout="", stderr=stderr),
    )
    run = readopt.make_git(repo)
    assert run(["update-ref", "refs/heads/x", "bad"])[0] == 1
    assert run.window_error == "error: cannot lock ref 'refs/heads/x'"  # type: ignore[attr-defined]
    assert run.first_error == run.window_error  # type: ignore[attr-defined]


def test_make_git_reset_of_window_error_leaves_first_error(repo):
    run = readopt.make_git(repo)
    run(["cat-file", "-p", "0" * 40])
    first = run.first_error  # type: ignore[attr-defined]
    assert first
    run.window_error = ""  # type: ignore[attr-defined]
    assert run.first_error == first  # type: ignore[attr-defined]


def test_prune_archive_warn_names_its_own_cause_not_an_earlier_one(attempts, capsys):
    real = readopt.make_git(attempts)

    def run(args):
        if args[0] == "update-ref" and len(args) == 4 and "/worker-20-mid@" in args[1]:
            if not run.window_error:  # type: ignore[attr-defined]  # make_git's capture rule
                run.window_error = "fatal: later cause"  # type: ignore[attr-defined]
            return 128, ""
        return real(args)

    # An earlier, unrelated failure already filled the window on this same runner.
    run.window_error = "fatal: earlier cause"  # type: ignore[attr-defined]
    readopt.prune_attempts(attempts, 20, git=run)
    out = capsys.readouterr().out
    assert "WARN: archive of 'worker-20-mid' failed: fatal: later cause" in out
    assert "earlier cause" not in out


def test_prune_dry_run_tip_on_base_exception_warns_and_previews_all(attempts, capsys):
    run = _raising_git(attempts, lambda a: a[:2] == ["merge-base", "--is-ancestor"])
    deleted = readopt.prune_attempts(attempts, 20, git=run, dry_run=True)
    out = capsys.readouterr().out
    assert sorted(deleted) == ["worker-20-mid", "worker-20-old"]
    assert out.count("WARN: archive check of") == 2
    assert "WARN: archive check of 'worker-20-old' raised:" in out
    assert out.count("WOULD-DELETE") == 2
    assert out.count(" archive=") == 2


def test_prune_shallow_current_only_doomed_is_not_counted(repo, capsys, monkeypatch):
    make_dated_branch(repo, "worker-50-old", "2026-01-01T00:00:00Z")
    make_dated_branch(repo, "worker-50-new", "2026-03-01T00:00:00Z")
    git(repo, "checkout", "-q", "worker-50-old")
    run = _shallow_git(repo)
    failed: list = []
    readopt.prune_attempts(repo, 50, git=run, archive_failed=failed)
    out = capsys.readouterr().out
    assert "WARN: 'worker-50-old' is checked out — not deleting" in out
    assert "shallow" not in out
    assert failed == []
    monkeypatch.setattr(readopt, "make_git", lambda r: run)
    assert readopt.main(["--repo", str(repo), "prune-attempts", "--issue", "50"]) == 0


def test_prune_shallow_count_excludes_current_when_others_doomed(repo, capsys, monkeypatch):
    make_dated_branch(repo, "worker-51-a", "2026-01-01T00:00:00Z")
    make_dated_branch(repo, "worker-51-b", "2026-02-01T00:00:00Z")
    make_dated_branch(repo, "worker-51-new", "2026-03-01T00:00:00Z")
    git(repo, "checkout", "-q", "worker-51-a")
    run = _shallow_git(repo)
    failed: list = []
    readopt.prune_attempts(repo, 51, git=run, archive_failed=failed)
    out = capsys.readouterr().out
    assert "keeping all 1 attempt(s)" in out
    assert failed == ["worker-51-b"]
    monkeypatch.setattr(readopt, "make_git", lambda r: run)
    assert readopt.main(["--repo", str(repo), "prune-attempts", "--issue", "51"]) == 3


# =============================================================================
# #2556: narrowed batch signal + same-tip duplicate collapse
# =============================================================================


def _msg_branch(repo, name, *msgs):
    """Branch off main with one commit per message (each touches its own file)."""
    git(repo, "checkout", "-q", "-b", name, "main")
    for i, msg in enumerate(msgs):
        commit(repo, f"{name.replace('/', '_')}-{i}.txt", f"{i}\n", msg)
    git(repo, "checkout", "-q", "main")
    return git(repo, "rev-parse", name)


class _FakeLog:
    """git runner whose ``log`` returns canned output (everything else is not used)."""

    def __init__(self, out, rc=0):
        self.out, self.rc, self.calls = out, rc, []

    def __call__(self, args):
        self.calls.append(list(args))
        return self.rc, self.out


def _refs(out, branch="worker-5-x"):
    return readopt._commit_issue_refs(_FakeLog(out), "origin/main", "tip", branch, "o/r")


def test_refs_subject_counts_body_mention_does_not():
    assert _refs("feat: x (#2214, #2349)\n\nsee #2100 and Refs #1549\n\x00") == {2214, 2349}


def test_refs_second_commit_subject_is_a_subject():
    assert _refs("body only\n\nsee #1\n\x00fix(#1549): y\n\x00") == {1549}


@pytest.mark.parametrize(
    "body",
    ["Closes #12", "closed #12", "Fixes: #12", "fixed #12", "RESOLVES #12", "Resolved:  #12"],
)
def test_refs_closing_keyword_variants_count(body):
    assert _refs(f"subject\n\n{body}\n\x00") == {12}


def test_refs_closing_keyword_list_ends_at_first_non_reference_token():
    assert _refs("subject\n\nCloses #12 and see #13\n\x00") == {12}
    assert _refs("subject\n\nCloses #1 see #2\n\x00") == {1}


@pytest.mark.parametrize(
    "body",
    [
        "Closes #1, #2",
        "Fixes #1 and #2",
        "Resolves #1, #2, and #3",
        "Closes #1,#2 and #3",
    ],
)
def test_refs_closing_keyword_list_pins_every_listed_issue(body):
    expected = {1, 2, 3} if "#3" in body else {1, 2}
    assert _refs(f"subject\n\n{body}\n\x00") == expected


def test_refs_whitespace_only_list_pins_only_the_first_issue():
    # round 6: closing_keywords (and GitHub) chain with "," / "&" / "and", not whitespace
    assert _refs("subject\n\ncloses #1 #2 #3\n\x00") == {1}


def test_refs_keyword_must_be_word_bounded_and_adjacent():
    assert _refs("subject\n\nunfixed #12; prefix #13; closes the loop on #14\n\x00") == set()


def test_refs_branch_slug_tokens_count_cycle_suffix_does_not():
    name = "worker-2556-2100-narrow-261207182001-3089322"
    assert _refs("subject\n\x00", name) == {2100}
    assert _refs("subject\n\x00", "worker-9-261207182001-3089322") == set()
    assert _refs("subject\n\x00", "fix/12-thing") == set()


def test_refs_git_error_is_none():
    assert readopt._commit_issue_refs(_FakeLog("", rc=128), "b", "t", "worker-1-x", "o/r") is None


def test_refs_reads_nul_separated_messages():
    log = _FakeLog("s\x00")
    _refs("s\x00")
    readopt._commit_issue_refs(log, "origin/main", "tip", "worker-1-x", "o/r")
    assert log.calls == [["log", "--format=%B%x00", "origin/main..tip"]]


def _d2_lines(repo, capsys, issues, **kw):
    reap(repo, issues=issues, dry_run=True, **kw)
    return lines_of(capsys)


def test_d2_bare_body_mention_of_open_issue_is_reaped_archived(repo, capsys):
    _msg_branch(repo, "worker-80-x", "S1 work\n\nPart of the epic (#2100)")
    out = _d2_lines(repo, capsys, {80: "closed", 2100: "open"})
    assert any(
        ln.startswith("WOULD-REAP branch=worker-80-x reason=issue-closed") and "archive=" in ln
        for ln in out
    )
    reap(repo, issues={80: "closed", 2100: "open"})
    assert "worker-80-x" not in branches(repo)


def test_d2_closing_keyword_naming_open_issue_is_kept(repo, capsys):
    _msg_branch(repo, "worker-80-x", "S1 work\n\nCloses #2100")
    out = _d2_lines(repo, capsys, {80: "closed", 2100: "open"})
    assert any("KEEP branch=worker-80-x reason=issue-closed-batch-open" in ln for ln in out)


def test_d2_closing_keyword_list_keeps_when_only_second_issue_is_open(repo, capsys):
    _msg_branch(repo, "worker-80-x", "S1 work\n\nCloses #2100, #2101")
    out = _d2_lines(repo, capsys, {80: "closed", 2100: "closed", 2101: "open"})
    assert any("KEEP branch=worker-80-x reason=issue-closed-batch-open" in ln for ln in out)


def test_d2_subject_naming_open_issue_is_kept(repo, capsys):
    _msg_branch(repo, "worker-80-x", "feat: batch (#80, #2100)")
    out = _d2_lines(repo, capsys, {80: "closed", 2100: "open"})
    assert any("KEEP branch=worker-80-x reason=issue-closed-batch-open" in ln for ln in out)


def test_d2_branch_slug_naming_open_issue_is_kept_cycle_suffix_ignored(repo, capsys):
    name = "worker-80-2100-slug-261207182001-3089322"
    _msg_branch(repo, name, "plain work")
    out = _d2_lines(repo, capsys, {80: "closed", 2100: "open"})
    assert any(f"KEEP branch={name} reason=issue-closed-batch-open" in ln for ln in out)
    other = "worker-81-slug-261207182001-3089322"
    _msg_branch(repo, other, "plain work")
    out = _d2_lines(repo, capsys, {81: "closed", 261207182001: "open", 3089322: "open"})
    assert any(f"WOULD-REAP branch={other} reason=issue-closed" in ln for ln in out)


def _prune_attempt(repo, msg):
    _ref_commit(repo, "worker-20-old", msg)


def test_prune_closed_bare_body_mention_does_not_pin(attempts):
    _prune_attempt(attempts, "work\n\nPart of epic (#77)")
    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=_no_lookup
    )
    assert "worker-20-old" in deleted


def test_prune_closed_keyword_keeps_with_warn(attempts, capsys):
    _prune_attempt(attempts, "work\n\nCloses #77")
    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=lambda n: {77: "open"}
    )
    assert "worker-20-old" not in deleted and "worker-20-old" in branches(attempts)
    assert "WARN: 'worker-20-old' kept" in capsys.readouterr().out


def test_prune_closed_subject_keeps(attempts):
    _prune_attempt(attempts, "fix(#77): thing")
    deleted = readopt.prune_attempts(
        attempts, 20, issue_closed=True, issue_state=closed, issue_states=lambda n: {77: "open"}
    )
    assert "worker-20-old" not in deleted


def test_prune_closed_dry_run_deletes_nothing_for_narrowed_refs(attempts, capsys):
    _prune_attempt(attempts, "work\n\nPart of epic (#77)")
    before = branches(attempts)
    readopt.prune_attempts(
        attempts,
        20,
        issue_closed=True,
        dry_run=True,
        issue_state=closed,
        issue_states=_no_lookup,
    )
    assert "WOULD-DELETE branch=worker-20-old" in capsys.readouterr().out
    assert branches(attempts) == before


def test_2137_shape_three_attempts_citing_open_epic_all_pruned(repo, monkeypatch):
    monkeypatch.setattr(readopt, "_slug_from_origin", lambda git: SLUG)
    for n in ("a", "b", "c"):
        _msg_branch(repo, f"worker-2137-{n}", f"S{n} work\n\nPart of epic (#2100)\nRefs #1549")
    deleted = readopt.prune_attempts(
        repo, 2137, issue_closed=True, issue_state=closed, issue_states=_no_lookup
    )
    assert sorted(deleted) == ["worker-2137-a", "worker-2137-b", "worker-2137-c"]


def _dup_pair(repo, a="worker-90-a", b="worker-90-b"):
    tip = make_old_branch(repo, a)
    git(repo, "branch", b, a)
    return tip


def test_duplicate_tip_reaps_lesser_name_keeps_survivor(repo, capsys):
    tip = _dup_pair(repo)
    reap(repo, issues={90: "open"}, dry_run=True)
    assert any(
        "KEEP branch=worker-90-b reason=unlanded-open-issue" in ln for ln in lines_of(capsys)
    )
    reap(repo, issues={90: "open"})
    out = lines_of(capsys)
    assert f"REAPED branch=worker-90-a reason=duplicate-tip where=local pr=- tip={tip}" in out
    assert any(ln.startswith("ARCHIVED branch=worker-90-a ") for ln in out)
    assert branches(repo) >= {"worker-90-b"} and "worker-90-a" not in branches(repo)
    assert git(repo, "rev-parse", f"refs/archive/reap/worker-90-a@{tip[:12]}") == tip
    assert git(repo, "for-each-ref", "refs/archive/reap/worker-90-b*") == ""


def test_duplicate_tip_prefers_recorded_ref_over_greater_name(repo, capsys):
    _dup_pair(repo)
    write_record(repo, "worker-90-a")
    reap(repo, issues={90: "open"})
    out = lines_of(capsys)
    assert any(ln.startswith("REAPED branch=worker-90-b reason=duplicate-tip") for ln in out)
    assert "worker-90-a" in branches(repo)


def test_duplicate_tip_non_pending_ref_is_the_survivor(repo, capsys):
    _dup_pair(repo, "worker-90-a", "worker-90-b")
    git(repo, "branch", "worker-90-c", "worker-90-b")
    now = time.time() + 10 * 86400
    rec = write_record(repo, "worker-90-c", age_secs=0)
    os.utime(rec, (now - 3600, now - 3600))
    reap(repo, issues={90: "open"}, now=now, dry_run=True)
    assert any("KEEP branch=worker-90-c reason=grace" in ln for ln in lines_of(capsys))
    reap(repo, issues={90: "open"}, now=now)
    out = lines_of(capsys)
    reaped = {ln.split()[1] for ln in out if "reason=duplicate-tip" in ln}
    assert reaped == {"branch=worker-90-a", "branch=worker-90-b"}
    assert "worker-90-c" in branches(repo)


def test_duplicate_tip_never_reaps_current_branch(repo, capsys):
    _dup_pair(repo)
    git(repo, "checkout", "-q", "worker-90-a")
    reap(repo, issues={90: "open"})
    assert "worker-90-a" in branches(repo)
    assert "worker-90-b" not in branches(repo)


def test_duplicate_tip_different_issues_not_grouped(repo, capsys):
    _dup_pair(repo, "worker-90-a", "worker-91-a")
    reap(repo, issues={90: "open", 91: "open"})
    assert "duplicate-tip" not in "\n".join(lines_of(capsys))
    assert branches(repo) >= {"worker-90-a", "worker-91-a"}


def test_duplicate_tip_different_tips_not_grouped(repo, capsys):
    make_old_branch(repo, "worker-90-a")
    make_old_branch(repo, "worker-90-b")
    reap(repo, issues={90: "open"})
    assert "duplicate-tip" not in "\n".join(lines_of(capsys))


def test_duplicate_tip_remote_refs_are_not_deduped(repo, capsys):
    tip = make_old_branch(repo, "worker-90-a")
    push_branch(repo, "worker-90-a")
    push_branch(repo, "worker-90-b", "worker-90-a")
    reap(repo, issues={90: "open"}, do_local=False)
    assert "duplicate-tip" not in "\n".join(lines_of(capsys))
    assert {"worker-90-a", "worker-90-b"} <= set(remote_heads_of(repo))
    assert tip


def test_duplicate_tip_dry_run_prints_would_reap_and_deletes_nothing(repo, capsys):
    tip = _dup_pair(repo)
    before = branches(repo)
    reap(repo, issues={90: "open"}, dry_run=True)
    out = lines_of(capsys)
    assert any(
        ln.startswith(
            f"WOULD-REAP branch=worker-90-a reason=duplicate-tip where=local pr=- tip={tip}"
        )
        and f"archive=refs/archive/reap/worker-90-a@{tip[:12]}" in ln
        for ln in out
    )
    assert branches(repo) == before
    assert git(repo, "for-each-ref", "refs/archive/") == ""


def test_duplicate_tip_honours_max_deletions(repo, capsys):
    _dup_pair(repo)
    git(repo, "branch", "worker-90-c", "worker-90-b")
    reap(repo, issues={90: "open"}, max_deletions=1)
    out = lines_of(capsys)
    assert sum(ln.startswith("REAPED") for ln in out) == 1
    assert sum(ln.startswith("DEFERRED") for ln in out) == 1


# --- #2556 unit-test round 1: gaps named by code review + surviving mutants ---


def _real_refs(repo, branch):
    return readopt._commit_issue_refs(readopt.make_git(repo), "main", branch, branch, "o/r")


def test_refs_real_git_older_subject_counts_when_newest_commit_is_body_only(repo):
    # git emits newest first, "<msg>\n\x00\n<msg>\n\x00\n": pins the NUL split (an unsplit
    # log would read only the newest commit's first line) and the leading-newline strip.
    _msg_branch(repo, "worker-5-x", "fix(#1549): older", "newest\n\nsee #1 and Refs #2")
    assert _real_refs(repo, "worker-5-x") == {1549}


def test_refs_real_git_closing_keyword_in_older_commit_body_counts(repo):
    _msg_branch(repo, "worker-5-x", "older\n\nCloses #2100", "newest, plain")
    assert _real_refs(repo, "worker-5-x") == {2100}


def test_refs_real_git_commits_on_base_are_not_scanned(repo):
    commit(repo, "landed.txt", "y\n", "land (#4242)")  # in the branch's ancestry via main
    _msg_branch(repo, "worker-5-x", "branch work")
    assert _real_refs(repo, "worker-5-x") == set()


def test_refs_leading_newline_between_messages_is_stripped():
    # real git separates records with "\n"; the second subject sits after that newline
    assert _refs("body only\n\nsee #1\n\x00\nfix(#1549): y\n\x00\n") == {1549}


def test_refs_blank_messages_are_skipped():
    assert _refs("\x00\n\x00  \n\x00") == set()


def test_refs_closing_keyword_is_case_insensitive_and_colon_optional():
    assert _refs("s\n\nCLOSES #3\nfixes: #4\nResolve #5\n\x00") == {3, 4, 5}


def test_refs_unrelated_word_before_number_does_not_count():
    assert _refs("s\n\nfixture #3 and closer #4 and prefixed #5\n\x00") == set()


def test_refs_slug_ignores_non_digit_tokens_and_keeps_multiple_digit_tokens():
    assert _refs("s\x00", "worker-5-12-x9-34-slug-261207182001-3089322") == {12, 34}


def test_refs_branch_not_worker_named_adds_nothing_from_slug():
    assert _refs("s\x00", "feature-77-88-thing") == set()


def test_refs_slug_without_cycle_suffix_keeps_trailing_digit_token():
    assert _refs("s\x00", "worker-5-slug-2100") == {2100}


def test_duplicate_tip_two_recorded_refs_keep_the_greatest_name(repo, capsys):
    _dup_pair(repo)
    write_record(repo, "worker-90-a")
    write_record(repo, "worker-90-b")
    reap(repo, issues={90: "open"})
    out = lines_of(capsys)
    assert any(ln.startswith("REAPED branch=worker-90-a reason=duplicate-tip") for ln in out)
    assert "worker-90-b" in branches(repo)


def test_duplicate_tip_unrecorded_greater_name_loses_to_recorded_lesser(repo, capsys):
    _dup_pair(repo, "worker-90-a", "worker-90-b")
    git(repo, "branch", "worker-90-c", "worker-90-b")
    write_record(repo, "worker-90-b")
    reap(repo, issues={90: "open"})
    reaped = {ln.split()[1] for ln in lines_of(capsys) if "reason=duplicate-tip" in ln}
    assert reaped == {"branch=worker-90-a", "branch=worker-90-c"}
    assert "worker-90-b" in branches(repo)


def test_duplicate_tip_three_way_group_keeps_exactly_one(repo, capsys):
    _dup_pair(repo)
    git(repo, "branch", "worker-90-c", "worker-90-b")
    reap(repo, issues={90: "open"})
    reaped = {ln.split()[1] for ln in lines_of(capsys) if "reason=duplicate-tip" in ln}
    assert reaped == {"branch=worker-90-a", "branch=worker-90-b"}
    assert "worker-90-c" in branches(repo)


def test_every_ref_gets_exactly_one_decision_line(repo, capsys):
    _dup_pair(repo)
    git(repo, "branch", "worker-90-c", "worker-90-b")
    make_old_branch(repo, "worker-91-a")
    out = _d2_lines(repo, capsys, {90: "open", 91: "open"})
    named = [ln.split()[1] for ln in out if ln.startswith(("WOULD-REAP", "KEEP"))]
    assert len(named) == len(set(named))
    assert {f"branch=worker-90-{n}" for n in "abc"} | {"branch=worker-91-a"} <= set(named)


def test_duplicate_tip_loser_with_fresh_open_pr_is_kept_by_the_recheck(repo, capsys):
    _dup_pair(repo)
    listed = [pr("unrelated-x", OTHER_SHA, merged=True, number=999)]
    opened = [pr("worker-90-a", OTHER_SHA, state="open", number=5)]
    reap(repo, issues={90: "open"}, pulls=lambda state: opened if state == "open" else listed)
    out = lines_of(capsys)
    assert not any(ln.startswith("REAPED") for ln in out)
    assert branches(repo) >= {"worker-90-a", "worker-90-b"}
    assert "recheck=done" in out[-1] and "reaped_local=0" in out[-1]


def test_duplicate_tip_only_groups_names_starting_with_worker_issue(repo, capsys):
    _dup_pair(repo, "x-worker-90-a", "x-worker-90-b")
    reap(repo, issues={90: "open"})
    assert "duplicate-tip" not in "\n".join(lines_of(capsys))
    assert branches(repo) >= {"x-worker-90-a", "x-worker-90-b"}


def test_duplicate_tip_pr_merged_ref_is_not_a_group_member(repo, capsys):
    tip = _dup_pair(repo)
    merged = pr("worker-90-a", tip, merged=True, number=7)
    out = _d2_lines(repo, capsys, {90: "open"}, prs=[merged])
    assert any(ln.startswith("WOULD-REAP branch=worker-90-a reason=pr-merged") for ln in out)
    assert any("KEEP branch=worker-90-b reason=unlanded-open-issue" in ln for ln in out)
    assert "duplicate-tip" not in "\n".join(out)


def test_duplicate_tip_loser_and_d2_survivor_each_write_their_own_archive(repo, capsys):
    tip = _dup_pair(repo)
    reap(repo, issues={90: "closed"})
    out = lines_of(capsys)
    assert f"REAPED branch=worker-90-a reason=duplicate-tip where=local pr=- tip={tip}" in out
    assert any(ln.startswith("REAPED branch=worker-90-b reason=issue-closed") for ln in out)
    archived = {ln.split()[1] for ln in out if ln.startswith("ARCHIVED")}
    assert archived == {"branch=worker-90-a", "branch=worker-90-b"}
    for name in ("worker-90-a", "worker-90-b"):
        assert git(repo, "rev-parse", f"refs/archive/reap/{name}@{tip[:12]}") == tip
    assert {"worker-90-a", "worker-90-b"}.isdisjoint(branches(repo))


def test_duplicate_tip_loser_kept_archive_failed_when_its_archive_fails(repo, capsys, monkeypatch):
    tip = _dup_pair(repo)
    monkeypatch.setattr(readopt, "_write_local_archive", lambda git, branch, t: False)
    reap(repo, issues={90: "open"})
    out = lines_of(capsys)
    assert any("KEEP branch=worker-90-a reason=archive-failed" in ln for ln in out)
    assert not any(ln.startswith(("REAPED", "ARCHIVED")) for ln in out)
    assert git(repo, "rev-parse", "worker-90-a") == tip
    assert git(repo, "rev-parse", "worker-90-b") == tip
    assert git(repo, "for-each-ref", "refs/archive/") == ""


def test_duplicate_tip_loser_kept_when_its_archive_write_raises(repo, capsys, monkeypatch):
    _dup_pair(repo)

    def boom(git, branch, t):
        raise OSError("disk full")

    monkeypatch.setattr(readopt, "_write_local_archive", boom)
    reap(repo, issues={90: "open"})
    out = lines_of(capsys)
    assert any("KEEP branch=worker-90-a reason=archive-failed" in ln for ln in out)
    assert "worker-90-a" in branches(repo)


# --- #2556 round 3: slug issue set is part of the duplicate-tip key ---


def test_slug_issue_refs_strips_cycle_suffix_and_ignores_non_worker_names():
    f = readopt._slug_issue_refs
    assert f("worker-2556-2100-narrow-261207182001-3089322") == frozenset({2100})
    assert f("worker-9-261207182001-3089322") == frozenset()
    assert f("fix/12-thing") == frozenset()
    assert f("worker-5-a-7-b-8") == frozenset({7, 8})


def test_slug_issue_refs_requires_worker_prefix_at_name_start():
    # A name merely containing "worker-<N>-" mid-string is not a worker branch.
    assert readopt._slug_issue_refs("old-worker-5-7-x") == frozenset()
    assert readopt._slug_issue_refs("worker-5-7-x") == frozenset({7})


def test_slug_issue_refs_token_must_be_all_digits_not_just_digit_prefixed():
    assert readopt._slug_issue_refs("worker-5-12abc-x-8") == frozenset({8})


def test_slug_issue_refs_zero_and_leading_zero_tokens_are_not_issues():
    f = readopt._slug_issue_refs
    assert f("worker-90-exit-0-fix") == frozenset()
    assert f("worker-90-007-fix") == frozenset()
    assert f("worker-90-0-10-fix") == frozenset({10})


def test_closed_issue_branch_with_zero_slug_token_is_reaped_not_pinned(repo, capsys):
    make_old_branch(repo, "worker-90-exit-0-fix")
    reap(repo, issues={90: "closed"})
    out = lines_of(capsys)
    assert any(
        ln.startswith("REAPED branch=worker-90-exit-0-fix reason=issue-closed") for ln in out
    )
    assert "worker-90-exit-0-fix" not in branches(repo)


def test_slug_issue_refs_ignores_non_ascii_digits():
    assert readopt._slug_issue_refs("worker-5-²-x-12") == frozenset({12})
    assert readopt._slug_issue_refs("worker-5-٣-x") == frozenset()


def test_refs_non_ascii_digit_slug_token_neither_raises_nor_counts():
    assert _refs("s\x00", "worker-5-²-x") == set()


def test_duplicate_tip_does_not_bypass_slug_batch_signal(repo, capsys):
    _dup_pair(repo, "worker-90-91-work", "worker-90-z")
    reap(repo, issues={90: "closed", 91: "open"}, dry_run=True)
    out = lines_of(capsys)
    assert "duplicate-tip" not in "\n".join(out)
    assert any("KEEP branch=worker-90-91-work reason=issue-closed-batch-open" in ln for ln in out)
    assert any(
        ln.startswith("WOULD-REAP branch=worker-90-z reason=issue-closed") and "archive=" in ln
        for ln in out
    )


def test_duplicate_tip_same_slug_set_still_collapses(repo, capsys):
    _dup_pair(repo, "worker-90-91-a", "worker-90-91-b")
    reap(repo, issues={90: "open", 91: "open"}, dry_run=True)
    out = lines_of(capsys)
    assert sum("reason=duplicate-tip" in ln for ln in out) == 1


def test_duplicate_tip_settled_ref_with_different_slug_set_does_not_absorb_pending(repo, capsys):
    _dup_pair(repo, "worker-90-91-a", "worker-90-b")
    now = time.time() + 10 * 86400
    rec = write_record(repo, "worker-90-91-a", age_secs=0)
    os.utime(rec, (now - 3600, now - 3600))
    reap(repo, issues={90: "open", 91: "open"}, now=now, dry_run=True)
    out = lines_of(capsys)
    assert any("KEEP branch=worker-90-91-a reason=grace" in ln for ln in out)
    assert "duplicate-tip" not in "\n".join(out)


# --- #2556 round 5: duplicate-tip losers honour the audit-record guard (#2287 N6) ---


def _audit_dup_pair(repo):
    tip = make_record_branch(repo, "worker-90-a")
    git(repo, "branch", "worker-90-b", "worker-90-a")
    return tip


def test_duplicate_tip_audit_content_group_is_not_collapsed(repo, capsys):
    _audit_dup_pair(repo)
    reap(repo, issues={90: "closed"}, dry_run=True)
    out = lines_of(capsys)
    assert "duplicate-tip" not in "\n".join(out)
    for n in ("worker-90-a", "worker-90-b"):
        assert f"KEEP branch={n} reason=audit-content where=local" in "\n".join(out)
    assert branches(repo) >= {"worker-90-a", "worker-90-b"}


def test_duplicate_tip_guard_git_error_prevents_collapse(repo, capsys, monkeypatch):
    _dup_pair(repo)
    monkeypatch.setattr(readopt, "_audit_guard", lambda git, base, tip: "git-error")
    reap(repo, issues={90: "open"}, dry_run=True)
    out = lines_of(capsys)
    assert "duplicate-tip" not in "\n".join(out)
    assert "WOULD-REAP branch=worker-90-a" not in "\n".join(out)


def test_duplicate_tip_without_audit_content_still_collapses(repo, capsys):
    _dup_pair(repo)
    reap(repo, issues={90: "open"}, dry_run=True)
    assert sum("reason=duplicate-tip" in ln for ln in lines_of(capsys)) == 1


def test_duplicate_tip_guard_not_called_for_singleton_groups(repo, monkeypatch):
    make_old_branch(repo, "worker-90-a")
    make_old_branch(repo, "worker-91-a")
    calls = []
    real = readopt._audit_guard
    monkeypatch.setattr(
        readopt, "_audit_guard", lambda git, base, tip: calls.append(tip) or real(git, base, tip)
    )
    reap(repo, issues={90: "open", 91: "open"}, dry_run=True)
    # open-issue singletons KEEP before their guard and the group pass skips singletons
    assert calls == []


def _spy_audit_guard(monkeypatch):
    calls = []
    real = readopt._audit_guard
    monkeypatch.setattr(
        readopt, "_audit_guard", lambda git, base, tip: calls.append(tip) or real(git, base, tip)
    )
    return calls


def test_duplicate_tip_guard_not_called_when_group_has_no_losers(repo, monkeypatch):
    tip = _dup_pair(repo)
    prs = [
        pr("worker-90-a", tip, state="open", number=2),
        pr("worker-90-b", tip, state="open", number=3),
    ]
    calls = _spy_audit_guard(monkeypatch)
    reap(repo, prs=prs, issues={90: "open"}, dry_run=True)
    assert calls == []


def test_duplicate_tip_guard_runs_on_group_tip_and_loser_skips_normal_rules(
    repo, capsys, monkeypatch
):
    tip = _dup_pair(repo)
    calls = _spy_audit_guard(monkeypatch)
    reap(repo, issues={90: "open"}, dry_run=True)
    # exactly one call, for the group (open issue: the survivor KEEPs before its guard)
    assert calls == [tip]
    assert sum("reason=duplicate-tip" in ln for ln in lines_of(capsys)) == 1


# --- #2556 round 6: --no-issue-closed suppresses duplicate-tip; closing_keywords matcher ---


def test_duplicate_tip_suppressed_by_no_issue_closed(repo, capsys):
    _dup_pair(repo)
    before = branches(repo)
    reap(repo, issues={90: "open"}, issue_closed=False)
    out = "\n".join(lines_of(capsys))
    assert "duplicate-tip" not in out and "ARCHIVED" not in out and "REAPED" not in out
    assert branches(repo) == before
    assert git(repo, "for-each-ref", "refs/archive/") == ""


def test_duplicate_tip_default_issue_closed_still_collapses(repo, capsys):
    # the same pair as above with the default issue_closed=True (see also
    # test_duplicate_tip_reaps_lesser_name_keeps_survivor)
    _dup_pair(repo)
    reap(repo, issues={90: "open"}, dry_run=True)
    assert sum("reason=duplicate-tip" in ln for ln in lines_of(capsys)) == 1


def test_duplicate_tip_cli_no_issue_closed_prints_no_duplicate_would_reap(
    repo, capsys, monkeypatch
):
    _dup_pair(repo)
    monkeypatch.setattr(readopt, "_slug_from_origin", lambda git: SLUG)
    monkeypatch.setattr(readopt, "_github_pulls", lambda slug: fake_pulls([]))
    monkeypatch.setattr(readopt, "_github_issue_states", lambda slug: lambda needed: {90: "open"})
    base = ["--repo", str(repo), "reap-orphans", "--local-only", "--dry-run"]
    assert readopt.main([*base, "--no-issue-closed"]) == 0
    assert "duplicate-tip" not in "\n".join(lines_of(capsys))
    assert readopt.main(base) == 0
    assert sum("WOULD-REAP" in ln and "reason=duplicate-tip" in ln for ln in lines_of(capsys)) == 1


# one table: _commit_issue_refs pins exactly what closing_keywords reports for this repo
_CLOSING_TABLE = [
    ("Fixes #80 & #81", {80, 81}),
    ("Closes GH-81", {81}),
    ("Closes o/r#81", {81}),
    ("Closes other/repo#81", set()),
    ("Closes https://github.com/o/r/issues/81", {81}),
    ("Closes https://github.com/o/r/pull/81", {81}),
    ("Closes #1, #2 and #3", {1, 2, 3}),
    ("Resolves: #5", {5}),
    ("Closes #1 see #2", {1}),
    ("Closes #1 #2", {1}),
    ("Refs #9", set()),
]


@pytest.mark.parametrize("body,expected", _CLOSING_TABLE)
def test_refs_pins_exactly_what_closing_keywords_reports_for_this_repo(body, expected):
    message = f"subject\n\n{body}\n"
    reported = {
        int(m.key)
        for m in readopt.closing_keywords.find_closing_refs(message, "o/r")
        if m.key.isdecimal()
    }
    assert reported == expected
    assert _refs(f"{message}\x00") == expected


def test_d2_closing_chain_with_ampersand_keeps_branch_naming_open_issue(repo, capsys):
    _msg_branch(repo, "worker-80-x", "S1 work\n\nFixes #79 & #81")
    out = _d2_lines(repo, capsys, {80: "closed", 79: "closed", 81: "open"})
    assert any("KEEP branch=worker-80-x reason=issue-closed-batch-open" in ln for ln in out)
    # the pin is #81 alone: once it is closed the branch is reaped
    out = _d2_lines(repo, capsys, {80: "closed", 79: "closed", 81: "closed"})
    assert any(ln.startswith("WOULD-REAP branch=worker-80-x reason=issue-closed") for ln in out)


# --- #2556 round 6 unit-test mutants: the repo slug reaches the closing matcher ---


def test_d2_same_repo_qualified_closing_ref_keeps_branch_other_repo_does_not(repo, capsys):
    _msg_branch(repo, "worker-80-x", "S1 work\n\nCloses o/r#81")
    out = _d2_lines(repo, capsys, {80: "closed", 81: "open"})
    assert any("KEEP branch=worker-80-x reason=issue-closed-batch-open" in ln for ln in out)
    _msg_branch(repo, "worker-82-x", "S1 work\n\nCloses other/repo#81")
    out = _d2_lines(repo, capsys, {82: "closed", 81: "open"})
    assert any(ln.startswith("WOULD-REAP branch=worker-82-x reason=issue-closed") for ln in out)


def _prune_qualified(repo, **kw):
    _msg_branch(repo, "worker-80-x", "S1 work\n\nCloses o/r#81")
    return readopt.prune_attempts(
        repo,
        80,
        issue_closed=True,
        issue_state=closed,
        issue_states=lambda needed: {81: "open"},
        **kw,
    )


def test_prune_closed_passes_repo_slug_to_closing_matcher(repo):
    assert _prune_qualified(repo, slug=("o", "r")) == []
    assert "worker-80-x" in branches(repo)


def test_prune_closed_resolves_missing_slug_from_origin(repo, monkeypatch):
    monkeypatch.setattr(readopt, "_slug_from_origin", lambda git: ("o", "r"))
    assert _prune_qualified(repo) == []


def test_prune_closed_explicit_slug_wins_over_origin(repo, monkeypatch):
    monkeypatch.setattr(readopt, "_slug_from_origin", lambda git: ("x", "y"))
    assert _prune_qualified(repo, slug=("o", "r")) == []


def test_prune_closed_default_lookup_gets_resolved_slug(repo, monkeypatch):
    seen = []
    monkeypatch.setattr(readopt, "_slug_from_origin", lambda git: ("o", "r"))

    def spy(slug):
        seen.append(slug)
        return lambda needed: {81: "open"}

    monkeypatch.setattr(readopt, "_github_issue_states", spy)
    _msg_branch(repo, "worker-80-x", "S1 work\n\nCloses #81")
    assert readopt.prune_attempts(repo, 80, issue_closed=True, issue_state=closed) == []
    assert seen == [("o", "r")]


# =============================================================================
# #2629 S2 reap-keep state: writer (K*), reader and line (R*)
# =============================================================================
# Isolation (A4): every test uses a tmp repo or an explicit keep_state path under
# tmp_path; none touches the real clone's git directory.


def _put_state(path: Path, text: "str | bytes") -> Path:
    """Hand-write a keep-state file the way the writer does: private (0600) whatever the
    process umask, because the reader rejects a file readable by group or others (CWE-345)."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    path.chmod(0o600)
    return path


KEEP_AT = 1_800_000_000
KEEP_OK = f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=3 reasons=grace:2,open-pr:1\n"
KEEP_UNKNOWN = " keep_age_m=unknown keep_mode=unknown keep_total=unknown keep=unknown"


def _ks(tmp_path: Path) -> Path:
    return tmp_path / "ks" / "reap-keep.state"


def _merged(repo, name, issue_old=True):
    tip = make_old_branch(repo, name) if issue_old else make_branch(repo, name)
    return pr(name, tip, merged=True)


def test_k1_dry_run_tally_exact_line(repo, tmp_path):
    state = _ks(tmp_path)
    make_branch(repo, "worker-1-young")
    landed = _merged(repo, "worker-2-landed")
    now = time.time()
    rc = reap(repo, now=now, dry_run=True, do_remote=False, keep_state=state, prs=[landed])
    assert rc == 0
    assert state.read_text() == (
        f"REAP-KEEP v=1 at={int(now)} mode=dry-run total=2 reasons=grace:1,would-reap:1\n"
    )


def test_k2_real_run_deferred_and_reaped_not_tallied(repo, tmp_path):
    state = _ks(tmp_path)
    prs = [_merged(repo, "worker-3-a"), _merged(repo, "worker-4-b")]
    make_branch(repo, "worker-5-young")
    now = time.time()
    rc = reap(repo, now=now, max_deletions=1, do_remote=False, keep_state=state, prs=prs)
    assert rc == 0
    assert len(branches(repo) & {"worker-3-a", "worker-4-b"}) == 1
    assert state.read_text() == (
        f"REAP-KEEP v=1 at={int(now)} mode=on total=2 reasons=deferred:1,grace:1\n"
    )


@pytest.mark.parametrize("raises", [False, True])
def test_k3_archive_failure_is_tallied(repo, tmp_path, monkeypatch, raises):
    state = _ks(tmp_path)
    d2_branch(repo)

    def bad(git_, branch, tip):
        if raises:
            raise OSError("boom")
        return False

    monkeypatch.setattr(readopt, "_write_local_archive", bad)
    assert reap(repo, issues={30: "closed"}, do_remote=False, keep_state=state) == 0
    assert (
        state.read_text()
        == f"REAP-KEEP v=1 at={int(FAR)} mode=on total=1 reasons=archive-failed:1\n"
    )
    assert "worker-30-x" in branches(repo)


def test_k4_delete_failure_is_tallied(repo, tmp_path, monkeypatch):
    state = _ks(tmp_path)
    prs = [_merged(repo, "worker-3-a")]
    monkeypatch.setattr(readopt, "_delete_branch", lambda *a, **k: False)
    assert reap(repo, do_remote=False, keep_state=state, prs=prs) == 0
    assert (
        state.read_text() == f"REAP-KEEP v=1 at={int(FAR)} mode=on total=1 reasons=reap-failed:1\n"
    )


def test_k5_aborted_runs_leave_previous_state(repo, tmp_path):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, KEEP_OK)
    make_old_branch(repo, "worker-3-a")

    def down(which):
        raise readopt.github.GitHubError("api down")

    assert reap(repo, do_remote=False, keep_state=state, pulls=down) == 2
    assert state.read_text() == KEEP_OK
    shallow = _shallow_git(repo)
    assert reap(repo, do_remote=False, keep_state=state, git=shallow) == 2
    assert state.read_text() == KEEP_OK


def test_k6_remote_only_run_writes_nothing(repo, tmp_path):
    state = _ks(tmp_path)
    assert reap(repo, do_local=False, do_remote=False, keep_state=state) == 0
    assert not state.exists() and not state.parent.exists()


def test_k7_default_writes_no_state(repo):
    make_branch(repo, "worker-1-young")
    assert reap(repo, now=time.time(), do_remote=False) == 0
    assert list((repo / ".git").rglob("reap-keep.state")) == []


def test_k8_unwritable_state_changes_nothing_else(repo, tmp_path, capsys, monkeypatch):
    make_branch(repo, "worker-1-young")
    landed = _merged(repo, "worker-2-landed")
    now = time.time()

    def run(**kw):
        rc = reap(repo, now=now, dry_run=True, do_remote=False, prs=[landed], **kw)
        out, err = capsys.readouterr()
        return rc, out, err

    base_rc, base_out, _ = run()
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    rc, out, err = run(keep_state=blocker / "state")
    assert (rc, out) == (base_rc, base_out)
    assert [ln for ln in err.splitlines() if ln.startswith("readopt: keep-state not written:")]
    assert len(err.splitlines()) == 1
    assert blocker.is_file() and list(tmp_path.glob(".reap-keep.*")) == []

    def boom(*a, **k):
        raise ValueError("kaboom\nSUMMARY forged")

    monkeypatch.setattr(readopt, "_write_keep_state", boom)
    rc, out, err = run(keep_state=_ks(tmp_path))
    assert (rc, out) == (base_rc, base_out)
    assert out.splitlines()[-1].startswith("SUMMARY ")
    assert len(err.splitlines()) == 1 and "keep-state not written" in err


def test_k9_unknown_reason_counts_as_other(repo, tmp_path, monkeypatch):
    state = _ks(tmp_path)
    make_old_branch(repo, "worker-3-a")
    monkeypatch.setattr(
        readopt,
        "_decide_rest",
        lambda git_, ref, *a, **k: readopt._Decision(ref, False, "brand-new"),
    )
    assert reap(repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state) == 0
    assert " reasons=other:1\n" in state.read_text()


def test_k10_every_keep_reason_literal_is_in_the_vocabulary():
    import ast

    tree = ast.parse(Path(readopt.__file__).read_text())
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    found: set = set()

    def lit(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)

    for fn in ("reap_orphans", "_decide_rest", "_audit_guard"):
        for node in ast.walk(funcs[fn]):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "keep" and len(node.args) == 2:
                    lit(node.args[1])
                elif node.func.id == "_Decision" and len(node.args) >= 3:
                    if isinstance(node.args[1], ast.Constant) and node.args[1].value is False:
                        lit(node.args[2])
                elif (
                    node.func.id == "_fmt" and node.args and isinstance(node.args[0], ast.Constant)
                ):
                    if node.args[0].value == "KEEP":
                        for kw in node.keywords:
                            if kw.arg == "reason":
                                lit(kw.value)
            elif isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
                if isinstance(node.targets[0], ast.Tuple) and isinstance(node.value, ast.Tuple):
                    pairs = list(zip(node.targets[0].elts, node.value.elts))
                for tgt, val in pairs:
                    if (isinstance(tgt, ast.Name) and tgt.id == "reason") or (
                        isinstance(tgt, ast.Attribute) and tgt.attr == "reason"
                    ):
                        lit(val)
            elif fn == "_audit_guard" and isinstance(node, ast.Return) and node.value is not None:
                for sub in ast.walk(node.value):
                    lit(sub)
    allowed = readopt.KEEP_STATE_REASONS | {
        "current-branch",
        "worktree",
        "protected-name",
        "remote-tip-not-local",
    }
    assert found, "no reason literal found: the scan is broken"
    # #2644: a tally-only key, derived from a worktree/current-branch KEEP released before
    # publication; classification never emits it.
    assert "worktree-released" in readopt.KEEP_STATE_REASONS and "worktree-released" not in found
    assert found <= allowed, sorted(found - allowed)


def test_k11_state_file_is_0600_atomic_and_replaces_symlinks(repo, tmp_path):
    state = _ks(tmp_path)
    state.parent.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.write_text("precious\n")
    state.symlink_to(outside)
    make_branch(repo, "worker-1-young")
    assert reap(repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state) == 0
    assert outside.read_text() == "precious\n"
    assert state.is_file() and not state.is_symlink()
    assert (state.stat().st_mode & 0o777) == 0o600
    assert [p.name for p in state.parent.iterdir()] == ["reap-keep.state"]


def test_k12_cli_writes_state_in_the_common_dir(repo, tmp_path):
    make_branch(repo, "worker-1-young")
    state = repo / ".git" / "hos-keep-state" / "reap-keep.state"
    r = _run_cli(repo, "reap-orphans", "--dry-run", "--local-only")
    assert r.returncode == 0, r.stderr
    assert state.read_text().endswith(" mode=dry-run total=1 reasons=grace:1\n")
    state.unlink()
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "wt-branch", str(wt), "main")
    r = _run_cli(wt, "reap-orphans", "--dry-run", "--local-only")
    assert r.returncode == 0, r.stderr
    assert state.is_file()


def test_k13_printed_lines_identical_with_and_without_state(repo, tmp_path, capsys):
    import shutil

    d2_branch(repo, "worker-30-a")
    make_branch(repo, "worker-30-b", "b.txt", "two\n")
    make_branch(repo, "worker-30-d", "d.txt", "four\n")
    git(
        repo,
        "update-ref",
        archive_name("worker-30-a", git(repo, "rev-parse", "worker-30-a")),
        "main",
    )
    prs = [_merged(repo, "worker-31-c", issue_old=False)]
    twin = tmp_path / "twin"
    shutil.copytree(repo, twin, symlinks=True)

    def run(path, **kw):
        rc = reap(path, issues={30: "closed"}, max_deletions=2, do_remote=False, prs=prs, **kw)
        return rc, capsys.readouterr().out

    for dry in (True, False):
        state = tmp_path / f"ks-{dry}" / "reap-keep.state"
        without = run(twin, dry_run=dry)
        with_state = run(repo, dry_run=dry, keep_state=state)
        assert with_state == without
        assert state.is_file()
        if not dry:
            text = without[1]
            assert "DEFERRED" in text and "reason=archive-failed" in text and "REAPED" in text
            assert state.read_text().endswith(
                " mode=on total=2 reasons=archive-failed:1,deferred:1\n"
            )


def _bck(repo, capsys, **kw):
    kw.setdefault("local_only", True)
    kw.setdefault("slug", ("o", "r"))
    rc = readopt.branch_counts(repo, role="worker", **kw)
    out, err = capsys.readouterr()
    reports = [ln for ln in out.splitlines() if ln.startswith("BRANCH-COUNTS")]
    assert rc == 0 and len(reports) == 1
    return reports[0], out.splitlines(), err


def test_r1_no_state_is_all_unknown_and_silent(repo, tmp_path, capsys):
    line, _, err = _bck(repo, capsys)
    assert line.endswith(KEEP_UNKNOWN) and err == ""


def test_r2_valid_state_is_rendered_canonically(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, KEEP_OK)
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT + 7260)
    assert line.endswith(" keep_age_m=121 keep_mode=on keep_total=3 keep=grace:2,open-pr:1")
    assert err == ""
    _put_state(
        state, f"REAP-KEEP v=1 at={KEEP_AT} mode=dry-run total=3 reasons=open-pr:1,grace:2\n"
    )
    line, _, _ = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(" keep_age_m=0 keep_mode=dry-run keep_total=3 keep=grace:2,open-pr:1")
    _put_state(state, f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=0 reasons=none\n")
    line, _, _ = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(" keep_total=0 keep=none")


def _keep_line(**over):
    f = {"v": "1", "at": str(KEEP_AT), "mode": "on", "total": "1", "reasons": "grace:1"}
    f.update(over)
    return (
        f"REAP-KEEP v={f['v']} at={f['at']} mode={f['mode']} total={f['total']}"
        f" reasons={f['reasons']}\n"
    ).encode()


KEEP_GARBLED = [
    (
        KEEP_OK.encode()
        + b"BRANCH-COUNTS role=worker local=0 local_recorded=0 remote=0 threshold=5 over=1\n",
        "malformed",
    ),
    (_keep_line(reasons="grace:1 over=1"), "malformed"),
    (_keep_line(reasons="grace:1;rm"), "malformed"),
    (_keep_line(reasons="Grace:1"), "malformed"),
    (_keep_line(reasons="evil:1"), "malformed"),
    (_keep_line(reasons="grace:1,grace:1", total="2"), "malformed"),
    (_keep_line(reasons="grace:0", total="0"), "malformed"),
    (_keep_line(total="5", reasons="grace:2,open-pr:1"), "malformed"),
    (_keep_line(total="1", reasons="none"), "malformed"),
    (_keep_line(v="2"), "malformed"),
    (_keep_line(mode="off"), "malformed"),
    (_keep_line(at="1" * 13), "malformed"),
    (_keep_line().replace(b"\n", b"\r\n"), "malformed"),
    (_keep_line() + b"\xff", "malformed"),
    (_keep_line().rstrip(b"\n"), "malformed"),
    (b"x" * 5000, "too-large"),
    (_keep_line(at=str(KEEP_AT + 301)), "future-stamp"),
]


@pytest.mark.parametrize("content,token", KEEP_GARBLED)
def test_r3_garbled_state_is_ignored_with_one_closed_token_line(
    repo, tmp_path, capsys, content, token
):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, content)
    line, out, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN)
    assert err == f"readopt: keep-state ignored reason={token}\n"
    assert len(out) == 1 and "REAP-KEEP" not in "".join(out) + err and ";rm" not in err


def test_r3_future_slack_boundary(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, _keep_line(at=str(KEEP_AT + 200)))
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert " keep_age_m=0 keep_mode=on keep_total=1 keep=grace:1" in line and err == ""


def test_r3_special_files_are_ignored(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir(mode=0o700)
    target = tmp_path / "real-state"
    _put_state(target, KEEP_OK)
    state.symlink_to(target)
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN) and err == "readopt: keep-state ignored reason=unreadable\n"
    state.unlink()
    os.mkfifo(state)
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN) and err == "readopt: keep-state ignored reason=not-regular\n"
    state.unlink()
    state.mkdir()
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN) and err == "readopt: keep-state ignored reason=not-regular\n"


def test_r4_warn_line_carries_the_keep_fields(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, KEEP_OK)
    bc_branches(repo, "a")
    _, out, _ = _bck(repo, capsys, keep_state=state, now=KEEP_AT, threshold=0)
    assert out[1].startswith("WARN: branch count above threshold role=worker local=1 ")
    assert out[1].endswith(" keep_age_m=0 keep_mode=on keep_total=3 keep=grace:2,open-pr:1 (#2288)")


def test_r5_default_threshold_is_40(repo, capsys):
    assert readopt.DEFAULT_BRANCH_COUNT_THRESHOLD == 40
    for i in range(40):
        git(repo, "branch", f"x{i}", "main")
    line, _, _ = _bck(repo, capsys)
    assert " local=40 " in line and " threshold=40 over=0 " in line
    git(repo, "branch", "x40", "main")
    line, _, _ = _bck(repo, capsys)
    assert " local=41 " in line and " over=1 " in line


def _bc_re() -> str:
    src = (Path(readopt.__file__).resolve().parents[2] / "bin" / "hos-cron").read_text()
    m = re.search(r"^\s*_BC_RE='([^']+)'$", src, re.M)
    assert m, "_BC_RE not found in bin/hos-cron"
    return m.group(1)


def _bash_groups(line: str):
    """BASH_REMATCH of ``line`` against bin/hos-cron's _BC_RE, or None on no match."""
    r = subprocess.run(
        [
            "bash",
            "-c",
            '[[ "$1" =~ $2 ]] || exit 7; printf "%s\\n" "${BASH_REMATCH[@]}"',
            "_",
            line,
            _bc_re(),
        ],
        capture_output=True,
        text=True,
    )
    return None if r.returncode == 7 else r.stdout.split("\n")


def test_r6_real_cli_keep_fields_reach_the_shell_groups(repo):
    first = _run_cli(repo, "branch-counts", "--role", "overseer", "--local-only")
    line = [ln for ln in first.stdout.splitlines() if ln.startswith("BRANCH-COUNTS")][0]
    groups = _bash_groups(line)
    assert groups is not None and groups[8] == "unknown"
    state = readopt.keep_state_path(readopt.make_git(repo), repo)
    _put_state(
        state, f"REAP-KEEP v=1 at={int(time.time())} mode=on total=3 reasons=grace:2,open-pr:1\n"
    )
    second = _run_cli(repo, "branch-counts", "--role", "overseer", "--local-only")
    line = [ln for ln in second.stdout.splitlines() if ln.startswith("BRANCH-COUNTS")][0]
    groups = _bash_groups(line)
    assert groups is not None and groups[11] == "grace:2,open-pr:1" and groups[9] == "on"


KEEP_BASE = "BRANCH-COUNTS role=worker local=1 local_recorded=0 remote=skipped threshold=40 over=0"
KEEP_TAIL = " keep_age_m=1 keep_mode=on keep_total=1 keep=grace:1"


def test_r6_old_format_line_still_matches_without_a_keep_group():
    groups = _bash_groups(KEEP_BASE)
    assert groups is not None and groups[7] == ""
    assert _bash_groups(KEEP_BASE + KEEP_TAIL) is not None


@pytest.mark.parametrize(
    "tail",
    [
        " keep_age_m=1 keep_mode=on keep_total=1 keep=grace:1; rm -rf /",
        " keep_age_m=1 keep_mode=on keep_total=1 keep=grace:1 over=1",
        " keep_age_m=1 keep_mode=on keep_total=1 keep=Grace:1",
        " keep_age_m=1 keep_mode=on keep_total=1 keep=grace:1,",
        " keep_age_m=1 keep_mode=off keep_total=1 keep=grace:1",
        " keep_age_m=1 keep_mode=on keep_total=1",
    ],
)
def test_r6_forged_keep_tails_do_not_match_the_shell_regex(tail):
    assert _bash_groups(KEEP_BASE + tail) is None


def test_r7_reap_then_counts_reconcile(repo, tmp_path):
    for i in range(3):
        make_branch(repo, f"worker-{i + 1}-young")
    r = _run_cli(repo, "reap-orphans", "--dry-run", "--local-only")
    assert r.returncode == 0, r.stderr
    r = _run_cli(repo, "branch-counts", "--role", "overseer", "--local-only")
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("BRANCH-COUNTS")][0]
    assert " local=3 " in line and " keep_total=3 " in line and " keep_mode=dry-run " in line


def test_k14_remote_delete_after_local_reap_does_not_corrupt_the_tally(repo, tmp_path, capsys):
    """The local tally must survive the remote phase's own per-ref result variable."""
    state = _ks(tmp_path)
    make_branch(repo, "worker-1-young")
    landed = _merged(repo, "worker-2-landed")
    tip = make_old_branch(repo, "worker-30-x")
    push_branch(repo, "worker-30-x")
    git(repo, "branch", "-D", "worker-30-x")
    now = time.time()
    rc = reap(
        repo,
        now=now,
        issues={30: "closed"},
        prs=[landed],
        remote_heads=lambda pat: [("worker-30-x", tip)],
        remote_delete=lambda items: {b: True for b, _ in items},
        remote_archive=lambda items: {b: True for b, _ in items},
        keep_state=state,
    )
    out = capsys.readouterr().out
    assert rc == 0 and "REAPED branch=worker-30-x" in out and "REAPED branch=worker-2-landed" in out
    assert state.read_text() == f"REAP-KEEP v=1 at={int(now)} mode=on total=1 reasons=grace:1\n"


def test_k15_failed_replace_leaves_no_temp_and_reports_once(tmp_path, capsys, monkeypatch):
    state = _ks(tmp_path)

    def broken_replace(src, dst, **kwargs):
        raise OSError("replace refused")

    monkeypatch.setattr(readopt.os, "replace", broken_replace)
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    err = capsys.readouterr().err
    assert err == "readopt: keep-state not written: replace refused\n"
    assert not state.exists() and list(state.parent.iterdir()) == []


def test_k16_unlink_failure_during_cleanup_is_swallowed(tmp_path, capsys, monkeypatch):
    state = _ks(tmp_path)

    def broken_replace(src, dst, **kwargs):
        raise OSError("replace refused")

    def broken_unlink(p, **kwargs):
        raise OSError("unlink refused")

    monkeypatch.setattr(readopt.os, "replace", broken_replace)
    monkeypatch.setattr(readopt.os, "unlink", broken_unlink)
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: replace refused\n"


def test_k17_successful_write_replaces_atomically_with_private_mode(tmp_path):
    state = _ks(tmp_path)
    readopt._write_keep_state(state, KEEP_AT, "on", {"open-pr": 1, "grace": 2})
    assert (
        state.read_text()
        == f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=3 reasons=grace:2,open-pr:1\n"
    )
    assert (state.stat().st_mode & 0o777) == 0o600
    assert (state.parent.stat().st_mode & 0o777) == 0o700
    readopt._write_keep_state(state, KEEP_AT + 1, "dry-run", {})
    assert (
        state.read_text() == f"REAP-KEEP v=1 at={KEEP_AT + 1} mode=dry-run total=0 reasons=none\n"
    )
    assert [p.name for p in state.parent.iterdir()] == ["reap-keep.state"]


def test_r8_read_error_on_state_is_ignored_as_unreadable(tmp_path, capsys, monkeypatch):
    state = _ks(tmp_path)
    _put_state(state, KEEP_OK)

    def broken_read(fd, n):
        raise OSError("io error")

    monkeypatch.setattr(readopt.os, "read", broken_read)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=unreadable\n"


def test_r9_absent_state_is_none_and_silent(tmp_path, capsys):
    assert readopt._read_keep_state(_ks(tmp_path), KEEP_AT) is None
    assert capsys.readouterr().err == ""


def test_r10_exactly_max_size_boundary_is_read_not_too_large(tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, b"x" * 4096)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=malformed\n"
    _put_state(state, b"x" * 4097)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=too-large\n"


def test_r11_age_is_floored_minutes_and_clamped_at_zero(tmp_path):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, KEEP_OK)
    assert readopt._read_keep_state(state, KEEP_AT + 59)[0] == 0
    assert readopt._read_keep_state(state, KEEP_AT + 60)[0] == 1
    assert readopt._read_keep_state(state, KEEP_AT - 100)[0] == 0
    assert readopt._read_keep_state(state, KEEP_AT)[1:] == ("on", 3, [("grace", 2), ("open-pr", 1)])


def test_k18_main_reap_orphans_without_git_dir_passes_no_state_path(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(readopt, "reap_orphans", lambda r, **kw: seen.append(kw) or 0)

    def no_state(git_, repo_):
        raise readopt.GitError("no git dir")

    monkeypatch.setattr(readopt, "keep_state_path", no_state)
    repo_dir = tmp_path / "r"
    repo_dir.mkdir()
    assert readopt.main(["--repo", str(repo_dir), "reap-orphans", "--local-only", "--dry-run"]) == 0
    assert seen[0]["keep_state"] is None


def test_k19_main_reap_orphans_passes_the_clone_state_path(repo, monkeypatch):
    seen = []
    monkeypatch.setattr(readopt, "reap_orphans", lambda r, **kw: seen.append(kw) or 0)
    assert readopt.main(["--repo", str(repo), "reap-orphans", "--local-only", "--dry-run"]) == 0
    expected = readopt.keep_state_path(readopt.make_git(repo), repo)
    assert seen[0]["keep_state"] == expected
    assert expected.name == "reap-keep.state" and expected.parent.name == "hos-keep-state"
    assert expected.parent.parent.name == ".git"


def test_r12_branch_counts_survives_git_error_resolving_state_path(repo, capsys, monkeypatch):
    def no_state(git_, repo_):
        raise readopt.GitError("no git dir")

    monkeypatch.setattr(readopt, "keep_state_path", no_state)
    line, _, err = _bck(repo, capsys)
    assert line.endswith(KEEP_UNKNOWN) and err == ""


def test_k20_equal_counts_are_ordered_by_reason_name_in_writer_and_reader(tmp_path):
    state = _ks(tmp_path)
    readopt._write_keep_state(state, KEEP_AT, "on", {"open-pr": 1, "grace": 1, "audit-content": 1})
    assert state.read_text().endswith("reasons=audit-content:1,grace:1,open-pr:1\n")
    _put_state(
        state,
        f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=3 reasons=open-pr:1,grace:1,audit-content:1\n",
    )
    pairs = readopt._read_keep_state(state, KEEP_AT)[3]
    assert pairs == [("audit-content", 1), ("grace", 1), ("open-pr", 1)]


def test_r13_future_slack_is_inclusive_at_exactly_300_seconds(tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, _keep_line(at=str(KEEP_AT + 300)))
    assert readopt._read_keep_state(state, KEEP_AT) is not None
    assert capsys.readouterr().err == ""
    _put_state(state, _keep_line(at=str(KEEP_AT + 301)))
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=future-stamp\n"


def test_r14_unterminated_state_is_malformed_even_if_truncation_would_match(tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=0 reasons=nonex".encode())
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=malformed\n"


def test_r15_oversize_state_is_too_large_even_when_reads_are_short(tmp_path, capsys, monkeypatch):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, b"x" * 4097)
    real_read = os.read
    monkeypatch.setattr(readopt.os, "read", lambda fd, n: real_read(fd, min(n, 1024)))
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=too-large\n"


def test_r16_branch_counts_defaults_now_to_the_wall_clock(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, f"REAP-KEEP v=1 at={int(time.time())} mode=on total=1 reasons=grace:1\n")
    line, _, err = _bck(repo, capsys, keep_state=state)
    assert line.endswith("keep_mode=on keep_total=1 keep=grace:1") and err == ""


def _field(pattern: str, line: str) -> str:
    m = re.search(pattern, line)
    assert m, line
    return m.group(1)


def _local_of(line: str) -> int:
    return int(_field(r" local=(\d+) ", line))


def _keep_total_of(line: str) -> int:
    return int(_field(r" keep_total=(\d+)", line))


def test_k21_tally_excludes_checked_out_audit_branch_and_unsafe_protected_ref(
    repo, tmp_path, capsys
):
    """CWE-682: reap labels these `audit-branch` / `unsafe-name` before its protected and
    checked-out checks, but branch-counts never counts them, so keep_total must equal local."""
    state = _ks(tmp_path)
    make_branch(repo, "worker-1-young")
    git(
        repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "chore/audit-overseer-cycle-1",
        str(tmp_path / "wt"),
        "main",
    )
    git(repo, "branch", "release/x#y", "main")
    assert reap(repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state) == 0
    capsys.readouterr()
    line, _, err = _bck(repo, capsys, keep_state=state)
    assert err == ""
    assert _local_of(line) == 1 and _keep_total_of(line) == _local_of(line)
    assert state.read_text().endswith(" total=1 reasons=grace:1\n")


def test_k21b_old_merged_branch_in_linked_worktree_is_kept_and_not_tallied(repo, tmp_path):
    """A reapable-looking branch held by a linked worktree is never counted or tallied
    (branch-counts excludes it), so keep_total stays equal to what branch-counts counts."""
    state = _ks(tmp_path)
    landed = _merged(repo, "worker-6-landed")
    git(repo, "worktree", "add", "-q", str(tmp_path / "wt6"), "worker-6-landed")
    other = _merged(repo, "worker-7-landed")
    now = time.time()
    rc = reap(repo, now=now, dry_run=True, do_remote=False, keep_state=state, prs=[landed, other])
    assert rc == 0
    assert (
        state.read_text()
        == f"REAP-KEEP v=1 at={int(now)} mode=dry-run total=1 reasons=would-reap:1\n"
    )


def test_k22_worktree_listing_failure_writes_no_state(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    make_branch(repo, "worker-1-young")
    real = readopt.make_git(repo)
    calls = []

    def flaky(args, **kw):
        if list(args[:2]) == ["worktree", "list"]:
            calls.append(args)
            if len(calls) > 1:  # reap's own per-ref check passes; the tally's listing fails
                return 1, "boom"
        return real(args, **kw)

    assert (
        reap(repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state, git=flaky) == 0
    )
    err = capsys.readouterr().err
    assert not state.exists()
    assert err.startswith("readopt: keep-state not written:") and len(err.splitlines()) == 1


def test_k23_short_writes_are_completed(tmp_path, monkeypatch):
    state = _ks(tmp_path)
    real_write = os.write
    monkeypatch.setattr(readopt.os, "write", lambda fd, data: real_write(fd, bytes(data[:5])))
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert state.read_text() == f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=1 reasons=grace:1\n"


@pytest.mark.parametrize("zero_after", [0, 1])
def test_k24_failed_or_zero_byte_write_keeps_previous_state(
    tmp_path, capsys, monkeypatch, zero_after
):
    """CWE-252: a short write that then stalls (0 bytes) must not replace the old file."""
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, KEEP_OK)
    real_write = os.write
    seen = []

    def stalling(fd, data):
        seen.append(1)
        if len(seen) > zero_after:
            return 0
        return real_write(fd, bytes(data[:5]))

    monkeypatch.setattr(readopt.os, "write", stalling)
    readopt._write_keep_state(state, KEEP_AT + 5, "dry-run", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: short write\n"
    assert state.read_text() == KEEP_OK
    assert [p.name for p in state.parent.iterdir()] == ["reap-keep.state"]


def test_r17_group_or_world_readable_state_is_ignored_as_bad_mode(tmp_path, capsys):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, KEEP_OK)
    state.chmod(0o644)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-mode\n"
    state.chmod(0o600)
    assert readopt._read_keep_state(state, KEEP_AT) is not None


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o610, 0o601, 0o660, 0o606, 0o666, 0o644])
def test_r17_each_group_or_other_permission_bit_alone_is_bad_mode(tmp_path, capsys, mode):
    """Pins the exact 0o077 mask: a group-only (0o640) or other-only (0o604) bit rejects."""
    state = _put_state(_ks(tmp_path), KEEP_OK)
    state.chmod(mode)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-mode\n"


@pytest.mark.parametrize("mode", [0o600, 0o400, 0o700, 0o500])
def test_r17_owner_only_modes_are_accepted(tmp_path, capsys, mode):
    state = _put_state(_ks(tmp_path), KEEP_OK)
    state.chmod(mode)
    assert readopt._read_keep_state(state, KEEP_AT) is not None
    assert capsys.readouterr().err == ""


def test_r18_foreign_owner_state_is_ignored_as_bad_owner(tmp_path, capsys, monkeypatch):
    state = _ks(tmp_path)
    state.parent.mkdir()
    _put_state(state, KEEP_OK)
    assert readopt._read_keep_state(state, KEEP_AT) is not None
    # Isolate the FILE owner check: the directory check would otherwise refuse first.
    monkeypatch.setattr(
        readopt, "_open_keep_dir", lambda d: os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    )
    monkeypatch.setattr(readopt.os, "geteuid", lambda uid=os.geteuid(): uid + 1)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-owner\n"


def test_k25_state_helper_is_private_regardless_of_umask(tmp_path):
    old = os.umask(0o000)
    try:
        state = _put_state(_ks(tmp_path), KEEP_OK)
    finally:
        os.umask(old)
    assert state.stat().st_mode & 0o777 == 0o600
    assert readopt._read_keep_state(state, KEEP_AT) is not None


# =============================================================================
# #2644 (#2629 S2 re-entry): CWE-61 symlinked state directory, CWE-362 one final snapshot
# =============================================================================


def _link_dir(tmp_path: Path) -> "tuple[Path, Path]":
    """(state path under a symlinked ``hos`` dir, the real target directory)."""
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = tmp_path / "hos"
    link.symlink_to(target, target_is_directory=True)
    return link / "reap-keep.state", target


def test_s1_writer_refuses_a_symlinked_state_directory(repo, tmp_path, capsys):
    make_branch(repo, "worker-1-young")
    kw = dict(now=time.time(), dry_run=True, do_remote=False)
    assert reap(repo, **kw) == 0
    plain = capsys.readouterr()
    state, target = _link_dir(tmp_path)
    assert reap(repo, keep_state=state, **kw) == 0
    out, err = capsys.readouterr()
    assert out == plain.out
    assert list(target.iterdir()) == []
    assert err == "readopt: keep-state not written: bad-dir\n"


def test_s2_reader_refuses_a_symlinked_state_directory(repo, tmp_path, capsys):
    state, target = _link_dir(tmp_path)
    _put_state(target / "reap-keep.state", KEEP_OK)
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN)
    assert err == "readopt: keep-state ignored reason=bad-dir\n"


def test_s3_reader_treats_an_absent_directory_as_silent(repo, tmp_path, capsys):
    line, _, err = _bck(repo, capsys, keep_state=tmp_path / "nope" / "reap-keep.state")
    assert line.endswith(KEEP_UNKNOWN) and err == ""


def test_s4_other_writable_directory_is_refused_both_ways(tmp_path, capsys):
    state = _put_state(_ks(tmp_path), KEEP_OK)
    state.parent.chmod(0o702)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    state.unlink()
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert not state.exists()


def test_s5_group_writable_directory_with_own_gid_is_refused(tmp_path, capsys):
    # #2647 CWE-732: the group-writable-own-gid allowance is gone; refused both ways.
    state = _put_state(_ks(tmp_path), KEEP_OK)
    state.parent.chmod(0o770)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    state.unlink()
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert not state.exists()
    assert (state.parent.stat().st_mode & 0o777) == 0o770  # never repaired


def test_s5b_group_readable_directory_is_refused_both_ways(tmp_path, capsys):
    state = _put_state(_ks(tmp_path), KEEP_OK)
    state.parent.chmod(0o750)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    state.unlink()
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert not state.exists()


def test_s5c_writer_creates_owner_only_dir_under_group_writable_common_dir(tmp_path, capsys):
    # Group-write on the git common dir is the documented trust boundary: accepted.
    common = tmp_path / "gitdir"
    common.mkdir()
    common.chmod(0o775)
    state = common / "hos-keep-state" / "reap-keep.state"
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == ""
    assert (state.parent.stat().st_mode & 0o777) == 0o700
    assert (common.stat().st_mode & 0o777) == 0o775
    assert readopt._read_keep_state(state, KEEP_AT) is not None


def test_s5d_legacy_state_locations_are_ignored(repo, capsys):
    legacy = repo / ".git" / "hos" / "reap-keep.state"
    legacy2 = repo / ".git" / "hos" / "keep-state" / "reap-keep.state"
    _put_state(legacy, KEEP_OK)
    _put_state(legacy2, KEEP_OK)
    line, _, err = _bck(repo, capsys, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN) and err == ""
    assert legacy.is_file() and legacy2.is_file()


def _chown_group_or_skip(path: Path, gid: int) -> None:
    try:
        os.chown(path, -1, gid)
    except OSError:
        pytest.skip("cannot chown to a supplementary group: unmapped-gid user-namespace case")


def test_s6_group_writable_directory_with_foreign_gid_is_refused(tmp_path, capsys):
    foreign = [g for g in os.getgroups() if g != os.getegid()]
    if not foreign:
        pytest.skip("no supplementary group to chown to")
    state = _put_state(_ks(tmp_path), KEEP_OK)
    _chown_group_or_skip(state.parent, foreign[0])
    state.parent.chmod(0o770)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"


def test_s7_foreign_owner_directory_is_refused(tmp_path, capsys, monkeypatch):
    state = _put_state(_ks(tmp_path), KEEP_OK)
    monkeypatch.setattr(readopt.os, "geteuid", lambda uid=os.geteuid(): uid + 1)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"


def _linked_hos(tmp_path: Path) -> "tuple[Path, Path]":
    """(state path under a symlinked ``hos/``, the real target ``hos`` it points at). The
    target holds a valid hos-keep-state/reap-keep.state, so a followed link would be trusted."""
    target = tmp_path / "real-hos"
    target.mkdir(mode=0o700)
    _put_state(target / "hos-keep-state" / "reap-keep.state", KEEP_OK)
    link = tmp_path / "hos"
    link.symlink_to(target, target_is_directory=True)
    return link / "hos-keep-state" / "reap-keep.state", target


def test_s8_symlinked_hos_is_refused_both_ways(tmp_path, capsys):
    state, target = _linked_hos(tmp_path)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    before = (target / "hos-keep-state" / "reap-keep.state").read_bytes()
    readopt._write_keep_state(state, KEEP_AT + 5, "dry-run", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert (target / "hos-keep-state" / "reap-keep.state").read_bytes() == before
    assert sorted(p.name for p in (target / "hos-keep-state").iterdir()) == ["reap-keep.state"]


def test_s8b_symlinked_hos_reads_unknown_at_branch_counts(repo, tmp_path, capsys):
    state, _ = _linked_hos(tmp_path)
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN)
    assert err == "readopt: keep-state ignored reason=bad-dir\n"


def test_s9_other_writable_hos_is_refused_both_ways(tmp_path, capsys):
    hos = tmp_path / "hos"
    state = _put_state(hos / "hos-keep-state" / "reap-keep.state", KEEP_OK)
    hos.chmod(0o707)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    state.unlink()
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert not state.exists()


def test_s10_writer_creates_the_keep_directory_owner_only(tmp_path, capsys):
    common = tmp_path / "gitdir"
    common.mkdir(mode=0o700)
    state = common / "hos-keep-state" / "reap-keep.state"
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == ""
    assert (state.parent.stat().st_mode & 0o777) == 0o700
    assert readopt._read_keep_state(state, KEEP_AT) is not None


def test_s10b_writer_does_not_create_a_missing_common_dir(tmp_path, capsys):
    state = tmp_path / "gitdir" / "hos-keep-state" / "reap-keep.state"
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert not (tmp_path / "gitdir").exists()


def test_s11_group_writable_keep_dir_reads_unknown_at_branch_counts(repo, tmp_path, capsys):
    state = _put_state(_ks(tmp_path), KEEP_OK)
    state.parent.chmod(0o770)
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert line.endswith(KEEP_UNKNOWN)
    assert err == "readopt: keep-state ignored reason=bad-dir\n"


_FOR_EACH_REF = ["for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/"]


def _release_hook(git_runner, hook):
    """Wrap a git runner so ``hook`` runs once, just before the tally's final branch
    listing (the only call with exactly this argument list)."""
    done = []

    def run(args, **kw):
        if list(args) == _FOR_EACH_REF and not done:
            done.append(1)
            hook()
        return git_runner(args, **kw)

    return run


def test_s8_worktree_released_before_publication_is_counted(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    landed = _merged(repo, "worker-6-landed")
    wt = tmp_path / "wt6"
    git(repo, "worktree", "add", "-q", str(wt), "worker-6-landed")
    runner = _release_hook(
        readopt.make_git(repo), lambda: git(repo, "worktree", "remove", "--force", str(wt))
    )
    rc = reap(
        repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state, prs=[landed],
        git=runner,
    )  # fmt: skip
    assert rc == 0
    assert state.read_text().endswith(" total=1 reasons=worktree-released:1\n")
    capsys.readouterr()
    line, _, _ = _bck(repo, capsys, keep_state=state)
    assert _local_of(line) == 1 and _keep_total_of(line) == _local_of(line)


def test_s9_branch_created_after_classification_counts_as_other(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    make_branch(repo, "worker-1-young")
    runner = _release_hook(readopt.make_git(repo), lambda: git(repo, "branch", "late", "main"))
    rc = reap(
        repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state, git=runner
    )  # fmt: skip
    assert rc == 0
    assert state.read_text().endswith(" total=2 reasons=grace:1,other:1\n")
    capsys.readouterr()
    line, _, _ = _bck(repo, capsys, keep_state=state)
    assert _keep_total_of(line) == _local_of(line) == 2


def test_s10_kept_branch_deleted_before_publication_is_not_counted(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    make_branch(repo, "worker-1-young")
    make_branch(repo, "worker-2-young")
    runner = _release_hook(
        readopt.make_git(repo), lambda: git(repo, "branch", "-D", "worker-2-young")
    )
    rc = reap(
        repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state, git=runner
    )  # fmt: skip
    assert rc == 0
    assert state.read_text().endswith(" total=1 reasons=grace:1\n")
    capsys.readouterr()
    line, _, _ = _bck(repo, capsys, keep_state=state)
    assert _keep_total_of(line) == _local_of(line) == 1


def test_s11_counted_helper_raises_on_symbolic_ref_failure(repo):
    real = readopt.make_git(repo)

    def bad(args, **kw):
        if list(args[:1]) == ["symbolic-ref"]:
            return 128, ""
        return real(args, **kw)

    with pytest.raises(readopt.GitError):
        readopt._counted_local_branches(bad)
    assert readopt._local_branch_count(bad, repo) == (None, None)


def _pairs(n: int) -> str:
    names = sorted(readopt.KEEP_STATE_REASONS)[:n]
    return ",".join(f"{r}:1" for r in names)


def test_s12_vocabulary_is_21_and_the_reader_bound_is_21_pairs(tmp_path, capsys):
    assert (
        len(readopt.KEEP_STATE_REASONS) == 21 and "worktree-released" in readopt.KEEP_STATE_REASONS
    )
    state = _ks(tmp_path)
    text = f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=21 reasons={_pairs(21)}\n"
    assert readopt._read_keep_state(_put_state(state, text), KEEP_AT) is not None
    assert capsys.readouterr().err == ""
    text22 = f"REAP-KEEP v=1 at={KEEP_AT} mode=on total=22 reasons={_pairs(21)},grace:1\n"
    assert readopt._read_keep_state(_put_state(state, text22), KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=malformed\n"


# --- #2629 S2 unit-test round 3: mutants that survived the first round-3 suite --------------


def test_s13_foreign_gid_directory_that_is_not_group_writable_is_accepted(tmp_path, capsys):
    # A foreign group on a 0o700 directory grants nothing (no group bit is set) and must not
    # turn the tally permanently unknown.
    foreign = [g for g in os.getgroups() if g != os.getegid()]
    if not foreign:
        pytest.skip("no supplementary group to chown to")
    state = _put_state(_ks(tmp_path), KEEP_OK)
    _chown_group_or_skip(state.parent, foreign[0])
    state.parent.chmod(0o700)
    assert readopt._read_keep_state(state, KEEP_AT) is not None
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == "" and state.is_file()


def _foreign_gid_hos(tmp_path: Path, mode: int) -> Path:
    foreign = [g for g in os.getgroups() if g != os.getegid()]
    if not foreign:
        pytest.skip("no supplementary group to chown to")
    hos = tmp_path / "hos"
    state = _put_state(hos / "hos-keep-state" / "reap-keep.state", KEEP_OK)
    _chown_group_or_skip(hos, foreign[0])
    hos.chmod(mode)
    return state


@pytest.mark.parametrize("mode", [0o770, 0o775, 0o755])
def test_s16_group_writable_foreign_gid_parent_is_trusted_both_ways(tmp_path, capsys, mode):
    # The git common dir may be group-writable (documented trust boundary); and the old hos/
    # gid rule is gone, so a foreign gid on the parent changes nothing.
    state = _foreign_gid_hos(tmp_path, mode)
    assert readopt._read_keep_state(state, KEEP_AT) is not None
    readopt._write_keep_state(state, KEEP_AT + 5, "dry-run", {"grace": 1})
    assert capsys.readouterr().err == ""
    assert readopt._read_keep_state(state, KEEP_AT + 5)[1] == "dry-run"


def test_s16b_group_writable_foreign_gid_parent_reads_known_at_branch_counts(
    repo, tmp_path, capsys
):
    state = _foreign_gid_hos(tmp_path, 0o775)
    line, _, err = _bck(repo, capsys, keep_state=state, now=KEEP_AT)
    assert " keep_mode=on keep_total=3 " in line and err == ""


def test_s16c_group_writable_hos_beside_the_state_never_matters(repo, tmp_path, capsys):
    # hos/ is not touched or checked: a foreign-gid group-writable hos/ in the common dir
    # does not affect the writer or the reader.
    foreign = [g for g in os.getgroups() if g != os.getegid()]
    hos = repo / ".git" / "hos"
    hos.mkdir(exist_ok=True)
    if foreign:
        _chown_group_or_skip(hos, foreign[0])
    hos.chmod(0o775)
    state = readopt.keep_state_path(readopt.make_git(repo), repo)
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == ""
    assert readopt._read_keep_state(state, KEEP_AT)[2] == 1
    assert state.parent.parent.name == ".git" and "hos-keep-state" not in os.listdir(hos)
    assert (hos.stat().st_mode & 0o777) == 0o775  # never chmod-ed


def test_s16d_other_writable_common_dir_is_refused_both_ways(repo, capsys):
    state = readopt.keep_state_path(readopt.make_git(repo), repo)
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    assert capsys.readouterr().err == ""
    common = state.parent.parent
    common.chmod(0o777)
    try:
        assert readopt._read_keep_state(state, KEEP_AT) is None
        assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
        readopt._write_keep_state(state, KEEP_AT + 5, "dry-run", {"grace": 1})
        assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    finally:
        common.chmod(0o755)


def test_s16e_keep_dir_with_a_group_bit_is_refused_inside_a_trusted_parent(tmp_path, capsys):
    state = _put_state(tmp_path / "hos-keep-state" / "reap-keep.state", KEEP_OK)
    state.parent.chmod(0o710)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    readopt._write_keep_state(state, KEEP_AT + 5, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"


def test_s16f_foreign_gid_keep_dir_with_group_write_is_refused(tmp_path, capsys):
    foreign = [g for g in os.getgroups() if g != os.getegid()]
    if not foreign:
        pytest.skip("no supplementary group to chown to")
    state = _put_state(tmp_path / "hos-keep-state" / "reap-keep.state", KEEP_OK)
    _chown_group_or_skip(state.parent, foreign[0])
    state.parent.chmod(0o770)
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"


def test_s14_writer_never_reuses_an_existing_temp_name(tmp_path, capsys, monkeypatch):
    # O_EXCL: a pre-planted file at the temp name is not opened or written through.
    state = _ks(tmp_path)
    state.parent.mkdir(mode=0o700)
    monkeypatch.setattr(readopt.secrets, "token_hex", lambda n=8: "0" * 16)
    planted = state.parent / ".reap-keep.0000000000000000.tmp"
    planted.write_text("planted\n" + "x" * 400)
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    err = capsys.readouterr().err
    assert err.startswith("readopt: keep-state not written: ") and "bad-dir" not in err
    assert not state.exists()


def test_s15_current_branch_released_before_publication_is_counted(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    make_branch(repo, "worker-6-current")
    git(repo, "checkout", "-q", "worker-6-current")
    runner = _release_hook(readopt.make_git(repo), lambda: git(repo, "checkout", "-q", "main"))
    rc = reap(
        repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state, git=runner
    )  # fmt: skip
    assert rc == 0
    assert state.read_text().endswith(" total=1 reasons=worktree-released:1\n")
    capsys.readouterr()
    line, _, _ = _bck(repo, capsys, keep_state=state)
    assert _local_of(line) == 1 and _keep_total_of(line) == _local_of(line)


def test_s16_counted_helper_accepts_a_detached_head(repo):
    make_branch(repo, "worker-1-young")
    git(repo, "checkout", "-q", "--detach")
    assert readopt._counted_local_branches(readopt.make_git(repo)) == ["worker-1-young"]
    assert readopt._local_branch_count(readopt.make_git(repo), repo)[0] == 1


def test_s17_failed_exclusive_open_leaves_a_planted_temp_file_alone(tmp_path, capsys, monkeypatch):
    state = _ks(tmp_path)
    state.parent.mkdir(mode=0o700)
    monkeypatch.setattr(readopt.secrets, "token_hex", lambda n: "f" * 16)
    planted = state.parent / f".reap-keep.{'f' * 16}.tmp"
    planted.write_text("not ours\n")
    readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    err = capsys.readouterr().err
    assert planted.read_text() == "not ours\n"
    assert err.startswith("readopt: keep-state not written:") and len(err.splitlines()) == 1
    assert not state.exists()


# =============================================================================
# #2647 S1: coherent branch snapshot (CWE-362) and tip-matched tally (CWE-367)
# =============================================================================


def _flaky_listing(real, unstable_calls):
    """Wrap a runner: the first ``unstable_calls`` snapshot listings (None = every one) gain
    a phantom branch whose name differs on each call, so no two views can agree."""
    calls = []

    def run(args, **kw):
        rc, out = real(args, **kw)
        if list(args) == _FOR_EACH_REF and (unstable_calls is None or len(calls) < unstable_calls):
            calls.append(1)
            out += f"\nrefs/heads/phantom-{len(calls)} {'a' * 40}"
        return rc, out

    return run


def test_t2_snapshot_retries_until_two_consecutive_views_agree(repo):
    make_branch(repo, "worker-1-young")
    real = readopt.make_git(repo)
    snap = readopt._local_branch_snapshot(_flaky_listing(real, 1))
    assert snap == readopt._local_branch_snapshot(real)
    assert [n for n, _ in snap] == ["worker-1-young"]
    assert readopt._counted_local_branches(_flaky_listing(real, 1)) == ["worker-1-young"]


def test_t3_snapshot_that_never_stabilises_raises(repo):
    make_branch(repo, "worker-1-young")
    flaky = _flaky_listing(readopt.make_git(repo), None)
    with pytest.raises(readopt.GitError, match="unstable branch snapshot"):
        readopt._local_branch_snapshot(flaky)
    assert readopt._local_branch_count(flaky, repo) == (None, None)


def test_t4_unstable_snapshot_writes_no_state_and_changes_nothing_else(repo, tmp_path, capsys):
    make_branch(repo, "worker-1-young")
    kw = dict(now=time.time(), dry_run=True, do_remote=False)
    assert reap(repo, **kw) == 0
    plain = capsys.readouterr()
    state = _ks(tmp_path)
    flaky = _flaky_listing(readopt.make_git(repo), None)
    assert reap(repo, keep_state=state, git=flaky, **kw) == 0
    out, err = capsys.readouterr()
    assert out == plain.out
    assert not state.exists()
    assert err == "readopt: keep-state not written: unstable branch snapshot\n"


def test_t5_dry_run_would_reap_whose_tip_moved_is_tallied_other(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    landed = _merged(repo, "worker-2-landed")
    runner = _release_hook(
        readopt.make_git(repo), lambda: git(repo, "branch", "-f", "worker-2-landed", "main")
    )
    rc = reap(
        repo, now=time.time(), dry_run=True, do_remote=False, keep_state=state, prs=[landed],
        git=runner,
    )  # fmt: skip
    assert rc == 0
    assert state.read_text().endswith(" total=1 reasons=other:1\n")


def test_t6_kept_branch_whose_tip_moved_is_tallied_other(repo, tmp_path, capsys):
    state = _ks(tmp_path)
    make_branch(repo, "worker-1-young")
    runner = _release_hook(
        readopt.make_git(repo), lambda: git(repo, "branch", "-f", "worker-1-young", "main")
    )
    rc = reap(repo, now=time.time(), do_remote=False, keep_state=state, git=runner)
    assert rc == 0
    assert state.read_text().endswith(" mode=on total=1 reasons=other:1\n")


# --- #2647 S1 unit-test round 1: mutants that survived the first suite ---------------------


def _fstat_for(monkeypatch, target: Path, *, uid_shift: int = 0, as_regular: bool = False):
    """Make ``os.fstat`` lie about ONE directory (found by inode): another owner, or a
    non-directory type. Lets each ownership/type check in ``_open_keep_dir`` be pinned alone."""
    ino = target.stat().st_ino
    real = os.fstat

    def fake(fd):
        st = real(fd)
        if st.st_ino != ino:
            return st
        fields = list(st)[:10]
        fields[4] += uid_shift
        if as_regular:
            fields[0] = (fields[0] & 0o7777) | 0o100000
        return os.stat_result(fields)

    monkeypatch.setattr(readopt.os, "fstat", fake)


@pytest.mark.parametrize("which", ["hos", "keep"])
@pytest.mark.parametrize("lie", ["foreign-owner", "not-a-directory"])
def test_u1_each_directory_is_checked_for_owner_and_type_on_its_own(
    tmp_path, capsys, monkeypatch, which, lie
):
    state = _put_state(tmp_path / "hos" / "hos-keep-state" / "reap-keep.state", KEEP_OK)
    target = state.parent.parent if which == "hos" else state.parent
    _fstat_for(monkeypatch, target, uid_shift=1 if lie == "foreign-owner" else 0,
               as_regular=lie == "not-a-directory")  # fmt: skip
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    before = state.read_bytes()
    readopt._write_keep_state(state, KEEP_AT + 9, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert state.read_bytes() == before


def test_u2_symlinked_keep_state_dir_is_refused_even_when_the_target_is_private(tmp_path, capsys):
    hos = tmp_path / "hos"
    hos.mkdir(mode=0o700)
    real_keep = tmp_path / "elsewhere"
    _put_state(real_keep / "reap-keep.state", KEEP_OK)
    (hos / "hos-keep-state").symlink_to(real_keep, target_is_directory=True)
    state = hos / "hos-keep-state" / "reap-keep.state"
    assert readopt._read_keep_state(state, KEEP_AT) is None
    assert capsys.readouterr().err == "readopt: keep-state ignored reason=bad-dir\n"
    before = (real_keep / "reap-keep.state").read_bytes()
    readopt._write_keep_state(state, KEEP_AT + 9, "on", {"grace": 1})
    assert capsys.readouterr().err == "readopt: keep-state not written: bad-dir\n"
    assert sorted(p.name for p in real_keep.iterdir()) == ["reap-keep.state"]
    assert (real_keep / "reap-keep.state").read_bytes() == before


def _open_fds() -> int:
    return len(os.listdir("/proc/self/fd"))


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc/self/fd")
@pytest.mark.parametrize("case", ["ok", "keep-group-writable", "hos-other-writable", "absent"])
def test_u3_directory_descriptors_are_released_on_every_path(tmp_path, capsys, case):
    state = _put_state(tmp_path / "hos" / "hos-keep-state" / "reap-keep.state", KEEP_OK)
    if case == "keep-group-writable":
        state.parent.chmod(0o770)
    elif case == "hos-other-writable":
        state.parent.parent.chmod(0o707)
    elif case == "absent":
        # parent exists, hos-keep-state does not: the reader is silent and the tally unknown
        state = tmp_path / "hos" / "hos-keep-state-absent" / "reap-keep.state"
    readopt._read_keep_state(state, KEEP_AT)  # warm up lazy imports and fds
    capsys.readouterr()
    if case != "absent":
        readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    before = _open_fds()
    for _ in range(3):
        result = readopt._read_keep_state(state, KEEP_AT)
        if case != "absent":
            readopt._write_keep_state(state, KEEP_AT, "on", {"grace": 1})
    err = capsys.readouterr().err
    assert _open_fds() == before
    if case == "absent":
        assert result is None and err == "" and not state.parent.exists()


def _runner_with(real, *, symref=None, no_worktrees=False):
    """Wrap a runner: ``symref`` is a list of (rc, out) answers for the first symbolic-ref
    calls; ``no_worktrees`` hides every worktree-checked-out branch."""
    pending = list(symref or [])

    def run(args, **kw):
        if list(args[:1]) == ["symbolic-ref"] and pending:
            return pending.pop(0)
        rc, out = real(args, **kw)
        if no_worktrees and list(args[:2]) == ["worktree", "list"]:
            out = "".join(ln + "\n" for ln in out.splitlines() if not ln.startswith("branch "))
        return rc, out

    return run


def test_u4_snapshot_accepts_the_third_attempt_but_not_a_fourth(repo):
    make_branch(repo, "worker-1-young")
    real = readopt.make_git(repo)
    # Two listings per attempt: 4 unstable listings spoil attempts 1 and 2 only.
    snap = readopt._local_branch_snapshot(_flaky_listing(real, 4))
    assert [n for n, _ in snap] == ["worker-1-young"]
    # 6 unstable listings spoil attempts 1-3: exactly three attempts are made, then it raises.
    with pytest.raises(readopt.GitError, match="unstable branch snapshot"):
        readopt._local_branch_snapshot(_flaky_listing(real, 6))


def test_u5_current_branch_is_excluded_even_when_no_worktree_lists_it(repo):
    make_branch(repo, "worker-1-young")
    make_branch(repo, "worker-2-current")
    git(repo, "checkout", "-q", "worker-2-current")
    runner = _runner_with(readopt.make_git(repo), no_worktrees=True)
    assert [n for n, _ in readopt._local_branch_snapshot(runner)] == ["worker-1-young"]


def test_u6_a_current_branch_that_changes_between_reads_forces_a_retry(repo):
    make_branch(repo, "worker-1-young")
    make_branch(repo, "worker-2-current")
    git(repo, "checkout", "-q", "worker-2-current")
    runner = _runner_with(readopt.make_git(repo), symref=[(0, "worker-1-young")], no_worktrees=True)
    # The first view reports another current branch; only a retry settles on the real one.
    assert [n for n, _ in readopt._local_branch_snapshot(runner)] == ["worker-1-young"]
    runner = _runner_with(readopt.make_git(repo), symref=[(0, "zzz")], no_worktrees=True)
    assert [n for n, _ in readopt._local_branch_snapshot(runner)] == ["worker-1-young"]


# --- #2647 S1 r4 (ruling A): name-only count stability; unknown WARN ------------------------


def _tip_churning(real, only=None):
    """Wrap a runner: every branch listing reports a different tip for each branch (or just
    ``only``) on every read, so no two raw views are ever identical while the NAME set never
    changes."""
    calls = []

    def run(args, **kw):
        rc, out = real(args, **kw)
        if list(args) == _FOR_EACH_REF:
            calls.append(1)
            rows = []
            for ln in out.splitlines():
                ref = ln.split(" ")[0]
                if only is None or ref == f"refs/heads/{only}":
                    ln = f"{ref} {len(calls):040x}"
                rows.append(ln + "\n")
            out = "".join(rows)
        return rc, out

    return run


def _name_churning(real):
    calls = []

    def run(args, **kw):
        rc, out = real(args, **kw)
        if list(args) == _FOR_EACH_REF:
            calls.append(1)
            out += f"\nrefs/heads/phantom-{len(calls)} {'a' * 40}"
        return rc, out

    return run


def test_v1_tip_churn_on_every_read_leaves_local_a_number(repo, capsys):
    make_branch(repo, "worker-1-young")
    churn = _tip_churning(readopt.make_git(repo))
    # Every branch, including the protected main, changes tip on every read.
    with pytest.raises(readopt.GitError, match="unstable"):
        readopt._local_branch_snapshot(churn)
    assert readopt._local_branch_count(churn, repo)[0] == 1
    line, _, _ = _bck(repo, capsys, git=churn)
    assert _local_of(line) == 1 and " over=0 " in line


def test_v1b_tip_churn_on_a_protected_branch_alone_does_not_matter(repo):
    make_branch(repo, "worker-1-young")
    churn = _tip_churning(readopt.make_git(repo), only="main")
    assert readopt._counted_local_branches(churn) == ["worker-1-young"]


def test_r5a_snapshot_ignores_tip_churn_on_a_protected_branch(repo):
    make_branch(repo, "worker-1-young")
    real = readopt.make_git(repo)
    stable = readopt._local_branch_snapshot(real)
    assert [n for n, _ in stable] == ["worker-1-young"]
    assert readopt._local_branch_snapshot(_tip_churning(real, only="main")) == stable


def test_r5b_snapshot_ignores_tip_churn_on_current_and_worktree_branches(repo, tmp_path):
    make_branch(repo, "worker-1-young")
    make_branch(repo, "worker-2-cur")
    make_branch(repo, "worker-3-wt")
    git(repo, "worktree", "add", "-q", str(tmp_path / "wt"), "worker-3-wt")
    git(repo, "checkout", "-q", "worker-2-cur")
    real = readopt.make_git(repo)
    stable = readopt._local_branch_snapshot(real)
    assert [n for n, _ in stable] == ["worker-1-young"]
    for excluded in ("worker-2-cur", "worker-3-wt"):
        assert readopt._local_branch_snapshot(_tip_churning(real, only=excluded)) == stable


def test_r5c_tip_churn_on_a_counted_branch_is_still_unstable(repo):
    make_branch(repo, "worker-1-young")
    churn = _tip_churning(readopt.make_git(repo), only="worker-1-young")
    with pytest.raises(readopt.GitError, match="unstable branch snapshot"):
        readopt._local_branch_snapshot(churn)


def test_r5e_snapshot_is_sorted_and_order_insensitive_between_reads(repo):
    make_branch(repo, "worker-1-young")
    make_branch(repo, "worker-2-young")
    real = readopt.make_git(repo)
    calls = []

    def run(args, **kw):
        rc, out = real(args, **kw)
        if list(args) == _FOR_EACH_REF:
            calls.append(1)
            lines = out.splitlines()
            if len(calls) % 2:  # alternate reads list the same refs in reverse order
                lines.reverse()
            out = "".join(ln + "\n" for ln in lines)
        return rc, out

    snap = readopt._local_branch_snapshot(run)
    assert [n for n, _ in snap] == ["worker-1-young", "worker-2-young"]
    assert len(calls) == 2  # accepted on the first attempt: order alone is not instability


def test_r5d_excluded_branch_churn_still_writes_the_keep_state(repo, tmp_path, capsys):
    make_branch(repo, "worker-1-young")
    kw = dict(now=time.time(), dry_run=True, do_remote=False)
    assert reap(repo, **kw) == 0
    plain = capsys.readouterr()
    state = _ks(tmp_path)
    churn = _tip_churning(readopt.make_git(repo), only="main")
    assert reap(repo, keep_state=state, git=churn, **kw) == 0
    out, err = capsys.readouterr()
    assert out == plain.out
    assert state.exists()
    assert "keep-state not written" not in err


def test_v2_name_churn_that_never_stabilises_is_unknown_with_a_warn(repo, capsys):
    make_branch(repo, "worker-1-young")
    churn = _name_churning(readopt.make_git(repo))
    assert readopt._local_branch_count(churn, repo) == (None, None)
    line, out, _ = _bck(repo, capsys, git=churn)
    assert " local=unknown " in line and " remote=skipped " in line and " over=0 " in line
    warns = [ln for ln in out if ln.startswith("WARN: branch count unknown ")]
    assert len(warns) == 1 and warns[0].endswith(" (#2647)")
    assert not [ln for ln in out if "above threshold" in ln]


def test_v3_unknown_local_with_a_known_remote_under_threshold_is_over_zero_and_warns(repo, capsys):
    make_branch(repo, "worker-1-young")
    churn = _name_churning(readopt.make_git(repo))
    line, out, _ = _bck(
        repo, capsys, git=churn, local_only=False, remote_heads=lambda pat: [],
        pulls=lambda state: [],
    )  # fmt: skip
    assert " local=unknown " in line and " remote=0 " in line and " over=0 " in line
    assert len([ln for ln in out if ln.startswith("WARN: branch count unknown ")]) == 1
    assert not [ln for ln in out if "above threshold" in ln]


def test_v3b_all_known_and_under_threshold_prints_no_warn(repo, capsys):
    make_branch(repo, "worker-1-young")
    line, out, _ = _bck(
        repo, capsys, local_only=False, remote_heads=lambda pat: [], pulls=lambda state: []
    )  # fmt: skip
    assert " local=1 " in line and " remote=0 " in line and " over=0 " in line
    assert not [ln for ln in out if "branch count" in ln]


def test_v3c_known_local_with_unknown_remote_warns(repo, capsys):
    make_branch(repo, "worker-1-young")

    def down(pat):
        raise RuntimeError("remote down")

    line, out, _ = _bck(repo, capsys, local_only=False, remote_heads=down)
    assert " local=1 " in line and " remote=unknown " in line and " over=0 " in line
    assert len([ln for ln in out if ln.startswith("WARN: branch count unknown ")]) == 1


def test_v3d_over_threshold_and_unknown_prints_both_warns_threshold_first(repo, capsys):
    make_branch(repo, "worker-1-young")

    def down(pat):
        raise RuntimeError("remote down")

    _, out, _ = _bck(repo, capsys, local_only=False, remote_heads=down, threshold=0)
    warns = [ln for ln in out if ln.startswith("WARN: branch count")]
    assert [w.split(" (")[0].split(" role=")[0] for w in warns] == [
        "WARN: branch count above threshold",
        "WARN: branch count unknown",
    ]


def test_v4_everything_unknown_with_a_remote_warns(repo, capsys):
    make_branch(repo, "worker-1-young")
    churn = _name_churning(readopt.make_git(repo))

    def down(pat):
        raise RuntimeError("remote down")

    line, out, _ = _bck(repo, capsys, git=churn, local_only=False, remote_heads=down)
    assert " local=unknown " in line and " remote=unknown " in line and " over=0 " in line
    assert len([ln for ln in out if ln.startswith("WARN: branch count unknown ")]) == 1


def test_v5_counted_names_exclude_the_current_branch_even_when_no_worktree_lists_it(repo):
    make_branch(repo, "worker-1-young")
    make_branch(repo, "worker-2-current")
    git(repo, "checkout", "-q", "worker-2-current")
    runner = _runner_with(readopt.make_git(repo), no_worktrees=True)
    assert readopt._counted_local_branches(runner) == ["worker-1-young"]


def test_v5b_counted_names_accept_the_third_attempt_but_not_a_fourth(repo):
    make_branch(repo, "worker-1-young")
    real = readopt.make_git(repo)
    # Two listings per attempt: 4 unstable listings spoil attempts 1 and 2 only.
    assert readopt._counted_local_branches(_flaky_listing(real, 4)) == ["worker-1-young"]
    with pytest.raises(readopt.GitError, match="unstable branch snapshot"):
        readopt._counted_local_branches(_flaky_listing(real, 6))


def test_v5c_unknown_warn_repeats_the_branch_counts_fields_and_keep_fields(repo, capsys):
    make_branch(repo, "worker-1-young")
    churn = _name_churning(readopt.make_git(repo))
    line, out, _ = _bck(repo, capsys, git=churn)
    body = line.split("BRANCH-COUNTS ", 1)[1]
    fields, keep = body.split(" over=0 ", 1)
    assert fields.startswith("role=") and keep.startswith("keep_age_m=")
    assert [ln for ln in out if ln.startswith("WARN: branch count unknown ")] == [
        f"WARN: branch count unknown {fields} {keep} (#2647)"
    ]
