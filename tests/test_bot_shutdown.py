"""Tests for VerifyBot.close() and SettingsManager.close()."""

from unittest.mock import AsyncMock

import discord
import pytest
from discord.ext import commands

import bot as bot_module
import settings.manager as manager_module


@pytest.fixture
def cleanup_mocks(monkeypatch):
    """Replace the database and Discord client cleanup with mocks."""
    settings_close = AsyncMock()
    client_close = AsyncMock()
    monkeypatch.setattr(bot_module.settings_manager, "close", settings_close)
    monkeypatch.setattr(commands.Bot, "close", client_close)
    return settings_close, client_close


def make_bot():
    # A fresh instance, so no test touches the shared bot.bot singleton.
    return bot_module.VerifyBot(command_prefix="!", intents=discord.Intents.none())


async def test_close_releases_every_resource(cleanup_mocks):
    settings_close, client_close = cleanup_mocks
    bot = make_bot()
    bot.web_runner = AsyncMock()

    await bot.close()

    bot.web_runner.cleanup.assert_awaited_once()
    settings_close.assert_awaited_once()
    client_close.assert_awaited_once()


async def test_close_without_oauth_runner(cleanup_mocks):
    settings_close, client_close = cleanup_mocks

    await make_bot().close()

    settings_close.assert_awaited_once()
    client_close.assert_awaited_once()


async def test_oauth_cleanup_failure_does_not_skip_the_rest(cleanup_mocks):
    settings_close, client_close = cleanup_mocks
    bot = make_bot()
    bot.web_runner = AsyncMock()
    bot.web_runner.cleanup.side_effect = RuntimeError("runner failed")

    with pytest.raises(RuntimeError, match="runner failed"):
        await bot.close()

    settings_close.assert_awaited_once()
    client_close.assert_awaited_once()


async def test_database_failure_does_not_skip_client_close(cleanup_mocks):
    settings_close, client_close = cleanup_mocks
    settings_close.side_effect = RuntimeError("database failed")

    with pytest.raises(RuntimeError, match="database failed"):
        await make_bot().close()

    client_close.assert_awaited_once()


async def test_settings_manager_close_drops_the_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(manager_module, "DB_PATH", tmp_path / "shutdown.db")
    manager = manager_module.SettingsManager()
    await manager.init()

    await manager.close()
    await manager.close()  # a second call must be harmless

    assert manager._db is None
