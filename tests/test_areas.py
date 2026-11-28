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
        "summary": "S",
    }
    meeting = parse_meeting(raw)
    assert meeting.transcript_text() == "[00:01:02] Ada: Hello\n[00:01:15] Speaker 3: Hi\nLinus T: Bye"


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

    def endless(request: httpx.Request) -> httpx.Response:
        endless.n = getattr(endless, "n", 0) + 1
        return httpx.Response(200, json={"pull": [], "next_cursor": f"c{endless.n}"})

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
