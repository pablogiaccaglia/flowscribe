"""Live checks of the calls made outside the app's API client. Read-only or compute-only; nothing changes."""

from __future__ import annotations

import base64
import shutil
import subprocess
from pathlib import Path

import pytest

from flowscribe import Flow

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def flow():
    with Flow() as f:
        yield f


def test_memory_reads(flow: Flow) -> None:
    assert "onboarded" in flow.memory.onboarding()
    assert "entries" in flow.memory.tree()
    assert "runs" in flow.memory.runs()
    assert "matches" in flow.memory.grep("budget", limit=5)


@pytest.mark.parametrize("provider", ["zoom", "fireflies"])
def test_import_connection(flow: Flow, provider: str) -> None:
    assert "status" in flow.imports(provider).connection()


def test_refine_diagnostics(flow: Flow) -> None:
    meetings = flow.meetings.list()
    if not meetings:
        pytest.skip("the account has no meetings")
    assert "enabled" in flow.meetings.refine_diagnostics(meetings[0].id)


def test_suggestion_stream(flow: Flow) -> None:
    result = flow.text.apply_suggestion_stream(
        "concise", "we should meet tomorrow at nine to talk about the budget for the new project"
    )
    assert result.documents.get("draft")


def test_http_dictation(flow: Flow, tmp_path: Path) -> None:
    if not shutil.which("say"):
        pytest.skip("needs macOS `say`")
    clip = tmp_path / "c.aiff"
    subprocess.run(
        ["say", "-o", str(clip), "Please move the design review to Thursday afternoon."], check=True
    )
    out = flow.dictation.transcribe_http(clip)
    # One run in five on 1 Dec 2026 came back without the formatted text, so the raw text also counts.
    print("status:", out.get("status"))
    assert "thursday" in (out.get("llm_text") or out.get("asr_text") or "").lower(), out.get("status")


def test_free_form_transform(flow: Flow) -> None:
    text = "we should meet tomorrow at nine to talk about the budget for the new project"
    rewrite = flow.text.transform("Make this more formal", text)
    assert rewrite.documents.get("draft") and rewrite.documents["draft"] != text
    replace = flow.text.transform("Replace nine with ten", text, tools=["replace"])
    assert "ten" in replace.documents.get("draft", "")
    chat = flow.text.transform("What is this text about? Answer in one sentence.", text, tools=["chat"])
    assert chat.messages


def test_calls_that_compute_and_store_nothing(flow: Flow, tmp_path: Path) -> None:
    api = flow.api
    assert "content" in api.extract_proper_nouns(textbox_text="Meeting with the Rilemo team at Polimi")
    edited = api.extract_edited_words(potential_words="Rilemo Giaccaglia", candidates=[], source="user_edits")
    assert "words" in edited
    assert "prompt_block" in api.get_memory_context(context={})
    assert (
        api.resolve_shared_meeting_notes_batch(slugs=["flowscribe-test-none"], supports_name_chips=True)[
            "notes"
        ]
        == []
    )
    assert "automations" in api.sync_automations(body={})
    own = next(c for c in api.search_contacts()["contacts"] if c.get("isSelf"))
    assert api.get_contacts(contactIds=[own["id"]])["contacts"]
    meetings = flow.meetings.list()
    if meetings:
        assert "people" in api.search_meeting_people(meetings[0].id, query="a", limit=5)
        assert "items" in api.meeting_media_urls(meetings[0].id, ids=[])
    png = tmp_path / "words.png"
    font = "/System/Library/Fonts/Helvetica.ttc"
    if not (shutil.which("ffmpeg") and Path(font).exists()):
        pytest.skip("needs ffmpeg and the macOS Helvetica font for the OCR image")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=white:s=640x120",
            "-vf",
            f"drawtext=fontfile={font}:text='Flowscribe Rilemo':fontsize=40:x=20:y=40",
            "-frames:v",
            "1",
            str(png),
        ],
        check=True,
    )
    assert "content" in api.extract_proper_nouns_from_screen_capture(
        image=base64.b64encode(png.read_bytes()).decode()
    )


def test_voice_action_by_text(flow: Flow) -> None:
    answer = flow.voice_action(text="What is two plus two? Answer with a digit.")
    assert "4" in answer.text and answer.model and "done" in answer.frames
