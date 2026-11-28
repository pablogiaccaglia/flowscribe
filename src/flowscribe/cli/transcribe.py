"""`flowscribe transcribe FILE...`: transcribe audio or video files through the dictation stream."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flowscribe.auth import Credentials
from flowscribe.dictation import EDITING, STYLES, Dictation, DictationOptions
from flowscribe.errors import FlowError


def run(args: argparse.Namespace) -> int:
    dictation = Dictation(Credentials(args.source))
    options = DictationOptions(
        languages=args.lang,
        formatting=not args.raw,
        editing=args.editing,
        style=args.style,
        extra_words=args.word or [],
    )
    status = 0
    for path in args.files:
        if not path.is_file():
            print(f"error: no such file: {path}", file=sys.stderr)
            status = 1
            continue

        def progress(n: int, total: int, piece, name=path.name) -> None:
            print(
                f"  {name}: piece {n}/{total} ({piece.start:.0f}-{piece.end:.0f} s), "
                f"{len(piece.text.split())} words in {piece.elapsed:.1f} s",
                file=sys.stderr,
            )

        try:
            print(f"{path.name}: transcribing", file=sys.stderr)
            result = dictation.transcribe_file(
                path, options, max_piece=args.piece_seconds, on_progress=progress
            )
        except FlowError as exc:
            print(f"error: {path.name}: {exc}", file=sys.stderr)
            status = 1
            continue
        for warning in result.warnings:
            print(f"  warning: {warning}", file=sys.stderr)
        if args.json:
            print(
                json.dumps(
                    {
                        "file": str(path),
                        "duration_seconds": round(result.duration, 2),
                        "models": result.models,
                        "text": result.text,
                        "raw": result.raw,
                        "warnings": result.warnings,
                        "pieces": [
                            {
                                "start": p.start,
                                "end": p.end,
                                "text": p.text,
                                "raw": p.raw,
                                "status": p.status,
                                "model": p.model,
                            }
                            for p in result.pieces
                        ],
                    },
                    ensure_ascii=False,
                )
            )
            continue
        if args.stdout:
            sys.stdout.write(result.text + "\n")
            continue
        target = (args.out_dir or path.parent) / f"{path.stem}.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(result.text + "\n")
        print(f"  wrote {target}", file=sys.stderr)
        if args.also_raw:
            raw_target = target.with_suffix(".raw.txt")
            raw_target.write_text(result.raw + "\n")
            print(f"  wrote {raw_target}", file=sys.stderr)
    return status


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "transcribe",
        help="transcribe audio or video files",
        description="Transcribe files through Wispr Flow's dictation stream. Long files are "
        "cut at pauses into pieces of at most four minutes.",
    )
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument(
        "-l",
        "--lang",
        nargs="+",
        metavar="CODE",
        help="languages spoken, such as `it en` (default: the account's languages)",
    )
    p.add_argument("-o", "--out-dir", type=Path, help="write NAME.txt here (default: next to each file)")
    out = p.add_mutually_exclusive_group()
    out.add_argument("--stdout", action="store_true", help="print the text instead of writing a file")
    out.add_argument("--json", action="store_true", help="print one JSON object per file, with pieces")
    p.add_argument("--also-raw", action="store_true", help="also write NAME.raw.txt, before formatting")
    p.add_argument("--raw", action="store_true", help="skip Wispr's formatting pass")
    p.add_argument("--editing", choices=sorted(EDITING), help="how much Wispr may rewrite the speech")
    p.add_argument("--style", choices=sorted(STYLES), help="writing style for the formatter")
    p.add_argument("--word", action="append", metavar="WORD", help="extra vocabulary word (repeatable)")
    p.add_argument("--piece-seconds", type=float, default=240.0, help="longest piece sent in one stream")
    p.set_defaults(func=run)
