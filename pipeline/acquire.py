"""Stage 1 - Acquire: read the barangay masterlist CSV and fetch the official
barangay list from the PSGC API (used later for the residency check)."""
import csv
import io
from pathlib import Path

from core.exceptions import PipelineError
from pipeline.base import PipelineStage
from services.psgc import PSGCService

EXPECTED_COLUMNS = (
    "osca_id", "last_name", "first_name", "middle_name", "sex", "birthdate",
    "barangay", "address", "contact_no", "monthly_income", "has_other_pension",
)
MAX_ROWS = 5000


def read_csv_text(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if reader.fieldnames is None:
        raise PipelineError("The CSV file is empty")
    headers = [h.strip().lower() for h in reader.fieldnames]
    missing = [col for col in EXPECTED_COLUMNS if col not in headers]
    if missing:
        raise PipelineError("CSV is missing columns: " + ", ".join(missing))
    reader.fieldnames = headers
    rows = []
    for line_no, row in enumerate(reader, start=2):  # line 1 is the header
        if len(rows) >= MAX_ROWS:
            raise PipelineError(f"CSV has more than {MAX_ROWS} rows; split the file")
        if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
            continue  # skip blank lines
        clean = {k: (v if isinstance(v, str) else "") for k, v in row.items() if k}
        clean["_row"] = line_no
        rows.append(clean)
    return rows


def read_csv_file(path: str | Path) -> list[dict]:
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            return read_csv_text(fh.read())
    except FileNotFoundError as exc:
        raise PipelineError(f"File not found: {path}") from exc
    except UnicodeDecodeError as exc:
        raise PipelineError("File is not UTF-8 text. Save it as CSV UTF-8") from exc


class AcquireStage(PipelineStage):
    name = "Acquire"
    order = 1

    def __init__(self, path: str | Path | None = None, text: str | None = None,
                 psgc: PSGCService | None = None):
        if path is None and text is None:
            raise PipelineError("Give a CSV path or CSV text")
        self.path = path
        self.text = text
        self.psgc = psgc

    def run(self, ctx, records):
        rows = read_csv_text(self.text) if self.text is not None else read_csv_file(self.path)
        if self.psgc is not None:
            items, source = self.psgc.get_barangays(ctx.config["PSGC_MUNICIPALITY_CODE"])
            ctx.barangays = {b["code"]: b["name"] for b in items}
            ctx.barangay_source = source
        if not ctx.barangays:
            raise PipelineError("No barangay list loaded for the residency check")
        return rows

    def summary(self, ctx, records_out):
        return (f"Read {len(records_out)} rows; {len(ctx.barangays)} barangays "
                f"from PSGC ({ctx.barangay_source or 'database'})")
