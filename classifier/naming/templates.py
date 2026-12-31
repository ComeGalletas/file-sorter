"""NAME-001.1: the template engine (R-NAME-1, R-NAME-2, R-NAME-3, R-NAME-5, R-NAME-7, R-NAME-8,
R-SAN-7).

Pure: no I/O, no logging, no model calls. Errors are fixed text and never quote the
template, a token value or a name (privacy items 2 and 19).

Grammar: literal text and fields `{name[:width]|filter|filter...}`. Filters are `title`,
`max=N` and `or=<fallback>`, where the fallback is literal text or one `{token}`
(NAME-001.D2). Only `seq` takes a `:width`. `max=N` ends at a phrase end (NAME-011.1,
DOC-034.D4): whole phrases, split at commas and semicolons, are kept while they fit in N; the
phrase that crosses N is kept whole within 1.5 × N, else left out; a first phrase longer than
1.5 × N is cut at a word boundary there (NAME-004.D1's cut). Leading separators and punctuation
don't count (NAME-011.2).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType

from classifier.config import NamingConfig
from classifier.naming.generic import (  # R-NAME-9, R-NAME-14
    Segment,
    informative,
    prune_checked,
    trim_edges,
)

# R-NAME-2's tokens.
TOKENS = frozenset(
    {
        "subject",
        "detail",
        "caption",
        "tags",
        "colors",
        "clothing",
        "setting",
        "reference",
        "date",
        "time",
        "year",
        "format",
        "topic",
        "category",
        "animated",
        "branch",
        "ext",
        "original_sanitized",
        "short_hash",
        "seq",
    }
)

# A rendered run's kind (`_runs`). File-derived text gets every sanitize rule; a kept run (a
# cleared file's `{reference}`, R-SAN-7 and R-SAN-10) and a generated one (the node's `{seq}`,
# DOC-024) get the deterministic rules only, when `_split` can keep them apart. The R-NAME-14
# fill's run is file-derived too, but its words go to every rule one word per call
# (NAME-009.D1; `_filled_stem`).
_FILE, _KEPT, _GENERATED, _FILL = "file", "kept", "generated", "fill"
_FIXED = "fixed"  # the template's own text, for the joining-word trim only (`_segments`)
_KIND = MappingProxyType({"reference": _KEPT, "seq": _GENERATED})

# R-SAN-12 (SAN-014.1): the tokens drawn from the original file name, whose words never get the
# descriptive-word list (`render_name`'s `sanitize_descriptive`).
_ORIGINAL_TOKENS = frozenset({"original_sanitized", "ext"})

MAX_TEMPLATE_LEN = 200  # DB-009.1's naming_templates.template column

# R-NAME-1; NAME-001.D1 (descriptive) and NAME-001.D2 (the others). Only `category-seq`
# numbers every file; the rest carry no {seq} and get a number only when the name is taken
# (DOC-026.D2, NAME-006.D4; R-NAME-6). `descriptive` leads with `{reference}`, which renders
# nothing when empty (DOC-027.D4, R-NAME-7; migration 0012).
BUILTINS = MappingProxyType(
    {
        "descriptive": "{reference}_{subject}_{detail|max=40}",
        "reference": "{reference|or={subject}}",
        "dated": "{date}_{subject}",
        "category-seq": "{category}_{seq:4}",
        "keep-original": "{original_sanitized}",
        "hash": "{short_hash}",
    }
)

_NAME = re.compile(r"[a-z_]+")
_DIGITS = re.compile(r"[0-9]+")
_LITERAL_OR = re.compile(r"[^{}|]+")


class TemplateError(ValueError):
    """A template that doesn't parse. The message is fixed text: it never quotes the template."""


@dataclass(frozen=True)
class Ref:
    """A token reference: `seq` may carry a zero-pad width."""

    name: str
    width: int | None = None


@dataclass(frozen=True)
class Filter:
    kind: str  # "title" | "max" | "or"
    arg: int | str | Ref | None = None


@dataclass(frozen=True)
class Field:
    ref: Ref
    filters: tuple[Filter, ...] = ()


