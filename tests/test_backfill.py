import json
from datetime import datetime, timezone
from types import SimpleNamespace

from grok_catalyst_lab.cli import apply_lookahead_exclusions, main
from grok_catalyst_lab.grounding import Finding
from grok_catalyst_lab.lookahead import audit, cutoff_for, post_id, post_time
from grok_catalyst_lab.models import Bar
from grok_catalyst_lab.paper import PriceBook, evaluate, expected_score_date
from grok_catalyst_lab.posts import check_live_signal, excerpt_in_text, parse_oembed
from grok_catalyst_lab.radar import scan_live, weekdays
from grok_catalyst_lab.scoring import build_scorecard
from grok_catalyst_lab.site import LiveMeta, pending_text, render_site
from grok_catalyst_lab.store import LabStore
from grok_catalyst_lab.xai_client import XaiClient, read_usage

# A post id from the xAI probe: 2026-11-20 03:42:28 UTC.
EARLY_POST = 2123622979850375275
LATE_POST = 2123974690704441619  # 2026-11-21 03:00 UTC


def _idea(ticker="NVDA", direction="short", locator=str(EARLY_POST), excerpt="Jensen resigned from his position"):
    return {
        "ticker": ticker,
        "direction": direction,
        "thesis": "Leadership turmoil, with a 5% drop noted.",
        "sentiment": -0.4,
        "confidence": 0.6,
        "horizon": "swing",
        "catalysts": [{"category": "other", "summary": "turmoil", "citation_ids": ["1"]}],
        "citations": [{"source_id": "1", "kind": "x_post", "locator": locator, "excerpt": excerpt}],
    }


class _SDK:
    def __init__(self, ideas, urls):
        self.responses = self
        self.calls = []
        self._ideas = ideas
        self._urls = urls

    def create(self, **kwargs):
        self.calls.append(kwargs)
        usage = SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
            cost_in_usd_ticks=6_000_000_000,
            server_side_tool_usage_details={"x_search_calls": 4, "x_posts_fetched": 30},
        )
        return SimpleNamespace(
            output_text=json.dumps({"ideas": self._ideas}), citations=self._urls, usage=usage
        )


def test_post_ids_decode_to_a_time_and_accept_bare_ids_and_urls():
    assert post_id(str(EARLY_POST)) == EARLY_POST
    assert post_id(f"https://x.com/i/status/{EARLY_POST}") == EARLY_POST
    assert post_id("https://example.test/a") is None
    assert post_time(EARLY_POST) == datetime(2026, 11, 20, 3, 42, 28, 60000, tzinfo=timezone.utc)


def test_backfill_cutoff_is_as_of_midnight_us_eastern():
    cutoff = cutoff_for("backfill", "2026-11-20")
    assert cutoff.astimezone(timezone.utc) == datetime(2026, 11, 20, 5, 0, tzinfo=timezone.utc)
    daily = cutoff_for("live", "2026-11-20")
    assert daily.astimezone(timezone.utc) == datetime(2026, 11, 21, 5, 0, tzinfo=timezone.utc)


def test_audit_counts_posts_dated_after_the_cutoff():
    result = audit("backfill", "2026-11-20", [str(EARLY_POST), str(LATE_POST)], [str(EARLY_POST), str(LATE_POST)])
    # 03:42 UTC on the 20th is still the evening of the 19th in New York.
    assert (result.cited_posts, result.cited_late, result.cited_returned) == (2, 1, 2)
    assert audit("fixture", "2026-11-20", [str(LATE_POST)], []).cited_posts == 0


def test_backfill_scan_is_dated_strict_and_turns_web_search_off():
    sdk = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])
    scan = scan_live(XaiClient("local-test-key", client=sdk), ["NVDA"], as_of="2026-11-20", lookback_days=7, strict_asof=True)
    request = sdk.calls[0]
    assert [tool["type"] for tool in request["tools"]] == ["x_search"]
    assert request["tools"][0]["from_date"] == "2026-11-13"
    assert request["tools"][0]["to_date"] == "2026-11-19"
    prompt = request["input"][1]["content"]
    assert "today is 2026-11-20" in prompt
    assert "before 2026-11-20" in prompt
    assert scan.mode == "backfill"
    assert scan.usage["cost_in_usd_ticks"] == 6_000_000_000
    assert scan.usage["x_posts_fetched"] == 30


