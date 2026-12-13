"""Application settings. Values come from environment variables (.env locally,
the platform dashboard on Render). Nothing secret is hard-coded here."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY") or "dev-only-not-for-production"
    # "or": an empty DATABASE_PATH= line in .env must fall back to the default file
    DATABASE = os.getenv("DATABASE_PATH") or str(BASE_DIR / "instance" / "pensyon.db")

    # Local government unit served by this deployment (PSGC code from PSA).
    PSGC_MUNICIPALITY_CODE = os.getenv("PSGC_MUNICIPALITY_CODE", "015522000")
    MUNICIPALITY_NAME = os.getenv("MUNICIPALITY_NAME", "Lingayen, Pangasinan")

    # Social pension policy values. RA 11916 sets the monthly social pension;
    # the LGU sets the indigency income limit. Both are configurable.
    MONTHLY_PENSION = int(os.getenv("MONTHLY_PENSION", "1000"))
    MONTHS_PER_PERIOD = 3          # payouts are released every quarter
    MIN_AGE = 60
    INDIGENCY_INCOME_LIMIT = float(os.getenv("INDIGENCY_INCOME_LIMIT", "3000"))

    EXTERNAL_API_TIMEOUT = float(os.getenv("EXTERNAL_API_TIMEOUT", "5"))
    CACHE_DIR = os.getenv("CACHE_DIR") or str(BASE_DIR / "data" / "cache")
    PROCESSED_DIR = str(BASE_DIR / "data" / "processed")
    LOG_DIR = str(BASE_DIR / "logs")
    AUTO_SEED = _bool("AUTO_SEED", "1")
    USE_LIVE_APIS = _bool("USE_LIVE_APIS", "1")

    # Optional e-mail copy of staff replies (off unless MAIL_SERVER is set).
    MAIL_SERVER = os.getenv("MAIL_SERVER", "")
    MAIL_PORT = int(os.getenv("MAIL_PORT") or "587")
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_FROM = os.getenv("MAIL_FROM", "")

    PASSWORD_METHOD = "pbkdf2:sha256:200000"
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024   # 2 MB upload limit for CSV imports
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    TESTING = False


def pension_per_period(config) -> int:
    """Amount released per quarterly payout, e.g. 1,000 x 3 = 3,000."""
    return int(config["MONTHLY_PENSION"]) * int(config["MONTHS_PER_PERIOD"])
