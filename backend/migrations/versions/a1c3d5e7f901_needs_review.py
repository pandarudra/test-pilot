"""needs-review tier: run counter, bug proposal/answer, recorded journeys

Revision ID: a1c3d5e7f901
Revises: 15f8a99adfb8
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1c3d5e7f901"
down_revision: str | Sequence[str] | None = "15f8a99adfb8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("test_runs", sa.Column("needs_review", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("bugs", sa.Column("proposal", sa.Text(), nullable=True))
    op.add_column("bugs", sa.Column("expected_behavior", sa.Text(), nullable=True))
    op.add_column("explorations", sa.Column("journeys", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("explorations", "journeys")
    op.drop_column("bugs", "expected_behavior")
    op.drop_column("bugs", "proposal")
    op.drop_column("test_runs", "needs_review")
