"""Offline demo runner — no LLM key required (Month 1/2 smoke path)."""

from __future__ import annotations

from typing import Any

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
    joined = "\n\n".join(observations)
    root_cause = "证据不足，建议补充页面名与完整报错文案"
    evidence: list[str] = []
    suggestions = [
        "补充完整报错文案与影响页面后继续诊断",
        "必要时转人工值班并保留工具原始输出",
    ]

    if "8f3a2b1" in joined or ("props.data" in joined and "TypeError" in joined):
        root_cause = (
            "疑似 commit `8f3a2b1` 移除了 `Home.vue` 中 `props.data` 的默认值，"
            "导致第 45 行访问 `props.data.items` 抛出 TypeError，引发首页白屏。"
        )
        evidence.append("Sentry: TypeError: props.data is undefined @ Home.vue:45")
        evidence.append("相关 commit 8f3a2b1: remove default empty object for props.data")
        suggestions = [
            "恢复 `props.data` 默认值或使用可选链 `props.data?.items`",
            "热修发布后观察 Sentry 该错误 count 是否下降",
            "若需要可在云效建缺陷（Month 3 将自动闭环）",
        ]
    elif "degraded" in joined or "CDN" in user_text.upper() or "cdn" in user_text.lower():
        root_cause = "CDN 存在局部节点抖动（广州 degraded），可能导致静态资源加载变慢或偶发 Chunk 失败。"
        evidence.append("CDN 广州节点 degraded，静态资源偶发超时")
        suggestions = [
            "观察广州节点恢复情况，必要时切流或回源直连",
            "核对 HTML 短缓存策略，避免旧 chunk 引用",
            "若伴随 ChunkLoadError，引导用户强刷并排查发布一致性",
        ]

    if "degraded" in joined and "8f3a2b1" in joined:
        evidence.append("CDN 广州节点 degraded，静态资源偶发超时（次要因素）")

    evidence_block = "\n".join(f"- {e}" for e in evidence) if evidence else "- 见工具原始输出"
    suggestion_block = "\n".join(f"{i}. {s}" for i, s in enumerate(suggestions, 1))
    return (
        "【现象】\n"
        f"{user_text.strip()[:200]}\n\n"
        "【排查过程】\n"
        "- 调用 query_sentry / wiki_rag / net_check（Demo 模式启发式编排）\n\n"
        "【根因假设】\n"
        f"{root_cause}\n\n"
        "【证据】\n"
        f"{evidence_block}\n\n"
        "【建议】\n"
        f"{suggestion_block}\n\n"
        "——\n"
        "（当前为 DEMO_MODE，未调用真实 LLM。设置 DEMO_MODE=false 并配置 LLM_API_KEY 启用完整 ReAct。）"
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

    reply = synthesize_reply(text, observations)
    steps.append({"type": "answer", "node": "agent", "content": reply})
    return {"session_id": session_id, "reply": reply, "steps": steps}
