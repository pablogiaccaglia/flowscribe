"""`flowscribe transcribe FILE...`: transcribe audio or video files through the dictation stream."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flowscribe.api.areas import Meeting
from flowscribe.auth import Credentials
from flowscribe.client import Flow
from flowscribe.dictation import EDITING, STYLES, Dictation, DictationOptions
from flowscribe.errors import FlowError


def meeting_markdown(meeting: Meeting, timestamps: bool = True) -> str:
    parts = [f"# {meeting.title}"]
    if meeting.summary:
        parts.append(f"## Summary\n\n{meeting.summary.strip()}")
    parts.append("## Transcript\n\n" + meeting.transcript_text(timestamps))
    return "\n\n".join(parts) + "\n"


def run_speakers(args: argparse.Namespace) -> int:
    """Transcribe through the meeting pipeline: speaker labels and a summary, one meeting per file."""
    status = 0
    with Flow(args.source) as flow:
        for path in args.files:
            try:
                print(f"{path.name}: uploading as a meeting", file=sys.stderr)
                meeting = flow.meetings.upload(
                    path,
                    title=getattr(args, "title", None) or path.stem,
                    keep=not args.no_keep,
                    multipart=getattr(args, "multipart", False),
                    on_status=lambda msg, n=path.name: print(f"  {n}: {msg}", file=sys.stderr),
                )
            except (FlowError, FileNotFoundError) as exc:
                print(f"error: {path.name}: {exc}", file=sys.stderr)
                status = 1
                continue
            if args.json:
                print(
                    json.dumps(
                        {
                            "file": str(path),
                            "meeting_id": meeting.id,
                            "kept": not args.no_keep,
                            "summary": meeting.summary,
                            "transcript": [vars(line) for line in meeting.lines],
                        },
                        ensure_ascii=False,
                    )
                )
                continue
            text = meeting_markdown(meeting)
            if args.stdout:
                sys.stdout.write(text)
                continue
            target = (args.out_dir or path.parent) / f"{path.stem}.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
            print(
                f"  wrote {target}" + ("" if args.no_keep else f" (meeting {meeting.id} kept in Wispr Flow)"),
                file=sys.stderr,
            )
    return status


def run_http(args: argparse.Namespace) -> int:
    """`transcribe --http`: one `/llm/dictation` call per file, written or printed like the default route."""
    status = 0
    with Flow(args.source) as flow:
        for path in args.files:
            if not path.is_file():
                print(f"error: no such file: {path}", file=sys.stderr)
                status = 1
                continue
            try:
                out = flow.dictation.transcribe_http(
                    path, DictationOptions(languages=args.lang, formatting=not args.raw)
                )
            except FlowError as exc:
                print(f"error: {path.name}: {exc}", file=sys.stderr)
                status = 1
                continue
            raw = (out.get("asr_text") or "").strip()
            text = (out.get("llm_text") or raw).strip()
            if args.json:
                print(json.dumps({"file": str(path), **out}, ensure_ascii=False))
            elif args.stdout:
                sys.stdout.write(text + "\n")
            else:
                target = (args.out_dir or path.parent) / f"{path.stem}.txt"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text + "\n")
                print(f"  wrote {target}", file=sys.stderr)
                if args.also_raw:
                    target.with_suffix(".raw.txt").write_text(raw + "\n")
                    print(f"  wrote {target.with_suffix('.raw.txt')}", file=sys.stderr)
    return status


def run(args: argparse.Namespace) -> int:
    if args.speakers:
        return run_speakers(args)
    if getattr(args, "http", False):
        return run_http(args)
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
    p.add_argument(
        "--speakers",
        action="store_true",
        help="use the notetaker's meeting pipeline: speaker labels and a summary, written as NAME.md "
        "(counts against the weekly meeting quota and creates a meeting in Wispr Flow)",
    )
    p.add_argument("--no-keep", action="store_true", help="with --speakers: delete the meeting afterwards")
    p.add_argument(
        "--multipart", action="store_true", help="with --speakers: upload in parts (long recordings)"
    )
    p.add_argument(
        "--http",
        action="store_true",
        help="one HTTP call per file (the app's fallback route; for short clips); "
        "--editing, --style, --word and --piece-seconds do not apply",
    )
    p.add_argument("--title", help="with --speakers: meeting title (default: the file name)")
    p.set_defaults(func=run)
