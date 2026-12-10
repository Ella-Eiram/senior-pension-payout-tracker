"""Stage 5 - Store: save barangays and beneficiaries to SQLite in one
transaction (all rows are saved, or none are)."""
from datetime import datetime

from pipeline.base import PipelineStage

FIELDS = ("last_name", "first_name", "middle_name", "sex", "birthdate", "barangay_code",
          "address", "contact_no", "monthly_income", "has_other_pension", "status",
          "status_reason", "payout_method", "payout_provider", "payout_account")


def sync_barangays(conn, barangays: dict[str, str], municipality: str, source: str) -> int:
    conn.executemany(
        "INSERT INTO barangays (code, name, municipality, source) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(code) DO UPDATE SET name = excluded.name, source = excluded.source",
        [(code, name, municipality, source) for code, name in barangays.items()],
    )
    return len(barangays)


class StoreStage(PipelineStage):
    name = "Store"
    order = 5

    def run(self, ctx, records):
        now = datetime.now().isoformat(timespec="seconds")
        conn = ctx.conn
        try:
            sync_barangays(conn, ctx.barangays, ctx.config["MUNICIPALITY_NAME"],
                           ctx.barangay_source or "database")
            for record in records:
                values = [record[f] for f in FIELDS]
                values[FIELDS.index("has_other_pension")] = int(record["has_other_pension"])
                if record["_action"] == "update":
                    sets = ", ".join(f"{f} = ?" for f in FIELDS)
                    conn.execute(f"UPDATE beneficiaries SET {sets}, updated_at = ? WHERE osca_id = ?",
                                 values + [now, record["osca_id"]])
                else:
                    cols = ", ".join(FIELDS)
                    marks = ", ".join("?" for _ in FIELDS)
                    conn.execute(
                        f"INSERT INTO beneficiaries (osca_id, {cols}, registered_at, updated_at) "
                        f"VALUES (?, {marks}, ?, ?)", [record["osca_id"], *values, now, now])
        except Exception:
            conn.rollback()
            raise
        conn.commit()
        return records

    def summary(self, ctx, records_out):
        return f"Saved {len(records_out)} beneficiaries in one transaction"
