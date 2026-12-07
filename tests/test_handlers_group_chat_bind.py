"""Regression tests for binding a group that has no parsed lessons yet (audit C2).

``_finalize_bind_group`` used to import ``tgbot.services.parser.progress`` — a
package deleted in the server split — *before* its ``try``. So a chat admin
following the welcome text with ``/setgroup ИВТб-1302`` for a group whose
schedule had not been downloaded yet got a silent ``ModuleNotFoundError``: the
chat stayed unbound and no daily broadcast was ever configured. Groups that
already had lessons worked, which made the failure look random.

These tests drive the real handlers (no copies) with small local fakes, so they
fail with that exact ``ModuleNotFoundError`` until the binding goes through the
server gateway (``parser_scheduler.run_groups``) like the rest of the bot.
"""
import asyncio
from types import SimpleNamespace

from tgbot.handlers.group_chat import cmd_set_group, handle_group_chat_callbacks
from tgbot.keyboards.callback_data import GroupChatCb

GROUP = "ИВТб-1302"
CHAT_ID = -100500


class FakeBot:
    """The caller is a chat administrator as far as the handler is concerned."""

    def __init__(self):
        self.questions = []
        self.sent = []

    async def get_chat_member(self, chat_id, user_id):
        self.questions.append((chat_id, user_id))
        return SimpleNamespace(status="creator")

    async def send_message(self, chat_id=None, text=None, **kwargs):
        # Ephemeral confirmation path: keep the full kwargs so tests can tell
        # an ephemeral send from a plain group message.
        self.sent.append({"chat_id": chat_id, "text": text, **kwargs})
        return SimpleNamespace(message_id=1)


class FakeMessage:
    def __init__(self, text: str = f"/setgroup {GROUP}", fail_answer_on: str | None = None):
        self.text = text
        self.chat = SimpleNamespace(id=CHAT_ID, title="Чат группы", type="supergroup")
        self.from_user = SimpleNamespace(id=42)
        self.sender_chat = None
        self.message_thread_id = None
        self.replies = []
        self.answers = []
        self.deleted = 0
        # Mimic a delivery failure for one kind of message (migrated chat,
        # deleted topic, transient Telegram error, ...).
        self.fail_answer_on = fail_answer_on

    async def reply(self, text, **kwargs):
        self.replies.append(text)
        return SimpleNamespace(message_id=1)

    async def answer(self, text, **kwargs):
        if self.fail_answer_on and self.fail_answer_on in text:
            raise RuntimeError("Telegram server error: message not delivered")
        self.answers.append(text)
        return SimpleNamespace(message_id=1)

    async def edit_text(self, text, **kwargs):
        # The /setgroup message belongs to the user, not the bot: editing it is
        # always rejected by Telegram. Binding must not depend on that.
        raise AssertionError("user message cannot be edited")

    async def delete(self):
        self.deleted += 1


class FakeScheduleRepo:
    def __init__(self, has_lessons: bool = False):
        self.has_lessons = has_lessons
        self.tracked = []
        self.looked_up_for_lessons = []

    async def search_tracked_groups(self, query):
        return []

    async def search_groups(self, query):
        return [GROUP] if query.lower() in GROUP.lower() else []

    async def has_lessons_for_group(self, group_name):
        self.looked_up_for_lessons.append(group_name)
        return self.has_lessons

    async def set_group_tracked(self, group_name, is_tracked=True):
        self.tracked.append((group_name, is_tracked))


class FakeGroupChatRepo:
    def __init__(self):
        self.stored = None  # no binding yet — the normal new-chat case
        self.upserts = 0

    async def get_chat(self, chat_id):
        return self.stored

    async def upsert_chat(self, chat):
        self.upserts += 1
        self.stored = chat
        return None


class FakeParserScheduler:
    """Records what the handler asks the server to parse."""

    def __init__(self, result: bool = True):
        self.result = result
        self.run_groups_calls = []

    async def run_groups(self, groups):
        self.run_groups_calls.append(list(groups))
        return self.result


