"""Tests for bootstrap/pr_review.sh + scripts/automation/pr_review_cli.py (#1657).

W1-W14 per docs/v0.7.0/TECHNICAL-DESIGN-1657-overseer-review-objects.md §8.1
and the binding conditions in docs/v0.7.0/ADR-1657-overseer-review-objects.md
§3 (ARCH-3, ARCH-9, ARCH-10).

Runs the real `bootstrap/pr_review.sh` -> real `scripts/automation/pr_review_cli.py`
against a fixture repo tree with stubbed git/gh/curl/get_app_token.sh on PATH,
mirroring tests/automation/test_post_review_thread.py's harness idiom. Unlike
post_review_thread.sh, pr_review.sh shells out to a real python3 subprocess
running the real pr_review_cli.py, so the fixture tree also carries copies of
every module that CLI imports or loads by file path (scripts/automation/lib/*,
scripts/oversight/codeowners.py, scripts/framework/require_tier_ceiling.py)
plus controllable copies of scripts/framework/machine-accounts.env,
scripts/framework/protected_surfaces.txt, and .github/CODEOWNERS. The `gh`
stub serves `pulls/<n>`, `pulls/<n>/reviews`, `pulls/<n>/files` (GET) and
`pulls/<n>/reviews`, `pulls/<n>/requested_reviewers` (POST) from fixtures
keyed by env vars, and records every call (including POST stdin bodies) to
CAPTURE_FILE. No network access.
"""

import json
import os
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

import scripts.automation.pr_review_cli as cli
from scripts.automation.lib import overseer_second_review as osr
from tests.tmp_hygiene import child_env

BASH = shutil.which("bash") or "/bin/bash"
REPO_ROOT = Path(__file__).resolve().parents[2]
PR_REVIEW_SH = REPO_ROOT / "bootstrap" / "pr_review.sh"

DEFAULT_HEAD_SHA = "c" * 40  # real SHAs are 40 hex; the #2174 marker binds to one
DEFAULT_BASE_SHA = "b" * 40
DEFAULT_MERGE_BASE = "a" * 40  # what the git stub's `merge-base` prints
DEFAULT_AUTHOR = "hos-worker-hos[bot]"
DEFAULT_BOT_LOGIN = "fake-overseer-bot[bot]"
DEFAULT_HUMAN_REVIEWER = "hos-default-human"
INHERITED_TOKEN = "inherited-token-must-survive"

GET_APP_TOKEN_STUB = f"""#!/usr/bin/env bash
echo "GET_APP_TOKEN_CALLED_WITH:$*" >> "$CAPTURE_FILE"
if [[ "${{FAIL_TOKEN_MINT:-}}" == "1" ]]; then exit 1; fi
printf "export GH_TOKEN='fake-token-%s'\\n" "$2"
printf "export HOS_BOT_LOGIN='{DEFAULT_BOT_LOGIN}'\\n"
"""

GIT_STUB = """#!/usr/bin/env bash
echo "GIT_CALLED_WITH:$*" >> "$CAPTURE_FILE"
echo "GIT_GH_CONFIG_DIR:${GH_CONFIG_DIR:-<unset>}" >> "$CAPTURE_FILE"
if [[ -n "${GH_CONFIG_DIR:-}" && -d "$GH_CONFIG_DIR" ]]; then
    echo "GIT_GH_CONFIG_DIR_ENTRIES:$(ls -A "$GH_CONFIG_DIR" | wc -l)" >> "$CAPTURE_FILE"
fi
args=("$@")
n=${#args[@]}
is_get_url_origin=0
if [[ $n -ge 3 ]]; then
    a="${args[$((n-3))]}"; b="${args[$((n-2))]}"; c="${args[$((n-1))]}"
    if [[ "$a" == "remote" && "$b" == "get-url" && "$c" == "origin" ]]; then
        is_get_url_origin=1
    fi
fi
if [[ "$is_get_url_origin" == "1" ]]; then
    echo "${GIT_ORIGIN_URL:-https://github.com/test-owner/test-repo.git}"
fi
for a in "$@"; do
    if [[ "$a" == "merge-base" ]]; then echo "${GIT_MERGE_BASE:-}"; fi
done
exit 0
"""

# `gh api --include [--input -] <path> [--method <M>]` — emulate the
# HTTP/2 <status>\\r\\n\\r\\n<body> shape github.py::_run_gh parses, driven by
# env-var fixtures. Exit 0 for status<400, exit 1 otherwise (mirrors gh's own
# non-zero exit on API errors, which _run_gh relies on).
GH_STUB = r"""#!/usr/bin/env bash
echo "GH_CALLED_WITH:$*" >> "$CAPTURE_FILE"
echo "GH_TOKEN_SEEN:${GH_TOKEN:-}" >> "$CAPTURE_FILE"
# Only used by the SIGTERM-mid-flight test below — a deliberate stall so the
# test has a reliable window to deliver the signal while pr_review_cli.py is
# genuinely in flight. 0 (no sleep) for every other test.
sleep "${GH_STUB_SLEEP_SECONDS:-0}"

HAS_INPUT=0
for a in "$@"; do
    if [[ "$a" == "--input" ]]; then HAS_INPUT=1; fi
done

BODY=""
if [[ "$HAS_INPUT" == "1" ]]; then
    BODY="$(cat)"
    echo "GH_STDIN_BODY:$BODY" >> "$CAPTURE_FILE"
fi

PATH_ARG=""
for a in "$@"; do
    if [[ "$a" == /repos/* ]]; then PATH_ARG="$a"; break; fi
done

METHOD="GET"
prev=""
for a in "$@"; do
    if [[ "$prev" == "--method" ]]; then METHOD="$a"; fi
    prev="$a"
done

emit() {
    printf 'HTTP/2 %s\r\n\r\n%s' "$1" "$2"
}

case "$PATH_ARG" in
  */pulls/*/requested_reviewers*)
    if [[ "${FAIL_REQUEST_REVIEWER:-}" == "1" ]]; then
        emit 422 '{"message":"Reviews may only be requested from collaborators."}'
        exit 1
    fi
    emit 200 '{"id":1}'
    exit 0
    ;;
  */pulls/*/reviews*)
    if [[ "$METHOD" == "POST" ]]; then
        if [[ "${FAIL_SUBMIT_REVIEW:-}" == "1" ]]; then
            emit 500 '{"message":"server error"}'
            exit 1
        fi
        if [[ "${STALE_COMMIT:-}" == "1" ]]; then
            emit 422 '{"message":"commit_id is not part of the pull request"}'
            exit 1
        fi
        resp_json="$(python3 - "$BODY" "${MISMATCHED_STATE:-0}" "${AT_PATH_READBACK:-0}" <<'PYEOF'
import json, sys
body_json = json.loads(sys.argv[1])
event = body_json["event"]
rbody = body_json["body"]
cid = body_json["commit_id"]
state = "APPROVED" if event == "APPROVE" else "COMMENTED"
if sys.argv[2] == "1":
    state = "PENDING"
out_body = rbody
if sys.argv[3] == "1":
    out_body = "@/tmp/some-file"
resp = {
    "id": 9001,
    "state": state,
    "body": out_body,
    "commit_id": cid,
    "html_url": "https://github.com/test-owner/test-repo/pull/1#pullrequestreview-9001",
}
print(json.dumps(resp))
PYEOF
)"
        RC=$?
        if [[ "$RC" != "0" ]]; then exit 1; fi
        emit 200 "$resp_json"
        exit 0
    else
        emit 200 "${PR_REVIEWS_JSON:-[]}"
        exit 0
    fi
    ;;
  */pulls/*/files*)
    json_out="$(python3 - <<'PYEOF'
import json, os
files = [f for f in os.environ.get("PR_FILES", "README.md").split(" ") if f]
print(json.dumps([{"filename": f} for f in files]))
PYEOF
)"
    emit 200 "$json_out"
    exit 0
    ;;
  */pulls/*)
    json_out="$(python3 - <<'PYEOF'
import json, os
reviewers = [r for r in os.environ.get("PR_REQUESTED_REVIEWERS", "").split(" ") if r]
print(json.dumps({
    "head": {"sha": os.environ.get("PR_HEAD_SHA", "cccccccccccccccccccccccccccccccccccccccc")},
    "base": {"sha": os.environ.get("PR_BASE_SHA", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")},
    "user": {"login": os.environ.get("PR_AUTHOR", "hos-worker-hos[bot]")},
    "requested_reviewers": [{"login": r} for r in reviewers],
    "review_comments": int(os.environ.get("PR_REVIEW_COMMENTS", "0")),
}))
PYEOF
)"
    emit 200 "$json_out"
    exit 0
    ;;
  *)
    emit 404 '{"message":"not found"}'
    exit 1
    ;;
esac
"""

# Emulates revoke_app_token.sh's `curl -s -o /dev/null -w '%{http_code}' ...`
# usage: the real curl prints the response code to stdout (body discarded via
# -o /dev/null). Answer 204 (GitHub's real DELETE .../installation/token
# response) so the wrapper script's success path exercises cleanly.
CURL_STUB = """#!/usr/bin/env bash
echo "CURL_CALLED_WITH:$*" >> "$CAPTURE_FILE"
printf '204'
exit 0
"""

VALID_OVERSEER_BODY = (
    "**Executive summary:** Recommend approving this PR. "
    "Expected action: **APPROVE**. Not verified this run: nothing.\n"
)

DEFAULT_ENV = f"""BOT_WORKER_USERNAME="hos-worker-hos[bot]"
BOT_OVERSEER_USERNAME="{DEFAULT_BOT_LOGIN}"
BOT_HUMAN_USERNAME="scottthurlow-claude[bot]"
COPILOT_BOT_LOGIN="copilot[bot]"
BOT_ACCOUNTS="hos-worker-hos[bot] {DEFAULT_BOT_LOGIN} scottthurlow-claude[bot] copilot[bot]"
OVERSEER_CEILING="HIGH"
TIER_CEILING_CHECK_NAME="require-tier-ceiling"
HUMAN_REVIEWER="{DEFAULT_HUMAN_REVIEWER}"
"""

DEFAULT_PROTECTED_SURFACES = ".claude/agents/**\n"

DEFAULT_CODEOWNERS = "/.claude/agents/    @hos-default-human\n"


ROA = cli._load_require_overseer_approval()


def _stamp(codex=None, head=DEFAULT_HEAD_SHA):
    """The stamp line for `codex` (None is codex=none) on the stub PR's head."""
    return ROA.render_pin_stamp(head, codex)


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


