"""Send reports through Gmail SMTP (app password)."""
from __future__ import annotations

import logging
import mimetypes
import smtplib
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from jobportal.config import Secrets

log = logging.getLogger(__name__)


def send_email(html_body: str, subject: str, secrets: Secrets, email_cfg: dict,
               attachments: list[Path] | None = None, plain_body: str = "") -> bool:
    if not email_cfg.get("enabled", True):
        log.info("Email disabled in settings.yaml")
        return False
    if not (secrets.gmail_address and secrets.gmail_app_password):
        log.warning("Email skipped: GMAIL_ADDRESS / GMAIL_APP_PASSWORD secrets are not set")
        return False
    recipients = secrets.email_to or [secrets.gmail_address]

    msg = MIMEMultipart("mixed")
    msg["From"] = secrets.gmail_address
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(plain_body or "Your job briefing is attached.", "plain"))
    alt.attach(MIMEText(html_body, "html"))
    msg.attach(alt)
    for path in attachments or []:
        if not path or not Path(path).exists():
            continue
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        part = MIMEBase(maintype, subtype)
        part.set_payload(Path(path).read_bytes())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", "attachment", filename=Path(path).name)
        msg.attach(part)

    host, port = email_cfg.get("smtp_host", "smtp.gmail.com"), int(email_cfg.get("smtp_port", 587))
    with smtplib.SMTP(host, port, timeout=60) as smtp:
        smtp.ehlo()
        smtp.starttls()
        # App Passwords are shown as "abcd efgh ijkl mnop"; copying can bring normal or no-break spaces — drop all.
        smtp.login(secrets.gmail_address, "".join(secrets.gmail_app_password.split()))
        smtp.sendmail(secrets.gmail_address, recipients, msg.as_string())
    log.info("Email sent to %s", recipients)
    return True
