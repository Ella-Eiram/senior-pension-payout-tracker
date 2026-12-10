"""Recording pension claims with duplicate-claim blocking.

A claim is refused when: the schedule is not open, the beneficiary is not
eligible, the beneficiary belongs to another barangay, or the beneficiary
already claimed for that period. The UNIQUE(beneficiary_id, period) rule in
the database is the last line of defense if two clerks click at once."""
import sqlite3
from datetime import datetime

from core.exceptions import (ClaimNotAllowedError, DuplicateClaimError,
                             IneligibleBeneficiaryError, NotFoundError,
                             PermissionDeniedError, ValidationError, WrongBarangayError)
from services.beneficiaries import find_by_osca, get_beneficiary, payout_label
from services.schedules import get_schedule

CLAIMANT_TYPES = ("self", "representative")
CLAIM_SELECT = (
    "SELECT c.*, bf.last_name || ', ' || bf.first_name AS beneficiary_name, bf.osca_id, "
    "b.name AS barangay_name, u.full_name AS released_by_name, s.payout_date, "
    "bf.payout_provider "
    "FROM claims c JOIN beneficiaries bf ON bf.id = c.beneficiary_id "
    "JOIN payout_schedules s ON s.id = c.schedule_id "
    "JOIN barangays b ON b.code = s.barangay_code "
    "LEFT JOIN users u ON u.id = c.released_by")


def find_duplicate_claims(claims: list[dict]) -> list[tuple]:
    """Return (beneficiary_id, period) pairs that appear more than once.
    Used by the payout report as an integrity check."""
    seen: set[tuple] = set()
    duplicates: set[tuple] = set()
    for claim in claims:
        key = (claim["beneficiary_id"], claim["period"])
        if key in seen:
            duplicates.add(key)
        seen.add(key)
    return sorted(duplicates)


