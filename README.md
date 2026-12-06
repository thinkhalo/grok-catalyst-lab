# Grok Catalyst Lab

[![tests](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/tests.yml/badge.svg)](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/tests.yml)
[![MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![scorecard](https://img.shields.io/badge/scorecard-GitHub%20Pages-blue)](https://thinkhalo.github.io/grok-catalyst-lab/)

![Live scorecard](docs/scorecard.png)

Grok Catalyst Lab uses Grok's live X and web search to turn posts about a watchlist into structured trade ideas with cited sources, then a local quality lab paper-trades every call and scores it: hit rate, return versus buy and hold, calibration, rerun consistency, and whether the cited posts actually say what the model claims.

It does not place orders, and it does not read an account. Fixture mode runs with no API key. Live mode needs only `XAI_API_KEY`.

[See the scorecard](https://thinkhalo.github.io/grok-catalyst-lab/)

## Quickstart

About five minutes. Python 3.11 or newer.

```bash
git clone https://github.com/thinkhalo/grok-catalyst-lab.git
cd grok-catalyst-lab
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and set `XAI_API_KEY` to your xAI key. The other lines can stay as they are.

One live scan of the demo watchlist (AAPL, MSFT, NVDA, BTC-USD, ETH-USD). This calls the API and spends credits. The `--db` flag writes the scan into `data/calls.db`, which is the log the scorecard script reads:

```bash
python -m grok_catalyst_lab radar scan --db data/calls.db
```

The published scorecard is [here](https://thinkhalo.github.io/grok-catalyst-lab/). To rebuild the page from the log you just wrote:

```bash
pip install yfinance
bash scripts/score_live.sh
```

Then open `docs/index.html`. A scan from today stays pending until three closes after the entry.

No key yet? Use the offline path in [Try it in 60 seconds](#try-it-in-60-seconds).

On a fork, add one Actions secret named `XAI_API_KEY` and turn Actions on. Daily radar and backfill use that secret and nothing else. If it is missing, they skip the scan instead of failing. Tests and the score workflow need no key. Turn on GitHub Pages from the default branch, folder `/docs`, if you want your own scorecard URL. A scheduled workflow stays off until Actions is enabled on the fork.

Status, 2026-12-05: 75 live API calls are logged and scored (Nov 9 to 26). The xAI API account is out of credits, so the weekday API scan is failing until it is topped up. A second path, a Grok Build agent writing calls from saved X posts, has its first day scored, and its daily automation is ready but not switched on.

## Why I built this

I run a personal trading system and I'm adding Grok to it as a shadow model next to my primary model. I wanted real numbers on when Grok beats it, not a gut feel. My day job is leading QA and test engineering (Sr Director, QA and Innovation Engineering), so evaluating model output is what I do all day.

## Why Grok

Live X search is the point. Catalysts show up on X first. The radar asks Grok to find those posts and turn them into trade ideas with citations. The lab then measures two things I care about: how early the idea would have been useful, and how often Grok invents a source or puts a number in the thesis that the cited post never said.

## Live results

These are real `grok-4.7` calls on the public demo watchlist (AAPL, MSFT, NVDA, BTC-USD, ETH-USD), scored against yfinance closes. The numbers are small and not good. I am leaving them as they are.

| Metric | Live result |
| --- | --- |
| Calls logged | 75 (70 backfill, 5 daily) |
| Abstains (flat) | 40 |
| Scored directional calls | 31 |
| Pending | 4, scored after 3 closes (about 2026-12-10) |
| Hit rate | 35.48% (11 of 31, 95% interval 21.12% to 53.05%) |
| Average call return | -0.68% |
| Average SPY return, same windows | 0.99% |
| Average excess return | -1.67% |
| Brier score | 0.236 |
| Excerpts found in the real post text | 116 of 140 (82.86%) |
| Percent figures in a thesis not found in a cited post | 8 |
| Cited posts dated after their cutoff | 0 of 138 |
| xAI spend, 14 backfill scans | $9.42 |

What I read from it:

- On 31 calls the hit rate is below a coin flip and the average call lost to SPY. The interval is wide enough that this is not proof Grok is bad here, and not proof it is good.
- The calls are not independent. Each swing call is held three closes, so calls on neighboring days overlap, and 11 of the 31 are NVDA.
- By ticker: NVDA 7 hits of 11, MSFT 2 of 6, BTC-USD 2 of 4, AAPL 0 of 4, ETH-USD 0 of 6.
- Grok went flat on 40 of 75 calls. It said "no trade" more often than it picked a side.
- About one in six quotes in a thesis does not appear in the cited post, and 8 theses state a percent that no cited post contains. That is the failure the lab was built to catch, and on real calls it shows up.
- Backfill covers 2026-11-09 to 2026-11-26, 14 of the planned weekdays. The next three scans (2026-11-27, 11-30 and 12-01) failed with HTTP 403 and the message "your team has either used all available credits or reached its monthly spending limit". That is the xAI account, not the code, so retrying cannot fix it. The backfill now recognizes that error, stops straight away with a clear message, and keeps every day already saved. Other errors (timeouts, 429, 5xx) are retried with waits of 20, 60 and 120 seconds, and a day that still fails does not stop the others. Dates already logged are skipped, so rerunning the workflow after the account is topped up fills in the gap.
- Rerun consistency is not measured yet. It needs repeat scans of the same day, which the same credit limit blocked. The workflow has a `rerun_days` input for it, described below.

### How the backfill avoided lookahead

Each backfill scan ran with its own as-of date:

1. X search was limited with `from_date` and `to_date` to the seven days before the as-of date. I end the window the day before, because in my tests `to_date` was inclusive and counted days in US Eastern time, which does not match the docs.
2. Web search was turned off for backfill, because it has no date filter. The daily scan still uses both X and web search, so the daily row is a different setup and the scorecard keeps the two rows apart.
3. The prompt states the as-of date and says to use only information before it, and not to open threads or replies, which can be dated later.
4. After the fact, every cited post is dated from its X post ID (the ID encodes the post time) and compared with the cutoff. 138 of 138 cited posts were before it. The search tool itself returned 27 of 935 posts dated after the cutoff, so the date filter alone was not clean. None of those were cited, and a call that cited one would be excluded from scoring.
5. What I cannot control: the model's own memory. Grok may know what happened after an as-of date. Nothing in the API stops that, so treat the backfill as strict about the data it was handed, not as a guarantee about what the model knew.

### How the quote check works on live calls

The xAI API returns the URLs of the posts it read, not their text. When a call is scored with `--verify-posts`, the text of each cited post is fetched from X's public embed endpoint, and the model's excerpt must appear in it, ignoring punctuation, spacing and emoji. Post text is held in memory and not stored in this repository, only the result. A quote that skips a sentence without marking it counts as a failure, so the 82.86% is a strict number.

## Results on the sample data

These figures come from invented fixture data, not a live book and not Grok. The 50% citation support rate is seeded on purpose: the sample includes a missing source, a misquote, and an 80% figure that is not in the cited post, so the grounding checks have something to catch.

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

Two workflows run on GitHub Actions with the `XAI_API_KEY` repo secret, which is never printed:

- `daily-radar.yml` scans the public demo watchlist every weekday, scores the log, and republishes the [Pages scorecard](https://thinkhalo.github.io/grok-catalyst-lab/). See the [latest runs](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/daily-radar.yml).
- `backfill.yml` is a manual run (`workflow_dispatch`) that scans past weekdays with a strict as-of date, so the scorecard has real scored calls instead of waiting weeks. It skips dates already logged. Details on lookahead are under [Live results](#live-results).

A rerun is a second scan of a day that already has one, with the same as-of date, window and rules. Reruns are kept out of the hit rate so no call is counted twice. They only feed the rerun consistency line, which compares the direction (long, short or flat) of each ticker across the repeated scans. Wording is not compared, because two runs never phrase a thesis the same way.

Both end by running `scripts/score_live.sh`, which scores `data/calls.db` with yfinance, checks the cited posts, and writes `docs/index.html`. It also builds the invented fixture database so the page shows the fixture section next to the live one.

The first daily run was Dec 5, 2026, with five calls that are still pending. Swing calls are entered at the first close after the as-of date and scored three closes after that entry, so a call needs four closes in total. Until then the scorecard shows "pending, scored after 3 closes" with the date it should score, rather than a blank.

Commands for the same flow (the Grok Build path is `radar build`, see above):

```bash
python -m grok_catalyst_lab radar backfill --from 2026-11-09 --to 2026-12-01
python -m grok_catalyst_lab radar backfill --rerun --from 2026-11-09 --to 2026-12-04 --max-scans 6
python -m grok_catalyst_lab lab score --source yfinance --start 2026-10-01 --end 2026-12-06 --verify-posts
python -m grok_catalyst_lab lab report --db data/calls.db --fixture-db fixture.db --html --out docs/index.html
```

## Findings and open eval

- [x_search date filter bug](docs/x-search-date-filter-bug.md): what the docs say, what the saved scans show, the workaround, and a one-day repro that reads `XAI_API_KEY` from the environment. The full count table is in [FINDINGS_x_search_date_filter.md](docs/FINDINGS_x_search_date_filter.md). In 14 dated backfill scans, 531 of 922 returned posts (counted once per scan, then summed) were written on or after the documented end of the window (`to_date` 00:00 UTC), and in one scan 27 posts were written up to 2 hours 50 minutes after the end of `to_date` even in US Eastern time. None was cited. `scripts/repro_x_search_cutoff.py` re-derives every number from the stored log with no API call.
- [Open grounding eval](docs/GROUNDING_EVAL.md): `python -m grok_catalyst_lab eval grounding --input answers.json` grades any model's X-grounded answers (are the quotes really in the cited posts, are the percent figures supported). The published dataset has the 140 excerpts grok-4.7 cited, labeled. Baseline: 116 of 140 found in the post (82.86%), 8 unsupported percent figures in 6 answers.

## Grok Build mode

The xAI API needs credits for every scan, and the account ran out partway through the backfill. Grok also ships its own agent platform, Grok Build, that comes with my plan. So I added a second way in: a Grok Build agent reads a saved file of X posts, writes the calls, and the lab checks them the same way it checks the API's.

- `data/build_inputs/2026-11-27.json` has 224 X posts for the five watchlist symbols, all written before 2026-11-27 00:00 US Eastern (the same cutoff the API backfill uses). They were pulled with a read-only X full-archive search, and each post was checked against the cutoff by its timestamp and by the time encoded in its post ID.
- The agent writes `data/build_calls/2026-11-27.json` in the same call schema the live radar returns. `radar build` validates it: one call per symbol, every citation is one of the supplied posts, every excerpt is word for word from that post, every percent figure in a thesis is in a cited post.
- Calls are logged as mode `grok_build`, scored and quote-checked like everything else, and shown as their own row on the scorecard, outside the live totals.
- First result, 2026-11-27: the agent made 2 directional calls out of 5 (NVDA long, ETH-USD short; AAPL, MSFT and BTC-USD flat). Both lost: 0 of 2 hits, average excess return -2.21% versus SPY. 21 of 22 cited excerpts were found in the real post text. One day is not a result, only proof that the path works end to end.
- Running it daily on a Grok Build automation instead of API credits is set up but not switched on. See [docs/RUN_ON_GROK_BUILD.md](docs/RUN_ON_GROK_BUILD.md).

This is one day and five calls, which is a demonstration of the path, not a result. The steps, rules and checks are in [docs/GROK_BUILD_MODE.md](docs/GROK_BUILD_MODE.md). The workflow is `.github/workflows/score.yml`, which needs no xAI key.

## Run your own

The repo is a GitHub template. To run a radar on your own symbols:

1. Click **Use this template** (or fork), then delete `data/calls.db`, `data/build.db`, and the files in `data/build_inputs/` and `data/build_calls/`. Those are my results.
2. Edit `radar.config.json`: your `symbols`, an X search query for each, and the lookback window. Symbols use yfinance names (`AAPL`, `BTC-USD`).
3. Pick a path:
   - **xAI API:** add one repo secret, `XAI_API_KEY`. That is the only secret `daily-radar` and `backfill` read. `daily-radar` scans each weekday, `backfill` fills past days. `tests` and `score` need no key.
   - **Grok Build:** follow [docs/RUN_ON_GROK_BUILD.md](docs/RUN_ON_GROK_BUILD.md). No API key; a cloud agent reads X and writes the calls. For a one-off run on a past day, paste [prompts/fork_agent_prompt.md](prompts/fork_agent_prompt.md) into a Grok Build cloud agent.
4. Turn on GitHub Pages from `main` `/docs` to publish the scorecard.

Every path ends in the same scorer, grounding checks and scorecard, so results from different paths stay comparable and never mix.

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
| `XAI_SHADOW_TIMEOUT` | Seconds to wait for the shadow reviewer. Default `90`. |
| `XAI_MAX_TURNS` | Cap on agentic search turns. Default `3`. |
| `XAI_TIMEOUT` | Seconds to wait for one xAI call. Default `240`. |
| `XAI_LOOKBACK_DAYS` | How many days of X posts to request. Default `7`. |

## Roadmap

With more Grok access I would:

- Plug the lab into my live trading system so every real call from my primary model and from the Grok shadow is logged, then send myself a weekly scorecard.
- Run more reruns of the same scan so the consistency numbers mean more.
- Use the calibration scores to size positions: shrink or skip calls in a confidence range that does not actually win at that rate.
- Publish an open eval set of X-sourced catalysts that other people can benchmark against.

Also on the list: a review queue for ideas below a grounding bar, slippage and a cost assumption on the paper fill, and a calibration chart next to the table.

## License

MIT. See [LICENSE](LICENSE).

## About

Built by Abhishek Chauhan. X [@thoughthalo](https://x.com/thoughthalo). GitHub [@thinkhalo](https://github.com/thinkhalo).
