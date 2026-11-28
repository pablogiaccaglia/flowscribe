"""Locate webpack modules in a minified bundle and resolve names across them.

A webpack 5 production bundle stores each module as a method `12345(e,t,n){...}` in one large object.
Inside a module, `n(67890)` imports another module and `n.d(t,{A:()=>r})` declares the module's exports.
Protocol descriptors refer to types in other modules through such imports (for example `Xe.T`, export `T`
of the module imported as `Xe`), so resolving a reference means following those two steps.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from functools import cached_property

_MODULE_START = re.compile(r"(?<=[,{])(\d{2,7})\(e,t,n\)\{")


@dataclass
class Bundle:
    source: str
    _starts: list[int] = field(init=False, repr=False)
    _ids: list[str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._starts, self._ids = [], []
        for match in _MODULE_START.finditer(self.source):
            self._starts.append(match.start())
            self._ids.append(match.group(1))

    def module_at(self, pos: int) -> str | None:
        """Id of the module whose definition contains position `pos`."""
        i = bisect.bisect_right(self._starts, pos) - 1
        return self._ids[i] if i >= 0 else None

    @cached_property
    def _bodies(self) -> dict[str, tuple[int, int]]:
        """Span of each module. Modules sit back to back, so one ends where the next begins.

        Matching braces instead would need a full JavaScript lexer (regex literals and nested template
        strings break simple bracket counting), and the back-to-back rule is exact for webpack's module map.
        """
        spans: dict[str, tuple[int, int]] = {}
        ends = self._starts[1:] + [len(self.source)]
        for start, end, mid in zip(self._starts, ends, self._ids, strict=True):
            spans.setdefault(mid, (start, end))
        return spans

    def module_body(self, mid: str) -> str:
        start, end = self._bodies[mid]
        return self.source[start:end]

    def import_of(self, mid: str, local: str) -> str | None:
        """Module id that module `mid` imports under the local name `local`."""
        match = re.search(rf"(?<![\w$]){re.escape(local)}=n\((\d+)\)", self.module_body(mid))
        return match.group(1) if match else None

    def export_local(self, mid: str, export: str) -> str | None:
        """Local variable that module `mid` exports under `export`."""
        body = self.module_body(mid)
        match = re.search(rf"(?<![\w$]){re.escape(export)}:\(\)=>([\w$.]+)", body)
        return match.group(1) if match else None