@dataclass(frozen=True)
class Template:
    parts: tuple[str | Field, ...]

    @property
    def has_seq(self) -> bool:
        """True when `{seq}` appears, as a field or an `or=` fallback (R-NAME-6, NAME-001.2)."""
        for part in self.parts:
            if isinstance(part, Field):
                if part.ref.name == "seq":
                    return True
                if any(isinstance(f.arg, Ref) and f.arg.name == "seq" for f in part.filters):
                    return True
        return False

    @property
    def reads_original(self) -> bool:
        """True when a token from the original file name appears, as a field or an `or=`
        fallback: `{original_sanitized}` or `{ext}` (R-SAN-12, SAN-014.1)."""
        for part in self.parts:
            if isinstance(part, Field):
                if part.ref.name in _ORIGINAL_TOKENS:
                    return True
                if any(
                    isinstance(f.arg, Ref) and f.arg.name in _ORIGINAL_TOKENS for f in part.filters
                ):
                    return True
        return False


@dataclass(frozen=True, kw_only=True)
class Tokens:
    """One row's tokens (R-NAME-2). Only `short_hash`, `branch`, `animated` and `seq` show
    in repr: the text fields come from captions, names and categories, and the dates may be
    the kept EXIF value."""

    short_hash: str
    branch: str = "safe"  # "safe" | "nsfw"
    animated: bool = False
    seq: int = 1
    subject: str = field(default="", repr=False)
    detail: str = field(default="", repr=False)
    caption: str = field(default="", repr=False)
    tags: tuple[str, ...] = field(default=(), repr=False)
    # R-CAP-5's visual fields (empty on a caption from before they existed): tokens, and the
    # R-NAME-14 fill's first source.
    colors: str = field(default="", repr=False)
    clothing: str = field(default="", repr=False)
    setting: str = field(default="", repr=False)
    # R-NAME-7: the caption's fictional reference, set by the caller only on a file the
    # privacy check clears (R-SAN-10); its words skip the entity model (R-SAN-7, `_split`).
    reference: str = field(default="", repr=False)
    format: str = field(default="", repr=False)
    topic: str | None = field(default=None, repr=False)
    original_sanitized: str = field(default="", repr=False)
    ext: str = field(default="", repr=False)
    taken_at: datetime | None = field(default=None, repr=False)  # kept EXIF DateTimeOriginal
    mtime: datetime | None = field(default=None, repr=False)  # source mtime from ingest


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def peek(self) -> str:
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def expect(self, char: str) -> None:
        if self.peek() != char:
            raise TemplateError("malformed template field")
        self.pos += 1

    def match(self, pattern: re.Pattern[str]) -> str:
        found = pattern.match(self.text, self.pos)
        if found is None:
            raise TemplateError("malformed template field")
        self.pos = found.end()
        return found[0]

    def ref(self) -> Ref:
        name = self.match(_NAME)
        if name not in TOKENS:
            raise TemplateError("unknown template token")
        width = None
        if self.peek() == ":":
            if name != "seq":
                raise TemplateError("only seq takes a width")
            self.pos += 1
            width = int(self.match(_DIGITS))
            if not 1 <= width <= 9:
                raise TemplateError("seq width must be 1 to 9")
        return Ref(name, width)

    def filter(self) -> Filter:
        kind = self.match(_NAME)
        if kind == "title":
            return Filter("title")
        if kind == "max":
            self.expect("=")
            limit = int(self.match(_DIGITS))
            if limit < 1:
                raise TemplateError("max must be at least 1")
            return Filter("max", limit)
        if kind == "or":
            self.expect("=")
            if self.peek() == "{":
                self.pos += 1
                ref = self.ref()
                self.expect("}")
                return Filter("or", ref)
            return Filter("or", self.match(_LITERAL_OR))
        raise TemplateError("unknown template filter")

    def field(self) -> Field:
        self.expect("{")
        ref = self.ref()
        filters = []
        while self.peek() == "|":
            self.pos += 1
            filters.append(self.filter())
        self.expect("}")
        return Field(ref, tuple(filters))

    def template(self) -> Template:
        parts: list[str | Field] = []
        literal = ""
        while self.pos < len(self.text):
            char = self.peek()
            if char == "{":
                if literal:
                    parts.append(literal)
                    literal = ""
                parts.append(self.field())
            elif char == "}":
                raise TemplateError("unbalanced brace in template")
            else:
                literal += char
                self.pos += 1
        if literal:
            parts.append(literal)
        if not any(isinstance(part, Field) for part in parts):
            raise TemplateError("template has no token")
        return Template(tuple(parts))


