"""Drop {seq} from the descriptive, reference and dated built-in rows (NAME-006.2, R-NAME-1).

DOC-026.D2: only `category-seq` numbers every file; the other built-ins get a number only when
the name is taken (R-NAME-6). The rows are matched by `name` and `builtin = true`; nothing else
changes, assignments included (NAME-006.D2). A built-in a human deleted while it was unassigned
(DB-009.D2 allows it) matches no row and is not recreated. The downgrade restores 0008's text.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here, not imported, so a later edit to classifier/naming/ can't change this revision.
# name -> (0008's text, the new text)
CHANGES: tuple[tuple[str, str, str], ...] = (
    ("descriptive", "{subject}_{detail|max=40}_{seq:3}", "{subject}_{detail|max=40}"),
    ("reference", "{reference|or={subject}}_{seq:3}", "{reference|or={subject}}"),
    ("dated", "{date}_{subject}_{seq:3}", "{date}_{subject}"),
)

_SET = sa.text("update naming_templates set template = :template where name = :name and builtin")


def upgrade() -> None:
    bind = op.get_bind()
    for name, _old, new in CHANGES:
        bind.execute(_SET, {"name": name, "template": new})


def downgrade() -> None:
    bind = op.get_bind()
    for name, old, _new in CHANGES:
        bind.execute(_SET, {"name": name, "template": old})
