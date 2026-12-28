"""A gate must not report a pass on input it never read (#2747).

Drives the real bash_check.sh, portability_check.sh and secret_scan.sh in
scratch git repos.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.oversight.test_scan_gates_empty_args import (
    _DETECT_SECRETS,
    _GATES,
    _REPO,
    _SECRET,
    _VENV_BIN,
    _run,
)

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash unavailable")

needs_detect_secrets = pytest.mark.skipif(
    not _DETECT_SECRETS, reason="detect-secrets not installed"
)
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can read every file")

_BASH_CHECK = _GATES / "bash_check.sh"
_PORTABILITY = _GATES / "portability_check.sh"

# Built at run time so that our own scan does not flag this file.
_KEY = "AKIA" + "Z7QF3MXN5RTPLK2W"
_SECRET_LINE = f'k = "{_KEY}"\n'
_FOUND = "GATE FAIL: potential secrets detected"
_UNREAD = "GATE FAIL: the secret scan could not be read"
_STAMP = "scripts/framework/validation-stamps/a.stamp"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    (root / "ok.py").write_text("x = 1\n")
    _git(root, "add", "ok.py")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _out(res: subprocess.CompletedProcess) -> str:
    return res.stdout + res.stderr


# ── bash_check.sh ────────────────────────────────────────────────────────────


def _bash_check(root: Path, *lines: str) -> subprocess.CompletedProcess:
    (root / "a.sh").write_text("\n".join(("#!/usr/bin/env bash", *lines)) + "\n")
    return _run(_BASH_CHECK, root, "a.sh")


# Where a closing marker follows, it is there so that a false heredoc start
# would close normally and hide the line between.
@pytest.mark.parametrize(
    "lines",
    [
        ['echo hi  # a 5" pipe', "mapfile -t a < f"],
        ["tr -d '\"' < f", "mapfile -t a < f"],
        ["x=$((1 << SHIFT))", "mapfile -t a < f", "SHIFT"],
        ["((x=(1+2)<<SHIFT))", "mapfile -t a < f", "SHIFT"],
        ["read x <<<foo", "mapfile -t a < f", "foo"],
        ["echo hi  # see <<EOF", "mapfile -t a < f", "EOF"],
        ["# see <<EOF", "mapfile -t a < f", "EOF"],
        ['msg="see <<EOF', '"', "mapfile -t a < f"],
        ['msg="see <<EOF', '"', "mapfile -t a < f", "cat <<EOF", "t", "EOF"],
        ['echo "a <<done"', "mapfile -t a < f", "done"],
        ['echo "a << b"', "mapfile -t a < f", "b"],
        ["x=`readarray`"],
        ["bash -c 'cat f | mapfile'"],
        ["cat <<EOF", "text", "EOF", "mapfile -t a < f"],
        ["cat <<-'EOF'", "text", "\tEOF", "mapfile -t a < f"],
        ["mapfile;"],
        ["mapfile<f"],
        ["x=$(readarray)"],
    ],
)
def test_bash_check_reads_the_line(repo, lines):
    res = _bash_check(repo, *lines)

    number = 2 + next(i for i, line in enumerate(lines) if "mapfile" in line or "readarray" in line)
    assert res.returncode == 1, _out(res)
    assert f"a.sh:{number}: " in res.stdout


@pytest.mark.parametrize(
    "lines",
    [
        ["cat <<EOF", "mapfile -t a", "EOF"],
        ["cat << 'EOF'", "mapfile -t a", "EOF"],
        ["cat <<\\EOF", "mapfile -t a", "EOF"],
        ["echo 'banned: mapfile/readarray, mapfile.'"],
        ["echo 'banned: \\${x^^} and \\${x,,}'"],
        ["echo 'banned: \\\\\\${x^^}'"],
        ['grep -c " #" <<EOF', "mapfile -t a", "EOF"],
        ['x="$(cat <<EOF', "mapfile -t a", "EOF", ')"'],
        ["cat <<'END-OF.x'", "mapfile -t a", "END-OF.x"],
    ],
)
def test_bash_check_does_not_flag_text(repo, lines):
    res = _bash_check(repo, *lines)

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


@not_root
def test_bash_check_names_a_file_it_cannot_read(repo):
    (repo / "a.sh").write_text("#!/usr/bin/env bash\n")
    (repo / "a.sh").chmod(0)

    res = _run(_BASH_CHECK, repo, "a.sh")

    assert res.returncode == 1, _out(res)
    assert "a.sh: cannot read this file" in res.stdout


def test_bash_check_skips_a_directory_named_like_a_script(repo):
    (repo / "d.sh").mkdir()

    res = _run(_BASH_CHECK, repo, "d.sh")

    assert res.returncode == 0, _out(res)


# ── portability_check.sh ─────────────────────────────────────────────────────


@not_root
def test_portability_check_names_a_file_it_cannot_read(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "a.py").chmod(0)

    res = _run(_PORTABILITY, repo, "a.py")

    assert res.returncode == 1, _out(res)
    assert "a.py: cannot read this file" in res.stdout
    assert "GATE PASS" not in res.stdout


def test_portability_check_skips_a_directory(repo):
    (repo / "d.py").mkdir()

    res = _run(_PORTABILITY, repo, "d.py", "ok.py")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


# ── secret_scan.sh: link targets ─────────────────────────────────────────────


def _links(root: Path, kind: str, secret: bool) -> str:
    """Make one link of `kind` whose target text holds the key if `secret`."""
    name = _KEY if secret else "plain"
    if kind == "file":
        (root / name).write_text("x\n")
        target = name
    elif kind == "dir":
        (root / name).mkdir()
        (root / name / "f").write_text("x\n")
        target = name
    else:
        target = f"no/{name}"
    (root / "lnk").symlink_to(target)
    return "lnk"


def _select(root: Path, mode: str, link: str) -> list[str]:
    _git(root, "add", "-A")
    if mode == "explicit":
        return [link]
    if mode == "diff":
        _git(root, "commit", "-q", "-m", "links")
        return ["--diff", "HEAD~1"]
    return [f"--{mode}"]


@needs_detect_secrets
@pytest.mark.parametrize("mode", ["explicit", "diff", "staged", "all"])
@pytest.mark.parametrize("kind", ["file", "dir", "broken"])
def test_a_secret_in_a_link_target_fails(repo, kind, mode):
    link = _links(repo, kind, secret=True)

    res = _run(_SECRET, repo, *_select(repo, mode, link))

    assert res.returncode == 1, _out(res)
    assert _FOUND in res.stdout
    assert f"link {'./' if mode == 'all' else ''}lnk" in res.stdout
    assert _KEY not in _out(res)


@needs_detect_secrets
@pytest.mark.parametrize("mode", ["explicit", "diff", "staged", "all"])
@pytest.mark.parametrize("kind", ["file", "dir", "broken"])
def test_a_clean_link_passes(repo, kind, mode):
    link = _links(repo, kind, secret=False)

    res = _run(_SECRET, repo, *_select(repo, mode, link))

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


@needs_detect_secrets
def test_a_broken_link_as_the_only_change_is_scanned(repo):
    link = _links(repo, "broken", secret=True)

    res = _run(_SECRET, repo, *_select(repo, "diff", link))

    assert "changeset = 0 file(s)" in res.stdout
    assert res.returncode == 1, _out(res)
    assert "target of link lnk" in res.stdout


@needs_detect_secrets
@pytest.mark.parametrize("first", [b"a\nb\rc", b"caf\xc3\xa9", b"\xff"])
def test_an_odd_first_target_does_not_hide_or_misname_the_next(repo, first):
    os.symlink(first, os.fsencode(repo / "a"))
    (repo / "b").symlink_to(f"no/{_KEY}")
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, "a", "b")

    assert res.returncode == 1, _out(res)
    assert "target of link b " in res.stdout
    assert _KEY not in _out(res)


@needs_detect_secrets
def test_all_leaves_out_links_under_node_modules(repo):
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "lnk").symlink_to(f"no/{_KEY}")

    res = _run(_SECRET, repo, "--all")

    assert res.returncode == 0, _out(res)


@pytest.mark.parametrize("gate", [_BASH_CHECK, _PORTABILITY])
def test_other_gates_still_report_a_broken_link_as_not_checked(repo, gate):
    (repo / "lnk.sh").symlink_to("nowhere")
    _git(repo, "add", "-A")

    res = _run(gate, repo, "lnk.sh")

    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED" in res.stdout
    assert "changeset = 0 file(s)" in res.stdout


# ── secret_scan.sh: directories ──────────────────────────────────────────────


@needs_detect_secrets
@pytest.mark.parametrize("name", ["caf\u00e9.py", 'q"k.py'])
def test_a_secret_file_beside_a_directory_fails(repo, name):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("x = 1\n")
    (repo / name).write_text(_SECRET_LINE)
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, name, "pkg")

    assert res.returncode == 1, _out(res)
    assert _FOUND in res.stdout


@needs_detect_secrets
def test_a_secret_file_beside_a_submodule_folder_fails(repo):
    sub = repo / "mod"
    sub.mkdir()
    _git(sub, "init", "-q")
    (sub / "f.py").write_text("x = 1\n")
    _git(sub, "add", "-A")
    _git(sub, "commit", "-q", "-m", "sub")
    (repo / 'q"\u00e9.py').write_text(_SECRET_LINE)
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, 'q"\u00e9.py', "mod")

    assert res.returncode == 1, _out(res)
    assert _FOUND in res.stdout


def _stub(tmp_path: Path, body: str) -> dict[str, str]:
    stub = tmp_path / "stub.sh"
    stub.write_text("#!/usr/bin/env bash\n" + body)
    stub.chmod(0o755)
    return {"HOS_DETECT_SECRETS_BIN": str(stub)}


def test_a_finding_is_still_reported_when_a_later_call_does_not_complete(repo, tmp_path):
    (repo / "lnk").symlink_to("nowhere")
    _git(repo, "add", "-A")
    env = _stub(
        tmp_path,
        'if [[ "$*" == *link-0.txt ]]; then\n'
        '  echo \'{"results": {"link-0.txt": [{"line_number": 1, "type": "T"}]}}\'\n'
        "else\n  exit 1\nfi\n",
    )

    res = _run(_SECRET, repo, "lnk", "ok.py", env_extra=env)

    assert res.returncode == 1, _out(res)
    assert "did not complete after retries" in res.stdout
    assert res.stdout.rstrip().splitlines()[-1].startswith(_FOUND)


# ── secret_scan.sh: unreadable and stamp-only input ──────────────────────────


@not_root
def test_an_unreadable_file_fails_and_is_named(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "a.py").chmod(0)

    res = _run(_SECRET, repo, "a.py")

    assert res.returncode == 1, _out(res)
    assert "cannot read a.py" in res.stdout
    assert _UNREAD in res.stdout
    assert _FOUND not in res.stdout
    assert "GATE PASS" not in res.stdout


@needs_detect_secrets
@not_root
def test_found_and_unreadable_are_both_reported(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "a.py").chmod(0)
    (repo / "b.py").write_text(_SECRET_LINE)

    res = _run(_SECRET, repo, "a.py", "b.py")

    assert res.returncode == 1, _out(res)
    assert _UNREAD in res.stdout
    assert _FOUND in res.stdout


def _stamp(repo: Path) -> None:
    (repo / _STAMP).parent.mkdir(parents=True)
    (repo / _STAMP).write_text("x\n")


def test_a_stamp_only_list_is_not_checked_and_not_a_pass(repo):
    _stamp(repo)

    res = _run(_SECRET, repo, _STAMP)

    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED — all 1 supplied file(s) are stamp-exempt" in res.stdout
    assert "GATE PASS" not in res.stdout


# ── secret_scan.sh: files that are not valid UTF-8 ───────────────────────────


# One Latin-1 byte, in a comment.
_LATIN1 = b"# caf\xe9\n"


@needs_detect_secrets
@pytest.mark.parametrize("name", ["a.py", ".env", "noext"])
def test_a_secret_in_a_latin_1_file_fails_under_its_own_name(repo, name):
    (repo / "d").mkdir()
    (repo / "d" / name).write_bytes(_LATIN1 + b"\r\n" + _SECRET_LINE.encode())

    res = _run(_SECRET, repo, f"d/{name}")

    assert res.returncode == 1, _out(res)
    assert f"  d/{name}:3 " in res.stdout
    assert _FOUND in res.stdout
    assert _KEY not in _out(res)


@needs_detect_secrets
def test_a_clean_latin_1_file_passes(repo):
    (repo / "a.py").write_bytes(_LATIN1)

    res = _run(_SECRET, repo, "a.py")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


def test_a_failed_encoding_check_fails_the_gate(repo, tmp_path):
    gate = _gate_copy(tmp_path, '[[ "$3" == *incrementaldecoder* ]] && exit 1\n')
    env = _stub(tmp_path, "echo '{\"results\": {}}'\n")

    res = _run(gate, repo, "ok.py", env_extra={**env, "HOME": str(tmp_path)})

    assert res.returncode == 1, _out(res)
    assert "cannot check which files are UTF-8 text" in res.stdout
    assert _UNREAD in res.stdout


# ── secret_scan.sh: the fallback grep (detect-secrets not installed) ─────────


def _gate_copy(tmp_path: Path, python_body: str) -> Path:
    """A copy of the secret gate whose venv python is a stand-in."""
    copy = tmp_path / "gatecopy" / "scripts" / "oversight"
    shutil.copytree(
        _REPO / "scripts" / "oversight",
        copy,
        ignore=shutil.ignore_patterns(".venv", "__pycache__"),
    )
    python = copy / ".venv" / "bin" / "python3"
    python.parent.mkdir(parents=True)
    # The venv smoke test imports packages this stand-in does not have.
    python.write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$3" == "import radon"* ]] && exit 0\n'
        f'{python_body}exec "{sys.executable}" "$@"\n'
    )
    python.chmod(0o755)
    return copy / "gates" / "secret_scan.sh"


@pytest.fixture
def fallback(tmp_path: Path):
    """Run a copy of the gate whose venv has no detect-secrets."""
    gate = _gate_copy(tmp_path, "")
    path = os.pathsep.join(
        d
        for d in os.environ["PATH"].split(os.pathsep)
        if not os.path.exists(os.path.join(d, "detect-secrets"))
    )
    env = {"PATH": path, "HOME": str(tmp_path), "HOS_DETECT_SECRETS_BIN": ""}

    def run(root: Path, *args: str, first_on_path: str = ""):
        extra = {**env}
        if first_on_path:
            extra["PATH"] = first_on_path + os.pathsep + path
        res = _run(gate, root, *args, env_extra=extra)
        assert "fallback secret grep" in res.stdout or "NOT CHECKED" in res.stdout, _out(res)
        return res

    return run


def test_fallback_grep_takes_no_path_as_an_option(repo, fallback, tmp_path):
    # The gate refuses a path that begins with "-", so only the arguments that
    # grep receives can show the "--".
    record = tmp_path / "grep.txt"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "grep").write_text(
        "#!/usr/bin/env bash\n"
        f'[[ "$2" == *liE ]] && printf \'%s %s\\n\' "$2" "$4" >> "{record}"\n'
        f'exec "{shutil.which("grep")}" "$@"\n'
    )
    (stubs / "grep").chmod(0o755)
    (repo / "lnk").symlink_to("ok.py")
    _git(repo, "add", "-A")

    res = fallback(repo, "ok.py", "lnk", first_on_path=str(stubs))

    assert res.returncode == 0, _out(res)
    assert set(record.read_text().splitlines()) == {"-raliE --", "-aliE --"}


def test_fallback_stamp_only_is_not_a_pass(repo, fallback):
    _stamp(repo)

    res = fallback(repo, _STAMP)

    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED" in res.stdout
    assert "GATE PASS" not in res.stdout


def test_fallback_scans_link_text_without_printing_it(repo, fallback):
    (repo / "lnk").symlink_to("no/AWS_SECRET-marker")
    _git(repo, "add", "-A")

    res = fallback(repo, "lnk")

    assert res.returncode == 1, _out(res)
    assert "in the target of link lnk" in res.stdout
    assert "marker" not in _out(res)
    assert _FOUND in res.stdout


@not_root
def test_fallback_grep_error_fails_the_gate(repo, fallback):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("x = 1\n")
    (repo / "pkg" / "a.py").chmod(0)

    res = fallback(repo, "pkg")

    assert res.returncode == 1, _out(res)
    assert _UNREAD in res.stdout
    assert _FOUND not in res.stdout
    assert "GATE PASS" not in res.stdout


def test_fallback_clean_file_passes(repo, fallback):
    res = fallback(repo, "ok.py")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


# ── Killing tests proposed by unit-test review ───────────────────────────────


@pytest.mark.parametrize(
    "lines",
    [
        ["true; mapfile"],
        ["mapfile|cat"],
        ["mapfile&"],
        ["mapfile>f"],
        ['msg="<<EOF', "mapfile -t a; cat <<EOF"],
    ],
)
def test_bash_check_reads_the_line_at_an_edge(repo, lines):
    res = _bash_check(repo, *lines)

    assert res.returncode == 1, _out(res)
    assert f"a.sh:{1 + len(lines)}: " in res.stdout


@pytest.mark.parametrize(
    "lines",
    [
        ["cat <<-'EOF'", "mapfile -t a", "\tEOF"],
        ['cat <<"EOF"', "mapfile -t a", "EOF"],
        ["cat <<EOF2", "mapfile -t a", "EOF2"],
        ["n=${#x}; cat <<EOF", "mapfile -t a", "EOF"],
        ["((n++)); cat <<EOF", "mapfile -t a", "EOF"],
        ["cat <<A", "mapfile -t a", "usage: cat <<B", "A"],
    ],
)
def test_bash_check_skips_the_heredoc_body(repo, lines):
    res = _bash_check(repo, *lines)

    assert res.returncode == 0, _out(res)


@pytest.mark.parametrize(
    "lines, number",
    [
        (['msg="<<EOF', "mapfile -t a", "cat <<EOF", "cat <<EOF"], 3),
        (['mapfile -t a; msg="<<EOF', "x"], 2),
    ],
)
def test_bash_check_reports_a_line_once(repo, lines, number):
    res = _bash_check(repo, *lines)

    assert res.stdout.count(f"a.sh:{number}: ") == 1, _out(res)


@not_root
def test_portability_check_keeps_every_finding(repo):
    (repo / "a.py").write_text('p = "' + "/home/" + 'somedev/x"\n')
    for name in ("b.py", "c.py"):
        (repo / name).write_text("x = 1\n")
        (repo / name).chmod(0)

    res = _run(_PORTABILITY, repo, "a.py", "b.py", "c.py")

    assert res.returncode == 1, _out(res)
    assert "or a file could not be read" in res.stdout
    for found in ("a.py:1:", "b.py: cannot read", "c.py: cannot read"):
        assert found in res.stdout


@needs_detect_secrets
def test_every_broken_link_is_scanned(repo):
    (repo / "a").symlink_to(f"no/{_KEY}")
    (repo / "b").symlink_to("nowhere")
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, "a", "b")

    assert "target of link a " in res.stdout, _out(res)


def test_a_staged_list_filtered_to_nothing_says_so(repo):
    (repo / "a.md").write_text("x\n")
    _git(repo, "add", "a.md")

    res = _run(_SECRET, repo, "--staged")

    assert "no scannable file(s) resolved" in res.stdout, _out(res)


@needs_detect_secrets
@not_root
def test_an_unreadable_file_does_not_hide_a_latin_1_finding(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "a.py").chmod(0)
    (repo / "b.py").write_bytes(_LATIN1 + _SECRET_LINE.encode())

    res = _run(_SECRET, repo, "a.py", "b.py")

    assert "  b.py:2 " in res.stdout, _out(res)
    assert _FOUND in res.stdout


def test_a_link_that_cannot_be_read_fails(repo, tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "readlink").write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$2" == lnk ]] && exit 1\n'
        f'exec "{shutil.which("readlink")}" "$@"\n'
    )
    (stubs / "readlink").chmod(0o755)
    (repo / "lnk").symlink_to("ok.py")
    _git(repo, "add", "-A")
    env = _stub(tmp_path, "echo '{\"results\": {}}'\n")
    env["PATH"] = str(stubs) + os.pathsep + os.environ["PATH"]

    res = _run(_SECRET, repo, "lnk", env_extra=env)

    assert res.returncode == 1, _out(res)
    assert "cannot read the link lnk" in res.stdout
    assert _UNREAD in res.stdout


def test_scan_output_that_cannot_be_parsed_fails(repo, tmp_path):
    res = _run(_SECRET, repo, "ok.py", env_extra=_stub(tmp_path, "echo not-json\n"))

    assert res.returncode == 1, _out(res)
    assert _UNREAD in res.stdout
    assert "GATE PASS" not in res.stdout


@needs_detect_secrets
def test_a_link_and_a_latin_1_file_are_both_scanned(repo):
    (repo / "lnk").symlink_to(f"no/{_KEY}")
    (repo / "a.py").write_bytes(_LATIN1 + _SECRET_LINE.encode())
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, "lnk", "a.py")

    assert "target of link lnk " in res.stdout, _out(res)
    assert "  a.py:2 " in res.stdout


@needs_detect_secrets
def test_two_latin_1_files_do_not_share_a_copy(repo):
    (repo / "a.py").write_bytes(_LATIN1 + _SECRET_LINE.encode())
    (repo / "b.py").write_bytes(_LATIN1)

    res = _run(_SECRET, repo, "a.py", "b.py")

    assert res.returncode == 1, _out(res)
    assert "  a.py:2 " in res.stdout


@needs_detect_secrets
def test_a_file_named_like_the_link_list_keeps_its_name(repo):
    (repo / "link-targets.txt").write_text(_SECRET_LINE)

    res = _run(_SECRET, repo, "link-targets.txt")

    assert res.returncode == 1, _out(res)
    assert "  link-targets.txt:1 " in res.stdout


@needs_detect_secrets
def test_a_file_ending_inside_a_character_is_still_scanned(repo):
    (repo / "a.py").write_bytes(_SECRET_LINE.encode() + b"# caf\xc3")

    res = _run(_SECRET, repo, "a.py")

    assert res.returncode == 1, _out(res)
    assert "  a.py:1 " in res.stdout


def test_fallback_prints_no_ok_for_what_it_did_not_check(repo, fallback):
    _stamp(repo)

    res = fallback(repo, _STAMP)

    assert "OK (fallback" not in res.stdout, _out(res)


@not_root
def test_fallback_prints_no_ok_after_a_grep_error(repo, fallback):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("x = 1\n")
    (repo / "pkg" / "a.py").chmod(0)

    res = fallback(repo, "pkg")

    assert "OK (fallback" not in res.stdout, _out(res)


def test_fallback_grep_error_on_link_text_fails(repo, fallback, tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "grep").write_text(
        "#!/usr/bin/env bash\n"
        '[[ "${@: -1}" == link-0.txt ]] && exit 2\n'
        f'exec "{shutil.which("grep")}" "$@"\n'
    )
    (stubs / "grep").chmod(0o755)
    (repo / "lnk").symlink_to("ok.py")
    _git(repo, "add", "-A")

    res = fallback(repo, "lnk", first_on_path=str(stubs))

    assert res.returncode == 1, _out(res)
    assert _UNREAD in res.stdout


def test_fallback_names_the_link_that_matched(repo, fallback):
    (repo / "a").symlink_to("ok.py")
    (repo / "b").symlink_to("no/AWS_SECRET-marker")
    _git(repo, "add", "-A")

    res = fallback(repo, "a", "b")

    assert "in the target of link b" in res.stdout, _out(res)
    assert "in the target of link a" not in res.stdout


# ── bash_check.sh: bash 3.2 ──────────────────────────────────────────────────


def test_bash_check_keeps_no_heredoc_inside_a_substitution():
    # bash 3.2 matches quotes through such a heredoc and may not close it.
    assert not re.search(r"\$\([^)\n]*<<", _BASH_CHECK.read_text())


def test_bash_check_reads_an_expansion_after_an_escaped_backslash(repo):
    res = _bash_check(repo, 'echo "C:\\\\${name^^}"')

    assert res.returncode == 1, _out(res)
    assert "case-upper" in res.stdout


# ── Links with no target, and the runner ─────────────────────────────────────


def test_an_untracked_broken_link_is_not_a_missing_path(repo):
    (repo / "lnk.sh").symlink_to("nowhere")

    res = _run(_BASH_CHECK, repo, "lnk.sh")

    assert res.returncode == 0, _out(res)
    assert "lnk.sh" in res.stderr and "link with no target" in res.stderr
    assert "NOT CHECKED" in res.stdout


@needs_detect_secrets
def test_run_gates_gives_broken_links_to_secret_scan(repo, tmp_path):
    copy = _gate_copy(tmp_path, "").parent
    for gate in copy.glob("*.sh"):
        if gate.name not in (
            "secret_scan.sh",
            "dependency_audit.sh",
            "check_suspension.sh",
        ):
            gate.unlink()
    (repo / "lnk").symlink_to(f"no/{_KEY}")
    env = {
        "HOS_DETECT_SECRETS_BIN": str(_VENV_BIN / "detect-secrets"),
        "HOME": str(tmp_path),
    }
    _git(repo, "add", "lnk")

    # The link as the only change, then beside another file.
    for only_change in (True, False):
        res = _run(copy.parent / "run_gates.sh", repo, "--staged", env_extra=env)

        assert res.returncode == 1, _out(res)
        assert "target of link lnk " in res.stdout
        assert "FAIL (exit 1): secret_scan" in res.stdout
        assert "PASS: dependency_audit" in res.stdout
        # Only a links-only change gives dependency_audit the empty token.
        assert ("dependency_audit: NOT CHECKED" in res.stdout) == only_change
        (repo / "ok.py").write_text("x = 2\n")
        _git(repo, "add", "ok.py")


# ── secret_scan.sh: one link cannot change how another is read ───────────────


@needs_detect_secrets
@pytest.mark.parametrize(
    "targets",
    [
        ["[s]", "k=v", f"#{_KEY}"],
        ["# pragma: allowlist nextline secret", _KEY],
    ],
)
def test_one_link_does_not_hide_another(repo, targets):
    names = [f"l{n}" for n in range(len(targets))]
    for name, target in zip(names, targets):
        (repo / name).symlink_to(target)
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, *names)

    assert res.returncode == 1, _out(res)
    assert f"target of link {names[-1]} " in res.stdout


@needs_detect_secrets
def test_what_a_link_points_to_is_not_read(repo):
    (repo / "s.py").write_text(_SECRET_LINE)
    (repo / "lnk").symlink_to("s.py")
    (repo / "locked").write_text("x\n")
    (repo / "locked").chmod(0)
    (repo / "l2").symlink_to("locked")
    _git(repo, "add", "lnk", "l2")

    res = _run(_SECRET, repo, "lnk", "l2")

    assert res.returncode == 0, _out(res)
    assert "GATE PASS" in res.stdout


# ── secret_scan.sh: what a PR can do to dodge the scan ───────────────────────


@needs_detect_secrets
def test_nul_bytes_and_utf_16_do_not_hide_a_secret(repo):
    files = {
        "nul.py": b"\x00\xff\n" + _SECRET_LINE.encode(),
        "bom.py": _SECRET_LINE.encode("utf-16"),
        "le.py": _SECRET_LINE.encode("utf-16-le"),
        "sfx.sv-g": _LATIN1 + _SECRET_LINE.encode(),
    }
    for name, data in files.items():
        (repo / name).write_bytes(data)
    # detect-secrets skips images by suffix, and the copy keeps the suffix.
    (repo / "x.png").write_bytes(b"\x89PNG\x00" + _SECRET_LINE.encode())

    res = _run(_SECRET, repo, *files, "x.png")

    assert res.returncode == 1, _out(res)
    for name in files:
        assert f"  {name}:" in res.stdout, name
    assert "x.png:" not in res.stdout


@needs_detect_secrets
def test_control_characters_in_a_name_are_not_printed(repo):
    odd = "a.x\n::stop"
    (repo / odd).write_bytes(_LATIN1 + _SECRET_LINE.encode())
    (repo / "b\nc.py").write_text(_SECRET_LINE)
    (repo / "l\nk").symlink_to(f"no/{_KEY}")
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, odd, "b\nc.py", "l\nk")

    assert "  a.x?::stop:2 " in res.stdout, _out(res)
    assert "  b?c.py:1 " in res.stdout
    assert "  target of link l?k " in res.stdout


@not_root
def test_an_unreadable_directory_argument_fails(repo):
    (repo / "pkg").mkdir()
    (repo / "pkg").chmod(0)
    try:
        res = _run(_SECRET, repo, "ok.py", "pkg")
    finally:
        (repo / "pkg").chmod(0o755)

    assert res.returncode == 1, _out(res)
    assert "cannot read pkg" in res.stdout


@needs_detect_secrets
def test_a_directory_argument_says_what_may_be_missed(repo):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("x = 1\n")

    res = _run(_SECRET, repo, "pkg")

    assert "names inside a directory may not be scanned" in res.stdout, _out(res)


@needs_detect_secrets
def test_a_relative_tool_path_works_for_stand_ins(repo):
    (repo / "lnk").symlink_to("nowhere")
    _git(repo, "add", "-A")
    (repo / "tool").symlink_to(_VENV_BIN / "detect-secrets")
    env = {"HOS_DETECT_SECRETS_BIN": "./tool"}

    res = _run(_SECRET, repo, "lnk", env_extra=env)

    assert res.returncode == 0, _out(res)


def test_fallback_reads_past_a_nul_byte(repo, fallback):
    (repo / "a.py").write_bytes(b"\x00\n# AWS_SECRET\x1b\n")

    res = fallback(repo, "a.py")

    assert res.returncode == 1, _out(res)
    assert "a.py matches AWS_SECRET" in res.stdout
    assert "# AWS_SECRET" not in res.stdout


# ── --all when a folder cannot be listed ─────────────────────────────────────


@not_root
def test_all_fails_when_a_folder_cannot_be_listed(repo):
    (repo / "locked").mkdir()
    (repo / "locked").chmod(0)
    try:
        for gate in (_BASH_CHECK, _PORTABILITY, _SECRET):
            res = _run(gate, repo, "--all")

            assert res.returncode == 1, (gate.name, _out(res))
            assert "could not list every file" in res.stdout
            assert "GATE PASS" not in res.stdout
    finally:
        (repo / "locked").chmod(0o755)


def test_all_fails_when_only_the_file_listing_fails(repo, tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "find").write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$*" == *"-type f"* ]] && exit 1\n'
        f'exec "{shutil.which("find")}" "$@"\n'
    )
    (stubs / "find").chmod(0o755)
    path = str(stubs) + os.pathsep + os.environ["PATH"]

    res = _run(_SECRET, repo, "--all", env_extra={"PATH": path})

    assert res.returncode == 1, _out(res)
    assert "could not list every file" in res.stdout


# ── Round 2 killing tests ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "lines",
    [
        ['echo "a \\" <<EOF"', "mapfile -t a < f", "EOF"],
        ['bash -c "cat f | mapfile"'],
        ['read x <<<"a <<EOF"', "mapfile -t a < f", "EOF"],
        ["read x <<<'a <<EOF'", "mapfile -t a < f", "EOF"],
    ],
)
def test_bash_check_reads_the_line_beside_quotes(repo, lines):
    res = _bash_check(repo, *lines)

    assert "a.sh:" in res.stdout, _out(res)
    assert res.returncode == 1


@pytest.mark.parametrize(
    "lines",
    [
        ["echo \\' ; cat <<EOF ; echo \\'", "mapfile -t a", "EOF"],
        ['echo "x"# <<EOF', "mapfile -t a", "EOF"],
        ["cat <<'EOF'", "mapfile -t a", "EOF"],
        ['cat <<"EOF"', "mapfile -t a", "EOF"],
    ],
)
def test_bash_check_skips_a_body_beside_quotes(repo, lines):
    res = _bash_check(repo, *lines)

    assert res.returncode == 0, _out(res)


def test_bash_check_reads_a_lower_expansion_after_an_escaped_backslash(repo):
    res = _bash_check(repo, 'echo "C:\\\\${name,,}"')

    assert "case-lower" in res.stdout, _out(res)


def test_all_fails_when_only_the_link_listing_fails(repo, tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "find").write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$*" == *"-type l"* ]] && exit 1\n'
        f'exec "{shutil.which("find")}" "$@"\n'
    )
    (stubs / "find").chmod(0o755)
    path = str(stubs) + os.pathsep + os.environ["PATH"]

    res = _run(_SECRET, repo, "--all", env_extra={"PATH": path})

    assert res.returncode == 1, _out(res)
    assert "could not list every file" in res.stdout


@not_root
def test_a_directory_that_cannot_be_entered_fails(repo):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "a.py").write_text("x = 1\n")
    (repo / "pkg").chmod(0o600)
    try:
        res = _run(_SECRET, repo, "pkg")
    finally:
        (repo / "pkg").chmod(0o755)

    assert res.returncode == 1, _out(res)
    assert "cannot read pkg" in res.stdout


def test_fallback_prints_no_control_character_in_a_link_name(repo, fallback):
    (repo / "l\nk").symlink_to("no/AWS_SECRET-marker")
    _git(repo, "add", "-A")

    res = fallback(repo, "l\nk")

    assert "in the target of link l?k" in res.stdout, _out(res)


def test_a_broken_link_is_counted_as_dropped_and_named_safely(repo):
    (repo / "l\nk.sh").symlink_to("nowhere")

    res = _run(_BASH_CHECK, repo, "l\nk.sh")

    assert "excluded: l?k.sh" in res.stderr, _out(res)
    assert "(1 path(s) not on disk)" in res.stdout


@needs_detect_secrets
def test_run_gates_keeps_the_files_beside_a_broken_link(repo, tmp_path):
    copy = _gate_copy(tmp_path, "").parent
    for gate in copy.glob("*.sh"):
        if gate.name not in ("secret_scan.sh", "check_suspension.sh"):
            gate.unlink()
    (repo / "lnk").symlink_to("nowhere")
    (repo / "s.py").write_text(_SECRET_LINE)
    _git(repo, "add", "-A")
    env = {
        "HOS_DETECT_SECRETS_BIN": str(_VENV_BIN / "detect-secrets"),
        "HOME": str(tmp_path),
    }

    res = _run(copy.parent / "run_gates.sh", repo, "--staged", env_extra=env)

    assert res.returncode == 1, _out(res)
    assert "  s.py:1 " in res.stdout


def test_run_gates_records_a_links_only_change_as_checked(repo, tmp_path):
    copy = _gate_copy(tmp_path, "").parent
    for gate in copy.glob("*.sh"):
        if gate.name not in ("secret_scan.sh", "check_suspension.sh"):
            gate.unlink()
    (repo / "lnk").symlink_to("nowhere")
    _git(repo, "add", "lnk")
    env = _stub(tmp_path, "echo '{\"results\": {}}'\n")
    env["HOME"] = str(tmp_path)

    _run(copy.parent / "run_gates.sh", repo, "--staged", env_extra=env)

    record = repo / ".claudetmp/oversight/validators/gate-results.json"
    assert '"outcome":"checked"' in record.read_text().replace(" ", "")


@not_root
def test_all_does_not_enter_a_folder_it_leaves_out(repo):
    # secret_scan lists the files under node_modules, so it has only .venv here.
    cases = {
        ".venv/locked": (_BASH_CHECK, _PORTABILITY, _SECRET),
        "node_modules/locked": (_BASH_CHECK, _PORTABILITY),
    }
    for folder, gates in cases.items():
        locked = repo / folder
        locked.mkdir(parents=True)
        locked.chmod(0)
        try:
            for gate in gates:
                res = _run(gate, repo, "--all")

                assert res.returncode == 0, (gate.name, folder, _out(res))
        finally:
            locked.chmod(0o755)
        locked.rmdir()


def test_a_folder_that_ls_cannot_list_is_not_taken_as_empty(repo, tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "ls").write_text("#!/usr/bin/env bash\nexit 2\n")
    (stubs / "ls").chmod(0o755)
    (repo / "pkg").mkdir()
    path = str(stubs) + os.pathsep + os.environ["PATH"]

    res = _run(_SECRET, repo, "ok.py", "pkg", env_extra={"PATH": path})

    assert res.returncode == 1, _out(res)
    assert "cannot read pkg" in res.stdout


@needs_detect_secrets
@pytest.mark.parametrize(
    "targets",
    [
        [f"a: b: {_KEY} # pragma: allowlist secret"],
        [f"{_KEY} # pragma: allowlist secret", "["],
    ],
)
def test_an_allowlist_comment_in_a_link_target_is_ignored(repo, targets):
    names = [f"l{n}" for n in range(len(targets))]
    for name, target in zip(names, targets):
        (repo / name).symlink_to(target)
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, *names)

    assert res.returncode == 1, _out(res)
    assert "target of link l0 " in res.stdout


@needs_detect_secrets
def test_all_reads_a_file_with_a_newline_in_its_name(repo):
    (repo / "a\nb.py").write_text(_SECRET_LINE + 'p = "' + "/home/" + 'somedev/x"\n')
    (repo / "a\nb.sh").write_text("#!/usr/bin/env bash\nmapfile a\n")
    for gate in (_BASH_CHECK, _PORTABILITY, _SECRET):
        res = _run(gate, repo, "--all")

        assert res.returncode == 1, (gate.name, _out(res))


def test_a_listed_path_that_is_no_file_is_unread(repo, tmp_path):
    os.mkfifo(repo / "pipe.py")

    res = _run(_SECRET, repo, "pipe.py", env_extra=_stub(tmp_path, "exit 0\n"))

    assert res.returncode == 1, _out(res)
    assert "cannot read pipe.py" in res.stdout


def test_fallback_does_not_print_the_matching_line(repo, fallback):
    value = "hunter2" * 2
    (repo / "a.py").write_text(f'password = "{value}"\n')

    res = fallback(repo, "a.py")

    assert res.returncode == 1, _out(res)
    assert "POTENTIAL SECRET: a.py matches password" in res.stdout
    assert "hunter2" not in _out(res)


# ── Round 4 killing tests ────────────────────────────────────────────────────


@needs_detect_secrets
def test_all_reports_findings_in_a_file_with_a_newline_in_its_name(repo):
    (repo / "a\nb.py").write_text(_SECRET_LINE + 'p = "' + "/home/" + 'somedev/x"\n')

    port = _run(_PORTABILITY, repo, "--all")
    secret = _run(_SECRET, repo, "--all")

    assert "somedev" in port.stdout and "cannot read" not in port.stdout, _out(port)
    assert _FOUND in secret.stdout and _UNREAD not in secret.stdout, _out(secret)


def test_fallback_prints_no_control_character_in_a_file_name(repo, fallback):
    (repo / "a\nb.py").write_text("# AWS_SECRET\n")

    res = fallback(repo, "a\nb.py")

    assert "POTENTIAL SECRET: a?b.py matches" in res.stdout, _out(res)


def test_bash_check_is_not_misled_by_a_string_that_ends_in_two_less_thans(repo):
    res = _bash_check(repo, 'echo "<<" "a <<EOF"', "mapfile -t a", "EOF")

    assert res.returncode == 1, _out(res)


@needs_detect_secrets
@pytest.mark.parametrize(
    "target",
    [f"x=y[{_KEY}]", "u=get(ghp_" + "a1B2c3D4e5F6" * 3 + ")"],
)
def test_a_second_link_does_not_mask_a_target(repo, target):
    (repo / "a").symlink_to(target)
    (repo / "b").symlink_to("plain")
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, "a", "b")

    assert res.returncode == 1, _out(res)
    assert "target of link a " in res.stdout
    assert "target of link b " not in res.stdout


def test_link_targets_are_scanned_one_file_each_and_not_verified(repo, tmp_path):
    record = tmp_path / "argv.txt"
    env = _stub(tmp_path, f'echo "$*" >> "{record}"\necho \'{{"results": {{}}}}\'\n')
    (repo / "a").symlink_to("plain")
    (repo / "b").symlink_to("../other/dir")
    _git(repo, "add", "-A")

    res = _run(_SECRET, repo, "a", "b", env_extra=env)

    assert res.returncode == 0, _out(res)
    (argv,) = record.read_text().splitlines()
    assert "--no-verify" in argv.split()
    # One file per link already covers this filter; the flag is a second guard.
    assert "detect_secrets.filters.heuristic.is_indirect_reference" in argv.split()
    assert argv.split()[-2:] == ["link-0.txt", "link-1.txt"]


@pytest.mark.parametrize(
    "lines",
    [
        ["true;# <<EOF", "mapfile -t a", "EOF"],
        ["(# <<EOF", "mapfile -t a", "EOF", ")"],
        ["x=$(( (1 + (2 + 3)) << SHIFT ))", "mapfile -t a", "SHIFT"],
    ],
)
def test_bash_check_is_not_misled_by_a_comment_or_a_shift(repo, lines):
    res = _bash_check(repo, *lines)

    assert res.returncode == 1, _out(res)


def test_bash_check_fails_when_the_scanner_does(repo, tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "python3").write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$2" == *bash_check_scan.py ]] && exit 3\n'
        f'exec "{sys.executable}" "$@"\n'
    )
    (stubs / "python3").chmod(0o755)
    (repo / "a.sh").write_text("#!/usr/bin/env bash\n")
    path = str(stubs) + os.pathsep + os.environ["PATH"]

    res = _run(_BASH_CHECK, repo, "a.sh", env_extra={"PATH": path})

    assert res.returncode == 1, _out(res)
    assert "GATE FAIL: bash_check_scan.py exited 3 on a.sh" in res.stdout


def test_a_name_with_a_newline_stays_on_one_line(repo):
    (repo / "a\nb.sh").write_text("#!/bin/sh\nmapfile a\n")
    (repo / "c\nd.py").write_text('p = "' + "/home/" + 'somedev/x"\n')

    shell = _run(_BASH_CHECK, repo, "a\nb.sh")
    port = _run(_PORTABILITY, repo, "c\nd.py")

    assert "  a?b.sh: non-bash shebang" in shell.stdout, _out(shell)
    assert "  a?b.sh:2: " in shell.stdout
    assert "c?d.py:1:" in port.stdout, _out(port)


# ── --staged: the gates read the working copy ────────────────────────────────

_DIFFERS = "the working copy differs from the staged version of: "


@pytest.fixture(scope="module")
def staged_gates(tmp_path_factory):
    """One copy of the gates, with secret_scan the only gate run_gates runs."""
    copy = _gate_copy(tmp_path_factory.mktemp("staged"), "").parent
    for gate in copy.glob("*.sh"):
        if gate.name not in ("secret_scan.sh", "check_suspension.sh"):
            gate.unlink()
    return {
        "secret_scan": copy / "secret_scan.sh",
        "run_gates": copy.parent / "run_gates.sh",
    }


@pytest.fixture(params=["secret_scan", "run_gates"])
def staged(request, staged_gates, tmp_path):
    """Run one of the two gates with --staged."""

    def run(root: Path, **env: str) -> subprocess.CompletedProcess:
        env = {"HOME": str(tmp_path), **env}
        if _DETECT_SECRETS and (_VENV_BIN / "detect-secrets").exists():
            env["HOS_DETECT_SECRETS_BIN"] = str(_VENV_BIN / "detect-secrets")
        return _run(staged_gates[request.param], root, "--staged", env_extra=env)

    return run


def test_staged_files_cleaned_after_staging_fail(repo, staged):
    (repo / "lnk").symlink_to(f"no/{_KEY}")
    (repo / "a.py").write_text(_SECRET_LINE)
    _git(repo, "add", "lnk", "a.py")
    (repo / "lnk").unlink()
    (repo / "lnk").symlink_to("ok.py")
    (repo / "a.py").write_text("x = 1\n")

    res = staged(repo)

    assert res.returncode == 3, _out(res)
    assert _DIFFERS + "a.py, lnk " in res.stderr
    assert _KEY not in _out(res)
    assert "GATE PASS" not in res.stdout


def test_a_staged_file_deleted_from_the_working_copy_fails(repo, staged):
    (repo / "g\no.py").write_text(_SECRET_LINE)
    _git(repo, "add", "-A")
    (repo / "g\no.py").unlink()

    alone = staged(repo)
    # An untracked-but-intended copy must not pair with it as a rename.
    (repo / "copy.py").write_text(_SECRET_LINE)
    _git(repo, "add", "-N", "copy.py")
    beside_a_copy = staged(repo)

    for res in (alone, beside_a_copy):
        assert res.returncode == 3, _out(res)
        assert _DIFFERS + "g?o.py " in res.stderr


@needs_detect_secrets
def test_a_staged_file_with_no_later_change_passes(repo, staged):
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")

    alone = staged(repo)
    (repo / "ok.py").write_text(_SECRET_LINE)
    beside_an_unstaged_change = staged(repo)

    for res in (alone, beside_an_unstaged_change):
        assert res.returncode == 0, _out(res)


def test_a_staged_deletion_alone_is_still_not_checked(repo, staged):
    _git(repo, "rm", "-q", "ok.py")
    (repo / "untracked.py").write_text(_SECRET_LINE)

    res = staged(repo)

    assert res.returncode == 0, _out(res)
    assert "NOT CHECKED" in res.stdout
    assert _DIFFERS not in res.stderr


def _git_stub(tmp_path: Path, body: str) -> str:
    """A PATH whose git runs `body` for the working-copy comparison."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "git").write_text(
        "#!/usr/bin/env bash\n"
        f'if [[ "$*" == *"--ignore-submodules=dirty"* ]]; then {body}; fi\n'
        f'exec "{shutil.which("git")}" "$@"\n'
    )
    (stubs / "git").chmod(0o755)
    return str(stubs) + os.pathsep + os.environ["PATH"]


