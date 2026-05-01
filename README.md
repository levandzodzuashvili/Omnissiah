# Omnissiah

Multi-agent AI development orchestrator: **Claude Code + Codex + Gemini** behind a single LangGraph pipeline with a deterministic gate and persistent vectorized memory.

All LLM access goes through the official **CLIs** — no API SDKs, no key management.

## Quick start

```bash
# 1. Install dependencies
cd backend && python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cd ../frontend && npm install
cd ..

# 2. Bring up Postgres + Redis
docker compose up -d

# 3. Apply migrations
cd backend && alembic upgrade head

# 4. Seed starter lessons
python ../scripts/seed-lessons.py

# 5. Start everything
cd .. && ./scripts/start-dev.sh
```

Open <http://localhost:3000> for the dashboard, <http://localhost:8000/docs> for the API.

## Documentation

- [`docs/prd.md`](docs/prd.md) — Technical PRD
- [`docs/initial-setup.md`](docs/initial-setup.md) — Environment setup
- [`docs/phase-1.md`](docs/phase-1.md) — Sprint-by-sprint roadmap
- [`docs/cli-addendum.md`](docs/cli-addendum.md) — CLI reference

## Status

Phase 1 (MVP) — pre-alpha.
