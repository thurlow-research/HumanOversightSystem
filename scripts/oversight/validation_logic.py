#!/usr/bin/env python3
"""validation_logic.py — dedup fingerprinting + verdict aggregation for the
cross-vendor validation scripts (SPEC-334 / Issue #334).

`scripts/framework/validate_agents.sh` and `scripts/framework/validate_scripts.sh`
both finalized their review verdict and recorded ledger dispositions with inline
`python3 - <<PYEOF` heredocs. Heredoc Python cannot be unit-tested, linted, or
imported. Per policy #314 (prefer Python for logic, shell for launch) this module
extracts that logic into named, importable, unit-testable functions, shared by
both scripts.

ARCHITECT BINDINGS (SPEC-334):
  1. New module at scripts/oversight/validation_logic.py.
  2. Canonical 7-rank severity ordering from validate_agents.sh:
       critical > high > blocking > warning > medium > low > none
     critical/high are NOT collapsed to blocking (that collapse was the
     validate_scripts.sh bug being fixed).
  3. The shell owns the pass cap. compute_verdict returns new_blocking_count;
     the shell enforces the count and the exit code. The CLI emits process exit
     codes ONLY for operational failure (bad args, unreadable output) — never
     for verdict logic.
  4. --record is unified: both scripts delegate ledger-entry writes to this
     module's `record` subcommand. --reset stays in the shell.
  5. The fingerprint checks BOTH `category` (agy) AND `type` (codex), preferring
     whichever is present (AC-2).
  6. One string-aware brace extractor serves every caller. The shell extractor
     this binding named was removed; `extract_json_objects` is the sole
     implementation (#2062).
  7. No-blocks-parsed behavior is flag-controlled (--strict-empty): set → "error"
     verdict; unset → "approve"/exit 0. Default OFF, but this default is a pure
     module-API fallback, not something any caller currently relies on: every
     production caller passes --strict-empty explicitly — validate_agents.sh,
     validate_scripts.sh (since #669, itself a fail-open fix), validate_self.sh
     (since #1362), and run_second_review.sh (#1737: its own $OUTFILE always
     carries reviewer sections, populated or SKIPPED, so zero extractable
     blocks there means a reviewer answered and we failed to read it, which
     must default to "error", not silently to "approve"). #1737 was the last
     caller not passing the flag; the unset default has had no remaining
     production caller since that fix landed.
  8. Stdlib only; never sources config.sh; the logic functions perform no
     subprocess/network I/O. The only file I/O is reading the ledger (an input
     to the verdict) and the dedicated ledger append in record_ledger_entry; the
     output-file read/write lives in the CLI shim.

PURITY: extract_json_objects and fingerprint are pure (value in, value out).
compute_verdict reads the ledger path (its defined input). record_ledger_entry
appends exactly one ledger line (its defined operation). No other side effects.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import stat
import sys
from collections.abc import Collection
from datetime import datetime, timezone

# Canonical severity ordering (binding 2). Lower index = more severe. Applied to
# BOTH scripts; critical/high are never collapsed to blocking.
SEVERITIES = ["critical", "high", "blocking", "warning", "medium", "low", "none"]

# Severities that count as a blocking finding for verdict purposes.
BLOCKING_SEVERITIES = ("critical", "high", "blocking")

# A reviewer block carrying this verdict (e.g. agy/codex timed out and emitted
# {"verdict":"error","findings":[]}) is an operational FAILURE to review, not a
# clean pass. It counts as a blocking finding and is never dedup-silenced — a
# timeout has no stable fingerprint and must always gate (fail-closed, #670).
ERROR_VERDICT = "error"
_KNOWN_VERDICTS = ("approve", "request_changes", ERROR_VERDICT)

# Verdict ordering for the pre-PR pipeline ratchet (higher = more blocking).
# `run_second_review.sh` runs `second_review_logic.py aggregate` (which rewrites
# `verdict: pending` → e.g. `approve`) BEFORE `validation_logic.py process`. When
# `process` re-keys the verdict it must be free to UPGRADE the file (this step's
# ledger-aware compute can raise an approve to request_changes — e.g. a #670
# error block, or a reviewer that returned {"verdict":"approve"} alongside a
# critical finding) but must NEVER DOWNGRADE a blocking verdict already written
# to approve (#683). Unknown verdicts rank below approve so a known computed
# verdict wins rather than an unrecognized string sticking. (The aggregate step
# is itself ledger-aware for JSON sections since #2036, so a request_changes whose
# every blocking finding is ledgered is already approve before this ratchet runs.)
_VERDICT_RANK = {
    "pending": 0,
    "skipped": 0,
    "approve": 1,
    "unparseable": 2,
    "request_changes": 3,
    "error": 4,
}


def _verdict_rank(verdict: str) -> int:
    return _VERDICT_RANK.get(str(verdict).strip().lower(), -1)


def _severity_rank(severity: str) -> int:
    """Rank a severity by the canonical ordering (lower index = more severe).
    Unknown severities rank least-severe so they never mask a known one."""
    try:
        return SEVERITIES.index(str(severity).strip().lower())
    except ValueError:
        return len(SEVERITIES)


# ── JSON extraction (binding 6) ───────────────────────────────────────────────
class DuplicateKeyError(ValueError):
    """A JSON object repeated a key. `json.loads` keeps the LAST duplicate, so a
    reviewer-authored `{"verdict":"request_changes","verdict":"approve"}` would
    silently read as approve (#2062); the strict loader refuses it instead."""


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise DuplicateKeyError(f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def loads_strict(s: str):
    """`json.loads` that raises DuplicateKeyError on a repeated key at any depth."""
    return json.loads(s, object_pairs_hook=_reject_duplicate_keys)


_REVIEW_KEYS = frozenset({"verdict", "findings", "attacks"})

# A quoted token followed by `:` — in valid JSON that can only be an object KEY
# (a `"` inside a string value is escaped and consumed by the `\\.` branch). The
# {1,64} bound keeps the match linear. Candidates are decoded before comparing, so
# an escaped spelling such as "verdict" is caught too (#2062 C2).
REVIEW_KEY_RE = re.compile(r'"((?:[^"\\\n]|\\.){1,64})"\s*:')

# Work budget for _scan: every character step of every inner brace walk counts.
_SCAN_BUDGET_MIN = 1_000_000
_SCAN_BUDGET_PER_CHAR = 64


def _is_review_dict(obj) -> bool:
    """The single reviewer-shape predicate: a dict carrying verdict, findings or
    attacks. Equals second_review_logic._is_review_shaped."""
    return isinstance(obj, dict) and not _REVIEW_KEYS.isdisjoint(obj)


def _first_review_key_offset(residue: str) -> int | None:
    """Offset of the first decoded review key in `residue`, else None."""
    for m in REVIEW_KEY_RE.finditer(residue):
        try:
            decoded = json.loads('"' + m.group(1) + '"')
        except ValueError:
            continue
        if decoded.casefold() in _REVIEW_KEYS:
            return m.start()
    return None


def _has_nested_review(block: dict) -> bool:
    """True if a review-shaped dict sits anywhere below the top level of `block`.
    Iterative (explicit stack): attacker-controlled depth must not recurse."""
    stack = [v for v in block.values()]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if _is_review_dict(item):
                return True
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return False


def _scan(text: str) -> tuple[list[dict], str | None]:
    """One pass over the whole of `text` (fences are ignored; a fence's content
    is a substring, so every fenced object is visited exactly once).

    Returns (accepted review blocks in text order, failure reason or None). The
    reason is set when review-shaped text exists that the extractor did not read:
    an unparseable/duplicate-key/truncated review candidate or one wrapped in a
    non-review object (residue still carries a decoded review key), a review
    nested inside an accepted block, or an exhausted work budget (#2062)."""
    n = len(text)
    budget = max(_SCAN_BUDGET_MIN, _SCAN_BUDGET_PER_CHAR * n)
    steps = 0
    spans: list[tuple[int, int, dict]] = []
    budget_ok = True
    i = 0
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        end = min(n, i + (budget - steps))
        depth, in_str, esc, j = 0, False, False, i
        closed = False
        while j < end:
            c = text[j]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    closed = True
                    break
            j += 1
        if closed:
            steps += j - i + 1
            try:
                obj = loads_strict(text[i : j + 1])
            except (ValueError, RecursionError):
                obj = None
            if isinstance(obj, dict):
                spans.append((i, j + 1, obj))
            i = j + 1
        elif end < n:
            budget_ok = False  # budget exhausted mid-walk
            break
        else:
            steps += j - i
            i += 1  # unbalanced to EOF: a stray `{` must not hide what follows

    accepted = [(a, b, o) for a, b, o in spans if _is_review_dict(o)]
    blocks = [o for _, _, o in accepted]
    if not budget_ok:
        return blocks, "scan-budget-exceeded"

    residue_parts: list[str] = []
    pos = 0
    for a, b, _ in accepted:
        residue_parts.append(text[pos:a])
        residue_parts.append(" " * (b - a))  # same length: offsets stay valid
        pos = b
    residue_parts.append(text[pos:])
    hit = _first_review_key_offset("".join(residue_parts))
    if hit is not None:
        return blocks, f"unreadable-review-candidate at offset {hit}"

    for a, _, o in accepted:
        if _has_nested_review(o):
            return blocks, f"nested-review-object at offset {a}"
    return blocks, None


def review_text_unreadable(text: str) -> bool:
    """True if `text` holds review-shaped content the extractor could not read."""
    return _scan(text)[1] is not None


def extract_json_objects(text: str) -> list[dict]:
    """Extract reviewer JSON blocks from `text`, failing closed (#2062).

    Scans the whole text once (fences are not special) and returns every balanced
    object that strictly parses (no duplicate keys at any depth) and is
    review-shaped (has verdict, findings or attacks). Review-shaped text that was
    NOT read this way — truncated, unparseable, duplicate-keyed, inside a
    non-review wrapper object, nested inside an accepted block, or beyond the work
    budget — appends exactly one synthetic
    `{"verdict": "error", "findings": [], "extraction_error": <reason>}` block,
    which compute_verdict counts as one NEW, unsilenceable blocking finding. The
    reason carries a character offset only, never reviewer text (CWE-117).

    This is the sole extractor: the shell extractor binding 6 once named was
    removed."""
    blocks, reason = _scan(text)
    if reason is not None:
        blocks.append(
            {"verdict": ERROR_VERDICT, "findings": [], "extraction_error": f"{reason} (#2062)"}
        )
    return blocks


# ── Fingerprinting (binding 5) ────────────────────────────────────────────────
def _safe_items(block: dict, key: str) -> list:
    """`block[key]` coerced to a list, tolerating `None`/a non-list value
    (security review, #1737 Low): a reviewer block's `findings`/`attacks` is
    attacker-influenceable input, and `block.get(key, [])` does NOT fall back
    to `[]` when the key is present with value `None` (the default is only
    used when the key is ABSENT) — `None + []` then raises TypeError one line
    later. Fails closed to an empty list rather than raising."""
    items = block.get(key)
    return items if isinstance(items, list) else []


def _item_severity(item: object) -> str | None:
    """Normalized severity of a finding, or None if it has no valid one (#2084 F2)."""
    if not isinstance(item, dict) or "severity" not in item:
        return None
    raw = item["severity"]
    if not isinstance(raw, str):
        return None
    sev = raw.strip().lower()
    return sev if sev in SEVERITIES else None


def _files_of(obj: dict) -> list[str]:
    """Files for a finding (`files` list, or a singular `file`), sorted."""
    files = obj.get("files")
    if not files:
        single = obj.get("file")
        files = [single] if single else []
    return sorted(files)


_CWE_RE = re.compile(r"^cwe[-_ ]?(\d+)\b")
_CWE_CANON_RE = re.compile(r"^cwe-\d+$")
_SUMMARY_KEYS = ("finding", "title", "description", "why")
_SUMMARY_MAX = 160
# Bounds on the stderr silenced-findings report (CWE-400): fingerprints embed
# reviewer-supplied file paths and the entry count is reviewer-influenced.
_REPORT_FP_MAX = 200
_REPORT_MAX_ENTRIES = 50


def _normalize_class(cls) -> str:
    """Canonical form of a finding class, so the SAME class written two ways
    produces ONE fingerprint. Trims and casefolds, and canonicalises a CWE id to
    `cwe-<digits>` (codex writes "CWE-703", a `--record` caller may type
    "cwe-703" or "CWE-703: Improper Check"). Applied identically on the finding
    side and the ledger side, so AC-2's match property is preserved (#1770)."""
    s = str(cls or "").strip().casefold()
    m = _CWE_RE.match(s)
    # int() drops leading zeros so "CWE-0703" and "CWE-703" are one class.
    return f"cwe-{int(m.group(1))}" if m else s


def _safe_log(value) -> str:
    """Neutralise control characters before interpolating a value into a log or
    confirmation line (CWE-117). `--class`/`--files` can carry reviewer-emitted
    text, which is influenceable by the diff under review, so a newline or ANSI
    escape in it could forge an extra log line. The ledger write itself is
    already safe — `record_ledger_entry` goes through `json.dumps`."""
    return "".join(ch if ch.isprintable() else repr(ch)[1:-1] for ch in str(value))


def _class_of_finding(finding: dict) -> str:
    """Finding class: the reviewer-supplied taxonomy slot this fingerprint keys
    on. Precedence `category` (agy) → `type` → `cwe` (codex), first non-empty
    wins, normalised by `_normalize_class`.

    `cwe` is in this chain because it is what `run_second_review.sh` ACTUALLY
    sends in the codex schema — the earlier contract here named a `type` field
    no caller in this repository ever populated, so the class resolved to "" for
    every finding the script could produce and the fingerprint silently collapsed
    to file granularity (#1770). `type` is retained ahead of `cwe` for any
    producer that does send it. `tests/oversight/test_ledger_class_linkage.py`
    pins this chain against the schemas the script really sends, so the same
    drift cannot recur silently.

    A class sourced from the `cwe` field (i.e. `category` and `type` are both
    empty) must normalise to canonical `cwe-<digits>`; anything else — the
    placeholder `CWE-XXX`, `CWE-N/A`, `n/a`, a bare `79` — resolves to "" so
    `_is_degenerate` treats the finding as unsilenceable and it always counts as
    NEW blocking. Without this, `CWE-XXX` was a live, file-wide collision key
    that one `filed:#N` disposition could use to silence unrelated findings
    (#1799). `category`/`type` are free-form taxonomy slots and are not
    constrained here."""
    explicit = finding.get("category") or finding.get("type")
    if explicit:
        return _normalize_class(explicit)
    cls = _normalize_class(finding.get("cwe") or "")
    return cls if _CWE_CANON_RE.match(cls) else ""


def fingerprint(finding: dict) -> str:
    """Stable dedup key for a finding: a string derived from
    (sorted files, finding-class). agy uses `category`, codex uses `type`; either
    is the class (binding 5, AC-2). Returned as a deterministic JSON string so the
    value is trivially comparable and serializable."""
    return json.dumps([_files_of(finding), _class_of_finding(finding)], sort_keys=True)


def _ledger_fingerprint(entry: dict) -> str:
    """Fingerprint of a ledger entry, built with the SAME rule as `fingerprint`
    so AC-2 holds: a recorded entry whose `class` equals a finding's category/type
    (and same files) produces an equal key."""
    return json.dumps([_files_of(entry), _normalize_class(entry.get("class", ""))], sort_keys=True)


# Dispositions that RESOLVE a finding and may therefore silence a re-surfaced
# copy of it. Only `fixed` and `filed:#<issue>` mark a finding as dealt with;
# `noise`/`residual` (and any unknown/empty value) merely record that a finding
# was SEEN, not that it was resolved, so they must NEVER silence a later blocking
# finding with the same fingerprint (#983). Fail-closed: unknown ⇒ not resolving.
_FILED_RE = re.compile(r"^filed:#\d+$")


def _is_resolving(disposition) -> bool:
    """True only for `fixed` or `filed:#<issue>` — the dispositions that mark a
    finding RESOLVED. Everything else (`noise`, `residual`, unknown, empty)
    returns False so it can never dedup-silence a blocking finding (#983)."""
    d = str(disposition or "").strip().lower()
    return d == "fixed" or bool(_FILED_RE.match(d))


def _is_degenerate(files: list[str], cls: str) -> bool:
    """A fingerprint with NO class is degenerate. A degenerate key can neither
    silence nor be silenced — fail-closed, mirroring the #670 no-stable-
    fingerprint rule for reviewer-error blocks.

    #983 scoped this to file-less AND class-less (the key `[[], ""]`). That was
    under-scoped: a class-less entry WITH files collapses to `[[<file>], ""]`,
    which matches every finding on that file whatever its class, so one
    `filed:#N` disposition silenced materially different findings — a different
    CWE, a different line, a different lens (#1770). Keying on the class alone
    covers both: the #983 case has no class either.

    `files` is retained in the signature because both call sites already compute
    it and a future rule may need it; an empty `files` with a real class is NOT
    degenerate, and stays silence-able exactly as before."""
    return not cls


def is_ledger_resolved(item, seen: set[str]) -> bool:
    """True iff `item` is a finding already RESOLVED in the ledger: a dict with a
    non-degenerate fingerprint that is in `seen` (the set `load_ledger` returns,
    which holds resolving dispositions only). Same predicate `compute_verdict`
    uses to decide a blocking finding is not NEW, exposed so
    `second_review_logic.py aggregate` agrees with it (#2036)."""
    if not isinstance(item, dict):
        return False
    if _is_degenerate(_files_of(item), _class_of_finding(item)):
        return False
    return fingerprint(item) in seen


# Cap for a report or ledger read (#2502). The largest real second-review report
# is ~18 KB; 4 MiB leaves two orders of magnitude of headroom.
MAX_READ_BYTES = 4 * 1024 * 1024


class UnsafeReadError(OSError):
    """A governance file is not a plain, bounded, regular file (#2502)."""


def open_dir_nofollow(root: str, components: Collection[str]) -> int:
    """Open `root`, then each of `components` in turn, as a directory fd with
    O_NOFOLLOW relative to its parent fd, and return the final fd (the caller
    closes it). A symlinked or non-directory component raises UnsafeReadError
    naming that component (CWE-59/CWE-367: every check is atomic with its open, and
    reads through the returned fd cannot be redirected by a later swap). A missing
    component raises FileNotFoundError; any other failure raises OSError. `root`
    itself is the caller's trusted anchor and is opened normally (#2502)."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
    fd = os.open(root, flags)
    try:
        for name in components:
            try:
                child = os.open(name, flags | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise UnsafeReadError(f"{name}: not a plain directory (symlink?)") from None
                raise
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_regular_text(
    path: str, max_bytes: int = MAX_READ_BYTES, *, dir_fd: int | None = None
) -> str:
    """Read a UTF-8 text file that must be a regular file no larger than
    `max_bytes` (#2502, CWE-59/CWE-400). The single safe-read for report and
    ledger inputs. Returns universal-newline text (\\r\\n and \\r become \\n,
    as text-mode open() did); U+2028 and other separators are left alone.

    Opens O_NOFOLLOW (a symlinked final component raises ELOOP) and O_NONBLOCK (a
    FIFO with no writer cannot hang open), then fstat's the descriptor and
    requires a regular file, so the check and the read cannot be raced apart.
    Anything over the cap is refused, not truncated. A missing file raises
    FileNotFoundError; every other failure raises OSError (UnsafeReadError for
    non-regular/oversize) or UnicodeDecodeError. Error text never carries file
    contents. With `dir_fd`, `path` is resolved relative to that held directory fd
    (see `open_dir_nofollow`); without it, symlinked parent directories are the
    caller's concern."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dir_fd)
    try:
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode):
            raise IsADirectoryError(errno.EISDIR, "is a directory", os.path.basename(path))
        if not stat.S_ISREG(st.st_mode):
            raise UnsafeReadError(f"{os.path.basename(path)}: not a regular file")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise UnsafeReadError(f"{os.path.basename(path)}: larger than {max_bytes} bytes")
            chunks.append(chunk)
    finally:
        os.close(fd)
    text = b"".join(chunks).decode("utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def load_ledger(ledger_path: str, *, dir_fd: int | None = None) -> set[str]:
    """Read a JSONL ledger and return the set of SILENCING fingerprints. Tolerates
    a missing file (empty set) and malformed lines (skipped). (Spec R1.) Every
    other read failure (symlink, FIFO, directory, oversize, any OSError) raises,
    so callers fail closed (#2502; see `read_regular_text`). With `dir_fd`,
    `ledger_path` is a name relative to that held directory fd.

    Only entries with a RESOLVING disposition (`fixed`/`filed:#N`) and a non-
    degenerate fingerprint contribute a silencing key: a `noise`/`residual` or
    class-less/file-less entry records that a finding was seen but must not
    silence a later, materially different blocking finding (#983)."""
    seen: set[str] = set()
    try:
        text = read_regular_text(ledger_path, dir_fd=dir_fd)
    except FileNotFoundError:
        return seen
    # read_regular_text already gave universal newlines; split("\n"), not
    # splitlines(), so U+2028 and other separators do not split a line.
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            continue
        if not _is_resolving(entry.get("disposition", "")):
            continue
        # Normalize BEFORE the degeneracy check, with the same rule
        # `_ledger_fingerprint` uses below. Checking the raw value here
        # while hashing the normalized one let a whitespace-only class
        # ("   ") pass as non-degenerate and then store the degenerate
        # key `[[<file>], ""]` — reintroducing the exact file-granular
        # silencing this fix removes, for any consumer without its own
        # finding-side degenerate check (`run_panel.sh` is one). The
        # invariant has to hold here, not only at `_cmd_record`: the
        # ledger is a committed, append-only baseline that is also
        # hand-edited and written directly via `record_ledger_entry`.
        if _is_degenerate(_files_of(entry), _normalize_class(entry.get("class", ""))):
            continue
        seen.add(_ledger_fingerprint(entry))
    return seen


def _summarize(item: dict) -> str:
    """One-line summary of a finding for the silenced-findings report (#1799):
    first non-empty string among `_SUMMARY_KEYS`, whitespace collapsed, capped at
    `_SUMMARY_MAX` chars with a trailing ellipsis when truncated."""
    for key in _SUMMARY_KEYS:
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            text = " ".join(val.split())
            return text if len(text) <= _SUMMARY_MAX else text[:_SUMMARY_MAX] + "…"
    return ""


# ── Verdict aggregation (bindings 2, 3, 7) ────────────────────────────────────
def compute_verdict(
    findings: list[dict],
    ledger_path: str,
    *,
    strict_empty: bool = False,
) -> dict:
    """Aggregate the verdict across parsed reviewer blocks.

    `findings` is the list of parsed reviewer JSON blocks (as returned by
    extract_json_objects); each block has a `findings` and/or `attacks` list,
    and may carry a block-level `verdict`. A block whose verdict is "error" (a
    reviewer that timed out / failed to review) counts as one NEW blocking
    finding so the aggregate fails closed rather than silently approving (#670).
    Likewise (#2032), one NEW blocking finding is counted for a malformed block
    (`findings`/`attacks` present but not a list, or a present `verdict` that is
    not approve/request_changes/error) and for a basis-less `request_changes`
    block: one with no dict entry in findings+attacks whose `severity` is a
    string naming a known severity (a placeholder like `{}` is not a basis), and
    (#2084 F2) for a block with any entry whose severity is missing, not a
    string, or not in `SEVERITIES` (`synthetic:malformed-severity`).
    `request_changes` blocks with such a finding keep fingerprint/ledger
    semantics. The ledger at `ledger_path` supplies the seen-fingerprint set.

    Returns {verdict, highest_severity, blocking_count, new_blocking_count,
    dedup_count, silenced}. `silenced` lists one {fingerprint, severity, summary}
    per blocking finding counted in `dedup_count`, so the audit trail records
    WHICH finding the ledger suppressed (#1799). Does NOT decide pass/fail exit
    codes and does NOT read the pass counter — the shell owns the cap (binding 3).

    Delegates to `compute_verdict_from_set`; the ledger is the only input it adds
    (#2084)."""
    seen = load_ledger(ledger_path)
    result = compute_verdict_from_set(findings, seen, strict_empty=strict_empty)
    del result["new_blocking"]
    del result["nonblocking_count"]
    return result


def compute_verdict_from_set(
    blocks: list[dict],
    seen: Collection[str],
    *,
    strict_empty: bool = False,
) -> dict:
    """The set-based core of `compute_verdict` (#2084): same rules, but the
    resolving-fingerprint set is passed in instead of read from a ledger file.

    Returns the six `compute_verdict` keys followed by `new_blocking` (one
    {fingerprint, severity, summary} per NEW blocking finding; a synthetic one has
    fingerprint None and summary `synthetic:<kind>`, where kind is
    extraction-error, vendor-error, malformed, basis-less or, for a block with a
    severity-invalid entry (#2084 F2), malformed-severity) and `nonblocking_count`
    (items with a valid, non-blocking severity). `seen` is used only through
    `in`."""
    findings = blocks
    highest = "none"
    blocking_count = 0
    new_blocking_count = 0
    silenced: list[dict] = []
    new_blocking: list[dict] = []
    nonblocking_count = 0

    for block in findings:
        has_verdict = "verdict" in block
        block_verdict = str(block.get("verdict", "")).strip().lower()
        synthetic_blocking = False
        items = _safe_items(block, "findings") + _safe_items(block, "attacks")
        # A reviewer that failed to review (timeout → verdict "error") is a
        # blocking signal in its own right, regardless of its (empty) findings.
        # It always counts as NEW blocking: an operational failure has no stable
        # fingerprint to dedup against, so it must never be silenced (#670).
        if block_verdict == ERROR_VERDICT:
            synthetic_blocking = True
        else:
            # Fail closed on a block whose own verdict is not backed by usable
            # findings (#2032). `_safe_items` below coerces malformed values to
            # `[]`, so without this a `{"verdict":"request_changes",
            # "findings":null}` block aggregated to approve with zero blocking
            # findings. At most ONE synthetic finding per block; malformed takes
            # precedence. Like #670 it has no fingerprint, so it is always NEW.
            #  - malformed: `findings`/`attacks` present but not a list, or a
            #    present `verdict` outside approve/request_changes/error. An
            #    ABSENT verdict is legitimate (verdict-less findings blocks).
            #  - basis-less request_changes: no entry in findings+attacks with a
            #    valid `_item_severity`. `{}`, `{"severity":"Major"}` and
            #    `{"severity":["high"]}` are placeholders, not a basis. An
            #    explicit low/medium finding IS a basis (severity-keyed design;
            #    ADR-2033 AD-8 shape).
            #  - malformed-severity (#2084 F2, CWE-20): any entry in
            #    findings+attacks whose severity is missing, not a str, or not in
            #    SEVERITIES (a non-dict entry included), whatever the block's
            #    verdict. Otherwise one valid finding would give a block a basis
            #    and let a `major` sibling pass unseen. Lowest precedence.
            # request_changes blocks WITH dict findings keep fingerprint/ledger
            # semantics (convergence below); the `routed_from_verdict` audit
            # field is deliberately ignored (ADR-2033 AD-8).
            malformed = (
                ("findings" in block and not isinstance(block["findings"], list))
                or ("attacks" in block and not isinstance(block["attacks"], list))
                or (has_verdict and block_verdict not in _KNOWN_VERDICTS)
            )
            basis_less = block_verdict == "request_changes" and not any(
                _item_severity(i) is not None for i in items
            )
            bad_severity = any(_item_severity(i) is None for i in items)
            synthetic_blocking = malformed or basis_less or bad_severity
        if synthetic_blocking:
            blocking_count += 1
            new_blocking_count += 1
            if block_verdict == ERROR_VERDICT:
                kind = "extraction-error" if "extraction_error" in block else "vendor-error"
            elif malformed:
                kind = "malformed"
            elif basis_less:
                kind = "basis-less"
            else:
                kind = "malformed-severity"
            new_blocking.append(
                {"fingerprint": None, "severity": "blocking", "summary": f"synthetic:{kind}"}
            )
            if SEVERITIES.index("blocking") < SEVERITIES.index(highest):
                highest = "blocking"

        # `findings`/`attacks` may be `null`, a non-list, or contain non-dict
        # entries (#1737 Low); `_safe_items` coerces the former to `[]`. A
        # severity-invalid item contributes nothing in this loop, because its
        # block already carries one unsilenceable `malformed-severity` synthetic
        # (#2084 F2, CWE-20).
        for item in items:
            sev = _item_severity(item)
            if sev is None:
                continue
            if SEVERITIES.index(sev) < SEVERITIES.index(highest):
                highest = sev
            if sev in BLOCKING_SEVERITIES:
                blocking_count += 1
                # A degenerate (file-less, class-less) finding has no stable
                # fingerprint to dedup against, so it always counts as NEW —
                # never silenced by a `[[], ""]` ledger key (#983, cf. #670).
                if (
                    _is_degenerate(_files_of(item), _class_of_finding(item))
                    or fingerprint(item) not in seen
                ):
                    new_blocking_count += 1
                    new_blocking.append(
                        {
                            "fingerprint": fingerprint(item),
                            "severity": sev,
                            "summary": _summarize(item),
                        }
                    )
                else:
                    silenced.append(
                        {
                            "fingerprint": fingerprint(item),
                            "severity": sev,
                            "summary": _summarize(item),
                        }
                    )
            else:
                nonblocking_count += 1

    # Verdict keyed on NEW (un-ledgered) blocking findings: convergence is "zero
    # non-noise", not zero findings (external review is non-deterministic).
    if not findings:
        verdict = "error" if strict_empty else "approve"
    elif new_blocking_count > 0:
        verdict = "request_changes"
    else:
        verdict = "approve"

    return {
        "verdict": verdict,
        "highest_severity": highest,
        "blocking_count": blocking_count,
        "new_blocking_count": new_blocking_count,
        "dedup_count": blocking_count - new_blocking_count,
        "silenced": silenced,
        "new_blocking": new_blocking,
        "nonblocking_count": nonblocking_count,
    }


# ── Ledger write (binding 4) ──────────────────────────────────────────────────
def record_ledger_entry(finding: dict, ledger_path: str) -> None:
    """Append exactly one JSONL disposition entry to the ledger. `finding` carries
    `files` (list), `class`, and `disposition`. The timestamp matches the bash
    `date -u +%Y-%m-%dT%H:%M:%SZ` both scripts produced. Append-only — never
    rewrites or truncates the ledger."""
    entry = {
        "files": list(finding.get("files", [])),
        "class": finding.get("class", ""),
        "disposition": finding.get("disposition", ""),
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with open(ledger_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


# ── CLI shim ──────────────────────────────────────────────────────────────────
def _cmd_process(args: argparse.Namespace) -> int:
    """Read the output file, compute the verdict, rewrite the four header lines in
    place. Exit 0 regardless of verdict (binding 3 — the shell decides pass/fail)."""
    try:
        with open(args.file, encoding="utf-8") as fh:
            content = fh.read()
    except Exception:
        # The shell's own guards handle a missing/unreadable output file.
        return 0

    # Security review (#1737 Low, same treatment as second_review_logic.py's
    # _cmd_aggregate — the two are a defence-in-depth pair): an unexpected
    # exception computing the verdict (a malformed-shape this function's own
    # guards don't cover, or any other future bug) must not leave the
    # artifact at whatever verdict it already had — most commonly its
    # `verdict: pending` starting default for validate_agents.sh/
    # validate_scripts.sh/validate_self.sh, which call this directly with no
    # prior aggregate step. Write a deterministic `error` verdict instead of
    # relying on the caller's `set -e` to fail closed only by accident.
    try:
        blocks = extract_json_objects(content)
        result = compute_verdict(blocks, args.ledger, strict_empty=args.strict_empty)
    except Exception as exc:
        new_content = re.sub(
            r"^verdict: \S+$", f"verdict: {ERROR_VERDICT}", content, count=1, flags=re.M
        )
        with open(args.file, "w", encoding="utf-8") as fh:
            fh.write(new_content)
        print(
            f"validation_logic process: FAILED — {type(exc).__name__}: {exc}; "
            f"wrote verdict: {ERROR_VERDICT} rather than leaving the prior verdict",
            file=sys.stderr,
        )
        return 0

    for block in blocks:
        if "extraction_error" in block:
            print(
                f"validation_logic process: reviewer text not fully readable — "
                f"{_safe_log(block['extraction_error'])}",
                file=sys.stderr,
            )

    verdict = result["verdict"]
    highest = result["highest_severity"]
    blocking = result["blocking_count"]
    new_blocking = result["new_blocking_count"]

    # RATCHET against the verdict/severity already in the file. In the pre-PR
    # pipeline, `second_review_logic.py aggregate` has ALREADY rewritten the
    # header away from its `pending`/`none`/`0` defaults before we run, so
    # anchoring the rewrite on those literals (as this did) matched nothing and
    # silently dropped this step's ledger-aware verdict on the floor — a reviewer
    # returning {"verdict":"approve"} alongside a critical finding, or a #670
    # error block, stayed `approve` in the file the evaluator reads (#982). We
    # therefore match the CURRENT value and never DOWNGRADE a blocking verdict to
    # approve (#683), while still letting a stronger computed verdict land (#670).
    existing_verdict_m = re.search(r"^verdict: (\S+)$", content, flags=re.M)
    existing_verdict = existing_verdict_m.group(1) if existing_verdict_m else "pending"
    if _verdict_rank(existing_verdict) >= _verdict_rank(verdict):
        verdict = existing_verdict
    # A blocking final verdict must present a non-zero gate to any count-based
    # consumer even when this step's own (deduped) new-blocking tally is zero:
    # the reviewer's blocking intent, not the count, is authoritative (#683).
    if verdict in ("request_changes", ERROR_VERDICT) and new_blocking == 0:
        new_blocking = 1
        blocking = max(blocking, new_blocking)

    existing_sev_m = re.search(r"^highest_severity: (\S+)$", content, flags=re.M)
    existing_sev = existing_sev_m.group(1) if existing_sev_m else "none"
    if _severity_rank(existing_sev) <= _severity_rank(highest):
        highest = existing_sev

    new_content = re.sub(r"^verdict: \S+$", f"verdict: {verdict}", content, count=1, flags=re.M)
    new_content = re.sub(
        r"^highest_severity: \S+$", f"highest_severity: {highest}", new_content, count=1, flags=re.M
    )
    new_content = re.sub(
        r"^blocking_count: \d+$", f"blocking_count: {blocking}", new_content, count=1, flags=re.M
    )
    new_content = re.sub(
        r"^new_blocking_count: \d+$",
        f"new_blocking_count: {new_blocking}",
        new_content,
        count=1,
        flags=re.M,
    )
    with open(args.file, "w", encoding="utf-8") as fh:
        fh.write(new_content)

    silenced = result["silenced"]
    if silenced:
        print(
            f"validation_logic process: ledger silenced {len(silenced)} blocking "
            f"finding(s) — verify each disposition actually covers it (#1799):",
            file=sys.stderr,
        )
        for entry in silenced[:_REPORT_MAX_ENTRIES]:
            fp = _safe_log(entry["fingerprint"])
            if len(fp) > _REPORT_FP_MAX:
                fp = fp[:_REPORT_FP_MAX] + "…"
            print(
                f"  silenced [{_safe_log(entry['severity'])}] {fp} "
                f"— {_safe_log(entry['summary'])}",
                file=sys.stderr,
            )
        if len(silenced) > _REPORT_MAX_ENTRIES:
            print(
                f"  … and {len(silenced) - _REPORT_MAX_ENTRIES} more silenced "
                "finding(s) not listed",
                file=sys.stderr,
            )

    print(
        f"  verdict={verdict} highest_severity={highest} " f"blocking={blocking} new={new_blocking}"
    )
    return 0


def _cmd_record(args: argparse.Namespace) -> int:
    """Append one disposition entry to the ledger (unified --record, binding 4).

    Rejects an empty class or file list. argparse's `required=True` only asserts
    the FLAG is present — `--class ""` satisfies it and used to write an entry
    whose fingerprint was class-less, i.e. file-granular, silencing unrelated
    findings on the same file (#1770). `run_second_review.sh --record` already
    refused this; the guard belongs here too, since this CLI is directly callable
    and was the one path that could still write a degenerate key. Such an entry
    would now be inert under `_is_degenerate`, so this is defence-in-depth AND a
    clear error instead of a silently useless record."""
    files = [f.strip() for f in args.files.split(",") if f.strip()]
    if not files:
        print("record: --files must name at least one file", file=sys.stderr)
        return 2
    if not _normalize_class(args.cls):
        print(
            "record: --class must be a non-empty finding class "
            "(the category/type/cwe the finding was reported under)",
            file=sys.stderr,
        )
        return 2
    record_ledger_entry(
        {"files": files, "class": args.cls, "disposition": args.disposition},
        args.ledger,
    )
    print(
        f"Recorded to ledger: [{_safe_log(args.files)}] "
        f"{_safe_log(args.cls)} → {_safe_log(args.disposition)}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validation dedup fingerprinting + verdict aggregation (SPEC-334)."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_proc = sub.add_parser(
        "process",
        help="Compute the verdict from an output file and rewrite its header in place.",
    )
    p_proc.add_argument("--file", required=True, help="validation output file path")
    p_proc.add_argument("--ledger", required=True, help="dedup ledger (JSONL) path")
    p_proc.add_argument(
        "--strict-empty",
        action="store_true",
        help="empty parse → 'error' verdict; without it, empty parse → "
        "'approve' (an API default only — every in-repo caller passes this flag).",
    )
    p_proc.set_defaults(func=_cmd_process)

    p_rec = sub.add_parser(
        "record",
        help="Append one disposition entry to the dedup ledger.",
    )
    p_rec.add_argument("--ledger", required=True, help="dedup ledger (JSONL) path")
    p_rec.add_argument("--files", required=True, help="comma-separated file list")
    p_rec.add_argument("--class", dest="cls", required=True, help="finding class (category|type)")
    p_rec.add_argument("--disposition", required=True, help="fixed|filed:#N|residual|noise")
    p_rec.set_defaults(func=_cmd_record)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
