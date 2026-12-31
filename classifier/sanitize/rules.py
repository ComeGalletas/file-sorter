"""Sanitization rules: load `sanitize.yaml` and redact text (DESIGN.md §4.2, R-SAN-3/4/6).

The rules file is git-ignored and holds the human's own values, so no error message here
ever repeats a value from it: messages name `make init` and the key location only
(SAN-001.D1). `before_hash` is keyed with `SANITIZE_LOG_KEY` from the environment
(SAN-001.D5, DOC-007.D2). `sanitize_text` is reused on the rendered name in M5 (R-SAN-7).
"""

import datetime
import hashlib
import hmac
import os
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)

from classifier.graph.ingest_files import IMAGE_EXTENSIONS
from classifier.naming.templates import normalize  # R-NAME-5: the keep list's fold, SAN-008.D1
from classifier.sanitize.descriptive import is_descriptive  # R-SAN-12

LOG_KEY_ENV = "SANITIZE_LOG_KEY"

# SAN-001.D1: space, `_`, `-` and `.` are interchangeable inside a literal value.
SEPARATORS = " _-."

# An EXIF/XMP/IPTC tag name, never free text: a value written there fails at load.
TagName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_:-]{0,63}$")]
# A rule id is a label, never free text: it is printed in repr and stored as
# sanitize_log.rule_id.
RuleId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]


class SanitizeConfigError(Exception):
    """The rules file or the log key is missing or invalid. Never carries a value."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExifSettings(_Strict):
    mode: Literal["strip_all"]
    keep: list[TagName] = Field(
        default_factory=lambda: ["Orientation", "DateTimeOriginal"], repr=False
    )


class LiteralRule(_Strict):
    id: RuleId
    type: Literal["literal"]
    values: list[str] = Field(min_length=1, repr=False)  # the human's values: never printed
    replace: str = Field(repr=False)  # meant as a token, but could hold a name

    @field_validator("values")
    @classmethod
    def _not_only_separators(cls, values: list[str]) -> list[str]:
        for value in values:
            if not value.strip(SEPARATORS):
                raise ValueError("a value is empty or only separators")
        return values


class RegexRule(_Strict):
    id: RuleId
    type: Literal["regex"]
    pattern: str = Field(min_length=1, repr=False)  # may embed a value
    replace: str = Field(repr=False)  # meant as a token, but could hold a name

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, pattern: str) -> str:
        # Raised outside the except block: re.error keeps the pattern, and a chained
        # __context__ would carry it along.
        try:
            re.compile(pattern)
            valid = True
        except re.error:
            valid = False
        if not valid:
            raise ValueError("invalid regex")
        return pattern


class EntityRule(_Strict):
    id: RuleId
    type: Literal["entity"]
    labels: list[Literal["PERSON", "ORG", "LOCATION"]] = Field(min_length=1)
    replace: str = Field(repr=False)  # meant as a token, but could hold a name
    # R-SAN-9, SAN-008.D3: the entity keep list, the human's own words: never printed.
    keep: list[str] = Field(default_factory=list, repr=False)

    @field_validator("keep")
    @classmethod
    def _keep_folds(cls, keep: list[str]) -> list[str]:
        # SAN-008.D1: an entry that folds to nothing could never match a span. The message is
        # fixed text: no entry and no index into the list.
        if any(not normalize(entry) for entry in keep):
            raise ValueError("a keep entry folds to empty")
        return keep

    def kept(self) -> frozenset[str]:
        """The keep entries, folded by R-NAME-5's `normalize` (SAN-008.D1)."""
        return frozenset(normalize(entry) for entry in self.keep)

    @field_validator("replace")
    @classmethod
    def _formats(cls, replace: str) -> str:
        try:
            replace.format(label="PERSON")
            valid = True
        except (KeyError, IndexError, ValueError):
            valid = False
        if not valid:
            raise ValueError("replace may only use the {label} placeholder")
        return replace


