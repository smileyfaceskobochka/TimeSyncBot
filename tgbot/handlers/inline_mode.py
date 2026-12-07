import asyncio
import hashlib
import logging
from datetime import date, timedelta
from typing import List

from aiogram import Router
from aiogram.types import (
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultsButton,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)

from tgbot.database.repositories import ScheduleRepository, UserRepository
from tgbot.services.services import ScheduleService, format_week_schedule_expandable
from tgbot.handlers.teacher import _format_teacher_day
from tgbot.client.gateway import TeacherGateway

inline_router = Router()

logger = logging.getLogger(__name__)

# Сколько карточек отдаём за один ответ inline-клиенту; остальное — next_offset.
INLINE_PAGE_SIZE = 10
BOT_BUTTON_TEXT = "Открыть бота"
ARTICLE_BUTTON_TEXT = "📅 Открыть бота"


def _bot_url(bot_uname: str) -> str:
    return f"https://t.me/{bot_uname}"


def _open_bot_keyboard(bot_uname: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text=ARTICLE_BUTTON_TEXT, url=_bot_url(bot_uname))
        ]]
    )


def _page_offset(raw_offset: str) -> int:
    """Telegram присылает offset строкой; всё непонятное считаем первой страницей."""
    try:
        return max(0, int(raw_offset or "0"))
    except (TypeError, ValueError):
        return 0


