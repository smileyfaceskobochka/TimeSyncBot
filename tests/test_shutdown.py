"""Graceful shutdown: the signal handler must not exit the process.

``sys.exit`` inside a signal handler raises ``SystemExit`` at the point where
the interpreter happens to be running, which can skip the ``finally`` block of
``main()``: repositories and the bot session would never be closed while
polling is still in flight. The handler now asks the dispatcher to stop
polling and closes the notification scheduler, so ``start_polling`` returns
normally and ``main()``'s ``finally`` drains everything.
"""
from __future__ import annotations

import asyncio
import inspect
import signal

import pytest

import main
from tgbot.notification_scheduler import NotificationSchedulerService


class FakeDispatcher:
    """Records ``stop_polling`` calls without touching the network."""

    def __init__(self) -> None:
        self.stop_polling_calls = 0

    async def stop_polling(self) -> None:
        self.stop_polling_calls += 1


class FakeScheduler:
    """Records ``close`` calls; stands in for the notification scheduler."""

    def __init__(self) -> None:
        self.close_calls = 0

    async def close(self) -> None:
        self.close_calls += 1


def _run_handler(monkeypatch) -> tuple[FakeDispatcher, FakeScheduler, bool]:
    """Install fakes, call the handler on a running loop, drain its tasks.

    ``asyncio.create_task`` needs a running loop, exactly like the real
    handler running inside ``asyncio.run(main())``. A handler that raises
    ``SystemExit`` still has to be reported, so it is caught and returned.
    """
    dispatcher = FakeDispatcher()
    scheduler = FakeScheduler()
    # ``raising=False``: the point is to exercise the handler, not to fail
    # early on a missing module global.
    monkeypatch.setattr(main, "dispatcher", dispatcher, raising=False)
    monkeypatch.setattr(main, "parser_scheduler", scheduler)

    raised_system_exit = False

    async def invoke() -> None:
        nonlocal raised_system_exit
        try:
            main.signal_handler(signal.SIGTERM, None)
        except SystemExit:
            raised_system_exit = True
        # One yield is enough: both scheduled coroutines have no awaits.
        await asyncio.sleep(0)

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(invoke())
    finally:
        loop.close()

    return dispatcher, scheduler, raised_system_exit


def test_signal_handler_does_not_raise_systemexit(monkeypatch):
    _, _, raised_system_exit = _run_handler(monkeypatch)

    assert not raised_system_exit, (
        "signal_handler must let start_polling return so main()'s finally "
        "closes repositories and the bot session"
    )


def test_signal_handler_schedules_stop_polling_once(monkeypatch):
    dispatcher, _, _ = _run_handler(monkeypatch)

    assert dispatcher.stop_polling_calls == 1, (
        "draining polling requires exactly one Dispatcher.stop_polling() call"
    )


def test_signal_handler_schedules_scheduler_close(monkeypatch):
    _, scheduler, _ = _run_handler(monkeypatch)

    assert scheduler.close_calls == 1, (
        "the notification scheduler must be closed exactly once on shutdown"
    )


def test_scheduler_close_is_coroutine_function():
    assert inspect.iscoroutinefunction(NotificationSchedulerService.close), (
        "close() must be awaitable: the handler schedules it on the event loop"
    )
