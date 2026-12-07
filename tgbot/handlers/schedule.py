from datetime import date, timedelta
from typing import Optional
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from tgbot.database.repositories import (
    UserRepository,
    ScheduleRepository,
    AnalyticsRepository,
)
from tgbot.services.services import ScheduleService, format_week_schedule_expandable
from tgbot.keyboards.callback_data import ScheduleNav
from tgbot.keyboards.inline import get_schedule_hub_kb, get_main_menu
from tgbot.states.states import ScheduleState
from tgbot.services.utils import parse_date

schedule_router = Router()

DAYS_RU = {0: "Пн", 1: "Вт", 2: "Ср", 3: "Чт", 4: "Пт", 5: "Сб", 6: "Вс"}


@schedule_router.callback_query(F.data == "my_schedule")
async def show_my_schedule(
    callback: CallbackQuery,
    user_repo: UserRepository,
    analytics_repo: AnalyticsRepository,
    state: FSMContext,
):
    from aiogram.exceptions import TelegramBadRequest
    from tgbot.states.states import RegState

    await state.clear()
    user = await user_repo.get_user(callback.from_user.id)
    if not user or not user.group_name:
        await state.set_state(RegState.search_group)
        try:
            await callback.message.edit_text(
                "🔍 <b>Выберите свою группу</b>\n\n"
                "У вас ещё не установлена группа. Введите название или часть названия группы для поиска:\n\n"
                "<i>Например: ИВТб-1301 или просто ИВТ</i>"
            )
        except TelegramBadRequest:
            await callback.answer("Введите название вашей группы в чат.", show_alert=True)
        return

    await analytics_repo.log_action(
        callback.from_user.id, "view_my_schedule", user.group_name
    )
    
    is_fav = bool(user and user.group_name in user.favorites)
    try:
        await callback.message.edit_text(
            f"📅 <b>Ваше расписание для {user.group_name}</b>\nВыберите период:",
            reply_markup=get_schedule_hub_kb(user.group_name, is_favorite=is_fav, is_my_group=True),
        )
    except TelegramBadRequest:
        await callback.answer()


@schedule_router.message(Command("schedule"))
async def cmd_my_schedule(
    message: Message,
    user_repo: UserRepository,
    analytics_repo: AnalyticsRepository,
    state: FSMContext,
):
    from tgbot.states.states import RegState

    await state.clear()
    user = await user_repo.get_user(message.from_user.id)
    if not user or not user.group_name:
        await state.set_state(RegState.search_group)
        await message.answer(
            "🔍 <b>Выберите свою группу</b>\n\n"
            "У вас ещё не установлена группа. Введите название или часть названия группы для поиска:\n\n"
            "<i>Например: ИВТб-1301 или просто ИВТ</i>"
        )
        return

    await analytics_repo.log_action(
        message.from_user.id, "view_my_schedule", user.group_name
    )
    
    is_fav = bool(user and user.group_name in user.favorites)
    await message.answer(
        f"📅 <b>Ваше расписание для {user.group_name}</b>\nВыберите период:",
        reply_markup=get_schedule_hub_kb(user.group_name, is_favorite=is_fav, is_my_group=True),
    )


async def show_schedule_for_group(
    callback: CallbackQuery,
    group_name: str,
    target_date: date,
    user_repo: UserRepository,
    schedule_repo: ScheduleRepository,
    service: ScheduleService,
):
    user = await user_repo.get_user(callback.from_user.id)
    settings = user.settings if user and user.settings else None
    lessons, is_predicted = await schedule_repo.get_lessons_with_status(group_name, target_date)
    is_fav = bool(user and group_name in user.favorites)
    is_my = bool(user and user.group_name == group_name)
    rooms_copy = service.format_locations(lessons, settings=settings)

    await callback.message.edit_text(
        service.format_day(lessons, target_date, group_name, settings, is_predicted=is_predicted),
        reply_markup=get_schedule_hub_kb(group_name, current_date=target_date, is_favorite=is_fav, is_my_group=is_my, rooms_copy_text=rooms_copy),
    )


async def show_week_calendar(
    callback: CallbackQuery,
    group: str,
    state: FSMContext,
    selected_date: Optional[date] = None,
):
    """Показывает календарь на неделю для выбора даты"""
    from tgbot.keyboards.inline import get_week_calendar_kb

    today = date.today()
    base_date = today
    # A date outside today..today+6 gets its own week, so it can be greyed out.
    if selected_date is not None and not (today <= selected_date <= today + timedelta(days=6)):
        base_date = selected_date - timedelta(days=selected_date.weekday())

    await state.clear()  
    await callback.message.edit_text(
        "📅 <b>Выберите дату:</b>",
        reply_markup=get_week_calendar_kb(
            group, base_date=base_date, selected_date=selected_date
        ),
    )

