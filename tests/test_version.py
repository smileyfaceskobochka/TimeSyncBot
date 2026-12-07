"""The version has one source and the changelogs must follow it.

``core/version.py`` is authoritative; ``pyproject.toml`` mirrors it for the
packaging metadata.  The short changelog is what /version and the redeploy DM
promise to users, so every shipped version needs a section in both files.
"""
from pathlib import Path
import tomllib

from core.version import __version__

ROOT = Path(__file__).resolve().parent.parent
SHORT_URL = "https://github.com/smileyfaceskobochka/TimeSyncBot/blob/master/CHANGELOG.md"


def test_version_matches_pyproject() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__


def test_version_matches_uv_lock() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    package = next(p for p in lock["package"] if p["name"] == "timesyncbot")
    assert package["version"] == __version__


def test_detail_changelog_has_current_section() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {__version__}" in text


def test_short_changelog_has_current_section() -> None:
    text = (ROOT / "CHANGELOG_SHORT.md").read_text(encoding="utf-8")
    assert f"## {__version__}" in text


def test_short_changelog_links_the_full_history() -> None:
    text = (ROOT / "CHANGELOG_SHORT.md").read_text(encoding="utf-8")
    assert SHORT_URL in text
