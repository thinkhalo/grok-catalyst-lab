"""Performance totals stay on one population across report formats."""

from __future__ import annotations

import json
from types import SimpleNamespace

from grok_catalyst_lab.cli import _live_card, main
from grok_catalyst_lab.scoring import direction_consistency, select_performance_signals
from grok_catalyst_lab.store import LabStore
from grok_catalyst_lab.xai_client import XaiClient

EARLY_POST = 2123622979850375275


def _idea(direction="short"):
    return {
        "ticker": "NVDA",
        "direction": direction,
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
    def __init__(self, direction="short"):
        self.responses = self
        self.direction = direction

    def create(self, **kwargs):
        usage = SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
            cost_in_usd_ticks=6_000_000_000,
            server_side_tool_usage_details={"x_search_calls": 4, "x_posts_fetched": 30},
        )
        return SimpleNamespace(
            output_text=json.dumps({"ideas": [_idea(self.direction)]}),
            usage=usage,
            citations=[f"https://x.com/i/status/{EARLY_POST}"],
        )


def _prices(path):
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


def _fixture_db(tmp_path):
    db = tmp_path / "fixture.db"
    assert main(["radar", "scan", "--fixture", "--advise", "--db", str(db)]) == 0
    assert main(["lab", "score", "--db", str(db)]) == 0
    return db


def _metrics(markdown: str) -> dict[str, str]:
    wanted = (
        "Signals logged:",
        "Scored directional calls:",
        "Hit rate:",
        "Average call return:",
        "Average excess return:",
        "Calibration gap (weighted):",
    )
    found = {}
    for line in markdown.splitlines():
        for prefix in wanted:
            if line.startswith(f"- {prefix}") or line.startswith(prefix):
                found[prefix] = line
        if line.startswith("| NVDA "):
            found["ticker"] = line
    return found


def test_disagreeing_rerun_does_not_change_performance_totals(tmp_path, monkeypatch):
    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    _prices(prices)
    monkeypatch.setattr(
        "grok_catalyst_lab.cli.client_from_env",
        lambda: XaiClient("local-test-key", client=_SDK("short")),
    )
    assert main(["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-23", "--db", str(db)]) == 0
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0

    md = tmp_path / "before.md"
    html = tmp_path / "before.html"
    pages = tmp_path / "before-pages.html"
    fixture = _fixture_db(tmp_path)
    assert main(["lab", "report", "--db", str(db), "--out", str(md)]) == 0
    assert main(["lab", "report", "--db", str(db), "--html", "--out", str(html)]) == 0
    assert main(
        ["lab", "report", "--db", str(db), "--fixture-db", str(fixture), "--html", "--out", str(pages)]
    ) == 0
    before_md = md.read_text(encoding="utf-8")
    before_html = html.read_text(encoding="utf-8")
    before_pages = pages.read_text(encoding="utf-8")
    store = LabStore(db)
    before_card = _live_card(store)
    store.close()

    monkeypatch.setattr(
        "grok_catalyst_lab.cli.client_from_env",
        lambda: XaiClient("local-test-key", client=_SDK("long")),
    )
    assert main(
        ["radar", "backfill", "--rerun", "--from", "2026-11-19", "--to", "2026-11-23", "--max-scans", "3", "--db", str(db)]
    ) == 0
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0

    after_md = tmp_path / "after.md"
    after_html = tmp_path / "after.html"
    after_pages = tmp_path / "after-pages.html"
    assert main(["lab", "report", "--db", str(db), "--out", str(after_md)]) == 0
    assert main(["lab", "report", "--db", str(db), "--html", "--out", str(after_html)]) == 0
    assert main(
        ["lab", "report", "--db", str(db), "--fixture-db", str(fixture), "--html", "--out", str(after_pages)]
    ) == 0

    assert _metrics(after_md.read_text(encoding="utf-8")) == _metrics(before_md)
    after_html_text = after_html.read_text(encoding="utf-8")
    assert f"Signals logged</span> <strong>{before_card.n_signals}</strong>" in before_html
    assert f"Signals logged</span> <strong>{before_card.n_signals}</strong>" in after_html_text
    assert "Hit rate</span>" in before_html and "Hit rate</span>" in after_html_text
    store = LabStore(db)
    after_card = _live_card(store)
    signals = store.signals()
    store.close()
    assert after_card.n_signals == before_card.n_signals
    assert after_card.n_scored == before_card.n_scored
    assert after_card.hit_rate == before_card.hit_rate
    assert after_card.avg_return == before_card.avg_return
    assert after_card.avg_excess == before_card.avg_excess
    assert after_card.ece == before_card.ece
    assert [(row.ticker, row.calls, row.scored, row.hits) for row in after_card.per_ticker] == [
        (row.ticker, row.calls, row.scored, row.hits) for row in before_card.per_ticker
    ]
    live_before = before_pages[before_pages.index('id="live"') : before_pages.index('id="fixture"')]
    live_after = after_pages.read_text(encoding="utf-8")
    live_after = live_after[live_after.index('id="live"') : live_after.index('id="fixture"')]
    assert f"{before_card.n_signals} API calls" in live_before
    assert f"{after_card.n_signals} API calls" in live_after
    assert after_card.consistency == 0.0
    assert all(item.mode != "rerun" for item in select_performance_signals(signals))


def test_exact_agreement_and_partial_sample_rule(tmp_path, monkeypatch):
    def sig(direction, n):
        return SimpleNamespace(input_hash="h", ticker="NVDA", direction=direction, thesis="x", id=n)

    assert direction_consistency([sig("short", 1), sig("long", 2)]) == (0.0, 1)
    assert direction_consistency([sig("long", 1), sig("long", 2)]) == (1.0, 1)

    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    _prices(prices)
    good = _SDK("short")
    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=good))
    assert main(["radar", "backfill", "--from", "2026-11-19", "--to", "2026-11-23", "--db", str(db)]) == 0

    class AbortAfterOne:
        def __init__(self):
            self.responses = self
            self.n = 0

        def create(self, **kwargs):
            self.n += 1
            if self.n == 1:
                return good.create(**kwargs)
            raise RuntimeError("Error code: 403 - credits")

    monkeypatch.setattr("grok_catalyst_lab.cli.client_from_env", lambda: XaiClient("local-test-key", client=AbortAfterOne()))
    monkeypatch.setattr("grok_catalyst_lab.cli.time.sleep", lambda _: None)
    assert main(["radar", "backfill", "--rerun", "--from", "2026-11-19", "--to", "2026-11-23", "--max-scans", "3", "--db", str(db)]) == 1
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0
    store = LabStore(db)
    try:
        assert _live_card(store).consistency is None
    finally:
        store.close()
