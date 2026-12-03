"""Mock network / CDN diagnostic tool."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.tools import tool

from app.tools._retry import with_retry

_DATA_PATH = Path(__file__).resolve().parent.parent / "mock_data" / "cdn_status.json"


def _load_status() -> dict:
    with _DATA_PATH.open(encoding="utf-8") as f:
        return json.load(f)


@tool
@with_retry
def net_check(target: str = "cdn.example.com") -> str:
    """检查目标主机的网络 / CDN 状态（Mock Ping & CDN）。

    target 可为域名，如 cdn.example.com、static.example.com、gateway.example.com。
    返回延迟、边缘节点状态、近期故障。
    """
    data = _load_status()
    key = target.strip().lower()
    # Fuzzy match host keys
    matched_key = next((k for k in data if k != "default" and (k in key or key in k)), None)
    info = data.get(matched_key) if matched_key else data["default"]
    if info is data.get("default") or info.get("host") == "unknown":
        info = {**data["default"], "host": target}

    lines = [
        f"网络诊断目标: {info.get('host', target)}",
        f"- 总体状态: {info.get('status')}",
        f"- HTTP: {info.get('http_status')} | 延迟: {info.get('latency_ms')} ms",
        "- 边缘节点:",
    ]
    for node in info.get("edge_nodes", []):
        note = f" ({node['note']})" if node.get("note") else ""
        lines.append(
            f"  · {node['region']}: {node['status']}, {node['latency_ms']} ms{note}"
        )
    incidents = info.get("recent_incidents") or []
    if incidents:
        lines.append("- 近期事件:")
        for inc in incidents:
            lines.append(f"  · {inc}")
    else:
        lines.append("- 近期事件: 无")
    return "\n".join(lines)
