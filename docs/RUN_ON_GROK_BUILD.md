# Running the daily radar on Grok Build automations

Status on 2026-12-26: **not switched on yet.** The repo side is ready and tested. Keep this status
until one scheduled run has opened a pull request that passed checks. The weekday xAI API scan
(`daily-radar`) stays disabled because the xAI account is out of credits and the owner has not
re-enabled it. Scoring does not need that workflow. This page is the setup for moving the daily
calls onto Grok Build automations, so they run on the owner's Grok plan instead of API credits.

## How it fits together

| Step | Who does it | Where |
| --- | --- | --- |
| 1. Read the day's X posts, up to 00:00 US Eastern | Grok Build cloud agent, X `search_posts_all` tool | scheduled automation |
| 2. Save them as `data/build_inputs/<day>.json` | agent runs `radar inputs` | same run |
| 3. Write the calls `data/build_calls/<day>.json` | the agent itself | same run |
| 4. Check grounding and schema, run tests | agent runs `radar build --dry-run` and `pytest` | same run |
| 5. Open a pull request with the two files | agent | same run |
| 6. Check the PR again | `build-pr` workflow | GitHub Actions, no key |
| 7. Merge | owner, or `build-pr` auto-merge if enabled | GitHub |
| 8. Log, score against yfinance, quote-check, republish Pages | `score` workflow | GitHub Actions, no key |

Nothing in this path uses `XAI_API_KEY`. The calls are stored with mode `grok_build` and shown as
their own row on the scorecard, apart from the API backfill and daily rows.

What the repo provides:

- `radar.config.json`: symbols, X queries, lookback window.
- `python -m grok_catalyst_lab radar inputs --as-of DAY --plan`: the exact X search calls to make.
- `python -m grok_catalyst_lab radar inputs --as-of DAY --raw DIR`: builds the inputs file and
  refuses any post at or after the cutoff (checked by `created_at` and by post ID).
- `python -m grok_catalyst_lab radar build ...`: the prompt, the schema, and the checks.
- `prompts/automation_daily.md`: the automation's instructions.
- `.github/workflows/build-pr.yml` and `.github/workflows/score.yml`.

## Setup (owner, about 10 minutes)

1. Open **cursor.com/automations** (or the Agents Window) and create a new automation.
2. **Trigger:** Scheduled, cron `30 13 * * 1-5` (13:30 UTC on weekdays, 7:30 AM US Central in
   winter). Scheduled runs can start late but never early, and the cutoff is 00:00 US Eastern, so
   the time of day does not change which posts are allowed.
3. **Repository:** `thinkhalo/grok-catalyst-lab`, branch `main`. A cron trigger has no repository
   by default, so this must be set or the agent cannot open a pull request.
4. **Prompt:**

   ```
   Follow prompts/automation_daily.md in this repository exactly. AS_OF is today's date in
   America/New_York. Never invent posts, excerpts, numbers or calls. If the X search tool is not
   available, stop without opening a pull request and say so.
   ```

5. **Tools:** keep Pull request creation (on by default). Add an **MCP server** that provides X
   search with a `search_posts_all` tool: X's hosted MCP server, signed in with the owner's X
   account. Memories can stay on or off; the prompt does not need them.
6. **Run as:** Me (a personal account always bills to you).
7. Save and activate.
8. Optional, for a hands-off loop: in the repo settings, add the Actions variable
   `AUTO_MERGE_BUILD_PRS` = `true`. Then a PR that only adds the two data files and passes the
   checks is merged by `build-pr`, which then starts `score`. Without it, merge each PR by hand and
   `score` runs on the push.
9. Optional: once the automation has produced a few days, pause the API workflow with
   `gh workflow disable daily-radar.yml -R thinkhalo/grok-catalyst-lab` so it stops failing on the
   empty API balance.

## Test it once before scheduling

Start a one-off cloud agent on the repo with the same X MCP server attached and this prompt, which
uses a fixed past day so it can be checked against the existing inputs for 2026-11-27:

```
Follow prompts/automation_daily.md in this repository, but use AS_OF = 2026-11-30 instead of
today. Never invent posts, excerpts, numbers or calls. If the X search tool is not available,
stop without opening a pull request and say so.
```

It passes if it opens a PR with `data/build_inputs/2026-11-30.json` and
`data/build_calls/2026-11-30.json` and the `build-pr` check is green.

## What is not verified yet

- Whether an automation can use the X MCP server under the owner's sign-in on this plan. The docs
  say an MCP that relies on personal OAuth works when the automation runs as you, and that a run
  continues without the server's tools if it rejects the credentials. The prompt tells the agent to
  stop in that case, so a failed sign-in produces no PR, not bad data.
- Usage cost. Automations bill as cloud agent usage on the plan. One run is about ten X searches
  and one set of five calls.
- The sample is smaller than the API path: about 45 relevance-ranked posts per symbol, against
  whatever xAI's own search tool picks.

This page will say "running" only after a scheduled run has opened a PR that passed the checks.
