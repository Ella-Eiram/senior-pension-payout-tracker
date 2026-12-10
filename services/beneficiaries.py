"""Beneficiary records: list, read, create, update, delete. Single-record
forms reuse the pipeline's validate_row() and clean_record(), so a record
typed in a form passes the same checks as a row from a CSV import."""
from datetime import date, datetime

from core.dates import compute_age
from core.exceptions import (DuplicateRecordError, NotFoundError, RecordInUseError,
                             ValidationError)
from pipeline.clean import clean_record, identity_key
from pipeline.process import to_beneficiary
from pipeline.validate import barangay_lookup, validate_row
from services.eligibility import build_checker

EDITABLE = ("osca_id", "last_name", "first_name", "middle_name", "sex", "birthdate",
            "barangay_code", "address", "contact_no", "monthly_income", "has_other_pension",
            "payout_method", "payout_provider", "payout_account")
METHOD_LABELS = {"cash": "Cash at payout venue", "ewallet": "E-wallet", "bank": "Bank transfer"}


def payout_label(data: dict) -> str:
    """'GCash 0917•••4567', 'LANDBANK ••••6789' or 'Cash at payout venue'."""
    method = data.get("payout_method") or "cash"
    account = data.get("payout_account") or ""
    if method == "cash" or not account:
        return METHOD_LABELS["cash"]
    if method == "ewallet":
        return f"{data.get('payout_provider')} {account[:4]}•••{account[-4:]}"
    return f"{data.get('payout_provider')} ••••{account[-4:]}"
LIST_SQL = ("SELECT bf.*, b.name AS barangay_name FROM beneficiaries bf "
            "JOIN barangays b ON b.code = bf.barangay_code")


def barangay_map(conn) -> dict[str, str]:
    return {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM barangays ORDER BY name")}


def _with_age(row) -> dict:
    data = dict(row)
    data["age"] = to_age(data["birthdate"])
    data["has_other_pension"] = bool(data["has_other_pension"])
    data["payout_label"] = payout_label(data)
    data["full_name"] = f"{data['last_name']}, {data['first_name']}" + (
        f" {data['middle_name'][0]}." if data.get("middle_name") else "")
    return data


def to_age(birthdate_iso: str) -> int:
    return compute_age(date.fromisoformat(birthdate_iso))


def list_beneficiaries(conn, *, q: str = "", barangay: str | None = None, status: str | None = None,
                       page: int = 1, per_page: int = 25) -> tuple[list[dict], int]:
    where, params = [], []
    if q:
        where.append("(bf.last_name LIKE ? OR bf.first_name LIKE ? OR bf.osca_id LIKE ?)")
        like = f"%{q.strip()}%"
        params += [like, like, like]
    if barangay:
        where.append("bf.barangay_code = ?")
        params.append(barangay)
    if status:
        where.append("bf.status = ?")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) FROM beneficiaries bf{clause}", params).fetchone()[0]
    per_page = max(1, min(int(per_page), 200))
    page = max(1, int(page))
    rows = conn.execute(f"{LIST_SQL}{clause} ORDER BY bf.last_name, bf.first_name LIMIT ? OFFSET ?",
                        params + [per_page, (page - 1) * per_page]).fetchall()
    return [_with_age(r) for r in rows], total


def get_beneficiary(conn, beneficiary_id: int) -> dict:
    row = conn.execute(f"{LIST_SQL} WHERE bf.id = ?", (beneficiary_id,)).fetchone()
    if row is None:
        raise NotFoundError("Beneficiary not found")
    return _with_age(row)


def find_by_osca(conn, osca_id: str) -> dict | None:
    row = conn.execute(f"{LIST_SQL} WHERE bf.osca_id = ?", ((osca_id or "").strip().upper(),)).fetchone()
    return _with_age(row) if row else None


def validate_input(conn, data: dict) -> dict:
    """Check and clean one record from a form or JSON body."""
    barangays = barangay_map(conn)
    lookup = barangay_lookup(barangays)
    row = {k: data.get(k, "") for k in EDITABLE}
    row["barangay"] = data.get("barangay_code") or data.get("barangay") or ""
    for key in ("has_other_pension", "monthly_income", "payout_method", "payout_provider", "payout_account"):
        if isinstance(row[key], bool):
            row[key] = "yes" if row[key] else "no"
        elif row[key] is None:
            row[key] = ""
    validate_row(row, lookup)
    return clean_record(row, lookup)


