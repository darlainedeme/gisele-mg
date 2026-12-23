# Contributing

## Set up

```bash
uv sync
npm --prefix packages/web ci
```

## Check

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy packages/core/src packages/data/src packages/api/src
uv run pytest -m "not network"
npm --prefix packages/web run typecheck
npm --prefix packages/web test
python scripts/check_secrets.py
```

The tests that need the network carry the mark `network` and are left out above.

## Rules of the code

- `core` never opens a file or a connection. A step gets what it needs as arguments.
- A new default is declared with `param`, with a value, a unit and where it comes from. If it has no source, the text says it is a placeholder. Run `uv run python scripts/placeholder_register.py` to print it in `docs/parameters.md`.
- A new dataset goes in `sources.py` with its licence and attribution, then in `NOTICE`.
- When a step's numbers change, raise its `CODE_VERSION`, run `uv run python scripts/code_versions.py` and say in the pull request which numbers moved and why.
- Tests use the invented village in `tests/fixtures`. Don't add a real village, a survey answer or a coordinate of a home.
- Never commit a key or a password. `scripts/check_secrets.py` looks for them.

## Propose a change

Open an issue first when the change moves a result, then a pull request with one
change in it. Say what you ran.

## Licence

Contributions are under EUPL-1.2, like the rest. You keep your copyright.
