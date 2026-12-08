"""Payout schedule and claim domain classes."""
from datetime import date

from core.dates import parse_date


class PayoutSchedule:
    def __init__(self, id, barangay_code, period, payout_date: date, original_date: date,
                 venue, amount, status="scheduled", moved_reason="", barangay_name=""):
        self.id = id
        self.barangay_code = barangay_code
        self.barangay_name = barangay_name
        self.period = period
        self.payout_date = payout_date
        self.original_date = original_date
        self.moved_reason = moved_reason
        self.venue = venue
        self.amount = amount
        self.status = status

    @property
    def is_open(self) -> bool:
        return self.status == "open"

    @property
    def was_moved(self) -> bool:
        return self.payout_date != self.original_date

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "barangay_code": self.barangay_code,
            "barangay_name": self.barangay_name,
            "period": self.period,
            "payout_date": self.payout_date.isoformat(),
            "original_date": self.original_date.isoformat(),
            "moved_reason": self.moved_reason,
            "venue": self.venue,
            "amount": self.amount,
            "status": self.status,
        }

    @classmethod
    def from_row(cls, row) -> "PayoutSchedule":
        d = dict(row)
        return cls(
            id=d["id"], barangay_code=d["barangay_code"], period=d["period"],
            payout_date=parse_date(d["payout_date"]),
            original_date=parse_date(d["original_date"]),
            venue=d["venue"], amount=d["amount"], status=d["status"],
            moved_reason=d.get("moved_reason", ""), barangay_name=d.get("barangay_name", ""),
        )


class Claim:
    def __init__(self, id, beneficiary_id, schedule_id, period, amount, claimed_at,
                 claimant_type="self", representative_name="", released_by=None,
                 remarks="", beneficiary_name="", osca_id="", barangay_name=""):
        self.id = id
        self.beneficiary_id = beneficiary_id
        self.schedule_id = schedule_id
        self.period = period
        self.amount = amount
        self.claimed_at = claimed_at
        self.claimant_type = claimant_type
        self.representative_name = representative_name
        self.released_by = released_by
        self.remarks = remarks
        self.beneficiary_name = beneficiary_name
        self.osca_id = osca_id
        self.barangay_name = barangay_name

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in (
            "id", "beneficiary_id", "schedule_id", "period", "amount", "claimed_at",
            "claimant_type", "representative_name", "released_by", "remarks",
            "beneficiary_name", "osca_id", "barangay_name")}

    @classmethod
    def from_row(cls, row) -> "Claim":
        d = dict(row)
        return cls(**{k: d.get(k) for k in (
            "id", "beneficiary_id", "schedule_id", "period", "amount", "claimed_at",
            "claimant_type", "representative_name", "released_by", "remarks")},
            beneficiary_name=d.get("beneficiary_name", ""), osca_id=d.get("osca_id", ""),
            barangay_name=d.get("barangay_name", ""))
