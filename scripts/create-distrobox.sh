#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${CONTAINER_NAME:-robut-agent-framework}"
DISTROBOX_IMAGE="${DISTROBOX_IMAGE:-docker.io/library/ubuntu:24.04}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! command -v distrobox >/dev/null 2>&1; then
  echo "distrobox is required on the host." >&2
  exit 1
fi

if ! distrobox list --no-color 2>/dev/null | awk '{print $1}' | grep -qx "$CONTAINER_NAME"; then
  distrobox create --name "$CONTAINER_NAME" --image "$DISTROBOX_IMAGE" --yes
fi

distrobox enter "$CONTAINER_NAME" -- bash -lc "cd '$REPO_DIR' && ./scripts/bootstrap-in-container.sh"
