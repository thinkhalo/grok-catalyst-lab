"""Open grounding eval for X-grounded answers.

Any model's answers can be graded, not only this repo's calls. An answer is a piece
of text plus the X posts it cites, each with the excerpt the model says it quoted.
The eval fetches the real text of each cited post and checks:

- excerpt: the excerpt appears in the post, ignoring case, punctuation, spacing and
  emoji. "..." may mark a skipped part. Labels: match, mismatch, unavailable.
- percent figures: every percent figure in the answer text appears in at least one
  cited post that could be read. Missing ones are listed as unsupported.

Post text comes from a local file (``--posts``) or, by default, X's public oEmbed
endpoint. Nothing fetched is written to disk.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from grok_catalyst_lab.grounding import percent_tokens
from grok_catalyst_lab.lookahead import post_id
from grok_catalyst_lab.posts import excerpt_in_text

MATCH, MISMATCH, UNAVAILABLE = "match", "mismatch", "unavailable"


class EvalInputError(ValueError):
    pass


@dataclass
class CitationResult:
    answer_id: str
    post_id: str
    excerpt: str
    label: str
    expected: str | None = None


@dataclass
class AnswerResult:
    answer_id: str
    citations: list[CitationResult]
    unsupported_numbers: list[str]
    unverified_numbers: list[str]
    expected_unsupported: list[str] | None = None


@dataclass
class EvalReport:
    name: str
    model: str
    answers: int
    citations: int
    match: int
    mismatch: int
    unavailable: int
    excerpt_match_rate: float | None
    answers_with_unsupported_numbers: int
    unsupported_numbers: int
    label_agreement: float | None = None
    labels_compared: int = 0
    results: list[AnswerResult] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("results")
        return data


def load_answers(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvalInputError(f"cannot read {path}: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("answers"), list):
        raise EvalInputError("input must be an object with an 'answers' list")
    for index, answer in enumerate(doc["answers"]):
        if not isinstance(answer, dict) or "id" not in answer or "citations" not in answer:
            raise EvalInputError(f"answers[{index}] needs 'id' and 'citations'")
        for cindex, citation in enumerate(answer["citations"]):
            if post_id(str(citation.get("post_id", ""))) is None:
                raise EvalInputError(f"answers[{index}].citations[{cindex}].post_id is not an X post id or status URL")
            if not str(citation.get("excerpt", "")).strip():
                raise EvalInputError(f"answers[{index}].citations[{cindex}] has an empty excerpt")
    return doc


def load_posts(path: Path) -> dict[int, str]:
    """A posts file is {"<id>": "<text>"} or a list of {"id", "text"} (an inputs file's 'posts' works)."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(doc, dict) and "posts" in doc:
        doc = doc["posts"]
    if isinstance(doc, dict):
        return {int(key): str(value) for key, value in doc.items()}
    return {int(item["id"]): str(item["text"]) for item in doc}


def grade(doc: dict[str, Any], fetch: Callable[[int], str | None]) -> EvalReport:
    results: list[AnswerResult] = []
    cache: dict[int, str | None] = {}

    def text_for(identifier: int) -> str | None:
        if identifier not in cache:
            cache[identifier] = fetch(identifier)
        return cache[identifier]

    for answer in doc["answers"]:
        cited: list[CitationResult] = []
        texts: list[str] = []
        for citation in answer["citations"]:
            identifier = post_id(str(citation["post_id"]))
            text = text_for(identifier)
            if text is None:
                label = UNAVAILABLE
            else:
                texts.append(text)
                label = MATCH if excerpt_in_text(str(citation["excerpt"]), text) else MISMATCH
            cited.append(
                CitationResult(str(answer["id"]), str(identifier), str(citation["excerpt"]), label, citation.get("label"))
            )
        numbers = percent_tokens(str(answer.get("text", "")))
        if texts:
            unsupported = [token for token in numbers if not any(token in percent_tokens(text) for text in texts)]
            unverified: list[str] = []
        else:
            unsupported, unverified = [], numbers
        expected = answer.get("expected_unsupported_numbers")
        results.append(AnswerResult(str(answer["id"]), cited, unsupported, unverified, expected))
    flat = [item for result in results for item in result.citations]
    match = sum(1 for item in flat if item.label == MATCH)
    mismatch = sum(1 for item in flat if item.label == MISMATCH)
    compared = [item for item in flat if item.expected in (MATCH, MISMATCH) and item.label != UNAVAILABLE]
    agreement = sum(1 for item in compared if item.expected == item.label) / len(compared) if compared else None
    return EvalReport(
        name=str(doc.get("name", "")),
        model=str(doc.get("model", "")),
        answers=len(results),
        citations=len(flat),
        match=match,
        mismatch=mismatch,
        unavailable=sum(1 for item in flat if item.label == UNAVAILABLE),
        excerpt_match_rate=match / (match + mismatch) if match + mismatch else None,
        answers_with_unsupported_numbers=sum(1 for result in results if result.unsupported_numbers),
        unsupported_numbers=sum(len(result.unsupported_numbers) for result in results),
        label_agreement=agreement,
        labels_compared=len(compared),
        results=results,
    )


def render_text(report: EvalReport, details: bool = False) -> str:
    rate = f"{report.excerpt_match_rate * 100:.2f}%" if report.excerpt_match_rate is not None else "none checkable"
    lines = [
        f"grounding eval: {report.name or 'unnamed'} ({report.model or 'model not given'})",
        f"  answers {report.answers}, cited posts {report.citations}",
        f"  excerpt match {report.match} of {report.match + report.mismatch} ({rate}); unavailable {report.unavailable}",
        f"  unsupported percent figures {report.unsupported_numbers} in {report.answers_with_unsupported_numbers} answer(s)",
    ]
    if report.label_agreement is not None:
        lines.append(f"  agreement with the dataset's labels {report.label_agreement * 100:.2f}% over {report.labels_compared}")
    if details:
        for result in report.results:
            for item in result.citations:
                if item.label != MATCH:
                    lines.append(f"  {item.label}: answer {item.answer_id} post {item.post_id} excerpt {item.excerpt[:80]!r}")
            for token in result.unsupported_numbers:
                lines.append(f"  unsupported: answer {result.answer_id} states {token}, not in a cited post")
    return "\n".join(lines)
