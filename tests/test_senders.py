from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from core import email_sender, sms_sender


async def test_email_not_configured_by_default(monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_USERNAME", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    assert email_sender.is_configured() is False

    with pytest.raises(email_sender.EmailNotConfigured):
        await email_sender.send_verification_email("test@example.com", "ABC123", "Test Guild")


async def test_email_configured_when_all_vars_set(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_USERNAME", "user@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "password")
    assert email_sender.is_configured() is True


async def test_sms_not_configured_by_default(monkeypatch):
    monkeypatch.delenv("TWILIO_ACCOUNT_SID", raising=False)
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("TWILIO_FROM_NUMBER", raising=False)
    assert sms_sender.is_configured() is False

    with pytest.raises(sms_sender.SMSNotConfigured):
        await sms_sender.send_verification_sms("+14155551234", "ABC123", "Test Guild")


async def test_sms_configured_when_all_vars_set(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "sid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+15005550006")
    assert sms_sender.is_configured() is True


def test_smtp_port_defaults_to_587_when_missing(monkeypatch):
    monkeypatch.delenv("SMTP_PORT", raising=False)

    assert email_sender.get_smtp_port() == 587


@pytest.mark.parametrize("raw_port, expected", [("587", 587), ("465", 465)])
def test_valid_smtp_port_is_accepted(monkeypatch, raw_port, expected):
    monkeypatch.setenv("SMTP_PORT", raw_port)

    assert email_sender.get_smtp_port() == expected


@pytest.mark.parametrize("raw_port", ["abc", "0", "65536"])
def test_invalid_smtp_port_raises_clear_error(monkeypatch, raw_port):
    monkeypatch.setenv("SMTP_PORT", raw_port)

    with pytest.raises(ValueError, match="Invalid SMTP_PORT"):
        email_sender.get_smtp_port()


# --- Network failures and timeouts ---


@pytest.fixture
def smtp_env(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_USERNAME", "user@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "smtp-secret")
    monkeypatch.setattr(email_sender, "_SMTP_TIMEOUT_SECONDS", 0.2)


@pytest.fixture
def twilio_env(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "sid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-secret")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+15005550006")
    monkeypatch.setattr(sms_sender, "_TIMEOUT_SECONDS", 0.2)


def use_twilio_port(monkeypatch, port):
    monkeypatch.setattr(sms_sender, "_TWILIO_API_URL", f"http://127.0.0.1:{port}/{{sid}}")


@pytest.mark.parametrize("server", ["silent_server", "closed_port"])
async def test_email_network_failure_raises_send_error(request, monkeypatch, smtp_env, server):
    monkeypatch.setenv("SMTP_PORT", str(request.getfixturevalue(server)))

    with pytest.raises(email_sender.EmailSendError) as error:
        await email_sender.send_verification_email("a@example.com", "ABC123", "Guild")

    assert "smtp-secret" not in str(error.value)


async def test_email_success_passes_explicit_timeout(monkeypatch, smtp_env):
    send = AsyncMock()
    monkeypatch.setattr(email_sender.aiosmtplib, "send", send)

    await email_sender.send_verification_email("a@example.com", "ABC123", "Guild")

    send.assert_awaited_once()
    assert send.await_args.kwargs["timeout"] == 0.2


@pytest.mark.parametrize("server", ["silent_server", "closed_port"])
async def test_sms_network_failure_raises_connection_error(
    request, monkeypatch, twilio_env, server
):
    use_twilio_port(monkeypatch, request.getfixturevalue(server))

    with pytest.raises(sms_sender.SMSConnectionError) as error:
        await sms_sender.send_verification_sms("+14155551234", "123456", "Guild")

    assert "twilio-secret" not in str(error.value)


@pytest.mark.parametrize("status", [201, 400])
async def test_sms_response_status_is_still_honoured(monkeypatch, twilio_env, status):
    async def handler(request):
        return web.Response(status=status)

    app = web.Application()
    app.router.add_post("/sid", handler)
    async with TestServer(app) as server:
        use_twilio_port(monkeypatch, server.port)
        send = sms_sender.send_verification_sms("+14155551234", "123456", "Guild")

        if status < 300:
            await send
        else:
            with pytest.raises(sms_sender.SMSSendError):
                await send
