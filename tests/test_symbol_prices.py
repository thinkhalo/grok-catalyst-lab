"""A missing symbol must not inherit another symbol's prices."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.models import Bar, Catalyst, Citation, ScanResult, TradeIdea
from grok_catalyst_lab.paper import PriceBook, bars_from_closes, close_column
from grok_catalyst_lab.store import LabStore


def _frame(columns: dict[str, list[float]], dates: list[str]):
    index = pd.to_datetime(dates)
    return pd.concat({"Close": pd.DataFrame(columns, index=index)}, axis=1)


def _log_nvda(db):
    idea = TradeIdea(
        ticker="NVDA",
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
        as_of="2026-11-20",
        watchlist=["NVDA"],
        ideas=[idea],
        mode="fixture",
        model="fixture",
        input_hash="synthetic",
        fixture_id="symbol",
    )
    store = LabStore(db)
    store.add_scan(scan)
    store.close()


def test_omitted_batch_column_retries_the_missing_symbol(monkeypatch):
    dates = ["2026-11-21", "2026-11-24", "2026-11-25", "2026-11-26"]
    spy_only = _frame({"SPY": [10.0, 10.1, 10.2, 10.3]}, dates)
    nvda_retry = pd.DataFrame({"Close": [20.0, 21.0, 22.0, 23.0]}, index=pd.to_datetime(dates))
    calls: list[object] = []

    def fake_download(symbols, *args, **kwargs):
        calls.append(symbols)
        names = symbols if isinstance(symbols, list) else [symbols]
        if names == ["NVDA"]:
            return nvda_retry
        return spy_only

    monkeypatch.setattr("yfinance.download", fake_download)
    book = PriceBook.from_yfinance(["NVDA"], "2026-11-01", "2026-11-30")
    assert ["NVDA"] in calls or "NVDA" in calls
    assert [bar.close for bar in book.series["NVDA"]] == [20.0, 21.0, 22.0, 23.0]
    assert [bar.close for bar in book.series["SPY"]] == [10.0, 10.1, 10.2, 10.3]


def test_failed_retry_names_the_missing_symbol_and_leaves_outcomes(tmp_path, monkeypatch, capsys):
    db = tmp_path / "calls.db"
    _log_nvda(db)
    prices = tmp_path / "seed.json"
    prices.write_text(
        json.dumps(
            {
                "benchmark": "SPY",
                "series": {
                    "NVDA": [
                        {"date": "2026-11-21", "close": 100},
                        {"date": "2026-11-24", "close": 101},
                        {"date": "2026-11-25", "close": 102},
                        {"date": "2026-11-26", "close": 103},
                    ],
                    "SPY": [
                        {"date": "2026-11-21", "close": 200},
                        {"date": "2026-11-24", "close": 200},
                        {"date": "2026-11-25", "close": 200},
                        {"date": "2026-11-26", "close": 200},
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0
    store = LabStore(db)
    original = store.outcomes()
    store.close()

    dates = ["2026-11-21"]
    spy_only = _frame({"SPY": [10.0]}, dates)

    class _Empty:
        empty = True

    def fake_download(symbols, *args, **kwargs):
        names = symbols if isinstance(symbols, list) else [symbols]
        if names == ["NVDA"] or names == ["NVDA".upper()]:
            return _Empty()
        return spy_only

    monkeypatch.setattr("yfinance.download", fake_download)
    code = main(
        [
            "lab",
            "score",
            "--db",
            str(db),
            "--source",
            "yfinance",
            "--start",
            "2026-11-01",
            "--end",
            "2026-11-30",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "NVDA" in err
    store = LabStore(db)
    assert store.outcomes() == original
    store.close()


def test_labeled_single_column_and_single_symbol_series_still_work():
    labeled = pd.DataFrame({"NVDA": [10.0, 11.0]}, index=pd.to_datetime(["2026-11-21", "2026-11-24"]))
    assert [bar.close for bar in bars_from_closes(labeled, "NVDA")] == [10.0, 11.0]

    unlabeled = pd.Series([10.0, 11.0], index=pd.to_datetime(["2026-11-21", "2026-11-24"]))
    assert [bar.close for bar in bars_from_closes(unlabeled, "NVDA", allow_unlabeled=True)] == [10.0, 11.0]
    with pytest.raises(RuntimeError, match="no close series for NVDA"):
        close_column(unlabeled, "NVDA", allow_unlabeled=False)

    spy_only = pd.DataFrame({"SPY": [10.0]}, index=pd.to_datetime(["2026-11-21"]))
    with pytest.raises(RuntimeError, match="no close series for NVDA"):
        close_column(spy_only, "NVDA")
    assert bars_from_closes(pd.DataFrame({"SPY": [10.0]}, index=pd.to_datetime(["2026-11-21"])), "SPY") == [
        Bar("2026-11-21", 10.0)
    ]
