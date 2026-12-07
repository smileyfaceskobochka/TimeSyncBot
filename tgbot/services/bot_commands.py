import logging
from aiogram import Bot
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeAllGroupChats,
    BotCommandScopeChat
)
from tgbot.config import config


async def setup_bot_metadata(bot: Bot):
    """
    Sets up contextual command menus and bot descriptions via Telegram Bot API.
    - Private chats: personal schedule, teacher search, free rooms, meetings, etc.
    - Group chats: today, tomorrow, week.
    - Group administrators: the group menu plus bind group / bind topic / chat settings.
    - Admin chats: admin panel, synchronizations.
    """
    try:
        # 1. Личные чаты с пользователями
        private_commands = [
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="schedule", description="Моё расписание"),
            BotCommand(command="week", description="Расписание на неделю"),
            BotCommand(command="next_week", description="Следующая неделя"),
            BotCommand(command="search", description="Поиск расписания группы"),
            BotCommand(command="teacher", description="Поиск преподавателя"),
            BotCommand(command="free", description="Свободные аудитории"),
            BotCommand(command="meet", description="Общие окна (встречи)"),
            BotCommand(command="favorites", description="⭐ Избранное"),
            BotCommand(command="feedback", description="✍️ Отзыв или предложение"),
            BotCommand(command="version", description="Версия бота"),
            BotCommand(command="help", description="Справка по боту"),
        ]
        await bot.set_my_commands(private_commands, scope=BotCommandScopeAllPrivateChats())

        # 2. Группы и супергруппы (беседы) — только публичные команды
        group_commands = [
            BotCommand(command="today", description="Расписание на сегодня"),
            BotCommand(command="tomorrow", description="Расписание на завтра"),
            BotCommand(command="week", description="Расписание на неделю"),
            BotCommand(command="next_week", description="Следующая неделя"),
            BotCommand(command="help", description="Справка по командам чата"),
        ]
        await bot.set_my_commands(group_commands, scope=BotCommandScopeAllGroupChats())

        # 3. Команды для администраторов групп и супергрупп.
        # Telegram показывает только самую конкретную область, поэтому публичные
        # команды группы нужно продублировать. /settings остаётся алиасом
        # /chat_settings в обработчике, но в меню его больше не рекламируем всем.
        group_admin_commands = group_commands + [
            BotCommand(command="setgroup", description="Привязать группу к чату"),
            BotCommand(command="settopic", description="Привязать рассылку к теме"),
            BotCommand(command="chat_settings", description="⚙️ Настройки авторассылки"),
        ]
        await bot.set_my_commands(
            group_admin_commands,
            scope=BotCommandScopeAllChatAdministrators(),
        )

        # 4. Команды для администраторов бота
        admin_commands = private_commands + [
            BotCommand(command="admin", description="👑 Панель администратора"),
            BotCommand(command="parser_status", description="Статус фонового парсера"),
            BotCommand(command="sync_occupancy", description="Синхронизация занятости"),
        ]
        for admin_id in config.ADMIN_IDS:
            try:
                await bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=admin_id))
            except Exception as e:
                logging.debug(f"Could not set admin commands for {admin_id}: {e}")

        # 5. Описание бота (отображается в пустом чате ДО нажатия кнопки Старт)
        description_text = (
            "🎓 TimeSyncBot — умный помощник по расписанию ВятГУ.\n\n"
            "✨ Возможности:\n"
            "• Быстрое расписание занятий для студентов (день / неделя / календарь)\n"
            "• Поиск преподавателей по кафедрам и институтам\n"
            "• Поиск свободных аудиторий в корпусах\n"
            "• Поиск общих окон между группами для встреч\n"
            "• Избранные группы и преподаватели\n"
            "• Автоматическая утренняя рассылка в беседы групп\n\n"
            "Нажмите «Запустить», чтобы начать!"
        )
        try:
            await bot.set_my_description(description_text)
        except Exception as e:
            logging.debug(f"Could not set bot description: {e}")

        # 6. Краткое описание бота (в профиле бота и при шеринге ссылки)
        short_desc = "Умный бот расписания ВятГУ: пары, преподаватели, свободные аудитории и авто-рассылки в беседы."
        try:
            await bot.set_my_short_description(short_desc)
        except Exception as e:
            logging.debug(f"Could not set bot short description: {e}")

        # 7. Подсказка в поле inline-режима (@bot …). set_my_settings появился
        # в новых Bot API, поэтому старый сервер не должен ломать старт.
        # callback_query_mode намеренно не задаём: все обработчики читают
        # callback.message, а режим 'inline'/'auto' заменяет его inline_message_id.
        try:
            await bot.set_my_settings(inline_query_placeholder="группа или преподаватель")
        except Exception as e:
            logging.debug(f"Could not set inline query placeholder: {e}")

        logging.info("✓ Bot contextual commands and descriptions registered")
    except Exception as e:
        logging.warning(f"Failed to configure bot metadata: {e}")
