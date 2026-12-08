"""Login, role checks and CSRF protection shared by pages and the API."""
import hmac
import secrets
from functools import wraps

from flask import abort, flash, g, jsonify, redirect, request, session, url_for

from core.exceptions import AuthenticationError, PermissionDeniedError, ValidationError
from db import get_db
from services.users import load_user

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def load_current_user() -> None:
    g.user = None
    user_id = session.get("user_id")
    if user_id:
        g.user = load_user(get_db(), user_id)
        if g.user is None:
            session.clear()


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf() -> None:
    """Every POST/PUT/DELETE made with a session cookie must carry the token
    (hidden form field or X-CSRF-Token header), so other sites cannot submit
    forms on behalf of a logged-in staff member."""
    if request.method in SAFE_METHODS or request.endpoint in ("auth.login", "api.login", "static"):
        return
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    if not expected or not hmac.compare_digest(sent, expected):
        if request.path.startswith("/api/"):
            raise PermissionDeniedError("Missing or invalid CSRF token. Send the X-CSRF-Token header.")
        abort(400, description="Your session expired. Reload the page and try again.")


def login_required(*roles):
    """Page decorator. With roles, only those roles may open the page."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in first.", "info")
                return redirect(url_for("auth.login", next=request.path))
            if roles and g.user.role not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def api_auth(*roles):
    """API decorator: 401 when not logged in, 403 when the role is not allowed."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                raise AuthenticationError("Log in first (POST /api/auth/login)")
            if roles and g.user.role not in roles:
                raise PermissionDeniedError("Your role cannot use this endpoint")
            return view(*args, **kwargs)
        return wrapped
    return decorator


def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Send a JSON object body with Content-Type: application/json")
    return data


def int_arg(name: str, default: int, low: int = 1, high: int = 10_000) -> int:
    raw = request.args.get(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValidationError(f"{name} must be a whole number", field=name) from exc
    return max(low, min(value, high))


def ok(data, status: int = 200):
    return jsonify(data), status
