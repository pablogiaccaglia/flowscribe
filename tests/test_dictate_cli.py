"""`flowscribe dictate` with a fake microphone and a fake live session: no audio device and no network."""

from __future__ import annotations

import argparse
import array
import io
import sys
import threading
import time
import types

import pytest

from flowscribe.cli import live


class FakeSession:
    full = False

    def __init__(self) -> None:
        self.sent = b""
        self.aborted = self.finished = False

    def start(self) -> None:
        pass

    def send(self, pcm: bytes) -> None:
        self.sent += pcm

    def abort(self) -> None:
        self.aborted = True

    def finish(self):
        self.finished = True
        return types.SimpleNamespace(text="Hello there.")


def fake_microphone(monkeypatch, samples: list[int], *, fail: Exception | None = None) -> FakeSession:
    block = array.array("h", samples).tobytes()

    class Stream:
        """Delivers five blocks from its own thread, 20 ms apart, like a sound card while recording runs."""

        def __init__(self, callback, **kwargs) -> None:
            if fail is not None:
                raise fail
            self.callback = callback
            self.thread = threading.Thread(target=self.feed)

        def feed(self) -> None:
            for _ in range(5):
                time.sleep(0.02)
                self.callback(block, len(samples), None, None)

        def __enter__(self):
            self.thread.start()
            return self

        def __exit__(self, *exc) -> None:
            self.thread.join()

    module = types.SimpleNamespace(RawInputStream=Stream, query_devices=lambda kind: {"name": "Test Mic"})
    monkeypatch.setitem(sys.modules, "sounddevice", module)
    session = FakeSession()
    monkeypatch.setattr(live, "Credentials", lambda source: None)
    monkeypatch.setattr(live, "Dictation", lambda creds: types.SimpleNamespace(live=lambda options: session))
    # End of input at once, as in a shell without a terminal.
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    return session


def args(**kw) -> argparse.Namespace:
    return argparse.Namespace(source="auto", lang=None, raw=False, seconds=0.5, **kw)


def test_end_of_input_does_not_stop_and_speech_is_sent(monkeypatch, capsys) -> None:
    session = fake_microphone(monkeypatch, [0, 900, -1200, 300] * 400)
    assert live.dictate(args()) == 0
    out = capsys.readouterr()
    assert out.out.strip() == "Hello there." and "Recording from Test Mic (for 0.5 s)" in out.err
    assert session.finished and len(session.sent) == 5 * 1600 * 2


def test_silence_names_the_permission_and_sends_no_commit(monkeypatch, capsys) -> None:
    session = fake_microphone(monkeypatch, [0] * 1600)
    assert live.dictate(args()) == 1
    assert "Privacy & Security > Microphone" in capsys.readouterr().err
    assert session.aborted and not session.finished


@pytest.mark.parametrize(("seconds", "limit"), [(None, 240.0), (999.0, 240.0), (15.0, 15.0)])
def test_limit_never_exceeds_the_stream_maximum(seconds, limit) -> None:
    assert live.LiveSession.MAX_SECONDS == 240.0
    assert live.recording_limit(seconds) == limit


def test_a_sound_device_error_aborts_the_session(monkeypatch, capsys) -> None:
    session = fake_microphone(monkeypatch, [500] * 1600, fail=RuntimeError("no input device"))
    assert live.dictate(args()) == 1
    assert "could not be used: no input device" in capsys.readouterr().err and session.aborted


@pytest.mark.parametrize("value", ["0", "-5"])
def test_seconds_must_be_positive(value) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        live.positive_seconds(value)
