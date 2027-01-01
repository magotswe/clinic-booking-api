from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def _smtp_config() -> dict | None:
    host = os.getenv("SMTP_HOST")
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASSWORD")
    from_email = os.getenv("FROM_EMAIL") or user
    if not (host and user and password and from_email):
        return None
    return {
        "host": host,
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": user,
        "password": password,
        "from_email": from_email,
        "use_tls": os.getenv("SMTP_USE_TLS", "true").lower() not in {"0", "false", "no"},
    }


def send_welcome_email(to_email: str, patient_name: str) -> None:
    """Send a welcome email. No-op if SMTP is not configured. Never raises."""
    config = _smtp_config()
    if not config:
        logger.info("SMTP not configured; skipping welcome email to %s", to_email)
        return

    msg = EmailMessage()
    msg["Subject"] = "Welcome to Clinic Booking"
    msg["From"] = config["from_email"]
    msg["To"] = to_email
    msg.set_content(
        f"Hi {patient_name},\n\n"
        "Your Clinic Booking account has been created successfully.\n\n"
        "You can now sign in to book, view, reschedule, or cancel appointments.\n\n"
        "Thank you,\n"
        "Clinic Booking Team"
    )

    try:
        with smtplib.SMTP(config["host"], config["port"], timeout=20) as smtp:
            if config["use_tls"]:
                smtp.starttls()
            smtp.login(config["user"], config["password"])
            smtp.send_message(msg)
        logger.info("Welcome email sent to %s", to_email)
    except Exception:
        logger.exception("Failed to send welcome email to %s", to_email)
