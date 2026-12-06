#!/usr/bin/env python3
"""Re-derive the x_search date-filter findings from the stored scan log.

Offline by default: it reads data/calls.db and makes no network call. Every X post
ID is a Snowflake ID, so the time a post was written is read from the ID itself:
(id >> 22) + 1288834974657 is milliseconds since the Unix epoch.

  python scripts/repro_x_search_cutoff.py                # offline, from data/calls.db
  python scripts/repro_x_search_cutoff.py --json         # same, machine readable
  python scripts/repro_x_search_cutoff.py --live 2026-11-11   # optional, needs XAI_API_KEY with credits

The live check sends one request with x_search limited to a single day
(from_date = DAY, to_date = DAY + 1, which the docs describe as [DAY 00:00 UTC,
DAY+1 00:00 UTC)), then dates every returned post the same way.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from grok_catalyst_lab.lookahead import post_ids, post_time  # noqa: E402

EASTERN = ZoneInfo("America/New_York")


def _day(value: str, tz) -> datetime:
    d = date.fromisoformat(value)
    return datetime(d.year, d.month, d.day, tzinfo=tz)


def analyse(db: Path) -> dict:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    scans = {row["as_of"]: dict(row) for row in conn.execute("SELECT * FROM scans WHERE mode = 'backfill'")}
    per: dict[str, dict[str, set[int]]] = {}
    for row in conn.execute(
        "SELECT as_of, tool_citation_urls_json, citations_json FROM signals WHERE mode = 'backfill'"
    ):
        entry = per.setdefault(row["as_of"], {"returned": set(), "cited": set()})
        entry["returned"] |= post_ids(json.loads(row["tool_citation_urls_json"]))
        entry["cited"] |= post_ids([item["locator"] for item in json.loads(row["citations_json"])])
    out = {"scans": [], "late_posts": []}
    for as_of in sorted(per):
        scan = scans[as_of]
        doc_start = _day(scan["search_from"], timezone.utc)
        doc_end = _day(scan["search_to"], timezone.utc)  # documented: to_date is excluded, UTC
        et_end = _day(scan["search_to"], EASTERN) + timedelta(days=1)  # end of to_date, US Eastern
        returned = per[as_of]["returned"]
        cited = per[as_of]["cited"]
        times = {pid: post_time(pid) for pid in returned}
        newest = max(times.values()) if times else None
        record = {
            "as_of": as_of,
            "model": scan["model"],
            "from_date": scan["search_from"],
            "to_date": scan["search_to"],
            "x_search_calls": scan["x_search_calls"],
            "x_posts_fetched": scan["x_posts_fetched"],
            "returned_posts": len(returned),
            "cited_posts": len(cited),
            "before_from_date_utc": sum(1 for t in times.values() if t < doc_start),
            "on_or_after_to_date_utc": sum(1 for t in times.values() if t >= doc_end),
            "after_end_of_to_date_eastern": sum(1 for t in times.values() if t >= et_end),
            "cited_on_or_after_to_date_utc": sum(1 for pid in cited if post_time(pid) >= doc_end),
            "cited_after_end_of_to_date_eastern": sum(1 for pid in cited if post_time(pid) >= et_end),
            "newest_returned_utc": newest.isoformat() if newest else None,
            "newest_returned_eastern": newest.astimezone(EASTERN).isoformat() if newest else None,
        }
        out["scans"].append(record)
        for pid, t in sorted(times.items(), key=lambda item: item[1]):
            if t >= et_end:
                out["late_posts"].append(
                    {
                        "as_of": as_of,
                        "to_date": scan["search_to"],
                        "post_id": str(pid),
                        "posted_utc": t.isoformat(),
                        "after_documented_end": str(t - doc_end),
                        "after_end_of_to_date_eastern": str(t - et_end),
                        "cited": pid in cited,
                    }
                )
    scans_list = out["scans"]
    out["totals"] = {
        "scans": len(scans_list),
        "returned_posts": sum(s["returned_posts"] for s in scans_list),
        "on_or_after_to_date_utc": sum(s["on_or_after_to_date_utc"] for s in scans_list),
        "after_end_of_to_date_eastern": sum(s["after_end_of_to_date_eastern"] for s in scans_list),
        "before_from_date_utc": sum(s["before_from_date_utc"] for s in scans_list),
        "cited_posts": sum(s["cited_posts"] for s in scans_list),
        "cited_after_end_of_to_date_eastern": sum(s["cited_after_end_of_to_date_eastern"] for s in scans_list),
        "cited_on_or_after_to_date_utc": sum(s["cited_on_or_after_to_date_utc"] for s in scans_list),
        "scans_newest_post_in_last_hour_of_to_date_eastern": sum(
            1
            for s in scans_list
            if s["newest_returned_eastern"]
            and s["newest_returned_eastern"].startswith(s["to_date"] + "T23:")
        ),
        "scans_with_any_on_or_after_to_date_utc": sum(1 for s in scans_list if s["on_or_after_to_date_utc"]),
    }
    return out


def live(day: str) -> int:
    key = os.environ.get("XAI_API_KEY", "")
    if not key:
        print("live check skipped: XAI_API_KEY is not set")
        return 0
    from openai import OpenAI

    start = date.fromisoformat(day)
    tool = {"type": "x_search", "from_date": start.isoformat(), "to_date": (start + timedelta(days=1)).isoformat()}
    client = OpenAI(api_key=key, base_url="https://api.x.ai/v1")
    try:
        response = client.responses.create(
            model=os.environ.get("XAI_MODEL", "grok-4.7"),
            input=[{"role": "user", "content": "Find 20 recent X posts about Bitcoin. Use keyword search only, no thread fetch. List their URLs."}],
            tools=[tool],
        )
    except Exception as exc:  # noqa: BLE001
        print(f"live check failed: {type(exc).__name__}: {str(exc)[:200]}")
        return 1
    urls = list(getattr(response, "citations", None) or [])
    ids = post_ids(urls)
    doc_start, doc_end = _day(tool["from_date"], timezone.utc), _day(tool["to_date"], timezone.utc)
    outside = [pid for pid in ids if not (doc_start <= post_time(pid) < doc_end)]
    print(f"request tool: {json.dumps(tool)}")
    print(f"returned {len(ids)} post(s); outside the documented window [{doc_start.isoformat()}, {doc_end.isoformat()}): {len(outside)}")
    for pid in sorted(outside):
        print(f"  {pid} posted {post_time(pid).isoformat()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "calls.db")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--live", metavar="DAY", help="Optional one-request live check for DAY (YYYY-MM-DD).")
    args = parser.parse_args()
    if args.live:
        return live(args.live)
    result = analyse(args.db)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print("as_of       from_date   to_date     returned cited  <from(UTC) >=to(UTC) >end(ET)  newest returned (ET)")
    for s in result["scans"]:
        print(
            f"{s['as_of']}  {s['from_date']}  {s['to_date']}  {s['returned_posts']:8} {s['cited_posts']:5}  "
            f"{s['before_from_date_utc']:10} {s['on_or_after_to_date_utc']:9} {s['after_end_of_to_date_eastern']:8}  "
            f"{s['newest_returned_eastern']}"
        )
    print("totals:", json.dumps(result["totals"]))
    print("posts dated after the end of to_date even in US Eastern time:")
    for p in result["late_posts"]:
        print(f"  {p['post_id']} posted {p['posted_utc']} (+{p['after_end_of_to_date_eastern']} past end of {p['to_date']} ET) cited={p['cited']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
