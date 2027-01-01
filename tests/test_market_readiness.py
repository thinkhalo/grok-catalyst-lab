import json
import urllib.error
from datetime import date
from pathlib import Path

import pytest

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.models import Bar
from grok_catalyst_lab.paper import PriceBook, evaluate
from grok_catalyst_lab.posts import PostFetcher, parse_oembed
from grok_catalyst_lab.radar import PACKAGE_FIXTURES, scan_fixture
from grok_catalyst_lab.scoring import build_scorecard
from grok_catalyst_lab.site import LiveMeta, render_site, scorecard_is_stale
from grok_catalyst_lab.store import LabStore, StoredSignal

ROOT = Path(__file__).resolve().parents[1]


def _signal(ticker: str, direction: str, signal_id: int = 1) -> StoredSignal:
    return StoredSignal(
        id=signal_id,
        created_at="2026-11-20T00:00:00+00:00",
        ticker=ticker,
        direction=direction,
        thesis="eval",
        sentiment=0.1,
        confidence=0.6,
        horizon="swing",
        as_of="2026-11-20",
        mode="live",
        model="grok-4.7",
        input_hash="h",
        decision_hash="d",
        catalysts=[],
        citations=[],
        tool_citation_urls=[],
    )


def test_flat_call_abstains_and_stays_out_of_hit_rate(tmp_path):
    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    dates = [f"2026-11-{day:02d}" for day in range(21, 31)]
    prices.write_text(
        json.dumps(
            {
                "benchmark": "SPY",
                "series": {
                    "NVDA": [{"date": day, "close": 100.0 + i} for i, day in enumerate(dates)],
                    "AAPL": [{"date": day, "close": 50.0} for day in dates],
                    "SPY": [{"date": day, "close": 100.0} for day in dates],
                },
            }
        ),
        encoding="utf-8",
    )

    class _SDK:
        def __init__(self):
            self.responses = self

        def create(self, **kwargs):
            from types import SimpleNamespace

            ideas = [
                {
                    "ticker": "NVDA",
                    "direction": "long",
                    "thesis": "Cited demand.",
                    "sentiment": 0.4,
                    "confidence": 0.6,
                    "horizon": "swing",
                    "catalysts": [{"category": "other", "summary": "demand", "citation_ids": ["1"]}],
                    "citations": [
                        {
                            "source_id": "1",
                            "kind": "x_post",
                            "locator": "2123622979850375275",
                            "excerpt": "demand is up",
                        }
                    ],
                },
                {
                    "ticker": "AAPL",
                    "direction": "flat",
                    "thesis": "No cited catalyst.",
                    "sentiment": 0,
                    "confidence": 0.9,
                    "horizon": "swing",
                    "catalysts": [{"category": "hype", "summary": "none supported", "citation_ids": []}],
                    "citations": [
                        {
                            "source_id": "s",
                            "kind": "web",
                            "locator": "https://example.test/a",
                            "excerpt": "No cited catalyst.",
                        }
                    ],
                },
            ]
            return SimpleNamespace(
                output_text=json.dumps({"ideas": ideas}),
                citations=["https://x.com/i/status/2123622979850375275"],
                usage=None,
            )

    from grok_catalyst_lab.radar import scan_live
    from grok_catalyst_lab.xai_client import XaiClient

    store = LabStore(db)
    store.add_scan(scan_live(XaiClient("local-test-key", client=_SDK()), ["NVDA", "AAPL"], as_of="2026-11-20", strict_asof=True))
    store.close()
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0

    store = LabStore(db)
    try:
        signals = {item.ticker: item for item in store.signals()}
        outcomes = {int(row["signal_id"]): row for row in store.outcomes()}
        flat = outcomes[signals["AAPL"].id]
        long = outcomes[signals["NVDA"].id]
        assert flat["status"] == "abstain"
        assert flat["hit"] is None
        assert flat["asset_return"] is None
        assert long["status"] == "scored"
        assert long["hit"] == 1
        card = build_scorecard(store.signals(), store.outcomes(), [], [])
    finally:
        store.close()
    assert card.n_abstain == 1
    assert card.n_scored == 1
    assert card.hit_rate == 1.0
    assert card.avg_return == pytest.approx(0.03)
    assert card.brier == pytest.approx(0.16)
    # A flat scored as a miss at confidence 0.9 would pull Brier to 0.485.
    assert card.brier != pytest.approx(0.485)


