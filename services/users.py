"""User accounts: login, create, edit, delete. Passwords are stored hashed."""
import re
from datetime import datetime

from werkzeug.security import generate_password_hash

from core.exceptions import (AuthenticationError, DuplicateRecordError, NotFoundError,
                             PermissionDeniedError, ValidationError)
from models.user import ROLES, User

USERNAME_PATTERN = re.compile(r"^[a-z0-9._-]{3,30}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.IGNORECASE)
SELECT_SQL = ("SELECT u.*, b.name AS barangay_name, bf.osca_id FROM users u "
              "LEFT JOIN barangays b ON b.code = u.barangay_code "
              "LEFT JOIN beneficiaries bf ON bf.id = u.beneficiary_id")


def _public(row) -> dict:
    data = dict(row)
    data.pop("password_hash", None)
    data["is_active"] = bool(data["is_active"])
    return data


def check_password_strength(password: str) -> None:
    if len(password or "") < 8:
        raise ValidationError("Password must be at least 8 characters", field="password")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValidationError("Password must have letters and numbers", field="password")


def authenticate(conn, username: str, password: str) -> User:
    row = conn.execute("SELECT * FROM users WHERE username = ?",
                       ((username or "").strip().lower(),)).fetchone()
    user = User.from_row(row) if row else None
    if user is None or not user.check_password(password or ""):
        raise AuthenticationError("Wrong username or password")
    if not user.is_active:
        raise AuthenticationError("This account is disabled. Contact the MSWDO.")
    return user


def load_user(conn, user_id: int) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE id = ? AND is_active = 1", (user_id,)).fetchone()
    return User.from_row(row) if row else None


def list_users(conn, *, role=None, q="") -> list[dict]:
    where, params = [], []
    if role:
        where.append("u.role = ?")
        params.append(role)
    if q:
        where.append("(u.username LIKE ? OR u.full_name LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return [_public(r) for r in conn.execute(f"{SELECT_SQL}{clause} ORDER BY u.role, u.full_name", params)]


def get_user(conn, user_id: int) -> dict:
    row = conn.execute(f"{SELECT_SQL} WHERE u.id = ?", (user_id,)).fetchone()
    if row is None:
        raise NotFoundError("User not found")
    return _public(row)


def _clean(conn, data: dict, current: dict | None = None) -> dict:
    merged = dict(current or {})
    merged.update({k: v for k, v in data.items() if v is not None})
    username = str(merged.get("username", "")).strip().lower()
    if not USERNAME_PATTERN.match(username):
        raise ValidationError("Username: 3-30 lowercase letters, numbers, dot, dash or underscore",
                              field="username")
    full_name = " ".join(str(merged.get("full_name", "")).split())
    if not 3 <= len(full_name) <= 80:
        raise ValidationError("Full name must be 3 to 80 characters", field="full_name")
    role = str(merged.get("role", "")).strip()
    if role not in ROLES:
        raise ValidationError("Role must be staff, official or beneficiary", field="role")
    email = str(merged.get("email", "") or "").strip()
    if email and not EMAIL_PATTERN.match(email):
        raise ValidationError("Enter a valid email address", field="email")

    barangay_code, beneficiary_id = None, None
    if role == "official":
        barangay_code = str(merged.get("barangay_code") or "").strip()
        if not conn.execute("SELECT 1 FROM barangays WHERE code = ?", (barangay_code,)).fetchone():
            raise ValidationError("A barangay official needs a barangay", field="barangay_code")
    if role == "beneficiary":
        ref = str(merged.get("osca_id") or merged.get("beneficiary_id") or "").strip()
        row = conn.execute("SELECT id FROM beneficiaries WHERE osca_id = ? OR id = ?",
                           (ref.upper(), int(ref) if ref.isdigit() else -1)).fetchone()
        if row is None:
            raise ValidationError("Enter the OSCA ID of an existing beneficiary", field="osca_id")
        beneficiary_id = row["id"]
        taken = conn.execute("SELECT username FROM users WHERE beneficiary_id = ? AND id != ?",
                             (beneficiary_id, (current or {}).get("id", 0))).fetchone()
        if taken:
            raise DuplicateRecordError(f"That beneficiary already has the account '{taken[0]}'",
                                       field="osca_id")
    is_active = merged.get("is_active", True)
    if isinstance(is_active, str):
        is_active = is_active.lower() in ("1", "true", "on", "yes")
    return {"username": username, "full_name": full_name, "role": role, "email": email,
            "barangay_code": barangay_code, "beneficiary_id": beneficiary_id,
            "is_active": 1 if is_active else 0}


def create_user(conn, config, data: dict) -> dict:
    clean = _clean(conn, data)
    check_password_strength(data.get("password", ""))
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (clean["username"],)).fetchone():
        raise DuplicateRecordError("That username is taken", field="username")
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, full_name, role, barangay_code, beneficiary_id, email, "
        "is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (clean["username"], generate_password_hash(data["password"], method=config["PASSWORD_METHOD"]),
         clean["full_name"], clean["role"], clean["barangay_code"], clean["beneficiary_id"],
         clean["email"], clean["is_active"], datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return get_user(conn, cur.lastrowid)


def update_user(conn, config, user_id: int, data: dict, acting_user) -> dict:
    current = get_user(conn, user_id)
    clean = _clean(conn, data, current)
    if user_id == acting_user.id and (clean["role"] != "staff" or not clean["is_active"]):
        raise PermissionDeniedError("You cannot remove your own staff access")
    if conn.execute("SELECT 1 FROM users WHERE username = ? AND id != ?",
                    (clean["username"], user_id)).fetchone():
        raise DuplicateRecordError("That username is taken", field="username")
    conn.execute(
        "UPDATE users SET username = ?, full_name = ?, role = ?, barangay_code = ?, beneficiary_id = ?, "
        "email = ?, is_active = ? WHERE id = ?",
        (clean["username"], clean["full_name"], clean["role"], clean["barangay_code"],
         clean["beneficiary_id"], clean["email"], clean["is_active"], user_id))
    if data.get("password"):
        check_password_strength(data["password"])
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                     (generate_password_hash(data["password"], method=config["PASSWORD_METHOD"]), user_id))
    conn.commit()
    return get_user(conn, user_id)


def delete_user(conn, user_id: int, acting_user) -> None:
    get_user(conn, user_id)
    if user_id == acting_user.id:
        raise PermissionDeniedError("You cannot delete your own account")
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
