"""The run's own document on disk: seeded once, then only ever read, independently of the editor.

The reader trusts nothing it did not make: the folder must still be the one the run created, and the file a plain
file in it (no link). The text must be UTF-8 (a byte order mark is allowed) and plain. CRLF is read as LF; every
other character counts, the final newline included.
"""

from __future__ import annotations

import os
import secrets
import stat
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MAX_BYTES = 1024 * 1024
_BOM = b"\xef\xbb\xbf"
_RICH_TEXT = b"{\\rtf"


class FileTampered(RuntimeError):
    """The file or its folder is not the one the run made (a link, another folder, a second name)."""


class FileUnreadable(RuntimeError):
    """The file could not be read now (it is missing, or being written)."""


class NotPlainText(RuntimeError):
    """The file is not plain UTF-8 text."""


@dataclass(frozen=True)
class FileState:
    text: str
    modified_ns: int


def decode(data: bytes) -> str:
    if data.startswith(_RICH_TEXT):
        raise NotPlainText("the file was saved as rich text")
    body = data[len(_BOM) :] if data.startswith(_BOM) else data
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise NotPlainText("the file is not UTF-8 text") from None
    if "\x00" in text:
        raise NotPlainText("the file is not plain text (it holds NUL characters)")
    return text.replace("\r\n", "\n")


class RunFile:
    """One text file in a fresh, private folder. Its name is unique, so no other document can be mistaken for it."""

    def __init__(self, folder: Path, name: str, identity: tuple[int, int]) -> None:
        self.folder, self.name, self._identity = folder, name, identity

    @property
    def path(self) -> Path:
        return self.folder / self.name

    @classmethod
    def create(cls, parent: Path, stem: str, text: str) -> RunFile:
        folder = parent / "desktop"
        folder.mkdir(mode=0o700, parents=True, exist_ok=False)
        folder = folder.resolve()
        info = folder.lstat()
        name = f"{stem}-{secrets.token_hex(3)}.txt"
        with open(os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as handle:
            handle.write(text.encode("utf-8"))
        return cls(folder, name, (info.st_dev, info.st_ino))

    def mask(self, redact: Callable[[str], str]) -> None:
        """Write the closed document again with secret values masked, as in the run's other evidence. Nothing to mask, or a
        file that is not the run's any more: it stays as it is."""
        with suppress(FileTampered, FileUnreadable, NotPlainText, OSError):
            text = self.read().text
            masked = redact(text)
            if masked != text:
                flags = os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                with open(os.open(self.path, flags), "wb") as handle:
                    handle.write(masked.encode("utf-8"))

    def read(self) -> FileState:
        try:
            folder = self.folder.lstat()
        except OSError:
            raise FileTampered("the run's folder is gone") from None
        if not stat.S_ISDIR(folder.st_mode) or (folder.st_dev, folder.st_ino) != self._identity:
            raise FileTampered("the run's folder was replaced")
        try:
            before = self.path.lstat()
        except OSError as exc:
            raise FileUnreadable(f"the file is not there ({type(exc).__name__})") from None
        if not stat.S_ISREG(before.st_mode):
            raise FileTampered("the file was replaced by a link or a folder")
        if before.st_nlink > 1:
            raise FileTampered("the file has a second name (a hard link)")
        try:
            descriptor = os.open(self.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        except OSError as exc:
            raise FileUnreadable(f"the file could not be opened ({type(exc).__name__})") from None
        with open(descriptor, "rb") as handle:
            opened = os.fstat(handle.fileno())
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise FileUnreadable("the file changed while it was opened")
            data = handle.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise NotPlainText("the file is larger than a desktop test document may be")
        return FileState(decode(data), opened.st_mtime_ns)
