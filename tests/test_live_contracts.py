import os
import shutil
from pathlib import Path

import pytest

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.posts import PostFetcher
from grok_catalyst_lab.store import LabStore

ROOT = Path(__file__).resolve().parents[1]
LIVE = pytest.mark.skipif(
    os.environ.get("GCL_LIVE_CONTRACTS") != "1",
    reason="optional live contracts; set GCL_LIVE_CONTRACTS=1",
)
KNOWN_PUBLIC_POST = 2123622979850375275


@pytest.mark.live
@LIVE
def test_live_yfinance_score_of_a_known_window(tmp_path):
    db = tmp_path / "calls.db"
    shutil.copy(ROOT / "data" / "calls.db", db)
    code = main(
        [
            "lab",
            "score",
            "--db",
            str(db),
            "--source",
            "yfinance",
            "--start",
            "2026-07-29",
            "--end",
            "2026-12-27",
        ]
    )
    assert code == 0
    store = LabStore(db)
    scored = [row for row in store.outcomes() if row["status"] == "scored"]
    store.close()
    assert scored
    assert all(row["entry_date"] and row["exit_date"] and row["hit"] is not None for row in scored)


@pytest.mark.live
@LIVE
def test_live_oembed_reads_one_known_public_post():
    text = PostFetcher(pause=0, retries=2).text(KNOWN_PUBLIC_POST)
    assert text
    assert "Nvidia" in text or "NVDA" in text or len(text) > 20
