"""Typed configuration (DESIGN.md §6, CFG-001, R-CFG-1).

`config.yaml` holds container paths only. Every section is a strict model: an unknown key
is an error. `models.vlm_nsfw` is the human's Q-1 answer (MOD-004.1); agents never pick or
change a model tag. The SigLIP-era keys `classify.*.default_min_score` and `margin` are
kept but unread on the VLM path (CLS-004.D7, DOC-009.D3).

No error raised by `load_config` repeats a value from the file or the environment: messages
name the file, the key location and the error type only (CFG-002).
"""

import math
import os
import posixpath
from enum import IntEnum
from pathlib import Path, PurePosixPath
from typing import Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)

CONFIG_ENV = "CLASSIFIER_CONFIG"
DSN_ENV = "DB_DSN"


class ConfigError(Exception):
    """The configuration cannot be loaded or is not allowed."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PathsConfig(_Section):
    source_root: str
    results_root: str


class FoldersConfig(_Section):
    auto_create: bool
    layout: str
    no_topic: str
    animated_subfolder: bool


class ModelsConfig(_Section):
    classifier: str
    nsfw: str
    vlm_safe: str
    vlm_nsfw: str  # the adult caption model: the human's Q-1 answer, required (MOD-004.1)
    text_llm: str
    text_embed: str


class NsfwLevel(IntEnum):
    """The VLM's NSFW level, ordered: adult means `level >= nsfw.min_level` (CLS-004.D3)."""

    safe = 0
    suggestive = 1
    nudity = 2
    explicit = 3


# CFG-003.1: the SigLIP keys below no longer decide anything (CLS-004.D7). They are kept,
# parseable and optional, but unread on the VLM path (DOC-009.D3).
class AxisConfig(_Section):
    default_min_score: float | None = None  # calibrated in M3 (R-CLS-8)
    margin: float | None = None


class ClassifyConfig(_Section):
    score: Literal["sigmoid", "cosine"] | None = None
    format: AxisConfig = AxisConfig()
    topic: AxisConfig = AxisConfig()


class CrossCheckConfig(_Section):
    """The Falconsai cross-check (CLS-004.D5): both null turns it off.

    Errors name the key and the error type only, never the value (CFG-002).
    """

    safe_above: float | None = None
    adult_below: float | None = None

    @field_validator("safe_above", "adult_below", mode="before")
    @classmethod
    def _real_number(cls, value: object) -> object:
        # A bool is an int to Python; a YAML `true` here is a mistake, not 1.0.
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value

    @field_validator("safe_above", "adult_below")
    @classmethod
    def _unit_interval(cls, value: float | None) -> float | None:
        if value is not None and not (math.isfinite(value) and 0.0 <= value <= 1.0):
            raise ValueError("must be within [0, 1]")
        return value

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if (
            self.safe_above is not None
            and self.adult_below is not None
            and self.adult_below >= self.safe_above
        ):
            raise ValueError("adult_below must be below safe_above")
        return self


class NsfwConfig(_Section):
    threshold: float | None = None  # obsolete (CLS-004.D3): replaced by min_level
    min_level: NsfwLevel  # required: the VLM path has no default (CLS-004.D3)
    cross_check: CrossCheckConfig = CrossCheckConfig()
    # CLS-007.D3: a `safe` level with traces counts as `suggestive`, never higher; off by default.
    conservative_traces: bool = False
    mode: Literal["mirror", "separate"]
    root: str

    @field_validator("min_level", mode="before")
    @classmethod
    def _level_by_name(cls, value: object) -> object:
        # `suggestive | nudity | explicit` only: not `safe`, and not a number (CLS-004.D3).
        if isinstance(value, str) and value in ("suggestive", "nudity", "explicit"):
            return NsfwLevel[value]
        raise ValueError("must be suggestive, nudity or explicit")


