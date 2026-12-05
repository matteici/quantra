"""prune pricing history without the superuser

``app.pricing_history`` is append-only for ``app_rw`` (0019), so the daily
``prune`` job deleted old rows through ``POSTGRES_DSN_ADMIN``: the superuser
password sat in the scheduler's container labels, readable by anyone who can
run ``docker inspect``, and a superuser can run programs on the database host
(``COPY ... TO PROGRAM``).

This revision adds ``app.prune_pricing_history(days)``, a ``SECURITY
DEFINER`` function owned by the migration role, and lets ``app_rw`` execute
it. It deletes only rows older than ``days`` and refuses fewer than 7 days,
so the application role still cannot update history or delete recent rows.
The prune job now needs only the application role.

Revision ID: 0035_prune_pricing_history_fn
Revises: 0034_trade_blocks_sensitivity
Create Date: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0035_prune_pricing_history_fn"
down_revision: str | None = "0034_trade_blocks_sensitivity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MIN_RETENTION_DAYS = 7


def upgrade() -> None:
    op.execute(
        f"""
        CREATE FUNCTION app.prune_pricing_history(days integer)
          RETURNS bigint
          LANGUAGE plpgsql
          SECURITY DEFINER
          SET search_path = pg_catalog, pg_temp
        AS $$
        DECLARE
          deleted bigint;
        BEGIN
          IF days IS NULL OR days < {MIN_RETENTION_DAYS} THEN
            RAISE EXCEPTION 'pricing history retention must be at least {MIN_RETENTION_DAYS} days'
              USING ERRCODE = 'invalid_parameter_value';
          END IF;
          DELETE FROM app.pricing_history
            WHERE created_at < now() - make_interval(days => days);
          GET DIAGNOSTICS deleted = ROW_COUNT;
          RETURN deleted;
        END
        $$
        """  # noqa: S608 -- constant, no user input
    )
    # The schema's default privileges grant EXECUTE on new functions to
    # app_rw and app_ro (0001): only the application role may prune.
    op.execute("REVOKE ALL ON FUNCTION app.prune_pricing_history(integer) FROM PUBLIC, app_ro")
    op.execute("GRANT EXECUTE ON FUNCTION app.prune_pricing_history(integer) TO app_rw")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app.prune_pricing_history(integer)")