def test_long_and_short_paper_returns_use_opposite_signs():
    book = PriceBook(
        benchmark="SPY",
        series={
            "ACME": [Bar("2026-11-21", 100.0), Bar("2026-11-24", 101.0), Bar("2026-11-25", 102.0), Bar("2026-11-26", 110.0)],
            "BOLT": [Bar("2026-11-21", 50.0), Bar("2026-11-24", 48.0), Bar("2026-11-25", 45.0), Bar("2026-11-26", 40.0)],
            "SPY": [Bar("2026-11-21", 100.0), Bar("2026-11-24", 100.0), Bar("2026-11-25", 100.0), Bar("2026-11-26", 103.0)],
        },
    )
    long_out = evaluate(_signal("ACME", "long"), book)
    short_out = evaluate(_signal("BOLT", "short", 2), book)
    assert long_out.status == "scored"
    assert long_out.asset_return == pytest.approx(0.1)
    assert long_out.hit == 1
    assert short_out.status == "scored"
    assert short_out.asset_return == pytest.approx(0.2)
    assert short_out.hit == 1


def test_build_dry_run_prints_ok_and_writes_nothing(tmp_path, capsys):
    inputs = ROOT / "data" / "build_inputs" / "2026-11-27.json"
    calls = ROOT / "data" / "build_calls" / "2026-11-27.json"
    db = tmp_path / "build.db"
    code = main(
        ["radar", "build", "--inputs", str(inputs), "--calls", str(calls), "--db", str(db), "--dry-run"]
    )
    assert code == 0
    assert "ok:" in capsys.readouterr().out
    assert not db.exists()


def test_build_dry_run_invalid_file_writes_nothing(tmp_path, capsys):
    inputs = ROOT / "data" / "build_inputs" / "2026-11-27.json"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"ideas": []}), encoding="utf-8")
    db = tmp_path / "build.db"
    code = main(
        ["radar", "build", "--inputs", str(inputs), "--calls", str(bad), "--db", str(db), "--dry-run"]
    )
    assert code == 1
    assert not db.exists()


def test_yfinance_success_and_single_column_close(monkeypatch):
    import pandas as pd

    idx = pd.to_datetime(["2026-11-21", "2026-11-24"])
    multi = pd.concat(
        {"Close": pd.DataFrame({"NVDA": [10.0, 11.0], "SPY": [20.0, 21.0]}, index=idx)},
        axis=1,
    )
    single = pd.DataFrame({"Close": [10.0, 11.0]}, index=idx)

    def fake_download(symbols, *args, **kwargs):
        names = symbols if isinstance(symbols, list) else [symbols]
        if names == ["NVDA"]:
            return single
        return multi

    monkeypatch.setattr("yfinance.download", fake_download)
    book = PriceBook.from_yfinance(["NVDA"], "2026-11-01", "2026-11-30")
    assert [bar.close for bar in book.series["NVDA"]] == [10.0, 11.0]
    assert [bar.close for bar in book.series["SPY"]] == [20.0, 21.0]


