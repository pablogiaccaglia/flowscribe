"""The account event stream against a local websocket server."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import websockets

import flowscribe.events as events
from tests.fakes import fake_credentials


def test_subscribe_events_and_resume_after_disconnect(tmp_path: Path, monkeypatch) -> None:
    received: list[dict] = []

    async def scenario() -> None:
        connections = {"n": 0}

        async def handler(ws):
            connections["n"] += 1
            hello = json.loads(await ws.recv())
            received.append(hello)
            if connections["n"] == 1:
                await ws.send(json.dumps({"type": "heartbeat", "seq": 1, "ts": "t"}))
                await ws.send(json.dumps({"type": "notes.changed", "seq": 2, "ts": "t", "note_id": "n1"}))
                await ws.close()  # the client must reconnect and resume from seq 2
            else:
                await ws.send(json.dumps({"type": "folders.changed", "seq": 3, "ts": "t", "folder_id": "f1"}))
                await asyncio.sleep(1)

        async with websockets.serve(handler, "localhost", 0, subprotocols=["access_token"]) as server:
            port = server.sockets[0].getsockname()[1]
            real_connect = events.connect
            monkeypatch.setattr(
                events,
                "connect",
                lambda path, token: real_connect(path, token, base=f"ws://localhost:{port}"),
            )
            got = []
            async for event in events.account_events(fake_credentials(tmp_path)):
                got.append(event["type"])
                if len(got) == 2:
                    break
        assert got == ["notes.changed", "folders.changed"]

    asyncio.run(scenario())
    assert received[0] == {"type": "subscribe"} and received[1] == {"type": "subscribe", "since": 2}
