"""The already-selected calendar day renders as a disabled button.

Bot API 10.3 lets an inline button carry ``disabled`` so the client greys it
out and swallows the press.  The date pickers use it for the day the user is
already looking at, instead of letting the press bounce back as an
"already shown" answer.

aiogram 3.34 models the field as ``DisabledButton | None`` rather than a
plain bool, so "disabled" is checked by type, not by identity with ``True``.
"""
from __future__ import annotations

from datetime import date, timedelta

from aiogram.types import DisabledButton, InlineKeyboardButton, InlineKeyboardMarkup

from tgbot.keyboards.callback_data import FreeRoomsDate, ScheduleNav
from tgbot.keyboards.inline import (
    get_free_rooms_calendar_kb,
    get_free_rooms_date_kb,
    get_schedule_hub_kb,
    get_week_calendar_kb,
)


def _buttons(markup: InlineKeyboardMarkup) -> list[InlineKeyboardButton]:
    return [button for row in markup.inline_keyboard for button in row]


def _disabled(markup: InlineKeyboardMarkup) -> list[InlineKeyboardButton]:
    return [
        button
        for button in _buttons(markup)
        if isinstance(button.disabled, DisabledButton)
    ]


def test_week_calendar_disables_only_the_selected_day() -> None:
    base = date(2026, 12, 7)
    selected = base + timedelta(days=2)

    markup = get_week_calendar_kb(
        "ИВТб-1301-01-00", base_date=base, selected_date=selected
    )

    disabled = _disabled(markup)
    assert len(disabled) == 1, "exactly one day may be disabled"

    pressed = ScheduleNav.unpack(disabled[0].callback_data)
    assert pressed.action == "show_date"
    assert pressed.current_date == selected.isoformat()
    assert pressed.group == "ИВТб-1301-01-00"

    for button in _buttons(markup):
        if button is disabled[0]:
            continue
        assert button.disabled is None


def test_week_calendar_disables_nothing_without_a_selection() -> None:
    markup = get_week_calendar_kb("ИВТб-1301-01-00", base_date=date(2026, 12, 7))

    assert _disabled(markup) == []


def test_week_calendar_disables_the_selected_day_far_from_today() -> None:
    base = date(2030, 1, 7)
    selected = base + timedelta(days=2)

    markup = get_week_calendar_kb(
        "ИВТб-1301-01-00", base_date=base, selected_date=selected
    )

    disabled = _disabled(markup)
    assert len(disabled) == 1
    assert ScheduleNav.unpack(disabled[0].callback_data).current_date == selected.isoformat()


def test_free_rooms_calendar_disables_only_the_selected_date() -> None:
    base = date(2026, 12, 7)
    selected = base + timedelta(days=4)

    markup = get_free_rooms_calendar_kb(base_date=base, selected_date=selected)

    disabled = _disabled(markup)
    assert len(disabled) == 1

    pressed = FreeRoomsDate.unpack(disabled[0].callback_data)
    assert pressed.action == "select"
    assert pressed.date == selected.isoformat()

    for button in _buttons(markup):
        if button is disabled[0]:
            continue
        assert button.disabled is None


def test_free_rooms_date_shortcuts_disable_only_the_selected_day() -> None:
    today = date.today()
    selected = today + timedelta(days=1)  # "Завтра"

    markup = get_free_rooms_date_kb(selected_date=selected)

    disabled = _disabled(markup)
    assert len(disabled) == 1
    assert disabled[0].text == "Завтра"
    assert FreeRoomsDate.unpack(disabled[0].callback_data).date == selected.isoformat()

    for button in _buttons(markup):
        if button is disabled[0]:
            continue
        assert button.disabled is None


def test_schedule_hub_disables_today_when_today_is_shown() -> None:
    today = date.today()

    markup = get_schedule_hub_kb("ИВТб-1301-01-00", current_date=today)

    disabled = _disabled(markup)
    assert len(disabled) == 1

    pressed = ScheduleNav.unpack(disabled[0].callback_data)
    assert pressed.action == "today"
    assert pressed.current_date == today.isoformat()

    for button in _buttons(markup):
        if button is disabled[0]:
            continue
        assert button.disabled is None


def test_schedule_hub_disables_nothing_for_another_day() -> None:
    markup = get_schedule_hub_kb(
        "ИВТб-1301-01-00", current_date=date.today() + timedelta(days=1)
    )

    assert _disabled(markup) == []


def test_schedule_hub_without_date_disables_nothing() -> None:
    """Screens that show no date ("Выберите период", upload success) must keep
    the Сегодня button live: it is the only way to open today's schedule."""
    today = date.today()

    markup = get_schedule_hub_kb("ИВТб-1301-01-00")

    assert _disabled(markup) == []

    today_buttons = [
        button
        for button in _buttons(markup)
        if button.callback_data
        and button.callback_data.startswith(f"{ScheduleNav.__prefix__}:")
        and ScheduleNav.unpack(button.callback_data).action == "today"
    ]
    assert len(today_buttons) == 1
    pressed = ScheduleNav.unpack(today_buttons[0].callback_data)
    assert pressed.current_date == today.isoformat()
    assert today_buttons[0].text == "• Сегодня •"
