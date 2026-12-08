"""Philippine public holidays from Nager.Date (https://date.nager.at, no key).

Used when generating payout schedules: a payout that lands on a holiday or a
weekend moves to the next working day. Note: Nager.Date announced that its v3
endpoints end on 31 January 2027; change BASE_URL when the new version is out.
"""
import json
from datetime import date
from pathlib import Path

import requests

from core.exceptions import HolidayServiceError
from services.cache import JsonFileCache

BASE_URL = "https://date.nager.at/api/v3/PublicHolidays"
FALLBACK_FILE = Path(__file__).resolve().parent.parent / "data" / "raw" / "ph_holidays_fallback.json"
CACHE_TTL = 7 * 24 * 3600


def fetch_ph_holidays(year: int, timeout: float = 5) -> list[dict]:
    url = f"{BASE_URL}/{year}/PH"
    try:
        res = requests.get(url, timeout=timeout)
        res.raise_for_status()
        payload = res.json()
    except (requests.RequestException, ValueError) as exc:
        raise HolidayServiceError("Holiday API unavailable") from exc
    return [{"date": h["date"], "name": h.get("localName") or h.get("name", "Holiday")}
            for h in payload]


def load_fallback(year: int) -> list[dict]:
    try:
        with FALLBACK_FILE.open(encoding="utf-8") as fh:
            items = json.load(fh)["holidays"]
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        raise HolidayServiceError("No holiday list available") from exc
    return [h for h in items if h["date"].startswith(str(year))]


class HolidayService:
    def __init__(self, cache_dir: str, timeout: float = 5, use_live: bool = True):
        self._cache = JsonFileCache(cache_dir, CACHE_TTL)
        self._timeout = timeout
        self._use_live = use_live

    def get_holidays(self, year: int) -> tuple[list[dict], str]:
        key = f"holidays_PH_{year}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached, "cache"
        if self._use_live:
            try:
                items = fetch_ph_holidays(year, self._timeout)
            except HolidayServiceError:
                pass
            else:
                self._cache.set(key, items)
                return items, "live"
        stale = self._cache.get(key, allow_stale=True)
        if stale is not None:
            return stale, "stale-cache"
        return load_fallback(year), "fallback"

    def holiday_map(self, *years: int) -> tuple[dict[date, str], set[str]]:
        """{date: name} for the given years, plus the set of sources used."""
        result: dict[date, str] = {}
        sources: set[str] = set()
        for year in sorted(set(years)):
            items, source = self.get_holidays(year)
            sources.add(source)
            for item in items:
                result[date.fromisoformat(item["date"])] = item["name"]
        return result, sources
