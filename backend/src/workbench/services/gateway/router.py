"""Model gateway built on litellm.Router.

- Every local Ollama model is registered as `local/<name>` (ollama_chat provider).
- Groups in config/gateway.yaml define ordered fallback chains; the gateway tries
  each model in order and records usage for budgeting.
- Cloud providers are optional and read keys from environment variables only.
"""

import logging
import os
from dataclasses import dataclass
from pathlib import Path

import litellm
import yaml
from litellm import Router

from workbench.core.config import Settings
from workbench.core.errors import BudgetExceededError, NotFoundError, UpstreamError
from workbench.services.storage.stores import UsageStore

logger = logging.getLogger(__name__)

litellm.suppress_debug_info = True
litellm.telemetry = False


@dataclass
class ChatResult:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int


class RunBudget:
    """Per-run token budget shared by all agents in one run."""

    def __init__(self, max_tokens: int) -> None:
        self.max_tokens = max_tokens
        self.used = 0

    def consume(self, tokens: int) -> None:
        if self.used + tokens > self.max_tokens:
            raise BudgetExceededError(
                f"运行 Token 预算已用尽（{self.used}/{self.max_tokens}）。",
                details={"used": self.used, "max": self.max_tokens},
            )
        self.used += tokens


class ModelGateway:
    def __init__(self, settings: Settings, usage_store: UsageStore) -> None:
        self._settings = settings
        self._usage = usage_store
        self._config = self._load_config(Path(settings.gateway_config_path))
        self._router = self._build_router()

    def _load_config(self, path: Path) -> dict:
        if not path.exists():
            logger.warning("gateway config missing at %s; using defaults", path)
            return {"groups": {"default": ["qwen3:4b"]}, "cloud": []}
        with path.open("r", encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}

    def _build_router(self) -> Router:
        api_base = self._settings.ollama_base_url
        timeout = self._settings.gateway_timeout_seconds
        # qwen3-family thinking models burn tokens on reasoning; default off for
        # snappy local orchestration. Override with local.think in gateway.yaml.
        think = bool((self._config.get("local") or {}).get("think", False))
        model_list: list[dict] = []
        seen: set[str] = set()
        for chain in (self._config.get("groups") or {}).values():
            for name in chain:
                key = f"local/{name}"
                if key in seen:
                    continue
                seen.add(key)
                model_list.append({
                    "model_name": key,
                    "litellm_params": {
                        "model": f"ollama_chat/{name}",
                        "api_base": api_base,
                        "timeout": timeout,
                        "num_retries": 1,
                        "think": think,
                    },
                })
        for entry in self._config.get("cloud") or []:
            key_env = entry.get("api_key_env", "")
            api_key = os.environ.get(key_env, "") if key_env else ""
            if not api_key:
                logger.info("cloud model %s skipped: env %s unset", entry.get("name"), key_env)
                continue
            params: dict = {"model": entry["model"], "api_key": api_key, "timeout": timeout}
            if entry.get("api_base"):
                params["api_base"] = entry["api_base"]
            model_list.append({"model_name": f"cloud/{entry['name']}", "litellm_params": params})
        if not model_list:
            raise UpstreamError("网关没有任何可用模型，请检查 config/gateway.yaml 与 Ollama。")
        self._model_names = {m["model_name"] for m in model_list}
        return Router(
            model_list=model_list,
            set_verbose=False,
            allowed_fails=3,
            cooldown_time=30,
            routing_strategy="simple-shuffle",
        )

    def _resolve_chain(self, target: str) -> list[str]:
        groups = self._config.get("groups") or {}
        if target in groups:
            return [f"local/{name}" for name in groups[target]]
        known = self._model_names
        if target in known:
            return [target]
        raise NotFoundError(f"未知模型组或模型：{target}", details={"available": sorted(known)})

    async def completion(
        self,
        target: str,
        messages: list[dict],
        *,
        agent: str = "",
        run_id: str = "",
        budget: RunBudget | None = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> ChatResult:
        chain = self._resolve_chain(target)
        last_error: Exception | None = None
        for model_name in chain:
            try:
                response = await self._router.acompletion(
                    model=model_name,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                usage = getattr(response, "usage", None)
                prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
                completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
                if budget is not None:
                    budget.consume(prompt_tokens + completion_tokens)
                await self._usage.record(
                    model_name, agent, run_id, prompt_tokens, completion_tokens
                )
                content = response.choices[0].message.content or ""
                return ChatResult(content, model_name, prompt_tokens, completion_tokens)
            except BudgetExceededError:
                raise
            except Exception as exc:  # noqa: BLE001 - try next model in chain
                last_error = exc
                logger.warning("gateway model %s failed: %s; trying next", model_name, exc)
        raise UpstreamError(
            f"模型链全部失败（{target}）：{last_error}",
            details={"chain": chain},
        )

    def status(self) -> dict:
        groups = self._config.get("groups") or {}
        cloud = [
            {"name": f"cloud/{e['name']}", "configured": bool(os.environ.get(e.get("api_key_env", ""), ""))}
            for e in self._config.get("cloud") or []
        ]
        return {
            "provider": "litellm.Router",
            "ollama_base_url": self._settings.ollama_base_url,
            "groups": {name: [f"local/{m}" for m in chain] for name, chain in groups.items()},
            "models": sorted(self._model_names),
            "cloud": cloud,
        }

    async def aclose(self) -> None:
        close = getattr(self._router, "aclose", None)
        if close is not None:
            try:
                await close()
            except Exception:
                logger.debug("router aclose failed", exc_info=True)