#!/usr/bin/env bash
set -euo pipefail

OLLAMA_VK_ICD_FILENAMES="${VK_ICD_FILENAMES:-/usr/share/vulkan/icd.d/radeon_icd.json}"
OLLAMA_VULKAN_ENABLED="${OLLAMA_VULKAN:-1}"
OLLAMA_BIND_HOST="${OLLAMA_HOST:-0.0.0.0:11434}"
PLANNER_MODEL="${PLANNER_MODEL:-qwen2.5:14b}"
SPECIALIST_MODEL="${SPECIALIST_MODEL:-deepseek-coder-v2}"
CODER_MODEL="${CODER_MODEL:-qwen2.5-coder}"
REVIEWER_MODEL="${REVIEWER_MODEL:-deepseek-coder-v2}"
LOCAL_FALLBACK_MODELS="${LOCAL_FALLBACK_MODELS:-}"

if ! command -v ollama >/dev/null 2>&1; then
  echo "ollama is not installed in this container." >&2
  exit 1
fi

if ! pgrep -f "ollama serve" >/dev/null 2>&1; then
  nohup env VK_ICD_FILENAMES="$OLLAMA_VK_ICD_FILENAMES" OLLAMA_VULKAN="$OLLAMA_VULKAN_ENABLED" OLLAMA_HOST="$OLLAMA_BIND_HOST" ollama serve > .ollama.log 2>&1 &
fi

for _ in {1..20}; do
  if ollama list >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

declare -A seen_models=()
missing_models=()

track_model() {
  local model_name="$1"
  if [[ -z "$model_name" ]]; then
    return
  fi
  if [[ -n "${seen_models[$model_name]:-}" ]]; then
    return
  fi
  seen_models[$model_name]=1
  if ! ollama show "$model_name" >/dev/null 2>&1; then
    missing_models+=("$model_name")
  fi
}

for candidate in "$PLANNER_MODEL" "$SPECIALIST_MODEL" "$CODER_MODEL" "$REVIEWER_MODEL"; do
  track_model "$candidate"
done

IFS=',' read -r -a FALLBACK_ARRAY <<< "$LOCAL_FALLBACK_MODELS"
for model_name in "${FALLBACK_ARRAY[@]}"; do
  trimmed="$(echo "$model_name" | xargs)"
  track_model "$trimmed"
done

if [[ ${#missing_models[@]} -gt 0 ]]; then
  printf 'Missing Ollama models: %s\n' "${missing_models[*]}" >&2
  echo "Run ./scripts/preload-models.sh before starting the API." >&2
  exit 1
fi
