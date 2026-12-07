from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, EphemeralMessageParameters
from aiogram.filters import Command
from tgbot.filters import AdminFilter
from tgbot.database.repositories import UserRepository, ParserSchedulerService
from tgbot.keyboards.inline import get_admin_menu_kb, get_bot_settings_kb
from tgbot.keyboards.callback_data import AdminCallback
from tgbot.config import config

admin_router = Router()
admin_router.message.filter(AdminFilter())
admin_router.callback_query.filter(AdminFilter())


def _is_ephemeral(message) -> bool:
    """Ephemeral messages (groups only) are edited with ephemeral methods."""
    return bool(getattr(message, "ephemeral_message_id", None))


async def _edit_panel(callback: CallbackQuery, text: str, reply_markup=None):
    message = callback.message
    if _is_ephemeral(message):
        await message.edit_ephemeral_text(text=text, reply_markup=reply_markup)
    else:
        await message.edit_text(text=text, reply_markup=reply_markup)


async def _edit_panel_markup(callback: CallbackQuery, reply_markup=None):
    message = callback.message
    if _is_ephemeral(message):
        await message.edit_ephemeral_reply_markup(reply_markup=reply_markup)
    else:
        await message.edit_reply_markup(reply_markup=reply_markup)


@admin_router.message(Command("admin"))
async def admin_start(message: Message):
    if message.chat.type in ("group", "supergroup"):
        # В групповых чатах отправляем эфемерно, чтобы не засорять чат и не раскрывать админку
        await message.bot.send_message(
            chat_id=message.chat.id,
            text="👑 <b>Панель администратора</b>",
            reply_markup=get_admin_menu_kb(),
            ephemeral_message_parameters=EphemeralMessageParameters(
                receiver_user_id=message.from_user.id
            )
        )
    else:
        await message.answer("👑 <b>Панель администратора</b>", reply_markup=get_admin_menu_kb())

@admin_router.message(Command("stop_bot"))
async def admin_stop_bot(message: Message):
    import os
    import signal
    await message.answer("🛑 <b>Бот выключается...</b>\nПроцесс на сервере будет остановлен.")
    # Send SIGTERM to own process to trigger graceful shutdown in main.py
    os.kill(os.getpid(), signal.SIGTERM)

@admin_router.callback_query(F.data == "admin_panel")
async def callback_admin_panel(callback: CallbackQuery):
    await _edit_panel(callback, "👑 <b>Панель администратора</b>", get_admin_menu_kb())
    await callback.answer()

@admin_router.callback_query(AdminCallback.filter(F.action == "sett"))
async def admin_settings(callback: CallbackQuery, user_repo: UserRepository):
    settings = await user_repo.get_settings()
    await _edit_panel(callback, "⚙️ <b>Настройки кнопок меню</b>", get_bot_settings_kb(settings))
    await callback.answer()

@admin_router.callback_query(AdminCallback.filter(F.action == "btn_tog"))
async def admin_toggle_btn(callback: CallbackQuery, callback_data: AdminCallback, user_repo: UserRepository):
    settings = await user_repo.get_settings()
    current_val = settings.get(callback_data.value, '1')
    new_val = '0' if current_val == '1' else '1'
    
    await user_repo.update_setting(callback_data.value, new_val)
    settings[callback_data.value] = new_val
    
    await _edit_panel_markup(callback, get_bot_settings_kb(settings))
    await callback.answer(f"Кнопка {'выключена' if new_val == '0' else 'включена'}")

@admin_router.callback_query(F.data == "admin_sync_groups")
async def admin_sync_groups(callback: CallbackQuery, parser_scheduler: ParserSchedulerService):
    await _edit_panel(callback, "⏳ Запускаю синхронизацию расписания на сервере...", get_admin_menu_kb())
    try:
        ok = await parser_scheduler.sync_groups()
        if ok:
            await _edit_panel(callback, "✅ Список групп и расписание успешно синхронизированы!", get_admin_menu_kb())
        else:
            await _edit_panel(callback, "❌ Синхронизация не удалась. Попробуйте позже.", get_admin_menu_kb())
    except Exception as e:
        await _edit_panel(callback, f"❌ Ошибка синхронизации: <code>{e}</code>", get_admin_menu_kb())
    await callback.answer()

@admin_router.callback_query(F.data == "admin_sync_occupancy")
async def admin_sync_occupancy(callback: CallbackQuery, parser_scheduler: ParserSchedulerService):
    await callback.message.edit_text("⏳ Запускаю обновление занятости аудиторий на сервере...", reply_markup=get_admin_menu_kb())
    try:
        ok = await parser_scheduler.sync_occupancy()
        await callback.message.edit_text("✅ Занятость аудиторий успешно обновлена!", reply_markup=get_admin_menu_kb())
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка при обновлении занятости: {e}", reply_markup=get_admin_menu_kb())
    await callback.answer()
