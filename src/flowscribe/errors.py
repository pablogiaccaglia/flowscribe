"""The errors flowscribe raises. Each carries a plain-language message that says what to do next."""

from __future__ import annotations


class FlowError(RuntimeError):
    """Base class. `status` is the HTTP status or gRPC code name when the server gave one."""

    def __init__(self, message: str, *, status: int | str | None = None, detail: object = None) -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail


class AuthError(FlowError):
    """No usable sign-in, or the server refused the token."""


class QuotaError(FlowError):
    """The account hit a usage limit or the server is rate limiting."""


class ProtocolError(FlowError):
    """The server answered in a way flowscribe does not understand (the app may have changed)."""


class ConfirmationRequired(FlowError):
    """A guarded call (money, plan, codes, erasure, enterprise or team, or one that reaches other people) was
    made without `confirm=True`."""


class NotFound(FlowError):
    """The object does not exist, or the account cannot see it."""


class Conflict(FlowError):
    """The server refused a write because the object changed meanwhile (HTTP 409)."""
