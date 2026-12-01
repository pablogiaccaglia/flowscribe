"""The voice-actions client against a local websocket server: no network."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest
import websockets

from flowscribe import voice_actions
from flowscribe.errors import FlowError
from tests.fakes import fake_credentials


def run(tmp_path: Path, script, **kwargs):
    """Serve one session with `script(ws, received)` and run `ask_async` against it."""
    received: list[dict] = []

    async def scenario():
        async def handler(ws):
            await script(ws, received)

        async with websockets.serve(handler, "localhost", 0, subprotocols=["access_token"]) as server:
            port = server.sockets[0].getsockname()[1]
            kwargs.setdefault("timeout", 5)
            return await voice_actions.ask_async(
                fake_credentials(tmp_path), base=f"ws://localhost:{port}", **kwargs
            )

    return asyncio.run(scenario()), received


async def answer(ws, received, *, frames):
    while True:
        frame = json.loads(await ws.recv())
        received.append(frame)
        if frame["type"] == "session.start":
            await ws.send(json.dumps({"type": "session.ready", "model": "m", "provider": "p"}))
        elif frame["type"] in ("text.input", "audio.commit"):
            for f in frames:
                await ws.send(json.dumps(f))
        elif frame["type"] == "session.close":
            return


def test_text_question_offers_no_tools(tmp_path: Path) -> None:
    frames = [{"type": "text.delta", "text": "Fo"}, {"type": "text.final", "text": "Four."}, {"type": "done"}]
    result, received = run(tmp_path, lambda ws, r: answer(ws, r, frames=frames), text="2+2?")
    assert result.text == "Four." and result.model == "m" and result.provider == "p"
    assert received[0]["type"] == "session.start" and received[0]["tools"] == []
    assert received[1] == {"type": "text.input", "text": "2+2?"} and received[-1]["type"] == "session.close"


def test_audio_is_sent_in_100_ms_frames_then_committed(tmp_path: Path) -> None:
    pcm = bytes(voice_actions.CHUNK_BYTES * 2 + 10)
    frames = [
        {"type": "transcript.final", "text": "hi"},
        {"type": "text.delta", "text": "Hello."},
        {"type": "done"},
    ]
    result, received = run(tmp_path, lambda ws, r: answer(ws, r, frames=frames), pcm=pcm)
    appends = [f for f in received if f["type"] == "audio.append"]
    assert len(appends) == 3 and appends[0]["sample_rate"] == 24000 and appends[0]["encoding"] == "pcm16"
    assert b"".join(base64.b64decode(f["audio"]) for f in appends) == pcm
    assert result.text == "Hello." and result.transcript == "hi"


def test_error_frame_raises(tmp_path: Path) -> None:
    frames = [{"type": "error", "code": "bad", "message": "no"}]
    with pytest.raises(FlowError, match="no"):
        run(tmp_path, lambda ws, r: answer(ws, r, frames=frames), text="x")


def test_needs_exactly_one_input(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        voice_actions.ask(fake_credentials(tmp_path))


def test_server_closing_the_session_is_a_flow_error(tmp_path: Path) -> None:
    async def script(ws, received):
        received.append(json.loads(await ws.recv()))
        await ws.close(code=1008, reason="not_enabled")

    with pytest.raises(FlowError, match="1008 not_enabled"):
        run(tmp_path, script, text="x")


def test_silence_is_a_flow_error_not_a_bare_timeout(tmp_path: Path) -> None:
    async def script(ws, received):
        received.append(json.loads(await ws.recv()))
        await asyncio.sleep(1)

    with pytest.raises(FlowError, match="no answer"):
        run(tmp_path, script, text="x", timeout=0.3)


def test_a_tool_call_is_refused(tmp_path: Path) -> None:
    frames = [{"type": "tool.call", "call_id": "c1", "name": "send_email", "arguments": "{}"}]
    with pytest.raises(FlowError, match="none was offered"):
        run(tmp_path, lambda ws, r: answer(ws, r, frames=frames), text="x")


def test_refused_handshake_is_a_flow_error(tmp_path: Path) -> None:
    async def scenario():
        def refuse(connection, request):
            return connection.respond(403, "forbidden\\n")

        async with websockets.serve(lambda ws: None, "localhost", 0, process_request=refuse) as server:
            port = server.sockets[0].getsockname()[1]
            await voice_actions.ask_async(fake_credentials(tmp_path), base=f"ws://localhost:{port}", text="x")

    with pytest.raises(FlowError, match="HTTP 403"):
        asyncio.run(scenario())
