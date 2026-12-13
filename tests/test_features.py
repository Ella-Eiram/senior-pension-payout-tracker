"""Excel downloads, analytics per year/month, and messages between the
MSWDO office and seniors / barangay officials.
Each feature has positive, negative and boundary cases."""
import io
import unittest
from datetime import date, datetime
from unittest import mock

from openpyxl import load_workbook

from core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from models.user import OfficialUser, StaffUser, User
from services import analytics
from services.exports import build_xlsx
from services.mailer import send_copy
from services.messages import MAX_LENGTH, MessageService, clean_body
from testing import OFFICIAL, SENIOR, STAFF, login, make_app, open_db


def user_row(conn, username) -> User:
    return User.from_row(conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone())


# ---------------- Excel ----------------
class TestExcelBuilder(unittest.TestCase):
    COLUMNS = [("name", "Name", "text"), ("paid_on", "Paid on", "datetime"),
               ("day", "Payout date", "date"), ("amount", "Amount", "peso")]

    def book(self, rows, totals=None):
        return load_workbook(io.BytesIO(build_xlsx("Test", self.COLUMNS, rows, totals))).active

    def test_dates_are_real_dates_and_columns_wide_enough(self):
        ws = self.book([{"name": "Maria Santos", "paid_on": "2026-12-11T08:15:00", "day": "2026-12-11",
                         "amount": 3000}])
        self.assertEqual(ws["B2"].value, datetime(2026, 12, 11, 8, 15))
        self.assertEqual(ws["C2"].value.date(), date(2026, 12, 11))
        self.assertEqual(ws["B2"].number_format, "yyyy-mm-dd hh:mm")
        # "2026-12-11 08:15" is 16 characters: the column must be wider than that
        self.assertGreaterEqual(ws.column_dimensions["B"].width, 16)
        self.assertGreaterEqual(ws.column_dimensions["C"].width, 11)
        self.assertEqual(ws.freeze_panes, "A2")

    def test_blank_values_and_no_rows(self):
        ws = self.book([{"name": "", "paid_on": None, "day": "", "amount": None}])
        self.assertIsNone(ws["B2"].value)
        empty = self.book([])
        self.assertEqual(empty.max_row, 1)                      # header only
        self.assertEqual(empty["A1"].value, "Name")

    def test_totals_row_is_bold(self):
        ws = self.book([{"name": "A", "amount": 3000}], totals={"name": "TOTAL", "amount": 3000})
        self.assertEqual(ws["A3"].value, "TOTAL")
        self.assertTrue(ws["A3"].font.bold)

    def test_bad_date_text_raises(self):
        with self.assertRaises(ValueError):
            build_xlsx("x", self.COLUMNS, [{"day": "not a date"}])

    def test_very_long_text_is_capped(self):
        ws = self.book([{"name": "x" * 300}])
        self.assertLessEqual(ws.column_dimensions["A"].width, 60)


class TestExcelEndpoints(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.client = self.app.test_client()

    def test_staff_downloads(self):
        login(self.client, *STAFF)
        for url, header in (("/api/reports/summary.xlsx?period=2026-Q3", "Barangay"),
                            ("/api/claims.xlsx?period=2026-Q3", "Paid on"),
                            ("/api/beneficiaries.xlsx", "OSCA ID")):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200, url)
            self.assertIn("attachment", res.headers["Content-Disposition"])
            ws = load_workbook(io.BytesIO(res.data)).active
            self.assertEqual(ws["A1"].value, header)
            self.assertGreater(ws.max_row, 1)

    def test_beneficiaries_file_has_everyone(self):
        login(self.client, *STAFF)
        ws = load_workbook(io.BytesIO(self.client.get("/api/beneficiaries.xlsx").data)).active
        conn = open_db(self.app)
        total = conn.execute("SELECT COUNT(*) FROM beneficiaries").fetchone()[0]
        conn.close()
        self.assertEqual(ws.max_row - 1, total)

    def test_official_gets_own_barangay_only(self):
        login(self.client, *OFFICIAL)
        ws = load_workbook(io.BytesIO(self.client.get("/api/beneficiaries.xlsx").data)).active
        barangays = {ws.cell(r, 8).value for r in range(2, ws.max_row + 1)}
        self.assertEqual(barangays, {"Poblacion"})

    def test_senior_and_anonymous_blocked(self):
        self.assertEqual(self.client.get("/api/claims.xlsx").status_code, 401)
        login(self.client, *SENIOR)
        self.assertEqual(self.client.get("/api/claims.xlsx").status_code, 403)

    def test_csv_starts_with_bom_for_excel(self):
        login(self.client, *STAFF)
        text = self.client.get("/api/reports/summary.csv?period=2026-Q3").get_data(as_text=True)
        self.assertTrue(text.startswith("﻿"))


