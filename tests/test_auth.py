"""Sign-in sources, the device-code login and refresh, against fake folders and a fake HTTP transport."""

from __future__ import annotations

import base64
import json
import stat
import time
from pathlib import Path

import httpx
import pytest

from flowscribe.auth import Credentials, read_app_account, read_app_token
from flowscribe.auth.login import DeviceLogin, refresh
from flowscribe.auth.store import load_session, new_session, save_session
from flowscribe.errors import AuthError


def make_jwt(**claims) -> str:
    def part(obj) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


@pytest.fixture
def app_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "Wispr Flow"
    folder.mkdir()
    token = make_jwt(
        sub="user-1", exp=time.time() + 3600, client_id="client_TEST", iss="https://api.workos.com"
    )
    (folder / "session.json").write_text(
        json.dumps(
            {
                "authProviderId": "workos",
                "workosSession": {"accessToken": token, "refreshToken": "rt-app"},
            }
        )
    )
    (folder / "config.json").write_text(
        json.dumps(
            {
                "prefs": {
                    "sessionId": "00000000-0000-0000-0000-00000000000a",
                    "user": {
                        "uuid": "00000000-0000-0000-0000-00000000000b",
                        "firstName": "Ada",
                        "email": "a@example.com",
                        "selectedLanguages": ["en", "it"],
                        "autoCleanup": {"level": "light"},
                    },
                }
            }
        )
    )
    return folder


def test_app_token_and_account(app_folder: Path) -> None:
    token = read_app_token(app_folder)
    assert token.provider == "workos" and token.source == "app"
    assert token.client_id == "client_TEST" and token.is_fresh()
    assert "eyJ" not in repr(token)  # the token value never appears in its repr
    account = read_app_account(app_folder)
    assert account.user_uuid.endswith("b") and account.languages == ["en", "it"]
    assert account.cleanup_level == "light"


def test_app_supabase_session(tmp_path: Path) -> None:
    token = make_jwt(sub="u", exp=time.time() + 60)
    blob = json.dumps({"access_token": token})
    (tmp_path / "session.json").write_text(json.dumps({"sb-abc-auth-token": blob}))
    assert read_app_token(tmp_path).provider == "supabase"


def test_missing_app_explains(tmp_path: Path) -> None:
    with pytest.raises(AuthError, match="flowscribe auth login"):
        read_app_token(tmp_path)


def test_expired_app_token_is_not_refreshed(app_folder: Path, tmp_path: Path) -> None:
    session = json.loads((app_folder / "session.json").read_text())
    session["workosSession"]["accessToken"] = make_jwt(sub="u", exp=time.time() - 10)
    (app_folder / "session.json").write_text(json.dumps(session))
    creds = Credentials("auto", app_folder=app_folder, config_folder=tmp_path / "cfg")
    with pytest.raises(AuthError, match="Open the app"):
        creds.token()
    # The app's files are left exactly as they were.
    assert json.loads((app_folder / "session.json").read_text()) == session


def test_session_store_is_private(tmp_path: Path) -> None:
    session = new_session(make_jwt(client_id="client_X", exp=time.time() + 60), "rt", "workos")
    path = save_session(session, tmp_path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    loaded = load_session(tmp_path)
    assert loaded is not None and loaded.client_id == "client_X" and loaded.refresh_token == "rt"


def test_device_login_polls_until_complete() -> None:
    access = make_jwt(sub="u", exp=time.time() + 3600, client_id="client_DEV", iss="https://api.workos.com")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/device/poll" and "authorization" not in request.headers
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(200, json={"status": "pending"})
        return httpx.Response(
            200,
            json={
                "status": "complete",
                "access_token": access,
                "refresh_token": "rt1",
                "provider": "workos",
                "first_name": "Ada",
            },
        )

    attempt = DeviceLogin.start()
    assert "device_code=" + attempt.device_code in attempt.url and "workos_capable=true" in attempt.url
    assert "grant_weekly_bonus" not in attempt.url and "skip_default_trial" not in attempt.url
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        session = attempt.wait(client, timeout=5, sleep=lambda _: None)
    assert calls["n"] == 3 and session.client_id == "client_DEV" and session.first_name == "Ada"


def test_workos_refresh_rotates_and_saves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOWSCRIBE_CONFIG_DIR", str(tmp_path))
    old = new_session(make_jwt(client_id="client_R", exp=time.time() - 5), "rt-old", "workos")
    fresh = make_jwt(client_id="client_R", exp=time.time() + 3600)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.workos.com" and request.url.path == "/user_management/authenticate"
        body = json.loads(request.content)
        assert body == {"grant_type": "refresh_token", "client_id": "client_R", "refresh_token": "rt-old"}
        return httpx.Response(200, json={"access_token": fresh, "refresh_token": "rt-new"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        session = refresh(old, client)
    assert session.refresh_token == "rt-new" and session.token.is_fresh()
    assert load_session(tmp_path).refresh_token == "rt-new"


def test_refresh_refused_asks_to_sign_in_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOWSCRIBE_CONFIG_DIR", str(tmp_path))
    old = new_session(make_jwt(client_id="client_R", exp=0), "rt", "workos")
    transport = httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "invalid_grant"}))
    with httpx.Client(transport=transport) as client, pytest.raises(AuthError, match="auth login"):
        refresh(old, client)


def test_credentials_prefer_own_session(app_folder: Path, tmp_path: Path) -> None:
    creds = Credentials("auto", app_folder=app_folder, config_folder=tmp_path)
    assert creds.resolved_source() == "app" and creds.token().source == "app"
    save_session(new_session(make_jwt(exp=time.time() + 3600), "rt", "workos"), tmp_path)
    assert creds.resolved_source() == "flowscribe" and creds.token().source == "flowscribe"
    assert Credentials("app", app_folder=app_folder, config_folder=tmp_path).token().source == "app"
