"""#2014 slice S1a — scripts/oversight/chunk_logic.py (the chunking primitive).

Hermetic: synthetic inputs under tmp_path only, no vendor, no network. Pure planning is driven
in-process through `chunk_logic.main` (exit codes are the contract, TD §4); one test drives the
real script as a subprocess. Test names map to the lists in TD §10 and the architect's additions
(AR-1..AR-8).
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from scripts.oversight import chunk_logic as cl

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "oversight" / "chunk_logic.py"
NONCE = "0123456789abcdef"
P = f"@@HOS_CHUNK_PREAMBLE_{NONCE}@@"
B = f"@@HOS_CHUNK_BODY_{NONCE}@@"
R = f"@@HOS_CHUNK_REF_{NONCE}@@"
T = f"@@HOS_CHUNK_TARGET_{NONCE}@@"


# ── helpers ───────────────────────────────────────────────────────────────────


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _main(capsys, *argv: str) -> tuple[int, str, str]:
    try:
        rc = cl.main(list(argv))
    except SystemExit as exc:  # argparse usage errors
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def _pack_template(fixed: str = "", nonce: str = NONCE) -> bytes:
    return (
        f"HEAD\n{fixed}\n@@HOS_CHUNK_PREAMBLE_{nonce}@@## Diff\n```diff\n"
        f"@@HOS_CHUNK_BODY_{nonce}@@\n```\nTAIL\n"
    ).encode()


def _grid_template(fixed: str = "") -> bytes:
    return f"HEAD\n{fixed}\n{P}## Refs\n{R}\n## Targets\n{T}\nTAIL\n".encode()


def _diff(files: list[tuple[str, int]]) -> bytes:
    out = b""
    for name, size in files:
        out += (
            f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n+".encode()
            + b"x" * size
            + b"\n"
        )
    return out


class Planned:
    def __init__(self, rc: int, out: str, err: str, out_dir: Path) -> None:
        self.rc, self.out, self.err, self.dir = rc, out, err, out_dir

    @property
    def manifest(self) -> dict:
        return json.loads((self.dir / "chunk-manifest.json").read_text())

    def prompt(self, n: int) -> bytes:
        return (self.dir / f"chunk-{n:03d}.prompt").read_bytes()


def _plan_pack(
    tmp_path: Path,
    capsys,
    diff: bytes,
    *,
    max_bytes: int = 180_000,
    reserve: int = 0,
    max_chunks: int = 6,
    template: bytes | None = None,
    nonce: str = NONCE,
    out: str = "out",
    extra: tuple[str, ...] = (),
) -> Planned:
    inp = tmp_path / "in"
    inp.mkdir(exist_ok=True)
    (inp / "t").write_bytes(template if template is not None else _pack_template())
    (inp / "in.diff").write_bytes(diff)
    rc, o, e = _main(
        capsys,
        "plan",
        *("--mode", "pack", "--template", str(inp / "t"), "--marker-nonce", nonce),
        *("--max-bytes", str(max_bytes), "--reserve-bytes", str(reserve)),
        *("--max-chunks", str(max_chunks), "--out-dir", str(tmp_path / out), "--label", "t"),
        *("--diff-file", str(inp / "in.diff")),
        *extra,
    )
    return Planned(rc, o, e, tmp_path / out)


@pytest.fixture(autouse=True)
def _cwd_is_tmp_path(tmp_path, monkeypatch):
    """Unit paths are repo-relative: resolve them against the test's own directory."""
    monkeypatch.chdir(tmp_path)


def _write_units(tmp_path: Path, name: str, files: dict[str, bytes], order=None) -> Path:
    base = tmp_path / f"{name}_files"
    base.mkdir(exist_ok=True)
    recs = []
    for fname, data in files.items():
        (base / fname).write_bytes(data)
        recs.append(
            {"path": str((base / fname).relative_to(tmp_path)), "header": f"=== FILE: {fname} ==="}
        )
    if order is not None:
        recs = [recs[i] for i in order]
    jsonl = tmp_path / f"{name}.jsonl"
    jsonl.write_text("".join(json.dumps(r) + "\n" for r in recs))
    return jsonl


def _plan_grid(
    tmp_path: Path,
    capsys,
    refs: Path,
    targets: Path,
    *,
    max_bytes: int = 180_000,
    max_chunks: int = 32,
    out: str = "out",
    extra: tuple[str, ...] = (),
    template: bytes | None = None,
) -> Planned:
    inp = tmp_path / "in"
    inp.mkdir(exist_ok=True)
    (inp / "gt").write_bytes(template if template is not None else _grid_template())
    rc, o, e = _main(
        capsys,
        "plan",
        *("--mode", "grid", "--template", str(inp / "gt"), "--marker-nonce", NONCE),
        *("--max-bytes", str(max_bytes), "--max-chunks", str(max_chunks)),
        *("--out-dir", str(tmp_path / out), "--label", "g"),
        *("--ref-units", str(refs), "--target-units", str(targets)),
        *extra,
    )
    return Planned(rc, o, e, tmp_path / out)


def _record(capsys, results: Path, plan: Planned, cid: str, outcome: str, **kw) -> int:
    prompt = kw.pop("prompt_file", plan.dir / f"{cid}.prompt")
    rc, _, _ = _main(
        capsys,
        "record-result",
        *("--results", str(results), "--chunk-id", cid, "--lane", kw.pop("lane", "agy")),
        *("--vendor", "agy", "--outcome", outcome, "--detail", "d", "--prompt-file", str(prompt)),
        *("--consumption-status", kw.pop("status", "unverified")),
    )
    return rc


def _verify(capsys, plan: Planned, results: Path, *extra: str, lane: str = "agy"):
    return _main(
        capsys,
        "verify-run",
        *("--manifest", str(plan.dir / "chunk-manifest.json"), "--results", str(results)),
        *("--lane", lane, *extra),
    )


# ── AR-1: the private panel_logic dependency is pinned ────────────────────────


def test_panel_logic_private_names_still_exist():
    """AR-1: a rename in panel_logic must break loudly here, not silently in a gate."""
    from scripts.oversight.panel_logic import _file_name, _parse_sections, _split_lines

    lines = _split_lines(b"pre\ndiff --git a/x.py b/x.py\n@@ -1 +1 @@\n+a\n")
    preamble, sections = _parse_sections(lines)
    assert preamble == b"pre\n"
    assert [s["name"] for s in sections] == ["x.py"]
    assert _file_name(b"diff --git a/x.py b/x.py\n") == "x.py"


# ── pack mode ─────────────────────────────────────────────────────────────────


def test_pack_400kb_diff_chunks_in_order_with_concat_proof(tmp_path, capsys):
    files = [(f"f{i:02d}.txt", 10_000) for i in range(40)]
    diff = _diff(files)
    plan = _plan_pack(tmp_path, capsys, diff, reserve=1_000)
    assert plan.rc == 0, plan.err
    m = plan.manifest
    assert len(m["chunks"]) >= 3
    assert json.loads(plan.out)["n"] == len(m["chunks"])
    for i, c in enumerate(m["chunks"], 1):
        assert c["prompt_bytes"] <= 180_000 - 1_000
        assert len(plan.prompt(i)) == c["prompt_bytes"]
        assert _sha(plan.prompt(i)) == c["prompt_sha256"]
    # every file in exactly one chunk, and order preserved
    assert all(len(u["chunks"]) == 1 for u in m["units"])
    flat = [p["path"] for c in m["chunks"] for p in c["units"]]
    assert flat == [name for name, _ in files]
    assert m["coverage"]["equals_input"] is True
    assert m["coverage"]["concat_sha256"] == m["input_sha256"] == _sha(diff.rstrip(b"\n"))
    # the from-scratch recomputation agrees
    assert cl.verify_input_coverage(m, diff) == ""


