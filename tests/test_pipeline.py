"""Each pipeline stage: a positive, a negative and a boundary case."""
import os
import unittest

from testing import BARANGAYS, CSV_HEADER, GOOD_ROW, make_app, make_context, open_db
from config import BASE_DIR
from core.exceptions import PipelineError, StageFailedError, ValidationError
from pipeline.acquire import AcquireStage, read_csv_text
from pipeline.base import PipelineStage
from pipeline.clean import CleanStage, clean_name, clean_record, normalize_contact
from pipeline.process import ProcessStage
from pipeline.run import run_pipeline
from pipeline.serve import ServeStage
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage, barangay_lookup, validate_row
from services.psgc import PSGCService


class StageTestCase(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.conn = open_db(self.app)
        self.ctx = make_context(self.app, self.conn)

    def tearDown(self):
        self.conn.close()

    def row(self, **changes):
        return dict(GOOD_ROW, **changes)


class TestAcquire(StageTestCase):
    def test_reads_rows_and_numbers_lines(self):
        rows = read_csv_text(CSV_HEADER + "LNG-1,A,B,,M,1950-01-01,Poblacion,,,0,no\n")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["_row"], 2)

    def test_missing_columns_fail(self):
        with self.assertRaises(PipelineError):
            read_csv_text("osca_id,last_name\nLNG-1,A\n")

    def test_boundary_header_only_and_blank_lines(self):
        self.assertEqual(read_csv_text(CSV_HEADER), [])
        self.assertEqual(len(read_csv_text(CSV_HEADER + "\n,,,,,,,,,,\nLNG-1,A,B,,M,1950-01-01,Poblacion,,,0,no\n")), 1)

    def test_stage_loads_psgc_barangays_offline(self):
        psgc = PSGCService(self.app.config["CACHE_DIR"], use_live=False)
        ctx = make_context(self.app, self.conn, barangays={})
        ctx.barangays = {}
        rows, result = AcquireStage(text=CSV_HEADER, psgc=psgc).execute(ctx, [])
        self.assertEqual(len(ctx.barangays), 32)
        self.assertEqual(ctx.barangay_source, "fallback")
        self.assertEqual(result.status, "done")

    def test_missing_file_raises_stage_failed(self):
        with self.assertRaises(StageFailedError):
            AcquireStage(path="nope.csv").execute(self.ctx, [])


class TestValidate(StageTestCase):
    def test_good_row_passes(self):
        out, _ = ValidateStage().execute(self.ctx, [self.row()])
        self.assertEqual(len(out), 1)

    def test_bad_rows_are_rejected_with_reasons(self):
        bad = [self.row(first_name=""), self.row(sex="X"), self.row(birthdate="2099-01-01"),
               self.row(barangay="Bonuan"), self.row(monthly_income="abc"), self.row(osca_id="12345"),
               self.row(has_other_pension="maybe"), self.row(contact_no="12345")]
        out, result = ValidateStage().execute(self.ctx, bad)
        self.assertEqual(out, [])
        self.assertEqual(result.errors, len(bad))
        self.assertIn("First name is required", self.ctx.rejects[0].reason)

    def test_boundary_age_120_ok_121_rejected(self):
        lookup = barangay_lookup(BARANGAYS)
        validate_row(self.row(birthdate="1906-12-08"), lookup, self.ctx.today)
        with self.assertRaises(ValidationError):
            validate_row(self.row(birthdate="1905-12-07"), lookup, self.ctx.today)

    def test_optional_fields_may_be_blank(self):
        validate_row(self.row(contact_no="", monthly_income="", has_other_pension="", middle_name=""),
                     barangay_lookup(BARANGAYS), self.ctx.today)


