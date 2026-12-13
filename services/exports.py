"""Excel (.xlsx) downloads. Unlike a CSV, an Excel file can carry column
widths, so dates show in full ("2026-12-11 08:15") without anyone having to
widen a column first. Dates are stored as real Excel dates, money as numbers
with a peso format, so sorting and totals work in Excel too."""
import io
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="0F5C4D")
HEADER_FONT = Font(bold=True, color="FFFFFF")
FORMATS = {
    "date": "yyyy-mm-dd",
    "datetime": "yyyy-mm-dd hh:mm",
    "peso": '"₱"#,##0',
    "number": "#,##0",
    "percent": '0.0"%"',
    "text": "@",
}
DISPLAY_WIDTH = {"date": 12, "datetime": 18, "peso": 10, "number": 6, "percent": 6}


def _cell_value(value, kind: str):
    """Turn ISO text into real Excel dates; leave everything else as is."""
    if value in (None, ""):
        return None
    if kind == "date" and isinstance(value, str):
        return date.fromisoformat(value[:10])
    if kind == "datetime" and isinstance(value, str):
        return datetime.fromisoformat(value[:19])
    return value


def build_xlsx(title: str, columns: list[tuple[str, str, str]], rows: list[dict],
               totals: dict | None = None) -> bytes:
    """columns = [(key, header, kind)], kind in FORMATS. Returns the file bytes."""
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append([header for _key, header, _kind in columns])
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center")
    for row in rows:
        ws.append([_cell_value(row.get(key), kind) for key, _header, kind in columns])
    if totals:
        ws.append([totals.get(key, "") for key, _header, _kind in columns])
        for cell in ws[ws.max_row]:
            cell.font = Font(bold=True)

    for index, (key, header, kind) in enumerate(columns, start=1):
        letter = get_column_letter(index)
        for cell in ws[letter][1:]:
            cell.number_format = FORMATS.get(kind, "General")
        # widest value in the column decides its width (dates have a fixed display width)
        longest = len(header)
        for row in rows:
            value = row.get(key)
            shown = DISPLAY_WIDTH.get(kind, 0) if value not in (None, "") else 0
            longest = max(longest, shown or len(str(value if value is not None else "")))
        ws.column_dimensions[letter].width = min(max(longest + 3, 10), 60)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


REPORT_COLUMNS = [("barangay", "Barangay", "text"), ("payout_date", "Payout date", "date"),
                  ("status", "Status", "text"), ("eligible", "Seniors", "number"),
                  ("claimed", "Paid", "number"), ("unclaimed", "Not yet paid", "number"),
                  ("released", "Amount released", "peso"), ("unreleased_amount", "Amount not yet released", "peso"),
                  ("claim_rate", "Paid (%)", "percent")]
CLAIM_COLUMNS = [("claimed_at", "Paid on", "datetime"), ("period", "Period", "text"),
                 ("osca_id", "OSCA ID", "text"), ("beneficiary_name", "Name", "text"),
                 ("barangay_name", "Barangay", "text"), ("amount", "Amount", "peso"),
                 ("method_label", "Paid by", "text"), ("reference_no", "Reference no.", "text"),
                 ("representative_name", "Representative", "text"), ("released_by_name", "Released by", "text")]
BENEFICIARY_COLUMNS = [("osca_id", "OSCA ID", "text"), ("last_name", "Last name", "text"),
                       ("first_name", "First name", "text"), ("middle_name", "Middle name", "text"),
                       ("sex", "Sex", "text"), ("birthdate", "Birthdate", "date"), ("age", "Age", "number"),
                       ("barangay_name", "Barangay", "text"), ("contact_no", "Mobile", "text"),
                       ("payout_label", "Payout method", "text"), ("status", "Status", "text"),
                       ("status_reason", "Reason", "text")]
MASTERLIST_COLUMNS = [("osca_id", "OSCA ID", "text"), ("last_name", "Last name", "text"),
                      ("first_name", "First name", "text"), ("middle_name", "Middle name", "text"),
                      ("sex", "Sex", "text"), ("birthdate", "Birthdate", "date"), ("age", "Age", "number"),
                      ("barangay_code", "Barangay code", "text"), ("contact_no", "Mobile", "text"),
                      ("monthly_income", "Monthly income", "peso"), ("payout_method", "Payout method", "text"),
                      ("status", "Status", "text"), ("status_reason", "Reason", "text")]
REJECT_COLUMNS = [("row_number", "CSV row", "number"), ("osca_id", "OSCA ID", "text"),
                  ("stage", "Stage", "text"), ("reason", "Reason", "text")]


STATUS_LABELS = {"eligible": "Eligible", "ineligible": "Not eligible", "pending": "Pending",
                 "scheduled": "Upcoming", "open": "Releasing now", "closed": "Closed"}


def with_status_labels(rows: list[dict]) -> list[dict]:
    return [dict(r, status=STATUS_LABELS.get(r.get("status"), r.get("status"))) for r in rows]


def method_label(claim: dict) -> str:
    if claim.get("method", "cash") == "cash":
        return "Cash" if claim.get("claimant_type") != "representative" else "Cash (representative)"
    return claim.get("payout_provider") or ("E-wallet" if claim.get("method") == "ewallet" else "Bank")
