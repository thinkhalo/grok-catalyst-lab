"""Quote-check a live call against the real text of the X posts it cites.

The xAI API returns post URLs, not post text. X's public oEmbed endpoint
returns the text of a public post with no login, so each cited post is fetched
once per scoring run, held in memory, and checked. Only the pass or fail result
is stored. Post text is not written to the repository.
"""

from __future__ import annotations

import html
import json
import re
import ssl
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from grok_catalyst_lab.grounding import Finding, percent_tokens
from grok_catalyst_lab.lookahead import post_id
from grok_catalyst_lab.store import StoredSignal

OEMBED = "https://publish.x.com/oembed"
USER_AGENT = "grok-catalyst-lab/0.1 (+https://github.com/thinkhalo/grok-catalyst-lab)"
_PARAGRAPH = re.compile(r"<p[^>]*>(.*?)</p>", re.DOTALL | re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_ELLIPSIS = re.compile(r"\.{3}|\u2026")


def _ssl_context() -> ssl.SSLContext | None:
    """Use the system trust store when truststore is installed (it ships with openai's httpx)."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return None


class FetchError(RuntimeError):
    """A fetch failed in a way worth retrying on the next scoring run."""


class PostFetcher:
    """Fetch public post text through oEmbed. A deleted or protected post returns None."""

    def __init__(self, pause: float = 0.4, retries: int = 3, timeout: float = 20.0) -> None:
        self.pause = pause
        self.retries = retries
        self.timeout = timeout
        self._cache: dict[int, str | None] = {}
        self._context = _ssl_context()

    def text(self, identifier: int) -> str | None:
        if identifier in self._cache:
            return self._cache[identifier]
        value = self._fetch(identifier)
        self._cache[identifier] = value
        return value

    def _fetch(self, identifier: int) -> str | None:
        query = urllib.parse.urlencode({"omit_script": "true", "url": f"https://x.com/i/status/{identifier}"})
        request = urllib.request.Request(f"{OEMBED}?{query}", headers={"User-Agent": USER_AGENT})
        last = "no attempt"
        for attempt in range(self.retries):
            time.sleep(self.pause if attempt == 0 else self.pause * 4 * attempt)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout, context=self._context) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                return parse_oembed(payload)
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 404, 410):
                    return None
                last = f"HTTP {exc.code}"
            except Exception as exc:
                last = type(exc).__name__
        raise FetchError(f"post {identifier}: {last}")


def parse_oembed(payload: dict) -> str | None:
    body = str(payload.get("html") or "")
    match = _PARAGRAPH.search(body)
    if not match:
        return None
    text = html.unescape(_TAG.sub(" ", match.group(1)))
    return " ".join(text.split()) or None


_NOISE = re.compile(r"[^0-9a-z%]+")


def normalize(text: str) -> str:
    """Lowercase words and numbers only, so punctuation, spacing, quotes and emoji do not decide a match."""
    folded = unicodedata.normalize("NFKC", text).lower()
    return " ".join(_NOISE.sub(" ", folded).split())


def excerpt_in_text(excerpt: str, text: str) -> bool:
    """True when every fragment of the excerpt, split on an ellipsis, appears in the post."""
    haystack = normalize(text)
    fragments = [normalize(part) for part in _ELLIPSIS.split(excerpt)]
    fragments = [part for part in fragments if len(part) >= 8]
    if not fragments:
        return False
    return all(part in haystack for part in fragments)


def check_live_signal(signal: StoredSignal, fetch: Callable[[int], str | None]) -> list[Finding]:
    """Findings for one live call.

    Each cited post is fetched and the excerpt must appear in it. Whether the
    search tool returned the post is a separate measure, counted in the date
    audit. A percent figure in the thesis must appear in at least one cited
    post that could be read.
    """
    findings: list[Finding] = []
    texts: list[str] = []
    for citation in signal.citations:
        if citation.locator == "[dropped]":
            findings.append(
                Finding(
                    signal.id,
                    citation.source_id,
                    "source_unavailable",
                    "the cited post was dropped on a takedown request",
                )
            )
            continue
        identifier = post_id(citation.locator)
        if identifier is None:
            if citation.locator in set(signal.tool_citation_urls):
                findings.append(
                    Finding(signal.id, citation.source_id, "unverified_no_corpus", "web link returned by the tool; its text is not fetched")
                )
            else:
                findings.append(
                    Finding(signal.id, citation.source_id, "not_in_tool_results", "locator was not in the search tool citation list")
                )
            continue
        text = fetch(identifier)
        if text is None:
            findings.append(
                Finding(signal.id, citation.source_id, "source_unavailable", "the post is deleted or not public, so it cannot be checked")
            )
            continue
        texts.append(text)
        if citation.excerpt and excerpt_in_text(citation.excerpt, text):
            findings.append(Finding(signal.id, citation.source_id, "supported", "excerpt appears in the cited post"))
        else:
            findings.append(
                Finding(signal.id, citation.source_id, "excerpt_not_in_source", "excerpt does not appear in the cited post")
            )
    for token in percent_tokens(signal.thesis):
        if not texts:
            findings.append(
                Finding(signal.id, "", "unverified_number", f"thesis states {token}; no cited post could be read")
            )
        elif not any(token in percent_tokens(text) for text in texts):
            findings.append(
                Finding(signal.id, "", "unsupported_number", f"thesis states {token}, which is not in a cited post")
            )
    return findings
