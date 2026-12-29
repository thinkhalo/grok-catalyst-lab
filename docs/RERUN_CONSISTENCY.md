# Rerun consistency sample plan

This lab compares direction only: long, short, or flat. Wording is ignored.

## Sample

- Path: live API rerun of already logged backfill days, using `backfill.yml` input `rerun_days`.
- Days: up to 6 already logged backfill weekdays, spread evenly.
- Model: `grok-4.7`.
- Grok Build alternative: repeat the same `data/build_inputs/<AS_OF>.json` day. Those reruns stay on the Grok Build row and do not enter API live totals.

## Current status, 2026-12-26

Not measured. The xAI API account is out of credits, so an API rerun cannot start. Grok Build daily automation is not switched on, so a Build repeat of the same inputs day has not been scheduled.

Pages and the README say not measured and name that blocker. They do not show a blank, a bare `n/a`, or the fixture 100% consistency figure on the live line.

A rerun that stops before every planned day is saved keeps the original backfill days and any rerun rows already written. The live line stays not measured and names the incomplete sample. A partial mix is not published as a consistency rate. A completed labeled sample publishes the agreement rate, the repeated-group count, and the live API rerun path.

The published rate is exact direction agreement: a matched ticker-day scores 100% only when the original and the rerun take the same direction, and 0% when they differ. The denominator is the number of repeated ticker-days. Modal share, if shown, is a separate figure with that same denominator. A disagreeing rerun therefore publishes 0% exact agreement for that pair. Fixture tests already prove that. Consistency is an eval metric. It is not trading reliability and not a reason to size a position.
