from unittest.mock import AsyncMock, patch

import pytest

import modules.email_verification as email_mod
import modules.phone_verification as phone_mod
from core.challenge_store import check_answer
from core.email_sender import EmailSendError
from core.sms_sender import SMSConnectionError
from tests.conftest import FakeInteraction, FakeMember

# --- Email address validation ---


def test_valid_email_addresses_accepted():
    for addr in ["user@example.com", "a.b@sub.domain.co"]:
        assert email_mod._looks_like_email(addr) is True


def test_invalid_email_addresses_rejected():
    for addr in [
        "not-an-email",
        "user@",
        "@example.com",
        "user @example.com",
        "user@example",
        "user@@example.com",
    ]:
        assert email_mod._looks_like_email(addr) is False


# --- Phone number validation (E.164) ---


def test_valid_phone_numbers_accepted():
    for num in ["+14155551234", "+442071838750", "+912212345678"]:
        assert phone_mod._looks_like_phone_number(num) is True


def test_invalid_phone_numbers_rejected():
    for num in [
        "14155551234",
        "+1 415 555 1234",
        "+0123456789",
        "not-a-number",
        "+1",
        "415-555-1234",
    ]:
        assert phone_mod._looks_like_phone_number(num) is False


# --- Rate limiting wired into the actual send flow ---


async def test_email_second_submission_is_rate_limited_and_not_resent():
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    send_mock = AsyncMock()

    with patch.object(email_mod, "send_verification_email", send_mock):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "user@example.com"
        interaction1 = FakeInteraction(user=FakeMember(user_id=42))
        await modal1.on_submit(interaction1)

        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "user@example.com"
        interaction2 = FakeInteraction(user=FakeMember(user_id=42))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 1  # second attempt did not send
    assert "wait" in interaction2.followup.sent[0].lower()


async def test_email_different_users_are_not_rate_limited_by_each_other():
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    send_mock = AsyncMock()

    with patch.object(email_mod, "send_verification_email", send_mock):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "user@example.com"
        await modal1.on_submit(FakeInteraction(user=FakeMember(user_id=1)))

        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "other@example.com"
        await modal2.on_submit(FakeInteraction(user=FakeMember(user_id=2)))

    assert send_mock.call_count == 2


async def test_phone_second_submission_is_rate_limited_and_not_resent():
    settings = {"method_settings": {"phone": {"length": 6, "cooldown_seconds": 60}}}
    send_mock = AsyncMock()

    with patch.object(phone_mod, "send_verification_sms", send_mock):
        modal1 = phone_mod.PhoneNumberModal(settings)
        modal1.phone_number._value = "+14155551234"
        interaction1 = FakeInteraction(user=FakeMember(user_id=55))
        await modal1.on_submit(interaction1)

        modal2 = phone_mod.PhoneNumberModal(settings)
        modal2.phone_number._value = "+14155551234"
        interaction2 = FakeInteraction(user=FakeMember(user_id=55))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 1
    assert "wait" in interaction2.followup.sent[0].lower()


async def test_email_not_configured_gives_clear_message():
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}

    with patch.object(
        email_mod,
        "send_verification_email",
        AsyncMock(side_effect=email_mod.EmailNotConfigured()),
    ):
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "user@example.com"
        interaction = FakeInteraction(user=FakeMember(user_id=1))
        await modal.on_submit(interaction)

    assert "isn't fully set up" in interaction.followup.sent[0]


# --- The actual bug being fixed: a failed send must not burn the cooldown ---


async def test_email_failed_send_does_not_rate_limit_immediate_retry():
    """
    Regression test: previously the rate limit was recorded BEFORE attempting
    the send, so a failure (SMTP down, misconfigured, etc.) would still lock
    the user out for the full cooldown even though no email was ever sent.
    """
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    same_user = FakeMember(user_id=42)

    failing_send = AsyncMock(side_effect=RuntimeError("simulated SMTP failure"))
    with patch.object(email_mod, "send_verification_email", failing_send):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "user@example.com"
        interaction1 = FakeInteraction(user=same_user)
        await modal1.on_submit(interaction1)

    assert "went wrong" in interaction1.followup.sent[0].lower()

    # Immediately retry - must NOT be rate-limited, since nothing was actually sent
    working_send = AsyncMock()
    with patch.object(email_mod, "send_verification_email", working_send):
        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "user@example.com"
        interaction2 = FakeInteraction(user=same_user)
        await modal2.on_submit(interaction2)

    assert working_send.call_count == 1  # the retry actually attempted to send
    assert "wait" not in interaction2.followup.sent[0].lower()
    assert "Sent a code" in interaction2.followup.sent[0]


