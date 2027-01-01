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


def _send_via_resend(to_email: str, subject: str, body: str) -> bool:
    """Send via Resend API (HTTPS). Returns True if configured/attempted."""
    api_key = os.getenv("RESEND_API_KEY")
    from_email = os.getenv("FROM_EMAIL") or os.getenv("RESEND_FROM")
    if not (api_key and from_email):
        return False

    payload = {
        "from": from_email,
        "to": [to_email],
        "subject": subject,
        "text": body,
    }
    try:
        resp = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=20,
        )
        if 200 <= resp.status_code < 300:
            logger.info("Email sent via Resend to %s: %s", to_email, subject)
        else:
            logger.error("Resend email failed (%s): %s", resp.status_code, resp.text)
    except Exception:
        logger.exception("Failed to send email via Resend to %s", to_email)
    return True


def _send_via_smtp(to_email: str, subject: str, body: str) -> bool:
    """Send via SMTP. Returns True if configured/attempted."""
    config = _smtp_config()
    if not config:
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config["from_email"]
    msg["To"] = to_email
    msg.set_content(body)

    try:
        with smtplib.SMTP(config["host"], config["port"], timeout=20) as smtp:
            if config["use_tls"]:
                smtp.starttls()
            smtp.login(config["user"], config["password"])
            smtp.send_message(msg)
        logger.info("Email sent via SMTP to %s: %s", to_email, subject)
    except Exception:
        logger.exception("Failed to send email via SMTP to %s", to_email)
    return True


def send_email(to_email: str, subject: str, body: str) -> None:
    """Send an email via Resend (preferred) or SMTP. No-op if unconfigured. Never raises."""
    if _send_via_resend(to_email, subject, body):
        return
    if _send_via_smtp(to_email, subject, body):
        return
    logger.info("No email provider configured; skipping email to %s: %s", to_email, subject)


def send_welcome_email(to_email: str, patient_name: str) -> None:
    send_email(
        to_email,
        "Welcome to Clinic Booking",
        f"Hi {patient_name},\n\n"
        "Your Clinic Booking account has been created successfully.\n\n"
        "You can now sign in to book, view, reschedule, or cancel appointments.\n\n"
        "Thank you,\n"
        "Clinic Booking Team",
    )
