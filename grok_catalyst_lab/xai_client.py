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
            request["tools"] = _search_tools(from_date, to_date)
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
        return ModelText(text=text, citation_urls=citations, used_schema=use_schema)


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


def _search_tools(from_date: str | None, to_date: str | None) -> list[dict[str, Any]]:
    x_tool: dict[str, Any] = {"type": "x_search"}
    if from_date:
        x_tool["from_date"] = from_date
    if to_date:
        x_tool["to_date"] = to_date
    return [x_tool, {"type": "web_search"}]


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
