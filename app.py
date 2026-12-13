"""Pensyon - Senior Citizen Pension Payout Tracker (Flask application).

Run locally:  flask --app app run --debug   (or: python app.py)
Production:   gunicorn app:app"""
import logging
import os
from datetime import date, datetime

from flask import Flask, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from config import Config, pension_per_period
from core.exceptions import PensionError
from db import close_db, connect, get_db, init_schema, is_empty
from routes.helpers import check_csrf, csrf_token, load_current_user
from services.messages import MessageService


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)

    with app.app_context():
        conn = connect(app.config["DATABASE"])
        init_schema(conn)
        if app.config["AUTO_SEED"] and is_empty(conn):
            from scripts.seed import seed
            app.logger.warning("Empty database: loading sample data")
            seed(conn, app.config, log=app.logger.warning)
        conn.close()

    from routes.api import bp as api_bp
    from routes.auth import bp as auth_bp
    from routes.pages import bp as pages_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    app.teardown_appcontext(close_db)
    app.before_request(load_current_user)
    app.before_request(check_csrf)

    app.jinja_env.globals["csrf_token"] = csrf_token   # visible inside imported macros too

    @app.context_processor
    def globals_for_templates():
        user = g.get("user")
        unread = 0
        if user is not None:
            unread = MessageService(get_db()).unread_count(user)
        return {"current_user": user, "unread_messages": unread,
                "municipality": app.config["MUNICIPALITY_NAME"], "today": date.today(),
                "pension_amount": pension_per_period(app.config)}

    @app.template_filter("peso")
    def peso(value):
        return f"₱{float(value or 0):,.0f}"

    @app.template_filter("nice_date")
    def nice_date(value):
        if not value:
            return ""
        day = date.fromisoformat(str(value)[:10])
        return day.strftime("%b %d, %Y").replace(" 0", " ")

    @app.template_filter("nice_time")
    def nice_time(value):
        """'2026-12-13T09:05:00' -> 'Dec 13, 2026, 9:05 AM'"""
        if not value:
            return ""
        moment = datetime.fromisoformat(str(value)[:19])
        return f"{nice_date(value)}, {moment.strftime('%I:%M %p').lstrip('0')}"

    @app.errorhandler(PensionError)
    def handle_pension_error(exc: PensionError):
        if request.path.startswith("/api/"):
            return jsonify(exc.to_dict()), exc.status_code
        flash(exc.message, "error")
        return redirect(request.referrer or url_for("pages.dashboard"))

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": exc.description or exc.name}), exc.code
        return render_template("error.html", code=exc.code, title=exc.name,
                               message=exc.description), exc.code

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        app.logger.exception("Unexpected error")
        if request.path.startswith("/api/"):
            return jsonify({"error": "Something went wrong on the server"}), 500
        return render_template("error.html", code=500, title="Server error",
                               message="Something went wrong. Please try again."), 500

    logging.basicConfig(level=logging.INFO)
    return app


# Tests build their own app (testing.py sets PENSYON_SKIP_APP=1).
app = None if os.getenv("PENSYON_SKIP_APP") == "1" else create_app()

if __name__ == "__main__":
    app = app or create_app()
    app.run(debug=True)