def _check_unique(conn, record: dict, exclude_id: int | None = None) -> None:
    same_osca = conn.execute("SELECT id FROM beneficiaries WHERE osca_id = ? AND id != ?",
                             (record["osca_id"], exclude_id or 0)).fetchone()
    if same_osca:
        raise DuplicateRecordError(f"OSCA ID {record['osca_id']} is already registered", field="osca_id")
    key = identity_key(record)
    for row in conn.execute("SELECT id, osca_id, last_name, first_name, birthdate FROM beneficiaries "
                            "WHERE birthdate = ? AND id != ?", (record["birthdate"], exclude_id or 0)):
        if identity_key(dict(row)) == key:
            raise DuplicateRecordError(f"This person is already registered as {row['osca_id']}")


def _evaluate(conn, config, record: dict, keep_inactive_reason: str | None = None):
    person = to_beneficiary(record)
    if keep_inactive_reason is not None:
        person.mark("inactive", keep_inactive_reason)
    checker = build_checker(config, set(barangay_map(conn)))
    checker.apply(person)
    return person


def create_beneficiary(conn, config, data: dict) -> dict:
    record = validate_input(conn, data)
    _check_unique(conn, record)
    person = _evaluate(conn, config, record)
    now = datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO beneficiaries (osca_id, last_name, first_name, middle_name, sex, birthdate, "
        "barangay_code, address, contact_no, monthly_income, has_other_pension, status, status_reason, "
        "payout_method, payout_provider, payout_account, registered_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (record["osca_id"], record["last_name"], record["first_name"], record["middle_name"],
         record["sex"], record["birthdate"], record["barangay_code"], record["address"],
         record["contact_no"], record["monthly_income"], int(record["has_other_pension"]),
         person.status, person.status_reason, record["payout_method"], record["payout_provider"],
         record["payout_account"], now, now))
    conn.commit()
    return get_beneficiary(conn, cur.lastrowid)


def update_beneficiary(conn, config, beneficiary_id: int, data: dict) -> dict:
    current = get_beneficiary(conn, beneficiary_id)
    merged = {k: current[k] for k in EDITABLE}
    merged.update({k: v for k, v in data.items() if k in EDITABLE})
    record = validate_input(conn, merged)
    _check_unique(conn, record, exclude_id=beneficiary_id)

    wanted = data.get("status")
    if wanted not in (None, "", "active", "inactive"):
        raise ValidationError("Status can only be set to active or inactive", field="status")
    inactive_reason = None
    if wanted == "inactive" or (current["status"] == "inactive" and wanted != "active"):
        inactive_reason = (data.get("status_reason") or current["status_reason"]
                           or "Set inactive by MSWDO staff").strip()
    person = _evaluate(conn, config, record, inactive_reason)

    conn.execute(
        "UPDATE beneficiaries SET osca_id = ?, last_name = ?, first_name = ?, middle_name = ?, sex = ?, "
        "birthdate = ?, barangay_code = ?, address = ?, contact_no = ?, monthly_income = ?, "
        "has_other_pension = ?, status = ?, status_reason = ?, payout_method = ?, payout_provider = ?, "
        "payout_account = ?, updated_at = ? WHERE id = ?",
        (record["osca_id"], record["last_name"], record["first_name"], record["middle_name"],
         record["sex"], record["birthdate"], record["barangay_code"], record["address"],
         record["contact_no"], record["monthly_income"], int(record["has_other_pension"]),
         person.status, person.status_reason, record["payout_method"], record["payout_provider"],
         record["payout_account"], datetime.now().isoformat(timespec="seconds"), beneficiary_id))
    conn.commit()
    return get_beneficiary(conn, beneficiary_id)


def delete_beneficiary(conn, beneficiary_id: int) -> None:
    get_beneficiary(conn, beneficiary_id)
    claims = conn.execute("SELECT COUNT(*) FROM claims WHERE beneficiary_id = ?",
                          (beneficiary_id,)).fetchone()[0]
    if claims:
        raise RecordInUseError(f"This beneficiary has {claims} payout claim(s) on record. "
                               "Set the status to inactive instead of deleting.")
    conn.execute("DELETE FROM users WHERE beneficiary_id = ? AND role = 'beneficiary'", (beneficiary_id,))
    conn.execute("DELETE FROM beneficiaries WHERE id = ?", (beneficiary_id,))
    conn.commit()
