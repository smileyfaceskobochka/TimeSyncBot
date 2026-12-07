"""Scheduled digests must not wake people up (audit A3).

Group broadcasts and the personal daily digest are recurring jobs that can
fire as early as 06:30, so they go out with ``disable_notification=True``.
Replies that the user asked for, and the per-pair alert that is only sent
shortly before a lesson starts, stay loud.
"""
import asyncio
from datetime import datetime, timedelta

from core.config import config
from core.models import GroupChat, Lesson, User, UserSettings
from tgbot.notification_scheduler import NotificationSchedulerService
from tests.fakes import FakeBot

GROUP = "БИ-21"


class FakeGroupChatRepo:
    def __init__(self, chats):
        self.chats = chats
        self.asked_for_time = []

    async def get_chats_for_time(self, time_str):
        self.asked_for_time.append(time_str)
        return list(self.chats)

    async def upsert_chat(self, chat):
        return chat


class FakeUserRepo:
    def __init__(self, users):
        self.users = users

    async def get_all_users_with_group(self):
        return list(self.users)

    async def upsert_user(self, user):
        return user


class FakeScheduleRepo:
    def __init__(self, lessons):
        self.lessons = lessons

    async def get_lessons_with_status(self, group_name, target_date):
        return list(self.lessons), False


def _lesson(**overrides) -> Lesson:
    now = datetime.now(config.tz)
    data = dict(
        group_name=GROUP,
        date=now.date().isoformat(),
        pair_number=1,
        start_time="09:00",
        end_time="10:30",
        subject="Математический анализ",
    )
    data.update(overrides)
    return Lesson(**data)


def _group_chat(**overrides) -> GroupChat:
    data = dict(
        chat_id=-100,
        title="Чат группы",
        group_name=GROUP,
        auto_post=True,
        post_time="07:00",
        post_target="today",
        pin_message=False,
    )
    data.update(overrides)
    return GroupChat(**data)


def test_group_broadcast_is_silent():
    bot = FakeBot()
    scheduler = NotificationSchedulerService(
        schedule_repo=FakeScheduleRepo([_lesson()]),
        group_chat_repo=FakeGroupChatRepo([_group_chat()]),
        bot=bot,
    )

    try:
        asyncio.run(scheduler.run_group_chat_broadcast())
    finally:
        asyncio.run(scheduler.close())

    assert len(bot.sent) == 1
    assert bot.sent[0]["chat_id"] == -100
    assert bot.sent[0]["disable_notification"] is True


def test_personal_digest_is_silent():
    now = datetime.now(config.tz)
    user = User(
        telegram_id=42,
        full_name="Test User",
        group_name=GROUP,
        settings=UserSettings(
            notify_daily=True,
            notify_daily_time=now.strftime("%H:%M"),
        ),
    )
    bot = FakeBot()
    scheduler = NotificationSchedulerService(
        schedule_repo=FakeScheduleRepo([_lesson()]),
        user_repo=FakeUserRepo([user]),
        bot=bot,
    )

    try:
        asyncio.run(scheduler.run_user_daily_broadcast())
    finally:
        asyncio.run(scheduler.close())

    assert len(bot.sent) == 1
    assert bot.sent[0]["chat_id"] == user.telegram_id
    assert bot.sent[0]["disable_notification"] is True


def test_lesson_alert_stays_loud():
    now = datetime.now(config.tz)
    start_dt = now + timedelta(minutes=5)
    if start_dt.date() != now.date():  # stay inside today, just before midnight
        start_dt = now.replace(hour=23, minute=59)
    user = User(
        telegram_id=42,
        full_name="Test User",
        group_name=GROUP,
        settings=UserSettings(notify_before_lesson=True, notify_before_minutes=15),
    )
    bot = FakeBot()
    scheduler = NotificationSchedulerService(
        schedule_repo=FakeScheduleRepo(
            [
                _lesson(
                    pair_number=2,
                    start_time=start_dt.strftime("%H:%M"),
                    end_time=(start_dt + timedelta(minutes=90)).strftime("%H:%M"),
                    subject="Физика",
                )
            ]
        ),
        user_repo=FakeUserRepo([user]),
        bot=bot,
    )

    try:
        asyncio.run(scheduler.run_lesson_start_alerts())
    finally:
        asyncio.run(scheduler.close())

    assert len(bot.sent) == 1
    assert bot.sent[0]["chat_id"] == user.telegram_id
    assert bot.sent[0].get("disable_notification") is not True
