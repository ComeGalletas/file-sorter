"""NAME-001.1: the template engine (R-NAME-1, R-NAME-2, R-NAME-3, R-NAME-5, R-NAME-7, R-NAME-8,
R-SAN-7).

Synthetic coinages only (privacy item 8). Nothing here reads a file or calls a model.
"""

import logging
from collections.abc import Callable
from datetime import datetime

import pytest

from classifier.config import NamingConfig
from classifier.naming.collisions import unique
from classifier.naming.generic import informative, prune
from classifier.naming.templates import (
    BUILTINS,
    MAX_TEMPLATE_LEN,
    Field,
    Filter,
    Ref,
    Rendered,
    TemplateError,
    Tokens,
    _original_head,
    is_thin,
    normalize,
    parse,
    render,
    render_name,
)

# --- parse --------------------------------------------------------------------------------


def test_parse_splits_literals_and_fields() -> None:
    parsed = parse("x_{subject|title|max=5}_{seq:3}")
    assert parsed.parts == (
        "x_",
        Field(Ref("subject"), (Filter("title"), Filter("max", 5))),
        "_",
        Field(Ref("seq", 3)),
    )


def test_or_takes_a_token_fallback() -> None:
    # NAME-001.D2: `|or=` takes a token as its fallback.
    parsed = parse("{reference|or={subject}}")
    assert parsed.parts == (Field(Ref("reference"), (Filter("or", Ref("subject")),)),)


def test_or_takes_a_literal_fallback() -> None:
    parsed = parse("{topic|or=general}")
    assert parsed.parts == (Field(Ref("topic"), (Filter("or", "general"),)),)


def test_every_builtin_parses() -> None:
    assert set(BUILTINS) == {
        "descriptive",
        "reference",
        "dated",
        "category-seq",
        "keep-original",
        "hash",
    }
    for template in BUILTINS.values():
        parse(template)


def test_builtins_match_the_decisions() -> None:
    # NAME-001.D1 and NAME-001.D2, as amended by DOC-026.D2 (NAME-006.D4), exactly.
    assert BUILTINS["descriptive"] == "{reference}_{subject}_{detail|max=40}"
    assert BUILTINS["reference"] == "{reference|or={subject}}"
    assert BUILTINS["dated"] == "{date}_{subject}"
    assert BUILTINS["category-seq"] == "{category}_{seq:4}"
    assert BUILTINS["keep-original"] == "{original_sanitized}"
    assert BUILTINS["hash"] == "{short_hash}"


def test_only_category_seq_numbers_every_file() -> None:
    # R-NAME-1 (DOC-026.D2): the other built-ins get a number only on a collision (R-NAME-6).
    numbered = {name for name, text in BUILTINS.items() if parse(text).has_seq}
    assert numbered == {"category-seq"}


def test_builtins_that_use_reference_declare_a_fallback_or_render_without_it() -> None:
    # R-NAME-7: a built-in using {reference} declares an `|or=` fallback, or lets it render
    # nothing (`descriptive`, DOC-027.D4): then another field still names the file.
    for template in BUILTINS.values():
        fields = [part for part in parse(template).parts if isinstance(part, Field)]
        for part in fields:
            if part.ref.name == "reference" and not any(f.kind == "or" for f in part.filters):
                assert any(other.ref.name != "reference" for other in fields)


@pytest.mark.parametrize(
    ("template", "has_seq"),
    [
        ("{subject}_{seq}", True),
        ("{subject}_{seq:4}", True),
        ("{reference|or={seq}}", True),
        ("{subject}", False),
        ("{short_hash}", False),
    ],
)
def test_has_seq(template: str, has_seq: bool) -> None:
    assert parse(template).has_seq is has_seq


QORVEX = "Qorvex"  # a coined string planted in bad templates

BAD_TEMPLATES = [
    pytest.param("", id="empty"),
    pytest.param("x" * (MAX_TEMPLATE_LEN - 9) + "{subject}x", id="too-long"),
    pytest.param("{subject}\n" + QORVEX, id="two-lines"),
    pytest.param("{subject}\r" + QORVEX, id="carriage-return"),
    pytest.param(QORVEX, id="no-token"),
    pytest.param("{" + QORVEX.lower() + "}", id="unknown-token"),
    pytest.param("{subject|" + QORVEX.lower() + "}", id="unknown-filter"),
    pytest.param("{subject:3}_" + QORVEX, id="width-on-non-seq"),
    pytest.param("{seq:0}_" + QORVEX, id="zero-width"),
    pytest.param("{seq:x}_" + QORVEX, id="bad-width"),
    pytest.param("{subject|max=0}_" + QORVEX, id="max-zero"),
    pytest.param("{subject|max}_" + QORVEX, id="max-no-value"),
    pytest.param("{subject|or=}_" + QORVEX, id="or-empty"),
    pytest.param("{subject|or={" + QORVEX.lower() + "}}", id="or-unknown-token"),
    pytest.param("{subject|or={detail}_" + QORVEX, id="or-unclosed"),
    pytest.param("{subject_" + QORVEX, id="unclosed"),
    pytest.param(QORVEX + "}{subject}", id="stray-close"),
    pytest.param("{{subject}}_" + QORVEX, id="double-brace"),
    pytest.param("{Subject}_" + QORVEX, id="uppercase-token"),
]


@pytest.mark.parametrize("template", BAD_TEMPLATES)
def test_bad_templates_raise_fixed_text_unchained(template: str) -> None:
    with pytest.raises(TemplateError) as caught:
        parse(template)
    error = caught.value
    assert error.__cause__ is None
    assert error.__context__ is None
    # The template text is never echoed (privacy item 19).
    assert QORVEX not in str(error) and QORVEX.lower() not in str(error)
    assert "{" not in str(error) and "}" not in str(error)
    if template:
        assert template not in str(error)
    assert QORVEX not in repr(error)


def test_template_at_the_length_limit_parses() -> None:
    template = "x" * (MAX_TEMPLATE_LEN - len("{subject}")) + "{subject}"
    assert len(template) == MAX_TEMPLATE_LEN
    parse(template)


# --- Tokens -------------------------------------------------------------------------------

PLANTS = {
    "subject": "Zhyndelsubj",
    "detail": "Qorvexdetail",
    "caption": "Vrolmacaption",
    "reference": "Thexilref",
    "format": "Plorbformat",
    "topic": "Wuxtopic",
    "original_sanitized": "Kranzoriginal",
    "ext": "Zubext",
}
TAG_PLANT = "Glimtag"
DATE_PLANT = datetime(1903, 7, 11, 13, 57, 29)


def test_tokens_repr_hides_text_and_dates() -> None:
    tokens = Tokens(
        short_hash="0badc0de",
        branch="nsfw",
        animated=True,
        seq=7,
        tags=(TAG_PLANT,),
        taken_at=DATE_PLANT,
        mtime=DATE_PLANT,
        **PLANTS,
    )
    # Prove each plant is held before asserting its absence.
    for name, value in PLANTS.items():
        assert getattr(tokens, name) == value
    assert tokens.tags == (TAG_PLANT,)
    assert tokens.taken_at == DATE_PLANT and tokens.mtime == DATE_PLANT

    for text in (repr(tokens), str(tokens)):
        for value in (*PLANTS.values(), TAG_PLANT):
            assert value not in text
        assert "1903" not in text and "13, 57" not in text
        assert "0badc0de" in text  # the hash is what logs carry


# --- render -------------------------------------------------------------------------------

WHEN_EXIF = datetime(2031, 4, 5, 6, 7, 8)
WHEN_MTIME = datetime(2032, 9, 10, 11, 12, 13)


