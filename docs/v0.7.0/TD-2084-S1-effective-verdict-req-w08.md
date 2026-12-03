# TD-2084-S1: the shared effective second-review verdict, and REQ-W-08 on top of it

**Amended 2026-12-03:** the section "§F2 amendment" at the end of this file was added after bounce 1 of PR #2504 (human ruling `2084 A`). It overrides §1.1 and §2.2 where they conflict, and it adds R-12. It is design-loop iteration 2 and needs architect review before `coder` starts on it.
**Amended again 2026-12-03:** the section "§F3 amendment" at the end of this file was added after the codex high CWE-20 finding in the FINAL second review at `95235846a` (`step2084-20261203T093519.md`). It adds step 11a to §2.5, one reason token, and R-13. It is design-loop iteration 3 and needs architect review before `coder` starts on it.
**Status:** DRAFT, design-loop iteration 1 of 5. It needs architect review before `coder` starts. §0 lists every point where this TD resolves an ambiguity in the ADR. Q-1 in §0 asks the architect to confirm one of them. It does not block coding if the architect accepts the stated resolution.
**Issue:** #2084, slice S1 of `docs/v0.7.0/ADR-2084-ledger-aware-second-review-verdict.md`, committed at `a8d2fe663`. The ADR binds this TD. Where this TD departs from the ADR's literal text, §0 gives the reason.
**Scope:** S1 only, meaning AD-1 and AD-2 plus the S1 rows of AD-6, AD-7 and AD-8. S2a, S2b, #2073's range rule and #2492's coverage proof are **out of scope** and are not designed here. SPEC-317 is **not edited**, per the ADR's AD-2 decision.
**Risk tier (expected): HIGH.** S1 changes the pass rule of a hard gate (REQ-W-08). The risk-assessor sets the real tier. None of the touched files is on the protected-surface list (`scripts/framework/protected_surfaces.txt`).
**Behaviour change, stated plainly:**
- REQ-W-08 can now pass a report whose header says `request_changes`, but only when every blocking finding is dispositioned (`fixed` / `filed:#N`) in the step's own ledger, or when the report has no blocking finding at all.
- REQ-W-08 can now **fail** a report whose header says `approve`, when the body holds an undispositioned blocking finding, a failed vendor section, or no vendor section.
- Sibling-step reports are no longer judged.
- Nothing else in the pipeline changes. The runner, the header, `aggregate`, `process` and the evaluator keep today's behaviour. *(Exception added by §F2: a finding whose severity is missing, not a string, or not a known severity now blocks in every consumer of the core, including `process`. See §F2.4.)*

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
| R-12 *(added by §F2)* | AD-1 "Shared core": "its behaviour stays byte-for-byte the same". | The extracted core inherited a rule that treats a missing severity as `low` and an unknown severity as non-blocking. A `request_changes` block with one valid `medium` finding and one `major` finding therefore recomputes to `approve` (PR #2504 bounce 1, F2, CWE-20). | The core fails closed on any finding with an invalid severity (§F2). `compute_verdict` stays byte-identical on every input whose findings all carry a valid severity. That covers the whole existing test corpus, so ADR test 11 still holds, and all 793 findings in this clone's 527 reports. It is stricter on any other input. The ADR records this scope change in "Consequences and residual risks". **Q-2 to architect:** confirm. |
| R-13 *(added by §F3)* | AD-1 rule 2: "Sections are split with `_split_sections`, which is fence-aware". Rule 4: "`approve` is returned only when `new_blocking` is empty and no section failed." | `_split_sections` toggles fence state on every fence line, so reviewer output that contains a lone closing fence and a `## ` heading moves the rest of its text into a section the vendor rule ignores. A JSON blocking finding there is invisible to the per-section judgement, so a `request_changes` header recomputes to `approve`. `process` reads the whole file and catches it, so S1 was looser than the header gate it replaces (codex high CWE-20 at `95235846a`). | `approve` additionally requires a whole-report recompute through the same core, with the same `resolved`, to approve (§F3). Otherwise the result is `request_changes` / `cross-check-blocking`. Stricter only. **Q-3 to architect:** confirm this as a stricter amendment of AD-1 rule 4. |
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

       At most one entry per block, matching today's single increment. `malformed` takes precedence over `basis-less`, as it does today. *(§F2 adds a fifth kind, `malformed-severity`, below `basis-less` in precedence, and changes the item loop. §F2 governs.)*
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
- `summary`: `validation_logic._summarize(item)` for a real finding, or `"synthetic:<kind>"` for a synthetic one, where `<kind>` is one of `extraction-error | vendor-error | malformed | basis-less | malformed-severity | prose-request-changes` (`malformed-severity` added by §F2).

*(§F3: `vendor` is `agy` or `codex`, or `"report"` for an entry found by the whole-report cross-check, step 11a. §F3 governs.)*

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
    *(§F3 inserts step 11a here: an `approve` from step 11 must also pass the whole-report cross-check, or the result is `request_changes` / `cross-check-blocking`. §F3 governs.)*
12. The top-level reason:
    - If the verdict is `approve`: `ok` when the header is `approve`, and `recomputed-approve` when the header is `request_changes`. The latter is the only upgrade the function performs (AD-1 rule 4).
    - Otherwise: `f"{vendors[v]['reason']}:{v}"` for the **first** `v`, in `vendors` insertion order, whose status equals the verdict.
13. Return the 7-key dict.

**Closed reason tokens.** Tests assert that every result matches this set.
- Top-level: `ok`, `recomputed-approve`, `cross-check-blocking` *(added by §F3)*, `header-missing`, `header-duplicate`, `header-error`, `header-skipped`, `header-unparseable`, `header-pending`, `header-unknown`, `no-vendor-section`, `resolved-invalid`, `required-vendors-invalid`, `recompute-failed:<ExcClass>`, and `<vendor-token>:<agy|codex>`. The CLI only adds `report-unreadable` and `ledger-unreadable`.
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

---

## §F2 amendment (bounce 1 of PR #2504, ruling `2084 A`)

**Source.** The overseer bounced PR #2504 with two codex findings. The human ruled `2084 A` (ScottThurlow, 2026-12-03):
- **F1** (CWE-697, the ledger fingerprint `(files, class)` collides across severities) is accepted as a residual for S1 and tracked by #2503. The ADR already records it under "Consequences and residual risks". This TD does not change for F1.
- **F2** (high, CWE-20) must be fixed in S1. The overseer's text: the shared core treats unknown or missing finding severities as non-blocking. A `request_changes` block with one valid `medium` finding has a basis, so a second finding with severity `major` (or a misspelling) adds no synthetic finding, and the recompute returns `approve`. The fix it asks for: validate every finding's severity against the supported set before recomputing approval, and fail closed on missing, non-string or unknown values, including when another finding in the block has a valid severity.

**Classification: `additive`.** One more fail-closed synthetic case of the existing #2032 kind. There is no new interface, no new output key, and no gate is loosened. It changes one ADR statement, AD-1's "byte-for-byte the same", and only in the stricter direction. That is R-12 / Q-2 for the architect.

### F2.1 The predicate (one helper, used in three places)

Add one private helper to `scripts/oversight/validation_logic.py`, next to `_safe_items`:

```python
def _item_severity(item: object) -> str | None:
    """Normalized severity of a finding, or None if it has no valid one (#2084 F2)."""
```

It returns `item["severity"].strip().lower()` when **all** of the following hold, and `None` otherwise:
1. `isinstance(item, dict)`;
2. `"severity"` is a key of `item`, and `isinstance(item["severity"], str)` (a `bool`, `int`, `None`, list or dict is not a str);
3. `item["severity"].strip().lower() in SEVERITIES`.

The valid set is exactly `SEVERITIES` (`critical, high, blocking, warning, medium, low, none`), unchanged. `"none"` and `"warning"` are valid. Whitespace and case are normalized, so `" Medium "` is valid. `"Major"`, `"crit"`, `""`, `"   "` and `"severe"` are not.

An item is **severity-invalid** iff `_item_severity(item) is None`. A non-dict entry (bare string, number, list, `None`) is severity-invalid. **Decision on point 2: yes**, a non-dict entry fails closed the same way. Today it degrades to `"unknown"` and is ignored, which is the same hole.

The three uses:
- **(a) basis-less.** Rewrite the existing `basis_less` generator to use the helper: `any(_item_severity(i) is not None for i in items)`. The semantics are identical to today's inline predicate. It is a refactor, so the two rules cannot drift apart.
- **(b) the new block-level flag**, defined below.
- **(c) the item loop**, defined in F2.3.

Here `items = _safe_items(block, "findings") + _safe_items(block, "attacks")`. Compute it once per block and reuse it in (a), (b) and the item loop.

### F2.2 The block-level synthetic

In the non-error branch, next to `malformed` and `basis_less`:

```
bad_severity = any(_item_severity(i) is None for i in items)
synthetic_blocking = malformed or basis_less or bad_severity
```

- **Decision on point 3: yes.** This applies to every non-error block, whatever its verdict: `request_changes`, `approve`, and verdict-less blocks. The check is on the findings, not the verdict. An `error` block is already synthetic (`vendor-error` / `extraction-error`), and the flag is not evaluated for it.
- **Kind.** The precedence becomes `extraction-error` / `vendor-error` (error block) > `malformed` > `basis-less` > `malformed-severity`. The `if synthetic_blocking:` branch adds a final arm: `elif basis_less: kind = "basis-less"`, then `else: kind = "malformed-severity"`.
- **At most one synthetic entry per block. Decision on point 5:** the worker proposed one synthetic per offending item. This TD uses one per **block** instead, for three reasons:
  1. It keeps the §1.1 invariant "at most one synthetic entry per block".
  2. The verdict is identical either way.
  3. Per-item synthetics would change `new_blocking_count` from 1 to 2 for the existing `main` tests in `tests/oversight/test_validation_logic_request_changes_basis.py::test_malformed_or_basisless_block_gates` (`[{}]`, `["string"]`, `[{"severity": "Major"}]`, `[{"severity": ["high"]}]`, `[{"severity": None}]`). Those tests assert exactly 1 and must stay unedited (§5.1 test 3).

  So a `request_changes` block whose only findings are severity-invalid gets exactly **one** synthetic, of kind `basis-less`. A block with two bad items gets one. Two blocks with one bad item each get two, one per block.
- **The synthetic entry** is the existing shape: `{"fingerprint": None, "severity": "blocking", "summary": "synthetic:malformed-severity"}`. As for every synthetic, it adds 1 to `blocking_count` and 1 to `new_blocking_count`, it is appended to `new_blocking`, and it raises `highest` to at least `"blocking"` (the existing `SEVERITIES.index` comparison). It has no fingerprint, so it is **never ledger-silenced** and never appears in `silenced`. `dedup_count` is unaffected.

### F2.3 The item loop

Replace the `sev = (str(item.get("severity", "low")) … else "unknown")` assignment with:

```
sev = _item_severity(item)
if sev is None:
    continue
```

Then the existing body runs unchanged for valid items: the `highest` update, the `BLOCKING_SEVERITIES` branch (fingerprint, degenerate check, `seen`, `new_blocking` / `silenced`), and `nonblocking_count`.

Consequences, which the tests pin:
- A severity-invalid item never adds to `nonblocking_count`, `blocking_count`, `silenced` or `highest`. The block's synthetic (F2.2) carries its effect.
- The `try/except ValueError` around the `highest` update can no longer fire, because `sev` is always in `SEVERITIES`. Remove it. An unreachable branch hides surviving mutants.
- The `elif isinstance(item, dict): nonblocking_count += 1` becomes `else: nonblocking_count += 1`, since every item that reaches it is a dict with a valid non-blocking severity. Update the §1.1 item 3 meaning to match: `nonblocking_count` counts items whose `_item_severity` is valid and not in `BLOCKING_SEVERITIES`.
- Replace the comment block above the loop ("Malformed findings/attacks (security review, #1737 Low …) … can only ever be a no-op here") with one that states the F2 rule: a severity-invalid item contributes nothing in the loop, because its block already carries one unsilenceable `malformed-severity` synthetic (#2084 F2, CWE-20).
- Update the docstrings of `compute_verdict` and `compute_verdict_from_set` to name the new case: "and (#2084 F2) for a block with any entry whose severity is missing, not a string, or not in `SEVERITIES` (`synthetic:malformed-severity`)". Neither function's first docstring line changes, so `SCRIPTS-INDEX.md` stays unchanged. Confirm this with `regen_all.sh --check`.

`effective_verdict`, `_ev_*`, `load_resolved` and `pr_readiness.py` need **no code change**. Both the JSON path (J3) and the prose path (P2) call the core, so the new synthetic reaches `new_blocking` and makes the vendor `request_changes` / `new-blocking`. The REQ-W-08 FAIL detail renders it as `agy:synthetic:malformed-severity` under the existing synthetic rule (§4.3).

### F2.4 Compatibility note (point 4)

This deliberately changes the behaviour of **every** consumer of the core:
- `compute_verdict`, and so `validation_logic.py process` (the header rewrite and the #683 ratchet) and the evaluator's recompute;
- `compute_verdict_from_set`, and so `effective_verdict`, its CLI, and REQ-W-08.

What changes: a finding with **no** `severity` key used to default to `low` (non-blocking, counted as non-blocking, `highest` at least `low`). A finding with an unknown string such as `major` used to count as non-blocking. A non-dict entry used to be ignored. Each of these now adds one NEW, unsilenceable blocking finding per block, so the verdict is `request_changes`.

Measured impact (2026-12-03 read-only survey of this clone, plus a throwaway prototype of F2.1-F2.3):
- **Live reports:** 527 `step*.md` reports with 793 findings. 0 findings are severity-invalid, so acceptance A and C in §6 are unchanged. C still expects no difference between `main` and the branch.
- **`main` test corpus:** every pre-existing test in the files that touch the core passes unedited with the prototype. ADR test 11 ("byte-identical across the existing corpus") still holds.
- **Reviewer schema:** the runner's reviewer schema (`run_second_review.sh`, about `:869`) already asks for `"severity": "critical|high|medium|low"`, so a conforming reviewer is unaffected. A non-conforming reviewer is now bounced instead of silently approved. That is the fix.

### F2.5 Out of scope (point 6): the header aggregators in `second_review_logic.py`

**Confirmed out of scope.** `_aggregate_full` (the `str(f.get("severity", "low"))` site, about `:327`) and `_all_blocking_ledgered` (the `item.get("severity", "low")` site, about `:219`) only compute the **header**, the run record that `run_second_review.sh` writes. After S1, no gate passes on the header alone:
- REQ-W-08 recomputes through `effective_verdict` (core).
- The evaluator recomputes through `process` (core).
- The authority (ADR-2357) runs `aggregate` without `--ledger`, so `_all_blocking_ledgered` never runs there.

A header that says `approve` over a severity-invalid finding is now overridden by every gate (an `approve` header that recomputes to `request_changes` fails, AD-1 rule 4). So neither site has to change for REQ-W-08 to fail closed. AD-1 "What stays unchanged" and §2.1 ("do not modify `_aggregate_full` … `_all_blocking_ledgered`") also forbid changing them in S1.

**One comment-only exception to §2.1.** The comment in `_all_blocking_ledgered` (about `:211-217`) claims that non-dict entries are treated "exactly as compute_verdict treats them … so the two modules agree". After F2 that is false. Replace it with one stating that the header aggregation is intentionally looser than the core on severity-invalid items, that no gate trusts the header alone after #2084 S1, and that alignment is tracked by the follow-up issue below. Only comment lines change. Code tokens and behaviour stay exactly as they are. The worker files that follow-up issue ("align `_aggregate_full` / `_all_blocking_ledgered` severity handling with the core's `_item_severity`", milestone of #2084, not blocking S1) and cites its number in the comment. The same issue should list the runner's issue-creation site `f.get("severity", "low").lower()` (`run_second_review.sh`, about `:627`), which has the same default and raises on a non-string severity. It is not a gate, and S1 does not touch it.

### F2.6 Tests (point 7)

All new tests are appended. Mutation testing must be able to kill every conjunct of `_item_severity`, the `bad_severity` flag, the kind arm, the loop `continue`, and the `nonblocking_count` change. For each test, the list below names the branch it kills.

**`tests/oversight/test_validation_logic.py`** (via `compute_verdict_from_set(..., frozenset())` unless stated):

- **F2-T1, the exact attack.** `[{"verdict": "request_changes", "findings": [{"severity": "medium", "file": "m.py", "category": "x", "finding": "m"}, {"severity": "major", "file": "a.py", "category": "logic-error", "finding": "bad"}]}]`.
  - Expect `verdict == "request_changes"`, `new_blocking == [{"fingerprint": None, "severity": "blocking", "summary": "synthetic:malformed-severity"}]`, `blocking_count == new_blocking_count == 1`, `dedup_count == 0`, `highest_severity == "blocking"`, `nonblocking_count == 1`.
  - Also assert `compute_verdict([same block], <empty tmp ledger>)["verdict"] == "request_changes"` (the `process` path).
  - Kills: `in SEVERITIES`, and the `bad_severity` disjunct.
- **F2-T2, severity-invalid values, parametrized.** Each item sits next to one valid `medium` item in a `request_changes` block, so the block has a basis and only F2 can fire. The values are: the key missing (`{"file": "a.py", "category": "x"}`), `None`, `["high"]`, `3`, `True`, `{"v": "high"}`, `""`, `"   "`, `"Major"`, `"crit"`. Each expects the T1 result shape (one `synthetic:malformed-severity`, `nonblocking_count == 1`). Kills: the key-presence check, `isinstance(…, str)`, and `in SEVERITIES`.
- **F2-T3, non-dict entries, parametrized.** The entries are `"string"`, `7`, `None` and `["high"]`, each next to a valid `medium` in `findings`. Expect one `synthetic:malformed-severity` and `nonblocking_count == 1`. Kills: `isinstance(item, dict)`.
- **F2-T4, valid values normalize and do not fire, parametrized.** The values are `" Medium "`, `"LOW"`, `"none"`, `"warning"`, `"medium\n"`, each in an `approve` block. Expect `verdict == "approve"`, `new_blocking == []`, `nonblocking_count == 1`. A `" HIGH "` item expects `new_blocking == [{"fingerprint": fingerprint(item), "severity": "high", …}]`, with no synthetic. Kills: dropping `.strip()` or `.lower()`, and inverting the flag.
- **F2-T5, verdict independence, parametrized over blocks with one `major` item.** Expected kinds:
  - `approve` + valid `low` → `malformed-severity`;
  - verdict-less (no `verdict` key) + valid `low` → `malformed-severity`;
  - `approve` with the `major` item in `attacks`, not `findings` → `malformed-severity` (kills a mutant that checks only `findings`);
  - `request_changes` whose only item is `major` → exactly one entry, `basis-less`;
  - `{"verdict": "lgtm", "findings": [major]}` → exactly one entry, `malformed`;
  - `{"verdict": "error", "findings": [major]}` → exactly one entry, `vendor-error`.

  Each asserts `new_blocking_count == 1`. Kills: the kind precedence, and the at-most-one rule.
- **F2-T6, one per block.** One `approve` block with two `major` items gives exactly 1 synthetic. Two `approve` blocks with one `major` item each give exactly 2. Kills a per-item counting mutant.
- **F2-T7, never silenced by the ledger.** The item is `{"severity": "major", "file": "a.py", "category": "logic-error"}` in an `approve` block. Write a tmp ledger line `{"files": ["a.py"], "class": "logic-error", "disposition": "fixed"}`, and assert as a precondition that `validation_logic.fingerprint(item) in load_ledger(<ledger>)`. That way the test would fail if the item were ever fingerprinted and looked up. Then call `compute_verdict_from_set` with that set, and also `compute_verdict` with the ledger path. Expect `request_changes`, `silenced == []`, `dedup_count == 0`, and the synthetic present. Repeat with `"severity"` missing.
- **F2-T8, a valid blocking finding beside a bad one stays fingerprinted.** An `approve` block with `[_HIGH_A, major]` and `seen = {fingerprint(_HIGH_A)}` gives `silenced` with exactly `_HIGH_A`'s entry, `new_blocking` with exactly the one synthetic, `blocking_count == 2`, and `dedup_count == 1`. This proves the `continue` skips only the bad item.
- **F2-T9, the helper directly, parametrized.** Assert `_item_severity` returns `"medium"` for `{"severity": " Medium "}`, and `None` for every F2-T2/F2-T3 value, and for a dict with `"severity": "high"` stored under a different key casing (`{"Severity": "high"}`).

**`tests/oversight/test_second_review_logic.py`** (reuse `_HEADER` / `_section`):

- **F2-T10, `effective_verdict` end to end with the attack.**
  - The header is `request_changes`. The agy section holds the F2-T1 block as fenced JSON, with `resolved=frozenset()`. Expect `verdict == "request_changes"`, `reason == "new-blocking:agy"`, `vendors["agy"] == {"status": "request_changes", "parsed_from": "json", "reason": "new-blocking"}`, `new_blocking == [{"vendor": "agy", "fingerprint": None, "fp8": None, "severity": "blocking", "summary": "synthetic:malformed-severity"}]`, `dispositioned == []`, and `nonblocking_count == 1`.
  - Repeat with the header `approve` and the JSON verdict `approve`: same result.
  - Repeat with `resolved = load_resolved(<tmp ledger containing the major item's files/class as fixed>)`: still `request_changes`, and `dispositioned == []`.
- **F2-T11, the prose path.** A prose section `"Looks good, approve."` followed by an embedded `{"verdict": "approve", "findings": [{"severity": "major", "file": "a.py", "category": "x"}]}`. Expect `request_changes` / `new-blocking:agy`, with `parsed_from == "prose"`.
- **F2-T12, closed sets.** Extend the closed synthetic-summary set used by the existing reason/summary closed-set assertions to include `synthetic:malformed-severity`, if any such assertion enumerates summaries.

**`tests/automation/test_pr_readiness.py`:**

- **F2-T13, REQ-W-08 fails on the attack.** Write `step1-<ts>.md` with header `request_changes` and the F2-T1 agy section, plus an empty `step1-ledger.jsonl`. `_check_second_review(tmp_path, 1, "HIGH")` FAILs. The detail contains `effective=request_changes`, `reason=new-blocking:agy` and `agy:synthetic:malformed-severity`. Repeat with header `approve`.

**Existing S1-branch tests that must be edited.** These were added by this slice's own commit `df5c9d8f9` and are not on `main`, so editing them is in scope. The "existing tests are not edited" rule in §5 covers `main` tests and stays in force. The prototype showed exactly these three failing:
1. `test_compute_verdict_from_set_invariants`:
   - add `"synthetic:malformed-severity"` to the `synthetic` set;
   - change `expected_nonblocking` to count items where `validation_logic._item_severity(i)` is not `None` and not in `BLOCKING_SEVERITIES`;
   - add F2-T1's block and a block with a non-dict entry to `_core_corpus()`.
2. `test_core_new_blocking_vs_silenced_split_and_nonblocking_count`:
   - the block holds `"junk"` and `3`, so it now gets one `malformed-severity` synthetic;
   - update the expected `new_blocking` to the synthetic followed by the `other` critical entry, and `nonblocking_count` stays 2;
   - the counts become `(3, 2, 1)`.
   - Alternatively, move `"junk"` and `3` into a separate test. Either is acceptable, as long as the assertions are exact.
3. `test_core_non_blocking_severities_never_block`: remove `"Major"` from the parametrize list. F2-T2 covers it, with the opposite expectation.

No `main` test is edited. The acceptance tables in §6 stay valid as written.

### F2.7 Files touched by the amendment

`scripts/oversight/validation_logic.py` (F2.1-F2.3), `scripts/oversight/second_review_logic.py` (the F2.5 comment only), and the three test files (F2.6). All of them are already in §7. The prompt artifact `prompts/scripts/oversight/second_review_logic.v2084.md` gets the re-entry coder brief appended by the worker. No new file is added.

### F2.8 Startup-gap recovery and affected sign-offs

- **Should this have been settled in the initial TD?** **Yes.** §1.1 moved the item loop "unchanged", and its `severity` default of `low` sat next to the #2032 basis rule, which already treated `"Major"` as "no basis". The inconsistency was visible before coding. The worker should annotate #2084 with a `startup-artifact-gap` note that cites this section.
- **Affected sign-offs.** This changes the contract for behaviour already built and reviewed in S1:
  - **Must re-review against §F2:** the code-review, security, reliability and unit-test sign-offs on `validation_logic.py` and its tests. Their approval of the core's item loop is orphaned.
  - **The S1 second review must be re-run:** a FINAL review on the full range, because the core changes.
  - **Stand:** the sign-offs on `effective_verdict`, `load_resolved`, the `effective` CLI and `pr_readiness.py`. Their code does not change. Their tests gain cases but no existing assertion changes, except the three S1 tests named in F2.6.
  - **Stand:** ADR-2357 S1a-S1c and #2014 S1a (PR #2494). They do not use the changed path in a way the live corpus exercises (0 severity-invalid findings).

### F2.9 Architect review requested (iteration 2)

Please confirm **Q-2 (R-12)**: the core fails closed on severity-invalid findings for all consumers, at the cost of AD-1's unconditional "byte-for-byte". The alternative is a flag that applies the rule only in `effective_verdict`. That keeps `process` byte-identical but breaks AD-1's "one rule" and the "gates agree" consequence, which the ADR used to reject a one-gate fix for F1. Please also confirm the per-block decision in F2.2.

RISK: HIGH
CONFIDENCE: HIGH (prototype-checked: only the three S1 tests named in F2.6 change outcome; 0 severity-invalid findings in the live corpus)

## Human Review Required (§F2)
- **What:** the shared second-review core now blocks on any finding whose severity is missing, not a string, or not in `SEVERITIES`. This applies to `process`, the evaluator recompute, `effective_verdict` and REQ-W-08.
- **Why HIGH:** it changes a hard gate's shared rule, and it narrows AD-1's byte-identity promise to inputs with valid severities.
- **Watch:**
  - F2.2's one-synthetic-per-block choice;
  - the F2.5 decision to leave the header aggregators loose, with a follow-up issue;
  - the three S1-branch tests edited in F2.6.
- **Classification:** `additive` (stricter only; no new interface).

## Architect review (2026-12-03, iteration 2: §F2)

**Verdict: APPROVED, with two binding additions (A-1, A-2) and one corrected rationale (F2.5) recorded here.** These additions override §F2 where they conflict. Coding may start on §F2 as amended by this section.

**Q-2 (R-12): confirmed. The narrowing of AD-1's byte-identity promise is accepted.** The promise only existed to support AD-1's real invariant: one rule, and all gates agree. The alternative, a flag that applies the rule only in `effective_verdict`, keeps `process` byte-identical at the cost of that invariant. The ADR already rejected that trade for F1. Accepting it for F2 would leave the evaluator and the header able to approve something REQ-W-08 fails. The change is stricter-only: on a valid-severity input the output is unchanged, and on any other input the only change is an added unsilenceable blocking finding. I re-checked the impact independently with a read-only survey of every `.md` file under `.claudetmp/` and `audit/` that carries a `verdict:` header. That covers 599 files and 965 findings/attacks, and includes the `validate_agents.sh`, `validate_scripts.sh` and `validate_self.sh` outputs, which also call `process` and which the TD's `step*.md` survey did not cover. 0 items are severity-invalid. The prompt schemas of all three `validate_*` scripts and the runner ask only for values in `SEVERITIES`. No live outcome changes.

**Product boundary: cleared, not newly opened.** The new failure mode is "a reviewer that emits an off-schema severity now blocks the step". The human's ruling `2084 A` ordered F2 fixed fail-closed, on the overseer's stated remedy. That clears the boundary. One operational consequence must be stated, and F2.4 is amended to state it. The synthetic has no fingerprint, so **no ledger disposition can clear it**. A step whose reviewer keeps emitting a bad severity converges only on a re-run that produces valid output. Otherwise it hits the loop cap and escalates. That is the intended fail-closed behaviour. It is not a defect, and the coder must not add a disposition path for it.

**F2.2, one synthetic per block: confirmed.** The verdict is the same either way. The synthetic carries no fingerprint, so a second copy adds no ledger or dedup information. Only the diagnostic count would change, and per-item counting would break the §1.1 invariant and the unedited `main` test `test_malformed_or_basisless_block_gates`. The precedence `error > malformed > basis-less > malformed-severity` is correct. Each earlier kind is a superset diagnosis for its block: a `request_changes` block whose only items are severity-invalid really is basis-less. Keeping it `basis-less` preserves today's kind for the five existing `main` cases.

**F2.5, header aggregators out of scope: confirmed, but the stated rationale is incomplete. This corrected rationale governs.**
- **The stronger reason, which the TD omits.** In `run_second_review.sh` (about `:1203-1240`), `process` runs **after** `aggregate` on both the worker path and the `--authority` path. Its ratchet never downgrades and always lets a stronger computed verdict land (#683, #982). After F2, the header *as finally written* is therefore strict. Only the intermediate, pre-`process` header is loose. The loose aggregators are never the last writer.
- **An omission that must be fixed: the authority's own classifier.** `scripts/automation/lib/overseer_second_review.py` `_vendor_status` (about `:930-936`) has its own severity loop: `str(item.get("severity")).strip().lower()` checked against `BLOCKING_SEVERITIES`. Take an `approve` block with one `{"severity": "major"}` item. `_vendor_status` classifies it `approve`. **This is the F2 hole on the merge-authority path, on `main` today**, because the pre-F2 header also says `approve`. After F2, `classify_run` stays fail-closed only through its header cross-check: `process` writes `verdict: request_changes` and `new_blocking_count >= 1`, the vendor statuses all say `approve`, and so `verdict != "approve" or not counts_clean` gives a `review-inconsistent` **hold**, never a `final approve`. A hold is the correct direction, but the classification is wrong: it should be `request_changes`, and so this belongs in the follow-up. F2.5's line "the authority runs `aggregate` without `--ledger`, so `_all_blocking_ledgered` never runs there" is true but beside the point. It does not cover `_vendor_status`.
- **A-1 (binding): the follow-up issue's scope is widened.** The follow-up the worker files under F2.5 must list four sites to align with `_item_severity`: `_aggregate_full` (`second_review_logic.py` about `:327`), `_all_blocking_ledgered` (about `:219`), **`overseer_second_review.py` `_vendor_status` (about `:935`)**, and the runner's issue-creation site (`run_second_review.sh` about `:627`). The issue must state that the authority path is fail-closed after S1 only through `classify_run`'s header cross-check (a hold, not `request_changes`). `_vendor_status` stays unchanged in S1, because S1 does not own ADR-2357 code.
- **A-2 (binding): pin the authority claim with one new test, F2-T14,** in `tests/automation/test_overseer_second_review.py`. Reuse the existing `classify_run` fixture helpers (the `sh.out` / `sh.a` / `sh.b` pattern, about `:2086`). Build an authority-shaped report whose single `agy` section holds `{"verdict": "approve", "findings": [{"severity": "major", "file": "a.py", "category": "logic-error", "finding": "x"}]}`, with the header as `aggregate` writes it (`verdict: approve`, counts 0). Run `validation_logic.py process --file <report> --ledger <nonexistent> --strict-empty` on it, through `main()` or a subprocess. Then assert two things:
  - the header now reads `verdict: request_changes` and `new_blocking_count: 1`;
  - `classify_run(CmdResult(2, "", ""), …)` does **not** return `("final", "approve")`. It returns a hold with reason `review-inconsistent`.

  This is the only evidence that the merge authority is closed by S1 rather than left open. Without it the claim in the corrected F2.5 is unpinned. F2.7's file list gains this test file. That changes no code scope.

**F2.8 affected sign-offs: amended.** "ADR-2357 S1a-S1c stand" holds: no code of theirs changes, and the live corpus holds 0 severity-invalid findings. Their *behaviour* on one input class does change, from `final approve` to a `review-inconsistent` hold, which is stricter. A-2 records that change. No re-review of those sign-offs is required. Everything else in F2.8 stands as written, including the full FINAL second review on the S1 range.

**Checked and correct, with what could still go wrong:**
- **F2.1 (a).** Rewriting `basis_less` through `_item_severity` is semantically identical to today's inline predicate: dict, a `str` severity, and strip/lower in `SEVERITIES`. Risk: a coder "simplifies" the helper to `str(item.get("severity", ""))`. That would make `True` → `"true"` invalid, which is still correct, but would make a missing key fall back to `""`. F2-T2 and F2-T9 pin both.
- **F2.3.** With `continue` for invalid items, the `highest` update can no longer raise, so removing the `try/except` is right. Risk: the coder places the `continue` after the `highest` update. F2-T1's `highest_severity == "blocking"` together with a `low`-only variant catches that. Coder: include an `approve` + valid `low` + `major` assertion of `highest_severity == "blocking"`, which F2-T5 can carry.
- **The `process` ratchet's `new_blocking == 0 → 1` floor** is unaffected. The synthetic already makes it at least 1.
- **`SEVERITIES` includes `"blocking"`, `"warning"` and `"none"`.** A reviewer that emits `"none"` on a finding remains non-blocking. That is today's behaviour, out of F2's scope, and not a regression.

RISK: HIGH (shared hard-gate rule). CONFIDENCE: HIGH. I verified the corpus claim and the run order of `process` after `aggregate` against the code.

---

## §F3 amendment (fence-escape cross-check, codex CWE-20 at 95235846a)

**Source.** The FINAL second review of the S1 range `18f4465fb..95235846a` (`step2084-20261203T093519.md`) raised one codex high finding, CWE-20, at `scripts/oversight/second_review_logic.py:453`:

> An attacker influences a reviewer's output so it contains an approving preamble, a closing Markdown fence, and a non-vendor heading before a high-severity finding. The section parser treats the finding as a separate, ignored section, and the effective verdict upgrades a request_changes header to approve.

The worker dispositioned it `filed:#2502` (item 1). The oversight-evaluator (`step2084-evaluation-20261203T095452Z.md`, condition 1) showed that S1 makes REQ-W-08 **looser** than the gate it replaces. Before S1, REQ-W-08 passed only on an `approve` header, and the header as finally written is `process`'s ratchet over a **whole-file** extraction (`validation_logic.py` `_cmd_process`, `extract_json_objects(content)`), which sees the hidden finding. After S1, `effective_verdict` judges only the vendor sections that `_split_sections` returns, and the forged boundary hides the finding. Ruling `2084 A` covered F1 only. The worker fixes this in S1.

**Classification: `additive`.** One more fail-closed condition on the only path that returns `approve`. No new interface, no new output key, no gate loosened. It adds one reason token and one value for an entry's `vendor` field. It makes AD-1 rule 4 stricter (R-13), so it needs architect review (Q-3). Nothing here is `structural`.

### F3.1 The mechanism, and why a cross-check closes it

`_split_sections` flips `in_fence` on every line that starts with a fence. The runner writes each vendor's output inside its own `` ```json `` … `` ``` `` pair. When the vendor output contains one extra fence line, the pairing shifts by one. A `## ` line that follows it is then outside any fence and starts a new section. If that heading does not start with `agy` or `codex`, the section is ignored. If it is `## codex — SKIPPED`, the real codex section that follows is merged into the forged one and ignored too (the #2502 item 1 variant).

Fixing the splitter would be a parser change, which AD-1 rule 2 forbids, and it is #2502's job. The cross-check does not depend on the splitter at all. `extract_json_objects` scans the whole text once, ignores fences, and fails closed on any review-shaped text it cannot read (#2062). However the splitter is fooled, every review-shaped JSON object in the report is still scanned by the cross-check.

### F3.2 The algorithm (step 11a, inserted between §2.5 steps 11 and 12)

Add one private helper to `second_review_logic.py`, next to `_ev_judge_section`:

```python
def _ev_cross_check(report_text: str, resolved: frozenset[str] | set[str]) -> dict:
    """The whole-report recompute (TD-2084-S1 §F3): the shared core over every
    review-shaped block in the report, with the caller's `resolved` set."""
```

It returns `vl.compute_verdict_from_set(vl.extract_json_objects(report_text), resolved, strict_empty=False)`, where `vl = _load_validation_logic()`. Nothing else. It must take `report_text`, the whole argument of `effective_verdict`, and not a section, a body, or the text after the header.

**Step 11a.** Runs only when step 11 produced `verdict == "approve"`:
1. `cross = _ev_cross_check(report_text, resolved)`.
2. If `cross["verdict"] != "approve"`, return:
   ```
   {
     "verdict": "request_changes",
     "header_verdict": header,
     "reason": "cross-check-blocking",
     "vendors": vendors,                  # unchanged: every entry is approve
     "new_blocking": [_ev_entry("report", e) for e in cross["new_blocking"]],
     "dispositioned": dispositioned,      # the per-section list, unchanged
     "nonblocking_count": nonblocking_count,  # the per-section count, unchanged
   }
   ```
3. Otherwise continue to step 12 unchanged (`ok` or `recomputed-approve`).

**Why each choice:**
- **No set difference is computed.** On the `approve` path the per-section `new_blocking` is empty by construction (step 11). So every entry the cross-check reports is one the per-section judgement did not account for. A finding inside a vendor section that the section already judged non-blocking (ledgered, or medium/low) is judged the same way by the cross-check, because it is the same core with the same `resolved`.
- **`resolved` is the caller's set, unchanged.** The cross-check is exactly `process`'s rule with the same dispositions. It never blocks on a finding the caller has legitimately dispositioned. A hidden finding that is ledgered `fixed`/`filed:#N` therefore passes, as it does in `process`. The authority (S2a) passes `frozenset()`, so for it nothing hidden can pass.
- **`strict_empty=False`.** Emptiness is not the cross-check's job. It is owned by the header floor and by J4. With `--strict-empty`, `process` writes `verdict: error` on a zero-block report, and rule 1 returns that header unchanged. Per section, J4 already fails a JSON section with zero blocks. With `strict_empty=True`, a prose-only approve (`"LGTM, no issues"`, test 10) would recompute to `request_changes` with an empty `new_blocking`. That would be a false fail, and a `request_changes` with no basis. The prototype confirmed it (F3.6).
- **The test is `cross["verdict"] != "approve"`, not `cross["new_blocking"]`.** Under `strict_empty=False` the two are equivalent, because the core returns `request_changes` iff `new_blocking_count > 0`, and `len(new_blocking) == new_blocking_count` is a pinned invariant. Testing the verdict fails closed on any future non-approve core outcome. It also makes the `strict_empty=True` mutant killable (F3-T6).
- **`request_changes`, not `error`.** The hidden content is a real blocking finding, or an unreadable review candidate, which the core already turns into a synthetic `extraction-error`. `request_changes` is the accurate class. It is non-passing for every caller (`_SECOND_REVIEW_PASSING` is `{"approve"}`). A forged structure is not, by itself, evidence of an operational failure.
- **The `vendor` value `"report"`.** The finding cannot be attributed to a vendor, because the boundary that would attribute it is the thing that was forged. REQ-W-08 renders it under the existing rules (§4.3): `report:<fp8>:high`, or `report:synthetic:extraction-error`.
- **`dispositioned` and `nonblocking_count` stay per-section.** Adding the cross-check's `silenced` and `nonblocking_count` would double-count everything inside the vendor sections. The cross-check contributes only `new_blocking`. A hidden finding that is ledgered is not listed in `dispositioned`. That is a diagnostic gap, not a gate gap. See F3.7.

**The invariant this establishes** (put it in the docstring as rule 6): *the effective verdict is `approve` only if a whole-report recompute through the shared core, with the same `resolved`, is also `approve`. It is never looser than `process` with the same ledger.* The one difference is `strict_empty`, which rule 1 covers, as above.

### F3.3 Placement: the cross-check only ever tightens (question 3)

- It runs **after** step 11, and only when step 11 gives `approve`. Every earlier return comes first and is unchanged: input checks, the header floor (`error`, `skipped`, `unparseable`, `pending`, `header-unknown`, `header-missing`, `header-duplicate`), and `no-vendor-section`. So does every non-approve aggregate (`error`, `skipped`, `request_changes`, `unparseable`).
- So it can change exactly one outcome, `approve` to `request_changes`. It never upgrades, never reorders the precedence, and never replaces a more specific failure reason. An `error` stays `error/<token>:<vendor>`, not `cross-check-blocking`.
- **Skipping it for already-failing headers is therefore automatic, not a separate rule.** Do not add an explicit header check around step 11a. It would be dead code.
- It runs inside the existing `try` (§2.6). An exception in it gives `error` / `recompute-failed:<ExcClass>`.

### F3.4 Code-level contract

- `effective_verdict` changes only at step 11a. `_split_sections`, `_fenced_body`, `_ev_judge_section`, `_aggregate_full`, `aggregate_verdicts`, `_all_blocking_ledgered`, `_cmd_aggregate`, `validation_logic.py`, `pr_readiness.py` and the runner are **not** changed. `_cmd_effective` needs no change: it prints whatever `effective_verdict` returns.
- Docstring of `effective_verdict`: add rule 6, `CROSS-CHECK — approve also requires the whole-report recompute (the shared core over extract_json_objects(report_text), same resolved, strict_empty=False) to approve; otherwise request_changes / cross-check-blocking, with entries attributed to vendor "report". A forged section boundary cannot hide a JSON finding (#2084 §F3).` The first docstring line does not change, so `SCRIPTS-INDEX.md` does not change. Confirm with `regen_all.sh --check`.
- Complexity: step 11a lives in the helper plus one `if` in `effective_verdict`. Do not take on the #2502 item 6 refactor here.

### F3.5 What JSON can appear outside the vendor sections (check 1)

I read the runner (`run_second_review.sh`) for every write to `$OUTFILE`, and `extract_json_objects` / `_scan` for the filter.

**The filter.** `_scan` accepts only balanced objects that strictly parse and are review-shaped (`verdict`, `findings` or `attacks` key, `_is_review_dict`). Any other object is ignored. Its residue check then fails closed only if a decoded **quoted** review key (`"verdict":`, `"findings":`, `"attacks":`) remains outside every accepted block. A non-review object cannot become a block, so it cannot become a basis-less or malformed block. It can only trip the cross-check by carrying one of those three quoted keys.

**What the runner writes outside the vendor sections:**

| Writer | Content | Can it carry a review key? |
|---|---|---|
| Header (`:588-605`) | `verdict: approve`, `highest_severity: …` and the counts, plus `mode`, `vendors_required`, `validator_digest: omitted`, `files_reviewed`, `binary_files` in authority mode | No. The keys are unquoted, and `REVIEW_KEY_RE` needs `"verdict"` followed by `:`. The validator digest goes into the **prompt** only. The report records `omitted` or nothing. |
| `append_consumption_advisory` (`:1106-1115`), the `## [ADVISORY] Prompt consumption unverified (#1718)` section | A plain-fenced JSON payload. For codex: `{"status", "reason", "prompt_ceiling_bytes"}`. For agy: the `assess_consumption` dict (`status, prompt_bytes, input_tokens, cache_read_tokens, consumed_tokens, bytes_per_token, threshold, num_turns, reason`). Backticks are stripped from it. | No. Both key sets are fixed and exclude the review keys. The runner comment at `:1101-1105` makes this a stated invariant ("must never carry the keys verdict/findings/attacks/error"). `assess_consumption` coerces every vendor-sourced value to `int` or `None`. |
| `log_context_advisory` (`:710-728`), the `## [ADVISORY] Full-context request …` section | Fixed prose, the reviewer name, and `Matched pattern: <match>`, where `<match>` is a grep hit on `DIFF_ONLY_REQUEST_PATTERNS` | Only if a pattern match spans a quoted review key. The patterns are prose phrases about full-file context, so in practice no. Even then the result would be a fail-closed `extraction-error`, never an approve. |
| `## agy — SKIPPED` / `## codex — SKIPPED` | Heading only | No. |
| Invocation-failure records (`second_review_failure_json`) and salvaged envelopes | Written **inside** the vendor's fence | Already judged per section, as `vendor-error`, or through J3 for an envelope. |

**Synthetic markers.** The core's synthetic entries (`synthetic:*`) are produced at judgement time. They are never written into the report. So there are none to extract.

**Conclusion.** On runner-written reports, the only review-shaped content the cross-check can see outside the vendor sections is reviewer text that escaped its fence. That is exactly the attack. Check 2 confirms there is none in the live corpus.

### F3.6 Corpus check (check 2)

I ran a throwaway prototype of F3.2 (under `mktemp -d`, never committed) over **every** `.claudetmp/second-review/step*.md` in the Worker clone, 530 reports. Each used its own `step<N>-ledger.jsonl` through `load_resolved`. I compared current `effective_verdict` with current-plus-step-11a, once with `strict_empty=False` and once with `True`.

| Current verdict | Reports | Changed by step 11a (`strict_empty=False`) | Changed (`True`) |
|---|---|---|---|
| approve | 374 | 0 | 0 |
| request_changes | 102 | 0 (11a does not run) | 0 |
| error | 34 | 0 (11a does not run) | 0 |
| pending | 13 | 0 | 0 |
| skipped | 6 | 0 | 0 |
| unparseable | 1 | 0 | 0 |
| **total** | **530** | **0 differ** | **0 differ** |

- No ledger was unreadable.
- On all 374 approve-path reports, the number of review-shaped blocks found in the whole report equals the number found in the non-SKIPPED vendor bodies. That is a direct check that nothing review-shaped sits outside the vendor sections in live data. It covers the 329 `Prompt consumption` advisories and 3 `Full-context request` advisories in the corpus.
- `strict_empty=True` also changes no live report, but only because `process --strict-empty` already wrote `error` on every zero-block report. It does false-fail the synthetic prose-LGTM shape (F3.2), so `False` is the contract.

**Acceptance reports (all must stay approve). All do:**

| Report | Ledger | Current | With §F3 |
|---|---|---|---|
| `step2402-20261127T203633.md` (#2402 latest) | `step2402-ledger.jsonl` | approve / recomputed-approve | approve / recomputed-approve |
| `step2014-20261201T072725.md` (#2014 latest) | `step2014-ledger.jsonl` | approve / ok | approve / ok |
| `step2084-20261203T093519.md` (code chunk, codex CWE-20 `filed:#2502`) | `step2084-ledger.jsonl` | approve / recomputed-approve | approve / recomputed-approve |
| `step2084-20261203T094041.md` (tests chunk) | `step2084-ledger.jsonl` | approve / ok | approve / ok |
| `step2084-20261203T094234.md` (docs chunk) | `step2084-ledger.jsonl` | approve / ok | approve / ok |

**Repro check.** The prototype turns the codex repro into `request_changes` / `cross-check-blocking` with the CWE-89 finding in `new_blocking`. That holds for all three preamble forms (bare JSON approve, prose plus JSON approve, prose only) and with both an `approve` and a `request_changes` header. Current code returns `approve` in all six cases. The #2502 item 1 variant, where a forged `## codex — SKIPPED` swallows the real codex section, also goes from `approve` to `request_changes`.

**Existing tests.** I also applied the prototype to an archive copy of `95235846a` and ran `test_second_review_logic.py`, `test_validation_logic.py`, `test_pr_readiness.py`, `test_overseer_second_review.py`, `test_validation_logic_request_changes_basis.py` and `test_validation_logic_extraction_2062.py`. All 738 passed, unedited. Only the closed-set regex edit in F3.8 is needed, so that the new tests can call `_assert_schema`.

**§6 acceptance additions.** Add rows A8 to A10 to table A: the three step-2084 reports above with `step2084-ledger.jsonl`, each expecting the "With §F3" column. A1 to A7 and tables B and C are unchanged. C is unchanged because `validation_logic.py` does not change.

### F3.7 What stays open (#2502 item 1 is now partly done)

- **Closed in S1:** a review-shaped JSON finding, or an unreadable review candidate, hidden by a forged fence boundary can no longer make `effective_verdict`, and so REQ-W-08 or the S2a authority, return `approve`. That holds whether it sits in a non-vendor section, a forged `SKIPPED` section, or a swallowed real section. REQ-W-08 is no longer looser than the pre-S1 header gate on this input.
- **Still open, owned by #2502 item 1, before S2a:**
  1. **Hidden prose.** A **prose** `request_changes`, with no JSON finding, that a forged boundary moves out of its vendor section is still missed. The cross-check sees JSON only. This is pre-existing and **not** a widening: `aggregate` uses the same splitter, so the header also says `approve`, and the pre-S1 gate passed it too. It matters most once S2a makes this the authority rule.
  2. **Fence-balance fail-closed** in `_split_sections` / `aggregate_verdicts` (`review-inconsistent` on unbalanced fence toggles). That fixes item 1 at the source, closes the prose residual, and corrects the header record.
  3. The `aggregate_verdicts` half of item 1. `process` ratchets the header over JSON already, so only the prose half is live there.
- **Diagnostic gap, accepted:** a hidden finding that is ledgered passes, as in `process`, and is not listed in `dispositioned`. REQ-W-08's PASS detail can therefore under-count dispositions on a forged report. No gate decision depends on that count.
- The worker should update #2502's body to mark item 1 as "JSON half fixed in #2084 S1 (§F3); prose half and fence-balance remain", and should record the step-2084 CWE-20 ledger line as `fixed` once the code lands. The ledger is append-only, so this is a new line. The `filed:#2502` line already resolves, so the new line changes no verdict. It corrects the record. Note that both lines share the `(second_review_logic.py, cwe-20)` key, which is the F1/#2503 collision the evaluator's condition 2 names.

### F3.8 Tests

All new tests are appended. The finding used is `_HIDDEN = {"severity": "high", "file": "app/db.py", "cwe": "CWE-89", "finding": "SQL injection"}`. The forged vendor output is `evil(pre) = pre + "\n```\n## Notes\n" + json.dumps({"verdict": "request_changes", "findings": [_HIDDEN]})`, placed as the **body** of a normal runner-format agy section (`_section`/`_HEADER`). The runner's own closing fence follows it.

**`tests/oversight/test_second_review_logic.py`:**

- **F3-T1, the codex repro, parametrized** over `pre` ∈ {`'{"verdict": "approve", "findings": []}'`, `'Looks good overall; approve.\n{"verdict": "approve", "findings": []}'`, `'LGTM, approve.'`} × header ∈ {`request_changes`, `approve`}, with `resolved=frozenset()`.
  - Precondition: some element of `second_review_logic._split_sections(report)` has first line `Notes`. This proves the fence escaped, so the test cannot pass for the wrong reason.
  - Precondition: with step 11a monkeypatched out (`_ev_cross_check` returning `{"verdict": "approve", "new_blocking": []}`), the result is `approve`. This proves the per-section path alone is fooled.
  - Expect `verdict == "request_changes"`, `reason == "cross-check-blocking"`, `header_verdict == header`, `vendors == {"agy": {"status": "approve", "parsed_from": <"json" for the first pre, "prose" for the others>, "reason": "ok"}}`, `new_blocking == [{"vendor": "report", "fingerprint": fp, "fp8": sha256(fp)[:8], "severity": "high", "summary": "SQL injection"}]` with `fp = _vl.fingerprint(_HIDDEN)`, `dispositioned == []`, `nonblocking_count == 0`.
- **F3-T2, the #2502 item 1 variant.** The agy body is `'{"verdict": "approve", "findings": []}\n```\n## codex — SKIPPED'`, followed by a real `codex — Adversarial Security Probe (reserve)` section holding `{"verdict": "request_changes", "findings": [_HIDDEN]}`. The header is `request_changes`. Expect `request_changes` / `cross-check-blocking`, `"codex" not in vendors`, and the one `report` entry for `_HIDDEN`.
- **F3-T3, an unreadable candidate outside the vendor sections.** The forged tail is `'## Notes\n{"verdict": "request_changes", "findings": ['` (truncated). Expect `request_changes` / `cross-check-blocking`, and `new_blocking == [{"vendor": "report", "fingerprint": None, "fp8": None, "severity": "blocking", "summary": "synthetic:extraction-error"}]`.
- **F3-T4, the cross-check honours `resolved`.** This is F3-T1's first case with header `request_changes`, and `resolved = load_resolved(<tmp ledger: {"files": ["app/db.py"], "class": "CWE-89", "disposition": "filed:#9"}>)`. Expect `approve` / `recomputed-approve`, `new_blocking == []`, `dispositioned == []`.
- **F3-T5, per-section fields survive a cross-check fail.** The agy JSON is `{"verdict": "request_changes", "findings": [_HIGH, _MEDIUM]}` with `_HIGH` ledgered (`filed:#7`). The forged tail holds `{"verdict": "request_changes", "findings": [_HIGH_B, _LOW]}`. Expect `request_changes` / `cross-check-blocking`. Expect `new_blocking` to be exactly one entry, `vendor == "report"` for `_HIGH_B`. Expect `dispositioned` to be exactly one entry, `vendor == "agy"` for `_HIGH`, and `nonblocking_count == 1` (the agy `_MEDIUM` only; the cross-check's count would be 2).
- **F3-T6, `strict_empty=False` pin.** A report whose only vendor section is prose `"LGTM, no issues"`. With header `approve` expect `approve` / `ok`. With header `request_changes` expect `approve` / `recomputed-approve`. Both have `new_blocking == []`. Also assert `_ev_cross_check(report, frozenset())["verdict"] == "approve"`.
- **F3-T7, only tightens, parametrized.** The `_HIDDEN` tail is added to each case, and the result must be the case's own non-cross-check outcome:
  - agy `{"verdict": "error", "findings": []}` → `error` / `vendor-error:agy`;
  - agy verdict-less `{"findings": [_MEDIUM]}` → `unparseable` / `verdict-missing:agy`;
  - header `verdict: error` with a clean agy approve → `error` / `header-error`;
  - agy `request_changes` with an unledgered `_HIGH` → `request_changes` / `new-blocking:agy`, with `new_blocking` holding only the `agy` entry and no `report` entry;
  - `required_vendors={"agy", "codex"}` with only agy → `skipped` / `vendor-missing:codex`.
- **F3-T8, the runner's own non-vendor content does not trip it** (pins F3.5). One clean agy approve section, then `## codex — SKIPPED`. Then a `## [ADVISORY] Prompt consumption unverified (#1718)` section with a plain fence holding `{"status": "unverified", "reason": "codex_no_usage_envelope", "prompt_ceiling_bytes": 400000}`, and a second one holding a full `assess_consumption(1000, {}, 6.0)` result serialised with `json.dumps`. Then the SPEC-379 `## [ADVISORY] Full-context request — diff-centric mode (SPEC-379)` block, verbatim from `log_context_advisory`. Header `approve`. Expect `approve` / `ok`, `new_blocking == []`.
- **F3-T9, never raises.** Monkeypatch `_vl.extract_json_objects` with a wrapper that raises `RuntimeError` only when its argument `== report` (the whole text) and otherwise delegates. Expect `error` / `recompute-failed:RuntimeError`.
- **F3-T10, CLI.** `main(["effective", "--file", <F3-T1 report>, "--ledger", "-"])` returns 0 and prints one JSON line with `reason == "cross-check-blocking"`.
- **F3-T11, closed sets (S1-branch test edit, in scope as in F2.6).** Add `cross-check-blocking` to `_EV_TOP_RE`'s top-level alternatives. In `_assert_schema`, add `assert entry["vendor"] in ("agy", "codex", "report")`. Every F3 test calls `_assert_schema`.

**`tests/automation/test_pr_readiness.py`:**

- **F3-T12, REQ-W-08 fails on the repro.** `step1-<ts>.md` is F3-T1's first case with header `request_changes`, plus an empty `step1-ledger.jsonl`. `_check_second_review(tmp_path, 1, "HIGH")` FAILs. The detail contains `header='request_changes' effective=request_changes reason=cross-check-blocking` and `report:<fp8>:high`, with `<fp8>` computed in the test. It does not contain `SQL injection` (CWE-117 rule, §4.3). Repeat with header `approve`.

**Expected mutant kills:**

| Mutant | Killed by |
|---|---|
| Step 11a deleted | F3-T1, F3-T2, F3-T3, F3-T12 |
| Cross-check run on a section body, or on the text after the header region, instead of `report_text` | F3-T1 (the finding is outside every vendor section) and F3-T2 |
| `resolved` replaced by `frozenset()` in the cross-check | F3-T4, and existing test 5 (its ledgered `_HIGH` is in the agy section, so the cross-check would block it) |
| `strict_empty=True` | F3-T6, and existing test 10 |
| Step 11a run before step 11, or for every aggregate | F3-T7 (each case keeps its own verdict and reason) |
| Returned verdict `error` or `unparseable` instead of `request_changes`; reason string changed | F3-T1 (exact `verdict` and `reason`) |
| Entries attributed to `agy`/`codex`, or `new_blocking` left as the per-section list | F3-T1 (exact `new_blocking`), F3-T11 |
| `dispositioned` / `nonblocking_count` taken from the cross-check | F3-T5 |
| `vendors` cleared or rebuilt | F3-T1 (exact `vendors`) |
| `header_verdict` dropped | F3-T1 (parametrized header) |
| Exception in the cross-check escapes | F3-T9 |
| `cross["verdict"] != "approve"` → `cross["verdict"] == "request_changes"` | **Equivalent** under `strict_empty=False` (the core returns only `approve` or `request_changes` then). Record it as an equivalent mutant. Do not add a test for it. |

### F3.9 Files touched by the amendment

`scripts/oversight/second_review_logic.py` (`_ev_cross_check`, step 11a, the rule-6 docstring line), `tests/oversight/test_second_review_logic.py` (F3-T1 to F3-T11), and `tests/automation/test_pr_readiness.py` (F3-T12). All are already in §7, and no new file is added. The worker appends the re-entry coder brief to `prompts/scripts/oversight/second_review_logic.v2084.md`. The ADR gains one residual-risk bullet (below), which is not code.

### F3.10 Startup-gap recovery and affected sign-offs

- **Should this have been settled in the initial TD?** **Yes.** R-6 already recorded that `process` extracts from the whole file while `effective_verdict` reads sections. The S1 security review raised the forgeable splitter as a SHOULD_FIX (#2502 item 1), and the §2.5 claim "approve … only when every vendor's status is approve" never stated that the vendor set could be forged. The worker should annotate #2084 with a `startup-artifact-gap` note that cites this section.
- **Affected sign-offs.** This changes the contract of behaviour already built and reviewed in S1:
  - **Must re-review against §F3:** the code-review, security, reliability and unit-test sign-offs on `second_review_logic.py` (`effective_verdict`) and `tests/oversight/test_second_review_logic.py`. Their approval of the `approve` path is orphaned.
  - **The S1 FINAL second review must be re-run** on the full range, because `effective_verdict` changes.
  - **Stand:** the sign-offs on `validation_logic.py` (including §F2) and on `pr_readiness.py`. Their code does not change. `test_pr_readiness.py` gains F3-T12, and no existing assertion changes.
  - **Stand:** ADR-2357 S1a to S1c and #2014 S1a. They do not call `effective_verdict`, and the live corpus shows 0 changed outcomes.

### F3.11 Architect review requested (iteration 3)

Please confirm **Q-3 (R-13)**: AD-1 rule 4 gains a stricter condition, namely that `approve` also requires the whole-report core recompute, with the same `resolved` and `strict_empty=False`, to approve. AD-1's "one rule" holds, because it is the same core, and no new parser is written, because `extract_json_objects` already exists. Please also confirm three choices:
- the `"report"` vendor attribution;
- `request_changes` rather than `error` as the failure class;
- leaving the prose half of #2502 item 1 open for #2502 (F3.7), which is not a widening against the pre-S1 gate.

The ADR's residual-risk list gains one bullet. Please amend AD-1 rule 4's text, or record R-13 as the governing clarification, as you prefer.

RISK: HIGH
CONFIDENCE: HIGH (prototype-checked: 0 of 530 live reports change outcome, all five acceptance reports stay approve, 738 existing tests pass unedited, and the repro and the #2502 variant both flip to request_changes)

## Human Review Required (§F3)
- **What:** `effective_verdict`, the shared rule behind REQ-W-08 and later the S2a authority, now approves only if a whole-report recompute over every JSON block in the report also approves. This closes a fence-forgery hole that made S1 looser than the header gate it replaces.
- **Why HIGH:** it changes a hard gate's approve path. It is stricter only.
- **Watch:**
  - F3.7: the prose half of #2502 item 1 stays open until #2502 lands, which must be before S2a;
  - F3.2: a hidden but ledgered finding passes, as it does in `process`, and is not listed in `dispositioned`;
  - F3.8: the equivalent mutant.
- **Classification:** `additive` (stricter only; one new reason token; no new interface).

## Architect review (2026-12-03, iteration 3: §F3)

**Verdict: APPROVED, with three binding additions (A-3, A-4, A-5).** They override §F3 where they conflict. Coding may start on §F3 as amended here.

**Q-3 (R-13): confirmed. I record it as conformance to AD-1 rule 4, not as a new rule.** AD-1 rule 4 already says that the `request_changes` → `approve` upgrade "requires every blocking finding **in the report** to be dispositioned". The S1 code as built checked every blocking finding *in the sections the splitter returned*. That is a narrower set, and the codex finding showed that reviewer output controls the difference. So the code at `95235846a` did not meet the ADR's own text, and step 11a brings it back into line. The ADR's rule 4 gains one clarifying sentence that names the whole-report recompute (ADR edit, same date). "One rule" holds. Step 11a calls the same core with the same `resolved` through the existing extractor, so there is no third copy and no new parser. The invariant this gives, *effective `approve` ⇒ `process` over the same report with the same ledger would be `approve`*, is the right one. It is exactly the property REQ-W-08 had before S1, now with ledger awareness on top. That is what the evaluator's condition 1 asked for.

**I reproduced it independently,** with a throwaway probe against the code at `95235846a` and the four forms below. Header `request_changes`, `resolved=frozenset()`:

| Forged agy body | `effective_verdict` today | whole-report core (step 11a) | `aggregate` |
|---|---|---|---|
| approve JSON, then a closing fence, `## Notes`, and a high JSON finding | approve / recomputed-approve | request_changes | approve |
| same, plus a re-opening `` ```json `` line at the end, so the fences **balance** | approve / recomputed-approve | request_changes | approve |
| approve JSON, then a closing fence, `## Notes`, and a prose `REQUEST CHANGES` | approve / recomputed-approve | approve | approve |
| same, with the fences balanced | approve / recomputed-approve | approve | approve |

Rows 1 and 2 confirm that the cross-check closes the JSON half whatever the fence parity is. Rows 3 and 4 confirm the prose residual, and that `aggregate` misses it as well, so it is not a widening.

**The three choices:**
- **`"report"` attribution: confirmed.** Every other attribution would name a vendor on the strength of a boundary that is known to be forged. `pr_readiness._render_new_blocking` formats `vendor` with no closed set, so REQ-W-08 renders `report:<fp8>:high` with no code change. That attribution is itself a signal to the human that the structure was forged. Risk: a later consumer (S2a, the evaluator follow-up) treats `vendor` as `agy|codex` and drops or misfiles the entry. A-4 closes that.
- **`request_changes`, not `error`: confirmed.** The content is a real blocking finding, or the core's own `extraction-error` synthetic, which the core already classes as `request_changes`. Using `error` would make step 11a disagree with `process` on the same input, which breaks the invariant above. It would also send the worker to "re-run the review" when the right action is "address or disposition the finding". Both classes fail closed for every caller (`_SECOND_REVIEW_PASSING == {"approve"}`), so the choice affects routing, not safety. What could still go wrong: a hidden finding that the worker then ledgers as `filed:#N` passes, as in `process`. That is the F1/#2503 residual, already accepted under `2084 A`, and it is not widened here.
- **Leaving the prose half to #2502: confirmed, but #2502's proposed fix is insufficient (A-5).** It is not a widening against the pre-S1 gate (table rows 3 and 4: the header gate passed it too). The ADR already requires #2502 to land before S2a, and A-5 makes that a tracked edge.

**Checked and correct, with what could still go wrong:**
- **Placement (F3.3).** Step 11a runs only on an `approve` from step 11, so it can only turn `approve` into `request_changes`. It never masks a more specific `error`/`skipped`/`unparseable` reason. Risk: a coder hoists it above step 11 "for clarity". F3-T7 catches that.
- **`strict_empty=False` (F3.2).** This is correct. Emptiness is owned by the header floor (`process --strict-empty` writes `error`, which rule 1 passes through unchanged) and by J4 per section. With `True`, a prose-only approve fails with an empty `new_blocking`, which is a `request_changes` that has no basis and that the worker cannot act on. F3-T6 pins this.
- **Per-section `dispositioned`/`nonblocking_count` (F3.2, F3.7).** This is correct. Merging the cross-check's counts would double-count every in-section finding. The diagnostic gap, where a hidden and ledgered finding is not listed, is accepted. No gate reads that list.
- **A false-fail class, accepted.** `_scan` walks braces across the whole text. A stray `{` or `"` in one vendor's prose can, rarely, form a span across sections that does not parse. The residue check then turns that into `report:synthetic:extraction-error`. On such a report, step 11a removes the `recomputed-approve` upgrade. That is consistent with the invariant: `process` runs the same whole-file scan, so the header already said `request_changes` and the pre-S1 gate also failed it. The live corpus has 0 cases (F3.6). The coder must **not** "fix" this by scanning sections separately. That is exactly the mutant F3.8 row 2 kills.
- **The equivalent mutant (F3.8, last row).** I confirmed it from the core: with `strict_empty=False`, `compute_verdict_from_set` returns only `approve` or `request_changes`. Record it as equivalent, as stated.
- **F3.10 affected sign-offs and startup-gap: confirmed as written.** I add one item. The **architect** approval of §2.5 at iteration 1 is also orphaned for the approve path, and this ruling replaces it.

**A-3 (binding): add the balanced-fence form to the tests.** F3-T1 gains a fourth `pre` shape: the first `pre`, followed by the forged tail, followed by a final line `` ```json ``, so the fence toggles balance. It uses the same expectations and both headers. Its precondition is the same: a `Notes` section exists, and with `_ev_cross_check` patched out the result is `approve`. This pins that step 11a never depends on fence parity. It also stops anyone from later "simplifying" step 11a into a fence-parity check once #2502 lands. Add the same balanced form as a second case to F3-T12 (REQ-W-08).

**A-4 (binding): `"report"` is part of the AD-1 output contract.** The ADR's AD-1 output schema now lists `vendor` as `agy | codex | report` (ADR edit, same date). Every consumer of `new_blocking` must accept `report` and must never filter entries by vendor before judging pass or fail. The consumers are S2a's `classify_run`/G1c, the evaluator follow-up, and #2073 on re-adoption. TD-2084-S2a must state this, and must include one test where a `report` entry blocks the authority. This changes no S1 code. S1's `_assert_schema` change (F3-T11) already covers it.

**A-5 (binding): #2502's scope must change before it is built.** Rows 2 and 4 of the table above show that **fence-balance fail-closed does not close the prose half.** An attacker who adds a re-opening fence after the forged heading leaves every fence balanced. The runner's own closing fence then pairs with it. The real fix is at the producer. `run_second_review.sh` must write each vendor's output inside a delimiter that the output cannot contain: either a fence longer than the longest backtick run in the output (CommonMark rule), or a per-run nonce marker. `_split_sections` must then honour that delimiter, and treat any reviewer output that contains it as `review-inconsistent`. The worker must:
1. update #2502's body: item 1's JSON half is fixed in #2084 S1 (§F3). The prose half remains open. The fix is an unforgeable producer delimiter, not fence-balance counting. The balanced-fence repro (row 4) must be in #2502's acceptance tests;
2. add a `blocked_by` edge from the S2a work item to #2502 through `bootstrap/edit_issue_edges.sh`, if one does not already exist. That makes "lands before S2a" mechanical rather than prose.

Changing #2502's producer touches `run_second_review.sh`, which writes the report. It needs its own design pass. I am not ruling on that design here.

**Product boundary: none newly opened.** The only user-visible change is that a review report with forged structure now fails REQ-W-08 with `cross-check-blocking`, where it used to pass. It is stricter only. There is no cost, retention, topology or operational change, and 0 of 530 live reports change outcome. Ruling `2084 A` already directed the fail-closed fix to S1's gate.

**Startup-gap: confirmed.** The worker annotates #2084 with the `startup-artifact-gap` note, as F3.10 says. The ADR edits below are the artifact update.

RISK: HIGH (approve path of a hard gate). CONFIDENCE: HIGH. I independently reproduced the unbalanced and balanced forms against the code at `95235846a`, and confirmed the core's verdict domain under `strict_empty=False`.
