"""Command line: ``radar scan``, ``lab score``, ``lab report``."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from grok_catalyst_lab.advisor import (
    ComparisonLog,
    GrokReviewer,
    ScriptedReviewer,
    ShadowComparison,
)
from grok_catalyst_lab.baseline import BaselineAdvisor
from grok_catalyst_lab.grounding import Finding, check_all, load_corpus
from grok_catalyst_lab.parsing import public_error
from grok_catalyst_lab.paper import PriceBook, evaluate_all
from grok_catalyst_lab.radar import (
    PACKAGE_FIXTURES,
    load_scripted_advice,
    load_watchlist,
    scan_fixture,
    scan_live,
)
from grok_catalyst_lab.report import render_html, render_markdown
from grok_catalyst_lab.scoring import build_scorecard
from grok_catalyst_lab.store import LabStore
from grok_catalyst_lab.xai_client import XaiClient, client_from_env

DEFAULT_DB = Path(".lab/calls.db")
DEFAULT_PRICES = PACKAGE_FIXTURES / "prices.json"
DEFAULT_CORPUS = PACKAGE_FIXTURES / "citation_corpus.json"
DEFAULT_WATCHLIST = PACKAGE_FIXTURES / "watchlist.json"
DEFAULT_RECORDING = PACKAGE_FIXTURES / "recorded_scan.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="grok-catalyst",
        description="Grok catalyst radar and trade-call quality lab.",
    )
    parser.add_argument("--env", type=Path, help="Optional env file. Existing variables win.")
    sub = parser.add_subparsers(dest="group", required=True)

    radar = sub.add_parser("radar", help="Scan a watchlist for catalysts.")
    radar_sub = radar.add_subparsers(dest="action", required=True)
    scan = radar_sub.add_parser("scan", help="Run one radar scan and log the calls.")
    scan.add_argument("--fixture", action="store_true", help="Replay the bundled recording. No API key.")
    scan.add_argument("--recording", type=Path, default=DEFAULT_RECORDING)
    scan.add_argument("--watchlist", type=Path, default=DEFAULT_WATCHLIST)
    scan.add_argument("--as-of", dest="as_of", help="YYYY-MM-DD. Defaults to today in UTC for live scans.")
    scan.add_argument("--advise", action="store_true", help="Optional Grok review plus a shadow comparison.")
    scan.add_argument("--async", dest="async_mode", action="store_true", help="Run shadows off the primary path.")
    scan.add_argument("--db", type=Path, default=DEFAULT_DB)
    scan.set_defaults(func=_scan)

    lab = sub.add_parser("lab", help="Score logged calls and write a report.")
    lab_sub = lab.add_subparsers(dest="action", required=True)
    score = lab_sub.add_parser("score", help="Paper-trade calls and run grounding checks.")
    score.add_argument("--db", type=Path, default=DEFAULT_DB)
    score.add_argument("--prices", type=Path, default=DEFAULT_PRICES)
    score.add_argument(
        "--corpus",
        type=Path,
        default=None,
        help="Citation corpus. Used for fixture and yfinance scoring. Fixture scoring uses the bundled corpus when omitted.",
    )
    score.add_argument("--source", choices=("fixture", "yfinance"), default="fixture")
    score.add_argument("--start", help="Start date for a yfinance download.")
    score.add_argument("--end", help="End date for a yfinance download.")
    score.add_argument("--benchmark", default="SPY", help="Benchmark symbol for a yfinance download.")
    score.set_defaults(func=_score)

    report = lab_sub.add_parser("report", help="Write the latest scorecard.")
    report.add_argument("--db", type=Path, default=DEFAULT_DB)
    report.add_argument("--out", type=Path, default=Path("examples/sample_report.md"))
    report.add_argument("--html", action="store_true", help="Write a static HTML page instead of Markdown.")
    report.set_defaults(func=_report)

    args = parser.parse_args(argv)
    _load_env(args.env or Path.cwd() / ".env")
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"error: {public_error(exc)}", file=sys.stderr)
        return 1


def _scan(args: argparse.Namespace) -> int:
    if args.fixture:
        scan = scan_fixture(args.recording)
    else:
        watchlist = load_watchlist(args.watchlist)
        client = client_from_env()
        lookback = int(os.environ.get("XAI_LOOKBACK_DAYS", "7") or "7")
        scan = scan_live(client, watchlist, as_of=args.as_of, lookback_days=lookback)
    store = LabStore(args.db)
    try:
        ids = store.add_scan(scan)
        print(f"logged {len(ids)} call(s) to {args.db} [{scan.mode}, {scan.model}, as of {scan.as_of}]")
        for signal_id, idea in zip(ids, scan.ideas, strict=True):
            categories = ", ".join(item.category for item in idea.catalysts) or "none"
            print(
                f"  #{signal_id} {idea.ticker} {idea.direction} "
                f"conf={idea.confidence:.2f} sentiment={idea.sentiment:+.2f} "
                f"horizon={idea.horizon} catalysts={categories}"
            )
        if args.advise:
            _advise(args, store, scan, ids)
    finally:
        store.close()
    return 0


def _advise(args: argparse.Namespace, store: LabStore, scan, ids: list[int]) -> None:
    log = ComparisonLog()
    mode = "async" if args.async_mode else "blocking"
    if args.fixture:
        primary = ScriptedReviewer(load_scripted_advice(args.recording))
        shadows = [BaselineAdvisor()]
    else:
        client = client_from_env()
        primary = GrokReviewer(client)
        shadow_model = os.environ.get("XAI_SHADOW_MODEL", "").strip()
        if shadow_model:
            shadows = [GrokReviewer(XaiClient(os.environ.get("XAI_API_KEY", ""), model=shadow_model))]
        else:
            shadows = [BaselineAdvisor()]
    comparison = ShadowComparison(primary, shadows, mode=mode, log=log)
    for idea in scan.ideas:
        comparison.review(idea)
    if mode == "async":
        comparison.wait(timeout=float(os.environ.get("XAI_SHADOW_TIMEOUT", "90")))
        log.wait_until(len(scan.ideas), timeout=1)
    by_ticker: dict[str, list[dict]] = {}
    for record in log.records:
        by_ticker.setdefault(record["ticker"], []).append(record)
    for signal_id, idea in zip(ids, scan.ideas, strict=True):
        queue = by_ticker.get(idea.ticker) or []
        if not queue:
            continue
        record = queue.pop(0)
        store.add_comparison(signal_id, record)
        agreed = record["agreement"][0]["agree_confirm"] if record["agreement"] else None
        print(f"  advise #{signal_id} {idea.ticker} shadow_agree={agreed} dispatch={record['shadow_dispatch']}")


def _score(args: argparse.Namespace) -> int:
    store = LabStore(args.db)
    try:
        signals = store.signals()
        if not signals:
            raise RuntimeError("no calls logged yet. Run: python -m grok_catalyst_lab radar scan --fixture")
        if args.source == "yfinance":
            if not args.start or not args.end:
                raise RuntimeError("yfinance scoring needs --start and --end")
            book = PriceBook.from_yfinance(
                [signal.ticker for signal in signals],
                args.start,
                args.end,
                benchmark=args.benchmark,
            )
        else:
            book = PriceBook.from_json(args.prices)
        corpus = resolve_corpus(args.source, args.corpus)
        outcomes = evaluate_all(signals, book)
        findings = check_all(signals, corpus)
        store.replace_outcomes(outcomes)
        store.replace_findings([item.as_dict() for item in findings])
        card = build_scorecard(signals, store.outcomes(), findings, store.comparisons())
    finally:
        store.close()
    print(
        "scored "
        f"{card.n_scored} directional call(s); hit rate {_fmt_pct(card.hit_rate)}; "
        f"excess {_fmt_pct(card.avg_excess)}; grounding {_fmt_pct(card.citation_support_rate)}"
    )
    return 0


def _report(args: argparse.Namespace) -> int:
    store = LabStore(args.db)
    try:
        signals = store.signals()
        outcomes = store.outcomes()
        if not outcomes:
            raise RuntimeError("no scores stored yet. Run: python -m grok_catalyst_lab lab score")
        findings = [
            Finding(
                signal_id=int(row["signal_id"]),
                source_id=row["source_id"],
                status=row["status"],
                detail=row["detail"],
            )
            for row in store.findings()
        ]
        card = build_scorecard(signals, outcomes, findings, store.comparisons())
    finally:
        store.close()
    text = render_html(card) if args.html else render_markdown(card)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


def resolve_corpus(source: str, corpus_path: Path | None) -> dict | None:
    """Load a corpus the caller named, for either price source.

    Fixture scoring falls back to the bundled corpus. A yfinance run with no
    corpus path leaves quote checks unverified instead of using that fixture.
    """
    if corpus_path is not None:
        return load_corpus(corpus_path)
    if source == "fixture":
        return load_corpus(DEFAULT_CORPUS)
    return None


def _load_env(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.2f}%"


if __name__ == "__main__":
    raise SystemExit(main())
