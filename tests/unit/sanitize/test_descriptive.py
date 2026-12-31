"""SAN-014.1: ordinary descriptive words aren't replaced as names (R-SAN-12; DOC-034.D3).

Synthetic coinages and a fake entity detector only: no sanitize.yaml, no Ollama. The fake tags
the spans it is given, as the live model might take a visible trait for a name.
"""

import importlib.util
import re
from collections.abc import Sequence
from pathlib import Path

import pytest

from classifier.graph.caption import CaptionFields, sanitize_caption
from classifier.sanitize.descriptive import (
    COMPANIONS,
    NAME_LIKE,
    SURNAME_COLOURS,
    SURNAME_LIKE,
    WORDS,
    is_descriptive,
)
from classifier.sanitize.rules import (
    FILENAME,
    EntityRule,
    ExifSettings,
    LiteralRule,
    Rules,
    sanitize_name,
    sanitize_text,
    sanitize_visual,
)

REPO = Path(__file__).resolve().parents[3]
COIN = "Zorvane"  # a coined name: never on the list

RULES = Rules(
    exif=ExifSettings(mode="strip_all"),
    rules=(
        LiteralRule(id="mine", type="literal", values=["Qorvex", "teal"], replace="[name]"),
        EntityRule(id="people", type="entity", labels=["PERSON"], replace="[{label}]"),
    ),
    log_key=b"k" * 32,
)


def tagging(*spans: str):  # noqa: ANN201 - an EntityFn
    """A fake entity model that tags each given span wherever the text holds it."""

    def entity(text: str, labels: Sequence[str]) -> list[tuple[str, str]]:
        return [(span, "PERSON") for span in spans if span in text]

    return entity


# --- The list ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "span",
    [
        "silver-haired",  # the issue's example: a surname colour beside a hair word
        "Silver Hair",  # case is ignored
        "blue eyes",
        "cat_ears",  # `_` splits words
        "black cat",  # an animal is a companion
        "white dress",  # so is clothing
        "elf girl",
        "pointy ears",
        "poncho",
        "chibi girl",  # SAN-014.1.3: a figure style
        "striped bowtie",
        "long-haired witch",
    ],
)
def test_a_span_of_listed_words_is_descriptive(span: str) -> None:
    assert is_descriptive(span)


@pytest.mark.parametrize(
    "span",
    [
        "brown",  # a surname colour alone
        "black white",  # surname colours only
        "silver girl",  # a figure is not a body, clothing or animal word
        f"{COIN} girl",  # one unlisted word: the whole span goes
        "rose dress",  # a given name is never listed
        "amber eyes",
        "hazel",
        "robin",
        "angel",  # SAN-014.1.3: a given name, taken off
        "blue eyes2",  # a digit makes a word unlisted
        "elf's hat",  # so does an apostrophe
        "café",  # and a letter outside ASCII
        "blue.eyes",  # `.` doesn't split: one unlisted word
        "",
        " - _ ",
    ],
)
def test_a_span_with_an_unlisted_or_name_like_word_is_not(span: str) -> None:
    assert not is_descriptive(span)


def test_no_name_like_word_is_listed() -> None:
    assert not (NAME_LIKE & (WORDS | SURNAME_COLOURS))


def test_surname_colours_are_kept_apart_from_the_plain_list() -> None:
    assert SURNAME_COLOURS == {"black", "white", "brown", "green", "gray", "grey", "silver", "gold"}
    assert not (SURNAME_COLOURS & WORDS)


def test_every_listed_word_is_plain_lowercase_ascii() -> None:
    for word in WORDS | SURNAME_COLOURS:
        assert re.fullmatch(r"[a-z]+", word), word


@pytest.mark.parametrize("companion", ["hair", "eyes", "ears", "tail", "dress", "cat"])
def test_a_surname_colour_counts_beside_each_kind_of_companion(companion: str) -> None:
    assert companion in COMPANIONS
    assert is_descriptive(f"gold {companion}")
    assert not is_descriptive("gold")


@pytest.mark.parametrize(
    ("span", "kept"),
    [
        # SAN-014.1.3, the human's examples, both ways
        ("long hair", True),
        ("fox-eared", True),
        ("red bow", True),
        ("long", False),
        ("fox", False),
        ("brown long", False),
        # a surname colour's companion comes from outside the surname-like group
        ("white fox", False),
        ("white bow", False),
        ("white cat", True),
        # two surname-like words don't vouch for each other
        ("short bow", False),
        ("knight head", False),
        ("hooded knight", True),
        # SAN-014.2: the review's words and `golden`, both ways
        ("golden eyes", True),
        ("teal dress", True),
        ("duck costume", True),
        ("bright smile", False),  # `smile` is not listed
        ("bright eyes", True),
        ("golden", False),
        ("teal", False),
        ("bright", False),
        ("teal golden", False),
        ("gold crown", False),  # a surname colour's companion is never surname-like
        ("slate cape", False),
        ("light blue cape", True),
    ],
)
def test_a_surname_like_word_needs_a_word_from_outside_its_group(span: str, kept: bool) -> None:
    assert is_descriptive(span) is kept


def test_the_surname_like_group_is_listed_and_never_a_companion() -> None:
    assert SURNAME_LIKE == {
        "long", "short", "fox", "foxes", "bird", "hood", "knight", "head", "bow", "lion",
        "golden", "teal", "slate", "bunny", "bee", "tiger", "wing", "bright", "crown", "belt",
        "horn", "duck", "light", "cape",
    }  # fmt: skip
    assert SURNAME_LIKE <= WORDS
    assert not (SURNAME_LIKE & COMPANIONS)


