import json
from pathlib import Path

from grok_catalyst_lab.cli import main
from grok_catalyst_lab.report import DISCLAIMER
from grok_catalyst_lab.scoring import Scorecard
from grok_catalyst_lab.site import LiveMeta, render_site

REQUIRED = (
    "not investment advice",
    "does not place orders",
    "does not read an account",
    "synthetic or public demo data",
    "not a performance claim for a live book",
)


def _empty_card() -> Scorecard:
    return Scorecard(
        n_signals=0,
        n_scored=0,
        n_abstain=0,
        n_unscored=0,
        hit_rate=None,
        avg_return=None,
        avg_benchmark=None,
        avg_excess=None,
        brier=None,
        ece=None,
    )


def test_disclaimer_carries_every_required_clause():
    text = DISCLAIMER.lower()
    for clause in REQUIRED:
        assert clause in text, clause


def test_markdown_and_html_reports_include_the_full_disclaimer(tmp_path):
    db = tmp_path / "calls.db"
    assert main(["radar", "scan", "--fixture", "--db", str(db)]) == 0
    assert main(["lab", "score", "--db", str(db)]) == 0
    md = tmp_path / "report.md"
    html = tmp_path / "report.html"
    assert main(["lab", "report", "--db", str(db), "--out", str(md)]) == 0
    assert main(["lab", "report", "--db", str(db), "--out", str(html), "--html"]) == 0
    for text in (md.read_text(encoding="utf-8").lower(), html.read_text(encoding="utf-8").lower()):
        for clause in REQUIRED:
            assert clause in text, clause


def test_pages_header_puts_the_disclaimer_above_live_metrics():
    card = _empty_card()
    page = render_site(card, card, LiveMeta())
    header = page[: page.index('id="live"')].lower()
    for clause in REQUIRED:
        assert clause in header, clause
    assert page.lower().index("not investment advice") < page.lower().index('id="live"')


def test_readme_and_security_policy_carry_the_trust_pack():
    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8").lower()
    security = (root / "SECURITY.md").read_text(encoding="utf-8").lower()
    pages = (root / "docs" / "index.html").read_text(encoding="utf-8").lower()
    sample_md = (root / "examples" / "sample_report.md").read_text(encoding="utf-8").lower()
    sample_html = (root / "examples" / "sample_report.html").read_text(encoding="utf-8").lower()
    build_mode = (root / "docs" / "GROK_BUILD_MODE.md").read_text(encoding="utf-8").lower()
    for clause in REQUIRED:
        assert clause in readme, clause
        assert clause in pages, clause
        assert clause in sample_md, clause
        assert clause in sample_html, clause
    readme_raw = (root / "README.md").read_text(encoding="utf-8")
    start = readme_raw.find("```markdown")
    end = readme_raw.find("```", start + 3)
    embedded = readme_raw[start:end].lower()
    for clause in REQUIRED:
        assert clause in embedded, clause
    assert "not a trading-signal" in readme
    assert "buy/sell" not in pages
    assert "research input" in build_mode
    assert "not a quote feed" in build_mode
    assert "research input" in readme
    assert "not a quote feed" in readme
    assert "delete `data/calls.db`" in (root / "README.md").read_text(encoding="utf-8")
    assert "private vulnerability reporting" in security
    assert "xai_api_key" in security
    assert "do not file secrets" in security
    assert "oembed text into memory" in security
    assert "data/takedowns.json" in security
    takedowns = json.loads((root / "data" / "takedowns.json").read_text(encoding="utf-8"))
    assert isinstance(takedowns.get("post_ids"), list)
    assert "cited post id" in security
    assert "drops that post id" in readme
    assert "drops that post id" in security
    assert "and its excerpt" in readme
    assert "and its excerpt" in security
    assert "research input" in security
    score = (root / ".github" / "workflows" / "score.yml").read_text(encoding="utf-8")
    assert "data/takedowns.json" in score
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    assert "XAI_API_KEY=" in env_example
    assert "sk-" not in env_example
