"""`Flow`, the one object that gathers every service on a single sign-in.

from flowscribe import Flow

flow = Flow()                                     # flowscribe's own session if present, else the app's
flow.dictation.transcribe_file("meeting.m4a", DictationOptions(languages=["it"]))
flow.text.polish("draft text", instructions=["More formal"])
"""

from __future__ import annotations

from functools import cached_property

from flowscribe.api.areas import Account, Dictionary, Folders, Meetings, Notes, Todos
from flowscribe.api.endpoints import Endpoints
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

    @cached_property
    def api(self) -> Endpoints:
        """Every REST endpoint as a method (generated; see `flowscribe.api.endpoints`)."""
        return Endpoints(self.rest)

    @cached_property
    def account(self) -> Account:
        return Account(self.rest, self.api)

    @cached_property
    def dictionary(self) -> Dictionary:
        return Dictionary(self.rest, self.api)

    @cached_property
    def meetings(self) -> Meetings:
        return Meetings(self.rest, self.api)

    @cached_property
    def notes(self) -> Notes:
        return Notes(self.rest)

    @cached_property
    def todos(self) -> Todos:
        return Todos(self.rest)

    @cached_property
    def folders(self) -> Folders:
        return Folders(self.rest)

    @cached_property
    def memory(self):
        """Wispr Memory (see `flowscribe.api.extra.Memory`)."""
        from flowscribe.api.extra import Memory

        return Memory(self.rest)

    def imports(self, provider: str):
        """Meeting imports from `zoom` or `fireflies` (see `flowscribe.api.extra.MeetingImports`)."""
        from flowscribe.api.extra import MeetingImports

        return MeetingImports(self.rest, provider)

    def voice_action(self, *, text: str | None = None, audio_path=None, **options):
        """Ask the realtime voice-actions assistant by text or audio file (`flowscribe.voice_actions`)."""
        from flowscribe.voice_actions import ask

        return ask(self.credentials, text=text, audio_path=audio_path, **options)

    def events(self, *, since: int | None = None, include_heartbeats: bool = False):
        """Account change events as an async iterator (see `flowscribe.events`)."""
        from flowscribe.events import account_events

        return account_events(self.credentials, since=since, include_heartbeats=include_heartbeats)

    def close(self) -> None:
        self.rest.close()

    def __enter__(self) -> Flow:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
