"""Unit tests for mock tools (no LLM required)."""

from app.tools.net_check import net_check
from app.tools.sentry import query_sentry
from app.tools.wiki_rag import wiki_rag


def test_query_sentry_home_typeerror():
    result = query_sentry.invoke({"keyword": "首页 TypeError props.data"})
    assert "props.data" in result or "Home.vue" in result
    assert "8f3a2b1" in result


def test_wiki_rag_white_screen():
    result = wiki_rag.invoke({"query": "首页白屏"})
    assert "白屏" in result
    assert "Home" in result or "props" in result.lower() or "排查" in result


def test_net_check_cdn():
    result = net_check.invoke({"target": "cdn.example.com"})
    assert "cdn.example.com" in result
    assert "状态" in result


def test_net_check_unknown_host():
    result = net_check.invoke({"target": "not-in-mock.test"})
    assert "unknown" in result.lower() or "未在 Mock" in result
