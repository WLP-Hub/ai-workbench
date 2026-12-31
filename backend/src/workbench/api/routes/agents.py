"""Agent role configuration routes."""

from typing import Annotated

from fastapi import APIRouter, Depends

from workbench.api.deps import get_agents, get_orchestrator
from workbench.schemas.workbench import AgentPatch
from workbench.services.orchestrator.agents import AgentConfigService
from workbench.services.orchestrator.service import OrchestratorService

router = APIRouter(prefix="/agents", tags=["agents"])

AgentsDep = Annotated[AgentConfigService, Depends(get_agents)]
OrchestratorDep = Annotated[OrchestratorService, Depends(get_orchestrator)]


@router.get("")
async def list_agents(agents: AgentsDep) -> list[dict]:
    return agents.list()


@router.put("/{role}")
async def update_agent(
    role: str, body: AgentPatch, agents: AgentsDep, orchestrator: OrchestratorDep
) -> dict:
    updated = agents.update(role, body.model_dump(exclude_none=True))
    orchestrator.refresh_roles()
    return updated