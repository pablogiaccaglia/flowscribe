"""The calls made outside the app's API client (phase 14), against a mock HTTP transport."""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
from pathlib import Path

import httpx
import pytest

from flowscribe.api import areas
from flowscribe.api.areas import Account, Meetings
from flowscribe.api.endpoints import Endpoints
from flowscribe.api.extra import AccountExtras, MeetingImports, Memory
from flowscribe.errors import ConfirmationRequired
from flowscribe.text import TextTools
from flowscribe.transport.rest import RestClient
from tests.fakes import fake_credentials


class Recorder:
    """A mock transport that records each request and answers from a function or with `{}`."""

    def __init__(self, answer=None) -> None:
        self.requests: list[httpx.Request] = []
        self.answer = answer

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.answer:
            return self.answer(request)
        return httpx.Response(200, json={})

    def body(self, i: int = -1):
        return json.loads(self.requests[i].content)


def rest(tmp_path: Path, recorder: Recorder) -> RestClient:
    return RestClient(
        fake_credentials(tmp_path), base_url="https://api.test", transport=httpx.MockTransport(recorder)
    )


def test_meeting_imports(tmp_path: Path) -> None:
    rec = Recorder()
    with rest(tmp_path, rec) as client:
        ff, zoom = MeetingImports(client, "fireflies"), MeetingImports(client, "zoom")
        ff.connection()
        ff.connect(api_key="k")
        ff.catalog(20)
        zoom.catalog("2026-11-01T00:00:00Z")
        zoom.confirm_run({"meeting_ids": ["a"]})
        zoom.cancel_run("r1")
        with pytest.raises(ValueError):
            ff.connect()
        with pytest.raises(ValueError):
            MeetingImports(client, "teams")
    paths = [(r.method, r.url.path, dict(r.url.params)) for r in rec.requests]
    assert paths[0] == ("GET", "/api/v1/meeting-import/fireflies/connection", {})
    assert paths[1][:2] == ("POST", "/api/v1/meeting-import/fireflies/connect") and rec.body(1) == {
        "api_key": "k"
    }
    assert paths[2] == ("GET", "/api/v1/meeting-import/fireflies/catalog", {"skip": "20"})
    assert paths[3] == ("GET", "/api/v1/meeting-import/zoom/catalog", {"before": "2026-11-01T00:00:00Z"})
    assert (
        rec.body(4) == {"meeting_ids": ["a"]} and paths[5][1] == "/api/v1/meeting-import/zoom/runs/r1/cancel"
    )


def test_memory(tmp_path: Path) -> None:
    rec = Recorder()
    with rest(tmp_path, rec) as client:
        memory = Memory(client)
        memory.tree()
        memory.file("people/ada.md")
        memory.versions("people/ada.md", before=3)
        memory.grep("budget", limit=5)
        memory.commit("op-1", {"versions": {}}, [{"path": "x", "content": "y"}])
        with pytest.raises(ConfirmationRequired):
            memory.reset()
    assert [r.url.path for r in rec.requests][:2] == [
        "/api/v1/wispr-memory/tree",
        "/api/v1/wispr-memory/file",
    ]
    assert dict(rec.requests[2].url.params) == {"path": "people/ada.md", "before": "3"}
    assert rec.body(3) == {"query": "budget", "limit": 5}
    assert rec.body(4)["operation_id"] == "op-1" and len(rec.requests) == 5  # reset sent nothing


@pytest.mark.parametrize(
    "call",
    [
        lambda a: a.request_full_seat(),
        lambda a: a.consent_notice("claim", {}),
        lambda a: a.claim_trial_extension(),
        lambda a: a.complete_onboarding(),
        lambda a: a.gmail_send({"to": "x"}),
    ],
)
def test_guarded_account_calls_send_nothing_without_confirm(tmp_path: Path, call) -> None:
    rec = Recorder()
    with rest(tmp_path, rec) as client:
        with pytest.raises(ConfirmationRequired):
            call(AccountExtras(client))
    assert rec.requests == []


def test_trial_and_onboarding_queries(tmp_path: Path) -> None:
    rec = Recorder()
    with rest(tmp_path, rec) as client:
        account = Account(client, Endpoints(client))
        account.claim_trial_extension("v2", confirm=True)
        account.complete_onboarding(platform="desktop", confirm=True)
    assert dict(rec.requests[0].url.params) == {"variant": "v2"}
    assert dict(rec.requests[1].url.params) == {"platform": "desktop"}  # no advertising identifiers


