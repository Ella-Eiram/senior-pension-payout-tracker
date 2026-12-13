"""Sends an e-mail copy of a message over SMTP. Off unless MAIL_SERVER is set;
a failed send never blocks the in-app message (the message is already saved)."""
import logging
import smtplib
from email.message import EmailMessage

log = logging.getLogger(__name__)


def mail_enabled(config) -> bool:
    return bool(config.get("MAIL_SERVER") and config.get("MAIL_FROM"))


def send_copy(config, to_address: str, subject: str, body: str) -> bool:
    """Returns True when the e-mail was handed to the SMTP server."""
    if not (mail_enabled(config) and to_address):
        return False
    msg = EmailMessage()
    msg["From"] = config["MAIL_FROM"]
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(config["MAIL_SERVER"], config["MAIL_PORT"],
                          timeout=config.get("EXTERNAL_API_TIMEOUT", 5)) as smtp:
            smtp.starttls()
            if config.get("MAIL_USERNAME"):
                smtp.login(config["MAIL_USERNAME"], config["MAIL_PASSWORD"])
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("E-mail copy to %s not sent: %s", to_address, exc)
        return False
    return True
