"""#2014 slice S1a — scripts/oversight/lib/chunked_review.sh (the chunk launch loop).

Drives the real sourced lib from a tiny bash driver, with fake `agy`/`codex` stubs first on PATH.
The stub records the byte size of every stdin it receives and follows a per-call script
(prose / truncate / fail). Same fixture pattern as test_vendor_prompt_consumption_guard.py
(#1718): the truncating stub keeps only a prefix of stdin and still reports SUCCESS, with
`usage.input_tokens` proportional to what it kept (4 bytes/token).

Hermetic: tmp_path only, no real vendor, no network. The plan is produced by chunk_logic itself,
so these tests also exercise the plan -> lane -> verify-run hand-off end to end.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from scripts.oversight import chunk_logic as cl
from tests.tmp_hygiene import child_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_LIB = _REPO_ROOT / "scripts" / "oversight" / "lib" / "chunked_review.sh"
NONCE = "0123456789abcdef"

_APPROVE = {
    "reviewer": "agy",
    "lens": "correctness+spec",
    "findings": [],
    "verdict": "approve",
    "summary": "STUB-APPROVE-REVIEW",
}

_AGY_STUB = """#!/usr/bin/env python3
import json, os, sys
data = sys.stdin.buffer.read()
state = os.environ["STUB_STATE"]
calls = json.load(open(os.path.join(state, "calls.json")))
count_path = os.path.join(state, "count")
n = int(open(count_path).read()) if os.path.exists(count_path) else 0
open(count_path, "w").write(str(n + 1))
with open(os.path.join(state, "sizes"), "a") as fh:
    fh.write(str(len(data)) + "\\n")
with open(os.path.join(state, "stdin-%d" % n), "wb") as fh:
    fh.write(data)
with open(os.path.join(state, "argv"), "a") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\\n")
call = calls[min(n, len(calls) - 1)]
if os.environ.get("STUB_TAMPER") and n == 0:
    with open(os.environ["STUB_TAMPER"], "wb") as fh:
        fh.write(b"TAMPERED PLANNED PROMPT")
if call.get("blank"):
    sys.stdout.write(call["blank"] if isinstance(call["blank"], str) else "\\n")
    sys.exit(0)
if call.get("exit"):
    sys.stderr.write("stub failure\\n")
    sys.exit(call["exit"])
keep = call.get("keep")
kept = len(data) if keep is None else min(keep, len(data))
review = json.loads(os.environ["STUB_REVIEW"])
if os.path.basename(sys.argv[0]) == "codex":
    sys.stdout.write("Plain prose from codex." if call.get("prose") else json.dumps(review))
    sys.exit(0)
