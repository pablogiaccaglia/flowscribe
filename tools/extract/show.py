"""Print the source of methods in the installed app's main bundle, for reverse-engineering one endpoint.

    uv run python -m tools.extract.show polishText commandModeRoute
    uv run python -m tools.extract.show --callers polishText

The output goes to the terminal only. Do not paste it into the repository: the reference describes the
protocol in its own words.
"""

from __future__ import annotations

import argparse
import re
import sys

from flowscribe.appbundle import DesktopApp
from tools.extract.jsparse import balanced

_SECRETS = [(re.compile(r"eyJ[\w.-]{20,}"), "<jwt>"), (re.compile(r"client_[0-9A-Z]{26}"), "<client-id>")]


def scrub(text: str) -> str:
    for pattern, repl in _SECRETS:
        text = pattern.sub(repl, text)
    return text


def method_source(source: str, name: str) -> list[str]:
    out = []
    for m in re.finditer(rf"(?:static\s+)?(?:async\s+)?{re.escape(name)}\([^()]*\)\{{", source):
        try:
            out.append(source[m.start() : m.end() - 1] + balanced(source, m.end() - 1))
        except ValueError:
            out.append(source[m.start() : m.start() + 1500] + " …(unbalanced)")
    return out


def callers(source: str, name: str, width: int = 300) -> list[str]:
    return [
        source[max(0, m.start() - width) : m.end() + width]
        for m in re.finditer(rf"\.{re.escape(name)}\(", source)
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("names", nargs="+")
    ap.add_argument("--callers", action="store_true", help="show call sites instead of definitions")
    ap.add_argument("--max", type=int, default=4000, help="characters to print per match")
    args = ap.parse_args()
    source = DesktopApp.locate().main_bundle
    for name in args.names:
        found = callers(source, name) if args.callers else method_source(source, name)
        print(f"===== {name}: {len(found)} match(es)")
        for text in found[:4]:
            print(scrub(text[: args.max]))
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
