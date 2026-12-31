"""The caption node: `classified` → `captioned` (CAP-001.2, R-CAP-1, R-PIPE-1, P-2).

The node reads only the sanitized working copy `<results_root>/.work/<source_hash>.<ext>`, as
classify does, and sends the VLM pixels plus `files.original_sanitized` as the one hint
(CAP-001.D4). It captions by branch, the safe rows on `models.vlm_safe` and then the adult rows
on `models.vlm_nsfw` (both one resident model, Q-1), then sanitizes every caption in one batch
and writes it, so the text model loads once per run (CAP-001.D1). It never writes a file and
never commits; `run` commits once per node (PIPE-001.D3).

The text half is sanitize on write and the ledger write (CAP-001.2.3, 2.4). A VLM caption is
free text about an image, so it takes the same rules as a file name (literal, regex, entity;
CAP-001.D1, R-SAN-4) before anything is stored. The raw answer is only ever a local value of the
node: it never enters the graph state, the ledger or a log. What is stored is `files.caption`
(`subject`, `detail`, `caption`, `tags`, `prompt_version`; CAP-001.D3) and one `sanitize_log`
row per redaction with the HMAC `before_hash` and never the raw value (R-SAN-6, CAP-001.D6).

From M5 (CAP-005.2, R-SAN-10, R-CAP-5) the caption also holds `colors`, `clothing` and `setting`,
which take the full sanitize like every other field, and `reference`, which depends on whether
the file is cleared (`classifier.sanitize.clearing.cleared`, with `naming.fictional_names` on):
- **cleared:** `reference` takes the `literal` and `regex` rules only, and the caption model gets
  the original name's stem with only those rules applied, in place of `original_sanitized`
  (P-2's one exception). If those rules change the stem at all, a deterministic rule matched the
  name, so the file is treated as not cleared for this call (CAP-005.D8). The stem is a local
  of that one call: never stored, logged, shown, raised or put in a name;
- **not cleared:** the hint is `original_sanitized`, and `reference` is dropped before anything
  else, so it is never sanitized, logged or stored.

Logs carry short hashes, counts and fixed reasons only (DOC-007.D1). Errors are fixed text,
raised outside the `except` block so `__cause__` and `__context__` stay None. Nothing here
commits: `run` commits once per node (PIPE-001.D3).
"""

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING

import psycopg
from psycopg.types.json import Jsonb

from classifier.config import ModelsConfig
from classifier.graph.classify import (
    WORKING_COPY_UNREADABLE,
    WorkingCopyUnreadable,
    open_working_frames,
)
from classifier.graph.errors import mark_error, register_reasons
from classifier.graph.ingest_files import IMAGE_EXTENSIONS  # as sanitize_name splits it
from classifier.graph.sanitize import check_settings, check_work_dir
from classifier.models.ollama import OllamaClient
from classifier.models.siglip import BATCH_SIZE
from classifier.models.vlm_caption import UNANSWERED_REASON, Branch, vlm_caption
from classifier.models.vlm_classify import VlmImageError, VlmUnanswered
from classifier.sanitize.clearing import cleared, load_facts
from classifier.sanitize.entity import EntityUnavailableError, entity_detector
from classifier.sanitize.rules import (
    EntityFn,
    EntityRule,
    Redaction,
    Rules,
    load_rules,
    sanitize_stem,
    sanitize_text,
    sanitize_visual,
)

if TYPE_CHECKING:
    from classifier.graph.nodes import NodeContext

log = logging.getLogger(__name__)

# CAP-001.D6: the four `sanitize_log.field` values migration 0009 allows.
FIELD_SUBJECT = "caption:subject"
FIELD_DETAIL = "caption:detail"
FIELD_CAPTION = "caption:caption"
FIELD_TAG = "caption:tag"
# CAP-005.2 (R-CAP-5, R-SAN-6): the four values migration 0011 adds.
FIELD_COLORS = "caption:colors"
FIELD_CLOTHING = "caption:clothing"
FIELD_SETTING = "caption:setting"
FIELD_REFERENCE = "caption:reference"

