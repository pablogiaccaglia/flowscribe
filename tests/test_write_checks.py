"""Every unguarded write method has a line in `tools/extract/write_checks.py`, the record of live tries."""

from __future__ import annotations

import inspect
import re

from flowscribe.api.endpoints import Endpoints
from tools.extract.write_checks import CHECKS


def unguarded_writes() -> list[str]:
    keys = []
    for name in sorted(dir(Endpoints)):
        if name.startswith("_"):
            continue
        first = (inspect.getdoc(getattr(Endpoints, name)) or "").splitlines()[0]
        m = re.match(r"`(\w+) (\S+)`( \(guarded\))?", first)
        if m and m.group(1) != "GET" and not m.group(3):
            keys.append(f"{m.group(1)} {m.group(2)}")
    return keys


def test_every_unguarded_write_is_recorded() -> None:
    keys = unguarded_writes()
    assert keys
    assert [k for k in keys if k not in CHECKS] == []
    assert [k for k in CHECKS if k not in keys] == []  # no stale entries after a regeneration
