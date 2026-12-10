"""Domain classes for people in the system."""
from datetime import date

from core.dates import compute_age, parse_date
from core.exceptions import ValidationError

STATUSES = ("eligible", "ineligible", "pending", "inactive")


class Person:
    """Base class: anything with a name, birthdate and sex."""

    def __init__(self, last_name: str, first_name: str, middle_name: str,
                 birthdate: date, sex: str):
        self.last_name = last_name
        self.first_name = first_name
        self.middle_name = middle_name or ""
        self.birthdate = birthdate
        self.sex = sex

    @property
    def full_name(self) -> str:
        initial = f" {self.middle_name[0]}." if self.middle_name else ""
        return f"{self.last_name}, {self.first_name}{initial}"

    def age(self, on: date | None = None) -> int:
        return compute_age(self.birthdate, on)

    def describe(self) -> str:
        return f"{self.full_name} ({self.age()} y/o)"


class Beneficiary(Person):
    """A senior citizen listed for the social pension."""

    def __init__(self, osca_id: str, last_name: str, first_name: str, middle_name: str,
                 birthdate: date, sex: str, barangay_code: str, address: str = "",
                 contact_no: str = "", monthly_income: float = 0.0,
                 has_other_pension: bool = False, status: str = "pending",
                 status_reason: str = "", id: int | None = None, payout_method: str = "cash",
                 payout_provider: str = "", payout_account: str = ""):
        super().__init__(last_name, first_name, middle_name, birthdate, sex)
        self.id = id
        self.osca_id = osca_id
        self.barangay_code = barangay_code
        self.address = address
        self.contact_no = contact_no
        self.has_other_pension = bool(has_other_pension)
        self.payout_method = payout_method or "cash"
        self.payout_provider = payout_provider or ""
        self.payout_account = payout_account or ""
        self._status = status              # protected: change it through mark()
        self._status_reason = status_reason
        self.__monthly_income = 0.0        # private: only the property may set it
        self.monthly_income = monthly_income

    @property
    def monthly_income(self) -> float:
        return self.__monthly_income

    @monthly_income.setter
    def monthly_income(self, value: float) -> None:
        amount = float(value)
        if amount < 0:
            raise ValidationError("Monthly income cannot be negative", field="monthly_income")
        self.__monthly_income = round(amount, 2)

    @property
    def status(self) -> str:
        return self._status

    @property
    def status_reason(self) -> str:
        return self._status_reason

    def mark(self, status: str, reason: str = "") -> None:
        if status not in STATUSES:
            raise ValidationError(f"Unknown status '{status}'", field="status")
        self._status = status
        self._status_reason = reason

    @property
    def can_be_paid(self) -> bool:
        return self._status == "eligible"

    def describe(self) -> str:  # overrides Person.describe
        return f"{super().describe()} · OSCA {self.osca_id} · {self._status}"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "osca_id": self.osca_id,
            "last_name": self.last_name,
            "first_name": self.first_name,
            "middle_name": self.middle_name,
            "full_name": self.full_name,
            "sex": self.sex,
            "birthdate": self.birthdate.isoformat(),
            "age": self.age(),
            "barangay_code": self.barangay_code,
            "address": self.address,
            "contact_no": self.contact_no,
            "monthly_income": self.monthly_income,
            "has_other_pension": self.has_other_pension,
            "status": self.status,
            "status_reason": self.status_reason,
            "payout_method": self.payout_method,
            "payout_provider": self.payout_provider,
            "payout_account": self.payout_account,
        }

    @classmethod
    def from_row(cls, row) -> "Beneficiary":
        data = dict(row)
        return cls(
            id=data.get("id"),
            osca_id=data["osca_id"],
            last_name=data["last_name"],
            first_name=data["first_name"],
            middle_name=data.get("middle_name", ""),
            birthdate=parse_date(data["birthdate"]),
            sex=data["sex"],
            barangay_code=data["barangay_code"],
            address=data.get("address", ""),
            contact_no=data.get("contact_no", ""),
            monthly_income=data.get("monthly_income", 0) or 0,
            has_other_pension=bool(data.get("has_other_pension", 0)),
            status=data.get("status", "pending"),
            status_reason=data.get("status_reason", ""),
            payout_method=data.get("payout_method", "cash"),
            payout_provider=data.get("payout_provider", ""),
            payout_account=data.get("payout_account", ""),
        )
