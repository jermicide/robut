from __future__ import annotations

import uvicorn

from .config import get_settings


def cli() -> None:
    settings = get_settings()
    uvicorn.run(
        "robut_swarm_service.api:app",
        host=settings.host,
        port=settings.port,
        reload=settings.app_env == "development",
    )


if __name__ == "__main__":
    cli()
