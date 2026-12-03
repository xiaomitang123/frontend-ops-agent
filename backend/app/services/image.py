"""Multimodal helper: turn error screenshots into text notes for the agent."""

from __future__ import annotations

import base64
import logging
import re
from typing import Any

import httpx
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings

logger = logging.getLogger(__name__)

VISION_PROMPT = (
    "这是一张前端报错截图。请提取：页面名称、可见错误文案、堆栈关键行、"
    "浏览器/控制台线索。用中文简洁列出要点，不要猜测看不到的内容。"
)


async def describe_image(
    *,
    image_url: str | None = None,
    image_base64: str | None = None,
) -> str | None:
    """Describe an error screenshot via vision LLM, with a heuristic fallback."""
    if not image_url and not image_base64:
        return None

    data_url = await _to_data_url(image_url=image_url, image_base64=image_base64)
    if not data_url:
        return "收到图片但无法解析，请补充文字描述错误信息。"

    # Heuristic: if payload contains readable error-like ASCII, surface it
    heuristic = _heuristic_from_payload(image_base64 or "")
    try:
        settings = get_settings()
        if not settings.has_llm_credentials:
            raise RuntimeError("LLM_API_KEY missing in .env")
        llm = ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.llm_api_key_value,
            base_url=settings.llm_base_url,
            temperature=0,
            max_tokens=400,
        )
        msg = HumanMessage(
            content=[
                {"type": "text", "text": VISION_PROMPT},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]
        )
        resp = await llm.ainvoke([msg])
        text = resp.content if isinstance(resp.content, str) else str(resp.content)
        if heuristic:
            return f"{text}\n\n(本地启发式提取)\n{heuristic}"
        return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("vision describe failed: %s", exc)
        if heuristic:
            return f"视觉模型暂不可用，基于图片元信息/嵌入文本的启发式结果：\n{heuristic}"
        return (
            "视觉模型暂不可用。已收到报错截图，请同时用文字补充错误信息，"
            f"例如 TypeError / 白屏页面名。（原因: {exc}）"
        )


async def _to_data_url(
    *,
    image_url: str | None,
    image_base64: str | None,
) -> str | None:
    if image_base64:
        raw = image_base64.strip()
        if raw.startswith("data:"):
            return raw
        mime = _guess_mime(raw)
        return f"data:{mime};base64,{raw}"

    if image_url:
        if image_url.startswith("data:"):
            return image_url
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(image_url)
                r.raise_for_status()
                mime = r.headers.get("content-type", "image/png").split(";")[0]
                b64 = base64.b64encode(r.content).decode("ascii")
                return f"data:{mime};base64,{b64}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("fetch image_url failed: %s", exc)
            return None
    return None


def _guess_mime(b64: str) -> str:
    try:
        head = base64.b64decode(b64[:64] + "==")
        if head.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if head.startswith(b"\x89PNG"):
            return "image/png"
        if head.startswith(b"GIF"):
            return "image/gif"
        if head.startswith(b"RIFF"):
            return "image/webp"
    except Exception:  # noqa: BLE001
        pass
    return "image/png"


def _heuristic_from_payload(b64: str) -> str | None:
    """Best-effort extract ASCII error snippets if the client embedded text in base64 name."""
    if not b64:
        return None
    # Allow callers to pass a plain text "pseudo image" for demos without vision
    if b64.startswith("text:"):
        return b64[5:].strip()
    try:
        # Only scan small payloads; skip large binary images
        if len(b64) > 8000:
            return None
        raw = base64.b64decode(b64 + "==")
        text = raw.decode("utf-8", errors="ignore")
        hits = re.findall(
            r"(TypeError|ReferenceError|ChunkLoadError|Error)[^\n]{0,120}",
            text,
        )
        if hits:
            return "；".join(hits[:5])
    except Exception:  # noqa: BLE001
        return None
    return None


def alert_to_prompt(payload: dict[str, Any]) -> str:
    """Normalize Sentry/Prometheus-like webhook JSON into a user prompt."""
    # Sentry-like
    if "event" in payload or "message" in payload or "culprit" in payload:
        event = payload.get("event") or payload
        message = event.get("message") or event.get("title") or payload.get("message")
        culprit = event.get("culprit") or payload.get("culprit")
        level = event.get("level") or payload.get("level", "error")
        tags = event.get("tags") or payload.get("tags") or {}
        project = payload.get("project") or event.get("project") or "unknown"
        return (
            f"收到自动告警（疑似 Sentry）：\n"
            f"- 项目: {project}\n"
            f"- 级别: {level}\n"
            f"- 消息: {message}\n"
            f"- 位置: {culprit}\n"
            f"- 标签: {tags}\n"
            f"请按前端故障排查流程诊断，并给出根因与建议。"
        )

    # Prometheus Alertmanager-like
    if "alerts" in payload:
        alerts = payload.get("alerts") or []
        lines = ["收到 Prometheus/Alertmanager 告警："]
        for a in alerts[:5]:
            labels = a.get("labels") or {}
            ann = a.get("annotations") or {}
            lines.append(
                f"- [{a.get('status', 'firing')}] {labels.get('alertname', 'alert')}: "
                f"{ann.get('summary') or ann.get('description') or labels}"
            )
        lines.append("请诊断对前端服务的影响并给出处理建议。")
        return "\n".join(lines)

    return f"收到告警 Webhook，原始数据如下，请分析：\n{payload}"
