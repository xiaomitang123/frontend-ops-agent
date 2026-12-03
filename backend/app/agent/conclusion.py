"""V2.3 diagnosis conclusion contract.

Model may draft summary / suggestion / patch_suggestion.
Runtime fills citations / degraded_lanes / confidence / reused,
and only keeps file / line / commit when they appear in lane evidence.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Paths like src/views/Home.vue or webpack/runtime/load_chunk
_FILE_RE = re.compile(
    r"(?:^|[\s`\"'(])((?:src|app|pages|components|views|webpack)[/\\][\w./\\-]+\.\w{1,8})",
    re.IGNORECASE | re.MULTILINE,
)
_FILE_LABEL_RE = re.compile(
    r"(?:文件|culprit|filename)\s*[:：]\s*`?([^\s`|,]+)`?",
    re.IGNORECASE,
)
_LINE_RE = re.compile(
    r"(?:[:：]\s*|line\s*|lineno[=:\s]+|第\s*)(\d{1,5})\s*(?:行|:)",
    re.IGNORECASE,
)
_LINE_AT_FILE_RE = re.compile(
    r"([\w./\\-]+\.\w{1,8}):(\d{1,5})\b",
)
_COMMIT_RE = re.compile(
    r"(?:commit\s+`?|相关 commit\s+`?|sha[`:\s]+)([0-9a-f]{7,40})`?",
    re.IGNORECASE,
)
_COMMIT_BARE_RE = re.compile(r"\b([0-9a-f]{7,40})\b")


def empty_conclusion() -> dict[str, Any]:
    return {
        "summary": "",
        "file": None,
        "line": None,
        "commit": None,
        "suggestion": "",
        "patch_suggestion": None,
        "citations": [],
        "degraded_lanes": [],
        "confidence": "low",
        "reused": False,
    }


def extract_lane_facts(evidence: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Pull files / lines / commits that actually appear in each lane blob."""
    facts: dict[str, dict[str, Any]] = {}
    for item in evidence:
        lane = str(item.get("lane") or "unknown")
        text = str(item.get("content") or "")
        files = _extract_files(text)
        lines = _extract_lines(text)
        commits = _extract_commits(text)
        facts[lane] = {
            "ok": bool(item.get("ok")),
            "files": files,
            "lines": lines,
            "commits": commits,
            "content": text,
        }
    return facts


def _extract_files(text: str) -> list[str]:
    found: list[str] = []
    for match in _FILE_LABEL_RE.finditer(text):
        found.append(match.group(1).strip().rstrip(")"))
    for match in _FILE_RE.finditer(text):
        found.append(match.group(1).replace("\\", "/"))
    for match in _LINE_AT_FILE_RE.finditer(text):
        found.append(match.group(1).replace("\\", "/"))
    # Dedupe preserving order
    out: list[str] = []
    for item in found:
        cleaned = item.strip().strip("`")
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def _extract_lines(text: str) -> list[int]:
    found: list[int] = []
    for match in _LINE_AT_FILE_RE.finditer(text):
        found.append(int(match.group(2)))
    for match in _LINE_RE.finditer(text):
        found.append(int(match.group(1)))
    out: list[int] = []
    for item in found:
        if item not in out:
            out.append(item)
    return out


def _extract_commits(text: str) -> list[str]:
    found: list[str] = []
    for match in _COMMIT_RE.finditer(text):
        found.append(match.group(1).lower())
    # Only accept bare SHAs that look like the mock commits we know, or appear after "commit"
    for match in _COMMIT_BARE_RE.finditer(text):
        sha = match.group(1).lower()
        if len(sha) >= 7 and sha not in found:
            # Keep short SHAs that appear near commit language already captured,
            # or that are clearly hex commit ids in tool dumps.
            if "commit" in text.lower() or sha in {"8f3a2b1", "c91de44", "a1b2c3d"}:
                found.append(sha)
    out: list[str] = []
    for item in found:
        if item not in out:
            out.append(item)
    return out


def compute_confidence(facts: dict[str, dict[str, Any]]) -> str:
    logs_files = set(facts.get("logs", {}).get("files") or [])
    code_files = set(facts.get("code", {}).get("files") or [])
    all_files = set()
    all_commits: set[str] = set()
    for lane_facts in facts.values():
        all_files.update(lane_facts.get("files") or [])
        all_commits.update(lane_facts.get("commits") or [])

    if logs_files and code_files and (logs_files & code_files):
        return "high"
    if logs_files or code_files:
        # Only one side (or both without overlap) mentioned a file.
        if (logs_files and not code_files) or (code_files and not logs_files):
            return "medium"
        if logs_files and code_files:
            return "medium"
    if all_commits and not all_files:
        return "medium"
    if not all_files and not all_commits:
        return "low"
    return "medium"


