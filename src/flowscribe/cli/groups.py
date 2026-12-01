"""The text, meetings, dictionary, account and api command groups."""

from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path
from typing import Any

from flowscribe.client import Flow
from flowscribe.errors import ConfirmationRequired, FlowError


def _flow(args: argparse.Namespace) -> Flow:
    return Flow(args.source)


def _emit(value: Any, as_json: bool) -> None:
    if as_json or not isinstance(value, str):
        print(json.dumps(value, indent=1, ensure_ascii=False, default=str))
    else:
        print(value)


def _read_text(value: str | None) -> str:
    """The text argument, or standard input when it is `-` or missing."""
    if value in (None, "-"):
        data = sys.stdin.read()
        if not data.strip():
            raise SystemExit("error: give the text as an argument or on standard input")
        return data
    return value


def _guard(fn):
    def run(args: argparse.Namespace) -> int:
        try:
            return fn(args) or 0
        except ConfirmationRequired as exc:
            print(f"error: {exc} On the command line, add --yes.", file=sys.stderr)
            return 1
        except FlowError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    return run


# Text -------------------------------------------------------------------------------------------------


@_guard
def polish(args):
    result = _flow(args).text.polish(_read_text(args.text), instructions=args.instruction or None)
    _emit({"text": result.text, "status": result.status} if args.json else result.text, args.json)


@_guard
def command(args):
    _emit(_flow(args).text.command(args.instruction, _read_text(args.text)), args.json)


@_guard
def instruct(args):
    selected = _read_text(args.text) if args.text is not None else None
    _emit(_flow(args).text.instruct(args.instruction, selected=selected), args.json)


# Meetings, dictionary, account ------------------------------------------------------------------------


@_guard
def meetings_list(args):
    meetings = _flow(args).meetings.list()
    if args.json:
        _emit(
            [
                {"id": m.id, "title": m.title, "created_at": m.created_at, "lines": len(m.lines)}
                for m in meetings
            ],
            True,
        )
        return
    for m in meetings:
        print(f"{m.id}  {m.created_at[:16]:16}  {len(m.lines):4} lines  {m.title or '(untitled)'}")


@_guard
def meetings_show(args):
    m = _flow(args).meetings.get(args.meeting_id)
    if args.json:
        _emit(
            {
                "id": m.id,
                "title": m.title,
                "summary": m.summary,
                "notes": m.notes,
                "transcript": [vars(line) for line in m.lines],
            },
            True,
        )
        return
    print(f"# {m.title or '(untitled)'}\n")
    if m.summary and not args.transcript_only:
        print(f"## Summary\n\n{m.summary}\n")
    if not args.summary_only:
        print("## Transcript\n")
        print(m.transcript_text(timestamps=not args.no_timestamps))


def meetings_upload(args):
    from flowscribe.cli.transcribe import run_speakers

    return run_speakers(args)


@_guard
def memory(args):
    m = _flow(args).memory
    calls = {
        "tree": lambda: m.tree(),
        "file": lambda: m.file(args.path),
        "runs": lambda: m.runs(),
        "grep": lambda: m.grep(args.query, limit=args.limit),
        "status": lambda: m.onboarding(),
    }
    _emit(calls[args.memory_cmd](), True)


@_guard
def imports(args):
    i = _flow(args).imports(args.provider)
    _emit(i.connection() if args.imports_cmd == "status" else i.catalog(args.cursor), True)


@_guard
def meetings_quota(args):
    _emit(_flow(args).meetings.quota(), True)


@_guard
def dictionary_list(args):
    entries = _flow(args).dictionary.list()
    if args.json:
        _emit([vars(e) | {"raw": None} for e in entries], True)
        return
    for e in entries:
        extra = f" -> {e.replacement}" if e.replacement else ""
        print(f"{e.word}{extra}{'  (snippet)' if e.is_snippet else ''}")


@_guard
def dictionary_add(args):
    entry = _flow(args).dictionary.add(args.word, replacement=args.replacement, snippet=args.snippet)
    print(f"added {entry.word}" + (f" -> {entry.replacement}" if entry.replacement else ""), file=sys.stderr)


@_guard
def dictionary_remove(args):
    removed = _flow(args).dictionary.remove(args.word)
    print(f"removed {args.word}" if removed else f"{args.word} is not in the dictionary", file=sys.stderr)
    return 0 if removed else 1


