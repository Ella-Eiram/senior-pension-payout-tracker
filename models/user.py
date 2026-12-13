"""User accounts. Each role is a subclass that overrides the permission
methods (polymorphism): routes ask `user.can_view_barangay(code)` and the
right answer comes from the user's own class, with no role if-chains."""
from werkzeug.security import check_password_hash


class User:
    role = "base"
    label = "User"

    def __init__(self, id, username, full_name, password_hash="", barangay_code=None,
                 beneficiary_id=None, email="", is_active=True):
        self.id = id
        self.username = username
        self.full_name = full_name
        self.__password_hash = password_hash   # private: never sent to templates or JSON
        self.barangay_code = barangay_code
        self.beneficiary_id = beneficiary_id
        self.email = email
        self.is_active = bool(is_active)

    def check_password(self, password: str) -> bool:
        return bool(self.__password_hash) and check_password_hash(self.__password_hash, password)

    # Permission methods: subclasses override these.
    def can_manage_records(self) -> bool:
        return False

    def can_view_barangay(self, barangay_code: str) -> bool:
        return False

    def can_view_beneficiary(self, beneficiary) -> bool:
        return self.can_view_barangay(beneficiary["barangay_code"])

    def can_record_claim_for(self, schedule) -> bool:
        return False

    def scope_barangay(self) -> str | None:
        """Barangay the user's lists are limited to (None means all)."""
        return None

    def can_message_anyone(self) -> bool:
        """Staff can open a conversation with any senior or official;
        everyone else can only write to the MSWDO office."""
        return False

    def to_dict(self) -> dict:
        return {
            "id": self.id, "username": self.username, "full_name": self.full_name,
            "role": self.role, "barangay_code": self.barangay_code,
            "beneficiary_id": self.beneficiary_id, "email": self.email,
            "is_active": self.is_active,
        }

    @staticmethod
    def from_row(row) -> "User":
        d = dict(row)
        cls = ROLE_CLASSES.get(d["role"], User)
        return cls(id=d["id"], username=d["username"], full_name=d["full_name"],
                   password_hash=d.get("password_hash", ""), barangay_code=d.get("barangay_code"),
                   beneficiary_id=d.get("beneficiary_id"), email=d.get("email", ""),
                   is_active=d.get("is_active", 1))


class StaffUser(User):
    """MSWDO staff: manage every record in the municipality."""

    role = "staff"
    label = "MSWDO staff"

    def can_manage_records(self) -> bool:
        return True

    def can_view_barangay(self, barangay_code: str) -> bool:
        return True

    def can_record_claim_for(self, schedule) -> bool:
        return True

    def can_message_anyone(self) -> bool:
        return True


class OfficialUser(User):
    """Barangay official: sees and releases payouts for one barangay only."""

    role = "official"
    label = "Barangay official"

    def can_view_barangay(self, barangay_code: str) -> bool:
        return barangay_code == self.barangay_code

    def can_record_claim_for(self, schedule) -> bool:
        return schedule["barangay_code"] == self.barangay_code

    def scope_barangay(self) -> str | None:
        return self.barangay_code


class BeneficiaryUser(User):
    """Senior citizen: reads their own record, schedule and claim history."""

    role = "beneficiary"
    label = "Senior citizen"

    def can_view_beneficiary(self, beneficiary) -> bool:
        return beneficiary["id"] == self.beneficiary_id


ROLE_CLASSES = {"staff": StaffUser, "official": OfficialUser, "beneficiary": BeneficiaryUser}
ROLES = tuple(ROLE_CLASSES)
