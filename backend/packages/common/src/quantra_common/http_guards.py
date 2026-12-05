"""Host-header checks shared by the HTTP services.

The default install has no login, so whoever can send a request is the user.
A page served from an attacker's domain that resolves to 127.0.0.1 (DNS
rebinding) is same-origin with the service from the browser's point of view,
but its requests carry the attacker's host name. :func:`host_is_allowed`
refuses such names; :class:`HostAllowlistMiddleware` applies it to every
request (403 ``host_not_allowed``).

IP literals and single-label names (``localhost``, ``market_data``) cannot be
rebound and are always accepted; other dotted names must be configured
(env ``ALLOWED_HOSTS``). ``*`` disables the check.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Iterable
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

from quantra_common.logging import REQUEST_ID_STATE_KEY


def header_value(scope: Scope, name: bytes) -> str | None:
    """First value of header ``name`` (lower-case bytes) in an ASGI scope."""

    for key, value in scope.get("headers", []):
        if key.lower() == name:
            try:
                return str(value.decode("latin-1"))
            except UnicodeDecodeError:
                return None
    return None


async def send_json_error(
    scope: Scope,
    send: Send,
    *,
    status: int,
    code: str,
    message: str,
    headers: Iterable[tuple[bytes, bytes]] = (),
) -> None:
    """Send the platform's error envelope from plain ASGI middleware."""

    state = scope.get("state")
    request_id = state.get(REQUEST_ID_STATE_KEY) if isinstance(state, dict) else None
    body: dict[str, Any] = {"error": message, "code": code}
    if isinstance(request_id, str):
        body["request_id"] = request_id
    payload = json.dumps(body).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
                *headers,
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})


def split_host(value: str) -> str:
    """Host name of a ``Host`` header value (port and IPv6 brackets removed)."""

    value = value.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value[1:end] if end > 0 else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def host_is_allowed(host_header: str | None, allowed: frozenset[str]) -> bool:
    """``True`` when a ``Host`` value cannot be a rebinding attack (or is configured)."""

    if "*" in allowed:
        return True
    if not host_header:
        return True  # HTTP/1.0 clients; browsers always send Host
    host = split_host(host_header).rstrip(".")
    if host in allowed or is_ip_literal(host):
        return True
    if "." not in host:
        return True  # localhost, container names: not resolvable by an attacker
    return host.endswith(".localhost")


def parse_host_list(value: str) -> frozenset[str]:
    """Normalise a comma-separated ``ALLOWED_HOSTS`` value."""

    return frozenset(h.strip().lower() for h in value.split(",") if h.strip())


class HostAllowlistMiddleware:
    """Refuse requests whose ``Host`` could be a DNS-rebinding name (403)."""

    def __init__(self, app: ASGIApp, *, allowed_hosts: Iterable[str]) -> None:
        self._app = app
        self._allowed = frozenset(h.strip().lower() for h in allowed_hosts if h.strip())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            host = header_value(scope, b"host")
            if not host_is_allowed(host, self._allowed):
                await send_json_error(
                    scope,
                    send,
                    status=403,
                    code="host_not_allowed",
                    message=(
                        f"Host {host!r} is not allowed. Add it to ALLOWED_HOSTS to serve "
                        "this service under that name."
                    ),
                )
                return
        await self._app(scope, receive, send)


__all__ = [
    "HostAllowlistMiddleware",
    "header_value",
    "host_is_allowed",
    "is_ip_literal",
    "parse_host_list",
    "send_json_error",
    "split_host",
]
