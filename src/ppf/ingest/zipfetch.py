"""One member of a remote zip, read with HTTP range requests.

SPP keeps each past year of a price series in a single zip of several gigabytes. A study that
needs a few months of it asks for the zip's index and then only the bytes of the files it wants.
"""
from __future__ import annotations

import io
import zipfile

import requests

from .http import USER_AGENT

BLOCK = 1 << 20


def fetch_range(url: str, start: int, end: int, timeout: int = 300) -> tuple[bytes, int]:
    """Bytes start..end of a remote file (both included) and the file's whole length."""
    r = requests.get(url, headers={"User-Agent": USER_AGENT, "Range": f"bytes={start}-{end}"}, timeout=timeout)
    if r.status_code != 206:
        raise RuntimeError(f"{r.status_code} for a range of {url}")
    return r.content, int(r.headers["Content-Range"].rsplit("/", 1)[1])


class Remote(io.RawIOBase):
    """A remote file that reads like a local one. Each read is one range request of at least
    `block` bytes, kept so a second read of the same stretch costs nothing."""

    def __init__(self, url: str, fetch=fetch_range, block: int = BLOCK):
        self.url, self.fetch, self.block = url, fetch, block
        self.pos = 0
        _, self.size = fetch(url, 0, 0)
        self._at, self._held = 0, b""

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos

    def readinto(self, into) -> int:
        want = min(len(into), self.size - self.pos)
        if want <= 0:
            return 0
        if not (self._at <= self.pos and self.pos + want <= self._at + len(self._held)):
            end = min(self.pos + max(want, self.block), self.size) - 1
            self._held, _ = self.fetch(self.url, self.pos, end)
            self._at = self.pos
        piece = self._held[self.pos - self._at:self.pos - self._at + want]
        into[:len(piece)] = piece
        self.pos += len(piece)
        return len(piece)


def _open(url: str, fetch, block: int) -> zipfile.ZipFile:
    return zipfile.ZipFile(Remote(url, fetch, block))


def names(url: str, fetch=fetch_range, block: int = BLOCK) -> list[str]:
    """The files inside the archive, folders left out."""
    with _open(url, fetch, block) as z:
        return [info.filename for info in z.infolist() if not info.is_dir()]


def member(url: str, name: str, fetch=fetch_range, block: int = BLOCK) -> bytes:
    """One file out of the archive. KeyError when the archive has no such file."""
    with _open(url, fetch, block) as z:
        return z.read(name)
