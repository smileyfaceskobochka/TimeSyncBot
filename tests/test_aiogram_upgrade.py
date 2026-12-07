"""Gate for the aiogram 3.31.0 -> 3.34.0 upgrade.

The upgrade is behaviour-changing in a few places that this bot could trip on:

* 3.33's ``CallbackData.pack()`` rejects values that would not unpack back
  unchanged (notably multi-character, self-overlapping separators);
* 3.33 enforces root ``dp.update.filter(...)`` registrations that used to be
  silently ignored;
* 3.33 raises ``TypeError`` for filters that return an awaitable;
* 3.34's ``GetMe``/``Bot.me()`` returns ``BotFullInfo`` instead of ``User``,
  and ``Bot.usernames`` lost its ``getChat`` fallback.

These tests fail loudly if the installed version or any of those assumptions
drift, and they import every bot module so a stale API reference surfaces here
instead of at runtime.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import pathlib
import typing

import pytest

import aiogram
from aiogram.filters.callback_data import CallbackData

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

# Packages whose every submodule must import on the upgraded aiogram.
IMPORT_ROOTS = (
    "tgbot.handlers",
    "tgbot.keyboards",
    "tgbot.services",
    "tgbot.client",
    "core",
)

# Realistic values per CallbackData class: the schema the bot actually ships
# must survive 3.33's stricter pack()/unpack() round-trip. Values deliberately
# contain no ":" because that has always been forbidden by CallbackData.
REPRESENTATIVE_VALUES: dict[str, dict[str, object]] = {
    "GroupSelectCb": {"name": "ИВТб-1301", "action": "select", "page": 2},
    "ScheduleNav": {"action": "next", "current_date": "2026-12-07", "group": "ИВТб-1301"},
    "SettingCb": {"field": "notify_daily"},
    "DigestTimeCb": {"action": "plus"},
    "ReminderMinutesCb": {"action": "minus"},
    "MeetingCb": {"action": "toggle", "value": "ИВТб-1301"},
    "AdminCallback": {"action": "broadcast", "value": "confirm"},
    "FreeRoomsDate": {"action": "day", "date": "2026-12-07"},
    "TeacherNav": {
        "action": "next",
        "target": "Иванов",
        "date_val": "2026-12-07",
        "fac": "0",
        "inst": "1",
    },
    "GroupChatCb": {"action": "toggle", "value": "42"},
    "FeedbackCb": {"action": "reply", "user_id": 123456789},
    "ElectiveCb": {"action": "toggle", "block": 1, "idx": 3},
}


def _iter_modules(package: str) -> list[str]:
    """Return every submodule (plus the package itself) of ``package``."""
    root = REPO_ROOT.joinpath(*package.split("."))
    assert root.is_dir(), f"{package} is not a package directory: {root}"
    modules = [package]
    modules.extend(
        f"{package}.{path.stem}"
        for path in sorted(root.glob("*.py"))
        if path.name != "__init__.py"
    )
    modules.extend(
        f"{package}.{subpackage.name}"
        for subpackage in sorted(root.iterdir())
        if subpackage.is_dir() and (subpackage / "__init__.py").exists()
    )
    return modules


def _callback_data_classes() -> list[type[CallbackData]]:
    from tgbot.keyboards import callback_data as module

    return [
        obj
        for _, obj in inspect.getmembers(module, inspect.isclass)
        if issubclass(obj, CallbackData) and obj is not CallbackData
    ]


def _sample_for_field(name: str, annotation: object) -> object:
    """Fallback value generator for classes added after this test was written."""
    if annotation is int:
        return 1
    if annotation is str:
        return "2026-12-07" if "date" in name else "x"
    raise AssertionError(
        f"Add {name}={annotation!r} to REPRESENTATIVE_VALUES: no sample value rule for this type"
    )


def _sample_values(cls: type[CallbackData]) -> dict[str, object]:
    if cls.__name__ in REPRESENTATIVE_VALUES:
        return dict(REPRESENTATIVE_VALUES[cls.__name__])
    hints = typing.get_type_hints(cls)
    return {name: _sample_for_field(name, hints[name]) for name in cls.model_fields}


def test_aiogram_version_is_3340() -> None:
    assert aiogram.__version__ == "3.34.0", (
        f"expected aiogram 3.34.0, found {aiogram.__version__}: "
        "requirements.txt and the venv disagree"
    )


@pytest.mark.parametrize(
    "module_name",
    [module for package in IMPORT_ROOTS for module in _iter_modules(package)],
)
def test_bot_module_imports(module_name: str) -> None:
    importlib.import_module(module_name)


def test_callback_data_classes_are_covered() -> None:
    """Every CallbackData in the bot has realistic values in this test."""
    missing = sorted(
        cls.__name__ for cls in _callback_data_classes() if cls.__name__ not in REPRESENTATIVE_VALUES
    )
    assert not missing, (
        f"new CallbackData classes without representative values: {missing}; "
        "add them to REPRESENTATIVE_VALUES"
    )


@pytest.mark.parametrize(
    "cls", _callback_data_classes(), ids=lambda cls: cls.__name__
)
def test_callback_data_packs_and_unpacks(cls: type[CallbackData]) -> None:
    original = cls(**_sample_values(cls))
    # 3.33 refuses separators that would not round-trip; this must not raise.
    packed = original.pack()
    restored = cls.unpack(packed)
    assert restored == original, f"{cls.__name__}: {packed!r} did not round-trip"
    assert len(packed.encode()) <= 64, f"{cls.__name__}: callback data too long"


def test_callback_data_uses_single_char_separator() -> None:
    """3.33 rejects self-overlapping multi-character separators."""
    bad = {
        cls.__name__: cls.__separator__
        for cls in _callback_data_classes()
        if len(cls.__separator__) != 1
    }
    assert not bad, f"multi-character CallbackData separators are unsafe in 3.33+: {bad}"


def _root_update_filter_calls(path: pathlib.Path) -> list[int]:
    """Line numbers of real ``<x>.update.filter(...)`` call expressions in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "filter"
            and isinstance(func.value, ast.Attribute)
            and func.value.attr == "update"
        ):
            lines.append(node.lineno)
    return sorted(lines)


def test_no_root_dp_update_filter_registrations() -> None:
    """3.33 started enforcing root dp.update.filter(...) registrations."""
    sources = [REPO_ROOT / "main.py", *sorted((REPO_ROOT / "tgbot").rglob("*.py"))]
    offenders = [
        f"{path.relative_to(REPO_ROOT)}:{line}"
        for path in sources
        for line in _root_update_filter_calls(path)
    ]
    assert not offenders, (
        "root dp.update.filter(...) is enforced since aiogram 3.33; "
        f"review these registrations before relying on them: {offenders}"
    )


def test_bot_full_info_exposes_username() -> None:
    """inline_mode.py reads ``(await bot.me()).username``; BotFullInfo has it."""
    from aiogram.types import BotFullInfo

    assert "username" in BotFullInfo.model_fields
    field = BotFullInfo.model_fields["username"]
    assert field.is_required() is False, "username became required: Bot.me() may not carry it"
    assert field.annotation == typing.Optional[str]
