"""HTML pages. Forms post to these routes, which call the same service
functions as the REST API; the interactive parts (charts, claim recording,
unclaimed list, holidays) call the REST API with fetch()."""
from datetime import date

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   send_from_directory, url_for)

from config import BASE_DIR, pension_per_period
from core.exceptions import PensionError, ValidationError
from db import get_db
from models.user import ROLES
from pipeline.run import run_pipeline
from routes.api import holidays_for, scoped_barangay
from routes.helpers import login_required
from services import analytics
from services import beneficiaries as bsvc
from services import schedules as ssvc
from services import users as usvc
from services.claims import ClaimService
from services.messages import MessageService
from services.reports import payout_summary

bp = Blueprint("pages", __name__)
PER_PAGE = 25


def _form_errors(exc: PensionError) -> dict:
    return {exc.field or "_": exc.message}


# ---------- dashboard ----------
@bp.get("/")
@login_required()
def dashboard():
    conn = get_db()
    period = ssvc.current_period(conn)
    if g.user.role == "beneficiary":
        me = bsvc.get_beneficiary(conn, g.user.beneficiary_id) if g.user.beneficiary_id else None
        schedules = ssvc.list_schedules(conn, barangay=me["barangay_code"]) if me else []
        claims = ClaimService(conn).list_claims(beneficiary_id=me["id"]) if me else []
        claimed_periods = {c["period"] for c in claims}
        upcoming = [s for s in schedules if s["period"] not in claimed_periods and s["status"] != "closed"]
        return render_template("dashboard_beneficiary.html", me=me, claims=claims,
                               next_payout=upcoming[0] if upcoming else None, schedules=schedules)

    summary = payout_summary(conn, period) if period else None
    if g.user.role == "official":
        mine = ssvc.list_schedules(conn, barangay=g.user.barangay_code)
        row = next((r for r in (summary or {}).get("rows", []) if r["barangay_code"] == g.user.barangay_code), None)
        brgy = conn.execute("SELECT name FROM barangays WHERE code = ?", (g.user.barangay_code,)).fetchone()
        return render_template("dashboard_official.html", period=period, row=row, schedules=mine,
                               barangay_name=brgy["name"] if brgy else "")

    counts = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM beneficiaries GROUP BY status")}
    today_iso = date.today().isoformat()
    upcoming = conn.execute(
        "SELECT s.id, s.payout_date, s.venue, s.status, b.name AS barangay FROM payout_schedules s "
        "JOIN barangays b ON b.code = s.barangay_code WHERE s.payout_date >= ? AND s.status != 'closed' "
        "ORDER BY s.payout_date, b.name LIMIT 8", (today_iso,)).fetchall()
    last_run = conn.execute("SELECT * FROM pipeline_runs ORDER BY id DESC LIMIT 1").fetchone()
    return render_template("dashboard_staff.html", period=period, summary=summary, counts=counts,
                           upcoming=upcoming, last_run=last_run)


# ---------- beneficiaries ----------
@bp.get("/beneficiaries")
@login_required("staff", "official")
def beneficiaries():
    conn = get_db()
    q = request.args.get("q", "").strip()
    status = request.args.get("status") or None
    barangay = scoped_barangay(request.args.get("barangay") or None)
    page = max(1, request.args.get("page", 1, type=int))
    items, total = bsvc.list_beneficiaries(conn, q=q, barangay=barangay, status=status,
                                           page=page, per_page=PER_PAGE)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    return render_template("beneficiaries/list.html", items=items, total=total, page=page, pages=pages,
                           q=q, status=status, barangay=barangay, barangays=bsvc.barangay_map(conn))


@bp.route("/beneficiaries/new", methods=["GET", "POST"])
@login_required("staff")
def beneficiary_new():
    conn = get_db()
    errors, form = {}, dict(request.form)
    if request.method == "POST":
        try:
            created = bsvc.create_beneficiary(conn, current_app.config, form)
        except PensionError as exc:
            errors = _form_errors(exc)
        else:
            flash(f"{created['full_name']} added: {created['status']}"
                  + (f" ({created['status_reason']})" if created["status_reason"] else ""), "success")
            return redirect(url_for("pages.beneficiary_detail", beneficiary_id=created["id"]))
    return render_template("beneficiaries/form.html", form=form, errors=errors, record=None,
                           barangays=bsvc.barangay_map(conn)), (400 if errors else 200)


