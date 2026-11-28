"""Account change events from the sync websocket (`wss://api.wisprflow.ai/api/v1/sync/ws`).

The server pushes one event whenever the account's synced data changes, such as `notes.changed`,
`meeting.transcript_changed` or `folders.changed` (the full list is in docs/reference/sockets.md). Each event
has a `type`, a sequence number `seq`, a timestamp `ts` and the id of what changed. The event says what
changed, not the new content; fetch that with the matching call (for example `flow.meetings.list()`).

The client follows the desktop app (1.6.1655): after connecting it sends `{"type": "subscribe"}`, or
`{"type": "subscribe", "since": <seq>}` to replay what it missed. It pings every 25 seconds with
`{"type": "ping", "ts": ...}` and treats 60 seconds without a frame as a lost connection. Live on 28 Nov
2026, a subscribe got a `heartbeat`, and creating and then deleting a folder produced two `folders.changed`
events.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import AsyncIterator

from flowscribe.auth import Credentials
from flowscribe.transport.sockets import connect

SYNC_PATH = "/api/v1/sync/ws"
PING_SECONDS = 25.0
SILENCE_SECONDS = 60.0


async def account_events(
    credentials: Credentials | None = None,
    *,
    since: int | None = None,
    include_heartbeats: bool = False,
    reconnect: bool = True,
) -> AsyncIterator[dict]:
    """Yield account change events as they happen, reconnecting and replaying from the last `seq`."""
    credentials = credentials or Credentials()
    last_seq = since
    delay = 1.0
    while True:
        try:
            sock = await connect(SYNC_PATH, credentials.token().value)
        except OSError:
            if not reconnect:
                raise
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)
            continue
        delay = 1.0
        try:
            if last_seq is None:
                await sock.send("subscribe")
            else:
                await sock.send("subscribe", since=last_seq)
            next_ping = asyncio.get_running_loop().time() + PING_SECONDS
            while True:
                timeout = max(0.1, min(SILENCE_SECONDS, next_ping - asyncio.get_running_loop().time()))
                try:
                    frame = await asyncio.wait_for(sock.receive(), timeout=timeout)
                except TimeoutError:
                    if asyncio.get_running_loop().time() >= next_ping:
                        await sock.send("ping", ts=dt.datetime.now(dt.UTC).isoformat())
                        next_ping = asyncio.get_running_loop().time() + PING_SECONDS
                        continue
                    raise
                if isinstance(frame.get("seq"), int):
                    last_seq = frame["seq"]
                if frame.get("type") == "heartbeat" and not include_heartbeats:
                    continue
                yield frame
        except (OSError, TimeoutError, ConnectionError):
            if not reconnect:
                raise
        except Exception as exc:  # websockets raises its own closed-connection errors
            if not reconnect or "ConnectionClosed" not in type(exc).__name__:
                raise
        finally:
            await sock.close()
        await asyncio.sleep(delay)
