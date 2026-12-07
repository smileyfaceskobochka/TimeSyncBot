"""Regression tests for the favourites screen.

Tapping a saved group in "Избранное" used to raise ``NameError: name 'date' is
not defined`` inside ``select_from_favorites``: the handler called
``date.today()`` but ``tgbot/handlers/favorites.py`` never imported ``date``.
The callback therefore died before rendering anything and the user saw a
spinner that never resolved.

These tests drive the real handler (no copy) with small local fakes, so they
fail with that exact ``NameError`` until the import is restored.
"""
import asyncio
import json
from datetime import date
from types import SimpleNamespace

from core.models import Lesson, User
from tgbot.handlers.favorites import select_from_favorites
from tgbot.keyboards.callback_data import GroupSelectCb

GROUP = "ИВТб-1301-06-00"


class FakeUserRepo:
    """Returns a fresh copy of the stored user, like a real DB round-trip."""

    def __init__(self, user: User):
        self.stored = User(**json.loads(user.model_dump_json()))

    async def get_user(self, telegram_id: int):
        if self.stored is None or self.stored.telegram_id != telegram_id:
            return None
        return User(**json.loads(self.stored.model_dump_json()))


class FakeAnalyticsRepo:
    def __init__(self):
        self.actions = []

    async def log_action(self, user_id, action, detail=""):
        self.actions.append((user_id, action, detail))


class FakeScheduleRepo:
    def __init__(self, lessons):
        self.lessons = lessons
        self.calls = []

    async def get_lessons_with_status(self, group_name, target_date):
        self.calls.append((group_name, target_date))
        return list(self.lessons), False


class FakeMessage:
    def __init__(self):
        self.texts = []
        self.edit_text_calls = []

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.texts.append(text)
        self.edit_text_calls.append({"text": text, "reply_markup": reply_markup})


class FakeCallback:
    def __init__(self, user_id: int = 42):
        self.from_user = SimpleNamespace(id=user_id)
        self.message = FakeMessage()
        self.answers = []

    async def answer(self, text=None, show_alert=False, **kwargs):
        self.answers.append((text, show_alert))


def make_user() -> User:
    return User(
        telegram_id=42,
        full_name="Test User",
        group_name=GROUP,
        favorites=[GROUP],
    )


def test_favorite_group_tap_opens_schedule():
    user = make_user()
    lesson = Lesson(
        group_name=GROUP,
        date=date.today().isoformat(),
        pair_number=1,
        start_time="09:00",
        end_time="10:30",
        subject="Математический анализ",
        teacher="Иванов И.И.",
        room="101",
    )
    user_repo = FakeUserRepo(user)
    analytics_repo = FakeAnalyticsRepo()
    schedule_repo = FakeScheduleRepo([lesson])
    callback = FakeCallback()

    asyncio.run(
        select_from_favorites(
            callback,
            GroupSelectCb(name=GROUP, action="fav_select"),
            user_repo,
            analytics_repo,
            schedule_repo,
        )
    )

    # The screen is actually rendered instead of dying inside the handler.
    assert callback.message.edit_text_calls, "handler rendered no message"
    text = callback.message.edit_text_calls[-1]["text"]
    assert GROUP in text
    assert "Математический анализ" in text
    assert callback.message.edit_text_calls[-1]["reply_markup"] is not None

    # It asks the schedule repo for today and logs the choice.
    assert schedule_repo.calls == [(GROUP, date.today())]
    assert analytics_repo.actions == [(42, "select_favorite", GROUP)]
    assert callback.answers == [(None, False)]