def test_angel_is_name_like_and_not_listed() -> None:
    assert "angel" in NAME_LIKE
    assert "angel" not in WORDS


def test_golden_is_listed_now_and_no_longer_name_like() -> None:
    # SAN-014.2: listed, surname-like; nothing new is name-like.
    assert "golden" in WORDS and "golden" not in NAME_LIKE


# --- sanitize_text and sanitize_visual -------------------------------------------------------


def test_a_listed_span_stays_and_a_name_is_replaced_when_asked() -> None:
    entity = tagging("silver-haired", "Zorvane Quillby")
    text = "silver-haired figure beside Zorvane Quillby"
    clean, redactions = sanitize_text(text, "caption:caption", RULES, entity, descriptive=True)
    assert clean == "silver-haired figure beside [PERSON]"
    assert len(redactions) == 1


def test_without_the_flag_every_span_is_replaced_as_before() -> None:
    entity = tagging("silver-haired")
    clean, redactions = sanitize_text("silver-haired figure", FILENAME, RULES, entity)
    assert clean == "[PERSON] figure"
    assert len(redactions) == 1


@pytest.mark.parametrize("span", ["brown", "black white", f"blue {COIN}"])
def test_a_span_the_list_does_not_cover_is_still_replaced(span: str) -> None:
    clean, _ = sanitize_text(
        f"a {span} lamp", "caption:detail", RULES, tagging(span), descriptive=True
    )
    assert span not in clean and "[PERSON]" in clean


def test_the_literal_rules_run_first_and_over_listed_words() -> None:
    # `teal` is listed, but a literal value is redacted before the entity model is asked.
    clean, redactions = sanitize_text(
        "teal poncho, Qorvex", "caption:colors", RULES, tagging("poncho"), descriptive=True
    )
    assert clean == "[name] poncho, [name]"
    assert {r.rule_id for r in redactions} == {"mine"}


def test_a_visual_field_keeps_listed_words_on_both_calls() -> None:
    # The whole field is tagged (step 2); asked alone (step 3), `silver` is a surname colour on
    # its own and the coin is a name, so both go; `hair`, tagged alone too, is listed and stays.
    entity = tagging(f"silver hair {COIN}", "silver", "hair", COIN)
    clean, redactions = sanitize_visual(
        f"silver hair {COIN}", "caption:colors", RULES, entity, descriptive=True
    )
    assert clean == "[PERSON] hair [PERSON]"
    assert len(redactions) == 2


def test_a_visual_field_span_of_listed_words_needs_no_second_call() -> None:
    calls: list[str] = []

    def entity(text: str, labels: Sequence[str]) -> list[tuple[str, str]]:
        calls.append(text)
        return [("silver hair", "PERSON")] if "silver hair" in text else []

    clean, redactions = sanitize_visual(
        "silver hair, poncho", "caption:colors", RULES, entity, descriptive=True
    )
    assert clean == "silver hair, poncho" and redactions == []
    assert calls == ["silver hair, poncho"]


# --- Where it applies ----------------------------------------------------------------------


def test_the_file_name_and_path_never_use_the_list() -> None:
    entity = tagging("silver-haired", "blue eyes")
    clean = sanitize_name("blue eyes/silver-haired.png", RULES, entity)
    assert clean.stem == "[PERSON]"
    assert clean.segments == ("[PERSON]",)
    assert len(clean.redactions) == 2


def test_the_caption_fields_use_the_list() -> None:
    raw = CaptionFields(
        subject="elf girl",
        detail=f"pointy ears, beside {COIN}",
        caption=f"An elf girl with pointy ears beside {COIN}.",
        tags=("elf girl", COIN),
        prompt_version="caption_safe_v3:abc123",
        colors="silver hair",
        clothing="white dress",
        setting="attic",
    )
    entity = tagging("elf girl", "pointy ears", "silver hair", "white dress", COIN)
    clean, redactions = sanitize_caption(raw, RULES, entity)
    assert clean.subject == "elf girl"
    assert clean.detail == "pointy ears, beside [PERSON]"
    assert clean.tags == ("elf girl", "[PERSON]")
    assert (clean.colors, clean.clothing) == ("silver hair", "white dress")
    assert {r.field for r in redactions} == {"caption:detail", "caption:caption", "caption:tag"}


# --- The gates still see every seeded name replaced (SAN-014.1's acceptance) ---------------


def _load(name: str):  # noqa: ANN202 - a script module
    spec = importlib.util.spec_from_file_location(
        f"{name}_descriptive", REPO / "scripts" / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _covered(value: str) -> bool:
    """The value, or any part of it, the entity model might return as a span, is on the list."""
    parts = [value, *re.split(r"[\s_.\-]+", value)]
    return any(part and is_descriptive(part) for part in parts)


def test_no_seed_name_the_gates_draw_is_covered_by_the_list() -> None:
    gate_2, gate_5 = _load("gate_2"), _load("gate_5")
    names = gate_2.load_entity_names(REPO / "eval" / "data" / "entity_synthetic.yaml")
    pool = [*names.first, *names.last, *names.orgs, *names.places]
    synthetic_literal = ["Zyxwq Plonk"]  # stands in for the human's literal values
    drawn = [seed.value for seed in gate_2.draw_seeds(synthetic_literal, names)]
    drawn += [s.value for row in gate_5.draw_rows(synthetic_literal, names) for s in row.seeds]
    drawn += [word for seed in gate_2.draw_seeds(synthetic_literal, names) for word in seed.words]
    values = [*pool, *drawn, *gate_5.REFERENCE_COINS]
    assert len(values) > 500
    covered = [value for value in values if _covered(value)]
    assert covered == []
