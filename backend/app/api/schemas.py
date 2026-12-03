from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, description="用户问题，如「首页白屏」")
    session_id: str = Field(
        default="default",
        description="会话 ID，相同 ID 可多轮追问",
    )
    image_url: str | None = Field(default=None, description="报错截图 URL")
    image_base64: str | None = Field(
        default=None,
        description="报错截图 base64；演示可用 text:错误文案 伪图片",
    )


class Conclusion(BaseModel):
    summary: str = ""
    file: str | None = None
    line: int | None = None
    commit: str | None = None
    suggestion: str = ""
    patch_suggestion: str | None = None
    citations: list[dict[str, str]] = Field(default_factory=list)
    degraded_lanes: list[str] = Field(default_factory=list)
    confidence: str = "low"
    reused: bool = False


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    steps: list[dict[str, Any]] = Field(default_factory=list)
    trace_id: str | None = None
    trace_url: str | None = None
    duration_ms: float | None = None
    mode: str | None = None
    degraded_lanes: list[str] = Field(default_factory=list)
    approval: dict[str, Any] | None = None
    source: str | None = None
    conclusion: dict[str, Any] | None = None


class AlertWebhookResponse(BaseModel):
    accepted: bool
    session_id: str
    reply: str
    steps: list[dict[str, Any]] = Field(default_factory=list)
    trace_id: str | None = None
    trace_url: str | None = None


class ActionDecision(BaseModel):
    decision: str = Field(..., description="approve / reject，或 确认 / 取消")


class HealthResponse(BaseModel):
    status: str
    service: str = "frontend-ops-agent"
    langsmith: bool = False
    demo_mode: bool = True
    phase: str = "month-2"
