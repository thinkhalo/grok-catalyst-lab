"""Eval metrics for logged calls.

Hit rate, average return versus the benchmark, an expected-calibration-error
style gap, Brier score, rerun consistency, grounding, and advisor agreement.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from grok_catalyst_lab.grounding import Finding
from grok_catalyst_lab.lookahead import cutoff_for, post_ids, post_time
from grok_catalyst_lab.paper import HOLD_BARS
from grok_catalyst_lab.store import StoredSignal

# Eval bins, not trading thresholds. The top edge is inclusive of 1.0.
CALIBRATION_BINS: tuple[tuple[float, float, str], ...] = (
    (0.0, 0.4, "low"),
    (0.4, 0.7, "mid"),
    (0.7, 1.01, "high"),
)


@dataclass
class CalBin:
    name: str
    count: int
    mean_confidence: float | None
    hit_rate: float | None
    gap: float | None


@dataclass
class TickerRow:
    ticker: str
    calls: int
    scored: int
    hits: int
    avg_return: float | None
    avg_excess: float | None


@dataclass
class ClassSplit:
    name: str
    scored: int
    hits: int
    hit_rate: float | None
    avg_return: float | None


@dataclass
class PendingRow:
    ticker: str
    as_of: str
    direction: str
    horizon: str
    hold: int
    score_after: str | None


@dataclass
class Scorecard:
    n_signals: int
    n_scored: int
    n_abstain: int
    n_unscored: int
    hit_rate: float | None
    avg_return: float | None
    avg_benchmark: float | None
    avg_excess: float | None
    brier: float | None
    ece: float | None
    calibration: list[CalBin] = field(default_factory=list)
    consistency: float | None = None
    repeated_groups: int = 0
    citation_support_rate: float | None = None
    citations_supported: int = 0
    citations_checked: int = 0
    unsupported_numbers: int = 0
    advisor_agreement: float | None = None
    advisor_compared: int = 0
    per_ticker: list[TickerRow] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    n_pending: int = 0
    n_excluded: int = 0
    pending: list[PendingRow] = field(default_factory=list)
    hit_rate_interval: tuple[float, float] | None = None
    links_returned: int = 0
    links_total: int = 0
    cited_posts: int = 0
    cited_posts_late: int = 0
    returned_posts: int = 0
    returned_posts_late: int = 0
    excluded_for_lookahead: int = 0
    sources_unavailable: int = 0
    equity: ClassSplit | None = None
    crypto: ClassSplit | None = None
    overlap_scored: int | None = None
    largest_ticker: str | None = None
    largest_ticker_share: float | None = None


def build_scorecard(
    signals: list[StoredSignal],
    outcomes: list[dict],
    findings: list[Finding],
    comparisons: list[dict],
) -> Scorecard:
    by_id = {int(row["signal_id"]): row for row in outcomes}
    scored = [by_id[signal.id] for signal in signals if signal.id in by_id and by_id[signal.id]["status"] == "scored"]
    abstain = [by_id[signal.id] for signal in signals if signal.id in by_id and by_id[signal.id]["status"] == "abstain"]
    hit_rate = _mean([1.0 if row["hit"] else 0.0 for row in scored])
    avg_return = _mean([float(row["asset_return"]) for row in scored])
    avg_benchmark = _mean([float(row["benchmark_return"]) for row in scored])
    avg_excess = _mean([float(row["excess_return"]) for row in scored])
    pending = _pending_rows(signals, by_id)
    excluded = [row for row in by_id.values() if row["status"] == "excluded_lookahead"]
    largest = _largest_ticker(signals, by_id)
    posts = _post_audit(signals)
    brier = _brier(signals, by_id)
    bins = _calibration(signals, by_id)
    ece = _ece(bins)
    consistency, repeated = _consistency(signals)
    support, supported, checked, numbers = _grounding_rates(findings)
    agreement, compared = _advisor_agreement(comparisons)
    return Scorecard(
        n_signals=len(signals),
        n_scored=len(scored),
        n_abstain=len(abstain),
        n_unscored=len(signals) - len(scored) - len(abstain),
        hit_rate=hit_rate,
        hit_rate_interval=_wilson([1 if row["hit"] else 0 for row in scored]),
        avg_return=avg_return,
        avg_benchmark=avg_benchmark,
        avg_excess=avg_excess,
        brier=brier,
        ece=ece,
        calibration=bins,
        consistency=consistency,
        repeated_groups=repeated,
        citation_support_rate=support,
        citations_supported=supported,
        citations_checked=checked,
        unsupported_numbers=numbers,
        advisor_agreement=agreement,
        advisor_compared=compared,
        per_ticker=_per_ticker(signals, by_id),
        findings=findings,
        n_pending=len(pending),
        n_excluded=len(excluded),
        pending=pending,
        links_returned=posts["cited_returned"],
        sources_unavailable=sum(1 for item in findings if item.status == "source_unavailable"),
        links_total=posts["cited"],
        cited_posts=posts["cited"],
        cited_posts_late=posts["cited_late"],
        returned_posts=posts["returned"],
        returned_posts_late=posts["returned_late"],
        excluded_for_lookahead=len(excluded),
        equity=_class_split("equity", signals, by_id, crypto=False),
        crypto=_class_split("crypto", signals, by_id, crypto=True),
        overlap_scored=_overlap_scored(signals, by_id),
        largest_ticker=largest[0],
        largest_ticker_share=largest[1],
    )


def _brier(signals: list[StoredSignal], by_id: dict[int, dict]) -> float | None:
    terms: list[float] = []
    for signal in signals:
        row = by_id.get(signal.id)
        if row is None or row["status"] != "scored" or row["hit"] is None:
            continue
        terms.append((signal.confidence - float(row["hit"])) ** 2)
    return _mean(terms)


def _calibration(signals: list[StoredSignal], by_id: dict[int, dict]) -> list[CalBin]:
    buckets: dict[str, list[tuple[float, float]]] = {name: [] for _, _, name in CALIBRATION_BINS}
    for signal in signals:
        row = by_id.get(signal.id)
        if row is None or row["status"] != "scored" or row["hit"] is None:
            continue
        for low, high, name in CALIBRATION_BINS:
            if low <= signal.confidence < high:
                buckets[name].append((signal.confidence, float(row["hit"])))
                break
    rows: list[CalBin] = []
    for _, _, name in CALIBRATION_BINS:
        pairs = buckets[name]
        if not pairs:
            rows.append(CalBin(name, 0, None, None, None))
            continue
        mean_conf = sum(item[0] for item in pairs) / len(pairs)
        hit_rate = sum(item[1] for item in pairs) / len(pairs)
        rows.append(CalBin(name, len(pairs), mean_conf, hit_rate, abs(hit_rate - mean_conf)))
    return rows


def _ece(bins: list[CalBin]) -> float | None:
    used = [item for item in bins if item.count and item.gap is not None]
    total = sum(item.count for item in used)
    if not total:
        return None
    return sum(item.count * float(item.gap) for item in used) / total


def _consistency(signals: list[StoredSignal]) -> tuple[float | None, int]:
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for signal in signals:
        groups[(signal.input_hash, signal.ticker)].append(signal.decision_hash)
    repeated = [hashes for hashes in groups.values() if len(hashes) >= 2]
    if not repeated:
        return None, 0
    rates = []
    for hashes in repeated:
        top = Counter(hashes).most_common(1)[0][1]
        rates.append(top / len(hashes))
    return sum(rates) / len(rates), len(repeated)


def select_performance_signals(signals: list[StoredSignal]) -> list[StoredSignal]:
    """Calls that belong in performance totals.

    Fixture-only and Grok Build-only databases keep their own rows. Mixed API
    logs keep live and backfill calls. Reruns never enter hit rate or returns.
    """
    modes = {signal.mode for signal in signals}
    if not signals:
        return []
    if modes <= {"fixture"}:
        return [signal for signal in signals if signal.mode == "fixture"]
    if modes <= {"grok_build"}:
        return [signal for signal in signals if signal.mode == "grok_build"]
    return [signal for signal in signals if signal.mode in {"live", "backfill"}]


def direction_consistency(signals: list[StoredSignal]) -> tuple[float | None, int]:
    """Exact direction agreement on matched ticker-days.

    Live theses are free text, so two runs never match word for word. A group
    scores 100% only when every repeated direction is the same, and 0% when any
    direction differs. The denominator is the number of repeated ticker-days.
    """
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for signal in signals:
        groups[(signal.input_hash, signal.ticker)].append(signal.direction)
    repeated = [values for values in groups.values() if len(values) >= 2]
    if not repeated:
        return None, 0
    rates = [1.0 if len(set(values)) == 1 else 0.0 for values in repeated]
    return sum(rates) / len(rates), len(repeated)


def modal_direction_share(signals: list[StoredSignal]) -> tuple[float | None, int]:
    """Most common direction's share of each repeated ticker-day.

    Kept apart from exact agreement. The denominator is the repeated-group count.
    """
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for signal in signals:
        groups[(signal.input_hash, signal.ticker)].append(signal.direction)
    repeated = [values for values in groups.values() if len(values) >= 2]
    if not repeated:
        return None, 0
    rates = [Counter(values).most_common(1)[0][1] / len(values) for values in repeated]
    return sum(rates) / len(rates), len(repeated)


_QUOTE_STATUSES = {"supported", "missing_source", "excerpt_not_in_source", "locator_mismatch"}


def _grounding_rates(findings: list[Finding]) -> tuple[float | None, int, int, int]:
    """Quote support needs source text. Link checks (no text) are counted apart."""
    checked = [item for item in findings if item.status in _QUOTE_STATUSES]
    supported = [item for item in checked if item.status == "supported"]
    numbers = sum(1 for item in findings if item.status == "unsupported_number")
    if not checked:
        return None, 0, 0, numbers
    return len(supported) / len(checked), len(supported), len(checked), numbers


def _advisor_agreement(comparisons: list[dict]) -> tuple[float | None, int]:
    flags: list[bool] = []
    for payload in comparisons:
        for row in payload.get("agreement") or []:
            if row.get("agree_confirm") is None:
                continue
            flags.append(bool(row["agree_confirm"]))
    if not flags:
        return None, 0
    return sum(1.0 for flag in flags if flag) / len(flags), len(flags)


def _per_ticker(signals: list[StoredSignal], by_id: dict[int, dict]) -> list[TickerRow]:
    grouped: dict[str, list[StoredSignal]] = defaultdict(list)
    for signal in signals:
        grouped[signal.ticker].append(signal)
    rows: list[TickerRow] = []
    for ticker in sorted(grouped):
        items = grouped[ticker]
        scored = [by_id[item.id] for item in items if item.id in by_id and by_id[item.id]["status"] == "scored"]
        hits = sum(1 for row in scored if row["hit"])
        rows.append(
            TickerRow(
                ticker=ticker,
                calls=len(items),
                scored=len(scored),
                hits=hits,
                avg_return=_mean([float(row["asset_return"]) for row in scored]),
                avg_excess=_mean([float(row["excess_return"]) for row in scored]),
            )
        )
    return rows


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _is_crypto(ticker: str) -> bool:
    return ticker.upper().endswith("-USD")


def _class_split(
    name: str, signals: list[StoredSignal], by_id: dict[int, dict], *, crypto: bool
) -> ClassSplit:
    scored = [
        by_id[signal.id]
        for signal in signals
        if signal.id in by_id
        and by_id[signal.id]["status"] == "scored"
        and _is_crypto(signal.ticker) is crypto
    ]
    hits = sum(1 for row in scored if row["hit"])
    return ClassSplit(
        name=name,
        scored=len(scored),
        hits=hits,
        hit_rate=(hits / len(scored)) if scored else None,
        avg_return=_mean([float(row["asset_return"]) for row in scored]),
    )


def _overlap_scored(signals: list[StoredSignal], by_id: dict[int, dict]) -> int | None:
    """Count scored calls whose hold window overlaps another scored call on the same ticker.

    Abstains stay out. A missing entry or exit date cannot prove overlap, so that
    call is left out of the overlap count rather than treated as independent.
    """
    windows: list[tuple[str, str, str, int]] = []
    for signal in signals:
        row = by_id.get(signal.id)
        if row is None or row["status"] != "scored":
            continue
        entry = row.get("entry_date")
        exit_date = row.get("exit_date")
        if not entry or not exit_date:
            continue
        windows.append((signal.ticker, str(entry), str(exit_date), signal.id))
    if not windows:
        return None
    overlapping = 0
    for index, (ticker, entry, exit_date, signal_id) in enumerate(windows):
        for other_index, (other_ticker, other_entry, other_exit, other_id) in enumerate(windows):
            if index == other_index or ticker != other_ticker or signal_id == other_id:
                continue
            if not (exit_date < other_entry or other_exit < entry):
                overlapping += 1
                break
    return overlapping


def _largest_ticker(signals: list[StoredSignal], by_id: dict[int, dict]) -> tuple[str | None, float | None]:
    counts: dict[str, int] = defaultdict(int)
    total = 0
    for signal in signals:
        row = by_id.get(signal.id)
        if row is None or row["status"] != "scored":
            continue
        counts[signal.ticker] += 1
        total += 1
    if not total:
        return None, None
    ticker, count = max(counts.items(), key=lambda item: (item[1], item[0]))
    return ticker, count / total


def _pending_rows(signals: list[StoredSignal], by_id: dict[int, dict]) -> list[PendingRow]:
    rows: list[PendingRow] = []
    for signal in signals:
        outcome = by_id.get(signal.id)
        if outcome is not None and outcome["status"] != "insufficient_history":
            continue
        if outcome is None and signal.direction == "flat":
            continue
        rows.append(
            PendingRow(
                ticker=signal.ticker,
                as_of=signal.as_of,
                direction=signal.direction,
                horizon=signal.horizon,
                hold=HOLD_BARS.get(signal.horizon, 3),
                score_after=(outcome or {}).get("score_after"),
            )
        )
    rows.sort(key=lambda row: (row.score_after or "9999", row.as_of, row.ticker))
    return rows


def _wilson(flags: list[int], z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson interval for the hit rate. Wide with few calls, which is the point."""
    n = len(flags)
    if n == 0:
        return None
    p = sum(flags) / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _post_audit(signals: list[StoredSignal]) -> dict[str, int]:
    """Date and return audit over X posts, counted once per scan.

    The five calls of one scan share the same returned posts, so a post is keyed by
    the scan (its input hash) and the post id.
    """
    returned_seen: dict[tuple[str, int], bool] = {}
    cited_seen: dict[tuple[str, int], tuple[bool, bool]] = {}
    for signal in signals:
        if signal.mode == "fixture" or not signal.as_of:
            continue
        cutoff = cutoff_for(signal.mode, signal.as_of)
        returned = post_ids(list(signal.tool_citation_urls))
        cited = post_ids([item.locator for item in signal.citations])
        for identifier in returned:
            returned_seen[(signal.input_hash, identifier)] = post_time(identifier) >= cutoff
        for identifier in cited:
            cited_seen[(signal.input_hash, identifier)] = (post_time(identifier) >= cutoff, identifier in returned)
    return {
        "returned": len(returned_seen),
        "returned_late": sum(1 for late in returned_seen.values() if late),
        "cited": len(cited_seen),
        "cited_late": sum(1 for late, _ in cited_seen.values() if late),
        "cited_returned": sum(1 for _, was_returned in cited_seen.values() if was_returned),
    }
