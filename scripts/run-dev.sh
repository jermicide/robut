#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

if [[ ! -d .venv ]]; then
  echo "Virtual environment not found. Run ./scripts/bootstrap-in-container.sh first." >&2
  exit 1
fi

. .venv/bin/activate

if [[ ! -f .env ]]; then
  cp .env.example .env
fi

set -a
. ./.env
set +a

./scripts/start-ollama.sh

exec python -m uvicorn robut_swarm_service.api:app --host "$HOST" --port "$PORT" --reload