def parse(template: str) -> Template:
    """Validate and parse a template (CLI-010 calls this before storing one)."""
    if not isinstance(template, str) or not template:
        raise TemplateError("template is empty")
    if len(template) > MAX_TEMPLATE_LEN:
        raise TemplateError("template is longer than 200 characters")
    if "\n" in template or "\r" in template:
        raise TemplateError("template must be one line")
    return _Parser(template).template()


# --- render (R-NAME-2, R-NAME-3, R-NAME-5, R-NAME-8, R-SAN-7) ------------------------------

_NON_NAME = re.compile(r"[^a-z0-9]+")


def normalize(text: str) -> str:
    """R-NAME-5: ASCII-fold, lowercase, non-`[a-z0-9]` runs to one `_`, no edge `_`.

    `encode(..., "ignore")` drops what doesn't fold (a lone surrogate included), so no
    UnicodeError can quote a character (privacy item 7).
    """
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return _NON_NAME.sub("_", folded.lower()).strip("_")


def _is_boundary(char: str) -> bool:
    """A word boundary: a character `normalize()` turns into `_` (NAME-004.D1).

    It folds to ASCII and nothing it folds to is `[a-z0-9]`, like a space or punctuation. A
    letter that folds to a letter, or folds away entirely, is not one: it never splits a word.
    """
    folded = unicodedata.normalize("NFKD", char).encode("ascii", "ignore").decode("ascii")
    return bool(folded) and _NON_NAME.fullmatch(folded.lower()) is not None


_PHRASE_END = re.compile(r"[,;]")


def _strip_end(head: str) -> str:
    """`head` without its trailing word boundaries (separators and punctuation)."""
    while head and _is_boundary(head[-1]):
        head = head[:-1]
    return head


def _word_cut(value: str, limit: int) -> str:
    """The longest head of at most `limit` characters that ends at a word boundary.

    NAME-004.D1: trailing separators are dropped; a first word longer than `limit` is cut at
    `limit`. The caller passes only a value longer than `limit`.
    """
    for end in range(limit, 0, -1):  # value[limit] exists: len(value) > limit
        if _is_boundary(value[end]):
            head = _strip_end(value[:end])
            if head:
                return head
    return value[:limit]


def _cut(value: str, limit: int) -> str:
    """`|max=N`: the value up to a phrase end, not mid-phrase (NAME-011.1, DOC-034).

    A value of at most N characters is unchanged. Otherwise whole phrases (split at commas and
    semicolons) are kept while they fit in N; the phrase that crosses N is kept whole if the head
    stays within 1.5 × N (rounded down), else left out. If not even the first phrase fits within
    1.5 × N, it is cut at the last word boundary within 1.5 × N (NAME-004.D1's cut). Leading
    separators and punctuation are dropped before anything is counted (NAME-011.2), and trailing
    ones after the cut; the joining-word trim (R-NAME-9) runs later.
    """
    while value and _is_boundary(value[0]):  # NAME-011.2: `normalize()` drops them anyway
        value = value[1:]
    if len(value) <= limit:
        return value
    soft = limit * 3 // 2
    ends = [m.start() for m in _PHRASE_END.finditer(value)] + [len(value)]
    kept = ""
    for end in ends:
        head = _strip_end(value[:end])
        if not head:  # an empty phrase before the first word adds nothing
            continue
        if len(head) <= limit:
            kept = head
            continue
        if len(head) <= soft:
            kept = head
        break
    if kept or len(value) <= soft:  # the second: only separators, nothing to keep
        return kept or value
    return _word_cut(value, soft)


