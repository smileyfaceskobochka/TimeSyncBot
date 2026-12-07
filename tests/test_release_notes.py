"""Release notes: parse the short changelog and build the Telegram message.

The short changelog is the single human-facing source of "what changed"; the
redeploy DM and /version must point people at the full history on GitHub, so
the parser has to drop the trailing markdown link line instead of shipping it
as a bullet.
"""
from pathlib import Path
import asyncio

from aiogram.exceptions import TelegramForbiddenError
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config import config
from core.models import User
from core.release_notes import (
    CHANGELOG_URL,
    build_release_message,
    parse_short_release_notes,
)
from core.version import __version__
from server.api.routers.internal import router as internal_router
from server.database.repositories import DatabaseManager
from server.database.repositories import UserRepository as ServerUserRepository
from tgbot.services import release_notes as release_notes_service

ROOT = Path(__file__).resolve().parent.parent

SAMPLE = """# Коротко об обновлениях

## 1.1.0 — 2026-12-07
- Исправлены переключатели.
- Избранные группы снова открывают расписание.

[Полная история изменений](https://example.invalid/CHANGELOG.md)

## 1.0.0 — 2026-02-27
- Первый релиз.
"""


def test_parses_only_the_requested_version() -> None:
    section = parse_short_release_notes(SAMPLE, "1.1.0")

    assert "Исправлены переключатели." in section
    assert "Избранные группы снова открывают расписание." in section
    assert "Первый релиз." not in section


def test_returns_empty_for_unknown_version() -> None:
    assert parse_short_release_notes(SAMPLE, "9.9.9") == ""


def test_ignores_the_link_line_in_bullets() -> None:
    section = parse_short_release_notes(SAMPLE, "1.1.0")

    assert "Полная история" not in section
    assert "http" not in section


def test_keeps_a_bullet_that_starts_with_a_link() -> None:
    text = (
        "## 9.9.9 — 2026-12-07\n"
        "[Инструкция](https://example.com/guide) к обновлению.\n"
    )

    section = parse_short_release_notes(text, "9.9.9")

    assert "Инструкция" in section


def test_build_release_message_contains_version_bullets_and_link() -> None:
    section = parse_short_release_notes(SAMPLE, "1.1.0")

    message = build_release_message("1.1.0", section, CHANGELOG_URL)

    assert "1.1.0" in message
    assert "Исправлены переключатели." in message
    assert "Избранные группы снова открывают расписание." in message
    assert CHANGELOG_URL in message
    assert CHANGELOG_URL == (
        "https://github.com/smileyfaceskobochka/TimeSyncBot/blob/master/CHANGELOG.md"
    )
    assert "file://" not in message


def test_real_files_parse() -> None:
    text = (ROOT / "CHANGELOG_SHORT.md").read_text(encoding="utf-8")

    section = parse_short_release_notes(text, __version__)

    assert section
    assert "Полная история" not in section


# ================= all-users endpoint =================

INTERNAL_KEY = "release-notes-test-key"


def _internal_client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(config, "BOT_API_KEY", INTERNAL_KEY)
    db = DatabaseManager(str(tmp_path / "release-notes.db"))
    db.create_db_and_tables()
    repo = ServerUserRepository(db)
    asyncio.run(repo.upsert_user(User(telegram_id=1, group_name="ИВТб-1301-06-00")))
    asyncio.run(repo.upsert_user(User(telegram_id=2, group_name=None)))

    app = FastAPI()
    app.state.db = db
    app.include_router(internal_router, prefix="/internal")
    return TestClient(app)


def test_all_users_endpoint_requires_the_internal_key(tmp_path, monkeypatch) -> None:
    client = _internal_client(tmp_path, monkeypatch)

    response = client.get("/internal/users")

    assert response.status_code == 401


def test_all_users_endpoint_returns_users_without_a_group(tmp_path, monkeypatch) -> None:
    client = _internal_client(tmp_path, monkeypatch)

    response = client.get("/internal/users", headers={"X-API-Key": INTERNAL_KEY})

    assert response.status_code == 200
    users = response.json()
    assert {u["telegram_id"] for u in users} == {1, 2}
    assert any(u["group_name"] is None for u in users)


# ================= startup broadcast =================

