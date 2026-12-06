# Finding: x_search returns posts outside the requested date range

Feedback for xAI on the `x_search` tool in the Responses API. Everything below is re-derived from
this repo's stored scan log by `scripts/repro_x_search_cutoff.py`, with no API call.

A shorter note, with a standalone repro and a bug report you can paste, is in
[x-search-date-filter-bug.md](x-search-date-filter-bug.md).

## Summary

- The docs say `from_date` and `to_date` limit results to posts from 00:00 UTC on `from_date` up
  to, but not including, `to_date` ([X Search docs](https://docs.x.ai/developers/tools/x-search)).
- In 14 dated scans, 531 of 922 posts (57.6%) were written on or
  after 00:00 UTC on `to_date`, so outside the documented window. The 922 dedupes ids inside each
  scan and then adds the scans, so a post in two scans is counted twice (796 different ids). This happened in all 14 scans.
- A live one-day check on 2026-12-06 (grok-4.7, max_turns 3, x_search only) returned 69 posts across
  three windows. All 69 were on or after `to_date` 00:00 UTC. None was inside the documented day.
  Two windows ended in the last minutes of `to_date` US Eastern. One ended in the last minute of
  `to_date` US Pacific. Details are in [x-search-date-filter-bug.md](x-search-date-filter-bug.md).
- In 13 of the 14 scans, the newest returned post was written between 23:00 and 23:59 US Eastern
  on `to_date`. That pattern fits a filter that treats `to_date` as inclusive and counts days in US
  Eastern time, not one that excludes `to_date` in UTC.
- In one scan (as-of 2026-11-12, `to_date` 2026-11-11), 27 of 55 returned posts were written after
  the end of 2026-11-11 even in US Eastern time: from 27 minutes to 2 hours 50 minutes after
  2026-11-12 00:00 ET (05:27 to 07:50 UTC on 2026-11-12). That is about 29 to 32 hours after the
  documented end of the window (2026-11-11 00:00 UTC).
- No post earlier than `from_date` 00:00 UTC was returned.
- For this project the impact was contained. None of the 27 posts was cited, and every one of the
  138 cited posts was dated before the scan's as-of cutoff (as-of 00:00 US Eastern). 14 of the 138
  were written on `to_date` itself, which the docs exclude. Still, anyone backtesting with
  `to_date` as documented would let same-day and next-day posts into a "past" scan.

## How the posts are dated

An X post ID is a Snowflake ID, so its creation time is in the ID:
`(id >> 22) + 1288834974657` milliseconds since the Unix epoch. This needs no API call and does not
depend on the model or the search tool. Example: `2120786255575224337` decodes to
2026-11-12 07:50:20 UTC.

## Request parameters

Every scan was one call to `POST https://api.x.ai/v1/responses`:

| Setting | Value |
| --- | --- |
| model | `grok-4.7` |
| tools | `[{"type": "x_search", "from_date": "<as_of minus 7 days>", "to_date": "<as_of minus 1 day>"}]` |
| web_search | off (not in `tools`) |
| max_turns | 3 (`extra_body`) |
| output | JSON schema (`text.format`) |
| prompt | asked for posts before the as-of date only, keyword and semantic search only, no thread or reply fetch |

The code is `_search_tools` in `grok_catalyst_lab/xai_client.py` and `_strict_window` in
`grok_catalyst_lab/radar.py`. "Returned posts" are the X status URLs in the response's
`citations` list, deduplicated per scan. Usage per scan (`x_search_calls`, `x_posts_fetched`) is in
the `scans` table of `data/calls.db`.

## Per-scan counts

`<from (UTC)>` counts posts before `from_date` 00:00 UTC. `>= to (UTC)` counts posts on or after
`to_date` 00:00 UTC, which the docs exclude. `> end (ET)` counts posts after the end of `to_date`
in US Eastern time.

| as_of | from_date | to_date | x_search calls | returned | cited | < from (UTC) | >= to (UTC) | > end (ET) | newest returned (ET) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-09 | 2026-11-02 | 2026-11-08 | 22 | 84 | 9 | 0 | 50 | 0 | 2026-11-08 23:59:37 |
| 2026-11-10 | 2026-11-03 | 2026-11-09 | 17 | 68 | 14 | 0 | 40 | 0 | 2026-11-09 23:55:12 |
| 2026-11-11 | 2026-11-04 | 2026-11-10 | 14 | 60 | 0 | 0 | 36 | 0 | 2026-11-10 23:59:04 |
| 2026-11-12 | 2026-11-05 | 2026-11-11 | 17 | 55 | 0 | 0 | 30 | 27 | 2026-11-12 02:50:20 |
| 2026-11-13 | 2026-11-06 | 2026-11-12 | 19 | 72 | 17 | 0 | 55 | 0 | 2026-11-12 23:58:54 |
| 2026-11-16 | 2026-11-09 | 2026-11-15 | 11 | 47 | 9 | 0 | 22 | 0 | 2026-11-15 23:57:58 |
| 2026-11-17 | 2026-11-10 | 2026-11-16 | 14 | 52 | 0 | 0 | 24 | 0 | 2026-11-16 23:59:26 |
| 2026-11-18 | 2026-11-11 | 2026-11-17 | 26 | 79 | 9 | 0 | 39 | 0 | 2026-11-17 23:56:50 |
| 2026-11-19 | 2026-11-12 | 2026-11-18 | 16 | 62 | 13 | 0 | 37 | 0 | 2026-11-18 23:58:37 |
| 2026-11-20 | 2026-11-13 | 2026-11-19 | 18 | 79 | 14 | 0 | 43 | 0 | 2026-11-19 23:59:49 |
| 2026-11-23 | 2026-11-16 | 2026-11-22 | 14 | 59 | 18 | 0 | 34 | 0 | 2026-11-22 23:58:34 |
| 2026-11-24 | 2026-11-17 | 2026-11-23 | 27 | 81 | 14 | 0 | 49 | 0 | 2026-11-23 23:59:16 |
| 2026-11-25 | 2026-11-18 | 2026-11-24 | 16 | 53 | 9 | 0 | 28 | 0 | 2026-11-24 23:59:53 |
| 2026-11-26 | 2026-11-19 | 2026-11-25 | 16 | 71 | 12 | 0 | 44 | 0 | 2026-11-25 23:59:00 |
| total | | | | 922 | 138 | 0 | 531 | 27 | |

## The 27 posts after the end of `to_date` in US Eastern time

All from the scan with as-of 2026-11-12, `from_date` 2026-11-05, `to_date` 2026-11-11. None was cited.

| post ID | written (UTC, from the ID) | after 2026-11-12 00:00 ET | after documented end (2026-11-11 00:00 UTC) |
| --- | --- | --- | --- |
| 2120750330300244144 | 2026-11-12 05:27:35 | 0:27:35 | 1 day, 5:27:35 |
| 2120754472116732135 | 2026-11-12 05:44:02 | 0:44:02 | 1 day, 5:44:02 |
| 2120755879377346627 | 2026-11-12 05:49:38 | 0:49:38 | 1 day, 5:49:38 |
| 2120757902814372150 | 2026-11-12 05:57:40 | 0:57:40 | 1 day, 5:57:40 |
| 2120758492722266276 | 2026-11-12 06:00:01 | 1:00:01 | 1 day, 6:00:01 |
| 2120762632231666128 | 2026-11-12 06:16:28 | 1:16:28 | 1 day, 6:16:28 |
| 2120762771574767836 | 2026-11-12 06:17:01 | 1:17:01 | 1 day, 6:17:01 |
| 2120765136071729557 | 2026-11-12 06:26:25 | 1:26:25 | 1 day, 6:26:25 |
| 2120765294339871147 | 2026-11-12 06:27:02 | 1:27:02 | 1 day, 6:27:02 |
| 2120767109131366754 | 2026-11-12 06:34:15 | 1:34:15 | 1 day, 6:34:15 |
| 2120767789430387131 | 2026-11-12 06:36:57 | 1:36:57 | 1 day, 6:36:57 |
| 2120768453489393728 | 2026-11-12 06:39:35 | 1:39:35 | 1 day, 6:39:35 |
| 2120769471921185240 | 2026-11-12 06:43:38 | 1:43:38 | 1 day, 6:43:38 |
| 2120770375650820535 | 2026-11-12 06:47:14 | 1:47:14 | 1 day, 6:47:14 |
| 2120770608384663699 | 2026-11-12 06:48:09 | 1:48:09 | 1 day, 6:48:09 |
| 2120772081529004093 | 2026-11-12 06:54:00 | 1:54:00 | 1 day, 6:54:00 |
| 2120772207680848184 | 2026-11-12 06:54:31 | 1:54:31 | 1 day, 6:54:31 |
| 2120772913691558238 | 2026-11-12 06:57:19 | 1:57:19 | 1 day, 6:57:19 |
| 2120773790129180862 | 2026-11-12 07:00:48 | 2:00:48 | 1 day, 7:00:48 |
| 2120774629694534052 | 2026-11-12 07:04:08 | 2:04:08 | 1 day, 7:04:08 |
| 2120775098986611090 | 2026-11-12 07:06:00 | 2:06:00 | 1 day, 7:06:00 |
| 2120780383230767410 | 2026-11-12 07:27:00 | 2:27:00 | 1 day, 7:27:00 |
| 2120780864049012851 | 2026-11-12 07:28:54 | 2:28:54 | 1 day, 7:28:54 |
| 2120781141774922063 | 2026-11-12 07:30:01 | 2:30:01 | 1 day, 7:30:01 |
| 2120784650553438263 | 2026-11-12 07:43:57 | 2:43:57 | 1 day, 7:43:57 |
| 2120785041269957052 | 2026-11-12 07:45:30 | 2:45:30 | 1 day, 7:45:30 |
| 2120786255575224337 | 2026-11-12 07:50:20 | 2:50:20 | 1 day, 7:50:20 |

## What the data does not show

- The response gives URLs, not which internal function found each post. The docs say thread
  fetches do not apply the date parameters. The prompt told the model not to fetch threads, but the
  log cannot prove it never did. Thread fetches could explain the 27 posts in the 2026-11-12 scan,
  which arrive as a cluster. They are a less likely explanation for the posts on `to_date` itself,
  which show up in every scan and stop just before midnight US Eastern each time.
- This is 14 scans from one account and one model, over 2026-11-02 to 2026-11-25. Other models or
  dates may behave differently.

## Suggested fix

1. Make the filter match the docs: `[from_date 00:00 UTC, to_date 00:00 UTC)`. Or, if inclusive,
   Eastern-time days are intended, change the docs to say so.
2. Apply the date range to thread fetches as well, or offer a flag that does, so a dated search
   cannot be widened by the model's own tool choices.
3. Accept a full timestamp (for example `to_datetime` in RFC 3339) so callers can set an exact
   cutoff.
4. Return the tool name and the post's `created_at` with each citation, so callers can audit
   results without decoding IDs.

## Reproduce

Offline, from the stored log (no API key, no network):

```bash
python scripts/repro_x_search_cutoff.py          # table and the late posts
python scripts/repro_x_search_cutoff.py --json   # the same, as JSON
```

Live, optional. It sends one request with a one-day window (`from_date` DAY, `to_date` DAY + 1) and
dates every returned post. It runs only when `XAI_API_KEY` is set and the account has credits:

```bash
XAI_API_KEY=... python scripts/repro_x_search_cutoff.py --live 2026-11-11
```

A live one-day check was run on 2026-12-06 with `scripts/repro_x_search_date_filter.py` (grok-4.7, max_turns 3, x_search only, the script's Bitcoin prompt), about 2:44 PM US Central. Three windows, 69 posts, all on or after `to_date` 00:00 UTC, none inside the documented UTC day. The write-up, including cost and the per-window times, is in [x-search-date-filter-bug.md](x-search-date-filter-bug.md). `--save-raw PATH` on that script writes the request and response JSON. The key is read from `XAI_API_KEY` and is not stored in the script.
