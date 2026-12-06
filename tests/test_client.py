import json
from types import SimpleNamespace

import pytest

from grok_catalyst_lab.models import IdeaBatch
from grok_catalyst_lab.schema import schema_for
from grok_catalyst_lab.xai_client import XaiClient, read_response


class _SDK:
    def __init__(self, create):
        self.responses = self
        self.calls = []
        self._create = create

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._create(kwargs)


def test_live_request_uses_search_tools_and_hides_the_key():
    sdk = _SDK(lambda kwargs: SimpleNamespace(output_text='{"ideas": []}', citations=["https://example.test/a"]))
    client = XaiClient("local-test-key", client=sdk)
    result = client.complete_json(
        "watchlist",
        schema_for(IdeaBatch),
        schema_name="catalyst_ideas",
        search=True,
        from_date="2026-02-23",
        to_date="2026-03-03",
    )
    assert result.used_schema is True
    assert result.citation_urls == ["https://example.test/a"]
    call = sdk.calls[0]
    assert [tool["type"] for tool in call["tools"]] == ["x_search", "web_search"]
    assert call["tools"][0]["from_date"] == "2026-02-23"
    assert call["text"]["format"]["type"] == "json_schema"
    assert call["extra_body"]["max_turns"] == 3
    assert "local-test-key" not in json.dumps(call)


def test_schema_rejection_retries_once_without_format():
    def create(kwargs):
        if "text" in kwargs:
            raise RuntimeError("text.format json_schema rejected")
        return SimpleNamespace(output_text='{"ideas": []}', citations=[])

    sdk = _SDK(create)
    client = XaiClient("local-test-key", client=sdk)
    result = client.complete_json("prompt", schema_for(IdeaBatch), schema_name="catalyst_ideas", search=True)
    assert result.used_schema is False
    assert len(sdk.calls) == 2
    assert "text" not in sdk.calls[1]
    assert "tools" in sdk.calls[1]


def test_unrelated_errors_are_not_retried():
    def explode(kwargs):
        raise RuntimeError("connection reset")

    sdk = _SDK(explode)
    client = XaiClient("local-test-key", client=sdk)
    with pytest.raises(RuntimeError, match="connection reset"):
        client.complete_json("prompt", schema_for(IdeaBatch), schema_name="catalyst_ideas", search=False)
    assert len(sdk.calls) == 1


def test_sdk_client_disables_transport_retries(monkeypatch):
    captured: dict = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setitem(__import__("sys").modules, "openai", type("M", (), {"OpenAI": FakeOpenAI}))
    from grok_catalyst_lab.xai_client import XAI_BASE_URL, build_sdk_client

    build_sdk_client("local-test-key", 30)
    assert captured["max_retries"] == 0
    assert captured["base_url"] == XAI_BASE_URL
    assert captured["api_key"] == "local-test-key"


def test_empty_key_is_rejected():
    with pytest.raises(ValueError):
        XaiClient("  ")


def test_read_response_collects_annotation_urls():
    payload = {
        "output": [
            {
                "content": [
                    {
                        "text": '{"ideas": []}',
                        "annotations": [{"type": "url_citation", "url": "https://example.test/post"}],
                    }
                ]
            }
        ]
    }
    text, urls = read_response(payload)
    assert "ideas" in text
    assert urls == ["https://example.test/post"]
