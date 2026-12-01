"""Calls the desktop app makes through wrapper code instead of its standard request method.

The extractor cannot read these calls' method and path from one standard place, so they were read from the
app's code (1.6.1655) one by one and written here. The class docstrings say which calls were made live on
28 Nov 2026 and what they returned; the guarded methods say they were never called. The guard follows the
same rules as the generated methods: Gmail sending, consent notices, seat requests, trial claims, completing
the account's onboarding and erasing Wispr Memory need `confirm=True`. The other writes here (starting
Memory's onboarding, Memory commits, a curator run, connecting or running an import) act only on the
account's own data and are not guarded.
"""

from __future__ import annotations

from typing import Any

from flowscribe.api.base import EndpointGroup
from flowscribe.transport.rest import RestClient

MEMORY = "/api/v1/wispr-memory"
# The only milestones `/llm/voice_profile` accepts (from the server's validation answer, 28 Nov 2026).
VOICE_PROFILE_MILESTONES = (2000, 12000, 37000, 87000, 162000, 262000, 362000, 462000, 562000, 662000)


class MeetingImports(EndpointGroup):
    """Importing meetings from another notetaker: `zoom` or `fireflies`.

    The flow in the app: `connect()` (Fireflies takes an API key; Zoom answers with what the app needs to
    finish its sign-in), `catalog()` lists what can be imported, `confirm_run()` starts an import of the
    chosen meetings, and `run()` reports its progress. Live 28 Nov: `connection()` returned `{status}` for
    both providers; nothing was connected or imported.
    """

    PROVIDERS = ("zoom", "fireflies")

    def __init__(self, rest: RestClient, provider: str) -> None:
        super().__init__(rest)
        if provider not in self.PROVIDERS:
            raise ValueError(f"provider must be one of {self.PROVIDERS}")
        self.provider = provider
        self.base = f"/api/v1/meeting-import/{provider}"

    def connection(self) -> Any:
        """`GET …/connection`: whether the provider is connected (`{status}`)."""
        return self._call("GET", f"{self.base}/connection")

    def connect(self, api_key: str | None = None) -> Any:
        """`POST …/connect`. Fireflies needs the account's Fireflies API key; Zoom takes no body."""
        if self.provider == "fireflies":
            if not api_key:
                raise ValueError("connecting Fireflies needs its API key")
            return self._call("POST", f"{self.base}/connect", body={"api_key": api_key})
        return self._call("POST", f"{self.base}/connect")

    def disconnect(self) -> Any:
        return self._call("POST", f"{self.base}/disconnect")

    def catalog(self, cursor: str | int | None = None) -> Any:
        """`GET …/catalog`: the meetings that can be imported.

        Fireflies pages with `skip`, Zoom with `before`.
        """
        key = "skip" if self.provider == "fireflies" else "before"
        return self._call("GET", f"{self.base}/catalog", query={key: cursor})

    def confirm_run(self, selection: dict) -> Any:
        """`POST …/runs`: import the meetings chosen from the catalog. Creates meetings in the account."""
        return self._call("POST", f"{self.base}/runs", body=selection)

    def run(self, run_id: str) -> Any:
        return self._call("GET", f"{self.base}/runs/{run_id}")

    def cancel_run(self, run_id: str) -> Any:
        return self._call("POST", f"{self.base}/runs/{run_id}/cancel")


