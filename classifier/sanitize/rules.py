"""Sanitization rules: load `sanitize.yaml` and redact text (DESIGN.md §4.2, R-SAN-3/4/6).

The rules file is git-ignored and holds the human's own values, so no error message here
ever repeats a value from it: messages name `make init` and the key location only
(SAN-001.D1). `before_hash` is keyed with `SANITIZE_LOG_KEY` from the environment
(SAN-001.D5, DOC-007.D2). `sanitize_text` is reused on the rendered name in M5 (R-SAN-7).
"""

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


def _apply_literals(text: str, field: str, rules: Rules, out: list[Redaction]) -> str:
    # One pass over every value, longest first, so a full name wins over its first word
    # and no literal matches inside another literal's replacement.
    values = sorted(
        ((value, rule) for rule in rules.of_type(LiteralRule) for value in rule.values),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    if not values:
        return text
    combined = re.compile(
        "|".join(f"({_literal_pattern(value)})" for value, _ in values), re.IGNORECASE
    )

    def replace(match: re.Match[str]) -> str:
        rule = values[match.lastindex - 1][1]  # type: ignore[operator]
        out.append(Redaction(rule.id, field, before_hash(match[0], rules.log_key), rule.replace))
        return rule.replace

    return combined.sub(replace, text)


def _apply_regexes(text: str, field: str, rules: Rules, out: list[Redaction]) -> str:
    for rule in rules.of_type(RegexRule):

        def replace(match: re.Match[str], rule: RegexRule = rule) -> str:
            if not match[0]:  # an empty match redacts nothing
                return ""
            out.append(
                Redaction(rule.id, field, before_hash(match[0], rules.log_key), rule.replace)
            )
            return rule.replace  # inserted as is: no group expansion

        text = re.sub(rule.pattern, replace, text)
    return text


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


def _apply_entities(
    text: str, field: str, rules: Rules, entity: EntityFn, out: list[Redaction]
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
            if span and label in rule.labels and span in text and not _is_kept(span, kept)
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
    text: str, field: str, rules: Rules, entity: EntityFn | None = None
) -> tuple[str, list[Redaction]]:
    """Redact `text`: literal, then regex, then entity when given (R-SAN-4, SAN-001.D1).

    Returns the redacted text and one `Redaction` per replaced match.
    """
    redactions: list[Redaction] = []
    text = _apply_literals(text, field, rules, redactions)
    text = _apply_regexes(text, field, rules, redactions)
    if entity is not None:
        text = _apply_entities(text, field, rules, entity, redactions)
    return text, redactions


def sanitize_name(
    relative_path: str | PurePosixPath, rules: Rules, entity: EntityFn | None = None
) -> SanitizedName:
    """Redact a source-relative path: each folder segment and the file stem (SAN-001.D1).

    An image extension is split off first and never reaches the rules. Any other dotted
    tail (`first.last`) is part of the name and is redacted with it: fail closed (P-2).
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
    stem, found = sanitize_text(stem, FILENAME, rules, entity)
    redactions.extend(found)
    return SanitizedName(stem, suffix, tuple(segments), tuple(redactions))
