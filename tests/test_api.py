"""REST API endpoints through Flask's test client: status codes, JSON
bodies, validation, roles and CSRF."""
import io
import unittest

from testing import OFFICIAL, SENIOR, STAFF, login, make_app, open_db


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.client = self.app.test_client()

    def as_user(self, who):
        self.token = login(self.client, *who)
        return {"X-CSRF-Token": self.token}


class TestAuth(ApiTestCase):
    def test_login_ok_and_me(self):
        self.as_user(STAFF)
        res = self.client.get("/api/me")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["user"]["role"], "staff")

    def test_wrong_password_401(self):
        res = self.client.post("/api/auth/login", json={"username": "staff01", "password": "nope"})
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.get_json(), {"error": "Wrong username or password"})

    def test_not_logged_in_401_and_not_json_400(self):
        self.assertEqual(self.client.get("/api/beneficiaries").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login", data="x").status_code, 400)

    def test_health_is_public(self):
        self.assertEqual(self.client.get("/api/health").get_json()["status"], "ok")


class TestBeneficiaryApi(ApiTestCase):
    body = {"osca_id": "LNG-08100", "last_name": "Rivera", "first_name": "Ana", "sex": "F",
            "birthdate": "1955-02-02", "barangay_code": "015522028", "monthly_income": 0, "has_other_pension": False}

    def test_crud_cycle(self):
        headers = self.as_user(STAFF)
        res = self.client.post("/api/beneficiaries", json=self.body, headers=headers)
        self.assertEqual(res.status_code, 201)
        new_id = res.get_json()["id"]
        self.assertEqual(res.get_json()["status"], "eligible")
        res = self.client.put(f"/api/beneficiaries/{new_id}", json={"contact_no": "0917 555 0101"}, headers=headers)
        self.assertEqual((res.status_code, res.get_json()["contact_no"]), (200, "09175550101"))
        self.assertEqual(self.client.delete(f"/api/beneficiaries/{new_id}", headers=headers).status_code, 204)
        self.assertEqual(self.client.get(f"/api/beneficiaries/{new_id}").status_code, 404)

    def test_validation_error_format(self):
        headers = self.as_user(STAFF)
        res = self.client.post("/api/beneficiaries", json=dict(self.body, sex="X"), headers=headers)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Sex must be M or F", "field": "sex"})

    def test_duplicate_409_and_in_use_409(self):
        headers = self.as_user(STAFF)
        res = self.client.post("/api/beneficiaries", json=dict(self.body, osca_id="LNG-00001"), headers=headers)
        self.assertEqual(res.status_code, 409)
        conn = open_db(self.app)
        claimed = conn.execute("SELECT beneficiary_id FROM claims LIMIT 1").fetchone()[0]
        conn.close()
        self.assertEqual(self.client.delete(f"/api/beneficiaries/{claimed}", headers=headers).status_code, 409)

    def test_missing_csrf_is_403(self):
        self.as_user(STAFF)
        res = self.client.post("/api/beneficiaries", json=self.body)
        self.assertEqual(res.status_code, 403)
        self.assertIn("CSRF", res.get_json()["error"])

    def test_roles(self):
        headers = self.as_user(OFFICIAL)
        items = self.client.get("/api/beneficiaries?per_page=200").get_json()["items"]
        self.assertTrue(items)
        self.assertEqual({b["barangay_name"] for b in items}, {"Poblacion"})
        self.assertEqual(self.client.post("/api/beneficiaries", json=self.body, headers=headers).status_code, 403)

    def test_senior_sees_only_self(self):
        self.as_user(SENIOR)
        data = self.client.get("/api/beneficiaries").get_json()
        self.assertEqual((data["total"], data["items"][0]["osca_id"]), (1, "LNG-00001"))
        other = data["items"][0]["id"] + 1
        self.assertEqual(self.client.get(f"/api/beneficiaries/{other}").status_code, 403)

    def test_bad_query_values(self):
        self.as_user(STAFF)
        self.assertEqual(self.client.get("/api/beneficiaries?page=abc").status_code, 400)
        self.assertEqual(self.client.get("/api/beneficiaries?status=rich").status_code, 400)


class TestClaimApi(ApiTestCase):
    def target(self):
        conn = open_db(self.app)
        row = conn.execute(
            "SELECT s.id AS schedule_id, bf.osca_id FROM payout_schedules s JOIN beneficiaries bf "
            "ON bf.barangay_code = s.barangay_code WHERE s.status = 'open' AND bf.status = 'eligible' AND bf.payout_method = 'cash' AND NOT EXISTS "
            "(SELECT 1 FROM claims c WHERE c.beneficiary_id = bf.id AND c.period = s.period) LIMIT 1").fetchone()
        conn.close()
        return dict(row)

    def test_claim_then_duplicate_409(self):
        headers = self.as_user(STAFF)
        t = self.target()
        res = self.client.post("/api/claims", json=t, headers=headers)
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["amount"], 3000)
        res = self.client.post("/api/claims", json=t, headers=headers)
        self.assertEqual(res.status_code, 409)
        self.assertIn("Duplicate claim blocked", res.get_json()["error"])

    def test_claim_needs_schedule(self):
        headers = self.as_user(STAFF)
        self.assertEqual(self.client.post("/api/claims", json={"osca_id": "LNG-00001"}, headers=headers).status_code, 400)

    def test_unclaimed_and_void(self):
        headers = self.as_user(STAFF)
        t = self.target()
        before = self.client.get(f"/api/schedules/{t['schedule_id']}/unclaimed").get_json()["count"]
        claim = self.client.post("/api/claims", json=t, headers=headers).get_json()
        after = self.client.get(f"/api/schedules/{t['schedule_id']}/unclaimed").get_json()["count"]
        self.assertEqual(after, before - 1)
        self.assertEqual(self.client.delete(f"/api/claims/{claim['id']}", headers=headers).status_code, 204)

    def test_senior_cannot_list_claims(self):
        self.as_user(SENIOR)
        self.assertEqual(self.client.get("/api/claims").status_code, 403)