@_guard
def cleanup_tests(args):
    """Remove objects the live tests create (`flowscribe-test-*`): dictionary words, meetings, folders,
    notes, todos and skills."""
    f = _flow(args)
    words = [e for e in f.dictionary.list() if e.word.startswith("flowscribe-test-")]
    meetings = [m for m in f.meetings.list() if m.title.startswith("flowscribe-test-")]
    for e in words:
        print(f"{'would remove' if args.dry_run else 'removing'} dictionary word {e.word}", file=sys.stderr)
        if not args.dry_run:
            f.dictionary.remove(e.word)
    for m in meetings:
        print(f"{'would delete' if args.dry_run else 'deleting'} meeting {m.id} ({m.title})", file=sys.stderr)
        if not args.dry_run:
            f.meetings.delete(m.id)
    folders = [
        x
        for x in (f.folders.list() or {}).get("folders", [])
        if str(x.get("name", "")).startswith("flowscribe-test-")
    ]
    for x in folders:
        print(
            f"{'would delete' if args.dry_run else 'deleting'} folder {x['id']} ({x['name']})",
            file=sys.stderr,
        )
        if not args.dry_run:
            f.api.delete_folder(x["id"])
    notes = [n for n in f.notes.list() if str(n.get("title") or "").startswith("flowscribe-test-")]
    todos = [t for t in f.todos.list() if str(t.get("title") or "").startswith("flowscribe-test-")]
    skills = [
        k
        for k in (f.api.list_skills() or {}).get("skills") or []
        if str(k.get("name") or "").startswith("flowscribe-test-")
    ]
    verb = "would delete" if args.dry_run else "deleting"
    for n in notes:
        print(f"{verb} note {n['id']} ({n.get('title')})", file=sys.stderr)
        if not args.dry_run:
            f.notes.delete(n)
    for t in todos:
        print(f"{verb} todo {t['id']} ({t.get('title')})", file=sys.stderr)
        if not args.dry_run:
            f.todos.delete(t)
    for k in skills:
        print(f"{verb} skill {k['id']} ({k.get('name')})", file=sys.stderr)
        if not args.dry_run:
            f.api.delete_skill(k["id"])
    if not (words or meetings or folders or notes or todos or skills):
        print("nothing to clean up", file=sys.stderr)


@_guard
def events(args):
    """Print account change events as JSON lines until interrupted."""
    import asyncio

    from flowscribe.auth import Credentials
    from flowscribe.events import account_events

    async def run() -> None:
        stream = account_events(
            Credentials(args.source), since=args.since, include_heartbeats=args.heartbeats
        )
        async for event in stream:
            if not args.type or event.get("type") in args.type:
                print(json.dumps(event, ensure_ascii=False), flush=True)

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    return 0


@_guard
def account(args):
    f = _flow(args)
    profile = f.account.profile()
    token = f.credentials.token()
    out = {
        "name": " ".join(x for x in (profile.get("first_name"), profile.get("last_name")) if x),
        "email": profile.get("email"),
        "sign_in": token.source,
        "meeting_quota": f.meetings.quota(),
    }
    _emit(out, True)


# Generic access to every endpoint --------------------------------------------------------------------


def _parse_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


@_guard
def api(args):
    from flowscribe.api.endpoints import Endpoints

    methods = {n: getattr(Endpoints, n) for n in dir(Endpoints) if not n.startswith("_")}
    if args.method in (None, "list"):
        for name, fn in sorted(methods.items()):
            first = (inspect.getdoc(fn) or "").splitlines()[0]
            print(f"{name:48} {first}")
        return
    if args.method not in methods:
        raise FlowError(f"unknown endpoint method {args.method!r}; `flowscribe api list` shows them all")
    if args.help_method:
        print(
            f"{args.method}{inspect.signature(methods[args.method])}\n\n{inspect.getdoc(methods[args.method])}"
        )
        return
    positional = [a for a in args.args if "=" not in a]
    keywords = dict(a.split("=", 1) for a in args.args if "=" in a)
    kwargs = {k: _parse_value(v) for k, v in keywords.items()}
    if args.yes:
        if "confirm" not in inspect.signature(methods[args.method]).parameters:
            raise FlowError(f"{args.method} is not a guarded call; --yes is only for guarded calls")
        kwargs["confirm"] = True
    result = getattr(_flow(args).api, args.method)(*positional, **kwargs)
    _emit(result, True)


