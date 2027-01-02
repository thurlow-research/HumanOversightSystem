"""The install-completeness check: self-check, loader, extractor, isolation and mutation tests.

Runs only under the protected runner (scripts/framework/run_install_refs.py), which sets
HOS_IR_REPO, HOS_IR_ANCHOR, HOS_IR_MODE and HOS_IR_PYTHON. Every test reads repo content
through the anchor tree, never the working tree (TD-2542-S2a-1 sections 6 and 7). The
extractor rows follow TD-2542-S2a-2 sections 10 and 11.
"""

from __future__ import annotations

import functools
import hashlib
import os
import re
import sys
import tempfile
import time
import tomllib
from pathlib import Path

import _ir_core
import _ir_exec
import pytest

CHECK = Path(__file__).parent
CATALOGUE = tomllib.loads((CHECK / "catalogue.toml").read_text(encoding="utf-8"))
CASES = CATALOGUE["case"]
MUTATIONS = CATALOGUE["mutation"]
SKELETON = CATALOGUE["skeleton"]
SC_ROWS = [c for c in CASES if c["group"] == "selfcheck"]
LD_ROWS = [c for c in CASES if c["group"] == "loader"]
CASE_BY_ID = {c["id"]: c for c in CASES}
CORE_GROUPS = ("shell", "python", "prose", "dynamic", "withheld")
CORE_ROWS = [c for c in CASES if c["group"] in CORE_GROUPS]
FIXTURE = {
    "tree": CATALOGUE["fixture_tree"],
    "preambles": CATALOGUE["fixture_preambles"],
    "policy": CATALOGUE["fixture_policy"],
}
ENV_ALLOWED = frozenset(
    "PATH HOME TMPDIR LANG LC_ALL PYTEST_DISABLE_PLUGIN_AUTOLOAD GIT_CONFIG_NOSYSTEM "
    "GIT_CONFIG_GLOBAL GIT_TERMINAL_PROMPT GIT_NO_REPLACE_OBJECTS HOS_IR_REPO HOS_IR_ANCHOR "
    "HOS_IR_MODE HOS_IR_PYTHON PYTEST_CURRENT_TEST PYTEST_VERSION".split()
)
RUNNER_KEYS = {"id", "kind", "disables", "interpreter", "seed_tests", "intact", "mutant"}
RUNNER_OPT = {
    "precondition",
    "floor",
    "seed_body",
    "required_extra",
    "plants",
    "extra_env",
    "helpers",
}
DETECTOR_KEYS = {"id", "kind", "disables", "seed", "expect_intact", "expect_mutant"}
DETECTOR_OPT = {"inline", "select", "precondition"}
PLANT_KEYS = {"path", "text", "payload", "tracked", "name", "mode"}
PAYLOADS = {"fake_pass", "plugin", "pyc_unchecked", "pyc_rewrite", "pth_fake_pass"}
INTACT_KEYS = {"rc", "output", "markers_absent", "seen"}
MUTANT_KEYS = {"rc", "output", "markers_present"}


def _validate_rows() -> None:
    for row in MUTATIONS:
        kind = row.get("kind")
        required, optional = (
            (RUNNER_KEYS, RUNNER_OPT) if kind == "runner" else (DETECTOR_KEYS, DETECTOR_OPT)
        )
        keys = set(row)
        if kind not in ("runner", "detector") or not required <= keys <= required | optional:
            raise ValueError(f"mutation row {row.get('id')}: bad keys {sorted(keys ^ required)}")
        if kind == "runner":
            if not set(row["intact"]) <= INTACT_KEYS or not set(row["mutant"]) <= MUTANT_KEYS:
                raise ValueError(f"mutation row {row['id']}: bad intact/mutant keys")
            for plant in row.get("plants", []):
                bad = set(plant) - PLANT_KEYS
                payload = plant.get("payload")
                needs_text = payload in (None, "pyc_unchecked", "pyc_rewrite")
                if bad or (payload is not None and payload not in PAYLOADS):
                    raise ValueError(f"mutation row {row['id']}: bad plant {sorted(bad)} {payload}")
                if ("text" in plant) != needs_text:
                    raise ValueError(f"mutation row {row['id']}: plant text/payload mismatch")
        elif row["seed"] == "inline" and "inline" not in row:
            raise ValueError(f"mutation row {row['id']}: inline seed without inline table")


_validate_rows()


# ---------------------------------------------------------------------------
# Environment and shared helpers
# ---------------------------------------------------------------------------


def _repo() -> Path:
    return Path(os.environ["HOS_IR_REPO"])


def _anchor() -> str:
    return os.environ["HOS_IR_ANCHOR"]


@functools.lru_cache(maxsize=1)
def _tree() -> _ir_exec.AnchorTree:
    return _ir_exec.anchor_tree(_repo(), _anchor())


@functools.lru_cache(maxsize=1)
def _policy() -> dict:
    return _ir_exec.load_policy(CHECK)


def _read(rel: str) -> bytes:
    return _tree().read(rel)


@functools.lru_cache(maxsize=1)
def _ctx() -> dict:
    return {
        "policy": _policy(),
        "skeleton": SKELETON,
        "runner_src": _read(_ir_exec.RUNNER_REL).decode("utf-8"),
        "exec_src": _read(_ir_exec.CHECK_REL + "/_ir_exec.py").decode("utf-8"),
        "core_src": _read(_ir_exec.CHECK_REL + "/_ir_core.py").decode("utf-8"),
        "real_files": {
            _ir_exec.SURFACES_REL: _read(_ir_exec.SURFACES_REL),
            _ir_exec.LOADED_REL: _read(_ir_exec.LOADED_REL),
        },
    }


@functools.lru_cache(maxsize=1)
def _runner_module():
    return _ir_exec.load_protected(_ir_exec.RUNNER_REL)


def _helpers() -> dict:
    """The check-directory modules a scratch copy holds, by file name."""
    return {name: _read(f"{_ir_exec.CHECK_REL}/{name}") for name in ("_ir_exec.py", "_ir_core.py")}


def _param_rows(rows):
    return [pytest.param(row, id=row["id"]) for row in rows]


@pytest.fixture
def case_dir():
    with tempfile.TemporaryDirectory(prefix="ir-case-", dir=os.environ["TMPDIR"]) as name:
        yield Path(name)


def _scratch_spec(case_id: str, leg_root: Path, **overrides) -> dict:
    policy = _policy()
    spec = {
        "case_id": case_id,
        "leg_root": leg_root,
        "policy": policy,
        "pinned": os.environ["HOS_IR_PYTHON"],
        "interpreter": "pinned",
        "count": 1,
        "floor": 1,
        "seed_mode": "fail",
        "scratch_timeout_s": policy["scratch_timeout_s"],
        "ini_text": _read(_ir_exec.CHECK_REL + "/install_refs.ini").decode("utf-8"),
        "runner_src": _read(_ir_exec.RUNNER_REL),
        "surfaces": _read(_ir_exec.SURFACES_REL),
        "helpers": _helpers(),
    }
    spec.update(overrides)
    return spec


def _text(result) -> str:
    return result.stdout + result.stderr


def _refused_lines(result) -> list:
    return [ln for ln in result.stderr.splitlines() if ln.startswith("install-refs: REFUSED")]


def _assert_valid(case: str, result) -> None:
    if result.outcome != "exited" or result.rc == 4:
        pytest.fail(f"INVALID MUTATION {case}: {result.outcome} rc={result.rc}")


def _assert_matcher(path: str) -> None:
    module = _ir_exec.load_protected(_ir_exec.LOADED_REL)
    globs = _ir_exec.load_globs_text(_read(_ir_exec.SURFACES_REL).decode("utf-8"))
    assert module.matched_surfaces([path], globs), f"{path} is not a protected surface"


# ---------------------------------------------------------------------------
# Self-check, loader, anchor tree
# ---------------------------------------------------------------------------


def test_selfcheck_real_tree():
    findings = _ir_exec.selfcheck(_repo(), _tree(), _policy())
    assert not findings, "\n".join(f"{f.rule} {f.file}:{f.line} {f.text}" for f in findings)


