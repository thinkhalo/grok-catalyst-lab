"""Regressions for the three Codex findings on the scoring handoff."""

from __future__ import annotations

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.models import Bar, Catalyst, Citation, ScanResult, TradeIdea
from grok_catalyst_lab.paper import NYSE_HOLIDAYS, PriceBook, evaluate, first_session_after
from grok_catalyst_lab.scoring import build_scorecard
from grok_catalyst_lab.site import LiveMeta, render_site
from grok_catalyst_lab.store import LabStore, StoredSignal


def _signal(as_of: str, ticker: str = "NVDA") -> StoredSignal:
    return StoredSignal(
        id=1,
        created_at="2026-07-02T00:00:00+00:00",
        ticker=ticker,
        direction="long",
        thesis="Synthetic paper call.",
        sentiment=0.2,
        confidence=0.6,
        horizon="swing",
        as_of=as_of,
        mode="backfill",
        model="grok",
        input_hash="a",
        decision_hash="b",
        catalysts=[],
        citations=[],
        tool_citation_urls=[],
    )


def _log(db, as_of: str) -> None:
    idea = TradeIdea(
        ticker="NVDA",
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
    scan = ScanResult(
        as_of=as_of,
        watchlist=["NVDA"],
        ideas=[idea],
        mode="fixture",
        model="fixture",
        input_hash="synthetic",
        fixture_id="review",
    )
    store = LabStore(db)
    store.add_scan(scan)
    store.close()


def test_independence_day_observed_friday_is_not_treated_as_truncated_history():
    assert "2026-07-03" in NYSE_HOLIDAYS
    assert first_session_after("NVDA", "2026-07-02") == "2026-07-06"
    book = PriceBook(
        benchmark="SPY",
        series={
            "NVDA": [
                Bar("2026-07-06", 100),
                Bar("2026-07-07", 101),
                Bar("2026-07-08", 102),
                Bar("2026-07-09", 110),
            ],
            "SPY": [
                Bar("2026-07-02", 200),
                Bar("2026-07-06", 201),
                Bar("2026-07-07", 202),
                Bar("2026-07-08", 203),
                Bar("2026-07-09", 204),
            ],
        },
    )
    outcome = evaluate(_signal("2026-07-02"), book)
    assert outcome.status == "scored"
    assert outcome.entry_date == "2026-07-06"
    assert outcome.exit_date == "2026-07-09"


def test_partial_yfinance_window_keeps_the_supplied_end(tmp_path, monkeypatch):
    db = tmp_path / "calls.db"
    _log(db, "2026-11-20")
    seen: dict[str, str] = {}

    def fake_download(symbols, start, end, benchmark="SPY"):
        seen["start"] = start
        seen["end"] = end
        days = ["2026-11-21", "2026-11-24", "2026-11-25", "2026-11-26"]
        return PriceBook(
            benchmark="SPY",
            series={
                "NVDA": [Bar(day, 100.0 + index) for index, day in enumerate(days)],
                "SPY": [Bar(day, 200.0) for day in days],
            },
            source="yfinance",
            window_start=start,
            window_end=end,
        )

    monkeypatch.setattr(PriceBook, "from_yfinance", staticmethod(fake_download))
    assert main(["lab", "score", "--db", str(db), "--source", "yfinance", "--end", "2026-11-30"]) == 0
    assert seen["end"] == "2026-11-30"
    assert seen["start"] != "2026-11-30"


def test_backfill_only_scorecard_does_not_reuse_backfill_time_as_daily_score():
    card = build_scorecard([], [], [], [])
    meta = LiveMeta(
        last_score_at="2026-12-20T22:00:00+00:00",
        backfill_score_at="2026-12-20T22:00:00+00:00",
        daily_score_at=None,
        by_mode={"backfill": card},
    )
    page = render_site(card, card, meta)
    live = page[page.index('id="live"') : page.index('id="fixture"')]
    daily = live.split("Daily API score</span> <strong>", 1)[1].split("</strong>", 1)[0]
    backfill = live.split("Backfill score</span> <strong>", 1)[1].split("</strong>", 1)[0]
    assert daily == "last scan time unknown"
    assert backfill == "2026-12-20 22:00 UTC"
