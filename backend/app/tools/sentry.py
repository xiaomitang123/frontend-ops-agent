"""Mock Sentry error query tool."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.tools import tool

from app.tools._retry import with_retry

_DATA_PATH = Path(__file__).resolve().parent.parent / "mock_data" / "sentry_errors.json"


def _load_errors() -> list[dict]:
    with _DATA_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def _score(error: dict, keyword: str) -> int:
    kw = keyword.lower()
    haystack = " ".join(
        [
            error.get("message", ""),
            error.get("culprit", ""),
            error.get("tags", {}).get("page", ""),
            " ".join(c.get("message", "") for c in error.get("recent_commits", [])),
        ]
    ).lower()
    score = 0
    for token in kw.replace(":", " ").replace(".", " ").split():
        if len(token) < 2:
            continue
        if token in haystack:
            score += 2
        if token in error.get("message", "").lower():
            score += 3
    return score


@tool
@with_retry
def query_sentry(keyword: str, limit: int = 3) -> str:
    """根据关键词查询前端错误堆栈（Mock Sentry）。

    适用于：白屏、TypeError、ChunkLoadError、某页面报错等。
    返回匹配的错误消息、堆栈、影响次数、相关 commit。
    """
    errors = _load_errors()
    ranked = sorted(errors, key=lambda e: _score(e, keyword), reverse=True)
    matched = [e for e in ranked if _score(e, keyword) > 0][:limit]
    if not matched:
        # Fallback: return top by count so agent still has signal
        matched = sorted(errors, key=lambda e: e.get("count", 0), reverse=True)[:limit]
        header = f"未精确匹配「{keyword}」，返回近期高频错误供参考：\n"
    else:
        header = f"Sentry 查询「{keyword}」命中 {len(matched)} 条：\n"

    lines = [header]
    for err in matched:
        lines.append(f"### [{err['id']}] {err['message']}")
        lines.append(f"- 文件: {err['culprit']} | 级别: {err['level']} | 次数: {err['count']}")
        lines.append(f"- 页面: {err.get('tags', {}).get('page', 'N/A')} | 时间: {err['timestamp']}")
        if err.get("stacktrace"):
            frame = err["stacktrace"][0]
            lines.append(
                f"- 堆栈顶帧: {frame['filename']}:{frame['lineno']} "
                f"in `{frame['function']}` → `{frame['context']}`"
            )
        for commit in err.get("recent_commits", []):
            lines.append(
                f"- 相关 commit `{commit['sha']}` by {commit['author']}: {commit['message']}"
            )
        lines.append("")
    return "\n".join(lines)