# ---------------- Analytics ----------------
class TestAnalytics(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.conn = open_db(self.app)

    def tearDown(self):
        self.conn.close()

    def test_months_add_up_to_year(self):
        report = analytics.year_report(self.conn, 2025)
        self.assertEqual(len(report["months"]), 12)
        self.assertEqual(sum(m["amount"] for m in report["months"]), report["totals"]["amount"])
        self.assertEqual(report["totals"]["amount"],
                         report["totals"]["cash_amount"] + report["totals"]["ewallet_amount"]
                         + report["totals"]["bank_amount"])
        db_total = self.conn.execute("SELECT SUM(amount) FROM claims WHERE claimed_at LIKE '2025%'").fetchone()[0]
        self.assertEqual(report["totals"]["amount"], db_total)

    def test_yearly_has_change_from_last_year(self):
        rows = analytics.yearly(self.conn)
        self.assertEqual([r["year"] for r in rows][:2], [2025, 2026])
        self.assertIsNone(rows[0]["change"])
        self.assertIsNotNone(rows[1]["change"])

    def test_one_month_only(self):
        report = analytics.year_report(self.conn, 2025, month=3)
        self.assertEqual(report["month_name"], "March")
        self.assertEqual(report["totals"]["amount"], report["months"][2]["amount"])
        self.assertEqual(sum(b["amount"] for b in report["barangays"]), report["totals"]["amount"])

    def test_year_with_no_payouts_is_all_zero(self):
        report = analytics.year_report(self.conn, 2030)
        self.assertEqual(report["totals"]["amount"], 0)
        self.assertEqual(report["barangays"], [])
        self.assertIsNone(report["busiest_month"])

    def test_bad_month_and_year(self):
        for year, month in ((2025, 0), (2025, 13), (1999, None)):
            with self.assertRaises(ValidationError):
                analytics.year_report(self.conn, year, month)

    def test_barangay_scope(self):
        all_amount = analytics.year_report(self.conn, 2025)["totals"]["amount"]
        one = analytics.year_report(self.conn, 2025, barangay="015522028")
        self.assertLess(one["totals"]["amount"], all_amount)

    def test_api_and_page(self):
        client = self.app.test_client()
        login(client, *STAFF)
        data = client.get("/api/analytics?year=2025&month=6").get_json()
        self.assertEqual(data["month"], 6)
        self.assertIn(2025, data["years"])
        self.assertEqual(client.get("/api/analytics?month=x").status_code, 400)
        page = client.get("/analytics?year=2025")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Per month, 2025", page.data)

    def test_senior_cannot_open(self):
        client = self.app.test_client()
        login(client, *SENIOR)
        self.assertEqual(client.get("/api/analytics").status_code, 403)


# ---------------- Messages ----------------
class TestMessageService(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.conn = open_db(self.app)
        self.service = MessageService(self.conn, {})
        self.staff = user_row(self.conn, "staff01")
        self.senior = user_row(self.conn, "lng-00002")
        self.other = user_row(self.conn, "lng-00003")

    def tearDown(self):
        self.conn.close()

    def test_senior_writes_staff_reads_and_replies(self):
        before = self.service.unread_count(self.staff)
        self.service.send(self.senior, self.senior.id, "  Kailan po ang payout?  ")
        self.assertEqual(self.service.unread_count(self.staff), before + 1)
        items = self.service.thread(self.staff, self.senior.id)
        self.assertEqual(items[-1]["body"], "Kailan po ang payout?")       # trimmed
        self.assertFalse(items[-1]["from_office"])
        self.assertEqual(self.service.unread_count(self.staff), before)   # opened = read
        self.service.send(self.staff, self.senior.id, "Sa Lunes po.")
        self.assertEqual(self.service.unread_count(self.senior), 1)
        self.assertTrue(self.service.thread(self.senior, self.senior.id)[-1]["from_office"])
        self.assertEqual(self.service.unread_count(self.senior), 0)

    def test_senior_cannot_read_or_write_someone_else(self):
        with self.assertRaises(PermissionDeniedError):
            self.service.thread(self.senior, self.other.id)
        with self.assertRaises(PermissionDeniedError):
            self.service.send(self.senior, self.other.id, "hello")

    def test_inbox_only_own_thread_for_senior(self):
        self.service.send(self.senior, self.senior.id, "hi")
        self.service.send(self.other, self.other.id, "hello")
        mine = self.service.inbox(self.senior)
        self.assertEqual([t["thread_user_id"] for t in mine], [self.senior.id])
        self.assertGreaterEqual(len(self.service.inbox(self.staff)), 2)

    def test_body_length_boundaries(self):
        self.assertEqual(len(clean_body("x" * MAX_LENGTH)), MAX_LENGTH)
        for bad in ("", "   ", None, 5, "x" * (MAX_LENGTH + 1)):
            with self.assertRaises(ValidationError):
                clean_body(bad)

    def test_staff_cannot_message_staff_or_missing_user(self):
        with self.assertRaises(NotFoundError):
            self.service.send(self.staff, user_row(self.conn, "staff02").id, "hi")
        with self.assertRaises(NotFoundError):
            self.service.send(self.staff, 999999, "hi")

    def test_find_contact_by_osca_id_or_username(self):
        self.assertEqual(self.service.find_contact("LNG-00002")["id"], self.senior.id)
        self.assertEqual(self.service.find_contact(" brgy.poblacion ")["role"], "official")
        with self.assertRaises(NotFoundError):
            self.service.find_contact("staff01")                # staff are not contacts
        with self.assertRaises(ValidationError):
            self.service.find_contact("")

    def test_email_copy_only_when_configured(self):
        official = user_row(self.conn, "brgy.poblacion")
        msg = self.service.send(self.staff, official.id, "No mail server set")
        self.assertEqual(msg["emailed"], 0)
        config = {"MAIL_SERVER": "smtp.example", "MAIL_PORT": 587, "MAIL_FROM": "mswdo@example"}
        with mock.patch("services.mailer.smtplib.SMTP") as smtp:
            msg = MessageService(self.conn, config).send(self.staff, official.id, "With mail server")
        self.assertEqual(msg["emailed"], 1)
        smtp.return_value.__enter__.return_value.send_message.assert_called_once()

    def test_email_failure_does_not_lose_message(self):
        config = {"MAIL_SERVER": "smtp.example", "MAIL_PORT": 587, "MAIL_FROM": "mswdo@example"}
        with mock.patch("services.mailer.smtplib.SMTP", side_effect=OSError("down")):
            self.assertFalse(send_copy(config, "a@example", "s", "b"))
            official = user_row(self.conn, "brgy.poblacion")
            msg = MessageService(self.conn, config).send(self.staff, official.id, "Saved anyway")
        self.assertEqual(msg["emailed"], 0)
        self.assertEqual(msg["body"], "Saved anyway")

    def test_permission_is_polymorphic(self):
        self.assertTrue(StaffUser(1, "s", "S").can_message_anyone())
        self.assertFalse(OfficialUser(2, "o", "O").can_message_anyone())
        self.assertFalse(self.senior.can_message_anyone())


class TestMessageApiAndPages(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.client = self.app.test_client()

    def test_senior_sends_via_api_and_staff_sees_it(self):
        token = login(self.client, *SENIOR)
        res = self.client.post("/api/messages", json={"body": "Hello po", "to": 1},
                               headers={"X-CSRF-Token": token})
        self.assertEqual(res.status_code, 201)
        thread_id = res.get_json()["thread_user_id"]
        staff = self.app.test_client()
        login(staff, *STAFF)
        data = staff.get(f"/api/messages/{thread_id}").get_json()
        self.assertEqual(data["items"][-1]["body"], "Hello po")
        self.assertNotIn("email", data["contact"])

    def test_staff_starts_conversation_by_osca_id(self):
        token = login(self.client, *STAFF)
        res = self.client.post("/api/messages", json={"to": "LNG-00010", "body": "Paalala po"},
                               headers={"X-CSRF-Token": token})
        self.assertEqual(res.status_code, 201)
        bad = self.client.post("/api/messages", json={"to": "LNG-99999", "body": "x"},
                               headers={"X-CSRF-Token": token})
        self.assertEqual(bad.status_code, 404)
        empty = self.client.post("/api/messages", json={"to": "LNG-00010", "body": " "},
                                 headers={"X-CSRF-Token": token})
        self.assertEqual(empty.status_code, 400)
        self.assertEqual(empty.get_json()["field"], "body")

    def test_post_without_csrf_is_refused(self):
        login(self.client, *SENIOR)
        self.assertEqual(self.client.post("/api/messages", json={"body": "hi"}).status_code, 403)

    def test_senior_cannot_open_other_thread(self):
        login(self.client, *SENIOR)
        conn = open_db(self.app)
        other = conn.execute("SELECT id FROM users WHERE username = 'lng-00004'").fetchone()["id"]
        conn.close()
        self.assertEqual(self.client.get(f"/api/messages/{other}").status_code, 403)
        page = self.client.get(f"/messages/{other}")          # pages redirect away with a message
        self.assertEqual(page.status_code, 302)
        self.assertNotIn(f"/messages/{other}", page.headers["Location"])

    def test_pages_and_unread_badge(self):
        login(self.client, *STAFF)
        inbox = self.client.get("/messages")
        self.assertEqual(inbox.status_code, 200)
        self.assertIn(b'class="count"', inbox.data)            # seeded unread messages
        senior = self.app.test_client()
        login(senior, *SENIOR)
        res = senior.get("/messages")
        self.assertEqual(res.status_code, 302)                  # seniors go straight to their thread
        page = senior.get(res.headers["Location"])
        self.assertIn(b"MSWDO office", page.data)

    def test_form_post_keeps_text_on_error(self):
        token = login(self.client, *STAFF)
        res = self.client.post("/messages/new", data={"to": "nobody", "body": "Keep this text",
                                                       "csrf_token": token})
        self.assertEqual(res.status_code, 404)
        self.assertIn(b"Keep this text", res.data)


if __name__ == "__main__":
    unittest.main()