resp = "Here is my prose review, no JSON." if call.get("prose") else json.dumps(review)
env = {"status": "SUCCESS", "conversation_id": "c", "response": resp,
       "usage": {"input_tokens": max(kept // 4, 1), "output_tokens": 50}}
sys.stdout.write(json.dumps(env))
"""

_DRIVER = r"""set -euo pipefail
source "$LIB"
on_chunk() {
    printf '%s %s\n' "$1" "$2" >> "$ONCHUNK_LOG"
    printf '%s\n' "$3" >> "$ONCHUNK_LOG.paths"
    [[ "$1" == "${ONCHUNK_FAIL_ON:-}" ]] && return 1
    return "${ONCHUNK_RC:-0}"
}
clobbering_callback() {
    manifest=x; results=y; out=z; rc=9; lane=q; dir=d; allow=1; loop_failed=1; input=/nope
    cid=c; prompt=p; vendor=v; extra=e; verify=v; detail=d; snapshot=s; cons=c; meta=m
    printf '%s %s\n' "$1" "$2" >> "$ONCHUNK_LOG"
}
noop_callback() { :; }
clobbering_callback2() {
    # variables the lane reads again after a callback returns (or on the next chunk)
    old_umask=000; timeout_sec=oops; on_chunk=noop_callback; vendor=codex; dir=/nope
    printf '%s %s\n' "$1" "$2" >> "$ONCHUNK_LOG"
}
greedy_callback() { cat > /dev/null; printf '%s %s\n' "$1" "$2" >> "$ONCHUNK_LOG"; }
args=(--vendor "$VENDOR" --lane "$LANE" --manifest "$MANIFEST" --results "$RESULTS" --timeout 30)
args+=(--on-chunk "${ON_CHUNK_NAME:-on_chunk}")
[[ -n "${ALLOW:-}" ]] && args+=(--allow-unparseable)
[[ -n "${INPUT:-}" ]] && args+=(--input "$INPUT")
drv_rc=0
# shellcheck disable=SC2086
chunked_review_run_lane "${args[@]}" ${LANE_TAIL:+-- $LANE_TAIL} || drv_rc=$?
printf 'RC=%s\nCLASS=%s\nDETAIL=%s\nVERIFY=%s\n' "$drv_rc" "${VENDOR_INVOKE_CLASS:-}" \
    "${VENDOR_INVOKE_DETAIL:-}" "${CHUNKED_REVIEW_VERIFY_JSON:-}"
"""


class Lane:
    def __init__(self, tmp_path: Path, calls: list[dict], *, reserve: int = 0, max_bytes=4000):
        self.tmp = tmp_path
        self.work = tmp_path / "work"
        self.work.mkdir(parents=True)
        self.state = tmp_path / "state"
        self.state.mkdir(parents=True)
        self.stub = tmp_path / "stub_bin"
        self.stub.mkdir(parents=True)
        for vendor in ("agy", "codex"):
            (self.stub / vendor).write_text(_AGY_STUB)
            (self.stub / vendor).chmod(0o755)
        self.set_calls(calls)
        (self.work / "driver.sh").write_text(_DRIVER)
        self.template = (
            f"HEAD\n@@HOS_CHUNK_PREAMBLE_{NONCE}@@## Diff\n@@HOS_CHUNK_BODY_{NONCE}@@\nTAIL\n"
        ).encode()
        self.diff = b"".join(
            f"diff --git a/f{i}.txt b/f{i}.txt\n@@ -1 +1 @@\n+".encode() + b"x" * 2200 + b"\n"
            for i in range(3)
        )
        (self.work / "t").write_bytes(self.template)
        (self.work / "in.diff").write_bytes(self.diff)
        rc = cl.main(
            ["plan", "--mode", "pack", "--template", str(self.work / "t")]
            + ["--marker-nonce", NONCE, "--max-bytes", str(max_bytes)]
            + ["--reserve-bytes", str(reserve), "--max-chunks", "6"]
            + ["--out-dir", str(self.work / "chunks"), "--label", "lib"]
            + ["--diff-file", str(self.work / "in.diff")]
        )
        assert rc == 0
        self.manifest_path = self.work / "chunks" / "chunk-manifest.json"
        self.manifest = json.loads(self.manifest_path.read_text())
        assert len(self.manifest["chunks"]) == 3
        self.results = self.work / "chunks" / "results.jsonl"
        self.onchunk = self.work / "onchunk.log"

    def set_calls(self, calls: list[dict]) -> None:
        (self.state / "calls.json").write_text(json.dumps(calls))

    def run(self, *, vendor="agy", lane="agy", env: dict | None = None, **flags) -> dict:
        e = {
            "PATH": f"{self.stub}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.tmp),
            "LIB": str(_LIB),
            "VENDOR": vendor,
            "LANE": lane,
            "MANIFEST": str(self.manifest_path),
            "RESULTS": str(self.results),
            "ONCHUNK_LOG": str(self.onchunk),
            "STUB_STATE": str(self.state),
            "STUB_REVIEW": json.dumps(_APPROVE),
            **{k.upper(): v for k, v in flags.items()},
            **(env or {}),
        }
        proc = subprocess.run(
            ["bash", str(self.work / "driver.sh")],
            env=child_env(e),
            capture_output=True,
            text=True,
            check=False,
        )
        assert "RC=" in proc.stdout, proc.stderr
        out = dict(line.split("=", 1) for line in proc.stdout.splitlines() if "=" in line)
        out["stderr"] = proc.stderr
        return out

    @property
    def records(self) -> list[dict]:
        if not self.results.exists():
            return []
        return [json.loads(line) for line in self.results.read_text().splitlines()]

    @property
    def sizes(self) -> list[int]:
        path = self.state / "sizes"
        return [int(x) for x in path.read_text().split()] if path.exists() else []

    def planned(self, n: int) -> bytes:
        return (self.work / "chunks" / f"chunk-{n:03d}.prompt").read_bytes()


def _suffix() -> bytes:
    proc = subprocess.run(
        ["bash", "-c", f'source "{_LIB}"; printf %s "$CHUNKED_REVIEW_REINFORCE_SUFFIX"'],
        env=child_env({"PATH": os.environ["PATH"], "HOME": "/nonexistent"}),
        capture_output=True,
        check=True,
    )
    return proc.stdout


# ── reserve (AR-8c) ───────────────────────────────────────────────────────────


def test_reserve_bytes_is_the_byte_length_of_the_reinforce_suffix():
    out = subprocess.run(
        ["bash", "-c", f'source "{_LIB}"; chunked_review_reserve_bytes'],
        env=child_env({"PATH": os.environ["PATH"], "HOME": "/nonexistent"}),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    suffix = _suffix()
    assert out == str(len(suffix)) and len(suffix) > len(suffix.decode())  # multibyte dash counted
    assert suffix.startswith(b"\n\nCRITICAL OUTPUT REQUIREMENT:")


# ── the lane loop ─────────────────────────────────────────────────────────────


def test_three_chunks_all_consumed_record_three_ok(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run()
    assert res["RC"] == "0" and res["VERIFY"] == ""
    assert [r["outcome"] for r in lane.records] == ["ok"] * 3
    assert [r["chunk_id"] for r in lane.records] == ["chunk-001", "chunk-002", "chunk-003"]
    assert {r["consumption_status"] for r in lane.records} == {"verified"}
    assert lane.sizes == [c["prompt_bytes"] for c in lane.manifest["chunks"]]
    assert lane.onchunk.read_text().splitlines() == [f"chunk-00{i} ok" for i in (1, 2, 3)]
    review = json.loads((lane.work / "chunks" / "chunk-002.agy.out").read_text())
    assert review["verdict"] == "approve"
    assert (lane.work / "chunks" / "chunk-001.agy.consumption.json").exists()
    assert "--sandbox --output-format json" in (lane.state / "argv").read_text().splitlines()[0]


def test_truncating_stub_on_chunk_2_is_unconsumed_fails_the_run_and_is_not_retried(tmp_path):
    lane = Lane(tmp_path, [{}, {"keep": 200}])
    res = lane.run()
    assert res["RC"] == "1"
    assert [(r["chunk_id"], r["outcome"]) for r in lane.records] == [
        ("chunk-001", "ok"),
        ("chunk-002", "unconsumed"),
    ]
    assert lane.records[1]["detail"] == "prompt_not_consumed"
    # one launch each for chunks 1 and 2: never retried, and chunk 3 was never launched
    assert len(lane.sizes) == 2
    verify = json.loads(res["VERIFY"])
    assert verify["missing"] == ["chunk-003"]
    assert verify["failed"][0]["outcome"] == "unconsumed"
    assert (res["CLASS"], res["DETAIL"]) == ("harness", "chunk_coverage_failed")
    # a review of a truncated prompt never surfaces
    assert (lane.work / "chunks" / "chunk-002.agy.out").read_text() == ""
    assert lane.onchunk.read_text().splitlines()[-1] == "chunk-002 unconsumed"


def test_prose_answer_gets_one_retry_and_the_planned_prompt_file_is_untouched(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}, {}])
    before = [lane.planned(i) for i in (1, 2, 3)]
    res = lane.run()
    assert res["RC"] == "0", res
    assert [r["outcome"] for r in lane.records] == ["ok"] * 3
    # chunk 1: planned bytes, then planned bytes + suffix to a separate file
    planned_size = lane.manifest["chunks"][0]["prompt_bytes"]
    assert lane.sizes[:2] == [planned_size, planned_size + len(_suffix())]
    assert (lane.state / "stdin-1").read_bytes() == before[0] + _suffix()
    assert [lane.planned(i) for i in (1, 2, 3)] == before  # AR-8: never overwritten
    # and the recorded hash is of the planned bytes, so the coverage gate passed
    assert lane.records[0]["prompt_sha256"] == lane.manifest["chunks"][0]["prompt_sha256"]


def test_prose_twice_is_unparseable_and_only_passes_with_the_flag(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}])
    res = lane.run()
    assert res["RC"] == "1"
    assert [r["outcome"] for r in lane.records] == ["unparseable"]
    assert len(lane.sizes) == 2  # one launch plus exactly one retry, then the loop stopped
    assert "prose review" in (lane.work / "chunks" / "chunk-001.agy.out").read_text()


def test_unparseable_continues_and_passes_with_allow_flag(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}])
    res = lane.run(allow="1")
    assert res["RC"] == "0"
    assert [r["outcome"] for r in lane.records] == ["unparseable"] * 3
    assert len(lane.sizes) == 6  # every chunk: first answer plus its one retry


def test_vendor_failure_records_failed_and_stops_the_loop(tmp_path):
    lane = Lane(tmp_path, [{"exit": 1}])
    res = lane.run()
    assert res["RC"] == "1"
    assert [(r["outcome"], r["detail"]) for r in lane.records] == [
        ("failed", "vendor_nonzero_exit")
    ]
    assert len(lane.sizes) == 1
    assert json.loads(res["VERIFY"])["missing"] == ["chunk-002", "chunk-003"]


def test_chunk_over_the_vendor_ceiling_is_refused_and_agy_is_never_launched(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(env={"VENDOR_INVOKE_MAX_BYTES_AGY": "1000"})
    assert res["RC"] == "1"
    assert [(r["outcome"], r["detail"]) for r in lane.records] == [("refused", "prompt_too_large")]
    assert lane.sizes == []


def test_reserve_lets_the_retry_fit_exactly_at_the_ceiling(tmp_path):
    reserve = len(_suffix())
    lane = Lane(tmp_path, [{"prose": True}, {}], reserve=reserve, max_bytes=4000 + reserve)
    top = max(c["prompt_bytes"] for c in lane.manifest["chunks"])
    ok = lane.run(env={"VENDOR_INVOKE_MAX_BYTES_AGY": str(top + reserve)})
    assert ok["RC"] == "0", ok
    assert max(lane.sizes) == top + reserve
    # one byte lower and the biggest chunk's retry is refused: the reserve is what made it fit
    lane2 = Lane(
        tmp_path / "second", [{"prose": True}, {}], reserve=reserve, max_bytes=4000 + reserve
    )
    low = lane2.run(env={"VENDOR_INVOKE_MAX_BYTES_AGY": str(top + reserve - 1)})
    assert low["RC"] == "1"
    assert any(r["outcome"] == "refused" for r in lane2.records)


def test_on_chunk_failure_stops_the_loop_and_fails_the_lane(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(onchunk_rc="1")
    assert res["RC"] == "1"
    assert len(lane.records) == 1 and len(lane.sizes) == 1


def test_on_chunk_failure_on_the_last_chunk_alone_still_fails_the_lane(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(onchunk_fail_on="chunk-003")
    assert res["RC"] == "1"
    assert (res["CLASS"], res["DETAIL"]) == ("harness", "chunk_coverage_failed")
    assert [r["outcome"] for r in lane.records] == ["ok"] * 3  # the gate alone would pass
    assert res["VERIFY"] == ""


def test_missing_on_chunk_callback_fails_the_lane(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(on_chunk_name="no_such_callback")
    assert res["RC"] == "1" and res["DETAIL"] == "chunk_coverage_failed"
    assert len(lane.sizes) == 1


def test_callback_reading_stdin_cannot_eat_the_chunk_listing(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(on_chunk_name="greedy_callback")
    assert res["RC"] == "0"
    assert [r["outcome"] for r in lane.records] == ["ok"] * 3


def test_unconsumed_and_failed_check_records_carry_the_consumption_status(tmp_path):
    lane = Lane(tmp_path, [{"keep": 200}])
    lane.run()
    assert lane.records[0]["outcome"] == "unconsumed"
    assert lane.records[0]["consumption_status"] == "not_consumed"
    # and verify-run rejects an `ok` record that says not_consumed
    rec = {**lane.records[0], "outcome": "ok"}
    lane.results.write_text(json.dumps(rec) + "\n")
    manifest = json.loads(lane.manifest_path.read_text())
    assert cl.verify_results(manifest, [rec], "agy", False)["failed"][0]["id"] == "chunk-001"


def test_timeout_must_be_a_positive_integer(tmp_path):
    lane = Lane(tmp_path, [{}])
    # the driver hard-codes --timeout 30, so call the function directly
    for bad in ("0", "00", "-1", "1.5", "", "abc"):
        proc = subprocess.run(
            [
                "bash",
                "-c",
                f'source "{_LIB}"; chunked_review_run_lane --vendor agy --lane agy '
                f'--manifest "{lane.manifest_path}" --results "{lane.results}" --timeout "{bad}"; '
                'echo "RC=$? DETAIL=$VENDOR_INVOKE_DETAIL"',
            ],
            env=child_env(
                {"PATH": f"{lane.stub}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        assert "RC=1 DETAIL=chunk_coverage_failed" in proc.stdout, (bad, proc.stdout, proc.stderr)
        assert "positive integer" in proc.stderr
    assert lane.sizes == [] and lane.records == []


def test_chunk_files_are_created_0600_and_the_callers_umask_is_restored(tmp_path):
    lane = Lane(tmp_path, [{}])
    proc = subprocess.run(
        [
            "bash",
            "-c",
            f'umask 022; source "{_LIB}"; chunked_review_run_lane --vendor agy --lane agy '
            f'--manifest "{lane.manifest_path}" --results "{lane.results}" --timeout 30; '
            'echo "RC=$? UMASK=$(umask)"',
        ],
        env=child_env(
            {
                "PATH": f"{lane.stub}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "STUB_STATE": str(lane.state),
                "STUB_REVIEW": json.dumps(_APPROVE),
            }
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert "RC=0 UMASK=0022" in proc.stdout, (proc.stdout, proc.stderr)
    files = [
        p
        for p in (lane.work / "chunks").iterdir()
        if p.suffix in (".out", ".json") or p.name.endswith(".jsonl")
    ]
    assert files
    for path in files:
        if path.name == "chunk-manifest.json":
            continue
        assert oct(path.stat().st_mode & 0o777) == "0o600", path.name


def _bash(lane: Lane, script: str, tmp_path: Path, timeout: int = 20):
    return subprocess.run(
        ["bash", "-c", f'source "{_LIB}"; {script}'],
        env=child_env(
            {"PATH": f"{lane.stub}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,  # an unfixed option loop spins forever: fail, do not hang
    )


def test_a_value_flag_as_the_last_argument_fails_closed_instead_of_looping(tmp_path):
    lane = Lane(tmp_path, [{}])
    full = f'--manifest "{lane.manifest_path}" --results "{lane.results}" --timeout 5'
    for flag in (
        "--vendor",
        "--lane",
        "--manifest",
        "--results",
        "--timeout",
        "--on-chunk",
        "--input",
    ):
        proc = _bash(
            lane,
            f"chunked_review_run_lane --vendor agy --lane agy {full} {flag}; "
            'echo "RC=$? DETAIL=$VENDOR_INVOKE_DETAIL"',
            tmp_path,
        )
        assert "RC=1 DETAIL=chunk_coverage_failed" in proc.stdout, (flag, proc.stdout)
        assert f"{flag} needs a value" in proc.stderr
    assert lane.sizes == [] and lane.records == []


def test_truncated_prompt_answered_in_prose_is_unconsumed_and_never_retried(tmp_path):
    lane = Lane(tmp_path, [{"keep": 200, "prose": True}])
    res = lane.run()
    assert res["RC"] == "1"
    assert len(lane.sizes) == 1  # exactly one vendor call: the check runs before any retry
    assert [(r["outcome"], r["consumption_status"]) for r in lane.records] == [
        ("unconsumed", "not_consumed")
    ]
    assert (lane.work / "chunks" / "chunk-001.agy.out").read_text() == ""


def test_a_retry_that_is_itself_truncated_is_unconsumed(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}, {"keep": 200, "prose": True}])
    res = lane.run()
    assert res["RC"] == "1"
    assert len(lane.sizes) == 2  # the first attempt was consumed, so one retry; then it stops
    assert [r["outcome"] for r in lane.records] == ["unconsumed"]


def test_whitespace_only_output_is_a_vendor_failure_not_unparseable(tmp_path):
    for vendor in ("agy", "codex"):
        lane = Lane(tmp_path / vendor, [{"blank": True}])
        res = lane.run(vendor=vendor, lane=vendor, allow="1")  # even with --allow-unparseable
        assert res["RC"] == "1", vendor
        assert [(r["outcome"], r["detail"]) for r in lane.records] == [("failed", "empty_output")]
        assert len(lane.sizes) == 1


def test_globals_from_a_previous_lane_are_cleared_on_an_early_failure(tmp_path):
    lane = Lane(tmp_path, [{}])
    proc = _bash(
        lane,
        "CHUNKED_REVIEW_OUTCOME=stale CHUNKED_REVIEW_CONSUMPTION_STATUS=stale "
        "CHUNKED_REVIEW_VERIFY_JSON=stale; chunked_review_run_lane --vendor agy --lane agy "
        "--manifest m --results r --timeout 0; "
        'echo "[$CHUNKED_REVIEW_OUTCOME][$CHUNKED_REVIEW_CONSUMPTION_STATUS]'
        '[$CHUNKED_REVIEW_VERIFY_JSON]"',
        tmp_path,
    )
    assert proc.stdout.strip() == "[][][]", proc.stdout


def test_a_failed_output_write_is_a_harness_failure_not_an_ok_chunk(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    lane = Lane(tmp_path, [{}])
    lane.results = lane.work / "results.jsonl"  # keep the results file writable
    chunks = lane.work / "chunks"
    chunks.chmod(0o500)
    try:
        res = lane.run()
    finally:
        chunks.chmod(0o700)
    assert res["RC"] == "1"
    assert [(r["outcome"], r["detail"]) for r in lane.records] == [
        ("failed", "output_write_failed")
    ]
    assert len(lane.sizes) == 1


def test_retry_build_checks_every_write(tmp_path):
    lane = Lane(tmp_path, [{}])
    snap = tmp_path / "snap"
    snap.write_bytes(b"planned")
    out = _bash(
        lane,
        f'_chunked_review_build_retry "{snap}" /dev/full; echo "full=$?"; '
        f'_chunked_review_build_retry "{snap}" "{tmp_path}/ok"; echo "ok=$?"',
        tmp_path,
    ).stdout
    assert "full=1" in out and "ok=0" in out
    assert (tmp_path / "ok").read_bytes() == b"planned" + _suffix()


def test_artifacts_are_namespaced_by_lane_and_paths_reach_the_callback(tmp_path):
    lane = Lane(tmp_path, [{}])
    assert lane.run()["RC"] == "0"
    other = {**_APPROVE, "summary": "CODEX-LANE"}
    assert (
        lane.run(vendor="codex", lane="codex", env={"STUB_REVIEW": json.dumps(other)})["RC"] == "0"
    )
    chunks = lane.work / "chunks"
    assert (
        json.loads((chunks / "chunk-001.agy.out").read_text())["summary"] == "STUB-APPROVE-REVIEW"
    )
    assert json.loads((chunks / "chunk-001.codex.out").read_text())["summary"] == "CODEX-LANE"
    paths = (lane.work / "onchunk.log.paths").read_text().split()
    assert (
        str(chunks / "chunk-001.agy.out") in paths and str(chunks / "chunk-001.codex.out") in paths
    )


def test_unsafe_lane_names_are_refused_before_any_work(tmp_path):
    lane = Lane(tmp_path, [{}])
    for bad in ("../x", "A", "a b", "", "-a", "a" * 33, "a/b"):
        proc = _bash(
            lane,
            f'chunked_review_run_lane --vendor agy --lane "{bad}" '
            f'--manifest "{lane.manifest_path}" '
            f'--results "{lane.results}" --timeout 5; echo "RC=$?"',
            tmp_path,
        )
        assert "RC=1" in proc.stdout, bad
    assert lane.sizes == [] and lane.records == []


def test_whitespace_of_any_kind_is_empty_output(tmp_path):
    for vendor in ("agy", "codex"):
        lane = Lane(tmp_path / vendor, [{"blank": " \t \r "}])
        res = lane.run(vendor=vendor, lane=vendor, allow="1")
        assert res["RC"] == "1", vendor
        assert [(r["outcome"], r["detail"]) for r in lane.records] == [("failed", "empty_output")]


def test_a_failed_retry_does_not_record_the_first_attempts_status(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}, {"exit": 1}])
    res = lane.run()
    assert res["RC"] == "1"
    assert [(r["outcome"], r["consumption_status"]) for r in lane.records] == [("failed", "")]
    assert len(lane.sizes) == 2


def test_a_planned_prompt_that_differs_from_the_manifest_is_never_sent(tmp_path):
    lane = Lane(tmp_path, [{}])
    (lane.work / "chunks" / "chunk-002.prompt").write_bytes(b"swapped after planning")
    res = lane.run()
    assert res["RC"] == "1"
    assert len(lane.sizes) == 1  # chunk 1 only: chunk 2 never reached the vendor
    assert [(r["chunk_id"], r["outcome"], r["detail"]) for r in lane.records][-1] == (
        "chunk-002",
        "failed",
        "chunk_coverage_failed",
    )


def test_the_vendor_and_the_retry_get_the_snapshot_not_a_replaced_planned_file(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}, {}])
    planned = lane.work / "chunks" / "chunk-001.prompt"
    original = planned.read_bytes()
    res = lane.run(env={"STUB_TAMPER": str(planned)})
    assert (lane.state / "stdin-0").read_bytes() == original
    # the retry is built from the snapshot, so it is still the planned bytes + suffix
    assert (lane.state / "stdin-1").read_bytes() == original + _suffix()
    # and the replaced planned file is caught: the record hashes the file as it is now
    assert res["RC"] == "1" and json.loads(res["VERIFY"])["sha_mismatch"] == ["chunk-001"]


def test_a_planted_symlink_at_an_output_path_is_replaced_never_followed(tmp_path):
    lane = Lane(tmp_path, [{}])
    chunks = lane.work / "chunks"
    victims = {}
    for name in ("chunk-001.agy.out", "chunk-001.agy.meta.json", "chunk-001.agy.consumption.json"):
        victim = tmp_path / f"victim-{name}"
        victim.write_text("PRECIOUS")
        (chunks / name).symlink_to(victim)
        victims[name] = victim
    res = lane.run()
    assert res["RC"] == "0", res
    for name, victim in victims.items():
        assert victim.read_text() == "PRECIOUS", name
        assert not (chunks / name).is_symlink() and (chunks / name).is_file()
    assert json.loads((chunks / "chunk-001.agy.out").read_text())["verdict"] == "approve"


def test_a_planted_symlink_to_a_directory_is_replaced_not_moved_into(tmp_path):
    lane = Lane(tmp_path, [{}])
    chunks = lane.work / "chunks"
    victims = {}
    for name in ("chunk-001.agy.out", "chunk-001.agy.meta.json", "chunk-001.agy.consumption.json"):
        victim = tmp_path / f"victim-dir-{name}"
        victim.mkdir()
        (chunks / name).symlink_to(victim, target_is_directory=True)
        victims[name] = victim
    res = lane.run()
    assert res["RC"] == "0", res
    for name, victim in victims.items():
        assert list(victim.iterdir()) == [], name
        assert not (chunks / name).is_symlink() and (chunks / name).is_file(), name
    assert json.loads((chunks / "chunk-001.agy.out").read_text())["verdict"] == "approve"


def test_publish_failure_returns_nonzero_and_leaves_no_temp_behind(tmp_path):
    bindir = tmp_path / "failbin"
    bindir.mkdir()
    fake = bindir / "python3"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    src = tmp_path / "src.txt"
    src.write_text("payload")
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    dest = dest_dir / "out.json"
    dest.write_text("original")
    proc = subprocess.run(
        ["bash", "-c", f'source "{_LIB}"; _chunked_review_publish "{src}" "{dest}"'],
        env=child_env({"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}),
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert proc.returncode == 1, proc
    assert dest.read_text() == "original"
    assert [p.name for p in dest_dir.iterdir()] == ["out.json"]


def test_input_flag_recomputes_diff_coverage(tmp_path):
    lane = Lane(tmp_path, [{}])
    assert lane.run(input=str(lane.work / "in.diff"))["RC"] == "0"
    lane2 = Lane(tmp_path / "t2", [{}])
    (lane2.work / "other.diff").write_bytes(lane2.diff + b"extra line\n")
    res = lane2.run(input=str(lane2.work / "other.diff"))
    assert res["RC"] == "1" and "input_sha256" in json.loads(res["VERIFY"])["coverage"]


def test_codex_lane_records_unverified_and_passes_vendor_flags_through(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(vendor="codex", lane="codex", lane_tail="--sandbox read-only")
    assert res["RC"] == "0"
    assert [r["outcome"] for r in lane.records] == ["ok"] * 3
    assert {r["consumption_status"] for r in lane.records} == {"unverified"}  # never "verified"
    assert {r["vendor"] for r in lane.records} == {"codex"}
    assert (lane.state / "argv").read_text().splitlines()[0] == (
        "exec -m gpt-6.2-sol -c model_reasoning_effort=high --sandbox read-only"
    )


def test_codex_prose_is_unparseable(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}])
    res = lane.run(vendor="codex", lane="codex")
    assert res["RC"] == "1"
    assert [(r["outcome"], r["consumption_status"]) for r in lane.records] == [
        ("unparseable", "unverified")
    ]


def test_missing_required_arguments_fail_closed_without_launching_a_vendor(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(vendor="claude")
    assert res["RC"] == "1" and res["DETAIL"] == "chunk_coverage_failed"
    assert lane.sizes == [] and lane.records == []


def test_an_unreadable_manifest_fails_closed(tmp_path):
    lane = Lane(tmp_path, [{}])
    lane.manifest_path.write_text("{broken")
    res = lane.run()
    assert res["RC"] == "1" and res["DETAIL"] == "chunk_coverage_failed"
    assert lane.sizes == []


def test_lib_can_be_sourced_twice_under_strict_mode(tmp_path):
    proc = subprocess.run(
        ["bash", "-c", f'set -euo pipefail; source "{_LIB}"; source "{_LIB}"; echo sourced'],
        env=child_env({"PATH": os.environ["PATH"], "HOME": str(tmp_path)}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.stdout.strip() == "sourced", proc.stderr


def _agy_chunk_direct(lane: Lane, tmp_path: Path, prelude: str) -> tuple[Path, Path, Path]:
    """Run chunked_review_agy_chunk once, outside the lane loop, after `prelude` (e.g. an
    override of an internal helper). Returns the published (review, meta, consumption) paths."""
    prompt = tmp_path / "direct.prompt"
    prompt.write_bytes(b"x" * 400)
    review, meta, cons = (tmp_path / n for n in ("d.out", "d.meta.json", "d.cons.json"))
    subprocess.run(
        [
            "bash",
            "-c",
            f'source "{_LIB}"; {prelude}\n'
            f'chunked_review_agy_chunk "{prompt}" 30 "{review}" "{meta}" "{cons}" || true\n'
            f'printf "%s %s" "$CHUNKED_REVIEW_OUTCOME" "${{VENDOR_INVOKE_DETAIL:-}}"'
            f' > "{tmp_path}/direct.outcome"',
        ],
        env=child_env(
            {
                "PATH": f"{lane.stub}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "STUB_STATE": str(lane.state),
                "STUB_REVIEW": json.dumps(_APPROVE),
            }
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    return review, meta, cons


def test_prose_then_empty_retry_does_not_publish_the_first_attempts_artifacts(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}, {"blank": True}])
    _, meta, cons = _agy_chunk_direct(lane, tmp_path, "")
    assert len(lane.sizes) == 2
    assert "verified" not in cons.read_text()
    assert "input_tokens" not in meta.read_text()


def test_prose_then_retry_build_failure_does_not_publish_the_first_attempts_artifacts(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}, {}])
    _, meta, cons = _agy_chunk_direct(lane, tmp_path, "_chunked_review_build_retry() { return 1; }")
    assert len(lane.sizes) == 1  # the retry was never launched
    assert "verified" not in cons.read_text()
    assert "input_tokens" not in meta.read_text()


def test_verify_prompt_failure_publishes_cons_and_leaves_no_sidecar_temps(tmp_path):
    lane = Lane(tmp_path, [{}])
    (lane.work / "chunks" / "chunk-001.prompt").write_bytes(b"swapped after planning")
    (lane.work / "chunks" / "chunk-001.agy.consumption.json").write_text("STALE")
    tmpdir = tmp_path / "tmpdir"
    tmpdir.mkdir()
    (lane.work / "driver.sh").write_text(
        _DRIVER.replace(
            'printf \'%s\\n\' "$3" >> "$ONCHUNK_LOG.paths"',
            'printf \'%s\\n\' "$3" >> "$ONCHUNK_LOG.paths"\n'
            '    cat "$4" > "$ONCHUNK_LOG.cons"\n'
            '    find "$TMPDIR" -type f > "$ONCHUNK_LOG.tmpls"',
            1,
        )
    )
    res = lane.run(env={"TMPDIR": str(tmpdir)})
    assert res["RC"] == "1" and res["DETAIL"] == "chunk_coverage_failed"
    assert [(r["outcome"], r["detail"]) for r in lane.records] == [
        ("failed", "chunk_coverage_failed")
    ]
    assert (Path(str(lane.onchunk) + ".cons")).read_text() == "{}"
    assert (lane.work / "chunks" / "chunk-001.agy.out").read_text() == ""
    assert (lane.work / "chunks" / "chunk-001.agy.meta.json").read_text() == "{}"
    # inspected while the callback runs: vendor_invoke's own temp dir is gone after exit
    names = Path(str(lane.onchunk) + ".tmpls").read_text().split()
    assert names and not [n for n in names if n.endswith((".out", ".cons"))], names


def test_verify_prompt_failure_with_failing_publish_leaves_no_stale_artifacts(tmp_path):
    lane = Lane(tmp_path, [{}])
    chunks = lane.work / "chunks"
    (chunks / "chunk-001.prompt").write_bytes(b"swapped after planning")
    stale = {n: chunks / f"chunk-001.agy.{n}" for n in ("out", "meta.json", "consumption.json")}
    for path in stale.values():
        path.write_text("STALE")
    (lane.work / "driver.sh").write_text(
        _DRIVER.replace(
            'source "$LIB"\n',
            'source "$LIB"\n_chunked_review_publish() { return 1; }\n',
            1,
        ).replace(
            'printf \'%s\\n\' "$3" >> "$ONCHUNK_LOG.paths"',
            'printf \'%s\\n\' "$3" >> "$ONCHUNK_LOG.paths"\n'
            '    ls -A "$(dirname "$4")" > "$ONCHUNK_LOG.ls"',
            1,
        )
    )
    res = lane.run()
    assert res["RC"] == "1" and res["DETAIL"] == "chunk_coverage_failed"
    seen = Path(str(lane.onchunk) + ".ls").read_text().split()
    assert not [n for n in seen if n.startswith("chunk-001.agy.")], seen
    assert [(r["outcome"], r["detail"]) for r in lane.records] == [
        ("failed", "chunk_coverage_failed")
    ]


def test_a_failed_retry_state_reset_aborts_before_the_retry_is_launched(tmp_path):
    lane = Lane(tmp_path, [{"prose": True}, {}])
    # `{}` writes succeed until agy has run once, so only the retry-entry reset fails
    _, meta, cons = _agy_chunk_direct(
        lane,
        tmp_path,
        "_chunked_review_put() { "
        f'[[ "$1" == \'{{}}\' && -e "{lane.state}/count" ]] && return 1; '
        'printf \'%s\' "$1" > "$2"; }',
    )
    assert len(lane.sizes) == 1  # attempt 1 only: the retry never ran
    assert (tmp_path / "direct.outcome").read_text() == "failed output_write_failed"
    assert "verified" not in cons.read_text() and "input_tokens" not in meta.read_text()


def test_codex_verify_prompt_failure_publishes_empty_artifacts_and_no_meta(tmp_path):
    lane = Lane(tmp_path, [{}])
    chunks = lane.work / "chunks"
    (chunks / "chunk-001.prompt").write_bytes(b"swapped after planning")
    (chunks / "chunk-001.codex.consumption.json").write_text("STALE")
    (chunks / "chunk-001.codex.out").write_text("STALE")
    res = lane.run(vendor="codex", lane="codex")
    assert res["RC"] == "1" and res["DETAIL"] == "chunk_coverage_failed"
    assert (chunks / "chunk-001.codex.out").read_text() == ""
    assert (chunks / "chunk-001.codex.consumption.json").read_text() == "{}"
    assert not (chunks / "chunk-001.codex.meta.json").exists()


def test_codex_success_leaves_no_consumption_sidecar_temp(tmp_path):
    lane = Lane(tmp_path, [{}, {}, {}])
    tmpdir = tmp_path / "tmpdir"
    tmpdir.mkdir()
    (lane.work / "driver.sh").write_text(
        _DRIVER.replace(
            'printf \'%s\\n\' "$3" >> "$ONCHUNK_LOG.paths"',
            'printf \'%s\\n\' "$3" >> "$ONCHUNK_LOG.paths"\n'
            '    find "$TMPDIR" -type f -name "*.cons" >> "$ONCHUNK_LOG.tmpls"',
            1,
        )
    )
    res = lane.run(vendor="codex", lane="codex", env={"TMPDIR": str(tmpdir)})
    assert res["RC"] == "0"
    leftovers = Path(str(lane.onchunk) + ".tmpls")
    assert not leftovers.exists() or leftovers.read_text().split() == []


def test_agy_attempt_one_vendor_failure_publishes_empty_object_consumption(tmp_path):
    lane = Lane(tmp_path, [{"exit": 1}])
    _, meta, cons = _agy_chunk_direct(lane, tmp_path, "")
    assert cons.read_text() == "{}" and meta.read_text() == "{}"
    assert (tmp_path / "direct.outcome").read_text().startswith("failed")


_BAD_CONSUMPTION = [
    "print('{}')",
    "print('garbage')",
    "print('')",
    'print(\'{"status": "bogus"}\')',
]


@pytest.mark.parametrize("emit", _BAD_CONSUMPTION)
def test_a_consumption_command_that_exits_0_without_a_valid_status_fails_closed(tmp_path, emit):
    lane = Lane(tmp_path, [{}])
    fake = tmp_path / "fake_logic.py"
    fake.write_text(emit + "\n")
    out = _bash(
        lane,
        f'_CHUNKED_REVIEW_REVIEW_LOGIC="{fake}"; VENDOR_INVOKE_BYTES=100; '
        f'_chunked_review_check_consumption "{tmp_path}/m" "{tmp_path}/c"; echo "rc=$?"; '
        'echo "o=$CHUNKED_REVIEW_OUTCOME c=$VENDOR_INVOKE_CLASS d=$VENDOR_INVOKE_DETAIL"',
        tmp_path,
    ).stdout
    assert "rc=1" in out
    assert "o=consumption_check_failed c=harness d=consumption_check_failed" in out


def test_a_callback_using_the_lanes_variable_names_cannot_change_the_run(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(on_chunk_name="clobbering_callback")
    assert res["RC"] == "0", res
    assert [(r["chunk_id"], r["outcome"]) for r in lane.records] == [
        ("chunk-001", "ok"),
        ("chunk-002", "ok"),
        ("chunk-003", "ok"),
    ]
    assert len(lane.onchunk.read_text().splitlines()) == 3


def test_agy_lane_rejects_extra_vendor_flags(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(lane_tail="--foo")
    assert res["RC"] == "1" and res["DETAIL"] == "chunk_coverage_failed"
    assert "only passed to codex" in res["stderr"]
    assert lane.sizes == [] and lane.records == []


def test_a_callback_clobbering_the_lanes_later_read_variables_cannot_change_the_run(tmp_path):
    lane = Lane(tmp_path, [{}])
    res = lane.run(on_chunk_name="clobbering_callback2")
    assert res["RC"] == "0", res
    assert [(r["outcome"], r["vendor"]) for r in lane.records] == [("ok", "agy")] * 3
    assert len(lane.onchunk.read_text().splitlines()) == 3  # on_chunk was not redirected


def test_a_callback_cannot_change_the_umask_the_lane_restores(tmp_path):
    lane = Lane(tmp_path, [{}])
    script = (
        f'umask 022; source "{_LIB}"; '
        "cb() { old_umask=000; rc=9; }; "
        f'chunked_review_run_lane --vendor agy --lane agy --manifest "{lane.manifest_path}" '
        f'--results "{lane.results}" --timeout 30 --on-chunk cb; echo "RC=$? UMASK=$(umask)"'
    )
    proc = subprocess.run(
        ["bash", "-c", script],
        env=child_env(
            {
                "PATH": f"{lane.stub}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "STUB_STATE": str(lane.state),
                "STUB_REVIEW": json.dumps(_APPROVE),
            }
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert "RC=0 UMASK=0022" in proc.stdout, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("status", ["verified", "unverified"])
def test_a_consumption_command_with_an_allowlisted_status_passes_and_stores_it(tmp_path, status):
    lane = Lane(tmp_path, [{}])
    fake = tmp_path / "fake_logic.py"
    fake.write_text(f'print(\'{{"status": "{status}"}}\')\n')
    out = _bash(
        lane,
        f'_CHUNKED_REVIEW_REVIEW_LOGIC="{fake}"; VENDOR_INVOKE_BYTES=100; '
        f'_chunked_review_check_consumption "{tmp_path}/m" "{tmp_path}/c"; echo "rc=$?"; '
        'echo "s=$CHUNKED_REVIEW_CONSUMPTION_STATUS o=${CHUNKED_REVIEW_OUTCOME:-}"',
        tmp_path,
    ).stdout
    assert f"rc=0\ns={status} o=" in out and "o=consumption_check_failed" not in out


@pytest.mark.parametrize("emit", _BAD_CONSUMPTION)
def test_a_rejected_consumption_status_is_not_left_in_the_status_variable(tmp_path, emit):
    lane = Lane(tmp_path, [{}])
    fake = tmp_path / "fake_logic.py"
    fake.write_text(emit.replace("'{}'", '\'{"status": "bogus"}\'') + "\n")
    out = _bash(
        lane,
        f'_CHUNKED_REVIEW_REVIEW_LOGIC="{fake}"; VENDOR_INVOKE_BYTES=100; '
        f'_chunked_review_check_consumption "{tmp_path}/m" "{tmp_path}/c"; '
        'echo "s=[$CHUNKED_REVIEW_CONSUMPTION_STATUS]"',
        tmp_path,
    ).stdout
    assert "s=[]" in out


def _nth_put_fails(tmp_path: Path, nth: int) -> str:
    counter = tmp_path / "put.count"
    return (
        "_chunked_review_put() { "
        f'if [[ "$1" == \'{{}}\' ]]; then n=$(cat "{counter}" 2>/dev/null || echo 0); '
        f'echo $((n + 1)) > "{counter}"; [[ $((n + 1)) -eq {nth} ]] && return 1; fi; '
        'printf \'%s\' "$1" > "$2"; }'
    )


@pytest.mark.parametrize("nth", [1, 2])
def test_a_failed_seed_write_stops_the_chunk_before_agy_runs(tmp_path, nth):
    lane = Lane(tmp_path, [{}])
    _agy_chunk_direct(lane, tmp_path, _nth_put_fails(tmp_path, nth))
    assert lane.sizes == []  # agy was never launched
    assert (tmp_path / "direct.outcome").read_text() == "failed output_write_failed"


def test_agy_vendor_failure_with_a_dead_salvage_still_publishes_empty_object_metadata(tmp_path):
    lane = Lane(tmp_path, [{"exit": 1}])
    fake = tmp_path / "dead_logic.py"
    fake.write_text("import sys\nsys.exit(1)\n")
    _, meta, cons = _agy_chunk_direct(lane, tmp_path, f'_CHUNKED_REVIEW_REVIEW_LOGIC="{fake}"')
    assert meta.read_text() == "{}" and cons.read_text() == "{}"
