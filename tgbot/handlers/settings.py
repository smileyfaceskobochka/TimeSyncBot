from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from tgbot.database.repositories import UserRepository, ScheduleRepository
from tgbot.keyboards.inline import get_user_settings_kb, get_electives_settings_kb
from tgbot.keyboards.callback_data import SettingCb, DigestTimeCb, ReminderMinutesCb, ElectiveCb

settings_router = Router()


def _shift_time(hhmm: str, delta_minutes: int = 30) -> str:
    """Shift 'HH:MM' by ±delta, wrapping across midnight."""
    try:
        h, m = map(int, hhmm.split(":"))
    except (ValueError, AttributeError):
        h, m = 7, 30
    total = (h * 60 + m + delta_minutes) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def _shift_minutes(cur: int, delta: int = 5, lo: int = 0, hi: int = 60) -> int:
    return max(lo, min(hi, cur + delta))


def _compute_hidden_electives(blocks: list[list[str]], selected: list[str]) -> list[str]:
    selected_set = {s.strip().lower() for s in selected if s}
    hidden: list[str] = []
    for block in blocks:
        if any(s.strip().lower() in selected_set for s in block):
            for s in block:
                if s.strip().lower() not in selected_set and s not in hidden:
                    hidden.append(s)
    return hidden

@settings_router.callback_query(F.data == "settings_menu")
async def settings_menu(callback: CallbackQuery, user_repo: UserRepository):
    user = await user_repo.get_user(callback.from_user.id)
    await callback.message.edit_text(
        "⚙️ <b>Настройки отображения</b>\n\nЗдесь вы можете настроить, какие элементы расписания будут видны:",
        reply_markup=get_user_settings_kb(user.settings)
    )
    await callback.answer()

@settings_router.callback_query(SettingCb.filter())
async def toggle_setting(callback: CallbackQuery, callback_data: SettingCb, user_repo: UserRepository):
    user = await user_repo.get_user(callback.from_user.id)
    if not user:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
        
    settings = user.settings
    current_val = getattr(settings, callback_data.field, False)
    new_val = not current_val

    # Если пользователь пытается включить рассылку или алерты, но не выбрал группу
    if new_val and callback_data.field in ("notify_daily", "notify_before_lesson") and not user.group_name:
        await callback.answer("⚠️ Сначала привяжите учебную группу через поиск!", show_alert=True)
        return

    setattr(settings, callback_data.field, new_val)
    user.settings = settings

    # Save to DB
    await user_repo.upsert_user(user)
    
    # Update keyboard
    await callback.message.edit_reply_markup(reply_markup=get_user_settings_kb(settings))
    status_text = "включено" if new_val else "выключено"
    await callback.answer(f"Настройка обновлена: {status_text}")


@settings_router.callback_query(DigestTimeCb.filter())
async def change_digest_time(callback: CallbackQuery, callback_data: DigestTimeCb, user_repo: UserRepository):
    user = await user_repo.get_user(callback.from_user.id)
    if not user:
        return await callback.answer("Пользователь не найден", show_alert=True)

    settings = user.settings
    delta = -30 if callback_data.action == "minus" else 30
    settings.notify_daily_time = _shift_time(settings.notify_daily_time, delta)
    user.settings = settings
    await user_repo.upsert_user(user)

    await callback.message.edit_reply_markup(reply_markup=get_user_settings_kb(settings))
    await callback.answer(f"Время дайджеста: {settings.notify_daily_time}")


@settings_router.callback_query(ReminderMinutesCb.filter())
async def change_reminder_minutes(callback: CallbackQuery, callback_data: ReminderMinutesCb, user_repo: UserRepository):
    user = await user_repo.get_user(callback.from_user.id)
    if not user:
        return await callback.answer("Пользователь не найден", show_alert=True)

    settings = user.settings
    delta = -5 if callback_data.action == "minus" else 5
    settings.notify_before_minutes = _shift_minutes(settings.notify_before_minutes, delta)
    user.settings = settings
    await user_repo.upsert_user(user)

    await callback.message.edit_reply_markup(reply_markup=get_user_settings_kb(settings))
    await callback.answer(f"Грань напоминания: {settings.notify_before_minutes} мин")


@settings_router.callback_query(ElectiveCb.filter(F.action == "menu"))
async def electives_menu(
    callback: CallbackQuery,
    user_repo: UserRepository,
    schedule_repo: ScheduleRepository,
):
    user = await user_repo.get_user(callback.from_user.id)
    if not user or not user.group_name:
        return await callback.answer("⚠️ Сначала привяжите учебную группу через поиск!", show_alert=True)

    blocks = await schedule_repo.get_group_electives(user.group_name)
    if not blocks:
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="« Назад к настройкам", callback_data="settings_menu"))
        await callback.message.edit_text(
            f"🔀 <b>Дисциплины по выбору ({user.group_name})</b>\n\n"
            "Для вашей группы дисциплины по выбору не найдены.",
            reply_markup=builder.as_markup(),
        )
        return await callback.answer()

    await callback.message.edit_text(
        f"🔀 <b>Дисциплины по выбору ({user.group_name})</b>\n\n"
        "Выберите свой предмет в каждом блоке — в расписании будет отображаться только он:",
        reply_markup=get_electives_settings_kb(blocks, user.settings.selected_electives),
    )
    await callback.answer()


@settings_router.callback_query(ElectiveCb.filter(F.action == "toggle"))
async def toggle_elective(
    callback: CallbackQuery,
    callback_data: ElectiveCb,
    user_repo: UserRepository,
    schedule_repo: ScheduleRepository,
):
    user = await user_repo.get_user(callback.from_user.id)
    if not user or not user.group_name:
        return await callback.answer("Пользователь или группа не найдены", show_alert=True)

    blocks = await schedule_repo.get_group_electives(user.group_name)
    if callback_data.block >= len(blocks) or callback_data.idx >= len(blocks[callback_data.block]):
        return await callback.answer("Список дисциплин обновился, откройте меню заново.", show_alert=True)

    block = blocks[callback_data.block]
    chosen = block[callback_data.idx]

    settings = user.settings
    selected = list(settings.selected_electives or [])
    block_lower = {s.strip().lower() for s in block}

    if chosen.strip().lower() in {s.strip().lower() for s in selected}:
        selected = [s for s in selected if s.strip().lower() != chosen.strip().lower()]
        answer_text = f"❌ Снято: {chosen}"
    else:
        selected = [s for s in selected if s.strip().lower() not in block_lower]
        selected.append(chosen)
        answer_text = f"✅ Выбрано: {chosen}"

    settings.selected_electives = selected
    settings.hidden_electives = _compute_hidden_electives(blocks, selected)
    user.settings = settings
    await user_repo.upsert_user(user)

    await callback.message.edit_reply_markup(
        reply_markup=get_electives_settings_kb(blocks, selected)
    )
    await callback.answer(answer_text)


@settings_router.callback_query(ElectiveCb.filter(F.action == "reset"))
async def reset_electives(
    callback: CallbackQuery,
    user_repo: UserRepository,
    schedule_repo: ScheduleRepository,
):
    user = await user_repo.get_user(callback.from_user.id)
    if not user or not user.group_name:
        return await callback.answer("Пользователь не найден", show_alert=True)

    blocks = await schedule_repo.get_group_electives(user.group_name)
    settings = user.settings
    settings.selected_electives = []
    settings.hidden_electives = []
    user.settings = settings
    await user_repo.upsert_user(user)

    await callback.message.edit_reply_markup(
        reply_markup=get_electives_settings_kb(blocks, [])
    )
    await callback.answer("🔄 Выбор сброшен, показываются все дисциплины")
