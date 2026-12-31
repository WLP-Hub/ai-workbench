"""Model management service (P1).

Combines the Ollama API client and the launchd adapter into honest service
ownership reporting, service start/stop/restart, model lifecycle operations,
streaming pulls, a 16GB memory guard and an append-only audit trail.

Rules:
- Process ownership belongs to launchd. If the API port is held by an external
  process (e.g. the Ollama desktop app), we report the conflict and refuse to
  start/restart instead of killing anything.
- Large models (>= threshold) get a single-residency guard: loading a second
  large model while another is resident is rejected with 409.
"""

import asyncio
import logging

from workbench.core.config import Settings
from workbench.core.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    WorkbenchError,
)
from workbench.schemas.models import (
    LaunchdJobState,
    ModelActionResponse,
    ModelInfo,
    ResidentInfo,
    ServiceActionResponse,
    ServiceStatus,
)
from workbench.services.models.launchd import LaunchdAdapter
from workbench.services.models.ollama_client import OllamaClient
from workbench.services.models.pulls import PullJob, PullRegistry
from workbench.services.storage.audit import AuditStore

logger = logging.getLogger(__name__)

_EMBED_PREFIXES = (
    "bge", "nomic-embed", "mxbai-embed", "all-minilm",
    "snowflake-arctic-embed", "gte-", "e5-", "embed",
)
_EXTERNAL_MSG = (
    "11434 端口被外部进程占用（通常是 Ollama 桌面 App）。"
    "请先退出桌面应用，再由工作台通过 launchd 启动服务。"
)


def _is_embedding(model: dict) -> bool:
    details = model.get("details", {}) or {}
    families = details.get("families") or []
    if any(f in ("bert", "nomic-bert") for f in families):
        return True
    name = str(model.get("name", "")).lower()
    return any(name.startswith(prefix) for prefix in _EMBED_PREFIXES)


