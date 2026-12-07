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
        self.chat = SimpleNamespace(id=-100, type=chat_type)
        self.from_user = SimpleNamespace(
            id=user_id, full_name=full_name, username=username
        )
        self.bot = None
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


class FakeCallbackQuery:
    """A callback query wrapping a :class:`FakeMessage`."""

    def __init__(self, message: FakeMessage | None = None, user_id: int = 42):
        self.from_user = SimpleNamespace(id=user_id)
        self.message = message if message is not None else FakeMessage()
        self.answers: list[dict] = []

    async def answer(self, text=None, show_alert=False, **kwargs):
        self.answers.append({"text": text, "show_alert": show_alert, **kwargs})
