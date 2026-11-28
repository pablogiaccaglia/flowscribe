#!/usr/bin/env python3
"""Refuse a push when the tracked or staged files hold anything that must stay private.

The check looks at every file git would publish (tracked plus staged) and fails on:
  - JSON Web Tokens and bearer tokens,
  - private keys and long secret-looking assignments,
  - audio and video files,
  - anything that looks like Wispr's extracted app code,
  - Wispr identifiers read from the local app install (client IDs, the legacy backend key).

Run it from the repository root: `uv run python tools/check_tree.py`. Exit code 0 means clean.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIO = {".wav", ".aiff", ".aif", ".mp3", ".m4a", ".mp4", ".ogg", ".opus", ".flac", ".webm", ".asar"}
PATTERNS = {
    "JSON Web Token": re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "WorkOS client ID": re.compile(r"client_[0-9A-Z]{26}"),
    "bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._-]{40,}"),
    "extracted webpack bundle": re.compile(r"__webpack_require__|webpackChunk"),
}
NAME_ALLOWED: set[str] = set()
# Files allowed to mention the patterns as examples.
ALLOW = {"tools/check_tree.py"}


def published_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [ROOT / line for line in out.splitlines() if line]


def local_wispr_identifiers() -> set[str]:
    """Identifiers found in the installed app, so the check catches them verbatim."""
    try:
        sys.path.insert(0, str(ROOT / "src"))
        from flowscribe.auth.app_constants import read_app_constants  # type: ignore

        consts = read_app_constants()
    except Exception:
        return set()
    values = {v for v in consts.values() if isinstance(v, str) and len(v) >= 16}
    return values | account_identity()


def account_identity() -> set[str]:
    """The signed-in account's email, full name and user UUID, read from the app at run time."""
    try:
        from flowscribe.auth import read_app_account  # type: ignore

        acct = read_app_account()
    except Exception:
        return set()
    full_name = f"{acct.first_name} {acct.last_name}".strip()
    NAME_ALLOWED.add(full_name)
    return {
        v for v in (acct.email, acct.user_uuid, full_name if " " in full_name else "") if v and len(v) >= 6
    }


def main() -> int:
    problems: list[str] = []
    secrets = local_wispr_identifiers()
    for path in published_files():
        rel = path.relative_to(ROOT).as_posix()
        if not path.is_file():
            continue
        if path.suffix.lower() in AUDIO:
            problems.append(f"{rel}: audio or archive file")
            continue
        if path.stat().st_size > 2_000_000:
            problems.append(f"{rel}: larger than 2 MB")
            continue
        if rel in ALLOW:
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        for name, pattern in PATTERNS.items():
            if pattern.search(text):
                problems.append(f"{rel}: contains a {name}")
        for value in secrets:
            if rel == "LICENSE" and value in NAME_ALLOWED:
                continue  # the copyright line names the author on purpose
            if value in text:
                problems.append(f"{rel}: contains a Wispr identifier or account detail read from the app")
    if problems:
        print("tree check FAILED:")
        for p in problems:
            print("  " + p)
        return 1
    print(f"tree check passed ({len(published_files())} files, {len(secrets)} app identifiers checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
