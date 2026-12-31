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

R-SAN-7 re-runs the rendered name through all the sanitize rules, `entity` rules included
(NAME-002.D9): one detector is built per node run, through `entity_detector`, so the text model
stays loaded across the batch. An entity outage fails the row with `ENTITY_UNAVAILABLE`; there is
no literal-and-regex-only fallback. `{date}` is the sanitized working copy's kept
`DateTimeOriginal` when `exif.keep` allows it, else the ingest mtime (NAME-002.D12, R-NAME-3);
the original is never read and the value is never logged.

R-NAME-9 and R-NAME-14 (NAME-008.1): the render drops placeholder words and fills a thin name
from the caption's visual fields, then the sanitized original name, except for the templates
in `NO_FILL` (NAME-008.D6). A name still thin is proposed as it is, with `needs_review` and
`review_reason = thin_name`, unless the row already holds a reason (NAME-008.D2).

R-NAME-7 and R-SAN-7's exception (NAME-008.2): `{reference}` is the stored `caption.reference`
on a file `cleared()` passes now, with `naming.fictional_names` on, and empty otherwise. Its
words skip the `entity` model in the re-check (the literal and regex rules still check them);
fill words never do (DOC-027.D7).

Logs carry short hashes, counts, fixed reasons and a template's *name* only (DOC-007.D1). Errors
are fixed text, raised outside the `except` block so `__cause__` and `__context__` stay None.
"""

import logging
import os
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import psycopg

from classifier.config import Config
from classifier.fileops.copy_move import working_copy_name
from classifier.fileops.folders import FolderSyncError, topic_chain
from classifier.fileops.layout import LayoutError, result_folder
from classifier.graph.errors import mark_error, register_reasons
from classifier.graph.sanitize import check_work_dir, entity_client
from classifier.models.classify_rules import CategoryRule
from classifier.naming.collisions import CollisionError, unique
from classifier.naming.generic import prune
from classifier.naming.resolve import Resolved, TemplateTable, load_table, resolve
from classifier.naming.templates import Tokens, is_thin, normalize, render_name
from classifier.sanitize.clearing import cleared, load_facts
from classifier.sanitize.entity import EntityUnavailableError, entity_detector
from classifier.sanitize.exif import MetadataStripError, is_allowed, read_tags
from classifier.sanitize.rules import FILENAME, EntityFn, Rules, load_rules, sanitize_text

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
_DATETIME = re.compile(r"(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})")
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
# R-NAME-14: a thin name is flagged for review. NAME-008.D2: an earlier reason (classify's
# `unsorted` or `nsfw_disagreement`) stays; the flag is set either way.
_PROPOSED = """
update files
   set status = 'proposed', template = %(template)s, proposed_path = %(path)s, error = null,
       needs_review = needs_review or %(thin)s,
       review_reason = case when %(thin)s then coalesce(review_reason, %(reason)s)
                            else review_reason end,
       updated_at = now()
 where source_hash = %(hash)s and status = 'captioned'
