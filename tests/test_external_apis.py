"""External APIs are replaced with fakes (unittest.mock.patch), so these
tests never depend on the internet and can test the failure path."""
import tempfile
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

import requests

import testing  # noqa: F401
from core.exceptions import HolidayServiceError, PSGCServiceError
from services import holidays as hol
from services import psgc


def fake_response(payload, status=200):
    res = MagicMock()
    res.json.return_value = payload
    res.status_code = status
    if status >= 400:
        res.raise_for_status.side_effect = requests.HTTPError(f"{status} error")
    return res


class TestPSGC(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.mkdtemp()

    @patch("services.psgc.requests.get")
    def test_live_call_keeps_needed_fields_and_caches(self, get):
        get.return_value = fake_response([{"code": "2", "name": "Baay", "oldName": ""}, {"code": "1", "name": "Aliwekwek"}])
        service = psgc.PSGCService(self.cache)
        items, source = service.get_barangays("015522000")
        self.assertEqual((source, items[0]), ("live", {"code": "1", "name": "Aliwekwek"}))
        items, source = service.get_barangays("015522000")
        self.assertEqual(source, "cache")
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["timeout"], 5)

    @patch("services.psgc.requests.get", side_effect=requests.Timeout("slow"))
    def test_timeout_falls_back_to_bundled_list(self, _get):
        items, source = psgc.PSGCService(self.cache).get_barangays("015522000")
        self.assertEqual(source, "fallback")
        self.assertEqual(len(items), 32)

    @patch("services.psgc.requests.get")
    def test_http_error_and_empty_list_raise(self, get):
        get.return_value = fake_response({}, status=503)
        with self.assertRaises(PSGCServiceError):
            psgc.fetch_barangays("015522000")
        get.return_value = fake_response([])
        with self.assertRaises(PSGCServiceError):
            psgc.fetch_barangays("015522000")

    def test_no_fallback_for_other_town(self):
        with self.assertRaises(PSGCServiceError):
            psgc.PSGCService(self.cache, use_live=False).get_barangays("012800000")


class TestHolidays(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.mkdtemp()

    @patch("services.holidays.requests.get")
    def test_live_call(self, get):
        get.return_value = fake_response([{"date": "2026-12-25", "localName": "Araw ng Pasko", "name": "Christmas Day"}])
        holidays, sources = hol.HolidayService(self.cache).holiday_map(2026)
        self.assertEqual(holidays, {date(2026, 12, 25): "Araw ng Pasko"})
        self.assertEqual(sources, {"live"})
        self.assertIn("/2026/PH", get.call_args.args[0])

    @patch("services.holidays.requests.get", side_effect=requests.ConnectionError("down"))
    def test_api_down_uses_fallback(self, _get):
        items, source = hol.HolidayService(self.cache).get_holidays(2026)
        self.assertEqual(source, "fallback")
        self.assertIn("2026-12-25", [h["date"] for h in items])

    @patch("services.holidays.requests.get")
    def test_fetch_raises_custom_error(self, get):
        get.return_value = fake_response({}, status=429)
        with self.assertRaises(HolidayServiceError):
            hol.fetch_ph_holidays(2026)


if __name__ == "__main__":
    unittest.main()
