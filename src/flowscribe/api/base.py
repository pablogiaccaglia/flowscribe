"""Shared plumbing for the endpoint methods."""

from __future__ import annotations

from typing import Any

from flowscribe.errors import ConfirmationRequired
from flowscribe.transport.rest import RestClient


class EndpointGroup:
    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def _call(
        self,
        method: str,
        path: str,
        *,
        query: dict | None = None,
        body: dict | None = None,
        fields: dict | None = None,
        auth: bool = True,
    ) -> Any:
        clean_query = {k: v for k, v in (query or {}).items() if v is not None} or None
        payload = {**(body or {}), **(fields or {})}
        has_body = method in ("POST", "PUT", "PATCH", "DELETE")
        return self.rest.request(
            method,
            path,
            params=clean_query,
            json_body=payload if has_body and (body is not None or fields) else None,
            auth=auth,
        )

    @staticmethod
    def _require_confirm(confirm: bool, what: str) -> None:
        if not confirm:
            raise ConfirmationRequired(
                f"{what} spends money, changes the plan, uses a referral, promo or trial code, erases "
                "data or acts on an enterprise. Pass confirm=True to run it."
            )
