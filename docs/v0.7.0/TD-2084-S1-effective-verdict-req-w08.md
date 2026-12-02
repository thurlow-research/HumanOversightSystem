# TD-2084-S1: the shared effective second-review verdict, and REQ-W-08 on top of it

**Status:** DRAFT, design-loop iteration 1 of 5. It needs architect review before `coder` starts. §0 lists every point where this TD resolves an ambiguity in the ADR. Q-1 in §0 asks the architect to confirm one of them. It does not block coding if the architect accepts the stated resolution.
**Issue:** #2084, slice S1 of `docs/v0.7.0/ADR-2084-ledger-aware-second-review-verdict.md`, committed at `a8d2fe663`. The ADR binds this TD. Where this TD departs from the ADR's literal text, §0 gives the reason.
**Scope:** S1 only, meaning AD-1 and AD-2 plus the S1 rows of AD-6, AD-7 and AD-8. S2a, S2b, #2073's range rule and #2492's coverage proof are **out of scope** and are not designed here. SPEC-317 is **not edited**, per the ADR's AD-2 decision.
**Risk tier (expected): HIGH.** S1 changes the pass rule of a hard gate (REQ-W-08). The risk-assessor sets the real tier. None of the touched files is on the protected-surface list (`scripts/framework/protected_surfaces.txt`).
**Behaviour change, stated plainly:**
- REQ-W-08 can now pass a report whose header says `request_changes`, but only when every blocking finding is dispositioned (`fixed` / `filed:#N`) in the step's own ledger, or when the report has no blocking finding at all.
- REQ-W-08 can now **fail** a report whose header says `approve`, when the body holds an undispositioned blocking finding, a failed vendor section, or no vendor section.
- Sibling-step reports are no longer judged.
- Nothing else in the pipeline changes. The runner, the header, `aggregate`, `process` and the evaluator keep today's behaviour.

Line numbers are against `main` at `18f4465fb`. The ADR commit does not touch these files.

---

## 0. ADR ambiguities and how this TD resolves them

| # | ADR text | Problem | Resolution in this TD |
|---|---|---|---|
| R-1 | AD-1 rule 1: a header value other than `approve`/`request_changes` "is returned unchanged with `reason=header-<v>`". The output enum is `approve\|request_changes\|error\|skipped\|unparseable\|pending`. | An unknown header such as `reject` cannot be returned unchanged without breaking the closed enum. `reason=header-reject` would also break the closed reason set. | The four known non-recomputable values `error`, `skipped`, `unparseable` and `pending` are returned unchanged, with `reason=header-<v>`. Any **other** value returns `verdict=unparseable`, `reason=header-unknown`, and the raw value goes in `header_verdict`. Both forms fail. Neither is ever recomputed. |
| R-2 | AD-1: `required_vendors=None` means "every vendor section present in the report, with at least one required". Rule 2: "a required vendor's section is missing or SKIPPED: `skipped`". | It is unclear whether a `## codex — SKIPPED` section is "present". If it is, then a worker-mode HIGH run where codex was unavailable (agy ran, `run_second_review.sh:1189-1191` wrote `codex — SKIPPED`) would newly fail REQ-W-08. That would be a tier-to-vendor coverage check, and AD-2 says "#2084 adds no tier-to-vendor-coverage check". | With `None`, `SKIPPED` sections are **not present**. They are ignored, the same way `_aggregate_full` ignores them (`second_review_logic.py:246-247`). At least one non-SKIPPED vendor section is required. Otherwise the result is `skipped` / `no-vendor-section`. With an explicit `required_vendors`, a required vendor's SKIPPED section gives `skipped`. **Q-1 to architect:** confirm. The alternative is stricter but adds a coverage check that AD-2 assigns to #2073 and #2492. |
| R-3 | AD-1 output: `vendors` holds per-vendor `{status, parsed_from: json\|prose}`. | Missing, SKIPPED, empty and duplicate sections are parsed from neither JSON nor prose. A worker reading the output also needs to know why a vendor failed. | Each per-vendor entry is `{status, parsed_from, reason}`, and `parsed_from` is one of `json\|prose\|none`. The ADR's "TD may adjust names" permits this. The top-level key set is exactly the ADR's. |
| R-4 | AD-2: "Malformed ledger lines are skipped, as `load_ledger` already does." | `load_ledger` (`validation_logic.py:423-459`) skips lines that are not JSON. A line that **is** valid JSON but not an object (`[1]`, `null`, `"x"`) raises `AttributeError` at `entry.get` (`:442`). | `load_ledger` is **not changed**. Changing it would alter `compute_verdict`'s behaviour on such ledgers (today an exception becomes `process` → `verdict: error`), and AD-1 requires that behaviour to stay byte-for-byte the same. REQ-W-08 treats **any** exception from loading the ledger as "unreadable" and fails. That is stricter than the ADR's prose and in the fail-closed direction. Test 36b pins it. |
| R-5 | AD-1 rule 2: "Sections are split with `_split_sections` … read with `_fenced_body` and `loads_strict`/`extract_json_objects`." | The rule does not say how a JSON section with **no** `verdict` key is judged. `_aggregate_full` makes it `unparseable` (`:299-304`). `compute_verdict` treats it as a legitimate verdict-less block (`validation_logic.py:524-526`). | Take the stricter of the two. A verdict-less JSON section is `request_changes` if the core finds a new blocking finding, and `unparseable` (`verdict-missing`) otherwise (§2.4 step J5). |
| R-6 | AD-1 rule 3: "A prose `request_changes` section counts as one synthetic blocking finding … A prose section without `request_changes` is `approve`." | Today `compute_verdict` (through `process`) also extracts any review-shaped JSON **embedded** in a prose body, and fails closed on a truncated candidate (`extract_json_objects`, `:257-277`). A prose-only rule would be looser than `process` for a prose `approve` that wraps a JSON critical finding. A prose `unparseable` also needs an outcome. | A prose section also runs the core over `extract_json_objects(body)`, without strict-empty. Any new blocking finding from that makes it `request_changes`. A prose `unparseable` classification gives `unparseable` (§2.4 step P). |
| R-7 | AD-1 rule 1: "If the header verdict is absent …" | The ADR does not say where the header ends. REQ-W-08 today reads the first 10 lines (`pr_readiness.py:520`). `process` takes the first `^verdict: \S+$` anywhere in the file (`validation_logic.py:686`). | The header region is every line before the first line that begins with `## `. The header verdict is the first line in that region whose stripped, lowercased text starts with `verdict:`. A second `verdict:` line in the header region gives `error` / `header-duplicate`. A `verdict:` that appears only inside a section is not a header. |
| R-8 | AD-1 "Shared core": `compute_verdict_from_set(blocks, seen, *, strict_empty)`. | `compute_verdict` returns counts and `silenced` only. `effective_verdict` needs the list of **new** blocking findings, and needs `nonblocking_count`. | `compute_verdict_from_set` returns the six existing keys, in the same order, followed by two new keys: `new_blocking` and `nonblocking_count`. `compute_verdict` deletes those two keys before it returns, so its result is identical in value and key order (§1). |
| R-9 | AD-1 CLI: "exits 0 for any verdict. It exits 2 only on a usage error." | The ADR does not cover an unreadable `--file` or `--ledger`. | Both print a full-schema result with `verdict=error`, with `reason=report-unreadable` or `reason=ledger-unreadable`, and exit 0. Exit code 2 is used only for argparse errors and an invalid `--vendors` value (§3). |
| R-10 | AD-6: "run … `effective` on the reports in the VF-3 table and on #1666's". | This clone's `step1666-20261103T092550.md` has an `approve` header and no findings. It is not the #1666 shape, which was one medium CWE-362 finding filed as `filed:#2083`. That report is not present in the clone. #2014's **latest** report is `step2014-20261201T072725.md` (header `approve`), which is not in the VF-3 table. | The #1666 shape is covered by fixture test 4. The live re-run records the clone's `step1666` report as-is. The REQ-W-08 re-run for #2014 judges `…T072725` (§6). |
| R-11 | AD-2 "Loading": by file path, reusing `_load_oversight_module` from `4fcb3b65a`. | `overseer_second_review.py:41` imports the same module as a package (`from scripts.oversight import second_review_logic`). | Follow the ADR: load by path, relative to `pr_readiness.py`'s `__file__`. S2a decides its own import. Nothing in S1 depends on the two loaders sharing a module object. |

