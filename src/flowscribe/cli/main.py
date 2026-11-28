"""The `flowscribe` command. The full command tree arrives in phase 11 (see program/STATUS.md)."""

from __future__ import annotations

import sys

from flowscribe import __version__


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["--version"], ["-V"]):
        print(f"flowscribe {__version__}")
        return 0
    print("flowscribe is under construction; see program/STATUS.md", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