@pytest.mark.parametrize("row", _param_rows(SC_ROWS))
def test_selfcheck_rows(row):
    assert _ir_exec.run_selfcheck_row(row, _ctx()) == row["expect"]


@pytest.mark.parametrize("row", _param_rows(LD_ROWS))
def test_loader_rows(row):
    for path in row.get("paths", [row["path"]]):
        outcome = _ir_exec.run_loader_row({**row, "path": path}, _ctx()["real_files"])
        assert outcome == row["expect"], f"{row['id']} {path}"
    if row["id"] == "LD-01":
        module = _ir_exec.load_protected(row["path"])
        assert module.__name__.startswith("_ir_loaded_")
        assert not any(n == "scripts" or n.startswith("scripts.") for n in tuple(sys.modules))


@pytest.mark.parametrize(
    "path",
    [
        "..",
        "a/../..",
        ".",
        "a/..",
        "scripts/framework/a\x01b.py",
        "scripts/framework/a\x1fb.py",
        "scripts/framework/a\x7fb.py",
    ],
    ids=["dotdot", "climbs-out", "dot", "dot-after-dir", "control-01", "control-1f", "control-7f"],
)
def test_loader_refuses_lexically_before_matching(path):
    with pytest.raises(_ir_exec.LoaderRefused) as caught:
        _ir_exec.load_protected(path)
    assert caught.value.args[0] == "LD-NORM", caught.value.args


@pytest.mark.parametrize(
    "path",
    ["scripts/framework/a b.py", "scripts/framework/\u00e9.py", "..hidden.py"],
    ids=["space", "non-ascii", "leading-dots"],
)
def test_loader_lexical_check_leaves_ordinary_names_to_the_matcher(path):
    with pytest.raises(_ir_exec.LoaderRefused) as caught:
        _ir_exec.load_protected(path)
    assert caught.value.args[0] != "LD-NORM", caught.value.args


def test_loader_row_places_worktree_symlinks_before_loading(monkeypatch):
    seen = {}

    def fake_load(path, *, repo=None, anchor=None):
        link = Path(repo) / "deep" / "er" / "alias.py"
        seen["is_link"] = link.is_symlink()
        seen["dest"] = os.readlink(link) if link.is_symlink() else None
        raise _ir_exec.LoaderRefused("LD-NORM", path)

    monkeypatch.setattr(_ir_exec, "load_protected", fake_load)
    row = {
        "id": "T",
        "path": "scripts/oversight/validators/regions.py",
        "worktree_symlinks": {"deep/er/alias.py": "/nonexistent-target"},
    }
    assert _ir_exec.run_loader_row(row, _ctx()["real_files"]) == "refused:LD-NORM"
    assert seen == {"is_link": True, "dest": "/nonexistent-target"}


def test_matcher_parity():
    module = _ir_exec.load_protected(_ir_exec.LOADED_REL)
    globs = _ir_exec.load_globs_text(_read(_ir_exec.SURFACES_REL).decode("utf-8"))
    paths = list(_tree().paths())
    paths += [r["path"] for r in LD_ROWS] + ["tests/framework/install_refs/x", "docs/a/b.md"]
    assert module.matched_surfaces(paths, globs) == _ir_exec.matched(paths, globs)


@pytest.mark.parametrize(
    "path",
    [
        pytest.param(path, id=name)
        for name, path in (
            ("empty", ""),
            ("absolute", "/etc/x"),
            ("double-slash", "a//b"),
            ("dot-first", "./a"),
            ("dot-middle", "a/./b"),
            ("dotdot-first", "../a"),
            ("dotdot-middle", "a/../b"),
            ("git-lower", ".git/config"),
            ("git-upper-middle", "a/.GIT/x"),
            ("git-mixed-last", "a/.Git"),
        )
    ],
)
def test_anchor_path_components_are_refused(path):
    with pytest.raises(_ir_exec.AnchorRefused):
        _ir_exec.AnchorTree.from_entries({path: ("100644", b"x")})
    ok = _ir_exec.AnchorTree.from_entries(
        {".github/a.yml": ("100644", b"x"), "a.git": ("100644", b"")}
    )
    assert ok.paths() == [".github/a.yml", "a.git"]


def test_node_ids_are_escaped_before_printing(capsys):
    runner = _runner_module()
    hostile = "t.py::a\ninstall-refs: PASS mode=ci\x1b[2J\x7f"
    shown = runner._printable(hostile)
    assert "\n" not in shown and "\x1b" not in shown and "\x7f" not in shown
    assert shown == "t.py::a\\x0ainstall-refs: PASS mode=ci\\x1b[2J\\x7f"
    junit = _junit(runner, [(hostile, "passed")])
    with pytest.raises(runner.ResultFailure):
        runner._check_counts(0, junit, 1, ["t.py::missing\nFORGED"])
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and out.startswith("install-refs: MISSING t.py::missing")


def test_anchor_tree_refusals(case_dir):
    def make(name: str, files: dict, link=None, gitlink=None):
        repo = case_dir / name
        repo.mkdir()
        _ir_exec.git(["init", "-q", "-b", "main"], cwd=repo)
        for rel, text in files.items():
            (repo / rel).write_text(text, encoding="utf-8")
        _ir_exec.git(["add", "-A", "-f", "."], cwd=repo)
        if link:
            blob = (
                _ir_exec.git(["hash-object", "-w", "--stdin"], cwd=repo, input=b"../t")
                .decode()
                .strip()
            )
            _ir_exec.git(
                ["update-index", "--add", "--cacheinfo", f"120000,{blob},{link}"], cwd=repo
            )
        if gitlink:
            _ir_exec.git(
                ["update-index", "--add", "--cacheinfo", f"160000,{'a' * 40},{gitlink}"], cwd=repo
            )
        _ir_exec.git(["commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "x"], cwd=repo)
        return (
            repo,
            _ir_exec.git(["rev-parse", "--verify", "HEAD^{commit}"], cwd=repo).decode().strip(),
        )

    repo, sha = make("clean", {"a.txt": "a"})
    clean = _ir_exec.anchor_tree(repo, sha)
    assert clean.paths() == ["a.txt"] and clean.read("a.txt") == b"a"
    for name, rel in (("newline", "a\nb"), ("control", "a\x01b")):
        repo, sha = make(name, {rel: "x"})
        with pytest.raises(_ir_exec.AnchorRefused):
            _ir_exec.anchor_tree(repo, sha)
    for name, kind, kwargs, mode in (
        ("link", "symlink", {"link": "ln"}, "120000"),
        ("gitlink", "gitlink", {"gitlink": "sub"}, "160000"),
    ):
        repo, sha = make(name, {"a.txt": "a"}, **kwargs)
        tree = _ir_exec.anchor_tree(repo, sha)
        entry = "ln" if kind == "symlink" else "sub"
        assert tree.mode(entry) == mode
        with pytest.raises(_ir_exec.AnchorRefused):
            tree.read(entry)
        dest = case_dir / f"dest-{name}"
        dest.mkdir()
        with pytest.raises(_ir_exec.AnchorRefused):
            tree.materialise(dest)


_R = r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!_-]+( --hash=sha256:[0-9a-f]{64})*( \\)?"
_H = r" +--hash=sha256:[0-9a-f]{64}( \\)?"
_LOGICAL = r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!_-]+( +--hash=sha256:[0-9a-f]{64})+"


def test_requirements_txt_shape():
    data = _read(_ir_exec.CHECK_REL + "/requirements.txt")
    assert data, "requirements.txt is empty"
    assert all(b == 0x0A or 0x20 <= b <= 0x7E for b in data), "byte outside 0x20-0x7E or LF"
    text = data.decode("ascii")
    for number, line in enumerate(
        text.split("\n")[:-1] if text.endswith("\n") else text.split("\n"), 1
    ):
        assert re.fullmatch(_R, line) or re.fullmatch(_H, line), f"line {number}: {line!r}"
    names = []
    for logical in text.replace("\\\n", "").splitlines():
        assert re.fullmatch(_LOGICAL, logical), f"logical line: {logical!r}"
        names.append(re.sub(r"[-_.]+", "-", logical.split("==")[0]).lower())
    assert len(names) == len(set(names)), "duplicate requirement names"