class Harness:
    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.repo_root = tmp_path / "repo"
        self.repo_root.mkdir()

        bdir = self.repo_root / "bootstrap"
        bdir.mkdir()
        shutil.copy(PR_REVIEW_SH, bdir / "pr_review.sh")
        (bdir / "pr_review.sh").chmod(0o755)
        shutil.copy(REPO_ROOT / "bootstrap" / "revoke_app_token.sh", bdir / "revoke_app_token.sh")
        (bdir / "revoke_app_token.sh").chmod(0o755)
        _write_exec(bdir / "get_app_token.sh", GET_APP_TOKEN_STUB)
        lib_dir = bdir / "lib"
        lib_dir.mkdir()
        shutil.copy(
            REPO_ROOT / "bootstrap" / "lib" / "comment_format_check.sh",
            lib_dir / "comment_format_check.sh",
        )

        scripts_dir = self.repo_root / "scripts"
        scripts_dir.mkdir()
        shutil.copy(REPO_ROOT / "scripts" / "__init__.py", scripts_dir / "__init__.py")

        automation_dir = scripts_dir / "automation"
        automation_dir.mkdir()
        shutil.copy(
            REPO_ROOT / "scripts" / "automation" / "__init__.py",
            automation_dir / "__init__.py",
        )
        shutil.copy(
            REPO_ROOT / "scripts" / "automation" / "pr_review_cli.py",
            automation_dir / "pr_review_cli.py",
        )

        lib2_dir = automation_dir / "lib"
        lib2_dir.mkdir()
        for fname in (
            "__init__.py",
            "github.py",
            "merge_authority.py",
            "merge_config.py",
            "overseer_second_review.py",
            "untracked_code.py",
        ):
            shutil.copy(REPO_ROOT / "scripts" / "automation" / "lib" / fname, lib2_dir / fname)

        oversight_dir = scripts_dir / "oversight"
        oversight_dir.mkdir()
        shutil.copy(
            REPO_ROOT / "scripts" / "oversight" / "codeowners.py",
            oversight_dir / "codeowners.py",
        )
        for fname in ("second_review_logic.py", "validation_logic.py", "run_with_retry.sh"):
            shutil.copy(REPO_ROOT / "scripts" / "oversight" / fname, oversight_dir / fname)
        oversight_lib_dir = oversight_dir / "lib"
        oversight_lib_dir.mkdir()
        # The CLI resolves the Codex pin in this tree (#2631 S3): bash resolver, chain, conf.
        for fname in ("audit_log.py", "audit_log.sh", "vendor_invoke.sh"):
            shutil.copy(
                REPO_ROOT / "scripts" / "oversight" / "lib" / fname, oversight_lib_dir / fname
            )

        framework_dir = scripts_dir / "framework"
        framework_dir.mkdir()
        for fname in (
            "require_tier_ceiling.py",
            "require_overseer_approval.py",
            "require_human_approval.py",
            "requester_trust.py",  # imported at module top by merge_authority
            "codex-pin.conf",
        ):
            shutil.copy(REPO_ROOT / "scripts" / "framework" / fname, framework_dir / fname)
        (framework_dir / "machine-accounts.env").write_text(DEFAULT_ENV)
        (framework_dir / "protected_surfaces.txt").write_text(DEFAULT_PROTECTED_SURFACES)

        self.codeowners_path = self.repo_root / ".github" / "CODEOWNERS"
        self.codeowners_path.parent.mkdir(parents=True, exist_ok=True)
        self.codeowners_path.write_text(DEFAULT_CODEOWNERS)

        self.stub_bin = tmp_path / "stub_bin"
        self.stub_bin.mkdir()
        _write_exec(self.stub_bin / "git", GIT_STUB)
        _write_exec(self.stub_bin / "gh", GH_STUB)
        _write_exec(self.stub_bin / "curl", CURL_STUB)

        self.capture_file = tmp_path / "capture.log"
        self.capture_file.write_text("")

        self.body_file = tmp_path / "body.md"
        self.body_file.write_text(VALID_OVERSEER_BODY)

    def set_codeowners(self, text: str) -> None:
        self.codeowners_path.write_text(text)

    def set_overseer_handle(self, handle: str) -> None:
        """Rewrite BOT_OVERSEER_USERNAME in machine-accounts.env, keeping
        every other key at its DEFAULT_ENV value. Used to construct a G0b
        identity mismatch: GET_APP_TOKEN_STUB always exports a fixed
        HOS_BOT_LOGIN (mirroring a real mint's own env override, which
        env_overrides cannot pre-empt), so the mismatch must come from the
        configured overseer handle diverging from that fixed mint identity,
        not the other way around."""
        env_path = self.repo_root / "scripts" / "framework" / "machine-accounts.env"
        env_path.write_text(DEFAULT_ENV.replace(f'"{DEFAULT_BOT_LOGIN}"', f'"{handle}"', 1))

    @staticmethod
    def _with_default_expected_head(args):
        """D-0b (#2601): an approval names the head it proved. Existing tests
        predate the flag, so supply the stub PR's head unless the test set its
        own (an explicit --expected-head always wins)."""
        if "--no-default-expected-head" in args:
            return [a for a in args if a != "--no-default-expected-head"]
        if not args or args[0] != "submit-verdict" or "--expected-head" in args:
            return list(args)

        def flag_value(flag):
            if flag not in args:
                return None
            i = args.index(flag)
            return args[i + 1] if i + 1 < len(args) else None

        approves = (
            flag_value("--event") == "approve" or flag_value("--expected-action") == "APPROVE"
        )
        if not approves:
            return list(args)
        return [*args, "--expected-head", DEFAULT_HEAD_SHA]

    @staticmethod
    def _with_default_disposition(args):
        """D-0 (#2174): every overseer call carries --disposition. Existing
        tests predate the flag and exercise the guards, not the disposition,
        so supply the neutral one (AUTO_MERGE for an approve, PROPOSE_ONLY
        for a comment, HUMAN_REQUIRED for a reviewer request) unless the test
        set its own or opted out with --no-default-disposition. D-0b (#2601):
        `_with_default_expected_head`, which runs next, supplies the PROPOSE_ONLY
        default's --expected-head."""
        if "--no-default-disposition" in args:
            return [a for a in args if a != "--no-default-disposition"]
        if "--disposition" in args or "overseer" not in args or args[0] == "stamp-status":
            return list(args)
        if args[0] == "request-reviewer":
            return [*args, "--disposition", "HUMAN_REQUIRED"]
        if "approve" in args:
            return [*args, "--disposition", "AUTO_MERGE"]
        return [
            *args,
            "--disposition",
            "PROPOSE_ONLY",
            "--expected-action",
            "APPROVE",
        ]

    def osr_record(self, pr, vendorset, *, head=DEFAULT_HEAD_SHA, **over):
        """Write the overseer's own second-review record G1c reads (#2357 S1b), through the
        runner's atomic writer so it is private like a real one."""
        pin = osr.resolve_codex_pin(osr._MODULE_TOOLS_ROOT)
        assert pin is not None
        required = osr.vendors_list(vendorset)
        verdict = "not-required" if vendorset == "none" else "approve"
        rec = {
            "schema": 1,
            "check": osr.CHECK,
            "repo": "test-owner/test-repo",
            "pr": int(pr),
            "head_sha": head,
            "base_sha": DEFAULT_MERGE_BASE,
            "range": f"{DEFAULT_MERGE_BASE}..{head}",
            "tier": {"none": "LOW", "agy": "MEDIUM", "agy+codex": "HIGH"}[vendorset],
            "tier_sources": None,
            "vendors_required": required,
            "vendors_run": [] if vendorset == "none" else list(required),
            "status": "final",
            "verdict": verdict,
            "reason": osr.FINAL_REASON_FOR_VERDICT[verdict],
            "unresolved_findings": 0,
            "findings_file": None,
            "outfile": None,
            "files_reviewed": None if vendorset == "none" else 3,
            "binary_files": None if vendorset == "none" else 0,
            "hold_label_applied": None,
            "vendor_failures": [],
            "codex_model": pin.model if "codex" in required else None,
            "codex_effort": pin.effort if "codex" in required else None,
            "created_at": "2026-11-18T01:02:03Z",
        }
        rec.update(over)
        osr._atomic_write_json(osr._record_path(self.repo_root, int(pr), head, vendorset), rec)
        return rec

    def _with_default_osr_record(self, args):
        """G1c (#2357): an overseer approve needs the second-review record the runner would have
        written. Existing tests exercise other guards, so supply the record the argv tier needs
        unless a test opted out with --no-default-osr-record."""
        if "--no-default-osr-record" in args:
            return [a for a in args if a != "--no-default-osr-record"]
        if not (args and args[0] == "submit-verdict" and "overseer" in args):
            return list(args)
        if "--event" not in args or args[args.index("--event") + 1] != "approve":
            return list(args)
        pr = args[args.index("--pr") + 1]
        tier = args[args.index("--tier") + 1] if "--tier" in args else "LOW"
        needed = osr.required_vendorset("LOW" if tier == "SAFE" else tier)
        self.osr_record(pr, needed)
        return list(args)

    def run(self, args, env_overrides=None):
        args = self._with_default_osr_record(args)
        args = self._with_default_disposition(args)
        args = self._with_default_expected_head(args)
        env = {
            "PATH": f"{self.stub_bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "CAPTURE_FILE": str(self.capture_file),
            "HOME": str(self.tmp / "home"),
            "PR_HEAD_SHA": DEFAULT_HEAD_SHA,
            "PR_BASE_SHA": DEFAULT_BASE_SHA,
            "GIT_MERGE_BASE": DEFAULT_MERGE_BASE,
            "PR_AUTHOR": DEFAULT_AUTHOR,
            "PR_FILES": "README.md",
            "PR_REVIEWS_JSON": "[]",
            "PR_REQUESTED_REVIEWERS": "",
            "PR_REVIEW_COMMENTS": "0",
        }
        if env_overrides:
            env.update(env_overrides)
        # --repo goes after the subcommand token (args[0]) — the subcommand
        # is positional and must come first.
        full_args = [args[0], "--repo", "test-owner/test-repo", *args[1:]]
        return subprocess.run(
            [BASH, str(self.repo_root / "bootstrap" / "pr_review.sh"), *full_args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env=child_env(env),
        )

    def capture(self) -> str:
        return self.capture_file.read_text()


@pytest.fixture
def h(tmp_path):
    return Harness(tmp_path)


def _parse_stdout_json(result) -> dict:
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 1, f"expected exactly one stdout line, got: {result.stdout!r}"
    return json.loads(lines[0])


# --------------------------------------------------------------------------- #
# W1/W2 — verdict posts a review object, never a conversation comment
# --------------------------------------------------------------------------- #


def test_w1_comment_event_posts_review_not_issue_comment(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "123",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    cap = h.capture()
    assert "repos/test-owner/test-repo/pulls/123/reviews" in cap
    assert "gh issue comment" not in cap
    assert "/issues/123/comments" not in cap


def test_w2_approve_event_posts_approve_with_commit_id(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "123",
            "--event",
            "approve",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    cap = h.capture()
    stdin_lines = [line for line in cap.splitlines() if line.startswith("GH_STDIN_BODY:")]
    assert len(stdin_lines) == 1, cap
    payload = json.loads(stdin_lines[0][len("GH_STDIN_BODY:") :])
    assert payload["event"] == "APPROVE"
    assert payload["commit_id"] == DEFAULT_HEAD_SHA


# --------------------------------------------------------------------------- #
# W3-W5 — argument validation
# --------------------------------------------------------------------------- #


def test_w3_rejects_inline_body(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body",
            "inline text",
        ]
    )
    # TD-1657 §4.6 step 2: this is a usage error (exit 2), not an operational
    # failure — the same class argparse's own "unrecognized arguments" would
    # produce for an unknown --body flag (also verify-then-fix, #1657 PR-1
    # review round 4: this previously used err() and exited 1).
    assert result.returncode == 2, result.stderr
    assert "--body-file" in result.stderr


def test_w3_rejects_inline_body_equals_form(h):
    """`--body=<text>` must be caught too — the split-token match alone
    (`"$_arg" == "--body"`) missed the `=` form (also verify-then-fix,
    #1657 PR-1 review round 4)."""
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body=inline text",
        ]
    )
    assert result.returncode == 2, result.stderr
    assert "--body-file" in result.stderr


def test_w4_missing_tier_exits_2(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 2, result.stderr


def test_w4_missing_body_file_exits_2(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
        ]
    )
    assert result.returncode == 2, result.stderr


def test_w4_missing_body_file_path_in_enforce_mode_still_exits_2_with_envelope(h):
    """Also verify-then-fix (#1657 PR-1 review round 4): in
    HOS_COMMENT_FORMAT_MODE=enforce, a --body-file path that does not exist
    must still reach pr_review_cli.py's own G5 (exit 2, one JSON envelope)
    rather than being misread by the bash-level format check as a "missing
    **Executive summary:** heading" content violation and refused via
    err() — exit 1, no JSON, wrong reason."""
    missing_path = h.tmp / "does-not-exist.md"
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(missing_path),
        ],
        env_overrides={"HOS_COMMENT_FORMAT_MODE": "enforce"},
    )
    assert result.returncode == 2, result.stderr
    record = _parse_stdout_json(result)
    assert "body-file" in (record["error"] or "").lower()