def naming(**overrides: object) -> NamingConfig:
    values: dict[str, object] = {
        "default_template": "descriptive",
        "nsfw_template": None,
        "nsfw_prefix": "nsfw_",
        "max_len": 120,
    }
    values.update(overrides)
    return NamingConfig(**values)


def keep(text: str) -> str:
    return text


def tokens(**overrides: object) -> Tokens:
    values: dict[str, object] = {
        "short_hash": "0badc0de",
        "subject": "Zhyndel Vorp",
        "detail": "a plimmer beside the krandle",
        "caption": "Zhyndel stands near a quarbish.",
        "tags": ("plimmer", "krandle"),
        "format": "Glorpic",
        "topic": "Vexmoor",
        "original_sanitized": "qorvex holiday 0042",
        "ext": ".png",
        "mtime": WHEN_MTIME,
    }
    values.update(overrides)
    return Tokens(**values)  # type: ignore[arg-type]


def go(template: str, row: Tokens | None = None, **config: object) -> str:
    return render(template, row or tokens(), config=naming(**config), sanitize=keep)


def test_descriptive() -> None:
    assert go(BUILTINS["descriptive"]) == "zhyndel_vorp_a_plimmer_beside_the_krandle"


def test_descriptive_leads_with_the_reference() -> None:
    # DOC-027.D4 (NAME-008.2): {reference} first; empty, it renders nothing and the separators
    # collapse (test_descriptive above).
    row = tokens(reference="Qorvex Plimmerland")
    assert go(BUILTINS["descriptive"], row) == (
        "qorvex_plimmerland_zhyndel_vorp_a_plimmer_beside_the_krandle"
    )
    assert go(BUILTINS["descriptive"], tokens(reference="  ")) == (
        "zhyndel_vorp_a_plimmer_beside_the_krandle"
    )


def test_descriptive_caps_one_long_word_at_60() -> None:
    # NAME-011.1: a single word past 1.5 × 40 is cut at 60 (NAME-004.D1's cut, moved to 1.5N).
    row = tokens(detail="x" * 61, seq=12)
    assert go(BUILTINS["descriptive"], row) == "zhyndel_vorp_" + "x" * 60  # no {seq}


# --- NAME-011.1: |max=N ends at a phrase end; the crossing phrase is kept within 1.5N -------


@pytest.mark.parametrize(
    ("detail", "kept"),
    [
        pytest.param("plimmer, krandle", "plimmer_krandle", id="fits-unchanged"),
        pytest.param(
            "plim; krandle quorb, vexwood glimmering thexpool", "plim_krandle_quorb", id="two-fit"
        ),
        pytest.param(
            "plimmer, krandle quorb vexwood", "plimmer_krandle_quorb_vexwood", id="crossing-kept"
        ),
        pytest.param("plimmer, krandle quorbs vexwood", "plimmer", id="crossing-one-past-1.5n"),
        pytest.param(
            "plimmer krandle, vexwood glimmering thexpool", "plimmer_krandle", id="crossing-dropped"
        ),
        pytest.param("plim, krandle quorbish, vex", "plim_krandle_quorbish", id="crossing-ends-it"),
        pytest.param(
            "plimmer krandle quorb vexwood glimmer, thex",
            "plimmer_krandle_quorb_vexwood",
            id="first-phrase-cut-at-1.5n",
        ),
        pytest.param(
            "plimmer krandle quorb vexwood", "plimmer_krandle_quorb_vexwood", id="no-punct-in-1.5n"
        ),
        pytest.param(
            "plimmer krandle quorb vexwood glimmer",
            "plimmer_krandle_quorb_vexwood",
            id="no-punct-past-1.5n",
        ),
        # NAME-011.2: a leading comma doesn't count, so `vexwood` fits within 1.5N (29 of 30).
        pytest.param(
            ", plimmer krandle quorb vexwood thex",
            "plimmer_krandle_quorb_vexwood",
            id="leading-comma",
        ),
        pytest.param(
            " ;, plimmer, krandle quorb vexwood", "plimmer_krandle_quorb_vexwood", id="leading-run"
        ),
        pytest.param(", plimmer krandle", "plimmer_krandle", id="leading-comma-then-fits"),
    ],
)
def test_max_ends_at_a_phrase(detail: str, kept: str) -> None:
    # N = 20, so 1.5N = 30.
    assert go("{detail|max=20}", tokens(detail=detail)) == kept


def test_descriptive_keeps_whole_phrases() -> None:
    detail = "a plimmer beside the krandle, under the quorbish vexwood of glorp"
    out = go(BUILTINS["descriptive"], tokens(detail=detail))
    assert out == "zhyndel_vorp_a_plimmer_beside_the_krandle"


# --- NAME-004.D1: the word cut, now at 1.5N, when not even the first phrase fits -----------


@pytest.mark.parametrize(
    ("detail", "limit", "kept"),
    [
        pytest.param("plimmer krandle quorb", 8, "plimmer", id="cut-at-last-boundary"),
        pytest.param("plimmer krandle quorb", 10, "plimmer_krandle", id="boundary-right-at-1.5n"),
        pytest.param("plimmer krandle", 15, "plimmer_krandle", id="exact-fit-unchanged"),
        pytest.param("plimmer", 40, "plimmer", id="short-unchanged"),
        pytest.param("plimmer -- krandle quorb", 8, "plimmer", id="trailing-separators-dropped"),
        pytest.param("plimmerkrandlequorb", 6, "plimmerkr", id="first-word-longer-than-1.5n"),
        # NAME-011.2: the leading spaces don't count, so the cut is at 1.5N of the word itself.
        pytest.param("  plimmerkrandle", 4, "plimme", id="only-leading-boundary"),
        pytest.param("zhýndél vorp", 6, "zhyndel", id="accented-letters-are-not-boundaries"),
        pytest.param("plimmér vorp", 6, "plimmer", id="combining-mark-not-boundary"),
        pytest.param("qor漢vex plim", 6, "qorvex", id="folded-away-letter-not-boundary"),
        pytest.param("plimmer krandle", 7, "plimmer", id="nbsp-is-a-boundary"),
        pytest.param("plimmer_krandle_quorb", 12, "plimmer_krandle", id="underscore-boundary"),
    ],
)
def test_max_cuts_at_a_word_boundary(detail: str, limit: int, kept: str) -> None:
    assert go(f"{{detail|max={limit}}}", tokens(detail=detail)) == kept


def test_descriptive_ends_on_a_whole_word() -> None:
    # The failed readability check (NAME-004): never a word cut in half. 80 characters, no
    # phrase end, so the cut is at 1.5 × 40 (NAME-011.1).
    detail = "a plimmer beside the krandle under the quorbish vexwood of the glorpish thexmoor"
    out = go(BUILTINS["descriptive"], tokens(detail=detail))
    head = "zhyndel_vorp_a_plimmer_beside_the_krandle_under_the_quorbish_vexwood"
    assert out == head  # the cut's "of" is trimmed
    off = go(BUILTINS["descriptive"], tokens(detail=detail), joining_words=[])
    assert off == head + "_of"  # NAME-010.D2


def test_max_then_or_and_title_then_max() -> None:
    row = tokens(reference="   ", subject="zhyndel vorp quell")
    assert go("{reference|max=2|or=plonk}", row) == "plonk"  # the cut value is blank
    assert go("{subject|title|max=9}", row) == "zhyndel_vorp"  # cut at 1.5 × 9 = 13


def test_reference_falls_back_to_subject_while_empty() -> None:
    # NAME-001.D2 / R-NAME-7: {reference} is empty until M6, so `|or={subject}` renders.
    assert go(BUILTINS["reference"], tokens(seq=3)) == "zhyndel_vorp"


