from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sse_starlette.sse import EventSourceResponse

from app.agent.graph import run_agent, use_demo_mode
from app.agent.stream import stream_agent
from app.agent.orchestrator import resume_action
from app.api.schemas import (
    ActionDecision,
    AlertWebhookResponse,
    ChatRequest,
    ChatResponse,
    HealthResponse,
)
from app.config import get_settings
from app.observability.langsmith_client import langsmith_enabled
from app.observability.metrics import metrics_store
from app.observability.sessions import session_store
from app.services.image import alert_to_prompt, describe_image

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        langsmith=langsmith_enabled(),
        demo_mode=use_demo_mode(),
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest) -> ChatResponse:
    try:
        image_note = await describe_image(
            image_url=body.image_url,
            image_base64=body.image_base64,
        )
        result = await run_agent(
            user_text=body.message,
            session_id=body.session_id,
            image_note=image_note,
            source="web",
        )
        return ChatResponse(**{k: result.get(k) for k in ChatResponse.model_fields})
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Agent 执行失败: {exc}") from exc


@router.post("/chat/stream")
async def chat_stream(body: ChatRequest):
    """SSE stream of agent steps (status / step / final / done / error)."""

    async def event_generator():
        image_note = await describe_image(
            image_url=body.image_url,
            image_base64=body.image_base64,
        )
        async for evt in stream_agent(
            user_text=body.message,
            session_id=body.session_id,
            image_note=image_note,
            source="web",
        ):
            yield {
                "event": evt["event"],
                "data": json.dumps(evt["data"], ensure_ascii=False),
            }

    return EventSourceResponse(event_generator(), ping=15)


@router.post("/webhook/alert", response_model=AlertWebhookResponse)
async def webhook_alert(payload: dict[str, Any]) -> AlertWebhookResponse:
    """Alert ingress is always read-only; never opens defect approval."""
    session_id = f"alert-{uuid.uuid4().hex[:10]}"
    prompt = alert_to_prompt(payload)
    try:
        result = await run_agent(
            user_text=prompt,
            session_id=session_id,
            source="webhook",
        )
        return AlertWebhookResponse(
            accepted=True,
            session_id=result["session_id"],
            reply=result["reply"],
            steps=result.get("steps") or [],
            trace_id=result.get("trace_id"),
            trace_url=result.get("trace_url"),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"告警处理失败: {exc}") from exc


@router.get("/sessions")
async def list_sessions(limit: int = 50):
    return {"sessions": session_store.list_sessions(limit=limit)}


@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    session = session_store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="session not found")
    return session


@router.post("/actions/{action_id}/confirm")
async def confirm_action(action_id: str, body: ActionDecision):
    """Resume a paused diagnosis after the user approves or rejects a write."""
    try:
        return await resume_action(action_id, body.decision)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="审批动作不存在") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/metrics")
async def metrics():
    summary = metrics_store.summary()
    settings = get_settings()
    return {
        **summary,
        "langsmith_enabled": langsmith_enabled(),
        "langsmith_project": settings.langsmith_project_name if langsmith_enabled() else None,
        "demo_mode": use_demo_mode(),
    }