class ExifFieldRule(_Strict):
    """Tags that are always removed, even when `exif.keep` names them (SAN-001.D3, D11)."""

    id: RuleId
    type: Literal["exif_field"]
    fields: list[TagName] = Field(min_length=1, repr=False)


Rule = Annotated[LiteralRule | RegexRule | EntityRule | ExifFieldRule, Field(discriminator="type")]


class RulesFile(_Strict):
    exif: ExifSettings
    rules: list[Rule]

    @field_validator("rules")
    @classmethod
    def _unique_ids(cls, rules: list[Rule]) -> list[Rule]:
        ids = [rule.id for rule in rules]
        if len(ids) != len(set(ids)):
            raise ValueError("rule ids must be unique")
        return rules


@dataclass(frozen=True)
class Rules:
    """The loaded rules plus the HMAC key for `before_hash`.

    Its repr shows rule ids and types only: never a value, pattern or the key.
    """

    exif: ExifSettings
    rules: tuple[Rule, ...] = field(repr=False)
    log_key: bytes = field(repr=False)

    def __repr__(self) -> str:
        listed = ", ".join(f"{rule.id}:{rule.type}" for rule in self.rules)
        return f"Rules(exif={self.exif!r}, rules=[{listed}])"

    def of_type[T](self, kind: type[T]) -> list[T]:
        return [rule for rule in self.rules if isinstance(rule, kind)]

    def placeholder_words(self) -> frozenset[str]:
        """The words the rules write in place of a redaction, folded (R-NAME-9, NAME-007.D1).

        The entity rule's `replace` with `{label}` expanded over each of its labels; a literal
        or regex rule's `replace`. Each is folded by `normalize()` and split into words. A
        replacement that folds to nothing adds none, and an all-digit word is never generic
        (NAME-007.D5). It reads each rule's `replace` only: never a literal's `values`, a
        regex's `pattern` or an EXIF field.
        """
        written: list[str] = []
        for rule in self.rules:
            if isinstance(rule, EntityRule):
                written.extend(rule.replace.format(label=label) for label in rule.labels)
            elif isinstance(rule, LiteralRule | RegexRule):
                written.append(rule.replace)
        return frozenset(
            word
            for text in written
            for word in normalize(text).split("_")
            if word and not word.isdigit()
        )


_UNION_TAGS = {"literal", "regex", "entity", "exif_field"}
_KNOWN_KEYS = {
    name
    for model in (RulesFile, ExifSettings, LiteralRule, RegexRule, EntityRule, ExifFieldRule)
    for name in model.model_fields
}


def _where(loc: tuple[int | str, ...]) -> str:
    """The error's location. An unknown key is not named: a misplaced value can land there."""
    text = ""
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        elif part not in _UNION_TAGS:
            name = part if part in _KNOWN_KEYS else "<unknown key>"
            text += f".{name}" if text else name
    return text or "(top level)"


def _describe(error: ValidationError) -> str:
    """Rebuild pydantic's errors from location and type only: its `msg` and `input` may echo
    a value from the rules file (SAN-001.D1)."""
    lines = []
    for err in error.errors():
        reason = err["type"]
        if reason == "value_error":
            reason = str(err.get("ctx", {}).get("error", reason))
        lines.append(f"{_where(err['loc'])}: {reason}")
    return "; ".join(lines)


def log_key(env: Mapping[str, str] | None = None) -> bytes:
    """The `before_hash` HMAC key: the UTF-8 bytes of `SANITIZE_LOG_KEY` as written (SAN-001.D5)."""
    value = (os.environ if env is None else env).get(LOG_KEY_ENV, "")
    if not value.strip():
        raise SanitizeConfigError(f"{LOG_KEY_ENV} is not set: run make init")
    # Raised after the except block: UnicodeEncodeError quotes the character.
    try:
        key = value.encode("utf-8")
    except UnicodeEncodeError:
        key = None
    if key is None:
        raise SanitizeConfigError(f"{LOG_KEY_ENV} is not valid UTF-8 text: run make init")
    return key


