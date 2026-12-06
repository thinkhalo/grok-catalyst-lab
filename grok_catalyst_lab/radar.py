"""Catalyst radar.

Fixture mode replays a recorded model payload so the lab can run with no key.
Live mode asks Grok, with X search and web search enabled, for one idea per
watchlist name.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from grok_catalyst_lab.identity import input_fingerprint
from grok_catalyst_lab.models import IdeaBatch, ScanResult, TradeIdea
from grok_catalyst_lab.parsing import ParseError, parse_ideas, parse_json_object
from grok_catalyst_lab.prompts import build_radar_prompt
from grok_catalyst_lab.schema import schema_for
from grok_catalyst_lab.xai_client import XaiClient

PACKAGE_FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_watchlist(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = data["symbols"] if isinstance(data, dict) else data
    if not isinstance(raw, list):
        raise ValueError("watchlist must be a list of symbols")
    symbols: list[str] = []
    for item in raw:
        symbol = str(item).strip().upper()
        if symbol and symbol not in symbols:
            symbols.append(symbol)
    if not symbols:
        raise ValueError("watchlist is empty")
    return symbols


def scan_fixture(path: Path | None = None) -> ScanResult:
    recording_path = path or (PACKAGE_FIXTURES / "recorded_scan.json")
    payload = json.loads(recording_path.read_text(encoding="utf-8"))
    return scan_from_payload(payload, mode="fixture")


def scan_from_payload(payload: dict[str, Any], *, mode: str) -> ScanResult:
    model_json = payload.get("model_json")
    if not isinstance(model_json, dict):
        raise ParseError("recording is missing model_json")
    ideas = parse_ideas(model_json)
    watchlist = [str(symbol).upper() for symbol in payload.get("watchlist") or []]
    ideas = _keep_watchlist(ideas, watchlist)
    as_of = str(payload.get("as_of") or "")
    fixture_id = str(payload.get("fixture_id") or mode)
    urls = [str(url) for url in payload.get("tool_citation_urls") or []]
    return ScanResult(
        as_of=as_of,
        watchlist=watchlist,
        ideas=ideas,
        mode=mode,
        model=str(payload.get("model") or "fixture"),
        input_hash=input_fingerprint(watchlist, as_of, fixture_id),
        fixture_id=fixture_id,
        tool_citation_urls=urls,
        raw_json=json.dumps(model_json, sort_keys=True),
    )


def scan_live(
    client: XaiClient,
    watchlist: list[str],
    *,
    as_of: str | None = None,
    lookback_days: int = 7,
    strict_asof: bool = False,
    rerun: bool = False,
) -> ScanResult:
    """One live scan.

    ``strict_asof`` is the backfill mode: the as-of date is in the past, so the
    search window ends before it, web search is off (it has no date filter), and
    the prompt states the date rule.
    """
    as_of_text = as_of or datetime.now(timezone.utc).date().isoformat()
    if strict_asof:
        start, end = _strict_window(as_of_text, lookback_days)
    else:
        start, end = _search_window(as_of_text, lookback_days)
    prompt = build_radar_prompt(watchlist, as_of_text, strict_asof=strict_asof)
    raw = client.complete_json(
        prompt,
        schema_for(IdeaBatch),
        schema_name="catalyst_ideas",
        search=True,
        from_date=start,
        to_date=end,
        web_search=not strict_asof,
    )
    ideas = _keep_watchlist(parse_ideas(parse_json_object(raw.text)), watchlist)
    urls = list(raw.citation_urls)
    return ScanResult(
        as_of=as_of_text,
        watchlist=list(watchlist),
        ideas=ideas,
        mode=("rerun" if rerun else "backfill") if strict_asof else "live",
        model=client.model,
        input_hash=input_fingerprint(watchlist, as_of_text, "live", search_from=start, search_to=end),
        fixture_id="live",
        tool_citation_urls=urls,
        raw_json=raw.text,
        usage=dict(raw.usage),
        search_from=start,
        search_to=end,
    )


def weekdays(start: str, end: str) -> list[str]:
    """Monday to Friday dates from ``start`` through ``end``, inclusive."""
    day = date.fromisoformat(start)
    last = date.fromisoformat(end)
    out: list[str] = []
    while day <= last:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def load_scripted_advice(path: Path | None = None) -> dict[str, Any]:
    recording_path = path or (PACKAGE_FIXTURES / "recorded_scan.json")
    payload = json.loads(recording_path.read_text(encoding="utf-8"))
    advice = payload.get("scripted_advice") or {}
    if not isinstance(advice, dict):
        raise ParseError("scripted_advice must be an object keyed by ticker")
    return advice


def _keep_watchlist(ideas: list[TradeIdea], watchlist: list[str]) -> list[TradeIdea]:
    if not watchlist:
        return ideas
    allowed = {symbol.upper() for symbol in watchlist}
    return [idea for idea in ideas if idea.ticker in allowed]


def _search_window(as_of: str, lookback_days: int) -> tuple[str, str]:
    """xAI treats ``to_date`` as exclusive, so the end is the day after as_of."""
    end = date.fromisoformat(as_of)
    start = end - timedelta(days=max(1, lookback_days))
    return start.isoformat(), (end + timedelta(days=1)).isoformat()


def _strict_window(as_of: str, lookback_days: int) -> tuple[str, str]:
    """Search window for a backfill date.

    A probe showed that ``to_date`` is inclusive and that the tool's days end at
    23:59:59 US Eastern, so ending the window the day before the as-of date
    stops at as-of midnight Eastern. The post-id audit in ``lookahead`` is the
    check that matters, not this window.
    """
    as_of_day = date.fromisoformat(as_of)
    start = as_of_day - timedelta(days=max(1, lookback_days))
    return start.isoformat(), (as_of_day - timedelta(days=1)).isoformat()