def test_daily_scan_keeps_both_search_tools():
    sdk = _SDK([_idea()], [])
    scan_live(XaiClient("local-test-key", client=sdk), ["NVDA"], as_of="2026-11-20")
    assert [tool["type"] for tool in sdk.calls[0]["tools"]] == ["x_search", "web_search"]


def test_read_usage_handles_dicts_and_missing_usage():
    assert read_usage({"usage": {"cost_in_usd_ticks": 5, "output_tokens": 2}}) == {"cost_in_usd_ticks": 5, "output_tokens": 2}
    assert read_usage(SimpleNamespace()) == {}


def test_weekdays_skip_weekends():
    days = weekdays("2026-11-09", "2026-12-01")
    assert len(days) == 17
    assert days[0] == "2026-11-09" and days[-1] == "2026-12-01"
    assert all(datetime.fromisoformat(day).weekday() < 5 for day in days)


def test_backfill_command_logs_each_weekday_once(tmp_path, monkeypatch):
    sdk = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])
    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=sdk))
    db = tmp_path / "calls.db"
    args = ["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-23", "--db", str(db)]
    assert main(args) == 0
    assert len(sdk.calls) == 3  # Thursday, Friday, Monday
    assert main(args) == 0
    assert len(sdk.calls) == 3  # a rerun skips dates already logged
    store = LabStore(db)
    try:
        assert {row["mode"] for row in store.scans()} == {"backfill"}
        assert sum(row["cost_ticks"] for row in store.scans()) == 18_000_000_000
    finally:
        store.close()


def test_pending_date_counts_trading_days_and_skips_holidays():
    bars = [Bar("2026-12-02", 1.0), Bar("2026-12-03", 1.0), Bar("2026-12-04", 1.0)]
    assert expected_score_date("MSFT", "2026-12-01", bars, 3) == "2026-12-07"
    assert expected_score_date("BTC-USD", "2026-12-05", [], 3) == "2026-12-09"
    assert expected_score_date("AAPL", "2026-12-05", [], 3) == "2026-12-10"
    # Entry plus three more closes: Nov 25, Nov 27 (Thanksgiving skipped), Nov 30, Dec 1.
    assert expected_score_date("AAPL", "2026-11-24", [], 3) == "2026-12-01"


def test_unscorable_call_is_pending_with_a_date_and_never_a_bare_na(tmp_path):
    store = LabStore(tmp_path / "calls.db")
    sdk = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])
    scan = scan_live(XaiClient("local-test-key", client=sdk), ["NVDA"], as_of="2026-12-05")
    store.add_scan(scan)
    store.add_scan_log(scan, 1)
    signal = store.signals()[0]
    book = PriceBook(benchmark="SPY", series={"NVDA": [], "SPY": []})
    outcome = evaluate(signal, book)
    assert outcome.status == "insufficient_history"
    assert outcome.score_after == "2026-12-10"
    store.replace_outcomes([outcome])
    card = build_scorecard(store.signals(), store.outcomes(), [], [])
    assert card.n_pending == 1
    assert pending_text(card) == "pending, scored after 3 closes (first scores about 2026-12-10)"
    page = render_site(card, card, LiveMeta(daily_scans=1, daily_first="2026-12-05", daily_last="2026-12-05", by_mode={"daily": card}))
    live = page[page.index('id="live"'):page.index('id="fixture"')]
    assert "n/a" not in live
    assert "pending, scored after 3 closes (first scores about 2026-12-10)" in live
    assert "How the backfill avoided lookahead" in live
    store.close()


def test_a_call_citing_a_post_after_its_cutoff_is_excluded(tmp_path):
    store = LabStore(tmp_path / "calls.db")
    sdk = _SDK([_idea(locator=str(LATE_POST))], [f"https://x.com/i/status/{LATE_POST}"])
    scan = scan_live(XaiClient("local-test-key", client=sdk), ["NVDA"], as_of="2026-11-20", strict_asof=True)
    store.add_scan(scan)
    signals = store.signals()
    dates = [f"2026-11-{day}" for day in range(21, 31)]
    book = PriceBook(
        benchmark="SPY",
        series={"NVDA": [Bar(day, 100.0 + i) for i, day in enumerate(dates)], "SPY": [Bar(day, 100.0) for day in dates]},
    )
    outcomes = apply_lookahead_exclusions(signals, [evaluate(signals[0], book)])
    assert outcomes[0].status == "excluded_lookahead"
    store.close()


