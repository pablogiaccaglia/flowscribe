"""`flowscribe dictate`: dictate from the microphone, streaming the audio while it is recorded.

Needs the optional `mic` extra (`uv tool install 'flowscribe[mic] @ git+…'`), which brings sounddevice. The
audio is captured as 16 kHz mono 16-bit PCM, the format the dictation stream takes, and sent through a live
session as it arrives. One session holds at most four minutes, the length the stream accepts.
"""

from __future__ import annotations

import argparse
import sys
import threading

from flowscribe.auth import Credentials
from flowscribe.dictation import Dictation, DictationOptions, LiveSession
from flowscribe.errors import FlowError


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
    dictation = Dictation(Credentials(args.source))
    session = dictation.live(DictationOptions(languages=args.lang, formatting=not args.raw))
    stop = threading.Event()
    errors: list[BaseException] = []

    def capture(indata, frames, time_info, status) -> None:  # called by sounddevice's audio thread
        if stop.is_set():
            return
        try:
            session.send(bytes(indata))
            if session.full:
                stop.set()
        except FlowError as exc:
            errors.append(exc)
            stop.set()

    try:
        session.start()
        with sounddevice.RawInputStream(
            samplerate=16000, channels=1, dtype="int16", blocksize=1600, callback=capture
        ):
            print(
                f"Recording (at most {LiveSession.MAX_SECONDS:.0f} s). Press Enter to stop.", file=sys.stderr
            )
            waiter = threading.Thread(target=lambda: (sys.stdin.readline(), stop.set()), daemon=True)
            waiter.start()
            stop.wait(LiveSession.MAX_SECONDS + 5)  # the session itself stops at the limit
            stop.set()
        if errors:
            raise errors[0]
        piece = session.finish()
    except FlowError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(piece.text)
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("dictate", help="dictate from the microphone (needs the `mic` extra)")
    p.add_argument(
        "-l", "--lang", nargs="+", metavar="CODE", help="languages spoken (default: the account's)"
    )
    p.add_argument("--raw", action="store_true", help="skip Wispr's formatting pass")
    p.set_defaults(func=dictate)