class NamingConfig(_Section):
    default_template: str
    nsfw_template: str | None = None
    nsfw_prefix: str
    max_len: int
    # R-NAME-9, NAME-007.D3: the human's own generic words, each kept at most once per name.
    generic_words: list[str] = Field(default_factory=list, repr=False)
    # R-NAME-14 (DOC-027.D3): a thinner name is filled from the visual fields, then from the
    # sanitized original name. 0 turns the fill off.
    min_informative_words: int = 3
    original_fallback_chars: int = 15
    # R-SAN-10 (DOC-027): a file the privacy check clears keeps its fictional {reference}, and
    # the caption model gets its deterministic-only original stem; false turns both off.
    # Strict: only a real true/false, never a coerced string or number (CAP-005.2).
    fictional_names: StrictBool = True
    # Camera-style stem words, never informative (R-NAME-14). DESIGN §6's default list.
    camera_words: list[str] = Field(
        default_factory=lambda: [
            "img",
            "dsc",
            "dscn",
            "dcim",
            "pxl",
            "mvimg",
            "vid",
            "screenshot",
            "photo",
            "image",
        ]
    )
    # R-NAME-9 (DOC-031.D2, NAME-010.2): dropped from the start and end of a name while they are
    # file-derived. DESIGN §6's default list; [] turns the trim off.
    joining_words: list[str] = Field(
        default_factory=lambda: [
            "a",
            "an",
            "and",
            "at",
            "by",
            "for",
            "from",
            "in",
            "of",
            "on",
            "or",
            "the",
            "to",
            "with",
        ]
    )

    @field_validator("generic_words", "camera_words", "joining_words")
    @classmethod
    def _one_word_each(cls, words: list[str]) -> list[str]:
        # NAME-007.D3, D5: each entry folds to exactly one word that isn't all digits (a
        # generated number is never generic). The same for camera_words (NAME-008.1) and
        # joining_words (NAME-010.2): a whole word is matched, and a number is never trimmed. Fixed
        # text: no entry and no index.
        from classifier.naming.templates import normalize  # templates imports this module

        for word in words:
            folded = normalize(word)
            if not folded or "_" in folded or folded.isdigit():
                raise ValueError("a listed word must fold to one word that isn't all digits")
        return words

    def folded_generic_words(self) -> frozenset[str]:
        """`generic_words` folded by R-NAME-5's `normalize()` (NAME-007.D3)."""
        from classifier.naming.templates import normalize

        return frozenset(normalize(word) for word in self.generic_words)

    def folded_camera_words(self) -> frozenset[str]:
        """`camera_words` folded by R-NAME-5's `normalize()` (R-NAME-14)."""
        from classifier.naming.templates import normalize

        return frozenset(normalize(word) for word in self.camera_words)

    def folded_joining_words(self) -> frozenset[str]:
        """`joining_words` folded by R-NAME-5's `normalize()` (R-NAME-9, NAME-010.2)."""
        from classifier.naming.templates import normalize

        return frozenset(normalize(word) for word in self.joining_words)

    @field_validator("max_len", "min_informative_words", "original_fallback_chars", mode="before")
    @classmethod
    def _not_a_bool(cls, value: object) -> object:
        # A bool is an int to Python; a YAML `true` here is a mistake, not 1.
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value

    @field_validator("max_len")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be positive")
        return value

    @field_validator("min_informative_words", "original_fallback_chars")
    @classmethod
    def _not_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("must not be negative")
        return value

    @model_validator(mode="after")
    def _prefix_fits(self) -> Self:
        # R-NAME-8: the prefix sits inside the cap, so it must leave room for the name itself
        # (MOD-004.1.2). Fixed text: never the prefix.
        if len(self.nsfw_prefix) >= self.max_len:
            raise ValueError("nsfw_prefix must be shorter than max_len (R-NAME-8)")
        return self


class SimilarityConfig(_Section):
    image: float
    text: float


class RagConfig(_Section):
    top_k: int
    min_similarity: SimilarityConfig
    max_exemplars: int
    web_backend: Literal["searxng", "brave", "claude"]
    web_for_nsfw: Literal["text_only", False]


class SanitizerConfig(_Section):
    backend: Literal["local", "claude"]
    rules_file: str
    ocr: bool


class WatchConfig(_Section):
    debounce_s: float
    polling: Literal["auto", True, False]


class ThumbsConfig(_Section):
    size: int


class DeletionConfig(_Section):
    enabled: bool = False  # R-FOP-0: purge-sources / delete refuse unless true


class ApiConfig(_Section):
    host: str
    port: int


class DbConfig(_Section):
    # CFG-001.D2: null in config.yaml, filled from DB_DSN by load_config. It holds the
    # database password, so it is kept out of repr.
    dsn: str | None = Field(default=None, repr=False)