def test_reference_used_when_set() -> None:
    assert go(BUILTINS["reference"], tokens(reference="Thexil Saga")) == "thexil_saga"


def test_or_falls_back_on_whitespace_only() -> None:
    assert go("{reference|or={subject}}", tokens(reference="  ")) == "zhyndel_vorp"


def test_or_literal_fallback() -> None:
    assert go("{topic|or=general}_{seq}", tokens(topic=None)) == "general_1"


def test_or_token_fallback_keeps_its_width() -> None:
    assert go("{reference|or={seq:3}}", tokens(seq=4)) == "004"


def test_dated_prefers_the_kept_exif_date() -> None:
    # R-NAME-3
    row = tokens(taken_at=WHEN_EXIF)
    assert go(BUILTINS["dated"], row) == "2031_04_05_zhyndel_vorp"


def test_dated_falls_back_to_mtime() -> None:
    assert go(BUILTINS["dated"]) == "2032_09_10_zhyndel_vorp"


def test_time_and_year() -> None:
    row = tokens(taken_at=WHEN_EXIF)
    assert go("{year}_{time}", row) == "2031_060708"


def test_no_date_renders_empty() -> None:
    assert go("{date}_{subject}", tokens(mtime=None)) == "zhyndel_vorp"


def test_category_seq_with_topic() -> None:
    assert go(BUILTINS["category-seq"], tokens(seq=5)) == "vexmoor_glorpic_0005"


def test_category_without_topic_is_the_format() -> None:
    assert go("{category}", tokens(topic=None)) == "glorpic"


def test_keep_original_and_hash() -> None:
    assert go(BUILTINS["keep-original"]) == "qorvex_holiday_0042"
    assert go(BUILTINS["hash"]) == "0badc0de"


def test_animated_renders_word_or_nothing() -> None:
    assert go("{subject}_{animated}", tokens(animated=True)) == "zhyndel_vorp_animated"
    assert go("{subject}_{animated}", tokens(animated=False)) == "zhyndel_vorp"


def test_remaining_tokens() -> None:
    row = tokens(branch="safe")
    assert go("{caption}", row) == "zhyndel_stands_near_a_quarbish"
    assert go("{tags}", row) == "plimmer_krandle"
    assert go("{format}_{topic}_{branch}_{ext}", row) == "glorpic_vexmoor_safe_png"
    assert go("{short_hash}_{seq}", tokens(seq=27)) == "0badc0de_27"


def test_filters_apply_left_to_right() -> None:
    row = tokens(reference="")
    assert go("{reference|max=3|or=plonk}", row) == "plonk"
    assert go("{subject|max=2|title}", row) == "zhy"  # cut at 1.5 × 2 = 3
    assert go("{subject|title}", row) == "zhyndel_vorp"  # normalization lowercases it


@pytest.mark.parametrize(
    ("subject", "stem"),
    [
        ("Zhýndél", "zhyndel"),  # ASCII-fold
        ("Qor!!vex  --  Plim", "qor_vex_plim"),  # symbols and repeats collapse
        ("__Qorvex__", "qorvex"),  # no edge underscores
        ("Qor\udcffvex", "qorvex"),  # a lone surrogate is dropped, not quoted
        ("ＱＯＲＶＥＸ", "qorvex"),  # NFKD compatibility forms
    ],
)
def test_normalization(subject: str, stem: str) -> None:
    assert normalize(subject) == stem
    assert go("{subject}", tokens(subject=subject)) == stem


def test_sanitize_sees_the_normalized_stem_and_is_renormalized() -> None:
    # R-SAN-7: the rendered name is re-run through the rules; a replacement such as
    # "[REDACTED]" is normalized again.
    seen: list[str] = []

    def rules(text: str) -> str:
        seen.append(text)
        return text.replace("qorvex", "[REDACTED]")

    row = tokens(original_sanitized="Qorvex Plim")
    out = render(BUILTINS["keep-original"], row, config=naming(), sanitize=rules)
    assert seen == ["qorvex_plim"]
    assert out == "redacted_plim"


# --- DOC-024 / NAME-005.D2: a generated {seq} is kept out of the full rules -----------------


class Recorder:
    """A sanitize callable that records what it saw and can rewrite it (scripted, no model)."""

    def __init__(self, rewrite: dict[str, str] | None = None) -> None:
        self.seen: list[str] = []
        self.rewrite = rewrite or {}

    def __call__(self, text: str) -> str:
        self.seen.append(text)
        for old, new in self.rewrite.items():
            text = text.replace(old, new)
        return text


# NAME-005's shape, a trailing {seq}: the old `descriptive`, now a user template's (DOC-026.D2).
SEQ_DESCRIPTIVE = "{subject}_{detail|max=40}_{seq:3}"


def split(template: str, row: Tokens, full: Recorder, deterministic: Recorder) -> str:
    return render(template, row, config=naming(), sanitize=full, sanitize_generated=deterministic)


def test_the_full_rules_never_see_a_rendered_seq() -> None:
    full, deterministic = Recorder(), Recorder()
    out = split(SEQ_DESCRIPTIVE, tokens(seq=7), full, deterministic)
    assert out == "zhyndel_vorp_a_plimmer_beside_the_krandle_007"
    assert full.seen == ["zhyndel_vorp_a_plimmer_beside_the_krandle"]  # one call, no number
    assert deterministic.seen == ["zhyndel_vorp_a_plimmer_beside_the_krandle_007"]  # whole stem


def test_a_full_rule_that_would_eat_the_digits_cannot_drop_the_seq() -> None:
    # NAME-005's mechanism: the entity model calls "<label>_001" one more entity.
    full = Recorder({"krandle_001": "[PERSON]", "001": "[PERSON]"})
    out = split(SEQ_DESCRIPTIVE, tokens(), full, Recorder())
    assert out.endswith("_001")


@pytest.mark.parametrize(
    ("template", "stem"),
    [
        ("{subject}_{seq:2}-{detail}", "zhyndel_vorp_03_a_plimmer_beside_the_krandle"),
        ("{seq:2}_{subject}", "03_zhyndel_vorp"),
        ("{subject}_{seq:2}_plonk", "zhyndel_vorp_03_plonk"),  # literal text after it too
    ],
)
def test_a_seq_before_file_derived_text_takes_the_full_path(template: str, stem: str) -> None:
    # PR #329's privacy review: the model must see all the file-derived text whole, so a
    # number that isn't trailing goes through every rule with the rest (fails closed).
    full, deterministic = Recorder(), Recorder()
    assert split(template, tokens(seq=3), full, deterministic) == stem
    assert full.seen == [stem]
    assert deterministic.seen == []


def test_a_name_split_by_a_middle_seq_reaches_the_model_whole() -> None:
    # The scripted model only knows the whole stem, as a name it would redact.
    full = Recorder({"qorvex001zhyndel": "[PERSON]"})
    row = tokens(subject="Qorvex", detail="Zhyndel")
    assert split("{subject}{seq:3}{detail}", row, full, Recorder()) == "person"
    assert full.seen == ["qorvex001zhyndel"]


def test_an_empty_file_derived_run_skips_the_full_rules() -> None:
    full = Recorder()
    assert split("{reference}_{seq:3}", tokens(reference=""), full, Recorder()) == "001"
    assert full.seen == []  # no entity call for text that normalizes to nothing


def test_a_seq_with_no_separator_stays_joined() -> None:
    assert split("{subject}{seq:3}", tokens(), Recorder(), Recorder()) == "zhyndel_vorp001"


