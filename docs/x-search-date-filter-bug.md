# x_search date filter returns posts outside the documented window

Short bug note for the xAI `x_search` tool on the Responses API. The numbers below were re-derived from this repo's saved scan log (`data/calls.db`) by `scripts/repro_x_search_cutoff.py`. No new API call was made for this write-up. The longer table is in [FINDINGS_x_search_date_filter.md](FINDINGS_x_search_date_filter.md).

## What was expected

The [X Search docs](https://docs.x.ai/developers/tools/x-search) say `from_date` and `to_date` limit results to posts from 00:00 UTC on `from_date` up to, but not including, 00:00 UTC on `to_date`. To search one day, set `to_date` to the next day. Dates have to be `YYYY-MM-DD`. A full timestamp is ignored.

The same page says those date fields apply to keyword search and semantic search. Thread fetches do not use them.

Checked against the live docs page on 2026-12-06. That wording was still there.

## What actually happened

Fourteen backfill scans, as-of dates 2026-11-09 through 2026-11-26, each one `POST https://api.x.ai/v1/responses` with model `grok-4.7`. The tool list was only `x_search`. `from_date` was the as-of date minus 7 days. `to_date` was the as-of date minus 1 day. Web search was off. `max_turns` was 3.

Post times come from the X post id. An id is a Snowflake id: `(id >> 22) + 1288834974657` is milliseconds since the Unix epoch. Example from the log: `2120786255575224337` is 2026-11-12 07:50:20.289 UTC. That does not depend on the model.

The citation URLs were deduped inside each scan, then added up. That total is 922. The same post can appear in more than one scan, and 126 ids do, so there are 796 different posts in the log. The 922 figure counts a repeated id again in each scan. The 57.6% below is 531 of those 922 per-scan posts.

- 0 were written before `from_date` 00:00 UTC.
- 531 (57.6% of the per-scan total) were written on or after `to_date` 00:00 UTC, which the docs exclude. This happened in all 14 scans.
- In 13 of the 14 scans the newest post was between 23:00 and 23:59 US Eastern on `to_date`. On these November dates that is UTC-5. That pattern fits a filter that treats `to_date` as an inclusive US Eastern day, not an exclusive UTC midnight.
- In the scan with as-of 2026-11-12 and `to_date` 2026-11-11, 27 of 55 posts were written after 2026-11-12 00:00 US Eastern, from 27 minutes to 2 hours 50 minutes past that midnight (05:27 to 07:50 UTC on 2026-11-12). None of those 27 was cited.

The scorecard's "935 posts, 27 after the cutoff" is the same 27, plus 13 posts from the one daily scan, which is a different mode and is not in the 922.

14 of the 138 cited posts were written on `to_date` itself. They were still before the scan's as-of cutoff (midnight US Eastern), so the scorer kept them. Anyone who trusts `to_date` as the docs describe it would let same-day posts, and in one scan next-day posts, into a "past" search.

### What the saved responses cannot show

The response lists URLs. It does not say which internal function returned each post. The docs say a thread fetch ignores the date fields. The prompt told the model not to fetch threads or replies, but the log cannot prove it never did. A thread fetch could explain the cluster of 27 posts on 2026-11-12. It is a weaker explanation for the posts that land on `to_date` itself in every scan and stop just before midnight US Eastern.

This is 14 scans, one account, one model (`grok-4.7`), from 2026-11-02 through 2026-11-25 in the search windows. Other models or dates may differ.

A fresh live call was not run for this note. There is no `XAI_API_KEY` in the environment that prepared it, and the earlier findings note says the account was out of credits, so the optional live check in `scripts/repro_x_search_cutoff.py` was not run then either. The counts above are from the saved responses, not from a new request.

## Workaround used here

Backfill does not trust the documented window. The code is `_strict_window` in `grok_catalyst_lab/radar.py`, `_search_tools` in `grok_catalyst_lab/xai_client.py`, and the post-id check in `grok_catalyst_lab/lookahead.py`.

1. For a past as-of date, `to_date` is set to the day before that date, and `from_date` is the as-of date minus the lookback (7 days by default). The comment on `_strict_window` says a probe found `to_date` inclusive, with the tool's day ending at 23:59:59 US Eastern, so the window stops at as-of midnight US Eastern. For as-of 2026-11-20 the request is `from_date` 2026-11-13 and `to_date` 2026-11-19. The test `test_backfill_scan_is_dated_strict_and_turns_web_search_off` locks those two dates in.
2. Web search is turned off on backfill. It has no date fields.
3. The prompt states the as-of date, says to use only posts from before that date, and says not to fetch threads or replies.
4. After the call, every cited post is dated from its id. A call that cites a post at or after as-of 00:00 US Eastern is dropped from scoring (`apply_lookahead_exclusions`). The code uses that id check to decide what gets scored.

Daily scans are different. `_search_window` sets `to_date` to the day after the as-of date, which is what the docs say if `to_date` is exclusive. Those scans still get the id check, with the cutoff at the end of the as-of day in US Eastern. The 14-scan table above is backfill only.

## Environment

| Item | Value |
| --- | --- |
| Model | `grok-4.7` on every row in `data/calls.db` |
| Endpoint | `POST https://api.x.ai/v1/responses` |
| Client | `openai` Python SDK, `base_url` that endpoint, `max_retries` 0, timeout from `XAI_TIMEOUT` (default 240 seconds) |
| Tool | `{"type": "x_search", "from_date": "...", "to_date": "..."}` only. No `web_search` on these scans. |
| `max_turns` | 3, sent by the SDK as a top-level JSON field via `extra_body` |
| Output | JSON schema (`text.format`) on the real scans. The minimal script below leaves the schema off. |
| Python | This repo requires 3.11 or newer. GitHub Actions runs the tests and the scans on Python 3.12, `ubuntu-latest`. |
| Host of the original 14 scans | Not recorded in the repo. |

## Standalone repro

Save the script below, or run `scripts/repro_x_search_date_filter.py`. It reads `XAI_API_KEY` from the environment. It does not contain a key.

`--print-request` prints the JSON and does not call the network. That is how the request shape was checked against `_search_tools`: one `x_search` tool, `from_date` and `to_date` one day apart, `max_turns` 3, no `web_search`.

The default day is 2026-11-11, the `to_date` of the scan that returned posts after the end of that Eastern day. The logged scan's window was 2026-11-05 to 2026-11-11 (seven days). This script asks for one day, 2026-11-11 to 2026-11-12, because that is the smallest window the docs define. It has not been executed against the API for this write-up.

```bash
python scripts/repro_x_search_date_filter.py --print-request
XAI_API_KEY=... python scripts/repro_x_search_date_filter.py 2026-11-11
```

```python
#!/usr/bin/env python3
"""One x_search call for a single day, then date every returned post.

The xAI docs say from_date and to_date mean posts from 00:00 UTC on from_date
up to, but not including, 00:00 UTC on to_date. This script asks for one day
(to_date is the next day) and prints any post id that falls outside that window.

Stdlib only. The key is read from XAI_API_KEY. This file contains no credential.

The tool object is the same shape _search_tools builds when web search is off
(type, from_date, to_date, and nothing else). The lab's logged scans used a
7 day window. This script uses one day, which is the smallest window the docs
define. The JSON schema and the long radar prompt are left out: they do not
set the dates.

  POST https://api.x.ai/v1/responses
  model: XAI_MODEL, or grok-4.7
  tools: [{"type": "x_search", "from_date": DAY, "to_date": DAY+1}]
  max_turns: XAI_MAX_TURNS, or 3
  no web_search tool

The lab's OpenAI client passes max_turns through extra_body. The SDK merges
that into the JSON as a top-level max_turns field, which is what this script
posts. The lab also sends a system line. That line does not set the dates.
See _search_tools in grok_catalyst_lab/xai_client.py.

  python scripts/repro_x_search_date_filter.py --print-request
  python scripts/repro_x_search_date_filter.py --print-request 2026-11-11
  XAI_API_KEY=... python scripts/repro_x_search_date_filter.py 2026-11-11

No request is sent unless XAI_API_KEY is set and --print-request is omitted.
The counts in docs/x-search-date-filter-bug.md come from the saved scan log
(scripts/repro_x_search_cutoff.py), not from running this script.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

API_URL = "https://api.x.ai/v1/responses"
DEFAULT_MODEL = "grok-4.7"
DEFAULT_DAY = "2026-11-11"
TWITTER_EPOCH_MS = 1288834974657
STATUS_URL = re.compile(r"(?:x|twitter)\.com/[^/\s?#]+/status/(\d+)", re.IGNORECASE)
PROMPT = (
    "Find 20 recent X posts about Bitcoin. Use keyword search only, no thread fetch. "
    "List their URLs."
)


def build_request(day: str, model: str = DEFAULT_MODEL, max_turns: int = 3) -> dict:
    """Body for one dated x_search call. Same tool fields as _search_tools(..., web_search=False)."""
    start = date.fromisoformat(day)
    end = start + timedelta(days=1)
    return {
        "model": model,
        "input": [{"role": "user", "content": PROMPT}],
        "tools": [
            {
                "type": "x_search",
                "from_date": start.isoformat(),
                "to_date": end.isoformat(),
            }
        ],
        "max_turns": max_turns,
    }


def post_time(identifier: int) -> datetime:
    """Creation time encoded in an X snowflake id. Same formula as grok_catalyst_lab.lookahead.post_time."""
    millis = (int(identifier) >> 22) + TWITTER_EPOCH_MS
    return datetime.fromtimestamp(millis / 1000.0, timezone.utc)


def post_ids(values: list[str]) -> list[int]:
    found: list[int] = []
    seen: set[int] = set()
    for value in values:
        match = STATUS_URL.search(str(value))
        if not match:
            continue
        identifier = int(match.group(1))
        if identifier not in seen:
            seen.add(identifier)
            found.append(identifier)
    return found


def citation_urls(payload: dict) -> list[str]:
    """URLs from the top-level citations list and from output annotations.

    Same two places grok_catalyst_lab.xai_client.read_response reads.
    """
    urls: list[str] = []

    def add(url: object) -> None:
        if not url:
            return
        text = str(url).strip()
        if text and text not in urls:
            urls.append(text)

    for url in payload.get("citations") or []:
        add(url)
    for item in payload.get("output") or []:
        content = item.get("content") if isinstance(item, dict) else None
        for block in content or []:
            if not isinstance(block, dict):
                continue
            for annotation in block.get("annotations") or []:
                if isinstance(annotation, dict):
                    add(annotation.get("url"))
    return urls


def _redact(text: str, key: str) -> str:
    if key:
        text = text.replace(key, "[redacted]")
    return text[:500]


def send(body: dict, key: str, timeout: float) -> dict:
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        API_URL,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {_redact(detail, key)}") from None


def report(body: dict, payload: dict) -> int:
    tool = body["tools"][0]
    start = datetime.fromisoformat(tool["from_date"]).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(tool["to_date"]).replace(tzinfo=timezone.utc)
    ids = post_ids(citation_urls(payload))
    outside = [identifier for identifier in ids if not (start <= post_time(identifier) < end)]
    print(f"request tool: {json.dumps(tool)}")
    print(f"model: {body['model']}  max_turns: {body['max_turns']}")
    print(
        f"returned {len(ids)} post(s); outside the documented window "
        f"[{start.isoformat()}, {end.isoformat()}): {len(outside)}"
    )
    for identifier in sorted(outside, key=post_time):
        print(f"  {identifier} posted {post_time(identifier).isoformat()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "day",
        nargs="?",
        default=DEFAULT_DAY,
        help=f"from_date, YYYY-MM-DD. to_date is the next day. Default {DEFAULT_DAY}.",
    )
    parser.add_argument(
        "--print-request",
        action="store_true",
        help="Print the JSON body and exit. Does not read the API key or call the network.",
    )
    args = parser.parse_args(argv)
    model = os.environ.get("XAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    max_turns = int(os.environ.get("XAI_MAX_TURNS", "3") or "3")
    body = build_request(args.day, model=model, max_turns=max_turns)
    if args.print_request:
        print(json.dumps(body, indent=2))
        return 0
    key = os.environ.get("XAI_API_KEY", "").strip()
    if not key:
        print("XAI_API_KEY is not set. No request was sent.", file=sys.stderr)
        return 2
    timeout = float(os.environ.get("XAI_TIMEOUT", "240") or "240")
    try:
        payload = send(body, key, timeout)
    except Exception as exc:  # noqa: BLE001
        print(f"request failed: {_redact(str(exc), key)}", file=sys.stderr)
        return 1
    return report(body, payload)


if __name__ == "__main__":
    raise SystemExit(main())
```

## Bug report you can paste

```text
x_search from_date / to_date does not match the documented window.

Docs (https://docs.x.ai/developers/tools/x-search), still worded this way on 2026-12-06: from_date and to_date limit results to posts from 00:00 UTC on from_date up to, but not including, to_date. To search one day, set to_date to the next day. Those fields apply to keyword and semantic search. Thread fetches do not use them.

What I saw with grok-4.7 on POST https://api.x.ai/v1/responses. 14 backfill scans, as-of dates 2026-11-09 through 2026-11-26. Each call sent only the x_search tool, from_date = as-of minus 7 days, to_date = as-of minus 1 day, max_turns 3, web search off. Post times are decoded from the id: (id >> 22) + 1288834974657 milliseconds.

Of 922 posts in the citation URLs, counted once inside each scan and then summed across the 14 scans (796 different post ids; 126 show up in more than one scan), 531 were written on or after 00:00 UTC on to_date. That is 57.6% of the per-scan total, and it was true in all 14 scans. None were written before from_date 00:00 UTC. In 13 of the 14 scans the newest post was between 23:00 and 23:59 US Eastern on to_date, which fits a filter that treats to_date as inclusive and counts the day in US Eastern time, not as an exclusive UTC midnight. In the scan with to_date 2026-11-11, 27 posts were written after 2026-11-12 00:00 US Eastern (up to 07:50 UTC). The response does not say which internal function returned each URL, so those 27 could be thread fetches. The posts that land on to_date itself, in every scan, and stop just before midnight Eastern, are harder to explain that way.

I have not re-run a live call for this note. The counts are re-derived from saved responses. A one-day repro that reads XAI_API_KEY from the environment is at scripts/repro_x_search_date_filter.py in https://github.com/thinkhalo/grok-catalyst-lab (also pasted in docs/x-search-date-filter-bug.md). It does not hardcode a key.

Workaround I am using: set to_date to the day before the cutoff I actually want, turn web search off, tell the model not to open threads, and drop any call whose cited post id is dated on or after that cutoff (midnight US Eastern).
```
