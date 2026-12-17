"""Put {reference} first in the descriptive built-in (NAME-008.2, R-NAME-1, R-NAME-7).

DOC-027.D4: `descriptive` becomes `{reference}_{subject}_{detail|max=40}`. The reference is the
caption's fictional one on a file the privacy check clears (R-SAN-10), and empty otherwise; an
empty value renders nothing and the separators collapse. The row is matched by `name` and
`builtin = true`, as 0010 did; nothing else changes, assignments included. A built-in a human
deleted while it was unassigned (DB-009.D2) matches no row and is not recreated. The downgrade
restores 0010's text.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here, not imported, so a later edit to classifier/naming/ can't change this revision.
NAME = "descriptive"
OLD = "{subject}_{detail|max=40}"  # 0010's text
NEW = "{reference}_{subject}_{detail|max=40}"

_SET = sa.text("update naming_templates set template = :template where name = :name and builtin")


def upgrade() -> None:
    op.get_bind().execute(_SET, {"name": NAME, "template": NEW})


def downgrade() -> None:
    op.get_bind().execute(_SET, {"name": NAME, "template": OLD})
