"""flowscribe's own session, kept separate from the desktop app's.

The session lives in `<config dir>/session.json` (by default `~/.config/flowscribe/session.json`), readable
only by the user (mode 600). It holds the tokens from `flowscribe auth login` and is rewritten atomically
whenever a refresh rotates them, so a crash never leaves half a file.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from flowscribe.auth.paths import config_dir
from flowscribe.auth.tokens import AccessToken


@dataclass
class StoredSession:
    access_token: str
    refresh_token: str
    provider: str  # "workos" or "supabase"
    client_id: str | None  # WorkOS client ID, from the access token
    obtained_at: float
    refreshed_at: float | None = None
    first_name: str = ""
    last_name: str = ""

    @property
    def token(self) -> AccessToken:
        return AccessToken(self.access_token, self.provider, "flowscribe")

    def __repr__(self) -> str:
        return f"StoredSession(provider={self.provider!r}, token={self.token!r})"


def session_path(folder: Path | None = None) -> Path:
    return (folder or config_dir()) / "session.json"


def load_session(folder: Path | None = None) -> StoredSession | None:
    path = session_path(folder)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None
    try:
        return StoredSession(**{k: data.get(k) for k in StoredSession.__dataclass_fields__})
    except TypeError:
        return None


def save_session(session: StoredSession, folder: Path | None = None) -> Path:
    path = session_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(prefix=".session.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(asdict(session), fh, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def delete_session(folder: Path | None = None) -> bool:
    path = session_path(folder)
    if path.exists():
        path.unlink()
        return True
    return False


def new_session(access_token: str, refresh_token: str, provider: str, **names: str) -> StoredSession:
    token = AccessToken(access_token, provider, "flowscribe")
    return StoredSession(
        access_token,
        refresh_token,
        provider,
        token.client_id,
        time.time(),
        None,
        names.get("first_name", ""),
        names.get("last_name", ""),
    )
