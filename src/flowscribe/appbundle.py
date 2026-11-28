"""Read files from the installed Wispr Flow desktop app.

The desktop app is an Electron program whose JavaScript ships inside one ASAR archive (`app.asar`).
flowscribe reads that archive for two reasons: to learn identifiers the service expects (see
`flowscribe.auth.app_constants`) and, in `tools/extract`, to derive the protocol reference. Nothing read
here is ever written into the repository.

An ASAR archive starts with a 16-byte prefix of four little-endian uint32 values. The second value is the
size of the header block, the fourth the length of a JSON header that describes every file by size and
offset. File offsets count from the end of the header block, which is 8 bytes plus the header size.
"""

from __future__ import annotations

import json
import os
import platform
import plistlib
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

MAC_APP = Path("/Applications/Wispr Flow.app")


class AppNotFound(FileNotFoundError):
    """The Wispr Flow desktop app is not installed where flowscribe looks for it."""


def find_app_archive() -> Path:
    """Path of `app.asar` for the installed desktop app.

    `FLOWSCRIBE_APP_ASAR` overrides the search, which helps on Windows installs in unusual places and
    in tests.
    """
    override = os.environ.get("FLOWSCRIBE_APP_ASAR")
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return path
        raise AppNotFound(f"FLOWSCRIBE_APP_ASAR points to {path}, which does not exist")
    candidates: list[Path] = []
    if platform.system() == "Darwin":
        candidates.append(MAC_APP / "Contents/Resources/app.asar")
        candidates.append(Path.home() / "Applications/Wispr Flow.app/Contents/Resources/app.asar")
    elif platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", "")) / "WisprFlow"
        candidates.extend(sorted(base.glob("app-*/resources/app.asar"), reverse=True))
    for path in candidates:
        if path.is_file():
            return path
    raise AppNotFound(
        "Wispr Flow is not installed (no app.asar found); install it or set FLOWSCRIBE_APP_ASAR"
    )


@dataclass
class AsarArchive:
    """Read-only view of one ASAR archive."""

    path: Path
    _header: dict = field(init=False, repr=False)
    _base: int = field(init=False, repr=False)

    def __post_init__(self) -> None:
        with open(self.path, "rb") as fh:
            prefix = fh.read(16)
            if len(prefix) < 16:
                raise ValueError(f"{self.path} is too short to be an ASAR archive")
            _, header_size, _, json_len = struct.unpack("<4I", prefix)
            self._header = json.loads(fh.read(json_len))
        self._base = 8 + header_size

    def _node(self, name: str) -> dict:
        node = self._header
        for part in name.strip("/").split("/"):
            try:
                node = node["files"][part]
            except KeyError as exc:
                raise FileNotFoundError(f"{name} is not in {self.path.name}") from exc
        return node

    def files(self, prefix: str = "") -> Iterator[str]:
        """Names of every file stored in the archive, optionally under a prefix."""

        def walk(node: dict, at: str) -> Iterator[str]:
            for key, child in node.get("files", {}).items():
                name = f"{at}{key}"
                if "files" in child:
                    yield from walk(child, name + "/")
                else:
                    yield name

        for name in walk(self._header, ""):
            if name.startswith(prefix):
                yield name

    def read(self, name: str) -> bytes:
        """Bytes of one stored file. Files the archive keeps outside itself are read from there."""
        node = self._node(name)
        if node.get("unpacked"):
            return (self.path.with_name(self.path.name + ".unpacked") / name).read_bytes()
        with open(self.path, "rb") as fh:
            fh.seek(self._base + int(node["offset"]))
            return fh.read(int(node["size"]))

    def read_text(self, name: str) -> str:
        return self.read(name).decode("utf-8", errors="replace")


@dataclass
class DesktopApp:
    """The installed desktop app: its version and its code archive."""

    archive_path: Path

    @classmethod
    def locate(cls) -> DesktopApp:
        return cls(find_app_archive())

    @cached_property
    def archive(self) -> AsarArchive:
        return AsarArchive(self.archive_path)

    @cached_property
    def version(self) -> str:
        """Version string such as `1.6.1631`, from the app's package.json."""
        try:
            return json.loads(self.archive.read("package.json"))["version"]
        except (FileNotFoundError, KeyError, ValueError):
            plist = self.archive_path.parent.parent / "Info.plist"
            if plist.is_file():
                with open(plist, "rb") as fh:
                    return plistlib.load(fh)["CFBundleShortVersionString"]
            return "0.0.0"

    @cached_property
    def main_bundle(self) -> str:
        """Source of the main-process bundle, where the network code lives."""
        return self.archive.read_text(".webpack/main/index.js")
