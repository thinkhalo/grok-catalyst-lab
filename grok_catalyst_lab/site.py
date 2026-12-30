"""The Pages scorecard: live Grok calls first, the invented fixture second.

Nothing here shows a bare "n/a". A metric with no scored calls says it is
pending and when it should score, or says plainly why it cannot be measured.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from grok_catalyst_lab.paper import NYSE_HOLIDAYS
from grok_catalyst_lab.report import DISCLAIMER, REPO_URL
from grok_catalyst_lab.scoring import ClassSplit, Scorecard

LIVE_WATCHLIST = "AAPL, MSFT, NVDA, BTC-USD and ETH-USD"
MAX_PENDING_ROWS = 40
STALE_AFTER_SESSIONS = 2


@dataclass
class LiveMeta:
    backfill_scans: int = 0
    daily_scans: int = 0
    rerun_scans: int = 0
    build_scans: int = 0
    backfill_first: str | None = None
    backfill_last: str | None = None
    daily_first: str | None = None
    daily_last: str | None = None
    cost_usd: float = 0.0
    posts_fetched: int = 0
    models: list[str] = field(default_factory=list)
    by_mode: dict[str, Scorecard] = field(default_factory=dict)
    last_collection_at: str | None = None
    last_score_at: str | None = None
    daily_collection_at: str | None = None
    daily_score_at: str | None = None
    backfill_collection_at: str | None = None
    backfill_score_at: str | None = None
    build_collection_at: str | None = None
    build_score_at: str | None = None
    daily_calls: int = 0
    backfill_calls: int = 0
    build_calls: int = 0
    rerun_sample_status: str | None = None
    rerun_planned: int = 0
    rerun_completed: int = 0
    consistency_path: str | None = None


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def _num(value: float) -> str:
    return f"{value:.3f}"


def _consistency_text(card: Scorecard, meta: LiveMeta) -> str:
    if card.consistency is not None:
        path = meta.consistency_path or "live API rerun"
        return (
            f"{_pct(card.consistency)} across {card.repeated_groups} repeated ticker-days"
            f" via {path}"
        )
    if meta.rerun_sample_status in {"running", "incomplete"} or meta.rerun_completed:
        planned = meta.rerun_planned or meta.rerun_completed
        return (
            f"not measured: rerun sample incomplete ({meta.rerun_completed} of {planned} days). "
            "A partial sample is not published as a consistency rate"
        )
    return "not measured: xAI credits blocked API reruns, and Grok Build daily automation is not switched on"


def pending_text(card: Scorecard) -> str:
    """What to show where a metric needs scored calls and there are none yet."""
    if card.n_pending:
        first = card.pending[0]
        when = f" (first scores about {first.score_after})" if first.score_after else ""
        return f"pending, scored after {first.hold} closes{when}"
    if card.n_signals and card.n_signals == card.n_abstain + card.n_excluded:
        return "no scorable calls (all abstained or excluded)"
    return "no calls logged yet"


def _metric(value: float | None, fmt, card: Scorecard) -> str:
    return fmt(value) if value is not None else pending_text(card)


def _list(items: list[tuple[str, object]]) -> str:
    rows = "".join(f"<li><span>{_esc(k)}</span> <strong>{_esc(v)}</strong></li>" for k, v in items)
    return f'<ul class="metrics">{rows}</ul>'


def _table(headers: list[tuple[str, bool]], rows: list[list[object]]) -> str:
    head = "".join(
        f'<th class="num">{_esc(name)}</th>' if numeric else f"<th>{_esc(name)}</th>" for name, numeric in headers
    )
    body = []
    for row in rows:
        cells = []
        for (_name, numeric), value in zip(headers, row, strict=True):
            cls = ' class="num"' if numeric else ""
            cells.append(f"<td{cls}>{_esc(value)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def _hit_rate(card: Scorecard) -> str:
    if card.hit_rate is None:
        return pending_text(card)
    text = f"{_pct(card.hit_rate)} ({round(card.hit_rate * card.n_scored)} of {card.n_scored} calls"
    if card.hit_rate_interval:
        low, high = card.hit_rate_interval
        text += f", 95% interval {_pct(low)} to {_pct(high)}"
    return text + ")"


def _calibration_rows(card: Scorecard) -> list[list[object]]:
    rows: list[list[object]] = []
    for item in card.calibration:
        if item.count:
            rows.append([item.name, item.count, _num(item.mean_confidence), _pct(item.hit_rate), _num(item.gap)])
        else:
            rows.append([item.name, 0, "no calls in this bin", "-", "-"])
    return rows


def _ticker_rows(card: Scorecard) -> list[list[object]]:
    rows: list[list[object]] = []
    for row in card.per_ticker:
        if row.scored:
            rows.append([row.ticker, row.calls, row.scored, row.hits, _pct(row.avg_return), _pct(row.avg_excess)])
        else:
            rows.append([row.ticker, row.calls, 0, 0, "pending", "pending"])
    return rows


def _mode_row(label: str, card: Scorecard | None) -> list[object]:
    if card is None or not card.n_signals:
        return [label, 0, 0, 0, "none yet", "none yet"]
    hit = _pct(card.hit_rate) if card.hit_rate is not None else "pending"
    excess = _pct(card.avg_excess) if card.avg_excess is not None else "pending"
    return [label, card.n_signals, card.n_scored, card.n_pending, hit, excess]


def _parse_stamp(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _format_stamp(value: str | None) -> str:
    stamp = _parse_stamp(value)
    if stamp is None:
        return "last scan time unknown"
    return stamp.strftime("%Y-%m-%d %H:%M UTC")


def _is_equity_session(day: date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in NYSE_HOLIDAYS


def equity_sessions_after(start: date, end: date) -> int:
    """Count US equity sessions strictly after ``start`` through ``end``."""
    if end <= start:
        return 0
    count = 0
    day = start + timedelta(days=1)
    while day <= end:
        if _is_equity_session(day):
            count += 1
        day += timedelta(days=1)
    return count


def scorecard_is_stale(meta: LiveMeta, today: date | None = None) -> bool:
    stamp = _parse_stamp(meta.last_score_at)
    if stamp is None:
        return True
    current = today or datetime.now(timezone.utc).date()
    return equity_sessions_after(stamp.date(), current) > STALE_AFTER_SESSIONS


def _stale_banner(meta: LiveMeta, today: date | None = None) -> str:
    if not scorecard_is_stale(meta, today):
        return ""
    when = _format_stamp(meta.last_score_at)
    return (
        '<p class="stale">This published scorecard is stale. Pending rows or metrics may be out of date. '
        f"Last successful score: {_esc(when)}. A stale banner means the published page is behind the scoring cadence. "
        "Pending calls are unscored eval rows, not trade recommendations.</p>"
    )


def _class_line(split: ClassSplit | None, label: str) -> tuple[str, str]:
    if split is None or split.scored == 0 or split.hit_rate is None or split.avg_return is None:
        return (label, "no scored calls")
    return (
        label,
        f"{split.scored} scored, hit rate {_pct(split.hit_rate)} ({split.hits} of {split.scored}), "
        f"average return {_pct(split.avg_return)}",
    )


def _overlap_text(card: Scorecard) -> str:
    if card.n_scored == 0 or card.overlap_scored is None:
        return "no scored calls"
    share = (
        f"{card.largest_ticker} is {card.largest_ticker_share * 100:.2f}% of scored calls"
        if card.largest_ticker and card.largest_ticker_share is not None
        else "largest ticker share unknown"
    )
    return (
        f"{card.overlap_scored} of {card.n_scored} scored calls overlap another scored call on the same ticker. "
        f"{share}."
    )


def _source_span(label: str, scans: int, first: str | None, last: str | None, calls: int) -> str | None:
    if calls == 0 and scans == 0:
        return None
    if scans == 0:
        return f"{calls} {label} call{'s' if calls != 1 else ''} (scan count unknown, dates unknown)"
    if first is None or last is None:
        dates = "dates unknown"
    elif first == last:
        dates = first
    else:
        dates = f"{first} to {last}"
    scan_word = "scan" if scans == 1 else "scans"
    return f"{scans} {label} {scan_word} ({dates})"


def _live_section(card: Scorecard, meta: LiveMeta, today: date | None = None) -> str:
    models = ", ".join(meta.models) or "grok"
    stamp = meta.last_score_at or ""
    daily_calls = meta.daily_calls or (meta.by_mode.get("daily").n_signals if meta.by_mode.get("daily") else 0)
    backfill_calls = meta.backfill_calls or (meta.by_mode.get("backfill").n_signals if meta.by_mode.get("backfill") else 0)
    build_card = meta.by_mode.get("grok_build")
    build_calls = meta.build_calls or (build_card.n_signals if build_card else 0)
    parts: list[str] = [
        f'<section id="live" data-last-score-at="{_esc(stamp)}">',
        "<h2>Paper evaluation of real model calls</h2>",
        '<p class="note">Paper-only results. No orders are placed and no account is read. These simulated fills are not a live book.</p>',
    ]
    banner = _stale_banner(meta, today)
    if banner:
        parts.append(banner)
    parts.append(
        _list(
            [
                ("Daily API collection", _format_stamp(meta.daily_collection_at)),
                ("Daily API score", _format_stamp(meta.daily_score_at)),
                ("Backfill collection", _format_stamp(meta.backfill_collection_at)),
                ("Backfill score", _format_stamp(meta.backfill_score_at)),
                ("Grok Build collection", _format_stamp(meta.build_collection_at)),
                ("Grok Build score", _format_stamp(meta.build_score_at)),
            ]
        )
    )
    spans = []
    backfill_span = _source_span("backfill", meta.backfill_scans, meta.backfill_first, meta.backfill_last, backfill_calls)
    daily_span = _source_span("daily", meta.daily_scans, meta.daily_first, meta.daily_last, daily_calls)
    if backfill_span:
        spans.append(backfill_span)
    if meta.rerun_scans:
        spans.append(f"{meta.rerun_scans} repeat scans of backfill days, used only for rerun consistency")
    if daily_span:
        spans.append(daily_span)
    api_calls = card.n_signals
    summary = (
        f"{api_calls} API calls on {LIVE_WATCHLIST}, from " + " and ".join(spans or ["no scans yet"]) + f". Model: {models}. "
        f"xAI spend so far: ${meta.cost_usd:.2f}, as reported by the API ({meta.posts_fetched} X posts fetched)."
    )
    if build_calls:
        summary += f" {build_calls} Grok Build calls are shown separately and are not in the API totals."
    parts.append(f"<p>{_esc(summary)}</p>")

    parts.append("<h3>How the backfill avoided lookahead</h3>")
    audit_cited = (
        f"{card.cited_posts - card.cited_posts_late} of {card.cited_posts} cited X posts are dated before their "
        f"scan's cutoff. The search tool returned {card.returned_posts} X posts in total, "
        f"{card.returned_posts_late} of them dated after the cutoff."
    )
    parts.append(
        "<ol class=\"plain\">"
        "<li>Each backfill scan ran with its own as-of date. X search was limited to posts from the seven days "
        "before that date and ended the day before it.</li>"
        "<li>Web search was turned off for backfill, because it has no date filter.</li>"
        "<li>The prompt gave the date and said to use only information before it, and not to fetch threads or "
        "replies, which can be dated later.</li>"
        "<li>Audit: an X post ID encodes when the post was written, so every cited post is dated straight from "
        f"its ID, independent of the model and the search tool. {_esc(audit_cited)} "
        f"{card.excluded_for_lookahead} call(s) cited a post dated after their cutoff and are excluded from scoring.</li>"
        "<li>Limit: the model's own memory cannot be date-limited, so it may recall events after an as-of date. "
        "Prices come from yfinance daily closes and are scored after the fact.</li>"
        "</ol>"
    )

    parts.append("<h3>Coverage</h3>")
    pending_line = f"{card.n_pending}"
    if card.n_pending and card.pending:
        last = max((row.score_after or "" for row in card.pending), default="")
        first = min((row.score_after or "" for row in card.pending), default="")
        if first == last:
            pending_line += f" (score about {last})"
        else:
            pending_line += f" (score between about {first} and {last})"
    parts.append(
        _list(
            [
                ("Calls logged", card.n_signals),
                ("Scored", card.n_scored),
                ("Abstained (flat call)", card.n_abstain),
                ("Pending, scored after the exit close", pending_line),
                ("Excluded for lookahead", card.excluded_for_lookahead),
            ]
        )
    )
    parts.append(
        "<p>A swing call is entered at the first close after its as-of date and exits three closes after that "
        "entry. Equal weight per call. A short call's return is the drop in price. The benchmark is SPY for every "
        "symbol. Crypto trades weekends while SPY does not, and the paper fill uses the latest SPY close on or "
        "before the asset date. Paper fills use daily closes and ignore commissions, spread, borrow, funding, and "
        "slippage. They are not a live-book P&amp;L. A hit is the sign of the paper return over the eval window, "
        "not a filled order. Neighboring swing windows overlap, and a small sample is not a performance claim.</p>"
    )
    parts.append("<h3>Equity and crypto, reported separately</h3>")
    parts.append(
        _list(
            [
                _class_line(card.equity, "Equity (AAPL, MSFT, NVDA)"),
                _class_line(card.crypto, "Crypto (BTC-USD, ETH-USD)"),
            ]
        )
    )
    parts.append(
        "<p>The current benchmark is SPY for every symbol. Until a crypto-native comparator exists, that SPY-for-crypto "
        "limit stays next to the crypto numbers. These splits are eval metrics, not a trading pair recommendation.</p>"
    )

    parts.append("<h3>Hit rate and return versus SPY</h3>")
    parts.append(
        _list(
            [
                ("Hit rate", _hit_rate(card)),
                ("Average call return", _metric(card.avg_return, _pct, card)),
                ("Average SPY return over the same windows", _metric(card.avg_benchmark, _pct, card)),
                ("Average excess return", _metric(card.avg_excess, _pct, card)),
                (
                    "95% hit-rate interval",
                    "simple interval on call rows, not an independence-adjusted trading confidence interval",
                ),
            ]
        )
    )
    parts.append(
        _table(
            [("run type", False), ("calls", True), ("scored", True), ("pending", True), ("hit rate", True), ("avg excess", True)],
            [
                _mode_row("Backfill (X search only)", meta.by_mode.get("backfill")),
                _mode_row("Daily (X search and web search)", meta.by_mode.get("daily")),
            ]
            + (
                [_mode_row("Grok Build agent (saved X posts, not in the totals above)", meta.by_mode["grok_build"])]
                if "grok_build" in meta.by_mode
                else []
            ),
        )
    )

    parts.append("<h3>Calibration</h3>")
    parts.append(
        _list(
            [
                ("Brier score", _metric(card.brier, _num, card)),
                ("Calibration gap (weighted)", _metric(card.ece, _num, card)),
            ]
        )
    )
    parts.append(
        _table(
            [("bin", False), ("calls", True), ("mean confidence", True), ("hit rate", True), ("gap", True)],
            _calibration_rows(card),
        )
    )

    parts.append("<h3>Grounding</h3>")
    link_text = (
        f"{card.links_returned} of {card.links_total}"
        if card.links_total
        else "no cited X posts yet"
    )
    if card.citations_checked:
        quote_text = (
            f"{card.citations_supported} of {card.citations_checked} "
            f"({_pct(card.citation_support_rate or 0.0)})"
        )
        number_text = f"{card.unsupported_numbers}"
    else:
        quote_text = "not checkable for these calls yet"
        number_text = "not checkable for these calls yet"
    parts.append(
        _list(
            [
                ("Cited X posts the search tool actually returned", link_text),
                (
                    "Cited X posts dated before the cutoff",
                    f"{card.cited_posts - card.cited_posts_late} of {card.cited_posts}",
                ),
                ("Excerpts found in the real post text", quote_text),
                ("Percent figures in a thesis not found in a cited post", number_text),
                ("Cited posts that could not be read (deleted or not public)", card.sources_unavailable),
            ]
        )
    )
    parts.append(
        "<p>The xAI API returns the URLs of the posts it read, not their text. When a call is scored, the text of "
        "each cited post is fetched from X's public embed endpoint, and the model's excerpt must appear in it, "
        "ignoring punctuation, spacing and emoji. A quote that skips a sentence without marking it fails. "
        "Scoring keeps fetched oEmbed text in memory. Grok Build inputs may store public post text as research input, not as a quote feed. The fixture below shows the same checks "
        "catching a missing source, a misquote and an unsupported number.</p>"
    )

    parts.append("<h3>Consistency and shadow review</h3>")
    parts.append(
        _list(
            [
                (
                    "Exact direction agreement",
                    _consistency_text(card, meta),
                ),
                ("Shadow confirm agreement", "not run on live scans: the review pass would need the same as-of limits as the scan"),
            ]
        )
    )

    parts.append("<h3>Per ticker</h3>")
    parts.append(
        "<p>Swing calls are held three closes, so calls on neighboring days overlap. Equal-weight hit rate still "
        "treats each scored call as one row. Abstains stay out of hit rate and out of the overlap count.</p>"
    )
    parts.append(_list([("Overlap and concentration", _overlap_text(card))]))
    split_rows = []
    for key, label in (
        ("backfill", "Backfill overlap"),
        ("daily", "Daily overlap"),
        ("grok_build", "Grok Build overlap"),
    ):
        mode_card = meta.by_mode.get(key)
        if mode_card is None:
            continue
        split_rows.append((label, _overlap_text(mode_card)))
    if split_rows:
        parts.append(
            "<p>Overlap stats follow the same split as the run-type rows. Backfill, daily API, and Grok Build stay separate.</p>"
        )
        parts.append(_list(split_rows))
    parts.append(
        _table(
            [("ticker", False), ("calls", True), ("scored", True), ("hits", True), ("avg return", True), ("avg excess", True)],
            _ticker_rows(card),
        )
    )

    if card.pending:
        shown = card.pending[:MAX_PENDING_ROWS]
        parts.append("<h3>Pending calls</h3>")
        parts.append(
            _table(
                [("ticker", False), ("as of", False), ("direction", False), ("status", False)],
                [
                    [
                        row.ticker,
                        row.as_of,
                        row.direction,
                        (
                            f"overdue, scored after {row.hold} closes (about {row.score_after})"
                            if row.score_after and row.score_after < datetime.now(timezone.utc).date().isoformat()
                            else f"pending, scored after {row.hold} closes (about {row.score_after})"
                        ),
                    ]
                    for row in shown
                ],
            )
        )
        if len(card.pending) > len(shown):
            parts.append(f"<p>{len(card.pending) - len(shown)} more pending calls not shown.</p>")
    parts.append("</section>")
    return "\n".join(parts)


def _fixture_section(card: Scorecard) -> str:
    parts = [
        '<section id="fixture">',
        "<h2>Fixture: invented data with seeded failures</h2>",
        '<p class="note">These are invented tickers and posts bundled with the repo. They are not market '
        "performance. The 50% citation support is seeded on purpose, so the grounding checks have a missing "
        "source, a misquote and an unsupported number to catch. The sample was logged twice so the consistency "
        "check has a rerun to compare.</p>",
        _list(
            [
                ("Signals logged", card.n_signals),
                ("Hit rate", _metric(card.hit_rate, _pct, card)),
                ("Average call return", _metric(card.avg_return, _pct, card)),
                ("Average benchmark return", _metric(card.avg_benchmark, _pct, card)),
                ("Average excess return", _metric(card.avg_excess, _pct, card)),
                ("Brier score", _metric(card.brier, _num, card)),
                ("Calibration gap (weighted)", _metric(card.ece, _num, card)),
                ("Rerun consistency", _pct(card.consistency) if card.consistency is not None else "not measured"),
                ("Citations supported", f"{card.citations_supported} / {card.citations_checked}"),
                ("Citation support rate", _metric(card.citation_support_rate, _pct, card)),
                ("Percent figures with no cited source", card.unsupported_numbers),
                ("Shadow confirm agreement", _metric(card.advisor_agreement, _pct, card)),
            ]
        ),
    ]
    bad = [item for item in card.findings if item.status != "supported"]
    if bad:
        parts.append(
            _table(
                [("signal", True), ("source", False), ("status", False), ("detail", False)],
                [[item.signal_id, item.source_id or "-", item.status, item.detail] for item in bad],
            )
        )
    parts.append("</section>")
    return "\n".join(parts)


_CSS = """
  :root { color-scheme: light dark; --border: #c8c8c8; --bg-note: rgba(127,127,127,0.12); }
  body { font-family: ui-sans-serif, system-ui, sans-serif; max-width: 54rem; margin: 0 auto; padding: 1.5rem 1rem 3rem; line-height: 1.55; }
  header { border-bottom: 1px solid var(--border); padding-bottom: 1rem; margin-bottom: 1.5rem; }
  header .crumb { font-size: 0.95rem; margin: 0 0 0.4rem; }
  a { color: inherit; }
  h1 { font-size: 1.7rem; margin: 0 0 0.6rem; }
  h2 { font-size: 1.3rem; margin: 2.2rem 0 0.5rem; }
  h3 { font-size: 1.05rem; margin: 1.6rem 0 0.4rem; }
  p { margin: 0.6rem 0; }
  .banner, .note, .stale { background: var(--bg-note); padding: 0.75rem 1rem; border-radius: 6px; }
  .stale { border: 1px solid var(--border); }
  ul.metrics { list-style: none; padding: 0; margin: 0.4rem 0 1rem; }
  ul.metrics li { display: flex; justify-content: space-between; gap: 1rem; padding: 0.25rem 0; border-bottom: 1px solid var(--border); }
  ul.metrics li strong { text-align: right; font-weight: 600; }
  ol.plain li { margin: 0.35rem 0; }
  table { border-collapse: collapse; width: 100%; margin: 0.6rem 0 1rem; font-size: 0.95rem; }
  th, td { border-bottom: 1px solid var(--border); padding: 0.4rem 0.5rem; text-align: left; vertical-align: top; }
  th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; }
  footer { margin-top: 2rem; font-size: 0.9rem; opacity: 0.85; }