def test_a_failed_staged_comparison_fails(repo, staged, tmp_path):
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    path = _git_stub(tmp_path, "echo boom >&2; exit 128")

    res = staged(repo, PATH=path)

    assert res.returncode == 3, _out(res)
    assert "cannot compare the staged files with the working copy: boom" in res.stderr


def test_the_staged_comparison_turns_renames_off(repo, staged, tmp_path):
    # Limited to the staged paths, git has no second path to pair a deletion
    # with, so no scratch repo shows the flag. Pin the call itself.
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    record = tmp_path / "argv"
    path = _git_stub(tmp_path, f'echo "$*" >> "{record}"')

    staged(repo, PATH=path)

    assert "--no-renames" in record.read_text().split()


@needs_detect_secrets
def test_staged_compares_only_the_staged_paths_taken_literally(repo, staged):
    for name in ("a.py", "gone.py"):
        (repo / name).write_text("x = 1\n")
    _git(repo, "add", "a.py", "gone.py")
    _git(repo, "commit", "-qm", "two")
    (repo / "a.py").write_text("x = 2\n")

    # No candidates at all: the unstaged change must not be compared.
    _git(repo, "rm", "-q", "gone.py")
    deletion_only = staged(repo)
    # "[a].py" as a glob would also match the unstaged a.py.
    (repo / "[a].py").write_text("x = 1\n")
    _git(repo, "--literal-pathspecs", "add", "[a].py")
    bracketed = staged(repo)

    for res in (deletion_only, bracketed):
        assert res.returncode == 0, _out(res)


def test_diff_mode_does_not_compare_the_working_copy(repo, staged_gates, tmp_path):
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-qm", "a")
    (repo / "a.py").write_text("x = 2\n")

    res = _run(
        staged_gates["secret_scan"],
        repo,
        "--diff",
        "HEAD~1",
        env_extra={"HOME": str(tmp_path)},
    )

    assert res.returncode != 3, _out(res)
    assert _DIFFERS not in res.stderr


@needs_detect_secrets
def test_a_staged_file_only_touched_passes_with_index_refresh_off(repo, staged):
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "config", "diff.autoRefreshIndex", "false")
    os.utime(repo / "a.py", (1_000_000, 1_000_000))

    res = staged(repo)

    assert res.returncode == 0, _out(res)
