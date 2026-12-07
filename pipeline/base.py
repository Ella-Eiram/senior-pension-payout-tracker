"""Shared pipeline pieces: the context passed between stages, the result of
one stage, and the PipelineStage base class every stage inherits from."""
import time
from dataclasses import dataclass, field
from datetime import date

from core.exceptions import PensionError, StageFailedError


@dataclass
class StageResult:
    order: int
    name: str
    status: str = "done"          # done | failed | skipped
    records_in: int = 0
    records_out: int = 0
    errors: int = 0
    duration_ms: float = 0.0
    message: str = ""


@dataclass
class Reject:
    stage: str
    row_number: int
    osca_id: str
    reason: str


@dataclass
class PipelineContext:
    conn: object
    config: dict
    source_label: str
    today: date = field(default_factory=date.today)
    run_id: int | None = None
    barangays: dict = field(default_factory=dict)      # code -> name
    barangay_source: str = ""
    rejects: list = field(default_factory=list)
    info: dict = field(default_factory=dict)

    def reject(self, stage: str, row: dict, reason: str) -> None:
        self.rejects.append(Reject(stage, row.get("_row", 0),
                                   str(row.get("osca_id", "")).strip(), reason))


class PipelineStage:
    """Base class. Subclasses override run(); execute() adds timing, counting
    and error handling so every stage logs the same way."""

    name = "Stage"
    order = 0

    def run(self, ctx: PipelineContext, records: list[dict]) -> list[dict]:
        raise NotImplementedError

    def summary(self, ctx: PipelineContext, records_out: list[dict]) -> str:
        return ""

    def execute(self, ctx: PipelineContext, records: list[dict]) -> tuple[list[dict], StageResult]:
        result = StageResult(order=self.order, name=self.name, records_in=len(records))
        rejects_before = len(ctx.rejects)
        started = time.perf_counter()
        output = records
        try:
            output = self.run(ctx, records)
        except PensionError as exc:
            result.status = "failed"
            result.message = exc.message
            raise StageFailedError(self.name, exc.message) from exc
        except (OSError, ValueError, KeyError) as exc:
            result.status = "failed"
            result.message = str(exc)
            raise StageFailedError(self.name, str(exc)) from exc
        else:
            result.records_out = len(output)
            result.message = self.summary(ctx, output)
        finally:
            result.errors = len(ctx.rejects) - rejects_before
            result.duration_ms = round((time.perf_counter() - started) * 1000, 2)
            ctx.info.setdefault("results", []).append(result)
        return output, result
