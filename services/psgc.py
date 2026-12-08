"""PSGC (Philippine Standard Geographic Code) barangay list.

External API: https://psgc.gitlab.io/api/ (community API built from PSA data,
no key needed). Used by the Acquire stage (residency check) and to fill the
barangays table. Order of sources: fresh cache -> live API -> stale cache ->
bundled copy in data/raw/. The system never crashes when the API is down."""
import json
from pathlib import Path

import requests

from core.exceptions import PSGCServiceError
from services.cache import JsonFileCache

BASE_URL = "https://psgc.gitlab.io/api"
FALLBACK_FILE = Path(__file__).resolve().parent.parent / "data" / "raw" / "barangays_lingayen.json"
CACHE_TTL = 30 * 24 * 3600  # barangay lists change rarely


def fetch_barangays(municipality_code: str, timeout: float = 5) -> list[dict]:
    """Call the live API and return only the fields we need."""
    url = f"{BASE_URL}/cities-municipalities/{municipality_code}/barangays/"
    try:
        res = requests.get(url, timeout=timeout, headers={"Accept": "application/json"})
        res.raise_for_status()
        payload = res.json()
    except (requests.RequestException, ValueError) as exc:
        raise PSGCServiceError("PSGC barangay API is unavailable") from exc
    if not isinstance(payload, list) or not payload:
        raise PSGCServiceError("PSGC returned an empty barangay list")
    return sorted(({"code": item["code"], "name": item["name"]} for item in payload),
                  key=lambda b: b["name"])


def load_fallback(municipality_code: str) -> list[dict]:
    try:
        with FALLBACK_FILE.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise PSGCServiceError("No barangay list available (API down, no fallback)") from exc
    if data.get("municipality_code") != municipality_code:
        raise PSGCServiceError("Bundled barangay list is for a different municipality")
    return data["barangays"]


class PSGCService:
    def __init__(self, cache_dir: str, timeout: float = 5, use_live: bool = True):
        self._cache = JsonFileCache(cache_dir, CACHE_TTL)
        self._timeout = timeout
        self._use_live = use_live

    def get_barangays(self, municipality_code: str) -> tuple[list[dict], str]:
        """Return (barangays, source) where source is cache|live|stale-cache|fallback."""
        key = f"psgc_{municipality_code}"
        cached = self._cache.get(key)
        if cached:
            return cached, "cache"
        if self._use_live:
            try:
                items = fetch_barangays(municipality_code, self._timeout)
            except PSGCServiceError:
                pass
            else:
                self._cache.set(key, items)
                return items, "live"
        stale = self._cache.get(key, allow_stale=True)
        if stale:
            return stale, "stale-cache"
        return load_fallback(municipality_code), "fallback"
