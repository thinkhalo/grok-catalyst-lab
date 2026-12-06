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
  XAI_API_KEY=... python scripts/repro_x_search_date_filter.py --save-raw /tmp/x-search-repro.json 2026-11-24

No request is sent unless XAI_API_KEY is set and --print-request is omitted.
--save-raw PATH writes the request body and the response JSON after a successful
call. The API key is only a header, and if it appears in the saved text it is
replaced. The older scan counts in docs/x-search-date-filter-bug.md come from
data/calls.db. A live run of this script on 2026-12-06 is in that same note.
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
from pathlib import Path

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


def save_raw(path: str, body: dict, payload: dict, key: str = "") -> None:
    """Write the request body and response. The API key is not part of either."""
    text = json.dumps({"request": body, "response": payload}, indent=2) + "\n"
    if key:
        text = text.replace(key, "[redacted]")
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")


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
    parser.add_argument(
        "--save-raw",
        metavar="PATH",
        help="After a successful call, write the request body and response JSON to PATH.",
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
    if args.save_raw:
        save_raw(args.save_raw, body, payload, key)
    return report(body, payload)


if __name__ == "__main__":
    raise SystemExit(main())
