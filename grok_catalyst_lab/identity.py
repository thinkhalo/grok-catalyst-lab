"""Stable hashes for consistency checks.

The same watchlist, as-of date, and search window should be comparable
across reruns. The decision hash covers the call itself, not wording whitespace.
"""

from __future__ import annotations

import hashlib
import json

from grok_catalyst_lab.models import TradeIdea


def input_fingerprint(
    watchlist: list[str],
    as_of: str,
    fixture_id: str,
    *,
    search_from: str = "",
    search_to: str = "",
) -> str:
    payload = {
        "as_of": as_of,
        "fixture_id": fixture_id,
        "search_from": search_from,
        "search_to": search_to,
        "watchlist": sorted(symbol.upper() for symbol in watchlist),
    }
    return _hash(payload)


def decision_fingerprint(idea: TradeIdea) -> str:
    payload = {
        "confidence": round(idea.confidence, 2),
        "direction": idea.direction,
        "horizon": idea.horizon,
        "sentiment": round(idea.sentiment, 2),
        "thesis": " ".join(idea.thesis.split()).lower(),
        "ticker": idea.ticker.upper(),
    }
    return _hash(payload)


def _hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
