"""flowscribe's own sign-in (device code) and token refresh.

The sign-in mirrors the desktop app's device-code flow:

1. flowscribe makes a random UUID, the device code.
2. The person opens `https://wisprflow.ai/login?device_code=<code>&auto_signin=false&workos_capable=true`
   in a browser and signs in there as usual.
3. flowscribe polls `GET /device/poll?device_code=<code>` on the API host (no auth) until the answer has
   `status: "complete"` with an access token, a refresh token and the provider (`workos` or `supabase`).

This creates a new session of its own, so flowscribe's refreshes never touch the desktop app's tokens.

Refresh depends on the provider. For WorkOS (current) it is
`POST https://api.workos.com/user_management/authenticate` with
`{grant_type: "refresh_token", client_id, refresh_token}` as a public client. The client ID is the access
token's `client_id` claim. WorkOS rotates the refresh token on each refresh, so the new pair is saved at
once. For Supabase (legacy) it is `POST <supabase>/auth/v1/token?grant_type=refresh_token` with the
project's public key in the `apikey` header, read from the installed app (see `app_constants`).
"""

from __future__ import annotations

import time
import uuid
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import httpx

from flowscribe import __version__, hosts
from flowscribe.auth.app_constants import read_app_constants
from flowscribe.auth.store import StoredSession, new_session, save_session
from flowscribe.errors import AuthError, FlowError

USER_AGENT = f"flowscribe/{__version__}"
DEVICE_CODE_TTL = 15 * 60  # the app's device code lives 15 minutes
POLL_INTERVAL = 3.0


@dataclass
class DeviceLogin:
    """One device-code sign-in attempt."""

    device_code: str
    url: str
    started_at: float

    @classmethod
    def start(cls) -> DeviceLogin:
        code = str(uuid.uuid4())
        query = urlencode({"device_code": code, "auto_signin": "false", "workos_capable": "true"})
        return cls(code, f"{hosts.WEB}/login?{query}", time.time())

    def poll_once(self, client: httpx.Client) -> dict | None:
        """The completed sign-in payload, or None while the person has not finished.

        A network error counts as "not yet": the next poll tries again, so one dropped connection does not
        end the sign-in.
        """
        try:
            resp = client.get(
                f"{hosts.API}/device/poll",
                params={"device_code": self.device_code},
                headers={"User-Agent": USER_AGENT},
                timeout=8,
            )
        except httpx.TransportError:
            return None
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise AuthError(f"The sign-in poll failed with HTTP {resp.status_code}", status=resp.status_code)
        data = resp.json() if resp.content else {}
        if data.get("status") == "complete" and data.get("access_token") and data.get("refresh_token"):
            return data
        return None

    def wait(
        self, client: httpx.Client, timeout: float = 300.0, sleep: Callable[[float], None] = time.sleep
    ) -> StoredSession:
        deadline = min(self.started_at + DEVICE_CODE_TTL, time.time() + timeout)
        while time.time() < deadline:
            data = self.poll_once(client)
            if data:
                provider = (data.get("provider") or "").lower() or _provider_from_token(data["access_token"])
                return new_session(
                    data["access_token"],
                    data["refresh_token"],
                    provider,
                    first_name=data.get("first_name") or "",
                    last_name=data.get("last_name") or "",
                )
            sleep(POLL_INTERVAL)
        raise AuthError("The sign-in was not completed in time. Run `flowscribe auth login` again.")


def _provider_from_token(token: str) -> str:
    from flowscribe.auth.tokens import decode_claims

    issuer = str(decode_claims(token).get("iss", "")).lower()
    return "workos" if "workos" in issuer or "auth-api.wisprflow.com" in issuer else "supabase"


def login(
    open_browser: bool = True,
    timeout: float = 300.0,
    announce: Callable[[str], None] = print,
    client: httpx.Client | None = None,
) -> StoredSession:
    """Run the device-code sign-in and save the new session. Returns the saved session."""
    attempt = DeviceLogin.start()
    announce(f"Sign in to Wispr Flow in your browser:\n  {attempt.url}")
    if open_browser:
        webbrowser.open(attempt.url)
    own = client is None
    client = client or httpx.Client()
    try:
        session = attempt.wait(client, timeout)
    finally:
        if own:
            client.close()
    save_session(session)
    return session


def refresh(
    session: StoredSession, client: httpx.Client | None = None, *, folder: Path | None = None
) -> StoredSession:
    """Refresh flowscribe's own session and save the rotated tokens. Never call this on the app's tokens."""
    own = client is None
    client = client or httpx.Client()
    try:
        return _refresh(session, client, folder)
    except httpx.TransportError as exc:
        raise FlowError(f"Token refresh failed: network error ({exc})") from exc
    finally:
        if own:
            client.close()


def _refresh(session: StoredSession, client: httpx.Client, folder: Path | None) -> StoredSession:
    if session.provider == "workos":
        client_id = session.client_id or session.token.client_id
        if not client_id:
            raise AuthError(
                "The session has no WorkOS client ID; sign in again with `flowscribe auth login`."
            )
        resp = client.post(
            f"{hosts.WORKOS_API}/user_management/authenticate",
            json={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": session.refresh_token,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=15,
        )
        body = _json(resp)
        access, refresh_token = body.get("access_token"), body.get("refresh_token")
    else:
        consts = read_app_constants()
        if not (consts["supabase_url"] and consts["supabase_anon_key"]):
            raise AuthError(
                "Refreshing a Supabase session needs the app's Supabase URL and key; install "
                "Wispr Flow or set FLOWSCRIBE_SUPABASE_URL and FLOWSCRIBE_SUPABASE_ANON_KEY."
            )
        resp = client.post(
            f"{consts['supabase_url']}/auth/v1/token",
            params={"grant_type": "refresh_token"},
            json={"refresh_token": session.refresh_token},
            headers={"apikey": consts["supabase_anon_key"], "User-Agent": USER_AGENT},
            timeout=15,
        )
        body = _json(resp)
        access, refresh_token = body.get("access_token"), body.get("refresh_token")
    if not access:
        raise AuthError(
            "The refresh answer held no access token; sign in again with `flowscribe auth login`."
        )
    session.access_token = access
    session.refresh_token = refresh_token or session.refresh_token
    session.client_id = session.client_id or session.token.client_id
    session.refreshed_at = time.time()
    save_session(session, folder)
    return session


def _json(resp: httpx.Response) -> dict:
    if resp.status_code in (400, 401, 403):
        raise AuthError(
            "The sign-in has expired or was revoked; run `flowscribe auth login` again.",
            status=resp.status_code,
        )
    if resp.status_code >= 400:
        raise AuthError(f"Token refresh failed with HTTP {resp.status_code}", status=resp.status_code)
    try:
        return resp.json()
    except ValueError as exc:
        raise AuthError("Token refresh returned a body that is not JSON") from exc
