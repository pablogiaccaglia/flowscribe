"""`Flow`, the one object that gathers every service on a single sign-in.

from flowscribe import Flow

flow = Flow()                                     # flowscribe's own session if present, else the app's
flow.dictation.transcribe_file("meeting.m4a", DictationOptions(languages=["it"]))
flow.text.polish("draft text", instructions=["More formal"])
"""

from __future__ import annotations

from functools import cached_property

from flowscribe.auth import Credentials
from flowscribe.dictation import Dictation
from flowscribe.text import TextTools
from flowscribe.transport.grpc import GrpcTarget
from flowscribe.transport.rest import RestClient


class Flow:
    """Access to one Wispr Flow account.

    `source` picks the sign-in: `auto` (default), `flowscribe` or `app` (see `flowscribe.auth`).
    """

    def __init__(
        self,
        source: str = "auto",
        *,
        credentials: Credentials | None = None,
        rest: RestClient | None = None,
        grpc_target: GrpcTarget | None = None,
    ) -> None:
        self.credentials = credentials or Credentials(source)
        self.rest = rest or RestClient(self.credentials)
        self._grpc_target = grpc_target

    @cached_property
    def dictation(self) -> Dictation:
        return Dictation(self.credentials, self.rest, target=self._grpc_target)

    @cached_property
    def text(self) -> TextTools:
        return TextTools(self.rest)

    def close(self) -> None:
        self.rest.close()

    def __enter__(self) -> Flow:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
