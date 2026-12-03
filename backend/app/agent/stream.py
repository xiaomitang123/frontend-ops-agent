"""Unified streaming runner for demo + LangGraph modes (SSE-friendly)."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from app.agent.actions import action_store
from app.agent.graph import get_agent, use_demo_mode
from app.observability.langsmith_client import (
    ensure_langsmith_env,
    flush_langsmith,
    get_callback_handler,
    get_trace_url,
    new_run_id,
)
from app.observability.metrics import metrics_store
from app.observability.sessions import session_store

logger = logging.getLogger(__name__)


async def stream_agent(
    *,
    user_text: str,
    session_id: str,
    image_note: str | None = None,
    source: str = "web",
) -> AsyncIterator[dict[str, Any]]:
    """Yield SSE event payloads: status / step / final / done / error."""
    started = time.perf_counter()
    content = user_text
    if image_note:
        content = f"{user_text}\n\n[用户上传了报错截图，识别摘要]\n{image_note}"

    trace_id = f"local-{uuid.uuid4().hex[:12]}"
    trace_url = None
    steps: list[dict[str, Any]] = []
    mode = "orchestrator-demo" if use_demo_mode() else "orchestrator"
    ok = True
    final_text = ""
    conclusion: dict[str, Any] | None = None
    degraded_lanes: list[str] = []
    approval = None

    yield {
        "event": "status",
        "data": {
            "phase": "start",
            "message": "开始诊断…",
            "session_id": session_id,
            "mode": mode,
            "trace_id": trace_id,
            "source": source,
        },
    }

    try:
        pending = action_store.latest_pending(session_id) if source != "webhook" else None
        decision = _approval_decision(user_text) if pending else None
        if pending and decision:
            async for evt in _resume_pending(pending["action_id"], decision):
                if evt["event"] == "step":
                    steps.append(evt["data"])
                if evt["event"] == "final":
                    final_text = evt["data"]["reply"]
                yield evt
        else:
            async for evt in _stream_graph(content, session_id, source=source):
                if evt["event"] == "step":
                    step = evt["data"]
                    steps.append(step)
                    if step.get("type") == "observation" and step.get("ok") is False:
                        lane = str(step.get("node") or step.get("tool") or "unknown")
                        if lane not in degraded_lanes:
                            degraded_lanes.append(lane)
                if evt["event"] == "meta":
                    if evt["data"].get("trace_url"):
                        trace_url = evt["data"]["trace_url"]
                    if evt["data"].get("trace_id"):
                        trace_id = str(evt["data"]["trace_id"])
                if evt["event"] == "approval_required":
                    approval = evt["data"]
                if evt["event"] == "final":
                    final_text = evt["data"]["reply"]
                    if evt["data"].get("trace_url"):
                        trace_url = evt["data"]["trace_url"]
                    if evt["data"].get("trace_id"):
                        trace_id = str(evt["data"]["trace_id"])
                    if evt["data"].get("approval"):
                        approval = evt["data"]["approval"]
                    if isinstance(evt["data"].get("conclusion"), dict):
                        conclusion = evt["data"]["conclusion"]
                        degraded_lanes = list(conclusion.get("degraded_lanes") or degraded_lanes)
                yield evt
    except Exception as exc:  # noqa: BLE001
        ok = False
        logger.exception("stream_agent failed")
        yield {"event": "error", "data": {"message": str(exc)}}
        final_text = f"诊断失败：{exc}"

    duration_ms = (time.perf_counter() - started) * 1000
    tools_used = []
    for s in steps:
        if s.get("type") == "observation" and s.get("tool"):
            tools_used.append(s["tool"])
        if s.get("type") == "tool_call":
            for t in s.get("tools") or []:
                if t.get("name"):
                    tools_used.append(t["name"])

    token_estimate = max(80, len(content) // 3 + len(final_text) // 3)
    if conclusion and not degraded_lanes:
        degraded_lanes = list(conclusion.get("degraded_lanes") or [])

    session_store.upsert_turn(
        session_id=session_id,
        user_message=user_text,
        reply=final_text,
        steps=steps,
        duration_ms=duration_ms,
        trace_id=trace_id,
        trace_url=trace_url,
        mode=mode,
        conclusion=conclusion,
    )
    metrics_store.record(
        session_id=session_id,
        ok=ok,
        duration_ms=duration_ms,
        step_count=len(steps),
        mode=mode,
        tools_used=sorted(set(tools_used)),
        token_estimate=token_estimate,
    )

    yield {
        "event": "done",
        "data": {
            "session_id": session_id,
            "reply": final_text,
            "steps": steps,
            "duration_ms": round(duration_ms, 1),
            "trace_id": trace_id,
            "trace_url": trace_url,
            "mode": mode,
            "degraded_lanes": degraded_lanes,
            "approval": approval,
            "source": source,
            "conclusion": conclusion,
        },
    }


def _approval_decision(text: str) -> str | None:
    normalized = text.strip()
    if normalized in {"确认", "同意", "approve"}:
        return "approve"
    if normalized in {"取消", "拒绝", "reject"}:
        return "reject"
    return None


def _incident_text(session_id: str, content: str) -> str:
    session = session_store.get_session(session_id)
    turns = (session or {}).get("turns") or []
    if not turns:
        return content
    previous = str(turns[-1].get("reply") or "")[:600]
    return f"上一轮诊断摘要：\n{previous}\n\n本轮问题：\n{content}"


async def _resume_pending(action_id: str, decision: str) -> AsyncIterator[dict[str, Any]]:
    from app.agent.orchestrator import resume_action

    yield {"event": "status", "data": {"phase": "approval", "message": "正在提交审批结果…"}}
    result = await resume_action(action_id, decision)
    note = result.get("reply") or ""
    yield {"event": "step", "data": {"type": "answer", "node": "approval", "content": note}}
    yield {"event": "final", "data": {"reply": note}}


async def _stream_graph(
    content: str,
    session_id: str,
    *,
    source: str = "web",
) -> AsyncIterator[dict[str, Any]]:
    ensure_langsmith_env()
    graph = await get_agent()
    handler = get_callback_handler(
        session_id=session_id,
        metadata={"product": "frontend-ops-agent", "runtime": "supervisor", "source": source},
    )
    thread_id = f"{session_id}:{uuid.uuid4().hex[:8]}"
    run_id = new_run_id()
    config: dict[str, Any] = {
        "configurable": {"thread_id": thread_id},
        "run_id": run_id,
        "tags": ["frontend-ops-agent", f"session:{session_id}", f"source:{source}"],
        "metadata": {
            "session_id": session_id,
            "source": source,
            "product": "frontend-ops-agent",
        },
    }
    if handler is not None:
        config["callbacks"] = [handler]

    yield {
        "event": "status",
        "data": {"phase": "route", "message": "正在分流排查通道…"},
    }

    final_text = ""
    conclusion: dict[str, Any] | None = None
    pending_action = None
    input_state = {
        "incident": _incident_text(session_id, content),
        "session_id": session_id,
        "thread_id": thread_id,
        "source": source,
    }

    async for event in graph.astream(input_state, config=config, stream_mode="updates"):
        for node_name, update in event.items():
            if node_name == "__interrupt__" or not isinstance(update, dict):
                pending_action = _interrupt_payload(update)
                continue
            for step in update.get("steps") or []:
                if step.get("type") == "tool_call":
                    names = [tool.get("name") for tool in step.get("tools") or []]
                    yield {
                        "event": "status",
                        "data": {"phase": node_name, "message": f"{node_name}: {', '.join(names)}"},
                    }
                elif step.get("type") == "observation":
                    yield {
                        "event": "status",
                        "data": {
                            "phase": "observe",
                            "message": f"已收到 {step.get('tool')} 结果",
                            "tool": step.get("tool"),
                        },
                    }
                yield {"event": "step", "data": step}
            if update.get("diagnosis"):
                final_text = update["diagnosis"]
            if isinstance(update.get("conclusion"), dict):
                conclusion = update["conclusion"]

    state = await graph.aget_state(config)
    if getattr(state, "interrupts", None):
        pending_action = pending_action or _interrupt_payload(state.interrupts)
    values = getattr(state, "values", None) or {}
    if isinstance(values, dict):
        if values.get("diagnosis"):
            final_text = values["diagnosis"]
        if isinstance(values.get("conclusion"), dict):
            conclusion = values["conclusion"]

    if pending_action:
        yield {"event": "approval_required", "data": pending_action}

    if not final_text:
        final_text = "未能生成诊断结论，请换个描述再试，或联系人工值班。"

    flush_langsmith(handler)
    url = await get_trace_url(handler, run_id=run_id)
    yield {"event": "meta", "data": {"trace_url": url, "trace_id": run_id}}
    yield {
        "event": "final",
        "data": {
            "reply": final_text,
            "trace_url": url,
            "trace_id": run_id,
            "approval": pending_action,
            "conclusion": conclusion,
            "degraded_lanes": (conclusion or {}).get("degraded_lanes") or [],
        },
    }

def _interrupt_payload(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    items = value if isinstance(value, (list, tuple)) else [value]
    for item in items:
        payload = getattr(item, "value", item)
        if isinstance(payload, dict):
            return payload
    return None
