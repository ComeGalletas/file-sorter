"""NAME-001.1: the template engine (R-NAME-1, R-NAME-2, R-NAME-3, R-NAME-5, R-NAME-7, R-NAME-8,
R-SAN-7).

Pure: no I/O, no logging, no model calls. Errors are fixed text and never quote the
template, a token value or a name (privacy items 2 and 19).

Grammar: literal text and fields `{name[:width]|filter|filter...}`. Filters are `title`,
`max=N` and `or=<fallback>`, where the fallback is literal text or one `{token}`
(NAME-001.D2). Only `seq` takes a `:width`. `max=N` cuts at the last word boundary within
N characters (NAME-004.D1).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType

from classifier.config import NamingConfig
from classifier.naming.generic import prune_checked  # R-NAME-9

# R-NAME-2's tokens.
TOKENS = frozenset(
    {
        "subject",
        "detail",
        "caption",
        "tags",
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

MAX_TEMPLATE_LEN = 200  # DB-009.1's naming_templates.template column

# R-NAME-1; NAME-001.D1 (descriptive) and NAME-001.D2 (the others). Only `category-seq`
# numbers every file; the rest carry no {seq} and get a number only when the name is taken
# (DOC-026.D2, NAME-006.D4; R-NAME-6).
BUILTINS = MappingProxyType(
    {
        "descriptive": "{subject}_{detail|max=40}",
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
    reference: str = field(default="", repr=False)  # empty until M6 (R-NAME-7)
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


def _cut(value: str, limit: int) -> str:
    """`|max=N`: the longest head of at most N characters that ends at a word boundary.

    NAME-004.D1: a value of at most N characters is unchanged; trailing separators are
    dropped; a first word longer than N is still cut at N.
    """
    if len(value) <= limit:
        return value
    for end in range(limit, 0, -1):  # value[limit] exists: len(value) > limit
        if _is_boundary(value[end]):
            head = value[:end]
            while head and _is_boundary(head[-1]):
                head = head[:-1]
            if head:
                return head
    return value[:limit]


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


def _field(part: Field, tokens: Tokens) -> tuple[str, bool]:
    """The field's value, and whether the node generated it: a `{seq}`, used directly or as
    the `or=` fallback that was taken (DOC-024). Every other value is file-derived."""
    value = _value(part.ref, tokens)
    generated = part.ref.name == "seq"
    for f in part.filters:  # left to right
        if f.kind == "or":
            if not value.strip():
                if isinstance(f.arg, Ref):
                    value, generated = _value(f.arg, tokens), f.arg.name == "seq"
                else:
                    value, generated = str(f.arg), False
        elif f.kind == "max":
            value = _cut(value, int(f.arg))  # type: ignore[arg-type]  # NAME-004.D1
        else:  # title
            value = value.title()
    return value, generated


def _runs(parsed: Template, tokens: Tokens) -> list[tuple[str, bool]]:
    """The rendered template as runs of file-derived text and generated numbers, in order."""
    runs: list[tuple[str, bool]] = []
    for part in parsed.parts:
        value, generated = (part, False) if isinstance(part, str) else _field(part, tokens)
        if runs and runs[-1][1] == generated:
            runs[-1] = (runs[-1][0] + value, generated)
        else:
            runs.append((value, generated))
    return runs


def _ends_in_separator(text: str) -> bool:
    """Whether `normalize()` would see a separator at the end of `text`."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return _NON_NAME.sub("_", folded.lower()).endswith("_")


def _trailing_split(runs: list[tuple[str, bool]]) -> tuple[str, str] | None:
    """`(head, tail)` when every generated number comes after all the file-derived text, or
    None. The head is all of that text, the tail the numbers and separators after it.

    PR #329's privacy review (lead, provisional, for the human): only a trailing number is
    kept out of the entity model, so the model still sees all the file-derived text whole,
    in one call. A number before file-derived text (a `{seq}` in the middle of a user
    template) would cut a name in two, so that rendering takes the full path and fails
    closed. Text that normalizes to nothing (a separator) doesn't count as file-derived.
    """
    first = next(i for i, (_, generated) in enumerate(runs) if generated)
    tail = runs[first:]
    if any(not generated and normalize(text) for text, generated in tail):
        return None
    return "".join(text for text, _ in runs[:first]), "".join(text for text, _ in tail)


def _sanitized_stem(
    head: str,
    tail: str,
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str],
) -> str:
    """R-SAN-7 with DOC-024 (NAME-005.D2): all the file-derived text gets every rule, in one
    call, skipped when it normalizes to nothing. The trailing numbers are put back after it,
    with the separator the text had there, and the whole stem is re-checked with the
    deterministic rules, so a literal or regex value spanning text and number still goes."""
    text = normalize(head)
    core = normalize(sanitize(text)) if text else ""
    joined = core + ("_" if _ends_in_separator(head) else "") + tail
    return normalize(sanitize_generated(normalize(joined)))


def render(
    template: str | Template,
    tokens: Tokens,
    *,
    config: NamingConfig,
    sanitize: Callable[[str], str],
    sanitize_generated: Callable[[str], str] | None = None,
    placeholder_words: frozenset[str] = frozenset(),
) -> str:
    """The normalized stem: prefix and cap applied, before collisions (NAME-001.2).

    1. substitute the tokens and filters;
    2. normalize (R-NAME-5);
    3. re-run the sanitize rules (R-SAN-7), injected so the engine stays pure, and
       normalize again, since a rule's replacement may hold `[` or capitals.
       With `sanitize_generated` (the literal and regex rules only, DOC-024), a generated
       `{seq}` that trails all the file-derived text is kept out of `sanitize`
       (NAME-005.D2; every built-in): see `_trailing_split` and `_sanitized_stem`. Without
       it, with no `{seq}` rendered, or with a `{seq}` before file-derived text (PR #329's
       privacy review), `sanitize` runs over the whole stem, numbers included, as before;
    3b. R-NAME-9 (DOC-027.D2): `placeholder_words` (the sanitize rules' own, NAME-007.D1)
       are dropped, and each of `config.generic_words` is kept once; see
       `generic.prune_checked`. It runs before the prefix and before `unique()`, so neither
       is dropped or counted;
    4. an empty stem falls back to `short_hash` (NAME-001.D4);
    5. adult rows get `nsfw_prefix` (R-NAME-8; `""` disables it);
    6. cap at `max_len`, prefix included, keeping the head (NAME-001.D5).
    """
    parsed = template if isinstance(template, Template) else parse(template)
    runs = _runs(parsed, tokens)
    has_number = any(generated for _, generated in runs)
    split = _trailing_split(runs) if has_number and sanitize_generated is not None else None
    if split is not None and sanitize_generated is not None:
        stem = _sanitized_stem(*split, sanitize, sanitize_generated)
    else:
        stem = normalize(sanitize(normalize("".join(text for text, _ in runs))))
    # R-NAME-9 (DOC-027.D2): placeholders dropped, generic words once. NAME-007.D6: the
    # re-check after a drop is deterministic when the caller gave those rules; otherwise the
    # one sanitizer it gave, which fails closed.
    stem = prune_checked(
        stem,
        sanitize_generated or sanitize,
        normalize,
        drop=placeholder_words,
        once=config.folded_generic_words(),
    )
    if not stem:
        stem = normalize(tokens.short_hash)  # NAME-001.D4
    prefix = config.nsfw_prefix if tokens.branch == "nsfw" else ""
    return (prefix + stem)[: config.max_len].rstrip("_")  # NAME-001.D5
