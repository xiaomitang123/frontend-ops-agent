"""Test defaults: keep unit suites offline from LangSmith auto-tracing."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _disable_langsmith_auto_trace(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"

    monkeypatch.setattr(
        "app.observability.langsmith_client.langsmith_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        "app.observability.langsmith_client.ensure_langsmith_env",
        lambda: None,
    )
    monkeypatch.setattr(
        "app.observability.langsmith_client.get_callback_handler",
        lambda **_: None,
    )
    async def _no_trace_url(*_a, **_k):
        return None

    monkeypatch.setattr(
        "app.observability.langsmith_client.get_trace_url",
        _no_trace_url,
    )