def _when(tokens: Tokens) -> datetime | None:
    # R-NAME-3: the kept EXIF DateTimeOriginal, else the source mtime from ingest.
    return tokens.taken_at if tokens.taken_at is not None else tokens.mtime


def _value(ref: Ref, tokens: Tokens) -> str:
    name = ref.name
    if name == "seq":
        return str(tokens.seq).zfill(ref.width or 1)
    if name == "tags":
        return "_".join(tokens.tags)
    if name == "topic":
        return tokens.topic or ""
    if name == "category":  # R-NAME-2: {topic}_{format}, or {format} without a topic
        return f"{tokens.topic}_{tokens.format}" if tokens.topic else tokens.format
    if name == "animated":
        return "animated" if tokens.animated else ""
    if name == "ext":
        return tokens.ext.lstrip(".")
    if name in ("date", "time", "year"):
        when = _when(tokens)
        if when is None:
            return ""
        return when.strftime({"date": "%Y-%m-%d", "time": "%H%M%S", "year": "%Y"}[name])
    value = getattr(tokens, name)
    return value if isinstance(value, str) else ""


def _field(part: Field, tokens: Tokens) -> tuple[str, str]:
    """The field's value and its run kind (`_FILE`, `_KEPT` or `_GENERATED`).

    The kind follows the value, not the field (NAME-008.D9): a `{seq}`, used directly or as the
    `or=` fallback that was taken, is generated (DOC-024); a `{reference}` value, direct or
    through a taken `or=`, is kept (R-SAN-7's exception; the caller fills `reference` only on a
    cleared file, R-SAN-10). Every other value is file-derived.
    """
    value = _value(part.ref, tokens)
    kind = _KIND.get(part.ref.name, _FILE)
    for f in part.filters:  # left to right
        if f.kind == "or":
            if not value.strip():
                if isinstance(f.arg, Ref):
                    value, kind = _value(f.arg, tokens), _KIND.get(f.arg.name, _FILE)
                else:
                    value, kind = str(f.arg), _FILE
        elif f.kind == "max":
            value = _cut(value, int(f.arg))  # type: ignore[arg-type]  # NAME-004.D1
        else:  # title
            value = value.title()
    return value, kind


def _runs(parsed: Template, tokens: Tokens) -> list[tuple[str, str]]:
    """The rendered template as runs of one kind each (`_field`), in order."""
    runs: list[tuple[str, str]] = []
    for part in parsed.parts:
        value, kind = (part, _FILE) if isinstance(part, str) else _field(part, tokens)
        if runs and runs[-1][1] == kind:
            runs[-1] = (runs[-1][0] + value, kind)
        else:
            runs.append((value, kind))
    return runs


def _ends_in_separator(text: str) -> bool:
    """Whether `normalize()` would see a separator at the end of `text`."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return _NON_NAME.sub("_", folded.lower()).endswith("_")


def _starts_with_separator(text: str) -> bool:
    """Whether `normalize()` would see a separator at the start of `text`."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return _NON_NAME.sub("_", folded.lower()).startswith("_")


def _meaningful(text: str, kind: str) -> bool:
    """A run that holds file-derived words: text that normalizes to nothing (a separator)
    doesn't count."""
    return kind == _FILE and bool(normalize(text))


def _split(runs: list[tuple[str, str]]) -> tuple[str, str, str] | None:
    """`(before, block, after)` when the file-derived text is one contiguous block and no
    generated number comes before it, or None.

    The block holds every file-derived word, so the entity model sees it whole, in one call
    (PR #329's privacy review). `before` and `after` hold only kept and generated runs and
    separators: they are kept out of the entity model (R-SAN-7: the node's numbers, DOC-024;
    a cleared file's `{reference}`, R-SAN-10). A kept or generated run inside the block would
    cut the file-derived text in two, and a number before it is outside DOC-024's shape, so
    either takes the full path and fails closed (NAME-008.D8). With no file-derived words,
    everything is `before`.
    """
    at = [i for i, (text, kind) in enumerate(runs) if _meaningful(text, kind)]
    if not at:
        return "".join(text for text, _ in runs), "", ""
    first, last = at[0], at[-1]
    if any(kind != _FILE for _, kind in runs[first:last]):
        return None
    if any(kind == _GENERATED for _, kind in runs[:first]):
        return None
    return (
        "".join(text for text, _ in runs[:first]),
        "".join(text for text, _ in runs[first : last + 1]),
        "".join(text for text, _ in runs[last + 1 :]),
    )


