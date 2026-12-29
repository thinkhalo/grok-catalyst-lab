# Grok Catalyst Lab

[![tests](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/tests.yml/badge.svg)](https://github.com/thinkhalo/grok-catalyst-lab/actions/workflows/tests.yml)
[![MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Grok Catalyst Lab uses Grok's live X and web search to turn posts about a watchlist into structured trade ideas with cited sources, then a local quality lab paper-trades every call and scores it: hit rate, return versus buy and hold, calibration, rerun consistency, and whether the cited posts actually say what the model claims.

Not investment advice. This lab does not place orders and does not read an account. It scores research and eval calls on synthetic or public demo data. It is not a performance claim for a live book. It is not a trading-signal service.

Fixture mode runs with no API key. Live mode needs only `XAI_API_KEY`.

[See the scorecard](https://thinkhalo.github.io/grok-catalyst-lab/). For new calls, check **Last successful collection**. The score date can move ahead while collection is paused. The stale banner tracks scoring only.

Status, 2026-12-28: 75 live API calls are logged. The 6 Dec daily calls are scored, so live pending is 0. The xAI API account is out of credits, so the weekday API scan is failing until it is topped up. A second path, a Grok Build agent writing calls from saved X posts, has its first day scored, and its daily automation is ready but not switched on.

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
| Scored directional calls | 35 |
| Pending | 0 |
| Hit rate | 40.00% (14 of 35, 95% interval 25.55% to 56.43%) |
| Average call return | -0.36% |
| Average SPY return, same windows | 0.60% |
| Average excess return | -0.96% |
| Brier score | 0.230 |
| Excerpts found in the real post text | 116 of 140 (82.86%) |
| Percent figures in a thesis not found in a cited post | 8 |
| Cited posts dated after their cutoff | 0 of 138 |
| xAI spend, 14 backfill scans | $9.42 |

What I read from it:

- On 35 calls the hit rate is below a coin flip and the average call lost to SPY. The interval is wide enough that this is not proof Grok is bad here, and not proof it is good. The sample is small and is not proof of edge.
- The calls are not independent. Each swing call is held three closes, so calls on neighboring days overlap, and 12 of the 35 are NVDA.
- By ticker: NVDA 8 hits of 12, MSFT 3 of 7, BTC-USD 3 of 5, AAPL 0 of 4, ETH-USD 0 of 7.
- Equity and crypto are reported separately. Equity (AAPL, MSFT, NVDA): 23 scored, hit rate 47.83% (11 of 23), average return 0.21%. Crypto (BTC-USD, ETH-USD): 12 scored, hit rate 25.00% (3 of 12), average return -1.45%. The benchmark is SPY for every symbol. Crypto trades weekends while SPY does not, and the paper fill uses the latest SPY close on or before the asset date.
- Paper fills use daily closes. They ignore commissions, spread, borrow, funding, and slippage. They are not a live-book P&L. A hit is the sign of the paper return over the eval window, not a filled order.
- Swing calls are held three closes, so calls on neighboring days overlap. Equal-weight hit rate still treats each scored call as one row. The 95% interval is a simple interval on call rows, not an independence-adjusted trading confidence interval. Overlap stats follow the same split as backfill, daily API, and Grok Build. NVDA is 12 of 35 scored calls (34.29%).
- Grok went flat on 40 of 75 calls. It said "no trade" more often than it picked a side.
- About one in six quotes in a thesis does not appear in the cited post, and 8 theses state a percent that no cited post contains. That is the failure the lab was built to catch, and on real calls it shows up.
- Backfill covers 2026-11-09 to 2026-11-26, 14 of the planned weekdays. The next three scans (2026-11-27, 11-30 and 12-01) failed with HTTP 403 and the message "your team has either used all available credits or reached its monthly spending limit". That is the xAI account, not the code, so retrying cannot fix it. The backfill now recognizes that error, stops straight away with a clear message, and keeps every day already saved. Other errors (timeouts, 429, 5xx) are retried with waits of 20, 60 and 120 seconds, and a day that still fails does not stop the others. Dates already logged are skipped, so rerunning the workflow after the account is topped up fills in the gap.
- Rerun consistency is not measured. API reruns need xAI credits, and Grok Build daily automation is not switched on. A partial rerun sample is not published as a consistency rate. The sample plan is in [docs/RERUN_CONSISTENCY.md](docs/RERUN_CONSISTENCY.md). Consistency is an eval metric, not trading reliability and not a reason to size a position.

### How the backfill avoided lookahead

Each backfill scan ran with its own as-of date:

1. X search was limited with `from_date` and `to_date` to the seven days before the as-of date. I end the window the day before, because in my tests `to_date` was inclusive and counted days in US Eastern time, which does not match the docs.
2. Web search was turned off for backfill, because it has no date filter. The daily scan still uses both X and web search, so the daily row is a different setup and the scorecard keeps the two rows apart.
3. The prompt states the as-of date and says to use only information before it, and not to open threads or replies, which can be dated later.
4. After the fact, every cited post is dated from its X post ID (the ID encodes the post time) and compared with the cutoff. 138 of 138 cited posts were before it. The search tool itself returned 27 of 935 posts dated after the cutoff, so the date filter alone was not clean. None of those were cited, and a call that cited one would be excluded from scoring.
5. What I cannot control: the model's own memory. Grok may know what happened after an as-of date. Nothing in the API stops that, so treat the backfill as strict about the data it was handed, not as a guarantee about what the model knew.

### How the quote check works on live calls

The xAI API returns the URLs of the posts it read, not their text. When a call is scored with `--verify-posts`, the text of each cited post is fetched from X's public embed endpoint, and the model's excerpt must appear in it, ignoring punctuation, spacing and emoji. Scoring keeps that oEmbed text in memory. Only the pass or fail result is stored. Grok Build input files may store public post text as research input for offline citation checks, not as a quote feed. A quote that skips a sentence without marking it counts as a failure, so the 82.86% is a strict number.

If a cited post is deleted or not public, grounding marks it unavailable and leaves it out of the support-rate denominator. To ask that a cited post ID be dropped from published excerpts or results, open a private report as described in [SECURITY.md](SECURITY.md). The maintainer adds that post ID to `data/takedowns.json`. The lab does not republish the post body. The next scorecard rebuild drops that post ID and its excerpt from published excerpts and results, marks the citation unavailable, and leaves it out of the support-rate denominator.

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

Not investment advice. This lab does not place orders and does not read an account. It scores research and eval calls on synthetic or public demo data. It is not a performance claim for a live book.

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

# Offline. Creates every input it needs and writes to a disposable directory.
OUT="$(mktemp -d)"
python -m grok_catalyst_lab radar scan --fixture --advise --db "$OUT/fixture.db"
# Optional second fixture pass. Repeating the scan doubles counts and keeps the same rates.
python -m grok_catalyst_lab radar scan --fixture --advise --db "$OUT/fixture.db"
python -m grok_catalyst_lab lab score --db "$OUT/fixture.db"
python -m grok_catalyst_lab lab report --db "$OUT/fixture.db" --out "$OUT/sample_report.md"
python -m grok_catalyst_lab lab report --db "$OUT/fixture.db" --html --out "$OUT/sample_report.html"
```

Python 3.11 or newer. `pip install -e ".[dev]"` installs pytest and the pinned yfinance package used by the offline price-contract tests. `pip install -e ".[prices]"` installs yfinance for public closes. The fixture path still runs with neither an xAI key nor a price download.

The CLI default database is `.lab/calls.db`. The published scorecard, `scripts/score_live.sh`, and the workflows use `data/calls.db`. Pass `--db` so those two paths stay distinct.

After `pip install -e .`, `grok-catalyst radar scan --fixture` is the same command.

Live mode. Copy `.env.example` to `.env` and set `XAI_API_KEY`. A live scan spends xAI credits and is optional:

```bash
python -m grok_catalyst_lab radar scan --db data/calls.db
python -m grok_catalyst_lab radar scan --advise --db data/calls.db
python -m grok_catalyst_lab lab score --db data/calls.db --source yfinance --start 2026-01-01 --end 2026-04-01
```

## How Grok is used

Live scans call the xAI Responses API (`POST https://api.x.ai/v1/responses`) with the server-side `x_search` and `web_search` tools. The default model is `grok-4.7`. Ideas come back as structured JSON, using a schema built from the idea dataclass, along with citation URLs from the response. If the API rejects the schema format, the client retries once with the schema written into the prompt and search still enabled. Other errors are not retried, so a failed search is not billed twice. Search is capped at 3 agentic turns by default, and the X lookback is 7 days.

`radar scan --advise` sends each idea through an optional second pass: a Grok reviewer plus a shadow. The shadow is a second Grok model when `XAI_SHADOW_MODEL` is set, otherwise a simple local baseline. The lab still scores the radar call. The shadow only shows up in the agreement line. Blocking mode waits for both. Async mode (`--async`) returns the primary advice immediately, runs the shadow on a background thread, and skips the shadow when too many comparisons are already in flight.

## Live Grok runs

The weekday xAI API scan is off. `daily-radar.yml` stays `disabled_manually` because the xAI account is out of credits and the owner has not re-enabled it. Scoring does not need that workflow.

- `score-weekday.yml` runs every weekday at 22:00 UTC and on `workflow_dispatch`. It scores pending calls with yfinance, quote-checks cited posts, and republishes the [Pages scorecard](https://thinkhalo.github.io/grok-catalyst-lab/). It needs no xAI key and makes no xAI call. The scorecard commit lands on `main` through a pull request after the required `test` check passes.
- `score.yml` logs new Grok Build call files, scores, and republishes. It also needs no xAI key.
- `backfill.yml` is a manual run (`workflow_dispatch`) that scans past weekdays with a strict as-of date, so the scorecard has real scored calls instead of waiting weeks. It skips dates already logged. It needs `XAI_API_KEY`. Details on lookahead are under [Live results](#live-results).

A rerun is a second scan of a day that already has one, with the same as-of date, window and rules. Reruns are kept out of the hit rate so no call is counted twice. They only feed the rerun consistency line, which compares the direction (long, short or flat) of each ticker across the repeated scans. Wording is not compared, because two runs never phrase a thesis the same way.

Both end by running `scripts/score_live.sh`, which scores `data/calls.db` with yfinance, checks the cited posts, and writes `docs/index.html`. It also builds the invented fixture database so the page shows the fixture section next to the live one.

The 6 Dec daily calls are scored. Live pending is 0. Swing calls are entered at the first close after the as-of date and scored three closes after that entry, so a call needs four closes in total. Until then the scorecard shows "pending, scored after 3 closes" with the date it should score, rather than a blank.

Commands for the same flow (the Grok Build path is `radar build`, see above):

Optional live workflow. These commands spend credits or download public prices. They are separate from the offline example above. Do not run them to reproduce the fixture report.

```bash
python -m grok_catalyst_lab radar backfill --from 2026-11-09 --to 2026-12-01 --db data/calls.db
python -m grok_catalyst_lab radar backfill --rerun --from 2026-11-09 --to 2026-12-04 --max-scans 6 --db data/calls.db
python -m grok_catalyst_lab lab score --db data/calls.db --source yfinance --start 2026-10-01 --end 2026-12-06 --verify-posts
# Build the fixture section from its own scored database, then write a disposable page.
LIVE_OUT="$(mktemp -d)"
python -m grok_catalyst_lab radar scan --fixture --advise --db "$LIVE_OUT/fixture.db"
python -m grok_catalyst_lab radar scan --fixture --advise --db "$LIVE_OUT/fixture.db"
python -m grok_catalyst_lab lab score --db "$LIVE_OUT/fixture.db"
python -m grok_catalyst_lab lab report --db data/calls.db --fixture-db "$LIVE_OUT/fixture.db" --html --out "$LIVE_OUT/index.html"
```

## Findings and open eval

- [x_search date filter finding](docs/FINDINGS_x_search_date_filter.md): in 14 dated backfill scans, 531 of 922 returned posts were written on or after the documented end of the window (`to_date` 00:00 UTC), and in one scan 27 posts were written up to 2 hours 50 minutes after the end of `to_date` even in US Eastern time. None was cited. `scripts/repro_x_search_cutoff.py` re-derives every number from the stored log with no API call.
- [Open grounding eval](docs/GROUNDING_EVAL.md): `python -m grok_catalyst_lab eval grounding --input answers.json` grades any model's X-grounded answers (are the quotes really in the cited posts, are the percent figures supported). The published dataset has the 140 excerpts grok-4.7 cited, labeled. Baseline: 116 of 140 found in the post (82.86%), 8 unsupported percent figures in 6 answers.

## Grok Build mode

The xAI API needs credits for every scan, and the account ran out partway through the backfill. Grok also ships its own agent platform, Grok Build, that comes with my plan. So I added a second way in: a Grok Build agent reads a saved file of X posts, writes the calls, and the lab checks them the same way it checks the API's.

- `data/build_inputs/2026-11-27.json` has 224 X posts for the five watchlist symbols, all written before 2026-11-27 00:00 US Eastern (the same cutoff the API backfill uses). They were pulled with a read-only X full-archive search, and each post was checked against the cutoff by its timestamp and by the time encoded in its post ID. That file is research input for offline citation checks. It is not a quote feed and it is not investment advice.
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
   - **xAI API:** add an `XAI_API_KEY` repo secret. `daily-radar` scans each weekday, `backfill` fills past days.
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

`yfinance` is an optional extra (`pip install -e ".[prices]"`) for public closes. Default pytest stays offline and never downloads prices. The optional `live-contracts` workflow is a separate named gate for live yfinance scoring and one public oEmbed fetch. CI installs the pinned `requirements.txt` set and fails under 85% line coverage of `grok_catalyst_lab`.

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

Also on the list: a review queue for ideas below a grounding bar, slippage and a cost assumption on the paper fill, and a calibration chart next to the table.

## License

MIT. See [LICENSE](LICENSE).

## About

Built by Abhishek Chauhan. X [@thoughthalo](https://x.com/thoughthalo). GitHub [@thinkhalo](https://github.com/thinkhalo).
