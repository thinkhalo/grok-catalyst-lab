import json
from pathlib import Path

import pytest

from grok_catalyst_lab.build_mode import load_inputs
from grok_catalyst_lab.cli import main
from grok_catalyst_lab.inputs_builder import InputsError, build, load_config, plan

ROOT = Path(__file__).resolve().parent.parent
EARLY = 2123622979850375275  # 2026-11-20 03:42 UTC, inside a window for as-of 2026-11-21
LATE = 2124177568609739169  # 2026-11-21 16:26 UTC, after the 2026-11-21 cutoff


def _config(tmp_path):
    path = tmp_path / "radar.config.json"
    path.write_text(json.dumps({"symbols": ["NVDA", "BTC-USD"], "x_queries": {"NVDA": "Nvidia"}, "lookback_days": 7}))
    return path


def _raw(tmp_path, ids, symbol="NVDA"):
    folder = tmp_path / "raw"
    folder.mkdir(exist_ok=True)
    data = [
        {"id": str(i), "author_id": "1", "created_at": "2026-11-20T03:42:28.000Z" if i == EARLY else "2026-11-21T16:26:12.000Z",
         "text": "short", "note_tweet": {"text": "the full long text"}}
        for i in ids
    ]
    body = json.dumps({"data": data, "includes": {"users": [{"id": "1", "username": "someone", "name": "S"}]}})
    (folder / f"{symbol}__1.json").write_text("tool output header\n" + body + "\ntrailer")
    return folder


def test_shipped_config_is_the_default_watchlist():
    config = load_config(ROOT / "radar.config.json")
    assert config["symbols"] == ["AAPL", "MSFT", "NVDA", "BTC-USD", "ETH-USD"]
    assert set(config["x_queries"]) == set(config["symbols"])


def test_plan_uses_the_backfill_cutoff(tmp_path):
    p = plan(load_config(_config(tmp_path)), "2026-11-27")
    assert p["cutoff_utc"] == "2026-11-27T05:00:00Z" and p["window_start_utc"] == "2026-11-20T05:00:00Z"
    assert [c["symbol"] for c in p["calls"]] == ["NVDA", "BTC-USD"]
    assert p["calls"][1]["arguments"]["query"].startswith("(BTC)")


def test_build_keeps_full_text_and_passes_the_build_check(tmp_path):
    doc = build(load_config(_config(tmp_path)), "2026-11-21", _raw(tmp_path, [EARLY]))
    assert doc["post_count"] == 1 and doc["posts"][0]["text"] == "the full long text"
    assert doc["posts"][0]["url"] == f"https://x.com/someone/status/{EARLY}"
    out = tmp_path / "in.json"
    out.write_text(json.dumps(doc))
    assert load_inputs(out)["as_of"] == "2026-11-21"


def test_a_post_after_the_cutoff_is_refused_not_dropped(tmp_path):
    with pytest.raises(InputsError):
        build(load_config(_config(tmp_path)), "2026-11-21", _raw(tmp_path, [EARLY, LATE]))


def test_inputs_command_writes_once(tmp_path, capsys):
    raw = _raw(tmp_path, [EARLY])
    out = tmp_path / "day.json"
    args = ["radar", "inputs", "--as-of", "2026-11-21", "--config", str(_config(tmp_path)), "--raw", str(raw), "--out", str(out)]
    assert main(args) == 0 and out.exists()
    assert main(args) == 1
