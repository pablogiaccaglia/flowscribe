"""Hand-written access to the account areas people use most, on top of the generated endpoint methods.

Notes, meetings and todos have no "list" endpoint: the app keeps them in step with `POST …/sync`, sending its
local changes and receiving everything changed on the server. Sending an empty list of local changes makes
the call a pure read, which is how `list()` works here (live 28 Nov: meetings sync returned all 8 meetings
and pushed nothing).
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import re
import subprocess
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from flowscribe.api.endpoints import Endpoints
from flowscribe.api.extra import AccountExtras
from flowscribe.errors import FlowError, ProtocolError
from flowscribe.transport.rest import RestClient

MAX_SYNC_PAGES = 50
# Every part but the last is exactly 5 MiB: S3 needs at least that much, Wispr's `audio-uploads/urls` refuses
# more (HTTP 422, live 18 Dec 2026), and the app uses the same size (`partBytes: 5242880`, app 1.6.1869).
MULTIPART_PART_BYTES = 5 * 1024 * 1024
KEEP = object()  # "leave this field as it is" in Dictionary.update


def pull_all(rest: RestClient, path: str, key: str, items_key: str = "pull") -> list[dict]:
    """Read every object of one synced kind by syncing with no local changes, following cursors."""
    items: list[dict] = []
    ids: set[str] = set()
    body: dict[str, Any] = {key: []}
    seen: set[str] = set()
    for _ in range(MAX_SYNC_PAGES):
        out = rest.post(path, body) or {}
        fresh = [i for i in out.get(items_key) or [] if i.get("id") is None or i.get("id") not in ids]
        ids.update(i["id"] for i in fresh if i.get("id") is not None)
        items.extend(fresh)
        cursor = out.get("next_cursor") or out.get("next_page_cursor")
        # Stop when there is no next page, the cursor repeats, or a page brought nothing new (a server that
        # ignores the cursor fields would otherwise return page one again and again).
        if not cursor or cursor in seen or not fresh:
            return items
        seen.add(cursor)
        body = {key: [], "cursor": cursor, "page_cursor": cursor, "last_sync_time": out.get("sync_time")}
    raise ProtocolError(f"{path}: more than {MAX_SYNC_PAGES} pages; stopped")


# Meetings ---------------------------------------------------------------------------------------------


@dataclass
class TranscriptLine:
    """One utterance. `entry_id` is the line's id in the refined transcript, which the speaker edits name."""

    timestamp: str
    text: str
    speaker_id: int | None
    speaker: str
    entry_id: str | None = None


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


def _transcript_rows(value: str | None, http: httpx.Client | None = None) -> list[str]:
    """The refined transcript as JSON Lines. The sync pull inlines it; the status answer gives a
    short-lived download link instead, which is fetched here (it needs no sign-in)."""
    if not value:
        return []
    if value.startswith("http"):
        resp = (http or httpx).get(value, timeout=60)
        if resp.status_code >= 400:
            # The link itself is a credential for the transcript, so it stays out of the message.
            raise ProtocolError(f"the transcript download failed with HTTP {resp.status_code}")
        value = resp.text
    return value.splitlines()


