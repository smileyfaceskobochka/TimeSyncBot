"""Group-admin surfaces must answer ephemerally in group chats (audit A1).

``/chat_settings``, ``/setgroup``, ``/settopic`` and the "post now" confirmation
used to post the bound group name, the post time and the topic id into the
group, where every student sees them.  They now go through the handlers'
``_reply_ephemeral`` helper: ``bot.send_message`` with
``EphemeralMessageParameters`` in groups and supergroups, ``message.answer`` in
private chats.  The schedule copy that "post now" sends to the group stays a
normal message.
"""
import asyncio
from types import SimpleNamespace

from aiogram.types import EphemeralMessageParameters

from tgbot.database.models import GroupChat
from tgbot.handlers.group_chat import (
    cmd_group_settings,
    cmd_set_group,
    cmd_set_topic,
    handle_group_chat_callbacks,
)
from tgbot.keyboards.callback_data import GroupChatCb
from tests.fakes import FakeBot, FakeCallbackQuery, FakeMessage

GROUP = "ИВТб-1302"
ADMIN_ID = 42


def _bound_chat(**overrides) -> GroupChat:
    values = dict(
        chat_id=-100,
        title="Чат группы",
        group_name=GROUP,
        auto_post=True,
        post_time="07:00",
        post_target="today",
        pin_message=False,
        topic_id=None,
        pin_replies=False,
    )
    values.update(overrides)
    return GroupChat(**values)


class FakeScheduleRepo:
    async def search_tracked_groups(self, query):
        return []

    async def search_groups(self, query):
        return [GROUP]

    async def has_lessons_for_group(self, group_name):
        return True

    async def set_group_tracked(self, group_name, is_tracked=True):
        return None

    async def get_lessons_with_status(self, group_name, day):
        return [], False


class FakeGroupChatRepo:
    def __init__(self, chat: GroupChat | None = None):
        self.chat = chat

    async def get_chat(self, chat_id):
        return self.chat

    async def upsert_chat(self, chat):
        self.chat = chat
        return None


class FakeParserScheduler:
    async def run_groups(self, groups):
        return True


def _ephemeral_sends(bot: FakeBot) -> list[dict]:
    return [call for call in bot.sent if call.get("ephemeral_message_parameters")]


def test_chat_settings_is_ephemeral():
    bot = FakeBot()
    message = FakeMessage(chat_type="supergroup", user_id=ADMIN_ID)
    message.bot = bot
    repo = FakeGroupChatRepo(_bound_chat())

    asyncio.run(cmd_group_settings(message, bot, repo))

    sent = _ephemeral_sends(bot)
    assert len(sent) == 1, "the settings panel was not sent"
    params = sent[0]["ephemeral_message_parameters"]
    assert isinstance(params, EphemeralMessageParameters)
    assert params.receiver_user_id == ADMIN_ID
    assert sent[0]["chat_id"] == message.chat.id
    assert sent[0]["reply_markup"] is not None, "the panel lost its keyboard"
    assert not message.answers, "the settings panel leaked into the group"


def test_setgroup_confirmation_is_ephemeral():
    bot = FakeBot()
    message = FakeMessage(
        text=f"/setgroup {GROUP}", chat_type="supergroup", user_id=ADMIN_ID
    )
    message.bot = bot
    repo = FakeGroupChatRepo()

    asyncio.run(
        cmd_set_group(message, bot, FakeScheduleRepo(), repo, FakeParserScheduler())
    )

    assert repo.chat is not None, "the chat was not bound"
    assert repo.chat.group_name == GROUP
    sent = _ephemeral_sends(bot)
    assert len(sent) == 1, "the binding confirmation was not sent"
    assert GROUP in sent[0]["text"]
    assert "успешно привязана" in sent[0]["text"]
    assert sent[0]["ephemeral_message_parameters"].receiver_user_id == ADMIN_ID
    assert not message.answers, "the binding confirmation leaked into the group"


def test_settopic_confirmation_is_ephemeral():
    bot = FakeBot()
    message = FakeMessage(text="/settopic", chat_type="supergroup", user_id=ADMIN_ID)
    message.message_thread_id = 55
    message.bot = bot
    repo = FakeGroupChatRepo(_bound_chat())

    asyncio.run(cmd_set_topic(message, bot, repo))

    assert repo.chat.topic_id == 55, "the topic was not bound"
    sent = _ephemeral_sends(bot)
    assert len(sent) == 1, "the topic confirmation was not sent"
    assert "Тема успешно привязана" in sent[0]["text"]
    assert sent[0]["ephemeral_message_parameters"].receiver_user_id == ADMIN_ID
    assert not message.answers, "the topic confirmation leaked into the group"


