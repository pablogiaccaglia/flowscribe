"""Websocket access to Wispr Flow's live channels.

The desktop app opens three websockets on `wss://api.wisprflow.ai`:

| Path | What it carries |
|---|---|
| `/api/v1/sync/ws` | change events for the account's synced data (notes, meetings, dictionary, ...) |
| `/api/v1/sync/ws/meeting` | live speaker evidence for a meeting being recorded |
| `/api/v1/voice-actions/realtime` | realtime voice actions: audio in, transcript and generated text out |

All three authenticate with the websocket subprotocol pair `access_token, <token>`, and every frame is a
JSON object tagged by its `type`. The frame vocabularies are in `docs/reference/generated/endpoints.json`.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import websockets

from flowscribe import hosts


class JsonSocket:
    """A connected websocket that sends and receives JSON frames."""

    def __init__(self, conn: websockets.ClientConnection) -> None:
        self._conn = conn

    async def send(self, frame_type: str, **fields: Any) -> None:
        await self._conn.send(json.dumps({"type": frame_type, **fields}))

    async def receive(self) -> dict:
        raw = await self._conn.recv()
        return json.loads(raw if isinstance(raw, str) else raw.decode())

    async def frames(self) -> AsyncIterator[dict]:
        async for raw in self._conn:
            yield json.loads(raw if isinstance(raw, str) else raw.decode())

    async def close(self) -> None:
        await self._conn.close()


async def connect(
    path: str, token: str, *, base: str = hosts.API_WS, open_timeout: float = 10.0
) -> JsonSocket:
    """Open a websocket to `path`, authenticating the way the app does."""
    conn = await websockets.connect(
        f"{base.rstrip('/')}{path}",
        subprotocols=["access_token", token],  # type: ignore[list-item]
        open_timeout=open_timeout,
        max_size=None,
    )
    return JsonSocket(conn)
