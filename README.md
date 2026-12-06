# Grok Catalyst Lab

A small, standalone Python project that uses **Grok** (xAI) as the primary model for a catalyst radar, then scores every call in a local quality lab.

It does not place orders, and it does not read an account. Fixture mode runs with no API key. Live mode needs only `XAI_API_KEY`.

Suggested public repository name: **`grok-catalyst-lab`**.

## What the two parts do

**X Catalyst Radar.** For a watchlist you choose, Grok searches recent X posts and the web, extracts catalysts (earnings chatter, guidance, regulatory news, large on-chain moves, unusual hype), and returns a structured trade idea: ticker, direction, thesis, cited sources, sentiment, confidence, and horizon. The default watchlist is a few widely followed symbols (`AAPL`, `MSFT`, `NVDA`, `BTC-USD`, `ETH-USD`). That list is not a portfolio.

**Trade-Call Quality Lab.** Every idea is appended to a local SQLite log. The lab paper-trades it against a price series, then reports:

- hit rate
- average return versus a simple buy-and-hold benchmark
- calibration (does confidence match outcomes?) and a Brier score
- consistency (the same inputs should produce the same call on a rerun)
- grounding (does each cited post exist, and does the thesis quote it?)

An optional second pass can ask Grok to confirm or pass each idea while a shadow reviewer runs beside it. The lab still scores the radar call. The shadow only shows up in the agreement line.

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

Live calls use the xAI Responses API at `https://api.x.ai/v1` with the `x_search` and `web_search` tools, a JSON schema built from the idea dataclass, and the citation URLs on the response. If the API rejects the schema format, the client retries once with the schema written into the prompt and search still enabled. Other errors are not retried, so a failed search is not billed twice.

The optional reviewer sends the same idea prompt to the primary model and to a shadow. Blocking mode waits for both. Async mode returns the primary advice immediately, runs the shadow on a background thread, and skips the shadow when too many comparisons are already in flight. Agreement, the confidence gap, latency, and errors are stored next to the call.

## Quickstart

From this directory (in this repository: `showcase/grok-catalyst-lab`):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Offline. No key. Logs the invented fixture, then scores it.
python -m grok_catalyst_lab radar scan --fixture --advise
python -m grok_catalyst_lab lab score
python -m grok_catalyst_lab lab report --out examples/sample_report.md

# Repeat the scan before scoring if you want the consistency metric.
# The checked-in sample report was produced by scanning the fixture twice.

# Live radar. Copy .env.example to .env and set XAI_API_KEY.
python -m grok_catalyst_lab radar scan
python -m grok_catalyst_lab radar scan --advise
python -m grok_catalyst_lab lab score --source yfinance --start 2026-01-01 --end 2026-04-01
```

`grok-catalyst radar scan` is the same entry point after `pip install -e .`.

| Command | What it does |
| --- | --- |
| `radar scan --fixture` | Replay `grok_catalyst_lab/fixtures/recorded_scan.json` and append the ideas |
| `radar scan` | Call Grok with X search and web search for the watchlist |
| `radar scan --advise` | Also run the primary reviewer and a shadow, and log agreement |
| `lab score` | Paper-trade the log against the bundled synthetic prices and run grounding |
| `lab report` | Write the scorecard as Markdown, or HTML with `--html` |

Useful flags: `--watchlist`, `--as-of`, `--db`, `--recording`, `--async` (shadows off the primary path), `--prices`, `--corpus`.

## Fixture data

The recorded scan, citation corpus, and price file use invented names (`ACME`, `BOLT`, `DEMO-USD`) and invented posts on `example.test`. Closes are round numbers. Nothing in those files is a real post, a real print, or an account.

The bundled sample was logged **twice** so the consistency section has a rerun to compare. Rates match a single pass; counts are doubled.

| Call | What the fixture is checking |
| --- | --- |
| ACME long, confidence 0.82 | Excerpt is in the demo post, including the "15 percent" figure. Price 100 to 110. |
| BOLT short, confidence 0.66 | One citation is real in the corpus. A second id is missing. Price 50 to 40, so the short wins. |
| DEMO-USD long, confidence 0.35 | The quote is not in the post, and the thesis says "80%", which the post never says. Price 30 to 27. |

Entry is the first close after the signal date. A swing call exits three closes later. The benchmark close for each of those dates is the latest benchmark close on or before that date, so a weekend bar is not compared with a later session. On this fixture that is the synthetic `BENCH` series (100 to 103, or 3%). Flat calls abstain and are left out of the hit rate. These windows are eval settings, not a trading policy.

The shadow baseline is a teaching rule: keep a long only when sentiment is at least 0.4 and confidence is at least 0.5, and the mirror of that for shorts. In this fixture it agrees with the scripted reviewer on ACME and DEMO-USD and disagrees on BOLT.

## Sample report

Regenerate it with the two `radar scan --fixture --advise` commands, then `lab score`, then `lab report`. The checked-in copy is `examples/sample_report.md` (and `examples/sample_report.html`).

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

| bin | calls | mean confidence | hit rate | gap |
| --- | ---: | ---: | ---: | ---: |
| low | 2 | 0.350 | 0.00% | 0.350 |
| mid | 2 | 0.660 | 100.00% | 0.340 |
| high | 2 | 0.820 | 100.00% | 0.180 |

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

## Per ticker

| ticker | calls | scored | hits | avg return | avg excess |
| --- | ---: | ---: | ---: | ---: | ---: |
| ACME | 2 | 2 | 2 | 10.00% | 7.00% |
| BOLT | 2 | 2 | 2 | 20.00% | 17.00% |
| DEMO-USD | 2 | 2 | 0 | -10.00% | -13.00% |
```

The full file also lists each grounding failure (missing id, excerpt not in the source, unsupported `80%`).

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

- Stricter quote checks than a substring, including numbers written as words
- Save the posts the search tool actually returned, so a live scan can be quote-checked without a hand-built corpus
- A review queue for ideas below a grounding bar
- Slippage and a cost assumption on the paper fill
- A calibration chart next to the table
- Treat abstentions as their own coverage metric
- Schedule a scan and diff it against the previous decision hash

## License

This folder is MIT. See [LICENSE](LICENSE).
