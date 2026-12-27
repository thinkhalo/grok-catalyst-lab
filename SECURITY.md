# Security policy

Grok Catalyst Lab is an open eval lab. It is not investment advice, it does not place orders, and it does not read a brokerage account.

## Report a vulnerability privately

Use GitHub private vulnerability reporting on this repository:

https://github.com/thinkhalo/grok-catalyst-lab/security/advisories/new

If that form is unavailable, contact the maintainer through the GitHub profile [@thinkhalo](https://github.com/thinkhalo) and ask for a private channel.

Do not file secrets, API keys, exploit details, or unpublished proof-of-concept steps in a public issue.

## API keys

`XAI_API_KEY` belongs in a local `.env` file or in GitHub Actions secrets. Never commit it. Workflows must not echo it.

`.env.example` contains empty or public values only.

## Cited X posts

Scoring may fetch public oEmbed text into memory. That fetched post text is not written to committed databases, Pages, or reports. Only pass/fail grounding results are stored. Grok Build input files may store public post text needed for offline citation checks. Those files are research input, not a quote feed.

If a cited post is deleted or not public, grounding marks it unavailable and excludes it from the support-rate denominator.

To ask that a cited post ID be dropped from published excerpts or results, use the private reporting path above. The maintainer records that post ID in `data/takedowns.json`. The lab does not republish the post body. The next scorecard rebuild drops that post ID and its excerpt from published excerpts and results, marks the citation unavailable, and leaves it out of the support-rate denominator.

Grok Build input files may store public post text needed for offline citation checks. Those files are research input, not a quote feed. A fork should delete the owner's live results as described in the README.
