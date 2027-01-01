#!/usr/bin/env python3
"""changeset_logic.py — the Python half of lib/changeset.sh.

`classify` is the missing-path classifier (#1759, Ruling I / TD-D15).
`staged-differs`, `unreachable` and `diff-argument` stop a gate that reads the
working copy when that is not what the selector names (#2747,
docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md, section 2.4).

`scripts/oversight/lib/changeset.sh` resolves a caller's selector (--diff,
--step, --staged, or explicit paths) to a candidate file list, then filters it
to paths that still exist on disk. This module answers *why* a candidate that
did NOT survive that filter is missing, so the shell can tell a legitimate
deletion from a typo instead of inferring it from the file count (INV-SELECTOR
forbids that inference — see the design's §3 TD-D14).

Four states:
  deleted      git tracks, or has tracked, this path.                -> drop
  fabricated   git has never heard of this path (explicit mode only). -> fatal
  shallow      history is truncated; cannot rule.                     -> degraded drop
  undecidable  git could not be asked, or a ref-mode candidate raced
               away between the diff and the existence check.         -> degraded drop

Resolution tiers, each tried only when the previous cannot answer:

  1. Ref tree lookup (a ref is known: --diff/--step/--staged) — ONE batched
     `git cat-file --batch-check` call, depth-independent (correct even in a
     shallow clone). A path not in the ref's tree is `undecidable`, not
     `fabricated`: a diff/step/staged candidate came from git's own diff, so a
     vanished one is a racing working tree, never a typo (only a human or a
     script can mistype a path; `git diff` cannot). `fabricated` exists solely
     for `explicit` mode, tiers 2-4 below.
  2. Index (git ls-files, one batched call) — catches a staged-then-removed
     addition (`git add f && rm f`) that history alone would misclassify.
  3. History (git log --name-only, one batched call) — the ever-tracked
     subset of the remaining candidates.
  4. Depth check (git_depth.is_shallow_repository, cached, at most once) —
     for paths still unresolved after tier 3: shallow=true -> `shallow`;
     unknown -> `undecidable`; a complete clone that never tracked the path
     -> `fabricated`.

See docs/v0.7.0/TECHNICAL-DESIGN-1759-run-gates-diff-parsing.md §3 TD-D15 and
§13 Detail 2 (the batching/cost argument) and Detail 3 (the index-tier case).

CLI:
  printf 'a.py\\nb.py\\n' | changeset_logic.py classify [--ref REF]

  Reads missing paths on stdin, one per line. Prints '<state>\\t<path>' per
  path, in input order, to stdout. Exit 0 = classified, none fabricated.
  Exit 1 = at least one fabricated. Exit 2 = the module itself could not run
  (the shell then treats every path as undecidable — degraded, never fatal:
  a broken classifier must not become a new way to fail a green PR).

The other three are run as `python3 -I`. Unlike `classify`, a failure of
theirs stops the gate.

  changeset_logic.py staged-differs
  changeset_logic.py unreachable [--index] [--no-follow]   # paths on stdin
  changeset_logic.py diff-argument -- <arg>

  `staged-differs` prints the staged paths whose working copy a gate would read
  differently. `unreachable` prints the paths whose lookup is uncertain (no
  search permission, a link loop above them); with --index also every tracked
  path. Both read and print NUL-terminated names. Exit 0 = none, 1 = some,
  2 = could not run. `diff-argument` exits 0 if <arg> names one comparison,
  else 2 with the reason on stderr.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import importlib.util
import os
import stat
import subprocess
import sys
from pathlib import Path


def _load(name: str, *parts: str):
    """Load a sibling module by file path.

    This module runs as a plain script, so a package import is not reliable
    here. Loaded only by the commands that need it.
    """
    path = Path(__file__).resolve().parent.joinpath(*parts)
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_input():
    """The secret scan's collector: its git calls and strict patterns."""
    return _load("hos_secret_scan_input", "gates", "secret_scan_input.py")


_GIT_TIMEOUT = 30


