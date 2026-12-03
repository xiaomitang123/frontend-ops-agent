"""Mock code-diff lookup used by the code investigation lane."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.tools import tool

from app.tools._retry import with_retry

_DATA_PATH = Path(__file__).resolve().parent.parent / "mock_data" / "sentry_errors.json"

_DIFFS = {
    "8f3a2b1": """commit 8f3a2b1
src/views/Home.vue
@@ -40,7 +40,6 @@
-  data: { type: Object, default: () => ({ items: [] }) },
+  data: { type: Object },
@@ -45,1 +44,1 @@
-  const list = props.data?.items || []
+  const list = props.data.items.map((item) => item)
""",
}


def _load() -> list[dict]:
    with _DATA_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


@tool
@with_retry
def get_change_diff(keyword: str) -> str:
    """按关键词查找最近一次相关前端改动的 diff。

    只搜索改动文件名和提交说明。返回精简 diff，供根因分析使用。
    """
    needle = keyword.lower()
    hits: list[str] = []
    for error in _load():
        files = [error.get("culprit", "")]
        for commit in error.get("recent_commits") or []:
            files.extend(commit.get("files") or [])
            blob = " ".join(files + [commit.get("message", ""), error.get("message", "")]).lower()
            if any(token in blob for token in needle.replace(".", " ").split() if len(token) >= 3):
                sha = commit["sha"]
                diff = _DIFFS.get(sha, f"commit {sha}\n{commit.get('message', '')}\nfiles: {', '.join(files)}")
                hits.append(diff)
    if not hits:
        return f"未找到与「{keyword}」相关的近期代码改动。"
    return hits[0][:4000]
