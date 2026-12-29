"""Render a scorecard as Markdown or a single static HTML page."""

from __future__ import annotations

import html

from grok_catalyst_lab.scoring import Scorecard

REPO_URL = "https://github.com/thinkhalo/grok-catalyst-lab"
DISCLAIMER = (
    "Not investment advice. This lab does not place orders and does not read an account. "
    "It scores research and eval calls on synthetic or public demo data. "
    "It is not a performance claim for a live book."
)


def render_markdown(card: Scorecard) -> str:
    lines = [
        "# Trade-call quality report",
        "",
        DISCLAIMER,
        "",
        "Paper-only results. Simulated fills place no orders and read no account.",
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
        "The benchmark close for each entry and exit date is the latest benchmark close on or before that date. "
        "Paper fills omit commissions, spread, borrow, funding, and slippage. Neighboring windows overlap, "
        "and a small sample is not a performance claim.",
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


def render_html(card: Scorecard, *, notice: str | None = None) -> str:
    """Render a self-contained scorecard page with a link back to the repo."""

    def esc(value: object) -> str:
        return html.escape(str(value), quote=True)

    def metric_list(items: list[tuple[str, object]]) -> str:
        rows = "".join(
            f"<li><span>{esc(label)}</span> <strong>{esc(value)}</strong></li>"
            for label, value in items
        )
        return f'<ul class="metrics">{rows}</ul>'

    def table(headers: list[tuple[str, bool]], rows: list[list[object]]) -> str:
        head_cells = []
        for name, numeric in headers:
            cls = ' class="num"' if numeric else ""
            head_cells.append(f"<th{cls}>{esc(name)}</th>")
        body_rows = []
        for row in rows:
            cells = []
            for (_name, numeric), value in zip(headers, row, strict=True):
                cls = ' class="num"' if numeric else ""
                cells.append(f"<td{cls}>{esc(value)}</td>")
            body_rows.append("<tr>" + "".join(cells) + "</tr>")
        return (
            "<table><thead><tr>"
            + "".join(head_cells)
            + "</tr></thead><tbody>"
            + "".join(body_rows)
            + "</tbody></table>"
        )

    notice_html = f'<p class="banner">{esc(notice)}</p>\n  ' if notice else ""
    cal_rows = [
        [item.name, item.count, _num(item.mean_confidence), _pct(item.hit_rate), _num(item.gap)]
        for item in card.calibration
    ]
    finding_rows = [
        [item.signal_id, item.source_id or "-", item.status, item.detail]
        for item in card.findings
        if item.status != "supported"
    ]
    ticker_rows = [
        [row.ticker, row.calls, row.scored, row.hits, _pct(row.avg_return), _pct(row.avg_excess)]
        for row in card.per_ticker
    ]
    findings_block = ""
    if finding_rows:
        findings_block = table(
            [("signal", True), ("source", False), ("status", False), ("detail", False)],
            finding_rows,
        )

    coverage = metric_list(
        [
            ("Signals logged", card.n_signals),
            ("Scored directional calls", card.n_scored),
            ("Abstains", card.n_abstain),
            ("Not scored (missing prices or a bad window)", card.n_unscored),
        ]
    )
    returns = metric_list(
        [
            ("Hit rate", _pct(card.hit_rate)),
            ("Average call return", _pct(card.avg_return)),
            ("Average benchmark return", _pct(card.avg_benchmark)),
            ("Average excess return", _pct(card.avg_excess)),
        ]
    )
    calibration = metric_list(
        [
            ("Brier score", _num(card.brier)),
            ("Calibration gap (weighted)", _num(card.ece)),
        ]
    )
    cal_table = table(
        [
            ("bin", False),
            ("calls", True),
            ("mean confidence", True),
            ("hit rate", True),
            ("gap", True),
        ],
        cal_rows,
    )
    consistency = metric_list(
        [
            ("Repeated input groups", card.repeated_groups),
            ("Agreement with the modal call", _pct(card.consistency)),
        ]
    )
    grounding = metric_list(
        [
            ("Citations supported", f"{card.citations_supported} / {card.citations_checked}"),
            ("Citation support rate", _pct(card.citation_support_rate)),
            ("Percent figures in a thesis with no cited source", card.unsupported_numbers),
        ]
    )
    advisor = metric_list(
        [
            ("Shadow comparisons", card.advisor_compared),
            ("Confirm agreement", _pct(card.advisor_agreement)),
        ]
    )
    tickers = table(
        [
            ("ticker", False),
            ("calls", True),
            ("scored", True),
            ("hits", True),
            ("avg return", True),
            ("avg excess", True),
        ],
        ticker_rows,
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trade-call quality report · Grok Catalyst Lab</title>
<style>
  :root {{ color-scheme: light dark; --border: #c8c8c8; --bg-note: rgba(127,127,127,0.12); }}
  body {{ font-family: ui-sans-serif, system-ui, sans-serif; max-width: 52rem; margin: 0 auto; padding: 1.5rem 1rem 3rem; line-height: 1.55; }}
  header {{ border-bottom: 1px solid var(--border); padding-bottom: 1rem; margin-bottom: 1.5rem; }}
  header .crumb {{ font-size: 0.95rem; margin: 0 0 0.4rem; }}
  header a {{ color: inherit; }}
  h1 {{ font-size: 1.7rem; margin: 0 0 0.6rem; }}
  h2 {{ font-size: 1.15rem; margin: 1.7rem 0 0.5rem; }}
  p {{ margin: 0.6rem 0; }}
  .banner, .note {{ background: var(--bg-note); padding: 0.75rem 1rem; border-radius: 6px; }}
  ul.metrics {{ list-style: none; padding: 0; margin: 0.4rem 0 1rem; }}
  ul.metrics li {{ display: flex; justify-content: space-between; gap: 1rem; padding: 0.25rem 0; border-bottom: 1px solid var(--border); }}
  table {{ border-collapse: collapse; width: 100%; margin: 0.6rem 0 1rem; }}
  th, td {{ border-bottom: 1px solid var(--border); padding: 0.4rem 0.5rem; text-align: left; vertical-align: top; }}
  th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  footer {{ margin-top: 2rem; font-size: 0.9rem; opacity: 0.85; }}
</style>
</head>
<body>
<header>
  <p class="crumb"><a href="{esc(REPO_URL)}">Grok Catalyst Lab</a> on GitHub</p>
  <h1>Trade-call quality report</h1>
  {notice_html}<p class="note">{esc(DISCLAIMER)}</p>
  <p class="note">Paper-only results. Simulated fills place no orders and read no account.</p>
</header>
<section>
  <h2>Coverage</h2>
  {coverage}
</section>
<section>
  <h2>Hit rate and return versus benchmark</h2>
  {returns}
  <p>Equal weight per scored call. A short call's return is the drop in price. The benchmark close for each entry and exit date is the latest benchmark close on or before that date. Paper fills omit commissions, spread, borrow, funding, and slippage. Neighboring windows overlap, and a small sample is not a performance claim.</p>
</section>
<section>
  <h2>Calibration</h2>
  {calibration}
  {cal_table}
</section>
<section>
  <h2>Consistency</h2>
  {consistency}
  <p>Consistency groups calls that share a watchlist, as-of date, search window, fixture id, and ticker. A second scan of the same fixture should reproduce each call.</p>
</section>
<section>
  <h2>Grounding</h2>
  {grounding}
  {findings_block}
</section>
<section>
  <h2>Advisor agreement</h2>
  {advisor}
  <p>This section is the optional second pass. The radar call is what the lab scores. The shadow does not replace it.</p>
</section>
<section>
  <h2>Per ticker</h2>
  {tickers}
</section>
<footer>
  <p>Generated by <a href="{esc(REPO_URL)}">thinkhalo/grok-catalyst-lab</a>.</p>
</footer>
</body>
</html>
"""


def _pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.2f}%"


def _num(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"