**Change classification: `additive`.** This TD writes the contract for decisions AD-1 and AD-2 already made, which the human's 2026-11-30 ruling already cleared. R-1 to R-11 make the contract stricter or fill a gap. None of them loosens a gate, changes an approval path, or adds a decision the ADR did not make. R-2 is the one resolution that chooses the less strict of two readings, and it keeps today's behaviour, so it goes to the architect as Q-1. Nothing here is `structural`.

---

## 1. `scripts/oversight/validation_logic.py`: extract the set-based core

### 1.1 New public function

```python
def compute_verdict_from_set(
    blocks: list[dict],
    seen: Collection[str],
    *,
    strict_empty: bool = False,
) -> dict
```

- **Body.** Move the body of `compute_verdict` (`:502-609`, everything after `seen = load_ledger(ledger_path)`) into this function **unchanged**, with three additions:
  1. `new_blocking: list[dict] = []` and `nonblocking_count = 0` are initialised next to `silenced`.
  2. Wherever the existing code does `new_blocking_count += 1`, it also appends one entry to `new_blocking`:
     - **Synthetic** (the `if synthetic_blocking:` branch, `:547-551`): `{"fingerprint": None, "severity": "blocking", "summary": "synthetic:<kind>"}`. `<kind>` is:
       - `extraction-error` when `block_verdict == "error"` and `"extraction_error" in block`;
       - `vendor-error` when `block_verdict == "error"` otherwise;
       - `malformed` when `malformed` is true;
       - `basis-less` otherwise.

       At most one entry per block, matching today's single increment. `malformed` takes precedence over `basis-less`, as it does today.
     - **Real** (the new-blocking branch of the item loop, `:579-583`): `{"fingerprint": fingerprint(item), "severity": sev, "summary": _summarize(item)}`. This is the same shape as `silenced` entries. For a degenerate finding, `fingerprint(item)` is still computed: it is a valid string, and it is never in `seen`'s effective domain.
  3. In the item loop, an item that `isinstance(item, dict)` and whose `sev` is **not** in `BLOCKING_SEVERITIES` adds 1 to `nonblocking_count`. Non-dict items add nothing.
- **Return** keys, in this order: `verdict, highest_severity, blocking_count, new_blocking_count, dedup_count, silenced, new_blocking, nonblocking_count`.
- **Invariants**, which tests assert: `len(new_blocking) == new_blocking_count`, and `len(silenced) == dedup_count`.
- `seen` is used only through `in`. Pass any `set` or `frozenset` of fingerprint strings.
- Import `Collection` from `collections.abc`. The module already has `from __future__ import annotations`.

### 1.2 `compute_verdict` becomes a wrapper

```python
def compute_verdict(findings, ledger_path, *, strict_empty=False) -> dict:
    seen = load_ledger(ledger_path)          # first, exactly as today: same exceptions, same order
    result = compute_verdict_from_set(findings, seen, strict_empty=strict_empty)
    del result["new_blocking"]
    del result["nonblocking_count"]
    return result
```

- Keep the docstring. Add one sentence: "Delegates to `compute_verdict_from_set`; the ledger is the only input it adds (#2084)."
- The signature, the returned keys and their order, the values, and the exceptions are unchanged. `_cmd_process` is not touched.
- **Do not change** `load_ledger`, `is_ledger_resolved`, `fingerprint`, `_is_resolving`, `_is_degenerate`, `extract_json_objects` or any constant (R-4).

---

## 2. `scripts/oversight/second_review_logic.py`: `effective_verdict`

### 2.1 Signature and module placement

Add a new section `# R3 — effective (ledger-aware) verdict (#2084)` after `aggregate_verdicts` (`:367-380`), and before the salvage section.

```python
_EV_VERDICTS = ("approve", "request_changes", "error", "skipped", "unparseable", "pending")
_EV_HEADER_PASSTHROUGH = ("error", "skipped", "unparseable", "pending")
_EV_VENDORS = ("agy", "codex")
_EV_PRECEDENCE = ("error", "skipped", "request_changes", "unparseable", "approve")
_EV_HEADER_MAX = 64

def effective_verdict(
    report_text: str,
    resolved: frozenset[str] | set[str],
    *,
    required_vendors: Collection[str] | None = None,
) -> dict

def load_resolved(ledger_path: str) -> frozenset[str]
```

- `load_resolved` returns `frozenset(_load_validation_logic().load_ledger(ledger_path))`. It does no exception handling: a missing file gives the empty set (through `load_ledger`), and every other failure **raises**. This is the single ledger-to-set entry point. The `effective` CLI and REQ-W-08 both use it. It does file I/O, so it is deliberately outside `effective_verdict`.
- `effective_verdict` is **pure**: no file, process, environment or network access. It loads `validation_logic` through the existing `_load_validation_logic()` (`:177-190`). That is a module import, and a failure there falls under the never-raises rule (§2.6).
- Do not modify `_aggregate_full`, `aggregate_verdicts`, `_all_blocking_ledgered` or `_cmd_aggregate`. AD-1 "What stays unchanged" requires this.

### 2.2 Output schema

The function always returns a dict with **exactly** these 7 keys:

| Key | Type | Values |
|---|---|---|
| `verdict` | str | one of `_EV_VERDICTS` |
| `header_verdict` | str \| None | The header value, stripped and lowercased, truncated to `_EV_HEADER_MAX` characters. `None` if absent. |
| `reason` | str | A closed token (§2.5) |
| `vendors` | dict[str, dict] | Keys are in `_EV_VENDORS`. Each value is exactly `{"status": <approve\|request_changes\|error\|skipped\|unparseable>, "parsed_from": <json\|prose\|none>, "reason": <vendor token, §2.5>}`. |
| `new_blocking` | list[dict] | Each entry is exactly `{"vendor", "fingerprint", "fp8", "severity", "summary"}`. |
| `dispositioned` | list[dict] | The same 5-key shape. |
| `nonblocking_count` | int | ≥ 0 |

**Entry fields:**
- `fingerprint`: the `validation_logic.fingerprint` string for a real finding, or `None` for a synthetic one.
- `fp8`: `hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:8]` for a real finding, or `None` for a synthetic one. This is the same definition as TD-2357-S1a C2.
- `severity`: the lowercased severity of a real finding, or `"blocking"` for a synthetic one.
- `summary`: `validation_logic._summarize(item)` for a real finding, or `"synthetic:<kind>"` for a synthetic one, where `<kind>` is one of `extraction-error | vendor-error | malformed | basis-less | prose-request-changes`.

