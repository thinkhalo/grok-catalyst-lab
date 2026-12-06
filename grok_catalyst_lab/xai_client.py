"""xAI Responses API client.

Live scans call ``POST /v1/responses`` with the server-side ``x_search`` and
``web_search`` tools. Structured output uses ``text.format`` JSON schema.
If that format is rejected, one retry sends the same prompt with the schema
inlined and no format parameter. The SDK's own retries are turned off, so
that schema retry is the only one and a failed search is not billed again.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from grok_catalyst_lab.schema import append_schema

XAI_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"

_FORMAT_HINTS = ("json_schema", "response_format", "text.format", "structured output")


@dataclass
class ModelText:
    text: str
    citation_urls: list[str] = field(default_factory=list)
    used_schema: bool = False
    usage: dict[str, Any] = field(default_factory=dict)


class XaiClient:
    provider = "xai"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        timeout: float = 120.0,
        max_turns: int = 3,
        client: Any | None = None,
    ) -> None:
        key = (api_key or "").strip()
        if not key:
            raise ValueError("XAI_API_KEY is required for a live call")
        self.model = model
        self.label = f"xai:{model}"
        self.max_turns = max(1, int(max_turns))
        self._client = client if client is not None else build_sdk_client(key, timeout)

    def complete_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        schema_name: str,
        search: bool = False,
        from_date: str | None = None,
        to_date: str | None = None,
        web_search: bool = True,
    ) -> ModelText:
        full_prompt = append_schema(prompt, schema)
        try:
            return self._once(
                full_prompt,
                schema,
                schema_name=schema_name,
                search=search,
                from_date=from_date,
                to_date=to_date,
                web_search=web_search,
                use_schema=True,
            )
        except Exception as exc:
            if not _format_rejected(exc):
                raise
            return self._once(
                full_prompt,
                schema,
                schema_name=schema_name,
                search=search,
                from_date=from_date,
                to_date=to_date,
                web_search=web_search,
                use_schema=False,
            )

    def _once(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        schema_name: str,
        search: bool,
        from_date: str | None,
        to_date: str | None,
        web_search: bool,
        use_schema: bool,
    ) -> ModelText:
        request: dict[str, Any] = {
            "model": self.model,
            "input": [
                {"role": "system", "content": _system_line(search)},
                {"role": "user", "content": prompt},
            ],
        }
        if search:
            request["tools"] = _search_tools(from_date, to_date, web_search)
            request["extra_body"] = {"max_turns": self.max_turns}
        if use_schema:
            request["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": schema_name,
                    "schema": schema,
                    "strict": True,
                }
            }
        response = self._client.responses.create(**request)
        text, citations = read_response(response)
        if not text.strip():
            raise RuntimeError("xAI response was empty")
        return ModelText(text=text, citation_urls=citations, used_schema=use_schema, usage=read_usage(response))


def build_sdk_client(api_key: str, timeout: float) -> Any:
    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover - environment without the extra
        raise RuntimeError("Live calls need the openai package. Install requirements.txt.") from exc
    return OpenAI(api_key=api_key, base_url=XAI_BASE_URL, timeout=timeout, max_retries=0)


def client_from_env() -> XaiClient:
    return XaiClient(
        api_key=os.environ.get("XAI_API_KEY", ""),
        model=os.environ.get("XAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
        max_turns=int(os.environ.get("XAI_MAX_TURNS", "3") or "3"),
        timeout=float(os.environ.get("XAI_TIMEOUT", "240") or "240"),
    )


def read_response(response: Any) -> tuple[str, list[str]]:
    """Pull assistant text and citation URLs from a Responses payload."""
    citations: list[str] = []
    raw_citations = getattr(response, "citations", None)
    if raw_citations is None and isinstance(response, dict):
        raw_citations = response.get("citations")
    for url in raw_citations or []:
        _add_url(citations, url)

    text = getattr(response, "output_text", None)
    if text is None and isinstance(response, dict):
        text = response.get("output_text")
    output = getattr(response, "output", None)
    if output is None and isinstance(response, dict):
        output = response.get("output")

    parts: list[str] = []
    for item in output or []:
        content = item.get("content") if isinstance(item, dict) else getattr(item, "content", None)
        for block in content or []:
            if isinstance(block, dict):
                block_text = block.get("text") or ""
                annotations = block.get("annotations") or []
            else:
                block_text = getattr(block, "text", "") or ""
                annotations = getattr(block, "annotations", None) or []
            if block_text:
                parts.append(str(block_text))
            for annotation in annotations:
                url = annotation.get("url") if isinstance(annotation, dict) else getattr(annotation, "url", None)
                _add_url(citations, url)
    if not text:
        text = "".join(parts)
    return str(text or ""), citations


def _search_tools(from_date: str | None, to_date: str | None, web_search: bool = True) -> list[dict[str, Any]]:
    """web_search has no date parameters, so a dated scan turns it off."""
    x_tool: dict[str, Any] = {"type": "x_search"}
    if from_date:
        x_tool["from_date"] = from_date
    if to_date:
        x_tool["to_date"] = to_date
    return [x_tool, {"type": "web_search"}] if web_search else [x_tool]


def read_usage(response: Any) -> dict[str, Any]:
    """Token counts, search counts, and the cost xAI reports, when present.

    ``cost_in_usd_ticks`` is in ten-billionths of a dollar.
    """
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    if usage is None:
        return {}
    if isinstance(usage, dict):
        raw = usage
    elif hasattr(usage, "model_dump"):
        try:
            raw = usage.model_dump()
        except Exception:  # pragma: no cover - defensive
            raw = {}
    else:
        raw = dict(getattr(usage, "__dict__", {}))
    details = raw.get("server_side_tool_usage_details") or {}
    if not isinstance(details, dict):
        details = {}
    out: dict[str, Any] = {}
    for key in ("input_tokens", "output_tokens", "cost_in_usd_ticks"):
        if isinstance(raw.get(key), (int, float)):
            out[key] = raw[key]
    for key in ("x_search_calls", "web_search_calls", "x_posts_fetched"):
        if isinstance(details.get(key), (int, float)):
            out[key] = details[key]
    return out


def _system_line(search: bool) -> str:
    if search:
        return (
            "Reply with one JSON object that matches the requested schema. "
            "Cite only URLs the X search and web search tools returned."
        )
    return "Reply with one JSON object that matches the requested schema. Do not add markdown."


def _format_rejected(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(hint in message for hint in _FORMAT_HINTS)


def _add_url(urls: list[str], url: Any) -> None:
    if not url:
        return
    text = str(url).strip()
    if text and text not in urls:
        urls.append(text)