@bp.get("/beneficiaries/<int:beneficiary_id>")
@login_required()
def beneficiary_detail(beneficiary_id):
    conn = get_db()
    record = bsvc.get_beneficiary(conn, beneficiary_id)
    if not g.user.can_view_beneficiary(record):
        abort(403)
    claims = ClaimService(conn).list_claims(beneficiary_id=beneficiary_id)
    account = conn.execute("SELECT id, username FROM users WHERE beneficiary_id = ?", (beneficiary_id,)).fetchone()
    return render_template("beneficiaries/detail.html", b=record, claims=claims,
                           account=account["username"] if account else None,
                           account_id=account["id"] if account else None)


@bp.route("/beneficiaries/<int:beneficiary_id>/edit", methods=["GET", "POST"])
@login_required("staff")
def beneficiary_edit(beneficiary_id):
    conn = get_db()
    record = bsvc.get_beneficiary(conn, beneficiary_id)
    errors = {}
    form = dict(request.form) if request.method == "POST" else dict(record)
    if request.method == "POST":
        form.setdefault("has_other_pension", "no")
        try:
            updated = bsvc.update_beneficiary(conn, current_app.config, beneficiary_id, form)
        except PensionError as exc:
            errors = _form_errors(exc)
        else:
            flash(f"Saved. Status: {updated['status']}"
                  + (f" ({updated['status_reason']})" if updated["status_reason"] else ""), "success")
            return redirect(url_for("pages.beneficiary_detail", beneficiary_id=beneficiary_id))
    return render_template("beneficiaries/form.html", form=form, errors=errors, record=record,
                           barangays=bsvc.barangay_map(conn)), (400 if errors else 200)


@bp.post("/beneficiaries/<int:beneficiary_id>/delete")
@login_required("staff")
def beneficiary_delete(beneficiary_id):
    conn = get_db()
    record = bsvc.get_beneficiary(conn, beneficiary_id)
    bsvc.delete_beneficiary(conn, beneficiary_id)
    flash(f"Deleted {record['full_name']} ({record['osca_id']}).", "success")
    return redirect(url_for("pages.beneficiaries"))


# ---------- schedules ----------
@bp.get("/schedules")
@login_required("staff", "official")
def schedules():
    conn = get_db()
    periods = ssvc.list_periods(conn)
    period = request.args.get("period") or ssvc.current_period(conn)
    items = ssvc.list_schedules(conn, period=period, barangay=scoped_barangay(None),
                                status=request.args.get("status") or None)
    return render_template("schedules/list.html", items=items, periods=periods, period=period,
                           status=request.args.get("status", ""))


@bp.get("/schedules/<int:schedule_id>")
@login_required("staff", "official")
def schedule_detail(schedule_id):
    conn = get_db()
    schedule = ssvc.get_schedule(conn, schedule_id)
    if not g.user.can_view_barangay(schedule["barangay_code"]):
        abort(403)
    claims = ClaimService(conn).list_claims(schedule_id=schedule_id)
    return render_template("schedules/detail.html", s=schedule, claims=claims)


@bp.route("/schedules/<int:schedule_id>/edit", methods=["GET", "POST"])
@login_required("staff")
def schedule_edit(schedule_id):
    conn = get_db()
    schedule = ssvc.get_schedule(conn, schedule_id)
    errors = {}
    form = dict(request.form) if request.method == "POST" else dict(schedule, payout_date=schedule["original_date"])
    if request.method == "POST":
        try:
            year = int(form.get("payout_date", "")[:4]) if form.get("payout_date", "")[:4].isdigit() else date.today().year
            ssvc.update_schedule(conn, schedule_id, form, holidays_for(year, year + 1))
        except PensionError as exc:
            errors = _form_errors(exc)
        else:
            flash("Schedule saved.", "success")
            return redirect(url_for("pages.schedule_detail", schedule_id=schedule_id))
    return render_template("schedules/form.html", form=form, errors=errors, s=schedule,
                           barangays=bsvc.barangay_map(conn)), (400 if errors else 200)


@bp.post("/schedules/<int:schedule_id>/delete")
@login_required("staff")
def schedule_delete(schedule_id):
    ssvc.delete_schedule(get_db(), schedule_id)
    flash("Schedule deleted.", "success")
    return redirect(url_for("pages.schedules"))


