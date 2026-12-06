#!/usr/bin/env python3
"""Export the real cited excerpts from data/calls.db as an open grounding eval dataset.

Writes data/eval/grounding_grok-4.7_backfill.json in the eval's answers format, with the
labels the lab assigned when it checked each excerpt against the real post text. Post
text itself is not exported: graders fetch it from X, so deleted posts drop out.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from grok_catalyst_lab.lookahead import post_id  # noqa: E402

LABELS = {"supported": "match", "excerpt_not_in_source": "mismatch"}


def export(db: Path) -> dict:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    findings: dict[tuple[int, str], str] = {}
    numbers: dict[int, list[str]] = {}
    for row in conn.execute("SELECT signal_id, source_id, status, detail FROM grounding"):
        if row["status"] in LABELS:
            findings[(row["signal_id"], row["source_id"])] = LABELS[row["status"]]
        elif row["status"] == "unsupported_number":
            match = re.search(r"states (\S+%)", row["detail"])
            if match:
                numbers.setdefault(row["signal_id"], []).append(match.group(1).rstrip(","))
    answers = []
    for row in conn.execute("SELECT * FROM signals WHERE mode = 'backfill' ORDER BY id"):
        citations = []
        for item in json.loads(row["citations_json"]):
            label = findings.get((row["id"], item["source_id"]))
            identifier = post_id(item["locator"])
            if label is None or identifier is None:
                continue
            citations.append({"post_id": str(identifier), "excerpt": item["excerpt"], "label": label})
        if not citations:
            continue
        answers.append(
            {
                "id": f"{row['as_of']}-{row['ticker']}",
                "as_of": row["as_of"],
                "ticker": row["ticker"],
                "direction": row["direction"],
                "text": row["thesis"],
                "citations": citations,
                "expected_unsupported_numbers": numbers.get(row["id"], []),
            }
        )
    return {
        "name": "grok-catalyst-lab backfill citations",
        "model": "grok-4.7 (xAI Responses API, x_search)",
        "source": "data/calls.db, backfill scans 2026-11-09 to 2026-11-26",
        "labels": "match or mismatch, assigned by checking each excerpt against the real post text",
        "answers": answers,
    }


if __name__ == "__main__":
    out = ROOT / "data" / "eval" / "grounding_grok-4.7_backfill.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = export(ROOT / "data" / "calls.db")
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    cites = [c for a in doc["answers"] for c in a["citations"]]
    print(
        f"wrote {out.relative_to(ROOT)}: {len(doc['answers'])} answers, {len(cites)} citations, "
        f"{sum(c['label'] == 'match' for c in cites)} match, "
        f"{sum(len(a['expected_unsupported_numbers']) for a in doc['answers'])} unsupported percent figures"
    )
