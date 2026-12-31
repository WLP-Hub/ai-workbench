"""Domain schemas for model management (P1). Shared by services and API routes."""

from typing import Literal

from pydantic import BaseModel, Field

Ownership = Literal["launchd", "external", "none"]
PullStatus = Literal["running", "succeeded", "failed", "cancelled"]


class LaunchdJobState(BaseModel):
    loaded: bool
    state: str
    pid: int | None = None
    runs: int | None = None
    last_exit_code: int | None = None


class ServiceStatus(BaseModel):
    label: str
    api_online: bool
    version: str | None = None
    ownership: Ownership
    conflict: bool = False
    message: str | None = None
    launchd: LaunchdJobState


class ServiceActionResponse(BaseModel):
    ok: bool
    message: str
    service: ServiceStatus


class ResidentInfo(BaseModel):
    size_bytes: int = 0
    size_vram_bytes: int = 0
    expires_at: str | None = None
    context_length: int | None = None


class ModelInfo(BaseModel):
    name: str
    size_bytes: int = 0
    size_gb: float = 0.0
    parameter_size: str | None = None
    quantization_level: str | None = None
    family: str | None = None
    families: list[str] = Field(default_factory=list)
    modified_at: str | None = None
    is_large: bool = False
    is_embedding: bool = False
    resident: ResidentInfo | None = None


class ModelActionResponse(BaseModel):
    ok: bool
    name: str
    message: str


class PullProgress(BaseModel):
    status: str = ""
    total: int | None = None
    completed: int | None = None
    percent: float | None = None


class PullJobState(BaseModel):
    id: str
    name: str
    status: PullStatus
    progress: PullProgress | None = None
    error: str | None = None
    created_at: str
    updated_at: str


class AuditEvent(BaseModel):
    id: int
    ts: str
    action: str
    target: str
    status: str
    detail: dict = Field(default_factory=dict)


# -- request bodies ---------------------------------------------------------


class PullRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200, examples=["qwen3:4b"])


class LoadRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    keep_alive: str | None = Field(default=None, examples=["5m", "30m", "-1"])


class UnloadRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class DeleteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    confirm: bool = False