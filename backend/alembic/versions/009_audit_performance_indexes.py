"""Add performance indexes on jobs, application_logs, and refresh_tokens

Revision ID: 009_audit_performance_indexes
Revises: 008_refresh_tokens_and_rotation
Create Date: 2026-12-09 10:40:00.000000

"""
from typing import Sequence, Union
from alembic import op


revision: str = "009_audit_performance_indexes"
down_revision: Union[str, None] = "008_refresh_tokens_and_rotation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_jobs_status_created_at", "jobs", ["status", "created_at"], if_not_exists=True)
    op.create_index("ix_jobs_posted_at", "jobs", ["posted_at"], if_not_exists=True)
    op.create_index("ix_jobs_expires_at", "jobs", ["expires_at"], if_not_exists=True)
    op.create_index("ix_application_logs_channel", "application_logs", ["channel"], if_not_exists=True)
    op.create_index("ix_application_logs_cover_letter_id", "application_logs", ["cover_letter_id"], if_not_exists=True)
    op.create_index("ix_refresh_tokens_expires_at", "refresh_tokens", ["expires_at"], if_not_exists=True)


def downgrade() -> None:
    op.drop_index("ix_refresh_tokens_expires_at", table_name="refresh_tokens", if_exists=True)
    op.drop_index("ix_application_logs_cover_letter_id", table_name="application_logs", if_exists=True)
    op.drop_index("ix_application_logs_channel", table_name="application_logs", if_exists=True)
    op.drop_index("ix_jobs_expires_at", table_name="jobs", if_exists=True)
    op.drop_index("ix_jobs_posted_at", table_name="jobs", if_exists=True)
    op.drop_index("ix_jobs_status_created_at", table_name="jobs", if_exists=True)