def test_w5_request_changes_rejected(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "request_changes",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 2, result.stderr
    assert "post_review_thread.sh" in result.stderr


# --------------------------------------------------------------------------- #
# W6 — mint/revoke on both the success path and a failure path
# --------------------------------------------------------------------------- #


def test_w6_token_minted_and_revoked_on_success(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    cap = h.capture()
    assert "GET_APP_TOKEN_CALLED_WITH:--app overseer" in cap
    # bootstrap/revoke_app_token.sh's own curl invocation (MUST_FIX B, #1657
    # PR-1 review round 2) — --connect-timeout/--max-time (never absent, the
    # thing this fix adds) and -X DELETE against installation/token.
    assert (
        "CURL_CALLED_WITH:-s -o /dev/null -w %{http_code} --connect-timeout 10 --max-time 30 -X DELETE"
        in cap
    )
    assert "installation/token" in cap


def test_w6_token_revoked_on_failure_path(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"FAIL_SUBMIT_REVIEW": "1"},
    )
    assert result.returncode == 1, result.stderr
    cap = h.capture()
    assert (
        "CURL_CALLED_WITH:-s -o /dev/null -w %{http_code} --connect-timeout 10 --max-time 30 -X DELETE"
        in cap
    )


def test_w6_token_revoked_exactly_once_on_sigterm(h):
    """SHOULD_FIX 6 (#1657 PR-1 review round 4): a cron-imposed SIGTERM
    kills the script without ever running an EXIT-only trap, leaving the
    minted token live until natural expiry. Send SIGTERM mid-flight (after
    the mint succeeded, while pr_review_cli.py's GitHub fetch is
    deliberately stalled) and confirm the token is still revoked — exactly
    once, proving the idempotency guard as well as the trap itself."""
    env = {
        "PATH": f"{h.stub_bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
        "CAPTURE_FILE": str(h.capture_file),
        "HOME": str(h.tmp / "home"),
        "PR_HEAD_SHA": DEFAULT_HEAD_SHA,
        "PR_AUTHOR": DEFAULT_AUTHOR,
        "PR_FILES": "README.md",
        "PR_REVIEWS_JSON": "[]",
        "PR_REQUESTED_REVIEWERS": "",
        "PR_REVIEW_COMMENTS": "0",
        "GH_STUB_SLEEP_SECONDS": "5",
    }
    full_args = [
        "submit-verdict",
        "--repo",
        "test-owner/test-repo",
        "--app",
        "overseer",
        "--pr",
        "42",
        "--event",
        "comment",
        "--tier",
        "LOW",
        "--body-file",
        str(h.body_file),
        "--disposition",
        "PROPOSE_ONLY",
        "--expected-action",
        "APPROVE",
        "--expected-head",
        DEFAULT_HEAD_SHA,
    ]
    proc = subprocess.Popen(
        [BASH, str(h.repo_root / "bootstrap" / "pr_review.sh"), *full_args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=child_env(env),
        start_new_session=True,
    )
    try:
        # Poll (bounded, short interval) for the mint to have completed —
        # the process is genuinely in flight, stalled inside the (now
        # slow) GH_STUB call, once this line is present.
        deadline = 10.0
        waited = 0.0
        while waited < deadline:
            if "GET_APP_TOKEN_CALLED_WITH" in h.capture():
                break
            time.sleep(0.1)
            waited += 0.1
        else:
            proc.kill()
            pytest.fail("mint never happened within the poll deadline")

        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)

    assert proc.returncode == -signal.SIGTERM, (proc.returncode, proc.stderr.read())
    cap = h.capture()
    revoke_calls = [
        line
        for line in cap.splitlines()
        if line.startswith("CURL_CALLED_WITH") and "installation/token" in line
    ]
    assert len(revoke_calls) == 1, cap


# --------------------------------------------------------------------------- #
# W7 — the envelope is exactly one JSON object on every exit code
# --------------------------------------------------------------------------- #

_ENVELOPE_KEYS = {"schema_version", "subcommand", "pr", "app_role", "not_verified", "error"}


def test_w7_envelope_exit_0(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()


def test_w7_envelope_exit_1(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"FAIL_SUBMIT_REVIEW": "1"},
    )
    assert result.returncode == 1, result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()


def test_w7_envelope_exit_2(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 2, result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()


def test_w7_envelope_exit_3(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "CRITICAL",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()


# --------------------------------------------------------------------------- #
# W8-W10 — the trigger set, "must not widen" pinned at the script level
# --------------------------------------------------------------------------- #


def test_w8_low_tier_non_protected_refuses_no_post(h):
    result = h.run(
        # Scoping without a disposition is unchanged but now reachable only for
        # non-overseer callers (D-0 makes --disposition mandatory for overseer).
        ["request-reviewer", "--app", "worker", "--pr", "42", "--tier", "LOW"],
        env_overrides={"PR_FILES": "README.md"},
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "no_qualifying_trigger"
    cap = h.capture()
    assert "requested_reviewers" not in cap


def test_w9_protected_surface_requests_codeowners_login(h):
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "LOW"],
        env_overrides={"PR_FILES": ".claude/agents/overseer.md"},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["requested"] is True
    assert record["resolution_source"] == "codeowners"
    cap = h.capture()
    stdin_lines = [line for line in cap.splitlines() if line.startswith("GH_STDIN_BODY:")]
    assert len(stdin_lines) == 1, cap
    payload = json.loads(stdin_lines[0][len("GH_STDIN_BODY:") :])
    assert payload == {"reviewers": ["hos-default-human"]}


def test_w10_critical_tier_requests_regardless_of_protected_surface(h):
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md"},
    )
    assert result.returncode == 0, result.stderr
    cap = h.capture()
    assert "requested_reviewers" in cap
    stdin_lines = [line for line in cap.splitlines() if line.startswith("GH_STDIN_BODY:")]
    assert len(stdin_lines) == 1, cap


def test_explicit_reviewer_leading_at_is_stripped(h):
    """SHOULD_FIX 5 (#1657 PR-1 review round 4): an explicit `--reviewer
    @someone` must have its leading '@' stripped before the bot-account and
    PR-author self-request checks (which compare against un-prefixed
    logins) and before the POST — GitHub itself 422s a "@login" reviewer
    request."""
    result = h.run(
        [
            "request-reviewer",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--tier",
            "CRITICAL",
            "--reviewer",
            "@carol",
        ],
        env_overrides={"PR_FILES": "README.md"},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["requested"] is True
    assert record["resolved_reviewer"] == "carol"
    cap = h.capture()
    stdin_lines = [line for line in cap.splitlines() if line.startswith("GH_STDIN_BODY:")]
    assert len(stdin_lines) == 1, cap
    payload = json.loads(stdin_lines[0][len("GH_STDIN_BODY:") :])
    assert payload == {"reviewers": ["carol"]}


# --------------------------------------------------------------------------- #
# W11-W12 — idempotency, and the livelock guard (ARCH-9: APPROVED and COMMENTED)
# --------------------------------------------------------------------------- #


def test_w11_already_requested_skips(h):
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md", "PR_REQUESTED_REVIEWERS": "hos-default-human"},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["skipped"] is True
    assert record["skip_reason"] == "already_requested"
    cap = h.capture()
    assert "requested_reviewers" not in cap


def test_w12_livelock_guard_approved_review_on_head_skips(h):
    """The livelock guard: decide_merge_authority returns HUMAN_REQUIRED on an
    outstanding request from human_reviewer before it ever checks for a human
    approval, so a re-request after approval flips an approved PR back to
    HUMAN_REQUIRED every cycle. Covers ARCH-9's APPROVED case."""
    reviews = json.dumps(
        [
            {
                "user": {"login": "hos-default-human"},
                "state": "APPROVED",
                "commit_id": DEFAULT_HEAD_SHA,
            }
        ]
    )
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md", "PR_REVIEWS_JSON": reviews},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["skipped"] is True
    assert record["skip_reason"] == "already_reviewed_head"
    cap = h.capture()
    assert "requested_reviewers" not in cap


def test_w12_livelock_guard_commented_review_on_head_skips(h):
    """ARCH-9's COMMENTED case: I2's predicate is 'any review state', not
    just APPROVED — a COMMENTED review on the current head also suppresses
    the request (it costs a notification, never a gate, and the human
    demonstrably already has that head in view)."""
    reviews = json.dumps(
        [
            {
                "user": {"login": "hos-default-human"},
                "state": "COMMENTED",
                "commit_id": DEFAULT_HEAD_SHA,
            }
        ]
    )
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md", "PR_REVIEWS_JSON": reviews},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["skipped"] is True
    assert record["skip_reason"] == "already_reviewed_head"
    cap = h.capture()
    assert "requested_reviewers" not in cap


# --------------------------------------------------------------------------- #
# W13 — G1: never approve above OVERSEER_CEILING
# --------------------------------------------------------------------------- #


def test_w13_above_ceiling_approve_refused(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "CRITICAL",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "above_ceiling_approve"
    # SHOULD_FIX 3 (#1657 PR-1 review round 4): the refusal payload must
    # still pin the evaluated commit, not leave commit_id null.
    assert record["commit_id"] == DEFAULT_HEAD_SHA
    cap = h.capture()
    stdin_lines = [line for line in cap.splitlines() if line.startswith("GH_STDIN_BODY:")]
    assert not stdin_lines, cap


def test_w13b_self_authored_approve_refused_carries_commit_id(h):
    """SHOULD_FIX 3 (#1657 PR-1 review round 4) — the G2 self_authored
    refusal must also pin commit_id, not leave it null."""
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"PR_AUTHOR": DEFAULT_BOT_LOGIN},
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "self_authored"
    assert record["commit_id"] == DEFAULT_HEAD_SHA


# --------------------------------------------------------------------------- #
# MUST_FIX 1 (#1657 PR-1 review round 4) — --app never authorizes approve on
# its own; only the overseer app role may clear G1/G2 and post an APPROVE.
# --------------------------------------------------------------------------- #


def test_worker_app_cannot_approve_even_when_otherwise_eligible(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "worker",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "approve_requires_overseer_identity"
    assert record["commit_id"] == DEFAULT_HEAD_SHA
    cap = h.capture()
    stdin_lines = [line for line in cap.splitlines() if line.startswith("GH_STDIN_BODY:")]
    assert not stdin_lines, cap


def test_human_app_cannot_approve(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "human",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "approve_requires_overseer_identity"


def test_worker_app_comment_event_unaffected_by_approve_identity_gate(h):
    """Non-approve events must not be touched by the new G0 gate — a
    worker-app `comment` still posts normally."""
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "worker",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    cap = h.capture()
    assert "repos/test-owner/test-repo/pulls/42/reviews" in cap


def test_overseer_app_can_still_approve_when_otherwise_eligible(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["posted"] is True


# --------------------------------------------------------------------------- #
# MUST_FIX 2 (#1657 PR-1 review round 4) — an explicit --repo that does not
# match the local checkout's own origin remote is refused before any GitHub
# call is made.
# --------------------------------------------------------------------------- #


def test_explicit_repo_mismatching_origin_is_refused_before_any_gh_call(h):
    # h.run() itself always injects `--repo test-owner/test-repo` ahead of
    # these args; argparse's default store action keeps the *last*
    # occurrence of a repeated flag, so appending a second, mismatching
    # --repo here is what the CLI actually sees.
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
            "--repo",
            "some-other-org/some-other-repo",
        ]
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "repo_scope_mismatch"
    cap = h.capture()
    assert "GH_CALLED_WITH" not in cap


def test_explicit_repo_matching_origin_still_works(h):
    """An explicit --repo that matches origin's own slug must still work —
    this guard is scoped to a mismatch only."""
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr


# --------------------------------------------------------------------------- #
# W14 — fail-closed on an unevaluable trigger (0 changed files)
# --------------------------------------------------------------------------- #


def test_w14_empty_changed_files_fails_closed_exit_1(h):
    result = h.run(
        ["request-reviewer", "--app", "worker", "--pr", "42", "--tier", "LOW"],
        env_overrides={"PR_FILES": ""},
    )
    assert result.returncode == 1, result.stderr
    assert "changed files" in (result.stdout + result.stderr)
    cap = h.capture()
    assert "requested_reviewers" not in cap


# --------------------------------------------------------------------------- #
# W15 — an unreadable/undecodable --body-file must still exit 2 with exactly
# one JSON envelope, never an uncaught traceback (MUST_FIX 1, code-reviewer
# finding on #1657 PR-1: UnicodeDecodeError is a ValueError subclass, not an
# OSError, so it previously propagated uncaught through main()).
# --------------------------------------------------------------------------- #


def test_w15_invalid_utf8_body_file_exits_2_with_clean_envelope(h):
    bad_body = h.tmp / "bad_body.md"
    bad_body.write_bytes(b"\xff\xfe not valid utf-8")
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(bad_body),
        ]
    )
    assert result.returncode == 2, result.stderr
    assert "Traceback" not in result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()
    assert "unreadable" in (record.get("error") or "")


# --------------------------------------------------------------------------- #
# W16 — a failed token mint (TD §4.7); and revoke_token's GH_TOKEN branch
# must not error when no token was ever minted (SHOULD_FIX 2, code-reviewer
# finding on #1657 PR-1). Two cases (SHOULD_FIX E, #1657 PR-1 review round
# 2): W16a is the realistic production scenario — GH_TOKEN and HOS_BOT_LOGIN
# both come from the same get_app_token.sh call, so a real mint failure
# leaves both unset and this exits 1 per TD §4.7, not 0. W16b is a distinct,
# clearly-labelled second case with HOS_BOT_LOGIN forced into the
# environment independently of the mint (e.g. carried over from elsewhere in
# the caller's process) — worth covering because it is the one case where
# TD §4.7's "proceed without a token" text is reachable, but it is not the
# realistic single-mint-failure scenario and must not be mistaken for one.
# --------------------------------------------------------------------------- #


def test_w16a_token_mint_failure_realistic_no_override_exits_1(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"FAIL_TOKEN_MINT": "1"},
    )
    assert result.returncode == 1, result.stderr
    assert "failed to mint" in result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()
    error = (record.get("error") or "").lower()
    # SHOULD_FIX F: the mint failure must be named explicitly, not reported
    # as if HOS_BOT_LOGIN were simply misconfigured.
    assert "mint failed" in error
    assert "next cycle" in error
    cap = h.capture()
    assert "GET_APP_TOKEN_CALLED_WITH:--app overseer" in cap
    assert "CURL_CALLED_WITH:-s -o /dev/null" not in cap


def test_w16b_failed_mint_does_not_leak_inherited_identity(h):
    """#2117: a failed mint must never proceed under an identity inherited
    from the caller. The wrapper scrubs HOS_BOT_LOGIN / GH_TOKEN before the
    mint, so a forced HOS_BOT_LOGIN no longer survives the failure: the result
    is the same exit 1 as W16a, and nothing is revoked (the inherited token is
    the caller's)."""
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={
            "FAIL_TOKEN_MINT": "1",
            "HOS_BOT_LOGIN": DEFAULT_BOT_LOGIN,
            "GH_TOKEN": INHERITED_TOKEN,
        },
    )
    assert result.returncode == 1, result.stderr
    assert "failed to mint" in result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()
    cap = h.capture()
    assert "GET_APP_TOKEN_CALLED_WITH:--app overseer" in cap
    assert "CURL_CALLED_WITH" not in cap
    assert INHERITED_TOKEN not in cap


# --------------------------------------------------------------------------- #
# #2117 — only a token this wrapper minted is revoked; an inherited GH_TOKEN
# belongs to the caller (e.g. the cron cycle's own installation token).
# --------------------------------------------------------------------------- #


def _comment_args(h, app):
    return [
        "submit-verdict",
        "--app",
        app,
        "--pr",
        "42",
        "--event",
        "comment",
        "--tier",
        "LOW",
        "--body-file",
        str(h.body_file),
    ]


def test_inherited_token_not_revoked_or_used_on_failed_mint(h):
    result = h.run(
        _comment_args(h, "overseer"),
        env_overrides={"FAIL_TOKEN_MINT": "1", "GH_TOKEN": INHERITED_TOKEN},
    )
    assert result.returncode == 1, result.stderr
    cap = h.capture()
    assert "CURL_CALLED_WITH" not in cap
    assert INHERITED_TOKEN not in cap


def test_inherited_token_not_revoked_on_non_minting_app(h):
    # An --app outside worker|overseer|human never mints; whatever happens in
    # the CLI, the caller's token must not be revoked on exit.
    h.run(_comment_args(h, "bogus"), env_overrides={"GH_TOKEN": INHERITED_TOKEN})
    cap = h.capture()
    # argparse rejects the unknown --app before any gh/git call, so the
    # inherited token never reaches a stub that could record it here;
    # merge_authority's tests cover the "CLI sees it untouched" side.
    assert "GET_APP_TOKEN_CALLED_WITH" not in cap
    assert "CURL_CALLED_WITH" not in cap


def test_successful_mint_revokes_exactly_the_minted_token(h):
    result = h.run(
        _comment_args(h, "overseer"),
        env_overrides={"GH_TOKEN": INHERITED_TOKEN},
    )
    assert result.returncode == 0, result.stderr
    cap = h.capture()
    revoke_calls = [
        line
        for line in cap.splitlines()
        if line.startswith("CURL_CALLED_WITH") and "installation/token" in line
    ]
    assert len(revoke_calls) == 1, cap
    assert "Authorization: token fake-token-overseer" in revoke_calls[0]
    assert INHERITED_TOKEN not in cap
    assert "GH_TOKEN_SEEN:fake-token-overseer" in cap
    assert "GIT_GH_CONFIG_DIR:<unset>" in cap


def test_failed_mint_gives_gh_an_empty_config_dir_removed_on_exit(h):
    """#2117: after the scrub and a failed mint, gh must not fall back to the
    host's stored login. The CLI sees GH_CONFIG_DIR pointing at an empty dir,
    which the wrapper removes on exit."""
    result = h.run(_comment_args(h, "overseer"), env_overrides={"FAIL_TOKEN_MINT": "1"})
    assert result.returncode == 1, result.stderr
    cap = h.capture()
    dirs = {
        line.split(":", 1)[1] for line in cap.splitlines() if line.startswith("GIT_GH_CONFIG_DIR:")
    }
    assert len(dirs) == 1 and "<unset>" not in dirs, cap
    assert "GIT_GH_CONFIG_DIR_ENTRIES:0" in cap
    assert not Path(dirs.pop()).exists()


# --------------------------------------------------------------------------- #
# W17 — MUST_FIX A (privacy, #1657 PR-1 review round 2): a raw e-mail-shaped
# CODEOWNERS owner co-listed with a usable human owner must never appear in
# the printed envelope, on the request, both idempotent-skip, and failure
# outcome paths. (The no_qualifying_trigger refusal payload is already
# minimized and does not carry codeowners_owners at all — not exercised
# here.)
# --------------------------------------------------------------------------- #

MIXED_EMAIL_CODEOWNERS = "README.md @carol dev@example.com\n"


def test_w17_request_path_never_leaks_email_owner(h):
    h.set_codeowners(MIXED_EMAIL_CODEOWNERS)
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md"},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["requested"] is True
    assert record["resolved_reviewer"] == "carol"
    assert "dev@example.com" not in result.stdout


def test_w17_already_requested_skip_never_leaks_email_owner(h):
    h.set_codeowners(MIXED_EMAIL_CODEOWNERS)
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md", "PR_REQUESTED_REVIEWERS": "carol"},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["skipped"] is True
    assert record["skip_reason"] == "already_requested"
    assert "dev@example.com" not in result.stdout


def test_w17_already_reviewed_head_skip_never_leaks_email_owner(h):
    h.set_codeowners(MIXED_EMAIL_CODEOWNERS)
    reviews = json.dumps(
        [{"user": {"login": "carol"}, "state": "APPROVED", "commit_id": DEFAULT_HEAD_SHA}]
    )
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md", "PR_REVIEWS_JSON": reviews},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["skipped"] is True
    assert record["skip_reason"] == "already_reviewed_head"
    assert "dev@example.com" not in result.stdout


def test_w17_failed_request_never_leaks_email_owner(h):
    h.set_codeowners(MIXED_EMAIL_CODEOWNERS)
    result = h.run(
        ["request-reviewer", "--app", "overseer", "--pr", "42", "--tier", "CRITICAL"],
        env_overrides={"PR_FILES": "README.md", "FAIL_REQUEST_REVIEWER": "1"},
    )
    assert result.returncode == 1, result.stderr
    record = _parse_stdout_json(result)
    assert record.get("resolved_reviewer") == "carol"
    assert "dev@example.com" not in result.stdout


# --------------------------------------------------------------------------- #
# W18 — MUST_FIX D (reliability, #1657 PR-1 review round 2): an ambiguous
# submit_pull_review failure (connection lost after the request was sent,
# response unparseable) cannot produce two review objects. The gh stub's
# GH_STUB always creates exactly one review server-side on a POST it
# accepts; AMBIGUOUS_THEN_FOUND simulates "the POST landed but the response
# was lost" by failing the POST once (ambiguous, no parseable status) while
# a matching review is already visible on the very next reviews GET — the
# real duplicate-risk scenario this fix exists to close.
# --------------------------------------------------------------------------- #


AMBIGUOUS_SUBMIT_GH_STUB = r"""#!/usr/bin/env bash
echo "GH_CALLED_WITH:$*" >> "$CAPTURE_FILE"

HAS_INPUT=0
for a in "$@"; do
    if [[ "$a" == "--input" ]]; then HAS_INPUT=1; fi
done
BODY=""
if [[ "$HAS_INPUT" == "1" ]]; then
    BODY="$(cat)"
    echo "GH_STDIN_BODY:$BODY" >> "$CAPTURE_FILE"
fi

PATH_ARG=""
for a in "$@"; do
    if [[ "$a" == /repos/* ]]; then PATH_ARG="$a"; break; fi
done

METHOD="GET"
prev=""
for a in "$@"; do
    if [[ "$prev" == "--method" ]]; then METHOD="$a"; fi
    prev="$a"
done

emit() {
    printf 'HTTP/2 %s\r\n\r\n%s' "$1" "$2"
}

case "$PATH_ARG" in
  */pulls/*/reviews*)
    if [[ "$METHOD" == "POST" ]]; then
        # Simulate "request reached GitHub, response lost" — empty stdout,
        # no parseable HTTP status line, non-zero exit. This is exactly the
        # ambiguous case submit_pull_review is called with retries=0 for
        # (MUST_FIX D): before that fix, _run_gh's generic retry loop would
        # have retried this blindly and could have double-posted.
        exit 1
    else
        # The first reviews GET is the preamble read (before this write's
        # POST attempt); every subsequent GET is a post-failure recheck
        # (after it). PR_REVIEWS_JSON_RECHECK lets a test model the write
        # actually having landed server-side despite the ambiguous POST
        # response — served only from the second GET onward, so the G4
        # preamble skip-check still sees pre-write state and the ambiguous
        # POST path is genuinely exercised. Defaults to PR_REVIEWS_JSON so
        # tests that don't care about the distinction see one consistent
        # view, as before.
        COUNT_FILE="${CAPTURE_FILE}.reviews_get_count"
        N=0
        if [[ -f "$COUNT_FILE" ]]; then N="$(cat "$COUNT_FILE")"; fi
        N=$((N + 1))
        echo "$N" > "$COUNT_FILE"
        if [[ "$N" -gt 1 ]]; then
            emit 200 "${PR_REVIEWS_JSON_RECHECK:-${PR_REVIEWS_JSON:-[]}}"
        else
            emit 200 "${PR_REVIEWS_JSON:-[]}"
        fi
        exit 0
    fi
    ;;
  */pulls/*)
    json_out="$(python3 - <<'PYEOF2'
import json, os
print(json.dumps({
    "head": {"sha": os.environ.get("PR_HEAD_SHA", "cccccccccccccccccccccccccccccccccccccccc")},
    "base": {"sha": os.environ.get("PR_BASE_SHA", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")},
    "user": {"login": os.environ.get("PR_AUTHOR", "hos-worker-hos[bot]")},
    "requested_reviewers": [],
    "review_comments": 0,
}))
PYEOF2
)"
    emit 200 "$json_out"
    exit 0
    ;;
  *)
    emit 404 '{"message":"not found"}'
    exit 1
    ;;
esac
"""


def test_w18_ambiguous_post_response_recovers_without_duplicate_post(h):
    """An ambiguous first POST (no parseable status, connection-lost shape)
    followed by a recheck that finds the review already landed — with the
    body byte-identical to what was just posted — must report success
    WITHOUT issuing a second POST — a second POST here is exactly what
    would create a duplicate review object.

    The preamble read (before the write) sees nothing yet, so G4 does not
    skip and the write is genuinely attempted; only the post-failure
    recheck (after the write) sees the landed review, via
    PR_REVIEWS_JSON_RECHECK — modelling the write having actually reached
    GitHub despite the lost response."""
    _write_exec(h.stub_bin / "gh", AMBIGUOUS_SUBMIT_GH_STUB)
    reviews_after = json.dumps(
        [
            {
                "id": 9001,
                "user": {"login": DEFAULT_BOT_LOGIN},
                "state": "COMMENTED",
                "commit_id": DEFAULT_HEAD_SHA,
                "body": cli._with_interim_signoff(
                    VALID_OVERSEER_BODY, "PROPOSE_ONLY", "APPROVE", DEFAULT_HEAD_SHA
                ).rstrip("\n")
                + "\n\n"
                + _stamp(None)
                + "\n\n"
                + osr.check_marker(pr=42, head_sha=DEFAULT_HEAD_SHA, record=None)
                + "\n",
                "html_url": "https://github.com/test-owner/test-repo/pull/1#pullrequestreview-9001",
            }
        ]
    )
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"PR_REVIEWS_JSON": "[]", "PR_REVIEWS_JSON_RECHECK": reviews_after},
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["posted"] is True
    assert record["review_id"] == 9001
    assert any("ambiguous" in nv for nv in record["not_verified"])
    cap = h.capture()
    posts = [line for line in cap.splitlines() if "GH_STDIN_BODY:" in line]
    # Exactly one POST body was ever sent — the ambiguous failure must not
    # have triggered a second POST once the recheck found the review.
    assert len(posts) == 1, cap


