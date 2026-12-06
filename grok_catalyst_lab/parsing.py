"""Parse model text into trade ideas and advice.

Models sometimes wrap JSON in a fence or a sentence. The parser strips a
fence, then accepts either a bare object or the first object in the text.
"""

from __future__ import annotations

import json
import re
from typing import Any

from grok_catalyst_lab.models import Advice, Catalyst, Citation, TradeIdea

class ParseError(ValueError):
    """The model text was not a usable structured object."""


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_json_object(text: str) -> dict[str, Any]:
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = _FENCE.sub("", candidate).strip()
        if candidate.lower().startswith("json"):
            candidate = candidate[4:].lstrip()
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start < 0 or end <= start:
            raise ParseError("model response did not contain a JSON object") from None
        try:
            data = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ParseError("model response was not valid JSON") from exc
    if not isinstance(data, dict):
        raise ParseError("model response JSON must be an object")
    return data


def parse_ideas(payload: dict[str, Any]) -> list[TradeIdea]:
    raw_ideas = payload.get("ideas")
    if not isinstance(raw_ideas, list):
        raise ParseError("payload is missing an ideas array")
    ideas: list[TradeIdea] = []
    for index, raw in enumerate(raw_ideas):
        if not isinstance(raw, dict):
            raise ParseError(f"ideas[{index}] must be an object")
        ideas.append(_idea(raw, index))
    return ideas


def parse_advice(payload: dict[str, Any]) -> Advice:
    _require(payload, ("confirm", "confidence", "size_fraction", "reasoning"), "advice")
    try:
        return Advice(
            confirm=_as_bool(payload["confirm"]),
            confidence=_as_float(payload["confidence"], "confidence"),
            size_fraction=_as_float(payload["size_fraction"], "size_fraction"),
            reasoning=str(payload["reasoning"]),
        )
    except (TypeError, ValueError) as exc:
        raise ParseError(str(exc)) from exc


def public_error(exc: Exception) -> str:
    """Short error text with common credential fragments removed."""
    text = f"{type(exc).__name__}: {exc}"
    text = re.sub(r"(?i)(api[_-]?key|bearer|token)\s*[:=]\s*\S+", r"\1=[redacted]", text)
    text = re.sub(r"(?i)\b(sk|xai|ya29|akia)[-_][a-z0-9]{8,}\b", "[redacted]", text)
    return text[:300]


def _idea(raw: dict[str, Any], index: int) -> TradeIdea:
    prefix = f"ideas[{index}]"
    _require(
        raw,
        ("ticker", "direction", "thesis", "sentiment", "confidence", "horizon", "catalysts", "citations"),
        prefix,
    )
    try:
        return TradeIdea(
            ticker=str(raw["ticker"]),
            direction=str(raw["direction"]),
            thesis=str(raw["thesis"]),
            sentiment=_as_float(raw["sentiment"], f"{prefix}.sentiment"),
            confidence=_as_float(raw["confidence"], f"{prefix}.confidence"),
            horizon=str(raw["horizon"]),
            catalysts=[_catalyst(item, index, pos) for pos, item in enumerate(_as_list(raw["catalysts"], f"{prefix}.catalysts"))],
            citations=[_citation(item, index, pos) for pos, item in enumerate(_as_list(raw["citations"], f"{prefix}.citations"))],
        )
    except (TypeError, ValueError) as exc:
        raise ParseError(str(exc)) from exc


def _catalyst(raw: Any, idea_index: int, pos: int) -> Catalyst:
    if not isinstance(raw, dict):
        raise ParseError(f"ideas[{idea_index}].catalysts[{pos}] must be an object")
    _require(raw, ("category", "summary"), f"ideas[{idea_index}].catalysts[{pos}]")
    citation_ids = raw.get("citation_ids") or []
    if not isinstance(citation_ids, list):
        raise ParseError(f"ideas[{idea_index}].catalysts[{pos}].citation_ids must be an array")
    return Catalyst(
        category=str(raw["category"]).strip().lower(),
        summary=str(raw["summary"]).strip(),
        citation_ids=[str(item) for item in citation_ids],
    )


def _citation(raw: Any, idea_index: int, pos: int) -> Citation:
    if not isinstance(raw, dict):
        raise ParseError(f"ideas[{idea_index}].citations[{pos}] must be an object")
    _require(raw, ("source_id", "kind", "locator", "excerpt"), f"ideas[{idea_index}].citations[{pos}]")
    kind = str(raw["kind"]).strip().lower()
    if kind not in {"x_post", "news", "web", "other"}:
        kind = "other"
    return Citation(
        source_id=str(raw["source_id"]).strip(),
        kind=kind,
        locator=str(raw["locator"]).strip(),
        excerpt=str(raw["excerpt"]).strip(),
    )


def _require(raw: dict[str, Any], keys: tuple[str, ...], prefix: str) -> None:
    missing = [key for key in keys if key not in raw]
    if missing:
        raise ParseError(f"{prefix} is missing {', '.join(missing)}")


def _as_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise ParseError(f"{label} must be an array")
    return value


def _as_float(value: Any, label: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ParseError(f"{label} must be a number") from exc


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes"}:
            return True
        if lowered in {"false", "no"}:
            return False
    raise ParseError("confirm must be a boolean")
