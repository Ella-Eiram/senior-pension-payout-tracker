"""Business logic: claims (duplicate blocking), schedules, beneficiaries,
users and reports."""
import unittest
from datetime import date

from testing import make_app, open_db
from core.exceptions import (ClaimNotAllowedError, DuplicateClaimError, DuplicateRecordError,
                             IneligibleBeneficiaryError, NotFoundError, PermissionDeniedError,
                             RecordInUseError, ValidationError, WrongBarangayError)
from models.user import OfficialUser, StaffUser
from services import beneficiaries as bsvc
from services import schedules as ssvc
from services import users as usvc
from services.claims import ClaimService, find_duplicate_claims
from services.reports import mean_and_std, payout_summary, summary_to_csv

STAFF = StaffUser(1, "staff01", "Staff One")


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.conn = open_db(self.app)
        self.config = self.app.config
        self.service = ClaimService(self.conn)
        # an open schedule and an eligible senior there who has not claimed yet
        row = self.conn.execute(
            "SELECT s.id AS schedule_id, bf.id AS beneficiary_id, bf.osca_id, s.barangay_code, s.period "
            "FROM payout_schedules s JOIN beneficiaries bf ON bf.barangay_code = s.barangay_code "
            "WHERE s.status = 'open' AND bf.status = 'eligible' AND bf.payout_method = 'cash' AND NOT EXISTS "
            "(SELECT 1 FROM claims c WHERE c.beneficiary_id = bf.id AND c.period = s.period) LIMIT 1").fetchone()
        self.target = dict(row)

    def tearDown(self):
        self.conn.close()


class TestClaims(ServiceTestCase):
    def test_records_claim_with_schedule_amount(self):
        claim = self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"].lower())
        self.assertEqual(claim["amount"], 3000)
        self.assertEqual(claim["period"], self.target["period"])

    def test_duplicate_claim_is_blocked(self):
        self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"])
        with self.assertRaises(DuplicateClaimError) as ctx:
            self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_closed_schedule_refused(self):
        self.conn.execute("UPDATE payout_schedules SET status = 'closed' WHERE id = ?", (self.target["schedule_id"],))
        with self.assertRaises(ClaimNotAllowedError):
            self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"])

    def test_ineligible_refused(self):
        self.conn.execute("UPDATE beneficiaries SET status = 'ineligible', status_reason = 'test' WHERE id = ?",
                          (self.target["beneficiary_id"],))
        with self.assertRaises(IneligibleBeneficiaryError):
            self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"])

    def test_wrong_barangay_refused(self):
        other = self.conn.execute("SELECT id FROM payout_schedules WHERE status = 'open' AND barangay_code != ?",
                                  (self.target["barangay_code"],)).fetchone()
        with self.assertRaises(WrongBarangayError):
            self.service.record(STAFF, other["id"], self.target["osca_id"])

    def test_official_limited_to_own_barangay(self):
        outsider = OfficialUser(5, "o", "O", barangay_code="000000000")
        with self.assertRaises(PermissionDeniedError):
            self.service.record(outsider, self.target["schedule_id"], self.target["osca_id"])
        insider = OfficialUser(5, "o", "O", barangay_code=self.target["barangay_code"])
        self.assertEqual(self.service.record(insider, self.target["schedule_id"], self.target["osca_id"])["released_by"], 5)

    def test_representative_needs_a_name(self):
        with self.assertRaises(ValidationError):
            self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"], claimant_type="representative")
        with self.assertRaises(ValidationError):
            self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"], claimant_type="neighbor")

    def test_unknown_osca(self):
        with self.assertRaises(NotFoundError):
            self.service.record(STAFF, self.target["schedule_id"], "LNG-99999")
        with self.assertRaises(ValidationError):
            self.service.record(STAFF, self.target["schedule_id"], "  ")

    def test_void_puts_senior_back_on_unclaimed_list(self):
        before = len(self.service.unclaimed(self.target["schedule_id"]))
        claim = self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"])
        self.assertEqual(len(self.service.unclaimed(self.target["schedule_id"])), before - 1)
        self.service.void(STAFF, claim["id"])
        self.assertEqual(len(self.service.unclaimed(self.target["schedule_id"])), before)
        with self.assertRaises(PermissionDeniedError):
            self.service.void(OfficialUser(2, "o", "O", barangay_code="x"), 1)

    def test_find_duplicate_claims_uses_set(self):
        claims = [{"beneficiary_id": 1, "period": "2026-Q4"}, {"beneficiary_id": 1, "period": "2026-Q4"},
                  {"beneficiary_id": 1, "period": "2026-Q3"}]
        self.assertEqual(find_duplicate_claims(claims), [(1, "2026-Q4")])
        self.assertEqual(find_duplicate_claims([]), [])


