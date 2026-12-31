"""Dashboard aggregate: real control-plane state for the overview page."""

from typing import Annotated

from fastapi import APIRouter, Depends

from workbench import __version__
from workbench.api.deps import (
    get_gateway,
    get_model_manager,
    get_orchestrator,
    get_usage_store,
)
from workbench.core.config import get_settings
from workbench.core.errors import WorkbenchError
from workbench.services.gateway.router import ModelGateway
from workbench.services.models.manager import ModelManager
from workbench.services.orchestrator.service import OrchestratorService
from workbench.services.storage.stores import UsageStore

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard")
async def dashboard(
    manager: Annotated[ModelManager, Depends(get_model_manager)],
    gateway: Annotated[ModelGateway, Depends(get_gateway)],
    orchestrator: Annotated[OrchestratorService, Depends(get_orchestrator)],
    usage: Annotated[UsageStore, Depends(get_usage_store)],
) -> dict:
    settings = get_settings()
    service = await manager.service_status()
    models: list = []
    if service.api_online:
        try:
            models = await manager.list_models()
        except WorkbenchError:
            models = []
    runs = await orchestrator.list_runs(200)
    counts: dict[str, int] = {}
    for run in runs:
        counts[run["status"]] = counts.get(run["status"], 0) + 1
    return {
        "version": __version__,
        "auth_enabled": bool(settings.auth_token),
        "service": service.model_dump(),
        "models": {
            "total": len(models),
            "resident": [m.model_dump() for m in models if m.resident],
        },
        "runs": {"total": len(runs), "by_status": counts, "recent": runs[:5]},
        "usage": await usage.summary(),
        "gateway": gateway.status(),
    }