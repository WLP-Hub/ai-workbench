"""Async Ollama HTTP API client.

Only talks to the Ollama REST API; never manages processes. All transport and
upstream failures are converted into typed Workbench errors.
"""

import json
import logging
from collections.abc import AsyncIterator

import httpx

from workbench.core.errors import NotFoundError, ServiceUnavailableError, UpstreamError

logger = logging.getLogger(__name__)

_UNAVAILABLE_MSG = "Ollama 服务不可达（127.0.0.1:11434）。请先在模型管理中启动服务。"


class OllamaClient:
    def __init__(self, base_url: str, timeout_seconds: float = 15.0) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds)

    async def aclose(self) -> None:
        await self._client.aclose()

    # -- low-level helpers -------------------------------------------------

    async def _get(self, path: str) -> dict:
        try:
            response = await self._client.get(path)
        except httpx.TransportError as exc:
            raise ServiceUnavailableError(_UNAVAILABLE_MSG) from exc
        return self._parse(response)

    async def _post(self, path: str, payload: dict) -> dict:
        try:
            response = await self._client.post(path, json=payload)
        except httpx.TransportError as exc:
            raise ServiceUnavailableError(_UNAVAILABLE_MSG) from exc
        return self._parse(response)

    @staticmethod
    def _parse(response: httpx.Response) -> dict:
        if response.status_code == 404:
            raise NotFoundError("Ollama 返回 404：目标模型或接口不存在。")
        if response.status_code >= 400:
            try:
                detail = response.json().get("error", response.text)
            except ValueError:
                detail = response.text
            raise UpstreamError(f"Ollama 接口错误（HTTP {response.status_code}）：{detail}")
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamError("Ollama 返回了无法解析的响应。") from exc

    # -- read APIs ----------------------------------------------------------

    async def version(self) -> str:
        data = await self._get("/api/version")
        return str(data.get("version", "unknown"))

    async def tags(self) -> list[dict]:
        data = await self._get("/api/tags")
        return list(data.get("models", []))

    async def ps(self) -> list[dict]:
        data = await self._get("/api/ps")
        return list(data.get("models", []))

    async def show(self, name: str) -> dict:
        return await self._post("/api/show", {"name": name})

    # -- mutating APIs ------------------------------------------------------

    async def delete(self, name: str) -> None:
        try:
            response = await self._client.request("DELETE", "/api/delete", json={"name": name})
        except httpx.TransportError as exc:
            raise ServiceUnavailableError(_UNAVAILABLE_MSG) from exc
        if response.status_code == 404:
            raise NotFoundError(f"模型不存在：{name}")
        if response.status_code >= 400:
            raise UpstreamError(f"删除模型失败（HTTP {response.status_code}）：{response.text}")

    async def generate(self, model: str, prompt: str = "", keep_alive: str | int | None = None) -> dict:
        payload: dict = {"model": model, "prompt": prompt, "stream": False}
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive
        return await self._post("/api/generate", payload)

    async def embed(self, model: str, text: str = "ping", keep_alive: str | int | None = None) -> dict:
        payload: dict = {"model": model, "input": text}
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive
        return await self._post("/api/embed", payload)

    async def pull_stream(self, name: str) -> AsyncIterator[dict]:
        """Stream NDJSON progress events from /api/pull."""
        try:
            async with self._client.stream(
                "POST", "/api/pull", json={"name": name, "stream": True}, timeout=None
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise UpstreamError(f"拉取模型失败（HTTP {response.status_code}）：{body}")
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        logger.warning("skip unparsable pull event: %s", line[:200])
                        continue
                    if "error" in event:
                        raise UpstreamError(f"拉取模型失败：{event['error']}")
                    yield event
        except httpx.TransportError as exc:
            raise ServiceUnavailableError(_UNAVAILABLE_MSG) from exc