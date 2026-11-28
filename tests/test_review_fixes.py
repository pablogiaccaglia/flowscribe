"""Regression tests for the issues found in the 28 Nov 2026 review."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
from pathlib import Path

import httpx
import websockets

import flowscribe.events as events
from flowscribe import audio
from flowscribe.api.endpoints import Endpoints
from flowscribe.auth import Credentials
from flowscribe.auth.store import load_session, new_session, save_session
from flowscribe.dictation import Dictation
from flowscribe.transport.grpc import GrpcTarget
from tests.fakes import FakeGrpcServer, fake_credentials, make_jwt
from tools.extract.gen_api import GUARDED

METHOD_PATH = re.compile(r"`(GET|POST|PUT|PATCH|DELETE) (\S+)`")


def generated_methods():
    for name in dir(Endpoints):
        if name.startswith("_"):
            continue
        fn = getattr(Endpoints, name)
        match = METHOD_PATH.match(inspect.getdoc(fn) or "")
        assert match, f"{name} has no method and path in its docstring"
        yield name, fn, match.group(1), match.group(2)


def test_every_dangerous_call_needs_confirm() -> None:
    names = {name for name, *_ in generated_methods()}
    assert "delete_account" in names and "join_team" in names
    for name, fn, method, path in generated_methods():
        dangerous = method != "GET" and (GUARDED.search(path) or path == "/api/v1/support/users")
        has_confirm = "confirm" in inspect.signature(fn).parameters
        assert has_confirm == bool(dangerous), f"{name} ({method} {path}) guard is {has_confirm}"


def test_generated_paths_are_absolute_and_whole() -> None:
    for name, _fn, _method, path in generated_methods():
        assert (
            path.startswith("/api/")
            or path.startswith("/llm/")
            or path.startswith("/history")
            or path.startswith("/device")
            or path.startswith("/warmup")
            or path.startswith("/marketing")
            or path.startswith("/geo")
        ), f"{name}: {path}"
        assert not re.search(r"[^/]\{", path), f"{name}: placeholder inside a segment in {path}"


def test_live_session_past_its_limit_still_finishes(tmp_path: Path, monkeypatch) -> None:
    from flowscribe.account.settings import DictationSettings
    from flowscribe.dictation import LiveSession

    monkeypatch.setattr(LiveSession, "MAX_SECONDS", 2.0)
    with FakeGrpcServer() as server:
        d = Dictation(
            fake_credentials(tmp_path),
            target=GrpcTarget(server.address, secure=False),
            settings=DictationSettings(user_id="00000000-0000-0000-0000-0000000000bb"),
        )
        session = d.live()
        session.start()
        for _ in range(5):  # 5 s offered, 2 s allowed
            session.send(b"\0" * audio.BYTES_PER_SECOND)
        assert session.full
        piece = session.finish()
        assert session.finish() is piece  # a second finish returns the same result
    assert piece.text == f"Heard {2 * audio.BYTES_PER_SECOND} bytes." and piece.sent_seconds == 2.0


def test_plain_add_keeps_an_existing_replacement(tmp_path: Path) -> None:
    from flowscribe.api.areas import Dictionary

    store = [
        {
            "id": "s1",
            "word": "addr",
            "replacement": "1 Main St",
            "is_snippet": True,
            "is_manual": True,
            "frequency_used": 0,
            "is_deleted": False,
        }
    ]
    writes = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=store)
        writes.append(json.loads(request.content))
        return httpx.Response(200, json=True)

    from flowscribe.transport.rest import RestClient

    with RestClient(
        fake_credentials(tmp_path), base_url="https://api.test", transport=httpx.MockTransport(handler)
    ) as rest:
        entry = Dictionary(rest, Endpoints(rest)).add("addr")
    assert writes == [] and entry.replacement == "1 Main St" and entry.is_snippet


def test_second_process_uses_the_refreshed_session_instead_of_a_spent_token(tmp_path: Path) -> None:
    folder = tmp_path / "cfg"
    old = new_session(make_jwt(client_id="client_R", exp=time.time() - 5), "rt-0", "workos")
    save_session(old, folder)
    first, second = (
        Credentials("flowscribe", config_folder=folder),
        Credentials("flowscribe", config_folder=folder),
    )
    first._session = load_session(folder)
    second._session = load_session(folder)  # both processes hold the same expired copy
    newer = new_session(make_jwt(client_id="client_R", exp=time.time() + 3600), "rt-1", "workos")
    save_session(newer, folder)  # the first process refreshed and saved rt-1
    # The second process must not call WorkOS with the spent rt-0: there is no network here, so a refresh
    # attempt would fail; it picks up the newer session from disk instead.
    token = second.token()
    assert token.value == newer.access_token and second._session.refresh_token == "rt-1"


def test_events_reconnect_after_a_refused_handshake(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    async def scenario() -> list[str]:
        attempts = {"n": 0}

        def process_request(connection, request):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return connection.respond(503, "busy\n")
            return None

        async def handler(ws):
            await ws.recv()
            await ws.send(json.dumps({"type": "notes.changed", "seq": 5, "ts": "t"}))
            await ws.wait_closed()

        async with websockets.serve(
            handler, "localhost", 0, process_request=process_request, subprotocols=["access_token"]
        ) as server:
            port = server.sockets[0].getsockname()[1]
            real = events.connect
            monkeypatch.setattr(events, "connect", lambda p, t: real(p, t, base=f"ws://localhost:{port}"))
            stream = events.account_events(fake_credentials(tmp_path))
            try:
                event = await asyncio.wait_for(stream.__anext__(), timeout=10)
            finally:
                await stream.aclose()  # closes the client socket, so the server can shut down
            return [event["type"], str(attempts["n"])]

    assert asyncio.run(scenario()) == ["notes.changed", "2"]


_real_sleep = asyncio.sleep


async def _fast_sleep(seconds: float) -> None:
    await _real_sleep(0)
