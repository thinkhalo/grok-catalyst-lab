import json
from types import SimpleNamespace

import pytest

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.paper import PriceBook
from grok_catalyst_lab.posts import FetchError, PostFetcher
from grok_catalyst_lab.radar import scan_live
from grok_catalyst_lab.store import LabStore
from grok_catalyst_lab.xai_client import XaiClient

EARLY_POST = 2123622979850375275


def _idea():
    return {
        "ticker": "NVDA",
        "direction": "short",
        "thesis": "Leadership turmoil, with a 5% drop noted.",
        "sentiment": -0.4,
        "confidence": 0.6,
        "horizon": "swing",
        "catalysts": [{"category": "other", "summary": "turmoil", "citation_ids": ["1"]}],
        "citations": [
            {
                "source_id": "1",
                "kind": "x_post",
                "locator": str(EARLY_POST),
                "excerpt": "Jensen resigned from his position",
            }
        ],
    }


class _SDK:
    def __init__(self):
        self.responses = self

    def create(self, **kwargs):
        usage = SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
            cost_in_usd_ticks=6_000_000_000,
            server_side_tool_usage_details={"x_search_calls": 4, "x_posts_fetched": 30},
        )
        payload = {"ideas": [_idea()]}
        return SimpleNamespace(
            output_text=json.dumps(payload),
            usage=usage,
            citations=[f"https://x.com/i/status/{EARLY_POST}"],
        )


def _write_prices(path):
    dates = [f"2026-11-{day:02d}" for day in range(21, 31)]
    payload = {
        "benchmark": "SPY",
        "series": {
            "NVDA": [{"date": day, "close": 100.0 + i} for i, day in enumerate(dates)],
            "SPY": [{"date": day, "close": 100.0} for day in dates],
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_yfinance_empty_download_raises(monkeypatch):
    class _Empty:
        empty = True

    monkeypatch.setattr(
        "yfinance.download",
        lambda *args, **kwargs: _Empty(),
    )
    with pytest.raises(RuntimeError, match="price download returned no rows"):
        PriceBook.from_yfinance(["NVDA"], "2026-11-01", "2026-11-30")


def test_yfinance_missing_symbol_raises(monkeypatch):
    import pandas as pd

    idx = pd.to_datetime(["2026-11-21"])
    spy_only = pd.concat(
        {"Close": pd.DataFrame({"NVDA": [float("nan")], "SPY": [10.0]}, index=idx)},
        axis=1,
    )

    class _Empty:
        empty = True

    def fake_download(symbols, *args, **kwargs):
        names = symbols if isinstance(symbols, list) else [symbols]
        if names == ["NVDA"] or names == ["NVDA".upper()]:
            return _Empty()
        return spy_only

    monkeypatch.setattr("yfinance.download", fake_download)
    with pytest.raises(RuntimeError, match="price download returned no rows for NVDA"):
        PriceBook.from_yfinance(["NVDA"], "2026-11-01", "2026-11-30")


def test_verify_posts_fetch_error_fails_closed(tmp_path, monkeypatch, capsys):
    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    _write_prices(prices)
    store = LabStore(db)
    store.add_scan(scan_live(XaiClient("local-test-key", client=_SDK()), ["NVDA"], as_of="2026-11-20", strict_asof=True))
    store.close()

    def boom(self, identifier):
        raise FetchError(f"post {identifier}: URLError")

    monkeypatch.setattr(PostFetcher, "text", boom)
    code = main(["lab", "score", "--db", str(db), "--prices", str(prices), "--verify-posts"])
    assert code == 1
    err = capsys.readouterr().err
    assert "quote-check failed" in err
    store = LabStore(db)
    assert store.outcomes() == []
    store.close()


def test_fixture_score_without_verify_posts_stays_offline(tmp_path):
    db = tmp_path / "calls.db"
    assert main(["radar", "scan", "--fixture", "--db", str(db)]) == 0
    assert main(["lab", "score", "--db", str(db)]) == 0


def test_takedown_list_marks_cited_post_unavailable(tmp_path, monkeypatch):
    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    takedowns = tmp_path / "takedowns.json"
    _write_prices(prices)
    takedowns.write_text(json.dumps({"post_ids": [EARLY_POST]}), encoding="utf-8")
    store = LabStore(db)
    store.add_scan(scan_live(XaiClient("local-test-key", client=_SDK()), ["NVDA"], as_of="2026-11-20", strict_asof=True))
    store.close()

    monkeypatch.setattr("grok_catalyst_lab.cli.load_takedown_ids", lambda path=None: {EARLY_POST})
    monkeypatch.setattr("grok_catalyst_lab.takedowns.load_takedown_ids", lambda path=None: {EARLY_POST})
    monkeypatch.setattr(PostFetcher, "text", lambda self, identifier: "this fetch must not run")
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices), "--verify-posts"]) == 0
    store = LabStore(db)
    statuses = [row["status"] for row in store.findings()]
    store.close()
    assert "source_unavailable" in statuses
    assert "supported" not in statuses
    store = LabStore(db)
    citations = store.signals()[0].citations
    store.close()
    assert citations
    assert all(item.excerpt == "[dropped]" and item.locator == "[dropped]" for item in citations)
