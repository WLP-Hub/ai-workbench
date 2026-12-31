"""Request/response schemas for gateway, runs, agents and tools."""

from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=32000)


class ChatRequest(BaseModel):
    target: str = Field(default="default", max_length=120)
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    temperature: float = Field(default=0.3, ge=0, le=2)
    max_tokens: int = Field(default=2048, ge=1, le=8192)


class ChatResponse(BaseModel):
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int


class RunCreateRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    title: str = Field(default="", max_length=120)


class ApproveRequest(BaseModel):
    approved: bool
    note: str = Field(default="", max_length=500)


class HttpToolSpec(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    url: str = Field(min_length=8, max_length=2000)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    description: str = Field(default="", max_length=500)
    headers: dict[str, str] = Field(default_factory=dict)
    requires_approval: bool | None = None
    timeout_seconds: float = Field(default=15, ge=1, le=60)
    enabled: bool = True


class ToolTestRequest(BaseModel):
    args: dict = Field(default_factory=dict)
    approved: bool = False


class AgentPatch(BaseModel):
    group: str | None = Field(default=None, max_length=80)
    system: str | None = Field(default=None, max_length=4000)
    enabled: bool | None = None