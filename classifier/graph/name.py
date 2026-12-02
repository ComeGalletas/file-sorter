"""The name node: `captioned` → `proposed` (NAME-002.1; R-NAME-1 to R-NAME-8, R-SAN-7, R-PIPE-2).

For each `captioned` row it picks a template (`classifier/naming/resolve.py`, NAME-002.D3), builds
the row's tokens from the ledger, renders the stem, makes the name unique, re-runs the sanitize
rules on the final name (NAME-002.D4) and writes `template`, `proposed_path` and status
`proposed`. `proposed_path` is relative to `results_root`: the result folder (NAME-002.D2, via
`result_folder`) plus the name.

Uniqueness is per target folder (R-NAME-6): the names already proposed in this run, those other
rows hold in the ledger at `proposed` or `filed`, and those already on disk under the folder in
`results_root`. The node only lists a folder, read-only, and never writes a file; a dry run
(M3 to M6) leaves `results_root` as it found it. It never commits; `run` commits once per node
(PIPE-001.D3).

The sanitize re-run applies the literal and regex rules. An `entity` rule needs a model call, so
it is skipped here: the caption node already sanitized the text the name is built from (R-CAP).

Logs carry short hashes, counts, fixed reasons and a template's *name* only (DOC-007.D1). Errors
are fixed text, raised outside the `except` block so `__cause__` and `__context__` stay None.
"""

import logging
import os
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import psycopg

from classifier.config import Config
from classifier.fileops.folders import FolderSyncError, topic_chain
from classifier.fileops.layout import LayoutError, result_folder
from classifier.graph.errors import mark_error, register_reasons
from classifier.models.classify_rules import CategoryRule
from classifier.naming.collisions import CollisionError, unique
from classifier.naming.resolve import TemplateTable, load_table, resolve
from classifier.naming.templates import Tokens, normalize, render
from classifier.sanitize.rules import FILENAME, Rules, load_rules, sanitize_text

if TYPE_CHECKING:
    from classifier.graph.nodes import NodeContext

log = logging.getLogger(__name__)

CAPTION_MISSING = "name_caption_missing"  # NAME-002.D6
FOLDER_FAILED = "name_folder_failed"
TARGET_UNREADABLE = "name_target_unreadable"
NAME_UNSTABLE = "name_unstable"
LEDGER_WRITE_FAILED = "name_ledger_write_failed"
register_reasons(
    (CAPTION_MISSING, FOLDER_FAILED, TARGET_UNREADABLE, NAME_UNSTABLE, LEDGER_WRITE_FAILED)
)  # SAN-003.D2: mark_error stores only fixed reasons

_CAPTIONED = ("captioned",)
_STABLE_PASSES = 4  # NAME-002.D4: re-sanitize after a suffix until the name stops changing

_ROWS = """
select source_hash, short_hash, ext, original_sanitized, source_mtime, branch, animated,
       format, topic, caption
  from files
 where status = 'captioned'
 order by created_at, source_hash
"""
_RULES = "select id, axis, name, folder, min_score, branch, parent_id from categories order by id"
_TAKEN = """
select proposed_path from files
 where status in ('proposed', 'filed') and proposed_path is not null
"""
_PROPOSED = """
update files
   set status = 'proposed', template = %s, proposed_path = %s, error = null, updated_at = now()
 where source_hash = %s and status = 'captioned'
"""


@dataclass(frozen=True)
class NameResult:
    """What one name run did: counts and fixed reasons only.

    `proposed` counts every row that reached `proposed`; `adult` and `fell_back` are subsets of
    it. `errored` rows are not in `proposed`.
    """

    proposed: int = 0
    adult: int = 0
    fell_back: int = 0
    errored: int = 0
    by_reason: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def total(self) -> int:
        return self.proposed + self.errored


@dataclass(frozen=True)
class _Row:
    source_hash: str
    short_hash: str
    ext: str
    original: str | None = field(repr=False)
    mtime: datetime = field(repr=False)
    branch: str
    animated: bool
    format: str | None = field(repr=False)
    topic: str | None = field(repr=False)
    caption: Any = field(repr=False)


@dataclass(frozen=True)
class _Caption:
    subject: str = field(repr=False)
    detail: str = field(repr=False)
    caption: str = field(repr=False)
    tags: tuple[str, ...] = field(repr=False)


