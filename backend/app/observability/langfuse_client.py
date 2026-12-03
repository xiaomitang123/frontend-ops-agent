"""Optional Langfuse integration for LangGraph / LangChain callbacks."""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

_handler_cls = None
_import_error: str | None = None


def _load_handler_cls():
    global _handler_cls, _import_error
    if _handler_cls is not None or _import_error:
        return _handler_cls
    try:
        from langfuse.langchain import CallbackHandler  # langfuse v3

        _handler_cls = CallbackHandler
        return _handler_cls
    except Exception:  # noqa: BLE001
        try:
            from langfuse.callback import CallbackHandler  # langfuse v2

            _handler_cls = CallbackHandler
            return _handler_cls
        except Exception as exc:  # noqa: BLE001
            _import_error = str(exc)
            logger.warning("Langfuse CallbackHandler unavailable: %s", exc)
            return None


def langfuse_enabled() -> bool:
    return get_settings().langfuse_ready and _load_handler_cls() is not None


def get_callback_handler(*, session_id: str, metadata: dict[str, Any] | None = None):
    """Return a Langfuse callback handler or None if disabled/unavailable."""
    if not get_settings().langfuse_ready:
        return None
    cls = _load_handler_cls()
    if cls is None:
        return None
    settings = get_settings()
    try:
        # Prefer explicit credentials; env vars also work for cloud
        handler = cls(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key_value,
            host=settings.langfuse_host,
            session_id=session_id,
            metadata=metadata or {},
        )
        return handler
    except TypeError:
        # Older SDK signature
        try:
            handler = cls()
            if hasattr(handler, "session_id"):
                handler.session_id = session_id
            return handler
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to create Langfuse handler: %s", exc)
            return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to create Langfuse handler: %s", exc)
        return None


def get_trace_url(handler: Any) -> str | None:
    if handler is None:
        return None
    for attr in ("get_trace_url", "trace_url"):
        value = getattr(handler, attr, None)
        if callable(value):
            try:
                return value()
            except Exception:  # noqa: BLE001
                continue
        if isinstance(value, str) and value:
            return value
    # Fallback: link to project traces list
    settings = get_settings()
    if settings.langfuse_host:
        return settings.langfuse_host.rstrip("/")
    return None


def flush_langfuse(handler: Any = None) -> None:
    if handler is not None and hasattr(handler, "flush"):
        try:
            handler.flush()
        except Exception as exc:  # noqa: BLE001
            logger.debug("langfuse handler flush failed: %s", exc)
    try:
        from langfuse import get_client

        get_client().flush()
    except Exception:  # noqa: BLE001
        pass
