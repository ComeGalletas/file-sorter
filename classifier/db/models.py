"""SQLAlchemy 2.0 models mirroring the Alembic migrations (DESIGN.md §5).

Check constraints are mirrored for the reader; autogenerate doesn't compare them, so the
db-tier migration tests check them against the database.
"""

import enum
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    REAL,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class FileStatus(enum.Enum):
    """The only pipeline checkpoint (DESIGN §5, P-4). Order is the pipeline order."""

    queued = "queued"
    sanitized = "sanitized"
    classified = "classified"
    captioned = "captioned"
    resolved = "resolved"
    named = "named"
    proposed = "proposed"
    filed = "filed"
    skipped = "skipped"
    error = "error"
    deleted = "deleted"


# "Unsorted" is a format, not a status: review is needs_review + review_reason (§5).
REVIEW_REASONS = ("unsorted", "ambiguous_reference", "nsfw_disagreement", "thin_name")
# R-SAN-10: the privacy check's face answer (SAN-010.2).
REAL_FACE_VALUES = ("none", "real", "identifiable")


class File(Base):
    """One ledger row per distinct source hash (R-ING-1)."""

    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint(
            "review_reason in ('unsorted', 'ambiguous_reference', 'nsfw_disagreement', "
            "'thin_name')",
            name="files_review_reason",
        ),
        CheckConstraint("real_face in ('none', 'real', 'identifiable')", name="files_real_face"),
        CheckConstraint(
            "nsfw_level in ('safe', 'suggestive', 'nudity', 'explicit')", name="files_nsfw_level"
        ),
        Index("ix_files_status", "status"),
        Index("ix_files_short_hash", "short_hash"),
    )

    # Filled at ingest.
    source_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    short_hash: Mapped[str] = mapped_column(String(8))
    # DOC-004.D3 / ING-001.D2: the container path (/source/...) is allowed here, nowhere else.
    source_path: Mapped[str] = mapped_column(Text)
    duplicate_paths: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )  # R-ING-7
    source_mtime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ext: Mapped[str] = mapped_column(String(16))
    status: Mapped[FileStatus] = mapped_column(
        Enum(FileStatus, name="file_status", values_callable=lambda e: [m.value for m in e]),
        server_default=FileStatus.queued.value,
    )
    needs_review: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # ORM-level onupdate: only updates made through SQLAlchemy refresh it; raw SQL must set it.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Filled by later milestones, nullable until then.
    branch: Mapped[str | None] = mapped_column(String(16))
    nsfw_score: Mapped[float | None] = mapped_column(Float)
    animated: Mapped[bool | None] = mapped_column(Boolean)
    format: Mapped[str | None] = mapped_column(Text)
    topic: Mapped[str | None] = mapped_column(Text)  # null = no topic, not "Unsorted"
    format_scores: Mapped[Any | None] = mapped_column(JSONB)  # top-k
    topic_scores: Mapped[Any | None] = mapped_column(JSONB)  # top-k
    caption: Mapped[Any | None] = mapped_column(JSONB)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    reference_id: Mapped[int | None] = mapped_column(BigInteger)  # no FK until `references`
    template: Mapped[str | None] = mapped_column(Text)
    proposed_path: Mapped[str | None] = mapped_column(Text)
    output_path: Mapped[str | None] = mapped_column(Text)
    output_hash: Mapped[str | None] = mapped_column(String(64))
    review_reason: Mapped[str | None] = mapped_column(Text)
    has_sensitive_text: Mapped[bool | None] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text)
    # SAN-001.D8: the sanitized stem; models get this, never source_path.
    original_sanitized: Mapped[str | None] = mapped_column(Text)
    # CLS-002.D10: the SigLIP image embedding of the sanitized copy.
    image_vec: Mapped[Any | None] = mapped_column(Vector(1152))
    # CLS-004.D3: the VLM's NSFW level; null until classified (DB-004.D1, no backfill).
    nsfw_level: Mapped[str | None] = mapped_column(Text)
    # DB-006.1: null = not rated (an older row); CLS-007.2 writes it.
    nsfw_traces: Mapped[bool | None] = mapped_column(Boolean)
    # SAN-010.2 (R-SAN-10): the privacy check's answers and prompt version; null until it runs.
    # No column holds the original reference: the original stem is never stored (DOC-027.D5).
    real_face: Mapped[str | None] = mapped_column(Text)
    personal_data: Mapped[bool | None] = mapped_column(Boolean)
    privacy_prompt_version: Mapped[str | None] = mapped_column(Text)