def test_excerpt_check_ignores_punctuation_but_not_a_skipped_sentence():
    post = "Apple ( $AAPL ) faces scrutiny after a backdoor order. This move follows a dispute. French prosecutors advance a trial."
    assert excerpt_in_text("Apple ($AAPL) faces scrutiny after a backdoor order", post)
    assert excerpt_in_text("faces scrutiny after a backdoor order ... French prosecutors advance a trial", post)
    assert not excerpt_in_text("Apple ($AAPL) faces scrutiny after a backdoor order. French prosecutors advance a trial", post)
    assert parse_oembed({"html": '<blockquote><p lang="en">Hello &amp; <a href="x">world</a></p>&mdash; A</blockquote>'}) == "Hello & world"


def test_live_signal_is_quote_checked_against_fetched_post_text(tmp_path):
    store = LabStore(tmp_path / "calls.db")
    sdk = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])
    store.add_scan(scan_live(XaiClient("local-test-key", client=sdk), ["NVDA"], as_of="2026-11-20", strict_asof=True))
    signal = store.signals()[0]
    good = check_live_signal(signal, lambda _id: "Jensen resigned from his position with Nvidia. Stock fell 5% today.")
    assert [item.status for item in good] == ["supported"]
    bad = check_live_signal(signal, lambda _id: "Nothing about that here, and no figures.")
    assert [item.status for item in bad] == ["excerpt_not_in_source", "unsupported_number"]
    gone = check_live_signal(signal, lambda _id: None)
    assert [item.status for item in gone] == ["source_unavailable", "unverified_number"]
    store.close()


def test_scorecard_reports_live_support_without_counting_unreadable_posts():
    findings = [
        Finding(1, "a", "supported", ""),
        Finding(1, "b", "excerpt_not_in_source", ""),
        Finding(1, "c", "source_unavailable", ""),
        Finding(1, "", "unverified_number", ""),
    ]
    card = build_scorecard([], [], findings, [])
    assert (card.citations_supported, card.citations_checked) == (1, 2)
    assert card.sources_unavailable == 1


class _FailingSDK(_SDK):
    def __init__(self, error):
        super().__init__([_idea()], [])
        self._error = error

    def create(self, **kwargs):
        self.calls.append(kwargs)
        raise self._error


def test_backfill_stops_early_and_says_so_when_xai_is_out_of_credits(tmp_path, monkeypatch, capsys):
    sdk = _FailingSDK(RuntimeError("Error code: 403 - Your team has either used all available credits or reached its monthly spending limit"))
    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=sdk))
    monkeypatch.setattr("grok_catalyst_lab.cli.time.sleep", lambda _: None)
    args = ["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-23", "--db", str(tmp_path / "c.db")]
    assert main(args) == 1
    assert len(sdk.calls) == 1  # no retries, no further days
    assert "out of credits" in capsys.readouterr().out


def test_backfill_retries_a_transient_error_then_continues_with_the_next_day(tmp_path, monkeypatch):
    good = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])

    class Flaky:
        def __init__(self):
            self.responses = self
            self.n = 0

        def create(self, **kwargs):
            self.n += 1
            if self.n <= 2:
                raise RuntimeError("Error code: 503 overloaded")
            return good.create(**kwargs)

    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=Flaky()))
    monkeypatch.setattr("grok_catalyst_lab.cli.time.sleep", lambda _: None)
    args = ["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-20", "--db", str(tmp_path / "c.db")]
    assert main(args) == 0
    store = LabStore(tmp_path / "c.db")
    try:
        assert len(store.scans()) == 2
    finally:
        store.close()


def test_rerun_repeats_logged_days_with_the_same_input_hash_and_is_kept_out_of_hit_rate(tmp_path, monkeypatch):
    sdk = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])
    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=sdk))
    db = tmp_path / "c.db"
    assert main(["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-23", "--db", str(db)]) == 0
    rerun = ["radar", "backfill", "--rerun", "--from", "2026-11-19", "--to", "2026-11-23", "--max-scans", "2", "--db", str(db)]
    assert main(rerun) == 0
    assert len(sdk.calls) == 5
    assert main(rerun) == 0  # the two dates left are repeated, nothing already repeated is redone
    assert len(sdk.calls) == 6
    store = LabStore(db)
    try:
        signals = store.signals()
        reruns = [item for item in signals if item.mode == "rerun"]
        assert len(reruns) == 3
        base = {item.as_of: item.input_hash for item in signals if item.mode == "backfill"}
        assert all(item.input_hash == base[item.as_of] for item in reruns)
        from grok_catalyst_lab.scoring import direction_consistency

        rate, groups = direction_consistency([item for item in signals if item.mode in {"backfill", "rerun"}])
        assert (rate, groups) == (1.0, 3)
    finally:
        store.close()


