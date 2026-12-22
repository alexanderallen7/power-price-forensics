"""Reading one member out of a remote zip with range requests, without downloading the rest."""
from __future__ import annotations

import io
import zipfile

import pytest

from ppf.ingest import zipfetch


def archive() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("2022/06/By_Day/DA-LMP-SL-202206010100.csv", "a,b\n1,2\n" * 2000)
        z.writestr("2022/06/DA-LMP-MONTHLY-SL-202206.csv", "Date,HE01\n2022/06/01,31.5\n" * 500)
        z.writestr("2022/07/DA-LMP-MONTHLY-SL-202207.csv", "Date,HE01\n2022/07/01,40.0\n")
    return buf.getvalue()


class Server:
    """Answers range requests over one file and counts the bytes it sent."""

    def __init__(self, content: bytes):
        self.content, self.sent, self.calls = content, 0, 0

    def __call__(self, url: str, start: int, end: int) -> tuple[bytes, int]:
        piece = self.content[start:end + 1]
        self.sent += len(piece)
        self.calls += 1
        return piece, len(self.content)


def test_one_member_comes_back_whole():
    server = Server(archive())
    got = zipfetch.member("http://x/2022.zip", "2022/06/DA-LMP-MONTHLY-SL-202206.csv", fetch=server)
    assert got == ("Date,HE01\n2022/06/01,31.5\n" * 500).encode()


def test_a_member_that_is_not_there_raises_key_error():
    with pytest.raises(KeyError):
        zipfetch.member("http://x/2022.zip", "2022/09/nothing.csv", fetch=Server(archive()))


def test_names_lists_the_archive():
    names = zipfetch.names("http://x/2022.zip", fetch=Server(archive()))
    assert names == ["2022/06/By_Day/DA-LMP-SL-202206010100.csv", "2022/06/DA-LMP-MONTHLY-SL-202206.csv",
                     "2022/07/DA-LMP-MONTHLY-SL-202207.csv"]


def test_a_big_archive_is_not_read_whole():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("big.bin", bytes(3_000_000))
        z.writestr("small.csv", "x\n1\n")
    server = Server(buf.getvalue())
    assert zipfetch.member("http://x/a.zip", "small.csv", fetch=server, block=65536) == b"x\n1\n"
    assert server.sent < 500_000
