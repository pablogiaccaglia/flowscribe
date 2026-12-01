"""Live check of the realtime voice-actions socket; run it by name: `uv run pytest -m live_voice tests/live`.

The app opens this socket only when the account's `instruct-mode-experiment` flag is on, so routine live runs
(`-m live`) leave it alone (Pablo, 1 Dec 2026). The check sends one typed question and offers no tools.
"""

from __future__ import annotations

import pytest

from flowscribe import Flow

pytestmark = pytest.mark.live_voice


def test_voice_action_by_text() -> None:
    with Flow() as flow:
        answer = flow.voice_action(text="What is two plus two? Answer with a digit.")
    assert "4" in answer.text and answer.model and "done" in answer.frames
