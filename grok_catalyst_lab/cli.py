"""Command line: ``radar scan``, ``lab score``, ``lab report``."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from grok_catalyst_lab.advisor import (
    ComparisonLog,
    GrokReviewer,
    ScriptedReviewer,
    ShadowComparison,
)
from grok_catalyst_lab import inputs_builder
from grok_catalyst_lab.baseline import BaselineAdvisor
from grok_catalyst_lab.build_mode import MODE, load_inputs, render_prompt, scan_from_calls, validate
from grok_catalyst_lab.eval_grounding import grade, load_answers, load_posts, render_text
from grok_catalyst_lab.grounding import Finding, check_all, load_corpus
from grok_catalyst_lab.lookahead import audit_signal, post_id
from grok_catalyst_lab.takedowns import apply_takedowns_to_store, load_takedown_ids
from grok_catalyst_lab.models import IdeaBatch, Outcome
from grok_catalyst_lab.schema import schema_for
from grok_catalyst_lab.parsing import public_error
from grok_catalyst_lab.paper import PriceBook, evaluate_all, required_price_window
from grok_catalyst_lab.posts import FetchError, PostFetcher, check_live_signal
from grok_catalyst_lab.radar import (
    PACKAGE_FIXTURES,
    load_scripted_advice,
    load_watchlist,
    scan_fixture,
    scan_live,
    weekdays,
)
from grok_catalyst_lab.report import render_html, render_markdown
from grok_catalyst_lab.site import LiveMeta, render_site
from dataclasses import asdict, replace

from grok_catalyst_lab.scoring import build_scorecard, direction_consistency, select_performance_signals
from grok_catalyst_lab.store import LabStore
from grok_catalyst_lab.xai_client import XaiClient, client_from_env

DEFAULT_DB = Path(".lab/calls.db")
DEFAULT_PRICES = PACKAGE_FIXTURES / "prices.json"
DEFAULT_CORPUS = PACKAGE_FIXTURES / "citation_corpus.json"
DEFAULT_CONFIG = Path("radar.config.json")
DEFAULT_WATCHLIST = DEFAULT_CONFIG if DEFAULT_CONFIG.exists() else PACKAGE_FIXTURES / "watchlist.json"
DEFAULT_BUILD_DB = Path("data/build.db")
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

    build = radar_sub.add_parser(
        "build",
        help="Log calls a Grok Build agent wrote from a saved inputs file (mode grok_build).",
    )
    build.add_argument("--inputs", type=Path, required=True, help="Inputs file, e.g. data/build_inputs/2026-11-27.json.")
    build.add_argument("--calls", type=Path, default=None, help="Calls file. Default data/build_calls/<as_of>.json.")
    build.add_argument("--db", type=Path, default=DEFAULT_BUILD_DB)
    build.add_argument("--agent-model", default="grok-build", help="Label stored as the model for these calls.")
    build.add_argument("--dry-run", action="store_true", help="Check the calls file and log nothing.")
    build.add_argument(
        "--allow-ungrounded",
        action="store_true",
        help="Log the calls even if an excerpt or a percent figure is not in the cited post. Scoring still reports it.",
    )
    build.add_argument(
        "--skip-if-logged",
        action="store_true",
        help="Exit 0 without changes when this day is already in the db. For CI.",
    )
    build.add_argument("--print-prompt", action="store_true", help="Print the prompt for the agent and exit.")
    build.add_argument("--print-schema", action="store_true", help="Print the calls JSON schema and exit.")
    build.set_defaults(func=_build)

    inputs = radar_sub.add_parser(
        "inputs",
        help="Plan the X searches for a day, or turn saved search responses into a Grok Build inputs file.",
    )
    inputs.add_argument("--as-of", required=True, help="As-of date, YYYY-MM-DD. Posts must be before 00:00 US Eastern that day.")
    inputs.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    inputs.add_argument("--plan", action="store_true", help="Print the exact X search calls to make, as JSON.")
    inputs.add_argument("--raw", type=Path, help="Folder of saved responses named <SYMBOL>__<page>.json.")
    inputs.add_argument("--out", type=Path, default=None, help="Default data/build_inputs/<as_of>.json.")
    inputs.set_defaults(func=_inputs)

    backfill = radar_sub.add_parser(
        "backfill",
        help="Run one live scan per weekday for past dates, limited to information before each date.",
    )
    backfill.add_argument("--from", dest="start", required=True, help="First as-of date, YYYY-MM-DD.")
    backfill.add_argument("--to", dest="end", required=True, help="Last as-of date, YYYY-MM-DD.")
    backfill.add_argument("--watchlist", type=Path, default=DEFAULT_WATCHLIST)
    backfill.add_argument("--lookback-days", type=int, default=7)
    backfill.add_argument("--max-scans", type=int, default=0, help="Stop after this many new scans. 0 means no cap.")
    backfill.add_argument(
        "--rerun",
        action="store_true",
        help="Repeat scans of dates that already have one, to measure rerun consistency. Dates are spread evenly.",
    )
    backfill.add_argument("--db", type=Path, default=DEFAULT_DB)
    backfill.set_defaults(func=_backfill)

    lab = sub.add_parser("lab", help="Score logged calls and write a report.")
    lab_sub = lab.add_subparsers(dest="action", required=True)

    evaluate = sub.add_parser("eval", help="Open evals that grade any model's output.")
    eval_sub = evaluate.add_subparsers(dest="action", required=True)
    grounding_eval = eval_sub.add_parser(
        "grounding",
        help="Grade X-grounded answers: are the quoted excerpts in the cited posts, and are percent figures supported?",
    )
    grounding_eval.add_argument("--input", type=Path, required=True, help="Answers JSON, see docs/GROUNDING_EVAL.md.")
    grounding_eval.add_argument("--posts", type=Path, default=None, help="Local post texts. Default: fetch from X oEmbed.")
    grounding_eval.add_argument("--json", dest="as_json", action="store_true", help="Print the full result as JSON.")
    grounding_eval.add_argument("--details", action="store_true", help="List every mismatch and unsupported figure.")
    grounding_eval.add_argument("--fail-under", type=float, default=None, help="Exit 1 if the excerpt match rate is below this (0 to 1).")
    grounding_eval.set_defaults(func=_eval_grounding)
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
    score.add_argument(
        "--verify-posts",
        action="store_true",
        help="Fetch the text of cited X posts (public oEmbed) and quote-check live calls. Post text is not stored.",
    )
    score.set_defaults(func=_score)

    report = lab_sub.add_parser("report", help="Write the latest scorecard.")
    report.add_argument("--db", type=Path, default=DEFAULT_DB)
    report.add_argument("--out", type=Path, default=Path("examples/sample_report.md"))
    report.add_argument("--html", action="store_true", help="Write a static HTML page instead of Markdown.")
    report.add_argument(
        "--fixture-db",
        type=Path,
        default=None,
        help="With --html: build the site page, live calls from --db and the fixture section from this scored db.",
    )
    report.add_argument(
        "--build-db",
        type=Path,
        default=None,
        help="With --fixture-db: a scored db of Grok Build calls, shown as its own row and never mixed into the live totals.",
    )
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
        store.add_scan_log(scan, len(ids))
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


RETRY_WAITS = (20, 60, 120)


def out_of_credits(exc: Exception) -> bool:
    """True for the 403 xAI sends when the team has no credits or hit its spending limit."""
    text = str(exc).lower()
    return "credits" in text or "spending limit" in text


def _spread(items: list[str], count: int) -> list[str]:
    if count <= 0 or len(items) <= count:
        return items
    step = (len(items) - 1) / (count - 1) if count > 1 else 0
    return [items[round(index * step)] for index in range(count)]


def _eval_grounding(args: argparse.Namespace) -> int:
    doc = load_answers(args.input)
    if args.posts is not None:
        texts = load_posts(args.posts)
        fetch = texts.get
    else:
        fetch = PostFetcher().text
    report = grade(doc, fetch)
    if args.as_json:
        print(json.dumps({"summary": report.summary(), "results": [asdict(item) for item in report.results]}, indent=2))
    else:
        print(render_text(report, details=args.details))
    if args.fail_under is not None and (report.excerpt_match_rate or 0.0) < args.fail_under:
        return 1
    return 0


def _inputs(args: argparse.Namespace) -> int:
    config = inputs_builder.load_config(args.config)
    if args.plan:
        print(json.dumps(inputs_builder.plan(config, args.as_of), indent=2))
        return 0
    if args.raw is None:
        raise RuntimeError("pass --plan, or --raw with the saved search responses")
    doc = inputs_builder.build(config, args.as_of, args.raw)
    out = args.out or Path("data/build_inputs") / f"{args.as_of}.json"
    if out.exists():
        raise RuntimeError(f"{out} already exists; inputs for a day are written once")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"wrote {out}: {doc['post_count']} posts from {doc['search_calls']} search responses, all before {doc['cutoff_utc']}")
    return 0


def _build(args: argparse.Namespace) -> int:
    inputs = load_inputs(args.inputs)
    as_of = str(inputs["as_of"])
    calls_path = args.calls or Path("data/build_calls") / f"{as_of}.json"
    if args.print_schema:
        print(json.dumps(schema_for(IdeaBatch), indent=2))
        return 0
    if args.print_prompt:
        print(render_prompt(inputs, str(args.inputs), str(calls_path)))
        return 0
    if not calls_path.exists():
        raise RuntimeError(f"no calls file at {calls_path}. The Grok Build agent writes it, see docs/GROK_BUILD_MODE.md")
    if args.skip_if_logged and not args.dry_run:
        store = LabStore(args.db)
        try:
            if store.has_scan(MODE, as_of):
                print(f"{MODE} calls for {as_of} are already logged, skipped")
                return 0
        finally:
            store.close()
    scan = scan_from_calls(inputs, calls_path.read_text(encoding="utf-8"), args.agent_model)
    errors, problems = validate(inputs, scan)
    for line in errors:
        print(f"error: {line}")
    for line in problems:
        print(f"grounding: {line}")
    if errors:
        return 1
    if problems and not args.allow_ungrounded:
        print("not logged: fix the calls above, or pass --allow-ungrounded to log them anyway")
        return 1
    if args.dry_run:
        print(f"ok: {len(scan.ideas)} call(s) for {as_of} pass the checks (dry run, nothing logged)")
        return 0
    store = LabStore(args.db)
    try:
        if store.has_scan(MODE, as_of):
            if args.skip_if_logged:
                print(f"{MODE} calls for {as_of} are already logged, skipped")
                return 0
            raise RuntimeError(f"{MODE} calls for {as_of} are already in {args.db}")
        ids = store.add_scan(scan)
        store.add_scan_log(scan, len(ids))
    finally:
        store.close()
    summary = " ".join(f"{idea.ticker}:{idea.direction}" for idea in scan.ideas)
    print(f"logged {len(ids)} call(s) to {args.db} [{MODE}, {scan.model}, as of {as_of}] {summary}")
    return 0


def _backfill(args: argparse.Namespace) -> int:
    dates = weekdays(args.start, args.end)
    if not dates:
        raise RuntimeError("no weekdays in that range")
    watchlist = load_watchlist(args.watchlist)
    client = client_from_env()
    store = LabStore(args.db)
    mode = "rerun" if args.rerun else "backfill"
    planned: list[str] = []
    if args.rerun:
        base, existing = store.scan_dates("backfill"), store.scan_dates("rerun")
        todo = _spread([day for day in dates if day in base and day not in existing], args.max_scans)
        skipped = sum(1 for day in dates if day not in todo)
        previous = store.rerun_sample()
        planned_set = set(existing) | set(todo)
        if previous:
            planned_set |= set(previous["planned_dates"])
        planned = sorted(planned_set)
        if planned:
            store.save_rerun_sample(planned, "running")
    else:
        done_dates = store.scan_dates("backfill")
        todo = [day for day in dates if day not in done_dates]
        skipped = len(dates) - len(todo)
        if args.max_scans:
            todo = todo[: args.max_scans]
    done = failed = 0
    spent = 0
    out_of_money = False
    try:
        for as_of in todo:
            scan = None
            for attempt in range(len(RETRY_WAITS) + 1):
                try:
                    scan = scan_live(
                        client,
                        watchlist,
                        as_of=as_of,
                        lookback_days=args.lookback_days,
                        strict_asof=True,
                        rerun=args.rerun,
                    )
                    break
                except Exception as exc:
                    print(f"backfill {as_of}: attempt {attempt + 1} failed: {public_error(exc)}")
                    if out_of_credits(exc):
                        out_of_money = True
                        break
                    if attempt < len(RETRY_WAITS):
                        time.sleep(RETRY_WAITS[attempt])
            if out_of_money:
                failed += 1
                print("backfill: the xAI team is out of credits or at its spending limit. Stopping. Rerun after topping up.")
                break
            if scan is None:
                failed += 1
                continue
            ids = store.add_scan(scan)
            store.add_scan_log(scan, len(ids))
            done += 1
            cost = int(scan.usage.get("cost_in_usd_ticks") or 0)
            spent += cost
            summary = " ".join(f"{idea.ticker}:{idea.direction}" for idea in scan.ideas)
            print(
                f"{mode} {as_of}: logged {len(ids)} call(s) [{summary}] "
                f"window {scan.search_from}..{scan.search_to} cost ${cost / 1e10:.3f}"
            )
        if args.rerun and planned:
            finished = store.scan_dates("rerun")
            status = "complete" if failed == 0 and set(planned) <= finished else "incomplete"
            store.save_rerun_sample(planned, status)
    finally:
        if args.rerun and planned:
            sample = store.rerun_sample()
            if sample and sample["status"] == "running":
                store.save_rerun_sample(planned, "incomplete")
        store.close()
    print(f"{mode} done: {done} scanned, {skipped} skipped, {failed} failed, spend ${spent / 1e10:.2f}")
    return 1 if failed else 0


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
            derived_start, derived_end = required_price_window(signals)
            start = args.start or derived_start
            end = args.end or derived_end
            book = PriceBook.from_yfinance(
                [signal.ticker for signal in signals],
                start,
                end,
                benchmark=args.benchmark,
            )
        else:
            book = PriceBook.from_json(args.prices)
        corpus = resolve_corpus(args.source, args.corpus)
        previous = store.outcomes()
        outcomes = preserve_finalized_fills(evaluate_all(signals, book), previous)
        outcomes = apply_lookahead_exclusions(signals, outcomes, previous)
        truncated = [item for item in outcomes if item.status == "missing_early_history"]
        if truncated:
            ids = ", ".join(str(item.signal_id) for item in truncated)
            raise RuntimeError(
                "price history starts too late for signal(s) "
                f"{ids}; stored outcomes were left unchanged"
            )
        findings = _grounding_findings(store, signals, corpus, args.verify_posts)
        store.replace_outcomes(outcomes)
        store.replace_findings([item.as_dict() for item in findings])
        apply_takedowns_to_store(store, load_takedown_ids())
        card = _card_for(store, None)
    finally:
        store.close()
    print(
        "scored "
        f"{card.n_scored} directional call(s); pending {card.n_pending}; "
        f"excluded for lookahead {card.n_excluded}; hit rate {_fmt_pct(card.hit_rate)}; "
        f"excess {_fmt_pct(card.avg_excess)}; grounding {_fmt_pct(card.citation_support_rate)}"
    )
    return 0


def _findings_for(store: LabStore) -> list[Finding]:
    return [
        Finding(
            signal_id=int(row["signal_id"]),
            source_id=row["source_id"],
            status=row["status"],
            detail=row["detail"],
        )
        for row in store.findings()
    ]


def _live_card(store: LabStore):
    card = _card_for(store, {"live", "backfill"})
    reruns = [item for item in store.signals() if item.mode in {"backfill", "rerun"}]
    rate, groups = direction_consistency(reruns)
    sample = store.rerun_sample()
    rerun_dates = store.scan_dates("rerun")
    planned = set(sample["planned_dates"]) if sample else set()
    complete = bool(
        sample
        and sample["status"] == "complete"
        and planned
        and planned <= rerun_dates
    )
    if complete:
        return replace(card, consistency=rate, repeated_groups=groups)
    # A partial or unlabeled rerun mix is not a published consistency rate.
    return replace(card, consistency=None, repeated_groups=0)


def _card_for(store: LabStore, modes: set[str] | None):
    stored = store.signals()
    signals = select_performance_signals(stored) if modes is None else [item for item in stored if item.mode in modes]
    keep = {item.id for item in signals}
    findings = [item for item in _findings_for(store) if item.signal_id in keep]
    comparisons = [item for item in store.comparisons() if item.get("signal_id") in keep]
    outcomes = [row for row in store.outcomes() if int(row["signal_id"]) in keep]
    return build_scorecard(signals, outcomes, findings, comparisons)


def _report(args: argparse.Namespace) -> int:
    store = LabStore(args.db)
    try:
        if not store.outcomes():
            raise RuntimeError("no scores stored yet. Run: python -m grok_catalyst_lab lab score")
        if args.fixture_db is not None:
            if not args.html:
                raise RuntimeError("--fixture-db is only for the HTML site page (add --html)")
            live = _live_card(store)
            meta = _live_meta(store)
            if args.build_db is not None and args.build_db.exists():
                build_store = LabStore(args.build_db)
                try:
                    if build_store.signals():
                        build_card = _card_for(build_store, {MODE})
                        meta.by_mode["grok_build"] = build_card
                        meta.build_scans = len(build_store.scans())
                        meta.build_calls = build_card.n_signals
                        meta.build_collection_at = max((row["created_at"] for row in build_store.scans()), default=None)
                        if meta.build_collection_at is None:
                            meta.build_collection_at = max((item.created_at for item in build_store.signals()), default=None)
                        meta.build_score_at = max((row["scored_at"] for row in build_store.outcomes()), default=None)
                finally:
                    build_store.close()
            fixture_store = LabStore(args.fixture_db)
            try:
                if not fixture_store.outcomes():
                    raise RuntimeError("the fixture db is not scored yet")
                fixture = _card_for(fixture_store, None)
            finally:
                fixture_store.close()
            text = render_site(live, fixture, meta)
        else:
            card = _card_for(store, None)
            text = render_html(card) if args.html else render_markdown(card)
    finally:
        store.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


def _mode_score_at(store: LabStore, modes: set[str]) -> str | None:
    ids = {item.id for item in store.signals() if item.mode in modes}
    stamps = [row["scored_at"] for row in store.outcomes() if int(row["signal_id"]) in ids]
    return max(stamps) if stamps else None


def _live_meta(store: LabStore) -> LiveMeta:
    scans = [row for row in store.scans() if row["mode"] in ("live", "backfill", "rerun")]
    backfill = [row for row in scans if row["mode"] == "backfill"]
    daily = [row for row in scans if row["mode"] == "live"]
    signals = store.signals()
    daily_signals = [item for item in signals if item.mode == "live"]
    backfill_signals = [item for item in signals if item.mode == "backfill"]
    models = sorted({row["model"] for row in scans} | {item.model for item in daily_signals + backfill_signals})
    sample = store.rerun_sample()
    rerun_dates = store.scan_dates("rerun")
    planned_dates = list(sample["planned_dates"]) if sample else []
    daily_card = _card_for(store, {"live"})
    backfill_card = _card_for(store, {"backfill"})
    daily_collection = max((row["created_at"] for row in daily), default=None)
    backfill_collection = max((row["created_at"] for row in backfill), default=None)
    daily_score = _mode_score_at(store, {"live"})
    backfill_score = _mode_score_at(store, {"backfill"})
    api_scores = [item for item in (daily_score, backfill_score) if item]
    return LiveMeta(
        backfill_scans=len(backfill),
        daily_scans=len(daily),
        rerun_scans=sum(1 for row in scans if row["mode"] == "rerun"),
        rerun_sample_status=sample["status"] if sample else None,
        rerun_planned=len(planned_dates),
        rerun_completed=len(set(planned_dates) & rerun_dates) if planned_dates else len(rerun_dates),
        consistency_path=sample["path"] if sample else None,
        backfill_first=min((row["as_of"] for row in backfill), default=min((item.as_of for item in backfill_signals), default=None)),
        backfill_last=max((row["as_of"] for row in backfill), default=max((item.as_of for item in backfill_signals), default=None)),
        daily_first=min((row["as_of"] for row in daily), default=min((item.as_of for item in daily_signals), default=None)),
        daily_last=max((row["as_of"] for row in daily), default=max((item.as_of for item in daily_signals), default=None)),
        cost_usd=sum(int(row["cost_ticks"]) for row in scans) / 1e10,
        posts_fetched=sum(int(row["x_posts_fetched"]) for row in scans),
        models=models,
        by_mode={
            "backfill": backfill_card,
            "daily": daily_card,
        },
        last_collection_at=daily_collection,
        last_score_at=max(api_scores) if api_scores else None,
        daily_collection_at=daily_collection,
        daily_score_at=daily_score,
        backfill_collection_at=backfill_collection,
        backfill_score_at=backfill_score,
        daily_calls=daily_card.n_signals,
        backfill_calls=backfill_card.n_signals,
    )


_UNVERIFIED = {"unverified_no_corpus", "unverified_number"}


def _grounding_findings(store: LabStore, signals, corpus, verify_posts: bool) -> list[Finding]:
    """Fixture calls use the bundled corpus. With --verify-posts, live calls use real post text.

    A live call that was already verified keeps its stored result, so each post is
    fetched once. A call whose stored rows are still unverified is checked again.
    """
    if not verify_posts:
        return check_all(signals, corpus)
    stored: dict[int, list[Finding]] = {}
    for row in _findings_for(store):
        stored.setdefault(row.signal_id, []).append(row)
    fetcher = PostFetcher()
    dropped = load_takedown_ids()

    def fetch(identifier: int) -> str | None:
        if identifier in dropped:
            return None
        return fetcher.text(identifier)

    findings: list[Finding] = []
    for signal in signals:
        if signal.mode == "fixture":
            findings.extend(check_all([signal], corpus))
            continue
        rows = stored.get(signal.id)
        cited_dropped = any(
            citation.locator == "[dropped]"
            or ((identifier := post_id(citation.locator)) is not None and identifier in dropped)
            for citation in signal.citations
        )
        if rows and not cited_dropped and not any(row.status in _UNVERIFIED for row in rows):
            findings.extend(rows)
            continue
        try:
            findings.extend(check_live_signal(signal, fetch))
        except FetchError as exc:
            raise FetchError(
                f"quote-check failed for signal {signal.id} {signal.ticker} {signal.as_of}: {exc}"
            ) from exc
    return findings


def preserve_finalized_fills(outcomes: list[Outcome], previous=None) -> list[Outcome]:
    """Keep a scored paper fill when a later refresh would move its window."""
    prior = {int(row["signal_id"]): row for row in (previous or []) if row["status"] == "scored"}
    kept: list[Outcome] = []
    for outcome in outcomes:
        row = prior.get(outcome.signal_id)
        if row is None:
            kept.append(outcome)
            continue
        kept.append(
            Outcome(
                signal_id=outcome.signal_id,
                status="scored",
                entry_date=row.get("entry_date"),
                exit_date=row.get("exit_date"),
                entry_price=row.get("entry_price"),
                exit_price=row.get("exit_price"),
                asset_return=row.get("asset_return"),
                benchmark_return=row.get("benchmark_return"),
                excess_return=row.get("excess_return"),
                hit=row.get("hit"),
                score_after=row.get("score_after"),
                price_source=row.get("price_source"),
                benchmark=row.get("benchmark"),
                window_start=row.get("window_start"),
                window_end=row.get("window_end"),
                scoring_version=row.get("scoring_version"),
            )
        )
    return kept


def apply_lookahead_exclusions(signals, outcomes: list[Outcome], previous=None) -> list[Outcome]:
    """A call that cites an X post dated after its as-of cutoff is not scored.

    A takedown may later replace that locator with [dropped]. The earlier
    exclusion stays, so a redacted lookahead call cannot re-enter the hit rate.
    """
    by_id = {signal.id: signal for signal in signals}
    kept_excluded = {
        int(row["signal_id"])
        for row in (previous or [])
        if row["status"] == "excluded_lookahead"
    }
    result: list[Outcome] = []
    for outcome in outcomes:
        signal = by_id.get(outcome.signal_id)
        late = signal is not None and audit_signal(signal).cited_late > 0
        if outcome.status != "abstain" and (late or outcome.signal_id in kept_excluded):
            result.append(Outcome(signal_id=outcome.signal_id, status="excluded_lookahead"))
        else:
            result.append(outcome)
    return result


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
