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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from grok_catalyst_lab.models import Bar, Outcome
from grok_catalyst_lab.store import StoredSignal

HOLD_BARS: dict[str, int] = {
    "intraday": 1,
    "swing": 3,
    "position": 5,
}

# Bump when paper-fill rules change so stored outcomes stay traceable.
SCORING_VERSION = "paper-v2"
# Extra calendar days before the oldest as-of so a weekend crypto entry still
# has a prior benchmark close.
BENCHMARK_LOOKBACK_DAYS = 7


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian algorithm. Used only for Good Friday."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _observed_fixed_holiday(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (weekday - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def nyse_full_day_closures(start_year: int = 1990, end_year: int = 2040) -> frozenset[str]:
    """NYSE full-day closures from weekday rules, including observed dates."""
    holidays: set[str] = set()
    for year in range(start_year, end_year + 1):
        holidays.add(_observed_fixed_holiday(date(year, 1, 1)).isoformat())
        holidays.add(_nth_weekday(year, 1, 0, 3).isoformat())
        holidays.add(_nth_weekday(year, 2, 0, 3).isoformat())
        holidays.add((_easter_sunday(year) - timedelta(days=2)).isoformat())
        holidays.add(_last_weekday(year, 5, 0).isoformat())
        if year >= 2022:
            holidays.add(_observed_fixed_holiday(date(year, 6, 19)).isoformat())
        holidays.add(_observed_fixed_holiday(date(year, 7, 4)).isoformat())
        holidays.add(_nth_weekday(year, 9, 0, 1).isoformat())
        holidays.add(_nth_weekday(year, 11, 3, 4).isoformat())
        holidays.add(_observed_fixed_holiday(date(year, 12, 25)).isoformat())
    return frozenset(holidays)


# Full-day NYSE closures for entry checks, pending dates, and scorecard session counts.
NYSE_HOLIDAYS: frozenset[str] = nyse_full_day_closures()


def is_crypto(symbol: str) -> bool:
    return symbol.upper().endswith("-USD")


def expected_score_date(symbol: str, as_of: str, bars: list[Bar], hold: int) -> str:
    """Estimated date of the exit close for a call that is not scorable yet.

    A call needs the entry close plus ``hold`` more closes after its as-of
    date. Crypto trades every day. Equities skip weekends and NYSE holidays.
    """
    crypto = is_crypto(symbol)
    day = date.fromisoformat(bars[-1].date if bars else as_of)
    for _ in range(max(0, hold + 1 - len(bars))):
        day += timedelta(days=1)
        while not crypto and (day.weekday() >= 5 or day.isoformat() in NYSE_HOLIDAYS):
            day += timedelta(days=1)
    return day.isoformat()


@dataclass
class PriceBook:
    benchmark: str
    series: dict[str, list[Bar]] = field(default_factory=dict)
    disclaimer: str = ""
    source: str = "fixture"
    window_start: str | None = None
    window_end: str | None = None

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
        dates = [bar.date for rows in series.values() for bar in rows]
        window_start = min(dates) if dates else None
        window_end = None
        if dates:
            window_end = (date.fromisoformat(max(dates)) + timedelta(days=1)).isoformat()
        return cls(
            benchmark=benchmark,
            series=series,
            disclaimer=str(payload.get("disclaimer") or ""),
            source="fixture",
            window_start=window_start,
            window_end=window_end,
        )

    @classmethod
    def from_yfinance(cls, symbols: list[str], start: str, end: str, benchmark: str = "SPY") -> PriceBook:
        """Optional public marks. Not used by the fixture path."""
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover - optional extra
            raise RuntimeError("Public price downloads need yfinance. pip install yfinance") from exc
        names = list(dict.fromkeys([*symbols, benchmark]))
        # threads=False: yfinance's parallel download can fail on its sqlite cache lock and
        # silently return no rows for a symbol, which would make a scorable call look pending.
        frame = yf.download(names, start=start, end=end, auto_adjust=True, progress=False, threads=False)
        if frame.empty:
            raise RuntimeError("price download returned no rows")
        closes = frame["Close"]
        series: dict[str, list[Bar]] = {}
        batch_unlabeled = len(names) == 1
        for symbol in names:
            try:
                series[symbol.upper()] = bars_from_closes(closes, symbol, allow_unlabeled=batch_unlabeled)
            except RuntimeError:
                series[symbol.upper()] = []
        for symbol in [name for name in names if not series[name.upper()]]:
            single = yf.download(symbol, start=start, end=end, auto_adjust=True, progress=False, threads=False)
            if not single.empty:
                series[symbol.upper()] = bars_from_closes(single["Close"], symbol, allow_unlabeled=True)
        missing = [name for name in names if not series[name.upper()]]
        if missing:
            raise RuntimeError(f"price download returned no rows for {', '.join(missing)}")
        return cls(
            benchmark=benchmark.upper(),
            series=series,
            disclaimer="Downloaded public closes.",
            source="yfinance",
            window_start=start,
            window_end=end,
        )