class TestSchedules(ServiceTestCase):
    holidays = {date(2027, 6, 12): "Independence Day"}

    def test_generate_moves_weekend_and_holiday(self):
        created = ssvc.generate_schedules(self.conn, period="2027-Q2", start_date="2027-06-11", venue="Hall {barangay}",
                                          amount=3000, holidays=self.holidays, per_day=4)
        self.assertEqual(len(created), 32)
        dates = {s["payout_date"] for s in created}
        self.assertNotIn("2027-06-12", dates)   # holiday and Saturday
        self.assertNotIn("2027-06-13", dates)   # Sunday
        self.assertTrue(any(s["moved_reason"] for s in created))
        self.assertTrue(created[0]["venue"].startswith("Hall "))

    def test_generate_twice_is_refused(self):
        with self.assertRaises(DuplicateRecordError):
            ssvc.generate_schedules(self.conn, period="2026-Q4", start_date="2026-12-01", venue="",
                                    amount=3000, holidays={}, per_day=4)

    def test_generate_validation(self):
        with self.assertRaises(ValidationError):
            ssvc.generate_schedules(self.conn, period="2027-Q2", start_date="2027-01-01", venue="", amount=3000, holidays={})
        with self.assertRaises(ValidationError):
            ssvc.generate_schedules(self.conn, period="2027-Q2", start_date="2027-04-01", venue="", amount=3000,
                                    holidays={}, per_day=0)

    def test_update_and_delete_rules(self):
        with self.assertRaises(RecordInUseError):
            ssvc.update_schedule(self.conn, self._schedule_with_claims(), {"amount": 5000}, {})
        with self.assertRaises(RecordInUseError):
            ssvc.delete_schedule(self.conn, self._schedule_with_claims())
        future = self.conn.execute("SELECT id FROM payout_schedules WHERE period = '2027-Q1'").fetchone()["id"]
        updated = ssvc.update_schedule(self.conn, future, {"payout_date": "2027-03-06", "status": "open"}, {})
        self.assertEqual(updated["payout_date"], "2027-03-08")     # Saturday -> Monday
        ssvc.delete_schedule(self.conn, future)
        with self.assertRaises(NotFoundError):
            ssvc.get_schedule(self.conn, future)

    def _schedule_with_claims(self):
        return self.conn.execute("SELECT schedule_id FROM claims LIMIT 1").fetchone()[0]


class TestBeneficiaries(ServiceTestCase):
    new = {"osca_id": "LNG-08001", "last_name": "Rivera", "first_name": "Ana", "sex": "F",
           "birthdate": "1955-02-02", "barangay_code": "015522028", "monthly_income": "0", "has_other_pension": "no"}

    def test_create_checks_eligibility(self):
        created = bsvc.create_beneficiary(self.conn, self.config, self.new)
        self.assertEqual(created["status"], "eligible")
        young = bsvc.create_beneficiary(self.conn, self.config, dict(self.new, osca_id="LNG-08002", first_name="Bea",
                                                                      birthdate="1970-01-01"))
        self.assertEqual(young["status"], "ineligible")

    def test_create_duplicates_refused(self):
        bsvc.create_beneficiary(self.conn, self.config, self.new)
        with self.assertRaises(DuplicateRecordError):
            bsvc.create_beneficiary(self.conn, self.config, self.new)
        with self.assertRaises(DuplicateRecordError):
            bsvc.create_beneficiary(self.conn, self.config, dict(self.new, osca_id="LNG-08003"))

    def test_create_validation_message(self):
        with self.assertRaises(ValidationError) as ctx:
            bsvc.create_beneficiary(self.conn, self.config, dict(self.new, birthdate="soon"))
        self.assertEqual(ctx.exception.field, "birthdate")

    def test_update_inactive_then_active(self):
        created = bsvc.create_beneficiary(self.conn, self.config, self.new)
        off = bsvc.update_beneficiary(self.conn, self.config, created["id"], {"status": "inactive", "status_reason": "Moved"})
        self.assertEqual((off["status"], off["status_reason"]), ("inactive", "Moved"))
        on = bsvc.update_beneficiary(self.conn, self.config, created["id"], {"status": "active"})
        self.assertEqual(on["status"], "eligible")

    def test_delete_rules(self):
        created = bsvc.create_beneficiary(self.conn, self.config, self.new)
        bsvc.delete_beneficiary(self.conn, created["id"])
        with self.assertRaises(NotFoundError):
            bsvc.get_beneficiary(self.conn, created["id"])
        claimed = self.conn.execute("SELECT beneficiary_id FROM claims LIMIT 1").fetchone()[0]
        with self.assertRaises(RecordInUseError):
            bsvc.delete_beneficiary(self.conn, claimed)

    def test_search_and_paging(self):
        items, total = bsvc.list_beneficiaries(self.conn, per_page=10, page=2)
        self.assertEqual(len(items), 10)
        self.assertGreaterEqual(total, 90)
        items, total = bsvc.list_beneficiaries(self.conn, q="LNG-00001")
        self.assertEqual(total, 1)