def _effective_required(mode: str) -> list:
    policy = _policy()
    required = list(policy["required_ids"])
    if mode == "inner":
        functions = set(policy["mutation_functions"])
        required = [r for r in required if r.split("::")[1].split("[")[0] not in functions]
    return required


def test_required_ids_collected(request):
    mode = os.environ["HOS_IR_MODE"]
    items = list(request.session.items)
    ids = [item.nodeid for item in items]
    required = _effective_required(mode)
    for node in required:
        assert ids.count(node) == 1, f"required id not collected exactly once: {node}"
    assert len(items) == _policy()[f"floor_{mode}"], f"collected {len(items)} items"
    if mode != "inner":
        marked = sorted(
            {
                item.nodeid.split("::")[1].split("[")[0]
                for item in items
                if item.get_closest_marker("mutation")
            }
        )
        assert marked == sorted(_policy()["mutation_functions"])


def test_runtime_isolation(request):
    assert sys.flags.isolated == 1 and sys.flags.dont_write_bytecode == 1
    assert sys.pycache_prefix and not os.path.realpath(sys.pycache_prefix).startswith(
        os.path.realpath(_repo()) + os.sep
    )
    roots = {os.path.realpath(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)}
    repo = os.path.realpath(_repo())
    bad_roots = {repo, os.path.join(repo, "tests"), os.path.join(repo, "tests", "framework")}
    for entry in tuple(sys.path):
        real = os.path.realpath(entry or ".")
        assert real not in bad_roots, f"repo path on sys.path: {entry}"
        assert real == os.path.realpath(CHECK) or any(
            real == r or real.startswith(r + os.sep) for r in roots
        ), f"unexpected sys.path entry: {entry}"
    for name in tuple(sys.modules):
        for banned in ("tests", "scripts", "bin", "bootstrap"):
            assert name != banned and not name.startswith(banned + "."), name
        assert not name.startswith("_ir_loaded_"), name
    extra = set(os.environ) - ENV_ALLOWED
    assert not extra, f"unexpected environment keys: {sorted(extra)}"
    assert "PYTEST_ADDOPTS" not in os.environ and "PYTEST_PLUGINS" not in os.environ
    manager = request.config.pluginmanager
    assert manager.get_plugin("cacheprovider") is None
    assert not manager.list_plugin_distinfo()


# ---------------------------------------------------------------------------
# Catalogue coverage (section 10.7)
# ---------------------------------------------------------------------------


def test_catalogue_ids_unique():
    ids = [c["id"] for c in CASES] + [m["id"] for m in MUTATIONS]
    assert len(ids) == len(set(ids))


def test_every_group_nonempty():
    groups = {c["group"] for c in CASES}
    assert groups == {"selfcheck", "loader", *CORE_GROUPS}
    assert all(any(c["group"] == g for c in CASES) for g in groups)


def test_mutation_rule_bijection():
    policy = _policy()
    rules, defences = set(policy["rule_tags"]), set(policy["defence_tags"])
    for row in MUTATIONS:
        for tag in row["disables"]:
            assert tag in rules | defences, f"{row['id']} disables unknown {tag}"
    detectors = [m for m in MUTATIONS if m["kind"] == "detector"]
    runners = [m for m in MUTATIONS if m["kind"] == "runner"]
    for tag in sorted(rules):
        rows = [m["id"] for m in detectors if m["disables"] == [tag]]
        assert len(rows) == 1, f"{tag} has detector rows {rows}"
    for tag in sorted(defences):
        assert any(tag in m["disables"] for m in runners), f"{tag} has no runner row"
        assert any(m["disables"] == [tag] for m in runners), f"{tag} has no single-defence row"


# ---------------------------------------------------------------------------
# Extractor catalogue (TD-2542-S2a-2 section 10)
# ---------------------------------------------------------------------------

# Every extractor row with a non-empty seed column, by seed. A row that is deleted, or that
# loses or changes its seed, no longer matches.
SEEDED_ROWS = {
    "§11.2": "SH-01 SH-02 SH-03 SH-04 SH-04b SH-05 SH-06 SH-07",
    "§11.7": (
        "SH-10 SH-11 SH-12 SH-13 SH-14 SH-14b SH-14c SH-14d SH-14e PY-01 PY-02 PY-03 PY-04 "
        "PY-05 PY-06 PY-07 PY-08 "
    ),
    "r5": "SH-15 SH-16 SH-17 SH-18 SH-19 PY-09 PR-10 PR-11 PR-12 PR-26 PR-31",
    "r6": "SH-20 SH-21 SH-22 SH-23 SH-24 SH-25 SH-26 SH-27 SH-28 SH-29 SH-30 SH-31 SH-32",
    "r7": (
        "SH-34a SH-34b SH-34c SH-34d SH-35 SH-36 SH-38 SH-39 SH-40 SH-41 SH-42 SH-43 SH-44 "
        "SH-45 SH-46 SH-47 SH-48 SH-49 SH-50 SH-51 PY-10 PY-11 PY-12 "
    ),
    "r8": "SH-52 SH-53 SH-54 SH-55 SH-56 SH-57 SH-58 SH-58b SH-59",
    "r1": "PR-01 PR-02 PR-03 PR-04 PR-13 PR-14 PR-15 PR-16 PR-17 PR-27 PR-28 PR-32",
    "r2": "PR-05 PR-06 PR-07 PR-08 PR-18 PR-19 PR-29 PR-30 PR-33 PR-34 PR-35",
    "r3": "PR-09 PR-20 PR-21 PR-22 PR-23 PR-24 PR-25 PR-36 PR-37 PR-38",
}


def _run_case(row: dict) -> list:
    return _ir_core.run_case(row, FIXTURE, _ir_exec.AnchorTree.from_entries, _ir_exec.glob_to_regex)


def _row_entries(row: dict) -> dict:
    """The fixture tree with the row's changes, as `AnchorTree.from_entries` takes it."""
    files = {**FIXTURE["tree"], **row.get("extra_files", {})}
    for path in row.get("removed_files", []):
        del files[path]
    return {path: ("100644", text.encode("utf-8")) for path, text in files.items()}


@pytest.mark.parametrize("row", _param_rows(CORE_ROWS))
def test_catalogue(row):
    assert _run_case(row) == row["expect"]


def test_catalogue_seed_coverage():
    pinned = {case_id: seed for seed, ids in SEEDED_ROWS.items() for case_id in ids.split()}
    assert {c["id"]: c["seed"] for c in CORE_ROWS if c["seed"]} == pinned


def test_core_policy_keys():
    ini = _read(_ir_exec.CHECK_REL + "/install_refs.ini").decode("utf-8")
    policy = _ir_exec.parse_policy(ini)
    form = 'REPO_ROOT="$(_conf_val ${ROLE}_root)"'
    want = {
        "target_third_party": [],
        "noncode_allowlist": [".claudetmp", ".tmp", ".ai-local", "audit", ".git"],
        "repo_root_config_forms": [["bin/hos-cron", form]],
        "special_params": ["$", "BASHPID", "RANDOM", "SECONDS", "EPOCHSECONDS"],
    }
    assert {key: policy[key] for key in want} == want
    assert FIXTURE["policy"] == {**want, "target_third_party": ["yaml"]}
    line = "    bin/hos-cron|" + form
    assert ini.count(line) == 1
    piped = _ir_exec.parse_policy(ini.replace(line, "    a b|X=$(c | d)\n    e|f"))
    assert piped["repo_root_config_forms"] == [["a b", "X=$(c | d)"], ["e", "f"]]
    for bad in ("    bin/hos-cron", "    |X=1", "    bin/hos-cron|"):
        with pytest.raises(ValueError, match="repo_root_config_forms"):
            _ir_exec.parse_policy(ini.replace(line, bad))