def test_pack_preamble_names_chunk_and_inventory(tmp_path, capsys):
    plan = _plan_pack(tmp_path, capsys, _diff([(f"f{i}.txt", 90_000) for i in range(3)]))
    assert plan.rc == 0
    text = plan.prompt(2).decode()
    assert "CHUNKED REVIEW: this is chunk 2 of 3 of ONE review. You see only this chunk." in text
    assert "This chunk contains: f1.txt\n" in text
    assert "NOT visible to you (reviewed in other chunks): f0.txt, f2.txt\n" in text
    assert '"cross_chunk": true' in text
    # the preamble sits where the marker was, directly before the section heading
    assert text.index("CHUNKED REVIEW") < text.index("## Diff")


def test_unit_over_budget_exits_3_and_names_it_and_writes_nothing(tmp_path, capsys):
    plan = _plan_pack(tmp_path, capsys, _diff([("small.txt", 10), ("big.txt", 200_000)]))
    assert plan.rc == 3
    assert "unit_too_large" in plan.err and "big.txt" in plan.err and "200" in plan.err
    assert not plan.dir.exists()  # atomic: a failed plan leaves no manifest or prompts


def test_chunk_cap_exceeded_exits_4_and_names_required_n(tmp_path, capsys):
    diff = _diff([(f"f{i:02d}.txt", 10_000) for i in range(40)])
    plan = _plan_pack(tmp_path, capsys, diff, max_chunks=2)
    assert plan.rc == 4
    assert "chunk_cap_exceeded" in plan.err and "cap is 2" in plan.err
    assert not plan.dir.exists()


@pytest.mark.parametrize(
    "template",
    [
        f"x\n{B}\n".encode(),  # preamble marker missing
        f"x\n{P}\n".encode(),  # body marker missing
        f"{P}{P}{B}".encode(),  # duplicated preamble marker
        f"fixed content quoting the body marker {B}\n{P}{B}\n".encode(),  # injected via fixed text
    ],
)
def test_missing_or_duplicated_marker_exits_2(tmp_path, capsys, template):
    plan = _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)]), template=template)
    assert plan.rc == 2
    assert "chunk_plan_failed" in plan.err
    assert not plan.dir.exists()


def test_n1_has_empty_preamble_and_prompt_is_template_with_markers_removed(tmp_path, capsys):
    diff = _diff([("a.txt", 100), ("b.txt", 100)])
    template = _pack_template("fixed context")
    plan = _plan_pack(tmp_path, capsys, diff, template=template)
    assert plan.rc == 0
    assert len(plan.manifest["chunks"]) == 1
    expected = template.replace(P.encode(), b"").replace(B.encode(), diff.rstrip(b"\n"))
    assert plan.prompt(1) == expected


def test_n1_is_chosen_even_when_only_the_preamble_budget_would_not_fit(tmp_path, capsys):
    """D7: the common path must not be pushed into n=2 by budget reserved for a preamble."""
    diff = _diff([("a.txt", 50_000), ("b.txt", 50_000)])
    template = _pack_template()
    exact = len(template) - len(P) - len(B) + len(diff.rstrip(b"\n"))
    plan = _plan_pack(tmp_path, capsys, diff, max_bytes=exact)
    assert plan.rc == 0
    assert len(plan.manifest["chunks"]) == 1
    assert _plan_pack(tmp_path, capsys, diff, max_bytes=exact - 1, out="o2").rc == 0


def test_trailing_newlines_do_not_change_canonical_input_ar5(tmp_path, capsys):
    diff = _diff([("a.txt", 100)])
    a = _plan_pack(tmp_path, capsys, diff, out="a")
    b = _plan_pack(tmp_path, capsys, diff + b"\n\n", out="b")
    assert a.manifest["input_sha256"] == b.manifest["input_sha256"]
    assert a.prompt(1) == b.prompt(1)


def test_input_without_diff_header_is_one_unit_ar5(tmp_path, capsys):
    text = b"just a file body\nsecond line\n"
    plan = _plan_pack(tmp_path, capsys, text)
    assert plan.rc == 0
    units = plan.manifest["units"]
    assert [u["path"] for u in units] == ["<diff preamble>"]
    big = _plan_pack(tmp_path, capsys, b"y" * 200_000, out="big")
    assert big.rc == 3 and "<diff preamble>" in big.err


def test_empty_diff_is_a_plan_failure(tmp_path, capsys):
    assert _plan_pack(tmp_path, capsys, b"\n\n").rc == 2


def test_same_input_gives_the_same_manifest(tmp_path, capsys):
    diff = _diff([(f"f{i:02d}.txt", 10_000) for i in range(30)])
    a = _plan_pack(tmp_path, capsys, diff, out="a")
    b = _plan_pack(tmp_path, capsys, diff, out="b")
    assert a.manifest == b.manifest
    assert (a.dir / "chunk-manifest.json").read_bytes() == (
        b.dir / "chunk-manifest.json"
    ).read_bytes()


def test_template_quoting_the_noncelss_marker_text_still_plans_ar4(tmp_path, capsys):
    fixed = "docs quote @@HOS_CHUNK_PREAMBLE@@ and @@HOS_CHUNK_BODY@@ and @@HOS_CHUNK_REF@@"
    plan = _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)]), template=_pack_template(fixed))
    assert plan.rc == 0


def test_marker_nonce_mismatch_exits_2_ar4(tmp_path, capsys):
    plan = _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)]), nonce="fedcba9876543210")
    assert plan.rc == 2


def test_markers_subcommand_emits_fresh_nonce_and_accepts_a_fixed_one(capsys):
    rc, out, _ = _main(capsys, "markers", "--mode", "grid")
    first = json.loads(out)
    assert rc == 0 and len(first["nonce"]) == 16
    assert first["ref"] == f"@@HOS_CHUNK_REF_{first['nonce']}@@" and "body" not in first
    _, out2, _ = _main(capsys, "markers", "--mode", "grid")
    assert json.loads(out2)["nonce"] != first["nonce"]
    _, out3, _ = _main(capsys, "markers", "--mode", "pack", "--nonce", NONCE)
    assert json.loads(out3)["body"] == B
    assert _main(capsys, "markers", "--mode", "pack", "--nonce", "NOT-HEX")[0] == 2


def test_non_empty_out_dir_exits_2_but_an_empty_one_is_fine(tmp_path, capsys):
    (tmp_path / "out").mkdir()
    assert _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)])).rc == 0
    again = _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)]))
    assert again.rc == 2 and "must not exist or must be empty" in again.err


def test_units_mode_sorts_by_path_whatever_the_input_order(tmp_path, capsys):
    files = {f"u{i}.txt": bytes([65 + i]) * 3_000 for i in range(5)}
    template = _pack_template()
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "t").write_bytes(template)
    manifests = []
    for name, order in (("a", [0, 1, 2, 3, 4]), ("b", [4, 2, 0, 3, 1])):
        units = _write_units(tmp_path, "u", files, order)
        rc, _, err = _main(
            capsys,
            *("plan", "--mode", "pack", "--template", str(tmp_path / "in" / "t")),
            *("--marker-nonce", NONCE, "--max-bytes", "9000", "--max-chunks", "6"),
            *("--out-dir", str(tmp_path / name), "--label", "u", "--units", str(units)),
        )
        assert rc == 0, err
        manifests.append(json.loads((tmp_path / name / "chunk-manifest.json").read_text()))
    assert manifests[0] == manifests[1]
    paths = [u["path"] for u in manifests[0]["units"]]
    assert paths == sorted(paths)
    # header line, then content, each unit on its own line
    first = (tmp_path / "a" / "chunk-001.prompt").read_text()
    assert "=== FILE: u0.txt ===\nAAAA" in first


def test_p_max_with_40_units_and_32_chunks_is_within_the_inventory_bound_ar7():
    units = [cl.Unit(i, f"dir/file_{i:02d}.md", "body", "", b"x", True) for i in range(40)]
    p_max = cl._worst_case_preamble(units, {}, 32, False)([])
    assert p_max <= 8192


def _tree_units(tmp_path: Path, rels: list[str], size: int) -> Path:
    """Unit paths are relative to tmp_path (the caller chdirs there), so directories group."""
    recs = []
    for rel in rels:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"c" * size)
        recs.append({"path": rel, "header": ""})
    units = tmp_path / "units.jsonl"
    units.write_text("".join(json.dumps(r) + "\n" for r in recs))
    return units


