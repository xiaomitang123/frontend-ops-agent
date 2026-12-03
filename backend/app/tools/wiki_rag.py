"""Mock wiki RAG retrieval tool."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.tools import tool

from app.tools._retry import with_retry

_DATA_PATH = Path(__file__).resolve().parent.parent / "mock_data" / "wiki_docs.json"


def _load_docs() -> list[dict]:
    with _DATA_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def _score(doc: dict, query: str) -> int:
    q = query.lower()
    tokens = [t for t in q.replace(":", " ").split() if len(t) >= 2]
    score = 0
    title = doc.get("title", "").lower()
    content = doc.get("content", "").lower()
    tags = [t.lower() for t in doc.get("tags", [])]
    for token in tokens:
        if token in title:
            score += 5
        if any(token in tag or tag in token for tag in tags):
            score += 4
        if token in content:
            score += 2
    return score


@tool
@with_retry
def wiki_rag(query: str, top_k: int = 2) -> str:
    """检索内部《前端故障排查手册》知识库（Mock RAG）。

    适用于：白屏 SOP、CDN/Chunk 问题、store 循环依赖、值班响应流程。
    """
    docs = _load_docs()
    ranked = sorted(docs, key=lambda d: _score(d, query), reverse=True)
    matched = [d for d in ranked if _score(d, query) > 0][:top_k]
    if not matched:
        matched = docs[:top_k]
        header = f"知识库未精确命中「{query}」，返回通用手册片段：\n"
    else:
        header = f"知识库检索「{query}」命中 {len(matched)} 篇：\n"

    parts = [header]
    for doc in matched:
        parts.append(f"### {doc['title']} ({doc['id']})")
        parts.append(f"标签: {', '.join(doc.get('tags', []))}")
        parts.append(doc["content"])
        parts.append("")
    return "\n".join(parts)
