from grok_catalyst_lab.cli import main


def test_fixture_scan_score_and_report(tmp_path, capsys):
    db = tmp_path / "calls.db"
    assert main(["radar", "scan", "--fixture", "--advise", "--db", str(db)]) == 0
    assert main(["radar", "scan", "--fixture", "--advise", "--db", str(db)]) == 0
    assert main(["lab", "score", "--db", str(db)]) == 0
    report = tmp_path / "report.md"
    html = tmp_path / "report.html"
    assert main(["lab", "report", "--db", str(db), "--out", str(report)]) == 0
    assert main(["lab", "report", "--db", str(db), "--out", str(html), "--html"]) == 0
    text = report.read_text(encoding="utf-8")
    assert "Hit rate: 66.67%" in text
    assert "Average call return: 6.67%" in text
    assert "Average benchmark return: 3.00%" in text
    assert "Average excess return: 3.67%" in text
    assert "Brier score: 0.090" in text
    assert "Calibration gap (weighted): 0.290" in text
    assert "Agreement with the modal call: 100.00%" in text
    assert "Citation support rate: 50.00%" in text
    assert "Confirm agreement: 66.67%" in text
    assert "unsupported_number" in text
    assert "missing_source" in text
    assert "<html" in html.read_text(encoding="utf-8")
    captured = capsys.readouterr().out
    assert "shadow_agree=False" in captured


def test_live_scan_without_a_key_fails(tmp_path, monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    code = main(["radar", "scan", "--db", str(tmp_path / "calls.db")])
    assert code == 1


def test_report_before_score_fails(tmp_path):
    db = tmp_path / "calls.db"
    assert main(["radar", "scan", "--fixture", "--db", str(db)]) == 0
    assert main(["lab", "report", "--db", str(db), "--out", str(tmp_path / "out.md")]) == 1