def test_w18_ambiguous_post_response_not_found_reports_failure_no_duplicate(h):
    """The complementary case: the recheck genuinely finds nothing (the
    ambiguous POST really did fail server-side too). This must report
    failure — never fabricate success — and must NOT retry the POST
    in-process (#1657 PR-1 review round 3): the recovery direction is a
    single recheck, then defer to the next cron cycle's preamble read, not
    an in-process retry loop."""
    _write_exec(h.stub_bin / "gh", AMBIGUOUS_SUBMIT_GH_STUB)
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"PR_REVIEWS_JSON": "[]"},
    )
    assert result.returncode == 1, result.stderr
    record = _parse_stdout_json(result)
    assert record.get("posted") in (None, False)
    assert "outcome indeterminate" in (record.get("error") or "")
    assert "next cron cycle" in (record.get("error") or "")
    cap = h.capture()
    posts = [line for line in cap.splitlines() if "GH_STDIN_BODY:" in line]
    # Exactly one POST attempt — no in-process retry.
    assert len(posts) == 1, cap


# --------------------------------------------------------------------------- #
# S — Finding 1 (#1657 codex adversarial-security second review, CWE-863),
# exercised end to end through the real bash wrapper: the acting identity
# (HOS_BOT_LOGIN, as get_app_token.sh actually minted it) not matching
# ctx.config.overseer_handle (BOT_OVERSEER_USERNAME) must refuse an approve,
# distinctly from the pre-existing --app-only G0 refusal. GET_APP_TOKEN_STUB
# always exports a fixed HOS_BOT_LOGIN (mirroring a real mint's own env
# export, which no caller-supplied env var can pre-empt), so the mismatch is
# constructed via Harness.set_overseer_handle() on the configured side
# instead — the two are equivalent from G0b's point of view, since it only
# ever compares them to each other.
# --------------------------------------------------------------------------- #


def test_s_approve_refuses_when_minted_identity_mismatches_overseer_handle(h):
    # GET_APP_TOKEN_STUB always exports a fixed HOS_BOT_LOGIN (mirroring a
    # real mint's own env export, which a caller-supplied env var cannot
    # pre-empt) — so the mismatch is constructed from the configured
    # overseer handle side instead.
    h.set_overseer_handle("some-other-bot[bot]")
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 3, result.stderr
    record = _parse_stdout_json(result)
    # D-1 (#2174) catches the mismatch before G0b: every overseer call carries
    # a disposition (D-0), and a disposition requires the matching identity.
    assert record["refusal_reason"] == "disposition_requires_overseer_identity"
    assert record["commit_id"] == DEFAULT_HEAD_SHA
    cap = h.capture()
    stdin_lines = [line for line in cap.splitlines() if line.startswith("GH_STDIN_BODY:")]
    assert not stdin_lines, cap


def test_s_approve_succeeds_when_minted_identity_matches_overseer_handle(h):
    """The matching case, stated explicitly (complements
    test_overseer_app_can_still_approve_when_otherwise_eligible, which relies
    on the fixture's default minted HOS_BOT_LOGIN already matching
    BOT_OVERSEER_USERNAME without naming that as the thing under test)."""
    h.set_overseer_handle(DEFAULT_BOT_LOGIN)
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "approve",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["posted"] is True


def test_s_comment_unaffected_by_identity_mismatch(h):
    """A mismatched configured overseer handle must not block a comment
    verdict that claims no disposition (D-1 applies to dispositions only)."""
    h.set_overseer_handle("some-other-bot[bot]")
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "worker",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ]
    )
    assert result.returncode == 0, result.stderr
    record = _parse_stdout_json(result)
    assert record["posted"] is True


# --------------------------------------------------------------------------- #
# SHOULD_FIX (added to the same #1657 batch, coordinator-relayed
# security-reviewer finding): bootstrap/pr_review.sh does its own bash-level
# argv scan to decide which --app value to mint a token for, entirely
# separate from pr_review_cli.py's argparse, which decides which identity is
# *authorized* (G0/G0b above). A divergence between the two would be a
# mint/authorize mismatch — exactly the vulnerability class Finding 1 closes.
# Today every constructible divergent case is safe by accident: argparse's
# own strictness refuses to parse before any handler (hence any POST) can
# run. This is a pinned regression test for that invariant, deliberately NOT
# a unification of the two parsers (out of scope for this change — see the
# coordinator's explicit instruction not to half-refactor the wrapper's
# argv contract in this pass).
#
# `_run_wrapper_capture_argv` replaces `python3` on PATH with a stub that
# records the exact argv pr_review.sh would have handed to the real CLI
# (never running it), and reads back which --app value (if any)
# GET_APP_TOKEN_STUB was invoked with — the two independent decisions this
# test compares.
# --------------------------------------------------------------------------- #

PYTHON_ARGV_CAPTURE_STUB = """#!/usr/bin/env bash
shift
printf '%s\\n' "$@" > "$PY_ARGV_CAPTURE"
echo '{"schema_version":1,"subcommand":null,"pr":null,"app_role":null,"not_verified":[],"error":null}'
exit 0
"""


