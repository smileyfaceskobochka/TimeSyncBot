"""Inline results must lead back to the bot, and teacher matches must paginate.

The real ``handle_inline_query`` handler is driven with a local fake bot that
records ``answer_inline_query`` keyword arguments, so a missing top button, a
missing article keyboard or a missing ``next_offset`` is observable.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from aiogram.types import (
    InlineKeyboardButton,
    InlineQueryResultArticle,
)

from tgbot.handlers.inline_mode import handle_inline_query

BOT_USERNAME = "vyatsuts_bot"


class FakeBot:
    """Captures ``answer_inline_query`` instead of calling Telegram."""

    def __init__(self) -> None:
        self.answers: list[dict] = []
        self.me_calls = 0

    async def me(self):
        self.me_calls += 1
        return SimpleNamespace(id=1, username=BOT_USERNAME)

    async def answer_inline_query(
        self, inline_query_id=None, results=None, **kwargs
    ):
        self.answers.append(
            {"inline_query_id": inline_query_id, "results": list(results), **kwargs}
        )
        return True


class FakeInlineQuery:
    """The pieces of ``aiogram.types.InlineQuery`` the handler touches."""

    def __init__(self, query="", offset="", bot=None, user_id=42):
        self.id = "inline-query-1"
        self.query = query
        self.offset = offset
        self.from_user = SimpleNamespace(id=user_id)
        self.bot = bot if bot is not None else FakeBot()

    async def answer(self, results, **kwargs):
        return await self.bot.answer_inline_query(self.id, results, **kwargs)


class FakeScheduleRepo:
    def __init__(self, groups=None, teachers=None):
        self.groups = list(groups or [])
        self.teachers = list(teachers or [])

    async def search_groups(self, query):
        return list(self.groups)

    async def search_teachers(self, query):
        return list(self.teachers)

    async def get_lessons_with_status(self, group_name, target_date):
        return [], False

    async def get_lessons_for_teacher(self, teacher_name):
        return []


class FakeUserRepo:
    async def get_user(self, user_id):
        return None


class FakeService:
    def format_day(self, lessons, date_obj, group_name, settings=None, is_predicted=False):
        return f"day {group_name} {date_obj.isoformat()}"


class FakeTeacherGateway:
    async def search(self, query):
        raise AssertionError("local teacher matches must be used before the server")

    async def get_lessons(self, teacher_name, target_date):
        return []

    async def get_department(self, teacher_name):
        return None


class FakeStartUserRepo:
    """Minimal repository for the ``/start`` handler."""

    def __init__(self):
        self.users = {}

    async def get_user(self, user_id):
        return None

    async def upsert_user(self, user):
        self.users[user.telegram_id] = user

    async def get_settings(self):
        return {}


class FakeState:
    async def clear(self):
        pass


def _run(inline_query, teachers=None):
    return asyncio.run(
        handle_inline_query(
            inline_query=inline_query,
            schedule_repo=FakeScheduleRepo(teachers=teachers),
            user_repo=FakeUserRepo(),
            service=FakeService(),
            teacher=FakeTeacherGateway(),
        )
    )


def _url_buttons(article):
    markup = getattr(article, "reply_markup", None)
    if markup is None:
        return []
    return [
        button
        for row in markup.inline_keyboard
        for button in row
        if isinstance(button, InlineKeyboardButton) and button.url
    ]


def test_answer_inline_query_has_top_button():
    inline_query = FakeInlineQuery(query="")

    _run(inline_query)

    answer = inline_query.bot.answers[-1]
    button = answer.get("button")
    assert button is not None, "answerInlineQuery must carry a top button"
    assert button.start_parameter == "inline", (
        "the top button must use the documented deep-link field"
    )
    assert not (button.model_extra or {}), (
        "the top button must not carry fabricated Bot API fields"
    )
    assert inline_query.bot.me_calls == 1, "the bot username must be fetched once"


def test_articles_carry_a_bot_keyboard():
    inline_query = FakeInlineQuery(query="Иванов")

    _run(inline_query, teachers=["Иванов Иван", "Иванова Мария"])

    results = inline_query.bot.answers[-1]["results"]
    assert results, "teacher matches must produce articles"
    for article in results:
        assert isinstance(article, InlineQueryResultArticle)
        assert _url_buttons(article), (
            f"article {article.id!r} has no URL button back to the bot"
        )


def test_teacher_results_paginate():
    teachers = [f"Преподаватель {index:02d}" for index in range(15)]

    first = FakeInlineQuery(query="Преподаватель", offset="")
    _run(first, teachers=teachers)
    first_answer = first.bot.answers[-1]

    first_ids = [article.id for article in first_answer["results"]]
    assert len(first_ids) == 10
    next_offset = first_answer.get("next_offset")
    assert next_offset, "15 teacher matches must advertise a next page"

    seen = list(first_ids)
    all_results = list(first_answer["results"])
    offset = next_offset
    for _ in range(10):
        page = FakeInlineQuery(query="Преподаватель", offset=offset)
        _run(page, teachers=teachers)
        answer = page.bot.answers[-1]
        page_ids = [article.id for article in answer["results"]]
        assert page_ids, f"page at offset {offset!r} is empty"
        assert not set(page_ids) & set(seen), "pages must not repeat results"
        seen.extend(page_ids)
        all_results.extend(answer["results"])
        offset = answer.get("next_offset") or ""
        if not offset:
            break
    else:
        raise AssertionError("pagination never reached the last page")

    assert len(seen) == 30, f"expected 15 teachers x 2 cards, got {len(seen)}"
    assert len(set(seen)) == 30

    for teacher in teachers:
        assert any(teacher in article.title for article in all_results), (
            f"teacher {teacher!r} disappeared from pagination"
        )


def test_beyond_last_page_still_answers_a_card():
    teachers = [f"Преподаватель {index:02d}" for index in range(15)]

    # 15 teachers x 2 cards = 30 articles, so offset 30 is one page past the end.
    page = FakeInlineQuery(query="Преподаватель", offset="30")
    _run(page, teachers=teachers)

    answer = page.bot.answers[-1]
    assert answer["results"], (
        "an offset past the last page must still answer with a fallback card"
    )
    assert answer.get("next_offset") in (None, "")


def test_start_handler_tolerates_inline_payload(monkeypatch):
    from datetime import datetime

    from aiogram.types import Chat, Message, User

    import tgbot.handlers.user as user_handlers

    message = Message(
        message_id=1,
        date=datetime.now(),
        chat=Chat(id=42, type="private"),
        from_user=User(id=42, is_bot=False, first_name="Test"),
        text="/start inline",
    )
    seen = []

    async def fake_menu(target, user, bot_settings, state):
        seen.append(user.telegram_id)

    monkeypatch.setattr(user_handlers, "show_main_menu", fake_menu)
    asyncio.run(
        user_handlers.cmd_start(message, FakeStartUserRepo(), FakeState())
    )

    assert seen == [42], "the /start handler must ignore the deep-link payload"
