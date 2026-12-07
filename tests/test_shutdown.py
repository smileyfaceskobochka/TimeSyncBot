"""Graceful shutdown: the signal handler must not exit the process.

``sys.exit`` inside a signal handler raises ``SystemExit`` at the point where
the interpreter happens to be running, which can skip the ``finally`` block of
``main()``: repositories and the bot session would never be closed while
polling is still in flight. The handler now asks the dispatcher to stop
polling and closes the notification scheduler, so ``start_polling`` returns
normally and ``main()``'s ``finally`` drains everything.

A signal can also arrive during startup, after the handlers are registered but
before long polling begins. ``Dispatcher.stop_polling()`` raises
``RuntimeError("Polling is not started")`` in that state, so the handler only
records ``shutdown_requested`` and ``main()`` exits instead of polling.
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

    def __init__(self, *, fail_stop_polling: bool = False) -> None:
        self.stop_polling_calls = 0
        self.fail_stop_polling = fail_stop_polling

    async def stop_polling(self) -> None:
        self.stop_polling_calls += 1
        if self.fail_stop_polling:
            # What the real Dispatcher raises before start_polling runs.
            raise RuntimeError("Polling is not started")


class FakeScheduler:
    """Records ``close`` calls; stands in for the notification scheduler."""

    def __init__(self) -> None:
        self.close_calls = 0

    async def close(self) -> None:
        self.close_calls += 1


@pytest.fixture(autouse=True)
def fresh_shutdown_state(monkeypatch):
    """Start every test from the module's import-time state.

    ``raising=False`` on the fix's new globals: without them the tests must
    still exercise the handler (and fail on its behaviour), not die in setup.
    """
    monkeypatch.setattr(main, "dispatcher", None)
    monkeypatch.setattr(main, "parser_scheduler", None)
    monkeypatch.setattr(main, "shutdown_requested", False, raising=False)
    monkeypatch.setattr(main, "polling_started", False, raising=False)
    monkeypatch.setattr(main, "_shutdown_tasks", set(), raising=False)


def _run_handler(
    monkeypatch,
    *,
    polling_started: bool = True,
    dispatcher: FakeDispatcher | None = None,
) -> tuple[FakeDispatcher, FakeScheduler, bool]:
    """Install fakes, call the handler on a running loop, drain its tasks.

    ``asyncio.create_task`` needs a running loop, exactly like the real
    handler running inside ``asyncio.run(main())``. A handler that raises
    ``SystemExit`` still has to be reported, so it is caught and returned.
    """
    dispatcher = dispatcher or FakeDispatcher()
    scheduler = FakeScheduler()
    monkeypatch.setattr(main, "dispatcher", dispatcher)
    monkeypatch.setattr(main, "parser_scheduler", scheduler)
    monkeypatch.setattr(main, "polling_started", polling_started)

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


def test_signal_before_polling_does_not_start_polling(monkeypatch):
    """A SIGTERM in the startup window must not leave a broken stop task.

    Before polling there is no cycle to stop: calling stop_polling() there
    only raises RuntimeError inside a dangling task while main() goes on to
    poll, so the signal has to be recorded for main() to act on instead.
    """
    dispatcher = FakeDispatcher(fail_stop_polling=True)

    _, scheduler, raised_system_exit = _run_handler(
        monkeypatch, polling_started=False, dispatcher=dispatcher
    )

    assert dispatcher.stop_polling_calls == 0, (
        "stop_polling() before start_polling() only raises RuntimeError; "
        "main() must skip polling instead"
    )
    assert main.shutdown_requested is True, (
        "the startup-window signal must be recorded so main() returns "
        "instead of polling"
    )
    assert not raised_system_exit
    assert scheduler.close_calls == 1, (
        "the scheduler still has to be closed when the signal arrives early"
    )


def test_signal_after_polling_stops_it(monkeypatch):
    dispatcher, _, _ = _run_handler(monkeypatch, polling_started=True)

    assert dispatcher.stop_polling_calls == 1, (
        "once polling runs, the handler must ask the dispatcher to stop it"
    )
    assert main.shutdown_requested is True


def test_scheduler_close_is_coroutine_function():
    assert inspect.iscoroutinefunction(NotificationSchedulerService.close), (
        "close() must be awaitable: the handler schedules it on the event loop"
    )