"""

_STALE_SCRIPT = """
<script>
(function () {
  var live = document.getElementById("live");
  if (!live) return;
  var holidays = %HOLIDAYS%;
  var stamp = live.getAttribute("data-last-score-at") || "";
  function sessionsAfter(start, end) {
    var count = 0;
    var day = new Date(start.getTime());
    day.setUTCDate(day.getUTCDate() + 1);
    while (day <= end) {
      var iso = day.toISOString().slice(0, 10);
      var weekday = day.getUTCDay();
      if (weekday !== 0 && weekday !== 6 && holidays.indexOf(iso) === -1) count += 1;
      day.setUTCDate(day.getUTCDate() + 1);
    }
    return count;
  }
  var stale = true;
  var when = "last scan time unknown";
  if (stamp) {
    var scored = new Date(stamp);
    if (!isNaN(scored.getTime())) {
      var today = new Date();
      var end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
      var start = new Date(Date.UTC(scored.getUTCFullYear(), scored.getUTCMonth(), scored.getUTCDate()));
      stale = sessionsAfter(start, end) > 2;
      when = scored.toISOString().slice(0, 16).replace("T", " ") + " UTC";
    }
  }
  if (!stale) return;
  if (live.querySelector("p.stale")) return;
  var banner = document.createElement("p");
  banner.className = "stale";
  banner.textContent = "This published scorecard is stale. Pending rows or metrics may be out of date. Last successful score: " + when + ". A stale banner means the published page is behind the scoring cadence. Pending calls are unscored eval rows, not trade recommendations.";
  var heading = live.querySelector("h2");
  if (heading && heading.nextSibling) live.insertBefore(banner, heading.nextSibling);
  else live.appendChild(banner);
})();
</script>
"""


def render_site(live: Scorecard, fixture: Scorecard, meta: LiveMeta, today: date | None = None) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Scorecard · Grok Catalyst Lab</title>
<style>{_CSS}</style>
</head>
<body>
<header>
  <p class="crumb"><a href="{_esc(REPO_URL)}">Grok Catalyst Lab</a> on GitHub</p>
  <h1>Trade-call quality scorecard</h1>
  <p class="banner">Paper evaluation of real model calls includes historical backfills and calls collected from a public demo watchlist. Check the collection date below to see when new calls last came in. A scoring run can update prices for older calls without adding any new ones. The <a href="#fixture">fixture</a> uses invented examples to test the grounding checks.</p>
  <p class="note">{_esc(DISCLAIMER)}</p>
</header>
{_live_section(live, meta, today)}
{_fixture_section(fixture)}
<footer>
  <p>Generated by <a href="{_esc(REPO_URL)}">thinkhalo/grok-catalyst-lab</a>.</p>
</footer>
{_STALE_SCRIPT.replace("%HOLIDAYS%", json.dumps(sorted(NYSE_HOLIDAYS)))}
</body>
</html>
"""
