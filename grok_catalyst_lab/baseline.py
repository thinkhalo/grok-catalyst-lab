"""Deterministic stand-in for a second advisor.

The cutoffs below are round teaching values so a reviewer can see the
comparison log without a second API key. They are not live trading rules.
"""

from __future__ import annotations

from grok_catalyst_lab.models import Advice, MarketContext, TradeIdea

# Demo-only gates. A long idea needs clearly positive sentiment, a short idea
# clearly negative sentiment, and either side needs a middling confidence.
LONG_SENTIMENT = 0.4
SHORT_SENTIMENT = -0.4
MIN_CONFIDENCE = 0.5
DEMO_SIZE = 0.5


class BaselineAdvisor:
    provider = "baseline"
    model = "demo-heuristic"
    label = "baseline:demo-heuristic"

    def advise(self, idea: TradeIdea, context: MarketContext | None, prompt: str) -> Advice:
        del context, prompt
        confirm = _aligned(idea)
        if confirm:
            reasoning = (
                "Demo baseline keeps the idea: direction and sentiment point the same way "
                "and confidence clears the illustrative gate."
            )
            size = DEMO_SIZE
            confidence = 0.6
        else:
            reasoning = (
                "Demo baseline passes: sentiment and direction disagree, or confidence "
                "is below the illustrative gate."
            )
            size = 0.0
            confidence = 0.4
        return Advice(confirm=confirm, confidence=confidence, size_fraction=size, reasoning=reasoning)


def _aligned(idea: TradeIdea) -> bool:
    if idea.confidence < MIN_CONFIDENCE or idea.direction == "flat":
        return False
    if idea.direction == "long":
        return idea.sentiment >= LONG_SENTIMENT
    if idea.direction == "short":
        return idea.sentiment <= SHORT_SENTIMENT
    return False
