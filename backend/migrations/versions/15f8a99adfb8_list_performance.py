"""list performance: composite indexes and stored page counts

* Composite indexes for the queries the list screens run (a project's bugs by status and recency,
  a run's results by status, a project's pages and test cases).
* `discovered_pages.counts`: element counts computed once, so listing pages never loads the large
  JSON columns. Existing rows are backfilled from their stored data.

Revision ID: 15f8a99adfb8
Revises: f3f4910af428
Create Date: 2026-12-02 09:32:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "15f8a99adfb8"
down_revision: str | Sequence[str] | None = "f3f4910af428"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_pages = sa.table(
    "discovered_pages",
    sa.column("id", sa.Integer),
    sa.column("links", sa.JSON),
    sa.column("forms", sa.JSON),
    sa.column("buttons", sa.JSON),
    sa.column("inputs", sa.JSON),
    sa.column("console_errors", sa.JSON),
    sa.column("failed_requests", sa.JSON),
    sa.column("a11y_violations", sa.JSON),
    sa.column("counts", sa.JSON),
)


def _counts(row) -> dict[str, int]:
    forms = row.forms or []
    return {
        "links": len(row.links or []),
        "forms": len(forms),
        "buttons": len(row.buttons or []),
        "inputs": len(row.inputs or []) + sum(len(f.get("fields", [])) for f in forms),
        "console_errors": len(row.console_errors or []),
        "failed_requests": len(row.failed_requests or []),
        "a11y_violations": len(row.a11y_violations or []),
    }


def upgrade() -> None:
    with op.batch_alter_table("discovered_pages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("counts", sa.JSON(), nullable=True))

    conn = op.get_bind()
    for row in conn.execute(sa.select(_pages)).fetchall():
        conn.execute(sa.update(_pages).where(_pages.c.id == row.id).values(counts=_counts(row)))

    with op.batch_alter_table("discovered_pages", schema=None) as batch_op:
        batch_op.alter_column("counts", existing_type=sa.JSON(), nullable=False)
        batch_op.create_index("ix_pages_project_exploration", ["project_id", "exploration_id"], unique=False)
    with op.batch_alter_table("test_cases", schema=None) as batch_op:
        batch_op.create_index("ix_test_cases_project_category", ["project_id", "category"], unique=False)
    with op.batch_alter_table("test_executions", schema=None) as batch_op:
        batch_op.create_index("ix_test_executions_run_status", ["run_id", "status"], unique=False)
    with op.batch_alter_table("bugs", schema=None) as batch_op:
        batch_op.create_index("ix_bugs_project_status_seen", ["project_id", "status", "last_seen"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("bugs", schema=None) as batch_op:
        batch_op.drop_index("ix_bugs_project_status_seen")
    with op.batch_alter_table("test_executions", schema=None) as batch_op:
        batch_op.drop_index("ix_test_executions_run_status")
    with op.batch_alter_table("test_cases", schema=None) as batch_op:
        batch_op.drop_index("ix_test_cases_project_category")
    with op.batch_alter_table("discovered_pages", schema=None) as batch_op:
        batch_op.drop_index("ix_pages_project_exploration")
        batch_op.drop_column("counts")
