"""
Regression matrix for the four challenge-based methods, driven through each
method's real "enter the code" modal.
"""

import time
from itertools import permutations
from unittest.mock import AsyncMock

import pytest

import modules.email_verification as email_mod
import modules.phone_verification as phone_mod
from core import challenge_store
from core.challenge_store import store_challenge
from modules.captcha import CaptchaModal
from modules.image_captcha import ImageCaptchaModal
from tests.conftest import FakeGuild, FakeInteraction, FakeMember, FakeRole

ROLE_ID = 100
SETTINGS = {"verified_role_id": ROLE_ID}
CODE = "ABC234"

MODALS = {
    "captcha": lambda: CaptchaModal(CODE, SETTINGS),
    "image_captcha": lambda: ImageCaptchaModal(SETTINGS),
    "email": lambda: email_mod.EnterEmailCodeModal(SETTINGS),
    "phone": lambda: phone_mod.EnterPhoneCodeModal(SETTINGS),
}

all_methods = pytest.mark.parametrize("method", MODALS)


async def submit(method, answer, guild_id=1000, user_id=1):
    interaction = FakeInteraction(
        user=FakeMember(user_id=user_id),
        guild=FakeGuild(guild_id=guild_id, roles=[FakeRole(ROLE_ID)]),
    )
    modal = MODALS[method]()
    modal.answer._value = answer
    await modal.on_submit(interaction)
    return interaction


def assert_granted(interaction):
    assert interaction.user.added_roles == [ROLE_ID]


def assert_denied(interaction, reason):
    assert interaction.user.added_roles == []
    assert interaction.response.sent[0].startswith("❌")
    assert reason in interaction.response.sent[0]


@all_methods
async def test_correct_code_grants_role(method):
    store_challenge(1000, 1, method, CODE)

    assert_granted(await submit(method, CODE))


@all_methods
async def test_wrong_code_is_denied_and_uses_up_the_challenge(method):
    store_challenge(1000, 1, method, CODE)

    assert_denied(await submit(method, "WRONG2"), "didn't match")
    assert_denied(await submit(method, CODE), "No active code")


@all_methods
async def test_code_cannot_be_reused(method):
    store_challenge(1000, 1, method, CODE)

    assert_granted(await submit(method, CODE))
    assert_denied(await submit(method, CODE), "No active code")


@all_methods
async def test_expired_code_is_denied(method, monkeypatch):
    store_challenge(1000, 1, method, CODE)
    later = time.time() + challenge_store._DEFAULT_TTL_SECONDS + 1
    monkeypatch.setattr(challenge_store.time, "time", lambda: later)

    assert_denied(await submit(method, CODE), "expired")


@all_methods
@pytest.mark.parametrize("other", [{"user_id": 2}, {"guild_id": 2000}], ids=["user", "guild"])
async def test_code_does_not_cross_users_or_guilds(method, other):
    store_challenge(1000, 1, method, CODE)

    assert_denied(await submit(method, CODE, **other), "No active code")
    assert_granted(await submit(method, CODE))  # the owner's code is untouched


@pytest.mark.parametrize("source, target", permutations(MODALS, 2))
async def test_code_does_not_cross_methods(source, target):
    store_challenge(1000, 1, source, CODE)

    assert_denied(await submit(target, CODE), "No active code")
    assert_granted(await submit(source, CODE))


@pytest.mark.parametrize(
    "module, modal_class, field, sender, destination, method",
    [
        (
            email_mod,
            email_mod.EmailAddressModal,
            "email",
            "send_verification_email",
            "user@example.com",
            "email",
        ),
        (
            phone_mod,
            phone_mod.PhoneNumberModal,
            "phone_number",
            "send_verification_sms",
            "+14155551234",
            "phone",
        ),
    ],
    ids=["email", "phone"],
)
async def test_delivered_code_grants_role(
    monkeypatch, module, modal_class, field, sender, destination, method
):
    send = AsyncMock()
    monkeypatch.setattr(module, sender, send)
    modal = modal_class({**SETTINGS, "method_settings": {}})
    getattr(modal, field)._value = destination

    await modal.on_submit(
        FakeInteraction(user=FakeMember(user_id=1), guild=FakeGuild(guild_id=1000))
    )

    delivered_code = send.await_args.args[1]
    assert_granted(await submit(method, delivered_code))
