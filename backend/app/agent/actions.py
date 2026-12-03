"""Pending write approvals. Read-only diagnosis never creates these."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from app.config import get_settings


class ActionStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _path(self) -> Path:
        path = Path(get_settings().sessions_path).with_name("actions.json")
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
        self._path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def create(self, *, action_id: str, session_id: str, thread_id: str, draft: str) -> dict[str, Any]:
        record = {
            "action_id": action_id,
            "session_id": session_id,
            "thread_id": thread_id,
            "draft": draft,
            "status": "pending",
            "created_at": time.time(),
        }
        with self._lock:
            data = self._read()
            data[action_id] = record
            self._write(data)
        return record

    def get(self, action_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._read().get(action_id)

    def latest_pending(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            rows = [
                row
                for row in self._read().values()
                if row.get("session_id") == session_id and row.get("status") == "pending"
            ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.get("created_at", 0))

    def resolve(self, action_id: str, status: str, note: str) -> dict[str, Any] | None:
        with self._lock:
            data = self._read()
            row = data.get(action_id)
            if not row:
                return None
            row["status"] = status
            row["note"] = note
            row["resolved_at"] = time.time()
            data[action_id] = row
            self._write(data)
            return row


action_store = ActionStore()
