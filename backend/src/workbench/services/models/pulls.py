"""In-memory pull job registry. Pull progress is streamed to clients via SSE."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from workbench.core.errors import ConflictError, NotFoundError

logger = logging.getLogger(__name__)

MAX_FINISHED_JOBS = 20


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class PullJob:
    id: str
    name: str
    status: str = "running"  # running | succeeded | failed | cancelled
    progress: dict | None = None
    error: str | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    task: asyncio.Task | None = None

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "progress": self.progress,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def touch(self) -> None:
        self.updated_at = _now()


class PullRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, PullJob] = {}

    def create(self, name: str) -> PullJob:
        for job in self._jobs.values():
            if job.name == name and job.status == "running":
                raise ConflictError(f"模型 {name} 已有进行中的拉取任务。", details={"job_id": job.id})
        job = PullJob(id=uuid4().hex[:12], name=name)
        self._jobs[job.id] = job
        self._prune()
        return job

    def get(self, job_id: str) -> PullJob:
        job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError(f"拉取任务不存在：{job_id}")
        return job

    def list(self) -> list[dict]:
        return [job.snapshot() for job in self._jobs.values()]

    def cancel(self, job_id: str) -> PullJob:
        job = self.get(job_id)
        if job.status != "running":
            raise ConflictError(f"任务已处于终态（{job.status}），无法取消。")
        if job.task is not None:
            job.task.cancel()
        job.status = "cancelled"
        job.touch()
        return job

    def _prune(self) -> None:
        finished = [j for j in self._jobs.values() if j.status != "running"]
        finished.sort(key=lambda j: j.updated_at)
        for job in finished[:-MAX_FINISHED_JOBS] if len(finished) > MAX_FINISHED_JOBS else []:
            self._jobs.pop(job.id, None)