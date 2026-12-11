"""branch_grace.py — the shared branch-grace constant and pure helpers (#2629).

Stdlib only and shipped to consumers, so the work-selection gate and the
unshipped `scripts/automation/readopt.py` can share one grace window without the
shipped framework importing automation code.

`DEFAULT_GRACE_DAYS` is how long a local `worker-<N>-*` attempt branch counts as
live after its last activity. Freshness is strict: an attempt exactly
`DEFAULT_GRACE_DAYS * 86400` seconds old is stale.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Iterable, Optional

DEFAULT_GRACE_DAYS = 7

# A branch's creation stamp: bootstrap/create_branch.sh appends -YYMMDDHHMMSS-<pid>.
_ATTEMPT_STAMP_RE = re.compile(r"-(\d{12})-(\d+)$")


def parse_attempt_stamp(name: str) -> Optional[int]:
    """Epoch seconds (UTC) of the `-YYMMDDHHMMSS-<n>` suffix of a branch name,
    or None when the suffix is missing or is not a real date."""
    match = _ATTEMPT_STAMP_RE.search(name)
    if not match:
        return None
    try:
        parsed = datetime.strptime(match.group(1), "%y%m%d%H%M%S")
    except ValueError:
        return None
    return int(parsed.replace(tzinfo=timezone.utc).timestamp())


def newest_activity(stamps: Iterable[Optional[int]], now: int, skew: int = 300) -> Optional[int]:
    """The latest usable activity time, or None. A stamp that is missing or more
    than `skew` seconds after `now` is ignored: a forged future date must not
    keep a stale branch alive."""
    usable = [s for s in stamps if s is not None and s <= now + skew]
    return max(usable) if usable else None
