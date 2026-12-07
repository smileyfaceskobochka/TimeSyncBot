"""Regression tests for forwarding ``/feedback`` to the admins (audit B1, B2).

The bot sets ``parse_mode="HTML"`` for every outgoing message.  The handler
interpolated the user's name and text straight into the admin header, so one
``<`` or ``&`` made Telegram reject the whole message: the feedback was lost
while the user was still told it had been sent.  Captions were also cut with
``admin_header[:1024]``, which can slice an HTML entity or the closing tag of
a user-injected tag, producing a caption Telegram refuses to parse.

These tests drive the real ``process_feedback`` handler with the shared fakes,
so they fail while the raw text is forwarded or the caption is cut blindly.
"""
import asyncio
from html.parser import HTMLParser
from types import SimpleNamespace

from tgbot.handlers import feedback as feedback_module
from tgbot.handlers.feedback import process_feedback
from tests.fakes import FakeMessage

ADMIN_IDS = [1001, 1002]
GROUP = "ИВТб-1301-06-00"


class FakeBot:
    """Records outgoing calls instead of talking to Telegram."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls: list[tuple[str, dict]] = []

    def _record(self, method: str, kwargs: dict) -> None:
        if self.fail:
            raise RuntimeError("Telegram server error: message not delivered")
        self.calls.append((method, kwargs))

    async def send_message(self, **kwargs):
        self._record("send_message", kwargs)

    async def send_photo(self, **kwargs):
        self._record("send_photo", kwargs)

    async def send_document(self, **kwargs):
        self._record("send_document", kwargs)

    async def send_video(self, **kwargs):
        self._record("send_video", kwargs)

    async def send_voice(self, **kwargs):
        self._record("send_voice", kwargs)

    def calls_to(self, method: str) -> list[dict]:
        return [kwargs for name, kwargs in self.calls if name == method]


class FakeState:
    def __init__(self):
        self.cleared = 0

    async def clear(self):
        self.cleared += 1


class FakeUserRepo:
    async def get_user(self, telegram_id):
        return SimpleNamespace(telegram_id=telegram_id, group_name=GROUP)


class FakeAnalyticsRepo:
    def __init__(self):
        self.actions = []

    async def log_action(self, user_id, action, detail=""):
        self.actions.append((user_id, action, detail))


class BalancedHtmlParser(HTMLParser):
    """Reports tags that are left open or closed in the wrong order."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.problems: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack:
            self.problems.append(f"stray </{tag}>")
        elif self.stack[-1] != tag:
            self.problems.append(f"</{tag}> closes <{self.stack[-1]}>")
        else:
            self.stack.pop()


def run_feedback(monkeypatch, message: FakeMessage, bot: FakeBot | None = None):
    monkeypatch.setattr(
        feedback_module, "config", SimpleNamespace(ADMIN_IDS=list(ADMIN_IDS))
    )
    bot = bot or FakeBot()
    state = FakeState()
    analytics = FakeAnalyticsRepo()
    asyncio.run(process_feedback(message, state, bot, FakeUserRepo(), analytics))
    return bot, message, state, analytics


def sent_payloads(bot: FakeBot) -> list[str]:
    """Every text a handler put into a send call, message body or caption."""
    payloads = [call["text"] for call in bot.calls_to("send_message")]
    for method in ("send_photo", "send_document", "send_video", "send_voice"):
        payloads.extend(call["caption"] for call in bot.calls_to(method))
    return payloads


def assert_balanced(payload: str) -> None:
    parser = BalancedHtmlParser()
    parser.feed(payload)
    parser.close()
    assert parser.stack == [], f"unclosed tags: {parser.stack}"
    assert not parser.problems, parser.problems


def test_feedback_escapes_user_text(monkeypatch):
    message = FakeMessage(
        text="<b>привет</b> & <script>",
        full_name="Иван <Тестов>",
        username="ivan_test",
    )

    bot, _, _, _ = run_feedback(monkeypatch, message)

    payloads = sent_payloads(bot)
    assert payloads, "feedback was not forwarded to any admin"
    for payload in payloads:
        assert "&lt;b&gt;" in payload
        assert "&lt;/b&gt;" in payload
        assert "&amp;" in payload
        assert "&lt;script&gt;" in payload
        assert "<script>" not in payload
        assert "Иван &lt;Тестов&gt;" in payload
        assert_balanced(payload)


def test_long_feedback_caption_keeps_html_valid(monkeypatch):
    # The leading <b> lands inside the 1024-character caption window: slicing
    # the finished header cuts the tag open instead of escaping it.
    message = FakeMessage(
        caption="<b>" + "б" * 5000,
        photo=[SimpleNamespace(file_id="photo-1")],
    )

    bot, _, _, _ = run_feedback(monkeypatch, message)

    captions = bot.calls_to("send_photo")
    assert len(captions) == len(ADMIN_IDS), "feedback was not forwarded"
    for call in captions:
        caption = call["caption"]
        assert len(caption) <= 1024
        assert len(caption) > 900, "caption budget is not being used"
        assert_balanced(caption)
        assert "&lt;b&gt;" in caption


def test_long_feedback_message_stays_within_limit(monkeypatch):
    message = FakeMessage(text="а" * 5000)

    bot, _, _, _ = run_feedback(monkeypatch, message)

    messages = bot.calls_to("send_message")
    assert len(messages) == len(ADMIN_IDS), "feedback was not forwarded"
    for call in messages:
        text = call["text"]
        assert len(text) <= 4096
        assert len(text) > 3900, "message budget is not being used"
        assert_balanced(text)
        assert "…" in text


def test_feedback_reports_failure_instead_of_success(monkeypatch):
    message = FakeMessage(text="тест")

    bot, message, state, analytics = run_feedback(monkeypatch, message, FakeBot(fail=True))

    replies = "\n".join(message.answers)
    assert "Не удалось" in replies
    assert "✅" not in replies
    assert "успешно отправлено" not in replies
    assert state.cleared == 1
    assert analytics.actions == [(42, "send_feedback", "delivered:0")]