def _write_nvda_prices(path):
    dates = [f"2026-11-{day:02d}" for day in range(21, 31)]
    path.write_text(
        json.dumps(
            {
                "benchmark": "SPY",
                "series": {
                    "NVDA": [{"date": day, "close": 100.0 + i} for i, day in enumerate(dates)],
                    "SPY": [{"date": day, "close": 100.0} for day in dates],
                },
            }
        ),
        encoding="utf-8",
    )


def test_partial_rerun_keeps_original_days_and_does_not_publish_a_consistency_rate(tmp_path, monkeypatch):
    from grok_catalyst_lab.cli import _live_card, _live_meta

    good = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])
    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=good))
    db = tmp_path / "c.db"
    prices = tmp_path / "prices.json"
    _write_nvda_prices(prices)
    assert main(["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-23", "--db", str(db)]) == 0

    class AbortAfterOne:
        def __init__(self):
            self.responses = self
            self.n = 0

        def create(self, **kwargs):
            self.n += 1
            if self.n == 1:
                return good.create(**kwargs)
            raise RuntimeError(
                "Error code: 403 - Your team has either used all available credits or reached its monthly spending limit"
            )

    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=AbortAfterOne()))
    monkeypatch.setattr("grok_catalyst_lab.cli.time.sleep", lambda _: None)
    assert main(["radar", "backfill", "--rerun", "--from", "2026-11-19", "--to", "2026-11-23", "--max-scans", "3", "--db", str(db)]) == 1
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0

    store = LabStore(db)
    try:
        assert store.scan_dates("backfill") == {"2026-11-19", "2026-11-20", "2026-11-23"}
        assert len(store.scan_dates("rerun")) == 1
        sample = store.rerun_sample()
        assert sample is not None
        assert sample["status"] == "incomplete"
        assert len(sample["planned_dates"]) == 3
        card = _live_card(store)
        meta = _live_meta(store)
        assert card.consistency is None
        assert card.n_signals == 3
        page = render_site(card, card, meta)
    finally:
        store.close()
    live = page[page.index('id="live"') : page.index('id="fixture"')]
    assert "rerun sample incomplete (1 of 3 days)" in live
    assert "A partial sample is not published as a consistency rate" in live
    assert "100.00% across" not in live


def test_complete_rerun_sample_publishes_consistency_and_the_live_api_path(tmp_path, monkeypatch):
    from grok_catalyst_lab.cli import _live_card, _live_meta

    sdk = _SDK([_idea()], [f"https://x.com/i/status/{EARLY_POST}"])
    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=sdk))
    db = tmp_path / "c.db"
    prices = tmp_path / "prices.json"
    _write_nvda_prices(prices)
    assert main(["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-23", "--db", str(db)]) == 0
    assert main(["radar", "backfill", "--rerun", "--from", "2026-11-19", "--to", "2026-11-23", "--max-scans", "3", "--db", str(db)]) == 0
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0

    store = LabStore(db)
    try:
        sample = store.rerun_sample()
        assert sample is not None
        assert sample["status"] == "complete"
        card = _live_card(store)
        meta = _live_meta(store)
        assert card.consistency == 1.0
        assert card.repeated_groups == 3
        page = render_site(card, card, meta)
    finally:
        store.close()
    live = page[page.index('id="live"') : page.index('id="fixture"')]
    assert "100.00% across 3 repeated ticker-days via live API rerun" in live
    assert "rerun sample incomplete" not in live


def test_direction_consistency_ignores_wording_and_counts_disagreement():
    from grok_catalyst_lab.scoring import direction_consistency

    def sig(direction, thesis, n):
        return SimpleNamespace(input_hash="h", ticker="NVDA", direction=direction, thesis=thesis, id=n)

    assert direction_consistency([sig("long", "a", 1), sig("long", "b", 2)]) == (1.0, 1)
    assert direction_consistency([sig("long", "a", 1), sig("short", "b", 2)]) == (0.0, 1)
    assert direction_consistency([sig("long", "a", 1)]) == (None, 0)
