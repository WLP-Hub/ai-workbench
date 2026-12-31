"""Application entry point.

Run from the project root:
    uv run --project backend uvicorn workbench.main:app --reload
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from workbench import __version__
from workbench.api.router import api_router
from workbench.core.auth import AuthMiddleware
from workbench.core.config import get_settings
from workbench.core.errors import WorkbenchError
from workbench.core.logging import configure_logging, request_id_var
from workbench.services.gateway.router import ModelGateway
from workbench.services.integrations.registry import ToolService
from workbench.services.models.launchd import LaunchdAdapter
from workbench.services.models.manager import ModelManager
from workbench.services.models.ollama_client import OllamaClient
from workbench.services.models.pulls import PullRegistry
from workbench.services.orchestrator.agents import AgentConfigService
from workbench.services.orchestrator.service import OrchestratorService
from workbench.services.storage.audit import AuditStore
from workbench.services.storage.stores import RunStore, ToolStore, UsageStore

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    app.state.settings = settings

    db_path = settings.sqlite_path()
    audit = AuditStore(db_path)
    run_store = RunStore(db_path)
    tool_store = ToolStore(db_path)
    usage_store = UsageStore(db_path)

    client = OllamaClient(settings.ollama_base_url, settings.ollama_timeout_seconds)
    launchd = LaunchdAdapter(settings.ollama_launchd_label, settings.ollama_plist_path)
    manager = ModelManager(settings, client, launchd, audit, PullRegistry())

    gateway = ModelGateway(settings, usage_store)
    tools = ToolService(tool_store, settings)
    await tools.seed_builtins()
    agents = AgentConfigService(db_path.parent / "agent_overrides.json")
    orchestrator = OrchestratorService(settings, gateway, run_store, tools, agents)

    app.state.model_manager = manager
    app.state.gateway = gateway
    app.state.tools = tools
    app.state.agents = agents
    app.state.orchestrator = orchestrator
    app.state.run_store = run_store
    app.state.tool_store = tool_store
    app.state.usage_store = usage_store
    logger.info(
        "workbench ready (ollama=%s, launchd_available=%s, auth=%s)",
        settings.ollama_base_url, launchd.available, bool(settings.auth_token),
    )
    try:
        yield
    finally:
        await orchestrator.aclose()
        await gateway.aclose()
        await manager.aclose()
        logger.info("workbench closed")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid4().hex[:12]
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["x-request-id"] = request_id
        return response


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.add_middleware(AuthMiddleware, token=settings.auth_token, api_prefix=settings.api_prefix)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIdMiddleware)
    app.include_router(api_router, prefix=settings.api_prefix)

    @app.exception_handler(WorkbenchError)
    async def workbench_error_handler(request: Request, exc: WorkbenchError) -> JSONResponse:
        logger.warning("workbench error: %s %s", exc.code, exc.message)
        return JSONResponse(status_code=exc.http_status, content=exc.to_payload())

    # Serve the built frontend at root when present (Docker image); dev uses Vite.
    dist = Path(settings.frontend_dist)
    if (dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
        logger.info("serving frontend from %s at /", dist)
    else:
        @app.get("/", include_in_schema=False)
        async def root() -> dict[str, str]:
            return {
                "name": settings.app_name,
                "version": __version__,
                "docs": "/docs",
                "health": f"{settings.api_prefix}/health",
            }

    return app


app = create_app()