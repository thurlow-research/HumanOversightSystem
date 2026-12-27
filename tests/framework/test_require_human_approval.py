"""Tests for the §9 protected-surface human-approval gate.

Covers the glob matcher (each protected class matches; near-misses don't) and the
bot-vs-human approval logic — the load-bearing determination-honesty check.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "require_human_approval",
    Path(__file__).resolve().parents[2] / "scripts" / "framework" / "require_human_approval.py",
)
assert _SPEC is not None and _SPEC.loader is not None
rha = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rha)

GLOBS = rha.load_globs(rha.SURFACES_FILE)


# ── Glob matching ────────────────────────────────────────────────────────────
def _matches(path: str) -> bool:
    return bool(rha.matched_surfaces([path], GLOBS))


def test_protected_dir_globs_match():
    for p in [
        ".claude/agents/risk-assessor.md",
        "contract/OVERSIGHT-CONTRACT.md",
        "bootstrap/hos_install.sh",
        "scripts/framework/cut_release.sh",
        "scripts/oversight/gates/secret_scan.sh",
        ".github/workflows/ci.yml",
        # #2631 S3a-0: second-review chain
        "scripts/run_second_review.sh",
        "scripts/oversight/lib/vendor_invoke.sh",
        "scripts/automation/lib/overseer_second_review.py",
        "scripts/automation/pr_review_cli.py",
        "scripts/oversight/run_with_retry.sh",
        "scripts/oversight/lib/audit_log.sh",
    ]:
        assert _matches(p), f"{p} should be protected"


def test_protected_exact_files_match():
    for p in [
        "AGENTS.md",
        "CLAUDE.md",
        "templates/CLAUDE.human.md",
        "METHODOLOGY.md",
        "docs/AGENT-IDENTITY.md",
        "scripts/oversight/run_validators.sh",
        "scripts/oversight/validators/schema.py",
        ".github/CODEOWNERS",
        # #2747: gate code
        "scripts/oversight/suspension_manager.py",
        "scripts/oversight/lib/audit_log.py",
        "scripts/oversight/ensure_venv.sh",
        "scripts/oversight/requirements.txt",
        "scripts/oversight/run_gates.sh",
        "scripts/oversight/lib/changeset.sh",
        "scripts/oversight/lib/step_range.sh",
        "scripts/oversight/changeset_logic.py",
        "scripts/oversight/lib/git_depth.py",
        "scripts/oversight/lib/resolve_node_tool.sh",
    ]:
        assert _matches(p), f"{p} should be protected"


def test_near_misses_do_not_match():
    # Anchored matching must not over-match lookalikes.
    for p in [
        "AGENTS-GUIDE.md",  # not AGENTS.md
        "scripts/oversight/validators/rn_calculator.py",  # only schema.py is protected
        "scripts/run_second_review.sh.bak",  # exact-file entry, not a prefix
        "scripts/oversight/lib/vendor_invoke_x.sh",  # lookalike of a chain file
        "scripts/oversight/requirements.txt.bak",
        "scripts/oversight/lib/changeset_x.sh",
        "scripts/oversight/lib/step_range_x.sh",
        "scripts/oversight/changeset_logic.py.bak",
        "scripts/oversight/lib/git_depth.pyc",
        "scripts/oversight/lib/audit_log.pyc",
        "docs/QUICKSTART.md",  # not a protected doc
        "README.md",
        "research/findings/x.md",
        "src/app.py",
    ]:
        assert not _matches(p), f"{p} should NOT be protected"


# ── Approval logic ───────────────────────────────────────────────────────────
def test_human_approval_present_excludes_bots():
    reviews = [
        {"state": "APPROVED", "user": {"login": "hos-oversight"}},
        {"state": "APPROVED", "user": {"login": "ScottThurlow"}},
    ]
    bots = {"hos-worker", "hos-oversight"}
    assert rha.human_approval_present(reviews, bots) == ["ScottThurlow"]


def test_only_bot_approval_is_not_human():
    reviews = [{"state": "APPROVED", "user": {"login": "hos-oversight"}}]
    assert rha.human_approval_present(reviews, {"hos-oversight"}) == []


def test_non_approved_states_ignored():
    reviews = [
        {"state": "COMMENTED", "user": {"login": "ScottThurlow"}},
        {"state": "CHANGES_REQUESTED", "user": {"login": "ScottThurlow"}},
    ]
    assert rha.human_approval_present(reviews, set()) == []


def test_empty_bot_set_treats_any_approval_as_human():
    # Safe-degrade: before bot handles are configured, any approval counts.
    reviews = [{"state": "APPROVED", "user": {"login": "anyone"}}]
    assert rha.human_approval_present(reviews, set()) == ["anyone"]


# ── AC-06: copilot[bot] APPROVED is rejected as non-human (REQ-255-23) ────────
# This test exercises the real env-sourcing path: it sets the BOT_ACCOUNTS env
# var (as machine-accounts.env would do when sourced into the environment) and
# then calls human_approval_present with the bot set loaded from the environment.
def test_copilot_bot_approved_is_not_human():
    """copilot[bot] must be excluded from human approvals even when it APPROVED.

    REQ-255-22/23: copilot[bot] is a bot identity; its APPROVED review is
    advisory only and must never satisfy the human-approval gate.
    """
    import os

    # Simulate sourcing machine-accounts.env: set BOT_ACCOUNTS in the environment
    os.environ["BOT_ACCOUNTS"] = "hos-worker-hos[bot] hos-overseer-hos[bot] copilot[bot]"
    try:
        # Load the bot set from env exactly as require_human_approval.py does (L182).
        bot_accounts = set(os.environ.get("BOT_ACCOUNTS", "").split())
        reviews = [
            {"state": "APPROVED", "user": {"login": "copilot[bot]"}},
        ]
        # copilot[bot] is in BOT_ACCOUNTS → must be excluded → empty human list
        result = rha.human_approval_present(reviews, bot_accounts)
        assert result == [], f"copilot[bot] APPROVED should not count as human; got {result}"
    finally:
        os.environ.pop("BOT_ACCOUNTS", None)


def test_copilot_bot_approved_does_not_block_human_approval():
    """When both copilot[bot] and a human approve, the human approval stands."""
    import os

    os.environ["BOT_ACCOUNTS"] = "hos-worker-hos[bot] hos-overseer-hos[bot] copilot[bot]"
    try:
        bot_accounts = set(os.environ.get("BOT_ACCOUNTS", "").split())
        reviews = [
            {"state": "APPROVED", "user": {"login": "copilot[bot]"}},
            {"state": "APPROVED", "user": {"login": "ScottThurlow"}},
        ]
        result = rha.human_approval_present(reviews, bot_accounts)
        assert result == [
            "ScottThurlow"
        ], f"Human approval alongside copilot should count; got {result}"
    finally:
        os.environ.pop("BOT_ACCOUNTS", None)


def test_copilot_exact_login_match():
    """Exact-string matching on 'copilot[bot]' — the brackets are literal."""
    # 'copilot' without brackets must NOT be excluded if COPILOT_BOT_LOGIN="copilot[bot]"
    # (GitHub returns the login as 'copilot[bot]'; plain 'copilot' would be a different user)
    bot_accounts = {"copilot[bot]"}
    reviews_bare = [{"state": "APPROVED", "user": {"login": "copilot"}}]
    # 'copilot' (no brackets) is NOT in bot_accounts → treated as human
    result = rha.human_approval_present(reviews_bare, bot_accounts)
    assert "copilot" in result, "bare 'copilot' (not the bot) should be treated as human"

    # 'copilot[bot]' IS in bot_accounts → excluded
    reviews_bot = [{"state": "APPROVED", "user": {"login": "copilot[bot]"}}]
    result_bot = rha.human_approval_present(reviews_bot, bot_accounts)
    assert result_bot == [], "copilot[bot] must be excluded"


# ── CODEOWNERS health check ──────────────────────────────────────────────────
def test_codeowners_has_no_fallback_owner_placeholder():
    """gen_codeowners.sh falls back to the literal string 'OWNER' when the
    owner argument is omitted and `gh repo view` is unavailable (e.g. no auth).
    A CODEOWNERS file containing '@OWNER' points to a non-existent user and
    silently disables the 'Require review from Code Owners' branch-protection
    rule — bots could merge protected-surface changes without human review.

    This test acts as a regression guard: if the generator is ever re-run
    without an explicit owner arg in a no-auth environment, the test fails
    before the broken file can be committed.
    """
    codeowners = Path(__file__).resolve().parents[2] / ".github" / "CODEOWNERS"
    assert codeowners.exists(), ".github/CODEOWNERS does not exist"
    content = codeowners.read_text(encoding="utf-8")
    # Allow '@OWNER' only inside comment lines (the header explains the fallback).
    non_comment_lines = [
        ln for ln in content.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ]
    for ln in non_comment_lines:
        assert "@OWNER" not in ln, (
            f".github/CODEOWNERS contains literal '@OWNER' on a non-comment line: {ln!r}\n"
            "Re-run: scripts/framework/gen_codeowners.sh @<real-owner-login>"
        )


# ── #994: layered bot detection (type / [bot] suffix / case-insensitive list) ─
def test_user_type_bot_excluded_even_when_not_in_bot_accounts():
    """A reviewer GitHub reports as user.type == "Bot" is never human, even if the
    login isn't enumerated in BOT_ACCOUNTS (unlisted app fail-open, #994)."""
    reviews = [{"state": "APPROVED", "user": {"login": "github-actions", "type": "Bot"}}]
    assert rha.human_approval_present(reviews, set()) == []


