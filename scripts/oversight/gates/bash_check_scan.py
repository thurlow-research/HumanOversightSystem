#!/usr/bin/env python3
"""Line scanner for bash_check.sh: print the Bash-4-only constructs in one file.

Usage: python3 -I bash_check_scan.py <file.sh>

A file of its own, so that bash_check.sh does not report its own patterns.
Every line is checked except a comment line, and a "#" line that follows an odd
number of backslashes is not a comment line. Nothing is skipped on a guess about
where heredoc or string text begins and ends (#2747).

Exit 0 when it ran, with any findings on stdout. A file that cannot be read is
a finding.
"""

from __future__ import annotations

import re
import sys

# Bash-4+-only constructs — name and description.
UNSAFE_DECL_A = re.compile(r"^\s*declare\s+-[a-zA-Z]*A[a-zA-Z]*\b")
# Lists the characters that make it a different word, not the ones that end it.
UNSAFE_MAPFILE = re.compile(r"(?<![#\w/])(?:mapfile|readarray)(?![\w/.,:=-])")
UNSAFE_UPPER = re.compile(r"\$\{[a-zA-Z_][a-zA-Z0-9_]*\^\^")
UNSAFE_LOWER = re.compile(r"\$\{[a-zA-Z_][a-zA-Z0-9_]*,,")


def printable(text: str, keep: str = "") -> str:
    # Text from the PR: a lone carriage return would start a new line in the log.
    return "".join(c if c.isprintable() or c in keep else "?" for c in text)


def check_line(line: str, continued: bool) -> str | None:
    # Only spaces and tabs may precede "#": bash runs what follows any other blank.
    # After a continuation the "#" may be inside a word, so bash runs the rest.
    if not continued and line.lstrip(" \t").startswith("#"):
        return None
    if UNSAFE_DECL_A.search(line):
        return (
            "declare -A (associative arrays require Bash 4+; use sorted lists or file-based lookup)"
        )
    m = UNSAFE_MAPFILE.search(line)
    if m:
        return f"{m.group()} (Bash 4+; use portable read loop)"
    if UNSAFE_UPPER.search(line):
        return "${var^^} case-upper (Bash 4+; use tr or awk)"
    if UNSAFE_LOWER.search(line):
        return "${var,,} case-lower (Bash 4+; use tr or awk)"
    return None


def main(path: str) -> None:
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    name = printable(path)
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        print(f"  {name}: cannot read this file ({exc.strerror}), so it was not checked")
        return
    # Split lines as bash does: NULs are dropped and only a line feed ends a line.
    prev = b""
    for number, raw in enumerate(data.replace(b"\0", b"").split(b"\n"), 1):
        line = raw.decode("utf-8", errors="replace")
        continued = (len(prev) - len(prev.rstrip(b"\\"))) % 2 == 1
        prev = raw
        msg = check_line(line, continued)
        if msg:
            print(f"  {name}:{number}: {msg}")
            print(f"    {printable(line.rstrip(), keep=chr(9))}")


if __name__ == "__main__":
    main(sys.argv[1])