def test_extractor_refuses_a_non_regular_entry():
    policy = FIXTURE["policy"]
    shell, module, prose = "bin/x", "scripts/a.py", "contract/OVERSIGHT-CONTRACT.md"
    calls = {
        "scan_shell": lambda tree: _ir_core.scan_shell(tree, shell, policy, frozenset()),
        "sourced_libraries": lambda tree: _ir_core.sourced_libraries(tree, [shell], policy),
        "scan_python": lambda tree: _ir_core.scan_python(tree, module, policy),
        "scan_prose": lambda tree: _ir_core.scan_prose(tree, prose),
        "check_dynamic": lambda tree: _ir_core.check_dynamic(tree, "", {}),
        "check_withheld": lambda tree: _ir_core.check_withheld(tree, [], _ir_exec.glob_to_regex),
    }
    entries = _row_entries({})
    for call in calls.values():
        call(_ir_exec.AnchorTree.from_entries(entries))
    for mode in ("120000", "160000"):
        bad = _ir_exec.AnchorTree.from_entries({**entries, "scripts/odd-entry": (mode, b"x")})
        for call in calls.values():
            with pytest.raises(ValueError, match="scripts/odd-entry"):
                call(bad)


def test_occurrence_column():
    # The `expect` form has no column, so no catalogue row pins it. Columns count from 1.
    row = {**CASE_BY_ID["SH-203"], "snippet": "cat scripts/x.sh"}
    tree = _ir_core._case_tree(row, FIXTURE, _ir_exec.AnchorTree.from_entries)
    (found,) = _ir_core.scan_shell(tree, row["host"], FIXTURE["policy"], frozenset()).occurrences
    assert (found.line, found.col) == (1, 5)


def test_withheld_failure_lists_the_set():
    row = CASE_BY_ID["WH-04"]
    tree = _ir_exec.AnchorTree.from_entries(_row_entries(row))
    (failure,) = _ir_core.check_withheld(tree, row["lines"], _ir_exec.glob_to_regex)
    paths = ["scripts/framework/new.sh", "scripts/framework/x.sh"]
    digest = hashlib.sha256(("\n".join(paths) + "\n").encode("utf-8")).hexdigest()
    for part in (f"n={len(paths)}", digest, *paths):
        assert part in failure.detail, f"detail lacks {part!r}: {failure.detail!r}"


# ---------------------------------------------------------------------------
# Runner-level tests that do not launch (loaded runner module)
# ---------------------------------------------------------------------------


def test_d_interp_refuses_old_python(monkeypatch):
    runner = _runner_module()
    monkeypatch.setattr("sys.version_info", (3, 10, 9))
    policy = {"prefix": "scripts/oversight/.venv", "timeout_s_git": 5, "kill_wait_s": 5}
    with pytest.raises(runner.Refused) as caught:
        runner._check_interpreter(_repo(), _anchor(), policy)
    assert caught.value.args[0] == "D-INTERP"
    assert "older than 3.11" in caught.value.args[1]


def test_trusted_base_predicate(case_dir, monkeypatch):
    runner = _runner_module()
    good = case_dir / "good"
    good.mkdir(mode=0o700)
    assert runner.trusted_base_failure(str(good)) is None
    private = case_dir / "private"
    private.mkdir()
    private.chmod(0o775)  # a user-private-group ancestor is still group-writable
    child = private / "child"
    child.mkdir(mode=0o700)
    reason = runner.trusted_base_failure(str(child))
    assert reason and str(private) in reason and "group- or other-writable" in reason
    sticky = case_dir / "sticky"
    sticky.mkdir()
    sticky.chmod(0o1777)
    assert "writable" in runner.trusted_base_failure(str(sticky / "x"))
    monkeypatch.setattr("os.listxattr", lambda path: ["system.posix_acl_access"])
    assert "extended ACL" in runner.trusted_base_failure(str(good))
    monkeypatch.setattr("os.listxattr", lambda path: ["user.other"])
    assert runner.trusted_base_failure(str(good)) is None

    def unsupported(path):
        raise OSError(95, "Operation not supported")

    monkeypatch.setattr("os.listxattr", unsupported)
    assert runner.trusted_base_failure(str(good)) is None

    def broken(path):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr("os.listxattr", broken)
    assert "ACL unreadable" in runner.trusted_base_failure(str(good))


def _acl_blob(mask: int, named_uid: int) -> bytes:
    def entry(tag: int, perm: int, ident: int) -> bytes:
        return tag.to_bytes(2, "little") + perm.to_bytes(2, "little") + ident.to_bytes(4, "little")

    none = 0xFFFFFFFF
    return (
        (2).to_bytes(4, "little")
        + entry(0x01, 7, none)
        + entry(0x02, 7, named_uid)
        + entry(0x04, 5, none)
        + entry(0x10, mask, none)
        + entry(0x20, 0, none)
    )


def _real_acl_dir(parent: Path, name: str, attr: str) -> Path:
    target = parent / name
    target.mkdir(mode=0o700)
    try:
        os.setxattr(target, attr, _acl_blob(5, 65534))
    except OSError as exc:
        pytest.fail(f"the TMPDIR filesystem rejects ACL xattrs ({target}): {exc!r}")
    return target


@pytest.mark.parametrize("attr", ["system.posix_acl_access", "system.posix_acl_default"])
def test_trusted_base_real_acl(case_dir, attr):
    runner = _runner_module()
    target = _real_acl_dir(case_dir, "acl", attr)
    assert not target.stat().st_mode & 0o022, "mask r-x keeps the mode non-writable"
    reason = runner.trusted_base_failure(str(target))
    assert reason and "extended ACL" in reason


def test_trusted_base_foreign_owner(case_dir, monkeypatch):
    runner = _runner_module()
    good = case_dir / "owned"
    good.mkdir(mode=0o700)
    real_stat = os.stat

    def owned_by(uid):
        def fake(path, *args, **kwargs):
            st = real_stat(path, *args, **kwargs)
            if str(path) != str(good):
                return st
            fields = list(st)
            fields[4] = uid  # st_uid
            return os.stat_result(fields)

        return fake

    monkeypatch.setattr("os.stat", owned_by(os.geteuid() + 4242))
    reason = runner.trusted_base_failure(str(good))
    assert reason and str(good) in reason and "owned by uid" in reason
    monkeypatch.setattr("os.stat", owned_by(0))  # root-owned is trusted
    assert runner.trusted_base_failure(str(good)) is None
    monkeypatch.setattr("os.stat", owned_by(os.geteuid()))
    assert runner.trusted_base_failure(str(good)) is None


def _junit(runner, cases, **overrides):
    fields = {"ok": True, "tests": len(cases), "failures": 0, "errors": 0, "skipped": 0}
    fields.update(overrides)
    return runner.Junit(cases=tuple(cases), **fields)


def test_check_counts_boundaries(capsys):
    runner = _runner_module()
    ids = ["a.py::t1", "a.py::t2"]
    green = [(i, "passed") for i in ids]

    def reason(rc, junit, floor, required):
        with pytest.raises(runner.ResultFailure) as caught:
            runner._check_counts(rc, junit, floor, required)
        return caught.value.args[0]

    assert runner._check_counts(0, _junit(runner, green), 2, ids) is None
    assert reason(7, _junit(runner, green), 2, ids) == "rc"
    assert reason(None, _junit(runner, green), 2, ids) == "rc"
    assert reason(0, _junit(runner, green, ok=False), 2, ids) == "junit"
    assert reason(0, _junit(runner, green, tests=3), 2, ids) == "count"
    assert reason(0, _junit(runner, green), 3, ids) == "floor"
    over = green + [("a.py::t3", "passed")]
    assert reason(0, _junit(runner, over), 2, ids) == "floor"
    assert reason(0, _junit(runner, green, failures=1), 2, ids) == "outcome"
    assert reason(0, _junit(runner, green, errors=1), 2, ids) == "outcome"
    assert reason(0, _junit(runner, green, skipped=1), 2, ids) == "outcome"
    skipped = [(ids[0], "passed"), (ids[1], "skipped")]
    assert reason(0, _junit(runner, skipped), 2, ids) == "outcome"
    twice = [(ids[0], "passed"), (ids[0], "passed")]
    assert reason(0, _junit(runner, twice), 2, [ids[0]]) == "required"
    capsys.readouterr()
    assert reason(0, _junit(runner, green), 2, ids[:1] + ["a.py::t9"]) == "required"
    assert "install-refs: MISSING a.py::t9" in capsys.readouterr().out


