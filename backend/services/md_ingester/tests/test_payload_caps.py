"""Size caps on feed downloads and ZIP members (connectors/_http.py).

The connectors used to call ``response.read()`` and ``zf.read(name)`` with no
bound: one compromised or misbehaving feed (or a zip bomb in a Bank of England
archive) could make the job allocate without limit.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from quantra_md_ingester.connectors._http import (
    PayloadTooLargeError,
    read_capped,
    read_zip_member,
)


def test_read_capped_returns_a_body_within_the_limit() -> None:
    assert read_capped(io.BytesIO(b"x" * 100), source="t", limit=100) == b"x" * 100


def test_read_capped_refuses_a_larger_body() -> None:
    with pytest.raises(PayloadTooLargeError, match="larger than 100 bytes"):
        read_capped(io.BytesIO(b"x" * 101), source="t", limit=100)


def test_read_capped_honours_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MD_INGESTER_MAX_RESPONSE_BYTES", "10")
    with pytest.raises(PayloadTooLargeError):
        read_capped(io.BytesIO(b"x" * 11), source="t")


def _zip(name: str, payload: bytes) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, payload)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def test_zip_member_within_limit() -> None:
    assert read_zip_member(_zip("a.xlsx", b"ok"), "a.xlsx", limit=10) == b"ok"


def test_highly_compressible_member_over_the_limit_is_refused() -> None:
    # 5 MB of zeros deflates to a few KB: the shape of a zip bomb.
    zf = _zip("bomb.xlsx", b"\0" * 5_000_000)
    with pytest.raises(PayloadTooLargeError, match=r"bomb\.xlsx"):
        read_zip_member(zf, "bomb.xlsx", limit=1_000_000)


def test_member_whose_header_understates_its_size_is_refused() -> None:
    zf = _zip("liar.xlsx", b"\0" * 2_000_000)
    zf.getinfo("liar.xlsx").file_size = 10  # forged header
    # zipfile stops at the declared size and then fails the CRC check; either
    # way nothing past the declared size is inflated.
    with pytest.raises((PayloadTooLargeError, zipfile.BadZipFile)):
        read_zip_member(zf, "liar.xlsx", limit=1_000_000)
