"""In-process stand-ins for Wispr Flow's services, for unit tests that must not reach the network."""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable, Iterator
from concurrent import futures
from dataclasses import dataclass, field
from pathlib import Path

import grpc

from flowscribe.auth import Credentials
from flowscribe.proto import flow_api_pb2 as pb


def make_jwt(**claims) -> str:
    def part(obj) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    claims.setdefault("exp", time.time() + 3600)
    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def fake_app_folder(root: Path, *, token: str | None = None, languages=("en",)) -> Path:
    """A desktop-app data folder holding a WorkOS session and a signed-in user."""
    folder = root / "Wispr Flow"
    folder.mkdir(parents=True, exist_ok=True)
    token = token or make_jwt(sub="user-1", client_id="client_TEST", iss="https://api.workos.com")
    (folder / "session.json").write_text(
        json.dumps(
            {"authProviderId": "workos", "workosSession": {"accessToken": token, "refreshToken": "rt"}}
        )
    )
    (folder / "config.json").write_text(
        json.dumps(
            {
                "prefs": {
                    "sessionId": "00000000-0000-0000-0000-0000000000aa",
                    "user": {
                        "uuid": "00000000-0000-0000-0000-0000000000bb",
                        "firstName": "Ada",
                        "lastName": "L",
                        "email": "ada@example.com",
                        "selectedLanguages": list(languages),
                        "autoCleanup": {"level": "light"},
                    },
                }
            }
        )
    )
    return folder


def fake_credentials(root: Path, **kw) -> Credentials:
    return Credentials("app", app_folder=fake_app_folder(root, **kw), config_folder=root / "cfg")


@dataclass
class FakeTranscriber:
    """A TranscriptionService that 'transcribes' audio by reporting how many bytes it received.

    It records every request and the metadata of every call, so tests can check what the client sent.
    `text_for(audio_bytes, init)` decides the transcript; by default it is "heard N bytes".
    """

    text_for: Callable[[bytes, pb.Init], str] = lambda audio, init: f"heard {len(audio)} bytes"
    fail_with: grpc.StatusCode | None = None
    requests: list[pb.Request] = field(default_factory=list)
    metadata: list[dict] = field(default_factory=list)

    def _answer(self, audio: bytes, init: pb.Init, raw_only: bool) -> Iterator[pb.Response]:
        seconds = len(audio) / 32000
        text = self.text_for(audio, init)
        yield pb.Response(heartbeat=pb.Heartbeat(audio_received_seconds=seconds, commit_ack=True))
        state = pb.State(raw_text=pb.Text(content=text))
        state.progress.transcriber.FromNanoseconds(int(seconds * 1e9))
        yield pb.Response(state=state)
        status = pb.RESULT_STATUS_RAW_TRANSCRIPT if raw_only else pb.RESULT_STATUS_FORMATTED
        out = text if raw_only else text[:1].upper() + text[1:] + "."
        yield pb.Response(
            result=pb.Result(
                output=pb.Transcription(plaintext=out, html=out), status=status, transcript_origin="fake_1.0"
            )
        )

    def stream(self, request_iterator, context) -> Iterator[pb.Response]:
        md = dict(context.invocation_metadata())
        self.metadata.append(md)
        if self.fail_with:
            context.abort(self.fail_with, "fake failure")
        init, audio = pb.Init(), bytearray()
        for req in request_iterator:
            self.requests.append(req)
            if req.HasField("init"):
                init = req.init
            if req.HasField("payload"):
                for item in req.payload.audio_packets.items:
                    audio.extend(item)
            if req.commit == pb.COMMIT_TRUE:
                break
        yield from self._answer(bytes(audio), init, md.get("disable-formatting") == "true")

    def unary(self, request, context) -> pb.Response:
        self.metadata.append(dict(context.invocation_metadata()))
        self.requests.append(request)
        audio = b"".join(request.payload.audio_packets.items) or request.payload.audio_file.data
        responses = list(self._answer(audio, request.init, False))
        return responses[-1]


class FakeGrpcServer:
    """Runs a FakeTranscriber on a free localhost port for the duration of a `with` block."""

    def __init__(self, servicer: FakeTranscriber | None = None) -> None:
        self.servicer = servicer or FakeTranscriber()
        self._server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
        handlers = {
            "TranscribeStream": grpc.stream_stream_rpc_method_handler(
                self.servicer.stream,
                request_deserializer=pb.Request.FromString,
                response_serializer=pb.Response.SerializeToString,
            ),
            "Transcribe": grpc.unary_unary_rpc_method_handler(
                self.servicer.unary,
                request_deserializer=pb.Request.FromString,
                response_serializer=pb.Response.SerializeToString,
            ),
        }
        self._server.add_generic_rpc_handlers(
            (grpc.method_handlers_generic_handler("flow_api.v1.TranscriptionService", handlers),)
        )
        self.port = self._server.add_insecure_port("localhost:0")

    @property
    def address(self) -> str:
        return f"localhost:{self.port}"

    def __enter__(self) -> FakeGrpcServer:
        self._server.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.stop(None)
