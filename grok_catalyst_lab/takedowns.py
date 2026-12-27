"""Cited-post takedown list applied on the next scorecard rebuild."""

from __future__ import annotations

import json
from pathlib import Path

from grok_catalyst_lab.lookahead import post_id
from grok_catalyst_lab.store import LabStore

DEFAULT_TAKEDOWNS = Path("data/takedowns.json")
DROPPED = "[dropped]"


def load_takedown_ids(path: Path | None = None) -> set[int]:
    target = path or DEFAULT_TAKEDOWNS
    if not target.is_file():
        return set()
    payload = json.loads(target.read_text(encoding="utf-8"))
    ids: set[int] = set()
    for raw in payload.get("post_ids", []):
        ids.add(int(raw))
    return ids


def _dropped(locator: str, dropped: set[int]) -> bool:
    identifier = post_id(locator)
    return identifier is not None and identifier in dropped


def _redact_citation(item: dict, dropped: set[int]) -> bool:
    locator = str(item.get("locator") or item.get("post_id") or "")
    source_id = str(item.get("source_id") or "")
    if not (_dropped(locator, dropped) or _dropped(source_id, dropped)):
        return False
    if "locator" in item:
        item["locator"] = DROPPED
    if "post_id" in item:
        item["post_id"] = DROPPED
    if "excerpt" in item:
        item["excerpt"] = DROPPED
    return True


def _excerpt_variants(excerpt: str) -> list[str]:
    text = excerpt.strip()
    if not text or text == DROPPED:
        return []
    variants = [text]
    stripped = text.rstrip(".!?")
    if stripped and stripped != text:
        variants.append(stripped)
    return variants


def _scrub_text(text: str, excerpts: list[str]) -> str:
    rewritten = text
    for excerpt in excerpts:
        for variant in _excerpt_variants(excerpt):
            rewritten = rewritten.replace(variant, DROPPED)
    return rewritten


def _scrub_payload_text(payload: object, excerpts: list[str]) -> object:
    if isinstance(payload, dict):
        return {key: _scrub_payload_text(value, excerpts) for key, value in payload.items()}
    if isinstance(payload, list):
        return [_scrub_payload_text(item, excerpts) for item in payload]
    if isinstance(payload, str):
        return _scrub_text(payload, excerpts)
    return payload


def _redact_payload(payload: object, dropped: set[int]) -> int:
    rewritten = 0
    if isinstance(payload, dict):
        if _redact_citation(payload, dropped):
            rewritten += 1
        for value in payload.values():
            rewritten += _redact_payload(value, dropped)
    elif isinstance(payload, list):
        for item in payload:
            rewritten += _redact_payload(item, dropped)
    return rewritten


