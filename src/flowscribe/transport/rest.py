"""HTTP client for Wispr Flow's REST API, with the conventions the desktop app follows.

Every authenticated call sends:

| Header | Value |
|---|---|
| `Authorization` | the access token itself, with no `Bearer` prefix (a `Bearer` token gets HTTP 401) |
| `Content-Type` | `application/json` |
| `Cache-Control`, `Pragma`, `Expires` | `no-cache, no-store, must-revalidate`, `no-cache`, `0` |

The app sends a body only with POST, PUT, PATCH and DELETE. Streaming endpoints (`*/stream`) answer with
server-sent events and end with one `event: result` or `event: error` frame.

Errors map to flowscribe's exception types. A 401 triggers one refresh of flowscribe's own session and one
retry; with the app's token it raises `AuthError` with what to do. GET requests are retried twice on 5xx
answers and connection errors; writes are never retried, so nothing is sent twice.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from flowscribe import __version__, hosts
from flowscribe.auth import Credentials
from flowscribe.errors import AuthError, Conflict, FlowError, NotFound, ProtocolError, QuotaError

NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
USER_AGENT = f"flowscribe/{__version__}"
BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class SseEvent:
    event: str | None
    data: str

    def json(self) -> Any:
        return json.loads(self.data)


def _detail(resp: httpx.Response) -> object:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:300]
    return body.get("detail", body) if isinstance(body, dict) else body


def raise_for(resp: httpx.Response, what: str) -> None:
    code = resp.status_code
    if code < 400:
        return
    detail = _detail(resp)
    text = detail if isinstance(detail, str) else json.dumps(detail)[:300]
    if code == 401:
        raise AuthError(f"{what}: the server refused the sign-in ({text})", status=code, detail=detail)
    if code == 403:
        raise AuthError(
            f"{what}: this account is not allowed to do this ({text})", status=code, detail=detail
        )
    if code == 404:
        raise NotFound(f"{what}: not found ({text})", status=code, detail=detail)
    if code == 409:
        raise Conflict(f"{what}: changed on the server meanwhile ({text})", status=code, detail=detail)
    if code == 429:
        retry = resp.headers.get("retry-after")
        hint = f"; retry after {retry} s" if retry else ""
        raise QuotaError(f"{what}: rate limited or over quota{hint} ({text})", status=code, detail=detail)
    raise FlowError(f"{what}: HTTP {code} ({text})", status=code, detail=detail)


class RestClient:
    """Authenticated access to `https://api.wisprflow.ai`.

    `transport` swaps the network for a fake in tests (`httpx.MockTransport`).
    """

    def __init__(
        self,
        credentials: Credentials | None = None,
        *,
        base_url: str = hosts.API,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.credentials = credentials or Credentials()
        self.base_url = base_url.rstrip("/")
        self._http = httpx.Client(
            base_url=self.base_url, transport=transport, timeout=timeout, headers={"User-Agent": USER_AGENT}
        )

    @property
    def http(self) -> httpx.Client:
        """The underlying HTTP client, for presigned uploads and downloads (sent without auth headers)."""
        return self._http

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> RestClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _headers(self, token: str, accept: str | None = None) -> dict[str, str]:
        headers = {"Authorization": token, "Content-Type": "application/json", **NO_CACHE}
        if accept:
            headers["Accept"] = accept
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: dict | None = None,
        auth: bool = True,
        timeout: float | None = None,
    ) -> Any:
        """Send one request and return the decoded JSON (or text when the answer is not JSON)."""
        method = method.upper()
        what = f"{method} {path}"
        content = None
        if json_body is not None and method in BODY_METHODS:
            content = json_body if isinstance(json_body, str) else json.dumps(json_body)
        attempts = 3 if method == "GET" else 1
        refreshed = False
        for attempt in range(attempts):
            headers = (
                self._headers(self.credentials.token().value)
                if auth
                else {"Content-Type": "application/json"}
            )
            try:
                resp = self._http.request(
                    method,
                    path,
                    content=content,
                    params=params,
                    headers=headers,
                    timeout=timeout or httpx.USE_CLIENT_DEFAULT,
                )
            except httpx.TransportError as exc:
                if attempt + 1 < attempts:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise FlowError(f"{what}: network error ({exc})") from exc
            if resp.status_code == 401 and auth and not refreshed:
                refreshed = True
                try:
                    self.credentials.force_refresh()
                except AuthError as exc:
                    detail = _detail(resp)
                    raise AuthError(
                        f"{what}: the server refused the sign-in ({detail}). {exc}", status=401, detail=detail
                    ) from exc
                try:
                    resp = self._http.request(
                        method,
                        path,
                        content=content,
                        params=params,
                        headers=self._headers(self.credentials.token().value),
                        timeout=timeout or httpx.USE_CLIENT_DEFAULT,
                    )
                except httpx.TransportError as exc:
                    raise FlowError(f"{what}: network error after refreshing the sign-in ({exc})") from exc
            if resp.status_code >= 500 and attempt + 1 < attempts:
                time.sleep(0.5 * (attempt + 1))
                continue
            raise_for(resp, what)
            if not resp.content:
                return None
            try:
                return resp.json()
            except ValueError:
                return resp.text
        raise FlowError(f"{what}: gave up after {attempts} attempts")

    def get(self, path: str, **params: Any) -> Any:
        clean = {k: v for k, v in params.items() if v is not None}
        return self.request("GET", path, params=clean or None)

    def post(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self.request("POST", path, json_body=body, **kw)

    def put(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self.request("PUT", path, json_body=body, **kw)

    def patch(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self.request("PATCH", path, json_body=body, **kw)

    def delete(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self.request("DELETE", path, json_body=body, **kw)

    # Server-sent events -------------------------------------------------------------------------

    def stream_events(self, path: str, body: Any, timeout: float = 120.0) -> Iterator[SseEvent]:
        """POST `body` and yield each server-sent event as it arrives (one refresh and retry after a 401)."""
        for attempt in range(2):
            headers = self._headers(self.credentials.token().value, accept="text/event-stream")
            headers["Cache-Control"] = "no-cache"
            try:
                with self._http.stream(
                    "POST", path, content=json.dumps(body), headers=headers, timeout=timeout
                ) as resp:
                    if resp.status_code == 401 and attempt == 0:
                        resp.read()
                        self.credentials.force_refresh()
                        continue
                    if resp.status_code >= 400:
                        resp.read()
                        raise_for(resp, f"POST {path}")
                    yield from parse_sse(resp.iter_lines())
                    return
            except httpx.TransportError as exc:
                raise FlowError(f"POST {path}: network error ({exc})") from exc

    def stream_result(self, path: str, body: Any, timeout: float = 120.0) -> Any:
        """POST to a `*/stream` endpoint and return the JSON of its final `result` event."""
        for event in self.stream_events(path, body, timeout):
            if event.event == "result":
                return event.json()
            if event.event == "error":
                try:
                    detail = event.json().get("detail")
                except (ValueError, AttributeError):
                    detail = event.data
                raise FlowError(f"POST {path}: {detail or 'request failed'}", detail=detail)
        raise ProtocolError(f"POST {path}: the stream ended without a result")


def parse_sse(lines: Iterator[str]) -> Iterator[SseEvent]:
    """Parse server-sent events: `event:` names the next `data:` lines; a blank line ends an event."""
    event: str | None = None
    data: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r")
        if line.startswith(":"):
            continue
        if line == "":
            if data:
                yield SseEvent(event, "\n".join(data))
            event, data = None, []
            continue
        field, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            event = value.strip()
        elif field == "data":
            data.append(value)
    if data:
        yield SseEvent(event, "\n".join(data))
