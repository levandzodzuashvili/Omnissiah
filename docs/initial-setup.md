# Omnissiah — Initial Setup Guide

## Dev environment & dependency configuration (CLI-first)

**Version:** 1.1
**Scope:** Phase 1 MVP setup, single developer
**Time to complete:** ~90 min on a clean machine, ~30 min if Docker + Node + Python are already installed

> Omnissiah talks to LLMs **only via their official CLIs**. There are **no `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GOOGLE_API_KEY`** to manage — each CLI handles its own auth (browser login, gcloud, etc.). Set up the three CLIs once and you're done.

---

## Table of contents

1. [Prerequisites](#1-prerequisites)
2. [Repository structure](#2-repository-structure)
3. [LLM CLI installation](#3-llm-cli-installation)
4. [Environment variables](#4-environment-variables)
5. [Backend setup (orchestrator + MCP)](#5-backend-setup)
6. [Database setup (PostgreSQL + pgvector)](#6-database-setup)
7. [Frontend setup (dashboard)](#7-frontend-setup)
8. [Local dev workflow](#8-local-dev-workflow)
9. [Testing & validation](#9-testing--validation)
10. [Troubleshooting](#10-troubleshooting)

---

## 1. Prerequisites

### 1.1 System requirements

- **Python** 3.11+ (3.12 recommended)
- **Node.js** 20+ (LTS) with `npm` (or `pnpm`)
- **Docker Desktop** (Mac/Windows) or **Docker Engine + Compose v2** (Linux)
- **Git**
- **8 GB RAM**, **20 GB free disk** (the embedding model + pgvector index are small, but Postgres + Next.js dev server use real memory)

### 1.2 Platform notes

| Platform        | Recommendation                                                                                         |
| --------------- | ------------------------------------------------------------------------------------------------------ |
| **macOS**       | Native. Use Homebrew for Docker / Node / Python.                                                       |
| **Linux**       | Native. Install Docker Engine, not Desktop, on servers.                                                |
| **Windows**     | Use **WSL2 (Ubuntu 22.04+)** for the bash workflow below. Or run everything in PowerShell — both work, but the shell snippets in this doc are bash. |

### 1.3 No API keys needed

The only credential-shaped things you'll set are:

- A static API key for the FastAPI bridge (`API_KEY` in `.env.local`) — this protects the dashboard's POST `/run`, not the LLM CLIs
- (Optional) `LANGCHAIN_API_KEY` if you want LangSmith tracing

LLM auth happens **inside each CLI** (see §3).

---

## 2. Repository structure

```
omnissiah/
├── backend/                       ← Python orchestrator + MCP
│   ├── orchestrator/
│   │   ├── __init__.py
│   │   ├── graph.py               ← LangGraph definition
│   │   ├── state.py               ← GraphState TypedDict
│   │   ├── schemas.py             ← Pydantic models
│   │   ├── nodes/
│   │   │   ├── __init__.py
│   │   │   ├── rag_fetch.py
│   │   │   ├── planner.py         ← Claude CLI subprocess
│   │   │   ├── router.py          ← Pure Python
│   │   │   ├── workers.py         ← Codex / Gemini / Claude CLI wrappers
│   │   │   ├── gate.py            ← eslint / tsc / vitest / pytest
│   │   │   └── memory_writer.py
│   │   └── prompts/
│   │       ├── planner.md
│   │       └── memory_writer.md
│   │
│   ├── mcp/
│   │   ├── __init__.py
│   │   ├── servers/
│   │   │   ├── filesystem.py
│   │   │   ├── git.py
│   │   │   ├── tests.py
│   │   │   └── vector_db.py
│   │   ├── registry.py
│   │   └── tools.py
│   │
│   ├── api/
│   │   ├── __init__.py
│   │   ├── main.py                ← FastAPI app
│   │   ├── routes/
│   │   │   ├── pipeline.py        ← POST /run, GET /runs/{id}/stream
│   │   │   ├── agents.py
│   │   │   ├── memory.py
│   │   │   └── health.py
│   │   ├── middleware/auth.py     ← Static API key check
│   │   └── schemas.py             ← Request/response DTOs
│   │
│   ├── db/
│   │   ├── connection.py
│   │   ├── migrations/            ← Alembic
│   │   │   └── versions/
│   │   └── models.py              ← SQLAlchemy ORM
│   │
│   ├── memory/
│   │   ├── storage.py             ← MemoryStore (asyncpg)
│   │   ├── embedding.py           ← sentence-transformers (local)
│   │   └── lessons/               ← Starter .md files
│   │
│   ├── utils/
│   │   ├── logging.py
│   │   ├── config.py
│   │   └── errors.py
│   │
│   ├── tests/
│   │   ├── test_orchestrator.py
│   │   ├── test_nodes.py
│   │   ├── test_mcp_servers.py
│   │   └── fixtures/
│   │
│   ├── requirements.txt
│   ├── pyproject.toml
│   └── Dockerfile
│
├── frontend/                      ← Next.js 15 dashboard
│   ├── app/
│   │   ├── layout.tsx
│   │   ├── page.tsx               ← Command input
│   │   ├── pipeline/page.tsx      ← Pipeline DAG view
│   │   ├── agents/page.tsx
│   │   ├── memory/page.tsx
│   │   └── api/stream/[id]/route.ts
│   ├── components/
│   │   ├── TokenMeter.tsx
│   │   ├── PipelineFlow.tsx
│   │   ├── AgentLog.tsx
│   │   ├── VectorGrid.tsx
│   │   └── PromptBox.tsx
│   ├── lib/
│   │   ├── api.ts
│   │   ├── types.ts
│   │   └── constants.ts
│   ├── public/
│   ├── package.json
│   ├── tsconfig.json
│   ├── next.config.js
│   └── Dockerfile
│
├── scripts/
│   ├── start-dev.sh
│   ├── verify-cli-setup.sh
│   └── seed-lessons.py
│
├── docs/                          ← prd.md, phase-1.md, cli-addendum.md, this file
├── docker-compose.yml
├── .env.example
├── .env.local                     ← gitignored, you create this
├── .gitignore
├── README.md
└── CONTRIBUTING.md
```

---

## 3. LLM CLI installation

Install all three before starting. Each takes 1–3 minutes.

### 3.1 Claude Code CLI (Anthropic)

```bash
npm install -g @anthropic-ai/claude-code
claude --version           # verify
claude /login              # browser-based login (one-time)
claude -p "say hello"      # smoke test: prints a response
```

Reference: <https://docs.claude.com/en/docs/claude-code>

### 3.2 Codex CLI (OpenAI)

```bash
npm install -g @openai/codex
codex --version            # verify
codex login                # follows the OAuth flow in your browser
codex exec "say hello"     # smoke test (one-shot non-interactive run)
```

Reference: <https://github.com/openai/codex>

### 3.3 Gemini CLI (Google)

```bash
npm install -g @google/gemini-cli
gemini --version           # verify
gemini                     # first run prompts for auth (Google account or API key)
# inside the REPL, type a prompt then exit, OR use:
gemini -p "say hello"
```

Reference: <https://github.com/google-gemini/gemini-cli>

### 3.4 Verify all three at once

`scripts/verify-cli-setup.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

check() {
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then
    echo "OK   $name"
  else
    echo "FAIL $name  (command: $*)"
    exit 1
  fi
}

check "Claude Code" claude --version
check "Codex"       codex --version
check "Gemini"      gemini --version
check "Node"        node --version
check "Python"      python --version
check "Docker"      docker --version
check "ESLint"      npx --no-install eslint --version
check "TypeScript"  npx --no-install tsc --version

echo "All CLIs available."
```

```bash
chmod +x scripts/verify-cli-setup.sh
./scripts/verify-cli-setup.sh
```

> **Windows / PowerShell** — use `scripts/verify-cli-setup.ps1` with `Get-Command` checks instead. The bash script above also runs in WSL2.

---

## 4. Environment variables

### 4.1 `.env.example` (commit this)

```bash
# ─── Database ────────────────────────────────────────────
DATABASE_URL=postgresql://omnissiah:password@localhost:5433/omnissiah_db
# 5433, not 5432: most dev machines already have a host postgres on 5432 (see §10).
REDIS_URL=redis://localhost:6379           # Phase 2; safe to leave set for MVP

# ─── FastAPI bridge ──────────────────────────────────────
API_HOST=127.0.0.1
API_PORT=8000
API_KEY=dev-secret-key-phase1              # static key for MVP; rotate before Phase 2

# ─── Embeddings (local, no API call) ────────────────────
EMBEDDING_MODEL=all-MiniLM-L6-v2
EMBEDDING_DIMENSIONS=384                   # MUST match the pgvector column

# ─── Memory ──────────────────────────────────────────────
LESSON_RETENTION_DAYS=90
MEMORY_HIT_THRESHOLD=0.7                   # cosine similarity floor for RAG

# ─── Feature flags ───────────────────────────────────────
ENABLE_REVIEWER=false                      # Phase 1: off
ENABLE_OBSIDIAN_SYNC=false                 # Phase 1: off
ENABLE_ADVANCED_ROUTING=false              # Phase 2+

# ─── Observability ───────────────────────────────────────
LOG_LEVEL=INFO
LOG_FORMAT=json                            # or "text" for dev
LANGCHAIN_TRACING_V2=false                 # set true + key below to use LangSmith
LANGCHAIN_API_KEY=
LANGCHAIN_PROJECT=omnissiah-phase1

# ─── Dashboard ───────────────────────────────────────────
NEXT_PUBLIC_API_URL=http://localhost:8000

# ─── Dev convenience ─────────────────────────────────────
DEBUG=true
```

### 4.2 Create your local copy

```bash
cp .env.example .env.local
# edit .env.local if you want LangSmith on, otherwise defaults are fine
```

`.env.local` is git-ignored. The static `API_KEY` is a development placeholder — rotate it before exposing the API past localhost.

---

## 5. Backend setup

### 5.1 Python virtualenv

```bash
cd backend
python -m venv .venv

# macOS / Linux / WSL2
source .venv/bin/activate
# Windows PowerShell
# .venv\Scripts\Activate.ps1

pip install --upgrade pip wheel
pip install -r requirements.txt
```

### 5.2 `requirements.txt`

```
# ─── Orchestration ──────────────────────
langgraph>=0.2.40,<0.4
langchain-core>=0.3,<0.4

# ─── Web framework ─────────────────────
fastapi>=0.115,<0.117
uvicorn[standard]>=0.30
pydantic>=2.9,<3
pydantic-settings>=2.4

# ─── Database & ORM ────────────────────
sqlalchemy>=2.0
asyncpg>=0.29
psycopg2-binary>=2.9
alembic>=1.13
pgvector>=0.3

# ─── Local embeddings ──────────────────
sentence-transformers>=3.0
numpy>=1.26

# ─── Utilities ─────────────────────────
python-dotenv>=1.0
httpx>=0.27
structlog>=24.1

# ─── Testing ───────────────────────────
pytest>=8.0
pytest-asyncio>=0.23
pytest-cov>=5.0

# ─── Code quality ──────────────────────
ruff>=0.6
mypy>=1.10
```

> **No `anthropic`, `openai`, or `google-generativeai` packages.** Those are API SDKs we deliberately do not use.

### 5.3 `pyproject.toml`

```toml
[project]
name = "omnissiah-orchestrator"
version = "0.1.0"
description = "Multi-agent AI development orchestrator (CLI-driven)"
requires-python = ">=3.11"

[tool.ruff]
line-length = 100
target-version = "py311"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP"]
ignore = ["E501"]

[tool.mypy]
python_version = "3.11"
ignore_missing_imports = true
disallow_untyped_defs = false       # tighten in Phase 2

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
markers = [
    "integration: hits real services (Postgres, CLIs)",
    "slow: > 5s",
]

[tool.coverage.run]
branch = true
omit = ["*/.venv/*", "*/tests/*"]
```

### 5.4 Pre-cache the embedding model

The first run of `sentence-transformers` downloads ~90 MB. Do it once now so test runs aren't slow:

```bash
python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"
```

### 5.5 Verify backend imports

```bash
python -c "
import langgraph, fastapi, pydantic, sqlalchemy, asyncpg, pgvector
from sentence_transformers import SentenceTransformer
print('Backend imports OK')
"
```

---

## 6. Database setup

### 6.1 `docker-compose.yml`

> Compose v2 ignores the top-level `version:` key — leave it out.

```yaml
services:
  postgres:
    image: pgvector/pgvector:pg16
    container_name: omnissiah-postgres
    environment:
      POSTGRES_USER: omnissiah
      POSTGRES_PASSWORD: password
      POSTGRES_DB: omnissiah_db
    ports:
      - "5432:5432"
    volumes:
      - postgres-data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U omnissiah -d omnissiah_db"]
      interval: 10s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7-alpine
    container_name: omnissiah-redis
    ports:
      - "6379:6379"
    volumes:
      - redis-data:/data

volumes:
  postgres-data:
  redis-data:
```

```bash
docker compose up -d
docker compose ps                # both services should be Up; postgres "(healthy)"
```

### 6.2 Run migrations

```bash
cd backend
alembic upgrade head
```

If you're starting from scratch and there's no existing migration:

```bash
alembic init -t async db/migrations            # one-time
# author your initial migration with the schema in prd.md §3.1.C
alembic revision -m "init schema with pgvector"
# edit the generated revision file, then:
alembic upgrade head
```

Verify:

```bash
docker compose exec postgres \
  psql -U omnissiah -d omnissiah_db -c "\dt"
# expect: memory, task_runs, alembic_version
```

### 6.3 Seed starter lessons

`scripts/seed-lessons.py`:

```python
"""Seed pgvector with starter lessons. Idempotent (uses ON CONFLICT (title))."""
from __future__ import annotations
import asyncio
import os
from pathlib import Path

from memory.embedding import embed_text
from memory.storage import MemoryStore

LESSONS = [
    {
        "title": "Always null-check optional foreign keys",
        "category": "lesson",
        "content": (
            "When dereferencing optional FKs (e.g. drone?.theater_id), guard with "
            "`if (!drone?.theater_id) return null;` before downstream lookups. "
            "Silent undefined → DB query with NaN → confusing 500."
        ),
        "tags": ["typescript", "null-safety"],
    },
    # add 9 more from /memory/lessons/*.md as you accumulate them
]

async def main() -> None:
    store = MemoryStore(os.environ["DATABASE_URL"])
    await store.init()
    for lesson in LESSONS:
        emb = await embed_text(lesson["content"])
        await store.upsert(
            title=lesson["title"],
            category=lesson["category"],
            content=lesson["content"],
            embedding=emb,
            metadata={"tags": lesson["tags"]},
        )
    print(f"Seeded {len(LESSONS)} lessons.")

if __name__ == "__main__":
    asyncio.run(main())
```

```bash
cd backend
python ../scripts/seed-lessons.py
```

---

## 7. Frontend setup

### 7.1 Install

```bash
cd frontend
npm install
npm run type-check        # should be clean
```

### 7.2 `package.json`

```json
{
  "name": "omnissiah-dashboard",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start",
    "lint": "next lint",
    "type-check": "tsc --noEmit",
    "test": "vitest"
  },
  "dependencies": {
    "next": "^15.0.0",
    "react": "^18.3.0",
    "react-dom": "^18.3.0",
    "swr": "^2.2.0",
    "zustand": "^4.5.0",
    "tailwindcss": "^3.4.0",
    "recharts": "^2.12.0"
  },
  "devDependencies": {
    "@types/node": "^20.14.0",
    "@types/react": "^18.3.0",
    "@types/react-dom": "^18.3.0",
    "typescript": "^5.5.0",
    "eslint": "^8.57.0",
    "eslint-config-next": "^15.0.0",
    "vitest": "^2.0.0",
    "@testing-library/react": "^16.0.0",
    "jsdom": "^25.0.0"
  }
}
```

> **Why vitest, not jest?** It's what the gate runs against the user's test suite, so we use the same tool here for consistency. Drop `jest` if it's still listed elsewhere.

### 7.3 Verify the build

```bash
npm run build             # should finish without errors
npm run dev &             # background
sleep 3
curl -fsSL http://localhost:3000 >/dev/null && echo "Dashboard OK"
kill %1
```

---

## 8. Local dev workflow

### 8.1 `scripts/start-dev.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> Starting Postgres + Redis"
docker compose -f "$ROOT/docker-compose.yml" up -d
docker compose -f "$ROOT/docker-compose.yml" exec -T postgres \
  bash -c "until pg_isready -U omnissiah -d omnissiah_db; do sleep 1; done"

echo "==> Starting FastAPI backend"
cd "$ROOT/backend"
source .venv/bin/activate
uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload &
BACKEND_PID=$!

echo "==> Starting Next.js dashboard"
cd "$ROOT/frontend"
npm run dev &
FRONTEND_PID=$!

trap 'kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; docker compose -f "$ROOT/docker-compose.yml" stop' EXIT INT TERM

cat <<EOF

  Dashboard:  http://localhost:3000
  API:        http://localhost:8000
  API docs:   http://localhost:8000/docs
  Postgres:   localhost:5432 (omnissiah / password)

  Ctrl+C to stop everything.

EOF

wait
```

```bash
chmod +x scripts/start-dev.sh
./scripts/start-dev.sh
```

### 8.2 Smoke test

```bash
# Health
curl -fsS http://localhost:8000/health
# {"status":"ok","version":"0.1.0"}

# CLIs reachable from API host
curl -fsS http://localhost:8000/agents/status \
  -H "X-API-Key: dev-secret-key-phase1"
# {"claude":{"available":true,...},"codex":{...},"gemini":{...}}

# Trigger a run
curl -fsS -X POST http://localhost:8000/run \
  -H "Content-Type: application/json" \
  -H "X-API-Key: dev-secret-key-phase1" \
  -d '{"prompt":"add a null check to DroneCard","context_files":["src/components/DroneCard.tsx"]}'
# {"run_id":"run_a1b2c3d4","status":"queued","created_at":"2026-04-29T12:00:00Z"}
```

---

## 9. Testing & validation

### 9.1 Unit tests

```bash
# backend
cd backend
pytest tests/ -v --cov=orchestrator --cov=mcp --cov=api

# frontend
cd ../frontend
npm test
```

### 9.2 Integration test (mocked CLIs)

```bash
cd backend
pytest tests/test_orchestrator.py::test_e2e_with_mocked_clis -v -s
```

This run substitutes `subprocess.run` with a fake that returns canned CLI output, so it doesn't burn real CLI quota.

### 9.3 Live integration test (real CLIs, opt-in)

```bash
pytest tests/ -m integration -v
```

Tagged tests hit real `claude`, `codex`, `gemini` and a running Postgres. Skip in CI unless you've staged auth.

---

## 10. Troubleshooting

### Q: `docker compose up` fails — port 5432 in use

```bash
# Find the offender
# Linux/macOS:
lsof -i :5432
# Windows PowerShell:
# Get-NetTCPConnection -LocalPort 5432

# Either stop the local Postgres, or remap:
# docker-compose.yml → "5433:5432"
# .env.local         → DATABASE_URL=...@localhost:5433/omnissiah_db
docker compose up -d
```

### Q: `claude --version` works in terminal but not from FastAPI

The orchestrator inherits the env of the process that started it. If you launched uvicorn from a shell that didn't have `npm`'s global bin on `PATH`, the subprocess can't find `claude`. Fix: launch from the same shell where the smoke test passed, or add the npm prefix to PATH explicitly:

```bash
export PATH="$(npm bin -g):$PATH"
```

### Q: `ModuleNotFoundError` for backend imports

```bash
cd backend
source .venv/bin/activate          # or .venv\Scripts\Activate.ps1 on Windows
pip install -r requirements.txt
python -c "import langgraph; print('ok')"
```

### Q: "database connection refused"

```bash
docker compose ps
# postgres should be "Up (healthy)". If not:
docker compose logs postgres | tail -30
docker compose restart postgres
```

### Q: Sentence-transformers download is slow / blocked

Pre-cache from a machine with internet, then copy `~/.cache/huggingface/` to the dev box. Or set `HF_HOME` to a shared volume.

### Q: Next.js build errors complaining about `app/api/stream/[id]/route.ts`

Make sure you're on Next 15+. The App Router's streaming response API changed between 14 and 15.

### Q: `npx eslint` from the gate exits non-zero on a brand-new project

Either initialise an `.eslintrc.json` for the test fixture, or add `"--no-error-on-unmatched-pattern"` to the gate's eslint invocation. The gate should pass on an empty project.

---

## Next steps

1. ✅ Finish this setup
2. → Read `docs/phase-1.md` for sprint-by-sprint implementation plan
3. → Skim `docs/cli-addendum.md` for CLI command quirks (flags, JSON output, timeouts)
4. → Start building: `backend/orchestrator/graph.py` is the entry point

---

## References

- LangGraph: <https://langchain-ai.github.io/langgraph/>
- FastAPI: <https://fastapi.tiangolo.com/>
- Next.js 15: <https://nextjs.org/docs>
- pgvector: <https://github.com/pgvector/pgvector>
- sentence-transformers: <https://www.sbert.net/>
- Claude Code CLI: <https://docs.claude.com/en/docs/claude-code>
- Codex CLI: <https://github.com/openai/codex>
- Gemini CLI: <https://github.com/google-gemini/gemini-cli>
