"""Date audit for live calls.

X post ids are Snowflake ids, so the time a post was written can be read from
the id itself. That gives a check on the search window that does not depend on
the model or on the search tool: every X post a scan cited or the tool returned
is dated, and a call that cites a post from after its as-of cutoff is excluded
from scoring.

Cutoffs are at US Eastern midnight. A probe of the xAI search tool showed that
its ``to_date`` is inclusive and that its days end at 23:59:59 US Eastern, not
UTC as the docs say.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo

try:  # pragma: no cover - zoneinfo data is present on the runners that matter
    from zoneinfo import ZoneInfo

    _EASTERN: tzinfo = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = timezone(timedelta(hours=-5))

TWITTER_EPOCH_MS = 1288834974657
_STATUS = re.compile(r"(?:x|twitter)\.com/[^/\s?#]+/status/(\d+)", re.IGNORECASE)
_BARE_ID = re.compile(r"^\d{15,22}$")


@dataclass
class AuditResult:
    cited_posts: int = 0
    cited_late: int = 0
    returned_posts: int = 0
    returned_late: int = 0
    cited_returned: int = 0


def post_id(value: str) -> int | None:
    """Post id from an X status URL, or from a bare id, which is how Grok often cites a post."""
    text = str(value).strip()
    if _BARE_ID.match(text):
        return int(text)
    match = _STATUS.search(text)
    return int(match.group(1)) if match else None


def post_time(identifier: int) -> datetime:
    millis = (int(identifier) >> 22) + TWITTER_EPOCH_MS
    return datetime.fromtimestamp(millis / 1000.0, timezone.utc)


def cutoff_for(mode: str, as_of: str) -> datetime:
    """Backfill sees only posts before the as-of day. A daily scan sees the as-of day up to its run time."""
    day = date.fromisoformat(as_of)
    if mode not in ("backfill", "rerun", "grok_build"):
        day = day + timedelta(days=1)
    return datetime(day.year, day.month, day.day, tzinfo=_EASTERN)


def post_ids(values: list[str]) -> set[int]:
    found: set[int] = set()
    for value in values:
        identifier = post_id(value)
        if identifier is not None:
            found.add(identifier)
    return found


def _late(ids: set[int], cutoff: datetime) -> int:
    return sum(1 for identifier in ids if post_time(identifier) >= cutoff)


def audit(mode: str, as_of: str, cited: list[str], returned: list[str]) -> AuditResult:
    if mode == "fixture" or not as_of:
        return AuditResult()
    cutoff = cutoff_for(mode, as_of)
    cited_ids = post_ids(cited)
    returned_ids = post_ids(returned)
    return AuditResult(
        len(cited_ids),
        _late(cited_ids, cutoff),
        len(returned_ids),
        _late(returned_ids, cutoff),
        len(cited_ids & returned_ids),
    )


def audit_signal(signal) -> AuditResult:
    return audit(
        signal.mode,
        signal.as_of,
        [item.locator for item in signal.citations],
        list(signal.tool_citation_urls),
    )
