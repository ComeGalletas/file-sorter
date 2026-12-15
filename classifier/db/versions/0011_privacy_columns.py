"""Add the privacy columns, the new caption fields and thin_name (SAN-010.2; DOC-027).

- `files.real_face` (`none | real | identifiable`), `files.personal_data` and
  `files.privacy_prompt_version`: the privacy check's answers and its prompt version
  (R-SAN-10, R-NAME-11, R-CAP-3). All nullable: null until the check runs on a row.
- `files.review_reason` gains `thin_name` (R-NAME-14).
- `sanitize_log.field` gains the caption's visual fields and its reference (R-CAP-5, R-SAN-6).

There is no column for the original reference: the original stem is never stored
(DOC-027.D5). The downgrade never rewrites a row (DB-005.D1): it refuses while a row holds
`thin_name` or one of the new fields. It drops the privacy columns without refusing, since a
`reclassify` recomputes them (SAN-010.D6).

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REFUSED_REASON = "Downgrade refused: rows with review_reason thin_name exist."
_REFUSED_FIELD = "Downgrade refused: sanitize_log rows with a new caption field exist."

# Frozen here, not imported, so a later edit to models.py can't change this revision.
_REAL_FACE = "real_face in ('none', 'real', 'identifiable')"
_REASON_OLD = "review_reason in ('unsorted', 'ambiguous_reference', 'nsfw_disagreement')"
_REASON_NEW = (
    "review_reason in ('unsorted', 'ambiguous_reference', 'nsfw_disagreement', 'thin_name')"
)
_EXIF = "field ~ '^exif:[A-Za-z][A-Za-z0-9_:-]{0,63}$'"
_FIELD_OLD = (
    "field in ('filename', 'path_segment', 'caption:subject', 'caption:detail', "
    f"'caption:caption', 'caption:tag') or {_EXIF}"
)
NEW_FIELDS = ("caption:colors", "caption:clothing", "caption:setting", "caption:reference")
_FIELD_NEW = (
    "field in ('filename', 'path_segment', 'caption:subject', 'caption:detail', "
    "'caption:caption', 'caption:tag', 'caption:colors', 'caption:clothing', "
    f"'caption:setting', 'caption:reference') or {_EXIF}"
)


def upgrade() -> None:
    op.add_column("files", sa.Column("real_face", sa.Text))
    op.add_column("files", sa.Column("personal_data", sa.Boolean))
    op.add_column("files", sa.Column("privacy_prompt_version", sa.Text))
    op.create_check_constraint("files_real_face", "files", _REAL_FACE)
    op.drop_constraint("files_review_reason", "files", type_="check")
    op.create_check_constraint("files_review_reason", "files", _REASON_NEW)
    op.drop_constraint("sanitize_log_field", "sanitize_log", type_="check")
    op.create_check_constraint("sanitize_log_field", "sanitize_log", _FIELD_NEW)


def _held(sql: str, params: dict[str, object] | None = None) -> bool:
    return bool(op.get_bind().execute(sa.text(sql), params or {}).scalar())


def downgrade() -> None:
    if _held("select exists (select 1 from files where review_reason = 'thin_name')"):
        raise RuntimeError(_REFUSED_REASON)
    if _held(
        "select exists (select 1 from sanitize_log where field = any(:fields))",
        {"fields": list(NEW_FIELDS)},
    ):
        raise RuntimeError(_REFUSED_FIELD)
    op.drop_constraint("sanitize_log_field", "sanitize_log", type_="check")
    op.create_check_constraint("sanitize_log_field", "sanitize_log", _FIELD_OLD)
    op.drop_constraint("files_review_reason", "files", type_="check")
    op.create_check_constraint("files_review_reason", "files", _REASON_OLD)
    op.drop_constraint("files_real_face", "files", type_="check")
    op.drop_column("files", "privacy_prompt_version")
    op.drop_column("files", "personal_data")
    op.drop_column("files", "real_face")
