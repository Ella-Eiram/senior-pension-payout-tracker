"""The system's own RESTful API. Pages call these endpoints with fetch(), and
they can be tested in Postman (log in with POST /api/auth/login first, then
send the returned csrf_token as the X-CSRF-Token header on POST/PUT/DELETE).
Every error has the same shape: {"error": "...", "field": "..."}."""
from datetime import date

from flask import Blueprint, Response, current_app, g, request, session

from config import pension_per_period
from core.dates import parse_period
from core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from db import get_db
from pipeline.run import run_pipeline
from pipeline.store import sync_barangays
from routes.helpers import api_auth, csrf_token, int_arg, json_body, ok
from services import beneficiaries as bsvc
from services import schedules as ssvc
from services import users as usvc
from services import analytics
from services.claims import ClaimService
from services.messages import MessageService
from services.holidays import HolidayService
from services.psgc import PSGCService
from services.exports import (BENEFICIARY_COLUMNS, CLAIM_COLUMNS, REPORT_COLUMNS, XLSX_MIME,
                              build_xlsx, method_label, with_status_labels)
from services.reports import payout_summary, summary_to_csv

bp = Blueprint("api", __name__)


def holiday_service() -> HolidayService:
    c = current_app.config
    return HolidayService(c["CACHE_DIR"], c["EXTERNAL_API_TIMEOUT"], c["USE_LIVE_APIS"])


def holidays_for(*years: int) -> dict:
    return holiday_service().holiday_map(*years)[0]


def scoped_barangay(requested: str | None) -> str | None:
    """Officials only ever see their own barangay, whatever they ask for."""
    scope = g.user.scope_barangay()
    return scope if scope else requested


# ---------- auth ----------
@bp.post("/auth/login")
def login():
    data = json_body()
    user = usvc.authenticate(get_db(), data.get("username", ""), data.get("password", ""))
    session.clear()
    session["user_id"] = user.id
    return ok({"user": user.to_dict(), "csrf_token": csrf_token()})


@bp.post("/auth/logout")
@api_auth()
def logout():
    session.clear()
    return "", 204


@bp.get("/me")
@api_auth()
def me():
    return ok({"user": g.user.to_dict(), "csrf_token": csrf_token()})


@bp.get("/health")
def health():
    count = get_db().execute("SELECT COUNT(*) FROM beneficiaries").fetchone()[0]
    return ok({"status": "ok", "beneficiaries": count})


# ---------- barangays ----------
@bp.get("/barangays")
@api_auth()
def barangays():
    rows = get_db().execute(
        "SELECT b.code, b.name, b.source, (SELECT COUNT(*) FROM beneficiaries bf WHERE "
        "bf.barangay_code = b.code AND bf.status = 'eligible') AS eligible FROM barangays b ORDER BY b.name")
    return ok({"barangays": [dict(r) for r in rows]})


@bp.post("/barangays/sync")
@api_auth("staff")
def sync():
    c = current_app.config
    items, source = PSGCService(c["CACHE_DIR"], c["EXTERNAL_API_TIMEOUT"], c["USE_LIVE_APIS"]) \
        .get_barangays(c["PSGC_MUNICIPALITY_CODE"])
    conn = get_db()
    count = sync_barangays(conn, {b["code"]: b["name"] for b in items}, c["MUNICIPALITY_NAME"], source)
    conn.commit()
    return ok({"synced": count, "source": source})


# ---------- beneficiaries ----------
@bp.get("/beneficiaries")
@api_auth()
def list_beneficiaries():
    conn = get_db()
    if g.user.role == "beneficiary":
        return ok({"items": [bsvc.get_beneficiary(conn, g.user.beneficiary_id)], "total": 1, "page": 1})
    page = int_arg("page", 1)
    per_page = int_arg("per_page", 25, high=200)
    status = request.args.get("status") or None
    if status and status not in ("eligible", "ineligible", "pending", "inactive"):
        raise ValidationError("Unknown status filter", field="status")
    items, total = bsvc.list_beneficiaries(conn, q=request.args.get("q", ""), status=status,
                                           barangay=scoped_barangay(request.args.get("barangay")),
                                           page=page, per_page=per_page)
    return ok({"items": items, "total": total, "page": page, "per_page": per_page})


