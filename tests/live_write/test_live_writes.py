"""Live write checks on the signed-in account. Run with `uv run pytest -m live_write tests/live_write`.

Every object these tests create is named `flowscribe-test-…` and is deleted before the test ends; the last
test checks that nothing is left and that every other object is still there, and a teardown then runs
`flowscribe cleanup-tests` in case a failure left something. Two tests upload a test meeting and delete it
(deleted meetings did not count against the weekly quota when checked on 28 Nov). Notes and todos are deleted
the way the app deletes them, so each run leaves one deleted note and one deleted todo on the server, marked
`is_deleted`. Account-wide values (preferences, profile) are only written back unchanged.
"""

from __future__ import annotations

import argparse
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


def other_objects(flow: Flow) -> dict[str, set[str]]:
    """Ids of the objects that are not test objects, to check that the tests leave them alone."""
    skills = flow.api.list_skills() or {}
    return {
        "dictionary": {e.word for e in flow.dictionary.list() if not e.word.startswith(PREFIX)},
        "meetings": {m.id for m in flow.meetings.list() if not m.title.startswith(PREFIX)},
        "folders": {
            x["id"] for x in flow.folders.list()["folders"] if not str(x.get("name", "")).startswith(PREFIX)
        },
        "notes": {n["id"] for n in flow.notes.list() if not str(n.get("title") or "").startswith(PREFIX)},
        "todos": {t["id"] for t in flow.todos.list() if not str(t.get("title") or "").startswith(PREFIX)},
        "skills": {
            k["id"] for k in skills.get("skills") or [] if not str(k.get("name") or "").startswith(PREFIX)
        },
    }


@pytest.fixture(scope="module", autouse=True)
def baseline(flow):
    return other_objects(flow)


@pytest.fixture(scope="module", autouse=True)
def sweep(flow):
    """After the last test (which reports any leftover), remove whatever test object a failure left behind."""
    yield
    from flowscribe.cli.groups import cleanup_tests

    cleanup_tests(argparse.Namespace(source="auto", dry_run=False))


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

        # Folder membership, speaker reassignment and meeting chips on the same test meeting.
        folder_id = flow.api.create_folder(name=f"{PREFIX}meeting-folder", description="live test")["folder"][
            "id"
        ]
        try:
            added = flow.api.add_folder_meeting(folder_id, meeting_id=meeting.id)
            assert added.get("added") is True or added.get("slug"), added
            flow.api.remove_folder_meeting(folder_id, meeting.id)
        finally:
            flow.api.delete_folder(folder_id)
        first = meeting.lines[0]
        other = next(line.speaker_id for line in meeting.lines if line.speaker_id != first.speaker_id)
        moved = flow.meetings.reassign_lines(meeting, [first.entry_id], other)
        assert moved["changed_entry_count"] == 1 and moved["refined_uploaded_at"]
        try:
            chips = flow.api.create_meeting_post_meeting_chips(meeting.id)
            print("post-meeting chips:", sorted(chips) if isinstance(chips, dict) else chips)
        except Exception as exc:  # recorded, not asserted: the feature may be off for the account
            print("post-meeting chips:", repr(exc)[:200])
    finally:
        flow.meetings.delete(meeting.id)


def test_skill_round_trip(flow: Flow) -> None:
    skill_id = str(uuid.uuid4())
    name = f"{PREFIX}skill"

    def find() -> dict | None:
        return next(
            (k for k in (flow.api.list_skills() or {}).get("skills") or [] if k["id"] == skill_id), None
        )

    flow.api.create_skill(
        body={"id": skill_id, "name": name, "command": PREFIX + "skill", "instructions": "Reply with ok."}
    )
    try:
        assert find() and find()["name"] == name
        flow.api.update_skill(skill_id, body={"instructions": "Reply with yes."})
        assert find()["instructions"] == "Reply with yes."
    finally:
        flow.api.delete_skill(skill_id)
    assert find() is None


def test_note_and_todo_round_trips(flow: Flow) -> None:
    note = flow.notes.create(f"{PREFIX}note", "Written by the flowscribe live tests.")
    try:
        assert any(n["id"] == note["id"] for n in flow.notes.list())
    finally:
        flow.notes.delete(note)
    assert not any(n["id"] == note["id"] for n in flow.notes.list())
    todo = flow.todos.create(f"{PREFIX}todo")
    try:
        assert any(t["id"] == todo["id"] and t["status"] == "open" for t in flow.todos.list())
    finally:
        flow.todos.delete(todo)
    assert not any(t["id"] == todo["id"] for t in flow.todos.list())


def test_account_values_written_back_unchanged(flow: Flow) -> None:
    prefs = flow.account.preferences()
    flow.api.update_user_preferences(body={"preferences": prefs["preferences"]})
    assert flow.account.preferences()["preferences"] == prefs["preferences"]
    profile = flow.account.profile()
    flow.api.update_user_profile(
        body={"first_name": profile["first_name"], "last_name": profile["last_name"]}
    )
    assert flow.account.profile() == profile
    user_id = profile["user_id"]
    saved = flow.api.post_instruct_history_upload(
        body={"user_id": user_id, "instruct_chat_sessions": [], "instruct_history_records": []}
    )
    assert saved["num_rows_saved"] == 0
    assert flow.api.upload_user_voice_preferences(body={"voice_preferences": []})["num_rows_saved"] == 0


def test_nothing_left_behind(flow: Flow, baseline: dict[str, set[str]]) -> None:
    assert not [e.word for e in flow.dictionary.list() if e.word.startswith(PREFIX)]
    assert not [m.id for m in flow.meetings.list() if m.title.startswith(PREFIX)]
    assert not [x for x in flow.folders.list()["folders"] if str(x.get("name", "")).startswith(PREFIX)]
    assert not [n["id"] for n in flow.notes.list() if str(n.get("title") or "").startswith(PREFIX)]
    assert not [t["id"] for t in flow.todos.list() if str(t.get("title") or "").startswith(PREFIX)]
    skills = (flow.api.list_skills() or {}).get("skills") or []
    assert not [k["id"] for k in skills if str(k.get("name") or "").startswith(PREFIX)]
    # Every object that was there before the tests is still there (new ones may appear from the app itself).
    now = other_objects(flow)
    assert {kind: sorted(baseline[kind] - now[kind]) for kind in baseline} == {kind: [] for kind in baseline}
