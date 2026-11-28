"""The `flowscribe` command.

Commands are grouped by area (`flowscribe <group> <verb>`); each group lives in its own module under
`flowscribe.cli` and registers itself here. Text results go to stdout, progress and errors to stderr.
"""

from __future__ import annotations

import argparse
import sys

from flowscribe import __version__
from flowscribe.cli import auth, groups, live, transcribe


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flowscribe",
        description="Unofficial client for Wispr Flow: transcribe files, use Wispr's text tools and read "
        "your account data. Not affiliated with Wispr.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"flowscribe {__version__}")
    parser.add_argument(
        "--source",
        choices=("auto", "flowscribe", "app"),
        default="auto",
        help="which sign-in to use: flowscribe's own, the desktop app's, or auto (default)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    transcribe.register(sub)
    live.register(sub)
    groups.register(sub)
    auth.register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
