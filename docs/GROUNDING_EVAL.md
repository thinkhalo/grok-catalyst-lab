# Open grounding eval

A one-command check of whether a model's X-grounded answer quotes its sources correctly. It works
on any model's output, not only this repo's calls.

```bash
python -m grok_catalyst_lab eval grounding --input answers.json
```

For each answer it checks two things:

1. **Excerpts.** Each cited post is fetched (X's public oEmbed endpoint, no key), and the excerpt the
   model says it quoted must appear in the post text. Case, punctuation, spacing and emoji are
   ignored, and `...` may mark a skipped part. A quote that silently skips a sentence fails. Labels:
   `match`, `mismatch`, `unavailable` (deleted or not public; not counted in the rate).
2. **Percent figures.** Every percent figure in the answer text (`30%`, `-4.5%`) must appear in at
   least one cited post that could be read. Missing ones are reported as unsupported.

Fetched post text is held in memory only.

## Input format

```json
{
  "name": "my run",
  "model": "some-model",
  "answers": [
    {
      "id": "2026-11-24-NVDA",
      "text": "The answer or thesis, checked for percent figures.",
      "citations": [
        {"post_id": "2122835908596846950", "excerpt": "words the model says the post contains"},
        {"post_id": "https://x.com/someone/status/2124881288444416480", "excerpt": "..."}
      ]
    }
  ]
}
```

- `post_id` is a numeric X post ID or a status URL.
- `excerpt` must not be empty.
- Optional: `label` (`match` or `mismatch`) on a citation and `expected_unsupported_numbers` on an
  answer. When labels are present, the eval also reports how often its result agrees with them.
- Other fields are ignored, so you can keep your own metadata in the file.

## Options

| Flag | Use |
| --- | --- |
| `--posts FILE` | Grade offline from local text: `{"<id>": "<text>"}`, a list of `{"id", "text"}`, or a Grok Build inputs file. |
| `--details` | List every mismatch and unsupported figure. |
| `--json` | Full result as JSON. |
| `--fail-under 0.9` | Exit 1 when the excerpt match rate is below the threshold, for CI. |

## Dataset and Grok baseline

`data/eval/grounding_grok-4.7_backfill.json` holds the 140 excerpts `grok-4.7` cited in this repo's
14 backfill scans (xAI Responses API with `x_search`, 2026-11-09 to 2026-11-26), with post IDs, the
lab's `match` or `mismatch` label for each, and the 8 percent figures that no cited post contained.
It has no post text. Graders fetch it from X, so a deleted post becomes `unavailable`. A cited post ID listed in `data/takedowns.json` is dropped from this dataset, including that post ID and its excerpt, on the next scorecard rebuild.

Baseline from a fresh run of the eval on 2026-12-05:

| Measure | grok-4.7 |
| --- | --- |
| Answers (theses with at least one checked citation) | 55 |
| Cited posts | 140 |
| Excerpts found in the post | 116 of 140 (82.86%) |
| Posts unavailable | 0 |
| Unsupported percent figures | 8, in 6 answers |
| Agreement with the stored labels | 140 of 140 |

Run with `--details` to see each mismatch next to its excerpt.

To grade another model: give it the same as-of dates and watchlist, convert its output to the
format above, and run the command. To rebuild the dataset from `data/calls.db`, run
`python scripts/export_grounding_dataset.py`.
