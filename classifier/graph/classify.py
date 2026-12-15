"""The classify node: `sanitized` → `classified` (CLS-004.4, R-CLS-0 to R-CLS-6, R-PIPE-1, P-2).

The node reads only the sanitized working copy `<results_root>/.work/<source_hash>.<ext>`,
a path built from the hash and the extension, never from `source_path` (CLS-002.D8, P-2).
Models get decoded pixels only, through `classifier/models/`; the one name a model may see is
`files.original_sanitized`, as a hint to the classify call (CLS-004.D6). SigLIP still produces
`image_vec` and Falconsai a cross-check score; the VLM decides format, topic and NSFW level
(CLS-004.D1 to D7). It never writes a file and never commits; `run` commits once per node
(PIPE-001.D3).

From M5 it also runs the privacy check (SAN-010.3, R-SAN-10): once every file in a chunk has
its topic, one `check_privacy_batch` runs over them on `models.vlm_safe`, its own per-stage
batch (R-PIPE-1, R-MOD-1), and `real_face`, `personal_data` and the prompt version are written
with the classification.

Logs carry short hashes, counts and fixed reasons only (DOC-007.D1). Errors are fixed text,
raised outside the `except` block so `__cause__` and `__context__` stay None.
"""

import io
import logging
import math
import os
import stat
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

import numpy as np
import psycopg
from PIL import Image

from classifier.config import Config
from classifier.fileops.copy_move import working_copy_name
from classifier.graph.errors import mark_error, register_reasons
from classifier.graph.sanitize import check_work_dir
from classifier.models.classify_rules import (
    CategoryRule,
    ClassifyRulesError,
    VlmAnswer,
    VlmChoice,
    decide,
    validate_rules,
)
from classifier.models.ollama import OllamaClient
from classifier.models.privacy import PrivacyAnswer, check_privacy_batch
from classifier.models.siglip import BATCH_SIZE, SiglipBackend
from classifier.models.vision import VisionBackend, VisionError
from classifier.models.vlm_classify import (
    UNANSWERED_REASON,
    VlmImageError,
    VlmUnanswered,
    vlm_classify,
)

if TYPE_CHECKING:
    from classifier.graph.nodes import NodeContext

log = logging.getLogger(__name__)

WORKING_COPY_UNREADABLE = "classify_working_copy_unreadable"  # CLS-002.D7
LEDGER_WRITE_FAILED = "classify_ledger_write_failed"  # CLS-002.2.5
VLM_UNANSWERED = UNANSWERED_REASON  # CLS-004.D4: "classify_vlm_unanswered"
register_reasons(
    (WORKING_COPY_UNREADABLE, LEDGER_WRITE_FAILED, VLM_UNANSWERED)
)  # SAN-003.D2: mark_error stores only fixed reasons

IMAGE_VEC_DIM = 1152  # files.image_vec is vector(1152), migration 0003 (CLS-002.D10)
_SANITIZED = "sanitized"
_BAD_SHAPE = "the vision backend returned embeddings of an unexpected shape"
_SEPARATE_UNSUPPORTED = "nsfw.mode: separate is not supported in M3; set it to mirror"


class ClassifyConfigError(Exception):
    """A setting or table M3 can't work with. Names the key only, never a value (CLS-002.D9)."""


class WorkingCopyUnreadable(Exception):
    """One working copy is missing, linked, not a regular file or not decodable (CLS-002.D7).

    Fixed text only: the library and OS messages carry the path, so they are dropped.
    """

    reason = WORKING_COPY_UNREADABLE

    def __init__(self) -> None:
        super().__init__(WORKING_COPY_UNREADABLE)


@dataclass(frozen=True)
class ClassifyResult:
    """What one classify run did: counts and fixed reasons only (CLI-005 and gate 3 read them).

    `classified` counts every row that reached `classified`; `unsorted`, `no_topic` and
    `adult` are subsets of it. `errored` rows are not in `classified`.
    """

    classified: int = 0
    unsorted: int = 0
    no_topic: int = 0
    adult: int = 0
    errored: int = 0
    by_reason: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    # SAN-010.3: rows whose privacy check failed safe (stored as identifiable and personal data,
    # still classified). A count only; the CLI doesn't print it.
    privacy_failed_safe: int = 0

    @property
    def total(self) -> int:
        return self.classified + self.errored


