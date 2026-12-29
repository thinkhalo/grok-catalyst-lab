"""Historical paper fills stay on the original window."""

from __future__ import annotations

import json
from datetime import date, timedelta

from grok_catalyst_lab.cli import apply_lookahead_exclusions, main
from grok_catalyst_lab.models import Catalyst, Citation, Outcome, ScanResult, TradeIdea
from grok_catalyst_lab.paper import PriceBook, evaluate, required_price_window
from grok_catalyst_lab.store import LabStore


def _weekdays(start: date, end: date) -> list[str]:
    days = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            days.append(day.isoformat())
        day += timedelta(days=1)
    return days


def _write_book(path, days, nvda_base=100.0, spy_base=200.0):
    payload = {
        "benchmark": "SPY",
        "series": {
            "NVDA": [{"date": day, "close": nvda_base + index} for index, day in enumerate(days)],
            "SPY": [{"date": day, "close": spy_base + index * 0.1} for index, day in enumerate(days)],
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _log_call(db, as_of, ticker="NVDA"):
    idea = TradeIdea(
        ticker=ticker,
        direction="long",
        thesis="Synthetic paper call.",
        sentiment=0.4,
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
    scan = ScanResult(
        as_of=as_of,
        watchlist=[ticker],
        ideas=[idea],
        mode="fixture",
        model="fixture",
        input_hash="synthetic",
        fixture_id="window",
    )
    store = LabStore(db)
    store.add_scan(scan)
    store.close()


def test_refresh_with_a_short_window_keeps_the_original_fill(tmp_path):
    db = tmp_path / "calls.db"
    full = tmp_path / "full.json"
    short = tmp_path / "short.json"
    as_of = date(2026, 5, 1)
    days = _weekdays(as_of, as_of + timedelta(days=220))
    _write_book(full, days)
    cutoff = (as_of + timedelta(days=70)).isoformat()
    _write_book(short, [day for day in days if day >= cutoff], nvda_base=300.0, spy_base=400.0)
    _log_call(db, as_of.isoformat())

    assert main(["lab", "score", "--db", str(db), "--prices", str(full)]) == 0
    store = LabStore(db)
    original = store.outcomes()[0]
    store.close()
    assert original["status"] == "scored"
    assert original["scoring_version"] == "paper-v2"
    assert original["price_source"] == "fixture"
    assert original["benchmark"] == "SPY"

    assert main(["lab", "score", "--db", str(db), "--prices", str(short)]) == 0
    store = LabStore(db)
    refreshed = store.outcomes()[0]
    store.close()
    for key in ("entry_date", "exit_date", "entry_price", "exit_price", "hit", "asset_return", "benchmark_return", "excess_return"):
        assert refreshed[key] == original[key]


def test_unseen_old_call_with_truncated_history_is_not_filled(tmp_path, capsys):
    db = tmp_path / "calls.db"
    short = tmp_path / "short.json"
    as_of = date(2026, 5, 1)
    days = _weekdays(as_of + timedelta(days=70), as_of + timedelta(days=220))
    _write_book(short, days)
    _log_call(db, as_of.isoformat())

    code = main(["lab", "score", "--db", str(db), "--prices", str(short)])
    assert code == 1
    err = capsys.readouterr().err
    assert "price history starts too late" in err
    store = LabStore(db)
    assert store.outcomes() == []
    store.close()


def test_recent_call_stays_pending_then_scores(tmp_path):
    db = tmp_path / "calls.db"
    pending_prices = tmp_path / "pending.json"
    ready_prices = tmp_path / "ready.json"
    as_of = "2026-11-20"
    pending_days = ["2026-11-21", "2026-11-24"]
    ready_days = ["2026-11-21", "2026-11-24", "2026-11-25", "2026-11-26"]
    _write_book(pending_prices, pending_days)
    _write_book(ready_prices, ready_days)
    _log_call(db, as_of)

    assert main(["lab", "score", "--db", str(db), "--prices", str(pending_prices)]) == 0
    store = LabStore(db)
    assert store.outcomes()[0]["status"] == "insufficient_history"
    store.close()

    assert main(["lab", "score", "--db", str(db), "--prices", str(ready_prices)]) == 0
    store = LabStore(db)
    row = store.outcomes()[0]
    store.close()
    assert row["status"] == "scored"
    assert row["entry_date"] == "2026-11-21"
    assert row["exit_date"] == "2026-11-26"


def test_weekend_crypto_entry_uses_prior_benchmark_close():
    from grok_catalyst_lab.models import Bar
    from grok_catalyst_lab.store import StoredSignal

    signal = StoredSignal(
        id=1,
        created_at="2026-03-06T00:00:00+00:00",
        ticker="BTC-USD",
        direction="long",
        thesis="weekend",
        sentiment=0.1,
        confidence=0.5,
        horizon="swing",
        as_of="2026-03-06",
        mode="live",
        model="grok",
        input_hash="a",
        decision_hash="b",
        catalysts=[],
        citations=[],
        tool_citation_urls=[],
    )
    book = PriceBook(
        benchmark="SPY",
        series={
            "BTC-USD": [
                Bar("2026-03-07", 100),
                Bar("2026-03-08", 101),
                Bar("2026-03-09", 102),
                Bar("2026-03-10", 110),
            ],
            "SPY": [
                Bar("2026-03-06", 200),
                Bar("2026-03-09", 202),
                Bar("2026-03-10", 204),
            ],
        },
        source="fixture",
    )
    outcome = evaluate(signal, book)
    assert outcome.status == "scored"
    assert outcome.entry_date == "2026-03-07"
    assert outcome.benchmark_return == (204 - 200) / 200


def test_redacted_lookahead_exclusion_stays_excluded():
    from grok_catalyst_lab.models import Citation
    from grok_catalyst_lab.store import StoredSignal

    signal = StoredSignal(
        id=7,
        created_at="2026-11-20T00:00:00+00:00",
        ticker="NVDA",
        direction="long",
        thesis="late",
        sentiment=0.1,
        confidence=0.5,
        horizon="swing",
        as_of="2026-11-20",
        mode="live",
        model="grok",
        input_hash="a",
        decision_hash="b",
        catalysts=[],
        citations=[Citation(source_id="1", kind="x_post", locator="[dropped]", excerpt="[dropped]")],
        tool_citation_urls=[],
    )
    previous = [{"signal_id": 7, "status": "excluded_lookahead"}]
    kept = apply_lookahead_exclusions(
        [signal],
        [Outcome(signal_id=7, status="scored", entry_date="2026-11-21")],
        previous,
    )
    assert kept[0].status == "excluded_lookahead"


def test_required_window_covers_oldest_call_and_prior_benchmark():
    from grok_catalyst_lab.store import StoredSignal

    signal = StoredSignal(
        id=1,
        created_at="2026-05-01T00:00:00+00:00",
        ticker="NVDA",
        direction="long",
        thesis="x",
        sentiment=0.1,
        confidence=0.5,
        horizon="swing",
        as_of="2026-05-01",
        mode="backfill",
        model="grok",
        input_hash="a",
        decision_hash="b",
        catalysts=[],
        citations=[],
        tool_citation_urls=[],
    )
    start, end = required_price_window([signal], today=date(2026, 12, 29))
    assert start == "2026-04-24"
    assert end == "2026-12-29"
