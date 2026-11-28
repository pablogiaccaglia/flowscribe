"""Live checks of the calls made outside the app's API client. Read-only or compute-only; nothing changes."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from flowscribe import Flow

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def flow():
    with Flow() as f:
        yield f


def test_memory_reads(flow: Flow) -> None:
    assert "onboarded" in flow.memory.onboarding()
    assert "entries" in flow.memory.tree()
    assert "runs" in flow.memory.runs()
    assert "matches" in flow.memory.grep("budget", limit=5)


@pytest.mark.parametrize("provider", ["zoom", "fireflies"])
def test_import_connection(flow: Flow, provider: str) -> None:
    assert "status" in flow.imports(provider).connection()


def test_refine_diagnostics(flow: Flow) -> None:
    meetings = flow.meetings.list()
    if not meetings:
        pytest.skip("the account has no meetings")
    assert "enabled" in flow.meetings.refine_diagnostics(meetings[0].id)


def test_suggestion_stream(flow: Flow) -> None:
    result = flow.text.apply_suggestion_stream(
        "concise", "we should meet tomorrow at nine to talk about the budget for the new project"
    )
    assert result.documents.get("draft")


def test_http_dictation(flow: Flow, tmp_path: Path) -> None:
    if not shutil.which("say"):
        pytest.skip("needs macOS `say`")
    clip = tmp_path / "c.aiff"
    subprocess.run(
        ["say", "-o", str(clip), "Please move the design review to Thursday afternoon."], check=True
    )
    out = flow.dictation.transcribe_http(clip)
    assert out.get("status") == "formatted" and "thursday" in (out.get("llm_text") or "").lower()