def _sanitized_stem(
    before: str,
    block: str,
    after: str,
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str],
) -> str:
    """R-SAN-7 with DOC-024 and R-SAN-10: the file-derived block gets every rule, in one call.
    The kept and generated text around it is put back with the separators the block had at
    its ends, and the whole stem is re-checked with the deterministic rules, so a literal or
    regex value spanning the block and its neighbours still goes."""
    text = normalize(block)
    core = normalize(sanitize(text)) if text else ""
    lead = "_" if block and _starts_with_separator(block) else ""
    trail = "_" if block and _ends_in_separator(block) else ""
    joined = before + lead + core + trail + after
    return normalize(sanitize_generated(normalize(joined)))


def _rechecked(
    runs: list[tuple[str, str]],
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str] | None,
) -> str:
    """Steps 2 and 3 of `render_name` on runs with no fill: normalize, then R-SAN-7."""
    protected = any(kind != _FILE and normalize(text) for text, kind in runs)
    split = _split(runs) if protected and sanitize_generated is not None else None
    if split is not None and sanitize_generated is not None:
        return _sanitized_stem(*split, sanitize, sanitize_generated)
    return normalize(sanitize(normalize("".join(text for text, _ in runs))))


def _filled_stem(
    runs: list[tuple[str, str]],
    at: int,
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str],
    fill_word: Callable[[str], str] | None = None,
) -> str:
    """R-SAN-7 on a stem with the R-NAME-14 fill at `runs[at]` (NAME-009.D1 to D3).

    Every file-derived word of the rest lies before the fill (`_with_fill`), so `runs[:at]`
    keeps its own check (`_rechecked`); the kept and generated runs after the fill get the
    deterministic rules below, as before. Each `_`-separated word of the fill goes to `sanitize`
    alone, one word per call, so the `entity` model never sees the fill joined to other words;
    a word it tags is replaced as usual and R-NAME-9 drops it (DOC-029.D2). The parts are joined
    with the template's separators, and the literal and regex rules run once over the whole
    stem, fill included, so a value assembled across the join still goes (NAME-009.D2).
    `fill_word` checks each fill word in place of `sanitize` when given (R-SAN-12: the visual
    words get the descriptive list, the original name's words don't; `render_name`).
    """
    check = fill_word or sanitize
    head, fill, tail = runs[:at], runs[at][0], runs[at + 1 :]
    head_text = "".join(text for text, _ in head)
    base = _rechecked(head, sanitize, sanitize_generated) if normalize(head_text) else ""
    words = [normalize(check(word)) for word in fill.split("_") if word]
    lead = "_" if fill.startswith("_") or _ends_in_separator(head_text) else ""
    trail = "_" if fill.endswith("_") else ""
    joined = base + lead + "_".join(w for w in words if w) + trail
    joined += "".join(text for text, _ in tail)
    return normalize(sanitize_generated(normalize(joined)))


def _segments(parsed: Template, tokens: Tokens) -> tuple[Segment | None, ...]:
    """The template's pieces for the joining-word trim, in order (NAME-010.D3; Q1).

    The template's fixed text and a kept value (`{reference}`) are protected and stop the
    trim; a generated `{seq}` is protected and passed over; file-derived text is None. Built
    beside `_runs`, not from it: `_runs` merges fixed text into the file-derived run that the
    sanitize split depends on, and the trim must not change what the rules see together.
    """
    pieces: list[Segment | None] = []
    for part in parsed.parts:
        value, kind = (part, _FIXED) if isinstance(part, str) else _field(part, tokens)
        words = tuple(word for word in normalize(value).split("_") if word)
        if not words:
            continue
        pieces.append(None if kind == _FILE else Segment(words, passed=kind == _GENERATED))
    return tuple(pieces)