@bp.get("/beneficiaries/<int:beneficiary_id>")
@api_auth()
def get_beneficiary(beneficiary_id):
    record = bsvc.get_beneficiary(get_db(), beneficiary_id)
    if not g.user.can_view_beneficiary(record):
        raise PermissionDeniedError("You cannot view this beneficiary")
    return ok(record)


@bp.post("/beneficiaries")
@api_auth("staff")
def create_beneficiary():
    return ok(bsvc.create_beneficiary(get_db(), current_app.config, json_body()), 201)


@bp.put("/beneficiaries/<int:beneficiary_id>")
@api_auth("staff")
def update_beneficiary(beneficiary_id):
    return ok(bsvc.update_beneficiary(get_db(), current_app.config, beneficiary_id, json_body()))


@bp.delete("/beneficiaries/<int:beneficiary_id>")
@api_auth("staff")
def delete_beneficiary(beneficiary_id):
    bsvc.delete_beneficiary(get_db(), beneficiary_id)
    return "", 204


@bp.get("/beneficiaries/<int:beneficiary_id>/claims")
@api_auth()
def beneficiary_claims(beneficiary_id):
    conn = get_db()
    record = bsvc.get_beneficiary(conn, beneficiary_id)
    if not g.user.can_view_beneficiary(record):
        raise PermissionDeniedError("You cannot view this beneficiary")
    return ok({"items": ClaimService(conn).list_claims(beneficiary_id=beneficiary_id)})


# ---------- payout schedules ----------
@bp.get("/schedules")
@api_auth()
def list_schedules():
    conn = get_db()
    barangay = scoped_barangay(request.args.get("barangay"))
    if g.user.role == "beneficiary":
        barangay = bsvc.get_beneficiary(conn, g.user.beneficiary_id)["barangay_code"]
    return ok({"items": ssvc.list_schedules(conn, period=request.args.get("period"), barangay=barangay,
                                            status=request.args.get("status"))})


@bp.get("/schedules/<int:schedule_id>")
@api_auth()
def get_schedule(schedule_id):
    schedule = ssvc.get_schedule(get_db(), schedule_id)
    if g.user.role != "beneficiary" and not g.user.can_view_barangay(schedule["barangay_code"]):
        raise PermissionDeniedError("You cannot view this schedule")
    return ok(schedule)


@bp.post("/schedules")
@api_auth("staff")
def create_schedule():
    data = json_body()
    data.setdefault("amount", pension_per_period(current_app.config))
    year = date.today().year
    return ok(ssvc.create_schedule(get_db(), data, holidays_for(year, year + 1)), 201)


@bp.post("/schedules/generate")
@api_auth("staff")
def generate_schedules():
    data = json_body()
    year = parse_period(str(data.get("period", "")))[0]
    created = ssvc.generate_schedules(
        get_db(), period=data.get("period", ""), start_date=data.get("start_date", ""),
        venue=data.get("venue", ""), amount=data.get("amount") or pension_per_period(current_app.config),
        per_day=data.get("per_day", 2), status=data.get("status", "scheduled"),
        holidays=holidays_for(year, year + 1))
    return ok({"items": created, "count": len(created)}, 201)


@bp.put("/schedules/<int:schedule_id>")
@api_auth("staff")
def update_schedule(schedule_id):
    year = date.today().year
    return ok(ssvc.update_schedule(get_db(), schedule_id, json_body(), holidays_for(year - 1, year, year + 1)))


@bp.delete("/schedules/<int:schedule_id>")
@api_auth("staff")
def delete_schedule(schedule_id):
    ssvc.delete_schedule(get_db(), schedule_id)
    return "", 204


@bp.get("/schedules/<int:schedule_id>/unclaimed")
@api_auth("staff", "official")
def unclaimed(schedule_id):
    conn = get_db()
    schedule = ssvc.get_schedule(conn, schedule_id)
    if not g.user.can_view_barangay(schedule["barangay_code"]):
        raise PermissionDeniedError("You cannot view this barangay")
    items = ClaimService(conn).unclaimed(schedule_id)
    return ok({"schedule": schedule, "items": items, "count": len(items)})


# ---------- claims ----------
@bp.get("/claims")
@api_auth("staff", "official")
def list_claims():
    items = ClaimService(get_db()).list_claims(
        period=request.args.get("period"), barangay=scoped_barangay(request.args.get("barangay")),
        schedule_id=request.args.get("schedule_id"), limit=int_arg("limit", 200, high=1000))
    return ok({"items": items, "count": len(items)})