**Order:** entries follow report order of vendor sections. Within a section, the core's order comes first, and the prose synthetic entry, if any, comes last.

**Failure results.** Every early failure builds its result with a private helper, `_ev_result(verdict, header_verdict, reason)`. The helper returns the 7 keys, with `vendors={}`, both lists empty, and `nonblocking_count=0`.

### 2.3 Algorithm: input checks and the header (rule 1)

The whole body below runs inside `try: … except Exception as exc:` (§2.6).

1. **Input checks.** Each failure returns `_ev_result("error", None, <reason>)`:
   - `resolved` must be a `set` or `frozenset`, and every element must be a `str`. Otherwise the reason is `resolved-invalid`.
   - `required_vendors`, if it is not `None`, must not be a `str`, and `frozenset(required_vendors)` must be non-empty and a subset of `_EV_VENDORS`. Otherwise the reason is `required-vendors-invalid`.
2. **Header region.** This is the lines of `report_text.splitlines()` before the first line for which `line.startswith("## ")` is true.
3. **Header verdict.** Read the lines in the region whose `line.strip().lower()` starts with `"verdict:"`:
   - With **none**: return `_ev_result("unparseable", None, "header-missing")`.
   - With **two or more**: return `_ev_result("error", <first value>, "header-duplicate")`.
   - With exactly one, the value is `line.strip().split(":", 1)[1].strip().lower()`, truncated to `_EV_HEADER_MAX`. An empty value counts as `header-missing`.
4. **Floor.**
   - If the value is in `_EV_HEADER_PASSTHROUGH`, return `_ev_result(value, value, f"header-{value}")`.
   - If the value is not `approve` or `request_changes`, return `_ev_result("unparseable", value, "header-unknown")`.
   - Only `approve` and `request_changes` continue to §2.4.

### 2.4 Algorithm: vendor sections (rules 2 and 3)

5. **Split.** Use `sections = _split_sections(report_text)` (`:137-174`). For each section, `head` is its first line (`""` if it has none) and `hl = head.lower()`.
   - The vendor is `agy` if `hl.startswith("agy")`, `codex` if `hl.startswith("codex")`, and otherwise the section is ignored. This is the heading rule of `_aggregate_full` (`:238-245`), replicated in a private helper `_ev_section_vendor(head) -> tuple[str | None, bool]`, where the bool is `"skipped" in hl`.
   - Do **not** refactor `_aggregate_full` to use the helper. Test 14 pins that the two agree.
6. **Duplicates.** Count every vendor section, **including** SKIPPED ones, per vendor. A vendor with 2 or more sections gets `vendors[v] = {status: "error", parsed_from: "none", reason: "review-inconsistent"}`, and none of its sections is judged.
7. **SKIPPED.** A vendor whose single section is SKIPPED:
   - If `required_vendors` is not `None` and `v` is in it: `{status: "skipped", parsed_from: "none", reason: "vendor-skipped"}`.
   - Otherwise: omitted from `vendors` and from judgement (R-2).
8. **Missing required vendors.** For each `v` in `sorted(required_vendors or ())` with no section at all: `{status: "skipped", parsed_from: "none", reason: "vendor-missing"}`. These entries are added after the report-order entries.
9. **Judging one non-SKIPPED section** of vendor `v`. `vl` is `_load_validation_logic()`, and `C(...)` is short for `vl.compute_verdict_from_set(...)`.
   - **B1.** `body = _fenced_body(sec[len(head):])` (`:128-134`). If `body` is empty, the result is error / `empty-body` / `none`.
   - **B2.** `data = vl.loads_strict(body)`:
     - `vl.DuplicateKeyError` gives error / `duplicate-keys` / `json`.
     - `RecursionError` gives error / `json-recursion` / `json`.
     - Any **other** `Exception` sends the section to the **prose path P**.
   - **JSON path**, with `parsed_from = "json"`:
     - **J1.** If `data` is not a `dict`: error / `json-not-object`.
     - **J2.** `norm = str(data.get("verdict")).strip().lower()` if `data.get("verdict") is not None`, else `""`. This is the same normalisation as `:278-279`. If `norm == "error"` or `data.get("error")` is truthy: error / `vendor-error`.
     - **J3.** `core = C(vl.extract_json_objects(body), resolved, strict_empty=True)`.
     - **J4.** If `core["verdict"] == "error"`, which happens only when zero review-shaped blocks were extracted: error / `strict-empty`.
     - **J4a.** If `data.get("verdict")` is present and is not a string, or its `norm` is not `approve` or `request_changes` (`unparseable`, `skipped`, `pending`, `reject`, `1`, `true`, a list, a dict, ...): unparseable / `verdict-unknown`. Only approve and request_changes are accepted (AD-5).
     - **J5.** If `core["verdict"] == "request_changes"`: request_changes / `new-blocking`. Otherwise, if `norm == ""`: unparseable / `verdict-missing` (R-5). Otherwise: approve / `ok`.

       Two cases worth naming. A JSON `verdict` of `request_changes` with only low and medium findings is **approve** here: this is the #2084 / #1666 case. A JSON `verdict` of `approve` that carries a critical finding is **request_changes**.
   - **Prose path P**, with `parsed_from = "prose"`:
     - **P1.** `pv, _ = _classify_prose_full(body)` (`:87-112`).
     - **P2.** `core = C(vl.extract_json_objects(body), resolved, strict_empty=False)`.
     - **P3.** The section's `new_blocking` is `core["new_blocking"]`, plus one synthetic `prose-request-changes` entry if `pv == "request_changes"`. That synthetic entry is never dispositioned.
     - **P4.** The status:
       - `pv == "request_changes"` gives request_changes / `prose-request-changes`;
       - otherwise, a non-empty `core["new_blocking"]` gives request_changes / `new-blocking`;
       - otherwise, `pv == "approve"` gives approve / `ok`;
       - anything else gives unparseable / `prose-unparseable` (fail closed).
   - **Accumulate.** In both paths, for every judged section, append the core's `new_blocking` entries and `silenced` entries (mapped to the 5-key shape with `vendor=v` and `fp8`) to `new_blocking` and `dispositioned`, and add the core's `nonblocking_count`.
   - **Disposition semantics.** These come entirely from the core:
     - a blocking finding is dispositioned only if it is not degenerate and its fingerprint is in `resolved`;
     - synthetic entries are never dispositioned;
     - degenerate findings are never dispositioned.

### 2.5 Algorithm: aggregation (rule 4), and the closed reason tokens

10. If `vendors` is empty, return `_ev_result("skipped", header, "no-vendor-section")`. This covers a report with no vendor section, or only non-required SKIPPED sections.
11. The verdict is the first element of `_EV_PRECEDENCE` that appears among `vendors[*].status`. Because the precedence is exhaustive, `approve` is reached only when every vendor's status is `approve`. In that case `new_blocking` is empty by construction: any new blocking entry makes its vendor `request_changes`.
12. The top-level reason:
    - If the verdict is `approve`: `ok` when the header is `approve`, and `recomputed-approve` when the header is `request_changes`. The latter is the only upgrade the function performs (AD-1 rule 4).
    - Otherwise: `f"{vendors[v]['reason']}:{v}"` for the **first** `v`, in `vendors` insertion order, whose status equals the verdict.
13. Return the 7-key dict.

