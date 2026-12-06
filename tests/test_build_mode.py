import json
from pathlib import Path

import pytest

from grok_catalyst_lab.build_mode import BuildInputError, load_inputs, render_prompt, scan_from_calls, validate
from grok_catalyst_lab.cli import main
from grok_catalyst_lab.lookahead import cutoff_for, post_time
from grok_catalyst_lab.scoring import build_scorecard
from grok_catalyst_lab.store import LabStore

EARLY = 2123622979850375275  # 2026-11-20 03:42 UTC
LATE = 2127700000000000000  # after 2026-11-27 05:00 UTC
SYMBOLS = ["AAPL", "MSFT", "NVDA", "BTC-USD", "ETH-USD"]
TEXT = "Jensen says demand is up 30% on strong cloud orders."


def _inputs(posts=None):
    posts = posts or [
        {
            "id": str(EARLY),
            "url": f"https://x.com/someone/status/{EARLY}",
            "author": "someone",
            "created_at": "2026-11-26T12:00:00.000Z",
            "text": TEXT,
            "matched_symbols": ["NVDA"],
        }
    ]
    return {"mode": "grok_build", "as_of": "2026-11-27", "watchlist": SYMBOLS, "posts": posts}


def _idea(ticker, direction="flat", cites=False, thesis="No clear catalyst.", excerpt="demand is up 30%", locator=str(EARLY)):
    citations = [{"source_id": "1", "kind": "x_post", "locator": locator, "excerpt": excerpt}] if cites else []
    catalysts = [{"category": "earnings", "summary": "demand", "citation_ids": ["1"]}] if cites else []
    return {
        "ticker": ticker,
        "direction": direction,
        "thesis": thesis,
        "sentiment": 0.2,
        "confidence": 0.5,
        "horizon": "swing",
        "catalysts": catalysts,
        "citations": citations,
    }


def _calls(**overrides):
    ideas = [_idea(symbol) for symbol in SYMBOLS]
    ideas[2] = _idea("NVDA", "long", cites=True, thesis="Demand is up 30%, per a cited post.", **overrides)
    return json.dumps({"ideas": ideas})


def _write(tmp_path, inputs, calls):
    (tmp_path / "in.json").write_text(json.dumps(inputs))
    (tmp_path / "calls.json").write_text(calls)
    return ["radar", "build", "--inputs", str(tmp_path / "in.json"), "--calls", str(tmp_path / "calls.json"), "--db", str(tmp_path / "b.db")]


def test_calls_in_the_existing_schema_are_logged_with_their_own_mode(tmp_path):
    assert main(_write(tmp_path, _inputs(), _calls())) == 0
    store = LabStore(tmp_path / "b.db")
    try:
        signals = store.signals()
        assert len(signals) == 5
        assert {item.mode for item in signals} == {"grok_build"}
        assert {item.model for item in signals} == {"grok-build"}
        assert all(item.input_hash == signals[0].input_hash for item in signals)
        assert store.scans()[0]["cost_ticks"] == 0
    finally:
        store.close()


def test_build_calls_are_a_separate_card_and_cannot_join_the_live_totals(tmp_path):
    main(_write(tmp_path, _inputs(), _calls()))
    store = LabStore(tmp_path / "b.db")
    try:
        signals = store.signals()
        card = build_scorecard(signals, [], [], [])
        assert card.n_signals == 5
        assert cutoff_for("grok_build", "2026-11-27") == cutoff_for("backfill", "2026-11-27")
    finally:
        store.close()


def test_a_post_dated_after_the_cutoff_in_the_inputs_is_refused(tmp_path):
    late = {"id": str(LATE), "url": "https://x.com/a/status/1", "created_at": "2026-11-26T12:00:00.000Z", "text": "x", "matched_symbols": []}
    assert post_time(LATE) >= cutoff_for("grok_build", "2026-11-27")
    with pytest.raises(BuildInputError):
        (tmp_path / "in.json").write_text(json.dumps(_inputs([late])))
        load_inputs(tmp_path / "in.json")


def test_a_citation_that_is_not_one_of_the_supplied_posts_is_an_error(tmp_path, capsys):
    assert main(_write(tmp_path, _inputs(), _calls(locator="999999999999999999"))) == 1
    assert "not a post in the inputs file" in capsys.readouterr().out


def test_an_excerpt_that_is_not_in_the_post_is_not_logged_unless_allowed(tmp_path, capsys):
    args = _write(tmp_path, _inputs(), _calls(excerpt="demand is up 80%"))
    assert main(args) == 1
    assert "excerpt_not_in_source" in capsys.readouterr().out
    assert main(args + ["--allow-ungrounded"]) == 0


def test_a_percent_figure_missing_from_the_cited_post_is_flagged(tmp_path):
    inputs = _inputs()
    scan = scan_from_calls(inputs, _calls().replace("30%", "45%", 1), "grok-build")
    errors, problems = validate(inputs, scan)
    assert errors == []
    assert any("unsupported_number" in line for line in problems)


def test_one_call_per_watchlist_symbol_is_required(tmp_path, capsys):
    ideas = json.dumps({"ideas": [_idea("AAPL")]})
    assert main(_write(tmp_path, _inputs(), ideas)) == 1
    assert "one call per watchlist symbol" in capsys.readouterr().out


def test_the_same_day_cannot_be_logged_twice(tmp_path):
    args = _write(tmp_path, _inputs(), _calls())
    assert main(args) == 0
    assert main(args) == 1


def test_missing_calls_file_says_where_the_agent_writes_it(tmp_path, capsys):
    (tmp_path / "in.json").write_text(json.dumps(_inputs()))
    code = main(["radar", "build", "--inputs", str(tmp_path / "in.json"), "--calls", str(tmp_path / "nope.json"), "--db", str(tmp_path / "b.db")])
    assert code == 1
    assert "GROK_BUILD_MODE" in capsys.readouterr().err


def test_prompt_and_schema_come_from_the_repo(tmp_path, capsys):
    (tmp_path / "in.json").write_text(json.dumps(_inputs()))
    assert main(["radar", "build", "--inputs", str(tmp_path / "in.json"), "--print-prompt"]) == 0
    out = capsys.readouterr().out
    assert "As of: 2026-11-27" in out and "2026-11-27T05:00:00Z" in out and "{{" not in out
    assert main(["radar", "build", "--inputs", str(tmp_path / "in.json"), "--print-schema"]) == 0
    assert '"ideas"' in capsys.readouterr().out


def test_the_shipped_2026_11_27_inputs_are_all_before_the_cutoff():
    path = Path(__file__).resolve().parent.parent / "data" / "build_inputs" / "2026-11-27.json"
    doc = load_inputs(path)
    assert doc["cutoff_utc"] == "2026-11-27T05:00:00Z"
    assert len(doc["posts"]) == doc["post_count"] == 224
    assert render_prompt(doc, "x", "y").count("2026-11-27") >= 3
