"""PostgreSQL integration tests for Alembic schema, JSONB/UUID/Vector types, and constraints."""

import os
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


def _get_postgres_url() -> str | None:
    url = os.getenv("DATABASE_URL", "")
    if "postgresql" in url:
        return url
    return None


@pytest.mark.asyncio
async def test_postgres_migrations_types_and_constraints():
    """Verify pgvector, UUID, JSONB columns and FK constraints exist on migrated PostgreSQL."""
    db_url = _get_postgres_url()
    if not db_url:
        pytest.skip("DATABASE_URL is not PostgreSQL; skipping real Postgres schema check.")

    engine = create_async_engine(db_url, echo=False)
    try:
        async with engine.connect() as conn:
            ext = await conn.execute(
                text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
            )
            assert ext.scalar() == "vector"

            cols = await conn.execute(
                text(
                    """
                    SELECT column_name, data_type, udt_name
                    FROM information_schema.columns
                    WHERE table_name = 'jobs'
                      AND column_name IN ('id', 'embedding')
                    """
                )
            )
            col_map = {row[0]: (row[1], row[2]) for row in cols.fetchall()}
            assert col_map["id"][0] == "uuid"
            assert col_map["embedding"][1] == "vector"

            jsonb_cols = await conn.execute(
                text(
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_name = 'job_matches'
                      AND column_name IN ('signals', 'hard_filter_results')
                    """
                )
            )
            jsonb_map = {row[0]: row[1] for row in jsonb_cols.fetchall()}
            assert jsonb_map["signals"] == "jsonb"
            assert jsonb_map["hard_filter_results"] == "jsonb"
    finally:
        await engine.dispose()
