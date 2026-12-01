"""Every flowscribe method the REST catalogue names for hand-written calls exists."""

from __future__ import annotations

import re

from flowscribe.api.areas import Account, Dictionary, Meetings
from flowscribe.api.endpoints import Endpoints
from flowscribe.api.extra import MeetingImports, Memory
from flowscribe.client import Flow
from flowscribe.dictation import Dictation
from flowscribe.text import TextTools
from tools.extract.handwritten import BY_FUNCTION, BY_PATH

AREAS = {
    "account": Account,
    "dictionary": Dictionary,
    "meetings": Meetings,
    "api": Endpoints,
    "text": TextTools,
    "dictation": Dictation,
    "memory": Memory,
}


def test_named_methods_exist() -> None:
    text = " ".join([*BY_PATH.values(), *BY_FUNCTION.values()])
    imports = re.findall(r'`flow\.imports\("(\w+)"\)\.(\w+)', text)
    assert imports
    for provider, method in imports:
        assert provider in ("zoom", "fireflies") and hasattr(MeetingImports, method), method
    names = re.findall(r"`flow\.(\w+)(?:\.(\w+))?", text)
    assert names
    for area, method in names:
        if area == "imports":
            continue
        if not method:
            assert hasattr(Flow, area), area
            continue
        assert hasattr(AREAS[area], method), f"flow.{area}.{method}"
