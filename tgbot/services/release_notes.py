"""DM every user the release notes once per version.

The bot is redeployed often; users should hear about meaningful changes
without an opt-in.  ``bot_settings.release_notes_version`` records the last
version announced, so a restart only sends when the version actually changed.

A blocked bot is not fatal: the user is skipped, their scheduled
notifications are switched off (as the notification scheduler does), and the
rest of the list still receives the message.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Protocol

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from core.release_notes import build_release_message

logger = logging.getLogger(__name__)

SETTING_KEY = "release_notes_version"
SEND_DELAY_SECONDS = 0.05


class _Bot(Protocol):
    async def send_message(self, chat_id: int, text: str, **kwargs): ...


class _UserRepo(Protocol):
    async def get_settings(self) -> dict: ...
    async def get_all_users(self) -> list: ...
    async def update_setting(self, key: str, value: str) -> None: ...
    async def upsert_user(self, user) -> None: ...


async def _disable_notifications(user, user_repo: _UserRepo) -> None:
    """Mirror the notification scheduler: a block turns scheduled DMs off."""
    try:
        settings = user.settings
        settings.notify_daily = False
        settings.notify_before_lesson = False
        user.settings = settings
        await user_repo.upsert_user(user)
    except Exception as e:
        logger.error(f"Could not disable notifications for {user.telegram_id}: {e}")


async def broadcast_release_notes(
    bot: _Bot, user_repo: _UserRepo, version: str, section: str
) -> int:
    """Send the release DM to every user; return how many were delivered."""
    settings = await user_repo.get_settings()
    if (settings or {}).get(SETTING_KEY) == version:
        logger.info(f"Release notes for {version} already announced; skipping.")
        return 0

    message = build_release_message(version, section)
    users = await user_repo.get_all_users()
    delivered = 0

    for index, user in enumerate(users):
        try:
            await bot.send_message(
                chat_id=user.telegram_id, text=message, disable_notification=True
            )
            delivered += 1
        except TelegramForbiddenError as e:
            logger.warning(
                f"🚫 Пользователь {user.telegram_id} заблокировал бота "
                f"(release notes): {e}"
            )
            await _disable_notifications(user, user_repo)
        except TelegramBadRequest as e:
            logger.error(
                f"❌ Telegram rejected release notes for {user.telegram_id}: {e}"
            )
        except Exception as e:
            # One broken recipient must never stop the others.
            logger.error(
                f"❌ Could not send release notes to {user.telegram_id}: {e}"
            )

        if index < len(users) - 1:
            await asyncio.sleep(SEND_DELAY_SECONDS)

    # Only a real delivery marks the version as announced.  An empty DB or a
    # failed user lookup must leave the setting untouched so the next start
    # (when the server is reachable) still tries.
    if delivered > 0:
        await user_repo.update_setting(SETTING_KEY, version)
    else:
        logger.warning(
            f"Release notes {version} delivered to nobody; not marking as announced."
        )
    logger.info(f"Release notes {version} delivered to {delivered}/{len(users)} users.")
    return delivered
