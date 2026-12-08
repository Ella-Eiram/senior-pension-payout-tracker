"""Stage 4 - Process: turn each cleaned row into a Beneficiary object and
apply the eligibility rules (business logic)."""
from datetime import date

from models.beneficiary import Beneficiary
from pipeline.base import PipelineStage
from services.eligibility import build_checker


def to_beneficiary(record: dict) -> Beneficiary:
    return Beneficiary(
        osca_id=record["osca_id"], last_name=record["last_name"],
        first_name=record["first_name"], middle_name=record["middle_name"],
        birthdate=date.fromisoformat(record["birthdate"]), sex=record["sex"],
        barangay_code=record["barangay_code"], address=record["address"],
        contact_no=record["contact_no"], monthly_income=record["monthly_income"],
        has_other_pension=record["has_other_pension"],
    )


class ProcessStage(PipelineStage):
    name = "Process"
    order = 4

    def run(self, ctx, records):
        checker = build_checker(ctx.config, set(ctx.barangays))
        inactive = {row["osca_id"] for row in ctx.conn.execute(
            "SELECT osca_id FROM beneficiaries WHERE status = 'inactive'")}
        processed = []
        for record in records:
            person = to_beneficiary(record)
            if person.osca_id in inactive:
                person.mark("inactive", "Kept inactive (set by MSWDO staff)")
            checker.apply(person, ctx.today)
            record = dict(record, status=person.status, status_reason=person.status_reason,
                          age=person.age(ctx.today))
            processed.append(record)
        return processed

    def summary(self, ctx, records_out):
        eligible = sum(1 for r in records_out if r["status"] == "eligible")
        return f"{eligible} eligible, {len(records_out) - eligible} not eligible"
