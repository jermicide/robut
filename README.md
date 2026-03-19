# Robut Agent Runtime

Minimal Microsoft Agent Framework service scaffolded for local development on Bazzite through distrobox, with Ollama running inside an Ubuntu 24.04 container.

## What This Project Is

This repository provides a small FastAPI backend that runs a lightweight Agent Framework multi-agent pipeline against an Ollama-served local model. The default runtime has four roles:

- `planner`: chooses the worker and synthesizes the final answer.
- `specialist`: produces the main task output.
- `coder`: handles implementation-heavy or debugging-heavy requests.
- `reviewer`: critiques the result and returns control for refinement or termination.

The service exposes:

- `GET /healthz` for health checks.
- `POST /api/agent/run` to execute a task through the agent runtime.

Compatibility note:
The legacy `POST /api/swarm/run` route is still accepted, but new integrations should use `POST /api/agent/run`.

## Container-First Setup

Run these commands on the Bazzite host from the repo root:

```bash
./scripts/create-distrobox.sh
```

That script will:

1. Create an Ubuntu 24.04 distrobox container if it does not exist.
2. Enter the container.
3. Install Python tooling and Ollama inside the container.
4. Create a virtual environment and install the project in editable mode.

After bootstrap, enter the container again when needed:

```bash
distrobox enter robut-agent-framework
```

Then start the local stack inside the container:

```bash
cd ~/source/repos/robut
cp .env.example .env
./scripts/preload-models.sh
./scripts/run-dev.sh
```

Preload the required local models once, then `run-dev.sh` will start `ollama serve`, verify the configured models are already present, and launch the FastAPI app on port `8000`.

## Configuration

Environment defaults live in `.env.example`.

Important settings:

- `OLLAMA_BASE_URL=http://127.0.0.1:11434/v1`
- `OLLAMA_HOST=0.0.0.0:11434`
- `PLANNER_MODEL=qwen2.5:14b`
- `SPECIALIST_MODEL=deepseek-coder-v2`
- `CODER_MODEL=qwen2.5-coder`
- `REVIEWER_MODEL=deepseek-coder-v2`
- `LOCAL_FALLBACK_MODELS=`
- `OLLAMA_API_KEY=ollama`

The runtime defaults to a curated role-specific Ollama model set and does not enable fallback models by default. If you want fallback behavior for local experimentation, set `LOCAL_FALLBACK_MODELS` explicitly in `.env`. Runtime startup no longer downloads models; if a required model is missing, startup fails fast and tells you to run `./scripts/preload-models.sh`.

The application still connects to Ollama via `127.0.0.1` from inside the container, but Ollama itself is started on `0.0.0.0:11434` so other machines on your LAN can reach it if the host firewall allows that port.

## API Usage

Health check:

```bash
curl http://127.0.0.1:8000/healthz
```

The response reports the configured `role_models`, `fallback_models`, and `backend_url` instead of pretending the service runs a single model.

Run a task:

```bash
curl -X POST http://127.0.0.1:8000/api/agent/run \
  -H 'Content-Type: application/json' \
  -d '{
    "task": "Draft a deployment plan for a local Agent Framework service that uses Ollama inside distrobox."
  }'
```

## Development

Inside the container:

```bash
source .venv/bin/activate
pytest
```

## VS Code Custom Agent

This repo includes a user-invocable custom chat agent at:

- `.github/agents/robut-agent-runtime.agent.md`
- `.github/agents/agent-framework-setup.agent.md`

How to use it in VS Code Chat:

1. Start the service from VS Code terminal (Flatpak-safe):

```bash
flatpak-spawn --host bash -lc 'distrobox enter robut-agent-framework -- bash -lc "cd ~/source/repos/robut && ./scripts/run-dev.sh"'
```

2. Open Chat, choose **Agent Mode**, and select `Robut Agent Runtime`.
3. Prompt it with tasks like "run health check" or "send a test task to /api/agent/run".

Quick validation command:

```bash
curl -sS http://127.0.0.1:8000/healthz
```

## Notes

- This is a service scaffold, not a finished domain workflow.
- The runtime is intentionally minimal so you can replace prompts, tools, and API routes without undoing heavy framework code.
- Ollama is expected to run inside the same distrobox container as the app.
