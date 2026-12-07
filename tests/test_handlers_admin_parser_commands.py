"""Regression tests for the admin parser status commands.

``ParserSchedulerService.get_status()`` is a coroutine, but the handlers used to
call it without ``await``.  ``status['running']`` then raised
``TypeError: 'coroutine' object is not subscriptable``: ``/parser_status`` and its
Refresh button crashed, and ``/parser_run`` reported a successful run as
"Ошибка при запуске парсера" because the broad ``except`` swallowed the same
``TypeError``.

The fakes below keep ``get_status``/``run_now``/``run_parser_process`` as real
coroutine functions returning real dicts, so an un-awaited call cannot pass
silently.
"""
import asyncio
from datetime import datetime
from types import SimpleNamespace

from tgbot.handlers.admin_parser_commands import (
    callback_parser_status_refresh,
    cmd_parser_run,
    cmd_parser_status,
)


class FakeScheduler:
    def __init__(self, status: dict | None = None, run_result: dict | None = None):
        self._status = status or {
            "running": True,
            "last_run": datetime(2026, 12, 7, 9, 30, 0),
            "last_status": "success",
            "stats": {"total_runs": 7, "successful_runs": 6, "failed_runs": 1},
        }
        self._run_result = run_result or {"ok": True}
        self.status_calls = 0
        self.run_calls = 0

    async def get_status(self) -> dict:
        self.status_calls += 1
        # Fresh copy on every call, like the real server proxy does.
        return {
            **self._status,
            "stats": dict(self._status["stats"]),
        }

    async def run_parser_process(self) -> dict:
        self.run_calls += 1
        return dict(self._run_result)

    async def run_now(self) -> dict:
        self.run_calls += 1
        return dict(self._run_result)


class FakeMessage:
    def __init__(self):
        self.answers = []
        self.chat = SimpleNamespace(id=42, type="private")
        self.from_user = SimpleNamespace(id=42)
        self.bot = None

    async def answer(self, text, reply_markup=None, **kwargs):
        self.answers.append(text)

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.answers.append(text)


class FakeCallback:
    def __init__(self):
        self.from_user = SimpleNamespace(id=42)
        self.message = FakeMessage()
        self.answers = []

    async def answer(self, text=None, show_alert=False, **kwargs):
        self.answers.append((text, show_alert))


def test_parser_status_awaits_get_status():
    scheduler = FakeScheduler()
    message = FakeMessage()

    asyncio.run(cmd_parser_status(message, scheduler))

    assert scheduler.status_calls == 1
    assert message.answers, "handler sent no message"
    text = message.answers[-1]
    assert "✅ Работает" in text
    assert "Успешно" in text
    assert "7" in text


def test_parser_status_refresh_awaits_get_status():
    scheduler = FakeScheduler()
    callback = FakeCallback()

    asyncio.run(callback_parser_status_refresh(callback, scheduler))

    assert scheduler.status_calls == 1
    assert callback.message.answers, "refresh rendered no message"
    text = callback.message.answers[-1]
    assert "✅ Работает" in text
    assert callback.answers == [("✅ Обновлено", False)]


def test_parser_run_does_not_report_coroutine_error():
    scheduler = FakeScheduler(
        status={
            "running": True,
            "last_run": datetime(2026, 12, 7, 9, 30, 0),
            "last_status": "success",
            "stats": {"total_runs": 1, "successful_runs": 1, "failed_runs": 0},
        },
        run_result={"ok": True},
    )
    message = FakeMessage()

    asyncio.run(cmd_parser_run(message, scheduler))

    assert scheduler.run_calls == 1
    assert message.answers, "handler sent no reply"
    # First message announces the start, the last one carries the result.
    reply = message.answers[-1]
    assert "Парсер выполнен успешно" in reply
    assert "coroutine" not in reply.lower()
    assert "Ошибка при запуске парсера" not in reply
    assert scheduler.status_calls == 1
