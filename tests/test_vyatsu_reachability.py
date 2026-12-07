"""Reachability checks for the live vyatsu.ru sources.

The schedule, occupancy and teacher catalogs all live on ``old.vyatsu.ru``,
and teacher reports only resolve there (``www`` answers 404 for the same
paths).  When the site moves any of them, the parsers break silently and the
bot keeps answering from a stale database.

These tests hit the real network, so they are gated behind
``VYATSU_NETWORK=1`` and skipped in the normal suite; the scheduled
``reachability`` workflow is what runs them.  They assert on status, content
type and coarse body markers -- never on exact HTML, which changes weekly.
"""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import urljoin

import httpx
import pytest

from core.config import config
from server.services.parser.teacher_parser import normalize_report_url

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not os.getenv("VYATSU_NETWORK"),
        reason="set VYATSU_NETWORK=1 to hit the live site",
    ),
]

TIMEOUT = 20.0
REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "piculi.db"
# Last-resort report for the 07.12.2026 - 20.12.2026 period: 47 KB on the old
# host, 404 on www.  Only used when neither the database nor the live teacher
# catalog yields a report, and it degrades to a skip once it stops being
# served, so a frozen period can never keep the schedule red forever.
FIXTURE_REPORT_URL = (
    "https://www.vyatsu.ru/reports/schedule/prepod/974_1_07122026_20122026.html"
)
_REPORT_LINK_RE = re.compile(
    r"""href\s*=\s*["']([^"']*reports/schedule/prepod/[^"']+\.html)["']""",
    re.IGNORECASE,
)


def _get(url: str) -> httpx.Response:
    """GET ``url`` the way the parsers do: configured headers, 20 s budget."""
    with httpx.Client(headers=config.HTTP_HEADERS, timeout=TIMEOUT) as client:
        return client.get(url)


def _assert_catalog(url: str) -> None:
    response = _get(url)
    assert response.status_code == 200, f"{url} answered {response.status_code}"
    content_type = response.headers.get("content-type", "")
    assert content_type.startswith("text/html"), f"{url} served {content_type!r}"
    body = response.text.lower()
    assert "<table" in body, f"{url} no longer looks like a catalog page"


def _serves_a_report(response: httpx.Response) -> bool:
    """True when ``response`` really is a teacher report.

    A plain 200 is not enough: during maintenance the site answers ``502`` with
    a 1.4 KB ``text/html`` "Сайт на обслуживании" page, and an error page or a
    redirect landing there must never be mistaken for a working report.
    """
    return (
        response.status_code == 200
        and "text/html" in response.headers.get("content-type", "").lower()
        and len(response.content) > 5 * 1024
    )


def _absolute_report_url(href: str) -> str:
    """Resolve an absolute or relative report href against the vyatsu hosts."""
    if href.startswith(("http://", "https://")):
        return href
    if href.startswith("/"):
        return urljoin(config.TEACHER_URL, href)
    return urljoin(config.VYATSU_BASE_URL, href)


def _report_url_from_catalog() -> Optional[str]:
    """First teacher-report link on the live catalog page, on the old host."""
    try:
        response = _get(config.TEACHER_URL)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    match = _REPORT_LINK_RE.search(response.text)
    if not match:
        return None
    return normalize_report_url(_absolute_report_url(match.group(1)))


def _report_url_from_db() -> Tuple[Optional[str], str]:
    """One stored report URL for a curriculum row whose period covers today."""
    if not DB_PATH.exists():
        return None, "no database"

    today = date.today().isoformat()
    try:
        with contextlib.closing(
            sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        ) as connection:
            row = connection.execute(
                "SELECT html_url FROM teacher_curriculum "
                "WHERE start_date <= ? AND end_date >= ? "
                "AND html_url LIKE 'http%' ORDER BY id LIMIT 1",
                (today, today),
            ).fetchone()
    except sqlite3.Error as error:
        return None, f"unreadable database ({error})"

    if not row or not row[0]:
        return None, "no row covers today"
    return row[0], str(DB_PATH)


def _report_url_for_today() -> Tuple[Optional[str], str]:
    """Return ``(report_url, origin)`` for a report covering today.

    Tries, in order: a ``teacher_curriculum`` row from ``data/piculi.db`` (CI
    has no ``data/`` directory), the first ``reports/schedule/prepod/*.html``
    link on the live teacher catalog, then :data:`FIXTURE_REPORT_URL` as a
    last resort.  The URL comes back normalised to ``old.vyatsu.ru``.
    """
    stored_url, db_note = _report_url_from_db()
    if stored_url:
        return normalize_report_url(stored_url), f"database ({db_note})"

    catalog_url = _report_url_from_catalog()
    if catalog_url:
        return catalog_url, "teacher catalog"

    return normalize_report_url(FIXTURE_REPORT_URL), f"fixture ({db_note}, no catalog link)"


def test_schedule_catalog_is_reachable():
    _assert_catalog(config.SCHEDULE_URL)


def test_occupancy_catalog_is_reachable():
    _assert_catalog(config.OCCUPANCY_URL)


def test_teacher_catalog_is_reachable():
    _assert_catalog(config.TEACHER_URL)


def test_old_host_serves_a_real_report():
    url, origin = _report_url_for_today()
    if url is None:
        pytest.skip("no report URL: no database row and no link on the teacher catalog")

    assert url.startswith("https://old.vyatsu.ru/"), (
        f"report URL was not rewritten to the old host (from {origin}): {url}"
    )

    response = _get(url)
    if origin.startswith("fixture") and not _serves_a_report(response):
        pytest.skip(
            f"no current report page: {origin}, and the frozen fixture {url} "
            f"answers {response.status_code} ({len(response.content)} bytes). "
            "FIXTURE_REPORT_URL is stale -- refresh it, or delete it if the "
            "site legitimately has no current period. The catalog tests above "
            "carry the outage signal."
        )

    assert response.status_code == 200, f"{url} answered {response.status_code} (from {origin})"
    content_type = response.headers.get("content-type", "")
    assert "text/html" in content_type, f"{url} served {content_type!r}"
    assert len(response.content) > 5 * 1024, (
        f"{url} returned only {len(response.content)} bytes (from {origin})"
    )


def test_www_host_does_not_serve_reports():
    """Record the site behaviour the old-host rewrite exists for.

    If ``www`` starts serving real reports again the rewrite has become dead
    weight, so this test *skips* (not fails) with instructions instead of
    staying red forever.  Only a genuine report counts -- a 200 maintenance or
    error page must not be read as "www works now", which is why the status,
    content type and body size all have to agree.
    """
    url, origin = _report_url_for_today()
    if url is None:
        pytest.skip("no report URL: no database row and no link on the teacher catalog")

    if url.startswith("https://old.vyatsu.ru/"):
        url = "https://www.vyatsu.ru/" + url[len("https://old.vyatsu.ru/") :]

    response = _get(url)
    if _serves_a_report(response):
        pytest.skip(
            f"{url} now serves a real report (200, {len(response.content)} bytes, "
            f"from {origin}): www serves reports again. normalize_report_url() "
            "in server/services/parser/teacher_parser.py is obsolete -- verify it "
            "by hand and remove the rewrite together with this test."
        )
