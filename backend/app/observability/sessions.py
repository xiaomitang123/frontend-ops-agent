"""Lightweight session history for the monitor UI."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from app.config import get_settings


class SessionStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _path(self) -> Path:
        path = Path(get_settings().sessions_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("{}", encoding="utf-8")
        return path

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self._path().read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def _write(self, data: dict[str, Any]) -> None:
        self._path().write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def upsert_turn(
        self,
        *,
        session_id: str,
        user_message: str,
        reply: str,
        steps: list[dict[str, Any]],
        duration_ms: float,
        trace_id: str | None = None,
        trace_url: str | None = None,
        mode: str = "demo",
        conclusion: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            data = self._read()
            session = data.get(session_id) or {
                "session_id": session_id,
                "created_at": time.time(),
                "title": user_message[:40] or session_id,
                "turns": [],
            }
            if not session.get("title"):
                session["title"] = user_message[:40] or session_id
            session["updated_at"] = time.time()
            turn: dict[str, Any] = {
                "user": user_message,
                "reply": reply,
                "steps": steps,
                "duration_ms": duration_ms,
                "trace_id": trace_id,
                "trace_url": trace_url,
                "mode": mode,
                "ts": time.time(),
            }
            if conclusion is not None:
                turn["conclusion"] = conclusion
            session["turns"].append(turn)
            data[session_id] = session
            self._write(data)

    def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            data = self._read()
        items = list(data.values())
        items.sort(key=lambda s: s.get("updated_at", 0), reverse=True)
        out = []
        for s in items[:limit]:
            turns = s.get("turns") or []
            out.append(
                {
                    "session_id": s["session_id"],
                    "title": s.get("title") or s["session_id"],
                    "updated_at": s.get("updated_at"),
                    "created_at": s.get("created_at"),
                    "turn_count": len(turns),
                    "last_reply_preview": (turns[-1]["reply"][:80] if turns else ""),
                }
            )
        return out

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            data = self._read()
        return data.get(session_id)


session_store = SessionStore()
