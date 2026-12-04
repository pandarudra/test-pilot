"""Record whether each run's browser was isolated by the operating system

Revision ID: e6a8c0d2f4b5
Revises: d5f7b9c1e3a4

One nullable column. Null means "recorded before isolation existed": it is never guessed.
"""

import sqlalchemy as sa
from alembic import op

revision = "e6a8c0d2f4b5"
down_revision = "d5f7b9c1e3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_runs", sa.Column("os_isolated", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("test_runs", "os_isolated")