def register(sub: argparse._SubParsersAction) -> None:
    def add(name: str, func, help_text: str, **kw) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text, **kw)
        p.add_argument("--json", action="store_true", help="print JSON")
        p.set_defaults(func=func)
        return p

    p = add("polish", polish, "rewrite text with Wispr's Polish")
    p.add_argument("text", nargs="?", help="the text (default: standard input)")
    p.add_argument("-i", "--instruction", action="append", help="extra instruction toggle (repeatable)")
    p = add("command", command, "apply an instruction such as 'make it formal' to text")
    p.add_argument("instruction")
    p.add_argument("text", nargs="?", help="the text (default: standard input)")
    p = add("instruct", instruct, "run a free instruction, optionally on text")
    p.add_argument("instruction")
    p.add_argument("text", nargs="?", help="selected text (optional; `-` reads standard input)")

    m = sub.add_parser("meetings", help="the notetaker's meetings")
    msub = m.add_subparsers(dest="meetings_cmd", required=True)
    p = msub.add_parser("list", help="list meetings")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=meetings_list)
    p = msub.add_parser("show", help="print a meeting's summary and transcript")
    p.add_argument("meeting_id")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-timestamps", action="store_true")
    p.add_argument("--summary-only", action="store_true")
    p.add_argument("--transcript-only", action="store_true")
    p.set_defaults(func=meetings_show)
    p = msub.add_parser("upload", help="transcribe a recording as a meeting (speaker labels, summary)")
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--title", help="meeting title (default: the file name)")
    p.add_argument("--no-keep", action="store_true", help="delete the meeting once the transcript is read")
    p.add_argument(
        "--multipart", action="store_true", help="upload in parts, as the app does for long recordings"
    )
    p.add_argument("-o", "--out-dir", type=Path, help="write NAME.md here")
    p.add_argument("--stdout", action="store_true", help="print instead of writing NAME.md")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=meetings_upload)
    p = msub.add_parser("quota", help="the weekly meeting quota")
    p.set_defaults(func=meetings_quota)

    mem = sub.add_parser("memory", help="Wispr Memory: what the assistant has learned (read only)")
    memsub = mem.add_subparsers(dest="memory_cmd", required=True)
    for name, help_text in (
        ("status", "onboarding and curator state"),
        ("tree", "the memory files"),
        ("runs", "the learning runs"),
    ):
        p = memsub.add_parser(name, help=help_text)
        p.set_defaults(func=memory)
    p = memsub.add_parser("file", help="one memory file")
    p.add_argument("path")
    p.set_defaults(func=memory)
    p = memsub.add_parser("grep", help="search the memory files")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=memory)

    imp = sub.add_parser("imports", help="meeting imports from Zoom or Fireflies (status and catalog)")
    imp.add_argument("provider", choices=("zoom", "fireflies"))
    impsub = imp.add_subparsers(dest="imports_cmd", required=True)
    impsub.add_parser("status", help="whether the provider is connected").set_defaults(func=imports)
    p = impsub.add_parser("catalog", help="meetings that can be imported")
    p.add_argument("--cursor", help="next page (Fireflies: skip count; Zoom: a timestamp)")
    p.set_defaults(func=imports)

    d = sub.add_parser("dictionary", help="the personal dictionary")
    dsub = d.add_subparsers(dest="dictionary_cmd", required=True)
    p = dsub.add_parser("list", help="list words, replacements and snippets")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=dictionary_list)

    p = dsub.add_parser("add", help="add a word, a replacement or a snippet")
    p.add_argument("word")
    p.add_argument("--replacement", help="write this instead whenever the word is heard")
    p.add_argument("--snippet", action="store_true", help="the word is a spoken shortcut for --replacement")
    p.set_defaults(func=dictionary_add)
    p = dsub.add_parser("remove", help="remove a word")
    p.add_argument("word")
    p.set_defaults(func=dictionary_remove)

    add("account", account, "who is signed in, how, and the meeting quota")
    p = sub.add_parser(
        "cleanup-tests",
        help="remove flowscribe-test-* words, meetings, folders, notes, todos and skills left by live tests",
    )
    p.add_argument("--dry-run", action="store_true", help="only list what would be removed")
    p.set_defaults(func=cleanup_tests)

    p = sub.add_parser("events", help="print account change events (notes, meetings, folders, ...) live")
    p.add_argument("--since", type=int, help="replay events after this sequence number")
    p.add_argument("--type", action="append", help="only this event type, such as notes.changed (repeatable)")
    p.add_argument("--heartbeats", action="store_true", help="also print the server's heartbeats")
    p.set_defaults(func=events)

    p = sub.add_parser(
        "api",
        help="call any endpoint method by name (`flowscribe api list` shows them)",
        description="Call one generated endpoint method. Positional arguments are path "
        "parameters; key=value arguments are query or body fields (values are "
        "parsed as JSON when they can be).",
    )
    p.add_argument("method", nargs="?", help="method name, or `list`")
    p.add_argument("args", nargs="*", help="path parameters, then key=value fields")
    p.add_argument("--yes", action="store_true", help="confirm a guarded call (money, plan, erasure, ...)")
    p.add_argument("--help-method", action="store_true", help="show the method's signature and docs")
    p.set_defaults(func=api)
