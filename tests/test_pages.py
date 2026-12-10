"""HTML pages: login, role-based access, forms and CSRF."""
import re
import unittest

from werkzeug.datastructures import MultiDict

from testing import OFFICIAL, SENIOR, STAFF, make_app


class PageTestCase(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.client = self.app.test_client()

    def form_login(self, username, password):
        return self.client.post("/login", data={"username": username, "password": password})

    def token(self, path="/"):
        html = self.client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


class TestPages(PageTestCase):
    def test_redirects_to_login(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

    def test_wrong_password_shows_message(self):
        res = self.form_login("staff01", "bad")
        self.assertEqual(res.status_code, 401)
        self.assertIn("Wrong username or password", res.get_data(as_text=True))

    def test_each_role_gets_its_dashboard(self):
        for (user, pw), text in ((STAFF, "Payout dashboard"), (OFFICIAL, "Barangay Poblacion"), (SENIOR, "Your next payout")):
            client = self.app.test_client()
            client.post("/login", data={"username": user, "password": pw})
            self.assertIn(text, client.get("/").get_data(as_text=True))

    def test_staff_pages_load(self):
        self.form_login(*STAFF)
        for path in ("/beneficiaries", "/beneficiaries/new", "/schedules", "/schedules/generate", "/claims",
                     "/reports", "/import", "/pipeline", "/users", "/users/new", "/compare"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_role_limits(self):
        self.form_login(*SENIOR)
        for path in ("/beneficiaries", "/users", "/pipeline"):
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_public_docs_pages(self):
        res = self.client.get("/architecture")
        self.assertEqual(res.status_code, 200)
        res.close()
        self.assertEqual(self.client.get("/compare").status_code, 200)


class TestForms(PageTestCase):
    def test_create_user_then_log_in_as_them(self):
        self.form_login(*STAFF)
        token = self.token("/users/new")
        res = self.client.post("/users/new", data={"csrf_token": token, "role": "staff", "username": "live.demo",
                                                   "full_name": "Live Demo", "password": "Demo2026x", "is_active": "on"})
        self.assertEqual(res.status_code, 302)
        fresh = self.app.test_client()
        res = fresh.post("/login", data={"username": "live.demo", "password": "Demo2026x"})
        self.assertEqual(res.status_code, 302)
        self.assertIn("Payout dashboard", fresh.get("/").get_data(as_text=True))

    def test_beneficiary_form_shows_field_error(self):
        self.form_login(*STAFF)
        token = self.token("/beneficiaries/new")
        res = self.client.post("/beneficiaries/new", data={"csrf_token": token, "osca_id": "LNG-08200",
                                                           "last_name": "Cruz", "first_name": "Ana", "sex": "F",
                                                           "birthdate": "2090-01-01", "barangay_code": "015522028"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Birthdate is in the future", res.get_data(as_text=True))

    def test_form_post_without_csrf_is_rejected(self):
        self.form_login(*STAFF)
        res = self.client.post("/beneficiaries/new", data={"osca_id": "LNG-08201"})
        self.assertEqual(res.status_code, 400)

    def test_checkbox_other_pension_is_saved(self):
        self.form_login(*STAFF)
        token = self.token("/beneficiaries/new")
        res = self.client.post("/beneficiaries/new", data=MultiDict([
            ("csrf_token", token), ("osca_id", "LNG-08202"), ("last_name", "Cruz"), ("first_name", "Lito"), ("sex", "M"),
            ("birthdate", "1950-01-01"), ("barangay_code", "015522028"), ("has_other_pension", "yes"),
            ("has_other_pension", "no")]))
        self.assertEqual(res.status_code, 302)
        page = self.client.get(res.headers["Location"]).get_data(as_text=True)
        self.assertIn("Already receives another pension", page)


if __name__ == "__main__":
    unittest.main()
