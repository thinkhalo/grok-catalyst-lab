import threading

from grok_catalyst_lab.advisor import ComparisonLog, ShadowComparison
from grok_catalyst_lab.baseline import BaselineAdvisor
from grok_catalyst_lab.models import Advice, Catalyst, Citation, TradeIdea
from grok_catalyst_lab.parsing import parse_ideas
from grok_catalyst_lab.radar import scan_fixture


def _idea(direction="long", sentiment=0.7, confidence=0.8, ticker="ACME"):
    return TradeIdea(
        ticker=ticker,
        direction=direction,
        thesis="Demo thesis.",
        sentiment=sentiment,
        confidence=confidence,
        horizon="swing",
        catalysts=[Catalyst("guidance", "demo", ["s1"])],
        citations=[Citation("s1", "news", "https://example.test/n", "demo")],
    )


class _Fixed:
    def __init__(self, label, confirm, confidence=0.5):
        self.label = label
        self.provider = "test"
        self.model = label
        self.confirm = confirm
        self.confidence = confidence
        self.prompts = []

    def advise(self, idea, context, prompt):
        self.prompts.append(prompt)
        return Advice(self.confirm, self.confidence, 0.5 if self.confirm else 0.0, self.label)


def test_blocking_comparison_records_agreement_and_shares_the_prompt():
    primary = _Fixed("primary", True, 0.7)
    shadow = _Fixed("shadow", False, 0.4)
    log = ComparisonLog()
    runner = ShadowComparison(primary, [shadow], mode="blocking", log=log)
    advice = runner.review(_idea())
    assert advice is not None and advice.confirm is True
    assert primary.prompts == shadow.prompts
    record = log.records[0]
    assert record["comparison_mode"] == "blocking"
    assert record["shadow_dispatch"] == "completed"
    assert record["agreement"][0]["agree_confirm"] is False
    assert record["agreement"][0]["confidence_delta"] == -0.3


def test_async_returns_before_the_shadow_finishes():
    started = threading.Event()
    release = threading.Event()

    class Slow(_Fixed):
        def advise(self, idea, context, prompt):
            started.set()
            assert release.wait(2)
            return super().advise(idea, context, prompt)

    log = ComparisonLog()
    runner = ShadowComparison(_Fixed("primary", True), [Slow("shadow", True)], mode="async", log=log)
    advice = runner.review(_idea())
    assert advice.confirm is True
    assert log.records[0]["shadow_dispatch"] == "pending"
    assert log.records[0]["results"][0]["response"]["confirm"] is True
    assert started.wait(1)
    release.set()
    runner.wait(1)
    assert len(log.records) == 1
    assert log.records[0]["shadow_dispatch"] == "completed"


def test_async_backpressure_skips_instead_of_queueing():
    started = threading.Event()
    release = threading.Event()

    class Slow(_Fixed):
        def advise(self, idea, context, prompt):
            started.set()
            assert release.wait(2)
            return super().advise(idea, context, prompt)

    log = ComparisonLog()
    runner = ShadowComparison(
        _Fixed("primary", True),
        [Slow("shadow", True)],
        mode="async",
        max_concurrent=1,
        log=log,
    )
    try:
        runner.review(_idea())
        assert started.wait(1)
        runner.review(_idea(ticker="BOLT"))
        assert any(record["shadow_dispatch"] == "skipped_backpressure" for record in log.records)
    finally:
        release.set()
        runner.wait(2)


def test_async_timeout_keeps_the_primary_review():
    release = threading.Event()

    class Slow(_Fixed):
        def advise(self, idea, context, prompt):
            assert release.wait(2)
            return super().advise(idea, context, prompt)

    log = ComparisonLog()
    runner = ShadowComparison(_Fixed("primary", True, 0.7), [Slow("shadow", False)], mode="async", log=log)
    try:
        advice = runner.review(_idea())
        assert advice is not None and advice.confirm is True
        assert log.records[0]["shadow_dispatch"] == "pending"
        runner.wait(0.05)
        saved = log.records[0]
        assert saved["shadow_dispatch"] == "timed_out"
        assert saved["results"][0]["response"]["confirm"] is True
        assert saved["results"][1]["error"]
    finally:
        release.set()
        runner.wait(1)
    assert log.records[0]["shadow_dispatch"] == "timed_out"


def test_baseline_and_fixture_advice_can_disagree():
    scan = scan_fixture()
    baseline = BaselineAdvisor()
    by_ticker = {idea.ticker: baseline.advise(idea, None, "") for idea in scan.ideas}
    assert by_ticker["ACME"].confirm is True
    assert by_ticker["BOLT"].confirm is True
    assert by_ticker["DEMO-USD"].confirm is False
    ideas = parse_ideas({"ideas": []})
    assert ideas == []
