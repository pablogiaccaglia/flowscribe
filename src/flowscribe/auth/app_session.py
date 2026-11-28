"""Read the desktop app's sign-in and account settings, without ever changing them.

The desktop app keeps its session in `session.json` and the account's preferences in `config.json`, both in
its data folder (see `flowscribe.auth.paths.app_support_dir`). flowscribe only reads these files. It never
refreshes the app's token: WorkOS rotates refresh tokens, so refreshing from outside the app would leave the
app holding a dead refresh token and sign it out. When the app's token has expired, the fix is to open the
app, which renews it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from flowscribe.auth.paths import app_support_dir
from flowscribe.auth.tokens import AccessToken
from flowscribe.errors import AuthError


@dataclass(frozen=True)
class AppAccount:
    """What the desktop app knows about the signed-in account.

    `user_uuid` and `session_id` are UUIDs the dictation stream requires in its metadata.
    `cleanup_level` is the app's "auto cleanup" setting (none, light, medium, high).
    """

    user_uuid: str
    session_id: str | None
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    languages: list[str] = field(default_factory=list)
    cleanup_level: str = ""
    app_version: str = ""


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError as exc:
        raise AuthError(
            f"{path.name} not found in {path.parent}. Install Wispr Flow and sign in, "
            "or sign in with `flowscribe auth login`."
        ) from exc
    except (OSError, ValueError) as exc:
        raise AuthError(f"Cannot read {path}: {exc}") from exc


def read_app_token(folder: Path | None = None) -> AccessToken:
    """The desktop app's current access token. Raises AuthError when there is none."""
    session = _read_json((folder or app_support_dir()) / "session.json")
    workos = session.get("workosSession") or {}
    if session.get("authProviderId") == "workos" and workos.get("accessToken"):
        return AccessToken(workos["accessToken"], "workos", "app")
    key = next((k for k in session if k.startswith("sb-") and k.endswith("-auth-token")), None)
    if key:
        try:
            blob = session[key]
            data = json.loads(blob) if isinstance(blob, str) else blob
            return AccessToken(data["access_token"], "supabase", "app")
        except (KeyError, TypeError, ValueError) as exc:
            raise AuthError(f"The app's Supabase session is unreadable: {exc}") from exc
    if workos.get("accessToken"):
        return AccessToken(workos["accessToken"], "workos", "app")
    raise AuthError(
        "The desktop app is not signed in. Open Wispr Flow and sign in, or use `flowscribe auth login`."
    )


def read_app_account(folder: Path | None = None) -> AppAccount:
    """Account details from the app's preferences. Raises AuthError when the app has none."""
    prefs = _read_json((folder or app_support_dir()) / "config.json").get("prefs") or {}
    user = prefs.get("user") or {}
    if not user.get("uuid"):
        raise AuthError("The desktop app's preferences hold no signed-in user.")
    cleanup = user.get("autoCleanup")
    return AppAccount(
        user_uuid=user["uuid"],
        session_id=prefs.get("sessionId"),
        first_name=user.get("firstName") or "",
        last_name=user.get("lastName") or "",
        email=user.get("email") or "",
        languages=list(user.get("selectedLanguages") or []),
        cleanup_level=str((cleanup or {}).get("level", "")) if isinstance(cleanup, dict) else "",
        app_version=str(prefs.get("version") or ""),
    )
