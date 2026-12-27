# Changelog

## 0.2.0

Eval-lab packaging for the public scorecard. This is not a production trading system.

- Score the 6 Dec daily calls and keep live pending at 0 on the branch scorecard.
- Add a weekday score-only workflow that needs no xAI key.
- Show last collection time, last score time, and a stale banner when the published score is older than two US equity sessions. The published page also rechecks that age when a visitor opens it.
- Add the advice disclaimer, `SECURITY.md`, and cited-post takedown list. A later score keeps a lookahead exclusion and an unavailable finding after the cited locator is dropped.
- Split equity and crypto results, state that paper fills omit costs and slippage, and show overlap and ticker concentration.
- Report rerun consistency as not measured, with the credit and automation blocker named. A partial rerun sample stays unpublished until every planned day is saved.
- Lock the stored flat-call abstain contract: the flat stays out of hit rate, Brier, and average return.
- Pin `openai`, `pytest`, `pytest-cov`, and `yfinance`. Add Dependabot for pip and GitHub Actions.
- Fail CI under 85% line coverage of `grok_catalyst_lab`.
- Keep default pytest offline and add a separate live-contracts gate for yfinance scoring and public oEmbed. The `dev` extra includes the pinned yfinance package those offline contract tests import.
- Document the scorecard database path `data/calls.db` beside the CLI default `.lab/calls.db`.