def _checked(
    runs: list[tuple[str, str]],
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str] | None,
    drop: frozenset[str],
    once: frozenset[str],
    trim: Callable[[str], str] | None = None,
    fill_word: Callable[[str], str] | None = None,
    strict: Callable[[str], str] | None = None,
) -> str:
    """Steps 2 to 3b of `render_name`: normalize, the R-SAN-7 re-check, then R-NAME-9.

    `fill_word` checks the fill's words one by one (`_filled_stem`). Where the fill is joined
    to the rest instead, the whole stem gets `strict` when given: no descriptive list for
    text that may hold the original name's words (R-SAN-12).
    """
    at = next((i for i, (_, kind) in enumerate(runs) if kind == _FILL), None)
    if at is not None and sanitize_generated is not None:
        stem = _filled_stem(runs, at, sanitize, sanitize_generated, fill_word)
    else:
        if at is not None and strict is not None:
            sanitize = strict
        # NAME-009.D1, Q1: with no deterministic rules to run over the joined stem, the one
        # sanitizer given sees the fill joined to the rest, as before; it fails closed.
        plain = [(text, _FILE if kind == _FILL else kind) for text, kind in runs]
        stem = _rechecked(plain, sanitize, sanitize_generated)
    # R-NAME-9 (DOC-027.D2): placeholders dropped, generic words once, then the joining-word
    # trim (DOC-031.D2, NAME-010.D2). NAME-007.D6: the re-check after a drop is deterministic
    # when the caller gave those rules; otherwise the one sanitizer it gave, which fails closed.
    check = sanitize_generated or sanitize
    return prune_checked(stem, check, normalize, drop=drop, once=once, trim=trim)


def _original_head(original: str, ext: str, limit: int) -> str:
    """R-NAME-14 step 2: the first `limit` characters of the original name's normalized stem.

    The extension comes off only when the name ends with the row's own. The count is taken
    after `normalize()`; the cut moves back to the last whole word, unless the first word alone
    is longer, which is cut at `limit` (as NAME-004.D1's word cut does, `_word_cut`).
    """
    suffix = "." + ext.lstrip(".")
    stem = original
    if ext and original.lower().endswith(suffix.lower()):
        stem = original[: -len(suffix)]
    folded = normalize(stem)
    if len(folded) <= limit:
        return folded
    cut = folded[:limit]
    if folded[limit] == "_":
        return cut.rstrip("_")
    head, separator, _ = cut.rpartition("_")
    return head.rstrip("_") if separator and head.rstrip("_") else cut


def _fill_words(
    stem: str, tokens: Tokens, config: NamingConfig, excluded: frozenset[str]
) -> tuple[list[str], frozenset[str]]:
    """R-NAME-14 steps 1 and 2: the words to append to a thin `stem`.

    The visual fields first, `clothing`, then `setting`, then `colors` (DOC-031.D1,
    NAME-010.D1), each whole minus the words the name already holds, stopping after the field
    that brings the count to `min_informative_words` (NAME-008.D5). Then, if it is still short,
    the head of the original name (`_original_head`), minus the words held by then
    (NAME-008.D5). The count here is on text that has not been re-checked yet: `render_name`
    re-checks and counts again.

    Also returns the words that came from the original name (R-SAN-12: they never get the
    descriptive-word list). A word already added from a visual field is the field's.
    """
    held = {word for word in stem.split("_") if word}
    words: list[str] = []
    original: set[str] = set()

    def add(text: str, from_original: bool = False) -> None:
        for word in text.split("_"):
            if word and word not in held:
                held.add(word)
                words.append(word)
                if from_original:
                    original.add(word)

    def short() -> bool:
        return informative("_".join([stem, *words]), excluded) < config.min_informative_words

    for value in (tokens.clothing, tokens.setting, tokens.colors):  # NAME-010.D1
        if not short():
            break
        add(normalize(value))
    if short() and config.original_fallback_chars:
        head = _original_head(tokens.original_sanitized, tokens.ext, config.original_fallback_chars)
        add(head, from_original=True)
    return words, frozenset(original)


