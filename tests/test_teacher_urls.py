"""Teacher report URLs must point at the working host.

The catalog page emits absolute hrefs on ``https://www.vyatsu.ru/reports/...``,
which answers 404.  The same paths on ``https://old.vyatsu.ru/...`` answer 200,
so every URL the parser stores or fetches has to be rewritten to the old host.
"""

from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlmodel import SQLModel

from core.models import TeacherCurriculum
from server.services.parser import teacher_parser
from server.services.parser.teacher_parser import (
    TeacherMappingManager,
    normalize_report_url,
)

WWW_HTML = (
    "https://www.vyatsu.ru/reports/schedule/prepod/974_1_07122026_20122026.html"
)
OLD_HTML = (
    "https://old.vyatsu.ru/reports/schedule/prepod/974_1_07122026_20122026.html"
)
WWW_XLS = (
    "https://www.vyatsu.ru/reports/schedule/prepod/974_1_07122026_20122026.xls"
)
OLD_XLS = (
    "https://old.vyatsu.ru/reports/schedule/prepod/974_1_07122026_20122026.xls"
)

CATALOG_HTML = f"""
<html><body>
  <div class="fak_name" data-fak_id="1">Институт математики и информационных систем</div>
  <div id="fak_id_1">
    <div class="kafPeriod" data-kaf_period_id="7">Кафедра прикладной математики</div>
    <div id="listPeriod_7">
      <a href="{WWW_HTML}">c 07 12 2026 по 20 12 2026</a>
      <a href="{WWW_XLS}">c 07 12 2026 по 20 12 2026</a>
    </div>
  </div>
</body></html>
"""

REPORT_HTML = """<html><head><meta charset="utf-8"></head><body><table>
  <tr><th>День</th><th>Интервал</th><th>Мельцов В.Ю.</th></tr>
  <tr><td>07.12.2026</td><td>10:00-11:30</td><td>Математика Лекция 123-1</td></tr>
</table></body></html>
""".encode("utf-8")


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self.status = status
        self._body = body

    async def read(self) -> bytes:
        return self._body

    async def text(self) -> str:
        return self._body.decode("utf-8")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _install_fake_aiohttp(monkeypatch, body: bytes):
    """Replace the module's aiohttp with a session that records requested URLs."""
    requested: list[str] = []

    class _FakeSession:
        def __init__(self, *args, **kwargs):
            pass

        def get(self, url, **kwargs):
            requested.append(url)
            return _FakeResponse(body)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(
        teacher_parser,
        "aiohttp",
        type(
            "FakeAiohttp",
            (),
            {
                "ClientSession": _FakeSession,
                "TCPConnector": lambda *a, **kw: None,
            },
        ),
    )
    return requested


def _manager_with(rep: dict) -> TeacherMappingManager:
    manager = TeacherMappingManager()
    manager._is_mapped = True
    manager._mapped_at = teacher_parser.time.time()
    manager._teacher_to_depts = {"Мельцов В.Ю.": {"Кафедра прикладной математики"}}
    manager._teacher_to_reports = {"Мельцов В.Ю.": [rep]}
    return manager


def test_normalises_www_host():
    assert normalize_report_url(WWW_HTML) == OLD_HTML


def test_normalises_bare_host():
    assert normalize_report_url("http://vyatsu.ru/reports/x.xls") == (
        "https://old.vyatsu.ru/reports/x.xls"
    )


def test_keeps_old_host():
    assert normalize_report_url(OLD_HTML) == OLD_HTML


def test_keeps_foreign_host():
    url = "https://example.com/reports/x.html"
    assert normalize_report_url(url) == url


def test_none_stays_none():
    assert normalize_report_url(None) is None
    assert normalize_report_url("") == ""


async def test_parsed_report_urls_use_old_host(monkeypatch):
    _install_fake_aiohttp(monkeypatch, CATALOG_HTML.encode("utf-8"))

    nav = await teacher_parser.get_teacher_navigation_data()
    reports = nav[0]["faculties"][0]["departments"][0]["reports"]
    assert len(reports) == 1
    rep = reports[0]
    assert rep["html_url"] == OLD_HTML
    assert rep["xml_url"] == OLD_XLS
    assert rep["url"] == OLD_HTML


async def test_fetch_targets_old_host_for_stored_rows(monkeypatch):
    requested = _install_fake_aiohttp(monkeypatch, REPORT_HTML)
    rep = {
        "period": "c 07 12 2026 по 20 12 2026",
        "start_date": "2026-12-07",
        "end_date": "2026-12-20",
        "html_url": WWW_HTML,
        "xml_url": WWW_XLS,
        "department": "Кафедра прикладной математики",
    }
    manager = _manager_with(rep)

    lessons = await manager.fetch_teacher_lessons(
        "Мельцов В.Ю.", target_date=date(2026, 12, 7)
    )

    assert requested, "no report URL was requested"
    assert all(url.startswith("https://old.vyatsu.ru/") for url in requested), requested
    assert requested[0] == OLD_HTML
    assert lessons, "fetching the stored www URL produced no lessons"
    assert lessons[0]["teacher"] == "Мельцов В.Ю."


async def test_stored_rows_are_normalised_on_load(tmp_path):
    """The bot and API render URLs straight from the loaded curriculum."""
    engine = create_engine(f"sqlite:///{tmp_path / 'curriculum.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(
            TeacherCurriculum(
                teacher="Мельцов В.Ю.",
                department="Кафедра прикладной математики",
                period="c 07 12 2026 по 20 12 2026",
                start_date="2026-12-07",
                end_date="2026-12-20",
                html_url=WWW_HTML,
                xml_url=WWW_XLS,
                last_updated="2026-12-07",
            )
        )
        session.commit()

    manager = TeacherMappingManager()
    assert await manager.load_from_db(engine) is True

    curriculum = manager.get_teacher_curriculum("Мельцов В.Ю.")
    assert len(curriculum) == 1
    rep = curriculum[0]
    assert rep["html_url"] == OLD_HTML
    assert rep["xml_url"] == OLD_XLS
    assert rep["url"] == OLD_HTML
