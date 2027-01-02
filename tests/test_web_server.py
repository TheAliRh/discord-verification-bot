import time
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from aiohttp import web

import web.server as server_module
from core import oauth_state
from core.oauth_state import create_state
from tests.conftest import FakeGuild, FakeMember, FakeRole


class FakeBot:
    def __init__(self, guild):
        self._guild = guild

    def get_guild(self, gid):
        return self._guild


@pytest.fixture
async def running_server(settings_manager_instance, monkeypatch):
    """Starts a real local server on a fixed test port, backed by a real (throwaway)
    SettingsManager.
    """
    import settings as settings_pkg

    monkeypatch.setattr(settings_pkg, "settings_manager", settings_manager_instance)
    monkeypatch.setattr(server_module, "settings_manager", settings_manager_instance)

    verified_role = FakeRole(555)
    member = FakeMember(user_id=888)
    guild = FakeGuild(guild_id=777, roles=[verified_role], member=member)
    bot = FakeBot(guild)

    await settings_manager_instance.update(777, {"verified_role_id": 555})

    app = server_module.create_app(bot)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 8123)
    await site.start()

    yield "http://127.0.0.1:8123", member

    await runner.cleanup()


async def test_missing_code_and_state_returns_400(running_server):
    base_url, _ = running_server
    async with aiohttp.ClientSession() as client:
        async with client.get(f"{base_url}/oauth/callback") as resp:
            assert resp.status == 400


async def test_invalid_state_token_returns_400(running_server):
    base_url, _ = running_server
    async with aiohttp.ClientSession() as client:
        async with client.get(f"{base_url}/oauth/callback?code=abc&state=bogus") as resp:
            assert resp.status == 400
            text = await resp.text()
            assert "expired" in text.lower()


async def test_full_flow_with_matching_identity_grants_role(running_server):
    base_url, member = running_server
    state = create_state(guild_id=777, user_id=888)

    with (
        patch.object(
            server_module,
            "exchange_code_for_token",
            AsyncMock(return_value="fake-token"),
        ),
        patch.object(
            server_module,
            "fetch_discord_user",
            AsyncMock(return_value={"id": "888", "username": "tester"}),
        ),
    ):
        async with aiohttp.ClientSession() as client:
            async with client.get(
                f"{base_url}/oauth/callback?code=real-code&state={state}"
            ) as resp:
                assert resp.status == 200
                text = await resp.text()
                assert "verified" in text.lower()

    assert 555 in member.added_roles


async def test_identity_mismatch_returns_403(running_server):
    base_url, member = running_server
    state = create_state(guild_id=777, user_id=888)

    with (
        patch.object(
            server_module,
            "exchange_code_for_token",
            AsyncMock(return_value="fake-token"),
        ),
        patch.object(
            server_module,
            "fetch_discord_user",
            AsyncMock(return_value={"id": "999", "username": "someone-else"}),
        ),
    ):
        async with aiohttp.ClientSession() as client:
            async with client.get(
                f"{base_url}/oauth/callback?code=real-code&state={state}"
            ) as resp:
                assert resp.status == 403
                text = await resp.text()
                assert "mismatch" in text.lower()

    assert 555 not in member.added_roles


async def test_replaying_consumed_state_is_rejected(running_server):
    base_url, _ = running_server
    state = create_state(guild_id=777, user_id=888)

    with (
        patch.object(
            server_module,
            "exchange_code_for_token",
            AsyncMock(return_value="fake-token"),
        ),
        patch.object(
            server_module,
            "fetch_discord_user",
            AsyncMock(return_value={"id": "888", "username": "tester"}),
        ),
    ):
        async with aiohttp.ClientSession() as client:
            async with client.get(
                f"{base_url}/oauth/callback?code=real-code&state={state}"
            ) as resp:
                assert resp.status == 200

            async with client.get(
                f"{base_url}/oauth/callback?code=real-code&state={state}"
            ) as resp:
                assert resp.status == 400


# --- Regression matrix: nothing but a valid, fresh, matching authorization grants a role ---


@pytest.fixture
def discord_identity(monkeypatch):
    """Stand in for Discord: every authorization belongs to user 888."""
    exchange = AsyncMock(return_value="fake-token")
    monkeypatch.setattr(server_module, "exchange_code_for_token", exchange)
    monkeypatch.setattr(server_module, "fetch_discord_user", AsyncMock(return_value={"id": "888"}))
    return exchange


async def call_callback(base_url, **params):
    async with aiohttp.ClientSession() as client:
        async with client.get(f"{base_url}/oauth/callback", params=params) as resp:
            return resp.status, await resp.text()


@pytest.mark.parametrize("missing", ["code", "state"])
async def test_missing_single_parameter_is_rejected(running_server, discord_identity, missing):
    base_url, member = running_server
    params = {"code": "abc", "state": create_state(guild_id=777, user_id=888)}
    del params[missing]

    status, text = await call_callback(base_url, **params)

    assert status == 400
    assert "Missing code or state" in text
    assert member.added_roles == []
    discord_identity.assert_not_awaited()


async def test_expired_state_is_rejected(running_server, discord_identity, monkeypatch):
    base_url, member = running_server
    state = create_state(guild_id=777, user_id=888)
    later = time.time() + oauth_state._TTL_SECONDS + 1
    monkeypatch.setattr(oauth_state.time, "time", lambda: later)

    status, text = await call_callback(base_url, code="abc", state=state)

    assert status == 400
    assert "Link expired" in text
    assert member.added_roles == []
    discord_identity.assert_not_awaited()


async def test_reused_state_cannot_grant_the_role_twice(running_server, discord_identity):
    base_url, member = running_server
    state = create_state(guild_id=777, user_id=888)

    first_status, _ = await call_callback(base_url, code="abc", state=state)
    second_status, _ = await call_callback(base_url, code="abc", state=state)

    assert (first_status, second_status) == (200, 400)
    assert member.added_roles == [555]
    discord_identity.assert_awaited_once()


async def test_role_permission_failure_returns_controlled_error(running_server, discord_identity):
    base_url, member = running_server
    member.add_roles_forbidden = True
    state = create_state(guild_id=777, user_id=888)

    status, text = await call_callback(base_url, code="abc", state=state)

    assert status == 400
    assert "Verification failed" in text
    assert member.added_roles == []


async def test_unexpected_role_grant_error_returns_500_without_details(
    running_server, discord_identity, monkeypatch
):
    base_url, member = running_server
    grant = AsyncMock(side_effect=RuntimeError("internal detail"))
    monkeypatch.setattr(server_module.service, "grant_verified_by_id", grant)
    state = create_state(guild_id=777, user_id=888)

    status, text = await call_callback(base_url, code="abc", state=state)

    assert status == 500
    assert "contact a server admin" in text
    assert "internal detail" not in text
    assert member.added_roles == []