class SanitizeLog(Base):
    """One row per redaction (R-SAN-6). Original values are never stored, only hashed."""

    __tablename__ = "sanitize_log"
    __table_args__ = (
        # SAN-001.1's RuleId; SAN-001.D12's `exif-strip-all` fits it.
        CheckConstraint("rule_id ~ '^[a-z0-9][a-z0-9_-]{0,63}$'", name="sanitize_log_rule_id"),
        # DB-002.D1; the tag part mirrors SAN-001.1's TagName.
        CheckConstraint(
            "field in ('filename', 'path_segment', 'caption:subject', 'caption:detail', "
            "'caption:caption', 'caption:tag', 'caption:colors', 'caption:clothing', "
            "'caption:setting', 'caption:reference') "
            "or field ~ '^exif:[A-Za-z][A-Za-z0-9_:-]{0,63}$'",
            name="sanitize_log_field",
        ),
        # SAN-001.D5: HMAC-SHA256 keyed with SANITIZE_LOG_KEY, lowercase hex.
        CheckConstraint("before_hash ~ '^[0-9a-f]{64}$'", name="sanitize_log_before_hash"),
        Index("ix_sanitize_log_source_hash", "source_hash"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # DB-002.D2: no cascade; a files row is never deleted (`deleted` is a status).
    source_hash: Mapped[str] = mapped_column(
        String(64), ForeignKey("files.source_hash", name="fk_sanitize_log_source_hash_files")
    )
    rule_id: Mapped[str] = mapped_column(String(64))
    field: Mapped[str] = mapped_column(String(70))
    before_hash: Mapped[str] = mapped_column(String(64))
    after_value: Mapped[str | None] = mapped_column(Text)  # the replacement token only
    # SAN-013.2: false only for a name or path regex match that is plainly a date or an id
    # (R-SAN-10, DOC-034.D2); true by default, so older rows keep blocking the clearing.
    blocks_clearing: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Category(Base):
    """One category on one axis (DESIGN §5, R-CLS-0). `files.format`/`topic` hold names, no FK.

    `min_score` is a SigLIP-era column: kept, but unread on the VLM path (CLS-004.D7, DOC-009.D3).
    """

    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint("axis in ('format', 'topic')", name="categories_axis"),
        CheckConstraint("branch in ('any', 'safe', 'nsfw')", name="categories_branch"),
        CheckConstraint(
            "description is null or (description ~ '[^[:space:]]' "
            "and char_length(description) <= 200 and description !~ '[\\x01-\\x1f\\x7f]')",
            name="categories_description",
        ),
        UniqueConstraint("axis", "name", name="uq_categories_axis_name"),
        # FOP-002.D4: siblings differ by case-insensitive folder; top-level counts as parent 0.
        Index(
            "uq_categories_axis_parent_folder",
            "axis",
            text("coalesce(parent_id, 0)"),
            text("lower(folder)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    axis: Mapped[str] = mapped_column(String(8))
    name: Mapped[str] = mapped_column(Text)
    folder: Mapped[str] = mapped_column(Text)
    min_score: Mapped[float | None] = mapped_column(REAL)  # null = axis default (DB-003.D3)
    branch: Mapped[str] = mapped_column(String(8), server_default="any")  # R-CLS-6
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", name="fk_categories_parent_id_categories")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # DB-006.1: the human's private wording; never in a repr, log or error.
    description: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:
        # Names, folders and descriptions can be user-added: out of logs and tracebacks.
        return f"Category(id={self.id!r}, axis={self.axis!r})"


class CategoryPrompt(Base):
    """One SigLIP prompt of a category; `position` follows the seed's table order (DB-003.D4).

    The table is kept but unread on the VLM path (CLS-004.D7, DOC-009.D3).
    """

    __tablename__ = "category_prompts"
    __table_args__ = (
        UniqueConstraint("category_id", "position", name="uq_category_prompts_category_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey(
            "categories.id", name="fk_category_prompts_category_id_categories", ondelete="CASCADE"
        )
    )
    position: Mapped[int] = mapped_column(Integer)
    prompt: Mapped[str] = mapped_column(Text)  # a hand-tuned value (CLAUDE.md §1.7)

    def __repr__(self) -> str:
        return f"CategoryPrompt(category_id={self.category_id!r}, position={self.position!r})"


# DB-007.1: the run kinds and states, in the order the migration's CHECKs list them.
RUN_KINDS = ("dry_run", "sort", "watch", "reclassify")
RUN_STATES = ("running", "finished", "failed")
# DB-007.D3: the only top-level keys of `runs.counts`, and the closed set of `runs.error`.
RUN_NODES = ("ingest", "sanitize", "classify", "caption", "retrieve", "name", "fileops")
RUN_ERRORS = (
    "sanitize_config", "work_dir", "classify_config", "classify_rules",
    "vision", "ollama", "database", "interrupted", "internal",
)  # fmt: skip
# DB-007.D3: an inner key of `runs.counts` (a count's field name).
RUN_COUNT_FIELD = r"^[a-z][a-z_]{0,31}$"


def _counts_check(path: str) -> str:
    # Mirrors 0007: the jsonpath runs only on an object; runs_counts_object refuses the rest.
    return (
        "case when jsonb_typeof(counts) = 'object' "
        f"then not jsonb_path_exists(counts, '{path}') else true end"
    )


class Run(Base):
    """One command run (R-API-6, C-11). Holds no path or name: counts and a fixed code only."""

    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("kind in ('dry_run', 'sort', 'watch', 'reclassify')", name="runs_kind"),
        CheckConstraint("state in ('running', 'finished', 'failed')", name="runs_state"),
        CheckConstraint("jsonb_typeof(counts) = 'object'", name="runs_counts_object"),
        # DB-007.D3: counts is {node: {field: number}}; error is a closed set.
        CheckConstraint(
            _counts_check(f'$.keyvalue() ? (!(@.key like_regex "^({"|".join(RUN_NODES)})$"))'),
            name="runs_counts_nodes",
        ),
        CheckConstraint(
            _counts_check('$.* ? (@.type() != "object")'), name="runs_counts_node_objects"
        ),
        CheckConstraint(
            _counts_check(
                '$.* ? (@.type() == "object").keyvalue() '
                f'? (!(@.key like_regex "{RUN_COUNT_FIELD}"))'
            ),
            name="runs_counts_fields",
        ),
        CheckConstraint(
            _counts_check('strict $.* ? (@.type() == "object").* ? (@.type() != "number")'),
            name="runs_counts_numbers",
        ),
        CheckConstraint(
            "error in (" + ", ".join(f"'{e}'" for e in RUN_ERRORS) + ")", name="runs_error_code"
        ),
        # DB-007.D2: the state, finished_at and error agree.
        CheckConstraint(
            "(state = 'running') = (finished_at is null)", name="runs_finished_iff_done"
        ),
        CheckConstraint("error is null or state = 'failed'", name="runs_error_only_failed"),
        CheckConstraint(
            "finished_at is null or finished_at >= started_at", name="runs_finished_after_start"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, server_default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)


# DB-009.1: the template-assignment scopes, in the order the migration's CHECK lists them.
TEMPLATE_SCOPES = ("global", "category")


class NamingTemplate(Base):
    """One naming template, built-in or user-added (DESIGN §5, R-NAME-1).

    Built-ins are mutable in the schema; CLI-010 refuses changes to them (DB-009.D2).
    """

    __tablename__ = "naming_templates"
    __table_args__ = (
        CheckConstraint("name ~ '^[a-z][a-z0-9-]{0,31}$'", name="naming_templates_name"),
        # One line of 1-200 characters, not blank; no C0 control, DEL, NEL, LS or PS.
        CheckConstraint(
            "char_length(template) between 1 and 200 and template ~ '[^[:space:]]' "
            "and template !~ '[\\x01-\\x1f\\x7f\\u0085\\u2028\\u2029]'",
            name="naming_templates_template",
        ),
        UniqueConstraint("name", name="uq_naming_templates_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text)
    template: Mapped[str] = mapped_column(Text)
    builtin: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:
        # A user's name and template are user text: out of logs and tracebacks (privacy item 19).
        return f"NamingTemplate(id={self.id!r}, builtin={self.builtin!r})"


class TemplateAssignment(Base):
    """The template used globally, or for one category (R-NAME-1; DB-009.D1 seeds the global).

    At most one global row and at most one per category. NAME-002.D3 resolves topic, then
    format, then global, then `naming.default_template`.
    """

    __tablename__ = "template_assignments"
    __table_args__ = (
        CheckConstraint("scope in ('global', 'category')", name="template_assignments_scope"),
        CheckConstraint(
            "(scope = 'global') = (category_id is null)",
            name="template_assignments_scope_category",
        ),
        UniqueConstraint("category_id", name="uq_template_assignments_category_id"),
        Index(
            "uq_template_assignments_global",
            "scope",
            unique=True,
            postgresql_where=text("scope = 'global'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(Text)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "categories.id",
            name="fk_template_assignments_category_id_categories",
            ondelete="CASCADE",
        )
    )
    template_id: Mapped[int] = mapped_column(
        ForeignKey(
            "naming_templates.id",
            name="fk_template_assignments_template_id_naming_templates",
            ondelete="RESTRICT",
        )
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:
        return (
            f"TemplateAssignment(id={self.id!r}, scope={self.scope!r}, "
            f"category_id={self.category_id!r}, template_id={self.template_id!r})"
        )