def _with_fill(runs: list[tuple[str, str]], words: list[str]) -> list[tuple[str, str]]:
    """`runs` with the fill as its own file-derived run (R-NAME-14 step 3; DOC-027.D7: never
    kept; NAME-009.D1: checked one word per call, `_filled_stem`).

    When `_split` applies, the fill joins the end of the file-derived block, before any kept or
    generated runs after it, so the number stays last and the split still applies; with no
    file-derived words yet, it goes before a trailing number, else at the end. The separator
    the text had before the insertion point is kept after the fill. When `_split` doesn't
    apply, the fill goes at the end (the full path checks everything anyway).
    """
    text = "_".join(words)
    at = len(runs)
    if _split(runs) is not None:
        meaningful = [i for i, (part, kind) in enumerate(runs) if _meaningful(part, kind)]
        if meaningful:
            at = meaningful[-1] + 1
        else:
            numbers = [i for i, (_, kind) in enumerate(runs) if kind == _GENERATED]
            at = numbers[0] if numbers else len(runs)
    if at == len(runs):
        return [*runs, (f"_{text}", _FILL)]
    head = "".join(part for part, _ in runs[:at])
    fill = f"{text}_" if _ends_in_separator(head) else f"_{text}"
    return [*runs[:at], (fill, _FILL), *runs[at:]]


def _cached(sanitize: Callable[[str], str]) -> Callable[[str], str]:
    """`sanitize`, asked once per exact text: the filled pass re-checks the base block the
    first pass already sent, and the entity model isn't asked about it twice (NAME-009.D1,
    Q2). Each `render_name` call makes its own, so no answer crosses rows."""
    answers: dict[str, str] = {}

    def checked(text: str) -> str:
        if text not in answers:
            answers[text] = sanitize(text)
        return answers[text]

    return checked


def _excluded(config: NamingConfig, placeholder_words: frozenset[str]) -> frozenset[str]:
    """The words R-NAME-14 doesn't count: placeholders, generic and camera words."""
    return placeholder_words | config.folded_generic_words() | config.folded_camera_words()


def is_thin(
    stem: str,
    *,
    config: NamingConfig,
    placeholder_words: frozenset[str] = frozenset(),
    nsfw: bool = False,
) -> bool:
    """Whether a final stem has fewer than `min_informative_words` informative words
    (R-NAME-14), never counting an adult row's `nsfw_prefix`.

    The name node counts again on the final stem, after the cap and the collision step's
    suffix re-check, so `thin` matches the name it proposes (NAME-008.D10; #360's review).
    """
    least = config.min_informative_words
    if not least:
        return False
    prefix = config.nsfw_prefix if nsfw else ""
    if prefix and stem.startswith(prefix):
        stem = stem[len(prefix) :]
    return informative(stem, _excluded(config, placeholder_words)) < least


@dataclass(frozen=True)
class Rendered:
    """`render_name`'s result: the stem, and whether R-NAME-14 left it thin."""

    stem: str = field(repr=False)
    thin: bool = False


