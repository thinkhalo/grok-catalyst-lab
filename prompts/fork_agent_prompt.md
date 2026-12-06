Paste this into a Grok Build cloud agent on your fork of grok-catalyst-lab, after editing
radar.config.json to your own symbols and X queries. Replace YYYY-MM-DD with a past weekday.

---

Repo: <your fork>, default branch. Read docs/GROK_BUILD_MODE.md and prompts/automation_daily.md.
Run prompts/automation_daily.md with AS_OF fixed to YYYY-MM-DD instead of today: plan the X
searches with `python -m grok_catalyst_lab radar inputs --as-of YYYY-MM-DD --plan`, run each
search_posts_all call exactly as planned and save the raw responses to /tmp/xraw/<SYMBOL>__<page>.json,
build the inputs file with `radar inputs --as-of YYYY-MM-DD --raw /tmp/xraw`, write
data/build_calls/YYYY-MM-DD.json by following `radar build --inputs data/build_inputs/YYYY-MM-DD.json --print-prompt`,
and make `radar build ... --dry-run` print ok and `python -m pytest` pass. Use only the posts in the
inputs file; never invent posts, excerpts, numbers or calls; use flat when the posts do not support
a direction. Open a pull request with only those two files and do not merge it.
