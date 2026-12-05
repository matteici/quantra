"""Cross-origin and DNS-rebinding protection of the market-data service.

The portal proxies ``/_md/`` to this service. With a wildcard
``Access-Control-Allow-Origin`` any web page the user visited could read the
catalogue (user-imported series included) from ``127.0.0.1:5173/_md/``; a
page on a rebinding domain could do the same without CORS. Both are refused.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from quantra_common.settings import Environment, LogLevel
from quantra_market_data.app import create_app
from quantra_market_data.db import get_md_engine
from quantra_market_data.settings import MdServiceSettings


def _client(*, allowed_hosts: str = "", dev_cors_origins: str = "") -> Iterator[TestClient]:
    cfg = MdServiceSettings(
        env=Environment.DEV,
        log_level=LogLevel.WARNING,
        postgres_dsn_md_ro=None,
        allowed_hosts=allowed_hosts,
        dev_cors_origins=dev_cors_origins,
    )
    app = create_app(cfg)
    app.dependency_overrides[get_md_engine] = lambda: MagicMock(spec=AsyncEngine)
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
def default_client() -> Iterator[TestClient]:
    yield from _client()


@pytest.fixture
def configured_client() -> Iterator[TestClient]:
    yield from _client(allowed_hosts="quantra.example.com")


@pytest.fixture
def dev_cors_client() -> Iterator[TestClient]:
    yield from _client(dev_cors_origins="http://localhost:3000,*")


def test_no_cors_header_for_foreign_origin(default_client: TestClient) -> None:
    response = default_client.get("/health", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in {k.lower() for k in response.headers}


def test_preflight_from_foreign_origin_is_not_granted(default_client: TestClient) -> None:
    response = default_client.options(
        "/quotes/resolved",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in {k.lower() for k in response.headers}


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1:5173", "localhost:5173", "market_data:8082", "[::1]:8082", "app.localhost"],
)
def test_loopback_and_container_hosts_are_accepted(default_client: TestClient, host: str) -> None:
    response = default_client.get("/health", headers={"Host": host})
    assert response.status_code == 200


def test_rebinding_host_is_refused(default_client: TestClient) -> None:
    response = default_client.get("/health", headers={"Host": "attacker.example:5173"})
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "host_not_allowed"
    assert "request_id" in body


def test_configured_host_is_accepted(configured_client: TestClient) -> None:
    client = configured_client
    assert client.get("/health", headers={"Host": "quantra.example.com"}).status_code == 200
    assert client.get("/health", headers={"Host": "other.example.com"}).status_code == 403


def test_dev_cors_origin_is_exact_and_never_wildcard(dev_cors_client: TestClient) -> None:
    client = dev_cors_client
    ok = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    other = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in other.headers}