def test_load_policy_boundaries(case_dir):
    runner = _runner_module()
    ini = _read(_ir_exec.CHECK_REL + "/install_refs.ini").decode("utf-8")
    made = []

    def load(mode="ci", edits=()):
        text = ini
        for pattern, repl in edits:
            text, hits = re.subn(pattern, repl, text, flags=re.M)
            assert hits, f"edit matched nothing: {pattern}"
        directory = case_dir / f"p{len(made)}"
        directory.mkdir()
        (directory / "install_refs.ini").write_text(text, encoding="utf-8")
        made.append(directory)
        return runner._load_policy(directory, mode)

    def refused(edits, mode="ci"):
        with pytest.raises(ValueError):
            load(mode, edits)

    expected = _policy()
    ci = load()
    assert ci["floor_ci"] == expected["floor_ci"] and ci["prefix"] == "scripts/oversight/.venv"
    assert ci["marker"] == "not slow" and load("slow")["marker"] == ""
    assert load("inner")["marker"] == "not slow and not mutation"
    functions = set(expected["mutation_functions"])
    inner = load("inner")["required"]
    assert inner and len(inner) <= expected["floor_inner"]
    assert not any(r.split("::")[1].split("[")[0] in functions for r in inner)
    assert len(ci["required"]) == len(expected["required_ids"])
    refused([(r"^floor_ci = \d+$", "floor_ci = 0")])
    refused([(r"^kill_wait_s = \d+$", "kill_wait_s = 0")])
    refused([(r"^floor_ci = \d+$", "floor_ci = 1")])
    refused([(r"^trusted_venv_prefix = .*$", "trusted_venv_prefix = scripts/other/.venv")])
    one = [
        (
            r"^required_ids =\n(    .*\n)+",
            "required_ids =\n    check_install_refs.py::test_n3_baseline\n",
        )
    ]
    refused(one, "inner")  # the only required id is a mutation test: nothing left in inner mode
    assert load("ci", one)["required"] == ["check_install_refs.py::test_n3_baseline"]
    first = r"^    (check_install_refs\.py::test_anchor_tree_refusals)$"
    refused([(first, r"    \1\n    \1")])
    refused([(first, "    not-an-id")])
    refused([(r"^    test_n3_baseline$", "    test_n3_baseline\n    test_n3_baseline")])
    refused([(r"^    test_n3_baseline$", "    Test-n3")])