def check_settings(config: Config) -> None:
    """Fail fast on settings M3 doesn't support, naming the key only (CLS-002.D9)."""
    if config.nsfw.mode != "mirror":
        raise ClassifyConfigError(_SEPARATE_UNSUPPORTED)


def open_working_frames(work: Path, source_hash: str, ext: str) -> Image.Image:
    """Read one working copy once and return it undecoded past frame 0, seekable (CLS-004.4).

    The name comes from `working_copy_name`, the helper sanitize publishes through. The file
    is opened with `O_NOFOLLOW` (a link is refused) and `O_NONBLOCK` (a pipe can't hang the
    run), and must be a regular file by `fstat` on the open descriptor. The bytes are read
    into memory, so the image keeps every frame after the descriptor closes and the VLM client
    can seek them itself. Frame 0 is decoded here, so a corrupt file fails now. Any failure
    raises `WorkingCopyUnreadable`, unchained.
    """
    image: Image.Image | None = None
    try:
        path = work / working_copy_name(source_hash, ext)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            handle = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise OSError("not a regular file")
            data = handle.read()
        image = Image.open(io.BytesIO(data))
        image.load()  # frame 0 decodes now
    except Exception:
        image = None
    if image is None:
        raise WorkingCopyUnreadable
    return image


def first_frame_rgb(image: Image.Image) -> Image.Image:
    """Frame 0 of an opened working copy as RGB, for SigLIP and Falconsai (R-ING-6, CLS-002.D8).

    Derived from the same in-memory image the VLM client gets, so a file is read once. Leaves
    `image` positioned on frame 0. Any failure raises `WorkingCopyUnreadable`, unchained.
    """
    frame: Image.Image | None = None
    try:
        image.seek(0)
        frame = image.convert("RGB")
    except Exception:
        frame = None
    if frame is None:
        raise WorkingCopyUnreadable
    return frame


_ROWS = """
select source_hash, short_hash, ext, original_sanitized
  from files
 where status = 'sanitized'
 order by created_at, source_hash
"""
_RULES = """
select id, axis, name, folder, min_score, branch, parent_id, description
  from categories
 order by id
"""
_CLASSIFIED = """
update files
   set status = 'classified', branch = %s, nsfw_score = %s, nsfw_level = %s, nsfw_traces = %s,
       format = %s, topic = %s, format_scores = null, topic_scores = null, needs_review = %s,
       review_reason = %s, image_vec = %s::vector, prompt_version = %s, real_face = %s,
       personal_data = %s, privacy_prompt_version = %s, error = null, updated_at = now()
 where source_hash = %s and status = 'sanitized'
"""


@dataclass(frozen=True)
class _Row:
    source_hash: str
    short_hash: str
    ext: str
    hint: str | None = field(repr=False)  # `original_sanitized`: the only name a model may see


@dataclass(frozen=True)
class _Definitions:
    """Category descriptions, one name → text map per axis (CLS-007.D1): a name can exist on both
    axes with different texts. Never logged or put in a repr (the text is the human's wording)."""

    format: Mapping[str, str | None] = field(repr=False)
    topic: Mapping[str, str | None] = field(repr=False)


def _load_rules(conn: psycopg.Connection) -> tuple[list[CategoryRule], _Definitions]:
    fetched = conn.execute(_RULES).fetchall()
    rules = [
        CategoryRule(
            id=int(i),
            axis=str(axis),
            name=str(name),
            folder=str(folder),
            min_score=None if min_score is None else float(min_score),
            branch=str(branch),
            parent_id=None if parent is None else int(parent),
        )
        for i, axis, name, folder, min_score, branch, parent, _ in fetched
    ]
    described: dict[str, dict[str, str | None]] = {"format": {}, "topic": {}}
    for _, axis, name, *_rest, description in fetched:
        described[str(axis)][str(name)] = None if description is None else str(description)
    return rules, _Definitions(described["format"], described["topic"])


def _backend(ctx: "NodeContext") -> VisionBackend:
    if ctx.vision is not None:
        return ctx.vision
    return SiglipBackend(ctx.config.models.classifier, ctx.config.models.nsfw)


