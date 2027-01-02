"""
Shared SMS sending, used by modules/phone_verification.py.

Uses Twilio's REST API directly via aiohttp rather than Twilio's official
SDK, since that SDK is synchronous and would block the bot's event loop on
every send. Credentials are bot-wide, loaded from .env - same reasoning as
core/email_sender.py: they must never end up in per-guild settings, which
/verify-view dumps in full.

Credentials are read fresh from os.environ on every call rather than cached
as module-level constants at import time - see core/email_sender.py's
docstring for why that matters (import-order fragility).

Requires a Twilio account (paid, per-message cost) with a verified sender
number capable of sending SMS in the destination country.
"""

import os

import aiohttp

_TWILIO_API_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
# Limit for the whole request. aiohttp's own default is 5 minutes.
_TIMEOUT_SECONDS: float = 10


class SMSNotConfigured(Exception):
    """Raised when Twilio credentials are missing from .env."""


class SMSSendError(Exception):
    """Raised when Twilio's API rejects the request (bad number, insufficient funds, etc.)."""


class SMSConnectionError(Exception):
    """Raised when Twilio can't be reached or doesn't answer in time.

    Deliberately not a subclass of SMSSendError: that one tells the user to
    check their number, which would be misleading for a network problem.
    """


def is_configured() -> bool:
    return all(
        [
            os.getenv("TWILIO_ACCOUNT_SID"),
            os.getenv("TWILIO_AUTH_TOKEN"),
            os.getenv("TWILIO_FROM_NUMBER"),
        ]
    )


async def send_verification_sms(to_number: str, code: str, guild_name: str) -> None:
    if not is_configured():
        raise SMSNotConfigured(
            "TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_FROM_NUMBER are not set in .env"
        )

    account_sid = os.getenv("TWILIO_ACCOUNT_SID")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN")
    from_number = os.getenv("TWILIO_FROM_NUMBER")
    # is_configured() already confirmed these are non-None, but mypy can't
    # infer that from a separate function call - narrow explicitly.
    assert account_sid is not None and auth_token is not None and from_number is not None

    url = _TWILIO_API_URL.format(sid=account_sid)
    body = {
        "To": to_number,
        "From": from_number,
        "Body": f"Your verification code for {guild_name} is: {code}",
    }
    auth = aiohttp.BasicAuth(account_sid, auth_token)

    timeout = aiohttp.ClientTimeout(total=_TIMEOUT_SECONDS)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, data=body, auth=auth) as response:
                if response.status >= 300:
                    error_text = await response.text()
                    raise SMSSendError(f"Twilio returned {response.status}: {error_text}")
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise SMSConnectionError(f"Could not reach Twilio ({type(exc).__name__})") from exc
