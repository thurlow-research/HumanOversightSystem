# Prompt Artifact — an allowlist comment no longer hides a key with a known format (#2747 part 2, slice S4)

| Field | Value |
|---|---|
| **Generated file** | `scripts/oversight/gates/secret_scan.sh`, `scripts/oversight/gates/secret_scan_input.py`, `scripts/oversight/secret_scan_logic.py`, `docs/OVERSIGHT-RUNBOOK.md`, `tests/oversight/test_secret_scan_input.py`, and one line in each of `tests/automation/test_review_worktree.py`, `tests/oversight/test_gate_diff_parity.py`, `tests/oversight/test_scan_gates_empty_args.py`, `tests/oversight/test_secret_scan_validator_artifact.py`, `tests/oversight/test_vendor_invoke_codex_pin_hardening.py` |
| **Description** | The plain-text pass of the secret scan ignores allowlist comments. A human-approved exceptions list, read from git, is the way out. |
| **Date** | 2027-01-01 |
| **Model** | claude-opus-5-6 |
| **Risk level** | HIGH (protected gate files) |
| **Human review status** | Pending |

---

## Prompt

The worker (top-level session) proposed rulings on thirteen points that the merged design left open. The architect accepted
twelve, changed one and added eleven rules. The worker then dispatched two `coder` runs and `unit-test` with this brief. The
design document is not changed in this slice.