def test_missing_yfinance_extra_raises_install_error(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "yfinance":
            raise ImportError("missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError, match="pip install yfinance"):
        PriceBook.from_yfinance(["NVDA"], "2026-11-01", "2026-11-30")


def test_oembed_missing_paragraph_and_http_unavailable(monkeypatch):
    assert parse_oembed({"html": "<blockquote>no paragraph</blockquote>"}) is None

    class _HTTPError(urllib.error.HTTPError):
        def __init__(self, code):
            super().__init__("https://publish.x.com/oembed", code, "gone", hdrs=None, fp=None)

    for code in (403, 404, 410):
        def boom(*args, _code=code, **kwargs):
            raise _HTTPError(_code)

        monkeypatch.setattr("urllib.request.urlopen", boom)
        fetcher = PostFetcher(pause=0, retries=1)
        assert fetcher.text(1) is None


def test_scorecard_shows_freshness_split_costs_and_overlap():
    card = build_scorecard(
        [
            _signal("AAPL", "long", 1),
            _signal("NVDA", "long", 2),
            _signal("BTC-USD", "short", 3),
        ],
        [
            {
                "signal_id": 1,
                "status": "scored",
                "asset_return": 0.01,
                "benchmark_return": 0.0,
                "excess_return": 0.01,
                "hit": 1,
                "entry_date": "2026-11-21",
                "exit_date": "2026-11-26",
            },
            {
                "signal_id": 2,
                "status": "scored",
                "asset_return": -0.02,
                "benchmark_return": 0.0,
                "excess_return": -0.02,
                "hit": 0,
                "entry_date": "2026-11-24",
                "exit_date": "2026-11-27",
            },
            {
                "signal_id": 3,
                "status": "scored",
                "asset_return": 0.03,
                "benchmark_return": 0.0,
                "excess_return": 0.03,
                "hit": 1,
                "entry_date": "2026-11-22",
                "exit_date": "2026-11-26",
            },
        ],
        [],
        [],
    )
    fresh = LiveMeta(
        last_collection_at="2026-12-26T12:00:00+00:00",
        last_score_at="2026-12-26T22:00:00+00:00",
        daily_collection_at="2026-12-26T12:00:00+00:00",
        daily_score_at="2026-12-26T22:00:00+00:00",
        by_mode={"backfill": card, "daily": card, "grok_build": card},
    )
    fresh_today = date(2026, 12, 28)
    page = render_site(card, card, fresh, today=fresh_today)
    live = page[page.index('id="live"') : page.index('id="fixture"')]
    fixture = page[page.index('id="fixture"') :]
    assert "Daily API collection" in live
    assert "2026-12-26 12:00 UTC" in live
    assert "Daily API score" in live
    assert "Paper evaluation of real model calls" in live
    assert "Equity (AAPL, MSFT, NVDA)" in live
    assert "Crypto (BTC-USD, ETH-USD)" in live
    assert "ignore commissions, spread, borrow, funding, and slippage" in live
    assert "SPY-for-crypto" in live
    assert "overlap another scored call on the same ticker" in live
    assert "Backfill overlap" in live
    assert "Daily overlap" in live
    assert "Grok Build overlap" in live
    assert "simple interval on call rows" in live
    assert "This published scorecard is stale" not in live
    assert "Daily API collection" not in fixture

    unknown = render_site(card, card, LiveMeta(), today=fresh_today)
    unknown_live = unknown[unknown.index('id="live"') : unknown.index('id="fixture"')]
    assert "last scan time unknown" in unknown
    assert "This published scorecard is stale" in unknown_live

    old = LiveMeta(last_collection_at="2026-12-01T00:00:00+00:00", last_score_at="2026-12-01T00:00:00+00:00")
    assert scorecard_is_stale(old, today=date(2026, 12, 26))
    stale_page = render_site(card, card, old, today=date(2026, 12, 26))
    stale_live = stale_page[stale_page.index('id="live"') : stale_page.index('id="fixture"')]
    assert "This published scorecard is stale" in stale_live
    assert "Pending calls are unscored eval rows, not trade recommendations." in stale_page
    fresh_page = render_site(card, card, fresh, today=fresh_today)
    fresh_live = fresh_page[fresh_page.index('id="live"') : fresh_page.index('id="fixture"')]
    assert 'data-last-score-at="2026-12-26T22:00:00+00:00"' in fresh_page
    assert "sessionsAfter" in fresh_page
    assert "This published scorecard is stale" not in fresh_live
    assert scorecard_is_stale(fresh, today=date(2026, 12, 30))


def test_zero_scored_calls_do_not_publish_zero_overlap():
    card = build_scorecard([_signal("AAPL", "flat")], [{"signal_id": 1, "status": "abstain"}], [], [])
    page = render_site(card, card, LiveMeta(last_score_at="2026-12-26T22:00:00+00:00"))
    assert "no scored calls" in page
    assert "0% overlap" not in page


def test_weekday_score_workflow_needs_no_xai_key():
    text = (ROOT / ".github" / "workflows" / "score-weekday.yml").read_text(encoding="utf-8")
    assert "cron:" in text
    assert "workflow_dispatch" in text
    assert "scripts/score_live.sh" in text
    assert "radar-db" in text
    assert "XAI_API_KEY" not in text
    assert "radar scan" not in text
    assert "radar backfill" not in text
    assert "force" not in text.lower()
    assert "scripts/publish_scorecard.sh" in text
    assert "git push origin HEAD:main" not in text
    publish = (ROOT / "scripts" / "publish_scorecard.sh").read_text(encoding="utf-8")
    assert "/approve" in publish
    assert "--workflow tests.yml" in publish
    assert "headSha" in publish
    assert "action_required" in publish
    assert "--commit" not in publish
    assert "--jq --arg" not in publish
    assert "gh pr merge" in publish
    assert "git push origin HEAD:main" not in publish
    assert "force" not in publish.lower()
    tests = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in tests


def test_requirements_are_pinned_and_ci_uses_them():
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for line in requirements.splitlines():
        if line.strip():
            assert "==" in line
    assert "openai==" in requirements
    assert "pytest==" in requirements
    assert "yfinance==" in requirements
    tests = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "pip install -r requirements.txt" in tests
    assert "--cov-fail-under=85" in tests
    assert '-m "not live"' in tests
    live = (ROOT / ".github" / "workflows" / "live-contracts.yml").read_text(encoding="utf-8")
    assert "GCL_LIVE_CONTRACTS" in live
    assert "-m live" in live
    score = (ROOT / ".github" / "workflows" / "score.yml").read_text(encoding="utf-8")
    assert "pip install yfinance" not in score
    dependabot = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: pip" in dependabot
    assert "package-ecosystem: github-actions" in dependabot
    assert "interval: weekly" in dependabot
