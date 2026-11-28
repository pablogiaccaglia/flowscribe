"""The ASAR reader against a small archive built in the test."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from flowscribe.appbundle import AsarArchive, DesktopApp


def build_asar(path: Path, files: dict[str, bytes]) -> None:
    """Write an archive in the layout Electron uses: prefix, JSON header, then file bytes."""
    tree: dict = {"files": {}}
    blobs, offset = [], 0
    for name, data in files.items():
        node = tree
        parts = name.split("/")
        for part in parts[:-1]:
            node = node["files"].setdefault(part, {"files": {}})
        node["files"][parts[-1]] = {"size": len(data), "offset": str(offset)}
        blobs.append(data)
        offset += len(data)
    header = json.dumps(tree).encode()
    padded = header + b"\0" * (-len(header) % 4)
    # Pickle framing: uint32 payload size, uint32 string length, string (padded to 4 bytes).
    prefix = struct.pack("<4I", 4, len(padded) + 8, len(padded) + 4, len(header))
    path.write_bytes(prefix + padded + b"".join(blobs))


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    path = tmp_path / "app.asar"
    build_asar(
        path,
        {
            "package.json": json.dumps({"name": "wispr-flow", "version": "9.8.7"}).encode(),
            ".webpack/main/index.js": b'const h="https://api.example";',
            ".webpack/renderer/main.js": b"render()",
        },
    )
    return path


def test_lists_and_reads_files(archive: Path) -> None:
    asar = AsarArchive(archive)
    assert sorted(asar.files()) == [".webpack/main/index.js", ".webpack/renderer/main.js", "package.json"]
    assert list(asar.files(".webpack/main")) == [".webpack/main/index.js"]
    assert asar.read_text(".webpack/main/index.js") == 'const h="https://api.example";'


def test_missing_file_raises(archive: Path) -> None:
    with pytest.raises(FileNotFoundError):
        AsarArchive(archive).read("nope.js")


def test_desktop_app_version_and_bundle(archive: Path) -> None:
    app = DesktopApp(archive)
    assert app.version == "9.8.7"
    assert "api.example" in app.main_bundle