def test_settopic_off_is_ephemeral():
    bot = FakeBot()
    message = FakeMessage(
        text="/settopic off", chat_type="supergroup", user_id=ADMIN_ID
    )
    message.bot = bot
    repo = FakeGroupChatRepo(_bound_chat(topic_id=55))

    asyncio.run(cmd_set_topic(message, bot, repo))

    assert repo.chat.topic_id is None, "the topic binding was not removed"
    sent = _ephemeral_sends(bot)
    assert len(sent) == 1, "the topic-reset confirmation was not sent"
    assert "Привязка к теме снята" in sent[0]["text"]
    assert sent[0]["ephemeral_message_parameters"].receiver_user_id == ADMIN_ID
    assert not message.answers, "the topic-reset confirmation leaked into the group"


def test_anonymous_admin_falls_back_to_public_reply():
    """A group-authored message has no user to address: reply publicly."""
    bot = FakeBot()
    message = FakeMessage(
        text=f"/setgroup {GROUP}", chat_type="supergroup", user_id=1087968824
    )
    message.sender_chat = SimpleNamespace(id=message.chat.id)
    message.bot = bot
    repo = FakeGroupChatRepo()

    asyncio.run(
        cmd_set_group(message, bot, FakeScheduleRepo(), repo, FakeParserScheduler())
    )

    assert repo.chat is not None, "the chat was not bound"
    assert repo.chat.group_name == GROUP
    assert len(message.answers) == 1, "the anonymous admin got no confirmation"
    assert "успешно привязана" in message.answers[0]
    assert not _ephemeral_sends(bot), (
        "an ephemeral message was addressed to GroupAnonymousBot"
    )


def test_post_now_is_ephemeral():
    bot = FakeBot()
    message = FakeMessage(chat_type="supergroup", user_id=ADMIN_ID)
    message.bot = bot
    callback = FakeCallbackQuery(message, user_id=ADMIN_ID)
    repo = FakeGroupChatRepo(_bound_chat())

    asyncio.run(
        handle_group_chat_callbacks(
            callback,
            GroupChatCb(action="send_now"),
            bot,
            repo,
            FakeScheduleRepo(),
            FakeParserScheduler(),
        )
    )

    schedule_posts = [
        call for call in bot.sent if not call.get("ephemeral_message_parameters")
    ]
    assert len(schedule_posts) == 1, "the schedule itself was not posted to the group"
    assert schedule_posts[0]["text"].startswith("📢")

    confirmations = _ephemeral_sends(bot)
    assert len(confirmations) == 1, "the send-now confirmation was not ephemeral"
    params = confirmations[0]["ephemeral_message_parameters"]
    assert params.callback_query_id == callback.id
    assert params.receiver_user_id is None, "a callback reply resolved a user id"
    assert confirmations[0]["chat_id"] is None, "a callback reply targeted a chat"
    assert not message.answers, "the confirmation leaked into the group"


def test_callback_bind_confirmation_uses_callback_query_id():
    """``bind_exact`` was answered by user id; the callback id is all it needs."""
    bot = FakeBot()
    message = FakeMessage(chat_type="supergroup", user_id=ADMIN_ID)
    message.bot = bot
    callback = FakeCallbackQuery(message, user_id=ADMIN_ID)
    repo = FakeGroupChatRepo()

    asyncio.run(
        handle_group_chat_callbacks(
            callback,
            GroupChatCb(action="bind_exact", value=GROUP),
            bot,
            repo,
            FakeScheduleRepo(),
            FakeParserScheduler(),
        )
    )

    assert repo.chat is not None, "the chat was not bound"
    confirmations = [
        call
        for call in _ephemeral_sends(bot)
        if "успешно привязана" in call["text"]
    ]
    assert len(confirmations) == 1, "the binding confirmation was not ephemeral"
    params = confirmations[0]["ephemeral_message_parameters"]
    assert params.callback_query_id == callback.id
    assert params.receiver_user_id is None, "a callback reply resolved a user id"
    assert confirmations[0]["chat_id"] is None, "a callback reply targeted a chat"
    assert not message.answers, "the confirmation leaked into the group"


