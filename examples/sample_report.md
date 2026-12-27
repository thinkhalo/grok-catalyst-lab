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

Equal weight per scored call. A short call's return is the drop in price. The benchmark close for each entry and exit date is the latest benchmark close on or before that date.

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

Consistency groups calls that share a watchlist, as-of date, search window, fixture id, and ticker. A second scan of the same fixture should reproduce each call.

## Grounding

- Citations supported: 4 / 8
- Citation support rate: 50.00%
- Percent figures in a thesis with no cited source: 2

| signal | source | status | detail |
| ---: | --- | --- | --- |
| 2 | x-missing-9 | missing_source | citation id is not in the source corpus |
| 3 | x-demo-coin-1 | excerpt_not_in_source | excerpt does not appear in the cited source |
| 3 | - | unsupported_number | thesis states 80%, which is not in a cited source |
| 5 | x-missing-9 | missing_source | citation id is not in the source corpus |
| 6 | x-demo-coin-1 | excerpt_not_in_source | excerpt does not appear in the cited source |
| 6 | - | unsupported_number | thesis states 80%, which is not in a cited source |

## Advisor agreement

- Shadow comparisons: 6
- Confirm agreement: 66.67%

This section is the optional second pass. The radar call is what the lab scores. The shadow does not replace it.

## Per ticker

| ticker | calls | scored | hits | avg return | avg excess |
| --- | ---: | ---: | ---: | ---: | ---: |
| ACME | 2 | 2 | 2 | 10.00% | 7.00% |
| BOLT | 2 | 2 | 2 | 20.00% | 17.00% |
| DEMO-USD | 2 | 2 | 0 | -10.00% | -13.00% |
