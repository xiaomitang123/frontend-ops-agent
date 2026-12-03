"""LangSmith tracing — driven by LANGSMITH_* in backend/.env (Langfuse paused).

Uses SmithDB-backed APIs (`client.runs.retrieve` / `client.runs.get_url`) instead of
deprecated `read_run` / `get_run_url` (removed on LangSmith Cloud 2027-01-31).
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

_project_id_cache: dict[str, str] = {}


def ensure_langsmith_env() -> None:
    """Push Settings into os.environ so LangChain auto-tracing picks them up."""
    settings = get_settings()
    project = settings.langsmith_project_name
    if settings.langsmith_api_key_value:
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key_value
    if settings.langsmith_endpoint:
        os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    if project:
        os.environ["LANGSMITH_PROJECT"] = project
    os.environ["LANGSMITH_TRACING"] = "true" if settings.langsmith_ready else "false"
    # Compat aliases — always overwrite so project renames take effect without stale env
    if settings.langsmith_ready:
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_API_KEY"] = settings.langsmith_api_key_value
        os.environ["LANGCHAIN_ENDPOINT"] = settings.langsmith_endpoint
        os.environ["LANGCHAIN_PROJECT"] = project
    else:
        os.environ["LANGCHAIN_TRACING_V2"] = "false"


def langsmith_enabled() -> bool:
    return get_settings().langsmith_ready


def get_client():
    if not langsmith_enabled():
        return None
    ensure_langsmith_env()
    try:
        from langsmith import Client

        settings = get_settings()
        return Client(
            api_key=settings.langsmith_api_key_value,
            api_url=settings.langsmith_endpoint or None,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("LangSmith Client unavailable: %s", exc)
        return None


def new_run_id() -> str:
    return str(uuid.uuid4())


def get_callback_handler(*, session_id: str, metadata: dict[str, Any] | None = None):
    """Optional explicit tracer (also used to resolve run URLs more reliably)."""
    if not langsmith_enabled():
        return None
    ensure_langsmith_env()
    try:
        from langchain_core.tracers.langchain import LangChainTracer

        client = get_client()
        settings = get_settings()
        meta = {"session_id": session_id, **(metadata or {})}
        return LangChainTracer(
            project_name=settings.langsmith_project_name,
            client=client,
            tags=["frontend-ops-agent", f"session:{session_id}"],
            metadata={k: str(v) for k, v in meta.items()},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to create LangSmith tracer: %s", exc)
        return None


async def _resolve_project_id(client: Any) -> str | None:
    settings = get_settings()
    project_name = settings.langsmith_project_name
    if not project_name:
        return None
    cached = _project_id_cache.get(project_name)
    if cached:
        return cached
    try:
        project = await client.aread_project(project_name=project_name)
        project_id = str(getattr(project, "id", "") or "")
        if project_id:
            _project_id_cache[project_name] = project_id
            return project_id
    except Exception as exc:  # noqa: BLE001
        logger.debug("aread_project(%s) failed: %s", project_name, exc)
    return None


def _project_id_from_run(run: Any) -> str | None:
    for attr in ("project_id", "session_id"):
        value = getattr(run, attr, None)
        if value:
            return str(value)
    return None


def _start_time_iso(run: Any) -> str | None:
    start = getattr(run, "start_time", None)
    if start is None:
        return None
    if hasattr(start, "isoformat"):
        try:
            return start.isoformat()
        except Exception:  # noqa: BLE001
            return None
    return str(start) if start else None


async def _url_for_run(client: Any, *, run_id: str, project_id: str, run: Any | None = None) -> str | None:
    trace_id = None
    start_time = None
    if run is not None:
        trace_id = getattr(run, "trace_id", None)
        start_time = _start_time_iso(run)
    if not trace_id:
        # retrieve enough fields for get_url
        for _ in range(3):
            try:
                run = await client.runs.retrieve(
                    run_id,
                    project_id=project_id,
                    selects=["ID", "PROJECT_ID", "TRACE_ID", "START_TIME"],
                )
                trace_id = getattr(run, "trace_id", None)
                start_time = _start_time_iso(run)
                break
            except Exception as exc:  # noqa: BLE001
                logger.debug("runs.retrieve(%s) failed: %s", run_id, exc)
                continue
    if not trace_id:
        return None
    kwargs: dict[str, Any] = {
        "project_id": project_id,
        "trace_id": str(trace_id),
    }
    if start_time:
        kwargs["start_time"] = start_time
    response = await client.runs.get_url(str(run_id), **kwargs)
    url = getattr(response, "url", None)
    return str(url) if url else None


async def get_trace_url(handler: Any = None, run_id: str | None = None) -> str | None:
    settings = get_settings()
    if not settings.langsmith_ready:
        return None

    client = get_client()
    if client is None:
        return None

    project_id = await _resolve_project_id(client)

    if run_id and project_id:
        try:
            url = await _url_for_run(client, run_id=run_id, project_id=project_id)
            if url:
                return url
        except Exception as exc:  # noqa: BLE001
            logger.debug("get_trace_url via run_id failed: %s", exc)

    latest = getattr(handler, "latest_run", None) if handler is not None else None
    if latest is not None:
        try:
            latest_id = str(getattr(latest, "id", "") or run_id or "")
            latest_project = _project_id_from_run(latest) or project_id
            if latest_id and latest_project:
                url = await _url_for_run(
                    client,
                    run_id=latest_id,
                    project_id=latest_project,
                    run=latest,
                )
                if url:
                    return url
        except Exception as exc:  # noqa: BLE001
            logger.debug("get_trace_url via latest_run failed: %s", exc)

    # Fallback: project page (still useful when a specific run isn't ready yet)
    if settings.langsmith_project_name:
        return "https://smith.langchain.com"
    return None


def flush_langsmith(handler: Any = None) -> None:
    if handler is not None and hasattr(handler, "wait_for_pending"):
        try:
            handler.wait_for_pending()
            return
        except Exception as exc:  # noqa: BLE001
            logger.debug("langsmith wait_for_pending failed: %s", exc)
    client = get_client()
    if client is not None and hasattr(client, "flush"):
        try:
            client.flush()
        except Exception as exc:  # noqa: BLE001
            logger.debug("langsmith client flush failed: %s", exc)