def test_setgroup_without_cached_lessons_still_binds():
    message = FakeMessage()
    bot = FakeBot()
    message.bot = bot
    schedule_repo = FakeScheduleRepo(has_lessons=False)
    group_chat_repo = FakeGroupChatRepo()
    parser_scheduler = FakeParserScheduler()

    asyncio.run(
        cmd_set_group(
            message,
            bot,
            schedule_repo,
            group_chat_repo,
            parser_scheduler,
        )
    )

    # The chat is bound and the confirmation is shown.
    assert group_chat_repo.upserts == 1
    assert group_chat_repo.stored is not None
    assert group_chat_repo.stored.group_name == GROUP
    assert group_chat_repo.stored.chat_id == CHAT_ID

    # The confirmation is ephemeral now: only the admin sees it.
    assert any(
        GROUP in sent["text"] and "успешно привязана" in sent["text"]
        for sent in bot.sent
    )

    # The schedule is fetched through the server gateway, exactly once.
    assert schedule_repo.tracked == [(GROUP, True)]
    assert parser_scheduler.run_groups_calls == [[GROUP]]
    # Only the progress line is public; the confirmation is ephemeral.
    assert len(message.answers) == 1


def test_bind_exact_without_cached_lessons_still_binds():
    """Same bug through the multi-match button under /setgroup."""
    message = FakeMessage()
    message.text = None  # the callback message carries no command text
    callback = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=42),
        answers=[],
    )

    async def answer(text=None, show_alert=False, **kwargs):
        callback.answers.append((text, show_alert))

    callback.answer = answer
    bot = FakeBot()
    message.bot = bot
    schedule_repo = FakeScheduleRepo(has_lessons=False)
    group_chat_repo = FakeGroupChatRepo()
    parser_scheduler = FakeParserScheduler()

    asyncio.run(
        handle_group_chat_callbacks(
            callback,
            GroupChatCb(action="bind_exact", value=GROUP),
            bot,
            group_chat_repo,
            schedule_repo,
            parser_scheduler,
        )
    )

    assert group_chat_repo.upserts == 1
    assert group_chat_repo.stored.group_name == GROUP
    assert parser_scheduler.run_groups_calls == [[GROUP]]
    assert message.deleted == 1
    # Only the progress line is public; the confirmation is ephemeral.
    assert len(message.answers) == 1
    assert any(
        GROUP in sent["text"] and "успешно привязана" in sent["text"]
        for sent in bot.sent
    )


def test_setgroup_with_cached_lessons_sends_only_confirmation():
    message = FakeMessage()
    bot = FakeBot()
    message.bot = bot
    schedule_repo = FakeScheduleRepo(has_lessons=True)
    group_chat_repo = FakeGroupChatRepo()
    parser_scheduler = FakeParserScheduler()

    asyncio.run(
        cmd_set_group(
            message,
            bot,
            schedule_repo,
            group_chat_repo,
            parser_scheduler,
        )
    )

    assert group_chat_repo.upserts == 1
    assert group_chat_repo.stored.group_name == GROUP
    # Nothing to fetch, so no progress line — just the ephemeral confirmation.
    assert message.answers == []
    assert len(bot.sent) == 1
    assert "успешно привязана" in bot.sent[0]["text"]
    assert bot.sent[0]["ephemeral_message_parameters"].receiver_user_id == 42
    assert parser_scheduler.run_groups_calls == []
    assert schedule_repo.tracked == []


def test_bind_survives_progress_send_failure():
    """A failed progress notice must not abort the binding itself."""
    message = FakeMessage(fail_answer_on="⏳")
    bot = FakeBot()
    message.bot = bot
    schedule_repo = FakeScheduleRepo(has_lessons=False)
    group_chat_repo = FakeGroupChatRepo()
    parser_scheduler = FakeParserScheduler()

    asyncio.run(
        cmd_set_group(
            message,
            bot,
            schedule_repo,
            group_chat_repo,
            parser_scheduler,
        )
    )

    # The progress line never arrived, but the chat is still bound.
    assert not any("⏳" in text for text in message.answers)
    assert group_chat_repo.upserts == 1
    assert group_chat_repo.stored.group_name == GROUP
    assert parser_scheduler.run_groups_calls == [[GROUP]]
