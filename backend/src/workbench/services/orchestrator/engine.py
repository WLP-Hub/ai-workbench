"""Orchestration engine: plan parsing, worker execution with tool rounds, aggregation.

Pure logic — no HTTP types. The LangGraph wrapper (graph.py) and the run service
(service.py) drive these functions. All LLM calls go through the model gateway
with a shared per-run token budget.
"""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, Field, ValidationError

from workbench.core.config import Settings
from workbench.core.errors import ApprovalRequiredError, BadRequestError, WorkbenchError
from workbench.services.gateway.router import ModelGateway, RunBudget
from workbench.services.integrations.registry import ToolService
from workbench.services.orchestrator.roles import AGGREGATOR_SYSTEM, ROLES, SUPERVISOR_SYSTEM

logger = logging.getLogger(__name__)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


class Subtask(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    role: str
    instruction: str = Field(min_length=1, max_length=4000)
    depends_on: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    subtasks: list[Subtask] = Field(min_length=1)


@dataclass
class EngineDeps:
    settings: Settings
    gateway: ModelGateway
    tools: ToolService
    emit: Callable[[str, str, str, dict], Awaitable[None]]  # run_id, type, agent, payload
    request_approval: Callable[[str, str, dict], Awaitable[dict]]  # run_id, tool, args
    get_budget: Callable[[str], RunBudget]
    roles: dict | None = None  # merged role config; defaults to ROLES

    def __post_init__(self) -> None:
        if self.roles is None:
            self.roles = ROLES


def _extract_json(text: str) -> dict | None:
    match = _JSON_BLOCK_RE.search(text)
    candidates = [match.group(1)] if match else []
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            continue
    return None


def _validate_plan(plan: Plan, settings: Settings, roles: dict) -> Plan:
    if len(plan.subtasks) > settings.run_max_subtasks:
        plan.subtasks = plan.subtasks[: settings.run_max_subtasks]
    ids = [t.id for t in plan.subtasks]
    if len(set(ids)) != len(ids):
        raise BadRequestError("计划包含重复的子任务 id。")
    id_set = set(ids)
    for task in plan.subtasks:
        if task.role not in roles:
            raise BadRequestError(f"未知角色：{task.role}")
        if any(dep not in id_set or dep == task.id for dep in task.depends_on):
            raise BadRequestError(f"子任务 {task.id} 的依赖非法。")
    # Cycle detection via topological peel.
    remaining = {t.id: set(t.depends_on) for t in plan.subtasks}
    while remaining:
        ready = [tid for tid, deps in remaining.items() if not deps]
        if not ready:
            raise BadRequestError("计划存在循环依赖。")
        for tid in ready:
            remaining.pop(tid)
        for deps in remaining.values():
            deps.difference_update(ready)
    return plan


async def make_plan(goal: str, run_id: str, deps: EngineDeps) -> Plan:
    budget = deps.get_budget(run_id)
    try:
        result = await deps.gateway.completion(
            "supervisor",
            [
                {"role": "system", "content": SUPERVISOR_SYSTEM},
                {"role": "user", "content": f"目标：{goal}\n最大子任务数：{deps.settings.run_max_subtasks}"},
            ],
            agent="supervisor",
            run_id=run_id,
            budget=budget,
            temperature=0.2,
            max_tokens=1500,
        )
        parsed = _extract_json(result.content)
        if parsed is None:
            raise ValueError("no JSON block in supervisor output")
        plan = _validate_plan(Plan.model_validate(parsed), deps.settings, deps.roles)
        await deps.emit(run_id, "plan.ready", "supervisor",
                        {"subtasks": [t.model_dump() for t in plan.subtasks], "model": result.model})
        return plan
    except (ValueError, ValidationError, BadRequestError, WorkbenchError) as exc:
        logger.warning("supervisor plan failed (%s); falling back to single writer", exc)
        plan = Plan(subtasks=[Subtask(id="t1", role="writer", instruction=goal)])
        await deps.emit(run_id, "plan.fallback", "supervisor", {"reason": str(exc)})
        return plan


def _parse_tool_call(text: str) -> dict | None:
    parsed = _extract_json(text)
    if parsed and isinstance(parsed.get("tool"), str):
        args = parsed.get("args", {})
        return {"tool": parsed["tool"], "args": args if isinstance(args, dict) else {}}
    return None


def _role_tools(role: str, available: list[dict], roles: dict) -> list[str]:
    allowed = roles[role]["tools"]
    names: list[str] = []
    for tool in available:
        if not tool["enabled"]:
            continue
        if tool["kind"] == "builtin" and tool["name"] in allowed or tool["kind"] == "http" and "http" in allowed:
            names.append(tool["name"])
    return names


async def run_worker(task: Subtask, results: dict[str, str], run_id: str, deps: EngineDeps) -> str:
    role = deps.roles[task.role]
    budget = deps.get_budget(run_id)
    context_parts = [f"【{dep} 的产出】\n{results.get(dep, '（缺失）')}" for dep in task.depends_on]
    context = "\n\n".join(context_parts) if context_parts else "（无前置产出）"
    tool_names = _role_tools(task.role, await deps.tools.list_tools(), deps.roles)
    tool_hint = f"可用工具：{', '.join(tool_names)}。" if tool_names else "本角色不可调用工具。"
    messages = [
        {"role": "system", "content": f"{role['system']}\n{tool_hint}"},
        {"role": "user", "content": f"指令：{task.instruction}\n\n前置材料：\n{context}"},
    ]
    await deps.emit(run_id, "worker.started", task.role, {"task_id": task.id})
    content = ""
    for _round in range(deps.settings.run_max_tool_rounds + 1):
        result = await deps.gateway.completion(
            role["group"], messages, agent=task.role, run_id=run_id, budget=budget, max_tokens=2048
        )
        content = result.content
        call = _parse_tool_call(content) if tool_names else None
        if call is None or call["tool"] not in tool_names:
            break
        await deps.emit(run_id, "worker.tool_call", task.role,
                        {"task_id": task.id, "tool": call["tool"], "args": call["args"]})
        try:
            output = await deps.tools.execute(call["tool"], call["args"])
        except ApprovalRequiredError:
            decision = await deps.request_approval(run_id, call["tool"], call["args"])
            if not decision.get("approved"):
                output = {"rejected": True, "note": decision.get("note", "人工拒绝")}
            else:
                output = await deps.tools.execute(call["tool"], call["args"], approved=True)
        except WorkbenchError as exc:
            output = {"error": exc.message}
        messages.append({"role": "assistant", "content": content})
        messages.append({
            "role": "user",
            "content": f"工具结果（JSON）：{json.dumps(output, ensure_ascii=False)[:3000]}\n请继续完成任务。",
        })
    await deps.emit(run_id, "worker.finished", task.role,
                    {"task_id": task.id, "chars": len(content)})
    return content


async def execute_plan(plan: Plan, run_id: str, deps: EngineDeps) -> dict[str, str]:
    semaphore = asyncio.Semaphore(deps.settings.worker_concurrency)
    results: dict[str, str] = {}
    pending = {t.id: t for t in plan.subtasks}

    async def guarded(task: Subtask) -> tuple[str, str]:
        async with semaphore:
            try:
                return task.id, await run_worker(task, results, run_id, deps)
            except asyncio.CancelledError:
                raise
            except WorkbenchError as exc:
                await deps.emit(run_id, "worker.failed", task.role,
                                {"task_id": task.id, "error": exc.message})
                return task.id, f"（执行失败：{exc.message}）"

    while pending:
        ready = [t for t in pending.values() if all(dep in results for dep in t.depends_on)]
        if not ready:
            raise BadRequestError("计划依赖无法推进（可能存在循环）。")
        done = await asyncio.gather(*(guarded(t) for t in ready))
        for task_id, output in done:
            results[task_id] = output
            pending.pop(task_id)
    return results


async def aggregate(goal: str, results: dict[str, str], run_id: str, deps: EngineDeps) -> str:
    budget = deps.get_budget(run_id)
    material = "\n\n".join(f"【Worker {tid}】\n{text}" for tid, text in results.items())
    result = await deps.gateway.completion(
        "supervisor",
        [
            {"role": "system", "content": AGGREGATOR_SYSTEM},
            {"role": "user", "content": f"用户目标：{goal}\n\n各 Worker 产出：\n{material[:12000]}"},
        ],
        agent="supervisor",
        run_id=run_id,
        budget=budget,
        max_tokens=3000,
    )
    return result.content