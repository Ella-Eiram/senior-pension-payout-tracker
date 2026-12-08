"""Date handling used across the system: parsing the many date formats found in
barangay masterlists, computing age, quarterly periods, and moving payout dates
off weekends and holidays."""
import re
from datetime import date, timedelta

from core.exceptions import ValidationError

# Formats seen in barangay masterlists (tuple: fixed, tried in order).
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y", "%B %d, %Y", "%b %d, %Y", "%Y/%m/%d")
PERIOD_PATTERN = re.compile(r"^(\d{4})-Q([1-4])$")
MAX_SHIFT_DAYS = 31


def parse_date(text: str) -> date:
    from datetime import datetime

    value = (text or "").strip()
    if not value:
        raise ValidationError("Date is required")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValidationError(f"Unrecognized date '{value}'. Use YYYY-MM-DD")


def compute_age(birthdate: date, on: date | None = None) -> int:
    on = on or date.today()
    years = on.year - birthdate.year
    if (on.month, on.day) < (birthdate.month, birthdate.day):
        years -= 1  # birthday has not come yet this year
    return years


def period_of(day: date) -> str:
    quarter = (day.month - 1) // 3 + 1
    return f"{day.year}-Q{quarter}"


def parse_period(period: str) -> tuple[int, int]:
    match = PERIOD_PATTERN.match((period or "").strip())
    if not match:
        raise ValidationError("Period must look like 2026-Q4", field="period")
    return int(match.group(1)), int(match.group(2))


def period_bounds(period: str) -> tuple[date, date]:
    year, quarter = parse_period(period)
    start = date(year, 3 * (quarter - 1) + 1, 1)
    end_month = 3 * quarter
    next_start = date(year + end_month // 12, end_month % 12 + 1, 1)
    return start, next_start - timedelta(days=1)


def next_working_day(day: date, holidays: dict[date, str], _depth: int = 0) -> date:
    """Return `day` if it is a working day, otherwise the next one.

    Recursion: each call checks one day. Base case: the day is not a Saturday,
    Sunday or holiday, so it is returned. Recursive case: try the following
    day. Consecutive holidays (e.g. Dec 24, 25 + weekend) are handled
    naturally. A depth guard stops a bad holiday list from looping forever.
    """
    if _depth > MAX_SHIFT_DAYS:
        raise ValidationError("Could not find a working day within a month")
    if day.weekday() >= 5 or day in holidays:
        return next_working_day(day + timedelta(days=1), holidays, _depth + 1)
    return day


def shift_reason(original: date, holidays: dict[date, str]) -> str:
    if original in holidays:
        return f"{original.isoformat()} is a holiday ({holidays[original]})"
    if original.weekday() >= 5:
        return f"{original.isoformat()} falls on a {original.strftime('%A')}"
    return ""
