"""Tool registry routes: list, register HTTP tool, delete, test-execute."""

from typing import Annotated

from fastapi import APIRouter, Depends

from workbench.api.deps import get_tools
from workbench.schemas.workbench import HttpToolSpec, ToolTestRequest
from workbench.services.integrations.registry import ToolService

router = APIRouter(prefix="/tools", tags=["tools"])

ToolsDep = Annotated[ToolService, Depends(get_tools)]


@router.get("")
async def list_tools(tools: ToolsDep) -> list[dict]:
    return await tools.list_tools()


@router.post("", status_code=201)
async def register_tool(body: HttpToolSpec, tools: ToolsDep) -> dict:
    return await tools.register_http(body.model_dump())


@router.delete("/{name}")
async def delete_tool(name: str, tools: ToolsDep) -> dict:
    await tools.delete(name)
    return {"ok": True, "name": name}


@router.post("/{name}/test")
async def test_tool(name: str, body: ToolTestRequest, tools: ToolsDep) -> dict:
    return await tools.execute(name, body.args, approved=body.approved)