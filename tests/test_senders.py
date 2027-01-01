import pytest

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
