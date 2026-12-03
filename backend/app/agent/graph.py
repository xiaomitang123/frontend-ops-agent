"""LangGraph ReAct agent with SQLite checkpointer."""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.config import get_settings

logger = logging.getLogger(__name__)

_checkpointer: AsyncSqliteSaver | None = None
_checkpointer_cm = None  # must stay alive for process lifetime
_graph = None


def use_demo_mode() -> bool:
    """Demo unless .env has a real LLM_API_KEY and DEMO_MODE=false."""
    settings = get_settings()
    if not settings.has_llm_credentials:
        return True
    return settings.demo_mode


def _build_llm():
    settings = get_settings()
    if not settings.has_llm_credentials:
        raise RuntimeError(
            f"LLM_API_KEY 未配置。请在 {settings.env_file_path} 中填写后重启服务。"
        )
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key_value,
        base_url=settings.llm_base_url,
        temperature=0.2,
    )


def build_agent(checkpointer: AsyncSqliteSaver | None = None):
    """Compile the supervisor runtime. Lanes keep their own bounded ReAct loops."""
    from app.agent.orchestrator import build_ops_graph

    return build_ops_graph(checkpointer)


async def get_agent():
    """Lazy-init singleton graph with async SQLite checkpointer."""
    global _checkpointer, _checkpointer_cm, _graph
    if _graph is not None:
        return _graph

    settings = get_settings()
    # from_conn_string is an asynccontextmanager; keep the CM referenced or
    # GC closes the aiosqlite connection → "threads can only be started once".
    _checkpointer_cm = AsyncSqliteSaver.from_conn_string(str(settings.checkpoint_path))
    _checkpointer = await _checkpointer_cm.__aenter__()
    _graph = build_agent(checkpointer=_checkpointer)
    logger.info("Ops graph ready (checkpoint=%s)", settings.checkpoint_path)
    return _graph


async def close_agent() -> None:
    """Release SQLite checkpointer on shutdown."""
    global _checkpointer, _checkpointer_cm, _graph
    if _checkpointer_cm is not None:
        try:
            await _checkpointer_cm.__aexit__(None, None, None)
        except Exception as exc:  # noqa: BLE001
            logger.debug("checkpointer close failed: %s", exc)
    _checkpointer_cm = None
    _checkpointer = None
    _graph = None


async def run_agent(
    *,
    user_text: str,
    session_id: str,
    image_note: str | None = None,
    source: str = "web",
) -> dict[str, Any]:
    """Run one turn; collects streaming events into a final response payload."""
    from app.agent.stream import stream_agent

    result: dict[str, Any] = {
        "session_id": session_id,
        "reply": "",
        "steps": [],
        "trace_id": None,
        "trace_url": None,
        "duration_ms": None,
        "mode": None,
        "degraded_lanes": [],
        "approval": None,
        "source": source,
        "conclusion": None,
    }
    async for evt in stream_agent(
        user_text=user_text,
        session_id=session_id,
        image_note=image_note,
        source=source,
    ):
        if evt["event"] == "done":
            result.update(evt["data"])
        elif evt["event"] == "error":
            result["reply"] = f"诊断失败：{evt['data'].get('message')}"
    if not result["reply"]:
        result["reply"] = "未能生成诊断结论，请换个描述再试，或联系人工值班。"
    return result


def _content_to_str(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return str(content)


def _message_to_step(node: str, msg: BaseMessage) -> dict[str, Any] | None:
    if isinstance(msg, AIMessage):
        if msg.tool_calls:
            return {
                "type": "tool_call",
                "node": node,
                "tools": [
                    {"name": tc["name"], "args": tc.get("args", {})}
                    for tc in msg.tool_calls
                ],
                "thought": _content_to_str(msg.content) if msg.content else None,
            }
        if msg.content:
            return {
                "type": "answer",
                "node": node,
                "content": _content_to_str(msg.content),
            }
    msg_type = getattr(msg, "type", None)
    if msg_type == "tool":
        return {
            "type": "observation",
            "node": node,
            "tool": getattr(msg, "name", "unknown"),
            "content": _content_to_str(msg.content)[:2000],
            "ok": True,
        }
    return None
