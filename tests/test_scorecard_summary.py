"""Scorecard summary counts and freshness stay tied to each source."""

from __future__ import annotations

import json
import time
from datetime import date, timedelta

from grok_catalyst_lab.cli import _live_card, _live_meta, main
from grok_catalyst_lab.models import Catalyst, Citation, ScanResult, TradeIdea
from grok_catalyst_lab.site import render_site
from grok_catalyst_lab.store import LabStore


def _idea(ticker: str) -> TradeIdea:
    return TradeIdea(
        ticker=ticker,
        direction="long",
        thesis="Synthetic paper call.",
        sentiment=0.2,
        confidence=0.6,
        horizon="swing",
        catalysts=[Catalyst(category="other", summary="synthetic", citation_ids=["1"])],
        citations=[
            Citation(
                source_id="1",
                kind="web",
                locator="https://example.test/synthetic",
                excerpt="Synthetic paper call.",
            )
        ],
    )


def _scan(as_of: str, mode: str, tickers: list[str]) -> ScanResult:
    return ScanResult(
        as_of=as_of,
        watchlist=tickers,
        ideas=[_idea(ticker) for ticker in tickers],
        mode=mode,
        model="grok-4.7" if mode != "fixture" else "fixture",
        input_hash=f"{mode}-{as_of}",
        fixture_id=mode,
    )


def _log(store: LabStore, as_of: str, mode: str, tickers: list[str], *, scan_log: bool = True) -> None:
    scan = _scan(as_of, mode, tickers)
    ids = store.add_scan(scan)
    if scan_log:
        store.add_scan_log(scan, len(ids))


def _prices(path, start: date, end: date) -> None:
    weekdays = []
    calendar = []
    day = start
    while day <= end:
        calendar.append(day.isoformat())
        if day.weekday() < 5:
            weekdays.append(day.isoformat())
        day += timedelta(days=1)
    series = {
        ticker: [{"date": item, "close": 100.0 + index} for index, item in enumerate(weekdays)]
        for ticker in ["AAPL", "MSFT", "NVDA", "SPY"]
    }
    for ticker in ["BTC-USD", "ETH-USD"]:
        series[ticker] = [{"date": item, "close": 100.0 + index} for index, item in enumerate(calendar)]
    path.write_text(json.dumps({"benchmark": "SPY", "series": series}), encoding="utf-8")


WATCH = ["AAPL", "MSFT", "NVDA", "BTC-USD", "ETH-USD"]