def first_session_after(symbol: str, as_of: str) -> str:
    """First session that can supply the entry close after ``as_of``."""
    day = date.fromisoformat(as_of) + timedelta(days=1)
    if is_crypto(symbol):
        return day.isoformat()
    while day.weekday() >= 5 or day.isoformat() in NYSE_HOLIDAYS:
        day += timedelta(days=1)
    return day.isoformat()


def history_covers_entry(signal: StoredSignal, book: PriceBook) -> bool:
    """True when the first available close after as-of is the real next session.

    A rolling window that starts after the signal date makes the first remaining
    close look like an entry. That later bar is missing early history, not a fill.
    """
    asset = book.bars_after(signal.ticker, signal.as_of)
    if not asset:
        return True
    return asset[0].date <= first_session_after(signal.ticker, signal.as_of)


def required_price_window(signals: list[StoredSignal], today: date | None = None) -> tuple[str, str]:
    """Start and exclusive end dates covering every call, plus prior benchmark bars."""
    end = (today or datetime.now(timezone.utc).date()).isoformat()
    if not signals:
        start = (date.fromisoformat(end) - timedelta(days=150)).isoformat()
        return start, end
    oldest = min(date.fromisoformat(signal.as_of) for signal in signals)
    start = (oldest - timedelta(days=BENCHMARK_LOOKBACK_DAYS)).isoformat()
    return start, end


def _stamp(outcome: Outcome, book: PriceBook) -> Outcome:
    outcome.price_source = book.source
    outcome.benchmark = book.benchmark
    outcome.window_start = book.window_start
    outcome.window_end = book.window_end
    outcome.scoring_version = SCORING_VERSION
    return outcome


def evaluate(signal: StoredSignal, book: PriceBook) -> Outcome:
    if signal.direction == "flat":
        return _stamp(Outcome(signal_id=signal.id, status="abstain"), book)
    hold = HOLD_BARS.get(signal.horizon)
    if hold is None:
        return _stamp(Outcome(signal_id=signal.id, status="bad_horizon"), book)
    asset = book.bars_after(signal.ticker, signal.as_of)
    if asset and not history_covers_entry(signal, book):
        return _stamp(Outcome(signal_id=signal.id, status="missing_early_history"), book)
    if len(asset) <= hold:
        return _stamp(
            Outcome(
                signal_id=signal.id,
                status="insufficient_history",
                score_after=expected_score_date(signal.ticker, signal.as_of, asset, hold),
            ),
            book,
        )
    entry = asset[0]
    exit_bar = asset[hold]
    bench_bars = book.series.get(book.benchmark, [])
    bench_entry = mark_on_or_before(bench_bars, entry.date)
    bench_exit = mark_on_or_before(bench_bars, exit_bar.date)
    if bench_entry is None or bench_exit is None:
        return _stamp(Outcome(signal_id=signal.id, status="unaligned_benchmark"), book)
    if entry.close <= 0 or bench_entry.close <= 0:
        return _stamp(Outcome(signal_id=signal.id, status="bad_price"), book)
    if signal.direction == "short":
        asset_return = (entry.close - exit_bar.close) / entry.close
    else:
        asset_return = (exit_bar.close - entry.close) / entry.close
    benchmark_return = (bench_exit.close - bench_entry.close) / bench_entry.close
    hit = 1 if asset_return > 0 else 0
    return _stamp(
        Outcome(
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
            score_after=exit_bar.date,
        ),
        book,
    )


def evaluate_all(signals: list[StoredSignal], book: PriceBook) -> list[Outcome]:
    return [evaluate(signal, book) for signal in signals]


def _label_matches(label: Any, symbol: str) -> bool:
    parts = label if isinstance(label, tuple) else (label,)
    return symbol in parts or symbol.upper() in {str(part).upper() for part in parts}


def _unlabeled(label: Any) -> bool:
    parts = label if isinstance(label, tuple) else (label,)
    names = {str(part).strip().upper() for part in parts}
    return names <= {"", "CLOSE", "ADJ CLOSE", "ADJ_CLOSE"}


def close_column(closes: Any, symbol: str, *, allow_unlabeled: bool = False) -> Any:
    """Pick one symbol's closes from a Series or a one-or-many-column frame.

    A batch response must name the requested symbol. An unlabeled series is
    accepted only when the caller asked for one symbol.
    """
    columns = getattr(closes, "columns", None)
    if columns is None:
        if allow_unlabeled:
            return closes
        raise RuntimeError(f"no close series for {symbol}")
    labels = list(columns)
    if symbol in labels:
        return closes[symbol]
    for label in labels:
        if _label_matches(label, symbol):
            return closes[label]
    if allow_unlabeled and len(labels) == 1 and _unlabeled(labels[0]):
        return closes.iloc[:, 0]
    raise RuntimeError(f"no close series for {symbol}")


def bars_from_closes(closes: Any, symbol: str, *, allow_unlabeled: bool = False) -> list[Bar]:
    column = close_column(closes, symbol, allow_unlabeled=allow_unlabeled)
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
