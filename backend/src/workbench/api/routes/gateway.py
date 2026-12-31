"""Gateway status and direct chat (OpenAI-style messages via litellm.Router)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from workbench.api.deps import get_gateway
from workbench.schemas.workbench import ChatRequest, ChatResponse
from workbench.services.gateway.router import ModelGateway

router = APIRouter(prefix="/gateway", tags=["gateway"])

GatewayDep = Annotated[ModelGateway, Depends(get_gateway)]


@router.get("/status")
async def gateway_status(gateway: GatewayDep) -> dict:
    return gateway.status()


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, gateway: GatewayDep) -> ChatResponse:
    result = await gateway.completion(
        body.target,
        [m.model_dump() for m in body.messages],
        agent="chat",
        temperature=body.temperature,
        max_tokens=body.max_tokens,
    )
    return ChatResponse(
        content=result.content,
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
    )