"""Regression tests for settings toggles that used to be silently discarded.

``User.settings`` is a property that parses ``settings_json`` into a *new*
``UserSettings`` on every access, so ``user.settings.notify_daily = True``
mutates a temporary object. These tests drive the handlers directly with a
fake repository that round-trips users through JSON (like a real DB fetch) and
assert that the value actually reaches ``settings_json``.
"""
import asyncio
import json
from types import SimpleNamespace

import pytest

from core.models import User, UserSettings
from tgbot.handlers.settings import (
    change_digest_time,
    change_reminder_minutes,
    toggle_setting,
)
from tgbot.keyboards.callback_data import DigestTimeCb, ReminderMinutesCb, SettingCb


class FakeUserRepo:
    """Stores the last upserted user and returns a fresh copy on every fetch."""

    def __init__(self, user: User):
        self.stored = User(**json.loads(user.model_dump_json()))
        self.upserts = 0

    async def get_user(self, telegram_id: int):
        if self.stored is None or self.stored.telegram_id != telegram_id:
            return None
        # Mimic a DB round-trip: never hand the handler an object it can alias.
        return User(**json.loads(self.stored.model_dump_json()))

    async def upsert_user(self, user: User):
        self.upserts += 1
        self.stored = User(**json.loads(user.model_dump_json()))
        return self.stored

    def stored_settings(self) -> UserSettings:
        return UserSettings(**json.loads(self.stored.settings_json))


class FakeMessage:
    def __init__(self):
        self.edit_reply_markup_calls = []

    async def edit_reply_markup(self, reply_markup=None):
        self.edit_reply_markup_calls.append(reply_markup)


class FakeCallback:
    def __init__(self, user_id: int = 42):
        self.from_user = SimpleNamespace(id=user_id)
        self.message = FakeMessage()
        self.answers = []

    async def answer(self, text: str | None = None, show_alert: bool = False):
        self.answers.append((text, show_alert))


def make_user(**overrides) -> User:
    data = {"telegram_id": 42, "full_name": "Test User", "group_name": "БИ-21"}
    data.update(overrides)
    return User(**data)


def test_toggle_daily_persists_true():
    repo = FakeUserRepo(make_user())
    callback = FakeCallback()
    assert json.loads(repo.stored.settings_json) == {}

    asyncio.run(toggle_setting(callback, SettingCb(field="notify_daily"), repo))

    assert repo.upserts == 1
    assert repo.stored_settings().notify_daily is True
    # The keyboard must be re-rendered from the persisted value.
    assert callback.message.edit_reply_markup_calls
    assert not any(show_alert for _, show_alert in callback.answers)


def test_toggle_display_setting_persists():
    repo = FakeUserRepo(make_user())
    callback = FakeCallback()
    assert repo.stored_settings().show_teachers is True

    asyncio.run(toggle_setting(callback, SettingCb(field="show_teachers"), repo))

    assert repo.upserts == 1
    assert repo.stored_settings().show_teachers is False


def test_digest_time_shift_persists():
    repo = FakeUserRepo(make_user())
    callback = FakeCallback()

    asyncio.run(change_digest_time(callback, DigestTimeCb(action="plus"), repo))

    assert repo.upserts == 1
    assert repo.stored_settings().notify_daily_time == "08:00"


def test_reminder_minutes_shift_persists():
    repo = FakeUserRepo(make_user())
    callback = FakeCallback()

    asyncio.run(
        change_reminder_minutes(callback, ReminderMinutesCb(action="minus"), repo)
    )

    assert repo.upserts == 1
    assert repo.stored_settings().notify_before_minutes == 10


def test_property_mutation_alone_does_not_persist():
    """Documents the trap: mutating the property's temporary is a no-op."""
    user = make_user()
    assert user.settings_json == "{}"

    user.settings.notify_daily = True

    assert user.settings_json == "{}"
    assert json.loads(user.settings_json) == {}
