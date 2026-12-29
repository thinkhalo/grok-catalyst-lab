"""Dataclasses shared by the radar, the optional advisor, and the lab."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Direction = Literal["long", "short", "flat"]
Horizon = Literal["intraday", "swing", "position"]
CatalystCategory = Literal["earnings", "guidance", "regulatory", "onchain", "hype", "other"]
CitationKind = Literal["x_post", "news", "web", "other"]

DIRECTIONS: frozenset[str] = frozenset({"long", "short", "flat"})
HORIZONS: frozenset[str] = frozenset({"intraday", "swing", "position"})
CATEGORIES: frozenset[str] = frozenset({"earnings", "guidance", "regulatory", "onchain", "hype", "other"})
CITATION_KINDS: frozenset[str] = frozenset({"x_post", "news", "web", "other"})


def clamp(value: float, low: float, high: float) -> float:
    number = float(value)
    if number < low:
        return low
    if number > high:
        return high
    return number


@dataclass
class Citation:
    source_id: str
    kind: CitationKind
    locator: str
    excerpt: str


@dataclass
class Catalyst:
    category: CatalystCategory
    summary: str
    citation_ids: list[str]


@dataclass
class TradeIdea:
    """One structured call. Direction 'flat' means the model abstained."""

    ticker: str
    direction: Direction
    thesis: str
    sentiment: float
    confidence: float
    horizon: Horizon
    catalysts: list[Catalyst]
    citations: list[Citation]

    def __post_init__(self) -> None:
        self.ticker = str(self.ticker).strip().upper()
        self.direction = str(self.direction).strip().lower()
        self.horizon = str(self.horizon).strip().lower()
        self.thesis = str(self.thesis).strip()
        self.sentiment = clamp(self.sentiment, -1.0, 1.0)
        self.confidence = clamp(self.confidence, 0.0, 1.0)
        if self.direction not in DIRECTIONS:
            raise ValueError(f"direction must be one of {sorted(DIRECTIONS)}")
        if self.horizon not in HORIZONS:
            raise ValueError(f"horizon must be one of {sorted(HORIZONS)}")
        for catalyst in self.catalysts:
            if catalyst.category not in CATEGORIES:
                catalyst.category = "other"


@dataclass
class IdeaBatch:
    """Top-level object requested from the model."""

    ideas: list[TradeIdea]


@dataclass
class Advice:
    """Optional second-pass review of one idea. Not an order."""

    confirm: bool
    confidence: float
    size_fraction: float
    reasoning: str

    def __post_init__(self) -> None:
        self.confidence = clamp(self.confidence, 0.0, 1.0)
        self.size_fraction = clamp(self.size_fraction, 0.0, 1.0)
        self.reasoning = str(self.reasoning).strip()


@dataclass
class MarketContext:
    """A few public or synthetic closes. Not an account snapshot."""

    ticker: str
    last_close: float
    prior_close: float
    bar_change_pct: float
    window_high: float
    window_low: float


@dataclass
class ScanResult:
    as_of: str
    watchlist: list[str]
    ideas: list[TradeIdea]
    mode: str
    model: str
    input_hash: str
    fixture_id: str
    tool_citation_urls: list[str] = field(default_factory=list)
    raw_json: str = ""
    usage: dict = field(default_factory=dict)
    search_from: str = ""
    search_to: str = ""


@dataclass
class Bar:
    date: str
    close: float


@dataclass
class Outcome:
    signal_id: int
    status: str
    entry_date: str | None = None
    exit_date: str | None = None
    entry_price: float | None = None
    exit_price: float | None = None
    asset_return: float | None = None
    benchmark_return: float | None = None
    excess_return: float | None = None
    hit: int | None = None
    score_after: str | None = None
    price_source: str | None = None
    benchmark: str | None = None
    window_start: str | None = None
    window_end: str | None = None
    scoring_version: str | None = None
