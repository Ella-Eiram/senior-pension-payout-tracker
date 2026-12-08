"""Generates the made-up sample masterlists in data/raw/ (no real people).

    python -m scripts.make_sample_data

The output is deterministic (fixed random seed), so the committed CSV files
can be regenerated exactly. Rows are deliberately messy (mixed date formats,
capitals, extra spaces, phone formats) and a few are invalid, so the
pipeline's Validate and Clean stages have real work to show."""
import csv
import json
import random
from datetime import date, timedelta

from config import BASE_DIR

RAW = BASE_DIR / "data" / "raw"
COLUMNS = ("osca_id", "last_name", "first_name", "middle_name", "sex", "birthdate", "barangay",
           "address", "contact_no", "monthly_income", "has_other_pension")
SURNAMES = ("Abalos", "Aquino", "Bautista", "Caballero", "Castillo", "De Guzman", "Dela Cruz",
            "Domingo", "Espiritu", "Fernandez", "Garcia", "Gonzales", "Ignacio", "Lopez", "Manalo",
            "Mendoza", "Navarro", "Ocampo", "Pascual", "Perez", "Quinto", "Ramos", "Reyes", "Rosario",
            "Santos", "Soriano", "Tolentino", "Valdez", "Villanueva", "Zamora", "Cabrera", "Mangaoang",
            "Datuin", "Fabia", "Galvez", "Rivera", "Sison", "Tamayo", "Untalan", "Velasco")
MALE = ("Antonio", "Benigno", "Carlos", "Domingo", "Eduardo", "Felipe", "Gregorio", "Honorio",
        "Isidro", "Jose", "Leonardo", "Mariano", "Nestor", "Orlando", "Pedro", "Ricardo", "Santiago",
        "Teodoro", "Vicente", "Rogelio")
FEMALE = ("Adelaida", "Beatriz", "Carmelita", "Dolores", "Erlinda", "Felicidad", "Gloria", "Herminia",
          "Imelda", "Josefina", "Leticia", "Milagros", "Natividad", "Perla", "Remedios", "Rosalinda",
          "Teresita", "Virginia", "Zenaida", "Corazon")
DATE_STYLES = ("%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y", "%B %d, %Y")


def barangays() -> list[dict]:
    with (RAW / "barangays_lingayen.json").open(encoding="utf-8") as fh:
        return json.load(fh)["barangays"]


def person(rng: random.Random, osca: str, brgy: str, today: date, min_age=60, max_age=94) -> dict:
    sex = rng.choice("MF")
    age_days = rng.randint(min_age * 365 + 20, max_age * 365)
    born = today - timedelta(days=age_days)
    last = rng.choice(SURNAMES)
    first = rng.choice(MALE if sex == "M" else FEMALE)
    middle = rng.choice(SURNAMES)
    mobile = f"9{rng.randint(10, 99)}{rng.randint(1000000, 9999999)}"
    contact = rng.choice((f"0{mobile}", f"+63 {mobile[:3]} {mobile[3:6]} {mobile[6:]}",
                          f"0{mobile[:3]}-{mobile[3:6]}-{mobile[6:]}", ""))
    style = rng.choice(DATE_STYLES)
    return {
        "osca_id": osca if rng.random() > 0.15 else osca.lower(),
        "last_name": last.upper() if rng.random() < 0.3 else last,
        "first_name": f"  {first} " if rng.random() < 0.2 else first,
        "middle_name": middle,
        "sex": rng.choice((sex, sex.lower(), "Male" if sex == "M" else "Female")),
        "birthdate": born.strftime(style),
        "barangay": brgy if rng.random() > 0.2 else brgy.upper(),
        "address": f"Purok {rng.randint(1, 7)}, {brgy}",
        "contact_no": contact,
        "monthly_income": rng.choice(("0", "0", "", "500", "1,200", "2500", "PHP 1500")),
        "has_other_pension": rng.choice(("no", "No", "N", "")),
    }


def masterlist(rng, today) -> list[dict]:
    rows = []
    serial = 1
    for brgy in barangays():
        for _ in range(3):
            rows.append(person(rng, f"LNG-{serial:05d}", brgy["name"], today))
            serial += 1
    # not eligible (kept, with reasons): too young, other pension, income above limit
    rows[4]["birthdate"] = (today - timedelta(days=58 * 365 + 40)).isoformat()
    rows[11]["has_other_pension"] = "yes"
    rows[19]["has_other_pension"] = "Y"
    rows[27]["monthly_income"] = "8,500"
    rows[40]["monthly_income"] = "12000"
    rows[63]["birthdate"] = (today - timedelta(days=59 * 365 + 100)).isoformat()
    # rejected by Validate
    bad = [dict(rows[0], osca_id="LNG-09001", first_name=""),
           dict(rows[1], osca_id="LNG-09002", birthdate="2031-02-14"),
           dict(rows[2], osca_id="LNG-09003", barangay="Bonuan Gueset"),
           dict(rows[3], osca_id="LNG-09004", sex="X")]
    # rejected by Clean (duplicates)
    dupes = [dict(rows[7]), dict(rows[15], osca_id="LNG-09005")]
    return rows + bad + dupes


def new_registrations(rng, today, existing: list[dict]) -> list[dict]:
    brgys = barangays()
    rows = [person(rng, f"LNG-{100 + i:05d}", rng.choice(brgys)["name"], today) for i in range(18)]
    update_a = dict(existing[5], contact_no="0917-555-0142", address="Purok 2 (moved), " + existing[5]["barangay"])
    update_b = dict(existing[30], monthly_income="4,000")          # now above the limit
    bad = [dict(rows[0], osca_id="LNG-00140", birthdate="31/02/1950"),
           dict(rows[1], osca_id="LNG-00141", monthly_income="-200"),
           dict(rows[2]),                                            # duplicate row in the same file
           dict(existing[9], osca_id="LNG-00142")]                  # same person, different OSCA ID
    return rows + [update_a, update_b] + bad


def write(path, rows) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    today = date(2026, 12, 1)   # fixed so the files never change
    rng = random.Random(2026)
    base = masterlist(rng, today)
    write(RAW / "beneficiaries_masterlist.csv", base)
    write(RAW / "new_registrations_dec2026.csv", new_registrations(rng, today, base))
    print(f"Wrote {len(base)} rows to beneficiaries_masterlist.csv")


if __name__ == "__main__":
    main()
