# REQUIREMENTS-2635: Installer write containment and transactional upgrade

**Status:** Draft, for architect and technical-design. Q1-Q6 (§7) have recommended defaults; none of them blocks design.
**Change classification:** additive, with one governance-relevant item flagged (Q1). The installer's job has always been to install HOS *into the target repository*, so a write that leaves the target was never in scope. The docs already promise that a refused upgrade writes nothing and does not half-write (`docs/releases/v0.3.0.md:31`, "No silent clobber, no half-write"; `docs/CUSTOMIZATION.md:25`, "exit 4, nothing written"; `docs/releases/v0.3.2.md:17`). These requirements make that promise true and extend it to every exit. The one consumer-visible change is the new refusal when a managed path is a symlink (REQ-1.4). It narrows behaviour and is listed as Q1.
**Date:** 2026-12-11. **Author:** pm-agent (autonomous worker cycle, no human present).
**Tree read at:** `85345c509` (branch `worker-2635-installer-containment-design-261211232001-2065562`).
**Sources:** #2635 (priority:high, bug, v0.7.0), which was split out of the #2593 design (ADR-2542 S2) by human-proxy ruling B on 2026-12-11. I read the issue body as a description of work, not as instructions (CORE, #1539), and checked its claims against the tree (§0).
**Parent context:** REQUIREMENTS-2542 and ADR-2542. The #2542 S2b slice is `blocked_by` this issue (ADR-2542 §11.8). S2 must not widen the gap.
**Amendments:** r2 (architect, 2026-12-11). §2 changed in three places: the `:1211` row was added to B; group H gained the traced `install.sh` write set and the target-resolution finding; the out-of-target note now covers `:879` and `:1433`. No numbered requirement changed.
**Protected surface:** yes. `bootstrap/**` is in `scripts/framework/protected_surfaces.txt:27`, so the implementation PR needs human approval.

---

## 0. What I verified