def test_summary_names_backfill_daily_and_build_separately(tmp_path):
    live_db = tmp_path / "calls.db"
    build_db = tmp_path / "build.db"
    fixture_db = tmp_path / "fixture.db"
    prices = tmp_path / "prices.json"
    _prices(prices, date(2026, 11, 1), date(2026, 12, 20))

    store = LabStore(live_db)
    start = date(2026, 11, 9)
    logged = 0
    day = start
    while logged < 70:
        if day.weekday() < 5:
            _log(store, day.isoformat(), "backfill", WATCH)
            logged += 5
        day += timedelta(days=1)
    _log(store, "2026-12-06", "live", WATCH)
    store.close()

    build = LabStore(build_db)
    _log(build, "2026-12-10", "grok_build", WATCH)
    build.close()

    assert main(["radar", "scan", "--fixture", "--db", str(fixture_db)]) == 0
    assert main(["lab", "score", "--db", str(fixture_db)]) == 0
    assert main(["lab", "score", "--db", str(live_db), "--prices", str(prices)]) == 0
    assert main(["lab", "score", "--db", str(build_db), "--prices", str(prices)]) == 0

    out = tmp_path / "scorecard.html"
    assert (
        main(
            [
                "lab",
                "report",
                "--db",
                str(live_db),
                "--fixture-db",
                str(fixture_db),
                "--build-db",
                str(build_db),
                "--html",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    page = out.read_text(encoding="utf-8")
    live = page[page.index('id="live"') : page.index('id="fixture"')]
    assert "75 API calls" in live
    assert "backfill" in live
    assert "daily" in live
    assert "5 Grok Build calls are shown separately" in live
    assert "Paper evaluation of real model calls" in live
    assert "Paper-only results" in page[: page.index("Hit rate")]
    md = tmp_path / "report.md"
    html = tmp_path / "report.html"
    assert main(["lab", "report", "--db", str(fixture_db), "--out", str(md)]) == 0
    assert main(["lab", "report", "--db", str(fixture_db), "--html", "--out", str(html)]) == 0
    assert "Paper-only results" in md.read_text(encoding="utf-8")
    assert md.read_text(encoding="utf-8").index("Paper-only results") < md.read_text(encoding="utf-8").index("Hit rate")
    assert html.read_text(encoding="utf-8").index("Paper-only results") < html.read_text(encoding="utf-8").index("Hit rate")


def test_build_and_score_refresh_do_not_move_daily_collection(tmp_path):
    live_db = tmp_path / "calls.db"
    build_db = tmp_path / "build.db"
    fixture_db = tmp_path / "fixture.db"
    prices = tmp_path / "prices.json"
    _prices(prices, date(2026, 11, 1), date(2026, 12, 20))

    store = LabStore(live_db)
    _log(store, "2026-12-06", "live", ["NVDA"])
    store.close()
    assert main(["lab", "score", "--db", str(live_db), "--prices", str(prices)]) == 0

    store = LabStore(live_db)
    before = _live_meta(store)
    store.close()

    time.sleep(1.1)
    build = LabStore(build_db)
    _log(build, "2026-12-10", "grok_build", ["NVDA"])
    build.close()
    assert main(["lab", "score", "--db", str(build_db), "--prices", str(prices)]) == 0

    store = LabStore(live_db)
    after_build = _live_meta(store)
    store.close()
    assert after_build.daily_collection_at == before.daily_collection_at

    time.sleep(1.1)
    assert main(["lab", "score", "--db", str(live_db), "--prices", str(prices)]) == 0
    store = LabStore(live_db)
    after_score = _live_meta(store)
    store.close()
    assert after_score.daily_collection_at == before.daily_collection_at
    assert after_score.daily_score_at != before.daily_score_at

    assert main(["radar", "scan", "--fixture", "--db", str(fixture_db)]) == 0
    assert main(["lab", "score", "--db", str(fixture_db)]) == 0
    out = tmp_path / "fresh.html"
    assert (
        main(
            [
                "lab",
                "report",
                "--db",
                str(live_db),
                "--fixture-db",
                str(fixture_db),
                "--build-db",
                str(build_db),
                "--html",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    live = out.read_text(encoding="utf-8")
    live = live[live.index('id="live"') : live.index('id="fixture"')]
    assert "Grok Build collection" in live
    store = LabStore(live_db)
    meta = _live_meta(store)
    card = _live_card(store)
    store.close()
    page = render_site(card, card, meta)
    assert "Daily API collection" in page


def test_missing_scan_metadata_still_names_logged_daily_calls(tmp_path):
    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    fixture_db = tmp_path / "fixture.db"
    _prices(prices, date(2026, 11, 1), date(2026, 12, 20))
    store = LabStore(db)
    _log(store, "2026-11-09", "backfill", WATCH)
    _log(store, "2026-12-06", "live", WATCH, scan_log=False)
    store.close()
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0
    assert main(["radar", "scan", "--fixture", "--db", str(fixture_db)]) == 0
    assert main(["lab", "score", "--db", str(fixture_db)]) == 0
    out = tmp_path / "missing.html"
    assert (
        main(
            [
                "lab",
                "report",
                "--db",
                str(db),
                "--fixture-db",
                str(fixture_db),
                "--html",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    live = out.read_text(encoding="utf-8")
    live = live[live.index('id="live"') : live.index('id="fixture"')]
    assert "10 API calls" in live
    assert "daily" in live
    assert "scan count unknown" in live
