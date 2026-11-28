"""`flowscribe auth status | login | logout | backup-app-session`."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

from flowscribe.auth import Credentials, read_app_token
from flowscribe.auth.paths import app_support_dir, config_dir
from flowscribe.auth.store import delete_session, load_session, session_path
from flowscribe.errors import AuthError


def _describe(left: float | None) -> str:
    if left is None:
        return "no expiry in token"
    if left <= 0:
        return f"expired {int(-left // 60)} min ago"
    hours, rem = divmod(int(left), 3600)
    return f"valid for {hours} h {rem // 60} min"


def status(args: argparse.Namespace) -> int:
    rows = []
    own = load_session()
    if own:
        rows.append(
            {
                "source": "flowscribe",
                "provider": own.provider,
                "where": str(session_path()),
                "state": _describe(own.token.seconds_left()),
                "renews": "automatically, when a call needs it",
            }
        )
    else:
        rows.append({"source": "flowscribe", "state": "not signed in (run `flowscribe auth login`)"})
    try:
        app = read_app_token()
        rows.append(
            {
                "source": "app",
                "provider": app.provider,
                "where": str(app_support_dir() / "session.json"),
                "state": _describe(app.seconds_left()),
                "renews": "only by the Wispr Flow app",
            }
        )
    except AuthError as exc:
        rows.append({"source": "app", "state": str(exc)})
    in_use = Credentials(args.source).resolved_source()
    if args.json:
        print(json.dumps({"in_use": in_use, "sources": rows}, indent=1))
        return 0
    for row in rows:
        mark = "*" if row["source"] == in_use else " "
        details = ", ".join(f"{k} {v}" for k, v in row.items() if k not in ("source", "state"))
        print(f"{mark} {row['source']:<10} {row['state']}" + (f"  ({details})" if details else ""))
    print(f"\n* = the sign-in flowscribe uses now (source: {args.source})")
    return 0


def login(args: argparse.Namespace) -> int:
    from flowscribe.auth.login import login as run_login

    try:
        session = run_login(
            open_browser=not args.no_browser,
            timeout=args.timeout,
            announce=lambda m: print(m, file=sys.stderr),
        )
    except AuthError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    name = " ".join(x for x in (session.first_name, session.last_name) if x) or "your account"
    print(f"Signed in as {name} ({session.provider}); session saved to {session_path()}", file=sys.stderr)
    return 0


def logout(args: argparse.Namespace) -> int:
    removed = delete_session()
    print("flowscribe session removed" if removed else "no flowscribe session to remove", file=sys.stderr)
    print("The Wispr Flow app's own sign-in is untouched.", file=sys.stderr)
    return 0


def backup_app_session(args: argparse.Namespace) -> int:
    """Copy the app's session file to flowscribe's private folder, for recovery if the app is signed out."""
    src = app_support_dir() / "session.json"
    if not src.exists():
        print(f"error: {src} does not exist", file=sys.stderr)
        return 1
    folder = config_dir() / "backup"
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    dst = folder / f"app-session-{time.strftime('%Y%m%d-%H%M%S')}.json"
    shutil.copy2(src, dst)
    os.chmod(dst, 0o600)
    print(
        f"Copied the app's session to {dst}. To restore it: quit Wispr Flow, copy the file back to "
        f"{src}, then start the app.",
        file=sys.stderr,
    )
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("auth", help="sign-in status, login and logout")
    asub = p.add_subparsers(dest="auth_cmd", required=True)
    s = asub.add_parser("status", help="show which sign-in flowscribe uses and when it expires")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=status)
    lg = asub.add_parser("login", help="sign flowscribe in with its own session (device code in the browser)")
    lg.add_argument("--no-browser", action="store_true", help="print the sign-in link instead of opening it")
    lg.add_argument("--timeout", type=float, default=300.0, help="seconds to wait for the browser sign-in")
    lg.set_defaults(func=login)
    lo = asub.add_parser("logout", help="forget flowscribe's own session (the app stays signed in)")
    lo.set_defaults(func=logout)
    b = asub.add_parser("backup-app-session", help="copy the app's session file for recovery")
    b.set_defaults(func=backup_app_session)
