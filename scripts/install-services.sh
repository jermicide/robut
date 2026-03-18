#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_DIR="$REPO_DIR/scripts/systemd"
USER_UNIT_DIR="$HOME/.config/systemd/user"

echo "Installing Robut systemd user services..."

mkdir -p "$USER_UNIT_DIR"

for unit in robut-ollama.service robut-swarm.service; do
  cp "$SERVICE_DIR/$unit" "$USER_UNIT_DIR/$unit"
  echo "  Installed $unit"
done

systemctl --user daemon-reload

# Stop any manually running instances first
echo "Stopping any existing manual processes..."
podman exec robut-autogen pkill -f "ollama serve" 2>/dev/null || true
podman exec robut-autogen pkill -f "uvicorn robut_swarm_service" 2>/dev/null || true
sleep 2

systemctl --user enable --now robut-ollama.service
echo "  robut-ollama.service enabled and started"

# Wait for Ollama to accept connections
echo "Waiting for Ollama to be ready..."
for _ in {1..30}; do
  if podman exec robut-autogen ollama list >/dev/null 2>&1; then
    echo "  Ollama is ready"
    break
  fi
  sleep 1
done

systemctl --user enable --now robut-swarm.service
echo "  robut-swarm.service enabled and started"

echo ""
echo "Checking status..."
systemctl --user --no-pager status robut-ollama.service || true
echo ""
systemctl --user --no-pager status robut-swarm.service || true
echo ""
echo "Done. Services will start automatically on login."
echo "  Ollama:  systemctl --user status robut-ollama"
echo "  Swarm:   systemctl --user status robut-swarm"
echo "  Logs:    journalctl --user -u robut-swarm -f"
