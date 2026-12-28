#!/usr/bin/env python3
"""Line scanner for bash_check.sh: print the Bash-4-only constructs in one file.

Usage: python3 -I bash_check_scan.py <file.sh>

A file of its own because bash 3.2 matches quotes through a heredoc that sits
inside $( ), so an unpaired quote in the code stops the whole gate from parsing.
"""

import re
import sys

path = sys.argv[1]
# The name as printed: a control character in it must not start a new line.
name = "".join(c if c.isprintable() else "?" for c in path)

# Bash-4+-only constructs — name and description.
UNSAFE_DECL_A = re.compile(r"^\s*declare\s+-[a-zA-Z]*A[a-zA-Z]*\b")
# The word must end as a shell word does, so prose such as mapfile/readarray is not a hit.
UNSAFE_MAPFILE = re.compile(r'(?<![#\w])(?:mapfile|readarray)(?=\s|$|[;)&|<>`\'"])')
# A ${ is literal only after an odd number of backslashes.
UNSAFE_UPPER = re.compile(r"(?<!\\)(?:\\\\)*\$\{[a-zA-Z_][a-zA-Z0-9_]*\^\^")
UNSAFE_LOWER = re.compile(r"(?<!\\)(?:\\\\)*\$\{[a-zA-Z_][a-zA-Z0-9_]*,,")

# Heredoc open: << or <<- , an optional backslash or quote, then the marker.
# A here-string, with three < signs, is not one.
HEREDOC_START = re.compile(r"""(?<!<)<<(?!<)-?\s*\\?['"]?([A-Za-z_][A-Za-z0-9_.-]*)""")
COMMENT_START = re.compile(r"(^|[\s;&|()<>])#")
# A heredoc operator with a quoted marker (kept), a complete quoted string
# (blanked), or an escaped character (kept).
QUOTED = re.compile(
    r'''(?P<keep>(?<!<)<<(?!<)-?\s*(?:'[^']*'|"[^"]*")|\\.)|'[^']*'|"(?:\\.|[^"\\])*"'''
)


def blank_strings(line):
    return QUOTED.sub(lambda m: m.group("keep") or '""', line)


def check_line(line):
    stripped = line.lstrip()
    if stripped.startswith("#"):
        return None  # comment — skip
    if UNSAFE_DECL_A.search(line):
        return (
            "declare -A (associative arrays require Bash 4+; use sorted lists or file-based lookup)"
        )
    m = UNSAFE_MAPFILE.search(line)
    if m:
        kw = m.group()
        return f"{kw} (Bash 4+; use portable read loop)"
    if UNSAFE_UPPER.search(line):
        return "${var^^} case-upper (Bash 4+; use tr or awk)"
    if UNSAFE_LOWER.search(line):
        return "${var,,} case-lower (Bash 4+; use tr or awk)"
    return None


def heredoc_marker(line):
    # The closing marker of a heredoc that starts on this line, or None.
    line = blank_strings(line)
    m = HEREDOC_START.search(line)
    if not m:
        return None
    before = line[: m.start()]
    # Not a heredoc: a shift inside arithmetic (two or more brackets still open
    # from the first "((" on), or text in a trailing comment.
    arithmetic = before[before.find("((") :] if "((" in before else ""
    if arithmetic.count("(") - arithmetic.count(")") >= 2 or COMMENT_START.search(before):
        return None
    return m.group(1)


try:
    lines = [raw.rstrip() for raw in open(path, errors="replace")]
except OSError as exc:
    print(f"  {name}: cannot read this file ({exc.strerror}), so it was not checked")
    sys.exit(0)

found: list[str] = []


def check(first, last):
    for index in range(first, last):
        msg = check_line(lines[index])
        if msg:
            found.append(f"  {name}:{index + 1}: {msg}")
            found.append(f"    {lines[index]}")


# Heredoc bodies are skipped. The start may be false, for example << inside a
# string, so skipped lines are checked after all when the marker never closes
# or when another start with the same marker turns up among them.
end = None
unchecked = 0
for i, line in enumerate(lines):
    if end is None:
        check(i, i + 1)
        end = heredoc_marker(line)
        unchecked = i + 1
    elif line.strip() == end:
        end = None
    else:
        m = HEREDOC_START.search(line)
        if m and m.group(1) == end:
            check(unchecked, i + 1)
            unchecked = i + 1
if end is not None:
    check(unchecked, len(lines))
print("\n".join(found))