"""
THIN_NAME = "thin_name"  # files.review_reason (R-NAME-14, SAN-010.2's migration 0011)
# NAME-008.D6: the built-ins whose point is not a description get no fill (R-NAME-14).
NO_FILL = frozenset({"category-seq", "keep-original", "hash"})


@dataclass(frozen=True)
class NameResult:
    """What one name run did: counts and fixed reasons only.

    `proposed` counts every row that reached `proposed`; `adult`, `fell_back` and `thin` (a
    name R-NAME-14 left short, flagged `thin_name`) are subsets of it. `errored` rows are not
    in `proposed`.
    """

    proposed: int = 0
    adult: int = 0
    fell_back: int = 0
    errored: int = 0
    by_reason: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    thin: int = 0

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
    colors: str = field(default="", repr=False)
    clothing: str = field(default="", repr=False)
    setting: str = field(default="", repr=False)
    reference: str = field(default="", repr=False)  # stored only for a cleared file (R-SAN-10)


def _visual(raw: dict[str, object], key: str) -> str:
    """An R-CAP-5 visual field, or "" when a caption from before them has none (NAME-008.1)."""
    value = raw.get(key)
    return value if isinstance(value, str) else ""


def _caption(raw: object) -> _Caption | None:
    """The caption's four fields, or None when the row has no usable caption (NAME-002.D6).

    The visual fields are optional: missing or not a string reads as empty, so a caption from
    before R-CAP-5 still names, and only goes without that part of the R-NAME-14 fill.
    """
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
    return _Caption(
        subject,
        detail or "",
        text,
        tuple(tags),
        _visual(raw, "colors"),
        _visual(raw, "clothing"),
        _visual(raw, "setting"),
        _visual(raw, "reference"),  # CAP-005.2: null unless the caption node cleared the file
    )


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


def _taken_at(work: Path, row: _Row, rules: Rules) -> datetime | None:
    """The working copy's kept `DateTimeOriginal`, or None (NAME-002.D12, R-NAME-3).

    Only the sanitized working copy is read, never the original, and only when `exif.keep`
    allows the tag. A missing, unreadable or unparsable value gives None, so the caller falls
    back to the ingest mtime. The value is never logged.
    """
    if not any(entry.rsplit(":", 1)[-1] == "DateTimeOriginal" for entry in rules.exif.keep):
        return None
    found: datetime | None = None
    try:
        path = work / working_copy_name(row.source_hash, row.ext.lstrip("."))
        if path.is_file() and not path.is_symlink():
            for tag in read_tags(path).entries:
                match = _DATETIME.match(tag.value) if tag.name == "DateTimeOriginal" else None
                if match is not None and is_allowed(tag, rules):
                    found = datetime(*map(int, match.groups()))
                    break
    except (ValueError, OSError, MetadataStripError):  # a bad date, name or tool: no date
        found = None
    return found


def _final_name(
    stem: str,
    ext: str,
    taken: set[str],
    *,
    has_seq: bool,
    max_len: int,
    clean: Callable[[str], str],
    fallback: str,
    drop: frozenset[str] = frozenset(),
    once: frozenset[str] = frozenset(),
) -> str | None:
    """A unique name whose stem the sanitize rules leave alone (NAME-002.D4), or None.

    `render()` already sanitized `stem` (every rule on the file-derived text, the deterministic
    rules on a generated `{seq}`: DOC-024), so a name `unique()` left as it was needs no
    second pass. When `unique()` added a suffix (an appended `_NNN` or an incremented
    `{seq}`, both generated by the node: NAME-003.D4, DOC-023.D1), the final stem is checked
    again with `clean`, which the caller limits to the literal and regex rules (NAME-003.D2,
    R-SAN-7: the entity model never sees a suffix it did not get from the file); a change is
    normalized and made unique once more, up to `_STABLE_PASSES`.

    R-NAME-9 (PR #344 review; DOC-027.D2): that re-check may write a placeholder, so its result
    is pruned too: placeholders (`drop`) go, generic words (`once`) stay once. A drop changes
    the stem, so the loop runs `unique()` and `clean` on it again: this path re-checks until
    stable, not once.
    """
    final: str | None = None
    current = stem
    for _ in range(_STABLE_PASSES):
        try:
            name = unique(current, ext, taken, has_seq=has_seq, max_len=max_len)
        except CollisionError:
            return None
        base = name[: len(name) - len(ext)] if ext else name
        if name == stem + ext:
            final = name
            break
        cleaned = prune(normalize(clean(base)), drop=drop, once=once)
        if cleaned == base:
            final = name
            break
        # NAME-001.D4: a stem the re-check and the prune empty falls back to the short hash,
        # never to `base`, which holds what the rules just removed.
        current = cleaned or fallback
    return final


def name(conn: psycopg.Connection, ctx: "NodeContext") -> NameResult:
    """Propose a name and path for every `captioned` row (R-NAME-1 to R-NAME-8, R-PIPE-2).

    The template table, the category rules, the sanitize rules and the work folder are checked
    before any row changes; a failure there raises and `run` rolls the node back. After that a
    row with a problem goes to `error` with a fixed reason and the batch goes on. A re-run finds
    no `captioned` row and touches nothing (P-4).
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
    work = check_work_dir(ctx.source_root, ctx.results_root)
    folders = _Folders(ctx.results_root, _ledger_names(conn))
    kept = _cleared(conn, rows, sanitize_rules, config)
    client = entity_client(sanitize_rules, ctx.ollama_transport)  # None when no entity rule
    try:
        # One detector for the node run (NAME-002.D9), built through SAN-001.3's factory.
        entity = None if client is None else entity_detector(config, client)
        return _batch(conn, rows, table, rules, sanitize_rules, entity, work, folders, config, kept)
    finally:
        if client is not None:
            client.close()


def _cleared(
    conn: psycopg.Connection, rows: list[_Row], rules: Rules, config: Config
) -> frozenset[str]:
    """The source hashes whose `{reference}` may render: `cleared()` holds now, with
    `naming.fictional_names` on (R-NAME-7, R-SAN-10; NAME-008.D7). Asked again here, not taken
    from the caption node, so a rule or a fact that changed since blocks the name too."""
    if not config.naming.fictional_names:  # NAME-008.D7: off clears nothing
        return frozenset()
    facts = load_facts(conn, [row.source_hash for row in rows], rules)
    return frozenset(h for h, fact in facts.items() if cleared(fact))


def _propose(
    row: _Row,
    caption: _Caption,
    chosen: Resolved,
    taken: set[str],
    clean: Callable[[str], str],
    clean_rules: Callable[[str], str],
    taken_at: datetime | None,
    config: Config,
    placeholder_words: frozenset[str] = frozenset(),
    reference: str = "",
    clean_descriptive: Callable[[str], str] | None = None,
) -> tuple[str | None, bool]:
    """The unique final name for one row, or None when it can't be made stable, and whether
    R-NAME-14 left it thin.

    NAME-008.D10: for a filled template, `thin` is counted again on the final stem, after the
    cap and the collision step's suffix re-check, without the extension or the `nsfw_`
    prefix, and replaces the render's flag. The `NO_FILL` templates are never thin.
    """
    tokens = Tokens(
        short_hash=row.short_hash,
        branch="nsfw" if row.branch == "nsfw" else "safe",
        animated=row.animated,
        subject=caption.subject,
        detail=caption.detail,
        caption=caption.caption,
        tags=caption.tags,
        colors=caption.colors,
        clothing=caption.clothing,
        setting=caption.setting,
        reference=reference,  # R-NAME-7: a cleared file's only; its words skip entity (R-SAN-7)
        format=row.format or "",
        topic=row.topic,
        original_sanitized=row.original or "",
        ext=row.ext,
        taken_at=taken_at,  # R-NAME-3: the kept DateTimeOriginal, else mtime
        mtime=row.mtime,
    )
    filled = chosen.name not in NO_FILL
    # DOC-024 (NAME-005.D2): the rendered {seq} is generated, so only the deterministic rules
    # check it; the file-derived text still gets every rule (R-SAN-7).
    # R-NAME-5's order: re-check, R-NAME-9, the R-NAME-14 fill, then collisions (_final_name,
    # which never fills again).
    rendered = render_name(
        chosen.template,
        tokens,
        config=config.naming,
        sanitize=clean,
        sanitize_generated=clean_rules,
        placeholder_words=placeholder_words,  # R-NAME-9: with config.naming.generic_words
        fill=filled,  # NAME-008.D6: by the resolved template's name
        sanitize_descriptive=clean_descriptive,  # R-SAN-12: never the original name's words
    )
    ext = row.ext if row.ext.startswith(".") or not row.ext else f".{row.ext}"
    final = _final_name(
        rendered.stem,
        ext,
        taken,
        has_seq=chosen.template.has_seq,
        max_len=config.naming.max_len,
        clean=clean_rules,  # a generated suffix: deterministic rules only (NAME-003.D2)
        fallback=normalize(row.short_hash),
        drop=placeholder_words,  # R-NAME-9 (DOC-027.D2)
        once=config.naming.folded_generic_words(),
    )
    if final is None or not filled:
        return final, False
    stem = final[: len(final) - len(ext)] if ext else final
    thin = is_thin(
        stem, config=config.naming, placeholder_words=placeholder_words, nsfw=row.branch == "nsfw"
    )
    return final, thin


def _batch(
    conn: psycopg.Connection,
    rows: list[_Row],
    table: TemplateTable,
    rules: list[CategoryRule],
    sanitize_rules: Rules,
    entity: EntityFn | None,
    work: Path,
    folders: _Folders,
    config: Config,
    kept: frozenset[str] = frozenset(),
) -> NameResult:
    def clean(text: str) -> str:
        return sanitize_text(text, FILENAME, sanitize_rules, entity)[0]  # R-SAN-7: all rules

    def clean_descriptive(text: str) -> str:
        # R-SAN-12 (SAN-014.1): all rules, and a span of ordinary descriptive words is kept. For
        # caption-derived text and the fill's visual words only, never the original name's
        # words (`render_name`).
        return sanitize_text(text, FILENAME, sanitize_rules, entity, descriptive=True)[0]

    def clean_rules(text: str) -> str:  # NAME-003.D2: literal and regex rules, no entity model
        return sanitize_text(text, FILENAME, sanitize_rules, None)[0]

    placeholder_words = sanitize_rules.placeholder_words()  # R-NAME-9, NAME-007.D1: once a batch
    proposed = adult = fell_back = thin = 0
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
        unavailable: str | None = None
        final: str | None = None
        is_thin = False
        try:
            final, is_thin = _propose(
                row,
                caption,
                chosen,
                taken,
                clean,
                clean_rules,
                _taken_at(work, row, sanitize_rules),
                config,
                placeholder_words,
                caption.reference if row.source_hash in kept else "",
                clean_descriptive,
            )
        except EntityUnavailableError as error:  # fixed reason; act on it outside the handler (D9)
            unavailable = error.reason  # SAN-005.D2: unavailable, or cut off
        if unavailable is not None:
            fail(row, unavailable)
            continue
        if final is None:
            fail(row, NAME_UNSTABLE)
            continue
        written = 0
        rejected = False
        try:
            with conn.transaction():  # a savepoint: one bad row can't undo the others
                written = conn.execute(
                    _PROPOSED,
                    {
                        "template": chosen.name,
                        "path": f"{folder}/{final}",
                        "thin": is_thin,
                        "reason": THIN_NAME,
                        "hash": row.source_hash,
                    },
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
        thin += is_thin
    result = NameResult(
        proposed,
        adult,
        fell_back,
        sum(reasons.values()),
        MappingProxyType(dict(sorted(reasons.items()))),
        thin,
    )
    log.info(
        "name: %d proposed, %d adult, %d fell back, %d thin, %d error",
        result.proposed,
        result.adult,
        result.fell_back,
        result.thin,
        result.errored,
    )
    return result
