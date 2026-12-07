"""Stage 6 - Serve: write the cleaned masterlist and the rejects list as CSV
files for download. The same data is served by the REST API
(/api/beneficiaries, /api/pipeline/runs/latest) and the Pipeline page."""
import csv
from pathlib import Path

from pipeline.base import PipelineStage

OUTPUT_FIELDS = ("osca_id", "last_name", "first_name", "middle_name", "sex", "birthdate",
                 "age", "barangay_code", "contact_no", "monthly_income",
                 "has_other_pension", "status", "status_reason")


class ServeStage(PipelineStage):
    name = "Serve"
    order = 6

    def __init__(self, output_dir: str):
        self.output_dir = Path(output_dir)

    def run(self, ctx, records):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        tag = ctx.run_id or "manual"
        clean_path = self.output_dir / f"masterlist_run_{tag}.csv"
        with clean_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=OUTPUT_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)
        reject_path = self.output_dir / f"rejects_run_{tag}.csv"
        with reject_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(("row", "osca_id", "stage", "reason"))
            for r in ctx.rejects:
                writer.writerow((r.row_number, r.osca_id, r.stage, r.reason))
        ctx.info["outputs"] = [clean_path.name, reject_path.name]
        return records

    def summary(self, ctx, records_out):
        return "Wrote " + " and ".join(ctx.info.get("outputs", []))