~~~
Issue #2747 part 2, slice S4 (an `allowlist` comment no longer hides a key with a known format; exceptions list).
Branch worker-2747-allowlist-exceptions-s4-270101062001-1877017, checked out at origin/main bd82d88b543c2c997b902be11bfa417f5d4c2b77. Tier HIGH: protected gate files.
Do not commit, switch branches, stash, or use git checkout/restore/reset in the repo. No GitHub writes. Never call a
vendor CLI (agy, codex, claude). Do not touch .claude/agents/**, prompts/**, .github/**, or the design document.

SPEC: docs/v0.7.0/TECHNICAL-DESIGN-2747-gate-input.md (revision 7): section 2.5 (exact; follow it), section 5 "S4" (tests),
section 4 (S4 row), and 2.3 for how the collector, the two passes and the report work. Read them first. Build S4 only.
The rule: input the gate did not read is a failure or NOT CHECKED, never a pass. Default to failure. Smallest change
that does it. Refuse input rather than hide or rewrite it. Shell must parse and run on bash 3.2 (set -u is on). Python must
run on 3.9, standard library only, run with `python3 -I`.

NOTE N5 (#2747, binding; wins over the sentence in 2.5): the message about the exceptions list appears if a plain-text finding
stays, and also if an entry excused the plain-text finding but the normal pass still reports that input.

RULINGS: see .claudetmp/2747s4/rulings.md once it exists; they win over the design where they differ.

MEASURED at the base: with the new option on all tracked files, exactly 5 more files have findings (the 5 below). An exceptions
file with comments and id lines gives no finding in the normal pass.

FILES (nobody edits a file outside their own list)
coder A (keys): tests/automation/test_review_worktree.py, tests/oversight/{test_gate_diff_parity,test_scan_gates_empty_args,
  test_secret_scan_validator_artifact,test_vendor_invoke_codex_pin_hardening}.py: only build the fake key at run time.
coder B (gate): scripts/oversight/gates/secret_scan.sh, scripts/oversight/gates/secret_scan_input.py,
  scripts/oversight/secret_scan_logic.py, docs/OVERSIGHT-RUNBOOK.md (short, for a user); SCRIPTS-INDEX.md only if
  scripts/framework/regen_all.sh changes it.
unit-test: tests/oversight/test_secret_scan_input.py: every row of the S4 table in section 5, note N5, and each ruling.

NOT IN S4: every point of #2772 except 16 and 18 for keys with a known format; #2757; #2770; the base-commit work; creating
contract/secret-scan-exceptions.txt (it doesn't exist until someone needs an entry).

Tools: scripts/oversight/.venv/bin/python -m pytest -q <file>, never without a file name; black and flake8 at line length 100;
shellcheck. bash 3.2 parse: docker run --rm -i bash:3.2 bash -n < file. Build fake keys at run time. Scratch goes in mktemp -d
and is removed (test temp files too: the suite fails on leaks). Environment probes only with env -i and fake values: this
session holds real tokens. At most 4 processes at once, each with its own TMPDIR and HOS_TMP_DIR; every command under about a
minute, and independent ones side by side. Finish everything before you reply.
~~~

### Proposals (the numbers P1 to P13 in the rulings)

~~~
P1. A path outside the top of the repository gets its typed name in inputs.json (Collector.working, name=as_given). From a
    subfolder, `link/file` behind a link that leads outside can then equal a listed path. Proposal: only a path that
    relative() placed inside the top can be excused.
P2. The list is read, and a bad list is exit 2, in every run with a repository, also when nothing needs an exception, and also
    without detect-secrets. Is the list read before or after collecting? Proposal: before; once, in Collector.__init__ or main.
P3. --diff A..B and --step: the list comes from the checked-out HEAD, not from B. As the design says. Confirm.
P4. Link entries: the id is the blob id of the link's text. The same path and bytes as a file or as a link share one entry. A link
    with 'pragma:' stays refused even if excused. Confirm.
P5. Row logic in _filter_inputs: a raw finding of an excused input goes to a separate "excused" list that is always printed (place,
    type, "listed in contract/secret-scan-exceptions.txt"), unless the same place and type stays in kept. Exit 0 if nothing is kept.
    How does the final OK line count it? Proposal: "(n suppressed, m excused)".
P6. When does the N5 message appear if typed reports the same input for another reason (a password in an excused file)? By N5's
    words it appears then too. Proposal: yes, per input: excused raw finding and any kept finding of that input.
    It should not appear when only typed findings of inputs without a raw finding stay.
P7. Dedup in Collector.add: key = (path, kind, content), so `excused` is the same for both copies; a raised source change
    (git object -> working copy) needs nothing. Confirm.
P8. `git rev-parse --show-object-format`: an old git fails or prints an odd answer; the design says exit 2. Call it only when the list
    exists, so that a repository without a list doesn't depend on it. OK?
P9. Duplicate entries, entries for paths that don't exist, and entries nobody uses: accepted silently, as the design is silent.
    Or print unused entries? Proposal: silent.
P10. Case-insensitive file systems and Unicode forms: compared as bytes, a mismatch only adds findings. Nothing to do.
P11. The list file itself is scanned like any input; could an entry excuse the list file itself? Its own id would have to be inside it, so no.
P12. inputs.json entry without an `excused` key or with a non-boolean: exit 2 rather than default to False?
P13. A large tree: `ls-tree -r -z --full-tree HEAD` runs once per scan. Index list is already in Collector.index for --staged. OK?
~~~

### Rulings

~~~
# S4 rulings (architect, final). These win over the design where they differ.

Probed with git 2.53.0 and detect-secrets 1.5.0 in scratch repositories.

## Points P1 to P13

**P1 ACCEPTED.** Only a path that `relative()` placed inside the top can be excused. `working` passes that fact to `add`;
a name taken from `given` is never looked up. Git objects are always inside. See A3 for duplicates.

**P2 ACCEPTED.** Read once, in `Collector.__init__`, straight after `read_index`, so before anything is collected. `Collector`
gets a `staged` argument. A bad list is collector exit 2 (gate exit 1) in every run that starts the collector with a repository,
also with no finding, with nothing to scan, and without detect-secrets. A suspended gate and the runner's empty changeset end
earlier, as today.

**P3 ACCEPTED.** `--staged`: the index. Every other selector: the checked-out `HEAD`, also for a range that ends elsewhere.

**P4 ACCEPTED.** Link: id of the original bytes of its text. Link and file with the same path and bytes share an entry. The
`pragma:` refusal stays and has no exception. Reason: the normal pass still honours the comment.

**P5 ACCEPTED, with this exact logic.** In `_filter_inputs`, after `partition_findings`: a finding in `found` goes to `excused`
if `scan == "raw"` and the input's `excused` is true, else to `kept`. Never for `typed`. `hidden` is unchanged.
Print excused rows always, unless the same row (path, source, line, type) is in `kept`. Print them after the suppressed ones and
before any pass or fail line. Only `kept` decides the exit code. OK line, in this order, each part only if not zero:
`OK: no secrets detected (1 suppressed, 2 excused)`. With nothing excused the output is as today.

**P6 ACCEPTED.** Per input number (not per path): print the message if (a) any `raw` finding is kept, or (b) an input has both an
excused `raw` finding and a kept finding. Decide (b) from the findings before rows are removed as duplicates. Typed findings of
inputs without a raw finding: no message.

**P7 CHANGED.** The key stays, but `excused` is not always equal for both copies: an outside file can have the same name and bytes
as an inside one. See A3.

**P8 ACCEPTED.** Call it only if the list exists. Accept exactly `sha1\n` or `sha256\n`. An unknown option is echoed with exit 0
(tested), so the answer must be checked, not the status alone.

**P9 ACCEPTED.** Silent for duplicates, missing paths and unused entries.

**P10 ACCEPTED.** Bytes only. Nothing to do.

**P11 ACCEPTED, no code; the reason is different.** `HEAD`'s list can name the id of a later version of the list on disk. That is
harmless: a human approved that entry, and it ends when the new version is committed.

**P12 ACCEPTED.** Before the loop, check every input: `excused` must be there and be a `bool`, else raise (exit 2).

**P13 ACCEPTED.** `--staged` uses `Collector.index`, without a second `ls-files`. Else `ls-tree -r -z --full-tree HEAD`, once.

## Added rules

**A1. The raw marker must prove that the new option works.** detect-secrets accepts a `--disable-filter` name that doesn't exist
with exit 0 and says nothing (tested). After a typing error or a rename, comments would hide keys again and the gate would pass.
So `raw/marker.txt` gets the comment; `typed/marker.txt` stays as it is:

    b"x " + marker + b"  # pragma: allow" + b"list secret\nx\n"

The last line `x` is needed. Without it detect-secrets reads the line as INI and finds the key even with the filter on (tested).
With it: not reported without the option, reported on line 1 with it. A missing marker is already exit 2. Test: a detect-secrets
stub that drops the new option gives exit 1 and no pass, on clean input.

**A2. Arguments of the raw pass,** in this order; the typed pass doesn't change:

    --disable-plugin Base64HighEntropyString --disable-plugin HexHighEntropyString \
    --disable-plugin KeywordDetector \
    --disable-filter detect_secrets.filters.heuristic.is_indirect_reference \
    --disable-filter detect_secrets.filters.allowlist.is_line_allowlisted raw

**A3. Duplicates.** When `add` meets a known key: `entry["excused"] = entry["excused"] and excused`. So an outside copy can only
take an excuse away.

**A4. Computing the id.** Of the original `data`, before the link's line breaks are replaced:
`hashlib.new(fmt, b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()`. Without `usedforsecurity=False`, bandit
can report SHA-1 as HIGH and our own gate blocks it. Only compute it when the list has entries.

**A5. Finding the list.** Path: `contract/secret-scan-exceptions.txt`.
- Not `--staged`: run `rev-parse --verify --quiet HEAD^{commit}` through `git_popen`. Status 1: no exceptions. Any other status
  except 0: `Failed`. (A damaged `HEAD` ref also gives 1, tested. That only adds findings.)
- Parse every `ls-tree` record strictly: mode, type, id, tab, path; the output ends in NUL; else `Failed`.
- Take all entries at the path and all below `path + b"/"`. None: no exceptions. Exactly one, at the path itself, stage 0, mode
  `100644` or `100755`: read it. Anything else: `Failed`.
- Read it with `git("cat-file", "blob", oid)`. Any failure is exit 2. A list added with `git add -N` may fail here: correct.

**A6. Parsing.** A NUL anywhere: `Failed`. Split at `b"\n"`. Each line, comments too: a final `\r` is `Failed`. Then skip empty
lines and lines that start with `#`. Else `fullmatch` of `([0-9a-f]{N}) (.+)`, N being 40 or 64 by the format. A last line
without a line feed counts as a line. A byte order mark can't be parsed. Look up the pair (id, path) in a set, as bytes.

**A7. Never print a line of the list,** only its number: it can hold anything.

**A8. What "known format" includes.** The raw pass also finds a password inside a URL (user name, colon, password and @ before the host). With a comment that
passes today and fails from S4 (tested). Correct by the design; don't disable that detector. The runbook must say it.

**A9. An existing test loses its force.** `test_nul_does_not_make_an_allowlist_comment` uses an AWS key, which the raw pass now
finds anyway, so it no longer guards the `Nu` copy. Keep it, and add the same two comments with a password in `a.py`, for example
an assignment of a made-up password (built at run time): found through `Nu` only (tested).

**A10. Tests must fail for the right reason.** Bad-list cases use clean input and assert the message of the list, because a merge
conflict or a link can fail the gate by itself. "Without detect-secrets: fails" needs text that a `grep` pattern matches.
"With `--all`" needs a listed file type, such as `.py` with the comment. Also test: P1 (a file outside, reached from a subfolder
through a link, with the name and bytes of an entry), P5 (same row in both passes: kept, not listed as excused), P6 (b) and its
negative, and P12.

**A11. The same key twice in one file is reported once by each pass,** and the two can name different lines (tested: 1 and 3).
Display only. Don't try to match lines between passes. The comment must be on every line with the key, and the message says so.

No conflict found with the other existing tests. The link tests with `pragma:` stay as they are.

## Messages

Collector, through `Failed`; `<where>` is `the index` or `HEAD`:

    contract/secret-scan-exceptions.txt in <where> is not a regular file, or has a merge conflict
    contract/secret-scan-exceptions.txt in <where> holds a NUL
    contract/secret-scan-exceptions.txt in <where>: line <n> cannot be read; it must be '<git blob id> <path>'
    git names no known object format

Report, excused findings (the `—` as in the other rows):

      <n> finding(s) excused by contract/secret-scan-exceptions.txt:
        <place> — <type>

Report, way out. Printed after the list of kept findings:

      Remove a real key and revoke it. An allowlist comment does not excuse a key with a known format.
      If it is a fake key that must stay, a human has to approve this line in contract/secret-scan-exceptions.txt:
        <git blob id> <path from the top of the repository>
      `git ls-files -s -- <file>` prints the id of a staged file. Stage the entry for --staged, or commit it for
      every other selector; an entry that is only on disk has no effect. If the normal pass reads the file too,
      each line with the key also needs the comment `pragma: allowlist secret`.

The angle brackets in the last block are literal text. The final `GATE PASS` and `GATE FAIL` lines don't change.

## Runbook (short)

What a comment still excuses (a password or random string) and what it doesn't (a known format, and a password in a URL); the entry
format; how to get the id (`git ls-files -s`, or `git hash-object --no-filters` for a working copy, and one entry for each if they
differ); stage or commit; any edit of the file ends the entry; a key in a `.json` file or in a link's text may have no way out.
~~~

## Round 2: fixes from the first review

Two made-up secrets in the rulings above are put in words, because the new rule reports them in this file.

~~~
1. secret_scan_input.py: the type_check gate must pass. In `read_exceptions`, also refuse a path with more than one entry (agy).
   If the list's blob can't be read, the message names the list and where it was read (reliability). Object-format message:
   `git names no known object format; update git`.
2. secret_scan_logic.py: if the plain-text marker is missing, the message also says that the allowlist filter may still be on.
   _WAY_OUT, one more sentence after the format line: an entry covers the whole file, also a key that isn't listed above, so read
   the whole file before approving it (security F2: detect-secrets stops a second way of reading a file once the first finds something).
3. docs/OVERSIGHT-RUNBOOK.md:
   - "Without detect-secrets, entries excuse nothing; a list that can't be read still fails."
   - An entry covers the whole file, also keys that the report doesn't list; the approver must read the file.
   - Limit (security F1; main is the same): some known formats are found only in a certain form. An AWS secret access key without
     quotes is missed if any comment follows it on the line.
4. tests: a case for each new guard and message in 1 and 2.
~~~
