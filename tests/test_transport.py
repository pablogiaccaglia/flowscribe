"""REST, server-sent events, gRPC and websockets against in-process fakes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import grpc
import httpx
import pytest
import websockets

from flowscribe.errors import AuthError, FlowError, NotFound, QuotaError
from flowscribe.proto import flow_api_pb2 as pb
from flowscribe.transport.grpc import GrpcTarget, TranscriptionChannel
from flowscribe.transport.rest import RestClient, parse_sse
from flowscribe.transport.sockets import connect
from tests.fakes import FakeGrpcServer, FakeTranscriber, fake_credentials


def rest(tmp_path: Path, handler) -> RestClient:
    return RestClient(
        fake_credentials(tmp_path), base_url="https://api.test", transport=httpx.MockTransport(handler)
    )


def test_rest_sends_app_headers_and_plain_token(tmp_path: Path) -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        seen["body"] = request.content
        return httpx.Response(200, json={"ok": True})

    with rest(tmp_path, handler) as client:
        assert client.post("/api/v1/thing", {"a": 1}) == {"ok": True}
    assert not seen["authorization"].startswith("Bearer ") and seen["authorization"].count(".") == 2
    assert seen["cache-control"] == "no-cache, no-store, must-revalidate" and seen["pragma"] == "no-cache"
    assert json.loads(seen["body"]) == {"a": 1}


def test_rest_get_sends_no_body_and_drops_none_params(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.content == b"" and dict(request.url.params) == {"limit": "5"}
        return httpx.Response(200, json=[1, 2])

    with rest(tmp_path, handler) as client:
        assert client.get("/api/v1/list", limit=5, cursor=None) == [1, 2]


@pytest.mark.parametrize(
    ("status", "error"), [(401, AuthError), (404, NotFound), (429, QuotaError), (418, FlowError)]
)
def test_rest_maps_errors(tmp_path: Path, status: int, error: type) -> None:
    with rest(tmp_path, lambda r: httpx.Response(status, json={"detail": "nope"})) as client:
        with pytest.raises(error, match="nope"):
            client.get("/api/v1/x")


def test_rest_retries_get_on_5xx_but_not_post(tmp_path: Path) -> None:
    calls = {"GET": 0, "POST": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls[request.method] += 1
        return httpx.Response(200, json={}) if calls[request.method] > 1 else httpx.Response(503)

    with rest(tmp_path, handler) as client:
        assert client.get("/a") == {}
        with pytest.raises(FlowError):
            client.post("/a", {})
    assert calls == {"GET": 2, "POST": 1}


def test_sse_parsing_and_result(tmp_path: Path) -> None:
    lines = [
        ": keepalive",
        "event: progress",
        'data: {"p": 1}',
        "",
        "event: result",
        'data: {"text":',
        'data:  "done"}',
        "",
    ]
    events = list(parse_sse(iter(lines)))
    assert [e.event for e in events] == ["progress", "result"] and events[1].json() == {"text": "done"}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept"] == "text/event-stream"
        return httpx.Response(200, content=b'event: result\ndata: {"ok": 1}\n\n')

    with rest(tmp_path, handler) as client:
        assert client.stream_result("/api/v1/transform/apply/stream", {}) == {"ok": 1}


def test_sse_error_event_raises(tmp_path: Path) -> None:
    body = b'event: error\ndata: {"detail": "bad input"}\n\n'
    with rest(tmp_path, lambda r: httpx.Response(200, content=body)) as client:
        with pytest.raises(FlowError, match="bad input"):
            client.stream_result("/s", {})


def test_grpc_stream_metadata_and_answers() -> None:
    with FakeGrpcServer() as server, TranscriptionChannel(GrpcTarget(server.address, secure=False)) as chan:
        reqs = [
            pb.Request(init=pb.Init(), commit=pb.COMMIT_FALSE),
            pb.Request(
                payload=pb.Payload(audio_packets=pb.AudioPackets(items=[b"\0" * 1280])), commit=pb.COMMIT_TRUE
            ),
        ]
        answers = list(chan.stream(reqs, "tok", formatting=False))
    md = server.servicer.metadata[0]
    assert md["authorization"] == "Bearer tok" and md["disable-formatting"] == "true"
    assert answers[-1].result.output.plaintext == "heard 1280 bytes"


def test_grpc_errors_map_to_flow_errors() -> None:
    fake = FakeTranscriber(fail_with=grpc.StatusCode.UNAUTHENTICATED)
    with (
        FakeGrpcServer(fake) as server,
        TranscriptionChannel(GrpcTarget(server.address, secure=False)) as chan,
    ):
        with pytest.raises(AuthError, match="UNAUTHENTICATED"):
            list(chan.stream([pb.Request(commit=pb.COMMIT_TRUE)], "tok"))


def test_websocket_offers_token_as_subprotocol() -> None:
    async def scenario() -> tuple[list[str], dict]:
        offered: list[str] = []

        def select(conn, subprotocols):
            offered.extend(subprotocols)
            return "access_token"

        async def handler(ws):
            frame = json.loads(await ws.recv())
            await ws.send(json.dumps({"type": "heartbeat", "echo": frame["type"]}))

        async with websockets.serve(
            handler, "localhost", 0, select_subprotocol=select, subprotocols=["access_token"]
        ) as server:
            port = server.sockets[0].getsockname()[1]
            sock = await connect("/api/v1/sync/ws", "tok.en.x", base=f"ws://localhost:{port}")
            await sock.send("hello")
            reply = await sock.receive()
            await sock.close()
        return offered, reply

    offered, reply = asyncio.run(scenario())
    assert offered == ["access_token", "tok.en.x"] and reply == {"type": "heartbeat", "echo": "hello"}