class Config(_Section):
    paths: PathsConfig
    folders: FoldersConfig
    models: ModelsConfig
    classify: ClassifyConfig = ClassifyConfig()
    nsfw: NsfwConfig
    naming: NamingConfig
    rag: RagConfig
    sanitizer: SanitizerConfig
    watch: WatchConfig
    thumbs: ThumbsConfig
    deletion: DeletionConfig = DeletionConfig()
    api: ApiConfig
    db: DbConfig


def _key_names(model: type[BaseModel]) -> frozenset[str]:
    names: set[str] = set()
    for name, info in model.model_fields.items():
        names.add(name)
        if isinstance(info.annotation, type) and issubclass(info.annotation, BaseModel):
            names |= _key_names(info.annotation)
    return frozenset(names)


_KNOWN_KEYS = _key_names(Config)


def _where(loc: tuple[int | str, ...]) -> str:
    """The error's location. An unknown key is not named: a misplaced value can land there.

    The config has no lists, so an int part (an int or bool YAML key) is an unknown key too.
    """
    text = ""
    for part in loc:
        known = isinstance(part, str) and part in _KNOWN_KEYS
        name = part if known else "<unknown key>"
        text += f".{name}" if text else str(name)
    return text or "(top level)"


def _describe(error: ValidationError) -> str:
    """Rebuild pydantic's errors from location and type only: its `msg` and `input` may echo
    a value from the file (CFG-002)."""
    return "; ".join(f"{_where(err['loc'])}: {err['type']}" for err in error.errors())


def _normalised(path: str) -> PurePosixPath:
    normal = posixpath.normpath(path)
    if normal.startswith("//"):  # normpath keeps exactly two leading slashes (POSIX)
        normal = "/" + normal.lstrip("/")
    return PurePosixPath(normal)


def check_roots(config: Config) -> None:
    """Refuse unless both roots are absolute, distinct and not nested (R-FOP-9, CFG-002).

    Pure path comparison: trailing slashes, `//` and `..` segments are normalised first,
    and nothing on disk is touched. The messages name the keys, never the paths.
    """
    source = _normalised(config.paths.source_root)
    results = _normalised(config.paths.results_root)
    if not (source.is_absolute() and results.is_absolute()):
        raise ConfigError(
            "paths.source_root and paths.results_root must both be absolute container "
            "paths (R-FOP-9)"
        )
    if source == results or source in results.parents or results in source.parents:
        raise ConfigError(
            "paths.source_root and paths.results_root must not be the same "
            "or nested in one another (R-FOP-9)"
        )


def load_config(path: str | Path | None = None) -> Config:
    """Load the config once: `path`, else `$CLASSIFIER_CONFIG`.

    The DSN comes from `$DB_DSN` only; a non-null `db.dsn` in the file is refused (CFG-001.D2).
    """
    source = path if path is not None else os.environ.get(CONFIG_ENV)
    if not source:
        raise ConfigError(f"no config file: pass a path or set {CONFIG_ENV}")
    file = Path(source)
    if not file.is_file():
        raise ConfigError(f"config file not found: {file}")
    # Each error is raised after its except block, from the location and type only, so the
    # original exception (which quotes the file's text) is not even kept as __context__.
    problem = None
    try:
        text = file.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # it holds the raw bytes
        problem = f"config file is not UTF-8 text: {file}"
    except OSError:
        problem = f"config file can't be read: {file}"
    if problem is not None:
        raise ConfigError(problem)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = f" at line {mark.line + 1}" if mark is not None else ""
        problem = f"config file is not valid YAML{line}: {file}"
    if problem is not None:
        raise ConfigError(problem)
    if not isinstance(data, dict):
        raise ConfigError(f"config file is not a mapping: {file}")
    try:
        config = Config.model_validate(data)
    except ValidationError as exc:
        problem = f"invalid config file {file}: {_describe(exc)}"
    if problem is not None:
        raise ConfigError(problem)
    if config.db.dsn is not None:  # CFG-001.D2: secrets come from the environment only
        raise ConfigError(f"db.dsn must be null in the config file, set {DSN_ENV}: {file}")
    check_roots(config)
    dsn = os.environ.get(DSN_ENV)
    if not dsn:
        raise ConfigError(f"no database DSN: set {DSN_ENV}")
    config.db.dsn = dsn
    return config
