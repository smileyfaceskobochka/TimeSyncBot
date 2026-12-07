"""Single source of truth for the bot version.

``pyproject.toml`` mirrors this value and ``tests/test_version.py`` keeps the
two in sync, so bump the version here and in ``pyproject.toml`` together.
"""

__version__ = "1.1.0"
