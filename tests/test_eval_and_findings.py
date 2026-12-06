import json
import os
import subprocess
import sys
from pathlib import Path

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.eval_grounding import grade, load_answers

ROOT = Path(__file__).resolve().parent.parent
POST = "2123622979850375275"
OTHER = "2123622979850375276"


def _answers(tmp_path, answers):
    path = tmp_path / "answers.json"
    path.write_text(json.dumps({"name": "t", "model": "m", "answers": answers}))
    return path


def _posts(tmp_path):
    path = tmp_path / "posts.json"
    path.write_text(json.dumps({POST: "Revenue grew 30%, beating estimates (big!)", OTHER: "nothing here"}))
    return path


def test_excerpt_labels_and_percent_figures(tmp_path):
    answers = [
        {"id": "a", "text": "Revenue up 30% and margin 12%.", "citations": [{"post_id": POST, "excerpt": "revenue grew 30% beating estimates"}]},
        {"id": "b", "text": "Flat.", "citations": [{"post_id": f"https://x.com/u/status/{OTHER}", "excerpt": "something else"}]},
        {"id": "c", "text": "Up 5%.", "citations": [{"post_id": "999", "excerpt": "gone"}]},
    ]
    doc = load_answers(_answers(tmp_path, [answers[0], answers[1]]))
    texts = json.loads(_posts(tmp_path).read_text())
    report = grade(doc, lambda i: texts.get(str(i)))
    assert (report.match, report.mismatch, report.unavailable) == (1, 1, 0)
    assert report.excerpt_match_rate == 0.5
    assert report.results[0].unsupported_numbers == ["12%"]
    assert report.unsupported_numbers == 1


def test_unreadable_post_is_unavailable_and_its_numbers_unverified(tmp_path):
    doc = {"answers": [{"id": "c", "text": "Up 5%.", "citations": [{"post_id": POST, "excerpt": "x y z"}]}]}
    report = grade(doc, lambda i: None)
    assert report.unavailable == 1 and report.excerpt_match_rate is None
    assert report.results[0].unverified_numbers == ["5%"] and report.unsupported_numbers == 0


def test_eval_command_with_local_posts_and_threshold(tmp_path, capsys):
    path = _answers(tmp_path, [{"id": "a", "text": "", "citations": [{"post_id": POST, "excerpt": "nope not there", "label": "mismatch"}]}])
    args = ["eval", "grounding", "--input", str(path), "--posts", str(_posts(tmp_path))]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "excerpt match 0 of 1" in out and "agreement with the dataset's labels 100.00%" in out
    assert main(args + ["--fail-under", "0.5"]) == 1
    capsys.readouterr()
    assert main(args + ["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["mismatch"] == 1


def test_bad_input_is_rejected(tmp_path, capsys):
    path = _answers(tmp_path, [{"id": "a", "citations": [{"post_id": "not-a-post", "excerpt": "x"}]}])
    assert main(["eval", "grounding", "--input", str(path), "--posts", str(_posts(tmp_path))]) == 1
    assert "post_id" in capsys.readouterr().err


def test_published_dataset_matches_the_scorecard_baseline():
    doc = json.loads((ROOT / "data" / "eval" / "grounding_grok-4.7_backfill.json").read_text())
    cites = [c for a in doc["answers"] for c in a["citations"]]
    assert len(cites) == 140
    assert sum(c["label"] == "match" for c in cites) == 116
    assert sum(len(a["expected_unsupported_numbers"]) for a in doc["answers"]) == 8


def test_date_filter_repro_matches_the_client_and_needs_no_key(tmp_path):
    import importlib.util
    from grok_catalyst_lab.lookahead import post_time
    from grok_catalyst_lab.xai_client import _search_tools

    path = ROOT / "scripts" / "repro_x_search_date_filter.py"
    source = path.read_text(encoding="utf-8")
    assert "XAI_API_KEY" in source
    assert "xai-" not in source.lower()
    doc = (ROOT / "docs" / "x-search-date-filter-bug.md").read_text(encoding="utf-8")
    assert source in doc

    spec = importlib.util.spec_from_file_location("repro_x_search_date_filter", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    body = module.build_request("2026-11-11")
    assert body["model"] == "grok-4.7"
    assert body["max_turns"] == 3
    assert body["tools"] == _search_tools("2026-11-11", "2026-11-12", web_search=False)
    assert "web_search" not in json.dumps(body)
    assert module.post_time(2120786255575224337) == post_time(2120786255575224337)
    assert module.post_time(2120786255575224337).isoformat().startswith("2026-11-12T07:50:20")

    clean_env = {key: value for key, value in os.environ.items() if not key.startswith("XAI_")}
    printed = subprocess.run(
        [sys.executable, str(path), "--print-request", "2026-11-11"],
        capture_output=True,
        text=True,
        check=True,
        env=clean_env,
    )
    assert json.loads(printed.stdout)["tools"] == body["tools"]
    missing = subprocess.run(
        [sys.executable, str(path), "2026-11-11"], capture_output=True, text=True, env=clean_env
    )
    assert missing.returncode == 2
    assert "No request was sent" in missing.stderr
    assert "xai-" not in (missing.stdout + missing.stderr).lower()

    dest = tmp_path / "nested" / "raw.json"
    secret = "test-secret-value"
    module.save_raw(dest, body, {"citations": ["https://x.com/a/status/1"], "note": secret}, secret)
    saved = json.loads(dest.read_text(encoding="utf-8"))
    assert saved["request"]["tools"] == body["tools"]
    assert saved["response"]["citations"] == ["https://x.com/a/status/1"]
    assert secret not in dest.read_text(encoding="utf-8")
    assert "[redacted]" in dest.read_text(encoding="utf-8")


def test_x_search_repro_rederives_the_late_posts_offline():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "repro_x_search_cutoff.py"), "--json"], capture_output=True, text=True, check=True
    ).stdout
    data = json.loads(out)
    nov12 = next(s for s in data["scans"] if s["as_of"] == "2026-11-12")
    assert nov12["to_date"] == "2026-11-11" and nov12["after_end_of_to_date_eastern"] == 27
    assert data["totals"]["cited_after_end_of_to_date_eastern"] == 0
    assert all(p["as_of"] == "2026-11-12" and not p["cited"] for p in data["late_posts"])
