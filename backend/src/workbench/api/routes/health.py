"""System health endpoint. No external dependencies are checked in the skeleton."""

from fastapi import APIRouter

from workbench import __version__
from workbench.schemas.common import HealthResponse

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", service="workbench-backend", version=__version__)