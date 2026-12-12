#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="$PROJECT_ROOT/.venv/bin/python"
VENV_UVICORN="$PROJECT_ROOT/.venv/bin/uvicorn"
VENV_ALEMBIC="$PROJECT_ROOT/.venv/bin/alembic"

if [[ ! -x "$VENV_UVICORN" || ! -x "$VENV_ALEMBIC" ]]; then
  echo "Backend virtualenv is missing. Create .venv and install backend/requirements-dev.txt first." >&2
  exit 1
fi
if [[ ! -d "$PROJECT_ROOT/frontend/node_modules" ]]; then
  echo "Frontend dependencies are missing. Run 'npm install' in frontend/ first." >&2
  exit 1
fi

export DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://macbook@localhost:5432/transaction_forecast}"
export SECRET_KEY="${SECRET_KEY:-$("$VENV_PYTHON" -c 'import secrets; print(secrets.token_urlsafe(48))')}"
export FRONTEND_ORIGINS="${FRONTEND_ORIGINS:-http://localhost:5175}"
export VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://localhost:8001/api}"
export VITE_DATA_MODE="api"

echo "Applying database migrations..."
(cd "$PROJECT_ROOT/backend" && "$VENV_ALEMBIC" upgrade head)

echo "Starting API at http://localhost:8001 and frontend at http://localhost:5175"
(cd "$PROJECT_ROOT/backend" && "$VENV_UVICORN" app.main:app --host 127.0.0.1 --port 8001 --reload) &
BACKEND_PID=$!
(cd "$PROJECT_ROOT/frontend" && npm run dev -- --host 127.0.0.1 --port 5175 --strictPort) &
FRONTEND_PID=$!

cleanup() {
  trap - INT TERM EXIT
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
  wait "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
}
trap cleanup INT TERM EXIT
wait