async def test_email_not_configured_does_not_rate_limit_retry():
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    same_user = FakeMember(user_id=43)

    with patch.object(
        email_mod,
        "send_verification_email",
        AsyncMock(side_effect=email_mod.EmailNotConfigured()),
    ):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "user@example.com"
        await modal1.on_submit(FakeInteraction(user=same_user))

    working_send = AsyncMock()
    with patch.object(email_mod, "send_verification_email", working_send):
        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "user@example.com"
        interaction2 = FakeInteraction(user=same_user)
        await modal2.on_submit(interaction2)

    assert working_send.call_count == 1
    assert "wait" not in interaction2.followup.sent[0].lower()


async def test_phone_failed_send_does_not_rate_limit_immediate_retry():
    settings = {"method_settings": {"phone": {"length": 6, "cooldown_seconds": 60}}}
    same_user = FakeMember(user_id=77)

    failing_send = AsyncMock(side_effect=phone_mod.SMSSendError("Twilio rejected the number"))
    with patch.object(phone_mod, "send_verification_sms", failing_send):
        modal1 = phone_mod.PhoneNumberModal(settings)
        modal1.phone_number._value = "+14155551234"
        interaction1 = FakeInteraction(user=same_user)
        await modal1.on_submit(interaction1)

    assert "couldn't send" in interaction1.followup.sent[0].lower()

    working_send = AsyncMock()
    with patch.object(phone_mod, "send_verification_sms", working_send):
        modal2 = phone_mod.PhoneNumberModal(settings)
        modal2.phone_number._value = "+14155551234"
        interaction2 = FakeInteraction(user=same_user)
        await modal2.on_submit(interaction2)

    assert working_send.call_count == 1  # the retry actually attempted to send
    assert "wait" not in interaction2.followup.sent[0].lower()
    assert "Sent a code" in interaction2.followup.sent[0]


async def test_email_successful_send_still_enforces_the_cooldown():
    """The mirror case: a send that DOES succeed must still rate-limit the next attempt."""
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    same_user = FakeMember(user_id=99)

    send_mock = AsyncMock()
    with patch.object(email_mod, "send_verification_email", send_mock):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "user@example.com"
        await modal1.on_submit(FakeInteraction(user=same_user))

        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "user@example.com"
        interaction2 = FakeInteraction(user=same_user)
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 1  # second attempt correctly blocked
    assert "wait" in interaction2.followup.sent[0].lower()


# --- The actual bug being fixed: a failed send must leave no active challenge ---


async def test_email_failed_send_leaves_no_active_challenge():
    """
    Regression test: previously the challenge was stored BEFORE attempting
    delivery, so a failed send (SMTP down, etc.) would leave a valid,
    checkable code sitting active for an email the user never received.
    """
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    member = FakeMember(user_id=201)
    guild_id = 1000  # FakeGuild's default id

    with patch.object(
        email_mod,
        "send_verification_email",
        AsyncMock(side_effect=RuntimeError("simulated SMTP failure")),
    ):
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "user@example.com"
        await modal.on_submit(FakeInteraction(user=member))

    # No challenge should exist at all - not even a guessable/expired stub
    passed, reason = check_answer(guild_id, member.id, "email", "ANYTHING")
    assert passed is False
    assert reason == "No active code found. Click Verify to get a new one."


async def test_email_not_configured_leaves_no_active_challenge():
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    member = FakeMember(user_id=202)
    guild_id = 1000

    with patch.object(
        email_mod,
        "send_verification_email",
        AsyncMock(side_effect=email_mod.EmailNotConfigured()),
    ):
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "user@example.com"
        await modal.on_submit(FakeInteraction(user=member))

    passed, reason = check_answer(guild_id, member.id, "email", "ANYTHING")
    assert passed is False
    assert reason == "No active code found. Click Verify to get a new one."


