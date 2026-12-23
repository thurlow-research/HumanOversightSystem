#!/usr/bin/env python3
"""security_scan_logic.py — advisory-level exemptions for the pip-audit gate (#1776).

`security_scan.sh` runs pip-audit against the oversight venv and blocks on any
reported advisory. That made the gate permanently red: advisories sit in
tools HOS uses but cannot yet upgrade (black x2, and mcp via semgrep's pin),
and a gate that is always red stops carrying information (DECISIONS.md:787
recorded it as accepted debt; #1776 is the ruling that ends it).

THE RULINGS
-----------
  * 2026-10-02 (#1776): time-boxed, individually-justified, VISIBLE exemptions
    in the #1754 shape; anything new fails closed.
  * 2026-10-03 (#1776): black is exempted on a timebox (its upgrade is the
    117-file reformat tracked in #1961, blocked by the deliberate `black<25`
    pin of #103); PyJWT is handled by a version floor in requirements.txt
    (`pyjwt>=2.15.0`) alone. The floor clears all 13 of its advisories:
    PYSEC-2026-4146 affects 2.11.0-2.13.0 only (OSV last_affected 2.13.0), so no
    PyJWT exemption is shipped (architect ruling, design doc section 15 B1).
  * 2026-10-20 (#1776, Option M): mcp 1.29.0 CVE-2026-59951 is exempted on the
    same timebox as black (originally 2027-01-31; renewed to 2027-03-31 by #2704).
    mcp is reachable only as a dependency of
    semgrep, which hard-pins mcp==1.29.0 (so no fixed combination is
    installable); the upgrade is tracked in #2120.
  * 2026-10-23 (#2147): black CVE-2026-114134 (GitHub Action required-version,
    same class as PYSEC-2026-2120) is exempted on the same timebox (originally
    2027-01-31; renewed to 2027-03-31 by #2704);
    certifi is cleared by a requirements floor, not an exemption.
  * 2026-10-25 (#2147): opentelemetry-api CVE-2026-114603 (O(N^2) tracestate
    parsing) is exempted on the same timebox (originally 2027-01-31; renewed to
    2027-03-31 by #2704). opentelemetry-api is
    reachable only as a dependency of semgrep, which pins
    opentelemetry-api~=1.37.0 (so no fixed combination is installable); the
    upgrade is tracked in #2179.
  * 2026-10-28 (#2194): mcp CVE-2026-116684/116685/116686 (server bearer-auth
    audience, client cross-origin redirects, client outputSchema $ref fetch) are
    exempted on a SHORTER box, originally 2026-12-31 (not 2027-01-31; renewed to
    2027-03-31 by #2704), tracked in #2120, on
    the premise that HOS never imports mcp or runs an MCP client or server. Each
    record goes inert as soon as mcp>=1.30.0 is installed (semgrep unpinning).
  * 2026-11-15 (#2352): opentelemetry-api CVE-2026-126360 (regex DoS in
    TraceContextTextMapPropagator.extract) is exempted on the timebox (originally
    2027-01-31; renewed to 2027-03-31 by #2704),
    same premise and same semgrep pin as CVE-2026-114603; upgrade tracked in #2179.
  * 2026-11-20 (#2409): mcp CVE-2026-115563 (OAuth client does not validate the
    authorization-server issuer or bind stored credentials to it) is exempted on
    the same shorter box as the #2194 mcp records (originally 2026-12-31; renewed
    to 2027-03-31 by #2704), tracked in #2120, on
    the premise that HOS never runs an MCP client or any MCP OAuth client provider.
  * 2026-11-21 (#2425): wcmatch CVE-2026-132276 (multi-star glob pattern ReDoS) is
    exempted on the box originally 2026-12-31 (renewed to 2027-03-31 by #2704),
    tracked in #2120, on the premise that wcmatch is
    only semgrep's path include/exclude matcher and HOS's rulesets carry no
    multi-star path pattern; semgrep pins wcmatch~=8.3.
  * 2026-12-19 (#2704): ScottThurlow on #2120, 2026-12-19T01:40Z, "1: extend to
    03-31" (https://github.com/thurlow-research/HumanOversightSystem/issues/2120#issuecomment-7858599679)
    renews all 11 records to 2027-03-31. For this renewal only it supersedes the
    2026-11-20 direction to stop extending exemptions.
  * 2026-12-23 (#2723): wcmatch CVE-2026-141598 (multi-globstar path pattern
    ReDoS) is exempted until 2027-03-31, tracked in #2120; ScottThurlow ruled "A"
    (https://github.com/thurlow-research/HumanOversightSystem/issues/2723#issuecomment-7978389177).

WHY ADVISORY-LEVEL, NOT A pip-audit SKIP
----------------------------------------
`pip-audit --ignore-vuln ID` or skipping a package would silence the advisory
without printing it. Here the audit runs in full, every reported advisory is
considered, and only an advisory matching a roster record on ALL of (canonical
package name, advisory id, version bound, expiry) is moved from "kept" to
"suppressed". Everything else — a new package, a NEW id on black or PyJWT, an
installed version at or above the record's `fixed_in` — is kept and fails the
gate.

THE NO-FIX KEY
--------------
A record with `fixed_in=None` says "no fix exists" (no shipped record currently
uses this key; it stays, covered by tests, for the next genuine no-fix case).
It therefore matches only while the deduplicated advisory's `fix_versions` is
EMPTY. The moment any source reports a fix, the record goes inert, the advisory
is kept, and the note says `FIX NOW AVAILABLE` with the remedy. No upper version
bound is used: a justification of non-reachability does not vary with the
package version; expiry is the box.
`fix_versions` strings are otherwise display-only, because the same advisory
arrives as `26.2` from one source and `26.2.0` from another.

SCOPE (H2)
----------
The roster is active ONLY in the HOS source repository, by a positive check
(`roster_mode`): `.hos-release` absent AND `bootstrap/hos_install.sh` present,
rooted at this module's own repository. Anything else — an installed consumer
tree, a probe error, an ambiguous layout — means an EMPTY roster, which is
exactly the behaviour before #1776. Known fail-closed edge: if HOS ever
self-installs (writing `.hos-release` into the source repo) the roster turns
inactive and the gate goes red; whoever lands that must revisit the predicate.

VISIBILITY
----------
Nothing is silent. Every run prints the roster mode; in the source repo it also
prints every record with its status, an `EXPIRING SOON` warning inside 14 days
of expiry, and each suppressed advisory with its id, reason, expiry and tracking
issue. A pip-audit dependency that was skipped is printed `NOT CHECKED`.

EXPIRY
------
Records are valid through their `expires` date inclusive and are kept with
`EXEMPTION EXPIRED` from the next day. There is deliberately no `--today` flag
and no environment override for the clock: the pure functions take `today` as a
parameter (tests pass it), and `main` reads the UTC clock exactly once.

EXIT CODES
----------
0 = nothing kept; 1 = at least one advisory kept; 2 = could not decide
(unreadable audit, invalid roster, missing `packaging`, any crash). Every
failure to decide is 2 — never a pass.

PURITY
------
Every function except `roster_mode` (filesystem probes only) and `main` is pure:
no I/O and no clock. Only the CLI shim reads stdin.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path
from typing import Iterable, NamedTuple

try:
    from packaging.utils import canonicalize_name
    from packaging.version import InvalidVersion, Version

    _IMPORT_ERROR: str | None = None
# The real ImportError needs `packaging` absent, but this suite runs in the venv
# that requires it, so the path cannot be reproduced in-suite.
except ImportError as _exc:  # pragma: no cover
    _IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"

_UNATTRIBUTABLE = "<unattributable>"
_UNKNOWN_ID = "<unknown>"
_EXPIRY_WARNING_DAYS = 14
_MIN_REASON_CHARS = 40

_HINT = (
    "  HINT: if scripts/oversight/requirements.txt declares a floor above an "
    "installed version listed here, this venv predates it — run: "
    "scripts/oversight/.venv/bin/pip install -r scripts/oversight/requirements.txt "
    "(no --upgrade). Otherwise the advisory is new: upgrade the package, or get "
    "a human ruling before adding an exemption."
)


class Advisory(NamedTuple):
    package: str
    key: str
    version: str
    advisory_id: str
    fix_versions: tuple[str, ...]
    aliases: tuple[str, ...]
    malformed: bool
    malformed_why: str | None


class Exemption(NamedTuple):
    package: str
    advisory_id: str
    fixed_in: str | None
    expires: datetime.date
    reason: str
    tracking_issue: int


class Skipped(NamedTuple):
    name: str
    version: str
    reason: str


class AuditDoc(NamedTuple):
    advisories: list[Advisory]
    skipped: list[Skipped]
    raw_count: int
    distinct_count: int
    dependency_count: int


class RosterMode(NamedTuple):
    active: bool
    why: str


class Kept(NamedTuple):
    advisory: Advisory
    note: str | None


class Suppressed(NamedTuple):
    advisory: Advisory
    exemption: Exemption


class Decision(NamedTuple):
    kept: list[Kept]
    suppressed: list[Suppressed]
    roster: list[tuple[Exemption, str]]


class AuditParseError(Exception):
    """The audit document has a shape from which nothing can be decided."""


# --------------------------------------------------------------------------- #
# Roster. Each record answers: what is the vulnerability, how does the package
# reach HOS, why is it unreachable here. Changing a record is a protected-surface
# change and needs a human decision (#1776).
# --------------------------------------------------------------------------- #
SUPPRESSIONS: tuple[Exemption, ...] = (
    Exemption(
        package="black",
        advisory_id="PYSEC-2026-2120",
        fixed_in="26.3.0",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=1961,
        # What: Black's GitHub Action with `use_pyproject: true` reads the Black
        # version from pyproject.toml, so a malicious PR could point it at a
        # malicious package and execute code inside the Action.
        reason=(
            "Black's GitHub Action with use_pyproject: true reads the Black version "
            "from pyproject.toml, so a malicious PR could point it at a malicious "
            "package and execute code in the Action. HOS never uses the Black GitHub "
            "Action (no workflow references psf/black); black runs only as a local "
            "formatter checker (lint_check.sh: black --check --diff --quiet <files>). "
            "The fix (26.3.0) is blocked by the deliberate black>=24.0,<25.0 pin "
            "(#103); the upgrade plus the 117-file reformat is #1961. "
            "The no-Action premise is enforced by tests PR3 (and PR1/PR2). "
            "Human ruling #1776, 2026-10-03."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="black",
        advisory_id="PYSEC-2026-2121",
        fixed_in="26.3.1",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=1961,
        # What: the cache-file name is built from formatting options and embeds
        # the --python-cell-magics value unsanitised (arbitrary-path cache write).
        # pip-audit reports this advisory twice; dedup collapses it to one.
        reason=(
            "Black builds its cache-file name from formatting options and placed the "
            "--python-cell-magics value in it unsanitised, letting whoever controls "
            "that option write cache files to arbitrary paths. HOS never passes "
            "--python-cell-magics: lint_check.sh invokes black --check --diff --quiet "
            "<files> and pyproject.toml [tool.black] sets only line-length and "
            "target-version. The fix (26.3.1) is blocked by the #103 pin; tracked in "
            "#1961. The never-set premise is enforced by tests PR1 and PR2. "
            "Human ruling #1776, 2026-10-03."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="black",
        advisory_id="CVE-2026-114134",
        fixed_in="26.10.1",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=1961,
        # What: Black's GitHub Action with `use_pyproject: true` reads
        # `tool.black.required-version` from pyproject.toml without validating it,
        # so a PR editing pyproject.toml can make the Action install a malicious
        # package and execute code inside the Action. Same class as PYSEC-2026-2120.
        reason=(
            "Black's GitHub Action with use_pyproject: true installs the unvalidated "
            "tool.black.required-version from pyproject.toml, so a malicious PR could "
            "make the Action install a malicious package and execute code in it. HOS "
            "never uses the Black GitHub Action (no workflow references psf/black); "
            "black runs only as a local formatter checker (lint_check.sh: black "
            "--check --diff --quiet <files>). The fix (26.10.1) is blocked by the "
            "deliberate black>=24.0,<25.0 pin (#103); the upgrade is tracked in "
            "#1961. The no-Action premise is enforced by test PR3. "
            "Authorized in #2147, 2026-10-23."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="mcp",
        advisory_id="CVE-2026-59951",
        fixed_in="1.30.0",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2120,
        # What: a Streamable HTTP MCP *server* in stateful mode (FastMCP 1.x default,
        # StreamableHTTPSessionManager) never reclaims session state, so any client
        # that can reach the endpoint grows server memory without bound. stdio/SSE
        # transports and stateless_http=True are not affected. Fixed in 1.30.0 / 2.2.0;
        # the 2.x fix is irrelevant here because semgrep pins the 1.x line.
        reason=(
            "A Streamable HTTP MCP server in stateful mode never reclaims session "
            "state, so a client that can reach the endpoint grows server memory "
            "without bound; only serving MCP over Streamable HTTP is affected. HOS "
            "never imports mcp directly and never starts an MCP server (never launches "
            "semgrep's MCP subcommand, never uses FastMCP, mcp.server or streamable_http_app); "
            "mcp is loaded only as an import side effect of semgrep's CLI "
            "(static_analysis.py, static_analysis_js.py), which does not start a "
            "Streamable HTTP server. semgrep pins mcp==1.29.0 (1.181.0 is the latest), "
            "so no fixed combination is installable; upgrade mcp once semgrep unpins "
            "it, tracked in #2120. The no-server premise is enforced by tests PR4 "
            "and PR5. Human ruling #1776, 2026-10-20."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="mcp",
        advisory_id="CVE-2026-116684",
        fixed_in="1.30.0",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2120,
        # What: an MCP *server* using bearer auth (AuthSettings(token_verifier=...))
        # cannot check the token audience; the fix is an opt-in
        # validate_token_resource setting. Only a running MCP server is affected.
        reason=(
            "An MCP server using bearer auth (AuthSettings(token_verifier=...)) cannot "
            "check the token audience; only a running MCP server is affected. HOS never "
            "imports mcp directly and never starts an MCP server (never launches "
            "semgrep's MCP subcommand). semgrep's CLI does import its MCP command module "
            "at load (semgrep/cli.py imports commands.mcp, which imports mcp), so mcp is "
            "loaded as an import side effect; but the only bearer-auth server code "
            "(mcp/utilities/token_verifier.py, wired in commands/mcp.py) runs only under "
            "that subcommand, which HOS never invokes. semgrep pins mcp==1.29.0, so no "
            "fixed combination is installable; upgrade mcp once semgrep unpins it, "
            "tracked in #2120. The no-server premise is enforced by tests PR4 and PR5. "
            "Human ruling #2194, 2026-10-28."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="mcp",
        advisory_id="CVE-2026-116685",
        fixed_in="1.30.0",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2120,
        # What: the MCP *client* Streamable HTTP/SSE transports and OAuth client
        # providers follow cross-origin redirects, re-sending custom headers (and
        # the body on 307/308) to the new origin. Only running an MCP client is
        # affected.
        reason=(
            "The MCP client Streamable HTTP/SSE transports and OAuth client providers "
            "follow cross-origin redirects, re-sending custom headers (and the body on "
            "307/308) to the new origin; only running an MCP client is affected. HOS "
            "never imports mcp directly and never runs an MCP client (no ClientSession, "
            "streamablehttp_client or sse_client); the installed semgrep contains no "
            "MCP client usage. semgrep pins mcp==1.29.0, so no fixed combination is "
            "installable; upgrade mcp once semgrep unpins it, tracked in #2120. The "
            "no-client premise is enforced by tests PR5 and PR5b. "
            "Human ruling #2194, 2026-10-28."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="mcp",
        advisory_id="CVE-2026-116686",
        fixed_in="1.30.0",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2120,
        # What: MCP *client* call_tool validates results against a server-declared
        # outputSchema with jsonschema's default resolver, which fetches remote and
        # file:// $refs (SSRF, local file read, event-loop stall). Only running an
        # MCP client against an untrusted server is affected.
        reason=(
            "The MCP client call_tool validates results against a server-declared "
            "outputSchema using jsonschema's default resolver, which fetches remote "
            "and file:// $refs (SSRF, local file read, event-loop stall); only running "
            "an MCP client is affected. HOS never imports mcp directly and never runs "
            "an MCP client (no ClientSession, streamablehttp_client or sse_client); the "
            "installed semgrep contains no MCP client usage. semgrep pins mcp==1.29.0, "
            "so no fixed combination is installable; upgrade mcp once semgrep unpins "
            "it, tracked in #2120. The no-client premise is enforced by tests PR5 "
            "and PR5b. Human ruling #2194, 2026-10-28."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="mcp",
        advisory_id="CVE-2026-115563",
        fixed_in="1.30.0",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2120,
        # What: the MCP SDK's OAuth *client* support (mcp.client.auth) does not
        # validate the authorization-server issuer nor bind stored client credentials
        # to their authorization server, so a malicious MCP server can redirect a
        # client's OAuth credentials to itself. Only an MCP client over HTTP using an
        # OAuth provider as its transport auth handler is affected.
        reason=(
            "The MCP SDK's OAuth client support (mcp.client.auth) does not validate "
            "the authorization-server issuer or bind stored client credentials to "
            "their authorization server, so a malicious MCP server can redirect a "
            "client's OAuth credentials to itself; only an MCP client over HTTP using "
            "OAuthClientProvider, ClientCredentialsOAuthProvider, "
            "PrivateKeyJWTOAuthProvider or RFC7523OAuthClientProvider is affected. HOS "
            "never imports mcp directly and never runs an MCP client or any of those "
            "providers; the installed semgrep contains no MCP client usage. semgrep "
            "pins mcp==1.29.0, so no fixed combination is installable; upgrade mcp "
            "once semgrep unpins it, tracked in #2120. The no-client premise is "
            "enforced by tests PR5 and PR5b. Human ruling #2409, 2026-11-20."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="opentelemetry-api",
        advisory_id="CVE-2026-114603",
        fixed_in="1.45.1",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2179,
        # What: TraceState.from_header does O(N^2) regex work, so a server that
        # parses an attacker-controlled inbound W3C `tracestate` header (for
        # example via propagate.extract() on request headers) can be driven to
        # burn CPU. Only that server-side parse of untrusted headers is affected.
        reason=(
            "TraceState.from_header does O(N^2) regex work, reached when an inbound "
            "W3C tracestate header is parsed (server-side propagate.extract() on "
            "attacker-controlled request headers); only that is affected. HOS never "
            "imports opentelemetry (change_classifier.py only names it inside a "
            "regex string) and never calls propagate.extract, "
            "TraceContextTextMapPropagator or sets up opentelemetry server "
            "instrumentation; opentelemetry-api is installed only as a dependency of "
            "semgrep, whose only propagate.extract call (semgrep/telemetry.py) passes "
            "a carrier holding just a traceparent built from its own environment, "
            "never tracestate, and semgrep runs no server-side instrumentation. "
            "semgrep 1.179.0 (installed) and semgrep 1.182.1 (latest) both pin "
            "opentelemetry-api~=1.37.0, so no fixed combination is installable; upgrade "
            "opentelemetry-api once semgrep unpins it, tracked in #2179. The "
            "no-import and no-extract premises are enforced by tests PR6, PR6b and "
            "PR7. Human ruling #2147, 2026-10-25."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="opentelemetry-api",
        advisory_id="CVE-2026-126360",
        fixed_in="1.45.2",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2179,
        # What: TraceContextTextMapPropagator.extract() is open to regex DoS (a
        # crafted `traceparent` with a long whitespace run and an embedded newline
        # backtracks quadratically). Only extract() on an attacker-controlled
        # carrier that keeps newlines is affected; CPU exhaustion only.
        reason=(
            "TraceContextTextMapPropagator.extract() is open to regex denial of "
            "service via a crafted traceparent (long whitespace run, embedded "
            "newline); only extract() on an attacker-controlled carrier is affected. "
            "HOS never imports opentelemetry and never calls propagate.extract or "
            "TraceContextTextMapPropagator; opentelemetry-api is installed only as a "
            "dependency of semgrep, whose only propagate.extract call "
            "(semgrep/telemetry.py) builds the traceparent from its own "
            "SEMGREP_TRACE_PARENT_* environment variables, with no network or JSON "
            "carrier. semgrep pins opentelemetry-api~=1.37.0, so no fixed combination "
            "is installable; upgrade opentelemetry-api once semgrep unpins it, "
            "tracked in #2179. The no-import and no-extract premises are enforced by "
            "tests PR6, PR6b, PR7 and PR8. Human ruling #2352, 2026-11-15."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="wcmatch",
        advisory_id="CVE-2026-132276",
        fixed_in="11.2",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2120,
        # What: with default flags, a wcmatch.fnmatch/glob pattern with several `*`
        # wildcards (e.g. `*_*_*_*_*.csv`) takes O(n^k) time to reject a crafted
        # name, because each `*` compiles to a lazy `.*?`. Single-star patterns are
        # not affected; CPU exhaustion only.
        reason=(
            "wcmatch.fnmatch()/glob.globmatch() take polynomial time to reject a "
            "crafted name against a pattern with several `*` wildcards (each `*` "
            "compiles to a lazy `.*?`); single-star patterns are unaffected and the "
            "impact is CPU exhaustion only. HOS never imports wcmatch; it is installed "
            "only as a dependency of semgrep, whose only use is "
            "glob.globmatch(path, pattern) in semgrep/target_manager.py to match "
            "target paths against a rule's paths.include/exclude patterns. HOS passes "
            "no --include/--exclude and its rulesets (p/django, whose single path "
            "pattern is `*.html`, and the tracked local JS ruleset, which has none) "
            "carry no multi-star path pattern; worst-case wrapped matching measured "
            "0.4 ms. p/django is a remote ruleset, so a future multi-star pattern "
            "there is bounded by the 60 s scan timeout, which surfaces as an error, "
            "not a clean pass. semgrep pins wcmatch~=8.3 (1.186.0 still does), so no "
            "fixed combination is installable; upgrade wcmatch once semgrep unpins "
            "it, tracked in #2120. The premise is enforced by tests PR9, PR9b and "
            "PR9c. Human ruling #2425, 2026-11-21."
            " Renewed to 2027-03-31 by #2704 under the ScottThurlow ruling on "
            "#2120 (2026-12-19, option 1)."
        ),
    ),
    Exemption(
        package="wcmatch",
        advisory_id="CVE-2026-141598",
        fixed_in="13.0.0",
        expires=datetime.date(2027, 3, 31),
        tracking_issue=2120,
        # What: a glob pattern with three or more `**` separated by other text,
        # matched against a long path, takes polynomial time; CPU exhaustion only.
        reason=(
            "A pattern with three or more `**` separated by other text, matched "
            "against a long path, takes polynomial time; the impact is CPU exhaustion "
            "only. HOS never imports wcmatch; semgrep's one glob.globmatch call "
            "enables GLOBSTAR and wraps an unanchored rule path pattern as `**/<p>` "
            "and `**/<p>/**`, an anchored one as `/<p>` and `/<p>/**`, adding at most "
            "two `**` (wrapping shape checked by hand in semgrep 1.179.0, not by PR9b). "
            "HOS's own arguments pass no --include/--exclude (a changed file "
            "whose name starts with `--` can still be read as a semgrep option, a "
            "pre-existing gap tracked in #2728), and its rulesets (p/django, fetched "
            "2026-12-23: 28 rules, the only path pattern `*.html`; and the tracked JS "
            "ruleset, which has none) stay below three; wrapped matching measured at "
            "most 0.5 ms on 4 KB paths. p/django is a remote ruleset; for a future "
            "pattern there, the 60 s timeout on the Python scan ends it and is recorded "
            "as semgrep_status=error with a checklist warning; it does not raise the "
            "score. semgrep 1.190.0 still pins wcmatch~=8.3, so no fixed combination "
            "is installable; tracked in #2120. The premise is enforced by tests PR9, "
            "PR9b and PR9c. Human ruling #2723, 2026-12-23."
        ),
    ),
)


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def _malformed(
    package: str, version: str, why: str, advisory_id: str = _UNATTRIBUTABLE
) -> Advisory:
    return Advisory(package, package, version, advisory_id, (), (), True, why)


def _str_tuple(value: object) -> tuple[str, ...]:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(value)
    return ()


def _shown(value: object, fallback: str) -> str:
    return value if isinstance(value, str) and value else fallback


def _incomplete_fields(entry: dict) -> list[str]:
    """Describe the fields that stop a non-skip entry counting as audited."""
    missing: list[str] = []
    for field in ("name", "version"):
        value = entry.get(field)
        if not (isinstance(value, str) and value):
            state = "missing" if field not in entry else "empty or not a string"
            missing.append(f"'{field}' {state}")
    if not isinstance(entry.get("vulns"), list):
        state = "missing" if "vulns" not in entry else "not a list"
        missing.append(f"'vulns' {state}")
    return missing


def _parse_vulns(name: object, version: object, vulns: object) -> list[Advisory]:
    shown_name = name if isinstance(name, str) and name else "<unknown>"
    shown_version = version if isinstance(version, str) and version else "?"
    if not isinstance(vulns, list):
        return [
            _malformed(shown_name, shown_version, f"'vulns' is {type(vulns).__name__}, not a list")
        ]
    if not (isinstance(name, str) and name and isinstance(version, str) and version):
        return [
            _malformed(shown_name, shown_version, "dependency name/version missing or not a string")
            for _ in vulns
        ]
    out: list[Advisory] = []
    for vuln in vulns:
        if not isinstance(vuln, dict):
            out.append(_malformed(name, version, "vuln entry is not a mapping", _UNKNOWN_ID))
            continue
        vid = vuln.get("id")
        if not isinstance(vid, str) or not vid:
            out.append(_malformed(name, version, "vuln entry has no usable 'id'", _UNKNOWN_ID))
            continue
        if "fix_versions" not in vuln:
            out.append(_malformed(name, version, "'fix_versions' is missing", vid))
            continue
        fixes = vuln["fix_versions"]
        if not (isinstance(fixes, list) and all(isinstance(v, str) for v in fixes)):
            out.append(
                _malformed(
                    name,
                    version,
                    f"'fix_versions' is {type(fixes).__name__}, not a list of strings",
                    vid,
                )
            )
            continue
        out.append(
            Advisory(
                package=name,
                key=canonicalize_name(name),
                version=version,
                advisory_id=vid,
                fix_versions=tuple(fixes),
                aliases=_str_tuple(vuln.get("aliases")),
                malformed=False,
                malformed_why=None,
            )
        )
    return out


def _dedup(advisories: list[Advisory]) -> list[Advisory]:
    """Collapse duplicates on (key, version, id), unioning fix_versions/aliases."""
    slots: list[Advisory] = []
    index: dict[tuple[str, str, str], int] = {}
    for adv in advisories:
        if adv.malformed:
            slots.append(adv)
            continue
        ident = (adv.key, adv.version, adv.advisory_id)
        if ident not in index:
            index[ident] = len(slots)
            slots.append(adv)
            continue
        first = slots[index[ident]]
        slots[index[ident]] = first._replace(
            fix_versions=tuple(dict.fromkeys(first.fix_versions + adv.fix_versions)),
            aliases=tuple(dict.fromkeys(first.aliases + adv.aliases)),
        )
    return slots


def parse_audit(document: object) -> AuditDoc:
    if not isinstance(document, dict):
        raise AuditParseError(f"root is {type(document).__name__}, not a mapping")
    deps = document.get("dependencies")
    if not isinstance(deps, list):
        raise AuditParseError("'dependencies' is missing or not a list")
    if not deps:
        raise AuditParseError("'dependencies' is empty — nothing was audited")
    advisories: list[Advisory] = []
    skipped: list[Skipped] = []
    for entry in deps:
        if not isinstance(entry, dict):
            advisories.append(
                _malformed(
                    "<unknown>", "?", f"dependency entry is {type(entry).__name__}, not a mapping"
                )
            )
            continue
        if "skip_reason" in entry:
            skipped.append(
                Skipped(
                    str(entry.get("name", "?")),
                    str(entry.get("version", "?")),
                    str(entry["skip_reason"]),
                )
            )
        else:
            # A real pip-audit entry is {name, version, vulns:list}. Anything less
            # was not demonstrably audited, so it must not count as clean.
            missing = _incomplete_fields(entry)
            if missing:
                advisories.append(
                    _malformed(
                        _shown(entry.get("name"), "<unknown>"),
                        _shown(entry.get("version"), "?"),
                        f"dependency entry is incomplete: {', '.join(missing)}",
                    )
                )
                continue
        if "vulns" not in entry:
            continue
        vulns = entry["vulns"]
        if isinstance(vulns, list) and not vulns:
            continue
        advisories.extend(_parse_vulns(entry.get("name"), entry.get("version"), vulns))
    distinct = _dedup(advisories)
    return AuditDoc(distinct, skipped, len(advisories), len(distinct), len(deps))


# --------------------------------------------------------------------------- #
# Roster validation and scope
# --------------------------------------------------------------------------- #
def validate_exemptions(rules: Iterable[Exemption]) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[object, object]] = set()
    for i, rec in enumerate(rules):
        tag = f"record {i}"
        pkg = getattr(rec, "package", None)
        aid = getattr(rec, "advisory_id", None)
        if isinstance(pkg, str) and pkg:
            tag = f"{pkg} [{aid}]"
            if canonicalize_name(pkg) != pkg:
                errors.append(f"{tag}: package {pkg!r} is not PEP 503 canonical")
        else:
            errors.append(f"{tag}: package must be a non-empty string")
        if not isinstance(aid, str) or not aid or any(c.isspace() for c in aid):
            errors.append(f"{tag}: advisory_id must be a non-empty string without whitespace")
        fixed_in = getattr(rec, "fixed_in", None)
        if fixed_in is not None:
            try:
                Version(fixed_in)
            except (InvalidVersion, TypeError):
                errors.append(f"{tag}: fixed_in {fixed_in!r} is not a PEP 440 version")
        expires = getattr(rec, "expires", None)
        if not isinstance(expires, datetime.date) or isinstance(expires, datetime.datetime):
            errors.append(f"{tag}: expires must be a datetime.date, got {type(expires).__name__}")
        reason = getattr(rec, "reason", None)
        if not isinstance(reason, str) or len(reason.strip()) < _MIN_REASON_CHARS:
            errors.append(f"{tag}: reason must be at least {_MIN_REASON_CHARS} characters")
        issue = getattr(rec, "tracking_issue", None)
        if isinstance(issue, bool) or not isinstance(issue, int) or issue <= 0:
            errors.append(f"{tag}: tracking_issue must be a positive int")
        ident = (pkg, aid)
        if ident in seen:
            errors.append(f"{tag}: duplicate (package, advisory_id)")
        seen.add(ident)
    return errors


def roster_mode(root: Path) -> RosterMode:
    try:
        if os.path.lexists(root / ".hos-release"):
            return RosterMode(False, "installed tree: .hos-release present")
        if not (root / "bootstrap" / "hos_install.sh").is_file():
            return RosterMode(False, "bootstrap/hos_install.sh not found")
    except OSError as exc:
        return RosterMode(False, f"could not determine: {type(exc).__name__}: {exc}")
    return RosterMode(
        True, "HOS source repository: bootstrap/hos_install.sh present, no .hos-release"
    )


# --------------------------------------------------------------------------- #
# Decision
# --------------------------------------------------------------------------- #
def _kept_by_rule(adv: Advisory, rule: Exemption, today: datetime.date) -> tuple[str, str] | None:
    """Return (keyword, note) when a matching rule does NOT apply, else None."""
    try:
        installed = Version(adv.version)
    except InvalidVersion:
        return (
            "UNPARSEABLE VERSION",
            f"UNPARSEABLE VERSION: installed version {adv.version!r} is not PEP 440, "
            "so it cannot be bounded by the exemption.",
        )
    issue = rule.tracking_issue
    if rule.fixed_in is not None and installed >= Version(rule.fixed_in):
        return (
            "PREMISE BROKEN",
            f"PREMISE BROKEN: the exemption declares fixed_in={rule.fixed_in}, but "
            f"pip-audit reports this advisory at installed {adv.version} "
            f"(>= {rule.fixed_in}). Re-check the advisory and update or remove the "
            f"record (#{issue}).",
        )
    if rule.fixed_in is None and adv.fix_versions:
        return (
            "FIX NOW AVAILABLE",
            "FIX NOW AVAILABLE: the exemption was granted because no fix existed, but "
            f"pip-audit now reports fix {', '.join(adv.fix_versions)}. Raise the floor in "
            f"scripts/oversight/requirements.txt and remove the record (#{issue}).",
        )
    if today > rule.expires:
        return (
            "EXEMPTION EXPIRED",
            f"EXEMPTION EXPIRED {rule.expires} (today {today}) — #{issue}. It no longer "
            "applies; renew only with a fresh human decision, or fix the dependency. "
            f"Original justification: {rule.reason}",
        )
    return None


def partition(
    advisories: list[Advisory], rules: tuple[Exemption, ...], today: datetime.date
) -> Decision:
    kept: list[Kept] = []
    suppressed: list[Suppressed] = []
    applied: set[int] = set()
    not_applied: dict[int, str] = {}
    for adv in advisories:
        if adv.malformed:
            kept.append(
                Kept(
                    adv,
                    f"UNATTRIBUTABLE: {adv.malformed_why} — a malformed audit record is "
                    "never exempted.",
                )
            )
            continue
        idx = next(
            (
                i
                for i, r in enumerate(rules)
                if r.package == adv.key and r.advisory_id == adv.advisory_id
            ),
            None,
        )
        if idx is None:
            kept.append(Kept(adv, None))
            continue
        verdict = _kept_by_rule(adv, rules[idx], today)
        if verdict is None:
            suppressed.append(Suppressed(adv, rules[idx]))
            applied.add(idx)
        else:
            kept.append(Kept(adv, verdict[1]))
            not_applied.setdefault(idx, verdict[0])
    roster: list[tuple[Exemption, str]] = []
    for i, rule in enumerate(rules):
        if i in applied:
            status = "APPLIED"
        elif i in not_applied:
            status = f"NOT APPLIED: {not_applied[i]}"
        else:
            status = "NOT NEEDED (not reported in this environment)"
        roster.append((rule, status))
    return Decision(kept, suppressed, roster)


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def _fixes(adv: Advisory) -> str:
    return ", ".join(adv.fix_versions) or "none"


def render(
    doc: AuditDoc,
    decision: Decision,
    mode: RosterMode,
    rules: tuple[Exemption, ...],
    today: datetime.date,
) -> tuple[list[str], int]:
    out: list[str] = []
    if mode.active:
        out.append(f"  Exemption roster: ACTIVE ({mode.why}) — {len(rules)} record(s), #1776")
        for rule, status in decision.roster:
            out.append(
                f"    {rule.package} [{rule.advisory_id}] fixed_in "
                f"{rule.fixed_in or 'none published'} — expires {rule.expires} — "
                f"{status} — #{rule.tracking_issue}"
            )
        for rule in rules:
            days = (rule.expires - today).days
            if 0 <= days <= _EXPIRY_WARNING_DAYS:
                out.append(
                    f"  EXPIRING SOON: {rule.package} [{rule.advisory_id}] exemption "
                    f"expires {rule.expires} ({days} day(s)) — renew only with a fresh "
                    f"human decision, or fix the dependency (#{rule.tracking_issue})"
                )
    else:
        out.append(
            f"  Exemption roster: INACTIVE ({mode.why}) — every advisory is enforced; "
            "a consumer-owned roster is not yet supported (#1776 H2)"
        )
    for skip in doc.skipped:
        out.append(
            f"  NOT CHECKED: {skip.name} {skip.version} was not audited by pip-audit "
            f"({skip.reason})"
        )
    if decision.suppressed:
        out.append(
            f"  {len(decision.suppressed)} advisory(ies) suppressed by a time-boxed exemption:"
        )
        for sup in decision.suppressed:
            adv, rule = sup.advisory, sup.exemption
            out.append(
                f"    {adv.package} {adv.version} [{adv.advisory_id}] fix: {_fixes(adv)} — "
                f"exempt until {rule.expires} (#{rule.tracking_issue}): {rule.reason}"
            )
    if decision.kept:
        out.append(
            f"GATE FAIL: {len(decision.kept)} dependency advisory(ies) not covered by an exemption:"
        )
        for item in decision.kept:
            adv = item.advisory
            out.append(f"  {adv.package} {adv.version} [{adv.advisory_id}] fix: {_fixes(adv)}")
            if item.note:
                out.append(f"    {item.note}")
        out.append(_HINT)
        return out, 1
    unchecked = f", {len(doc.skipped)} NOT CHECKED" if doc.skipped else ""
    out.append(
        "OK: no dependency advisories outside the exemption roster "
        f"({len(decision.suppressed)} suppressed; {doc.distinct_count} distinct "
        f"advisory(ies) from {doc.raw_count} raw record(s); "
        f"{doc.dependency_count} dependencies read{unchecked})"
    )
    return out, 0


def run_filter(
    stdin_text: str, rules: tuple[Exemption, ...], mode: RosterMode, today: datetime.date
) -> tuple[list[str], list[str], int]:
    refusal = "refusing to report a pass on an audit that cannot be read"
    try:
        document = json.loads(stdin_text)
        doc = parse_audit(document)
    except (json.JSONDecodeError, AuditParseError) as exc:
        return (
            [],
            [
                f"GATE FAIL: could not parse pip-audit output ({type(exc).__name__}: {exc}) — {refusal}"
            ],
            2,
        )
    # H2 is enforced here, not left to the caller: an inactive mode has no roster.
    effective_rules = rules if mode.active else ()
    if mode.active:
        errors = validate_exemptions(effective_rules)
        if errors:
            return [], [f"GATE FAIL: exemption roster invalid — {e}" for e in errors], 2
    decision = partition(doc.advisories, effective_rules, today)
    lines, status = render(doc, decision, mode, effective_rules, today)
    return lines, [], status


# --------------------------------------------------------------------------- #
# CLI shim
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="pip-audit advisory exemption filter (#1776)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("filter", help="read pip-audit JSON on stdin, print the verdict")
    parser.parse_args(argv)
    if _IMPORT_ERROR is not None:
        print(
            f"GATE FAIL: security_scan_logic could not import 'packaging' ({_IMPORT_ERROR}) "
            "— nothing was decided",
            file=sys.stderr,
        )
        return 2
    try:
        mode = roster_mode(Path(__file__).resolve().parents[2])
        rules = SUPPRESSIONS if mode.active else ()
        today = datetime.datetime.now(datetime.timezone.utc).date()
        out, err, status = run_filter(sys.stdin.read(), rules, mode, today)
    except Exception as exc:  # noqa: BLE001 — any crash must be exit 2, never a pass
        print(
            f"GATE FAIL: security_scan_logic crashed ({type(exc).__name__}: {exc}) "
            "— nothing was decided",
            file=sys.stderr,
        )
        return 2
    for line in out:
        print(line)
    for line in err:
        print(line, file=sys.stderr)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
