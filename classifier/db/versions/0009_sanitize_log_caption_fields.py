"""Allow caption fields in sanitize_log.field (CAP-001.D6, R-SAN-6).

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REFUSED = "Downgrade refused: sanitize_log rows with a caption field exist."
_OLD = "field in ('filename', 'path_segment') or field ~ '^exif:[A-Za-z][A-Za-z0-9_:-]{0,63}$'"
_NEW = (
    "field in ('filename', 'path_segment', 'caption:subject', 'caption:detail', "
    "'caption:caption', 'caption:tag') "
    "or field ~ '^exif:[A-Za-z][A-Za-z0-9_:-]{0,63}$'"
)


def upgrade() -> None:
    op.drop_constraint("sanitize_log_field", "sanitize_log", type_="check")
    op.create_check_constraint("sanitize_log_field", "sanitize_log", _NEW)


def downgrade() -> None:
    # As DB-005.D1: never rewrite a row; refuse while one holds a caption field.
    held = (
        op.get_bind()
        .execute(sa.text("select exists (select 1 from sanitize_log where field like 'caption:%')"))
        .scalar()
    )
    if held:
        raise RuntimeError(_REFUSED)
    op.drop_constraint("sanitize_log_field", "sanitize_log", type_="check")
    op.create_check_constraint("sanitize_log_field", "sanitize_log", _OLD)
