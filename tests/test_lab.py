import json
from types import SimpleNamespace

from grok_catalyst_lab.cli import resolve_corpus
from grok_catalyst_lab.grounding import check_signal, load_corpus
from grok_catalyst_lab.models import Bar
from grok_catalyst_lab.paper import HOLD_BARS, PriceBook, bars_from_closes, evaluate
from grok_catalyst_lab.radar import PACKAGE_FIXTURES, scan_fixture, scan_live
from grok_catalyst_lab.scoring import build_scorecard
from grok_catalyst_lab.store import LabStore, StoredSignal
from grok_catalyst_lab.xai_client import XaiClient


def _live_idea(ticker: str) -> dict:
    return {
        "ticker": ticker,
        "direction": "flat",
        "thesis": "No cited catalyst.",
        "sentiment": 0,
        "confidence": 0.2,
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
    }


def test_live_scan_keeps_the_watchlist_and_dates_the_search():
    class SDK:
        def __init__(self):
            self.responses = self
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            body = json.dumps({"ideas": [_live_idea("AAPL"), _live_idea("OTHER")]})
            return SimpleNamespace(output_text=body, citations=["https://example.test/a"])

    sdk = SDK()
    client = XaiClient("local-test-key", client=sdk)
    scan = scan_live(client, ["AAPL"], as_of="2026-03-02", lookback_days=7)
    assert [idea.ticker for idea in scan.ideas] == ["AAPL"]
    tool = sdk.calls[0]["tools"][0]
    assert tool["from_date"] == "2026-02-23"
    assert tool["to_date"] == "2026-03-03"
    assert scan.input_hash == scan_live(client, ["AAPL"], as_of="2026-03-02").input_hash
    assert scan.input_hash != scan_live(client, ["AAPL"], as_of="2026-03-02", lookback_days=1).input_hash


def test_fixture_decisions_are_stable_until_the_thesis_changes():
    first = scan_fixture()
    second = scan_fixture()
    assert first.input_hash == second.input_hash
    assert [idea.thesis for idea in first.ideas] == [idea.thesis for idea in second.ideas]
    changed = scan_fixture()
    changed.ideas[0].thesis = "A different call."
    from grok_catalyst_lab.identity import decision_fingerprint

    assert decision_fingerprint(first.ideas[0]) != decision_fingerprint(changed.ideas[0])


def test_paper_and_grounding_on_one_fixture_pass(tmp_path):
    store = LabStore(tmp_path / "calls.db")
    scan = scan_fixture()
    ids = store.add_scan(scan)
    signal = next(item for item in store.signals() if item.ticker == "ACME")
    outcome = evaluate(signal, PriceBook.from_json(PACKAGE_FIXTURES / "prices.json"))
    assert outcome.status == "scored"
    assert outcome.entry_price == 100
    assert outcome.exit_price == 110
    assert outcome.asset_return == 0.1
    assert outcome.benchmark_return == 0.03
    assert outcome.hit == 1

    short = next(item for item in store.signals() if item.ticker == "BOLT")
    short_outcome = evaluate(short, PriceBook.from_json(PACKAGE_FIXTURES / "prices.json"))
    assert short_outcome.asset_return == 0.2
    assert short_outcome.hit == 1

    coin = next(item for item in store.signals() if item.ticker == "DEMO-USD")
    coin_outcome = evaluate(coin, PriceBook.from_json(PACKAGE_FIXTURES / "prices.json"))
    assert round(coin_outcome.asset_return, 4) == -0.1
    assert coin_outcome.hit == 0

    coin.horizon = "position"
    assert HOLD_BARS["position"] == 5
    assert evaluate(coin, PriceBook.from_json(PACKAGE_FIXTURES / "prices.json")).status == "insufficient_history"

    corpus = load_corpus(PACKAGE_FIXTURES / "citation_corpus.json")
    findings = []
    for stored in store.signals():
        findings.extend(check_signal(stored, corpus))
    statuses = {(item.source_id, item.status) for item in findings}
    assert ("x-demo-acme-1", "supported") in statuses
    assert ("news-demo-bolt-1", "supported") in statuses
    assert ("x-missing-9", "missing_source") in statuses
    assert ("x-demo-coin-1", "excerpt_not_in_source") in statuses
    assert any(item.status == "unsupported_number" and item.signal_id == coin.id for item in findings)

    no_corpus = check_signal(short, None)
    assert any(item.status == "not_in_tool_results" for item in no_corpus)
    coin_unchecked = check_signal(coin, None)
    assert any(item.status == "unverified_number" for item in coin_unchecked)
    assert not any(item.status == "unsupported_number" for item in coin_unchecked)
    assert ids
    store.close()


