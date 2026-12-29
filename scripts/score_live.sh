#!/usr/bin/env bash
# Score the live log against public closes, quote-check the cited X posts, and rebuild the Pages scorecard.
# Run from the repo root. Needs yfinance. The fixture section is rebuilt from the bundled fixture each time.
set -euo pipefail

FIXTURE_DB="$(mktemp -d)/fixture.db"
python -m grok_catalyst_lab radar scan --fixture --advise --db "$FIXTURE_DB" > /dev/null
python -m grok_catalyst_lab radar scan --fixture --advise --db "$FIXTURE_DB" > /dev/null
python -m grok_catalyst_lab lab score --db "$FIXTURE_DB" > /dev/null

# Cover every logged call, plus prior benchmark bars for weekend entries.
# End is today in UTC and exclusive, so only finished daily bars are used.
WINDOW="$(python - << 'PY'
from pathlib import Path
from grok_catalyst_lab.paper import required_price_window
from grok_catalyst_lab.store import LabStore

signals = []
for path in (Path("data/calls.db"), Path("data/build.db")):
    if not path.exists():
        continue
    store = LabStore(path)
    try:
        signals.extend(store.signals())
    finally:
        store.close()
start, end = required_price_window(signals)
print(start)
print(end)
PY
)"
START="$(printf '%s\n' "$WINDOW" | sed -n '1p')"
END="$(printf '%s\n' "$WINDOW" | sed -n '2p')"
python -m grok_catalyst_lab lab score --db data/calls.db --source yfinance --start "$START" --end "$END" --verify-posts
python - << 'PY'
from pathlib import Path
from grok_catalyst_lab.takedowns import (
    apply_takedowns_to_build_calls,
    apply_takedowns_to_build_inputs,
    apply_takedowns_to_eval,
)
apply_takedowns_to_eval(Path("data/eval/grounding_grok-4.7_backfill.json"))
apply_takedowns_to_build_inputs(Path("data/build_inputs"))
apply_takedowns_to_build_calls(Path("data/build_calls"))
PY

BUILD_ARGS=()
if [ -f data/build.db ]; then
  # Grok Build calls are scored on their own and shown as a separate row.
  python -m grok_catalyst_lab lab score --db data/build.db --source yfinance --start "$START" --end "$END" --verify-posts
  BUILD_ARGS=(--build-db data/build.db)
fi

mkdir -p docs
python -m grok_catalyst_lab lab report --db data/calls.db --fixture-db "$FIXTURE_DB" ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} --html --out docs/index.html
