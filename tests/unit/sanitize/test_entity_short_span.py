"""SAN-015.1 (#404): an entity span with fewer than 2 letters or digits is ignored.

Everything else is replaced as before, wherever the text holds it, a name joined inside a
longer word included (the lead's narrowing on #404). Synthetic coinages and a fake entity
model only: no sanitize.yaml, no Ollama.
"""

from collections.abc import Sequence

import pytest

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

RULES = Rules(
    exif=ExifSettings(mode="strip_all"),
    rules=(
        LiteralRule(id="mine", type="literal", values=["Qorvex"], replace="[name]"),
        EntityRule(
            id="people", type="entity", labels=["PERSON"], replace="[{label}]", keep=["Vornak"]
        ),
    ),
    log_key=b"k" * 32,
)


def tagging(*spans: str):  # noqa: ANN201 - an EntityFn
    """A fake entity model that tags each given span wherever the text holds it."""

    def entity(text: str, labels: Sequence[str]) -> list[tuple[str, str]]:
        return [(span, "PERSON") for span in spans if span in text]

    return entity


@pytest.mark.parametrize("span", ["a", "A", "7", " a ", "-a-", "é"])
def test_a_span_with_fewer_than_two_letters_or_digits_is_ignored(span: str) -> None:
    text = f"hat coat {span.strip()} 7"
    clean, redactions = sanitize_text(text, "caption:caption", RULES, tagging(span))
    assert (clean, redactions) == (text, [])


def test_hat_coat_with_a_tagged_a_stays_whole() -> None:
    # The issue's case: a lone letter replaced inside other words.
    assert sanitize_text("hat coat", "caption:clothing", RULES, tagging("a")) == ("hat coat", [])
    assert sanitize_visual("hat coat", "caption:clothing", RULES, tagging("a")) == ("hat coat", [])


@pytest.mark.parametrize("field", [FILENAME, "caption:caption"])
def test_a_name_joined_inside_a_longer_word_is_still_replaced(field: str) -> None:
    clean, redactions = sanitize_text("zorpquibholiday", field, RULES, tagging("zorpquib"))
    assert clean == "[PERSON]holiday"
    assert len(redactions) == 1


def test_a_joined_name_in_a_file_name_is_still_replaced() -> None:
    # Original file names keep the substring replacement too.
    name = sanitize_name("zorpquibholiday.png", RULES, tagging("zorpquib"))
    assert name.stem == "[PERSON]holiday"


@pytest.mark.parametrize("span", ["Xo", "x7", "Q-Z"])
def test_a_two_character_span_is_still_replaced(span: str) -> None:
    clean, redactions = sanitize_text(f"quib {span} vorn", "caption:caption", RULES, tagging(span))
    assert clean == "quib [PERSON] vorn"
    assert len(redactions) == 1


def test_a_short_span_beside_a_name_leaves_only_the_name_replaced() -> None:
    entity = tagging("a", "Zorp Quillby")
    clean, redactions = sanitize_text("a hat by Zorp Quillby", "caption:caption", RULES, entity)
    assert clean == "a hat by [PERSON]"
    assert len(redactions) == 1


def test_the_keep_list_and_placeholders_behave_as_before() -> None:
    # A kept entry stays; a span next to a placeholder an earlier rule wrote is replaced.
    entity = tagging("Vornak", "Zorp")
    clean, _ = sanitize_text("Vornak and Qorvex Zorp", "caption:caption", RULES, entity)
    assert clean == "Vornak and [name] [PERSON]"


def test_the_visual_path_ignores_a_short_span_on_both_calls() -> None:
    # The whole field is tagged with a lone letter beside a coin; asked again alone, only the
    # coin is replaced.
    entity = tagging("a", "Zorp", "a Zorp")
    clean, redactions = sanitize_visual("a Zorp", "caption:colors", RULES, entity)
    assert clean == "a [PERSON]"
    assert len(redactions) == 1