def _git(*args: str, input_text: str | None = None) -> subprocess.CompletedProcess | None:
    """Run a git command; None when it could not be run at all."""
    try:
        return subprocess.run(
            ["git", *args],
            input=input_text.encode("utf-8") if input_text is not None else None,
            capture_output=True,
            timeout=_GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _classify_via_ref(paths: list[str], ref: str) -> dict[str, str]:
    """Tier 1 only — one batched `git cat-file --batch-check` call.

    A path present in the ref's tree was deleted since; one absent from the
    ref's tree is a race (the candidate list came from git's own diff), not a
    typo — see the module docstring.
    """
    tokens = [f"{ref}:{p}" for p in paths]
    completed = _git("cat-file", "--batch-check", input_text="\n".join(tokens) + "\n")
    if completed is None or completed.returncode != 0:
        return {p: "undecidable" for p in paths}

    lines = completed.stdout.decode("utf-8", "replace").splitlines()
    states: dict[str, str] = {}
    for path, token, line in zip(paths, tokens, lines):
        states[path] = "undecidable" if line == f"{token} missing" else "deleted"
    # Defensive: git printed fewer lines than tokens (should not happen).
    for path in paths:
        states.setdefault(path, "undecidable")
    return states


def _classify_via_history(paths: list[str]) -> dict[str, str]:
    """Tiers 2-4 — explicit mode only (no ref known)."""
    states: dict[str, str] = {}
    remaining = list(paths)

    # Tier 2 — index (one batched call).
    completed = _git("ls-files", "--", *remaining)
    if completed is not None and completed.returncode == 0:
        tracked = set(completed.stdout.decode("utf-8", "replace").splitlines())
        for path in remaining:
            if path in tracked:
                states[path] = "deleted"
        remaining = [p for p in remaining if p not in states]

    if not remaining:
        return states

    # Tier 3 — history (one batched call).
    completed = _git("log", "--format=", "--name-only", "--", *remaining)
    if completed is not None and completed.returncode == 0:
        ever_tracked = set(completed.stdout.decode("utf-8", "replace").splitlines())
        for path in remaining:
            if path in ever_tracked:
                states[path] = "deleted"
        remaining = [p for p in remaining if p not in states]

    if not remaining:
        return states

    # Tier 4 — depth check (cached, at most once regardless of path count).
    shallow = _load("hos_git_depth", "lib", "git_depth.py").is_shallow_repository()
    for path in remaining:
        if shallow is True:
            states[path] = "shallow"
        elif shallow is None:
            states[path] = "undecidable"
        else:
            states[path] = "fabricated"
    return states


def classify_paths(paths: list[str], ref: str | None) -> dict[str, str]:
    """One state per path. `ref` is `HOS_CHANGESET_REF` when known (diff/step/
    staged); `None` for explicit mode."""
    if not paths:
        return {}
    if ref is not None:
        return _classify_via_ref(paths, ref)
    # A final slash hides a broken link from git's lists (#2747).
    asked = [bare if os.path.islink(bare := p.rstrip("/")) else p for p in paths]
    states = _classify_via_history(asked)
    return {path: states[name] for path, name in zip(paths, asked)}


def _cmd_classify(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    paths = [line for line in raw.splitlines() if line]
    if not paths:
        return 0

    try:
        states = classify_paths(paths, args.ref)
    except Exception as exc:  # noqa: BLE001 - a module failure is a defined exit code
        print(f"changeset_logic: could not classify missing paths: {exc}", file=sys.stderr)
        return 2

    fabricated = False
    for path in paths:
        state = states.get(path, "undecidable")
        if state == "fabricated":
            fabricated = True
        print(f"{state}\t{path}")

    return 1 if fabricated else 0


# ── The working copy against what the selector names (#2747) ─────────────────

_SUBMODULE = "160000"
_LINK = "120000"
_FILE_MODES = ("100644", "100755")
_CHUNK = 1 << 20


def _is_folder(path: bytes) -> bool:
    """A real folder, not a link to one."""
    return stat.S_ISDIR(os.lstat(path).st_mode)


def _blob_hash(oid: str, size: int):
    """The hash of a git blob of `size` bytes, ready for its content."""
    algorithm = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
    return algorithm(b"blob %d\0" % size)


def _text_is_blob(text: bytes, oid: str) -> bool:
    """True if a link's text is the git blob `oid`."""
    digest = _blob_hash(oid, len(text))
    digest.update(text)
    return digest.hexdigest() == oid


def _disk_is_blob(path: bytes, oid: str) -> bool:
    """True if a regular file's bytes are the git blob `oid`."""
    # Neither follow a link nor wait for a pipe.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return False
        digest = _blob_hash(oid, info.st_size)
        left = info.st_size
        # In pieces: a large file is never held in memory.
        while left >= 0:
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            left -= len(chunk)
            digest.update(chunk)
    return left == 0 and digest.hexdigest() == oid


def _link_is_unchanged(top: bytes, link: bytes, target: bytes, index: dict, folders: set) -> bool:
    """True if the link leads, in the index and on disk, to one unchanged file.

    Each part is walked as written: `d/../a` is not `a` when `d` is missing.
    """
    if os.path.isabs(target):
        return False
    parts = link.split(b"/")[:-1] + target.split(b"/")
    at: list = []
    for number, part in enumerate(parts, 1):
        last = number == len(parts)
        if part in (b"", b".", b".."):
            if last or (part == b".." and not at):
                return False
            if part == b"..":
                at.pop()
            continue
        at.append(part)
        name = b"/".join(at)
        path = os.path.join(top, name)
        if not last:
            if name in index or name not in folders or not _is_folder(path):
                return False
            continue
        entries = index.get(name, [])
        if len(entries) != 1:
            return False
        mode, oid, stage = entries[0]
        return stage == 0 and mode in _FILE_MODES and _disk_is_blob(path, oid)
    return False


def _submodule_is_unchanged(top: bytes, name: bytes) -> bool:
    """Real folders as far as the path exists. Its content is another repository."""
    path = top
    for part in name.split(b"/"):
        path = os.path.join(path, part)
        try:
            if not _is_folder(path):
                return False
        except OSError as exc:
            return exc.errno == errno.ENOENT
    return True


def _staged_differs() -> list:
    """Staged paths whose working copy is not what is staged."""
    collector = _load_input()
    top = collector.find_top()
    if top is None:
        raise RuntimeError("not a git repository")
    index = collector.read_index(top)
    folders = set()
    for name in index:
        parent = os.path.dirname(name)
        while parent and parent not in folders:
            folders.add(parent)
            parent = os.path.dirname(parent)

    def unchanged(mode: str, oid: str, status: str, name: bytes) -> bool:
        if status == "U" or not oid.strip("0"):
            return False
        if any(stage for _, _, stage in index.get(name, ())):
            return False
        if mode == _SUBMODULE:
            return _submodule_is_unchanged(top, name)
        parts = name.split(b"/")
        for end in range(1, len(parts)):
            if not _is_folder(os.path.join(top, *parts[:end])):
                return False
        path = os.path.join(top, name)
        if mode != _LINK:
            return _disk_is_blob(path, oid)
        # Read once: what is hashed is what is walked.
        text = os.readlink(path)
        return _text_is_blob(text, oid) and _link_is_unchanged(top, name, text, index, folders)

    differs = []
    for record in collector.raw_diff(["--cached"], []):
        try:
            same = unchanged(*record)
        except OSError:
            same = False
        if not same:
            differs.append(record[3])
    return differs


def _is_uncertain(path: bytes, follow: bool) -> bool:
    """True if we can't tell whether a tool could open `path`."""
    if not path:
        return True
    # lstat follows a link when the path ends in a slash.
    path = path.rstrip(b"/") or b"/"
    try:
        info = os.lstat(path)
    except OSError as exc:
        return exc.errno not in (errno.ENOENT, errno.ENOTDIR)
    if follow and stat.S_ISLNK(info.st_mode):
        try:
            os.stat(path)
        except OSError as exc:
            return exc.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP)
    return False


def _unreachable(given: list, with_index: bool, follow: bool) -> list:
    paths = dict.fromkeys(given, follow)
    if with_index:
        collector = _load_input()
        top = collector.find_top()
        if top is None:
            raise RuntimeError("not a git repository")
        for name in collector.read_index(top):
            # No link is followed for a path that only the index names.
            paths.setdefault(name, False)
    return [path for path, followed in paths.items() if _is_uncertain(path, followed)]


def _answer(find) -> int:
    """Print the names `find` returns, NUL-terminated. 0 = none, 1 = some, 2 = failed."""
    try:
        names = find()
        sys.stdout.buffer.write(b"".join(name + b"\0" for name in names))
        sys.stdout.flush()
    except Exception as exc:  # noqa: BLE001 - a module failure is a defined exit code
        print(f"changeset_logic: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 1 if names else 0


def _cmd_staged_differs(args: argparse.Namespace) -> int:
    return _answer(_staged_differs)


def _cmd_unreachable(args: argparse.Namespace) -> int:
    def find() -> list:
        given = sys.stdin.buffer.read().split(b"\0")
        if given.pop() != b"":
            raise RuntimeError("the list of paths is cut short")
        return _unreachable(given, args.index, not args.no_follow)

    return _answer(find)


def _cmd_diff_argument(args: argparse.Namespace) -> int:
    try:
        _load_input().check_diff_argument(args.arg)
    except Exception as exc:  # noqa: BLE001 - anything unexpected refuses the argument
        print(f"changeset_logic: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="The Python half of lib/changeset.sh: the missing-path "
        "classifier (#1759) and the working-copy checks (#2747)."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_classify = sub.add_parser(
        "classify",
        help="Read missing paths on stdin (one per line); print '<state>\\t<path>' "
        "per path. Exit 0=classified, 1=at least one fabricated, 2=could not run.",
    )
    p_classify.add_argument(
        "--ref",
        default=None,
        help="The diff/step/staged ref, when known (tier 1, ref-tree lookup). "
        "Omit for explicit mode.",
    )
    p_classify.set_defaults(func=_cmd_classify)
    p_staged = sub.add_parser(
        "staged-differs", help="Print the staged paths whose working copy differs."
    )
    p_staged.set_defaults(func=_cmd_staged_differs)
    p_unreachable = sub.add_parser(
        "unreachable", help="Read paths on stdin; print those whose lookup is uncertain."
    )
    p_unreachable.add_argument("--index", action="store_true", help="Also every tracked path.")
    p_unreachable.add_argument("--no-follow", action="store_true", help="Follow no link.")
    p_unreachable.set_defaults(func=_cmd_unreachable)
    p_diff = sub.add_parser("diff-argument", help="Check a --diff argument.")
    p_diff.add_argument("arg")
    p_diff.set_defaults(func=_cmd_diff_argument)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