class FakeBroadcastBot:
    def __init__(self, blocked=()):
        self.blocked = set(blocked)
        self.events: list[tuple] = []
        self.sent: list[dict] = []

    async def send_message(self, chat_id=None, text=None, **kwargs):
        self.events.append(("send", chat_id))
        if chat_id in self.blocked:
            raise TelegramForbiddenError(method=object(), message="bot was blocked")
        self.sent.append({"chat_id": chat_id, "text": text, **kwargs})


class FakeBroadcastRepo:
    def __init__(self, users, settings=None):
        self.users = users
        self.settings = dict(settings or {})
        self.updated: list[tuple[str, str]] = []
        self.upserts: list[User] = []

    async def get_settings(self):
        return dict(self.settings)

    async def get_all_users(self):
        return list(self.users)

    async def update_setting(self, key, value):
        self.updated.append((key, value))
        self.settings[key] = value

    async def upsert_user(self, user):
        self.upserts.append(user)


VERSION = "1.1.0"
SECTION = "- Исправлены переключатели.\n- Избранные группы снова открывают расписание."


def test_skips_when_version_already_broadcast(monkeypatch) -> None:
    users = [User(telegram_id=1)]
    repo = FakeBroadcastRepo(users, {"release_notes_version": VERSION})
    bot = FakeBroadcastBot()

    delivered = asyncio.run(
        release_notes_service.broadcast_release_notes(bot, repo, VERSION, SECTION)
    )

    assert delivered == 0
    assert bot.sent == []
    assert repo.updated == []


def test_empty_user_list_does_not_mark_version_announced() -> None:
    repo = FakeBroadcastRepo([])
    bot = FakeBroadcastBot()

    delivered = asyncio.run(
        release_notes_service.broadcast_release_notes(bot, repo, VERSION, SECTION)
    )

    assert delivered == 0
    assert bot.sent == []
    assert ("release_notes_version", VERSION) not in repo.updated

    # A restart with users present must still try the broadcast.
    repo.users = [User(telegram_id=1)]
    delivered = asyncio.run(
        release_notes_service.broadcast_release_notes(bot, repo, VERSION, SECTION)
    )

    assert delivered == 1
    assert repo.updated[-1] == ("release_notes_version", VERSION)


def test_sends_to_users_without_a_group() -> None:
    users = [User(telegram_id=1, group_name="ИВТб-1301-06-00"), User(telegram_id=2)]
    repo = FakeBroadcastRepo(users)
    bot = FakeBroadcastBot()

    delivered = asyncio.run(
        release_notes_service.broadcast_release_notes(bot, repo, VERSION, SECTION)
    )

    assert delivered == 2
    assert {m["chat_id"] for m in bot.sent} == {1, 2}
    assert "Исправлены переключатели." in bot.sent[0]["text"]
    assert "https://github.com/smileyfaceskobochka/TimeSyncBot" in bot.sent[0]["text"]


def test_stores_the_version_after_delivery() -> None:
    repo = FakeBroadcastRepo([User(telegram_id=1)])
    bot = FakeBroadcastBot()

    asyncio.run(
        release_notes_service.broadcast_release_notes(bot, repo, VERSION, SECTION)
    )

    assert repo.updated == [("release_notes_version", VERSION)]


def test_one_blocked_user_does_not_stop_the_rest() -> None:
    blocked = User(telegram_id=1)
    alive = User(telegram_id=2)
    repo = FakeBroadcastRepo([blocked, alive])
    bot = FakeBroadcastBot(blocked={1})

    delivered = asyncio.run(
        release_notes_service.broadcast_release_notes(bot, repo, VERSION, SECTION)
    )

    assert delivered == 1
    assert [m["chat_id"] for m in bot.sent] == [2]
    # A blocked user must stop getting scheduled notifications, like the
    # notification scheduler does when a send is rejected.
    cleared = repo.upserts[0]
    assert cleared.telegram_id == 1
    assert cleared.settings.notify_daily is False
    assert cleared.settings.notify_before_lesson is False


def test_spaces_sends(monkeypatch) -> None:
    repo = FakeBroadcastRepo([User(telegram_id=1), User(telegram_id=2)])
    bot = FakeBroadcastBot()
    events = bot.events

    async def fake_sleep(delay):
        events.append(("sleep", delay))

    monkeypatch.setattr(release_notes_service.asyncio, "sleep", fake_sleep)

    asyncio.run(
        release_notes_service.broadcast_release_notes(bot, repo, VERSION, SECTION)
    )

    assert events[0][0] == "send"
    assert events[1] == ("sleep", 0.05)
    assert events[2][0] == "send"
