"""Reusable Telegram fakes for handler tests.

Only the pieces the admin-panel tests need live here; Task 20 extends this
module.  Every edit method records its call instead of raising, so a handler
that picks the wrong edit method is observable rather than silently failing.
"""
from types import SimpleNamespace


class FakeMessage:
    """A message that records every method a handler calls on it.

    ``ephemeral_message_id`` mirrors aiogram 3.34: an ephemeral message has a
    real ``ephemeral_message_id`` (and ``message_id == 0``), a normal message
    has ``ephemeral_message_id is None`` and a non-zero ``message_id``.
    """

    def __init__(
        self,
        ephemeral_message_id=None,
        chat_type="private",
        *,
        message_id: int | None = None,
        text=None,
        caption=None,
        photo=None,
        document=None,
        video=None,
        voice=None,
        user_id=42,
        full_name="Test User",
        username=None,
    ):
        self.ephemeral_message_id = ephemeral_message_id
        # Ephemeral messages report message_id == 0; normal messages carry a
        # real id.  An explicit message_id always wins.
        if message_id is None:
            message_id = 0 if ephemeral_message_id else 1
        self.message_id = message_id
        self.chat = SimpleNamespace(id=-100, type=chat_type, title="Test Group")
        self.from_user = SimpleNamespace(
            id=user_id, full_name=full_name, username=username
        )
        self.bot = None
        self.message_thread_id = None
        self.sender_chat = None
        self.text = text
        self.caption = caption
        self.photo = photo
        self.document = document
        self.video = video
        self.voice = voice
        self.reactions: list = []
        self.copied_to: list[int] = []
        self.calls: list[tuple[str, dict]] = []
        self.answers: list[str] = []

    def calls_to(self, method: str) -> list[dict]:
        """Keyword arguments of every call to ``method``, in order."""
        return [kwargs for name, kwargs in self.calls if name == method]

    @property
    def methods(self) -> list[str]:
        return [name for name, _ in self.calls]

    async def answer(self, text, reply_markup=None, **kwargs):
        self.answers.append(text)
        self.calls.append(
            ("answer", {"text": text, "reply_markup": reply_markup, **kwargs})
        )

    async def react(self, reactions):
        self.reactions.append(reactions)

    async def copy_to(self, chat_id):
        self.copied_to.append(chat_id)

    async def edit_text(self, text=None, reply_markup=None, **kwargs):
        self.calls.append(
            ("edit_text", {"text": text, "reply_markup": reply_markup, **kwargs})
        )

    async def edit_reply_markup(self, reply_markup=None, **kwargs):
        self.calls.append(
            ("edit_reply_markup", {"reply_markup": reply_markup, **kwargs})
        )

    async def edit_ephemeral_text(self, text=None, reply_markup=None, **kwargs):
        self.calls.append(
            (
                "edit_ephemeral_text",
                {"text": text, "reply_markup": reply_markup, **kwargs},
            )
        )

    async def edit_ephemeral_reply_markup(self, reply_markup=None, **kwargs):
        self.calls.append(
            (
                "edit_ephemeral_reply_markup",
                {"reply_markup": reply_markup, **kwargs},
            )
        )

    async def delete(self, **kwargs):
        self.calls.append(("delete", kwargs))

    async def delete_ephemeral(self, **kwargs):
        self.calls.append(("delete_ephemeral", kwargs))


class FakeBot:
    """A bot that records outgoing messages instead of talking to Telegram.

    ``get_chat_member`` reports a chat creator so ``_is_admin`` lets the caller
    through; every ``send_message`` is kept with its full keyword arguments, so
    tests can tell an ephemeral send (``ephemeral_message_parameters``) from a
    normal one.
    """

    def __init__(self, member_status="creator"):
        self.member_status = member_status
        self.members_asked: list[tuple[int, int]] = []
        self.sent: list[dict] = []
        self.pinned: list[dict] = []

    async def get_chat_member(self, chat_id, user_id):
        self.members_asked.append((chat_id, user_id))
        return SimpleNamespace(status=self.member_status)

    async def send_message(self, chat_id=None, text=None, **kwargs):
        self.sent.append({"chat_id": chat_id, "text": text, **kwargs})
        return SimpleNamespace(message_id=len(self.sent) + 100)

    async def pin_chat_message(self, **kwargs):
        self.pinned.append(kwargs)
        return True


class FakeCallbackQuery:
    """A callback query wrapping a :class:`FakeMessage`."""

    def __init__(
        self,
        message: FakeMessage | None = None,
        user_id: int = 42,
        callback_id: str = "callback-1",
    ):
        self.id = callback_id
        self.from_user = SimpleNamespace(id=user_id)
        self.message = message if message is not None else FakeMessage()
        self.answers: list[dict] = []

    async def answer(self, text=None, show_alert=False, **kwargs):
        self.answers.append({"text": text, "show_alert": show_alert, **kwargs})