class TestOtherEndpoints(ApiTestCase):
    def test_schedules_reports_holidays(self):
        self.as_user(STAFF)
        self.assertEqual(len(self.client.get("/api/schedules?period=2026-Q4").get_json()["items"]), 32)
        summary = self.client.get("/api/reports/summary?period=2026-Q3").get_json()
        self.assertEqual(summary["period"], "2026-Q3")
        csv = self.client.get("/api/reports/summary.csv?period=2026-Q3")
        self.assertEqual(csv.mimetype, "text/csv")
        hol = self.client.get("/api/holidays/2026").get_json()
        self.assertEqual(hol["source"], "fallback")
        self.assertEqual(self.client.get("/api/holidays/1800").status_code, 400)

    def test_schedule_create_and_generate(self):
        headers = self.as_user(STAFF)
        res = self.client.post("/api/schedules/generate", json={"period": "2027-Q2", "start_date": "2027-04-05",
                                                                 "per_day": 4}, headers=headers)
        self.assertEqual((res.status_code, res.get_json()["count"]), (201, 32))
        res = self.client.post("/api/schedules", json={"barangay_code": "015522028", "period": "2027-Q2",
                                                       "payout_date": "2027-04-05", "venue": "Hall"}, headers=headers)
        self.assertEqual(res.status_code, 409)

    def test_pipeline_upload(self):
        headers = self.as_user(STAFF)
        with open("data/raw/new_registrations_dec2026.csv", "rb") as fh:
            data = {"file": (io.BytesIO(fh.read()), "new.csv")}
        res = self.client.post("/api/pipeline/run", data=data, headers=headers, content_type="multipart/form-data")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["rejected"], 4)
        latest = self.client.get("/api/pipeline/runs/latest").get_json()
        self.assertEqual(len(latest["stages"]), 6)
        bad = self.client.post("/api/pipeline/run", data={"file": (io.BytesIO(b"x"), "x.txt")}, headers=headers,
                               content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)

    def test_users_api_new_user_can_log_in(self):
        headers = self.as_user(STAFF)
        res = self.client.post("/api/users", json={"username": "panel.test", "full_name": "Panel Tester",
                                                    "role": "official", "barangay_code": "015522001",
                                                    "password": "Panel2026"}, headers=headers)
        self.assertEqual(res.status_code, 201)
        other = self.app.test_client()
        self.assertEqual(login(other, "panel.test", "Panel2026") is not None, True)
        items = other.get("/api/beneficiaries?per_page=200").get_json()["items"]
        self.assertEqual({b["barangay_name"] for b in items}, {"Aliwekwek"})

    def test_unknown_api_route_is_json_404(self):
        res = self.client.get("/api/nothing")
        self.assertEqual(res.status_code, 404)
        self.assertIn("error", res.get_json())


if __name__ == "__main__":
    unittest.main()
