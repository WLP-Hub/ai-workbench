"""Orchestrator tests: plan parsing/fallback, dependency waves, tool rounds,
approval gating, run lifecycle via the service."""

import asyncio

from tests.fakes import FakeGateway, make_settings
from workbench.services.gateway.router import RunBudget
from workbench.services.integrations.registry import ToolService
from workbench.services.orchestrator.agents import AgentConfigService
from workbench.services.orchestrator.engine import (
    EngineDeps,
    Plan,
    Subtask,
    execute_plan,
    make_plan,
)
from workbench.services.orchestrator.service import OrchestratorService
from workbench.services.storage.stores import RunStore, ToolStore


def make_deps(tmp_path, gateway=None, approval=None):
    settings = make_settings(tmp_path)
    tools = ToolService(ToolStore(settings.sqlite_path()), settings)
    asyncio.run(tools.seed_builtins())
    events: list[tuple] = []
    budgets: dict[str, RunBudget] = {}

    async def emit(run_id, type_, agent, payload):
        events.append((type_, agent, payload))

    async def request_approval(run_id, tool, args):
        return approval or {"approved": True, "note": ""}

    def get_budget(run_id):
        return budgets.setdefault(run_id, RunBudget(settings.run_token_budget))

    deps = EngineDeps(
        settings=settings, gateway=gateway or FakeGateway(), tools=tools,
        emit=emit, request_approval=request_approval, get_budget=get_budget,
    )
    return deps, events


def test_plan_parses_and_validates(tmp_path):
    deps, events = make_deps(tmp_path)
    plan = asyncio.run(make_plan("写一份周报", "r1", deps))
    assert [t.id for t in plan.subtasks] == ["t1", "t2"]
    assert any(e[0] == "plan.ready" for e in events)


def test_plan_fallback_on_garbage(tmp_path):
    deps, events = make_deps(tmp_path, gateway=FakeGateway(lambda *a: "我不知道你在说什么"))
    plan = asyncio.run(make_plan("随便做点什么", "r1", deps))
    assert len(plan.subtasks) == 1
    assert plan.subtasks[0].role == "writer"
    assert any(e[0] == "plan.fallback" for e in events)


def test_dependency_waves(tmp_path):
    deps, events = make_deps(tmp_path)
    plan = Plan(subtasks=[
        Subtask(id="a", role="researcher", instruction="调研"),
        Subtask(id="b", role="analyst", instruction="分析", depends_on=["a"]),
        Subtask(id="c", role="writer", instruction="成稿", depends_on=["a", "b"]),
    ])
    results = asyncio.run(execute_plan(plan, "r1", deps))
    assert set(results) == {"a", "b", "c"}
    finished = [e[2]["task_id"] for e in events if e[0] == "worker.finished"]
    assert finished.index("a") < finished.index("b") < finished.index("c")


def test_worker_tool_round_calculator(tmp_path):
    calls = {"n": 0}

    def responder(target, messages, agent, index):
        if agent == "analyst":
            calls["n"] += 1
            if calls["n"] == 1:
                return '```json\n{"tool": "calculator", "args": {"expression": "6*7"}}\n```'
            assert "42" in messages[-1]["content"]
            return "计算结果是 42。"
        return "ok"

    deps, events = make_deps(tmp_path, gateway=FakeGateway(responder))
    plan = Plan(subtasks=[Subtask(id="a", role="analyst", instruction="算 6*7")])
    results = asyncio.run(execute_plan(plan, "r1", deps))
    assert "42" in results["a"]
    assert any(e[0] == "worker.tool_call" for e in events)


