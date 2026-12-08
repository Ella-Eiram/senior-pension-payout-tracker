"""Runs the SAME claim tests against the AI slop version and our engineered
version, to prove the difference.

    python -m unittest ai_slop.test_compare -v

Expected result: every EngineeredClaimTests test passes; most SlopClaimTests
tests fail or error. That failure list goes in the README comparison table.
These tests live outside tests/ on purpose, so the main suite stays green."""
import sqlite3
import unittest

from testing import make_app, open_db  # noqa: F401  (sets PENSYON_SKIP_APP)
from ai_slop import claims_slop
from core.exceptions import PensionError
from models.user import StaffUser
from services.claims import ClaimService


class ClaimContract:
    """Shared tests. Subclasses only say how to record a claim (polymorphism)."""

    def setUp(self):
        self.app = make_app()
        self.conn = open_db(self.app)
        self.open_schedule = self.conn.execute(
            "SELECT * FROM payout_schedules WHERE status = 'open' AND id NOT IN (SELECT schedule_id FROM claims) "
            "LIMIT 1").fetchone()
        self.senior = self.conn.execute(
            "SELECT * FROM beneficiaries WHERE status = 'eligible' AND barangay_code = ?",
            (self.open_schedule["barangay_code"],)).fetchone()

    def tearDown(self):
        self.conn.close()

    def record(self, beneficiary_id, schedule_id, amount=3000):
        raise NotImplementedError

    def claims_for(self, beneficiary_id):
        return self.conn.execute("SELECT COUNT(*) FROM claims WHERE beneficiary_id = ?",
                                 (beneficiary_id,)).fetchone()[0]

    def test_records_a_valid_claim(self):
        self.record(self.senior["id"], self.open_schedule["id"])
        self.assertEqual(self.claims_for(self.senior["id"]) >= 1, True)

    def test_blocks_duplicate_claim_with_clear_error(self):
        self.record(self.senior["id"], self.open_schedule["id"])
        with self.assertRaises(PensionError):
            self.record(self.senior["id"], self.open_schedule["id"])

    def test_refuses_closed_schedule(self):
        pair = self.conn.execute(
            "SELECT bf.id AS beneficiary_id, s.id AS schedule_id FROM payout_schedules s "
            "JOIN beneficiaries bf ON bf.barangay_code = s.barangay_code AND bf.status = 'eligible' "
            "WHERE s.status = 'closed' AND NOT EXISTS (SELECT 1 FROM claims c WHERE c.beneficiary_id = bf.id "
            "AND c.period = s.period) LIMIT 1").fetchone()
        with self.assertRaises(PensionError):
            self.record(pair["beneficiary_id"], pair["schedule_id"])

    def test_refuses_ineligible_senior(self):
        bad = self.conn.execute("SELECT * FROM beneficiaries WHERE status = 'ineligible'").fetchone()
        schedule = self.conn.execute("SELECT id FROM payout_schedules WHERE status = 'open' AND barangay_code = ?",
                                     (bad["barangay_code"],)).fetchone()
        with self.assertRaises(PensionError):
            self.record(bad["id"], schedule["id"])

    def test_refuses_wrong_barangay(self):
        other = self.conn.execute("SELECT id FROM payout_schedules WHERE status = 'open' AND barangay_code != ?",
                                  (self.senior["barangay_code"],)).fetchone()
        with self.assertRaises(PensionError):
            self.record(self.senior["id"], other["id"])

    def test_amount_comes_from_schedule_not_caller(self):
        self.record(self.senior["id"], self.open_schedule["id"], amount=999999)
        amount = self.conn.execute("SELECT amount FROM claims WHERE beneficiary_id = ? ORDER BY id DESC",
                                   (self.senior["id"],)).fetchone()[0]
        self.assertEqual(amount, self.open_schedule["amount"])

    def test_rejects_sql_injection_text(self):
        with self.assertRaises((PensionError, ValueError, TypeError)):
            self.record("1); DROP TABLE claims; --", self.open_schedule["id"])
        self.assertIsNotNone(self.conn.execute("SELECT name FROM sqlite_master WHERE name = 'claims'").fetchone())


class EngineeredClaimTests(ClaimContract, unittest.TestCase):
    def record(self, beneficiary_id, schedule_id, amount=3000):
        # amount is ignored on purpose: the server takes it from the schedule
        return ClaimService(self.conn).record(StaffUser(1, "staff01", "Staff"), schedule_id, beneficiary_id)


class SlopClaimTests(ClaimContract, unittest.TestCase):
    def record(self, beneficiary_id, schedule_id, amount=3000):
        try:
            return claims_slop.record_claim(self.conn, beneficiary_id, schedule_id, amount)
        except sqlite3.Error as exc:     # the slop crashes with a raw database error
            raise RuntimeError(f"unhandled database error: {exc}") from exc


if __name__ == "__main__":
    unittest.main()
