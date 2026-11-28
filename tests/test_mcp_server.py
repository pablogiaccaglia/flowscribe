"""The MCP server in-process, with flowscribe pointed at the fake services."""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path

import httpx
import pytest

import flowscribe.mcp_server as server
from flowscribe.client import Flow
from flowscribe.transport.grpc import GrpcTarget
from flowscribe.transport.rest import RestClient
from tests.fakes import FakeGrpcServer, fake_credentials

ACCOUNT = {
    "/api/v1/user/profile": {
        "user_id": "00000000-0000-0000-0000-0000000000bb",
        "first_name": "Ada",
        "last_name": "L",
        "email": "a@example.com",
    },
    "/api/v1/user/preferences": {"preferences": {"output_languages": ["en"], "auto_cleanup_level": "none"}},
    "/api/v1/dictionary/personal": [
        {"id": "d1", "word": "Contoso", "replacement": None, "is_snippet": False}
    ],
    "/llm/command_mode": {"content": "Formal text."},
    "/api/v1/meetings/sync": {
        "pull": [
            {
                "id": "m1",
                "title": "Weekly",
                "refined_transcript": json.dumps(
                    {"timestamp": "00:00:01", "text": "Hi", "speaker": {"id": 1}}
                ),
                "speaker_map": {},
            }
        ]
    },
}


def call(name: str, args: dict) -> dict:
    result = asyncio.run(server.mcp.call_tool(name, args))
    assert not result.is_error, result
    return json.loads(result.content[0].text)


@pytest.fixture
def fake_flow(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ACCOUNT[request.url.path])

    with FakeGrpcServer() as grpc_server:
        creds = fake_credentials(tmp_path)
        rest = RestClient(creds, base_url="https://api.test", transport=httpx.MockTransport(handler))
        server._flow = Flow(
            credentials=creds, rest=rest, grpc_target=GrpcTarget(grpc_server.address, secure=False)
        )
        yield server._flow
        server._flow = None


def test_tools_listed_and_nothing_guarded_exposed() -> None:
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert {
        "flow_transcribe_file",
        "flow_transcribe_status",
        "flow_polish",
        "flow_meeting_transcript",
    } <= names
    assert not any(word in n for n in names for word in ("payment", "plan", "referral", "erase", "delete"))


def test_transcription_job(fake_flow, tmp_path: Path) -> None:
    clip = tmp_path / "tone.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=f=440:d=2",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(clip),
        ],
        check=True,
    )
    job = call("flow_transcribe_file", {"path": str(clip)})
    for _ in range(100):
        status = call("flow_transcribe_status", {"job_id": job["job_id"]})
        if status["state"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert status["state"] == "done" and status["text_untrusted"].startswith("Heard ")


def test_relative_path_is_refused(fake_flow) -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match="absolute path"):
        asyncio.run(server.mcp.call_tool("flow_transcribe_file", {"path": "clip.wav"}))


def test_reads_mark_account_text_untrusted(fake_flow) -> None:
    assert call("flow_command", {"instruction": "formal", "text": "x"}) == {"text": "Formal text."}
    meeting = call("flow_meeting_transcript", {"meeting_id": "m1"})
    assert meeting["transcript_untrusted"] == "[00:00:01] Speaker 1: Hi"
    assert call("flow_dictionary_list", {})["entries"][0]["word_untrusted"] == "Contoso"