CAPTION_EMPTY = "caption_empty_after_sanitize"  # CAP-001.D1: nothing left to store
CAPTION_LEDGER_REJECTED = "caption_ledger_rejected"
VLM_UNANSWERED = UNANSWERED_REASON  # "caption_vlm_unanswered"
UNKNOWN_BRANCH = "caption_unknown_branch"  # CAP-002.1: `files.branch` is not safe or nsfw
register_reasons(
    (CAPTION_EMPTY, CAPTION_LEDGER_REJECTED, VLM_UNANSWERED, UNKNOWN_BRANCH)
)  # SAN-003.D2

_CLASSIFIED = "classified"
BRANCHES = ("safe", "nsfw")  # the two values `files.branch` is meant to hold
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
    # CAP-005.2 (R-CAP-5): the visual fields (None from a pre-v3 prompt, which doesn't ask for
    # them), and the optional fictional reference (R-SAN-10).
    colors: str | None = field(default=None, repr=False)
    clothing: str | None = field(default=None, repr=False)
    setting: str | None = field(default=None, repr=False)
    reference: str | None = field(default=None, repr=False)

    def __str__(self) -> str:
        return repr(self)


def sanitize_caption(
    raw: CaptionFields, rules: Rules, entity: EntityFn | None = None, *, cleared: bool = False
) -> tuple[CaptionFields, list[Redaction]]:
    """Redact every text field of `raw` (CAP-001.D1) and return it with the redactions.

    A tag that ends up empty is dropped; a visual field that ends up empty is kept as `""`, and
    one the prompt didn't ask for (None) stays None. A
    caption that ends up empty raises `CaptionEmptyError`: the row errors rather than storing
    nothing. An entity backend that can't answer raises `EntityUnavailableError`, so no caption
    is stored unsanitized.

    `reference` (R-SAN-10): on a `cleared` file it takes the `literal` and `regex` rules only;
    otherwise it is dropped here, before any rule sees it, and never logged or stored.
    """
    redactions: list[Redaction] = []

    def clean(text: str, field_name: str, with_entity: EntityFn | None = entity) -> str:
        # R-SAN-12: a span of ordinary descriptive words is kept in every caption field
        done, found = sanitize_text(text, field_name, rules, with_entity, descriptive=True)
        redactions.extend(found)
        return done.strip()

    subject = clean(raw.subject, FIELD_SUBJECT)
    detail = clean(raw.detail, FIELD_DETAIL)
    caption = clean(raw.caption, FIELD_CAPTION)
    tags = tuple(t for t in (clean(tag, FIELD_TAG) for tag in raw.tags) if t)

    def visual(text: str | None, field_name: str) -> str | None:
        # DOC-030.D1 (SAN-011.1): whole field, then words, for the entity rule; the other
        # fields keep the single check.
        if text is None:
            return None
        done, found = sanitize_visual(text, field_name, rules, entity, descriptive=True)
        redactions.extend(found)
        return done.strip()  # lead on #353: "" stays ""

    colors = visual(raw.colors, FIELD_COLORS)
    clothing = visual(raw.clothing, FIELD_CLOTHING)
    setting = visual(raw.setting, FIELD_SETTING)
    reference = None
    if cleared and raw.reference:  # R-SAN-7's exception: deterministic rules only
        reference = clean(raw.reference, FIELD_REFERENCE, None) or None
    if not caption:
        raise CaptionEmptyError
    sanitized = CaptionFields(
        subject,
        detail,
        caption,
        tags,
        raw.prompt_version,
        colors,
        clothing,
        setting,
        reference,
    )
    return sanitized, redactions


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
        "colors": clean.colors,  # CAP-005.2 (R-CAP-5)
        "clothing": clean.clothing,
        "setting": clean.setting,
        "reference": clean.reference,  # null unless the file is cleared (R-SAN-10)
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


_CLASSIFIED_ROWS = """
select source_hash, short_hash, ext, original_sanitized, branch, source_path
  from files
 where status = 'classified'
 order by created_at, source_hash
"""


