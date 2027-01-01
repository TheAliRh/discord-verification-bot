"""Tests for bot.py's environment configuration."""

import pytest

from bot import get_oauth_server_port


def test_port_defaults_to_8080_when_missing(monkeypatch):
    monkeypatch.delenv("OAUTH_SERVER_PORT", raising=False)

    assert get_oauth_server_port() == 8080


@pytest.mark.parametrize("raw_port, expected", [("8080", 8080), ("3000", 3000)])
def test_valid_port_is_accepted(monkeypatch, raw_port, expected):
    monkeypatch.setenv("OAUTH_SERVER_PORT", raw_port)

    assert get_oauth_server_port() == expected


@pytest.mark.parametrize("raw_port", ["abc", "0", "65536"])
def test_invalid_port_exits_with_clear_error(monkeypatch, raw_port):
    monkeypatch.setenv("OAUTH_SERVER_PORT", raw_port)

    with pytest.raises(SystemExit, match="Invalid OAUTH_SERVER_PORT"):
        get_oauth_server_port()