class Memory(EndpointGroup):
    """Wispr Memory: what the assistant has learned about the person, kept as versioned files.

    Live 28 Nov: `onboarding()`, `tree()`, `runs()`, `artifacts()` and `grep()` answered; `events()` answered
    HTTP 403 for this account. Nothing was written.
    """

    def onboarding(self) -> Any:
        """`{state, sources, onboarded, writable, curator, dreamer, ...}`."""
        return self._call("GET", f"{MEMORY}/onboarding")

    def start_onboarding(self) -> Any:
        return self._call("POST", f"{MEMORY}/onboarding/start")

    def tree(self) -> Any:
        """`{entries: [{path, family, version, size_bytes, updated_at, title, is_self}], truncated}`."""
        return self._call("GET", f"{MEMORY}/tree")

    def file(self, path: str) -> Any:
        return self._call("GET", f"{MEMORY}/file", query={"path": path})

    def blame(self, path: str) -> Any:
        return self._call("GET", f"{MEMORY}/blame", query={"path": path})

    def versions(self, path: str, before: int | None = None) -> Any:
        return self._call("GET", f"{MEMORY}/versions", query={"path": path, "before": before})

    def runs(self, cursor: str | None = None) -> Any:
        """The learning runs.

        Answers `{runs: [{run_id, kind, started_at, files_changed, outcome, ...}], next_cursor}`.
        """
        return self._call("GET", f"{MEMORY}/runs", query={"cursor": cursor})

    def run(self, run_id: str) -> Any:
        return self._call("GET", f"{MEMORY}/runs/{run_id}")

    def run_diff(self, run_id: str, path: str) -> Any:
        return self._call("GET", f"{MEMORY}/runs/{run_id}/diff", query={"path": path})

    def artifacts(self, cursor: str | None = None) -> Any:
        return self._call("GET", f"{MEMORY}/artifacts", query={"cursor": cursor})

    def events(
        self,
        *,
        after: str | None = None,
        run_id: str | None = None,
        agent: str | None = None,
        status: str | None = None,
    ) -> Any:
        return self._call(
            "GET",
            f"{MEMORY}/events",
            query={"after": after, "run_id": run_id, "agent": agent, "status": status},
        )

    def grep(
        self, query: str, *, prefix: str | None = None, cursor: dict | None = None, limit: int | None = None
    ) -> Any:
        """Search the memory files (a 2 to 100 character query).

        Answers `{matches, token, truncated, next_cursor}`.
        """
        body: dict[str, Any] = {"query": query}
        for key, value in (("prefix", prefix), ("cursor", cursor), ("limit", limit)):
            if value is not None:
                body[key] = value
        return self._call("POST", f"{MEMORY}/grep", body=body)

    def checkout(self, request: dict) -> Any:
        """`POST /checkout`: read entries with their versions, before a commit."""
        return self._call("POST", f"{MEMORY}/checkout", body=request)

    def commit(
        self, operation_id: str, token: dict, operations: list[dict], *, strict_versions: bool | None = None
    ) -> Any:
        """`POST /commits`: change memory files. `token` comes from a checkout or grep answer."""
        body: dict[str, Any] = {"operation_id": operation_id, "token": token, "operations": operations}
        if strict_versions is not None:
            body["strict_versions"] = strict_versions
        return self._call("POST", f"{MEMORY}/commits", body=body)

    def run_curator(self) -> Any:
        """`POST /debug/curator`: start the curator now (a debug action in the app)."""
        return self._call("POST", f"{MEMORY}/debug/curator")

    def reset(self, *, confirm: bool = False) -> Any:
        """`POST /debug/reset`: erase Wispr Memory. Irreversible; needs `confirm=True`. Never called live."""
        self._require_confirm(confirm, f"POST {MEMORY}/debug/reset")
        return self._call("POST", f"{MEMORY}/debug/reset")


class AccountExtras(EndpointGroup):
    """Account, trial and enterprise calls the app makes outside its standard request method."""

    def active_cost_center(self) -> Any:
        """The caller's team in an enterprise (`GET /api/v1/me/active-cost-center`); 404 outside one."""
        return self._call("GET", "/api/v1/me/active-cost-center")

    def seat_request_status(self) -> Any:
        """`GET /api/v1/enterprise/seat-requests/me` (`{pending, eligible}`).

        Live 28 Nov: HTTP 403 outside an enterprise.
        """
        return self._call("GET", "/api/v1/enterprise/seat-requests/me")

    def request_full_seat(self, *, confirm: bool = False) -> Any:
        """Ask the enterprise for a full seat. Guarded; never called live."""
        self._require_confirm(confirm, "POST /api/v1/enterprise/seat-requests")
        return self._call("POST", "/api/v1/enterprise/seat-requests")

    def consent_notice(self, action: str, request: dict, *, confirm: bool = False) -> Any:
        """Claim, confirm or release an enterprise consent notice. Guarded; never called live."""
        if action not in ("claim", "confirm", "release"):
            raise ValueError("action must be claim, confirm or release")
        path = f"/api/v1/enterprise/consent/notice/{action}"
        self._require_confirm(confirm, f"POST {path}")
        return self._call("POST", path, body=request)

    def claim_trial_extension(self, variant: str | None = None, *, confirm: bool = False) -> Any:
        """Claim the plan's trial extension (`POST /api/v1/user/claim_trial_extension`).

        Guarded; never called live.
        """
        self._require_confirm(confirm, "POST /api/v1/user/claim_trial_extension")
        return self._call("POST", "/api/v1/user/claim_trial_extension", query={"variant": variant})

    def complete_onboarding(
        self, *, trial_variant: str | None = None, platform: str | None = None, confirm: bool = False
    ) -> Any:
        """Mark onboarding complete (`POST /api/v1/user/onboarding_complete`). It changes the account's
        onboarding and trial state, so it is guarded; never called live. The app also sends advertising
        identifiers (`fbp`, `fbc`), which flowscribe leaves out."""
        self._require_confirm(confirm, "POST /api/v1/user/onboarding_complete")
        return self._call(
            "POST",
            "/api/v1/user/onboarding_complete",
            query={"trial_variant": trial_variant, "platform": platform},
        )

    def gmail_send(self, message: dict, *, confirm: bool = False) -> Any:
        """Send an email through the account's connected Gmail (`POST …/automations/actions/gmail/send`).

        It sends mail to other people, so it is guarded; never called live. The app builds `message` in its
        automations; its fields are not documented here.
        """
        self._require_confirm(confirm, "POST /api/v1/automations/actions/gmail/send")
        return self._call("POST", "/api/v1/automations/actions/gmail/send", body=message)
