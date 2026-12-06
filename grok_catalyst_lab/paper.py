"""Paper-fill a logged call against a price series.

Entry is the first close after the signal date. Exit is ``hold_bars`` closes
later on that same series. The benchmark mark for each of those dates is the
latest benchmark close on or before that date, so a weekend crypto bar is not
compared with a later equity session. If the benchmark has no close on or
before a date, the call is left unscored. A later benchmark close is never
used. Flat calls abstain. These bar counts are eval windows, not a live
holding policy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from grok_catalyst_lab.models import Bar, Outcome
from grok_catalyst_lab.store import StoredSignal

HOLD_BARS: dict[str, int] = {
    "intraday": 1,
    "swing": 3,
    "position": 5,
}


@dataclass
class PriceBook:
    benchmark: str
    series: dict[str, list[Bar]] = field(default_factory=dict)
    disclaimer: str = ""

    def bars_after(self, symbol: str, as_of: str) -> list[Bar]:
        rows = self.series.get(symbol, [])
        return [bar for bar in rows if bar.date > as_of]

    @classmethod
    def from_json(cls, path: Path) -> PriceBook:
        payload = json.loads(path.read_text(encoding="utf-8"))
        series: dict[str, list[Bar]] = {}
        for symbol, rows in payload.get("series", {}).items():
            bars = [Bar(date=str(row["date"]), close=float(row["close"])) for row in rows]
            series[str(symbol).upper()] = sorted(bars, key=lambda bar: bar.date)
        benchmark = str(payload.get("benchmark") or "BENCH").upper()
        return cls(benchmark=benchmark, series=series, disclaimer=str(payload.get("disclaimer") or ""))

    @classmethod
    def from_yfinance(cls, symbols: list[str], start: str, end: str, benchmark: str = "SPY") -> PriceBook:
        """Optional public marks. Not used by the fixture path."""
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover - optional extra
            raise RuntimeError("Public price downloads need yfinance. pip install yfinance") from exc
        names = list(dict.fromkeys([*symbols, benchmark]))
        frame = yf.download(names, start=start, end=end, auto_adjust=True, progress=False)
        if frame.empty:
            raise RuntimeError("price download returned no rows")
        closes = frame["Close"]
        series: dict[str, list[Bar]] = {}
        for symbol in names:
            series[symbol.upper()] = bars_from_closes(closes, symbol)
        return cls(benchmark=benchmark.upper(), series=series, disclaimer="Downloaded public closes.")


def evaluate(signal: StoredSignal, book: PriceBook) -> Outcome:
    if signal.direction == "flat":
        return Outcome(signal_id=signal.id, status="abstain")
    hold = HOLD_BARS.get(signal.horizon)
    if hold is None:
        return Outcome(signal_id=signal.id, status="bad_horizon")
    asset = book.bars_after(signal.ticker, signal.as_of)
    if len(asset) <= hold:
        return Outcome(signal_id=signal.id, status="insufficient_history")
    entry = asset[0]
    exit_bar = asset[hold]
    bench_bars = book.series.get(book.benchmark, [])
    bench_entry = mark_on_or_before(bench_bars, entry.date)
    bench_exit = mark_on_or_before(bench_bars, exit_bar.date)
    if bench_entry is None or bench_exit is None:
        return Outcome(signal_id=signal.id, status="unaligned_benchmark")
    if entry.close <= 0 or bench_entry.close <= 0:
        return Outcome(signal_id=signal.id, status="bad_price")
    if signal.direction == "short":
        asset_return = (entry.close - exit_bar.close) / entry.close
    else:
        asset_return = (exit_bar.close - entry.close) / entry.close
    benchmark_return = (bench_exit.close - bench_entry.close) / bench_entry.close
    hit = 1 if asset_return > 0 else 0
    return Outcome(
        signal_id=signal.id,
        status="scored",
        entry_date=entry.date,
        exit_date=exit_bar.date,
        entry_price=entry.close,
        exit_price=exit_bar.close,
        asset_return=asset_return,
        benchmark_return=benchmark_return,
        excess_return=asset_return - benchmark_return,
        hit=hit,
    )


def evaluate_all(signals: list[StoredSignal], book: PriceBook) -> list[Outcome]:
    return [evaluate(signal, book) for signal in signals]


def close_column(closes: Any, symbol: str) -> Any:
    """Pick one symbol's closes from a Series or a one-or-many-column frame.

    yfinance keeps a column index even when only one ticker was requested, so
    the choice follows the object that came back, not the number of names.
    """
    columns = getattr(closes, "columns", None)
    if columns is None:
        return closes
    labels = list(columns)
    if symbol in labels:
        return closes[symbol]
    for label in labels:
        if symbol in (label if isinstance(label, tuple) else (label,)):
            return closes[label]
    if len(labels) == 1:
        return closes.iloc[:, 0]
    raise RuntimeError(f"no close series for {symbol}")


def bars_from_closes(closes: Any, symbol: str) -> list[Bar]:
    column = close_column(closes, symbol)
    bars: list[Bar] = []
    for stamp, value in column.dropna().items():
        when = stamp.date().isoformat() if hasattr(stamp, "date") else str(stamp)[:10]
        bars.append(Bar(date=when, close=float(value)))
    return sorted(bars, key=lambda bar: bar.date)


def mark_on_or_before(bars: list[Bar], target: str) -> Bar | None:
    """Latest close on or before ``target``. Bars must be sorted by date."""
    chosen: Bar | None = None
    for bar in bars:
        if bar.date <= target:
            chosen = bar
        else:
            break
    return chosen