def test_benchmark_uses_the_asset_dates_not_a_later_session():
    signal = _signal(as_of="2026-03-06", horizon="swing")
    book = PriceBook(
        benchmark="SPY",
        series={
            "ACME": [
                Bar("2026-03-07", 100),
                Bar("2026-03-08", 100),
                Bar("2026-03-09", 100),
                Bar("2026-03-10", 110),
            ],
            "SPY": [
                Bar("2026-03-06", 100),
                Bar("2026-03-09", 100),
                Bar("2026-03-10", 101),
                Bar("2026-03-11", 110),
                Bar("2026-03-12", 120),
            ],
        },
    )
    outcome = evaluate(signal, book)
    assert outcome.status == "scored"
    assert outcome.entry_date == "2026-03-07"
    assert outcome.exit_date == "2026-03-10"
    assert outcome.benchmark_return == 0.01
    assert outcome.asset_return == 0.1


def test_missing_benchmark_history_is_unscored():
    signal = _signal(as_of="2026-03-06")
    book = PriceBook(
        benchmark="SPY",
        series={
            "ACME": [Bar("2026-03-07", 100), Bar("2026-03-08", 100), Bar("2026-03-09", 100), Bar("2026-03-10", 110)],
            "SPY": [Bar("2026-03-11", 100), Bar("2026-03-12", 101)],
        },
    )
    assert evaluate(signal, book).status == "unaligned_benchmark"


def test_citation_locator_must_match_the_corpus_document(tmp_path):
    store = LabStore(tmp_path / "calls.db")
    store.add_scan(scan_fixture())
    signal = next(item for item in store.signals() if item.ticker == "ACME")
    signal.citations[0].locator = "https://example.test/invented"
    findings = check_signal(signal, load_corpus(PACKAGE_FIXTURES / "citation_corpus.json"))
    assert any(item.status == "locator_mismatch" for item in findings)
    assert not any(item.status == "supported" for item in findings)
    assert any(item.status == "unsupported_number" for item in findings)
    store.close()


def test_single_column_price_frame_still_selects_the_symbol():
    class _Stamp:
        def date(self):
            return self

        def isoformat(self):
            return "2026-03-02"

    class _Series:
        def dropna(self):
            return self

        def items(self):
            return [(_Stamp(), 10.0)]

    class _Frame:
        columns = ["SPY"]

        def __getitem__(self, key):
            assert key == "SPY"
            return _Series()

    bars = bars_from_closes(_Frame(), "SPY")
    assert bars == [Bar("2026-03-02", 10.0)]


def test_named_corpus_is_used_for_either_price_source():
    bundled = resolve_corpus("fixture", None)
    assert bundled is not None and "x-demo-acme-1" in bundled
    assert resolve_corpus("yfinance", None) is None
    explicit = resolve_corpus("yfinance", PACKAGE_FIXTURES / "citation_corpus.json")
    assert explicit is not None and "x-demo-acme-1" in explicit


def _signal(**overrides) -> StoredSignal:
    payload = {
        "id": 1,
        "created_at": "2026-03-02T00:00:00+00:00",
        "ticker": "ACME",
        "direction": "long",
        "thesis": "No percent here.",
        "sentiment": 0.7,
        "confidence": 0.8,
        "horizon": "swing",
        "as_of": "2026-03-02",
        "mode": "fixture",
        "model": "fixture",
        "input_hash": "a",
        "decision_hash": "b",
        "catalysts": [],
        "citations": [],
        "tool_citation_urls": [],
    }
    payload.update(overrides)
    return StoredSignal(**payload)


def test_scorecard_consistency_drops_when_a_rerun_disagrees(tmp_path):
    store = LabStore(tmp_path / "calls.db")
    store.add_scan(scan_fixture())
    store.add_scan(scan_fixture())
    signals = store.signals()
    # Flip one stored decision hash by inserting a conflicting twin is awkward;
    # mutate the in-memory copy used by the scorecard.
    signals[-1].decision_hash = "different"
    card = build_scorecard(signals, [], [], [])
    assert card.consistency is not None
    assert card.consistency < 1
    store.close()