class ModelManager:
    def __init__(
        self,
        settings: Settings,
        client: OllamaClient,
        launchd: LaunchdAdapter,
        audit: AuditStore,
        pulls: PullRegistry,
    ) -> None:
        self._settings = settings
        self._client = client
        self._launchd = launchd
        self._audit = audit
        self._pulls = pulls
        self._load_lock = asyncio.Semaphore(1)
        self._large_threshold_bytes = int(settings.large_model_threshold_gb * 1e9)

    # -- service status & lifecycle -----------------------------------------

    async def _probe_api(self) -> tuple[bool, str | None]:
        try:
            version = await self._client.version()
            return True, version
        except WorkbenchError:
            return False, None

    async def service_status(self) -> ServiceStatus:
        job = await self._launchd.job_state()
        api_online, version = await self._probe_api()
        if api_online:
            ownership = "launchd" if job.get("pid") else "external"
        else:
            ownership = "none"
        conflict = bool(job.get("loaded") and api_online and not job.get("pid"))
        message = None
        if conflict:
            message = _EXTERNAL_MSG
        elif ownership == "external" and not self._launchd.available:
            message = "API 在线：Ollama 运行在宿主机（容器内不管理服务进程）。模型级操作可正常使用。"
        return ServiceStatus(
            label=self._launchd.label,
            api_online=api_online,
            version=version,
            ownership=ownership,
            conflict=conflict,
            message=message,
            launchd=LaunchdJobState(**job),
        )

    async def _wait_api_online(self) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.service_action_wait_seconds
        while loop.time() < deadline:
            online, _ = await self._probe_api()
            if online:
                return True
            await asyncio.sleep(0.5)
        return False

    def _require_service_control(self) -> None:
        if not self._launchd.available:
            raise BadRequestError(
                "当前环境无 launchctl（如 Docker 容器）：服务启停请在宿主机操作；"
                "模型加载/卸载/拉取/删除不受影响。"
            )

    async def start_service(self) -> ServiceActionResponse:
        self._require_service_control()
        status = await self.service_status()
        if status.api_online and status.ownership == "external":
            await self._audit.record("service.start", status.label, "conflict")
            raise ConflictError(_EXTERNAL_MSG)
        try:
            if not status.launchd.loaded:
                await self._launchd.bootstrap()
            else:
                await self._launchd.kickstart(restart=False)
            online = await self._wait_api_online()
        except WorkbenchError as exc:
            await self._audit.record("service.start", status.label, "error", {"message": exc.message})
            raise
        new_status = await self.service_status()
        ok = online and new_status.api_online
        message = "服务已启动。" if ok else "已触发启动，但 API 在等待窗口内未上线，请查看服务日志。"
        await self._audit.record("service.start", status.label, "ok" if ok else "timeout")
        return ServiceActionResponse(ok=ok, message=message, service=new_status)

    async def stop_service(self) -> ServiceActionResponse:
        self._require_service_control()
        try:
            await self._launchd.bootout()
        except WorkbenchError as exc:
            await self._audit.record("service.stop", self._launchd.label, "error",
                                     {"message": exc.message})
            raise
        new_status = await self.service_status()
        if new_status.api_online:
            message = "launchd 任务已卸载，但 API 仍在线：端口由外部进程（如桌面 App）持有。"
        else:
            message = "服务已停止。"
        await self._audit.record("service.stop", self._launchd.label, "ok",
                                 {"api_still_online": new_status.api_online})
        return ServiceActionResponse(ok=True, message=message, service=new_status)

    async def restart_service(self) -> ServiceActionResponse:
        self._require_service_control()
        status = await self.service_status()
        if status.api_online and status.ownership == "external":
            await self._audit.record("service.restart", status.label, "conflict")
            raise ConflictError(_EXTERNAL_MSG)
        try:
            if status.launchd.loaded:
                # In-place restart (kickstart -k): job stays loaded, so no window where the
                # service is down if a subsequent bootstrap is rejected.
                await self._launchd.kickstart(restart=True)
            else:
                await self._launchd.bootstrap()
            online = await self._wait_api_online()
        except WorkbenchError as exc:
            await self._audit.record("service.restart", status.label, "error",
                                     {"message": exc.message})
            raise
        new_status = await self.service_status()
        ok = online and new_status.api_online
        message = "服务已重启。" if ok else "已触发重启，但 API 在等待窗口内未上线，请查看服务日志。"
        await self._audit.record("service.restart", status.label, "ok" if ok else "timeout")
        return ServiceActionResponse(ok=ok, message=message, service=new_status)

    # -- model inventory ------------------------------------------------------

    async def list_models(self) -> list[ModelInfo]:
        tags, ps = await asyncio.gather(self._client.tags(), self._client.ps())
        resident_by_name = {m.get("name"): m for m in ps}
        models: list[ModelInfo] = []
        for raw in tags:
            name = raw.get("name", "")
            details = raw.get("details", {}) or {}
            size = int(raw.get("size", 0))
            resident_raw = resident_by_name.get(name)
            models.append(
                ModelInfo(
                    name=name,
                    size_bytes=size,
                    size_gb=round(size / 1e9, 2),
                    parameter_size=details.get("parameter_size"),
                    quantization_level=details.get("quantization_level"),
                    family=details.get("family"),
                    families=details.get("families") or [],
                    modified_at=raw.get("modified_at"),
                    is_large=size >= self._large_threshold_bytes,
                    is_embedding=_is_embedding(raw),
                    resident=(
                        ResidentInfo(
                            size_bytes=int(resident_raw.get("size", 0)),
                            size_vram_bytes=int(resident_raw.get("size_vram", 0)),
                            expires_at=resident_raw.get("expires_at"),
                            context_length=(resident_raw.get("context_length")
                                            or (resident_raw.get("details", {}) or {}).get("context_length")),
                        )
                        if resident_raw
                        else None
                    ),
                )
            )
        return models

    async def resident_models(self) -> list[dict]:
        return await self._client.ps()

    async def _find_model(self, name: str) -> dict:
        for raw in await self._client.tags():
            if raw.get("name") == name:
                return raw
        raise NotFoundError(f"模型不存在：{name}")

    # -- model lifecycle ------------------------------------------------------

    async def _check_large_guard(self, name: str, raw: dict) -> None:
        if int(raw.get("size", 0)) < self._large_threshold_bytes:
            return
        ps = await self._client.ps()
        blockers = [
            m.get("name", "?")
            for m in ps
            if int(m.get("size", 0)) >= self._large_threshold_bytes and m.get("name") != name
        ]
        if blockers:
            raise ConflictError(
                "16GB 内存护栏：已有大模型驻留，请先卸载后再加载。",
                details={"resident_large": blockers, "requested": name},
            )

    async def load_model(self, name: str, keep_alive: str | None = None) -> ModelActionResponse:
        raw = await self._find_model(name)
        try:
            await self._check_large_guard(name, raw)
        except WorkbenchError as exc:
            await self._audit.record("model.load", name, "conflict", {"message": exc.message})
            raise
        ttl = keep_alive or self._settings.model_keep_alive
        async with self._load_lock:
            try:
                if _is_embedding(raw):
                    await self._client.embed(name, keep_alive=ttl)
                else:
                    await self._client.generate(name, prompt="", keep_alive=ttl)
            except WorkbenchError as exc:
                await self._audit.record("model.load", name, "error", {"message": exc.message})
                raise
        await self._audit.record("model.load", name, "ok", {"keep_alive": ttl})
        return ModelActionResponse(ok=True, name=name, message=f"已加载（keep_alive={ttl}）。")

    async def unload_model(self, name: str) -> ModelActionResponse:
        raw = await self._find_model(name)
        try:
            if _is_embedding(raw):
                await self._client.embed(name, keep_alive=0)
            else:
                await self._client.generate(name, prompt="", keep_alive=0)
        except WorkbenchError as exc:
            await self._audit.record("model.unload", name, "error", {"message": exc.message})
            raise
        await self._audit.record("model.unload", name, "ok")
        return ModelActionResponse(ok=True, name=name, message="已卸载（keep_alive=0）。")

    async def delete_model(self, name: str, confirm: bool) -> ModelActionResponse:
        if not confirm:
            raise BadRequestError("删除模型需要二次确认（confirm=true）。")
        try:
            await self._client.delete(name)
        except WorkbenchError as exc:
            await self._audit.record("model.delete", name, "error", {"message": exc.message})
            raise
        await self._audit.record("model.delete", name, "ok")
        return ModelActionResponse(ok=True, name=name, message="模型已删除。")

    # -- pulls ----------------------------------------------------------------

    async def start_pull(self, name: str) -> dict:
        job = self._pulls.create(name)
        job.task = asyncio.create_task(self._run_pull(job))
        await self._audit.record("model.pull.start", name, "ok", {"job_id": job.id})
        return job.snapshot()

    async def _run_pull(self, job: PullJob) -> None:
        try:
            async for event in self._client.pull_stream(job.name):
                total = event.get("total")
                completed = event.get("completed")
                percent = None
                if total and completed is not None:
                    percent = round(completed / total * 100, 1)
                job.progress = {
                    "status": event.get("status", ""),
                    "total": total,
                    "completed": completed,
                    "percent": percent,
                }
                job.touch()
            job.status = "succeeded"
            await self._audit.record("model.pull", job.name, "ok", {"job_id": job.id})
        except asyncio.CancelledError:
            job.status = "cancelled"
            await self._audit.record("model.pull", job.name, "cancelled", {"job_id": job.id})
        except WorkbenchError as exc:
            job.status = "failed"
            job.error = exc.message
            await self._audit.record("model.pull", job.name, "error",
                                     {"job_id": job.id, "message": exc.message})
        except Exception as exc:  # background task must not die silently
            logger.exception("pull job %s crashed", job.id)
            job.status = "failed"
            job.error = str(exc)
            await self._audit.record("model.pull", job.name, "error",
                                     {"job_id": job.id, "message": str(exc)})
        finally:
            job.touch()

    def cancel_pull(self, job_id: str) -> dict:
        return self._pulls.cancel(job_id).snapshot()

    def get_pull(self, job_id: str) -> dict:
        return self._pulls.get(job_id).snapshot()

    def list_pulls(self) -> list[dict]:
        return self._pulls.list()

    # -- audit ------------------------------------------------------------------

    async def audit_events(self, limit: int = 50) -> list[dict]:
        return await self._audit.recent(limit)

    async def aclose(self) -> None:
        await self._client.aclose()