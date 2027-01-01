from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

import httpx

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


def _send_via_resend(to_email: str, patient_name: str) -> bool:
    """Send via Resend API (HTTPS). Returns True if attempted/configured."""
    api_key = os.getenv("RESEND_API_KEY")
    from_email = os.getenv("FROM_EMAIL") or os.getenv("RESEND_FROM")
    if not (api_key and from_email):
        return False

    payload = {
        "from": from_email,
        "to": [to_email],
        "subject": "Welcome to Clinic Booking",
        "text": (
            f"Hi {patient_name},\n\n"
            "Your Clinic Booking account has been created successfully.\n\n"
            "You can now sign in to book, view, reschedule, or cancel appointments.\n\n"
            "Thank you,\n"
            "Clinic Booking Team"
        ),
    }
    try:
        resp = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=20,
        )
        if resp.status_code >= 200 and resp.status_code < 300:
            logger.info("Welcome email sent via Resend to %s", to_email)
        else:
            logger.error("Resend email failed (%s): %s", resp.status_code, resp.text)
    except Exception:
        logger.exception("Failed to send welcome email via Resend to %s", to_email)
    return True


def _send_via_smtp(to_email: str, patient_name: str) -> bool:
    """Send via SMTP. Returns True if attempted/configured."""
    config = _smtp_config()
    if not config:
        return False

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
        logger.info("Welcome email sent via SMTP to %s", to_email)
    except Exception:
        logger.exception("Failed to send welcome email via SMTP to %s", to_email)
    return True


def send_welcome_email(to_email: str, patient_name: str) -> None:
    """Send a welcome email. Prefers Resend (HTTPS), falls back to SMTP. Never raises."""
    if _send_via_resend(to_email, patient_name):
        return
    if _send_via_smtp(to_email, patient_name):
        return
    logger.info("No email provider configured; skipping welcome email to %s", to_email)