def apply_takedowns_to_store(store: LabStore, dropped: set[int] | None = None) -> int:
    """Drop cited post IDs and excerpts from a scored log. Returns rewritten citation count."""
    ids = dropped if dropped is not None else load_takedown_ids()
    if not ids:
        return 0
    rewritten = 0
    rows = store._conn.execute(
        "SELECT id, thesis, catalysts_json, citations_json, tool_citation_urls_json, raw_json FROM signals"
    ).fetchall()
    dropped_excerpts: list[str] = []
    parsed_rows = []
    for row in rows:
        citations = json.loads(row["citations_json"])
        for item in citations:
            locator = str(item.get("locator") or "")
            if _dropped(locator, ids) or _dropped(str(item.get("source_id") or ""), ids):
                excerpt = str(item.get("excerpt") or "")
                if excerpt and excerpt != DROPPED:
                    dropped_excerpts.append(excerpt)
        parsed_rows.append((row, citations))
    for row, citations in parsed_rows:
        changed = False
        for item in citations:
            locator = str(item.get("locator") or "")
            if _dropped(locator, ids) or _dropped(str(item.get("source_id") or ""), ids):
                item["locator"] = DROPPED
                item["excerpt"] = DROPPED
                changed = True
                rewritten += 1
        urls = []
        for url in json.loads(row["tool_citation_urls_json"]):
            if _dropped(str(url), ids):
                changed = True
                continue
            urls.append(url)
        raw = json.loads(row["raw_json"])
        raw_rewritten = _redact_payload(raw, ids)
        if raw_rewritten:
            changed = True
        thesis = str(row["thesis"])
        catalysts = json.loads(row["catalysts_json"])
        scrubbed_thesis = _scrub_text(thesis, dropped_excerpts)
        scrubbed_catalysts = _scrub_payload_text(catalysts, dropped_excerpts)
        scrubbed_raw = _scrub_payload_text(raw, dropped_excerpts)
        if scrubbed_thesis != thesis or scrubbed_catalysts != catalysts or scrubbed_raw != raw:
            changed = True
        if changed:
            store._conn.execute(
                """
                UPDATE signals
                SET thesis = ?, catalysts_json = ?, citations_json = ?, tool_citation_urls_json = ?, raw_json = ?
                WHERE id = ?
                """,
                (
                    scrubbed_thesis,
                    json.dumps(scrubbed_catalysts),
                    json.dumps(citations),
                    json.dumps(urls),
                    json.dumps(scrubbed_raw),
                    int(row["id"]),
                ),
            )
    store._conn.commit()
    return rewritten


def apply_takedowns_to_eval(path: Path, dropped: set[int] | None = None) -> int:
    ids = dropped if dropped is not None else load_takedown_ids()
    if not ids or not path.is_file():
        return 0
    payload = json.loads(path.read_text(encoding="utf-8"))
    rewritten = 0
    for answer in payload.get("answers") or []:
        kept = []
        for citation in answer.get("citations") or []:
            raw_id = str(citation.get("post_id") or "")
            identifier = post_id(raw_id) if not raw_id.isdigit() else int(raw_id)
            if identifier in ids:
                rewritten += 1
                excerpt = str(citation.get("excerpt") or "")
                text = str(answer.get("text") or "")
                if excerpt and excerpt in text:
                    answer["text"] = text.replace(excerpt, DROPPED)
                continue
            kept.append(citation)
        answer["citations"] = kept
    if rewritten:
        path.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    return rewritten


def apply_takedowns_to_build_inputs(directory: Path, dropped: set[int] | None = None) -> int:
    ids = dropped if dropped is not None else load_takedown_ids()
    if not ids or not directory.is_dir():
        return 0
    rewritten = 0
    for path in sorted(directory.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        posts = payload.get("posts")
        if not isinstance(posts, list):
            continue
        kept = []
        for post in posts:
            raw_id = str(post.get("id") or "")
            identifier = int(raw_id) if raw_id.isdigit() else post_id(raw_id)
            if identifier in ids:
                rewritten += 1
                continue
            kept.append(post)
        if len(kept) != len(posts):
            payload["posts"] = kept
            if "post_count" in payload:
                payload["post_count"] = len(kept)
            path.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    return rewritten


def apply_takedowns_to_build_calls(directory: Path, dropped: set[int] | None = None) -> int:
    ids = dropped if dropped is not None else load_takedown_ids()
    if not ids or not directory.is_dir():
        return 0
    rewritten = 0
    for path in sorted(directory.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        dropped_excerpts: list[str] = []
        for idea in payload.get("ideas") or []:
            for citation in idea.get("citations") or []:
                locator = str(citation.get("locator") or "")
                if _dropped(locator, ids):
                    excerpt = str(citation.get("excerpt") or "")
                    if excerpt and excerpt != DROPPED:
                        dropped_excerpts.append(excerpt)
                    citation["locator"] = DROPPED
                    citation["excerpt"] = DROPPED
                    changed = True
                    rewritten += 1
        if dropped_excerpts:
            payload = _scrub_payload_text(payload, dropped_excerpts)
            changed = True
        if changed:
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return rewritten
