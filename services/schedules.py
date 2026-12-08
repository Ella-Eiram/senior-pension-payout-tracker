"""Payout schedules per barangay and quarter. Dates that land on a weekend or
a PH holiday (Nager.Date) are moved to the next working day."""
from datetime import date, datetime, timedelta

from core.dates import next_working_day, parse_date, parse_period, period_bounds, shift_reason
from core.exceptions import DuplicateRecordError, NotFoundError, RecordInUseError, ValidationError

STATUSES = ("scheduled", "open", "closed")
SELECT_SQL = (
    "SELECT s.*, b.name AS barangay_name, "
    "(SELECT COUNT(*) FROM claims c WHERE c.schedule_id = s.id) AS claimed_count, "
    "(SELECT COALESCE(SUM(c.amount), 0) FROM claims c WHERE c.schedule_id = s.id) AS released, "
    "(SELECT COUNT(*) FROM beneficiaries bf WHERE bf.barangay_code = s.barangay_code "
    " AND bf.status = 'eligible') AS eligible_count "
    "FROM payout_schedules s JOIN barangays b ON b.code = s.barangay_code")


def list_periods(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT DISTINCT period FROM payout_schedules ORDER BY period DESC")]


def current_period(conn) -> str | None:
    row = conn.execute("SELECT period FROM payout_schedules WHERE status = 'open' "
                       "ORDER BY period DESC LIMIT 1").fetchone()
    if row:
        return row[0]
    periods = list_periods(conn)
    return periods[0] if periods else None


def list_schedules(conn, *, period=None, barangay=None, status=None) -> list[dict]:
    where, params = [], []
    for column, value in (("s.period", period), ("s.barangay_code", barangay), ("s.status", status)):
        if value:
            where.append(f"{column} = ?")
            params.append(value)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    rows = conn.execute(f"{SELECT_SQL}{clause} ORDER BY s.payout_date, b.name", params).fetchall()
    return [dict(r) for r in rows]


def get_schedule(conn, schedule_id: int) -> dict:
    row = conn.execute(f"{SELECT_SQL} WHERE s.id = ?", (schedule_id,)).fetchone()
    if row is None:
        raise NotFoundError("Payout schedule not found")
    return dict(row)


def _clean_input(conn, data: dict, current: dict | None = None) -> dict:
    merged = dict(current or {})
    merged.update({k: v for k, v in data.items() if v is not None})
    period = str(merged.get("period", "")).strip()
    parse_period(period)
    code = str(merged.get("barangay_code", "")).strip()
    if not conn.execute("SELECT 1 FROM barangays WHERE code = ?", (code,)).fetchone():
        raise ValidationError("Choose a barangay from the list", field="barangay_code")
    try:
        payout = parse_date(str(merged.get("payout_date", "")))
    except ValidationError as exc:
        raise ValidationError(exc.message, field="payout_date") from exc
    start, end = period_bounds(period)
    if not start <= payout <= end + timedelta(days=31):
        raise ValidationError(f"Payout date must fall in {period} (or within a month after)",
                              field="payout_date")
    venue = " ".join(str(merged.get("venue", "")).split())
    if not 3 <= len(venue) <= 120:
        raise ValidationError("Venue must be 3 to 120 characters", field="venue")
    try:
        amount = int(merged.get("amount", 0))
    except (TypeError, ValueError) as exc:
        raise ValidationError("Amount must be a whole number", field="amount") from exc
    if not 1 <= amount <= 100000:
        raise ValidationError("Amount must be between 1 and 100,000", field="amount")
    status = str(merged.get("status", "scheduled")).strip()
    if status not in STATUSES:
        raise ValidationError("Status must be scheduled, open or closed", field="status")
    return {"period": period, "barangay_code": code, "payout_date": payout, "venue": venue,
            "amount": amount, "status": status}


def create_schedule(conn, data: dict, holidays: dict) -> dict:
    clean = _clean_input(conn, data)
    if conn.execute("SELECT 1 FROM payout_schedules WHERE barangay_code = ? AND period = ?",
                    (clean["barangay_code"], clean["period"])).fetchone():
        raise DuplicateRecordError("This barangay already has a schedule for that period")
    original = clean["payout_date"]
    actual = next_working_day(original, holidays)
    cur = conn.execute(
        "INSERT INTO payout_schedules (barangay_code, period, payout_date, original_date, moved_reason, "
        "venue, amount, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (clean["barangay_code"], clean["period"], actual.isoformat(), original.isoformat(),
         shift_reason(original, holidays), clean["venue"], clean["amount"], clean["status"],
         datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return get_schedule(conn, cur.lastrowid)


def update_schedule(conn, schedule_id: int, data: dict, holidays: dict) -> dict:
    current = get_schedule(conn, schedule_id)
    if current["claimed_count"] and any(k in data and str(data[k]) != str(current[k])
                                        for k in ("period", "barangay_code", "amount")):
        raise RecordInUseError("Claims were already released on this schedule; "
                               "period, barangay and amount can no longer change")
    clean = _clean_input(conn, data, current)
    if clean["barangay_code"] != current["barangay_code"] or clean["period"] != current["period"]:
        if conn.execute("SELECT 1 FROM payout_schedules WHERE barangay_code = ? AND period = ? AND id != ?",
                        (clean["barangay_code"], clean["period"], schedule_id)).fetchone():
            raise DuplicateRecordError("This barangay already has a schedule for that period")
    original = clean["payout_date"]
    if "payout_date" not in data:
        original = date.fromisoformat(current["original_date"])
    actual = next_working_day(original, holidays)
    conn.execute(
        "UPDATE payout_schedules SET barangay_code = ?, period = ?, payout_date = ?, original_date = ?, "
        "moved_reason = ?, venue = ?, amount = ?, status = ? WHERE id = ?",
        (clean["barangay_code"], clean["period"], actual.isoformat(), original.isoformat(),
         shift_reason(original, holidays), clean["venue"], clean["amount"], clean["status"], schedule_id))
    conn.commit()
    return get_schedule(conn, schedule_id)


def delete_schedule(conn, schedule_id: int) -> None:
    current = get_schedule(conn, schedule_id)
    if current["claimed_count"]:
        raise RecordInUseError(f"{current['claimed_count']} claims were released on this schedule; "
                               "close it instead of deleting")
    conn.execute("DELETE FROM payout_schedules WHERE id = ?", (schedule_id,))
    conn.commit()


def generate_schedules(conn, *, period: str, start_date, venue: str, amount: int, holidays: dict,
                       per_day: int = 2, status: str = "scheduled") -> list[dict]:
    """Create one schedule per barangay that has none yet for the period,
    `per_day` barangays per working day starting at `start_date`."""
    parse_period(period)
    start = parse_date(str(start_date))
    first, last = period_bounds(period)
    if not first <= start <= last:
        raise ValidationError(f"Start date must fall inside {period}", field="start_date")
    per_day = int(per_day)
    if not 1 <= per_day <= 10:
        raise ValidationError("Barangays per day must be 1 to 10", field="per_day")
    if status not in STATUSES:
        raise ValidationError("Unknown status", field="status")
    venue_template = (venue or "").strip() or "Barangay Hall, {barangay}"

    taken = {r[0] for r in conn.execute("SELECT barangay_code FROM payout_schedules WHERE period = ?",
                                        (period,))}
    pending = [r for r in conn.execute("SELECT code, name FROM barangays ORDER BY name")
               if r["code"] not in taken]
    if not pending:
        raise DuplicateRecordError(f"Every barangay already has a schedule for {period}")

    created_at = datetime.now().isoformat(timespec="seconds")
    cursor = next_working_day(start, holidays)
    original = start
    rows = []
    for index, brgy in enumerate(pending):
        if index > 0 and index % per_day == 0:     # move to the next day after `per_day` barangays
            original = cursor + timedelta(days=1)
            cursor = next_working_day(original, holidays)
        rows.append((brgy["code"], period, cursor.isoformat(), original.isoformat(),
                     shift_reason(original, holidays) if cursor != original else "",
                     venue_template.replace("{barangay}", brgy["name"]), int(amount), status, created_at))
    conn.executemany(
        "INSERT INTO payout_schedules (barangay_code, period, payout_date, original_date, moved_reason, "
        "venue, amount, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    return list_schedules(conn, period=period)