def build_citations(
    *,
    file: str | None,
    commit: str | None,
    facts: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    citations: list[dict[str, str]] = []
    # Prefer stack (logs) for files and diff (code) for commits when both have them.
    file_order = ("logs", "code", "wiki", "network")
    commit_order = ("code", "logs", "wiki", "network")
    if file:
        for lane in (*file_order, *facts.keys()):
            lane_facts = facts.get(lane) or {}
            if file in (lane_facts.get("files") or []):
                citations.append({"type": "file", "value": file, "lane": lane})
                break
    if commit:
        for lane in (*commit_order, *facts.keys()):
            lane_facts = facts.get(lane) or {}
            if commit in (lane_facts.get("commits") or []):
                citations.append({"type": "commit", "value": commit, "lane": lane})
                break
    return citations


def pick_grounded_refs(
    draft: dict[str, Any],
    facts: dict[str, dict[str, Any]],
) -> tuple[str | None, int | None, str | None]:
    """Keep file/line/commit only when evidence contains them."""
    all_files: list[str] = []
    all_lines: list[int] = []
    all_commits: list[str] = []
    for lane_facts in facts.values():
        for f in lane_facts.get("files") or []:
            if f not in all_files:
                all_files.append(f)
        for line in lane_facts.get("lines") or []:
            if line not in all_lines:
                all_lines.append(line)
        for c in lane_facts.get("commits") or []:
            if c not in all_commits:
                all_commits.append(c)

    draft_file = _normalize_optional_str(draft.get("file"))
    draft_commit = _normalize_optional_str(draft.get("commit"))
    draft_line = draft.get("line")

    file = draft_file if draft_file in all_files else None
    if file is None and all_files:
        # Prefer Home.vue-style app paths over webpack runtime when available.
        preferred = next((f for f in all_files if f.endswith((".vue", ".tsx", ".ts", ".jsx", ".js"))), None)
        file = preferred or all_files[0]

    commit = draft_commit if draft_commit in all_commits else None
    if commit is None and all_commits:
        commit = all_commits[0]

    line: int | None = None
    if draft_line is not None:
        try:
            candidate = int(draft_line)
            if candidate in all_lines:
                line = candidate
        except (TypeError, ValueError):
            line = None
    if line is None and file:
        # Prefer line that appears next to the chosen file.
        for lane_facts in facts.values():
            content = lane_facts.get("content") or ""
            match = re.search(re.escape(file) + r":(\d{1,5})\b", content)
            if match:
                line = int(match.group(1))
                break
        if line is None and all_lines:
            line = all_lines[0]

    return file, line, commit


def finalize_conclusion(
    *,
    draft: dict[str, Any],
    evidence: list[dict[str, Any]],
    reused: bool = False,
) -> dict[str, Any]:
    facts = extract_lane_facts(evidence)
    degraded = [str(item.get("lane")) for item in evidence if not item.get("ok")]
    file, line, commit = pick_grounded_refs(draft, facts)
    confidence = compute_confidence(facts)
    citations = build_citations(file=file, commit=commit, facts=facts)

    summary = str(draft.get("summary") or "").strip()
    suggestion = str(draft.get("suggestion") or "").strip()
    patch = draft.get("patch_suggestion")
    patch_suggestion = str(patch).strip() if patch else None

    if not summary:
        summary = "证据不足，暂无法给出可靠根因。"
    if not suggestion:
        suggestion = "补充完整报错文案与影响页面后继续诊断。"

    return {
        "summary": summary,
        "file": file,
        "line": line,
        "commit": commit,
        "suggestion": suggestion,
        "patch_suggestion": patch_suggestion,
        "citations": citations,
        "degraded_lanes": degraded,
        "confidence": confidence,
        "reused": reused,
    }


def format_diagnosis_text(conclusion: dict[str, Any], *, write_intent: bool = False) -> str:
    """Human-readable fallback still used by older clients / approval draft."""
    parts = [
        "【现象 / 根因】",
        conclusion.get("summary") or "证据不足",
        "",
        "【定位】",
    ]
    loc = []
    if conclusion.get("file"):
        loc.append(f"文件 `{conclusion['file']}`")
    if conclusion.get("line") is not None:
        loc.append(f"第 {conclusion['line']} 行")
    if conclusion.get("commit"):
        loc.append(f"commit `{conclusion['commit']}`")
    parts.append(" · ".join(loc) if loc else "暂无可靠文件 / commit")
    parts.append("")
    parts.append(f"【置信度】{conclusion.get('confidence', 'low')}（规则计算，非模型自评）")
    citations = conclusion.get("citations") or []
    if citations:
        parts.append("")
        parts.append("【引用】")
        for item in citations:
            parts.append(f"- {item.get('type')}: `{item.get('value')}` ← {item.get('lane')}")
    parts.append("")
    parts.append("【建议】")
    parts.append(str(conclusion.get("suggestion") or ""))
    patch = conclusion.get("patch_suggestion")
    if patch:
        parts.append("")
        parts.append("【修改示意】")
        parts.append(str(patch))
    degraded = conclusion.get("degraded_lanes") or []
    if degraded:
        parts.append("")
        parts.append("【降级】")
        for lane in degraded:
            parts.append(f"- {lane}")
    if conclusion.get("reused"):
        parts.append("")
        parts.append("【复用】本结论来自近期相同错误签名。")
    if write_intent:
        parts.append("")
        parts.append("【待审批】诊断已完成。回复「确认」才会创建缺陷单，「取消」则只保留结论。")
    return "\n".join(parts).strip()


def draft_from_demo(incident: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic draft used in DEMO_MODE — mirrors former synthesize_reply heuristics."""
    joined = "\n\n".join(str(item.get("content") or "") for item in evidence if item.get("ok"))
    draft = {
        "summary": "证据不足，建议补充页面名与完整报错文案。",
        "suggestion": "补充完整报错文案与影响页面后继续诊断；必要时转人工值班。",
        "patch_suggestion": None,
        "file": None,
        "line": None,
        "commit": None,
    }

    if "8f3a2b1" in joined or ("props.data" in joined and "TypeError" in joined):
        draft.update(
            {
                "summary": (
                    "首页白屏：疑似 commit `8f3a2b1` 移除了 `Home.vue` 中 `props.data` 的默认值，"
                    "第 45 行访问 `props.data.items` 抛出 TypeError。"
                ),
                "suggestion": (
                    "恢复 `props.data` 默认值或改用可选链 `props.data?.items`；"
                    "热修后观察 Sentry 该错误 count 是否下降。"
                ),
                "patch_suggestion": (
                    "data: { type: Object, default: () => ({ items: [] }) },\n"
                    "// 或\n"
                    "const list = props.data?.items ?? []"
                ),
                "file": "src/views/Home.vue",
                "line": 45,
                "commit": "8f3a2b1",
            }
        )
    elif "degraded" in joined or "CDN" in incident.upper() or "cdn" in incident.lower() or "Chunk" in incident:
        draft.update(
            {
                "summary": "CDN 广州节点 degraded，可能导致静态资源加载变慢或偶发 ChunkLoadError。",
                "suggestion": "观察广州节点恢复，必要时切流/回源；核对 HTML 短缓存，引导用户强刷。",
                "patch_suggestion": None,
                "file": None,
                "line": None,
                "commit": None,
            }
        )
    elif "NetworkError" in joined or "gateway" in joined.lower() or "接口" in incident:
        draft.update(
            {
                "summary": "接口请求失败迹象：网关侧可用，需结合前端错误与网关日志继续核对。",
                "suggestion": "核对 `/api` 路径、鉴权与跨域；对照 Sentry NetworkError 与网关延迟。",
            }
        )

    if "degraded" in joined and "8f3a2b1" in joined:
        draft["summary"] = (
            str(draft["summary"])
            + " CDN 广州节点同时 degraded，可能放大白屏感知，但主因仍是代码改动。"
        )
    return draft


def parse_llm_draft(raw: str) -> dict[str, Any]:
    """Parse model JSON draft; fall back to section scraping. Never eval()."""
    text = (raw or "").strip()
    data: dict[str, Any] = {}
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            loaded = json.loads(text[start : end + 1])
            if isinstance(loaded, dict):
                data = loaded
        except json.JSONDecodeError:
            data = {}

    if not data.get("summary"):
        data["summary"] = _section(text, ("现象", "根因", "summary")) or text[:240]
    if not data.get("suggestion"):
        data["suggestion"] = _section(text, ("建议", "suggestion")) or ""
    if not data.get("patch_suggestion"):
        data["patch_suggestion"] = _section(text, ("修改示意", "patch", "patch_suggestion"))
    return {
        "summary": str(data.get("summary") or "").strip(),
        "suggestion": str(data.get("suggestion") or "").strip(),
        "patch_suggestion": (str(data["patch_suggestion"]).strip() if data.get("patch_suggestion") else None),
        "file": _normalize_optional_str(data.get("file")),
        "line": data.get("line"),
        "commit": _normalize_optional_str(data.get("commit")),
    }


def _section(text: str, titles: tuple[str, ...]) -> str | None:
    for title in titles:
        pattern = rf"【{re.escape(title)}[^】]*】\s*(.+?)(?=\n【|$)"
        match = re.search(pattern, text, re.DOTALL)
        if match:
            return match.group(1).strip()
        pattern = rf"(?im)^{re.escape(title)}\s*[:：]\s*(.+?)(?=\n\S|$)"
        match = re.search(pattern, text, re.DOTALL)
        if match:
            return match.group(1).strip()
    return None


def _normalize_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().strip("`")
    return text or None