@bp.route("/schedules/generate", methods=["GET", "POST"])
@login_required("staff")
def schedule_generate():
    conn = get_db()
    errors = {}
    form = dict(request.form) if request.method == "POST" else {
        "venue": "Barangay Hall, {barangay}", "per_day": "4", "status": "scheduled",
        "amount": str(pension_per_period(current_app.config))}
    if request.method == "POST":
        try:
            from core.dates import parse_period
            year = parse_period(form.get("period", ""))[0]
            created = ssvc.generate_schedules(
                conn, period=form.get("period", ""), start_date=form.get("start_date", ""),
                venue=form.get("venue", ""), amount=form.get("amount") or 0, per_day=form.get("per_day") or 2,
                status=form.get("status", "scheduled"), holidays=holidays_for(year, year + 1))
        except PensionError as exc:
            errors = _form_errors(exc)
        else:
            moved = sum(1 for s in created if s["moved_reason"])
            flash(f"{len(created)} schedules ready for {form['period']}; {moved} moved off a weekend or holiday.",
                  "success")
            return redirect(url_for("pages.schedules", period=form["period"]))
    return render_template("schedules/generate.html", form=form, errors=errors), (400 if errors else 200)


# ---------- claims ----------
@bp.get("/claims")
@login_required("staff", "official")
def claims():
    conn = get_db()
    periods = ssvc.list_periods(conn)
    period = request.args.get("period") or ssvc.current_period(conn)
    items = ClaimService(conn).list_claims(period=period, barangay=scoped_barangay(request.args.get("barangay")),
                                           limit=500)
    return render_template("claims/list.html", items=items, periods=periods, period=period)


@bp.post("/claims/<int:claim_id>/void")
@login_required("staff")
def claim_void(claim_id):
    ClaimService(get_db()).void(g.user, claim_id)
    flash("Claim voided. The senior is back on the unclaimed list.", "success")
    return redirect(request.referrer or url_for("pages.claims"))


# ---------- reports ----------
@bp.get("/reports")
@login_required("staff", "official")
def reports():
    conn = get_db()
    periods = ssvc.list_periods(conn)
    period = request.args.get("period") or ssvc.current_period(conn)
    if period and period not in periods:
        raise ValidationError("Unknown period")
    summary = payout_summary(conn, period) if period else None
    scope = g.user.scope_barangay()
    if summary and scope:
        summary["rows"] = [r for r in summary["rows"] if r["barangay_code"] == scope]
    return render_template("reports.html", summary=summary, periods=periods, period=period)


@bp.get("/analytics")
@login_required("staff", "official")
def analytics_page():
    conn = get_db()
    scope = g.user.scope_barangay()
    years = analytics.available_years(conn, scope)
    year, month = analytics.parse_year_month(request.args, years)
    report = analytics.year_report(conn, year, month, scope)
    return render_template("analytics.html", report=report, years=years, months=analytics.MONTHS,
                           by_year=analytics.yearly(conn, scope))


# ---------- messages ----------
@bp.get("/messages")
@login_required()
def messages():
    if not g.user.can_message_anyone():
        return redirect(url_for("pages.message_thread", user_id=g.user.id))
    q = request.args.get("q", "")
    return render_template("messages/inbox.html", threads=MessageService(get_db()).inbox(g.user, q), q=q,
                           to=request.args.get("to", ""))


@bp.post("/messages/new")
@login_required("staff")
def message_new():
    service = MessageService(get_db(), current_app.config)
    to, body = request.form.get("to", ""), request.form.get("body", "")
    try:
        contact = service.find_contact(to)
        service.send(g.user, contact["id"], body)
    except PensionError as exc:
        flash(exc.message, "error")
        return render_template("messages/inbox.html", threads=service.inbox(g.user), q="", to=to, body=body), \
            exc.status_code
    flash(f"Message sent to {contact['full_name']}.", "success")
    return redirect(url_for("pages.message_thread", user_id=contact["id"]))


@bp.route("/messages/<int:user_id>", methods=["GET", "POST"])
@login_required()
def message_thread(user_id):
    service = MessageService(get_db(), current_app.config)
    body, status = "", 200
    if request.method == "POST":
        body = request.form.get("body", "")
        try:
            service.send(g.user, user_id, body)
        except PensionError as exc:
            if exc.status_code in (403, 404):
                raise
            flash(exc.message, "error")
            status = exc.status_code
        else:
            return redirect(url_for("pages.message_thread", user_id=user_id) + "#latest")
    items = service.thread(g.user, user_id)
    contact = service.contact(user_id)
    return render_template("messages/thread.html", items=items, contact=contact, body=body), status


