"""``app.prune_pricing_history`` (migration 0035) against a live database.

The prune job no longer gets the superuser DSN: the application role deletes
old pricing history only through this function. Checks that the function
deletes old rows only, refuses a retention under 7 days, and that the app
roles still cannot delete history directly (``app_ro`` cannot call it at all).

Gated behind the ``orchestrator_db`` marker, with the DSNs of
``test_entity_versions_db.py``.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

pytestmark = pytest.mark.orchestrator_db

_DSN_ENVS = {
    "ro": "QUANTRA_ORCHESTRATOR_TEST_APP_RO_DSN",
    "rw": "QUANTRA_ORCHESTRATOR_TEST_APP_RW_DSN",
    "admin": "QUANTRA_ORCHESTRATOR_TEST_ADMIN_DSN",
}


@pytest.fixture
def dsns() -> dict[str, str]:
    # Skip in a sync fixture: skipping inside an async one leaks its event loop.
    found = {role: os.environ.get(env, "") for role, env in _DSN_ENVS.items()}
    missing = [env for role, env in _DSN_ENVS.items() if not found[role]]
    if missing:
        pytest.skip(f"Set {', '.join(missing)}.")
    return found


@pytest_asyncio.fixture
async def engines(dsns: dict[str, str]) -> AsyncIterator[dict[str, AsyncEngine]]:
    created = {role: create_async_engine(dsn) for role, dsn in dsns.items()}
    try:
        yield created
    finally:
        for engine in created.values():
            await engine.dispose()


@pytest_asyncio.fixture
async def owner(engines: dict[str, AsyncEngine]) -> AsyncIterator[str]:
    """A user with history rows 1..20 days old (14 of them at least 7 days old)."""

    uid = f"prune-{uuid.uuid4().hex[:12]}"
    async with engines["admin"].begin() as conn:
        await conn.execute(text("INSERT INTO app.users (uid) VALUES (:uid)"), {"uid": uid})
        await conn.execute(
            text(
                "INSERT INTO app.pricing_history "
                "(owner_uid, product_kind, request, response, created_at) "
                "SELECT :uid, 'cds', '{}', '{}', now() - make_interval(days => d) "
                "FROM generate_series(1, 20) AS d"
            ),
            {"uid": uid},
        )
    try:
        yield uid
    finally:
        async with engines["admin"].begin() as conn:
            await conn.execute(
                text("DELETE FROM app.pricing_history WHERE owner_uid = :uid"), {"uid": uid}
            )
            await conn.execute(text("DELETE FROM app.users WHERE uid = :uid"), {"uid": uid})


async def _count(engine: AsyncEngine, uid: str) -> int:
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT count(*) FROM app.pricing_history WHERE owner_uid = :uid"), {"uid": uid}
        )
        return int(result.scalar_one())


@pytest.mark.asyncio
async def test_app_rw_prunes_only_old_rows(engines: dict[str, AsyncEngine], owner: str) -> None:
    async with engines["rw"].begin() as conn:
        deleted = (await conn.execute(text("SELECT app.prune_pricing_history(7)"))).scalar_one()
    assert deleted >= 14  # other tests' rows older than 7 days may go too
    assert await _count(engines["admin"], owner) == 6


@pytest.mark.asyncio
async def test_retention_under_seven_days_is_refused(
    engines: dict[str, AsyncEngine], owner: str
) -> None:
    with pytest.raises(DBAPIError, match="at least 7 days"):
        async with engines["rw"].begin() as conn:
            await conn.execute(text("SELECT app.prune_pricing_history(1)"))
    assert await _count(engines["admin"], owner) == 20


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["rw", "ro"])
async def test_app_roles_cannot_delete_history_directly(
    engines: dict[str, AsyncEngine], owner: str, role: str
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with engines[role].begin() as conn:
            await conn.execute(
                text("DELETE FROM app.pricing_history WHERE owner_uid = :uid"), {"uid": owner}
            )
    assert await _count(engines["admin"], owner) == 20


@pytest.mark.asyncio
async def test_app_ro_cannot_call_the_function(engines: dict[str, AsyncEngine], owner: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied for function"):
        async with engines["ro"].begin() as conn:
            await conn.execute(text("SELECT app.prune_pricing_history(30)"))
    assert await _count(engines["admin"], owner) == 20
