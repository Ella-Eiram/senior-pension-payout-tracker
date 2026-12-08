import unittest
from datetime import date

import testing  # noqa: F401
from core.dates import (compute_age, next_working_day, parse_date, parse_period, period_bounds,
                        period_of, shift_reason)
from core.exceptions import ValidationError


class TestParseDate(unittest.TestCase):
    def test_accepts_every_masterlist_format(self):
        for text in ("1950-03-14", "03/14/1950", "14-Mar-1950", "March 14, 1950", "1950/03/14"):
            self.assertEqual(parse_date(text), date(1950, 3, 14), text)

    def test_rejects_impossible_date(self):
        with self.assertRaises(ValidationError):
            parse_date("31/02/1950")

    def test_boundary_leap_day(self):
        self.assertEqual(parse_date("2024-02-29"), date(2024, 2, 29))
        with self.assertRaises(ValidationError):
            parse_date("2023-02-29")

    def test_empty_is_required(self):
        with self.assertRaises(ValidationError):
            parse_date("   ")


class TestAge(unittest.TestCase):
    def test_day_before_birthday(self):
        self.assertEqual(compute_age(date(1966, 12, 9), date(2026, 12, 8)), 59)

    def test_on_birthday(self):
        self.assertEqual(compute_age(date(1966, 12, 8), date(2026, 12, 8)), 60)


class TestPeriods(unittest.TestCase):
    def test_period_of(self):
        self.assertEqual(period_of(date(2026, 12, 8)), "2026-Q4")
        self.assertEqual(period_of(date(2026, 1, 1)), "2026-Q1")

    def test_bounds_of_q4_cross_year(self):
        self.assertEqual(period_bounds("2026-Q4"), (date(2026, 10, 1), date(2026, 12, 31)))

    def test_bad_period(self):
        for text in ("2026-Q5", "Q4-2026", ""):
            with self.assertRaises(ValidationError):
                parse_period(text)


class TestNextWorkingDay(unittest.TestCase):
    holidays = {date(2026, 12, 24): "Christmas Eve", date(2026, 12, 25): "Christmas Day",
                date(2026, 12, 8): "Immaculate Conception"}

    def test_working_day_is_kept(self):
        self.assertEqual(next_working_day(date(2026, 12, 9), self.holidays), date(2026, 12, 9))

    def test_holiday_moves_to_next_day(self):
        self.assertEqual(next_working_day(date(2026, 12, 8), self.holidays), date(2026, 12, 9))

    def test_holidays_then_weekend_chain(self):
        # Thu 24 + Fri 25 holidays, then Sat and Sun -> Monday 28 (recursion 4 levels deep)
        self.assertEqual(next_working_day(date(2026, 12, 24), self.holidays), date(2026, 12, 28))

    def test_depth_guard(self):
        every_day = {date(2027, 1, d): "x" for d in range(1, 32)} | {date(2027, 2, d): "x" for d in range(1, 10)}
        with self.assertRaises(ValidationError):
            next_working_day(date(2027, 1, 1), every_day)

    def test_shift_reason(self):
        self.assertIn("holiday", shift_reason(date(2026, 12, 8), self.holidays))
        self.assertIn("Saturday", shift_reason(date(2026, 12, 12), {}))
        self.assertEqual(shift_reason(date(2026, 12, 9), {}), "")


if __name__ == "__main__":
    unittest.main()
