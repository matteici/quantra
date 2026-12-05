"""Public default database passwords: detected everywhere, refused in prod."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from quantra_common.settings import Environment, Settings

_DEFAULT = "postgresql+asyncpg://app_rw:app_rw@postgres:5432/quantra"
_ADMIN_DEFAULT = "postgresql+asyncpg://quantra:quantra@postgres:5432/quantra"
_RANDOM = "postgresql+asyncpg://app_rw:9f3c1e0a7b2d4c58@postgres:5432/quantra"


def _settings(
    env: Environment,
    *,
    postgres_dsn_app_rw: str | None = None,
    postgres_dsn_md_ro: str | None = None,
    postgres_dsn_admin: str | None = None,
) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        env=env,
        postgres_dsn_app_rw=postgres_dsn_app_rw,
        postgres_dsn_md_ro=postgres_dsn_md_ro,
        postgres_dsn_admin=postgres_dsn_admin,
    )


def test_default_passwords_are_listed() -> None:
    s = _settings(
        Environment.DEV,
        postgres_dsn_app_rw=_DEFAULT,
        postgres_dsn_admin=_ADMIN_DEFAULT,
        postgres_dsn_md_ro=_RANDOM.replace("app_rw:", "md_ro:"),
    )
    assert s.dsns_with_default_passwords() == ["POSTGRES_DSN_APP_RW", "POSTGRES_DSN_ADMIN"]


@pytest.mark.parametrize(
    "dsn",
    [
        _RANDOM,
        "postgresql+asyncpg://app_rw@postgres:5432/quantra",  # no password (peer / .pgpass)
        "postgresql+asyncpg://app_rw:app%5Frw2@postgres/quantra",
    ],
)
def test_other_passwords_pass(dsn: str) -> None:
    assert _settings(Environment.PROD, postgres_dsn_app_rw=dsn).dsns_with_default_passwords() == []


def test_url_encoded_default_is_detected() -> None:
    dsn = "postgresql+asyncpg://app_rw:app%5Frw@postgres/quantra"
    assert _settings(Environment.DEV, postgres_dsn_app_rw=dsn).dsns_with_default_passwords()


def test_prod_refuses_default_passwords() -> None:
    with pytest.raises(ValidationError, match="POSTGRES_DSN_APP_RW"):
        _settings(Environment.PROD, postgres_dsn_app_rw=_DEFAULT)


@pytest.mark.parametrize("env", [Environment.DEV, Environment.STAGING])
def test_dev_and_staging_allow_them(env: Environment) -> None:
    _settings(env, postgres_dsn_app_rw=_DEFAULT)
