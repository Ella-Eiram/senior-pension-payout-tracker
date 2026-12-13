"""Payout summary report per quarter: released amounts, claim rate per
barangay, and simple statistics across barangays."""
import csv
import io
from datetime import date
from pathlib import Path

from services.claims import find_duplicate_claims

REPORT_COLUMNS = ("barangay", "payout_date", "status", "eligible", "claimed", "unclaimed",
                  "released", "claim_rate")


def mean_and_std(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return mean, variance ** 0.5


def payout_summary(conn, period: str, today: date | None = None) -> dict:
    """Totals per barangay. Statistics use only barangays whose payout day
    has come ("due"), so upcoming payout days do not drag the average down."""
    today_iso = (today or date.today()).isoformat()
    schedules = conn.execute(
        "SELECT s.id, s.barangay_code, s.payout_date, s.status, s.amount, b.name AS barangay "
        "FROM payout_schedules s JOIN barangays b ON b.code = s.barangay_code "
        "WHERE s.period = ? ORDER BY b.name", (period,)).fetchall()
    rows = []
    for s in schedules:
        claimed, released = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM claims WHERE schedule_id = ?",
            (s["id"],)).fetchone()
        unclaimed = conn.execute(
            "SELECT COUNT(*) FROM beneficiaries bf WHERE bf.barangay_code = ? AND bf.status = 'eligible' "
            "AND NOT EXISTS (SELECT 1 FROM claims c WHERE c.beneficiary_id = bf.id AND c.period = ?)",
            (s["barangay_code"], period)).fetchone()[0]
        expected = claimed + unclaimed
        rate = round(claimed / expected * 100, 1) if expected else 0.0
        rows.append({
            "schedule_id": s["id"], "barangay": s["barangay"], "barangay_code": s["barangay_code"],
            "payout_date": s["payout_date"], "status": s["status"], "eligible": expected,
            "claimed": claimed, "unclaimed": unclaimed, "released": released, "claim_rate": rate,
            "unreleased_amount": unclaimed * s["amount"],
            "due": s["payout_date"] <= today_iso,
        })

    due_rows = [r for r in rows if r["due"] and r["eligible"]]
    rates = [r["claim_rate"] for r in due_rows]
    mean, std = mean_and_std(rates)
    totals = {
        "barangays": len(rows),
        "eligible": sum(r["eligible"] for r in rows),
        "claimed": sum(r["claimed"] for r in rows),
        "unclaimed": sum(r["unclaimed"] for r in rows),
        "released": sum(r["released"] for r in rows),
        "unreleased_amount": sum(r["unreleased_amount"] for r in rows),
    }
    totals["claim_rate"] = round(totals["claimed"] / totals["eligible"] * 100, 1) if totals["eligible"] else 0.0
    claims = [dict(r) for r in conn.execute(
        "SELECT beneficiary_id, period FROM claims WHERE period = ?", (period,))]
    lowest = min(due_rows, key=lambda r: r["claim_rate"], default=None)
    return {
        "period": period, "rows": rows, "totals": totals,
        "stats": {"mean_rate": round(mean, 1), "std_rate": round(std, 1),
                  "lowest": lowest["barangay"] if lowest else None,
                  "lowest_rate": lowest["claim_rate"] if lowest else None,
                  "due_barangays": len(due_rows), "upcoming_barangays": sum(1 for r in rows if not r["due"])},
        "duplicate_claims": len(find_duplicate_claims(claims)),
    }


def summary_to_csv(summary: dict) -> str:
    buffer = io.StringIO()
    buffer.write("\ufeff")          # lets Excel read the file as UTF-8
    writer = csv.writer(buffer)
    writer.writerow([f"Payout summary {summary['period']}"])
    writer.writerow(REPORT_COLUMNS)
    for r in summary["rows"]:
        writer.writerow([r[c] for c in REPORT_COLUMNS])
    t = summary["totals"]
    writer.writerow(["TOTAL", "", "", t["eligible"], t["claimed"], t["unclaimed"], t["released"],
                     t["claim_rate"]])
    return buffer.getvalue()


def write_summary_file(summary: dict, output_dir: str) -> Path:
    path = Path(output_dir) / f"payout_summary_{summary['period']}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(summary_to_csv(summary))
    return path