class TestUsers(ServiceTestCase):
    def test_create_and_login_new_user(self):
        created = usvc.create_user(self.conn, self.config, {"username": "New.Clerk", "full_name": "New Clerk",
                                                            "role": "staff", "password": "Clerk2026"})
        self.assertEqual(created["username"], "new.clerk")
        self.assertNotIn("password_hash", created)
        self.assertEqual(usvc.authenticate(self.conn, "new.clerk", "Clerk2026").role, "staff")

    def test_validation(self):
        bad = [({"username": "ab", "full_name": "X Y Z", "role": "staff", "password": "abc12345"}, "username"),
               ({"username": "abc", "full_name": "X Y Z", "role": "staff", "password": "short1"}, "password"),
               ({"username": "abc", "full_name": "X Y Z", "role": "official", "password": "abc12345"}, "barangay_code"),
               ({"username": "abc", "full_name": "X Y Z", "role": "beneficiary", "osca_id": "LNG-00001",
                 "password": "abc12345"}, "osca_id"),
               ({"username": "abc", "full_name": "X Y Z", "role": "admin", "password": "abc12345"}, "role")]
        for data, field in bad:
            with self.assertRaises((ValidationError, DuplicateRecordError), msg=field) as ctx:
                usvc.create_user(self.conn, self.config, data)
            self.assertEqual(ctx.exception.field, field)

    def test_wrong_password_and_self_delete(self):
        from core.exceptions import AuthenticationError
        with self.assertRaises(AuthenticationError):
            usvc.authenticate(self.conn, "staff01", "wrong")
        with self.assertRaises(PermissionDeniedError):
            usvc.delete_user(self.conn, 1, STAFF)


class TestReports(ServiceTestCase):
    def test_mean_and_std(self):
        self.assertEqual(mean_and_std([]), (0.0, 0.0))
        mean, std = mean_and_std([50, 100])
        self.assertEqual((mean, std), (75.0, 25.0))

    def test_summary_adds_up(self):
        summary = payout_summary(self.conn, "2026-Q3")
        t = summary["totals"]
        self.assertEqual(t["claimed"] + t["unclaimed"], t["eligible"])
        self.assertEqual(t["released"], t["claimed"] * 3000)
        self.assertEqual(summary["duplicate_claims"], 0)
        self.assertIn("TOTAL", summary_to_csv(summary))


if __name__ == "__main__":
    unittest.main()


class TestPayoutMethods(ServiceTestCase):
    def set_method(self, method, provider="", account=""):
        self.conn.execute("UPDATE beneficiaries SET payout_method = ?, payout_provider = ?, payout_account = ? "
                          "WHERE id = ?", (method, provider, account, self.target["beneficiary_id"]))

    def test_ewallet_needs_reference_number(self):
        self.set_method("ewallet", "GCash", "09171234567")
        with self.assertRaises(ValidationError) as ctx:
            self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"])
        self.assertEqual(ctx.exception.field, "reference_no")
        claim = self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"], reference_no="GC123456")
        self.assertEqual((claim["method"], claim["reference_no"], claim["payout_provider"]),
                         ("ewallet", "GC123456", "GCash"))

    def test_cash_ignores_reference(self):
        self.set_method("cash")
        claim = self.service.record(STAFF, self.target["schedule_id"], self.target["osca_id"], reference_no="X1234")
        self.assertEqual((claim["method"], claim["reference_no"]), ("cash", ""))

    def test_bank_preference_saved_and_masked(self):
        created = bsvc.create_beneficiary(self.conn, self.config, dict(
            TestBeneficiaries.new, osca_id="LNG-08300", first_name="Lea", payout_method="bank",
            payout_provider="landbank", payout_account="1234-5678-9012"))
        self.assertEqual((created["payout_provider"], created["payout_account"]), ("LANDBANK", "123456789012"))
        self.assertEqual(created["payout_label"], "LANDBANK ••••9012")

    def test_bad_payout_details_refused(self):
        bad = [({"payout_method": "paypal"}, "payout_method"),
               ({"payout_method": "ewallet", "payout_provider": "GCash", "payout_account": "12345"}, "payout_account"),
               ({"payout_method": "ewallet", "payout_provider": "LANDBANK", "payout_account": "09171234567"}, "payout_provider")]
        for extra, field in bad:
            with self.assertRaises(ValidationError) as ctx:
                bsvc.create_beneficiary(self.conn, self.config, dict(TestBeneficiaries.new, osca_id="LNG-08301", **extra))
            self.assertEqual(ctx.exception.field, field)

    def test_old_database_is_upgraded(self):
        import sqlite3
        from db import SCHEMA_PATH, init_schema
        # the schema as it was before payout methods existed
        dropped = ("payout_method ", "payout_provider ", "payout_account ", "method ", "reference_no ",
                   "CHECK (payout_method", "CHECK (method")
        before = "\n".join(line for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines()
                           if not line.strip().startswith(dropped))
        old = sqlite3.connect(":memory:")
        old.executescript(before)
        self.assertNotIn("reference_no", {r[1] for r in old.execute("PRAGMA table_info(claims)")})
        init_schema(old)
        cols = {r[1] for r in old.execute("PRAGMA table_info(claims)")}
        self.assertIn("reference_no", cols)