def parse_meeting(raw: dict, http: httpx.Client | None = None) -> Meeting:
    names = speaker_names(raw.get("speaker_map"))
    lines = []
    for row in _transcript_rows(raw.get("refined_transcript"), http):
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
        lines.append(
            TranscriptLine(
                item.get("timestamp", ""), (item.get("text") or "").strip(), sid, label, item.get("id")
            )
        )
    summary = re.sub(
        r"<@speaker:(\d+)>",
        lambda m: names.get(int(m.group(1)), f"Speaker {m.group(1)}"),
        raw.get("summary") or "",
    )
    # A person the summary names who is not a speaker comes as `<@personN:n=Name>` (seen 18 Dec 2026).
    summary = re.sub(r"<@person\d+:n=([^>]+)>", r"\1", summary)
    return Meeting(
        raw.get("id", ""),
        raw.get("title") or "",
        raw.get("created_at") or "",
        raw.get("ended_at"),
        summary,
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

    def _upload_single(self, meeting_id: str, job_id: str, audio: bytes, identity: str) -> None:
        """One S3 presigned POST (`POST meetings/{id}/upload-url`, then a multipart form to S3)."""
        target = self.rest.post(
            f"/api/v1/meetings/{meeting_id}/upload-url",
            {
                "content_type": "audio/ogg",
                "size_bytes": len(audio),
                "job_id": job_id,
                "audio_snapshot_identity": identity,
            },
        )
        fields = target.get("fields") or {}
        try:
            resp = self.rest.http.post(
                target["url"],
                data=fields,
                timeout=600,
                files={"file": ("audio.ogg", audio, fields.get("Content-Type", "audio/ogg"))},
            )
        except httpx.TransportError as exc:
            raise FlowError(f"the audio upload failed: network error ({exc})") from exc
        if resp.status_code >= 300:
            raise ProtocolError(f"the audio upload failed with HTTP {resp.status_code}")

    def _upload_multipart(self, meeting_id: str, job_id: str, audio: bytes, identity: str) -> None:
        """S3 multipart upload through `meetings/{id}/audio-uploads/{start,urls,complete}`, as the app does.

        Each part is sent with `PUT` and its base64 SHA-256 in `x-amz-checksum-sha256`; the `etag` S3 returns
        for each part goes into the final `complete` call, which answers with an `outcome`; an answer without
        one is taken as success. When a part fails, the S3 upload is left open, because no call to abort it is
        known in the app; whether Wispr's bucket removes unfinished uploads is not known.
        """
        base = f"/api/v1/meetings/{meeting_id}/audio-uploads"
        common = {"job_id": job_id, "content_type": "audio/ogg", "mode": "primary"}
        upload_id = (self.rest.post(f"{base}/start", common) or {}).get("s3_upload_id")
        if not upload_id:
            raise ProtocolError("the multipart upload did not start (no s3_upload_id)")
        chunks = [audio[i : i + MULTIPART_PART_BYTES] for i in range(0, len(audio), MULTIPART_PART_BYTES)]
        parts = [
            {"number": n, "sha256_b64": base64.b64encode(hashlib.sha256(c).digest()).decode(), "size": len(c)}
            for n, c in enumerate(chunks, 1)
        ]
        urls = self.rest.post(f"{base}/urls", {**common, "s3_upload_id": upload_id, "parts": parts}) or {}
        by_number = {p["number"]: p["url"] for p in urls.get("parts") or []}
        etags = []
        for part, chunk in zip(parts, chunks, strict=True):
            url = by_number.get(part["number"])
            if not url:
                raise ProtocolError(f"no upload link for part {part['number']}")
            try:
                resp = self.rest.http.put(
                    url, content=chunk, timeout=600, headers={"x-amz-checksum-sha256": part["sha256_b64"]}
                )
            except httpx.TransportError as exc:
                raise FlowError(f"part {part['number']} failed: network error ({exc})") from exc
            etag = resp.headers.get("etag")
            if resp.status_code >= 300:
                raise ProtocolError(f"part {part['number']} failed with HTTP {resp.status_code}")
            if not etag:
                raise ProtocolError(f"part {part['number']} was stored but S3 returned no ETag for it")
            etags.append({"number": part["number"], "etag": etag})
        done = (
            self.rest.post(
                f"{base}/complete",
                {
                    **common,
                    "size_bytes": len(audio),
                    "audio_snapshot_identity": identity,
                    "s3_upload_id": upload_id,
                    "parts": etags,
                },
            )
            or {}
        )
        if done.get("outcome") not in ("completed", "stitching_ongoing", None):
            raise ProtocolError(f"the multipart upload ended with {done.get('outcome')}")

    def summary_language(self, meeting_id: str | None = None, *, share_slug: str | None = None) -> Any:
        """The summary's language options (`GET meetings/{id}/summary-language`, or a shared note's).

        Answers `{default_language, chosen_language, supported_languages, can_choose, can_generate, versions,
        pending_until, body}`. Live 28 Nov: HTTP 404 on the meeting tried.
        """
        return self.rest.get(self._summary_path(meeting_id, share_slug), supports_name_chips="true")

    def set_summary_language(
        self,
        language: str,
        meeting_id: str | None = None,
        *,
        share_slug: str | None = None,
        confirm: bool = False,
    ) -> Any:
        """Ask for the summary in another language (`PUT …/summary-language {language}`).

        On a shared note (`share_slug`) the change may reach the note's owner and recipients, so it needs
        `confirm=True` (Pablo, 1 Dec 2026). Never called live.
        """
        if share_slug:
            self.api._require_confirm(confirm, f"PUT /api/v1/meetings/shared/{share_slug}/summary-language")
        return self.rest.request(
            "PUT",
            self._summary_path(meeting_id, share_slug),
            json_body={"language": language},
            params={"supports_name_chips": "true"},
        )

    @staticmethod
    def _summary_path(meeting_id: str | None, share_slug: str | None) -> str:
        if share_slug:
            return f"/api/v1/meetings/shared/{share_slug}/summary-language"
        if not meeting_id:
            raise ValueError("give a meeting id or a share slug")
        return f"/api/v1/meetings/{meeting_id}/summary-language"

    def live_transcript_upload_url(self, meeting_id: str, size_bytes: int) -> Any:
        """An upload target for the client's live transcript (NDJSON), as the app sends during a recording."""
        return self.rest.post(
            f"/api/v1/meetings/{meeting_id}/live-transcript/upload-url",
            {"content_type": "application/x-ndjson", "size_bytes": size_bytes},
        )

    def speaker_observations_upload_url(self, meeting_id: str, size_bytes: int) -> Any:
        """An upload target for speaker observations (NDJSON) collected while recording."""
        return self.rest.post(
            f"/api/v1/meetings/{meeting_id}/speaker-observations/upload-url",
            {"content_type": "application/x-ndjson", "size_bytes": size_bytes},
        )

    def refine_diagnostics(self, meeting_id: str) -> Any:
        """`GET meetings/{id}/refine/canary-diagnostics`. Live 28 Nov: `{enabled, controls, markers}`."""
        return self.rest.get(f"/api/v1/meetings/{meeting_id}/refine/canary-diagnostics")

    def send_report(
        self,
        meeting_id: str,
        fields: dict[str, str],
        *,
        audio: str | Path | None = None,
        audio_content_type: str = "audio/ogg",
        confirm: bool = False,
    ) -> Any:
        """Send a meeting report to Wispr (`POST meetings/{id}/report`, a multipart form).

        The app sends it for feedback or for model training (`purpose`), with the meeting's transcripts,
        notes, todos and optionally its audio. That shares the meeting's content with Wispr, so it needs
        `confirm=True`; never called live. `fields` are the form fields: `report_id`, `purpose`,
        `reported_at`, and for feedback `feedback` and `report_category`, then `context_envelope`,
        `client_live_transcript`, `client_refined_transcript`, `client_notes`, `client_todos`, `client_meta`.
        The form is always multipart, with or without audio. A refused sign-in is not retried.
        """
        self.api._require_confirm(confirm, f"POST /api/v1/meetings/{meeting_id}/report")
        token = self.rest.credentials.token().value
        parts: list[tuple[str, tuple]] = [(name, (None, str(value))) for name, value in fields.items()]
        if audio is not None:
            path = Path(audio)
            parts.append(("audio", (path.name, path.read_bytes(), audio_content_type)))
        try:
            resp = self.rest.http.post(
                f"{self.rest.base_url}/api/v1/meetings/{meeting_id}/report",
                files=parts,
                timeout=300,
                headers={"Authorization": token, "Cache-Control": "no-cache"},
            )
        except httpx.TransportError as exc:
            raise FlowError(f"the report failed: network error ({exc})") from exc
        from flowscribe.transport.rest import raise_for

        raise_for(resp, f"POST /api/v1/meetings/{meeting_id}/report")
        return resp.json() if resp.content else None

    def quota(self) -> dict:
        """`{counted, limit, remaining, week_started_at, resets_at}`."""
        return self.rest.get("/api/v1/meetings/weekly-quota")

    def delete(self, meeting_id: str) -> None:
        self.rest.delete(f"/api/v1/meetings/{meeting_id}")

    def reassign_lines(self, meeting: Meeting, entry_ids: list[str], speaker_id: int) -> dict:
        """Move transcript lines to another speaker (`PATCH /api/v1/meetings/{id}/transcript-speakers`).

        `entry_ids` are `TranscriptLine.entry_id` values and `speaker_id` a speaker number of the meeting. The
        request names the transcript version it edits (`refined_uploaded_at` from `meeting`), so `meeting`
        must be freshly read. The answer has `changed_entry_count`, `target_speaker_id` and the new
        `refined_uploaded_at`. Live 1 Dec 2026: one line of a test meeting moved to the other speaker.
        """
        body = {
            "expected_refined_uploaded_at": meeting.raw.get("refined_uploaded_at"),
            "current_job_id": meeting.raw.get("current_job_id"),
            "entry_ids": list(entry_ids),
            "target_refined_speaker_id": speaker_id,
        }
        return self.api.reassign_meeting_transcript_speakers(meeting.id, body=body)

    def upload(
        self,
        path: str | Path,
        *,
        title: str | None = None,
        keep: bool = True,
        timeout: float = 3600,
        poll_seconds: float = 10,
        on_status: Callable[[str], None] | None = None,
        multipart: bool = False,
    ) -> Meeting:
        """Transcribe a recording through the notetaker's meeting pipeline: speaker labels and a summary.

        The steps follow the desktop app (1.6.1655), proven live on 28 Nov 2026:

        1. The file is encoded to Ogg Opus (mono, 48 kHz, 32 kbit/s), the format the app uploads.
        2. `POST /api/v1/meetings/sync` registers a new meeting (`id`, `title`, `created_at`, `modified_at`).
        3. `POST /api/v1/meetings/{id}/refine/reset` reserves a processing job
           (`job_id`, `audio_stop_seq: 1`).
        4. `POST /api/v1/meetings/{id}/upload-url` with the size, the job and the audio's identity
           (`sha256:<hex digest>:stop:1`) returns an S3 presigned POST, to which the file is sent.
        5. `GET /api/v1/meetings/{id}/status` is polled until `refine_status` is `complete`.

        The meeting counts against the weekly quota and appears in the Wispr Flow app; `keep=False` deletes
        it once the transcript is read. `multipart=True` sends the audio in parts, as the app does for long
        recordings (see `_upload_multipart`).
        """
        source = Path(path)
        if not source.is_file():
            raise FileNotFoundError(f"no such file: {source}")
        audio = encode_opus(source)
        meeting_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        now = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
        record = {
            "id": meeting_id,
            "title": title or source.stem,
            "created_at": now,
            "modified_at": now,
            "ended_at": now,
            "finalized": True,
            "is_recording": False,
        }
        report = on_status or (lambda _msg: None)
        out = self.rest.post("/api/v1/meetings/sync", {"meetings": [record]}) or {}
        if meeting_id not in (out.get("acked") or []):
            raise ProtocolError(f"the server did not accept the new meeting: {out.get('rejected')}")
        report("meeting registered")
        try:
            self.rest.post(
                f"/api/v1/meetings/{meeting_id}/refine/reset", {"job_id": job_id, "audio_stop_seq": 1}
            )
            identity = f"sha256:{hashlib.sha256(audio).hexdigest()}:stop:1"
            if multipart:
                self._upload_multipart(meeting_id, job_id, audio, identity)
            else:
                self._upload_single(meeting_id, job_id, audio, identity)
            report(f"uploaded {len(audio) / 1e6:.1f} MB" + (" in parts" if multipart else ""))
            deadline = time.time() + timeout
            state = ""
            while time.time() < deadline:
                status = self.rest.get(f"/api/v1/meetings/{meeting_id}/status", client_status="transcribing")
                if status.get("refine_status") != state:
                    state = status.get("refine_status") or ""
                    report(f"refine status: {state or 'waiting'}")
                if state == "complete":
                    return parse_meeting(
                        {
                            "id": meeting_id,
                            "title": record["title"],
                            "created_at": now,
                            "ended_at": now,
                            **status,
                        },
                        self.rest.http,
                    )
                if state in ("failed", "abandoned"):
                    raise ProtocolError(f"the meeting pipeline reported {state}")
                time.sleep(poll_seconds)
            raise ProtocolError(
                f"the meeting was not processed within {timeout:.0f} s"
                + ("" if not keep else f"; it stays in the account as meeting {meeting_id}")
            )
        finally:
            if not keep:
                try:
                    self.delete(meeting_id)
                except FlowError as exc:
                    # Never hide the original outcome, but say that the meeting stayed in the account.
                    report(f"could not delete meeting {meeting_id} ({exc}); delete it in the Wispr Flow app")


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

    PERSONAL_TEAM_ID = "00000000-0000-0000-0000-000000000000"

    def _write(self, entries: list[dict]) -> Any:
        """`POST /api/v1/dictionary/personal` takes the changed entries only and upserts them by `id`."""
        return self.rest.post("/api/v1/dictionary/personal", entries)

    def add(self, word: str, *, replacement: str | None = None, snippet: bool = False) -> DictionaryEntry:
        """Add a word (or, with `replacement`, a replacement; with `snippet=True`, a snippet).

        The desktop app picks the change up at its next dictionary sync.
        """
        word = word.strip()
        if not word:
            raise ValueError("the word is empty")
        if snippet and not replacement:
            raise ValueError("a snippet needs the text it expands to (replacement)")
        existing = next((e for e in self.list() if e.word.lower() == word.lower()), None)
        if existing:
            # Change only what was asked for: a plain add must not erase a replacement or a snippet.
            if replacement is None and not snippet:
                return existing
            return self.update(existing, replacement=replacement, snippet=snippet if snippet else None)
        now = _now()
        entry = {
            "id": str(uuid.uuid4()),
            "word": word,
            "replacement": replacement,
            "replacement_html": None,
            "is_manual": True,
            "created_at": now,
            "modified_at": now,
            "is_deleted": False,
            "frequency_used": 0,
            "last_used": None,
            "source": "manual",
            "is_snippet": bool(snippet),
            "team_dictionary_id": self.PERSONAL_TEAM_ID,
        }
        self._write([entry])
        return DictionaryEntry(entry["id"], word, replacement, bool(snippet), True, 0, entry)

    def update(
        self, entry: DictionaryEntry, *, replacement: str | None | object = KEEP, snippet: bool | None = None
    ) -> DictionaryEntry:
        """Change an entry. Fields left out (`replacement=KEEP`, `snippet=None`) keep their current value;
        `replacement=None` clears the replacement."""
        raw = {**entry.raw, "is_deleted": False, "modified_at": _now()}
        if replacement is not KEEP:
            raw["replacement"] = replacement
        if snippet is not None:
            raw["is_snippet"] = snippet
        raw.setdefault("team_dictionary_id", self.PERSONAL_TEAM_ID)
        self._write([raw])
        return DictionaryEntry(
            raw["id"],
            raw["word"],
            raw.get("replacement"),
            bool(raw.get("is_snippet")),
            bool(raw.get("is_manual")),
            int(raw.get("frequency_used") or 0),
            raw,
        )

    def remove(self, word: str) -> bool:
        """Remove a word (marks it deleted, as the app does). Returns False when it was not there."""
        entry = next((e for e in self.list() if e.word.lower() == word.strip().lower()), None)
        if entry is None:
            return False
        raw = {**entry.raw, "is_deleted": True, "modified_at": _now()}
        raw.setdefault("team_dictionary_id", self.PERSONAL_TEAM_ID)
        self._write([raw])
        return True

    def team(self) -> Any:
        """The team dictionary (`/dictionary/team`; the app may use `/dictionary/shared` instead)."""
        return self.rest.get("/api/v1/dictionary/team")


# Notes, todos, folders --------------------------------------------------------------------------------


def _acked(answer: dict, record_id: str, kind: str) -> dict:
    """A sync answer lists in `acked` the ids of the records it took; anything else was refused."""
    if record_id not in (answer.get("acked") or []):
        raise ProtocolError(f"the server did not accept the {kind} {record_id}: {answer.get('rejected')}")
    return answer


def _now_ms() -> str:
    """Synced notes and todos carry their times as milliseconds since 1970, in a string."""
    return str(int(time.time() * 1000))


class Notes:
    """Scratchpad notes, synced through `POST /api/v1/notes/sync` as the app does."""

    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def list(self, include_deleted: bool = False) -> list[dict]:
        rows = pull_all(self.rest, "/api/v1/notes/sync", "notes")
        return [n for n in rows if include_deleted or not n.get("is_deleted")]

    def _push(self, note: dict) -> dict:
        body = {
            "notes": [note],
            "last_sync_time": _now_ms(),
            "hard_refresh": False,
            "image_uploads": [],
            "refresh_image_ids": [],
        }
        return _acked(self.rest.post("/api/v1/notes/sync", body) or {}, note["id"], "note")

    def create(self, title: str, content: str = "") -> dict:
        """Create a note; returns the record sent, whose `id` names the note. Live 1 Dec 2026."""
        now = _now_ms()
        note = {
            "id": str(uuid.uuid4()),
            "title": title,
            "content": content,
            "created_at": now,
            "modified_at": now,
            "is_deleted": False,
        }
        self._push(note)
        return note

    def delete(self, note: dict) -> None:
        """Mark a note deleted (the app keeps deleted notes as tombstones). `note` is a record from `list`."""
        self._push(
            {
                **{k: note.get(k) for k in ("id", "title", "content", "created_at")},
                "modified_at": _now_ms(),
                "is_deleted": True,
            }
        )


class Todos:
    """Meeting and personal todos, synced through `POST /api/v1/todos/sync` as the app does."""

    STATUSES = ("open", "in_progress", "done")

    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def list(self, include_deleted: bool = False) -> list[dict]:
        rows = pull_all(self.rest, "/api/v1/todos/sync", "todos", items_key="todos")
        return [t for t in rows if include_deleted or not t.get("is_deleted")]

    def _push(self, todo: dict) -> dict:
        body = {"todos": [todo], "last_sync_time": _now_ms(), "page_cursor": None, "hard_refresh": False}
        return _acked(self.rest.post("/api/v1/todos/sync", body) or {}, todo["id"], "todo")

    def create(self, title: str, *, status: str = "open", meeting_id: str | None = None) -> dict:
        """Create a todo; returns the record sent. `status` is one of `STATUSES`. Live 1 Dec 2026."""
        if status not in self.STATUSES:
            raise ValueError(f"status must be one of {self.STATUSES}")
        now = _now_ms()
        todo = {
            "id": str(uuid.uuid4()),
            "meeting_id": meeting_id,
            "title": title,
            "status": status,
            "is_archived": False,
            "is_deleted": False,
            "created_at": now,
            "modified_at": now,
        }
        self._push(todo)
        return todo

    def delete(self, todo: dict) -> None:
        """Mark a todo deleted. `todo` is a record from `list` or `create`."""
        keep = ("id", "meeting_id", "title", "status", "is_archived", "created_at")
        self._push({**{k: todo.get(k) for k in keep}, "modified_at": _now_ms(), "is_deleted": True})


class Folders:
    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def list(self) -> Any:
        return self.rest.get("/api/v1/folders")

    def get(self, folder_id: str) -> Any:
        return self.rest.get(f"/api/v1/folders/{folder_id}")


# Account ----------------------------------------------------------------------------------------------


class Account(AccountExtras):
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


def encode_opus(path: Path) -> bytes:
    """Encode any audio or video file to mono 48 kHz Ogg Opus at 32 kbit/s, as the app uploads meetings."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            "-f",
            "ogg",
            "-",
        ],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise ProtocolError(f"ffmpeg could not encode {path}: {proc.stderr.decode(errors='replace')[-300:]}")
    return proc.stdout


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
