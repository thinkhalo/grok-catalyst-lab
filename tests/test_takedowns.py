import json
from pathlib import Path

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.radar import scan_live
from grok_catalyst_lab.store import LabStore
from grok_catalyst_lab.takedowns import (
    apply_takedowns_to_build_calls,
    apply_takedowns_to_build_inputs,
    apply_takedowns_to_eval,
    apply_takedowns_to_store,
)
from grok_catalyst_lab.xai_client import XaiClient

DROPPED_POST = 2117368716472017107
KEPT_POST = 2117383826628657521


class _SDK:
    def __init__(self):
        self.responses = self

    def create(self, **kwargs):
        from types import SimpleNamespace

        idea = {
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
                    "locator": str(DROPPED_POST),
                    "excerpt": "APPLE $AAPL JUST REPORTED EARNINGS",
                }
            ],
        }
        return SimpleNamespace(
            output_text=json.dumps({"ideas": [idea]}),
            output=[],
            citations=[f"https://x.com/i/status/{DROPPED_POST}"],
            usage=None,
        )


def test_store_redaction_drops_post_id_and_excerpt(tmp_path):
    db = tmp_path / "calls.db"
    store = LabStore(db)
    store.add_scan(scan_live(XaiClient("local-test-key", client=_SDK()), ["NVDA"], as_of="2026-11-20", strict_asof=True))
    rewritten = apply_takedowns_to_store(store, {DROPPED_POST})
    citations = store.signals()[0].citations
    raw = json.loads(store._conn.execute("SELECT raw_json FROM signals").fetchone()["raw_json"])
    urls = store.signals()[0].tool_citation_urls
    store.close()
    assert rewritten == 1
    assert citations[0].locator == "[dropped]"
    assert citations[0].excerpt == "[dropped]"
    assert raw["ideas"][0]["citations"][0]["locator"] == "[dropped]"
    assert raw["ideas"][0]["citations"][0]["excerpt"] == "[dropped]"
    assert urls == []


def test_store_redaction_drops_excerpt_from_thesis_and_raw_batch(tmp_path):
    db = tmp_path / "calls.db"
    store = LabStore(db)
    store.add_scan(scan_live(XaiClient("local-test-key", client=_SDK()), ["NVDA"], as_of="2026-11-20", strict_asof=True))
    store._conn.execute(
        "UPDATE signals SET thesis = ? WHERE id = 1",
        ("Another post reported that APPLE $AAPL JUST REPORTED EARNINGS this week.",),
    )
    store._conn.commit()
    apply_takedowns_to_store(store, {DROPPED_POST})
    row = store._conn.execute("SELECT thesis, raw_json FROM signals WHERE id = 1").fetchone()
    store.close()
    assert "APPLE $AAPL JUST REPORTED EARNINGS" not in row["thesis"]
    assert "[dropped]" in row["thesis"]
    assert "APPLE $AAPL JUST REPORTED EARNINGS" not in row["raw_json"]