async def test_email_successful_send_does_leave_an_active_challenge():
    """The mirror case: a genuinely successful send SHOULD leave a checkable challenge."""
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    member = FakeMember(user_id=203)
    guild_id = 1000

    sent_codes = {}

    async def capture_send(address, code, guild_name):
        sent_codes["code"] = code

    with patch.object(email_mod, "send_verification_email", capture_send):
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "user@example.com"
        await modal.on_submit(FakeInteraction(user=member))

    assert "code" in sent_codes
    passed, reason = check_answer(guild_id, member.id, "email", sent_codes["code"])
    assert passed is True
    assert reason is None


async def test_phone_failed_send_leaves_no_active_challenge():
    settings = {"method_settings": {"phone": {"length": 6, "cooldown_seconds": 60}}}
    member = FakeMember(user_id=204)
    guild_id = 1000

    with patch.object(
        phone_mod,
        "send_verification_sms",
        AsyncMock(side_effect=phone_mod.SMSSendError("rejected")),
    ):
        modal = phone_mod.PhoneNumberModal(settings)
        modal.phone_number._value = "+14155551234"
        await modal.on_submit(FakeInteraction(user=member))

    passed, reason = check_answer(guild_id, member.id, "phone", "ANYTHING")
    assert passed is False
    assert reason == "No active code found. Click Verify to get a new one."


# --- The actual feature being added: destination-based limits, independent of per-user limits ---


async def test_email_two_different_discord_accounts_same_destination_are_blocked(
    monkeypatch,
):
    """
    The gap being fixed: per-(guild,user) limiting alone lets many DIFFERENT
    Discord accounts all send codes to the SAME real inbox in a burst. Two
    different users targeting the same address must be blocked on the
    second attempt, even though each user is within their own per-user limit.
    """
    from tests.conftest import FakeGuild

    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}

    send_mock = AsyncMock()
    with patch.object(email_mod, "send_verification_email", send_mock):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "victim@example.com"
        await modal1.on_submit(
            FakeInteraction(user=FakeMember(user_id=1), guild=FakeGuild(guild_id=100))
        )

        # A completely different Discord account, in a completely different
        # guild, targeting the SAME email address.
        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "victim@example.com"
        interaction2 = FakeInteraction(user=FakeMember(user_id=2), guild=FakeGuild(guild_id=200))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 1  # second send was blocked
    assert "used very recently" in interaction2.followup.sent[0]


async def test_email_destination_key_is_case_insensitive():
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}

    send_mock = AsyncMock()
    with patch.object(email_mod, "send_verification_email", send_mock):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "Victim@Example.COM"
        await modal1.on_submit(FakeInteraction(user=FakeMember(user_id=1)))

        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "victim@example.com"  # same address, different casing
        interaction2 = FakeInteraction(user=FakeMember(user_id=2))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 1
    assert "used very recently" in interaction2.followup.sent[0]


async def test_email_different_destinations_are_independent():
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}

    send_mock = AsyncMock()
    with patch.object(email_mod, "send_verification_email", send_mock):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "person-a@example.com"
        await modal1.on_submit(FakeInteraction(user=FakeMember(user_id=1)))

        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "person-b@example.com"  # genuinely different address
        interaction2 = FakeInteraction(user=FakeMember(user_id=2))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 2  # both sends went through - different destinations


async def test_email_destination_cooldown_ignores_guild_cooldown_setting(monkeypatch):
    """
    The destination limit must NOT trust a guild's own (admin-configurable)
    cooldown_seconds - a careless or malicious guild owner setting it to 1
    second must not weaken the protection for a third party's inbox.
    """
    from tests.conftest import FakeGuild

    monkeypatch.setenv("DESTINATION_COOLDOWN_SECONDS", "9999")

    # This guild sets an extremely permissive per-user cooldown...
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 1}}}

    send_mock = AsyncMock()
    with patch.object(email_mod, "send_verification_email", send_mock):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "victim@example.com"
        await modal1.on_submit(
            FakeInteraction(user=FakeMember(user_id=1), guild=FakeGuild(guild_id=1))
        )

        # ...but the destination-level block still uses the fixed env value, not this guild's "1".
        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "victim@example.com"
        interaction2 = FakeInteraction(user=FakeMember(user_id=2), guild=FakeGuild(guild_id=2))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 1
    assert (
        "9999" in interaction2.followup.sent[0]
        or "used very recently" in interaction2.followup.sent[0]
    )


