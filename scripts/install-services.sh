#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_DIR="$REPO_DIR/scripts/systemd"
USER_UNIT_DIR="$HOME/.config/systemd/user"
CONTAINER_NAME="${ROBUT_CONTAINER_NAME:-robut-autogen}"

echo "Installing Robut systemd user services..."

mkdir -p "$USER_UNIT_DIR"

LEGACY_UNIT="$USER_UNIT_DIR/robut-swarm.service"
if [[ -f "$LEGACY_UNIT" ]]; then
  systemctl --user disable --now robut-swarm.service 2>/dev/null || true
  rm -f "$LEGACY_UNIT"
fi

for unit in robut-ollama.service robut-agent-runtime.service; do
  cp "$SERVICE_DIR/$unit" "$USER_UNIT_DIR/$unit"
  echo "  Installed $unit"
done

systemctl --user daemon-reload

# Stop any manually running instances first
echo "Stopping any existing manual processes..."
podman exec "$CONTAINER_NAME" pkill -f "ollama serve" 2>/dev/null || true
podman exec "$CONTAINER_NAME" pkill -f "uvicorn robut_swarm_service" 2>/dev/null || true
sleep 2

systemctl --user enable --now robut-ollama.service
echo "  robut-ollama.service enabled and started"

# Wait for Ollama to accept connections
echo "Waiting for Ollama to be ready..."
for _ in {1..30}; do
  if podman exec "$CONTAINER_NAME" ollama list >/dev/null 2>&1; then
    echo "  Ollama is ready"
    break
  fi
  sleep 1
done

systemctl --user enable --now robut-agent-runtime.service
echo "  robut-agent-runtime.service enabled and started"

echo ""
echo "Checking status..."
systemctl --user --no-pager status robut-ollama.service || true
echo ""
systemctl --user --no-pager status robut-agent-runtime.service || true
echo ""
echo "Done. Services will start automatically on login."
echo "  Ollama:  systemctl --user status robut-ollama"
echo "  Runtime: systemctl --user status robut-agent-runtime"
echo "  Logs:    journalctl --user -u robut-agent-runtime -f"
