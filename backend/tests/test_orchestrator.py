"""Supervisor runtime: parallel lanes, degradation, and approval pause."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agent.orchestrator import build_ops_graph, route_incident


def test_router_selects_independent_lanes():
    lanes, write_intent = route_incident("首页白屏 TypeError props.data")
    assert "logs" in lanes
    assert "code" in lanes
    assert write_intent is False

    lanes, write_intent = route_incident("首页白屏，帮我创建缺陷")
    assert write_intent is True

    lanes, write_intent = route_incident("首页白屏，帮我创建缺陷", source="webhook")
    assert write_intent is False
    assert "logs" in lanes


@pytest.mark.asyncio
async def test_parallel_lanes_share_one_diagnosis(monkeypatch):
    monkeypatch.setattr("app.agent.orchestrator.use_demo_mode", lambda: True)
    graph = build_ops_graph(InMemorySaver())
    result = await graph.ainvoke(
        {
            "incident": "首页白屏 TypeError props.data is undefined",
            "session_id": "s",
            "thread_id": "s",
        },
        config={"configurable": {"thread_id": "s"}},
    )
    tools = {
        step.get("tool")
        for step in result["steps"]
        if step.get("tool")
    }
    assert {"query_sentry", "wiki_rag", "get_change_diff"} <= tools
    assert "8f3a2b1" in result["diagnosis"]
    conclusion = result.get("conclusion") or {}
    assert conclusion.get("confidence") == "high"
    assert conclusion.get("file") == "src/views/Home.vue"
    assert conclusion.get("commit") == "8f3a2b1"
    assert conclusion.get("degraded_lanes") == []


@pytest.mark.asyncio
async def test_one_lane_timeout_does_not_drop_other_evidence(monkeypatch):
    monkeypatch.setattr("app.agent.orchestrator.use_demo_mode", lambda: True)
    monkeypatch.setattr("app.agent.orchestrator._lane_timeout", lambda: 0.05)
    original = __import__("app.agent.orchestrator", fromlist=["_run_lane"])._run_lane

    async def slow_logs(lane: str, incident: str):
        if lane == "logs":
            import asyncio

            await asyncio.sleep(1)
            return "too late", []
        return await original(lane, incident)

    monkeypatch.setattr("app.agent.orchestrator._run_lane", slow_logs)
    graph = build_ops_graph(InMemorySaver())
    result = await graph.ainvoke(
        {"incident": "看看这个报错", "session_id": "s2", "thread_id": "s2"},
        config={"configurable": {"thread_id": "s2"}},
    )
    assert "降级" in result["diagnosis"]
    assert "logs" in (result.get("conclusion") or {}).get("degraded_lanes", [])
    assert any(step.get("tool") == "wiki_rag" for step in result["steps"])


@pytest.mark.asyncio
async def test_write_pauses_until_rejected(monkeypatch):
    monkeypatch.setattr("app.agent.orchestrator.use_demo_mode", lambda: True)
    graph = build_ops_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "approve-1"}}
    await graph.ainvoke(
        {
            "incident": "首页白屏，请创建缺陷",
            "session_id": "s3",
            "thread_id": "approve-1",
        },
        config=config,
    )
    state = await graph.aget_state(config)
    assert state.interrupts
    resumed = await graph.ainvoke(Command(resume="取消"), config)
    assert "取消" in resumed["diagnosis"]