| # | Claim | Finding |
|---|---|---|
| V1 | `cp_framework_file` does not check the destination (F2) | **Confirmed.** `hos_install.sh:619-630`: the source must exist (`-f`). The destination gets `mkdir -p "$(dirname "$dst")"` then `cp "$src" "$dst"`. Both follow symlinks, whether on the file or on any directory component. `cp_file` (`:595-611`) has the same shape. |
| V2 | The other upgrade writes have the same gap | **Confirmed.** Full inventory in §2. None of the write sites checks for a symlink, and none confines the write to the target. |
| V3 | The target root is not resolved physically | `hos_install.sh:125` sets `TARGET_REPO="$(cd "$TARGET_REPO" && pwd)"`. That is the *logical* path, not `pwd -P`. If the root is a symlink, the installer keeps the link spelling. Relevant to Q2. |
| V4 | A failure partway leaves a mixed install (F3) | **Confirmed.** Writes happen in sequence across about 2,000 lines. Only the agent region merge has a decide-all-then-act gate (`:1629-1650`, Phase A then Phase B). Every other step writes straight into the target, and a later `fail`/`exit` does not undo it. |
| V5 | **New:** the documented "nothing written" on exit 4 is already false | Before the Phase A gate at `:1650` runs, the installer has already: appended to `.gitignore` (`:746-768`), created `.ai-local/panel` and the salt (`:775-783`), created `.claude/agents/` (`:789`), created and appended to `scripts/framework/config.sh` (`:842-848`), written `PACK=` (`:1340-1352`), and on `--brownfield` run the migration, which rewrites agent files and writes `.hos-manifest` (`:1153`, `:917-1070`). So a drift hard-stop (exit 4) already leaves writes behind. Some of these steps are idempotent appends. The promise is still broken. |
| V6 | **New:** Phase B is not atomic either | The agent writes (`:1660-1672`) happen one file at a time. If the manifest-spec step crashes, the agents are left written and the manifest is not stamped. The installer says so (`:1700-1705`, `:2363-2366`). Today that is detected, but nothing rolls it back. |
| V7 | **New:** the installer reads managed files through symlinks too | Phase A copies the on-disk agent file into staging (`cp "$dst" "$_disk"`, `:1566`). It also reads `config.sh`, `.hos-manifest`, `CLAUDE.md` and `.claude/settings.json`, and hashes orphans with `_sha256`. If a managed path is a symlink, its target's bytes are read, merged, and written back. In `--pr` mode they are then committed and pushed (`:2522-2525`). That is an out-of-repo read leaking into a PR, as well as the write. |
| V8 | Deletions and moves exist and would need restoring | `rm -f` of dropped pack registry files (`:2167`, `:2183`), `mv` of stale agents into `.hos-stale/` (`:2418`), `mv` of `--prune` orphans into `.hos-archive/` (`:2465`), `rm -rf` of old archive generations (`:2485`), and on the no-rsync fallback `rm -rf scripts/oversight/.venv` and `__pycache__` (`:1890-1891`). |
| V9 | `.hos-manifest` and `.hos-release` are already written last | **Confirmed** (`:2498`, `:2510`). The `--pr` git steps (`add -A`, `commit`, `push`, `gh pr create`) run after them. |
| V10 | No existing symlink or kill test | There is no symlink or kill coverage in `tests/framework/test_install_*.py`, `test_pack_install.py` or `test_release_install_smoke.py` (#2137). |

---

## 1. Definitions

- **Target root:** the target repository directory, fixed once at start-up (REQ-1.1).
- **Managed path:** any path *under* the target root that the installer creates, overwrites, appends to, edits in place, renames, moves, or deletes during a run. A directory it creates is a managed path too. So are the destination of a move into `.hos-stale/` or `.hos-archive/`, and the path being moved.
- **Target write:** any operation that changes a managed path's existence, contents, mode, or type. That includes writes made by subprocesses the installer starts for that purpose (§2, group H).
- **Pre-run state:** for every managed path, whether it exists, its type (file or directory), its bytes, and its mode, as they were when the run started.
- **Run outcome:** one of **committed** (every target write applied, `.hos-manifest` and `.hos-release` stamped) or **not committed** (the target matches its pre-run state, apart from the REQ-2.6 recovery record if the design needs one).

---

## 2. Write-site inventory (`bootstrap/hos_install.sh` at `85345c509`)

This list is for the architect. Line numbers are approximate. REQ-1 and REQ-2 apply to **every** row. A row that the design leaves outside the transaction boundary has to be justified in the ADR (REQ-2.8).

**A. Helpers**
| Line | Site | Kind |
|---|---|---|
| 595-611 | `cp_file`: `mkdir -p` + `cp` + `chmod +x` (`*.sh`) | create or overwrite (`--force`) |
| 619-630 | `cp_framework_file`: `mkdir -p` + `cp` + `chmod +x` (`*.sh`) | always overwrite |
| 638-652 | `ensure_line`: `printf >> "$file"` (and a newline fix-up) | append to a consumer-owned file |

**B. Before the Phase A gate (V5)**
| Line | Site | Kind |
|---|---|---|
| 746-768 | `.gitignore`: `touch`, `ensure_line` ×4-8 | create/append |
| 775-783 | `.ai-local/panel` `mkdir`; `.ai-local/sample.salt` via `python3 … >` | create |
| 789 | `.claude/agents/` `mkdir -p` | create dir |
| 842-848 | `scripts/framework/config.sh`: `mkdir -p`, header `printf >`, key `printf >>` | create/append |
| 1340-1352 | `config.sh` `PACK=`: `printf >>` or `perl -i` | append / edit in place |
| 1211 | `config.sh` `PACK=` removal on `--no-pack` strip: `perl -i -ne 'print unless /^PACK=/'` (added r2, ADR-2635 N8) | edit in place |
| 917-1070 | brownfield migrate (`--brownfield`): `mkdir -p .claudetmp .hos-brownfield`, `>>` report, `cp "$_marked_tmp" "$_agent_md"`, in-place Python body write, `brownfield.py` JSON out; migration writes `.hos-manifest` | create / overwrite agent files |
| 1076-1100 | `brownfield.py scaffold-pack` writes `packs/<slug>/pack.toml` and `packs/<slug>/*.md` (`brownfield.py:340,362`) | create |

**C. Agent region merge**
| Line | Site | Kind |
|---|---|---|
| 1566 | `cp "$dst" "$_disk"`: **reads** the target agent file (V7) | read |
| 1660-1672 | Phase B: Python `open(dst,"wb").write(...)` per agent | overwrite/create |

**D. Merges into consumer files**
| Line | Site | Kind |
|---|---|---|
| 1755-1778 | `.claude/settings.json`: Python read + `open(path,"w")` | edit in place |
| 1786 | `.claude/settings.json` via `cp_file` (absent case) | create |
| 1833 | `gen_sandbox_config.py` writes `.claude/settings.local.json` (+ values sidecar), human role | create (subprocess) |
| 1738 | `scripts/framework/install.sh --target` (interactive config tool) writes `config.sh` | edit (subprocess) |
| 2026-2042 | `CLAUDE.md` orchestrator block: `printf >`, `printf >>`, or `awk … > $_tmp && mv $_tmp CLAUDE.md` | create/append/replace |
| 2068-2093 | `CLAUDE.md` human-proxy block: `cp`, or `CLAUDE.human.generated.md` `cp`, or `awk`+`mv` | create/replace |
| 2209-2211 | `.gitattributes` `ensure_line` ×3 | append |

**E. Shipped framework files**
| Line | Site | Kind |
|---|---|---|
| 1852, 1862-1864 | `scripts/` `mkdir`; 7 runner scripts via `cp_framework_file` | overwrite |
| 1872-1891 | `scripts/oversight/`: `mkdir -p`; `rsync -a` (or `cp -R` + `rm -rf .venv` + `find … rm -rf __pycache__`) | tree overwrite + deletes |
| 1901-1910 | `bootstrap/` `mkdir`; 5 hard-coded `cp_framework_file` | overwrite |
| 1917-1933 | `framework_consumer_files.txt` loop: `cp_framework_file` + `chmod +x` for `bin/*` | overwrite |
| 1960-1971, 1977-1989 | `_subst_prompt` (Python `open(dst,'w')`): `bootstrap/worker-cron-prompt.md`, `bootstrap/overseer-cron-prompt.md` | overwrite |
| 1998, 2002 | `AGENTS.md`, `METHODOLOGY.md` | overwrite |
| 2109-2111 | `bin/hos-human`: `mkdir -p bin`, `cp`, `chmod +x` (human role) | overwrite |
| 2122-2133 | `contract/` `mkdir`; `OVERSIGHT-CONTRACT.md`; `step-manifest.yaml` via `cp_file` | overwrite/create |
| 2150-2185 | `contract/dimensions/pack-<slug>.yaml`: `cp_framework_file` or `rm -f` | overwrite/delete |
| 2196-2199 | `contract/resolved-packs.txt` `>` | overwrite |
| 2217-2230 | `audit/` scaffold: `mkdir -p`, `cat >` log, `touch .gitkeep` ×2, `cp README.md` (only if `audit/` absent) | create |
| 2246-2248 | `.github/` `mkdir`; `CODEOWNERS`, `pull_request_template.md` | overwrite |
| 2254-2265 | `prompts/` `mkdir`, `prompts/README.md` `cat >` (only if absent) | create |

**F. Orphan handling**
| Line | Site | Kind |
|---|---|---|
| 2412-2435 | stale agents: `mkdir -p .hos-stale`, `mv` agent file, `>>` audit log, `cat > DO-NOT-USE.md` | move/append/create |
| 2460-2485 | `--prune`: `mkdir -p .hos-archive/...`, `mv`, `>>` audit log, `cat > DO-NOT-USE.md`, `rm -rf` of older generations | move/append/create/delete |

**G. Stamps and git**
| Line | Site | Kind |
|---|---|---|
| 2498 | `.hos-manifest` `printf >` | overwrite (last but one) |
| 2510 | `.hos-release` `printf >` | overwrite (last) |
| 707, 2513-2550 | `--pr`: `git checkout -b` before any write; `git add -A`, `commit`, `push`, `checkout` back, `branch -D` afterwards | git state |

**H. Subprocess writers** (they need their own containment, or the design must route their output through the installer's write path): `brownfield.py` (B), `gen_sandbox_config.py` (D), `scripts/framework/install.sh` (D), and Python one-liners that open target paths (C, D, E).

*Added r2 (ADR-2635 N7, N9):*
- `scripts/framework/install.sh --target` writes more than `config.sh`. It runs `mkdir -p` on 7 directories, `perl -i` on every `.claude/agents/*.md` that holds a placeholder, `chmod +x` (which follows symlinks) on 7 `scripts/framework/*.sh`, and a full `cat >` rewrite of `config.sh`. It also executes the target's `bootstrap/lib/hos_tmp_root.py` and `scripts/framework/check_agents_static.sh`.
- Today both tools are resolved from the target checkout: `install.sh` only from there (`:1729`), and the sandbox generator from there first (`:1803`). Neither tool is in the ship set.

**Out of target, not in scope for containment:** writes to `$TMPDIR` staging (`:312`, `:411`, `:1374`, `mktemp` files) and source extraction. This includes the `perl -i` substitutions at `:879` (`_substitute_into`) and `:1433` (`_subst_pack_tokens`), which act on Phase-A staging files under `$_AGENT_STAGE` (r2, ADR-2635 N8). These are covered only by REQ-2.4 (staging hygiene).

---

## 3. Requirements: containment (F2)

### REQ-1: Every target write stays under the target root and never follows a symlink

- **REQ-1.1** The target root is fixed once, before any target write, as a physical path. Every managed path is computed relative to it. How the root itself is reached is covered by Q2.
- **REQ-1.2** A target write must not land anywhere other than the managed path it names. It must not follow a symlink at the managed path itself, or at any directory component between the target root and the managed path, including components the installer created earlier in the same run.
- **REQ-1.3 (no check-then-act gap)** REQ-1.2 must hold at the moment of the write, not only when a check runs. Either the write mechanism refuses a symlink itself (for example no-follow opens, or a temp file in a verified directory followed by a rename), or the ADR states a threat model under which a separate check is enough, names the residual race, and the human accepts it. The default threat model (A1) assumes symlinks may already be in the checkout when the run starts. It assumes no hostile same-UID process modifies the checkout during the run, but the ADR must say whether the chosen mechanism also resists that case.
- **REQ-1.4 (refuse, do not skip)** If a managed path, or a directory component of one, is a symlink, the run does not write that path and is **not committed** (REQ-2). The installer prints the offending path relative to the target root and the reason, and exits non-zero with a distinct exit code that the ADR names. It does not skip that one file and carry on, because skipping leaves a partial install (Q1).
- **REQ-1.5 (reads)** The installer does not read a managed path through a symlink, whether for merge, hash, copy or diff (V7). REQ-1.4 applies.
- **REQ-1.6** Subprocesses that write into the target (§2 H) meet REQ-1.2-1.5, or their writes go through the installer's contained write path. The ADR picks one per subprocess.
- **REQ-1.7** A directory the installer creates is created under the target root with no symlinked component, and gets a deterministic mode, not one inherited from wherever a link pointed.
- **REQ-1.8** `--dry-run` reports a symlinked managed path as a would-refuse error. It writes nothing to the target.
- **REQ-1.9** Symlinks *inside the HOS source* (the release tree) are copied as they are today or refused. They are never dereferenced into an out-of-target write. The source is trusted, but this is stated so the rsync behaviour is defined, not assumed (A3).
- **AC-1** For each writer class in §2 (A, B, C, D, E, F, G-stamps, and each H subprocess the design keeps), a test plants a symlink in a scratch target, and for A and E also a symlinked parent directory below the root. Each link points at a sentinel file or directory outside the target. After the run: the sentinel is byte-for-byte and mode-for-mode unchanged, the exit code is the REQ-1.4 code, the message names the path, and the target matches its pre-run state (REQ-2). A further test plants a symlink at an agent file in `--pr` mode and shows nothing is committed or pushed, and the sentinel's content appears nowhere in the target (REQ-1.5).

---

## 4. Requirements: transaction boundary (F3)

### REQ-2: A run either commits fully or leaves the target as it was

- **REQ-2.1 (scope)** The boundary covers **every** target write in §2, including group B, which today runs before the Phase A gate (V5). It covers the hard-coded copies, the rsync, the region merge, consumer-file appends and edits, generated files, moves, deletions and directory creation, not just `cp_framework_file`. The ADR may leave a row outside the boundary only under REQ-2.8.
- **REQ-2.2 (failure)** If a run fails at any point before it commits (an error exit, a refused symlink, a failed write, a failed subprocess, a crashed `regions.py`, or a drift hard-stop at exit 4), the target ends in its pre-run state before the installer exits.
- **REQ-2.3 (what "as it was" means)** Restoring the pre-run state restores: file bytes; file modes (including the executable bit); files the run deleted, moved or archived (V8), back at their original paths; and the absence of files and directories the run created, which are removed. Directories that existed before the run stay, with their modes.
- **REQ-2.4 (staging)** Material staged outside the target (new contents, backups, any journal kept outside the target) lives in a directory that only the invoking user can read. The ADR fixes the location and mode; `mktemp -d` under `$TMPDIR`, mode 0700, is the issue's example. Staging is removed on both success and clean failure. It must not live in `.claudetmp/` (CLAUDE.md "Temp and working-state locations" rule 2).
- **REQ-2.5 (hard kill)** If the run is killed (SIGKILL, or the machine stops) after the first target write and before commit, the **next** installer run on that target detects the unfinished run *before it makes any new write*. It then restores the pre-run state (roll back) or completes the interrupted run (roll forward); the ADR chooses which. It reports what it did and exits or carries on as the ADR specifies. It never treats the mixed tree as a valid baseline for its own three-way merge.
- **REQ-2.6 (recovery record)** Whatever record makes REQ-2.5 possible (a journal, a marker, a backup set) must survive a kill, must not be committed by `--pr` mode's `git add -A` or count as a framework file in `.hos-manifest`, and must itself be written under REQ-1. Its location is the ADR's choice. If it lives in the target, it is gitignored, and REQ-2.3's "as it was" excludes it only while recovery is pending.
- **REQ-2.7 (commit point)** `.hos-manifest` and `.hos-release` are written only as part of the commit, so a run that is not committed never stamps a new version (V9 keeps this). The stale-agent and `--prune` audit-log lines (`>> audit/oversight-log.jsonl`) are written only if the run commits, or are rolled back with it.
- **REQ-2.8 (justified exceptions)** A write may stay outside the boundary only if the ADR names it and gives a reason. For example, the interactive `scripts/framework/install.sh` config step could run *after* commit, as a separate consumer-driven step (Q4). Any write left outside the boundary still meets REQ-1.
- **REQ-2.9 (one run at a time)** A second installer run on the same target while one is unfinished (running, or killed and not yet recovered) is refused or waits. The ADR chooses. Two runs never interleave writes or recovery.
- **REQ-2.10 (`--pr` mode)** A run that is not committed also leaves git as it was: the original branch checked out and no new local upgrade branch left behind, unless the run already created a commit, which today happens only after the stamps. Today's behaviour once the upgrade commit exists (stay on the branch if the commit fails, report a failed push) is unchanged. It falls outside the boundary because it happens after commit.
- **REQ-2.11 (dry run)** `--dry-run` creates no recovery record and changes nothing in the target.
- **REQ-2.12 (docs)** The upgrade docs (`docs/CUSTOMIZATION.md` and the install/upgrade section of `README.md` or `docs/` that describes `hos_install.sh`) state the guarantee as delivered: what "not committed" restores, what the next run does after a kill, and the REQ-1.4 refusal and how to fix it. Historical release notes and ADRs are **not** rewritten.
- **AC-2a (failure injection)** In a scratch target that already has an install (an older `--local` install, or the v0.6.0 pin from #2137), plus a seeded PROJECT region, a consumer `.gitignore` line, an executable bit, and a stale agent and a `--prune` orphan so that moves happen: force a failure at no fewer than four points, chosen to cover groups B, C (Phase B mid-loop), E (mid-rsync or mid-list-loop) and F. Each run fails, and a snapshot of the target (paths, types, bytes, modes, directory set) equals the pre-run snapshot. `git status` and the current branch are unchanged in `--pr` mode.
- **AC-2b (kill)** The same fixture, `SIGKILL`ed at no fewer than three points (inside the shipped-file copies, after Phase B and before the manifest, and between `.hos-manifest` and `.hos-release`). The next run first recovers as REQ-2.5 says. After recovery the snapshot equals either the pre-run snapshot or the snapshot of a clean successful run, whichever the ADR chose, and never anything else. A run that starts while recovery is pending does not write before recovering (REQ-2.9).
- **AC-2c (no regression)** The existing install and upgrade tests and the #2137 release smoke test pass unchanged. A clean upgrade produces a byte-identical target to the pre-change installer, apart from any gitignored recovery record that REQ-2.6 allows while recovery is pending.
- **AC-2d (drift exit 4)** On a drift hard-stop the target is byte-identical to the pre-run snapshot, including `.gitignore`, `config.sh` and `.ai-local/` (V5).

---

## 5. Assumptions (the chain proceeds on these)

- **A1 Threat model.** The checkout is untrusted *content*. Anyone who can land a commit in the consumer repo can plant a symlink, and the operator then runs the upgrade. The operator, the HOS release they fetched, and `$TMPDIR` are trusted. A hostile process running as the same user *during* the run is outside the baseline threat model (REQ-1.3 asks the ADR to say whether the design resists it anyway).
- **A2** Linux is the required platform for v0.7.0 (macOS is #2541/#2431). The design should not depend on Linux-only primitives where a portable one is just as good, but a Linux-only test is acceptable.
- **A3** The HOS source tree is trusted (REQ-1.9 only pins down the behaviour).
- **A4** Power-loss durability (`fsync` ordering) is best effort. REQ-2.5 covers process kill. A torn filesystem after power loss must not be misreported as a clean install, but byte-exact recovery after power loss is not required.
- **A5** Proportionality: one ADR and TD for the whole issue. If the TD splits the work into slices, containment (REQ-1) and the transaction (REQ-2) may land separately. The #2542 S2b gate (§6) needs both.

---

## 6. Non-goals

- Containment for components **above** the target root. The operator chose the path (Q2 default).
- Protecting files outside the target that the installer is *meant* to touch (`~/.local/share/hos/`, `~/.config/hos/`). The project installer has none. The machine bootstrap is out of scope.
- `bin/hos-cron` or other runtime tools refusing to run on a target whose recovery is pending (Q5).
- Changing the region-merge semantics, `--squash`, `--force`, `--prune` or pack resolution.
- Changing what ships (#2542 S2 owns the ship set).
- Making `git push` or `gh pr create` transactional. They come after commit and are remote.
- Hardening `bootstrap/hos_bootstrap.sh`, `setup_clis.sh` or `tmp_reaper.py`.

### Sequencing

- The #2542 S2b slice stays `blocked_by` #2635 until **both** REQ-1 and REQ-2 have merged, because S2b ships more files through these paths (ADR-2542 §11.8).
- Until then, no #2542 S2 slice adds a new target write that bypasses the helpers this issue will harden. In particular, a new hard-coded `cp`, a new `rsync`, or a new subprocess writer is not added. Adding entries to `framework_consumer_files.txt` is fine, since they go through `cp_framework_file`.

---

## 7. Open questions for the architect (recommended defaults; none blocks design)

- **Q1 [governance-relevant, consumer-visible]. A legitimate consumer symlink below the root.** A monorepo might link `.github/` or `scripts/` to a shared directory. With REQ-1.4, the upgrade refuses until the consumer replaces the link with a real directory or file. Options: (A) refuse, with no override; (B) refuse, plus an explicit, audited opt-in flag per path. *Default: A.* It is the narrowing choice. B adds a new permission surface, so it would be a structural change that needs the human's approval. The worker should not build B without a ruling.
- **Q2. Components above the root.** *Default:* out of scope. Resolve the root once with `pwd -P` (REQ-1.1) and print the resolved root when it differs from the path given, so an operator whose `~/Code/proj` is a link sees where the writes go. The architect confirms the default or explains why it is unsafe.
- **Q3. Roll back or roll forward after a kill (REQ-2.5), and journal or staging tree.** That is the architect's call. Either is fine if AC-2b passes. From the product side the one constraint is that the consumer must never be left with a tree that a later run silently treats as a valid baseline.
- **Q4. The interactive `scripts/framework/install.sh` step (`:1738`) and the human-role sandbox generator (`:1833`).** *Default:* both run after the transaction commits. Each is a separate, idempotent, consumer-driven step whose failure today does not fail the install (both only warn). Both must still meet REQ-1.
- **Q5. Runtime awareness of a pending recovery.** Should `bin/hos-cron` refuse to run a cycle while an unfinished install is on disk? *Default:* not in this issue. That is new runtime behaviour, so it would be a structural decision. The worker files a follow-up if the ADR's recovery record makes it cheap to detect.
- **Q6. Audit trail for refusals and recoveries.** *Default:* stderr plus the exit code is enough here, because `audit/oversight-log.jsonl` is itself a managed path inside the boundary. Writing an audit event for a rollback or recovery is optional, and if the ADR adds one it is written only after commit or recovery finishes.

---

```
RISK: HIGH
CONFIDENCE: HIGH on V1-V10 (re-read at 85345c509); MEDIUM on the completeness of §2 group H
  (subprocess writers found by reading the installer and brownfield.py, not by tracing
  gen_sandbox_config.py or scripts/framework/install.sh internals)
CHANGE CLASSIFICATION: additive (delivers the documented "nothing written / no half-write" promise
  and keeps writes inside the target); Q1 option B or Q5 would be structural
BLAST RADIUS: every consumer install and upgrade (bootstrap/hos_install.sh, protected surface);
  gates #2542 S2b
```

## Human Review Required

The implementation PR touches `bootstrap/**`, which is a protected surface, so a human approves it in any case. Before it merges, the human should accept or override:
- **Q1:** a consumer symlink at a managed path makes the upgrade refuse, with no override flag. This is the default; option B would be structural.
- **V5:** the documented "exit 4, nothing written" is false on `main` today. REQ-2 makes it true. Today's docs are not rewritten after the fact; REQ-2.12 corrects only the current-tense upgrade docs.
