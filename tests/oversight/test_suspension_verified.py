"""Tests for the verified role-suspension status (#2393).

`verified_suspension_status` honours a working-tree SUSPENDED line only when it is
identical on origin's default branch. A fixed clock, stubbed issue state and a stub
default-branch reader are used: no network, nothing written outside tmp_path.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.conftest import load_module_from_path

REPO = Path(__file__).resolve().parents[2]
sm = load_module_from_path(
    "suspension_manager_verified", REPO / "scripts/oversight/suspension_manager.py"
)

GATE = "security-reviewer"
LINE = f"SUSPENDED: {GATE} expires: 2026-12-31"
EXTENDED = f"SUSPENDED: {GATE} expires: 2027-12-31"
TODAY = "2026-11-06"
SHA = "a" * 40


def text(*lines: str) -> str:
    body = "\n".join(lines)
    return f"Authorized by: Test Human\n\n## Currently suspended\n\n{body}\n"


class Reader:
    """Stub default-branch reader that records calls."""

    def __init__(self, main_text=None, error=None, exc=None):
        self.result = {"text": main_text, "error": error, "sha": SHA, "branch": "main"}
        self.exc = exc
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.result


def verify(worktree, reader, gate=GATE, today=TODAY):
    return sm.verified_suspension_status(
        gate, worktree, reader, today=today, issue_state=lambda n: ("open", None, [])
    )


def test_added_on_branch_only_is_unverified_when_main_has_no_file():
    st = verify(text(LINE), Reader(main_text=None))
    assert st["status"] == "unverified"
    assert "added on this branch" in st["detail"]
    assert "origin/main" in st["detail"]
    assert sm._STATUS_EXIT[st["status"]] == 6


def test_added_on_branch_only_is_unverified_when_main_has_no_line():
    st = verify(text(LINE), Reader(main_text=text()))
    assert st["status"] == "unverified"
    assert "added on this branch" in st["detail"]


def test_edited_on_branch_is_unverified():
    st = verify(text(EXTENDED), Reader(main_text=text(LINE)))
    assert st["status"] == "unverified"
    assert "edited on this branch" in st["detail"]
    assert st["sha"] == SHA


def test_identical_on_both_is_active():
    st = verify(text(LINE), Reader(main_text=text(LINE)))
    assert st["status"] == "active"
    assert st["expires"] == "2026-12-31"
    assert st["sha"] == SHA


def test_identical_but_expired_on_main_is_expired():
    st = verify(text(LINE), Reader(main_text=text(LINE)), today="2027-01-01")
    assert st["status"] == "expired"
    assert st["sha"] == SHA


def test_reader_error_is_unknown():
    st = verify(text(LINE), Reader(error="S4: could not confirm origin/main is current"))
    assert st["status"] == "unknown"
    assert "could not confirm" in st["detail"]
    assert sm._STATUS_EXIT[st["status"]] == 5


def test_reader_empty_string_error_is_still_unknown():
    # Only a None error means "no error"; an empty-string error must fail closed.
    reader = Reader(main_text=text(LINE), error="")
    st = verify(text(LINE), reader)
    assert st["status"] == "unknown"
    assert st["sha"] is None


def test_unverified_detail_falls_back_to_default_branch_name():
    reader = Reader(main_text=None)
    reader.result["branch"] = None
    st = verify(text(LINE), reader)
    assert st["status"] == "unverified"
    assert "origin/default branch" in st["detail"]


def test_repo_root_is_forwarded_to_the_default_issue_lookup(monkeypatch):
    line = f"SUSPENDED: {GATE} until-closed: #77"
    seen = []

    def fake_lookup(n, repo_root="."):
        seen.append((n, repo_root))
        return ("open", None, [])

    monkeypatch.setattr(sm, "_default_issue_state", fake_lookup)
    st = sm.verified_suspension_status(
        GATE, text(line), Reader(main_text=text(line)), today=TODAY, repo_root="/some/repo"
    )
    assert st["status"] == "active"
    assert seen == [(77, "/some/repo")]


def test_reader_raising_is_unknown():
    st = verify(text(LINE), Reader(exc=RuntimeError("boom")))
    assert st["status"] == "unknown"
    assert "RuntimeError" in st["detail"]


def test_reader_non_dict_is_unknown():
    st = verify(text(LINE), lambda: None)
    assert st["status"] == "unknown"


@pytest.mark.parametrize("main_text", [None, text(LINE)])
def test_worktree_without_line_is_absent_and_does_not_read_main(main_text):
    reader = Reader(main_text=main_text)
    st = verify(text(), reader)
    assert st["status"] == "absent"
    assert reader.calls == 0
    assert st["sha"] is None


def test_other_role_edit_does_not_affect_this_role():
    other = "SUSPENDED: dep-mapper expires: 2026-12-31"
    other_edited = "SUSPENDED: dep-mapper expires: 2027-12-31"
    st = verify(text(LINE, other_edited), Reader(main_text=text(LINE, other)))
    assert st["status"] == "active"
    st = verify(text(LINE, other_edited), Reader(main_text=text(LINE, other)), gate="dep-mapper")
    assert st["status"] == "unverified"


def test_html_comment_lines_ignored_on_both_sides():
    commented = f"<!--\n{LINE}\n-->\n"
    reader = Reader(main_text=text(LINE))
    st = verify(f"{commented}\n## Currently suspended\n", reader)
    assert st["status"] == "absent"
    assert reader.calls == 0
    # A commented-out line on main does not make a branch line verified.
    st = verify(text(LINE), Reader(main_text=f"{commented}\n## Currently suspended\n"))
    assert st["status"] == "unverified"


REVIEW_BY = f"SUSPENDED: {GATE} expires: 2026-12-31 review-by: 2026-12-01"


def test_duplicated_line_on_worktree_only_is_unverified():
    st = verify(text(LINE, LINE), Reader(main_text=text(LINE)))
    assert st["status"] == "unverified"
    assert "edited on this branch" in st["detail"]


def test_same_lines_in_different_order_is_unverified():
    st = verify(text(LINE, REVIEW_BY), Reader(main_text=text(REVIEW_BY, LINE)))
    assert st["status"] == "unverified"


def test_identical_duplicated_lines_on_both_sides_is_malformed():
    st = verify(text(LINE, LINE), Reader(main_text=text(LINE, LINE)))
    assert st["status"] == "malformed"
    assert st["sha"] == SHA


def test_identical_line_with_closed_until_closed_issue_is_expired():
    line = f"SUSPENDED: {GATE} until-closed: #77"
    seen = []

    def closed(n):
        seen.append(n)
        return ("closed", "completed", [])

    st = sm.verified_suspension_status(
        GATE, text(line), Reader(main_text=text(line)), today=TODAY, issue_state=closed
    )
    assert st["status"] == "expired"
    assert st["until_closed"] == 77
    assert seen == [77]


def test_crlf_on_worktree_side_only_is_still_active():
    # strip() removes the trailing \r, so line-ending differences do not unverify.
    crlf = text(LINE).replace("\n", "\r\n")
    st = verify(crlf, Reader(main_text=text(LINE)))
    assert st["status"] == "active"
    assert st["sha"] == SHA


def test_gate_lines_helper_order_and_filter():
    t = text(LINE, "SUSPENDED: dep-mapper", f"  {EXTENDED}  ")
    assert sm._gate_lines(t, GATE) == [LINE, EXTENDED]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def run_cli(monkeypatch, tmp_path, capsys, worktree, main_text, argv_extra=()):
    (tmp_path / "contract").mkdir()
    (tmp_path / "contract" / "gate-suspension.md").write_text(worktree)
    monkeypatch.chdir(tmp_path)
    reader = Reader(main_text=main_text)
    monkeypatch.setattr(sm, "read_default_branch_suspension", lambda *a, **k: reader())
    monkeypatch.setattr(
        sm.sys, "argv", ["suspension_manager.py", "--verified-suspension-status", GATE, *argv_extra]
    )
    code = sm.main()
    out = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines() if "=" in line)
    return code, out


def test_cli_prints_all_keys_and_maps_exit(monkeypatch, tmp_path, capsys):
    far = f"SUSPENDED: {GATE} expires: 2999-12-31"
    code, out = run_cli(monkeypatch, tmp_path, capsys, text(far), text(far))
    assert code == 0
    assert list(out) == [
        "STATUS",
        "GATE",
        "EXPIRES",
        "UNTIL_CLOSED",
        "VERIFIED_SHA",
        "DETAIL",
    ]
    assert out["STATUS"] == "active"
    assert out["GATE"] == GATE
    assert out["EXPIRES"] == "2999-12-31"
    assert out["UNTIL_CLOSED"] == ""
    assert out["VERIFIED_SHA"] == SHA


def test_cli_unverified_exit_6(monkeypatch, tmp_path, capsys):
    code, out = run_cli(monkeypatch, tmp_path, capsys, text(LINE), None)
    assert code == 6
    assert out["STATUS"] == "unverified"


def test_cli_ignores_suspension_file_flag(monkeypatch, tmp_path, capsys):
    other = tmp_path / "other.md"
    other.write_text(text())
    far = f"SUSPENDED: {GATE} expires: 2999-12-31"
    code, out = run_cli(
        monkeypatch, tmp_path, capsys, text(far), None, argv_extra=("--suspension-file", str(other))
    )
    assert code == 6
    assert out["STATUS"] == "unverified"


# ---------------------------------------------------------------------------
# End to end with real git (local bare "origin")
# ---------------------------------------------------------------------------

OTHER_GATE = "dep-mapper"
FAR = f"SUSPENDED: {GATE} expires: 2999-12-31"
OTHER_FAR = f"SUSPENDED: {OTHER_GATE} expires: 2999-12-31"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


@pytest.fixture
def clone(tmp_path, monkeypatch):
    """A clone whose origin is a local bare repo, with the suspension file pushed on main."""
    home = tmp_path / "home"
    home.mkdir()
    for key, val in {
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }.items():
        monkeypatch.setenv(key, val)
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True
    )
    work = tmp_path / "work"
    subprocess.run(["git", "clone", str(origin), str(work)], check=True, capture_output=True)
    git(work, "checkout", "-b", "main")
    (work / "contract").mkdir()
    (work / sm.SUSPENSION_FILE).write_text(text(FAR))
    git(work, "add", sm.SUSPENSION_FILE)
    git(work, "commit", "-m", "suspend")
    git(work, "push", "origin", "main")
    git(work, "fetch", "origin")
    return work


def e2e_status(work: Path, gate: str, worktree_text: str):
    return sm.verified_suspension_status(
        gate,
        worktree_text,
        lambda: sm.read_default_branch_suspension(repo_root=work),
        today=TODAY,
        issue_state=lambda n: ("open", None, []),
    )


def test_e2e_unchanged_worktree_is_active(clone):
    st = e2e_status(clone, GATE, (clone / sm.SUSPENSION_FILE).read_text())
    assert st["status"] == "active"
    assert st["expires"] == "2999-12-31"
    assert re.fullmatch(r"[0-9a-f]{40,64}", st["sha"])


def test_e2e_worktree_edit_adding_second_gate_is_unverified(clone):
    edited = text(FAR, OTHER_FAR)
    (clone / sm.SUSPENSION_FILE).write_text(edited)
    assert e2e_status(clone, OTHER_GATE, edited)["status"] == "unverified"
    assert e2e_status(clone, GATE, edited)["status"] == "active"


def test_e2e_origin_ahead_of_local_ref_is_unknown(clone, tmp_path):
    other = tmp_path / "other"
    subprocess.run(
        ["git", "clone", str(tmp_path / "origin.git"), str(other)], check=True, capture_output=True
    )
    (other / sm.SUSPENSION_FILE).write_text(text())
    git(other, "commit", "-am", "revoke")
    git(other, "push", "origin", "main")
    st = e2e_status(clone, GATE, (clone / sm.SUSPENSION_FILE).read_text())
    assert st["status"] == "unknown"
    assert "git fetch origin" in st["detail"]
