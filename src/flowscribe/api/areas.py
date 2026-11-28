"""Hand-written access to the account areas people use most, on top of the generated endpoint methods.

Notes, meetings and todos have no "list" endpoint: the app keeps them in step with `POST …/sync`, sending its
local changes and receiving everything changed on the server. Sending an empty list of local changes makes
the call a pure read, which is how `list()` works here (live 28 Nov: meetings sync returned all 8 meetings
and pushed nothing).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from flowscribe.api.endpoints import Endpoints
from flowscribe.errors import ProtocolError
from flowscribe.transport.rest import RestClient

MAX_SYNC_PAGES = 50


def pull_all(rest: RestClient, path: str, key: str, items_key: str = "pull") -> list[dict]:
    """Read every object of one synced kind by syncing with no local changes, following cursors."""
    items: list[dict] = []
    body: dict[str, Any] = {key: []}
    seen: set[str] = set()
    for _ in range(MAX_SYNC_PAGES):
        out = rest.post(path, body) or {}
        items.extend(out.get(items_key) or [])
        cursor = out.get("next_cursor") or out.get("next_page_cursor")
        if not cursor or cursor in seen:
            return items
        seen.add(cursor)
        body = {key: [], "cursor": cursor, "page_cursor": cursor, "last_sync_time": out.get("sync_time")}
    raise ProtocolError(f"{path}: more than {MAX_SYNC_PAGES} pages; stopped")


# Meetings ---------------------------------------------------------------------------------------------


@dataclass
class TranscriptLine:
    timestamp: str
    text: str
    speaker_id: int | None
    speaker: str


@dataclass
class Meeting:
    id: str
    title: str
    created_at: str
    ended_at: str | None
    summary: str
    notes: str
    refine_status: str | None
    lines: list[TranscriptLine] = field(default_factory=list)
    raw: dict = field(default_factory=dict, repr=False)

    def transcript_text(self, timestamps: bool = True) -> str:
        """The transcript as plain text, one line per utterance: `[hh:mm:ss] Speaker: text`."""
        out = []
        for line in self.lines:
            stamp = f"[{_clock(line.timestamp)}] " if timestamps and line.timestamp else ""
            out.append(f"{stamp}{line.speaker}: {line.text}")
        return "\n".join(out)


def _clock(timestamp: str) -> str:
    """Timestamps arrive as offsets such as `00:01:23.456` or seconds; keep hh:mm:ss."""
    if ":" in timestamp:
        return timestamp.split(".")[0]
    try:
        total = int(float(timestamp))
    except ValueError:
        return timestamp
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def speaker_names(speaker_map: dict | None) -> dict[int, str]:
    """Speaker number to display name, from a meeting's `speaker_map` (`assignments` point into `people`)."""
    if not speaker_map:
        return {}
    people = speaker_map.get("people") or {}
    names = {}
    for sid, assignment in (speaker_map.get("assignments") or {}).items():
        person = people.get((assignment or {}).get("consensus") or "") or {}
        if person.get("name"):
            try:
                names[int(sid)] = person["name"]
            except ValueError:
                continue
    return names


def parse_meeting(raw: dict) -> Meeting:
    names = speaker_names(raw.get("speaker_map"))
    lines = []
    for row in (raw.get("refined_transcript") or "").splitlines():
        if not row.strip():
            continue
        try:
            item = json.loads(row)
        except ValueError:
            continue
        spk = item.get("speaker") or {}
        sid = spk.get("id")
        label = (
            spk.get("name")
            or names.get(sid if isinstance(sid, int) else -1)
            or (f"Speaker {sid}" if sid is not None else "Speaker")
        )
        lines.append(TranscriptLine(item.get("timestamp", ""), item.get("text", ""), sid, label))
    return Meeting(
        raw.get("id", ""),
        raw.get("title") or "",
        raw.get("created_at") or "",
        raw.get("ended_at"),
        raw.get("summary") or "",
        raw.get("notes") or "",
        raw.get("refine_status"),
        lines,
        raw,
    )


