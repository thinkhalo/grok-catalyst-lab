"""Prompt text for the radar and the optional reviewer.

The wording is a demonstration prompt. It asks for cited catalysts and a
structured call. It does not encode a live trading policy.
"""

from __future__ import annotations

from grok_catalyst_lab.models import MarketContext, TradeIdea

RADAR_SYSTEM = (
    "You are a research assistant preparing a catalyst brief. "
    "You do not place orders. No account, balance, or position data is available. "
    "Use only what the X search and web search tools return. "
    "If a source does not support a claim, leave it out."
)

ADVISOR_SYSTEM = (
    "You are a second-pass reviewer of one research idea. "
    "You do not place orders. Judge whether the cited thesis is coherent. "
    "size_fraction is an illustrative weight from 0 to 1, not a live order size."
)


def build_radar_prompt(watchlist: list[str], as_of: str, *, strict_asof: bool = False) -> str:
    names = ", ".join(watchlist)
    asof_rule = ""
    if strict_asof:
        asof_rule = f"""
Date rule: today is {as_of}. Use only posts and information published before {as_of}.
Ignore anything later, even if you know about it. Use keyword and semantic search only, and do not
fetch threads or replies, because replies can be dated after {as_of}. Do not search the open web.
"""
    return f"""{RADAR_SYSTEM}

--- CATALYST RADAR ---

As of: {as_of}
Watchlist: {names}
{asof_rule}
Search recent X posts and web or news pages for each name. Extract a catalyst
only when a source supports it. Categories to look for:

- earnings chatter
- guidance
- regulatory news
- large on-chain or whale-style moves
- unusual hype

Return one idea per watchlist name:

- ticker
- direction: long, short, or flat (flat when the sources do not support a call)
- thesis: two or three sentences using only cited facts
- sentiment: -1 bearish to 1 bullish
- confidence: 0 to 1
- horizon: intraday, swing, or position
- catalysts: category, summary, and the citation ids that support the summary
- citations: source_id, kind (x_post, news, web), locator (the tool URL), and a short excerpt that appears in the source

Do not invent handles, links, or figures. If you did not see a number in a source, do not put it in the thesis.
"""


def build_advisor_prompt(idea: TradeIdea, context: MarketContext | None) -> str:
    catalysts = "\n".join(
        f"- {item.category}: {item.summary}" for item in idea.catalysts
    ) or "- none"
    citations = "\n".join(
        f"- {item.source_id} ({item.kind}) {item.locator}: {item.excerpt}" for item in idea.citations
    ) or "- none"
    if context is None:
        market = "No price snapshot was supplied."
    else:
        market = (
            f"{context.ticker} last {context.last_close:.4g} vs prior {context.prior_close:.4g} "
            f"({context.bar_change_pct:+.2f}%), window {context.window_low:.4g} to {context.window_high:.4g}."
        )
    return f"""{ADVISOR_SYSTEM}

--- IDEA REVIEW ---

Ticker: {idea.ticker}
Direction: {idea.direction}
Horizon: {idea.horizon}
Sentiment: {idea.sentiment:.2f}
Confidence: {idea.confidence:.2f}
Thesis: {idea.thesis}

Catalysts:
{catalysts}

Citations:
{citations}

Market snapshot:
{market}

Decide whether to keep the idea. confirm is true only when the citations support the thesis.
confidence is your own 0 to 1. size_fraction is 0 when you pass, otherwise a fraction of a full illustrative unit.
"""


def context_from_bars(ticker: str, closes: list[tuple[str, float]]) -> MarketContext | None:
    """Build a small snapshot from caller-supplied closes, oldest first."""
    if len(closes) < 2:
        return None
    window = closes[-5:]
    prices = [price for _, price in window]
    last = closes[-1][1]
    prior = closes[-2][1]
    if prior == 0:
        change = 0.0
    else:
        change = (last / prior - 1.0) * 100.0
    return MarketContext(
        ticker=ticker,
        last_close=last,
        prior_close=prior,
        bar_change_pct=change,
        window_high=max(prices),
        window_low=min(prices),
    )
