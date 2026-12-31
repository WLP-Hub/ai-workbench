"""Run lifecycle routes: create, list, detail, SSE events, cancel, approve."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from workbench.api.deps import get_orchestrator
from workbench.schemas.workbench import ApproveRequest, RunCreateRequest
from workbench.services.orchestrator.service import OrchestratorService

router = APIRouter(prefix="/runs", tags=["runs"])

OrchestratorDep = Annotated[OrchestratorService, Depends(get_orchestrator)]

TERMINAL = {"succeeded", "failed", "cancelled"}


@router.post("", status_code=202)
async def create_run(body: RunCreateRequest, orchestrator: OrchestratorDep) -> dict:
    return await orchestrator.start_run(body.goal, body.title)


@router.get("")
async def list_runs(
    orchestrator: OrchestratorDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict]:
    return await orchestrator.list_runs(limit)


@router.get("/{run_id}")
async def get_run(run_id: str, orchestrator: OrchestratorDep) -> dict:
    return await orchestrator.get_run(run_id)


@router.post("/{run_id}/cancel")
async def cancel_run(run_id: str, orchestrator: OrchestratorDep) -> dict:
    return await orchestrator.cancel_run(run_id)


@router.post("/{run_id}/approve")
async def approve(run_id: str, body: ApproveRequest, orchestrator: OrchestratorDep) -> dict:
    return await orchestrator.approve(run_id, body.approved, body.note)


@router.get("/{run_id}/events")
async def run_events(run_id: str, request: Request, orchestrator: OrchestratorDep) -> StreamingResponse:
    """SSE: persisted run events plus periodic status; ends at terminal state."""
    await orchestrator.get_run(run_id)  # 404 before streaming starts

    async def stream() -> AsyncIterator[str]:
        after = 0
        while True:
            if await request.is_disconnected():
                break
            events = await orchestrator.run_events(run_id, after)
            for event in events:
                after = event["id"]
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            run = await orchestrator.get_run(run_id)
            status_event = {"type": "run.status", "agent": "", "payload": {
                "status": run["status"], "result": run["result"], "error": run["error"],
                "stats": run["stats"],
            }}
            yield f"data: {json.dumps(status_event, ensure_ascii=False)}\n\n"
            if run["status"] in TERMINAL:
                break
            await asyncio.sleep(0.6)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )