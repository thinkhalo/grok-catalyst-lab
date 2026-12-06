"""Build a Grok Build inputs file from saved X search responses.

An agent (or a person) runs the X full-archive search for each symbol with the
window from ``plan``, saves each raw response as ``<SYMBOL>__<page>.json`` in one
folder, and ``build`` turns the folder into ``data/build_inputs/<as_of>.json``.
Every post is dated from its ``created_at`` and from its post ID, and anything at
or after the cutoff, or before the window, is refused rather than dropped quietly.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from grok_catalyst_lab.lookahead import cutoff_for, post_time

MODE = "grok_build"


class InputsError(ValueError):
    pass


def load_config(path: Path) -> dict[str, Any]:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    symbols = [str(item).strip().upper() for item in config.get("symbols", [])]
    if not symbols:
        raise InputsError(f"{path} has no symbols")
    queries = config.get("x_queries", {})
    for symbol in symbols:
        queries.setdefault(symbol, f"({symbol.split('-')[0]}) lang:en -is:retweet")
    config["symbols"], config["x_queries"] = symbols, queries
    return config


def window(as_of: str, lookback_days: int) -> tuple[datetime, datetime]:
    cutoff = cutoff_for(MODE, as_of)
    start_day = date.fromisoformat(as_of) - timedelta(days=lookback_days)
    start = cutoff.replace(year=start_day.year, month=start_day.month, day=start_day.day)
    return start.astimezone(timezone.utc), cutoff.astimezone(timezone.utc)


def _z(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def plan(config: dict[str, Any], as_of: str) -> dict[str, Any]:
    start, end = window(as_of, int(config.get("lookback_days", 7)))
    calls = []
    for symbol in config["symbols"]:
        calls.append(
            {
                "symbol": symbol,
                "save_as": f"{symbol}__<page>.json",
                "pages": int(config.get("pages_per_symbol", 2)),
                "tool": "search_posts_all",
                "arguments": {
                    "query": config["x_queries"][symbol],
                    "start_time": _z(start),
                    "end_time": _z(end),
                    "max_results": int(config.get("results_per_page", 25)),
                    "sort_order": "relevancy",
                    "post.fields": ["created_at", "author_id", "lang", "public_metrics", "note_post", "conversation_id"],
                    "expansions": ["author_id"],
                    "user.fields": ["username", "name", "verified"],
                },
                "next_pages": "pass the previous response's meta.next_token as pagination_token",
            }
        )
    return {"as_of": as_of, "cutoff_utc": _z(end), "window_start_utc": _z(start), "calls": calls}


def _response(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    start = text.find('{"data"')
    if start < 0:
        start = text.find("{")
    if start < 0:
        raise InputsError(f"{path.name} has no JSON object")
    doc, _ = json.JSONDecoder().raw_decode(text[start:])
    if "data" not in doc:
        doc["data"] = []
    return doc


def build(config: dict[str, Any], as_of: str, raw_dir: Path) -> dict[str, Any]:
    start, end = window(as_of, int(config.get("lookback_days", 7)))
    files = sorted(Path(raw_dir).glob("*__*.json"))
    if not files:
        raise InputsError(f"no <SYMBOL>__<page>.json files in {raw_dir}")
    posts: dict[str, dict[str, Any]] = {}
    users: dict[str, dict[str, Any]] = {}
    bad: list[str] = []
    calls = 0
    for path in files:
        symbol = path.name.split("__", 1)[0].upper()
        if symbol not in config["symbols"]:
            raise InputsError(f"{path.name}: {symbol} is not in the config symbols")
        doc = _response(path)
        calls += 1
        for user in doc.get("includes", {}).get("users", []):
            users[str(user["id"])] = user
        for post in doc["data"]:
            pid = str(post["id"])
            created = datetime.fromisoformat(str(post["created_at"]).replace("Z", "+00:00"))
            from_id = post_time(int(pid))
            if not (start <= created < end) or not (start <= from_id < end):
                bad.append(f"{pid} ({post['created_at']})")
                continue
            entry = posts.setdefault(pid, {"post": post, "symbols": []})
            if symbol not in entry["symbols"]:
                entry["symbols"].append(symbol)
    if bad:
        raise InputsError(f"{len(bad)} post(s) are outside [{_z(start)}, {_z(end)}): {bad[:5]}")
    out = []
    for pid, entry in posts.items():
        post = entry["post"]
        user = users.get(str(post.get("author_id")), {})
        note = post.get("note_tweet") or {}
        out.append(
            {
                "id": pid,
                "url": f"https://x.com/{user.get('username', 'i')}/status/{pid}",
                "author_id": str(post.get("author_id", "")),
                "author": user.get("username"),
                "author_name": user.get("name"),
                "created_at": post["created_at"],
                "matched_symbols": sorted(entry["symbols"]),
                "text": note.get("text") or post.get("text", ""),
                "is_long_post": bool(note),
                "public_metrics": {
                    key: value
                    for key, value in (post.get("public_metrics") or {}).items()
                    if key in ("like_count", "reply_count", "retweet_count", "quote_count")
                },
            }
        )
    out.sort(key=lambda item: item["created_at"])
    return {
        "mode": MODE,
        "as_of": as_of,
        "cutoff_utc": _z(end),
        "cutoff_local": f"{as_of}T00:00:00 America/New_York",
        "window_start_utc": _z(start),
        "watchlist": config["symbols"],
        "gathered_with": "X full-archive search (search_posts_all), relevancy order, start_time and end_time set to the window",
        "queries": {symbol: config["x_queries"][symbol] for symbol in config["symbols"]},
        "search_calls": calls,
        "post_count": len(out),
        "posts": out,
    }