def test_eval_redaction_drops_published_excerpt(tmp_path):
    path = tmp_path / "grounding.json"
    path.write_text(
        json.dumps(
            {
                "answers": [
                    {
                        "id": "2026-11-09-AAPL",
                        "text": "Quoted APPLE $AAPL JUST REPORTED EARNINGS from the print.",
                        "citations": [
                            {
                                "post_id": str(DROPPED_POST),
                                "excerpt": "APPLE $AAPL JUST REPORTED EARNINGS",
                                "label": "match",
                            },
                            {
                                "post_id": str(KEPT_POST),
                                "excerpt": "$AAPL drops 3% on margin guide.",
                                "label": "match",
                            },
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    rewritten = apply_takedowns_to_eval(path, {DROPPED_POST})
    payload = json.loads(path.read_text(encoding="utf-8"))
    citations = payload["answers"][0]["citations"]
    assert rewritten == 1
    assert [item["post_id"] for item in citations] == [str(KEPT_POST)]
    assert str(DROPPED_POST) not in path.read_text(encoding="utf-8")
    assert "APPLE $AAPL JUST REPORTED EARNINGS" not in path.read_text(encoding="utf-8")


def test_build_input_and_call_redaction_drops_post(tmp_path):
    inputs = tmp_path / "build_inputs"
    calls = tmp_path / "build_calls"
    inputs.mkdir()
    calls.mkdir()
    (inputs / "2026-11-27.json").write_text(
        json.dumps(
            {
                "post_count": 2,
                "posts": [
                    {"id": str(DROPPED_POST), "text": "dropped body"},
                    {"id": str(KEPT_POST), "text": "kept body"},
                ],
            }
        ),
        encoding="utf-8",
    )
    (calls / "2026-11-27.json").write_text(
        json.dumps(
            {
                "ideas": [
                    {
                        "citations": [
                            {"locator": str(DROPPED_POST), "excerpt": "dropped body"},
                            {"locator": str(KEPT_POST), "excerpt": "kept body"},
                        ]
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    assert apply_takedowns_to_build_inputs(inputs, {DROPPED_POST}) == 1
    assert apply_takedowns_to_build_calls(calls, {DROPPED_POST}) == 1
    kept_inputs = json.loads((inputs / "2026-11-27.json").read_text(encoding="utf-8"))
    kept_calls = json.loads((calls / "2026-11-27.json").read_text(encoding="utf-8"))
    assert kept_inputs["post_count"] == 1
    assert [post["id"] for post in kept_inputs["posts"]] == [str(KEPT_POST)]
    assert kept_calls["ideas"][0]["citations"][0]["locator"] == "[dropped]"
    assert kept_calls["ideas"][0]["citations"][0]["excerpt"] == "[dropped]"
    assert kept_calls["ideas"][0]["citations"][1]["locator"] == str(KEPT_POST)


def test_score_redacts_after_marking_unavailable(tmp_path, monkeypatch):
    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    dates = [f"2026-11-{day:02d}" for day in range(21, 31)]
    prices.write_text(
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
    store = LabStore(db)
    store.add_scan(scan_live(XaiClient("local-test-key", client=_SDK()), ["NVDA"], as_of="2026-11-20", strict_asof=True))
    store.close()
    monkeypatch.setattr("grok_catalyst_lab.cli.load_takedown_ids", lambda path=None: {DROPPED_POST})
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices), "--verify-posts"]) == 0
    store = LabStore(db)
    statuses = [row["status"] for row in store.findings()]
    citations = store.signals()[0].citations
    store.close()
    assert "source_unavailable" in statuses
    assert citations[0].excerpt == "[dropped]"
    assert citations[0].locator == "[dropped]"
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices), "--verify-posts"]) == 0
    store = LabStore(db)
    statuses = [row["status"] for row in store.findings()]
    store.close()
    assert "source_unavailable" in statuses
    assert "not_in_tool_results" not in statuses


def test_takedown_keeps_lookahead_exclusion_on_rescore(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from grok_catalyst_lab.posts import PostFetcher

    late_post = 2123974690704441619

    class _LateSDK:
        def __init__(self):
            self.responses = self

        def create(self, **kwargs):
            idea = {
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
                        "locator": str(late_post),
                        "excerpt": "APPLE $AAPL JUST REPORTED EARNINGS",
                    }
                ],
            }
            return SimpleNamespace(
                output_text=json.dumps({"ideas": [idea]}),
                output=[],
                citations=[f"https://x.com/i/status/{late_post}"],
                usage=SimpleNamespace(
                    input_tokens=100,
                    output_tokens=50,
                    cost_in_usd_ticks=6_000_000_000,
                    server_side_tool_usage_details={"x_search_calls": 4, "x_posts_fetched": 30},
                ),
            )

    db = tmp_path / "calls.db"
    prices = tmp_path / "prices.json"
    dates = [f"2026-11-{day:02d}" for day in range(21, 31)]
    prices.write_text(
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
    store = LabStore(db)
    store.add_scan(scan_live(XaiClient("local-test-key", client=_LateSDK()), ["NVDA"], as_of="2026-11-20", strict_asof=True))
    store.close()
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0
    store = LabStore(db)
    assert store.outcomes()[0]["status"] == "excluded_lookahead"
    store.close()
    monkeypatch.setattr("grok_catalyst_lab.cli.load_takedown_ids", lambda path=None: {late_post})
    monkeypatch.setattr(PostFetcher, "text", lambda self, identifier: "this fetch must not run")
    assert main(["lab", "score", "--db", str(db), "--prices", str(prices)]) == 0
    store = LabStore(db)
    status = store.outcomes()[0]["status"]
    locator = store.signals()[0].citations[0].locator
    store.close()
    assert locator == "[dropped]"
    assert status == "excluded_lookahead"


def test_skip_if_logged_accepts_redacted_build_files(tmp_path):
    inputs = tmp_path / "2026-11-27.json"
    calls = tmp_path / "calls.json"
    db = tmp_path / "build.db"
    inputs.write_text((Path(__file__).resolve().parents[1] / "data" / "build_inputs" / "2026-11-27.json").read_text(encoding="utf-8"), encoding="utf-8")
    calls.write_text((Path(__file__).resolve().parents[1] / "data" / "build_calls" / "2026-11-27.json").read_text(encoding="utf-8"), encoding="utf-8")
    source_db = Path(__file__).resolve().parents[1] / "data" / "build.db"
    db.write_bytes(source_db.read_bytes())
    apply_takedowns_to_build_inputs(tmp_path, {2123797413336875200})
    apply_takedowns_to_build_calls(tmp_path, {2123797413336875200})
    assert main(
        [
            "radar",
            "build",
            "--inputs",
            str(inputs),
            "--calls",
            str(calls),
            "--db",
            str(db),
            "--skip-if-logged",
        ]
    ) == 0
