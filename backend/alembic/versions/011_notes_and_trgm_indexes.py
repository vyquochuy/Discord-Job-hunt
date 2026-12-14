"""Add persistent application notes and trigram search indexes on jobs.

- `application_logs.notes`: interview notes typed in the Web App were previously
  local-only and lost on reload.
- pg_trgm GIN indexes: `GET /api/v1/jobs?keyword=` uses leading-wildcard ILIKE,
  which cannot use a B-tree index and scans every row. Trigram indexes keep the
  quick keyword filter usable as the jobs table grows.

The revision id stays under 32 characters because `alembic_version.version_num`
is `VARCHAR(32)`. Every step is idempotent so a partially applied run can be
re-executed safely.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "011_notes_and_trgm_indexes"
down_revision: Union[str, Sequence[str], None] = "010_merge_009_heads"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TRIGRAM_INDEXES = (
    ("ix_jobs_title_trgm", "title"),
    ("ix_jobs_normalized_title_trgm", "normalized_title"),
    ("ix_jobs_company_trgm", "company_name"),
    ("ix_jobs_description_trgm", "description"),
)


def _column_exists(table: str, column: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return False
    return any(col["name"] == column for col in inspector.get_columns(table))


def upgrade() -> None:
    # IF NOT EXISTS keeps this safe when a previous run added the column but
    # failed while stamping the revision.
    if not _column_exists("application_logs", "notes"):
        op.add_column(
            "application_logs",
            sa.Column("notes", sa.Text(), nullable=True),
        )

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for index_name, column in TRIGRAM_INDEXES:
        op.create_index(
            index_name,
            "jobs",
            [column],
            unique=False,
            postgresql_using="gin",
            postgresql_ops={column: "gin_trgm_ops"},
            if_not_exists=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for index_name, _ in TRIGRAM_INDEXES:
            op.drop_index(index_name, table_name="jobs", if_exists=True)

    if _column_exists("application_logs", "notes"):
        op.drop_column("application_logs", "notes")
