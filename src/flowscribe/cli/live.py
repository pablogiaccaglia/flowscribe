"""`flowscribe dictate` (dictate from the microphone, streaming the audio while it is recorded) and
`flowscribe voice-action` (ask the realtime voice-actions assistant).

Needs the optional `mic` extra (`uv tool install 'flowscribe[mic] @ git+…'`), which brings sounddevice. The
audio is captured as 16 kHz mono 16-bit PCM, the format the dictation stream takes, and sent through a live
session as it arrives. One session holds at most four minutes, the length the stream accepts.

Recording stops when Enter is pressed, after `--seconds`, or at the four-minute limit. When standard input is
not a terminal (a script, or a shell without one), end of input does not stop the recording, so `--seconds`
or the limit ends it.
"""

from __future__ import annotations

import argparse
import array
import sys
import threading
from pathlib import Path

from flowscribe.auth import Credentials
from flowscribe.dictation import Dictation, DictationOptions, LiveSession
from flowscribe.errors import FlowError

# Peak sample value (of 32,767) below which the recording counts as silence. macOS delivers exact zeros when
# the terminal app lacks Microphone permission; 16 (about -66 dBFS) sits below any real room noise.
SILENCE_PEAK = 16
# A recording shorter than this (Enter pressed at once, for example) holds nothing to transcribe.
MIN_SECONDS = 0.3


def positive_seconds(value: str) -> float:
    """`--seconds` must be a number above zero."""
    seconds = float(value)
    if not seconds > 0:
        raise argparse.ArgumentTypeError("must be more than 0")
    return seconds


def recording_limit(seconds: float | None) -> float:
    """How long to record: `seconds` if given, never more than the stream's maximum."""
    return min(seconds or LiveSession.MAX_SECONDS, LiveSession.MAX_SECONDS)


def dictate(args: argparse.Namespace) -> int:
    try:
        import sounddevice
    except ImportError:
        print(
            "error: dictating from the microphone needs the `mic` extra: "
            "uv tool install 'flowscribe[mic] @ git+https://github.com/pablogiaccaglia/flowscribe'",
            file=sys.stderr,
        )
        return 1
    limit = recording_limit(args.seconds)
    dictation = Dictation(Credentials(args.source))
    session = dictation.live(DictationOptions(languages=args.lang, formatting=not args.raw))
    stop = threading.Event()
    errors: list[BaseException] = []
    level = {"peak": 0, "bytes": 0}

    def capture(indata, frames, time_info, status) -> None:  # called by sounddevice's audio thread
        if stop.is_set():
            return
        chunk = bytes(indata)
        samples = array.array("h", chunk)
        if samples:
            level["peak"] = max(level["peak"], max(samples), -min(samples))
        level["bytes"] += len(chunk)
        try:
            session.send(chunk)
            if session.full:
                stop.set()
        except FlowError as exc:
            errors.append(exc)
            stop.set()

    def wait_for_enter() -> None:
        if sys.stdin.readline():  # an empty string is end of input, not Enter
            stop.set()

    try:
        device = sounddevice.query_devices(kind="input")["name"]
        session.start()
        with sounddevice.RawInputStream(
            samplerate=16000, channels=1, dtype="int16", blocksize=1600, callback=capture
        ):
            how = f"for {limit:g} s" if args.seconds else f"at most {limit:g} s; press Enter to stop"
            print(f"Recording from {device} ({how}).", file=sys.stderr)
            threading.Thread(target=wait_for_enter, daemon=True).start()
            stop.wait(limit)
            stop.set()
        if errors:
            raise errors[0]
        seconds = level["bytes"] / 32000
        if seconds < MIN_SECONDS:
            session.abort()
            print(
                f"error: the recording stopped after {seconds:.1f} s; nothing to transcribe.", file=sys.stderr
            )
            return 1
        if level["peak"] < SILENCE_PEAK:
            session.abort()
            print(
                f"error: the microphone ({device}) delivered {seconds:.1f} s of silence. On macOS, allow the "
                "terminal app under System Settings > Privacy & Security > Microphone, then run again.",
                file=sys.stderr,
            )
            return 1
        piece = session.finish()
    except FlowError as exc:
        session.abort()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        session.abort()
        print("stopped; nothing was sent for transcription.", file=sys.stderr)
        return 130
    except Exception as exc:  # the sound library's own errors: no input device, device busy, ...
        session.abort()
        print(f"error: the microphone could not be used: {exc}", file=sys.stderr)
        return 1
    print(f"Captured {seconds:.1f} s.", file=sys.stderr)
    print(piece.text)
    return 0


def voice_action(args: argparse.Namespace) -> int:
    from flowscribe.voice_actions import ask

    if (args.text is None) == (args.audio is None):
        print("error: give a question, or --audio FILE", file=sys.stderr)
        return 2
    try:
        answer = ask(Credentials(args.source), text=args.text, audio_path=args.audio)
    except FlowError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"({answer.provider} {answer.model})", file=sys.stderr)
    if answer.transcript:
        print(f"heard: {answer.transcript}", file=sys.stderr)
    print(answer.text)
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("dictate", help="dictate from the microphone (needs the `mic` extra)")
    p.add_argument(
        "-l", "--lang", nargs="+", metavar="CODE", help="languages spoken (default: the account's)"
    )
    p.add_argument("--raw", action="store_true", help="skip Wispr's formatting pass")
    p.add_argument(
        "--seconds",
        type=positive_seconds,
        help="stop after this many seconds (default: Enter, or the 240 s limit)",
    )
    p.set_defaults(func=dictate)
    p = sub.add_parser(
        "voice-action", help="ask the realtime voice-actions assistant, typed or from an audio file"
    )
    p.add_argument("text", nargs="?", help="the question or request")
    p.add_argument("--audio", type=Path, metavar="FILE", help="ask with a recording")
    p.set_defaults(func=voice_action)
