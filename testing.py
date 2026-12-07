"""Test helpers: build an app on a temporary database with the external APIs
switched off, so tests never touch the real database or the internet."""
import os
import shutil
import tempfile

os.environ["PENSYON_SKIP_APP"] = "1"

from app import create_app  # noqa: E402  (env var must be set first)
from db import connect  # noqa: E402
from datetime import date  # noqa: E402

from models.beneficiary import Beneficiary  # noqa: E402
from pipeline.base import PipelineContext  # noqa: E402

_SEEDED_TEMPLATE = None


def _seeded_template() -> str:
    """Seed once per test run, then copy the file for each test (fast)."""
    global _SEEDED_TEMPLATE
    if _SEEDED_TEMPLATE is None:
        folder = tempfile.mkdtemp(prefix="pensyon-seed-")
        path = os.path.join(folder, "seed.db")
        create_app(_overrides(path, folder, auto_seed=True))
        _SEEDED_TEMPLATE = path
    return _SEEDED_TEMPLATE


def _overrides(db_path: str, folder: str, auto_seed: bool) -> dict:
    return {
        "TESTING": True, "DATABASE": db_path, "AUTO_SEED": auto_seed, "USE_LIVE_APIS": False,
        "CACHE_DIR": os.path.join(folder, "cache"), "PROCESSED_DIR": os.path.join(folder, "processed"),
        "LOG_DIR": os.path.join(folder, "logs"), "SECRET_KEY": "test-secret",
    }


def make_app(seeded: bool = True):
    folder = tempfile.mkdtemp(prefix="pensyon-test-")
    path = os.path.join(folder, "test.db")
    if seeded:
        shutil.copy(_seeded_template(), path)
    app = create_app(_overrides(path, folder, auto_seed=False))
    app.test_folder = folder
    return app


def open_db(app):
    return connect(app.config["DATABASE"])


def login(client, username: str, password: str) -> str:
    """Log in through the API and return the CSRF token for later requests."""
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.get_json()
    return res.get_json()["csrf_token"]


STAFF = ("staff01", "Staff@2026")
OFFICIAL = ("brgy.poblacion", "Brgy@2026")
SENIOR = ("lng-00001", "Senior@2026")


# ---------- shared fixtures ----------
GOOD_ROW = {
    "_row": 2, "osca_id": "lng-00500", "last_name": "  DELA  cruz ", "first_name": "juan", "middle_name": "santos",
    "sex": "Male", "birthdate": "March 14, 1950", "barangay": "POBLACION", "address": "Purok 1,  Poblacion",
    "contact_no": "+63 917 123 4567", "monthly_income": "1,200", "has_other_pension": "no",
}
CSV_HEADER = ("osca_id,last_name,first_name,middle_name,sex,birthdate,barangay,address,contact_no,"
              "monthly_income,has_other_pension\n")
BARANGAYS = {"015522028": "Poblacion", "015522001": "Aliwekwek"}


def make_senior(**overrides) -> Beneficiary:
    data = dict(osca_id="LNG-00001", last_name="Santos", first_name="Maria", middle_name="Reyes",
                birthdate=date(1950, 5, 1), sex="F", barangay_code="015522028")
    data.update(overrides)
    return Beneficiary(**data)


def make_context(app, conn, **kwargs) -> PipelineContext:
    ctx = PipelineContext(conn=conn, config=app.config, source_label="test.csv",
                          today=date(2026, 12, 8), run_id=None, **kwargs)
    if not ctx.barangays:
        ctx.barangays = dict(BARANGAYS)
    return ctx
