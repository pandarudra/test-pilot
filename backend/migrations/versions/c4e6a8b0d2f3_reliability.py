"""reliability: attempts and reproducibility per execution, flaky counter, bug classification and confidence

Revision ID: c4e6a8b0d2f3
Revises: a1c3d5e7f901
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e6a8b0d2f3"
down_revision: str | Sequence[str] | None = "a1c3d5e7f901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("test_runs", sa.Column("flaky", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("test_executions", sa.Column("attempts", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("test_executions", sa.Column("reproducibility", sa.String(20), nullable=True))
    op.add_column("bugs", sa.Column("classification", sa.String(20), nullable=False, server_default="suspected"))
    op.add_column("bugs", sa.Column("confidence", sa.Float(), nullable=True))
    # Bugs filed before re-verification existed were never reproduced on purpose: they stay "suspected".
    # Questions are what they always were.
    op.execute("UPDATE bugs SET classification = 'needs_clarification' WHERE status = 'needs_review'")


def downgrade() -> None:
    op.drop_column("bugs", "confidence")
    op.drop_column("bugs", "classification")
    op.drop_column("test_executions", "reproducibility")
    op.drop_column("test_executions", "attempts")
    op.drop_column("test_runs", "flaky")