class TestClean(StageTestCase):
    def test_formats_fields(self):
        record = clean_record(self.row(), barangay_lookup(BARANGAYS))
        self.assertEqual(record["osca_id"], "LNG-00500")
        self.assertEqual(record["last_name"], "Dela Cruz")
        self.assertEqual(record["birthdate"], "1950-03-14")
        self.assertEqual(record["contact_no"], "09171234567")
        self.assertEqual(record["barangay_code"], "015522028")
        self.assertEqual(record["monthly_income"], 1200.0)

    def test_name_and_phone_helpers(self):
        self.assertEqual(clean_name("  maria   del-pilar "), "Maria Del-Pilar")
        self.assertEqual(normalize_contact("9171234567"), "09171234567")
        self.assertEqual(normalize_contact(""), "")

    def test_duplicates_in_file_are_dropped(self):
        rows = [self.row(), self.row(_row=3), self.row(_row=4, osca_id="LNG-00501")]
        out, result = CleanStage().execute(self.ctx, rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(result.errors, 2)

    def test_existing_osca_becomes_update_and_same_person_other_id_is_rejected(self):
        existing = dict(self.conn.execute("SELECT * FROM beneficiaries LIMIT 1").fetchone())
        name = self.conn.execute("SELECT name FROM barangays WHERE code = ?", (existing["barangay_code"],)).fetchone()[0]
        self.ctx.barangays[existing["barangay_code"]] = name
        same = self.row(osca_id=existing["osca_id"], last_name=existing["last_name"],
                        first_name=existing["first_name"], birthdate=existing["birthdate"], barangay=name)
        out, _ = CleanStage().execute(self.ctx, [same])
        self.assertEqual([r["_action"] for r in out], ["update"])
        out, _ = CleanStage().execute(self.ctx, [dict(same, osca_id="LNG-07777", _row=9)])
        self.assertEqual(out, [])
        self.assertIn(f"Already registered under OSCA ID {existing['osca_id']}", self.ctx.rejects[0].reason)


class TestProcess(StageTestCase):
    def clean(self, **changes):
        record = clean_record(self.row(**changes), barangay_lookup(BARANGAYS))
        record["_action"] = "insert"
        return record

    def test_eligible_senior(self):
        out, _ = ProcessStage().execute(self.ctx, [self.clean()])
        self.assertEqual(out[0]["status"], "eligible")
        self.assertEqual(out[0]["age"], 76)

    def test_ineligible_with_reason(self):
        out, _ = ProcessStage().execute(self.ctx, [self.clean(has_other_pension="yes")])
        self.assertEqual(out[0]["status"], "ineligible")
        self.assertIn("pension", out[0]["status_reason"])

    def test_boundary_turns_60_today(self):
        out, _ = ProcessStage().execute(self.ctx, [self.clean(birthdate="1966-12-08"), self.clean(birthdate="1966-12-09")])
        self.assertEqual([r["status"] for r in out], ["eligible", "ineligible"])


class TestStore(StageTestCase):
    def processed(self, **changes):
        out, _ = ProcessStage().execute(self.ctx, [dict(clean_record(dict(GOOD_ROW, **changes), barangay_lookup(BARANGAYS)),
                                                        _action="insert")])
        return out[0]

    def test_inserts_record(self):
        StoreStage().execute(self.ctx, [self.processed()])
        row = self.conn.execute("SELECT * FROM beneficiaries WHERE osca_id = 'LNG-00500'").fetchone()
        self.assertEqual(row["status"], "eligible")

    def test_failure_rolls_back_everything(self):
        good = self.processed()
        bad = dict(self.processed(osca_id="LNG-00501"), barangay_code="999999999")  # breaks the foreign key
        with self.assertRaises(Exception):
            StoreStage().run(self.ctx, [good, bad])
        self.assertIsNone(self.conn.execute("SELECT 1 FROM beneficiaries WHERE osca_id = 'LNG-00500'").fetchone())

    def test_boundary_empty_list(self):
        out, result = StoreStage().execute(self.ctx, [])
        self.assertEqual((out, result.status), ([], "done"))


class TestServe(StageTestCase):
    def test_writes_clean_and_reject_files(self):
        self.ctx.run_id = 99
        out, _ = ServeStage(self.app.config["PROCESSED_DIR"]).execute(self.ctx, [{"osca_id": "LNG-1", "status": "eligible"}])
        path = os.path.join(self.app.config["PROCESSED_DIR"], "masterlist_run_99.csv")
        with open(path, encoding="utf-8") as fh:
            self.assertIn("LNG-1", fh.read())

    def test_boundary_zero_records_writes_header(self):
        self.ctx.run_id = 100
        ServeStage(self.app.config["PROCESSED_DIR"]).execute(self.ctx, [])
        with open(os.path.join(self.app.config["PROCESSED_DIR"], "masterlist_run_100.csv"), encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), 1)

    def test_unwritable_folder_fails_stage(self):
        blocker = os.path.join(self.app.test_folder, "file-not-folder")
        open(blocker, "w").close()
        with self.assertRaises(StageFailedError):
            ServeStage(blocker).execute(self.ctx, [])


class TestBaseAndRunner(StageTestCase):
    def test_base_stage_is_abstract(self):
        with self.assertRaises(NotImplementedError):
            PipelineStage().run(self.ctx, [])

    def test_full_run_on_sample_file(self):
        summary = run_pipeline(self.conn, self.app.config,
                               path=str(BASE_DIR / "data" / "raw" / "new_registrations_dec2026.csv"))
        self.assertEqual(summary["status"], "done")
        self.assertEqual([s["name"] for s in summary["stages"]],
                         ["Acquire", "Validate", "Clean", "Process", "Store", "Serve"])
        self.assertEqual(summary["records_in"], 24)
        self.assertEqual(summary["rejected"], 4)
        logged = self.conn.execute("SELECT COUNT(*) FROM pipeline_stage_logs WHERE run_id = ?",
                                   (summary["run_id"],)).fetchone()[0]
        self.assertEqual(logged, 6)

    def test_failed_run_marks_later_stages_skipped(self):
        summary = run_pipeline(self.conn, self.app.config, text="bad,header\n1,2\n", source_label="bad.csv")
        self.assertEqual(summary["status"], "failed")
        self.assertEqual([s["status"] for s in summary["stages"]],
                         ["failed", "skipped", "skipped", "skipped", "skipped", "skipped"])


if __name__ == "__main__":
    unittest.main()
