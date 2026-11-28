"""A parser for the small subset of minified JavaScript that protobuf-ts descriptors use.

protobuf-ts compiles each message to `new class extends X{constructor(){super("pkg.Name",[...fields])}}`.
The field list is a JavaScript array of object literals such as
`{no:2,name:"platform",kind:"enum",T:()=>["flow_api.v1.Platform",Ie,"PLATFORM_"],opt:!0}`.
This module turns such a literal into Python values. Identifiers become `Ref` objects, arrow functions
`()=>expr` become `Thunk(expr)`, and `!0` and `!1` become booleans. Nothing else from JavaScript is
supported, and the parser raises `ValueError` on anything outside the subset.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Ref:
    """An identifier or member expression such as `Ie` or `Xe.T`."""

    name: str


@dataclass(frozen=True)
class Thunk:
    """`()=>value`, as protobuf-ts uses for lazily resolved types."""

    value: object


_TOKEN = re.compile(
    r"""\s*(?:
        (?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
      | (?P<num>-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)
      | (?P<bang>![01])
      | (?P<arrow>\(\)=>)
      | (?P<id>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)
      | (?P<punct>[\[\]{}:,])
    )""",
    re.VERBOSE,
)


def _unquote(raw: str) -> str:
    body = raw[1:-1]
    return bytes(body, "utf-8").decode("unicode_escape") if "\\" in body else body


class _Parser:
    def __init__(self, text: str) -> None:
        self.tokens: list[tuple[str, str]] = []
        pos = 0
        text = text.strip()
        while pos < len(text):
            match = _TOKEN.match(text, pos)
            if not match or match.end() == pos:
                raise ValueError(f"unsupported JavaScript at {pos}: {text[pos : pos + 40]!r}")
            kind = match.lastgroup or ""
            self.tokens.append((kind, match.group(kind)))
            pos = match.end()
        self.i = 0

    def peek(self) -> tuple[str, str]:
        return self.tokens[self.i] if self.i < len(self.tokens) else ("eof", "")

    def take(self, value: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if value is not None and tok[1] != value:
            raise ValueError(f"expected {value!r}, found {tok[1]!r}")
        self.i += 1
        return tok

    def value(self) -> object:
        kind, text = self.peek()
        if text == "[":
            self.take("[")
            items = []
            while self.peek()[1] != "]":
                items.append(self.value())
                if self.peek()[1] == ",":
                    self.take(",")
            self.take("]")
            return items
        if text == "{":
            self.take("{")
            obj: dict[str, object] = {}
            while self.peek()[1] != "}":
                k_kind, key = self.take()
                key = _unquote(key) if k_kind == "str" else key
                self.take(":")
                obj[key] = self.value()
                if self.peek()[1] == ",":
                    self.take(",")
            self.take("}")
            return obj
        self.take()
        if kind == "str":
            return _unquote(text)
        if kind == "num":
            return float(text) if any(c in text for c in ".e") else int(text)
        if kind == "bang":
            return text == "!0"
        if kind == "arrow":
            return Thunk(self.value())
        if kind == "id":
            return {"true": True, "false": False, "null": None, "void": None}.get(text, Ref(text))
        raise ValueError(f"unexpected token {text!r}")


def parse_literal(text: str) -> object:
    """Parse one JavaScript literal (array, object, string, number, identifier, thunk)."""
    parser = _Parser(text)
    result = parser.value()
    if parser.peek()[0] != "eof":
        raise ValueError(f"trailing input after literal: {parser.peek()[1]!r}")
    return result


def balanced(source: str, start: int) -> str:
    """The bracketed expression that opens at `source[start]`, skipping brackets inside strings."""
    pairs = {"[": "]", "{": "}", "(": ")"}
    opener = source[start]
    if opener not in pairs:
        raise ValueError(f"no bracket at {start}")
    depth, i, quote = 0, start, ""
    while i < len(source):
        ch = source[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        elif ch in "[{(":
            depth += 1
        elif ch in "]})":
            depth -= 1
            if depth == 0:
                return source[start : i + 1]
        i += 1
    raise ValueError(f"unbalanced bracket opened at {start}")