def _run_wrapper_capture_argv(h, full_argv):
    """Run the real bootstrap/pr_review.sh with `full_argv` passed through
    verbatim (no automatic --repo injection, unlike Harness.run()), with
    `python3` shadowed by a stub that captures argv and never runs the real
    CLI. Returns (minted_app_or_None, py_argv_or_None) — `minted_app` is the
    --app value bash's own scan decided to mint a token for (None if it
    decided not to mint at all); `py_argv` is the exact argv that would have
    reached argparse.
    """
    py_stub_dir = h.tmp / "py_argv_stub_bin"
    py_stub_dir.mkdir(exist_ok=True)
    _write_exec(py_stub_dir / "python3", PYTHON_ARGV_CAPTURE_STUB)
    py_argv_capture = h.tmp / "py_argv_capture.txt"
    if py_argv_capture.exists():
        py_argv_capture.unlink()
    env = {
        "PATH": f"{py_stub_dir}:{h.stub_bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
        "CAPTURE_FILE": str(h.capture_file),
        "HOME": str(h.tmp / "home"),
        "PY_ARGV_CAPTURE": str(py_argv_capture),
    }
    subprocess.run(
        [BASH, str(h.repo_root / "bootstrap" / "pr_review.sh"), *full_argv],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=child_env(env),
    )
    cap = h.capture()
    minted_app = None
    for line in cap.splitlines():
        if line.startswith("GET_APP_TOKEN_CALLED_WITH:--app "):
            minted_app = line[len("GET_APP_TOKEN_CALLED_WITH:--app ") :].strip()
    py_argv = py_argv_capture.read_text().splitlines() if py_argv_capture.exists() else None
    return minted_app, py_argv


def _assert_no_mint_authorize_divergence(minted_app, py_argv):
    """If bash never decided to mint, there is nothing to compare — no token
    means no privileged call is reachable. Otherwise, feed the exact same
    argv through the real argparse parser: either it refuses to parse at all
    (safe — no handler, hence no POST, is reachable), or it must resolve
    --app to the identical value bash minted for."""
    if minted_app is None:
        return
    assert py_argv is not None, "bash minted a token but python3 was never invoked"
    parser = cli._build_parser()
    try:
        args = parser.parse_args(py_argv)
    except cli._UsageExit:
        return
    assert args.app == minted_app, (minted_app, py_argv, args.app)


def test_app_role_agreement_equals_form(h):
    full_argv = [
        "submit-verdict",
        "--repo",
        "test-owner/test-repo",
        "--pr",
        "42",
        "--event",
        "comment",
        "--tier",
        "LOW",
        "--body-file",
        str(h.body_file),
        "--app=overseer",
    ]
    minted_app, py_argv = _run_wrapper_capture_argv(h, full_argv)
    assert minted_app == "overseer"
    _assert_no_mint_authorize_divergence(minted_app, py_argv)


def test_app_role_agreement_space_form(h):
    full_argv = [
        "submit-verdict",
        "--repo",
        "test-owner/test-repo",
        "--pr",
        "42",
        "--event",
        "comment",
        "--tier",
        "LOW",
        "--body-file",
        str(h.body_file),
        "--app",
        "overseer",
    ]
    minted_app, py_argv = _run_wrapper_capture_argv(h, full_argv)
    assert minted_app == "overseer"
    _assert_no_mint_authorize_divergence(minted_app, py_argv)


def test_app_role_agreement_missing_value_never_mints(h):
    """A dangling --app with no following value: bash's `_prev_arg` check
    only fires on the *next* iteration, so a trailing --app is never picked
    up — bash correctly declines to mint, and argparse independently refuses
    to parse ('expected one argument')."""
    full_argv = [
        "submit-verdict",
        "--repo",
        "test-owner/test-repo",
        "--pr",
        "42",
        "--event",
        "comment",
        "--tier",
        "LOW",
        "--body-file",
        str(h.body_file),
        "--app",
    ]
    minted_app, py_argv = _run_wrapper_capture_argv(h, full_argv)
    assert minted_app is None
    _assert_no_mint_authorize_divergence(minted_app, py_argv)


def test_app_role_agreement_repeated_flag_last_wins_both_sides(h):
    full_argv = [
        "submit-verdict",
        "--repo",
        "test-owner/test-repo",
        "--pr",
        "42",
        "--event",
        "comment",
        "--tier",
        "LOW",
        "--body-file",
        str(h.body_file),
        "--app",
        "worker",
        "--app",
        "overseer",
    ]
    minted_app, py_argv = _run_wrapper_capture_argv(h, full_argv)
    assert minted_app == "overseer"
    parser = cli._build_parser()
    args = parser.parse_args(py_argv)
    assert args.app == "overseer"
    _assert_no_mint_authorize_divergence(minted_app, py_argv)


def test_app_role_agreement_after_double_dash_argparse_refuses(h):
    """`--app overseer` appearing after a `--` positional-separator: bash's
    naive scan has no concept of `--` and still picks it up (mints
    'overseer'), but argparse never saw a --app before `--` (required-
    argument error) and treats the tokens after `--` as unrecognized
    positionals — a usage error either way, so no handler (hence no POST)
    is ever reachable despite bash's mint. This is the exact
    divergence-risk shape the security-reviewer's finding named; pinned so a
    future argparse behaviour change cannot silently make this shape
    resolve successfully in a way that disagrees with bash's mint."""
    full_argv = [
        "submit-verdict",
        "--repo",
        "test-owner/test-repo",
        "--pr",
        "42",
        "--event",
        "comment",
        "--tier",
        "LOW",
        "--body-file",
        str(h.body_file),
        "--",
        "--app",
        "overseer",
    ]
    minted_app, py_argv = _run_wrapper_capture_argv(h, full_argv)
    assert minted_app == "overseer"
    parser = cli._build_parser()
    with pytest.raises(cli._UsageExit):
        parser.parse_args(py_argv)
    _assert_no_mint_authorize_divergence(minted_app, py_argv)


def test_w18_stale_content_review_does_not_short_circuit_as_success(h):
    """A same-bot, same-head, same-state review from a PRIOR cycle with
    DIFFERENT body content must not be mistaken for the write that just
    failed ambiguously (#1657 PR-1 review round 3, MUST_FIX). G4
    deliberately permits multiple distinct COMMENT reviews on the same head
    SHA across cycles — its own comparison is byte-identical — so a stale-
    content review here is an entirely ordinary object to find, not proof
    this write landed. Reproduces the exact scenario code-reviewer verified
    live against the pre-fix code: cycle N posts body A (review R1), cycle
    N+1 computes updated body B (new findings) on the same head and its
    POST fails ambiguously; the recheck must not treat R1 as a match for
    body B."""
    _write_exec(h.stub_bin / "gh", AMBIGUOUS_SUBMIT_GH_STUB)
    stale_reviews = json.dumps(
        [
            {
                "id": 8001,
                "user": {"login": DEFAULT_BOT_LOGIN},
                "state": "COMMENTED",
                "commit_id": DEFAULT_HEAD_SHA,
                "body": "stale verdict body from a prior cycle, not what was just posted\n",
                "html_url": "https://github.com/test-owner/test-repo/pull/1#pullrequestreview-8001",
            }
        ]
    )
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"PR_REVIEWS_JSON": stale_reviews},
    )
    assert result.returncode == 1, result.stderr
    record = _parse_stdout_json(result)
    assert record.get("posted") in (None, False)
    assert record.get("review_id") != 8001
    assert "outcome indeterminate" in (record.get("error") or "")
    cap = h.capture()
    posts = [line for line in cap.splitlines() if "GH_STDIN_BODY:" in line]
    # Exactly one POST attempt — no in-process retry, and the stale review
    # must not have short-circuited a second POST either.
    assert len(posts) == 1, cap


# --------------------------------------------------------------------------- #
# #2174 — non-merge dispositions: reviewer trigger, interim sign-off marker,
# G6 idempotency, audit records, and the D-0..D-5 guards.
# TD: docs/v0.7.0/TECHNICAL-DESIGN-2174-overseer-interim-signoff.md §6.
# --------------------------------------------------------------------------- #

HEAD40 = DEFAULT_HEAD_SHA
MARKER_PREFIX = "<!-- hos:overseer-interim-signoff"


def _body(h, action_text="APPROVE", extra=""):
    h.body_file.write_text(
        f"**Executive summary:** narrative. Expected action: **{action_text}**. "
        f"Not verified this run: nothing.\n{extra}"
    )


def _verdict(h, disposition, action, event="comment", tier="LOW", env=None, extra_args=()):
    return h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            event,
            "--tier",
            tier,
            "--body-file",
            str(h.body_file),
            "--disposition",
            disposition,
            "--expected-action",
            action,
            *extra_args,
        ],
        env_overrides=env,
    )


def _posted_body(h):
    lines = [x for x in h.capture().splitlines() if x.startswith("GH_STDIN_BODY:")]
    assert len(lines) == 1, h.capture()
    return json.loads(lines[0][len("GH_STDIN_BODY:") :])["body"]


def _audit_records(h):
    root = h.repo_root / "audit" / "log"
    return (
        [json.loads(p.read_text()) for p in sorted(root.rglob("*.json"))] if root.exists() else []
    )


def _reviewer_args(disposition):
    return [
        "request-reviewer",
        "--app",
        "overseer",
        "--pr",
        "42",
        "--tier",
        "LOW",
        "--disposition",
        disposition,
    ]


@pytest.mark.parametrize("disposition", ["HUMAN_REQUIRED", "PROPOSE_ONLY"])
def test_w_hr_1_non_merge_disposition_requests_human_below_ceiling(h, disposition):
    result = h.run(_reviewer_args(disposition), env_overrides={"PR_FILES": "README.md"})
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["requested"] is True
    assert record["trigger"]["non_merge_disposition"] is True
    assert record["disposition"] == disposition
    cap = h.capture()
    assert cap.count("requested_reviewers") == 1
    recs = _audit_records(h)
    assert len(recs) == 1
    assert recs[0]["event"] == "overseer-reviewer-requested"
    assert recs[0]["pr"] == 42
    assert recs[0]["head_sha"] == HEAD40
    assert recs[0]["disposition"] == disposition
    assert record["audit_record"].startswith("audit/log/")


def test_w_hr_2_comment_gets_sentence_and_one_marker(h):
    _body(h, "DO NOT MERGE")
    result = _verdict(h, "HUMAN_REQUIRED", "DO_NOT_MERGE")
    assert result.returncode == 0, result.stdout + result.stderr
    body = _posted_body(h)
    marker = f"{MARKER_PREFIX} v=1 disposition=HUMAN_REQUIRED action=DO_NOT_MERGE head={HEAD40} -->"
    assert body.count(MARKER_PREFIX) == 1
    # The overseer's check marker (#2357) follows the interim sign-off; neither displaces the other.
    check = osr.check_marker(pr=42, head_sha=HEAD40, record=None)
    assert body.rstrip("\n").endswith(marker + "\n\n" + check)
    # W-HR-3: the action-aware sentence is the override one, not "waits only on".
    assert "recommends against merging" in body
    assert "waits only on" not in body
    record = _parse_stdout_json(result)
    assert record["marker_appended"] is True
    recs = _audit_records(h)
    assert [r["event"] for r in recs] == ["overseer-interim-signoff"]
    assert recs[0]["marker_appended"] is True
    assert recs[0]["expected_action"] == "DO_NOT_MERGE"


def test_w_hr_3_approve_action_gets_waits_only_sentence(h):
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE")
    assert result.returncode == 0, result.stdout + result.stderr
    body = _posted_body(h)
    assert "waits only on a designated human's approval of commit `cccccccccccc`" in body
    # AD-8 (#2213): the sentence tells the reader the overseer does the merge.
    assert "the overseer merges it on its next cycle after that approval" in body


@pytest.mark.parametrize(
    "action", ["APPROVE", "REQUEST_CHANGES", "DECIDE", "DO_NOT_MERGE", "OTHER"]
)
def test_2245_sentence_matches_expected_action(h, action):
    _body(h, action.replace("_", " "))
    disposition = "PROPOSE_ONLY" if action == "APPROVE" else "HUMAN_REQUIRED"
    result = _verdict(h, disposition, action)
    assert result.returncode == 0, result.stdout + result.stderr
    body = _posted_body(h)
    assert body.count(MARKER_PREFIX) == 1
    against = action in ("REQUEST_CHANGES", "DO_NOT_MERGE")
    assert ("recommends against merging" in body) is against
    if action == "DECIDE":
        assert "the decision is yours" in body
        assert "against" not in body
        assert "overrides this recommendation" not in body
    if action == "OTHER":
        assert "against" not in body
        assert "what the overseer asks of you is stated above" in body


@pytest.mark.parametrize(
    "action", ["APPROVE", "REQUEST_CHANGES", "DECIDE", "DO_NOT_MERGE", "OTHER"]
)
def test_2245_posted_body_contains_exactly_the_mapped_sentence(h, action):
    _body(h, action.replace("_", " "))
    disposition = "PROPOSE_ONLY" if action == "APPROVE" else "HUMAN_REQUIRED"
    result = _verdict(h, disposition, action)
    assert result.returncode == 0, result.stdout + result.stderr
    body = _posted_body(h)
    sha12 = HEAD40[:12]
    expected = cli._SIGNOFF_SENTENCES[action].format(sha12=sha12)
    assert body.count(expected) == 1
    for other in set(cli._SIGNOFF_SENTENCES.values()) - {cli._SIGNOFF_SENTENCES[action]}:
        assert other.format(sha12=sha12) not in body


def test_2245_unknown_action_raises_and_all_actions_have_templates():
    with pytest.raises(KeyError):
        cli._with_interim_signoff("b", "HUMAN_REQUIRED", "BOGUS", HEAD40)
    for action in cli._EXPECTED_ACTIONS:
        if action != "NO_ACTION":
            assert action in cli._SIGNOFF_SENTENCES