@bp.post("/claims")
@api_auth("staff", "official")
def create_claim():
    data = json_body()
    if not str(data.get("schedule_id", "")).isdigit():
        raise ValidationError("schedule_id is required", field="schedule_id")
    claim = ClaimService(get_db()).record(
        g.user, int(data["schedule_id"]), data.get("osca_id") or data.get("beneficiary_id"),
        claimant_type=data.get("claimant_type", "self"),
        representative_name=data.get("representative_name", ""), remarks=data.get("remarks", ""),
        reference_no=data.get("reference_no", ""))
    return ok(claim, 201)


@bp.delete("/claims/<int:claim_id>")
@api_auth("staff")
def void_claim(claim_id):
    ClaimService(get_db()).void(g.user, claim_id)
    return "", 204


# ---------- reports ----------
def _report_period() -> str:
    period = request.args.get("period") or ssvc.current_period(get_db())
    if not period:
        raise NotFoundError("No payout periods yet")
    return period


@bp.get("/reports/summary")
@api_auth("staff", "official")
def report_summary():
    summary = payout_summary(get_db(), _report_period())
    scope = g.user.scope_barangay()
    if scope:
        summary["rows"] = [r for r in summary["rows"] if r["barangay_code"] == scope]
    return ok(summary)


@bp.get("/reports/summary.csv")
@api_auth("staff")
def report_csv():
    summary = payout_summary(get_db(), _report_period())
    return Response(summary_to_csv(summary), mimetype="text/csv", headers={
        "Content-Disposition": f"attachment; filename=payout_summary_{summary['period']}.csv"})


# ---------- messages ----------
@bp.get("/messages")
@api_auth()
def list_messages():
    service = MessageService(get_db())
    return ok({"unread": service.unread_count(g.user), "threads": service.inbox(g.user, request.args.get("q", ""))})


@bp.get("/messages/<int:user_id>")
@api_auth()
def get_thread(user_id):
    service = MessageService(get_db())
    items = service.thread(g.user, user_id)
    return ok({"contact": {k: v for k, v in service.contact(user_id).items() if k != "email"},
               "count": len(items), "items": items})


@bp.post("/messages")
@api_auth()
def send_message():
    """Staff: {"to": user id, OSCA ID or username, "body": ...}. Others: {"body": ...}."""
    data = json_body()
    service = MessageService(get_db(), current_app.config)
    if g.user.can_message_anyone():
        to = data.get("to")
        if isinstance(to, int) and not isinstance(to, bool):
            thread_user_id = service.contact(to)["id"]
        else:
            thread_user_id = service.find_contact(str(to or ""))["id"]
    else:
        thread_user_id = g.user.id
    return ok(service.send(g.user, thread_user_id, data.get("body")), 201)


@bp.get("/analytics")
@api_auth("staff", "official")
def analytics_report():
    conn = get_db()
    scope = g.user.scope_barangay()
    years = analytics.available_years(conn, scope)
    year, month = analytics.parse_year_month(request.args, years)
    report = analytics.year_report(conn, year, month, scope)
    report.update(years=years, by_year=analytics.yearly(conn, scope))
    return ok(report)


