"""Untracked-code check for the trusted-checkout test (#2429 S3, CWE-427, CWE-59).

The overseer OSR phase launches plain python subprocesses (script directory on sys.path) while
holding a token. This module is the ONE implementation of "does the clone hold anything that
python could import and that git does not track". Two callers share it:

  * bin/hos-cron's _osr_phase, through the isolated runner:
        "${_HOS_PYMOD[@]}" scripts.automation.lib.untracked_code <repo_root>
  * overseer_second_review._trusted_checkout, as a library call.

Refused (the clone is untrusted):
  * an untracked file with a code suffix (.py .pyc .pyo .so .pyd .pyz .pth);
  * ANY untracked symlink (the target may be outside the clone, or in a dot-directory);
  * a nested git repository or worktree (a `.git` entry) below the root: git does not list the
    contents of such a directory, so it would hide a package from `ls-files`.

Not refused: ordinary untracked data (audit/log/**/*.json, signoffs/**/*.md). Directories whose
name starts with "." and `__pycache__` directories are not descended into: nothing in them is
importable by name, and the OSR phase redirects bytecode with PYTHONPYCACHEPREFIX. A symlink that
points INTO such a directory is still an untracked symlink and is refused.

Not `--exclude-standard`: a gitignored plant is still a plant. Standard library only: this runs
under the runner's audit hook. Anything unreadable fails closed: a failed or noisy git read (git
skips a directory it cannot open and still exits 0), an entry that cannot be statted, a directory
that cannot be scanned, and a tree larger than MAX_ENTRIES.

Exit status of the CLI: 0 trusted (prints `ok`), 1 anything else (prints
`<reason> n=<count> first=<sanitized paths>` on one line).
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from typing import Callable, NamedTuple, Optional, Sequence

CODE_SUFFIXES = (".py", ".pyc", ".pyo", ".so", ".pyd", ".pyz", ".pth")
# The git arguments after `git -C <root>`. `core.fsmonitor=false`: .git/config is writable from the
# sandbox and ls-files would otherwise run the configured hook.
GIT_ARGS = (
    "-c",
    "core.fsmonitor=false",
    "ls-files",
    "-z",
    "--others",
    "--directory",
    "--no-empty-directory",
)
GIT_TIMEOUT = 60
MAX_ENTRIES = 200_000
_MAX_OFFENDERS = 20
_SAMPLE_PATHS = 3
_SAMPLE_CHARS = 100

OK = "ok"
UNTRACKED_CODE = "untracked-code"
UNTRACKED_SYMLINK = "untracked-symlink"
NESTED_REPO = "nested-repo"
WALK_LIMIT = "walk-limit"
UNREADABLE = "unreadable"

GitRead = Callable[[Sequence[str]], "tuple[int, str, str]"]  # rc, stdout, stderr


class Verdict(NamedTuple):
    reason: str
    found: int
    sample: str

    @property
    def trusted(self) -> bool:
        return self.reason == OK

    def render(self) -> str:
        if self.trusted:
            return OK
        return f"{self.reason} n={self.found} first={self.sample or '-'}"


def sanitize(path: str) -> str:
    """ASCII letters, digits and ._/+@-: nothing that can forge a log line or a key=value field."""
    clean = "".join(c if c.isascii() and (c.isalnum() or c in "._/+@-") else "?" for c in path)
    return clean[:_SAMPLE_CHARS]


def _git(root: str, args: Sequence[str]) -> "tuple[int, str, str]":
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["LC_ALL"] = "C"
    try:
        proc = subprocess.run(
            ["git", "-C", root, *args],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 1, "", ""
    return proc.returncode, os.fsdecode(proc.stdout), os.fsdecode(proc.stderr)


def _skipped_dir(name: str) -> bool:
    return name.startswith(".") or name == "__pycache__"


class _Scan:
    def __init__(self) -> None:
        self.offenders: "list[tuple[str, str]]" = []
        self.seen = 0
        self.limit_hit = False

    def offend(self, reason: str, rel: str) -> None:
        self.offenders.append((reason, rel))

    @property
    def full(self) -> bool:
        return self.limit_hit or len(self.offenders) >= _MAX_OFFENDERS

    def count(self) -> None:
        if len(self.offenders) >= _MAX_OFFENDERS:
            return  # a full offender list is the verdict; never re-label it as walk-limit
        self.seen += 1
        if self.seen > MAX_ENTRIES:
            self.limit_hit = True


def _walk(scan: _Scan, top: str, top_rel: str) -> None:
    """Bounded walk below one untracked directory. Never follows a symlink."""
    stack = [(top, top_rel)]
    while stack and not scan.full:
        directory, rel = stack.pop()
        try:
            os.lstat(os.path.join(directory, ".git"))
        except FileNotFoundError:
            pass
        except OSError:
            scan.offend(UNREADABLE, rel)
            continue
        else:
            scan.offend(NESTED_REPO, rel)
            continue
        try:
            it = os.scandir(directory)
        except OSError:
            scan.offend(UNREADABLE, rel)
            continue
        with it:
            _walk_children(scan, it, stack, rel)
            if scan.full:
                return


def _walk_children(scan: _Scan, it, stack: list, rel: str) -> None:
    while not scan.full:
        try:
            child = next(it, None)
        except OSError:
            scan.offend(UNREADABLE, rel)
            return
        if child is None:
            return
        scan.count()
        if scan.full:
            return
        child_rel = f"{rel}/{child.name}"
        try:
            is_link = child.is_symlink()
            is_dir = child.is_dir(follow_symlinks=False)
        except OSError:
            scan.offend(UNREADABLE, child_rel)
            continue
        if is_link:
            scan.offend(UNTRACKED_SYMLINK, child_rel)
        elif is_dir:
            if not _skipped_dir(child.name):
                stack.append((child.path, child_rel))
        elif child.name.endswith(CODE_SUFFIXES):
            scan.offend(UNTRACKED_CODE, child_rel)


def check(root: "os.PathLike[str] | str", git: Optional[GitRead] = None) -> Verdict:
    """Verdict on the untracked content of the clone at `root`. `git` is a test seam."""
    root_s = os.fspath(root)
    rc, out, err = (git or (lambda args: _git(root_s, args)))(GIT_ARGS)
    if rc != 0:
        return Verdict(UNREADABLE, 0, "")
    if err.strip():
        # git skips a directory it cannot open ("could not open directory ...") and still exits 0,
        # but a directory that is searchable and not readable can still hold an importable package.
        return Verdict(UNREADABLE, 1, sanitize(err.strip().splitlines()[0]))
    scan = _Scan()
    for entry in out.split("\0"):
        if not entry or scan.full:
            continue
        is_dir_entry = entry.endswith("/")
        rel = entry.rstrip("/")
        parts = rel.split("/")
        if any(_skipped_dir(p) for p in (parts if is_dir_entry else parts[:-1])):
            continue
        full = os.path.join(root_s, rel)
        try:
            mode = os.lstat(full).st_mode
        except OSError:
            scan.offend(UNREADABLE, rel)
            continue
        if stat.S_ISLNK(mode):
            scan.offend(UNTRACKED_SYMLINK, rel)
        elif stat.S_ISDIR(mode):
            _walk(scan, full, rel)
        elif rel.endswith(CODE_SUFFIXES):
            scan.offend(UNTRACKED_CODE, rel)
    if scan.limit_hit:
        return Verdict(WALK_LIMIT, scan.seen, "")
    if scan.offenders:
        sample = ",".join(sanitize(rel) for _, rel in scan.offenders[:_SAMPLE_PATHS])
        return Verdict(scan.offenders[0][0], len(scan.offenders), sample)
    return Verdict(OK, 0, "")


def main(argv: Sequence[str]) -> int:
    if len(argv) != 1:
        sys.stdout.write(f"{UNREADABLE} n=0 first=usage\n")
        return 1
    verdict = check(argv[0])
    sys.stdout.write(verdict.render() + "\n")
    return 0 if verdict.trusted else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