@inline_router.inline_query()
async def handle_inline_query(
    inline_query: InlineQuery,
    schedule_repo: ScheduleRepository,
    user_repo: UserRepository,
    service: ScheduleService,
    teacher: TeacherGateway,
):
    """
    Handles inline queries like:
    @vyatsuts_bot
    @vyatsuts_bot ИВТб-1301
    @vyatsuts_bot Долженкова
    """
    query = inline_query.query.strip()
    logger.info(f"Inline query from {inline_query.from_user.id}: '{query}'")
    results = []
    today = date.today()
    tomorrow = today + timedelta(days=1)
    offset = _page_offset(inline_query.offset)
    page_end = offset + INLINE_PAGE_SIZE

    # 0. Один раз на запрос: имя бота нужно и для подсказки, и для кнопок возврата.
    bot_user = await inline_query.bot.me()
    bot_uname = bot_user.username or "vyatsuts_bot"
    open_bot_markup = _open_bot_keyboard(bot_uname)
    top_button = InlineQueryResultsButton(
        text=BOT_BUTTON_TEXT,
        start_parameter="inline",
    )

    # 1. Если запрос пустой — показываем персональное расписание пользователя
    if not query:
        user = await user_repo.get_user(inline_query.from_user.id)
        if user and user.group_name:
            # Сегодня
            lessons, is_pred = await schedule_repo.get_lessons_with_status(user.group_name, today)
            text_today = service.format_day(lessons, today, user.group_name, user.settings, is_predicted=is_pred)
            results.append(
                InlineQueryResultArticle(
                    id=f"my_today_{today.isoformat()}",
                    title=f"📅 {user.group_name} — Сегодня",
                    description="Отправить расписание вашей группы на сегодня",
                    input_message_content=InputTextMessageContent(
                        message_text=text_today,
                        parse_mode="HTML"
                    ),
                    reply_markup=open_bot_markup
                )
            )
            # Завтра
            lessons_tmrw, is_pred_tmrw = await schedule_repo.get_lessons_with_status(user.group_name, tomorrow)
            text_tmrw = service.format_day(lessons_tmrw, tomorrow, user.group_name, user.settings, is_predicted=is_pred_tmrw)
            results.append(
                InlineQueryResultArticle(
                    id=f"my_tmrw_{tomorrow.isoformat()}",
                    title=f"📅 {user.group_name} — Завтра",
                    description="Отправить расписание вашей группы на завтра",
                    input_message_content=InputTextMessageContent(
                        message_text=text_tmrw,
                        parse_mode="HTML"
                    ),
                    reply_markup=open_bot_markup
                )
            )
            # Вся неделя
            monday = today - timedelta(days=today.weekday())
            sunday = monday + timedelta(days=6)
            my_week_data = []
            for i in range(7):
                d = monday + timedelta(days=i)
                d_lessons, is_p = await schedule_repo.get_lessons_with_status(user.group_name, d)
                my_week_data.append((d, d_lessons, is_p))
            text_week = format_week_schedule_expandable(my_week_data, user.group_name, monday, sunday, settings=user.settings)
            results.append(
                InlineQueryResultArticle(
                    id=f"my_week_{monday.isoformat()}",
                    title=f"📆 {user.group_name} — Вся неделя",
                    description="Отправить недельное расписание с цитатами",
                    input_message_content=InputTextMessageContent(
                        message_text=text_week,
                        parse_mode="HTML"
                    ),
                    reply_markup=open_bot_markup
                )
            )

        results.append(
            InlineQueryResultArticle(
                id="help_hint",
                title="🔍 Поиск группы или преподавателя",
                description="Начните вводить название группы (ИВТб-1301) или фамилию преподавателя",
                input_message_content=InputTextMessageContent(
                    message_text=(
                        "🎓 <b>TimeSyncBot</b> — расписание ВятГУ прямо в этом чате!\n\n"
                        f"Используйте: <code>@{bot_uname} [группа или преподаватель]</code>"
                    ),
                    parse_mode="HTML"
                ),
                reply_markup=open_bot_markup
            )
        )
        return await inline_query.answer(
            results,
            cache_time=10,
            is_personal=True,
            button=top_button,
        )

    # 2. Поиск совпадений по группам
    found_groups = await schedule_repo.search_groups(query)
    logger.info(f"Found groups for '{query}': {found_groups}")
    group_results = []
    for grp in found_groups[:3]:
        # Сегодня
        lessons, is_pred = await schedule_repo.get_lessons_with_status(grp, today)
        text_today = service.format_day(lessons, today, grp, None, is_predicted=is_pred)
        group_results.append(
            InlineQueryResultArticle(
                id=hashlib.md5(f"{grp}_today_{today.isoformat()}".encode()).hexdigest(),
                title=f"📅 {grp} — Сегодня",
                description=f"Расписание группы {grp} на сегодня",
                input_message_content=InputTextMessageContent(
                    message_text=text_today,
                    parse_mode="HTML"
                ),
                reply_markup=open_bot_markup
            )
        )

        # Завтра
        lessons_tmrw, is_pred_tmrw = await schedule_repo.get_lessons_with_status(grp, tomorrow)
        text_tmrw = service.format_day(lessons_tmrw, tomorrow, grp, None, is_predicted=is_pred_tmrw)
        group_results.append(
            InlineQueryResultArticle(
                id=hashlib.md5(f"{grp}_tmrw_{tomorrow.isoformat()}".encode()).hexdigest(),
                title=f"📅 {grp} — Завтра",
                description=f"Расписание группы {grp} на завтра",
                input_message_content=InputTextMessageContent(
                    message_text=text_tmrw,
                    parse_mode="HTML"
                ),
                reply_markup=open_bot_markup
            )
        )

        # Вся неделя
        monday = today - timedelta(days=today.weekday())
        sunday = monday + timedelta(days=6)
        grp_week_data = []
        for i in range(7):
            d = monday + timedelta(days=i)
            d_lessons, is_p = await schedule_repo.get_lessons_with_status(grp, d)
            grp_week_data.append((d, d_lessons, is_p))
        text_week = format_week_schedule_expandable(grp_week_data, grp, monday, sunday)
        group_results.append(
            InlineQueryResultArticle(
                id=hashlib.md5(f"{grp}_week_{monday.isoformat()}".encode()).hexdigest(),
                title=f"📆 {grp} — Вся неделя",
                description=f"Расписание группы {grp} на неделю",
                input_message_content=InputTextMessageContent(
                    message_text=text_week,
                    parse_mode="HTML"
                ),
                reply_markup=open_bot_markup
            )
        )

    # 3. Поиск преподавателя
    # Сначала локальная база (мгновенно), при пустом результате — полное
    # расписание через сервер (TeacherGateway); фоллбэк обратно на локальную БД.
    found_teachers = await schedule_repo.search_teachers(query)
    if not found_teachers and len(query) >= 2:
        try:
            found_teachers = await asyncio.wait_for(teacher.search(query), timeout=2.5)
        except Exception as e:
            logger.debug(f"Teacher server search skipped/timed out: {e}")

    logger.info(f"Found teachers for '{query}': {found_teachers}")

    # Каждый преподаватель даёт две карточки («Сегодня» и «Завтра»), поэтому
    # страница начинается с teacher-индекса, покрывающего окно [offset, page_end).
    group_count = len(group_results)
    total_articles = group_count + 2 * len(found_teachers)
    first_teacher = max(0, (offset - group_count) // 2)
    last_teacher = min(
        len(found_teachers),
        max(0, (page_end - group_count) // 2 + 1),
    )

    for t_index in range(first_teacher, last_teacher):
        t_name = found_teachers[t_index]
        try:
            dict_lessons = await asyncio.wait_for(teacher.get_lessons(t_name, today), timeout=2.5)
        except Exception:
            dict_lessons = []

        if not dict_lessons:
            t_lessons = await schedule_repo.get_lessons_for_teacher(t_name)
            dict_lessons = [{
                "date": l.date,
                "pair_number": l.pair_number,
                "start_time": l.start_time,
                "end_time": l.end_time,
                "subject": l.subject,
                "class_type": l.class_type,
                "building": l.building,
                "room": l.room,
                "groups": l.group_name,
                "raw_info": l.raw_info,
            } for l in t_lessons]

        dept_name = await teacher.get_department(t_name)

        today_position = group_count + 2 * t_index
        text_today = _clip(_format_teacher_day(t_name, dict_lessons, today, dept_name=dept_name))
        if offset <= today_position < page_end:
            results.append(
                InlineQueryResultArticle(
                    id=hashlib.md5(f"teach_{t_name}_today_{today.isoformat()}".encode()).hexdigest(),
                    title=f"👨‍🏫 {t_name} — Сегодня",
                    description=f"Расписание преподавателя {t_name} на сегодня",
                    input_message_content=InputTextMessageContent(
                        message_text=text_today,
                        parse_mode="HTML"
                    ),
                    reply_markup=open_bot_markup
                )
            )
        text_tmrw = _clip(_format_teacher_day(t_name, dict_lessons, tomorrow, dept_name=dept_name))
        if offset <= today_position + 1 < page_end:
            results.append(
                InlineQueryResultArticle(
                    id=hashlib.md5(f"teach_{t_name}_tmrw_{tomorrow.isoformat()}".encode()).hexdigest(),
                    title=f"👨‍🏫 {t_name} — Завтра",
                    description=f"Расписание преподавателя {t_name} на завтра",
                    input_message_content=InputTextMessageContent(
                        message_text=text_tmrw,
                        parse_mode="HTML"
                    ),
                    reply_markup=open_bot_markup
                )
            )

    # Групповые карточки всегда идут первыми в общем списке.
    results = [
        article
        for index, article in enumerate(group_results)
        if offset <= index < page_end
    ] + results

    next_offset = str(page_end) if total_articles > page_end else ""

    # 4. Никогда не отвечаем пустотой: иначе клиент показывает «нет результатов»
    # и кажется, что инлайн «не работает» (кейс @vyatsuts_bot Долженкова).
    # Пустая страница (offset за последней карточкой) тоже получает карточку.
    if total_articles == 0 or not results:
        results = [
            InlineQueryResultArticle(
                id=hashlib.md5(f"nores_{query}_{today.isoformat()}".encode()).hexdigest(),
                title="😕 Ничего не найдено",
                description="Попробуйте уточнить группу или фамилию, либо откройте бота для поиска",
                input_message_content=InputTextMessageContent(
                    message_text=(
                        f"🔍 По запросу <b>{query}</b> ничего не найдено.\n\n"
                        "Попробуйте ввести название группы (например, <code>ИВТб-1301</code>) "
                        "или фамилию преподавателя точнее, либо откройте бота и используйте /teacher."
                    ),
                    parse_mode="HTML"
                ),
                reply_markup=open_bot_markup
            )
        ]
        logger.info(f"Returning fallback inline result for query: '{query}'")
        return await inline_query.answer(
            results,
            cache_time=5,
            is_personal=True,
            button=top_button,
        )

    logger.info(
        f"Returning {len(results)} inline results for query: '{query}' "
        f"(offset {offset}, next '{next_offset}')"
    )
    try:
        await inline_query.answer(
            results,
            cache_time=30,
            is_personal=False,
            next_offset=next_offset,
            button=top_button,
        )
    except Exception as e:
        # Чаще всего — слишком длинный текст статьи. Урезаем и пробуем ещё раз,
        # чтобы инлайн в любом случае что-то показал.
        logger.error(f"Inline answer failed, retrying truncated: {e}", exc_info=True)
        truncated = []
        for r in results:
            content = r.input_message_content
            if isinstance(content, InputTextMessageContent):
                truncated.append(
                    InlineQueryResultArticle(
                        id=r.id,
                        title=r.title,
                        description=r.description,
                        input_message_content=InputTextMessageContent(
                            message_text=_clip(content.message_text),
                            parse_mode="HTML"
                        ),
                        reply_markup=r.reply_markup
                    )
                )
            else:
                truncated.append(r)
        await inline_query.answer(
            truncated,
            cache_time=10,
            is_personal=True,
            next_offset=next_offset,
            button=top_button,
        )


def _clip(text: str, limit: int = 4000) -> str:
    """Обрезает текст статьи до лимита Telegram (4096 символов)."""
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + "\n\n<i>…текст обрезан</i>"
