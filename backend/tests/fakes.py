"""Fakes for Ollama API and launchd, plus a manager factory for tests."""

import asyncio

from workbench.core.config import Settings
from workbench.services.gateway.router import ChatResult
from workbench.services.models.launchd import LaunchdAdapter
from workbench.services.models.manager import ModelManager
from workbench.services.models.pulls import PullRegistry
from workbench.services.storage.audit import AuditStore


class FakeOllamaClient:
    def __init__(
        self,
        *,
        online: bool = True,
        version: str = "0.40.26",
        models: list[dict] | None = None,
        resident: list[dict] | None = None,
        pull_events: list[dict] | None = None,
        pull_block: bool = False,
    ) -> None:
        self.online = online
        self._version = version
        self._models = models if models is not None else []
        self._resident = resident if resident is not None else []
        self._pull_events = pull_events or [{"status": "success"}]
        self._pull_block = pull_block
        self.calls: list[tuple] = []

    async def aclose(self) -> None:
        pass

    async def version(self) -> str:
        if not self.online:
            from workbench.core.errors import ServiceUnavailableError

            raise ServiceUnavailableError("offline")
        return self._version

    async def tags(self) -> list[dict]:
        return self._models

    async def ps(self) -> list[dict]:
        return self._resident

    async def delete(self, name: str) -> None:
        self.calls.append(("delete", name))
        self._models = [m for m in self._models if m.get("name") != name]

    async def generate(self, model: str, prompt: str = "", keep_alive=None) -> dict:
        self.calls.append(("generate", model, keep_alive))
        return {"done": True}

    async def embed(self, model: str, text: str = "ping", keep_alive=None) -> dict:
        self.calls.append(("embed", model, keep_alive))
        return {"embeddings": [[0.0]]}

    async def pull_stream(self, name: str):
        self.calls.append(("pull", name))
        for event in self._pull_events:
            yield event
        if self._pull_block:
            await asyncio.sleep(3600)


class FakeLaunchd(LaunchdAdapter):
    def __init__(self, *, loaded: bool = True, pid: int | None = None,
                 state: str = "running") -> None:
        super().__init__("com.wlp.ollama", "/tmp/fake.plist")
        self._state = {"loaded": loaded, "state": state, "pid": pid,
                       "runs": 1, "last_exit_code": 0}
        self.actions: list[str] = []

    async def job_state(self) -> dict:
        return dict(self._state)

    async def bootstrap(self) -> None:
        self.actions.append("bootstrap")
        self._state.update(loaded=True, state="running", pid=4242)

    async def bootout(self) -> None:
        self.actions.append("bootout")
        self._state.update(loaded=False, state="not_loaded", pid=None)

    async def kickstart(self, restart: bool = True) -> None:
        self.actions.append("kickstart")
        self._state.update(pid=4242, state="running")


def make_settings(tmp_path, **overrides) -> Settings:
    base = {
        "_env_file": None,
        "database_url": f"sqlite:///{tmp_path}/audit.db",
        "service_action_wait_seconds": 0.3,
        "large_model_threshold_gb": 4.0,
    }
    base.update(overrides)
    return Settings(**base)


def make_manager(tmp_path, *, client=None, launchd=None, **settings_overrides) -> ModelManager:
    settings = make_settings(tmp_path, **settings_overrides)
    return ModelManager(
        settings,
        client or FakeOllamaClient(),
        launchd or FakeLaunchd(),
        AuditStore(settings.sqlite_path()),
        PullRegistry(),
    )


def model_entry(name: str, size_gb: float, **details) -> dict:
    return {
        "name": name,
        "size": int(size_gb * 1e9),
        "modified_at": "2026-12-31T00:00:00Z",
        "details": {"parameter_size": details.get("parameter_size", "8B"),
                    "quantization_level": "Q4_K_M",
                    "family": details.get("family", "qwen3"),
                    "families": details.get("families", ["qwen3"])},
    }


DEFAULT_PLAN = (
    '```json\n{"subtasks": ['
    '{"id": "t1", "role": "researcher", "instruction": "收集要点", "depends_on": []},'
    '{"id": "t2", "role": "writer", "instruction": "汇总成稿", "depends_on": ["t1"]}'
    "]}\n```"
)


class FakeGateway:
    """Scriptable gateway stand-in. `responder(target, messages, agent, index) -> str`."""

    def __init__(self, responder=None) -> None:
        self.calls: list[tuple] = []
        self._responder = responder or self._default

    @staticmethod
    def _default(target: str, messages: list[dict], agent: str, index: int) -> str:
        user = messages[-1]["content"] if messages else ""
        if agent == "supervisor":
            if user.startswith("目标"):
                return DEFAULT_PLAN
            return "# 最终交付\n\n汇总完成。"
        return f"{agent} 产出：ok"

    async def completion(self, target, messages, *, agent="", run_id="", budget=None,
                         temperature=0.3, max_tokens=2048) -> ChatResult:
        index = len(self.calls)
        self.calls.append((target, agent, run_id))
        content = self._responder(target, messages, agent, index)
        if budget is not None:
            budget.consume(20)
        return ChatResult(content, f"local/fake-{agent or target}", 10, 10)

    def status(self) -> dict:
        return {"provider": "fake", "ollama_base_url": "http://fake",
                "groups": {"default": ["local/fake"]}, "models": ["local/fake"], "cloud": []}

    async def aclose(self) -> None:
        pass