def test_bracket_bot_suffix_excluded_even_when_not_in_bot_accounts():
    """copilot-pull-request-reviewer[bot] — the login GitHub's Copilot review
    actually submits as — is excluded by the [bot] suffix though machine-accounts
    only lists 'copilot[bot]' (#994)."""
    reviews = [{"state": "APPROVED", "user": {"login": "copilot-pull-request-reviewer[bot]"}}]
    assert rha.human_approval_present(reviews, {"copilot[bot]"}) == []


def test_bot_accounts_match_is_case_insensitive():
    """A PAT machine-user (type "User", no [bot] suffix) is excluded via BOT_ACCOUNTS
    regardless of login case (#994)."""
    reviews = [{"state": "APPROVED", "user": {"login": "HOSWorkerTutelare", "type": "User"}}]
    assert rha.human_approval_present(reviews, {"hosworkertutelare"}) == []


def test_is_bot_reviewer_direct():
    assert rha.is_bot_reviewer("x[bot]", "", set()) is True
    assert rha.is_bot_reviewer("anyone", "Bot", set()) is True
    assert rha.is_bot_reviewer("MachineUser", "User", {"machineuser"}) is True
    assert rha.is_bot_reviewer("ScottThurlow", "User", {"hos-worker-hos[bot]"}) is False