def _caption(raw: object) -> _Caption | None:
    """The caption's four fields, or None when the row has no usable caption (NAME-002.D6)."""
    if not isinstance(raw, dict):
        return None
    subject, detail, text, tags = (raw.get(k) for k in ("subject", "detail", "caption", "tags"))
    if tags is None:
        tags = []
    if (
        not isinstance(subject, str)
        or not subject.strip()
        or not isinstance(text, str)
        or not text.strip()
        or not isinstance(detail, str | None)
        or not isinstance(tags, list)
        or not all(isinstance(t, str) for t in tags)
    ):
        return None
    return _Caption(subject, detail or "", text, tuple(tags))


class _Folders:
    """The names taken per target folder: this run's, the ledger's and the disk's (R-NAME-6)."""

    def __init__(self, results_root: Path, ledger: Mapping[str, set[str]]) -> None:
        self._root = results_root
        self._taken: dict[str, set[str]] = {k: set(v) for k, v in ledger.items()}
        self._listed: set[str] = set()

    def taken(self, folder: str) -> set[str] | None:
        """The names in `folder`, or None when it can't be listed (a file is in the way)."""
        names = self._taken.setdefault(folder, set())
        if folder not in self._listed:
            listed = _list(self._root / folder)
            if listed is None:
                return None
            names |= listed
            self._listed.add(folder)
        return names


def _list(path: Path) -> set[str] | None:
    """The entry names under `path`: empty when it doesn't exist, None on any other failure."""
    found: set[str] | None
    try:
        with os.scandir(path) as entries:
            found = {entry.name for entry in entries}
    except FileNotFoundError:
        found = set()
    except OSError:  # its message carries the path
        found = None
    return found


def _ledger_names(conn: psycopg.Connection) -> dict[str, set[str]]:
    taken: dict[str, set[str]] = {}
    for (proposed,) in conn.execute(_TAKEN).fetchall():
        path = PurePosixPath(str(proposed))
        taken.setdefault(path.parent.as_posix(), set()).add(path.name)
    return taken


def _load_rules(conn: psycopg.Connection) -> list[CategoryRule]:
    return [
        CategoryRule(
            id=int(i),
            axis=str(axis),
            name=str(name),
            folder=str(folder),
            min_score=None if score is None else float(score),
            branch=str(branch),
            parent_id=None if parent is None else int(parent),
        )
        for i, axis, name, folder, score, branch, parent in conn.execute(_RULES).fetchall()
    ]


def _folder_of(row: _Row, rules: list[CategoryRule], config: Config) -> str | None:
    """`[Adult/]<Topic|General>/<Format>[/Animated]` or `[Adult/]Unsorted` (NAME-002.D2), or None
    when the row's category was removed or the layout refuses it."""
    formats = {r.name: r for r in rules if r.axis == "format"}
    topics = {r.id: r for r in rules if r.axis == "topic"}
    by_name = {r.name: r for r in topics.values()}
    fmt = formats.get(row.format) if row.format is not None else None
    topic = by_name.get(row.topic) if row.topic is not None else None
    if fmt is None or (row.topic is not None and topic is None):
        return None
    folder: str | None = None
    try:
        chain = topic_chain(topic, topics) if topic is not None else []
        folder = result_folder(
            branch="nsfw" if row.branch == "nsfw" else "safe",
            topic_path=[t.folder for t in chain],
            format_folder=None if fmt.name == "unsorted" else fmt.folder,
            animated=row.animated,
            folders=config.folders,
            nsfw_root=config.nsfw.root,
        ).as_posix()
    except (LayoutError, FolderSyncError):
        folder = None
    return folder


def _final_name(
    stem: str,
    ext: str,
    taken: set[str],
    *,
    has_seq: bool,
    max_len: int,
    rules: Rules,
) -> str | None:
    """A unique name whose stem the sanitize rules leave alone (NAME-002.D4), or None.

    `unique()` may add a suffix after `render()` sanitized the stem, so the final stem is
    sanitized again; a change is normalized and made unique once more, up to `_STABLE_PASSES`.
    """
    final: str | None = None
    current = stem
    for _ in range(_STABLE_PASSES):
        try:
            name = unique(current, ext, taken, has_seq=has_seq, max_len=max_len)
        except CollisionError:
            return None
        base = name[: len(name) - len(ext)] if ext else name
        clean = normalize(sanitize_text(base, FILENAME, rules)[0])
        if clean == base:
            final = name
            break
        current = clean or base
    return final