def xlsx_response(data: bytes, filename: str) -> Response:
    return Response(data, mimetype=XLSX_MIME,
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@bp.get("/reports/summary.xlsx")
@api_auth("staff", "official")
def report_xlsx():
    summary = payout_summary(get_db(), _report_period())
    rows = summary["rows"]
    scope = g.user.scope_barangay()
    if scope:
        rows = [r for r in rows if r["barangay_code"] == scope]
    t = summary["totals"]
    totals = None if scope else {"barangay": "TOTAL", "eligible": t["eligible"], "claimed": t["claimed"],
                                 "unclaimed": t["unclaimed"], "released": t["released"],
                                 "unreleased_amount": t["unreleased_amount"], "claim_rate": t["claim_rate"]}
    return xlsx_response(build_xlsx(f"Payouts {summary['period']}", REPORT_COLUMNS, with_status_labels(rows), totals),
                         f"payout_summary_{summary['period']}.xlsx")


@bp.get("/claims.xlsx")
@api_auth("staff", "official")
def claims_xlsx():
    period = request.args.get("period") or ssvc.current_period(get_db())
    items = ClaimService(get_db()).list_claims(period=period, barangay=scoped_barangay(request.args.get("barangay")),
                                                limit=1000)
    rows = [dict(c, method_label=method_label(c)) for c in items]
    return xlsx_response(build_xlsx(f"Claims {period}", CLAIM_COLUMNS, rows), f"claims_{period}.xlsx")


@bp.get("/beneficiaries.xlsx")
@api_auth("staff", "official")
def beneficiaries_xlsx():
    conn = get_db()
    filters = {"q": request.args.get("q", ""), "status": request.args.get("status") or None,
               "barangay": scoped_barangay(request.args.get("barangay"))}
    items, page = [], 1
    while True:                         # fetch every page so the file has all seniors
        batch, total = bsvc.list_beneficiaries(conn, per_page=200, page=page, **filters)
        items += batch
        if not batch or len(items) >= total:
            break
        page += 1
    return xlsx_response(build_xlsx("Beneficiaries", BENEFICIARY_COLUMNS, with_status_labels(items)),
                         "beneficiaries.xlsx")


# ---------- external API passthrough (cached) ----------
@bp.get("/holidays/<int:year>")
@api_auth()
def holidays(year):
    if not 2000 <= year <= 2100:
        raise ValidationError("Year must be between 2000 and 2100", field="year")
    items, source = holiday_service().get_holidays(year)
    return ok({"year": year, "source": source, "items": items})


# ---------- pipeline ----------
def _run_dict(conn, run_id: int) -> dict:
    run = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise NotFoundError("Pipeline run not found")
    stages = conn.execute("SELECT stage_order, stage_name, status, records_in, records_out, errors, "
                          "duration_ms, message FROM pipeline_stage_logs WHERE run_id = ? ORDER BY stage_order",
                          (run_id,)).fetchall()
    rejects = conn.execute("SELECT stage, row_number, osca_id, reason FROM pipeline_rejects WHERE run_id = ? "
                           "ORDER BY row_number", (run_id,)).fetchall()
    return dict(run) | {"stages": [dict(s) for s in stages], "rejects": [dict(r) for r in rejects]}


@bp.get("/pipeline/runs")
@api_auth("staff")
def pipeline_runs():
    rows = get_db().execute("SELECT * FROM pipeline_runs ORDER BY id DESC LIMIT 50")
    return ok({"items": [dict(r) for r in rows]})


@bp.get("/pipeline/runs/latest")
@api_auth("staff")
def latest_run():
    conn = get_db()
    row = conn.execute("SELECT id FROM pipeline_runs ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        raise NotFoundError("The pipeline has not run yet")
    return ok(_run_dict(conn, row["id"]))


@bp.get("/pipeline/runs/<int:run_id>")
@api_auth("staff")
def get_run(run_id):
    return ok(_run_dict(get_db(), run_id))


@bp.post("/pipeline/run")
@api_auth("staff")
def run_import():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        raise ValidationError("Attach a CSV file in the 'file' field", field="file")
    if not upload.filename.lower().endswith(".csv"):
        raise ValidationError("Only .csv files can be imported", field="file")
    try:
        text = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("Save the file as CSV UTF-8", field="file") from exc
    summary = run_pipeline(get_db(), current_app.config, text=text, source_label=upload.filename,
                           triggered_by=g.user.username)
    return ok(summary, 201 if summary["status"] == "done" else 422)


# ---------- users ----------
@bp.get("/users")
@api_auth("staff")
def list_users():
    return ok({"items": usvc.list_users(get_db(), role=request.args.get("role"), q=request.args.get("q", ""))})


@bp.get("/users/<int:user_id>")
@api_auth("staff")
def get_user(user_id):
    return ok(usvc.get_user(get_db(), user_id))


@bp.post("/users")
@api_auth("staff")
def create_user():
    return ok(usvc.create_user(get_db(), current_app.config, json_body()), 201)


@bp.put("/users/<int:user_id>")
@api_auth("staff")
def update_user(user_id):
    return ok(usvc.update_user(get_db(), current_app.config, user_id, json_body(), g.user))


@bp.delete("/users/<int:user_id>")
@api_auth("staff")
def delete_user(user_id):
    usvc.delete_user(get_db(), user_id, g.user)
    return "", 204
