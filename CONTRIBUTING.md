# Contributing

## Setup

See [`docs/initial-setup.md`](docs/initial-setup.md).

## Tooling expectations

- Python 3.11+ (3.12 OK), Node 20+, Docker (Compose v2), Git
- Three CLIs installed and authenticated: `claude`, `codex`, `gemini`
- Run `./scripts/verify-cli-setup.sh` after install to confirm

## Code style

- **Python:** ruff for lint/format, mypy for types. `ruff check . && ruff format .` before commit.
- **TypeScript:** ESLint (`next lint`), `tsc --noEmit` for types.

## Tests

- `cd backend && pytest tests/` (mocked CLIs by default)
- `pytest -m integration` to hit real CLIs and Postgres
- `cd frontend && npm test`

## Commit messages

`type(scope): summary` — e.g. `feat(orchestrator): add reviewer node`.
Types: `feat`, `fix`, `refactor`, `docs`, `test`, `chore`.

## Branching

Feature branches off `main`. PRs require green CI.