# ---------- import + pipeline ----------
@bp.route("/import", methods=["GET", "POST"])
@login_required("staff")
def import_csv():
    if request.method == "POST":
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            flash("Choose a CSV file first.", "error")
            return redirect(url_for("pages.import_csv"))
        if not upload.filename.lower().endswith(".csv"):
            flash("Only .csv files can be imported.", "error")
            return redirect(url_for("pages.import_csv"))
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            flash("Save the file as CSV UTF-8 and try again.", "error")
            return redirect(url_for("pages.import_csv"))
        summary = run_pipeline(get_db(), current_app.config, text=text, source_label=upload.filename,
                               triggered_by=g.user.username)
        if summary["status"] == "done":
            flash(f"Imported {summary['records_out']} records; {summary['rejected']} rows rejected.", "success")
        else:
            flash(f"Import failed: {summary['error']}", "error")
        return redirect(url_for("pages.pipeline", run=summary["run_id"]))
    return render_template("import.html")


@bp.get("/import/sample.csv")
@login_required("staff")
def sample_csv():
    return send_from_directory(BASE_DIR / "data" / "raw", "new_registrations_dec2026.csv", as_attachment=True)


@bp.get("/pipeline")
@login_required("staff")
def pipeline():
    conn = get_db()
    runs = conn.execute("SELECT * FROM pipeline_runs ORDER BY id DESC LIMIT 15").fetchall()
    run_id = request.args.get("run", type=int) or (runs[0]["id"] if runs else None)
    run = stages = rejects = None
    if run_id:
        run = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            abort(404)
        stages = conn.execute("SELECT * FROM pipeline_stage_logs WHERE run_id = ? ORDER BY stage_order",
                              (run_id,)).fetchall()
        rejects = conn.execute("SELECT * FROM pipeline_rejects WHERE run_id = ? ORDER BY row_number",
                               (run_id,)).fetchall()
    return render_template("pipeline.html", runs=runs, run=run, stages=stages, rejects=rejects)


@bp.get("/processed/<path:name>")
@login_required("staff")
def processed_file(name):
    return send_from_directory(current_app.config["PROCESSED_DIR"], name, as_attachment=True)


# ---------- users ----------
@bp.get("/users")
@login_required("staff")
def users():
    role = request.args.get("role") or None
    q = request.args.get("q", "").strip()
    return render_template("users/list.html", items=usvc.list_users(get_db(), role=role, q=q), role=role, q=q,
                           roles=ROLES)


@bp.route("/users/new", methods=["GET", "POST"])
@login_required("staff")
def user_new():
    conn = get_db()
    errors, form = {}, dict(request.form) if request.method == "POST" else {"role": request.args.get("role", "official")}
    if request.method == "POST":
        form.setdefault("is_active", "on")
        try:
            created = usvc.create_user(conn, current_app.config, form)
        except PensionError as exc:
            errors = _form_errors(exc)
        else:
            flash(f"Account '{created['username']}' created. They can log in now.", "success")
            return redirect(url_for("pages.users"))
    return render_template("users/form.html", form=form, errors=errors, record=None, roles=ROLES,
                           barangays=bsvc.barangay_map(conn)), (400 if errors else 200)


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required("staff")
def user_edit(user_id):
    conn = get_db()
    record = usvc.get_user(conn, user_id)
    errors = {}
    form = dict(request.form) if request.method == "POST" else dict(record)
    if request.method == "POST":
        form["is_active"] = "on" if request.form.get("is_active") else "off"
        try:
            usvc.update_user(conn, current_app.config, user_id, form, g.user)
        except PensionError as exc:
            errors = _form_errors(exc)
        else:
            flash("Account saved.", "success")
            return redirect(url_for("pages.users"))
    return render_template("users/form.html", form=form, errors=errors, record=record, roles=ROLES,
                           barangays=bsvc.barangay_map(conn)), (400 if errors else 200)


@bp.post("/users/<int:user_id>/delete")
@login_required("staff")
def user_delete(user_id):
    usvc.delete_user(get_db(), user_id, g.user)
    flash("Account deleted.", "success")
    return redirect(url_for("pages.users"))


# ---------- documentation pages ----------
@bp.get("/architecture")
def architecture():
    return send_from_directory(BASE_DIR / "docs", "architecture.html")


@bp.get("/compare")
def compare():
    return render_template("compare.html")
