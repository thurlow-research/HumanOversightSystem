#!/usr/bin/env python3
"""chunk_logic.py — plan, record and verify chunked cross-vendor review (#2014, slice S1a).

`vendor_invoke` refuses any agy prompt over its byte ceiling (#1718). This module is the one
planning primitive that lets a caller split an oversized input into several complete prompts,
each measured in bytes AFTER rendering, and then prove nothing was left unreviewed. Design:
docs/v0.7.0/TECHNICAL-DESIGN-2014-chunked-vendor-review.md (§4 contract, §13 rulings AR-1..AR-14).

Subcommands (the shell does only launch; every decision is made here, #314):

  markers      print the per-run placeholder markers (AR-4) as one JSON line
  plan         pack or grid the units into byte-bounded chunks; write one prompt file per chunk
               plus chunk-manifest.json
  record-result  append one per-chunk outcome (hashing the planned prompt file itself, AR-8)
  verify-run   fail-closed coverage gate: exit 0 only if every manifest chunk has exactly one
               acceptable record with the planned prompt hash
  list-chunks  print "<id><TAB><prompt path>" per chunk for the shell lane loop
  verify-prompt  exit 1 unless a private snapshot of a chunk prompt matches the planned hash

PURITY: `plan_chunks` and the helpers it uses take and return plain values. Only the CLI shims
read or write files. Everything is computed before anything is written, so a non-zero exit from
`plan` leaves no manifest and no prompt files.

This module NEVER computes or writes a review verdict. It can only add a failure signal.

Exit codes: 0 ok; 1 verify-run coverage failure; 2 usage/I-O/template/internal error
(chunk_plan_failed); 3 unit_too_large / unit_pair_too_large / fixed_context_too_large;
4 chunk_cap_exceeded. Any non-zero exit is a failure to the caller.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import secrets
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# AR-1: the three private names are imported read-only (not aliased, not edited in
# panel_logic.py). tests/oversight/test_chunk_logic.py pins `_file_name` too: it is display-only
# here and reaches this module only through _parse_sections' section names.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.oversight.panel_logic import _parse_sections, _split_lines  # noqa: E402

MANIFEST_SCHEMA = "hos-chunk-manifest/1"
MANIFEST_NAME = "chunk-manifest.json"
_CONSUMED_STATUSES = ("verified", "unverified")
OUTCOMES = ("ok", "unparseable", "refused", "failed", "unconsumed", "consumption_check_failed")

EXIT_OK = 0
EXIT_COVERAGE = 1
EXIT_FAIL = 2
EXIT_TOO_LARGE = 3
EXIT_CAP = 4

_LIST_CAP = 8192  # §4.4: bound on each path list in the preamble
_CR_STEP = 1024  # §4.3: grid reference-bin capacity search step
_NONCE_RE = re.compile(r"[0-9a-f]{8,64}")
_PROMPT_NAME_RE = re.compile(r"chunk-[0-9]{3,}\.prompt")
_CAP_ENV_RE = re.compile(r"[1-9][0-9]*")
_DIFF_PREAMBLE_PATH = "<diff preamble>"

_PREAMBLE_RULES = (
    "Review only what is in this chunk. Do not approve or reject anything on the basis of content "
    "you\ncannot see. If a finding depends on content you cannot see — including a claim "
    'that something is\nmissing or "not covered anywhere" — still report it, set '
    '"cross_chunk": true, and name the file you\nwould need.\n'
)


class ChunkError(Exception):
    """A planned, named failure. `code` is the process exit status, `kind` the stderr token."""

    def __init__(self, code: int, kind: str, message: str) -> None:
        super().__init__(code, kind, message)
        self.code = code
        self.kind = kind
        self.message = message

    def __str__(self) -> str:
        return self.message


def _fail(message: str) -> ChunkError:
    return ChunkError(EXIT_FAIL, "chunk_plan_failed", message)


def _quote(text: str) -> str:
    """Untrusted path text in a diagnostic: JSON-escaped, so it cannot forge log lines."""
    return json.dumps(text)


def _label(text: str) -> str:
    """Untrusted path text inside the prompt: control characters become '?'."""
    return "".join(c if c.isprintable() else "?" for c in text)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- #
# Env cap rule (#1718 D3) and markers (AR-4)                                  #
# --------------------------------------------------------------------------- #


def resolve_max_chunks(default: int, raw: str | None) -> tuple[int, str]:
    """Lower-only clamp of the chunk cap. Returns (cap, warning).

    `raw` None or "" keeps `default` silently. A positive decimal at or below `default` lowers
    the cap. Anything else (malformed, zero, raising) is ignored with a warning."""
    if raw is None or raw == "":
        return default, ""
    if _CAP_ENV_RE.fullmatch(raw) and len(raw) <= 18 and int(raw) <= default:
        return int(raw), ""
    shown = json.dumps(raw[:64])
    return default, (
        f"chunk_logic: ignoring max-chunks override {shown} — may only lower the {default} cap"
    )


def make_markers(mode: str, nonce: str) -> dict[str, str]:
    names = ("preamble", "body") if mode == "pack" else ("preamble", "ref", "target")
    return {name: f"@@HOS_CHUNK_{name.upper()}_{nonce}@@" for name in names}


# --------------------------------------------------------------------------- #
# Units and pieces                                                            #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Unit:
    idx: int
    path: str
    axis: str  # "body" (pack), "ref" or "target" (grid)
    header: str
    content: bytes
    raw: bool  # diff section: rendered bytes == content, nothing added


@dataclass(frozen=True)
class Piece:
    unit: int
    path: str
    axis: str
    part: int
    parts: int
    data: bytes


def _render(unit: Unit, content: bytes, part: int, parts: int) -> bytes:
    if unit.raw:
        return content
    label = f" (part {part}/{parts})" if parts > 1 else ""
    text = unit.header.rstrip("\n")
    if parts > 1 and not text:
        text = unit.path
    head = f"{text}{label}\n".encode() if (text or label) else b""
    pad = b"\n" if content and not content.endswith(b"\n") else b""
    return head + content + pad


def _whole_piece(unit: Unit) -> Piece:
    return Piece(unit.idx, unit.path, unit.axis, 1, 1, _render(unit, unit.content, 1, 1))


def _fence_scan(content: bytes) -> list[tuple[bytes, bool]]:
    """(line, outside_fence) for every line. A line whose lstrip() starts with three backticks
    toggles the fence — the rule in second_review_logic._split_sections."""
    out: list[tuple[bytes, bool]] = []
    in_fence = False
    for ln in _split_lines(content):
        if ln.lstrip().startswith(b"```"):
            out.append((ln, False))
            in_fence = not in_fence
        else:
            out.append((ln, not in_fence))
    return out


def split_md_h2(content: bytes) -> list[bytes]:
    """Cut at every line starting '## ' outside a fence. Parts concatenate byte-exact (asserted),
    so a fence misdetection can move a cut point but never drop bytes."""
    parts: list[list[bytes]] = [[]]
    for ln, outside in _fence_scan(content):
        if outside and ln.startswith(b"## ") and parts[-1]:
            parts.append([])
        parts[-1].append(ln)
    out = [b"".join(p) for p in parts]
    if b"".join(out) != content:
        raise _fail("internal: markdown split did not recombine byte-exact")
    return out


def heading_outline(content: bytes) -> str:
    """All '#', '##' and '###' heading lines outside fences."""
    heads = [
        ln.rstrip(b"\r\n").decode("utf-8", errors="replace")
        for ln, outside in _fence_scan(content)
        if outside and (ln.startswith(b"# ") or ln.startswith(b"## ") or ln.startswith(b"### "))
    ]
    return "\n".join(heads)


def _outline_block(unit: Unit) -> str:
    return (
        f"Heading outline of {_label(unit.path)} (this file is split across chunks):\n"
        f"{heading_outline(unit.content)}\n"
    )


# --------------------------------------------------------------------------- #
# Input parsing                                                               #
# --------------------------------------------------------------------------- #


def canonical_diff(data: bytes) -> bytes:
    """AR-5: the reviewer sees `$(git diff ...)`, which strips every trailing newline."""
    return data.rstrip(b"\n")


def diff_units(canonical: bytes) -> list[Unit]:
    """Per-file sections in diff order, plus any preamble, from the canonical diff. Fails closed
    if the parse does not recombine byte-exact (AR-1: drift in panel_logic must not lose bytes)."""
    if not canonical:
        raise _fail("empty diff input")
    preamble, sections = _parse_sections(_split_lines(canonical))
    units: list[Unit] = []
    if preamble:
        units.append(Unit(len(units), _DIFF_PREAMBLE_PATH, "body", "", preamble, True))
    for sec in sections:
        data = b"".join(sec["header"]) + b"".join(b"".join(h) for h in sec["hunks"])
        units.append(Unit(len(units), sec["name"], "body", "", data, True))
    if b"".join(u.content for u in units) != canonical:
        raise _fail("internal: diff sections do not recombine byte-exact")
    return units


def _read_regular_file(path: str) -> bytes:
    """Read a caller-named unit. Symlinks and non-regular files are refused: a FIFO would hang
    the plan, and a symlink could ship an unintended target to a vendor. The path is walked one
    component at a time from the cwd's directory fd with O_NOFOLLOW on EVERY component (CWE-59: a
    symlinked parent directory is as dangerous as a symlinked file), so each check is atomic with
    its open. O_NONBLOCK stops a FIFO swapped in after the check from blocking the final open."""
    if "\x00" in path:
        raise _fail(f"unit {_quote(path)} contains a NUL byte")
    if path.startswith("/"):
        raise _fail(f"unit {_quote(path)} must be a repo-relative path")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise _fail(f"unit {_quote(path)} has an empty, '.' or '..' path component")
    refused = f"unit {_quote(path)} is not a regular file (symlinks are refused)"
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = -1
    fd = -1
    try:
        parent = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
        for part in parts[:-1]:
            child = os.open(part, dir_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        final_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
        fd = os.open(parts[-1], final_flags, dir_fd=parent)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _fail(f"unit {_quote(path)} is not a regular file")
        with os.fdopen(fd, "rb") as fh:
            fd = -1  # fdopen owns it now
            return fh.read()
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise _fail(refused)
        raise _fail(f"cannot read unit {_quote(path)}: {type(exc).__name__}")
    finally:
        if fd >= 0:
            os.close(fd)
        if parent >= 0:
            os.close(parent)


def read_units(units_file: Path, axis: str) -> list[Unit]:
    """JSONL {"path", "header"} -> units sorted by path, content read raw from `path`."""
    try:
        lines = units_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise _fail(f"cannot read units file {_quote(str(units_file))}: {type(exc).__name__}")
    records: list[tuple[str, str]] = []
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            path, header = rec["path"], rec.get("header", "")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise _fail(f"{_quote(str(units_file))} line {lineno}: not a {{path, header}} object")
        if not isinstance(path, str) or not path or not isinstance(header, str):
            raise _fail(f"{_quote(str(units_file))} line {lineno}: path/header must be strings")
        records.append((path, header))
    if not records:
        raise _fail(f"units file {_quote(str(units_file))} lists no units")
    records.sort(key=lambda r: r[0])
    paths = [r[0] for r in records]
    if len(set(paths)) != len(paths):
        raise _fail(f"units file {_quote(str(units_file))} lists a path twice")
    units: list[Unit] = []
    for path, header in records:
        content = _read_regular_file(path)
        units.append(Unit(len(units), path, axis, header, content, False))
    return units


# --------------------------------------------------------------------------- #
# Template and preamble                                                       #
# --------------------------------------------------------------------------- #


def split_template(template: bytes, markers: dict[str, str]) -> tuple[list[bytes], list[str]]:
    """Static segments around the markers, and the marker names in template order. Each marker
    must occur exactly once; substitution is a single split, so unit content is never re-scanned."""
    found: list[tuple[int, str]] = []
    for name, marker in markers.items():
        raw = marker.encode()
        count = template.count(raw)
        if count != 1:
            raise _fail(f"template must contain marker {name} exactly once, found {count}")
        found.append((template.index(raw), name))
    found.sort()
    segments: list[bytes] = []
    pos = 0
    for at, name in found:
        segments.append(template[pos:at])
        pos = at + len(markers[name].encode())
    segments.append(template[pos:])
    return segments, [name for _, name in found]


def _fill(segments: list[bytes], names: list[str], values: dict[str, bytes]) -> bytes:
    out = [segments[0]]
    for i, name in enumerate(names):
        out.append(values[name])
        out.append(segments[i + 1])
    return b"".join(out)


# A list entry is (axis, raw path label, display suffix). Grouping uses the path alone: the suffix
# (" (part 1/3)") contains a "/" that must never be read as a path separator.
_Entry = tuple[str, str, str]


def _collapse(entries: list[_Entry]) -> list[_Entry]:
    """Replace file paths by 'dir/ (N files)' for the top two directory levels."""
    counts: dict[tuple[str, str], int] = {}
    for axis, path, _suffix in entries:
        key = (axis, "/".join(path.split("/")[:-1][:2]) or ".")
        counts[key] = counts.get(key, 0) + 1
    return [(axis, f"{d}/ ({n} files)", "") for (axis, d), n in counts.items()]


def _render_list(entries: list[_Entry], grid: bool) -> str:
    if not entries:
        return "(none)"
    if not grid:
        return ", ".join(p + x for _, p, x in entries)
    groups = []
    for axis in ("ref", "target"):
        paths = [p + x for a, p, x in entries if a == axis]
        if paths:
            groups.append(f"{axis}: " + ", ".join(paths))
    return "; ".join(groups)


def _bounded_list(entries: list[_Entry], grid: bool) -> str:
    """The list text, collapsed when over the cap; exit 3 if still over. Never truncated."""
    text = _render_list(entries, grid)
    if len(text.encode()) <= _LIST_CAP:
        return text
    text = _render_list(_collapse(entries), grid)
    if len(text.encode()) > _LIST_CAP:
        raise ChunkError(
            EXIT_TOO_LARGE,
            "fixed_context_too_large",
            f"unit inventory is still {len(text.encode())} bytes after collapsing "
            f"(limit {_LIST_CAP})",
        )
    return text


def _preamble_text(k: int, n: int, contains: str, others: str, outlines: str) -> str:
    return (
        f"CHUNKED REVIEW: this is chunk {k} of {n} of ONE review. You see only this chunk.\n"
        f"This chunk contains: {contains}\n"
        f"Also in this review but NOT visible to you (reviewed in other chunks): {others}\n"
        f"{_PREAMBLE_RULES}{outlines}\n"
    )


# --------------------------------------------------------------------------- #
# Planning                                                                    #
# --------------------------------------------------------------------------- #


@dataclass
class PlannedChunk:
    id: str
    k: int
    pieces: list[Piece]
    prompt: bytes


@dataclass
class Plan:
    mode: str
    chunks: list[PlannedChunk]
    units: list[Unit]
    max_bytes: int
    reserve_bytes: int
    max_chunks: int
    coverage: dict[str, Any]


def _ffd(pieces: list[Piece], capacity: int) -> list[list[Piece]]:
    """First-fit-decreasing; sorted by (bytes desc, path asc, part asc)."""
    bins: list[list[Piece]] = []
    free: list[int] = []
    for piece in sorted(pieces, key=lambda p: (-len(p.data), p.path, p.part)):
        size = len(piece.data)
        for i, room in enumerate(free):
            if size <= room:
                bins[i].append(piece)
                free[i] -= size
                break
        else:
            bins.append([piece])
            free.append(capacity - size)
    return [sorted(b, key=lambda p: (p.path, p.part)) for b in bins]


def _choose_grid_bins(
    refs: list[Piece], targets: list[Piece], budget: int
) -> tuple[list[list[Piece]], list[list[Piece]]]:
    rmax = max(len(p.data) for p in refs)
    tmax = max(len(p.data) for p in targets)
    if rmax + tmax > budget:
        big_r = max(refs, key=lambda p: (len(p.data), p.path))
        big_t = max(targets, key=lambda p: (len(p.data), p.path))
        raise ChunkError(
            EXIT_TOO_LARGE,
            "unit_pair_too_large",
            f"{_quote(big_r.path)} ({len(big_r.data)} bytes) + {_quote(big_t.path)} "
            f"({len(big_t.data)} bytes) exceed the {budget}-byte unit budget",
        )
    best: tuple[tuple[int, int, int], list[list[Piece]], list[list[Piece]]] | None = None
    top = budget - tmax
    # The endpoint is always tried: stepping from rmax can skip the one capacity that fits.
    for c_ref in sorted({*range(rmax, top + 1, _CR_STEP), top}):
        ref_bins = _ffd(refs, c_ref)
        tgt_bins = _ffd(targets, budget - c_ref)
        key = (len(ref_bins) * len(tgt_bins), len(ref_bins), -c_ref)
        if best is None or key < best[0]:
            best = (key, ref_bins, tgt_bins)
    assert best is not None  # rmax <= budget - tmax, so the range is never empty
    return best[1], best[2]


def _pack_bins(pieces: list[Piece], budget: int) -> list[list[Piece]]:
    chunks: list[list[Piece]] = []
    size = 0
    for piece in pieces:
        n = len(piece.data)
        if n > budget:
            part = f" part {piece.part}/{piece.parts}" if piece.parts > 1 else ""
            raise ChunkError(
                EXIT_TOO_LARGE,
                "unit_too_large",
                f"{_quote(piece.path)}{part} is {n} bytes, over the {budget}-byte unit budget",
            )
        if chunks and size + n <= budget:
            chunks[-1].append(piece)
            size += n
        else:
            chunks.append([piece])
            size = n
    return chunks


def plan_chunks(
    *,
    mode: str,
    template: bytes,
    markers: dict[str, str],
    units: list[Unit],
    max_bytes: int,
    reserve_bytes: int,
    max_chunks: int,
    oversize: str = "fail",
    split_axis: str | None = None,
) -> Plan:
    """Pure planner. Returns the full plan (prompts included) or raises ChunkError."""
    grid = mode == "grid"
    segments, names = split_template(template, markers)
    fixed = len(template) - sum(len(m.encode()) for m in markers.values())
    budget = max_bytes - reserve_bytes
    axes = ("ref", "target") if grid else ("body",)
    if any(not [u for u in units if u.axis == a] for a in axes):
        raise _fail("every axis needs at least one unit")
    whole = {u.idx: _whole_piece(u) for u in units}

    def finish(groups: list[list[Piece]], preambles: list[bytes], expected: dict[int, int]) -> Plan:
        chunks = []
        for i, (pieces, pre) in enumerate(zip(groups, preambles), 1):
            if grid:
                values = {
                    "preamble": pre,
                    "ref": b"".join(p.data for p in pieces if p.axis == "ref"),
                    "target": b"".join(p.data for p in pieces if p.axis == "target"),
                }
            else:
                values = {"preamble": pre, "body": b"".join(p.data for p in pieces)}
            prompt = _fill(segments, names, values)
            if len(prompt) > budget:
                raise _fail(f"internal: chunk {i} renders {len(prompt)} bytes, over {budget}")
            chunks.append(PlannedChunk(f"chunk-{i:03d}", i, pieces, prompt))
        if len(chunks) > max_chunks:
            raise ChunkError(
                EXIT_CAP,
                "chunk_cap_exceeded",
                f"input needs {len(chunks)} chunks, cap is {max_chunks}",
            )
        coverage = _coverage(chunks, units, expected, grid)
        return Plan(mode, chunks, units, max_bytes, reserve_bytes, max_chunks, coverage)

    # n = 1 is the common path: no preamble, and no budget spent on one (D7, AR-5).
    if fixed + sum(len(p.data) for p in whole.values()) <= budget:
        return finish([[whole[u.idx] for u in units]], [b""], {u.idx: 1 for u in units})

    unit_budget_up = budget - fixed
    if unit_budget_up <= 0:
        raise ChunkError(
            EXIT_TOO_LARGE,
            "fixed_context_too_large",
            f"fixed prompt context is {fixed} bytes, leaving no room under {budget}",
        )

    splittable: dict[int, list[bytes]] = {}
    if oversize == "split-md-h2":
        if split_axis is None:
            if grid:
                raise _fail("oversize split-md-h2 in grid mode needs an explicit split_axis")
            split_axis = "body"  # pack mode has the one axis, as _cmd_plan passes it
        for u in units:
            if u.axis == split_axis and u.path.lower().endswith(".md"):
                parts = split_md_h2(u.content)
                if len(parts) > 1:
                    splittable[u.idx] = parts

    def other_max() -> int:
        if not grid:
            return 0
        return max((len(whole[u.idx].data) for u in units if u.axis != split_axis), default=0)

    # Upward fixed point from "nothing splits": outlines are reserved only for units the current
    # budget would actually split. Reserving them for every multi-section .md up front would
    # reject inputs where nothing needs splitting. The candidate set only grows (a smaller
    # budget splits more), so this terminates, and the final split set is a subset of it.
    p_max = _worst_case_preamble(units, splittable, max_chunks, grid)
    candidates: list[int] = []
    while True:
        unit_budget = unit_budget_up - p_max(candidates)
        if unit_budget <= 0:
            raise ChunkError(
                EXIT_TOO_LARGE,
                "fixed_context_too_large",
                f"fixed context plus worst-case preamble leaves no room under {budget}",
            )
        wanted = {i for i in splittable if len(whole[i].data) > unit_budget - other_max()}
        if wanted <= set(candidates):
            break
        candidates = sorted(set(candidates) | wanted)

    pieces_by_axis: dict[str, list[Piece]] = {a: [] for a in axes}
    split_units: set[int] = set()
    expected = {u.idx: 1 for u in units}
    for u in units:
        cuts = splittable.get(u.idx)
        if cuts is not None and len(whole[u.idx].data) > unit_budget - other_max():
            split_units.add(u.idx)
            expected[u.idx] = len(cuts)
            pieces_by_axis[u.axis] += [
                Piece(u.idx, u.path, u.axis, i, len(cuts), _render(u, c, i, len(cuts)))
                for i, c in enumerate(cuts, 1)
            ]
        else:
            pieces_by_axis[u.axis].append(whole[u.idx])

    if grid:
        ref_bins, tgt_bins = _choose_grid_bins(
            pieces_by_axis["ref"], pieces_by_axis["target"], unit_budget
        )
        groups = [rb + tb for rb in ref_bins for tb in tgt_bins]
    else:
        groups = _pack_bins(pieces_by_axis["body"], unit_budget)
    if len(groups) > max_chunks:
        raise ChunkError(
            EXIT_CAP,
            "chunk_cap_exceeded",
            f"input needs {len(groups)} chunks, cap is {max_chunks}",
        )

    by_idx = {u.idx: u for u in units}
    preambles = [
        _preamble_for(k, len(groups), g, units, by_idx, split_units, grid)
        for k, g in enumerate(groups, 1)
    ]
    return finish(groups, preambles, expected)


def _worst_case_preamble(
    units: list[Unit], splittable: dict[int, list[bytes]], max_chunks: int, grid: bool
) -> Callable[[list[int]], int]:
    """P_max (§4.2): an upper bound on every real preamble, independent of the packing result.

    Digits are rendered at k = n = M. Each of the two path lists is bounded by the full
    inventory (a chunk's lists are subsets of it), by the 8,192 B list cap, and outlines by the
    units that could split. Returns a function of the candidate (possibly split) unit ids."""
    by_idx = {u.idx: u for u in units}
    entries: list[_Entry] = [(u.axis, _label(u.path), "") for u in units]
    full = len(_render_list(entries, grid).encode())
    if full > _LIST_CAP:
        _bounded_list(entries, grid)  # exit 3 when even the collapsed inventory cannot fit
    base = len(_preamble_text(max_chunks, max_chunks, "", "", "").encode())

    def bound(candidates: list[int]) -> int:
        labels = 0
        for i in candidates:
            m = len(splittable[i])
            labels += len(f" (parts {','.join(str(p) for p in range(1, m + 1))}/{m})")
        per_list = max(len("(none)"), min(_LIST_CAP, full + labels))
        outlines = sum(len(_outline_block(by_idx[i]).encode()) for i in candidates)
        return base + 2 * per_list + outlines

    return bound


def _preamble_for(
    k: int,
    n: int,
    pieces: list[Piece],
    units: list[Unit],
    by_idx: dict[int, Unit],
    split_units: set[int],
    grid: bool,
) -> bytes:
    if n == 1:
        return b""
    parts_here: dict[int, list[int]] = {}
    totals: dict[int, int] = {}
    for p in pieces:
        parts_here.setdefault(p.unit, []).append(p.part)
        totals[p.unit] = p.parts
    contains: list[_Entry] = []
    for idx, parts in parts_here.items():
        suffix = ""
        if idx in split_units:
            nums = ",".join(str(x) for x in sorted(parts))
            word = "parts" if len(parts) > 1 else "part"
            suffix = f" ({word} {nums}/{totals[idx]})"
        contains.append((by_idx[idx].axis, _label(by_idx[idx].path), suffix))
    others: list[_Entry] = [(u.axis, _label(u.path), "") for u in units if u.idx not in parts_here]
    outlines = "".join(_outline_block(by_idx[i]) for i in sorted(parts_here) if i in split_units)
    return _preamble_text(
        k, n, _bounded_list(contains, grid), _bounded_list(others, grid), outlines
    ).encode()


def _coverage(
    chunks: list[PlannedChunk], units: list[Unit], expected: dict[int, int], grid: bool
) -> dict[str, Any]:
    """The plan's own coverage proof; any gap is an internal error, never a send."""

    def keys(axis: str | None, c: PlannedChunk) -> list[tuple[int, int]]:
        return [(p.unit, p.part) for p in c.pieces if axis is None or p.axis == axis]

    def want(axis: str | None) -> set[tuple[int, int]]:
        return {
            (u.idx, i)
            for u in units
            if axis is None or u.axis == axis
            for i in range(1, expected[u.idx] + 1)
        }

    if grid:
        seen: dict[tuple[tuple[int, int], tuple[int, int]], int] = {}
        for c in chunks:
            for r in keys("ref", c):
                for t in keys("target", c):
                    seen[(r, t)] = seen.get((r, t), 0) + 1
        total = len(want("ref")) * len(want("target"))
        expected_pairs = {(r, t) for r in want("ref") for t in want("target")}
        if set(seen) != expected_pairs or any(v != 1 for v in seen.values()):
            raise _fail("internal: grid does not cover every pair exactly once")
        return {"pairs": total, "pairs_covered": len(seen), "each_pair_once": True}
    flat = [k for c in chunks for k in keys(None, c)]
    if len(flat) != len(set(flat)) or set(flat) != want(None):
        raise _fail("internal: a piece is missing from, or repeated across, the chunks")
    body = b"".join(p.data for c in chunks for p in c.pieces)
    is_diff = all(u.raw for u in units)
    if is_diff and body != b"".join(u.content for u in units):
        raise _fail("internal: chunk bodies do not concatenate to the input")
    return {"concat_sha256": _sha(body), "equals_input": is_diff}


def build_manifest(
    plan: Plan, *, label: str, input_kind: str, input_sha256: str, template: bytes
) -> dict[str, Any]:
    by_unit: dict[int, list[str]] = {}
    for c in plan.chunks:
        for idx in dict.fromkeys(p.unit for p in c.pieces):
            by_unit.setdefault(idx, []).append(c.id)
    part_counts = {p.unit: p.parts for c in plan.chunks for p in c.pieces}
    return {
        "schema": MANIFEST_SCHEMA,
        "label": label,
        "mode": plan.mode,
        "input_kind": input_kind,
        "max_bytes": plan.max_bytes,
        "reserve_bytes": plan.reserve_bytes,
        "max_chunks": plan.max_chunks,
        "template_sha256": _sha(template),
        "input_sha256": input_sha256,
        "units": [
            {
                "id": u.idx,
                "path": u.path,
                "axis": u.axis,
                "bytes": len(_whole_piece(u).data),
                "sha256": _sha(u.content),
                "whole": part_counts[u.idx] == 1,
                "parts": part_counts[u.idx],
                "chunks": by_unit[u.idx],
            }
            for u in plan.units
        ],
        "chunks": [
            {
                "id": c.id,
                "k": c.k,
                "n": len(plan.chunks),
                "prompt": f"{c.id}.prompt",
                "prompt_bytes": len(c.prompt),
                "prompt_sha256": _sha(c.prompt),
                "units": [
                    {"unit": p.unit, "path": p.path, "axis": p.axis, "part": p.part, "of": p.parts}
                    for p in c.pieces
                ],
            }
            for c in plan.chunks
        ],
        "coverage": plan.coverage,
    }


# --------------------------------------------------------------------------- #
# CLI: markers / plan                                                         #
# --------------------------------------------------------------------------- #


def _read_bytes(path: str, what: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise _fail(f"cannot read {what} {_quote(path)}: {type(exc).__name__}")


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            fh = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with fh:
            fh.write(data)
    except BaseException:
        # The file exists but the caller never recorded it: remove it here so a failed plan
        # leaves nothing that blocks the out-dir rmdir.
        Path(path).unlink(missing_ok=True)
        raise


def _check_out_dir(out_dir: Path) -> None:
    if out_dir.is_symlink() or (out_dir.exists() and not out_dir.is_dir()):
        raise _fail(f"--out-dir {_quote(str(out_dir))} is not a plain directory")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise _fail(f"--out-dir {_quote(str(out_dir))} must not exist or must be empty")


def _write_plan(out_dir: Path, plan: Plan, manifest: dict[str, Any]) -> Path:
    existed = out_dir.exists()
    written: list[Path] = []
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _check_out_dir(out_dir)
        for c in plan.chunks:
            target = out_dir / f"{c.id}.prompt"
            _write_private(target, c.prompt)
            written.append(target)
        target = out_dir / MANIFEST_NAME
        _write_private(target, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
        written.append(target)
        return target
    except (OSError, ChunkError) as exc:
        for path in written:
            path.unlink(missing_ok=True)
        if not existed:
            try:
                out_dir.rmdir()
            except OSError:
                pass
        if isinstance(exc, ChunkError):
            raise
        raise _fail(f"cannot write plan under {_quote(str(out_dir))}: {type(exc).__name__}")


def _cmd_markers(args: argparse.Namespace) -> int:
    nonce = args.nonce or secrets.token_hex(8)
    if not _NONCE_RE.fullmatch(nonce):
        raise _fail("--nonce must be 8 to 64 lowercase hex digits")
    print(json.dumps({"mode": args.mode, "nonce": nonce, **make_markers(args.mode, nonce)}))
    return EXIT_OK


def _cmd_plan(args: argparse.Namespace) -> int:
    grid = args.mode == "grid"
    if grid and (args.diff_file or args.units or not (args.ref_units and args.target_units)):
        raise _fail("grid mode takes --ref-units and --target-units only")
    if not grid and (
        args.ref_units or args.target_units or bool(args.diff_file) == bool(args.units)
    ):
        raise _fail("pack mode takes exactly one of --diff-file or --units")
    if not _NONCE_RE.fullmatch(args.marker_nonce):
        raise _fail("--marker-nonce must be 8 to 64 lowercase hex digits")
    if args.max_bytes <= 0 or not 0 <= args.reserve_bytes < args.max_bytes:
        raise _fail("--max-bytes must be positive and --reserve-bytes in [0, max-bytes)")
    if args.max_chunks <= 0:
        raise _fail("--max-chunks must be positive")
    if args.oversize == "split-md-h2":
        if args.diff_file or (grid and not args.split_axis) or (not grid and args.split_axis):
            raise _fail("--oversize split-md-h2 needs --units, and --split-axis only in grid mode")
    elif args.split_axis:
        raise _fail("--split-axis only applies with --oversize split-md-h2")
    max_chunks, warning = resolve_max_chunks(args.max_chunks, args.max_chunks_override)
    if warning:
        print(warning, file=sys.stderr)
    out_dir = Path(args.out_dir)
    _check_out_dir(out_dir)

    template = _read_bytes(args.template, "template")
    markers = make_markers(args.mode, args.marker_nonce)
    if grid:
        units = read_units(Path(args.ref_units), "ref") + read_units(
            Path(args.target_units), "target"
        )
        units = [Unit(i, u.path, u.axis, u.header, u.content, u.raw) for i, u in enumerate(units)]
        input_kind = "grid"
        input_sha = _sha(
            "".join(f"{u.axis}\0{u.path}\0{_sha(u.content)}\n" for u in units).encode()
        )
    elif args.diff_file:
        canonical = canonical_diff(_read_bytes(args.diff_file, "diff file"))
        units = diff_units(canonical)
        input_kind, input_sha = "diff", _sha(canonical)
    else:
        units = read_units(Path(args.units), "body")
        input_kind = "units"
        input_sha = _sha("".join(f"{u.path}\0{_sha(u.content)}\n" for u in units).encode())

    split_axis = args.split_axis if grid else "body"
    plan = plan_chunks(
        mode=args.mode,
        template=template,
        markers=markers,
        units=units,
        max_bytes=args.max_bytes,
        reserve_bytes=args.reserve_bytes,
        max_chunks=max_chunks,
        oversize=args.oversize,
        split_axis=split_axis,
    )
    manifest = build_manifest(
        plan, label=args.label, input_kind=input_kind, input_sha256=input_sha, template=template
    )
    path = _write_plan(out_dir, plan, manifest)
    print(
        json.dumps(
            {
                "n": len(plan.chunks),
                "mode": plan.mode,
                "max_prompt_bytes": max(len(c.prompt) for c in plan.chunks),
                "manifest": str(path),
            }
        )
    )
    return EXIT_OK


# --------------------------------------------------------------------------- #
# CLI: record-result / verify-run / list-chunks                               #
# --------------------------------------------------------------------------- #


def _load_manifest(path: str) -> dict[str, Any]:
    manifest = json.loads(_read_bytes(path, "manifest"))
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise _fail(f"{_quote(path)} is not a {MANIFEST_SCHEMA} manifest")
    if not isinstance(manifest.get("chunks"), list) or not manifest["chunks"]:
        raise _fail(f"{_quote(path)} lists no chunks")
    return manifest


def _cmd_record_result(args: argparse.Namespace) -> int:
    if args.outcome not in OUTCOMES:
        raise _fail(f"--outcome must be one of {', '.join(OUTCOMES)}")
    prompt = _read_bytes(args.prompt_file, "prompt file")
    record = {
        "chunk_id": args.chunk_id,
        "lane": args.lane,
        "vendor": args.vendor,
        "outcome": args.outcome,
        "detail": args.detail,
        "consumption_status": args.consumption_status,
        # AR-8: hashed from the planned file here, never taken from argv.
        "prompt_sha256": _sha(prompt),
        "prompt_bytes": len(prompt),
    }
    line = (json.dumps(record, sort_keys=True) + "\n").encode()
    try:
        # O_NOFOLLOW refuses a symlink; O_NONBLOCK makes a FIFO fail the open (ENXIO) instead of
        # blocking; fstat refuses anything else that is not a regular file.
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(args.results, flags, 0o600)
        with os.fdopen(fd, "wb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise _fail(f"results path {_quote(args.results)} is not a regular file")
            fh.write(line)
    except OSError as exc:
        raise _fail(f"cannot append to {_quote(args.results)}: {type(exc).__name__}")
    return EXIT_OK


def _read_results(path: str) -> list[dict[str, Any]]:
    records = []
    for lineno, line in enumerate(_read_bytes(path, "results file").decode().splitlines(), 1):
        if not line.strip():
            continue
        rec = json.loads(line)
        if not isinstance(rec, dict):
            raise _fail(f"{_quote(path)} line {lineno} is not a JSON object")
        records.append(rec)
    return records


def verify_results(
    manifest: dict[str, Any], records: list[dict[str, Any]], lane: str, allow_unparseable: bool
) -> dict[str, Any]:
    """The coverage gate. Pure; `ok` is true only if the four problem lists are all empty."""
    ok_outcomes = {"ok", "unparseable"} if allow_unparseable else {"ok"}
    chunks = {c["id"]: c for c in manifest["chunks"]}
    by_id: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        if rec.get("lane") == lane:
            by_id.setdefault(str(rec.get("chunk_id")), []).append(rec)
    missing, duplicate, failed, mismatch = [], [], [], []
    for cid, chunk in chunks.items():
        recs = by_id.get(cid, [])
        if not recs:
            missing.append(cid)
        elif len(recs) > 1:
            duplicate.append(cid)
        else:
            rec = recs[0]
            # Allowlist, not denylist: an accepted record must say the prompt was consumed or that
            # consumption could not be measured. not_consumed, invalid_usage, empty or an
            # unknown value all fail, so a lane loop that mislabels a chunk cannot pass the gate.
            consumed = rec.get("consumption_status") in _CONSUMED_STATUSES
            if rec.get("outcome") not in ok_outcomes or not consumed:
                failed.append(
                    {"id": cid, "outcome": rec.get("outcome"), "detail": rec.get("detail")}
                )
            if rec.get("prompt_sha256") != chunk["prompt_sha256"]:
                mismatch.append(cid)
    unknown = sorted(set(by_id) - set(chunks))
    result: dict[str, Any] = {
        "lane": lane,
        "missing": missing,
        "duplicate": duplicate,
        "failed": failed,
        "sha_mismatch": mismatch,
        "unknown": unknown,
    }
    result["ok"] = not (missing or duplicate or failed or mismatch or unknown)
    return result


def verify_input_coverage(manifest: dict[str, Any], input_bytes: bytes) -> str:
    """Recompute the diff coverage proof from scratch. Returns "" if sound, else the reason."""
    if manifest.get("input_kind") != "diff":
        return "--input is only defined for diff manifests"
    canonical = canonical_diff(input_bytes)
    if _sha(canonical) != manifest.get("input_sha256"):
        return "input does not match the planned input_sha256"
    units = diff_units(canonical)
    entries = manifest["units"]
    if len(entries) != len(units) or any(
        e["path"] != u.path or e["sha256"] != _sha(u.content) for e, u in zip(entries, units)
    ):
        return "manifest units differ from the input's units"
    order = [(p["unit"], p["part"], p["of"]) for c in manifest["chunks"] for p in c["units"]]
    if order != [(u.idx, 1, 1) for u in units]:
        return "chunks do not hold every input unit exactly once, in order"
    if _sha(b"".join(units[i].content for i, _, _ in order)) != _sha(canonical):
        return "chunk bodies do not concatenate to the input"
    return ""


def _cmd_verify_run(args: argparse.Namespace) -> int:
    manifest = _load_manifest(args.manifest)
    result = verify_results(
        manifest, _read_results(args.results), args.lane, args.allow_unparseable
    )
    if args.input:
        reason = verify_input_coverage(manifest, _read_bytes(args.input, "input"))
        if reason:
            result["ok"] = False
            result["coverage"] = reason
    if result.pop("ok"):
        return EXIT_OK
    print(json.dumps(result, sort_keys=True))
    return EXIT_COVERAGE


def _cmd_verify_prompt(args: argparse.Namespace) -> int:
    """Hash a private snapshot of a planned prompt against the manifest (fail closed, exit 1)."""
    manifest = _load_manifest(args.manifest)
    chunk = next((c for c in manifest["chunks"] if c["id"] == args.chunk_id), None)
    if chunk is None:
        raise _fail(f"manifest has no chunk {_quote(args.chunk_id)}")
    if _sha(_read_bytes(args.file, "prompt snapshot")) != chunk["prompt_sha256"]:
        print(f"chunk_logic: prompt for {args.chunk_id} differs from the plan", file=sys.stderr)
        return EXIT_COVERAGE
    return EXIT_OK


def _cmd_list_chunks(args: argparse.Namespace) -> int:
    manifest = _load_manifest(args.manifest)
    base = Path(args.manifest).resolve().parent
    for chunk in manifest["chunks"]:
        name = chunk.get("prompt", "")
        if not _PROMPT_NAME_RE.fullmatch(str(name)) or not re.fullmatch(
            r"chunk-[0-9]+", chunk["id"]
        ):
            raise _fail(f"manifest chunk {_quote(str(chunk.get('id')))} has an unsafe name")
        print(f"{chunk['id']}\t{base / name}")
    return EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Chunked cross-vendor review primitive (#2014).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("markers", help="print the per-run marker set as one JSON line")
    p.add_argument("--mode", choices=("pack", "grid"), required=True)
    p.add_argument("--nonce", default="")
    p.set_defaults(func=_cmd_markers)

    p = sub.add_parser("plan", help="plan byte-bounded chunks and write prompts + manifest")
    p.add_argument("--mode", choices=("pack", "grid"), required=True)
    p.add_argument("--template", required=True)
    p.add_argument("--marker-nonce", required=True)
    p.add_argument("--max-bytes", type=int, required=True)
    p.add_argument("--reserve-bytes", type=int, default=0)
    p.add_argument("--max-chunks", type=int, required=True, help="the reviewed cap")
    p.add_argument(
        "--max-chunks-override",
        default="",
        help="raw env value; lower-only (#1718 D3), ignored with a warning otherwise",
    )
    p.add_argument("--out-dir", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--oversize", choices=("fail", "split-md-h2"), default="fail")
    p.add_argument("--split-axis", choices=("ref", "target"), default=None)
    p.add_argument("--diff-file", default="")
    p.add_argument("--units", default="")
    p.add_argument("--ref-units", default="")
    p.add_argument("--target-units", default="")
    p.set_defaults(func=_cmd_plan)

    p = sub.add_parser("record-result", help="append one per-chunk outcome record")
    p.add_argument("--results", required=True)
    p.add_argument("--chunk-id", required=True)
    p.add_argument("--lane", required=True)
    p.add_argument("--vendor", required=True)
    p.add_argument("--outcome", required=True)
    p.add_argument("--detail", default="")
    p.add_argument("--prompt-file", required=True)
    p.add_argument("--consumption-status", default="")
    # AR-8: accepted and discarded, so a caller that still passes a hash cannot choose what is
    # recorded. The record always carries the hash of --prompt-file.
    p.add_argument("--prompt-sha256", default="", help=argparse.SUPPRESS)
    p.set_defaults(func=_cmd_record_result)

    p = sub.add_parser("verify-run", help="fail-closed coverage gate for one lane")
    p.add_argument("--manifest", required=True)
    p.add_argument("--results", required=True)
    p.add_argument("--lane", required=True)
    p.add_argument("--allow-unparseable", action="store_true")
    p.add_argument("--input", default="")
    p.set_defaults(func=_cmd_verify_run)

    p = sub.add_parser("verify-prompt", help="check a prompt snapshot against the manifest hash")
    p.add_argument("--manifest", required=True)
    p.add_argument("--chunk-id", required=True)
    p.add_argument("--file", required=True)
    p.set_defaults(func=_cmd_verify_prompt)

    p = sub.add_parser("list-chunks", help="print '<id><TAB><prompt path>' per chunk")
    p.add_argument("--manifest", required=True)
    p.set_defaults(func=_cmd_list_chunks)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except ChunkError as exc:
        print(f"chunk_logic: {exc.kind}: {exc}", file=sys.stderr)
        return exc.code
    except Exception as exc:  # fail closed: a crash is never a pass
        print(
            f"chunk_logic: chunk_plan_failed: internal error ({type(exc).__name__})",
            file=sys.stderr,
        )
        return EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
