"""Account e-mail (registration and password reset).

  disabled     nothing can be sent; the routes that need mail answer 503 (default)
  test_outbox  messages are written as files into a local folder; only in the test environment on the integration database
  smtp         a real mail server
Nothing is ever sent to the institutional staff domain until the operator confirms it is theirs and has a mail service."""
import json
import logging
import secrets
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

from fastapi import HTTPException

from app.core.config import Settings

logger = logging.getLogger("uvicorn.error")


def outbox_dir(settings: Settings) -> Path:
    return Path(settings.account_mail_outbox_dir).expanduser() if settings.account_mail_outbox_dir else Path.home() / ".medmind_outbox"


class AccountMailer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def require_available(self) -> None:
        mode = self.settings.account_mail_mode
        ready = mode == "test_outbox" or (mode == "smtp" and self.settings.smtp_host and self.settings.mail_from)
        if not ready:
            raise HTTPException(status_code=503, detail={"code": "EMAIL_UNAVAILABLE", "message": "Email cannot be sent right now."})

    def send_invitation(self, address: str, token: str) -> None:
        self._send(address, "invitation", "Activate your MedMind account",
                   "Your clinic opened a MedMind account for you. Use this to choose your password "
                   f"(valid for {self.settings.patient_invitation_hours} hours, one use).", token)

    def send_password_reset(self, address: str, token: str) -> None:
        self._send(address, "password_reset", "Reset your MedMind password",
                   f"Use this to choose a new password (valid for {self.settings.password_reset_minutes} minutes, one use). "
                   "If you did not ask for it, ignore this message.", token)

    def _send(self, address: str, kind: str, subject: str, text: str, token: str) -> None:
        settings = self.settings
        if settings.account_mail_mode == "test_outbox":
            folder = outbox_dir(settings)
            folder.mkdir(parents=True, exist_ok=True)
            name = f"{datetime.now(timezone.utc):%Y%m%d_%H%M%S_%f}_{secrets.token_hex(3)}.json"
            (folder / name).write_text(json.dumps({"to": address, "kind": kind, "token": token}), encoding="utf-8")
            return
        self.require_available()
        domain = address.rsplit("@", 1)[-1].lower()
        if domain == settings.staff_email_domain.lower() and not settings.mail_institutional_domain_confirmed:
            logger.warning("account_mail event=suppressed reason=institutional_domain_not_confirmed kind=%s", kind)
            return
        link = f"{settings.account_link_base_url.rstrip('/')}/{kind}#token={token}" if settings.account_link_base_url else None
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = settings.mail_from, address, subject
        message.set_content(f"{text}\n\n{link or 'Code: ' + token}\n")
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            server.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password.get_secret_value() if settings.smtp_password else "")
            server.send_message(message)