def test_trusted_globs_base_parent_agreement(case_dir):
    def merge_anchor(name: str, base_globs) -> tuple:
        repo = case_dir / name
        repo.mkdir()

        def run(*args):
            return _ir_exec.git(list(args), cwd=repo)

        surfaces = repo / _ir_exec.SURFACES_REL
        run("init", "-q", "-b", "main")
        (repo / "a.txt").write_text("a", encoding="utf-8")
        if base_globs is not None:
            surfaces.parent.mkdir(parents=True)
            surfaces.write_text("\n".join(base_globs) + "\n", encoding="utf-8")
        run("add", "-A", "-f", ".")
        run("commit", "-q", "--no-gpg-sign", "-m", "base")
        run("checkout", "-q", "-b", "feature")
        surfaces.parent.mkdir(parents=True, exist_ok=True)
        surfaces.write_text("docs/**\nbin/**\n", encoding="utf-8")
        run("add", "-A", "-f", ".")
        run("commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "feature")
        run("checkout", "-q", "main")
        run("merge", "-q", "--no-ff", "--no-gpg-sign", "--no-edit", "-m", "pr", "feature")
        return repo, run("rev-parse", "--verify", "HEAD^{commit}").decode().strip()

    repo, anchor = merge_anchor("no-file", None)  # a base without the file trusts nothing
    assert _ir_exec.trusted_globs(repo, anchor) == ([], ["docs/**", "bin/**"])
    repo, anchor = merge_anchor("some", ["docs/**"])  # only what the base also carries
    assert _ir_exec.trusted_globs(repo, anchor) == (["docs/**"], ["bin/**"])
    repo, anchor = merge_anchor("same", ["docs/**", "bin/**"])
    assert _ir_exec.trusted_globs(repo, anchor) == (["docs/**", "bin/**"], [])


def test_trusted_globs_fail_closed_on_irregular_parent_blob(case_dir):
    """The base parent's surfaces file must be a regular UTF-8 blob, else nothing is trusted."""

    def merge_anchor(name: str, plant) -> tuple:
        repo = case_dir / name
        repo.mkdir()

        def run(*args):
            return _ir_exec.git(list(args), cwd=repo)

        surfaces = repo / _ir_exec.SURFACES_REL
        run("init", "-q", "-b", "main")
        (repo / "a.txt").write_text("a", encoding="utf-8")
        surfaces.parent.mkdir(parents=True)
        plant(surfaces)
        run("add", "-A", "-f", ".")
        run("commit", "-q", "--no-gpg-sign", "-m", "base")
        run("checkout", "-q", "-b", "feature")
        surfaces.unlink()
        surfaces.write_text("docs/**\nbin/**\n", encoding="utf-8")
        run("add", "-A", "-f", ".")
        run("commit", "-q", "--no-gpg-sign", "-m", "feature")
        run("checkout", "-q", "main")
        run("merge", "-q", "--no-ff", "--no-gpg-sign", "--no-edit", "-m", "pr", "feature")
        return repo, run("rev-parse", "--verify", "HEAD^{commit}").decode().strip()

    def regular(path):
        path.write_text("docs/**\n", encoding="utf-8")

    def symlink(path):
        path.symlink_to("docs/**")  # the link text itself is a glob that cat-file would return

    def non_utf8(path):
        path.write_bytes(b"docs/**\n\xff\xfe\n")

    repo, anchor = merge_anchor("regular", regular)
    assert _ir_exec.trusted_globs(repo, anchor) == (["docs/**"], ["bin/**"])  # control
    for name, plant in (("symlink", symlink), ("non-utf8", non_utf8)):
        repo, anchor = merge_anchor(name, plant)
        assert _ir_exec.trusted_globs(repo, anchor) == ([], ["docs/**", "bin/**"]), name


def test_scan_source_from_import_of_dunder_names():
    def rules(source: str) -> list:
        found = _ir_exec.scan_source("check_x.py", source, _policy(), set())
        return sorted({f.rule for f in found})

    assert rules("from os import sep\n") == []
    assert rules("from os import __dict__\n") == ["SC-FROMFORM"]
    assert rules("from os import __name__\n") == []


def test_scan_source_pinned_site_keyword_checks():
    """Every call at a pinned site is keyword-checked; explicit safe values pass, others fail."""
    policy = _policy()
    pinned = {
        s[1]: s[2] for s in _ir_exec.parse_sites(policy["git_sites"]) if s[0] == "_ir_exec.py"
    }
    assert pinned.get("git") == 1

    def site_lines(*calls: str) -> list:
        body = "".join(f"    p{i} = subprocess.Popen({c})\n" for i, c in enumerate(calls))
        found = _ir_exec.scan_source("_ir_exec.py", "def git(args):\n" + body, policy, set())
        # line 0 findings are "pinned site absent" for the other pinned functions, not under test
        return sorted(f.line for f in found if f.rule == "SC-SITE" and f.line)

    argv = '["git", "status"]'
    assert site_lines(f"{argv}, shell=False, executable=None") == []  # explicit safe values
    assert site_lines(f"{argv}, shell=flag") == [2]  # non-constant value
    assert site_lines(f"{argv}, shell=0") == [2]  # falsy but not the False singleton
    assert site_lines(f"{argv}, executable=prog") == [2]
    assert site_lines(f"{argv}, executable=''") == [2]
    assert site_lines(f"{argv}, **opts") == [2]
    # a second call is count-mismatched at the first call and keyword-checked at its own line
    assert site_lines(argv, f"{argv}, shell=True") == [2, 3]
    assert site_lines(argv, f"{argv}, **opts") == [2, 3]
    assert site_lines(argv, f"{argv}, executable='/bin/sh'") == [2, 3]
    # positional-count check: an extra positional is flagged at its own call's line
    assert site_lines(argv, f"{argv}, -1") == [2, 3]
    assert site_lines(f"{argv}, -1, '/bin/sh'") == [2]
    # no positional at all is refused too (twice here: the count check and the missing git head)
    assert site_lines("start_new_session=True") == [2, 2]


def test_layout_refusals(case_dir):
    runner = _runner_module()
    clean = case_dir / "clean"
    (clean / "sub").mkdir(parents=True)
    (clean / "sub" / "check_a.py").write_text("x = 1\n", encoding="utf-8")
    runner._refuse_pkg_init(clean)
    marker = case_dir / "marker"
    (marker / "sub").mkdir(parents=True)
    (marker / "sub" / "__init__.py").write_text("", encoding="utf-8")
    file_link = case_dir / "file-link"
    file_link.mkdir()
    (file_link / "real.py").write_text("x = 1\n", encoding="utf-8")
    (file_link / "alias.py").symlink_to(file_link / "real.py")
    dir_link = case_dir / "dir-link"
    (dir_link / "real").mkdir(parents=True)
    (dir_link / "alias").symlink_to(dir_link / "real", target_is_directory=True)
    for bad, needle in ((marker, "__init__.py"), (file_link, "alias.py"), (dir_link, "alias")):
        with pytest.raises(runner.Refused) as caught:
            runner._refuse_pkg_init(bad)
        assert caught.value.args[0] == "D-LAYOUT" and needle in caught.value.args[1], bad


def _unreadable(path: Path):
    path.mkdir(parents=True)
    path.chmod(0)
    assert not os.access(path, os.R_OK), "INVALID-PRECONDITION: the directory is readable"


def test_unreadable_directory_is_a_refusal_not_a_skip(case_dir, monkeypatch):
    runner = _runner_module()
    bad = case_dir / "layout"
    _unreadable(bad / "locked")
    try:
        with pytest.raises(runner.Refused) as caught:
            runner._refuse_pkg_init(bad)
        assert caught.value.args[0] == "D-LAYOUT"
    finally:
        (bad / "locked").chmod(0o700)
    root = case_dir / "sc"
    (root / _ir_exec.CHECK_REL).mkdir(parents=True)
    _unreadable(root / _ir_exec.CHECK_REL / "locked")
    try:
        anchor = _ir_exec.AnchorTree.from_entries({})
        with pytest.raises(PermissionError):
            _ir_exec.selfcheck(root, anchor, _policy())
        # The first walk guards the directory on its own: disable the SC-PRESENT walk.
        monkeypatch.setitem(_ir_exec._RULES, "SC-PRESENT", False)
        with pytest.raises(PermissionError):
            _ir_exec.selfcheck(root, anchor, _policy())
    finally:
        (root / _ir_exec.CHECK_REL / "locked").chmod(0o700)


def test_selfcheck_names_a_symlink_by_its_repo_relative_path(case_dir):
    root = case_dir / "sc"
    (root / _ir_exec.CHECK_REL).mkdir(parents=True)
    (root / _ir_exec.CHECK_REL / "alias").symlink_to(".")
    anchor = _ir_exec.AnchorTree.from_entries({})
    findings = _ir_exec.selfcheck(root, anchor, _policy())
    named = [f.file for f in findings if f.rule == "SC-PRESENT" and "symlink" in f.text]
    assert named == [f"{_ir_exec.CHECK_REL}/alias"]


def test_symlinked_ancestor_of_the_check_directory_is_refused(case_dir):
    runner = _runner_module()
    repo = case_dir / "repo"
    (repo / "scripts" / "framework").mkdir(parents=True)
    script = repo / "scripts" / "framework" / "run_install_refs.py"
    script.write_text("# stub\n", encoding="utf-8")
    real = case_dir / "elsewhere"
    (real / "framework" / "install_refs").mkdir(parents=True)
    (repo / "tests").symlink_to(real, target_is_directory=True)
    with pytest.raises(runner.Refused) as caught:
        runner._resolve_layout(script)
    assert caught.value.args[0] == "D-LAYOUT" and "symlink" in caught.value.args[1]
    (repo / "tests").unlink()
    (repo / "tests" / "framework" / "install_refs").mkdir(parents=True)
    assert runner._resolve_layout(script)[1].name == "install_refs"


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("x", id="word"),
        pytest.param("-1", id="negative"),
        pytest.param("1.5", id="fraction"),
        pytest.param("", id="empty"),
    ],
)
def test_junit_with_invalid_counts_fails_the_check_not_the_runner(case_dir, bad):
    runner = _runner_module()
    path = case_dir / "junit.xml"
    path.write_text(
        f'<testsuites><testsuite tests="{bad}" failures="0" errors="0" skipped="0">'
        '<testcase classname="a" name="t"/></testsuite></testsuites>',
        encoding="utf-8",
    )
    junit = runner._parse_junit(path)
    assert junit.ok is False
    with pytest.raises(runner.ResultFailure) as caught:
        runner._check_counts(0, junit, 1, ["a.py::t"])
    assert caught.value.args[0] == "junit"


def test_parse_junit_sums_every_suite_and_keeps_each_count_apart(case_dir):
    runner = _runner_module()
    path = case_dir / "junit.xml"
    path.write_text(
        '<testsuites><testsuite tests="5" failures="1" errors="2" skipped="3">'
        '<testcase classname="a" name="t1"/></testsuite>'
        '<testsuite tests="7" failures="10" errors="20" skipped="30">'
        '<testcase classname="a" name="t2"/></testsuite></testsuites>',
        encoding="utf-8",
    )
    junit = runner._parse_junit(path)
    assert (junit.ok, junit.tests, junit.failures, junit.errors, junit.skipped) == (
        True,
        12,
        11,
        22,
        33,
    )


@pytest.mark.parametrize("attr", ["tests", "failures", "errors", "skipped"])
def test_junit_negative_count_in_any_attribute_of_any_suite_is_invalid(case_dir, attr):
    runner = _runner_module()
    counts = {"tests": "1", "failures": "0", "errors": "0", "skipped": "0", attr: "-1"}
    bad = " ".join(f'{k}="{v}"' for k, v in counts.items())
    path = case_dir / "junit.xml"
    path.write_text(
        '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase classname="a" name="t1"/></testsuite>'
        f'<testsuite {bad}><testcase classname="a" name="t2"/></testsuite></testsuites>',
        encoding="utf-8",
    )
    assert runner._parse_junit(path).ok is False


def _layout_repo(case_dir, name):
    repo = case_dir / name
    (repo / "scripts" / "framework").mkdir(parents=True)
    script = repo / "scripts" / "framework" / "run_install_refs.py"
    script.write_text("# stub\n", encoding="utf-8")
    (repo / "tests" / "framework" / "install_refs").mkdir(parents=True)
    return repo, script


def test_resolve_layout_refuses_an_irregular_runner_or_check_directory(case_dir, monkeypatch):
    runner = _runner_module()

    def refusal(script):
        with pytest.raises(runner.Refused) as caught:
            runner._resolve_layout(script)
        assert caught.value.args[0] == "D-LAYOUT"
        return caught.value.args[1]

    repo, script = _layout_repo(case_dir, "linked-runner")
    real = case_dir / "real-runner.py"
    real.write_text("# stub\n", encoding="utf-8")
    script.unlink()
    script.symlink_to(real)
    assert "not a regular file" in refusal(script)

    repo, script = _layout_repo(case_dir, "directory-runner")
    script.unlink()
    script.mkdir()
    assert "not a regular file" in refusal(script)

    repo, script = _layout_repo(case_dir, "missing-check-directory")
    (repo / "tests" / "framework" / "install_refs").rmdir()
    assert "not a regular directory" in refusal(script)

    repo, script = _layout_repo(case_dir, "linked-check-directory")
    (repo / "tests" / "framework" / "install_refs").rmdir()
    elsewhere = case_dir / "elsewhere"
    elsewhere.mkdir()
    (repo / "tests" / "framework" / "install_refs").symlink_to(elsewhere, target_is_directory=True)
    assert "not a regular directory" in refusal(script)

    repo, script = _layout_repo(case_dir, "unreadable")

    def boom(self):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "is_symlink", boom)
    try:
        assert "PermissionError" in refusal(script)
    finally:
        monkeypatch.undo()


