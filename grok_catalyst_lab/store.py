"""SQLite log of calls, paper outcomes, grounding findings, and comparisons."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from grok_catalyst_lab.identity import decision_fingerprint
from grok_catalyst_lab.models import Catalyst, Citation, Outcome, ScanResult, TradeIdea


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class StoredSignal:
    id: int
    created_at: str
    ticker: str
    direction: str
    thesis: str
    sentiment: float
    confidence: float
    horizon: str
    as_of: str
    mode: str
    model: str
    input_hash: str
    decision_hash: str
    catalysts: list[Catalyst]
    citations: list[Citation]
    tool_citation_urls: list[str]


class LabStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row
        self._init()

    def close(self) -> None:
        self._conn.close()

    def add_scan(self, scan: ScanResult) -> list[int]:
        ids: list[int] = []
        urls = json.dumps(scan.tool_citation_urls)
        for idea in scan.ideas:
            cursor = self._conn.execute(
                """
                INSERT INTO signals (
                    created_at, ticker, direction, thesis, sentiment, confidence, horizon,
                    as_of, mode, model, input_hash, decision_hash, catalysts_json,
                    citations_json, tool_citation_urls_json, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _now(),
                    idea.ticker,
                    idea.direction,
                    idea.thesis,
                    idea.sentiment,
                    idea.confidence,
                    idea.horizon,
                    scan.as_of,
                    scan.mode,
                    scan.model,
                    scan.input_hash,
                    decision_fingerprint(idea),
                    json.dumps([{"category": item.category, "summary": item.summary, "citation_ids": item.citation_ids} for item in idea.catalysts]),
                    json.dumps([
                        {
                            "source_id": item.source_id,
                            "kind": item.kind,
                            "locator": item.locator,
                            "excerpt": item.excerpt,
                        }
                        for item in idea.citations
                    ]),
                    urls,
                    scan.raw_json,
                ),
            )
            ids.append(int(cursor.lastrowid))
        self._conn.commit()
        return ids

    def add_scan_log(self, scan: ScanResult, n_signals: int) -> None:
        usage = scan.usage or {}
        self._conn.execute(
            """
            INSERT INTO scans (
                created_at, as_of, mode, model, n_signals, search_from, search_to,
                cost_ticks, input_tokens, output_tokens, x_search_calls, x_posts_fetched
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _now(),
                scan.as_of,
                scan.mode,
                scan.model,
                n_signals,
                scan.search_from,
                scan.search_to,
                int(usage.get("cost_in_usd_ticks") or 0),
                int(usage.get("input_tokens") or 0),
                int(usage.get("output_tokens") or 0),
                int(usage.get("x_search_calls") or 0),
                int(usage.get("x_posts_fetched") or 0),
            ),
        )
        self._conn.commit()

    def scans(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM scans ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def has_scan(self, mode: str, as_of: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM signals WHERE mode = ? AND as_of = ? LIMIT 1", (mode, as_of)
        ).fetchone()
        return row is not None

    def scan_dates(self, mode: str) -> set[str]:
        rows = self._conn.execute("SELECT DISTINCT as_of FROM signals WHERE mode = ?", (mode,)).fetchall()
        return {row[0] for row in rows}

    def save_rerun_sample(self, planned_dates: list[str], status: str, path: str = "live API rerun") -> None:
        self._conn.execute(
            """
            INSERT INTO rerun_sample (id, planned_dates_json, status, path, updated_at)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                planned_dates_json = excluded.planned_dates_json,
                status = excluded.status,
                path = excluded.path,
                updated_at = excluded.updated_at
            """,
            (json.dumps(planned_dates), status, path, _now()),
        )
        self._conn.commit()

    def rerun_sample(self) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM rerun_sample WHERE id = 1").fetchone()
        if row is None:
            return None
        return {
            "planned_dates": list(json.loads(row["planned_dates_json"])),
            "status": row["status"],
            "path": row["path"],
            "updated_at": row["updated_at"],
        }

    def add_comparison(self, signal_id: int, payload: dict[str, Any]) -> None:
        self._conn.execute(
            "INSERT INTO comparisons (signal_id, created_at, payload_json) VALUES (?, ?, ?)",
            (signal_id, _now(), json.dumps(payload)),
        )
        self._conn.commit()

    def replace_outcomes(self, outcomes: list[Outcome]) -> None:
        self._conn.execute("DELETE FROM outcomes")
        for outcome in outcomes:
            self._conn.execute(
                """
                INSERT INTO outcomes (
                    signal_id, status, entry_date, exit_date, entry_price, exit_price,
                    asset_return, benchmark_return, excess_return, hit, scored_at, score_after,
                    price_source, benchmark, window_start, window_end, scoring_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    outcome.signal_id,
                    outcome.status,
                    outcome.entry_date,
                    outcome.exit_date,
                    outcome.entry_price,
                    outcome.exit_price,
                    outcome.asset_return,
                    outcome.benchmark_return,
                    outcome.excess_return,
                    outcome.hit,
                    _now(),
                    outcome.score_after,
                    outcome.price_source,
                    outcome.benchmark,
                    outcome.window_start,
                    outcome.window_end,
                    outcome.scoring_version,
                ),
            )
        self._conn.commit()

    def replace_findings(self, findings: list[dict[str, Any]]) -> None:
        self._conn.execute("DELETE FROM grounding")
        for finding in findings:
            self._conn.execute(
                """
                INSERT INTO grounding (signal_id, source_id, status, detail)
                VALUES (?, ?, ?, ?)
                """,
                (finding["signal_id"], finding.get("source_id") or "", finding["status"], finding["detail"]),
            )
        self._conn.commit()

    def signals(self) -> list[StoredSignal]:
        rows = self._conn.execute("SELECT * FROM signals ORDER BY id").fetchall()
        return [_signal(row) for row in rows]

    def outcomes(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM outcomes ORDER BY signal_id").fetchall()
        return [dict(row) for row in rows]

    def findings(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM grounding ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def comparisons(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM comparisons ORDER BY id").fetchall()
        parsed: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            payload["signal_id"] = row["signal_id"]
            parsed.append(payload)
        return parsed

    def _init(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                ticker TEXT NOT NULL,
                direction TEXT NOT NULL,
                thesis TEXT NOT NULL,
                sentiment REAL NOT NULL,
                confidence REAL NOT NULL,
                horizon TEXT NOT NULL,
                as_of TEXT NOT NULL,
                mode TEXT NOT NULL,
                model TEXT NOT NULL,
                input_hash TEXT NOT NULL,
                decision_hash TEXT NOT NULL,
                catalysts_json TEXT NOT NULL,
                citations_json TEXT NOT NULL,
                tool_citation_urls_json TEXT NOT NULL,
                raw_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS outcomes (
                signal_id INTEGER PRIMARY KEY,
                status TEXT NOT NULL,
                entry_date TEXT,
                exit_date TEXT,
                entry_price REAL,
                exit_price REAL,
                asset_return REAL,
                benchmark_return REAL,
                excess_return REAL,
                hit INTEGER,
                scored_at TEXT NOT NULL,
                score_after TEXT
            );
            CREATE TABLE IF NOT EXISTS grounding (
                id INTEGER PRIMARY KEY,
                signal_id INTEGER NOT NULL,
                source_id TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS comparisons (
                id INTEGER PRIMARY KEY,
                signal_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rerun_sample (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                planned_dates_json TEXT NOT NULL,
                status TEXT NOT NULL,
                path TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS scans (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                as_of TEXT NOT NULL,
                mode TEXT NOT NULL,
                model TEXT NOT NULL,
                n_signals INTEGER NOT NULL,
                search_from TEXT NOT NULL,
                search_to TEXT NOT NULL,
                cost_ticks INTEGER NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                x_search_calls INTEGER NOT NULL,
                x_posts_fetched INTEGER NOT NULL
            );
            """
        )
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(outcomes)")}
        if "score_after" not in columns:
            self._conn.execute("ALTER TABLE outcomes ADD COLUMN score_after TEXT")
        for column in ("price_source", "benchmark", "window_start", "window_end", "scoring_version"):
            if column not in columns:
                self._conn.execute(f"ALTER TABLE outcomes ADD COLUMN {column} TEXT")
        self._conn.commit()


def _signal(row: sqlite3.Row) -> StoredSignal:
    catalysts = [
        Catalyst(category=item["category"], summary=item["summary"], citation_ids=list(item.get("citation_ids") or []))
        for item in json.loads(row["catalysts_json"])
    ]
    citations = [Citation(**item) for item in json.loads(row["citations_json"])]
    return StoredSignal(
        id=int(row["id"]),
        created_at=row["created_at"],
        ticker=row["ticker"],
        direction=row["direction"],
        thesis=row["thesis"],
        sentiment=float(row["sentiment"]),
        confidence=float(row["confidence"]),
        horizon=row["horizon"],
        as_of=row["as_of"],
        mode=row["mode"],
        model=row["model"],
        input_hash=row["input_hash"],
        decision_hash=row["decision_hash"],
        catalysts=catalysts,
        citations=citations,
        tool_citation_urls=list(json.loads(row["tool_citation_urls_json"])),
    )