class Meetings:
    """The notetaker's meetings: list, read transcripts and summaries, quota."""

    def __init__(self, rest: RestClient, endpoints: Endpoints) -> None:
        self.rest, self.api = rest, endpoints

    def list(self, include_deleted: bool = False) -> list[Meeting]:
        raws = pull_all(self.rest, "/api/v1/meetings/sync", "meetings")
        return [parse_meeting(m) for m in raws if include_deleted or not m.get("is_deleted")]

    def get(self, meeting_id: str) -> Meeting:
        """One meeting, from the sync pull (the per-meeting GET returns metadata without the transcript)."""
        for meeting in self.list(include_deleted=True):
            if meeting.id == meeting_id:
                return meeting
        from flowscribe.errors import NotFound

        raise NotFound(f"meeting {meeting_id} not found")

    def status(self, meeting_id: str, client_status: str | None = None) -> Any:
        return self.api.get_meeting_status(meeting_id, client_status=client_status)

    def transcript_url(self, meeting_id: str) -> dict:
        """A short-lived download link for the refined transcript (`{url, expires_at}`)."""
        return self.rest.get(f"/api/v1/meetings/{meeting_id}/refined-transcript")

    def quota(self) -> dict:
        """`{counted, limit, remaining, week_started_at, resets_at}`."""
        return self.rest.get("/api/v1/meetings/weekly-quota")


# Dictionary -------------------------------------------------------------------------------------------


@dataclass
class DictionaryEntry:
    id: str
    word: str
    replacement: str | None
    is_snippet: bool
    is_manual: bool
    frequency_used: int
    raw: dict = field(default_factory=dict, repr=False)


class Dictionary:
    """The personal dictionary: words Wispr should know, replacements and snippets."""

    def __init__(self, rest: RestClient, endpoints: Endpoints) -> None:
        self.rest, self.api = rest, endpoints

    def list(self, include_deleted: bool = False) -> list[DictionaryEntry]:
        rows = self.rest.get("/api/v1/dictionary/personal") or []
        return [
            DictionaryEntry(
                r.get("id", ""),
                r.get("word", ""),
                r.get("replacement"),
                bool(r.get("is_snippet")),
                bool(r.get("is_manual")),
                int(r.get("frequency_used") or 0),
                r,
            )
            for r in rows
            if include_deleted or not r.get("is_deleted")
        ]

    def team(self) -> Any:
        """The team dictionary (`/dictionary/team`; the app may use `/dictionary/shared` instead)."""
        return self.rest.get("/api/v1/dictionary/team")


# Notes, todos, folders --------------------------------------------------------------------------------


class Notes:
    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def list(self, include_deleted: bool = False) -> list[dict]:
        rows = pull_all(self.rest, "/api/v1/notes/sync", "notes")
        return [n for n in rows if include_deleted or not n.get("is_deleted")]


class Todos:
    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def list(self, include_deleted: bool = False) -> list[dict]:
        rows = pull_all(self.rest, "/api/v1/todos/sync", "todos", items_key="todos")
        return [t for t in rows if include_deleted or not t.get("is_deleted")]


class Folders:
    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def list(self) -> Any:
        return self.rest.get("/api/v1/folders")

    def get(self, folder_id: str) -> Any:
        return self.rest.get(f"/api/v1/folders/{folder_id}")


# Account ----------------------------------------------------------------------------------------------


class Account:
    """Profile, preferences, plan and usage."""

    def __init__(self, rest: RestClient, endpoints: Endpoints) -> None:
        self.rest, self.api = rest, endpoints

    def profile(self) -> dict:
        return self.rest.get("/api/v1/user/profile")

    def preferences(self) -> dict:
        return self.rest.get("/api/v1/user/preferences")

    def access(self) -> Any:
        """What the account's plan allows (entitlements)."""
        return self.rest.get("/api/v1/access")

    def subscription(self) -> Any:
        return self.rest.get("/api/v1/payment/subscription")

    def usage(self) -> Any:
        """Dictation statistics (`/history/stats`)."""
        return self.rest.get("/history/stats")

    def devices(self) -> Any:
        return self.rest.get("/api/v1/user/registered_devices")

    def data_export_status(self) -> Any:
        return self.rest.get("/api/v1/data-export")

    def request_data_export(self) -> Any:
        """Ask Wispr to prepare an export of the account's data (the app's "export my data")."""
        return self.rest.post("/api/v1/data-export", {})

    def cancel_data_export(self) -> Any:
        return self.rest.post("/api/v1/data-export/cancel", {})

    def erase_usage_data(self, *, confirm: bool = False) -> Any:
        """Erase the account's usage data. Irreversible; needs `confirm=True`."""
        self.api._require_confirm(confirm, "POST /api/v1/support/usage-data-erasure/self")
        return self.rest.post("/api/v1/support/usage-data-erasure/self", {})

    def usage_data_erasure_status(self) -> Any:
        return self.rest.get("/api/v1/support/usage-data-erasure/self")
