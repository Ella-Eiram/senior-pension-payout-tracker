import unittest
from datetime import date

import testing  # noqa: F401
from core.exceptions import ValidationError
from models.beneficiary import Beneficiary, Person
from models.schedule import PayoutSchedule
from models.user import BeneficiaryUser, OfficialUser, StaffUser, User
from testing import make_senior
from werkzeug.security import generate_password_hash


class TestBeneficiary(unittest.TestCase):
    def test_inherits_person(self):
        senior = make_senior()
        self.assertIsInstance(senior, Person)
        self.assertEqual(senior.full_name, "Santos, Maria R.")
        self.assertEqual(senior.age(date(2026, 12, 8)), 76)

    def test_describe_is_overridden(self):
        senior = make_senior()
        self.assertIn("OSCA LNG-00001", senior.describe())
        self.assertNotIn("OSCA", Person.describe(senior))

    def test_private_income_rejects_negative(self):
        senior = make_senior()
        with self.assertRaises(ValidationError):
            senior.monthly_income = -1
        self.assertEqual(senior.monthly_income, 0.0)

    def test_income_boundary_zero_and_rounding(self):
        senior = make_senior(monthly_income="1500.555")
        self.assertEqual(senior.monthly_income, 1500.56)
        senior.monthly_income = 0
        self.assertEqual(senior.monthly_income, 0.0)

    def test_private_attribute_is_name_mangled(self):
        senior = make_senior()
        self.assertFalse(hasattr(senior, "__monthly_income"))

    def test_mark_validates_status(self):
        senior = make_senior()
        senior.mark("eligible")
        self.assertTrue(senior.can_be_paid)
        with self.assertRaises(ValidationError):
            senior.mark("paid")

    def test_round_trip_dict(self):
        senior = make_senior(id=7)
        row = senior.to_dict()
        again = Beneficiary.from_row(dict(row, has_other_pension=0))
        self.assertEqual(again.osca_id, "LNG-00001")
        self.assertEqual(again.birthdate, date(1950, 5, 1))


class TestUsers(unittest.TestCase):
    def setUp(self):
        self.schedule_here = {"barangay_code": "015522028"}
        self.schedule_there = {"barangay_code": "015522001"}

    def test_from_row_picks_subclass(self):
        for role, cls in (("staff", StaffUser), ("official", OfficialUser), ("beneficiary", BeneficiaryUser)):
            user = User.from_row({"id": 1, "username": "x", "full_name": "X", "role": role})
            self.assertIsInstance(user, cls)

    def test_polymorphic_permissions(self):
        staff = StaffUser(1, "s", "S")
        official = OfficialUser(2, "o", "O", barangay_code="015522028")
        senior = BeneficiaryUser(3, "b", "B", beneficiary_id=10)
        self.assertTrue(staff.can_record_claim_for(self.schedule_there))
        self.assertTrue(official.can_record_claim_for(self.schedule_here))
        self.assertFalse(official.can_record_claim_for(self.schedule_there))
        self.assertFalse(senior.can_record_claim_for(self.schedule_here))
        self.assertTrue(senior.can_view_beneficiary({"id": 10, "barangay_code": "x"}))
        self.assertFalse(senior.can_view_beneficiary({"id": 11, "barangay_code": "x"}))
        self.assertEqual(official.scope_barangay(), "015522028")
        self.assertIsNone(staff.scope_barangay())

    def test_password_check_and_hash_is_private(self):
        user = StaffUser(1, "s", "S", password_hash=generate_password_hash("Secret123"))
        self.assertTrue(user.check_password("Secret123"))
        self.assertFalse(user.check_password("secret123"))
        self.assertNotIn("password", str(user.to_dict()))


class TestSchedule(unittest.TestCase):
    def test_moved_and_open(self):
        s = PayoutSchedule(1, "015522028", "2026-Q4", date(2026, 12, 9), date(2026, 12, 8), "Hall", 3000, "open")
        self.assertTrue(s.was_moved)
        self.assertTrue(s.is_open)
        self.assertEqual(s.to_dict()["payout_date"], "2026-12-09")


if __name__ == "__main__":
    unittest.main()
