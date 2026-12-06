#!/usr/bin/env bash
# Score the live log against public closes, quote-check the cited X posts, and rebuild the Pages scorecard.
# Run from the repo root. Needs yfinance. The fixture section is rebuilt from the bundled fixture each time.
set -euo pipefail

FIXTURE_DB="$(mktemp -d)/fixture.db"
python -m grok_catalyst_lab radar scan --fixture --advise --db "$FIXTURE_DB" > /dev/null
python -m grok_catalyst_lab radar scan --fixture --advise --db "$FIXTURE_DB" > /dev/null
python -m grok_catalyst_lab lab score --db "$FIXTURE_DB" > /dev/null

START="$(python -c 'from datetime import date, timedelta; print((date.today() - timedelta(days=150)).isoformat())')"
# End is today in UTC and exclusive, so only finished daily bars are used.
END="$(python -c 'from datetime import datetime, timezone; print(datetime.now(timezone.utc).date().isoformat())')"
python -m grok_catalyst_lab lab score --db data/calls.db --source yfinance --start "$START" --end "$END" --verify-posts

mkdir -p docs
python -m grok_catalyst_lab lab report --db data/calls.db --fixture-db "$FIXTURE_DB" --html --out docs/index.html
