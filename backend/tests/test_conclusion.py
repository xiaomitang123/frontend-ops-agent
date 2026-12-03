"""V2.3 conclusion contract: confidence / citations / grounded refs."""

from app.agent.conclusion import (
    draft_from_demo,
    finalize_conclusion,
    format_diagnosis_text,
    parse_llm_draft,
)


def _home_evidence():
    return [
        {
            "lane": "logs",
            "ok": True,
            "content": (
                "Sentry 查询命中：\n"
                "- 文件: src/views/Home.vue | 级别: error\n"
                "- 堆栈顶帧: src/views/Home.vue:45 in `Home.setup`\n"
                "- 相关 commit `8f3a2b1` by alice: remove default empty object for props.data\n"
            ),
        },
        {
            "lane": "code",
            "ok": True,
            "content": (
                "commit 8f3a2b1\n"
                "src/views/Home.vue\n"
                "-  data: { type: Object, default: () => ({ items: [] }) },\n"
                "+  data: { type: Object },\n"
            ),
        },
        {
            "lane": "wiki",
            "ok": True,
            "content": "手册：首页白屏常见于 props 默认值被删。",
        },
    ]


def test_high_confidence_when_stack_and_diff_share_file():
    draft = draft_from_demo("首页白屏 TypeError props.data", _home_evidence())
    conclusion = finalize_conclusion(draft=draft, evidence=_home_evidence())
    assert conclusion["confidence"] == "high"
    assert conclusion["file"] == "src/views/Home.vue"
    assert conclusion["line"] == 45
    assert conclusion["commit"] == "8f3a2b1"
    assert any(c["type"] == "file" and c["lane"] in {"logs", "code"} for c in conclusion["citations"])
    assert any(c["type"] == "commit" for c in conclusion["citations"])


def test_ungrounded_file_is_dropped():
    evidence = [
        {"lane": "logs", "ok": True, "content": "Sentry: 暂无匹配堆栈"},
        {"lane": "code", "ok": True, "content": "未找到相关改动"},
    ]
    draft = {
        "summary": "猜测是 Foo.tsx",
        "suggestion": "回滚",
        "patch_suggestion": None,
        "file": "src/views/Foo.tsx",
        "line": 99,
        "commit": "deadbeef",
    }
    conclusion = finalize_conclusion(draft=draft, evidence=evidence)
    assert conclusion["file"] is None
    assert conclusion["line"] is None
    assert conclusion["commit"] is None
    assert conclusion["confidence"] == "low"
    assert conclusion["citations"] == []


def test_degraded_lanes_filled_by_runtime():
    evidence = [
        {"lane": "logs", "ok": False, "content": "logs 超时"},
        {"lane": "wiki", "ok": True, "content": "手册条目"},
    ]
    draft = draft_from_demo("看看这个报错", evidence)
    conclusion = finalize_conclusion(draft=draft, evidence=evidence)
    assert conclusion["degraded_lanes"] == ["logs"]
    text = format_diagnosis_text(conclusion)
    assert "降级" in text


def test_parse_llm_draft_ignores_model_confidence():
    raw = """
    {
      "summary": "首页白屏由 props 默认值缺失引起",
      "suggestion": "恢复默认值",
      "patch_suggestion": "data: { default: () => ({}) }",
      "file": "src/views/Home.vue",
      "line": 45,
      "commit": "8f3a2b1",
      "confidence": "high"
    }
    """
    draft = parse_llm_draft(raw)
    assert "confidence" not in draft
    assert draft["file"] == "src/views/Home.vue"