def _vector_literal(vector: np.ndarray) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector.tolist()) + "]"


def classify(conn: psycopg.Connection, ctx: "NodeContext") -> ClassifyResult:
    """Classify every `sanitized` row (R-CLS-0 to R-CLS-6, R-PIPE-1, P-2, P-4).

    The settings, the rules and the work folder are checked before any row changes; a
    failure there raises and `run` rolls the node back. So does a model that can't load
    (CLS-002.D7) or Ollama being unreachable (CLS-004.D4). After that a file with an unreadable
    working copy goes to `error` and the batch goes on. A re-run finds no `sanitized` row and
    touches nothing.
    """
    if conn.autocommit:
        raise ValueError("the classify node needs run's transaction (PIPE-001.D3)")
    config = ctx.config
    check_settings(config)
    rows = [
        _Row(str(h), str(short), str(ext), None if hint is None else str(hint))
        for h, short, ext, hint in conn.execute(_ROWS).fetchall()
    ]
    if not rows:  # a re-run: nothing sanitized, nothing touched (P-4)
        log.info("classify: 0 classified, 0 error")
        return ClassifyResult()
    rules, definitions = _load_rules(conn)
    validate_rules(rules, None)  # CLS-002.D4, CLS-004.D7: refuses before any row changes
    work = check_work_dir(ctx.source_root, ctx.results_root)
    backend = _backend(ctx)
    # One client for the whole node: ollama_transport is the test seam, as in sanitize.
    with OllamaClient.from_env(transport=ctx.ollama_transport) as client:
        return _batches(conn, rows, work, rules, definitions, backend, client, config)


def _open(work: Path, row: _Row) -> tuple[Image.Image, Image.Image] | None:
    """The working copy once: every frame for the VLM, the first frame as RGB for SigLIP."""
    try:
        frames = open_working_frames(work, row.source_hash, row.ext)
        return frames, first_frame_rgb(frames)
    except WorkingCopyUnreadable:
        return None


def _judge(
    client: OllamaClient,
    config: Config,
    rules: Sequence[CategoryRule],
    definitions: _Definitions,
    row: _Row,
    frames: Image.Image,
    formats: Sequence[str],
    topics: Sequence[str],
    score: float | None,
) -> tuple[VlmAnswer, VlmChoice] | str:
    """One image's answer and choice, or the fixed reason it can't have one (CLS-004.D4).

    `OllamaUnavailable` is not caught: it says nothing about this file, so it stops the node and
    `run` rolls it back. A name `decide` doesn't know counts as an unanswered call.
    """
    failure = None
    try:
        answer = vlm_classify(
            client,
            config.models.vlm_safe,
            frames,
            hint=row.hint,
            formats=formats,
            topics=topics,
            format_definitions=definitions.format,
            topic_definitions=definitions.topic,
        )
        # CLS-007.D3: decide applies the floor to the branch; the raw level is what we store.
        choice = decide(
            answer, rules, score, config.nsfw, conservative_traces=config.nsfw.conservative_traces
        )
        return answer, choice
    except (VlmUnanswered, ClassifyRulesError):
        failure = VLM_UNANSWERED
    except VlmImageError:
        failure = WORKING_COPY_UNREADABLE  # a later frame won't decode: the copy is unreadable
    return failure


def _privacy_columns(checked: PrivacyAnswer) -> tuple[str, bool, str]:
    """`real_face`, `personal_data`, `privacy_prompt_version`: the ledger only, never logged."""
    return checked.real_face.value, checked.personal_data, checked.prompt_version