def test_ephemeral_callback_bind_never_replaces_the_callback_message():
    """A callback from an ephemeral message must not use replace_callback_query_message."""
    bot = FakeBot()
    message = FakeMessage(
        ephemeral_message_id=9, chat_type="supergroup", user_id=ADMIN_ID
    )
    message.bot = bot
    callback = FakeCallbackQuery(message, user_id=ADMIN_ID)
    repo = FakeGroupChatRepo(_bound_chat())

    asyncio.run(
        handle_group_chat_callbacks(
            callback,
            GroupChatCb(action="bind_exact", value=GROUP),
            bot,
            repo,
            FakeScheduleRepo(),
            FakeParserScheduler(),
        )
    )

    confirmations = [
        call
        for call in _ephemeral_sends(bot)
        if "успешно привязана" in call["text"]
    ]
    assert len(confirmations) == 1
    params = confirmations[0]["ephemeral_message_parameters"]
    assert params.replace_callback_query_message is False, (
        "an ephemeral callback message was replaced instead of edited"
    )


def test_anonymous_admin_callback_reply_stays_ephemeral():
    """No user id means an anonymous admin presser still gets a private answer."""
    bot = FakeBot()
    message = FakeMessage(chat_type="supergroup", user_id=1087968824)
    message.sender_chat = SimpleNamespace(id=message.chat.id)
    message.bot = bot
    callback = FakeCallbackQuery(message, user_id=1087968824)
    repo = FakeGroupChatRepo(_bound_chat())

    asyncio.run(
        handle_group_chat_callbacks(
            callback,
            GroupChatCb(action="send_now"),
            bot,
            repo,
            FakeScheduleRepo(),
            FakeParserScheduler(),
        )
    )

    confirmations = _ephemeral_sends(bot)
    assert len(confirmations) == 1, "the anonymous admin got no ephemeral reply"
    params = confirmations[0]["ephemeral_message_parameters"]
    assert params.callback_query_id == callback.id
    assert not message.answers, "the anonymous admin got a public reply"


def test_ephemeral_panel_callbacks_use_ephemeral_edits():
    """The panel is ephemeral now, so its buttons must edit it ephemerally."""
    bot = FakeBot()
    message = FakeMessage(
        ephemeral_message_id=7, chat_type="supergroup", user_id=ADMIN_ID
    )
    message.bot = bot
    callback = FakeCallbackQuery(message, user_id=ADMIN_ID)
    repo = FakeGroupChatRepo(_bound_chat())

    asyncio.run(
        handle_group_chat_callbacks(
            callback,
            GroupChatCb(action="toggle_auto"),
            bot,
            repo,
            FakeScheduleRepo(),
            FakeParserScheduler(),
        )
    )

    assert repo.chat.auto_post is False
    assert message.calls_to("edit_ephemeral_text"), (
        "the ephemeral settings panel was edited with the plain method"
    )
    assert not message.calls_to("edit_text"), "an ephemeral panel used edit_text"
    assert callback.answers[0]["text"] == "Авторассылка: Выключена"


def test_close_deletes_ephemeral_panel_ephemerally():
    bot = FakeBot()
    message = FakeMessage(
        ephemeral_message_id=8, chat_type="supergroup", user_id=ADMIN_ID
    )
    message.bot = bot
    callback = FakeCallbackQuery(message, user_id=ADMIN_ID)

    asyncio.run(
        handle_group_chat_callbacks(
            callback,
            GroupChatCb(action="close"),
            bot,
            FakeGroupChatRepo(_bound_chat()),
            FakeScheduleRepo(),
            FakeParserScheduler(),
        )
    )

    assert message.calls_to("delete_ephemeral"), (
        "the ephemeral settings panel was deleted with the plain method"
    )
    assert not message.calls_to("delete"), "an ephemeral panel used delete"


def test_private_chat_still_answers_normally():
    bot = FakeBot()
    message = FakeMessage(chat_type="private", user_id=ADMIN_ID)
    message.bot = bot
    repo = FakeGroupChatRepo(_bound_chat())

    asyncio.run(cmd_group_settings(message, bot, repo))

    assert len(message.answers) == 1, "the private panel was not answered"
    assert not _ephemeral_sends(bot), "a private panel used an ephemeral send"