def test_w_po_1_propose_only_guards(h):
    _body(h, "NO ACTION")
    result = _verdict(h, "PROPOSE_ONLY", "NO_ACTION")
    assert result.returncode == 2
    _body(h, "DECIDE")
    result = _verdict(h, "PROPOSE_ONLY", "DECIDE")
    assert result.returncode == 2
    _body(h, "APPROVE")
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE", event="approve")
    assert result.returncode == 3
    assert _parse_stdout_json(result)["refusal_reason"] == "disposition_event_mismatch"


def test_w_auto_merge_guards(h):
    result = _verdict(h, "AUTO_MERGE", "APPROVE", event="approve")
    assert result.returncode == 2  # AUTO_MERGE takes no expected action
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
            "--disposition",
            "AUTO_MERGE",
        ]
    )
    assert result.returncode == 3
    assert _parse_stdout_json(result)["refusal_reason"] == "disposition_event_mismatch"


def test_w_am_1_auto_merge_never_summons(h):
    result = h.run(
        [
            "request-reviewer",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--tier",
            "LOW",
            "--disposition",
            "AUTO_MERGE",
        ]
    )
    assert result.returncode == 2
    assert "requested_reviewers" not in h.capture()


def test_w_am_2_overseer_requires_disposition(h):
    result = h.run(
        [
            "request-reviewer",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--tier",
            "LOW",
            "--no-default-disposition",
        ]
    )
    assert result.returncode == 2
    assert "--disposition is required" in _parse_stdout_json(result)["error"]
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
            "--no-default-disposition",
        ]
    )
    assert result.returncode == 2
    assert "GH_STDIN_BODY" not in h.capture()


def test_w_forge_2_worker_disposition_refused(h):
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "worker",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
            "--disposition",
            "HUMAN_REQUIRED",
            "--expected-action",
            "APPROVE",
        ]
    )
    assert result.returncode == 3
    assert _parse_stdout_json(result)["refusal_reason"] == "disposition_requires_overseer_identity"
    result = h.run(
        [
            "request-reviewer",
            "--app",
            "human",
            "--pr",
            "42",
            "--tier",
            "LOW",
            "--disposition",
            "HUMAN_REQUIRED",
        ]
    )
    assert result.returncode == 3
    assert "requested_reviewers" not in h.capture()


def test_w_forge_1_marker_line_in_body_refused_even_for_auto_merge(h):
    marker = f"{MARKER_PREFIX} v=1 disposition=PROPOSE_ONLY action=APPROVE head={HEAD40} -->"
    for disposition, event, action in (
        ("PROPOSE_ONLY", "comment", "APPROVE"),
        ("AUTO_MERGE", "approve", None),
    ):
        _body(h, "APPROVE", extra="  " + marker + "\n")
        args = [
            "submit-verdict",
            "--app",
            "overseer",
            "--pr",
            "42",
            "--event",
            event,
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
            "--disposition",
            disposition,
        ]
        if action:
            args += ["--expected-action", action]
        result = h.run(args)
        assert result.returncode == 2, result.stdout
        assert "body_contains_marker" in _parse_stdout_json(result)["error"]
    assert "GH_STDIN_BODY" not in h.capture()


def test_w_forge_3_mid_line_mention_posts_normally(h):
    _body(h, "APPROVE", extra="See hos:overseer-interim-signoff handling in the gate.\n")
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE")
    assert result.returncode == 0, result.stdout + result.stderr


def test_w_d5_expected_action_must_be_in_body(h):
    _body(h, "DO NOT MERGE")
    result = _verdict(h, "HUMAN_REQUIRED", "APPROVE")
    assert result.returncode == 2
    assert "expected_action_not_in_body" in _parse_stdout_json(result)["error"]


def test_w_approve_1_hr_approve_unmarked_but_audited(h):
    _body(h, "APPROVE")
    result = _verdict(h, "HUMAN_REQUIRED", "APPROVE", event="approve")
    assert result.returncode == 0, result.stdout + result.stderr
    body = _posted_body(h)
    assert MARKER_PREFIX not in body
    assert "interim sign-off" not in body
    recs = _audit_records(h)
    assert len(recs) == 1
    assert recs[0]["marker_appended"] is False
    assert recs[0]["event_requested"] == "approve"


def test_w_ceil_1_hr_approve_above_ceiling_still_refused(h):
    _body(h, "APPROVE")
    result = _verdict(h, "HUMAN_REQUIRED", "APPROVE", event="approve", tier="CRITICAL")
    assert result.returncode == 3
    assert _parse_stdout_json(result)["refusal_reason"] == "above_ceiling_approve"


def _prior_signoff(h, action, *, suffix="", rid=7001, rtype="Bot"):
    body = cli._with_interim_signoff(f"old narrative {suffix}\n", "PROPOSE_ONLY", action, HEAD40)
    body += "\n" + _stamp(None) + "\n"
    return {
        "id": rid,
        "user": {"login": DEFAULT_BOT_LOGIN, "type": rtype},
        "state": "COMMENTED",
        "commit_id": HEAD40,
        "body": body,
        "submitted_at": "2026-01-01T00:00:01Z",
        "html_url": "https://example.test/r/7001",
    }


def test_w_idem_2_g6_skips_same_action_even_when_disposition_flips(h):
    reviews = json.dumps([_prior_signoff(h, "APPROVE")])
    _body(h, "APPROVE", extra="a completely different narrative\n")
    result = _verdict(h, "HUMAN_REQUIRED", "APPROVE", env={"PR_REVIEWS_JSON": reviews})
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["skipped"] is True
    assert record["skip_reason"] == "interim_signoff_on_head"
    assert "GH_STDIN_BODY" not in h.capture()
    assert _audit_records(h) == []


def test_w_idem_3_changed_action_posts(h):
    reviews = json.dumps([_prior_signoff(h, "APPROVE")])
    _body(h, "DO NOT MERGE")
    result = _verdict(h, "HUMAN_REQUIRED", "DO_NOT_MERGE", env={"PR_REVIEWS_JSON": reviews})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _parse_stdout_json(result)["posted"] is True


def test_w_idem_4_thread_container_after_verdict_does_not_defeat_g6(h):
    container = {
        "id": 7002,
        "user": {"login": DEFAULT_BOT_LOGIN, "type": "Bot"},
        "state": "COMMENTED",
        "commit_id": HEAD40,
        "body": "",
        "submitted_at": "2026-01-01T00:00:09Z",
    }
    reviews = json.dumps([_prior_signoff(h, "APPROVE"), container])
    _body(h, "APPROVE", extra="reworded\n")
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE", env={"PR_REVIEWS_JSON": reviews})
    assert _parse_stdout_json(result)["skip_reason"] == "interim_signoff_on_head"


def test_w_idem_5_non_bot_typed_prior_review_is_not_a_signoff(h):
    reviews = json.dumps([_prior_signoff(h, "APPROVE", rtype="User")])
    _body(h, "APPROVE", extra="reworded\n")
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE", env={"PR_REVIEWS_JSON": reviews})
    assert _parse_stdout_json(result)["posted"] is True


def _later_unmarked_verdict(rid=7003):
    return {
        "id": rid,
        "user": {"login": DEFAULT_BOT_LOGIN, "type": "Bot"},
        "state": "COMMENTED",
        "commit_id": HEAD40,
        "body": "later unmarked verdict that revokes the sign-off\n",
        "submitted_at": "2026-01-01T00:00:05Z",
        "html_url": "https://example.test/r/7003",
    }


def _signoff_of_current_body(h, action="APPROVE"):
    """A prior sign-off byte-identical to what the wrapper will build from the
    body file currently on disk."""
    old = _prior_signoff(h, action)
    old["body"] = cli._with_interim_signoff(h.body_file.read_text(), "PROPOSE_ONLY", action, HEAD40)
    old["body"] += "\n" + _stamp(None) + "\n"
    return old


def test_w_idem_6_old_signoff_revoked_by_later_verdict_reposts(h):
    _body(h, "APPROVE")
    old = _signoff_of_current_body(h)
    reviews = json.dumps([old, _later_unmarked_verdict()])
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE", env={"PR_REVIEWS_JSON": reviews})
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["posted"] is True
    assert not record.get("skipped")
    assert "GH_STDIN_BODY" in h.capture()


def test_w_idem_7_latest_identical_signoff_skips_via_g6(h):
    _body(h, "APPROVE")
    reviews = json.dumps([_signoff_of_current_body(h)])
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE", env={"PR_REVIEWS_JSON": reviews})
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["skipped"] is True
    assert record["skip_reason"] == "interim_signoff_on_head"
    assert "GH_STDIN_BODY" not in h.capture()


