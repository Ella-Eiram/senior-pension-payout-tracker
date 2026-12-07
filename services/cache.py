"""Tiny JSON file cache for external API responses (stays within free limits)."""
import json
import time
from pathlib import Path


class JsonFileCache:
    def __init__(self, directory: str, ttl_seconds: int):
        self._dir = Path(directory)
        self._ttl = ttl_seconds

    def _path(self, key: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in key)
        return self._dir / f"{safe}.json"

    def get(self, key: str, allow_stale: bool = False):
        path = self._path(key)
        try:
            with path.open(encoding="utf-8") as fh:
                payload = json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None
        fresh = time.time() - payload.get("saved_at", 0) < self._ttl
        if fresh or allow_stale:
            return payload.get("data")
        return None

    def set(self, key: str, data) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump({"saved_at": time.time(), "data": data}, fh)
        tmp.replace(path)
