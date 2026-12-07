"""/version is public and must never depend on the server being up."""
import asyncio

from core.version import __version__
from tgbot.handlers.user import cmd_version
from tests.fakes import FakeMessage


class FakeScheduleRepo:
    def __init__(self, health=None, error=None):
        self.health = health
        self.error = error
        self.asked = 0

    async def get_health(self):
        self.asked += 1
        if self.error is not None:
            raise self.error
        return self.health


def run_version(repo) -> FakeMessage:
    message = FakeMessage()
    asyncio.run(cmd_version(message, repo))
    return message


def test_version_shows_bot_and_api_versions() -> None:
    message = run_version(FakeScheduleRepo(health={"version": "1.1.0"}))

    text = message.answers[-1]
    assert f"Версия бота: <b>{__version__}</b>" in text
    assert "Версия API: <b>1.1.0</b>" in text


def test_version_survives_an_unavailable_server() -> None:
    message = run_version(FakeScheduleRepo(error=RuntimeError("server is down")))

    text = message.answers[-1]
    assert f"Версия бота: <b>{__version__}</b>" in text
    assert "Версия API: <b>недоступна</b>" in text
