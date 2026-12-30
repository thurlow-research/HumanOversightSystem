# Shell Portability Rules

Canonical reference for portability constraints on HOS framework scripts.
Enforced by `scripts/oversight/gates/bash_check.sh` and the `shellcheck` CI workflow (#768).

---

## Target environments

| Environment | Shell | Version notes |
|---|---|---|
| macOS (default) | Bash | 3.2.57 (Apple ships Bash 3.2 due to GPLv3) |
| macOS (Homebrew) | Bash | 5.x (common on dev machines) |
| Linux (CI / prod) | Bash | 5.x (Ubuntu 22.04+) |
| GitHub Actions | Bash | 5.x |

The macOS rows are a portability target for scripts, not a supported platform for running HOS. HOS is supported on Linux only ([#2431](https://github.com/thurlow-research/HumanOversightSystem/issues/2431)).

**Rule:** every framework `.sh` file must run correctly on Bash 3.2 and later.

---

## Required shebang

```bash
#!/usr/bin/env bash    # preferred — PATH-resolved, portable
#!/bin/bash            # acceptable — explicit path
```

**Reject:** `#!/bin/sh` (POSIX sh, not bash), `#!/bin/zsh`, any other shell.

Scripts that are *sourced* rather than executed may use `# shellcheck shell=bash` as their first line in place of a shebang.

---

## Bash-4+ constructs to avoid

These constructs are present in Bash 4+ but absent (or broken) in Bash 3.2.

### Associative arrays (`declare -A`)

**Problem:** `declare -A foo` aborts on Bash 3.2.

**Portable replacements:**
- For dedup (is-item-in-set): iterate the existing array, or pipe through `sort -u`.
- For key→value lookup with small N: use a `case` statement or a positional-array pair.
- For large N: write to a temp file and use `grep -qF` for lookups.

```bash
# BAD
declare -A SEEN
[[ "${SEEN[$key]+x}" ]] && continue
SEEN["$key"]=1

# GOOD — linear search over existing array (fine for small N)
_in_array() {
    local _v
    for _v in ${1_ARRAY[@]+"${1_ARRAY[@]}"}; do
        [[ "$_v" == "$2" ]] && return 0
    done
    return 1
}
_in_array SAMPLE "$sha" && continue
```

### `mapfile` / `readarray`

**Problem:** `mapfile` and its alias `readarray` do not exist in Bash 3.2.

**Portable replacement:** `while IFS= read -r` loop.

```bash
# BAD
mapfile -t LINES < file.txt

# GOOD
LINES=()
while IFS= read -r _line; do
    [[ -n "$_line" ]] && LINES+=("$_line")
done < file.txt
```

### Case modification: `${var^^}` and `${var,,}`

**Problem:** `${var^^}` (uppercase) and `${var,,}` (lowercase) require Bash 4+.

**Portable replacement:** `tr` or `awk`.

```bash
# BAD
echo "${var^^}"
echo "${var,,}"

# GOOD
echo "$var" | tr '[:lower:]' '[:upper:]'
echo "$var" | tr '[:upper:]' '[:lower:]'
```

---

## What the gate checks and what it misses

`bash_check.sh` checks every line of every `.sh` file it is given or finds. The only exempt line is one whose first non-blank character is `#`, and only if the line before it does not end in an odd number of backslashes.

**Heredoc text and strings are checked too.** If a hit is only text (help output, a prompt, an embedded script in another language), reword it or move the embedded code to its own file. There is no ignore marker.

The gate is a line check, not a parser. It does **not** find:

- `local -A` or `typeset -A`
- `declare -A` after another command on the same line (`cmd; declare -A`)
- a name split across lines
- `${1^^}` or `${a[@]^^}` (and the `,,` forms)
- code on a `#` line inside a heredoc, or inside a string or expansion that spans lines
- `${x^}` and `${x,}`
- `declare` with `-A` after another option (`declare -g -A`)
- `mapfile` or `readarray` directly after an expansion (`$1mapfile`)
- a name in a brace expansion (`{mapfile,-t,a}`)
- `.bash` files, files with an upper-case suffix (`.SH`) and scripts without an extension
- with `--all` or no selector, links named `*.sh`, the top-level folders `.git`, `.venv` and `node_modules`, and `scripts/oversight/.venv` (a path given as an argument or in a diff that is or passes through a link is checked only if it ends at a file tracked in this repository, and is a finding otherwise)

A passing gate does not show that these are absent.

---

## Empty-array expansion under `set -u`

**Problem:** on Bash 3.2 with `set -u`, expanding an empty array aborts:
```bash
set -u
arr=()
echo "${arr[@]}"   # abort: arr: unbound variable
```

**Portable guard:**
```bash
for item in ${arr[@]+"${arr[@]}"}; do
    ...
done
```

The `+` operator returns the expansion only when `arr` is set and non-empty —
harmless on Bash 4+, essential on Bash 3.2.

---

## `mktemp` suffix portability

**Problem:** BSD `mktemp` (macOS) only randomises a *trailing* run of `X`s. A
suffix like `XXXXXX.md` is treated as a literal suffix and `X`s are not randomised,
producing a predictable temp name.

**Rule:** never append a suffix to a `mktemp` template. Use the randomised name
as-is, or rename after creation.

```bash
# BAD (predictable name on macOS)
tmp="$(mktemp "${TMPDIR:-/tmp}/hos.XXXXXX.md")"

# GOOD
tmp="$(mktemp "${TMPDIR:-/tmp}/hos.XXXXXX")"
```

---

## CI enforcement

- **`scripts/oversight/gates/bash_check.sh`** — local gate: shebang + Bash-4-unsafe constructs. Runs in the pre-PR inner loop.
- **`.github/workflows/shellcheck.yml`** — CI: `shellcheck --shell=bash --severity=warning` on all `*.sh` files. Blocks the PR.

Inline suppression for false-positives: `# shellcheck disable=SCxxxx` on the relevant line.