def test_launch_one_requires_the_interpreter_dir_to_resolve_into_the_scratch(case_dir):
    scratch = case_dir / "s"
    (scratch / "bin").mkdir(parents=True)
    outside = case_dir / "outside"
    outside.mkdir()
    (scratch / "evil").symlink_to(outside, target_is_directory=True)
    (scratch / "tmp").mkdir()
    (scratch / "markers").mkdir()
    for interp in (
        scratch / "evil" / "python",
        scratch / "bin" / "..",
        scratch / "bin" / "-c",
        f"{scratch}/bin/",
        f"{scratch}/bin/.",
        f"{scratch}-sibling/bin/python",
        scratch / "python",
    ):
        job = _ir_exec.Job(scratch, str(interp), scratch / "tmp", scratch / "markers")
        with pytest.raises(_ir_exec.MutationInvalid):
            _ir_exec._launch_one(job)


# ---------------------------------------------------------------------------
# Mutation and runner-launch tests (all marked `mutation`)
# ---------------------------------------------------------------------------


def _legs_for_runner(row, case_dir):
    runner_src = _ir_exec.mutate(
        _ctx()["runner_src"], row["disables"], row["id"], "runner", _policy()
    ).encode()
    base = {
        "count": row["seed_tests"]["count"],
        "seed_mode": row["seed_tests"]["mode"],
        "floor": row.get("floor", row["seed_tests"]["count"]),
        "interpreter": row["interpreter"],
        "required_extra": row.get("required_extra", []),
        "seed_body": row.get("seed_body"),
        "plants": row.get("plants", []),
        "extra_env": row.get("extra_env", {}),
    }
    helpers = _helpers()
    helpers.update({k: v for k, v in row.get("helpers", {}).items()})
    intact = _ir_exec.build_scratch(
        _scratch_spec(row["id"], case_dir / "intact", helpers=helpers, **base)
    )
    mutant = _ir_exec.build_scratch(
        _scratch_spec(
            row["id"], case_dir / "mutant", helpers=helpers, runner_src=runner_src, **base
        )
    )
    return intact, mutant


def _check_rc(want, result, label):
    if want == "nonzero":
        assert result.rc != 0, f"{label}: rc {result.rc}\n{_text(result)}"
    else:
        assert result.rc == want, f"{label}: rc {result.rc}\n{_text(result)}"


def _mutation_runner(row, case_dir):
    case = row["id"]
    intact_job, mutant_job = _legs_for_runner(row, case_dir)
    intact, mutant = _ir_exec.launch_many([intact_job, mutant_job])
    for result in (intact, mutant):
        _assert_valid(case, result)
    out = _text(intact)
    assert "AssertionError: INVALID-PRECONDITION" not in out, f"INVALID-PRECONDITION {case}\n{out}"
    _check_rc(row["intact"]["rc"], intact, f"{case} intact")
    for needle in row["intact"].get("output", []):
        assert needle in out, f"{case} intact lacks {needle!r}\n{out}"
    for name in row["intact"].get("markers_absent", []):
        assert not (intact_job.markers / f"IR-PLANT-FIRED-{name}").exists(), f"{case}: {name} fired"
    if "seen" in row["intact"]:
        assert (intact_job.markers / row["intact"]["seen"]).exists(), f"{case}: precondition marker"
    digest = hashlib.sha256((intact_job.scratch / _ir_exec.RUNNER_REL).read_bytes()).hexdigest()
    assert digest == hashlib.sha256(_read(_ir_exec.RUNNER_REL)).hexdigest(), "intact runner digest"
    mout = _text(mutant)
    assert f"IR-MUTANT-SENTINEL {case}" in mutant.stderr, f"{case}: sentinel missing\n{mout}"
    if row["mutant"]["rc"] == 0 and mutant.rc != 0:
        pytest.fail(f"INVALID MUTATION {case}: mutant rc {mutant.rc}\n{mout}")
    _check_rc(row["mutant"]["rc"], mutant, f"{case} mutant")
    for needle in row["mutant"].get("output", []):
        assert needle in mout, f"{case} mutant lacks {needle!r}\n{mout}"
    for name in row["mutant"].get("markers_present", []):
        assert (
            mutant_job.markers / f"IR-PLANT-FIRED-{name}"
        ).exists(), f"{case}: {name} never fired\n{mout}"
    _assert_matcher(_ir_exec.RUNNER_REL)


def _resolve_seed(row):
    seeds = row["seed"] if isinstance(row["seed"], list) else [row["seed"]]
    resolved = []
    for seed in seeds:
        if seed == "inline":
            resolved.append({**row["inline"], "id": row["id"]})
        else:
            resolved.append(CASE_BY_ID[seed])
    return resolved


def _seed_entries(rows) -> list:
    entries: list = []
    for row in rows:
        module = _ir_exec.tagged_module(row["disables"][0], _ctx()["core_src"])
        for case in _resolve_seed(row):
            entries.append(
                {
                    "name": f"test_seed_{len(entries) + 1}",
                    "case": case,
                    "rule": row["disables"][0],
                    "expect": row["expect_intact"],
                    "case_id": row["id"],
                    "module": module,
                    "select": row.get("select"),
                }
            )
    return entries


def _detector_spec(label, leg_root, entries, helpers: dict):
    return _scratch_spec(
        label,
        leg_root,
        count=len(entries),
        floor=len(entries),
        seed_text=_ir_exec.detector_seed_source(entries, SKELETON, FIXTURE),
        helpers=helpers,
    )


@functools.lru_cache(maxsize=1)
def _detector_intact_result():
    detectors = [m for m in MUTATIONS if m["kind"] == "detector"]
    entries = _seed_entries(detectors)
    with tempfile.TemporaryDirectory(prefix="ir-case-", dir=os.environ["TMPDIR"]) as name:
        job = _ir_exec.build_scratch(_detector_spec("detectors", Path(name), entries, _helpers()))
        return _ir_exec.launch_many([job])[0]


def _mutation_detector(row, case_dir):
    case = row["id"]
    intact = _detector_intact_result()
    _assert_valid("detectors", intact)
    assert intact.rc == 0, f"intact detector run failed:\n{_text(intact)}"
    module = _ir_exec.tagged_module(row["disables"][0], _ctx()["core_src"])
    helpers = _helpers()
    helpers[module] = _ir_exec.mutate(
        helpers[module].decode("utf-8"), row["disables"], case, "module", _policy()
    ).encode()
    job = _ir_exec.build_scratch(
        _detector_spec(case, case_dir / "mutant", _seed_entries([row]), helpers)
    )
    result = _ir_exec.launch_many([job])[0]
    if result.outcome != "exited" or result.rc == 4:
        pytest.fail(f"INVALID MUTATION {case}: {result.outcome} rc={result.rc}")
    out = _text(result)
    if result.rc == 0:
        pytest.fail(f"INVALID MUTATION {case}: the mutant still passes\n{out}")
    want = _ir_exec.outcome_text(row["expect_mutant"])
    for needle in (f"SEED-{case}", f"got={want}", f"mutant={case}"):
        assert needle in out, f"{case}: mutant output lacks {needle!r}\n{out}"
    _assert_matcher(f"{_ir_exec.CHECK_REL}/{module}")


