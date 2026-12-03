"""Month 1 / Month 2 acceptance paths against the current orchestrator."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agent.graph import run_agent
from app.agent.orchestrator import build_ops_graph, route_incident
from app.services.image import alert_to_prompt


def _patch_demo_graph(monkeypatch):
    graph = build_ops_graph(InMemorySaver())

    async def _get_agent():
        return graph

    monkeypatch.setattr("app.agent.orchestrator.use_demo_mode", lambda: True)
    monkeypatch.setattr("app.agent.graph.use_demo_mode", lambda: True)
    monkeypatch.setattr("app.agent.stream.use_demo_mode", lambda: True)
    monkeypatch.setattr("app.agent.stream.get_agent", _get_agent)
    monkeypatch.setattr("app.agent.graph.get_agent", _get_agent)
    # Keep unit tests offline — LangSmith is exercised via live /chat smoke.
    async def _no_trace_url(*_a, **_k):
        return None

    monkeypatch.setattr("app.observability.langsmith_client.langsmith_enabled", lambda: False)
    monkeypatch.setattr("app.agent.stream.get_callback_handler", lambda **_: None)
    monkeypatch.setattr("app.agent.stream.get_trace_url", _no_trace_url)
    return graph


@pytest.mark.asyncio
async def test_month1_white_screen_text(monkeypatch):
    _patch_demo_graph(monkeypatch)
    result = await run_agent(
        user_text="首页白屏，TypeError: props.data is undefined",
        session_id="m1-text",
        source="web",
    )
    assert "8f3a2b1" in result["reply"] or "Home.vue" in result["reply"]
    tools = {
        step.get("tool")
        for step in result["steps"]
        if step.get("type") == "observation" and step.get("tool")
    }
    assert "query_sentry" in tools
    assert "wiki_rag" in tools


@pytest.mark.asyncio
async def test_month1_webhook_is_readonly(monkeypatch):
    _patch_demo_graph(monkeypatch)
    prompt = alert_to_prompt(
        {
            "project": "frontend-portal",
            "message": "TypeError: props.data is undefined，请创建缺陷",
            "culprit": "src/views/Home.vue",
            "level": "error",
            "tags": {"page": "首页"},
        }
    )
    result = await run_agent(
        user_text=prompt,
        session_id="m1-webhook",
        source="webhook",
    )
    assert result.get("approval") in (None, {})
    assert "待审批" not in (result.get("reply") or "")
    assert any(step.get("node") == "supervisor" for step in result["steps"])


def test_month1_followup_cdn_routing():
    lanes, _ = route_incident("上一轮诊断摘要：首页白屏\n\n本轮问题：\n再查一下 CDN")
    assert "network" in lanes


@pytest.mark.asyncio
async def test_month2_stream_done_has_trace_fields(monkeypatch):
    _patch_demo_graph(monkeypatch)
    from app.agent.stream import stream_agent

    events = []
    async for evt in stream_agent(
        user_text="首页白屏 TypeError",
        session_id="m2-stream",
        source="web",
    ):
        events.append(evt)
    names = [e["event"] for e in events]
    assert "status" in names
    assert "step" in names
    assert "done" in names
    done = next(e for e in events if e["event"] == "done")
    assert done["data"]["session_id"] == "m2-stream"
    assert done["data"]["steps"]
    assert "trace_id" in done["data"]
