"""Release notes helpers shared by the startup broadcast and ``/version``.

The short changelog is plain Markdown: one ``## <version>`` block per release,
then a trailing link to the full history.  Telegram gets HTML, so the block is
parsed once and rendered to a ready-to-send message.
"""
from __future__ import annotations

import html
import re

# Public link to the full changelog.  The short changelog carries the same URL
# as a literal Markdown link; both must point at GitHub, never at a local file.
CHANGELOG_URL = (
    "https://github.com/smileyfaceskobochka/TimeSyncBot/blob/master/CHANGELOG.md"
)


def parse_short_release_notes(text: str, version: str) -> str:
    """Return the bullets of one release section, or ``""`` when absent.

    A section starts at ``## <version>`` and ends at the next ``## `` heading.
    Blank lines and Markdown link lines (the trailing "full history" link) are
    dropped, so the result is only the user-facing bullet list.
    """
    block = re.search(
        rf"^##\s+{re.escape(version)}(?:\s|$).*?(?=^##\s+|\Z)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if block is None:
        return ""

    bullets = []
    for line in block.group(0).splitlines()[1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("[Полная история"):
            continue
        bullets.append(stripped)
    return "\n".join(bullets).strip()


def build_release_message(
    version: str, section: str, url: str = CHANGELOG_URL
) -> str:
    """Render the release DM as Telegram HTML."""
    return (
        f"🚀 <b>Обновление {html.escape(version)}</b>\n\n"
        f"Что нового:\n{html.escape(section)}\n\n"
        f'<a href="{html.escape(url)}">Полная история изменений</a>'
    )
