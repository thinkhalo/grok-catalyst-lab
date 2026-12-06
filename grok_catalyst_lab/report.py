"""Render a scorecard as Markdown or a single static HTML page."""

from __future__ import annotations

import html

from grok_catalyst_lab.scoring import Scorecard

DISCLAIMER = (
    "Synthetic or public demo data only. This report scores research calls. "
    "It does not place orders and it is not a performance claim for a live book."
)


def render_markdown(card: Scorecard) -> str:
    lines = [
        "# Trade-call quality report",
        "",
        DISCLAIMER,
        "",
        "## Coverage",
        "",
        f"- Signals logged: {card.n_signals}",
        f"- Scored directional calls: {card.n_scored}",
        f"- Abstains: {card.n_abstain}",
        f"- Not scored (missing prices or a bad window): {card.n_unscored}",
        "",
        "## Hit rate and return versus benchmark",
        "",
        f"- Hit rate: {_pct(card.hit_rate)}",
        f"- Average call return: {_pct(card.avg_return)}",
        f"- Average benchmark return: {_pct(card.avg_benchmark)}",
        f"- Average excess return: {_pct(card.avg_excess)}",
        "",
        "Equal weight per scored call. A short call's return is the drop in price. "
        "The benchmark close for each entry and exit date is the latest benchmark close on or before that date.",
        "",
        "## Calibration",
        "",
        f"- Brier score: {_num(card.brier)}",
        f"- Calibration gap (weighted): {_num(card.ece)}",
        "",
        "| bin | calls | mean confidence | hit rate | gap |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for item in card.calibration:
        lines.append(
            f"| {item.name} | {item.count} | {_num(item.mean_confidence)} | {_pct(item.hit_rate)} | {_num(item.gap)} |"
        )
    lines.extend(
        [
            "",
            "## Consistency",
            "",
            f"- Repeated input groups: {card.repeated_groups}",
            f"- Agreement with the modal call: {_pct(card.consistency)}",
            "",
            "Consistency groups calls that share a watchlist, as-of date, search window, fixture id, and ticker. "
            "A second scan of the same fixture should reproduce each call.",
            "",
            "## Grounding",
            "",
            f"- Citations supported: {card.citations_supported} / {card.citations_checked}",
            f"- Citation support rate: {_pct(card.citation_support_rate)}",
            f"- Percent figures in a thesis with no cited source: {card.unsupported_numbers}",
            "",
        ]
    )
    bad = [item for item in card.findings if item.status != "supported"]
    if bad:
        lines.append("| signal | source | status | detail |")
        lines.append("| ---: | --- | --- | --- |")
        for item in bad:
            detail = item.detail.replace("|", "/")
            lines.append(f"| {item.signal_id} | {item.source_id or '-'} | {item.status} | {detail} |")
        lines.append("")
    lines.extend(
        [
            "## Advisor agreement",
            "",
            f"- Shadow comparisons: {card.advisor_compared}",
            f"- Confirm agreement: {_pct(card.advisor_agreement)}",
            "",
            "This section is the optional second pass. The radar call is what the lab scores. "
            "The shadow does not replace it.",
            "",
            "## Per ticker",
            "",
            "| ticker | calls | scored | hits | avg return | avg excess |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in card.per_ticker:
        lines.append(
            f"| {row.ticker} | {row.calls} | {row.scored} | {row.hits} | {_pct(row.avg_return)} | {_pct(row.avg_excess)} |"
        )
    lines.append("")
    return "\n".join(lines)


def render_html(card: Scorecard) -> str:
    body = html.escape(render_markdown(card))
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head><meta charset="utf-8">\n'
        "<title>Trade-call quality report</title>\n"
        "<style>body{font-family:ui-sans-serif,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;}"
        "pre{white-space:pre-wrap;line-height:1.45;}</style>\n"
        "</head>\n<body>\n"
        f"<pre>{body}</pre>\n"
        "</body>\n</html>\n"
    )


def _pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.2f}%"


def _num(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"
