# Grok Catalyst Lab

[![tests](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/tests.yml/badge.svg)](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/tests.yml)
[![MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Grok Catalyst Lab uses Grok's live X and web search to turn posts about a watchlist into structured trade ideas with cited sources, then a local quality lab paper-trades every call and scores it: hit rate, return versus buy and hold, calibration, rerun consistency, and whether the cited posts actually say what the model claims.

It does not place orders, and it does not read an account. Fixture mode runs with no API key. Live mode needs only `XAI_API_KEY`.

[See the scorecard](https://thinkhalo.github.io/grok-catalyst-lab/)

Live: a weekday Grok scan runs on GitHub Actions and republishes the scorecard.

## Why I built this

I run a personal trading system and I'm adding Grok to it as a shadow model next to my primary model. I wanted real numbers on when Grok beats it, not a gut feel. My day job is leading QA and test engineering (Sr Director, QA and Innovation Engineering), so evaluating model output is what I do all day.

## Why Grok

Live X search is the point. Catalysts show up on X first. The radar asks Grok to find those posts and turn them into trade ideas with citations. The lab then measures two things I care about: how early the idea would have been useful, and how often Grok invents a source or puts a number in the thesis that the cited post never said.

## Results on the sample data

These figures come from invented fixture data, not a live book. The 50% citation support rate is seeded on purpose: the sample includes a missing source, a misquote, and an 80% figure that is not in the cited post, so the grounding checks have something to catch.

The bundled sample was logged twice so the consistency section has a rerun to compare. Rates match a single pass; counts are doubled.

| Metric | Fixture result |
| --- | --- |
| Hit rate | 66.67% |
| Average call return | 6.67% |
| Average benchmark return | 3.00% |
| Average excess return | 3.67% |
| Brier score | 0.090 |
| Calibration gap | 0.290 |
| Rerun consistency | 100% |
| Citation support | 50% |
| Shadow confirm agreement | 66.67% |

A fuller writeup, including each grounding failure, is in [examples/sample_report.md](examples/sample_report.md). The same scorecard is also on [GitHub Pages](https://thinkhalo.github.io/grok-catalyst-lab/).

```markdown
# Trade-call quality report

Synthetic or public demo data only. This report scores research calls. It does not place orders and it is not a performance claim for a live book.

## Coverage

- Signals logged: 6
- Scored directional calls: 6
- Abstains: 0
- Not scored (missing prices or a bad window): 0

## Hit rate and return versus benchmark

- Hit rate: 66.67%
- Average call return: 6.67%
- Average benchmark return: 3.00%
- Average excess return: 3.67%

## Calibration

- Brier score: 0.090
- Calibration gap (weighted): 0.290

## Consistency

- Repeated input groups: 3
- Agreement with the modal call: 100.00%

## Grounding

- Citations supported: 4 / 8
- Citation support rate: 50.00%
- Percent figures in a thesis with no cited source: 2

## Advisor agreement

- Shadow comparisons: 6
- Confirm agreement: 66.67%
```

What the three fixture calls are checking:

| Call | What the fixture is checking |
| --- | --- |
| ACME long, confidence 0.82 | Excerpt is in the demo post, including the "15 percent" figure. Price 100 to 110. |
| BOLT short, confidence 0.66 | One citation is real in the corpus. A second id is missing. Price 50 to 40, so the short wins. |
| DEMO-USD long, confidence 0.35 | The quote is not in the post, and the thesis says "80%", which the post never says. Price 30 to 27. |

The recorded scan, citation corpus, and price file use invented names and invented posts on `example.test`. Nothing in those files is a real post, a real print, or an account.

## Try it in 60 seconds

No API key:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Offline. Logs the invented fixture, then scores it.
python -m grok_catalyst_lab radar scan --fixture --advise
# Repeat the scan before scoring if you want the consistency metric.
python -m grok_catalyst_lab lab score
python -m grok_catalyst_lab lab report --out examples/sample_report.md
```

After `pip install -e .`, `grok-catalyst radar scan --fixture` is the same command.

Live mode. Copy `.env.example` to `.env` and set `XAI_API_KEY`:

```bash
python -m grok_catalyst_lab radar scan
python -m grok_catalyst_lab radar scan --advise
pip install yfinance
python -m grok_catalyst_lab lab score --source yfinance --start 2026-01-01 --end 2026-04-01
```

## How Grok is used

Live scans call the xAI Responses API (`POST https://api.x.ai/v1/responses`) with the server-side `x_search` and `web_search` tools. The default model is `grok-4.7`. Ideas come back as structured JSON, using a schema built from the idea dataclass, along with citation URLs from the response. If the API rejects the schema format, the client retries once with the schema written into the prompt and search still enabled. Other errors are not retried, so a failed search is not billed twice. Search is capped at 3 agentic turns by default, and the X lookback is 7 days.

`radar scan --advise` sends each idea through an optional second pass: a Grok reviewer plus a shadow. The shadow is a second Grok model when `XAI_SHADOW_MODEL` is set, otherwise a simple local baseline. The lab still scores the radar call. The shadow only shows up in the agreement line. Blocking mode waits for both. Async mode (`--async`) returns the primary advice immediately, runs the shadow on a background thread, and skips the shadow when too many comparisons are already in flight.

## Live Grok runs

A weekday scan of the public demo watchlist (`AAPL`, `MSFT`, `NVDA`, `BTC-USD`, `ETH-USD`) is live. It runs on GitHub Actions, scores the log against public prices, and republishes the [Pages scorecard](https://thinkhalo.github.io/grok-catalyst-lab/). See the [latest runs](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/daily-radar.yml).

The first live run was Dec 5, 2026: five `grok-4.7` calls on AAPL, MSFT, NVDA, BTC-USD, and ETH-USD. Swing calls need three later closes before they are scored, so hit rate and return will fill in over the next few weekday runs.

## Architecture

```mermaid
flowchart TD
  watchlist[Watchlist] --> radar[Catalyst radar]
  recording[Recorded fixture] --> radar
  radar -->|live: Responses API| grok[Grok]
  grok -->|x_search and web_search| radar
  radar --> ideas[Structured trade ideas]
  ideas --> store[(SQLite log)]
  ideas -->|optional| review[Primary reviewer]
  review --> grok
  shadow[Shadow: second Grok model or demo baseline] --> compare[Comparison log]
  review --> compare
  compare --> store
  prices[Price fixture or yfinance] --> score[Paper trade and metrics]
  corpus[Citation corpus] --> score
  store --> score
  score --> report[Markdown or static HTML]
```

| Command | What it does |
| --- | --- |
| `radar scan --fixture` | Replay `grok_catalyst_lab/fixtures/recorded_scan.json` and append the ideas |
| `radar scan` | Call Grok with X search and web search for the watchlist |
| `radar scan --advise` | Also run the primary reviewer and a shadow, and log agreement |
| `lab score` | Paper-trade the log against the bundled synthetic prices and run grounding |
| `lab report` | Write the scorecard as Markdown, or HTML with `--html` |

Useful flags: `--watchlist`, `--as-of`, `--db`, `--recording`, `--async` (shadows off the primary path), `--prices`, `--corpus`.

Entry is the first close after the signal date. A swing call exits three closes later. The benchmark close for each of those dates is the latest benchmark close on or before that date, so a weekend bar is not compared with a later session. On this fixture that is the synthetic `BENCH` series (100 to 103, or 3%). Flat calls abstain and are left out of the hit rate. These windows are eval settings, not a trading policy.

The shadow baseline is a teaching rule: keep a long only when sentiment is at least 0.4 and confidence is at least 0.5, and the mirror of that for shorts. In this fixture it agrees with the scripted reviewer on ACME and DEMO-USD and disagrees on BOLT.

## Tests

```bash
python -m pytest
```

The tests stay offline. They cover JSON parsing, the search-tool request (including the schema-rejection retry), watchlist filtering, shadow agreement, async backpressure, paper-trade math, grounding, consistency, and the fixture CLI from scan through report.

`yfinance` is an optional extra (`pip install yfinance`) for public closes. The tests never download prices.

## Configuration

`.env.example` lists every variable. Values there are empty or public model names.

| Variable | Role |
| --- | --- |
| `XAI_API_KEY` | Required for a live scan. Never commit it. |
| `XAI_MODEL` | Primary Grok model. Default `grok-4.7`. |
| `XAI_SHADOW_MODEL` | Optional second Grok model. Empty uses the demo baseline. |
| `XAI_MAX_TURNS` | Cap on agentic search turns. Default `3`. |
| `XAI_LOOKBACK_DAYS` | How many days of X posts to request. Default `7`. |

## Roadmap

With more Grok access I would:

- Plug the lab into my live trading system so every real call from my primary model and from the Grok shadow is logged, then send myself a weekly scorecard.
- Run more reruns of the same scan so the consistency numbers mean more.
- Use the calibration scores to size positions: shrink or skip calls in a confidence range that does not actually win at that rate.
- Publish an open eval set of X-sourced catalysts that other people can benchmark against.

Also on the list: stricter quote checks than a substring, saving the posts the search tool actually returned so a live scan can be quote-checked without a hand-built corpus, a review queue for ideas below a grounding bar, slippage and a cost assumption on the paper fill, and a calibration chart next to the table.

## License

MIT. See [LICENSE](LICENSE).

## About

Built by Abhishek Chauhan. X [@thoughthalo](https://x.com/thoughthalo). GitHub [@thinkhalo](https://github.com/thinkhalo).