def test_approval_rejected_tool(tmp_path):
    settings = make_settings(tmp_path, tool_allowed_hosts=["api.example.com"])
    tools = ToolService(ToolStore(settings.sqlite_path()), settings)
    asyncio.run(tools.seed_builtins())
    asyncio.run(tools.register_http({
        "name": "probe", "url": "http://api.example.com/x", "method": "POST",
    }))
    approval_calls = []

    def responder(target, messages, agent, index):
        if agent == "researcher" and index == 0:
            return '```json\n{"tool": "probe", "args": {"q": "1"}}\n```'
        if agent == "researcher":
            assert "rejected" in messages[-1]["content"]
            return "工具被拒绝，改用已有材料完成。"
        return "ok"

    events: list[tuple] = []

    async def emit(run_id, type_, agent, payload):
        events.append((type_, agent, payload))

    async def request_approval(run_id, tool, args):
        approval_calls.append((tool, args))
        return {"approved": False, "note": "不允许"}

    budgets: dict[str, RunBudget] = {}
    deps = EngineDeps(
        settings=settings, gateway=FakeGateway(responder), tools=tools,
        emit=emit, request_approval=request_approval,
        get_budget=lambda rid: budgets.setdefault(rid, RunBudget(10000)),
    )
    plan = Plan(subtasks=[Subtask(id="a", role="researcher", instruction="探测接口")])
    results = asyncio.run(execute_plan(plan, "r1", deps))
    assert approval_calls == [("probe", {"q": "1"})]
    assert "拒绝" in results["a"]


def test_run_lifecycle_success(tmp_path):
    settings = make_settings(tmp_path)
    runs = RunStore(settings.sqlite_path())
    tools = ToolService(ToolStore(settings.sqlite_path()), settings)
    agents = AgentConfigService(tmp_path / "overrides.json")
    service = OrchestratorService(settings, FakeGateway(), runs, tools, agents)

    async def scenario():
        await tools.seed_builtins()
        run = await service.start_run("写一份关于本地模型的简报")
        for _ in range(200):
            current = await service.get_run(run["id"])
            if current["status"] in {"succeeded", "failed", "cancelled"}:
                break
            await asyncio.sleep(0.02)
        assert current["status"] == "succeeded", current
        assert "最终交付" in current["result"]
        events = await service.run_events(run["id"])
        types = [e["type"] for e in events]
        assert "plan.ready" in types
        assert "worker.finished" in types
        assert "run.finished" in types
        assert current["stats"]["tokens_used"] > 0

    asyncio.run(scenario())


def test_run_budget_failure(tmp_path):
    settings = make_settings(tmp_path, run_token_budget=10)
    runs = RunStore(settings.sqlite_path())
    tools = ToolService(ToolStore(settings.sqlite_path()), settings)
    agents = AgentConfigService(tmp_path / "overrides.json")
    service = OrchestratorService(settings, FakeGateway(), runs, tools, agents)

    async def scenario():
        await tools.seed_builtins()
        run = await service.start_run("预算很小的任务")
        for _ in range(200):
            current = await service.get_run(run["id"])
            if current["status"] in {"succeeded", "failed", "cancelled"}:
                break
            await asyncio.sleep(0.02)
        assert current["status"] == "failed"
        assert "预算" in current["error"]

    asyncio.run(scenario())


def test_cancel_and_approve_conflicts(tmp_path):
    settings = make_settings(tmp_path)
    runs = RunStore(settings.sqlite_path())
    tools = ToolService(ToolStore(settings.sqlite_path()), settings)
    agents = AgentConfigService(tmp_path / "overrides.json")

    def slow_responder(target, messages, agent, index):
        import time
        time.sleep(0.2)
        return FakeGateway._default(target, messages, agent, index)

    service = OrchestratorService(settings, FakeGateway(slow_responder), runs, tools, agents)

    async def scenario():
        await tools.seed_builtins()
        run = await service.start_run("慢慢做的任务")
        await asyncio.sleep(0.05)
        await service.cancel_run(run["id"])
        for _ in range(100):
            current = await service.get_run(run["id"])
            if current["status"] == "cancelled":
                break
            await asyncio.sleep(0.02)
        assert current["status"] == "cancelled"
        from workbench.core.errors import ConflictError
        try:
            await service.approve(run["id"], True)
            raise AssertionError("should conflict")
        except ConflictError:
            pass

    asyncio.run(scenario())