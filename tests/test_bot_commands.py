"""Role-correct command menus.

``/setgroup``, ``/settopic`` and ``/chat_settings`` are group-admin commands.
They must appear in the ``all_chat_administrators`` scope only, so ordinary
members do not see commands they cannot run. The public group menu keeps the
schedule commands plus ``help``.
"""
from __future__ import annotations

import asyncio

from aiogram.types import (
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
)

from tgbot.config import config
from tgbot.services.bot_commands import setup_bot_metadata


class FakeBot:
    """Records the metadata calls ``setup_bot_metadata`` performs.

    Kept local to this module: the shared ``tests/fakes.py`` is owned by
    another task.
    """

    def __init__(self) -> None:
        self.command_calls: list[tuple[object, list]] = []
        self.descriptions: list[str] = []
        self.short_descriptions: list[str] = []
        self.settings_calls: list[dict] = []

    async def set_my_commands(self, commands, scope=None):
        self.command_calls.append((scope, list(commands)))

    async def set_my_description(self, description=None, **kwargs):
        self.descriptions.append(description)

    async def set_my_short_description(self, short_description=None, **kwargs):
        self.short_descriptions.append(short_description)

    async def set_my_settings(self, **kwargs):
        self.settings_calls.append(kwargs)


def _setup(monkeypatch, admin_ids=("111", "222")) -> FakeBot:
    monkeypatch.setattr(config, "admin_ids_raw", ",".join(admin_ids))
    fake = FakeBot()
    asyncio.run(setup_bot_metadata(fake))
    return fake


def _commands_for(fake: FakeBot, scope_type) -> list[str] | None:
    for scope, commands in fake.command_calls:
        if isinstance(scope, scope_type):
            return [command.command for command in commands]
    return None


def test_group_admin_scope_contains_admin_commands(monkeypatch):
    fake = _setup(monkeypatch)

    admins = _commands_for(fake, BotCommandScopeAllChatAdministrators)
    assert admins is not None, "group-admin command scope was not registered"
    for command in ("setgroup", "settopic", "chat_settings"):
        assert command in admins


def test_group_admin_scope_keeps_public_group_commands(monkeypatch):
    fake = _setup(monkeypatch)

    admins = _commands_for(fake, BotCommandScopeAllChatAdministrators)
    assert admins is not None
    for command in ("today", "tomorrow", "week", "next_week", "help"):
        assert command in admins, (
            "the admin scope must repeat the public group commands: Telegram "
            "shows only the most specific scope for chat administrators"
        )


def test_all_groups_scope_hides_admin_commands(monkeypatch):
    fake = _setup(monkeypatch)

    groups = _commands_for(fake, BotCommandScopeAllGroupChats)
    assert groups is not None, "all-groups command scope was not registered"
    for command in ("setgroup", "settopic", "chat_settings"):
        assert command not in groups


def test_private_scope_is_unchanged(monkeypatch):
    fake = _setup(monkeypatch)

    private = _commands_for(fake, BotCommandScopeAllPrivateChats)
    assert private is not None, "private command scope was not registered"
    for command in ("start", "schedule", "search", "teacher", "free", "favorites", "version"):
        assert command in private
    for command in ("setgroup", "settopic", "chat_settings"):
        assert command not in private


def test_bot_admin_chat_scopes_are_unchanged(monkeypatch):
    fake = _setup(monkeypatch, admin_ids=("111", "222"))

    chat_scopes = {
        scope.chat_id: commands
        for scope, commands in fake.command_calls
        if isinstance(scope, BotCommandScopeChat)
    }
    assert set(chat_scopes) == {111, 222}
    for commands in chat_scopes.values():
        names = [command.command for command in commands]
        assert "admin" in names
        assert "parser_status" in names


def test_descriptions_are_still_set(monkeypatch):
    fake = _setup(monkeypatch)

    assert len(fake.descriptions) == 1 and fake.descriptions[0]
    assert len(fake.short_descriptions) == 1 and fake.short_descriptions[0]


def test_setup_sets_inline_placeholder(monkeypatch):
    fake = _setup(monkeypatch)

    assert len(fake.settings_calls) == 1, (
        "setup_bot_metadata must call set_my_settings exactly once"
    )
    kwargs = fake.settings_calls[0]
    assert kwargs.get("inline_query_placeholder") == "группа или преподаватель"
    assert "callback_query_mode" not in kwargs, (
        "every handler reads callback.message; inline callback mode would break them"
    )
