"""
Shared email sending, used by modules/email_verification.py.

Credentials are bot-wide, loaded from environment variables - NOT stored in
per-guild settings, because:
  1. One bot sends from one address regardless of which server triggered it.
  2. Per-guild settings are readable in full via /verify-view; SMTP
     credentials must never end up in that JSON dump.

Credentials are read fresh from os.environ on every call, not cached into
module-level constants at import time. Reading them at import time would
freeze whatever value existed in os.environ at the moment this module was
FIRST imported - if that happens before .env has been loaded (e.g. because
some other module imports this one, directly or transitively, before the
entry point calls load_dotenv()), the credentials would be permanently
None regardless of what's actually in .env. Reading them lazily means
import order can never cause this class of bug again.
"""

import os
from email.message import EmailMessage

import aiosmtplib

# Applies to each step of the SMTP conversation (connect, TLS, login, send),
# not to the send as a whole. Without it, aiosmtplib waits 60 seconds per step.
_SMTP_TIMEOUT_SECONDS: float = 10


class EmailNotConfigured(Exception):
    """Raised when SMTP credentials are missing from .env."""


class EmailSendError(Exception):
    """Raised when the SMTP server can't be reached, times out, or rejects the email."""


def is_configured() -> bool:
    return all([os.getenv("SMTP_HOST"), os.getenv("SMTP_USERNAME"), os.getenv("SMTP_PASSWORD")])


def get_smtp_port() -> int:
    """Read SMTP_PORT, raising a clear ValueError if it isn't a valid TCP port."""
    raw_port = os.getenv("SMTP_PORT", "587")

    try:
        port = int(raw_port)
    except ValueError:
        raise ValueError("Invalid SMTP_PORT: must be an integer between 1 and 65535.") from None

    if not 1 <= port <= 65535:
        raise ValueError("Invalid SMTP_PORT: must be between 1 and 65535.")

    return port


async def send_verification_email(to_address: str, code: str, guild_name: str) -> None:
    if not is_configured():
        raise EmailNotConfigured("SMTP_HOST / SMTP_USERNAME / SMTP_PASSWORD are not set in .env")

    smtp_host = os.getenv("SMTP_HOST")
    smtp_username = os.getenv("SMTP_USERNAME")
    smtp_password = os.getenv("SMTP_PASSWORD")
    smtp_port = get_smtp_port()
    smtp_from_address = os.getenv("SMTP_FROM_ADDRESS", smtp_username)

    message = EmailMessage()
    message["From"] = smtp_from_address
    message["To"] = to_address
    message["Subject"] = f"Your verification code for {guild_name}"
    message.set_content(
        f"Your verification code is: {code}\n\n"
        "This code expires in 5 minutes. If you didn't request this, you can ignore this email."
    )

    try:
        await aiosmtplib.send(
            message,
            hostname=smtp_host,
            port=smtp_port,
            username=smtp_username,
            password=smtp_password,
            start_tls=True,
            timeout=_SMTP_TIMEOUT_SECONDS,
        )
    except (aiosmtplib.SMTPException, OSError) as exc:  # OSError includes TimeoutError
        raise EmailSendError(f"Could not send email ({type(exc).__name__})") from exc
