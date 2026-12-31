"""Aggregate API routers."""

from fastapi import APIRouter

from workbench.api.routes.agents import router as agents_router
from workbench.api.routes.dashboard import router as dashboard_router
from workbench.api.routes.gateway import router as gateway_router
from workbench.api.routes.health import router as health_router
from workbench.api.routes.models import router as models_router
from workbench.api.routes.runs import router as runs_router
from workbench.api.routes.tools import router as tools_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(models_router)
api_router.include_router(gateway_router)
api_router.include_router(runs_router)
api_router.include_router(agents_router)
api_router.include_router(tools_router)
api_router.include_router(dashboard_router)