def render_name(
    template: str | Template,
    tokens: Tokens,
    *,
    config: NamingConfig,
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str] | None = None,
    placeholder_words: frozenset[str] = frozenset(),
    fill: bool = False,
    sanitize_descriptive: Callable[[str], str] | None = None,
) -> Rendered:
    """The normalized stem: prefix and cap applied, before collisions (NAME-001.2).

    1. substitute the tokens and filters;
    2. normalize (R-NAME-5);
    3. re-run the sanitize rules (R-SAN-7), injected so the engine stays pure, and
       normalize again, since a rule's replacement may hold `[` or capitals.
       With `sanitize_generated` (the literal and regex rules only), a generated `{seq}`
       that trails all the file-derived text (DOC-024, NAME-005.D2) and a non-empty
       `{reference}` before or after it (R-SAN-7's exception for a cleared file, R-SAN-10;
       NAME-008.2) are kept out of `sanitize`: see `_split` and `_sanitized_stem`. Without
       it, or when a kept or generated run sits inside the file-derived text or a number
       comes before it (PR #329's privacy review; NAME-008.D8), `sanitize` runs over the
       whole stem, reference and numbers included, and fails closed;
    3b. R-NAME-9 (DOC-027.D2): `placeholder_words` (the sanitize rules' own, NAME-007.D1)
       are dropped, each of `config.generic_words` is kept once, and, last, the words of
       `config.joining_words` are trimmed from both ends while they are file-derived
       (DOC-031.D2, NAME-010.D2, D3; `generic.trim_edges`); see `generic.prune_checked`.
       It runs before the prefix and before `unique()`, so neither is dropped or counted.
       A stem it empties is filled by 3c, else takes step 4 (NAME-010.D4);
    3c. with `fill` (every template but `category-seq`, `keep-original` and `hash`,
       NAME-008.D6), R-NAME-14: a stem with fewer than `min_informative_words` informative
       words gets the words of `_fill_words`, added as file-derived text (`_with_fill`), and
       steps 2 to 3b run again on the whole: the fill gets every rule, `entity` included,
       with no exception (DOC-027.D7), one word per call (NAME-009.D1), and the literal and
       regex rules run over the joined stem (NAME-009.D2; see `_filled_stem`). One attempt;
       a stem still short is kept as it is and reported `thin` (`thin_name`);
    4. an empty stem falls back to `short_hash` (NAME-001.D4);
    5. adult rows get `nsfw_prefix` (R-NAME-8; `""` disables it);
    6. cap at `max_len`, prefix included, keeping the head (NAME-001.D5).

    `sanitize_descriptive` (R-SAN-12, SAN-014.1) is `sanitize` with the descriptive-word list:
    a span of ordinary descriptive words stays. It checks the caption-derived text and the
    fill's visual words. **Never a word from the original file name:** a fill word from the
    original name's head gets `sanitize`, and so does the whole file-derived block of a
    template that reads `{original_sanitized}` or `{ext}`, because its words can't be told
    apart there (the stricter side). Without it, `sanitize` checks everything.
    """
    parsed = template if isinstance(template, Template) else parse(template)
    runs = _runs(parsed, tokens)
    strict = _cached(sanitize)  # NAME-009.D1, Q2: this call only, never across rows
    listed = strict if sanitize_descriptive is None else _cached(sanitize_descriptive)
    sanitize = strict if parsed.reads_original else listed
    once = config.folded_generic_words()
    joining = config.folded_joining_words()
    segments = _segments(parsed, tokens)

    def trim(text: str) -> str:
        return trim_edges(text, joining=joining, segments=segments)

    edges = trim if joining else None  # an empty list turns the trim off (R-NAME-9)
    stem = _checked(runs, sanitize, sanitize_generated, placeholder_words, once, edges)
    thin = False
    least = config.min_informative_words
    if fill and least:
        excluded = _excluded(config, placeholder_words)
        if informative(stem, excluded) < least:
            words, original = _fill_words(stem, tokens, config, excluded)
            if words:

                def fill_word(word: str) -> str:  # R-SAN-12: the original name's words: no list
                    return (strict if word in original else listed)(word)

                runs = _with_fill(runs, words)
                stem = _checked(
                    runs,
                    sanitize,
                    sanitize_generated,
                    placeholder_words,
                    once,
                    edges,
                    fill_word,
                    strict if original else None,
                )
            thin = informative(stem, excluded) < least
    if not stem:
        stem = normalize(tokens.short_hash)  # NAME-001.D4
    prefix = config.nsfw_prefix if tokens.branch == "nsfw" else ""
    return Rendered((prefix + stem)[: config.max_len].rstrip("_"), thin)  # NAME-001.D5


def render(
    template: str | Template,
    tokens: Tokens,
    *,
    config: NamingConfig,
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str] | None = None,
    placeholder_words: frozenset[str] = frozenset(),
) -> str:
    """`render_name` without the R-NAME-14 fill: the stem only (the CLI preview's call)."""
    return render_name(
        template,
        tokens,
        config=config,
        sanitize=sanitize,
        sanitize_generated=sanitize_generated,
        placeholder_words=placeholder_words,
    ).stem
