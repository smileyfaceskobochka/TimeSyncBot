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

import os
import sqlite3
from datetime import date
from pathlib import Path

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
# Known-good report for the 07.12.2026 - 20.12.2026 period: 47 KB on the old
# host, 404 on www.  Used when CI has no database to read a live row from.
FIXTURE_REPORT_URL = (
    "https://www.vyatsu.ru/reports/schedule/prepod/974_1_07122026_20122026.html"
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


def _report_url_for_today() -> tuple[str, str]:
    """Return ``(raw_url, where_it_came_from)`` for a report covering today.

    Reads one ``teacher_curriculum`` row whose period covers today.  Falls
    back to :data:`FIXTURE_REPORT_URL` when ``data/piculi.db`` is missing (CI)
    or holds no usable row -- a stale database must not fail the network
    check.  The URL is returned as stored, i.e. on the ``www`` host the
    catalog emits, so that the rewrite is what makes it reachable.
    """
    if not DB_PATH.exists():
        return FIXTURE_REPORT_URL, "fixture (no database)"

    today = date.today().isoformat()
    try:
        with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as connection:
            row = connection.execute(
                "SELECT html_url FROM teacher_curriculum "
                "WHERE start_date <= ? AND end_date >= ? "
                "AND html_url LIKE 'http%' ORDER BY id LIMIT 1",
                (today, today),
            ).fetchone()
    except sqlite3.Error:
        return FIXTURE_REPORT_URL, "fixture (unreadable database)"

    if not row or not row[0]:
        return FIXTURE_REPORT_URL, "fixture (no row covers today)"
    return row[0], str(DB_PATH)


def test_schedule_catalog_is_reachable():
    _assert_catalog(config.SCHEDULE_URL)


def test_occupancy_catalog_is_reachable():
    _assert_catalog(config.OCCUPANCY_URL)


def test_teacher_catalog_is_reachable():
    _assert_catalog(config.TEACHER_URL)


def test_old_host_serves_a_real_report():
    raw_url, origin = _report_url_for_today()
    url = normalize_report_url(raw_url)

    assert url is not None
    assert url.startswith("https://old.vyatsu.ru/"), (
        f"report URL was not rewritten to the old host (from {origin}): {url}"
    )

    response = _get(url)
    assert response.status_code == 200, f"{url} answered {response.status_code} (from {origin})"
    content_type = response.headers.get("content-type", "")
    assert "text/html" in content_type, f"{url} served {content_type!r}"
    assert len(response.content) > 5 * 1024, (
        f"{url} returned only {len(response.content)} bytes (from {origin})"
    )


def test_www_host_does_not_serve_reports():
    """Record the site behaviour the old-host rewrite exists for.

    If ``www`` starts serving reports again the rewrite has become dead
    weight, so this test *skips* (not fails) with instructions instead of
    staying red forever.
    """
    raw_url, origin = _report_url_for_today()
    url = raw_url
    if url.startswith("https://old.vyatsu.ru/"):
        url = "https://www.vyatsu.ru/" + url[len("https://old.vyatsu.ru/") :]

    response = _get(url)
    if response.status_code == 200:
        pytest.skip(
            f"{url} now answers 200 (from {origin}): www serves reports again. "
            "normalize_report_url() in server/services/parser/teacher_parser.py "
            "is obsolete -- verify it by hand and remove the rewrite together "
            "with this test."
        )

    assert response.status_code != 200, f"{url} answered 200"