def test_an_or_fallback_to_seq_is_generated_and_an_unused_one_is_not() -> None:
    full = Recorder()
    assert split("{topic|or={seq:3}}", tokens(topic=None), full, Recorder()) == "001"
    assert full.seen == []  # nothing file-derived to check
    full = Recorder()
    out = split("{topic|or={seq:3}}", tokens(topic="Thexil 42"), full, Recorder())
    assert out == "thexil_42"
    assert full.seen == ["thexil_42"]  # the token's own digits are file-derived


def test_an_or_literal_fallback_still_gets_the_full_rules() -> None:
    full = Recorder()
    split("{topic|or=general}_{seq}", tokens(topic=None), full, Recorder())
    assert full.seen == ["general"]


def test_a_deterministic_rule_spanning_text_and_seq_still_applies() -> None:
    # R-SAN-7: the re-check over the whole stem still hides a literal value across the join.
    deterministic = Recorder({"krandle_002": "[HUSHED]"})
    out = split(SEQ_DESCRIPTIVE, tokens(seq=2), Recorder(), deterministic)
    assert out == "zhyndel_vorp_a_plimmer_beside_the_hushed"


def test_text_that_sanitizes_to_nothing_keeps_its_number() -> None:
    def wipe(text: str) -> str:
        return ""

    plain = SEQ_DESCRIPTIVE
    out = render(plain, tokens(seq=4), config=naming(), sanitize=wipe, sanitize_generated=keep)
    assert out == "004"
    both = render(plain, tokens(), config=naming(), sanitize=wipe, sanitize_generated=wipe)
    assert both == "0badc0de"  # only a wholly empty stem falls back (NAME-001.D4)


def test_without_a_seq_or_without_the_split_the_full_rules_see_the_whole_stem() -> None:
    full, deterministic = Recorder(), Recorder()
    assert split("{subject}", tokens(), full, deterministic) == "zhyndel_vorp"
    assert (full.seen, deterministic.seen) == (["zhyndel_vorp"], [])  # unchanged path
    full = Recorder()
    render(SEQ_DESCRIPTIVE, tokens(), config=naming(), sanitize=full)
    assert full.seen == ["zhyndel_vorp_a_plimmer_beside_the_krandle_001"]  # as before DOC-024


def test_the_split_keeps_the_prefix_and_the_cap() -> None:
    row = tokens(branch="nsfw", seq=9)
    assert split(SEQ_DESCRIPTIVE, row, Recorder(), Recorder()).startswith("nsfw_")
    long_row = tokens(subject="q" * 200)
    out = split(SEQ_DESCRIPTIVE, long_row, Recorder(), Recorder())
    assert len(out) == 120


def test_empty_stem_falls_back_to_short_hash() -> None:
    # NAME-001.D4
    def wipe(text: str) -> str:
        return ""

    row = tokens(original_sanitized="Qorvex")
    assert render("{original_sanitized}", row, config=naming(), sanitize=wipe) == "0badc0de"
    adult = tokens(original_sanitized="Qorvex", branch="nsfw")
    out = render("{original_sanitized}", adult, config=naming(), sanitize=wipe)
    assert out == "nsfw_0badc0de"


def test_empty_render_falls_back_to_short_hash() -> None:
    assert go("{reference}", tokens(reference="")) == "0badc0de"


def test_prefix_only_on_adult_rows() -> None:
    # R-NAME-8
    assert go("{subject}", tokens(branch="nsfw")) == "nsfw_zhyndel_vorp"
    assert go("{subject}", tokens(branch="safe")) == "zhyndel_vorp"


def test_empty_prefix_disables_it() -> None:
    assert go("{subject}", tokens(branch="nsfw"), nsfw_prefix="") == "zhyndel_vorp"


def test_prefix_counts_toward_the_cap() -> None:
    row = tokens(branch="nsfw", subject="q" * 200)
    out = go("{subject}", row, max_len=120)
    assert len(out) == 120
    assert out == "nsfw_" + "q" * 115


def test_default_cap_is_120() -> None:
    assert len(go("{subject}", tokens(subject="q" * 300))) == 120


def test_cap_that_cuts_seq_keeps_the_head() -> None:
    # NAME-001.D5: the cap keeps the head, so a long name can lose its trailing {seq};
    # NAME-001.2's unique() still guarantees no overwrite. No trailing "_" survives the cut.
    row = tokens(subject="plimmerkrandle", detail="quarbish", seq=7)
    out = go(SEQ_DESCRIPTIVE, row, max_len=24)
    assert out == "plimmerkrandle_quarbish"  # "_007" cut, and the dangling "_" stripped
    assert "007" not in out


def test_render_accepts_a_parsed_template() -> None:
    assert go("{subject}") == render(parse("{subject}"), tokens(), config=naming(), sanitize=keep)


def test_render_rejects_a_bad_template_unchained() -> None:
    with pytest.raises(TemplateError) as caught:
        go("{qorvex}")
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "qorvex" not in str(caught.value)


