"""The documented offline example runs from a clean directory."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(args: list[str], cwd: Path) -> None:
    env = os.environ.copy()
    env.pop("XAI_API_KEY", None)
    env["PYTHONPATH"] = str(ROOT)
    completed = subprocess.run(
        [sys.executable, "-m", "grok_catalyst_lab", *args],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_documented_offline_example_runs_clean_and_repeats(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    db = out / "fixture.db"
    md = out / "sample_report.md"
    html = out / "sample_report.html"

    _run(["radar", "scan", "--fixture", "--advise", "--db", str(db)], tmp_path)
    _run(["radar", "scan", "--fixture", "--advise", "--db", str(db)], tmp_path)
    _run(["lab", "score", "--db", str(db)], tmp_path)
    _run(["lab", "report", "--db", str(db), "--out", str(md)], tmp_path)
    _run(["lab", "report", "--db", str(db), "--html", "--out", str(html)], tmp_path)

    text = md.read_text(encoding="utf-8")
    page = html.read_text(encoding="utf-8")
    assert "Signals logged: 6" in text
    assert "Hit rate: 66.67%" in text
    assert "Average call return: 6.67%" in text
    assert "Average excess return: 3.67%" in text
    assert "Agreement with the modal call: 100.00%" in text
    assert "Citation support rate: 50.00%" in text
    assert "Hit rate</span> <strong>66.67%</strong>" in page
    assert "Paper-only results" in text
    assert "Paper-only results" in page

    _run(["radar", "scan", "--fixture", "--advise", "--db", str(db)], tmp_path)
    _run(["radar", "scan", "--fixture", "--advise", "--db", str(db)], tmp_path)
    _run(["lab", "score", "--db", str(db)], tmp_path)
    _run(["lab", "report", "--db", str(db), "--out", str(md)], tmp_path)
    doubled = md.read_text(encoding="utf-8")
    assert "Signals logged: 12" in doubled
    assert "Hit rate: 66.67%" in doubled
    assert "Average call return: 6.67%" in doubled
    assert "Agreement with the modal call: 100.00%" in doubled

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert 'python -m grok_catalyst_lab lab score --db "$OUT/fixture.db"' in readme
    assert "--db data/calls.db" in readme
    assert ' --fixture-db "$LIVE_OUT/fixture.db"' in readme


def test_offline_example_does_not_touch_tracked_outputs(tmp_path):
    tracked = [
        ROOT / "data" / "calls.db",
        ROOT / "data" / "build.db",
        ROOT / "examples" / "sample_report.md",
        ROOT / "examples" / "sample_report.html",
        ROOT / "docs" / "index.html",
    ]
    before = {path: path.read_bytes() for path in tracked}
    db = tmp_path / "fixture.db"
    _run(["radar", "scan", "--fixture", "--db", str(db)], tmp_path)
    _run(["lab", "score", "--db", str(db)], tmp_path)
    _run(["lab", "report", "--db", str(db), "--out", str(tmp_path / "report.md")], tmp_path)
    after = {path: path.read_bytes() for path in tracked}
    assert after == before