def _plan_units(tmp_path: Path, capsys, units: Path, max_bytes: int):
    (tmp_path / "t").write_bytes(_pack_template())
    return _main(
        capsys,
        *("plan", "--mode", "pack", "--template", str(tmp_path / "t"), "--marker-nonce", NONCE),
        *("--max-bytes", str(max_bytes), "--max-chunks", "32", "--out-dir", str(tmp_path / "o")),
        *("--label", "c", "--units", str(units)),
    )


_INVENTORY_PREFIXES = (
    "This chunk contains: ",
    "Also in this review but NOT visible to you (reviewed in other chunks): ",
)


def test_inventory_over_the_list_cap_collapses_to_directories(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rels = [f"tree/d{d}/s{s}/{'n' * 60}_{d}_{s}.txt" for d in range(5) for s in range(40)]
    rc, _, err = _plan_units(tmp_path, capsys, _tree_units(tmp_path, rels, 400), 60_000)
    assert rc == 0, err
    m = json.loads((tmp_path / "o" / "chunk-manifest.json").read_text())
    assert len(m["chunks"]) > 1
    for i, c in enumerate(m["chunks"], 1):
        text = (tmp_path / "o" / f"chunk-{i:03d}.prompt").read_text()
        assert c["prompt_bytes"] <= 60_000
        inventory = [
            line
            for line in text.splitlines()
            if line.startswith(_INVENTORY_PREFIXES)  # the two lines _preamble_text emits
        ]
        assert [line.startswith(pre) for pre in _INVENTORY_PREFIXES for line in inventory] == [
            True,
            False,
            False,
            True,
        ], "both inventory lines must be present, in order, in every chunk"
        for line, pre in zip(inventory, _INVENTORY_PREFIXES):
            assert len(line.removeprefix(pre).encode()) <= 8192
    first = (tmp_path / "o" / "chunk-001.prompt").read_text()
    assert "tree/d" in first and " files)" in first


def test_inventory_still_too_large_after_collapse_exits_3(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rels = [f"directory_{i:04d}/x/f.txt" for i in range(700)]
    rc, _, err = _plan_units(tmp_path, capsys, _tree_units(tmp_path, rels, 20), 9_000)
    assert rc == 3 and "fixed_context_too_large" in err
    assert not (tmp_path / "o").exists()


def test_fixed_context_over_budget_exits_3(tmp_path, capsys):
    plan = _plan_pack(
        tmp_path,
        capsys,
        _diff([("a.txt", 5_000)]),
        max_bytes=2_000,
        template=_pack_template("z" * 3_000),
    )
    assert plan.rc == 3 and "fixed_context_too_large" in plan.err


# ── env cap rules (#1718 D3) ──────────────────────────────────────────────────


@pytest.mark.parametrize("raw", ["9", "abc", "0", "-1", "3.5", "99999999999999999999"])
def test_resolve_max_chunks_ignores_raising_or_malformed_values_with_a_warning(raw):
    value, warning = cl.resolve_max_chunks(6, raw)
    assert value == 6 and "ignoring" in warning


@pytest.mark.parametrize("raw", [None, ""])
def test_resolve_max_chunks_default_is_silent(raw):
    assert cl.resolve_max_chunks(6, raw) == (6, "")


def test_resolve_max_chunks_honours_lowering():
    assert cl.resolve_max_chunks(6, "3") == (3, "")
    assert cl.resolve_max_chunks(6, "6") == (6, "")


def test_cli_override_raising_warns_and_lowering_takes_effect(tmp_path, capsys):
    diff = _diff([(f"f{i:02d}.txt", 10_000) for i in range(40)])
    raised = _plan_pack(tmp_path, capsys, diff, extra=("--max-chunks-override", "50"), out="r")
    assert raised.rc == 0 and "ignoring max-chunks override" in raised.err
    assert raised.manifest["max_chunks"] == 6
    lowered = _plan_pack(tmp_path, capsys, diff, extra=("--max-chunks-override", "2"), out="l")
    assert lowered.rc == 4


# ── grid mode ─────────────────────────────────────────────────────────────────


def _pair_coverage(manifest: dict) -> dict[tuple[str, str], int]:
    seen: dict[tuple[str, str], int] = {}
    for c in manifest["chunks"]:
        refs = [p["path"] for p in c["units"] if p["axis"] == "ref"]
        tgts = [p["path"] for p in c["units"] if p["axis"] == "target"]
        for r in refs:
            for t in tgts:
                seen[(r, t)] = seen.get((r, t), 0) + 1
    return seen


def test_grid_covers_every_pair_exactly_once(tmp_path, capsys):
    refs = _write_units(tmp_path, "refs", {f"r{i}.md": b"r" * 40_000 for i in range(4)})
    tgts = _write_units(tmp_path, "tgts", {f"t{i}.md": b"t" * 40_000 for i in range(6)})
    plan = _plan_grid(tmp_path, capsys, refs, tgts)
    assert plan.rc == 0, plan.err
    m = plan.manifest
    assert len(m["chunks"]) > 1
    seen = _pair_coverage(m)
    assert len(seen) == 4 * 6 and set(seen.values()) == {1}
    assert m["coverage"] == {"pairs": 24, "pairs_covered": 24, "each_pair_once": True}
    for c in m["chunks"]:
        assert c["prompt_bytes"] <= 180_000


def test_grid_preamble_groups_the_inventory_by_axis(tmp_path, capsys):
    refs = _write_units(tmp_path, "refs", {"r0.md": b"r" * 70_000, "r1.md": b"r" * 70_000})
    tgts = _write_units(tmp_path, "tgts", {"t0.md": b"t" * 70_000})
    plan = _plan_grid(tmp_path, capsys, refs, tgts)
    assert plan.rc == 0
    text = plan.prompt(1).decode()
    assert "This chunk contains: ref: " in text and "; target: " in text
    assert "NOT visible to you (reviewed in other chunks): ref: " in text


def test_grid_infeasible_pair_exits_3_naming_both_units(tmp_path, capsys):
    refs = _write_units(tmp_path, "refs", {"huge_ref.md": b"r" * 100_000})
    tgts = _write_units(tmp_path, "tgts", {"huge_target.py": b"t" * 90_000})
    plan = _plan_grid(tmp_path, capsys, refs, tgts)
    assert plan.rc == 3
    assert "unit_pair_too_large" in plan.err
    assert "huge_ref.md" in plan.err and "huge_target.py" in plan.err
    assert not plan.dir.exists()


def test_grid_is_deterministic_and_independent_of_input_order_ar3(tmp_path, capsys):
    ref_files = {f"r{i}.md": bytes([97 + i]) * (20_000 + 3_000 * i) for i in range(5)}
    tgt_files = {f"t{i}.md": bytes([65 + i]) * (15_000 + 7_000 * i) for i in range(7)}
    manifests = []
    for name, ro, to in (("a", None, None), ("b", [4, 1, 3, 0, 2], [6, 5, 4, 3, 2, 1, 0])):
        refs = _write_units(tmp_path, "refs", ref_files, ro)
        tgts = _write_units(tmp_path, "tgts", tgt_files, to)
        plan = _plan_grid(tmp_path, capsys, refs, tgts, out=name)
        assert plan.rc == 0, plan.err
        manifests.append(plan.manifest)
    assert manifests[0] == manifests[1]


def _pieces(axis: str, sizes: list[int]) -> list[cl.Piece]:
    return [cl.Piece(i, f"{axis}{i}", axis, 1, 1, b"x" * s) for i, s in enumerate(sizes)]


def test_grid_prefers_the_larger_reference_capacity_on_a_tie_ar3():
    # n = 2 for every cR in 10_000..~50_000. A small cR leaves the targets 70k+ (45k+25k share a
    # bin); the largest cR that still gives n = 2 leaves them 50k (the 45k piece sits alone).
    refs, tgts = _pieces("r", [10_000]), _pieces("t", [45_000, 25_000, 25_000])
    ref_bins, tgt_bins = cl._choose_grid_bins(refs, tgts, 100_000)
    assert len(ref_bins) * len(tgt_bins) == 2
    big = next(b for b in tgt_bins if any(len(p.data) == 45_000 for p in b))
    assert len(big) == 1


def test_grid_prefers_fewer_reference_bins_when_the_total_ties_ar3():
    # cR < 60k: 2 ref bins x 1 target bin; cR >= 60k: 1 ref bin x 2 target bins. Same n.
    refs, tgts = _pieces("r", [30_000, 30_000]), _pieces("t", [30_000, 30_000])
    ref_bins, tgt_bins = cl._choose_grid_bins(refs, tgts, 100_000)
    assert len(ref_bins) * len(tgt_bins) == 2
    assert (len(ref_bins), len(tgt_bins)) == (1, 2)


# ── split-md-h2 ───────────────────────────────────────────────────────────────

_MD_FENCED = (
    b"# Title\n\nintro\n\n## A\ntext\n```\n## not a cut\n```\n## B\nmore\n    ```\n"
    b"## still fenced\n"
    b"    ```\n## C\nend"
)


def test_split_md_h2_recombines_byte_exact_and_ignores_fenced_headings():
    parts = cl.split_md_h2(_MD_FENCED)
    assert b"".join(parts) == _MD_FENCED
    assert [p.split(b"\n", 1)[0] for p in parts] == [b"# Title", b"## A", b"## B", b"## C"]
    assert b"## not a cut" in parts[1] and b"## still fenced" in parts[2]


def test_split_md_h2_starting_on_a_heading_has_no_empty_first_part():
    parts = cl.split_md_h2(b"## A\nx\n## B\ny\n")
    assert parts == [b"## A\nx\n", b"## B\ny\n"]
    assert cl.split_md_h2(b"no headings\n") == [b"no headings\n"]


def test_heading_outline_skips_fenced_lines():
    outline = cl.heading_outline(_MD_FENCED)
    assert outline.splitlines() == ["# Title", "## A", "## B", "## C"]


def _md(sections: int, size: int) -> bytes:
    return b"# Doc\n" + b"".join(
        f"## Section {i}\n".encode() + b"s" * size + b"\n" for i in range(sections)
    )


def _split_case(tmp_path, capsys, md: bytes, name: str) -> Planned:
    refs = _write_units(tmp_path, f"refs_{name}", {"AGENTS.md": md, "other.md": b"o" * 30_000})
    tgts = _write_units(tmp_path, f"tgts_{name}", {"t.md": b"t" * 30_000})
    return _plan_grid(
        tmp_path,
        capsys,
        refs,
        tgts,
        max_bytes=100_000,
        out=name,
        extra=("--oversize", "split-md-h2", "--split-axis", "ref"),
    )


def test_split_fires_only_when_the_unit_exceeds_budget_minus_largest_other_unit(tmp_path, capsys):
    kept = _split_case(tmp_path, capsys, _md(3, 20_000), "kept")  # 60 KB <= B - tmax
    assert kept.rc == 0, kept.err
    agents = next(u for u in kept.manifest["units"] if u["path"].endswith("AGENTS.md"))
    assert agents["whole"] is True and agents["parts"] == 1
    assert "Heading outline" not in kept.prompt(1).decode()

    split = _split_case(tmp_path, capsys, _md(4, 20_000), "split")  # 80 KB > B - tmax
    assert split.rc == 0, split.err
    agents = next(u for u in split.manifest["units"] if u["path"].endswith("AGENTS.md"))
    assert agents["whole"] is False and agents["parts"] == 5
    assert len(agents["chunks"]) >= 2
    tgt = next(u["path"] for u in split.manifest["units"] if u["axis"] == "target")
    paired: dict[tuple[str, int, str], int] = {}
    for c in split.manifest["chunks"]:
        tgts = [p["path"] for p in c["units"] if p["axis"] == "target"]
        for p in c["units"]:
            if p["axis"] == "ref":
                for t in tgts:
                    key = (p["path"], p["part"], t)
                    paired[key] = paired.get(key, 0) + 1
    ref_paths = {u["path"] for u in split.manifest["units"] if u["axis"] == "ref"}
    agents_path = next(p for p in ref_paths if p.endswith("AGENTS.md"))
    other_path = next(p for p in ref_paths if p.endswith("other.md"))
    expected = {(agents_path, n, tgt) for n in range(1, 6)} | {(other_path, 1, tgt)}
    assert set(paired) == expected
    assert all(count == 1 for count in paired.values())


def test_split_chunks_carry_part_labels_and_the_heading_outline(tmp_path, capsys):
    split = _split_case(tmp_path, capsys, _md(4, 20_000), "outline")
    assert split.rc == 0
    texts = [split.prompt(i + 1).decode() for i in range(len(split.manifest["chunks"]))]
    holders = [t for t in texts if "AGENTS.md (part" in t or "AGENTS.md (parts" in t]
    assert holders and all("Heading outline of" in t and "## Section 3" in t for t in holders)
    assert any("(part 1/5)" in t or "(parts 1" in t for t in texts)


def test_split_part_still_over_capacity_exits_3(tmp_path, capsys):
    refs = _write_units(tmp_path, "refs", {"BIG.md": _md(1, 150_000)})
    tgts = _write_units(tmp_path, "tgts", {"t.md": b"t" * 10_000})
    plan = _plan_grid(
        tmp_path,
        capsys,
        refs,
        tgts,
        max_bytes=100_000,
        extra=("--oversize", "split-md-h2", "--split-axis", "ref"),
    )
    assert plan.rc == 3 and "unit_pair_too_large" in plan.err and "BIG.md" in plan.err


def test_pack_split_part_over_capacity_names_the_part(tmp_path, capsys):
    md = tmp_path / "BIG.md"
    md.write_bytes(_md(1, 150_000))
    units = tmp_path / "u.jsonl"
    units.write_text(json.dumps({"path": "BIG.md", "header": "h"}) + "\n")
    (tmp_path / "t").write_bytes(_pack_template())
    rc, _, err = _main(
        capsys,
        *("plan", "--mode", "pack", "--template", str(tmp_path / "t"), "--marker-nonce", NONCE),
        *("--max-bytes", "100000", "--max-chunks", "6", "--out-dir", str(tmp_path / "o")),
        *("--label", "x", "--units", str(units), "--oversize", "split-md-h2"),
    )
    assert rc == 3 and "unit_too_large" in err and "part 2/2" in err and "BIG.md" in err


def test_oversize_without_split_flag_never_splits(tmp_path, capsys):
    refs = _write_units(tmp_path, "refs", {"AGENTS.md": _md(4, 20_000), "o.md": b"o" * 30_000})
    tgts = _write_units(tmp_path, "tgts", {"t.md": b"t" * 30_000})
    plan = _plan_grid(tmp_path, capsys, refs, tgts, max_bytes=100_000)
    assert plan.rc == 3 and "unit_pair_too_large" in plan.err


@pytest.mark.parametrize(
    "extra",
    [
        ("--oversize", "split-md-h2"),  # grid needs an axis
        ("--split-axis", "ref"),  # axis without the mode
    ],
)
def test_split_flag_misuse_exits_2(tmp_path, capsys, extra):
    refs = _write_units(tmp_path, "refs", {"a.md": b"a"})
    tgts = _write_units(tmp_path, "tgts", {"b.md": b"b"})
    assert _plan_grid(tmp_path, capsys, refs, tgts, extra=extra).rc == 2


def test_mode_and_input_flag_mismatches_exit_2(tmp_path, capsys):
    refs = _write_units(tmp_path, "refs", {"a.md": b"a"})
    (tmp_path / "t").write_bytes(_pack_template())
    rc, _, _ = _main(
        capsys,
        *("plan", "--mode", "pack", "--template", str(tmp_path / "t"), "--marker-nonce", NONCE),
        *("--max-bytes", "9999", "--max-chunks", "2", "--out-dir", str(tmp_path / "o")),
        *("--label", "x", "--ref-units", str(refs)),
    )
    assert rc == 2


# ── record-result (AR-8) ──────────────────────────────────────────────────────


def test_record_result_hashes_the_file_and_ignores_any_hash_on_argv(tmp_path, capsys):
    prompt = tmp_path / "chunk-001.prompt"
    prompt.write_bytes(b"planned bytes")
    results = tmp_path / "results.jsonl"
    rc, _, _ = _main(
        capsys,
        *("record-result", "--results", str(results), "--chunk-id", "chunk-001"),
        *("--lane", "agy", "--vendor", "agy", "--outcome", "ok", "--detail", "ok"),
        *("--prompt-file", str(prompt), "--consumption-status", "verified"),
        *("--prompt-sha256", "deadbeef"),
    )
    assert rc == 0
    rec = json.loads(results.read_text())
    assert rec["prompt_sha256"] == _sha(b"planned bytes") and rec["prompt_bytes"] == 13
    assert rec["consumption_status"] == "verified" and rec["outcome"] == "ok"


def test_record_result_rejects_an_unknown_outcome_or_missing_file(tmp_path, capsys):
    prompt = tmp_path / "p"
    prompt.write_bytes(b"x")
    base = ("record-result", "--results", str(tmp_path / "r"), "--chunk-id", "c", "--lane", "agy")
    base += ("--vendor", "agy", "--detail", "d")
    assert _main(capsys, *base, "--outcome", "great", "--prompt-file", str(prompt))[0] == 2
    assert _main(capsys, *base, "--outcome", "ok", "--prompt-file", str(tmp_path / "nope"))[0] == 2
    assert not (tmp_path / "r").exists()


def test_record_result_appends_one_line_per_call(tmp_path, capsys):
    plan = _plan_pack(tmp_path, capsys, _diff([(f"f{i}.txt", 90_000) for i in range(3)]))
    results = tmp_path / "res.jsonl"
    for cid in ("chunk-001", "chunk-002"):
        assert _record(capsys, results, plan, cid, "ok") == 0
    assert len(results.read_text().splitlines()) == 2


# ── verify-run ────────────────────────────────────────────────────────────────


@pytest.fixture
def run3(tmp_path, capsys):
    plan = _plan_pack(tmp_path, capsys, _diff([(f"f{i}.txt", 90_000) for i in range(3)]))
    assert plan.rc == 0 and len(plan.manifest["chunks"]) == 3
    return plan, tmp_path / "results.jsonl"


def _all_ok(capsys, plan, results, skip=()):
    for cid in ("chunk-001", "chunk-002", "chunk-003"):
        if cid not in skip:
            assert _record(capsys, results, plan, cid, "ok") == 0


def test_verify_run_all_ok_exits_0(run3, capsys):
    plan, results = run3
    _all_ok(capsys, plan, results)
    rc, out, _ = _verify(capsys, plan, results)
    assert rc == 0 and out == ""


def test_verify_run_missing_chunk_exits_1(run3, capsys):
    plan, results = run3
    _all_ok(capsys, plan, results, skip=("chunk-003",))
    rc, out, _ = _verify(capsys, plan, results)
    assert rc == 1 and json.loads(out)["missing"] == ["chunk-003"]


def test_verify_run_without_any_results_file_content_exits_1(run3, capsys):
    plan, results = run3
    results.write_text("")
    rc, out, _ = _verify(capsys, plan, results)
    assert rc == 1 and len(json.loads(out)["missing"]) == 3


def test_verify_run_duplicate_record_exits_1_even_when_both_ok(run3, capsys):
    plan, results = run3
    _all_ok(capsys, plan, results)
    assert _record(capsys, results, plan, "chunk-002", "ok") == 0
    rc, out, _ = _verify(capsys, plan, results)
    assert rc == 1 and json.loads(out)["duplicate"] == ["chunk-002"]


@pytest.mark.parametrize("outcome", ["refused", "failed", "unconsumed", "consumption_check_failed"])
def test_verify_run_bad_outcome_exits_1(run3, capsys, outcome):
    plan, results = run3
    _all_ok(capsys, plan, results, skip=("chunk-002",))
    assert _record(capsys, results, plan, "chunk-002", outcome) == 0
    rc, out, _ = _verify(capsys, plan, results, "--allow-unparseable")
    assert rc == 1
    assert json.loads(out)["failed"] == [{"id": "chunk-002", "outcome": outcome, "detail": "d"}]


def test_verify_run_sha_mismatch_exits_1(run3, capsys, tmp_path):
    plan, results = run3
    _all_ok(capsys, plan, results, skip=("chunk-001",))
    other = tmp_path / "other.prompt"
    other.write_bytes(plan.prompt(1) + b"!")  # e.g. a retry that overwrote the planned file
    assert _record(capsys, results, plan, "chunk-001", "ok", prompt_file=other) == 0
    rc, out, _ = _verify(capsys, plan, results)
    assert rc == 1 and json.loads(out)["sha_mismatch"] == ["chunk-001"]


def test_verify_run_unparseable_needs_the_flag(run3, capsys):
    plan, results = run3
    _all_ok(capsys, plan, results, skip=("chunk-002",))
    assert _record(capsys, results, plan, "chunk-002", "unparseable") == 0
    assert _verify(capsys, plan, results)[0] == 1
    assert _verify(capsys, plan, results, "--allow-unparseable")[0] == 0


def test_verify_run_only_reads_the_named_lane_and_flags_unknown_chunks(run3, capsys):
    plan, results = run3
    _all_ok(capsys, plan, results)
    assert _record(capsys, results, plan, "chunk-001", "failed", lane="codex") == 0
    assert _verify(capsys, plan, results)[0] == 0
    assert _verify(capsys, plan, results, lane="codex")[0] == 1
    stray = plan.dir / "chunk-001.prompt"
    assert _record(capsys, results, plan, "chunk-099", "ok", prompt_file=stray) == 0
    rc, out, _ = _verify(capsys, plan, results)
    assert rc == 1 and json.loads(out)["unknown"] == ["chunk-099"]


def test_verify_run_input_recomputes_the_coverage_proof(run3, capsys, tmp_path):
    plan, results = run3
    _all_ok(capsys, plan, results)
    diff = _diff([(f"f{i}.txt", 90_000) for i in range(3)])
    good = tmp_path / "good.diff"
    good.write_bytes(diff + b"\n")
    assert _verify(capsys, plan, results, "--input", str(good))[0] == 0
    bad = tmp_path / "bad.diff"
    bad.write_bytes(diff.replace(b"xxx", b"xxy", 1))
    rc, out, _ = _verify(capsys, plan, results, "--input", str(bad))
    assert rc == 1 and "input_sha256" in json.loads(out)["coverage"]


def test_verify_input_coverage_catches_a_tampered_manifest(tmp_path, capsys):
    diff = _diff([(f"f{i}.txt", 90_000) for i in range(3)])
    plan = _plan_pack(tmp_path, capsys, diff)
    m = plan.manifest
    m["chunks"][0], m["chunks"][1] = m["chunks"][1], m["chunks"][0]
    assert "in order" in cl.verify_input_coverage(m, diff)
    m2 = plan.manifest
    m2["chunks"][2]["units"] = []
    assert cl.verify_input_coverage(m2, diff) != ""
    grid = plan.manifest
    grid["input_kind"] = "grid"
    assert "only defined for diff" in cl.verify_input_coverage(grid, diff)


def test_verify_run_crash_exits_2_never_0(tmp_path, capsys):
    (tmp_path / "m.json").write_text("{not json")
    (tmp_path / "r").write_text("")
    rc, _, err = _main(
        capsys,
        *("verify-run", "--manifest", str(tmp_path / "m.json"), "--results", str(tmp_path / "r")),
        *("--lane", "agy"),
    )
    assert rc == 2 and "chunk_plan_failed" in err
    (tmp_path / "m2.json").write_text('{"schema": "wrong"}')
    rc, _, _ = _main(
        capsys,
        *("verify-run", "--manifest", str(tmp_path / "m2.json"), "--results", str(tmp_path / "r")),
        *("--lane", "agy"),
    )
    assert rc == 2


def test_verify_run_corrupt_results_line_exits_2(run3, capsys):
    plan, results = run3
    results.write_text("not json\n")
    assert _verify(capsys, plan, results)[0] == 2


def test_list_chunks_prints_ids_and_planned_prompt_paths(run3, capsys):
    plan, _ = run3
    rc, out, _ = _main(capsys, "list-chunks", "--manifest", str(plan.dir / "chunk-manifest.json"))
    assert rc == 0
    rows = [line.split("\t") for line in out.splitlines()]
    assert [r[0] for r in rows] == ["chunk-001", "chunk-002", "chunk-003"]
    assert all(Path(r[1]).read_bytes() == plan.prompt(i + 1) for i, r in enumerate(rows))


def test_list_chunks_rejects_an_unsafe_prompt_name(run3, capsys):
    plan, _ = run3
    m = plan.manifest
    m["chunks"][0]["prompt"] = "../../etc/passwd"
    path = plan.dir / "chunk-manifest.json"
    path.write_text(json.dumps(m))
    assert _main(capsys, "list-chunks", "--manifest", str(path))[0] == 2


# ── the real script, as a subprocess ──────────────────────────────────────────


def test_cli_subprocess_plan_then_verify_roundtrip(tmp_path):
    (tmp_path / "t").write_bytes(_pack_template())
    (tmp_path / "d").write_bytes(_diff([(f"f{i}.txt", 90_000) for i in range(3)]))
    plan = subprocess.run(
        [sys.executable, str(_SCRIPT), "plan", "--mode", "pack"]
        + ["--template", str(tmp_path / "t"), "--marker-nonce", NONCE, "--max-bytes", "180000"]
        + ["--max-chunks", "6", "--out-dir", str(tmp_path / "o"), "--label", "s"]
        + ["--diff-file", str(tmp_path / "d")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert plan.returncode == 0, plan.stderr
    assert json.loads(plan.stdout)["n"] == 3
    verify = subprocess.run(
        [sys.executable, str(_SCRIPT), "verify-run", "--lane", "agy"]
        + ["--manifest", str(tmp_path / "o" / "chunk-manifest.json")]
        + ["--results", str(tmp_path / "none.jsonl")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert verify.returncode == 2  # unreadable results are a crash, never a pass
    over = subprocess.run(
        [sys.executable, str(_SCRIPT), "plan", "--mode", "pack"]
        + ["--template", str(tmp_path / "t"), "--marker-nonce", NONCE, "--max-bytes", "180000"]
        + ["--max-chunks", "1", "--out-dir", str(tmp_path / "o2"), "--label", "s"]
        + ["--diff-file", str(tmp_path / "d")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert over.returncode == 4 and not (tmp_path / "o2").exists()


# ── caller-named unit files (symlink / FIFO refusal) ──────────────────────────


def _one_unit(tmp_path: Path, path: str) -> Path:
    units = tmp_path / "u.jsonl"
    units.write_text(json.dumps({"path": path, "header": "h"}) + "\n")
    return units


def test_read_units_refuses_a_symlink(tmp_path):
    target = tmp_path / "secret.txt"
    target.write_text("do not ship")
    link = tmp_path / "link.txt"
    link.symlink_to(target)
    with pytest.raises(cl.ChunkError) as exc:
        cl.read_units(_one_unit(tmp_path, "link.txt"), "body")
    assert exc.value.code == 2 and "link.txt" in str(exc.value)


def test_read_units_refuses_a_regular_file_reached_through_a_symlinked_directory(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "secret.txt").write_text("do not ship")
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    with pytest.raises(cl.ChunkError) as exc:
        cl.read_units(_one_unit(tmp_path, "link/secret.txt"), "body")
    assert exc.value.code == 2 and "symlinks are refused" in str(exc.value)


def test_read_units_reads_a_nested_path_without_symlinks(tmp_path):
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    (nested / "f.txt").write_bytes(b"payload")
    units = cl.read_units(_one_unit(tmp_path, "a/b/f.txt"), "body")
    assert [u.content for u in units] == [b"payload"]


def test_read_units_refuses_an_absolute_path_even_without_symlinks(tmp_path):
    (tmp_path / "f.txt").write_bytes(b"plain")
    with pytest.raises(cl.ChunkError) as exc:
        cl.read_units(_one_unit(tmp_path, str(tmp_path / "f.txt")), "body")
    assert exc.value.code == 2 and "must be a repo-relative path" in str(exc.value)


def test_a_nul_byte_in_a_unit_path_is_a_clean_exit_2_refusal(tmp_path, capsys):
    (tmp_path / "f.txt").write_bytes(b"x")
    units = _one_unit(tmp_path, "f.txt\x00evil")
    (tmp_path / "t").write_bytes(_pack_template())
    rc, _, err = _main(
        capsys,
        *("plan", "--mode", "pack", "--template", str(tmp_path / "t")),
        *("--marker-nonce", NONCE, "--max-bytes", "9999", "--max-chunks", "2"),
        *("--out-dir", str(tmp_path / "o"), "--label", "x", "--units", str(units)),
    )
    assert rc == 2 and "NUL byte" in err and "Traceback" not in err


@pytest.mark.parametrize("bad", ["a/../a/f.txt", "a//f.txt", "./a/f.txt", "a/f.txt/"])
def test_read_units_refuses_empty_dot_and_dotdot_components(tmp_path, bad):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f.txt").write_bytes(b"x")
    with pytest.raises(cl.ChunkError) as exc:
        cl.read_units(_one_unit(tmp_path, bad), "body")
    assert exc.value.code == 2 and "path component" in str(exc.value)


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc/self/fd")
def test_a_refused_unit_path_leaks_no_file_descriptors(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "secret.txt").write_text("x")
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    (tmp_path / "plain").write_text("x")
    paths = ["link/secret.txt", "plain/x", "real", "nope"]
    before = len(os.listdir("/proc/self/fd"))
    for path in paths:
        with pytest.raises(cl.ChunkError):
            cl._read_regular_file(path)
    assert len(os.listdir("/proc/self/fd")) == before


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc/self/fd")
def test_a_nested_read_and_a_deep_failure_leak_no_intermediate_descriptors(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "f.txt").write_bytes(b"ok")
    before = len(os.listdir("/proc/self/fd"))
    assert cl._read_regular_file("a/b/f.txt") == b"ok"
    with pytest.raises(cl.ChunkError):
        cl._read_regular_file("a/b/missing.txt")
    with pytest.raises(cl.ChunkError):
        cl._read_regular_file("a/b/f.txt/deeper")
    assert len(os.listdir("/proc/self/fd")) == before


def test_a_final_symlink_gets_the_symlink_refusal_message(tmp_path):
    (tmp_path / "target.txt").write_text("x")
    (tmp_path / "link.txt").symlink_to(tmp_path / "target.txt")
    with pytest.raises(cl.ChunkError) as exc:
        cl._read_regular_file("link.txt")
    assert "symlinks are refused" in str(exc.value)


def test_a_fifo_as_an_intermediate_component_is_refused_without_hanging(tmp_path):
    os.mkfifo(tmp_path / "pipe")
    outcome: list[object] = []

    def attempt() -> None:
        try:
            cl._read_regular_file("pipe/x")
            outcome.append("read")
        except cl.ChunkError as exc:
            outcome.append(exc)

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(5)
    try:
        assert not worker.is_alive(), "walk blocked on a FIFO intermediate"
        assert isinstance(outcome[0], cl.ChunkError)
    finally:
        if worker.is_alive():
            fd = os.open(tmp_path / "pipe", os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            worker.join(5)


def test_the_final_open_never_acquires_a_controlling_terminal(tmp_path, monkeypatch):
    (tmp_path / "f.txt").write_bytes(b"x")
    seen: list[int] = []
    real_open = os.open

    def spy(path, flags, *args, **kwargs):
        seen.append(flags)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy)
    cl._read_regular_file("f.txt")
    assert seen[-1] & os.O_NOCTTY and seen[-1] & os.O_NOFOLLOW and seen[-1] & os.O_NONBLOCK


def test_read_units_refuses_a_fifo_without_hanging(tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    outcome: list[object] = []

    def attempt() -> None:
        try:
            cl.read_units(_one_unit(tmp_path, "pipe"), "body")
            outcome.append("read")
        except cl.ChunkError as exc:
            outcome.append(exc)

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(5)
    try:
        assert not worker.is_alive(), "read_units blocked on a FIFO"
        assert isinstance(outcome[0], cl.ChunkError) and "pipe" in str(outcome[0])
    finally:
        if worker.is_alive():  # release a blocked opener so the test cannot leak a thread
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            worker.join(5)


def test_read_units_refuses_a_directory(tmp_path):
    (tmp_path / "adir").mkdir()
    with pytest.raises(cl.ChunkError):
        cl.read_units(_one_unit(tmp_path, "adir"), "body")


@pytest.mark.parametrize("value", [NONCE + "\n", "ABCDEF0123456789"])
def test_nonce_must_match_exactly_no_trailing_newline(capsys, value):
    assert _main(capsys, "markers", "--mode", "pack", "--nonce", value)[0] == 2


def test_trailing_newline_values_are_rejected_by_every_pattern(tmp_path, capsys):
    assert (
        cl.resolve_max_chunks(6, "3\n")[0] == 6 and "ignoring" in cl.resolve_max_chunks(6, "3\n")[1]
    )
    plan = _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)]), nonce=NONCE + "\n")
    assert plan.rc == 2
    good = _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)]), out="g")
    m = good.manifest
    m["chunks"][0]["prompt"] = "chunk-001.prompt\n"
    path = good.dir / "chunk-manifest.json"
    path.write_text(json.dumps(m))
    assert _main(capsys, "list-chunks", "--manifest", str(path))[0] == 2


# ── unit-test authority round 1: boundary pins for surviving mutants (#2014) ──


def test_plan_n_equal_to_the_cap_passes_and_one_below_exits_4(tmp_path, capsys):
    diff = _diff([(f"f{i:02d}.txt", 10_000) for i in range(40)])
    free = _plan_pack(tmp_path, capsys, diff, max_chunks=32, out="free")
    assert free.rc == 0, free.err
    n = len(free.manifest["chunks"])
    assert n >= 3
    at_cap = _plan_pack(tmp_path, capsys, diff, max_chunks=n, out="at")
    assert at_cap.rc == 0, at_cap.err
    below = _plan_pack(tmp_path, capsys, diff, max_chunks=n - 1, out="below")
    assert below.rc == 4
    assert "chunk_cap_exceeded" in below.err


def test_reserve_bytes_shrink_the_budget_so_no_prompt_exceeds_max_minus_reserve(tmp_path, capsys):
    diff = _diff([("a.txt", 500), ("b.txt", 500)])
    whole = _plan_pack(tmp_path, capsys, diff, out="whole")
    assert whole.rc == 0 and len(whole.manifest["chunks"]) == 1
    size = whole.manifest["chunks"][0]["prompt_bytes"]
    # The single-chunk prompt fits under max_bytes but not under max_bytes - reserve.
    tight = _plan_pack(tmp_path, capsys, diff, max_bytes=size + 10, reserve=100, out="tight")
    assert tight.rc in (0, 3), tight.err
    if tight.rc == 0:
        assert len(tight.manifest["chunks"]) >= 2
        for c in tight.manifest["chunks"]:
            assert c["prompt_bytes"] <= size + 10 - 100


def test_pack_bins_accepts_a_piece_that_exactly_fills_the_budget():
    def piece(idx: int, n: int):
        return cl.Piece(idx, f"f{idx}", "body", 1, 1, b"x" * n)

    assert len(cl._pack_bins([piece(0, 5), piece(1, 5)], 10)) == 1
    assert len(cl._pack_bins([piece(0, 5), piece(1, 6)], 10)) == 2
    assert len(cl._pack_bins([piece(0, 10)], 10)) == 1


@pytest.mark.parametrize("bad_nonce", ["ABCDEF0123456789", "abc", "0123456789abcdeg"])
def test_plan_rejects_a_malformed_marker_nonce_even_when_the_template_uses_it(
    tmp_path, capsys, bad_nonce
):
    plan = _plan_pack(
        tmp_path,
        capsys,
        _diff([("a.txt", 10)]),
        nonce=bad_nonce,
        template=_pack_template(nonce=bad_nonce),
    )
    assert plan.rc == 2
    assert "--marker-nonce" in plan.err


# ── record-result results path (symlink / FIFO / mode) ────────────────────────


def _record_to(capsys, results: Path, tmp_path: Path) -> int:
    prompt = tmp_path / "p.prompt"
    prompt.write_bytes(b"x")
    return _main(
        capsys,
        *("record-result", "--results", str(results), "--chunk-id", "chunk-001", "--lane", "agy"),
        *("--vendor", "agy", "--outcome", "ok", "--detail", "ok", "--prompt-file", str(prompt)),
    )[0]


def test_record_result_refuses_a_symlinked_results_path(tmp_path, capsys):
    target = tmp_path / "elsewhere.jsonl"
    target.write_text("")
    link = tmp_path / "results.jsonl"
    link.symlink_to(target)
    assert _record_to(capsys, link, tmp_path) == 2
    assert target.read_text() == ""


def test_record_result_on_a_fifo_exits_2_without_hanging(tmp_path, capsys):
    fifo = tmp_path / "results.jsonl"
    os.mkfifo(fifo)
    rcs: list[int] = []
    worker = threading.Thread(
        target=lambda: rcs.append(_record_to(capsys, fifo, tmp_path)), daemon=True
    )
    worker.start()
    worker.join(5)
    try:
        assert not worker.is_alive(), "record-result blocked on a FIFO"
        assert rcs == [2]
    finally:
        if worker.is_alive():
            fd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
            os.close(fd)
            worker.join(5)


def test_record_result_creates_the_results_file_0600(tmp_path, capsys):
    results = tmp_path / "results.jsonl"
    old = os.umask(0o022)
    try:
        assert _record_to(capsys, results, tmp_path) == 0
    finally:
        os.umask(old)
    assert oct(results.stat().st_mode & 0o777) == "0o600"


# ── second-review fixes: split budget, grid endpoint, collapse labels ─────────


def test_many_small_multi_heading_docs_that_fit_unsplit_do_not_reserve_outline_space(
    tmp_path, capsys
):
    heads = b"".join(f"## {'h' * 56} {i:02d}\n".encode() + b"body\n" for i in range(20))
    refs = _write_units(tmp_path, "refs", {f"d{i:03d}.md": heads for i in range(200)})
    tgts = _write_units(tmp_path, "tgts", {"t.md": b"t" * 3_000})
    # outlines of all 200 docs would be ~250 KB: more than the whole budget
    plan = _plan_grid(
        tmp_path,
        capsys,
        refs,
        tgts,
        max_bytes=100_000,
        extra=("--oversize", "split-md-h2", "--split-axis", "ref"),
    )
    assert plan.rc == 0, plan.err
    assert all(u["whole"] for u in plan.manifest["units"])
    assert len(plan.manifest["chunks"]) > 1
    assert "Heading outline" not in plan.prompt(1).decode()


def test_grid_tries_the_capacity_endpoint_that_stepping_would_skip():
    # refs 3 x 30k need a 90k bin; with target cap fixed at 10k the endpoint cR = 90_000 is not
    # on the 1,024 step grid from 30_000 (the nearest step below is 89_392).
    refs, tgts = _pieces("r", [30_000] * 3), _pieces("t", [10_000])
    ref_bins, tgt_bins = cl._choose_grid_bins(refs, tgts, 100_000)
    assert (len(ref_bins), len(tgt_bins)) == (1, 1)


def test_collapse_groups_on_the_raw_path_not_the_part_suffix():
    entries = [
        ("ref", "docs/guide/AGENTS.md", " (parts 1,2/5)"),
        ("ref", "docs/guide/OTHER.md", ""),
        ("target", "agents/a.md", ""),
    ]
    assert cl._collapse(entries) == [
        ("ref", "docs/guide/ (2 files)", ""),
        ("target", "agents/ (1 files)", ""),
    ]
    assert cl._render_list(entries[:1], False) == "docs/guide/AGENTS.md (parts 1,2/5)"


# ── unit-test authority round 2: fixed point and collapse pins (#2014) ────────


def _outline_heavy_md(extra_headings: int) -> bytes:
    heads = b"".join(f"### {'h' * 60} {i:05d}\n".encode() for i in range(extra_headings))
    return _md(12, 10_000) + heads


@pytest.mark.parametrize("b_size", [7_750, 8_000])
def test_split_reserves_the_outline_of_every_unit_that_splits_and_every_prompt_fits(
    tmp_path, capsys, b_size
):
    # A is split and carries a ~18 KB outline; B sits near the point where the outline
    # reserve decides whether B splits too. The reserve must be iterated until stable.
    refs = _write_units(
        tmp_path,
        "refs",
        {
            "A.md": _md(12, 10_000).replace(b"## Section", b"## " + b"h" * 1_500 + b" S"),
            "B.md": _md(10, b_size),
        },
    )
    tgts = _write_units(tmp_path, "tgts", {"t.md": b"t" * 1_000})
    plan = _plan_grid(
        tmp_path,
        capsys,
        refs,
        tgts,
        max_bytes=100_000,
        extra=("--oversize", "split-md-h2", "--split-axis", "ref"),
    )
    assert plan.rc == 0, plan.err
    assert all(c["prompt_bytes"] <= 100_000 for c in plan.manifest["chunks"])
    a = next(u for u in plan.manifest["units"] if u["path"].endswith("A.md"))
    assert a["whole"] is False


def test_outline_larger_than_the_unit_budget_exits_3_as_fixed_context_too_large(tmp_path, capsys):
    refs = _write_units(tmp_path, "refs", {"A.md": _outline_heavy_md(2_000)})
    tgts = _write_units(tmp_path, "tgts", {"t.md": b"t" * 1_000})
    plan = _plan_grid(
        tmp_path,
        capsys,
        refs,
        tgts,
        max_bytes=100_000,
        extra=("--oversize", "split-md-h2", "--split-axis", "ref"),
    )
    assert plan.rc == 3
    assert "fixed_context_too_large" in plan.err
    assert not plan.dir.exists()


def test_collapse_does_not_read_the_part_suffix_slash_as_a_path_separator():
    entries = [("ref", "c.md", " (part 1/3)"), ("ref", "d.md", " (part 2/3)")]
    assert cl._collapse(entries) == [("ref", "./ (2 files)", "")]


def test_record_result_refuses_a_non_regular_results_path_that_opens_fine(tmp_path, capsys):
    # /dev/null opens O_WRONLY without error, so only the fstat regular-file check refuses it.
    prompt = tmp_path / "p.prompt"
    prompt.write_bytes(b"x")
    rc, _, err = _main(
        capsys,
        *("record-result", "--results", "/dev/null", "--chunk-id", "chunk-001", "--lane", "agy"),
        *("--vendor", "agy", "--outcome", "ok", "--detail", "ok", "--prompt-file", str(prompt)),
    )
    assert rc == 2
    assert "not a regular file" in err


# ── consumption_status allowlist and prompt snapshots ─────────────────────────


@pytest.mark.parametrize("status", ["", "invalid_usage", "not_consumed", "bogus", "VERIFIED"])
def test_verify_run_accepts_only_verified_or_unverified_consumption(run3, capsys, status):
    plan, results = run3
    _all_ok(capsys, plan, results, skip=("chunk-002",))
    assert _record(capsys, results, plan, "chunk-002", "ok", status=status) == 0
    rc, out, _ = _verify(capsys, plan, results, "--allow-unparseable")
    assert rc == 1 and json.loads(out)["failed"][0]["id"] == "chunk-002"


@pytest.mark.parametrize("status", ["verified", "unverified"])
def test_verify_run_passes_verified_and_unverified_records(run3, capsys, status):
    plan, results = run3
    _all_ok(capsys, plan, results, skip=("chunk-002",))
    assert _record(capsys, results, plan, "chunk-002", "unparseable", status=status) == 0
    assert _verify(capsys, plan, results, "--allow-unparseable")[0] == 0


def test_verify_prompt_compares_a_snapshot_to_the_planned_hash(run3, capsys, tmp_path):
    plan, _ = run3
    manifest = str(plan.dir / "chunk-manifest.json")
    snap = tmp_path / "snap"
    snap.write_bytes(plan.prompt(2))
    base = ("verify-prompt", "--manifest", manifest, "--chunk-id", "chunk-002")
    assert _main(capsys, *base, "--file", str(snap))[0] == 0
    snap.write_bytes(plan.prompt(2) + b"x")
    assert _main(capsys, *base, "--file", str(snap))[0] == 1
    assert (
        _main(
            capsys,
            "verify-prompt",
            "--manifest",
            manifest,
            "--chunk-id",
            "chunk-099",
            "--file",
            str(snap),
        )[0]
        == 2
    )


def test_a_write_failing_mid_plan_leaves_no_partial_file_and_removes_a_fresh_out_dir(
    tmp_path, capsys, monkeypatch
):
    real_fdopen = os.fdopen
    calls = {"n": 0}

    class _FailingWrite:
        def __init__(self, fh):
            self._fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._fh.close()

        def write(self, data):
            raise OSError("disk full")

    def fdopen(fd, *args, **kwargs):
        calls["n"] += 1
        fh = real_fdopen(fd, *args, **kwargs)
        return _FailingWrite(fh) if calls["n"] == 2 else fh  # the manifest, after the chunk

    monkeypatch.setattr(cl.os, "fdopen", fdopen)
    planned = _plan_pack(tmp_path, capsys, _diff([("a.txt", 10)]))
    assert calls["n"] == 2
    assert planned.rc == 2 and "cannot write plan" in planned.err
    assert not planned.dir.exists()


def test_a_failing_fdopen_closes_the_raw_descriptor_and_removes_the_file(tmp_path):
    real_open, real_fdopen = os.open, os.fdopen
    opened: list[int] = []

    def tracking_open(*args, **kwargs):
        fd = real_open(*args, **kwargs)
        opened.append(fd)
        return fd

    def failing_fdopen(fd, *args, **kwargs):
        raise OSError("no file object")

    target = tmp_path / "f.bin"
    mp = pytest.MonkeyPatch()
    mp.setattr(cl.os, "open", tracking_open)
    mp.setattr(cl.os, "fdopen", failing_fdopen)
    try:
        with pytest.raises(OSError, match="no file object"):
            cl._write_private(target, b"data")
    finally:
        mp.undo()
    assert len(opened) == 1
    with pytest.raises(OSError):  # EBADF: the descriptor was closed, not leaked
        os.fstat(opened[0])
    assert not target.exists()
    assert real_fdopen is os.fdopen


def _direct_plan(mode, units, **kw):
    markers = cl.make_markers(mode, NONCE)
    template = b"H " + b" ".join(m.encode() for m in markers.values()) + b" T"
    return cl.plan_chunks(
        mode=mode,
        template=template,
        markers=markers,
        units=units,
        max_bytes=100_000,
        reserve_bytes=0,
        max_chunks=6,
        **kw,
    )


def test_direct_pack_plan_splits_md_without_a_split_axis():
    md = _md(4, 40_000)  # over the budget, splittable at ## headings
    unit = cl.Unit(0, "BIG.md", "body", "h", md, False)
    plan = _direct_plan("pack", [unit], oversize="split-md-h2")
    assert len(plan.chunks) >= 2  # derived axis 'body': the split was not silently disabled


def test_direct_grid_plan_split_without_a_split_axis_is_refused():
    units = [
        cl.Unit(0, "r.md", "ref", "h", _md(4, 40_000), False),
        cl.Unit(1, "t.md", "target", "h", b"t", False),
    ]
    with pytest.raises(cl.ChunkError) as exc:
        _direct_plan("grid", units, oversize="split-md-h2")
    assert exc.value.code == 2 and "split_axis" in str(exc.value)
