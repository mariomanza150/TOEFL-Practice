from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional


DEFAULT_TTL_SECONDS = 24 * 60 * 60


class SessionStore:
    """Simple JSON file-backed session store for UI + partner API."""

    def __init__(self, root: Path, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        self.root = root
        self.ttl_seconds = ttl_seconds
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        safe = "".join(ch for ch in session_id if ch.isalnum() or ch in "-_")
        if not safe or safe != session_id:
            raise KeyError("invalid session id")
        return self.root / f"{safe}.json"

    def _write_atomic(self, path: Path, data: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp_name, path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass

    def create(self, data: Dict[str, Any]) -> Dict[str, Any]:
        session_id = data.get("id") or uuid.uuid4().hex
        now = time.time()
        record = {
            **data,
            "id": session_id,
            "created_at": data.get("created_at", now),
            "updated_at": now,
            "expires_at": data.get("expires_at", now + self.ttl_seconds),
        }
        self._write_atomic(self._path(session_id), record)
        return record

    def get(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            path = self._path(session_id)
        except KeyError:
            return None
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        expires = float(data.get("expires_at") or 0)
        if expires and time.time() > expires:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        return data

    def save(self, data: Dict[str, Any]) -> Dict[str, Any]:
        session_id = str(data.get("id") or "")
        if not session_id:
            raise ValueError("session missing id")
        data = {**data, "updated_at": time.time()}
        self._write_atomic(self._path(session_id), data)
        return data

    def delete(self, session_id: str) -> None:
        try:
            path = self._path(session_id)
        except KeyError:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
