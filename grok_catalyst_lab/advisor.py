"""Optional second pass: Grok reviews an idea, a shadow reviews it too.

The primary result is the one a caller would keep. Shadows are logged.
Async mode returns the primary advice immediately and finishes shadows on
a background thread, with a cap so a slow shadow cannot pile up.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict
from typing import Any, Protocol

from grok_catalyst_lab.models import Advice, MarketContext, TradeIdea
from grok_catalyst_lab.parsing import ParseError, parse_advice, parse_json_object, public_error
from grok_catalyst_lab.prompts import build_advisor_prompt
from grok_catalyst_lab.schema import schema_for
from grok_catalyst_lab.xai_client import XaiClient


class Reviewer(Protocol):
    label: str
    provider: str
    model: str

    def advise(self, idea: TradeIdea, context: MarketContext | None, prompt: str) -> Advice: ...


class ComparisonLog:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []
        self._cond = threading.Condition()

    def add(self, record: dict[str, Any]) -> None:
        with self._cond:
            self.records.append(record)
            self._cond.notify_all()

    def wait_until(self, count: int, timeout: float) -> bool:
        with self._cond:
            return self._cond.wait_for(lambda: len(self.records) >= count, timeout)


class GrokReviewer:
    """Primary reviewer. Search stays off: the radar already gathered sources."""

    provider = "xai"

    def __init__(self, client: XaiClient) -> None:
        self._client = client
        self.model = client.model
        self.label = client.label

    def advise(self, idea: TradeIdea, context: MarketContext | None, prompt: str) -> Advice:
        del idea, context
        raw = self._client.complete_json(
            prompt,
            schema_for(Advice),
            schema_name="signal_advice",
            search=False,
        )
        return parse_advice(parse_json_object(raw.text))


class ScriptedReviewer:
    """Offline primary. Plays back a recorded advice object through the parser."""

    provider = "scripted"
    model = "offline-fixture"
    label = "scripted:offline-fixture"

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def advise(self, idea: TradeIdea, context: MarketContext | None, prompt: str) -> Advice:
        del context, prompt
        raw = self._payload.get(idea.ticker)
        if not isinstance(raw, dict):
            raise ParseError(f"no scripted advice for {idea.ticker}")
        return parse_advice(raw)


class ShadowComparison:
    def __init__(
        self,
        primary: Reviewer,
        shadows: list[Reviewer],
        *,
        mode: str = "blocking",
        max_concurrent: int = 2,
        log: ComparisonLog | None = None,
    ) -> None:
        if mode not in {"blocking", "async"}:
            raise ValueError("mode must be blocking or async")
        self.primary = primary
        self.shadows = list(shadows)
        self.mode = mode
        self.log = log or ComparisonLog()
        self._slots = threading.BoundedSemaphore(max(1, int(max_concurrent)))
        self._threads: list[threading.Thread] = []

    def review(self, idea: TradeIdea, context: MarketContext | None = None) -> Advice | None:
        prompt = build_advisor_prompt(idea, context)
        if self.mode == "async":
            primary_result = _call_backend(self.primary, idea, context, prompt, role="primary")
            self._dispatch_async(idea, context, prompt, primary_result)
            return primary_result["advice"]
        results = [_call_backend(self.primary, idea, context, prompt, role="primary")]
        results.extend(_call_backend(shadow, idea, context, prompt, role="shadow") for shadow in self.shadows)
        self._record("blocking", "completed" if self.shadows else "no_shadows", idea, results)
        return results[0]["advice"]

    def wait(self, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        for thread in list(self._threads):
            remaining = deadline - time.monotonic()
            if remaining > 0:
                thread.join(remaining)
        self._mark_timed_out()

    def _dispatch_async(
        self,
        idea: TradeIdea,
        context: MarketContext | None,
        prompt: str,
        primary_result: dict[str, Any],
    ) -> None:
        if not self.shadows:
            self._record("async", "no_shadows", idea, [primary_result])
            return
        if not self._slots.acquire(blocking=False):
            skipped = [_skipped(shadow) for shadow in self.shadows]
            self._record("async", "skipped_backpressure", idea, [primary_result, *skipped])
            return
        record = self._record(
            "async",
            "pending",
            idea,
            [primary_result, *[_pending(shadow) for shadow in self.shadows]],
        )
        thread = threading.Thread(
            target=self._collect,
            args=(idea, context, prompt, primary_result, record),
            name="advisor-shadow",
            daemon=True,
        )
        self._threads.append(thread)
        thread.start()

    def _collect(
        self,
        idea: TradeIdea,
        context: MarketContext | None,
        prompt: str,
        primary_result: dict[str, Any],
        record: dict[str, Any],
    ) -> None:
        try:
            shadow_results = [
                _call_backend(shadow, idea, context, prompt, role="shadow") for shadow in self.shadows
            ]
            self._replace(record, "completed", [primary_result, *shadow_results])
        except Exception as exc:  # pragma: no cover - per-call errors are caught below
            failed = [_failed(shadow, exc) for shadow in self.shadows]
            self._replace(record, "collector_error", [primary_result, *failed])
        finally:
            self._slots.release()

    def _record(self, mode: str, dispatch: str, idea: TradeIdea, results: list[dict[str, Any]]) -> dict[str, Any]:
        public = [_public_result(item) for item in results]
        record = {
            "hook": "confirm_idea",
            "ticker": idea.ticker,
            "comparison_mode": mode,
            "shadow_dispatch": dispatch,
            "primary_label": self.primary.label,
            "results": public,
            "agreement": _agreement(public),
        }
        self.log.add(record)
        return record

    def _replace(self, record: dict[str, Any], dispatch: str, results: list[dict[str, Any]]) -> None:
        public = [_public_result(item) for item in results]
        with self.log._cond:
            if record.get("shadow_dispatch") == "timed_out":
                return
            record["shadow_dispatch"] = dispatch
            record["results"] = public
            record["agreement"] = _agreement(public)
            self.log._cond.notify_all()

    def _mark_timed_out(self) -> None:
        with self.log._cond:
            for record in self.log.records:
                if record.get("shadow_dispatch") != "pending":
                    continue
                record["shadow_dispatch"] = "timed_out"
                for item in record["results"]:
                    if item["role"] == "shadow" and item["response"] is None and not item["error"]:
                        item["error"] = "shadow comparison timed out before the result was saved"
                record["agreement"] = _agreement(record["results"])
            self.log._cond.notify_all()


def _call_backend(
    reviewer: Reviewer,
    idea: TradeIdea,
    context: MarketContext | None,
    prompt: str,
    *,
    role: str,
) -> dict[str, Any]:
    started = time.perf_counter()
    advice: Advice | None = None
    error: str | None = None
    try:
        advice = reviewer.advise(idea, context, prompt)
    except Exception as exc:
        error = public_error(exc)
    return {
        "role": role,
        "label": reviewer.label,
        "provider": reviewer.provider,
        "model": reviewer.model,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "error": error,
        "advice": advice,
    }


def _pending(reviewer: Reviewer) -> dict[str, Any]:
    return {
        "role": "shadow",
        "label": reviewer.label,
        "provider": reviewer.provider,
        "model": reviewer.model,
        "latency_ms": 0.0,
        "error": None,
        "advice": None,
    }


def _skipped(reviewer: Reviewer) -> dict[str, Any]:
    return {
        "role": "shadow",
        "label": reviewer.label,
        "provider": reviewer.provider,
        "model": reviewer.model,
        "latency_ms": 0.0,
        "error": "shadow comparison skipped: max concurrent async jobs reached",
        "advice": None,
    }


def _failed(reviewer: Reviewer, exc: Exception) -> dict[str, Any]:
    return {
        "role": "shadow",
        "label": reviewer.label,
        "provider": reviewer.provider,
        "model": reviewer.model,
        "latency_ms": 0.0,
        "error": public_error(exc),
        "advice": None,
    }


def _public_result(item: dict[str, Any]) -> dict[str, Any]:
    advice = item["advice"]
    return {
        "role": item["role"],
        "label": item["label"],
        "provider": item["provider"],
        "model": item["model"],
        "latency_ms": item["latency_ms"],
        "error": item["error"],
        "response": asdict(advice) if advice is not None else None,
    }


def _agreement(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    primary = next((item for item in results if item["role"] == "primary"), None)
    if primary is None or primary["response"] is None:
        return []
    rows: list[dict[str, Any]] = []
    for item in results:
        if item["role"] != "shadow":
            continue
        response = item["response"]
        if response is None:
            rows.append({"label": item["label"], "agree_confirm": None, "confidence_delta": None})
            continue
        rows.append(
            {
                "label": item["label"],
                "agree_confirm": bool(response["confirm"]) == bool(primary["response"]["confirm"]),
                "confidence_delta": round(float(response["confidence"]) - float(primary["response"]["confidence"]), 4),
            }
        )
    return rows
