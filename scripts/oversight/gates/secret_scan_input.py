#!/usr/bin/env python3
"""secret_scan_input.py: collect the bytes that secret_scan.sh scans (#2747).

The only code that decides what bytes are scanned. Run as `python3 -I`.

  secret_scan_input.py --out <dir> --staged
  secret_scan_input.py --out <dir> --diff <ref or range>
  secret_scan_input.py --out <dir> --paths-from <file>     # NUL-separated

It writes into <dir> (which then holds copies of secrets; the gate removes it):
typed/ and raw/ (the two passes' folders, each with a marker), inputs.json,
names.txt and totals.

It also reads the exceptions list, contract/secret-scan-exceptions.txt, from
the index for --staged and otherwise from HEAD, never from disk. inputs.json
says for each input whether an entry names its path and git blob id.

Design: docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md, sections 2.3 and 2.5.

Exit codes: 0 = everything was collected; 1 = something was refused (each is
printed, the rest is still written); 2 = it could not run, which includes an
exceptions list that cannot be read.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import unicodedata

SUBMODULE = "160000"
LINK = "120000"
# The last setting silences the hint that GIT_GRAFT_FILE would print on each call.
_GIT = ("git", "-c", "core.fsmonitor=false", "-c", "advice.graftFileDeprecated=false")

_DIFF_RECORD = re.compile(
    rb":[0-7]{6} ([0-7]{6}) (?:[0-9a-f]{40}|[0-9a-f]{64}) ([0-9a-f]{40}|[0-9a-f]{64}) ([AMTU])"
)
_INDEX_RECORD = re.compile(rb"([0-7]{6}) ([0-9a-f]{40}|[0-9a-f]{64}) ([0-3])\t(.+)", re.DOTALL)
_TREE_RECORD = re.compile(
    rb"([0-7]{6}) (?:blob|tree|commit) ([0-9a-f]{40}|[0-9a-f]{64})\t(.+)", re.DOTALL
)
EXCEPTIONS = b"contract/secret-scan-exceptions.txt"
_STAMP = re.compile(rb"scripts/framework/validation-stamps/[^/]+\.stamp")
_SUFFIX = re.compile(rb"\.[A-Za-z0-9_]{1,16}")
# Their hashes would be reported; `.lock` keeps them out of the normal pass.
_LOCK_NAMES = (
    b"package-lock.json",
    b"packages.lock.json",
    b"Brewfile.lock.json",
    b"Package.resolved",
    b"Cartfile.resolved",
)
# Every byte but tab, line feed, carriage return, NUL and printable ASCII.
_CLEAN = bytes(b if b in (0, 9, 10, 13) or 32 <= b <= 126 else 32 for b in range(256))


class Failed(Exception):
    """The collector could not run."""


def printable(name: bytes) -> str:
    """A name from the PR, safe to print: control characters become "?"."""
    text = os.fsdecode(name)
    return "".join(
        "?" if unicodedata.category(c)[0] == "C" or c in "\u2028\u2029" else c for c in text
    )


def say(message: str) -> None:
    sys.stdout.buffer.write(("secret_scan: " + message + "\n").encode("utf-8", "replace"))
    sys.stdout.flush()


def git_popen(args: list, **kwargs) -> subprocess.Popen:
    """Every git call goes through here."""
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull)
    return subprocess.Popen([*_GIT, *args], env=env, **kwargs)


def git(*args) -> bytes:
    proc = git_popen(list(args), stdout=subprocess.PIPE)
    out = proc.communicate()[0]
    if proc.returncode != 0:
        verb = args[2] if args[0] == "-C" else args[0]
        raise Failed("git %s failed with exit %d" % (os.fsdecode(verb), proc.returncode))
    return out


def find_top() -> bytes | None:
    """The top of the repository, or None when this is not one."""
    proc = git_popen(
        ["rev-parse", "--show-toplevel"], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    out, err = proc.communicate()
    if proc.returncode == 0 and out.endswith(b"\n") and len(out) > 1:
        return os.path.realpath(out[:-1])
    folder = os.getcwdb()
    while "GIT_DIR" not in os.environ:
        if os.path.lexists(os.path.join(folder, b".git")):
            break
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    raise Failed("git rev-parse failed: " + printable(err.strip()))


def raw_diff(options: list, revisions: list) -> list:
    """[(new mode, new id, status, path)] from `git diff --raw`."""
    fixed = ["--raw", "-z", "--no-abbrev", "--no-renames", "--no-relative", "--diff-filter=d"]
    out = git("diff", *options, *fixed, *revisions, "--")
    fields = out.split(b"\0")
    if fields.pop() != b"" or len(fields) % 2:
        raise Failed("git diff printed output that cannot be read")
    records = []
    for head, path in zip(fields[::2], fields[1::2]):
        match = _DIFF_RECORD.fullmatch(head)
        if not match or not path:
            raise Failed("git diff printed a record that cannot be read (a combined diff?)")
        mode, oid, status = (g.decode("ascii") for g in match.groups())
        records.append((mode, oid, status, path))
    return records


def read_index(top: bytes) -> dict:
    """{path: [(mode, id, stage)]} for the whole index."""
    index: dict = {}
    records = git("-C", os.fsdecode(top), "ls-files", "-s", "-z").split(b"\0")
    if records.pop() != b"":
        raise Failed("git ls-files printed output that cannot be read")
    for record in records:
        match = _INDEX_RECORD.fullmatch(record)
        if not match:
            raise Failed("git ls-files printed a record that cannot be read")
        mode, oid, stage, path = match.groups()
        index.setdefault(path, []).append((mode.decode(), oid.decode(), int(stage)))
    return index


def read_head() -> dict:
    """{path: [(mode, id, 0)]} for HEAD; empty before the first commit."""
    proc = git_popen(["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], stdout=subprocess.PIPE)
    proc.communicate()
    if proc.returncode == 1:
        return {}
    if proc.returncode != 0:
        raise Failed("git rev-parse failed with exit %d" % proc.returncode)
    records = git("ls-tree", "-r", "-z", "--full-tree", "HEAD").split(b"\0")
    if records.pop() != b"":
        raise Failed("git ls-tree printed output that cannot be read")
    tree: dict = {}
    for record in records:
        match = _TREE_RECORD.fullmatch(record)
        if not match:
            raise Failed("git ls-tree printed a record that cannot be read")
        mode, oid, path = match.groups()
        tree.setdefault(path, []).append((mode.decode(), oid.decode(), 0))
    return tree


def read_exceptions(index: dict, staged: bool) -> tuple[str, set]:
    """(object format, {(id, path)}) from the exceptions list (section 2.5).

    A line of the list is never printed: it can hold anything.
    """
    files = index if staged else read_head()
    found = [p for p in files if p == EXCEPTIONS or p.startswith(EXCEPTIONS + b"/")]
    if not found:
        return "", set()
    where = "%s in %s" % (EXCEPTIONS.decode(), "the index" if staged else "HEAD")
    mode, oid, stage = files[found[0]][0]
    single = found == [EXCEPTIONS] and len(files[EXCEPTIONS]) == 1
    if not single or stage or mode not in ("100644", "100755"):
        raise Failed(where + " is not a regular file, or has a merge conflict")
    try:
        content = git("cat-file", "blob", oid)
    except Failed as exc:
        raise Failed("%s cannot be read: %s" % (where, exc)) from exc
    answer = git("rev-parse", "--show-object-format")
    # An older git echoes the option and exits 0, so the answer is checked.
    if answer not in (b"sha1\n", b"sha256\n"):
        raise Failed("git names no known object format; update git")
    object_format = answer[:-1].decode("ascii")
    if b"\0" in content:
        raise Failed(where + " holds a NUL")
    digits = 40 if object_format == "sha1" else 64
    entry = re.compile(rb"([0-9a-f]{%d}) (.+)" % digits)
    entries = set()
    for number, line in enumerate(content.split(b"\n"), 1):
        match = entry.fullmatch(line)
        ignored = not line or line.startswith(b"#")
        if line.endswith(b"\r") or not (ignored or match):
            raise Failed(
                "%s: line %d cannot be read; it must be '<git blob id> <path>'" % (where, number)
            )
        if match and not ignored:
            entries.add(match.groups())
    return object_format, entries


class Collector:
    def __init__(self, out: bytes, top: bytes | None, staged: bool) -> None:
        self.out = out
        self.top = top
        self.index = read_index(top) if top is not None else {}
        self.object_format = ""
        self.exceptions: set = set()
        if top is not None:
            self.object_format, self.exceptions = read_exceptions(self.index, staged)
        self.inputs: list = []
        self.seen: dict = {}
        self.refused: set = set()
        self.noted: set = set()
        self.sizes = {"typed": 0, "raw": 0}
        os.mkdir(os.path.join(out, b"typed"))
        os.mkdir(os.path.join(out, b"raw"))

    # ── Messages ────────────────────────────────────────────────────────────

    def refuse(self, name: bytes, reason: str) -> None:
        if (name, reason) not in self.refused:
            self.refused.add((name, reason))
            say("cannot scan %s: %s" % (printable(name), reason))

    def leave_out(self, name: bytes, reason: str) -> None:
        if (name, reason) not in self.noted:
            self.noted.add((name, reason))
            say("left out %s: %s" % (printable(name), reason))

    # ── Paths ───────────────────────────────────────────────────────────────

    def relative(self, absolute: bytes) -> bytes | None:
        """The path relative to the top, or None when it is not inside."""
        if self.top is None:
            return None
        prefix = os.path.join(self.top, b"")
        return absolute[len(prefix) :] if absolute.startswith(prefix) else None

    def resolved(self, path: bytes) -> bytes:
        """Absolute, with the parent folder resolved and the last part kept."""
        head, tail = os.path.split(os.path.join(os.getcwdb(), path))
        if tail in (b"", b".", b".."):
            return os.path.realpath(os.path.join(head, tail))
        return os.path.join(os.path.realpath(head), tail)

    def index_names(self, path: bytes) -> list:
        """The index entries a given path can mean: resolved, and as text only."""
        text = os.path.normpath(os.path.join(os.getcwdb(), path))
        names = []
        for absolute in (self.resolved(path), text):
            name = self.relative(absolute)
            if name in self.index and name not in names:
                names.append(name)
        return names

    def conflicted(self, name: bytes | None) -> bool:
        return any(stage for _, _, stage in self.index.get(name, ()))

    def submodule_in_index(self, name: bytes | None) -> bool:
        return any(mode == SUBMODULE for mode, _, _ in self.index.get(name, ()))

    # ── The working copy ────────────────────────────────────────────────────

    def working(self, path: bytes, given: bytes, submodule: bool) -> bool:
        """Read the working copy at `path`. False when there is nothing there."""
        try:
            info = os.lstat(path)
            if stat.S_ISLNK(info.st_mode):
                kind, data = "link", os.readlink(path)
            elif stat.S_ISDIR(info.st_mode):
                if submodule or self.submodule_in_index(self.relative(self.resolved(path))):
                    self.leave_out(given, "submodule")
                elif not os.listdir(path):
                    self.leave_out(given, "empty directory")
                else:
                    self.refuse(given, "is a directory; pass its files, or use --all")
                return True
            else:
                # Neither follow a link nor wait for a pipe swapped in since.
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as handle:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        self.refuse(given, "not a regular file, so it was not read")
                        return True
                    kind, data = "file", handle.read()
        except OSError as exc:
            if exc.errno in (errno.ENOENT, errno.ENOTDIR):
                return False
            self.refuse(given, "cannot be read (%s)" % exc.strerror)
            return True
        name = self.relative(self.resolved(path))
        # Only a file inside the repository can be excused by the list.
        inside = name is not None
        if name is None:
            as_given = given
            while as_given.startswith(b"./"):
                as_given = as_given[2:]
            name = as_given
        self.add(name, kind, data, from_git=False, inside=inside)
        return True

    # ── Git objects ─────────────────────────────────────────────────────────

    def objects(self, wanted: list) -> set:
        """Read [(mode, id, path)] from git. Returns the paths that were read."""
        blobs = []
        read: set = set()
        for mode, oid, path in wanted:
            if mode == SUBMODULE:
                self.leave_out(path, "submodule")
                read.add(path)  # handled, also when its folder is gone
            else:
                blobs.append((mode, oid, path))
        if not blobs:
            return read
        ids = os.path.join(self.out, b"ids")
        with open(ids, "wb") as handle:
            handle.write("".join(oid + "\n" for _, oid, _ in blobs).encode("ascii"))
        with open(ids, "rb") as handle:
            proc = git_popen(["cat-file", "--batch"], stdin=handle, stdout=subprocess.PIPE)
        with proc:
            assert proc.stdout is not None
            for mode, oid, path in blobs:
                header = proc.stdout.readline()
                if header == ("%s missing\n" % oid).encode("ascii"):
                    self.refuse(path, "git object %s is missing" % oid)
                    continue
                match = re.fullmatch(rb"%s blob ([0-9]+)\n" % oid.encode("ascii"), header)
                if not match:
                    raise Failed("git cat-file gave an unexpected reply for " + printable(path))
                size = int(match.group(1))
                data = proc.stdout.read(size)
                if len(data) != size or proc.stdout.read(1) != b"\n":
                    raise Failed("git cat-file gave a short reply for " + printable(path))
                kind = "link" if mode == LINK else "file"
                self.add(path, kind, data, from_git=True, inside=True)
                read.add(path)
            if proc.stdout.read(1) != b"" or proc.wait() != 0:
                raise Failed("git cat-file did not end as expected")
        return read

    # ── Writing ─────────────────────────────────────────────────────────────

    def listed(self, path: bytes, data: bytes) -> bool:
        """Whether the exceptions list names this path with this git blob id."""
        if not self.exceptions:
            return False
        blob = b"blob %d\0" % len(data) + data
        oid = hashlib.new(self.object_format, blob, usedforsecurity=False).hexdigest()
        return (oid.encode("ascii"), path) in self.exceptions

    def add(self, path: bytes, kind: str, data: bytes, from_git: bool, inside: bool) -> None:
        if kind == "link":
            source = "link target in git" if from_git else "link target"
        else:
            source = "git object" if from_git else "working copy"
        key = (path, kind, hashlib.sha256(data).digest())
        # Of the original bytes, before anything below changes them.
        excused = inside and self.listed(path, data)
        if key in self.seen:
            # A file outside can share name and bytes: it takes the excuse away.
            self.seen[key]["excused"] = self.seen[key]["excused"] and excused
            # Both copies are the same: scan one, and call it the working copy.
            if not from_git:
                self.seen[key]["source"] = source
            return

        size = len(data)
        if kind == "link":
            data = data.replace(b"\n", b" ").replace(b"\r", b" ")
        given = data.replace(b"\r\0\n", b"\r\n")
        data = given.translate(_CLEAN)
        copies = [("", data)]
        if b"\0" in data:
            joined = re.sub(rb"\0+", lambda m: b"" if len(m.group()) == 1 else b" ", data)
            copies = [("", joined), ("s", data.replace(b"\0", b" "))]
        # Cleaning can hide a password's first letter or a YAML key, and can make
        # text with a NUL a valid allowlist comment; this copy keeps what main finds.
        if data != given or b"\0" in given:
            try:
                given.decode("utf-8")
                copies.append(("u", given))
            except UnicodeDecodeError:
                pass
        # The text of a link must not switch off its own scan.
        if kind == "link" and any(b"pragma:" in copy.lower() for _, copy in copies):
            self.refuse(path, "the link target holds 'pragma:'")
            return

        base = os.path.basename(path)
        suffix = os.path.splitext(base)[1]
        if kind == "link":
            suffix = b".txt"
        elif base in _LOCK_NAMES:
            suffix = b".lock"
        elif not _SUFFIX.fullmatch(suffix):
            suffix = b""
        stamp = kind == "file" and _STAMP.fullmatch(path)

        number = len(self.inputs)
        for extra, copy in copies:
            stem = ("%d%s" % (number, extra)).encode("ascii")
            if not stamp:
                self.write("typed", stem + suffix, copy)
            self.write("raw", stem + b".txt", b"x " + copy)
        entry = {"path": os.fsdecode(path), "source": source, "size": size, "excused": excused}
        self.seen[key] = entry
        self.inputs.append(entry)

    def write(self, folder: str, name: bytes, data: bytes) -> None:
        with open(os.path.join(self.out, folder.encode("ascii"), name), "xb") as handle:
            handle.write(data)
        self.sizes[folder] += len(data)

    def finish(self) -> None:
        # A made-up AWS key id, so that each pass proves it read its folder.
        marker = ("AKIA" + "HOSSCANMARKER" + "234").encode("ascii")
        self.write("typed", b"marker.txt", marker + b"\n")
        # The comment proves that the raw pass ignores it: detect-secrets accepts a
        # misspelt --disable-filter in silence. Without the last line it is read as
        # INI, and the marker is found with the filter on.
        comment = b"  # pragma: allow" + b"list secret\nx\n"
        self.write("raw", b"marker.txt", b"x " + marker + comment)
        with open(os.path.join(self.out, b"inputs.json"), "w", encoding="ascii") as handle:
            json.dump(self.inputs, handle)
        with open(os.path.join(self.out, b"names.txt"), "wb") as handle:
            for entry in self.inputs:
                name = printable(os.fsencode(entry["path"]))
                if entry["source"] != "working copy":
                    name += " (%s)" % entry["source"]
                handle.write(name.encode("utf-8", "replace") + b"\n")
        with open(os.path.join(self.out, b"totals"), "w", encoding="ascii") as handle:
            handle.write("%d %d\n" % (len(self.inputs), max(self.sizes.values()) >> 20))


def check_diff_argument(arg: str) -> int:
    """Refuse a --diff argument that names no single comparison (section 2.3).

    Returns the number of excluded revisions.
    """
    name = printable(os.fsencode(arg))
    if arg.startswith("-"):
        raise Failed("'%s' is an option, not a revision" % name)
    ids = git("rev-parse", "--revs-only", arg, "--").split()
    excluded = sum(oid.startswith(b"^") for oid in ids)
    included = len(ids) - excluded
    if not ids:
        raise Failed("'%s' names no revision" % name)
    if arg.endswith("^!") and not excluded:
        raise Failed(
            "'%s' names a commit without a parent in this clone. Fetch more history, "
            "or name both ends, for example A..B" % name
        )
    # A combined diff leaves out every path that equals one parent, so an
    # empty list would not mean "nothing changed".
    one = (included, excluded) in ((1, 0), (1, 1))
    if not one and not (included == 2 and excluded >= 1):
        raise Failed(
            "'%s' does not name one comparison. For a merge, name one parent, "
            "for example X^1..X" % name
        )
    return excluded


def collect_diff(collector: Collector, staged: bool, arg: str | None) -> None:
    """--staged, --diff and --step: what git names, plus the working copy."""
    if staged:
        also_worktree = False
        records = raw_diff(["--cached"], [])
    else:
        assert arg is not None
        excluded = check_diff_argument(arg)
        # Nothing excluded: git compares with the working copy.
        also_worktree = excluded == 0
        records = raw_diff([], [arg])
        if also_worktree:
            records += raw_diff(["--cached"], [arg])

    wanted: list = []
    worktree: dict = {}
    for mode, oid, status, path in records:
        if status == "U":
            collector.refuse(path, "merge conflict")
            continue
        zero = not oid.strip("0")
        if zero and staged:
            collector.refuse(path, "git names no staged object for it")
            continue
        if not zero:
            wanted.append((mode, oid, path))
        if zero or also_worktree:
            worktree[path] = worktree.get(path, False) or mode == SUBMODULE
    read = collector.objects(list(dict.fromkeys(wanted)))

    assert collector.top is not None
    for path, submodule in worktree.items():
        if collector.conflicted(path):
            collector.refuse(path, "merge conflict")
        elif not collector.working(os.path.join(collector.top, path), path, submodule):
            if path not in read:
                collector.refuse(path, "not on disk, and no git object was read for it")


def collect_paths(collector: Collector, paths: list) -> None:
    """Explicit paths and --all: the working copy, and the index entry."""
    wanted, pending = [], []
    for path in paths:
        names = collector.index_names(path)
        conflicted = [name for name in names if collector.conflicted(name)]
        if conflicted:
            collector.refuse(path, "merge conflict")
            continue
        entries = [(mode, oid, name) for name in names for mode, oid, _ in collector.index[name]]
        wanted.extend(entries)
        pending.append((path, bool(entries), any(mode == SUBMODULE for mode, _, _ in entries)))
    collector.objects(list(dict.fromkeys(wanted)))

    for path, indexed, submodule in pending:
        if not collector.working(path, path, submodule) and not indexed:
            collector.leave_out(path, "neither on disk nor in the index")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect the input of secret_scan.sh.")
    parser.add_argument("--out", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--diff")
    mode.add_argument("--paths-from")
    args = parser.parse_args(argv)

    try:
        top = find_top()
        if top is None and args.paths_from is None:
            raise Failed("--staged and --diff need a git repository")
        if top is None:
            say("not a git repository; scanning the working copy only")
        collector = Collector(os.fsencode(args.out), top, args.staged)
        if args.paths_from is None:
            collect_diff(collector, args.staged, args.diff)
        else:
            with open(args.paths_from, "rb") as handle:
                paths = handle.read().split(b"\0")
            if paths.pop() != b"":
                raise Failed("the list of paths is cut short")
            collect_paths(collector, paths)
        collector.finish()
    except Exception as exc:  # anything unexpected means: not collected
        detail = printable(os.fsencode(str(exc)))
        say("could not collect the input: %s: %s" % (type(exc).__name__, detail))
        return 2
    return 1 if collector.refused else 0


if __name__ == "__main__":
    sys.exit(main())