async def test_phone_two_different_discord_accounts_same_number_are_blocked():
    from tests.conftest import FakeGuild

    settings = {"method_settings": {"phone": {"length": 6, "cooldown_seconds": 60}}}

    send_mock = AsyncMock()
    with patch.object(phone_mod, "send_verification_sms", send_mock):
        modal1 = phone_mod.PhoneNumberModal(settings)
        modal1.phone_number._value = "+14155551234"
        await modal1.on_submit(
            FakeInteraction(user=FakeMember(user_id=1), guild=FakeGuild(guild_id=100))
        )

        modal2 = phone_mod.PhoneNumberModal(settings)
        modal2.phone_number._value = "+14155551234"  # same number, different account
        interaction2 = FakeInteraction(user=FakeMember(user_id=2), guild=FakeGuild(guild_id=200))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 1
    assert "used very recently" in interaction2.followup.sent[0]


async def test_phone_different_numbers_are_independent():
    settings = {"method_settings": {"phone": {"length": 6, "cooldown_seconds": 60}}}

    send_mock = AsyncMock()
    with patch.object(phone_mod, "send_verification_sms", send_mock):
        modal1 = phone_mod.PhoneNumberModal(settings)
        modal1.phone_number._value = "+14155551234"
        await modal1.on_submit(FakeInteraction(user=FakeMember(user_id=1)))

        modal2 = phone_mod.PhoneNumberModal(settings)
        modal2.phone_number._value = "+442071838750"  # genuinely different number
        interaction2 = FakeInteraction(user=FakeMember(user_id=2))
        await modal2.on_submit(interaction2)

    assert send_mock.call_count == 2


async def test_destination_limit_does_not_apply_when_send_fails():
    """A failed send must not poison the destination bucket either - same principle as the per-user
    fix.
    """
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}

    with patch.object(
        email_mod,
        "send_verification_email",
        AsyncMock(side_effect=RuntimeError("boom")),
    ):
        modal1 = email_mod.EmailAddressModal(settings)
        modal1.email._value = "victim@example.com"
        await modal1.on_submit(FakeInteraction(user=FakeMember(user_id=1)))

    working_send = AsyncMock()
    with patch.object(email_mod, "send_verification_email", working_send):
        modal2 = email_mod.EmailAddressModal(settings)
        modal2.email._value = "victim@example.com"  # same destination, different account
        interaction2 = FakeInteraction(user=FakeMember(user_id=2))
        await modal2.on_submit(interaction2)

    assert working_send.call_count == 1  # not blocked - the first attempt never actually sent


# --- The actual bug being fixed: deferring before the slow external call ---


async def test_email_defers_before_calling_the_slow_external_service():
    """
    Regression test: Discord requires an initial response within 3 seconds.
    Sending the email is an external network call that can take longer than
    that, so the interaction MUST be deferred before send_verification_email
    is even called - not after. If defer() happened after (or not at all),
    a slow SMTP server would cause Discord to mark the interaction as
    failed before our code ever got a chance to respond.
    """
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    call_order = []

    async def slow_send(address, code, guild_name):
        call_order.append("send_verification_email")

    with patch.object(email_mod, "send_verification_email", slow_send):
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "user@example.com"
        interaction = FakeInteraction(user=FakeMember(user_id=1))

        original_defer = interaction.response.defer

        async def tracked_defer(*args, **kwargs):
            call_order.append("defer")
            return await original_defer(*args, **kwargs)

        interaction.response.defer = tracked_defer

        await modal.on_submit(interaction)

    assert call_order == ["defer", "send_verification_email"]  # defer happened FIRST
    assert interaction.response.deferred is True
    assert interaction.response.deferred_ephemeral is True


