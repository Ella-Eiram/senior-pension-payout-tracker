"""Stage 3 - Clean: fix formats (names, dates, phone numbers) and remove
duplicates. Sets give fast membership checks for duplicate detection."""
import re

from core.dates import parse_date
from pipeline.base import PipelineStage
from pipeline.validate import SEX_VALUES, barangay_lookup, parse_money, parse_payout, parse_yes_no

def clean_name(text: str) -> str:
    """'  DELA  cruz-reyes ' -> 'Dela Cruz-Reyes'."""
    value = (text or "").strip()
    while "  " in value:                     # collapse repeated spaces
        value = value.replace("  ", " ")
    words = []
    for word in value.split(" "):
        if not word:
            continue
        words.append("-".join(part.capitalize() for part in word.lower().split("-")))
    return " ".join(words)


def normalize_contact(text: str) -> str:
    digits = re.sub(r"\D", "", text or "")
    if not digits:
        return ""
    if digits.startswith("63") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    return digits


def clean_record(row: dict, lookup: dict[str, str]) -> dict:
    """Return a new dict with every field in its stored format."""
    method, provider, account = parse_payout(row)
    return {
        "_row": row.get("_row", 0),
        "payout_method": method,
        "payout_provider": provider,
        "payout_account": account,
        "osca_id": str(row["osca_id"]).strip().upper(),
        "last_name": clean_name(row["last_name"]),
        "first_name": clean_name(row["first_name"]),
        "middle_name": clean_name(row.get("middle_name", "") or ""),
        "sex": SEX_VALUES[str(row["sex"]).strip().lower()],
        "birthdate": parse_date(str(row["birthdate"])).isoformat(),
        "barangay_code": lookup[str(row["barangay"]).strip().lower()],
        "address": " ".join(str(row.get("address", "") or "").split()),
        "contact_no": normalize_contact(str(row.get("contact_no", "") or "")),
        "monthly_income": parse_money(row.get("monthly_income", "")),
        "has_other_pension": parse_yes_no(row.get("has_other_pension", "")),
    }


def identity_key(record: dict) -> tuple:
    """Same last name, first name and birthdate = same person (tuple key)."""
    return (record["last_name"].lower(), record["first_name"].lower(), record["birthdate"])


class CleanStage(PipelineStage):
    name = "Clean"
    order = 3

    def run(self, ctx, records):
        lookup = barangay_lookup(ctx.barangays)
        existing = {row["osca_id"]: identity_key(dict(row)) for row in ctx.conn.execute(
            "SELECT osca_id, last_name, first_name, birthdate FROM beneficiaries")}
        existing_people = {key: osca for osca, key in existing.items()}

        seen_osca: set[str] = set()
        seen_people: set[tuple] = set()
        cleaned = []
        for row in records:
            record = clean_record(row, lookup)
            key = identity_key(record)
            if record["osca_id"] in seen_osca:
                ctx.reject(self.name, row, f"Duplicate OSCA ID {record['osca_id']} in this file")
                continue
            if key in seen_people:
                ctx.reject(self.name, row, "Same person (name + birthdate) listed twice in this file")
                continue
            other_osca = existing_people.get(key)
            if other_osca and other_osca != record["osca_id"]:
                ctx.reject(self.name, row, f"Already registered under OSCA ID {other_osca}")
                continue
            seen_osca.add(record["osca_id"])
            seen_people.add(key)
            record["_action"] = "update" if record["osca_id"] in existing else "insert"
            cleaned.append(record)
        return cleaned

    def summary(self, ctx, records_out):
        updates = sum(1 for r in records_out if r["_action"] == "update")
        dropped = sum(1 for r in ctx.rejects if r.stage == self.name)
        return f"{len(records_out) - updates} new, {updates} updates, {dropped} duplicates removed"