@dataclass(frozen=True)
class CaptionResult:
    """What one caption run did: counts and fixed reasons only (the CLI reads them)."""

    captioned: int = 0
    errored: int = 0
    by_reason: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def total(self) -> int:
        return self.captioned + self.errored


@dataclass(frozen=True)
class _Row:
    source_hash: str
    short_hash: str
    ext: str
    hint: str | None = field(repr=False)  # `original_sanitized`: the only name a model may see
    branch: str | None = field(repr=False)  # as stored: null or odd values are CAP-002.1's
    # The container path, read only to build a cleared file's hint (DOC-004.D3, P-2).
    source_path: str = field(repr=False)
    cleared: bool = False  # cleared() with naming.fictional_names on; computed, never stored


def name_hint(source_path: str, rules: Rules) -> str | None:
    """A cleared file's original stem, for the local caption model only (P-2's one exception).

    The stem is split from an image extension as `sanitize_name` does it (any other dotted tail
    stays, fail closed), and an image extension inside it stays out of the rules
    (`sanitize_stem`, SAN-013.1). Only the `literal` and `regex` rules run. If one of their
    redactions blocks the clearing, a deterministic rule matches the name, so the file must not
    count as cleared (R-SAN-10): None is returned, and the redactions are dropped, never logged
    (CAP-005.D8). A regex match that is plainly a date or an id doesn't block (SAN-013.2,
    DOC-034.D2): the stem is returned with its placeholder, never the matched text. None as
    well for an empty stem. The caller keeps the result in a local for one call and
    nowhere else.
    """
    path = PurePosixPath(source_path)
    stem = path.stem if path.suffix.lower() in IMAGE_EXTENSIONS else path.name
    if not stem.strip():
        return None
    done, found = sanitize_stem(stem, rules, None)
    if any(r.blocks_clearing for r in found) or (not found and done != stem):
        return None
    return done


def _caption_one(
    client: OllamaClient, model: str, work: Path, row: _Row, branch: Branch, rules: Rules
) -> tuple[CaptionFields, bool] | str:
    """One image's raw caption and whether the file counts as cleared for it, or the fixed
    reason it can't have one (CAP-001.2, CAP-005.2).

    `OllamaUnavailable` is not caught: it says nothing about this file, so it stops the node and
    `run` rolls it back, as in classify.
    """
    failure = None
    raw = None
    # P-2's one exception: a cleared file's deterministic-only stem, a local of this call only.
    hint = name_hint(row.source_path, rules) if row.cleared else None
    is_cleared = hint is not None  # CAP-005.D8: a stem the rules change isn't cleared
    try:
        frames = open_working_frames(work, row.source_hash, row.ext)
        answer = vlm_caption(
            client, model, frames, hint=hint if is_cleared else row.hint, branch=branch
        )
        raw = CaptionFields(
            answer.subject,
            answer.detail,
            answer.caption,
            answer.tags,
            answer.prompt_version,
            answer.colors,
            answer.clothing,
            answer.setting,
            answer.reference,
        )
    except (WorkingCopyUnreadable, VlmImageError):
        failure = WORKING_COPY_UNREADABLE  # a frame won't decode: the copy is unreadable
    except VlmUnanswered:
        failure = VLM_UNANSWERED
    del hint  # never kept past the call
    if raw is None:
        return failure or VLM_UNANSWERED
    return raw, is_cleared


def _fail(conn: psycopg.Connection, row: _Row, reason: str, reasons: Counter[str]) -> None:
    mark_error(conn, row.source_hash, reason, from_statuses=(_CLASSIFIED,))
    reasons[reason] += 1
    log.warning("caption: %s error %s", row.short_hash, reason)


