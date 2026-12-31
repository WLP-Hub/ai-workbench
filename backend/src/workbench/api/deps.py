"""Shared API dependencies."""

from fastapi import Request

from workbench.services.gateway.router import ModelGateway
from workbench.services.integrations.registry import ToolService
from workbench.services.models.manager import ModelManager
from workbench.services.orchestrator.agents import AgentConfigService
from workbench.services.orchestrator.service import OrchestratorService
from workbench.services.storage.stores import RunStore, ToolStore, UsageStore


def get_model_manager(request: Request) -> ModelManager:
    return request.app.state.model_manager


def get_gateway(request: Request) -> ModelGateway:
    return request.app.state.gateway


def get_orchestrator(request: Request) -> OrchestratorService:
    return request.app.state.orchestrator


def get_tools(request: Request) -> ToolService:
    return request.app.state.tools


def get_agents(request: Request) -> AgentConfigService:
    return request.app.state.agents


def get_run_store(request: Request) -> RunStore:
    return request.app.state.run_store


def get_tool_store(request: Request) -> ToolStore:
    return request.app.state.tool_store


def get_usage_store(request: Request) -> UsageStore:
    return request.app.state.usage_store