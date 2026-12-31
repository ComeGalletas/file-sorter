"""Add sanitize_log.blocks_clearing (SAN-013.2; R-SAN-10, DOC-034.D2).

Whether a name or path redaction stops the file from being cleared. `sanitize_log` keeps no
matched text, so the sanitize node decides when it writes the row: a `regex` match that is
plainly a date or an id is written `false`. The column is `not null default true`, so every
row written before this revision, and every row a writer doesn't set, keeps blocking (fail
closed). The downgrade drops the column; the next sanitize run writes it again.

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sanitize_log",
        sa.Column("blocks_clearing", sa.Boolean, nullable=False, server_default=sa.text("true")),
    )


def downgrade() -> None:
    op.drop_column("sanitize_log", "blocks_clearing")
