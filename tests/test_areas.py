"""Meeting parsing, speaker naming and sync paging, against a mock HTTP transport."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from flowscribe.api.areas import parse_meeting, pull_all, speaker_names
from flowscribe.api.endpoints import Endpoints
from flowscribe.errors import ConfirmationRequired, ProtocolError
from flowscribe.transport.rest import RestClient
from tests.fakes import fake_credentials

SPEAKER_MAP = {
    "people": {"p-1": {"name": "Ada"}, "p-2": {"name": "Linus"}},
    "assignments": {"1": {"consensus": "p-1"}, "2": {"consensus": "p-2"}, "3": {"consensus": None}},
}


def rest(tmp_path: Path, handler) -> RestClient:
    return RestClient(
        fake_credentials(tmp_path), base_url="https://api.test", transport=httpx.MockTransport(handler)
    )


def test_speaker_names() -> None:
    assert speaker_names(SPEAKER_MAP) == {1: "Ada", 2: "Linus"}
    assert speaker_names(None) == {}


def test_parse_meeting_renders_transcript() -> None:
    lines = [
        {"id": "a", "timestamp": "00:01:02.500", "text": "Hello", "speaker": {"id": 1}},
        {"id": "b", "timestamp": "75", "text": "Hi", "speaker": {"id": 3}},
        {"id": "c", "timestamp": "", "text": "Bye", "speaker": {"id": 2, "name": "Linus T"}},
    ]
    raw = {
        "id": "m1",
        "title": "Sync",
        "refined_transcript": "\n".join(json.dumps(x) for x in lines) + "\n",
        "speaker_map": SPEAKER_MAP,
        "summary": "(<@speaker:1>) sends quotes; <@speaker:3> approves; ask <@person3:n=Grace>",
    }
    meeting = parse_meeting(raw)
    assert meeting.transcript_text() == "[00:01:02] Ada: Hello\n[00:01:15] Speaker 3: Hi\nLinus T: Bye"
    assert meeting.summary == "(Ada) sends quotes; Speaker 3 approves; ask Grace"
    assert [line.entry_id for line in meeting.lines] == ["a", "b", "c"]


def test_reassign_lines_names_the_transcript_version(tmp_path: Path) -> None:
    from flowscribe.api.areas import Meetings

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"changed_entry_count": 1})

    meeting = parse_meeting(
        {"id": "m1", "refined_uploaded_at": "2026-12-01T10:00:00Z", "current_job_id": "j1"}
    )
    with rest(tmp_path, handler) as client:
        Meetings(client, Endpoints(client)).reassign_lines(meeting, ["a"], 2)
    assert seen[0].method == "PATCH" and seen[0].url.path == "/api/v1/meetings/m1/transcript-speakers"
    assert json.loads(seen[0].content) == {
        "expected_refined_uploaded_at": "2026-12-01T10:00:00Z",
        "current_job_id": "j1",
        "entry_ids": ["a"],
        "target_refined_speaker_id": 2,
    }


def test_pull_all_follows_cursors_and_stops_on_repeats(tmp_path: Path) -> None:
    pages = iter(
        [
            {"pull": [{"id": 1}], "next_cursor": "c1"},
            {"pull": [{"id": 2}], "next_cursor": "c2"},
            {"pull": [{"id": 3}], "next_cursor": None},
        ]
    )
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=next(pages))

    with rest(tmp_path, handler) as client:
        assert [i["id"] for i in pull_all(client, "/api/v1/meetings/sync", "meetings")] == [1, 2, 3]
    assert bodies[0] == {"meetings": []} and bodies[1]["cursor"] == "c1" and bodies[1]["meetings"] == []

    with rest(tmp_path, lambda r: httpx.Response(200, json={"pull": [], "next_cursor": "same"})) as client:
        assert pull_all(client, "/x", "meetings") == []

    # A server that ignores the cursor returns page one again: it is read once.
    page = {"pull": [{"id": 1}, {"id": 2}], "next_cursor": "next"}
    with rest(tmp_path, lambda r: httpx.Response(200, json=page)) as client:
        assert [i["id"] for i in pull_all(client, "/x", "meetings")] == [1, 2]

    def endless(request: httpx.Request) -> httpx.Response:
        endless.n = getattr(endless, "n", 0) + 1
        return httpx.Response(200, json={"pull": [{"id": endless.n}], "next_cursor": f"c{endless.n}"})

    with rest(tmp_path, endless) as client, pytest.raises(ProtocolError):
        pull_all(client, "/x", "meetings")


def test_guarded_endpoint_needs_confirm(tmp_path: Path) -> None:
    calls = []
    with rest(tmp_path, lambda r: calls.append(r) or httpx.Response(200, json={})) as client:
        api = Endpoints(client)
        with pytest.raises(ConfirmationRequired):
            api.switch_plan(plan="pro")
        assert calls == []
        api.switch_plan(plan="pro", confirm=True)
    assert json.loads(calls[0].content) == {"plan": "pro"}


def test_generated_methods_build_paths_and_queries(tmp_path: Path) -> None:
    seen = []
    with rest(tmp_path, lambda r: seen.append(r) or httpx.Response(200, json={"ok": 1})) as client:
        api = Endpoints(client)
        api.get_meeting_status("m-1", client_status="idle")
        api.create_folder(name="flowscribe-test-x", description="d")
    assert seen[0].url.path == "/api/v1/meetings/m-1/status" and seen[0].url.params["client_status"] == "idle"
    assert seen[1].method == "POST" and json.loads(seen[1].content) == {
        "name": "flowscribe-test-x",
        "description": "d",
    }


def test_meeting_upload_pipeline(tmp_path: Path) -> None:
    import hashlib
    import subprocess

    clip = tmp_path / "talk.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=1", str(clip)], check=True
    )
    transcript = "\n".join(
        json.dumps({"timestamp": "00:00", "text": f" line {i}", "speaker": {"id": i % 2 + 1}})
        for i in range(3)
    )
    calls: list[tuple[str, str]] = []
    state: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path, host = request.url.path, request.url.host
        calls.append((request.method, path))
        if path == "/api/v1/meetings/sync":
            meeting = json.loads(request.content)["meetings"][0]
            state["id"] = meeting["id"]
            assert meeting["title"] == "flowscribe-test-unit" and meeting["finalized"] is True
            return httpx.Response(200, json={"acked": [meeting["id"]], "rejected": []})
        if path.endswith("/refine/reset"):
            state["job"] = json.loads(request.content)["job_id"]
            return httpx.Response(200, json=None)
        if path.endswith("/upload-url"):
            body = json.loads(request.content)
            state["identity"], state["size"] = body["audio_snapshot_identity"], body["size_bytes"]
            assert body["job_id"] == state["job"] and body["content_type"] == "audio/ogg"
            return httpx.Response(
                200,
                json={
                    "url": "https://s3.test/bucket",
                    "fields": {"key": "k", "Content-Type": "audio/ogg"},
                    "expires_at": "x",
                },
            )
        if host == "s3.test" and path == "/bucket":
            assert b'name="key"' in request.content and "authorization" not in request.headers
            boundary = request.headers["content-type"].split("boundary=")[1].encode()
            part = next(p for p in request.content.split(b"--" + boundary) if b'name="file"' in p)
            state["uploaded"] = part.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0]
            return httpx.Response(204)
        if path.endswith("/status"):
            return httpx.Response(
                200,
                json={
                    "refine_status": "complete",
                    "summary": "S",
                    "refined_transcript": "https://s3.test/t.jsonl",
                    "speaker_map": SPEAKER_MAP,
                },
            )
        if host == "s3.test" and path == "/t.jsonl":
            return httpx.Response(200, text=transcript)
        if request.method == "DELETE":
            return httpx.Response(200, json=None)
        raise AssertionError(f"unexpected {request.method} {request.url}")

    from flowscribe.api.areas import Meetings

    with rest(tmp_path, handler) as client:
        meeting = Meetings(client, Endpoints(client)).upload(
            clip, title="flowscribe-test-unit", keep=False, poll_seconds=0
        )
    # Ogg streams get a random serial number, so the identity is checked against the bytes actually sent.
    assert state["identity"] == f"sha256:{hashlib.sha256(state['uploaded']).hexdigest()}:stop:1"
    assert state["size"] == len(state["uploaded"]) and state["uploaded"][:4] == b"OggS"
    assert meeting.summary == "S" and meeting.transcript_text(timestamps=False).splitlines() == [
        "Ada: line 0",
        "Linus: line 1",
        "Ada: line 2",
    ]
    assert calls[-1] == ("DELETE", f"/api/v1/meetings/{state['id']}")


def test_dictionary_add_and_remove_upsert_single_entries(tmp_path: Path) -> None:
    from flowscribe.api.areas import Dictionary

    store: list[dict] = [
        {
            "id": "e1",
            "word": "Contoso",
            "replacement": None,
            "is_snippet": False,
            "is_manual": True,
            "frequency_used": 3,
            "is_deleted": False,
            "team_dictionary_id": Dictionary.PERSONAL_TEAM_ID,
        }
    ]
    writes: list[list[dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=store)
        body = json.loads(request.content)
        writes.append(body)
        for entry in body:
            store[:] = [e for e in store if e["id"] != entry["id"]] + [entry]
        return httpx.Response(200, json=True)

    with rest(tmp_path, handler) as client:
        d = Dictionary(client, Endpoints(client))
        added = d.add("flowscribe-test-word")
        assert [e.word for e in d.list()] == ["Contoso", "flowscribe-test-word"]
        new = writes[0][0]
        required = {
            "id",
            "word",
            "is_manual",
            "created_at",
            "modified_at",
            "is_deleted",
            "frequency_used",
            "is_snippet",
            "team_dictionary_id",
        }
        assert required <= set(new) and len(writes[0]) == 1 and new["id"] == added.id
        d.add("flowscribe-test-word", replacement="FS")  # existing word: updated, not duplicated
        assert len(writes[1]) == 1 and writes[1][0]["id"] == added.id and writes[1][0]["replacement"] == "FS"
        assert d.remove("flowscribe-test-word") and writes[2][0]["is_deleted"] is True
        assert [e.word for e in d.list()] == ["Contoso"] and not d.remove("missing")
        with pytest.raises(ValueError):
            d.add("x", snippet=True)


@pytest.mark.parametrize(("area", "path"), [("notes", "/api/v1/notes/sync"), ("todos", "/api/v1/todos/sync")])
def test_note_and_todo_writes_need_the_server_to_ack(tmp_path: Path, area: str, path: str) -> None:
    from flowscribe.api.areas import Notes, Todos

    acked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        record = json.loads(request.content)[area][0]
        return httpx.Response(200, json={"acked": [record["id"]] if acked else [], "rejected": None})

    with rest(tmp_path, handler) as client:
        kind = Notes(client) if area == "notes" else Todos(client)
        with pytest.raises(ProtocolError, match="did not accept"):
            kind.create("flowscribe-test-x")
        acked.append("yes")
        record = kind.create("flowscribe-test-x")
        kind.delete(record)
