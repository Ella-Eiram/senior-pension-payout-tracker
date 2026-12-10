"""Stage 2 - Validate: reject rows with missing fields, wrong types or values
out of range. Each rejected row is logged with the reason."""
import re
from datetime import date

from core.dates import compute_age, parse_date
from core.exceptions import ValidationError
from pipeline.base import PipelineStage

REQUIRED_FIELDS = ("osca_id", "last_name", "first_name", "sex", "birthdate", "barangay")
OSCA_PATTERN = re.compile(r"^[A-Z]{2,5}-\d{3,6}$")
NAME_PATTERN = re.compile(r"^[A-Za-zÑñÁÉÍÓÚáéíóú .'\-]+$")
SEX_VALUES = {"m": "M", "male": "M", "f": "F", "female": "F"}
YES_VALUES = {"yes", "y", "true", "1"}
PAYOUT_METHODS = {"cash": "cash", "ewallet": "ewallet", "e-wallet": "ewallet", "bank": "bank", "": "cash"}
EWALLETS = ("GCash", "Maya")
BANKS = ("LANDBANK", "DBP", "BDO", "BPI", "Metrobank", "PNB")
NO_VALUES = {"no", "n", "false", "0", ""}
MAX_AGE = 120


def barangay_lookup(barangays: dict[str, str]) -> dict[str, str]:
    """Map both codes and lower-case names to the PSGC code."""
    lookup = {code: code for code in barangays}
    for code, name in barangays.items():
        lookup[name.strip().lower()] = code
    return lookup


def parse_money(text) -> float:
    value = str(text if text is not None else "").replace("PHP", "").replace("₱", "")
    value = value.replace(",", "").strip()
    if value == "":
        return 0.0
    try:
        amount = float(value)
    except ValueError as exc:
        raise ValidationError(f"Monthly income '{text}' is not a number",
                              field="monthly_income") from exc
    if amount < 0:
        raise ValidationError("Monthly income cannot be negative", field="monthly_income")
    return amount


def parse_yes_no(text) -> bool:
    value = str(text if text is not None else "").strip().lower()
    if value in YES_VALUES:
        return True
    if value in NO_VALUES:
        return False
    raise ValidationError(f"Use yes or no, not '{text}'", field="has_other_pension")


def validate_row(row: dict, lookup: dict[str, str], today: date | None = None) -> None:
    """Raise ValidationError with the first problem found in the row."""
    today = today or date.today()
    missing = None
    for name in REQUIRED_FIELDS:
        if not str(row.get(name, "") or "").strip():
            missing = name
            break                      # report the first missing field only
    if missing:
        raise ValidationError(f"{missing.replace('_', ' ').capitalize()} is required", field=missing)

    osca = str(row["osca_id"]).strip().upper()
    if not OSCA_PATTERN.match(osca):
        raise ValidationError(f"OSCA ID '{osca}' must look like LNG-00123", field="osca_id")

    for name in ("last_name", "first_name", "middle_name"):
        value = str(row.get(name, "") or "").strip()
        if value and not NAME_PATTERN.match(value):
            raise ValidationError(f"{name.replace('_', ' ').capitalize()} has invalid characters",
                                  field=name)
        if len(value) > 60:
            raise ValidationError(f"{name.replace('_', ' ').capitalize()} is too long", field=name)

    if str(row["sex"]).strip().lower() not in SEX_VALUES:
        raise ValidationError("Sex must be M or F", field="sex")

    try:
        born = parse_date(str(row["birthdate"]))
    except ValidationError as exc:
        raise ValidationError(exc.message, field="birthdate") from exc
    if born > today:
        raise ValidationError("Birthdate is in the future", field="birthdate")
    if compute_age(born, today) > MAX_AGE:
        raise ValidationError(f"Age is over {MAX_AGE}; check the birthdate", field="birthdate")

    if str(row["barangay"]).strip().lower() not in lookup:
        raise ValidationError(f"Barangay '{str(row['barangay']).strip()}' is not in this "
                              "municipality's PSGC list", field="barangay")

    contact = re.sub(r"\D", "", str(row.get("contact_no", "") or ""))
    if contact and len(contact) not in (10, 11, 12):
        raise ValidationError("Contact number must be a PH mobile number", field="contact_no")

    parse_money(row.get("monthly_income", ""))
    parse_yes_no(row.get("has_other_pension", ""))
    parse_payout(row)


def parse_payout(row: dict) -> tuple[str, str, str]:
    """(method, provider, account). Columns are optional: blank = cash."""
    method = PAYOUT_METHODS.get(str(row.get("payout_method", "") or "").strip().lower())
    if method is None:
        raise ValidationError("Payout method must be cash, ewallet or bank", field="payout_method")
    if method == "cash":
        return "cash", "", ""
    provider_text = str(row.get("payout_provider", "") or "").strip().lower()
    choices = EWALLETS if method == "ewallet" else BANKS
    provider = next((c for c in choices if c.lower() == provider_text), None)
    if provider is None:
        raise ValidationError(f"Choose one of: {', '.join(choices)}", field="payout_provider")
    digits = re.sub(r"\D", "", str(row.get("payout_account", "") or ""))
    if method == "ewallet":
        if digits.startswith("63") and len(digits) == 12:
            digits = "0" + digits[2:]
        if not (len(digits) == 11 and digits.startswith("09")):
            raise ValidationError("E-wallet number must be an 11-digit mobile number (09XXXXXXXXX)",
                                  field="payout_account")
    elif not 10 <= len(digits) <= 16:
        raise ValidationError("Bank account number must be 10 to 16 digits", field="payout_account")
    return method, provider, digits


class ValidateStage(PipelineStage):
    name = "Validate"
    order = 2

    def run(self, ctx, records):
        lookup = barangay_lookup(ctx.barangays)
        valid = []
        for row in records:
            try:
                validate_row(row, lookup, ctx.today)
            except ValidationError as exc:
                ctx.reject(self.name, row, exc.message)
                continue
            valid.append(row)
        return valid

    def summary(self, ctx, records_out):
        rejected = sum(1 for r in ctx.rejects if r.stage == self.name)
        return f"{len(records_out)} valid, {rejected} rejected"
