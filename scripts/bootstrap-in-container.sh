#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

if ! command -v apt-get >/dev/null 2>&1; then
  echo "This script expects an Ubuntu or Debian based distrobox container." >&2
  exit 1
fi

SUDO=""
if command -v sudo >/dev/null 2>&1; then
  SUDO="sudo"
fi

export DEBIAN_FRONTEND=noninteractive
$SUDO apt-get update
$SUDO apt-get install -y \
  build-essential \
  ca-certificates \
  libnuma1 \
  libvulkan1 \
  lshw \
  mesa-vulkan-drivers \
  pciutils \
  curl \
  git \
  python3 \
  python3-pip \
  python3-venv \
  vulkan-tools \
  zstd

if ! command -v ollama >/dev/null 2>&1; then
  curl -fsSL https://ollama.com/install.sh | sh
fi

if [[ -d .venv ]] && [[ ! -x .venv/bin/python ]]; then
  rm -rf .venv
fi

python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"

echo "Bootstrap complete. Copy .env.example to .env and run ./scripts/run-dev.sh inside the container." 