def name(conn: psycopg.Connection, ctx: "NodeContext") -> NameResult:
    """Propose a name and path for every `captioned` row (R-NAME-1 to R-NAME-8, R-PIPE-2).

    The template table, the category rules and the sanitize rules are loaded before any row
    changes; a failure there raises and `run` rolls the node back. After that a row with a
    problem goes to `error` with a fixed reason and the batch goes on. A re-run finds no
    `captioned` row and touches nothing (P-4).
    """
    if conn.autocommit:
        raise ValueError("the name node needs run's transaction (PIPE-001.D3)")
    config = ctx.config
    fetched = conn.execute(_ROWS).fetchall()
    if not fetched:
        log.info("name: 0 proposed, 0 error")
        return NameResult()
    rows = [
        _Row(
            str(h),
            str(short),
            str(ext),
            None if original is None else str(original),
            mtime,
            str(branch),
            bool(animated),
            None if fmt is None else str(fmt),
            None if topic is None else str(topic),
            caption,
        )
        for h, short, ext, original, mtime, branch, animated, fmt, topic, caption in fetched
    ]
    table = load_table(conn, config.naming)
    rules = _load_rules(conn)
    sanitize_rules = load_rules(config.sanitizer.rules_file)
    folders = _Folders(ctx.results_root, _ledger_names(conn))
    return _batch(conn, rows, table, rules, sanitize_rules, folders, config)


def _batch(
    conn: psycopg.Connection,
    rows: list[_Row],
    table: TemplateTable,
    rules: list[CategoryRule],
    sanitize_rules: Rules,
    folders: _Folders,
    config: Config,
) -> NameResult:
    def clean(text: str) -> str:
        return sanitize_text(text, FILENAME, sanitize_rules)[0]

    proposed = adult = fell_back = 0
    reasons: Counter[str] = Counter()

    def fail(row: _Row, reason: str) -> None:
        mark_error(conn, row.source_hash, reason, from_statuses=_CAPTIONED)
        reasons[reason] += 1
        log.warning("name: %s error %s", row.short_hash, reason)

    for row in rows:
        caption = _caption(row.caption)
        if caption is None:
            fail(row, CAPTION_MISSING)
            continue
        folder = _folder_of(row, rules, config)
        if folder is None:
            fail(row, FOLDER_FAILED)
            continue
        taken = folders.taken(folder)
        if taken is None:
            fail(row, TARGET_UNREADABLE)
            continue
        chosen = resolve(table, format=row.format, topic=row.topic, branch=row.branch)
        if chosen.fell_back:  # NAME-002.D7: the template's name, never its text
            log.warning("name: %s template %s does not parse", row.short_hash, chosen.bad_name)
        tokens = Tokens(
            short_hash=row.short_hash,
            branch="nsfw" if row.branch == "nsfw" else "safe",
            animated=row.animated,
            subject=caption.subject,
            detail=caption.detail,
            caption=caption.caption,
            tags=caption.tags,
            format=row.format or "",
            topic=row.topic,
            original_sanitized=row.original or "",
            ext=row.ext,
            mtime=row.mtime,  # R-NAME-3: EXIF is stripped, so the ingest mtime is the date
        )
        stem = render(chosen.template, tokens, config=config.naming, sanitize=clean)
        ext = row.ext if row.ext.startswith(".") or not row.ext else f".{row.ext}"
        final = _final_name(
            stem,
            ext,
            taken,
            has_seq=chosen.template.has_seq,
            max_len=config.naming.max_len,
            rules=sanitize_rules,
        )
        if final is None:
            fail(row, NAME_UNSTABLE)
            continue
        written = 0
        rejected = False
        try:
            with conn.transaction():  # a savepoint: one bad row can't undo the others
                written = conn.execute(
                    _PROPOSED, (chosen.name, f"{folder}/{final}", row.source_hash)
                ).rowcount
        except psycopg.Error:
            rejected = True  # acted on below, outside the handler; the text may hold values
        if rejected:
            fail(row, LEDGER_WRITE_FAILED)
            continue
        if written != 1:  # no longer `captioned`: another run got there first
            continue
        taken.add(final)
        proposed += 1
        adult += row.branch == "nsfw"
        fell_back += chosen.fell_back
    result = NameResult(
        proposed,
        adult,
        fell_back,
        sum(reasons.values()),
        MappingProxyType(dict(sorted(reasons.items()))),
    )
    log.info(
        "name: %d proposed, %d adult, %d fell back, %d error",
        result.proposed,
        result.adult,
        result.fell_back,
        result.errored,
    )
    return result
