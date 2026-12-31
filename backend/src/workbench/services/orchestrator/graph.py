"""Explicit LangGraph supervisor graph: plan -> execute -> aggregate.

Worker fan-out happens inside the execute node (dependency waves + bounded
concurrency), keeping the graph itself simple and inspectable. A MemorySaver
checkpointer keeps per-run state isolated by thread_id.
"""

from typing import TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from workbench.services.orchestrator.engine import EngineDeps, aggregate, execute_plan, make_plan


class RunState(TypedDict, total=False):
    goal: str
    run_id: str
    plan: dict
    results: dict
    final: str


def build_graph(deps: EngineDeps):
    async def plan_node(state: RunState) -> dict:
        plan = await make_plan(state["goal"], state["run_id"], deps)
        return {"plan": plan.model_dump()}

    async def execute_node(state: RunState) -> dict:
        from workbench.services.orchestrator.engine import Plan

        plan = Plan.model_validate(state["plan"])
        results = await execute_plan(plan, state["run_id"], deps)
        return {"results": results}

    async def aggregate_node(state: RunState) -> dict:
        final = await aggregate(state["goal"], state.get("results", {}), state["run_id"], deps)
        return {"final": final}

    graph = StateGraph(RunState)
    graph.add_node("plan", plan_node)
    graph.add_node("execute", execute_node)
    graph.add_node("aggregate", aggregate_node)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "execute")
    graph.add_edge("execute", "aggregate")
    graph.add_edge("aggregate", END)
    return graph.compile(checkpointer=MemorySaver())