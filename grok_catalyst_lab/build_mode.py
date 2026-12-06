"""Grok Build mode.

A Grok Build agent writes the calls for a past day from a saved inputs file instead
of the radar calling the xAI API. The inputs file holds the X posts that were
visible before the as-of cutoff, gathered once with a read-only X search. The agent
writes a calls file in the same JSON schema the radar returns, and ``radar build``
checks it and logs it with the mode ``grok_build``. The scoring and the grounding
checks then run on it unchanged. The mode stays apart from backfill, daily and
rerun in every metric.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from grok_catalyst_lab.grounding import Finding
from grok_catalyst_lab.identity import input_fingerprint
from grok_catalyst_lab.lookahead import cutoff_for, post_id, post_time
from grok_catalyst_lab.models import ScanResult, TradeIdea
from grok_catalyst_lab.parsing import ParseError, parse_ideas, parse_json_object
from grok_catalyst_lab.posts import check_live_signal, excerpt_in_text
from grok_catalyst_lab.store import StoredSignal

MODE = "grok_build"
PROMPT_TEMPLATE = Path(__file__).resolve().parent.parent / "prompts" / "grok_build_calls.md"


class BuildInputError(ValueError):
    """The inputs file is not usable, so no call can be written from it."""


def load_inputs(path: Path) -> dict[str, Any]:
    """Read an inputs file and re-check that every post is dated before the cutoff."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BuildInputError(f"cannot read inputs file {path}: {exc}") from exc
    for key in ("as_of", "watchlist", "posts"):
        if key not in doc:
            raise BuildInputError(f"inputs file is missing '{key}'")
    cutoff = cutoff_for(MODE, doc["as_of"])
    late = []
    for post in doc["posts"]:
        created = datetime.fromisoformat(str(post["created_at"]).replace("Z", "+00:00"))
        if created >= cutoff or post_time(int(post["id"])) >= cutoff:
            late.append(str(post["id"]))
    if late:
        raise BuildInputError(f"{len(late)} post(s) are dated at or after the cutoff {cutoff.isoformat()}: {late[:5]}")
    return doc


def search_window(as_of: str, lookback_days: int = 7) -> tuple[str, str]:
    """The same dates the xAI backfill uses: seven days before as-of, ending the day before it."""
    day = date.fromisoformat(as_of)
    return (day - timedelta(days=lookback_days)).isoformat(), (day - timedelta(days=1)).isoformat()


def post_texts(inputs: dict[str, Any]) -> dict[int, str]:
    return {int(post["id"]): str(post["text"]) for post in inputs["posts"]}


def _stored(idea: TradeIdea, scan: ScanResult) -> StoredSignal:
    return StoredSignal(
        id=0,
        created_at="",
        ticker=idea.ticker,
        direction=idea.direction,
        thesis=idea.thesis,
        sentiment=idea.sentiment,
        confidence=idea.confidence,
        horizon=idea.horizon,
        as_of=scan.as_of,
        mode=scan.mode,
        model=scan.model,
        input_hash=scan.input_hash,
        decision_hash="",
        catalysts=idea.catalysts,
        citations=idea.citations,
        tool_citation_urls=scan.tool_citation_urls,
    )


def scan_from_calls(inputs: dict[str, Any], calls_text: str, agent_model: str) -> ScanResult:
    """Parse a calls file with the same parser the live radar uses."""
    try:
        ideas = parse_ideas(parse_json_object(calls_text))
    except ParseError as exc:
        raise BuildInputError(f"calls file does not match the call schema: {exc}") from exc
    as_of = str(inputs["as_of"])
    start, end = search_window(as_of)
    watchlist = [str(item) for item in inputs["watchlist"]]
    return ScanResult(
        as_of=as_of,
        watchlist=watchlist,
        ideas=ideas,
        mode=MODE,
        model=agent_model,
        input_hash=input_fingerprint(watchlist, as_of, MODE, search_from=start, search_to=end),
        fixture_id=MODE,
        tool_citation_urls=[str(post["url"]) for post in inputs["posts"]],
        raw_json=calls_text,
        usage={},
        search_from=start,
        search_to=end,
    )


def validate(inputs: dict[str, Any], scan: ScanResult) -> tuple[list[str], list[str]]:
    """Return (errors, grounding problems).

    Errors stop the run: wrong tickers, a citation that is not one of the supplied
    posts, or a citation outside the inputs. Grounding problems are an excerpt that
    is not in the cited post, or a percent figure that no cited post contains.
    """
    errors: list[str] = []
    texts = post_texts(inputs)
    wanted = {symbol.upper() for symbol in scan.watchlist}
    seen = [idea.ticker for idea in scan.ideas]
    if sorted(seen) != sorted(wanted):
        errors.append(f"expected exactly one call per watchlist symbol {sorted(wanted)}, got {seen}")
    for idea in scan.ideas:
        ids = {citation.source_id for citation in idea.citations}
        for catalyst in idea.catalysts:
            for ref in catalyst.citation_ids:
                if ref not in ids:
                    errors.append(f"{idea.ticker}: catalyst cites source_id '{ref}' that is not in its citations")
        if idea.direction != "flat" and not idea.citations:
            errors.append(f"{idea.ticker}: a {idea.direction} call needs at least one cited post")
        for citation in idea.citations:
            if citation.kind != "x_post":
                errors.append(f"{idea.ticker}: citation {citation.source_id} has kind '{citation.kind}', only x_post is allowed")
                continue
            identifier = post_id(citation.locator)
            if identifier is None or identifier not in texts:
                errors.append(f"{idea.ticker}: citation {citation.source_id} locator '{citation.locator}' is not a post in the inputs file")
    problems: list[str] = []
    if not errors:
        for idea in scan.ideas:
            findings: list[Finding] = check_live_signal(_stored(idea, scan), texts.get)
            for finding in findings:
                if finding.status not in ("supported",):
                    problems.append(f"{idea.ticker}: {finding.status} ({finding.detail})")
    return errors, problems


def render_prompt(inputs: dict[str, Any], inputs_path: str, calls_path: str) -> str:
    template = PROMPT_TEMPLATE.read_text(encoding="utf-8")
    start, end = search_window(str(inputs["as_of"]))
    cutoff = cutoff_for(MODE, str(inputs["as_of"])).astimezone(timezone.utc)
    values = {
        "{{AS_OF}}": str(inputs["as_of"]),
        "{{WATCHLIST}}": ", ".join(inputs["watchlist"]),
        "{{INPUTS_FILE}}": inputs_path,
        "{{CALLS_FILE}}": calls_path,
        "{{WINDOW_START}}": start,
        "{{WINDOW_END}}": end,
        "{{CUTOFF_UTC}}": cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "{{POST_COUNT}}": str(len(inputs["posts"])),
    }
    for key, value in values.items():
        template = template.replace(key, value)
    return template
