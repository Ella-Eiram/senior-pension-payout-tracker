"""Loads the sample data (made-up people, hashed passwords).

    python -m scripts.seed           # only if the database is empty
    python -m scripts.seed --reset   # wipe and reload everything

The app also calls seed() at startup when the database is empty, because
Render's free plan has no permanent disk (SQLite resets on redeploy)."""
import argparse
import random
import re
from datetime import date, datetime, time, timedelta

from werkzeug.security import generate_password_hash

from config import BASE_DIR, pension_per_period
from db import connect, init_schema, is_empty
from models.user import StaffUser, User
from pipeline.run import config_dict, run_pipeline
from services.claims import ClaimService
from services.holidays import HolidayService
from services.schedules import generate_schedules

MASTERLIST = BASE_DIR / "data" / "raw" / "beneficiaries_masterlist.csv"
TABLES = ("messages", "pipeline_rejects", "pipeline_stage_logs", "pipeline_runs", "claims", "payout_schedules",
          "users", "beneficiaries", "barangays")
STAFF_NAMES = (
    "Maria Liza Ferrer", "Jonathan Abalos", "Rowena Bautista", "Elmer Castillo", "Gina Datuin",
    "Ramil Espino", "Cecilia Fabro", "Noel Galang", "Hazel Ilagan", "Arnel Junio", "Kristine Lagman",
    "Marvin Macaraeg", "Nora Ordonio", "Paolo Quiambao", "Rachelle Sabado", "Tristan Tamondong",
    "Uriel Velasquez", "Wilma Ybanez", "Zaldy Aguilar", "Bernadette Cruz")
OFFICIAL_FIRST = ("Rodel", "Lorna", "Ernesto", "Marites", "Dante", "Evelyn", "Fernando", "Gemma")
OFFICIAL_LAST = ("Aquino", "Bravo", "Cayabyab", "Dumlao", "Estrada", "Frias", "Gatchalian", "Hufana")
DEMO_PASSWORDS = {"staff": "Staff@2026", "official": "Brgy@2026", "beneficiary": "Senior@2026"}
PERIODS = (
    # period, first payout day, status, share of eligible seniors who claimed
    ("2025-Q1", date(2025, 3, 3), "closed", 0.90),
    ("2025-Q2", date(2025, 6, 2), "closed", 0.88),
    ("2025-Q3", date(2025, 9, 1), "closed", 0.91),
    ("2025-Q4", date(2025, 12, 1), "closed", 0.93),
    ("2026-Q1", date(2026, 3, 2), "closed", 0.89),
    ("2026-Q2", date(2026, 6, 1), "closed", 0.90),
    ("2026-Q3", date(2026, 9, 7), "closed", 0.92),
    ("2026-Q4", date(2026, 12, 1), "open", 0.55),
    ("2027-Q1", date(2027, 3, 1), "scheduled", 0.0),
)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def assign_payout_methods(conn) -> None:
    """Sample preferences: most seniors take cash, some prefer GCash/Maya or a bank."""
    pick = random.Random(7)
    rows = conn.execute("SELECT id, osca_id, contact_no FROM beneficiaries ORDER BY id").fetchall()
    for r in rows:
        roll = pick.random()
        if r["osca_id"] == "LNG-00001" or 0.60 <= roll < 0.85:
            mobile = r["contact_no"] or f"09{pick.randint(100000000, 999999999)}"
            values = ("ewallet", pick.choice(("GCash", "GCash", "Maya")), mobile)
        elif roll >= 0.85:
            values = ("bank", pick.choice(("LANDBANK", "DBP")), f"{pick.randint(10**11, 10**12 - 1)}")
        else:
            values = ("cash", "", "")
        conn.execute("UPDATE beneficiaries SET payout_method = ?, payout_provider = ?, payout_account = ? "
                     "WHERE id = ?", (*values, r["id"]))
    conn.commit()


def reset(conn) -> None:
    for table in TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.commit()
    init_schema(conn)


