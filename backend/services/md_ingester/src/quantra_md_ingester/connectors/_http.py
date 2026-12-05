"""HTTP details shared by the network connectors."""

from __future__ import annotations

import os
import zipfile
from typing import Final, Protocol

# Neutral User-Agent. An administrator can add a contact address (URL or e-mail)
# through ``MD_INGESTER_CONTACT``; it is then sent as
# ``quantra-md-ingester/1.0 (+<contact>)``, the form public data hosts ask
# automated clients to use.
_USER_AGENT_BASE: Final[str] = "quantra-md-ingester/1.0"


def user_agent() -> str:
    """The User-Agent sent to public data hosts (contact only when configured)."""

    contact = os.environ.get("MD_INGESTER_CONTACT", "").strip()
    return f"{_USER_AGENT_BASE} (+{contact})" if contact else _USER_AGENT_BASE


class _Readable(Protocol):
    def read(self, amt: int = ..., /) -> bytes: ...


DEFAULT_MAX_RESPONSE_BYTES: Final[int] = 128 * 1024 * 1024
"""Largest response body read from a feed (env ``MD_INGESTER_MAX_RESPONSE_BYTES``).

The biggest legitimate payload is a Bank of England archive ZIP (tens of MB);
everything else is well under 10 MB."""

DEFAULT_MAX_UNZIPPED_BYTES: Final[int] = 256 * 1024 * 1024
"""Largest single ZIP member extracted (env ``MD_INGESTER_MAX_UNZIPPED_BYTES``)."""


class PayloadTooLargeError(RuntimeError):
    """A feed answered with more data than the ingester accepts."""


def _limit(env: str, default: int) -> int:
    raw = os.environ.get(env, "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else default


def read_capped(response: _Readable, *, source: str, limit: int | None = None) -> bytes:
    """Read a response body, refusing more than ``limit`` bytes.

    Without a cap one compromised or misbehaving feed could make the job
    allocate without bound (the reads were ``response.read()``).
    """

    cap = (
        limit
        if limit is not None
        else _limit("MD_INGESTER_MAX_RESPONSE_BYTES", DEFAULT_MAX_RESPONSE_BYTES)
    )
    data = response.read(cap + 1)
    if len(data) > cap:
        msg = f"{source}: response larger than {cap} bytes; refused"
        raise PayloadTooLargeError(msg)
    return bytes(data)


def read_zip_member(zf: zipfile.ZipFile, name: str, *, limit: int | None = None) -> bytes:
    """Extract one ZIP member, refusing one that would inflate past ``limit``.

    The declared size is checked first; the read itself is also bounded, so a
    member whose header lies about its size (a zip bomb) cannot get past it.
    """

    cap = (
        limit
        if limit is not None
        else _limit("MD_INGESTER_MAX_UNZIPPED_BYTES", DEFAULT_MAX_UNZIPPED_BYTES)
    )
    info = zf.getinfo(name)
    if info.file_size > cap:
        msg = f"zip member {name!r} is {info.file_size} bytes unpacked (limit {cap}); refused"
        raise PayloadTooLargeError(msg)
    with zf.open(info) as member:
        data = member.read(cap + 1)
    if len(data) > cap:
        msg = f"zip member {name!r} inflates past {cap} bytes; refused"
        raise PayloadTooLargeError(msg)
    return data


__all__ = [
    "DEFAULT_MAX_RESPONSE_BYTES",
    "DEFAULT_MAX_UNZIPPED_BYTES",
    "PayloadTooLargeError",
    "read_capped",
    "read_zip_member",
    "user_agent",
]
