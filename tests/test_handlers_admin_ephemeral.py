"""Admin panels sent ephemerally must be edited with ephemeral methods.

aiogram 3.34 delivers ``/admin`` and ``/parser_status`` panels in groups as
ephemeral messages: ``message_id`` is ``0`` and the message can only be edited
with ``edit_ephemeral_text`` / ``edit_ephemeral_reply_markup``.  The handlers
used the plain ``edit_text`` / ``edit_reply_markup``, so every button on those
panels raised and the callback was never answered.

The ``FakeMessage`` methods record instead of raising, so the wrong method is
visible as an assertion failure rather than a swallowed exception.
"""
import asyncio
from datetime import datetime

from tgbot.handlers.admin import (
    admin_sync_occupancy,
    admin_toggle_btn,
    callback_admin_panel,
)
from tgbot.handlers.admin_parser_commands import callback_parser_status_refresh
from tgbot.keyboards.callback_data import AdminCallback
from tests.fakes import FakeCallbackQuery, FakeMessage


class FakeScheduler:
    async def get_status(self) -> dict:
        return {
            "running": True,
            "last_run": datetime(2026, 12, 7, 9, 30, 0),
            "last_status": "success",
            "stats": {"total_runs": 7, "successful_runs": 6, "failed_runs": 1},
        }

    async def sync_occupancy(self) -> bool:
        return True


class FakeUserRepo:
    def __init__(self, settings: dict | None = None):
        self.settings = dict(settings or {"favorites": "1"})

    async def get_settings(self) -> dict:
        return dict(self.settings)

    async def update_setting(self, key: str, value: str) -> None:
        self.settings[key] = value


def test_ephemeral_panel_callback_uses_ephemeral_edit():
    message = FakeMessage(ephemeral_message_id=42, chat_type="supergroup")
    callback = FakeCallbackQuery(message)

    asyncio.run(callback_admin_panel(callback))

    assert message.calls_to("edit_ephemeral_text"), "ephemeral panel was not edited"
    assert not message.calls_to("edit_text"), "ephemeral panel used edit_text"
    assert callback.answers == [{"text": None, "show_alert": False}]


def test_private_panel_callback_uses_plain_edit():
    message = FakeMessage(ephemeral_message_id=None)
    callback = FakeCallbackQuery(message)

    asyncio.run(callback_admin_panel(callback))

    assert message.calls_to("edit_text"), "private panel was not edited"
    assert not message.calls_to("edit_ephemeral_text"), (
        "private panel used an ephemeral edit"
    )


def test_parser_status_refresh_uses_ephemeral_edit():
    message = FakeMessage(ephemeral_message_id=7, chat_type="supergroup")
    callback = FakeCallbackQuery(message)

    asyncio.run(callback_parser_status_refresh(callback, FakeScheduler()))

    assert message.calls_to("edit_ephemeral_text"), (
        "ephemeral parser status was not edited"
    )
    assert not message.calls_to("edit_text"), (
        "ephemeral parser status used edit_text"
    )
    assert callback.answers == [{"text": "✅ Обновлено", "show_alert": False}]


def test_ephemeral_toggle_uses_ephemeral_reply_markup():
    message = FakeMessage(ephemeral_message_id=11, chat_type="supergroup")
    callback = FakeCallbackQuery(message)
    repo = FakeUserRepo()

    asyncio.run(
        admin_toggle_btn(
            callback, AdminCallback(action="btn_tog", value="favorites"), repo
        )
    )

    assert message.calls_to("edit_ephemeral_reply_markup"), (
        "ephemeral panel markup was not updated"
    )
    assert not message.calls_to("edit_reply_markup"), (
        "ephemeral panel used plain edit_reply_markup"
    )
    assert repo.settings["favorites"] == "0"


def test_ephemeral_occupancy_sync_uses_ephemeral_edit():
    message = FakeMessage(ephemeral_message_id=13, chat_type="supergroup")
    callback = FakeCallbackQuery(message)

    asyncio.run(admin_sync_occupancy(callback, FakeScheduler()))

    edits = message.calls_to("edit_ephemeral_text")
    assert len(edits) == 2, "occupancy progress and result were not both edited"
    assert "успешно обновлена" in edits[-1]["text"]
    assert not message.calls_to("edit_text"), (
        "ephemeral occupancy sync used edit_text"
    )
    assert callback.answers == [{"text": None, "show_alert": False}]


def test_private_occupancy_sync_uses_plain_edit():
    message = FakeMessage(ephemeral_message_id=None)
    callback = FakeCallbackQuery(message)

    asyncio.run(admin_sync_occupancy(callback, FakeScheduler()))

    edits = message.calls_to("edit_text")
    assert len(edits) == 2, "occupancy progress and result were not both edited"
    assert "успешно обновлена" in edits[-1]["text"]
    assert not message.calls_to("edit_ephemeral_text"), (
        "private occupancy sync used an ephemeral edit"
    )