**Closed reason tokens.** Tests assert that every result matches this set.
- Top-level: `ok`, `recomputed-approve`, `header-missing`, `header-duplicate`, `header-error`, `header-skipped`, `header-unparseable`, `header-pending`, `header-unknown`, `no-vendor-section`, `resolved-invalid`, `required-vendors-invalid`, `recompute-failed:<ExcClass>`, and `<vendor-token>:<agy|codex>`. The CLI only adds `report-unreadable` and `ledger-unreadable`.
- Vendor tokens:
  - with status `skipped`: `vendor-missing`, `vendor-skipped`;
  - with status `error`: `review-inconsistent`, `empty-body`, `duplicate-keys`, `json-recursion`, `json-not-object`, `vendor-error`, `strict-empty`;
  - with status `request_changes`: `new-blocking`, `prose-request-changes`;
  - with status `unparseable`: `verdict-missing`, `verdict-unknown`, `prose-unparseable`;
  - with status `approve`: `ok`.

### 2.6 Never raises (rule 5)

`except Exception as exc:` returns `_ev_result("error", <header_verdict parsed so far, else None>, f"recompute-failed:{type(exc).__name__}")`. `BaseException` subclasses that are not `Exception` (`KeyboardInterrupt`, `SystemExit`) propagate.

### 2.7 Docstring (AD-2: "the rule is documented … in the function's docstring")

The docstring states:
- rules 1 to 5 in short form;
- that `resolved` is the caller's disposition set (the worker uses its step ledger, and the authority uses `frozenset()` in S2a);
- "callers may be stricter, never looser";
- that the function does no I/O.

Also extend the module docstring (`:1-31`) with a third numbered item, `3. EFFECTIVE VERDICT (#2084)`, and add `effective_verdict` to the PURITY sentence.

---

## 3. The `effective` CLI subcommand

Register it in `main()` (`:1283-1349`) after `aggregate`:

```
second_review_logic.py effective --file <report> --ledger <path|-> [--vendors agy,codex]
```

- `--file` is required.
- `--ledger` is required. The value `-` means `frozenset()`.
- `--vendors` defaults to `""`, which means `required_vendors=None`.

`_cmd_effective(args)` behaves as follows:

1. **`--vendors`.** If it is non-empty, split it on `,`, strip each element, and require every element to be non-empty and in `_EV_VENDORS`. Otherwise print `second_review_logic effective: --vendors must be a comma-separated subset of agy,codex` to stderr and **return 2**.
2. **Read `--file`** as UTF-8. On any `Exception`, print `json.dumps(_ev_result("error", None, "report-unreadable"))` and return 0.
3. **Load the ledger.** If `--ledger` is `-`, `resolved = frozenset()`. Otherwise `resolved = load_resolved(args.ledger)`. On any `Exception`:
   - print `json.dumps(_ev_result("error", None, "ledger-unreadable"))`;
   - print one stderr line, `second_review_logic effective: ledger unreadable (<ExcClass>)`;
   - return 0.

   A missing ledger file is the empty set, not an error.
4. **Compute.** Print `json.dumps(effective_verdict(text, resolved, required_vendors=…))` as **one line**, using the default `ensure_ascii=True` so that reviewer text cannot inject raw control characters. Return 0.

