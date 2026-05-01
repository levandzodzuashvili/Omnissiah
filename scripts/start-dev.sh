#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> Starting Postgres + Redis"
docker compose -f "$ROOT/docker-compose.yml" up -d
docker compose -f "$ROOT/docker-compose.yml" exec -T postgres \
  bash -c "until pg_isready -U omnissiah -d omnissiah_db; do sleep 1; done"

echo "==> Starting FastAPI backend"
cd "$ROOT/backend"
# shellcheck disable=SC1091
if [ -f ".venv/bin/activate" ]; then
  source .venv/bin/activate            # macOS/Linux/WSL2
elif [ -f ".venv/Scripts/activate" ]; then
  source .venv/Scripts/activate        # Windows git-bash
else
  echo "FATAL: backend/.venv not found. Run: python -m venv backend/.venv && pip install -r backend/requirements.txt"
  exit 1
fi
uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload &
BACKEND_PID=$!

echo "==> Starting Next.js dashboard"
cd "$ROOT/frontend"
npm run dev &
FRONTEND_PID=$!

trap 'kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true; docker compose -f "$ROOT/docker-compose.yml" stop' EXIT INT TERM

cat <<EOF

  Dashboard:  http://localhost:3000
  API:        http://localhost:8000
  API docs:   http://localhost:8000/docs
  Postgres:   localhost:5432 (omnissiah / password)

  Ctrl+C to stop everything.

EOF

wait