async def test_phone_defers_before_calling_the_slow_external_service():
    settings = {"method_settings": {"phone": {"length": 6, "cooldown_seconds": 60}}}
    call_order = []

    async def slow_send(number, code, guild_name):
        call_order.append("send_verification_sms")

    with patch.object(phone_mod, "send_verification_sms", slow_send):
        modal = phone_mod.PhoneNumberModal(settings)
        modal.phone_number._value = "+14155551234"
        interaction = FakeInteraction(user=FakeMember(user_id=1))

        original_defer = interaction.response.defer

        async def tracked_defer(*args, **kwargs):
            call_order.append("defer")
            return await original_defer(*args, **kwargs)

        interaction.response.defer = tracked_defer

        await modal.on_submit(interaction)

    assert call_order == ["defer", "send_verification_sms"]
    assert interaction.response.deferred is True
    assert interaction.response.deferred_ephemeral is True


async def test_email_reply_goes_through_followup_not_initial_response():
    """After defer(), the actual reply must use followup.send(), not response.send_message()."""
    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}

    with patch.object(email_mod, "send_verification_email", AsyncMock()):
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "user@example.com"
        interaction = FakeInteraction(user=FakeMember(user_id=1))
        await modal.on_submit(interaction)

    assert interaction.response.sent == []  # nothing sent via the initial response slot
    assert len(interaction.followup.sent) == 1
    assert "Sent a code" in interaction.followup.sent[0]


async def test_email_still_works_correctly_when_the_send_is_genuinely_slow():
    """Simulates a slow (but eventually successful) SMTP call - deferring must make this a
    non-issue.
    """
    import asyncio

    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}

    async def slow_but_successful_send(address, code, guild_name):
        await asyncio.sleep(0.05)  # stand-in for real network latency

    with patch.object(email_mod, "send_verification_email", slow_but_successful_send):
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "user@example.com"
        interaction = FakeInteraction(user=FakeMember(user_id=1))
        await modal.on_submit(interaction)

    assert interaction.response.deferred is True
    assert "Sent a code" in interaction.followup.sent[0]


async def test_two_concurrent_email_submissions_only_one_actually_sends():
    """
    End-to-end proof through the real module (not just the isolated rate
    limiter): two genuinely concurrent modal submissions for the same user
    must result in exactly ONE email actually being sent, never two.
    """
    import asyncio

    settings = {"method_settings": {"email": {"length": 6, "cooldown_seconds": 60}}}
    same_user = FakeMember(user_id=500)
    send_calls = []

    async def tracked_send(address, code, guild_name):
        await asyncio.sleep(
            0.01
        )  # simulate real network latency, giving the race a chance to occur
        send_calls.append(code)

    async def submit():
        modal = email_mod.EmailAddressModal(settings)
        modal.email._value = "victim@example.com"
        interaction = FakeInteraction(user=same_user)
        await modal.on_submit(interaction)
        return interaction

    with patch.object(email_mod, "send_verification_email", tracked_send):
        interaction1, interaction2 = await asyncio.gather(submit(), submit())

    assert len(send_calls) == 1  # only one of the two concurrent attempts actually sent

    responses = interaction1.followup.sent + interaction2.followup.sent
    assert any("Sent a code" in r for r in responses)
    assert any("wait" in r.lower() for r in responses)


# --- Provider outages: generic message, no details leaked, retry allowed ---


@pytest.mark.parametrize("method", ["email", "phone"])
async def test_provider_outage_is_handled_and_allows_retry(method):
    module, modal_class, field, sender, error, destination = {
        "email": (
            email_mod,
            email_mod.EmailAddressModal,
            "email",
            "send_verification_email",
            EmailSendError("internal detail"),
            "user@example.com",
        ),
        "phone": (
            phone_mod,
            phone_mod.PhoneNumberModal,
            "phone_number",
            "send_verification_sms",
            SMSConnectionError("internal detail"),
            "+14155551234",
        ),
    }[method]
    settings = {"method_settings": {method: {"length": 6, "cooldown_seconds": 60}}}
    send = AsyncMock(side_effect=[error, None])
    replies = []

    with patch.object(module, sender, send):
        for _ in range(2):
            modal = modal_class(settings)
            getattr(modal, field)._value = destination
            interaction = FakeInteraction(user=FakeMember(user_id=300))
            await modal.on_submit(interaction)
            replies.append(interaction.followup.sent[0])

    assert "Something went wrong" in replies[0]
    assert "internal detail" not in replies[0]
    assert "Sent a code" in replies[1]  # not blocked by the failed attempt's cooldown
