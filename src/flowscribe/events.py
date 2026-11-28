"""Account change events from the sync websocket (`wss://api.wisprflow.ai/api/v1/sync/ws`).

The server pushes one event whenever the account's synced data changes, such as `notes.changed`,
`meeting.transcript_changed` or `folders.changed` (the full list is in docs/reference/sockets.md). Each event
has a `type`, a sequence number `seq`, a timestamp `ts` and the id of what changed. The event says what
changed, not the new content; fetch that with the matching call (for example `flow.meetings.list()`).

The client follows the desktop app (1.6.1655): after connecting it sends `{"type": "subscribe"}`, or
`{"type": "subscribe", "since": <seq>}` to replay what it missed. It pings every 25 seconds with
`{"type": "ping", "ts": ...}` and reconnects when the server has sent nothing for 60 seconds. Live on 28 Nov
2026, a subscribe got a `heartbeat`, and creating and then deleting a folder produced two `folders.changed`
events.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import AsyncIterator

from websockets.exceptions import InvalidStatus, WebSocketException

from flowscribe.auth import Credentials
from flowscribe.errors import AuthError
from flowscribe.transport.sockets import connect

SYNC_PATH = "/api/v1/sync/ws"
PING_SECONDS = 25.0
SILENCE_SECONDS = 60.0
MAX_BACKOFF = 60.0
# Everything that means "this connection failed or ended": network errors, refused or broken handshakes
# (websockets' InvalidStatus and InvalidMessage are not OSError) and closed connections.
CONNECTION_ERRORS = (OSError, TimeoutError, WebSocketException)


async def account_events(
    credentials: Credentials | None = None,
    *,
    since: int | None = None,
    include_heartbeats: bool = False,
    reconnect: bool = True,
) -> AsyncIterator[dict]:
    """Yield account change events as they happen, reconnecting and replaying from the last `seq`.

    The retry delay doubles after each failed or empty connection, up to a minute, and resets once an event
    has arrived. A refused sign-in is raised as `AuthError` rather than retried forever.
    """
    credentials = credentials or Credentials()
    last_seq = since
    delay = 1.0
    loop = asyncio.get_running_loop()
    while True:
        received_event = False
        sock = None
        try:
            sock = await connect(SYNC_PATH, credentials.token().value)
            await (sock.send("subscribe") if last_seq is None else sock.send("subscribe", since=last_seq))
            last_frame = next_ping = loop.time()
            next_ping += PING_SECONDS
            while True:
                now = loop.time()
                if now - last_frame >= SILENCE_SECONDS:
                    break  # the server went quiet: reconnect
                if now >= next_ping:
                    await sock.send("ping", ts=dt.datetime.now(dt.UTC).isoformat())
                    next_ping = now + PING_SECONDS
                wait = max(0.1, min(next_ping, last_frame + SILENCE_SECONDS) - now)
                try:
                    frame = await asyncio.wait_for(sock.receive(), timeout=wait)
                except TimeoutError:
                    continue
                last_frame = loop.time()
                if isinstance(frame.get("seq"), int):
                    last_seq = frame["seq"]
                if frame.get("type") == "heartbeat" and not include_heartbeats:
                    continue
                received_event = True
                delay = 1.0
                yield frame
        except InvalidStatus as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (401, 403):
                raise AuthError(
                    f"the sync socket refused the sign-in (HTTP {status})", status=status
                ) from exc
            if not reconnect:
                raise
        except CONNECTION_ERRORS:
            if not reconnect:
                raise
        finally:
            if sock is not None:
                try:
                    await sock.close()
                except CONNECTION_ERRORS:
                    pass
        if not reconnect:
            return
        await asyncio.sleep(delay)
        if not received_event:
            delay = min(delay * 2, MAX_BACKOFF)