def test_render_prints_and_logs_nothing(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    out = go(BUILTINS["descriptive"], tokens(branch="nsfw"))
    assert out.startswith("nsfw_zhyndel")  # the name was made...
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""  # ...and nothing printed it
    assert caplog.records == []


# --- R-NAME-9: placeholders dropped, generic words once (NAME-007.1.3, NAME-008.1.1) ------

PLACEHOLDERS = frozenset({"person", "org", "location"})


def once(
    subject: str,
    detail: str = "",
    *,
    template: str = "{subject}_{detail}",
    placeholders: frozenset[str] = PLACEHOLDERS,
    config: NamingConfig | None = None,
    full: Callable[[str], str] = keep,
    deterministic: Callable[[str], str] | None = keep,
    **row: object,
) -> str:
    return render(
        template,
        tokens(subject=subject, detail=detail, **row),
        config=config or naming(),
        sanitize=full,
        sanitize_generated=deterministic,
        placeholder_words=placeholders,
    )


def test_the_design_example() -> None:
    # R-NAME-9 as amended (DOC-027.D2): `person_zorp_location_quib_person` -> `zorp_quib`.
    assert once("person zorp location", "quib person") == "zorp_quib"


@pytest.mark.parametrize(
    ("subject", "detail", "stem"),
    [
        ("location zorp", "location quib", "zorp_quib"),  # NAME-007's example: none kept now
        ("zorp person", "quib person", "zorp_quib"),
        ("org zorp org", "org org quib", "zorp_quib"),
        ("persona person", "person personal", "persona_personal"),  # whole words only
        ("Person!", "[PERSON] zorp", "zorp"),  # as normalize() folds them
    ],
)
def test_placeholders_are_dropped_and_separators_collapse(
    subject: str, detail: str, stem: str
) -> None:
    assert once(subject, detail) == stem


def test_the_config_list_is_kept_once() -> None:
    config = naming(generic_words=["Glorbix"])
    assert once("glorbix zorp", "GLORBIX quib", config=config) == "glorbix_zorp_quib"
    assert once("glorbix zorp", "glorbix quib", placeholders=frozenset()) == (
        "glorbix_zorp_glorbix_quib"  # not listed: untouched
    )


def test_an_all_generic_name_keeps_each_generic_word_once() -> None:
    # NAME-007.D4, for naming.generic_words: not the short_hash fallback.
    config = naming(generic_words=["glorbix", "vex"])
    assert once("glorbix glorbix", "vex glorbix vex", config=config) == "glorbix_vex"


def test_an_all_placeholder_name_falls_back_to_short_hash() -> None:
    # Every word dropped leaves an empty stem: NAME-001.D4's fallback.
    assert once("person person", "org person org") == "0badc0de"


def test_the_prefix_is_never_dropped_or_counted() -> None:
    # NAME-007.D2: the prefix is added after the prune.
    config = naming(generic_words=["nsfw"])
    assert once("zorp nsfw", "quib nsfw", config=config, branch="nsfw") == "nsfw_zorp_nsfw_quib"
    dropped = frozenset({"nsfw"})
    assert once("zorp nsfw", "quib", placeholders=dropped, branch="nsfw") == "nsfw_zorp_quib"


def test_a_generated_number_is_never_dropped() -> None:
    # NAME-007.D2, D5: a trailing {seq} and an all-digit word stay, even if listed.
    template = "{subject}_{seq:3}"
    assert once("person zorp person", template=template, seq=1) == "zorp_001"
    digits = frozenset({"person", "001", "0042"})
    out = once("0042 person 0042 person", template=template, placeholders=digits, seq=1)
    assert out == "0042_0042_001"


def test_a_middle_seq_on_the_full_path_is_kept_too() -> None:
    out = once("person zorp", "person", template="{seq:3}_{subject}_{detail}_{seq:3}", seq=7)
    assert out == "007_zorp_007"


def test_a_drop_that_joins_a_literal_value_is_checked_again() -> None:
    # NAME-007.D6 (regression, kept by NAME-008.1): a literal `zorp quib` was split by a
    # placeholder; dropping it joins the value, so the deterministic rules run once more, then
    # the prune again, which drops the placeholder that rule wrote.
    deterministic = Recorder({"zorp_quib": "[PERSON]"})
    full = Recorder()
    out = once("person zorp", "person quib", full=full, deterministic=deterministic)
    assert out == "0badc0de"  # nothing left: NAME-001.D4
    # No {seq}: the first pass is the full rules alone; the re-check is deterministic only.
    assert full.seen == ["person_zorp_person_quib"]  # the model is never asked again
    assert deterministic.seen == ["zorp_quib"]


def test_without_a_drop_there_is_no_second_check() -> None:
    deterministic = Recorder()
    assert once("glorp zorp", "quib", deterministic=deterministic) == "glorp_zorp_quib"
    assert deterministic.seen == []


def test_without_deterministic_rules_the_one_sanitizer_rechecks() -> None:
    full = Recorder({"zorp_quib": "[ORG]"})
    out = once("org zorp", "org quib", full=full, deterministic=None)
    assert out == "0badc0de"
    assert full.seen == ["org_zorp_org_quib", "zorp_quib"]


def test_no_placeholder_or_generic_words_leaves_the_name_as_before() -> None:
    out = once("person zorp", "person quib", placeholders=frozenset())
    assert out == "person_zorp_person_quib"


def test_a_collision_suffix_comes_after_the_prune() -> None:
    # unique() runs on render()'s result, so its suffix never reaches the prune.
    stem = once("person zorp", "person glim")
    assert stem == "zorp_glim"
    name = unique(stem, ".png", {"zorp_glim.png"}, has_seq=False, max_len=120)
    head, _, number = name.removesuffix(".png").rpartition("_")
    assert head == "zorp_glim"
    assert number.isdigit()


def test_prune_alone() -> None:
    assert prune("", drop=PLACEHOLDERS) == ""
    assert prune("zorp", drop=frozenset()) == "zorp"
    assert prune("person_person_007_007", drop=frozenset({"person", "007"})) == "007_007"
    glorb = frozenset({"glorb", "007"})
    assert prune("glorb_glorb_007_007", drop=frozenset(), once=glorb) == "glorb_007_007"
    # A word in both lists is dropped: a placeholder never stays.
    assert prune("glorb_zorp_glorb", drop=glorb, once=glorb) == "zorp"


# --- NAME-008.1.2: the informative-word count (R-NAME-14, DOC-027.D3) -----------------------


@pytest.mark.parametrize(
    ("stem", "count"),
    [
        ("zorp_quib_glim", 3),
        ("", 0),
        ("zorp_2022_0001_p1", 1),  # digits, and mostly digits with one letter: never
        ("zo_q_x", 1),  # at least 2 letters
        ("a1b_ab12", 2),  # 2 letters, digits around them
        ("person_zorp_img_glorbix", 1),  # a placeholder, a camera word, a generic word
        ("zorp_zorp", 2),  # a repeat still counts: R-NAME-9 decides repeats
    ],
)
def test_informative_words(stem: str, count: int) -> None:
    excluded = frozenset({"person", "img", "glorbix"})
    assert informative(stem, excluded) == count


# --- NAME-008.1.3: the visual tokens and the R-NAME-14 fill (DOC-027.D3, D7; NAME-008.D5) --


def filled(
    subject: str,
    detail: str = "",
    *,
    template: str = "{subject}_{detail}",
    placeholders: frozenset[str] = PLACEHOLDERS,
    config: NamingConfig | None = None,
    full: Callable[[str], str] = keep,
    deterministic: Callable[[str], str] | None = keep,
    fill: bool = True,
    **row: object,
) -> Rendered:
    row.setdefault("original_sanitized", "")
    return render_name(
        template,
        tokens(subject=subject, detail=detail, **row),
        config=config or naming(),
        sanitize=full,
        sanitize_generated=deterministic,
        placeholder_words=placeholders,
        fill=fill,
    )


def test_the_visual_tokens_render() -> None:
    row = tokens(colors="Teal Gold", clothing="white kimono", setting="night sky")
    assert go("{colors}_{clothing}_{setting}", row) == "teal_gold_white_kimono_night_sky"


def test_the_visual_tokens_stay_out_of_repr() -> None:
    shown = repr(tokens(colors="zorpteal", clothing="quibkimono", setting="glimsky"))
    assert "zorpteal" not in shown and "quibkimono" not in shown and "glimsky" not in shown


def test_a_name_with_enough_words_is_not_filled() -> None:
    full = Recorder()
    out = filled("zorp quib", "glim", colors="teal", full=full)
    assert out == Rendered("zorp_quib_glim", thin=False)
    assert full.seen == ["zorp_quib_glim"]  # one re-check: nothing appended


def test_the_visual_fields_fill_in_order_and_stop_once_enough() -> None:
    # NAME-010.D1 (DOC-031.D1): clothing, then setting, then colors.
    row = dict(colors="teal gold", clothing="white kimono", setting="night sky")
    assert filled("zorp", **row) == Rendered("zorp_white_kimono", thin=False)
    assert filled("zorp", **(row | dict(clothing=""))) == Rendered("zorp_night_sky")
    assert filled("zorp", **(row | dict(clothing="hat"))).stem == "zorp_hat_night_sky"
    assert filled("zorp", **(row | dict(clothing="hat", setting=""))).stem == "zorp_hat_teal_gold"


def test_clothing_comes_first_and_colors_only_if_still_short() -> None:
    # NAME-010.1 regression: the old order (colors first) gave "zorp_teal_hat" here.
    full = Recorder()
    out = filled("zorp", colors="teal", clothing="hat", setting="sky", full=full)
    assert out == Rendered("zorp_hat_sky", thin=False)
    assert "teal" not in full.seen  # colors are never reached
    full = Recorder()
    config = naming(min_informative_words=5)
    out = filled("zorp", colors="teal", clothing="hat", setting="sky", config=config, full=full)
    assert out == Rendered("zorp_hat_sky_teal", thin=True)  # still short: colors go last
    assert full.seen == ["zorp", "hat", "sky", "teal"]  # one fill word per call, in order


def test_a_field_is_appended_whole() -> None:
    # NAME-008.D5: one more word would do, but the field goes in whole and then it counts.
    assert filled("zorp quib", colors="teal gold").stem == "zorp_quib_teal_gold"


def test_words_the_name_already_holds_are_skipped() -> None:
    out = filled("zorp teal", colors="Teal", clothing="white teal kimono")
    assert out.stem == "zorp_teal_white_kimono"


def test_the_original_name_comes_after_the_visual_fields() -> None:
    out = filled("zorp", colors="teal", original_sanitized="glimmer dawn vexmoor 0042.png")
    assert out == Rendered("zorp_teal_glimmer_dawn", thin=False)  # 15 characters, whole words


def test_the_original_name_skips_held_words_after_the_cut() -> None:
    # NAME-008.D5: the cut first ("zorp_quib"), then the words already held.
    assert filled("zorp", original_sanitized="zorp quib.png") == Rendered("zorp_quib", thin=True)


@pytest.mark.parametrize(
    ("original", "ext", "head"),
    [
        ("vexmoorplimmerkrandle.png", ".png", "vexmoorplimmerk"),  # one long word: cut at 15
        ("Zorp Quib.PNG", ".png", "zorp_quib"),  # the row's own extension comes off
        ("zorp.quib", ".png", "zorp_quib"),  # another one stays: it is part of the name
        ("abc defghijk lmn", "", "abc_defghijk"),  # back to the last whole word
        ("abc defghijk lm x", "png", "abc_defghijk_lm"),  # a cut on a separator keeps it all
        ("", ".png", ""),
    ],
)
def test_the_original_head(original: str, ext: str, head: str) -> None:
    assert _original_head(original, ext, 15) == head


def test_the_fill_gets_the_full_recheck() -> None:
    # DOC-027.D7: the appended words are file-derived text; the full rules (the entity model
    # included) see them, one word per call (NAME-009.D1), and a word they redact is dropped as
    # a placeholder (R-NAME-9). The base block isn't sent again (NAME-009.D1, Q2).
    full = Recorder({"krandle": "[PERSON]"})
    out = filled("zorp", colors="krandle hat", clothing="teal", full=full)
    assert full.seen == ["zorp", "teal", "krandle", "hat"]
    assert out == Rendered("zorp_teal_hat", thin=False)


def test_a_fill_the_rules_redact_leaves_the_name_thin() -> None:
    full = Recorder({"krandle": "[PERSON]"})
    out = filled("zorp", colors="krandle", original_sanitized="0042.png", full=full)
    assert out == Rendered("zorp_0042", thin=True)  # kept as it is (R-NAME-14 step 3)


def test_nothing_to_fill_with_leaves_the_name_thin() -> None:
    assert filled("zorp quib") == Rendered("zorp_quib", thin=True)
    assert filled("person") == Rendered("0badc0de", thin=True)  # NAME-001.D4 after the fill


def test_an_all_placeholder_name_is_filled() -> None:
    out = filled("person", "org", colors="teal gold", clothing="kimono")
    assert out == Rendered("kimono_teal_gold", thin=False)  # clothing first (NAME-010.D1)


def test_the_fill_goes_before_a_trailing_seq() -> None:
    # DOC-024: the number stays last and out of the full rules.
    full, deterministic = Recorder(), Recorder()
    out = filled(
        "zorp",
        template="{subject}_{seq:3}",
        seq=1,
        colors="teal gold",
        full=full,
        deterministic=deterministic,
    )
    assert out.stem == "zorp_teal_gold_001"
    assert full.seen == ["zorp", "teal", "gold"]  # one fill word per call (NAME-009.D1)
    assert deterministic.seen == ["zorp_001", "zorp_teal_gold_001"]
    joined = filled("zorp", template="{subject}{seq:3}", seq=1, colors="teal gold")
    assert joined.stem == "zorp_teal_gold001"  # the template's own join is kept


def test_a_middle_seq_takes_the_fill_at_the_end() -> None:
    out = filled("zorp", template="{seq:3}_{subject}", seq=7, colors="teal gold")
    assert out.stem == "007_zorp_teal_gold"


def test_camera_generic_and_placeholder_words_never_count() -> None:
    config = naming(generic_words=["glorbix"])
    out = filled("img zorp glorbix", "person quib", colors="teal", config=config)
    assert out.stem == "img_zorp_glorbix_quib_teal"


def test_the_prefix_never_counts() -> None:
    out = filled("zorp quib", branch="nsfw", colors="teal")
    assert out == Rendered("nsfw_zorp_quib_teal", thin=False)
    assert filled("nsfw zorp", colors="teal").stem == "nsfw_zorp_teal"  # a caption word does


def test_no_fill_without_the_flag_or_with_a_zero_minimum() -> None:
    row = dict(colors="teal gold", original_sanitized="glimmer dawn.png")
    assert filled("zorp", fill=False, **row) == Rendered("zorp", thin=False)
    off = naming(min_informative_words=0)
    assert filled("zorp", config=off, **row) == Rendered("zorp", thin=False)
    no_original = naming(original_fallback_chars=0)
    assert filled("zorp", config=no_original, original_sanitized="glimmer dawn.png").thin


def test_render_is_render_name_without_the_fill() -> None:
    row = tokens(subject="zorp", detail="", colors="teal gold")
    args = dict(config=naming(), sanitize=keep, placeholder_words=PLACEHOLDERS)
    assert render("{subject}_{detail}", row, **args) == "zorp"
    assert render_name("{subject}_{detail}", row, **args, fill=True).stem == "zorp_teal_gold"


# --- NAME-008.2.2: a cleared file's {reference} skips the entity model (R-SAN-7, R-SAN-10) --
# The caller sets `reference` only on a cleared file (NAME-008.2.3); here it is just a token.
# `full` stands for every rule (entity included), `deterministic` for the literal and regex
# rules only.


def test_the_reference_is_kept_out_of_the_full_rules() -> None:
    full, deterministic = Recorder({"qorvex": "[person]"}), Recorder()
    row = tokens(reference="Qorvex Plimmerland")
    out = split(BUILTINS["descriptive"], row, full, deterministic)
    assert out == "qorvex_plimmerland_zhyndel_vorp_a_plimmer_beside_the_krandle"
    assert full.seen == ["zhyndel_vorp_a_plimmer_beside_the_krandle"]  # one call, no reference
    assert deterministic.seen == [out]  # the whole stem, reference included


def test_the_deterministic_rules_still_check_the_reference() -> None:
    out = split(
        BUILTINS["descriptive"],
        tokens(reference="Qorvex Plimmerland"),
        Recorder(),
        Recorder({"qorvex": "[name]"}),
    )
    assert out == "name_plimmerland_zhyndel_vorp_a_plimmer_beside_the_krandle"


def test_a_reference_alone_never_reaches_the_full_rules() -> None:
    full = Recorder({"qorvex": "[person]"})
    assert split("{reference}", tokens(reference="Qorvex"), full, Recorder()) == "qorvex"
    assert full.seen == []


def test_a_reference_and_a_trailing_seq_are_both_kept_out() -> None:
    full, deterministic = Recorder(), Recorder()
    out = split(
        "{reference}_{subject}_{seq:3}", tokens(reference="Qorvex", seq=4), full, deterministic
    )
    assert out == "qorvex_zhyndel_vorp_004"
    assert full.seen == ["zhyndel_vorp"]
    assert deterministic.seen == [out]


def test_a_reference_after_the_text_is_kept_out() -> None:
    full = Recorder({"qorvex": "[person]"})
    out = split("{subject}_{reference}", tokens(reference="Qorvex"), full, Recorder())
    assert out == "zhyndel_vorp_qorvex"
    assert full.seen == ["zhyndel_vorp"]


@pytest.mark.parametrize(
    "template",
    [
        pytest.param("{subject}_{reference}_{detail}", id="reference-inside-the-text"),
        pytest.param("{reference}_{seq}_{subject}", id="number-before-the-text"),
    ],
)
def test_a_split_text_takes_the_full_path(template: str) -> None:
    # NAME-008.D8: the entity model sees the file-derived text whole or sees everything.
    full = Recorder({"qorvex": "[person]"})
    out = split(template, tokens(reference="Qorvex"), full, Recorder())
    assert "qorvex" not in out and "person" in out
    assert len(full.seen) == 1 and "qorvex" in full.seen[0]


def test_without_deterministic_rules_the_reference_gets_every_rule() -> None:
    full = Recorder({"qorvex": "[person]"})
    out = render(
        BUILTINS["descriptive"], tokens(reference="Qorvex"), config=naming(), sanitize=full
    )
    assert out == "person_zhyndel_vorp_a_plimmer_beside_the_krandle"


def test_the_exception_follows_the_value_not_the_field() -> None:
    # NAME-008.D9: a fallback to {subject} gets every rule; a fallback to {reference} doesn't.
    full = Recorder({"zhyndel": "[person]"})
    assert split("{reference|or={subject}}", tokens(reference=""), full, Recorder()) == (
        "person_vorp"
    )
    full = Recorder({"qorvex": "[person]"})
    row = tokens(subject="", reference="Qorvex")
    assert split("{subject|or={reference}}_{detail}", row, full, Recorder()) == (
        "qorvex_a_plimmer_beside_the_krandle"
    )
    assert full.seen == ["a_plimmer_beside_the_krandle"]


def test_an_empty_reference_changes_nothing() -> None:
    full = Recorder()
    out = split(BUILTINS["descriptive"], tokens(reference=""), full, Recorder())
    assert out == "zhyndel_vorp_a_plimmer_beside_the_krandle"
    assert full.seen == [out]


def test_the_fill_gets_every_rule_beside_a_kept_reference() -> None:
    # DOC-027.D7: the fill is file-derived; only the reference is kept out.
    full = Recorder({"teal": "[person]"})
    got = filled(
        "zhyndel",
        template=BUILTINS["descriptive"],
        reference="Qorvex",
        colors="teal gold",
        full=full,
    )
    assert got.stem == "qorvex_zhyndel_gold"
    assert full.seen == ["zhyndel", "teal", "gold"]  # the fill one word per call (NAME-009.D1)
    assert all("qorvex" not in seen for seen in full.seen)


def test_the_fill_goes_before_a_trailing_seq_after_a_reference() -> None:
    full = Recorder()
    got = filled(
        "",
        template="{reference}_{subject}_{seq:3}",
        reference="Qorvex",
        colors="teal gold",
        full=full,
    )
    assert got.stem == "qorvex_teal_gold_001"
    assert full.seen == ["teal", "gold"]


def test_a_fill_word_the_reference_holds_is_not_added() -> None:
    got = filled(
        "zhyndel", template=BUILTINS["descriptive"], reference="Qorvex", colors="qorvex teal"
    )
    assert got.stem == "qorvex_zhyndel_teal"


# --- NAME-008.2.4: thin counted on the final stem (R-NAME-14, NAME-008.D10) ------------------


@pytest.mark.parametrize(
    ("stem", "nsfw", "thin"),
    [
        pytest.param("zorp_teal_gold", False, False, id="three-words"),
        pytest.param("zorp_teal", False, True, id="two-words"),
        pytest.param("zorp_teal_002", False, True, id="a-suffix-never-counts"),
        pytest.param("nsfw_zorp_teal", True, True, id="the-prefix-never-counts"),
        pytest.param("nsfw_zorp_teal", False, False, id="the-word-counts-on-a-safe-row"),
        pytest.param("nsfw_zorp_teal_gold", True, False, id="three-after-the-prefix"),
        pytest.param("zorp_person_img_photo", False, True, id="excluded-words"),
    ],
)
def test_is_thin(stem: str, nsfw: bool, thin: bool) -> None:
    config = naming(camera_words=["img", "photo"])
    assert is_thin(stem, config=config, placeholder_words=PLACEHOLDERS, nsfw=nsfw) is thin


def test_is_thin_is_off_with_no_minimum() -> None:
    assert is_thin("zorp", config=naming(min_informative_words=0)) is False


def test_is_thin_matches_render_names_count() -> None:
    row = tokens(subject="zorp", detail="", colors="teal", original_sanitized="0042")
    args = dict(config=naming(), sanitize=keep, placeholder_words=PLACEHOLDERS)
    got = render_name("{subject}_{detail}", row, **args, fill=True)
    assert (got.stem, got.thin) == ("zorp_teal_0042", True)  # the digits never count
    assert is_thin(got.stem, config=naming(), placeholder_words=PLACEHOLDERS) is True


# --- NAME-009.1.1: the fill checked one word per call (NAME-009.D1 to D3, DOC-029.D2) --------


class SpanTagger(Recorder):
    """Case (b) of #356's table, scripted: any span of two or more words is tagged whole, and
    no single word ever is. No model."""

    def __call__(self, text: str) -> str:
        self.seen.append(text)
        return "[PERSON]" if "_" in text.strip("_") else text


def test_the_fill_is_never_joined_to_the_block_for_the_full_rules() -> None:
    # The regression: joined to the block, the fill was tagged whole and removed; each word
    # alone, the colours stay (NAME-009.D1).
    tagger = SpanTagger()
    out = filled("zorp", colors="teal gold", full=tagger)
    assert out == Rendered("zorp_teal_gold", thin=False)
    assert tagger.seen == ["zorp", "teal", "gold"]


def test_a_fill_word_tagged_alone_is_dropped_and_the_others_stay() -> None:
    # DOC-029.D2: replaced as usual, dropped by R-NAME-9, and thin counted after that.
    full = Recorder({"gold": "[PERSON]"})
    out = filled("zorp", colors="teal gold", full=full)
    assert out == Rendered("zorp_teal", thin=True)
    assert full.seen == ["zorp", "teal", "gold"]


def test_a_literal_across_the_join_of_the_stem_and_the_fill_still_goes() -> None:
    # NAME-009.D2: the literal and regex rules run over the joined stem, fill included.
    full, deterministic = Recorder(), Recorder({"zorp_teal": "[PERSON]"})
    out = filled("zorp", colors="teal gold", full=full, deterministic=deterministic)
    assert out == Rendered("gold", thin=True)
    assert "zorp_teal_gold" in deterministic.seen
    assert "zorp_teal_gold" not in full.seen  # the full rules saw each word alone


def test_the_fill_after_a_reference_and_before_a_seq_is_checked_per_word() -> None:
    tagger, deterministic = SpanTagger(), Recorder()
    out = filled(
        "zorp",
        template="{reference}_{subject}_{seq:3}",
        reference="Qorvex",
        seq=1,
        colors="teal gold",
        full=tagger,
        deterministic=deterministic,
    )
    assert out.stem == "qorvex_zorp_teal_gold_001"
    assert tagger.seen == ["zorp", "teal", "gold"]  # neither the reference nor the number
    assert deterministic.seen[-1] == "qorvex_zorp_teal_gold_001"


def test_without_the_deterministic_rules_the_fill_is_checked_joined() -> None:
    # NAME-009.D1, Q1: the one sanitizer given must also cover a value across the join, so it
    # sees the fill joined to the rest, as before, and fails closed.
    tagger = SpanTagger()
    out = filled("zorp", colors="teal gold", full=tagger, deterministic=None)
    assert out == Rendered("0badc0de", thin=True)
    # Then R-NAME-9's re-check after the drop, with the same sanitizer (NAME-007.D6).
    assert tagger.seen[:2] == ["zorp", "zorp_teal_gold"]
    assert "teal" not in tagger.seen


def test_the_base_block_is_sent_once_per_render() -> None:
    # NAME-009.D1, Q2: the filled pass re-checks the base block from the cache of this call.
    full = Recorder()
    assert filled("zorp quib", colors="teal", full=full).stem == "zorp_quib_teal"
    assert full.seen == ["zorp_quib", "teal"]


def test_the_cache_never_crosses_renders() -> None:
    full = Recorder()
    filled("zorp quib", colors="teal", full=full)
    filled("zorp quib", colors="teal", full=full)
    assert full.seen == ["zorp_quib", "teal", "zorp_quib", "teal"]


# --- NAME-010.2.1: joining words trimmed at the name's edges (R-NAME-9, DOC-031.D2) ----------


def test_a_joining_word_goes_from_each_end() -> None:
    assert go("{subject}", tokens(subject="The Zorp Quib of")) == "zorp_quib"


def test_several_joining_words_in_a_row_go() -> None:
    assert go("{subject}", tokens(subject="of the zorp quib with a")) == "zorp_quib"


def test_a_joining_word_inside_the_name_stays() -> None:
    assert go("{subject}", tokens(subject="zorp of quib")) == "zorp_of_quib"


def test_a_dropped_placeholder_leaves_no_joining_word_at_the_end() -> None:
    # DESIGN R-NAME-9's synthetic example: the drop first, then the trim.
    out = filled("in zorp with quib of person", fill=False)
    assert out == Rendered("zorp_with_quib", thin=False)


def test_a_reference_title_that_starts_with_one_stays_whole() -> None:
    # NAME-010.D3: {reference} words are kept and stop the trim; file words around it still go.
    row = tokens(reference="The Zorp", subject="quib of", detail="")
    assert go(BUILTINS["descriptive"], row) == "the_zorp_quib"
    row = tokens(reference="The Zorp", subject="of", detail="")
    assert go("{subject}_{reference}", row) == "the_zorp"
    assert go("{subject}_{reference}", tokens(reference="Quib of", subject="zorp")) == (
        "zorp_quib_of"
    )


def test_the_templates_fixed_text_stays_and_stops_the_trim() -> None:
    row = tokens(subject="a zorp quib in")
    assert go("the_{subject}_of", row) == "the_a_zorp_quib_in_of"
    row = tokens(subject="the zorp", detail="quib of")
    assert go("{subject}_by_{detail}", row) == "zorp_by_quib"  # fixed text inside: no stop
    assert go("{subject}_by_{detail}", tokens(subject="of", detail="quib")) == "by_quib"


def test_a_seq_is_passed_over_and_kept() -> None:
    # NAME-010.D3: a generated number is kept; the trim goes on past it at either end.
    assert go("{subject}_{seq:3}", tokens(subject="zorp of", seq=1)) == "zorp_001"
    assert go("{seq:3}_{subject}", tokens(subject="the zorp", seq=7)) == "007_zorp"
    row = tokens(subject="zorp", detail="quib with", seq=7)
    assert split(SEQ_DESCRIPTIVE, row, Recorder(), Recorder()) == "zorp_quib_007"


def test_the_nsfw_prefix_is_kept() -> None:
    assert go("{subject}", tokens(subject="the zorp quib", branch="nsfw")) == "nsfw_zorp_quib"


def test_a_drop_by_the_trim_gets_one_deterministic_recheck() -> None:
    # NAME-010.D2 with NAME-007.D6: the literal and regex rules run once on the shorter stem,
    # and the drop and the trim run again on what they return.
    deterministic = Recorder()
    assert filled("zorp quib", fill=False, deterministic=deterministic).stem == "zorp_quib"
    assert deterministic.seen == []  # nothing dropped: no re-check
    deterministic = Recorder({"quib": "quib of"})
    out = filled("zorp quib of", fill=False, deterministic=deterministic)
    assert out.stem == "zorp_quib"
    assert deterministic.seen == ["zorp_quib"]


def test_a_name_of_joining_words_only_is_filled() -> None:
    # NAME-010.D4: the trim empties the stem, so R-NAME-14 fills it and the trim runs again.
    out = filled("of the", colors="teal gold", clothing="white kimono")
    assert out == Rendered("white_kimono_teal_gold", thin=False)


def test_a_name_of_joining_words_only_with_nothing_to_fill_from_is_the_short_hash() -> None:
    # NAME-010.D4 with NAME-001.D4: short_hash, the prefix still added, thin as usual.
    assert filled("of the") == Rendered("0badc0de", thin=True)
    assert filled("of the", branch="nsfw") == Rendered("nsfw_0badc0de", thin=True)
    assert filled("of the", fill=False) == Rendered("0badc0de", thin=False)


def test_an_empty_list_turns_the_trim_off() -> None:
    assert go("{subject}", tokens(subject="the zorp of"), joining_words=[]) == "the_zorp_of"


def test_a_protected_piece_the_rules_rewrote_turns_the_trim_off() -> None:
    # NAME-010.2, Q1: the reference can't be found any more, so the trim can't tell kept words
    # from file words and keeps them all.
    row = tokens(subject="of zorp", reference="Quib")
    assert split("{subject}_{reference}", row, Recorder(), Recorder()) == "zorp_quib"
    rewrite = Recorder({"quib": "glim"})
    assert split("{subject}_{reference}", row, Recorder(), rewrite) == "of_zorp_glim"


# --- SAN-014.1: the descriptive-word list by word source (R-SAN-12, the human's refinement) --


def described(template: str, **row: object) -> tuple[Rendered, Recorder, Recorder]:
    """`render_name` with the two checkers apart: `strict` (no list) and `listed` (the list)."""
    strict, listed = Recorder({"poncho": "[PERSON]"}), Recorder()
    row.setdefault("original_sanitized", "")
    out = render_name(
        template,
        tokens(**row),
        config=naming(),
        sanitize=strict,
        sanitize_generated=keep,
        placeholder_words=PLACEHOLDERS,
        fill=True,
        sanitize_descriptive=listed,
    )
    return out, strict, listed


def test_caption_text_and_the_visual_fill_get_the_list() -> None:
    out, strict, listed = described("{subject}", subject="zorp", clothing="poncho", setting="attic")
    assert out == Rendered("zorp_poncho_attic", thin=False)
    assert strict.seen == []
    assert listed.seen == ["zorp", "poncho", "attic"]


def test_a_fill_word_from_the_original_name_never_gets_the_list() -> None:
    out, strict, listed = described(
        "{subject}", subject="zorp", clothing="hat", original_sanitized="poncho"
    )
    assert out == Rendered("zorp_hat", thin=True)  # the original's word is replaced and dropped
    assert strict.seen == ["poncho"]
    assert listed.seen == ["zorp", "hat"]


def test_a_template_reading_the_original_name_is_checked_without_the_list() -> None:
    # The stricter side: the block mixes caption and original-name words, so none gets the list.
    out, strict, listed = described(
        "{subject}_{original_sanitized}",
        subject="poncho",
        original_sanitized="zorp quib",
        detail="",
    )
    assert out.stem == "zorp_quib"
    assert strict.seen == ["poncho_zorp_quib"]
    assert listed.seen == []


@pytest.mark.parametrize(
    ("template", "reads"),
    [
        ("{subject}_{detail}", False),
        ("{original_sanitized}", True),
        ("{subject|or={original_sanitized}}", True),
        ("{subject}.{ext}", True),
    ],
)
def test_reads_original(template: str, reads: bool) -> None:
    assert parse(template).reads_original is reads
