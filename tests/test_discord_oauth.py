from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from core import discord_oauth
from web import server as web_server


def test_is_configured_false_when_env_vars_unset(monkeypatch):
    monkeypatch.delenv("DISCORD_CLIENT_ID", raising=False)
    monkeypatch.delenv("DISCORD_CLIENT_SECRET", raising=False)
    assert discord_oauth.is_configured() is False


def test_is_configured_true_when_both_set(monkeypatch):
    monkeypatch.setenv("DISCORD_CLIENT_ID", "some-id")
    monkeypatch.setenv("DISCORD_CLIENT_SECRET", "some-secret")
    assert discord_oauth.is_configured() is True


def test_build_authorize_url_raises_when_not_configured(monkeypatch):
    monkeypatch.delenv("DISCORD_CLIENT_ID", raising=False)
    with pytest.raises(discord_oauth.OAuthNotConfigured):
        discord_oauth.build_authorize_url("some-state")


def test_build_authorize_url_contains_expected_params(monkeypatch):
    monkeypatch.setenv("DISCORD_CLIENT_ID", "my-client-id")
    monkeypatch.setenv("DISCORD_CLIENT_SECRET", "my-secret")
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "http://localhost:8080/oauth/callback")

    url = discord_oauth.build_authorize_url("abc123")

    assert "client_id=my-client-id" in url
    assert "state=abc123" in url
    assert "response_type=code" in url
    assert "scope=identify" in url


# --- Network requests: success, timeouts and failures ---


def point_at(monkeypatch, port):
    monkeypatch.setattr(discord_oauth, "_TOKEN_URL", f"http://127.0.0.1:{port}/token")
    monkeypatch.setattr(discord_oauth, "_USER_URL", f"http://127.0.0.1:{port}/user")
    monkeypatch.setattr(discord_oauth, "_TIMEOUT_SECONDS", 0.2)


@pytest.mark.parametrize("server", ["silent_server", "closed_port"])
@pytest.mark.parametrize(
    "call", [discord_oauth.exchange_code_for_token, discord_oauth.fetch_discord_user]
)
async def test_network_failure_raises_request_error(request, monkeypatch, server, call):
    point_at(monkeypatch, request.getfixturevalue(server))

    with pytest.raises(discord_oauth.OAuthRequestError) as error:
        await call("secret-value")

    assert "secret-value" not in str(error.value)


async def test_token_exchange_and_user_lookup_succeed(monkeypatch):
    async def token(request):
        return web.json_response({"access_token": "abc"})

    async def user(request):
        assert request.headers["Authorization"] == "Bearer abc"
        return web.json_response({"id": "1"})

    app = web.Application()
    app.router.add_post("/token", token)
    app.router.add_get("/user", user)
    async with TestServer(app) as server:
        point_at(monkeypatch, server.port)

        access_token = await discord_oauth.exchange_code_for_token("code")

        assert await discord_oauth.fetch_discord_user(access_token) == {"id": "1"}


async def test_callback_shows_generic_page_when_discord_is_unreachable(monkeypatch, closed_port):
    point_at(monkeypatch, closed_port)
    monkeypatch.setattr(web_server, "consume_state", lambda token: {"user_id": 1, "guild_id": 2})
    request = SimpleNamespace(app={"bot": None}, query={"code": "c", "state": "s"})

    response = await web_server.oauth_callback(request)

    assert response.status == 502
    assert "Please try again" in response.text
    assert "OAuthRequestError" not in response.text
