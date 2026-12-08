"""Runs the pipeline stages in order and logs each run.

Command line:  python -m pipeline.run [path/to/masterlist.csv]
With no path, it asks for one (input()) and defaults to the sample file."""
import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from config import BASE_DIR, Config
from core.exceptions import PipelineError, StageFailedError
from db import connect, init_schema
from pipeline.acquire import AcquireStage
from pipeline.base import PipelineContext, StageResult
from pipeline.clean import CleanStage
from pipeline.process import ProcessStage
from pipeline.serve import ServeStage
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage
from services.psgc import PSGCService

DEFAULT_SAMPLE = BASE_DIR / "data" / "raw" / "new_registrations_dec2026.csv"
STAGE_NAMES = ("Acquire", "Validate", "Clean", "Process", "Store", "Serve")


def build_stages(config, path=None, text=None) -> list:
    psgc = PSGCService(config["CACHE_DIR"], config["EXTERNAL_API_TIMEOUT"],
                       config["USE_LIVE_APIS"])
    return [
        AcquireStage(path=path, text=text, psgc=psgc),
        ValidateStage(),
        CleanStage(),
        ProcessStage(),
        StoreStage(),
        ServeStage(config["PROCESSED_DIR"]),
    ]


def _write_log_line(config, line: str) -> None:
    log_dir = Path(config["LOG_DIR"])
    log_dir.mkdir(parents=True, exist_ok=True)
    with (log_dir / "pipeline.log").open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_pipeline(conn, config, *, path=None, text=None, source_label="",
                 triggered_by="cli", today: date | None = None) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    label = source_label or (Path(path).name if path else "upload.csv")
    cur = conn.execute(
        "INSERT INTO pipeline_runs (source, started_at, status, triggered_by) VALUES (?, ?, 'running', ?)",
        (label, now, triggered_by))
    conn.commit()
    run_id = cur.lastrowid
    ctx = PipelineContext(conn=conn, config=config, source_label=label,
                          today=today or date.today(), run_id=run_id)

    status, error = "done", ""
    records: list = []
    try:
        stages = build_stages(config, path=path, text=text)
        for stage in stages:
            records, _result = stage.execute(ctx, records)
    except StageFailedError as exc:
        status, error = "failed", exc.message
    except PipelineError as exc:
        status, error = "failed", exc.message
    finally:
        results = ctx.info.get("results", [])
        done_names = {r.name for r in results}
        for order, name in enumerate(STAGE_NAMES, start=1):
            if name not in done_names:
                results.append(StageResult(order=order, name=name, status="skipped",
                                           message="Not run because an earlier stage failed"))
        conn.executemany(
            "INSERT INTO pipeline_stage_logs (run_id, stage_order, stage_name, status, records_in, "
            "records_out, errors, duration_ms, message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(run_id, r.order, r.name, r.status, r.records_in, r.records_out, r.errors,
              r.duration_ms, r.message) for r in results])
        conn.executemany(
            "INSERT INTO pipeline_rejects (run_id, stage, row_number, osca_id, reason) VALUES (?, ?, ?, ?, ?)",
            [(run_id, r.stage, r.row_number, r.osca_id, r.reason) for r in ctx.rejects])
        acquired = next((r.records_out for r in results if r.name == "Acquire"), 0)
        conn.execute(
            "UPDATE pipeline_runs SET finished_at = ?, status = ?, records_in = ?, records_out = ?, "
            "rejected = ? WHERE id = ?",
            (datetime.now().isoformat(timespec="seconds"), status, acquired,
             len(records) if status == "done" else 0, len(ctx.rejects), run_id))
        conn.commit()
        _write_log_line(config, f"{now} run={run_id} source={label} status={status} "
                                f"in={acquired} out={len(records)} rejected={len(ctx.rejects)} {error}")

    return {
        "run_id": run_id, "status": status, "error": error, "source": label,
        "records_in": acquired, "records_out": len(records) if status == "done" else 0,
        "rejected": len(ctx.rejects),
        "stages": [r.__dict__ for r in sorted(results, key=lambda r: r.order)],
        "rejects": [r.__dict__ for r in ctx.rejects],
    }


def config_dict() -> dict:
    return {k: getattr(Config, k) for k in dir(Config) if k.isupper()}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the masterlist processing pipeline")
    parser.add_argument("csv", nargs="?", help="CSV file to import")
    args = parser.parse_args(argv)
    path = args.csv
    if not path:
        if sys.stdin.isatty():
            answer = input(f"CSV file to import [{DEFAULT_SAMPLE.relative_to(BASE_DIR)}]: ").strip()
            path = answer or str(DEFAULT_SAMPLE)
        else:
            path = str(DEFAULT_SAMPLE)

    config = config_dict()
    conn = connect(config["DATABASE"])
    init_schema(conn)
    summary = run_pipeline(conn, config, path=path, triggered_by="cli")
    conn.close()

    print(f"\nPipeline run #{summary['run_id']} on {summary['source']}: {summary['status'].upper()}")
    print(f"{'#':<3}{'Stage':<10}{'Status':<9}{'In':>5}{'Out':>5}{'Err':>5}{'ms':>9}  Message")
    for s in summary["stages"]:
        print(f"{s['order']:<3}{s['name']:<10}{s['status']:<9}{s['records_in']:>5}"
              f"{s['records_out']:>5}{s['errors']:>5}{s['duration_ms']:>9.1f}  {s['message']}")
    if summary["rejects"]:
        print("\nRejected rows:")
        for r in summary["rejects"]:
            print(f"  row {r['row_number']:>3} {r['osca_id'] or '-':<12} [{r['stage']}] {r['reason']}")
    if summary["error"]:
        print(f"\nError: {summary['error']}")
    return 0 if summary["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
