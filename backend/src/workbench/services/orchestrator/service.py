"""Run lifecycle service: start/cancel/approve, event persistence, budget guards."""

import asyncio
import logging
from dataclasses import dataclass, field

from workbench.core.config import Settings
from workbench.core.errors import ConflictError, NotFoundError, WorkbenchError
from workbench.services.gateway.router import ModelGateway, RunBudget
from workbench.services.integrations.registry import ToolService
from workbench.services.orchestrator.agents import AgentConfigService
from workbench.services.orchestrator.engine import EngineDeps
from workbench.services.orchestrator.graph import build_graph
from workbench.services.storage.stores import RunStore

logger = logging.getLogger(__name__)


@dataclass
class RunHandle:
    run_id: str
    budget: RunBudget
    task: asyncio.Task | None = None
    approval_event: asyncio.Event | None = None
    approval_decision: dict | None = None
    pending_approval: dict | None = None
    extra: dict = field(default_factory=dict)


class OrchestratorService:
    def __init__(
        self,
        settings: Settings,
        gateway: ModelGateway,
        runs: RunStore,
        tools: ToolService,
        agents: AgentConfigService,
    ) -> None:
        self._settings = settings
        self._runs = runs
        self._agents = agents
        self._handles: dict[str, RunHandle] = {}
        self._roles = agents.roles()
        deps = EngineDeps(
            settings=settings,
            gateway=gateway,
            tools=tools,
            emit=self._emit,
            request_approval=self._request_approval,
            get_budget=self._get_budget,
            roles=self._roles,
        )
        self._graph = build_graph(deps)

    def refresh_roles(self) -> None:
        """Pick up agent config edits without rebuilding the graph."""
        self._roles.clear()
        self._roles.update(self._agents.roles())

    # -- deps callbacks -------------------------------------------------------

    async def _emit(self, run_id: str, type_: str, agent: str, payload: dict) -> None:
        await self._runs.add_event(run_id, type_, agent, payload)

    def _get_budget(self, run_id: str) -> RunBudget:
        handle = self._handles.get(run_id)
        if handle is None:
            raise NotFoundError(f"运行不存在：{run_id}")
        return handle.budget

    async def _request_approval(self, run_id: str, tool: str, args: dict) -> dict:
        handle = self._handles[run_id]
        handle.pending_approval = {"tool": tool, "args": args}
        handle.approval_event = asyncio.Event()
        handle.approval_decision = None
        await self._runs.update(run_id, status="awaiting_approval")
        await self._emit(run_id, "approval.requested", "supervisor",
                         {"tool": tool, "args": args})
        try:
            await asyncio.wait_for(
                handle.approval_event.wait(), timeout=self._settings.approval_timeout_seconds
            )
        except TimeoutError:
            handle.approval_decision = {"approved": False, "note": "审批超时，自动拒绝"}
        decision = handle.approval_decision or {"approved": False, "note": "无决定"}
        handle.pending_approval = None
        await self._runs.update(run_id, status="running")
        await self._emit(run_id, "approval.decided", "human", decision)
        return decision

    # -- public API -------------------------------------------------------------

    async def start_run(self, goal: str, title: str = "") -> dict:
        run = await self._runs.create(goal, title)
        handle = RunHandle(run_id=run["id"], budget=RunBudget(self._settings.run_token_budget))
        self._handles[run["id"]] = handle
        await self._runs.update(run["id"], status="running")
        await self._emit(run["id"], "run.started", "supervisor", {"goal": goal})
        handle.task = asyncio.create_task(self._execute(run["id"], goal))
        return await self._runs.get(run["id"]) or run

    async def _execute(self, run_id: str, goal: str) -> None:
        handle = self._handles[run_id]
        try:
            state = await asyncio.wait_for(
                self._graph.ainvoke(
                    {"goal": goal, "run_id": run_id},
                    config={"configurable": {"thread_id": run_id}},
                ),
                timeout=self._settings.run_timeout_seconds,
            )
            final = state.get("final", "")
            await self._runs.update(
                run_id, status="succeeded", result=final,
                stats={"tokens_used": handle.budget.used, "workers": len(state.get("results", {}))},
            )
            await self._emit(run_id, "run.finished", "supervisor", {"chars": len(final)})
        except asyncio.CancelledError:
            await self._runs.update(run_id, status="cancelled", error="用户取消")
            await self._emit(run_id, "run.cancelled", "human", {})
        except TimeoutError:
            await self._runs.update(run_id, status="failed", error="运行超时")
            await self._emit(run_id, "run.failed", "supervisor", {"error": "运行超时"})
        except WorkbenchError as exc:
            await self._runs.update(run_id, status="failed", error=exc.message,
                                    stats={"tokens_used": handle.budget.used})
            await self._emit(run_id, "run.failed", "supervisor", {"error": exc.message})
        except Exception as exc:
            logger.exception("run %s crashed", run_id)
            await self._runs.update(run_id, status="failed", error=str(exc))
            await self._emit(run_id, "run.failed", "supervisor", {"error": str(exc)})

    async def cancel_run(self, run_id: str) -> dict:
        run = await self._require_run(run_id)
        if run["status"] not in {"pending", "running", "awaiting_approval"}:
            raise ConflictError(f"运行已处于终态（{run['status']}），无法取消。")
        handle = self._handles.get(run_id)
        if handle and handle.task:
            handle.task.cancel()
        else:
            await self._runs.update(run_id, status="cancelled", error="用户取消")
        return await self._runs.get(run_id) or run

    async def approve(self, run_id: str, approved: bool, note: str = "") -> dict:
        run = await self._require_run(run_id)
        if run["status"] != "awaiting_approval":
            raise ConflictError("当前运行没有待审批的操作。")
        handle = self._handles.get(run_id)
        if handle is None or handle.approval_event is None or handle.pending_approval is None:
            raise ConflictError("审批状态已失效。")
        handle.approval_decision = {"approved": approved, "note": note}
        handle.approval_event.set()
        return {"ok": True, "run_id": run_id, "approved": approved}

    async def get_run(self, run_id: str) -> dict:
        return await self._require_run(run_id)

    async def list_runs(self, limit: int = 50) -> list[dict]:
        return await self._runs.list(limit)

    async def run_events(self, run_id: str, after_id: int = 0) -> list[dict]:
        await self._require_run(run_id)
        return await self._runs.events(run_id, after_id)

    async def _require_run(self, run_id: str) -> dict:
        run = await self._runs.get(run_id)
        if run is None:
            raise NotFoundError(f"运行不存在：{run_id}")
        return run

    async def aclose(self) -> None:
        """Cancel in-flight runs on shutdown."""
        tasks = [h.task for h in self._handles.values() if h.task and not h.task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)