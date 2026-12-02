"""The caption node's text half: sanitize on write and the ledger write (CAP-001.2.3, 2.4).

A VLM caption is free text about an image, so it takes the same rules as a file name
(literal, regex, entity; CAP-001.D1, R-SAN-4) before anything is stored. These functions take
plain fields, so the raw answer is only ever a local value of the caller: it never enters the
graph state, the ledger or a log. What is stored is `files.caption` (`subject`, `detail`,
`caption`, `tags`, `prompt_version`; CAP-001.D3) and one `sanitize_log` row per redaction with
the HMAC `before_hash` and never the raw value (R-SAN-6, CAP-001.D6).

Logs carry short hashes, counts and fixed reasons only (DOC-007.D1). Errors are fixed text,
raised outside the `except` block so `__cause__` and `__context__` stay None. Nothing here
commits: `run` commits once per node (PIPE-001.D3).
"""

from dataclasses import dataclass, field

import psycopg
from psycopg.types.json import Jsonb

from classifier.graph.errors import register_reasons
from classifier.sanitize.rules import EntityFn, Redaction, Rules, sanitize_text

# CAP-001.D6: the four `sanitize_log.field` values migration 0009 allows.
FIELD_SUBJECT = "caption:subject"
FIELD_DETAIL = "caption:detail"
FIELD_CAPTION = "caption:caption"
FIELD_TAG = "caption:tag"

CAPTION_EMPTY = "caption_empty_after_sanitize"  # CAP-001.D1: nothing left to store
CAPTION_LEDGER_REJECTED = "caption_ledger_rejected"
register_reasons((CAPTION_EMPTY, CAPTION_LEDGER_REJECTED))  # SAN-003.D2

_CLASSIFIED = "classified"
_CLEAR_CAPTION_LOG = "delete from sanitize_log where source_hash = %s and field like 'caption:%%'"
_INSERT_LOG = """
insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)
values (%s, %s, %s, %s, %s)
"""
_CAPTIONED = """
update files
   set status = 'captioned', caption = %s, error = null, updated_at = now()
 where source_hash = %s and status = 'classified'
"""


class CaptionEmptyError(Exception):
    """The caption was redacted down to nothing (CAP-001.D1). Fixed text only."""

    reason = CAPTION_EMPTY

    def __init__(self) -> None:
        super().__init__(CAPTION_EMPTY)


class CaptionLedgerRejected(Exception):
    """The database refused the caption write. Fixed text only: its message may hold the text."""

    reason = CAPTION_LEDGER_REJECTED

    def __init__(self) -> None:
        super().__init__(CAPTION_LEDGER_REJECTED)


@dataclass(frozen=True)
class CaptionFields:
    """One caption's text, raw or sanitized. Every text field is `repr=False`: it is a model's
    description of an image and may hold what a rule is there to remove."""

    subject: str = field(repr=False)
    detail: str = field(repr=False)
    caption: str = field(repr=False)
    tags: tuple[str, ...] = field(repr=False)
    prompt_version: str  # CAP-001.D3: the effective version, not text about the image

    def __str__(self) -> str:
        return repr(self)


def sanitize_caption(
    raw: CaptionFields, rules: Rules, entity: EntityFn | None = None
) -> tuple[CaptionFields, list[Redaction]]:
    """Redact every text field of `raw` (CAP-001.D1) and return it with the redactions.

    A tag that ends up empty is dropped. A caption that ends up empty raises
    `CaptionEmptyError`: the row errors rather than storing nothing. An entity backend that
    can't answer raises `EntityUnavailableError`, so no caption is stored unsanitized.
    """
    redactions: list[Redaction] = []

    def clean(text: str, field_name: str) -> str:
        done, found = sanitize_text(text, field_name, rules, entity)
        redactions.extend(found)
        return done.strip()

    subject = clean(raw.subject, FIELD_SUBJECT)
    detail = clean(raw.detail, FIELD_DETAIL)
    caption = clean(raw.caption, FIELD_CAPTION)
    tags = tuple(t for t in (clean(tag, FIELD_TAG) for tag in raw.tags) if t)
    if not caption:
        raise CaptionEmptyError
    return CaptionFields(subject, detail, caption, tags, raw.prompt_version), redactions


def write_caption(
    conn: psycopg.Connection,
    source_hash: str,
    clean: CaptionFields,
    redactions: list[Redaction],
) -> bool:
    """Store a sanitized caption and move the row `classified` → `captioned` (CAP-001.D3).

    One savepoint: the row's earlier `caption:*` log rows are replaced by this write's (a retry
    never doubles them; the name's rows stay), then the caption and the status are set. Returns
    False when the row is no longer `classified` (another run got there first): nothing is
    written then. A database error raises `CaptionLedgerRejected`, unchained.
    """
    stored = {
        "subject": clean.subject,
        "detail": clean.detail,
        "caption": clean.caption,
        "tags": list(clean.tags),
        "prompt_version": clean.prompt_version,
    }
    moved = 0
    rejected = False
    try:
        with conn.transaction():  # a savepoint: run's transaction is already open
            moved = conn.execute(_CAPTIONED, (Jsonb(stored), source_hash)).rowcount
            if moved == 1:
                conn.execute(_CLEAR_CAPTION_LOG, (source_hash,))
                if redactions:
                    with conn.cursor() as cursor:
                        cursor.executemany(
                            _INSERT_LOG,
                            [
                                (source_hash, r.rule_id, r.field, r.before_hash, r.after_value)
                                for r in redactions
                            ],
                        )
    except psycopg.Error:
        rejected = True  # acted on below, outside the handler: the text may hold values
    if rejected:
        raise CaptionLedgerRejected
    return moved == 1