@schedule_router.callback_query(ScheduleNav.filter())
async def navigate_schedule(
    callback: CallbackQuery,
    callback_data: ScheduleNav,
    user_repo: UserRepository,
    analytics_repo: AnalyticsRepository,
    schedule_repo: ScheduleRepository,
    service: ScheduleService,
    state: FSMContext,
):
    from aiogram.exceptions import TelegramBadRequest
    
    user = await user_repo.get_user(callback.from_user.id)
    settings = user.settings if user and user.settings else None
    current = date.fromisoformat(callback_data.current_date)
    group = callback_data.group

    
    if callback_data.action == "custom_day":
        await show_week_calendar(callback, group, state, selected_date=current)
        return

    if callback_data.action in ("week", "next_week"):
        if callback_data.action == "next_week":
            today = date.today()
            start_date = today - timedelta(days=today.weekday()) + timedelta(days=7)
        else:
            today = date.today()
            start_date = today - timedelta(days=today.weekday())
            
        end_date = start_date + timedelta(days=6)

        week_data = []
        for i in range(7):
            day_date = start_date + timedelta(days=i)
            lessons, is_predicted = await schedule_repo.get_lessons_with_status(group, day_date)
            week_data.append((day_date, lessons, is_predicted))

        week_text = format_week_schedule_expandable(week_data, group, start_date, end_date, settings=settings)
        is_fav = bool(user and group in user.favorites)
        is_my = bool(user and user.group_name == group)

        try:
            await callback.message.edit_text(
                text=week_text,
                reply_markup=get_schedule_hub_kb(group, current_date=start_date, is_favorite=is_fav, is_my_group=is_my)
            )
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                await callback.answer("Это расписание уже показано.")
            else:
                raise e
        return

    
    if callback_data.action == "show_date":
        target_date = current
        lessons, is_predicted = await schedule_repo.get_lessons_with_status(group, target_date)
            
        await analytics_repo.log_action(
            callback.from_user.id,
            "schedule_nav_calendar",
            f"group:{callback_data.group}, date:{target_date}",
        )
        
        is_fav = bool(user and group in user.favorites)
        is_my = bool(user and user.group_name == group)
        rooms_copy = service.format_locations(lessons, settings=settings)

        try:
            await callback.message.edit_text(
                text=service.format_day(lessons, target_date, group, settings, is_predicted=is_predicted),
                reply_markup=get_schedule_hub_kb(group, current_date=target_date, is_favorite=is_fav, is_my_group=is_my, rooms_copy_text=rooms_copy)
            )
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                await callback.answer("Это расписание уже показано.")
            else:
                raise e
        return

    
    if callback_data.action == "prev_day":
        new_date = current - timedelta(days=1)
        await analytics_repo.log_action(
            callback.from_user.id,
            f"schedule_nav_prev_day",
            f"group: {callback_data.group}, date:{new_date}",
        )
    elif callback_data.action == "next_day":
        new_date = current + timedelta(days=1)
        await analytics_repo.log_action(
            callback.from_user.id,
            f"schedule_nav_next_day",
            f"group: {callback_data.group}, date:{new_date}",
        )
    else:  # today
        new_date = date.today()
        await analytics_repo.log_action(
            callback.from_user.id,
            f"schedule_nav_today",
            f"group: {callback_data.group}, date:{new_date}",
        )

    lessons, is_predicted = await schedule_repo.get_lessons_with_status(group, new_date)
    is_fav = bool(user and group in user.favorites)
    is_my = bool(user and user.group_name == group)
    rooms_copy = service.format_locations(lessons, settings=settings)
    
    try:
        await callback.message.edit_text(
            text=service.format_day(lessons, new_date, group, settings, is_predicted=is_predicted),
            reply_markup=get_schedule_hub_kb(group, current_date=new_date, is_favorite=is_fav, is_my_group=is_my, rooms_copy_text=rooms_copy)
        )
    except TelegramBadRequest as e:
        if "message is not modified" in str(e):
            await callback.answer("Это расписание уже показано.")
        else:
            raise e
@schedule_router.message(ScheduleState.waiting_for_date, ~F.text.startswith("/"), ~F.text.in_({"📅 Сегодня", "📆 Завтра", "🗓 Неделя", "🏢 Аудитории", "👨‍🏫 Преподаватели", "⭐ Избранное", "🔎 Поиск группы", "⚙️ Настройки", "💬 Главное меню"}))
async def process_custom_date(
    message: Message,
    state: FSMContext,
    user_repo: UserRepository,
    schedule_repo: ScheduleRepository,
    service: ScheduleService,
):
    chosen_date = parse_date(message.text.strip())
    data = await state.get_data()
    group = data.get("group")
    user = await user_repo.get_user(message.from_user.id)
    is_fav = bool(user and group in user.favorites)
    is_my = bool(user and user.group_name == group)
    kb = get_schedule_hub_kb(group, is_favorite=is_fav, is_my_group=is_my)

    if not chosen_date:
        return await message.answer(
            "❌ Неверный формат даты. Введите в формате ДД.ММ (например, 25.12):",
            reply_markup=kb,
        )

    
    if chosen_date.year == 1900:
        chosen_date = chosen_date.replace(year=date.today().year)

    await state.clear()
    lessons, is_predicted = await schedule_repo.get_lessons_with_status(group, chosen_date)
    settings = user.settings if user and user.settings else None
    rooms_copy = service.format_locations(lessons, settings=settings)

    await message.answer(
        service.format_day(lessons, chosen_date, group, settings, is_predicted=is_predicted),
        reply_markup=get_schedule_hub_kb(group, current_date=chosen_date, is_favorite=is_fav, is_my_group=is_my, rooms_copy_text=rooms_copy),
    )
