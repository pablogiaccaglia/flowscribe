"""Where the desktop app and flowscribe keep their files."""

from __future__ import annotations

import os
import platform
from pathlib import Path


def app_support_dir() -> Path:
    """The desktop app's data folder (session, preferences, local history database).

    `FLOWSCRIBE_APP_DATA` overrides it, which tests use to point at a fake folder.
    """
    override = os.environ.get("FLOWSCRIBE_APP_DATA")
    if override:
        return Path(override).expanduser()
    if platform.system() == "Windows":
        return Path(os.environ.get("APPDATA", "")) / "Wispr Flow"
    return Path.home() / "Library/Application Support/Wispr Flow"


def config_dir() -> Path:
    """flowscribe's own folder for its session and settings (`FLOWSCRIBE_CONFIG_DIR` overrides it)."""
    override = os.environ.get("FLOWSCRIBE_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "flowscribe"


def cache_dir() -> Path:
    """Folder for extracted app code and other regenerable files, never inside the repository."""
    override = os.environ.get("FLOWSCRIBE_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    if platform.system() == "Darwin":
        return Path.home() / "Library/Caches/flowscribe"
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / "flowscribe"
