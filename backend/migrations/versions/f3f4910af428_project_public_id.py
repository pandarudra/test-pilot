"""project public id

Projects get a random UUID that is the only id exposed in URLs and the API; the integer primary key
stays internal. Existing rows are backfilled, so this is safe on a database that already has projects.

Revision ID: f3f4910af428
Revises: b07b499bdd9e
Create Date: 2026-12-02 08:58:37.161235

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3f4910af428"
down_revision: str | Sequence[str] | None = "b07b499bdd9e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("public_id", sa.String(length=36), nullable=True))

    conn = op.get_bind()
    for (row_id,) in conn.execute(sa.text("SELECT id FROM projects")).fetchall():
        conn.execute(sa.text("UPDATE projects SET public_id = :uid WHERE id = :id"), {"uid": str(uuid.uuid4()), "id": row_id})

    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.alter_column("public_id", existing_type=sa.String(length=36), nullable=False)
        batch_op.create_index(batch_op.f("ix_projects_public_id"), ["public_id"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_projects_public_id"))
        batch_op.drop_column("public_id")