def test_w_idem_8_unmarked_identical_comment_verdict_skips_via_g4(h):
    h.body_file.write_text("plain unmarked verdict body\n")
    prior = _prior_signoff(h, "APPROVE", rid=7010)
    prior["body"] = h.body_file.read_text()
    result = h.run(
        [
            "submit-verdict",
            "--app",
            "worker",
            "--pr",
            "42",
            "--event",
            "comment",
            "--tier",
            "LOW",
            "--body-file",
            str(h.body_file),
        ],
        env_overrides={"PR_REVIEWS_JSON": json.dumps([prior])},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["marker_appended"] is False
    assert record["skipped"] is True
    assert record["skip_reason"] == "identical_comment_verdict_on_head"
    assert "GH_STDIN_BODY" not in h.capture()


def test_w_idem_1_request_reviewer_idempotent_with_disposition(h):
    result = h.run(
        _reviewer_args("PROPOSE_ONLY"),
        env_overrides={"PR_REQUESTED_REVIEWERS": DEFAULT_HUMAN_REVIEWER},
    )
    record = _parse_stdout_json(result)
    assert record["skip_reason"] == "already_requested"
    assert "--method POST" not in h.capture()
    assert _audit_records(h) == []
    reviews = json.dumps(
        [
            {
                "id": 1,
                "user": {"login": DEFAULT_HUMAN_REVIEWER, "type": "User"},
                "state": "COMMENTED",
                "commit_id": HEAD40,
                "body": "x",
            }
        ]
    )
    h.capture_file.write_text("")
    result = h.run(_reviewer_args("PROPOSE_ONLY"), env_overrides={"PR_REVIEWS_JSON": reviews})
    assert _parse_stdout_json(result)["skip_reason"] == "already_reviewed_head"
    assert "--method POST" not in h.capture()
    assert _audit_records(h) == []


def test_w_auth_1_reviewer_is_author_skips_with_disposition(h):
    result = h.run(
        _reviewer_args("HUMAN_REQUIRED"), env_overrides={"PR_AUTHOR": DEFAULT_HUMAN_REVIEWER}
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert _parse_stdout_json(result)["skip_reason"] == "reviewer_is_pr_author"
    assert _audit_records(h) == []


def test_w_audit_1_audit_failure_does_not_fail_the_command(h):
    # Make the audit directory unwritable by putting a file where audit/ must go.
    (h.repo_root / "audit").write_text("not a directory")
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE")
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["posted"] is True
    assert record["audit_record"] is None
    assert any("audit write failed" in nv for nv in record["not_verified"])


# --------------------------------------------------------------------------- #
# T-WR-G1c-01 / T-WR-MK-01 — #2357 S1b through the real wrapper
# --------------------------------------------------------------------------- #


def _approve_args(h, tier, *extra):
    return [
        "submit-verdict",
        "--app",
        "overseer",
        "--pr",
        "42",
        "--event",
        "approve",
        "--tier",
        tier,
        "--body-file",
        str(h.body_file),
        *extra,
    ]


def test_wr_g1c_01_a_missing_record_refuses_with_exit_3_and_the_reason(h):
    result = h.run(_approve_args(h, "MEDIUM", "--no-default-osr-record"))
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refused"] is True
    assert record["refusal_reason"] == "second_review_record_missing"
    assert record["second_review"]["required_vendors"] == "agy"
    assert "GH_STDIN_BODY:" not in h.capture()


def test_wr_g1c_01b_a_tier_raise_is_written_and_refused(h):
    h.osr_record(42, "agy")
    result = h.run(_approve_args(h, "HIGH", "--no-default-osr-record"))
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "second_review_tier_raise"
    assert osr.read_raise(
        h.repo_root, slug="test-owner/test-repo", pr=42, head=DEFAULT_HEAD_SHA
    ) == ("HIGH", False)


def test_wr_mk_01_the_posted_approve_body_carries_the_check_marker(h):
    result = h.run(_approve_args(h, "MEDIUM"))
    assert result.returncode == 0, result.stdout + result.stderr
    stdin_lines = [line for line in h.capture().splitlines() if line.startswith("GH_STDIN_BODY:")]
    payload = json.loads(stdin_lines[0][len("GH_STDIN_BODY:") :])
    expected = (
        "<!-- hos-overseer-check v=1 check=second-review pr=42 "
        f"head={DEFAULT_HEAD_SHA} tier=MEDIUM vendors=agy verdict=approve bounced=false -->"
    )
    assert payload["body"].endswith(expected + "\n")
    record = _parse_stdout_json(result)
    assert record["check_marker"] == expected
    assert record["second_review"]["verdict"] == "approve"


# --------------------------------------------------------------------------- #
# EH-01..EH-08 — delta 10 (#2601): --expected-head binds a verdict to the head
# the overseer proved. TD-2542-S1 §8.3.
# --------------------------------------------------------------------------- #

MISMATCH_HEAD = "d" * 40
EH_ERROR = "--expected-head is required with --event approve or --expected-action APPROVE"


def _eh_args(body_file, event, disposition, action=None, *, head=None, tier="LOW"):
    args = [
        "submit-verdict",
        "--app",
        "overseer",
        "--pr",
        "42",
        "--event",
        event,
        "--tier",
        tier,
        "--body-file",
        str(body_file),
        "--disposition",
        disposition,
    ]
    if action is not None:
        args += ["--expected-action", action]
    if head is not None:
        args += ["--expected-head", head]
    return args


def _eh_run(h, event, disposition, action=None, *, head=None, env=None, no_default=False):
    args = _eh_args(h.body_file, event, disposition, action, head=head)
    if no_default:
        args.append("--no-default-expected-head")
    return h.run(args, env_overrides=env)


def _eh_assert_refused_untouched(h, result):
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refused"] is True
    assert record["refusal_reason"] == "expected_head_mismatch"
    assert record["expected_head"] == MISMATCH_HEAD
    assert record["commit_id"] == DEFAULT_HEAD_SHA
    assert not record.get("skipped")
    assert not record.get("posted")
    assert "GH_STDIN_BODY:" not in h.capture()
    assert _audit_records(h) == []
    osr_dir = h.repo_root / ".claudetmp"
    assert not osr_dir.exists() or not any(
        p.name.endswith(("-raise.json", "-pending.json", ".lock")) for p in osr_dir.rglob("*")
    )


@pytest.mark.parametrize(
    "event,disposition,action",
    [
        ("comment", "PROPOSE_ONLY", "APPROVE"),
        ("approve", "AUTO_MERGE", None),
        # Non-approving verdicts are bound too: H-0 must not be gated on approval
        # (TD-2542-S1 §4.4 item 5).
        ("comment", "HUMAN_REQUIRED", "DO_NOT_MERGE"),
        ("comment", "HUMAN_REQUIRED", "OTHER"),
    ],
)
def test_eh_01_mismatched_expected_head_is_refused_and_nothing_is_written(
    h, event, disposition, action
):
    _body(h, "APPROVE")
    result = _eh_run(h, event, disposition, action, head=MISMATCH_HEAD)
    _eh_assert_refused_untouched(h, result)


@pytest.mark.parametrize(
    "bad",
    ["C" * 40, "c" * 39, "c" * 41, "c" * 12, "g" * 40, "", "c" * 40 + "\n"],
    ids=["upper", "39", "41", "12", "non-hex", "empty", "trailing-newline"],
)
def test_eh_02_malformed_expected_head_is_a_usage_error_before_any_github_call(h, bad):
    _body(h, "APPROVE")
    result = _eh_run(h, "comment", "PROPOSE_ONLY", "APPROVE", head=bad)
    assert result.returncode == 2, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()
    assert "--expected-head" in (record.get("error") or "")
    assert "GH_CALLED_WITH" not in h.capture()
    assert "GH_STDIN_BODY:" not in h.capture()


@pytest.mark.parametrize(
    "event,disposition,action",
    [
        ("comment", "PROPOSE_ONLY", "APPROVE"),
        ("comment", "HUMAN_REQUIRED", "APPROVE"),
        ("approve", "HUMAN_REQUIRED", "APPROVE"),
        ("approve", "AUTO_MERGE", None),
        ("approve", "AUTO_MERGE", "NO_ACTION"),
    ],
)
def test_eh_03_approval_without_expected_head_is_a_usage_error(h, event, disposition, action):
    _body(h, "APPROVE")
    # --no-default-expected-head stops the harness injecting the default head.
    result = _eh_run(h, event, disposition, action, no_default=True)
    assert result.returncode == 2, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()
    assert EH_ERROR in (record.get("error") or "")
    assert "GH_CALLED_WITH" not in h.capture()
    assert "GH_STDIN_BODY:" not in h.capture()
    assert "--expected-head" not in h.capture()


def test_eh_03_control_the_default_head_helper_does_inject_when_not_bypassed(h):
    """Guards EH-03 against a vacuous pass: without the opt-out the same argv succeeds."""
    _body(h, "APPROVE")
    result = _eh_run(h, "comment", "PROPOSE_ONLY", "APPROVE")
    assert result.returncode == 0, result.stdout + result.stderr


def test_eh_04_matching_expected_head_posts_on_that_head(h):
    _body(h, "APPROVE")
    result = _eh_run(h, "comment", "PROPOSE_ONLY", "APPROVE", head=DEFAULT_HEAD_SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["posted"] is True
    lines = [x for x in h.capture().splitlines() if x.startswith("GH_STDIN_BODY:")]
    assert len(lines) == 1
    payload = json.loads(lines[0][len("GH_STDIN_BODY:") :])
    assert payload["commit_id"] == DEFAULT_HEAD_SHA
    assert f"commit `{DEFAULT_HEAD_SHA[:12]}`" in payload["body"]
    assert f"head={DEFAULT_HEAD_SHA} -->" in payload["body"]


@pytest.mark.parametrize(
    "action,disposition", [("OTHER", "HUMAN_REQUIRED"), ("DO_NOT_MERGE", "HUMAN_REQUIRED")]
)
def test_eh_05_expected_head_stays_optional_for_non_approval_verdicts(h, action, disposition):
    _body(h, action.replace("_", " "))
    result = _eh_run(h, "comment", disposition, action, no_default=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _parse_stdout_json(result)["posted"] is True


def test_eh_08_h0_refuses_even_when_g1c_would_pass(h):
    _body(h, "APPROVE")
    h.osr_record(42, "none")  # a valid record exists for the stub head
    result = _eh_run(h, "approve", "AUTO_MERGE", head=MISMATCH_HEAD)
    _eh_assert_refused_untouched(h, result)
    # Control: with the matching head the same state posts, so the refusal is H-0 alone.
    (h.tmp / "control").mkdir()
    h2 = Harness(h.tmp / "control")
    _body(h2, "APPROVE")
    ok = _eh_run(h2, "approve", "AUTO_MERGE", head=DEFAULT_HEAD_SHA)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert _parse_stdout_json(ok)["posted"] is True


def _eh_gate_args(h, app, event, tier, disposition, action):
    args = [
        "submit-verdict",
        "--app",
        app,
        "--pr",
        "42",
        "--event",
        event,
        "--tier",
        tier,
        "--body-file",
        str(h.body_file),
        "--expected-head",
        MISMATCH_HEAD,
    ]
    if disposition is not None:
        args += ["--disposition", disposition]
    if action is not None:
        args += ["--expected-action", action]
    return args


@pytest.mark.parametrize(
    "app,event,tier,disposition,action",
    [
        # D-1: a disposition from a non-overseer identity.
        ("worker", "comment", "LOW", "HUMAN_REQUIRED", "APPROVE"),
        # D-2: disposition inconsistent with the event.
        ("overseer", "approve", "LOW", "PROPOSE_ONLY", "APPROVE"),
        # D-3: expected action missing for the disposition (would be a usage error, exit 2).
        ("overseer", "comment", "LOW", "PROPOSE_ONLY", None),
        # G0: a non-overseer app asking to approve.
        ("worker", "approve", "LOW", None, None),
        # G1: approval above the overseer ceiling.
        ("overseer", "approve", "CRITICAL", "AUTO_MERGE", None),
    ],
    ids=["d1", "d2", "d3", "g0", "g1"],
)
def test_eh_09_h0_precedes_every_disposition_and_approval_gate_after_it(
    h, app, event, tier, disposition, action
):
    """H-0 is checked before D-1, D-2, D-3, G0 and G1, so a moved head is always the stated reason.

    Each argv would be refused by its own gate (exit 3 or, for D-3, exit 2) if it reached it with
    a matching head; with a mismatched head the head-mismatch refusal must win.
    """
    _body(h, "APPROVE")
    args = _eh_gate_args(h, app, event, tier, disposition, action)
    result = h.run(args)
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "expected_head_mismatch"
    assert record["commit_id"] == DEFAULT_HEAD_SHA
    assert "GH_STDIN_BODY:" not in h.capture()


def test_eh_06a_h0_precedes_the_already_approved_skip_g3(h):
    _body(h, "APPROVE")
    approved = {
        "id": 7100,
        "user": {"login": DEFAULT_BOT_LOGIN, "type": "Bot"},
        "state": "APPROVED",
        "commit_id": DEFAULT_HEAD_SHA,
        "body": f"earlier approval\n\n{_stamp(None)}\n",
        "submitted_at": "2026-01-01T00:00:01Z",
        "html_url": "https://example.test/r/7100",
    }
    env = {"PR_REVIEWS_JSON": json.dumps([approved])}
    # Control: with the matching head, G3 does skip.
    ctl = _eh_run(h, "approve", "AUTO_MERGE", head=DEFAULT_HEAD_SHA, env=env)
    assert ctl.returncode == 0, ctl.stdout + ctl.stderr
    assert _parse_stdout_json(ctl)["skip_reason"] == "already_approved_on_head"
    result = _eh_run(h, "approve", "AUTO_MERGE", head=MISMATCH_HEAD, env=env)
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "expected_head_mismatch"
    assert not record.get("skipped")


def test_eh_06b_h0_precedes_the_interim_signoff_skip_g6(h):
    _body(h, "APPROVE", extra="reworded\n")
    env = {"PR_REVIEWS_JSON": json.dumps([_prior_signoff(h, "APPROVE")])}
    ctl = _eh_run(h, "comment", "PROPOSE_ONLY", "APPROVE", head=DEFAULT_HEAD_SHA, env=env)
    assert ctl.returncode == 0, ctl.stdout + ctl.stderr
    assert _parse_stdout_json(ctl)["skip_reason"] == "interim_signoff_on_head"
    result = _eh_run(h, "comment", "PROPOSE_ONLY", "APPROVE", head=MISMATCH_HEAD, env=env)
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "expected_head_mismatch"
    assert not record.get("skipped")


def test_eh_07_the_wrapper_passes_expected_head_through_and_returns_the_cli_envelope(h):
    _body(h, "APPROVE")
    result = _eh_run(h, "comment", "PROPOSE_ONLY", "APPROVE", head=MISMATCH_HEAD)
    _eh_assert_refused_untouched(h, result)
    record = _parse_stdout_json(result)
    assert _ENVELOPE_KEYS <= record.keys()


def test_eh_10_mismatch_refusal_keeps_the_standard_verdict_payload_fields(h):
    """The H-0 refusal payload extends the verdict base, so consumers see who/what was refused."""
    _body(h, "APPROVE")
    result = _eh_run(h, "comment", "PROPOSE_ONLY", "APPROVE", head=MISMATCH_HEAD)
    _eh_assert_refused_untouched(h, result)
    record = _parse_stdout_json(result)
    assert record["disposition"] == "PROPOSE_ONLY"
    assert record["event_requested"] == "comment"
    assert record["tier"] == "LOW"
    assert record["pr_author"] == "hos-worker-hos[bot]"
    assert record["overseer_ceiling"]
    assert record["marker_appended"] is False
    assert record["review_id"] is None


def test_eh_11_mismatch_refusal_carries_the_preamble_not_verified_notes(h):
    """H-0 forwards pre.not_verified, so a suspect read made earlier is not lost on refusal."""
    _body(h, "APPROVE")
    result = _eh_run(
        h,
        "comment",
        "PROPOSE_ONLY",
        "APPROVE",
        head=MISMATCH_HEAD,
        env={"PR_REVIEW_COMMENTS": "3", "PR_REVIEWS_JSON": "[]"},
    )
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "expected_head_mismatch"
    assert any("possible inconsistent read" in nv for nv in record["not_verified"])


# --------------------------------------------------------------------------- #
# #2631 S3b-1: the pin stamp on authorizing verdicts and stamp-status
# (TD-2631-S3 D8, D11; B23-B33, B45, B47, B51, B67)
# --------------------------------------------------------------------------- #
P2 = ("gpt-7", "high")


def _pin():
    pin = osr.resolve_codex_pin(osr._MODULE_TOOLS_ROOT)
    assert pin is not None
    return (pin.model, pin.effort)


def _review(body, *, state="APPROVED", rid=8001, at="2026-01-01T00:00:01Z", head=DEFAULT_HEAD_SHA):
    return {
        "id": rid,
        "user": {"login": DEFAULT_BOT_LOGIN, "type": "Bot"},
        "state": state,
        "commit_id": head,
        "body": body,
        "submitted_at": at,
        "html_url": f"https://example.test/r/{rid}",
    }


def _approve(h, tier, *reviews, extra=()):
    env = {"PR_REVIEWS_JSON": json.dumps(list(reviews))}
    result = h.run(_approve_args(h, tier, *extra), env_overrides=env)
    assert result.returncode == 0, result.stdout + result.stderr
    return _parse_stdout_json(result)


def _assert_nothing_posted(h):
    assert "GH_STDIN_BODY:" not in h.capture()


def test_b23_an_approve_body_is_text_then_stamp_then_check_marker(h):
    """B23."""
    _body(h, "APPROVE")
    record = _approve(h, "HIGH")
    blocks = _posted_body(h).rstrip("\n").split("\n\n")
    assert blocks[-3] == h.body_file.read_text().rstrip("\n")
    assert blocks[-2] == _stamp(_pin())
    assert blocks[-1] == record["check_marker"]
    assert osr.parse_check_marker(_posted_body(h))["verdict"] == "approve"
    assert record["pin_stamp"] == "/".join(_pin())
    assert record["prior_stamp_status"] is None


def test_b24_an_agy_only_record_stamps_codex_none(h):
    """B24."""
    record = _approve(h, "MEDIUM")
    assert _stamp(None) in _posted_body(h).split("\n")
    assert record["pin_stamp"] == "none"


def test_b26_g3_skips_an_approval_carrying_the_same_stamp(h):
    """B26."""
    record = _approve(h, "HIGH", _review(f"old\n\n{_stamp(_pin())}\n"))
    assert record["skip_reason"] == "already_approved_on_head"
    assert record["review_id"] == 8001
    assert record["pin_stamp"] == "/".join(_pin())
    assert record["prior_stamp_status"] is None
    _assert_nothing_posted(h)


@pytest.mark.parametrize(
    "prior,status",
    [(None, "unstamped"), (P2, "stale"), ("none", "mismatch")],
    ids=["unstamped", "stale", "none-vs-model"],
)
def test_b27_g3_posts_over_an_approval_whose_stamp_differs(h, prior, status):
    """B27."""
    line = "" if prior is None else _stamp(None if prior == "none" else prior)
    record = _approve(h, "HIGH", _review(f"old\n\n{line}\n"))
    assert record["posted"] is True
    assert record["prior_stamp_status"] == status
    assert _stamp(_pin()) in _posted_body(h).split("\n")


def test_g3_posts_an_approval_over_a_stamped_commented_interim_signoff(h):
    """G3 suppresses only on an APPROVED latest verdict: a COMMENTED interim sign-off with the
    very same stamp is not an approval."""
    interim = _signoff_review(_stamp(_pin()))
    record = _approve(h, "HIGH", interim)
    assert record["posted"] is True
    assert record.get("skip_reason") is None
    assert record["prior_stamp_status"] is None
    assert _stamp(_pin()) in _posted_body(h).split("\n")


@pytest.mark.parametrize(
    "lines,status",
    [
        (lambda: [_stamp(_pin(), head="d" * 40)], "head_mismatch"),
        (lambda: [_stamp(_pin()), _stamp(_pin())], "duplicate"),
        (lambda: [_stamp(_pin()) + " "], "malformed"),
    ],
    ids=["head_mismatch", "duplicate", "malformed"],
)
def test_g3_posts_and_names_why_an_earlier_stamp_does_not_count(h, lines, status):
    """D8 item 10: an approval on this head with an unusable stamp never suppresses."""
    body = "old\n\n" + "\n".join(lines()) + "\n"
    record = _approve(h, "HIGH", _review(body))
    assert record["posted"] is True
    assert record["prior_stamp_status"] == status


def test_b28_an_interim_approve_orders_text_sentence_marker_stamp_check_marker(h):
    """B28."""
    _body(h, "APPROVE")
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE")
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    body = _posted_body(h)
    blocks = body.rstrip("\n").split("\n\n")
    assert blocks[0] == h.body_file.read_text().rstrip("\n")
    assert blocks[1].startswith("Overseer interim sign-off (#2174)")
    assert blocks[2].startswith(MARKER_PREFIX)
    assert blocks[3] == _stamp(None)
    assert blocks[4] == record["check_marker"] and len(blocks) == 5
    verdict = _review(body, state="COMMENTED")
    assert ROA.valid_interim_signoff(verdict, DEFAULT_HEAD_SHA)[1] == "APPROVE"
    (event,) = _audit_records(h)
    assert event["pin_stamp"] == "none" and event["prior_stamp_status"] is None


def _interim(h, tier="LOW"):
    _body(h, "APPROVE")
    return _verdict(h, "PROPOSE_ONLY", "APPROVE", tier=tier)


@pytest.mark.parametrize(
    "tier,hold,reason",
    [("MEDIUM", False, "no_record"), ("LOW", True, "hold_record")],
    ids=["a-none-at-medium", "c-hold-at-low"],
)
def test_b29_an_unstampable_interim_approve_posts_nothing(h, tier, hold, reason):
    """B29 (a) and (c)."""
    if hold:
        h.osr_record(
            42,
            "agy",
            status="hold",
            verdict="hold",
            reason="binary-unreviewed",
            vendors_run=[],
            files_reviewed=2,
            binary_files=1,
            hold_label_applied=False,
        )
    result = _interim(h, tier)
    assert result.returncode == 1, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["error"].startswith(f"pin_stamp_unavailable: {reason}: ")
    _assert_nothing_posted(h)


def test_b29_no_record_below_medium_is_stamped_codex_none(h):
    """B29 (b)."""
    result = _interim(h, "LOW")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _stamp(None) in _posted_body(h).split("\n")


def _signoff_review(stamp_line, action="APPROVE"):
    body = cli._with_interim_signoff("old\n", "PROPOSE_ONLY", action, DEFAULT_HEAD_SHA)
    if stamp_line:
        body += "\n" + stamp_line + "\n"
    return _review(body, state="COMMENTED")


@pytest.mark.parametrize(
    "stamp,posts,status",
    [
        (_stamp(None), False, None),
        (None, True, "unstamped"),
        (_stamp(("gpt-7", "high")), True, "mismatch"),
    ],
    ids=["same", "unstamped", "different"],
)
def test_b30_g6_skips_an_interim_approve_only_with_the_same_stamp(h, stamp, posts, status):
    """B30."""
    _body(h, "APPROVE")
    reviews = json.dumps([_signoff_review(stamp)])
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE", env={"PR_REVIEWS_JSON": reviews})
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["prior_stamp_status"] == status
    assert record["pin_stamp"] == "none"
    if posts:
        assert record["posted"] is True
    else:
        assert record["skip_reason"] == "interim_signoff_on_head"
        _assert_nothing_posted(h)


def test_b30_an_unstamped_interim_request_changes_still_skips(h):
    """B30: only an APPROVE sign-off compares stamps."""
    _body(h, "REQUEST CHANGES")
    reviews = json.dumps([_signoff_review(None, "REQUEST_CHANGES")])
    result = _verdict(h, "HUMAN_REQUIRED", "REQUEST_CHANGES", env={"PR_REVIEWS_JSON": reviews})
    assert result.returncode == 0, result.stdout + result.stderr
    assert _parse_stdout_json(result)["skip_reason"] == "interim_signoff_on_head"
    _assert_nothing_posted(h)


@pytest.mark.parametrize("action", ["REQUEST_CHANGES", "DECIDE", "OTHER"])
def test_b31_a_verdict_that_authorizes_nothing_carries_no_stamp(h, action):
    """B31."""
    _body(h, action.replace("_", " "))
    result = _verdict(h, "HUMAN_REQUIRED", action)
    assert result.returncode == 0, result.stdout + result.stderr
    assert ROA.PIN_STAMP_NEEDLE not in _posted_body(h)
    assert _parse_stdout_json(result)["pin_stamp"] is None


@pytest.mark.parametrize(
    "mention", ["hos:overseer-pin", "HOS:OVERSEER-PIN", "\uff48\uff4f\uff53:overseer-pin"]
)
def test_b32_a_body_naming_the_stamp_is_refused(h, mention):
    """B32."""
    _body(h, "APPROVE", extra=f"it mentions {mention} mid-line\n")
    result = _verdict(h, "PROPOSE_ONLY", "APPROVE")
    assert result.returncode == 2, result.stdout + result.stderr
    assert _parse_stdout_json(result)["error"].startswith("body_contains_marker")
    _assert_nothing_posted(h)


def _status(h, *reviews, extra=()):
    env = {"PR_REVIEWS_JSON": json.dumps(list(reviews))}
    return h.run(["stamp-status", "--app", "overseer", "--pr", "42", *extra], env_overrides=env)


@pytest.mark.parametrize(
    "case,expected,stamp_pin,has_local",
    [
        ("no_verdict", "no_verdict", None, False),
        ("not_authorizing", "not_authorizing", None, False),
        ("ok", "ok", "pin", True),
        ("ok-interim", "ok", "none", True),
        ("stale", "stale", "gpt-7/high", True),
        ("unstamped", "unstamped", None, True),
        ("pin_unavailable", "pin_unavailable", "pin", False),
    ],
)
def test_b33_stamp_status_reports_and_never_writes(h, case, expected, stamp_pin, has_local):
    """B33."""
    local = "/".join(_pin())
    reviews = {
        "no_verdict": [],
        "not_authorizing": [_signoff_review(None, "DECIDE")],
        "ok": [_review(f"x\n\n{_stamp(_pin())}\n")],
        "ok-interim": [_signoff_review(_stamp(None))],
        "stale": [_review(f"x\n\n{_stamp(P2)}\n")],
        "unstamped": [_review("x\n")],
        "pin_unavailable": [_review(f"x\n\n{_stamp(_pin())}\n")],
    }[case]
    if case == "pin_unavailable":
        (h.repo_root / "scripts" / "framework" / "codex-pin.conf").unlink()
    result = _status(h, *reviews)
    assert result.returncode == 0, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["stamp_status"] == expected
    assert record["head_sha"] == DEFAULT_HEAD_SHA
    assert record["review_id"] == (reviews[0]["id"] if reviews else None)
    assert record["stamp_pin"] == (local if stamp_pin == "pin" else stamp_pin)
    assert record["local_pin"] == (local if has_local else None)
    assert "trusted_pin" not in record and "pin_lag" not in record
    _assert_nothing_posted(h)
    assert "--method POST" not in h.capture()
    assert not (h.repo_root / "audit").exists()


def test_b45_a_worker_is_refused_by_g0_and_its_comment_is_unstamped(h):
    """B45."""
    args = _approve_args(h, "LOW")
    args[args.index("overseer")] = "worker"
    refused = h.run(args)
    assert refused.returncode == 3, refused.stdout + refused.stderr
    assert _parse_stdout_json(refused)["refusal_reason"] == "approve_requires_overseer_identity"
    args[args.index("approve")] = "comment"
    posted = h.run(args)
    assert posted.returncode == 0, posted.stdout + posted.stderr
    assert ROA.PIN_STAMP_NEEDLE not in _posted_body(h)


@pytest.mark.parametrize("extra", [("--tier", "LOW"), ("--event", "approve")])
def test_b47_stamp_status_takes_no_write_flags(h, extra):
    """B47."""
    result = _status(h, extra=extra)
    assert result.returncode == 2, result.stdout + result.stderr
    assert _parse_stdout_json(result)["error"].startswith("usage:")


def test_b47_the_stamp_status_envelope_names_the_subcommand(h):
    """B47."""
    record = _parse_stdout_json(_status(h))
    assert record["subcommand"] == "stamp-status"
    assert _ENVELOPE_KEYS <= record.keys()


def test_b33_stamp_status_on_another_repo_is_refused_before_any_status(h):
    """A preamble refusal is returned as is: no status is reported for a foreign repo."""
    result = _status(h, extra=("--repo", "other-owner/other-repo"))
    assert result.returncode == 3, result.stdout + result.stderr
    record = _parse_stdout_json(result)
    assert record["refusal_reason"] == "repo_scope_mismatch"
    assert "stamp_status" not in record


@pytest.mark.parametrize("newest_matches", [False, True], ids=["a-b-a", "newest-current"])
def test_b51_only_the_latest_verdict_can_suppress_a_post(h, newest_matches):
    """B51."""
    older, newer = (P2, _pin()) if newest_matches else (_pin(), P2)
    record = _approve(
        h,
        "HIGH",
        _review(f"x\n\n{_stamp(older)}\n", rid=8001, at="2026-01-01T00:00:01Z"),
        _review(f"x\n\n{_stamp(newer)}\n", rid=8002, at="2026-01-01T00:00:02Z"),
    )
    if newest_matches:
        assert record["skip_reason"] == "already_approved_on_head"
        assert record["review_id"] == 8002
        _assert_nothing_posted(h)
    else:
        assert record["posted"] is True
        assert record["prior_stamp_status"] == "stale"


@pytest.mark.parametrize(
    "path,start,end",
    [
        (
            ".claude/agents/overseer.md",
            "Unchanged head awaiting the human: reuse the record",
            "Dispatch nothing and create no worktree",
        ),
        (
            "bootstrap/overseer-cron-prompt.md",
            "- The table has this sweep's digest",
            "**PR code on disk",
        ),
    ],
)
def test_b67_both_reuse_sections_carry_the_stamp_status_check(path, start, end):
    """B67."""
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    section = text[text.index(start) : text.index(end, text.index(start))]
    assert "bash bootstrap/pr_review.sh stamp-status --app overseer --pr <n>" in section
    assert "STAMP-SKIP:" in section


@pytest.mark.parametrize(
    "path,start,end",
    [
        (
            ".claude/agents/overseer.md",
            "Unchanged head awaiting the human: reuse the record",
            "Dispatch nothing and create no worktree",
        ),
        (
            "bootstrap/overseer-cron-prompt.md",
            "- The table has this sweep's digest",
            "**PR code on disk",
        ),
    ],
)
def test_b74_stamp_status_reuse_names_the_review_it_covers(path, start, end):
    """B74: `ok` must be for this head and for the reused review."""
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    section = text[text.index(start) : text.index(end, text.index(start))]
    command = "bash bootstrap/pr_review.sh stamp-status --app overseer --pr <n>"
    (line,) = [row for row in section.split("\n") if command in row]
    after = line[line.index(command) :]
    assert "`head_sha`" in after
    assert "`review_id`" in after


def test_b74_overseer_step_4a_names_not_approved():
    """B74."""
    text = (REPO_ROOT / ".claude/agents/overseer.md").read_text(encoding="utf-8")
    start = text.index("**Codex pin stamp (#2631 S3b-1).**")
    section = text[start : text.index("4c. **Required-content-checks bounce gate**", start)]
    assert "`not_approved`" in section
    assert "`not_approved_stuck`" in section


def test_a_case_variant_repo_is_reported_in_the_origin_spelling(h):
    """CWE-178: the last --repo wins over the harness's own."""
    result = _status(h, extra=("--repo", "Test-Owner/TEST-Repo"))
    assert result.returncode == 0, result.stdout + result.stderr
    assert _parse_stdout_json(result)["repo"] == "test-owner/test-repo"


def test_a_mixed_case_origin_spelling_is_kept_as_is(h):
    """CWE-178: the origin's own spelling, not a lower- or upper-cased one."""
    env = {"GIT_ORIGIN_URL": "https://github.com/Test-Owner/Test-Repo.git"}
    result = h.run(["stamp-status", "--app", "overseer", "--pr", "42"], env_overrides=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _parse_stdout_json(result)["repo"] == "Test-Owner/Test-Repo"