class ClaimService:
    def __init__(self, conn):
        self._conn = conn

    def _resolve_beneficiary(self, beneficiary_ref) -> dict:
        ref = str(beneficiary_ref or "").strip()
        if not ref:
            raise ValidationError("Enter the beneficiary's OSCA ID", field="beneficiary")
        if ref.isdigit():
            return get_beneficiary(self._conn, int(ref))
        found = find_by_osca(self._conn, ref)
        if found is None:
            raise NotFoundError(f"No beneficiary with OSCA ID {ref.upper()}")
        return found

    def record(self, user, schedule_id: int, beneficiary_ref, claimant_type: str = "self",
               representative_name: str = "", remarks: str = "", now: datetime | None = None,
               reference_no: str = "") -> dict:
        schedule = get_schedule(self._conn, int(schedule_id))
        if not user.can_record_claim_for(schedule):
            raise PermissionDeniedError("You can only release payouts for your own barangay")
        if schedule["status"] != "open":
            raise ClaimNotAllowedError(
                f"The {schedule['period']} payout for {schedule['barangay_name']} is "
                f"{schedule['status']}, not open")

        beneficiary = self._resolve_beneficiary(beneficiary_ref)
        if beneficiary["barangay_code"] != schedule["barangay_code"]:
            raise WrongBarangayError(
                f"{beneficiary['full_name']} is listed in {beneficiary['barangay_name']}, "
                f"not {schedule['barangay_name']}")
        if beneficiary["status"] != "eligible":
            reason = beneficiary["status_reason"] or beneficiary["status"]
            raise IneligibleBeneficiaryError(f"{beneficiary['full_name']} is not eligible: {reason}")

        previous = self._conn.execute(
            "SELECT c.claimed_at, c.claimant_type FROM claims c WHERE c.beneficiary_id = ? AND c.period = ?",
            (beneficiary["id"], schedule["period"])).fetchone()
        if previous:
            raise DuplicateClaimError(
                f"Duplicate claim blocked: {beneficiary['full_name']} already claimed the "
                f"{schedule['period']} pension on {previous['claimed_at'][:16].replace('T', ' ')}")

        # The senior's preferred payout method decides how the money goes out.
        method = beneficiary.get("payout_method") or "cash"
        reference_no = " ".join((reference_no or "").split())[:40]
        if method == "cash":
            reference_no = ""
            claimant_type = (claimant_type or "self").strip().lower()
            if claimant_type not in CLAIMANT_TYPES:
                raise ValidationError("Claimant must be self or representative", field="claimant_type")
            representative_name = " ".join((representative_name or "").split())
            if claimant_type == "representative" and len(representative_name) < 3:
                raise ValidationError("Enter the authorized representative's full name",
                                      field="representative_name")
            if claimant_type == "self":
                representative_name = ""
        else:
            claimant_type, representative_name = "self", ""
            if len(reference_no) < 4:
                where = beneficiary.get("payout_provider") or "transfer"
                raise ValidationError(f"Enter the {where} reference number of the transfer",
                                      field="reference_no")
        remarks = (remarks or "").strip()[:200]

        claimed_at = (now or datetime.now()).isoformat(timespec="seconds")
        try:
            cur = self._conn.execute(
                "INSERT INTO claims (beneficiary_id, schedule_id, period, amount, claimed_at, claimant_type, "
                "representative_name, released_by, remarks, method, reference_no) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (beneficiary["id"], schedule["id"], schedule["period"], schedule["amount"], claimed_at,
                 claimant_type, representative_name, user.id, remarks, method, reference_no))
        except sqlite3.IntegrityError as exc:
            self._conn.rollback()
            raise DuplicateClaimError("Duplicate claim blocked by the database") from exc
        self._conn.commit()
        return self.get(cur.lastrowid)

    def get(self, claim_id: int) -> dict:
        row = self._conn.execute(f"{CLAIM_SELECT} WHERE c.id = ?", (claim_id,)).fetchone()
        if row is None:
            raise NotFoundError("Claim not found")
        return dict(row)

    def list_claims(self, *, period=None, barangay=None, beneficiary_id=None, schedule_id=None,
                    limit: int = 200) -> list[dict]:
        where, params = [], []
        for column, value in (("c.period", period), ("s.barangay_code", barangay),
                              ("c.beneficiary_id", beneficiary_id), ("c.schedule_id", schedule_id)):
            if value:
                where.append(f"{column} = ?")
                params.append(value)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        rows = self._conn.execute(f"{CLAIM_SELECT}{clause} ORDER BY c.claimed_at DESC LIMIT ?",
                                  params + [max(1, min(int(limit), 1000))]).fetchall()
        return [dict(r) for r in rows]

    def void(self, user, claim_id: int) -> None:
        if not user.can_manage_records():
            raise PermissionDeniedError("Only MSWDO staff can void a claim")
        claim = self.get(claim_id)
        schedule = get_schedule(self._conn, claim["schedule_id"])
        if schedule["status"] == "closed":
            raise ClaimNotAllowedError("The payout is closed; reopen it before voiding a claim")
        self._conn.execute("DELETE FROM claims WHERE id = ?", (claim_id,))
        self._conn.commit()

    def unclaimed(self, schedule_id: int) -> list[dict]:
        schedule = get_schedule(self._conn, schedule_id)
        rows = self._conn.execute(
            "SELECT bf.id, bf.osca_id, bf.last_name || ', ' || bf.first_name AS full_name, bf.contact_no, "
            "bf.birthdate, bf.payout_method, bf.payout_provider, bf.payout_account FROM beneficiaries bf WHERE bf.barangay_code = ? AND bf.status = 'eligible' "
            "AND NOT EXISTS (SELECT 1 FROM claims c WHERE c.beneficiary_id = bf.id AND c.period = ?) "
            "ORDER BY bf.last_name, bf.first_name",
            (schedule["barangay_code"], schedule["period"])).fetchall()
        return [dict(r, payout_label=payout_label(dict(r))) for r in rows]
