"""Live dictation checks on the signed-in account. Run with `uv run pytest -m live tests/live`.

The clips are synthesised with macOS `say`, so the expected words are known. The history check re-sends
the audio of recent dictations stored by the desktop app and compares the result with the text the app
saved for the same audio; it is skipped where the app or its history is absent. Nothing is written to the
account.
"""

from __future__ import annotations

import difflib
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from flowscribe.auth import Credentials
from flowscribe.auth.paths import app_support_dir
from flowscribe.dictation import Dictation, DictationOptions

pytestmark = pytest.mark.live


def words(text: str) -> list[str]:
    return re.sub(r"[^\w ]", " ", (text or "").lower()).split()


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, words(a), words(b), autojunk=False).ratio()


def say(tmp_path: Path, text: str, voice: str | None = None) -> Path:
    if not shutil.which("say"):
        pytest.skip("needs macOS `say` to synthesise speech")
    out = tmp_path / "clip.aiff"
    subprocess.run(["say", *(["-v", voice] if voice else []), "-o", str(out), text], check=True)
    return out


@pytest.fixture(scope="module")
def dictation() -> Dictation:
    return Dictation(Credentials())


def test_english_clip(dictation: Dictation, tmp_path: Path) -> None:
    text = "The quick brown fox jumps over the lazy dog. This sentence is sent through the dictation stream."
    result = dictation.transcribe_file(say(tmp_path, text), DictationOptions(languages=["en"]))
    assert similarity(text, result.text) >= 0.85, result.text
    assert not result.warnings


def test_italian_clip(dictation: Dictation, tmp_path: Path) -> None:
    text = "Buongiorno a tutti. Oggi proviamo a trascrivere un file audio registrato in italiano."
    result = dictation.transcribe_file(say(tmp_path, text, "Alice"), DictationOptions(languages=["it"]))
    assert similarity(text, result.text) >= 0.85, result.text


def test_raw_skips_formatting(dictation: Dictation, tmp_path: Path) -> None:
    clip = say(tmp_path, "one two three four")
    piece = dictation.transcribe_file(clip, DictationOptions(languages=["en"], formatting=False)).pieces[0]
    assert piece.status == "RAW_TRANSCRIPT", piece


def history_rows(limit: int = 10) -> list[tuple]:
    db = app_support_dir() / "flow.sqlite"
    if not db.exists():
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute(
            "select audio, duration, asrText, formattedText from History where audio is not null "
            "and status = 'formatted' and duration between 5 and 400 order by timestamp desc limit ?",
            (limit,),
        ).fetchall()
    finally:
        con.close()


def test_matches_app_history(dictation: Dictation) -> None:
    rows = history_rows()
    if not rows:
        pytest.skip("no stored dictations from the desktop app")
    scores = []
    for wav, _duration, asr, formatted in rows:
        pcm = wav[wav.index(b"data") + 8 :]  # the app stores a WAV; skip its header
        piece = dictation.transcribe_pcm(pcm)
        scores.append((similarity(asr, piece.raw), similarity(formatted, piece.text)))
    raw_mean = sum(s[0] for s in scores) / len(scores)
    final_mean = sum(s[1] for s in scores) / len(scores)
    print(
        f"{len(scores)} dictations: raw {raw_mean:.3f}, final {final_mean:.3f}, "
        f"worst final {min(s[1] for s in scores):.3f}"
    )
    assert final_mean >= 0.93 and raw_mean >= 0.93
