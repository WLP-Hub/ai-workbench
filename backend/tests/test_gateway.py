"""Gateway tests: fallback chains, budget enforcement, usage recording."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.fakes import make_settings
from workbench.core.errors import BudgetExceededError, NotFoundError, UpstreamError
from workbench.services.gateway.router import ModelGateway, RunBudget
from workbench.services.storage.stores import UsageStore


def make_gateway(tmp_path, monkeypatch, config_text=None):
    config = tmp_path / "gateway.yaml"
    config.write_text(
        config_text
        or "groups:\n  default: [qwen3:8b, qwen3:4b]\n  fast: [qwen3:4b]\ncloud: []\n",
        encoding="utf-8",
    )
    settings = make_settings(tmp_path, gateway_config_path=str(config))
    usage = UsageStore(settings.sqlite_path())
    return ModelGateway(settings, usage), usage


def test_fallback_chain(monkeypatch, tmp_path):
    gateway, usage = make_gateway(tmp_path, monkeypatch)
    attempts = []

    async def fake_acompletion(*, model, messages, **kwargs):
        attempts.append(model)
        if model == "local/qwen3:8b":
            raise RuntimeError("model overloaded")
        return SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=7),
            choices=[SimpleNamespace(message=SimpleNamespace(content="来自回退模型"))],
        )

    monkeypatch.setattr(gateway._router, "acompletion", fake_acompletion)
    result = asyncio.run(gateway.completion("default", [{"role": "user", "content": "hi"}]))
    assert attempts == ["local/qwen3:8b", "local/qwen3:4b"]
    assert result.content == "来自回退模型"
    assert result.prompt_tokens == 5
    summary = asyncio.run(usage.summary())
    assert summary["total_tokens"] == 12


def test_all_models_fail(monkeypatch, tmp_path):
    gateway, _ = make_gateway(tmp_path, monkeypatch)

    async def always_fail(**kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(gateway._router, "acompletion", always_fail)
    with pytest.raises(UpstreamError):
        asyncio.run(gateway.completion("default", [{"role": "user", "content": "hi"}]))


def test_unknown_target(tmp_path):
    gateway, _ = make_gateway(tmp_path, None)
    with pytest.raises(NotFoundError):
        asyncio.run(gateway.completion("nope", [{"role": "user", "content": "hi"}]))


def test_budget_enforced(monkeypatch, tmp_path):
    gateway, _ = make_gateway(tmp_path, monkeypatch)

    async def ok(**kwargs):
        return SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=50, completion_tokens=50),
            choices=[SimpleNamespace(message=SimpleNamespace(content="x"))],
        )

    monkeypatch.setattr(gateway._router, "acompletion", ok)
    budget = RunBudget(150)
    asyncio.run(gateway.completion("fast", [{"role": "user", "content": "1"}], budget=budget))
    with pytest.raises(BudgetExceededError):
        asyncio.run(gateway.completion("fast", [{"role": "user", "content": "2"}], budget=budget))