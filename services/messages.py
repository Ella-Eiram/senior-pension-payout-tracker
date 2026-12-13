"""Messages between the MSWDO office and seniors / barangay officials.

Every senior or official has one conversation with the office. Staff see all
conversations and can start one with anyone; seniors and officials only see
their own. Read flags are kept per side, so the office and the senior each
get their own unread count."""
from datetime import datetime

from core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from services.mailer import send_copy

MAX_LENGTH = 2000
MESSAGE_SELECT = ("SELECT m.id, m.thread_user_id, m.sender_id, m.body, m.created_at, m.read_by_staff, "
                  "m.read_by_user, m.emailed, s.full_name AS sender_name, s.role AS sender_role "
                  "FROM messages m LEFT JOIN users s ON s.id = m.sender_id ")


def clean_body(body) -> str:
    text = (body or "").strip() if isinstance(body, str) else ""
    if not text:
        raise ValidationError("Write a message first", field="body")
    if len(text) > MAX_LENGTH:
        raise ValidationError(f"Keep the message under {MAX_LENGTH} characters", field="body")
    return text


class MessageService:
    def __init__(self, conn, config=None):
        self.conn = conn
        self.config = config or {}

    # ---- who is on the other side ----
    def contact(self, user_id: int) -> dict:
        """A senior or official who can have a conversation with the office."""
        row = self.conn.execute(
            "SELECT u.id, u.username, u.full_name, u.role, u.email, u.barangay_code, b.name AS barangay_name, "
            "bf.osca_id FROM users u LEFT JOIN barangays b ON b.code = u.barangay_code "
            "LEFT JOIN beneficiaries bf ON bf.id = u.beneficiary_id "
            "WHERE u.id = ? AND u.is_active = 1", (user_id,)).fetchone()
        if row is None or row["role"] == "staff":
            raise NotFoundError("No senior or barangay official with that account")
        return dict(row)

    def find_contact(self, text: str) -> dict:
        """Look up by username or OSCA ID (seniors log in with their OSCA ID)."""
        key = (text or "").strip().lower()
        if not key:
            raise ValidationError("Enter an OSCA ID or username", field="to")
        row = self.conn.execute(
            "SELECT u.id FROM users u LEFT JOIN beneficiaries bf ON bf.id = u.beneficiary_id "
            "WHERE u.role != 'staff' AND u.is_active = 1 AND (lower(u.username) = ? OR lower(bf.osca_id) = ?)",
            (key, key)).fetchone()
        if row is None:
            raise NotFoundError(f"No senior or official found for “{text.strip()}”")
        return self.contact(row["id"])

    def _check_access(self, viewer, thread_user_id: int) -> None:
        if not viewer.can_message_anyone() and viewer.id != thread_user_id:
            raise PermissionDeniedError("You can only read your own messages")

    # ---- reading ----
    def thread(self, viewer, thread_user_id: int, *, mark_read: bool = True) -> list[dict]:
        self._check_access(viewer, thread_user_id)
        if viewer.can_message_anyone():
            self.contact(thread_user_id)
        items = [dict(r) for r in self.conn.execute(
            MESSAGE_SELECT + "WHERE m.thread_user_id = ? ORDER BY m.created_at, m.id", (thread_user_id,))]
        for item in items:
            item["from_office"] = item["sender_id"] != thread_user_id
        if mark_read:
            column = "read_by_staff" if viewer.can_message_anyone() else "read_by_user"
            self.conn.execute(f"UPDATE messages SET {column} = 1 WHERE thread_user_id = ? AND {column} = 0",
                              (thread_user_id,))
            self.conn.commit()
        return items

    def inbox(self, viewer, q: str = "") -> list[dict]:
        """Staff: one row per conversation, newest first. Others: their own."""
        params: list = []
        where = ""
        if not viewer.can_message_anyone():
            where, params = " WHERE m.thread_user_id = ?", [viewer.id]
        elif q.strip():
            like = f"%{q.strip().lower()}%"
            where = " WHERE (lower(u.full_name) LIKE ? OR lower(u.username) LIKE ? OR lower(b.name) LIKE ?)"
            params = [like, like, like]
        unread_col = "read_by_staff" if viewer.can_message_anyone() else "read_by_user"
        rows = self.conn.execute(
            "SELECT m.thread_user_id, u.full_name, u.username, u.role, b.name AS barangay_name, "
            "COUNT(*) AS total, SUM(m." + unread_col + " = 0) AS unread, MAX(m.created_at) AS last_at, "
            "(SELECT body FROM messages x WHERE x.thread_user_id = m.thread_user_id "
            " ORDER BY x.created_at DESC, x.id DESC LIMIT 1) AS last_body "
            "FROM messages m JOIN users u ON u.id = m.thread_user_id "
            "LEFT JOIN barangays b ON b.code = u.barangay_code" + where +
            " GROUP BY m.thread_user_id ORDER BY last_at DESC", params).fetchall()
        return [dict(r) for r in rows]

    def unread_count(self, viewer) -> int:
        if viewer.can_message_anyone():
            row = self.conn.execute("SELECT COUNT(*) AS n FROM messages WHERE read_by_staff = 0").fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM messages WHERE thread_user_id = ? "
                                    "AND read_by_user = 0", (viewer.id,)).fetchone()
        return row["n"]

    # ---- writing ----
    def send(self, sender, thread_user_id: int, body, *, now: datetime | None = None) -> dict:
        text = clean_body(body)
        self._check_access(sender, thread_user_id)
        contact = self.contact(thread_user_id) if sender.can_message_anyone() else None
        from_office = sender.can_message_anyone()
        created = (now or datetime.now()).isoformat(timespec="seconds")
        cur = self.conn.execute(
            "INSERT INTO messages (thread_user_id, sender_id, body, created_at, read_by_staff, read_by_user) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (thread_user_id, sender.id, text, created, 1 if from_office else 0, 0 if from_office else 1))
        message_id = cur.lastrowid
        self.conn.commit()
        if contact and contact["email"]:
            subject = f"Message from the MSWDO office ({self.config.get('MUNICIPALITY_NAME', '')})".replace(" ()", "")
            if send_copy(self.config, contact["email"], subject, text):
                self.conn.execute("UPDATE messages SET emailed = 1 WHERE id = ?", (message_id,))
                self.conn.commit()
        return dict(self.conn.execute(MESSAGE_SELECT + "WHERE m.id = ?", (message_id,)).fetchone())
