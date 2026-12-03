"""Retry wrapper for tool failures (max N attempts, then fallback message)."""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable
from typing import ParamSpec, TypeVar

from app.config import get_settings

logger = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")

FALLBACK = (
    "工具暂时不可用（已重试耗尽）。请稍后重试，或转人工值班排查。"
    "若问题紧急，建议：1) 查 Sentry 影响面 2) 确认最近发布 3) 必要时回滚。"
)


# 只重试瞬时故障。鉴权、参数、数据不存在重试不会变好，还会打爆外部 API。
_TRANSIENT = (TimeoutError, ConnectionError, OSError)


def with_retry(func: Callable[P, R]) -> Callable[P, R | str]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R | str:
        max_retries = get_settings().max_tool_retries
        last_error: Exception | None = None
        for attempt in range(1, max_retries + 1):
            try:
                return func(*args, **kwargs)
            except _TRANSIENT as exc:
                last_error = exc
                logger.warning(
                    "tool %s transient failure %s/%s: %s",
                    func.__name__,
                    attempt,
                    max_retries,
                    exc,
                )
            except Exception as exc:  # noqa: BLE001 — tool boundary
                logger.warning("tool %s failed without retry: %s", func.__name__, exc)
                return f"工具调用失败（参数或权限错误，未重试）：{exc}"
        return f"{FALLBACK} 最后错误: {last_error}"

    return wrapper