def _insert_users(conn, config, rows: list[tuple]) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    method = config["PASSWORD_METHOD"]
    conn.executemany(
        "INSERT INTO users (username, password_hash, full_name, role, barangay_code, beneficiary_id, "
        "email, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
        [(u, generate_password_hash(DEMO_PASSWORDS[role], method=method), name, role, brgy, bid, email, now)
         for u, name, role, brgy, bid, email in rows])
    conn.commit()


SAMPLE_MESSAGES = (
    # (senior's OSCA ID or official's username, [(from_office, day, hh:mm, text)], read by staff)
    ("lng-00001", [(False, 2, "09:12", "Good morning po. Natanggap ko na po ang pension sa GCash. Salamat po."),
                   (True, 2, "10:40", "Good morning po, Lola. Salamat sa pag-confirm. Ingat po kayo.")], True),
    ("lng-00004", [(False, 8, "14:05", "Hindi po ako makakapunta sa payout day dahil may check-up ako. "
                                       "Pwede po bang ang anak ko ang kumuha?"),
                   (True, 8, "15:30", "Pwede po. Dalhin lang ng anak ninyo ang authorization letter, "
                                      "ang OSCA ID ninyo at isang valid ID niya."),
                   (False, 9, "08:20", "Salamat po. Sige po.")], True),
    ("lng-00012", [(False, 11, "16:47", "Lumipat na po ako ng bahay sa kabilang barangay. "
                                        "Saan na po ako kukuha ng pension?")], False),
    ("lng-00020", [(True, 5, "11:00", "Magandang araw po. Paalala lang na malapit na ang payout sa "
                                      "inyong barangay. Makikita po ang petsa sa inyong dashboard.")], True),
    ("lng-00033", [(False, 12, "07:55", "Bago na po ang cellphone number ko. Paano po ito "
                                        "mapapalitan sa record ko?")], False),
    ("brgy.libsong-east", [(False, 10, "13:10", "Kulang po ng isang upuan at mesa ang payout area namin. "
                                                "Pwede po bang magpadala ng dagdag na staff sa 15?"),
                           (True, 10, "15:02", "Sige po, dalawang staff ang ipapadala namin.")], True),
    ("brgy.poblacion", [(False, 12, "18:30", "Tatlong senior po ang hindi pa nakakakuha dahil "
                                             "naospital. Pwede po bang i-home visit?")], False),
)


def seed_messages(conn, config) -> int:
    """Sample conversations so the Messages page has something to show."""
    from services.messages import MessageService
    service = MessageService(conn, {})       # no e-mail copies while seeding
    office = StaffUser(id=1, username="staff01", full_name=STAFF_NAMES[0])
    count = 0
    for key, items, read in SAMPLE_MESSAGES:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (key,)).fetchone()
        if row is None:
            continue
        person = User.from_row(row)
        for from_office, day, hhmm, text in items:
            when = datetime(2026, 12, day, int(hhmm[:2]), int(hhmm[3:]))
            if when > datetime.now():
                continue
            service.send(office if from_office else person, person.id, text, now=when)
            count += 1
        conn.execute("UPDATE messages SET read_by_user = 1 WHERE thread_user_id = ?", (person.id,))
        if read:
            conn.execute("UPDATE messages SET read_by_staff = 1 WHERE thread_user_id = ?", (person.id,))
    conn.commit()
    return count


