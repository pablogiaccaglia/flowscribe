"""Access tokens and what they say about themselves.

Wispr Flow signs users in through WorkOS (current) or Supabase (legacy). Either way the service accepts a
JSON Web Token as the access token. flowscribe reads its claims without verifying the signature, only to
learn when it expires, which account it belongs to and, for WorkOS, the client ID needed to refresh it.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass


def decode_claims(token: str) -> dict:
    """The payload of a JSON Web Token, or an empty dict when the token is not one."""
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return {}


@dataclass(frozen=True)
class AccessToken:
    """An access token with the facts flowscribe needs about it.

    `source` says where it came from: `app` (the desktop app's session, read only) or `flowscribe`
    (flowscribe's own session). `provider` is `workos` or `supabase`.
    """

    value: str
    provider: str
    source: str

    @property
    def claims(self) -> dict:
        return decode_claims(self.value)

    @property
    def expires_at(self) -> float | None:
        exp = self.claims.get("exp")
        return float(exp) if isinstance(exp, (int, float)) else None

    def seconds_left(self, now: float | None = None) -> float | None:
        exp = self.expires_at
        return None if exp is None else exp - (time.time() if now is None else now)

    def is_fresh(self, margin: float = 60.0) -> bool:
        left = self.seconds_left()
        return left is None or left > margin

    @property
    def client_id(self) -> str | None:
        """WorkOS client ID the token was issued to (its `client_id` claim)."""
        return self.claims.get("client_id")

    @property
    def subject(self) -> str | None:
        return self.claims.get("sub")

    def __repr__(self) -> str:  # never show the token itself
        left = self.seconds_left()
        return (
            f"AccessToken(provider={self.provider!r}, source={self.source!r}, "
            f"seconds_left={None if left is None else int(left)})"
        )