# ── #994: main() fail-closed on empty BOT_ACCOUNTS + protected surface ────────
_SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "framework" / "require_human_approval.py"
)


def _run_main(tmp_path, changed, reviews, bot_accounts_env):
    changed_file = tmp_path / "changed.txt"
    changed_file.write_text("\n".join(changed) + "\n")
    reviews_file = tmp_path / "reviews.json"
    reviews_file.write_text(json.dumps(reviews))
    env = dict(os.environ)
    if bot_accounts_env is None:
        env.pop("BOT_ACCOUNTS", None)
    else:
        env["BOT_ACCOUNTS"] = bot_accounts_env
    return subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--changed-files-file",
            str(changed_file),
            "--reviews-file",
            str(reviews_file),
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def test_main_exit2_when_bot_accounts_empty_on_protected_surface(tmp_path):
    """Protected surface touched + BOT_ACCOUNTS empty → exit 2 (misconfig), even
    with an APPROVED review present (#994)."""
    r = _run_main(
        tmp_path,
        changed=["AGENTS.md"],
        reviews=[{"state": "APPROVED", "user": {"login": "ScottThurlow", "type": "User"}}],
        bot_accounts_env="",
    )
    assert r.returncode == 2, r.stderr
    assert "MISCONFIGURED" in r.stderr


def test_main_no_protected_surface_passes_even_with_empty_bot_accounts(tmp_path):
    """The misconfig gate only fires when a protected surface is actually touched."""
    r = _run_main(
        tmp_path,
        changed=["README.md"],
        reviews=[],
        bot_accounts_env="",
    )
    assert r.returncode == 0, r.stderr


def test_main_only_bot_approval_fails_closed_via_suffix(tmp_path):
    """Overseer ([bot]) approval on a protected surface, BOT_ACCOUNTS populated →
    exit 1 (no human), not a pass (#994)."""
    r = _run_main(
        tmp_path,
        changed=["AGENTS.md"],
        reviews=[{"state": "APPROVED", "user": {"login": "hos-overseer-hos[bot]", "type": "Bot"}}],
        bot_accounts_env="hos-overseer-hos[bot]",
    )
    assert r.returncode == 1, r.stderr


def test_main_human_approval_passes(tmp_path):
    r = _run_main(
        tmp_path,
        changed=["AGENTS.md"],
        reviews=[
            {"state": "APPROVED", "user": {"login": "hos-overseer-hos[bot]", "type": "Bot"}},
            {"state": "APPROVED", "user": {"login": "ScottThurlow", "type": "User"}},
        ],
        bot_accounts_env="hos-overseer-hos[bot]",
    )
    assert r.returncode == 0, r.stderr