def _batches(
    conn: psycopg.Connection,
    rows: Sequence[_Row],
    work: Path,
    rules: Sequence[CategoryRule],
    definitions: _Definitions,
    backend: VisionBackend,
    client: OllamaClient,
    config: Config,
) -> ClassifyResult:
    formats = [r.name for r in rules if r.axis == "format"]
    topics = [r.name for r in rules if r.axis == "topic"]
    classified = unsorted = no_topic = adult = failed_safe = 0
    reasons: Counter[str] = Counter()
    for start in range(0, len(rows), BATCH_SIZE):  # bounds the decoded pixels held at once
        opened: list[tuple[_Row, Image.Image, Image.Image]] = []
        for row in rows[start : start + BATCH_SIZE]:
            both = _open(work, row)
            if both is None:
                mark_error(
                    conn, row.source_hash, WORKING_COPY_UNREADABLE, from_statuses=(_SANITIZED,)
                )
                reasons[WORKING_COPY_UNREADABLE] += 1
                log.warning("classify: %s error %s", row.short_hash, WORKING_COPY_UNREADABLE)
                continue
            opened.append((row, *both))
        if not opened:
            continue
        rgb = [first for _, _, first in opened]
        vectors = np.asarray(backend.embed_images(rgb), dtype=np.float32)
        nsfw = np.asarray(backend.nsfw_scores(rgb), dtype=np.float64)
        if vectors.shape != (len(rgb), IMAGE_VEC_DIM) or nsfw.shape != (len(rgb),):
            raise VisionError(_BAD_SHAPE)
        judged_rows: list[tuple[_Row, Image.Image, VlmAnswer, VlmChoice, np.ndarray, float | None]]
        judged_rows = []
        for (row, frames, _), vector, nsfw_score in zip(opened, vectors, nsfw, strict=True):
            score = float(nsfw_score) if math.isfinite(float(nsfw_score)) else None
            judged = _judge(client, config, rules, definitions, row, frames, formats, topics, score)
            if isinstance(judged, str):  # a fixed reason: this file errors, the batch goes on
                mark_error(conn, row.source_hash, judged, from_statuses=(_SANITIZED,))
                reasons[judged] += 1
                log.warning("classify: %s error %s", row.short_hash, judged)
                continue
            judged_rows.append((row, frames, *judged, vector, score))
        if not judged_rows:
            continue
        # SAN-010.3 (R-SAN-10): the privacy stage, after every topic in the chunk is decided, on
        # vlm_safe for both branches. Each file's failure is its own fail-safe answer;
        # OllamaUnavailable propagates and `run` rolls the node back (SAN-010.D5).
        privacy = check_privacy_batch(
            client, config.models.vlm_safe, [frames for _, frames, *_ in judged_rows]
        )
        for (row, _, answer, choice, vector, score), checked in zip(
            judged_rows, privacy, strict=True
        ):
            write = (
                choice.branch,
                score,
                answer.level.name,  # the raw level, never the floored one (CLS-007.D2)
                answer.nsfw_traces,
                choice.format,
                choice.topic,
                choice.needs_review,
                choice.review_reason,
                _vector_literal(vector),
                # CLS-004.7, R-CLS-8: the effective version, local hash included; ledger only,
                # never logged or printed.
                answer.prompt_version,
                *_privacy_columns(checked),
                row.source_hash,
            )
            moved = 0
            rejected = False
            try:
                with conn.transaction():  # a savepoint: one bad row can't undo the others
                    moved = conn.execute(_CLASSIFIED, write).rowcount
            except psycopg.Error:
                rejected = True  # acted on below, outside the handler; the text may hold values
            if rejected:
                mark_error(conn, row.source_hash, LEDGER_WRITE_FAILED, from_statuses=(_SANITIZED,))
                reasons[LEDGER_WRITE_FAILED] += 1
                log.warning("classify: %s error %s", row.short_hash, LEDGER_WRITE_FAILED)
                continue
            if moved != 1:  # no longer `sanitized`: another run got there first
                continue
            classified += 1
            failed_safe += checked.failed_safe
            unsorted += choice.format == "unsorted"
            no_topic += choice.topic is None
            adult += choice.branch == "nsfw"
    result = ClassifyResult(
        classified,
        unsorted,
        no_topic,
        adult,
        sum(reasons.values()),
        MappingProxyType(dict(sorted(reasons.items()))),
        privacy_failed_safe=failed_safe,
    )
    log.info(
        "classify: %d classified, %d unsorted, %d no topic, %d adult, %d error, "
        "%d privacy fail-safe",
        result.classified,
        result.unsorted,
        result.no_topic,
        result.adult,
        result.errored,
        result.privacy_failed_safe,
    )
    return result