def load_rules(path: str | Path, env: Mapping[str, str] | None = None) -> Rules:
    """Load and validate the rules file (`sanitizer.rules_file`), and the log key."""
    file = Path(path)
    if not file.is_file():
        raise SanitizeConfigError(f"rules file not found: {file}; run make init")
    # Each error is raised after its except block, from the location and type only, so the
    # original exception (which quotes the rules text) is not even kept as __context__.
    problem = None
    try:
        text = file.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # it holds the raw bytes
        problem = f"rules file is not UTF-8 text: {file}"
    except OSError:  # SAN-003.3: its message carries the path; fixed text, no path
        problem = "rules file can't be read (sanitizer.rules_file)"
    if problem is not None:
        raise SanitizeConfigError(f"{problem}; compare it with sanitize.example.yaml (make init)")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = f" at line {mark.line + 1}" if mark is not None else ""
        problem = f"rules file is not valid YAML{line}: {file}"
    if problem is not None:
        raise SanitizeConfigError(f"{problem}; compare it with sanitize.example.yaml (make init)")
    if not isinstance(data, dict):
        raise SanitizeConfigError(f"rules file is empty or not a mapping: {file}; run make init")
    try:
        parsed = RulesFile.model_validate(data)
    except ValidationError as exc:
        problem = f"invalid rules file {file}: {_describe(exc)}"
    if problem is not None:
        raise SanitizeConfigError(f"{problem}; compare it with sanitize.example.yaml (make init)")
    return Rules(exif=parsed.exif, rules=tuple(parsed.rules), log_key=log_key(env))


# --- Redaction (R-SAN-3, R-SAN-4, R-SAN-6) ---------------------------------------------

FILENAME = "filename"  # DB-002.D1: the sanitize_log.field values this module writes
PATH_SEGMENT = "path_segment"

# entity(text, labels) -> [(span, label)]: the detector SAN-001.3 adapts (MOD-001.2).
EntityFn = Callable[[str, Sequence[str]], Sequence[tuple[str, str]]]


@dataclass(frozen=True)
class Redaction:
    """One `sanitize_log` row's text fields. The redacted value itself is never kept.

    `after_value` is stored in `sanitize_log` but never printed: `replace` may hold a name.
    """

    rule_id: str
    field: str
    before_hash: str
    after_value: str | None = field(repr=False)
    # SAN-013.2: False only for a name or path `regex` match that is plainly a date or an id
    # (`_plainly_date_or_id`; R-SAN-10, DOC-034.D2). Decided here, from the text the rule saw,
    # because `sanitize_log` keeps no matched text.
    blocks_clearing: bool = True


@dataclass(frozen=True)
class SanitizedName:
    """Only the extension shows in repr: the stem and segments keep any residue of the
    original name that no rule matched."""

    stem: str = field(repr=False)  # stored as files.original_sanitized (SAN-001.D8)
    suffix: str = ""  # the extension, never passed to the rules (SAN-001.D1)
    segments: tuple[str, ...] = field(default=(), repr=False)
    redactions: tuple[Redaction, ...] = field(default=(), repr=False)


