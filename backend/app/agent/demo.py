"""Offline demo helpers — drafting still used when DEMO_MODE / no LLM key."""

from __future__ import annotations

from typing import Any

from app.agent.conclusion import draft_from_demo, finalize_conclusion, format_diagnosis_text
from app.tools import net_check, query_sentry, wiki_rag


def plan_tools(text: str) -> list[tuple[str, dict]]:
    lower = text.lower()
    plan: list[tuple[str, dict]] = []

    if any(k in text for k in ("白屏", "TypeError", "props", "报错", "Home", "首页")) or "typeerror" in lower:
        plan.append(("query_sentry", {"keyword": "首页 TypeError props.data"}))
        plan.append(("wiki_rag", {"query": "首页白屏"}))
    if (
        any(k in text.upper() for k in ("CDN", "CHUNK"))
        or "cdn" in lower
        or "网络" in text
        or "静态资源" in text
        or "广州" in text
    ):
        plan.append(("net_check", {"target": "cdn.example.com"}))
    if "gateway" in lower or "网关" in text or "接口" in text or "NetworkError" in text:
        plan.append(("net_check", {"target": "gateway.example.com"}))
        if "NetworkError" in text or "profile" in lower:
            plan.append(("query_sentry", {"keyword": "NetworkError profile"}))

    if not plan:
        plan = [
            ("query_sentry", {"keyword": text[:80]}),
            ("wiki_rag", {"query": text[:80]}),
        ]
    return plan


def synthesize_reply(user_text: str, observations: list[str]) -> str:
    """Backward-compatible text diagnosis from observation blobs."""
    evidence = [{"lane": "logs", "ok": True, "content": blob} for blob in observations]
    draft = draft_from_demo(user_text, evidence)
    conclusion = finalize_conclusion(draft=draft, evidence=evidence)
    text = format_diagnosis_text(conclusion)
    return (
        f"{text}\n\n——\n"
        "（当前为 DEMO_MODE，未调用真实 LLM。设置 DEMO_MODE=false 并配置 LLM_API_KEY 启用完整编排。）"
    )


async def run_demo_agent(
    *,
    user_text: str,
    session_id: str,
    image_note: str | None = None,
) -> dict[str, Any]:
    text = user_text
    if image_note:
        text = f"{user_text}\n{image_note}"

    steps: list[dict[str, Any]] = []
    observations: list[str] = []
    plan = plan_tools(text)

    steps.append(
        {
            "type": "tool_call",
            "node": "agent",
            "thought": "Demo 模式：按关键词规划工具调用（未走 LLM）",
            "tools": [{"name": n, "args": a} for n, a in plan],
        }
    )

    tool_map = {
        "query_sentry": query_sentry,
        "wiki_rag": wiki_rag,
        "net_check": net_check,
    }
    for name, args in plan:
        result = tool_map[name].invoke(args)
        observations.append(result)
        steps.append(
            {
                "type": "observation",
                "node": "tools",
                "tool": name,
                "content": result[:2000],
                "ok": True,
            }
        )

    evidence = [{"lane": "logs", "ok": True, "content": blob} for blob in observations]
    draft = draft_from_demo(text, evidence)
    conclusion = finalize_conclusion(draft=draft, evidence=evidence)
    reply = format_diagnosis_text(conclusion)
    steps.append({"type": "answer", "node": "agent", "content": reply})
    return {
        "session_id": session_id,
        "reply": reply,
        "steps": steps,
        "conclusion": conclusion,
        "degraded_lanes": conclusion.get("degraded_lanes") or [],
    }
