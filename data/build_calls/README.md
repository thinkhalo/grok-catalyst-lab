# Grok Build calls

A Grok Build agent writes one file per day here, named like the inputs file it read, for example
`2026-11-27.json`. The file holds `{"ideas": [...]}` in the same schema the live radar returns
(`python -m grok_catalyst_lab radar build --inputs data/build_inputs/2026-11-27.json --print-schema`).

Nothing is stored here until the agent writes it. Calls are never written by hand. See
[docs/GROK_BUILD_MODE.md](../../docs/GROK_BUILD_MODE.md).