def before_hash(value: str, key: bytes) -> str:
    """HMAC-SHA256 of the redacted value, hex (SAN-001.D5, DOC-007.D2).

    `surrogatepass`: a name decoded with surrogateescape (or a Windows file name) may hold
    a lone surrogate, and strict UTF-8 would raise an error quoting it.
    """
    return hmac.new(key, value.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()


def _literal_pattern(value: str) -> str:
    # SAN-001.D1: each separator in the value matches any one of the four.
    sep = "[" + re.escape(SEPARATORS) + "]"
    return sep.join(re.escape(part) for part in re.split(sep, value))


# A text and, per character, whether a rule wrote it (a placeholder; SAN-011.D1).
_Marked = tuple[str, list[bool]]


def _sub_marked(
    pattern: re.Pattern[str], marked: _Marked, replace: Callable[[re.Match[str]], str]
) -> _Marked:
    """`pattern.sub(replace, text)`, also marking each replacement's characters as written by a
    rule. `finditer` finds the same matches as `sub`, so the text is exactly `sub`'s."""
    text, mask = marked
    pieces: list[str] = []
    marks: list[bool] = []
    at = 0
    for match in pattern.finditer(text):
        pieces.append(text[at : match.start()])
        marks.extend(mask[at : match.start()])
        new = replace(match)
        pieces.append(new)
        marks.extend([True] * len(new))
        at = match.end()
    pieces.append(text[at:])
    marks.extend(mask[at:])
    return "".join(pieces), marks


def _apply_literals(marked: _Marked, field: str, rules: Rules, out: list[Redaction]) -> _Marked:
    # One pass over every value, longest first, so a full name wins over its first word
    # and no literal matches inside another literal's replacement.
    values = sorted(
        ((value, rule) for rule in rules.of_type(LiteralRule) for value in rule.values),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    if not values:
        return marked
    combined = re.compile(
        "|".join(f"({_literal_pattern(value)})" for value, _ in values), re.IGNORECASE
    )

    def replace(match: re.Match[str]) -> str:
        rule = values[match.lastindex - 1][1]  # type: ignore[operator]
        out.append(Redaction(rule.id, field, before_hash(match[0], rules.log_key), rule.replace))
        return rule.replace

    return _sub_marked(combined, marked, replace)


# --- SAN-013.2: a date or an id doesn't block clearing (R-SAN-10, DOC-034.D2) -------------

_NAME_FIELDS = (FILENAME, PATH_SEGMENT)
_PLAIN = re.compile(r"[0-9\s._:-]*[0-9][0-9\s._:-]*")  # only digits and separators
# SAN-013.3 (#394): a date is separated throughout (a separator between every group) or a
# compact 8-digit group; a time follows after one separator of its own, separated throughout
# or compact (4 or 6 digits). A whole token of 12 or 14 digits is a compact date and time.
# Only a full date-time with seconds may carry up to two trailing groups (milliseconds or a
# counter). Fixed widths and required separators, so no group can borrow another's digits.
# SAN-013.4 (#397): two trailing groups that read as a local phone number block
# (`_local_number`).
_SEP = r"[-._ ]"
_BEFORE_TIME = r"[-._ T]"
_TIME_SEP = r"[-._: ]"
_TRAILING = r"(?:[-._ ](?P<t1>[0-9]{1,6})(?:[-._ ](?P<t2>[0-9]{1,6}))?)?"
_DATES = (  # (pattern, year last: month and day are tried in both orders)
    (rf"(?P<y>[0-9]{{4}}){_SEP}(?P<m>[0-9]{{1,2}}){_SEP}(?P<d>[0-9]{{1,2}})", False),
    (rf"(?P<m>[0-9]{{1,2}}){_SEP}(?P<d>[0-9]{{1,2}}){_SEP}(?P<y>[0-9]{{4}})", True),
    (r"(?P<y>[0-9]{4})(?P<m>[0-9]{2})(?P<d>[0-9]{2})", False),
    (r"(?P<m>[0-9]{2})(?P<d>[0-9]{2})(?P<y>[0-9]{4})", True),
)
_TIMES = (
    "",
    rf"{_BEFORE_TIME}(?P<hh>[0-9]{{2}}){_TIME_SEP}(?P<mi>[0-9]{{2}})"
    rf"(?:{_TIME_SEP}(?P<ss>[0-9]{{2}}){_TRAILING})?",
    rf"{_BEFORE_TIME}(?P<hh>[0-9]{{2}})(?P<mi>[0-9]{{2}})(?:(?P<ss>[0-9]{{2}}){_TRAILING})?",
)
_DATE_TIMES = (
    *((re.compile(date + time), last) for date, last in _DATES for time in _TIMES),
    (
        re.compile(
            r"(?P<y>[0-9]{4})(?P<m>[0-9]{2})(?P<d>[0-9]{2})(?P<hh>[0-9]{2})(?P<mi>[0-9]{2})"
            rf"(?:(?P<ss>[0-9]{{2}}){_TRAILING})?"
        ),
        False,
    ),
)
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_HEX_ID = re.compile(r"[0-9a-f]{16,}", re.I)  # also every unbroken run of 16+ digits
_TOKEN = re.compile(r"[^_\s]+")  # a token runs between `_`, whitespace and the edges
_NEIGHBOURS = 2  # whole tokens a date-time may add on each side of the matched ones


def _is_date(year: int, month: int, day: int) -> bool:
    if not 1900 <= year <= 2099:
        return False
    try:
        datetime.date(year, month, day)
    except ValueError:
        return False
    return True


def _is_time(match: re.Match[str]) -> bool:
    found = match.groupdict()
    if found.get("hh") is None:  # a date alone, or no time group in this pattern
        return True
    return int(found["hh"]) < 24 and int(found["mi"]) < 60 and int(found.get("ss") or 0) < 60


def _local_number(match: re.Match[str]) -> bool:
    """SAN-013.4 (#397): two trailing groups shaped like a local phone number: a last group of
    4 or 5 digits and at least 7 digits in all (3-4, 4-4, 6-4, 5-5, any separator). Milliseconds
    alone, or a counter such as `273_273298` (a 6-digit last group), aren't one."""
    found = match.groupdict()
    first, last = found.get("t1"), found.get("t2")
    if first is None or last is None:
        return False
    return len(last) in (4, 5) and len(first) + len(last) >= 7


def _is_date_time(text: str) -> bool:
    for pattern, year_last in _DATE_TIMES:
        if (m := pattern.fullmatch(text)) and _is_time(m) and not _local_number(m):
            y, a, b = int(m["y"]), int(m["m"]), int(m["d"])
            if _is_date(y, a, b) or (year_last and _is_date(y, b, a)):
                return True
    return False


def _plainly_date_or_id(match: re.Match[str]) -> bool:
    """True when a regex match holds only digits and separators and all of its digits belong to
    a valid date (with or without a time), a UUID, a hex id of 16 or more characters, or a run
    of 16 or more digits (R-SAN-10, DOC-034.D2).

    The decision reads whole tokens, never the match alone (#387's note): the tokens the match
    touches must be exactly a UUID or a hex id, or, with up to `_NEIGHBOURS` whole tokens on
    either side, exactly a date-time, so a time matched alone counts beside its date
    (SAN-013.3). Decided on the text the rule saw, so a placeholder an earlier rule wrote into
    a token makes it fail. Anything else, `+`, `(` and `)` included, is doubtful: False (fail
    closed).
    """
    if not _PLAIN.fullmatch(match[0]):
        return False
    text = match.string
    spans = [(t.start(), t.end()) for t in _TOKEN.finditer(text)]
    touched = [i for i, (s, e) in enumerate(spans) if s < match.end() and e > match.start()]
    if not touched:
        return False
    first, last = touched[0], touched[-1]
    context = text[spans[first][0] : spans[last][1]]
    if _UUID.fullmatch(context) or _HEX_ID.fullmatch(context):
        return True
    return any(
        _is_date_time(text[spans[lo][0] : spans[hi][1]])
        for lo in range(max(0, first - _NEIGHBOURS), first + 1)
        for hi in range(last, min(len(spans) - 1, last + _NEIGHBOURS) + 1)
    )


def _apply_regexes(marked: _Marked, field: str, rules: Rules, out: list[Redaction]) -> _Marked:
    for rule in rules.of_type(RegexRule):

        def replace(match: re.Match[str], rule: RegexRule = rule) -> str:
            if not match[0]:  # an empty match redacts nothing
                return ""
            blocks = field not in _NAME_FIELDS or not _plainly_date_or_id(match)
            hashed = before_hash(match[0], rules.log_key)
            out.append(Redaction(rule.id, field, hashed, rule.replace, blocks))
            return rule.replace  # inserted as is: no group expansion

        marked = _sub_marked(re.compile(rule.pattern), marked, replace)
    return marked


def _deterministic(text: str, field: str, rules: Rules, out: list[Redaction]) -> _Marked:
    """The literal, then the regex rules (R-SAN-4), with the placeholders they wrote marked."""
    marked = _apply_literals((text, [False] * len(text)), field, rules, out)
    return _apply_regexes(marked, field, rules, out)


def _folds_whole(span: str) -> bool:
    """True when the ASCII fold loses no letter or digit of `span` (SAN-008.D1, PR #333).

    `normalize()` drops what has no ASCII fold, so a name in such a script beside an entry
    would fold to the entry alone. Each alphanumeric character must fold, as `normalize()`
    folds it, to at least one `[a-z0-9]`; separators and other symbols may fold away.
    """
    for char in span:
        if char.isalnum():
            folded = unicodedata.normalize("NFKD", char).encode("ascii", "ignore").decode("ascii")
            if not any(c.isalnum() for c in folded):
                return False
    return True


def _is_kept(span: str, kept: frozenset[str]) -> bool:
    """R-SAN-9: the whole folded span is an entry, and the fold lost nothing (SAN-008.D1)."""
    return bool(kept) and normalize(span) in kept and _folds_whole(span)


def _too_short(span: str) -> bool:
    """SAN-015.1 (#404): fewer than 2 letters or digits can't carry a name. Such a span is
    ignored, since replacing it hits that character inside other words (`hat coat` with `a`)."""
    return sum(char.isalnum() for char in span) < 2


def _spares(span: str, kept: frozenset[str], descriptive: bool) -> bool:
    """A span the entity rule leaves alone: one with fewer than 2 letters or digits
    (SAN-015.1), one on the keep list (R-SAN-9), or, where the caller asks for it (caption
    fields and the rendered name, never the file name or path), one made only of ordinary
    descriptive words (R-SAN-12, DOC-034.D3). Any other span is replaced wherever the text
    holds it, inside a longer word too (#404: a name can be joined into one)."""
    return _too_short(span) or _is_kept(span, kept) or (descriptive and is_descriptive(span))


def _apply_entities(
    text: str,
    field: str,
    rules: Rules,
    entity: EntityFn,
    out: list[Redaction],
    descriptive: bool = False,
) -> str:
    for rule in rules.of_type(EntityRule):
        kept = rule.kept()
        # R-SAN-9, SAN-008.D4: the keep list drops a span after the model answers and before
        # replacement, whatever the backend and caller (the R-SAN-7 re-check included). D1: only
        # a span whose whole folded text is an entry; D2: a span made of entries is still
        # replaced unless it is an entry itself, so the list fails closed.
        spans = {
            (span, label)
            for span, label in entity(text, list(rule.labels))
            if span
            and label in rule.labels
            and span in text
            and not _spares(span, kept, descriptive)
        }
        for span, label in sorted(spans, key=lambda pair: len(pair[0]), reverse=True):
            after = rule.replace.format(label=label)
            hashed = before_hash(span, rules.log_key)
            count = text.count(span)
            if not count:  # already covered by a longer span
                continue
            out.extend(Redaction(rule.id, field, hashed, after) for _ in range(count))
            text = text.replace(span, after)
    return text


def sanitize_text(
    text: str,
    field: str,
    rules: Rules,
    entity: EntityFn | None = None,
    *,
    descriptive: bool = False,
) -> tuple[str, list[Redaction]]:
    """Redact `text`: literal, then regex, then entity when given (R-SAN-4, SAN-001.D1).

    `descriptive` (R-SAN-12): an entity span made only of ordinary descriptive words is kept.
    Only the caption's fields and the rendered name ask for it; the original file name and
    path never do (`sanitize_name`). The literal and regex rules run over every word either way.

    Returns the redacted text and one `Redaction` per replaced match.
    """
    redactions: list[Redaction] = []
    text, _ = _deterministic(text, field, rules, redactions)
    if entity is not None:
        text = _apply_entities(text, field, rules, entity, redactions, descriptive)
    return text, redactions


# SAN-011.D1, #371's Q1: a word is a run of letters and digits; an inner `-` or `'` joins one.
_WORD = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*")


def _unmarked_view(text: str, mask: list[bool]) -> tuple[str, list[int]]:
    """`text` without its placeholders, for the entity model (DOC-030.D1 step 1), and where
    each kept character sits in `text`. The whitespace a placeholder leaves on either side is
    collapsed to one space, or dropped at the ends (#371's Q1); the rest is kept as written."""
    view: list[str] = []
    where: list[int] = []
    gap = False  # a placeholder was cut since the last non-space character
    for at, char in enumerate(text):
        if mask[at]:
            gap = True
            continue
        if char.isspace():
            if gap and (not view or view[-1].isspace()):
                continue
        else:
            gap = False
        view.append(char)
        where.append(at)
    if gap:
        while view and view[-1].isspace():
            view.pop()
            where.pop()
    return "".join(view), where


def _found(
    entity: EntityFn, text: str, rule: EntityRule, descriptive: bool = False
) -> set[tuple[str, str]]:
    """The model's spans in `text` for `rule`, filtered as `_apply_entities` does: the rule's
    labels, a span the text holds, the keep list (R-SAN-9, SAN-008.D4) and, when asked, the
    descriptive words (R-SAN-12)."""
    kept = rule.kept()
    return {
        (span, label)
        for span, label in entity(text, list(rule.labels))
        if span and label in rule.labels and span in text and not _spares(span, kept, descriptive)
    }


def _occurrences(text: str, spans: set[tuple[str, str]]) -> list[tuple[int, int, str, str]]:
    """Each `(start, end, span, label)` occurrence, longest span first; an occurrence that
    overlaps a longer one already taken is skipped, as `_apply_entities` skips a covered span."""
    taken: list[tuple[int, int, str, str]] = []
    for span, label in sorted(spans, key=lambda pair: (-len(pair[0]), pair)):
        at = text.find(span)
        while at != -1:
            end = at + len(span)
            if not any(at < e and s < end for s, e, _, _ in taken):
                taken.append((at, end, span, label))
            at = text.find(span, end)
    return taken


def _visual_entity_rule(
    marked: _Marked,
    field: str,
    rules: Rules,
    rule: EntityRule,
    entity: EntityFn,
    out: list[Redaction],
    descriptive: bool = False,
) -> _Marked:
    """DOC-030.D1 steps 2 and 3 for one entity rule (SAN-011.D1); R-SAN-12 filters both calls."""
    text, mask = marked
    view, where = _unmarked_view(text, mask)
    if not view.strip():
        return marked  # nothing but placeholders: nothing to send
    first = _occurrences(view, _found(entity, view, rule, descriptive))
    words = [(m.start(), m.end()) for m in _WORD.finditer(view)]
    hit = [w for w in words if any(s < w[1] and w[0] < e for s, e, _, _ in first)]
    edits: list[tuple[int, int, str, str]] = []  # view positions, span, label
    if len(hit) == 1:  # one word: replaced as today, with no second call (#371's Q4)
        edits = first
    elif len(hit) >= 2:  # each word asked again alone (#371's Q3: that call's spans)
        alone: dict[str, list[tuple[int, int, str, str]]] = {}
        for start, end in hit:
            word = view[start:end]
            if word not in alone:
                alone[word] = _occurrences(word, _found(entity, word, rule, descriptive))
            edits.extend((start + s, start + e, span, label) for s, e, span, label in alone[word])
    for start, end, span, label in sorted(edits, reverse=True):
        after = rule.replace.format(label=label)
        out.append(Redaction(rule.id, field, before_hash(span, rules.log_key), after))
        low, high = where[start], where[end - 1] + 1  # a placeholder inside goes with it
        text = text[:low] + after + text[high:]
        mask = mask[:low] + [True] * len(after) + mask[high:]
    return text, mask


def sanitize_visual(
    text: str,
    field: str,
    rules: Rules,
    entity: EntityFn | None = None,
    *,
    descriptive: bool = False,
) -> tuple[str, list[Redaction]]:
    """`sanitize_text` for a caption's visual field: whole field, then words (DOC-030.D1).

    1. The literal and regex rules run over the whole field; the placeholders they write are
       never sent to the entity model.
    2. One entity call per rule sees the rest of the field (`_unmarked_view`). A word it
       doesn't flag is kept.
    3. When it flags two or more words, as one span or several, each of them is asked again
       alone, and only a word flagged alone is replaced; one flagged word is replaced as
       today, with no second call.

    The keep list (R-SAN-9) filters both calls; a failed call raises, so nothing is returned
    half-checked (fail closed); the redactions hold only the final replacements. Accepted
    gap (DOC-030.D2): a multi-word name with no word flagged alone stays. `descriptive` is
    `sanitize_text`'s (R-SAN-12), applied to both calls. Without `entity`, this is
    `sanitize_text`.
    """
    redactions: list[Redaction] = []
    marked = _deterministic(text, field, rules, redactions)
    if entity is not None:
        for rule in rules.of_type(EntityRule):
            marked = _visual_entity_rule(
                marked, field, rules, rule, entity, redactions, descriptive
            )
    return marked[0], redactions


def _is_extension(piece: str) -> bool:
    return f".{piece.lower()}" in IMAGE_EXTENSIONS


def sanitize_stem(
    stem: str, rules: Rules, entity: EntityFn | None = None
) -> tuple[str, list[Redaction]]:
    """`sanitize_text` for a file stem, with every image-extension piece held out (R-SAN-3).

    SAN-013.1 (DOC-034.D1): a `.`-separated piece that is exactly an image extension
    (`IMAGE_EXTENSIONS`, any case) never reaches the rules wherever it stands, because a short
    literal value can match inside it. Each run of other pieces between them is redacted on its
    own, its dots kept, and the pieces are put back in place, so the stem reads the same apart
    from the redactions. Any other dotted piece is part of the name: fail closed (P-2).
    """
    parts: list[str] = []
    run: list[str] = []
    redactions: list[Redaction] = []

    def flush() -> None:
        if run:
            clean, found = sanitize_text(".".join(run), FILENAME, rules, entity)
            parts.append(clean)
            redactions.extend(found)
            run.clear()

    for piece in stem.split("."):
        if _is_extension(piece):
            flush()
            parts.append(piece)
        else:
            run.append(piece)
    flush()
    return ".".join(parts), redactions


def sanitize_name(
    relative_path: str | PurePosixPath, rules: Rules, entity: EntityFn | None = None
) -> SanitizedName:
    """Redact a source-relative path: each folder segment and the file stem (SAN-001.D1).

    An image extension is split off first and never reaches the rules, nor does an image
    extension inside the stem (`sanitize_stem`, SAN-013.1). Any other dotted tail
    (`first.last`) is part of the name and is redacted with it: fail closed (P-2).
    """
    path = PurePosixPath(relative_path)
    if path.is_absolute() or not path.name or ".." in path.parts:
        raise ValueError("expected a path relative to source_root")
    if path.suffix.lower() in IMAGE_EXTENSIONS:
        stem, suffix = path.stem, path.suffix
    else:
        stem, suffix = path.name, ""
    redactions: list[Redaction] = []
    segments = []
    for segment in path.parts[:-1]:
        clean, found = sanitize_text(segment, PATH_SEGMENT, rules, entity)
        segments.append(clean)
        redactions.extend(found)
    stem, found = sanitize_stem(stem, rules, entity)
    redactions.extend(found)
    return SanitizedName(stem, suffix, tuple(segments), tuple(redactions))
