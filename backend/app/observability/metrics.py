"""In-process metrics for the Month 2 dashboard (works without Langfuse)."""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

_EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


class MetricsStore:
    def __init__(self, maxlen: int = 200) -> None:
        self._lock = threading.Lock()
        self._calls: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._total = 0
        self._success = 0
        self._fail = 0
        self._token_estimate = 0

    def record(
        self,
        *,
        session_id: str,
        ok: bool,
        duration_ms: float,
        step_count: int,
        mode: str,
        tools_used: list[str] | None = None,
        token_estimate: int = 0,
    ) -> None:
        with self._lock:
            self._total += 1
            if ok:
                self._success += 1
            else:
                self._fail += 1
            self._token_estimate += token_estimate
            self._calls.append(
                {
                    "ts": time.time(),
                    "session_id": session_id,
                    "ok": ok,
                    "duration_ms": duration_ms,
                    "step_count": step_count,
                    "mode": mode,
                    "tools_used": tools_used or [],
                    "token_estimate": token_estimate,
                }
            )

    def summary(self) -> dict[str, Any]:
        with self._lock:
            calls = list(self._calls)
            total = self._total
            success = self._success
            fail = self._fail
            tokens = self._token_estimate

        durations = [c["duration_ms"] for c in calls if c.get("ok")]
        avg_ms = sum(durations) / len(durations) if durations else 0.0
        tool_counts: dict[str, int] = {}
        for c in calls:
            for t in c.get("tools_used") or []:
                tool_counts[t] = tool_counts.get(t, 0) + 1

        # last 24h buckets (hour)
        now = time.time()
        buckets = {str(h): 0 for h in range(24)}
        for c in calls:
            age_h = int((now - c["ts"]) // 3600)
            if 0 <= age_h < 24:
                key = str(23 - age_h)
                buckets[key] = buckets.get(key, 0) + 1

        return {
            "total_calls": total,
            "success_calls": success,
            "failed_calls": fail,
            "success_rate": (success / total) if total else 0.0,
            "avg_duration_ms": round(avg_ms, 1),
            "token_estimate_total": tokens,
            "tool_usage": tool_counts,
            "recent_calls": list(reversed(calls[-20:])),
            "calls_last_24h": [{"hour_offset": int(k), "count": v} for k, v in sorted(buckets.items(), key=lambda x: int(x[0]))],
            "eval_scores": _load_eval_scores(),
        }


def _load_eval_scores() -> list[dict[str, Any]]:
    """Read real eval runs. Empty when no run exists — never invent a trend."""
    history = _EVAL_DIR / "history.jsonl"
    if history.exists():
        points: list[dict[str, Any]] = []
        for line in history.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            points.append(
                {
                    "label": row.get("label") or "",
                    "score": row.get("avg_score", 0),
                }
            )
        if points:
            return points[-12:]

    last = _EVAL_DIR / "last_run.json"
    if last.exists():
        try:
            data = json.loads(last.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        return [{"label": "last", "score": data.get("avg_score", 0)}]
    return []


metrics_store = MetricsStore()
