"""Realtime voice actions (`wss://api.wisprflow.ai/api/v1/voice-actions/realtime`).

This socket serves the app's realtime instruct mode, an assistant that answers a spoken or typed request.
The client opens a session with instructions, a list of tools and the context of the text field being edited,
then sends the request as text or as 24 kHz mono 16-bit PCM audio. The server answers with text, and with
tool calls when tools were offered; the client runs a tool and returns its output. flowscribe offers no
tools, so the server can never ask it to act, and every answer is text.

    from flowscribe import Flow
    Flow().voice_action(text="What is two plus two?").text            # "Four."

Live on 1 Dec 2026 the session reported OpenAI's `gpt-realtime-2`, and both a typed and a spoken question
came back as one `text.final` frame followed by `done`. The app opens this socket only when the
`instruct-mode-experiment` flag is on; the server accepted sessions for an account where it was off.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
from pathlib import Path

from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from flowscribe import audio
from flowscribe.auth import Credentials
from flowscribe.errors import AuthError, FlowError, ProtocolError
from flowscribe.transport.sockets import JsonSocket, connect

PATH = "/api/v1/voice-actions/realtime"
SAMPLE_RATE = 24000
CHUNK_BYTES = SAMPLE_RATE * 2 // 10  # 100 ms of audio per `audio.append` frame
DEFAULT_INSTRUCTIONS = "Answer the request in a short, plain reply."
# Everything that means the connection failed (as in `flowscribe.events`).
CONNECTION_ERRORS = (OSError, TimeoutError, WebSocketException)


@dataclass
class VoiceAnswer:
    """What a voice action returned.

    `text` is the answer, `transcript` the server's transcript of spoken audio if it sent one, `model` and
    `provider` what the session reported, and `frames` the type of every frame received.
    """

    text: str
    transcript: str | None
    model: str | None
    provider: str | None
    frames: list[str] = field(default_factory=list)


def _context(context: dict | None) -> dict:
    base = {"app_name": None, "app_url": None, "before_text": "", "selected_text": "", "after_text": ""}
    return {**base, **(context or {})}


async def ask_async(
    credentials: Credentials,
    *,
    text: str | None = None,
    pcm: bytes | None = None,
    instructions: str = DEFAULT_INSTRUCTIONS,
    context: dict | None = None,
    timeout: float = 60.0,
    base: str | None = None,
) -> VoiceAnswer:
    """Run one voice action: `text`, or `pcm` (24 kHz mono 16-bit audio). `context` describes the text field
    (`app_name`, `app_url`, `before_text`, `selected_text`, `after_text`).

    Every failure is a `FlowError`: a refused connection (an `AuthError` for HTTP 401), a session the server
    closes, no frame within `timeout` seconds, or an `error` frame.
    """
    if (text is None) == (pcm is None):
        raise ValueError("give either text or pcm")
    try:
        sock = await connect(PATH, credentials.token().value, **({"base": base} if base else {}))
    except InvalidStatus as exc:
        code = exc.response.status_code
        error = AuthError if code == 401 else FlowError
        raise error(f"voice action: the server refused the connection (HTTP {code})", status=code) from None
    except CONNECTION_ERRORS as exc:
        raise FlowError(f"voice action: could not connect ({type(exc).__name__})") from exc
    try:
        return await _exchange(sock, text, pcm, instructions, context, timeout)
    except ConnectionClosed as exc:
        code, reason = (exc.rcvd.code, exc.rcvd.reason) if exc.rcvd else (None, "")
        raise FlowError(
            f"voice action: the server closed the session ({code} {reason})".rstrip(), status=code
        ) from None
    except TimeoutError:
        raise FlowError(f"voice action: no answer within {timeout:.0f} s") from None
    except CONNECTION_ERRORS as exc:
        raise FlowError(f"voice action: the connection failed ({type(exc).__name__})") from exc
    finally:
        await sock.close()


async def _exchange(
    sock: JsonSocket,
    text: str | None,
    pcm: bytes | None,
    instructions: str,
    context: dict | None,
    timeout: float,
) -> VoiceAnswer:
    await sock.send("session.start", instructions=instructions, tools=[], context=_context(context))
    ready = await asyncio.wait_for(sock.receive(), timeout)
    if ready.get("type") == "error":
        raise FlowError(f"voice action refused: {ready.get('message') or ready.get('code')}", detail=ready)
    if ready.get("type") != "session.ready":
        raise ProtocolError(f"voice action: expected session.ready, got {ready.get('type')!r}")
    if text is not None:
        await sock.send("text.input", text=text)
    else:
        assert pcm is not None
        for i in range(0, len(pcm), CHUNK_BYTES):
            chunk = base64.b64encode(pcm[i : i + CHUNK_BYTES]).decode()
            await sock.send(
                "audio.append", audio=chunk, encoding="pcm16", sample_rate=SAMPLE_RATE, channels=1
            )
        await sock.send("audio.commit")
    frames: list[str] = []
    deltas: list[str] = []
    final: str | None = None
    transcript: str | None = None
    while True:
        frame = await asyncio.wait_for(sock.receive(), timeout)
        kind = frame.get("type") or ""
        frames.append(kind)
        if kind == "text.delta":
            deltas.append(frame.get("text") or frame.get("delta") or "")
        elif kind == "text.final":
            final = frame.get("text")
        elif kind == "transcript.final":
            transcript = frame.get("text")
        elif kind == "tool.call":  # flowscribe offers no tools, so it never runs one
            raise ProtocolError("voice action: the server asked to run a tool although none was offered")
        elif kind == "error":
            raise FlowError(f"voice action failed: {frame.get('message') or frame.get('code')}", detail=frame)
        elif kind == "done":
            break
    try:
        await sock.send("session.close")
    except CONNECTION_ERRORS:  # the server may already have closed after `done`
        pass
    return VoiceAnswer(
        final if final is not None else "".join(deltas),
        transcript,
        ready.get("model"),
        ready.get("provider"),
        frames,
    )


def ask(
    credentials: Credentials,
    *,
    text: str | None = None,
    audio_path: str | Path | None = None,
    instructions: str = DEFAULT_INSTRUCTIONS,
    context: dict | None = None,
    timeout: float = 60.0,
) -> VoiceAnswer:
    """Blocking form of `ask_async`; `audio_path` is any file ffmpeg reads, decoded to 24 kHz."""
    if (text is None) == (audio_path is None):
        raise ValueError("give either text or audio_path")
    pcm = audio.decode_pcm(audio_path, sample_rate=SAMPLE_RATE) if audio_path is not None else None
    return asyncio.run(
        ask_async(
            credentials, text=text, pcm=pcm, instructions=instructions, context=context, timeout=timeout
        )
    )
