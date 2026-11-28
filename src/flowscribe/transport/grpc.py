"""gRPC access to Wispr Flow's transcription service (`flow_api.v1.TranscriptionService`).

The service has two methods, both taking and returning the messages in `flowscribe.proto.flow_api_pb2`:

- `TranscribeStream`, bidirectional streaming. The desktop app uses it for every dictation: it sends an
  `init` request, then audio packets, and marks the last request with `commit = COMMIT_TRUE`. The server
  answers with heartbeats, intermediate states and one final `result`.
- `Transcribe`, unary: one `Request` in, one `Response` out. The app's code defines it but does not call it.

Calls carry two metadata entries: `authorization: Bearer <access token>` (here the `Bearer` prefix is
required, unlike the REST API) and `disable-formatting: true|false`.

The host is `inference.wisprflow.com:443`, unless `https://inference-info.wisprflow.com/dictation_url.txt`
names one of the hosts the app allows (see `flowscribe.hosts`).
"""

from __future__ import annotations

import urllib.request
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import grpc

from flowscribe import hosts
from flowscribe.errors import AuthError, FlowError, QuotaError
from flowscribe.proto import flow_api_pb2 as pb

STREAM_METHOD = "/flow_api.v1.TranscriptionService/TranscribeStream"
UNARY_METHOD = "/flow_api.v1.TranscriptionService/Transcribe"


def resolve_host(timeout: float = 8.0) -> str:
    """The dictation host the app would use now: the lookup answer if allowed, else the default."""
    try:
        with urllib.request.urlopen(hosts.DICTATION_LOOKUP, timeout=timeout) as resp:
            host = resp.read(200).decode().strip().lower()
        if host in hosts.DICTATION_ALLOWED:
            return host
    except (OSError, ValueError):
        pass
    return hosts.DICTATION


@dataclass
class GrpcTarget:
    """Where to connect. Tests use `GrpcTarget("localhost:<port>", secure=False)` with a fake server."""

    address: str
    secure: bool = True

    @classmethod
    def production(cls) -> GrpcTarget:
        return cls(f"{resolve_host()}:443")


def _hint(code: grpc.StatusCode) -> str:
    return {
        grpc.StatusCode.UNAUTHENTICATED: "the sign-in was refused",
        grpc.StatusCode.PERMISSION_DENIED: "this account is not allowed to do this",
        grpc.StatusCode.RESOURCE_EXHAUSTED: "the account hit a usage limit",
        grpc.StatusCode.DEADLINE_EXCEEDED: "the server gave up waiting; send shorter pieces",
        grpc.StatusCode.INVALID_ARGUMENT: "the server rejected the request's contents",
    }.get(code, "")


def map_rpc_error(exc: grpc.RpcError) -> FlowError:
    code = exc.code()
    hint = _hint(code)
    message = f"Wispr transcription error {code.name}: {exc.details()}" + (f" ({hint})" if hint else "")
    if code == grpc.StatusCode.UNAUTHENTICATED:
        return AuthError(message, status=code.name)
    if code == grpc.StatusCode.RESOURCE_EXHAUSTED:
        return QuotaError(message, status=code.name)
    return FlowError(message, status=code.name)


TRANSIENT = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.INTERNAL}


class TranscriptionChannel:
    """One gRPC channel to the transcription service."""

    def __init__(self, target: GrpcTarget | None = None) -> None:
        self.target = target or GrpcTarget.production()
        options = [
            ("grpc.max_send_message_length", -1),
            ("grpc.max_receive_message_length", -1),
            ("grpc.keepalive_time_ms", 4000),
        ]
        if self.target.secure:
            self._channel = grpc.secure_channel(self.target.address, grpc.ssl_channel_credentials(), options)
        else:
            self._channel = grpc.insecure_channel(self.target.address, options)
        self._stream = self._channel.stream_stream(
            STREAM_METHOD,
            request_serializer=pb.Request.SerializeToString,
            response_deserializer=pb.Response.FromString,
        )
        self._unary = self._channel.unary_unary(
            UNARY_METHOD,
            request_serializer=pb.Request.SerializeToString,
            response_deserializer=pb.Response.FromString,
        )

    def close(self) -> None:
        self._channel.close()

    def __enter__(self) -> TranscriptionChannel:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def metadata(token: str, formatting: bool) -> list[tuple[str, str]]:
        return [
            ("authorization", f"Bearer {token}"),
            ("disable-formatting", "false" if formatting else "true"),
        ]

    def stream(
        self, requests: Iterable[pb.Request], token: str, *, formatting: bool = True, timeout: float = 300.0
    ) -> Iterator[pb.Response]:
        """Run `TranscribeStream`, yielding each server message. Raises FlowError subclasses on failure."""
        try:
            yield from self._stream(
                iter(requests), metadata=self.metadata(token, formatting), timeout=timeout
            )
        except grpc.RpcError as exc:
            raise map_rpc_error(exc) from exc

    def unary(
        self, request: pb.Request, token: str, *, formatting: bool = True, timeout: float = 300.0
    ) -> pb.Response:
        """Run the unary `Transcribe`."""
        try:
            return self._unary(request, metadata=self.metadata(token, formatting), timeout=timeout)
        except grpc.RpcError as exc:
            raise map_rpc_error(exc) from exc
