import asyncio
import logging
import signal
from pathlib import Path
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from core.release_notes import parse_short_release_notes
from core.version import __version__
from tgbot.client.gateway import (
    UserRepository,
    ScheduleRepository,
    OccupancyRepository,
    AnalyticsRepository,
    GroupChatRepository,
    ParserSchedulerService,
    TeacherGateway,
)
from tgbot.notification_scheduler import NotificationSchedulerService
from tgbot.handlers.admin_parser_commands import admin_parser_router
from tgbot.config import config
from tgbot.services.logger import setup_logging
from tgbot.services.services import ScheduleService, OccupancyService
from tgbot.handlers.meetings import meeting_router
from tgbot.handlers.group_chat import group_chat_router
from tgbot.handlers.user import user_router
from tgbot.handlers.schedule import schedule_router
from tgbot.handlers.settings import settings_router
from tgbot.handlers.free_rooms import free_rooms_router
from tgbot.handlers.favorites import favorites_router
from tgbot.handlers.admin import admin_router
from tgbot.handlers.teacher import teacher_router
from tgbot.handlers.feedback import feedback_router
from tgbot.handlers.inline_mode import inline_router

# Global references and shutdown state for the signal handler. They are
# assigned inside main() because the objects are created there; the handler
# must not reach into main()'s locals.
dispatcher = None
parser_scheduler = None
# Set by the handler: main() must not start polling after a shutdown signal.
shutdown_requested = False
# Set by main() right before start_polling: stop_polling() is only meaningful
# once a long-polling cycle exists, and raises RuntimeError before that.
polling_started = False

# Strong references to tasks scheduled by the handler. The event loop keeps
# only weak references, so without this a pending shutdown task could be
# garbage collected before it runs.
_shutdown_tasks: set[asyncio.Task] = set()

# Same reasoning for the fire-and-forget release-notes broadcast: hold a strong
# reference until it finishes so it cannot be collected mid-send.
_background_tasks: set[asyncio.Task] = set()


def _schedule_shutdown(coro) -> None:
    task = asyncio.create_task(coro)
    _shutdown_tasks.add(task)
    task.add_done_callback(_shutdown_tasks.discard)


def _schedule_background(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def _load_release_notes_section() -> str:
    """Read the short changelog; a missing file must not break startup."""
    path = Path(__file__).resolve().with_name("CHANGELOG_SHORT.md")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        logging.warning(f"Could not read {path.name}: {e}")
        return ""
    return parse_short_release_notes(text, __version__)


async def _announce_release_notes(bot: Bot, user_repo: UserRepository) -> None:
    """Send the release DM once per version. Never fatal for the bot."""
    from tgbot.services.release_notes import broadcast_release_notes

    try:
        section = _load_release_notes_section()
        if not section:
            logging.warning(
                f"No short release notes for version {__version__}; skipping broadcast."
            )
            return
        await broadcast_release_notes(bot, user_repo, __version__, section)
    except Exception as e:
        logging.error(f"Release-notes broadcast failed: {e}", exc_info=True)


def signal_handler(sig, frame):
    """Handle graceful shutdown on SIGTERM/SIGINT.

    Stop polling instead of exiting the interpreter: ``Dispatcher.stop_polling``
    lets ``start_polling`` return normally, so ``main()``'s ``finally`` block
    closes every repository and the bot session. ``sys.exit`` here would raise
    ``SystemExit`` wherever the loop happens to be and skip that cleanup.
    """
    global shutdown_requested
    shutdown_requested = True
    logging.info("⏹️ Received shutdown signal, gracefully shutting down...")
    if parser_scheduler:
        _schedule_shutdown(parser_scheduler.close())
    # A SIGTERM during startup arrives before any long-polling cycle exists:
    # stop_polling() would raise RuntimeError in a dangling task while main()
    # went on to start polling. shutdown_requested makes main() exit instead.
    if dispatcher and polling_started:
        _schedule_shutdown(dispatcher.stop_polling())


async def main():
    global dispatcher, parser_scheduler, polling_started

    setup_logging()
    logging.info("Starting bot...")

    # Validate required environment variables
    if not config.BOT_TOKEN:
        raise ValueError("❌ BOT_TOKEN environment variable is required")
    if not config.ADMIN_IDS:
        raise ValueError("❌ ADMIN_IDS environment variable is required")

    # HTTP gateway to the TimeSync server (core service)
    user_repo = UserRepository(base_url=config.SERVER_URL, api_key=config.BOT_API_KEY)
    schedule_repo = ScheduleRepository(base_url=config.SERVER_URL, api_key=config.BOT_API_KEY)
    occupancy_repo = OccupancyRepository(base_url=config.SERVER_URL, api_key=config.BOT_API_KEY)
    analytics_repo = AnalyticsRepository(base_url=config.SERVER_URL, api_key=config.BOT_API_KEY)
    group_chat_repo = GroupChatRepository(base_url=config.SERVER_URL, api_key=config.BOT_API_KEY)
    teacher = TeacherGateway(base_url=config.SERVER_URL, api_key=config.BOT_API_KEY)

    bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    dp = Dispatcher()
    dispatcher = dp

    parser_scheduler = NotificationSchedulerService(
        schedule_repo=schedule_repo,
        analytics_repo=analytics_repo,
        group_chat_repo=group_chat_repo,
        user_repo=user_repo,
        bot=bot,
    )

    dp.include_routers(
        group_chat_router,
        user_router,
        schedule_router,
        settings_router,
        free_rooms_router,
        favorites_router,
        admin_router,
        admin_parser_router,
        meeting_router,
        teacher_router,
        feedback_router,
        inline_router
    )

    parser_scheduler.start()

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    logging.info("✓ Signal handlers registered")

    # Setup contextual command menus and bot descriptions
    from tgbot.services.bot_commands import setup_bot_metadata
    await setup_bot_metadata(bot)

    # Announce the release in the background: polling must not wait for it and
    # a failed broadcast must not stop the bot from starting.
    _schedule_background(_announce_release_notes(bot, user_repo))

    try:
        # Set before the check: a signal is processed between bytecodes, so
        # flag-first means a SIGTERM that lands here is seen by the check
        # below, while one that lands after it is handled by stop_polling()
        # once Dispatcher.start_polling owns a running cycle. The reverse
        # order would let a signal slip through both paths and poll forever.
        polling_started = True
        logging.info("Bot is ready and polling started!")
        if shutdown_requested:
            logging.info("⏹️ Shutdown requested before polling started; exiting.")
            return
        await dp.start_polling(
            bot,
            user_repo=user_repo,
            schedule_repo=schedule_repo,
            occupancy_repo=occupancy_repo,
            analytics_repo=analytics_repo,
            group_chat_repo=group_chat_repo,
            service=ScheduleService(),
            parser_scheduler=parser_scheduler,
            occupancy_service=OccupancyService(occupancy_repo),
            teacher=teacher,
        )
    except Exception as e:
        logging.error(f"❌ Bot error: {e}", exc_info=True)
        raise
    finally:
        logging.info("Shutting down bot...")
        await user_repo.close()
        await schedule_repo.close()
        await occupancy_repo.close()
        await analytics_repo.close()
        await group_chat_repo.close()
        await teacher.close()
        if parser_scheduler:
            parser_scheduler.stop()
        await bot.session.close()
        logging.info("Bot stopped successfully.")


if __name__ == "__main__":
    asyncio.run(main())
