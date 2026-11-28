"""Live checks of the text services. They send short sample sentences and change nothing in the account."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from flowscribe.auth import Credentials
from flowscribe.text import TextTools
from flowscribe.transport.rest import RestClient

pytestmark = pytest.mark.live
SAMPLE = "i think we should meet tomorrow at nine to discuss the budget for the new project"


@pytest.fixture(scope="module")
def text() -> TextTools:
    return TextTools(RestClient(Credentials()))


def test_command(text: TextTools) -> None:
    assert "9" in text.command("make it formal", SAMPLE) or "nine" in text.command("make it formal", SAMPLE)


def test_route_command(text: TextTools) -> None:
    route = text.route_command("make it formal", SAMPLE)
    assert route.name and route.arguments


def test_polish_with_custom_instruction(text: TextTools) -> None:
    # The small model behind Polish treats custom toggles as hints: on 28 Nov it followed this one in 1 of 2
    # calls, so the check covers only what is reliable.
    result = text.polish(SAMPLE, instructions=["Translate into Italian"])
    assert result.status == "succeeded" and result.text


def test_instruct(text: TextTools) -> None:
    assert "domani" in text.instruct("translate the selection into Italian", selected=SAMPLE).lower()


def test_format_text(text: TextTools) -> None:
    out = text.format_text("ciao a tutti oggi parliamo del bilancio", language="it")
    assert out[:1].isupper()


def test_sensibility(text: TextTools) -> None:
    score = text.sensibility(SAMPLE)
    assert score is not None and 0 <= score <= 1


def test_suggestions_and_apply(text: TextTools) -> None:
    suggestions = text.suggestions(SAMPLE, 3)
    assert suggestions and all(s.id for s in suggestions)
    result = text.apply_suggestion("concise", SAMPLE)
    assert result.documents.get("draft")


def test_completion(text: TextTools) -> None:
    out = text.completion([{"role": "user", "content": "Reply with the single word: ok"}], max_tokens=20)
    assert "ok" in str(out.get("content", "")).lower()


def test_transcribe_wav(text: TextTools, tmp_path: Path) -> None:
    if not shutil.which("say"):
        pytest.skip("needs macOS `say`")
    aiff, wav = tmp_path / "c.aiff", tmp_path / "c.wav"
    subprocess.run(["say", "-o", str(aiff), "one two three four five"], check=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(aiff), "-ac", "1", "-ar", "16000", str(wav)], check=True
    )
    out = text.transcribe_wav(wav.read_bytes(), language="en")
    assert out.get("content") and out.get("detected_language") == "en"
