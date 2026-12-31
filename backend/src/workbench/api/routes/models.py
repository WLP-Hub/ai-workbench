"""Model management routes (P1). Controllers stay thin; logic lives in ModelManager."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from workbench.api.deps import get_model_manager
from workbench.schemas.models import (
    AuditEvent,
    DeleteRequest,
    LoadRequest,
    ModelActionResponse,
    ModelInfo,
    PullJobState,
    PullRequest,
    ServiceActionResponse,
    ServiceStatus,
    UnloadRequest,
)
from workbench.services.models.manager import ModelManager

router = APIRouter(prefix="/models", tags=["models"])

ManagerDep = Annotated[ModelManager, Depends(get_model_manager)]


# -- service ------------------------------------------------------------------


@router.get("/service", response_model=ServiceStatus)
async def service_status(manager: ManagerDep) -> ServiceStatus:
    return await manager.service_status()


@router.post("/service/start", response_model=ServiceActionResponse)
async def service_start(manager: ManagerDep) -> ServiceActionResponse:
    return await manager.start_service()


@router.post("/service/stop", response_model=ServiceActionResponse)
async def service_stop(manager: ManagerDep) -> ServiceActionResponse:
    return await manager.stop_service()


@router.post("/service/restart", response_model=ServiceActionResponse)
async def service_restart(manager: ManagerDep) -> ServiceActionResponse:
    return await manager.restart_service()


# -- inventory ------------------------------------------------------------------


@router.get("", response_model=list[ModelInfo])
async def list_models(manager: ManagerDep) -> list[ModelInfo]:
    return await manager.list_models()


@router.get("/resident")
async def resident_models(manager: ManagerDep) -> list[dict]:
    return await manager.resident_models()


@router.get("/audit", response_model=list[AuditEvent])
async def audit_events(
    manager: ManagerDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict]:
    return await manager.audit_events(limit)


# -- lifecycle ------------------------------------------------------------------


@router.post("/load", response_model=ModelActionResponse)
async def load_model(body: LoadRequest, manager: ManagerDep) -> ModelActionResponse:
    return await manager.load_model(body.name, body.keep_alive)


@router.post("/unload", response_model=ModelActionResponse)
async def unload_model(body: UnloadRequest, manager: ManagerDep) -> ModelActionResponse:
    return await manager.unload_model(body.name)


@router.post("/delete", response_model=ModelActionResponse)
async def delete_model(body: DeleteRequest, manager: ManagerDep) -> ModelActionResponse:
    return await manager.delete_model(body.name, body.confirm)


# -- pulls ------------------------------------------------------------------


@router.post("/pull", response_model=PullJobState, status_code=202)
async def start_pull(body: PullRequest, manager: ManagerDep) -> dict:
    return await manager.start_pull(body.name)


@router.get("/pulls", response_model=list[PullJobState])
async def list_pulls(manager: ManagerDep) -> list[dict]:
    return manager.list_pulls()


@router.get("/pulls/{job_id}", response_model=PullJobState)
async def get_pull(job_id: str, manager: ManagerDep) -> dict:
    return manager.get_pull(job_id)


@router.post("/pulls/{job_id}/cancel", response_model=PullJobState)
async def cancel_pull(job_id: str, manager: ManagerDep) -> dict:
    return manager.cancel_pull(job_id)


@router.get("/pulls/{job_id}/events")
async def pull_events(job_id: str, request: Request, manager: ManagerDep) -> StreamingResponse:
    """SSE stream of pull progress; ends after the terminal event."""
    # Validate before streaming starts so unknown jobs return a proper 404.
    manager.get_pull(job_id)

    async def stream() -> AsyncIterator[str]:
        while True:
            if await request.is_disconnected():
                break
            job = manager.get_pull(job_id)
            yield f"data: {json.dumps(job, ensure_ascii=False)}\n\n"
            if job["status"] != "running":
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )