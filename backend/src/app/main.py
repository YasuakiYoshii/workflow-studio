from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.assistant.router import router as assistant_router
from app.mcp.server import mcp
from app.runs.router import router as runs_router
from app.shared.auth import mcp_bearer_auth_middleware
from app.shared.config import get_settings
from app.shared.telemetry import configure_telemetry
from app.workflows.router import router as workflows_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(mcp.session_manager.run())
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Workflow Studio API",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.middleware("http")(mcp_bearer_auth_middleware)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "env": settings.app_env}

    app.include_router(workflows_router)
    app.include_router(runs_router)
    app.include_router(assistant_router)
    app.mount("/mcp", mcp.streamable_http_app(streamable_http_path="/", stateless_http=True))
    configure_telemetry(app)
    return app


app = create_app()