def test_summary_language_and_upload_links(tmp_path: Path) -> None:
    rec = Recorder()
    with rest(tmp_path, rec) as client:
        meetings = Meetings(client, Endpoints(client))
        meetings.summary_language("m1")
        meetings.set_summary_language("it", share_slug="abc")
        meetings.live_transcript_upload_url("m1", 120)
        with pytest.raises(ValueError):
            meetings.summary_language()
        with pytest.raises(ConfirmationRequired):
            meetings.send_report("m1", {"purpose": "feedback"})
    get, put, link = rec.requests
    assert (
        get.url.path == "/api/v1/meetings/m1/summary-language"
        and get.url.params["supports_name_chips"] == "true"
    )
    assert put.method == "PUT" and put.url.path == "/api/v1/meetings/shared/abc/summary-language"
    assert json.loads(put.content) == {"language": "it"}
    assert json.loads(link.content) == {"content_type": "application/x-ndjson", "size_bytes": 120}


def test_multipart_upload_sends_checksums_and_etags(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(areas, "MULTIPART_PART_BYTES", 1000)
    audio = bytes(range(256)) * 10  # 2,560 bytes: three parts
    calls: dict = {"puts": []}

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/start"):
            return httpx.Response(200, json={"s3_upload_id": "up-1"})
        if path.endswith("/urls"):
            calls["urls"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "parts": [
                        {"number": p["number"], "url": f"https://s3.test/p{p['number']}", "expires_at": "x"}
                        for p in calls["urls"]["parts"]
                    ]
                },
            )
        if request.url.host == "s3.test":
            calls["puts"].append((request.headers["x-amz-checksum-sha256"], request.content))
            return httpx.Response(200, headers={"etag": f'"e{len(calls["puts"])}"'})
        if path.endswith("/complete"):
            calls["complete"] = json.loads(request.content)
            return httpx.Response(200, json={"outcome": "completed"})
        raise AssertionError(request.url)

    with rest(tmp_path, Recorder(answer)) as client:
        Meetings(client, Endpoints(client))._upload_multipart("m1", "job-1", audio, "sha256:x:stop:1")
    assert [p["size"] for p in calls["urls"]["parts"]] == [1000, 1000, 560]
    for checksum, chunk in calls["puts"]:
        assert checksum == base64.b64encode(hashlib.sha256(chunk).digest()).decode()
    assert b"".join(chunk for _, chunk in calls["puts"]) == audio
    assert calls["complete"]["parts"] == [
        {"number": 1, "etag": '"e1"'},
        {"number": 2, "etag": '"e2"'},
        {"number": 3, "etag": '"e3"'},
    ]
    assert calls["complete"]["s3_upload_id"] == "up-1" and calls["complete"]["size_bytes"] == len(audio)


def test_suggestion_stream_and_voice_profile(tmp_path: Path) -> None:
    result = {"steps": [{"kind": "rewrite", "documents": [{"name": "draft", "text": "Short."}]}]}
    sse = b"event: result\ndata: " + json.dumps(result).encode() + b"\n\n"

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/stream"):
            return httpx.Response(200, content=sse)
        return httpx.Response(200, json={"ok": 1})

    rec = Recorder(answer)
    with rest(tmp_path, rec) as client:
        text = TextTools(client)
        assert text.apply_suggestion_stream("concise", "long text", suggestions_count=0).documents == {
            "draft": "Short."
        }
        text.voice_profile(2000)
        with pytest.raises(ValueError):
            text.voice_profile(1000)
    body = rec.body(0)
    assert body["editable_content"][0]["content"] == "long text" and body["suggestions_count"] == 1
    assert dict(rec.requests[1].url.params) == {"word_count_milestone": "2000"}


def test_http_dictation_body(tmp_path: Path) -> None:
    from flowscribe.account.settings import DictationSettings
    from flowscribe.dictation import Dictation, DictationOptions

    clip = tmp_path / "c.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=1", str(clip)], check=True
    )
    rec = Recorder(lambda r: httpx.Response(200, json={"status": "formatted", "llm_text": "Hi."}))
    with rest(tmp_path, rec) as client:
        d = Dictation(client.credentials, client, settings=DictationSettings(user_id="u-1", languages=["it"]))
        assert d.transcribe_http(clip, DictationOptions(formatting=False))["llm_text"] == "Hi."
    request = rec.body()["request"]
    assert request["pipeline"] == ["transcribe", "align"] and request["language"] == ["it"]
    assert request["user"] == {"uuid": "u-1"} and base64.b64decode(request["audio"])[:4] == b"RIFF"
