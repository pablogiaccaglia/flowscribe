"""Dictation against the fake transcription server: request contents, chunking, coverage, live sessions."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from flowscribe import audio
from flowscribe.account.settings import DictationSettings
from flowscribe.dictation import Dictation, DictationOptions, TextContext, language_ids
from flowscribe.proto import flow_api_pb2 as pb
from flowscribe.transport.grpc import GrpcTarget
from tests.fakes import FakeGrpcServer, FakeTranscriber, fake_credentials

SETTINGS = DictationSettings(
    user_id="00000000-0000-0000-0000-0000000000bb",
    first_name="Ada",
    languages=["en", "it"],
    cleanup_level="high",
    dictionary=["Contoso"],
    starred=["flowscribe"],
    replacements={"teh": "the"},
    snippets={"brb": "be right back"},
)


def dictation(tmp_path: Path, server: FakeGrpcServer) -> Dictation:
    return Dictation(
        fake_credentials(tmp_path), target=GrpcTarget(server.address, secure=False), settings=SETTINGS
    )


def test_language_codes() -> None:
    assert language_ids(["en", "it", "engb", "en-GB", "ITALIAN"]) == [
        pb.LANGUAGE_ENGLISH_US,
        pb.LANGUAGE_ITALIAN,
        pb.LANGUAGE_ENGLISH_UK,
    ]
    with pytest.raises(ValueError, match="unknown language"):
        language_ids(["klingon"])


def test_plan_pieces_cuts_in_longest_pause() -> None:
    pauses = [audio.Pause(130, 0.3), audio.Pause(170, 1.5), audio.Pause(230, 0.4), audio.Pause(400, 2.0)]
    assert audio.plan_pieces(500, pauses, 240) == [(0, 170), (170, 400), (400, 500)]
    assert audio.plan_pieces(100, [], 240) == [(0, 100)]
    assert audio.plan_pieces(500, [], 240) == [(0, 240), (240, 480), (480, 500)]


def test_init_carries_account_settings(tmp_path: Path) -> None:
    d = Dictation(fake_credentials(tmp_path), settings=SETTINGS)
    init = d.build_init(DictationOptions())
    assert list(init.preferences.language) == [pb.LANGUAGE_ENGLISH_US, pb.LANGUAGE_ITALIAN]
    assert init.preferences.style_config.editing_strength == pb.EDITING_STRENGTH_MEDIUM  # cleanup "high"
    assert list(init.preferences.vocabulary.dictionary_personal) == ["Contoso"]
    assert dict(init.preferences.replacements.snippets_personal) == {"brb": "be right back"}
    assert init.metadata.user_id == SETTINGS.user_id and init.metadata.client.name == "flowscribe"
    assert init.metadata.client.platform == pb.PLATFORM_API
    custom = d.build_init(
        DictationOptions(
            languages=["fr"], editing="verbatim", style="casual", use_dictionary=False, extra_words=["Zyx"]
        )
    )
    assert list(custom.preferences.language) == [pb.LANGUAGE_FRENCH]
    assert custom.preferences.style_config.override_style == pb.WRITING_STYLE_CASUAL
    assert list(custom.preferences.vocabulary.dictionary_personal) == ["Zyx"]


def test_context_is_sent_only_when_given(tmp_path: Path) -> None:
    d = Dictation(fake_credentials(tmp_path), settings=SETTINGS)
    assert d.build_context(DictationOptions()) is None
    ctx = d.build_context(
        DictationOptions(app_name="Mail", app_type="email", text=TextContext(before="Dear Ada,"))
    )
    assert ctx.app.type == pb.APP_TYPE_EMAIL and ctx.textbox.before_text == "Dear Ada,"


def test_transcribe_pcm_formatted_and_raw(tmp_path: Path) -> None:
    pcm = b"\0" * audio.BYTES_PER_SECOND * 3
    with FakeGrpcServer() as server:
        d = dictation(tmp_path, server)
        piece = d.transcribe_pcm(pcm)
        raw = d.transcribe_pcm(pcm, DictationOptions(formatting=False))
        reqs = server.servicer.requests
    assert piece.text == f"Heard {len(pcm)} bytes." and piece.status == "FORMATTED" and piece.covered
    assert raw.text == f"heard {len(pcm)} bytes" and raw.status == "RAW_TRANSCRIPT"
    assert reqs[0].HasField("init") and reqs[0].commit == pb.COMMIT_FALSE
    assert sum(1 for r in reqs if r.commit == pb.COMMIT_TRUE) == 2  # one final request per stream


def test_short_coverage_is_flagged(tmp_path: Path) -> None:
    # A server that only reports half of the audio as received.
    class HalfHearing(FakeTranscriber):
        def _answer(self, data, init, raw_only):
            yield from super()._answer(data[: len(data) // 2], init, raw_only)

    with FakeGrpcServer(HalfHearing()) as server:
        piece = dictation(tmp_path, server).transcribe_pcm(b"\0" * audio.BYTES_PER_SECOND * 20)
    assert not piece.covered


def _tone_file(path: Path) -> Path:
    """Ten seconds: tone, silence, tone, silence, tone (so pause detection has cuts to find)."""
    filt = (
        "sine=f=440:d=3[a];anullsrc=r=16000:cl=mono:d=1.5[b];sine=f=440:d=2[c];"
        "anullsrc=r=16000:cl=mono:d=1.5[d];sine=f=440:d=2[e];[a][b][c][d][e]concat=n=5:v=0:a=1"
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-filter_complex", filt, "-ar", "16000", "-ac", "1", str(path)],
        check=True,
    )
    return path


def test_transcribe_file_in_pieces(tmp_path: Path) -> None:
    clip = _tone_file(tmp_path / "tones.flac")
    with FakeGrpcServer() as server:
        progress = []
        transcript = dictation(tmp_path, server).transcribe_file(
            clip, max_piece=5, on_progress=lambda n, total, p: progress.append((n, total))
        )
    assert len(transcript.pieces) >= 2 and progress[-1][0] == progress[-1][1] == len(transcript.pieces)
    sent = sum(int(p.text.split()[1]) for p in transcript.pieces)  # "Heard N bytes."
    assert sent == int(transcript.duration * audio.BYTES_PER_SECOND) // 2 * 2
    assert all(p.end - p.start <= 5.0 + 1e-6 for p in transcript.pieces)
    assert not transcript.warnings


def test_live_session(tmp_path: Path) -> None:
    with FakeGrpcServer() as server:
        d = dictation(tmp_path, server)
        with d.live() as session:
            for _ in range(8):
                session.send(b"\1\0" * 4000)  # 0.25 s each, 2 s in total
        assert session.result is not None
        assert session.result.text == f"Heard {2 * audio.BYTES_PER_SECOND} bytes."
        manual = d.live()
        manual.start()
        manual.send(b"\0" * audio.BYTES_PER_SECOND)
        result = manual.finish()
    assert result.text == f"Heard {audio.BYTES_PER_SECOND} bytes." and result.sent_seconds == 1.0
