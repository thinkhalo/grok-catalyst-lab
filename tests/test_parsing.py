import json

import pytest

from grok_catalyst_lab.models import IdeaBatch
from grok_catalyst_lab.parsing import ParseError, parse_advice, parse_ideas, parse_json_object
from grok_catalyst_lab.prompts import build_advisor_prompt, build_radar_prompt, context_from_bars
from grok_catalyst_lab.schema import schema_for


def _idea(**overrides):
    payload = {
        "ticker": "acme",
        "direction": "long",
        "thesis": "A cited demo note supports a long.",
        "sentiment": 0.2,
        "confidence": 0.4,
        "horizon": "swing",
        "catalysts": [{"category": "earnings", "summary": "chatter", "citation_ids": ["s1"]}],
        "citations": [
            {"source_id": "s1", "kind": "news", "locator": "https://example.test/n", "excerpt": "chatter"}
        ],
    }
    payload.update(overrides)
    return payload


def test_parse_strips_fence_and_surrounding_prose():
    text = 'Note:\n```json\n{"ideas": []}\n```\nThanks.'
    assert parse_json_object(text) == {"ideas": []}


def test_parse_ideas_clamps_and_normalizes_category():
    ideas = parse_ideas({"ideas": [_idea(sentiment=2, confidence=-1, catalysts=[{"category": "mystery", "summary": "x", "citation_ids": []}])]})
    assert ideas[0].ticker == "ACME"
    assert ideas[0].sentiment == 1
    assert ideas[0].confidence == 0
    assert ideas[0].catalysts[0].category == "other"


def test_parse_rejects_bad_direction_and_missing_ideas():
    with pytest.raises(ParseError):
        parse_ideas({"ideas": [_idea(direction="sideways")]})
    with pytest.raises(ParseError):
        parse_ideas({"nope": []})


def test_parse_advice_accepts_string_bool_and_clamps_size():
    advice = parse_advice(
        {"confirm": "yes", "confidence": "0.8", "size_fraction": 4, "reasoning": " keep "}
    )
    assert advice.confirm is True
    assert advice.confidence == 0.8
    assert advice.size_fraction == 1
    assert advice.reasoning == "keep"


def test_schema_requires_nested_enums():
    schema = schema_for(IdeaBatch)
    idea = schema["properties"]["ideas"]["items"]
    assert "ideas" in schema["required"]
    assert idea["properties"]["direction"]["enum"] == ["long", "short", "flat"]
    assert idea["properties"]["horizon"]["enum"] == ["intraday", "swing", "position"]
    assert "citations" in idea["required"]
    encoded = json.dumps(schema)
    assert "account" not in encoded


def test_prompts_name_the_watchlist_and_refuse_invention():
    prompt = build_radar_prompt(["AAPL", "BTC-USD"], "2026-03-02")
    assert "AAPL" in prompt
    assert "BTC-USD" in prompt
    assert "Do not invent" in prompt
    context = context_from_bars("ACME", [("2026-03-03", 100), ("2026-03-04", 110)])
    ideas = parse_ideas({"ideas": [_idea()]})
    review = build_advisor_prompt(ideas[0], context)
    assert "ACME" in review
    assert "illustrative weight" in review
    assert context is not None
    assert context.bar_change_pct == pytest.approx(10)
