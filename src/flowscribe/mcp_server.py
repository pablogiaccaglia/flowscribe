"""The `flowscribe-mcp` server for agents. The tools arrive in phase 11 (see program/STATUS.md)."""

from __future__ import annotations

import sys


def main() -> int:
    print("flowscribe-mcp is under construction; see program/STATUS.md", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
