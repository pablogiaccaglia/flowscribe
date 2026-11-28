"""Which access token a call uses, and how it stays valid.

`Credentials` picks one of two sources:

- `flowscribe`: flowscribe's own session from `flowscribe auth login`, refreshed automatically when it is
  about to expire.
- `app`: the desktop app's session, read only. When it expires, open the app to renew it.

With `source="auto"` (the default) flowscribe uses its own session when one exists and the app's otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from flowscribe.auth.app_session import AppAccount, read_app_account, read_app_token
from flowscribe.auth.store import StoredSession, load_session
from flowscribe.auth.tokens import AccessToken
from flowscribe.errors import AuthError

__all__ = ["AccessToken", "AppAccount", "Credentials", "read_app_account", "read_app_token"]

SOURCES = ("auto", "flowscribe", "app")


@dataclass
class Credentials:
    source: str = "auto"
    app_folder: Path | None = None
    config_folder: Path | None = None
    _session: StoredSession | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}")

    def resolved_source(self) -> str:
        if self.source != "auto":
            return self.source
        return "flowscribe" if load_session(self.config_folder) else "app"

    def token(self, margin: float = 120.0) -> AccessToken:
        """A token valid for at least `margin` seconds, refreshing flowscribe's own session if needed."""
        if self.resolved_source() == "flowscribe":
            session = self._session or load_session(self.config_folder)
            if session is None:
                raise AuthError("No flowscribe session; run `flowscribe auth login`.")
            if not session.token.is_fresh(margin):
                from flowscribe.auth.login import refresh

                session = refresh(session)
            self._session = session
            return session.token
        token = read_app_token(self.app_folder)
        if not token.is_fresh(margin):
            raise AuthError(
                "The Wispr Flow app's sign-in has expired. Open the app (it renews the token "
                "within a minute), or sign flowscribe in with `flowscribe auth login`."
            )
        return token

    def force_refresh(self) -> AccessToken:
        """After the server refused a token: refresh flowscribe's session, or explain what to do."""
        if self.resolved_source() == "flowscribe":
            from flowscribe.auth.login import refresh

            session = self._session or load_session(self.config_folder)
            if session is None:
                raise AuthError("No flowscribe session; run `flowscribe auth login`.")
            self._session = refresh(session)
            return self._session.token
        raise AuthError("The server refused the Wispr Flow app's token. Open the app so it signs in again.")

    def account(self) -> AppAccount | None:
        """The desktop app's account details, when the app is installed and signed in."""
        try:
            return read_app_account(self.app_folder)
        except AuthError:
            return None