**Exit codes:** 0 for every computed or failure verdict, and 2 for an argparse error (argparse's own exit) or an invalid `--vendors` value. There are no other exit codes.

---

## 4. REQ-W-08: `scripts/automation/lib/pr_readiness.py`

### 4.1 Loading (AD-2 "Loading"; reused from `4fcb3b65a`)

Add this next to `_SUSPENSION_MANAGER_PATH` (`:128-132`):

```python
_OVERSIGHT_DIR = Path(__file__).resolve().parents[2] / "oversight"
```

and the helper `_load_oversight_module(filename: str)`, copied from `git show 4fcb3b65a -- scripts/automation/lib/pr_readiness.py`:
- the module name is `f"_pr_readiness_{Path(filename).stem}"`;
- it is cached in `sys.modules`;
- it raises `ImportError` when `spec_from_file_location` gives `None`.

Notes:
- `importlib.util` is already imported (`:59`).
- The path is **never** derived from `repo_root`, because tests point `repo_root` at `tmp_path`.
- Do not refactor `_load_suspension_manager`. It is out of scope.

### 4.2 Report selection (the glob fix, from `1d5bbda84`)

- Replace `_second_review_glob(step)` (`:118-119`). Its only caller is `:515`. The replacement is `_second_review_pattern(step) -> str`, which returns `f".claudetmp/second-review/step{step}-<YYYYMMDDTHHMMSS>[Z].md"`. It is used only in messages.
- Selection:
  ```python
  review_dir = repo_root / ".claudetmp" / "second-review"
  name_re = re.compile(rf"step{re.escape(str(step))}-\d{{8}}T\d{{6}}Z?\.md")
  matches = sorted(p for p in review_dir.iterdir() if name_re.fullmatch(p.name)) if review_dir.is_dir() else []
  latest = matches[-1]   # when non-empty
  ```
- Use `iterdir` plus `fullmatch`, not `glob`, so that a step id with glob metacharacters cannot widen the match.
- `review_dir.is_dir()` and `review_dir.iterdir()` can raise `OSError` (for example `PermissionError`). Wrap the selection in `try/except OSError`. On an exception, return FAIL `second-review directory unreadable ({ExcClass}) — failing closed`, in the §4.3 table between steps 1 and 2. `assess_pr_readiness` must never raise from REQ-W-08. Add test 42b: with the directory's listing made to raise through monkeypatch, the result is FAIL and `assess_pr_readiness` does not raise.
- With this rule, step `1657` no longer matches `step1657-r4-…` or `step1657-r6-…`. Step `1540-S1` matches `step1540-S1-20260926T054931.md`, and step `1540` does not.
- The latest report is still the one judged. There is **no** `reviewed_range` selection and **no** "every later artifact" rule. Those belong to #2073 (AD-2).

### 4.3 `_check_second_review(repo_root, step, risk_tier)` (signature unchanged, call site `:835` unchanged)

The function runs these steps in order. The first one that returns ends the check.

| # | Condition | CheckResult |
|---|---|---|
| 1 | `not _tier_gte(risk_tier, "MEDIUM")` | PASS, `tier {risk_tier} below MEDIUM — not required` (unchanged) |
| 2 | `matches` is empty | FAIL, `no second-review file matching {_second_review_pattern(step)}` |
| 3 | `latest.read_text(encoding="utf-8")` raises `OSError` or `UnicodeDecodeError` | FAIL, `{latest.name} unreadable ({ExcClass}) — failing closed` |
| 4 | `srl = _load_oversight_module("second_review_logic.py")` raises any `Exception` | FAIL, `cannot load second_review_logic ({ExcClass}) — failing closed` |
| 5 | `resolved = srl.load_resolved(str(review_dir / f"step{step}-ledger.jsonl"))` raises any `Exception` (R-4) | FAIL, `{latest.name}: ledger step{step}-ledger.jsonl unreadable ({ExcClass}) — failing closed` |
| 6 | `res = srl.effective_verdict(text, resolved)` raises, or `res` is not a dict, or `res.get("verdict")` is not a str | FAIL, `{latest.name}: effective_verdict returned no verdict ({ExcClass or "malformed"}) — failing closed` |
| 7 | `res["verdict"] not in _SECOND_REVIEW_PASSING` (still `frozenset({"approve"})`, the #1197 allowlist, `:502`) | FAIL (format below) |
| 8 | otherwise | PASS (format below) |

Notes on the table:
- Step 3 reads the file locally instead of calling `_read_text`, because `_read_text` (`:197-201`) lets a `UnicodeDecodeError` escape and would crash `assess_pr_readiness`.
- The ledger in step 5 is exactly the step's own ledger, never derived from the artifact name. `load_ledger` already treats a missing ledger as the empty set.
- `required_vendors` is **`None`** in step 6, per AD-2 "Vendors". Which vendors the tier needs is still recorded by the runner's header, and a `skipped`/`error` header fails at rule 1. Vendor coverage is #2073's and #2492's job. The named residual is that a single-vendor delta report is judged on its own.

**Detail formats.** Values come from `res`. `hv` is rendered with `!r`, which escapes control characters.

- **FAIL:** `{name} header={hv!r} effective={verdict} reason={reason} new_blocking=[{items}] — not an approving verdict`
- **PASS:** `{name} header={hv!r} effective=approve reason={reason} dispositioned={len(dispositioned)} nonblocking={nonblocking_count} resolved={len(resolved)}`

`{items}` is a comma-separated list:
- a real entry renders as `{vendor}:{fp8}:{severity}`, for example `agy:c466036d:high`;
- a synthetic entry renders as `{vendor}:{summary}`, for example `agy:synthetic:prose-request-changes`.

At most 10 items are shown, followed by `, +{k} more` when there are more. An empty list renders as `[]`. The summary text of a real finding is **never** put in the detail: it is reviewer-controlled (CWE-117), and the session-state file is a log.

Also add one bullet to the module docstring list (`:11-40`): "REQ-W-08 judges the step's latest own report (`step{N}-<ts>.md`, fullmatch) through `second_review_logic.effective_verdict` against exactly `step{N}-ledger.jsonl` (#2084, ADR-2084 AD-2); it no longer reads the header alone."

---

## 5. Tests

These are the existing files. New tests are appended. **Existing test functions are not edited**, with one stated exception (test 28). There are 44 numbered tests. A parametrized test counts once.

### 5.1 `tests/oversight/test_validation_logic.py`

1. **`compute_verdict` is byte-identical (ADR test 11).** Build a corpus of `(blocks, ledger_lines, strict_empty)` cases:
   - an empty list, with strict_empty both true and false;
   - an error block;
   - an extraction_error block;
   - malformed `findings: null`;
   - a malformed `verdict`;
   - a basis-less `request_changes`;
   - critical, high and blocking findings, ledgered and not;
   - a degenerate class-less finding with a ledger line attempting to silence it;
   - medium and low only;
   - a non-dict item;
   - `noise`/`residual` ledger lines.

   For each case, assert two things. First, `json.dumps(compute_verdict(blocks, ledger))` equals `json.dumps({k: v for k, v in compute_verdict_from_set(blocks, load_ledger(ledger), strict_empty=…).items() if k not in ("new_blocking", "nonblocking_count")})`. Second, `list(compute_verdict(...).keys())` equals `["verdict", "highest_severity", "blocking_count", "new_blocking_count", "dedup_count", "silenced"]`.
2. **Core invariants.** Over the same corpus, assert `len(new_blocking) == new_blocking_count` and `len(silenced) == dedup_count`. Also assert that:
   - every synthetic entry has `fingerprint is None` and `severity == "blocking"`;
   - its summary is one of `synthetic:{extraction-error,vendor-error,malformed,basis-less}`;
   - `nonblocking_count` equals the number of dict items with a non-blocking severity.
3. **No collateral edits.** `git diff origin/main -- tests/oversight/test_validation_logic_request_changes_basis.py tests/oversight/test_validation_logic_extraction_2062.py tests/oversight/test_ledger_class_linkage.py tests/oversight/test_second_review_codex_prompt.py` is empty, and every pre-existing test in `test_validation_logic.py` passes unmodified. The reviewer checks this. It is not a pytest function.

### 5.2 `tests/oversight/test_second_review_logic.py`

Reuse `_HEADER` / `_section` with the header set to the case's verdict. Load the module the same way the file already does.

4. **#1666 / VF-3 row (ADR test 4).** The header is `request_changes`. agy has JSON verdict `request_changes` with one `medium` finding (`cwe: "CWE-362"`). codex has JSON approve with `findings: []`. `resolved=frozenset()`. Expect `approve`, `recomputed-approve`, `new_blocking == []`, `nonblocking_count == 1`. Also run a parametrized copy where agy has `low` plus `medium` findings (the `step2014-…T071101` shape).
5. **Ledgered `filed:#N` (ADR test 1).** agy has `request_changes` with one `high` finding (`file: a.py`, `category: logic-error`). `resolved` holds that finding's ledger fingerprint, built through `load_resolved` from a tmp ledger line with disposition `filed:#7`. Expect `approve`, `recomputed-approve`, and `dispositioned == [{"vendor": "agy", "fingerprint": <fp>, "fp8": sha256(fp)[:8], "severity": "high", "summary": …}]`.
6. **Ledgered `fixed` vs the empty set (ADR test 2).** The same report as test 5, with a `fixed` ledger line, gives `approve`. With `frozenset()` it gives `request_changes` / `new-blocking:agy`.
7. **New plus ledgered (ADR test 3).** Two high findings, one ledgered. Expect `request_changes`, and only the unledgered finding in `new_blocking`, with the ledgered one in `dispositioned`.
8. **Approve header, no false upgrade (ADR test 9).**
   - The header is `approve`, and agy has JSON `approve` carrying a `critical` finding. Expect `request_changes`.
   - The header is `approve`, and agy has JSON `request_changes` with a new high finding. Expect `request_changes`.
9. **Prose `request_changes` with a full ledger (ADR test 5).** The agy body is the prose `"## Critical Issues\nMUST FIX: …"`. `resolved` holds every fingerprint. Expect `request_changes` / `prose-request-changes:agy`, `parsed_from == "prose"`, and a `synthetic:prose-request-changes` entry.
10. **Other prose outcomes.**
    - Prose `"LGTM, no issues"` gives `approve`, with `parsed_from == "prose"`.
    - Prose with no keywords gives `unparseable` / `prose-unparseable:agy`.
    - Prose `"looks good"` followed by an embedded `{"verdict":"approve","findings":[{"severity":"critical",…}]}` gives `request_changes` / `new-blocking:agy`.
11. **Header floor (ADR test 6), parametrized.**
    - For `error`, `skipped`, `unparseable` and `pending`, each with a body holding a clean agy approve section: `verdict == v` and `reason == f"header-{v}"`.
    - A missing header gives `unparseable` / `header-missing`.
    - `verdict: approve` appearing only inside a section, after the first `## `, gives `header-missing`.
    - An empty value gives `header-missing`.
    - Unknown values `reject`, `changes_requested` and `approved` give `unparseable` / `header-unknown`, with `header_verdict` equal to the raw value.
    - Two `verdict:` lines in the header give `error` / `header-duplicate`.
    - `Verdict: APPROVE` is recomputed: case is folded.
12. **Section failures (ADR test 7), parametrized.** Each case gives the stated verdict and reason:

    | Case | Verdict / reason |
    |---|---|
    | `required_vendors={"agy","codex"}` with only agy | `skipped` / `vendor-missing:codex` |
    | the same, with `## codex — SKIPPED` | `skipped` / `vendor-skipped:codex` |
    | two `## agy` sections | `error` / `review-inconsistent:agy` |
    | `## agy — SKIPPED` plus a populated agy section | `error` / `review-inconsistent:agy` |
    | an empty fence | `error` / `empty-body:agy` |
    | `{"verdict":"approve","verdict":"approve"}` | `error` / `duplicate-keys:agy` |
    | 100k nested `[` | `error` / `json-recursion:agy` |
    | `[1,2]` | `error` / `json-not-object:agy` |
    | `{"verdict":"error","findings":[]}` | `error` / `vendor-error:agy` |
    | `{"error":"timeout"}` | `error` / `vendor-error:agy` |
    | `{"foo":1}` | `error` / `strict-empty:agy` |
    | `{"verdict":"request_changes","findings":null}` | `request_changes`, with entry `synthetic:malformed` |
    | `{"verdict":"request_changes","findings":[]}` | `request_changes`, with entry `synthetic:basis-less` |
    | `{"verdict":"reject","findings":[]}` | `request_changes`, with entry `synthetic:malformed` |
    | `{"findings":[{"severity":"medium",…}]}`, verdict-less | `unparseable` / `verdict-missing:agy` |
    | no vendor sections | `skipped` / `no-vendor-section` |
    | only SKIPPED sections, `required_vendors=None` | `skipped` / `no-vendor-section` |
13. **SKIPPED is not present under `None` (R-2).** agy has a clean approve and there is `## codex — SKIPPED`, with `required_vendors=None`. Expect `approve`, and `"codex" not in vendors`.
14. **Heading parity.** For these headings:
    - `agy — Correctness + Spec Adherence`
    - `codex — Adversarial Security Probe (reserve)`
    - `codex — Correctness + Security (fallback: agy unavailable)`
    - `agy — SKIPPED`
    - `codex — SKIPPED`
    - `[ADVISORY] Prompt consumption unverified (#1718)`
    - `Verdict`

    assert that `_ev_section_vendor` returns the same (vendor, skipped) classification that `_aggregate_full`'s rule implies. Check this by also asserting `aggregate_verdicts` on a one-section report: an advisory-only report gives `error` (an empty reviewer list), and an agy approve gives `approve`.
15. **Degenerate finding (ADR test 8).** A high finding with `file` and no `category`, `type` or canonical `cwe` (for example `cwe: "CWE-XXX"`). `resolved` contains `json.dumps([["a.py"], ""], sort_keys=True)`. Expect `request_changes`, the finding in `new_blocking`, and `dispositioned == []`.
16. **Precedence.**
    - agy `error` plus codex `request_changes` gives `error`.
    - agy `unparseable` (verdict-less) plus codex `request_changes` gives `request_changes`.
    - agy `approve` plus codex `unparseable` gives `unparseable`.
    - `required_vendors={"agy","codex"}` with agy `request_changes` and codex missing gives `skipped`.
17. **Fault injection (ADR test 10).**
    - `monkeypatch.setattr(second_review_logic, "_split_sections", <raises RuntimeError>)` gives `error` / `recompute-failed:RuntimeError`, and `effective_verdict` does not raise.
    - Making `_load_validation_logic` raise `ImportError` gives `recompute-failed:ImportError`.
18. **Input validation.**
    - `resolved=None` and `resolved={1}` give `error` / `resolved-invalid`.
    - `required_vendors="agy"`, `set()` and `{"gemini"}` give `error` / `required-vendors-invalid`.
19. **Schema.** For every result produced in tests 4-18, the key set is exactly the 7 keys, and `verdict` is in `_EV_VERDICTS`. `reason` fullmatches the closed-token regex (§2.5), and every `vendors` value has exactly `{status, parsed_from, reason}`. Every `new_blocking` and `dispositioned` entry has exactly the 5 keys, and `fp8` is `None` or matches `^[0-9a-f]{8}$`. Implement this as a helper `_assert_schema(res)` that tests 4-18 call.
20. **Purity.** After one warm-up call, monkeypatch `builtins.open`, `subprocess.run`, `subprocess.Popen` and `os.environ.__getitem__` to raise. A full approve case and a full request_changes case still return the expected verdicts.
21. **`aggregate_verdicts` unchanged.** All pre-existing tests in this file pass unmodified, and `git diff origin/main` shows only appended tests. The reviewer checks this. It is not a pytest function.
22. **CLI approve.** `main(["effective", "--file", p, "--ledger", "-"])` returns 0. Captured stdout is exactly one line, and that line `json.loads` to the 7-key schema with `verdict == "approve"`.
23. **CLI ledger honoured.** On the test-5 report, `--ledger <tmp ledger with filed:#7>` gives `approve`, and `--ledger -` gives `request_changes`. Both exit 0.
24. **CLI missing and unreadable ledger.**
    - `--ledger <nonexistent path>` is the empty set, with exit 0.
    - `--ledger <a directory>` gives `verdict == "error"` and `reason == "ledger-unreadable"`, exit 0, and a stderr line containing `IsADirectoryError`.
25. **CLI unreadable report.** `--file <nonexistent>` and `--file <a file of invalid UTF-8>` give `error` / `report-unreadable`, with exit 0.
26. **CLI usage errors.**
    - A missing `--ledger` raises `SystemExit` with code 2.
    - `--vendors agy,gemini` and `--vendors ,` return 2, with nothing on stdout.
    - `--vendors agy,codex` passes `required_vendors={"agy","codex"}`: on a report with agy only, the result is `vendor-missing:codex`.
27. **`load_resolved`.**
    - A missing path gives `frozenset()`.
    - A directory raises `IsADirectoryError`.
    - A ledger holding a `noise` line, a `filed:#3` line and a class-less `fixed` line gives a frozenset of exactly the `filed:#3` fingerprint.
    - A ledger with a `[1]` line raises `AttributeError`, which pins R-4.

### 5.3 `tests/automation/test_pr_readiness.py`

Add a fixture helper `_sr_report(d, name, header, sections)` that writes a report in the real format (header lines plus fenced sections), and `_ledger(d, step, lines)`.

28. **Approve header with a body (exception: this existing test's fixture is edited).** `test_second_review_approve_verdict_passes` (`:365-370`) writes a header-only `verdict: approve` file. Under AD-1 that now fails (`no-vendor-section`). Change its fixture to include one agy JSON approve section. The test name and the PASS assertion are kept. Add a **new** test asserting that the header-only approve file FAILs, with the detail containing `effective=skipped reason=no-vendor-section`.
29. **Existing tests unchanged.** These pass untouched:
    - below MEDIUM is exempt (ADR test 14) (`:347`);
    - a missing file fails (`:352`);
    - an error header fails (`:357`);
    - the rejection parametrization fails (`:373-384`). Header-only `request_changes` now fails with `no-vendor-section` instead of the header text, and it still FAILs.
30. **Ledgered blocking passes.** The header is `request_changes`, and agy has a high finding. `step1-ledger.jsonl` has the matching `filed:#9` line. Expect PASS, with the detail containing `header='request_changes' effective=approve reason=recomputed-approve dispositioned=1`.
31. **Medium-only passes (#1666).** The header is `request_changes`, and agy has `request_changes` with a medium finding only. There is no ledger. Expect PASS.
32. **New blocking fails (ADR test 15).** The header is `request_changes`, and agy has a high finding that is not ledgered. Expect FAIL, with the detail containing `header='request_changes'`, `effective=request_changes`, `reason=new-blocking:agy`, and `agy:<fp8>:high`. `<fp8>` is computed in the test.
33. **Approve header with a new blocking finding fails.** The header is `approve`, and the body has a critical finding. Expect FAIL with `effective=request_changes`.
34. **Sibling ledger ignored (ADR test 12).** Check step `1`. The blocking finding is ledgered only in `step10-ledger.jsonl` and in `step1-r4-ledger.jsonl`. Expect FAIL.
35. **Sibling report ignored (ADR test 12).**
    - Check step `1657`. `step1657-20260924T074756.md` is a clean approve. `step1657-r6-20260923T224340.md` has an `error` header and would sort last under the old glob. There is also a `step1657-notes.md`. Expect PASS, with the detail naming `step1657-20260924T074756.md`.
    - When only `step1657-r4-…` exists, expect FAIL with `no second-review file matching`.
36. **Ledger edge cases (ADR test 13).**
    - **a.** No ledger file, and a clean approve: PASS. No ledger file, and an unledgered high finding: FAIL.
    - **b.** `step1-ledger.jsonl` is a directory: FAIL, with the detail containing `ledger step1-ledger.jsonl unreadable (IsADirectoryError)`. A ledger containing the line `[1]`: FAIL with `(AttributeError)` (R-4).
37. **Loading is relative to the module (ADR test 16).**
    - `pr_readiness._OVERSIGHT_DIR == Path(pr_readiness.__file__).resolve().parents[2] / "oversight"`.
    - A clean approve fixture under a `tmp_path` repo_root that has **no** `scripts/` directory still PASSes.
38. **Loader failure fails closed.** Monkeypatch `_OVERSIGHT_DIR` to an empty `tmp_path`, and pop the cached `sys.modules["_pr_readiness_second_review_logic"]` (restore it in teardown). Expect FAIL with `cannot load second_review_logic`.
39. **The latest own report is judged.** `step1-20260802T060000Z.md` is a clean approve. `step1-20260802T070000Z.md` is `request_changes` with a new high finding. Expect FAIL, with the detail naming the later file.
40. **Hyphenated step id.** Step `1644-T3.0a` with `step1644-T3.0a-20261001T000000.md` (clean approve) PASSes. Step `1644` with only that file FAILs with `no second-review file`.
41. **Detail sanitisation.** A header of `verdict: appr\x1bove` gives FAIL. The detail contains `'appr\\x1bove'` and no raw `\x1b`. A real finding whose `finding` text contains `\n` and ANSI does not appear in the detail.
42. **Unreadable report.** A report that is invalid UTF-8 gives FAIL with `unreadable (UnicodeDecodeError)`, and `assess_pr_readiness` does not raise.
43. **Defence in depth on the result.** Monkeypatch the loaded module's `effective_verdict` to return `{}` and then to raise `RuntimeError`. Both give FAIL with `effective_verdict returned no verdict`.
44. **Wiring unchanged.** The existing `assess_pr_readiness` end-to-end tests pass untouched. REQ-W-08 is still the 8th entry in `checks` (`:835`).

All of these tests are offline. None reads `.claudetmp/` in the real clone; every fixture is under `tmp_path`.

---

## 6. Acceptance procedure (ADR AD-6, S1)

The coder runs these from the Worker clone **after** the code lands on the branch, and records the outputs verbatim in the S1 PR body. Each command is a literal, one per Bash call (CLAUDE.md sandbox rules).

**A. `effective` on the live reports.** Run each command as:

```
python3 scripts/oversight/second_review_logic.py effective --file .claudetmp/second-review/<report> --ledger <ledger>
```

The expected results come from a read-only prototype of §2 run on 2026-12-02. They match ADR VF-3.

| # | Report | Ledger | Header | Expected `verdict` / `reason` | `new_blocking` (fp8:severity) | `dispositioned` | `nonblocking_count` |
|---|---|---|---|---|---|---|---|
| A1 | `step2402-20261127T202837.md` | `step2402-ledger.jsonl` | request_changes | approve / recomputed-approve | [] | [] | 4 |
| A2 | `step2402-20261127T203633.md` (latest) | `step2402-ledger.jsonl` | request_changes | approve / recomputed-approve | [] | agy:c466036d:high | 4 |
| A3 | `step2402-20261127T203633.md` | `-` | request_changes | request_changes / new-blocking:agy | agy:c466036d:high | [] | 4 |
| A4 | `step2014-20261201T071101.md` | `step2014-ledger.jsonl` | request_changes | approve / recomputed-approve | [] | [] | 3 |
| A5 | `step2014-20261201T072455.md` | `step2014-ledger.jsonl` | request_changes | request_changes / new-blocking:agy | agy:8f1bfd94:critical, agy:ad895fce:critical, agy:62563277:high | [] | 2 |
| A6 | `step2014-20261201T072725.md` (latest) | `step2014-ledger.jsonl` | approve | approve / ok | [] | [] | 2 |
| A7 | `step1666-20261103T092550.md` | `.claudetmp/second-review/step1666-ledger.jsonl` (absent, so the empty set) | approve | approve / ok | [] | [] | 0 |

Notes on the table:
- The ledger paths are under `.claudetmp/second-review/`.
- A3 shows that the A2 approval comes only from the ledger.
- A5 is the ADR's "3 new blocking findings" case.
- If the implementation's `fp8` values differ from the prototype's, the coder records the real values and states the difference. The verdict, reason and counts must match exactly. Any verdict difference is a defect, not a re-baseline.

**B. REQ-W-08 on the live clone.** Run one literal command per step:

```
python3 -c "from pathlib import Path; from scripts.automation.lib.pr_readiness import _check_second_review as c; print(c(Path('.'), '2402', 'HIGH'))"
```

Then run the same command with `'2014'` and with `'1657'`. Expected results:

| # | Step | Judged report | Expected |
|---|---|---|---|
| B1 | 2402 | `step2402-20261127T203633.md` | PASS, `header='request_changes' effective=approve reason=recomputed-approve dispositioned=1` |
| B2 | 2014 | `step2014-20261201T072725.md` | PASS, `header='approve' effective=approve reason=ok` |
| B3 | 1657 | `step1657-20260924T074756.md` (**not** `step1657-r6-20260923T224340.md`, which today's bare glob selects) | PASS, `reason=ok` |

**C. Byte-identical evaluator path.** For each report in A1 to A7, run `python3 scripts/oversight/validation_logic.py process` on a **copy** of the report, both on `main` and on the branch, and diff the two outputs. The copy goes under a `mktemp -d` dir, never on the original, because `process` rewrites the file in place. Expect no difference. This checks ADR test 11 against real data, in addition to unit test 1.

---

## 7. Files touched (8)

| # | File | Change |
|---|---|---|
| 1 | `scripts/oversight/validation_logic.py` | `compute_verdict_from_set` extracted, and `compute_verdict` becomes the wrapper (§1) |
| 2 | `scripts/oversight/second_review_logic.py` | `effective_verdict`, `load_resolved`, the `_ev_*` helpers and constants, the `effective` subcommand, and the docstrings (§2, §3) |
| 3 | `scripts/automation/lib/pr_readiness.py` | `_OVERSIGHT_DIR`, `_load_oversight_module`, `_second_review_pattern`, the `_check_second_review` rewrite, and the docstring bullet (§4) |
| 4 | `tests/oversight/test_validation_logic.py` | tests 1-2 (appended) |
| 5 | `tests/oversight/test_second_review_logic.py` | tests 4-27 (appended) |
| 6 | `tests/automation/test_pr_readiness.py` | tests 28-44 (appended, plus the one fixture edit in test 28) |
| 7 | `prompts/scripts/oversight/second_review_logic.v2084.md` | the coder's prompt artifact, named in every code commit's `Prompt-Artifact:` trailer |
| 8 | `docs/OVERSIGHT-RUNBOOK.md` | the doc-currency edit (§8) |

This TD and the ADR are already in the branch range, and are not counted. `SCRIPTS-INDEX.md` does not change: no first docstring line changes. The coder confirms this with `scripts/framework/regen_all.sh --check`. Commit trailers are `AI-Risk: HIGH` and `Prompt-Artifact: prompts/scripts/oversight/second_review_logic.v2084.md`. Keep the PR to 10 commits or fewer.

## 8. Doc currency

I grepped `docs/`, `contract/`, `METHODOLOGY.md`, `.claude/agents/worker.md` and `bootstrap/worker-cron-prompt.md` for `REQ-W-08`, `second-review … verdict`, and `verdict:` header descriptions.

- **`docs/specs/SPEC-317-worker-pre-pr-gate.md:46` and `:70`:** not edited. This is the ADR AD-2 decision: the row "second-review with non-error verdict" still holds, and the code stays at least as strict.
- **`contract/OVERSIGHT-CONTRACT.md:575-581`** (protected) and **`METHODOLOGY.md:490`** (protected): unchanged. They describe the runner's header and the evaluator's enforcement, and S1 changes neither.
- **`.claude/agents/worker.md:401`** (step 8.9): unchanged. It names the gate and its exit codes, not REQ-W-08's rule.
- **`docs/OVERSIGHT-RUNBOOK.md:838-839`:** **update this one.** The "Second review verdict for step N" recipe, `head -10 .claudetmp/second-review/stepN-*.md`, shows the frozen header as if it were the gate's verdict, and its glob matches sibling steps. Replace it with two lines: the header read as the run record, and `python3 scripts/oversight/second_review_logic.py effective --file <latest stepN-<ts>.md> --ledger .claudetmp/second-review/stepN-ledger.jsonl` as the verdict REQ-W-08 applies (#2084).

---

## 9. Boundaries

- **Must honour:**
  - AD-1's "one rule". No caller re-implements severity, fingerprint or disposition logic. REQ-W-08 only selects the report and the ledger, and checks `== "approve"`.
  - The runner, the header, the #683 ratchet and `aggregate` stay unchanged.
- **Must not assume:**
  - that the header is current (it is frozen at run time);
  - that a ledger exists;
  - that a vendor wrote JSON;
  - that the chunked review (#2014) will keep one section per vendor. If a future slice writes several `## agy` sections per report, `effective_verdict` returns `review-inconsistent` (fail-closed) until that slice extends this contract.
- **Not in S1:**
  - `reviewed_range` selection or later-artifact rules (#2073);
  - input-coverage proof (#2492);
  - `classify_run` / G1c / `overseer.md` (S2a);
  - deferrals (S2b);
  - moving the evaluator's prose recompute onto the CLI (a follow-up issue).

## 10. Startup-gap recovery and affected sign-offs

- **Should this TD's content have been settled before code?** No new gap. This is the initial TD for S1, written before any S1 code. The startup gap the ADR names (ADR-2357's treatment of repeats and non-blocking `request_changes`) is recorded there, and the worker annotates #2084.
- **Affected sign-offs:** none beyond the ADR's list. R-4 and R-5 resolve the ADR's text in the stricter direction, so no approved code changes meaning. The `worker-2073-…` branch's REQ-W-08 verdict sign-offs stay orphaned, as the ADR states. This TD reuses only `_load_oversight_module` and the fullmatch selection from it, and test 35 re-covers that selection.

## 11. Architect review requested

Please review §0 (R-1 to R-11) and answer **Q-1** (R-2: SKIPPED sections are not "present" under `required_vendors=None`). Coding starts on APPROVED.

---

RISK: HIGH
CONFIDENCE: MEDIUM-HIGH

## Human Review Required
- **What:** the TD for a change to REQ-W-08, a hard pre-PR gate. Its pass rule moves from "header == approve" to "ledger-aware recompute == approve" (ADR-2084 AD-1, AD-2).
- **Why HIGH:**
  - A `request_changes` header can now pass when every blocking finding is dispositioned in the author's own ledger, or when there are only low and medium findings. Both were cleared by the 2026-11-30 ruling.
  - The rule is shared code that S2a's authority gate will also call.
- **Watch:**
  - R-2 (Q-1), which keeps today's behaviour for a SKIPPED codex section;
  - R-4, which makes REQ-W-08 stricter than the ADR's prose on non-object ledger lines;
  - test 28, the one edited existing fixture: a header-only `approve` now fails.
- **Classification:** `additive` (§0).

## Architect review (2026-12-02, iteration 1)

**Verdict: APPROVED, with one mechanical edit made in this file.** Coding may start.

**Q-1 (R-2): confirmed.** With `required_vendors=None`, a `SKIPPED` section is not "present", and at least one non-SKIPPED vendor section is required. This is correct: the other reading would add the tier-to-vendor coverage check that ADR AD-2 assigns to #2073 and #2492. It would newly fail a worker-mode report that carries a SKIPPED section next to a populated one, which today's gate passes when the header approves. None of the 522 reports in this clone has a SKIPPED vendor heading, so the choice changes no live outcome either way. ADR AD-1 "Inputs" now says this explicitly (ADR edited, clarification only, no decision changed).

**R-1 and R-3 to R-11: accepted as written.** Each fills a gap in the fail-closed direction, or keeps the ADR's semantics.

- **R-1.** Returning `unparseable` with `header-unknown` keeps the enum closed, and the value still fails.
- **R-4.** It is right not to touch `load_ledger`: ADR test 11 requires byte identity. The fail-closed path is pinned by tests 27 and 36b.
- **R-5.** Matches what today's header gate does on a verdict-less JSON section, where `aggregate` gives `unparseable`.
- **R-6.** Closes the gap where a prose `approve` wraps a JSON critical finding, which `process` already catches.
- **R-7, checked against the corpus.** All 522 `step*-2026*.md` reports in this clone have exactly one `verdict:` line before the first `## `. The header-region rule and `header-duplicate` therefore break no existing report.
- **R-8, R-9 and R-11.** Accepted.
- **R-10.** Accepted. The acceptance tables in §6 replace the ADR's loose "#1666's report" wording.

**Test 28 (an edited existing fixture), checked against the corpus.** No real report is header-only `approve`: the 18 reports with no `agy`/`codex` section all say `pending` or `skipped`. The tightening affects only the synthetic fixture.

**Edits made by the architect in this TD:**

1. **§4.2.** Added a bullet: `is_dir()`/`iterdir()` can raise `OSError`, which would crash `assess_pr_readiness`. Selection is now wrapped and fails closed with `second-review directory unreadable ({ExcClass})`, between §4.3 steps 1 and 2. Added test 42b. This is the same class of fix as §4.3 step 3 (`UnicodeDecodeError`). Without it, REQ-W-08 could raise instead of failing.

**Notes for code review (not changes to this TD):**

- **J3** extracts from `body`, not from `data`. Keep it that way, so a nested agy status envelope is read through `_has_nested_review` rather than taken as the outer dict.
- **Duplicate counting.** Count duplicates (§2.4 step 6) on the fence-aware split, as written, and not on raw `^## agy` lines. The raw-heading check belongs to the authority runner (S2a).
