"""Live write checks on the signed-in account. Run with `uv run pytest -m live_write tests/live_write`.

Every object these tests create is named `flowscribe-test-…` and is deleted before the test ends; the last
test checks that nothing is left (`flowscribe cleanup-tests` removes leftovers of an interrupted run). The
meeting test uses one unit of the account's weekly meeting quota.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from flowscribe import Flow

pytestmark = pytest.mark.live_write
PREFIX = "flowscribe-test-"


@pytest.fixture(scope="module")
def flow():
    with Flow() as f:
        yield f


def test_dictionary_round_trip(flow: Flow) -> None:
    word = f"{PREFIX}word-{uuid.uuid4().hex[:6]}"
    try:
        flow.dictionary.add(word)
        assert any(e.word == word for e in flow.dictionary.list())
        flow.dictionary.add(word, replacement="flowscribe test word")
        assert next(e.replacement for e in flow.dictionary.list() if e.word == word) == "flowscribe test word"
        flow.dictionary.add(word)  # a plain add keeps the replacement
        assert next(e.replacement for e in flow.dictionary.list() if e.word == word) == "flowscribe test word"
    finally:
        flow.dictionary.remove(word)
    assert not any(e.word == word for e in flow.dictionary.list())


def test_folder_round_trip_and_its_events(flow: Flow) -> None:
    async def scenario() -> list[str]:
        stream = flow.events()
        seen: list[str] = []

        async def collect() -> None:
            async for event in stream:
                seen.append(event["type"])
                if seen.count("folders.changed") >= 2:
                    return

        listener = asyncio.create_task(collect())
        await asyncio.sleep(3)  # let the subscription start
        created = await asyncio.to_thread(
            flow.api.create_folder, name=f"{PREFIX}folder", description="live test"
        )
        folder_id = created["folder"]["id"]
        await asyncio.to_thread(flow.api.rename_folder, folder_id, name=f"{PREFIX}folder-renamed")
        await asyncio.to_thread(flow.api.delete_folder, folder_id)
        try:
            await asyncio.wait_for(listener, timeout=30)
        finally:
            listener.cancel()
            await stream.aclose()
        return seen

    seen = asyncio.run(scenario())
    assert seen.count("folders.changed") >= 2
    left = [x for x in flow.folders.list()["folders"] if str(x.get("name", "")).startswith(PREFIX)]
    assert left == []


def two_voices(tmp_path: Path) -> Path:
    if not shutil.which("say"):
        pytest.skip("needs macOS `say`")
    parts = [
        ("Daniel", "Good morning. The quarterly budget for the project is twelve thousand euros."),
        ("Samantha", "Thanks. Let's spend most of it on the antenna array and keep two thousand for travel."),
    ]
    files = []
    for n, (voice, text) in enumerate(parts):
        out = tmp_path / f"part{n}.aiff"
        subprocess.run(["say", "-v", voice, "-o", str(out), text], check=True)
        files.append(out)
    clip = tmp_path / "talk.wav"
    inputs = [arg for f in files for arg in ("-i", str(f))]
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            *inputs,
            "-filter_complex",
            "concat=n=2:v=0:a=1",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(clip),
        ],
        check=True,
    )
    return clip


def test_meeting_upload_gives_two_speakers(flow: Flow, tmp_path: Path) -> None:
    meeting = flow.meetings.upload(two_voices(tmp_path), title=f"{PREFIX}meeting-upload", keep=False)
    assert len({line.speaker for line in meeting.lines}) == 2, meeting.transcript_text()
    assert "antenna" in meeting.transcript_text().lower()


def test_nothing_left_behind(flow: Flow) -> None:
    assert not [e.word for e in flow.dictionary.list() if e.word.startswith(PREFIX)]
    assert not [m.id for m in flow.meetings.list() if m.title.startswith(PREFIX)]
    assert not [x for x in flow.folders.list()["folders"] if str(x.get("name", "")).startswith(PREFIX)]


def test_multipart_upload_and_meeting_calls(flow: Flow, tmp_path: Path) -> None:
    clip = two_voices(tmp_path)
    seen: dict = {}

    def on_status(message: str) -> None:
        seen.setdefault("messages", []).append(message)

    meeting = flow.meetings.upload(
        clip, title=f"{PREFIX}multipart", keep=True, multipart=True, on_status=on_status
    )
    try:
        assert any("in parts" in m for m in seen["messages"])
        assert len({line.speaker for line in meeting.lines}) == 2, meeting.transcript_text()
        live = flow.meetings.live_transcript_upload_url(meeting.id, 64)
        assert isinstance(live, dict) and live
        link = flow.meetings.speaker_observations_upload_url(meeting.id, 64)
        assert isinstance(link, dict) and link
        assert "enabled" in flow.meetings.refine_diagnostics(meeting.id)
        try:
            seen["summary_language"] = flow.meetings.summary_language(meeting.id)
        except Exception as exc:  # recorded, not asserted: the server answered 404 on other meetings
            seen["summary_language"] = repr(exc)
        print("summary language:", str(seen["summary_language"])[:200])
    finally:
        flow.meetings.delete(meeting.id)
