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
        with pytest.raises(ConfirmationRequired):
            meetings.set_summary_language("it", share_slug="abc")
        meetings.set_summary_language("it", share_slug="abc", confirm=True)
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


def test_multipart_part_size_is_the_servers_limit() -> None:
    # Wispr's server refuses parts over 5,242,880 bytes and S3 refuses smaller non-final parts.
    assert areas.MULTIPART_PART_BYTES == 5_242_880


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


def test_http_dictation_errors_never_carry_the_token(tmp_path: Path) -> None:
    from flowscribe.account.settings import DictationSettings
    from flowscribe.dictation import Dictation
    from flowscribe.errors import FlowError

    clip = tmp_path / "c.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=1", str(clip)], check=True
    )

    def echo(request: httpx.Request) -> httpx.Response:  # a validation answer that echoes the request back
        sent = json.loads(request.content)["request"]
        return httpx.Response(422, json={"detail": [{"loc": ["body"], "msg": "bad", "input": sent}]})

    with rest(tmp_path, Recorder(echo)) as client:
        token = client.credentials.token().value
        d = Dictation(client.credentials, client, settings=DictationSettings(user_id="u-1"))
        with pytest.raises(FlowError) as caught:
            d.transcribe_http(clip)
    assert token not in str(caught.value) and token not in json.dumps(caught.value.detail)
    assert "<token>" in json.dumps(caught.value.detail)


def test_http_dictation_retries_once_after_a_refused_sign_in(tmp_path: Path) -> None:
    from flowscribe.account.settings import DictationSettings
    from flowscribe.dictation import Dictation
    from flowscribe.errors import AuthError

    clip = tmp_path / "c.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=1", str(clip)], check=True
    )
    rec = Recorder(lambda r: httpx.Response(401, json={"detail": "expired"}))
    with rest(tmp_path, rec) as client:
        d = Dictation(client.credentials, client, settings=DictationSettings(user_id="u-1"))
        with pytest.raises(AuthError):
            d.transcribe_http(clip)
    assert len(rec.requests) == 2  # the app's token is never refreshed, so one retry and then the error


def test_http_dictation_without_ffmpeg_names_the_fix(tmp_path: Path, monkeypatch) -> None:
    from flowscribe import audio
    from flowscribe.dictation import Dictation
    from flowscribe.errors import FlowError

    monkeypatch.setattr(audio.shutil, "which", lambda name: None)
    with rest(tmp_path, Recorder()) as client:
        with pytest.raises(FlowError, match="ffmpeg is needed"):
            Dictation(client.credentials, client).transcribe_http(tmp_path / "missing.wav")


def test_send_report_is_a_multipart_form_with_or_without_audio(tmp_path: Path) -> None:
    rec = Recorder()
    clip = tmp_path / "a.ogg"
    clip.write_bytes(b"OggS")
    with rest(tmp_path, rec) as client:
        meetings = Meetings(client, Endpoints(client))
        meetings.send_report("m1", {"purpose": "feedback"}, confirm=True)
        meetings.send_report("m1", {"purpose": "feedback"}, audio=str(clip), confirm=True)
    for request in rec.requests:
        assert request.headers["content-type"].startswith("multipart/form-data")
        assert b'name="purpose"' in request.content
    assert b'filename="a.ogg"' in rec.requests[1].content


def test_a_truncated_web_token_in_an_error_is_scrubbed() -> None:
    from flowscribe.dictation import _without_token
    from flowscribe.errors import FlowError

    jwt = "eyJhbGciOiJSUzI1NiJ9." + "eyJzdWIiOiJ1In0" * 40 + ".c2lnbmF0dXJl"  # longer than any message cut
    cut = jwt[:200]  # what a 300-character error message would keep of it
    exc = FlowError(
        f"POST /llm/dictation: HTTP 422 ([{{'input': {{'access_token': '{cut}"[:300], detail={"t": cut}
    )
    clean = _without_token(exc, "another-token")
    assert "eyJ" not in str(clean) and "eyJ" not in str(clean.detail) and "<token>" in str(clean)