def seed(conn, config, *, log=print) -> dict:
    init_schema(conn)
    rng = random.Random(42)

    summary = run_pipeline(conn, config, path=str(MASTERLIST), triggered_by="seed")
    log(f"Pipeline: {summary['records_out']} beneficiaries stored, {summary['rejected']} rows rejected")
    assign_payout_methods(conn)

    staff = [(f"staff{i:02d}", name, "staff", None, None, f"staff{i:02d}@mswdo-lingayen.example")
             for i, name in enumerate(STAFF_NAMES, start=1)]
    officials = []
    for i, b in enumerate(conn.execute("SELECT code, name FROM barangays ORDER BY name").fetchall()):
        name = f"{OFFICIAL_FIRST[i % 8]} {OFFICIAL_LAST[(i // 8) % 8]}"
        officials.append((f"brgy.{slug(b['name'])}", name, "official", b["code"], None,
                          f"brgy.{slug(b['name'])}@lingayen.example"))
    seniors = [(r["osca_id"].lower(), f"{r['first_name']} {r['last_name']}", "beneficiary", None, r["id"], "")
               for r in conn.execute("SELECT id, osca_id, first_name, last_name FROM beneficiaries ORDER BY id")]
    _insert_users(conn, config, staff + officials + seniors)
    log(f"Users: {len(staff)} staff, {len(officials)} officials, {len(seniors)} beneficiaries")

    holidays, sources = HolidayService(config["CACHE_DIR"], config["EXTERNAL_API_TIMEOUT"],
                                       config["USE_LIVE_APIS"]).holiday_map(2025, 2026, 2027)
    amount = pension_per_period(config)
    for period, start, status, _share in PERIODS:
        generate_schedules(conn, period=period, start_date=start, venue="Barangay Hall, {barangay}",
                           amount=amount, holidays=holidays, per_day=4, status=status)
    log(f"Schedules: {len(PERIODS)} quarters x barangays (holidays from {', '.join(sorted(sources))})")

    # Claims: record them through ClaimService so every payout rule applies.
    staff_user = StaffUser(id=1, username="staff01", full_name=STAFF_NAMES[0])
    service = ClaimService(conn)
    claims = 0
    for period, _start, status, share in PERIODS:
        if share == 0:
            continue
        schedules = conn.execute("SELECT id, barangay_code, payout_date FROM payout_schedules "
                                 "WHERE period = ?", (period,)).fetchall()
        if status == "closed":
            conn.execute("UPDATE payout_schedules SET status = 'open' WHERE period = ?", (period,))
        for s in schedules:
            day = date.fromisoformat(s["payout_date"])
            if day > date.today():
                continue          # payout day has not come yet: nothing claimed
            for b in conn.execute("SELECT id, osca_id, payout_method FROM beneficiaries WHERE barangay_code = ? AND "
                                  "status = 'eligible'", (s["barangay_code"],)).fetchall():
                if rng.random() > share:
                    continue
                rep = rng.random() < 0.15
                when = datetime.combine(day, time(8, 0)) + timedelta(minutes=rng.randint(0, 420))
                if status == "closed" and rng.random() < 0.1:
                    when += timedelta(days=rng.randint(1, 10))   # late claims after payout day
                reference = "" if b["payout_method"] == "cash" else f"REF{rng.randint(10**9, 10**10 - 1)}"
                service.record(staff_user, s["id"], b["osca_id"], reference_no=reference,
                               claimant_type="representative" if rep else "self",
                               representative_name=f"{rng.choice(OFFICIAL_FIRST)} {rng.choice(OFFICIAL_LAST)}"
                               if rep else "", remarks="Authorization letter + valid ID" if rep else "",
                               now=when)
                claims += 1
        if status == "closed":
            conn.execute("UPDATE payout_schedules SET status = 'closed' WHERE period = ?", (period,))
            conn.commit()
    log(f"Claims: {claims}")
    log(f"Messages: {seed_messages(conn, config)}")
    return {"claims": claims, "users": len(staff) + len(officials) + len(seniors)}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Load sample data")
    parser.add_argument("--reset", action="store_true", help="delete all data first")
    args = parser.parse_args(argv)
    config = config_dict()
    conn = connect(config["DATABASE"])
    init_schema(conn)
    if args.reset:
        reset(conn)
    if not is_empty(conn):
        print("Database already has data. Use --reset to reload it.")
        return
    seed(conn, config)
    for table in TABLES[::-1]:
        print(f"  {table:<22}{conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]:>5}")
    conn.close()


if __name__ == "__main__":
    main()
