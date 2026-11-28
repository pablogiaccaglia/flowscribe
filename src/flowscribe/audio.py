"""Audio handling for dictation: decoding with ffmpeg and cutting long recordings at pauses.

The dictation stream takes 16 kHz mono 16-bit PCM in 40 ms packets (1,280 bytes each). Any file ffmpeg can
read (audio or video) is decoded to that format. A single stream cannot carry a long recording: on 28 Nov
2026 a 606 s stream uploaded at full speed exceeded the server's commit deadline, while 240 s pieces worked.
`plan_pieces` therefore cuts a recording into pieces of at most `max_seconds`, each cut placed in the
longest pause found in the second half of the allowed window, so cuts fall between sentences.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from flowscribe.errors import FlowError

SAMPLE_RATE = 16000
BYTES_PER_SECOND = SAMPLE_RATE * 2
PACKET_MS = 40
PACKET_BYTES = BYTES_PER_SECOND * PACKET_MS // 1000


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise FlowError(
            "ffmpeg is needed to read audio files; install it (for example `brew install ffmpeg`)."
        )
    return exe


def decode_pcm(path: str | Path) -> bytes:
    """Decode any audio or video file to 16 kHz mono 16-bit little-endian PCM."""
    proc = subprocess.run(
        [
            _ffmpeg(),
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise FlowError(f"ffmpeg could not decode {path}: {proc.stderr.decode(errors='replace')[-300:]}")
    return proc.stdout


@dataclass(frozen=True)
class Pause:
    middle: float  # seconds from the start of the recording
    length: float  # seconds


def find_pauses(path: str | Path, noise_db: int = -35, min_length: float = 0.2) -> list[Pause]:
    """Stretches quieter than `noise_db` for at least `min_length` seconds, found by ffmpeg."""
    proc = subprocess.run(
        [
            _ffmpeg(),
            "-v",
            "info",
            "-nostdin",
            "-i",
            str(path),
            "-vn",
            "-af",
            f"silencedetect=noise={noise_db}dB:d={min_length}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", proc.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", proc.stderr)]
    return [Pause((s + e) / 2, e - s) for s, e in zip(starts, ends, strict=False)]


def plan_pieces(total: float, pauses: list[Pause], max_seconds: float) -> list[tuple[float, float]]:
    """Split [0, total] into (start, end) pieces of at most `max_seconds`, cutting in the longest pause of
    each window's second half, or at `max_seconds` when that half has no pause."""
    if max_seconds <= 0:
        raise ValueError("max_seconds must be positive")
    pieces, start = [], 0.0
    while total - start > max_seconds:
        window = [p for p in pauses if start + max_seconds / 2 <= p.middle <= start + max_seconds]
        end = max(window, key=lambda p: p.length).middle if window else start + max_seconds
        pieces.append((start, end))
        start = end
    pieces.append((start, total))
    return pieces


def slice_pcm(pcm: bytes, start: float, end: float) -> bytes:
    a = int(start * SAMPLE_RATE) * 2
    b = int(end * SAMPLE_RATE) * 2
    return pcm[a:b]


def packets(pcm: bytes) -> list[bytes]:
    return [pcm[i : i + PACKET_BYTES] for i in range(0, len(pcm), PACKET_BYTES)]


def seconds(pcm: bytes) -> float:
    return len(pcm) / BYTES_PER_SECOND
