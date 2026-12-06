"""Check that a thesis is supported by the sources it cites.

A citation is supported when its id is in the corpus and the excerpt is a
substring of that source. A percent figure in the thesis must also appear in
a cited source. With no corpus text, citations are checked only against the
tool URL list, and percent figures are left unverified rather than marked
unsupported.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from grok_catalyst_lab.models import Citation
from grok_catalyst_lab.store import StoredSignal

_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b)", re.IGNORECASE)


@dataclass
class SourceDoc:
    source_id: str
    kind: str
    locator: str
    text: str


@dataclass
class Finding:
    signal_id: int
    source_id: str
    status: str
    detail: str

    def as_dict(self) -> dict[str, str | int]:
        return {
            "signal_id": self.signal_id,
            "source_id": self.source_id,
            "status": self.status,
            "detail": self.detail,
        }


def load_corpus(path: Path) -> dict[str, SourceDoc]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    docs: dict[str, SourceDoc] = {}
    for item in payload.get("sources") or []:
        doc = SourceDoc(
            source_id=str(item["source_id"]),
            kind=str(item.get("kind") or "other"),
            locator=str(item.get("locator") or ""),
            text=str(item.get("text") or ""),
        )
        docs[doc.source_id] = doc
    return docs


def check_signal(signal: StoredSignal, corpus: dict[str, SourceDoc] | None) -> list[Finding]:
    findings: list[Finding] = []
    cited_docs: list[SourceDoc] = []
    for citation in signal.citations:
        finding = _check_citation(signal, citation, corpus)
        findings.append(finding)
        if finding.status == "supported" and corpus is not None:
            cited_docs.append(corpus[citation.source_id])
    findings.extend(_percent_findings(signal, cited_docs, corpus is not None))
    return findings


def _percent_findings(signal: StoredSignal, cited_docs: list[SourceDoc], has_corpus: bool) -> list[Finding]:
    findings: list[Finding] = []
    for token in percent_tokens(signal.thesis):
        if not has_corpus:
            findings.append(
                Finding(
                    signal_id=signal.id,
                    source_id="",
                    status="unverified_number",
                    detail=f"thesis states {token}; source text was not available to check it",
                )
            )
            continue
        if not any(token in percent_tokens(doc.text) for doc in cited_docs):
            findings.append(
                Finding(
                    signal_id=signal.id,
                    source_id="",
                    status="unsupported_number",
                    detail=f"thesis states {token}, which is not in a cited source",
                )
            )
    return findings


def check_all(signals: list[StoredSignal], corpus: dict[str, SourceDoc] | None) -> list[Finding]:
    rows: list[Finding] = []
    for signal in signals:
        rows.extend(check_signal(signal, corpus))
    return rows


def percent_tokens(text: str) -> list[str]:
    return [f"{match.group(1)}%" for match in _PERCENT.finditer(text)]


def _check_citation(
    signal: StoredSignal,
    citation: Citation,
    corpus: dict[str, SourceDoc] | None,
) -> Finding:
    if corpus is not None:
        doc = corpus.get(citation.source_id)
        if doc is None:
            return Finding(
                signal_id=signal.id,
                source_id=citation.source_id,
                status="missing_source",
                detail="citation id is not in the source corpus",
            )
        if _locator(citation.locator) != _locator(doc.locator):
            return Finding(
                signal_id=signal.id,
                source_id=citation.source_id,
                status="locator_mismatch",
                detail="citation URL does not match the corpus source",
            )
        if not citation.excerpt or _norm(citation.excerpt) not in _norm(doc.text):
            return Finding(
                signal_id=signal.id,
                source_id=citation.source_id,
                status="excerpt_not_in_source",
                detail="excerpt does not appear in the cited source",
            )
        return Finding(
            signal_id=signal.id,
            source_id=citation.source_id,
            status="supported",
            detail="excerpt appears in the cited source",
        )
    if not _returned_by_tool(citation.locator, signal.tool_citation_urls):
        return Finding(
            signal_id=signal.id,
            source_id=citation.source_id,
            status="not_in_tool_results",
            detail="locator was not in the search tool citation list",
        )
    return Finding(
        signal_id=signal.id,
        source_id=citation.source_id,
        status="unverified_no_corpus",
        detail="locator was returned by the tool; source text was not available to quote-check",
    )


def _returned_by_tool(locator: str, urls: list[str]) -> bool:
    """A locator is a URL, or a bare X post id, which matches the status URL the tool returned."""
    if locator in set(urls):
        return True
    from grok_catalyst_lab.lookahead import post_id, post_ids

    identifier = post_id(locator)
    return identifier is not None and identifier in post_ids(list(urls))


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _locator(value: str) -> str:
    return value.strip().rstrip("/").casefold()
