"""Merge the two parallel 009 heads into a single head.

009_rename_topdev_saramin and 009_audit_performance_indexes both branched from
008_refresh_tokens_and_rotation, leaving two heads. `alembic upgrade head`
fails when more than one head exists, which broke compose startup and CI.

This revision has no operations; it only re-links the two branches so that
`alembic upgrade head` resolves to one unambiguous target.

Revision ID: 010_merge_009_heads
Revises: 009_audit_performance_indexes, 009_rename_topdev_saramin
Create Date: 2026-12-13 00:00:00.000000

"""
from typing import Sequence, Union


revision: str = "010_merge_009_heads"
down_revision: Union[str, Sequence[str], None] = (
    "009_audit_performance_indexes",
    "009_rename_topdev_saramin",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """No schema changes: this revision only merges the two 009 branches."""


def downgrade() -> None:
    """Downgrade only un-merges the branches; 009 itself is not reverted."""