def caption(conn: psycopg.Connection, ctx: "NodeContext") -> CaptionResult:
    """Caption every `classified` row (R-CAP-1, R-PIPE-1, P-2, P-4).

    The settings, the rules and the work folder are checked before any row changes; a failure
    there raises and `run` rolls the node back. So does Ollama being unreachable. After that a
    file whose copy is unreadable, whose call gets no answer, whose sanitizing can't finish or
    whose caption is redacted to nothing, or whose branch is neither safe nor nsfw (CAP-002.1),
    goes to `error` and the batch goes on. A re-run finds no
    `classified` row and touches nothing.
    """
    if conn.autocommit:
        raise ValueError("the caption node needs run's transaction (PIPE-001.D3)")
    config = ctx.config
    check_settings(config)  # SAN-001.D6: the sanitizer backend, as sanitize checks it
    fetched = conn.execute(_CLASSIFIED_ROWS).fetchall()
    if not fetched:  # a re-run: nothing classified, nothing touched (P-4)
        log.info("caption: 0 captioned, 0 error")
        return CaptionResult()
    rules = load_rules(config.sanitizer.rules_file)
    # R-SAN-10: cleared() decides, per file; naming.fictional_names off clears nothing.
    facts = load_facts(conn, [str(h) for h, *_ in fetched], rules)
    on = config.naming.fictional_names
    rows = [
        _Row(
            str(h),
            str(short),
            str(ext),
            None if hint is None else str(hint),
            None if branch is None else str(branch),  # str(None) would read as a branch name
            str(source_path),
            on and str(h) in facts and cleared(facts[str(h)]),
        )
        for h, short, ext, hint, branch, source_path in fetched
    ]
    work = check_work_dir(ctx.source_root, ctx.results_root)
    reasons: Counter[str] = Counter()
    with OllamaClient.from_env(transport=ctx.ollama_transport) as client:
        entity = entity_detector(config, client) if rules.of_type(EntityRule) else None
        pending = _caption_batches(conn, rows, work, config.models, client, rules, reasons)
        captioned = _sanitize_and_write(conn, pending, rules, entity, reasons)
    result = CaptionResult(
        captioned, sum(reasons.values()), MappingProxyType(dict(sorted(reasons.items())))
    )
    log.info("caption: %d captioned, %d error", result.captioned, result.errored)
    return result


def _caption_batches(
    conn: psycopg.Connection,
    rows: Sequence[_Row],
    work: Path,
    models: ModelsConfig,
    client: OllamaClient,
    rules: Rules,
    reasons: Counter[str],
) -> list[tuple[_Row, CaptionFields, bool]]:
    """The raw captions, safe rows first and then adult rows (CAP-001.D1), each with whether
    the file counted as cleared for its call (CAP-005.D8). Memory only."""
    pending: list[tuple[_Row, CaptionFields, bool]] = []
    for row in rows:
        if row.branch not in BRANCHES:  # CAP-002.1: never a guessed branch's prompt or model
            _fail(conn, row, UNKNOWN_BRANCH, reasons)
    for branch, model in (("safe", models.vlm_safe), ("nsfw", models.vlm_nsfw)):
        mine = [r for r in rows if r.branch == branch]
        for start in range(0, len(mine), BATCH_SIZE):  # bounds the decoded pixels held at once
            for row in mine[start : start + BATCH_SIZE]:
                got = _caption_one(client, model, work, row, branch, rules)
                if isinstance(got, str):
                    _fail(conn, row, got, reasons)
                else:
                    pending.append((row, *got))
    return pending


def _sanitize_and_write(
    conn: psycopg.Connection,
    pending: Sequence[tuple[_Row, CaptionFields, bool]],
    rules: Rules,
    entity: EntityFn | None,
    reasons: Counter[str],
) -> int:
    captioned = 0
    for row, raw, is_cleared in pending:
        failure = None
        written = False
        try:
            clean, redactions = sanitize_caption(raw, rules, entity, cleared=is_cleared)
            written = write_caption(conn, row.source_hash, clean, redactions)
        except EntityUnavailableError as error:
            failure = error.reason  # fixed text; no unsanitized fallback (CAP-001.D1, SAN-005.D2)
        except CaptionEmptyError:
            failure = CAPTION_EMPTY
        except CaptionLedgerRejected:
            failure = CAPTION_LEDGER_REJECTED
        if failure is not None:
            _fail(conn, row, failure, reasons)
        elif written:  # False: no longer `classified`, another run got there first
            captioned += 1
    return captioned
