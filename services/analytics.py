"""Payout totals per year and per month, counted from the claims table
(the date a pension was actually released, not the scheduled date)."""
from core.exceptions import ValidationError

MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")
METHODS = ("cash", "ewallet", "bank")


def _scope(barangay: str | None) -> tuple[str, list]:
    if barangay:
        return " AND s.barangay_code = ?", [barangay]
    return "", []


def parse_year_month(args, years: list[int]) -> tuple[int, int | None]:
    """Read ?year=&month= from a request; default to the latest year with payouts."""
    from datetime import date
    try:
        year = int(args.get("year") or (years[0] if years else date.today().year))
        month = int(args["month"]) if args.get("month") else None
    except ValueError as exc:
        raise ValidationError("Year and month must be numbers", field="year") from exc
    return year, month


def available_years(conn, barangay: str | None = None) -> list[int]:
    where, params = _scope(barangay)
    rows = conn.execute("SELECT DISTINCT substr(c.claimed_at, 1, 4) AS y FROM claims c "
                        "JOIN payout_schedules s ON s.id = c.schedule_id WHERE 1 = 1" + where +
                        " ORDER BY y DESC", params).fetchall()
    return [int(r["y"]) for r in rows]


def _empty() -> dict:
    return {"payouts": 0, "amount": 0, "seniors": 0, "representative": 0,
            **{f"{m}_amount": 0 for m in METHODS}}


def yearly(conn, barangay: str | None = None) -> list[dict]:
    """One row per year: number of payouts, pesos released, different seniors paid."""
    where, params = _scope(barangay)
    rows = conn.execute(
        "SELECT CAST(substr(c.claimed_at, 1, 4) AS INTEGER) AS year, COUNT(*) AS payouts, "
        "SUM(c.amount) AS amount, COUNT(DISTINCT c.beneficiary_id) AS seniors "
        "FROM claims c JOIN payout_schedules s ON s.id = c.schedule_id WHERE 1 = 1" + where +
        " GROUP BY year ORDER BY year", params).fetchall()
    result, previous = [], None
    for r in rows:
        item = dict(r)
        item["change"] = (round((item["amount"] - previous) / previous * 100, 1)
                          if previous else None)
        previous = item["amount"]
        result.append(item)
    return result


def year_report(conn, year: int, month: int | None = None, barangay: str | None = None) -> dict:
    """Totals for one year: per month, per barangay and by payout method.
    When month is given, the barangay table and totals cover that month only."""
    if not 2000 <= year <= 2100:
        raise ValidationError("Choose a valid year", field="year")
    if month is not None and not 1 <= month <= 12:
        raise ValidationError("Choose a month from 1 to 12", field="month")
    where, params = _scope(barangay)
    base = ("FROM claims c JOIN payout_schedules s ON s.id = c.schedule_id "
            "JOIN barangays b ON b.code = s.barangay_code "
            "WHERE substr(c.claimed_at, 1, 4) = ?" + where)
    args = [str(year), *params]

    months = [{"month": i, "name": MONTHS[i - 1], **_empty()} for i in range(1, 13)]
    for r in conn.execute(
            "SELECT CAST(substr(c.claimed_at, 6, 2) AS INTEGER) AS m, c.method, COUNT(*) AS n, "
            "SUM(c.amount) AS amount, SUM(c.claimant_type = 'representative') AS reps " + base +
            " GROUP BY m, c.method", args):
        row = months[r["m"] - 1]
        row["payouts"] += r["n"]
        row["amount"] += r["amount"]
        row["representative"] += r["reps"]
        row[f"{r['method']}_amount"] += r["amount"]
    for r in conn.execute("SELECT CAST(substr(c.claimed_at, 6, 2) AS INTEGER) AS m, "
                          "COUNT(DISTINCT c.beneficiary_id) AS seniors " + base + " GROUP BY m", args):
        months[r["m"] - 1]["seniors"] = r["seniors"]

    month_filter, month_args = "", []
    if month:
        month_filter, month_args = " AND CAST(substr(c.claimed_at, 6, 2) AS INTEGER) = ?", [month]
    barangays = [dict(r) for r in conn.execute(
        "SELECT b.name AS barangay, COUNT(*) AS payouts, SUM(c.amount) AS amount, "
        "COUNT(DISTINCT c.beneficiary_id) AS seniors " + base + month_filter +
        " GROUP BY b.code ORDER BY amount DESC, b.name", args + month_args)]

    chosen = [months[month - 1]] if month else months
    totals = _empty()
    for row in chosen:
        for key in totals:
            if key != "seniors":
                totals[key] += row[key]
    totals["seniors"] = conn.execute("SELECT COUNT(DISTINCT c.beneficiary_id) AS n " + base + month_filter,
                                     args + month_args).fetchone()["n"]
    busiest = max(months, key=lambda r: r["amount"])
    return {"year": year, "month": month, "month_name": MONTHS[month - 1] if month else None,
            "months": months, "barangays": barangays, "totals": totals,
            "busiest_month": busiest["name"] if busiest["amount"] else None}