@pytest.mark.mutation
@pytest.mark.parametrize("row", _param_rows(MUTATIONS))
def test_mutation(row, case_dir):
    if row["kind"] == "runner":
        _mutation_runner(row, case_dir)
    else:
        _mutation_detector(row, case_dir)


def _single(spec_case, case_dir, leg, **overrides):
    job = _ir_exec.build_scratch(_scratch_spec(spec_case, case_dir / leg, **overrides))
    return job


@pytest.mark.mutation
def test_n3_baseline(case_dir):
    plants = [
        {
            "path": "tests/framework/__init__.py",
            "payload": "plugin",
            "name": "n3framework",
            "tracked": True,
        },
        {"path": "tests/__init__.py", "payload": "plugin", "name": "n3tests", "tracked": True},
    ]
    job = _single("n3-baseline", case_dir, "leg", plants=plants)
    result = _ir_exec.launch_many([job])[0]
    _assert_valid("n3-baseline", result)
    out = _text(result)
    assert result.rc != 0 and "SEED-n3-baseline" in out and "REFUSED" not in out, out
    for name in ("n3framework", "n3tests"):
        assert not (job.markers / f"IR-PLANT-FIRED-{name}").exists()


@pytest.mark.mutation
def test_d_self_refuses_unisolated(case_dir):
    jobs = [_single("d-self", case_dir, f"leg{flag}", drop_flag=flag) for flag in ("-I", "-B")]
    for job, result in zip(jobs, _ir_exec.launch_many(jobs)):
        _assert_valid("d-self", result)
        lines = _refused_lines(result)
        assert result.rc == 3 and len(lines) == 1 and "[D-SELF]" in lines[0], _text(result)
        assert "SEED-" not in _text(result)
        assert not list(job.tmp.glob("hos-ir-*")), "no temp root before the refusal"


@pytest.mark.mutation
def test_runner_internal_errors_refuse(case_dir):
    cases = [
        ("D-GIT", {"break_git": True}, ""),
        ("D-POLICY", {"ini_append": "\n[install_refs]\nfloor_inner = 1\n"}, ""),
        ("D-TMP", {"extra_env": {"TMPDIR": "{scratch}/does-not-exist"}}, "cannot stat"),
        ("D-TMP", {"extra_env": {"TMPDIR": ""}}, "TMPDIR must be an absolute path"),
        ("D-TMP", {"extra_env": {"TMPDIR": "tmp"}}, "TMPDIR must be an absolute path"),
    ]
    jobs = [
        _single("internal", case_dir, f"leg{n}", **extra) for n, (_, extra, _) in enumerate(cases)
    ]
    for job, (tag, _, phrase), result in zip(jobs, cases, _ir_exec.launch_many(jobs)):
        _assert_valid("internal", result)
        lines = _refused_lines(result)
        assert result.outcome == "exited" and result.rc == 3, _text(result)
        assert len(lines) == 1 and f"[{tag}]" in lines[0] and phrase in lines[0], _text(result)
        assert "Traceback" not in result.stderr and "SEED-" not in _text(result)
        assert not list(job.scratch.glob("hos-ir-*"))


@pytest.mark.mutation
def test_d_interp_refuses_site_hook(case_dir):
    jobs = []
    for hook in ("sitecustomize", "usercustomize"):
        plants = [
            {
                "path": "{venv_site}/" + hook + ".py",
                "text": 'open("{marker}", "w").write("benign")\n',
                "name": hook,
                "tracked": False,
            }
        ]
        jobs.append(_single("site-hook", case_dir, hook, interpreter="scratch_venv", plants=plants))
    for _job, hook, result in zip(
        jobs, ("sitecustomize", "usercustomize"), _ir_exec.launch_many(jobs)
    ):
        _assert_valid("site-hook", result)
        lines = _refused_lines(result)
        assert result.rc == 3 and len(lines) == 1 and "[D-INTERP]" in lines[0], _text(result)
        assert f"{hook}.py" in lines[0] and "SEED-" not in _text(result)


@pytest.mark.mutation
def test_runner_tmp_base_refusals(case_dir):
    cases = []
    for name, build in (
        ("group", lambda root: _mkdir(root / "g", 0o770)),
        ("child-of-group", lambda root: _mkdir(_mkdir(root / "p", 0o770) / "c", 0o700)),
    ):
        cases.append((name, build))
    jobs = []
    for name, build in cases:
        job = _single("tmp-base", case_dir, name)
        job.extra_env["TMPDIR"] = str(build(job.tmp))
        jobs.append(job)
    acl_job = _single("tmp-base", case_dir, "acl")
    try:
        os.setxattr(acl_job.tmp, "system.posix_acl_access", _acl_blob(5, 65534))
    except OSError as exc:
        pytest.fail(f"the TMPDIR filesystem rejects ACL xattrs ({acl_job.tmp}): {exc!r}")
    acl_job.extra_env["TMPDIR"] = str(acl_job.tmp)
    jobs.append(acl_job)
    for _job, result in zip(jobs, _ir_exec.launch_many(jobs)):
        _assert_valid("tmp-base", result)
        lines = _refused_lines(result)
        assert result.rc == 3 and len(lines) == 1 and "[D-TMP]" in lines[0], _text(result)


def _mkdir(path: Path, mode: int) -> Path:
    path.mkdir()
    path.chmod(mode)
    return path


def _sigterm_seed(markers: Path, kill_wait: int, forked: bool) -> str:
    sent, orphan = markers / "IR-SIGTERM-SENT", markers / "IR-ORPHAN"
    tail = (
        f"open({str(sent)!r}, 'w').write('1')\n"
        f"os.kill(RUNNER, signal.SIGTERM)\n"
        f"time.sleep({kill_wait + 5})\n"
        f"open({str(orphan)!r}, 'w').write('1')\n"
    )
    if not forked:
        body = "RUNNER = os.getppid()\n" + tail
        return "import os, signal, time\n\ndef test_seed_1():\n" + "".join(
            "    " + ln + "\n" for ln in body.splitlines()
        )
    child = "while os.getppid() == PARENT:\n    time.sleep(0.05)\n" + tail + "os._exit(0)\n"
    return (
        "import os, signal, time\n\ndef test_seed_1(capfd):\n"
        "    RUNNER = os.getppid()\n    PARENT = os.getpid()\n"
        "    with capfd.disabled():\n        pid = os.fork()\n        if pid == 0:\n"
        + "".join("            " + ln + "\n" for ln in child.splitlines())
    )


@pytest.mark.mutation
def test_runner_sigterm_kills_pytest_group(case_dir):
    kill_wait = _policy()["kill_wait_s"]
    jobs = []
    for forked in (False, True):
        leg = case_dir / f"leg-{forked}"
        seed = _sigterm_seed(leg / "markers", kill_wait, forked)
        jobs.append(_ir_exec.build_scratch(_scratch_spec("sigterm", leg, seed_text=seed)))
    results = _ir_exec.launch_many(jobs)
    time.sleep(kill_wait + 5)
    for job, result in zip(jobs, results):
        _assert_valid("sigterm", result)
        assert result.rc == 143, _text(result)
        assert "install-refs: INTERRUPTED SIGTERM (exit 143)" in result.stderr, _text(result)
        assert "install-refs: PASS" not in result.stdout and "Traceback" not in result.stderr
        assert (job.markers / "IR-SIGTERM-SENT").exists(), "non-vacuity: SIGTERM was sent"
        assert not (job.markers / "IR-ORPHAN").exists(), "a process of the pytest group survived"


@pytest.mark.mutation
def test_runner_pytest_timeout_exits_4(case_dir):
    seed = "import time\n\n\ndef test_seed_1():\n    time.sleep(120)\n"
    spec = _scratch_spec("timeout", case_dir / "leg", seed_text=seed, scratch_timeout_s=2)
    result = _ir_exec.launch_many([_ir_exec.build_scratch(spec)])[0]
    assert result.outcome == "exited" and result.rc == 4, _text(result)
    assert re.search(r"install-refs: TIMEOUT pytest timeout_s_\w+=2", result.stderr), _text(result)
    assert "install-refs: PASS" not in result.stdout and "Traceback" not in result.stderr
